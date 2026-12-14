# kcdb-data

Versioned datasets extracted from the [BIPM KCDB](https://www.bipm.org/kcdb/) through its public API
(`https://www.bipm.org/api/kcdb`), and the standalone tools that produce them. Formerly `kcdb-api-query`.

The repository follows the same pattern as [m-layer](https://github.com/NCSLI-MII/m-layer): a reproducible
extraction CLI, diff-stable JSON under `source/json/`, a `manifest.json` with the query parameters and a sha256 per
file, and tagged releases that consumers pin and verify (the first consumer is
[measurand-flask-app](https://github.com/NCSLI-MII/measurand-flask-app)).

## Status

Work in progress (issue #3). The plan, decisions and milestones are in [docs/plan-v1.md](docs/plan-v1.md).

| Milestone | State |
|---|---|
| 2. Scaffold: uv project, lint, tests, CI; 2022 script moved to `legacy/` | done (#5) |
| 3. Reference data extractor | this branch |
| 4. Physics CMCs, `sim` and `global` profiles | |
| 5. Curated CMC → taxon links | |
| 6. Release workflow, first tag | |

No dataset has been released yet.

## Extracting

```bash
uv sync --frozen
uv run python extract_kcdb_json.py                       # all profiles into ./source/json/<profile>/
uv run python extract_kcdb_json.py --profile sim --dry-run --log-level DEBUG
uv run python extract_kcdb_json.py --help
```

Each profile tree holds one JSON file per collection and a `manifest.json` (endpoint, row count, sha256 and
whether the file changed, per collection, plus the extraction parameters). Files whose content did not change are
not rewritten, so the Git diff of `source/json/` is the review artefact. The reference-data walk makes a few hundred
GET requests (`--request-interval`, default 0.1 s, keeps it polite).

| Collection | KCDB API | Notes |
|---|---|---|
| `metrology_areas` | `referenceData/metrologyArea?domainCode=PHYSICS` | |
| `branches`, `services`, `subservices`, `individual_services` | `referenceData/{branch,service,subService,individualService}` per parent | each row gains its parent's id (`area_id`, `branch_id`, `service_id`, `subservice_id`) |
| `quantities`, `nuclides`, `countries` | `referenceData/{quantity,nuclide,country}` | |
| `service_classifications` | derived from the walk | id `area.branch.service.subservice.individual` (labels), plus `physics_code` and `kcdb_service_category` as used by CMC records |

## Known upstream gaps

Extraction of 2026-12-14 (API KCDB 1.0.13): 13 subservices have no individual services; the API answers 404, so
they yield no `service_classifications` row (the manifest records `status_code` 404 for `individual_services`).
Eleven are AUV/V vibration subservices that had individual services in 2024 (21.1–21.4, 22.1–22.4, 23.1, 23.2,
30.1; about 430 physics CMCs were classified under them then); the other two are L/DimMet-6.7 "Not attributed 1"
and PR/Fibre-7.11 "(inactive)". Milestone 4 reports CMCs whose `kcdbServiceCategory` has no classification.

## Development

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12+. Run commands from the repository root.

```bash
uv sync --frozen --all-groups
uv run pytest -q
uv run ruff check --select E9,F63,F7,F82,F811 .     # error-only lint, as in CI
```

## Legacy script

`legacy/kcdbquery.py` is the 2022 extraction script, kept unchanged until the new CLI reaches parity. It writes
CSV and JSON files into the current directory:

```bash
uv run --with xmltodict python legacy/kcdbquery.py --refonly 1
uv run --with xmltodict python legacy/kcdbquery.py --physics 1 -a EM T --country CA --path out/
```

Known issues (fixed in the new extractor, not here): any value given to `--refonly`, `--ir` or `--physics` enables
it (even `False`); individual services are read from the subservice response; reference outputs ignore `--path`.

## License

[CC BY-SA 4.0](LICENSE), as for m-layer.
