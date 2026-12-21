"""Generator runtime, fuel and maintenance tracker with safety interlocks.

This module keeps a local record for each generator: runtime hours (the total
time the generator has run), fuel readings, maintenance reminders, and an
optional automatic-start rule.  It never talks to a generator by itself.  A
real start or stop only happens through a callback that the caller supplies,
and no start callback is supplied by default.

Automatic start is OFF for every new generator and stays off until a person
turns it on.  Even when it is on, every safety interlock must pass:

* the recorded location is outdoors (never indoors, in a garage, in an
  enclosed space, or unknown), because generator exhaust can cause deadly
  carbon monoxide poisoning;
* the distance from doors, windows and vents is at least 20 feet (6 m), per
  CDC and CPSC generator guidance;
* the fuel level is known and at least 25 percent (a reserve so the generator
  never runs dry);
* no fault is recorded, manual stop is not on, and maintenance is not overdue.

Any unknown value blocks automatic start.  Every decision, start, stop,
override and service is written to the shared local action record
(``offgrid.field_log``) so the daily digest can show why it happened.

Nothing here is safety-rated hardware.  Keep the generator's own carbon
monoxide alarm, interlocks and the manufacturer's manual in charge.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from .field_log import FieldLogError, record as log_record
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "generator.json"
SCHEMA_VERSION = 1

MAX_GENERATORS = 50
MAX_FUEL_READINGS = 200
MAX_EVENTS = 100

DEFAULT_SERVICE_INTERVAL_HOURS = 100.0
MAINTENANCE_DUE_SOON_RATIO = 0.9
CO_LOCATIONS = ("outdoors", "garage", "indoors", "enclosed", "unknown")
CO_MIN_DISTANCE_FT = 20.0
FUEL_RESERVE_PERCENT = 25.0

CO_SOURCE_NOTE = (
    "Sources: CDC carbon monoxide generator safety and CPSC portable generator "
    "safety alert: run generators outdoors only, at least 20 feet (6 m) from "
    "doors, windows and vents."
)


class PowerError(ValueError):
    """Raised when a generator record or request is not valid."""


# --------------------------------------------------------------------------
# small validators
# --------------------------------------------------------------------------
def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())[:limit]


def _text(value: Any, label: str, *, required: bool = False, limit: int = 120) -> str:
    text = _clean(value, limit)
    if required and not text:
        raise PowerError(f"{label} is required")
    return text


def _number(
    value: Any,
    label: str,
    *,
    minimum: Optional[float] = None,
    maximum: Optional[float] = None,
    required: bool = True,
) -> Optional[float]:
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise PowerError(f"{label} must be a number")
        return None
    if isinstance(value, bool):
        raise PowerError(f"{label} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise PowerError(f"{label} must be a number") from None
    if number != number or number in (float("inf"), float("-inf")):
        raise PowerError(f"{label} must be a finite number")
    if minimum is not None and number < minimum:
        raise PowerError(f"{label} must be at least {minimum:g}")
    if maximum is not None and number > maximum:
        raise PowerError(f"{label} must be at most {maximum:g}")
    return number


def _flag(value: Any, label: str) -> bool:
    if isinstance(value, bool):
        return value
    raise PowerError(f"{label} must be on or off")


def _location(value: Any) -> str:
    loc = str(value or "").strip().lower()
    if loc not in CO_LOCATIONS:
        raise PowerError(
            "co_location must be one of: " + ", ".join(CO_LOCATIONS)
        )
    return loc


def _ident(ident: Any) -> str:
    text = _clean(ident, 80).lower()
    if not text:
        raise PowerError("choose a generator by its id or name")
    return text


def _new_id(name: str, taken: set) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "generator"
    base = base[:40]
    candidate = base
    index = 2
    while candidate in taken:
        candidate = f"{base}-{index}"
        index += 1
    return candidate


def _round(value: Optional[float], places: int = 2) -> Optional[float]:
    if value is None:
        return None
    return round(float(value), places)


def _stamp(clock: Optional[Callable[[], float]] = None) -> str:
    return utc_stamp(clock)


# --------------------------------------------------------------------------
# calculations
# --------------------------------------------------------------------------
def fuel_trend(readings: Any) -> Dict[str, Any]:
    """Return an honest fuel trend from runtime-stamped fuel readings.

    Readings are ``{hours, percent, at}`` rows.  A refuel (a later reading that
    is higher than the one before it) starts a new span, so older fuel does
    not distort the current trend.  Fewer than two usable readings, or no
    runtime hours between them, returns ``available: False`` instead of a
    made-up number.
    """
    rows: List[Tuple[float, float]] = []
    for row in readings if isinstance(readings, list) else []:
        if not isinstance(row, Mapping):
            continue
        try:
            hours = float(row.get("hours"))
            percent = float(row.get("percent"))
        except (TypeError, ValueError):
            continue
        if hours != hours or percent != percent:
            continue
        rows.append((hours, percent))
    rows.sort(key=lambda pair: pair[0])
    if len(rows) < 2:
        return {
            "available": False,
            "percent_per_hour": None,
            "hours_to_reserve": None,
            "message": "Not enough fuel readings yet for a trend. Record fuel at two different runtime hours.",
        }
    # Restart the span at the last refuel so only the current tank is measured.
    start = 0
    for index in range(1, len(rows)):
        if rows[index][1] > rows[index - 1][1]:
            start = index
    span = rows[start:]
    if len(span) < 2:
        return {
            "available": False,
            "percent_per_hour": None,
            "hours_to_reserve": None,
            "message": "Not enough fuel readings yet for a trend. Record fuel at two different runtime hours.",
        }
    first_hours, first_percent = span[0]
    last_hours, last_percent = span[-1]
    delta_hours = last_hours - first_hours
    if delta_hours <= 0:
        return {
            "available": False,
            "percent_per_hour": None,
            "hours_to_reserve": None,
            "message": "Not enough fuel readings at different runtime hours for a trend.",
        }
    used = first_percent - last_percent
    if used <= 0:
        return {
            "available": True,
            "percent_per_hour": 0.0,
            "hours_to_reserve": None,
            "message": "The fuel level has not gone down over the recorded runtime.",
        }
    rate = used / delta_hours
    remaining_above_reserve = max(0.0, last_percent - FUEL_RESERVE_PERCENT)
    hours_left = remaining_above_reserve / rate if rate > 0 else None
    message = f"Using about {rate:.2f}% of the tank per runtime hour"
    if hours_left is not None:
        message += (
            f"; about {hours_left:.1f} runtime hours before the "
            f"{FUEL_RESERVE_PERCENT:g}% reserve"
        )
    return {
        "available": True,
        "percent_per_hour": round(rate, 4),
        "hours_to_reserve": _round(hours_left, 2),
        "message": message + ".",
    }


def maintenance_status(
    runtime_hours: float, last_service_hours: float, interval_hours: float
) -> Dict[str, Any]:
    """Plain-language oil and service reminder from runtime hours."""
    used = max(0.0, float(runtime_hours) - float(last_service_hours))
    interval = float(interval_hours)
    remaining = interval - used
    ratio = used / interval if interval > 0 else 0.0
    if ratio >= 1.0:
        state = "overdue"
        message = (
            f"Service is overdue: {used:.1f} hours since the last service "
            f"(reminder every {interval:g} hours)."
        )
    elif ratio >= MAINTENANCE_DUE_SOON_RATIO:
        state = "due-soon"
        message = (
            f"Service is due soon: {used:.1f} of {interval:g} hours used, "
            f"{max(0.0, remaining):.1f} hours left."
        )
    else:
        state = "ok"
        message = (
            f"Service is fine: {used:.1f} of {interval:g} hours used."
        )
    return {
        "status": state,
        "used_hours": _round(used, 2),
        "remaining_hours": _round(remaining, 2),
        "interval_hours": round(interval, 2),
        "last_service_hours": _round(float(last_service_hours), 2),
        "message": message,
    }


def evaluate_autostart(
    generator: Mapping[str, Any],
    *,
    fuel_percent: Optional[float] = None,
    now_fault: Optional[str] = None,
) -> Dict[str, Any]:
    """Check every safety interlock without saving or starting anything.

    ``fuel_percent`` overrides the stored reading when given.  Any unknown
    value fails its check.  The result is ``{"allowed": bool, "checks": [...],
    "reasons": [...]}`` where each check has ``id``, ``ok`` and ``detail``.
    """
    checks: List[Dict[str, Any]] = []
    reasons: List[str] = []

    def add(ident: str, ok: bool, detail: str) -> None:
        checks.append({"id": ident, "ok": bool(ok), "detail": detail})
        if not ok:
            reasons.append(detail)

    add(
        "autostart_enabled",
        bool(generator.get("autostart_enabled")),
        "Automatic start is on."
        if generator.get("autostart_enabled")
        else "Automatic start is off. A person must turn it on before it can work.",
    )

    manual_stop = bool(generator.get("manual_stop"))
    stop_reason = _clean(generator.get("manual_stop_reason"), 160)
    add(
        "manual_stop",
        not manual_stop,
        "Manual stop is not set."
        if not manual_stop
        else "Manual stop is on"
        + (f" ({stop_reason})" if stop_reason else "")
        + ". Clear it before automatic start can work.",
    )

    fault = _clean(now_fault if now_fault is not None else generator.get("fault"), 200)
    add(
        "fault",
        not fault,
        "No fault is recorded."
        if not fault
        else f"A fault is recorded: {fault}. Fix it before automatic start.",
    )

    location = str(generator.get("co_location") or "unknown").strip().lower()
    if location == "outdoors":
        add(
            "carbon_monoxide_location",
            True,
            "The generator is recorded as outdoors (carbon monoxide check).",
        )
    elif location == "unknown":
        add(
            "carbon_monoxide_location",
            False,
            "The location is unknown. Automatic start needs an outdoor spot away "
            "from doors, windows and vents, because generator exhaust can cause "
            "deadly carbon monoxide poisoning.",
        )
    else:
        add(
            "carbon_monoxide_location",
            False,
            f"The recorded location is {location}. Automatic start only works "
            "outdoors: exhaust can cause deadly carbon monoxide poisoning "
            "indoors, in a garage or in any enclosed space.",
        )

    distance_raw = generator.get("distance_ft")
    distance: Optional[float] = None
    if isinstance(distance_raw, (int, float)) and not isinstance(distance_raw, bool):
        if distance_raw == distance_raw and 0 <= float(distance_raw) < 100000:
            distance = float(distance_raw)
    if distance is None:
        add(
            "carbon_monoxide_distance",
            False,
            "The distance from doors, windows and vents is unknown. Automatic "
            f"start needs at least {CO_MIN_DISTANCE_FT:g} feet (6 m).",
        )
    elif distance < CO_MIN_DISTANCE_FT:
        add(
            "carbon_monoxide_distance",
            False,
            f"The generator is recorded {distance:g} feet from doors, windows or "
            f"vents. Automatic start needs at least {CO_MIN_DISTANCE_FT:g} feet "
            "(6 m).",
        )
    else:
        add(
            "carbon_monoxide_distance",
            True,
            f"The generator is recorded {distance:g} feet from doors, windows and vents.",
        )

    stored_fuel = generator.get("fuel_percent")
    fuel: Optional[float] = None
    for candidate in (fuel_percent, stored_fuel):
        if candidate is None or isinstance(candidate, bool):
            continue
        try:
            value = float(candidate)
        except (TypeError, ValueError):
            continue
        if value == value and value not in (float("inf"), float("-inf")):
            fuel = value
            break
    if fuel is None:
        add(
            "fuel",
            False,
            "The fuel level is unknown. Record the fuel level before automatic "
            f"start; it needs at least {FUEL_RESERVE_PERCENT:g}% in the tank.",
        )
    elif fuel < FUEL_RESERVE_PERCENT:
        add(
            "fuel",
            False,
            f"The fuel level is {fuel:g}%, below the {FUEL_RESERVE_PERCENT:g}% "
            "reserve. Add fuel before automatic start.",
        )
    else:
        add(
            "fuel",
            True,
            f"The fuel level is {fuel:g}%, at or above the "
            f"{FUEL_RESERVE_PERCENT:g}% reserve.",
        )

    try:
        service = maintenance_status(
            float(generator.get("runtime_hours") or 0.0),
            float(generator.get("last_service_hours") or 0.0),
            float(
                generator.get("service_interval_hours")
                or DEFAULT_SERVICE_INTERVAL_HOURS
            ),
        )
    except (TypeError, ValueError):
        service = {"status": "overdue", "message": "Service hours are not valid."}
    add(
        "maintenance",
        service["status"] != "overdue",
        "Maintenance is not overdue."
        if service["status"] != "overdue"
        else service["message"] + " Service it before automatic start.",
    )

    return {
        "allowed": all(item["ok"] for item in checks),
        "checks": checks,
        "reasons": reasons,
    }


# --------------------------------------------------------------------------
# tracker
# --------------------------------------------------------------------------
class PowerTracker:
    """Local generator and fuel records for one workspace."""

    def __init__(
        self,
        root: Path,
        *,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.path = self.root / STATE_DIRECTORY / STATE_FILENAME
        self.clock = clock
        self._lock = threading.Lock()

    # -- storage ----------------------------------------------------------
    def _empty(self) -> Dict[str, Any]:
        return {"version": SCHEMA_VERSION, "generators": []}

    def _load(self) -> Dict[str, Any]:
        raw = read_private_json(self.root, self.path)
        if not isinstance(raw, Mapping):
            return self._empty()
        if raw.get("version") != SCHEMA_VERSION:
            raise PowerError("the generator file has an unknown version")
        items = raw.get("generators")
        if not isinstance(items, list):
            raise PowerError("the generator file has an invalid shape")
        cleaned: List[Dict[str, Any]] = []
        for item in items:
            if isinstance(item, Mapping) and item.get("id"):
                cleaned.append(self._normalize(dict(item)))
        return {"version": SCHEMA_VERSION, "generators": cleaned[:MAX_GENERATORS]}

    def _save(self, data: Mapping[str, Any]) -> None:
        if not safe_state_path(self.root, self.path):
            raise PowerError("the generator file path is not safe to write")
        write_private_json(
            self.root,
            self.path,
            data,
            error_cls=PowerError,
            invalid_message="the generator file path is not safe to write",
            failure_prefix="the generator file could not be saved",
        )

    @staticmethod
    def _normalize(row: Dict[str, Any]) -> Dict[str, Any]:
        row["id"] = _clean(row.get("id"), 60).lower()
        row["name"] = _clean(row.get("name"), 80) or row["id"]
        row["make"] = _clean(row.get("make"), 80)
        row["model"] = _clean(row.get("model"), 80)
        row["runtime_hours"] = float(row.get("runtime_hours") or 0.0)
        fuel = row.get("fuel_percent")
        if fuel is not None and not isinstance(fuel, bool):
            try:
                value = float(fuel)
                row["fuel_percent"] = value if 0.0 <= value <= 100.0 else None
            except (TypeError, ValueError):
                row["fuel_percent"] = None
        else:
            row["fuel_percent"] = None
        try:
            interval = float(row.get("service_interval_hours") or DEFAULT_SERVICE_INTERVAL_HOURS)
        except (TypeError, ValueError):
            interval = DEFAULT_SERVICE_INTERVAL_HOURS
        row["service_interval_hours"] = interval if interval > 0 else DEFAULT_SERVICE_INTERVAL_HOURS
        row["last_service_hours"] = float(row.get("last_service_hours") or 0.0)
        loc = str(row.get("co_location") or "unknown").strip().lower()
        row["co_location"] = loc if loc in CO_LOCATIONS else "unknown"
        distance = row.get("distance_ft")
        if isinstance(distance, (int, float)) and not isinstance(distance, bool):
            row["distance_ft"] = float(distance)
        else:
            row["distance_ft"] = None
        row["autostart_enabled"] = bool(row.get("autostart_enabled"))
        row["manual_stop"] = bool(row.get("manual_stop"))
        row["manual_stop_reason"] = _clean(row.get("manual_stop_reason"), 160)
        row["fault"] = _clean(row.get("fault"), 200)
        readings = row.get("fuel_readings")
        row["fuel_readings"] = list(readings)[-MAX_FUEL_READINGS:] if isinstance(readings, list) else []
        events = row.get("events")
        row["events"] = list(events)[-MAX_EVENTS:] if isinstance(events, list) else []
        return row

    def _find(self, data: Mapping[str, Any], ident: Any) -> Dict[str, Any]:
        wanted = _ident(ident)
        rows = data["generators"]
        for row in rows:
            if row["id"] == wanted or row["name"].casefold() == wanted:
                return row
        raise PowerError(f"no generator is saved with the id or name {wanted}")

    def _event(self, row: Dict[str, Any], kind: str, title: str, detail: str = "") -> None:
        row.setdefault("events", []).append(
            {
                "at": _stamp(self.clock),
                "kind": kind,
                "title": _clean(title, 160),
                "detail": _clean(detail, 300),
            }
        )
        row["events"] = row["events"][-MAX_EVENTS:]

    def _log(
        self, category: str, title: str, detail: str, meta: Optional[Mapping[str, Any]] = None
    ) -> Dict[str, Any]:
        return log_record(
            self.root, category, "power", title, detail, meta=meta, clock=self.clock
        )

    def _trend(self, row: Mapping[str, Any]) -> Dict[str, Any]:
        readings = [
            item for item in row.get("fuel_readings") or [] if isinstance(item, Mapping)
        ]
        return fuel_trend(readings)

    def _snapshot(self, row: Mapping[str, Any]) -> Dict[str, Any]:
        service = maintenance_status(
            row["runtime_hours"],
            row["last_service_hours"],
            row["service_interval_hours"],
        )
        trend = self._trend(row)
        fuel = row.get("fuel_percent")
        reminders: List[str] = []
        if service["status"] == "due-soon":
            reminders.append(service["message"])
        elif service["status"] == "overdue":
            reminders.append(service["message"])
        if fuel is not None and float(fuel) <= FUEL_RESERVE_PERCENT:
            reminders.append(
                f"Fuel is {float(fuel):g}%, at or below the {FUEL_RESERVE_PERCENT:g}% reserve."
            )
        if trend.get("available") and trend.get("hours_to_reserve") is not None:
            if float(trend["hours_to_reserve"]) <= 2.0:
                reminders.append(
                    "Fuel trend shows about "
                    f"{float(trend['hours_to_reserve']):.1f} runtime hours before the reserve."
                )
        return {
            "id": row["id"],
            "name": row["name"],
            "make": row.get("make", ""),
            "model": row.get("model", ""),
            "runtime_hours": _round(row["runtime_hours"], 2),
            "fuel_percent": fuel,
            "fuel_trend": trend,
            "maintenance": service,
            "reminders": reminders,
            "autostart_enabled": bool(row.get("autostart_enabled")),
            "manual_stop": bool(row.get("manual_stop")),
            "manual_stop_reason": row.get("manual_stop_reason", ""),
            "fault": row.get("fault", ""),
            "co_location": row.get("co_location", "unknown"),
            "distance_ft": row.get("distance_ft"),
            "fuel_readings_count": len(row.get("fuel_readings") or []),
            "recent_events": list(row.get("events") or [])[-10:],
            "co_source_note": CO_SOURCE_NOTE,
            "note": "OffGrid tracks records only. It does not start or stop real hardware by itself.",
        }

    # -- public API -------------------------------------------------------
    def add(
        self,
        name: str,
        *,
        make: str = "",
        model: str = "",
        service_interval_hours: Any = DEFAULT_SERVICE_INTERVAL_HOURS,
    ) -> Dict[str, Any]:
        """Add a generator.  Automatic start is off and location is unknown."""
        clean_name = _text(name, "generator name", required=True, limit=80)
        interval = _number(
            service_interval_hours,
            "service interval hours",
            minimum=0.1,
            maximum=10000.0,
        )
        assert interval is not None
        with self._lock:
            data = self._load()
            if len(data["generators"]) >= MAX_GENERATORS:
                raise PowerError(
                    f"the generator list is full (maximum {MAX_GENERATORS})"
                )
            taken = {row["id"] for row in data["generators"]}
            now = _stamp(self.clock)
            row = {
                "id": _new_id(clean_name, taken),
                "name": clean_name,
                "make": _text(make, "make", limit=80),
                "model": _text(model, "model", limit=80),
                "runtime_hours": 0.0,
                "fuel_percent": None,
                "service_interval_hours": float(interval),
                "last_service_hours": 0.0,
                "co_location": "unknown",
                "distance_ft": None,
                "autostart_enabled": False,
                "manual_stop": False,
                "manual_stop_reason": "",
                "fault": "",
                "fuel_readings": [],
                "events": [],
                "created": now,
                "updated": now,
            }
            self._event(row, "added", "Generator added", clean_name)
            data["generators"].append(row)
            self._save(data)
            return self._snapshot(row)

    def list(self) -> List[Dict[str, Any]]:
        """Return every saved generator, sorted by name."""
        with self._lock:
            data = self._load()
        return sorted(
            (self._snapshot(row) for row in data["generators"]),
            key=lambda item: item["name"].casefold(),
        )

    def snapshot(self, ident: str) -> Dict[str, Any]:
        """Return one generator's current record and reminders."""
        with self._lock:
            data = self._load()
            row = self._find(data, ident)
        return self._snapshot(row)

    # ``show`` is a friendly alias used by some callers.
    show = snapshot

    def get(self, ident: str) -> Dict[str, Any]:
        with self._lock:
            data = self._load()
            return dict(self._find(data, ident))

    def status(self, ident: str) -> Dict[str, Any]:
        """Alias of :meth:`snapshot` for status output."""
        return self.snapshot(ident)

    def log_run(self, ident: str, run_hours: Any, *, note: str = "") -> Dict[str, Any]:
        """Add runtime hours (total time the generator ran) to a generator."""
        hours = _number(run_hours, "run hours", minimum=0.0, maximum=100000.0)
        assert hours is not None
        if hours <= 0:
            raise PowerError("run hours must be more than 0")
        clean_note = _text(note, "note", limit=200)
        with self._lock:
            data = self._load()
            row = self._find(data, ident)
            before = maintenance_status(
                row["runtime_hours"],
                row["last_service_hours"],
                row["service_interval_hours"],
            )
            row["runtime_hours"] = round(float(row["runtime_hours"]) + float(hours), 4)
            row["updated"] = _stamp(self.clock)
            detail = f"Added {hours:g} runtime hours; total is {row['runtime_hours']:g} hours."
            if clean_note:
                detail += " Note: " + clean_note
            self._event(row, "runtime", "Runtime logged", detail)
            after = maintenance_status(
                row["runtime_hours"],
                row["last_service_hours"],
                row["service_interval_hours"],
            )
            reminder = ""
            if after["status"] != before["status"] and after["status"] in (
                "due-soon",
                "overdue",
            ):
                reminder = after["message"]
                row["events"].append(
                    {
                        "at": _stamp(self.clock),
                        "kind": "reminder",
                        "title": "Service reminder",
                        "detail": after["message"][:300],
                    }
                )
            self._save(data)
            snapshot = self._snapshot(row)
        self._log(
            "action",
            f"Runtime hours logged: {row['name']}",
            detail + (f" {reminder}" if reminder else ""),
            {"generator": row["id"], "run_hours": hours, "runtime_hours": row["runtime_hours"]},
        )
        if reminder:
            self._log(
                "alert",
                f"Maintenance reminder: {row['name']}",
                reminder,
                {"generator": row["id"], "maintenance": after["status"]},
            )
        snapshot["reminder"] = reminder
        return snapshot

    def record_fuel(
        self, ident: str, fuel_percent: Any, *, note: str = ""
    ) -> Dict[str, Any]:
        """Record a fuel reading at the current runtime hours."""
        percent = _number(fuel_percent, "fuel percent", minimum=0.0, maximum=100.0)
        assert percent is not None
        clean_note = _text(note, "note", limit=200)
        with self._lock:
            data = self._load()
            row = self._find(data, ident)
            stamp = _stamp(self.clock)
            row["fuel_readings"] = list(row.get("fuel_readings") or []) + [
                {
                    "hours": round(float(row["runtime_hours"]), 4),
                    "percent": round(float(percent), 2),
                    "at": stamp,
                }
            ]
            row["fuel_readings"] = row["fuel_readings"][-MAX_FUEL_READINGS:]
            row["fuel_percent"] = round(float(percent), 2)
            row["updated"] = stamp
            detail = (
                f"Fuel is {percent:g}% at {row['runtime_hours']:g} runtime hours."
            )
            if clean_note:
                detail += " Note: " + clean_note
            self._event(row, "fuel", "Fuel recorded", detail)
            self._save(data)
            snapshot = self._snapshot(row)
        reminder = ""
        if snapshot["fuel_trend"]["available"] and snapshot["fuel_trend"][
            "hours_to_reserve"
        ] is not None:
            if float(snapshot["fuel_trend"]["hours_to_reserve"]) <= 2.0:
                reminder = (
                    "Fuel trend shows about "
                    f"{float(snapshot['fuel_trend']['hours_to_reserve']):.1f} "
                    "runtime hours before the reserve."
                )
                self._log(
                    "alert",
                    f"Low fuel trend: {row['name']}",
                    reminder,
                    {"generator": row["id"]},
                )
        self._log(
            "action",
            f"Fuel level recorded: {row['name']}",
            detail,
            {"generator": row["id"], "fuel_percent": percent},
        )
        snapshot["reminder"] = reminder
        return snapshot

    def mark_service(self, ident: str, *, note: str = "") -> Dict[str, Any]:
        """Record service at the current runtime hours and clear the reminder."""
        clean_note = _text(note, "note", limit=200)
        with self._lock:
            data = self._load()
            row = self._find(data, ident)
            row["last_service_hours"] = round(float(row["runtime_hours"]), 4)
            row["updated"] = _stamp(self.clock)
            detail = f"Service recorded at {row['runtime_hours']:g} runtime hours."
            if clean_note:
                detail += " Note: " + clean_note
            self._event(row, "service", "Service recorded", detail)
            self._save(data)
            snapshot = self._snapshot(row)
        self._log(
            "action",
            f"Service recorded: {row['name']}",
            detail,
            {"generator": row["id"], "last_service_hours": row["last_service_hours"]},
        )
        return snapshot

    def configure(
        self,
        ident: str,
        *,
        make: Any = None,
        model: Any = None,
        service_interval_hours: Any = None,
        co_location: Any = None,
        distance_ft: Any = None,
        autostart_enabled: Any = None,
        manual_stop: Any = None,
        fault: Any = None,
    ) -> Dict[str, Any]:
        """Change saved settings.  Only the arguments you pass are changed."""
        with self._lock:
            data = self._load()
            row = self._find(data, ident)
            changes: List[str] = []
            if make is not None:
                row["make"] = _text(make, "make", limit=80)
                changes.append("make")
            if model is not None:
                row["model"] = _text(model, "model", limit=80)
                changes.append("model")
            if service_interval_hours is not None:
                interval = _number(
                    service_interval_hours,
                    "service interval hours",
                    minimum=0.1,
                    maximum=10000.0,
                )
                row["service_interval_hours"] = float(interval)  # type: ignore[arg-type]
                changes.append("service_interval_hours")
            if co_location is not None:
                row["co_location"] = _location(co_location)
                changes.append("co_location")
            if distance_ft is not None:
                if isinstance(distance_ft, str) and distance_ft.strip().lower() in (
                    "unknown",
                    "none",
                    "",
                ):
                    row["distance_ft"] = None
                else:
                    row["distance_ft"] = _number(
                        distance_ft, "distance in feet", minimum=0.0, maximum=100000.0
                    )
                changes.append("distance_ft")
            autostart_changed: Optional[bool] = None
            if autostart_enabled is not None:
                value = _flag(autostart_enabled, "autostart_enabled")
                if value != bool(row.get("autostart_enabled")):
                    autostart_changed = value
                row["autostart_enabled"] = value
                changes.append("autostart_enabled")
            if manual_stop is not None:
                value = _flag(manual_stop, "manual_stop")
                row["manual_stop"] = value
                row["manual_stop_reason"] = "" if not value else (
                    _clean(row.get("manual_stop_reason"), 160) or "set in configuration"
                )
                changes.append("manual_stop")
            if fault is not None:
                row["fault"] = _text(fault, "fault", limit=200)
                changes.append("fault")
            if not changes:
                raise PowerError("nothing to change; pass at least one setting")
            row["updated"] = _stamp(self.clock)
            detail = "Changed: " + ", ".join(changes) + "."
            self._event(row, "config", "Settings changed", detail)
            self._save(data)
            snapshot = self._snapshot(row)
        if autostart_changed is not None:
            self._log(
                "decision",
                f"Automatic start {'turned on' if autostart_changed else 'turned off'}: {row['name']}",
                "Automatic start is only a rule. It still needs every safety interlock to pass.",
                {"generator": row["id"], "autostart_enabled": autostart_changed},
            )
        return snapshot

    def request_autostart(
        self,
        ident: str,
        *,
        reason: str = "",
        fuel_percent: Any = None,
        fault: Any = None,
        start: Optional[Callable[[], Any]] = None,
    ) -> Dict[str, Any]:
        """Evaluate the safety interlocks and maybe call *start*.

        Nothing is started unless every interlock passes.  Without a *start*
        callback the result says the generator was ready but not started.  The
        decision and its reasons are always written to the action record.
        """
        why = _text(reason, "reason", limit=200) or "not stated"
        fuel_value: Optional[float] = None
        if fuel_percent is not None:
            fuel_value = _number(
                fuel_percent, "fuel percent", minimum=0.0, maximum=100.0
            )
        fault_value = None if fault is None else _text(fault, "fault", limit=200)
        with self._lock:
            data = self._load()
            row = self._find(data, ident)
            if fuel_value is not None:
                stamp = _stamp(self.clock)
                row["fuel_readings"] = list(row.get("fuel_readings") or []) + [
                    {
                        "hours": round(float(row["runtime_hours"]), 4),
                        "percent": round(float(fuel_value), 2),
                        "at": stamp,
                    }
                ]
                row["fuel_readings"] = row["fuel_readings"][-MAX_FUEL_READINGS:]
                row["fuel_percent"] = round(float(fuel_value), 2)
            if fault_value is not None:
                row["fault"] = fault_value
            evaluation = evaluate_autostart(
                row, fuel_percent=fuel_value, now_fault=fault_value
            )
            snapshot = self._snapshot(row)
            allowed = bool(evaluation["allowed"])
            started = False
            status = "blocked"
            message = ""
            if allowed:
                if start is None:
                    status = "ready"
                    message = (
                        "All safety checks passed. No start control is connected, "
                        "so nothing was started."
                    )
                else:
                    status = "started"
                    try:
                        outcome = start()
                        if outcome is False:
                            raise RuntimeError("the start control reported failure")
                        started = True
                        status = "started"
                        message = "All safety checks passed and the start control was called."
                    except Exception as exc:  # noqa: BLE001 - report, never hide
                        started = False
                        status = "start-failed"
                        message = (
                            "All safety checks passed, but the start control failed: "
                            + _clean(exc, 160)
                        )
            else:
                message = "Automatic start was blocked: " + " ".join(
                    evaluation["reasons"]
                )
            detail = f"Reason given: {why}. {message}"
            self._event(row, "autostart", f"Automatic start {status}", detail)
            row["updated"] = _stamp(self.clock)
            self._save(data)
        category = "alert" if status == "start-failed" else (
            "action" if started else "decision"
        )
        if status == "blocked":
            title = f"Automatic start blocked: {row['name']}"
        elif started:
            title = f"Generator started automatically: {row['name']}"
        elif status == "start-failed":
            title = f"Automatic start control failed: {row['name']}"
        else:
            title = f"Automatic start allowed, nothing started: {row['name']}"
        entry = self._log(
            category,
            title,
            detail,
            {
                "generator": row["id"],
                "allowed": allowed,
                "started": started,
                "status": status,
                "reason": why,
                "blocked_checks": [item["id"] for item in evaluation["checks"] if not item["ok"]],
            },
        )
        return {
            "generator": row["id"],
            "name": row["name"],
            "allowed": allowed,
            "started": started,
            "status": status,
            "reasons": list(evaluation["reasons"]),
            "checks": evaluation["checks"],
            "message": message,
            "reason": why,
            "log_id": entry.get("id", ""),
            "snapshot": snapshot,
        }

    def manual_start(
        self,
        ident: str,
        *,
        reason: str = "",
        start: Optional[Callable[[], Any]] = None,
    ) -> Dict[str, Any]:
        """Record a person's decision to start.  Warnings do not block a person."""
        why = _text(reason, "reason", required=True, limit=200)
        with self._lock:
            data = self._load()
            row = self._find(data, ident)
            evaluation = evaluate_autostart(row)
            warnings = [
                item["detail"] for item in evaluation["checks"] if not item["ok"]
            ]
            started = False
            status = "recorded"
            message = (
                "The start was recorded for your log. No start control is "
                "connected, so nothing was started."
            )
            if start is not None:
                try:
                    outcome = start()
                    if outcome is False:
                        raise RuntimeError("the start control reported failure")
                    started = True
                    status = "started"
                    message = "The start control was called."
                except Exception as exc:  # noqa: BLE001
                    status = "start-failed"
                    message = "The start control failed: " + _clean(exc, 160)
            detail = f"Reason given: {why}. {message}"
            if warnings:
                detail += " Warnings: " + " ".join(warnings)
            self._event(row, "start", f"Manual start {status}", detail)
            row["updated"] = _stamp(self.clock)
            self._save(data)
        self._log(
            "action" if started else ("alert" if status == "start-failed" else "decision"),
            f"Manual start {'called' if started else status}: {row['name']}",
            detail,
            {
                "generator": row["id"],
                "started": started,
                "status": status,
                "reason": why,
                "warnings": warnings,
                "manual": True,
            },
        )
        return {
            "generator": row["id"],
            "name": row["name"],
            "started": started,
            "status": status,
            "recorded": True,
            "message": message,
            "warnings": warnings,
            "reason": why,
        }

    def manual_stop(
        self,
        ident: str,
        *,
        reason: str = "",
        stop: Optional[Callable[[], Any]] = None,
    ) -> Dict[str, Any]:
        """Stop the generator manually, record why, and block autostart."""
        why = _text(reason, "reason", limit=200) or "not stated"
        with self._lock:
            data = self._load()
            row = self._find(data, ident)
            row["manual_stop"] = True
            row["manual_stop_reason"] = why[:160]
            stopped = False
            message = (
                "The stop was recorded and automatic start is now blocked. "
                "No stop control is connected, so nothing was switched off."
            )
            if stop is not None:
                try:
                    outcome = stop()
                    if outcome is False:
                        raise RuntimeError("the stop control reported failure")
                    stopped = True
                    message = (
                        "The stop control was called and automatic start is now blocked."
                    )
                except Exception as exc:  # noqa: BLE001
                    message = (
                        "The stop control failed: "
                        + _clean(exc, 160)
                        + ". Automatic start is still blocked. Stop the generator by hand."
                    )
            detail = f"Reason given: {why}. {message}"
            self._event(row, "stop", "Manual stop", detail)
            row["updated"] = _stamp(self.clock)
            self._save(data)
        self._log(
            "action",
            f"Manual stop: {row['name']}",
            detail,
            {
                "generator": row["id"],
                "stopped": stopped,
                "reason": why,
                "manual_stop": True,
            },
        )
        return {
            "generator": row["id"],
            "name": row["name"],
            "recorded": True,
            "stopped": stopped,
            "manual_stop": True,
            "manual_stop_reason": why[:160],
            "message": message,
            "reason": why,
        }

    def clear_overrides(self, ident: str, *, reason: str = "") -> Dict[str, Any]:
        """Clear the manual-stop override so automatic start can work again."""
        why = _text(reason, "reason", limit=200) or "not stated"
        with self._lock:
            data = self._load()
            row = self._find(data, ident)
            row["manual_stop"] = False
            row["manual_stop_reason"] = ""
            row["updated"] = _stamp(self.clock)
            detail = f"Manual stop override cleared so automatic start can work again. Reason given: {why}."
            self._event(row, "config", "Manual stop cleared", detail)
            self._save(data)
            snapshot = self._snapshot(row)
        self._log(
            "decision",
            f"Manual stop override cleared: {row['name']}",
            detail + " Every safety interlock still has to pass.",
            {"generator": row["id"], "reason": why},
        )
        return snapshot

    # -- plain text -------------------------------------------------------
    @staticmethod
    def format_snapshot(item: Mapping[str, Any]) -> str:
        lines = [
            f"{item['name']} [{item['id']}]",
            f"  runtime hours: {item['runtime_hours']:g} (total time the generator has run)",
            f"  fuel: "
            + (
                f"{item['fuel_percent']:g}%"
                if item.get("fuel_percent") is not None
                else "unknown (no fuel reading yet)"
            ),
            f"  fuel trend: {item['fuel_trend']['message']}",
            f"  maintenance: {item['maintenance']['message']}",
            "  automatic start: "
            + ("on (a rule only; safety checks must pass)" if item["autostart_enabled"] else "off"),
            f"  location check: {item['co_location']}; distance from doors/windows/vents: "
            + (
                f"{item['distance_ft']:g} ft"
                if item.get("distance_ft") is not None
                else "unknown"
            ),
        ]
        if item.get("manual_stop"):
            lines.append(
                "  manual stop: ON"
                + (f" ({item['manual_stop_reason']})" if item.get("manual_stop_reason") else "")
            )
        if item.get("fault"):
            lines.append(f"  fault: {item['fault']}")
        for reminder in item.get("reminders") or []:
            lines.append(f"  reminder: {reminder}")
        lines.append("  " + item["note"])
        return "\n".join(lines)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Register the ``offgrid power`` arguments on *parser*."""
    parser.add_argument(
        "action",
        nargs="?",
        default="list",
        choices=[
            "add",
            "list",
            "log",
            "status",
            "service",
            "config",
            "autostart",
            "manual-start",
            "manual-stop",
            "clear-override",
        ],
        help="list, add, log runtime/fuel, status, service, config, autostart or manual override",
    )
    parser.add_argument(
        "name", nargs="?", default="", help="generator name for add, or an id or name"
    )
    parser.add_argument("--make", default="", help="manufacturer or brand")
    parser.add_argument("--model", default="", help="model name or number")
    parser.add_argument(
        "--service-interval-hours",
        dest="service_interval_hours",
        default=None,
        help="reminder interval in runtime hours (default 100; your manual number wins)",
    )
    parser.add_argument(
        "--run-hours",
        dest="run_hours",
        default=None,
        help="log this many more runtime hours (total time the generator ran)",
    )
    parser.add_argument(
        "--fuel-percent",
        dest="fuel_percent",
        default=None,
        help="fuel level in the tank, 0 to 100 percent",
    )
    parser.add_argument("--note", default="", help="short note for the log")
    parser.add_argument(
        "--co-location",
        dest="co_location",
        default=None,
        help="outdoors, garage, indoors, enclosed or unknown (carbon monoxide safety)",
    )
    parser.add_argument(
        "--distance-ft",
        dest="distance_ft",
        default=None,
        help="distance from doors, windows and vents in feet (automatic start needs 20 or more)",
    )
    parser.add_argument(
        "--autostart",
        default=None,
        choices=["on", "off"],
        help="turn the automatic-start rule on or off (off by default)",
    )
    parser.add_argument(
        "--manual-stop",
        dest="manual_stop",
        default=None,
        choices=["on", "off"],
        help="set or clear the manual-stop override",
    )
    parser.add_argument(
        "--fault",
        default=None,
        help="fault text to save or clear (empty text clears it)",
    )
    parser.add_argument(
        "--reason",
        default="",
        help="why a start, stop, override or autostart request happened",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "--workspace",
        default=".",
        help="workspace folder (default: current folder)",
    )


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def _on_off(value: Optional[str]) -> Optional[bool]:
    if value is None:
        return None
    return value == "on"


def handle_cli(args: argparse.Namespace) -> int:
    """Run one ``offgrid power`` command and return an exit code."""
    tracker = PowerTracker(Path(getattr(args, "workspace", ".") or "."))
    action = getattr(args, "action", "list") or "list"
    as_json = bool(getattr(args, "json", False))
    try:
        if action == "add":
            item = tracker.add(
                args.name,
                make=args.make,
                model=args.model,
                service_interval_hours=(
                    args.service_interval_hours
                    if args.service_interval_hours is not None
                    else DEFAULT_SERVICE_INTERVAL_HOURS
                ),
            )
            if as_json:
                _print_json(item)
            else:
                print(PowerTracker.format_snapshot(item))
                print("Automatic start is off. Turn it on only after the safety checks are recorded.")
            return 0
        if action == "list":
            items = tracker.list()
            if as_json:
                _print_json({"generators": items, "count": len(items)})
            elif not items:
                print("No generators are saved yet. Add one with: offgrid power add \"My Generator\"")
            else:
                for index, item in enumerate(items):
                    if index:
                        print("")
                    print(PowerTracker.format_snapshot(item))
            return 0
        if action == "log":
            if args.run_hours is None and args.fuel_percent is None:
                raise PowerError("pass --run-hours, --fuel-percent or both")
            item = None
            if args.run_hours is not None:
                item = tracker.log_run(args.name, args.run_hours, note=args.note)
            if args.fuel_percent is not None:
                item = tracker.record_fuel(args.name, args.fuel_percent, note=args.note)
            assert item is not None
            if as_json:
                _print_json(item)
            else:
                print(PowerTracker.format_snapshot(item))
                if item.get("reminder"):
                    print("Reminder: " + item["reminder"])
            return 0
        if action == "status":
            item = tracker.status(args.name)
            if as_json:
                _print_json(item)
            else:
                print(PowerTracker.format_snapshot(item))
            return 0
        if action == "service":
            item = tracker.mark_service(args.name, note=args.note)
            if as_json:
                _print_json(item)
            else:
                print(PowerTracker.format_snapshot(item))
            return 0
        if action == "config":
            changes: Dict[str, Any] = {}
            if args.service_interval_hours is not None:
                changes["service_interval_hours"] = args.service_interval_hours
            if args.co_location is not None:
                changes["co_location"] = args.co_location
            if args.distance_ft is not None:
                changes["distance_ft"] = args.distance_ft
            if args.autostart is not None:
                changes["autostart_enabled"] = _on_off(args.autostart)
            if args.manual_stop is not None:
                changes["manual_stop"] = _on_off(args.manual_stop)
            if args.fault is not None:
                changes["fault"] = args.fault
            if args.make:
                changes["make"] = args.make
            if args.model:
                changes["model"] = args.model
            item = tracker.configure(args.name, **changes)
            if getattr(args, "fuel_percent", None) is not None:
                item = tracker.record_fuel(args.name, args.fuel_percent)
            if as_json:
                _print_json(item)
            else:
                print(PowerTracker.format_snapshot(item))
                if item["autostart_enabled"]:
                    print(
                        "Automatic start is on as a rule. It still needs outdoors, "
                        f"at least {CO_MIN_DISTANCE_FT:g} ft from openings, fuel at or "
                        f"above {FUEL_RESERVE_PERCENT:g}%, no fault and no manual stop."
                    )
            return 0
        if action == "autostart":
            result = tracker.request_autostart(
                args.name,
                reason=args.reason,
                fuel_percent=args.fuel_percent,
                fault=args.fault,
            )
            if as_json:
                _print_json(result)
            else:
                print(result["message"])
                for check in result["checks"]:
                    mark = "ok" if check["ok"] else "BLOCKED"
                    print(f"  [{mark}] {check['detail']}")
                print("This was written to your local action record for the daily digest.")
            return 0 if result["allowed"] else 1
        if action == "manual-start":
            result = tracker.manual_start(args.name, reason=args.reason)
            if as_json:
                _print_json(result)
            else:
                print(result["message"])
                for warning in result["warnings"]:
                    print("  Warning: " + warning)
                print("This was written to your local action record.")
            return 0
        if action == "manual-stop":
            result = tracker.manual_stop(args.name, reason=args.reason)
            if as_json:
                _print_json(result)
            else:
                print(result["message"])
                print("This was written to your local action record.")
            return 0
        if action == "clear-override":
            item = tracker.clear_overrides(args.name, reason=args.reason)
            if as_json:
                _print_json(item)
            else:
                print(PowerTracker.format_snapshot(item))
                print("Manual stop is cleared. Every safety interlock still has to pass.")
            return 0
    except (PowerError, FieldLogError) as exc:
        print(f"power: {exc}", file=sys.stderr)
        return 1
    print(f"power: unknown action {action}", file=sys.stderr)
    return 2
