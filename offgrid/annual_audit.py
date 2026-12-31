"""Annual System Audit: yearly backups, batteries, sensors, skills, and legacy.

The audit is a local checklist built from five categories. You confirm each
check yourself after doing it; OffGrid does not read hardware, test a backup,
replace a battery, or contact anyone. An open audit older than 365 days is
marked overdue and never shown as complete. Nothing is deleted, and no data
is uploaded.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional

from . import round12_common as common, safety_cards

FILENAME = "annual_audit.json"
CATEGORIES = ("backups", "batteries", "sensors", "skills", "legacy")
TEMPLATE = [
    {"id": "backup_test", "category": "backups", "title": "Test a backup restore", "detail": "Restore a backup to a safe test folder and open a few files. A backup you never tested is not known to work.", "card": "legacy"},
    {"id": "backup_copy", "category": "backups", "title": "Keep a second copy somewhere separate", "detail": "Keep an encrypted copy on a separate drive or a second safe place, and tell a trusted person where it is.", "card": "legacy"},
    {"id": "battery_health", "category": "batteries", "title": "Check batteries for health, swelling, leaks, or heat", "detail": "Look for swelling, leaks, corrosion, heat, or cracked cases. Replace damaged batteries as the maker says. Ask a qualified person for fixed battery banks.", "card": "electrical"},
    {"id": "alarm_batteries", "category": "batteries", "title": "Test smoke and carbon monoxide alarms", "detail": "Press the test button and replace batteries as the maker says. Replace the whole alarm when it is past its service date.", "card": "carbon_monoxide"},
    {"id": "sensor_compare", "category": "sensors", "title": "Compare sensor readings with what you see yourself", "detail": "Check temperature, water level, tank, door, and power readings against a second measure or your own eyes. Mark any sensor that is far off.", "card": "annual_audit"},
    {"id": "sensor_clean", "category": "sensors", "title": "Clean, secure, and inspect sensor mounts and wiring", "detail": "Clean dust and insects off sensors, check mounts and cables, and keep water away from electrical parts. Use a qualified person for fixed wiring.", "card": "electrical"},
    {"id": "skill_drill", "category": "skills", "title": "Practice the emergency plan and one drill", "detail": "Run a fire or flood evacuation drill and practice the stop line for the systems you use. Never make real smoke or flame for a drill.", "card": "fire_evacuation"},
    {"id": "skill_cards", "category": "skills", "title": "Review the safety cards for your systems and skills", "detail": "Read the hazard why, signs, safe steps, stop line, and sources for your fuel, electrical, fall, vehicle, and water systems. Note what changed.", "card": "annual_audit"},
    {"id": "legacy_review", "category": "legacy", "title": "Review the legacy plan with a trusted person", "detail": "Check that a trusted person knows where the plan, backup, and passphrase location are kept. The plan is not a will or medical order.", "card": "legacy"},
    {"id": "legacy_contacts", "category": "legacy", "title": "Update trusted contacts, keys, and backup location", "detail": "Update people, devices, and keys that changed this year, and test that the right person can reach the backup.", "card": "legacy"},
]


class AuditError(common.Round12Error):
    pass


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"audits": {}, "active": None, "next_audit": 1})


def _card() -> Dict[str, Any]:
    return safety_cards.get_card("annual_audit")


def _cards_for(items: List[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    cards = [_card()]
    seen = {"annual_audit"}
    for item in items:
        card_id = item.get("card") or ""
        if card_id and card_id not in seen:
            try:
                cards.append(safety_cards.get_card(card_id))
                seen.add(card_id)
            except ValueError:
                pass
    return cards


def _audit_order(key: str) -> Any:
    tail = str(key).split("-")[-1]
    return (0, int(tail)) if tail.isdigit() else (1, str(key))


def start(workspace: Any, year: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    if isinstance(year, bool):
        raise AuditError("year must be a whole year such as 2026")
    text = str(year if year is not None else "").strip()
    if not re.fullmatch(r"\d{4}", text):
        raise AuditError("year must be a whole year such as 2026")
    year_value = int(text)
    if not 2000 <= year_value <= 2100:
        raise AuditError("year must be between 2000 and 2100")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    state = _state(workspace)
    active_id = state.get("active")
    if active_id:
        existing = (state.get("audits") or {}).get(active_id)
        if existing and not existing.get("completed"):
            raise AuditError(f"audit {existing['id']} for {existing['year']} is still open. Finish it before starting another.")
    for row in (state.get("audits") or {}).values():
        if row.get("year") == year_value:
            raise AuditError(f"an audit for {year_value} is already recorded ({row['id']}). Use a new year or review the saved one.")
    audit_id = f"audit-{int(state.get('next_audit', 1))}"
    state["next_audit"] = int(state.get("next_audit", 1)) + 1
    row = {
        "id": audit_id,
        "year": year_value,
        "started_at": common.now_iso(current),
        "completed_at": None,
        "completed": False,
        "items": [dict(item, done=False, done_at=None, note="") for item in TEMPLATE],
        "categories": list(CATEGORIES),
    }
    state.setdefault("audits", {})[audit_id] = row
    state["active"] = audit_id
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Annual audit {audit_id} for {year_value} started: {len(row['items'])} checks in {len(CATEGORIES)} categories.",
        "audit": row,
        "safety": _cards_for(row["items"]),
        "note": "You confirm each check yourself. OffGrid does not test hardware, read backups, or replace batteries.",
    }


def done(workspace: Any, item_id: str, *, note: str = "", now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    audit_id = state.get("active")
    audit = (state.get("audits") or {}).get(audit_id) if audit_id else None
    if not audit or audit.get("completed"):
        raise AuditError("no annual audit is open. Run: offgrid annual-audit start --year 2026")
    key = str(item_id or "").strip().lower()
    item = next((entry for entry in audit["items"] if entry["id"] == key), None)
    if not item:
        raise AuditError(f"unknown audit item {item_id!r}; choose one of: {', '.join(entry['id'] for entry in audit['items'])}")
    if item.get("done"):
        raise AuditError(f"item {key} is already done")
    item["done"] = True
    item["done_at"] = common.now_iso(now)
    item["note"] = common.clean_text(note, 400, "note")
    if all(entry.get("done") for entry in audit["items"]):
        audit["completed"] = True
        audit["completed_at"] = common.now_iso(now)
        audit["next_due_on"] = (common.parse_datetime(audit["completed_at"]) + timedelta(days=365)).date().isoformat()
    common.save_state(workspace, FILENAME, state)
    remaining = [entry["id"] for entry in audit["items"] if not entry.get("done")]
    return {
        "message": f"{key} done. {len(remaining)} check(s) left." if remaining else f"Annual audit {audit_id} for {audit['year']} complete. Next due {audit['next_due_on']}.",
        "item": item,
        "audit": audit,
        "remaining": remaining,
        "safety": _cards_for(audit["items"]),
    }


def status(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    today = current.date()
    state = _state(workspace)
    audits = [state["audits"][key] for key in sorted(state.get("audits") or {}, key=_audit_order)]
    active_id = state.get("active")
    audit = (state.get("audits") or {}).get(active_id) if active_id else None
    if not audit:
        return {
            "configured": False,
            "message": "No annual audit yet. Run: offgrid annual-audit start --year " + str(today.year),
            "audits": audits,
            "safety": _cards_for(TEMPLATE),
            "note": "Local yearly checklist only. No hardware tests or uploads.",
        }
    remaining = [entry["id"] for entry in audit["items"] if not entry.get("done")]
    overdue = False
    due_on = audit.get("next_due_on")
    if not audit.get("completed"):
        started = common.parse_datetime(audit["started_at"])
        due_on = (started + timedelta(days=365)).date().isoformat()
        overdue = started.date() + timedelta(days=365) < today
    elif due_on:
        overdue = common.parse_date(due_on, "next due date") < today
    return {
        "configured": True,
        "audit": audit,
        "audits": audits,
        "remaining": remaining,
        "progress": {"done": len(audit["items"]) - len(remaining), "total": len(audit["items"])},
        "categories": {category: [entry["id"] for entry in audit["items"] if entry["category"] == category] for category in CATEGORIES},
        "due_on": due_on,
        "overdue": overdue,
        "note": "You confirm each check yourself. OffGrid does not test hardware, read backups, or replace batteries.",
        "safety": _cards_for(audit["items"]),
        "message": f"Annual audit {audit['id']} for {audit['year']}: {len(audit['items']) - len(remaining)}/{len(audit['items'])} done"
        + (" (overdue)" if overdue else "")
        + ".",
    }


def history(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    audits = [state["audits"][key] for key in sorted(state.get("audits") or {}, key=_audit_order)]
    return {"audits": audits, "count": len(audits), "note": "Local yearly audit records only."}


def format_status(report: Mapping[str, Any]) -> List[str]:
    lines = ["Annual System Audit (backups, batteries, sensors, skills, legacy)"]
    if not report.get("configured"):
        lines.append(str(report.get("message") or ""))
        lines.append(str(report.get("note") or ""))
        return lines
    audit = report["audit"]
    lines.append(f"Audit {audit['id']} for {audit['year']}  |  {report['progress']['done']}/{report['progress']['total']} done" + ("  |  OVERDUE" if report.get("overdue") else ""))
    if report.get("due_on"):
        lines.append(f"Due on: {report['due_on']}")
    for category in audit.get("categories") or CATEGORIES:
        lines.append(f"  {category.title()}:")
        for item in audit["items"]:
            if item["category"] != category:
                continue
            mark = "DONE" if item.get("done") else "TODO"
            lines.append(f"    [{mark}] {item['id']}: {item['title']}" + (f" (card {item['card']})" if item.get("card") else ""))
            if item.get("note"):
                lines.append("        Note: " + item["note"])
    lines.append("Note: " + str(report.get("note") or ""))
    for card in report.get("safety") or [_card()]:
        for line in safety_cards.format_card(card):
            lines.append(line)
    return lines
