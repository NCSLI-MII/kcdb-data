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
Command-line entry point for extracting BIPM KCDB API data to JSON (same flags as
m-layer's extract_mlayer_json.py where they apply).
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

from tools.kcdb_api_extractor import (
    DEFAULT_BASE_URL,
    DEFAULT_PROFILES,
    KcdbApiExtractConfig,
    KcdbApiExtractor,
)


LOG = logging.getLogger("extract_kcdb_json")

PROFILES = {profile.name: profile for profile in DEFAULT_PROFILES}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Extract BIPM KCDB reference data to stable JSON files, one tree per profile "
            "(<output-dir>/<profile>/ with manifest.json)."
        )
    )

    parser.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
        help="Base URL for the KCDB API.",
    )

    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("./source/json"),
        help="Root directory of the profile trees.",
    )

    parser.add_argument(
        "--profile",
        action="append",
        choices=sorted(PROFILES),
        default=None,
        help="Profile to write (repeatable). Default: all profiles.",
    )

    parser.add_argument(
        "--timeout",
        type=int,
        default=30,
        help="HTTP request timeout in seconds.",
    )

    parser.add_argument(
        "--retries",
        type=int,
        default=3,
        help="Number of retries for transient HTTP errors.",
    )

    parser.add_argument(
        "--request-interval",
        type=float,
        default=0.1,
        help="Pause in seconds between API requests.",
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fetch and summarize data, but do not write files.",
    )

    parser.add_argument(
        "--no-sort",
        action="store_true",
        help="Do not sort rows before writing JSON.",
    )

    parser.add_argument(
        "--rewrite-unchanged",
        action="store_true",
        help="Rewrite JSON files even when content is unchanged.",
    )

    parser.add_argument(
        "--no-overwrite",
        action="store_true",
        help="Fail if an output file already exists.",
    )

    parser.add_argument(
        "--log-level",
        default="INFO",
        help="Logging level. Example: DEBUG, INFO, WARNING.",
    )

    return parser


def config_from_args(args: argparse.Namespace) -> KcdbApiExtractConfig:
    profiles = [PROFILES[name] for name in args.profile] if args.profile else list(DEFAULT_PROFILES)
    return KcdbApiExtractConfig(
        base_url=args.base_url,
        output_dir=args.output_dir,
        profiles=profiles,
        timeout_seconds=args.timeout,
        retries=args.retries,
        request_interval_seconds=args.request_interval,
        dry_run=args.dry_run,
        overwrite=not args.no_overwrite,
        skip_unchanged=not args.rewrite_unchanged,
        sort_rows=not args.no_sort,
    )


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=getattr(logging, args.log_level.upper()),
        format="%(levelname)s %(name)s: %(message)s",
    )

    extractor = KcdbApiExtractor(config_from_args(args))

    try:
        result = extractor.run()
    except Exception:
        LOG.exception("KCDB API extraction failed")
        return 1

    LOG.info("Extraction complete")
    LOG.info("Total rows: %s", result.total_rows)
    LOG.info("Changed files: %s", result.changed_files)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
