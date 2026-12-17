# Objective 2 production and integration handoff - 17 December 2026

Objective 2 remains open pending the operational gates below. This report
supersedes the database-selection gate in the earlier workstation handoff.

## Merged implementation

PR [#25](https://github.com/SapkalRugved/marineverse-ai/pull/25) was reviewed and
merged before [#26](https://github.com/SapkalRugved/marineverse-ai/pull/26).
Both head commits had successful platform and repository-safety workflows;
neither had unresolved review threads or change-request reviews. PR #26 was
marked ready and retargeted to main after its dependency merged. Main now
contains both changes at `ec826ab`. The seven frozen SQL files are unchanged.

## Intended database and backup

The owner authorized the existing `marineverse` database on port **5432**.
Read-only identity checks confirmed PostgreSQL **18.6** and PostGIS **3.6.2**.
A normalized schema-only dump matched the existing disposable reference
database built from the frozen SQL. No schema was applied to production.

A custom-format local `pg_dump` completed before loading: **57,527,054 bytes**.
`pg_restore --list` successfully inspected its contents, including table data.
This validates archive readability, not a completed restore drill. The backup,
schema snapshots, counts and detailed runtime evidence are retained locally in
`data/raw/operations/20261217/`, outside version control. Do not publish them.

| Table | Before | After verified loads |
| --- | ---: | ---: |
| ports | 736 | 736 |
| vessels | 76 | 78 |
| vessel_positions | 513 | 515 |
| weather_conditions | 14,274 | 14,524 |
| ocean_conditions | 1,200,748 | 1,200,764 |
| ingestion_runs | 539 | 542 |

The exact immutable weather and AIS source files were checked against their
audited receipts before loading with the existing transactional loaders.
Weather wrote 250 rows; retained AIS wrote two vessels and two positions.
Both success audit records committed. A subsequent fresh ocean load added 16
rows and another successful audit record. Existing records remain present and
the post-load schema dump matches the pre-load snapshot.

Weather current model time is **2026-12-17 12:30 UTC** at ten selected port
coordinates. The 240 hourly forecasts run from **2026-12-17 13:00 UTC through
2026-12-18 12:00 UTC**. These are Open-Meteo model values. AIS observations
remain **2026-12-16 15:50:01-15:50:11 UTC**; loading them does not make them fresh.

IBTrACS, coastline and land remain audited file-based products. The frozen
database has no corresponding tables; no new tables or replacement storage
architecture were introduced.

## API and Gold verification

A manual loopback API was started at **http://127.0.0.1:8003**, explicitly
configured for `marineverse` on 5432 and the local `data` root. It is not a
registered persistent service or externally accessible deployment.

Actual HTTP checks returned 200 from `/health`, `/ready`, `/api/v1/ports`,
`/api/v1/weather`, `/api/v1/ocean`, `/api/v1/vessels`, `/api/v1/freshness` and
`/api/v1/products`. Separate time-filtered weather requests returned exactly
**10 current** and **240 forecast** rows with `latest_only=false`.

Full Bronze/Silver/Gold checksum, immutable-receipt, count and lineage audits
passed for all seven published datasets, including the subsequent ocean release.
First, last and end-of-data pagination passed over actual HTTP for each of
their 21 Gold products (63 requests).

| Dataset | Accepted | Objective 1 | Objective 3 | Objective 4 |
| --- | ---: | ---: | ---: | ---: |
| IBTrACS | 730,378 | 730,378 | 730,378 | 526,838 |
| Coastline | 4,133 | 4,133 | 4,133 | 4,133 |
| Land | 11 | 11 | 11 | 11 |
| Ports | 10 | 10 | 10 | 8 |
| Weather | 250 | 250 | 250 | 16 |
| AIS | 4 | 4 | 4 | 1 |
| Ocean | 16 | 16 | 16 | 1 |

The ten-port product is the explicitly selected retained OSM excerpt, not WPI
or the full database directory. IBTrACS is historical/provisional; Natural
Earth is generalized cartography. Objective 4 aggregates are descriptive
features, not trained predictions or risk scores.

After the ocean load, weather and ocean were fresh and overall freshness was
stale because AIS and ports were stale. Freshness changes with time; inspect
the endpoint again before any live-use claim.

## Fresh ocean retrieval on Linux

The existing Ubuntu WSL installation runs the official PyPI Copernicus Marine
**2.5.3** client successfully. Ubuntu's official Python venv package was
installed, followed by an isolated environment at `.venv/ocean-linux`.
Windows Application Control, antivirus and TLS verification were unchanged.
Linux and isolated pip environments are explicitly supported in the
[provider installation guide](https://help.marine.copernicus.eu/en/articles/7970514-copernicus-marine-toolbox-installation).

The client reused the existing Windows Copernicus credential file through
`COPERNICUSMARINE_CREDENTIALS_DIRECTORY`; no credential values were printed,
copied into source, or sent to another service. In this client version that
variable supplies the parent of `.copernicusmarine`.

Actual physics and wave downloads succeeded for **10-10.25 N, 70-70.25 E**, valid
**2026-12-17 09:00 UTC**. The retained manifest and two NetCDF files passed the
normal quality gate: **16 grid cells, 16 accepted, zero rejected**. Existing
loaders committed 16 ocean rows. A separate time-filtered HTTP query returned
all 16 rows; the three Gold marts returned 16 / 16 / 1 records. This is a
bounded model sample, not full-region or global ocean coverage.

For a repeat manual download from the repository directory inside Ubuntu,
use the existing credential parent directory and the same bounded arguments:

```bash
COPERNICUSMARINE_CREDENTIALS_DIRECTORY=/mnt/c/Users/Rugved \
  .venv/ocean-linux/bin/python -m backend.marine_data.ocean.retrieve_copernicus_ocean \
  --minimum-longitude 70 --maximum-longitude 70.25 \
  --minimum-latitude 10 --maximum-latitude 10.25
```

Choose a new complete model interval; the retriever overwrites same-time files,
so retain/audit the current immutable release before a repeated retrieval.
Publication and database loading remain separate explicit operations.

## Consumer integration procedure

1. Run `/ready` and `/api/v1/freshness` against the intended local API.
2. Read `/api/v1/products` and record the current release and coverage.
3. Objective 1 uses `/api/v1/products/{dataset}/objective1` GeoJSON features;
   Objective 3 uses `objective3` evidence; Objective 4 uses `objective4`
   descriptive features. Verify provenance and pagination in the real consumer.
4. Independently query database weather with `is_forecast=false` and
   `is_forecast=true`, `latest_only=false`, and an explicit time range. Inspect
   vessel observation times and ocean model times separately.
5. Record consumer revision, owner, environment, tested release, UTC time,
   pass/fail and coverage limitations in Issue #16. These provider-side checks
   do not constitute independent Objective 1/3/4 acceptance.

For a reproducible manual API start from the repository in PowerShell:

```powershell
$env:PGHOST = '127.0.0.1'
$env:PGPORT = '5432'
$env:PGDATABASE = 'marineverse'
$env:MARINEVERSE_DATA_DIR = (Resolve-Path data).Path
.venv/runtime312/Scripts/python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8003
```

Use the existing private local authentication configuration. Do not start a
second process on the same port if the verification instance is still running.

## Remaining operational gates

- **WPI:** filename searches covered local downloads, OneDrive, the user
  profile, Codex attachments and Linux home. No verified archive or genuine
  WPI CSV was found. No NGA request was made in this run. Recovery requires
  access to the retained private archive; the OSM release was not relabeled.
- **AIS:** bounded authenticated-provider connection attempts on Windows and
  Ubuntu timed out during the WebSocket handshake and produced no fresh
  capture. [AISStream's official documentation](https://www.aisstream.io/documentation)
  announces shutdown on 31 December 2026 and provides no delivery SLA. A
  working legitimate feed is still needed; no paid provider was subscribed.
- **AWS:** the existing profile reports an expired session. Official browser
  sign-in was started but expired without completion. IAM identity, S3 and
  the legacy Bronze object remain unverified in this run. No remote write occurred.
- **Publication approval:** an offline preview of the six verified releases
  totals **48 objects including catalog pointers**, **2,792,126,731 immutable
  bytes**, and **5,584,274,290 maximum logical PUT/GET bytes**. Retries and
  monetary costs are excluded. This is a reviewable plan, not authorization;
  chargeable publication requires explicit owner approval and successful IAM
  verification first. No budget was increased.
  The subsequently verified ocean release has a separate offline preview:
  **10 objects including its pointer**, **111,758 immutable bytes**, and
  **227,698 maximum transfer bytes**. It is not included in the six-release
  approval request. Publishing all seven would require approval covering
  **58 objects**, **2,792,238,489 immutable bytes** and **5,584,501,988 logical
  transfer bytes**.
- **Scheduling and acceptance:** all four existing Windows tasks remain
  disabled. Independent consumer acceptance is outstanding.

Bathymetry, protected areas and IOC sea level remain deferred. No paid
resources, credential disclosures or Windows security changes occurred.
