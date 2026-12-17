"""Offline current + hourly forecast tests; all values are synthetic."""
import copy
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from backend.marine_data.platform.pipeline import run
from backend.marine_data.platform.verify import audit_release
from backend.marine_data.weather.transformer import (
    COMBINED_DATASET, FORECAST_DATASET, REQUIRED_UNITS, WeatherTransformationError,
    transform_payload,
)


def envelope():
    values = dict(temperature_2m=20, pressure_msl=1012, precipitation=0,
                  wind_speed_10m=5, wind_direction_10m=90, wind_gusts_10m=8)
    return {"source": "open-meteo", "source_dataset": COMBINED_DATASET,
            "records": [{"requested_location": {"latitude": -33.8, "longitude": 151.2},
                         "api_response": {"utc_offset_seconds": 0,
                                          "current_units": REQUIRED_UNITS.copy(),
                                          "current": {**values, "time": "2026-12-16T12:15"},
                                          "hourly_units": REQUIRED_UNITS.copy(),
                                          "hourly": {"time": ["2026-12-16T12:00",
                                                              "2026-12-16T13:00",
                                                              "2026-12-16T14:00"],
                                                     **{k: [v, v, v] for k, v in values.items()}}}}]}


class ForecastTests(unittest.TestCase):
    def test_current_and_future_rows_keep_separate_identity(self):
        result = transform_payload(envelope(), datetime(2026, 12, 16, 12, 15, tzinfo=timezone.utc))
        self.assertEqual(result.source_records_read, 3)
        self.assertEqual([r.is_forecast for r in result.records], [False, True, True])
        self.assertEqual(result.records[0].source_dataset, "best_match_current")
        self.assertEqual(result.records[1].source_dataset, FORECAST_DATASET)
        self.assertEqual(result.records[1].valid_time.hour, 13)

    def test_bad_hourly_data_fails_entire_requested_forecast(self):
        for mutation in ("units", "short", "missing", "past", "null", "duplicate"):
            with self.subTest(mutation=mutation):
                data = envelope()
                response = data["records"][0]["api_response"]
                if mutation == "units":
                    response["hourly_units"]["wind_speed_10m"] = "km/h"
                elif mutation == "short":
                    response["hourly"]["wind_speed_10m"].pop()
                elif mutation == "missing":
                    del response["hourly"]
                elif mutation == "past":
                    response["current"]["time"] = "2026-12-16T15:00"
                elif mutation == "null":
                    response["hourly"]["wind_speed_10m"][1] = None
                else:
                    response["hourly"]["time"][2] = response["hourly"]["time"][1]
                with self.assertRaises(WeatherTransformationError):
                    transform_payload(data)

    def test_combined_release_audits_and_failed_refresh_keeps_previous(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source.json"
            source.write_text(json.dumps(envelope()), encoding="utf-8")
            kwargs = dict(root=root, source_url="https://api.open-meteo.com/v1/forecast",
                          coverage="Synthetic tests only")
            report = run("weather", source, **kwargs)
            self.assertEqual(report["accepted"], 3)
            self.assertTrue(audit_release(root, "weather")["verified"])
            broken = copy.deepcopy(envelope())
            del broken["records"][0]["api_response"]["hourly"]
            source.write_text(json.dumps(broken), encoding="utf-8")
            with self.assertRaises(WeatherTransformationError):
                run("weather", source, **kwargs)
            self.assertEqual(audit_release(root, "weather")["release"], report["release"])


if __name__ == "__main__":
    unittest.main()
