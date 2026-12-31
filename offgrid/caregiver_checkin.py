"""Caregiver Check-In: local check-in plan and log with revocable consent.

The plan needs explicit consent before saving a person's name, contact method,
or check-in notes. Revoking consent hides details and blocks new logs while
keeping saved records. The tool sends nothing and is not an emergency service
or medical device.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from . import round4_common as common
from . import safety_cards

FILENAME = "caregiver_checkin.json"
SCHEMA = "offgrid.caregiver-checkin/1"
STATUSES = ("ok", "needs_help", "no_answer")

CaregiverError = common.Round4Error


def _empty() -> Dict[str, Any]:
    return {
        "schema": SCHEMA,
        "enabled": False,
        "consent_at": "",
        "revoked_at": "",
        "plan": {"name": "", "interval_hours": 24, "window_hours": 2},
        "contact": {"name": "", "method": ""},
        "checkins": [],
        "next_checkin": 1,
        "updated_at": "",
    }


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, _empty)


def _require_enabled(state: Dict[str, Any], action: str = "change this check-in plan") -> None:
    if state.get("enabled") is not True:
        raise CaregiverError(
            f"Explicit consent is needed before you can {action}. Run: offgrid caregiver-checkin start \"NAME\" --consent"
        )


def start(
    workspace: Any,
    name: Any,
    *,
    consent: bool = False,
    interval_hours: Any = 24,
    window_hours: Any = 2,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    if not consent:
        raise CaregiverError("Explicit consent is required to save a caregiver check-in plan. Pass --consent.")
    label = common.clean_text(name, 100, "person label", required=True)
    interval = common.as_number(interval_hours, "check-in interval hours", low=1.0, high=168.0)
    window = common.as_number(window_hours, "check-in window hours", low=0.0, high=48.0)
    if window > interval:
        raise CaregiverError("check-in window hours cannot be longer than the check-in interval hours")
    state = _state(workspace)
    stamp = common.now_iso(now)
    state.setdefault("plan", {})
    state["schema"] = SCHEMA
    state["enabled"] = True
    common.record_consent_event(state, enabled=True, moment=now)
    state["plan"].update({"name": label, "interval_hours": interval, "window_hours": window})
    state.setdefault("contact", {"name": "", "method": ""})
    state.setdefault("checkins", [])
    state["updated_at"] = stamp
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Check-in plan enabled for {label}. Check in every {interval:g} hour(s), with a {window:g}-hour window. Details stay local and consent can be revoked at any time.",
        "enabled": True,
        "plan": dict(state["plan"]),
        "consent_at": state["consent_at"],
        "consent_events": list(state.get("consent_events") or []),
        "safety": safety_cards.get_card("family_plan"),
    }


def set_contact(
    workspace: Any,
    name: Any,
    method: Any,
    *,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    state = _state(workspace)
    _require_enabled(state, "set an emergency contact")
    contact_name = common.clean_text(name, 80, "contact name", required=True)
    contact_method = common.clean_text(method, 120, "contact method", required=True)
    state["contact"] = {"name": contact_name, "method": contact_method}
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Saved emergency contact {contact_name}. The contact is local only and is never called or sent by OffGrid.",
        "contact": dict(state["contact"]),
        "safety": safety_cards.get_card("family_plan"),
    }


def log_checkin(
    workspace: Any,
    status: Any,
    *,
    note: Any = "",
    at: Any = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    state = _state(workspace)
    _require_enabled(state, "record a check-in")
    key = str(status or "").strip().lower()
    if key not in STATUSES:
        raise CaregiverError("check-in status must be one of: " + ", ".join(STATUSES))
    moment = common.parse_datetime(at, "check-in time") if at not in (None, "") else (now or datetime.now(timezone.utc))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    if moment > current + timedelta(minutes=1):
        raise CaregiverError("check-in time cannot be in the future")
    row = {
        "id": f"checkin-{int(state.get('next_checkin', 1))}",
        "status": key,
        "note": common.clean_text(note, 400, "note"),
        "at": moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    state["next_checkin"] = int(state.get("next_checkin", 1)) + 1
    state.setdefault("checkins", []).append(row)
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    message = f"Recorded check-in {row['id']}: {key}."
    if key == "needs_help":
        message += " If someone may be in danger, call your local emergency number now. OffGrid sent nothing."
    elif key == "no_answer":
        message += " Try the emergency contact or visit if it is safe. If someone may be in danger, call your local emergency number."
    report = status_report(workspace, now=now)
    return {"message": message, "checkin": row, "next_due_at": report.get("next_due_at"), "safety": report["safety"]}


def revoke(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    state["enabled"] = False
    common.record_consent_event(state, enabled=False, moment=now)
    state["updated_at"] = state["revoked_at"]
    common.save_state(workspace, FILENAME, state)
    return {
        "message": "Consent revoked. Check-in details are hidden and new check-ins are blocked. Saved records stay on this device until you enable the plan again with --consent.",
        "enabled": False,
        "revoked_at": state["revoked_at"],
        "consent_events": list(state.get("consent_events") or []),
        "safety": safety_cards.get_card("family_plan"),
    }


def _valid_checkins(state: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = state.get("checkins") if isinstance(state.get("checkins"), list) else []
    valid = [dict(row) for row in rows if isinstance(row, dict)]
    valid.sort(key=lambda row: str(row.get("at") or ""))
    return valid


def status_report(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    enabled = state.get("enabled") is True
    card = safety_cards.get_card("family_plan")
    plan = state.get("plan") if isinstance(state.get("plan"), dict) else {}
    contact = state.get("contact") if isinstance(state.get("contact"), dict) else {}
    checkins = _valid_checkins(state)
    if not enabled:
        return {
            "schema": SCHEMA,
            "enabled": False,
            "redacted": True,
            "state": "REVOKED",
            "headline": "Caregiver check-in plan is disabled or revoked.",
            "name": "",
            "interval_hours": None,
            "window_hours": None,
            "contact": {"name": "", "method": ""},
            "last_checkin": None,
            "next_due_at": "",
            "recent_checkins": [],
            "checkin_count": None,
            "consent_at": state.get("consent_at", ""),
            "revoked_at": state.get("revoked_at", ""),
            "consent_events": list(state.get("consent_events") or []),
            "safety": card,
            "sources": list(card["sources"]),
            "note": "Consent is revoked. Check-in details are hidden; saved records stay on this device until you enable the plan again with --consent. Nothing is uploaded or sent.",
            "checked_at": common.now_iso(now),
        }
    interval = common.stored_number(plan.get("interval_hours")) or 24.0
    window = common.stored_number(plan.get("window_hours")) or 0.0
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    name = str(plan.get("name") or "")
    stop: List[str] = []
    if not name:
        stop.append("Record the person label with --consent.")
    if not str(contact.get("name") or "").strip() or not str(contact.get("method") or "").strip():
        stop.append("Set an emergency contact with: offgrid caregiver-checkin contact NAME METHOD")
    last = checkins[-1] if checkins else None
    last_at: Optional[datetime] = None
    if last is not None:
        try:
            last_at = common.parse_datetime(last.get("at"), "last check-in time")
            if last_at > current + timedelta(minutes=1):
                stop.append("The last check-in time is in the future. Record the real check-in time.")
        except common.Round4Error:
            stop.append("The last check-in time is not valid. Record the real check-in time again.")
            last_at = None
    if last is None:
        state_name = "DUE"
        headline = "No check-in recorded yet. Record the first check-in when you make contact."
        next_due = ""
    elif str(last.get("status")) == "needs_help":
        state_name = "NEEDS_HELP"
        headline = "The last check-in said help is needed. Call your local emergency number if someone may be in danger."
        next_due = ""
        stop.append("The last check-in said help is needed. Follow up now and call your local emergency number if needed.")
    elif str(last.get("status")) == "no_answer":
        state_name = "NO_ANSWER"
        headline = "There was no answer at the last check. Try the emergency contact or visit if safe."
        next_due = ""
        stop.append("The last check-in had no answer. Follow up with the emergency contact or local emergency number if needed.")
    else:
        if last_at is None:
            state_name = "DUE"
            headline = "The last check-in time is not valid. Record it again."
            next_due = ""
        else:
            due = last_at + timedelta(hours=interval)
            next_due = due.strftime("%Y-%m-%dT%H:%M:%SZ")
            if current > due + timedelta(hours=window):
                state_name = "OVERDUE"
                headline = "A check-in is overdue. Try the person and the emergency contact now."
                stop.append(f"Check-in is overdue since {next_due} plus the {window:g}-hour window.")
            elif current >= due:
                state_name = "DUE"
                headline = "A check-in is due now."
            else:
                state_name = "OK"
                headline = "Check-in plan is on track."
    return {
        "schema": SCHEMA,
        "enabled": True,
        "redacted": False,
        "state": state_name,
        "headline": headline,
        "name": name,
        "interval_hours": interval,
        "window_hours": window,
        "contact": {"name": str(contact.get("name") or ""), "method": str(contact.get("method") or "")},
        "last_checkin": last,
        "next_due_at": next_due,
        "recent_checkins": checkins[-5:],
        "checkin_count": len(checkins),
        "stop_reasons": stop,
        "consent_at": state.get("consent_at", ""),
        "revoked_at": "",
        "consent_events": list(state.get("consent_events") or []),
        "safety": card,
        "sources": list(card["sources"]),
        "note": "Local private check-in notes only. OffGrid does not call, text, track location, or monitor a person. For danger or a medical emergency, call your local emergency number.",
        "checked_at": common.now_iso(now),
    }


def current(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    if state.get("enabled") is not True:
        raise CaregiverError("The check-in plan is disabled or revoked. Enable it with --consent before viewing or printing details.")
    return state


def format_status(report: Dict[str, Any]) -> List[str]:
    lines = [f"Caregiver Check-In: {report['state']}", "  " + report["headline"]]
    if report.get("enabled"):
        lines.append(f"  Person: {report.get('name') or 'not set'}  |  Check every {report.get('interval_hours')} hour(s), window {report.get('window_hours')} hour(s)")
        contact = report.get("contact") or {}
        lines.append(f"  Emergency contact: {contact.get('name') or 'not set'} - {contact.get('method') or 'not set'}")
        if report.get("last_checkin"):
            last = report["last_checkin"]
            lines.append(f"  Last check-in: {last.get('at')} {last.get('status')}" + (f" - {last.get('note')}" if last.get("note") else ""))
        if report.get("next_due_at"):
            lines.append(f"  Next due: {report['next_due_at']}")
    for item in report.get("stop_reasons") or []:
        lines.append("  Stop and fix: " + item)
    lines.extend(safety_cards.format_card(report["safety"]))
    lines.append("Note: " + report["note"])
    return lines


def format_plan(state: Dict[str, Any]) -> List[str]:
    plan = state.get("plan") if isinstance(state.get("plan"), dict) else {}
    contact = state.get("contact") if isinstance(state.get("contact"), dict) else {}
    lines = [
        f"Caregiver check-in plan for {plan.get('name') or 'the person'}",
        f"  Check in every {plan.get('interval_hours')} hour(s), with a {plan.get('window_hours')} hour window.",
        f"  Emergency contact: {contact.get('name') or 'not set'} - {contact.get('method') or 'not set'}",
        "Check-ins:",
    ]
    checkins = _valid_checkins(state)
    if not checkins:
        lines.append("  - none recorded")
    for row in checkins[-10:]:
        lines.append(f"  - {row.get('at')} {row.get('status')}" + (f": {row.get('note')}" if row.get("note") else ""))
    lines.extend(safety_cards.format_card(safety_cards.get_card("family_plan")))
    lines.append("Privacy: local private notes only. Do not post this plan online. Nothing is sent.")
    return lines


def write_card(workspace: Any, output: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    report = status_report(workspace, now=now)
    if report.get("redacted"):
        raise CaregiverError("The check-in plan is disabled or revoked. Enable it with --consent before printing a card.")
    state = current(workspace)
    plan = state.get("plan") if isinstance(state.get("plan"), dict) else {}
    contact = state.get("contact") if isinstance(state.get("contact"), dict) else {}
    lines = [
        f"# Caregiver check-in card - {plan.get('name') or 'Person'}",
        "",
        "Keep a copy where a helper can see the schedule and contacts. Local private notes only; do not post online.",
        "",
        f"- Check in every {plan.get('interval_hours')} hour(s), with a {plan.get('window_hours')} hour window.",
        f"- Emergency contact: {contact.get('name') or 'not set'} - {contact.get('method') or 'not set'}",
        "- If there is no answer, try the emergency contact, then visit if it is safe.",
        "- For danger or a medical emergency, call your local emergency number.",
        "- Record each check-in: ok, needs_help, or no_answer.",
        "",
        "Check-in log:",
    ]
    checkins = _valid_checkins(state)
    if not checkins:
        lines.append("- none recorded")
    for row in checkins[-10:]:
        lines.append(f"- {row.get('at')} {row.get('status')}" + (f": {row.get('note')}" if row.get("note") else ""))
    card = report["safety"]
    lines.extend(["", card["stop_line"], "", "Sources (checked by OffGrid; pages are not fetched at runtime):"])
    lines.extend(f"- {source['authority']}: {source['title']} - {source['url']}" for source in report["sources"])
    lines.append("")
    path = common.write_new_text(output, "\n".join(lines), "check-in card")
    return {
        "message": f"Check-in card written to {path}. It was not uploaded or sent anywhere.",
        "output": str(path),
        "safety": card,
        "note": report["note"],
    }
