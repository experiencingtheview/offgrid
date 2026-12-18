#!/usr/bin/env python3
"""Stage a verified signed release as a complete site bundle.

The release workflow calls this after signing ``offgrid-portable.zip``.  The
bundle contains the exact release ZIP, its checksum, signature and deployment
provenance, plus the site's worker, modules and other public assets.  It is
uploaded as a CI artifact and is *not* deployed by this script.

The bundle is built in a temporary directory and only moved into place after
the copied release has been verified again.  A staging directory is therefore
never mistaken for a deployable site.

Usage:
    python3 scripts/stage_site_release.py \
        --dist dist --output build/site-release --tag v0.1.0
    python3 scripts/stage_site_release.py --check build/site-release
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from offgrid import release  # noqa: E402
from scripts import site_provenance  # noqa: E402

ARTIFACT = "offgrid-portable.zip"
CHECKSUMS = "SHA256SUMS"
DEPLOYMENT_ASSET = site_provenance.DEPLOYMENT_ASSET
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
HEX = frozenset("0123456789abcdef")


class SiteBundleError(RuntimeError):
    """The release, site bundle, or upload limits are invalid."""


def _safe_relative(value: str, label: str) -> Path:
    path = Path(value)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise SiteBundleError(f"{label} must be a relative path without '..'")
    return path


def _inside(base: Path, relative: Path) -> Path:
    target = base / relative
    try:
        target.resolve().relative_to(base.resolve())
    except ValueError as exc:
        raise SiteBundleError(f"path escapes the bundle: {relative}") from exc
    return target


def _within(path: Path, base: Path) -> bool:
    """Return whether *path* is *base* or one of its descendants."""
    try:
        path.resolve().relative_to(base.resolve())
    except ValueError:
        return False
    return True


def _copy_file(source: Path, target: Path) -> None:
    try:
        if source.is_symlink() or not source.is_file():
            raise SiteBundleError(f"source is not a regular file: {source}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    except OSError as exc:
        raise SiteBundleError(f"could not copy {source} to {target}: {exc}") from exc


def _walk_tree(base: Path) -> Iterator[Path]:
    """Yield every regular file under *base*, rejecting symlinks."""
    for root, dirs, names in os.walk(base, followlinks=False):
        root_path = Path(root)
        for name in dirs:
            if (root_path / name).is_symlink():
                raise SiteBundleError(f"tree contains a symlink: {root_path / name}")
        for name in names:
            path = root_path / name
            if path.is_symlink():
                raise SiteBundleError(f"tree contains a symlink: {path}")
            if not path.is_file():
                raise SiteBundleError(f"tree contains a non-file entry: {path}")
            yield path


def _copy_tree(source: Path, target: Path) -> None:
    try:
        if source.is_symlink() or not source.is_dir():
            raise SiteBundleError(f"source is not a directory: {source}")
        for source_file in _walk_tree(source):
            _copy_file(source_file, target / source_file.relative_to(source))
    except OSError as exc:
        raise SiteBundleError(f"could not copy {source}: {exc}") from exc


def check_upload_limits(bundle: Path) -> None:
    """Raise unless every file under *bundle* fits the site upload budget."""
    files = list(_walk_tree(bundle))
    total = 0
    for path in files:
        size = path.stat().st_size
        if size > MAX_UPLOAD_BYTES:
            raise SiteBundleError(
                f"{path.relative_to(bundle)} is {size} bytes; the upload limit "
                f"is {MAX_UPLOAD_BYTES} bytes per file"
            )
        total += size
    if total > MAX_UPLOAD_BYTES:
        raise SiteBundleError(
            f"site bundle is {total} bytes; the upload limit is "
            f"{MAX_UPLOAD_BYTES} bytes"
        )


def _read_checksum(path: Path) -> str:
    try:
        lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
    except OSError as exc:
        raise SiteBundleError(f"could not read {path}: {exc}") from exc
    matches: List[str] = []
    for line in lines:
        if not line:
            continue
        parts = line.split()
        names = [
            part[1:] if part.startswith("*") else part
            for part in parts[1:]
        ]
        if ARTIFACT not in names:
            continue
        # Match the Worker and production checker exactly: one lowercase
        # SHA-256, one optional checksum marker, and no trailing fields.
        if len(parts) != 2:
            raise SiteBundleError(
                f"{path}: malformed {ARTIFACT} checksum entry"
            )
        digest = parts[0]
        if len(digest) != 64 or any(char not in HEX for char in digest):
            raise SiteBundleError(f"{path} does not contain a valid SHA-256")
        matches.append(digest)
    if len(matches) != 1:
        raise SiteBundleError(
            f"{path} must contain exactly one checksum for {ARTIFACT}"
        )
    return matches[0]


def _artifact_file(assets: Path) -> Path:
    """Return the single content-addressed portable ZIP in *assets*."""
    try:
        found = sorted(
            path
            for path in assets.iterdir()
            if path.is_file() and site_provenance.is_artifact(path.name)
        )
    except OSError as exc:
        raise SiteBundleError(f"could not inspect {assets}: {exc}") from exc
    if len(found) != 1:
        raise SiteBundleError(
            "assets must contain exactly one portable ZIP, stored under its "
            "digest as offgrid-portable-<sha256>.zip"
        )
    if found[0].name == ARTIFACT:
        raise SiteBundleError(
            f"the stable {ARTIFACT} name must redirect, not hold a stored copy"
        )
    return found[0]


def _deploy_files(bundle: Path) -> Dict[str, Any]:
    path = bundle / "deploy.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SiteBundleError(f"could not read {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise SiteBundleError("deploy.json must be an object")
    entrypoint = data.get("entrypoint")
    modules = data.get("modules")
    assets = data.get("assetsDirectory")
    if not isinstance(entrypoint, str) or not isinstance(modules, list):
        raise SiteBundleError("deploy.json must name an entrypoint and modules")
    if not isinstance(assets, str):
        raise SiteBundleError("deploy.json must name an assets directory")
    _safe_relative(entrypoint, "deploy entrypoint")
    if not _inside(bundle, Path(entrypoint)).is_file():
        raise SiteBundleError(f"deploy entrypoint is missing: {entrypoint}")
    for module in modules:
        if not isinstance(module, dict) or not isinstance(module.get("path"), str):
            raise SiteBundleError("every deploy module must name a path")
        relative = _safe_relative(module["path"], "deploy module path")
        if not _inside(bundle, relative).is_file():
            raise SiteBundleError(f"deploy module is missing: {module['path']}")
    assets_path = _inside(bundle, _safe_relative(assets, "assets directory"))
    if not assets_path.is_dir():
        raise SiteBundleError(f"assets directory is missing: {assets}")
    return data


def verify_bundle(
    bundle: Path,
    *,
    public_keys: Optional[Dict[str, Any]] = None,
) -> Tuple[release.ReleaseReport, Dict[str, Any]]:
    """Verify a staged bundle and return its signed release and deployment record.

    The deployment record is the one from the bundle's verified
    ``assetsDirectory``, checked against the signed release.  Callers must use
    this record rather than re-reading a path of their own choosing.
    """
    bundle = Path(bundle)
    if bundle.is_symlink() or not bundle.is_dir():
        raise SiteBundleError(f"site bundle is not a directory: {bundle}")
    deploy = _deploy_files(bundle)
    assets = _inside(bundle, _safe_relative(deploy["assetsDirectory"], "assets directory"))
    zip_path = _artifact_file(assets)
    try:
        report = release.verify_release(zip_path, public_keys=public_keys)
    except (OSError, release.ReleaseError) as exc:
        raise SiteBundleError(f"release verification failed: {exc}") from exc
    expected_name = site_provenance.artifact_name(report.artifact_sha256)
    if zip_path.name != expected_name:
        raise SiteBundleError(
            f"portable ZIP {zip_path.name} is not named for its digest; "
            f"expected {expected_name}"
        )
    if _read_checksum(assets / CHECKSUMS) != report.artifact_sha256:
        raise SiteBundleError(
            f"{CHECKSUMS} does not match the verified artifact SHA-256"
        )
    try:
        deployment = site_provenance.read_deployment(assets / DEPLOYMENT_ASSET)
    except site_provenance.ProvenanceError as exc:
        raise SiteBundleError(f"deployment provenance failed: {exc}") from exc
    if deployment["artifact_sha256"] != report.artifact_sha256:
        raise SiteBundleError("deployment artifact digest does not match the release")
    if deployment["artifact_size"] != report.artifact_size:
        raise SiteBundleError("deployment artifact size does not match the release")
    check_upload_limits(bundle)
    return report, deployment


def stage_release(
    dist: Path,
    output: Path,
    *,
    repo: Path = ROOT,
    tag: str = "",
    commit: str = "",
    deploy_id: str = "",
    deployed_at: str = "",
    force: bool = False,
    public_keys: Optional[Dict[str, Any]] = None,
) -> Tuple[release.ReleaseReport, Dict[str, Any]]:
    """Build a verified site bundle from the signed release in *dist*."""
    dist = Path(dist)
    repo = Path(repo)
    output = Path(output)
    deploy = _deploy_files(repo)
    assets = deploy["assetsDirectory"]
    assets_source = _inside(
        repo, _safe_relative(assets, "assets directory")
    )
    output_resolved = output.resolve()
    dist_resolved = dist.resolve()
    if output_resolved in (repo.resolve(), repo.resolve().parent):
        raise SiteBundleError("refusing to replace the repository or its parent")
    # Replacing the source assets or a directory inside them would delete the
    # site it is supposed to stage; a temporary directory under them could also
    # copy itself recursively while walking the tree.
    if _within(output_resolved, assets_source):
        raise SiteBundleError(
            "refusing to replace the site assets directory or a directory inside it"
        )
    # A forced stage replaces its output.  Inside the repository only the
    # dedicated build tree is disposable; allowing any other directory would
    # let --output scripts (or a module directory such as ci-badge) delete
    # source files.
    build_root = repo.resolve() / "build"
    # _within() resolves its base, so a symlinked build/ could make a directory
    # in the source tree look like the disposable build tree.  Reject the link
    # itself before considering any output below it.
    if build_root.is_symlink() or build_root.resolve() != build_root:
        raise SiteBundleError("the build directory must not be a symlink")
    if _within(output_resolved, repo.resolve()) and not _within(
        output_resolved, build_root
    ):
        raise SiteBundleError(
            "an output inside the repository must be under build/"
        )
    # The release ZIP and signature are read before the output is replaced, so
    # overlapping them would delete the verified source after verification.
    if _within(output_resolved, dist_resolved) or _within(
        dist_resolved, output_resolved
    ):
        raise SiteBundleError(
            "the output bundle must not overlap the release distribution directory"
        )
    if output.exists() and not force:
        raise SiteBundleError(f"{output} already exists; pass --force to replace it")
    if output.is_symlink():
        raise SiteBundleError(f"output must not be a symlink: {output}")

    zip_path = dist / ARTIFACT
    manifest_path = dist / release.MANIFEST_NAME
    signature_path = dist / release.SIGNATURE_NAME
    try:
        report = release.verify_release(
            zip_path,
            manifest_path=manifest_path,
            signature_path=signature_path,
            public_keys=public_keys,
        )
    except release.ReleaseError as exc:
        raise SiteBundleError(f"release verification failed: {exc}") from exc
    if tag and report.tag != tag:
        raise SiteBundleError(
            f"release manifest tag {report.tag!r} does not match {tag!r}"
        )
    try:
        deployment = site_provenance.build(
            commit=commit,
            artifact_sha256=report.artifact_sha256,
            deploy_id=deploy_id or site_provenance.default_deploy_id(),
            deployed_at=deployed_at or site_provenance.utc_now(),
            artifact_size=report.artifact_size,
        )
    except site_provenance.ProvenanceError as exc:
        raise SiteBundleError(f"deployment provenance failed: {exc}") from exc

    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(
        tempfile.mkdtemp(prefix=f".{output.name}.", dir=str(output.parent))
    )
    try:
        sources = [Path("deploy.json"), Path(deploy["entrypoint"])]
        sources.extend(Path(module["path"]) for module in deploy["modules"])
        for relative in dict.fromkeys(sources):
            _copy_file(repo / relative, temporary / relative)
        assets_dir = temporary / _safe_relative(assets, "assets directory")
        _copy_tree(assets_source, assets_dir)
        # The bundle publishes the artifact under its digest only; the stable
        # download name is a redirect in the Worker, never a second copy that
        # could drift from the checksum.
        for existing in sorted(assets_dir.iterdir()):
            if existing.is_file() and site_provenance.is_artifact(existing.name):
                existing.unlink()
        _copy_file(
            zip_path,
            assets_dir / site_provenance.artifact_name(report.artifact_sha256),
        )
        for name, source in (
            (CHECKSUMS, dist / CHECKSUMS),
            (release.MANIFEST_NAME, manifest_path),
            (release.SIGNATURE_NAME, signature_path),
        ):
            _copy_file(source, assets_dir / name)
        (assets_dir / DEPLOYMENT_ASSET).write_text(
            json.dumps(deployment, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        verify_bundle(temporary, public_keys=public_keys)
        if output.exists():
            shutil.rmtree(output)
        os.replace(temporary, output)
    except (OSError, SiteBundleError) as exc:
        shutil.rmtree(temporary, ignore_errors=True)
        if isinstance(exc, SiteBundleError):
            raise
        raise SiteBundleError(f"could not stage site release: {exc}") from exc
    return report, deployment


def _git_head(repo: Path) -> str:
    completed = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return completed.stdout.strip() if completed.returncode == 0 else ""


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", default="dist", help="directory with the signed release")
    parser.add_argument("--output", default="build/site-release", help="bundle directory")
    parser.add_argument("--repo", default=".", help="source checkout")
    parser.add_argument("--tag", default="", help="expected release tag")
    parser.add_argument("--commit", default="", help="release commit (default: HEAD)")
    parser.add_argument(
        "--deploy-id",
        default="",
        help="deployment identity (default: CI run ID, then DEPLOY_ID, then local)",
    )
    parser.add_argument(
        "--deployed-at",
        default="",
        help="deployment UTC timestamp (default: now)",
    )
    parser.add_argument("--force", action="store_true", help="replace an existing bundle")
    parser.add_argument("--check", action="store_true", help="verify an existing bundle")
    parser.add_argument("--json", action="store_true", help="machine-readable result")
    args = parser.parse_args(argv)

    try:
        if args.check:
            report, deployment = verify_bundle(Path(args.output))
        else:
            report, deployment = stage_release(
                Path(args.dist),
                Path(args.output),
                repo=Path(args.repo),
                tag=args.tag,
                commit=args.commit or _git_head(Path(args.repo)),
                deploy_id=args.deploy_id,
                deployed_at=args.deployed_at,
                force=args.force,
            )
    except SiteBundleError as exc:
        print(f"site release staging failed: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(
            json.dumps(
                {"release": report.as_dict(), "deployment": deployment},
                indent=2,
                sort_keys=True,
            )
        )
    else:
        print(
            f"verified site release {report.tag} "
            f"({report.artifact_size} bytes, {report.artifact_sha256})"
        )
        print(f"bundle: {Path(args.output)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
