"""Child Explorer Mode: local kid-safe quests with a parent-visible log.

This is a simple local activity checklist, not a curriculum or lesson tool.
Quests are short observation prompts the parent or guardian chooses.  There
are no accounts, chat, ads, prices, external links, location tracking or
network calls.  The parent view is a local label only, not a secure login.
"""

from __future__ import annotations

import argparse
import json
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

from .field_log import FieldLogError, record as log_record
from .field_sources import source_records
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILE = "explorer.json"
SCHEMA_VERSION = 1
MAX_NAME = 80
MAX_TEXT = 500
MAX_STEPS = 10
MAX_STEP_TEXT = 160
MAX_LOG = 500
MAX_NOTES = 200
MAX_CHILDREN = 20
MAX_QUESTS = 500
AGE_BANDS = ("4-5", "6-8", "9-12")
SAFETY_SOURCES = (
    "ready-kids",
    "ready-kids-plan",
    "medlineplus-first-aid",
    "nws-heat",
    "nws-cold",
    "cdc-water-safe",
    "poisonhelp",
    "ready-plan",
)

PRIVACY_NOTE = (
    "Child names, notes and quest logs stay local and unencrypted on this "
    "machine. They are never uploaded or shared. Keep the device private. "
    "A parent or guardian controls this data."
)

LIMITS = (
    "This is not a babysitter or a location tracker. A parent or guardian "
    "must set boundaries and supervise. OffGrid cannot verify who uses the "
    "device or where a child is. The parent view is a local label, not a "
    "secure login. Quests are simple activity prompts, not lessons."
)

SAFETY_NOTE = (
    "Stay with your adult. Stop and find a trusted adult if anything feels "
    "unsafe. Never go near water, roads, fires, tools, wildlife or unknown "
    "people without your adult."
)

DEFAULT_QUESTS: List[Dict[str, Any]] = [
    {
        "id": "leaves",
        "title": "Find three different leaves",
        "steps": [
            "Stay in the safe area your adult chose.",
            "Point to three leaves that look different.",
            "Leave them outside when you are done.",
        ],
        "safety_note": "Do not taste or touch unknown plants. Stay with your adult.",
    },
    {
        "id": "sounds",
        "title": "Listen for three sounds",
        "steps": [
            "Stand still in a safe spot.",
            "Listen and name three sounds you hear.",
            "Tell your adult where each sound came from.",
        ],
        "safety_note": "Stay inside the safe area. Do not follow a sound away from your adult.",
    },
    {
        "id": "clouds",
        "title": "Find three cloud shapes",
        "steps": [
            "Look up from a safe spot with your adult.",
            "Point out three cloud shapes you see.",
            "Tell your adult which one you like best.",
        ],
        "safety_note": "Do not stare at the Sun. Stay with your adult.",
    },
    {
        "id": "colors",
        "title": "Find five colors outside",
        "steps": [
            "Look around the safe area.",
            "Point to five different colors.",
            "Tell your adult where you found each color.",
        ],
        "safety_note": "Look only. Do not touch unknown plants or animals.",
    },
    {
        "id": "signs",
        "title": "Look for animal signs from a distance",
        "steps": [
            "Walk slowly with your adult.",
            "Look for tracks, nibbled leaves or a feather from far away.",
            "Leave everything where it is and tell your adult.",
        ],
        "safety_note": "Never follow or approach wildlife. Never touch dead animals.",
    },
    {
        "id": "helper",
        "title": "Do one safe helper job",
        "steps": [
            "Ask your adult for one safe job.",
            "Do the job with your adult nearby.",
            "Tell your adult when it is done.",
        ],
        "safety_note": "No tools, fire, water or heights unless your adult says it is safe.",
    },
]

class ExplorerError(ValueError):
    """A child explorer action could not be finished."""


class ExplorerRefused(ExplorerError):
    """An action was refused for consent, active status or approval rules."""


def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())[:limit]


def _require_text(value: Any, label: str, limit: int) -> str:
    text = _clean(value, limit)
    if not text:
        raise ExplorerError(f"{label} cannot be empty")
    return text


def _state_path(root: Path) -> Path:
    return root / STATE_DIRECTORY / STATE_FILE


def _empty_state() -> Dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "children": [],
        "quests": [],
        "parent_notes": [],
        "log": [],
    }


def _load_state(root: Path) -> Dict[str, Any]:
    raw = read_private_json(root, _state_path(root))
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    children = raw.get("children") if isinstance(raw.get("children"), list) else []
    state["children"] = [dict(row) for row in children if isinstance(row, Mapping)][:MAX_CHILDREN]
    quests = raw.get("quests") if isinstance(raw.get("quests"), list) else []
    state["quests"] = [dict(row) for row in quests if isinstance(row, Mapping)][-MAX_QUESTS:]
    notes = raw.get("parent_notes") if isinstance(raw.get("parent_notes"), list) else []
    state["parent_notes"] = [dict(row) for row in notes if isinstance(row, Mapping)][-MAX_NOTES:]
    log = raw.get("log") if isinstance(raw.get("log"), list) else []
    state["log"] = [dict(row) for row in log if isinstance(row, Mapping)][-MAX_LOG:]
    return state


def _save_state(root: Path, state: Mapping[str, Any]) -> None:
    path = _state_path(root)
    if not safe_state_path(root, path):
        raise ExplorerError("the explorer state path is not safe to write")
    write_private_json(
        root,
        path,
        state,
        error_cls=ExplorerError,
        invalid_message="the explorer state path is not safe to write",
        failure_prefix="the explorer state could not be saved",
    )


def _record_date(clock: Optional[Callable[[], float]] = None) -> str:
    return utc_stamp(clock)


def _parse_step(value: Any, maximum: int) -> int:
    if isinstance(value, bool):
        raise ExplorerError("step must be a whole number")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ExplorerError("step must be a whole number") from None
    if number != value and str(number) != str(value):
        raise ExplorerError("step must be a whole number")
    if number < 1 or number > maximum:
        raise ExplorerError(f"step must be between 1 and {maximum}")
    return number


class ChildExplorer:
    """Local child quest records and a parent-visible activity log."""

    def __init__(self, root: Any, *, clock: Optional[Callable[[], float]] = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return _record_date(self.clock)

    def _load(self) -> Dict[str, Any]:
        return _load_state(self.root)

    def _save(self, state: Mapping[str, Any]) -> None:
        _save_state(self.root, state)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        try:
            log_record(self.root, category, "explorer", title, detail, meta=meta or None, clock=self.clock)
        except FieldLogError:
            pass

    def _append_parent_log(
        self,
        state: Dict[str, Any],
        *,
        child_id: str,
        who: str,
        action: str,
        detail: str,
        quest_id: str = "",
    ) -> Dict[str, Any]:
        entry = {
            "at": self._now(),
            "child_id": child_id,
            "who": who,
            "action": action,
            "quest_id": quest_id,
            "detail": detail,
        }
        log = list(state.get("log") or [])
        log.append(entry)
        state["log"] = log[-MAX_LOG:]
        return entry

    def _child(self, state: Mapping[str, Any], child_id: Any) -> Dict[str, Any]:
        ident = _clean(child_id, 64)
        for child in state["children"]:
            if child.get("id") == ident:
                return child
        raise ExplorerError(f"No child with id {ident!r} is saved")

    def _quest(self, state: Mapping[str, Any], quest_id: Any) -> Dict[str, Any]:
        ident = _clean(quest_id, 64)
        for quest in state["quests"]:
            if quest.get("id") == ident:
                return quest
        raise ExplorerError(f"No quest with id {ident!r} is saved")

    def _active_child(self, state: Mapping[str, Any], child_id: Any) -> Dict[str, Any]:
        child = self._child(state, child_id)
        if not child.get("active") or not child.get("consent"):
            raise ExplorerRefused(
                "This child profile is turned off. A parent or guardian must turn it on with consent first."
            )
        return child

    # -- children ---------------------------------------------------------
    def setup_child(
        self,
        name: Any,
        *,
        age_band: Any = "6-8",
        parent_label: Any = "",
        consent: bool = False,
        boundaries: Any = "",
        emergency_contact: Any = "",
        meeting_place: Any = "",
    ) -> Dict[str, Any]:
        clean_name = _require_text(name, "child name", MAX_NAME)
        if consent is not True:
            raise ExplorerRefused(
                "A parent or guardian must give explicit consent first. Add --consent only when you agree."
            )
        band = _clean(age_band, 10)
        if band not in AGE_BANDS:
            raise ExplorerError("age band must be one of: " + ", ".join(AGE_BANDS))
        state = self._load()
        if len(state["children"]) >= MAX_CHILDREN:
            raise ExplorerError("too many child profiles are saved")
        parent = _clean(parent_label, MAX_NAME)
        child = {
            "id": uuid.uuid4().hex[:10],
            "name": clean_name,
            "age_band": band,
            "parent_label": parent,
            "consent": True,
            "boundaries": _clean(boundaries, MAX_TEXT),
            "emergency_contact": _clean(emergency_contact, MAX_NAME),
            "meeting_place": _clean(meeting_place, MAX_NAME),
            "active": True,
            "created_at": self._now(),
        }
        state["children"].append(child)
        self._append_parent_log(
            state,
            child_id=child["id"],
            who=parent or "parent",
            action="child_setup",
            detail=f"Child profile set up for age band {band}.",
        )
        self._save(state)
        self._log("decision", "Child explorer profile set up", f"Age band {band}.")
        return dict(child)

    def enable_child(self, child_id: Any, *, consent: bool = False) -> Dict[str, Any]:
        if consent is not True:
            raise ExplorerRefused("Turning a child profile on needs explicit parent or guardian consent.")
        state = self._load()
        child = self._child(state, child_id)
        child["active"] = True
        child["consent"] = True
        self._append_parent_log(
            state,
            child_id=child["id"],
            who=child.get("parent_label") or "parent",
            action="child_enabled",
            detail="Child profile turned on with consent.",
        )
        self._save(state)
        return dict(child)

    def disable_child(self, child_id: Any) -> Dict[str, Any]:
        state = self._load()
        child = self._child(state, child_id)
        child["active"] = False
        child["consent"] = False
        paused = 0
        for quest in state["quests"]:
            if quest.get("child_id") == child["id"] and quest.get("status") in ("open", "waiting_for_parent"):
                quest["status"] = "paused_by_parent"
                paused += 1
        self._append_parent_log(
            state,
            child_id=child["id"],
            who=child.get("parent_label") or "parent",
            action="child_disabled",
            detail=f"Child profile turned off; {paused} open quest(s) paused. Records are kept.",
        )
        self._save(state)
        self._log("decision", "Child explorer profile turned off", f"{paused} open quest(s) paused.")
        return {"child": dict(child), "paused_quests": paused, "message": "Child profile is off. Records are kept."}

    def list_children(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in self._load()["children"]]

    def show_child(self, child_id: Any) -> Dict[str, Any]:
        state = self._load()
        return dict(self._child(state, child_id))

    # -- quests -----------------------------------------------------------
    def _new_quest(
        self,
        state: Dict[str, Any],
        child: Mapping[str, Any],
        title: Any,
        steps: Any,
        *,
        safety_note: Any = "",
        source: str = "parent",
        parent_label: str = "",
    ) -> Dict[str, Any]:
        clean_title = _require_text(title, "quest title", MAX_NAME)
        if steps is None:
            raw_steps: Sequence[Any] = [
                "Try the activity with your adult nearby.",
                "Mark this done when you finish.",
                "Show your adult what you did.",
            ]
        elif isinstance(steps, (str, bytes)) or not isinstance(steps, Iterable):
            raise ExplorerError("steps must be a list of short lines")
        else:
            raw_steps = list(steps)
        if not raw_steps or len(raw_steps) > MAX_STEPS:
            raise ExplorerError(f"a quest needs 1 to {MAX_STEPS} steps")
        clean_steps: List[str] = []
        for item in raw_steps:
            text = _require_text(item, "step text", MAX_STEP_TEXT)
            clean_steps.append(text)
        if len(state["quests"]) >= MAX_QUESTS:
            raise ExplorerError("too many quests are saved")
        quest = {
            "id": uuid.uuid4().hex[:10],
            "child_id": child["id"],
            "title": clean_title,
            "steps": clean_steps,
            "safety_note": _clean(safety_note, MAX_TEXT) or SAFETY_NOTE,
            "source": source,
            "completed_steps": [],
            "status": "open",
            "parent_approved": False,
            "created_at": self._now(),
        }
        state["quests"].append(quest)
        self._append_parent_log(
            state,
            child_id=child["id"],
            who=parent_label or child.get("parent_label") or "parent",
            action="quest_created",
            detail=f"Quest created: {clean_title}.",
            quest_id=quest["id"],
        )
        return quest

    def add_quest(
        self,
        child_id: Any,
        title: Any,
        *,
        steps: Any = None,
        parent_label: Any = "",
        safety_note: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        child = self._active_child(state, child_id)
        quest = self._new_quest(
            state,
            child,
            title,
            steps,
            safety_note=safety_note,
            source="parent",
            parent_label=_clean(parent_label, MAX_NAME),
        )
        self._save(state)
        self._log("action", "Parent quest added", quest["title"], child_id=child["id"], quest_id=quest["id"])
        return dict(quest)

    def start_default_quest(self, child_id: Any, quest_id: Any) -> Dict[str, Any]:
        ident = _clean(quest_id, 64).lower()
        template = next((row for row in DEFAULT_QUESTS if row["id"] == ident), None)
        if template is None:
            raise ExplorerError("choose a default quest from: " + ", ".join(row["id"] for row in DEFAULT_QUESTS))
        state = self._load()
        child = self._active_child(state, child_id)
        quest = self._new_quest(
            state,
            child,
            template["title"],
            template["steps"],
            safety_note=template["safety_note"],
            source="default",
            parent_label=child.get("parent_label") or "parent",
        )
        self._save(state)
        self._log("action", "Default quest started", quest["title"], child_id=child["id"], quest_id=quest["id"])
        return dict(quest)

    def list_quests(self, child_id: Any = None) -> List[Dict[str, Any]]:
        rows = self._load()["quests"]
        if child_id:
            ident = _clean(child_id, 64)
            rows = [row for row in rows if row.get("child_id") == ident]
        return [dict(row) for row in rows]

    def show_quest(self, quest_id: Any) -> Dict[str, Any]:
        state = self._load()
        return dict(self._quest(state, quest_id))

    def tick_quest(self, quest_id: Any, step_number: Any, *, note: Any = "") -> Dict[str, Any]:
        state = self._load()
        quest = self._quest(state, quest_id)
        child = self._active_child(state, quest.get("child_id"))
        number = _parse_step(step_number, len(quest.get("steps") or []))
        done = [int(item) for item in (quest.get("completed_steps") or [])]
        if number in done:
            raise ExplorerRefused("That step is already marked done.")
        done.append(number)
        quest["completed_steps"] = sorted(set(done))
        all_done = len(quest["completed_steps"]) == len(quest.get("steps") or [])
        if all_done:
            quest["status"] = "waiting_for_parent"
        clean_note = _clean(note, 200)
        detail = f"Step {number} marked done" + (f": {clean_note}" if clean_note else ".")
        if all_done:
            detail += " All steps are ticked. A parent must approve it."
        self._append_parent_log(
            state,
            child_id=child["id"],
            who=child.get("name") or "child",
            action="quest_tick",
            detail=detail,
            quest_id=quest["id"],
        )
        self._save(state)
        self._log("action", "Child quest step ticked", detail, quest_id=quest["id"], step=number)
        return dict(quest)

    def parent_approve(self, quest_id: Any, *, parent_label: Any = "", note: Any = "") -> Dict[str, Any]:
        label = _clean(parent_label, MAX_NAME)
        if not label:
            raise ExplorerRefused("A parent or guardian label is required to approve a quest. Add --parent.")
        state = self._load()
        quest = self._quest(state, quest_id)
        child = self._child(state, quest.get("child_id"))
        steps = quest.get("steps") or []
        if len(set(quest.get("completed_steps") or [])) < len(steps) or not steps:
            raise ExplorerRefused("All quest steps must be ticked before a parent can approve.")
        quest["parent_approved"] = True
        quest["status"] = "approved"
        quest["approved_at"] = self._now()
        quest["approved_by"] = label
        quest["approval_note"] = _clean(note, 200)
        self._append_parent_log(
            state,
            child_id=child["id"],
            who=label,
            action="quest_approved",
            detail=f"Quest approved: {quest.get('title', '')}." + (f" {quest['approval_note']}" if quest["approval_note"] else ""),
            quest_id=quest["id"],
        )
        self._save(state)
        self._log("decision", "Parent approved a quest", quest.get("title", ""), quest_id=quest["id"])
        return dict(quest)

    def parent_note(self, child_id: Any, text: Any, *, parent_label: Any = "") -> Dict[str, Any]:
        label = _clean(parent_label, MAX_NAME)
        if not label:
            raise ExplorerRefused("A parent or guardian label is required to add a parent note. Add --parent.")
        clean_text = _require_text(text, "parent note", MAX_TEXT)
        state = self._load()
        child = self._child(state, child_id)
        note = {
            "id": uuid.uuid4().hex[:10],
            "at": self._now(),
            "child_id": child["id"],
            "who": label,
            "text": clean_text,
        }
        notes = list(state.get("parent_notes") or [])
        notes.append(note)
        state["parent_notes"] = notes[-MAX_NOTES:]
        self._append_parent_log(
            state,
            child_id=child["id"],
            who=label,
            action="parent_note",
            detail=clean_text,
        )
        self._save(state)
        return dict(note)

    def parent_log(self, *, child_id: Any = None, limit: int = 100) -> List[Dict[str, Any]]:
        try:
            count = max(1, min(int(limit), MAX_LOG))
        except (TypeError, ValueError):
            count = 100
        ident = _clean(child_id, 64)
        rows = list(self._load()["log"])
        if ident:
            rows = [row for row in rows if row.get("child_id") == ident]
        return [dict(row) for row in reversed(rows[-count:])]

    def child_view(self, child_id: Any) -> Dict[str, Any]:
        state = self._load()
        child = self._child(state, child_id)
        quests = [
            {
                "id": row.get("id"),
                "title": row.get("title"),
                "steps": list(row.get("steps") or []),
                "completed_steps": list(row.get("completed_steps") or []),
                "status": row.get("status"),
                "parent_approved": bool(row.get("parent_approved")),
                "safety_note": row.get("safety_note"),
            }
            for row in state["quests"]
            if row.get("child_id") == child["id"]
            and row.get("status") in ("open", "waiting_for_parent", "approved")
        ]
        return {
            "id": child["id"],
            "name": child["name"],
            "age_band": child["age_band"],
            "active": bool(child["active"]),
            "boundaries": child.get("boundaries", ""),
            "emergency_contact": child.get("emergency_contact", ""),
            "meeting_place": child.get("meeting_place", ""),
            "quests": quests,
            "safety_note": SAFETY_NOTE,
            "note": "Ask your adult for help. This page has no chat and no location tracking.",
        }

    # -- reads and safety -------------------------------------------------
    def status(self) -> Dict[str, Any]:
        state = self._load()
        children = state["children"]
        quests = state["quests"]
        return {
            "children": len(children),
            "active_children": sum(1 for row in children if row.get("active")),
            "quests": len(quests),
            "open_quests": sum(1 for row in quests if row.get("status") == "open"),
            "waiting_for_parent": sum(1 for row in quests if row.get("status") == "waiting_for_parent"),
            "approved_quests": sum(1 for row in quests if row.get("status") == "approved"),
            "parent_notes": len(state["parent_notes"]),
            "default_quests": [dict(row) for row in DEFAULT_QUESTS],
            "privacy_note": PRIVACY_NOTE,
            "limits": LIMITS,
        }

    def safety(self) -> Dict[str, Any]:
        return {
            "why": (
                "Children can get hurt near water, roads, fires, tools, wildlife or "
                "unknown people, and heat or cold can make them ill. A simple plan "
                "helps a child know who to find and how to get help."
            ),
            "recognize": (
                "A child is alone, lost, overheated, very cold, hurt, or near a "
                "hazard; a child was bitten or scratched by an animal; a child "
                "swallowed something unknown."
            ),
            "safe_procedure": (
                "A parent or guardian sets the safe area, boundaries, emergency "
                "contact and family meeting place, and practices the plan with the "
                "child. Children stay with their adult, never approach wildlife, "
                "water, roads, fires, tools or unknown people, stop and find a "
                "trusted adult if anything feels unsafe, wear weather-appropriate "
                "clothing and drink only safe water. For suspected poisoning, "
                "call Poison Help; wash bites or scratches with soap and water."
            ),
            "stop_and_get_help": (
                "Stop the activity and find a trusted adult. Call local emergency "
                "services if a child is lost, in danger, badly hurt or having "
                "trouble breathing. Call Poison Help for a suspected poisoning."
            ),
            "sources": source_records(SAFETY_SOURCES),
        }

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SAFETY_SOURCES)

    # -- formatting -------------------------------------------------------
    def format_child(self, child: Mapping[str, Any]) -> str:
        lines = [
            f"Child {child.get('id', '')}: {child.get('name', '')} (age {child.get('age_band', '')})",
            "Status: " + ("on" if child.get("active") else "off"),
        ]
        if child.get("parent_label"):
            lines.append("Parent label: " + str(child["parent_label"]))
        if child.get("boundaries"):
            lines.append("Boundaries: " + str(child["boundaries"]))
        if child.get("emergency_contact"):
            lines.append("Emergency contact: " + str(child["emergency_contact"]))
        if child.get("meeting_place"):
            lines.append("Meeting place: " + str(child["meeting_place"]))
        return "\n".join(lines)

    def format_quest(self, quest: Mapping[str, Any]) -> str:
        lines = [f"Quest {quest.get('id', '')}: {quest.get('title', '')} ({quest.get('status', '')})"]
        done = set(quest.get("completed_steps") or [])
        for index, step in enumerate(quest.get("steps") or [], start=1):
            mark = "x" if index in done else " "
            lines.append(f"  [{mark}] {index}. {step}")
        if quest.get("safety_note"):
            lines.append("  Safety: " + str(quest["safety_note"]))
        return "\n".join(lines)

    def format_log(self, rows: Sequence[Mapping[str, Any]]) -> str:
        if not rows:
            return "No parent-visible activity yet."
        lines = []
        for row in rows:
            who = row.get("who") or "family"
            lines.append(f"{row.get('at', '')} [{who}] {row.get('action', '')}: {row.get('detail', '')}")
        return "\n".join(lines)

    def format_status(self, data: Mapping[str, Any]) -> str:
        return (
            f"Children: {data.get('children', 0)} ({data.get('active_children', 0)} on)\n"
            f"Quests: {data.get('quests', 0)} open={data.get('open_quests', 0)} "
            f"waiting={data.get('waiting_for_parent', 0)} approved={data.get('approved_quests', 0)}\n"
            + PRIVACY_NOTE
        )


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "setup-child",
            "enable-child",
            "disable-child",
            "children",
            "child-show",
            "child-view",
            "quest-add",
            "quest-start",
            "quest-list",
            "quest-show",
            "quest-tick",
            "quest-approve",
            "parent-note",
            "parent-log",
            "status",
            "safety",
            "sources",
        ],
        help="child explorer action (default: status)",
    )
    parser.add_argument("value", nargs="?", default="", help="child/quest id, name or text")
    parser.add_argument("--child", default="", help="child id")
    parser.add_argument("--name", default="", help="child name")
    parser.add_argument("--age-band", dest="age_band", default="6-8", help="4-5, 6-8 or 9-12")
    parser.add_argument("--parent", default="", help="parent or guardian label")
    parser.add_argument("--consent", action="store_true", help="parent or guardian explicit consent")
    parser.add_argument("--boundaries", default="", help="safe area and family boundaries")
    parser.add_argument("--emergency-contact", dest="emergency_contact", default="", help="emergency contact")
    parser.add_argument("--meeting-place", dest="meeting_place", default="", help="family meeting place")
    parser.add_argument("--quest", default="", help="quest id or default quest id")
    parser.add_argument("--title", default="", help="parent quest title")
    parser.add_argument("--step-text", dest="step_text", action="append", default=None, help="quest step line (repeatable)")
    parser.add_argument("--step", type=int, default=None, help="quest step number to tick")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--text", default="", help="parent note text")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    explorer = ChildExplorer(workspace)
    action = getattr(args, "action", "status") or "status"
    as_json = bool(getattr(args, "json", False))
    value = _clean(getattr(args, "value", ""), MAX_TEXT)
    child_ref = _clean(getattr(args, "child", ""), 64) or value
    quest_ref = _clean(getattr(args, "quest", ""), 64) or value
    parent_label = _clean(getattr(args, "parent", ""), MAX_NAME)
    try:
        if action == "setup-child":
            child = explorer.setup_child(
                getattr(args, "name", "") or value,
                age_band=getattr(args, "age_band", "6-8"),
                parent_label=parent_label,
                consent=bool(getattr(args, "consent", False)),
                boundaries=getattr(args, "boundaries", ""),
                emergency_contact=getattr(args, "emergency_contact", ""),
                meeting_place=getattr(args, "meeting_place", ""),
            )
            if as_json:
                _print_json({"ok": True, "child": child, **child})
            else:
                print(explorer.format_child(child))
            return 0
        if action == "enable-child":
            data = explorer.enable_child(child_ref, consent=bool(getattr(args, "consent", False)))
            if as_json:
                _print_json({"ok": True, "child": data})
            else:
                print(explorer.format_child(data))
            return 0
        if action == "disable-child":
            data = explorer.disable_child(child_ref)
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(data["message"])
            return 0
        if action == "children":
            rows = explorer.list_children()
            if as_json:
                _print_json({"children": rows})
            else:
                print("\n".join(explorer.format_child(row) for row in rows) if rows else "No child profiles yet.")
            return 0
        if action == "child-show":
            data = explorer.show_child(child_ref)
            if as_json:
                _print_json({"child": data, **data})
            else:
                print(explorer.format_child(data))
            return 0
        if action == "child-view":
            data = explorer.child_view(child_ref)
            if as_json:
                _print_json(data)
            else:
                print(f"Hi {data.get('name', '')}! Quests:")
                for quest in data.get("quests") or []:
                    print(explorer.format_quest(quest))
                print(data.get("safety_note", ""))
            return 0
        if action == "quest-add":
            steps = getattr(args, "step_text", None)
            quest = explorer.add_quest(
                child_ref,
                getattr(args, "title", "") or value,
                steps=steps,
                parent_label=parent_label,
                safety_note=getattr(args, "note", ""),
            )
            if as_json:
                _print_json({"ok": True, "quest": quest, **quest})
            else:
                print(explorer.format_quest(quest))
            return 0
        if action == "quest-start":
            quest = explorer.start_default_quest(child_ref, quest_ref)
            if as_json:
                _print_json({"ok": True, "quest": quest, **quest})
            else:
                print(explorer.format_quest(quest))
            return 0
        if action == "quest-list":
            rows = explorer.list_quests(child_ref or None)
            if as_json:
                _print_json({"quests": rows})
            else:
                print("\n".join(explorer.format_quest(row) for row in rows) if rows else "No quests yet.")
            return 0
        if action == "quest-show":
            quest = explorer.show_quest(quest_ref)
            if as_json:
                _print_json({"quest": quest, **quest})
            else:
                print(explorer.format_quest(quest))
            return 0
        if action == "quest-tick":
            if getattr(args, "step", None) is None:
                print("Add --step NUMBER for the quest step.")
                return 2
            quest = explorer.tick_quest(quest_ref, args.step, note=getattr(args, "note", ""))
            if as_json:
                _print_json({"ok": True, "quest": quest, **quest})
            else:
                print(explorer.format_quest(quest))
            return 0
        if action == "quest-approve":
            quest = explorer.parent_approve(quest_ref, parent_label=parent_label, note=getattr(args, "note", ""))
            if as_json:
                _print_json({"ok": True, "quest": quest, **quest})
            else:
                print(explorer.format_quest(quest))
                print("Parent approved.")
            return 0
        if action == "parent-note":
            note = explorer.parent_note(child_ref, getattr(args, "text", "") or value, parent_label=parent_label)
            if as_json:
                _print_json({"ok": True, "note": note, **note})
            else:
                print("Parent note saved for the parent log.")
            return 0
        if action == "parent-log":
            rows = explorer.parent_log(child_id=_clean(getattr(args, "child", ""), 64) or None)
            if as_json:
                _print_json({"log": rows, "privacy_note": PRIVACY_NOTE})
            else:
                print(explorer.format_log(rows))
            return 0
        if action == "status":
            data = explorer.status()
            if as_json:
                _print_json(data)
            else:
                print(explorer.format_status(data))
            return 0
        if action == "safety":
            data = explorer.safety()
            if as_json:
                _print_json(data)
            else:
                print(data["safe_procedure"])
                print("Stop and get help: " + data["stop_and_get_help"])
                for source in data["sources"]:
                    print(f"- {source['publisher']}: {source['title']} ({source['url']})")
            return 0
        if action == "sources":
            rows = explorer.sources()
            if as_json:
                _print_json({"sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}: {row['title']} ({row['url']})")
            return 0
        print("Unknown child explorer action.")
        return 2
    except ExplorerRefused as exc:
        if as_json:
            _print_json({"ok": False, "error": str(exc)})
        else:
            print(f"Refused: {exc}")
        return 1
    except (ExplorerError, OSError) as exc:
        if as_json:
            _print_json({"ok": False, "error": str(exc)})
        else:
            print(f"Child explorer could not finish: {exc}")
        return 2


__all__ = [
    "AGE_BANDS",
    "ChildExplorer",
    "DEFAULT_QUESTS",
    "ExplorerError",
    "ExplorerRefused",
    "LIMITS",
    "PRIVACY_NOTE",
    "add_arguments",
    "handle_cli",
]
