"""Water Budget Tracker: tank levels, logged use and days-remaining estimate.

The owner records tank capacity, current level, a reserve and daily use.  The
estimate is simple arithmetic over the last window of days.  It is not a water
quality test, leak detector or guarantee.  Stored water can grow germs, and
water in tanks must be kept safe and treated when its safety is unknown.

The estimate uses active tanks:
* usable water is the sum of each tank's level above its reserve;
* average daily use is logged use in the window divided by the calendar days
  from the first logged day in the window (or the window start) through today;
* days remaining is usable water divided by average daily use.

With no logged use in the window, no days-remaining claim is made.
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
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

STATE_FILENAME = "waterbudget.json"
SCHEMA_VERSION = 1
MAX_TANKS = 100
MAX_USES = 5000
MAX_NAME = 120
MAX_NOTE = 400
MIN_WINDOW_DAYS = 1
MAX_WINDOW_DAYS = 90
DEFAULT_WINDOW_DAYS = 7

SOURCE_IDS: Tuple[str, ...] = (
    "ready-water",
    "cdc-water-storage",
    "cdc-water-safe",
    "cdc-water-advisory",
    "cdc-water-boil-limit",
)

LIMITS = (
    "The days-remaining figure is an arithmetic estimate from owner-entered "
    "tank levels and logged use only. OffGrid has no tank sensor, leak sensor or "
    "water-quality test. Days with no logged use in the window count as zero "
    "only after the first logged day; no estimate is made with no logged use. "
    "Stored water can grow germs, and no estimate makes unknown water safe. "
    "Data stays local and unencrypted."
)

PRIVACY_NOTE = (
    "Tank names, levels, use logs and reserves stay on this machine. No account, "
    "cloud service, telemetry or water utility connection is used."
)

SAFETY = safety_block(
    "water_storage_and_rationing",
    why=(
        "Stored water can grow germs or be contaminated by chemicals. A tank "
        "estimate can be wrong if use is not logged or a tank leaks. Rationing "
        "too hard or waiting until water runs out can cause dehydration and make "
        "medical conditions worse. Children, older adults, sick people and "
        "pregnant people are at higher risk."
    ),
    recognize=(
        "Cloudy, colored or bad-smelling water; a boil-water or do-not-drink "
        "advisory; a container that held chemicals, fuel or pesticides; a tank "
        "below its reserve; no logged use for several days; more people or "
        "animals using water than the log shows; dark urine, dizziness, dry mouth "
        "or confusion; a leak or a tank that is not covered."
    ),
    safe_procedure=(
        "Keep water in clean, covered containers that never held toxic "
        "chemicals. Keep a reserve above the tank outlet and log daily use for "
        "every person and animal. Ready.gov suggests about one gallon per person "
        "per day for drinking and sanitation for planning; follow local health "
        "advice for your household. If water may be unsafe, follow local "
        "advisories and boil or treat it as directed. Check the estimate often "
        "and get more safe water early when it drops. Do not wait for an empty "
        "tank to ask for help."
    ),
    stop_and_get_help=(
        "Call local emergency services for confusion, fainting, severe "
        "dehydration, trouble breathing or a medical emergency. Call the local "
        "health department or water utility for a water advisory or suspected "
        "contamination. If you have no safe water, ask local emergency management "
        "or a trusted neighbor for help now."
    ),
    source_ids=SOURCE_IDS,
)


class WaterBudgetError(ValueError):
    """A plain-language water budget input problem."""


class WaterBudgetRefused(WaterBudgetError):
    """An owner action was refused to keep limits honest."""


def _day(value: Any, label: str) -> date:
    text = clean(value, 10)
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        raise WaterBudgetError(f"{label} must use YYYY-MM-DD") from None
    if parsed.isoformat() != text:
        raise WaterBudgetError(f"{label} must use YYYY-MM-DD")
    return parsed


def _today(clock: Any = None) -> date:
    try:
        seconds = float(clock()) if callable(clock) else datetime.now(timezone.utc).timestamp()
        return datetime.fromtimestamp(seconds, timezone.utc).date()
    except Exception:  # noqa: BLE001 - keep the tracker usable with an odd clock
        return datetime.now(timezone.utc).date()


class WaterBudgetTracker:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {
            "version": SCHEMA_VERSION,
            "tanks": [],
            "uses": [],
            "window_days": DEFAULT_WINDOW_DAYS,
        }

    def _load(self) -> Dict[str, Any]:
        state = load_state(self.root, STATE_FILENAME, {})
        if state.get("version") != SCHEMA_VERSION:
            return self._default()
        try:
            window = int(state.get("window_days") or DEFAULT_WINDOW_DAYS)
        except (TypeError, ValueError):
            window = DEFAULT_WINDOW_DAYS
        if window < MIN_WINDOW_DAYS or window > MAX_WINDOW_DAYS:
            window = DEFAULT_WINDOW_DAYS
        return {
            "version": SCHEMA_VERSION,
            "tanks": [dict(row) for row in state.get("tanks", []) if isinstance(row, dict)]
            if isinstance(state.get("tanks"), list)
            else [],
            "uses": [dict(row) for row in state.get("uses", []) if isinstance(row, dict)]
            if isinstance(state.get("uses"), list)
            else [],
            "window_days": window,
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=WaterBudgetError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "water-budget", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def _find(self, state: Mapping[str, Any], tank_id: Any) -> Dict[str, Any]:
        ident = clean(tank_id, 60)
        for row in state["tanks"]:
            if row.get("id") == ident:
                return row
        raise WaterBudgetError("tank not found: " + (ident or "(missing)"))

    def add_tank(
        self,
        name: Any,
        *,
        capacity_gallons: Any,
        level_gallons: Any = 0,
        reserve_gallons: Any = 0,
        note: Any = "",
    ) -> Dict[str, Any]:
        clean_name = clean(name, MAX_NAME)
        if not clean_name:
            raise WaterBudgetError("tank name cannot be empty")
        capacity = finite_number(capacity_gallons, "capacity-gallons", error_cls=WaterBudgetError)
        if capacity <= 0 or capacity > 1000000:
            raise WaterBudgetError("capacity-gallons must be greater than 0 and at most 1000000")
        level = finite_number(level_gallons, "level-gallons", error_cls=WaterBudgetError)
        reserve = finite_number(reserve_gallons, "reserve-gallons", error_cls=WaterBudgetError)
        if level < 0 or level > capacity:
            raise WaterBudgetError("level-gallons must be between 0 and the tank capacity")
        if reserve < 0 or reserve > capacity:
            raise WaterBudgetError("reserve-gallons must be between 0 and the tank capacity")
        state = self._load()
        if len(state["tanks"]) >= MAX_TANKS:
            raise WaterBudgetRefused("tank list is full; no tanks were deleted")
        row = {
            "id": new_id("tank", [item.get("id") for item in state["tanks"]]),
            "name": clean_name,
            "capacity_gallons": round(capacity, 2),
            "level_gallons": round(level, 2),
            "reserve_gallons": round(reserve, 2),
            "note": clean(note, MAX_NOTE),
            "active": True,
            "disabled_at": "",
            "created_at": self._now(),
            "updated_at": self._now(),
        }
        state["tanks"].append(row)
        self._save(state)
        self._log("action", "Water tank added", clean_name, tank_id=row["id"])
        return {"ok": True, "tank": row, "limits": LIMITS, "safety": self.safety()}

    def list_tanks(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in self._load()["tanks"]]

    def set_level(self, tank_id: Any, level_gallons: Any) -> Dict[str, Any]:
        state = self._load()
        tank = self._find(state, tank_id)
        if not tank.get("active"):
            raise WaterBudgetRefused("that tank is inactive")
        level = finite_number(level_gallons, "level-gallons", error_cls=WaterBudgetError)
        capacity = float(tank.get("capacity_gallons") or 0)
        if level < 0 or level > capacity:
            raise WaterBudgetError("level-gallons must be between 0 and the tank capacity")
        tank["level_gallons"] = round(level, 2)
        tank["updated_at"] = self._now()
        self._save(state)
        self._log("observation", "Water tank level updated", f"{tank['name']}: {level:g} gal", tank_id=tank["id"])
        return {"ok": True, "tank": dict(tank)}

    def disable_tank(self, tank_id: Any) -> Dict[str, Any]:
        state = self._load()
        tank = self._find(state, tank_id)
        if not tank.get("active"):
            raise WaterBudgetRefused("that tank is already inactive")
        tank["active"] = False
        tank["disabled_at"] = self._now()
        tank["updated_at"] = self._now()
        self._save(state)
        self._log("decision", "Water tank disabled", tank["name"], tank_id=tank["id"])
        return {"ok": True, "tank": dict(tank)}

    def add_use(self, gallons: Any, *, on: Any = "", note: Any = "") -> Dict[str, Any]:
        amount = finite_number(gallons, "gallons", error_cls=WaterBudgetError)
        if amount <= 0 or amount > 1000000:
            raise WaterBudgetError("gallons must be greater than 0 and at most 1000000")
        today = _today(self.clock)
        day = _day(on, "date") if clean(on, 10) else today
        if day > today:
            raise WaterBudgetError("use date cannot be in the future")
        state = self._load()
        if len(state["uses"]) >= MAX_USES:
            raise WaterBudgetRefused("use log is full; no use entries were deleted")
        row = {
            "id": new_id("use", [item.get("id") for item in state["uses"]]),
            "date": day.isoformat(),
            "gallons": round(amount, 2),
            "note": clean(note, MAX_NOTE),
            "created_at": self._now(),
        }
        state["uses"].append(row)
        self._save(state)
        self._log("observation", "Water use logged", f"{row['date']}: {row['gallons']:g} gal", use_id=row["id"])
        return {"ok": True, "use": row, "limits": LIMITS}

    def uses(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in self._load()["uses"]]

    def set_window(self, days: Any) -> Dict[str, Any]:
        try:
            if isinstance(days, bool):
                raise ValueError
            value = int(str(days).strip())
        except (TypeError, ValueError):
            raise WaterBudgetError("window-days must be a whole number") from None
        if value < MIN_WINDOW_DAYS or value > MAX_WINDOW_DAYS:
            raise WaterBudgetError(f"window-days must be between {MIN_WINDOW_DAYS} and {MAX_WINDOW_DAYS}")
        state = self._load()
        state["window_days"] = value
        self._save(state)
        return {"ok": True, "window_days": value}

    def estimate(self) -> Dict[str, Any]:
        state = self._load()
        today = _today(self.clock)
        tanks = [row for row in state["tanks"] if row.get("active")]
        total_capacity = round(sum(float(row.get("capacity_gallons") or 0) for row in tanks), 2)
        total_level = round(sum(float(row.get("level_gallons") or 0) for row in tanks), 2)
        total_reserve = round(sum(float(row.get("reserve_gallons") or 0) for row in tanks), 2)
        usable = round(
            sum(
                max(0.0, float(row.get("level_gallons") or 0) - float(row.get("reserve_gallons") or 0))
                for row in tanks
            ),
            2,
        )
        window = int(state["window_days"])
        window_start = today - timedelta(days=window - 1)
        parsed: List[Tuple[date, float]] = []
        for row in state["uses"]:
            try:
                day = _day(row.get("date"), "date")
                amount = float(row.get("gallons") or 0)
            except (WaterBudgetError, TypeError, ValueError):
                continue
            if window_start <= day <= today:
                parsed.append((day, amount))
        average: Optional[float] = None
        days_remaining: Optional[float] = None
        runs_out_on = ""
        divisor_days = 0
        window_use = round(sum(amount for _day_value, amount in parsed), 2)
        if parsed:
            first_in_window = min(day for day, _amount in parsed)
            divisor_days = (today - first_in_window).days + 1
            average = round(window_use / divisor_days, 3) if divisor_days > 0 else None
            if average is not None and average > 0 and tanks:
                days_remaining = round(usable / average, 1)
                runs_out_on = (today + timedelta(days=int(days_remaining))).isoformat()
        warnings: List[str] = []
        if not tanks:
            warnings.append("No active water tanks are saved, so no days-remaining estimate is made.")
        elif usable <= 0:
            warnings.append("No usable water is above the reserve. Get safe water now.")
        elif not parsed:
            warnings.append(
                f"No water use is logged in the last {window} day(s), so no days-remaining estimate is made."
            )
        elif days_remaining is not None and days_remaining <= 2:
            warnings.append("Estimated usable water is 2 days or less at the logged use rate. Get safe water now.")
        if tanks and total_reserve > 0 and total_level <= total_reserve:
            warnings.append("Tank level is at or below the owner-set reserve.")
        return {
            "ok": True,
            "today": today.isoformat(),
            "window_days": window,
            "window_start": window_start.isoformat(),
            "tanks": [dict(row) for row in tanks],
            "tank_count": len(tanks),
            "total_capacity_gallons": total_capacity,
            "total_level_gallons": total_level,
            "total_reserve_gallons": total_reserve,
            "usable_gallons": usable,
            "window_use_gallons": window_use,
            "divisor_days": divisor_days,
            "average_daily_use_gallons": average,
            "days_remaining": days_remaining,
            "runs_out_on": runs_out_on,
            "days_remaining_known": days_remaining is not None,
            "warnings": warnings,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def status(self) -> Dict[str, Any]:
        data = self.estimate()
        data.update(
            {
                "use_count": len(self._load()["uses"]),
                "inactive_tank_count": sum(1 for row in self._load()["tanks"] if not row.get("active")),
            }
        )
        return data

    def format_estimate(self, data: Mapping[str, Any]) -> str:
        lines = [
            "Water Budget Tracker",
            f"Active tanks: {data.get('tank_count', 0)}  Level: {float(data.get('total_level_gallons') or 0):g} gal  "
            f"Reserve: {float(data.get('total_reserve_gallons') or 0):g} gal  "
            f"Usable: {float(data.get('usable_gallons') or 0):g} gal",
        ]
        for tank in data.get("tanks") or []:
            lines.append(
                f"- {tank.get('id')}  {tank.get('name')}  {float(tank.get('level_gallons') or 0):g}/"
                f"{float(tank.get('capacity_gallons') or 0):g} gal  reserve {float(tank.get('reserve_gallons') or 0):g} gal"
            )
        avg = data.get("average_daily_use_gallons")
        if avg is None:
            lines.append(
                f"Average use: not available (no logged use in the {data.get('window_days', DEFAULT_WINDOW_DAYS)}-day window)"
            )
        else:
            lines.append(
                f"Average use: {float(avg):g} gal/day over {data.get('divisor_days', 0)} day(s) "
                f"(window starts {data.get('window_start', '')})"
            )
        if data.get("days_remaining") is not None:
            lines.append(
                f"Estimated days remaining: {float(data['days_remaining']):g} (runs out around {data.get('runs_out_on', '')})"
            )
        else:
            lines.append("Estimated days remaining: not available")
        for warning in data.get("warnings") or []:
            lines.append("WARNING: " + str(warning))
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "tank-add",
            "tank-list",
            "level-set",
            "tank-disable",
            "use-add",
            "use-list",
            "window-set",
            "estimate",
            "status",
            "safety",
            "sources",
        ],
        help="tank-add, tank-list, level-set, tank-disable, use-add, use-list, window-set, estimate, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="tank name or id")
    parser.add_argument("--tank", default="", help="tank id")
    parser.add_argument("--name", default="", help="tank-add: tank name")
    parser.add_argument("--capacity-gallons", dest="capacity_gallons", default="", help="tank-add: capacity in gallons")
    parser.add_argument("--level-gallons", dest="level_gallons", default="", help="tank-add or level-set: current level in gallons (tank-add default: 0)")
    parser.add_argument("--reserve-gallons", dest="reserve_gallons", default="", help="tank-add: reserve in gallons (default: 0)")
    parser.add_argument("--gallons", default="", help="use-add: gallons used, or level-set alias")
    parser.add_argument("--date", default="", help="use-add: date YYYY-MM-DD (default today UTC)")
    parser.add_argument("--window-days", dest="window_days", default="", help="window-set: days from 1 to 90")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    tracker = WaterBudgetTracker(workspace)
    try:
        if action == "tank-add":
            result = tracker.add_tank(
                str(getattr(args, "name", "") or "").strip() or value,
                capacity_gallons=getattr(args, "capacity_gallons", ""),
                level_gallons=str(getattr(args, "level_gallons", "") or "0"),
                reserve_gallons=str(getattr(args, "reserve_gallons", "") or "0"),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["tank"]
                print(
                    f"Added tank {row['id']}  {row['name']}  {row['level_gallons']:g}/"
                    f"{row['capacity_gallons']:g} gal  reserve {row['reserve_gallons']:g} gal"
                )
            return 0
        if action == "tank-list":
            rows = tracker.list_tanks()
            if as_json:
                print_json({"ok": True, "tanks": rows})
            elif not rows:
                print("No water tanks are saved.")
            else:
                for row in rows:
                    print(
                        f"{row['id']}  {row['name']}  {row['level_gallons']:g}/{row['capacity_gallons']:g} gal  "
                        f"reserve {row['reserve_gallons']:g} gal  active={row.get('active')}"
                    )
            return 0
        if action == "level-set":
            ident = str(getattr(args, "tank", "") or "").strip() or value
            level_raw = str(getattr(args, "level_gallons", "") or "")
            result = tracker.set_level(ident, level_raw if level_raw != "" else getattr(args, "gallons", ""))
            if as_json:
                print_json(result)
            else:
                row = result["tank"]
                print(f"Tank {row['id']} level is now {row['level_gallons']:g} gal.")
            return 0
        if action == "tank-disable":
            ident = str(getattr(args, "tank", "") or "").strip() or value
            result = tracker.disable_tank(ident)
            if as_json:
                print_json(result)
            else:
                print(f"Tank {result['tank']['id']} is now inactive.")
            return 0
        if action == "use-add":
            result = tracker.add_use(
                getattr(args, "gallons", ""),
                on=getattr(args, "date", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["use"]
                print(f"Logged {row['gallons']:g} gal on {row['date']}.")
            return 0
        if action == "use-list":
            rows = tracker.uses()
            if as_json:
                print_json({"ok": True, "uses": rows})
            elif not rows:
                print("No water use is logged.")
            else:
                for row in rows:
                    print(f"{row['id']}  {row['date']}  {row['gallons']:g} gal  {row.get('note', '')}".rstrip())
            return 0
        if action == "window-set":
            result = tracker.set_window(str(getattr(args, "window_days", "") or "").strip() or value)
            if as_json:
                print_json(result)
            else:
                print(f"Water budget window is now {result['window_days']} day(s).")
            return 0
        if action in ("estimate", "status"):
            data = tracker.status()
            if as_json:
                print_json(data)
            else:
                print(tracker.format_estimate(data))
            return 0
        if action == "safety":
            block = tracker.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            rows = tracker.sources()
            if as_json:
                print_json({"ok": True, "sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Water Budget Tracker could not finish", "unknown action", as_json)
        return 2
    except WaterBudgetError as exc:
        fail("Water Budget Tracker could not finish", str(exc), as_json, refused=isinstance(exc, WaterBudgetRefused))
        return 1 if isinstance(exc, WaterBudgetRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Water Budget Tracker could not finish", str(exc), as_json)
        return 2


__all__ = [
    "LIMITS",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "WaterBudgetError",
    "WaterBudgetRefused",
    "WaterBudgetTracker",
    "add_arguments",
    "handle_cli",
]
