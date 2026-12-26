"""Water Tank Sanitizer Coach: guarded cistern disinfection calculation.

This tool coaches one narrow task from CDC guidance: disinfecting a cistern
that stores treated public water, using 3 cups of unscented liquid household
bleach (5%-9% sodium hypochlorite) per 100 gallons of water.  It does not
control pumps, valves or dosing hardware and does not test water.

Refusals that keep dosing safe
------------------------------
* Untreated or unknown water is refused.  CDC says to ask the local health
  department before draining and cleaning a cistern with untreated water and
  open connections.
* The owner must confirm the bleach is unscented 5%-9% sodium hypochlorite and
  that the label was checked.
* The owner must confirm valves to treatment units are closed or none exist.
* The plan is refused unless the reason is official guidance, evacuation or
  a long absence, matching CDC's "consider disinfecting" list.
"""

from __future__ import annotations

import argparse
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

STATE_FILENAME = "tankcoach.json"
SCHEMA_VERSION = 1
MAX_TANKS = 60
MAX_PLANS = 300
MAX_NAME = 120
MAX_NOTE = 500
CUPS_PER_100_GALLONS = 3.0
REASONS: Tuple[str, ...] = ("official", "evacuated", "away")
SOURCES: Tuple[str, ...] = ("treated", "untreated", "unknown")

SOURCE_IDS: Tuple[str, ...] = (
    "cdc-cistern-safety",
    "cdc-bleach-safety",
    "cdc-water-storage",
    "cdc-water-advisory",
)

LIMITS = (
    "OffGrid does not test water, control valves or dosing pumps, or replace "
    "local health department instructions. This coach covers only CDC cistern "
    "disinfection for treated public water: 3 cups of unscented household "
    "bleach (5%-9% sodium hypochlorite) per 100 gallons, wait at least 12 "
    "hours, drain to a sanitary sewer, refill with clean safe water and flush. "
    "It refuses untreated or unknown water, missing label confirmation and "
    "missing treatment-unit isolation and volumes too small for a measurable "
    "dose. Always verify the CDC chart and product label. Data stays local."
)

PRIVACY_NOTE = (
    "Tank details and cleaning plans stay on this machine. No account, cloud "
    "service, telemetry or remote control is used."
)

SAFETY = safety_block(
    "tank_disinfection_chemical",
    why=(
        "Chlorine bleach can burn skin and eyes and make toxic gas when mixed "
        "with ammonia, acids or other cleaners. Too much bleach can make water "
        "unsafe, and untreated or contaminated tank water can carry germs or "
        "chemicals that disinfection does not fix. Water treatment units can "
        "be damaged by bleach if they are not isolated."
    ),
    recognize=(
        "Untreated or unknown tank water; flood, debris or a broken cover; a "
        "sick smell or cloudy water; bleach that is scented, splashless, "
        "color-safe or has added cleaners; missing gloves or eye protection; a "
        "closed room with strong fumes; connected filters or softeners whose "
        "valves are open; a plan that uses more than the CDC amount."
    ),
    safe_procedure=(
        "Use this plan only for a cistern storing treated public water after "
        "official guidance, evacuation or a long absence. Close valves to "
        "water treatment units and follow their maker's instructions. Confirm "
        "the bleach is unscented liquid household bleach with 5%-9% sodium "
        "hypochlorite and check the label. Wear non-porous gloves and eye "
        "protection and ventilate the area. Add 3 cups per 100 gallons of "
        "water in the tank, run faucets until chlorine is smelled, wait at "
        "least 12 hours, drain to a sanitary sewer, refill with clean safe "
        "water and flush every faucet. Never mix bleach with ammonia or any "
        "other cleaner. For untreated water with open connections, ask the "
        "local health department before draining and cleaning."
    ),
    stop_and_get_help=(
        "Stop if you smell strong fumes, feel dizzy, cough, or get bleach on "
        "your skin or eyes. Move to fresh air, rinse skin or eyes with water, "
        "and call Poison Help or local emergency services for breathing "
        "trouble, eye injury or swallowing. Ask the local health department "
        "if the water source is untreated, flooded or unknown, or if anyone "
        "may have drunk the water."
    ),
    source_ids=SOURCE_IDS,
)


class TankCoachError(ValueError):
    """A plain-language tank coach input problem."""


class TankCoachRefused(TankCoachError):
    """A dosing plan was refused to keep it inside safe CDC guidance."""


class WaterTankCoach:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _load(self) -> Dict[str, Any]:
        state = load_state(self.root, STATE_FILENAME, {})
        if state.get("version") != SCHEMA_VERSION:
            return {"version": SCHEMA_VERSION, "tanks": [], "plans": []}
        return {
            "version": SCHEMA_VERSION,
            "tanks": [dict(row) for row in state.get("tanks", []) if isinstance(row, dict)]
            if isinstance(state.get("tanks"), list)
            else [],
            "plans": [dict(row) for row in state.get("plans", []) if isinstance(row, dict)]
            if isinstance(state.get("plans"), list)
            else [],
        }

    def _save(self, state: Dict[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, state, error_cls=TankCoachError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "tank-coach", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def add_tank(
        self,
        name: Any,
        *,
        source: Any = "unknown",
        gallons: Any = None,
        note: Any = "",
    ) -> Dict[str, Any]:
        clean_name = clean(name, MAX_NAME)
        if not clean_name:
            raise TankCoachError("tank name cannot be empty")
        src = clean(source, 20).lower()
        if src not in SOURCES:
            raise TankCoachError("source must be one of: " + ", ".join(SOURCES))
        capacity: Optional[float] = None
        if gallons not in (None, ""):
            capacity = finite_number(gallons, "gallons", error_cls=TankCoachError)
            if capacity <= 0 or capacity > 100000:
                raise TankCoachError("gallons must be greater than 0 and at most 100000")
        state = self._load()
        if len(state["tanks"]) >= MAX_TANKS:
            raise TankCoachRefused("tank list is full; no tanks were deleted")
        tank = {
            "id": new_id("tank", [row.get("id") for row in state["tanks"]]),
            "name": clean_name,
            "source": src,
            "capacity_gallons": capacity,
            "note": clean(note, MAX_NOTE),
            "created_at": self._now(),
        }
        state["tanks"].append(tank)
        self._save(state)
        self._log("action", "Water tank added", clean_name, tank_id=tank["id"])
        return {"ok": True, "tank": tank, "limits": LIMITS}

    def _find_tank(self, state: Mapping[str, Any], tank_id: Any) -> Dict[str, Any]:
        ident = clean(tank_id, 60)
        for row in state["tanks"]:
            if row.get("id") == ident:
                return row
        raise TankCoachError("tank not found: " + (ident or "(missing)"))

    def plan(
        self,
        tank_id: Any,
        *,
        water_gallons: Any,
        bleach_percent: Any = None,
        reason: Any = "",
        label_confirmed: bool = False,
        treatment_isolated: bool = False,
    ) -> Dict[str, Any]:
        state = self._load()
        tank = self._find_tank(state, tank_id)
        if tank.get("source") != "treated":
            raise TankCoachRefused(
                "Dosing is refused for untreated or unknown water. Ask the local health "
                "department before draining or disinfecting a cistern with open connections."
            )
        clean_reason = clean(reason, 20).lower()
        if clean_reason not in REASONS:
            raise TankCoachRefused(
                "Cistern disinfection applies only after official guidance, evacuation "
                "or a long absence. Add --reason with one of: " + ", ".join(REASONS)
            )
        if label_confirmed is not True:
            raise TankCoachRefused(
                "Confirm the bleach label first: unscented liquid household bleach with "
                "5%-9% sodium hypochlorite and no added cleaners. Add --label-confirmed."
            )
        if treatment_isolated is not True:
            raise TankCoachRefused(
                "Close valves to connected water treatment units and follow their maker's "
                "instructions, or confirm none are connected. Add --treatment-isolated."
            )
        water = finite_number(water_gallons, "water-gallons", error_cls=TankCoachError)
        if water <= 0 or water > 100000:
            raise TankCoachError("water-gallons must be greater than 0 and at most 100000")
        capacity = tank.get("capacity_gallons")
        if capacity is not None and water > float(capacity):
            raise TankCoachError("water-gallons cannot exceed the tank capacity")
        percent: Optional[float] = None
        if bleach_percent not in (None, ""):
            percent = finite_number(bleach_percent, "bleach-percent", error_cls=TankCoachError)
            if percent < 5 or percent > 9:
                raise TankCoachRefused(
                    "Use unscented liquid household bleach with 5%-9% sodium hypochlorite; "
                    "the entered percent is outside that range."
                )
        cups = round(CUPS_PER_100_GALLONS * water / 100.0, 2)
        if cups <= 0:
            raise TankCoachRefused(
                "water-gallons is too small to give a measurable bleach dose at 3 cups "
                "per 100 gallons; this coach does not create a zero-cup plan."
            )
        if len(state["plans"]) >= MAX_PLANS:
            raise TankCoachRefused("plan history is full; no plans were deleted")
        plan = {
            "id": new_id("plan", [row.get("id") for row in state["plans"]]),
            "tank_id": tank["id"],
            "tank_name": tank["name"],
            "water_gallons": round(water, 2),
            "bleach_percent": percent,
            "bleach_cups": cups,
            "reason": clean_reason,
            "label_confirmed": True,
            "treatment_isolated": True,
            "created_at": self._now(),
            "steps": [
                "Confirm the tank holds treated public water and the reason fits CDC guidance.",
                "Close valves to connected water treatment units; follow their maker instructions.",
                "Put on non-porous gloves and eye protection and ventilate the area.",
                f"Add {cups:g} cups of unscented liquid household bleach (5%-9% sodium hypochlorite) for {water:g} gallons of water.",
                "Open each indoor faucet and run water until chlorine (bleach) is smelled.",
                "Turn off all faucets and let the solution stay in the tank and plumbing for at least 12 hours.",
                "Drain all water from the tank into a sanitary sewer.",
                "Refill with clean, safe water and run each faucet until no chlorine smell remains.",
            ],
            "note": (
                "Amount follows CDC cistern guidance of 3 cups per 100 gallons. Verify the "
                "CDC chart and product label before use. Do not add other cleaners."
            ),
        }
        state["plans"].append(plan)
        self._save(state)
        self._log(
            "decision",
            "Cistern disinfection plan created",
            f"{tank['name']}: {cups:g} cups for {water:g} gallons",
            plan_id=plan["id"],
        )
        return {
            "ok": True,
            "plan": plan,
            "safety": self.safety(),
            "limits": LIMITS,
            "note": plan["note"],
        }

    def list_tanks(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in self._load()["tanks"]]

    def history(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in self._load()["plans"]]

    def status(self) -> Dict[str, Any]:
        state = self._load()
        return {
            "ok": True,
            "tank_count": len(state["tanks"]),
            "plan_count": len(state["plans"]),
            "tanks": [dict(row) for row in state["tanks"]],
            "plans": [dict(row) for row in state["plans"]],
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = [
            "Water Tank Sanitizer Coach",
            f"Tanks: {data.get('tank_count', 0)}  Plans: {data.get('plan_count', 0)}",
        ]
        for row in data.get("tanks") or []:
            capacity = row.get("capacity_gallons")
            cap_text = f"{float(capacity):g} gal" if capacity is not None else "capacity not set"
            lines.append(f"- {row['id']}  {row['name']}  source={row['source']}  {cap_text}")
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=["tank-add", "tank-list", "plan", "history", "status", "safety", "sources"],
        help="tank-add, tank-list, plan, history, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="tank name or id")
    parser.add_argument("--tank", default="", help="tank id")
    parser.add_argument("--name", default="", help="tank-add: tank name")
    parser.add_argument("--source", default="unknown", help="tank-add: " + ", ".join(SOURCES))
    parser.add_argument("--gallons", default="", help="tank-add: tank capacity in gallons")
    parser.add_argument("--water-gallons", dest="water_gallons", default="", help="plan: water volume in gallons")
    parser.add_argument("--bleach-percent", dest="bleach_percent", default="", help="plan: bleach sodium hypochlorite percent (5-9)")
    parser.add_argument("--reason", default="", help="plan: " + ", ".join(REASONS))
    parser.add_argument("--label-confirmed", dest="label_confirmed", action="store_true", help="plan: bleach label checked (unscented, 5-9 percent, no other cleaners)")
    parser.add_argument("--treatment-isolated", dest="treatment_isolated", action="store_true", help="plan: treatment unit valves closed or none connected")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    coach = WaterTankCoach(workspace)
    try:
        if action == "tank-add":
            result = coach.add_tank(
                str(getattr(args, "name", "") or "").strip() or value,
                source=getattr(args, "source", "unknown"),
                gallons=getattr(args, "gallons", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                tank = result["tank"]
                print(f"Added {tank['id']}  {tank['name']}  source={tank['source']}")
                print(LIMITS)
            return 0
        if action == "tank-list":
            rows = coach.list_tanks()
            if as_json:
                print_json({"ok": True, "tanks": rows})
            elif not rows:
                print("No water tanks are saved yet.")
            else:
                for row in rows:
                    print(f"{row['id']}  {row['name']}  source={row['source']}")
            return 0
        if action == "plan":
            ident = str(getattr(args, "tank", "") or "").strip() or value
            result = coach.plan(
                ident,
                water_gallons=getattr(args, "water_gallons", ""),
                bleach_percent=getattr(args, "bleach_percent", ""),
                reason=getattr(args, "reason", ""),
                label_confirmed=bool(getattr(args, "label_confirmed", False)),
                treatment_isolated=bool(getattr(args, "treatment_isolated", False)),
            )
            if as_json:
                print_json(result)
            else:
                plan = result["plan"]
                print(f"Plan {plan['id']}  {plan['tank_name']}  {plan['bleach_cups']:g} cups for {plan['water_gallons']:g} gallons")
                for index, step in enumerate(plan["steps"], 1):
                    print(f"{index}. {step}")
                print(plan["note"])
            return 0
        if action == "history":
            rows = coach.history()
            if as_json:
                print_json({"ok": True, "plans": rows})
            elif not rows:
                print("No tank plans are saved yet.")
            else:
                for row in rows:
                    print(f"{row['id']}  {row['tank_name']}  {row['bleach_cups']:g} cups  {row['created_at']}")
            return 0
        if action == "status":
            data = coach.status()
            if as_json:
                print_json(data)
            else:
                print(coach.format_status(data))
            return 0
        if action == "safety":
            block = coach.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            rows = coach.sources()
            if as_json:
                print_json({"ok": True, "sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Tank Coach could not finish", "unknown action", as_json)
        return 2
    except TankCoachError as exc:
        fail(
            "Tank Coach could not finish",
            str(exc),
            as_json,
            refused=isinstance(exc, TankCoachRefused),
        )
        return 1 if isinstance(exc, TankCoachRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Tank Coach could not finish", str(exc), as_json)
        return 2


__all__ = [
    "CUPS_PER_100_GALLONS",
    "LIMITS",
    "PRIVACY_NOTE",
    "REASONS",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCES",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "TankCoachError",
    "TankCoachRefused",
    "WaterTankCoach",
    "add_arguments",
    "handle_cli",
]
