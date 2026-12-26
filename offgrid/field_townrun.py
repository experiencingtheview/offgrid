"""Town Run Optimizer: a local, offline errand stop planner.

OffGrid helps order a town run from stops the owner enters.  It uses a simple
nearest-neighbor heuristic with priority and time-window hints.  It has no
maps, traffic feed, road data, GPS or weather service, so it cannot promise a
fastest or shortest route.

Honest limits:

* Everything stays on this machine in ``.offgrid/field/townrun.json``.  There
  is no cloud, account, telemetry or network import.
* Positions are owner-entered x/y grid points, not street addresses or real
  road distances.  Stops without x/y get no travel estimate.
* The route order is a nearest-neighbor heuristic, not an optimization
  guarantee.  Obey traffic laws and check roads, traffic and weather yourself.
* OffGrid does not calculate prices, fuel costs or store inventory.
* This tool is not for emergency response.  Park safely before using the
  device, never drive into flood water, and call local emergency services for
  an emergency.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from .field_log import FieldLogError, record as log_record
from .field_sources import source_records
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "townrun.json"
SCHEMA_VERSION = 1

MAX_NAME = 120
MAX_NOTE = 500
MAX_SIDE = 60
MAX_STOPS = 200
MAX_STOP_MINUTES = 240.0
MAX_TRIP_MINUTES = 1440
MIN_PRIORITY = 1
MAX_PRIORITY = 5
DEFAULT_MINUTES_PER_UNIT = 2.0
MIN_MINUTES_PER_UNIT = 0.1
MAX_MINUTES_PER_UNIT = 60.0
NO_COORD_DISTANCE = 6.0
COORD_LIMIT = 1000.0

SOURCE_IDS: Tuple[str, ...] = (
    "nws-flood",
    "nws-wind",
    "nws-heat",
    "nws-cold",
    "ready-plan",
    "ready-power-outages",
)

LIMITS = (
    "OffGrid has no maps, traffic feed, road data or GPS. Positions are "
    "owner-entered x/y grid points, not real road distances. The plan is a "
    "nearest-neighbor heuristic, not a guaranteed fastest or shortest route. "
    "Obey traffic laws and check roads, traffic and weather yourself. OffGrid "
    "has no prices, fuel cost calculator or store inventory claims. Not for "
    "emergency response."
)

PLAN_NOTE = (
    "Nearest-neighbor plan from owner-entered positions. Not a road route or "
    "guarantee. Check roads, traffic and weather yourself."
)

DISTANCE_NOTE = (
    "Distances are owner-entered x/y coordinate units, not road miles. Stops "
    "without x/y add service time only and no travel estimate."
)

TIME_NOTE = (
    "Times are local clock estimates from owner-entered service minutes and "
    "minutes per grid unit. They are not traffic predictions."
)

_ACTIONS = (
    "home-set",
    "stop-add",
    "stop-list",
    "stop-show",
    "stop-done",
    "plan",
    "status",
    "safety",
    "sources",
)
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


class TownRunError(ValueError):
    """A stop, time, position or plan request was not valid."""


def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())[:limit]


def _number(value: Any, label: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool):
        raise TownRunError(f"{label} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise TownRunError(f"{label} must be a number") from None
    if not math.isfinite(number):
        raise TownRunError(f"{label} must be a real number")
    if number < minimum or number > maximum:
        raise TownRunError(f"{label} must be between {minimum:g} and {maximum:g}")
    return round(number, 3)


def _whole(value: Any, label: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool):
        raise TownRunError(f"{label} must be a whole number")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise TownRunError(f"{label} must be a whole number") from None
    if str(number) != str(value).strip() and float(value) != number:
        raise TownRunError(f"{label} must be a whole number")
    if number < minimum or number > maximum:
        raise TownRunError(f"{label} must be between {minimum} and {maximum}")
    return number


def _hhmm(value: Any, label: str) -> Tuple[str, int]:
    text = str(value or "").strip()
    match = _TIME_RE.match(text)
    if not match:
        raise TownRunError(f"{label} must be a 24-hour time like 09:30")
    minutes = int(match.group(1)) * 60 + int(match.group(2))
    return text, minutes


def _format_minutes(total: float) -> str:
    minutes = int(round(total))
    minutes %= 24 * 60
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _distance(first: Mapping[str, Any], second: Mapping[str, Any]) -> Optional[float]:
    if first.get("x") is None or first.get("y") is None:
        return None
    if second.get("x") is None or second.get("y") is None:
        return None
    return math.hypot(float(first["x"]) - float(second["x"]), float(first["y"]) - float(second["y"]))


def _state_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _empty_home() -> Dict[str, Any]:
    return {"name": "Home", "x": 0.0, "y": 0.0, "note": "", "set": False}


def _empty_state() -> Dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "home": _empty_home(),
        "stops": [],
        "last_plan": None,
    }


def _normalize_stop(row: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(row, Mapping):
        return None
    ident = _clean(row.get("id"), 40)
    name = _clean(row.get("name"), MAX_NAME)
    if not ident or not name:
        return None
    x = row.get("x")
    y = row.get("y")
    try:
        clean_x = None if x is None else _number(x, "x", -COORD_LIMIT, COORD_LIMIT)
        clean_y = None if y is None else _number(y, "y", -COORD_LIMIT, COORD_LIMIT)
        priority = _whole(row.get("priority", 1), "priority", MIN_PRIORITY, MAX_PRIORITY)
        minutes = _number(row.get("minutes", 10.0), "minutes", 1.0, MAX_STOP_MINUTES)
    except TownRunError:
        return None
    if (clean_x is None) != (clean_y is None):
        return None
    window_open = _clean(row.get("window_open"), 5)
    window_close = _clean(row.get("window_close"), 5)
    if window_open:
        try:
            window_open, _ = _hhmm(window_open, "window open")
            window_close, _ = _hhmm(window_close, "window close")
        except TownRunError:
            window_open = ""
            window_close = ""
    else:
        window_close = ""
    return {
        "id": ident,
        "name": name,
        "x": clean_x,
        "y": clean_y,
        "side": _clean(row.get("side"), MAX_SIDE),
        "priority": priority,
        "minutes": minutes,
        "window_open": window_open,
        "window_close": window_close,
        "note": _clean(row.get("note"), MAX_NOTE),
        "done": bool(row.get("done")),
        "added_at": _clean(row.get("added_at"), 40),
    }


def _normalize_home(row: Any) -> Dict[str, Any]:
    base = _empty_home()
    if not isinstance(row, Mapping):
        return base
    name = _clean(row.get("name"), MAX_NAME) or "Home"
    try:
        x = _number(row.get("x", 0.0), "home x", -COORD_LIMIT, COORD_LIMIT)
        y = _number(row.get("y", 0.0), "home y", -COORD_LIMIT, COORD_LIMIT)
    except TownRunError:
        x, y = 0.0, 0.0
    base.update(
        {
            "name": name,
            "x": x,
            "y": y,
            "note": _clean(row.get("note"), MAX_NOTE),
            "set": bool(row.get("set")),
        }
    )
    return base


def _normalize_state(raw: Any) -> Dict[str, Any]:
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    state["home"] = _normalize_home(raw.get("home"))
    stops_raw = raw.get("stops") if isinstance(raw.get("stops"), list) else []
    state["stops"] = [
        stop
        for stop in (_normalize_stop(row) for row in stops_raw[-MAX_STOPS:])
        if stop is not None
    ]
    last_plan = raw.get("last_plan")
    state["last_plan"] = dict(last_plan) if isinstance(last_plan, Mapping) else None
    return state


def safety_block() -> Dict[str, Any]:
    """Return the complete road, weather and distracted-driving safety block."""
    return {
        "why": (
            "Using a phone while driving takes your eyes and attention from "
            "the road, and flood water or severe weather can injure or kill. "
            "Six inches of moving water can knock a person down and one foot "
            "can sweep a vehicle away (NWS)."
        ),
        "recognize": (
            "You feel you need to check the phone while driving, water covers "
            "the road, a weather alert is active, or the trip would cross "
            "flood-prone low ground during a storm."
        ),
        "safe_procedure": (
            "Plan the route at home or park safely before using OffGrid. "
            "Check local weather alerts and road conditions before leaving. "
            "Never walk or drive into flood water. Carry water, a phone charger "
            "and a basic emergency kit, tell someone your route, and follow "
            "heat and cold safety steps for the season."
        ),
        "stop_and_get_help": (
            "Do not drive into flood water or past road-closed signs. If you "
            "are in a crash, trapped, or someone is hurt, call local emergency "
            "services. Follow local officials and road closures."
        ),
        "sources": source_records(SOURCE_IDS),
    }


class TownRunPlanner:
    """One workspace's local errand stop list and heuristic route plan."""

    def __init__(self, root: Any, *, clock: Optional[Callable[[], float]] = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock
        self._state = self._load()

    # -- state -------------------------------------------------------------
    def _load(self) -> Dict[str, Any]:
        return _normalize_state(read_private_json(self.root, _state_path(self.root)))

    def _save(self) -> None:
        path = _state_path(self.root)
        if not safe_state_path(self.root, path):
            raise TownRunError("the town run state path is not safe to write")
        write_private_json(
            self.root,
            path,
            self._state,
            error_cls=TownRunError,
            invalid_message="the town run state path is not safe to write",
            failure_prefix="the town run state could not be saved",
        )

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        try:
            log_record(self.root, category, "townrun", title, detail, meta=meta, clock=self.clock)
        except FieldLogError:
            pass

    def _find_stop(self, ref: Any) -> Dict[str, Any]:
        text = _clean(ref, MAX_NAME)
        if not text:
            raise TownRunError("Give a stop id or name. Run: offgrid town-run stop-list")
        for stop in self._state["stops"]:
            if stop["id"] == text:
                return stop
        matches = [stop for stop in self._state["stops"] if stop["name"].casefold() == text.casefold()]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise TownRunError(
                f"More than one stop is named {text!r}. Use the stop id from stop-list."
            )
        raise TownRunError(f"No stop matches {text!r}. Run: offgrid town-run stop-list")

    # -- home and stops ----------------------------------------------------
    def set_home(self, name: Any = "Home", *, x: Any = 0.0, y: Any = 0.0, note: Any = "") -> Dict[str, Any]:
        clean_name = _clean(name, MAX_NAME) or "Home"
        home = {
            "name": clean_name,
            "x": _number(x, "home x", -COORD_LIMIT, COORD_LIMIT),
            "y": _number(y, "home y", -COORD_LIMIT, COORD_LIMIT),
            "note": _clean(note, MAX_NOTE),
            "set": True,
        }
        self._state["home"] = home
        self._save()
        self._log("decision", "Town run home set", f"Home {clean_name!r} at ({home['x']}, {home['y']}).")
        return dict(home)

    def add_stop(
        self,
        name: Any,
        *,
        x: Any = None,
        y: Any = None,
        side: Any = "",
        priority: Any = 1,
        minutes: Any = 10.0,
        window_open: Any = "",
        window_close: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        clean_name = _clean(name, MAX_NAME)
        if not clean_name:
            raise TownRunError("give the stop a name, for example Hardware store")
        if (x is None) != (y is None):
            raise TownRunError("give both x and y, or leave both out")
        clean_x = None if x is None else _number(x, "x", -COORD_LIMIT, COORD_LIMIT)
        clean_y = None if y is None else _number(y, "y", -COORD_LIMIT, COORD_LIMIT)
        clean_priority = _whole(priority, "priority", MIN_PRIORITY, MAX_PRIORITY)
        clean_minutes = _number(minutes, "minutes", 1.0, MAX_STOP_MINUTES)
        open_text = str(window_open or "").strip()
        close_text = str(window_close or "").strip()
        if bool(open_text) != bool(close_text):
            raise TownRunError("give both window open and window close, or leave both out")
        if open_text:
            open_text, open_min = _hhmm(open_text, "window open")
            close_text, close_min = _hhmm(close_text, "window close")
            if close_min <= open_min:
                raise TownRunError("window close must be later than window open on the same day")
        if len(self._state["stops"]) >= MAX_STOPS:
            raise TownRunError(f"the stop list is full ({MAX_STOPS} stops). Mark stops done or use a new workspace.")
        stop = {
            "id": uuid.uuid4().hex[:10],
            "name": clean_name,
            "x": clean_x,
            "y": clean_y,
            "side": _clean(side, MAX_SIDE),
            "priority": clean_priority,
            "minutes": clean_minutes,
            "window_open": open_text,
            "window_close": close_text,
            "note": _clean(note, MAX_NOTE),
            "done": False,
            "added_at": utc_stamp(self.clock),
        }
        self._state["stops"].append(stop)
        self._save()
        self._log(
            "action",
            "Town run stop added",
            f"{clean_name} (priority {clean_priority}, {clean_minutes:g} min).",
            stop_id=stop["id"],
        )
        return dict(stop)

    def list_stops(self) -> List[Dict[str, Any]]:
        return [dict(stop) for stop in self._state["stops"]]

    def show_stop(self, ref: Any) -> Dict[str, Any]:
        return dict(self._find_stop(ref))

    def mark_done(self, ref: Any, *, done: bool = True) -> Dict[str, Any]:
        stop = self._find_stop(ref)
        stop["done"] = bool(done)
        self._save()
        self._log(
            "decision",
            "Town run stop marked done" if done else "Town run stop reopened",
            stop["name"],
            stop_id=stop["id"],
        )
        return dict(stop)

    # -- planning ----------------------------------------------------------
    def plan(
        self,
        *,
        start_time: Any = "09:00",
        max_minutes: Any = None,
        respect_windows: bool = True,
        minutes_per_unit: Any = DEFAULT_MINUTES_PER_UNIT,
    ) -> Dict[str, Any]:
        start_text, start_min = _hhmm(start_time, "start time")
        if max_minutes is not None and str(max_minutes).strip() != "":
            max_allowed: Optional[int] = _whole(max_minutes, "max minutes", 1, MAX_TRIP_MINUTES)
        else:
            max_allowed = None
        per_unit = _number(
            minutes_per_unit,
            "minutes per unit",
            MIN_MINUTES_PER_UNIT,
            MAX_MINUTES_PER_UNIT,
        )
        home = dict(self._state["home"])
        remaining = [dict(stop) for stop in self._state["stops"] if not stop.get("done")]
        ordered: List[Dict[str, Any]] = []
        unscheduled: List[Dict[str, Any]] = []
        total_distance = 0.0
        current: Dict[str, Any] = {"x": home["x"], "y": home["y"]}
        now_min = float(start_min)
        last_side = ""

        def _evaluate(stop: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
            dist = _distance(current, stop)
            travel_min = (dist * per_unit) if dist is not None else 0.0
            arrival = now_min + travel_min
            wait = 0.0
            open_min: Optional[int] = None
            close_min: Optional[int] = None
            if stop.get("window_open"):
                _, open_min = _hhmm(stop["window_open"], "window open")
            if stop.get("window_close"):
                _, close_min = _hhmm(stop["window_close"], "window close")
            if open_min is not None and arrival < open_min:
                wait = float(open_min - arrival)
            service_start = arrival + wait
            departure = service_start + float(stop["minutes"])
            if respect_windows and close_min is not None and departure > close_min:
                return {"reason": "time window cannot be met"}
            if max_allowed is not None and departure - start_min > max_allowed + 1e-9:
                return {"reason": "would exceed maximum minutes"}
            base = dist if dist is not None else NO_COORD_DISTANCE
            base += (MAX_PRIORITY - int(stop["priority"])) * 0.6
            base += (min(wait, 240.0) / 60.0) * 0.8
            if respect_windows and close_min is not None:
                slack = close_min - departure
                if slack <= 90.0:
                    base -= ((90.0 - slack) / 60.0) * 0.8
            if stop.get("side") and last_side and stop["side"].casefold() == last_side.casefold():
                base -= 0.2
            return {
                "stop": stop,
                "distance": dist,
                "travel_min": travel_min,
                "arrival": arrival,
                "wait": wait,
                "service_start": service_start,
                "departure": departure,
                "score": base,
            }

        while remaining:
            feasible: List[Dict[str, Any]] = []
            kept: List[Dict[str, Any]] = []
            for stop in remaining:
                evaluated = _evaluate(stop)
                if evaluated is None:  # pragma: no cover - defensive
                    kept.append(stop)
                    continue
                if "reason" in evaluated:
                    unscheduled.append(
                        {
                            "stop_id": stop["id"],
                            "name": stop["name"],
                            "reason": evaluated["reason"],
                        }
                    )
                    continue
                feasible.append(evaluated)
                kept.append(stop)
            if not feasible:
                break
            chosen = min(
                feasible,
                key=lambda item: (
                    round(float(item["score"]), 6),
                    str(item["stop"]["name"]).casefold(),
                    str(item["stop"]["id"]),
                ),
            )
            stop = chosen["stop"]
            dist = chosen["distance"]
            known = dist is not None
            if known:
                total_distance += float(dist)
            ordered.append(
                {
                    "stop_id": stop["id"],
                    "name": stop["name"],
                    "arrival": _format_minutes(chosen["arrival"]),
                    "departure": _format_minutes(chosen["departure"]),
                    "distance_from_previous": round(float(dist), 2) if known else None,
                    "distance_known": known,
                    "travel_minutes": round(float(chosen["travel_min"]), 1),
                    "wait_minutes": round(float(chosen["wait"]), 1),
                    "service_minutes": stop["minutes"],
                    "priority": stop["priority"],
                    "window_open": stop.get("window_open", ""),
                    "window_close": stop.get("window_close", ""),
                    "note": (
                        "No position entered; service time only, travel not estimated."
                        if not known
                        else ""
                    ),
                }
            )
            now_min = float(chosen["departure"])
            if known and stop.get("x") is not None:
                current = {"x": stop["x"], "y": stop["y"]}
            if stop.get("side"):
                last_side = stop["side"]
            remaining = [row for row in kept if row["id"] != stop["id"]]
            if not remaining:
                break
            # loop continues with the unselected feasible stops

        total_minutes = round(now_min - start_min, 1)
        result: Dict[str, Any] = {
            "start_time": start_text,
            "start_location": home["name"],
            "ordered": ordered,
            "unscheduled": unscheduled,
            "total_minutes": total_minutes,
            "finished_at": _format_minutes(now_min),
            "total_distance_units": round(total_distance, 2),
            "heuristic": True,
            "note": PLAN_NOTE,
            "distance_note": DISTANCE_NOTE,
            "time_note": TIME_NOTE,
            "limits": LIMITS,
            "safety": safety_block(),
            "sources": source_records(SOURCE_IDS),
        }
        self._state["last_plan"] = {
            "planned_at": utc_stamp(self.clock),
            "start_time": start_text,
            "ordered": [item["stop_id"] for item in ordered],
            "total_minutes": total_minutes,
            "total_distance_units": round(total_distance, 2),
            "finished_at": result["finished_at"],
            "unscheduled": list(unscheduled),
        }
        self._save()
        self._log(
            "decision",
            "Town run plan made",
            f"{len(ordered)} stop(s), {total_minutes:g} min estimate, heuristic nearest neighbor.",
            stops=len(ordered),
            unscheduled=len(unscheduled),
        )
        return result

    # -- reads -------------------------------------------------------------
    def status(self) -> Dict[str, Any]:
        stops = self._state["stops"]
        done = sum(1 for stop in stops if stop.get("done"))
        last = self._state.get("last_plan")
        return {
            "configured": bool(self._state["home"].get("set")),
            "home": dict(self._state["home"]),
            "stops": len(stops),
            "undone": len(stops) - done,
            "done": done,
            "last_plan": dict(last) if isinstance(last, Mapping) else None,
            "limits": LIMITS,
            "safety": safety_block(),
            "sources": source_records(SOURCE_IDS),
        }

    def safety(self) -> Dict[str, Any]:
        return safety_block()

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)


# ---------------------------------------------------------------------------
# formatting
# ---------------------------------------------------------------------------
def format_stop(stop: Mapping[str, Any]) -> str:
    position = (
        f"({stop.get('x')}, {stop.get('y')})"
        if stop.get("x") is not None and stop.get("y") is not None
        else "no position"
    )
    parts = [
        f"Stop {stop.get('id', '')}: {stop.get('name', '')}",
        f"  Position: {position}",
        f"  Priority: {stop.get('priority', 1)}  Service: {stop.get('minutes', 10):g} min",
    ]
    if stop.get("side"):
        parts.append(f"  Side: {stop['side']}")
    if stop.get("window_open"):
        parts.append(f"  Window: {stop['window_open']} to {stop['window_close']}")
    parts.append("  Done: " + ("yes" if stop.get("done") else "no"))
    if stop.get("note"):
        parts.append(f"  Note: {stop['note']}")
    return "\n".join(parts)


def format_plan(plan: Mapping[str, Any]) -> str:
    lines = [
        f"Town run plan from {plan.get('start_location', 'Home')} at {plan.get('start_time', '09:00')}",
        "Heuristic nearest-neighbor order. Not a road route or guarantee.",
    ]
    ordered = plan.get("ordered") or []
    if not ordered:
        lines.append("No stops are planned.")
    for index, item in enumerate(ordered, start=1):
        distance = item.get("distance_from_previous")
        dist_text = (
            f"{distance:g} grid units" if item.get("distance_known") and distance is not None else "position unknown"
        )
        extra = []
        if item.get("wait_minutes"):
            extra.append(f"wait {item['wait_minutes']:g} min")
        if item.get("window_close"):
            extra.append(f"window {item.get('window_open')}-{item.get('window_close')}")
        suffix = ("; " + ", ".join(extra)) if extra else ""
        lines.append(
            f"{index}. {item.get('arrival', '')}-{item.get('departure', '')} {item.get('name', '')} "
            f"(travel {dist_text}{suffix})"
        )
    lines.append(
        f"Total: {plan.get('total_minutes', 0):g} min, {plan.get('total_distance_units', 0):g} grid units, "
        f"finish around {plan.get('finished_at', '')}."
    )
    unscheduled = plan.get("unscheduled") or []
    if unscheduled:
        lines.append("Unscheduled:")
        for row in unscheduled:
            lines.append(f"  - {row.get('name', '')}: {row.get('reason', '')}")
    lines.append(str(plan.get("distance_note", DISTANCE_NOTE)))
    lines.append(str(plan.get("note", PLAN_NOTE)))
    safety = plan.get("safety") or {}
    if safety.get("stop_and_get_help"):
        lines.append("Stop and get help: " + str(safety["stop_and_get_help"]))
    return "\n".join(lines)


def format_status(status: Mapping[str, Any]) -> str:
    home = status.get("home") or {}
    lines = [
        f"Home: {home.get('name', 'Home')} ({home.get('x', 0)}, {home.get('y', 0)})"
        + ("" if status.get("configured") else " [not set yet; using 0, 0]"),
        f"Stops: {status.get('stops', 0)} total, {status.get('undone', 0)} open, {status.get('done', 0)} done",
    ]
    last = status.get("last_plan")
    if isinstance(last, Mapping):
        lines.append(
            f"Last plan: {last.get('planned_at', '')}, {len(last.get('ordered') or [])} stop(s), "
            f"{last.get('total_minutes', 0):g} min, {len(last.get('unscheduled') or [])} unscheduled."
        )
    else:
        lines.append("Last plan: none yet.")
    lines.append(str(status.get("limits", LIMITS)))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=list(_ACTIONS),
        help="home-set, stop-add, stop-list, stop-show, stop-done, plan, status, safety or sources (default status)",
    )
    parser.add_argument("value", nargs="?", default="", help="stop id or name")
    parser.add_argument("--home", default="", help="home-set: home name")
    parser.add_argument("--name", default="", help="stop name")
    parser.add_argument("--x", type=float, default=None, help="x position in owner-entered grid units")
    parser.add_argument("--y", type=float, default=None, help="y position in owner-entered grid units")
    parser.add_argument("--side", default="", help="optional side of town, for example east")
    parser.add_argument("--priority", type=int, default=1, help="priority 1 to 5 (5 is highest; default 1)")
    parser.add_argument("--minutes", type=float, default=10.0, help="service minutes at the stop (default 10)")
    parser.add_argument("--window-open", dest="window_open", default="", help="time window open HH:MM")
    parser.add_argument("--window-close", dest="window_close", default="", help="time window close HH:MM")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--done", dest="done_flag", action="store_true", help="stop-done: mark done (default)")
    parser.add_argument("--undone", dest="undone_flag", action="store_true", help="stop-done: reopen the stop")
    parser.add_argument("--start", default="09:00", help="plan: start time HH:MM (default 09:00)")
    parser.add_argument("--max-minutes", dest="max_minutes", type=int, default=None, help="plan: maximum total minutes")
    parser.add_argument(
        "--minutes-per-unit",
        dest="minutes_per_unit",
        type=float,
        default=DEFAULT_MINUTES_PER_UNIT,
        help="plan: estimated minutes per grid unit (default 2)",
    )
    parser.add_argument(
        "--no-windows",
        dest="no_windows",
        action="store_true",
        help="plan: ignore stop time windows",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def _fail(message: str, as_json: bool) -> None:
    if as_json:
        _print_json({"ok": False, "error": message})
    else:
        print(message)


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    action = getattr(args, "action", "status") or "status"
    as_json = bool(getattr(args, "json", False))
    value = str(getattr(args, "value", "") or "").strip()
    planner = TownRunPlanner(workspace)
    try:
        if action == "home-set":
            name = str(getattr(args, "home", "") or "").strip() or value or "Home"
            x = 0.0 if getattr(args, "x", None) is None else args.x
            y = 0.0 if getattr(args, "y", None) is None else args.y
            home = planner.set_home(name, x=x, y=y, note=getattr(args, "note", ""))
            if as_json:
                _print_json({"ok": True, "home": home, **home})
            else:
                print(f"Home set to {home['name']} at ({home['x']}, {home['y']}).")
            return 0
        if action == "stop-add":
            stop = planner.add_stop(
                getattr(args, "name", "") or value,
                x=getattr(args, "x", None),
                y=getattr(args, "y", None),
                side=getattr(args, "side", ""),
                priority=getattr(args, "priority", 1),
                minutes=getattr(args, "minutes", 10.0),
                window_open=getattr(args, "window_open", ""),
                window_close=getattr(args, "window_close", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                _print_json({"ok": True, "stop": stop, **stop})
            else:
                print(format_stop(stop))
                print("Stop saved locally. Plan the run with: offgrid town-run plan")
            return 0
        if action == "stop-list":
            rows = planner.list_stops()
            if as_json:
                _print_json({"ok": True, "stops": rows, "count": len(rows), "limits": LIMITS})
            elif not rows:
                print("No town run stops are saved yet.")
            else:
                for stop in rows:
                    print(format_stop(stop))
                    print("")
            return 0
        if action == "stop-show":
            ref = value or getattr(args, "name", "")
            stop = planner.show_stop(ref)
            if as_json:
                _print_json({"ok": True, "stop": stop, **stop})
            else:
                print(format_stop(stop))
            return 0
        if action == "stop-done":
            if bool(getattr(args, "done_flag", False)) and bool(getattr(args, "undone_flag", False)):
                raise TownRunError("choose --done or --undone, not both")
            if not value and not str(getattr(args, "name", "") or "").strip():
                raise TownRunError("Give a stop id or name to mark done. Run: offgrid town-run stop-list")
            ref = value or getattr(args, "name", "")
            stop = planner.mark_done(ref, done=not bool(getattr(args, "undone_flag", False)))
            if as_json:
                _print_json({"ok": True, "stop": stop, **stop})
            else:
                print(format_stop(stop))
                print("Marked done." if stop["done"] else "Reopened.")
            return 0
        if action == "plan":
            plan = planner.plan(
                start_time=getattr(args, "start", "09:00") or "09:00",
                max_minutes=getattr(args, "max_minutes", None),
                respect_windows=not bool(getattr(args, "no_windows", False)),
                minutes_per_unit=getattr(args, "minutes_per_unit", DEFAULT_MINUTES_PER_UNIT),
            )
            if as_json:
                _print_json({"ok": True, **plan})
            else:
                print(format_plan(plan))
            return 0
        if action == "status":
            data = planner.status()
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(format_status(data))
            return 0
        if action == "safety":
            block = planner.safety()
            if as_json:
                _print_json({"ok": True, "safety": block})
            else:
                print(block["why"])
                print("Recognize: " + block["recognize"])
                print("Safe procedure: " + block["safe_procedure"])
                print("Stop and get help: " + block["stop_and_get_help"])
                for row in block["sources"]:
                    print(f"- {row['publisher']}: {row['title']} ({row['url']})")
            return 0
        if action == "sources":
            rows = planner.sources()
            if as_json:
                _print_json({"ok": True, "sources": rows, "limits": LIMITS})
            else:
                print(LIMITS)
                for row in rows:
                    print(f"- {row['publisher']}: {row['title']} ({row['url']})")
            return 0
        raise TownRunError(f"unknown action {action!r}")
    except (TownRunError, OSError) as exc:
        _fail(f"Town run could not finish: {exc}", as_json)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(0)
