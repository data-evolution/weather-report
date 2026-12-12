import os
import unittest
from unittest.mock import patch

from main import build_report


class ReportLocationTests(unittest.TestCase):
    def test_invalid_location_does_not_abort_report(self):
        with (
            patch.dict(os.environ, {"WEATHER_LATITUDE": "not-a-number"}, clear=False),
            patch("main.hourly_forecast", return_value={"periods": []}),
            patch("main.coastal_wave_heights", return_value=[]),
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


if __name__ == "__main__":
    unittest.main()
