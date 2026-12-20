"""Safe runtime update planning, transactional replacement and rollback.

This module is the bounded R1-R3 foundation for runtime trees.  It builds on
the deterministic runtime identity contract in ``runtime_identity`` and the
exclusive install lock in ``install_transaction``.  It does not replace the
app install transaction and it does not download anything.

The planner is read-only.  The installer copies the candidate into a sibling
staging tree, verifies the staged fingerprint and tree digest, runs a short
binary health check, and only then moves the current runtime aside.  One
previous complete runtime is kept at ``runtime/<kind>.previous``; a failed or
quarantined tree is kept at ``runtime/<kind>.failed`` for diagnosis.

The module never touches ``models/``, ``config.json``, ``.offgrid/`` or user
sessions.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from . import __version__, install_manifest, install_transaction, runtime_identity
from .path_safety import is_link_like

SCHEMA = "offgrid.runtime-update/1"
HEALTH_TIMEOUT_SECONDS = 15.0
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
def _runtime_update_locks(root: Path) -> Any:
    """Hold the easy setup lock and the shared install transaction lock.

    Easy setup uses ``app_root/.offgrid-install.lock``; runtime updates must
    take that lock as well as the install transaction lock so the two paths
    cannot replace ``runtime/llama`` at the same time.
    """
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
    if is_link_like(path):
        try:
            path.unlink()
        except OSError:
            return
    if path.is_file():
        try:
            path.unlink()
        except OSError:
            pass
        return
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)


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
    os.replace(source, failed)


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
            try:
                path.unlink()
            except OSError:
                pass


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
        os.replace(temp, path)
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
    try:
        path.unlink()
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True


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
            os.replace(source, target)
        except OSError as exc:
            raise RuntimeUpdateError(
                f"could not recover the {label} after an interrupted runtime "
                f"update: {exc}",
                code="swap_recovery_failed",
            ) from exc

    def discard(path: Path) -> None:
        if present(path):
            try:
                _discard(path)
            except OSError:
                pass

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
    if (
        recover_current
        and not current.exists()
        and not is_link_like(current)
        and previous.is_dir()
        and not is_link_like(previous)
    ):
        try:
            os.replace(previous, current)
        except OSError as exc:
            raise RuntimeUpdateError(
                "could not recover the previous runtime after an interrupted "
                f"update: {exc}",
                code="swap_failed",
            ) from exc
        recovered = True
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
            os.replace(retired[0], previous)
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
                        os.replace(previous, retired)
                    except OSError as exc:
                        _try_clear_swap_marker(marker_path)
                        _cleanup_stage(stage)
                        raise RuntimeUpdateError(
                            f"could not rotate the previous runtime: {exc}",
                            code="swap_failed",
                        ) from exc
                    retired_used = True
                try:
                    os.replace(current, previous)
                except OSError as exc:
                    if retired_used and not previous.exists():
                        try:
                            os.replace(retired, previous)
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
            os.replace(stage, current)
        except OSError as exc:
            # Restore the exact pre-install state before reporting the error.
            restore_error = ""
            if current_moved:
                if previous_moved and previous.exists() and not current.exists():
                    try:
                        os.replace(previous, current)
                        previous_moved = False
                    except OSError as restore_exc:
                        restore_error = str(restore_exc)
                elif repair and failed.exists() and not current.exists():
                    try:
                        os.replace(failed, current)
                        current_moved = False
                    except OSError as restore_exc:
                        restore_error = str(restore_exc)
            if retired_used and previous.exists():
                try:
                    _discard(previous)
                    os.replace(retired, previous)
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
        except RuntimeUpdateError as active_exc:
            failed_new = runtime_root / f"{RETIRED_PREFIX}{kind}-new-{token}"
            restore_error = ""
            restored = False
            try:
                if current.exists() or is_link_like(current):
                    os.replace(current, failed_new)
                if previous_moved and previous.exists() and not is_link_like(previous):
                    os.replace(previous, current)
                    restored = True
                elif repair and failed.exists() and not is_link_like(failed):
                    old_failed = runtime_root / f"{RETIRED_PREFIX}{kind}-failed-{token}"
                    os.replace(failed, old_failed)
                    os.replace(failed_new, failed)
                    os.replace(old_failed, current)
                    restored = True
                    current_moved = False
            except OSError as exc:
                restore_error = str(exc)
            if restored:
                if retired_used and not previous.exists():
                    try:
                        os.replace(retired, previous)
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
                os.replace(retired, previous)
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
        with _runtime_update_locks(resolved):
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
        with _runtime_update_locks(resolved):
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
                    os.replace(previous, current)
                    moved_previous = True
                except OSError as exc:
                    restore_note = ""
                    if moved_current and failed.exists() and not current.exists():
                        try:
                            os.replace(failed, current)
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
                except RuntimeUpdateError as active_exc:
                    # Put the pre-rollback current back in place and return the
                    # previous tree to its retained slot so rollback can be
                    # retried after the cause is fixed.
                    restore_error = ""
                    try:
                        if moved_previous and current.exists():
                            os.replace(current, failed_target)
                        if moved_current and failed.exists() and not current.exists():
                            os.replace(failed, current)
                            moved_current = False
                        if failed_target.exists():
                            if previous.exists():
                                _discard(previous)
                            os.replace(failed_target, previous)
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
                        os.replace(failed_target, previous)
                    except OSError:
                        pass
    except install_transaction.InstallBusy as exc:
        raise RuntimeUpdateError(
            f"another install or runtime transaction is running: {exc}",
            code="install_busy",
        ) from exc
    except install_transaction.InstallError as exc:
        raise RuntimeUpdateError(str(exc), code="install_lock_failed") from exc
