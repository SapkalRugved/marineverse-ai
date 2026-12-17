"""Mocked provider request contract, no live network calls."""
import unittest
from unittest.mock import Mock
from backend.marine_data.weather.retrieve_open_meteo_weather import (
    CURRENT_VARIABLES, fetch_batch,
)


class ForecastRequestTests(unittest.TestCase):
    def test_hourly_opt_in_is_bounded_and_legacy_request_unchanged(self):
        locations = [{"name": "TEST", "latitude": -33.8, "longitude": 151.2}]
        session = Mock()
        session.get.return_value.json.return_value = {"current": {"time": "2026-12-16T12:15"}}
        fetch_batch(session, locations)
        self.assertNotIn("hourly", session.get.call_args.kwargs["params"])
        fetch_batch(session, locations, include_forecast=True)
        params = session.get.call_args.kwargs["params"]
        self.assertEqual(params["forecast_hours"], 25)
        self.assertEqual(params["hourly"], ",".join(CURRENT_VARIABLES))
        self.assertEqual(params["timezone"], "UTC")


if __name__ == "__main__":
    unittest.main()
