# Plan: versioned KCDB datasets (#3)

Status: draft for review; decisions below agreed 2026-12-11 (hub D-072). Tracks issue #3; consumer side is measurand-flask-app #183 (roadmap v0.15 U1 → A1).

## Goal

Turn this repository from a one-off script into a **dataset source** shaped like `m-layer`: a reproducible
extraction CLI over the public BIPM KCDB API, a diff-stable `source/json/` tree with a `manifest.json` (endpoint,
query parameters, row count, sha256 per collection), tests, and tagged GitHub releases that the flask app pins in
`resources.lock.json` and verifies with its existing `scripts/fetch_resources.py`.

First dataset: KCDB reference data plus **physics CMCs of SIM member NMIs** (all physics areas), with the curated
CMC → taxon links the app needs.

## Where we start

- `kcdbquery.py` (2022): plain functions, no retry, `type=bool` flags, reference outputs ignore `--path`,
  `individualService` read from the subservice response (line 212), physics and RI only, CSV output.
- The flask app commits `resources/kcdb/*.json` in its own export shape (flattened `baseUnit`, nested
  `{id,label,value}` refs, `measurands: [{name}]`), produced by `KcdbMapper.dumpKcdbRefData()`. Its mapper also has
  an API-shape loader (`_getPhysicsCmcData`: `cmcBaseUnit.unit`, `cmcUncertaintyBaseUnit.unit`).
- Taxon links exist only in `kcdb_cmc_physics_em_taxons_workshop_2024_demo.json`: **189 of 15,820** CMCs carry
  `measurands[].name` (e.g. `Measure.Voltage.AC`); the plain physics file has none.

## Target layout (mirrors m-layer)

```
pyproject.toml, uv.lock, .python-version      uv, Python 3.12+, package = false, deps: requests
extract_kcdb_json.py                          thin CLI → tools.kcdb_api_extractor
build_release.py                              thin CLI → tools.release_bundle
validate_taxon_links.py                       thin CLI → tools.taxon_links
tools/kcdb_api_extractor.py                   KcdbApiExtractConfig, KcdbApiClient, StableJsonDatasetWriter, KcdbApiExtractor
tools/release_bundle.py                       adapted from m-layer (reproducible tarball + sha256 + notes)
tools/taxon_links.py                          load/validate curated links against a taxonomy catalog
                                              (profiles: DEFAULT_PROFILES in tools/kcdb_api_extractor.py)
source/json/<profile>/                        collections + manifest.json (one tree per profile)
curation/cmc_taxon_links.json                 curated CMC → taxon links (+ manifest entry), see decision 2
tests/                                        test_manifests, test_extractor (fake HTTP), test_taxon_links, test_release_bundle
.github/workflows/ci.yml, release.yml         as in m-layer; optional scheduled refresh PR later
legacy/kcdbquery.py, legacy/combine.sh        kept read-only until the new CLI reaches parity, then removed
```

Names, flags and help text follow m-layer so the two tools read alike: `--output-dir`, `--dry-run`,
`--log-level`, `--timeout`, `--max-retries`, plus KCDB-specific `--profile`, `--areas`, `--status`.

## Dataset format

Raw KCDB API records (recommended, see decision 3), normalised only for diff stability: rows sorted by `id`,
deterministic JSON, unchanged files not rewritten.

| Collection | Source | Notes |
|---|---|---|
| `metrology_areas` | `GET referenceData/metrologyArea?domainCode=PHYSICS` | |
| `branches`, `services`, `subservices`, `individual_services` | `GET referenceData/{branch,service,subService,individualService}` walked per parent | fixes the line-212 bug |
| `service_classifications` | derived from the walk | id `area.branch.service.subservice.individual`, as today |
| `quantities`, `nuclides` | `GET referenceData/{quantity,nuclide}` | |
| `countries` | `GET referenceData/country` | country codes used by the search |
| `cmcs_physics` | `POST cmc/searchData/physics` per metrology area, `pageSize` up to 10000, paged by `totalPages` | `global`: all countries; `sim`: the global records with `rmo == "SIM"` |

`manifest.json` keeps m-layer's shape (`dataset_name`, `generated_at_utc`, `source`, `tool`, `summary`,
`collections.<name>.{file,endpoint,row_count,sha256,changed}`) and adds `parameters` (profile, areas, countries,
query date, request bodies) so a release states exactly what was asked of the API.

## Milestones (one PR each)

1. **Decisions** — done (D-072); rename the repo to `kcdb-data` (GitHub settings).
2. **Scaffold** — uv project, ruff, pytest, `ci.yml`; move the old script to `legacy/`; README and CLAUDE.md.
3. **Reference data** — client with retrying session and pagination, writer, manifest; tests with recorded
   fixtures (no network in CI).
4. **CMCs** — physics search per metrology area; `global` tree, `sim` tree filtered on `rmo`; counts and
   `versionApiKcdb` in the manifest; report CMCs whose `kcdbServiceCategory` has no service classification
   (the first extraction found 13 subservices without individual services, 11 of them AUV/V; see README).
5. **Taxon links** — seed `curation/cmc_taxon_links.json` from the 189 links in the app's demo file (keyed by
   `kcdbCode`, with KCDB `id`); validator against a pinned measurand-taxonomy tag; report links whose CMC is no
   longer in the extract.
6. **Release** — `release.yml` and `build_release.py` from m-layer; first tag `v0.1.0` (pre-release) for the app to
   try, `v1.0.0` once flask-app A1 pins it.
7. **Consumer (flask-app A1, #183)** — lock entry with `manifests: [source/json/sim/manifest.json, …]`; loader reads
   the raw API shape (extend `_getPhysicsCmcData`) plus the links file; retire `resources/kcdb/`.

Later: chemistry/biology (`cmc/searchData/chemistryAndBiology`) and ionizing radiation as further collections;
a scheduled workflow that re-extracts and opens a PR when the data changes; once both repos are stable, move the
shared pieces (`StableJsonDatasetWriter`, `release_bundle`, manifest helpers) into one small shared package.

## Decisions (2026-12-11, recorded as hub D-072, Proposed)

1. **Repository name:** rename to `kcdb-data` before the first tag (GitHub keeps redirects from `kcdb-api-query`).
2. **CMC → taxon links:** curated file in this repository (`curation/cmc_taxon_links.json`), released with the
   extract and validated against a pinned measurand-taxonomy tag.
3. **Record format:** raw API records; the app maps them (extending its API-shape loader).
4. **CMC scope:** `sim` and `global` profiles side by side in each release; the app chooses (global keeps today's
   counts), WG14 uses `sim`.
5. **Shared tooling:** copy and adapt m-layer's modules now with the same names; extract a shared package later
   only if needed.

## Verified against the OpenAPI spec (API KCDB 1.0.13, 2026-12-14)

- **No instrument or instrument-method endpoints.** `instrument` and `instrumentMethod` are plain strings on each
  physics CMC; the app's `kcdb_instrument*.json` ids are its own. The dataset carries no such collections; the app
  derives them from the CMC records.
- **No RMO filter in the search, but every CMC carries `rmo`.** The `sim` profile is the `global` extract filtered
  on `rmo == "SIM"`: one set of API calls, no country list to maintain, and both trees agree by construction.
  `countries` (`referenceData/country`) is still extracted for reference.
- **Paging:** responses give `totalElements`, `totalPages` and `versionApiKcdb`; `pageSize` goes up to 10000.
  Page by `totalPages`, check the record count against `totalElements`, and record `versionApiKcdb` in the manifest.
- **Search parameters to fix and record:** `status` (Published, Archived, Deleted, Greyed out; default: Published
  only) and `showTable` (uncertainty tables; default `false`, as the legacy script and the app use today).
- **Record shape:** physics CMCs have flat labels and values (`branchLabel`, `serviceValue`, `physicsCode`,
  `kcdbServiceCategory`, `quantityValue`) and unit objects (`cmcBaseUnit.unit`, …) but no reference-data ids. The
  app links them to service classifications through `physicsCode` / `kcdbServiceCategory`.
- **Also available, not in v1:** `chemistryAndBiology` and `radiation` search, `referenceData/{analyte,category,
  domain,radiationMedium,radiationSource}`, `quickSearch`.
- Still open: rate limits and terms of use (not in the spec); confirm on the first full run.
