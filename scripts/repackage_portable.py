#!/usr/bin/env python3
"""Repackage a portable ZIP with deflate for the site upload limit.

The portable builder writes members uncompressed for byte-identical builds.
The release workflow signs the deflated copy so the published asset and the
site bundle are the same file and fit under the 10 MiB site upload limit.

Usage:
    python3 scripts/repackage_portable.py dist/offgrid-portable.zip dist/out.zip
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from offgrid import portable  # noqa: E402


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", help="stored portable ZIP from the builder")
    parser.add_argument("destination", help="deflated ZIP to write")
    parser.add_argument("--force", action="store_true", help="replace an existing file")
    args = parser.parse_args(argv)
    try:
        output = portable.repackage_bundle(
            Path(args.source),
            Path(args.destination),
            force=args.force,
        )
    except portable.PortableError as exc:
        print(f"portable repackaging failed: {exc}", file=sys.stderr)
        return 1
    print(f"repackaged portable ZIP: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
