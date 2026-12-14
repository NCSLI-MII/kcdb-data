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

"""Reference-data extractor, offline: a fake KCDB API in the shapes of the OpenAPI spec 1.0.13."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

import extract_kcdb_json
from tools.kcdb_api_extractor import (
    DEFAULT_PROFILES,
    KcdbApiClient,
    KcdbApiExtractConfig,
    KcdbApiExtractor,
)


def ref(id_: int, label: str, value: str) -> dict[str, Any]:
    return {"id": id_, "label": label, "value": value}


# (endpoint, params) -> rows; anything not listed answers 404 like the API does.
FAKE_API: dict[tuple[str, tuple[tuple[str, Any], ...]], list[dict[str, Any]]] = {
    ("/referenceData/metrologyArea", (("domainCode", "PHYSICS"),)): [
        ref(2, "EM", "Electricity and Magnetism"),
        ref(1, "AUV", "Acoustics, Ultrasound, Vibration"),
    ],
    ("/referenceData/branch", (("areaId", 1),)): [ref(1, "AUV/A", "Sound in air")],
    ("/referenceData/branch", (("areaId", 2),)): [ref(5, "EM/DC", "DC voltage, current and resistance")],
    ("/referenceData/service", (("branchId", 1),)): [ref(6, "6", "Audiometers")],
    ("/referenceData/service", (("branchId", 5),)): [ref(10, "1", "DC voltage")],
    ("/referenceData/subService", (("serviceId", 6),)): [ref(20, "1", "Response of audiometers")],
    ("/referenceData/subService", (("serviceId", 10),)): [ref(30, "1", "DC voltage sources")],
    ("/referenceData/individualService", (("subServiceId", 20),)): [
        ref(2, "2", "Bone-conduction response level"),
        ref(1, "1", "Air-conduction response level"),
    ],
    # subService 30 has no individual services: 404, as for a parent without children.
    ("/referenceData/quantity", ()): [ref(178, None, "AC voltage"), ref(3, None, "Absorbed dose")],
    ("/referenceData/nuclide", ()): [ref(1, "Co-60", "Cobalt-60")],
    ("/referenceData/country", ()): [ref(31, "CA", "Canada"), ref(12, "UY", "Uruguay")],
}


class FakeResponse:
    def __init__(self, status_code: int, payload: Any) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> Any:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeSession:
    """Stands in for requests.Session: answers from FAKE_API, records every call."""

    def __init__(self, api: dict = FAKE_API) -> None:
        self.api = api
        self.calls: list[tuple[str, dict]] = []

    def get(self, url: str, params: dict | None = None, timeout: int | None = None) -> FakeResponse:
        endpoint = url.split("/api/kcdb", 1)[1]
        self.calls.append((endpoint, dict(params or {})))
        rows = self.api.get((endpoint, tuple(sorted((params or {}).items()))))
        if rows is None:
            return FakeResponse(404, {"referenceData": []})
        return FakeResponse(200, {"referenceData": rows})


def make_extractor(tmp_path: Path, **config: Any) -> tuple[KcdbApiExtractor, FakeSession]:
    session = FakeSession()
    client = KcdbApiClient(session=session)
    cfg = KcdbApiExtractConfig(output_dir=tmp_path / "json", request_interval_seconds=0, **config)
    return KcdbApiExtractor(cfg, client=client), session


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def test_walk_records_parent_ids_and_fixes_individual_services(tmp_path: Path) -> None:
    extractor, session = make_extractor(tmp_path)
    extractor.run()
    tree = tmp_path / "json" / "global"

    branches = load(tree / "branches.json")
    assert [(b["label"], b["area_id"]) for b in branches] == [("AUV/A", 1), ("EM/DC", 2)]

    # The legacy script read individual services from the subservice response; these are the real ones.
    individual = load(tree / "individual_services.json")
    assert [(r["id"], r["value"], r["subservice_id"]) for r in individual] == [
        (1, "Air-conduction response level", 20),
        (2, "Bone-conduction response level", 20),
    ]
    assert ("/referenceData/individualService", {"subServiceId": 30}) in session.calls


def test_service_classifications_match_the_app_and_cmc_keys(tmp_path: Path) -> None:
    extractor, _ = make_extractor(tmp_path)
    extractor.run()
    rows = load(tmp_path / "json" / "global" / "service_classifications.json")

    assert rows[0] == {
        "id": "AUV.AUV/A.6.1.1",
        "area_id": "AUV",
        "area": "Acoustics, Ultrasound, Vibration",
        "branch_id": "AUV/A",
        "branch": "Sound in air",
        "service": "Audiometers",
        "subservice": "Response of audiometers",
        "individualservice": "Air-conduction response level",
        "individual_service_id": 1,
        "physics_code": "6.1.1",
        "kcdb_service_category": "AUV/A-6.1.1",
    }
    assert [r["id"] for r in rows] == ["AUV.AUV/A.6.1.1", "AUV.AUV/A.6.1.2"]


def test_rows_sorted_numerically_by_id(tmp_path: Path) -> None:
    extractor, _ = make_extractor(tmp_path)
    extractor.run()
    tree = tmp_path / "json" / "global"
    assert [r["id"] for r in load(tree / "metrology_areas.json")] == [1, 2]
    assert [r["id"] for r in load(tree / "quantities.json")] == [3, 178]


def test_every_profile_gets_a_tree_and_manifest(tmp_path: Path) -> None:
    extractor, session = make_extractor(tmp_path)
    result = extractor.run()

    assert set(result.profiles) == {p.name for p in DEFAULT_PROFILES}
    files = KcdbApiExtractConfig().collection_files
    for profile in DEFAULT_PROFILES:
        tree = tmp_path / "json" / profile.name
        manifest = load(tree / "manifest.json")
        assert manifest["dataset_name"] == "kcdb"
        assert manifest["parameters"]["profile"] == profile.name
        assert manifest["parameters"]["cmc_filter"] == profile.cmc_filter
        assert {n: c["file"] for n, c in manifest["collections"].items()} == files
        for item in manifest["collections"].values():
            # Same check as measurand-flask-app's fetch_resources.verify_tree.
            assert hashlib.sha256((tree / item["file"]).read_bytes()).hexdigest() == item["sha256"]

    # Reference data is fetched once, whatever the number of profiles.
    assert len(session.calls) == extractor.client.request_count == 1 + 2 + 2 + 2 + 2 + 3


def test_manifest_records_walked_endpoints(tmp_path: Path) -> None:
    extractor, _ = make_extractor(tmp_path)
    extractor.run()
    collections = load(tmp_path / "json" / "sim" / "manifest.json")["collections"]

    assert collections["metrology_areas"]["endpoint"] == "/referenceData/metrologyArea?domainCode=PHYSICS"
    assert collections["branches"]["endpoint"] == "/referenceData/branch?areaId={metrology_areas.id}"
    assert collections["individual_services"]["request_count"] == 2
    assert collections["individual_services"]["status_code"] == 404  # worst status seen in the walk
    assert collections["service_classifications"]["endpoint"].startswith("derived:")


def test_second_run_rewrites_no_collection(tmp_path: Path) -> None:
    make_extractor(tmp_path)[0].run()
    result = make_extractor(tmp_path)[0].run()
    assert result.changed_files == []
    assert all(c.skipped_write for p in result.profiles.values() for c in p.collections.values())


def test_dry_run_writes_nothing(tmp_path: Path) -> None:
    extractor, _ = make_extractor(tmp_path, dry_run=True)
    result = extractor.run()
    assert not (tmp_path / "json").exists()
    assert result.profiles["global"].collections["branches"].row_count == 2


def test_single_profile(tmp_path: Path) -> None:
    sim = [p for p in DEFAULT_PROFILES if p.name == "sim"]
    make_extractor(tmp_path, profiles=sim)[0].run()
    assert sorted(p.name for p in (tmp_path / "json").iterdir()) == ["sim"]


def test_extract_rows_wrappers() -> None:
    assert KcdbApiClient.extract_rows({"referenceData": [{"id": 1}]}) == [{"id": 1}]
    assert KcdbApiClient.extract_rows([{"id": 1}]) == [{"id": 1}]
    with pytest.raises(ValueError):
        KcdbApiClient.extract_rows({"unexpected": 1})


def test_real_session_retries_transient_get_errors() -> None:
    client = KcdbApiClient(retries=4)
    retry = client.session.get_adapter("https://www.bipm.org").max_retries
    assert retry.total == 4
    assert 503 in retry.status_forcelist
    assert client.session.headers["User-Agent"].startswith("kcdb-api-extractor/")


def test_cli_maps_flags_like_m_layer() -> None:
    args = extract_kcdb_json.build_parser().parse_args(
        ["--output-dir", "/tmp/x", "--profile", "sim", "--dry-run", "--no-sort", "--rewrite-unchanged"]
    )
    config = extract_kcdb_json.config_from_args(args)
    assert config.output_dir == Path("/tmp/x")
    assert [p.name for p in config.profiles] == ["sim"]
    assert config.dry_run and not config.sort_rows and not config.skip_unchanged and config.overwrite

    default = extract_kcdb_json.config_from_args(extract_kcdb_json.build_parser().parse_args([]))
    assert [p.name for p in default.profiles] == ["global", "sim"]
    assert default.output_dir == Path("source/json")
