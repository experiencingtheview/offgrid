"""Fuel & Propane Prophet: learn burn rate and forecast run-out dates.

Burn rate comes only from your level readings. It is a planning estimate, not
a gauge or a leak detector. No fuel prices are shown or fetched.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

from . import safety_cards
from .round6_common import (
    Round6Error,
    as_number,
    clean_text,
    load_state,
    now_iso,
    parse_datetime,
    save_state,
    slug,
    today,
)

STATE_FILE = "fuel_prophet.json"
SCHEMA = "offgrid.fuel-prophet/1"

FUEL_TYPES = {
    "propane": {"label": "Propane", "card": "fuel_storage"},
    "gasoline": {"label": "Gasoline", "card": "fuel_storage"},
    "diesel": {"label": "Diesel", "card": "fuel_storage"},
    "kerosene": {"label": "Kerosene", "card": "fuel_storage"},
}
UNITS = ("gal", "L", "lb", "kg")
MAX_READINGS = 500


class FuelError(Round6Error):
    """Fuel Prophet action failed with a plain reason."""


def _empty_state() -> Dict[str, Any]:
    return {"schema": SCHEMA, "tanks": {}, "updated_at": now_iso()}


def _load(workspace: Any) -> Dict[str, Any]:
    data = load_state(workspace, STATE_FILE, _empty_state)
    tanks = data.get("tanks") if isinstance(data.get("tanks"), dict) else {}
    return {"schema": SCHEMA, "tanks": tanks, "updated_at": str(data.get("updated_at") or "")}


def _save(workspace: Any, data: Mapping[str, Any]) -> None:
    save_state(workspace, STATE_FILE, {**data, "schema": SCHEMA, "updated_at": now_iso()})


def _tank_or_error(data: Mapping[str, Any], tank_id: Any) -> Dict[str, Any]:
    key = str(tank_id or "").strip()
    tank = data["tanks"].get(key)
    if not isinstance(tank, dict):
        raise FuelError(f"no tank matches {key!r}. Run offgrid fuel-prophet list to see tank ids.")
    return tank


def add_tank(
    workspace: Any,
    name: Any,
    *,
    fuel_type: Any,
    capacity: Any,
    unit: Any = "gal",
    reserve_level: Any = 0,
    plan_ahead_days: Any = 5,
    refill_lead_days: Any = 3,
) -> Dict[str, Any]:
    clean_name = clean_text(name, 60, "tank name", required=True)
    fuel = str(fuel_type or "").strip().lower()
    if fuel not in FUEL_TYPES:
        raise FuelError("fuel type must be one of: " + ", ".join(FUEL_TYPES))
    unit_key = str(unit or "gal").strip()
    if unit_key not in UNITS:
        raise FuelError("unit must be one of: " + ", ".join(UNITS))
    cap = as_number(capacity, "capacity", allow_zero=False)
    reserve = as_number(reserve_level, "reserve level", low=0, high=cap)
    ahead = as_number(plan_ahead_days, "plan ahead days", low=0, high=60)
    lead = as_number(refill_lead_days, "refill lead days", low=0, high=60)
    data = _load(workspace)
    tank_id = slug(clean_name, "tank id")
    base_id, counter = tank_id, 2
    while tank_id in data["tanks"]:
        tank_id = f"{base_id}-{counter}"
        counter += 1
    tank = {
        "id": tank_id,
        "name": clean_name,
        "fuel_type": fuel,
        "fuel_label": FUEL_TYPES[fuel]["label"],
        "capacity": cap,
        "unit": unit_key,
        "reserve_level": reserve,
        "plan_ahead_days": ahead,
        "refill_lead_days": lead,
        "readings": [],
        "added_at": now_iso(),
    }
    data["tanks"][tank_id] = tank
    _save(workspace, data)
    return tank


def list_tanks(workspace: Any) -> List[Dict[str, Any]]:
    rows = []
    for tank in _load(workspace)["tanks"].values():
        if not isinstance(tank, Mapping):
            continue
        readings = tank.get("readings") or []
        rows.append(
            {
                **tank,
                "reading_count": len(readings),
                "latest_reading": readings[-1] if readings else None,
            }
        )
    return rows


def record_reading(
    workspace: Any,
    tank_id: Any,
    level: Any,
    *,
    at: Any = None,
    note: Any = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    data = _load(workspace)
    tank = _tank_or_error(data, tank_id)
    value = as_number(level, "level", low=0, high=float(tank["capacity"]))
    when = parse_datetime(at, "reading time") if at else (now or datetime.now(timezone.utc))
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    readings = list(tank.get("readings") or [])
    refill = False
    previous = readings[-1] if readings else None
    if isinstance(previous, Mapping) and value > float(previous.get("level", 0)) + 0.0001:
        refill = True
    entry = {"at": when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "level": value, "note": clean_text(note, 160, "note")}
    readings.append(entry)
    readings.sort(key=lambda item: item["at"])
    tank["readings"] = readings
    _save(workspace, data)
    return {
        "ok": True,
        "tank_id": tank["id"],
        "reading": entry,
        "refill_detected": refill,
        "message": "Reading saved." + (" This looks like a refill; burn rate will use only use since the refill." if refill else ""),
        "reading_count": len(readings),
    }


def _intervals(readings: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for first, second in zip(readings, readings[1:]):
        try:
            start = parse_datetime(first["at"], "reading time")
            end = parse_datetime(second["at"], "reading time")
        except (KeyError, Round6Error):
            continue
        days = (end - start).total_seconds() / 86400.0
        if days <= 0.02:
            continue
        drop = float(first.get("level", 0)) - float(second.get("level", 0))
        if drop < 0:
            # A refill resets the burn baseline. Discard older use intervals so
            # the estimate reflects only use since the last refill.
            rows.clear()
            continue
        rows.append({"from": first["at"], "to": second["at"], "days": days, "drop": drop, "per_day": drop / days})
    return rows


def _estimate_tank(tank: Mapping[str, Any], now: datetime) -> Dict[str, Any]:
    readings = [item for item in (tank.get("readings") or []) if isinstance(item, Mapping)]
    base = {
        "tank_id": tank["id"],
        "name": tank["name"],
        "fuel_type": tank["fuel_type"],
        "unit": tank["unit"],
        "capacity": tank["capacity"],
        "reserve_level": tank["reserve_level"],
        "reading_count": len(readings),
        "assumptions": {
            "plan_ahead_days": tank["plan_ahead_days"],
            "refill_lead_days": tank["refill_lead_days"],
        },
    }
    if len(readings) < 2:
        return {
            **base,
            "status": "insufficient_data",
            "daily_burn": None,
            "current_level": readings[-1]["level"] if readings else None,
            "reason": "Need at least two level readings over time to learn a burn rate.",
            "next_step": "Record a level now and again after normal use (for example the next day).",
            "best_town_run": {"status": "unknown", "message": "Record more readings first."},
        }
    intervals = _intervals(readings)[-6:]
    latest = readings[-1]
    latest_at = parse_datetime(latest["at"], "reading time")
    current = float(latest["level"])
    if not intervals or sum(item["drop"] for item in intervals) <= 0:
        return {
            **base,
            "status": "insufficient_data",
            "daily_burn": None,
            "current_level": current,
            "latest_reading_at": latest["at"],
            "reason": "No fuel use was measured between readings yet (levels were flat or only went up after a refill).",
            "next_step": "Record another reading after you use the tank, without adding fuel in between.",
            "best_town_run": {"status": "unknown", "message": "Record a lower reading after normal use first."},
        }
    rates = [item["per_day"] for item in intervals]
    burn = sorted(rates)[len(rates) // 2] if len(rates) % 2 else sum(sorted(rates)[len(rates) // 2 - 1 : len(rates) // 2 + 1]) / 2
    span_days = sum(item["days"] for item in intervals)
    if len(intervals) >= 4 and span_days >= 7:
        confidence = "high"
    elif len(intervals) >= 2 and span_days >= 2:
        confidence = "medium"
    else:
        confidence = "low"
    usable = current - float(tank["reserve_level"])
    if usable <= 0:
        days_left = 0.0
        status = "at_or_below_reserve"
        reason = "The latest level is at or below your reserve level."
    else:
        days_left = usable / burn if burn > 0 else 0.0
        status = "learning"
        reason = f"Based on {len(intervals)} use interval(s), the tank burns about {round(burn, 2)} {tank['unit']} per day."
    run_out = latest_at + timedelta(days=days_left)
    fastest = max(rates)
    slowest = min(rates)
    fastest_days = usable / fastest if fastest > 0 else 0.0
    slowest_days = usable / slowest if slowest > 0 else days_left
    earliest = latest_at + timedelta(days=fastest_days)
    latest_run_out = latest_at + timedelta(days=slowest_days)
    lead_total = float(tank["plan_ahead_days"]) + float(tank["refill_lead_days"])
    if usable <= 0 or days_left <= 0:
        run_advice = {"status": "now", "message": "Tank is at or below reserve. Refill now."}
    elif days_left <= lead_total:
        run_advice = {
            "status": "now",
            "message": f"Go now: about {round(days_left, 1)} day(s) left, and your plan-ahead plus refill lead time is {int(lead_total)} day(s).",
        }
    else:
        go_date = (latest_at + timedelta(days=days_left - lead_total)).date()
        run_advice = {
            "status": "plan",
            "go_by": go_date.isoformat(),
            "message": f"You can plan the town run for around {go_date.isoformat()} (plan ahead {int(tank['plan_ahead_days'])} day(s) plus {int(tank['refill_lead_days'])} day(s) refill lead time).",
        }
    return {
        **base,
        "status": status,
        "current_level": current,
        "latest_reading_at": latest["at"],
        "daily_burn": round(burn, 3),
        "burn_unit": f"{tank['unit']} per day",
        "days_remaining": round(days_left, 1),
        "run_out_date": run_out.date().isoformat(),
        "run_out_window": {"earliest": earliest.date().isoformat(), "latest": latest_run_out.date().isoformat()},
        "confidence": confidence,
        "intervals_used": len(intervals),
        "span_days": round(span_days, 1),
        "reason": reason,
        "best_town_run": run_advice,
        "next_step": "Take another reading after normal use to improve the estimate." if confidence == "low" else "Record each refill so the estimate stays accurate.",
        "note": "Planning estimate from your readings only. It is not a leak detector or a gauge.",
    }


def estimate(workspace: Any, tank_id: Any = None, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    data = _load(workspace)
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    if tank_id:
        tanks = [_tank_or_error(data, tank_id)]
    else:
        tanks = [item for item in data["tanks"].values() if isinstance(item, Mapping)]
    if not tanks:
        raise FuelError("No tanks saved yet. Run offgrid fuel-prophet add-tank NAME --fuel propane --capacity 20 --unit lb first.")
    rows = [_estimate_tank(tank, moment) for tank in tanks]
    cards = []
    for row in rows:
        card_id = FUEL_TYPES[row["fuel_type"]]["card"]
        if card_id not in cards:
            cards.append(card_id)
    return {
        "schema": SCHEMA,
        "generated_at": now_iso(moment),
        "tanks": rows,
        "tank_count": len(rows),
        "safety_cards": [safety_cards.get_card(card_id) for card_id in cards],
        "note": "No fuel prices are used. Forecasts are estimates from your readings.",
    }


def format_estimate(report: Mapping[str, Any]) -> List[str]:
    lines = [f"Fuel & Propane Prophet: {report['tank_count']} tank(s)"]
    for row in report["tanks"]:
        lines.append(
            f"  {row['name']} ({row['fuel_type']}, {row['unit']}): status {row['status']}"
        )
        if row.get("status") == "insufficient_data":
            lines.append(f"     Why: {row['reason']}")
            lines.append(f"     Next step: {row['next_step']}")
            continue
        lines.append(
            f"     Latest level: {row['current_level']} {row['unit']} at {row['latest_reading_at']}"
        )
        lines.append(
            f"     Learned burn: {row['daily_burn']} {row['unit']}/day ({row['intervals_used']} interval(s), {row['span_days']} day span, confidence {row['confidence']})"
        )
        lines.append(
            f"     Run-out estimate: {row['run_out_date']} ({row['days_remaining']} day(s)); likely window {row['run_out_window']['earliest']} to {row['run_out_window']['latest']}"
        )
        lines.append(f"     Best town run: {row['best_town_run']['message']}")
        lines.append(f"     Why: {row['reason']}")
        lines.append(f"     Next step: {row['next_step']}")
    lines.append(f"  {report['note']}")
    for card in report["safety_cards"]:
        lines.extend(safety_cards.format_card(card))
    return lines
