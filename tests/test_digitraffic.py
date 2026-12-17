"""Synthetic provider contract tests; no live network requests."""
import copy
import json
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest

from backend.marine_data.ais.digitraffic import SOURCE, COVERAGE, URL, transform_capture
from backend.marine_data.ais.transformer import AisTransformationError
from backend.marine_data.platform.pipeline import run
from backend.marine_data.platform.verify import audit_release

NOW = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)


def payload():
    return {"source": SOURCE, "retrieved_at": NOW.isoformat(), "api_response": {
        "type": "FeatureCollection", "features": [{"type": "Feature",
        "geometry": {"type": "Point", "coordinates": [25.1, 60.1]},
        "properties": {"mmsi": 230000001, "timestamp": 42,
                       "timestampExternal": int(NOW.timestamp() * 1000) - 5000,
                       "sog": 10, "cog": 45, "heading": 46, "navStat": 0}}]}}


class DigitrafficTests(unittest.TestCase):
    def test_timestamp_units_and_source_are_preserved(self):
        result = transform_capture(payload(), NOW)
        row = result.position_records[0]
        self.assertEqual(row.observed_at.timestamp(), NOW.timestamp() - 5)
        self.assertEqual((row.latitude, row.longitude), (60.1, 25.1))
        self.assertAlmostEqual(row.speed_mps, 5.14444)
        self.assertEqual(row.source, SOURCE)
        self.assertIsNone(result.vessel_records[0].name)

    def test_sentinels_and_missing_heading_are_not_real_measurements(self):
        data = payload()
        props = data['api_response']['features'][0]['properties']
        props.update(sog=102.3, cog=360, heading=511)
        row = transform_capture(data, NOW).position_records[0]
        self.assertEqual((row.speed_mps, row.course_deg, row.heading_deg), (None, None, None))
        del props['heading']
        self.assertIsNone(transform_capture(data, NOW).position_records[0].heading_deg)

    def test_invalid_positions_never_publish(self):
        for key, value in [('mmsi', True), ('mmsi', 230000001.5),
                           ('timestampExternal', 42), ('timestampExternal', int(NOW.timestamp()*1000)+1),
                           ('sog', float('nan')), ('cog', 361), ('navStat', 16)]:
            with self.subTest(key=key, value=value):
                data = payload()
                data['api_response']['features'][0]['properties'][key] = value
                with self.assertRaises(AisTransformationError):
                    transform_capture(data, NOW)

    def test_duplicate_and_stale_accounting(self):
        data = payload()
        features = data['api_response']['features']
        features.append(copy.deepcopy(features[0]))
        stale = copy.deepcopy(features[0])
        stale['properties']['timestampExternal'] -= 3600000
        features.append(stale)
        result = transform_capture(data, NOW)
        self.assertEqual((result.source_events_read, result.duplicates_removed, result.ignored_events), (3, 1, 1))
        self.assertEqual(len(result.position_records), 1)

    def test_audit_and_failed_capture_preserve_previous_release(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root/'capture.json'
            source.write_text(json.dumps(payload()))
            report = run('ais', source, root=root, source_url=URL, coverage=COVERAGE)
            self.assertEqual(report['accepted'], 2)
            self.assertTrue(audit_release(root, 'ais')['verified'])
            data = payload()
            data['api_response']['features'][0]['properties']['timestampExternal'] = 42
            source.write_text(json.dumps(data))
            with self.assertRaises(AisTransformationError):
                run('ais', source, root=root, source_url=URL, coverage=COVERAGE)
            self.assertEqual(audit_release(root, 'ais')['release'], report['release'])


if __name__ == '__main__':
    unittest.main()
