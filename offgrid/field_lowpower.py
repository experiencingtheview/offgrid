"""Blackout Mode: one command to plan a low-power posture. No hardware control.

Blackout Mode is a planning tool for a power outage or an energy emergency.
The owner enters loads, a watt budget and a screen dim level.  ``activate``
saves a posture that keeps medical, communication and other critical loads
first, sheds comfort and deferrable loads, and gives a plain manual action list
for dimming screens and lights.  It does not switch breakers, outlets,
inverters, batteries, generators or screens.  It never changes notification
quiet hours and never silences smoke, carbon monoxide or medical alarms.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple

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

STATE_FILENAME = "blackoutmode.json"
SCHEMA_VERSION = 1
MAX_LOADS = 100
MAX_NAME = 120
MAX_NOTE = 400
CATEGORIES: Tuple[str, ...] = ("medical", "comms", "critical", "comfort", "deferrable")
ALWAYS_KEEP = ("medical", "comms", "critical")
PRIORITY_ORDER = {name: index for index, name in enumerate(CATEGORIES)}

SOURCE_IDS: Tuple[str, ...] = (
    "ready-power-outages",
    "redcross-generator-safety",
    "cdc-co",
    "cpsc-generator",
    "epa-liion-storage",
    "nws-cold",
    "nws-heat",
)

LIMITS = (
    "Blackout Mode is planning only. It does not switch breakers, outlets, "
    "inverters, batteries, generators or screens, and it cannot dim a display. "
    "Watts and hours are owner-entered estimates. It does not change OffGrid "
    "notification quiet hours and never silences smoke, carbon monoxide or "
    "medical alarms. Medical, communication and critical loads stay in the "
    "plan even when they exceed the budget. Follow the manual list by hand, "
    "and use a qualified electrician for wiring changes. Data stays local."
)

PRIVACY_NOTE = (
    "Load names, watts, categories and the saved posture stay on this machine. "
    "No account, cloud service, telemetry or remote control is used."
)

SAFETY = safety_block(
    "blackout_low_power_posture",
    why=(
        "A power outage brings carbon monoxide, fire, electrical, food and water "
        "hazards. Generators and fuel heaters can kill with invisible carbon "
        "monoxide. Backfeeding house wiring can shock utility workers and start "
        "fires. Turning off medical equipment, communications, heat or lights "
        "can cause injury. A saved plan does not make the power system safe."
    ),
    recognize=(
        "Generator or fuel heater running near a door, window, garage or vent; "
        "headache, dizziness, nausea, weakness or confusion; a generator plugged "
        "into a wall outlet; frayed cords or overloaded strips; a swollen, hot or "
        "smoking battery; smoke, sparking or a burning smell; a medical device "
        "not on backup power; extreme cold or heat indoors; stairs or exits "
        "without light."
    ),
    safe_procedure=(
        "Keep medical devices, communications and necessary lights on backup "
        "power. Use a generator only outdoors and at least 20 feet from windows, "
        "doors and attached garages. Keep it dry, let it cool before fueling and "
        "never plug it into wall outlets or house wiring. A permanent connection "
        "needs an electrician and a transfer switch. Install working smoke and "
        "carbon monoxide alarms on every level. Dim screens and lights by hand; "
        "use flashlights, not candles. Keep battery packs cool, ventilated and "
        "away from exits and flammable material. Turn loads off by hand only if "
        "it is safe to reach them. Keep a flashlight, warm layers and safe water "
        "within reach. Check on neighbors who use medical equipment."
    ),
    stop_and_get_help=(
        "Call local emergency services for fire, smoke, a downed power line, "
        "carbon monoxide signs, a medical device failure or a medical emergency. "
        "Follow dispatcher instructions. If you smell gas or fumes, get everyone "
        "outside to fresh air and call from a safe place. Do not touch a person "
        "who may still be in contact with electricity."
    ),
    source_ids=SOURCE_IDS,
)


class BlackoutModeError(ValueError):
    """A plain-language Blackout Mode input problem."""


class BlackoutModeRefused(BlackoutModeError):
    """An owner action was refused to keep limits or consent honest."""


def _category(value: Any) -> str:
    key = clean(value, 30).lower().replace("-", "_").replace(" ", "_")
    if key not in CATEGORIES:
        raise BlackoutModeError("category must be one of: " + ", ".join(CATEGORIES))
    return key


class BlackoutModePlanner:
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
                "active": False,
                "budget_watts": 0.0,
                "dim_percent": 30,
                "consent_at": "",
                "activated_at": "",
                "note": "",
            },
        }

    def _load(self) -> Dict[str, Any]:
        state = load_state(self.root, STATE_FILENAME, {})
        if state.get("version") != SCHEMA_VERSION:
            return self._default()
        mode = state.get("mode") if isinstance(state.get("mode"), Mapping) else {}
        budget = finite_number(mode.get("budget_watts") or 0.0, "budget-watts", error_cls=BlackoutModeError)
        dim = finite_number(mode.get("dim_percent") or 30, "dim-percent", error_cls=BlackoutModeError)
        return {
            "version": SCHEMA_VERSION,
            "loads": [dict(row) for row in state.get("loads", []) if isinstance(row, dict)]
            if isinstance(state.get("loads"), list)
            else [],
            "mode": {
                "active": bool(mode.get("active", False)),
                "budget_watts": round(budget, 2),
                "dim_percent": int(max(5, min(80, round(dim)))),
                "consent_at": clean(mode.get("consent_at"), 40),
                "activated_at": clean(mode.get("activated_at"), 40),
                "note": clean(mode.get("note"), MAX_NOTE),
            },
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=BlackoutModeError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "blackout-mode", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def add_load(
        self,
        name: Any,
        *,
        watts: Any,
        category: Any = "comfort",
        hours: Any = 1.0,
        note: Any = "",
    ) -> Dict[str, Any]:
        clean_name = clean(name, MAX_NAME)
        if not clean_name:
            raise BlackoutModeError("load name cannot be empty")
        clean_category = _category(category)
        watt_value = finite_number(watts, "watts", error_cls=BlackoutModeError)
        if watt_value <= 0 or watt_value > 100000:
            raise BlackoutModeError("watts must be greater than 0 and at most 100000")
        hours_value = finite_number(hours, "hours", error_cls=BlackoutModeError)
        if hours_value <= 0 or hours_value > 24:
            raise BlackoutModeError("hours must be greater than 0 and at most 24")
        state = self._load()
        if len(state["loads"]) >= MAX_LOADS:
            raise BlackoutModeRefused("load list is full; no loads were deleted")
        row = {
            "id": new_id("load", [item.get("id") for item in state["loads"]]),
            "name": clean_name,
            "watts": round(watt_value, 2),
            "category": clean_category,
            "hours": round(hours_value, 2),
            "active": True,
            "note": clean(note, MAX_NOTE),
            "created_at": self._now(),
        }
        state["loads"].append(row)
        self._save(state)
        self._log("action", "Blackout Mode load added", clean_name, load_id=row["id"])
        return {"ok": True, "load": row, "limits": LIMITS}

    def _find_load(self, state: Mapping[str, Any], load_id: Any) -> Dict[str, Any]:
        ident = clean(load_id, 60)
        for row in state["loads"]:
            if row.get("id") == ident:
                return row
        raise BlackoutModeError("load not found: " + (ident or "(missing)"))

    def list_loads(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in self._load()["loads"]]

    def disable_load(self, load_id: Any) -> Dict[str, Any]:
        state = self._load()
        row = self._find_load(state, load_id)
        if not row.get("active"):
            raise BlackoutModeRefused("that load is already inactive")
        row["active"] = False
        row["disabled_at"] = self._now()
        self._save(state)
        self._log("action", "Blackout Mode load disabled", row["name"], load_id=row["id"])
        return {"ok": True, "load": row}

    def _build_plan(self, state: Mapping[str, Any], *, active_override: Any = None) -> Dict[str, Any]:
        mode = dict(state["mode"])
        active = bool(mode.get("active")) if active_override is None else bool(active_override)
        budget = float(mode.get("budget_watts") or 0.0)
        loads = [row for row in state["loads"] if row.get("active")]
        always_keep = [row for row in loads if row.get("category") in ALWAYS_KEEP]
        candidates = [row for row in loads if row.get("category") not in ALWAYS_KEEP]
        candidates.sort(
            key=lambda row: (
                PRIORITY_ORDER.get(str(row.get("category")), 9),
                -float(row.get("watts") or 0),
            )
        )
        keep: List[Dict[str, Any]] = []
        shed: List[Dict[str, Any]] = []
        used = 0.0
        if active:
            keep = list(always_keep)
            used = sum(float(row.get("watts") or 0) for row in keep)
            for row in candidates:
                watts = float(row.get("watts") or 0)
                if used + watts <= budget:
                    keep.append(row)
                    used += watts
                else:
                    shed.append(row)
        keep.sort(key=lambda row: (PRIORITY_ORDER.get(str(row.get("category")), 9), str(row.get("name", "")).casefold()))
        shed.sort(key=lambda row: (PRIORITY_ORDER.get(str(row.get("category")), 9), str(row.get("name", "")).casefold()))
        always_watts = round(sum(float(row.get("watts") or 0) for row in always_keep), 2)
        warnings: List[str] = []
        if active and always_watts > budget:
            warnings.append(
                f"Medical, communication and critical loads ({always_watts:g} W) exceed the budget "
                f"({budget:g} W). They stay in the plan; add power or reduce other loads."
            )
        if not active:
            warnings.append("Blackout Mode is off. No load has been shed and no posture is active.")
        dim = int(mode.get("dim_percent") or 30)
        manual_actions: List[str] = []
        if active:
            manual_actions.append(
                f"Dim screens and non-essential lights by hand to about {dim}%."
            )
            manual_actions.append(
                "Keep medical, communication and critical loads powered."
            )
            if shed:
                manual_actions.append(
                    "Turn off or unplug these shed loads by hand only if it is safe to reach them: "
                    + ", ".join(str(row.get("name")) for row in shed)
                    + "."
                )
            manual_actions.append(
                "Use flashlights, not candles. Keep smoke and carbon monoxide alarms working."
            )
            manual_actions.append(
                "Use a generator only outdoors, at least 20 feet from windows, doors and attached garages."
            )
        energy_wh = round(
            sum(float(row.get("watts") or 0) * float(row.get("hours") or 1) for row in keep), 1
        )
        return {
            "ok": True,
            "active": active,
            "mode": mode,
            "budget_watts": budget,
            "keep": keep,
            "shed": shed,
            "kept_watts": round(used, 2),
            "always_keep_watts": always_watts,
            "estimated_energy_wh": energy_wh,
            "dim_percent": dim,
            "dim_applied": False,
            "manual_actions": manual_actions,
            "warnings": warnings,
            "hardware_control": False,
            "alarms_silenced": False,
            "quiet_hours_changed": False,
            "note": (
                "Planning only. OffGrid did not switch, dim or turn off any device. "
                "Follow the manual list by hand. This never changes offgrid quiet "
                "notification quiet hours and never silences alarms."
            ),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    def plan(self) -> Dict[str, Any]:
        return self._build_plan(self._load())

    def activate(
        self,
        *,
        budget_watts: Any,
        dim_percent: Any = 30,
        consent: bool = False,
        note: Any = "",
    ) -> Dict[str, Any]:
        if consent is not True:
            raise BlackoutModeRefused(
                "Saving a Blackout Mode posture needs explicit consent. Add --consent. "
                "This tool never switches hardware."
            )
        budget = finite_number(budget_watts, "budget-watts", error_cls=BlackoutModeError)
        if budget <= 0 or budget > 1000000:
            raise BlackoutModeError("budget-watts must be greater than 0 and at most 1000000")
        dim = finite_number(dim_percent, "dim-percent", error_cls=BlackoutModeError)
        if dim < 5 or dim > 80:
            raise BlackoutModeError("dim-percent must be between 5 and 80")
        state = self._load()
        state["mode"] = {
            "active": True,
            "budget_watts": round(budget, 2),
            "dim_percent": int(round(dim)),
            "consent_at": self._now(),
            "activated_at": self._now(),
            "note": clean(note, MAX_NOTE),
        }
        self._save(state)
        self._log(
            "decision",
            "Blackout Mode posture saved",
            f"budget={budget:g}W dim={int(round(dim))}% loads={len(state['loads'])}",
        )
        result = self._build_plan(state)
        result["message"] = "Posture saved. Follow the manual action list by hand; no hardware was switched."
        return result

    def deactivate(self) -> Dict[str, Any]:
        state = self._load()
        state["mode"].update({"active": False, "consent_at": "", "activated_at": ""})
        self._save(state)
        self._log("decision", "Blackout Mode posture turned off")
        return {
            "ok": True,
            "mode": dict(state["mode"]),
            "message": "Blackout Mode is off; consent to the posture is cleared. No hardware was changed.",
            "limits": LIMITS,
        }

    def status(self) -> Dict[str, Any]:
        state = self._load()
        loads = [dict(row) for row in state["loads"]]
        return {
            "ok": True,
            "load_count": sum(1 for row in loads if row.get("active")),
            "inactive_load_count": sum(1 for row in loads if not row.get("active")),
            "loads": loads,
            "mode": dict(state["mode"]),
            "plan": self._build_plan(state),
            "hardware_control": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_plan(self, data: Mapping[str, Any]) -> str:
        lines = [
            "Blackout Mode (planning only; no hardware control)",
            f"Active: {'yes' if data.get('active') else 'no'}  Budget: {float(data.get('budget_watts') or 0):g} W  "
            f"Kept: {float(data.get('kept_watts') or 0):g} W  Dim target: {data.get('dim_percent', 30)}% (not applied)",
        ]
        for row in data.get("keep") or []:
            lines.append(f"+ KEEP  {row.get('name')}  {row.get('watts'):g} W  {row.get('category')}")
        for row in data.get("shed") or []:
            lines.append(f"- SHED  {row.get('name')}  {row.get('watts'):g} W  {row.get('category')}")
        for warning in data.get("warnings") or []:
            lines.append("WARNING: " + warning)
        for action in data.get("manual_actions") or []:
            lines.append("MANUAL: " + action)
        lines.append(str(data.get("note", "")))
        return "\n".join(lines)

    def format_status(self, data: Mapping[str, Any]) -> str:
        mode = data.get("mode") or {}
        lines = [
            "Blackout Mode",
            f"Active loads: {data.get('load_count', 0)}  Posture: {'on' if mode.get('active') else 'off'}  "
            f"Budget: {float(mode.get('budget_watts') or 0):g} W",
        ]
        for row in data.get("loads") or []:
            if row.get("active"):
                lines.append(
                    f"- {row['id']}  {row['name']}  {row['watts']:g} W  {row['category']}  {row['hours']:g} h"
                )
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
            "activate",
            "deactivate",
            "plan",
            "status",
            "safety",
            "sources",
        ],
        help="load-add, load-list, load-disable, activate, deactivate, plan, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="load name or id")
    parser.add_argument("--load", default="", help="load id")
    parser.add_argument("--name", default="", help="load-add: load name")
    parser.add_argument("--watts", default="", help="load-add: estimated watts")
    parser.add_argument("--category", default="comfort", help="load-add: " + ", ".join(CATEGORIES))
    parser.add_argument("--hours", default="1", help="load-add: expected hours of use")
    parser.add_argument("--budget-watts", dest="budget_watts", default="", help="activate: watt budget")
    parser.add_argument("--dim-percent", dest="dim_percent", default="30", help="activate: manual dim target from 5 to 80")
    parser.add_argument("--consent", action="store_true", help="activate: agree to save the posture")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    planner = BlackoutModePlanner(workspace)
    try:
        if action == "load-add":
            result = planner.add_load(
                str(getattr(args, "name", "") or "").strip() or value,
                watts=getattr(args, "watts", ""),
                category=getattr(args, "category", "comfort"),
                hours=getattr(args, "hours", "1"),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["load"]
                print(f"Added {row['id']}  {row['name']}  {row['watts']:g} W  {row['category']}")
            return 0
        if action == "load-list":
            rows = planner.list_loads()
            if as_json:
                print_json({"ok": True, "loads": rows})
            elif not rows:
                print("No Blackout Mode loads are saved.")
            else:
                for row in rows:
                    print(
                        f"{row['id']}  {row['name']}  {row['watts']:g} W  {row['category']}  "
                        f"active={row.get('active')}"
                    )
            return 0
        if action == "load-disable":
            ident = str(getattr(args, "load", "") or "").strip() or value
            result = planner.disable_load(ident)
            if as_json:
                print_json(result)
            else:
                print(f"Load {result['load']['id']} is now inactive.")
            return 0
        if action == "activate":
            result = planner.activate(
                budget_watts=getattr(args, "budget_watts", ""),
                dim_percent=getattr(args, "dim_percent", "30"),
                consent=bool(getattr(args, "consent", False)),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                print(planner.format_plan(result))
                print(result["message"])
            return 0
        if action == "deactivate":
            result = planner.deactivate()
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "plan":
            result = planner.plan()
            if as_json:
                print_json(result)
            else:
                print(planner.format_plan(result))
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
        fail("Blackout Mode could not finish", "unknown action", as_json)
        return 2
    except BlackoutModeError as exc:
        fail("Blackout Mode could not finish", str(exc), as_json, refused=isinstance(exc, BlackoutModeRefused))
        return 1 if isinstance(exc, BlackoutModeRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Blackout Mode could not finish", str(exc), as_json)
        return 2


__all__ = [
    "ALWAYS_KEEP",
    "BlackoutModeError",
    "BlackoutModePlanner",
    "BlackoutModeRefused",
    "CATEGORIES",
    "LIMITS",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "add_arguments",
    "handle_cli",
]
