#!/usr/bin/env python3
"""Fail when tracked files or public archives contain private data.

Two layers run together:

* generic checks for local home-directory paths that name a real account;
* an optional private deny-list supplied through ``OFFGRID_PRIVATE_TERMS``
  (newline or comma separated) or ``OFFGRID_PRIVATE_TERMS_FILE``.

The deny-list never lives in this repository.  Matched values are never
printed, so a failing CI log does not become a second leak.  ZIP archives in
the checkout (including the public portable download) are scanned member by
member as UTF-8 text; binary members are skipped.

Exit status is 1 when anything is found.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
LOCAL_PATH_PATTERN = re.compile(
    r"(?i)(?:(?<![A-Za-z0-9_.-])[A-Za-z]:[\\/]+Users[\\/]+"
    r"|(?<![A-Za-z0-9_.-])/(?:home|Users)/)([A-Za-z0-9_.-]+)"
)
PLACEHOLDER_ACCOUNTS = frozenset(
    {
        "admin",
        "alice",
        "bob",
        "demo",
        "dev",
        "developer",
        "example",
        "home",
        "me",
        "name",
        "offgrid",
        "owner",
        "path",
        "person",
        "root",
        "runner",
        "runneradmin",
        "shared",
        "someone",
        "test",
        "user",
        "users",
        "username",
        "web_user",
        "you",
        "your",
    }
)
BINARY_SUFFIXES = frozenset(
    {
        ".7z",
        ".gz",
        ".gif",
        ".gguf",
        ".ico",
        ".jpeg",
        ".jpg",
        ".pdf",
        ".png",
        ".pyc",
        ".tar",
        ".tgz",
        ".webp",
        ".woff",
        ".woff2",
        ".xz",
        ".zip",
    }
)
TEXT_SAMPLE = 4096
Finding = Tuple[str, int, str]


class GuardError(Exception):
    """The guard could not run safely."""


def _terms_from_value(value: str) -> List[str]:
    terms: List[str] = []
    seen = set()
    for chunk in re.split(r"[\r\n,]+", value or ""):
        term = chunk.strip()
        if len(term) < 3:
            continue
        folded = term.casefold()
        if folded in seen:
            continue
        seen.add(folded)
        terms.append(term)
    return terms


def load_private_terms(environ: Optional[Dict[str, str]] = None) -> List[str]:
    """Read the optional private deny-list from the environment or a file."""
    env = os.environ if environ is None else environ
    terms = _terms_from_value(env.get("OFFGRID_PRIVATE_TERMS", ""))
    path_value = (env.get("OFFGRID_PRIVATE_TERMS_FILE", "") or "").strip()
    if path_value:
        try:
            text = Path(path_value).expanduser().read_text(encoding="utf-8")
        except OSError as exc:
            raise GuardError(
                f"could not read OFFGRID_PRIVATE_TERMS_FILE: {exc}"
            ) from exc
        for term in _terms_from_value(text):
            if term.casefold() not in {item.casefold() for item in terms}:
                terms.append(term)
    return terms


def findings_in_text(
    text: str,
    terms: Sequence[str],
    *,
    path: str,
    start_line: int = 1,
) -> List[Finding]:
    """Return (path, line, rule) findings for one block of UTF-8 text."""
    findings: List[Finding] = []
    folded_terms = [(term.casefold()) for term in terms if term]
    for offset, line in enumerate(text.splitlines()):
        line_number = start_line + offset
        rules = set()
        for match in LOCAL_PATH_PATTERN.finditer(line):
            if match.group(1).casefold() not in PLACEHOLDER_ACCOUNTS:
                rules.add("local account path")
        folded = line.casefold()
        if any(term in folded for term in folded_terms):
            rules.add("private deny-list match")
        for rule in sorted(rules):
            findings.append((path, line_number, rule))
    return findings


def _is_binary(data: bytes) -> bool:
    return b"\x00" in data[:TEXT_SAMPLE]


def findings_in_zip(path: Path, terms: Sequence[str]) -> List[Finding]:
    """Scan UTF-8 text members of a ZIP archive."""
    findings: List[Finding] = []
    display = path.as_posix()
    try:
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                with archive.open(info) as handle:
                    sample = handle.read(TEXT_SAMPLE)
                    if _is_binary(sample):
                        continue
                    rest = handle.read()
                text = (sample + rest).decode("utf-8", errors="replace")
                findings.extend(
                    findings_in_text(
                        text,
                        terms,
                        path=f"{display}!{info.filename}",
                    )
                )
    except (OSError, zipfile.BadZipFile) as exc:
        findings.append((display, 0, f"unreadable archive ({exc})"))
    return findings


def tracked_files(root: Path) -> List[Path]:
    """Return tracked files under *root*, falling back to a tree walk."""
    try:
        raw = subprocess.check_output(
            ["git", "-C", str(root), "ls-files", "-z"],
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.CalledProcessError):
        return sorted(
            path
            for path in root.rglob("*")
            if path.is_file()
            and ".git" not in path.parts
            and not any(
                part in ("build", "dist", "__pycache__", ".venv", "node_modules")
                for part in path.relative_to(root).parts
            )
        )
    return [
        root / os.fsdecode(item)
        for item in raw.split(b"\x00")
        if item
    ]


def _dedupe(findings: Iterable[Finding]) -> List[Finding]:
    return sorted(set(findings))


def scan_paths(
    root: Path,
    paths: Sequence[Path],
    terms: Sequence[str],
) -> List[Finding]:
    """Scan files and ZIP archives; return sorted, deduplicated findings."""
    root = Path(root)
    findings: List[Finding] = []
    for item in paths:
        path = item if item.is_absolute() else root / item
        if not path.is_file():
            continue
        if path.suffix.lower() == ".zip":
            findings.extend(findings_in_zip(path, terms))
            continue
        if path.suffix.lower() in BINARY_SUFFIXES:
            continue
        try:
            data = path.read_bytes()
        except OSError as exc:
            findings.append((path.as_posix(), 0, f"unreadable file ({exc})"))
            continue
        if _is_binary(data):
            continue
        text = data.decode("utf-8", errors="replace")
        findings.extend(findings_in_text(text, terms, path=path.as_posix()))
    return _dedupe(findings)


def format_finding(finding: Finding) -> str:
    path, line, rule = finding
    if line:
        return f"{path}:{line}: {rule}"
    return f"{path}: {rule}"


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo",
        default=str(ROOT),
        help="repository root to scan (default: this checkout)",
    )
    parser.add_argument(
        "--archive",
        action="append",
        default=[],
        metavar="PATH",
        help="extra ZIP archive to scan (repeatable)",
    )
    args = parser.parse_args(argv)
    root = Path(args.repo).resolve()
    if not root.is_dir():
        print(f"private-data guard: not a directory: {root}", file=sys.stderr)
        return 2
    try:
        terms = load_private_terms()
    except GuardError as exc:
        print(f"private-data guard: {exc}", file=sys.stderr)
        return 2

    files = tracked_files(root)
    paths = list(files)
    for value in args.archive:
        archive = Path(value)
        if not archive.is_absolute():
            archive = root / archive
        paths.append(archive)
    archives = [path for path in paths if path.suffix.lower() == ".zip"]
    findings = scan_paths(root, paths, terms)

    if terms:
        print(
            f"private-data guard: scanning {len(files)} tracked files and "
            f"{len(archives)} archive(s) with {len(terms)} private term(s)"
        )
    else:
        print(
            "private-data guard: no private term list configured "
            "(set OFFGRID_PRIVATE_TERMS or OFFGRID_PRIVATE_TERMS_FILE); "
            "generic checks are still active"
        )
        print(
            f"private-data guard: scanning {len(files)} tracked files and "
            f"{len(archives)} archive(s)"
        )

    if findings:
        for finding in findings:
            print(format_finding(finding))
        print(f"private-data guard: {len(findings)} finding(s)")
        return 1
    print("private-data guard: clean")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
