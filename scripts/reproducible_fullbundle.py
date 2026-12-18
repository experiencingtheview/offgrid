#!/usr/bin/env python3
"""Prove that a full bundle is reproducible from pinned inputs.

The gate never resolves GitHub releases and never downloads a real runtime or
model.  It builds the full bundle twice from ``fullbundle-inputs.json``, whose
entries point at tiny checked-in fixture archives and a tiny GGUF, then compares
the complete bundle tree.  Only ``install-state.json`` is ignored: that file
records the destination path, UUIDs and timestamps, which are expected to vary
between build directories.

Usage:
    python3 scripts/reproducible_fullbundle.py --repo .
    python3 scripts/reproducible_fullbundle.py --repo . --print-epoch
    python3 scripts/reproducible_fullbundle.py --repo . \
        --expected-dir /path/to/published-full-bundle
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Sequence, Tuple

DEFAULT_INPUTS = "fullbundle-inputs.json"
DEFAULT_MODEL = "fixture"
STATE_NAME = "install-state.json"


class ReproError(RuntimeError):
    """A full-bundle build or comparison could not be completed."""


@dataclass(frozen=True)
class ReproResult:
    epoch: int
    first_tree: str
    second_tree: str
    first_manifest: str
    second_manifest: str
    expected_tree: str
    errors: Tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self) -> Dict[str, Any]:
        return {
            "source_date_epoch": self.epoch,
            "trees": {
                "first": self.first_tree,
                "second": self.second_tree,
                "expected": self.expected_tree,
            },
            "install_manifests": {
                "first": self.first_manifest,
                "second": self.second_manifest,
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


def _build_environment(repo: Path, epoch: int, isolated_tmp: Path) -> Dict[str, str]:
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
    env["PYTHONPATH"] = str(repo) + (os.pathsep + existing if existing else "")
    return env


def build_once(
    repo: Path,
    destination: Path,
    epoch: int,
    workspace: Path,
    *,
    inputs: Path,
    model: str = DEFAULT_MODEL,
) -> Path:
    """Build one full bundle using only the pinned input manifest."""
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
        "offgrid.fullbundle",
        "--target",
        str(destination),
        "--inputs",
        str(Path(inputs).resolve()),
        "--model",
        model,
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
            f"full-bundle build failed with exit {completed.returncode}"
            + (f":\n{detail}" if detail else "")
        )
    if not destination.is_dir():
        raise ReproError(f"full-bundle build did not create {destination}")
    if not (destination / "install-manifest.json").is_file():
        raise ReproError(
            f"full-bundle build did not create {destination / 'install-manifest.json'}"
        )
    return destination


def _ignored(relative: Path) -> bool:
    parts = relative.parts
    return (
        relative.name == STATE_NAME
        or ".downloads" in parts
        or "__pycache__" in parts
        or relative.suffix == ".pyc"
    )


def tree_sha256(root: Path) -> str:
    """Hash relative names, bytes, and modes for a whole bundle tree.

    ``install-state.json`` is excluded because it deliberately records the
    build destination, UUIDs and timestamps.  The install manifest still covers
    every shipped file, including the runtimes and model (on demand).
    """
    root = Path(root).resolve()
    if not root.is_dir():
        raise ReproError(f"bundle directory is missing: {root}")
    digest = hashlib.sha256()
    paths = sorted(
        path
        for path in root.rglob("*")
        if path.is_file() and not _ignored(path.relative_to(root))
    )
    for path in paths:
        relative = path.relative_to(root)
        digest.update(relative.as_posix().encode("utf-8"))
        digest.update(b"\0")
        try:
            data = path.read_bytes()
            mode = stat.S_IMODE(path.stat().st_mode)
        except OSError as exc:
            raise ReproError(f"could not read {path}: {exc}") from exc
        digest.update(data)
        digest.update(b"\0")
        digest.update(f"{mode:o}".encode("ascii"))
        digest.update(b"\0")
    return digest.hexdigest()


def _manifest_hash(root: Path) -> str:
    path = Path(root) / "install-manifest.json"
    return sha256_file(path) if path.is_file() else ""


def _check_complete(root: Path) -> Tuple[str, ...]:
    """Return missing full-bundle components without assuming a platform."""
    errors = []
    if not (root / "install-manifest.json").is_file():
        errors.append("missing install-manifest.json")
    if not any((root / "models").glob("*.gguf")):
        errors.append("missing a GGUF model")
    if not any((root / "runtime" / "python").rglob("python3")) and not any(
        (root / "runtime" / "python").rglob("python.exe")
    ):
        errors.append("missing the bundled Python interpreter")
    if not any((root / "runtime" / "llama").rglob("llama-server")) and not any(
        (root / "runtime" / "llama").rglob("llama-server.exe")
    ):
        errors.append("missing the bundled llama.cpp server")
    return tuple(errors)


def _assert_local_inputs(path: Path) -> None:
    """Refuse a gate manifest that could perform a network download."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ReproError(f"could not read full-bundle inputs {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ReproError("full-bundle input manifest must be a JSON object")
    for role in ("python", "llama"):
        table = data.get(role)
        if not isinstance(table, dict):
            raise ReproError(f"{role} must be an object in the input manifest")
        for platform_name, entry in table.items():
            if not isinstance(entry, dict) or "url" in entry:
                raise ReproError(
                    "the reproducibility gate requires local fixture inputs, "
                    f"but {role}.{platform_name} has a URL"
                )
    models = data.get("models")
    if not isinstance(models, dict):
        raise ReproError("models must be an object in the input manifest")
    for model_key, entry in models.items():
        if not isinstance(entry, dict) or "url" in entry:
            raise ReproError(
                "the reproducibility gate requires local fixture inputs, "
                f"but models.{model_key} has a URL"
            )


def check_reproducible(
    repo: Path,
    *,
    inputs: Optional[Path] = None,
    model: str = DEFAULT_MODEL,
    revision: str = "HEAD",
    expected_dir: Optional[Path] = None,
    work_root: Optional[Path] = None,
    builder: Optional[Callable[..., Path]] = None,
) -> ReproResult:
    """Build twice from pinned inputs and compare their complete trees."""
    repo = Path(repo).resolve()
    if inputs is None:
        inputs = repo / DEFAULT_INPUTS
    inputs = Path(inputs).resolve()
    if not inputs.is_file():
        raise ReproError(f"full-bundle input manifest is missing: {inputs}")
    _assert_local_inputs(inputs)
    if expected_dir is not None:
        expected_dir = Path(expected_dir).resolve()
        if not expected_dir.is_dir():
            raise ReproError(f"expected full bundle is missing: {expected_dir}")
    epoch = commit_epoch(repo, revision)

    if builder is None:

        def builder(repo_path, destination, build_epoch, workspace):
            return build_once(
                repo_path,
                destination,
                build_epoch,
                workspace,
                inputs=inputs,
                model=model,
            )

    if work_root is not None:
        work_root = Path(work_root).resolve()
        work_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="offgrid-full-repro-",
        dir=str(work_root) if work_root is not None else None,
    ) as temporary:
        root = Path(temporary)
        built = []
        for label in ("first", "second"):
            build_dir = root / label
            build_dir.mkdir()
            bundle = builder(
                repo,
                build_dir / "offgrid-usb",
                epoch,
                build_dir / "workspace",
            )
            built.append(Path(bundle))

        first, second = built
        complete_errors = []
        for label, bundle in zip(("first", "second"), (first, second)):
            for missing in _check_complete(bundle):
                complete_errors.append(f"{label} build is incomplete: {missing}")
        first_tree = tree_sha256(first)
        second_tree = tree_sha256(second)
        first_manifest = _manifest_hash(first)
        second_manifest = _manifest_hash(second)
        expected_tree = tree_sha256(expected_dir) if expected_dir else ""

    errors = list(complete_errors)
    if first_tree != second_tree:
        errors.append(
            "full-bundle trees differ between isolated builds: "
            f"{first_tree} != {second_tree}"
        )
    if first_manifest != second_manifest:
        errors.append(
            "install manifests differ between isolated builds: "
            f"{first_manifest} != {second_manifest}"
        )
    if expected_tree and expected_tree != first_tree:
        errors.append(
            "full-bundle tree does not match the expected artifact: "
            f"{expected_tree} != {first_tree}"
        )
    return ReproResult(
        epoch=epoch,
        first_tree=first_tree,
        second_tree=second_tree,
        first_manifest=first_manifest,
        second_manifest=second_manifest,
        expected_tree=expected_tree,
        errors=tuple(errors),
    )


def _print_result(result: ReproResult, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result.as_dict(), indent=2, sort_keys=True))
        return
    print(f"source_date_epoch: {result.epoch}")
    print(f"first tree:       {result.first_tree}")
    print(f"second tree:      {result.second_tree}")
    print(f"first manifest:   {result.first_manifest}")
    print(f"second manifest:  {result.second_manifest}")
    if result.expected_tree:
        print(f"expected tree:    {result.expected_tree}")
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
        "--inputs",
        type=Path,
        help=f"pinned input manifest (default: <repo>/{DEFAULT_INPUTS})",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"fixture model key in the input manifest (default: {DEFAULT_MODEL})",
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
        "--expected-dir",
        type=Path,
        help="also compare the rebuilds with an already-built full bundle",
    )
    parser.add_argument(
        "--work-dir",
        type=Path,
        help="parent directory for isolated build directories",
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
        result = check_reproducible(
            args.repo,
            inputs=args.inputs,
            model=args.model,
            revision=args.revision,
            expected_dir=args.expected_dir,
            work_root=args.work_dir,
        )
    except ReproError as exc:
        print(f"full-bundle reproducibility check failed: {exc}", file=sys.stderr)
        return 1
    _print_result(result, args.json)
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
