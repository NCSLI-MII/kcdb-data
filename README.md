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
| 2. Scaffold: uv project, lint, tests, CI; 2022 script moved to `legacy/` | this branch |
| 3. Reference data extractor | next |
| 4. Physics CMCs, `sim` and `global` profiles | |
| 5. Curated CMC → taxon links | |
| 6. Release workflow, first tag | |

No dataset has been released yet.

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
