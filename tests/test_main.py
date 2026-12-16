import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main
from main import _snowmaking_api_payload, build_report


class ReportLocationTests(unittest.TestCase):
    def test_invalid_location_does_not_abort_report(self):
        with (
            patch.dict(os.environ, {"WEATHER_LATITUDE": "not-a-number"}, clear=False),
            patch("main.hourly_forecast", return_value={"periods": []}),
            patch("main.killington_events", return_value={"status": "unavailable", "events": []}),
            patch("main.gfs_forecast") as gfs,
            patch("main.gefs_forecast") as gefs,
            patch("main.cpc_outlooks") as cpc,
        ):
            report = build_report()

        self.assertEqual(report["location"]["status"], "invalid")
        self.assertIsNone(report["location"]["latitude"])
        self.assertEqual(report["forecast"]["short_term"]["forecast"]["status"], "unavailable")
        self.assertEqual(report["forecast"]["medium_term"]["forecast"]["status"], "unavailable")
        self.assertEqual(report["forecast"]["seasonal_outlook"]["status"], "unavailable")
        gfs.assert_not_called()
        gefs.assert_not_called()
        cpc.assert_not_called()


class SnowmakingApiTests(unittest.TestCase):
    def test_exposes_best_and_all_windows_for_location_and_resorts(self):
        window = {"start_time": "2026-01-01T00:00:00Z", "duration_hours": 4}
        payload = _snowmaking_api_payload(
            "Boston",
            {"city": "Boston", "snowmaking_guidance": {"best_window": window, "windows": [window]}},
            [{"name": "Killington", "snowmaking_guidance": {"best_window": window, "windows": [window]}}],
        )
        self.assertEqual(payload["threshold_wet_bulb_f"], 28.0)
        self.assertEqual([item["name"] for item in payload["locations"]], ["Boston", "Killington"])
        self.assertEqual(payload["locations"][0]["best_window"], window)

    def test_non_finite_coordinates_are_rejected(self):
        with (
            patch.dict(
                os.environ,
                {"WEATHER_LATITUDE": "NaN", "WEATHER_LONGITUDE": "-71"},
                clear=False,
            ),
        ):
            from main import _configured_location

            name, latitude, longitude, error = _configured_location()

        self.assertEqual(name, "Boston")
        self.assertIsNone(latitude)
        self.assertIsNone(longitude)
        self.assertIsNotNone(error)


class MainOutputTests(unittest.TestCase):
    def test_full_report_is_sent_to_gemini_and_json_shape_is_preserved(self):
        report = {
            "region": "Northeast United States",
            "cities": [{"city": "Boston"}],
            "forecast": {
                "short_term": {"label": "Days 1–7"},
                "medium_term": {"label": "Days 8–16"},
            },
        }
        with tempfile.TemporaryDirectory() as output_dir:
            with (
                patch.object(main, "OUTPUT_DIR", Path(output_dir)),
                patch.object(main, "build_report", return_value=report),
                patch.object(
                    main, "generate_ski_brief", return_value={"title": "Cold Mountain Weekend", "report": "Forecast summary"}
                ) as generate_ski_brief,
                patch.object(main, "upload_output", return_value=[]),
                patch.object(main, "killington_events", return_value={"status": "available", "events": []}),
            ):
                main.main()

            raw = json.loads((Path(output_dir) / "northeast-report.json").read_text())
            output = json.loads((Path(output_dir) / "northeast-article.json").read_text())

        generate_ski_brief.assert_called_once_with(report)
        self.assertEqual(raw, report)
        self.assertEqual(output["title"], "Cold Mountain Weekend")
        self.assertEqual(output["report"], "Forecast summary")


if __name__ == "__main__":
    unittest.main()
