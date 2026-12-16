"""Preview or load an audited WPI Silver release into the frozen ports table."""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path

from backend.marine_data.platform.verify import audit_release, confined, load_receipt
from backend.marine_data.platform.wpi import SOURCE
from backend.marine_data.ports.transformer import PortRecord, parse_coordinate
from backend.marine_data.storage import resolve_data_root


def prepare(root: Path):
    """Return an audited, pinned WPI snapshot; no database or provider access."""
    root = root.resolve()
    receipt = load_receipt(root, "ports")
    audit = audit_release(root, "ports")
    if not audit["verified"] or audit["release"] != receipt["release"]:
        raise ValueError("Ports release failed integrity audit")
    path = confined(root, f"silver/ports/{receipt['release']}/records.jsonl",
                    f"silver/ports/{receipt['release']}")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != receipt["silver_sha256"]:
        raise ValueError("Silver changed during preparation")
    records = []
    for line in data.splitlines():
        row = json.loads(line)
        if row["source"] != SOURCE or row["port_type"] != "port":
            raise ValueError("Expected a WPI-only port release")
        source_id, name, country = row["source_id"], row["name"], row["country"]
        if (not isinstance(source_id, str) or not source_id.isascii()
                or not source_id.isdecimal() or int(source_id) <= 0
                or not isinstance(name, str) or not name.strip() or len(name) > 200
                or (country is not None and (not isinstance(country, str) or len(country) > 100))):
            raise ValueError("Invalid WPI identity or name")
        stamp = datetime.fromisoformat(row["updated_at"])
        if stamp.utcoffset() != timedelta(0):
            raise ValueError("WPI timestamp must be UTC")
        records.append(PortRecord(
            source_id=source_id, name=name, country=country, port_type="port",
            latitude=parse_coordinate(row["latitude"], "latitude", -90, 90),
            longitude=parse_coordinate(row["longitude"], "longitude", -180, 180),
            source=SOURCE, updated_at=stamp,
        ))
    if len(records) != audit["accepted"] or len({r.source_id for r in records}) != len(records):
        raise ValueError("WPI count or identity mismatch")
    return records


def load(connection, records):
    """Upsert and record success in the caller's transaction; no schema changes."""
    from backend.marine_data.ingestion_runs import start_ingestion_run, complete_ingestion_run
    from backend.marine_data.ports.loader import load_port_records

    run_id = start_ingestion_run(connection, pipeline="ports_wpi", source=SOURCE)
    count = load_port_records(connection, records)
    complete_ingestion_run(connection, run_id, len(records), count)
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path)
    parser.add_argument("--execute", action="store_true", help="Write to configured PostgreSQL")
    args = parser.parse_args()
    try:
        records = prepare(resolve_data_root(args.data_root))
        result = {"source": SOURCE, "prepared": len(records), "execute": args.execute}
        if args.execute:
            from backend.marine_data.database import connect_to_database
            with connect_to_database() as connection:
                result["written"] = load(connection, records)
        print(json.dumps(result))
        return 0
    except Exception:
        print(json.dumps({"success": False, "reason": "WPI release or database load failed; inspect private configuration and receipt"}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
