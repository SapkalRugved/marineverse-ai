"""Bounded, checkpointed official-source acquisition; local files only."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

from backend.marine_data.platform.pipeline import atomic_json, dataset_lock, digest


def arcgis(base, **query):
    params = dict(
        where="1=1", outFields="*", returnGeometry="true", outSR=4326,
        f="geojson", resultRecordCount=5)
    params.update(query)
    return base + "/query?" + urlencode({k: v for k, v in params.items() if v is not None})


SOURCES = {
    "ecological_zones": {
        "url": arcgis("https://gis.environment.gov.au/gispubmap/rest/services/ogc_services/IMCRA_Provincial/MapServer/0"),
        "publisher": "Commonwealth of Australia, DCCEEW", "format": "geojson",
        "license": "Creative Commons Attribution 4.0 International (CC BY 4.0)",
        "license_url": "https://gis.environment.gov.au/gispubmap/rest/services/ogc_services/IMCRA_Provincial/MapServer/info/iteminfo",
        "coverage": "First five IMCRA v4 provincial bioregions returned; Australian regional sample, not worldwide ecological coverage; service converts source GDA94 to WGS84",
        "cadence": "IMCRA v4 static regionalisation; source service revision as published", "max_bytes": 6_000_000,
    },
    "oil_spills": {
        "url": "https://incidentnews.noaa.gov/raw/incidents.csv",
        "publisher": "NOAA OR&R", "format": "incident_csv",
        "license": "Public domain", "license_url": "https://incidentnews.noaa.gov/raw/index",
        "coverage": "First 25 oil records in selected NOAA response incidents; predominantly US; approximate points, not slick footprints",
        "cadence": "Incident-driven; no guaranteed update interval", "max_bytes": 6_000_000,
    },
    "pssa": {
        "url": "https://www.imo.org/en/ourwork/environment/pages/pssas.aspx",
        "publisher": "IMO", "format": "pssa_html",
        "license": "IMO copyright; local research; no raw redistribution",
        "license_url": "https://www.imo.org/en/KnowledgeCentre/Pages/CopyrightAndPermissionRequests.aspx",
        "coverage": "Official designation list; no authoritative boundary coordinates or protective measures imported",
        "cadence": "On IMO designation or amendment", "max_bytes": 2_000_000,
    },
    "marad": {
        "url": "https://www.maritime.dot.gov/msci-advisories",
        "publisher": "US Maritime Administration", "format": "marad_html",
        "license": "US government information; third-party rights excluded",
        "license_url": "https://www.transportation.gov/web-policies",
        "coverage": "Public US maritime advisory index only; named regions have no inferred polygons; not continuous worldwide surveillance",
        "cadence": "Event-driven; check effective, expiry and cancellation", "max_bytes": 2_000_000,
    },
    "navarea": {
        "url": "https://msi.nga.mil/api/publications/broadcast-warn?output=json&status=active&navArea=4",
        "publisher": "NGA", "format": "nga_json",
        "license": "US government public maritime safety information",
        "license_url": "https://msi.nga.mil/",
        "coverage": "NAVAREA IV bounded snapshot only; textual warnings; no inferred closure geometry",
        "cadence": "Event-driven; web delivery is not GMDSS", "max_bytes": 2_000_000,
    },
    "chart": {
        "url": arcgis("https://encdirect.noaa.gov/arcgis/rest/services/encdirect/enc_approach/MapServer/202"),
        "publisher": "NOAA Office of Coast Survey", "format": "geojson",
        "license": "Public domain US government data; not certified navigation",
        "license_url": "https://www.fisheries.noaa.gov/inport/item/39973",
        "coverage": "First five returned ENC approach restricted-area GIS features; source features retained without clipping; not complete charts or legal determinations",
        "cadence": "ENC Direct service states weekly updates", "max_bytes": 3_000_000,
    },
    "protected_areas": {
        "url": arcgis("https://maps.fisheries.noaa.gov/server/rest/services/WCR/National_Marine_Sanctuaries/MapServer/1", resultRecordCount=None, objectIds="2,3,4,5"),
        "publisher": "NOAA Fisheries / National Marine Sanctuaries", "format": "geojson",
        "license": "Public domain US government data; consult source regulations",
        "license_url": "https://www.fisheries.noaa.gov/inport/item/40112",
        "coverage": "NOAA West Coast sanctuary FIDs 2,3,4,5; FID 1 excluded after invalid hole-outside-shell geometry; representative sample, not worldwide MPA coverage",
        "cadence": "Designation or boundary revision; service may lag", "max_bytes": 6_000_000,
    },
    "navarea_i": {
        "url": "https://msi.admiralty.co.uk/RadioNavigationalWarnings",
        "publisher": "UK Hydrographic Office", "format": "ukho_html",
        "license": "Crown copyright UKHO; local research snapshot, no raw redistribution",
        "license_url": "https://www.admiralty.co.uk/licensing",
        "coverage": "Bounded NAVAREA I warning index; no inferred polygons; web snapshot not GMDSS",
        "cadence": "Event-driven; website may lag broadcast", "max_bytes": 2_000_000,
    },
}

BLOCKERS = {
    "worldwide_protected_areas": {
        "source_url": "https://www.protectedplanet.net/", "publisher": "UNEP-WCMC / IUCN",
        "license_url": "https://www.unep-wcmc.org/en/wdpa-data-license",
        "status": "licensed_local_import_only",
        "reason": "WDPCA terms restrict redistribution; no automated acceptance or bulk download. Supply a lawfully acquired bounded WGS84 subset and licence evidence.",
        "coverage": "Worldwide provider scope is not acquired coverage", "cadence": "Monthly releases; record exact source version",
    },
    "worldwide_ebsa": {
        "source_url": "https://www.cbd.int/ebsa/repository", "publisher": "CBD Secretariat",
        "license_url": "https://www.cbd.int/terms", "status": "permission_required_for_derivatives",
        "reason": "General site terms exclude redistribution and derivative works. Obtain specific dataset permission before normalizing EBSA geometry.",
        "coverage": "Worldwide repository; no geometry acquired", "cadence": "COP consideration and repository revisions",
    },
}


def acquire(root, key, *, refresh=False, session=None):
    """One request, <=6 MB decoded bytes and 60 s wall budget; checkpoint replay.

    No pagination, retry loop, redirects, cloud writes, or implicit refresh.
    Failures retain a checkpoint and do not destroy a previous successful receipt.
    """
    import requests

    spec = SOURCES[key]
    root = Path(root)
    with dataset_lock(root, "spatial-acquire-" + key):
        directory = root / "raw" / "spatial" / key
        directory.mkdir(parents=True, exist_ok=True)
        checkpoint = directory / "checkpoint.json"
        if checkpoint.exists() and not refresh:
            receipt = json.loads(checkpoint.read_text(encoding="utf-8"))
            if receipt["status"] == "downloaded" and receipt["source"] == spec:
                path = directory / receipt["file"]
                if path.is_file() and digest(path) == receipt["sha256"]:
                    return path, receipt
                raise ValueError("Checkpoint checksum mismatch; explicit refresh required")
        started = time.monotonic()
        stamp = datetime.now(timezone.utc).isoformat()
        partial = directory / "download.partial"
        client = session or requests.Session()
        try:
            with client.get(spec["url"], stream=True, timeout=(10, 15), allow_redirects=False) as response:
                response.raise_for_status()
                if response.status_code != 200:
                    raise ValueError("Only direct HTTP 200 responses accepted")
                size = 0
                with partial.open("wb") as output:
                    for chunk in response.iter_content(65536):
                        size += len(chunk)
                        if size > spec["max_bytes"] or time.monotonic() - started > 60:
                            raise ValueError("Acquisition byte/time budget exceeded")
                        output.write(chunk)
                if not size:
                    raise ValueError("Empty source response")
                sha = digest(partial)
                target = directory / (sha + ".source")
                partial.replace(target)
                receipt = {"status": "downloaded", "source": spec, "retrieved_at": stamp,
                           "file": target.name, "sha256": sha, "bytes": size,
                           "last_modified": response.headers.get("Last-Modified"),
                           "etag": response.headers.get("ETag")}
                atomic_json(checkpoint, receipt)
                return target, receipt
        except Exception as exc:
            atomic_json(directory / "last_failure.json", {
                "status": "blocked", "source_url": spec["url"], "attempted_at": stamp,
                "error_type": type(exc).__name__, "reason": str(exc)[:500]})
            raise
        finally:
            partial.unlink(missing_ok=True)
            if session is None:
                client.close()
