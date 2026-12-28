"""Solar Load-Shedder: plan-only load priorities from your own energy numbers.

The plan adds up your recorded loads, solar estimate, and battery reserve. It
does not switch loads, control an inverter, or read any meter. It gives a shed
order for planning only.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from . import round4_common as common
from . import safety_cards

FILENAME = "solar_loads.json"
SCHEMA = "offgrid.solar-load-shedder/1"
PRIORITIES = ("critical", "normal", "optional")
PRIORITY_RANK = {"optional": 0, "normal": 1, "critical": 2}

SolarError = common.Round4Error


def _empty() -> Dict[str, Any]:
    return {"schema": SCHEMA, "loads": [], "next_load": 1, "updated_at": ""}


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, _empty)


def add_load(
    workspace: Any,
    name: Any,
    *,
    watts: Any,
    hours_per_day: Any,
    priority: Any = "normal",
    notes: Any = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    label = common.clean_text(name, 100, "load name", required=True)
    power = common.as_number(watts, "watts", low=0.1, high=100000.0)
    hours = common.as_number(hours_per_day, "hours per day", low=0.1, high=24.0)
    level = str(priority or "normal").strip().lower()
    if level not in PRIORITIES:
        raise SolarError("priority must be one of: " + ", ".join(PRIORITIES))
    state = _state(workspace)
    load = {
        "id": f"load-{int(state.get('next_load', 1))}",
        "name": label,
        "watts": power,
        "hours_per_day": hours,
        "daily_wh": round(power * hours, 2),
        "priority": level,
        "notes": common.clean_text(notes, 300, "notes"),
        "added_at": common.now_iso(now),
    }
    state["next_load"] = int(state.get("next_load", 1)) + 1
    state.setdefault("loads", []).append(load)
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Saved load {load['id']}: {label} at {power:g} W for {hours:g} h/day ({load['daily_wh']:g} Wh/day), priority {level}.",
        "load": load,
        "safety": safety_cards.get_card("electrical"),
    }


def _loads(state: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = state.get("loads") if isinstance(state.get("loads"), list) else []
    return [dict(row) for row in rows if isinstance(row, dict)]


def plan(
    workspace: Any,
    *,
    battery_wh: Any,
    soc_pct: Any,
    reserve_soc_pct: Any,
    solar_w: Any,
    sun_hours: Any,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    capacity = common.as_number(battery_wh, "battery capacity Wh", low=0.1, high=1000000.0)
    soc = common.as_number(soc_pct, "battery state of charge percent", low=0.0, high=100.0)
    reserve = common.as_number(reserve_soc_pct, "reserve state of charge percent", low=0.0, high=100.0)
    solar = common.as_number(solar_w, "solar watts", low=0.0, high=1000000.0)
    sun = common.as_number(sun_hours, "sun hours", low=0.0, high=24.0)
    if reserve > soc:
        reserve_note = "The battery state of charge is below the reserve you set. Recharge before relying on this plan."
    else:
        reserve_note = ""
    state = _state(workspace)
    loads = _loads(state)
    if not loads:
        raise SolarError("no loads recorded yet. Add one with: offgrid solar-shed add NAME --watts W --hours H --priority optional")
    rows: List[Dict[str, Any]] = []
    daily_load = 0.0
    for row in loads:
        watts = common.stored_number(row.get("watts"))
        hours = common.stored_number(row.get("hours_per_day"))
        priority = str(row.get("priority") or "normal").lower()
        if watts is None or hours is None or priority not in PRIORITIES:
            raise SolarError(f"stored load {row.get('id')} has invalid values. The file was left unchanged; fix or keep a backup before planning.")
        daily_wh = round(watts * hours, 2)
        daily_load += daily_wh
        rows.append({"id": row.get("id", ""), "name": row.get("name", ""), "watts": watts, "hours_per_day": hours, "daily_wh": daily_wh, "priority": priority})
    daily_load = round(daily_load, 2)
    solar_wh = round(solar * sun, 2)
    usable_wh = round(capacity * max(0.0, soc - reserve) / 100.0, 2)
    shortfall = round(max(0.0, daily_load - solar_wh), 2)
    shed_needed = round(max(0.0, shortfall - usable_wh), 2)
    stop: List[str] = []
    cautions: List[str] = []
    if reserve_note:
        stop.append(reserve_note)
    shed: List[Dict[str, Any]] = []
    keep: List[Dict[str, Any]] = []
    if daily_load <= solar_wh:
        verdict = "STOP" if stop else "SURPLUS"
        headline = "Solar estimate covers the recorded daily load. Keep the battery reserve for cloudy days and outages." if not stop else reserve_note
        shed = []
        keep = rows
    elif shortfall <= usable_wh:
        verdict = "STOP" if stop else "BATTERY_COVERED"
        headline = "Solar falls short by " + f"{shortfall:g} Wh/day. The usable battery slice covers that gap for about one day only; recharge is needed." if not stop else reserve_note
        cautions.append(f"Daily load exceeds the solar estimate by {shortfall:g} Wh. Usable battery above reserve is {usable_wh:g} Wh, which covers this gap for about one day only.")
        shed = []
        keep = rows
    else:
        candidates = sorted(rows, key=lambda row: (PRIORITY_RANK[row["priority"]], -row["daily_wh"], str(row["id"])))
        remaining_shortfall = shed_needed
        for row in candidates:
            if row["priority"] == "critical":
                keep.append(row)
                continue
            if remaining_shortfall > 0.0:
                shed.append({**row, "shed_wh": row["daily_wh"]})
                remaining_shortfall = round(remaining_shortfall - row["daily_wh"], 2)
            else:
                keep.append(row)
        remaining_load = round(daily_load - sum(row["daily_wh"] for row in shed), 2)
        remaining_gap = round(max(0.0, remaining_load - solar_wh - usable_wh), 2)
        if remaining_gap > 0.0:
            verdict = "CRITICAL"
            headline = f"Even after shedding optional and normal loads, the plan is short by {remaining_gap:g} Wh/day. Keep critical loads supported another way and recharge."
            stop.append(f"Daily energy gap of {remaining_gap:g} Wh remains after shedding all non-critical loads. Do not rely on this setup for critical loads without more supply or less use.")
        elif stop:
            verdict = "STOP"
            headline = reserve_note
        else:
            verdict = "SHED"
            shed_wh = round(sum(row["daily_wh"] for row in shed), 2)
            headline = f"Shed {shed_wh:g} Wh/day in the order below to fit solar plus one usable battery slice. Critical loads stay on."
        cautions.append("This plan subtracts the usable battery slice as a one-day buffer. It is not a multi-day outage or weather model.")
    card = safety_cards.get_card("electrical")
    report = {
        "schema": SCHEMA,
        "verdict": verdict,
        "headline": headline,
        "inputs": {
            "battery_wh": capacity,
            "soc_pct": soc,
            "reserve_soc_pct": reserve,
            "solar_w": solar,
            "sun_hours": sun,
        },
        "daily_load_wh": daily_load,
        "solar_estimate_wh": solar_wh,
        "usable_battery_wh": usable_wh,
        "shortfall_wh": shortfall,
        "shed_needed_wh": shed_needed,
        "shed_order": shed,
        "keep": keep,
        "stop_reasons": stop,
        "cautions": cautions,
        "assumptions": [
            "Daily load is each recorded watts times hours per day.",
            "Solar estimate is recorded watts times sun hours. It is a rough planning number, not a weather forecast or panel model.",
            "Usable battery is capacity times (current charge minus reserve) percent. Depth-of-discharge, temperature, inverter losses, and battery age are not modelled.",
            "Shed order drops optional loads first, then normal loads, largest daily Wh first within the same priority. Critical loads are never scheduled to shed.",
        ],
        "safety": card,
        "sources": list(card["sources"]),
        "note": "Planning arithmetic only. OffGrid does not switch loads, trip breakers, change an inverter, or read a meter. Follow the battery and equipment makers. Keep medical or life-support loads on a separate safe supply.",
    }
    return report


def status(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    rows = _loads(state)
    total = 0.0
    clean: List[Dict[str, Any]] = []
    for row in rows:
        watts = common.stored_number(row.get("watts"))
        hours = common.stored_number(row.get("hours_per_day"))
        if watts is not None and hours is not None:
            total += watts * hours
        clean.append(dict(row))
    card = safety_cards.get_card("electrical")
    return {
        "schema": SCHEMA,
        "count": len(clean),
        "daily_wh": round(total, 2),
        "loads": clean,
        "safety": card,
        "sources": list(card["sources"]),
        "note": "Local load list only. No network, no meter access, and no automatic deletion.",
    }


def format_plan(report: Dict[str, Any]) -> List[str]:
    inputs = report["inputs"]
    lines = [
        f"Solar Load-Shedder: {report['verdict']}",
        "  " + report["headline"],
        f"  Daily load: {report['daily_load_wh']:g} Wh  |  Solar estimate: {report['solar_estimate_wh']:g} Wh  |  Usable battery above reserve: {report['usable_battery_wh']:g} Wh",
        f"  Inputs: battery {inputs['battery_wh']:g} Wh, charge {inputs['soc_pct']:g}%, reserve {inputs['reserve_soc_pct']:g}%, solar {inputs['solar_w']:g} W for {inputs['sun_hours']:g} sun hours",
    ]
    if report["shed_order"]:
        lines.append("Shed in this order:")
        for index, row in enumerate(report["shed_order"], 1):
            lines.append(f"  {index}. [{row['priority']}] {row['name']} ({row['daily_wh']:g} Wh/day)")
    if report["keep"]:
        lines.append("Keep on:")
        for row in report["keep"]:
            lines.append(f"  - [{row['priority']}] {row['name']} ({row['daily_wh']:g} Wh/day)")
    if report["stop_reasons"]:
        lines.append("Stop and fix:")
        lines.extend("  - " + item for item in report["stop_reasons"])
    if report["cautions"]:
        lines.append("Review:")
        lines.extend("  - " + item for item in report["cautions"])
    lines.append("Assumptions:")
    lines.extend("  - " + item for item in report["assumptions"])
    lines.extend(safety_cards.format_card(report["safety"]))
    lines.append("Note: " + report["note"])
    return lines


def format_status(report: Dict[str, Any]) -> List[str]:
    lines = [f"Solar Load-Shedder: {report['count']} load(s), {report['daily_wh']:g} Wh/day recorded"]
    if not report["loads"]:
        lines.append("  No loads recorded yet.")
    for row in report["loads"]:
        lines.append(f"  - {row.get('id')} [{row.get('priority')}] {row.get('name')}: {row.get('watts')} W for {row.get('hours_per_day')} h/day")
    lines.extend(safety_cards.format_card(report["safety"]))
    lines.append("Note: " + report["note"])
    return lines
