"""Local security center for the OffGrid laptop command terminal.

This module gathers the checks OffGrid already trusts (workspace secret
reviews, the local connection table, runtime-defence state, and private file
permissions) into one read-only view.  It also keeps a small, private incident
log so the person can note and acknowledge events.

It does not promise that a machine is secure.  It reports what it checked, what
it could not check, and the next concrete step.  No network scans are started,
nothing leaves the computer, and secret values are never returned in reports or
event logs.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import audit, immune, netmap
from .path_safety import is_link_like
from .private import (
    ensure_private_dir,
    harden_file,
    windows_acl_owner_only,
    write_private_text,
)

STATE_DIRECTORY = ".offgrid/command-center"
EVENTS_FILE = "security-events.json"
EVENTS_VERSION = 1
MAX_EVENTS = 100
MAX_TITLE_CHARS = 120
MAX_DETAIL_CHARS = 600
MAX_REVIEW_FINDINGS = 40

SEVERITIES = ("info", "low", "medium", "high", "critical")
SEVERITY_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
EVENT_KINDS = (
    "incident",
    "alert",
    "auth",
    "network",
    "audit",
    "drone",
    "system",
    "note",
    "resolved",
)

# Paths whose POSIX permission bits must never allow another local user to
# read or change them.  Only metadata is inspected, never file contents.
PRIVATE_FILES = (
    ".offgrid/command-center/profile.json",
    ".offgrid/command-center/learning.json",
    ".offgrid/command-center/security-events.json",
    ".offgrid/command-center/drones.json",
    ".offgrid/command-center/drone-agents.json",
    ".offgrid/command-center/drone-watches.json",
    ".offgrid/command-center/drone-swarms.json",
    ".offgrid/command-center/hub-personas.json",
    ".offgrid/studio-tls/studio.key",
    ".offgrid/studio-key",
    ".offgrid/hub-access.json",
    ".offgrid/wall-lock.json",
    ".offgrid/fleet-token",
)

_SECRET_PATTERNS = (
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{4,}"),
    re.compile(r"(?i)\b(?:api[_-]?key|secret|token|password|passwd|pwd|access[_-]?key)\b\s*[:=]\s*['\"]?[^\s'\",;]{4,}"),
    re.compile(r"(?i)\b(?:sk|pk|api|ghp|gho|ghs|github_pat)[-_][A-Za-z0-9_-]{8,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"(https?://)([^/\s:@]+):([^/\s@]+)@"),
    re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----[\s\S]*?-----END (?:[A-Z]+ )?PRIVATE KEY-----"),
)


class SecurityCenterError(Exception):
    """A security-center action could not be completed safely."""


def redact_secrets(value: Any, limit: int = MAX_DETAIL_CHARS) -> str:
    """Turn *value* into a single-line, truncated, secret-free string."""
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or "")).strip()
    for pattern in _SECRET_PATTERNS:
        if pattern.groups >= 2 and pattern.pattern.startswith("(https?://)"):
            text = pattern.sub(lambda match: match.group(1) + "[redacted]@", text)
        elif pattern.pattern.startswith("-----BEGIN"):
            text = pattern.sub("[redacted private key]", text)
        else:
            text = pattern.sub("[redacted]", text)
    if len(text) > limit:
        text = text[: max(0, limit - 1)].rstrip() + "…"
    return text


def _clean_text(value: Any, limit: int) -> str:
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or "")).strip()
    if len(text) > limit:
        text = text[: max(0, limit - 1)].rstrip() + "…"
    return text


def _check(
    ident: str,
    title: str,
    status: str,
    detail: str,
    hint: str = "",
) -> Dict[str, Any]:
    item: Dict[str, Any] = {
        "id": ident,
        "title": title,
        "status": status,
        "detail": redact_secrets(detail, MAX_DETAIL_CHARS),
    }
    if hint:
        item["hint"] = redact_secrets(hint, MAX_DETAIL_CHARS)
    return item


def _is_symlink(path: Path) -> bool:
    try:
        return is_link_like(path)
    except OSError:
        return True


def _safe_under_root(root: Path, relative: str) -> Path:
    candidate = root / relative
    try:
        candidate.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        raise SecurityCenterError(f"path escapes the workspace: {relative}") from None
    return candidate


class SecurityCenter:
    """Read-only local security review plus a private incident log."""

    def __init__(self, root: Path, config: Any = None, clock: Any = time.time) -> None:
        self.root = Path(root).expanduser()
        self.config = config
        self.clock = clock
        self.state_dir = self.root / STATE_DIRECTORY
        self.events_path = self.state_dir / EVENTS_FILE
        self._lock = threading.RLock()
        self._events_damaged = False

    # -- paths and event storage ----------------------------------------
    def _check_paths(self) -> None:
        offgrid_dir = self.root / ".offgrid"
        if _is_symlink(offgrid_dir):
            raise SecurityCenterError("the .offgrid folder is a symbolic link; remove it first")
        if _is_symlink(self.state_dir):
            raise SecurityCenterError("the security state folder is a symbolic link; remove it first")
        if _is_symlink(self.events_path):
            raise SecurityCenterError("the security event file is a symbolic link; remove it first")

    def _now(self) -> float:
        try:
            return float(self.clock())
        except Exception:
            return time.time()

    def _empty_events(self) -> Dict[str, Any]:
        return {"version": EVENTS_VERSION, "events": []}

    def _load_events(self) -> Dict[str, Any]:
        with self._lock:
            return self._load_events_unlocked()

    def _load_events_unlocked(self) -> Dict[str, Any]:
        self._check_paths()
        self._events_damaged = False
        path = self.events_path
        if not path.is_file():
            return self._empty_events()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            self._events_damaged = True
            return self._empty_events()
        if isinstance(raw, dict):
            events = raw.get("events")
        elif isinstance(raw, list):
            events = raw
        else:
            events = None
        if not isinstance(events, list):
            self._events_damaged = True
            return self._empty_events()
        clean: List[Dict[str, Any]] = []
        seen = set()
        for index, item in enumerate(events[-MAX_EVENTS:]):
            if not isinstance(item, dict):
                continue
            normalized = self._normalize_stored_event(item)
            ident = normalized["id"]
            candidate = ident
            suffix = 0
            while candidate in seen:
                suffix += 1
                candidate = hashlib.sha256(
                    f"{ident}:{index}:{suffix}".encode("utf-8")
                ).hexdigest()[:12]
            normalized["id"] = candidate
            seen.add(candidate)
            clean.append(normalized)
        return {"version": EVENTS_VERSION, "events": clean}

    def _normalize_stored_event(self, item: Dict[str, Any]) -> Dict[str, Any]:
        severity = str(item.get("severity") or "info").lower()
        if severity not in SEVERITIES:
            severity = "info"
        kind = str(item.get("kind") or "note").lower()
        if kind not in EVENT_KINDS:
            kind = "note"
        try:
            at = float(item.get("at") or 0.0)
            if not math.isfinite(at):
                at = 0.0
        except (TypeError, ValueError, OverflowError):
            at = 0.0
        title = redact_secrets(item.get("title"), MAX_TITLE_CHARS)
        detail = redact_secrets(item.get("detail"), MAX_DETAIL_CHARS)
        acknowledged = bool(item.get("acknowledged", False))
        ident = _clean_text(item.get("id"), 64)
        if not ident:
            seed = json.dumps(
                [at, kind, severity, title, detail, acknowledged],
                ensure_ascii=True,
                separators=(",", ":"),
            )
            ident = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]
        return {
            "id": ident,
            "at": at,
            "kind": kind,
            "severity": severity,
            "title": title,
            "detail": detail,
            "acknowledged": acknowledged,
        }

    def _save_events(self, events: Sequence[Dict[str, Any]]) -> None:
        with self._lock:
            self._check_paths()
            ensure_private_dir(self.state_dir)
            if _is_symlink(self.events_path):
                raise SecurityCenterError("the security event file is a symbolic link; remove it first")
            if self._events_damaged and self.events_path.is_file():
                backup = self.state_dir / (
                    f"security-events.corrupt-{time.time_ns()}.json"
                )
                try:
                    os.replace(self.events_path, backup)
                    harden_file(backup)
                except OSError as exc:
                    raise SecurityCenterError(
                        f"could not preserve the damaged event log: {exc}"
                    ) from None
                self._events_damaged = False
            payload = {
                "version": EVENTS_VERSION,
                "events": list(events)[-MAX_EVENTS:],
            }
            write_private_text(
                self.events_path,
                json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            )
            harden_file(self.events_path)

    def events(self, limit: int = 20) -> List[Dict[str, Any]]:
        """Return recent events, newest last (token-free)."""
        try:
            count = max(0, min(int(limit), MAX_EVENTS))
        except (TypeError, ValueError):
            count = 20
        stored = self._load_events()["events"]
        if count == 0:
            return []
        return [dict(item) for item in stored[-count:]]

    def add_event(
        self,
        kind: str,
        title: str,
        detail: str = "",
        severity: str = "info",
    ) -> Dict[str, Any]:
        """Add one private security event after validating and redacting it."""
        self._check_paths()
        kind_value = str(kind or "").strip().lower()
        if kind_value not in EVENT_KINDS:
            raise SecurityCenterError(
                "event kind must be one of: " + ", ".join(EVENT_KINDS)
            )
        severity_value = str(severity or "info").strip().lower()
        if severity_value not in SEVERITIES:
            raise SecurityCenterError(
                "event severity must be one of: " + ", ".join(SEVERITIES)
            )
        title_value = redact_secrets(title, MAX_TITLE_CHARS)
        if not title_value:
            raise SecurityCenterError("an event title is required")
        detail_value = redact_secrets(detail, MAX_DETAIL_CHARS)
        with self._lock:
            data = self._load_events()
            event = {
                "id": uuid.uuid4().hex[:12],
                "at": self._now(),
                "kind": kind_value,
                "severity": severity_value,
                "title": title_value,
                "detail": detail_value,
                "acknowledged": False,
            }
            events = list(data["events"]) + [event]
            self._save_events(events)
            return dict(event)

    def acknowledge(self, event_id: Optional[str] = None) -> int:
        """Mark one event, or all events when *event_id* is None, acknowledged."""
        with self._lock:
            data = self._load_events()
            events = [dict(item) for item in data["events"]]
            target = str(event_id).strip() if event_id is not None else ""
            changed = 0
            for item in events:
                if target and item.get("id") != target:
                    continue
                if not item.get("acknowledged"):
                    item["acknowledged"] = True
                    changed += 1
            if target and changed == 0:
                exists = any(item.get("id") == target for item in events)
                if not exists:
                    raise SecurityCenterError("no security event has that id")
            if changed:
                self._save_events(events)
            return changed

    def clear_events(self, confirm: bool = False) -> int:
        """Delete all events only after an explicit confirm=True."""
        if confirm is not True:
            raise SecurityCenterError("confirm must be true to clear security events")
        with self._lock:
            data = self._load_events()
            count = len(data["events"])
            self._save_events([])
            return count

    # -- read-only checks -------------------------------------------------
    def _findings_check(
        self,
    ) -> tuple[Dict[str, Any], List[Dict[str, Any]], Dict[str, int]]:
        try:
            findings = list(audit.review_workspace(self.root, config=self.config))
        except Exception as exc:  # noqa: BLE001 - a broken scan must not hide other checks
            return (
                _check(
                    "workspace_audit",
                    "Workspace secret scan",
                    "warn",
                    f"the workspace scan could not finish: {exc}",
                    "fix the scanner error, then run the check again",
                ),
                [],
                _finding_counts([]),
            )
        counts = audit.counts(findings)
        safe_findings: List[Dict[str, Any]] = []
        for finding in findings[:MAX_REVIEW_FINDINGS]:
            try:
                row = finding.as_dict()
            except Exception:
                continue
            safe_findings.append(
                {
                    "severity": redact_secrets(row.get("severity"), 20),
                    "check": redact_secrets(row.get("check"), 80),
                    "message": redact_secrets(row.get("message"), 240),
                    "path": redact_secrets(row.get("path"), 240),
                    "line": int(row.get("line") or 0),
                    "remediation": redact_secrets(row.get("remediation"), 240),
                }
            )
        high = int(counts.get("critical", 0)) + int(counts.get("high", 0))
        medium = (
            int(counts.get("medium", 0))
            + int(counts.get("low", 0))
            + int(counts.get("info", 0))
        )
        if high:
            status = "fail"
            detail = f"{high} high-risk secret or posture finding(s) need action"
            hint = "remove secrets from tracked files, rotate any exposed value, and review the findings"
        elif medium:
            status = "warn"
            detail = f"{medium} lower-risk finding(s) in the workspace review"
            hint = "review the finding list and fix anything unexpected"
        else:
            status = "pass"
            detail = "no secret patterns or workspace posture issues found"
            hint = ""
        return (
            _check("workspace_audit", "Workspace secret scan", status, detail, hint),
            safe_findings,
            {str(key): int(value) for key, value in counts.items()},
        )

    def _permission_check(self) -> Dict[str, Any]:
        if self.root.exists() and _is_symlink(self.root):
            return _check(
                "private_permissions",
                "Private state permissions",
                "warn",
                "the workspace root is a symbolic link",
                "use a real folder for private local state",
            )
        loose: List[str] = []
        unverified: List[str] = []
        present = 0
        windows_targets: List[Tuple[str, Path]] = []
        for relative in PRIVATE_FILES:
            path = self.root / relative
            if _is_symlink(path):
                loose.append(f"{relative} (symbolic link)")
                continue
            try:
                info = path.stat()
            except OSError:
                continue
            if not stat.S_ISREG(info.st_mode):
                continue
            present += 1
            if os.name == "posix" and info.st_mode & 0o077:
                loose.append(relative)
            elif os.name == "nt":
                windows_targets.append((relative, path))
        state = self.root / ".offgrid" / "command-center"
        state_root = self.root / ".offgrid"
        if os.name == "nt" and (state_root.exists() or _is_symlink(state_root)):
            if _is_symlink(state_root):
                loose.append(".offgrid (symbolic link)")
            elif state_root.is_dir():
                windows_targets.insert(0, (".offgrid", state_root))
        if state.exists():
            if _is_symlink(state):
                loose.append(".offgrid/command-center (symbolic link)")
            elif os.name == "posix" and state.is_dir():
                mode = stat.S_IMODE(state.stat().st_mode)
                if mode & 0o077:
                    loose.append(".offgrid/command-center")
            elif os.name == "nt" and state.is_dir():
                windows_targets.insert(
                    1 if windows_targets else 0,
                    (".offgrid/command-center", state),
                )
        if os.name == "nt" and not loose:
            for relative, path in windows_targets:
                verdict = windows_acl_owner_only(path)
                if verdict is True:
                    continue
                if verdict is False:
                    loose.append(relative)
                else:
                    unverified.append(relative)
        if loose:
            if os.name == "posix":
                hint = "run chmod 700 on private folders and chmod 600 on private files"
            elif os.name == "nt":
                hint = "use icacls to allow only your Windows account on .offgrid"
            else:
                hint = "keep private folders and files accessible only to your account"
            return _check(
                "private_permissions",
                "Private state permissions",
                "warn",
                "other local users can read or change: " + ", ".join(loose[:8]),
                hint,
            )
        if unverified:
            return _check(
                "private_permissions",
                "Private state permissions",
                "warn",
                "Windows permissions could not be verified for: "
                + ", ".join(unverified[:8]),
                "open the folder properties or use icacls to check that only your account has access",
            )
        if os.name == "nt":
            if not windows_targets and present == 0:
                detail = "no private state files are present"
            else:
                detail = f"{present} private file(s) checked; Windows permissions allow only your account"
            return _check(
                "private_permissions",
                "Private state permissions",
                "pass",
                detail,
            )
        if os.name != "posix":
            return _check(
                "private_permissions",
                "Private state permissions",
                "pass",
                f"{present} private file(s) present; POSIX mode bits are checked on POSIX systems",
            )
        return _check(
            "private_permissions",
            "Private state permissions",
            "pass",
            f"{present} private file(s) checked; no group or world access found",
        )

    def _network_check(self, run_network: bool) -> Dict[str, Any]:
        if not run_network:
            return _check(
                "network_listeners",
                "Local listening ports",
                "skip",
                "network check was not requested",
            )
        try:
            connections, source = netmap.collect()
        except Exception as exc:  # noqa: BLE001 - optional OS tool
            return _check(
                "network_listeners",
                "Local listening ports",
                "skip",
                f"connection table could not be read: {exc}",
            )
        if not source:
            return _check(
                "network_listeners",
                "Local listening ports",
                "skip",
                "no ss or netstat connection table is available on this system",
            )
        connections = list(connections)
        listening = [item for item in connections if getattr(item, "listening", False)]
        risky = [item for item in listening if getattr(item, "wildcard", False)]
        remote_public = [
            item
            for item in connections
            if not getattr(item, "listening", False)
            and getattr(item, "remote_public", False)
        ]
        if risky:
            labels = ", ".join(
                sorted({f"{item.label()} ({item.local})" for item in risky})
            )[:400]
            return _check(
                "network_listeners",
                "Local listening ports",
                "warn",
                f"{len(risky)} listener(s) on all interfaces: {labels}",
                "bind control services to loopback 127.0.0.1 or block the port in the local firewall",
            )
        if remote_public:
            return _check(
                "network_listeners",
                "Local listening ports",
                "warn",
                f"{len(remote_public)} active connection(s) leave the local network",
                "close apps or transfers you did not intend to run offline",
            )
        return _check(
            "network_listeners",
            "Local listening ports",
            "pass",
            f"{len(listening)} listener(s) read from the local connection table ({source}); none on all interfaces",
        )

    def _runtime_defence_check(self) -> Dict[str, Any]:
        try:
            summary = immune.summary_for(self.root)
        except Exception as exc:  # noqa: BLE001 - optional state
            return _check(
                "runtime_defence",
                "Runtime defence",
                "warn",
                f"runtime defence state could not be read: {exc}",
            )
        if not summary:
            return _check(
                "runtime_defence",
                "Runtime defence",
                "pass",
                "no runtime-defence alerts recorded yet",
            )
        lowered = summary.lower()
        active_blocks = re.search(r"(\d+)\s+active block", lowered)
        alerts = re.search(r"(\d+)\s+alert", lowered)
        blocks = int(active_blocks.group(1)) if active_blocks else 0
        alert_count = int(alerts.group(1)) if alerts else 0
        if blocks or alert_count:
            return _check(
                "runtime_defence",
                "Runtime defence",
                "warn",
                f"{blocks} active block(s), {alert_count} recorded alert(s)",
                "review the runtime-defence alerts and keep only services you use",
            )
        return _check("runtime_defence", "Runtime defence", "pass", summary)

    def _local_model_check(self) -> Dict[str, Any]:
        candidates: List[Path] = []
        for folder in (self.root / "models", self.root / ".offgrid" / "models"):
            if _is_symlink(folder) or not folder.is_dir():
                continue
            try:
                candidates.extend(
                    path for path in sorted(folder.glob("*.gguf")) if path.is_file()
                )
            except OSError:
                continue
        if not candidates:
            return _check(
                "local_models",
                "Local model files",
                "skip",
                "no GGUF model file found in the local model folders",
                "set up the built-in model only from a pinned source when you need AI features",
            )
        return _check(
            "local_models",
            "Local model files",
            "pass",
            f"{len(candidates)} local GGUF model file(s) present; OffGrid only starts them on demand",
            "keep models on private storage and download only from the pinned catalog",
        )

    def review(self, run_network: bool = True) -> Dict[str, Any]:
        """Run the local checks and return a token-free report. Creates no files."""
        checks: List[Dict[str, Any]] = []
        findings_check, findings, finding_counts = self._findings_check()
        checks.append(findings_check)
        checks.append(self._permission_check())
        checks.append(self._network_check(run_network))
        checks.append(self._runtime_defence_check())
        checks.append(self._local_model_check())

        # Reading the event log is read-only; a corrupt file is reported, not fixed.
        event_summary: Dict[str, Any] = {
            "available": True,
            "total": 0,
            "unacknowledged": 0,
        }
        try:
            with self._lock:
                events = self._load_events()["events"]
                damaged = self._events_damaged
            if damaged:
                event_summary = {
                    "available": False,
                    "total": 0,
                    "unacknowledged": 0,
                    "damaged": True,
                    "detail": "the incident event log is damaged or not valid JSON",
                }
                checks.append(
                    _check(
                        "incident_log",
                        "Incident log",
                        "warn",
                        "the incident event log is damaged or not valid JSON",
                        "add a new event or clear the log to keep a backup and start a new log",
                    )
                )
            else:
                event_summary["total"] = len(events)
                event_summary["unacknowledged"] = sum(
                    1 for item in events if not item.get("acknowledged")
                )
        except SecurityCenterError as exc:
            event_summary = {
                "available": False,
                "total": 0,
                "unacknowledged": 0,
                "detail": redact_secrets(str(exc), 200),
            }
            checks.append(
                _check(
                    "incident_log",
                    "Incident log",
                    "warn",
                    str(exc),
                    "remove the symbolic link and let OffGrid create a private log",
                )
            )

        severities = [check["status"] for check in checks]
        if "fail" in severities:
            overall = "fail"
        elif "warn" in severities:
            overall = "warn"
        else:
            overall = "ok"
        counts = {
            "pass": sum(1 for status in severities if status == "pass"),
            "warn": sum(1 for status in severities if status == "warn"),
            "fail": sum(1 for status in severities if status == "fail"),
            "skip": sum(1 for status in severities if status == "skip"),
        }
        report = {
            "generated_at": self._now(),
            "overall": overall,
            "counts": counts,
            "checks": checks,
            "findings": findings,
            "findings_total": finding_counts.get("total", len(findings)),
            "finding_counts": finding_counts,
            "events": event_summary,
            "disclaimer": (
                "Local checks only. They do not prove a machine is secure or replace "
                "system updates, backups, a firewall, and device encryption."
            ),
        }
        return report

    def checklist(self, review: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """Return concrete next steps derived from the latest local review."""
        report = review if isinstance(review, dict) else self.review()
        by_id = {
            item.get("id"): item
            for item in report.get("checks", [])
            if isinstance(item, dict)
        }
        items: List[Dict[str, Any]] = []
        audit_item = by_id.get("workspace_audit", {})
        if audit_item.get("status") in ("fail", "warn"):
            items.append(
                {
                    "id": "fix_findings",
                    "title": "Remove or rotate exposed secrets",
                    "detail": audit_item.get("detail") or "",
                    "done": False,
                    "priority": 1 if audit_item.get("status") == "fail" else 2,
                }
            )
        network_item = by_id.get("network_listeners", {})
        if network_item.get("status") == "warn":
            items.append(
                {
                    "id": "limit_listeners",
                    "title": "Limit services that listen on all interfaces",
                    "detail": network_item.get("detail") or "",
                    "done": False,
                    "priority": 2,
                }
            )
        permissions_item = by_id.get("private_permissions", {})
        if permissions_item.get("status") == "warn":
            items.append(
                {
                    "id": "fix_permissions",
                    "title": "Make private state owner-only",
                    "detail": permissions_item.get("detail") or "",
                    "done": False,
                    "priority": 2,
                }
            )
        defence_item = by_id.get("runtime_defence", {})
        if defence_item.get("status") == "warn":
            items.append(
                {
                    "id": "review_alerts",
                    "title": "Review runtime-defence alerts",
                    "detail": defence_item.get("detail") or "",
                    "done": False,
                    "priority": 3,
                }
            )
        events = report.get("events") if isinstance(report.get("events"), dict) else {}
        if events.get("unacknowledged"):
            items.append(
                {
                    "id": "acknowledge_events",
                    "title": "Review new local security events",
                    "detail": f"{events.get('unacknowledged')} event(s) are not acknowledged",
                    "done": False,
                    "priority": 3,
                }
            )
        items.append(
            {
                "id": "backup_state",
                "title": "Keep an encrypted backup of state and lessons",
                "detail": "Back up chats, memory, learning progress, and settings to private storage.",
                "done": False,
                "priority": 4,
            }
        )
        items.sort(key=lambda item: (item["priority"], item["id"]))
        return items

    def summary(self) -> str:
        """One short line for dashboards."""
        report = self.review(run_network=False)
        counts = report.get("counts", {})
        return (
            f"security {report.get('overall', 'warn')}: "
            f"{counts.get('fail', 0)} fail, {counts.get('warn', 0)} warn, "
            f"{counts.get('pass', 0)} pass"
        )


def _finding_counts(findings: Sequence[Dict[str, Any]]) -> Dict[str, int]:
    counts = {level: 0 for level in audit.SEVERITY_ORDER}
    for item in findings:
        severity = str(item.get("severity") or "info")
        counts[severity] = counts.get(severity, 0) + 1
    counts["total"] = len(findings)
    return counts
