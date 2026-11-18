#!/usr/bin/env python3
"""Regenerate the pinned Python runtime tree digest table.

This release gate reads the archive pins from ``launch/bootstrap.sh`` and
``launch/bootstrap.ps1``, verifies the archives, extracts each runtime, and
recomputes the canonical ``offgrid-tree-v1`` digest.  It fails if
``launch/python-tree-digests.txt`` has a missing, stale, or unexpected entry.

Use ``--offline`` with ``--archive-dir`` when the six archives are already on
the release server; no network request is made in that mode.

Usage:
    python3 scripts/reproducible_python_tree_digests.py --repo .
    python3 scripts/reproducible_python_tree_digests.py --repo . --write
    python3 scripts/reproducible_python_tree_digests.py --repo . --offline \
        --archive-dir /srv/offgrid/archives
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from offgrid.python_tree_digests import (  # noqa: E402
    PLATFORM_ORDER,
    TABLE_NAME,
    PinnedArchive,
    ReproError,
    ReproResult,
    check_reproducible,
    compare_table,
    compute_digests,
    parse_table,
    pins_from_sources,
    read_pins,
    render_table,
    write_table,
)


def _print_result(result: ReproResult, table: Path, as_json: bool) -> None:
    if as_json:
        payload = result.as_dict()
        payload["table"] = str(table)
        print(json.dumps(payload, indent=2, sort_keys=True))
        return
    if result.ok:
        print(
            f"Python runtime tree digest table is current: "
            f"{len(result.digests)} platforms"
        )
        return
    print(
        "Python runtime tree digest table is stale or incomplete:",
        file=sys.stderr,
    )
    for error in result.errors:
        print(f"  {error}", file=sys.stderr)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path("."),
        help="source checkout to check (default: current directory)",
    )
    parser.add_argument(
        "--table",
        type=Path,
        help=f"digest table to check (default: <repo>/{TABLE_NAME})",
    )
    parser.add_argument(
        "--archive-dir",
        type=Path,
        help="cache directory for the pinned archives (default: temporary)",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="require the pinned archives in --archive-dir; make no network requests",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="rewrite the digest table from the pinned archives",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit the result as JSON",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    repo = args.repo.resolve()
    table = Path(args.table) if args.table is not None else repo / TABLE_NAME
    if not table.is_absolute():
        table = repo / table
    archive_dir = args.archive_dir
    if archive_dir is not None and not archive_dir.is_absolute():
        archive_dir = repo / archive_dir
    try:
        if args.write:
            pins = read_pins(repo)
            try:
                existing = (
                    table.read_text(encoding="utf-8") if table.is_file() else ""
                )
            except OSError as exc:
                raise ReproError(f"could not read {table}: {exc}") from exc
            digests = compute_digests(
                pins,
                archive_dir=archive_dir,
                offline=args.offline,
            )
            write_table(table, digests, existing)
            print(f"wrote {table} ({len(digests)} platforms)")
            return 0
        result = check_reproducible(
            repo,
            table=table,
            archive_dir=archive_dir,
            offline=args.offline,
        )
    except ReproError as exc:
        print(f"Python runtime tree digest check failed: {exc}", file=sys.stderr)
        return 1
    _print_result(result, table, args.json)
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
