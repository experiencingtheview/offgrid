#!/usr/bin/env python3
"""Verify a portable OffGrid ZIP with its detached release manifest.

This tool is standalone: it reads only the ZIP, ``offgrid-release.json`` and
``offgrid-release.json.sig`` beside it.  It uses the public key pinned in
``offgrid/release_keys.py`` and never fetches a key, checks a website badge, or
executes anything from the ZIP.

A successful run means the manifest signature is valid and the ZIP's bytes and
install manifest match it.  It does not extract the ZIP.

Usage:
    python3 scripts/verify_release.py dist/offgrid-portable.zip
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from offgrid import release  # noqa: E402


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip", help="portable ZIP to verify")
    parser.add_argument(
        "--manifest",
        default="",
        metavar="PATH",
        help="release manifest (default: beside the ZIP)",
    )
    parser.add_argument(
        "--signature",
        default="",
        metavar="PATH",
        help="detached signature (default: beside the manifest)",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable result")
    args = parser.parse_args(argv)

    try:
        report = release.verify_release(
            Path(args.zip),
            manifest_path=Path(args.manifest) if args.manifest else None,
            signature_path=Path(args.signature) if args.signature else None,
        )
    except (OSError, release.ReleaseError) as exc:
        print(f"release verification failed: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report.as_dict(), indent=2))
    else:
        print(f"verified OffGrid {report.version} ({report.tag})")
        print(f"artifact: {report.artifact} ({report.artifact_size} bytes)")
        print(f"sha256:   {report.artifact_sha256}")
        print(f"key:      {report.key_id}")
        print(f"files:    {report.checked_files} checked")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
