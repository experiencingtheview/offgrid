"""Flood & Fire Evacuation Drills: local plan, guided drill, and history.

Drills are practice only. Never make real smoke, fire, or flood water for a
drill. In a real emergency, call your local emergency number.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, Mapping, Optional

from . import round14_common as common
from . import safety_cards

FILENAME = "evac_drills.json"
INTERVAL_DAYS = {"fire": 180, "flood": 365}

TEMPLATES: Dict[str, Dict[str, Any]] = {
    "fire": {
        "kind": "fire",
        "label": "Home fire escape drill",
        "target": "Practice getting everyone out in under 2 minutes.",
        "safety_card": "fire_evacuation",
        "steps": [
            {"id": "alarm", "title": "Test smoke alarms", "detail": "Press the test button on each smoke alarm. Do not make real smoke or flame.", "minutes": 2},
            {"id": "two_ways", "title": "Name two ways out of every room", "detail": "Walk each person through a first exit and a second exit in case one is blocked.", "minutes": 2},
            {"id": "low", "title": "Practice staying low", "detail": "Pretend to crawl low under smoke to the nearest exit. Do not make real smoke.", "minutes": 1},
            {"id": "meet", "title": "Go to the meeting place", "detail": "Walk to the safe meeting place chosen in your plan, well away from the building.", "minutes": 2},
            {"id": "call", "title": "Practice calling for help from outside", "detail": "From outside, say who is calling, the address, and that everyone is out. Never go back inside.", "minutes": 1},
            {"id": "count", "title": "Check that everyone is out", "detail": "Call names or use the agreed signal. If someone is missing, tell emergency staff. Do not re-enter.", "minutes": 1},
        ],
    },
    "flood": {
        "kind": "flood",
        "label": "Flood evacuation drill",
        "target": "Practice moving to higher ground and avoiding flood water.",
        "safety_card": "flood",
        "steps": [
            {"id": "warnings", "title": "Find the local warning source", "detail": "Show everyone how to get official local alerts by radio, phone, or local officials.", "minutes": 2},
            {"id": "higher", "title": "Name the route to higher ground", "detail": "Say which local route goes to higher ground or a safe shelter, away from creeks, rivers, and low roads.", "minutes": 3},
            {"id": "avoid", "title": "Practice refusing flood water", "detail": "Agree that nobody walks, swims, or drives through flood water, even if the water looks shallow.", "minutes": 2},
            {"id": "kit", "title": "Gather the go-kit", "detail": "Point out water, food, medicines, documents, torch, radio, and pet supplies.", "minutes": 3},
            {"id": "utilities", "title": "Point out safe shutoffs", "detail": "Show where the power, gas, and water shutoffs are. Only touch them if it is dry and safe, and never wade through water to reach them.", "minutes": 2},
            {"id": "checkin", "title": "Check the household contact plan", "detail": "Confirm how everyone will message or meet if phone service is busy or down.", "minutes": 2},
        ],
    },
}


def templates(kind: Optional[str] = None) -> Dict[str, Any]:
    if kind:
        key = str(kind).strip().lower()
        if key not in TEMPLATES:
            raise common.Round14Error("drill kind must be fire or flood")
        return TEMPLATES[key]
    return {"kinds": sorted(TEMPLATES), "drills": [TEMPLATES[k] for k in ("fire", "flood")]}


def _kind(value: Any) -> str:
    key = str(value or "").strip().lower()
    if key not in TEMPLATES:
        raise common.Round14Error("drill kind must be fire or flood")
    return key


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"plans": {}, "drills": [], "next_id": 1})


def plan(
    workspace: Any,
    kind: str,
    *,
    meeting_place: str,
    routes: str = "",
    notes: str = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    key = _kind(kind)
    meeting = common.clean_text(meeting_place, 160, "meeting place", required=True)
    state = _state(workspace)
    entry = {
        "kind": key,
        "label": TEMPLATES[key]["label"],
        "meeting_place": meeting,
        "routes": common.clean_text(routes, 400, "routes"),
        "notes": common.clean_text(notes, 500, "notes"),
        "updated_at": common.now_iso(now),
    }
    state.setdefault("plans", {})[key] = entry
    common.save_state(workspace, FILENAME, state)
    return {"message": f"Saved {key} drill plan. Meeting place: {meeting}", "plan": entry}


def start(workspace: Any, kind: str, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    key = _kind(kind)
    state = _state(workspace)
    for row in state.get("drills", []):
        if row.get("status") == "open":
            raise common.Round14Error(f"drill {row['id']} is still open. Finish it or mark its remaining steps before starting another.")
    drill_id = f"drill-{int(state.get('next_id', 1))}"
    state["next_id"] = int(state.get("next_id", 1)) + 1
    record = {
        "id": drill_id,
        "kind": key,
        "label": TEMPLATES[key]["label"],
        "status": "open",
        "started_at": common.now_iso(now),
        "completed_at": None,
        "completed_steps": [],
        "elapsed_minutes": None,
        "notes": "",
    }
    state.setdefault("drills", []).append(record)
    common.save_state(workspace, FILENAME, state)
    plan_row = (state.get("plans") or {}).get(key)
    return {
        "message": f"Started {drill_id}: {record['label']}.",
        "drill": record,
        "steps": TEMPLATES[key]["steps"],
        "plan": plan_row,
        "safety": safety_cards.get_card(TEMPLATES[key]["safety_card"]),
        "missing_plan_warning": None if plan_row else "No local plan saved yet. Run plan after the drill.",
    }


def _open_drill(state: Mapping[str, Any], drill_id: str) -> Dict[str, Any]:
    for row in state.get("drills", []):
        if row.get("id") == drill_id:
            if row.get("status") != "open":
                raise common.Round14Error(f"{drill_id} is already complete")
            return row
    raise common.Round14Error(f"unknown open drill id: {drill_id}")


def mark_step(workspace: Any, drill_id: str, step_id: str) -> Dict[str, Any]:
    state = _state(workspace)
    row = _open_drill(state, drill_id)
    step_key = str(step_id or "").strip().lower()
    valid = {step["id"]: step for step in TEMPLATES[row["kind"]]["steps"]}
    if step_key not in valid:
        raise common.Round14Error(f"unknown step {step_id!r}; choose one of: {', '.join(valid)}")
    if step_key not in row["completed_steps"]:
        row["completed_steps"].append(step_key)
    common.save_state(workspace, FILENAME, state)
    remaining = [sid for sid in valid if sid not in row["completed_steps"]]
    return {
        "message": f"Step done: {valid[step_key]['title']}. Remaining: {len(remaining)}",
        "drill": row,
        "remaining_steps": remaining,
    }


def complete(
    workspace: Any,
    drill_id: str,
    *,
    minutes: Any = None,
    notes: str = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    state = _state(workspace)
    row = _open_drill(state, drill_id)
    steps = TEMPLATES[row["kind"]]["steps"]
    remaining = [step["id"] for step in steps if step["id"] not in row["completed_steps"]]
    if remaining:
        raise common.Round14Error(f"cannot complete {drill_id}; mark these steps first: {', '.join(remaining)}")
    started = common.parse_datetime(row["started_at"], "started at")
    ended = now or datetime.now(started.tzinfo)
    if ended.tzinfo is None:
        ended = ended.replace(tzinfo=started.tzinfo)
    elapsed = max(0.0, (ended.astimezone(started.tzinfo) - started).total_seconds() / 60.0)
    if minutes not in (None, ""):
        elapsed = common.as_number(minutes, "minutes", low=0.0, high=24 * 60.0)
    row["status"] = "complete"
    row["completed_at"] = common.now_iso(ended)
    row["elapsed_minutes"] = round(elapsed, 2)
    row["notes"] = common.clean_text(notes, 500, "notes")
    common.save_state(workspace, FILENAME, state)
    plan_row = (state.get("plans") or {}).get(row["kind"])
    return {
        "message": f"Drill {drill_id} complete in {row['elapsed_minutes']} minutes. Practice notes saved.",
        "drill": row,
        "plan": plan_row,
        "all_steps_done": True,
    }


def status(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    current = now or datetime.now(started_tz(now))
    plans = state.get("plans") or {}
    drills = state.get("drills") or []
    rows: List[Dict[str, Any]] = []
    for kind in ("fire", "flood"):
        done = [row for row in drills if row.get("kind") == kind and row.get("status") == "complete"]
        last = max(done, key=lambda row: str(row.get("completed_at") or "")) if done else None
        next_due = None
        due = True
        if last:
            last_at = common.parse_datetime(last["completed_at"], "completed at")
            next_at = last_at + timedelta(days=INTERVAL_DAYS[kind])
            next_due = common.now_iso(next_at)
            due = current >= next_at
        rows.append(
            {
                "kind": kind,
                "label": TEMPLATES[kind]["label"],
                "plan_saved": kind in plans,
                "meeting_place": (plans.get(kind) or {}).get("meeting_place"),
                "last_drill_at": last.get("completed_at") if last else None,
                "last_elapsed_minutes": last.get("elapsed_minutes") if last else None,
                "next_due": next_due,
                "due": due,
                "interval_days": INTERVAL_DAYS[kind],
            }
        )
    open_drills = [row["id"] for row in drills if row.get("status") == "open"]
    return {"drills": rows, "open_drills": open_drills, "note": "Practice only. Call your local emergency number for a real fire, flood, or danger to life."}


def started_tz(now: Optional[datetime]):
    from datetime import timezone

    if now is not None and now.tzinfo is not None:
        return now.tzinfo
    return timezone.utc


def script(kind: str) -> Dict[str, Any]:
    key = _kind(kind)
    template = TEMPLATES[key]
    return {
        "kind": key,
        "label": template["label"],
        "target": template["target"],
        "steps": template["steps"],
        "safety": safety_cards.get_card(template["safety_card"]),
    }


def format_script(data: Mapping[str, Any]) -> List[str]:
    lines = [f"{data['label']} drill script", f"Goal: {data['target']}", "Steps:"]
    for index, step in enumerate(data["steps"], 1):
        lines.append(f"  {index}. {step['title']} (~{step['minutes']} min): {step['detail']}")
    lines.extend(safety_cards.format_card(data["safety"]))
    return lines


def format_status(report: Mapping[str, Any]) -> List[str]:
    lines = ["Flood & Fire Evacuation Drills"]
    for row in report["drills"]:
        lines.append(f"  {row['label']}: plan {'saved' if row['plan_saved'] else 'NOT saved'}; last drill {row['last_drill_at'] or 'never'}; next due {row['next_due'] or 'now'}")
        if row.get("meeting_place"):
            lines.append(f"     Meeting place: {row['meeting_place']}")
        if row["due"]:
            lines.append("     Due: practice this drill next.")
    if report["open_drills"]:
        lines.append("  Open drills: " + ", ".join(report["open_drills"]))
    lines.append("  " + report["note"])
    return lines
