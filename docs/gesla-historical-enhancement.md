# Bounded GESLA historical sea-level enhancement

GESLA is an optional Objective 2 enhancement linked to Issue #16, not a new
core-MVP acceptance gate. IOC remains deferred. This integration writes only
local files, reusing the existing immutable Bronze, dataset lock, receipt and
atomic catalog primitives. The frozen SQL schema, API registry/routes, existing
dataset catalogs, AWS receipts/ledger and disabled schedules are untouched.

## Release, permissions and attribution

Checked 21 December 2026: the [official downloads page](https://gesla787883612.wordpress.com/downloads/)
identifies **GESLA 4.1, July 2026** as the latest release and links the UHSLC
ERDDAP service used here. Access is a dated snapshot of that service, not a
claim that its responses can never be revised. The official metadata CSV is
retained byte-for-byte alongside the individual ERDDAP response files.

The [GESLA licence table](https://gesla787883612.wordpress.com/license/)
allows research and consultancy for the selected UHSLC_RQ and UHSLC_FD
contributors. It does not grant a single blanket licence for all contributors.
The implementation rejects other contributors until their terms are reviewed;
it does not infer an SPDX/Creative Commons licence from a paper's licence.
Station contributor, originator and website fields accompany every observation.

Acknowledge GESLA, UHSLC/JASL and the original station providers, and cite:

- Haigh et al. (2026), [GESLA Version 4](https://doi.org/10.5194/essd-2026-809), preprint.
- Haigh et al. (2023), [GESLA Version 3](https://doi.org/10.1002/gdj3.174).
- Woodworth et al. (2017), [Towards a global higher-frequency sea level dataset](https://doi.org/10.1002/gdj3.42).
- Caldwell, Merrifield and Thompson (2015), [JASL sea-level holdings, Version 5.5](https://doi.org/10.7289/V5V40S7W).

The [UHSLC attribution instructions](https://uhslc.soest.hawaii.edu/datainfo/)
also require recording the date through which Fast Delivery data were obtained.
These captures were retrieved on 21 December 2026 and end at 2018-12-31
23:00 UTC. FD receives preliminary quality control; do not label it Research
Quality. Dataset access/permissions do not warrant navigation or legal use.

## Bounded selection and observed coverage

The requested window is **2018-01-01 inclusive to 2019-01-01 exclusive, UTC**.
This provides one full annual cycle while keeping retrieval and local products
small. Seven individually constrained ERDDAP requests returned 6,218,003 bytes.
The separate acquisition ledger reserves capacity before each request, with a
20 MiB ceiling, 2 MiB response caps and no automatic retries. Verified captures
are reused on resume; failed attempts retain their reservations. Metadata
discovery was separately bounded to 6 MiB. No bulk GESLA archive or S3 object
was downloaded; the existing AWS transfer ledger is not used or increased.

| Station / region | Contributor | Raw/Silver rows | Objective 4 rows |
| --- | --- | ---: | ---: |
| Cochin, India / Arabian Sea | UHSLC_FD | 8,760 | 6,864 |
| Vishakhapatnam, India / Bay of Bengal | UHSLC_FD | 8,760 | 8,056 |
| Brest, France / North Atlantic | UHSLC_RQ | 8,760 | 8,760 |
| Honolulu, Hawaii / central Pacific | UHSLC_RQ | 8,760 | 8,760 |
| Valparaiso, Chile / southeast Pacific | UHSLC_RQ | 8,760 | 8,760 |
| Fremantle, Australia / southeast Indian Ocean | UHSLC_RQ | 8,760 | 8,743 |
| Mombasa, Kenya / western Indian Ocean | UHSLC_RQ | 8,760 | 8,734 |
| Total | | 61,320 | 58,677 |

All seven station metadata records say **datum Unspecified** and **No obvious
issues** for overall record quality. Those statements are preserved literally,
not upgraded into a common vertical reference or independent scientific QC.
There are 2,643 flagged missing slots; they remain in Silver and Objectives 1/3.
This is geographically diverse historical coverage, not worldwide or real-time.

## File contracts and model use

The dedicated receipt version is `gesla-1`. It is intentionally outside the
existing HTTP dataset registry: consumers read pinned local files. Existing
API contracts are not extended or changed.

- **Bronze:** content-addressed ZIP with original official metadata CSV, seven
  unmodified ERDDAP CSV responses and a manifest of request URLs, retrieval times,
  source release, byte counts, hashes and reviewed attribution.
- **Silver:** JSONL ordered by `(station_id, observed_at)`. Retains source UTC
  timestamp text, numeric text, quality/use flags, metres, normalized longitude
  and original longitude, station metadata, datum and row-level source lineage.
  Missing values become JSON null without losing the original token. ERDDAP UTC
  is not converted again using the metadata's source-file timezone offset.
  Identical duplicate timestamps are counted and deduplicated; conflicts fail.
- **Objective 1:** independent GeoJSON-feature JSONL with location, measurements,
  station metadata and provenance; includes flagged and missing values.
- **Objective 3:** independent evidence JSONL, with stable evidence identity,
  typed facts and provenance; includes flagged and missing values.
- **Objective 4:** independent historical time-series JSONL, strictly increasing
  within each station/record segment. Only finite non-missing observations with
  `qc_flag == 1` and `use_in_analysis == 1` qualify. This is stricter than GESLA's
  general analysis flag, which may include unreviewed/interpolated values.
  `seconds_since_previous` and `starts_new_segment` mark initial rows and any
  departure from the expected hourly interval. No filling, interpolation,
  prediction, resampling or vertical datum correction is performed.

GESLA flag meanings are documented in the [official format specification](https://gesla787883612.wordpress.com/format/).
Keep station record identifiers, including provider/datum segment suffixes,
separate. Absolute levels with unknown datums must not be pooled as if they
shared a reference. Build lags only inside uninterrupted station segments;
split train/validation/test chronologically, fit normalization on training data
only, and do not leak future observations into features. One year of filtered
input is a bounded modeling starting point, not a validated prediction model.

## Local execution and handoff

Use the existing environment; no dependency installation is required. Commands
below show the completed capture's paths. Do not re-acquire completed data.

```powershell
# Acquisition supports resume: verified CSVs are skipped.
python -m backend.marine_data.platform.gesla acquire data/raw/gesla-discovery/GESLA4-1_ALL.csv data/raw/gesla-2018-acquisition
# Publish only into the isolated enhancement root.
python -m backend.marine_data.platform.gesla publish data/raw/gesla-2018-acquisition/gesla-4.1-bounded.zip data/raw/gesla-enhancement
python -m backend.marine_data.platform.gesla verify data/raw/gesla-enhancement
python -m pytest tests/test_gesla.py -q
```

Pin `data/raw/gesla-enhancement/catalog/gesla/current.json`, then use its
`products.objective1`, `objective3` or `objective4` path, count and checksum.
All runtime files remain ignored/private. The verifier checks full Bronze,
Silver and Gold integrity, source replay, record counts and lineage before the
atomic pointer is published. Contract violations leave the previous pointer
intact. Independent consumer/model acceptance remains distinct from these
platform-side tests. This enhancement does not reopen completed core MVP work.

## Verified execution

Local publication and full source-to-product verification succeeded on
21 December 2026. All 61,320 Silver and Objective 1/3 rows and 58,677 Objective 4
rows passed integrity, count and lineage checks. An additional independent scan
checked every model row for strict time ordering, qualifying flags, missing-value
exclusion and accurate gap markers. The seven stations contain 26 uninterrupted
hourly segments in total; they must not be joined across gaps.

All 13 targeted tests passed, covering replay, resume, durable byte limits,
malformed units/identities/flags/times/coordinates, unknown datums, UTC handling,
duplicate conflicts, licence selection, unsafe bundle members, tampering and
preservation of the existing API registry. Existing catalog and AWS ledger bytes
matched their pre-publication snapshot. All four scheduled tasks remain disabled.
Private results are saved in `data/raw/gesla-enhancement/verification.json`.
