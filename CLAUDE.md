# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.
Cross-repo decisions, the dependency map and status live in the prismet-meta hub (`../docs/`); its CLAUDE.md also loads when Claude starts here from the hub checkout.

## What this is

`NCSLI-MII/kcdb-data` (renamed from `kcdb-api-query`, D-072): versioned datasets of BIPM KCDB reference data and
CMCs, extracted through the public KCDB API (`https://www.bipm.org/api/kcdb`, OpenAPI at `/api/kcdb/v3/api-docs`),
on the pattern of the sister repo `m-layer` (`../m-layer`). Consumer: measurand-flask-app, which still commits
`resources/kcdb/*.json` and will pin a kcdb-data tag in `resources.lock.json` (flask-app #183).

Plan, decisions and milestones: `docs/plan-v1.md` (issue #3). Decided (D-072): raw API records normalised only for
diff stability; one tree per profile (`source/json/sim/`, `source/json/global/`), each with an m-layer-shaped
`manifest.json` plus a `parameters` block; curated CMC → taxon links in `curation/cmc_taxon_links.json`, validated
against a pinned measurand-taxonomy tag; m-layer code is copied and adapted with the same names (no shared package
yet).

## Commands

uv-managed (`pyproject.toml`, `uv.lock`, Python 3.12+); not an installable package (`[tool.uv] package = false`).
Run from the repo root: root entry points import `tools.*`.

```bash
uv sync --frozen --all-groups
uv run python extract_kcdb_json.py                 # needs the public KCDB API; writes source/json/<profile>/
uv run python extract_kcdb_json.py --profile sim --dry-run --log-level DEBUG
uv run pytest -q                                  # all tests
uv run ruff check --select E9,F63,F7,F82,F811 .   # error-only lint, as in CI
uv lock --check                                   # CI fails if uv.lock is stale
```

The 2022 script is kept read-only in `legacy/` until the new extractor reaches parity, then removed:
`uv run --with xmltodict python legacy/kcdbquery.py --refonly 1`. Its known defects (`type=bool` flags,
individual services read from the subservice response, reference outputs ignore `--path`) are fixed in the new
tools, not there. Ruff excludes `legacy/`.

## Architecture

Mirrors m-layer (read `../m-layer/CLAUDE.md` and its `tools/` before adding a tool; reuse its class names, CLI flags
and manifest shape). Milestone 3 (reference data) is in place; CMCs, taxon links and releases follow:
- Thin root CLIs (`extract_kcdb_json.py`, `build_release.py`, `validate_taxon_links.py`) over `tools/`.
- `tools/kcdb_api_extractor.py`: `KcdbApiExtractConfig` (collections via `default_collection_configs()`: walked
  collections declare `parent`/`parent_param`/`parent_key`; `DERIVED_COLLECTIONS`) → `KcdbApiClient` (retrying
  GET session; a 404 means "no children" and yields no rows) → `KcdbApiExtractor.run()` fetches once, derives
  `service_classifications`, then writes every profile tree with `StableJsonDatasetWriter` (copied from m-layer:
  deterministic JSON, sha256, unchanged files not rewritten) and a manifest with a `parameters` block.
- Profiles are `DEFAULT_PROFILES` in code: `global`, and `sim` (`cmc_filter={"rmo": "SIM"}`, applied to CMCs from
  milestone 4). Adding a collection touches `default_collection_configs()` and the committed manifests;
  `tests/test_manifests.py` checks committed trees against the extractor.
- Tests never touch the network: recorded fixtures and fake sessions.

## Workflow

Issue → branch (`<issue#>-<slug>`) → PR → merge on GitHub (`NCSLI-MII/kcdb-data`, default branch `main`).
`ci.yml` (every PR and main push): lint (`uv lock --check`, ruff error-only) and pytest. Releases (milestone 6):
semver tags, MAJOR when a collection or file is removed or reshaped, MINOR for a new profile or collection.

New Python files carry the header in `tests/test_repository.py` (NRC Crown copyright line plus the AI Zone
assistance disclosure); a test enforces it outside `legacy/`. This repository is public: keep NRC-internal details
(internal hosts, deployments) out of code, docs and PR text.
