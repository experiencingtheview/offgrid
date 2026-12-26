"""Quiet Power Night Mode: plan night load priorities without hardware control.

This tool is a planning aid for a night-time electrical load budget.  It does
not switch circuits, start or stop a generator, change a battery inverter,
silence alarms or send any command.  It also does not change OffGrid
notification quiet hours: that is the separate ``offgrid quiet`` tool.

The owner enters each load's watts, priority and expected hours, plus the
night window and a budget in watts.  A plan keeps critical loads first and
adds comfort and deferrable loads only while they fit the budget.  Critical
loads are never dropped from the plan; if they exceed the budget the plan
says so plainly.  Each plan can be kept in a small local history so the owner
can see whether loads and the night budget still fit.  History is planning
only and never switches hardware.
"""

from __future__ import annotations

import argparse
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .field_p5common import (
    clean,
    fail,
    finite_number,
    load_state,
    log_event,
    new_id,
    print_json,
    safety_block,
    safety_lines,
    save_state,
    stamp,
)
from .field_sources import source_records

STATE_FILENAME = "nightpower.json"
SCHEMA_VERSION = 1
MAX_LOADS = 100
MAX_PLAN_HISTORY = 50
MAX_NAME = 120
MAX_NOTE = 400
PRIORITIES: Tuple[str, ...] = ("critical", "comfort", "deferrable")
PRIORITY_ORDER = {"critical": 0, "comfort": 1, "deferrable": 2}
_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")

SOURCE_IDS: Tuple[str, ...] = (
    "redcross-generator-safety",
    "ready-power-outages",
    "cdc-co",
    "cpsc-generator",
    "epa-liion-storage",
    "nws-cold",
    "nws-heat",
)

LIMITS = (
    "OffGrid does not control breakers, inverters, batteries, generators or "
    "outlets and gives no runtime guarantee. Watts, hours and the night budget "
    "are owner-entered estimates. This tool does not change OffGrid "
    "notification quiet hours (use offgrid quiet) and never silences smoke, "
    "carbon monoxide or medical alarms. Critical loads stay in the plan even "
    "when they exceed the budget. Within the same priority, larger loads are "
    "chosen first; set the priority to change the order. The night window is "
    "checked in local time when --at is not given. Plan history is a local "
    "planning record only and never switches hardware. History is capped at "
    f"{MAX_PLAN_HISTORY} saved plans; at the cap a new plan still runs but is "
    "not saved, and no saved plans are deleted. Data stays local."
)

PRIVACY_NOTE = (
    "Load names, watts, priorities, the night plan and plan history stay on "
    "this machine. No account, cloud service, telemetry or remote control is "
    "used."
)

SAFETY = safety_block(
    "night_power_and_generator",
    why=(
        "Generator exhaust can kill with invisible carbon monoxide. Fuel and "
        "electrical loads can start fires or shock someone. Batteries can fail "
        "or release gas. Losing power at night can make a home dangerously "
        "cold or hot, stop medical equipment or leave stairs and exits dark. "
        "Planning loads does not make a power system safe."
    ),
    recognize=(
        "Generator or fuel heater running near a door, window, garage or vent; "
        "headache, dizziness, nausea, weakness or confusion; a generator "
        "plugged into a wall outlet; frayed cords or overloaded strips; a "
        "swollen, hot or smoking battery; smoke, sparking or a burning smell; "
        "a medical device that is not on backup power; extreme cold or heat "
        "indoors; stairs or exits without light."
    ),
    safe_procedure=(
        "Use a generator only outdoors and at least 20 feet from windows, "
        "doors and attached garages. Keep it dry, let it cool before fueling "
        "and never plug it into wall outlets or house wiring. A permanent "
        "connection needs an electrician and a transfer switch. Install "
        "working carbon monoxide and smoke alarms on every level. Keep "
        "battery packs in a cool, ventilated place away from exits and "
        "flammable material. Put medical devices and critical loads first and "
        "confirm a backup plan with the device maker or clinician. Keep "
        "flashlights, warm layers and safe water where you can reach them in "
        "the dark. Use flashlights, not candles."
    ),
    stop_and_get_help=(
        "Call local emergency services for fire, smoke, a downed power line, "
        "carbon monoxide signs, a medical device failure or a medical "
        "emergency. Follow dispatcher instructions. If you smell gas or fumes, "
        "get everyone outside to fresh air and call from a safe place."
    ),
    source_ids=SOURCE_IDS,
)


class NightPowerError(ValueError):
    """A plain-language night power input problem."""


class NightPowerRefused(NightPowerError):
    """An owner action was refused to keep the plan bounded."""


def _hhmm(value: Any, label: str) -> str:
    text = clean(value, 5)
    if not _HHMM.match(text):
        raise NightPowerError(f"{label} must use HH:MM with hours 00-23 and minutes 00-59")
    return text


def _priority(value: Any) -> str:
    key = clean(value, 30).lower().replace("-", "_").replace(" ", "_")
    if key not in PRIORITIES:
        raise NightPowerError("priority must be one of: " + ", ".join(PRIORITIES))
    return key


def _in_window(minutes: int, start: str, end: str) -> bool:
    sh, sm = int(start[:2]), int(start[3:])
    eh, em = int(end[:2]), int(end[3:])
    a = sh * 60 + sm
    b = eh * 60 + em
    if a == b:
        return False
    if a < b:
        return a <= minutes < b
    return minutes >= a or minutes < b


def _minutes(value: Any) -> int:
    text = clean(value, 5)
    if not text:
        return 0
    text = _hhmm(text, "at")
    return int(text[:2]) * 60 + int(text[3:])


class NightPowerPlanner:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {
            "version": SCHEMA_VERSION,
            "loads": [],
            "mode": {
                "enabled": False,
                "start": "22:00",
                "end": "06:00",
                "budget_watts": 0.0,
                "consent_at": "",
                "enabled_at": "",
            },
            "history": [],
        }

    def _load(self) -> Dict[str, Any]:
        state = load_state(self.root, STATE_FILENAME, {})
        if state.get("version") != SCHEMA_VERSION:
            return self._default()
        mode = state.get("mode") if isinstance(state.get("mode"), Mapping) else {}
        return {
            "version": SCHEMA_VERSION,
            "loads": [dict(row) for row in state.get("loads", []) if isinstance(row, dict)]
            if isinstance(state.get("loads"), list)
            else [],
            "mode": {
                "enabled": bool(mode.get("enabled", False)),
                "start": clean(mode.get("start"), 5) or "22:00",
                "end": clean(mode.get("end"), 5) or "06:00",
                "budget_watts": finite_number(
                    mode.get("budget_watts") or 0.0, "budget-watts", error_cls=NightPowerError
                ),
                "consent_at": clean(mode.get("consent_at"), 40),
                "enabled_at": clean(mode.get("enabled_at"), 40),
                "note": clean(mode.get("note"), MAX_NOTE),
            },
            "history": [dict(row) for row in state.get("history", []) if isinstance(row, dict)]
            if isinstance(state.get("history"), list)
            else [],
        }

    def _save(self, state: Dict[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, state, error_cls=NightPowerError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "night-power", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def add_load(
        self,
        name: Any,
        *,
        watts: Any,
        priority: Any = "comfort",
        hours: Any = 1.0,
        note: Any = "",
    ) -> Dict[str, Any]:
        clean_name = clean(name, MAX_NAME)
        if not clean_name:
            raise NightPowerError("load name cannot be empty")
        watts_value = finite_number(watts, "watts", error_cls=NightPowerError)
        if watts_value <= 0 or watts_value > 100000:
            raise NightPowerError("watts must be greater than 0 and at most 100000")
        hours_value = finite_number(hours, "hours", error_cls=NightPowerError)
        if hours_value <= 0 or hours_value > 24:
            raise NightPowerError("hours must be greater than 0 and at most 24")
        prio = _priority(priority)
        state = self._load()
        if len(state["loads"]) >= MAX_LOADS:
            raise NightPowerRefused("load list is full; no loads were deleted")
        load = {
            "id": new_id("load", [row.get("id") for row in state["loads"]]),
            "name": clean_name,
            "watts": round(watts_value, 2),
            "priority": prio,
            "hours": round(hours_value, 2),
            "active": True,
            "note": clean(note, MAX_NOTE),
            "created_at": self._now(),
        }
        state["loads"].append(load)
        self._save(state)
        self._log("action", "Night power load added", clean_name, load_id=load["id"])
        return {"ok": True, "load": load, "limits": LIMITS}

    def _find_load(self, state: Mapping[str, Any], load_id: Any) -> Dict[str, Any]:
        ident = clean(load_id, 60)
        for row in state["loads"]:
            if row.get("id") == ident:
                return row
        raise NightPowerError("load not found: " + (ident or "(missing)"))

    def disable_load(self, load_id: Any) -> Dict[str, Any]:
        state = self._load()
        load = self._find_load(state, load_id)
        if not load.get("active"):
            raise NightPowerRefused("that load is already inactive")
        load["active"] = False
        load["disabled_at"] = self._now()
        self._save(state)
        self._log("action", "Night power load disabled", load["name"], load_id=load["id"])
        return {"ok": True, "load": load}

    def enable_mode(
        self,
        *,
        start: Any,
        end: Any,
        budget_watts: Any,
        consent: bool = False,
        note: Any = "",
    ) -> Dict[str, Any]:
        if consent is not True:
            raise NightPowerRefused(
                "Saving a night load-priority plan needs explicit consent. Add --consent. "
                "This tool never switches hardware."
            )
        start_text = _hhmm(start, "start")
        end_text = _hhmm(end, "end")
        if start_text == end_text:
            raise NightPowerError("start and end must be different times")
        budget = finite_number(budget_watts, "budget-watts", error_cls=NightPowerError)
        if budget <= 0 or budget > 1000000:
            raise NightPowerError("budget-watts must be greater than 0 and at most 1000000")
        state = self._load()
        state["mode"] = {
            "enabled": True,
            "start": start_text,
            "end": end_text,
            "budget_watts": round(budget, 2),
            "consent_at": self._now(),
            "enabled_at": self._now(),
            "note": clean(note, MAX_NOTE),
        }
        self._save(state)
        self._log("decision", "Night power plan enabled", f"{start_text}-{end_text} budget={budget:g}W")
        return {
            "ok": True,
            "mode": state["mode"],
            "note": "Plan saved. No circuit, inverter, generator or outlet was switched.",
            "limits": LIMITS,
            "safety": self.safety(),
        }

    def disable_mode(self) -> Dict[str, Any]:
        state = self._load()
        mode = state["mode"]
        mode["enabled"] = False
        mode["consent_at"] = ""
        mode["enabled_at"] = ""
        self._save(state)
        self._log("decision", "Night power plan disabled")
        return {"ok": True, "mode": mode, "message": "Night power plan is off; consent to the plan is cleared."}

    @staticmethod
    def _summary(row: Mapping[str, Any]) -> Dict[str, Any]:
        """Return a compact, detached copy of one load for history."""
        try:
            watts = round(float(row.get("watts") or 0), 2)
        except (TypeError, ValueError):
            watts = 0.0
        try:
            hours = round(float(row.get("hours") or 1), 2)
        except (TypeError, ValueError):
            hours = 1.0
        return {
            "id": clean(row.get("id"), 60),
            "name": clean(row.get("name"), MAX_NAME),
            "watts": watts,
            "priority": clean(row.get("priority"), 30),
            "hours": hours,
        }

    @classmethod
    def _signatures(cls, state: Mapping[str, Any]) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        mode = state["mode"]
        mode_signature = {
            "enabled": bool(mode.get("enabled", False)),
            "start": str(mode.get("start") or "22:00"),
            "end": str(mode.get("end") or "06:00"),
            "budget_watts": round(float(mode.get("budget_watts") or 0), 2),
        }
        rows: List[Dict[str, Any]] = []
        for row in state.get("loads") or []:
            if not isinstance(row, Mapping) or not row.get("active"):
                continue
            rows.append(cls._summary(row))
        rows.sort(
            key=lambda item: (
                PRIORITY_ORDER.get(item.get("priority"), 9),
                str(item.get("id") or ""),
                str(item.get("name") or ""),
            )
        )
        return mode_signature, rows

    @staticmethod
    def _budget_fit(
        mode: Mapping[str, Any], budget: float, selected_watts: float, critical_watts: float
    ) -> Tuple[Optional[bool], str]:
        """Say plainly whether the night plan fits; off mode has no budget check."""
        if not bool(mode.get("enabled")) or budget <= 0:
            return None, "Night mode is off, so there is no active night budget to fit."
        if critical_watts > budget:
            return (
                False,
                f"Critical loads ({critical_watts:g} W) exceed the night budget "
                f"({budget:g} W). Critical loads stay in the plan.",
            )
        if selected_watts > budget:
            return (
                False,
                f"Selected loads ({selected_watts:g} W) exceed the night budget "
                f"({budget:g} W).",
            )
        return (
            True,
            f"Selected loads ({selected_watts:g} W) fit the night budget ({budget:g} W).",
        )

    def _compute_plan(self, state: Mapping[str, Any], at: Any = "") -> Dict[str, Any]:
        """Compute a plan from state without saving or changing anything."""
        mode = state["mode"]
        loads = [row for row in state["loads"] if row.get("active")]
        minutes = _minutes(at) if clean(at, 5) else None
        if minutes is None:
            local_now = datetime.now()
            minutes = local_now.hour * 60 + local_now.minute
        in_window = bool(mode["enabled"] and _in_window(minutes, mode["start"], mode["end"]))
        budget = float(mode["budget_watts"])
        ordered = sorted(
            loads,
            key=lambda row: (PRIORITY_ORDER.get(row.get("priority"), 9), -float(row.get("watts") or 0)),
        )
        selected: List[Dict[str, Any]] = []
        deferred: List[Dict[str, Any]] = []
        used = 0.0
        for load in ordered:
            watts = float(load.get("watts") or 0)
            if load.get("priority") == "critical":
                selected.append(load)
                used += watts
            elif mode["enabled"] and in_window and used + watts <= budget:
                selected.append(load)
                used += watts
            else:
                deferred.append(load)
        critical = [row for row in loads if row.get("priority") == "critical"]
        critical_watts = round(sum(float(row.get("watts") or 0) for row in critical), 2)
        selected_watts = round(used, 2)
        warnings: List[str] = []
        if mode["enabled"] and critical_watts > budget:
            warnings.append(
                f"Critical loads ({critical_watts:g} W) exceed the night budget ({budget:g} W). "
                "Critical loads stay in the plan; add power or reduce other loads."
            )
        if mode["enabled"] and not in_window:
            warnings.append("The selected time is outside the night window.")
        if not mode["enabled"]:
            warnings.append("Night mode is off. Only critical loads are listed as must-keep.")
        energy_wh = round(
            sum(float(row.get("watts") or 0) * float(row.get("hours") or 1) for row in selected), 1
        )
        fits, fits_note = self._budget_fit(mode, budget, selected_watts, critical_watts)
        return {
            "ok": True,
            "mode": dict(mode),
            "mode_enabled": bool(mode.get("enabled")),
            "in_night_window": in_window,
            "at_minutes": minutes,
            "requested_at": clean(at, 5),
            "budget_watts": budget,
            "selected": selected,
            "deferred": deferred,
            "selected_watts": selected_watts,
            "critical_watts": critical_watts,
            "estimated_energy_wh": energy_wh,
            "fits": fits,
            "fits_note": fits_note,
            "warnings": warnings,
            "hardware_control": False,
            "note": (
                "Planning only. No circuit, inverter, generator or outlet was switched. "
                "This does not change offgrid quiet notification quiet hours and never "
                "silences smoke, carbon monoxide or medical alarms."
            ),
            "limits": LIMITS,
            "safety": self.safety(),
        }

    def _plan_snapshot(self, state: Mapping[str, Any], data: Mapping[str, Any]) -> Dict[str, Any]:
        mode_signature, loads_signature = self._signatures(state)
        return {
            "saved_at": self._now(),
            "requested_at": str(data.get("requested_at") or ""),
            "at_minutes": int(data.get("at_minutes") or 0),
            "in_night_window": bool(data.get("in_night_window")),
            "mode_enabled": bool(data.get("mode_enabled")),
            "budget_watts": float(data.get("budget_watts") or 0),
            "selected": [self._summary(row) for row in data.get("selected") or []],
            "deferred": [self._summary(row) for row in data.get("deferred") or []],
            "selected_watts": float(data.get("selected_watts") or 0),
            "critical_watts": float(data.get("critical_watts") or 0),
            "estimated_energy_wh": float(data.get("estimated_energy_wh") or 0),
            "fits": data.get("fits"),
            "fits_note": str(data.get("fits_note") or ""),
            "warnings": [str(item) for item in data.get("warnings") or []],
            "mode_signature": dict(mode_signature),
            "loads_signature": [dict(row) for row in loads_signature],
        }

    def plan(self, *, at: Any = "") -> Dict[str, Any]:
        state = self._load()
        data = self._compute_plan(state, at)
        history = list(state.get("history") or [])
        saved = False
        if len(history) < MAX_PLAN_HISTORY:
            history.append(self._plan_snapshot(state, data))
            state["history"] = history
            self._save(state)
            saved = True
        else:
            data["warnings"].append(
                f"Plan history is full ({len(history)} of {MAX_PLAN_HISTORY} saved plans). "
                "This plan was not saved and no saved plans were deleted."
            )
        data["history_saved"] = saved
        data["history_count"] = len(history)
        data["history_cap"] = MAX_PLAN_HISTORY
        data["history_note"] = (
            "This plan was saved in the local plan history."
            if saved
            else "Plan history is full. The plan still runs; nothing in history was deleted."
        )
        return data

    def history(self, *, at: Any = "") -> Dict[str, Any]:
        """Return saved snapshots newest first and compare the latest to now.

        ``at`` sets the current local time for the current-plan check (HH:MM).
        It defaults to the real local time, not the time of the latest saved
        plan.  That keeps the current window and load fit honest after a saved
        plan was made at a different time of day.
        """
        state = self._load()
        rows = [dict(row) for row in reversed(state.get("history") or [])]
        latest = rows[0] if rows else None
        current_data = self._compute_plan(state, at)
        try:
            current_minutes = int(current_data.get("at_minutes") or 0)
        except (TypeError, ValueError):
            current_minutes = 0
        current_minutes = max(0, min(current_minutes, 23 * 60 + 59))
        current_at_text = f"{current_minutes // 60:02d}:{current_minutes % 60:02d}"
        mode_signature, loads_signature = self._signatures(state)
        changes: List[str] = []
        matches = False
        if isinstance(latest, Mapping):
            latest_mode = latest.get("mode_signature")
            latest_loads = latest.get("loads_signature")
            if not isinstance(latest_mode, Mapping) or not isinstance(latest_loads, list):
                changes.append("saved plan has no comparison record")
            else:
                if bool(latest_mode.get("enabled")) != mode_signature["enabled"] or str(
                    latest_mode.get("start")
                ) != mode_signature["start"] or str(latest_mode.get("end")) != mode_signature["end"]:
                    changes.append("night window or mode")
                try:
                    old_budget = round(float(latest_mode.get("budget_watts") or 0), 2)
                except (TypeError, ValueError):
                    old_budget = 0.0
                if old_budget != mode_signature["budget_watts"]:
                    changes.append("night budget")
                if latest_loads != loads_signature:
                    changes.append("loads")
                if bool(latest.get("in_night_window")) != bool(
                    current_data.get("in_night_window")
                ):
                    changes.append("night window at current time")
                matches = not changes
        return {
            "ok": True,
            "history_count": len(rows),
            "max_history": MAX_PLAN_HISTORY,
            "history": rows,
            "latest_saved_at": str(latest.get("saved_at") or "") if isinstance(latest, Mapping) else "",
            "latest_fits": latest.get("fits") if isinstance(latest, Mapping) else None,
            "latest_matches_current": matches,
            "current_changed": bool(rows) and not matches,
            "changes": changes,
            "current_fits": current_data.get("fits"),
            "current_fits_note": current_data.get("fits_note"),
            "current_budget_watts": current_data.get("budget_watts"),
            "current_selected_watts": current_data.get("selected_watts"),
            "current_critical_watts": current_data.get("critical_watts"),
            "current_mode_enabled": current_data.get("mode_enabled"),
            "current_in_night_window": current_data.get("in_night_window"),
            "current_compare_at": current_at_text,
            "current_at_minutes": current_minutes,
            "current_selected": list(current_data.get("selected") or []),
            "current_deferred": list(current_data.get("deferred") or []),
            "current_warnings": list(current_data.get("warnings") or []),
            "hardware_control": False,
            "note": (
                "Local plan history only. No circuit, inverter, generator or outlet was switched. "
                "Compare saved plans with the current loads and night budget."
            ),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    def status(self) -> Dict[str, Any]:
        state = self._load()
        return {
            "ok": True,
            "load_count": len([row for row in state["loads"] if row.get("active")]),
            "inactive_load_count": len([row for row in state["loads"] if not row.get("active")]),
            "loads": [dict(row) for row in state["loads"]],
            "mode": dict(state["mode"]),
            "history_count": len(state.get("history") or []),
            "history_cap": MAX_PLAN_HISTORY,
            "hardware_control": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_plan(self, data: Mapping[str, Any]) -> str:
        mode = data.get("mode") or {}
        lines = [
            "Quiet Power Night Mode (planning only)",
            f"Mode: {'on' if mode.get('enabled') else 'off'}  Window: {mode.get('start')}-{mode.get('end')}  Budget: {data.get('budget_watts', 0):g} W",
            f"In window: {'yes' if data.get('in_night_window') else 'no'}  Selected: {data.get('selected_watts', 0):g} W  Energy est: {data.get('estimated_energy_wh', 0):g} Wh",
        ]
        for row in data.get("selected") or []:
            lines.append(f"+ {row['name']}  {row['watts']:g} W  {row['priority']}")
        for row in data.get("deferred") or []:
            lines.append(f"- {row['name']}  {row['watts']:g} W  {row['priority']}  (not selected)")
        for warning in data.get("warnings") or []:
            lines.append("WARNING: " + warning)
        lines.append(str(data.get("note", "")))
        return "\n".join(lines)

    def format_status(self, data: Mapping[str, Any]) -> str:
        mode = data.get("mode") or {}
        lines = [
            "Quiet Power Night Mode",
            f"Active loads: {data.get('load_count', 0)}  Plan: {'on' if mode.get('enabled') else 'off'}  Budget: {float(mode.get('budget_watts') or 0):g} W  Saved plans: {data.get('history_count', 0)}",
        ]
        for row in data.get("loads") or []:
            if not row.get("active"):
                continue
            lines.append(f"- {row['id']}  {row['name']}  {row['watts']:g} W  {row['priority']}  {row['hours']:g} h")
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)

    def format_history(self, data: Mapping[str, Any]) -> str:
        rows = data.get("history") or []
        lines = [
            "Quiet Power Night Mode - saved plan history (planning only)",
            f"Saved plans: {data.get('history_count', 0)} of {data.get('max_history', MAX_PLAN_HISTORY)}",
        ]
        current_fits = data.get("current_fits")
        current_fit_text = (
            "no active budget check"
            if current_fits is None
            else ("fits the budget" if current_fits else "does not fit the budget")
        )
        at_text = str(data.get("current_compare_at") or "")
        window_text = (
            ""
            if data.get("current_in_night_window") is None
            else f"  In night window at {at_text}: {'yes' if data.get('current_in_night_window') else 'no'}"
        )
        lines.append(
            "Current plan at " + at_text + ": " + current_fit_text + window_text
        )
        if isinstance(data.get("current_fits_note"), str) and data.get("current_fits_note"):
            lines.append("  " + str(data["current_fits_note"]))
        if rows:
            if data.get("latest_matches_current"):
                lines.append("Latest saved plan matches the current loads, night mode and current night window.")
            else:
                changes = data.get("changes") or []
                lines.append(
                    "Latest saved plan differs from the current plan"
                    + (": " + ", ".join(str(item) for item in changes) if changes else ".")
                )
        else:
            lines.append("No night power plans are saved yet. Run offgrid night-power plan to save one.")
        for index, row in enumerate(rows, 1):
            fits = row.get("fits")
            fit_text = (
                "no active budget check"
                if fits is None
                else ("fits" if fits else "does not fit")
            )
            lines.append(
                f"{index}. saved {row.get('saved_at', '')}  at={row.get('at_minutes', 0)} min  "
                f"in window={'yes' if row.get('in_night_window') else 'no'}  "
                f"budget={float(row.get('budget_watts') or 0):g} W  "
                f"selected={float(row.get('selected_watts') or 0):g} W  "
                f"critical={float(row.get('critical_watts') or 0):g} W  {fit_text}"
            )
            selected = row.get("selected") or []
            deferred = row.get("deferred") or []
            if selected:
                lines.append(
                    "   Selected: "
                    + ", ".join(
                        f"{item.get('name', '')} ({float(item.get('watts') or 0):g} W, {item.get('priority', '')})"
                        for item in selected
                        if isinstance(item, Mapping)
                    )
                )
            if deferred:
                lines.append(
                    "   Deferred: "
                    + ", ".join(
                        f"{item.get('name', '')} ({float(item.get('watts') or 0):g} W, {item.get('priority', '')})"
                        for item in deferred
                        if isinstance(item, Mapping)
                    )
                )
            for warning in row.get("warnings") or []:
                lines.append("   WARNING: " + str(warning))
            if isinstance(row.get("fits_note"), str) and row.get("fits_note"):
                lines.append("   " + str(row["fits_note"]))
        lines.append(str(data.get("note", "")))
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "load-add",
            "load-list",
            "load-disable",
            "mode-enable",
            "mode-disable",
            "plan",
            "history",
            "status",
            "safety",
            "sources",
        ],
        help="load-add, load-list, load-disable, mode-enable, mode-disable, plan, history, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="load name or id")
    parser.add_argument("--load", default="", help="load id")
    parser.add_argument("--name", default="", help="load-add: load name")
    parser.add_argument("--watts", default="", help="load-add: estimated watts")
    parser.add_argument("--priority", default="comfort", help="load-add: " + ", ".join(PRIORITIES))
    parser.add_argument("--hours", default="1", help="load-add: expected hours of use")
    parser.add_argument("--start", default="", help="mode-enable: night window start HH:MM")
    parser.add_argument("--end", default="", help="mode-enable: night window end HH:MM")
    parser.add_argument("--budget-watts", dest="budget_watts", default="", help="mode-enable: night budget in watts")
    parser.add_argument("--consent", action="store_true", help="mode-enable: agree to save the night plan")
    parser.add_argument(
        "--at",
        default="",
        help="plan or history: HH:MM for the night window check (default local time)",
    )
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    planner = NightPowerPlanner(workspace)
    try:
        if action == "load-add":
            result = planner.add_load(
                str(getattr(args, "name", "") or "").strip() or value,
                watts=getattr(args, "watts", ""),
                priority=getattr(args, "priority", "comfort"),
                hours=getattr(args, "hours", "1"),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                load = result["load"]
                print(f"Added {load['id']}  {load['name']}  {load['watts']:g} W  {load['priority']}")
                print(LIMITS)
            return 0
        if action == "load-list":
            rows = planner.status()["loads"]
            if as_json:
                print_json({"ok": True, "loads": rows})
            elif not rows:
                print("No night power loads are saved yet.")
            else:
                for row in rows:
                    print(f"{row['id']}  {row['name']}  {row['watts']:g} W  {row['priority']}  active={row.get('active')}")
            return 0
        if action == "load-disable":
            ident = str(getattr(args, "load", "") or "").strip() or value
            result = planner.disable_load(ident)
            if as_json:
                print_json(result)
            else:
                print(f"Load {result['load']['id']} is inactive and kept in history.")
            return 0
        if action == "mode-enable":
            result = planner.enable_mode(
                start=getattr(args, "start", ""),
                end=getattr(args, "end", ""),
                budget_watts=getattr(args, "budget_watts", ""),
                consent=bool(getattr(args, "consent", False)),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                mode = result["mode"]
                print(f"Night plan saved: {mode['start']}-{mode['end']}  budget {mode['budget_watts']:g} W")
                print(result["note"])
            return 0
        if action == "mode-disable":
            result = planner.disable_mode()
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "plan":
            data = planner.plan(at=getattr(args, "at", ""))
            if as_json:
                print_json(data)
            else:
                print(planner.format_plan(data))
                print(data.get("history_note", ""))
            return 0
        if action == "history":
            data = planner.history(at=getattr(args, "at", ""))
            if as_json:
                print_json(data)
            else:
                print(planner.format_history(data))
            return 0
        if action == "status":
            data = planner.status()
            if as_json:
                print_json(data)
            else:
                print(planner.format_status(data))
            return 0
        if action == "safety":
            block = planner.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            rows = planner.sources()
            if as_json:
                print_json({"ok": True, "sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Night Power could not finish", "unknown action", as_json)
        return 2
    except NightPowerError as exc:
        fail(
            "Night Power could not finish",
            str(exc),
            as_json,
            refused=isinstance(exc, NightPowerRefused),
        )
        return 1 if isinstance(exc, NightPowerRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Night Power could not finish", str(exc), as_json)
        return 2


__all__ = [
    "LIMITS",
    "MAX_PLAN_HISTORY",
    "NightPowerError",
    "NightPowerPlanner",
    "NightPowerRefused",
    "PRIORITIES",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "add_arguments",
    "handle_cli",
]
