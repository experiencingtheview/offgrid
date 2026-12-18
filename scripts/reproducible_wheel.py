#!/usr/bin/env python3
"""Prove that the wheel is reproducible and still installs.

The wheel is built twice from isolated copies of the source using the exact
tools in ``requirements/build.txt``.  Each build is repacked with canonical ZIP
metadata and entry order, then the two wheel bytes are compared.  ``--install``
also installs the resulting wheel into a temporary virtual environment with the
package index disabled and runs its console entry points.

Usage:
    python3 scripts/reproducible_wheel.py --repo . --outdir dist
    python3 scripts/reproducible_wheel.py --repo . --outdir dist --install
    python3 scripts/reproducible_wheel.py --repo . --print-epoch
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, Optional, Sequence, Tuple

REQUIREMENTS = Path("requirements") / "build.txt"
WHEEL_TIMESTAMP = (1980, 1, 1, 0, 0, 0)
WHEEL_FILE_MODE = 0o644
IGNORED_SOURCE_NAMES = {
    ".git",
    ".github",
    ".offgrid",
    ".pytest_cache",
    ".wrangler",
    "__pycache__",
    "artifacts",
    "build",
    "ci-badge",
    "dist",
    "freebuff-sites-build",
    "public",
    "qa",
}


class ReproError(RuntimeError):
    """A pinned-tool build, repack, comparison, or install failed."""


@dataclass(frozen=True)
class ReproResult:
    epoch: int
    wheel_name: str
    first: str
    second: str
    expected: str = ""
    installed: bool = False
    errors: Tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self) -> Dict[str, Any]:
        return {
            "source_date_epoch": self.epoch,
            "wheel": self.wheel_name,
            "first": self.first,
            "second": self.second,
            "expected": self.expected,
            "installed": self.installed,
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


def load_pinned_tools(repo: Path) -> Dict[str, str]:
    """Read the exact build tool versions from requirements/build.txt."""
    path = Path(repo).resolve() / REQUIREMENTS
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ReproError(f"could not read {path}: {exc}") from exc
    pins = {}
    for line in lines:
        entry = line.strip()
        if not entry or entry.startswith("#"):
            continue
        if entry.count("==") != 1:
            raise ReproError(
                f"{path} must pin every build tool with exactly ==: {entry!r}"
            )
        name, version = entry.split("==", 1)
        name = name.strip().lower()
        version = version.strip()
        if not name or not version or any(char in name for char in " <>=!~"):
            raise ReproError(f"invalid pinned build tool in {path}: {entry!r}")
        pins[name] = version
    if not pins:
        raise ReproError(f"{path} does not pin any build tools")
    return pins


def check_tool_versions(repo: Path) -> Dict[str, str]:
    """Fail unless the active interpreter has exactly the pinned tools."""
    pins = load_pinned_tools(repo)
    for name, expected in sorted(pins.items()):
        try:
            actual = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError as exc:
            raise ReproError(
                f"missing build tool {name}=={expected}; "
                f"install with: python -m pip install -r {REQUIREMENTS.as_posix()}"
            ) from exc
        if actual != expected:
            raise ReproError(
                f"build tool {name} is {actual}, expected {expected}; "
                f"install with: python -m pip install -r {REQUIREMENTS.as_posix()}"
            )
    return pins


def _ignore_source(_directory: str, names: Sequence[str]) -> list:
    ignored = []
    for name in names:
        if name in IGNORED_SOURCE_NAMES:
            ignored.append(name)
        elif name.endswith((".egg-info", ".pyc")):
            ignored.append(name)
    return ignored


def _build_environment(workspace: Path, epoch: int) -> Dict[str, str]:
    env = dict(os.environ)
    for name in ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP"):
        env.pop(name, None)
    isolated_tmp = workspace / "tmp"
    isolated_tmp.mkdir(parents=True, exist_ok=True)
    env.update(
        {
            "SOURCE_DATE_EPOCH": str(epoch),
            "PYTHONHASHSEED": "0",
            "PYTHONNOUSERSITE": "1",
            "TZ": "UTC",
            "LC_ALL": "C",
            "LANG": "C",
            "TMPDIR": str(isolated_tmp),
            "TEMP": str(isolated_tmp),
            "TMP": str(isolated_tmp),
            "HOME": str(workspace),
            "USERPROFILE": str(workspace),
            "PIP_CONFIG_FILE": os.devnull,
        }
    )
    return env


def _run(command: Sequence[str], *, cwd: Path, env: Dict[str, str], label: str) -> None:
    try:
        completed = subprocess.run(
            list(command),
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
        )
    except OSError as exc:
        raise ReproError(f"could not run {label}: {exc}") from exc
    if completed.returncode != 0:
        detail = ((completed.stdout or "") + (completed.stderr or "")).strip()
        raise ReproError(
            f"{label} failed with exit {completed.returncode}"
            + (f":\n{detail}" if detail else "")
        )


def _safe_wheel_name(name: str) -> None:
    if not name or name.startswith("/") or "\\" in name:
        raise ReproError(f"unsafe wheel member: {name!r}")
    parts = PurePosixPath(name).parts
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise ReproError(f"unsafe wheel member: {name!r}")


def repack_wheel(source: Path, destination: Path) -> Path:
    """Rewrite a wheel with canonical order, timestamps and permissions."""
    source = Path(source)
    destination = Path(destination)
    try:
        with zipfile.ZipFile(source) as archive:
            bad = archive.testzip()
            if bad is not None:
                raise ReproError(f"wheel contains a corrupt member: {bad}")
            names = archive.namelist()
            seen = set()
            files = {}
            for name in names:
                if name in seen:
                    raise ReproError(f"wheel contains duplicate member: {name}")
                seen.add(name)
                if name.endswith("/"):
                    continue
                _safe_wheel_name(name)
                files[name] = archive.read(name)
    except (OSError, zipfile.BadZipFile) as exc:
        raise ReproError(f"could not read wheel {source}: {exc}") from exc

    ordered = sorted(files)
    records = [name for name in ordered if name.endswith("/RECORD")]
    if records:
        ordered = [name for name in ordered if name not in records] + records

    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(
            destination, "w", compression=zipfile.ZIP_STORED, allowZip64=True
        ) as output:
            for name in ordered:
                info = zipfile.ZipInfo(name, date_time=WHEEL_TIMESTAMP)
                info.compress_type = zipfile.ZIP_STORED
                info.create_system = 3
                info.create_version = 20
                info.extract_version = 20
                info.external_attr = (stat.S_IFREG | WHEEL_FILE_MODE) << 16
                info.internal_attr = 0
                info.flag_bits = 0
                output.writestr(info, files[name])
    except (OSError, zipfile.BadZipFile) as exc:
        raise ReproError(f"could not repack wheel {destination}: {exc}") from exc
    try:
        with zipfile.ZipFile(destination) as check:
            if check.testzip() is not None:
                raise ReproError(f"repacked wheel is corrupt: {destination}")
    except (OSError, zipfile.BadZipFile) as exc:
        raise ReproError(f"could not verify repacked wheel {destination}: {exc}") from exc
    return destination


def build_once(
    repo: Path,
    destination: Path,
    epoch: int,
    workspace: Path,
    *,
    python: str = sys.executable,
) -> Path:
    """Build and deterministically repack one wheel in isolated directories.

    *destination* is an output directory; the natural wheel filename is kept
    so the installed distribution has valid wheel metadata.
    """
    repo = Path(repo).resolve()
    destination = Path(destination).resolve()
    workspace = Path(workspace).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    source = workspace / "source"
    if source.exists():
        shutil.rmtree(source)
    try:
        shutil.copytree(repo, source, ignore=_ignore_source)
    except OSError as exc:
        raise ReproError(f"could not stage source for the wheel build: {exc}") from exc

    outdir = workspace / "wheel"
    outdir.mkdir(parents=True, exist_ok=True)
    env = _build_environment(workspace, epoch)
    _run(
        [
            python,
            "-m",
            "build",
            "--wheel",
            "--no-isolation",
            "--outdir",
            str(outdir),
        ],
        cwd=source,
        env=env,
        label="wheel build",
    )
    wheels = sorted(outdir.glob("*.whl"))
    if len(wheels) != 1:
        raise ReproError(
            f"wheel build produced {len(wheels)} wheels, expected exactly one"
        )
    destination.mkdir(parents=True, exist_ok=True)
    return repack_wheel(wheels[0], destination / wheels[0].name)


def check_reproducible(
    repo: Path,
    *,
    revision: str = "HEAD",
    expected_wheel: Optional[Path] = None,
    work_root: Optional[Path] = None,
    output_dir: Optional[Path] = None,
    builder: Optional[Callable[..., Path]] = None,
    python: str = sys.executable,
) -> ReproResult:
    """Build twice, repack, and compare the resulting wheel bytes."""
    repo = Path(repo).resolve()
    epoch = commit_epoch(repo, revision)
    if expected_wheel is not None:
        expected_wheel = Path(expected_wheel).resolve()
        if not expected_wheel.is_file():
            raise ReproError(f"expected wheel is missing: {expected_wheel}")
    if output_dir is not None:
        output_dir = Path(output_dir).resolve()
        output_dir.mkdir(parents=True, exist_ok=True)

    if builder is None:

        def builder(repo_path, destination, build_epoch, workspace):
            return build_once(
                repo_path,
                destination,
                build_epoch,
                workspace,
                python=python,
            )

    if work_root is not None:
        work_root = Path(work_root).resolve()
        work_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="offgrid-wheel-repro-",
        dir=str(work_root) if work_root is not None else None,
    ) as temporary:
        root = Path(temporary)
        built = []
        for label in ("first", "second"):
            build_dir = root / label
            build_dir.mkdir()
            built.append(
                builder(
                    repo,
                    build_dir,
                    epoch,
                    build_dir / "workspace",
                )
            )
        first, second = (Path(path) for path in built)
        first_hash = sha256_file(first)
        second_hash = sha256_file(second)
        wheel_name = first.name
        expected_hash = sha256_file(expected_wheel) if expected_wheel else ""
        if output_dir is not None:
            try:
                shutil.copyfile(first, output_dir / first.name)
            except OSError as exc:
                raise ReproError(
                    f"could not write the deterministic wheel to {output_dir}: {exc}"
                ) from exc

    errors = []
    if first.name != second.name:
        errors.append(
            "wheel names differ between isolated builds: "
            f"{first.name} != {second.name}"
        )
    if first_hash != second_hash:
        errors.append(
            "wheel bytes differ between isolated builds: "
            f"{first_hash} != {second_hash}"
        )
    if expected_hash and expected_hash != first_hash:
        errors.append(
            "wheel does not match the expected artifact: "
            f"{expected_hash} != {first_hash}"
        )
    return ReproResult(
        epoch=epoch,
        wheel_name=wheel_name,
        first=first_hash,
        second=second_hash,
        expected=expected_hash,
        errors=tuple(errors),
    )


def install_wheel(wheel: Path, *, work_root: Optional[Path] = None) -> None:
    """Install one wheel offline in a clean venv and run its entry points."""
    wheel = Path(wheel).resolve()
    if not wheel.is_file():
        raise ReproError(f"deterministic wheel is missing: {wheel}")
    if work_root is not None:
        work_root = Path(work_root).resolve()
        work_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="offgrid-wheel-install-",
        dir=str(work_root) if work_root is not None else None,
    ) as temporary:
        root = Path(temporary)
        venv = root / "venv"
        _run(
            [sys.executable, "-m", "venv", str(venv)],
            cwd=root,
            env=dict(os.environ),
            label="virtual environment creation",
        )
        if os.name == "nt":
            python = venv / "Scripts" / "python.exe"
            offgrid = venv / "Scripts" / "offgrid.exe"
            launch = venv / "Scripts" / "offgrid-launch.exe"
        else:
            python = venv / "bin" / "python"
            offgrid = venv / "bin" / "offgrid"
            launch = venv / "bin" / "offgrid-launch"
        env = dict(os.environ)
        env.pop("PYTHONPATH", None)
        env["PIP_NO_INDEX"] = "1"
        env["PIP_CONFIG_FILE"] = os.devnull
        _run(
            [
                str(python),
                "-m",
                "pip",
                "install",
                "--no-index",
                "--no-deps",
                "--disable-pip-version-check",
                "--no-warn-script-location",
                str(wheel),
            ],
            cwd=root,
            env=env,
            label="offline wheel install",
        )
        _run([str(offgrid), "--version"], cwd=root, env=env, label="offgrid --version")
        _run(
            [str(launch), "--version"],
            cwd=root,
            env=env,
            label="offgrid-launch --version",
        )
        _run(
            [
                str(python),
                "-c",
                "from offgrid._bundle import assets_root; "
                "assert assets_root() is not None",
            ],
            cwd=root,
            env=env,
            label="installed asset check",
        )


def _print_result(result: ReproResult, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result.as_dict(), indent=2, sort_keys=True))
        return
    print(f"source_date_epoch: {result.epoch}")
    print(f"wheel:             {result.wheel_name}")
    print(f"first:             {result.first}")
    print(f"second:            {result.second}")
    if result.expected:
        print(f"expected:          {result.expected}")
    print(f"installed:         {'yes' if result.installed else 'no'}")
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
        "--outdir",
        type=Path,
        help="write the deterministic wheel here",
    )
    parser.add_argument(
        "--expected-wheel",
        type=Path,
        help="also compare with this already-built deterministic wheel",
    )
    parser.add_argument(
        "--install",
        action="store_true",
        help="install the deterministic wheel offline in a clean venv",
    )
    parser.add_argument(
        "--work-dir",
        type=Path,
        help="parent directory for isolated build/install directories",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit the reproducibility check as JSON",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        if args.print_epoch:
            print(f"SOURCE_DATE_EPOCH={commit_epoch(args.repo, args.revision)}")
            return 0
        if args.install and args.outdir is None:
            raise ReproError("--install requires --outdir for the wheel artifact")
        check_tool_versions(args.repo)
        result = check_reproducible(
            args.repo,
            revision=args.revision,
            expected_wheel=args.expected_wheel,
            work_root=args.work_dir,
            output_dir=args.outdir,
        )
        if args.install:
            wheel = Path(args.outdir) / result.wheel_name
            install_wheel(wheel, work_root=args.work_dir)
            result = replace(result, installed=True)
    except ReproError as exc:
        print(f"wheel reproducibility check failed: {exc}", file=sys.stderr)
        return 1
    _print_result(result, args.json)
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
