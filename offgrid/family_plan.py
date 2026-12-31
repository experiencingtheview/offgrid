"""Household emergency communication and reunification plan.

The plan is local and private. It needs explicit consent before saving contacts
and meeting places, blocks printed cards after revocation, and keeps saved
records when consent is revoked. It never sends messages or uploads anything.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import round16_common as common
from . import safety_cards

FILENAME = "family_plan.json"
SCHEMA = "offgrid.family-plan/1"
STEPS = [
    "Pick one out-of-area contact everyone can call or text if local lines are busy.",
    "Agree on a familiar meeting place near home and another outside your neighborhood.",
    "Write down how each person will check in and who they will contact.",
    "Keep a paper copy in a backpack, wallet, or emergency kit. Text first; phone lines may be busy.",
    "Practice the plan together each season and update it when contacts or schools change.",
]


FamilyPlanError = common.Round16Error


def _empty() -> Dict[str, Any]:
    return {
        "schema": SCHEMA,
        "enabled": False,
        "consent_at": "",
        "revoked_at": "",
        "household_name": "",
        "members": [],
        "next_member": 1,
        "out_of_area": {"name": "", "contact": ""},
        "meeting_places": {"near_home": "", "outside_neighborhood": ""},
        "checkin_plan": "",
        "updated_at": "",
    }


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, _empty)


def _require_enabled(state: Dict[str, Any], action: str = "change this plan") -> None:
    if state.get("enabled") is not True:
        raise FamilyPlanError(f"Explicit consent is needed to enable the plan before you can {action}. Run: offgrid family-plan start \"HOUSEHOLD NAME\" --consent")


def start(workspace: Any, household_name: Any, *, consent: bool = False, now: Optional[datetime] = None) -> Dict[str, Any]:
    if not consent:
        raise FamilyPlanError("Explicit consent is required to save a household emergency plan. Pass --consent.")
    name = common.clean_text(household_name, 100, "household name", required=True)
    state = _state(workspace)
    stamp = common.now_iso(now)
    state.update(
        {
            "schema": SCHEMA,
            "enabled": True,
            "household_name": name,
            "consent_at": state.get("consent_at") or stamp,
            "revoked_at": "",
            "updated_at": stamp,
        }
    )
    state.setdefault("members", [])
    state.setdefault("out_of_area", {"name": "", "contact": ""})
    state.setdefault("meeting_places", {"near_home": "", "outside_neighborhood": ""})
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Household emergency plan enabled for {name}. Contacts stay local and private; consent can be revoked at any time.",
        "enabled": True,
        "household_name": name,
        "consent_at": state["consent_at"],
        "safety": safety_cards.get_card("family_plan"),
    }


def add_member(
    workspace: Any,
    name: Any,
    contact: Any,
    *,
    role: Any = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    state = _state(workspace)
    _require_enabled(state, "add a household member")
    member_name = common.clean_text(name, 80, "member name", required=True)
    contact_text = common.clean_text(contact, 120, "contact method", required=True)
    role_text = common.clean_text(role, 60, "role")
    members = state.setdefault("members", [])
    member = None
    for row in members:
        if not isinstance(row, dict):
            raise FamilyPlanError("Saved household member records are malformed. Fix or restore the local state file before adding members.")
        if str(row.get("name", "")).strip().lower() == member_name.lower():
            row["contact"] = contact_text
            row["role"] = role_text
            member = row
            break
    if member is None:
        member = {
            "id": f"member-{int(state.get('next_member', 1))}",
            "name": member_name,
            "contact": contact_text,
            "role": role_text,
        }
        state["next_member"] = int(state.get("next_member", 1)) + 1
        members.append(member)
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {"message": f"Saved household member {member['name']} ({member['id']}).", "member": member}


def set_out_of_area(
    workspace: Any,
    name: Any,
    contact: Any,
    *,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    state = _state(workspace)
    _require_enabled(state, "set the out-of-area contact")
    contact_name = common.clean_text(name, 80, "contact name", required=True)
    contact_text = common.clean_text(contact, 120, "contact method", required=True)
    state["out_of_area"] = {"name": contact_name, "contact": contact_text}
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {"message": f"Saved out-of-area contact {contact_name}.", "out_of_area": state["out_of_area"]}


def set_meeting_places(
    workspace: Any,
    *,
    near_home: Any = "",
    outside_neighborhood: Any = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    state = _state(workspace)
    _require_enabled(state, "set meeting places")
    places = dict(state.get("meeting_places") or {})
    near = common.clean_text(near_home, 160, "near-home meeting place")
    away = common.clean_text(outside_neighborhood, 160, "outside-neighborhood meeting place")
    if near:
        places["near_home"] = near
    if away:
        places["outside_neighborhood"] = away
    if not places.get("near_home") and not places.get("outside_neighborhood"):
        raise FamilyPlanError("Give at least one meeting place: --near-home or --outside-neighborhood")
    state["meeting_places"] = {"near_home": places.get("near_home", ""), "outside_neighborhood": places.get("outside_neighborhood", "")}
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {"message": "Saved meeting places.", "meeting_places": dict(state["meeting_places"])}


def set_checkin(workspace: Any, plan: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    _require_enabled(state, "set the check-in plan")
    text = common.clean_long_text(plan, 500, "check-in plan", required=True)
    state["checkin_plan"] = text
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {"message": "Saved the household check-in plan.", "checkin_plan": text}


def revoke(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    state["enabled"] = False
    state["revoked_at"] = common.now_iso(now)
    state["updated_at"] = state["revoked_at"]
    common.save_state(workspace, FILENAME, state)
    return {
        "message": "Consent revoked. Saved household records are kept, and viewing or printing the plan is blocked until you enable it again with --consent.",
        "enabled": False,
        "revoked_at": state["revoked_at"],
    }


def _valid_members(state: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = state.get("members") if isinstance(state.get("members"), list) else []
    valid: List[Dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        if not str(row.get("name") or "").strip():
            continue
        if not str(row.get("contact") or "").strip():
            continue
        valid.append(row)
    return valid


def _missing(state: Dict[str, Any]) -> List[str]:
    if state.get("enabled") is not True:
        return ["Enable the plan with explicit consent: offgrid family-plan start \"HOUSEHOLD NAME\" --consent"]
    missing: List[str] = []
    if not str(state.get("household_name") or "").strip():
        missing.append("Add a household name.")
    members = _valid_members(state)
    if len(members) < 2:
        missing.append("Add at least two household members with a contact method.")
    out = state.get("out_of_area") if isinstance(state.get("out_of_area"), dict) else {}
    if not str(out.get("name") or "").strip() or not str(out.get("contact") or "").strip():
        missing.append("Set an out-of-area contact with a name and contact method.")
    places = state.get("meeting_places") if isinstance(state.get("meeting_places"), dict) else {}
    if not str(places.get("near_home") or "").strip():
        missing.append("Set a meeting place near home.")
    if not str(places.get("outside_neighborhood") or "").strip():
        missing.append("Set a meeting place outside your neighborhood.")
    if not str(state.get("checkin_plan") or "").strip():
        missing.append("Write a simple check-in plan.")
    return missing


def status(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    missing = _missing(state)
    enabled = state.get("enabled") is True
    ready = enabled and not missing
    card = safety_cards.get_card("family_plan")
    if enabled:
        members = _valid_members(state)
        out = state.get("out_of_area") if isinstance(state.get("out_of_area"), dict) else {}
        places = state.get("meeting_places") if isinstance(state.get("meeting_places"), dict) else {}
        household_name = str(state.get("household_name") or "")
        member_count: Optional[int] = len(members)
        out_of_area_name = str(out.get("name") or "")
        meeting_places = {
            "near_home": str(places.get("near_home") or ""),
            "outside_neighborhood": str(places.get("outside_neighborhood") or ""),
        }
        checkin_plan = str(state.get("checkin_plan") or "")
        note = "Local private notes only. Contacts are not uploaded, sent, or shared. Text first in an emergency; phone lines may be busy."
    else:
        household_name = ""
        member_count = None
        out_of_area_name = ""
        meeting_places = {"near_home": "", "outside_neighborhood": ""}
        checkin_plan = ""
        note = "Consent is revoked. Plan details are hidden; saved records stay on this device until you enable the plan again with --consent. Nothing is uploaded or sent."
    return {
        "schema": SCHEMA,
        "enabled": enabled,
        "redacted": not enabled,
        "readiness": "ready" if ready else "not_ready",
        "headline": "Household emergency plan is ready." if ready else ("Household emergency plan is not ready yet." if enabled else "Household emergency plan is disabled or revoked."),
        "household_name": household_name,
        "member_count": member_count,
        "out_of_area_name": out_of_area_name,
        "meeting_places": meeting_places,
        "checkin_plan": checkin_plan,
        "missing_steps": missing,
        "steps": list(STEPS),
        "consent_at": state.get("consent_at", ""),
        "revoked_at": state.get("revoked_at", ""),
        "safety": card,
        "sources": list(card["sources"]),
        "note": note,
        "checked_at": common.now_iso(now),
    }


def format_status(report: Dict[str, Any]) -> List[str]:
    lines = [report["headline"]]
    if report.get("enabled"):
        lines.append(f"  Household: {report.get('household_name') or 'not set'}  |  Members: {report.get('member_count', 0)}")
        lines.append(f"  Out-of-area contact: {report.get('out_of_area_name') or 'not set'}")
    for step in report.get("missing_steps") or []:
        lines.append(f"  Open step: {step}")
    lines.append("Plan reminders:")
    lines.extend("  - " + step for step in report.get("steps") or [])
    lines.extend(safety_cards.format_card(report["safety"]))
    lines.append("Note: " + report["note"])
    return lines


def current(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    if state.get("enabled") is not True:
        raise FamilyPlanError("The household plan is disabled or revoked. Enable it with --consent before viewing or printing the plan.")
    return state


def format_plan(state: Dict[str, Any]) -> List[str]:
    lines = [f"Household emergency plan for {state.get('household_name') or 'the household'}", "Household members:"]
    members = _valid_members(state)
    if not members:
        lines.append("  - none recorded")
    for row in members:
        extra = f" ({row['role']})" if row.get("role") else ""
        lines.append(f"  - {row['name']}{extra}: {row['contact']}")
    out = state.get("out_of_area") if isinstance(state.get("out_of_area"), dict) else {}
    lines.append(f"Out-of-area contact: {out.get('name') or 'not set'} - {out.get('contact') or 'not set'}")
    places = state.get("meeting_places") if isinstance(state.get("meeting_places"), dict) else {}
    lines.append(f"Meeting place near home: {places.get('near_home') or 'not set'}")
    lines.append(f"Meeting place outside the neighborhood: {places.get('outside_neighborhood') or 'not set'}")
    lines.append(f"Check-in plan: {state.get('checkin_plan') or 'not set'}")
    lines.append("Privacy: local private notes only. Do not post this plan online.")
    return lines


def build_card(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    report = status(workspace, now=now)
    if report.get("readiness") != "ready":
        raise FamilyPlanError("Finish the plan before printing a card: " + "; ".join(report.get("missing_steps") or []))
    state = current(workspace)
    out = state.get("out_of_area") if isinstance(state.get("out_of_area"), dict) else {}
    places = state.get("meeting_places") if isinstance(state.get("meeting_places"), dict) else {}
    lines = [
        f"# Emergency communication plan - {state.get('household_name') or 'Household'}",
        "",
        "Keep a copy in a wallet, backpack, or emergency kit. Local private notes only; do not post online.",
        "",
        "## If we are separated",
        "- Get to a safe place first. Call your local emergency number if anyone is hurt or in danger.",
        "- Text first, don't talk, so phone lines stay open for emergency workers.",
        f"- Contact our out-of-area person: {out.get('name', '')} - {out.get('contact', '')}",
        f"- Meet near home at: {places.get('near_home', '')}",
        f"- Meet outside the neighborhood at: {places.get('outside_neighborhood', '')}",
        "",
        "## Household members",
    ]
    for row in _valid_members(state):
        extra = f" ({row['role']})" if row.get("role") else ""
        lines.append(f"- {row['name']}{extra}: {row['contact']}")
    lines.extend(["", "## Check-in plan", state.get("checkin_plan", ""), "", "## Safe steps"])
    lines.extend("- " + step for step in STEPS)
    card = report["safety"]
    lines.extend(["", card["stop_line"], "", "Sources (checked by OffGrid; pages are not fetched at runtime):"])
    lines.extend(f"- {source['authority']}: {source['title']} - {source['url']}" for source in report["sources"])
    lines.append("")
    return {"markdown": "\n".join(lines), "report": report}


def write_card(workspace: Any, output: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    target = common.clean_text(output, 500, "output path", required=True)
    path = Path(target).expanduser()
    if path.exists() or path.is_symlink():
        raise FamilyPlanError(f"refusing to overwrite existing file: {path}")
    card = build_card(workspace, now=now)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(card["markdown"], encoding="utf-8")
    except OSError as exc:
        raise FamilyPlanError(f"could not write the household plan card: {exc}") from None
    return {
        "message": f"Household emergency plan card written to {path}. It was not uploaded or sent anywhere.",
        "output": str(path),
        "readiness": card["report"]["readiness"],
        "safety": card["report"]["safety"],
    }
