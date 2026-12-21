# Marine spatial intelligence — Issue #30

This additive local enhancement supports academic vessel simulation and decision
support for Objectives 1, 3 and 4. It does not extend the completed Objective 2
acceptance gate. It is not certified navigation, live oil-spill detection, a
worldwide continuous warning service, or a determination that a vessel may enter
an area.

## Verified bounded release (21 December 2026)

Seven independently published datasets contain **65 evidence records**, of which
39 have geometry. Each has its own Silver release and three independent Gold
files. [Machine-readable verification](spatial-intelligence-verification.json)
records source URLs, acquisition timestamps, hashes, counts and a real chart
intersection. Raw source bytes, receipts and products remain local and ignored.

| Dataset | Official source and acquired sample | Limits / legal interpretation |
|---|---|---|
| Protected areas | [NOAA sanctuary service](https://maps.fisheries.noaa.gov/server/rest/services/WCR/National_Marine_Sanctuaries/MapServer): FIDs 2–5, four US West Coast polygons | Regional public-domain sample. FID 1 failed validation: hole outside shell. Original failed response retained locally; boundary was not repaired. Designations do not imply closed waters. |
| Ecological zones | [Australian Government IMCRA provincial service](https://gis.environment.gov.au/gispubmap/rest/services/ogc_services/IMCRA_Provincial/MapServer): five features | IMCRA v4; Australian regional sample under CC BY 4.0, attributed to Commonwealth of Australia / DCCEEW. Service requests WGS84 output from GDA94; not survey accuracy. |
| IMO PSSAs | [IMO designation list](https://www.imo.org/en/ourwork/environment/pages/pssas.aspx): 19 entries | Includes extensions; not 19 disjoint polygons. Designation years retained as years; boundaries and effective/expiry times unknown. IMO copyright; no raw page redistribution. Associated protective measures require separate verification. |
| Historical oil incidents | [NOAA IncidentNews CSV](https://incidentnews.noaa.gov/raw/index): first 25 `threat=Oil` records | Public domain. CSV downloaded once under 6 MB cap; normalized sample only. Mostly US response incidents, not comprehensive worldwide spills. Approximate points are not slick footprints. `open_date` means notification date (older exceptions documented), not detection time. |
| Security/conflict advisories | [MARAD index](https://www.maritime.dot.gov/msci-advisories): reviewed 2026-012 and cancelled 2026-003 facts | Direct requests returned 403. Small factual extract reviewed through the official page via web search. Index active status retained as an attribute; current normalized status is unknown. No inferred region geometry. |
| Piracy warning | Same official index: reviewed 2026-010 facts | Effective/expiry dates preserved. Same 403 and freshness limitations; advisory, not blanket prohibition. |
| NAVAREA warnings | [UKHO NAVAREA I](https://msi.admiralty.co.uk/RadioNavigationalWarnings): four index entries | Crown copyright; local research evidence, no raw redistribution. Issue time retained; effective/expiry/cancellation times unknown. Index descriptions are not the complete broadcast messages. NGA NAVAREA IV request returned 503 and remains blocked. |
| Nautical chart sample | [NOAA ENC Direct](https://www.nauticalcharts.noaa.gov/learn/encdirect/): five approach restricted-area GIS features | Source geometry and all attributes retained. A layer name or S-57 restriction code alone does not establish vessel-specific legal applicability. Classified as chart context, not verified closures. No complete ENC cells or worldwide chart coverage claimed. |

Worldwide protected-area acquisition remains a documented access/licence gate.
[WDPCA terms](https://www.unep-wcmc.org/en/wdpa-data-license) restrict redistribution;
the [Protected Planet API](https://api.protectedplanet.net/) documents its database
transition. No terms were accepted automatically, bulk files downloaded, or
protected data committed. A lawfully obtained bounded subset can use the reviewed
import contract below. Actual acquired MPA coverage is four US sanctuary features.

The [CBD EBSA repository](https://www.cbd.int/ebsa/repository) offers worldwide
ecological descriptions, but its [general terms](https://www.cbd.int/terms)
restrict derivatives and redistribution. EBSA geometry integration requires
specific permission. The acquired ecological sample uses the official Australian
IMCRA service instead. Global coverage therefore remains incomplete.

Source cadence and licence links are maintained in `spatial_sources.SOURCES`.
Static boundaries update with source revisions; NOAA ENC service metadata states
weekly updates; advisories are event-driven. No automated schedule is enabled.
UKHO and IMO snapshots are local evidence only; obtain publisher permission before
redistributing their raw pages or derived datasets. Public availability is not a
general redistribution licence.

## Local operation

Use the existing `requirements-platform.txt` environment. From the repository root:

```powershell
python -m backend.marine_data.platform.spatial_intelligence plan --data-root data/spatial-intelligence
python -m backend.marine_data.platform.spatial_intelligence acquire --source oil_spills --data-root data/spatial-intelligence
python -m backend.marine_data.platform.spatial_intelligence acquire --source chart --data-root data/spatial-intelligence
python -m backend.marine_data.platform.spatial_intelligence verify --data-root data/spatial-intelligence
```

Other source keys: `protected_areas`, `ecological_zones`, `pssa`, `marad`,
`navarea`, `navarea_i`. Each acquisition makes one bounded request with no
pagination or retry loop. Limits are 2–6 MB decoded bytes, 10-second connection
timeout, 15-second read timeout and a 60-second transfer-loop budget (a blocking
read may add up to its timeout). Sources are capped at 25 normalized records by
default; ArcGIS queries request five features or explicit object IDs. The reviewed
import limit is 25 by default, at most 100 through the Python interface.

Persistent `raw/spatial/<source>/checkpoint.json` records exact URL, retrieval
time, HTTP validators, bytes and SHA-256. Re-running acquisition reuses verified
bytes without network access. `--refresh` explicitly requests new bytes.
`last_failure.json` retains provider failures. A corrupt cached file fails closed;
an explicit refresh is required. A failed refresh does not remove the prior
successful checkpoint. An empty or invalid normalization cannot replace the
current published release. A successful repeated publication creates a new
release from the same retained snapshot; this does not refresh source freshness.

The implementation reuses the existing platform's dataset locks,
content-addressed `retain_bronze`, digest and atomic JSON publication helpers.
Both original input and acquisition receipt are retained in separate Bronze
bundles. Silver and all three Gold products complete before `current.json` is
atomically replaced. All catalogs are prefixed `spatial_`; existing dataset
catalogs, frozen SQL, API contracts, S3 receipts/ledger and schedules are untouched.

## Consumer contract (`spatial-1`)

Read `catalog/spatial_<source>/current.json`, then resolve product paths relative
to the selected local root and check hashes. Do not assume root-level API exposure:
these are independent file products, with no changes to existing API routes.

| Consumer | Product | Intended use |
|---|---|---|
| Objective 1 | `objective1.jsonl` GeoJSON Features | Spatial overlays; nullable geometry must remain visibly unknown |
| Objective 3 | `objective3.jsonl` evidence ID, typed facts and provenance | Citation-backed retrieval; distinguish historical, stale and unknown status |
| Objective 4 | `objective4.jsonl` evidence, legal status and review flag | Risk assessment with explicit temporal and applicability review |

Every product carries provenance: publisher, source and licence URLs, licence
statement, cadence, coverage, retrieval timestamp, source hash, Bronze hashes and
release ID. Silver records retain stable source IDs, source attributes, geometry
precision, legal interpretation and explicit nullable `published_at`,
`effective_at`, `expires_at`, `cancelled_at`. Unknown dates stay null. MARAD dates
are day precision with unspecified source timezone; conservative expiry is the
start of that date in UTC, explicitly recorded, not a claim of exact legal time.
PSSA designation years are not fabricated effective timestamps.

## Spatial simulation

The Python `intersections(route, records, at=..., retrieved_at=...)` function
accepts a WGS84 point or explicitly segmented LineString/MultiLineString and
Silver records from one snapshot. Evaluate separate snapshots separately, using
their own receipt timestamps. CLI equivalent:

```powershell
python -m backend.marine_data.platform.spatial_intelligence intersect --data-root data/spatial-intelligence --records <silver-records.jsonl> --receipt <checkpoint.json> --route <route.geojson> --at 2026-12-21T18:00:00Z
```

The route file contains a geometry object, not a FeatureCollection. Coordinates
are longitude, latitude. Invalid polygons, nonfinite/out-of-range coordinates,
legacy CRS and unsplit antimeridian crossings are rejected without repair.
Intersections include boundary contact, respect holes and handle MultiPolygons.
They are planar intersections of supplied segments; callers must densify or
project trajectories appropriately for long geodesic routes. There is no
automatic degree-based distance buffer. Approximate incident points cannot
determine exposure to a spill footprint.

Missing geometry yields `intersects: null`, never false. Temporal states include
active, expired, cancelled, not-yet-effective, stale, historical and unknown.
Default snapshot freshness is 24 hours, adjustable explicitly; it is an academic
policy, not an official update SLA. Missing effective or expiry dates keep status
unknown, even for an entry listed in-force. No supplied records also yields an
incomplete assessment, not clearance.

`restricted` requires a polygon, source-boundary precision, HTTPS legal basis
and explicit restriction scope. An active intersection only becomes a
`current_restriction_candidate`: vessel applicability still needs review.
Advisories and designations cannot become restrictions through intersection.
No acquired feature in this release is asserted to be a verified legal closure.
`safe_passage` is always null. Use official publications and required broadcasts
for navigation; [IHO explains the limitations of web warnings](https://iho.int/en/navigation-warnings-on-the-web).

## Reviewed local import and reproduction

For a licensed official subset or manually checked advisory extract, supply a
JSON object with `contract_version: "spatial-1"` and `records`. Each record follows
`base_record` plus validated geometry/time fields. See the small public
[MARAD factual extract](../tests/fixtures/marad_reviewed_facts_20261221.json),
which is not a copy of the original response and not a live feed.

Create a receipt with `retrieved_at`, `sha256`, `bytes`, and a `source` object
containing `url`, `publisher`, `license`, `license_url`, `coverage`, `cadence` and
`format: "reviewed_json"`. Record the actual review/acquisition method and lawful
access basis; never relabel a review as an automated provider download. Then:

```powershell
python -m backend.marine_data.platform.spatial_intelligence publish --key marad_reviewed --records tests/fixtures/marad_reviewed_facts_20261221.json --receipt <receipt.json> --data-root data/spatial-intelligence
```

Tests use clearly synthetic adversarial geometry and mocked transport, not
fabricated production records. Verification on 21 December 2026: **60 tests
passed** across spatial intelligence, platform, platform verification, S3 storage
and S3 release suites. S3 tests are mocked; no transfers were performed. Source,
receipt and all product hashes/counts passed local read-only verification. A
route through a genuine NOAA chart feature intersected it as chart context with
no safety clearance and no legal-restriction assertion.

The downloadable providers can change or fail; committed verification records
describe the exact local run rather than promising reproducibility of future
remote bytes. The blocked worldwide sources, MARAD direct feed, NGA IV and
verified legal-restriction geometry remain explicit limitations for follow-up.
