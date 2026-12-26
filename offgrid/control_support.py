"""Masked support bundle for the OffGrid Command Center.

The bundle contains local status, counts and redacted checks only.  It never
includes note text, chat messages or manual text, and every string is passed
through secret redaction and home/workspace path masking.
"""

from __future__ import annotations

import json
import platform
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from .control_privacy import build_storage_report, mask_private_text
from .control_readiness import build_readiness_report
from .field_mode import field_content_freshness
from .field_reviews import effective_field_reviewed_at
from .security_center import redact_secrets

MAX_TEXT_CHARS = 2400
MAX_LIST_ITEMS = 30


def _now_iso(clock: Optional[Callable[[], float]]) -> str:
    try:
        seconds = float(clock()) if callable(clock) else time.time()
    except Exception:  # noqa: BLE001
        seconds = time.time()
    try:
        return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (OverflowError, OSError, ValueError):
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_PATH_START_RE = re.compile(
    r"(?i)^(?:[a-z]:[\\/]|~[\\/]|\\\\[^\\/\r\n]+[\\/]|/(?:home|users|tmp|var|opt|mnt|media|srv|etc)/)"
)
_PATH_IN_TEXT_RE = re.compile(
    r"(?i)(?:(?<![a-z0-9])[a-z]:[\\/]|~[\\/]|\\\\[^\\/\s]+[\\/]|/(?:home|users|tmp|var|opt|mnt|media|srv|etc)/)[^\"'<>\r\n]*?(?=\s+https?://|[\"'<>\r\n]|$)"
)


def _mask(value: Any, root: Any) -> str:
    text = redact_secrets(str(value or ""), MAX_TEXT_CHARS)
    text = mask_private_text(text, root=root)
    # Whole path values become one placeholder. Embedded paths run to the end
    # of the line or quote, or stop before a following URL, so folder names
    # with spaces cannot leak a tail.
    if _PATH_START_RE.match(text.strip()):
        return "<masked path>"
    return _PATH_IN_TEXT_RE.sub("<masked path>", text)


def _safe_mapping(value: Any, root: Any, depth: int = 0) -> Any:
    if depth > 5:
        return ""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return _mask(value, root)
    if isinstance(value, Mapping):
        out: Dict[str, Any] = {}
        for key, item in list(value.items())[:MAX_LIST_ITEMS]:
            name = str(key)
            lowered = name.casefold()
            if any(
                token in lowered
                for token in (
                    "password",
                    "passphrase",
                    "secret",
                    "token",
                    "content",
                    "messages",
                    "text",
                )
            ) and lowered not in ("reports_text", "report_text"):
                continue
            out[_mask(name, root)] = _safe_mapping(item, root, depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        return [_safe_mapping(item, root, depth + 1) for item in list(value)[:MAX_LIST_ITEMS]]
    return _mask(value, root)


def build_support_bundle(
    app: Any, *, clock: Optional[Callable[[], float]] = None
) -> Dict[str, Any]:
    """Create one masked JSON support bundle and return its text too."""
    root = getattr(app, "root", None)
    generated_at = _now_iso(clock)

    model: Dict[str, Any] = {}
    try:
        status = app._runtime_status_safe()
        if isinstance(status, Mapping):
            model = {
                "state": status.get("state"),
                "runtime_found": status.get("runtime_found"),
                "model_found": status.get("model_found"),
                "model_key": status.get("model_key"),
                "model_file": status.get("model_file"),
                "runtime_integrity": status.get("runtime_integrity"),
                "runtime_detail": status.get("runtime_detail"),
                "needs_provision": status.get("needs_provision"),
                "message": status.get("message"),
            }
    except Exception as exc:  # noqa: BLE001
        model = {"error": str(exc)}

    model_health: Dict[str, Any] = {}
    try:
        inspector = getattr(app, "_model_health_payload", None)
        model_health = {
            "checked": False,
            "supported": callable(inspector),
            "note": "Full model health runs only when requested in System & Model.",
            "runtime_integrity": model.get("runtime_integrity") if isinstance(model, Mapping) else None,
        }
    except Exception as exc:  # noqa: BLE001
        model_health = {"error": str(exc)}

    readiness: Dict[str, Any] = {}
    try:
        report = build_readiness_report(app, clock=clock)
        if isinstance(report, Mapping):
            readiness = {
                "status": report.get("status"),
                "ready": report.get("ready"),
                "counts": report.get("counts"),
                "checks": report.get("checks") or [],
                "report_text": report.get("report_text") or "",
            }
    except Exception as exc:  # noqa: BLE001
        readiness = {"error": str(exc)}

    storage: Dict[str, Any] = {}
    try:
        report = build_storage_report(app, clock=clock)
        if isinstance(report, Mapping):
            storage = {
                "total_bytes": report.get("total_bytes"),
                "total_files": report.get("total_files"),
                "areas": report.get("areas") or [],
                "privacy": report.get("privacy") or [],
                "report_text": report.get("report_text") or "",
            }
    except Exception as exc:  # noqa: BLE001
        storage = {"error": str(exc)}

    backup: Dict[str, Any] = {}
    try:
        status = app._backup_status_payload()
        if isinstance(status, Mapping):
            backup["status"] = status.get("status")
            backup["last_backup_at"] = status.get("last_backup_at")
            backup["last_backup_name"] = status.get("last_backup_name")
            backup["changed"] = status.get("changed")
        schedule = app._backup_schedule().status()
        if isinstance(schedule, Mapping):
            backup["schedule"] = {
                "enabled": schedule.get("enabled"),
                "interval_days": schedule.get("interval_days"),
                "keep_last": schedule.get("keep_last"),
                "due": schedule.get("due"),
                "backup_count": schedule.get("backup_count"),
                "total_bytes": schedule.get("total_bytes"),
                "folder": schedule.get("folder"),
            }
    except Exception as exc:  # noqa: BLE001
        backup = {"error": str(exc)}

    field_freshness: Dict[str, Any] = {}
    try:
        freshness = field_content_freshness(
            clock=clock, reviewed_at=effective_field_reviewed_at(root)
        )
        if isinstance(freshness, Mapping):
            field_freshness = {
                "reviewed_at": freshness.get("reviewed_at"),
                "age_days": freshness.get("age_days"),
                "stale": freshness.get("stale"),
                "message": freshness.get("message"),
            }
    except Exception as exc:  # noqa: BLE001
        field_freshness = {"error": str(exc)}

    private_lock: Dict[str, Any] = {}
    try:
        lock = getattr(app, "private_lock", None)
        if lock is not None:
            status = lock.status()
            private_lock = {
                "enabled": status.get("enabled"),
                "locked": status.get("locked"),
                "idle_minutes": status.get("idle_minutes"),
                "lock_on_close": status.get("lock_on_close"),
            }
    except Exception as exc:  # noqa: BLE001
        private_lock = {"error": str(exc)}

    bundle: Dict[str, Any] = {
        "format": "offgrid-support-bundle/1",
        "masked": True,
        "generated_at": generated_at,
        "app": {"name": "OffGrid Command Center", "version": 1},
        "host": {
            "system": platform.system(),
            "release": platform.release(),
            "python": platform.python_version(),
        },
        "model": _safe_mapping(model, root),
        "model_health": _safe_mapping(model_health, root),
        "readiness": _safe_mapping(readiness, root),
        "storage": _safe_mapping(storage, root),
        "backup": _safe_mapping(backup, root),
        "field_freshness": _safe_mapping(field_freshness, root),
        "private_lock": _safe_mapping(private_lock, root),
        "privacy_note": (
            "Paths and secrets are masked. Notes, chats and manual text are not included. "
            "Review the file before sharing it."
        ),
    }
    text = json.dumps(bundle, ensure_ascii=False, indent=2) + "\n"
    if root:
        # Final safety pass on serialized text as well.
        text = mask_private_text(text, root=root)
    try:
        stamp = datetime.strptime(generated_at, "%Y-%m-%dT%H:%M:%SZ").strftime("%Y%m%d-%H%M%S")
    except ValueError:
        stamp = "bundle"
    return {
        "ok": True,
        "masked": True,
        "filename": f"offgrid-support-{stamp}.json",
        "content_type": "application/json",
        "bundle": bundle,
        "text": text,
        "bytes": len(text.encode("utf-8")),
    }


__all__ = ["build_support_bundle"]
