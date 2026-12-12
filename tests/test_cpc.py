import unittest
from unittest.mock import Mock, patch

import requests

from lib import cpc


class CpcTests(unittest.TestCase):
    def test_category_probability_does_not_infer_unpublished_categories(self):
        result = cpc._normalize_record(
            "Above", 45, source="https://example.test", period="6-10 day", variable="temperature"
        )
        self.assertEqual(result["favored_category"], "Above")
        self.assertEqual(result["probabilities"]["above_normal"], 45)
        self.assertIsNone(result["probabilities"]["near_normal"])
        self.assertIsNone(result["probabilities"]["below_normal"])

    def test_short_category_codes_map_to_their_terciles(self):
        for code, key in (("A", "above_normal"), ("N", "near_normal"), ("B", "below_normal")):
            with self.subTest(category=code):
                result = cpc._normalize_record(
                    code,
                    45,
                    source="https://example.test",
                    period="6-10 day",
                    variable="temperature",
                )
                self.assertEqual(result["probabilities"][key], 45)
                self.assertEqual(
                    sum(value is not None for value in result["probabilities"].values()), 1
                )

    def test_equal_chances_reports_published_tercile_baseline(self):
        result = cpc._normalize_record(
            "EC", None, source="https://example.test", period="6-10 day", variable="temperature"
        )
        self.assertEqual(result["favored_category"], "Equal Chances")
        self.assertEqual(result["probabilities"]["above_normal"], 33.3)
        self.assertEqual(result["probabilities"]["near_normal"], 33.3)
        self.assertEqual(result["probabilities"]["below_normal"], 33.3)

    def test_outdated_cpc_issue_is_marked_stale(self):
        result = cpc._normalize_record(
            "Above",
            40,
            source="https://example.test",
            period="6–10-day outlook",
            variable="temperature",
            issued="2020-01-01",
        )
        self.assertEqual(result["status"], "stale")

    def test_point_in_ring_identifies_selected_location(self):
        ring = [(-72, 41), (-70, 41), (-70, 43), (-72, 43), (-72, 41)]
        self.assertTrue(cpc._point_in_ring(-71, 42, ring))
        self.assertFalse(cpc._point_in_ring(-69, 42, ring))

    def test_arcgis_response_normalizes_category_and_issue_time(self):
        response = Mock()
        response.headers = {}
        response.json.return_value = {
            "features": [
                {
                    "attributes": {
                        "cat": "Normal",
                        "prob": 40,
                        "fcst_date": 1796947200000,
                        "start_date": 1797292800000,
                        "end_date": 1797552000000,
                    }
                }
            ]
        }
        with patch.object(cpc, "_request", return_value=response):
            result = cpc._arcgis_outlook(
                "6-10_day",
                "temperature",
                "cpc_6_10_day_outlk",
                0,
                42,
                -71,
                True,
            )

        self.assertEqual(result["favored_category"], "Near Normal")
        self.assertEqual(result["probabilities"]["near_normal"], 40)
        self.assertEqual(result["issued_at"], "2026-12-11")
        self.assertEqual(result["valid_start"], "2026-12-15")
        self.assertEqual(result["status"], "available")

    def test_arcgis_empty_feature_set_is_equal_chances(self):
        response = Mock()
        response.headers = {}
        response.json.return_value = {"features": []}
        with patch.object(cpc, "_request", return_value=response):
            result = cpc._arcgis_outlook(
                "monthly",
                "temperature",
                "cpc_mthly_temp_outlk",
                0,
                42,
                -71,
                True,
            )
        self.assertEqual(result["favored_category"], "Equal Chances")
        self.assertTrue(all(value == 33.3 for value in result["probabilities"].values()))

    def test_outside_unconfirmed_coverage_is_not_mislabeled_equal_chances(self):
        response = Mock()
        response.headers = {}
        response.json.return_value = {"features": []}
        with patch.object(cpc, "_request", return_value=response):
            result = cpc._arcgis_outlook(
                "monthly", "temperature", "cpc_mthly_temp_outlk", 0, 0, 0, None
            )
        self.assertEqual(result["status"], "no_data")
        self.assertTrue(all(value is None for value in result["probabilities"].values()))

    def test_kml_feature_extracts_probability_and_valid_period(self):
        kml = """<kml><Placemark><description><![CDATA[
        <table><tr><td>Fcst Date</td><td>10/9/2026</td></tr>
        <tr><td>Start Date</td><td>10/24/2026</td></tr>
        <tr><td>End Date</td><td>11/6/2026</td></tr>
        <tr><td>Probability</td><td>40</td></tr>
        <tr><td>Category</td><td>Above</td></tr></table>]]></description>
        <Polygon><outerBoundaryIs><LinearRing><coordinates>
        -72,41,0 -70,41,0 -70,43,0 -72,43,0 -72,41,0
        </coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark></kml>"""
        result = cpc._kml_record(
            kml, -71, 42, "Week 3–4 outlook", "temperature", "https://example.test/outlook.kml"
        )
        self.assertEqual(result["favored_category"], "Above")
        self.assertEqual(result["favored_category_probability_percent"], 40)
        self.assertEqual(result["valid_start"], "2026-10-24")
        self.assertEqual(result["probabilities"]["above_normal"], 40)

    def test_cpc_failure_is_isolated_as_unavailable(self):
        with patch.object(cpc, "_request", side_effect=requests.ConnectionError("offline")):
            result = cpc._arcgis_outlook(
                "monthly", "temperature", "cpc_mthly_temp_outlk", 0, 42, -71, True
            )
        self.assertEqual(result["status"], "unavailable")
        self.assertIsNone(result["probabilities"]["near_normal"])

    def test_seasonal_outlook_covers_thirteen_leads_per_variable(self):
        with patch.object(cpc, "_arcgis_outlook") as fetch:
            fetch.side_effect = lambda product, variable, service, layer, lat, lon, supported: {
                "variable": variable,
                "lead_months": layer + 1,
            }
            result = cpc.cpc_outlook("seasonal", 42, -71)

        self.assertEqual(len(result["outlooks"]), 26)
        self.assertEqual(result["outlooks"][0]["lead_months"], 1)
        self.assertEqual(result["outlooks"][12]["lead_months"], 13)
        self.assertEqual(result["outlooks"][13]["variable"], "precipitation")
        self.assertEqual(fetch.call_count, 26)


if __name__ == "__main__":
    unittest.main()
