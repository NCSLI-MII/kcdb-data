#!/usr/bin/env python3
# vim:fenc=utf-8
#
# Copyright © His Majesty the King in Right of Canada, as represented by the
# National Research Council of Canada, 2026.
#
# AI Zone assistance disclosure:
#
# Portions of this file were generated or refined with the assistance of
# NRC's AI Zone, using user-provided requirements, existing project code,
# and supporting context.
#
# AI-generated suggestions have been reviewed and adapted by the responsible
# developer/team. The responsible developer/team remains accountable for
# validating correctness, security, privacy, accessibility, licensing,
# maintainability, and compliance with applicable NRC and Government of Canada
# policies, standards, and procedures before deployment or operational use.

"""Repository layout and conventions (scaffold, docs/plan-v1.md milestone 2)."""

from __future__ import annotations

import py_compile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HEADER_MARKER = "AI Zone assistance disclosure"


def _python_files() -> list[Path]:
    skip = {"legacy", ".venv", ".git"}
    return sorted(
        p for p in ROOT.rglob("*.py")
        if not skip.intersection(p.relative_to(ROOT).parts) and p.stat().st_size > 0
    )


def test_pyproject_matches_m_layer_conventions() -> None:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text())
    assert data["project"]["name"] == "kcdb-data"
    assert data["project"]["requires-python"] == ">=3.12"
    assert data["tool"]["uv"]["package"] is False
    assert data["tool"]["pytest"]["ini_options"]["pythonpath"] == ["."]
    assert (ROOT / ".python-version").read_text().strip() == "3.12"


def test_lockfile_is_committed() -> None:
    assert (ROOT / "uv.lock").is_file()


def test_new_python_files_carry_the_header() -> None:
    missing = [str(p.relative_to(ROOT)) for p in _python_files() if HEADER_MARKER not in p.read_text()]
    assert not missing, f"add the NRC header (see CLAUDE.md) to: {missing}"


def test_legacy_script_still_compiles(tmp_path: Path) -> None:
    # Kept read-only until the new extractor reaches parity; it must at least stay importable.
    py_compile.compile(str(ROOT / "legacy" / "kcdbquery.py"), cfile=str(tmp_path / "kcdbquery.pyc"), doraise=True)
