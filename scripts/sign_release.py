#!/usr/bin/env python3
"""Build and sign the release manifest for a portable OffGrid ZIP.

The ZIP is first checked with the install-manifest verifier.  The resulting
``offgrid-release.json`` and ``offgrid-release.json.sig`` are detached from the
ZIP and are written beside it (or to ``--output-dir``).

The Ed25519 private seed is read from a small 0600 file.  It is never printed,
stored in the repository, or passed on the command line.  The public half must
already be pinned in ``offgrid/release_keys.py``; signing with an unpinned key
fails rather than producing a release the verifier will reject.

Usage:
    python3 scripts/sign_release.py dist/offgrid-portable.zip --key /secure/release.key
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

from offgrid import _ed25519, release  # noqa: E402


def _pinned_key(key_id: str) -> Optional[bytes]:
    value = release.PINNED_PUBLIC_KEYS.get(key_id)
    if value is None:
        return None
    try:
        return release.public_key_bytes(value)
    except release.ReleaseError:
        return None


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip", help="portable ZIP to sign")
    parser.add_argument(
        "--key",
        required=True,
        metavar="PATH",
        help="file containing the 32-byte Ed25519 seed as 64 hex characters",
    )
    parser.add_argument(
        "--output-dir",
        default="",
        metavar="DIR",
        help="where to write the manifest and signature (default: beside the ZIP)",
    )
    parser.add_argument("--tag", default="", help="release tag (default: v<version>)")
    parser.add_argument(
        "--force",
        action="store_true",
        help="replace an existing release manifest and signature",
    )
    parser.add_argument(
        "--print-public-key",
        action="store_true",
        help="print the public key and key ID, then stop without signing",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)

    try:
        seed = release.read_signing_seed(Path(args.key))
        public_key = _ed25519.public_key(seed)
        key_id = release.key_id_for_public_key(public_key)
        if args.print_public_key:
            payload = {
                "key_id": key_id,
                "public_key": release.public_key_hex(public_key),
            }
            if args.json:
                print(json.dumps(payload, indent=2))
            else:
                print(f"key_id:     {key_id}")
                print(f"public_key: {payload['public_key']}")
            return 0
        pinned = _pinned_key(key_id)
        if pinned is None:
            raise release.ReleaseError(
                f"signing key {key_id} is not pinned in offgrid/release_keys.py; "
                "pin its public half before signing"
            )
        if pinned != public_key:
            raise release.ReleaseError(
                f"pinned public key for {key_id} does not match the signing key"
            )
        manifest_path, signature_path = release.sign_release(
            Path(args.zip),
            seed,
            output_dir=Path(args.output_dir) if args.output_dir else None,
            tag=args.tag or None,
            force=args.force,
        )
    except (OSError, release.ReleaseError) as exc:
        print(f"release signing failed: {exc}", file=sys.stderr)
        return 1

    payload = {
        "key_id": key_id,
        "manifest": str(manifest_path),
        "signature": str(signature_path),
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"signed release manifest: {manifest_path}")
        print(f"detached signature:     {signature_path}")
        print(f"key:                    {key_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
