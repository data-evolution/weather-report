import unittest
from unittest.mock import Mock, patch

from lib import noaa


class NoaaClientTests(unittest.TestCase):
    def setUp(self):
        noaa._CACHE.clear()

    def test_json_cache_returns_independent_values(self):
        response = Mock()
        response.status_code = 200
        response.json.return_value = {"properties": {"value": 1}}
        with patch.object(noaa.requests, "get", return_value=response) as get:
            first = noaa._get("https://api.weather.gov/test")
            first["properties"]["value"] = 2
            second = noaa._get("https://api.weather.gov/test")

        self.assertEqual(second["properties"]["value"], 1)
        get.assert_called_once()

    def test_transient_http_error_is_retried(self):
        failed = Mock()
        failed.status_code = 503
        failed.raise_for_status.side_effect = noaa.requests.HTTPError("temporary")
        response = Mock()
        response.status_code = 200
        response.raise_for_status.return_value = None
        with (
            patch.object(noaa.requests, "get", side_effect=[failed, response]) as get,
            patch.object(noaa.time, "sleep"),
        ):
            result = noaa._request("https://api.weather.gov/test")

        self.assertIs(result, response)
        self.assertEqual(get.call_count, 2)

    def test_hourly_forecast_normalizes_temperature_wind_and_pressure(self):
        points = {
            "properties": {
                "forecastHourly": "hourly",
                "forecastGridData": "grid",
                "cwa": "BOX",
            }
        }
        hourly = {
            "properties": {
                "periods": [
                    {
                        "startTime": "2026-01-01T00:00:00-05:00",
                        "temperature": 32,
                        "temperatureUnit": "F",
                        "probabilityOfPrecipitation": {"value": 20},
                        "shortForecast": "Snow",
                        "windSpeed": "10 mph",
                        "windDirection": "NW",
                    },
                    {
                        "startTime": "2026-01-01T01:00:00-05:00",
                        "temperature": 0,
                        "temperatureUnit": "C",
                        "probabilityOfPrecipitation": None,
                        "shortForecast": "Windy",
                        "windSpeed": "10 to 15 mph",
                        "windDirection": "W",
                    },
                ]
            }
        }
        grid = {
            "properties": {
                "pressure": {"values": [{"value": 100000}]},
                "dewpoint": {
                    "values": [
                        {"validTime": "2026-01-01T05:00:00Z/PT1H", "value": -2.0},
                        {"validTime": "2026-01-01T06:00:00Z/PT1H", "value": -1.0},
                    ]
                },
                "quantitativePrecipitation": {
                    "values": [
                        {"validTime": "2026-01-01T05:00:00Z/PT1H", "value": 25.4},
                        {"validTime": "2026-01-01T06:00:00Z/PT1H", "value": None},
                        {"validTime": "2026-01-01T07:00:00Z/PT1H", "value": 1000},
                    ]
                },
                "snowfallAmount": {
                    "values": [
                        {"validTime": "2026-01-01T05:00:00Z/PT1H", "value": 0.0254},
                        {"validTime": "2026-01-01T06:00:00Z/PT1H", "value": None},
                        {"validTime": "2026-01-01T07:00:00Z/PT1H", "value": 1000},
                    ]
                },
            }
        }
        with patch.object(noaa, "_get", side_effect=[points, hourly, grid]):
            result = noaa.hourly_forecast("Test", 42, -71, hours=2)

        period = result["periods"][0]
        self.assertEqual(period["temperature_c"], 0)
        self.assertEqual(period["wet_bulb_temperature_c"], -1.2)
        self.assertEqual(period["wet_bulb_temperature_f"], 29.8)
        self.assertEqual(period["wind_speed_m_s"], 4.47)
        self.assertEqual(period["wind_direction_degrees"], 315)
        celsius_period = result["periods"][1]
        self.assertEqual(celsius_period["temperature_f"], 32)
        self.assertIsNone(celsius_period["wind_speed_m_s"])
        self.assertEqual(celsius_period["wind_speed_range_m_s"], {"minimum": 4.47, "maximum": 6.71})
        self.assertIsNone(celsius_period["precipitation_probability"])
        self.assertEqual(result["barometric_pressure_hpa"], 1000)
        self.assertEqual(result["rain_total_in"], 1)
        self.assertEqual(result["snowfall_total_in"], 1)
        self.assertEqual(result["forecast_type"], "deterministic")

    def test_invalid_coordinates_are_rejected(self):
        with self.assertRaises(ValueError):
            noaa.hourly_forecast("Nowhere", 91, 0)

    def test_forecast_freshness_is_reported(self):
        self.assertEqual(noaa._freshness_status(None), "freshness_unknown")
        self.assertEqual(noaa._freshness_status("2020-01-01T00:00:00+00:00"), "stale")

    def test_snowmaking_guidance_selects_coldest_sustained_window(self):
        periods = [
            {"time": "2026-01-01T00:00:00Z", "wet_bulb_temperature_c": -2.5},
            {"time": "2026-01-01T01:00:00Z", "wet_bulb_temperature_c": -3.0},
            {"time": "2026-01-01T02:00:00Z", "wet_bulb_temperature_c": -1.0},
            {"time": "2026-01-01T03:00:00Z", "wet_bulb_temperature_c": -4.0},
        ]
        guidance = noaa._snowmaking_guidance(periods)
        self.assertEqual(guidance["status"], "available")
        self.assertEqual(guidance["best_window"]["duration_hours"], 2)
        self.assertEqual(guidance["best_window"]["minimum_wet_bulb_c"], -3.0)


if __name__ == "__main__":
    unittest.main()
