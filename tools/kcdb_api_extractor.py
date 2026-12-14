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
Class-based BIPM KCDB API extraction tool (adapted from m-layer's mlayer_api_extractor).

Extracts KCDB reference data from the public API and writes stable, versionable JSON
files, one tree per extraction profile (``source/json/<profile>/``), each with a
``manifest.json`` in m-layer's shape plus a ``parameters`` block (D-072).

Records are the API's own ``{id, label, value}`` rows, normalised only for diff
stability (sorted rows, deterministic JSON). Rows of walked collections also carry
the numeric id of the parent they were requested for (``area_id``, ``branch_id``,
``service_id``, ``subservice_id``), since the API rows do not include it.
``service_classifications`` is derived from the walk in the shape measurand-flask-app
already loads, plus ``physics_code`` and ``kcdb_service_category``, the two keys
physics CMC records use to name their service.

Typical programmatic usage:

    from pathlib import Path

    from tools.kcdb_api_extractor import KcdbApiExtractConfig, KcdbApiExtractor

    result = KcdbApiExtractor(KcdbApiExtractConfig(output_dir=Path("./source/json"))).run()
"""

from __future__ import annotations

import hashlib
import json
import logging
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


LOG = logging.getLogger("kcdb_api_extractor")

# 0.1: physics reference data (areas → branches → services → subservices → individual services),
# quantities, nuclides, countries; derived service classifications.
EXTRACTOR_VERSION = "0.1.0"

DEFAULT_BASE_URL = "https://www.bipm.org/api/kcdb"


# =============================================================================
# Data structures
# =============================================================================


@dataclass
class CollectionConfig:
    """
    Configuration for one reference-data collection.

    A collection with a ``parent`` is walked: the endpoint is called once per row of
    the parent collection, with ``parent_param=<parent row id>``, and each returned row
    gets ``parent_key=<parent row id>``.
    """

    name: str
    endpoint: str
    output_file: str
    params: dict[str, str] = field(default_factory=dict)
    parent: str | None = None
    parent_param: str | None = None
    parent_key: str | None = None

    @property
    def endpoint_description(self) -> str:
        """Endpoint as recorded in the manifest, e.g. ``/referenceData/branch?areaId={metrology_areas.id}``."""
        query = dict(self.params)
        if self.parent and self.parent_param:
            query[self.parent_param] = f"{{{self.parent}.id}}"
        if not query:
            return self.endpoint
        return self.endpoint + "?" + "&".join(f"{k}={v}" for k, v in query.items())


@dataclass
class KcdbProfile:
    """
    One extraction profile: one output tree and one manifest.

    ``cmc_filter`` selects CMC records by field value (e.g. ``{"rmo": "SIM"}``); it is
    recorded in the manifest now and applied to CMCs from milestone 4 on.
    """

    name: str
    description: str
    cmc_filter: dict[str, str] | None = None


DEFAULT_PROFILES: tuple[KcdbProfile, ...] = (
    KcdbProfile("global", "All countries"),
    KcdbProfile("sim", "CMCs whose RMO is SIM (the global records filtered on rmo)", {"rmo": "SIM"}),
)


@dataclass
class CollectionExtractResult:
    """
    Result for one extracted collection in one profile tree.
    """

    name: str
    endpoint: str
    output_file: str
    row_count: int
    sha256: str | None = None
    changed: bool = False
    skipped_write: bool = False
    status_code: int | None = None
    request_count: int = 0


@dataclass
class KcdbProfileResult:
    """
    Result for one profile tree.
    """

    profile: KcdbProfile
    output_dir: str
    manifest_path: str
    collections: dict[str, CollectionExtractResult] = field(default_factory=dict)

    @property
    def total_rows(self) -> int:
        return sum(item.row_count for item in self.collections.values())

    @property
    def changed_files(self) -> list[str]:
        return [item.output_file for item in self.collections.values() if item.changed]


@dataclass
class KcdbApiExtractResult:
    """
    Result returned by KcdbApiExtractor.run().
    """

    generated_at_utc: str
    base_url: str
    output_dir: str
    dry_run: bool
    profiles: dict[str, KcdbProfileResult] = field(default_factory=dict)

    @property
    def total_rows(self) -> int:
        return sum(item.total_rows for item in self.profiles.values())

    @property
    def changed_files(self) -> list[str]:
        return [f for item in self.profiles.values() for f in item.changed_files]


def default_collection_configs() -> list[CollectionConfig]:
    """Reference-data collections, in walk order (parents before children)."""
    return [
        CollectionConfig(
            "metrology_areas", "/referenceData/metrologyArea", "metrology_areas.json",
            params={"domainCode": "PHYSICS"},
        ),
        CollectionConfig(
            "branches", "/referenceData/branch", "branches.json",
            parent="metrology_areas", parent_param="areaId", parent_key="area_id",
        ),
        CollectionConfig(
            "services", "/referenceData/service", "services.json",
            parent="branches", parent_param="branchId", parent_key="branch_id",
        ),
        CollectionConfig(
            "subservices", "/referenceData/subService", "subservices.json",
            parent="services", parent_param="serviceId", parent_key="service_id",
        ),
        CollectionConfig(
            "individual_services", "/referenceData/individualService", "individual_services.json",
            parent="subservices", parent_param="subServiceId", parent_key="subservice_id",
        ),
        CollectionConfig("quantities", "/referenceData/quantity", "quantities.json"),
        CollectionConfig("nuclides", "/referenceData/nuclide", "nuclides.json"),
        CollectionConfig("countries", "/referenceData/country", "countries.json"),
    ]


#: Derived collections: name -> (output file, description recorded as the manifest endpoint).
DERIVED_COLLECTIONS: dict[str, tuple[str, str]] = {
    "service_classifications": (
        "service_classifications.json",
        "derived: metrology_areas → branches → services → subservices → individual_services",
    ),
}


@dataclass
class KcdbApiExtractConfig:
    """
    Configuration for API extraction.

    base_url:
        Base URL of the KCDB API.

    output_dir:
        Root of the profile trees; profile ``p`` is written to ``output_dir / p``.

    profiles:
        Profiles to write. Defaults to ``global`` and ``sim``.

    dry_run:
        Fetch and summarize data, but do not write collection files or manifests.

    overwrite:
        If True, write files. If False, fail when an output file exists.

    skip_unchanged:
        If True, avoid rewriting files whose content is unchanged.

    sort_rows:
        If True, sort rows before writing to produce stable Git diffs.

    timeout_seconds / retries:
        Per-request timeout and retry attempts for transient HTTP failures.

    request_interval_seconds:
        Pause between requests, to stay polite to the public API (the walk makes a few
        hundred GET requests).
    """

    base_url: str = DEFAULT_BASE_URL
    output_dir: Path = Path("./source/json")
    profiles: list[KcdbProfile] = field(default_factory=lambda: list(DEFAULT_PROFILES))

    timeout_seconds: int = 30
    retries: int = 3
    request_interval_seconds: float = 0.1

    dry_run: bool = False
    overwrite: bool = True
    skip_unchanged: bool = True
    sort_rows: bool = True

    user_agent: str = f"kcdb-api-extractor/{EXTRACTOR_VERSION}"

    collection_configs: list[CollectionConfig] = field(default_factory=default_collection_configs)

    @property
    def collection_files(self) -> dict[str, str]:
        """Every collection name -> output file, fetched and derived."""
        files = {c.name: c.output_file for c in self.collection_configs}
        files.update({name: spec[0] for name, spec in DERIVED_COLLECTIONS.items()})
        return files


# =============================================================================
# API client
# =============================================================================


class KcdbApiClient:
    """
    Small HTTP client for the KCDB API.
    """

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout_seconds: int = 30,
        retries: int = 3,
        request_interval_seconds: float = 0.0,
        user_agent: str = f"kcdb-api-extractor/{EXTRACTOR_VERSION}",
        logger: logging.Logger | None = None,
        session: requests.Session | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.retries = retries
        self.request_interval_seconds = request_interval_seconds
        self.user_agent = user_agent
        self.logger = logger or LOG
        self.request_count = 0

        self.session = session or self._build_session()

    def _build_session(self) -> requests.Session:
        session = requests.Session()

        retry = Retry(
            total=self.retries,
            connect=self.retries,
            read=self.retries,
            status=self.retries,
            backoff_factor=0.5,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset(["GET"]),
        )

        adapter = HTTPAdapter(max_retries=retry)
        session.mount("http://", adapter)
        session.mount("https://", adapter)

        session.headers.update(
            {
                "Accept": "application/json",
                "User-Agent": self.user_agent,
            }
        )

        return session

    def get_reference(
        self,
        endpoint: str,
        params: dict[str, Any] | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        """
        GET one reference-data endpoint.

        A 404 means "no rows for this parent" (the API documents 404 on reference
        endpoints); it returns an empty list instead of raising.
        """

        url = self.build_url(endpoint)

        if self.request_count and self.request_interval_seconds > 0:
            time.sleep(self.request_interval_seconds)

        self.logger.debug("Fetching %s %s", url, params or "")
        response = self.session.get(url, params=params, timeout=self.timeout_seconds)
        self.request_count += 1
        status_code = response.status_code

        if status_code == 404:
            self.logger.warning("No rows (404): %s %s", url, params or "")
            return [], status_code

        response.raise_for_status()

        return self.extract_rows(response.json()), status_code

    def build_url(self, endpoint: str) -> str:
        endpoint = endpoint.strip()

        if endpoint.startswith("http://") or endpoint.startswith("https://"):
            return endpoint

        if not endpoint.startswith("/"):
            endpoint = f"/{endpoint}"

        return f"{self.base_url}{endpoint}"

    @staticmethod
    def extract_rows(payload: Any) -> list[dict[str, Any]]:
        """
        Accepts either:
        - a top-level list;
        - or a wrapper object with referenceData (KCDB reference data) or data/results/items.
        """

        if isinstance(payload, list):
            return payload

        if isinstance(payload, dict):
            for key in ["referenceData", "data", "results", "items"]:
                value = payload.get(key)
                if isinstance(value, list):
                    return value

        raise ValueError(
            "API response did not contain a list or a supported collection wrapper"
        )


# =============================================================================
# Writer (as in m-layer)
# =============================================================================


class StableJsonDatasetWriter:
    """
    Writes stable JSON files and a manifest.
    """

    def __init__(
        self,
        *,
        output_dir: Path,
        skip_unchanged: bool = True,
        overwrite: bool = True,
        logger: logging.Logger | None = None,
    ) -> None:
        self.output_dir = output_dir
        self.skip_unchanged = skip_unchanged
        self.overwrite = overwrite
        self.logger = logger or LOG

    def write_collection(
        self,
        *,
        filename: str,
        rows: list[dict[str, Any]],
    ) -> tuple[Path, str, bool, bool]:
        """
        Writes one JSON collection.

        Returns:
            path, sha256, changed, skipped_write
        """

        self.output_dir.mkdir(parents=True, exist_ok=True)

        path = self.output_dir / filename
        content = self.render_json(rows)
        new_hash = self.sha256_bytes(content)

        if path.exists():
            old_hash = self.sha256_file(path)

            if old_hash == new_hash and self.skip_unchanged:
                self.logger.info("Unchanged: %s", path)
                return path, new_hash, False, True

            if not self.overwrite:
                raise FileExistsError(
                    f"Output file already exists and overwrite=False: {path}"
                )

        self.atomic_write_bytes(path, content)
        self.logger.info("Wrote %s", path)

        return path, new_hash, True, False

    def write_manifest(
        self,
        *,
        manifest_path: Path,
        manifest: dict[str, Any],
    ) -> tuple[str, bool, bool]:
        """
        Writes manifest JSON.

        Returns:
            sha256, changed, skipped_write
        """

        manifest_path.parent.mkdir(parents=True, exist_ok=True)

        content = self.render_json(manifest)
        new_hash = self.sha256_bytes(content)

        if manifest_path.exists():
            old_hash = self.sha256_file(manifest_path)

            if old_hash == new_hash and self.skip_unchanged:
                self.logger.info("Manifest unchanged: %s", manifest_path)
                return new_hash, False, True

            if not self.overwrite:
                raise FileExistsError(
                    f"Manifest already exists and overwrite=False: {manifest_path}"
                )

        self.atomic_write_bytes(manifest_path, content)
        self.logger.info("Wrote manifest %s", manifest_path)

        return new_hash, True, False

    @staticmethod
    def render_json(data: Any) -> bytes:
        return (
            json.dumps(
                data,
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
            + "\n"
        ).encode("utf-8")

    @staticmethod
    def atomic_write_bytes(path: Path, content: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)

        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=str(path.parent),
            delete=False,
        ) as tmp:
            tmp.write(content)
            tmp_path = Path(tmp.name)

        tmp_path.replace(path)

    @staticmethod
    def sha256_file(path: Path) -> str:
        digest = hashlib.sha256()

        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                digest.update(chunk)

        return digest.hexdigest()

    @staticmethod
    def sha256_bytes(content: bytes) -> str:
        return hashlib.sha256(content).hexdigest()


# =============================================================================
# Extractor
# =============================================================================


@dataclass
class _FetchedCollection:
    rows: list[dict[str, Any]]
    endpoint: str
    status_code: int | None
    request_count: int


class KcdbApiExtractor:
    """
    Main class-based extraction tool: fetch reference data once, derive service
    classifications, then write every profile tree with its manifest.
    """

    def __init__(
        self,
        config: KcdbApiExtractConfig,
        *,
        client: KcdbApiClient | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.config = config
        self.logger = logger or LOG

        self.client = client or KcdbApiClient(
            base_url=config.base_url,
            timeout_seconds=config.timeout_seconds,
            retries=config.retries,
            request_interval_seconds=config.request_interval_seconds,
            user_agent=config.user_agent,
            logger=self.logger,
        )

    def run(self) -> KcdbApiExtractResult:
        result = KcdbApiExtractResult(
            generated_at_utc=self.now_utc_iso(),
            base_url=self.config.base_url,
            output_dir=str(self.config.output_dir),
            dry_run=self.config.dry_run,
        )

        fetched = self.fetch_reference_data()
        fetched["service_classifications"] = _FetchedCollection(
            rows=self.derive_service_classifications(fetched),
            endpoint=DERIVED_COLLECTIONS["service_classifications"][1],
            status_code=None,
            request_count=0,
        )

        for profile in self.config.profiles:
            result.profiles[profile.name] = self.write_profile(profile, fetched, result.generated_at_utc)

        self.log_result_summary(result)

        return result

    # -- fetching -------------------------------------------------------------

    def fetch_reference_data(self) -> dict[str, _FetchedCollection]:
        fetched: dict[str, _FetchedCollection] = {}

        for collection in self.config.collection_configs:
            if collection.parent is None:
                rows, status = self.client.get_reference(collection.endpoint, collection.params or None)
                fetched[collection.name] = _FetchedCollection(
                    rows=rows, endpoint=collection.endpoint_description, status_code=status, request_count=1
                )
                continue

            if collection.parent not in fetched:
                raise ValueError(f"{collection.name}: parent {collection.parent} must come earlier")

            rows: list[dict[str, Any]] = []
            worst_status: int | None = None
            parents = fetched[collection.parent].rows
            for parent in parents:
                params = dict(collection.params)
                params[collection.parent_param] = parent["id"]
                children, status = self.client.get_reference(collection.endpoint, params)
                worst_status = status if worst_status is None else max(worst_status, status)
                rows.extend({**child, collection.parent_key: parent["id"]} for child in children)

            fetched[collection.name] = _FetchedCollection(
                rows=rows,
                endpoint=collection.endpoint_description,
                status_code=worst_status,
                request_count=len(parents),
            )
            self.logger.info("%s: %s rows from %s requests", collection.name, len(rows), len(parents))

        return fetched

    @staticmethod
    def derive_service_classifications(
        fetched: dict[str, _FetchedCollection],
    ) -> list[dict[str, Any]]:
        """
        One row per individual service, in the shape measurand-flask-app loads
        (``id`` = ``area.branch.service.subservice.individual`` labels), plus
        ``physics_code`` (``service.subservice.individual`` labels) and
        ``kcdb_service_category`` (``<branch label>-<physics_code>``) as used by CMCs.
        """

        def by_id(name: str) -> dict[Any, dict[str, Any]]:
            return {row["id"]: row for row in fetched[name].rows}

        areas = by_id("metrology_areas")
        branches = by_id("branches")
        services = by_id("services")
        subservices = by_id("subservices")

        rows = []
        for individual in fetched["individual_services"].rows:
            subservice = subservices[individual["subservice_id"]]
            service = services[subservice["service_id"]]
            branch = branches[service["branch_id"]]
            area = areas[branch["area_id"]]
            physics_code = ".".join([service["label"], subservice["label"], individual["label"]])
            rows.append(
                {
                    "id": ".".join([area["label"], branch["label"], physics_code]),
                    "area_id": area["label"],
                    "area": area["value"],
                    "branch_id": branch["label"],
                    "branch": branch["value"],
                    "service": service["value"],
                    "subservice": subservice["value"],
                    "individualservice": individual["value"],
                    "individual_service_id": individual["id"],
                    "physics_code": physics_code,
                    "kcdb_service_category": f"{branch['label']}-{physics_code}",
                }
            )
        return rows

    # -- writing --------------------------------------------------------------

    def write_profile(
        self,
        profile: KcdbProfile,
        fetched: dict[str, _FetchedCollection],
        generated_at_utc: str,
    ) -> KcdbProfileResult:
        output_dir = self.config.output_dir / profile.name
        manifest_path = output_dir / "manifest.json"
        writer = StableJsonDatasetWriter(
            output_dir=output_dir,
            skip_unchanged=self.config.skip_unchanged,
            overwrite=self.config.overwrite,
            logger=self.logger,
        )
        profile_result = KcdbProfileResult(
            profile=profile, output_dir=str(output_dir), manifest_path=str(manifest_path)
        )

        for name, filename in self.config.collection_files.items():
            item = fetched[name]
            rows = self.normalize_collection(name, item.rows)
            output_path = output_dir / filename

            if self.config.dry_run:
                self.logger.info("Dry run: would write %s rows to %s", len(rows), output_path)
                sha256, changed, skipped = None, False, True
            else:
                output_path, sha256, changed, skipped = writer.write_collection(filename=filename, rows=rows)

            profile_result.collections[name] = CollectionExtractResult(
                name=name,
                endpoint=item.endpoint,
                output_file=str(output_path),
                row_count=len(rows),
                sha256=sha256,
                changed=changed,
                skipped_write=skipped,
                status_code=item.status_code,
                request_count=item.request_count,
            )

        if not self.config.dry_run:
            writer.write_manifest(
                manifest_path=manifest_path,
                manifest=self.build_manifest(profile_result, generated_at_utc),
            )

        return profile_result

    def normalize_collection(
        self,
        collection_name: str,
        rows: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        normalized = list(rows)

        if self.config.sort_rows:
            normalized.sort(key=lambda row: self.sort_key(collection_name, row))

        return normalized

    @staticmethod
    def sort_key(collection_name: str, row: dict[str, Any]) -> tuple[Any, ...]:
        """
        Stable per-collection sort key: numeric ids numerically, then the parent id,
        so a child listed under two parents keeps a fixed order.
        """

        def num(value: Any) -> tuple[int, Any]:
            return (0, value) if isinstance(value, int) else (1, str(value))

        parent = next(
            (row[k] for k in ("area_id", "branch_id", "service_id", "subservice_id") if k in row),
            "",
        )
        if collection_name == "service_classifications":
            return (str(row.get("id", "")),)
        return (num(row.get("id", "")), num(parent), str(row.get("label", "")), str(row.get("value", "")))

    def build_manifest(self, profile_result: KcdbProfileResult, generated_at_utc: str) -> dict[str, Any]:
        collections = {}

        for name, item in profile_result.collections.items():
            collections[name] = {
                "endpoint": item.endpoint,
                "file": Path(item.output_file).name,
                "row_count": item.row_count,
                "sha256": item.sha256,
                "changed": item.changed,
                "skipped_write": item.skipped_write,
                "status_code": item.status_code,
                "request_count": item.request_count,
            }

        profile = profile_result.profile
        return {
            "dataset_name": "kcdb",
            "generated_at_utc": generated_at_utc,
            "source": {
                "type": "api",
                "base_url": self.config.base_url,
            },
            "tool": {
                "name": "kcdb-api-extractor",
                "version": EXTRACTOR_VERSION,
            },
            "parameters": {
                "profile": profile.name,
                "description": profile.description,
                "cmc_filter": profile.cmc_filter,
                "query_date": generated_at_utc[:10],
            },
            "collections": collections,
            "summary": {
                "collection_count": len(collections),
                "total_rows": profile_result.total_rows,
                "changed_files": profile_result.changed_files,
            },
        }

    def log_result_summary(self, result: KcdbApiExtractResult) -> None:
        self.logger.info("=" * 72)
        self.logger.info("KCDB API extraction summary")
        self.logger.info("=" * 72)
        self.logger.info("Output path: %s", result.output_dir)
        self.logger.info("Base URL: %s", result.base_url)
        self.logger.info("Dry run: %s", result.dry_run)
        self.logger.info("Requests: %s", self.client.request_count)

        for profile_name, profile_result in result.profiles.items():
            self.logger.info("Profile %s (%s rows)", profile_name, profile_result.total_rows)
            for name, item in profile_result.collections.items():
                status = "changed" if item.changed else "unchanged/skipped"
                self.logger.info(
                    "  %-24s rows=%s status=%s file=%s",
                    name,
                    item.row_count,
                    status,
                    item.output_file,
                )

    @staticmethod
    def now_utc_iso() -> str:
        return datetime.now(timezone.utc).replace(microsecond=0).isoformat()
