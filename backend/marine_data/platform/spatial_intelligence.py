"""Additive local spatial evidence products for Objectives 1, 3 and 4.

Academic simulation only. Unknown coverage, geometry or freshness never means safe.
The frozen SQL, existing APIs, core dataset catalog and cloud ledger are untouched.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import re
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin
from uuid import uuid4

from backend.marine_data.platform.pipeline import (
    MARTS, atomic_json, dataset_lock, digest, dumps, retain_bronze,
)
from backend.marine_data.platform.spatial_sources import SOURCES, BLOCKERS, acquire

KINDS = {"protected_area", "ecological_zone", "pssa", "historical_oil_spill",
         "security_advisory", "piracy_warning", "navigational_warning", "chart_feature"}
LEGAL = {"designation", "advisory", "historical", "chart_context", "restricted"}


def instant(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Timestamp must include a timezone")
    return dt.astimezone(timezone.utc)


def geometry_checked(value):
    """WGS84 only; no silent repair, geocoding, buffering or dateline guessing."""
    from shapely.geometry import shape

    if value is None:
        return None
    if "crs" in value:
        raise ValueError("Legacy CRS is not permitted; require RFC7946 WGS84")
    if value.get("type") not in {"Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon"}:
        raise ValueError("Unsupported geometry type")

    def coordinates(items):
        if not isinstance(items, (list, tuple)) or not items:
            raise ValueError("Empty coordinates")
        if isinstance(items[0], (int, float)):
            if len(items) != 2 or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in items):
                raise ValueError("Require finite two-dimensional coordinates")
            if not (-180 <= items[0] <= 180 and -90 <= items[1] <= 90):
                raise ValueError("Coordinates outside WGS84 bounds")
        else:
            for item in items:
                coordinates(item)
            if isinstance(items[0][0], (int, float)) and value["type"] != "MultiPoint":
                if any(abs(a[0] - b[0]) > 180 for a, b in zip(items, items[1:])):
                    raise ValueError("Antimeridian crossing must be explicitly split")

    coordinates(value.get("coordinates"))
    result = shape(value)
    if result.is_empty or not result.is_valid:
        raise ValueError("Invalid geometry; no automatic repair")
    return result


def validate(record):
    for field in ("id", "title", "kind", "legal_status", "geometry_precision", "source_url"):
        if not isinstance(record.get(field), str) or not record[field].strip():
            raise ValueError("Missing record field: " + field)
    if record["kind"] not in KINDS or record["legal_status"] not in LEGAL:
        raise ValueError("Unknown kind or legal status")
    if not record["source_url"].startswith("https://"):
        raise ValueError("HTTPS provenance required")
    if record.get("status") not in {"active", "cancelled", "unknown", "historical"}:
        raise ValueError("Explicit source status required")
    for field in ("published_at", "effective_at", "expires_at", "cancelled_at"):
        if field not in record:
            raise ValueError("Explicit nullable timestamp required: " + field)
        if record[field] is not None:
            instant(record[field])
    if record["effective_at"] and record["expires_at"] and instant(record["expires_at"]) <= instant(record["effective_at"]):
        raise ValueError("Expiry must follow effective time")
    geometry = geometry_checked(record.get("geometry"))
    if record["legal_status"] == "restricted":
        if (geometry is None or geometry.geom_type not in {"Polygon", "MultiPolygon"}
                or record["geometry_precision"] != "source_boundary"
                or not record.get("legal_basis_url", "").startswith("https://")
                or not record.get("restriction_scope")):
            raise ValueError("Restrictions require source boundary, legal authority and applicability")
    return record


def temporal_state(record, at, retrieved_at, max_age_hours=24):
    if not math.isfinite(max_age_hours) or max_age_hours <= 0:
        raise ValueError("Freshness horizon must be positive and finite")
    at, fetched = instant(at), instant(retrieved_at)
    if record.get("cancelled_at") and instant(record["cancelled_at"]) <= at:
        return "cancelled"
    if record["status"] == "cancelled":
        return "cancelled" if at >= fetched else "unknown"
    if record["kind"] == "historical_oil_spill":
        return "historical"
    if record.get("expires_at") and at >= instant(record["expires_at"]):
        return "expired"
    if record.get("effective_at") and at < instant(record["effective_at"]):
        return "not_yet_effective"
    if at < fetched:
        return "unknown"
    if at - fetched > timedelta(hours=max_age_hours):
        return "stale"
    if record["status"] != "active" or not record.get("effective_at") or not record.get("expires_at"):
        return "unknown"
    return "active"


def intersections(route, records, *, at, retrieved_at, max_age_hours=24):
    """Planar intersections of explicitly segmented WGS84 routes, including touches.

    No metric buffer or geodesic claim. Route densification/projection and vessel
    applicability require a consumer policy. Every result retains uncertainty.
    """
    track = geometry_checked(route)
    if track is None or track.geom_type not in {"LineString", "MultiLineString", "Point"}:
        raise ValueError("Route must be a point or explicitly segmented line")
    results = []
    for record in records:
        validate(record)
        geometry = geometry_checked(record.get("geometry"))
        state = temporal_state(record, at, retrieved_at, max_age_hours)
        hit = None if geometry is None else track.intersects(geometry)
        interpretation = "no_intersection_in_supplied_geometry"
        if hit is None:
            interpretation = "unknown_extent_requires_review"
        elif hit:
            interpretation = {
                "restricted": "restriction_requires_applicability_review",
                "advisory": "advisory_intersection",
                "designation": "environmental_designation_intersection",
                "historical": "historical_incident_point_intersection",
                "chart_context": "chart_context_intersection",
            }[record["legal_status"]]
        results.append({"id": record["id"], "intersects": hit, "temporal_state": state,
                        "legal_status": record["legal_status"], "interpretation": interpretation,
                        "current_restriction_candidate": bool(hit and state == "active" and record["legal_status"] == "restricted"),
                        "source_url": record["source_url"]})
    return {"assessment": "incomplete_evidence_not_navigation_clearance",
            "safe_passage": None, "evaluated_at": at, "results": results}


class HTMLFacts(HTMLParser):
    """Small structural parser for official list items and advisory table cells."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lists, self.rows, self.texts = [], [], []
        self.item = None
        self.row = None
        self.cell = None
        self.href = None

    def handle_starttag(self, tag, attrs):
        if tag == "li":
            self.item = []
        if tag == "tr":
            self.row = []
            self.href = None
        if tag == "td":
            self.cell = []
        if tag == "a" and self.row is not None:
            self.href = dict(attrs).get("href") or self.href

    def handle_data(self, data):
        self.texts.append(data)
        if self.item is not None:
            self.item.append(data)
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag == "li" and self.item is not None:
            self.lists.append(" ".join(" ".join(self.item).split()))
            self.item = None
        if tag == "td" and self.cell is not None and self.row is not None:
            self.row.append(" ".join(" ".join(self.cell).split()))
            self.cell = None
        if tag == "tr" and self.row is not None:
            self.rows.append((self.row, self.href))
            self.row = None


def base_record(key, identity, title, kind, legal, url):
    return {"id": key + ":" + str(identity), "title": title, "kind": kind,
            "legal_status": legal, "source_url": url, "status": "unknown",
            "geometry": None, "geometry_precision": "unknown_extent",
            "published_at": None, "effective_at": None, "expires_at": None,
            "cancelled_at": None, "source_attributes": {}}


def normalize(key, path, spec, limit=25):
    if not 1 <= limit <= 100:
        raise ValueError("Record limit must be 1..100")
    text = path.read_text(encoding="utf-8-sig")
    fmt, url = spec["format"], spec["url"]
    records = []
    if fmt == "incident_csv":
        reader = csv.DictReader(io.StringIO(text, newline=""))
        if not {"id", "open_date", "name", "lat", "lon", "threat"}.issubset(reader.fieldnames or []):
            raise ValueError("IncidentNews schema changed")
        for row in reader:
            if row["threat"] != "Oil":
                continue
            r = base_record(key, row["id"], row["name"], "historical_oil_spill", "historical", "https://incidentnews.noaa.gov/incident/" + row["id"])
            r.update(status="historical", source_attributes=row,
                     event_date=row["open_date"], event_date_meaning="NOAA notification date; pre-1985 may be source spill date")
            if row["lat"] and row["lon"]:
                r.update(geometry={"type": "Point", "coordinates": [float(row["lon"]), float(row["lat"])]}, geometry_precision="approximate_incident_point_not_spill_extent")
            records.append(r)
            if len(records) == limit:
                break
    elif fmt == "geojson":
        data = json.loads(text)
        if data.get("type") != "FeatureCollection" or "crs" in data:
            raise ValueError("Expected RFC7946 FeatureCollection")
        for i, feature in enumerate(data["features"][:limit]):
            props = feature.get("properties") or {}
            kind, legal = {"chart": ("chart_feature", "chart_context"), "ecological_zones": ("ecological_zone", "designation")}.get(key, ("protected_area", "designation"))
            r = base_record(key, feature.get("id", i), str(props.get("NAME") or props.get("OBJNAM") or props.get("NMS_Name") or props.get("SANCTUARY") or f"{key} source feature {i}"), kind, legal, url)
            r.update(geometry=feature.get("geometry"), geometry_precision="source_boundary", source_attributes=props)
            records.append(r)
    elif fmt in {"pssa_html", "marad_html", "ukho_html"}:
        html = HTMLFacts()
        html.feed(text)
        if fmt == "pssa_html":
            # Designation facts only. Years are not invented effective timestamps.
            for item in html.lists:
                if re.search(r"\((?:[^()]*)\b(?:19|20)\d{2}\)", item):
                    r = base_record(key, hashlib.sha256(item.encode()).hexdigest()[:16], item, "pssa", "designation", url)
                    r["designation_year"] = re.findall(r"\b(?:19|20)\d{2}\b", item)[-1]
                    records.append(r)
        elif fmt == "ukho_html":
            for cells, _ in html.rows:
                if len(cells) < 4 or not re.fullmatch(r"NAVAREA I \d+/\d{2}", cells[1]):
                    continue
                r = base_record(key, cells[1], cells[1], "navigational_warning", "advisory", url)
                r.update(published_at=datetime.strptime(cells[2], "%d%H%M UTC %b %y").replace(tzinfo=timezone.utc).isoformat(),
                         source_attributes={"description": cells[3], "date_time_group": cells[2]},
                         status="active")
                records.append(r)
        else:
            for cells, href in html.rows:
                if len(cells) != 4 or cells[1].lower() not in {"active", "cancelled"}:
                    continue
                title, status, effective, expiry = cells
                kind = "piracy_warning" if "piracy" in title.lower() else "security_advisory"
                r = base_record(key, title[:8], title, kind, "advisory", urljoin(url, href or ""))
                r.update(status=status.lower(), effective_at=datetime.strptime(effective, "%m/%d/%Y").replace(tzinfo=timezone.utc).isoformat(),
                         expires_at=datetime.strptime(expiry, "%m/%d/%Y").replace(tzinfo=timezone.utc).isoformat(),
                         date_precision="day; conservative UTC start-of-day expiry; source timezone unspecified")
                records.append(r)
        records = records[:limit]
    elif fmt == "nga_json":
        data = json.loads(text)
        for row in data["broadcast-warn"][:limit]:
            identity = str(row["msgYear"]) + "-" + str(row["msgNumber"]) + "-" + str(row["navArea"])
            r = base_record(key, identity, "NAVAREA " + identity, "navigational_warning", "advisory", url)
            r.update(source_attributes=row)
            # Unknown until source timestamp/status format has been verified.
            records.append(r)
    elif fmt == "reviewed_json":
        data = json.loads(text)
        if data.get("contract_version") != "spatial-1":
            raise ValueError("Unknown reviewed import contract")
        records = data["records"]
        if len(records) > limit:
            raise ValueError("Reviewed import exceeds explicit record bound")
    else:
        raise ValueError("Unsupported source format")
    if not records:
        raise ValueError("No source records; cannot publish empty success")
    identities = set()
    for record in records:
        validate(record)
        if record["id"] in identities:
            raise ValueError("Duplicate source identity")
        identities.add(record["id"])
    return records


def publish(root, key, source, receipt, *, limit=25):
    """Reuse platform locks, content-addressed Bronze and atomic publication.

    Separate namespace prevents replacement of any completed Objective 2 release.
    Source bytes AND acquisition metadata are retained and hashed in Bronze.
    """
    root, source = Path(root), Path(source)
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,50}", key):
        raise ValueError("Invalid source key")
    spec = receipt["source"]
    for name in ("url", "publisher", "license", "license_url", "coverage", "cadence", "format"):
        if not isinstance(spec.get(name), str) or not spec[name].strip():
            raise ValueError("Missing source metadata: " + name)
    if not spec["url"].startswith("https://") or not spec["license_url"].startswith("https://"):
        raise ValueError("HTTPS source and licence URLs required")
    instant(receipt["retrieved_at"])
    if (source.stat().st_size > 6_000_000 or source.stat().st_size != receipt["bytes"]
            or digest(source) != receipt["sha256"]):
        raise ValueError("Source bound/checksum failure")
    dataset = "spatial_" + key
    with dataset_lock(root, dataset):
        bronze, bundle, files = retain_bronze(root, dataset, source)
        metadata_name = hashlib.sha256(dumps(receipt).encode()).hexdigest() + ".json"
        metadata = root / "raw" / "spatial" / "receipts" / metadata_name
        atomic_json(metadata, receipt)
        _, metadata_bundle, metadata_files = retain_bronze(root, dataset + "_metadata", metadata)
        records = normalize(key, bronze, spec, limit)
        release = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:12]
        silver = root / "silver" / dataset / release
        gold = root / "gold" / dataset / release
        silver.mkdir(parents=True)
        gold.mkdir(parents=True)
        provenance = {**receipt, "bronze_sha256": bundle, "metadata_bronze_sha256": metadata_bundle,
                      "contract_version": "spatial-1", "release": release}
        paths = {"silver": silver / "records.jsonl", **{mart: gold / (mart + ".jsonl") for mart in MARTS}}
        products = {k: [] for k in paths}
        for record in records:
            products["silver"].append(record)
            products["objective1"].append({"type": "Feature", "id": record["id"], "geometry": record["geometry"], "properties": record, "provenance": provenance})
            products["objective3"].append({"evidence_id": record["id"], "facts": record, "provenance": provenance})
            products["objective4"].append({"evidence": record, "legal_status": record["legal_status"], "requires_review": True, "provenance": provenance})
        for name, path in paths.items():
            path.write_text("".join(dumps(row) + "\n" for row in products[name]), encoding="utf-8")
        report = {"status": "success", "dataset": dataset, "release": release,
                  "contract_version": "spatial-1", "records": len(records),
                  "geometry_records": sum(r["geometry"] is not None for r in records),
                  "coverage": spec["coverage"], "retrieved_at": receipt["retrieved_at"],
                  "worldwide_live_coverage": False, "live_oil_spill_detection": False,
                  "certified_navigation": False, "bronze_files": files,
                  "metadata_bronze_files": metadata_files, "provenance": provenance,
                  "products": {k: {"path": str(p.relative_to(root)), "sha256": digest(p), "records": len(records)} for k, p in paths.items()}}
        atomic_json(silver / "report.json", report)
        atomic_json(root / "catalog" / dataset / "current.json", report)
        return report


def verify(root):
    """Read-only verification of all current spatial products and both Bronze bundles."""
    root = Path(root).resolve()
    reports = []
    for catalog in sorted((root / "catalog").glob("spatial_*/current.json")):
        report = json.loads(catalog.read_text(encoding="utf-8"))
        for product in report["products"].values():
            path = (root / product["path"]).resolve()
            if not path.is_relative_to(root) or digest(path) != product["sha256"]:
                raise ValueError("Product path/checksum verification failed")
            rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
            if len(rows) != product["records"]:
                raise ValueError("Product count verification failed")
        for dataset, bundle_key, files_key in (
            (report["dataset"], "bronze_sha256", "bronze_files"),
            (report["dataset"] + "_metadata", "metadata_bronze_sha256", "metadata_bronze_files"),
        ):
            files = report[files_key]
            bundle = report["provenance"][bundle_key]
            if hashlib.sha256(dumps(files).encode()).hexdigest() != bundle:
                raise ValueError("Bronze manifest checksum verification failed")
            for file in files:
                path = (root / "bronze" / dataset / bundle / file["name"]).resolve()
                if not path.is_relative_to(root) or digest(path) != file["sha256"] or path.stat().st_size != file["bytes"]:
                    raise ValueError("Bronze checksum verification failed")
        reports.append({"dataset": report["dataset"], "records": report["records"],
                        "geometry_records": report["geometry_records"],
                        "retrieved_at": report["retrieved_at"],
                        "source_sha256": report["provenance"]["sha256"],
                        "source_url": report["provenance"]["source"]["url"],
                        "coverage": report["coverage"]})
    if not reports:
        raise ValueError("No spatial releases to verify")
    return {"status": "verified", "releases": reports,
            "verified_at": datetime.now(timezone.utc).isoformat(),
            "scope": "Local source/receipt/product hashes and row counts; not provider truth or navigation certification"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "acquire", "publish", "intersect", "verify"))
    parser.add_argument("--source", choices=tuple(SOURCES))
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--records", type=Path)
    parser.add_argument("--receipt", type=Path)
    parser.add_argument("--key", default="reviewed")
    parser.add_argument("--route", type=Path)
    parser.add_argument("--at")
    parser.add_argument("--max-age-hours", type=float, default=24)
    args = parser.parse_args()
    if args.command == "plan":
        print(dumps({"sources": SOURCES, "blockers": BLOCKERS}))
    elif args.command == "verify":
        print(dumps(verify(args.data_root)))
    elif args.command == "acquire":
        if not args.source:
            parser.error("acquire requires --source")
        path, receipt = acquire(args.data_root, args.source, refresh=args.refresh)
        print(dumps(publish(args.data_root, args.source, path, receipt)))
    elif args.command == "publish":
        if not args.records or not args.receipt:
            parser.error("publish requires --records and --receipt")
        print(dumps(publish(args.data_root, args.key, args.records, json.loads(args.receipt.read_text(encoding="utf-8")))))
    else:
        if not all((args.records, args.receipt, args.route, args.at)):
            parser.error("intersect requires --records (Silver JSONL), --receipt, --route and --at")
        records = [json.loads(line) for line in args.records.read_text(encoding="utf-8").splitlines()]
        receipt = json.loads(args.receipt.read_text(encoding="utf-8"))
        print(dumps(intersections(json.loads(args.route.read_text(encoding="utf-8")), records,
                                 at=args.at, retrieved_at=receipt["retrieved_at"], max_age_hours=args.max_age_hours)))


if __name__ == "__main__":
    main()
