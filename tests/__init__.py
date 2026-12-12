"""Test package for OffGrid."""

from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def public_site_archive(root: Path) -> Path:
    """Return the public ZIP named by SHA256SUMS, after checking its digest.

    Several release tests need the real multi-megabyte archive.  Selecting it
    through the published checksum avoids accidentally exercising a stale
    content-addressed file left in ``public/``.
    """
    public = root / "public"
    lines = [
        line.strip()
        for line in (public / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if len(lines) != 1:
        raise RuntimeError("public/SHA256SUMS must name exactly one release ZIP")
    digest, separator, name = lines[0].partition("  ")
    if separator != "  " or name != "offgrid-portable.zip":
        raise RuntimeError("public/SHA256SUMS must name offgrid-portable.zip")
    if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
        raise RuntimeError("public/SHA256SUMS has an invalid SHA-256 digest")
    path = public / f"offgrid-portable-{digest}.zip"
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise RuntimeError(f"{path} does not match public/SHA256SUMS")
    return path
