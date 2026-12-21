"""Safe runtime update planning, transactional replacement and rollback.

This module is the bounded R1-R4 foundation for runtime trees.  It builds on
the deterministic runtime identity contract in ``runtime_identity``, the
shared replacement primitives in ``replacement`` and the exclusive install lock
in ``install_transaction``.

The planner is read-only.  The installer copies the candidate into a sibling
staging tree, verifies the staged fingerprint and tree digest, runs a short
binary health check, and only then moves the current runtime aside.  One
previous complete runtime is kept at ``runtime/<kind>.previous``; a failed or
quarantined tree is kept at ``runtime/<kind>.failed`` for diagnosis.

A runtime archive can also be downloaded with a required SHA-256, extracted
safely and verified before it becomes a candidate.  ``install_combined_update``
updates the app tree and one or both runtime trees together, and restores the
complete previous identity if any step fails.

The module never touches ``models/``, ``config.json``, ``.offgrid/`` or user
sessions.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple
from urllib.parse import urlsplit

from . import (
    __version__,
    install_manifest,
    install_transaction,
    replacement,
    runtime_identity,
)
from .downloads import DownloadError, download as download_asset
from .path_safety import is_link_like

SCHEMA = "offgrid.runtime-update/1"
DOWNLOAD_SCHEMA = "offgrid.runtime-download/1"
COMBINED_SCHEMA = "offgrid.runtime-combined/1"
HEALTH_TIMEOUT_SECONDS = 15.0
ARCHIVE_SUFFIXES = (".zip", ".tar.gz", ".tgz")
KINDS = ("python", "llama")
PREVIOUS_SUFFIX = ".previous"
FAILED_SUFFIX = ".failed"
STAGE_PREFIX = ".runtime-stage-"
RETIRED_PREFIX = ".runtime-retired-"
SWAP_PREFIX = ".runtime-update-"
MARKER_TMP_PREFIX = ".runtime-marker-"
_SWAP_TOKEN_RE = re.compile(r"^[0-9a-f]{32}$")
APP_PYTHON_MIN = (3, 9)
_PY_CAP_RE = re.compile(r"^(\d+)\.(\d+)$")
_VERSION_RE = re.compile(r"\d+")
_PRERELEASE_RE = re.compile(
    r"(?:^|[._-])(?:alpha|beta|rc|pre|preview|dev|nightly|snapshot)\d*"
)
_PYTHON_PRERELEASE_RE = re.compile(r"\d(?:a|b|rc|alpha|beta|pre|dev)\d*")


class RuntimeUpdateError(RuntimeError):
    """A runtime update or rollback was blocked or failed safely."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "runtime_update_failed",
        report: Optional[Mapping[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.code = str(code)
        self.report = dict(report) if report is not None else {}


@contextmanager
def _runtime_update_locks(root: Path, *, easy_lock: bool = True) -> Any:
    """Hold the easy setup lock and the shared install transaction lock.

    Easy setup keeps its lock beside the app folder (``install_lock_path``);
    runtime updates must take that lock as well as the install transaction lock
    so the two paths cannot replace ``runtime/llama`` at the same time.  A
    combined update holds the easy lock for its whole run and takes the install
    lock per step through the ordinary transaction code, so it passes
    ``easy_lock=False``.
    """
    guard: Any = None
    if easy_lock:
        from .easy import EasyError, InstallLock, install_lock_path

        guard = InstallLock(install_lock_path(root))
        try:
            acquired = guard.acquire()
        except EasyError as exc:
            raise RuntimeUpdateError(str(exc), code="install_lock_failed") from exc
        if not acquired:
            raise RuntimeUpdateError(
                "another setup or runtime update is running for this app folder",
                code="install_busy",
            )
    try:
        with install_transaction.install_lock(root):
            yield
    finally:
        if guard is not None:
            guard.release()


# ---------------------------------------------------------------------------
# Paths and small helpers
# ---------------------------------------------------------------------------
def _check_kind(kind: Any) -> str:
    text = str(kind or "").strip().lower()
    if text not in KINDS:
        raise RuntimeUpdateError(
            "runtime kind must be 'python' or 'llama'", code="invalid_kind"
        )
    return text


def _resolve_root(
    root: Optional[Path] = None, workspace: Optional[Path] = None
) -> Path:
    """Return a real app root directory without guessing from the current cwd."""
    target: Optional[Path]
    if root is not None:
        target = Path(root).expanduser()
    else:
        target = runtime_identity.find_app_root(
            Path(workspace).expanduser() if workspace is not None else None
        )
    if target is None:
        raise RuntimeUpdateError(
            "could not find an OffGrid app folder; pass the app root explicitly",
            code="no_root",
        )
    try:
        resolved = target.resolve()
    except (OSError, RuntimeError) as exc:
        raise RuntimeUpdateError(
            f"could not resolve the app folder: {exc}", code="invalid_root"
        ) from exc
    if not resolved.is_dir():
        raise RuntimeUpdateError(
            f"app folder was not found: {resolved}", code="invalid_root"
        )
    if is_link_like(target):
        raise RuntimeUpdateError(
            "the app folder must not be a symbolic link", code="invalid_root"
        )
    return resolved


def _runtime_paths(root: Path, kind: str) -> Dict[str, Path]:
    runtime_root = root / "runtime"
    return {
        "runtime_root": runtime_root,
        "current": runtime_root / kind,
        "previous": runtime_root / f"{kind}{PREVIOUS_SUFFIX}",
        "failed": runtime_root / f"{kind}{FAILED_SUFFIX}",
    }


def _check_runtime_paths(root: Path, kind: str) -> Dict[str, Path]:
    paths = _runtime_paths(root, kind)
    runtime_root = paths["runtime_root"]
    if is_link_like(runtime_root):
        raise RuntimeUpdateError(
            "runtime folder must not be a symbolic link", code="path_unsafe"
        )
    if runtime_root.exists() and not runtime_root.is_dir():
        raise RuntimeUpdateError(
            "runtime path is not a folder", code="path_unsafe"
        )
    for label in ("current", "previous", "failed"):
        path = paths[label]
        if is_link_like(path):
            raise RuntimeUpdateError(
                f"{kind} {label} runtime must not be a symbolic link",
                code="path_unsafe",
            )
    return paths


def _platform_key() -> str:
    return runtime_identity.host_platform_key()


def _version_tuple(value: Any) -> Optional[Tuple[int, int, int, int]]:
    if not isinstance(value, str):
        return None
    parts = [int(item) for item in _VERSION_RE.findall(value)]
    if not parts:
        return None
    parts = (parts + [0, 0, 0, 0])[:4]
    return (parts[0], parts[1], parts[2], parts[3])


def _is_prerelease(version: Any, kind: str) -> bool:
    text = str(version or "").strip().lower()
    if not text:
        return False
    if _PRERELEASE_RE.search(text):
        return True
    if kind == "python" and _PYTHON_PRERELEASE_RE.search(text):
        return True
    return False


def _python_range(value: Any) -> Optional[Tuple[int, int]]:
    if not isinstance(value, str):
        return None
    match = _PY_CAP_RE.fullmatch(value.strip())
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)))


def _capability_error(kind: str, capabilities: Any) -> str:
    if not isinstance(capabilities, Mapping):
        return "capabilities must be an object"
    if kind == "python":
        low = _python_range(capabilities.get("python_min"))
        high = _python_range(capabilities.get("python_max"))
        if low is None or high is None:
            return "Python capabilities must include python_min and python_max"
        if low > high:
            return "Python capability range is reversed"
        if low > APP_PYTHON_MIN or high < APP_PYTHON_MIN:
            return (
                f"runtime Python range {low[0]}.{low[1]}-{high[0]}.{high[1]} "
                f"does not cover OffGrid's minimum {APP_PYTHON_MIN[0]}.{APP_PYTHON_MIN[1]}"
            )
        return ""
    api = capabilities.get("api")
    if api != "openai-compatible":
        return "llama runtime does not provide the openai-compatible API"
    server = capabilities.get("server")
    if server is not None and server != "llama.cpp":
        return "llama runtime server is not llama.cpp"
    return ""


def _tree_bytes(root: Path) -> int:
    total = 0
    try:
        for current, _dirs, files in os.walk(str(root), followlinks=False):
            base = Path(current)
            for name in files:
                if name in (".offgrid-runtime.json",) or name.endswith(
                    (".pyc", ".pyo")
                ):
                    continue
                try:
                    total += (base / name).stat().st_size
                except OSError:
                    continue
    except OSError:
        return 0
    return total


def _discard(path: Path) -> None:
    replacement.discard_tree(path)


def _journal_state(root: Path) -> Dict[str, Any]:
    try:
        status = install_transaction.recovery_journal_status(root)
    except Exception as exc:  # noqa: BLE001 - keep the planner read-only and clear
        return {
            "active": False,
            "journal_present": False,
            "status": "",
            "error": str(exc),
        }
    return {
        "active": bool(status.get("active")),
        "journal_present": bool(status.get("present")),
        "status": str(status.get("status") or ""),
        "error": str(status.get("error") or ""),
        "valid": bool(status.get("valid")),
    }


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------
def _default_health_check(
    runtime_root: Path, fingerprint: Mapping[str, Any], timeout: float
) -> None:
    binary = Path(runtime_root).joinpath(
        *str(fingerprint.get("binary_path") or "").replace("\\", "/").split("/")
    )
    if not binary.is_file():
        raise RuntimeUpdateError(
            f"runtime binary is missing: {binary}", code="health_check_failed"
        )
    command = [str(binary), "--version"]
    kwargs: Dict[str, Any] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "stdin": subprocess.DEVNULL,
        "timeout": max(0.1, float(timeout)),
        "check": False,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        completed = subprocess.run(command, **kwargs)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeUpdateError(
            f"runtime health check timed out after {timeout:g}s",
            code="health_check_failed",
        ) from exc
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise RuntimeUpdateError(
            f"runtime health check could not run: {exc}",
            code="health_check_failed",
        ) from exc
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or b"").decode(
            "utf-8", "replace"
        ).strip()
        message = f"runtime health check exited with code {completed.returncode}"
        if detail:
            message += ": " + detail.splitlines()[0][:200]
        raise RuntimeUpdateError(message, code="health_check_failed")


def _run_health(
    runtime_root: Path,
    fingerprint: Mapping[str, Any],
    *,
    health_checker: Optional[Callable[[Path], Any]],
    timeout: float,
) -> None:
    try:
        if health_checker is None:
            _default_health_check(runtime_root, fingerprint, timeout)
            return
        result = health_checker(Path(runtime_root))
    except RuntimeUpdateError:
        raise
    except Exception as exc:  # noqa: BLE001 - any checker failure is a failed check
        raise RuntimeUpdateError(
            f"runtime health check failed: {exc}", code="health_check_failed"
        ) from exc
    if result is False:
        raise RuntimeUpdateError(
            "runtime health check returned false", code="health_check_failed"
        )


# ---------------------------------------------------------------------------
# Status and planning
# ---------------------------------------------------------------------------
def runtime_status(
    root: Optional[Path] = None,
    *,
    workspace: Optional[Path] = None,
    kind: Optional[str] = None,
) -> Dict[str, Any]:
    """Return current, previous and failed runtime identity without mutation."""
    resolved = _resolve_root(root, workspace)
    requested = _check_kind(kind) if kind is not None else None
    expected_platform = _platform_key()
    reports: Dict[str, Any] = {}
    for name in KINDS:
        paths = _check_runtime_paths(resolved, name)
        current = runtime_identity.inspect_runtime(paths["current"], name, full=True)
        previous = runtime_identity.inspect_runtime(paths["previous"], name, full=True)
        failed_present = paths["failed"].is_dir() and not is_link_like(paths["failed"])
        failed = (
            runtime_identity.inspect_runtime(paths["failed"], name, full=True)
            if failed_present
            else None
        )
        rollback_available = bool(
            previous.present
            and previous.verified
            and previous.platform == expected_platform
        )
        reports[name] = {
            "kind": name,
            "current": current.as_dict(),
            "previous": previous.as_dict() if previous.present else None,
            "failed": failed.as_dict() if failed is not None else None,
            "rollback_available": rollback_available,
            "previous_present": bool(previous.present),
            "failed_present": bool(failed_present),
            "paths": {
                "current": str(paths["current"]),
                "previous": str(paths["previous"]),
                "failed": str(paths["failed"]),
            },
        }
    manifest_digest = ""
    manifest_error = ""
    try:
        manifest = install_manifest.load_manifest(
            resolved / install_manifest.MANIFEST_NAME
        )
        manifest_digest = install_manifest.manifest_digest(manifest)
    except (OSError, install_manifest.ManifestError) as exc:
        manifest_error = str(exc)
    python_report = reports["python"]["current"]
    llama_report = reports["llama"]["current"]
    identity = ""
    try:
        identity = runtime_identity.identity_id(
            __version__,
            manifest_digest,
            python_report["runtime_id"] if python_report["verified"] else "",
            llama_report["runtime_id"] if llama_report["verified"] else "",
        )
    except runtime_identity.IdentityError:
        identity = ""
    visible = {requested: reports[requested]} if requested else reports
    runtime_root = resolved / "runtime"
    pending_swaps = [
        name
        for name in KINDS
        if (
            (requested is None or requested == name)
            and (
                _swap_marker_path(runtime_root, name).exists()
                or is_link_like(_swap_marker_path(runtime_root, name))
            )
        )
    ]
    return {
        "ok": True,
        "schema": SCHEMA,
        "root": str(resolved),
        "platform": expected_platform,
        "pending_swaps": pending_swaps,
        "app_version": __version__,
        "app_manifest_digest": manifest_digest,
        "app_manifest_error": manifest_error,
        "identity_id": identity,
        "runtimes": visible,
        "transaction": _journal_state(resolved),
    }


def runtime_health(report: Any) -> Dict[str, Any]:
    """Classify a runtime status report into one shared health summary."""
    if not isinstance(report, Mapping):
        return {
            "status": "fail",
            "ok": False,
            "problems": ["runtime status has an unexpected format"],
            "warnings": [],
            "pending_swaps": [],
            "journal_present": False,
            "unverified": [],
            "failed": [],
            "rollback_blocked": [],
        }
    pending = [str(item) for item in (report.get("pending_swaps") or [])]
    transaction = report.get("transaction")
    journal_present = bool(
        isinstance(transaction, Mapping) and transaction.get("journal_present")
    )
    unverified: List[str] = []
    failed: List[str] = []
    rollback_blocked: List[str] = []
    for kind, row in (report.get("runtimes") or {}).items():
        if not isinstance(row, Mapping):
            continue
        current = row.get("current") if isinstance(row.get("current"), Mapping) else {}
        if current.get("present") and not current.get("verified"):
            unverified.append(str(kind))
        if row.get("failed_present"):
            failed.append(str(kind))
        if row.get("previous_present") and not row.get("rollback_available"):
            rollback_blocked.append(str(kind))
    problems: List[str] = []
    warnings: List[str] = []
    if report.get("error"):
        problems.append(str(report.get("error")))
    if journal_present:
        problems.append("an install transaction journal is unresolved")
    if pending:
        problems.append(
            "a pending runtime swap needs recovery: " + ", ".join(pending)
        )
    if unverified:
        problems.append(
            "a runtime is present but not verified: " + ", ".join(unverified)
        )
    if report.get("ok") is False and not problems:
        problems.append("runtime status is not healthy")
    if failed:
        warnings.append("a failed runtime copy is kept: " + ", ".join(failed))
    if rollback_blocked:
        warnings.append(
            "a previous runtime is present but cannot be rolled back: "
            + ", ".join(rollback_blocked)
        )
    status = "fail" if problems else ("warn" if warnings else "pass")
    return {
        "status": status,
        "ok": status != "fail",
        "problems": problems,
        "warnings": warnings,
        "pending_swaps": pending,
        "journal_present": journal_present,
        "unverified": unverified,
        "failed": failed,
        "rollback_blocked": rollback_blocked,
    }


def plan_runtime_update(
    root: Optional[Path],
    kind: str,
    candidate_tree: Path,
    *,
    workspace: Optional[Path] = None,
    allow_downgrade: bool = False,
    allow_prerelease: bool = False,
    check_lock: bool = True,
    platform: Optional[str] = None,
    free_bytes: Optional[int] = None,
    active_server: Optional[bool] = None,
    server_checker: Optional[Callable[[Path], bool]] = None,
    health_checker: Optional[Callable[[Path], Any]] = None,
    health_timeout: float = HEALTH_TIMEOUT_SECONDS,
) -> Dict[str, Any]:
    """Return a read-only allow/block decision for replacing one runtime.

    The candidate must already contain a valid version-2 fingerprint whose tree
    digest and binary digest match the candidate tree.  No files are created,
    moved or deleted by this function.
    """
    resolved = _resolve_root(root, workspace)
    name = _check_kind(kind)
    expected_platform = str(platform or _platform_key())
    paths = _check_runtime_paths(resolved, name)
    candidate = Path(candidate_tree).expanduser()

    checks: List[Dict[str, Any]] = []
    blocked: List[Dict[str, str]] = []

    def record(code: str, ok: bool, message: str) -> bool:
        row = {"code": code, "ok": bool(ok), "message": message}
        checks.append(row)
        if not ok:
            blocked.append({"code": code, "message": message})
        return bool(ok)

    result: Dict[str, Any] = {
        "ok": True,
        "schema": SCHEMA,
        "root": str(resolved),
        "kind": name,
        "candidate": str(candidate),
        "platform": expected_platform,
        "allowed": False,
        "noop": False,
        "repair": False,
        "fresh": False,
        "decision": "reject",
        "exit_code": 1,
        "checks": checks,
        "reasons": blocked,
        "blocked_codes": [],
        "candidate_fingerprint": {},
        "current": {},
        "reasons_summary": "",
    }

    def finish() -> Dict[str, Any]:
        result["allowed"] = not blocked
        result["blocked_codes"] = [row["code"] for row in blocked]
        result["reasons"] = blocked
        if blocked:
            result["decision"] = "reject"
            result["exit_code"] = 1
            result["reasons_summary"] = "; ".join(
                f"{row['code']}: {row['message']}" for row in blocked
            )
        else:
            result["decision"] = "noop" if result["noop"] else "allow"
            result["exit_code"] = 0
            result["reasons_summary"] = (
                "runtime is already at this identity"
                if result["noop"]
                else "runtime update is allowed"
            )
        return result

    # Candidate directory sanity.
    candidate_safe = True
    if not candidate.exists() or not candidate.is_dir():
        candidate_safe = False
        record(
            "candidate_missing",
            False,
            f"candidate runtime folder was not found: {candidate}",
        )
    elif is_link_like(candidate):
        candidate_safe = False
        record(
            "path_unsafe",
            False,
            "candidate runtime folder must not be a symbolic link",
        )
    else:
        try:
            resolved_candidate = candidate.resolve()
        except (OSError, RuntimeError) as exc:
            candidate_safe = False
            record("candidate_missing", False, f"candidate could not be resolved: {exc}")
        else:
            runtime_root = paths["runtime_root"]
            if resolved_candidate == runtime_root or runtime_root in resolved_candidate.parents:
                candidate_safe = False
                record(
                    "path_unsafe",
                    False,
                    "candidate must not be the runtime folder or a parent of it",
                )

    # Fingerprint and full candidate verification.
    fingerprint: Optional[Dict[str, Any]] = None
    if candidate_safe:
        fingerprint_path = candidate / runtime_identity.FINGERPRINT_NAME
        if not fingerprint_path.exists() or not fingerprint_path.is_file():
            record(
                "missing_fingerprint",
                False,
                f"candidate has no {runtime_identity.FINGERPRINT_NAME}",
            )
        else:
            try:
                fingerprint = runtime_identity.read_fingerprint(candidate)
            except runtime_identity.IdentityError as exc:
                record("malformed_fingerprint", False, str(exc))
            else:
                result["candidate_fingerprint"] = dict(fingerprint)
                record("fingerprint_valid", True, "candidate fingerprint is valid")
                if fingerprint["kind"] != name:
                    record(
                        "kind_mismatch",
                        False,
                        f"candidate is a {fingerprint['kind']} runtime, not {name}",
                    )
                else:
                    record("kind_match", True, f"candidate is a {name} runtime")
                    report = runtime_identity.inspect_runtime(candidate, name, full=True)
                    if report.verified:
                        record(
                            "fingerprint_verified",
                            True,
                            "candidate tree and binary match its fingerprint",
                        )
                    else:
                        record(
                            "candidate_unverified",
                            False,
                            report.error or "candidate runtime failed verification",
                        )
                    if fingerprint["platform"] != expected_platform:
                        record(
                            "platform_mismatch",
                            False,
                            f"candidate platform {fingerprint['platform']!r} does not match {expected_platform!r}",
                        )
                    else:
                        record(
                            "platform_match",
                            True,
                            f"candidate platform matches {expected_platform}",
                        )
                    capability_problem = _capability_error(
                        name, fingerprint.get("capabilities")
                    )
                    if capability_problem:
                        record("capability_mismatch", False, capability_problem)
                    else:
                        record(
                            "capabilities_match",
                            True,
                            "candidate capabilities fit this app",
                        )

    # Current runtime identity.
    current = runtime_identity.inspect_runtime(paths["current"], name, full=True)
    result["current"] = current.as_dict()
    current_present = current.present
    result["fresh"] = not current_present
    result["repair"] = bool(current_present and not current.verified)
    if not current_present:
        record("fresh_install", True, "no current runtime is installed")
    elif current.verified:
        record("current_verified", True, "current runtime is verified")
    else:
        record(
            "current_needs_repair",
            True,
            "current runtime is not verified and will be quarantined on repair",
        )

    if fingerprint is not None and fingerprint.get("kind") == name:
        same = bool(
            current.verified
            and (
                fingerprint.get("runtime_id") == current.runtime_id
                or (
                    fingerprint.get("tree_digest") == current.tree_digest
                    and fingerprint.get("version") == current.version
                    and current.binary_verified
                )
            )
        )
        result["noop"] = same
        if same:
            record("same_identity", True, "candidate has the same identity as current")

        candidate_version = str(fingerprint.get("version") or "")
        if _is_prerelease(candidate_version, name) and not allow_prerelease:
            record(
                "prerelease",
                False,
                f"candidate version {candidate_version!r} is a prerelease; pass allow_prerelease to accept it",
            )
        candidate_parts = _version_tuple(candidate_version)
        current_parts = _version_tuple(current.version)
        if (
            not same
            and candidate_parts is not None
            and current_parts is not None
            and candidate_parts < current_parts
            and not allow_downgrade
        ):
            record(
                "downgrade",
                False,
                f"candidate version {candidate_version!r} is older than current {current.version!r}",
            )

    # Lock, journal and active server checks.
    journal = _journal_state(resolved)
    if journal["journal_present"]:
        detail = journal["status"] or journal["error"] or "pending transaction journal"
        record(
            "unresolved_transaction",
            False,
            f"an unresolved install transaction exists for this app folder: {detail}",
        )
    if check_lock and journal["active"]:
        record(
            "install_busy",
            False,
            "another install or runtime transaction is running for this app folder",
        )
    server_busy = False
    if active_server is True:
        server_busy = True
        server_detail = "an active Studio, phone or model server was reported"
    elif server_checker is not None:
        try:
            server_busy = bool(server_checker(resolved))
            server_detail = "an active Studio, phone or model server is using this app folder"
        except Exception as exc:  # noqa: BLE001 - an unknown checker must block planning
            server_busy = True
            server_detail = (
                "could not check for an active server: " + str(exc)[:160]
            )
    else:
        server_detail = ""
    if server_busy:
        record("active_server", False, server_detail)
    elif active_server is False:
        record("active_server", True, "no active server reported")

    # Disk space check.  Peak use needs one candidate copy beside the old tree.
    if candidate_safe:
        needed = _tree_bytes(candidate)
        if free_bytes is None:
            probe = resolved
            while not probe.exists() and probe != probe.parent:
                probe = probe.parent
            try:
                available = int(shutil.disk_usage(probe).free)
            except OSError:
                available = None
        else:
            try:
                available = int(free_bytes)
            except (TypeError, ValueError):
                available = None
        if available is not None:
            result["needed_bytes"] = needed
            result["free_bytes"] = available
            if available < needed:
                record(
                    "insufficient_space",
                    False,
                    f"need {needed} bytes for the staged runtime but only {available} bytes are free",
                )
            else:
                record("space_ok", True, "enough free space for the staged runtime")

    return finish()


# ---------------------------------------------------------------------------
# Transactional install
# ---------------------------------------------------------------------------
def _cleanup_stage(stage: Optional[Path]) -> None:
    if stage is not None:
        _discard(stage)


def _quarantine_move(source: Path, failed: Path) -> None:
    """Move *source* to the bounded *.failed* path, replacing an older one."""
    _discard(failed)
    replacement.move_replace(source, failed)


def _cleanup_orphan_runtime_dirs(runtime_root: Path, kind: str) -> None:
    """Remove staging copies and superseded retired trees for *kind*."""
    for prefix in (STAGE_PREFIX, RETIRED_PREFIX):
        for path in runtime_root.glob(f"{prefix}{kind}-*"):
            if not path.is_dir() or is_link_like(path):
                continue
            try:
                _discard(path)
            except OSError:
                pass
    for path in runtime_root.glob(f"{MARKER_TMP_PREFIX}*.tmp"):
        if path.is_file() and not is_link_like(path):
            replacement.remove_file(path)


def _swap_marker_path(runtime_root: Path, kind: str) -> Path:
    return runtime_root / f"{SWAP_PREFIX}{kind}.json"


def _write_swap_marker(path: Path, marker: Mapping[str, Any]) -> None:
    """Persist the swap intent so a crash cannot leave a candidate active."""
    payload = dict(marker)
    payload["schema"] = SCHEMA
    temp = path.parent / f"{MARKER_TMP_PREFIX}{payload.get('token', '')}.tmp"
    try:
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        replacement.move_replace(temp, path)
    except OSError as exc:
        try:
            temp.unlink()
        except OSError:
            pass
        raise RuntimeUpdateError(
            f"could not write the runtime update marker: {exc}",
            code="swap_failed",
        ) from exc


def _read_swap_marker(runtime_root: Path, kind: str) -> Optional[Dict[str, Any]]:
    path = _swap_marker_path(runtime_root, kind)
    if not path.exists() and not is_link_like(path):
        return None
    if is_link_like(path) or not path.is_file():
        raise RuntimeUpdateError(
            f"runtime update marker is not a safe file: {path}",
            code="swap_recovery_failed",
        )
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeUpdateError(
            f"could not read the runtime update marker: {exc}",
            code="swap_recovery_failed",
        ) from exc
    if (
        not isinstance(payload, dict)
        or payload.get("schema") != SCHEMA
        or payload.get("kind") != kind
    ):
        raise RuntimeUpdateError(
            f"runtime update marker is invalid: {path}",
            code="swap_recovery_failed",
        )
    return payload


def _try_clear_swap_marker(path: Path) -> bool:
    return replacement.remove_file(path)


def _recover_swap_marker(
    runtime_root: Path,
    kind: str,
    current: Path,
    previous: Path,
    marker: Mapping[str, Any],
) -> bool:
    """Resolve one pending runtime swap recorded by a durable marker."""
    marker_path = _swap_marker_path(runtime_root, kind)
    token = str(marker.get("token") or "")
    phase = str(marker.get("phase") or "")
    if not _SWAP_TOKEN_RE.fullmatch(token) or phase not in (
        "prepared",
        "activating",
        "committed",
    ):
        raise RuntimeUpdateError(
            f"runtime update marker has an invalid phase or token: {marker_path}",
            code="swap_recovery_failed",
        )
    stage = runtime_root / f"{STAGE_PREFIX}{kind}-{token}"
    retired = runtime_root / f"{RETIRED_PREFIX}{kind}-previous-{token}"
    failed_new = runtime_root / f"{RETIRED_PREFIX}{kind}-new-{token}"
    old_failed = runtime_root / f"{RETIRED_PREFIX}{kind}-failed-{token}"
    failed = runtime_root / f"{kind}{FAILED_SUFFIX}"

    def present(path: Path) -> bool:
        return path.exists() or is_link_like(path)

    def move(source: Path, target: Path, label: str) -> None:
        try:
            replacement.move_replace(source, target)
        except OSError as exc:
            raise RuntimeUpdateError(
                f"could not recover the {label} after an interrupted runtime "
                f"update: {exc}",
                code="swap_recovery_failed",
            ) from exc

    def discard(path: Path) -> None:
        if present(path):
            replacement.discard_tree(path)

    def identity() -> Tuple[str, bool]:
        try:
            fingerprint = runtime_identity.read_fingerprint(current)
            runtime_id = str(fingerprint.get("runtime_id") or "")
        except runtime_identity.IdentityError:
            return "", False
        report = runtime_identity.inspect_runtime(current, kind, full=False)
        return runtime_id, bool(report.verified)

    def clear_marker() -> None:
        if not _try_clear_swap_marker(marker_path):
            raise RuntimeUpdateError(
                "could not clear the runtime update marker after recovery: "
                + str(marker_path),
                code="swap_recovery_failed",
            )

    recovered = False
    if phase == "committed":
        discard(stage)
        clear_marker()
        return False

    had_current = bool(marker.get("had_current"))
    repair = bool(marker.get("repair"))
    candidate_id = str(marker.get("candidate_runtime_id") or "")
    old_current_id = str(marker.get("old_current_runtime_id") or "")

    if phase == "prepared":
        if had_current and repair:
            if not present(current) and present(failed):
                move(failed, current, "damaged current runtime")
                recovered = True
        elif had_current:
            if not present(current):
                if not present(previous):
                    raise RuntimeUpdateError(
                        "could not recover the current runtime after an interrupted "
                        "update; no previous runtime was found",
                        code="swap_recovery_failed",
                    )
                move(previous, current, "current runtime")
                recovered = True
            if not present(previous) and present(retired):
                move(retired, previous, "previous runtime")
                recovered = True
            elif present(previous) and present(retired):
                discard(retired)
        elif present(current):
            raise RuntimeUpdateError(
                "found an unexpected runtime folder during interrupt recovery; "
                "inspect it before continuing",
                code="swap_recovery_failed",
            )
        discard(stage)
        discard(failed_new)
        discard(old_failed)
        clear_marker()
        return recovered

    # phase == "activating": the candidate may already be at *current*.
    if not had_current:
        if present(current):
            runtime_id, _verified = identity()
            if not candidate_id or runtime_id != candidate_id:
                raise RuntimeUpdateError(
                    "found an unexpected runtime folder during interrupt recovery; "
                    "inspect it before continuing",
                    code="swap_recovery_failed",
                )
            try:
                _quarantine_move(current, failed)
            except OSError as exc:
                raise RuntimeUpdateError(
                    f"could not remove the uncommitted runtime after an interrupted "
                    f"update: {exc}",
                    code="swap_recovery_failed",
                ) from exc
            recovered = True
        if present(failed_new):
            try:
                _quarantine_move(failed_new, failed)
            except OSError:
                discard(failed_new)
        discard(stage)
        clear_marker()
        return recovered

    if repair:
        if present(current):
            runtime_id, verified = identity()
            if candidate_id and runtime_id == candidate_id and verified:
                if not present(failed):
                    raise RuntimeUpdateError(
                        "could not find the damaged runtime to restore after an "
                        "interrupted repair; inspect the runtime folder",
                        code="swap_recovery_failed",
                    )
                if present(failed_new):
                    discard(failed_new)
                move(current, failed_new, "uncommitted runtime")
                move(failed, current, "damaged runtime")
                recovered = True
                try:
                    _quarantine_move(failed_new, failed)
                except OSError:
                    discard(failed_new)
            else:
                if old_current_id and runtime_id and runtime_id != old_current_id:
                    raise RuntimeUpdateError(
                        "could not identify the runtime left by an interrupted "
                        "repair; inspect it before continuing",
                        code="swap_recovery_failed",
                    )
                if present(failed_new):
                    if not present(failed):
                        try:
                            _quarantine_move(failed_new, failed)
                        except OSError:
                            discard(failed_new)
                    else:
                        discard(failed_new)
        elif present(old_failed):
            move(old_failed, current, "damaged runtime")
            recovered = True
            discard(failed_new)
        elif present(failed):
            move(failed, current, "damaged runtime")
            recovered = True
            if present(failed_new):
                try:
                    _quarantine_move(failed_new, failed)
                except OSError:
                    discard(failed_new)
        else:
            raise RuntimeUpdateError(
                "could not recover the damaged runtime after an interrupted repair; "
                "inspect the runtime folder",
                code="swap_recovery_failed",
            )
        discard(stage)
        discard(old_failed)
        clear_marker()
        return recovered

    if present(current):
        runtime_id, _verified = identity()
        if candidate_id and runtime_id == candidate_id:
            if not present(previous):
                raise RuntimeUpdateError(
                    "could not find the previous runtime to restore after an "
                    "interrupted update",
                    code="swap_recovery_failed",
                )
            if present(failed_new):
                discard(failed_new)
            move(current, failed_new, "uncommitted runtime")
            move(previous, current, "current runtime")
            recovered = True
        elif old_current_id and runtime_id == old_current_id:
            pass
        else:
            raise RuntimeUpdateError(
                "could not identify the runtime left by an interrupted update; "
                "inspect it before continuing",
                code="swap_recovery_failed",
            )
    else:
        if not present(previous):
            raise RuntimeUpdateError(
                "could not find the previous runtime to restore after an "
                "interrupted update",
                code="swap_recovery_failed",
            )
        move(previous, current, "current runtime")
        recovered = True
    if present(retired):
        if not present(previous):
            move(retired, previous, "previous runtime")
        else:
            discard(retired)
    if present(failed_new):
        try:
            _quarantine_move(failed_new, failed)
        except OSError:
            discard(failed_new)
    discard(stage)
    clear_marker()
    return recovered


def _recover_interrupted_runtime(
    runtime_root: Path,
    kind: str,
    current: Path,
    previous: Path,
    *,
    recover_current: bool,
) -> bool:
    """Recover directory moves left by a stopped update or rollback."""
    if not runtime_root.is_dir() or is_link_like(runtime_root):
        return False
    marker = _read_swap_marker(runtime_root, kind)
    if marker is not None:
        recovered = _recover_swap_marker(
            runtime_root, kind, current, previous, marker
        )
        _cleanup_orphan_runtime_dirs(runtime_root, kind)
        return recovered
    recovered = False
    if recover_current:
        try:
            recovered = replacement.recover_backup(current, previous) or recovered
        except replacement.ReplacementError as exc:
            raise RuntimeUpdateError(
                "could not recover the previous runtime after an interrupted "
                f"update: {exc}",
                code="swap_failed",
            ) from exc
    retired = sorted(
        (
            path
            for path in runtime_root.glob(f"{RETIRED_PREFIX}{kind}-previous-*")
            if path.is_dir() and not is_link_like(path)
        ),
        key=lambda path: path.stat().st_mtime_ns,
        reverse=True,
    )
    if (
        not previous.exists()
        and not is_link_like(previous)
        and current.exists()
        and retired
    ):
        try:
            replacement.move_replace(retired[0], previous)
            recovered = True
            retired = retired[1:]
        except OSError:
            pass
    for stage in runtime_root.glob(f"{STAGE_PREFIX}{kind}-*"):
        if stage.is_dir() and not is_link_like(stage):
            try:
                _discard(stage)
            except OSError:
                pass
    if current.exists() and not is_link_like(current):
        for extra in retired:
            try:
                _discard(extra)
            except OSError:
                pass
        for pattern in (
            f"{RETIRED_PREFIX}{kind}-new-*",
            f"{RETIRED_PREFIX}{kind}-failed-*",
        ):
            for extra in runtime_root.glob(pattern):
                if extra.is_dir() and not is_link_like(extra):
                    try:
                        _discard(extra)
                    except OSError:
                        pass
    return recovered


def _install_locked(
    root: Path,
    kind: str,
    candidate: Path,
    plan: Mapping[str, Any],
    *,
    health_checker: Optional[Callable[[Path], Any]],
    health_timeout: float,
) -> Dict[str, Any]:
    paths = _check_runtime_paths(root, kind)
    runtime_root = paths["runtime_root"]
    current = paths["current"]
    previous = paths["previous"]
    failed = paths["failed"]
    fingerprint = dict(plan["candidate_fingerprint"])
    token = uuid.uuid4().hex
    stage = runtime_root / f"{STAGE_PREFIX}{kind}-{token}"
    retired = runtime_root / f"{RETIRED_PREFIX}{kind}-previous-{token}"
    if is_link_like(stage) or stage.exists():
        raise RuntimeUpdateError(
            "staging path already exists", code="stage_failed"
        )
    runtime_root.mkdir(parents=True, exist_ok=True)
    had_current = current.exists()
    repair = bool(plan.get("repair"))
    marker_path = _swap_marker_path(runtime_root, kind)
    marker: Dict[str, Any] = {
        "kind": kind,
        "token": token,
        "phase": "prepared",
        "had_current": bool(had_current),
        "repair": repair,
        "candidate_runtime_id": str(fingerprint.get("runtime_id") or ""),
        "old_current_runtime_id": str(
            (plan.get("current") or {}).get("runtime_id") or ""
        ),
    }
    changed = False
    retired_used = False
    current_moved = False
    previous_moved = False
    disposition = "none"
    cleanup_warning = ""

    try:
        try:
            shutil.copytree(candidate, stage, symlinks=True)
        except (OSError, shutil.Error) as exc:
            _cleanup_stage(stage)
            raise RuntimeUpdateError(
                f"could not stage the candidate runtime: {exc}",
                code="stage_failed",
            ) from exc

        staged = runtime_identity.inspect_runtime(stage, kind, full=True)
        if not staged.verified:
            _cleanup_stage(stage)
            raise RuntimeUpdateError(
                "staged runtime failed verification: "
                + (staged.error or "tree or binary mismatch"),
                code="candidate_unverified",
            )
        try:
            _run_health(
                stage,
                fingerprint,
                health_checker=health_checker,
                timeout=health_timeout,
            )
        except RuntimeUpdateError as exc:
            _cleanup_stage(stage)
            raise RuntimeUpdateError(
                f"staged runtime health check failed: {exc}",
                code="health_check_failed",
            ) from exc

        _write_swap_marker(marker_path, marker)

        # First swap: move the current tree aside.  A valid current becomes the
        # one retained previous generation; an invalid current is quarantined.
        if had_current:
            if repair:
                try:
                    _quarantine_move(current, failed)
                except OSError as exc:
                    _try_clear_swap_marker(marker_path)
                    _cleanup_stage(stage)
                    raise RuntimeUpdateError(
                        f"could not quarantine the damaged runtime: {exc}",
                        code="swap_failed",
                    ) from exc
                current_moved = True
                disposition = "failed"
            else:
                if previous.exists():
                    try:
                        replacement.move_replace(previous, retired)
                    except OSError as exc:
                        _try_clear_swap_marker(marker_path)
                        _cleanup_stage(stage)
                        raise RuntimeUpdateError(
                            f"could not rotate the previous runtime: {exc}",
                            code="swap_failed",
                        ) from exc
                    retired_used = True
                try:
                    replacement.move_replace(current, previous)
                except OSError as exc:
                    if retired_used and not previous.exists():
                        try:
                            replacement.move_replace(retired, previous)
                            retired_used = False
                        except OSError:
                            pass
                    _try_clear_swap_marker(marker_path)
                    _cleanup_stage(stage)
                    raise RuntimeUpdateError(
                        f"could not move the current runtime aside: {exc}",
                        code="swap_failed",
                    ) from exc
                current_moved = True
                previous_moved = True
                disposition = "previous"
        marker["phase"] = "activating"
        _write_swap_marker(marker_path, marker)
        try:
            replacement.move_replace(stage, current)
        except OSError as exc:
            # Restore the exact pre-install state before reporting the error.
            restore_error = ""
            if current_moved:
                if previous_moved and previous.exists() and not current.exists():
                    try:
                        replacement.move_replace(previous, current)
                        previous_moved = False
                    except OSError as restore_exc:
                        restore_error = str(restore_exc)
                elif repair and failed.exists() and not current.exists():
                    try:
                        replacement.move_replace(failed, current)
                        current_moved = False
                    except OSError as restore_exc:
                        restore_error = str(restore_exc)
            if retired_used and previous.exists():
                try:
                    _discard(previous)
                    replacement.move_replace(retired, previous)
                    retired_used = False
                except OSError as restore_exc:
                    restore_error = restore_error or str(restore_exc)
            if not restore_error:
                _try_clear_swap_marker(marker_path)
            _cleanup_stage(stage)
            message = f"could not activate the staged runtime: {exc}"
            if restore_error:
                message += (
                    f"; restore error: {restore_error}. The update marker was kept "
                    f"for recovery; inspect {runtime_root}."
                )
            raise RuntimeUpdateError(message, code="swap_failed") from exc
        changed = True

        # Verify and health-check the final path while the previous tree is
        # still intact.  A failure swaps the old tree back.
        try:
            final = runtime_identity.inspect_runtime(current, kind, full=True)
            if not final.verified:
                raise RuntimeUpdateError(
                    "installed runtime failed verification: "
                    + (final.error or "tree or binary mismatch"),
                    code="candidate_unverified",
                )
            _run_health(
                current,
                fingerprint,
                health_checker=health_checker,
                timeout=health_timeout,
            )
            _refresh_manifest_runtime_entries(root)
        except RuntimeUpdateError as active_exc:
            failed_new = runtime_root / f"{RETIRED_PREFIX}{kind}-new-{token}"
            restore_error = ""
            restored = False
            try:
                if current.exists() or is_link_like(current):
                    replacement.move_replace(current, failed_new)
                if previous_moved and previous.exists() and not is_link_like(previous):
                    replacement.move_replace(previous, current)
                    restored = True
                elif repair and failed.exists() and not is_link_like(failed):
                    old_failed = runtime_root / f"{RETIRED_PREFIX}{kind}-failed-{token}"
                    replacement.move_replace(failed, old_failed)
                    replacement.move_replace(failed_new, failed)
                    replacement.move_replace(old_failed, current)
                    restored = True
                    current_moved = False
            except OSError as exc:
                restore_error = str(exc)
            if restored:
                if retired_used and not previous.exists():
                    try:
                        replacement.move_replace(retired, previous)
                        retired_used = False
                    except OSError:
                        pass
            if failed_new.exists():
                try:
                    _quarantine_move(failed_new, failed)
                except OSError:
                    pass
            if not restore_error:
                _try_clear_swap_marker(marker_path)
            if restore_error:
                raise RuntimeUpdateError(
                    "installed runtime failed its final check and automatic "
                    f"rollback also failed: {active_exc}; restore error: "
                    f"{restore_error}. Check {previous} and {failed}.",
                    code=active_exc.code,
                ) from active_exc
            if previous_moved or repair:
                raise RuntimeUpdateError(
                    f"installed runtime failed its final check and was rolled back: {active_exc}",
                    code=active_exc.code,
                ) from active_exc
            raise RuntimeUpdateError(
                f"installed runtime failed its final check and was removed: {active_exc}",
                code=active_exc.code,
            ) from active_exc

        # Success: mark the swap committed before removing the marker.
        marker["phase"] = "committed"
        _write_swap_marker(marker_path, marker)
        if not _try_clear_swap_marker(marker_path):
            cleanup_warning = (
                f"runtime update marker could not be removed: {marker_path}"
            )
        _cleanup_orphan_runtime_dirs(runtime_root, kind)
        if retired_used and retired.exists():
            try:
                _discard(retired)
                retired_used = False
            except OSError as exc:
                if not cleanup_warning:
                    cleanup_warning = (
                        f"older previous runtime could not be removed: {exc}"
                    )
        final_report = runtime_identity.inspect_runtime(current, kind, full=True)
        previous_report = runtime_identity.inspect_runtime(previous, kind, full=True)
        return {
            "ok": True,
            "schema": SCHEMA,
            "changed": True,
            "noop": False,
            "repair": repair,
            "root": str(root),
            "kind": kind,
            "previous_runtime_id": (
                previous_report.runtime_id if previous_report.verified else ""
            ),
            "previous_version": previous_report.version if previous_report.verified else "",
            "current_runtime_id": final_report.runtime_id,
            "current_version": final_report.version,
            "old_runtime_disposition": disposition,
            "failed_present": failed.exists(),
            "rollback_available": bool(previous_report.verified),
            "cleanup_warning": cleanup_warning,
            "plan": {
                "decision": plan.get("decision"),
                "candidate_runtime_id": fingerprint.get("runtime_id", ""),
            },
            "current": final_report.as_dict(),
            "previous": previous_report.as_dict(),
        }
    finally:
        if stage.exists() or is_link_like(stage):
            _cleanup_stage(stage)
        if not changed and retired_used and retired.exists() and not previous.exists():
            try:
                replacement.move_replace(retired, previous)
            except OSError:
                pass


def install_runtime_tree(
    root: Optional[Path],
    kind: str,
    candidate_tree: Path,
    *,
    workspace: Optional[Path] = None,
    allow_downgrade: bool = False,
    allow_prerelease: bool = False,
    health_checker: Optional[Callable[[Path], Any]] = None,
    health_timeout: float = HEALTH_TIMEOUT_SECONDS,
    free_bytes: Optional[int] = None,
    active_server: Optional[bool] = None,
    server_checker: Optional[Callable[[Path], bool]] = None,
    platform: Optional[str] = None,
    _easy_lock_already_held: bool = False,
) -> Dict[str, Any]:
    """Verify, stage and transactionally replace one runtime tree."""
    resolved = _resolve_root(root, workspace)
    name = _check_kind(kind)
    candidate = Path(candidate_tree).expanduser()

    # Dry plan first so a blocked candidate creates no lock sidecar.
    plan = plan_runtime_update(
        resolved,
        name,
        candidate,
        allow_downgrade=allow_downgrade,
        allow_prerelease=allow_prerelease,
        check_lock=False,
        platform=platform,
        free_bytes=free_bytes,
        active_server=active_server,
        server_checker=server_checker,
        health_checker=health_checker,
        health_timeout=health_timeout,
    )
    if not plan["allowed"]:
        raise RuntimeUpdateError(
            "runtime update is blocked: " + plan["reasons_summary"],
            code=(plan["blocked_codes"][0] if plan["blocked_codes"] else "blocked"),
            report=plan,
        )
    pending_swap = False
    if (resolved / "runtime").is_dir():
        pending_swap = (
            _read_swap_marker(resolved / "runtime", name) is not None
        )
    if plan["noop"] and not pending_swap:
        return {
            "ok": True,
            "schema": SCHEMA,
            "changed": False,
            "noop": True,
            "repair": False,
            "root": str(resolved),
            "kind": name,
            "message": "runtime is already at this identity",
            "current": plan["current"],
            "rollback_available": bool(
                runtime_status(resolved, kind=name)["runtimes"][name][
                    "rollback_available"
                ]
            ),
            "plan": {"decision": "noop", "exit_code": 0},
        }

    try:
        with _runtime_update_locks(
            resolved, easy_lock=not _easy_lock_already_held
        ):
            journal = _journal_state(resolved)
            if journal["journal_present"]:
                raise RuntimeUpdateError(
                    "an unresolved install transaction exists for this app folder",
                    code="unresolved_transaction",
                )
            recovery_paths = _check_runtime_paths(resolved, name)
            _recover_interrupted_runtime(
                recovery_paths["runtime_root"],
                name,
                recovery_paths["current"],
                recovery_paths["previous"],
                recover_current=True,
            )
            plan = plan_runtime_update(
                resolved,
                name,
                candidate,
                allow_downgrade=allow_downgrade,
                allow_prerelease=allow_prerelease,
                check_lock=False,
                platform=platform,
                free_bytes=free_bytes,
                active_server=active_server,
                server_checker=server_checker,
                health_checker=health_checker,
                health_timeout=health_timeout,
            )
            if not plan["allowed"]:
                raise RuntimeUpdateError(
                    "runtime update is blocked: " + plan["reasons_summary"],
                    code=(plan["blocked_codes"][0] if plan["blocked_codes"] else "blocked"),
                    report=plan,
                )
            if plan["noop"]:
                return {
                    "ok": True,
                    "schema": SCHEMA,
                    "changed": False,
                    "noop": True,
                    "repair": False,
                    "root": str(resolved),
                    "kind": name,
                    "message": "runtime is already at this identity",
                    "current": plan["current"],
                    "rollback_available": bool(
                        runtime_status(resolved, kind=name)["runtimes"][name][
                            "rollback_available"
                        ]
                    ),
                    "plan": {"decision": "noop", "exit_code": 0},
                }
            return _install_locked(
                resolved,
                name,
                candidate,
                plan,
                health_checker=health_checker,
                health_timeout=health_timeout,
            )
    except install_transaction.InstallBusy as exc:
        raise RuntimeUpdateError(
            f"another install or runtime transaction is running: {exc}",
            code="install_busy",
        ) from exc
    except install_transaction.InstallError as exc:
        raise RuntimeUpdateError(str(exc), code="install_lock_failed") from exc


# ---------------------------------------------------------------------------
# Verified runtime downloads
# ---------------------------------------------------------------------------
def _required_sha256(value: Any) -> str:
    text = str(value or "").strip().lower()
    if not text:
        raise RuntimeUpdateError(
            "a SHA-256 checksum is required to download a runtime",
            code="invalid_sha256",
        )
    if len(text) != 64 or any(ch not in "0123456789abcdef" for ch in text):
        raise RuntimeUpdateError(
            "the runtime download SHA-256 must be 64 lowercase hex characters",
            code="invalid_sha256",
        )
    return text


def _public_download_url(value: Any) -> str:
    url = str(value or "").strip()
    try:
        parts = urlsplit(url)
    except ValueError as exc:
        raise RuntimeUpdateError(
            f"the runtime download URL is not valid: {exc}", code="invalid_url"
        ) from exc
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        raise RuntimeUpdateError(
            "the runtime download URL must use http or https", code="invalid_url"
        )
    host = parts.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    try:
        port_number = parts.port
    except ValueError as exc:
        raise RuntimeUpdateError(
            f"the runtime download URL has an invalid port: {exc}",
            code="invalid_url",
        ) from exc
    port = f":{port_number}" if port_number is not None else ""
    return parts._replace(netloc=host + port).geturl()


def _archive_name(value: Any, url: str) -> str:
    if value is not None and str(value).strip():
        raw = str(value).strip()
        if "/" in raw or "\\" in raw or "\x00" in raw:
            raise RuntimeUpdateError(
                "the runtime archive name must be a plain file name",
                code="invalid_archive",
            )
        name = raw
    else:
        try:
            path = urlsplit(url).path
        except ValueError:
            path = ""
        name = PurePosixPath(path).name
    if not name or "\x00" in name:
        raise RuntimeUpdateError(
            "the runtime download URL has no archive file name; pass archive_name",
            code="invalid_archive",
        )
    if not name.lower().endswith(ARCHIVE_SUFFIXES):
        raise RuntimeUpdateError(
            "runtime archives must be .zip, .tar.gz or .tgz files",
            code="invalid_archive",
        )
    return name


def _validate_candidate_links(root: Path) -> None:
    try:
        resolved_root = root.resolve()
    except OSError as exc:
        raise RuntimeUpdateError(
            f"could not resolve the extracted runtime: {exc}", code="extract_failed"
        ) from exc
    for current, dirnames, filenames in os.walk(str(root), followlinks=False):
        current_path = Path(current)
        for name in list(dirnames) + list(filenames):
            path = current_path / name
            if not is_link_like(path) and not path.is_symlink():
                continue
            try:
                target = path.resolve(strict=True)
                target.relative_to(resolved_root)
            except (OSError, RuntimeError, ValueError) as exc:
                raise RuntimeUpdateError(
                    f"runtime archive link leaves the runtime tree: {path.name}",
                    code="extract_failed",
                ) from exc


def _locate_download_binary(
    root: Path, kind: str, binary_path: Optional[str]
) -> str:
    if binary_path is not None and str(binary_path).strip():
        text = str(binary_path).strip().replace("\\", "/")
        relative = PurePosixPath(text)
        if (
            relative.is_absolute()
            or not relative.parts
            or any(part in ("", ".", "..") for part in relative.parts)
            or str(relative) != text
        ):
            raise RuntimeUpdateError(
                "binary_path must be a safe relative path", code="invalid_binary"
            )
        candidate = root.joinpath(*relative.parts)
        if not candidate.is_file():
            raise RuntimeUpdateError(
                f"the runtime binary was not found: {text}", code="binary_missing"
            )
        return text
    names = (
        ("python.exe", "bin/python3", "bin/python", "python3")
        if kind == "python"
        else ("llama-server.exe", "llama-server")
    )
    for name in names:
        candidate = root.joinpath(*name.split("/"))
        if candidate.is_file():
            return name
    for name in names:
        matches = sorted(path for path in root.rglob(name) if path.is_file())
        if matches:
            return matches[0].relative_to(root).as_posix()
    raise RuntimeUpdateError(
        f"the {kind} runtime archive contains no expected binary",
        code="binary_missing",
    )


def download_runtime_candidate(
    kind: str,
    url: str,
    destination: Path,
    expected_sha256: str,
    *,
    version: str,
    platform: Optional[str] = None,
    capabilities: Optional[Mapping[str, Any]] = None,
    binary_path: Optional[str] = None,
    source_release: str = "",
    source_asset: str = "",
    archive_name: Optional[str] = None,
    timeout: float = 120.0,
    progress: Optional[Callable[[int, Optional[int]], None]] = None,
    downloader: Optional[Callable[..., Any]] = None,
    apply: bool = False,
    root: Optional[Path] = None,
    workspace: Optional[Path] = None,
    allow_downgrade: bool = False,
    allow_prerelease: bool = False,
    health_checker: Optional[Callable[[Path], Any]] = None,
    health_timeout: float = HEALTH_TIMEOUT_SECONDS,
    server_checker: Optional[Callable[[Path], bool]] = None,
    active_server: Optional[bool] = None,
    free_bytes: Optional[int] = None,
) -> Dict[str, Any]:
    """Download, verify, extract and optionally install a runtime archive.

    The SHA-256 is mandatory.  The archive is extracted with the shared safe
    extractor, a version-2 fingerprint is recorded and verified, and the
    candidate is moved to *destination*.  With ``apply=True`` the candidate is
    passed to :func:`install_runtime_tree`; the downloaded candidate is kept if
    the install is blocked or fails.  Authentication failures, empty checksums,
    unsafe archive members and missing binaries fail closed without creating
    *destination*.
    """
    name = _check_kind(kind)
    expected = _required_sha256(expected_sha256)
    public_url = _public_download_url(url)
    archive_file_name = _archive_name(archive_name, public_url)
    version_text = str(version or "").strip()
    if not version_text:
        raise RuntimeUpdateError(
            "a runtime version label is required", code="invalid_version"
        )
    resolved_root: Optional[Path] = None
    if apply:
        resolved_root = _resolve_root(root, workspace)
    destination = Path(destination).expanduser()
    if is_link_like(destination):
        raise RuntimeUpdateError(
            "the runtime candidate destination must not be a symbolic link",
            code="path_unsafe",
        )
    if destination.exists():
        if destination.is_dir():
            try:
                if any(destination.iterdir()):
                    raise RuntimeUpdateError(
                        f"the runtime candidate destination is not empty: {destination}",
                        code="candidate_exists",
                    )
            except OSError as exc:
                raise RuntimeUpdateError(
                    f"could not inspect the runtime candidate destination: {exc}",
                    code="candidate_exists",
                ) from exc
        else:
            raise RuntimeUpdateError(
                f"the runtime candidate destination is not a folder: {destination}",
                code="candidate_exists",
            )
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RuntimeUpdateError(
            f"could not create the runtime candidate folder: {exc}",
            code="save_failed",
        ) from exc
    try:
        stage = Path(
            tempfile.mkdtemp(
                prefix=f".runtime-download-{name}-",
                dir=str(destination.parent),
            )
        )
    except OSError as exc:
        raise RuntimeUpdateError(
            f"could not create the runtime download folder: {exc}",
            code="download_failed",
        ) from exc
    stage = Path(stage)
    archive = stage / archive_file_name
    extracted = stage / "extracted"
    try:
        try:
            if downloader is None:
                download_asset(
                    public_url,
                    archive,
                    expected,
                    timeout=timeout,
                    progress=progress,
                    user_agent=f"offgrid-runtime/{__version__}",
                )
            else:
                downloader(
                    public_url,
                    archive,
                    expected,
                    timeout=timeout,
                    progress=progress,
                )
        except DownloadError as exc:
            code = (
                "checksum_failed"
                if "SHA-256" in str(exc) or "checksum" in str(exc).lower()
                else "download_failed"
            )
            raise RuntimeUpdateError(str(exc), code=code) from exc
        except RuntimeUpdateError:
            raise
        except Exception as exc:  # noqa: BLE001 - a downloader error is a failed download
            raise RuntimeUpdateError(
                f"the runtime download failed: {exc}", code="download_failed"
            ) from exc
        if is_link_like(archive) or not archive.is_file():
            raise RuntimeUpdateError(
                "the runtime download did not produce a regular archive",
                code="download_failed",
            )
        try:
            actual = runtime_identity.sha256_file(archive)
        except runtime_identity.IdentityError as exc:
            raise RuntimeUpdateError(
                f"could not check the runtime archive: {exc}",
                code="checksum_failed",
            ) from exc
        if actual != expected:
            raise RuntimeUpdateError(
                f"runtime archive SHA-256 mismatch: expected {expected}, got {actual}",
                code="checksum_failed",
            )

        from . import fullbundle

        try:
            fullbundle.extract(archive, extracted)
        except RuntimeUpdateError:
            raise
        except SystemExit as exc:
            raise RuntimeUpdateError(
                f"runtime archive could not be extracted safely: {exc}",
                code="extract_failed",
            ) from exc
        except Exception as exc:  # noqa: BLE001 - zip/tar/OS errors are extraction failures
            raise RuntimeUpdateError(
                f"runtime archive could not be extracted safely: {exc}",
                code="extract_failed",
            ) from exc
        if not extracted.is_dir() or is_link_like(extracted):
            raise RuntimeUpdateError(
                "the runtime archive did not produce a folder", code="extract_failed"
            )
        candidate_root = extracted
        try:
            entries = sorted(extracted.iterdir(), key=lambda item: item.name)
        except OSError as exc:
            raise RuntimeUpdateError(
                f"could not inspect the extracted runtime: {exc}",
                code="extract_failed",
            ) from exc
        if name == "python" and (extracted / "python").is_dir() and not is_link_like(
            extracted / "python"
        ):
            candidate_root = extracted / "python"
        elif len(entries) == 1 and entries[0].is_dir() and not is_link_like(entries[0]):
            candidate_root = entries[0]
        _validate_candidate_links(candidate_root)
        binary_rel = _locate_download_binary(candidate_root, name, binary_path)
        try:
            binary_file = candidate_root.joinpath(*PurePosixPath(binary_rel).parts)
            if binary_file.is_file():
                binary_file.chmod(binary_file.stat().st_mode | 0o111)
        except OSError:
            pass
        try:
            fingerprint = runtime_identity.build_fingerprint(
                candidate_root,
                kind=name,
                platform=str(platform or _platform_key()),
                version=version_text,
                binary=binary_rel,
                source_release=str(source_release or ""),
                source_asset=str(source_asset or archive_file_name),
                archive_sha256=expected,
                capabilities=capabilities,
            )
            runtime_identity.write_fingerprint(candidate_root, fingerprint)
        except runtime_identity.IdentityError as exc:
            raise RuntimeUpdateError(
                f"the downloaded {name} runtime is not a valid candidate: {exc}",
                code="invalid_candidate",
            ) from exc
        verified = runtime_identity.inspect_runtime(candidate_root, name, full=True)
        if not verified.verified:
            raise RuntimeUpdateError(
                "the downloaded runtime failed verification: "
                + (verified.error or "tree or binary mismatch"),
                code="candidate_unverified",
            )
        if is_link_like(destination):
            raise RuntimeUpdateError(
                "the runtime candidate destination must not be a symbolic link",
                code="path_unsafe",
            )
        if destination.exists():
            if not destination.is_dir():
                raise RuntimeUpdateError(
                    f"the runtime candidate destination is not a folder: {destination}",
                    code="candidate_exists",
                )
            try:
                if any(destination.iterdir()):
                    raise RuntimeUpdateError(
                        f"the runtime candidate destination is not empty: {destination}",
                        code="candidate_exists",
                    )
                destination.rmdir()
            except RuntimeUpdateError:
                raise
            except OSError as exc:
                raise RuntimeUpdateError(
                    f"could not prepare the runtime candidate destination: {exc}",
                    code="candidate_exists",
                ) from exc
        try:
            replacement.move_replace(candidate_root, destination)
        except OSError as exc:
            raise RuntimeUpdateError(
                f"could not save the runtime candidate: {exc}", code="save_failed"
            ) from exc
        result: Dict[str, Any] = {
            "ok": True,
            "schema": DOWNLOAD_SCHEMA,
            "kind": name,
            "url": public_url,
            "sha256": expected,
            "archive": archive_file_name,
            "candidate": str(destination),
            "version": fingerprint["version"],
            "platform": fingerprint["platform"],
            "fingerprint": fingerprint,
            "verified": True,
            "installed": False,
            "applied": False,
            "install": None,
        }
    finally:
        replacement.discard_tree(stage)

    if apply and resolved_root is not None:
        try:
            installed = install_runtime_tree(
                resolved_root,
                name,
                destination,
                workspace=workspace,
                allow_downgrade=allow_downgrade,
                allow_prerelease=allow_prerelease,
                health_checker=health_checker,
                health_timeout=health_timeout,
                free_bytes=free_bytes,
                active_server=active_server,
                server_checker=server_checker,
                platform=platform,
            )
        except RuntimeUpdateError as exc:
            report = dict(exc.report)
            report["download"] = result
            raise RuntimeUpdateError(str(exc), code=exc.code, report=report) from exc
        result["install"] = installed
        result["installed"] = True
        result["applied"] = bool(installed.get("changed"))
    return result


# ---------------------------------------------------------------------------
# Rollback
# ---------------------------------------------------------------------------
def rollback_runtime(
    root: Optional[Path] = None,
    kind: str = "llama",
    *,
    workspace: Optional[Path] = None,
    health_checker: Optional[Callable[[Path], Any]] = None,
    health_timeout: float = HEALTH_TIMEOUT_SECONDS,
    active_server: Optional[bool] = None,
    server_checker: Optional[Callable[[Path], bool]] = None,
    platform: Optional[str] = None,
    _easy_lock_already_held: bool = False,
) -> Dict[str, Any]:
    """Restore the one retained previous runtime after full verification."""
    resolved = _resolve_root(root, workspace)
    name = _check_kind(kind)
    expected_platform = str(platform or _platform_key())

    server_busy = active_server is True
    if not server_busy and server_checker is not None:
        try:
            server_busy = bool(server_checker(resolved))
        except Exception as exc:  # noqa: BLE001 - an unknown checker must block
            raise RuntimeUpdateError(
                "could not check for an active server: " + str(exc)[:160],
                code="active_server",
            ) from exc
    if server_busy:
        raise RuntimeUpdateError(
            "an active Studio, phone or model server is using this app folder",
            code="active_server",
        )

    try:
        with _runtime_update_locks(
            resolved, easy_lock=not _easy_lock_already_held
        ):
            journal = _journal_state(resolved)
            if journal["journal_present"]:
                raise RuntimeUpdateError(
                    "an unresolved install transaction exists for this app folder",
                    code="unresolved_transaction",
                )
            recovery_paths = _check_runtime_paths(resolved, name)
            _recover_interrupted_runtime(
                recovery_paths["runtime_root"],
                name,
                recovery_paths["current"],
                recovery_paths["previous"],
                recover_current=False,
            )
            paths = _check_runtime_paths(resolved, name)
            runtime_root = paths["runtime_root"]
            current = paths["current"]
            previous = paths["previous"]
            failed = paths["failed"]
            if not previous.is_dir() or is_link_like(previous):
                raise RuntimeUpdateError(
                    f"no previous {name} runtime is available. Reinstall a verified "
                    "runtime pack instead; OffGrid will not guess a replacement.",
                    code="no_previous",
                )
            try:
                prev_fingerprint = runtime_identity.read_fingerprint(previous)
            except runtime_identity.IdentityError as exc:
                raise RuntimeUpdateError(
                    f"previous {name} runtime has no valid fingerprint ({exc}). "
                    "Reinstall a verified runtime pack instead.",
                    code="invalid_previous",
                ) from exc
            if prev_fingerprint.get("kind") != name:
                raise RuntimeUpdateError(
                    f"previous runtime kind is {prev_fingerprint.get('kind')!r}, "
                    f"not {name!r}",
                    code="invalid_previous",
                )
            prev_report = runtime_identity.inspect_runtime(previous, name, full=True)
            if not prev_report.verified:
                raise RuntimeUpdateError(
                    f"previous {name} runtime failed verification: "
                    + (prev_report.error or "tree or binary mismatch")
                    + ". Reinstall a verified runtime pack instead.",
                    code="invalid_previous",
                )
            if prev_fingerprint.get("platform") != expected_platform:
                raise RuntimeUpdateError(
                    f"previous {name} runtime platform "
                    f"{prev_fingerprint.get('platform')!r} does not match "
                    f"{expected_platform!r}; refusing to restore it.",
                    code="platform_mismatch",
                )
            try:
                _run_health(
                    previous,
                    prev_fingerprint,
                    health_checker=health_checker,
                    timeout=health_timeout,
                )
            except RuntimeUpdateError as exc:
                raise RuntimeUpdateError(
                    f"previous {name} runtime failed its health check: {exc}",
                    code="health_check_failed",
                ) from exc

            current_before = runtime_identity.inspect_runtime(
                current, name, full=True
            )
            had_current = current.exists()
            token = uuid.uuid4().hex
            failed_target = runtime_root / f"{RETIRED_PREFIX}{name}-rollback-{token}"
            moved_current = False
            moved_previous = False
            try:
                if had_current:
                    try:
                        _quarantine_move(current, failed)
                    except OSError as exc:
                        raise RuntimeUpdateError(
                            f"could not preserve the current runtime for diagnosis: {exc}",
                            code="swap_failed",
                        ) from exc
                    moved_current = True
                try:
                    replacement.move_replace(previous, current)
                    moved_previous = True
                except OSError as exc:
                    restore_note = ""
                    if moved_current and failed.exists() and not current.exists():
                        try:
                            replacement.move_replace(failed, current)
                            moved_current = False
                        except OSError as restore_exc:
                            restore_note = (
                                f"; the current runtime is still at {failed}: "
                                f"{restore_exc}"
                            )
                    raise RuntimeUpdateError(
                        f"could not restore the previous runtime: {exc}{restore_note}",
                        code="swap_failed",
                    ) from exc

                # Verify the restored path before calling the rollback done.
                try:
                    final = runtime_identity.inspect_runtime(current, name, full=True)
                    if not final.verified:
                        raise RuntimeUpdateError(
                            "restored runtime failed verification: "
                            + (final.error or "tree or binary mismatch"),
                            code="invalid_previous",
                        )
                    _run_health(
                        current,
                        prev_fingerprint,
                        health_checker=health_checker,
                        timeout=health_timeout,
                    )
                    _refresh_manifest_runtime_entries(resolved)
                except RuntimeUpdateError as active_exc:
                    # Put the pre-rollback current back in place and return the
                    # previous tree to its retained slot so rollback can be
                    # retried after the cause is fixed.
                    restore_error = ""
                    try:
                        if moved_previous and current.exists():
                            replacement.move_replace(current, failed_target)
                        if moved_current and failed.exists() and not current.exists():
                            replacement.move_replace(failed, current)
                            moved_current = False
                        if failed_target.exists():
                            if previous.exists():
                                _discard(previous)
                            replacement.move_replace(failed_target, previous)
                    except OSError as exc:
                        restore_error = str(exc)
                    if restore_error:
                        raise RuntimeUpdateError(
                            "restored runtime failed its final check and automatic "
                            f"restore failed: {active_exc}; restore error: "
                            f"{restore_error}. Check {failed_target} and {failed}.",
                            code=active_exc.code,
                        ) from active_exc
                    raise RuntimeUpdateError(
                        f"restored runtime failed its final check; previous tree was "
                        f"put back: {active_exc}",
                        code=active_exc.code,
                    ) from active_exc

                _cleanup_orphan_runtime_dirs(runtime_root, name)
                final_report = runtime_identity.inspect_runtime(
                    current, name, full=True
                )
                return {
                    "ok": True,
                    "schema": SCHEMA,
                    "changed": True,
                    "rolled_back": True,
                    "root": str(resolved),
                    "kind": name,
                    "restored_runtime_id": final_report.runtime_id,
                    "restored_version": final_report.version,
                    "replaced_runtime_id": (
                        current_before.runtime_id if current_before.verified else ""
                    ),
                    "replaced_was_verified": bool(current_before.verified),
                    "failed_copy": str(failed) if failed.exists() else "",
                    "failed_present": failed.exists(),
                    "rollback_available": False,
                    "current": final_report.as_dict(),
                }
            finally:
                # A handled swap removes failed_target; after an unexpected
                # swap error, keep it in the previous slot for a later retry.
                if failed_target.exists() and not previous.exists():
                    try:
                        replacement.move_replace(failed_target, previous)
                    except OSError:
                        pass
    except install_transaction.InstallBusy as exc:
        raise RuntimeUpdateError(
            f"another install or runtime transaction is running: {exc}",
            code="install_busy",
        ) from exc
    except install_transaction.InstallError as exc:
        raise RuntimeUpdateError(str(exc), code="install_lock_failed") from exc


# ---------------------------------------------------------------------------
# Combined app and runtime update
# ---------------------------------------------------------------------------
def _same_model_entry(first: Mapping[str, Any], second: Mapping[str, Any]) -> bool:
    return (
        str(first.get("path") or "") == str(second.get("path") or "")
        and int(first.get("size") or -1) == int(second.get("size") or -2)
        and str(first.get("sha256") or "") == str(second.get("sha256") or "")
    )


def plan_combined_update(
    root: Optional[Path] = None,
    app_candidate: Optional[Path] = None,
    *,
    runtimes: Optional[Mapping[str, Path]] = None,
    workspace: Optional[Path] = None,
    allow_downgrade: bool = False,
    allow_prerelease: bool = False,
    platform: Optional[str] = None,
    free_bytes: Optional[int] = None,
    active_server: Optional[bool] = None,
    server_checker: Optional[Callable[[Path], bool]] = None,
    check_lock: bool = True,
) -> Dict[str, Any]:
    """Return a read-only allow/block decision for one combined update.

    The app candidate must be a complete verified bundle directory and the
    destination must be an existing managed install.  Models and
    ``config.json`` are never changed by a combined update.  Runtime candidates
    use the same planner as :func:`plan_runtime_update`.
    """
    resolved = _resolve_root(root, workspace)
    checks: List[Dict[str, Any]] = []
    blocked: List[Dict[str, str]] = []

    def record(code: str, ok: bool, message: str) -> bool:
        checks.append({"code": code, "ok": bool(ok), "message": str(message)})
        if not ok:
            blocked.append({"code": code, "message": str(message)})
        return bool(ok)

    candidate = (
        Path(app_candidate).expanduser()
        if app_candidate is not None and str(app_candidate).strip()
        else None
    )
    app_info: Dict[str, Any] = {
        "candidate": str(candidate) if candidate is not None else "",
        "current_manifest_digest": "",
        "candidate_manifest_digest": "",
        "candidate_version": "",
        "changed": False,
        "recovery_supported": False,
    }
    runtime_reports: Dict[str, Any] = {}
    runtime_paths: Dict[str, str] = {}
    old_manifest: Optional[Dict[str, Any]] = None
    old_digest = ""

    # The existing app must be a committed managed install so it has a
    # verified recovery archive for the combined rollback path.
    manifest_path = resolved / install_manifest.MANIFEST_NAME
    if is_link_like(manifest_path) or not manifest_path.is_file():
        record(
            "app_not_managed",
            False,
            "combined update needs an existing OffGrid install with a regular install-manifest.json",
        )
    else:
        try:
            old_manifest = install_manifest.load_manifest(manifest_path)
            old_digest = install_manifest.manifest_digest(old_manifest)
        except (OSError, install_manifest.ManifestError) as exc:
            record("app_manifest_invalid", False, f"current app manifest is invalid: {exc}")
        else:
            app_info["current_manifest_digest"] = old_digest
            record("app_manifest_valid", True, "current app manifest is valid")

    state_valid = False
    state_path = resolved / install_transaction.STATE_NAME
    if is_link_like(state_path) or not state_path.is_file():
        record(
            "app_not_managed",
            False,
            "combined update needs an existing committed install-state.json",
        )
    else:
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            record("app_not_managed", False, f"install state could not be read: {exc}")
        else:
            valid = bool(
                isinstance(state, dict)
                and state.get("schema") == install_transaction.STATE_SCHEMA
                and state.get("status") == "committed"
                and str(state.get("install_id") or "")
                and old_digest
                and str(state.get("manifest_digest") or "") == old_digest
            )
            if not valid:
                record(
                    "app_not_managed",
                    False,
                    "combined update needs a committed install whose state matches its manifest",
                )
            else:
                state_valid = True
                record("app_state_valid", True, "current install state is committed")

    config_path = resolved / "config.json"
    if config_path.exists() or is_link_like(config_path):
        if is_link_like(config_path) or not config_path.is_file():
            record(
                "config_unsafe",
                False,
                "config.json must be a regular file; combined update will not replace it",
            )
        else:
            record("config_safe", True, "config.json stays unchanged")
    else:
        record("config_safe", True, "no config.json is present; it stays absent")

    if old_manifest is not None:
        old_models = {
            str(entry.get("path") or ""): entry
            for entry in old_manifest.get("models") or []
            if isinstance(entry, dict)
        }
        candidate_models: Dict[str, Mapping[str, Any]] = {}
        candidate_models_loaded = False
        if candidate is not None:
            try:
                candidate_manifest_for_models = install_manifest.load_manifest(
                    candidate / install_manifest.MANIFEST_NAME
                )
            except (OSError, install_manifest.ManifestError):
                candidate_manifest_for_models = None
            if candidate_manifest_for_models is not None:
                candidate_models_loaded = True
                candidate_models = {
                    str(entry.get("path") or ""): entry
                    for entry in candidate_manifest_for_models.get("models") or []
                    if isinstance(entry, dict)
                }
        if candidate_models_loaded:
            models_ok = True
            for path, entry in candidate_models.items():
                old_entry = old_models.get(path)
                if old_entry is None or not _same_model_entry(old_entry, entry):
                    models_ok = False
                    record(
                        "model_change_blocked",
                        False,
                        f"combined update never changes models ({path}); use a field pack or a separate model step",
                    )
                    continue
                target = resolved.joinpath(*PurePosixPath(path).parts)
                try:
                    if (
                        is_link_like(target)
                        or not target.is_file()
                        or target.stat().st_size != int(entry.get("size") or -1)
                        or runtime_identity.sha256_file(target)
                        != str(entry.get("sha256") or "")
                    ):
                        models_ok = False
                        record(
                            "model_change_blocked",
                            False,
                            f"the existing model does not match the candidate: {path}",
                        )
                except (OSError, runtime_identity.IdentityError, TypeError, ValueError):
                    models_ok = False
                    record(
                        "model_change_blocked",
                        False,
                        f"the existing model could not be checked: {path}",
                    )
            for path in sorted(old_models):
                if path in candidate_models:
                    continue
                models_ok = False
                record(
                    "model_change_blocked",
                    False,
                    f"combined update never removes models ({path}); use a field pack or a separate model step",
                )
            if models_ok:
                record("models_preserved", True, "models stay unchanged")

    candidate_manifest: Optional[Dict[str, Any]] = None
    if candidate is None:
        record("app_candidate_missing", False, "an app candidate folder is required")
    elif is_link_like(candidate) or not candidate.is_dir():
        record(
            "app_candidate_missing",
            False,
            f"app candidate folder was not found or is a link: {candidate}",
        )
    else:
        try:
            resolved_candidate = candidate.resolve()
        except (OSError, RuntimeError) as exc:
            record("path_unsafe", False, f"app candidate could not be resolved: {exc}")
        else:
            if resolved_candidate == resolved or resolved in resolved_candidate.parents:
                record(
                    "path_unsafe",
                    False,
                    "the app candidate must not be the app folder or inside it",
                )
            else:
                try:
                    candidate_manifest = install_manifest.load_manifest(
                        candidate / install_manifest.MANIFEST_NAME
                    )
                except (OSError, install_manifest.ManifestError) as exc:
                    record(
                        "app_manifest_invalid",
                        False,
                        f"app candidate manifest is invalid: {exc}",
                    )
                else:
                    candidate_digest = install_manifest.manifest_digest(
                        candidate_manifest
                    )
                    app_info["candidate_manifest_digest"] = candidate_digest
                    app_info["candidate_version"] = str(
                        (candidate_manifest.get("artifact") or {}).get("version")
                        or ""
                    )
                    try:
                        install_transaction.verify_staged_directory(candidate)
                    except install_transaction.InstallError as exc:
                        record("app_candidate_unverified", False, str(exc))
                    except OSError as exc:
                        record(
                            "app_candidate_unverified",
                            False,
                            f"app candidate could not be verified: {exc}",
                        )
                    else:
                        record(
                            "app_candidate_verified",
                            True,
                            "app candidate manifest and files verify",
                        )
                    if old_digest:
                        app_info["changed"] = candidate_digest != old_digest
                        if app_info["changed"]:
                            record(
                                "app_update",
                                True,
                                f"app candidate {app_info['candidate_version'] or 'bundle'} differs from the installed app",
                            )
                        else:
                            record(
                                "app_same",
                                True,
                                "app candidate matches the installed app identity",
                            )

    if app_info["changed"] and state_valid:
        try:
            snapshot = install_transaction.plan_recovery_snapshot(resolved)
        except install_transaction.InstallError as exc:
            record(
                "app_rollback_unavailable",
                False,
                f"an app recovery archive cannot be created: {exc}",
            )
        else:
            app_info["recovery_supported"] = bool(snapshot.path)
            if snapshot.path:
                record(
                    "app_rollback_ready",
                    True,
                    "a recovery archive will protect the installed app",
                )
            else:
                record(
                    "app_rollback_unavailable",
                    False,
                    "the installed app cannot be snapshotted; refusing a combined update",
                )

    journal = _journal_state(resolved)
    if journal["journal_present"]:
        detail = journal["status"] or journal["error"] or "pending transaction journal"
        record(
            "unresolved_transaction",
            False,
            f"an unresolved install transaction exists for this app folder: {detail}",
        )
    elif check_lock and journal["active"]:
        record(
            "install_busy",
            False,
            "another install or runtime transaction is running for this app folder",
        )

    runtime_root = resolved / "runtime"
    pending_swaps = [
        kind
        for kind in KINDS
        if _swap_marker_path(runtime_root, kind).exists()
        or is_link_like(_swap_marker_path(runtime_root, kind))
    ]
    if pending_swaps:
        record(
            "swap_recovery_pending",
            False,
            "interrupted runtime update pending recovery: " + ", ".join(pending_swaps),
        )

    server_busy = False
    server_detail = ""
    server_checked = False
    if active_server is True:
        server_busy = True
        server_checked = True
        server_detail = "an active Studio, phone or model server was reported"
    elif server_checker is not None:
        server_checked = True
        try:
            server_busy = bool(server_checker(resolved))
            server_detail = "an active Studio, phone or model server is using this app folder"
        except Exception as exc:  # noqa: BLE001 - an unknown checker must block
            server_busy = True
            server_detail = "could not check for an active server: " + str(exc)[:160]
    elif active_server is False:
        server_checked = True
    if server_busy:
        record("active_server", False, server_detail)
    elif server_checked:
        record("active_server", True, "no active server reported")

    if runtimes is not None and not isinstance(runtimes, Mapping):
        record("invalid_runtimes", False, "runtimes must be a mapping of kind to candidate folder")
    elif isinstance(runtimes, Mapping):
        for raw_kind in runtimes:
            normalized = str(raw_kind or "").strip().lower()
            try:
                name = _check_kind(normalized)
            except RuntimeUpdateError as exc:
                record(exc.code, False, str(exc))
                continue
            raw_candidate = runtimes[raw_kind]
            if raw_candidate is None or not str(raw_candidate).strip():
                record(
                    "candidate_missing",
                    False,
                    f"{name} runtime candidate path is empty",
                )
                continue
            candidate_path = Path(raw_candidate).expanduser()
            try:
                resolved_runtime_candidate = candidate_path.resolve()
            except (OSError, RuntimeError) as exc:
                record(
                    "path_unsafe",
                    False,
                    f"{name} runtime candidate could not be resolved: {exc}",
                )
                continue
            if (
                resolved_runtime_candidate == resolved
                or resolved in resolved_runtime_candidate.parents
            ):
                record(
                    "path_unsafe",
                    False,
                    f"the {name} runtime candidate must be outside the app folder",
                )
                continue
            try:
                runtime_plan = plan_runtime_update(
                    resolved,
                    name,
                    candidate_path,
                    allow_downgrade=allow_downgrade,
                    allow_prerelease=allow_prerelease,
                    check_lock=False,
                    platform=platform,
                    free_bytes=free_bytes,
                    active_server=False,
                )
            except RuntimeUpdateError as exc:
                record(exc.code, False, f"{name}: {exc}")
                continue
            runtime_reports[name] = runtime_plan
            runtime_paths[name] = str(candidate_path)
            for row in runtime_plan.get("blocked") or []:
                record(
                    str(row.get("code") or "runtime_blocked"),
                    False,
                    f"{name}: {row.get('message') or 'runtime update blocked'}",
                )
            if runtime_plan.get("noop"):
                record(
                    f"runtime_{name}_same",
                    True,
                    f"{name} runtime is already at this identity",
                )
            elif runtime_plan.get("allowed"):
                version = str(
                    (runtime_plan.get("candidate_fingerprint") or {}).get("version")
                    or ""
                )
                record(
                    f"runtime_{name}_ready",
                    True,
                    f"{name} runtime update is allowed ({version or 'candidate'})",
                )

    identity_before = ""
    try:
        identity_before = runtime_status(resolved).get("identity_id", "")
    except Exception:  # noqa: BLE001 - identity is informative in a plan
        identity_before = ""
    blocked_codes: List[str] = []
    for row in blocked:
        if row["code"] not in blocked_codes:
            blocked_codes.append(row["code"])
    app_changed = bool(app_info["changed"])
    runtime_changed = any(
        not report.get("noop") for report in runtime_reports.values()
    )
    if blocked:
        decision = "reject"
        exit_code = 1
        reasons_summary = "; ".join(
            f"{row['code']}: {row['message']}" for row in blocked
        )
    elif not app_changed and not runtime_changed:
        decision = "noop"
        exit_code = 0
        reasons_summary = "app and runtimes are already at this identity"
    else:
        decision = "allow"
        exit_code = 0
        reasons_summary = "combined app/runtime update is allowed"
    return {
        "ok": True,
        "schema": COMBINED_SCHEMA,
        "dry_run": True,
        "root": str(resolved),
        "platform": str(platform or _platform_key()),
        "allowed": not blocked,
        "decision": decision,
        "exit_code": exit_code,
        "noop": bool(not blocked and not app_changed and not runtime_changed),
        "blocked": blocked,
        "blocked_codes": blocked_codes,
        "reasons_summary": reasons_summary,
        "checks": checks,
        "app": app_info,
        "runtimes": runtime_reports,
        "runtime_paths": runtime_paths,
        "identity_before": identity_before,
    }


def _snapshot_config(root: Path) -> Dict[str, Any]:
    path = root / "config.json"
    if not path.exists() and not is_link_like(path):
        return {"present": False, "bytes": b"", "mode": 0}
    if is_link_like(path) or not path.is_file():
        raise RuntimeUpdateError(
            "config.json must be a regular file; combined update will not replace it",
            code="config_unsafe",
        )
    try:
        data = path.read_bytes()
        mode = stat.S_IMODE(path.stat().st_mode)
    except OSError as exc:
        raise RuntimeUpdateError(
            f"could not read config.json safely: {exc}", code="config_unsafe"
        ) from exc
    return {"present": True, "bytes": data, "mode": mode}


def _restore_config_snapshot(root: Path, snapshot: Mapping[str, Any]) -> None:
    path = root / "config.json"
    if is_link_like(path):
        raise RuntimeUpdateError(
            "config.json became a link; refusing to restore it", code="config_unsafe"
        )
    if not snapshot.get("present"):
        if path.exists():
            if not replacement.remove_file(path):
                raise RuntimeUpdateError(
                    "could not remove a new config.json during rollback",
                    code="combined_rollback_failed",
                )
        return
    target = root / f".config.json.{os.getpid()}.{uuid.uuid4().hex}.tmp"
    try:
        target.write_bytes(bytes(snapshot.get("bytes") or b""))
        mode = int(snapshot.get("mode") or 0)
        if mode:
            try:
                target.chmod(mode)
            except OSError:
                pass
        os.replace(target, path)
    except OSError as exc:
        try:
            target.unlink()
        except OSError:
            pass
        raise RuntimeUpdateError(
            f"could not restore config.json during rollback: {exc}",
            code="combined_rollback_failed",
        ) from exc


def _config_matches(root: Path, snapshot: Mapping[str, Any]) -> bool:
    path = root / "config.json"
    if not snapshot.get("present"):
        return not path.exists() and not is_link_like(path)
    if is_link_like(path) or not path.is_file():
        return False
    try:
        return path.read_bytes() == bytes(snapshot.get("bytes") or b"")
    except OSError:
        return False


def _stage_app_only_candidate(
    root: Path,
    app_candidate: Path,
    candidate_manifest: Mapping[str, Any],
    config_snapshot: Mapping[str, Any],
    *,
    replaced_runtimes: Tuple[str, ...] = (),
) -> Path:
    """Build an app-only source that preserves runtime, models and user state."""
    candidate = Path(app_candidate).expanduser().resolve()
    try:
        old_manifest = install_manifest.load_manifest(
            root / install_manifest.MANIFEST_NAME
        )
    except (OSError, install_manifest.ManifestError) as exc:
        raise RuntimeUpdateError(
            f"the installed app manifest could not be read: {exc}",
            code="app_manifest_invalid",
        ) from exc
    try:
        staged = Path(
            tempfile.mkdtemp(
                prefix=".offgrid-combined-app-", dir=str(root.parent)
            )
        )
    except OSError:
        staged = Path(tempfile.mkdtemp(prefix="offgrid-combined-app-"))
    excluded_top = {
        "runtime",
        "models",
        ".offgrid",
        ".offgrid-install",
        ".downloads",
        ".git",
        install_manifest.MANIFEST_NAME,
        install_transaction.STATE_NAME,
        "config.json",
    }

    def ignore(directory: str, names: List[str]) -> set:
        try:
            relative = Path(directory).resolve().relative_to(candidate)
        except ValueError:
            relative = Path(".")
        ignored: set = set()
        for name in names:
            if (
                name in ("__pycache__", ".pytest_cache", ".DS_Store")
                or name.endswith((".pyc", ".pyo"))
                or name.startswith(f".{install_manifest.MANIFEST_NAME}.")
            ):
                ignored.add(name)
            elif relative == Path(".") and name in excluded_top:
                ignored.add(name)
        return ignored

    try:
        shutil.copytree(
            candidate,
            staged,
            ignore=ignore,
            symlinks=True,
            dirs_exist_ok=True,
        )
        if config_snapshot.get("present"):
            target = staged / "config.json"
            target.write_bytes(bytes(config_snapshot.get("bytes") or b""))
            mode = int(config_snapshot.get("mode") or 0)
            if mode:
                try:
                    target.chmod(mode)
                except OSError:
                    pass
        artifact = dict(candidate_manifest.get("artifact") or {})
        manifest = install_manifest.build_manifest(
            staged,
            artifact_kind=str(artifact.get("kind") or "full"),
            platform=str(artifact.get("platform") or "any"),
            version=str(artifact.get("version") or __version__),
            created=str(artifact.get("created") or ""),
            source_sha256=str(artifact.get("source_sha256") or ""),
            entrypoints=candidate_manifest.get("entrypoints"),
            requested_components=artifact.get("requested_components"),
        )
        replaced = {str(kind) for kind in replaced_runtimes}
        preserved_runtimes = [
            dict(entry)
            for entry in old_manifest.get("runtimes") or []
            if isinstance(entry, Mapping)
            and str(entry.get("kind") or "") not in replaced
        ]
        preserved_models = [
            dict(entry)
            for entry in old_manifest.get("models") or []
            if isinstance(entry, Mapping)
        ]
        manifest["runtimes"] = preserved_runtimes
        manifest["models"] = preserved_models
        totals = dict(manifest.get("totals") or {})
        totals["runtimes"] = len(preserved_runtimes)
        totals["models"] = len(preserved_models)
        manifest["totals"] = totals
        install_manifest.validate_manifest(manifest)
        install_manifest.write_manifest(staged, manifest)
    except (OSError, shutil.Error, install_manifest.ManifestError) as exc:
        replacement.discard_tree(staged)
        raise RuntimeUpdateError(
            f"could not stage the app-only update source: {exc}",
            code="app_stage_failed",
        ) from exc
    return staged


def _manifest_with_current_runtimes(root: Path) -> Optional[Dict[str, Any]]:
    """Return the app manifest with runtime entries that match the disk."""
    path = root / install_manifest.MANIFEST_NAME
    if is_link_like(path) or not path.is_file():
        return None
    manifest = install_manifest.load_manifest(path)
    runtimes = install_manifest.runtime_entries(root)
    if runtimes == manifest.get("runtimes"):
        return manifest
    updated = dict(manifest)
    updated["runtimes"] = runtimes
    totals = dict(manifest.get("totals") or {})
    totals["runtimes"] = len(runtimes)
    updated["totals"] = totals
    install_manifest.validate_manifest(updated)
    return updated


def _refresh_manifest_runtime_entries(root: Path) -> bool:
    """Write the app manifest if its runtime entries differ from the disk."""
    path = root / install_manifest.MANIFEST_NAME
    if is_link_like(path) or not path.is_file():
        return False
    try:
        manifest = _manifest_with_current_runtimes(root)
        if manifest is None:
            return False
        current = install_manifest.load_manifest(path)
        if manifest == current:
            return False
        install_manifest.write_manifest(root, manifest)
    except (OSError, install_manifest.ManifestError) as exc:
        raise RuntimeUpdateError(
            f"could not update runtime entries in the install manifest: {exc}",
            code="manifest_update_failed",
        ) from exc
    return True


def _install_report_dict(report: Any) -> Dict[str, Any]:
    return {
        "destination": str(getattr(report, "destination", "")),
        "transaction_id": str(getattr(report, "transaction_id", "")),
        "install_id": str(getattr(report, "install_id", "")),
        "manifest_digest": str(getattr(report, "manifest_digest", "")),
        "status": str(getattr(report, "status", "")),
        "previous_install": dict(getattr(report, "previous_install", {}) or {}),
        "recovery_bundle": str(getattr(report, "recovery_bundle", "")),
        "recovery_generation": int(getattr(report, "recovery_generation", 0) or 0),
        "quarantine": str(getattr(report, "quarantine", "")),
        "quarantine_reason": str(getattr(report, "quarantine_reason", "")),
    }


def _undo_runtime_change(
    root: Path,
    kind: str,
    result: Mapping[str, Any],
    *,
    health_checker: Optional[Callable[[Path], Any]],
    health_timeout: float,
    platform: Optional[str],
) -> None:
    """Undo one successful runtime install from a failed combined update."""
    disposition = str(result.get("old_runtime_disposition") or "none")
    if disposition == "previous":
        rollback_runtime(
            root,
            kind,
            health_checker=health_checker,
            health_timeout=health_timeout,
            active_server=False,
            platform=platform,
            _easy_lock_already_held=True,
        )
        return
    paths = _check_runtime_paths(root, kind)
    current = paths["current"]
    failed = paths["failed"]
    runtime_root = paths["runtime_root"]
    try:
        with install_transaction.install_lock(root):
            if disposition == "failed":
                if is_link_like(failed) or not failed.is_dir():
                    raise RuntimeUpdateError(
                        "could not find the quarantined runtime to restore",
                        code="combined_rollback_failed",
                    )
                token = uuid.uuid4().hex
                retired = runtime_root / f"{RETIRED_PREFIX}{kind}-combined-undo-{token}"
                replacement.discard_tree(retired)
                replacement.move_replace(current, retired)
                replacement.move_replace(failed, current)
                replacement.move_replace(retired, failed)
            else:
                if current.exists() or is_link_like(current):
                    _quarantine_move(current, failed)
    except (OSError, install_transaction.InstallError) as exc:
        raise RuntimeUpdateError(
            f"could not undo the {kind} runtime update: {exc}",
            code="combined_rollback_failed",
        ) from exc
    try:
        _refresh_manifest_runtime_entries(root)
    except RuntimeUpdateError as exc:
        raise RuntimeUpdateError(
            f"could not refresh the manifest after restoring {kind}: {exc}",
            code="combined_rollback_failed",
        ) from exc


def _rollback_combined_update(
    root: Path,
    plan: Mapping[str, Any],
    app_changed: bool,
    recovery_archive: str,
    config_snapshot: Mapping[str, Any],
    changed_runtimes: Mapping[str, Mapping[str, Any]],
    *,
    health_checker: Optional[Callable[[Path], Any]],
    health_timeout: float,
    platform: Optional[str],
) -> List[str]:
    errors: List[str] = []
    for kind in reversed([name for name in KINDS if name in changed_runtimes]):
        try:
            _undo_runtime_change(
                root,
                kind,
                changed_runtimes[kind],
                health_checker=health_checker,
                health_timeout=health_timeout,
                platform=platform,
            )
        except Exception as exc:  # noqa: BLE001 - keep undoing every part
            errors.append(f"runtime {kind}: {exc}")
    if app_changed:
        if not recovery_archive:
            errors.append("app: no recovery archive is available")
        else:
            from . import recovery

            try:
                recovery.restore_recovery_archive(
                    Path(recovery_archive),
                    root,
                    force=True,
                    confirm=True,
                )
            except Exception as exc:  # noqa: BLE001 - report the rollback failure
                errors.append(f"app: {exc}")
            else:
                try:
                    _restore_config_snapshot(root, config_snapshot)
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"config.json: {exc}")
                try:
                    restored_manifest = install_manifest.load_manifest(
                        root / install_manifest.MANIFEST_NAME
                    )
                    restored_digest = install_manifest.manifest_digest(
                        restored_manifest
                    )
                    expected = str(
                        (plan.get("app") or {}).get("current_manifest_digest")
                        or ""
                    )
                    if expected and restored_digest != expected:
                        errors.append(
                            "app: restored manifest digest differs from the previous install"
                        )
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"app manifest: {exc}")
                if not _config_matches(root, config_snapshot):
                    errors.append("config.json did not match its pre-update bytes")
    return errors


def install_combined_update(
    root: Optional[Path] = None,
    app_candidate: Optional[Path] = None,
    *,
    runtimes: Optional[Mapping[str, Path]] = None,
    workspace: Optional[Path] = None,
    dry_run: bool = False,
    allow_downgrade: bool = False,
    allow_prerelease: bool = False,
    app_health_checker: Optional[Callable[[Path, Mapping[str, Any]], Any]] = None,
    health_checker: Optional[Callable[[Path], Any]] = None,
    health_timeout: float = HEALTH_TIMEOUT_SECONDS,
    active_server: Optional[bool] = None,
    server_checker: Optional[Callable[[Path], bool]] = None,
    platform: Optional[str] = None,
    free_bytes: Optional[int] = None,
) -> Dict[str, Any]:
    """Update the app and one or both runtimes as one reversible identity.

    The existing managed app is snapshotted with the install transaction's
    recovery archive and the runtimes keep their previous slots.  If the app
    install or any runtime install or final verification fails, every changed
    runtime is restored and the previous app is restored from the archive.
    Models, ``.offgrid`` state and ``config.json`` are never changed.
    """
    resolved = _resolve_root(root, workspace)
    plan = plan_combined_update(
        resolved,
        app_candidate,
        runtimes=runtimes,
        allow_downgrade=allow_downgrade,
        allow_prerelease=allow_prerelease,
        platform=platform,
        free_bytes=free_bytes,
        active_server=active_server,
        server_checker=server_checker,
        check_lock=True,
    )
    if dry_run:
        return plan
    if not plan["allowed"]:
        raise RuntimeUpdateError(
            "combined update is blocked: " + plan["reasons_summary"],
            code=(plan["blocked_codes"][0] if plan["blocked_codes"] else "blocked"),
            report=plan,
        )
    if plan["noop"]:
        return {
            "ok": True,
            "schema": COMBINED_SCHEMA,
            "dry_run": False,
            "changed": False,
            "noop": True,
            "root": str(resolved),
            "message": "app and runtimes are already at this identity",
            "app": plan["app"],
            "runtimes": {},
            "identity_before": plan.get("identity_before", ""),
            "identity_after": plan.get("identity_before", ""),
            "plan": plan,
        }

    from .easy import EasyError, InstallLock, install_lock_path

    guard = InstallLock(install_lock_path(resolved))
    try:
        acquired = guard.acquire()
    except EasyError as exc:
        raise RuntimeUpdateError(str(exc), code="install_lock_failed") from exc
    if not acquired:
        raise RuntimeUpdateError(
            "another setup or runtime update is running for this app folder",
            code="install_busy",
        )
    try:
        # Re-plan under the easy setup lock so a busy install or changed source
        # cannot slip between the dry plan and the first write.
        plan = plan_combined_update(
            resolved,
            app_candidate,
            runtimes=runtimes,
            allow_downgrade=allow_downgrade,
            allow_prerelease=allow_prerelease,
            platform=platform,
            free_bytes=free_bytes,
            active_server=active_server,
            server_checker=server_checker,
            check_lock=True,
        )
        if not plan["allowed"]:
            raise RuntimeUpdateError(
                "combined update is blocked: " + plan["reasons_summary"],
                code=(plan["blocked_codes"][0] if plan["blocked_codes"] else "blocked"),
                report=plan,
            )
        if plan["noop"]:
            return {
                "ok": True,
                "schema": COMBINED_SCHEMA,
                "dry_run": False,
                "changed": False,
                "noop": True,
                "root": str(resolved),
                "message": "app and runtimes are already at this identity",
                "app": plan["app"],
                "runtimes": {},
                "identity_before": plan.get("identity_before", ""),
                "identity_after": plan.get("identity_before", ""),
                "plan": plan,
            }
        identity_before = plan.get("identity_before", "")
        config_snapshot = _snapshot_config(resolved)
        candidate_path = Path(app_candidate).expanduser()  # type: ignore[arg-type]
        try:
            candidate_manifest = install_manifest.load_manifest(
                candidate_path / install_manifest.MANIFEST_NAME
            )
        except (OSError, install_manifest.ManifestError) as exc:
            raise RuntimeUpdateError(
                f"app candidate manifest is invalid: {exc}",
                code="app_manifest_invalid",
            ) from exc
        app_candidate_changed = bool(plan["app"].get("changed"))
        app_report: Any = None
        recovery_archive = ""
        changed_runtimes: Dict[str, Dict[str, Any]] = {}
        app_changed = False
        current_exc: Optional[RuntimeUpdateError] = None
        staged_source: Optional[Path] = None
        try:
            if app_candidate_changed:
                runtime_plans = plan.get("runtimes") or {}
                replaced_runtimes = tuple(
                    kind
                    for kind in KINDS
                    if runtime_plans.get(kind)
                    and not (runtime_plans.get(kind) or {}).get("noop")
                )
                staged_source = _stage_app_only_candidate(
                    resolved,
                    candidate_path,
                    candidate_manifest,
                    config_snapshot,
                    replaced_runtimes=replaced_runtimes,
                )
                try:
                    app_report = install_transaction.install_directory(
                        staged_source,
                        resolved,
                        force=True,
                        health_checker=app_health_checker,
                        allow_missing_assets=True,
                    )
                except install_transaction.InstallError as exc:
                    raise RuntimeUpdateError(
                        f"combined app update failed: {exc}",
                        code="app_install_failed",
                        report=plan,
                    ) from exc
                app_changed = True
                recovery_archive = str(
                    getattr(app_report, "recovery_bundle", "") or ""
                )
                if not _config_matches(resolved, config_snapshot):
                    raise RuntimeUpdateError(
                        "config.json changed during the app update",
                        code="config_unsafe",
                    )
            for kind in KINDS:
                runtime_plan = (plan.get("runtimes") or {}).get(kind)
                if not runtime_plan or runtime_plan.get("noop"):
                    continue
                candidate = Path(
                    (plan.get("runtime_paths") or {})[kind]
                ).expanduser()
                try:
                    install_result = install_runtime_tree(
                        resolved,
                        kind,
                        candidate,
                        allow_downgrade=allow_downgrade,
                        allow_prerelease=allow_prerelease,
                        health_checker=health_checker,
                        health_timeout=health_timeout,
                        free_bytes=free_bytes,
                        active_server=False,
                        server_checker=None,
                        platform=platform,
                        _easy_lock_already_held=True,
                    )
                except RuntimeUpdateError:
                    raise
                except Exception as exc:  # noqa: BLE001 - convert to update error
                    raise RuntimeUpdateError(
                        f"combined {kind} runtime update failed: {exc}",
                        code="runtime_update_failed",
                    ) from exc
                if install_result.get("changed"):
                    changed_runtimes[kind] = dict(install_result)
            # Final identity check: the app manifest verifies and every planned
            # runtime is at the confirmed candidate identity.
            current_manifest = _manifest_with_current_runtimes(resolved)
            if current_manifest is None:
                raise RuntimeUpdateError(
                    "combined update final app verification failed: the install manifest is missing",
                    code="combined_verification_failed",
                    report=plan,
                )
            verification = install_manifest.verify_manifest(
                resolved, current_manifest, check_assets=True
            )
            if not verification.ok:
                raise RuntimeUpdateError(
                    "combined update final app verification failed: "
                    + "; ".join(verification.errors[:3]),
                    code="combined_verification_failed",
                )
            for kind, runtime_plan in (plan.get("runtimes") or {}).items():
                expected_id = str(
                    (runtime_plan.get("candidate_fingerprint") or {}).get(
                        "runtime_id"
                    )
                    or (runtime_plan.get("current") or {}).get("runtime_id")
                    or ""
                )
                current_root = resolved / "runtime" / kind
                checked = runtime_identity.inspect_runtime(
                    current_root, kind, full=True
                )
                if not checked.verified or (
                    expected_id and checked.runtime_id != expected_id
                ):
                    raise RuntimeUpdateError(
                        f"combined update final {kind} runtime verification failed: "
                        + (checked.error or "runtime identity differs from the plan"),
                        code="combined_verification_failed",
                    )
            if not _config_matches(resolved, config_snapshot):
                raise RuntimeUpdateError(
                    "config.json did not match its pre-update bytes",
                    code="combined_verification_failed",
                )
            _refresh_manifest_runtime_entries(resolved)
        except Exception as exc:  # noqa: BLE001 - roll back every changed part
            if isinstance(exc, RuntimeUpdateError):
                current_exc = exc
            else:
                current_exc = RuntimeUpdateError(
                    f"combined update failed: {exc}",
                    code="combined_update_failed",
                    report=plan,
                )
            if app_changed or changed_runtimes:
                rollback_errors = _rollback_combined_update(
                    resolved,
                    plan,
                    app_changed,
                    recovery_archive,
                    config_snapshot,
                    changed_runtimes,
                    health_checker=health_checker,
                    health_timeout=health_timeout,
                    platform=platform,
                )
            else:
                rollback_errors = []
            report = dict(current_exc.report or plan)
            if not report:
                report = dict(plan)
            report["rollback_errors"] = list(rollback_errors)
            report["original_error"] = str(current_exc)
            report["rollback_complete"] = not rollback_errors
            if rollback_errors:
                message = (
                    f"{current_exc}; rollback also failed: "
                    + "; ".join(rollback_errors)
                )
            else:
                message = f"{current_exc}; previous app and runtime identity was restored"
            raise RuntimeUpdateError(
                message, code=current_exc.code, report=report
            ) from exc
        finally:
            if staged_source is not None:
                replacement.discard_tree(staged_source)
        status_after = runtime_status(resolved)
        report = {
            "ok": True,
            "schema": COMBINED_SCHEMA,
            "dry_run": False,
            "changed": True,
            "noop": False,
            "root": str(resolved),
            "app": {
                "candidate": str(candidate_path),
                "changed": app_candidate_changed,
                "install": _install_report_dict(app_report)
                if app_report is not None
                else None,
                "recovery_bundle": recovery_archive,
            },
            "runtimes": changed_runtimes,
            "identity_before": identity_before,
            "identity_after": status_after.get("identity_id", ""),
            "plan": plan,
        }
        return report
    except install_transaction.InstallBusy as exc:
        raise RuntimeUpdateError(
            f"another install or runtime transaction is running: {exc}",
            code="install_busy",
        ) from exc
    except install_transaction.InstallError as exc:
        raise RuntimeUpdateError(str(exc), code="install_lock_failed") from exc
    finally:
        guard.release()


update_identity = install_combined_update
