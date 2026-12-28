"""Fire-Ready Checklist: local self-check record for home fire readiness.

The checklist records your own dates and answers. It does not test alarms,
inspect extinguishers, call anyone, or fight fires. Missing or overdue items
keep the home at NOT_READY.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from . import round4_common as common
from . import safety_cards

FILENAME = "fire_ready.json"
SCHEMA = "offgrid.fire-ready-checklist/1"
SMOKE_DAYS = 180
CO_DAYS = 180
EXTINGUISHER_DAYS = 365
DRILL_DAYS = 180
DUE_SOON_DAYS = 30

FireReadyError = common.Round4Error


def _empty_setup() -> Dict[str, Any]:
    return {
        "smoke_alarms": False,
        "smoke_tested_on": "",
        "co_alarm": False,
        "co_tested_on": "",
        "extinguisher": False,
        "extinguisher_checked_on": "",
        "two_ways_out": False,
        "meeting_place": "",
        "drill_on": "",
        "notes": "",
    }


def _empty() -> Dict[str, Any]:
    return {"schema": SCHEMA, "setup": _empty_setup(), "history": [], "updated_at": ""}


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, _empty)


def _date_or_blank(value: Any, field: str, today: Any) -> str:
    if value in (None, ""):
        return ""
    parsed = common.parse_date(value, field)
    if parsed > today:
        raise FireReadyError(f"{field} cannot be in the future")
    return parsed.isoformat()


def setup(
    workspace: Any,
    *,
    smoke_alarms: bool = False,
    smoke_tested_on: Any = "",
    co_alarm: bool = False,
    co_tested_on: Any = "",
    extinguisher: bool = False,
    extinguisher_checked_on: Any = "",
    two_ways_out: bool = False,
    meeting_place: Any = "",
    drill_on: Any = "",
    notes: Any = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    current = common.today(now)
    smoke_date = _date_or_blank(smoke_tested_on, "smoke alarm tested-on date", current)
    co_date = _date_or_blank(co_tested_on, "CO alarm tested-on date", current)
    ext_date = _date_or_blank(extinguisher_checked_on, "extinguisher checked-on date", current)
    drill_date = _date_or_blank(drill_on, "drill date", current)
    if smoke_date and not smoke_alarms:
        raise FireReadyError("pass --smoke-alarms too when you give a smoke alarm test date")
    if co_date and not co_alarm:
        raise FireReadyError("pass --co-alarm too when you give a CO alarm test date")
    if ext_date and not extinguisher:
        raise FireReadyError("pass --extinguisher too when you give an extinguisher check date")
    row = {
        "smoke_alarms": bool(smoke_alarms),
        "smoke_tested_on": smoke_date,
        "co_alarm": bool(co_alarm),
        "co_tested_on": co_date,
        "extinguisher": bool(extinguisher),
        "extinguisher_checked_on": ext_date,
        "two_ways_out": bool(two_ways_out),
        "meeting_place": common.clean_text(meeting_place, 200, "meeting place"),
        "drill_on": drill_date,
        "notes": common.clean_text(notes, 500, "notes"),
    }
    state = _state(workspace)
    state["setup"] = row
    history = state.get("history") if isinstance(state.get("history"), list) else []
    history.append({"recorded_at": common.now_iso(now), "setup": dict(row)})
    state["history"] = history
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {
        "message": "Saved fire-readiness self-check. Old check records stay in history; nothing is deleted or sent.",
        "setup": row,
        "history_count": len(history),
        "safety": safety_cards.get_card("fire_evacuation"),
    }


def _check_item(
    key: str,
    label: str,
    present: bool,
    date_text: str,
    limit_days: int,
    today: Any,
    *,
    missing_text: str,
) -> Dict[str, Any]:
    stop: List[str] = []
    caution: List[str] = []
    if not present:
        stop.append(missing_text)
        return {"key": key, "label": label, "status": "NOT_READY", "detail": missing_text, "stop": stop, "caution": caution}
    if not date_text:
        message = f"{label}: record the date it was checked."
        stop.append(message)
        return {"key": key, "label": label, "status": "NOT_READY", "detail": message, "stop": stop, "caution": caution}
    try:
        checked = common.parse_date(date_text, label)
    except common.Round4Error:
        message = f"{label}: recorded date is not valid. Record it again."
        stop.append(message)
        return {"key": key, "label": label, "status": "NOT_READY", "detail": message, "stop": stop, "caution": caution}
    if checked > today:
        message = f"{label}: recorded date is in the future. Record the real date."
        stop.append(message)
        return {"key": key, "label": label, "status": "NOT_READY", "detail": message, "stop": stop, "caution": caution}
    age = (today - checked).days
    if age > limit_days:
        message = f"{label} is overdue: last checked {age} day(s) ago (limit {limit_days} days)."
        stop.append(message)
        return {"key": key, "label": label, "status": "NOT_READY", "detail": message, "stop": stop, "caution": caution}
    if age >= limit_days - DUE_SOON_DAYS:
        message = f"{label} is due soon: last checked {age} day(s) ago (limit {limit_days} days)."
        caution.append(message)
        return {"key": key, "label": label, "status": "CAUTION", "detail": message, "stop": stop, "caution": caution}
    return {
        "key": key,
        "label": label,
        "status": "READY",
        "detail": f"Last checked {checked.isoformat()} ({age} day(s) ago).",
        "stop": stop,
        "caution": caution,
    }


def status(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    current = common.today(now)
    setup_row = state.get("setup") if isinstance(state.get("setup"), dict) else {}
    items: List[Dict[str, Any]] = []
    items.append(
        _check_item(
            "smoke_alarms",
            "Smoke alarms on every level",
            setup_row.get("smoke_alarms") is True,
            str(setup_row.get("smoke_tested_on") or ""),
            SMOKE_DAYS,
            current,
            missing_text="Install smoke alarms on every level and test them; record the test date.",
        )
    )
    items.append(
        _check_item(
            "co_alarm",
            "Carbon monoxide alarm",
            setup_row.get("co_alarm") is True,
            str(setup_row.get("co_tested_on") or ""),
            CO_DAYS,
            current,
            missing_text="Install a carbon monoxide alarm where people sleep and record the test date.",
        )
    )
    items.append(
        _check_item(
            "extinguisher",
            "Fire extinguisher",
            setup_row.get("extinguisher") is True,
            str(setup_row.get("extinguisher_checked_on") or ""),
            EXTINGUISHER_DAYS,
            current,
            missing_text="Keep an accessible fire extinguisher and record its check date.",
        )
    )
    items.append(
        _check_item(
            "drill",
            "Home fire drill",
            bool(str(setup_row.get("drill_on") or "")),
            str(setup_row.get("drill_on") or ""),
            DRILL_DAYS,
            current,
            missing_text="Practice a home fire drill and record the date.",
        )
    )
    if setup_row.get("two_ways_out") is True:
        items.append({"key": "two_ways_out", "label": "Two ways out", "status": "READY", "detail": "Two ways out recorded.", "stop": [], "caution": []})
    else:
        message = "Plan two ways out of every room and keep both clear."
        items.append({"key": "two_ways_out", "label": "Two ways out", "status": "NOT_READY", "detail": message, "stop": [message], "caution": []})
    if str(setup_row.get("meeting_place") or "").strip():
        items.append({"key": "meeting_place", "label": "Meeting place", "status": "READY", "detail": "Meeting place: " + str(setup_row.get("meeting_place")), "stop": [], "caution": []})
    else:
        message = "Pick a safe meeting place outside and record it."
        items.append({"key": "meeting_place", "label": "Meeting place", "status": "NOT_READY", "detail": message, "stop": [message], "caution": []})
    stop: List[str] = []
    cautions: List[str] = []
    for item in items:
        stop.extend(item["stop"])
        cautions.extend(item["caution"])
    verdict = "NOT_READY" if stop else ("CAUTION" if cautions else "READY")
    headlines = {
        "READY": "Recorded self-check items are current. Keep practicing and recheck on time.",
        "CAUTION": "One or more self-check items are due soon. Fix them before they become overdue.",
        "NOT_READY": "One or more fire-readiness items are missing or overdue. Fix them before relying on this plan.",
    }
    card = safety_cards.get_card("fire_evacuation")
    return {
        "schema": SCHEMA,
        "verdict": verdict,
        "headline": headlines[verdict],
        "checked_on": current.isoformat(),
        "items": items,
        "stop_reasons": stop,
        "cautions": cautions,
        "setup": dict(setup_row),
        "history_count": len(state.get("history") if isinstance(state.get("history"), list) else []),
        "safety": card,
        "sources": list(card["sources"]),
        "note": "Self-check record only. OffGrid does not test alarms, inspect extinguishers, call emergency services, or fight fires. If there is smoke or fire, get out, stay out, and call your local emergency number. No network and no automatic deletion.",
    }


def checklist() -> Dict[str, Any]:
    card = safety_cards.get_card("fire_evacuation")
    items = [
        "Install smoke alarms on every level and test them at least every 6 months.",
        "Install a carbon monoxide alarm near sleeping areas and test it twice a year.",
        "Keep a fire extinguisher where you can reach it and check it every 12 months.",
        "Plan two ways out of every room and keep both ways clear.",
        "Pick a safe meeting place outside and practice a drill twice a year.",
        "Keep heaters and cooking area clear of things that burn.",
        "If there is smoke or fire, get out, stay out, and call your local emergency number. Never go back inside for things.",
    ]
    return {
        "schema": SCHEMA,
        "items": items,
        "safety": card,
        "sources": list(card["sources"]),
        "note": "General home fire-readiness checklist. Follow local fire rules and the maker's instructions for alarms and extinguishers. OffGrid does not test equipment or fight fires.",
    }


def format_status(report: Dict[str, Any]) -> List[str]:
    lines = [
        f"Fire-Ready Checklist: {report['verdict']}",
        "  " + report["headline"],
        f"  Checked on: {report['checked_on']}  |  Saved self-check records: {report['history_count']}",
    ]
    for item in report["items"]:
        lines.append(f"  - [{item['status']}] {item['label']}: {item['detail']}")
    if report["stop_reasons"]:
        lines.append("Stop and fix:")
        lines.extend("  - " + text for text in report["stop_reasons"])
    if report["cautions"]:
        lines.append("Due soon:")
        lines.extend("  - " + text for text in report["cautions"])
    lines.extend(safety_cards.format_card(report["safety"]))
    lines.append("Note: " + report["note"])
    return lines


def format_checklist(report: Dict[str, Any]) -> List[str]:
    lines = ["Fire-Ready Checklist: general steps"]
    lines.extend(f"  {index}. {item}" for index, item in enumerate(report["items"], 1))
    lines.extend(safety_cards.format_card(report["safety"]))
    lines.append("Note: " + report["note"])
    return lines
