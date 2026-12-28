"""Seasonal maintenance reminders stored locally with snooze and completion records.

Checklists cover battery checks, sensor calibration, backup drills, and map pack
refresh. Reminders are gentle: no background nagging, no notifications pushed
by OffGrid, no telemetry. Dates use the UTC clock. Nothing is ever deleted.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from .private import ensure_private_dir, harden_file, write_private_text

STATE_FILE = Path(".offgrid") / "maintenance" / "state.json"
SOON_DAYS = 7
DEFAULT_SNOOZE_DAYS = 7
MAX_SNOOZE_DAYS = 90
STOP_LINE = (
    "STOP AND GET HELP: stop if anything feels unsafe, and ask a qualified person "
    "for mains power, battery terminals, gas, or anything you are not sure about."
)

TASKS: Dict[str, Dict[str, Any]] = {
    "battery-check": {
        "title": "Battery check",
        "season": "Every month",
        "interval_days": 30,
        "detail": "Look at battery terminals for corrosion or heat, check charging, and test the battery monitor reading.",
        "safety": "Do not touch battery terminals with metal tools. Ask a qualified person for terminals, fuses, or wiring. " + STOP_LINE,
        "next_step": "Run: offgrid maintenance done battery-check --note \"what you saw\"",
    },
    "sensor-calibration": {
        "title": "Sensor calibration",
        "season": "Every 3 months",
        "interval_days": 90,
        "detail": "Test smoke and CO alarms with their test buttons, check tank level readings against known levels, and confirm every sensor reports.",
        "safety": "Keep working smoke and CO alarms even when the hub is offline. Do not disable a safety sensor to silence it. " + STOP_LINE,
        "next_step": "Run: offgrid maintenance done sensor-calibration --note \"what you tested\"",
    },
    "backup-drill": {
        "title": "Backup drill",
        "season": "Every month",
        "interval_days": 30,
        "detail": "Make an encrypted backup and run a restore drill to prove it opens.",
        "safety": "Keep a second copy on a separate device and keep the passphrase safe. A lost passphrase cannot be recovered.",
        "next_step": "Run: offgrid data-safety backup BACKUP_FILE --passphrase-file FILE",
    },
    "map-pack-refresh": {
        "title": "Map pack refresh",
        "season": "Every 6 months",
        "interval_days": 180,
        "detail": "Verify saved offline map packs and refresh the regions you use when you are online.",
        "safety": "Check road closures and local conditions before travel. An offline map is not a substitute for current local warnings.",
        "next_step": "Run: offgrid map-pack list",
    },
}


class MaintenanceError(ValueError):
    """A maintenance request is invalid, with a plain reason."""


def _now_iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(stamp: Any) -> Optional[datetime]:
    text = str(stamp or "").strip()
    if not text:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _state_path(workspace: Any) -> Path:
    return Path(workspace).expanduser() / STATE_FILE


def _default_state() -> Dict[str, Any]:
    return {
        "schema": 1,
        "tasks": {
            key: {
                "last_done_at": "",
                "snoozed_until": "",
                "history": [],
            }
            for key in TASKS
        },
    }


def _load(workspace: Any) -> Dict[str, Any]:
    path = _state_path(workspace)
    try:
        raw_text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return _default_state()
    except OSError as exc:
        raise MaintenanceError(f"could not read maintenance reminders: {exc}. The file was left unchanged.") from None
    try:
        raw = json.loads(raw_text)
    except ValueError:
        raise MaintenanceError(
            "the maintenance reminders file is not valid JSON. It was left unchanged; restore it or move it aside before saving new reminders."
        ) from None
    if not isinstance(raw, dict) or not isinstance(raw.get("tasks"), dict):
        raise MaintenanceError("the maintenance reminders file is not valid state. It was left unchanged.")
    state = _default_state()
    for key in TASKS:
        entry = raw["tasks"].get(key)
        if isinstance(entry, dict):
            state["tasks"][key] = {
                "last_done_at": str(entry.get("last_done_at") or ""),
                "snoozed_until": str(entry.get("snoozed_until") or ""),
                "history": list(entry.get("history") or []),
            }
    return state


def _save(workspace: Any, state: Mapping[str, Any]) -> None:
    path = _state_path(workspace)
    try:
        ensure_private_dir(path.parent)
        write_private_text(path, json.dumps(state, indent=2, sort_keys=True) + "\n")
        harden_file(path)
    except OSError as exc:
        raise MaintenanceError(f"could not save maintenance reminders: {exc}") from None


def _task_or_error(task_id: Any) -> tuple:
    key = str(task_id or "").strip().lower().replace("_", "-")
    if key not in TASKS:
        raise MaintenanceError("unknown maintenance task; choose one of: " + ", ".join(TASKS))
    return key, TASKS[key]


def status(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Return the checklist with gentle due, soon, snoozed, and done states."""
    moment = now or datetime.now(timezone.utc)
    state = _load(workspace)
    rows: List[Dict[str, Any]] = []
    counts = {"due": 0, "soon": 0, "snoozed": 0, "ok": 0}
    for key, spec in TASKS.items():
        entry = state["tasks"][key]
        last_done = _parse(entry.get("last_done_at"))
        snoozed_until = _parse(entry.get("snoozed_until"))
        if last_done is None:
            due_at = moment
            next_due = moment
        else:
            next_due = last_done + timedelta(days=int(spec["interval_days"]))
            due_at = next_due
        days_until = (next_due - moment).total_seconds() / 86400.0
        snoozed = bool(snoozed_until and snoozed_until > moment)
        if snoozed:
            status_key = "snoozed"
            message = f"Snoozed until {_now_iso(snoozed_until)}. No reminder will show before then."
        elif days_until <= 0:
            status_key = "due"
            days_over = max(0, int((moment - next_due).total_seconds() // 86400))
            message = (
                "Due now. A gentle reminder: " + spec["next_step"]
                if days_over == 0
                else f"Due {days_over} day(s) ago. A gentle reminder: " + spec["next_step"]
            )
        elif days_until <= SOON_DAYS:
            status_key = "soon"
            message = f"Coming up in {max(1, int(round(days_until)))} day(s). No action needed yet."
        else:
            status_key = "ok"
            message = f"Next due {_now_iso(next_due)}. Nothing to do now."
        counts[status_key] += 1
        rows.append(
            {
                "id": key,
                "title": spec["title"],
                "season": spec["season"],
                "interval_days": spec["interval_days"],
                "detail": spec["detail"],
                "safety": spec["safety"],
                "next_step": spec["next_step"],
                "status": status_key,
                "message": message,
                "last_done_at": entry.get("last_done_at") or "",
                "snoozed_until": entry.get("snoozed_until") or "",
                "next_due_at": _now_iso(next_due),
                "completion_count": len(entry.get("history") or []),
            }
        )
    due_titles = [row["title"] for row in rows if row["status"] == "due"]
    if due_titles:
        headline = "Gentle reminder: " + ", ".join(due_titles) + " due."
    elif counts["soon"]:
        headline = "Nothing due now. Some checks are coming up soon."
    else:
        headline = "Nothing due now."
    return {
        "ok": True,
        "generated_at": _now_iso(moment),
        "headline": headline,
        "counts": counts,
        "tasks": rows,
        "note": "Reminders stay on this computer. OffGrid does not nag or send notifications on its own.",
        "safety_stop_line": STOP_LINE,
    }


def mark_done(
    workspace: Any,
    task_id: str,
    *,
    note: str = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    key, spec = _task_or_error(task_id)
    moment = now or datetime.now(timezone.utc)
    state = _load(workspace)
    entry = state["tasks"][key]
    stamp = _now_iso(moment)
    clean_note = str(note or "").strip()[:300]
    entry["last_done_at"] = stamp
    entry["snoozed_until"] = ""
    entry["history"] = list(entry.get("history") or []) + [{"done_at": stamp, "note": clean_note}]
    _save(workspace, state)
    return {
        "ok": True,
        "task": key,
        "title": spec["title"],
        "done_at": stamp,
        "note": clean_note,
        "next_due_at": _now_iso(moment + timedelta(days=int(spec["interval_days"]))),
        "message": f"Saved: {spec['title']} marked done. Next check is due in {spec['interval_days']} days. No reminder will show before then.",
    }


def snooze(
    workspace: Any,
    task_id: str,
    *,
    days: int = DEFAULT_SNOOZE_DAYS,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    key, spec = _task_or_error(task_id)
    if isinstance(days, bool) or not isinstance(days, int) or days < 1 or days > MAX_SNOOZE_DAYS:
        raise MaintenanceError(f"snooze days must be a whole number from 1 to {MAX_SNOOZE_DAYS}")
    moment = now or datetime.now(timezone.utc)
    state = _load(workspace)
    until = _now_iso(moment + timedelta(days=days))
    state["tasks"][key]["snoozed_until"] = until
    _save(workspace, state)
    return {
        "ok": True,
        "task": key,
        "title": spec["title"],
        "snoozed_until": until,
        "message": f"Snoozed {spec['title']} until {until}. No reminder will show before then.",
    }


def history(workspace: Any, *, limit: int = 20) -> List[Dict[str, Any]]:
    state = _load(workspace)
    rows: List[Dict[str, Any]] = []
    for key in TASKS:
        for item in state["tasks"][key].get("history") or []:
            if isinstance(item, dict):
                rows.append({"task": key, "title": TASKS[key]["title"], **item})
    rows.sort(key=lambda item: str(item.get("done_at") or ""))
    wanted = max(0, int(limit))
    return rows[-wanted:] if wanted else []


def format_status(report: Mapping[str, Any]) -> List[str]:
    lines = [
        str(report.get("headline") or "Maintenance reminders"),
        f"  Due: {report['counts']['due']}  Soon: {report['counts']['soon']}  "
        f"Snoozed: {report['counts']['snoozed']}  OK: {report['counts']['ok']}",
        "",
    ]
    for task in report.get("tasks") or []:
        lines.append(f"[{task['status'].upper()}] {task['title']} ({task['season']})")
        lines.append(f"  {task['detail']}")
        lines.append(f"  {task['message']}")
        lines.append(f"  Safety: {task['safety']}")
    lines.extend(["", str(report.get("note") or ""), f"Safety: {STOP_LINE}"])
    return lines
