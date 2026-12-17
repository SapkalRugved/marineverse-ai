# Objective 2 workstation handoff — 2026-12-17

Objective 2 and Issue #16 remain open. These are workstation execution results,
including captures made on 2026-12-16 UTC, not proof of continuous live coverage
or consumer-team acceptance.

## Code and environment

PR #25 was reviewed before use. Its [platform CI](https://github.com/SapkalRugved/marineverse-ai/actions/runs/49835987482)
passed on PostgreSQL/PostGIS 16/3.4 and 18/3.6; its
[repository safety CI](https://github.com/SapkalRugved/marineverse-ai/actions/runs/49835987175)
also passed. The PR remains open. Local work uses a separate branch based on
that PR; main, existing data, and untracked files were preserved.

The implementation in [draft PR #26](https://github.com/SapkalRugved/marineverse-ai/pull/26)
also passed both CI workflows. Its PostgreSQL 18/PostGIS 3.6 job reported
**271 passed and 28 subtests passed**, including the cases blocked locally.
This Linux CI evidence does not remove the Windows execution restrictions.

The runtime correction imports the Copernicus client only when downloading.
Retained Copernicus NetCDF4/HDF5 files use xarray's supported h5netcdf reader,
already used by the ocean test fixtures. This permits retained-file validation
without importing the provider's blocked native compression module. No frozen
SQL files or FastAPI response contracts changed.

A separate Python 3.12 environment was installed from official PyPI at
`.venv/runtime312`; the original Python 3.14 environment remains intact.
Windows Application Control still blocks Blosc and netCDF4 in the new environment.
It also blocks the official Copernicus 2.5.2 standalone executable. No Windows
security setting was disabled, and no allowlisting was attempted.

The reachable database is `marineverse` on **5432**, PostgreSQL 18.6/PostGIS 3.6.2.
Port **5433**, specified in the work request, timed out and had no listener.
Production loads are pending confirmation of the intended instance. Read-only
production inspection found 736 ports, 14,274 weather rows, 1,200,748 ocean rows
and 513 vessel positions; its data freshness endpoint
reported stale inputs. These counts predate this task's new captures.

## Verified source-backed products

All six published releases passed full Bronze/Silver/Gold integrity, immutable
receipt, count and lineage audits. Real loopback HTTP checks passed first, last
and end-of-data pagination for all 18 products (54 requests).

| Dataset | Accepted normalized records | Objective 1 | Objective 3 | Objective 4 | Coverage qualification |
| --- | ---: | ---: | ---: | ---: | --- |
| IBTrACS | 730,378 | 730,378 | 730,378 | 526,838 | Retained historical/provisional NOAA archive, not live alerts |
| Coastline | 4,133 | 4,133 | 4,133 | 4,133 | Retained generalized Natural Earth geometry |
| Land | 11 | 11 | 11 | 11 | Retained grouped Natural Earth multipolygons |
| Ports | 10 | 10 | 10 | 8 | Explicit named-port selection from an October OSM snapshot |
| Weather | 250 | 250 | 250 | 16 | Ten current model records and 240 hourly forecasts at ten selected coordinates |
| AIS | 4 | 4 | 4 | 1 | Two vessel records and two observed positions from one 30-second capture |

The full retained OSM source had 2,963 elements: 736 accepted and 2,227 rejected,
mostly because names were absent. Its normal quality gate failed and was not
relaxed. A separate ten-location source excerpt was then retained with the
parent source identity, original count and explicit selection rule. The ports
catalog describes that limited selection; it is not a complete India directory,
a WPI release, or live port-status data. The existing database ports were not
replaced by that selection.

The requested weather command executed successfully:

```powershell
python -m backend.marine_data.platform.refresh weather --include-forecast --max-weather-locations 10 --execute
```

Its retained JSON is
`data/raw/weather/open_meteo_current_ports_20261216T155228Z_hourly_184492.json`.
That first run's current valid time was **2026-12-16 15:45 UTC**. After the
overnight pause, a second bounded refresh succeeded and retained
`data/raw/weather/open_meteo_current_ports_20261217T044533Z_hourly_243034.json`.
The current catalog now has valid time **2026-12-17 04:45 UTC**; 240 forecast
records span **2026-12-17 05:00 UTC through 2026-12-18 04:00 UTC**. All 250 records passed
validation with zero rejected/duplicate records. Current and forecast labels
were independently checked. These are Open-Meteo model values, not station
observations. A future forecast does not establish current freshness.

The genuine AIS capture is
`data/raw/ais/aisstream_india_probe_20261216T154946Z.json`. Subscription bounds
were 5–25 N, 65–100 E; actual positions were approximately 8.17 N, 98.34 E,
with observation times **2026-12-16 15:50:01–15:50:11 UTC**. There were zero
rejections and one ignored subscription confirmation. This demonstrates sparse
provider delivery during one capture, not continuous monitoring. A bounded
repeat on 2026-12-17 timed out during the WebSocket handshake, so the retained
AIS release is now stale and no new AIS publication was made. A bounded
connection attempt to the Norwegian Coastal Administration's official free
open AIS feed timed out. Its regional coverage is not an India substitute.

## Disposable database and HTTP evidence

Tests used only `marineverse_obj2_test_20261216`, created on local port 5432
from the seven unchanged SQL files. The final accessible suite passed
**264 tests and 28 subtests**. One Windows symlink-privilege case was deselected;
six GEBCO cases were excluded because bathymetry is deferred and the native
NetCDF dependency is blocked. The unexcluded full suite did not pass: Zarr's
pytest auto-plugin import fails on the Windows-blocked Blosc DLL. Disabling
pytest plugin autoload affects test discovery only; it does not alter Windows
security. All ocean loader/retrieval/storage/transformer tests were included
after the runtime correction.

After tests, the existing audited weather and AIS loaders loaded the **exact
retained genuine captures** into that disposable database. Weather committed
250 rows per weather capture; AIS committed two vessel records and two positions. Both ingestion
runs recorded success. Actual HTTP requests separately verified 10 current
weather rows, 240 forecast rows and two vessels, with correct forecast flags.
These are end-to-end disposable-runtime results, not production-load evidence.
The second weather capture was also loaded and audited in this database;
time-filtered HTTP requests independently returned ten new current values and
240 new forecasts. Existing earlier rows remain intact.

Manual loopback services used:

- `http://127.0.0.1:8001`: existing `marineverse` database, read-only verification.
- `http://127.0.0.1:8002`: disposable database containing the new captures.

Both `/ready` endpoints passed. Ports, weather, ocean, vessels, freshness and
Gold routes responded on the existing-database service. Its database had no
forecast rows and stale October observations; the new file-based Gold releases
must not be conflated with production database freshness. These are manual
processes, not registered persistent services or externally reachable deployment.

## Open operational gates

- **WPI:** the private restore ZIP was not found in the searched user directory,
  and the official NGA CSV endpoint returned HTTP 503 on both execution days. The WPI loader preview
  correctly refused the OSM-only release. No WPI database load occurred. Supply
  the archive or verified WPI root; restore only into a new destination, audit,
  preview, then load into the confirmed intended database.
- **Ocean:** a 0.25-degree offshore request for one model interval was attempted
  and stopped at the blocked provider dependency. The repaired offline reader
  validated retained October files: 101,461 grid cells, 63,196 accepted and
  38,265 rejected/missing cells. Their valid time is 2026-10-31 03:00 UTC. No
  fresh ocean retrieval, new ocean Gold publication, or production load is
  claimed. An administrator-approved provider execution environment is needed.
- **AWS:** the named profile remains expired. Official browser sign-in was
  initiated but timed out without completion; successful IAM identity and remote object verification remain
  outstanding. The local connectivity-test JSON is not current remote evidence.
  No IAM changes, paid resources, S3 writes or public fingerprints were made.
- **S3 budget:** the retained IBTrACS preview requires 2,605,121,831 immutable
  object bytes and about 5.210 GB conservative upload-plus-verification transfer,
  above the default 1 GiB limit. The latest port/weather/AIS previews total 688,636
  immutable bytes and 1,388,196 maximum transfer bytes. These previews do not
  grant a storage budget or authorize changes to existing catalog pointers.
- **Production:** confirm port 5432 or restore the intended 5433 instance before
  loading the exact retained JSON. Once loaded, recheck SQL counts, audit runs,
  current/forecast filters, observation times and `/api/v1/freshness`.
- **Scheduling:** all four existing Windows tasks remain disabled. The existing
  registration script was previewed for daily weather at 09:00 local time;
  default requests are bounded to ten locations and remain current-only.
  Forecast refresh was demonstrated manually. No task was registered/enabled.
- **Acceptance:** Objective 1/3/4 consumer repositories or test commands and
  independent acceptance results are not available. Do not close Issue #16.

Bathymetry, protected zones and IOC sea level remain deferred.

## Consumer acceptance procedure

Each Objective owner should run their real consumer against the intended API
and record the consumer revision, environment, dataset/release, timestamp,
contract checks and limitations. Use `/api/v1/products/{dataset}/{mart}` with
`mart` equal to `objective1`, `objective3` or `objective4`; verify pagination,
receipt lineage and the published coverage. Objective 1/3 weather records carry
timestamps and forecast flags; Objective 4 aggregates summarize available
records and are not risk scores. Verify database-backed `/api/v1/weather`
separately with `is_forecast=false` and `is_forecast=true`, and inspect AIS
observation times and freshness before describing anything as live. Record
pass/fail and the actual acceptance owner in Issue #16, without credentials,
account identifiers, raw data or private fingerprints.

References: [Copernicus installation](https://help.marine.copernicus.eu/en/articles/7970514-copernicus-marine-toolbox-installation),
[official executable](https://help.marine.copernicus.eu/en/articles/10750437-copernicus-marine-toolbox-executable-no-installation),
[Open-Meteo documentation](https://open-meteo.com/en/docs),
[Norwegian open AIS coverage and license](https://www.kystverket.no/en/sea-transport-and-ports/ais/access-to-ais-data/).
