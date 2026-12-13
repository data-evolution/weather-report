import unittest
from datetime import datetime, timezone

from lib.events import _event_horizon, _normalize_event


class EventTests(unittest.TestCase):
    def test_event_horizon_uses_start_time(self):
        now = datetime(2027, 3, 1, 12, tzinfo=timezone.utc)
        self.assertEqual(_event_horizon("2027-03-03T11:00:00-05:00", now), "next_3_days")
        self.assertEqual(_event_horizon("2027-03-06", now), "days_4_7")
        self.assertEqual(_event_horizon("2027-03-12", now), "days_8_14")
        self.assertEqual(_event_horizon("2027-03-25", now), "weeks_3_4")

    def test_normalizes_killington_event_metadata(self):
        event = _normalize_event(
            {
                "title": "Spring Send-Off",
                "start": "2027-04-11T11:00:00-04:00",
                "end": "2027-04-11T16:00:00-04:00",
                "loc": "Timberline Park",
                "category": "Competition||Terrain Parks",
                "is_multi_day": False,
                "url": "https://killington.com/spring-send-off",
            }
        )
        self.assertEqual(event["location"], "Timberline Park")
        self.assertEqual(event["category"], "Competition||Terrain Parks")
        self.assertEqual(event["url"], "https://killington.com/spring-send-off")


if __name__ == "__main__":
    unittest.main()
