import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main
from main import build_report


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
