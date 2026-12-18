#!/usr/bin/env python3
"""Prove that the portable ZIP and .pyz are reproducible.

The build uses the commit timestamp as ``SOURCE_DATE_EPOCH``, then builds the
portable distribution twice in separate temporary directories.  The two ZIPs
and the two .pyz files must have identical SHA-256 digests.  A release can also
pass its already-built artifacts so the reproducible rebuilds are checked
against exactly what will be published.

Usage:
    python3 scripts/reproducible_portable.py --repo .
    python3 scripts/reproducible_portable.py --repo . --print-epoch
    python3 scripts/reproducible_portable.py --repo . \
        --expected-zip dist/offgrid-portable.zip
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Sequence, Tuple

ZIP_NAME = "offgrid-portable.zip"


class ReproError(RuntimeError):
    """A commit timestamp, build, or artifact could not be checked."""


@dataclass(frozen=True)
class ArtifactHashes:
    name: str
    first: str
    second: str
    expected: str = ""

    @property
    def ok(self) -> bool:
        return self.first == self.second and (
            not self.expected or self.expected == self.first
        )

    def as_dict(self) -> Dict[str, str]:
        return {
            "name": self.name,
            "first": self.first,
            "second": self.second,
            "expected": self.expected,
        }


@dataclass(frozen=True)
class ReproResult:
    epoch: int
    artifacts: Dict[str, ArtifactHashes]
    errors: Tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self) -> Dict[str, Any]:
        return {
            "source_date_epoch": self.epoch,
            "artifacts": {
                name: artifact.as_dict()
                for name, artifact in self.artifacts.items()
            },
            "ok": self.ok,
            "errors": list(self.errors),
        }


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with Path(path).open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise ReproError(f"could not read {path}: {exc}") from exc
    return digest.hexdigest()


def commit_epoch(repo: Path, revision: str = "HEAD") -> int:
    """Return the committer timestamp for *revision* in *repo*."""
    repo = Path(repo).resolve()
    command = [
        "git",
        "-C",
        str(repo),
        "show",
        "-s",
        "--format=%ct",
        revision,
    ]
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
        )
    except OSError as exc:
        raise ReproError(f"could not run git: {exc}") from exc
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise ReproError(
            f"could not read commit timestamp for {revision!r}"
            + (f": {detail}" if detail else "")
        )
    raw = (completed.stdout or "").strip()
    if not raw.isdigit():
        raise ReproError(
            f"git returned an invalid commit timestamp for {revision!r}: {raw!r}"
        )
    return int(raw)


def _build_environment(
    repo: Path,
    epoch: int,
    isolated_tmp: Path,
) -> Dict[str, str]:
    env = dict(os.environ)
    env.update(
        {
            "SOURCE_DATE_EPOCH": str(epoch),
            "PYTHONHASHSEED": "0",
            "TZ": "UTC",
            "LC_ALL": "C",
            "LANG": "C",
            "TMPDIR": str(isolated_tmp),
            "TEMP": str(isolated_tmp),
            "TMP": str(isolated_tmp),
        }
    )
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        str(repo) + (os.pathsep + existing if existing else "")
    )
    return env


def build_once(
    repo: Path,
    destination: Path,
    epoch: int,
    workspace: Path,
) -> Tuple[Path, Path]:
    """Build one portable distribution in its own directories."""
    repo = Path(repo).resolve()
    destination = Path(destination).resolve()
    workspace = Path(workspace).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    destination.parent.mkdir(parents=True, exist_ok=True)
    isolated_tmp = workspace / "tmp"
    isolated_tmp.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        "-m",
        "offgrid.cli",
        "distribute",
        "--build",
        str(destination),
        "--workspace",
        str(workspace),
        "--force",
        "--no-color",
    ]
    completed = subprocess.run(
        command,
        cwd=str(repo),
        env=_build_environment(repo, epoch, isolated_tmp),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
    )
    if completed.returncode != 0:
        detail = ((completed.stdout or "") + (completed.stderr or "")).strip()
        raise ReproError(
            f"portable build failed with exit {completed.returncode}"
            + (f":\n{detail}" if detail else "")
        )
    pyz = destination.with_suffix(".pyz")
    if not destination.is_file():
        raise ReproError(f"portable build did not create {destination}")
    if not pyz.is_file():
        raise ReproError(f"portable build did not create {pyz}")
    return destination, pyz


def _hash_artifact(path: Path, label: str) -> str:
    path = Path(path)
    if not path.is_file():
        raise ReproError(f"{label} is missing: {path}")
    return sha256_file(path)


def check_reproducible(
    repo: Path,
    *,
    revision: str = "HEAD",
    expected_zip: Optional[Path] = None,
    expected_pyz: Optional[Path] = None,
    work_root: Optional[Path] = None,
    builder: Callable[[Path, Path, int, Path], Tuple[Path, Path]] = build_once,
) -> ReproResult:
    """Build twice and compare both portable artifacts."""
    repo = Path(repo).resolve()
    epoch = commit_epoch(repo, revision)
    if expected_zip is not None:
        expected_zip = Path(expected_zip).resolve()
        if expected_pyz is None:
            expected_pyz = expected_zip.with_suffix(".pyz")
    if expected_pyz is not None:
        expected_pyz = Path(expected_pyz).resolve()

    errors = []
    if work_root is not None:
        work_root = Path(work_root).resolve()
        work_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="offgrid-repro-",
        dir=str(work_root) if work_root is not None else None,
    ) as temporary:
        root = Path(temporary)
        builds = []
        for label in ("first", "second"):
            build_dir = root / label
            build_dir.mkdir()
            builds.append(
                builder(
                    repo,
                    build_dir / ZIP_NAME,
                    epoch,
                    build_dir / "workspace",
                )
            )
        first_zip, first_pyz = builds[0]
        second_zip, second_pyz = builds[1]
        artifacts = {
            "zip": ArtifactHashes(
                "zip",
                _hash_artifact(first_zip, "first ZIP"),
                _hash_artifact(second_zip, "second ZIP"),
                _hash_artifact(expected_zip, "expected ZIP")
                if expected_zip
                else "",
            ),
            "pyz": ArtifactHashes(
                "pyz",
                _hash_artifact(first_pyz, "first .pyz"),
                _hash_artifact(second_pyz, "second .pyz"),
                _hash_artifact(expected_pyz, "expected .pyz")
                if expected_pyz
                else "",
            ),
        }
    for name, artifact in artifacts.items():
        if artifact.first != artifact.second:
            errors.append(
                f"{name} differs between isolated builds: "
                f"{artifact.first} != {artifact.second}"
            )
        if artifact.expected and artifact.expected != artifact.first:
            errors.append(
                f"{name} does not match the expected release artifact: "
                f"{artifact.expected} != {artifact.first}"
            )
    return ReproResult(epoch=epoch, artifacts=artifacts, errors=tuple(errors))


def _print_result(result: ReproResult, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result.as_dict(), indent=2, sort_keys=True))
        return
    print(f"source_date_epoch: {result.epoch}")
    for name, artifact in result.artifacts.items():
        print(f"{name} first:    {artifact.first}")
        print(f"{name} second:   {artifact.second}")
        if artifact.expected:
            print(f"{name} expected: {artifact.expected}")
        print(f"{name} match:    {'yes' if artifact.ok else 'no'}")
    if result.ok:
        print("reproducible: yes")
    else:
        print("reproducible: no")
        for error in result.errors:
            print(f"  {error}", file=sys.stderr)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path("."),
        help="source checkout to build (default: current directory)",
    )
    parser.add_argument(
        "--revision",
        default="HEAD",
        help="commit or tag used for SOURCE_DATE_EPOCH (default: HEAD)",
    )
    parser.add_argument(
        "--print-epoch",
        action="store_true",
        help="print SOURCE_DATE_EPOCH=<commit time> and exit",
    )
    parser.add_argument(
        "--expected-zip",
        type=Path,
        help="also compare the rebuilds with this release ZIP",
    )
    parser.add_argument(
        "--expected-pyz",
        type=Path,
        help="also compare with this .pyz (default: sibling of --expected-zip)",
    )
    parser.add_argument(
        "--work-dir",
        type=Path,
        help="parent directory for isolated build directories",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit the reproducible check as JSON",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        if args.print_epoch:
            print(f"SOURCE_DATE_EPOCH={commit_epoch(args.repo, args.revision)}")
            return 0
        result = check_reproducible(
            args.repo,
            revision=args.revision,
            expected_zip=args.expected_zip,
            expected_pyz=args.expected_pyz,
            work_root=args.work_dir,
        )
    except ReproError as exc:
        print(f"reproducibility check failed: {exc}", file=sys.stderr)
        return 1
    _print_result(result, args.json)
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
