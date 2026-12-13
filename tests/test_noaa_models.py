import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from lib import noaa_models


class NoaaModelTests(unittest.TestCase):
    def test_model_cycle_selects_latest_conservatively_published_cycle(self):
        current = datetime(2026, 12, 12, 14, 30, tzinfo=timezone.utc)
        self.assertEqual(
            noaa_models._model_cycle(current),
            datetime(2026, 12, 12, 6, 0, tzinfo=timezone.utc),
        )

    def test_regional_filter_requests_small_bounding_box(self):
        url = noaa_models._subset_url(
            "https://nomads.ncep.noaa.gov/filter",
            "gfs.f000",
            "/gfs/20261212/00/atmos",
            42.0,
            -71.0,
            0.5,
        )
        self.assertIn("leftlon=-71.500", url)
        self.assertIn("toplat=42.500", url)
        self.assertIn("subregion=", url)

    def test_gfs_returns_normalized_deterministic_periods(self):
        cycle = datetime(2026, 12, 12, 0, 0, tzinfo=timezone.utc)
        fields = {"temperature_c": -2, "wind_speed_m_s": 3.2}
        with (
            patch.object(noaa_models, "_request_grib", return_value=b"GRIB"),
            patch.object(noaa_models, "_nearest_grib_values", return_value=fields),
        ):
            result = noaa_models.gfs_forecast(
                "Test", 42, -71, now=cycle + noaa_models.timedelta(hours=7), leads=range(0, 7, 6)
            )

        self.assertEqual(result["status"], "available")
        self.assertEqual(result["forecast_type"], "deterministic")
        self.assertEqual([period["lead_hours"] for period in result["periods"]], [0, 6])
        self.assertEqual(result["model_initialization_time"], cycle.isoformat())

    def test_gfs_preserves_available_leads_after_subset_failure(self):
        def fake_download(url):
            if "f174" in url:
                raise OSError("missing lead")
            return b"GRIB"

        with (
            patch.object(noaa_models, "_request_grib", side_effect=fake_download),
            patch.object(noaa_models, "_nearest_grib_values", return_value={"temperature_c": 1}),
        ):
            result = noaa_models.gfs_forecast(
                "Test",
                42,
                -71,
                now=datetime(2026, 12, 12, 7, 0, tzinfo=timezone.utc),
                leads=range(168, 180, 6),
            )

        self.assertEqual(result["status"], "partial")
        self.assertEqual(
            [period["status"] for period in result["periods"]], ["available", "unavailable"]
        )

    def test_gefs_summarizes_member_uncertainty(self):
        fields = [
            {"temperature_c": -4},
            {"temperature_c": 0},
            {"temperature_c": 4},
        ]
        with (
            patch.object(noaa_models, "_request_grib", return_value=b"GRIB"),
            patch.object(noaa_models, "_nearest_grib_values", side_effect=fields),
        ):
            result = noaa_models.gefs_forecast(
                "Test",
                42,
                -71,
                now=datetime(2026, 12, 12, 7, 0, tzinfo=timezone.utc),
                leads=(192,),
                members=range(3),
            )

        period = result["periods"][0]
        self.assertEqual(result["forecast_type"], "ensemble")
        self.assertEqual(period["member_count"], 3)
        self.assertEqual(period["uncertainty"]["temperature_c"]["mean"], 0)
        self.assertEqual(period["uncertainty"]["temperature_c"]["p10"], -4)
        self.assertEqual(period["uncertainty"]["temperature_c"]["p90"], 4)

    def test_gefs_keeps_usable_members_when_one_request_fails(self):
        def fake_download(url):
            return b"bad" if "gep02." in url else b"GRIB"

        def fake_decode(payload, latitude, longitude):
            if payload == b"bad":
                raise ValueError("unavailable member")
            return {"temperature_c": 1.0}

        with (
            patch.object(noaa_models, "_request_grib", side_effect=fake_download),
            patch.object(noaa_models, "_nearest_grib_values", side_effect=fake_decode),
        ):
            result = noaa_models.gefs_forecast(
                "Test",
                42,
                -71,
                now=datetime(2026, 12, 12, 7, 0, tzinfo=timezone.utc),
                leads=(192,),
                members=range(3),
                minimum_members=2,
            )

        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["failed_member_requests"], 1)
        period = result["periods"][0]
        self.assertEqual(period["member_count"], 2)
        self.assertEqual(period["uncertainty"]["temperature_c"]["mean"], 1)

    def test_gefs_does_not_count_empty_decodes_as_members(self):
        with (
            patch.object(noaa_models, "_request_grib", return_value=b"GRIB"),
            patch.object(noaa_models, "_nearest_grib_values", return_value={}),
        ):
            result = noaa_models.gefs_forecast(
                "Test",
                42,
                -71,
                now=datetime(2026, 12, 12, 7, 0, tzinfo=timezone.utc),
                leads=(192,),
                members=range(3),
                minimum_members=2,
            )

        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["failed_member_requests"], 3)
        self.assertEqual(result["periods"][0]["member_count"], 0)
        self.assertIsNone(result["periods"][0]["uncertainty"])

    def test_decodes_grib_temperature_and_wind_with_ecCodes(self):
        try:
            import eccodes
        except ImportError:
            self.skipTest("eccodes is required for GRIB decoding")

        payload = b""
        fields = (
            ("sp", "surface", 0, 98000),
            ("prmsl", "meanSea", 0, 100000),
            ("sdwe", "surface", 0, 2.5),
            ("2t", "heightAboveGround", 2, 273.15),
            ("10u", "heightAboveGround", 10, 3),
            ("10v", "heightAboveGround", 10, 4),
        )
        for short_name, level_type, level, value in fields:
            handle = eccodes.codes_grib_new_from_samples("regular_ll_sfc_grib2")
            eccodes.codes_set(handle, "shortName", short_name)
            eccodes.codes_set(handle, "typeOfLevel", level_type)
            eccodes.codes_set(handle, "level", level)
            count = len(eccodes.codes_get_array(handle, "values"))
            eccodes.codes_set_values(handle, [value] * count)
            payload += eccodes.codes_get_message(handle)
            eccodes.codes_release(handle)

        fields = noaa_models._nearest_grib_values(payload, 60, 0)
        self.assertEqual(fields["temperature_c"], 0)
        self.assertEqual(fields["snow_water_equivalent_mm"], 2.5)
        self.assertEqual(fields["pressure_hpa"], 1000)
        self.assertEqual(fields["wind_speed_m_s"], 5)
        self.assertEqual(fields["wind_direction_degrees"], 216.9)

    def test_rejects_malformed_grib(self):
        with self.assertRaises(ValueError):
            noaa_models._nearest_grib_values(b"not-grib", 42, -71)


if __name__ == "__main__":
    unittest.main()
