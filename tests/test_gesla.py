"""Synthetic edge cases; no network, SQL, credentials or production data."""
import csv
import io
import json
import zipfile
from urllib.parse import unquote

import pytest

from backend.marine_data.platform import gesla as g


def metadata_bytes():
    rows = [{"FILE NAME": identity, "SITE NAME": "Synthetic test station",
             "SITE CODE": "TEST", "COUNTRY": "IND", "CONTRIBUTOR (ABBREVIATED)": "UHSLC_FD",
             "LATITUDE": "10", "LONGITUDE": "-10", "DATUM INFORMATION": "Unspecified",
             "TIME ZONE HOURS": "5.5", "NULL VALUE": "-99.9999", "ORGINATOR": "Synthetic",
             "OVERALL RECORD QUALITY": "No obvious issues"} for identity in g.STATIONS]
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode()


def csv_bytes(identity, values=None):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(g.COLUMNS)
    writer.writerow(["UTC", "m", "", "", "", "", "", "", "", "degrees_north", "degrees_east"])
    # Deliberately unsorted with missing, unreviewed and interpolated observations.
    values = values if values is not None else [
        ("05", "1.5", 1, 1), ("00", "1.0", 1, 1), ("01", "1.1", 2, 1),
        ("02", "1.2", 0, 1), ("03", "-99.9999", 5, 0), ("04", "1.4", 3, 0),
    ]
    for hour, value, qc, use in values:
        writer.writerow([f"2018-01-01T{hour}:00:00Z", value, qc, use, identity,
                         "Synthetic test station", "TEST", "IND", "UHSLC_FD", "10", "350"])
    return stream.getvalue().encode()


def acquire(tmp_path, values=None):
    metadata = tmp_path / "metadata.csv"
    metadata.write_bytes(metadata_bytes())
    calls = []

    def opener(url, timeout):
        calls.append(url)
        identity = unquote(url).split('record_id="')[1].split('"')[0]
        return io.BytesIO(csv_bytes(identity, values))

    bundle = g.acquire(metadata, tmp_path / "raw", opener=opener)
    return bundle, metadata, opener, calls


def test_bounded_capture_resume_skips_verified_objects(tmp_path):
    bundle, metadata, opener, calls = acquire(tmp_path)
    before = bundle.read_bytes()
    assert g.acquire(metadata, tmp_path / "raw", opener=opener) == bundle
    assert len(calls) == 7 and bundle.read_bytes() == before
    ledger = json.loads((tmp_path / "raw/acquisition.json").read_text())
    assert ledger["reserved_bytes"] == 7 * (g.PER_REQUEST + 1) <= g.BUDGET
    assert all("time%3E" not in url and "2019-01-01" in url for url in calls)


def test_medallion_replay_and_independent_contracts(tmp_path):
    bundle, *_ = acquire(tmp_path)
    root = tmp_path / "products"
    report = g.publish(bundle, root)
    assert report["accepted"] == 42
    assert report["gold_counts"] == {"objective1": 42, "objective3": 42, "objective4": 14}
    assert g.verify(root)["verified"]
    model = [json.loads(line) for line in (root / report["products"]["objective4"]["path"]).read_text().splitlines()]
    assert [(r["station_id"], r["observed_at"]) for r in model] == sorted((r["station_id"], r["observed_at"]) for r in model)
    assert all(r["qc_flag"] == r["use_in_analysis"] == 1 for r in model)
    assert model[0]["seconds_since_previous"] is None
    assert model[1]["seconds_since_previous"] == 18000 and model[1]["starts_new_segment"]
    assert model[0]["vertical_datum"] == "Unspecified"
    # ERDDAP UTC must not be converted again using source-file timezone metadata.
    assert model[0]["observed_at"] == "2018-01-01T00:00:00+00:00"
    silver = [json.loads(s) for s in (root / "silver/gesla" / report["release"] / "records.jsonl").read_text().splitlines()]
    assert silver[3]["sea_level_m"] is None and silver[3]["source_sea_level"] == "-99.9999"
    assert all(r["longitude"] == -10 and r["source_longitude"] == 350 for r in silver)
    replay = g.publish(bundle, root)
    assert replay["silver_sha256"] == report["silver_sha256"]
    assert replay["bronze_sha256"] == report["bronze_sha256"]
    assert len({v["sha256"] for v in report["products"].values()}) == 3


@pytest.mark.parametrize("change", ["units", "identity", "flags", "time", "coordinates"])
def test_source_contract_fails_closed(change):
    identity = g.STATIONS[0]
    data = csv_bytes(identity).decode()
    old, new = {"units": ("UTC,m,", "UTC,cm,"), "identity": (identity, "wrong"),
                "flags": ("1.5,1,1", "1.5,8,1"), "time": ("2018-", "2020-"),
                "coordinates": (",10,350", ",99,350")}[change]
    meta = g.selection(metadata_bytes(), g.STATIONS, "2018-01-01T00:00:00Z", "2019-01-01T00:00:00Z")[identity]
    with pytest.raises(ValueError):
        list(g.parse_csv(data.replace(old, new).encode(), meta, "2018-01-01T00:00:00Z", "2019-01-01T00:00:00Z"))


def test_conflicting_duplicates_do_not_replace_current(tmp_path):
    bundle, *_ = acquire(tmp_path)
    root = tmp_path / "products"
    g.publish(bundle, root)
    pointer = root / "catalog/gesla/current.json"
    before = pointer.read_bytes()
    other = tmp_path / "other"
    other.mkdir()
    bad, *_ = acquire(other, [("00", "1", 1, 1), ("00", "2", 1, 1)])
    with pytest.raises(ValueError, match="Conflicting duplicate"):
        g.publish(bad, root)
    assert pointer.read_bytes() == before


def test_identical_duplicates_are_counted(tmp_path):
    bundle, *_ = acquire(tmp_path, [("00", "1", 1, 1)] * 2)
    report = g.publish(bundle, tmp_path / "products")
    assert report["duplicates"] == report["accepted"] == 7


def test_budget_failure_is_durable(tmp_path, monkeypatch):
    path = tmp_path / "metadata.csv"
    path.write_bytes(metadata_bytes())
    monkeypatch.setattr(g, "PER_REQUEST", 100)
    monkeypatch.setattr(g, "BUDGET", 101)
    calls = []
    def oversized(url, timeout):
        calls.append(url)
        return io.BytesIO(b"x" * 102)
    with pytest.raises(ValueError, match="byte cap"):
        g.acquire(path, tmp_path / "raw", opener=oversized)
    with pytest.raises(ValueError, match="budget"):
        g.acquire(path, tmp_path / "raw", opener=oversized)
    assert len(calls) == 1
    assert not list((tmp_path / "raw").glob("*.partial"))


def test_unreviewed_licence_and_station_count_rejected():
    for data, ids in [(metadata_bytes().replace(b"UHSLC_FD", b"CMEMS"), g.STATIONS),
                      (metadata_bytes(), g.STATIONS[:4])]:
        with pytest.raises(ValueError):
            g.selection(data, ids, "2018-01-01T00:00:00Z", "2019-01-01T00:00:00Z")


def test_tampering_detected_and_existing_api_registry_unchanged(tmp_path):
    from backend.marine_data.platform.adapters import DATASETS
    assert "gesla" not in DATASETS
    bundle, *_ = acquire(tmp_path)
    root = tmp_path / "products"
    report = g.publish(bundle, root)
    path = root / report["products"]["objective4"]["path"]
    path.write_text("{}\n")
    with pytest.raises(ValueError, match="Gold integrity"):
        g.verify(root)


def test_bad_bundle_members_rejected(tmp_path):
    bundle, *_ = acquire(tmp_path)
    with zipfile.ZipFile(bundle, "a") as archive:
        archive.writestr("../escape", "untrusted")
    with pytest.raises(ValueError):
        g.read_bundle(bundle)
