# Objective 2 MVP closure: local execution

Issue #16 remains open. This change addresses code gaps, not external account
access. Existing SQL and successful API response shapes are unchanged.

## Required data, not future expansion

Core scope: global-capable ports and coastline/land; AIS positions;
current weather, wind and weather forecasts; ocean currents, waves, SST;
historical cyclone evidence; normalized storage and read-only consumer APIs.
Demonstrate live or near-real-time data for explicit bounded geographic areas.
Full global live coverage, full global bathymetry, protected areas and IOC
sea level are not required for the core project MVP. The existing AWS handoff
remains a separate agreed operational checkpoint; do not assume a new cost budget.

The readiness report now separates core mart presence from optional layers.
It is not an integrity or freshness check.

## Port database bridge

Use the verified archive or a freshly acquired official WPI release. Restore
the archive only into a new destination; do not replace the existing root.
Point the command at the root holding the verified ports release.

```powershell
python -m scripts.operations.load_verified_wpi --data-root "C:\MarineVerseData\verified-20261031"
python -m scripts.operations.load_verified_wpi --data-root "C:\MarineVerseData\verified-20261031" --execute
```

Preview requires a full integrity audit and reads only the WPI Silver snapshot.
Execute uses the existing configured PostgreSQL database and upsert transaction;
WPI identifiers remain namespaced and unknown countries remain NULL. Never load
into a different database accidentally. Existing OSM loading is unchanged.

## Weather forecast

Once a valid ports release is available in the active root:

```powershell
python -m backend.marine_data.platform.refresh weather --include-forecast --max-weather-locations 10
python -m backend.marine_data.platform.refresh weather --include-forecast --max-weather-locations 10 --execute
```

The opt-in bounded request asks for current conditions and 25 hourly time
steps. It retains only hourly values strictly later than the provider's current
valid time. No forecasts are inferred. A missing or invalid forecast aborts
the combined publication rather than replacing a valid current release.
Current rows retain best_match_current; forecast rows are labeled
best_match_hourly_forecast with is_forecast=true. Hourly precipitation has
a preceding-hour accumulation interval (different from current conditions).
Gold decision support aggregates remain descriptive mixed available-record
summaries, not risk scores; use the timestamped Objective 1/3 records for
distinguishing current and future values. No legacy default is changed.
Provider documentation: https://open-meteo.com/en/docs .

Use the exact retained JSON with the existing audited loader:

```powershell
python -m backend.marine_data.weather.load_open_meteo_weather "PATH_TO_RETAINED_JSON"
```

Freshness preserves the existing output fields and latest valid timestamp;
weather/ocean age now uses the latest nonforecast valid time or ingestion
time for forecast-only data, not the furthest prediction timestamp. WPI
success is included in port ingestion freshness.

## Final acceptance

- Run provider-backed bounded refreshes and load the resulting raw AIS, ocean
  and weather into the existing database using the existing audited loaders.
- Verify all core releases, actual API routes, forecast flags and current vs
  stale data, with explicit coverage and quality. Do not claim team acceptance
  until Objective 1/3/4 consumers are tested.
- Keep scheduled tasks disabled pending owner authorization; demonstrate a
  manual run and preview the intended bounded cadence. Never create paid
  resources or change IAM policies to bypass gates.
- AWS IAM browser login is owner-only. Verify existing legacy Bronze object
  using the private local file; preview release publication and stop if the
  approved transfer/storage limits are insufficient. No public fingerprints.
- Treat IOC as deferred until provider access is approved; GEBCO and protected
  areas remain future scope for the core MVP.
