"""Bounded, file-only GESLA enhancement; deliberately outside the frozen API registry.

Uses the platform's immutable Bronze and atomic catalog primitives. No SQL,
AWS client, scheduler or existing dataset pointer is used by this module.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from .pipeline import MARTS, atomic_json, dataset_lock, digest, dumps, retain_bronze

DATASET = "gesla"
RELEASE = "4.1"
BASE = "https://uhslc.soest.hawaii.edu/erddap/tabledap/global_hourly_gesla.csv"
DOWNLOADS = "https://gesla787883612.wordpress.com/downloads/"
LICENSE = "https://gesla787883612.wordpress.com/license/"
METADATA = "https://www.icloud.com/iclouddrive/02fFab01rq4LdVcwRCf5QCyCQ"
PER_REQUEST = 2 * 1024**2
BUDGET = 20 * 1024**2
MAX_ROWS = 100_000
STATIONS = (
    "cochin-174-ind-uhslc_fd", "vishakhapatnam-157-ind-uhslc_fd",
    "brest-822a-fra-uhslc_rq", "honolulu_hawaii-057b-usa-uhslc_rq",
    "valparaiso-081a-chl-uhslc_rq", "fremantle-175a-aus-uhslc_rq",
    "mombasa-101a-ken-uhslc_rq",
)
COLUMNS = ("time", "sea_level", "flag1", "flag2", "record_id", "station_name",
           "station_code", "station_country_code", "agency_id", "latitude", "longitude")
ATTRIBUTION = {
    "dataset": "GESLA 4.1 (July 2026); acknowledge GESLA and original providers",
    "citations": ["https://doi.org/10.5194/essd-2026-809",
                  "https://doi.org/10.1002/gdj3.174", "https://doi.org/10.1002/gdj3.42",
                  "https://doi.org/10.7289/V5V40S7W"],
    "terms_url": LICENSE,
    "provider_terms_url": "https://uhslc.soest.hawaii.edu/datainfo/",
    "permitted_use": "UHSLC_RQ and UHSLC_FD: research and consultancy per GESLA table",
    "license_spdx": None,
    "license_note": "Provider-specific terms; no blanket Creative Commons licence inferred",
    "fast_delivery_note": "Preliminary QC; retain retrieval date and observation end date",
}


def utc(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Timezone required")
    return stamp.astimezone(timezone.utc)


def selection(metadata, station_ids, start, end):
    if not 5 <= len(station_ids) <= 10 or len(set(station_ids)) != len(station_ids):
        raise ValueError("Select 5–10 unique station records")
    if not 0 < (utc(end) - utc(start)).total_seconds() <= 366 * 86400:
        raise ValueError("Window must be positive and at most 366 days")
    selected = {}
    for row in csv.DictReader(io.StringIO(metadata.decode("utf-8-sig"), newline="")):
        identity = row["FILE NAME"]
        if identity not in station_ids:
            continue
        if identity in selected or not re.fullmatch(r"[a-z0-9_-]+", identity):
            raise ValueError("Ambiguous station identity")
        if row["CONTRIBUTOR (ABBREVIATED)"] not in {"UHSLC_RQ", "UHSLC_FD"}:
            raise ValueError("Station provider outside reviewed licence scope")
        # GESLA marks these selected records as having no obvious record-level issues.
        if row["OVERALL RECORD QUALITY"].strip() != "No obvious issues":
            raise ValueError("Station needs independent record-quality review")
        for key in ("DATUM INFORMATION", "TIME ZONE HOURS", "NULL VALUE", "ORGINATOR"):
            if not row.get(key, "").strip():
                raise ValueError("Required station metadata absent")
        selected[identity] = row
    if set(selected) != set(station_ids):
        raise ValueError("Station absent from official metadata")
    return selected


def query_url(identity, start, end):
    query = ",".join(COLUMNS) + f'&record_id="{identity}"&time>={start}&time<{end}'
    return BASE + "?" + quote(query, safe=",&=<>:")


def acquire(metadata_path, directory, *, start="2018-01-01T00:00:00Z",
            end="2019-01-01T00:00:00Z", station_ids=STATIONS, opener=None):
    """One capped ERDDAP request per station; durable reservations survive failures.

    Resume the same directory to skip verified captures. Failed requests consume
    their full reservation. No automatic retries or bulk/direct S3 downloads.
    """
    with dataset_lock(Path(directory).resolve(), "gesla-acquisition"):
        return _acquire(metadata_path, directory, start, end, station_ids, opener)


def _acquire(metadata_path, directory, start, end, station_ids, opener):
    from urllib.request import urlopen
    opener = opener or urlopen
    metadata = Path(metadata_path).read_bytes()
    if len(metadata) > 6 * 1024**2:
        raise ValueError("Metadata exceeds 6 MiB")
    selected = selection(metadata, station_ids, start, end)
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    plan = {"gesla_release": RELEASE, "start": start, "end": end,
            "stations": list(station_ids), "metadata_sha256": hashlib.sha256(metadata).hexdigest()}
    ledger_path = directory / "acquisition.json"
    if ledger_path.exists():
        ledger = json.loads(ledger_path.read_text())
        if ledger["plan"] != plan:
            raise ValueError("Existing acquisition has a different plan")
        if ledger["budget_bytes"] != BUDGET or not 0 <= ledger["reserved_bytes"] <= BUDGET:
            raise ValueError("Invalid acquisition budget")
    else:
        ledger = {"plan": plan, "reserved_bytes": 0, "budget_bytes": BUDGET, "files": {}}
    for identity in station_ids:
        path = directory / (identity + ".csv")
        receipt = ledger["files"].get(identity)
        if receipt:
            if not path.is_file() or digest(path) != receipt["sha256"]:
                raise ValueError("Retained capture changed; refusing re-download")
            continue
        if ledger["reserved_bytes"] + PER_REQUEST + 1 > BUDGET:
            raise ValueError("GESLA acquisition budget exhausted")
        ledger["reserved_bytes"] += PER_REQUEST + 1
        atomic_json(ledger_path, ledger)
        url = query_url(identity, start, end)
        partial = path.with_suffix(".partial")
        received = 0
        try:
            with opener(url, timeout=60) as response, partial.open("wb") as output:
                while True:
                    chunk = response.read(min(65536, PER_REQUEST - received + 1))
                    if not chunk:
                        break
                    received += len(chunk)
                    if received > PER_REQUEST:
                        raise ValueError("Station response exceeds byte cap")
                    output.write(chunk)
            # Validate before retaining a successful request or building a bundle.
            list(parse_csv(partial.read_bytes(), selected[identity], start, end))
            partial.replace(path)
            ledger["files"][identity] = {
                "source_url": url, "bytes": received, "sha256": digest(path),
                "retrieved_at": datetime.now(timezone.utc).isoformat(),
            }
            atomic_json(ledger_path, ledger)
        finally:
            partial.unlink(missing_ok=True)
    bundle = directory / "gesla-4.1-bounded.zip"
    if bundle.exists():
        return bundle
    manifest = {**plan, "metadata_url": METADATA, "release_url": DOWNLOADS,
                "attribution": ATTRIBUTION, "acquisition": ledger,
                "station_metadata": selected}
    temporary = bundle.with_suffix(".tmp")
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", dumps(manifest))
            archive.writestr("official-metadata.csv", metadata)
            for identity in station_ids:
                archive.write(directory / (identity + ".csv"), identity + ".csv")
        temporary.replace(bundle)
    finally:
        temporary.unlink(missing_ok=True)
    return bundle


def parse_csv(data, metadata, start, end):
    """Preserve provider flags and raw numeric text; ERDDAP timestamps are UTC."""
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""))
    if reader.fieldnames != list(COLUMNS):
        raise ValueError("Unexpected ERDDAP columns")
    units = next(reader, {})
    if any(units.get(k) != v for k, v in {
        "time": "UTC", "sea_level": "m", "latitude": "degrees_north", "longitude": "degrees_east"
    }.items()):
        raise ValueError("Unexpected observation units")
    count = 0
    for row_number, row in enumerate(reader, 3):
        count += 1
        if count > MAX_ROWS:
            raise ValueError("Station exceeds row cap")
        identity = row["record_id"]
        if (identity != metadata["FILE NAME"] or row["agency_id"] != metadata["CONTRIBUTOR (ABBREVIATED)"]
                or row["station_code"] != metadata["SITE CODE"]
                or row["station_country_code"] != metadata["COUNTRY"]):
            raise ValueError("Observation/station identity mismatch")
        stamp = utc(row["time"])
        if not utc(start) <= stamp < utc(end):
            raise ValueError("Observation outside requested window")
        lat, source_lon = float(row["latitude"]), float(row["longitude"])
        lon = (source_lon + 180) % 360 - 180
        if (not -90 <= lat <= 90 or not 0 <= source_lon <= 360
                or abs(lat - float(metadata["LATITUDE"])) > 0.001
                or abs((lon - float(metadata["LONGITUDE"]) + 180) % 360 - 180) > 0.001):
            raise ValueError("Observation coordinates disagree with metadata")
        qc, analysis = int(row["flag1"]), int(row["flag2"])
        if qc not in range(6) or analysis not in {0, 1}:
            raise ValueError("Invalid quality flag")
        raw = row["sea_level"]
        value = float(raw)
        missing = not math.isfinite(value) or value == float(metadata["NULL VALUE"]) or qc == 5
        observed_at = stamp.isoformat()
        yield {
            "source": "gesla", "gesla_release": RELEASE, "station_id": identity,
            "source_id": identity + "/" + observed_at, "observed_at": observed_at,
            "source_timestamp": row["time"], "source_sea_level": raw,
            "sea_level_m": None if missing else value, "units": "m",
            "qc_flag": qc, "use_in_analysis": analysis,
            "model_eligible": not missing and qc == 1 and analysis == 1,
            "latitude": lat, "longitude": lon, "source_longitude": source_lon,
            "vertical_datum": metadata["DATUM INFORMATION"],
            "station_metadata": metadata, "_source_row": row_number,
            "_record_id": hashlib.sha256((identity + "/" + observed_at).encode()).hexdigest(),
        }
    if not count:
        raise ValueError("No observations returned")


def read_bundle(path):
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        if (len(infos) > 12 or len({i.filename for i in infos}) != len(infos)
                or sum(i.file_size for i in infos) > 30 * 1024**2
                or any(i.file_size > 6 * 1024**2 for i in infos)):
            raise ValueError("Invalid or oversized bundle")
        manifest = json.loads(archive.read("manifest.json"))
        ids = manifest["stations"]
        if set(archive.namelist()) != {"manifest.json", "official-metadata.csv", *(i + ".csv" for i in ids)}:
            raise ValueError("Unexpected bundle members")
        if manifest["gesla_release"] != RELEASE or manifest["attribution"] != ATTRIBUTION:
            raise ValueError("Unreviewed release or attribution")
        metadata = archive.read("official-metadata.csv")
        if hashlib.sha256(metadata).hexdigest() != manifest["metadata_sha256"]:
            raise ValueError("Metadata integrity mismatch")
        selected = selection(metadata, ids, manifest["start"], manifest["end"])
        if selected != manifest["station_metadata"]:
            raise ValueError("Station metadata mismatch")
        records = []
        for identity in ids:
            data = archive.read(identity + ".csv")
            receipt = manifest["acquisition"]["files"][identity]
            if (len(data) > PER_REQUEST or len(data) != receipt["bytes"]
                    or hashlib.sha256(data).hexdigest() != receipt["sha256"]
                    or receipt["source_url"] != query_url(identity, manifest["start"], manifest["end"])):
                raise ValueError("Capture integrity/provenance mismatch")
            for row in parse_csv(data, selected[identity], manifest["start"], manifest["end"]):
                row["source_url"] = receipt["source_url"]
                row["retrieved_at"] = receipt["retrieved_at"]
                records.append(row)
    records.sort(key=lambda r: (r["station_id"], r["observed_at"]))
    unique = []
    duplicates = 0
    for record in records:
        if unique and record["source_id"] == unique[-1]["source_id"]:
            if {k: v for k, v in record.items() if k != "_source_row"} != {
                k: v for k, v in unique[-1].items() if k != "_source_row"
            }:
                raise ValueError("Conflicting duplicate station timestamp")
            duplicates += 1
        else:
            unique.append(record)
    return manifest, unique, duplicates


def gold_rows(records, provenance):
    """Independent contracts; strict model series includes explicit temporal gaps."""
    previous = {}
    for record in records:
        yield "objective1", {"type": "Feature", "geometry": {"type": "Point", "coordinates": [
            record["longitude"], record["latitude"]]}, "properties": record, "provenance": provenance}
        yield "objective3", {"evidence_id": record["_record_id"], "facts": record, "provenance": provenance}
        if record["model_eligible"]:
            identity, stamp = record["station_id"], utc(record["observed_at"])
            gap = (stamp - previous[identity]).total_seconds() if identity in previous else None
            previous[identity] = stamp
            yield "objective4", {
                "station_id": identity, "observed_at": record["observed_at"],
                "sea_level_m": record["sea_level_m"], "units": "m",
                "qc_flag": record["qc_flag"], "use_in_analysis": record["use_in_analysis"],
                "vertical_datum": record["vertical_datum"],
                "station_metadata": record["station_metadata"],
                "seconds_since_previous": gap, "starts_new_segment": gap != 3600,
                "source_record_id": record["_record_id"], "provenance": provenance,
                "interpretation": "historical model input; no prediction, interpolation or datum correction",
            }


def publish(bundle, root):
    root = Path(root).resolve()
    with dataset_lock(root, DATASET):
        # Validate everything before allocating/publishing a new release.
        bronze, bundle_hash, files = retain_bronze(root, DATASET, Path(bundle).resolve())
        manifest, records, duplicates = read_bundle(bronze)
        if {r["station_id"] for r in records if r["model_eligible"]} != set(manifest["stations"]):
            raise ValueError("Every selected station must have model-eligible observations")
        release = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:12]
        silver = root / "silver" / DATASET / release
        gold = root / "gold" / DATASET / release
        silver.mkdir(parents=True)
        gold.mkdir(parents=True)
        provenance = {"dataset": DATASET, "release": release, "contract_version": "gesla-1",
                      "bronze_sha256": bundle_hash, "source_url": BASE, "gesla_release": RELEASE,
                      "attribution": ATTRIBUTION,
                      "coverage": "Selected historical station windows only; no live/global coverage"}
        with (silver / "records.jsonl").open("w", encoding="utf-8") as output:
            for record in records:
                output.write(dumps(record) + "\n")
        from contextlib import ExitStack
        counts = dict.fromkeys(MARTS, 0)
        with ExitStack() as stack:
            outputs = {m: stack.enter_context((gold / (m + ".jsonl")).open("w", encoding="utf-8")) for m in MARTS}
            for mart, row in gold_rows(records, provenance):
                outputs[mart].write(dumps(row) + "\n")
                counts[mart] += 1
        report = {**provenance, "status": "success", "worldwide_live_coverage": False,
                  "accepted": len(records), "duplicates": duplicates, "rejected": 0,
                  "model_excluded": len(records) - counts["objective4"],
                  "stations": manifest["stations"], "window_start": manifest["start"], "window_end_exclusive": manifest["end"],
                  "bronze_files": files, "silver_sha256": digest(silver / "records.jsonl"),
                  "gold_counts": counts, "products": {
                      m: {"path": (gold / (m + ".jsonl")).relative_to(root).as_posix(),
                          "sha256": digest(gold / (m + ".jsonl")), "records": counts[m]} for m in MARTS},
                  "completed_at": datetime.now(timezone.utc).isoformat()}
        atomic_json(silver / "report.json", report)
        verify(root, report=report)
        atomic_json(root / "catalog" / DATASET / "current.json", report)
        return report


def verify(root, *, report=None):
    """Full source replay, byte integrity, counts, lineage and three contract checks."""
    root = Path(root).resolve()
    report = report or json.loads((root / "catalog/gesla/current.json").read_text())
    if (report["dataset"] != DATASET or report["contract_version"] != "gesla-1"
            or report["gesla_release"] != RELEASE or report["attribution"] != ATTRIBUTION
            or report["status"] != "success" or report["source_url"] != BASE):
        raise ValueError("Invalid GESLA contract metadata")
    release, bundle_hash = report["release"], report["bronze_sha256"]
    if (not re.fullmatch(r"[A-Za-z0-9_-]+", release)
            or not re.fullmatch(r"[a-f0-9]{64}", bundle_hash)):
        raise ValueError("Invalid receipt paths")
    from .verify import confined
    silver = confined(root, f"silver/gesla/{release}/records.jsonl", "silver/gesla")
    saved = json.loads(silver.with_name("report.json").read_text())
    if saved != report or digest(silver) != report["silver_sha256"]:
        raise ValueError("Silver/receipt mismatch")
    if len(report["bronze_files"]) != 1:
        raise ValueError("Invalid Bronze manifest")
    file = report["bronze_files"][0]
    if Path(file["name"]).name != file["name"]:
        raise ValueError("Invalid Bronze filename")
    bronze = confined(root, f"bronze/gesla/{bundle_hash}/{file['name']}", "bronze/gesla")
    if (digest(bronze) != file["sha256"] or bronze.stat().st_size != file["bytes"]
            or hashlib.sha256(dumps(report["bronze_files"]).encode()).hexdigest() != bundle_hash):
        raise ValueError("Bronze integrity mismatch")
    manifest, records, duplicates = read_bundle(bronze)
    if (len(records) != report["accepted"] or duplicates != report["duplicates"]
            or manifest["stations"] != report["stations"]):
        raise ValueError("Source count mismatch")
    with silver.open(encoding="utf-8") as stream:
        for record in records:
            if stream.readline() != dumps(record) + "\n":
                raise ValueError("Silver/source mismatch")
        if stream.read(1):
            raise ValueError("Extra Silver records")
    provenance = {k: report[k] for k in ("dataset", "release", "contract_version", "bronze_sha256",
                                       "source_url", "gesla_release", "attribution", "coverage")}
    from contextlib import ExitStack
    counts = dict.fromkeys(MARTS, 0)
    with ExitStack() as stack:
        streams = {}
        for mart in MARTS:
            product = report["products"][mart]
            path = confined(root, product["path"], f"gold/gesla/{release}")
            if digest(path) != product["sha256"]:
                raise ValueError("Gold integrity mismatch")
            streams[mart] = stack.enter_context(path.open(encoding="utf-8"))
        for mart, expected in gold_rows(records, provenance):
            if streams[mart].readline() != dumps(expected) + "\n":
                raise ValueError("Gold contract/source mismatch")
            counts[mart] += 1
        if any(s.read(1) for s in streams.values()) or counts != report["gold_counts"]:
            raise ValueError("Gold count mismatch")
        if any(counts[m] != report["products"][m]["records"] for m in MARTS):
            raise ValueError("Product count mismatch")
    return {"verified": True, "stations": len(manifest["stations"]), "accepted": len(records),
            "gold_counts": counts, "model_excluded": len(records) - counts["objective4"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    download = sub.add_parser("acquire")
    download.add_argument("metadata", type=Path)
    download.add_argument("directory", type=Path)
    download.add_argument("--start", default="2018-01-01T00:00:00Z")
    download.add_argument("--end", default="2019-01-01T00:00:00Z")
    build = sub.add_parser("publish")
    build.add_argument("bundle", type=Path)
    build.add_argument("root", type=Path)
    audit = sub.add_parser("verify")
    audit.add_argument("root", type=Path)
    args = parser.parse_args()
    if args.command == "acquire":
        print(acquire(args.metadata, args.directory, start=args.start, end=args.end))
    elif args.command == "publish":
        result = publish(args.bundle, args.root)
        print(dumps({k: result[k] for k in ("status", "accepted", "gold_counts", "model_excluded")}))
    else:
        print(dumps(verify(args.root)))


if __name__ == "__main__":
    main()
