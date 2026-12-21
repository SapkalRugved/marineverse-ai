"""Synthetic adversarial cases; genuine acquisition evidence is documented separately."""
import copy
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from backend.marine_data.platform.pipeline import digest
from backend.marine_data.platform.spatial_intelligence import (
    base_record, geometry_checked, intersections, normalize, publish,
    temporal_state, validate, verify,
)
from backend.marine_data.platform.spatial_sources import SOURCES, acquire

NOW = "2026-12-21T12:00:00+00:00"
POLYGON = {"type": "Polygon", "coordinates": [[[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]]]}
ROUTE = {"type": "LineString", "coordinates": [[-1, 1], [3, 1]]}


def record():
    r = base_record("test", "1", "Synthetic advisory", "security_advisory", "advisory", "https://example.org/advisory")
    r.update(geometry=copy.deepcopy(POLYGON), geometry_precision="source_boundary", status="active",
             effective_at="2026-12-20T00:00:00Z", expires_at="2026-12-23T00:00:00Z")
    return r


def receipt(path):
    return {"source": {"url": "https://example.org/reviewed", "publisher": "Synthetic test",
                       "license": "Test fixture", "license_url": "https://example.org/license",
                       "coverage": "Synthetic fixture only", "cadence": "Static", "format": "reviewed_json"},
            "retrieved_at": NOW, "sha256": digest(path), "bytes": path.stat().st_size}


def input_file(tmp_path):
    p = tmp_path / "reviewed.json"
    p.write_text(json.dumps({"contract_version": "spatial-1", "records": [record()]}))
    return p


def test_independent_products_and_failed_publish_preserves_catalog(tmp_path):
    p = input_file(tmp_path)
    root = tmp_path / "data"
    result = publish(root, "reviewed", p, receipt(p))
    assert result["records"] == 1
    assert result["certified_navigation"] is False
    assert set(result["products"]) == {"silver", "objective1", "objective3", "objective4"}
    for product in result["products"].values():
        assert digest(root / product["path"]) == product["sha256"]
    twin = json.loads((root / result["products"]["objective1"]["path"]).read_text())
    assert twin["geometry"] == POLYGON
    assert twin["provenance"]["source"]["license"] == "Test fixture"
    catalog = root / "catalog/spatial_reviewed/current.json"
    before = catalog.read_bytes()
    p.write_text('{"contract_version":"spatial-1","records":[]}')
    with pytest.raises(ValueError, match="No source records"):
        publish(root, "reviewed", p, receipt(p))
    assert catalog.read_bytes() == before
    assert len(list((root / "bronze/spatial_reviewed").glob("*/*"))) == 2
    assert verify(root)["status"] == "verified"
    (root / result["products"]["objective4"]["path"]).write_text("tampered")
    with pytest.raises(ValueError, match="checksum"):
        verify(root)


@pytest.mark.parametrize("change,state", [
    ({}, "active"), ({"expires_at": NOW}, "expired"),
    ({"effective_at": "2026-12-22T00:00:00Z"}, "not_yet_effective"),
    ({"status": "cancelled"}, "cancelled"), ({"cancelled_at": NOW}, "cancelled"),
    ({"expires_at": None}, "unknown"), ({"status": "unknown"}, "unknown"),
    ({"kind": "historical_oil_spill"}, "historical"),
])
def test_temporal_states(change, state):
    r = record(); r.update(change)
    assert temporal_state(r, NOW, NOW) == state


def test_stale_and_future_receipt():
    assert temporal_state(record(), NOW, "2026-12-19T00:00:00Z") == "stale"
    assert temporal_state(record(), NOW, "2026-12-22T00:00:00Z") == "unknown"
    with pytest.raises(ValueError):
        temporal_state(record(), NOW, NOW, float("nan"))


def test_advisory_is_not_legal_restriction_and_missing_extent_not_safe():
    r = record()
    result = intersections(ROUTE, [r], at=NOW, retrieved_at=NOW)
    assert result["safe_passage"] is None
    assert result["results"][0]["intersects"] is True
    assert not result["results"][0]["current_restriction_candidate"]
    r["geometry"] = None
    assert intersections(ROUTE, [r], at=NOW, retrieved_at=NOW)["results"][0]["intersects"] is None


def test_legal_restriction_requires_authority_and_freshness():
    r = record(); r["legal_status"] = "restricted"
    with pytest.raises(ValueError, match="legal authority"):
        validate(r)
    r.update(legal_basis_url="https://example.org/law", restriction_scope="Synthetic vessel class")
    assert intersections(ROUTE, [r], at=NOW, retrieved_at=NOW)["results"][0]["current_restriction_candidate"]
    r["expires_at"] = NOW
    assert not intersections(ROUTE, [r], at=NOW, retrieved_at=NOW)["results"][0]["current_restriction_candidate"]


def test_holes_boundaries_and_multigeometry():
    r = record()
    r["geometry"]["coordinates"].append([[0.5, 0.5], [0.5, 1.5], [1.5, 1.5], [1.5, 0.5], [0.5, 0.5]])
    def hit(x, y):
        return intersections({"type": "Point", "coordinates": [x, y]}, [r], at=NOW, retrieved_at=NOW)["results"][0]["intersects"]
    assert not hit(1, 1)
    assert hit(0, 1)  # Boundary contact counts.
    r["geometry"] = {"type": "MultiPolygon", "coordinates": [r["geometry"]["coordinates"]]}
    assert hit(0.25, 1)


@pytest.mark.parametrize("geometry", [
    {"type": "Point", "coordinates": [181, 1]},
    {"type": "Point", "coordinates": [1, float("nan")]},
    {"type": "Point", "coordinates": [1, 2, 3]},
    {"type": "LineString", "coordinates": [[179, 0], [-179, 0]]},
    {"type": "Polygon", "coordinates": [[[0, 0], [2, 2], [0, 2], [2, 0], [0, 0]]]},
])
def test_reject_unsafe_geometry(geometry):
    with pytest.raises(ValueError):
        geometry_checked(geometry)


def test_split_antimeridian():
    r = record(); r["geometry"] = {"type": "Point", "coordinates": [179.5, 0]}
    route = {"type": "MultiLineString", "coordinates": [[[179, 0], [180, 0]], [[-180, 0], [-179, 0]]]}
    assert intersections(route, [r], at=NOW, retrieved_at=NOW)["results"][0]["intersects"]


def test_csv_filters_chemical_and_keeps_date_meaning(tmp_path):
    p = tmp_path / "source"
    p.write_text("id,open_date,name,lat,lon,threat\n1,2000-01-01,Test,1,2,Chemical\n2,2000-01-02,Test oil,3,4,Oil\n")
    rows = normalize("oil_spills", p, SOURCES["oil_spills"])
    assert len(rows) == 1
    assert rows[0]["geometry"]["coordinates"] == [4, 3]
    assert rows[0]["published_at"] is None
    assert rows[0]["event_date"] == "2000-01-02"


def test_marad_dates_and_cancellation(tmp_path):
    p = tmp_path / "source"
    p.write_text('<table><tr><td><a href="/msci/test">2026-001-Piracy test</a></td><td>Cancelled</td><td>01/01/2026</td><td>02/01/2026</td></tr></table>')
    r = normalize("marad", p, SOURCES["marad"])[0]
    assert r["kind"] == "piracy_warning"
    assert r["status"] == "cancelled"
    assert r["geometry"] is None
    assert r["expires_at"] == "2026-02-01T00:00:00+00:00"


def test_pssa_and_navarea_parsers(tmp_path):
    p = tmp_path / "source"
    p.write_text('<ul><li>Test Sea (2001)</li><li>Contact</li></ul>')
    assert normalize("pssa", p, SOURCES["pssa"])[0]["legal_status"] == "designation"
    p.write_text('<table><tr><td>123</td><td>NAVAREA I 123/26</td><td>210442 UTC Dec 26</td><td>Synthetic warning</td></tr></table>')
    r = normalize("navarea_i", p, SOURCES["navarea_i"])[0]
    assert r["published_at"] == "2026-12-21T04:42:00+00:00"
    assert r["expires_at"] is None


def response(chunks):
    r = Mock()
    r.__enter__ = Mock(return_value=r)
    r.__exit__ = Mock(return_value=False)
    r.status_code = 200
    r.headers = {}
    r.iter_content.return_value = iter(chunks)
    return r


def test_download_checkpoint_skips_network_and_detects_tamper(tmp_path):
    session = Mock(); session.get.return_value = response([b"test"])
    p, first = acquire(tmp_path, "pssa", session=session)
    assert acquire(tmp_path, "pssa", session=session)[1] == first
    assert session.get.call_count == 1
    p.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="checksum"):
        acquire(tmp_path, "pssa", session=session)


def test_download_budget_failure_preserves_previous_checkpoint(tmp_path, monkeypatch):
    session = Mock(); session.get.return_value = response([b"test"])
    _, first = acquire(tmp_path, "pssa", session=session)
    monkeypatch.setitem(SOURCES["pssa"], "max_bytes", 3)
    session.get.return_value = response([b"over"])
    with pytest.raises(ValueError, match="budget"):
        acquire(tmp_path, "pssa", session=session, refresh=True)
    directory = tmp_path / "raw/spatial/pssa"
    assert json.loads((directory / "checkpoint.json").read_text())["sha256"] == first["sha256"]
    assert (directory / "last_failure.json").exists()
    assert not (directory / "download.partial").exists()


def test_invalid_receipt_and_traversal_rejected(tmp_path):
    p = input_file(tmp_path)
    with pytest.raises(ValueError):
        publish(tmp_path / "data", "../escape", p, receipt(p))
    r = receipt(p); r["sha256"] = "wrong"
    with pytest.raises(ValueError, match="checksum"):
        publish(tmp_path / "data", "reviewed", p, r)
