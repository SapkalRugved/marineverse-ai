# Objective 2 consumer handoff - 18 December 2026 local time

Verification occurred on **17 December 2026 UTC**, finishing after midnight in
Asia/Calcutta. Objective 2 and Issue #16 remain open: the requested WPI archive,
AWS verification/publication and independent consumer acceptance are outstanding.

## Completed operation

PR #27 was reviewed and merged after both exact-head CI workflows passed.
PR #28 adds the official free Digitraffic AIS fallback without changing frozen
SQL, API response contracts, architecture or schedules. Its implementation CI
passed both PostgreSQL/PostGIS matrices and repository safety checks.

The existing `marineverse` database on **127.0.0.1:5432** was reidentified as
PostgreSQL **18.6 / PostGIS 3.6.2**. Its schema matched the frozen reference.
A separate pre-load custom-format backup completed at **57,532,366 bytes**;
its table-of-contents inspection passed. The earlier backup remains intact.
The final schema dump is unchanged. Private evidence and backup are under
`data/raw/operations/20261217-final/` and are not committed.

| Table | Before this continuation | After loads |
| --- | ---: | ---: |
| ports | 736 | 736 |
| vessels | 78 | 685 |
| vessel_positions | 515 | 1,122 |
| weather_conditions | 14,524 | 14,594 |
| ocean_conditions | 1,200,764 | 1,200,780 |
| ingestion_runs | 542 | 545 |

All three new ingestion runs succeeded. Weather processed 250 rows; overlapping
forecast identities were updated by the existing upsert, giving 70 additional
rows. AIS inserted 607 positions with their vessel records. Ocean inserted 16
grid records. No prior data root or source archive was replaced or deleted.

## Current products and actual coverage

All seven releases passed full Bronze/Silver/Gold checksums, immutable receipts,
counts and lineage. All 21 Gold products passed first, last and end-of-data
HTTP pagination checks (63 requests).

| Dataset | Objective 1 | Objective 3 | Objective 4 | Verified scope |
| --- | ---: | ---: | ---: | --- |
| IBTrACS | 730,378 | 730,378 | 526,838 | Retained historical/provisional NOAA archive |
| Coastline | 4,133 | 4,133 | 4,133 | Generalized Natural Earth geometry |
| Land | 11 | 11 | 11 | Grouped generalized land multipolygons |
| Ports | 10 | 10 | 8 | Explicit retained OSM selection; not WPI |
| Weather | 250 | 250 | 16 | Ten selected coordinates, current model values and hourly forecasts |
| AIS | 1,214 | 1,214 | 51 | 607 vessels and 607 positions from Finnish regional provider |
| Ocean | 16 | 16 | 1 | One 0.25-degree offshore model sample |

- **AIS:** genuine Digitraffic response, zero rejected or duplicate records.
  Provider location-record times span **18:16:09.025-18:26:04.683 UTC on Dec 17**.
  Actual bounds: **17.230032-29.567213 E, 58.852118-65.789457 N**.
  Source is `fintraffic-digitraffic`; timestamps and missing-value sentinels
  follow the official OpenAPI schema. The provider's `timestampExternal` is
  used, not the onboard second-of-minute field. All 607 vessels and their
  observation timestamps were verified through source-filtered HTTP requests
  against SQL results. AISStream handshake still timed out; its earlier data
  remains retained and stale. Fresh Finnish AIS does not establish India coverage.
- **Weather:** current model time **2026-12-17 18:15 UTC**; 240 forecast records
  span **2026-12-17 19:00 through 2026-12-18 18:00 UTC**. Actual time-filtered
  HTTP requests returned 10 current and 240 forecast rows.
- **Ocean:** genuine Copernicus physics/wave download using the official 2.5.3
  client in the existing Ubuntu environment and existing credentials. Valid
  **2026-12-17 15:00 UTC**, bounds **10-10.25 N / 70-70.25 E**. Sixteen accepted
  grid records, zero rejected; database and all three marts passed verification.

At the recorded checks AIS, weather and ocean were fresh; ports kept overall
freshness stale. Recheck timestamps at use time. No continuous monitoring or
navigation-grade coverage is claimed. See [Digitraffic attribution and usage](digitraffic-ais.md).

## Integration contract

The current manual loopback service is **http://127.0.0.1:8004**, explicitly
configured for the intended database and existing local `data` root. It is
not an externally deployed or scheduled persistent service. All eight routes
returned HTTP 200: `/health`, `/ready`, `/api/v1/ports`, `/api/v1/weather`,
`/api/v1/ocean`, `/api/v1/vessels`, `/api/v1/freshness`, `/api/v1/products`.

| Consumer | Route | Interpretation |
| --- | --- | --- |
| Objective 1 | `/api/v1/products/{dataset}/objective1` | GeoJSON features with provenance |
| Objective 3 | `/api/v1/products/{dataset}/objective3` | Source-backed evidence records |
| Objective 4 | `/api/v1/products/{dataset}/objective4` | Descriptive features/aggregates, not risk scores or trained predictions |

Read catalog coverage and record the release identifier before pagination;
reject pages whose release changes during the read. Database-backed routes
must be checked separately from the file catalog. Use explicit time ranges and
`is_forecast`/`latest_only` filters for weather and ocean. Filter vessels by
source and geographic bounds; aggregate AIS freshness is not a regional SLA.
Preserve Fintraffic attribution, license links and transformation notice.

Each consumer owner must run their actual integration and record: consumer
revision, owner, environment, API endpoint, dataset/release, UTC test time,
contract/coverage assertions, pass/fail and limitations. No consumer repositories
or independently executed consumer acceptance were available in this session.

Manual service restart uses the earlier handoff command with port **8004**.
The AIS command is `python -m backend.marine_data.ais.digitraffic --execute`;
database loading requires the additional explicit `--load-database` option.
All four Windows scheduled tasks remain disabled.

## Unresolved gates

**WPI:** the exact requested `MarineVerse_Objective2_Verified_Data_2026-10-31.zip`
was not found by filename searches, including hidden/ignored files, across the
user profile and the accessible local C: drive. No other filesystem drive was
mounted. Browser access was unavailable, so download history could not supply
another path. No NGA requests were repeated. No restore, WPI audit or worldwide
WPI load is claimed. The archive must become accessible before those steps can
run into a new separate destination. The 736 existing database ports remain.

**AWS:** official IAM browser authentication was restarted, but expired without
completion. A subsequent identity check still reported an expired session.
Private bucket/object contents are not verified; no S3 mutation occurred.
Restart `aws login --profile marineverse` when the owner can finish sign-in.
Verify the intended IAM user before accessing the existing bucket and comparing
the legacy Bronze object against its retained local source.

**Publication:** the updated offline seven-release plan contains **58 objects**
including pointers, **2,795,655,693 immutable bytes**, and **5,591,337,176 maximum
logical upload/verification bytes**. Retries and currency charges are excluded.
Approval was requested with a 5.6 GB transfer ceiling; absent approval, keep it
pending. Authentication and remote checks must pass before publication. No
paid resources, new subscriptions or remote publication were created.

Bathymetry, protected areas and IOC remain deferred. The missing archive,
AWS gates and actual consumer acceptance prevent declaring Objective 2 complete.
