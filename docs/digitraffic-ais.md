# Free regional AIS fallback

Digitraffic is an official Fintraffic open-data source for Finnish waterways.
The manual adapter supplements AISStream through the existing AIS loader,
Bronze/Silver/Gold pipeline and API contracts. It creates no tables, subscriptions
or scheduled jobs. Existing source files, releases and database positions remain.

Preview and execution:

```powershell
python -m backend.marine_data.ais.digitraffic
python -m backend.marine_data.ais.digitraffic --execute
# Only after confirming and backing up the intended database:
python -m backend.marine_data.ais.digitraffic --execute --load-database
```

Execution makes one HTTPS GET with an application identification header and gzip,
requesting the last ten minutes. It bounds the response to 5 MiB and 5,000
features. No credentials or registration are required. The complete received
response is retained with retrieval time, query parameters and attribution.
Invalid/future positions are rejected; records older than ten minutes at capture
are explicitly ignored. Empty or wholly stale captures never replace a release.
The existing rejection gate remains 5 percent.

`timestampExternal` is the provider's location-record time in milliseconds since
the Unix epoch; it maps to `observed_at`. The `timestamp` field is only a UTC
second-of-minute indicator and is not used as a full observation timestamp.
The adapter converts knots to m/s and maps AIS unavailable-value sentinels to
null. Names, IMO, dimensions and vessel types are left null when not supplied.
It does not infer vessel identity details or synthesize position times.

Source is `fintraffic-digitraffic` throughout. Freshness includes both supported
providers, so **fresh aggregate AIS does not imply fresh India coverage**.
Consumers must query `/api/v1/vessels?source=fintraffic-digitraffic` and apply
geographic/time filters. Use `source=aisstream` to inspect the earlier regional
capture separately. Current Gold AIS describes the newly selected provider;
earlier AISStream releases remain retained.

Source: **Fintraffic / digitraffic.fi**, licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
Changes: coordinate normalization, unit conversion, unavailable-value handling,
ten-minute selection and descriptive aggregation. Preserve this attribution,
the license link, source link and modification notice in downstream products.
The same information accompanies the raw envelope and Gold provenance coverage.

[Official marine documentation](https://www.digitraffic.fi/en/marine-traffic/),
[OpenAPI field definitions](https://meri.digitraffic.fi/swagger/openapi.json),
[terms](https://www.digitraffic.fi/en/terms-of-service/), and
[provider filtering](https://www.digitraffic.fi/en/marine-traffic/ais/).
Only class A messages are supplied; fishing vessels are filtered by the
provider. These data do not establish India-wide, worldwide, continuous or
navigation-grade monitoring. Manual repeat capture demonstrates repeatability;
scheduled operation remains subject to separate authorization.
