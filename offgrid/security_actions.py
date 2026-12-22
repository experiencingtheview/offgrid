"""Guided, reversible security actions for the OffGrid Command Center.

The Security Center reports local posture findings.  This module turns the
safe, local ones into previewed actions:

* tighten POSIX permission bits or Windows owner-only ACLs on known private
  OffGrid files and folders (Windows rebuilds the DACL with the Windows
  security API and saves the previous owner and DACL for undo);
* revoke one paired hub device, stale devices, or all paired devices;
* rotate local hub access by revoking every paired device and clearing every
  pending pairing code in the local hub access store;
* rotate the local Studio access key file at ``.offgrid/studio-key`` with an
  atomic owner-only write, a private undo snapshot, and no key value in any
  report or audit row;
* redact detected literal secrets in workspace text files (with undo);
* verify the embedded engine and model files (read-only);
* show firewall steps; OffGrid never changes firewall rules.

Every state change needs an explicit ``confirm=True``.  Before a change the
module writes a private undo snapshot under
``.offgrid/command-center/security-undos/``.  ``undo()`` restores the previous
mode or Windows ACL, previous hub access state file bytes and mode, or
previous workspace file bytes.  An append-only, bounded and redacted audit log
is kept in ``.offgrid/command-center/security-actions.jsonl``.

This module never scans the network, never runs firewall or network commands,
never downloads or starts the model, and never returns tokens or secrets.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import math
import os
import re
import stat
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import audit
from .hub_access import DEFAULT_DEVICE_IDLE_SECONDS, HubAccessError, HubAccessStore
from .path_safety import is_link_like
from .private import (
    append_private_text,
    ensure_private_dir,
    harden_file,
    restore_windows_acl,
    tighten_windows_acl,
    validate_windows_acl_snapshot,
    windows_acl_owner_only,
    windows_acl_snapshot,
    write_private_text,
)
from .security_center import PRIVATE_FILES, redact_secrets

STATE_DIRECTORY = ".offgrid/command-center"
AUDIT_FILENAME = "security-actions.jsonl"
SNAPSHOT_DIRNAME = "security-undos"
SNAPSHOT_SCHEMA = 1

MAX_AUDIT_ENTRIES = 200
MAX_AUDIT_SUMMARY_CHARS = 600
MAX_AUDIT_FILE_BYTES = 512 * 1024
MAX_SNAPSHOTS = 20
MAX_SNAPSHOT_CONTENT_BYTES = 2 * 1024 * 1024
MAX_SNAPSHOT_FILE_BYTES = 4 * 1024 * 1024
MAX_SNAPSHOT_ENTRIES = 24
MAX_ACL_SNAPSHOT_BYTES = 64 * 1024
MAX_WORKSPACE_REDACT_FILES = 4
MAX_WORKSPACE_REDACT_RAW_BYTES = 1_400_000
REDACT_PLACEHOLDER = "REDACTED"
STALE_PAIRING_SECONDS = 3 * 24 * 60 * 60

PRIVATE_DIRS = (
    ".offgrid",
    ".offgrid/command-center",
    ".offgrid/studio-tls",
)
ALLOWED_PRIVATE_PATHS = frozenset(PRIVATE_FILES) | frozenset(PRIVATE_DIRS)
_PERMISSION_PATHS = tuple(sorted(ALLOWED_PRIVATE_PATHS))
_PRIVATE_DIR_SET = frozenset(PRIVATE_DIRS)
_HUB_STATE_RELATIVE = ".offgrid/hub-access.json"
_HUB_DIR_RELATIVE = ".offgrid"
_HUB_ALLOWED_PATHS = frozenset({_HUB_STATE_RELATIVE, _HUB_DIR_RELATIVE})
_STUDIO_KEY_RELATIVE = ".offgrid/studio-key"
_STUDIO_KEY_ALLOWED_PATHS = frozenset({_STUDIO_KEY_RELATIVE, _HUB_DIR_RELATIVE})
MAX_STUDIO_KEY_BYTES = 64 * 1024
_SNAPSHOT_ACTIONS = (
    "tighten_permissions",
    "revoke_paired_device",
    "rotate_hub_access_key",
    "rotate_studio_access_key",
    "redact_workspace_secrets",
)
_HUB_SNAPSHOT_ACTIONS = ("revoke_paired_device", "rotate_hub_access_key")
_STUDIO_SNAPSHOT_ACTIONS = ("rotate_studio_access_key",)
_UNDO_ID_RE = re.compile(r"^[0-9a-f]{16,32}$")
_SNAPSHOT_KEYS = frozenset(
    {"version", "undo_id", "action", "created_at", "summary", "entries", "digest"}
)
_ENTRY_KEYS = frozenset({"path", "kind", "existed", "mode", "content_b64"})
_AUDIT_EVENTS = frozenset({"applied", "verified", "undone", "discarded"})

_ACTION_IDS = (
    "tighten_permissions",
    "revoke_paired_device",
    "redact_workspace_secrets",
    "rotate_hub_access_key",
    "rotate_studio_access_key",
    "verify_runtime",
    "firewall_guidance",
)

FIREWALL_STEPS = (
    "Keep the OffGrid Command Center on 127.0.0.1. Do not forward its port on your router.",
    "Do not use --host 0.0.0.0 for the Command Center. Use OffGrid Studio or the phone hub when another device needs access.",
    "On Linux with ufw, allow the hub or Studio port only from your own private network. Never allow it from the whole internet.",
    "On Windows Security, open Firewall & network protection > Advanced settings, and allow the app only on Private networks.",
    "On macOS, open System Settings > Network > Firewall, allow only apps you trust, and do not open incoming ports for offgrid command.",
    "Stop OffGrid Studio or a phone hub with --host 0.0.0.0 when you are not using it, and close ports you no longer need.",
)


class SecurityActionsError(Exception):
    """A guided security action could not be previewed, applied or undone."""


def _is_symlink(path: Path) -> bool:
    try:
        return is_link_like(path)
    except OSError:
        return True


def _clean_mode(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < 0 or value > 0o777:
        return None
    return value


def _format_mode(mode: Optional[int]) -> str:
    if mode is None:
        return "unknown"
    return f"{mode:04o}"


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _snapshot_digest(payload: Dict[str, Any]) -> str:
    body = {key: value for key, value in payload.items() if key != "digest"}
    return hashlib.sha256(_canonical_json(body).encode("utf-8")).hexdigest()


def _safe_label(value: Any) -> str:
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or "")).strip()
    text = redact_secrets(text, 80)
    return text or "Device"


def _safe_number(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number):
        return None
    return number


class SecurityActions:
    """Preview and apply safe local fixes, with private undo snapshots."""

    def __init__(
        self,
        root: Path,
        config: Any = None,
        *,
        clock: Optional[Callable[[], float]] = None,
        runtime: Any = None,
        runtime_factory: Optional[Callable[[], Any]] = None,
        hub_store_factory: Optional[Callable[[Path], Any]] = None,
        os_name: Optional[str] = None,
        mode_reader: Optional[Callable[[Path], Any]] = None,
        mode_writer: Optional[Callable[[Path, int], Any]] = None,
        windows_acl_reader: Optional[Callable[[Path], Any]] = None,
        windows_acl_snapshotter: Optional[Callable[[Path], Any]] = None,
        windows_acl_tightener: Optional[Callable[[Path], Any]] = None,
        windows_acl_restorer: Optional[Callable[[Path, Any], Any]] = None,
        stale_after_seconds: Optional[float] = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.config = config
        self._clock = clock or time.time
        self._runtime = runtime
        self._runtime_factory = runtime_factory
        self._hub_store_factory = hub_store_factory
        self._os_name = os.name if os_name is None else str(os_name)
        self._mode_reader = mode_reader
        self._mode_writer = mode_writer
        self._windows_acl_reader = windows_acl_reader
        self._windows_acl_snapshotter = windows_acl_snapshotter
        self._windows_acl_tightener = windows_acl_tightener
        self._windows_acl_restorer = windows_acl_restorer
        stale = _safe_number(stale_after_seconds)
        if stale is None or stale <= 0:
            stale = float(STALE_PAIRING_SECONDS)
        self._stale_after_seconds = stale
        self._lock = threading.RLock()
        self.state_dir = self.root / STATE_DIRECTORY
        self.audit_path = self.state_dir / AUDIT_FILENAME
        self.snapshots_dir = self.state_dir / SNAPSHOT_DIRNAME

    # ------------------------------------------------------------------
    # Small helpers and path safety
    # ------------------------------------------------------------------
    def _now(self) -> float:
        try:
            value = float(self._clock())
        except Exception:  # noqa: BLE001 - status must stay usable
            value = time.time()
        if not math.isfinite(value):
            value = time.time()
        return value

    def _is_posix(self) -> bool:
        return self._os_name == "posix"

    def _is_windows(self) -> bool:
        return self._os_name == "nt"

    def _platform_label(self) -> str:
        if self._os_name == "posix":
            return "posix"
        if self._os_name == "nt":
            return "windows"
        return self._os_name or "unknown"

    def _require_confirm(self, confirm: Any, what: str) -> None:
        if confirm is not True:
            raise SecurityActionsError(
                f"confirm=true is required before you {what}; nothing was changed"
            )

    def _check_state_root(self) -> None:
        if _is_symlink(self.root):
            raise SecurityActionsError(
                "the workspace root is a symbolic link; use a real folder"
            )
        for relative in (".offgrid", STATE_DIRECTORY):
            path = self.root / relative
            if _is_symlink(path):
                raise SecurityActionsError(
                    f"{relative} is a symbolic link; move it aside before using security actions"
                )
        offgrid = self.root / ".offgrid"
        if offgrid.exists() and not offgrid.is_dir():
            raise SecurityActionsError(".offgrid is not a folder; repair the workspace first")
        state = self.root / STATE_DIRECTORY
        if state.exists() and not state.is_dir():
            raise SecurityActionsError(
                f"{STATE_DIRECTORY} is not a folder; repair the workspace first"
            )

    def _check_audit_path(self) -> None:
        if _is_symlink(self.audit_path):
            raise SecurityActionsError(
                "the security audit log is a symbolic link; move it aside first"
            )
        if self.audit_path.exists() and not self.audit_path.is_file():
            raise SecurityActionsError(
                "the security audit log path is not a regular file"
            )

    def _check_snapshots_dir(self) -> None:
        if _is_symlink(self.snapshots_dir):
            raise SecurityActionsError(
                "the security undo folder is a symbolic link; move it aside first"
            )
        if self.snapshots_dir.exists() and not self.snapshots_dir.is_dir():
            raise SecurityActionsError(
                "the security undo path is not a folder"
            )

    def _check_all_state_safe(self) -> None:
        self._check_state_root()
        self._check_audit_path()
        self._check_snapshots_dir()

    def _chain_safe(self, relative: str) -> bool:
        if not isinstance(relative, str) or not relative:
            return False
        if "\\" in relative or relative.startswith("/") or ":" in relative:
            return False
        parts = relative.split("/")
        if any(part in ("", ".", "..") for part in parts):
            return False
        current = self.root
        for part in parts:
            current = current / part
            if _is_symlink(current):
                return False
        return True

    def _target_path(self, relative: str) -> Path:
        if not self._chain_safe(relative):
            raise SecurityActionsError(
                f"{relative} is outside the workspace or is a symbolic link; nothing was changed"
            )
        return self.root / relative

    def _workspace_rel_format_ok(self, relative: Any) -> bool:
        """Return True when a path is a scanned, plain workspace text file path."""
        if not isinstance(relative, str) or not relative or len(relative) > 400:
            return False
        if "\\" in relative or relative.startswith("/") or ":" in relative:
            return False
        parts = relative.split("/")
        if any(
            part in ("", ".", "..") or part in audit.SKIP_DIRS
            for part in parts
        ):
            return False
        name = parts[-1]
        suffix = Path(name).suffix.lower()
        if name not in (".env", ".gitignore", "Dockerfile") and suffix not in audit.TEXT_SUFFIXES:
            return False
        return True

    def _workspace_rel_allowed(self, relative: Any) -> bool:
        return self._workspace_rel_format_ok(relative) and self._chain_safe(relative)

    def _workspace_redaction_plan(self) -> Dict[str, Any]:
        """Build a bounded redaction plan for literal secrets in workspace text files."""
        result: Dict[str, Any] = {
            "files": [],
            "secrets": 0,
            "skipped": 0,
            "blocked": [],
        }
        try:
            findings = list(audit.review_workspace(self.root, config=self.config))
        except Exception as exc:  # noqa: BLE001 - report a safe scan message
            result["error"] = redact_secrets(str(exc), 300)
            return result
        grouped: Dict[str, int] = {}
        for finding in findings:
            if getattr(finding, "check", "") != "secret":
                continue
            rel = str(getattr(finding, "path", "")).replace(os.sep, "/")
            if not self._workspace_rel_allowed(rel):
                result["blocked"].append(redact_secrets(rel, 200))
                result["skipped"] += 1
                continue
            grouped[rel] = grouped.get(rel, 0) + 1

        raw_budget = 0
        for rel in sorted(grouped):
            finding_count = grouped[rel]
            if len(result["files"]) >= MAX_WORKSPACE_REDACT_FILES:
                result["skipped"] += finding_count
                continue
            path = self.root / rel
            try:
                info = path.lstat()
            except OSError:
                result["skipped"] += finding_count
                continue
            if _is_symlink(path) or not stat.S_ISREG(info.st_mode):
                result["skipped"] += finding_count
                continue
            if info.st_size > audit.MAX_FILE_BYTES:
                result["skipped"] += finding_count
                continue
            try:
                original = path.read_bytes()
            except OSError:
                result["skipped"] += finding_count
                continue
            if (
                len(original) > audit.MAX_FILE_BYTES
                or raw_budget + len(original) > MAX_WORKSPACE_REDACT_RAW_BYTES
                or b"\x00" in original[:2048]
            ):
                result["skipped"] += finding_count
                continue
            try:
                text = original.decode("utf-8")
            except UnicodeError:
                result["skipped"] += finding_count
                continue
            new_text, replaced, skipped = audit.redact_text(text)
            result["skipped"] += skipped
            if replaced <= 0 or new_text == text:
                result["skipped"] += finding_count
                continue
            old_lines = text.splitlines(keepends=True)
            new_lines = new_text.splitlines(keepends=True)
            changed_lines = [
                index + 1
                for index, (before, after) in enumerate(zip(old_lines, new_lines))
                if before != after
            ]
            new_bytes = new_text.encode("utf-8")
            if new_bytes == original:
                result["skipped"] += finding_count
                continue
            mode = (
                stat.S_IMODE(info.st_mode) & 0o777
                if self._is_posix()
                else None
            )
            result["files"].append(
                {
                    "path": rel,
                    "original": original,
                    "new": new_bytes,
                    "mode": mode,
                    "redacted": replaced,
                    "changes": [{"line": line} for line in changed_lines],
                }
            )
            result["secrets"] += replaced
            raw_budget += len(original)
        return result

    def _write_workspace_bytes(
        self, path: Path, data: bytes, mode: Optional[int], label: str
    ) -> None:
        parent = path.parent
        if _is_symlink(parent):
            raise SecurityActionsError(
                f"the folder for {label} is a symbolic link; nothing was changed"
            )
        if not parent.is_dir():
            raise SecurityActionsError(
                f"the folder for {label} is missing; nothing was changed"
            )
        if _is_symlink(path):
            raise SecurityActionsError(
                f"{label} is a symbolic link; nothing was changed"
            )
        if path.exists() and not path.is_file():
            raise SecurityActionsError(
                f"{label} is not a regular file; nothing was changed"
            )
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=path.name + ".", suffix=".tmp", dir=str(parent)
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            if self._is_posix() and mode is not None:
                os.chmod(temporary, int(mode))
            os.replace(temporary, path)
            if self._is_posix() and mode is not None:
                os.chmod(path, int(mode))
        except BaseException:
            try:
                temporary.unlink()
            except OSError:
                pass
            raise

    def _preview_workspace_redaction(self) -> Dict[str, Any]:
        action: Dict[str, Any] = {
            "id": "redact_workspace_secrets",
            "title": "Redact workspace secrets",
            "why": (
                "Hard-coded passwords, tokens, and keys in workspace text files can "
                "leak through copies, chats, or version control."
            ),
            "apply_supported": True,
            "available": False,
            "reason": "",
            "hint": "",
            "steps": [],
            "files": [],
        }
        plan = self._workspace_redaction_plan()
        if plan.get("error"):
            action["reason"] = (
                "the workspace secret scan could not finish: " + plan["error"]
            )
            action["hint"] = "Fix the scanner error, then run checks again."
            action["summary"] = "Workspace scan failed."
            return action
        files = plan["files"]
        if not files:
            action["reason"] = (
                "No supported workspace secrets were found. Private key files and "
                "unsafe paths need manual review."
                if plan["skipped"]
                else "No workspace secret findings need redaction."
            )
            action["hint"] = (
                "Rotate any credential that was already exposed."
            )
            action["summary"] = "No workspace secrets to redact automatically."
            return action
        steps: List[str] = []
        for row in files:
            line_text = ", ".join(str(change["line"]) for change in row["changes"][:8])
            if len(row["changes"]) > 8:
                line_text += ", ..."
            steps.append(
                f"{row['path']}: redact {row['redacted']} value(s) on line(s) {line_text}"
            )
        action["available"] = True
        action["files"] = [row["path"] for row in files]
        action["steps"] = steps
        action["summary"] = (
            f"{plan['secrets']} secret value(s) in {len(files)} workspace file(s) "
            f"would be replaced with {REDACT_PLACEHOLDER}."
        )
        hint = (
            "Rotate any value that was already exposed. Undo restores the previous "
            "files. The undo copy keeps the original file text in a private local "
            "snapshot until undo or cleanup; it is not encrypted by the private lock."
        )
        if plan["skipped"]:
            hint += (
                f" {plan['skipped']} finding(s) need manual review (private keys, "
                "unsafe paths, or file limits)."
            )
        action["hint"] = hint
        return action

    def _apply_workspace_redaction(self) -> Dict[str, Any]:
        self._check_state_root()
        plan = self._workspace_redaction_plan()
        if plan.get("error"):
            raise SecurityActionsError(
                "the workspace secret scan could not finish: " + plan["error"]
            )
        rows = plan["files"]
        if not rows:
            raise SecurityActionsError(
                "no workspace secrets can be redacted safely; nothing was changed"
            )
        for row in rows:
            rel = row["path"]
            if not self._workspace_rel_allowed(rel):
                raise SecurityActionsError(
                    f"{rel} is outside the workspace or is a symbolic link; nothing was changed"
                )
            path = self.root / rel
            try:
                info = path.lstat()
                current = path.read_bytes()
            except OSError as exc:
                raise SecurityActionsError(
                    f"{rel} could not be read safely: {exc}; nothing was changed"
                ) from None
            if _is_symlink(path) or not stat.S_ISREG(info.st_mode):
                raise SecurityActionsError(
                    f"{rel} is not a regular file; nothing was changed"
                )
            if current != row["original"]:
                raise SecurityActionsError(
                    f"{rel} changed after the scan; nothing was changed"
                )
        entries = [
            {
                "path": row["path"],
                "kind": "file",
                "existed": True,
                "mode": row["mode"],
                "content_b64": base64.b64encode(row["original"]).decode("ascii"),
            }
            for row in rows
        ]
        count = sum(row.get("redacted", len(row["changes"])) for row in rows)
        summary = f"redacted {count} secret value(s) in {len(rows)} workspace file(s)"
        undo_id = self._write_snapshot(
            "redact_workspace_secrets", entries, summary
        )
        applied: List[Dict[str, Any]] = []
        try:
            for row in rows:
                rel = row["path"]
                path = self._target_path(rel)
                self._write_workspace_bytes(path, row["new"], row["mode"], rel)
                applied.append(row)
        except Exception as exc:
            rollback_failed: List[str] = []
            for row in reversed(applied):
                try:
                    self._write_workspace_bytes(
                        self.root / row["path"],
                        row["original"],
                        row["mode"],
                        row["path"],
                    )
                except Exception:
                    rollback_failed.append(row["path"])
            if rollback_failed:
                kept = ", ".join(rollback_failed[:8])
                raise SecurityActionsError(
                    "workspace redaction failed and could not restore every changed "
                    f"file ({kept}). The undo snapshot {undo_id} was kept; use Undo "
                    "to restore the files."
                ) from exc
            self._remove_snapshot(undo_id)
            raise
        self._append_audit(
            "applied", "redact_workspace_secrets", True, summary, undo_id
        )
        return {
            "ok": True,
            "action": "redact_workspace_secrets",
            "title": "Redact workspace secrets",
            "detail": (
                summary
                + ". Rotate any value that was already exposed; undo restores the files."
            ),
            "undoable": True,
            "undo_id": undo_id,
            "changed": [
                {
                    "path": row["path"],
                    "redacted": row.get("redacted", len(row["changes"])),
                }
                for row in rows
            ],
        }

    # ------------------------------------------------------------------
    # Permissions
    # ------------------------------------------------------------------
    def _mode_of(self, path: Path, label: str = "") -> int:
        try:
            if self._mode_reader is not None:
                value = self._mode_reader(path)
            else:
                value = stat.S_IMODE(os.lstat(path).st_mode)
            mode = _clean_mode(int(value))
        except (OSError, TypeError, ValueError) as exc:
            raise SecurityActionsError(
                f"could not read permissions for {label or path.name}: {exc}"
            ) from None
        if mode is None:
            raise SecurityActionsError(
                f"could not read permissions for {label or path.name}"
            )
        return mode

    def _set_mode(self, path: Path, mode: int, label: str = "") -> None:
        clean = _clean_mode(int(mode))
        if clean is None:
            raise SecurityActionsError("permission mode is not valid")
        if not self._is_posix():
            raise SecurityActionsError(
                "owner-only mode bits are not supported on this system; nothing was changed"
            )
        try:
            if self._mode_writer is not None:
                self._mode_writer(path, clean)
            else:
                os.chmod(path, clean)
        except OSError as exc:
            raise SecurityActionsError(
                f"could not change permissions for {label or path.name}: {exc}"
            ) from None

    def _windows_acl_state(self, path: Path, label: str = "") -> Optional[bool]:
        reader = self._windows_acl_reader or windows_acl_owner_only
        try:
            value = reader(path)
        except Exception as exc:  # noqa: BLE001 - report a safe message
            raise SecurityActionsError(
                f"could not read the Windows access control list for {label or path.name}: {exc}"
            ) from None
        if value is True:
            return True
        if value is False:
            return False
        return None

    def _windows_acl_snapshot_for(
        self, path: Path, label: str = ""
    ) -> Dict[str, Any]:
        snapshotter = self._windows_acl_snapshotter or windows_acl_snapshot
        try:
            raw = snapshotter(path)
        except Exception as exc:  # noqa: BLE001 - report a safe message
            raise SecurityActionsError(
                f"could not read the Windows access control list for {label or path.name}: {exc}"
            ) from None
        snapshot = validate_windows_acl_snapshot(raw)
        if snapshot is None:
            raise SecurityActionsError(
                "the Windows access control list for "
                f"{label or path.name} could not be read safely"
            )
        return snapshot

    def _windows_acl_apply(self, path: Path, label: str = "") -> None:
        tightener = self._windows_acl_tightener or tighten_windows_acl
        try:
            result = tightener(path)
        except Exception as exc:  # noqa: BLE001 - report a safe message
            raise SecurityActionsError(
                f"could not tighten the Windows access control list for {label or path.name}: {exc}"
            ) from None
        if result is not True:
            raise SecurityActionsError(
                f"the Windows access control list for {label or path.name} could not be tightened"
            )

    def _windows_acl_restore(
        self, path: Path, snapshot: Mapping[str, Any], label: str = ""
    ) -> None:
        restorer = self._windows_acl_restorer or restore_windows_acl
        try:
            result = restorer(path, snapshot)
        except Exception as exc:  # noqa: BLE001 - report a safe message
            raise SecurityActionsError(
                f"could not restore the Windows access control list for {label or path.name}: {exc}"
            ) from None
        if result is not True:
            raise SecurityActionsError(
                f"the Windows access control list for {label or path.name} could not be restored"
            )

    def _encode_windows_acl_snapshot(self, snapshot: Mapping[str, Any]) -> str:
        payload = json.dumps(
            dict(snapshot), sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode("utf-8")
        if len(payload) > MAX_ACL_SNAPSHOT_BYTES:
            raise SecurityActionsError(
                "the Windows access control list snapshot is too large to save"
            )
        return base64.b64encode(payload).decode("ascii")

    def _decode_windows_acl_snapshot(self, content: Any) -> Dict[str, Any]:
        if not isinstance(content, str):
            raise SecurityActionsError(
                "the undo snapshot has damaged access control list data"
            )
        if len(content) > (MAX_ACL_SNAPSHOT_BYTES * 4 // 3) + 16:
            raise SecurityActionsError(
                "the undo snapshot access control list data is too large"
            )
        try:
            raw = base64.b64decode(content.encode("ascii"), validate=True)
        except (ValueError, binascii.Error, UnicodeError):
            raise SecurityActionsError(
                "the undo snapshot has damaged access control list data"
            ) from None
        if len(raw) > MAX_ACL_SNAPSHOT_BYTES:
            raise SecurityActionsError(
                "the undo snapshot access control list data is too large"
            )
        try:
            value = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeError):
            raise SecurityActionsError(
                "the undo snapshot has damaged access control list data"
            ) from None
        snapshot = validate_windows_acl_snapshot(value)
        if snapshot is None:
            raise SecurityActionsError(
                "the undo snapshot has damaged access control list data"
            )
        return snapshot

    def _windows_permission_plan(self) -> Tuple[List[Dict[str, Any]], List[str]]:
        plan: List[Dict[str, Any]] = []
        blocked: List[str] = []
        for relative in _PERMISSION_PATHS:
            if not self._chain_safe(relative):
                blocked.append(relative)
                continue
            path = self.root / relative
            try:
                info = path.lstat()
            except OSError:
                continue
            if relative in _PRIVATE_DIR_SET:
                if not stat.S_ISDIR(info.st_mode):
                    continue
                kind = "directory"
            else:
                if not stat.S_ISREG(info.st_mode):
                    continue
                kind = "file"
            try:
                state = self._windows_acl_state(path, relative)
            except SecurityActionsError:
                blocked.append(relative)
                continue
            if state is None:
                blocked.append(relative)
                continue
            if state is True:
                continue
            plan.append(
                {
                    "path": relative,
                    "kind": kind,
                    "from_label": "shared access",
                    "to_label": "owner only",
                }
            )
        return plan, blocked

    def _permission_plan(self) -> Tuple[List[Dict[str, Any]], List[str]]:
        """Return internal change rows and blocked symbolic-link paths."""
        plan: List[Dict[str, Any]] = []
        blocked: List[str] = []
        if self._is_windows():
            return self._windows_permission_plan()
        if not self._is_posix():
            return plan, blocked
        for relative in _PERMISSION_PATHS:
            if not self._chain_safe(relative):
                blocked.append(relative)
                continue
            path = self.root / relative
            try:
                info = path.lstat()
            except OSError:
                continue
            if relative in _PRIVATE_DIR_SET:
                if not stat.S_ISDIR(info.st_mode):
                    continue
                kind = "directory"
                target_mode = 0o700
            else:
                if not stat.S_ISREG(info.st_mode):
                    continue
                kind = "file"
                target_mode = 0o600
            try:
                current = self._mode_of(path, relative)
            except SecurityActionsError:
                blocked.append(relative)
                continue
            if current & 0o077:
                plan.append(
                    {
                        "path": relative,
                        "kind": kind,
                        "from_mode": current,
                        "to_mode": target_mode,
                    }
                )
        return plan, blocked

    def _preview_permissions(self) -> Dict[str, Any]:
        action: Dict[str, Any] = {
            "id": "tighten_permissions",
            "title": "Tighten private file permissions",
            "why": (
                "Private OffGrid files can hold chats, keys, notes, and learning "
                "data. Other local users should not read or change them."
            ),
            "apply_supported": True,
            "available": False,
            "reason": "",
            "hint": "",
            "changes": [],
            "blocked": [],
        }
        if not self._is_posix() and not self._is_windows():
            action["apply_supported"] = False
            action["reason"] = (
                "Owner-only permissions are not supported on this system."
            )
            action["hint"] = "No system commands were used."
            action["summary"] = "Not available on this system."
            return action
        plan, blocked = self._permission_plan()
        action["blocked"] = list(blocked)
        if self._is_windows():
            action["changes"] = [
                {
                    "path": row["path"],
                    "kind": row["kind"],
                    "from": row["from_label"],
                    "to": row["to_label"],
                }
                for row in plan
            ]
        else:
            action["changes"] = [
                {
                    "path": row["path"],
                    "kind": row["kind"],
                    "from": _format_mode(row["from_mode"]),
                    "to": _format_mode(row["to_mode"]),
                }
                for row in plan
            ]
        if blocked:
            if self._is_windows():
                action["reason"] = (
                    "A known private path is a symbolic link or its Windows access "
                    "control list cannot be read: " + ", ".join(blocked[:8])
                )
                action["hint"] = (
                    "Move the symbolic link aside, or repair the access control list, then run checks again."
                )
            else:
                action["reason"] = (
                    "A known private path is a symbolic link or cannot be read: "
                    + ", ".join(blocked[:8])
                )
                action["hint"] = (
                    "Move the symbolic link aside and let OffGrid keep state in the workspace."
                )
            action["summary"] = "Blocked by an unsafe private path."
        elif not plan:
            action["reason"] = (
                "All known private OffGrid paths are already owner-only."
            )
            action["summary"] = "No permission changes are needed."
        else:
            action["available"] = True
            action["summary"] = (
                f"{len(plan)} private path(s) would become owner-only."
            )
            if self._is_windows():
                action["hint"] = (
                    "This rebuilds the Windows DACL to remove inherited and extra access, saves the "
                    "previous owner and access control list for undo, and keeps only your account."
                )
        return action

    def _apply_windows_permissions(self) -> Dict[str, Any]:
        self._check_state_root()
        plan, blocked = self._windows_permission_plan()
        if blocked:
            raise SecurityActionsError(
                "refusing to change permissions while a private path is a symbolic link or its access control list cannot be read: "
                + ", ".join(blocked[:8])
            )
        if not plan:
            raise SecurityActionsError("no permission changes are needed")
        snapshots: Dict[str, Dict[str, Any]] = {}
        entries: List[Dict[str, Any]] = []
        for row in plan:
            path = self._target_path(row["path"])
            if _is_symlink(path):
                raise SecurityActionsError(
                    f"{row['path']} is a symbolic link; nothing was changed"
                )
            snapshot = self._windows_acl_snapshot_for(path, row["path"])
            snapshots[row["path"]] = snapshot
            entries.append(
                {
                    "path": row["path"],
                    "kind": row["kind"],
                    "existed": True,
                    "mode": None,
                    "content_b64": self._encode_windows_acl_snapshot(snapshot),
                }
            )
        undo_id = self._write_snapshot(
            "tighten_permissions",
            entries,
            f"owner-only permissions for {len(plan)} private path(s)",
        )
        attempted: List[Dict[str, Any]] = []
        changed: List[Dict[str, Any]] = []
        try:
            for row in plan:
                path = self._target_path(row["path"])
                if _is_symlink(path):
                    raise SecurityActionsError(
                        f"{row['path']} became a symbolic link; nothing more was changed"
                    )
                attempted.append(row)
                self._windows_acl_apply(path, row["path"])
                if self._windows_acl_state(path, row["path"]) is not True:
                    raise SecurityActionsError(
                        f"the Windows access control list for {row['path']} did not verify as owner-only"
                    )
                changed.append(
                    {
                        "path": row["path"],
                        "kind": row["kind"],
                        "from": row["from_label"],
                        "to": row["to_label"],
                    }
                )
        except Exception as exc:
            rollback_failed: List[str] = []
            for row in reversed(attempted):
                try:
                    self._windows_acl_restore(
                        self._target_path(row["path"]),
                        snapshots[row["path"]],
                        row["path"],
                    )
                except SecurityActionsError:
                    rollback_failed.append(row["path"])
            if rollback_failed:
                raise SecurityActionsError(
                    "Windows permission tightening failed and could not restore every changed path ("
                    + ", ".join(rollback_failed[:8])
                    + f"). The undo snapshot {undo_id} was kept; use Undo to restore the access control lists."
                ) from exc
            self._remove_snapshot(undo_id)
            detail = (
                str(exc)
                if isinstance(exc, SecurityActionsError)
                else "Windows permission tightening failed"
            )
            raise SecurityActionsError(
                "Windows permission tightening failed; the previous access "
                f"control lists were restored: {detail}"
            ) from exc
        summary = f"tightened permissions on {len(changed)} private path(s)"
        self._append_audit("applied", "tighten_permissions", True, summary, undo_id)
        return {
            "ok": True,
            "action": "tighten_permissions",
            "title": "Tighten private file permissions",
            "detail": "Private OffGrid paths now have owner-only access control lists.",
            "undoable": True,
            "undo_id": undo_id,
            "changed": changed,
        }

    def _apply_permissions(self) -> Dict[str, Any]:
        if self._is_windows():
            return self._apply_windows_permissions()
        if not self._is_posix():
            raise SecurityActionsError(
                "owner-only permission bits are not supported on this system; use file properties or access control lists"
            )
        self._check_state_root()
        plan, blocked = self._permission_plan()
        if blocked:
            raise SecurityActionsError(
                "refusing to change permissions while a private path is a symbolic link or unreadable: "
                + ", ".join(blocked[:8])
            )
        if not plan:
            raise SecurityActionsError("no permission changes are needed")
        entries = [
            {
                "path": row["path"],
                "kind": row["kind"],
                "existed": True,
                "mode": row["from_mode"],
                "content_b64": None,
            }
            for row in plan
        ]
        undo_id = self._write_snapshot(
            "tighten_permissions",
            entries,
            f"owner-only permissions for {len(plan)} private path(s)",
        )
        changed: List[Dict[str, Any]] = []
        try:
            for row in plan:
                path = self._target_path(row["path"])
                if _is_symlink(path):
                    raise SecurityActionsError(
                        f"{row['path']} became a symbolic link; nothing more was changed"
                    )
                self._set_mode(path, row["to_mode"], row["path"])
                changed.append(
                    {
                        "path": row["path"],
                        "kind": row["kind"],
                        "from": _format_mode(row["from_mode"]),
                        "to": _format_mode(row["to_mode"]),
                    }
                )
        except Exception:
            # Restore the few modes that were already changed.
            for row in reversed(plan[: len(changed)]):
                try:
                    self._set_mode(self.root / row["path"], row["from_mode"], row["path"])
                except SecurityActionsError:
                    pass
            self._remove_snapshot(undo_id)
            raise
        summary = f"tightened permissions on {len(changed)} private path(s)"
        self._append_audit("applied", "tighten_permissions", True, summary, undo_id)
        return {
            "ok": True,
            "action": "tighten_permissions",
            "title": "Tighten private file permissions",
            "detail": "Private OffGrid paths are now owner-only.",
            "undoable": True,
            "undo_id": undo_id,
            "changed": changed,
        }

    # ------------------------------------------------------------------
    # Hub devices (read-only preview; apply through HubAccessStore)
    # ------------------------------------------------------------------
    def _stale_threshold_label(self) -> str:
        seconds = self._stale_after_seconds
        if seconds >= 86400 and seconds % 86400 == 0:
            days = int(seconds // 86400)
            return f"{days} day" + ("s" if days != 1 else "")
        if seconds >= 3600 and seconds % 3600 == 0:
            hours = int(seconds // 3600)
            return f"{hours} hour" + ("s" if hours != 1 else "")
        minutes = max(1, int(round(seconds / 60.0)))
        return f"{minutes} minute" + ("s" if minutes != 1 else "")

    def _read_hub_state_readonly(self) -> Tuple[List[Dict[str, Any]], int]:
        """Read active devices and pending code count without writing state."""
        relative = _HUB_STATE_RELATIVE
        path = self.root / relative
        if not self._chain_safe(relative):
            raise SecurityActionsError(
                "the hub access state path is a symbolic link or unsafe; move it aside first"
            )
        if not path.exists():
            return [], 0
        if _is_symlink(path) or not path.is_file():
            raise SecurityActionsError(
                "the hub access state path is not a regular file"
            )
        try:
            size = path.stat().st_size
        except OSError as exc:
            raise SecurityActionsError(
                f"the hub access state could not be read: {exc}"
            ) from None
        if size > MAX_SNAPSHOT_CONTENT_BYTES:
            raise SecurityActionsError(
                "the hub access state is too large to read safely"
            )
        try:
            raw = path.read_bytes()
            payload = json.loads(raw.decode("utf-8"))
        except (OSError, ValueError, UnicodeError) as exc:
            raise SecurityActionsError(
                f"the hub access state could not be read: {exc}"
            ) from None
        if not isinstance(payload, dict) or payload.get("version") != 1:
            raise SecurityActionsError(
                "the hub access state has an unexpected format; pair devices again or repair the file"
            )
        now = self._now()
        pending_codes = 0
        codes_raw = payload.get("codes")
        if isinstance(codes_raw, dict):
            for item in codes_raw.values():
                if pending_codes >= 64:
                    break
                if not isinstance(item, dict):
                    continue
                expires = _safe_number(item.get("expires_at"))
                if expires is None or expires <= now:
                    continue
                pending_codes += 1
        devices_raw = payload.get("devices")
        if not isinstance(devices_raw, dict):
            return [], pending_codes
        seen_ids = set()
        devices: List[Dict[str, Any]] = []
        for item in devices_raw.values():
            if len(devices) >= 64:
                break
            if not isinstance(item, dict):
                continue
            ident = item.get("id")
            if not isinstance(ident, str) or not ident.strip():
                continue
            ident = ident.strip()[:64]
            if ident in seen_ids:
                continue
            created = _safe_number(item.get("created_at"))
            last_seen = _safe_number(item.get("last_seen_at"))
            expires = _safe_number(item.get("expires_at"))
            if created is None or last_seen is None or expires is None:
                continue
            idle = _safe_number(item.get("idle_seconds"))
            if idle is None or idle < 1.0:
                idle = float(DEFAULT_DEVICE_IDLE_SECONDS)
            if expires <= now or now - last_seen >= idle:
                continue
            seen_ids.add(ident)
            devices.append(
                {
                    "id": ident,
                    "label": _safe_label(item.get("label")),
                    "created_at": min(created, now),
                    "last_seen_at": min(max(last_seen, created), now),
                    "expires_at": expires,
                    "stale": (now - last_seen) >= self._stale_after_seconds,
                }
            )
        devices.sort(key=lambda row: (row["created_at"], row["id"]))
        return devices, pending_codes

    def _read_hub_devices_readonly(self) -> List[Dict[str, Any]]:
        """Read active devices without creating, chmodding or pruning state."""
        return self._read_hub_state_readonly()[0]

    def _preview_rotation(self) -> Dict[str, Any]:
        action: Dict[str, Any] = {
            "id": "rotate_hub_access_key",
            "title": "Rotate local hub access",
            "why": (
                "A fresh hub access state signs out every device and clears pending "
                "pairing codes after a device is lost, shared, or no longer trusted."
            ),
            "apply_supported": True,
            "available": False,
            "reason": "",
            "hint": "",
            "summary": "",
            "device_count": 0,
            "pending_code_count": 0,
            "scope": "local hub access store",
        }
        try:
            devices, pending_codes = self._read_hub_state_readonly()
        except SecurityActionsError as exc:
            action["reason"] = redact_secrets(str(exc), 300)
            action["hint"] = (
                "Move a symbolic link aside, or repair the hub access state file, "
                "before rotating local hub access."
            )
            action["summary"] = "Hub access state could not be read safely."
            return action
        action["device_count"] = len(devices)
        action["pending_code_count"] = pending_codes
        if not devices and not pending_codes:
            if (self.root / _HUB_STATE_RELATIVE).exists():
                action["reason"] = (
                    "No active paired devices or pending pairing codes were found."
                )
            else:
                action["reason"] = (
                    "No hub access state was found; there are no paired devices or "
                    "pairing codes to clear."
                )
            action["hint"] = "Pair a device from the hub only when you need it."
            action["summary"] = "No hub access to rotate."
            return action
        action["available"] = True
        action["summary"] = (
            f"{len(devices)} paired device(s) and {pending_codes} pending pairing "
            "code(s) would be cleared."
        )
        action["hint"] = (
            "Confirmation revokes every paired device and clears pending pairing "
            "codes in the local hub access store. It does not change the Studio "
            "access key file. On a hub phone, also run: "
            "sh scripts/termux_hub.sh --sign-out-all."
        )
        return action

    def _preview_studio_key_rotation(self) -> Dict[str, Any]:
        action: Dict[str, Any] = {
            "id": "rotate_studio_access_key",
            "title": "Rotate local Studio access key",
            "why": (
                "Replacing the local Studio access key makes a copied key file "
                "useless and ends browser sessions after Studio restarts."
            ),
            "apply_supported": True,
            "available": False,
            "reason": "",
            "hint": "",
            "summary": "",
            "key_file": _STUDIO_KEY_RELATIVE,
            "scope": "local Studio access key file",
            "restart_required": True,
            "sessions_invalidated": True,
            "paired_devices_unchanged": True,
        }
        if not self._chain_safe(_STUDIO_KEY_RELATIVE):
            action["reason"] = (
                "the Studio access key path is a symbolic link or unsafe"
            )
            action["hint"] = (
                "Move the symbolic link aside and keep the Studio access key "
                "inside the real workspace."
            )
            action["summary"] = "Studio access key path is unsafe."
            return action
        key_path = self.root / _STUDIO_KEY_RELATIVE
        if not key_path.exists():
            action["reason"] = (
                f"No local Studio access key file was found at {_STUDIO_KEY_RELATIVE}."
            )
            action["hint"] = (
                "Start Studio with --access-key-file .offgrid/studio-key to manage "
                "that key here. On a hub phone, run: "
                "sh scripts/termux_hub.sh --sign-out-all."
            )
            action["summary"] = "No Studio access key file to rotate."
            return action
        try:
            self._studio_key_info()
        except SecurityActionsError as exc:
            action["reason"] = redact_secrets(str(exc), 300)
            action["hint"] = (
                "Repair or move aside the unsafe Studio access key path before "
                "rotating it."
            )
            action["summary"] = "Studio access key file could not be read safely."
            return action
        action["available"] = True
        action["summary"] = (
            f"The Studio access key at {_STUDIO_KEY_RELATIVE} would be replaced "
            "with a new random key."
        )
        action["hint"] = (
            "Confirmation writes the new key atomically with owner-only "
            "permissions and saves the old key in a private undo snapshot under "
            ".offgrid/command-center/security-undos until undo or discard. "
            "Existing browser sessions end after Studio restarts; paired hub "
            "devices are not changed (use Rotate local hub access if they must "
            "pair again). Read the new key from .offgrid/studio-key and start "
            "Studio with --access-key-file .offgrid/studio-key. On a hub phone, "
            "run: sh scripts/termux_hub.sh --sign-out-all."
        )
        return action

    def _preview_hub(self) -> Dict[str, Any]:
        action: Dict[str, Any] = {
            "id": "revoke_paired_device",
            "title": "Revoke paired hub devices",
            "why": (
                "A lost or unused phone or tablet can still open the hub while its "
                "session is valid. Revoke it when it is not needed."
            ),
            "apply_supported": True,
            "available": False,
            "reason": "",
            "hint": "",
            "targets": [],
            "stale_ids": [],
            "stale_after_seconds": self._stale_after_seconds,
            "options": [
                {"name": "device_id", "kind": "text", "description": "One target id from targets"},
                {"name": "stale", "kind": "boolean", "description": "Revoke devices not seen recently"},
                {"name": "all", "kind": "boolean", "description": "Revoke every paired device"},
            ],
        }
        try:
            devices = self._read_hub_devices_readonly()
        except SecurityActionsError as exc:
            action["reason"] = redact_secrets(str(exc), 300)
            action["hint"] = (
                "Move a symbolic link aside, or repair the hub access state file, before revoking devices."
            )
            action["summary"] = "Hub devices could not be read safely."
            return action
        stale_ids = [row["id"] for row in devices if row["stale"]]
        action["targets"] = devices
        action["stale_ids"] = stale_ids
        if not devices:
            action["reason"] = "No active paired devices were found."
            action["hint"] = "Pair a device from the hub only when you need it."
            action["summary"] = "No paired devices to revoke."
            return action
        action["available"] = True
        if stale_ids:
            action["summary"] = (
                f"{len(devices)} active paired device(s); {len(stale_ids)} not seen for "
                f"{self._stale_threshold_label()}."
            )
        else:
            action["summary"] = f"{len(devices)} active paired device(s)."
        action["hint"] = (
            "Pass device_id for one device, stale=true for devices not seen for "
            f"{self._stale_threshold_label()}, or all=true for every device."
        )
        return action

    def _parse_revoke_options(
        self, options: Any
    ) -> Tuple[str, Optional[str]]:
        if options is None:
            options = {}
        if not isinstance(options, dict):
            raise SecurityActionsError("options must be an object")
        unknown = set(options) - {"device_id", "stale", "all"}
        if unknown:
            raise SecurityActionsError(
                "unknown option(s): " + ", ".join(sorted(str(item) for item in unknown))
            )
        stale = options.get("stale", False)
        all_devices = options.get("all", False)
        if not isinstance(stale, bool) or not isinstance(all_devices, bool):
            raise SecurityActionsError("stale and all options must be true or false")
        device_id = options.get("device_id")
        selected: List[str] = []
        clean_id: Optional[str] = None
        if device_id is not None:
            if not isinstance(device_id, str) or not device_id.strip():
                raise SecurityActionsError("device_id must be text")
            clean_id = device_id.strip()
            if len(clean_id) > 64 or any(ord(ch) < 32 or ord(ch) == 127 for ch in clean_id):
                raise SecurityActionsError("device_id is not valid")
            selected.append("device")
        if stale:
            selected.append("stale")
        if all_devices:
            selected.append("all")
        if len(selected) != 1:
            raise SecurityActionsError(
                "choose exactly one: device_id, stale=true, or all=true"
            )
        if selected[0] == "device":
            return "device", clean_id
        return selected[0], None

    def _new_hub_store(self) -> Any:
        if self._hub_store_factory is not None:
            return self._hub_store_factory(self.root)
        return HubAccessStore(self.root, clock=self._clock)

    def _hub_snapshot_entries(self) -> List[Dict[str, Any]]:
        if not self._chain_safe(_HUB_STATE_RELATIVE) or not self._chain_safe(
            _HUB_DIR_RELATIVE
        ):
            raise SecurityActionsError(
                "the hub access state path is a symbolic link or unsafe; nothing was changed"
            )
        state_path = self.root / _HUB_STATE_RELATIVE
        dir_path = self.root / _HUB_DIR_RELATIVE
        entries: List[Dict[str, Any]] = []
        if state_path.exists():
            if _is_symlink(state_path) or not state_path.is_file():
                raise SecurityActionsError(
                    "the hub access state path is not a regular file; nothing was changed"
                )
            try:
                content = state_path.read_bytes()
            except OSError as exc:
                raise SecurityActionsError(
                    f"the hub access state could not be saved for undo: {exc}"
                ) from None
            if len(content) > MAX_SNAPSHOT_CONTENT_BYTES:
                raise SecurityActionsError(
                    "the hub access state is too large to save for undo"
                )
            mode = self._mode_of(state_path, _HUB_STATE_RELATIVE) if self._is_posix() else None
            entries.append(
                {
                    "path": _HUB_STATE_RELATIVE,
                    "kind": "file",
                    "existed": True,
                    "mode": mode,
                    "content_b64": base64.b64encode(content).decode("ascii"),
                }
            )
        else:
            entries.append(
                {
                    "path": _HUB_STATE_RELATIVE,
                    "kind": "file",
                    "existed": False,
                    "mode": None,
                    "content_b64": None,
                }
            )
        if dir_path.exists():
            if _is_symlink(dir_path) or not dir_path.is_dir():
                raise SecurityActionsError(
                    "the .offgrid path is not a folder; nothing was changed"
                )
            dir_mode = self._mode_of(dir_path, _HUB_DIR_RELATIVE) if self._is_posix() else None
            entries.append(
                {
                    "path": _HUB_DIR_RELATIVE,
                    "kind": "dir",
                    "existed": True,
                    "mode": dir_mode,
                    "content_b64": None,
                }
            )
        return entries

    def _is_stale_device(self, device: Dict[str, Any], now: float) -> bool:
        last_seen = _safe_number(device.get("last_seen_at"))
        if last_seen is None:
            return False
        return (now - last_seen) >= self._stale_after_seconds

    def _apply_hub_revoke(self, options: Any) -> Dict[str, Any]:
        scope, device_id = self._parse_revoke_options(options)
        self._check_state_root()
        current_devices = self._read_hub_devices_readonly()
        if scope == "device":
            if not any(row.get("id") == device_id for row in current_devices):
                raise SecurityActionsError(
                    "no active paired device has that id; refresh the preview and try again"
                )
        elif scope == "stale":
            if not any(row.get("stale") for row in current_devices):
                raise SecurityActionsError(
                    f"no paired devices were not seen for {self._stale_threshold_label()}"
                )
        elif not current_devices:
            raise SecurityActionsError("no paired devices were found to revoke")
        entries = self._hub_snapshot_entries()
        if scope == "device":
            summary_preview = "revoke one paired hub device"
        elif scope == "stale":
            summary_preview = f"revoke devices not seen for {self._stale_threshold_label()}"
        else:
            summary_preview = "revoke all paired hub devices"
        undo_id = self._write_snapshot("revoke_paired_device", entries, summary_preview)
        mutated = False
        try:
            store = self._new_hub_store()
            if scope == "device":
                devices = list(store.list_devices())
                match = next((row for row in devices if row.get("id") == device_id), None)
                if match is None:
                    raise SecurityActionsError(
                        "no active paired device has that id; refresh the preview and try again"
                    )
                revoked = store.revoke_device(device_id)
                if not revoked:
                    raise SecurityActionsError(
                        "the paired device could not be revoked; it may have changed"
                    )
                mutated = True
                label = _safe_label(match.get("label"))
                count = 1
                revoked_devices = [{"id": device_id or "", "label": label}]
                summary = f"revoked paired device {label!r}"
            elif scope == "stale":
                now = self._now()
                devices = list(store.list_devices())
                stale = [row for row in devices if self._is_stale_device(row, now)]
                if not stale:
                    raise SecurityActionsError(
                        f"no paired devices were not seen for {self._stale_threshold_label()}"
                    )
                revoked_devices = []
                for row in stale:
                    ident = str(row.get("id") or "")
                    if store.revoke_device(ident):
                        mutated = True
                        revoked_devices.append(
                            {"id": ident, "label": _safe_label(row.get("label"))}
                        )
                count = len(revoked_devices)
                if count == 0:
                    raise SecurityActionsError("no stale paired devices could be revoked")
                summary = f"revoked {count} stale paired device(s)"
            else:
                count = int(store.revoke_all_devices())
                if count <= 0:
                    raise SecurityActionsError("no paired devices were found to revoke")
                mutated = True
                revoked_devices = []
                summary = f"revoked {count} paired device(s)"
        except SecurityActionsError:
            if not mutated:
                self._remove_snapshot(undo_id)
            raise
        except HubAccessError as exc:
            if not mutated:
                self._remove_snapshot(undo_id)
            raise SecurityActionsError(
                "the hub access store refused the change: " + redact_secrets(str(exc), 300)
            ) from None
        except Exception:
            if not mutated:
                self._remove_snapshot(undo_id)
            raise
        self._append_audit("applied", "revoke_paired_device", True, summary, undo_id)
        return {
            "ok": True,
            "action": "revoke_paired_device",
            "title": "Revoke paired hub devices",
            "detail": summary + ".",
            "undoable": True,
            "undo_id": undo_id,
            "count": count,
            "devices": revoked_devices,
        }

    def _apply_rotation(self) -> Dict[str, Any]:
        self._check_state_root()
        current_devices, current_codes = self._read_hub_state_readonly()
        if not current_devices and not current_codes:
            return {
                "ok": True,
                "action": "rotate_hub_access_key",
                "title": "Rotate local hub access",
                "detail": "No paired devices or pending pairing codes were found; nothing was changed.",
                "undoable": False,
                "undo_id": "",
                "changed": False,
                "devices_revoked": 0,
                "codes_cleared": 0,
                "count": 0,
            }
        entries = self._hub_snapshot_entries()
        summary_preview = (
            f"revoke {len(current_devices)} paired hub device(s) and clear "
            f"{current_codes} pending pairing code(s)"
        )
        undo_id = self._write_snapshot(
            "rotate_hub_access_key", entries, summary_preview
        )
        mutated = False
        revoked = 0
        codes = 0
        try:
            store = self._new_hub_store()
            reset = getattr(store, "revoke_all_access", None)
            if callable(reset):
                result = reset()
                if not isinstance(result, dict):
                    raise SecurityActionsError(
                        "the hub access store returned an invalid rotation result"
                    )
                try:
                    revoked = max(0, int(result.get("devices") or 0))
                    codes = max(0, int(result.get("codes") or 0))
                except (TypeError, ValueError):
                    raise SecurityActionsError(
                        "the hub access store returned an invalid rotation result"
                    ) from None
                mutated = bool(revoked or codes)
            else:
                revoked = max(0, int(store.revoke_all_devices() or 0))
                mutated = bool(revoked)
                codes = max(0, int(store.clear_pairing_codes() or 0))
                mutated = mutated or bool(codes)
            if not mutated:
                self._remove_snapshot(undo_id)
                return {
                    "ok": True,
                    "action": "rotate_hub_access_key",
                    "title": "Rotate local hub access",
                    "detail": "No paired devices or pending pairing codes were found; nothing was changed.",
                    "undoable": False,
                    "undo_id": "",
                    "changed": False,
                    "devices_revoked": 0,
                    "codes_cleared": 0,
                    "count": 0,
                }
        except SecurityActionsError:
            if mutated:
                raise SecurityActionsError(
                    "hub access rotation stopped after some changes. The undo "
                    f"snapshot {undo_id} was kept; use Undo to restore the previous "
                    "hub access state."
                ) from None
            self._remove_snapshot(undo_id)
            raise
        except HubAccessError as exc:
            if mutated:
                raise SecurityActionsError(
                    "hub access rotation stopped after some changes. The undo "
                    f"snapshot {undo_id} was kept; use Undo to restore the previous "
                    "hub access state."
                ) from exc
            self._remove_snapshot(undo_id)
            raise SecurityActionsError(
                "the hub access store refused the change: "
                + redact_secrets(str(exc), 300)
            ) from None
        except Exception as exc:  # noqa: BLE001 - keep the failure clear
            if mutated:
                raise SecurityActionsError(
                    "hub access rotation failed after some changes. The undo "
                    f"snapshot {undo_id} was kept; use Undo to restore the previous "
                    "hub access state."
                ) from exc
            self._remove_snapshot(undo_id)
            raise
        summary = (
            f"rotated local hub access: revoked {revoked} paired device(s) and "
            f"cleared {codes} pending pairing code(s)"
        )
        self._append_audit("applied", "rotate_hub_access_key", True, summary, undo_id)
        return {
            "ok": True,
            "action": "rotate_hub_access_key",
            "title": "Rotate local hub access",
            "detail": (
                summary
                + ". Pair each device again with a new code. This did not change a "
                "Studio access key file; on a hub phone run: "
                "sh scripts/termux_hub.sh --sign-out-all."
            ),
            "undoable": True,
            "undo_id": undo_id,
            "changed": True,
            "devices_revoked": revoked,
            "codes_cleared": codes,
            "count": revoked,
        }

    # ------------------------------------------------------------------
    # Local Studio access key file
    # ------------------------------------------------------------------
    def _studio_key_info(self) -> Dict[str, Any]:
        """Read the managed Studio key file without writing or logging it."""
        relative = _STUDIO_KEY_RELATIVE
        if not self._chain_safe(relative):
            raise SecurityActionsError(
                "the Studio access key path is a symbolic link or unsafe; "
                "move it aside first"
            )
        path = self.root / relative
        if not path.exists():
            raise SecurityActionsError(
                f"no local Studio access key file was found at {relative}"
            )
        if _is_symlink(path) or not path.is_file():
            raise SecurityActionsError(
                "the Studio access key path is not a regular file"
            )
        try:
            size = path.stat().st_size
        except OSError as exc:
            raise SecurityActionsError(
                f"the Studio access key file could not be read: {exc}"
            ) from None
        if size > MAX_STUDIO_KEY_BYTES:
            raise SecurityActionsError(
                "the Studio access key file is too large to rotate safely"
            )
        try:
            raw = path.read_bytes()
            text = raw.decode("utf-8")
        except (OSError, UnicodeError) as exc:
            raise SecurityActionsError(
                f"the Studio access key file could not be read: {exc}"
            ) from None
        if "\x00" in text:
            raise SecurityActionsError(
                "the Studio access key file contains invalid text"
            )
        key = text.strip()
        if not key:
            raise SecurityActionsError("the Studio access key file is empty")
        return {"path": path, "bytes": raw, "text": key}

    def _studio_key_snapshot_entries(
        self, info: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        if not self._chain_safe(_STUDIO_KEY_RELATIVE) or not self._chain_safe(
            _HUB_DIR_RELATIVE
        ):
            raise SecurityActionsError(
                "the Studio access key path is a symbolic link or unsafe; "
                "nothing was changed"
            )
        entries: List[Dict[str, Any]] = [
            {
                "path": _STUDIO_KEY_RELATIVE,
                "kind": "file",
                "existed": True,
                "mode": (
                    self._mode_of(info["path"], _STUDIO_KEY_RELATIVE)
                    if self._is_posix()
                    else None
                ),
                "content_b64": base64.b64encode(info["bytes"]).decode("ascii"),
            }
        ]
        dir_path = self.root / _HUB_DIR_RELATIVE
        if dir_path.exists():
            if _is_symlink(dir_path) or not dir_path.is_dir():
                raise SecurityActionsError(
                    "the .offgrid path is not a folder; nothing was changed"
                )
            entries.append(
                {
                    "path": _HUB_DIR_RELATIVE,
                    "kind": "dir",
                    "existed": True,
                    "mode": (
                        self._mode_of(dir_path, _HUB_DIR_RELATIVE)
                        if self._is_posix()
                        else None
                    ),
                    "content_b64": None,
                }
            )
        return entries

    def _apply_studio_key_rotation(self) -> Dict[str, Any]:
        from .studio import rotate_access_key_file

        self._check_state_root()
        info = self._studio_key_info()
        entries = self._studio_key_snapshot_entries(info)
        undo_id = self._write_snapshot(
            "rotate_studio_access_key",
            entries,
            "replace the local Studio access key file; the old key is kept in "
            "this private undo snapshot until undo or discard",
        )
        try:
            report = rotate_access_key_file(info["path"])
        except Exception as exc:  # noqa: BLE001 - keep the failure clear
            current_changed = True
            try:
                current_changed = (
                    (self.root / _STUDIO_KEY_RELATIVE).read_bytes() != info["bytes"]
                )
            except OSError:
                current_changed = True
            if current_changed:
                raise SecurityActionsError(
                    "Studio access key rotation failed after some changes. The "
                    f"undo snapshot {undo_id} was kept; use Undo to restore the "
                    "previous Studio access key file."
                ) from exc
            self._remove_snapshot(undo_id)
            raise SecurityActionsError(
                "the Studio access key file could not be rotated; the previous "
                "key was kept: " + redact_secrets(str(exc), 300)
            ) from exc
        if not isinstance(report, dict) or report.get("changed") is not True:
            self._remove_snapshot(undo_id)
            raise SecurityActionsError(
                "the Studio access key file was not changed; nothing was rotated"
            )
        try:
            current_bytes = (self.root / _STUDIO_KEY_RELATIVE).read_bytes()
        except OSError:
            current_bytes = None
        if current_bytes == info["bytes"]:
            self._remove_snapshot(undo_id)
            raise SecurityActionsError(
                "the Studio access key file was not changed; nothing was rotated"
            )
        if current_bytes is None:
            raise SecurityActionsError(
                "Studio access key rotation finished but the key file is now "
                "missing. The undo snapshot "
                f"{undo_id} was kept; use Undo to restore the previous Studio "
                "access key file."
            )
        summary = (
            "rotated the local Studio access key file; restart Studio and read "
            "the new key from .offgrid/studio-key; paired hub devices were not changed"
        )
        warning = str(report.get("warning") or "").strip()
        if warning:
            summary += "; warning: " + redact_secrets(warning, 200)
        self._append_audit(
            "applied", "rotate_studio_access_key", True, summary, undo_id
        )
        return {
            "ok": True,
            "action": "rotate_studio_access_key",
            "title": "Rotate local Studio access key",
            "detail": (
                summary
                + ". Existing browser sessions end after Studio restarts. The old "
                "key is in a private undo snapshot until undo or discard."
            ),
            "undoable": True,
            "undo_id": undo_id,
            "changed": True,
            "key_file": _STUDIO_KEY_RELATIVE,
            "restart_required": True,
            "sessions_invalidated": True,
            "paired_devices_unchanged": True,
            "old_key_saved_for_undo": True,
        }

    # ------------------------------------------------------------------
    # Runtime verification (read-only)
    # ------------------------------------------------------------------
    def _verification_runtime(self) -> Any:
        if self._runtime is not None:
            return self._runtime
        if self._runtime_factory is not None:
            return self._runtime_factory()
        from .embedded_runtime import EmbeddedRuntime

        return EmbeddedRuntime(self.root)

    def _verify_runtime_action(self) -> Dict[str, Any]:
        from .embedded_runtime import EmbeddedRuntimeError

        checked_at = self._now()
        report: Dict[str, Any] = {
            "ok": False,
            "status": "failed",
            "detail": "",
            "runtime": {"found": False, "verified": None, "files": 0, "note": ""},
            "model": {"found": False, "filename": "", "verified": None, "note": ""},
            "checked_at": checked_at,
        }
        errors: List[str] = []
        try:
            runtime = self._verification_runtime()
        except Exception as exc:  # noqa: BLE001 - report a clear failed check
            report["detail"] = redact_secrets(
                f"the embedded runtime could not be opened for verification: {exc}", 300
            )
            return report

        status: Dict[str, Any] = {}
        getter = getattr(runtime, "status", None)
        if callable(getter):
            try:
                raw_status = getter()
                if isinstance(raw_status, dict):
                    status = raw_status
            except Exception as exc:  # noqa: BLE001
                errors.append(
                    redact_secrets(f"runtime status could not be read: {exc}", 240)
                )

        binary: Any = None
        binary_getter = getattr(runtime, "_runtime_binary", None)
        if callable(binary_getter):
            try:
                binary = binary_getter()
            except Exception as exc:  # noqa: BLE001
                errors.append(
                    redact_secrets(f"runtime binary could not be found: {exc}", 240)
                )
                binary = None
        elif status.get("runtime_found"):
            binary = True

        runtime_found = bool(binary) or bool(status.get("runtime_found"))
        report["runtime"]["found"] = runtime_found
        if runtime_found:
            verifier = getattr(runtime, "_verify_runtime", None)
            if callable(verifier) and binary is not None and not isinstance(binary, bool):
                try:
                    result = verifier(binary)
                    if isinstance(result, dict):
                        verified = result.get("verified") is True
                        files = result.get("files")
                        report["runtime"]["files"] = (
                            int(files)
                            if isinstance(files, int) and not isinstance(files, bool)
                            else 0
                        )
                        report["runtime"]["verified"] = verified
                        if not verified:
                            report["runtime"]["note"] = (
                                "no install manifest; file presence checked only"
                            )
                    else:
                        report["runtime"]["verified"] = False
                        report["runtime"]["note"] = (
                            "the verifier returned no verification result; file presence checked only"
                        )
                except EmbeddedRuntimeError as exc:
                    errors.append(redact_secrets(str(exc), 300))
                except Exception as exc:  # noqa: BLE001
                    errors.append(
                        redact_secrets(f"the runtime could not be verified: {exc}", 300)
                    )
            else:
                report["runtime"]["note"] = (
                    "runtime verification is not available; file presence checked only"
                )

        model_path: Any = None
        key = str(status.get("model_key") or "")
        model_getter = getattr(runtime, "_model_path", None)
        if callable(model_getter):
            try:
                model_path = model_getter(key)
            except Exception as exc:  # noqa: BLE001
                errors.append(
                    redact_secrets(f"the local model file could not be found: {exc}", 240)
                )
                model_path = None
        elif status.get("model_found"):
            model_path = True
        model_found = bool(model_path) or bool(status.get("model_found"))
        report["model"]["found"] = model_found
        if model_found:
            filename = ""
            if isinstance(model_path, (str, os.PathLike)):
                try:
                    filename = Path(model_path).name
                except (TypeError, ValueError):
                    filename = ""
            if not filename:
                filename = str(status.get("model") or status.get("model_file") or "")
            report["model"]["filename"] = redact_secrets(filename, 120)
            verifier = getattr(runtime, "_verify_model_file", None)
            if callable(verifier) and model_path is not None and not isinstance(model_path, bool):
                try:
                    verifier(model_path)
                    managed: Optional[bool] = None
                    loader = getattr(runtime, "_load_model_manifest", None)
                    if callable(loader):
                        try:
                            manifest = loader()
                            if isinstance(manifest, dict) and filename in manifest:
                                managed = True
                            elif isinstance(manifest, dict):
                                managed = False
                        except Exception:  # noqa: BLE001
                            managed = None
                    if managed is True:
                        report["model"]["verified"] = True
                    else:
                        report["model"]["verified"] = False
                        report["model"]["note"] = (
                            "no model checksum record; file presence checked only"
                        )
                except EmbeddedRuntimeError as exc:
                    errors.append(redact_secrets(str(exc), 300))
                except Exception as exc:  # noqa: BLE001
                    errors.append(
                        redact_secrets(f"the local model could not be verified: {exc}", 300)
                    )
            else:
                report["model"]["note"] = (
                    "model verification is not available; file presence checked only"
                )

        if errors:
            report["status"] = "failed"
            report["ok"] = False
            report["detail"] = errors[0]
        elif not runtime_found or not model_found:
            missing: List[str] = []
            if not runtime_found:
                missing.append("embedded engine")
            if not model_found:
                missing.append("local model")
            report["status"] = "missing"
            report["ok"] = False
            report["detail"] = (
                "missing " + " and ".join(missing) + "; nothing was downloaded or started"
            )
        else:
            unmanaged: List[str] = []
            if report["runtime"]["verified"] is not True:
                unmanaged.append("runtime")
            if report["model"]["verified"] is not True and report["model"]["found"]:
                unmanaged.append("model")
            if unmanaged:
                report["status"] = "unverified"
                report["ok"] = False
                report["detail"] = (
                    "files are present but not verified by an install manifest: "
                    + ", ".join(unmanaged)
                )
            else:
                report["status"] = "passed"
                report["ok"] = True
                report["detail"] = "engine and model files passed verification"
        report["detail"] = redact_secrets(report["detail"], 300)
        return report

    def _apply_verify_runtime(self) -> Dict[str, Any]:
        self._check_state_root()
        report = self._verify_runtime_action()
        summary = f"runtime verification {report['status']}: {report['detail']}"
        self._append_audit(
            "verified", "verify_runtime", bool(report["ok"]), summary, ""
        )
        return {
            "ok": bool(report["ok"]),
            "action": "verify_runtime",
            "title": "Verify the embedded engine and model",
            "detail": report["detail"],
            "undoable": False,
            "undo_id": "",
            "result": report,
        }

    # ------------------------------------------------------------------
    # Preview
    # ------------------------------------------------------------------
    def preview(self) -> Dict[str, Any]:
        """Return guided actions, undo entries and recent audit rows.

        This method is read-only: it creates no folder, file, snapshot or audit
        entry, and it never opens the hub store or the embedded runtime.
        """
        with self._lock:
            self._check_all_state_safe()
            rotate = self._preview_rotation()
            studio_rotate = self._preview_studio_key_rotation()
            verify = {
                "id": "verify_runtime",
                "title": "Verify the embedded engine and model",
                "why": (
                    "Changed or incomplete files can make the local model fail or "
                    "give unsafe output. Check hashes before you start it."
                ),
                "apply_supported": True,
                "available": True,
                "reason": "",
                "hint": "Read-only check. Nothing is downloaded, started or changed.",
                "reads_only": True,
                "summary": "Hash-check the installed engine and model files.",
            }
            guidance = {
                "id": "firewall_guidance",
                "title": "Firewall and port guidance",
                "why": (
                    "OffGrid keeps its control server on loopback. These steps help "
                    "you keep local services private on a shared network."
                ),
                "apply_supported": False,
                "available": False,
                "guidance_only": True,
                "reason": (
                    "Guidance only. OffGrid never changes firewall rules or runs "
                    "system network commands."
                ),
                "hint": "Follow these steps yourself if you use a shared network.",
                "steps": list(FIREWALL_STEPS),
                "summary": "Text steps only; no firewall changes.",
            }
            actions = [
                self._preview_permissions(),
                self._preview_hub(),
                self._preview_workspace_redaction(),
                rotate,
                studio_rotate,
                verify,
                guidance,
            ]
            return {
                "generated_at": self._now(),
                "platform": self._platform_label(),
                "actions": actions,
                "undos": self._pending_undos_locked(MAX_SNAPSHOTS),
                "audit": self._audit_log_locked(20),
                "disclaimer": (
                    "Guided local actions only. They do not prove a machine is secure "
                    "or replace updates, backups, device encryption, or firewall rules. "
                    "OffGrid does not scan the network or run firewall commands."
                ),
            }

    # ------------------------------------------------------------------
    # Apply
    # ------------------------------------------------------------------
    def apply(
        self,
        action_id: str,
        confirm: Any = False,
        options: Any = None,
    ) -> Dict[str, Any]:
        """Apply one guided action after an explicit ``confirm=True``."""
        self._require_confirm(confirm, "apply a security action")
        action = str(action_id or "").strip()
        if action not in _ACTION_IDS:
            raise SecurityActionsError(
                "unknown security action; choose one of: " + ", ".join(_ACTION_IDS)
            )
        with self._lock:
            self._check_all_state_safe()
            if action == "tighten_permissions":
                return self._apply_permissions()
            if action == "revoke_paired_device":
                return self._apply_hub_revoke(options)
            if action == "redact_workspace_secrets":
                return self._apply_workspace_redaction()
            if action == "verify_runtime":
                return self._apply_verify_runtime()
            if action == "rotate_hub_access_key":
                return self._apply_rotation()
            if action == "rotate_studio_access_key":
                return self._apply_studio_key_rotation()
            raise SecurityActionsError(
                "firewall guidance is text only; OffGrid does not change firewall rules"
            )

    # ------------------------------------------------------------------
    # Snapshots and undo
    # ------------------------------------------------------------------
    def _validate_snapshot_entries(self, action: str, entries: Any) -> None:
        if not isinstance(entries, list) or not entries:
            raise SecurityActionsError("the undo snapshot has no entries")
        if len(entries) > MAX_SNAPSHOT_ENTRIES:
            raise SecurityActionsError("the undo snapshot has too many entries")
        if action not in _SNAPSHOT_ACTIONS:
            raise SecurityActionsError("the undo snapshot has an unknown action")
        if action == "tighten_permissions":
            allowed = ALLOWED_PRIVATE_PATHS
        elif action in _HUB_SNAPSHOT_ACTIONS:
            allowed = _HUB_ALLOWED_PATHS
        elif action in _STUDIO_SNAPSHOT_ACTIONS:
            allowed = _STUDIO_KEY_ALLOWED_PATHS
        else:
            allowed = frozenset()
        if (
            action == "redact_workspace_secrets"
            and len(entries) > MAX_WORKSPACE_REDACT_FILES
        ):
            raise SecurityActionsError(
                "the undo snapshot has too many workspace files"
            )
        seen = set()
        for entry in entries:
            if not isinstance(entry, dict) or set(entry) != _ENTRY_KEYS:
                raise SecurityActionsError("the undo snapshot is damaged or has unsafe fields")
            rel = entry.get("path")
            if action == "redact_workspace_secrets":
                if not isinstance(rel, str) or not self._workspace_rel_format_ok(rel):
                    raise SecurityActionsError(
                        "the undo snapshot contains a path outside the allowed workspace text files"
                    )
            elif not isinstance(rel, str) or rel not in allowed:
                raise SecurityActionsError(
                    "the undo snapshot contains a path outside the allowed private paths"
                )
            if rel in seen:
                raise SecurityActionsError("the undo snapshot repeats a path")
            seen.add(rel)
            kind = entry.get("kind")
            existed = entry.get("existed")
            mode = entry.get("mode")
            content = entry.get("content_b64")
            if not isinstance(kind, str) or not isinstance(existed, bool):
                raise SecurityActionsError("the undo snapshot has an invalid entry")
            if mode is not None and _clean_mode(mode) is None:
                raise SecurityActionsError("the undo snapshot has an invalid mode")
            if content is not None and not isinstance(content, str):
                raise SecurityActionsError("the undo snapshot has invalid saved content")
            if action == "tighten_permissions":
                expected_kind = "directory" if rel in _PRIVATE_DIR_SET else "file"
                if kind != expected_kind:
                    raise SecurityActionsError("the undo snapshot has an invalid kind")
                if not existed:
                    raise SecurityActionsError("the undo snapshot is incomplete")
                if content is None:
                    if mode is None:
                        raise SecurityActionsError("the undo snapshot is incomplete")
                else:
                    if mode is not None:
                        raise SecurityActionsError("the undo snapshot has an invalid mode")
                    self._decode_windows_acl_snapshot(content)
            elif action == "redact_workspace_secrets":
                if kind != "file" or not existed or content is None:
                    raise SecurityActionsError("the undo snapshot is incomplete")
                if len(content) > (MAX_SNAPSHOT_CONTENT_BYTES * 4 // 3) + 16:
                    raise SecurityActionsError("the undo snapshot content is too large")
                try:
                    decoded = base64.b64decode(content.encode("ascii"), validate=True)
                except (ValueError, binascii.Error, UnicodeError):
                    raise SecurityActionsError(
                        "the undo snapshot content is damaged"
                    ) from None
                if len(decoded) > audit.MAX_FILE_BYTES:
                    raise SecurityActionsError("the undo snapshot content is too large")
            elif action in _HUB_SNAPSHOT_ACTIONS:
                if rel == _HUB_STATE_RELATIVE:
                    if kind != "file":
                        raise SecurityActionsError("the undo snapshot has an invalid kind")
                    if content is not None:
                        if len(content) > (MAX_SNAPSHOT_CONTENT_BYTES * 4 // 3) + 16:
                            raise SecurityActionsError("the undo snapshot content is too large")
                        try:
                            decoded = base64.b64decode(
                                content.encode("ascii"), validate=True
                            )
                        except (ValueError, binascii.Error, UnicodeError):
                            raise SecurityActionsError(
                                "the undo snapshot content is damaged"
                            ) from None
                        if len(decoded) > MAX_SNAPSHOT_CONTENT_BYTES:
                            raise SecurityActionsError(
                                "the undo snapshot content is too large"
                            )
                    if existed and content is None:
                        raise SecurityActionsError(
                            "the undo snapshot is missing saved hub state"
                        )
                    if not existed and content is not None:
                        raise SecurityActionsError(
                            "the undo snapshot has unexpected saved content"
                        )
                elif rel == _HUB_DIR_RELATIVE:
                    if kind != "dir" or content is not None:
                        raise SecurityActionsError("the undo snapshot has an invalid folder entry")
                else:
                    raise SecurityActionsError(
                        "the undo snapshot contains a path outside the allowed private paths"
                    )
            elif action in _STUDIO_SNAPSHOT_ACTIONS:
                if rel == _STUDIO_KEY_RELATIVE:
                    if kind != "file" or not existed:
                        raise SecurityActionsError(
                            "the undo snapshot has an invalid kind"
                        )
                    if content is None:
                        raise SecurityActionsError(
                            "the undo snapshot is missing the saved Studio access key"
                        )
                    if len(content) > (MAX_STUDIO_KEY_BYTES * 4 // 3) + 16:
                        raise SecurityActionsError(
                            "the undo snapshot content is too large"
                        )
                    try:
                        decoded = base64.b64decode(content.encode("ascii"), validate=True)
                    except (ValueError, binascii.Error, UnicodeError):
                        raise SecurityActionsError(
                            "the undo snapshot content is damaged"
                        ) from None
                    if not decoded or len(decoded) > MAX_STUDIO_KEY_BYTES:
                        raise SecurityActionsError(
                            "the undo snapshot content is damaged or too large"
                        )
                    try:
                        key_text = decoded.decode("utf-8")
                    except UnicodeError:
                        raise SecurityActionsError(
                            "the undo snapshot content is damaged"
                        ) from None
                    if not key_text.strip() or "\x00" in key_text:
                        raise SecurityActionsError(
                            "the undo snapshot content is damaged"
                        )
                elif rel == _HUB_DIR_RELATIVE:
                    if kind != "dir" or content is not None or not existed:
                        raise SecurityActionsError(
                            "the undo snapshot has an invalid folder entry"
                        )
                else:
                    raise SecurityActionsError(
                        "the undo snapshot contains a path outside the allowed private paths"
                    )
        if action in _HUB_SNAPSHOT_ACTIONS:
            files = [entry for entry in entries if entry["path"] == _HUB_STATE_RELATIVE]
            dirs = [entry for entry in entries if entry["path"] == _HUB_DIR_RELATIVE]
            if len(files) != 1 or len(dirs) > 1:
                raise SecurityActionsError("the undo snapshot is incomplete")
        if action in _STUDIO_SNAPSHOT_ACTIONS:
            files = [entry for entry in entries if entry["path"] == _STUDIO_KEY_RELATIVE]
            dirs = [entry for entry in entries if entry["path"] == _HUB_DIR_RELATIVE]
            if len(files) != 1 or len(dirs) > 1:
                raise SecurityActionsError("the undo snapshot is incomplete")

    def _write_snapshot(
        self,
        action: str,
        entries: Sequence[Dict[str, Any]],
        summary: str,
    ) -> str:
        self._check_state_root()
        self._check_snapshots_dir()
        self._validate_snapshot_entries(action, list(entries))
        ensure_private_dir(self.snapshots_dir)
        undo_id = uuid.uuid4().hex[:24]
        path = self.snapshots_dir / f"{undo_id}.json"
        while path.exists():
            undo_id = uuid.uuid4().hex[:24]
            path = self.snapshots_dir / f"{undo_id}.json"
        payload = {
            "version": SNAPSHOT_SCHEMA,
            "undo_id": undo_id,
            "action": action,
            "created_at": self._now(),
            "summary": redact_secrets(summary, 240),
            "entries": [dict(entry) for entry in entries],
        }
        stored = dict(payload)
        stored["digest"] = _snapshot_digest(payload)
        text = json.dumps(stored, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
        if len(text.encode("utf-8")) > MAX_SNAPSHOT_FILE_BYTES:
            raise SecurityActionsError("the undo snapshot would be too large")
        write_private_text(path, text)
        harden_file(path)
        self._prune_snapshots()
        return undo_id

    def _prune_snapshots(self) -> None:
        try:
            limit = max(1, int(MAX_SNAPSHOTS))
        except (TypeError, ValueError):
            limit = 20
        try:
            children = list(self.snapshots_dir.iterdir())
        except OSError:
            return
        snapshots: List[Tuple[int, str, Path]] = []
        for child in children:
            if not child.name.endswith(".json"):
                continue
            undo_id = child.name[:-5]
            if not _UNDO_ID_RE.fullmatch(undo_id):
                continue
            if _is_symlink(child):
                continue
            try:
                if not child.is_file():
                    continue
                mtime = child.stat().st_mtime_ns
            except OSError:
                continue
            snapshots.append((mtime, child.name, child))
        snapshots.sort(key=lambda row: (row[0], row[1]))
        while len(snapshots) > limit:
            _, _, oldest = snapshots.pop(0)
            try:
                oldest.unlink()
            except OSError:
                pass

    def _snapshot_path(self, undo_id: Any) -> Path:
        if not isinstance(undo_id, str) or not _UNDO_ID_RE.fullmatch(undo_id):
            raise SecurityActionsError("the undo id is not valid")
        return self.snapshots_dir / f"{undo_id}.json"

    def _load_snapshot(self, undo_id: Any) -> Dict[str, Any]:
        self._check_state_root()
        self._check_snapshots_dir()
        path = self._snapshot_path(undo_id)
        if _is_symlink(path):
            raise SecurityActionsError("the undo snapshot is a symbolic link; refusing to use it")
        if not path.exists() or not path.is_file():
            raise SecurityActionsError(
                "no undo snapshot with that id was found; it may have been used already"
            )
        try:
            size = path.stat().st_size
        except OSError as exc:
            raise SecurityActionsError(f"the undo snapshot could not be read: {exc}") from None
        if size > MAX_SNAPSHOT_FILE_BYTES:
            raise SecurityActionsError("the undo snapshot is too large to use safely")
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError) as exc:
            raise SecurityActionsError(
                f"the undo snapshot is damaged and cannot be used: {exc}"
            ) from None
        if not isinstance(raw, dict) or set(raw) != _SNAPSHOT_KEYS:
            raise SecurityActionsError("the undo snapshot has an unexpected format")
        if raw.get("version") != SNAPSHOT_SCHEMA:
            raise SecurityActionsError("the undo snapshot has an unsupported version")
        if raw.get("undo_id") != undo_id:
            raise SecurityActionsError("the undo snapshot id does not match its file name")
        action = raw.get("action")
        if action not in _SNAPSHOT_ACTIONS:
            raise SecurityActionsError("the undo snapshot has an unknown action")
        created = _safe_number(raw.get("created_at"))
        if created is None or not isinstance(raw.get("summary"), str):
            raise SecurityActionsError("the undo snapshot is damaged")
        digest = raw.get("digest")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise SecurityActionsError("the undo snapshot has no valid integrity check")
        if digest != _snapshot_digest(raw):
            raise SecurityActionsError(
                "the undo snapshot failed its integrity check (tampered or damaged); nothing was restored"
            )
        self._validate_snapshot_entries(action, raw.get("entries"))
        return raw

    def _remove_snapshot(self, undo_id: str) -> None:
        try:
            path = self._snapshot_path(undo_id)
            if path.exists() and not _is_symlink(path) and path.is_file():
                path.unlink()
        except (SecurityActionsError, OSError):
            pass

    def _decode_saved_content(self, entry: Dict[str, Any]) -> Optional[bytes]:
        content = entry.get("content_b64")
        if content is None:
            return None
        try:
            data = base64.b64decode(content.encode("ascii"), validate=True)
        except (ValueError, binascii.Error, UnicodeError) as exc:
            raise SecurityActionsError(
                f"the undo snapshot content is damaged and cannot be used: {exc}"
            ) from None
        if len(data) > MAX_SNAPSHOT_CONTENT_BYTES:
            raise SecurityActionsError("the undo snapshot content is too large")
        return data

    def _write_private_bytes(
        self, path: Path, data: bytes, label: str = "hub access state file"
    ) -> None:
        ensure_private_dir(path.parent)
        if _is_symlink(path):
            raise SecurityActionsError(
                f"{label} became a symbolic link; nothing was restored"
            )
        if path.exists() and not path.is_file():
            raise SecurityActionsError(
                f"{label} path is not a regular file; nothing was restored"
            )
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=path.name + ".", suffix=".tmp", dir=str(path.parent)
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            harden_file(temporary)
            os.replace(temporary, path)
        except BaseException:
            try:
                temporary.unlink()
            except OSError:
                pass
            raise
        harden_file(path)

    def _undo_windows_permissions(self, snapshot: Dict[str, Any]) -> Dict[str, Any]:
        plans: List[Tuple[Dict[str, Any], Path, Dict[str, Any]]] = []
        for entry in snapshot["entries"]:
            rel = entry["path"]
            data = self._decode_windows_acl_snapshot(entry.get("content_b64"))
            path = self._target_path(rel)
            if _is_symlink(path):
                raise SecurityActionsError(
                    f"{rel} is a symbolic link; refusing to restore its access control list"
                )
            if entry.get("kind") == "directory":
                if not path.is_dir():
                    raise SecurityActionsError(
                        f"{rel} is no longer a folder; nothing was restored"
                    )
            else:
                if not path.is_file():
                    raise SecurityActionsError(
                        f"{rel} is no longer a file; nothing was restored"
                    )
            plans.append((entry, path, data))
        current: Dict[str, Dict[str, Any]] = {}
        for entry, path, _data in plans:
            current[entry["path"]] = self._windows_acl_snapshot_for(
                path, entry["path"]
            )
        attempted: List[Tuple[Dict[str, Any], Path]] = []
        try:
            for entry, path, data in plans:
                attempted.append((entry, path))
                self._windows_acl_restore(path, data, entry["path"])
        except Exception as exc:  # noqa: BLE001 - keep the failure clear
            rollback_failed: List[str] = []
            for entry, path in reversed(attempted):
                try:
                    self._windows_acl_restore(
                        path, current[entry["path"]], entry["path"]
                    )
                except SecurityActionsError:
                    rollback_failed.append(entry["path"])
            if rollback_failed:
                raise SecurityActionsError(
                    "restoring the previous Windows access control lists failed and "
                    "could not put back "
                    + ", ".join(rollback_failed[:8])
                    + "; the undo snapshot was kept. Use Undo again after fixing the path."
                ) from exc
            raise SecurityActionsError(
                "restoring the previous Windows access control lists failed; the "
                "current access control lists were kept and the undo snapshot was kept."
            ) from exc
        return {
            "restored": [entry["path"] for entry, _, _ in plans],
            "detail": "restored previous access control lists on "
            + f"{len(plans)} private path(s)",
        }

    def _undo_permissions(self, snapshot: Dict[str, Any]) -> Dict[str, Any]:
        if any(
            entry.get("content_b64") is not None for entry in snapshot["entries"]
        ):
            return self._undo_windows_permissions(snapshot)
        if not self._is_posix():
            raise SecurityActionsError(
                "permission bit undo is not supported on this system; nothing was restored"
            )
        plans: List[Tuple[Dict[str, Any], Path, int]] = []
        current: List[Tuple[Path, Optional[int]]] = []
        for entry in snapshot["entries"]:
            rel = entry["path"]
            path = self._target_path(rel)
            if _is_symlink(path):
                raise SecurityActionsError(
                    f"{rel} is a symbolic link; refusing to restore its permissions"
                )
            if entry.get("kind") == "directory":
                if not path.is_dir():
                    raise SecurityActionsError(
                        f"{rel} is no longer a folder; nothing was restored"
                    )
            else:
                if not path.is_file():
                    raise SecurityActionsError(
                        f"{rel} is no longer a file; nothing was restored"
                    )
            mode = entry.get("mode")
            if _clean_mode(mode) is None:
                raise SecurityActionsError("the undo snapshot has an invalid mode")
            try:
                before: Optional[int] = self._mode_of(path, rel)
            except SecurityActionsError:
                before = None
            current.append((path, before))
            plans.append((entry, path, int(mode)))
        try:
            for entry, path, mode in plans:
                self._set_mode(path, mode, entry["path"])
        except Exception:
            for (path, before), (entry, _, _) in zip(reversed(current), reversed(plans)):
                if before is None:
                    continue
                try:
                    self._set_mode(path, before, entry["path"])
                except SecurityActionsError:
                    pass
            raise
        return {
            "restored": [entry["path"] for entry, _, _ in plans],
            "detail": "restored previous permissions on "
            + f"{len(plans)} private path(s)",
        }

    def _undo_hub(self, snapshot: Dict[str, Any]) -> Dict[str, Any]:
        entries = snapshot["entries"]
        file_entry = next(
            (entry for entry in entries if entry["path"] == _HUB_STATE_RELATIVE),
            None,
        )
        dir_entry = next(
            (entry for entry in entries if entry["path"] == _HUB_DIR_RELATIVE),
            None,
        )
        if file_entry is None:
            raise SecurityActionsError("the undo snapshot has no hub access state entry")
        if not self._chain_safe(_HUB_STATE_RELATIVE) or not self._chain_safe(
            _HUB_DIR_RELATIVE
        ):
            raise SecurityActionsError(
                "the hub access state path is a symbolic link or unsafe; nothing was restored"
            )
        hub_path = self.root / _HUB_STATE_RELATIVE
        dir_path = self.root / _HUB_DIR_RELATIVE
        if dir_path.exists() and not dir_path.is_dir():
            raise SecurityActionsError(".offgrid is not a folder; nothing was restored")
        if _is_symlink(hub_path):
            raise SecurityActionsError(
                "the hub access state file is a symbolic link; refusing to overwrite it"
            )
        if hub_path.exists() and not hub_path.is_file():
            raise SecurityActionsError(
                "the hub access state path is not a regular file; nothing was restored"
            )
        if file_entry.get("existed"):
            data = self._decode_saved_content(file_entry)
            if data is None:
                raise SecurityActionsError("the undo snapshot is missing saved hub state")
            if not dir_path.exists():
                ensure_private_dir(dir_path)
            if _is_symlink(dir_path):
                raise SecurityActionsError(
                    ".offgrid became a symbolic link; nothing was restored"
                )
            self._write_private_bytes(hub_path, data)
            saved_mode = _clean_mode(file_entry.get("mode"))
            if self._is_posix() and saved_mode is not None:
                self._set_mode(hub_path, saved_mode, _HUB_STATE_RELATIVE)
        else:
            if hub_path.exists():
                if _is_symlink(hub_path) or not hub_path.is_file():
                    raise SecurityActionsError(
                        "the hub access state path changed type; nothing was restored"
                    )
                hub_path.unlink()
        if dir_entry is not None:
            saved_dir_mode = _clean_mode(dir_entry.get("mode"))
            if (
                self._is_posix()
                and saved_dir_mode is not None
                and dir_path.is_dir()
                and not _is_symlink(dir_path)
            ):
                self._set_mode(dir_path, saved_dir_mode, _HUB_DIR_RELATIVE)
        return {
            "restored": [_HUB_STATE_RELATIVE],
            "detail": "restored the previous hub access state",
        }

    def _undo_studio_key(self, snapshot: Dict[str, Any]) -> Dict[str, Any]:
        entries = snapshot["entries"]
        file_entry = next(
            (entry for entry in entries if entry["path"] == _STUDIO_KEY_RELATIVE),
            None,
        )
        dir_entry = next(
            (entry for entry in entries if entry["path"] == _HUB_DIR_RELATIVE),
            None,
        )
        if file_entry is None:
            raise SecurityActionsError(
                "the undo snapshot has no Studio access key entry"
            )
        if not self._chain_safe(_STUDIO_KEY_RELATIVE) or not self._chain_safe(
            _HUB_DIR_RELATIVE
        ):
            raise SecurityActionsError(
                "the Studio access key path is a symbolic link or unsafe; nothing was restored"
            )
        key_path = self.root / _STUDIO_KEY_RELATIVE
        dir_path = self.root / _HUB_DIR_RELATIVE
        if dir_path.exists() and not dir_path.is_dir():
            raise SecurityActionsError(
                ".offgrid is not a folder; nothing was restored"
            )
        if _is_symlink(key_path):
            raise SecurityActionsError(
                "the Studio access key file is a symbolic link; refusing to overwrite it"
            )
        if key_path.exists() and not key_path.is_file():
            raise SecurityActionsError(
                "the Studio access key path is not a regular file; nothing was restored"
            )
        data = self._decode_saved_content(file_entry)
        if data is None:
            raise SecurityActionsError(
                "the undo snapshot is missing the saved Studio access key"
            )
        try:
            text = data.decode("utf-8")
        except UnicodeError:
            raise SecurityActionsError(
                "the saved Studio access key is damaged; nothing was restored"
            ) from None
        if not text.strip() or "\x00" in text:
            raise SecurityActionsError(
                "the saved Studio access key is damaged; nothing was restored"
            )
        if not dir_path.exists():
            ensure_private_dir(dir_path)
        if _is_symlink(dir_path):
            raise SecurityActionsError(
                ".offgrid became a symbolic link; nothing was restored"
            )
        self._write_private_bytes(
            key_path, data, label="the Studio access key file"
        )
        saved_mode = _clean_mode(file_entry.get("mode"))
        if self._is_posix() and saved_mode is not None:
            self._set_mode(key_path, saved_mode, _STUDIO_KEY_RELATIVE)
        if dir_entry is not None:
            saved_dir_mode = _clean_mode(dir_entry.get("mode"))
            if (
                self._is_posix()
                and saved_dir_mode is not None
                and dir_path.is_dir()
                and not _is_symlink(dir_path)
            ):
                self._set_mode(dir_path, saved_dir_mode, _HUB_DIR_RELATIVE)
        return {
            "restored": [_STUDIO_KEY_RELATIVE],
            "detail": (
                "restored the previous Studio access key file; restart Studio "
                "to use it"
            ),
        }

    def _undo_workspace_redaction(self, snapshot: Dict[str, Any]) -> Dict[str, Any]:
        entries = snapshot["entries"]
        plans: List[Tuple[Dict[str, Any], Path, bytes, Optional[bytes], Optional[int]]] = []
        for entry in entries:
            rel = entry["path"]
            if not self._workspace_rel_allowed(rel):
                raise SecurityActionsError(
                    f"{rel} is outside the workspace or is a symbolic link; nothing was restored"
                )
            path = self.root / rel
            if _is_symlink(path):
                raise SecurityActionsError(
                    f"{rel} is a symbolic link; nothing was restored"
                )
            if path.exists() and not path.is_file():
                raise SecurityActionsError(
                    f"{rel} is not a regular file; nothing was restored"
                )
            data = self._decode_saved_content(entry)
            if data is None:
                raise SecurityActionsError(
                    "the undo snapshot is missing saved workspace content"
                )
            try:
                current = path.read_bytes() if path.is_file() else None
            except OSError as exc:
                raise SecurityActionsError(
                    f"{rel} could not be read safely: {exc}; nothing was restored"
                ) from None
            mode = _clean_mode(entry.get("mode"))
            plans.append((entry, path, data, current, mode))
        restored: List[str] = []
        try:
            for entry, path, data, _, mode in plans:
                self._write_workspace_bytes(
                    path,
                    data,
                    mode if self._is_posix() else None,
                    entry["path"],
                )
                restored.append(entry["path"])
        except Exception:
            for entry, path, _, current, mode in plans:
                try:
                    if current is None:
                        if path.is_file() and not _is_symlink(path):
                            path.unlink()
                    else:
                        self._write_workspace_bytes(
                            path,
                            current,
                            mode if self._is_posix() else None,
                            entry["path"],
                        )
                except Exception:
                    pass
            raise
        return {
            "restored": restored,
            "detail": f"restored {len(restored)} workspace file(s)",
        }

    def _reapply_saved_directory_modes(self, snapshot: Dict[str, Any]) -> None:
        if snapshot.get("action") == "tighten_permissions" and any(
            entry.get("content_b64") is not None for entry in snapshot["entries"]
        ):
            # Writing the audit entry can harden a folder and its private
            # children again.  Put back every saved ACL, for folders and
            # files alike, so undo returns the exact earlier state.
            for entry in snapshot["entries"]:
                rel = entry.get("path")
                content = entry.get("content_b64")
                if not isinstance(rel, str) or content is None:
                    continue
                path = self._target_path(rel)
                if _is_symlink(path):
                    continue
                if entry.get("kind") == "directory":
                    if not path.is_dir():
                        continue
                elif not path.is_file():
                    continue
                try:
                    data = self._decode_windows_acl_snapshot(content)
                    self._windows_acl_restore(path, data, rel)
                except SecurityActionsError:
                    pass
            return
        if not self._is_posix():
            return
        for entry in snapshot["entries"]:
            if entry.get("kind") not in ("directory", "dir"):
                continue
            rel = entry.get("path")
            mode = _clean_mode(entry.get("mode"))
            if not isinstance(rel, str) or mode is None:
                continue
            path = self._target_path(rel)
            if _is_symlink(path) or not path.is_dir():
                continue
            self._set_mode(path, int(mode), rel)

    def undo(self, undo_id: str, confirm: Any = False) -> Dict[str, Any]:
        """Restore a previous snapshot only after an explicit ``confirm=True``."""
        self._require_confirm(confirm, "undo a security action")
        with self._lock:
            self._check_all_state_safe()
            snapshot = self._load_snapshot(undo_id)
            action = snapshot["action"]
            if action == "tighten_permissions":
                result = self._undo_permissions(snapshot)
            elif action in _HUB_SNAPSHOT_ACTIONS:
                result = self._undo_hub(snapshot)
            elif action in _STUDIO_SNAPSHOT_ACTIONS:
                result = self._undo_studio_key(snapshot)
            elif action == "redact_workspace_secrets":
                result = self._undo_workspace_redaction(snapshot)
            else:
                raise SecurityActionsError("the undo snapshot has an unknown action")
            self._remove_snapshot(undo_id)
            summary = f"undid {action}: {result['detail']}"
            try:
                self._append_audit("undone", action, True, summary, undo_id)
            finally:
                self._reapply_saved_directory_modes(snapshot)
            return {
                "ok": True,
                "undo_id": undo_id,
                "action": action,
                "detail": result["detail"],
                "restored": result["restored"],
            }

    def discard(self, undo_id: str, confirm: Any = False) -> Dict[str, Any]:
        """Delete a saved undo snapshot without restoring files or settings.

        A damaged snapshot can also be removed by its valid id because discard
        never restores workspace files or settings.
        """
        self._require_confirm(confirm, "discard a security undo copy")
        with self._lock:
            self._check_all_state_safe()
            path = self._snapshot_path(undo_id)
            if _is_symlink(path):
                raise SecurityActionsError(
                    "the undo snapshot is a symbolic link; refusing to use it"
                )
            if not path.exists() or not path.is_file():
                raise SecurityActionsError(
                    "no undo snapshot with that id was found; it may have been used already"
                )
            action = ""
            try:
                action = str(self._load_snapshot(undo_id)["action"])
            except SecurityActionsError:
                action = ""
            try:
                path.unlink()
            except OSError as exc:
                raise SecurityActionsError(
                    f"the undo snapshot could not be discarded: {exc}"
                ) from None
            summary = (
                f"discarded undo copy for {action}; workspace files were not changed"
                if action
                else "discarded damaged undo copy; workspace files were not changed"
            )
            try:
                self._append_audit("discarded", action, True, summary, undo_id)
            except SecurityActionsError as exc:
                raise SecurityActionsError(
                    "the undo copy was discarded, but the security audit log "
                    f"could not be saved: {exc}"
                ) from None
            return {
                "ok": True,
                "undo_id": undo_id,
                "action": action,
                "detail": "Undo copy discarded. Workspace files and settings were not changed.",
                "restored": [],
            }

    def _pending_undos_locked(self, limit: int = 20) -> List[Dict[str, Any]]:
        try:
            count = max(1, min(int(limit), 100))
        except (TypeError, ValueError):
            count = 20
        if not self.snapshots_dir.is_dir():
            return []
        rows: List[Dict[str, Any]] = []
        try:
            children = list(self.snapshots_dir.iterdir())
        except OSError:
            return []
        for child in children:
            if not child.name.endswith(".json"):
                continue
            undo_id = child.name[:-5]
            if not _UNDO_ID_RE.fullmatch(undo_id):
                continue
            if _is_symlink(child) or not child.is_file():
                continue
            try:
                snapshot = self._load_snapshot(undo_id)
            except SecurityActionsError:
                rows.append(
                    {
                        "undo_id": undo_id,
                        "action": "damaged",
                        "created_at": "",
                        "summary": "Damaged undo copy. Discard it to remove the saved copy.",
                        "damaged": True,
                    }
                )
                continue
            rows.append(
                {
                    "undo_id": snapshot["undo_id"],
                    "action": snapshot["action"],
                    "created_at": snapshot["created_at"],
                    "summary": redact_secrets(snapshot.get("summary"), 240),
                }
            )
        rows.sort(key=lambda row: (row["created_at"], row["undo_id"]), reverse=True)
        return rows[:count]

    def pending_undos(self, limit: int = 20) -> List[Dict[str, Any]]:
        """List saved undo snapshots without exposing saved state content."""
        with self._lock:
            self._check_state_root()
            self._check_snapshots_dir()
            return self._pending_undos_locked(limit)

    # ------------------------------------------------------------------
    # Audit log
    # ------------------------------------------------------------------
    def _normalize_audit_entry(self, item: Dict[str, Any]) -> Dict[str, Any]:
        event = str(item.get("event") or "").strip().lower()
        if event not in _AUDIT_EVENTS:
            event = "applied"
        action = str(item.get("action") or "").strip()
        if action not in _ACTION_IDS:
            action = ""
        try:
            at = float(item.get("at") or 0.0)
        except (TypeError, ValueError, OverflowError):
            at = 0.0
        if not math.isfinite(at):
            at = 0.0
        undo_id = item.get("undo_id") if isinstance(item.get("undo_id"), str) else ""
        return {
            "id": redact_secrets(item.get("id"), 64) or "",
            "at": at,
            "event": event,
            "action": action,
            "ok": bool(item.get("ok", False)),
            "summary": redact_secrets(item.get("summary"), MAX_AUDIT_SUMMARY_CHARS),
            "undo_id": undo_id[:32],
        }

    def _audit_log_locked(self, limit: int = 20) -> List[Dict[str, Any]]:
        self._check_state_root()
        self._check_audit_path()
        try:
            count = max(0, min(int(limit), MAX_AUDIT_ENTRIES))
        except (TypeError, ValueError):
            count = 20
        if count == 0 or not self.audit_path.is_file():
            return []
        try:
            text = self.audit_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise SecurityActionsError(
                f"the security audit log could not be read: {exc}"
            ) from None
        entries: List[Dict[str, Any]] = []
        for line in text.splitlines():
            if not line.strip():
                continue
            try:
                raw = json.loads(line)
            except ValueError:
                continue
            if not isinstance(raw, dict):
                continue
            entries.append(self._normalize_audit_entry(raw))
        return entries[-count:]

    def audit_log(self, limit: int = 20) -> List[Dict[str, Any]]:
        """Return recent redacted audit rows, newest last."""
        with self._lock:
            return self._audit_log_locked(limit)

    def _trim_audit_locked(self) -> None:
        self._check_state_root()
        self._check_audit_path()
        if not self.audit_path.is_file():
            return
        try:
            text = self.audit_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return
        lines = [line for line in text.splitlines() if line.strip()]
        size = len(text.encode("utf-8"))
        if len(lines) <= MAX_AUDIT_ENTRIES and size <= MAX_AUDIT_FILE_BYTES:
            return
        valid: List[Dict[str, Any]] = []
        for line in lines:
            try:
                raw = json.loads(line)
            except ValueError:
                continue
            if isinstance(raw, dict):
                valid.append(self._normalize_audit_entry(raw))
        if len(valid) > MAX_AUDIT_ENTRIES:
            valid = valid[-MAX_AUDIT_ENTRIES:]
        write_private_text(
            self.audit_path,
            "".join(
                json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n"
                for entry in valid
            ),
        )
        harden_file(self.audit_path)

    def _append_audit(
        self,
        event: str,
        action: str,
        ok: bool,
        summary: str,
        undo_id: str = "",
    ) -> Dict[str, Any]:
        if event not in _AUDIT_EVENTS:
            event = "applied"
        self._check_state_root()
        self._check_audit_path()
        entry = {
            "id": uuid.uuid4().hex[:12],
            "at": self._now(),
            "event": event,
            "action": action if action in _ACTION_IDS else "",
            "ok": bool(ok),
            "summary": redact_secrets(summary, MAX_AUDIT_SUMMARY_CHARS),
            "undo_id": undo_id[:32] if isinstance(undo_id, str) else "",
        }
        line = json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n"
        try:
            ensure_private_dir(self.state_dir)
            if _is_symlink(self.audit_path):
                raise SecurityActionsError(
                    "the security audit log is a symbolic link; refusing to append"
                )
            append_private_text(self.audit_path, line)
            harden_file(self.audit_path)
            self._trim_audit_locked()
        except SecurityActionsError:
            raise
        except OSError as exc:
            raise SecurityActionsError(
                f"the security audit log could not be saved: {exc}"
            ) from None
        return entry
