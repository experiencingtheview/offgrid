"""Water Rights & Rules Explainer: concepts and checking current law.

This is general information and a checklist for asking the right office. It
does not give a legal answer for any place, and it does not replace current
law, a water agency, tribal authority, or a qualified local advisor.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Mapping, Optional

from . import round14_common as common
from . import safety_cards

FILENAME = "water_rules.json"
CURRENT_DAYS = 180
DISCLAIMER = "This is general information, not legal advice. Water rights and rules are set by state, tribal, country, and local law, and they vary and change."

TOPICS: Dict[str, Dict[str, Any]] = {
    "rainwater_harvesting": {
        "label": "Rainwater harvesting",
        "plain": "Rules for catching roof water can cover collection, storage size, use, and plumbing. Some places allow it freely; others limit it or require a permit or a health check.",
        "what_varies": "Allowed uses, tank limits, permit needs, mosquito and overflow rules, and drinking-water treatment rules.",
        "questions": [
            "May I catch and store roof water at this address, and for which uses?",
            "Is there a limit on tank size or number of tanks?",
            "Do I need a permit, inspection, or backflow prevention if it connects to plumbing?",
            "What rules apply if I want to drink the water?",
        ],
        "do_not_assume": "Do not assume that rain falling on your roof is yours to store or sell without limit.",
    },
    "well_and_groundwater": {
        "label": "Wells and groundwater",
        "plain": "Groundwater rules often cover who may drill, where a well may go, how much water may be taken, and setbacks from septic systems, streams, and property lines.",
        "what_varies": "Well permits, depth and casing standards, pumping limits, shared aquifer rules, testing, and abandonment rules.",
        "questions": [
            "Do I need a permit to drill or use a well at this address?",
            "Are there limits on how much water I may take, or on which uses?",
            "What setbacks, casing, testing, and sealing rules apply?",
            "Does a shared or tribal rule apply to this groundwater?",
        ],
        "do_not_assume": "Do not assume that owning the land gives unlimited rights to groundwater under it.",
    },
    "surface_water": {
        "label": "Surface water (streams, lakes, ponds)",
        "plain": "Taking water from a stream, river, lake, or pond usually depends on a permit, a water right, or a priority date. Rules often protect other users, fish, and habitat.",
        "what_varies": "Permit or water-right needs, priority dates, seasonal limits, protected flows, and rules for dams or diversions.",
        "questions": [
            "Do I have a current water right or permit for this source and amount?",
            "Are there seasonal limits or protected flows that stop taking water?",
            "Do I need a permit for a pump, pipe, dam, or diversion?",
            "Who else shares this source, and what records cover it?",
        ],
        "do_not_assume": "Do not assume that a stream next to your land is free to dam or pump without permission.",
    },
    "greywater": {
        "label": "Greywater and reuse",
        "plain": "Reusing water from sinks, showers, or laundry can be allowed for some uses, but rules often limit where it may go and how it must be treated or kept away from drinking water.",
        "what_varies": "Allowed sources and uses, treatment, setbacks, spray versus subsurface use, and health-department approval.",
        "questions": [
            "Which greywater sources and uses are allowed here?",
            "Do I need a permit or a design from a qualified person?",
            "What setbacks, treatment, and subsurface rules apply?",
            "Could reuse affect a well, stream, or neighbor?",
        ],
        "do_not_assume": "Do not assume greywater is safe to spray or store near a well or vegetable garden.",
    },
    "storage_tanks": {
        "label": "Storage tanks and hauling",
        "plain": "Rules can cover tank size, location, structural safety, backflow protection, how water is hauled, and whether stored water may be sold or shared.",
        "what_varies": "Tank limits, permit needs, setbacks, plumbing connections, hauling and sale rules, and drinking-water rules.",
        "questions": [
            "Is a permit needed for a tank of this size and location?",
            "What rules apply to connecting the tank to a building or well?",
            "May I haul, share, or sell stored water here, and under what rules?",
            "What safety rules apply to the stand, overflow, and foundation?",
        ],
        "do_not_assume": "Do not assume a tank on your land may be filled, shared, or sold without limit.",
    },
}

TEACH_STEPS = [
    "Name the exact place: country, state or province, county, tribal area, and whether you are inside a town or city.",
    "Name the water source and use: roof rain, well, stream, lake, hauling, storage, drinking, washing, irrigation, or sale.",
    "Find the official water agency, tribal authority, or local office that handles that source and use. Use the current official page or phone number.",
    "Read the current page and write down the date you checked it, the source, the link, and any permit or limit that applies.",
    "Ask the office your questions in writing when you can. Keep the answer with your water plan.",
    "Re-check before you build, drill, store, share, move, or change how much water you take. Re-check at least every 180 days while you plan.",
]


def topics() -> List[Dict[str, str]]:
    return [{"id": key, "label": row["label"], "plain": row["plain"]} for key, row in TOPICS.items()]


def _topic(topic: str) -> Dict[str, Any]:
    key = str(topic or "").strip().lower()
    if key not in TOPICS:
        raise ValueError(f"unknown water topic {topic!r}; choose one of: {', '.join(TOPICS)}")
    return TOPICS[key]


def explain(topic: str) -> Dict[str, Any]:
    key = str(topic or "").strip().lower()
    row = _topic(key)
    card = safety_cards.get_card("water_rules")
    return {
        "schema": "offgrid.water-rules/1",
        "topic": key,
        "label": row["label"],
        "plain": row["plain"],
        "what_varies": row["what_varies"],
        "questions_to_ask": list(row["questions"]),
        "do_not_assume": row["do_not_assume"],
        "check_current_law_steps": list(TEACH_STEPS),
        "disclaimer": DISCLAIMER,
        "not_legal_advice": True,
        "safety": card,
    }


def format_explain(report: Mapping[str, Any]) -> List[str]:
    lines = [
        f"Water Rights & Rules: {report['label']}",
        f"What this means: {report['plain']}",
        f"What varies by place: {report['what_varies']}",
        "Do not assume: " + report["do_not_assume"],
        "Questions to ask your water agency:",
    ]
    lines.extend("  - " + question for question in report["questions_to_ask"])
    lines.append("How to check current law:")
    lines.extend(f"  {index}. {step}" for index, step in enumerate(report["check_current_law_steps"], 1))
    lines.append("Note: " + report["disclaimer"])
    lines.extend(safety_cards.format_card(report["safety"]))
    return lines


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"profile": None, "checks": [], "next_check": 1})


def plan(workspace: Any, jurisdiction: str, source_type: str, *, use: str = "") -> Dict[str, Any]:
    place = common.clean_text(jurisdiction, 120, "jurisdiction", required=True)
    key = str(source_type or "").strip().lower()
    if key not in TOPICS:
        raise ValueError(f"source type must be one of: {', '.join(TOPICS)}")
    profile = {
        "jurisdiction": place,
        "source_type": key,
        "use": common.clean_text(use, 160, "use"),
        "updated_at": common.now_iso(),
    }
    state = _state(workspace)
    state["profile"] = profile
    common.save_state(workspace, FILENAME, state)
    return {"message": f"Water rules profile saved for {place}: {TOPICS[key]['label']}. Now check the current official rules and record the check.", "profile": profile}


def record_check(
    workspace: Any,
    source: str,
    url: str,
    checked_on: Any,
    *,
    notes: str,
    topic: str = "",
    confirmed_current: bool = False,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    state = _state(workspace)
    if not state.get("profile"):
        raise ValueError("save your water profile first: offgrid water-rules plan --jurisdiction \"...\" --source-type rainwater_harvesting")
    if not confirmed_current:
        raise ValueError("confirm that you checked the current law with --confirmed-current before saving this check")
    clean_source = common.clean_text(source, 160, "source", required=True)
    clean_url = str(url or "").strip()
    if not clean_url.startswith("https://") or " " in clean_url or len(clean_url) > 500:
        raise ValueError("source URL must be a single https:// link to the official water authority or current rules")
    parsed = common.parse_date(checked_on, "checked on")
    current = now.date() if isinstance(now, datetime) else (now or common.today())
    if parsed > current:
        raise ValueError("checked on date cannot be in the future")
    clean_notes = common.clean_text(notes, 600, "notes", required=True)
    topic_key = str(topic or "").strip().lower()
    if not topic_key:
        topic_key = str(state["profile"].get("source_type") or "").strip().lower()
    _topic(topic_key)
    check_id = f"water-check-{int(state.get('next_check', 1))}"
    state["next_check"] = int(state.get("next_check", 1)) + 1
    record = {
        "id": check_id,
        "source": clean_source,
        "url": clean_url,
        "checked_on": parsed.isoformat(),
        "notes": clean_notes,
        "topic": topic_key,
        "confirmed_current": True,
        "recorded_at": common.now_iso(),
    }
    state.setdefault("checks", []).append(record)
    common.save_state(workspace, FILENAME, state)
    return {"message": f"Current-law check saved: {check_id} from {clean_source} on {record['checked_on']}.", "check": record}


def status(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    profile = state.get("profile")
    current = now.date() if isinstance(now, datetime) else (now or common.today())
    topic = str((profile or {}).get("source_type") or "").strip().lower()
    checks = [
        row
        for row in state.get("checks", [])
        if not topic or str(row.get("topic") or "").strip().lower() == topic
    ]
    checks = sorted(checks, key=lambda row: str(row.get("checked_on") or ""))
    latest = checks[-1] if checks else None
    age_days = (current - common.parse_date(latest["checked_on"], "checked on")).days if latest else None
    current_law_check = bool(latest and age_days is not None and 0 <= age_days <= CURRENT_DAYS)
    issues: List[str] = []
    if not profile:
        issues.append("No water profile saved yet.")
    if not latest:
        issues.append("No current-law check recorded yet.")
    elif not current_law_check:
        issues.append(f"Your latest law check is {age_days} days old (limit {CURRENT_DAYS} days). Check current law again.")
    ready = bool(profile and current_law_check)
    verdict = (
        "CHECK RECORDED: you have a recent current-law check for your saved profile. This is not legal advice or permission."
        if ready
        else "STOP AND CHECK CURRENT LAW: do not build, drill, divert, store, or move water until you check the current rules with your water authority or a qualified local advisor."
    )
    return {
        "schema": "offgrid.water-rules-status/1",
        "profile": profile,
        "latest_check": latest,
        "check_current": current_law_check,
        "age_days": age_days,
        "current_days": CURRENT_DAYS,
        "ready_for_next_step": ready,
        "verdict": verdict,
        "issues": issues,
        "check_current_law_steps": list(TEACH_STEPS),
        "disclaimer": DISCLAIMER,
        "not_legal_advice": True,
        "safety": safety_cards.get_card("water_rules"),
    }


def format_status(report: Mapping[str, Any]) -> List[str]:
    lines = ["Water Rights & Rules check", str(report["verdict"]), "Note: " + report["disclaimer"]]
    profile = report.get("profile")
    if profile:
        lines.append(f"Place: {profile['jurisdiction']}  |  Source: {profile['source_type']}  |  Use: {profile['use'] or 'not recorded'}")
    latest = report.get("latest_check")
    if latest:
        lines.append(f"Latest law check: {latest['checked_on']} ({report['age_days']} days old) - {latest['source']} - {latest['url']}")
        lines.append(f"  Notes: {latest['notes']}")
    else:
        lines.append("Latest law check: none recorded.")
    if report["issues"]:
        lines.append("Issues to fix:")
        lines.extend("  - " + issue for issue in report["issues"])
    lines.append("How to check current law:")
    lines.extend(f"  {index}. {step}" for index, step in enumerate(report["check_current_law_steps"], 1))
    lines.extend(safety_cards.format_card(report["safety"]))
    return lines
