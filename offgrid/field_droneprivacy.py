"""Privacy redaction, state-file permission review and retention for drone data."""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from .field_dronecommon import (
    MAX_NAME,
    STATE_FILENAME,
    DroneRepeaterError,
    DroneRepeaterRefused,
    choice,
    clock_seconds,
    integer,
    log_drone_action,
    save_drone_state,
    text,
)
from .field_r13common import (
    clean,
    load_state as load_strict_state,
    rows,
    state_file,
)
from .private import mode_of
from .private_state import iso_stamp, parse_iso_stamp

ARCHIVE_FILENAME = "drone-repeater-archive.json"


def redact_site_label(value: Any) -> str:
    """Hide a site label in summaries while keeping rows distinguishable."""
    cleaned = ""
    try:
        cleaned = clean(value, MAX_NAME)
    except ValueError:
        cleaned = ""
    if not cleaned:
        return ""
    digest = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()[:6]
    return f"redacted-site-{digest}"


def redact_run_row(row: Mapping[str, Any]) -> Dict[str, Any]:
    """Return a run copy with site labels redacted in the run and its plan."""
    item = dict(row)
    item["site_label"] = redact_site_label(item.get("site_label"))
    item["site_label_redacted"] = True
    plan = item.get("plan")
    if isinstance(plan, Mapping):
        plan_copy = dict(plan)
        plan_copy["site_label"] = redact_site_label(plan_copy.get("site_label"))
        plan_copy["site_label_redacted"] = True
        item["plan"] = plan_copy
    return item


def privacy_review(
    root: Path,
    *,
    older_than_days: Any = 90,
    clock: Any = None,
    load_state: Callable[[], Dict[str, Any]],
    mode_of_fn: Callable[[Path], Optional[int]] = mode_of,
    limits: str,
    privacy_note: str,
) -> Dict[str, Any]:
    """Report local state-file permissions and old-run retention counts."""
    days = integer(older_than_days, "older-than days", minimum=0, maximum=36500)
    state = load_state()
    path = state_file(root, STATE_FILENAME)
    exists = False
    try:
        exists = path.is_file()
    except OSError:
        exists = False
    mode = mode_of_fn(path) if exists else None
    readable: Optional[bool]
    permission_check = "posix mode bits"
    if not exists:
        readable = False
        permission_check = "no state file yet"
    elif mode is not None:
        readable = bool(mode & 0o077)
    else:
        permission_check = "windows ACL via icacls"
        try:
            result = subprocess.run(
                ["icacls", str(path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
            )
            output = (result.stdout or "").lower()
            if result.returncode != 0:
                readable = None
            else:
                readable = any(
                    token in output
                    for token in (
                        "builtin\\users",
                        "builtin\\administrators",
                        "nt authority\\system",
                        "owner rights",
                        "everyone",
                        "authenticated users",
                        "interactive",
                        "(i)",
                    )
                )
        except (OSError, subprocess.SubprocessError, ValueError):
            readable = None
            permission_check = "permission check unavailable"
    now_seconds = clock_seconds(clock)
    cutoff = now_seconds - days * 86400.0
    runs = state.get("runs") or []
    old_runs: List[Dict[str, Any]] = []
    for row in runs:
        created = parse_iso_stamp(row.get("created_at"))
        if created is not None and created <= cutoff:
            old_runs.append(row)
    warnings: List[str] = []
    if exists and readable is True:
        warnings.append(
            "the unencrypted state file is readable by other local accounts; "
            "restrict it to the owner with your operating system permissions"
        )
    elif exists and readable is None:
        warnings.append(
            "could not verify whether the unencrypted state file is readable "
            "by other local accounts; check its permissions yourself"
        )
    if old_runs:
        warnings.append(
            f"{len(old_runs)} run(s) are older than {days} day(s); archive or clear "
            "them with archive --mode archive|clear --confirmed yes"
        )
    runs_summary = [
        {
            "id": row.get("id", ""),
            "kind": row.get("kind", ""),
            "outcome": row.get("outcome", ""),
            "created_at": row.get("created_at", ""),
            "site_label": redact_site_label(row.get("site_label", "")),
            "site_label_redacted": True,
        }
        for row in runs[-20:]
    ]
    return {
        "ok": True,
        "read_only": True,
        "writes_state": False,
        "state_file": str(path),
        "state_file_relative": f".offgrid/field/{STATE_FILENAME}",
        "state_file_exists": exists,
        "encrypted": False,
        "permission_mode": oct(mode) if mode is not None else None,
        "permission_check": permission_check,
        "readable_by_other_local_accounts": readable,
        "warnings": warnings,
        "retention": {
            "older_than_days": days,
            "run_count": len(runs),
            "old_run_count": len(old_runs),
            "old_run_ids": [row.get("id", "") for row in old_runs],
            "checkin_count": len(state.get("checkins") or []),
            "plan_count": len(state.get("plans") or []),
            "archive_file": f".offgrid/field/{ARCHIVE_FILENAME}",
            "archive_hint": "archive --mode archive|clear --older-than-days N --confirmed yes",
        },
        "runs_summary": runs_summary,
        "message": (
            "Privacy and retention review finished. The state file is "
            "unencrypted local JSON; summaries redact site labels."
        ),
        "limits": limits,
        "privacy_note": privacy_note,
    }


def archive_runs(
    root: Path,
    *,
    older_than_days: Any = 90,
    mode: Any = "archive",
    confirmed: Any = "",
    clock: Any = None,
    load_state: Callable[[], Dict[str, Any]],
    limits: str,
    privacy_note: str,
) -> Dict[str, Any]:
    """Archive or clear old simulated runs after explicit human confirmation."""
    clean_mode = choice(mode, "archive mode", ("archive", "clear"))
    days = integer(older_than_days, "older-than days", minimum=0, maximum=36500)
    confirmation = text(confirmed, "confirmation", limit=20, allow_empty=True).lower()
    if confirmation not in ("yes", "y", "true", "1"):
        raise DroneRepeaterRefused(
            "a person must confirm the retention action before old runs are "
            "archived or cleared. Pass --confirmed yes; nothing was changed."
        )
    state = load_state()
    now_seconds = clock_seconds(clock)
    now_text = iso_stamp(now_seconds)
    cutoff = now_seconds - days * 86400.0
    selected = []
    for row in state["runs"]:
        created = parse_iso_stamp(row.get("created_at"))
        if created is not None and created <= cutoff:
            selected.append(row)
    selected_ids = [str(row.get("id") or "") for row in selected]
    archive_file = f".offgrid/field/{ARCHIVE_FILENAME}"
    if clean_mode == "archive" and selected:
        archive_state = load_strict_state(
            root,
            ARCHIVE_FILENAME,
            version=1,
            error_cls=DroneRepeaterError,
            make_default=lambda: {"version": 1, "archived": []},
        )
        archived_rows = rows(archive_state, "archived")
        for row in selected:
            archived_rows.append(
                {
                    "id": row.get("id", ""),
                    "kind": row.get("kind", ""),
                    "outcome": row.get("outcome", ""),
                    "node_status": row.get("node_status", ""),
                    "released": row.get("released"),
                    "created_at": row.get("created_at", ""),
                    "site_label": redact_site_label(row.get("site_label", "")),
                    "site_label_redacted": True,
                    "archived_at": now_text,
                }
            )
        save_drone_state(
            root,
            ARCHIVE_FILENAME,
            {"version": 1, "archived": archived_rows},
        )
    if selected:
        state["runs"] = [
            row for row in state["runs"] if str(row.get("id") or "") not in selected_ids
        ]
        state["checkins"] = [
            row
            for row in state["checkins"]
            if str(row.get("run_id") or "") not in selected_ids
        ]
        save_drone_state(root, STATE_FILENAME, state)
    log_drone_action(
        root,
        clock,
        "action",
        "Drone repeater retention action finished",
        f"mode={clean_mode} runs={len(selected)}",
    )
    verb = "archived" if clean_mode == "archive" else "cleared"
    return {
        "ok": True,
        "confirmed": True,
        "mode": clean_mode,
        "older_than_days": days,
        "cutoff": iso_stamp(cutoff),
        "selected_count": len(selected),
        "archived_count": len(selected) if clean_mode == "archive" else 0,
        "cleared_count": len(selected) if clean_mode == "clear" else 0,
        "selected_run_ids": selected_ids,
        "remaining_run_count": len(state["runs"]),
        "remaining_checkin_count": len(state["checkins"]),
        "archive_file": archive_file if clean_mode == "archive" else "",
        "site_labels_redacted_in_archive": True,
        "message": (
            f"{len(selected)} old run(s) {verb}. Open retrieval markers were "
            "not changed. Site labels in summaries are redacted."
        ),
        "simulation_only": True,
        "real_drone_flown": False,
        "limits": limits,
        "privacy_note": privacy_note,
    }
