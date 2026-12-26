"""Seasonal Migration Planner: local household move checklist and dates.

Plan a seasonal move between two owner-entered sites.  OffGrid has no weather
feed, maps, traffic, GPS or booking service.  It stores dates, checklists and
notes, and warns about cold, heat, flood, power-outage and travel hazards from
official sources.  Nothing is sent or shared unless the owner exports it by
hand.
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple

from .field_p5common import (
    clean,
    fail,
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

STATE_FILENAME = "migration.json"
SCHEMA_VERSION = 1
MAX_PLANS = 100
MAX_NAME = 120
MAX_SITE = 120
MAX_NOTE = 500

CHECK_LABELS: Dict[str, str] = {
    "route_weather": "Check route forecast, road closings and daylight before travel",
    "water_food": "Pack water, food and a way to keep food cold or cook safely",
    "power_plan": "Plan for power outages, fuel and safe generator or battery use",
    "pets_plan": "Plan for pets, livestock, feed, water and safe transport",
    "meds_plan": "Pack medicines, prescriptions and a copy of the care plan",
    "home_secure": "Secure water, power, heat, animals and buildings at the leaving site",
    "contact_plan": "Share the travel plan and check-in times with a trusted person",
}
REQUIRED_CHECKS: Tuple[str, ...] = tuple(CHECK_LABELS)

SOURCE_IDS: Tuple[str, ...] = (
    "ready-plan",
    "ready-power-outages",
    "nws-cold",
    "nws-heat",
    "nws-flood",
    "nws-snow",
    "cdc-co",
)

LIMITS = (
    "OffGrid stores owner-entered plans only. It has no weather, map, traffic, "
    "GPS or booking data and cannot promise a route or site is safe. Checklist "
    "items are owner records, not verified travel readiness. Check official "
    "weather and road notices and local officials before travel. Data stays "
    "local."
)

PRIVACY_NOTE = (
    "Sites, dates, household counts and checklists stay on this machine. No "
    "account, cloud service, telemetry or location tracking is used."
)

SAFETY = safety_block(
    "seasonal_travel_and_site_change",
    why=(
        "Seasonal travel can run into extreme cold, heat, snow, ice, storms and "
        "flood water. A site left empty can freeze, flood, lose power or need "
        "care for animals. A generator or fuel heater used carelessly can kill "
        "with carbon monoxide. A plan on paper does not make a trip safe."
    ),
    recognize=(
        "A forecast or official notice for snow, ice, flood, high wind, extreme "
        "heat or cold; a road covered by water or barred by a closure sign; a "
        "vehicle not ready for the season; no check-in contact; a generator or "
        "fuel heater near a door, window or garage; an unsecured water or power "
        "system; pets or livestock without a plan."
    ),
    safe_procedure=(
        "Check official weather and road notices before travel and delay when "
        "conditions are dangerous. Never drive or walk into flood water. Carry "
        "water, food, medicines, warm layers, a phone charger and an emergency "
        "kit. Keep a check-in plan with a trusted person. Before leaving, "
        "secure water, power and heat, arrange animal care and turn off what "
        "should be off. Use generators only outdoors, at least 20 feet from "
        "windows, doors and attached garages, and never plug one into house "
        "wiring. Install working carbon monoxide alarms at both sites."
    ),
    stop_and_get_help=(
        "Call local emergency services for a crash, injury, carbon monoxide "
        "signs, fire, downed power line, flood water trapping someone or a "
        "medical emergency. If the route is closed or unsafe, stay put and call "
        "for local help. Follow dispatcher and local official instructions."
    ),
    source_ids=SOURCE_IDS,
)


class MigrationError(ValueError):
    """A plain-language migration plan problem."""


class MigrationRefused(MigrationError):
    """An owner action was refused to keep the record bounded."""


def _day(value: Any, label: str) -> date:
    text = clean(value, 10)
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise MigrationError(f"{label} must use YYYY-MM-DD") from None


def _today(value: Any = None) -> date:
    text = clean(value, 10)
    if text:
        return _day(text, "on")
    return datetime.now(timezone.utc).date()


def _check_key(value: Any) -> str:
    key = clean(value, 40).lower().replace("-", "_").replace(" ", "_")
    if key not in CHECK_LABELS:
        raise MigrationError("checklist key must be one of: " + ", ".join(REQUIRED_CHECKS))
    return key


class MigrationPlanner:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _load(self) -> Dict[str, Any]:
        state = load_state(self.root, STATE_FILENAME, {})
        if state.get("version") != SCHEMA_VERSION:
            return {"version": SCHEMA_VERSION, "plans": []}
        return {
            "version": SCHEMA_VERSION,
            "plans": [dict(row) for row in state.get("plans", []) if isinstance(row, dict)]
            if isinstance(state.get("plans"), list)
            else [],
        }

    def _save(self, state: Dict[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, state, error_cls=MigrationError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "migration", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def add_plan(
        self,
        name: Any,
        *,
        from_site: Any,
        to_site: Any,
        depart: Any,
        return_date: Any,
        household: Any = 1,
        note: Any = "",
    ) -> Dict[str, Any]:
        clean_name = clean(name, MAX_NAME)
        if not clean_name:
            raise MigrationError("plan name cannot be empty")
        origin = clean(from_site, MAX_SITE)
        destination = clean(to_site, MAX_SITE)
        if not origin or not destination:
            raise MigrationError("from-site and to-site are required")
        if origin.lower() == destination.lower():
            raise MigrationError("from-site and to-site must be different")
        depart_day = _day(depart, "depart")
        return_day = _day(return_date, "return")
        if return_day <= depart_day:
            raise MigrationError("return date must be after depart date")
        try:
            people = int(household)
        except (TypeError, ValueError):
            raise MigrationError("household must be a whole number") from None
        if people < 1 or people > 100:
            raise MigrationError("household must be between 1 and 100")
        state = self._load()
        if len(state["plans"]) >= MAX_PLANS:
            raise MigrationRefused("plan list is full; no plans were deleted")
        plan = {
            "id": new_id("move", [row.get("id") for row in state["plans"]]),
            "name": clean_name,
            "from_site": origin,
            "to_site": destination,
            "depart": depart_day.isoformat(),
            "return": return_day.isoformat(),
            "household": people,
            "note": clean(note, MAX_NOTE),
            "status": "open",
            "checklist": {key: False for key in REQUIRED_CHECKS},
            "created_at": self._now(),
        }
        state["plans"].append(plan)
        self._save(state)
        self._log("action", "Seasonal migration plan added", clean_name, plan_id=plan["id"])
        return {"ok": True, "plan": plan, "limits": LIMITS, "privacy_note": PRIVACY_NOTE}

    def _find(self, state: Mapping[str, Any], plan_id: Any) -> Dict[str, Any]:
        ident = clean(plan_id, 60)
        for row in state["plans"]:
            if row.get("id") == ident:
                return row
        raise MigrationError("plan not found: " + (ident or "(missing)"))

    def set_check(self, plan_id: Any, key: Any, done: bool = True) -> Dict[str, Any]:
        state = self._load()
        plan = self._find(state, plan_id)
        if plan.get("status") != "open":
            raise MigrationRefused("that plan is closed; reopen is not needed for a new plan")
        check = _check_key(key)
        plan.setdefault("checklist", {})[check] = bool(done)
        plan["updated_at"] = self._now()
        self._save(state)
        self._log("action", "Migration checklist updated", f"{check}={'done' if done else 'not done'}", plan_id=plan["id"])
        return {"ok": True, "plan": plan}

    def close_plan(self, plan_id: Any) -> Dict[str, Any]:
        state = self._load()
        plan = self._find(state, plan_id)
        if plan.get("status") != "open":
            raise MigrationRefused("that plan is already closed")
        plan["status"] = "closed"
        plan["closed_at"] = self._now()
        self._save(state)
        self._log("action", "Seasonal migration plan closed", plan["name"], plan_id=plan["id"])
        return {"ok": True, "plan": plan}

    def view(self, plan: Mapping[str, Any], *, on: Any = None) -> Dict[str, Any]:
        today = _today(on)
        try:
            depart_day = date.fromisoformat(str(plan.get("depart")))
            return_day = date.fromisoformat(str(plan.get("return")))
        except ValueError:
            depart_day = return_day = today
        checklist = plan.get("checklist") if isinstance(plan.get("checklist"), Mapping) else {}
        done = [key for key in REQUIRED_CHECKS if checklist.get(key)]
        missing = [key for key in REQUIRED_CHECKS if not checklist.get(key)]
        if today < depart_day:
            phase = "before_departure"
        elif today <= return_day:
            phase = "away"
        else:
            phase = "after_return"
        return {
            "id": plan.get("id"),
            "name": plan.get("name"),
            "from_site": plan.get("from_site"),
            "to_site": plan.get("to_site"),
            "depart": plan.get("depart"),
            "return": plan.get("return"),
            "household": plan.get("household"),
            "status": plan.get("status"),
            "note": plan.get("note", ""),
            "checklist": {key: bool(checklist.get(key)) for key in REQUIRED_CHECKS},
            "checklist_labels": dict(CHECK_LABELS),
            "done_count": len(done),
            "missing": missing,
            "complete": not missing,
            "phase": phase,
            "days_until_departure": (depart_day - today).days,
            "trip_days": (return_day - depart_day).days,
        }

    def list_plans(self, *, on: Any = None, include_closed: bool = False) -> List[Dict[str, Any]]:
        rows = self._load()["plans"]
        if not include_closed:
            rows = [row for row in rows if row.get("status") == "open"]
        return [self.view(row, on=on) for row in rows]

    def show(self, plan_id: Any, *, on: Any = None) -> Dict[str, Any]:
        state = self._load()
        plan = self._find(state, plan_id)
        return self.view(plan, on=on)

    def status(self, *, on: Any = None) -> Dict[str, Any]:
        plans = self.list_plans(on=on, include_closed=True)
        open_plans = [row for row in plans if row.get("status") == "open"]
        return {
            "ok": True,
            "plan_count": len(open_plans),
            "closed_count": len(plans) - len(open_plans),
            "plans": plans,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_plan(self, plan: Mapping[str, Any]) -> str:
        lines = [
            f"Plan {plan.get('id')}  {plan.get('name')}  [{plan.get('status')}]",
            f"From {plan.get('from_site')} to {plan.get('to_site')}",
            f"Depart {plan.get('depart')}  Return {plan.get('return')}  Household: {plan.get('household')}",
            f"Phase: {plan.get('phase')}  Days until departure: {plan.get('days_until_departure')}",
        ]
        for key in REQUIRED_CHECKS:
            mark = "x" if (plan.get("checklist") or {}).get(key) else " "
            lines.append(f"[{mark}] {CHECK_LABELS[key]}")
        lines.append("Complete: " + ("yes" if plan.get("complete") else "no"))
        return "\n".join(lines)

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = [
            "Seasonal Migration Planner",
            f"Open plans: {data.get('plan_count', 0)}  Closed: {data.get('closed_count', 0)}",
        ]
        for row in data.get("plans") or []:
            lines.append(
                f"- {row['id']}  {row['name']}  {row['from_site']} -> {row['to_site']}  "
                f"{row['depart']} to {row['return']}  {row['status']}  checklist {row['done_count']}/{len(REQUIRED_CHECKS)}"
            )
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=["plan-add", "plan-list", "plan-show", "checklist-set", "plan-close", "status", "safety", "sources"],
        help="plan-add, plan-list, plan-show, checklist-set, plan-close, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="plan name or id")
    parser.add_argument("--plan", default="", help="plan id")
    parser.add_argument("--name", default="", help="plan-add: plan name")
    parser.add_argument("--from", dest="from_site", default="", help="plan-add: leaving site")
    parser.add_argument("--to", dest="to_site", default="", help="plan-add: destination site")
    parser.add_argument("--depart", default="", help="plan-add: depart date YYYY-MM-DD")
    parser.add_argument("--return", dest="return_date", default="", help="plan-add: return date YYYY-MM-DD")
    parser.add_argument("--household", default="1", help="plan-add: number of people")
    parser.add_argument("--key", default="", help="checklist-set: " + ", ".join(REQUIRED_CHECKS))
    parser.add_argument("--done", action="store_true", help="checklist-set: mark done")
    parser.add_argument("--undone", action="store_true", help="checklist-set: mark not done")
    parser.add_argument("--on", default="", help="plan-list, plan-show, status: date YYYY-MM-DD for phase (default today UTC)")
    parser.add_argument("--all", dest="include_all", action="store_true", help="plan-list or status: include closed plans in list")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    planner = MigrationPlanner(workspace)
    try:
        if action == "plan-add":
            result = planner.add_plan(
                str(getattr(args, "name", "") or "").strip() or value,
                from_site=getattr(args, "from_site", ""),
                to_site=getattr(args, "to_site", ""),
                depart=getattr(args, "depart", ""),
                return_date=getattr(args, "return_date", ""),
                household=getattr(args, "household", "1"),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                print(planner.format_plan(planner.view(result["plan"], on=getattr(args, "on", ""))))
                print(LIMITS)
            return 0
        if action == "plan-list":
            rows = planner.list_plans(
                on=getattr(args, "on", ""),
                include_closed=bool(getattr(args, "include_all", False)),
            )
            if as_json:
                print_json({"ok": True, "plans": rows})
            elif not rows:
                print("No seasonal migration plans are saved yet.")
            else:
                for row in rows:
                    print(
                        f"{row['id']}  {row['name']}  {row['depart']} to {row['return']}  "
                        f"{row['status']}  checklist {row['done_count']}/{len(REQUIRED_CHECKS)}"
                    )
            return 0
        if action == "plan-show":
            ident = str(getattr(args, "plan", "") or "").strip() or value
            row = planner.show(ident, on=getattr(args, "on", ""))
            if as_json:
                print_json({"ok": True, "plan": row, **row})
            else:
                print(planner.format_plan(row))
            return 0
        if action == "checklist-set":
            ident = str(getattr(args, "plan", "") or "").strip() or value
            if bool(getattr(args, "done", False)) == bool(getattr(args, "undone", False)):
                fail(
                    "Migration Planner could not finish",
                    "Use --done or --undone with --key",
                    as_json,
                )
                return 2
            result = planner.set_check(ident, getattr(args, "key", ""), done=bool(getattr(args, "done", False)))
            if as_json:
                print_json(result)
            else:
                print(planner.format_plan(planner.view(result["plan"], on=getattr(args, "on", ""))))
            return 0
        if action == "plan-close":
            ident = str(getattr(args, "plan", "") or "").strip() or value
            result = planner.close_plan(ident)
            if as_json:
                print_json(result)
            else:
                print(f"Plan {result['plan']['id']} is closed.")
            return 0
        if action == "status":
            data = planner.status(on=getattr(args, "on", ""))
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
        fail("Migration Planner could not finish", "unknown action", as_json)
        return 2
    except MigrationError as exc:
        fail(
            "Migration Planner could not finish",
            str(exc),
            as_json,
            refused=isinstance(exc, MigrationRefused),
        )
        return 1 if isinstance(exc, MigrationRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Migration Planner could not finish", str(exc), as_json)
        return 2


__all__ = [
    "CHECK_LABELS",
    "LIMITS",
    "MigrationError",
    "MigrationPlanner",
    "MigrationRefused",
    "PRIVACY_NOTE",
    "REQUIRED_CHECKS",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "add_arguments",
    "handle_cli",
]
