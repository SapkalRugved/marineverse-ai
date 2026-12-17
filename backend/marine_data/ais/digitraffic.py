"""Bounded official Finnish AIS snapshot; no subscription, fees or schedules."""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend.marine_data.ais.transformer import (
    AisTransformationError, AisTransformationResult, NAVIGATION_STATUSES,
    VesselRecord, VesselPositionRecord, validate_mmsi, require_number,
    optional_speed_mps, optional_course, optional_heading,
)

SOURCE = "fintraffic-digitraffic"
URL = "https://meri.digitraffic.fi/api/ais/v1/locations"
COVERAGE = (
    "Finnish waterways AIS class A snapshot; fishing vessels filtered by provider; "
    "not India or global coverage. Source: Fintraffic / digitraffic.fi, "
    "CC BY 4.0 https://creativecommons.org/licenses/by/4.0/ . "
    "Changes: normalized coordinates, knots to m/s, missing-value sentinels; "
    "observed_at is provider location-record time (timestampExternal), not onboard time. "
    "Only records within ten minutes before capture retained for products. "
    "Original: https://www.digitraffic.fi/en/marine-traffic/"
)


def transform_capture(payload, ingested_at=None):
    """Preserve real provider times; stale/out-of-window rows are counted as ignored."""
    if not isinstance(payload, dict) or payload.get("source") != SOURCE:
        raise AisTransformationError("Expected Digitraffic capture")
    captured = datetime.fromisoformat(payload["retrieved_at"])
    if captured.utcoffset() != timedelta(0):
        raise AisTransformationError("Capture time must be UTC")
    response = payload.get("api_response", {})
    features = response.get("features")
    if response.get("type") != "FeatureCollection" or not isinstance(features, list) or not 1 <= len(features) <= 5000:
        raise AisTransformationError("Invalid or unbounded AIS response")
    stamp = ingested_at or datetime.now(timezone.utc)
    vessels, positions, seen = {}, [], set()
    rejected = ignored = duplicates = 0
    for feature in features:
        try:
            if feature["type"] != "Feature" or feature["geometry"]["type"] != "Point":
                raise ValueError("Expected Point feature")
            props = feature["properties"]
            if type(props["mmsi"]) is not int or type(props["timestampExternal"]) is not int:
                raise ValueError("Integer identity and millisecond timestamp required")
            mmsi = validate_mmsi(props["mmsi"])
            observed = datetime.fromtimestamp(props["timestampExternal"] / 1000, timezone.utc)
            if observed > captured:
                raise ValueError("Future provider timestamp")
            if captured - observed > timedelta(minutes=10):
                ignored += 1
                continue
            lon, lat = feature["geometry"]["coordinates"]
            lon, lat = require_number(lon, "longitude"), require_number(lat, "latitude")
            if not -180 <= lon <= 180 or not -90 <= lat <= 90:
                raise ValueError("Invalid coordinates")
            nav = props["navStat"]
            if type(nav) is not int or not 0 <= nav <= 15:
                raise ValueError("Invalid navigation status")
            row = VesselPositionRecord(
                mmsi, observed, lat, lon, optional_speed_mps(props["sog"]),
                optional_course(props["cog"]),
                optional_heading(props["heading"]) if props.get("heading") is not None else None,
                NAVIGATION_STATUSES.get(nav, f"ais_status_{nav}"), SOURCE, stamp,
            )
            key = (mmsi, observed, lat, lon)
            if key in seen:
                duplicates += 1
                continue
            seen.add(key)
            positions.append(row)
            previous = vessels.get(mmsi)
            if previous is None or previous.updated_at < observed:
                vessels[mmsi] = VesselRecord(mmsi, None, None, None, None, None, SOURCE, observed)
        except (KeyError, TypeError, ValueError, OverflowError, OSError, AisTransformationError):
            rejected += 1
    if not positions:
        raise AisTransformationError("No valid recent provider positions")
    return AisTransformationResult(len(features), tuple(vessels.values()), tuple(positions), rejected, ignored, duplicates)


def capture(root: Path):
    import requests
    started = datetime.now(timezone.utc)
    params = {"from": int((started - timedelta(minutes=10)).timestamp() * 1000)}
    with requests.get(URL, params=params, headers={"Digitraffic-User": "MarineVerseAI/Objective2 1.0", "Accept-Encoding": "gzip"}, timeout=30, stream=True) as response:
        response.raise_for_status()
        chunks, size = [], 0
        for chunk in response.iter_content(65536):
            size += len(chunk)
            if size > 5 * 1024 * 1024:
                raise ValueError("Provider response exceeds capture budget")
            chunks.append(chunk)
    now = datetime.now(timezone.utc)
    payload = {"source": SOURCE, "source_url": URL, "retrieved_at": now.isoformat(),
               "request_parameters": params, "coverage": COVERAGE,
               "api_response": json.loads(b"".join(chunks))}
    directory = root / "raw" / "ais"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / ("digitraffic_" + now.strftime("%Y%m%dT%H%M%S_%fZ") + ".json")
    with path.open("x", encoding="utf-8") as stream:
        json.dump(payload, stream)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--load-database", action="store_true")
    args = parser.parse_args()
    if args.load_database and not args.execute:
        parser.error("--load-database requires --execute")
    if not args.execute:
        print(json.dumps({"execute": False, "source": SOURCE, "coverage": COVERAGE}))
        return 0
    from dotenv import load_dotenv
    from backend.marine_data.storage import PROJECT_ROOT, resolve_data_root
    from backend.marine_data.platform.pipeline import run
    from backend.marine_data.platform.verify import audit_release
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    root = resolve_data_root()
    path = capture(root)
    report = run("ais", path, root=root, source_url=URL, coverage=COVERAGE)
    if not audit_release(root, "ais")["verified"]:
        raise ValueError("Published AIS release failed its integrity audit")
    result = {"source": SOURCE, "accepted": report["accepted"], "gold_counts": report["gold_counts"], "database_loaded": False}
    if args.load_database:
        from backend.marine_data.database import connect_to_database
        from backend.marine_data.ais.loader import load_ais_records
        from backend.marine_data.ingestion_runs import start_ingestion_run, complete_ingestion_run
        from backend.marine_data.platform.pipeline import digest
        bronze = root / "bronze" / "ais" / report["bronze_sha256"] / path.name
        if digest(bronze) != report["bronze_files"][0]["sha256"]:
            raise ValueError("Pinned Bronze changed after audit")
        data = transform_capture(json.loads(bronze.read_text(encoding="utf-8")))
        with connect_to_database(False) as connection:
            run_id = start_ingestion_run(connection, pipeline="ais_digitraffic", source=SOURCE)
            loaded = load_ais_records(connection, data.vessel_records, data.position_records)
            complete_ingestion_run(connection, run_id, data.source_events_read, loaded.rows_written)
        result.update(database_loaded=True, rows_written=loaded.rows_written,
                      positions_inserted=loaded.positions_inserted)
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
