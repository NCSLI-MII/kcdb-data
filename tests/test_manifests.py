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

"""
Release checks on the committed data (as in m-layer): every manifest must describe exactly
the files it ships with. measurand-flask-app's scripts/fetch_resources.py verifies every
``collections.<name>.file`` / ``.sha256`` entry of each pinned manifest; a mismatch here
would break its pin, so it fails here first. Skipped until data is committed.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tools.kcdb_api_extractor import DEFAULT_PROFILES, KcdbApiExtractConfig

ROOT = Path(__file__).resolve().parent.parent
JSON_DIR = ROOT / "source" / "json"
MANIFESTS = sorted(JSON_DIR.glob("*/manifest.json"))

needs_data = pytest.mark.skipif(not MANIFESTS, reason="no dataset committed yet")


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@needs_data
@pytest.mark.parametrize("manifest_path", MANIFESTS, ids=lambda p: str(p.relative_to(ROOT)))
def test_manifest_files_match_sha256(manifest_path: Path) -> None:
    collections = load(manifest_path).get("collections", {})
    assert collections, "manifest lists no collections"
    for name, item in collections.items():
        path = manifest_path.parent / item["file"]
        assert path.is_file(), f"{name}: missing {path.relative_to(ROOT)}"
        assert hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"], f"{name}: sha256 mismatch"


@needs_data
@pytest.mark.parametrize("manifest_path", MANIFESTS, ids=lambda p: str(p.relative_to(ROOT)))
def test_profile_tree_has_no_unlisted_files(manifest_path: Path) -> None:
    listed = {item["file"] for item in load(manifest_path)["collections"].values()}
    present = {p.name for p in manifest_path.parent.glob("*.json")} - {"manifest.json"}
    assert present == listed, f"unlisted: {sorted(present - listed)}, missing: {sorted(listed - present)}"


@needs_data
def test_committed_profiles_and_collections_match_the_extractor() -> None:
    assert {p.parent.name for p in MANIFESTS} == {p.name for p in DEFAULT_PROFILES}
    expected = KcdbApiExtractConfig().collection_files
    for manifest_path in MANIFESTS:
        manifest = load(manifest_path)
        assert {n: c["file"] for n, c in manifest["collections"].items()} == expected
        assert manifest["parameters"]["profile"] == manifest_path.parent.name
