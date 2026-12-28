"""Quiet Guardian: quiet-hours noise notes and calm boundary scripts.

The plan needs explicit consent before saving quiet hours, a location label, or
noise notes. It records no audio or camera data, sends nothing, and never tells
you to confront a neighbor. Revoking consent hides details and blocks new
notes while keeping saved records.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from . import round4_common as common
from . import safety_cards

FILENAME = "quiet_guardian.json"
SCHEMA = "offgrid.quiet-guardian/1"
LEVELS = ("low", "medium", "high")

QuietError = common.Round4Error


def _empty() -> Dict[str, Any]:
    return {
        "schema": SCHEMA,
        "enabled": False,
        "consent_at": "",
        "revoked_at": "",
        "plan": {"quiet_start": "22:00", "quiet_end": "07:00", "label": ""},
        "logs": [],
        "next_log": 1,
        "updated_at": "",
    }


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, _empty)


def parse_clock(value: Any, field: str = "time") -> int:
    text = str(value or "").strip()
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", text):
        raise QuietError(f"{field} must look like HH:MM in 24-hour time, for example 22:00")
    hours, minutes = text.split(":")
    return int(hours) * 60 + int(minutes)


def _require_enabled(state: Dict[str, Any], action: str = "change the quiet-hours plan") -> None:
    if state.get("enabled") is not True:
        raise QuietError(
            f"Explicit consent is needed before you can {action}. Run: offgrid quiet-guardian start --quiet-start 22:00 --quiet-end 07:00 --consent"
        )


def start(
    workspace: Any,
    *,
    quiet_start: Any = "22:00",
    quiet_end: Any = "07:00",
    label: Any = "",
    consent: bool = False,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    if not consent:
        raise QuietError("Explicit consent is required to save a quiet-hours plan and local noise notes. Pass --consent.")
    start_min = parse_clock(quiet_start, "quiet start")
    end_min = parse_clock(quiet_end, "quiet end")
    if start_min == end_min:
        raise QuietError("quiet start and quiet end cannot be the same time")
    place = common.clean_text(label, 100, "place label") or "Home"
    state = _state(workspace)
    stamp = common.now_iso(now)
    state["enabled"] = True
    common.record_consent_event(state, enabled=True, moment=now)
    state["plan"] = {
        "quiet_start": str(quiet_start).strip(),
        "quiet_end": str(quiet_end).strip(),
        "label": place,
    }
    state.setdefault("logs", [])
    state["updated_at"] = stamp
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Quiet-hours plan enabled for {place}: {state['plan']['quiet_start']} to {state['plan']['quiet_end']}. No audio is recorded. Details stay local and consent can be revoked at any time.",
        "enabled": True,
        "plan": dict(state["plan"]),
        "consent_at": state["consent_at"],
        "consent_events": list(state.get("consent_events") or []),
        "safety": safety_cards.get_card("community_watch"),
    }


def log_noise(
    workspace: Any,
    *,
    level: Any = "medium",
    what: Any = "",
    at: Any = "",
    notes: Any = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    state = _state(workspace)
    _require_enabled(state, "record noise notes")
    level_key = str(level or "medium").strip().lower()
    if level_key not in LEVELS:
        raise QuietError("noise level must be one of: " + ", ".join(LEVELS))
    description = common.clean_text(what, 200, "what you heard", required=True)
    moment = common.parse_datetime(at, "noise time") if at not in (None, "") else (now or datetime.now(timezone.utc))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    if moment > current + timedelta(minutes=1):
        raise QuietError("noise time cannot be in the future")
    row = {
        "id": f"noise-{int(state.get('next_log', 1))}",
        "level": level_key,
        "what": description,
        "notes": common.clean_text(notes, 400, "notes"),
        "at": moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    state["next_log"] = int(state.get("next_log", 1)) + 1
    state.setdefault("logs", []).append(row)
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    message = f"Recorded noise note {row['id']}: {level_key} - {description}. No audio was recorded and nothing was sent."
    if level_key == "high":
        message += " If you feel unsafe or someone is in danger, call your local emergency number. Do not confront anyone."
    return {
        "message": message,
        "log": row,
        "safety": safety_cards.get_card("community_watch"),
    }


def revoke(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    state["enabled"] = False
    common.record_consent_event(state, enabled=False, moment=now)
    state["updated_at"] = state["revoked_at"]
    common.save_state(workspace, FILENAME, state)
    return {
        "message": "Consent revoked. Quiet-hours details are hidden and new noise notes are blocked. Saved notes stay on this device until you enable the plan again with --consent.",
        "enabled": False,
        "revoked_at": state["revoked_at"],
        "consent_events": list(state.get("consent_events") or []),
        "safety": safety_cards.get_card("community_watch"),
    }


def _in_quiet(minutes: int, start_min: int, end_min: int) -> bool:
    if start_min < end_min:
        return start_min <= minutes < end_min
    return minutes >= start_min or minutes < end_min


def _valid_logs(state: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = state.get("logs") if isinstance(state.get("logs"), list) else []
    return [dict(row) for row in rows if isinstance(row, dict)]


def _script_text(plan: Dict[str, Any]) -> Dict[str, Any]:
    label = str(plan.get("label") or "my home")
    start = str(plan.get("quiet_start") or "22:00")
    end = str(plan.get("quiet_end") or "07:00")
    calm = (
        f"Hi, this is your neighbor at {label}. Quiet hours here are {start} to {end}. "
        "Could you please keep the noise down during those hours tonight? Thank you."
    )
    written = (
        f"Hello neighbor, a friendly reminder that quiet hours at {label} are {start} to {end}. "
        "Please keep noise low during that time. Thank you."
    )
    ladder = [
        "Keep a short note of the time, sound level, and what you heard. Do not record people or start a confrontation.",
        "If it is safe and you feel calm, use the calm reminder once. Keep your distance and do not block a doorway.",
        "If noise repeats, contact your landlord, park office, building manager, or local authority and ask what steps they recommend.",
        "If someone threatens you, you feel unsafe, or there is danger, leave the area if you can and call your local emergency number.",
        "Do not touch another person's property, enter their home, or use threats. Keep this log as your own private record.",
    ]
    return {"calm_reminder": calm, "written_note": written, "escalation_ladder": ladder}


def status_report(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    enabled = state.get("enabled") is True
    card = safety_cards.get_card("community_watch")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    plan = state.get("plan") if isinstance(state.get("plan"), dict) else {}
    logs = _valid_logs(state)
    if not enabled:
        return {
            "schema": SCHEMA,
            "enabled": False,
            "redacted": True,
            "state": "REVOKED",
            "headline": "Quiet Guardian is disabled or revoked.",
            "label": "",
            "quiet_start": "",
            "quiet_end": "",
            "in_quiet_hours": None,
            "recent_count": None,
            "high_count": None,
            "recommendation": "REVOKED",
            "next_step": "Enable the plan with --consent to view details or add notes.",
            "recent_logs": [],
            "log_count": None,
            "checked_at": common.now_iso(now),
            "consent_events": list(state.get("consent_events") or []),
            "safety": card,
            "sources": list(card["sources"]),
            "note": "Consent is revoked. Quiet-hours details are hidden; saved notes stay on this device until you enable the plan again with --consent. Nothing is uploaded or sent.",
        }
    quiet_start = str(plan.get("quiet_start") or "22:00")
    quiet_end = str(plan.get("quiet_end") or "07:00")
    start_min = parse_clock(quiet_start, "quiet start")
    end_min = parse_clock(quiet_end, "quiet end")
    in_quiet = _in_quiet(current.hour * 60 + current.minute, start_min, end_min)
    cutoff = current - timedelta(days=7)
    recent: List[Dict[str, Any]] = []
    bad_times = 0
    for row in logs:
        try:
            moment = common.parse_datetime(row.get("at"), "noise time")
        except common.Round4Error:
            bad_times += 1
            continue
        if moment >= cutoff and moment <= current + timedelta(minutes=1):
            recent.append({**row, "at": moment.strftime("%Y-%m-%dT%H:%M:%SZ")})
    recent.sort(key=lambda row: str(row.get("at") or ""))
    high_count = sum(1 for row in recent if str(row.get("level")) == "high")
    if not recent:
        recommendation = "KEEP_LOG"
        next_step = "No noise notes in the last 7 days. Keep the quiet-hours plan handy."
    elif high_count > 0 or len(recent) >= 3:
        recommendation = "ESCALATE"
        next_step = "Keep the log and contact your landlord, park office, or local authority. Do not confront anyone; call your local emergency number if you feel unsafe."
    else:
        recommendation = "CALM_SCRIPT"
        next_step = "If it is safe and you feel calm, use the calm reminder script once. Do not confront anyone."
    cautions: List[str] = []
    if bad_times:
        cautions.append(f"{bad_times} stored noise note(s) have an invalid time and were left out of the 7-day count. The notes are kept.")
    checked_at = common.now_iso(current)
    return {
        "schema": SCHEMA,
        "enabled": True,
        "redacted": False,
        "state": "QUIET_HOURS" if in_quiet else "OUTSIDE_QUIET_HOURS",
        "headline": "It is currently inside the quiet-hours window." if in_quiet else "It is currently outside the quiet-hours window.",
        "label": str(plan.get("label") or ""),
        "quiet_start": quiet_start,
        "quiet_end": quiet_end,
        "in_quiet_hours": in_quiet,
        "recent_count": len(recent),
        "high_count": high_count,
        "recommendation": recommendation,
        "next_step": next_step,
        "recent_logs": recent[-5:],
        "log_count": len(logs),
        "cautions": cautions,
        "time_note": "Quiet hours are compared with the timestamp you give (UTC by default). OffGrid does not read your time zone.",
        "checked_at": checked_at,
        "consent_at": state.get("consent_at", ""),
        "revoked_at": "",
        "consent_events": list(state.get("consent_events") or []),
        "safety": card,
        "sources": list(card["sources"]),
        "note": "Local private notes only. OffGrid records no audio or video, sends nothing, and does not contact anyone. For danger or an emergency, call your local emergency number. No automatic deletion.",
    }


def script(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    _require_enabled(state, "view the calm script")
    plan = state.get("plan") if isinstance(state.get("plan"), dict) else {}
    parts = _script_text(plan)
    card = safety_cards.get_card("community_watch")
    return {
        "schema": SCHEMA,
        "label": str(plan.get("label") or ""),
        "quiet_start": str(plan.get("quiet_start") or ""),
        "quiet_end": str(plan.get("quiet_end") or ""),
        **parts,
        "safety": card,
        "sources": list(card["sources"]),
        "note": "Scripts are suggestions only. OffGrid sends nothing. Do not confront anyone or record people. Call your local emergency number for danger.",
    }


def format_status(report: Dict[str, Any]) -> List[str]:
    lines = [f"Quiet Guardian: {report['state']}", "  " + report["headline"]]
    if report.get("enabled"):
        lines.append(f"  Place: {report.get('label') or 'Home'}  |  Quiet hours: {report.get('quiet_start')} to {report.get('quiet_end')}")
        lines.append(f"  Last 7 days: {report.get('recent_count')} note(s), {report.get('high_count')} high  |  Recommendation: {report.get('recommendation')}")
        lines.append("  Next: " + str(report.get("next_step")))
        for row in report.get("recent_logs") or []:
            lines.append(f"  - {row.get('at')} [{row.get('level')}] {row.get('what')}" + (f" - {row.get('notes')}" if row.get("notes") else ""))
    for item in report.get("cautions") or []:
        lines.append("  Review: " + item)
    if report.get("time_note"):
        lines.append("  Time note: " + report["time_note"])
    lines.extend(safety_cards.format_card(report["safety"]))
    lines.append("Note: " + report["note"])
    return lines


def format_script(report: Dict[str, Any]) -> List[str]:
    lines = [
        "Quiet Guardian: calm scripts",
        f"  Quiet hours: {report.get('quiet_start')} to {report.get('quiet_end')}",
        "Calm reminder: " + report["calm_reminder"],
        "Written note: " + report["written_note"],
        "Escalation ladder:",
    ]
    lines.extend(f"  {index}. {step}" for index, step in enumerate(report["escalation_ladder"], 1))
    lines.extend(safety_cards.format_card(report["safety"]))
    lines.append("Note: " + report["note"])
    return lines
