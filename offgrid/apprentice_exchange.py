"""Apprentice Exchange: learner-mentor pairing, lesson plans, sign-offs, credit.

Pairing invites are plain text meant to be shared over mesh by the user.
OffGrid sends nothing by itself. Lesson content stays in the Learning Center:
this tool stores topic ids and handout commands, never copies lesson text.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Mapping, Optional, Sequence

from . import safety_cards, teach
from .round6_common import (
    Round6Error,
    as_number,
    clean_text,
    load_state,
    now_iso,
    parse_date,
    save_state,
    slug,
    today,
)

STATE_FILE = "apprentice_exchange.json"
SCHEMA = "offgrid.apprentice-exchange/1"
ROLES = ("learner", "mentor", "both")


class ExchangeError(Round6Error):
    """Apprentice Exchange action failed with a plain reason."""


def _empty_state() -> Dict[str, Any]:
    return {"schema": SCHEMA, "members": {}, "pairings": {}, "credits": [], "updated_at": now_iso()}


def _load(workspace: Any) -> Dict[str, Any]:
    data = load_state(workspace, STATE_FILE, _empty_state)
    return {
        "schema": SCHEMA,
        "members": data.get("members") if isinstance(data.get("members"), dict) else {},
        "pairings": data.get("pairings") if isinstance(data.get("pairings"), dict) else {},
        "credits": data.get("credits") if isinstance(data.get("credits"), list) else [],
        "updated_at": str(data.get("updated_at") or ""),
    }


def _save(workspace: Any, data: Mapping[str, Any]) -> None:
    save_state(workspace, STATE_FILE, {**data, "schema": SCHEMA, "updated_at": now_iso()})


def _skills(value: Any) -> List[str]:
    if isinstance(value, str):
        parts = [part.strip() for part in value.split(",")]
    elif isinstance(value, (list, tuple)):
        parts = [str(part).strip() for part in value]
    else:
        parts = []
    cleaned = []
    for part in parts:
        if part and part.lower() not in [item.lower() for item in cleaned]:
            cleaned.append(clean_text(part, 40, "skill", required=True))
    if not cleaned:
        raise ExchangeError("give at least one skill, separated by commas")
    if len(cleaned) > 12:
        raise ExchangeError("list at most 12 skills")
    return cleaned


def add_member(
    workspace: Any,
    name: Any,
    *,
    role: Any = "both",
    skills: Any = "",
    mesh_id: Any = "",
) -> Dict[str, Any]:
    clean_name = clean_text(name, 40, "member name", required=True)
    role_key = str(role or "both").strip().lower()
    if role_key not in ROLES:
        raise ExchangeError("role must be learner, mentor, or both")
    data = _load(workspace)
    member_id = slug(clean_name, "member id")
    if member_id in data["members"]:
        raise ExchangeError(f"A member with id {member_id!r} already exists. Choose a different name or use that member.")
    member = {
        "id": member_id,
        "name": clean_name,
        "role": role_key,
        "skills": _skills(skills) if str(skills or "").strip() else [],
        "mesh_id": clean_text(mesh_id, 40, "mesh id"),
        "added_at": now_iso(),
    }
    data["members"][member_id] = member
    _save(workspace, data)
    return member


def list_members(workspace: Any) -> List[Dict[str, Any]]:
    return [dict(item) for item in _load(workspace)["members"].values()]


def _member(data: Mapping[str, Any], member_id: Any, label: str = "member") -> Dict[str, Any]:
    key = str(member_id or "").strip()
    member = data["members"].get(key)
    if not isinstance(member, dict):
        raise ExchangeError(f"no {label} matches {key!r}. Run offgrid apprentice-exchange status to see member ids.")
    return member


def _pairing(data: Mapping[str, Any], pairing_id: Any) -> Dict[str, Any]:
    key = str(pairing_id or "").strip()
    pairing = data["pairings"].get(key)
    if not isinstance(pairing, dict):
        raise ExchangeError(f"no pairing matches {key!r}. Run offgrid apprentice-exchange status to see pairings.")
    return pairing


def offer_pairing(
    workspace: Any,
    learner: Any,
    mentor: Any,
    skills: Any,
) -> Dict[str, Any]:
    data = _load(workspace)
    learner_row = _member(data, learner, "learner")
    mentor_row = _member(data, mentor, "mentor")
    if learner_row["id"] == mentor_row["id"]:
        raise ExchangeError("learner and mentor must be different people")
    if learner_row["role"] not in ("learner", "both"):
        raise ExchangeError(f"{learner_row['name']} is not listed as a learner or both. Update their role first.")
    if mentor_row["role"] not in ("mentor", "both"):
        raise ExchangeError(f"{mentor_row['name']} is not listed as a mentor or both. Update their role first.")
    wanted = _skills(skills)
    pairing_id = f"pair-{len(data['pairings']) + 1}"
    while pairing_id in data["pairings"]:
        pairing_id = f"pair-{len(data['pairings']) + 2}"
    pairing = {
        "id": pairing_id,
        "learner": learner_row["id"],
        "mentor": mentor_row["id"],
        "skills": wanted,
        "status": "pending_mentor",
        "consents": {"learner": {"at": now_iso()}, "mentor": None},
        "created_at": now_iso(),
        "lesson_plan": None,
        "signoffs": [],
        "revoked_at": "",
    }
    data["pairings"][pairing_id] = pairing
    _save(workspace, data)
    invite = (
        f"OFFGRID APPRENTICE {pairing_id}: {learner_row['name']} asks {mentor_row['name']} "
        f"to swap {', '.join(wanted)}. Reply YES on mesh or run: "
        f"offgrid apprentice-exchange accept {pairing_id} --mentor {mentor_row['id']} "
        "(both people must agree; read the safety card first)"
    )
    return {
        "ok": True,
        "pairing": pairing,
        "mesh_invite": invite[:260],
        "message": "Pairing offered. Share the invite over mesh. It is active only after the mentor accepts; either person can revoke it.",
        "safety": safety_cards.get_card("mentoring"),
    }


def accept_pairing(workspace: Any, pairing_id: Any, *, mentor: Any) -> Dict[str, Any]:
    data = _load(workspace)
    pairing = _pairing(data, pairing_id)
    if pairing["status"] == "revoked":
        raise ExchangeError("This pairing was revoked. Create a new offer if both people still agree.")
    if pairing["status"] == "active":
        return {"ok": True, "already_active": True, "pairing": pairing, "message": "Pairing is already active."}
    mentor_row = _member(data, mentor, "mentor")
    if mentor_row["id"] != pairing["mentor"]:
        raise ExchangeError("Only the named mentor can accept this pairing offer.")
    pairing["consents"]["mentor"] = {"at": now_iso()}
    pairing["status"] = "active"
    pairing["active_at"] = now_iso()
    _save(workspace, data)
    return {
        "ok": True,
        "pairing": pairing,
        "message": "Pairing active. Both people agreed. Either person can revoke it at any time with a plain command.",
        "safety": safety_cards.get_card("mentoring"),
    }


def revoke_pairing(workspace: Any, pairing_id: Any, *, actor: Any = "") -> Dict[str, Any]:
    data = _load(workspace)
    pairing = _pairing(data, pairing_id)
    if actor:
        actor_id = _member(data, actor, "actor")["id"]
        if actor_id not in (pairing["learner"], pairing["mentor"]):
            raise ExchangeError("Only the learner or mentor in this pairing can revoke it.")
    pairing["status"] = "revoked"
    pairing["revoked_at"] = now_iso()
    _save(workspace, data)
    return {"ok": True, "pairing": pairing, "message": "Pairing revoked. Saved records were not deleted."}


def set_lesson_plan(
    workspace: Any,
    pairing_id: Any,
    *,
    topic_ids: Sequence[Any],
    goals: Any = "",
) -> Dict[str, Any]:
    data = _load(workspace)
    pairing = _pairing(data, pairing_id)
    if pairing["status"] == "revoked":
        raise ExchangeError("This pairing was revoked. A lesson plan cannot be set on it.")
    known = {item.get("id") for item in teach.list_topics()}
    cleaned: List[str] = []
    for raw in topic_ids:
        topic_id = str(raw or "").strip()
        if topic_id and topic_id not in cleaned:
            cleaned.append(topic_id)
    if not cleaned:
        raise ExchangeError("give at least one Learning Center topic id")
    if len(cleaned) > 10:
        raise ExchangeError("list at most 10 topic ids")
    unknown = [topic_id for topic_id in cleaned if topic_id not in known]
    if unknown:
        raise ExchangeError("unknown Learning Center topic id(s): " + ", ".join(unknown) + ". Run offgrid teach topics to see valid ids.")
    pairing["lesson_plan"] = {
        "topic_ids": cleaned,
        "goals": clean_text(goals, 240, "goals"),
        "set_at": now_iso(),
        "reference_commands": [f"offgrid teach handout {topic_id}" for topic_id in cleaned],
        "note": "References only. Lesson content stays owned by the Learning Center.",
    }
    _save(workspace, data)
    return {"ok": True, "pairing": pairing, "message": "Lesson plan saved with topic references only; no lesson content was copied."}


def sign_off(
    workspace: Any,
    pairing_id: Any,
    *,
    skill: Any,
    mentor_confirmed: bool = False,
    learner_confirmed: bool = False,
    safety_card_id: Any,
    note: Any = "",
    on: Any = None,
) -> Dict[str, Any]:
    data = _load(workspace)
    pairing = _pairing(data, pairing_id)
    if pairing["status"] != "active":
        raise ExchangeError("Pairing must be active before a safety sign-off. Offer, then accept first.")
    if not mentor_confirmed or not learner_confirmed:
        raise ExchangeError("Both the mentor and the learner must confirm the safety sign-off (--mentor-confirmed and --learner-confirmed).")
    try:
        card = safety_cards.get_card(safety_card_id)
    except ValueError as exc:
        raise ExchangeError(str(exc)) from None
    clean_skill = clean_text(skill, 60, "skill", required=True)
    day = parse_date(on, "sign-off date") if on else today()
    record = {
        "id": f"signoff-{len(pairing.get('signoffs') or []) + 1}",
        "skill": clean_skill,
        "signed_on": day.isoformat(),
        "mentor": pairing["mentor"],
        "learner": pairing["learner"],
        "mentor_confirmed": True,
        "learner_confirmed": True,
        "safety_card_id": card["id"],
        "safety_stop_line": card["stop_line"],
        "notes": clean_text(note, 200, "note"),
        "recorded_at": now_iso(),
    }
    pairing.setdefault("signoffs", []).append(record)
    _save(workspace, data)
    return {
        "ok": True,
        "signoff": record,
        "message": f"Safety sign-off recorded for {clean_skill}. Both people confirmed, and the hazard stop line is saved with the record.",
    }


def record_swap(
    workspace: Any,
    pairing_id: Any,
    *,
    teacher: Any,
    learner: Any,
    skill: Any,
    hours: Any,
    mentor_confirmed: bool = False,
    learner_confirmed: bool = False,
    on: Any = None,
) -> Dict[str, Any]:
    data = _load(workspace)
    pairing = _pairing(data, pairing_id)
    if pairing["status"] != "active":
        raise ExchangeError("Pairing must be active before swap credit is recorded.")
    if not mentor_confirmed or not learner_confirmed:
        raise ExchangeError("Both people must confirm the skill-swap credit (--mentor-confirmed and --learner-confirmed).")
    members = {pairing["learner"], pairing["mentor"]}
    if str(teacher or "").strip() not in members or str(learner or "").strip() not in members or teacher == learner:
        raise ExchangeError("teacher and learner must be the two different people in this pairing")
    if not mentor_confirmed or not learner_confirmed:
        raise ExchangeError("Both people must confirm the skill-swap credit.")
    amount = as_number(hours, "hours", low=0.25, high=24)
    day = parse_date(on, "swap date") if on else today()
    entry = {
        "id": f"credit-{len(data['credits']) + 1}",
        "pairing_id": pairing["id"],
        "date": day.isoformat(),
        "teacher": str(teacher).strip(),
        "learner": str(learner).strip(),
        "skill": clean_text(skill, 60, "skill", required=True),
        "hours": amount,
        "mentor_confirmed": True,
        "learner_confirmed": True,
        "recorded_at": now_iso(),
    }
    data["credits"].append(entry)
    _save(workspace, data)
    return {"ok": True, "credit": entry, "message": f"Recorded {amount:g} swap hour(s): {entry['teacher']} taught {entry['skill']} to {entry['learner']}."}


def credits_summary(workspace: Any) -> Dict[str, Any]:
    data = _load(workspace)
    totals: Dict[str, Dict[str, Any]] = {}
    for member_id, member in data["members"].items():
        totals[member_id] = {"name": member["name"], "taught_hours": 0.0, "learned_hours": 0.0}
    for entry in data["credits"]:
        if not isinstance(entry, Mapping):
            continue
        for key, field in (("teacher", "taught_hours"), ("learner", "learned_hours")):
            member_id = str(entry.get(key) or "")
            slot = totals.setdefault(member_id, {"name": member_id, "taught_hours": 0.0, "learned_hours": 0.0})
            slot[field] = round(slot[field] + float(entry.get("hours") or 0), 2)
    return {"members": list(totals.values()), "entries": len(data["credits"]), "note": "Swap credit records hours taught and learned; it is not money or a formal certificate."}


def status(workspace: Any, pairing_id: Any = "") -> Dict[str, Any]:
    data = _load(workspace)
    if pairing_id:
        pairings = [_pairing(data, pairing_id)]
    else:
        pairings = [dict(item) for item in data["pairings"].values()]
    members = {key: dict(value) for key, value in data["members"].items()}
    return {
        "schema": SCHEMA,
        "members": list(members.values()),
        "pairings": pairings,
        "credit": credits_summary(workspace),
        "safety": safety_cards.get_card("mentoring"),
        "note": "Pairing is consensual and revocable at any time. Nothing is sent over the network by OffGrid.",
    }


def format_status(report: Mapping[str, Any]) -> List[str]:
    lines = [f"Apprentice Exchange: {len(report['members'])} member(s), {len(report['pairings'])} pairing(s)"]
    for member in report["members"]:
        lines.append(
            f"  {member['name']} ({member['id']}, {member['role']}): {', '.join(member['skills']) or 'no skills listed'}"
            + (f" mesh id {member['mesh_id']}" if member.get("mesh_id") else "")
        )
    for pairing in report["pairings"]:
        lines.append(
            f"  {pairing['id']} [{pairing['status']}]: {pairing['learner']} learns from {pairing['mentor']} - {', '.join(pairing['skills'])}"
        )
        if pairing.get("lesson_plan"):
            plan = pairing["lesson_plan"]
            lines.append(f"     Lesson plan topics: {', '.join(plan['topic_ids'])}; goals: {plan['goals'] or 'none set'}")
            lines.append(f"     Handouts: {', '.join(plan['reference_commands'])}")
        if pairing.get("signoffs"):
            for item in pairing["signoffs"]:
                lines.append(f"     Safety sign-off {item['signed_on']}: {item['skill']} (card {item['safety_card_id']})")
        if pairing["status"] == "pending_mentor":
            lines.append(f"     Next: mentor accepts with: offgrid apprentice-exchange accept {pairing['id']} --mentor {pairing['mentor']}")
    credit = report["credit"]
    if credit["entries"]:
        lines.append(f"  Skill-swap credit: {credit['entries']} recorded exchange(s)")
        for row in credit["members"]:
            lines.append(f"    - {row['name']}: taught {row['taught_hours']} h, learned {row['learned_hours']} h")
    lines.append(f"  {report['note']}")
    lines.extend(safety_cards.format_card(report["safety"]))
    return lines
