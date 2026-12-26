"""Swarm: local team search mapping, sequential tasks and coordinated assignment.

Mapping comes first: a team draws a simple grid, marks cells and adds markers.
Then tasks can be assigned one at a time (sequential) or across several
consenting team members (coordinated).  This is a local planning ledger for
people and phones.  It does not control drones or robots, does not track live
locations, and does not call emergency services.

Limits, stated plainly:

* Emergency services lead real searches.  OffGrid does not guarantee a search
  or rescue and does not give medical advice.
* Never send a person into flood water, a damaged structure, smoke, a gas leak,
  a downed power line or any hazard.  Call local emergency services instead.
* Unit names, map notes and tasks stay local and unencrypted.  Only consenting
  team members should receive them.
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .field_log import FieldLogError, record as log_record
from .field_sources import format_safety_text, source_records
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "swarm.json"
SCHEMA_VERSION = 1
MAX_MAPS = 50
MAX_UNITS = 200
MAX_TASKS = 500
MAX_MARKERS = 200
MAX_CELLS = 2500
MAX_TEXT = 500
MAX_NAME = 120

CELL_STATUSES = ("unknown", "searched", "cleared", "needs_help", "hazard", "safe", "blocked")
MARKER_KINDS = ("note", "need", "hazard", "found", "unit")
ROLES = ("searcher", "mapper", "relay", "helper")
TASK_STATUSES = ("open", "in_progress", "done", "blocked", "needs_help")
OUTCOMES = ("done", "blocked", "needs_help")

LIMITS = (
    "OffGrid does not control drones or robots, does not track live locations, "
    "does not call emergency services and does not guarantee a search or "
    "rescue. It records a local grid map and an assignment plan. Emergency "
    "services lead real searches. Never enter flood water, a damaged "
    "structure, smoke, a gas leak, a downed power line or any other hazard; "
    "call local emergency services from a safe place."
)

PRIVACY_NOTE = (
    "Unit names, map notes and tasks stay local and unencrypted. Share them "
    "only with team members who consent. OffGrid has no cloud sync and no live "
    "location tracking."
)

CONSENT_NOTE = (
    "A unit is a person or phone that agrees to take part. OffGrid needs "
    "explicit consent before a unit can be assigned tasks. Consent can be "
    "revoked at any time; revocation returns unfinished tasks to the open list."
)

SOURCE_IDS = (
    "ready-plan",
    "ready-water",
    "ready-power-outages",
    "nws-flood",
    "nws-heat",
    "nws-cold",
    "cdc-co",
    "redcross-generator-safety",
    "medlineplus-first-aid",
    "osha-fall-protection-1910-28",
)


class SwarmError(ValueError):
    """Bad input or state that cannot be used."""


class SwarmRefused(ValueError):
    """A safety or consent rule refused the action."""


# ---------------------------------------------------------------------------
# validation and small helpers
# ---------------------------------------------------------------------------
def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).replace("\x00", " ").split())
    return text[:limit].strip()


def _require_text(value: Any, label: str, limit: int = MAX_TEXT) -> str:
    text = _clean(value, limit)
    if not text:
        raise SwarmError(f"{label} is required")
    return text


def _whole(value: Any, label: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool):
        raise SwarmError(f"{label} must be a whole number from {minimum} to {maximum}")
    if isinstance(value, float) and not value.is_integer():
        raise SwarmError(f"{label} must be a whole number from {minimum} to {maximum}")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise SwarmError(f"{label} must be a whole number from {minimum} to {maximum}") from None
    if number < minimum or number > maximum:
        raise SwarmError(f"{label} must be a whole number from {minimum} to {maximum}")
    return number


def _number(value: Any, label: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool):
        raise SwarmError(f"{label} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise SwarmError(f"{label} must be a number") from None
    if not math.isfinite(number) or number < minimum or number > maximum:
        raise SwarmError(f"{label} must be between {minimum:g} and {maximum:g}")
    return round(number, 2)


def _state_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _empty_state() -> Dict[str, Any]:
    return {"version": SCHEMA_VERSION, "maps": [], "units": [], "tasks": []}


def _load_state(root: Path) -> Dict[str, Any]:
    raw = read_private_json(root, _state_path(root))
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    for key, cap in (("maps", MAX_MAPS), ("units", MAX_UNITS), ("tasks", MAX_TASKS)):
        rows = raw.get(key) if isinstance(raw.get(key), list) else []
        state[key] = [dict(row) for row in rows if isinstance(row, Mapping)][-cap:]
    for item in state["maps"]:
        cells = item.get("cells") if isinstance(item.get("cells"), Mapping) else {}
        item["cells"] = {str(k): dict(v) for k, v in cells.items() if isinstance(v, Mapping)}
        item["markers"] = [
            dict(row) for row in (item.get("markers") or []) if isinstance(row, Mapping)
        ][-MAX_MARKERS:]
        try:
            cols = int(item.get("cols") or 8)
        except (TypeError, ValueError):
            cols = 8
        try:
            rows = int(item.get("rows") or 8)
        except (TypeError, ValueError):
            rows = 8
        item["cols"] = max(1, min(50, cols))
        item["rows"] = max(1, min(50, rows))
    return state


def _save_state(root: Path, state: Mapping[str, Any]) -> None:
    path = _state_path(root)
    if not safe_state_path(root, path):
        raise SwarmError("the swarm state path is not safe to write")
    write_private_json(
        root,
        path,
        state,
        error_cls=SwarmError,
        invalid_message="the swarm state path is not safe to write",
        failure_prefix="the swarm state could not be saved",
    )


# ---------------------------------------------------------------------------
# safety content
# ---------------------------------------------------------------------------
def _block(
    hazard: str,
    *,
    why: str,
    recognize: str,
    safe_procedure: str,
    stop_and_get_help: str,
    source_ids: Sequence[str] = SOURCE_IDS,
) -> Dict[str, Any]:
    return {
        "hazard": hazard,
        "why": why,
        "recognize": recognize,
        "safe_procedure": safe_procedure,
        "stop_and_get_help": stop_and_get_help,
        "sources": source_records(source_ids),
    }


def _consent_safety() -> Dict[str, Any]:
    return _block(
        "consent_required",
        why=(
            "A search or mapping plan can send a person into new places. Only a "
            "person or phone that agrees to take part should get tasks."
        ),
        recognize=(
            "A unit has no recorded consent, consent was revoked, or its role or "
            "limits were never discussed."
        ),
        safe_procedure=(
            "Ask each person for explicit consent before adding them. Agree on "
            "the search area, check-in times, hazards and when to stop. Revoke "
            "consent at any time; unfinished tasks return to the open list."
        ),
        stop_and_get_help=(
            "Stop if anyone is unsure or pressured. Call local emergency "
            "services for a real emergency and let trained responders lead."
        ),
        source_ids=("ready-plan", "ready-water"),
    )


def _hazard_task_safety() -> Dict[str, Any]:
    return _block(
        "hazard_cell",
        why=(
            "A hazard or blocked cell can contain flood water, a damaged "
            "structure, smoke, a gas leak, a downed power line or another danger "
            "that can hurt or kill a searcher."
        ),
        recognize=(
            "The map cell is marked hazard or blocked, or the area has moving "
            "water, downed lines, fire, smoke, a gas smell, sagging walls or "
            "unsafe ground."
        ),
        safe_procedure=(
            "Do not assign a person to the cell. Keep everyone out and mark the "
            "cell hazard or blocked. Report the danger to local emergency "
            "services and let trained responders decide what to do."
        ),
        stop_and_get_help=(
            "Call local emergency services from a safe place for fire, smoke, "
            "gas, a downed power line, a trapped or injured person, or any "
            "danger you cannot safely handle."
        ),
        source_ids=(
            "ready-plan",
            "nws-flood",
            "osha-fall-protection-1910-28",
            "cdc-co",
            "ready-power-outages",
        ),
    )


def _needs_help_safety() -> Dict[str, Any]:
    return _block(
        "needs_help",
        why=(
            "A team member or person being searched for may be hurt, trapped or "
            "in danger. Untrained search effort can make an injury worse."
        ),
        recognize=(
            "A task is marked needs_help, someone cannot answer a check-in, or "
            "you see an injury, a trapped person or an unsafe scene."
        ),
        safe_procedure=(
            "Stop the search in that area. Call local emergency services from a "
            "safe place and give the map cell and landmarks. Keep other units "
            "out of the hazard. Do not move an injured person unless there is "
            "immediate danger such as fire or rising water. Stay on the line "
            "and follow dispatcher instructions."
        ),
        stop_and_get_help=(
            "Call local emergency services now. Do not enter water, smoke, a "
            "damaged structure or near a downed power line. Follow dispatcher "
            "first-aid instructions."
        ),
        source_ids=(
            "medlineplus-first-aid",
            "ready-plan",
            "ready-water",
            "nws-heat",
            "nws-cold",
            "cdc-co",
            "redcross-generator-safety",
            "nws-flood",
        ),
    )


def _general_safety() -> Dict[str, Any]:
    return _block(
        "search_and_mapping",
        why=(
            "Search and mapping teams can meet flood water, storm damage, heat, "
            "cold, carbon monoxide, trips and falls. Real searches are led by "
            "trained emergency responders."
        ),
        recognize=(
            "Moving or standing water, downed power lines, smoke or fire, a gas "
            "smell, a damaged structure, extreme heat or cold, or a team member "
            "who is missing a check-in or does not look well."
        ),
        safe_procedure=(
            "Make a plan and check-in times, use consenting units only, work in "
            "pairs, mark hazards on the grid and keep people out of hazard "
            "cells. Never walk or drive into flood water. Carry water and a "
            "light. Use a generator only outdoors at least 20 feet from doors, "
            "windows and attached garages, and never indoors or in a garage. "
            "Watch heat and cold and stop for anyone who looks unwell."
        ),
        stop_and_get_help=(
            "Call local emergency services from a safe place for fire, smoke, "
            "gas, a downed power line, a missing or injured person, or any "
            "emergency. Follow dispatcher instructions. OffGrid does not call "
            "for you and does not guarantee a rescue."
        ),
    )


# ---------------------------------------------------------------------------
# planner
# ---------------------------------------------------------------------------
class SwarmPlanner:
    """Local map, unit, task and assignment ledger."""

    def __init__(self, root: Any, *, clock: Optional[Callable[[], float]] = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return utc_stamp(self.clock)

    def _load(self) -> Dict[str, Any]:
        return _load_state(self.root)

    def _save(self, state: Mapping[str, Any]) -> None:
        _save_state(self.root, state)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        try:
            log_record(self.root, category, "swarm", title, detail, meta=meta, clock=self.clock)
        except FieldLogError:
            pass
        except Exception:  # noqa: BLE001 - logging must not block a safety action
            pass

    @staticmethod
    def _find_map(state: Mapping[str, Any], ref: Any) -> Dict[str, Any]:
        text = _clean(ref, 64)
        if not text:
            raise SwarmError("map id or name is required")
        low = text.casefold()
        for row in state["maps"]:
            if row.get("id") == text or str(row.get("name", "")).casefold() == low:
                return row
        raise SwarmError(f"map not found: {text}")

    @staticmethod
    def _find_unit(state: Mapping[str, Any], ref: Any) -> Dict[str, Any]:
        text = _clean(ref, 64)
        if not text:
            raise SwarmError("unit id or name is required")
        low = text.casefold()
        for row in state["units"]:
            if row.get("id") == text or str(row.get("name", "")).casefold() == low:
                return row
        raise SwarmError(f"unit not found: {text}")

    @staticmethod
    def _find_task(state: Mapping[str, Any], ref: Any) -> Dict[str, Any]:
        text = _clean(ref, 64)
        if not text:
            raise SwarmError("task id is required")
        for row in state["tasks"]:
            if row.get("id") == text:
                return row
        raise SwarmError(f"task not found: {text}")

    @staticmethod
    def _cell(state: Mapping[str, Any], map_row: Mapping[str, Any], row: int, col: int) -> Dict[str, Any]:
        key = f"{row},{col}"
        cells = map_row.setdefault("cells", {})
        current = cells.get(key)
        if not isinstance(current, Mapping):
            current = {"row": row, "col": col, "status": "unknown", "label": "", "note": "", "at": ""}
        return dict(current)

    @staticmethod
    def _cell_status(map_row: Mapping[str, Any], row: int, col: int) -> str:
        raw = (map_row.get("cells") or {}).get(f"{row},{col}")
        if isinstance(raw, Mapping) and raw.get("status") in CELL_STATUSES:
            return str(raw["status"])
        return "unknown"

    def _require_active_unit(self, unit: Mapping[str, Any]) -> None:
        if not unit.get("consent") or unit.get("revoked") or not unit.get("available", True):
            raise SwarmRefused(
                "this unit has no active consent. Add a consenting unit or restore consent first."
            )

    # -- mapping first ------------------------------------------------------
    def map_create(
        self,
        name: Any,
        *,
        cols: Any = 8,
        rows: Any = 8,
        cell_size: Any = 10.0,
        unit_label: Any = "grid units",
        note: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        clean_name = _require_text(name, "map name", MAX_NAME)
        if any(str(item.get("name", "")).casefold() == clean_name.casefold() for item in state["maps"]):
            raise SwarmError("a map with that name already exists")
        if len(state["maps"]) >= MAX_MAPS:
            raise SwarmError(f"the map list is full ({MAX_MAPS}); keep using existing maps")
        cols_n = _whole(cols, "columns", 1, 50)
        rows_n = _whole(rows, "rows", 1, 50)
        size = _number(cell_size, "cell size", 0.1, 1000.0)
        now = self._now()
        map_row = {
            "id": uuid.uuid4().hex[:10],
            "name": clean_name,
            "cols": cols_n,
            "rows": rows_n,
            "cell_size": size,
            "unit_label": _clean(unit_label, 40) or "grid units",
            "cells": {},
            "markers": [],
            "note": _clean(note, MAX_TEXT),
            "created_at": now,
        }
        state["maps"].append(map_row)
        self._save(state)
        self._log("action", "Swarm map created", f"{clean_name} ({rows_n}x{cols_n})", map_id=map_row["id"])
        return self._map_view(map_row)

    def map_list(self) -> List[Dict[str, Any]]:
        state = self._load()
        return [
            {
                "id": row["id"],
                "name": row["name"],
                "cols": row["cols"],
                "rows": row["rows"],
                "cell_size": row["cell_size"],
                "unit_label": row.get("unit_label", "grid units"),
                "marked_cells": len(row.get("cells") or {}),
                "markers": len(row.get("markers") or []),
                "created_at": row.get("created_at", ""),
            }
            for row in state["maps"]
        ]

    @staticmethod
    def _map_view(map_row: Mapping[str, Any]) -> Dict[str, Any]:
        cols = int(map_row.get("cols") or 8)
        rows = int(map_row.get("rows") or 8)
        cells = map_row.get("cells") if isinstance(map_row.get("cells"), Mapping) else {}
        counts = {status: 0 for status in CELL_STATUSES}
        grid: List[List[str]] = []
        for r in range(rows):
            line: List[str] = []
            for c in range(cols):
                raw = cells.get(f"{r},{c}")
                status = raw.get("status") if isinstance(raw, Mapping) else "unknown"
                if status not in CELL_STATUSES:
                    status = "unknown"
                line.append(str(status))
                counts[str(status)] += 1
            grid.append(line)
        out = dict(map_row)
        out["cells"] = {str(k): copy.deepcopy(v) for k, v in cells.items()}
        out["markers"] = copy.deepcopy(list(map_row.get("markers") or []))
        out["grid"] = grid
        out["counts"] = counts
        return out

    def map_show(self, ref: Any) -> Dict[str, Any]:
        state = self._load()
        return self._map_view(self._find_map(state, ref))

    def brief(self, map_ref: Any) -> Dict[str, Any]:
        """Return a local, printable handoff brief for one map."""
        state = self._load()
        map_row = self._find_map(state, map_ref)
        view = self._map_view(map_row)
        map_id = map_row["id"]
        units_by_id = {
            str(unit.get("id")): unit for unit in state["units"] if unit.get("id")
        }

        def task_row(task: Mapping[str, Any]) -> Dict[str, Any]:
            r = int(task.get("row") or 0)
            c = int(task.get("col") or 0)
            unit = units_by_id.get(str(task.get("assigned_unit") or ""))
            return {
                "id": task.get("id", ""),
                "label": task.get("label", ""),
                "row": r,
                "col": c,
                "priority": task.get("priority", 1),
                "role": task.get("role", ""),
                "status": task.get("status", "open"),
                "minutes": task.get("minutes", 10.0),
                "note": task.get("note", ""),
                "assigned_unit": task.get("assigned_unit", ""),
                "assigned_unit_name": unit.get("name", "") if isinstance(unit, Mapping) else "",
                "hazard_cell": self._cell_status(map_row, r, c) in ("hazard", "blocked"),
            }

        map_tasks = [task for task in state["tasks"] if task.get("map_id") == map_id]
        ordered = sorted(map_tasks, key=self._task_key)
        open_tasks = [task_row(task) for task in ordered if task.get("status") == "open"]
        active_tasks = [
            task_row(task) for task in ordered if task.get("status") == "in_progress"
        ]
        hazard_cells: List[Dict[str, Any]] = []
        needs_help_cells: List[Dict[str, Any]] = []
        cells = map_row.get("cells") if isinstance(map_row.get("cells"), Mapping) else {}
        for cell in cells.values():
            if not isinstance(cell, Mapping):
                continue
            status = str(cell.get("status") or "unknown")
            if status in ("hazard", "blocked"):
                hazard_cells.append(
                    {
                        "row": int(cell.get("row") or 0),
                        "col": int(cell.get("col") or 0),
                        "status": status,
                        "label": cell.get("label", ""),
                        "note": cell.get("note", ""),
                    }
                )
            elif status == "needs_help":
                needs_help_cells.append(
                    {
                        "row": int(cell.get("row") or 0),
                        "col": int(cell.get("col") or 0),
                        "status": status,
                        "label": cell.get("label", ""),
                        "note": cell.get("note", ""),
                    }
                )
        hazard_cells.sort(key=lambda row: (row["row"], row["col"]))
        needs_help_cells.sort(key=lambda row: (row["row"], row["col"]))
        consenting_units = sorted(
            (
                {"id": unit.get("id", ""), "name": unit.get("name", ""), "role": unit.get("role", "")}
                for unit in state["units"]
                if unit.get("consent")
                and not unit.get("revoked")
                and unit.get("available", True)
            ),
            key=lambda row: str(row["name"]).casefold(),
        )
        status_counts: Dict[str, int] = {status: 0 for status in TASK_STATUSES}
        for task in map_tasks:
            status = str(task.get("status") or "")
            if status in status_counts:
                status_counts[status] += 1
        return {
            "ok": True,
            "map_id": map_id,
            "name": map_row.get("name", ""),
            "rows": map_row.get("rows", 0),
            "cols": map_row.get("cols", 0),
            "cell_size": map_row.get("cell_size", 0),
            "unit_label": map_row.get("unit_label", "grid units"),
            "cell_counts": view["counts"],
            "hazard_cells": hazard_cells,
            "needs_help_cells": needs_help_cells,
            "open_tasks": open_tasks,
            "active_tasks": active_tasks,
            "consenting_units": consenting_units,
            "markers": view["markers"],
            "task_counts": status_counts,
            "open_hazard_task_ids": [row["id"] for row in open_tasks if row["hazard_cell"]],
            "as_of": self._now(),
            "note": (
                "Local brief only. OffGrid does not send messages, track live "
                "locations or control drones. Confirm each person is safe and "
                "consenting before they move."
            ),
            "limits": LIMITS,
            "safety": _general_safety(),
        }

    def cell_mark(
        self,
        map_ref: Any,
        row: Any,
        col: Any,
        status: Any,
        *,
        label: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        map_row = self._find_map(state, map_ref)
        r = _whole(row, "row", 0, int(map_row["rows"]) - 1)
        c = _whole(col, "column", 0, int(map_row["cols"]) - 1)
        status_text = _clean(status, 30).lower()
        if status_text not in CELL_STATUSES:
            raise SwarmError("cell status must be one of: " + ", ".join(CELL_STATUSES))
        now = self._now()
        cell = {
            "row": r,
            "col": c,
            "status": status_text,
            "label": _clean(label, MAX_NAME),
            "note": _clean(note, MAX_TEXT),
            "at": now,
        }
        map_row.setdefault("cells", {})[f"{r},{c}"] = cell
        # Keep a hard cap on stored cells; the grid itself is capped at 2500.
        if len(map_row["cells"]) > MAX_CELLS:
            raise SwarmError("map cell storage is full")
        self._save(state)
        self._log(
            "action",
            "Swarm cell marked",
            f"{map_row['name']} cell {r},{c} = {status_text}",
            map_id=map_row["id"],
            row=r,
            col=c,
            status=status_text,
        )
        return {
            "ok": True,
            "map_id": map_row["id"],
            "cell": copy.deepcopy(cell),
            "counts": self._map_view(map_row)["counts"],
        }

    def marker_add(
        self,
        map_ref: Any,
        row: Any,
        col: Any,
        label: Any,
        *,
        kind: Any = "note",
        note: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        map_row = self._find_map(state, map_ref)
        r = _whole(row, "row", 0, int(map_row["rows"]) - 1)
        c = _whole(col, "column", 0, int(map_row["cols"]) - 1)
        kind_text = _clean(kind, 20).lower()
        if kind_text not in MARKER_KINDS:
            raise SwarmError("marker kind must be one of: " + ", ".join(MARKER_KINDS))
        now = self._now()
        marker = {
            "id": uuid.uuid4().hex[:10],
            "row": r,
            "col": c,
            "label": _require_text(label, "marker label", MAX_NAME),
            "kind": kind_text,
            "note": _clean(note, MAX_TEXT),
            "at": now,
        }
        markers = map_row.setdefault("markers", [])
        if len(markers) >= MAX_MARKERS:
            raise SwarmError(f"the marker list is full ({MAX_MARKERS})")
        markers.append(marker)
        self._save(state)
        self._log(
            "action",
            "Swarm marker added",
            f"{map_row['name']} marker {marker['label']} at {r},{c}",
            map_id=map_row["id"],
            marker_id=marker["id"],
        )
        return {"ok": True, "map_id": map_row["id"], "marker": copy.deepcopy(marker)}

    # -- units --------------------------------------------------------------
    def unit_add(
        self,
        name: Any,
        *,
        role: Any = "searcher",
        consent: Any = False,
        note: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        clean_name = _require_text(name, "unit name", MAX_NAME)
        if any(str(item.get("name", "")).casefold() == clean_name.casefold() for item in state["units"]):
            raise SwarmError("a unit with that name already exists")
        if len(state["units"]) >= MAX_UNITS:
            raise SwarmError(f"the unit list is full ({MAX_UNITS})")
        role_text = _clean(role, 20).lower()
        if role_text not in ROLES:
            raise SwarmError("role must be one of: " + ", ".join(ROLES))
        if consent is not True:
            raise SwarmRefused(
                "unit consent is required. Ask the person or phone owner first, then add the unit with --consent."
            )
        now = self._now()
        unit = {
            "id": uuid.uuid4().hex[:10],
            "name": clean_name,
            "role": role_text,
            "consent": True,
            "revoked": False,
            "available": True,
            "note": _clean(note, MAX_TEXT),
            "added_at": now,
            "consented_at": now,
        }
        state["units"].append(unit)
        self._save(state)
        self._log("action", "Swarm unit added", f"{clean_name} ({role_text}) with consent", unit_id=unit["id"])
        return copy.deepcopy(unit)

    def unit_list(self) -> List[Dict[str, Any]]:
        return copy.deepcopy(self._load()["units"])

    def unit_show(self, ref: Any) -> Dict[str, Any]:
        return copy.deepcopy(self._find_unit(self._load(), ref))

    def unit_brief(self, ref: Any) -> Dict[str, Any]:
        """Return a local handoff brief for one consenting or revoked unit."""
        state = self._load()
        unit = self._find_unit(state, ref)
        maps_by_id = {
            str(map_row.get("id")): map_row for map_row in state["maps"] if map_row.get("id")
        }
        active_tasks: List[Dict[str, Any]] = []
        hazard_cells: List[Dict[str, Any]] = []
        seen_maps: List[str] = []
        for task in sorted(state["tasks"], key=self._task_key):
            if task.get("status") != "in_progress" or task.get("assigned_unit") != unit["id"]:
                continue
            map_row = maps_by_id.get(str(task.get("map_id") or ""))
            r = int(task.get("row") or 0)
            c = int(task.get("col") or 0)
            map_id = str(task.get("map_id") or "")
            cells = map_row.get("cells") if isinstance(map_row, Mapping) else {}
            cell = cells.get(f"{r},{c}") if isinstance(cells, Mapping) else None
            active_tasks.append(
                {
                    "id": task.get("id", ""),
                    "label": task.get("label", ""),
                    "map_id": map_id,
                    "map_name": map_row.get("name", "") if isinstance(map_row, Mapping) else "",
                    "row": r,
                    "col": c,
                    "priority": task.get("priority", 1),
                    "minutes": task.get("minutes", 10.0),
                    "role": task.get("role", ""),
                    "note": task.get("note", ""),
                    "cell_status": str(cell.get("status") or "unknown") if isinstance(cell, Mapping) else "unknown",
                    "hazard_cell": bool(
                        isinstance(map_row, Mapping) and self._cell_status(map_row, r, c) in ("hazard", "blocked")
                    ),
                }
            )
            if isinstance(map_row, Mapping) and map_id not in seen_maps:
                seen_maps.append(map_id)
                map_cells = map_row.get("cells") if isinstance(map_row.get("cells"), Mapping) else {}
                for item in map_cells.values():
                    if not isinstance(item, Mapping):
                        continue
                    if str(item.get("status") or "unknown") in ("hazard", "blocked"):
                        hazard_cells.append(
                            {
                                "map_id": map_id,
                                "map_name": map_row.get("name", ""),
                                "row": int(item.get("row") or 0),
                                "col": int(item.get("col") or 0),
                                "status": str(item.get("status") or "hazard"),
                                "label": item.get("label", ""),
                            }
                        )
        hazard_cells.sort(key=lambda row: (row["map_name"], row["row"], row["col"]))
        active = bool(
            unit.get("consent")
            and not unit.get("revoked")
            and unit.get("available", True)
        )
        return {
            "ok": True,
            "unit": {
                "id": unit.get("id", ""),
                "name": unit.get("name", ""),
                "role": unit.get("role", ""),
                "consent": bool(unit.get("consent")),
                "revoked": bool(unit.get("revoked")),
                "available": bool(unit.get("available", True)),
                "active": active,
            },
            "active_tasks": active_tasks,
            "task_count": len(active_tasks),
            "hazard_cells": hazard_cells,
            "messages_sent": 0,
            "as_of": self._now(),
            "note": (
                "Local unit brief only. OffGrid does not send messages, track "
                "live locations or control drones. The person must still consent "
                "and follow the incident commander."
            ),
            "limits": LIMITS,
            "safety": _general_safety(),
        }

    def unit_revoke(self, ref: Any, *, reason: Any = "") -> Dict[str, Any]:
        state = self._load()
        unit = self._find_unit(state, ref)
        now = self._now()
        unit["consent"] = False
        unit["revoked"] = True
        unit["available"] = False
        unit["revoked_at"] = now
        unit["revoke_reason"] = _clean(reason, MAX_TEXT)
        released: List[str] = []
        for task in state["tasks"]:
            if task.get("status") == "in_progress" and task.get("assigned_unit") == unit["id"]:
                task["status"] = "open"
                task["assigned_unit"] = ""
                task["released_at"] = now
                task["release_reason"] = "unit consent revoked"
                released.append(task["id"])
        self._save(state)
        self._log(
            "decision",
            "Swarm unit consent revoked",
            f"{unit['name']}: released {len(released)} task(s)",
            unit_id=unit["id"],
        )
        return {"ok": True, "unit": copy.deepcopy(unit), "released_tasks": released}

    def unit_reconsent(self, ref: Any, *, consent: Any = False) -> Dict[str, Any]:
        if consent is not True:
            raise SwarmRefused("restoring a unit needs explicit consent again. Use --consent after asking.")
        state = self._load()
        unit = self._find_unit(state, ref)
        now = self._now()
        unit["consent"] = True
        unit["revoked"] = False
        unit["available"] = True
        unit["consented_at"] = now
        unit["revoked_at"] = ""
        self._save(state)
        self._log("decision", "Swarm unit consent restored", unit["name"], unit_id=unit["id"])
        return {"ok": True, "unit": copy.deepcopy(unit)}

    # -- tasks --------------------------------------------------------------
    def task_add(
        self,
        map_ref: Any,
        label: Any,
        *,
        row: Any,
        col: Any,
        priority: Any = 1,
        minutes: Any = 10.0,
        role: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        map_row = self._find_map(state, map_ref)
        r = _whole(row, "row", 0, int(map_row["rows"]) - 1)
        c = _whole(col, "column", 0, int(map_row["cols"]) - 1)
        clean_label = _require_text(label, "task label", MAX_NAME)
        priority_n = _whole(priority, "priority", 1, 5)
        minutes_n = _number(minutes, "minutes", 1.0, 240.0)
        role_text = _clean(role, 20).lower()
        if role_text and role_text not in ROLES:
            raise SwarmError("task role must be blank or one of: " + ", ".join(ROLES))
        if self._cell_status(map_row, r, c) in ("hazard", "blocked"):
            raise SwarmRefused(
                "this cell is marked hazard or blocked. Do not assign a person there. "
                "Call local emergency services for the danger and keep the area clear."
            )
        if len(state["tasks"]) >= MAX_TASKS:
            raise SwarmError(f"the task list is full ({MAX_TASKS})")
        now = self._now()
        task = {
            "id": uuid.uuid4().hex[:10],
            "map_id": map_row["id"],
            "label": clean_label,
            "row": r,
            "col": c,
            "priority": priority_n,
            "minutes": minutes_n,
            "role": role_text,
            "note": _clean(note, MAX_TEXT),
            "status": "open",
            "assigned_unit": "",
            "created_at": now,
            "completed_at": "",
        }
        state["tasks"].append(task)
        self._save(state)
        self._log("action", "Swarm task added", f"{clean_label} at {r},{c}", task_id=task["id"], map_id=map_row["id"])
        return copy.deepcopy(task)

    def task_list(self, map_ref: Any = "", *, status: Any = "") -> List[Dict[str, Any]]:
        state = self._load()
        status_text = _clean(status, 20).lower()
        if status_text and status_text not in TASK_STATUSES:
            raise SwarmError("task status must be one of: " + ", ".join(TASK_STATUSES))
        map_id = ""
        if _clean(map_ref, 64):
            map_id = self._find_map(state, map_ref)["id"]
        rows = [
            copy.deepcopy(task)
            for task in state["tasks"]
            if (not map_id or task.get("map_id") == map_id)
            and (not status_text or task.get("status") == status_text)
        ]
        return rows

    def task_show(self, ref: Any) -> Dict[str, Any]:
        return copy.deepcopy(self._find_task(self._load(), ref))

    @staticmethod
    def _task_key(task: Mapping[str, Any]) -> Tuple[int, int, int, str, str]:
        return (
            -int(task.get("priority") or 1),
            int(task.get("row") or 0),
            int(task.get("col") or 0),
            str(task.get("created_at") or ""),
            str(task.get("id") or ""),
        )

    def _task_hazard(self, map_row: Mapping[str, Any], task: Mapping[str, Any]) -> bool:
        return self._cell_status(map_row, int(task["row"]), int(task["col"])) in ("hazard", "blocked")

    # -- sequential ---------------------------------------------------------
    def plan_sequential(self, map_ref: Any, *, unit_id: Any) -> Dict[str, Any]:
        state = self._load()
        map_row = self._find_map(state, map_ref)
        unit = self._find_unit(state, unit_id)
        self._require_active_unit(unit)
        map_id = map_row["id"]
        active = next(
            (
                task
                for task in state["tasks"]
                if task.get("map_id") == map_id and task.get("status") == "in_progress"
            ),
            None,
        )
        if active is not None:
            return {
                "mode": "sequential",
                "assigned": False,
                "active_task_id": active["id"],
                "active_unit_id": active.get("assigned_unit", ""),
                "message": "Finish the active task first. Only one task runs at a time in sequential mode.",
                "note": "Local assignment plan only. No live tracking or drone control.",
            }
        candidates = [
            task
            for task in state["tasks"]
            if task.get("map_id") == map_id
            and task.get("status") == "open"
            and not self._task_hazard(map_row, task)
        ]
        if not candidates:
            return {
                "mode": "sequential",
                "assigned": False,
                "active_task_id": "",
                "active_unit_id": "",
                "message": "No open tasks can be assigned. Mark new cells or add tasks.",
                "note": "Local assignment plan only. No live tracking or drone control.",
            }
        task = sorted(candidates, key=self._task_key)[0]
        task["status"] = "in_progress"
        task["assigned_unit"] = unit["id"]
        task["assigned_at"] = self._now()
        self._save(state)
        self._log("decision", "Swarm sequential task assigned", f"{task['label']} -> {unit['name']}", task_id=task["id"])
        return {
            "mode": "sequential",
            "assigned": True,
            "active_task_id": task["id"],
            "unit_id": unit["id"],
            "unit_name": unit["name"],
            "task": copy.deepcopy(task),
            "message": f"Assigned {task['label']} to {unit['name']}. Confirm the person is safe and consenting before they move.",
            "note": "Local assignment plan only. No live tracking or drone control.",
        }

    # -- coordinated --------------------------------------------------------
    def plan_coordinated(self, map_ref: Any, *, unit_ids: Any = None) -> Dict[str, Any]:
        state = self._load()
        map_row = self._find_map(state, map_ref)
        map_id = map_row["id"]
        conflicts: List[Dict[str, str]] = []
        if unit_ids is None or (isinstance(unit_ids, str) and not unit_ids.strip()):
            requested = list(state["units"])
        elif isinstance(unit_ids, str):
            requested = [self._find_unit(state, part.strip()) for part in unit_ids.split(",") if part.strip()]
        elif isinstance(unit_ids, Sequence):
            requested = [self._find_unit(state, part) for part in unit_ids]
        else:
            raise SwarmError("unit_ids must be a list or comma-separated text")
        eligible: List[Dict[str, Any]] = []
        seen_units: set = set()
        for unit in requested:
            if unit["id"] in seen_units:
                continue
            seen_units.add(unit["id"])
            if not unit.get("consent") or unit.get("revoked") or not unit.get("available", True):
                conflicts.append(
                    {
                        "type": "unit_not_consented",
                        "detail": f"{unit['name']} has no active consent and was skipped.",
                    }
                )
                continue
            eligible.append(unit)
        if not eligible:
            raise SwarmRefused(
                "no consenting available units. Ask for explicit consent before planning assignments."
            )

        open_tasks = [
            task
            for task in state["tasks"]
            if task.get("map_id") == map_id and task.get("status") == "open"
        ]
        ordered_tasks = sorted(open_tasks, key=self._task_key)
        blocked_tasks = [task for task in ordered_tasks if self._task_hazard(map_row, task)]
        for task in blocked_tasks:
            conflicts.append(
                {
                    "type": "hazard_cell",
                    "detail": f"Task {task['id']} at {task['row']},{task['col']} is in a hazard or blocked cell and was not assigned.",
                }
            )
        candidates = [task for task in ordered_tasks if task not in blocked_tasks]
        # Seed with tasks already in progress so a second unit is never sent to
        # the same cell during a coordinated call.
        in_progress = [
            task
            for task in state["tasks"]
            if task.get("map_id") == map_id and task.get("status") == "in_progress"
        ]
        assigned_task_ids: set = {task["id"] for task in in_progress}
        assigned_cells: set = {f"{task['row']},{task['col']}" for task in in_progress}
        assignments: List[Dict[str, Any]] = []
        busy_count = 0
        now = self._now()
        for unit in eligible:
            busy = next(
                (
                    task
                    for task in state["tasks"]
                    if task.get("map_id") == map_id
                    and task.get("status") == "in_progress"
                    and task.get("assigned_unit") == unit["id"]
                ),
                None,
            )
            if busy is not None:
                busy_count += 1
                conflicts.append(
                    {
                        "type": "unit_busy",
                        "detail": f"{unit['name']} already has task {busy['id']} in progress and was skipped.",
                    }
                )
                continue
            chosen: Optional[Dict[str, Any]] = None
            for task in candidates:
                if task["id"] in assigned_task_ids:
                    continue
                cell_key = f"{task['row']},{task['col']}"
                if cell_key in assigned_cells:
                    conflicts.append(
                        {
                            "type": "same_cell",
                            "detail": f"Task {task['id']} at {cell_key} was left open; another unit is already planned for that cell.",
                        }
                    )
                    continue
                required_role = str(task.get("role") or "")
                if required_role and required_role != unit["role"]:
                    conflicts.append(
                        {
                            "type": "role_mismatch",
                            "detail": f"Task {task['id']} needs role {required_role}; {unit['name']} is {unit['role']}.",
                        }
                    )
                    continue
                chosen = task
                break
            if chosen is None:
                continue
            cell_key = f"{chosen['row']},{chosen['col']}"
            chosen["status"] = "in_progress"
            chosen["assigned_unit"] = unit["id"]
            chosen["assigned_at"] = now
            assigned_task_ids.add(chosen["id"])
            assigned_cells.add(cell_key)
            assignments.append(
                {
                    "unit_id": unit["id"],
                    "unit_name": unit["name"],
                    "task_id": chosen["id"],
                    "label": chosen["label"],
                    "row": chosen["row"],
                    "col": chosen["col"],
                    "priority": chosen["priority"],
                }
            )
        unassigned = [
            task["id"]
            for task in candidates
            if task["id"] not in assigned_task_ids
        ]
        if unassigned and (len(assignments) + busy_count) >= len(eligible):
            conflicts.append(
                {
                    "type": "limited_units",
                    "detail": "More open tasks remain than consenting available units. Add units or run another plan later.",
                }
            )
        if assignments:
            self._save(state)
        self._log(
            "decision",
            "Swarm coordinated plan made",
            f"{map_row['name']}: {len(assignments)} assignment(s), {len(unassigned)} open task(s) left",
            map_id=map_id,
            assignments=len(assignments),
        )
        return {
            "mode": "coordinated",
            "map_id": map_id,
            "assignments": assignments,
            "unassigned_tasks": unassigned,
            "conflicts": conflicts,
            "note": "Local assignment plan only. No live tracking or drone control. Confirm each person is safe and consenting before they move.",
        }

    # -- task outcomes ------------------------------------------------------
    def task_complete(
        self,
        task_ref: Any,
        unit_ref: Any,
        *,
        outcome: Any = "done",
        note: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        task = self._find_task(state, task_ref)
        unit = self._find_unit(state, unit_ref)
        outcome_text = _clean(outcome, 20).lower()
        if outcome_text not in OUTCOMES:
            raise SwarmError("outcome must be one of: " + ", ".join(OUTCOMES))
        if task.get("status") != "in_progress":
            raise SwarmRefused("this task is not in progress. Assign it before completing it.")
        if task.get("assigned_unit") != unit["id"]:
            raise SwarmRefused("this task is assigned to a different unit.")
        if not unit.get("consent") or unit.get("revoked"):
            raise SwarmRefused("this unit no longer has active consent.")
        map_row = self._find_map(state, task["map_id"])
        now = self._now()
        cell_key = f"{int(task['row'])},{int(task['col'])}"
        cell = self._cell(state, map_row, int(task["row"]), int(task["col"]))
        alert: Optional[Dict[str, Any]] = None
        if outcome_text == "needs_help":
            task["status"] = "needs_help"
            alert = _needs_help_safety()
            cell.update({"status": "needs_help", "note": _clean(note, MAX_TEXT) or cell.get("note", ""), "at": now})
            map_row.setdefault("cells", {})[cell_key] = cell
            task["completed_at"] = now
            task["outcome_note"] = _clean(note, MAX_TEXT)
            category = "alert"
        elif outcome_text == "blocked":
            task["status"] = "blocked"
            task["completed_at"] = now
            task["outcome_note"] = _clean(note, MAX_TEXT)
            category = "notice"
        else:
            task["status"] = "done"
            task["completed_at"] = now
            task["outcome_note"] = _clean(note, MAX_TEXT)
            if cell.get("status") == "unknown":
                cell.update({"status": "searched", "note": _clean(note, MAX_TEXT) or cell.get("note", ""), "at": now})
                map_row.setdefault("cells", {})[cell_key] = cell
            category = "action"
        self._save(state)
        self._log(
            category,
            "Swarm task completed" if outcome_text != "needs_help" else "Swarm task needs help",
            f"{task['label']} -> {outcome_text} by {unit['name']}",
            task_id=task["id"],
            outcome=outcome_text,
        )
        result: Dict[str, Any] = {
            "ok": outcome_text != "needs_help",
            "task": copy.deepcopy(task),
            "unit_id": unit["id"],
            "outcome": outcome_text,
            "message": (
                "Task marked complete. Mark the map cell searched if needed."
                if outcome_text == "done"
                else "Task marked blocked. Note the reason and do not enter the area."
                if outcome_text == "blocked"
                else "STOP AND GET HELP. Call local emergency services from a safe place."
            ),
            "limits": LIMITS,
        }
        if alert is not None:
            result["alert"] = alert
            result["safety"] = copy.deepcopy(alert)
        else:
            result["safety"] = _general_safety()
        return result

    def task_release(self, task_ref: Any, *, unit_ref: Any) -> Dict[str, Any]:
        state = self._load()
        task = self._find_task(state, task_ref)
        unit = self._find_unit(state, unit_ref)
        if task.get("status") != "in_progress" or task.get("assigned_unit") != unit["id"]:
            raise SwarmRefused("only the assigned unit can release an in-progress task.")
        task["status"] = "open"
        task["assigned_unit"] = ""
        task["released_at"] = self._now()
        self._save(state)
        self._log("action", "Swarm task released", f"{task['label']} returned to open", task_id=task["id"])
        return {"ok": True, "task": copy.deepcopy(task), "message": "Task returned to the open list."}

    # -- summary, safety and sources ---------------------------------------
    def status(self) -> Dict[str, Any]:
        state = self._load()
        counts = {status: 0 for status in TASK_STATUSES}
        for task in state["tasks"]:
            status = task.get("status")
            if status in counts:
                counts[str(status)] += 1
        return {
            "ok": True,
            "maps": len(state["maps"]),
            "units": len(state["units"]),
            "consenting_units": len(
                [u for u in state["units"] if u.get("consent") and not u.get("revoked")]
            ),
            "tasks": len(state["tasks"]),
            "task_counts": counts,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": _general_safety(),
        }

    def safety(self) -> Dict[str, Any]:
        return _general_safety()

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    # -- plain formatters ---------------------------------------------------
    def format_map(self, data: Mapping[str, Any]) -> str:
        lines = [
            f"Map {data.get('name', '')} [{data.get('id', '')}] {data.get('rows')}x{data.get('cols')} "
            f"cells, {data.get('cell_size')} {data.get('unit_label', 'grid units')} each",
        ]
        for index, line in enumerate(data.get("grid") or []):
            row = " ".join(str(cell)[:8].ljust(8) for cell in line)
            lines.append(f"  row {index}: {row}")
        counts = data.get("counts") or {}
        lines.append("Cells: " + ", ".join(f"{key}={value}" for key, value in counts.items()))
        markers = data.get("markers") or []
        if markers:
            lines.append("Markers:")
            for marker in markers:
                lines.append(
                    f"  - {marker['kind']} at {marker['row']},{marker['col']}: {marker['label']}"
                )
        if data.get("note"):
            lines.append("Note: " + str(data["note"]))
        lines.append("Limits: " + LIMITS)
        return "\n".join(lines)

    def format_plan(self, data: Mapping[str, Any]) -> str:
        lines = [f"Swarm {data.get('mode', 'plan')} plan:"]
        assignments = data.get("assignments") or []
        if data.get("assigned"):
            task = data.get("task") or {}
            lines.append(
                f"  Assigned {task.get('label', '')} [{task.get('id', '')}] at "
                f"{task.get('row')},{task.get('col')} to {data.get('unit_name', data.get('unit_id', ''))}"
            )
        for row in assignments:
            lines.append(
                f"  {row['unit_name']} -> {row['label']} [{row['task_id']}] at {row['row']},{row['col']} "
                f"priority {row['priority']}"
            )
        if data.get("message"):
            lines.append(str(data["message"]))
        if data.get("unassigned_tasks"):
            lines.append("Left open: " + ", ".join(data["unassigned_tasks"]))
        for conflict in data.get("conflicts") or []:
            lines.append(f"Conflict ({conflict.get('type')}): {conflict.get('detail')}")
        lines.append("Note: " + str(data.get("note", "Local assignment plan only.")))
        lines.append("Safety: " + _general_safety()["safe_procedure"])
        lines.append("Limits: " + LIMITS)
        return "\n".join(lines)

    def format_brief(self, data: Mapping[str, Any]) -> str:
        lines = [
            f"Swarm brief: {data.get('name', '')} [{data.get('map_id', '')}] "
            f"{data.get('rows', 0)}x{data.get('cols', 0)} cells, {data.get('cell_size', 0)} "
            f"{data.get('unit_label', 'grid units')} each."
        ]
        counts = data.get("cell_counts") or {}
        lines.append("Cells: " + ", ".join(f"{key}={value}" for key, value in counts.items()))
        lines.append("Open tasks:")
        open_tasks = data.get("open_tasks") or []
        if not open_tasks:
            lines.append("  None")
        for row in open_tasks:
            role = f" role={row['role']}" if row.get("role") else ""
            warning = " [HAZARD CELL - do not assign]" if row.get("hazard_cell") else ""
            lines.append(
                f"  - P{row.get('priority', 1)} {row.get('label', '')} [{row.get('id', '')}] "
                f"at {row.get('row')},{row.get('col')}{role}{warning}"
            )
        lines.append("In progress:")
        active = data.get("active_tasks") or []
        if not active:
            lines.append("  None")
        for row in active:
            who = row.get("assigned_unit_name") or row.get("assigned_unit") or "unassigned"
            lines.append(
                f"  - {who} -> {row.get('label', '')} [{row.get('id', '')}] at {row.get('row')},{row.get('col')}"
            )
        lines.append("Hazard or blocked cells:")
        hazards = data.get("hazard_cells") or []
        if not hazards:
            lines.append("  None marked")
        for row in hazards:
            lines.append(
                f"  - {row.get('status', 'hazard')} at {row.get('row')},{row.get('col')}: "
                f"{row.get('label', '') or row.get('note', '')}"
            )
        if data.get("needs_help_cells"):
            lines.append("Needs help cells (call local emergency services from a safe place):")
            for row in data["needs_help_cells"]:
                lines.append(f"  - {row.get('row')},{row.get('col')}: {row.get('note', '') or row.get('label', '')}")
        lines.append("Consenting available units:")
        units = data.get("consenting_units") or []
        if not units:
            lines.append("  None")
        for row in units:
            lines.append(f"  - {row.get('name', '')} [{row.get('id', '')}] role={row.get('role', '')}")
        if data.get("markers"):
            lines.append("Markers:")
            for marker in data["markers"]:
                lines.append(
                    f"  - {marker.get('kind', 'note')} at {marker.get('row')},{marker.get('col')}: {marker.get('label', '')}"
                )
        lines.append(str(data.get("note", "")))
        lines.append("Limits: " + str(data.get("limits", LIMITS)))
        safety_text = format_safety_text(data.get("safety"))
        if safety_text:
            lines.append(safety_text)
        return "\n".join(lines)

    def format_unit_brief(self, data: Mapping[str, Any]) -> str:
        unit = data.get("unit") or {}
        lines = [
            f"Swarm unit brief: {unit.get('name', '')} [{unit.get('id', '')}] "
            f"role={unit.get('role', '')} active={'yes' if unit.get('active') else 'no'} "
            f"consent={'yes' if unit.get('consent') else 'no'} revoked={'yes' if unit.get('revoked') else 'no'}"
        ]
        lines.append("Active tasks:")
        tasks = data.get("active_tasks") or []
        if not tasks:
            lines.append("  None")
        for row in tasks:
            warning = " [HAZARD CELL - stop and get help]" if row.get("hazard_cell") else ""
            lines.append(
                f"  - P{row.get('priority', 1)} {row.get('label', '')} [{row.get('id', '')}] "
                f"on {row.get('map_name', '') or row.get('map_id', '')} at {row.get('row')},{row.get('col')} "
                f"(cell {row.get('cell_status', 'unknown')}){warning}"
            )
            if row.get("note"):
                lines.append(f"    Note: {row.get('note')}")
        lines.append("Hazard or blocked cells on task maps:")
        hazards = data.get("hazard_cells") or []
        if not hazards:
            lines.append("  None marked")
        for row in hazards:
            lines.append(
                f"  - {row.get('map_name', '') or row.get('map_id', '')} {row.get('status', 'hazard')} "
                f"at {row.get('row')},{row.get('col')}: {row.get('label', '')}"
            )
        lines.append(str(data.get("note", "")))
        lines.append("Limits: " + str(data.get("limits", LIMITS)))
        safety_text = format_safety_text(data.get("safety"))
        if safety_text:
            lines.append(safety_text)
        return "\n".join(lines)

    def format_status(self, data: Mapping[str, Any]) -> str:
        counts = data.get("task_counts") or {}
        return (
            f"Swarm status: {data.get('maps', 0)} map(s), {data.get('units', 0)} unit(s) "
            f"({data.get('consenting_units', 0)} consenting), {data.get('tasks', 0)} task(s): "
            + ", ".join(f"{key}={value}" for key, value in counts.items())
            + "\nLimits: "
            + LIMITS
        )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
ACTIONS = (
    "map-create",
    "map-list",
    "map-show",
    "brief",
    "cell-mark",
    "marker-add",
    "unit-add",
    "unit-list",
    "unit-show",
    "unit-brief",
    "unit-revoke",
    "unit-reconsent",
    "task-add",
    "task-list",
    "task-show",
    "plan-sequential",
    "plan-coordinated",
    "task-complete",
    "task-release",
    "status",
    "safety",
    "sources",
)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=list(ACTIONS),
        help="map, unit, task, plan, status, safety or sources action",
    )
    parser.add_argument("value", nargs="?", default="", help="map, unit or task id, or a name or label")
    parser.add_argument("--map", dest="map_ref", default="", help="map id or name")
    parser.add_argument("--name", default="", help="map or unit name")
    parser.add_argument("--cols", type=int, default=8, help="map columns 1 to 50 (default 8)")
    parser.add_argument("--rows", type=int, default=8, help="map rows 1 to 50 (default 8)")
    parser.add_argument("--cell-size", dest="cell_size", type=float, default=10.0, help="cell size (default 10)")
    parser.add_argument("--unit-label", dest="unit_label", default="grid units", help="cell size label")
    parser.add_argument("--row", type=int, default=0, help="zero-based row (default 0)")
    parser.add_argument("--col", type=int, default=0, help="zero-based column (default 0)")
    parser.add_argument(
        "--cell-status",
        dest="cell_status",
        default="unknown",
        help="cell status: " + ", ".join(CELL_STATUSES),
    )
    parser.add_argument(
        "--task-status",
        dest="task_status",
        default="",
        help="filter task list by status (optional)",
    )
    parser.add_argument("--label", default="", help="task or marker label")
    parser.add_argument("--kind", default="note", help="marker kind: " + ", ".join(MARKER_KINDS))
    parser.add_argument("--role", default="", help="unit role (default searcher) or optional task role")
    parser.add_argument("--consent", action="store_true", help="explicit consent for a unit")
    parser.add_argument("--priority", type=int, default=1, help="task priority 1 to 5 (default 1)")
    parser.add_argument("--minutes", type=float, default=10.0, help="task minutes 1 to 240 (default 10)")
    parser.add_argument("--unit", dest="unit_ref", default="", help="unit id or name")
    parser.add_argument("--units", default="", help="comma-separated unit ids or names for coordinated plan")
    parser.add_argument("--task", dest="task_ref", default="", help="task id")
    parser.add_argument("--outcome", default="done", help="task outcome: done, blocked or needs_help")
    parser.add_argument("--reason", default="", help="reason for revocation or release")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def _fail(message: str, as_json: bool, code: int) -> int:
    if as_json:
        _print_json({"ok": False, "error": message})
    else:
        print(message)
    return code


def handle_cli(args: argparse.Namespace) -> int:
    as_json = bool(getattr(args, "json", False))
    action = str(getattr(args, "action", "status") or "status")
    value = str(getattr(args, "value", "") or "").strip()
    root = Path(getattr(args, "workspace", ".") or ".").expanduser()
    planner = SwarmPlanner(root)
    try:
        if action == "sources":
            rows = planner.sources()
            if as_json:
                _print_json({"ok": True, "sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        if action == "safety":
            data = planner.safety()
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print("Hazard: " + data["hazard"])
                print("Why: " + data["why"])
                print("Recognize: " + data["recognize"])
                print("Safe procedure: " + data["safe_procedure"])
                print("Stop and get help: " + data["stop_and_get_help"])
                print("Limits: " + LIMITS)
            return 0
        if action == "status":
            data = planner.status()
            if as_json:
                _print_json(data)
            else:
                print(planner.format_status(data))
            return 0
        if action == "map-create":
            name = str(getattr(args, "name", "") or "").strip() or value
            if not name:
                return _fail('Use: offgrid swarm map-create "Oak Street" --cols 8 --rows 8', as_json, 2)
            data = planner.map_create(
                name,
                cols=getattr(args, "cols", 8),
                rows=getattr(args, "rows", 8),
                cell_size=getattr(args, "cell_size", 10.0),
                unit_label=getattr(args, "unit_label", "grid units"),
                note=getattr(args, "note", ""),
            )
            if as_json:
                _print_json({"ok": True, "map": data, **data})
            else:
                print(planner.format_map(data))
            return 0
        if action == "map-list":
            rows = planner.map_list()
            if as_json:
                _print_json({"ok": True, "maps": rows, "count": len(rows)})
            else:
                if not rows:
                    print("No swarm maps saved yet.")
                for row in rows:
                    print(
                        f"- {row['id']}  {row['name']}  {row['rows']}x{row['cols']}  "
                        f"marked={row['marked_cells']} markers={row['markers']}"
                    )
            return 0
        if action == "map-show":
            ref = str(getattr(args, "map_ref", "") or "").strip() or value
            if not ref:
                return _fail("Use: offgrid swarm map-show MAP_ID", as_json, 2)
            data = planner.map_show(ref)
            if as_json:
                _print_json({"ok": True, "map": data, **data})
            else:
                print(planner.format_map(data))
            return 0
        if action == "brief":
            ref = str(getattr(args, "map_ref", "") or "").strip() or value
            if not ref:
                return _fail("Use: offgrid swarm brief MAP_ID", as_json, 2)
            data = planner.brief(ref)
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(planner.format_brief(data))
            return 0
        if action == "cell-mark":
            ref = str(getattr(args, "map_ref", "") or "").strip() or value
            if not ref:
                return _fail("Use: offgrid swarm cell-mark MAP_ID --row 0 --col 1 --cell-status hazard", as_json, 2)
            data = planner.cell_mark(
                ref,
                getattr(args, "row", 0),
                getattr(args, "col", 0),
                getattr(args, "cell_status", "unknown"),
                label=getattr(args, "label", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                _print_json({"ok": True, **data})
            else:
                cell = data["cell"]
                print(f"Marked cell {cell['row']},{cell['col']} as {cell['status']}.")
            return 0
        if action == "marker-add":
            ref = str(getattr(args, "map_ref", "") or "").strip() or value
            label = str(getattr(args, "label", "") or "").strip() or str(getattr(args, "name", "") or "").strip()
            if not ref or not label:
                return _fail("Use: offgrid swarm marker-add MAP_ID --row 0 --col 1 --label \"Gate\" --kind note", as_json, 2)
            data = planner.marker_add(
                ref,
                getattr(args, "row", 0),
                getattr(args, "col", 0),
                label,
                kind=getattr(args, "kind", "note"),
                note=getattr(args, "note", ""),
            )
            if as_json:
                _print_json({"ok": True, **data})
            else:
                marker = data["marker"]
                print(f"Added {marker['kind']} marker {marker['label']} at {marker['row']},{marker['col']}.")
            return 0
        if action == "unit-add":
            name = str(getattr(args, "name", "") or "").strip() or value
            if not name:
                return _fail('Use: offgrid swarm unit-add "Sam" --role searcher --consent', as_json, 2)
            data = planner.unit_add(
                name,
                role=str(getattr(args, "role", "") or "").strip() or "searcher",
                consent=bool(getattr(args, "consent", False)),
                note=getattr(args, "note", ""),
            )
            if as_json:
                _print_json({"ok": True, "unit": data, **data})
            else:
                print(f"Added unit {data['name']} [{data['id']}] role={data['role']} with consent.")
            return 0
        if action == "unit-list":
            rows = planner.unit_list()
            if as_json:
                _print_json({"ok": True, "units": rows, "count": len(rows)})
            else:
                if not rows:
                    print("No swarm units saved yet.")
                for row in rows:
                    print(
                        f"- {row['id']}  {row['name']}  role={row['role']}  "
                        f"consent={row['consent']}  revoked={row['revoked']}"
                    )
            return 0
        if action == "unit-show":
            ref = str(getattr(args, "unit_ref", "") or "").strip() or value
            if not ref:
                return _fail("Use: offgrid swarm unit-show UNIT_ID", as_json, 2)
            data = planner.unit_show(ref)
            if as_json:
                _print_json({"ok": True, "unit": data, **data})
            else:
                print(f"Unit {data['name']} [{data['id']}] role={data['role']} consent={data['consent']} revoked={data['revoked']}")
            return 0
        if action == "unit-brief":
            ref = str(getattr(args, "unit_ref", "") or "").strip() or value
            if not ref:
                return _fail("Use: offgrid swarm unit-brief UNIT_ID", as_json, 2)
            data = planner.unit_brief(ref)
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(planner.format_unit_brief(data))
            return 0
        if action == "unit-revoke":
            ref = str(getattr(args, "unit_ref", "") or "").strip() or value
            if not ref:
                return _fail("Use: offgrid swarm unit-revoke UNIT_ID --reason \"leaving\"", as_json, 2)
            data = planner.unit_revoke(ref, reason=getattr(args, "reason", ""))
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(f"Revoked consent for unit {data['unit']['name']}. Released tasks: {', '.join(data['released_tasks']) or 'none'}.")
            return 0
        if action == "unit-reconsent":
            ref = str(getattr(args, "unit_ref", "") or "").strip() or value
            if not ref:
                return _fail("Use: offgrid swarm unit-reconsent UNIT_ID --consent", as_json, 2)
            data = planner.unit_reconsent(ref, consent=bool(getattr(args, "consent", False)))
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(f"Restored consent for unit {data['unit']['name']}.")
            return 0
        if action == "task-add":
            ref = str(getattr(args, "map_ref", "") or "").strip() or value
            label = str(getattr(args, "label", "") or "").strip() or str(getattr(args, "name", "") or "").strip()
            if not ref or not label:
                return _fail("Use: offgrid swarm task-add MAP_ID \"Check shed\" --row 1 --col 2 --priority 3", as_json, 2)
            data = planner.task_add(
                ref,
                label,
                row=getattr(args, "row", 0),
                col=getattr(args, "col", 0),
                priority=getattr(args, "priority", 1),
                minutes=getattr(args, "minutes", 10.0),
                role=str(getattr(args, "role", "") or "").strip(),
                note=getattr(args, "note", ""),
            )
            if as_json:
                _print_json({"ok": True, "task": data, **data})
            else:
                print(f"Added task {data['label']} [{data['id']}] at {data['row']},{data['col']} priority={data['priority']}.")
            return 0
        if action == "task-list":
            ref = str(getattr(args, "map_ref", "") or "").strip() or value
            rows = planner.task_list(ref, status=getattr(args, "task_status", ""))
            if as_json:
                _print_json({"ok": True, "tasks": rows, "count": len(rows)})
            else:
                if not rows:
                    print("No tasks found.")
                for row in rows:
                    print(
                        f"- {row['id']}  {row['label']}  at {row['row']},{row['col']}  "
                        f"priority={row['priority']}  status={row['status']}"
                    )
            return 0
        if action == "task-show":
            ref = str(getattr(args, "task_ref", "") or "").strip() or value
            if not ref:
                return _fail("Use: offgrid swarm task-show TASK_ID", as_json, 2)
            data = planner.task_show(ref)
            if as_json:
                _print_json({"ok": True, "task": data, **data})
            else:
                print(
                    f"Task {data['label']} [{data['id']}] at {data['row']},{data['col']} "
                    f"status={data['status']} assigned={data['assigned_unit'] or 'none'}"
                )
            return 0
        if action == "plan-sequential":
            ref = str(getattr(args, "map_ref", "") or "").strip() or value
            unit = str(getattr(args, "unit_ref", "") or "").strip()
            if not ref or not unit:
                return _fail("Use: offgrid swarm plan-sequential MAP_ID --unit UNIT_ID", as_json, 2)
            data = planner.plan_sequential(ref, unit_id=unit)
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(planner.format_plan(data))
            return 0
        if action == "plan-coordinated":
            ref = str(getattr(args, "map_ref", "") or "").strip() or value
            if not ref:
                return _fail("Use: offgrid swarm plan-coordinated MAP_ID --units UNIT1,UNIT2", as_json, 2)
            units = str(getattr(args, "units", "") or "").strip() or None
            data = planner.plan_coordinated(ref, unit_ids=units)
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(planner.format_plan(data))
            return 0
        if action == "task-complete":
            task = str(getattr(args, "task_ref", "") or "").strip() or value
            unit = str(getattr(args, "unit_ref", "") or "").strip()
            if not task or not unit:
                return _fail("Use: offgrid swarm task-complete TASK_ID --unit UNIT_ID --outcome done", as_json, 2)
            data = planner.task_complete(
                task,
                unit,
                outcome=getattr(args, "outcome", "done"),
                note=getattr(args, "note", ""),
            )
            if as_json:
                _print_json(data)
            else:
                print(data["message"])
                if data.get("alert"):
                    alert = data["alert"]
                    print("Recognize: " + alert["recognize"])
                    print("Safe procedure: " + alert["safe_procedure"])
                    print("Stop and get help: " + alert["stop_and_get_help"])
            return 0 if data["ok"] else 1
        if action == "task-release":
            task = str(getattr(args, "task_ref", "") or "").strip() or value
            unit = str(getattr(args, "unit_ref", "") or "").strip()
            if not task or not unit:
                return _fail("Use: offgrid swarm task-release TASK_ID --unit UNIT_ID", as_json, 2)
            data = planner.task_release(task, unit_ref=unit)
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(data["message"])
            return 0
        return _fail("Unknown swarm action.", as_json, 2)
    except SwarmRefused as exc:
        return _fail(f"Swarm action refused: {exc}", as_json, 1)
    except SwarmError as exc:
        return _fail(f"Swarm could not finish: {exc}", as_json, 2)
    except OSError as exc:
        return _fail(f"Swarm could not finish: {exc}", as_json, 2)


__all__ = [
    "ACTIONS",
    "CELL_STATUSES",
    "CONSENT_NOTE",
    "LIMITS",
    "MARKER_KINDS",
    "OUTCOMES",
    "PRIVACY_NOTE",
    "ROLES",
    "SwarmError",
    "SwarmPlanner",
    "SwarmRefused",
    "TASK_STATUSES",
    "add_arguments",
    "handle_cli",
]
