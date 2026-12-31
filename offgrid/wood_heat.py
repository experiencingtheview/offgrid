"""Wood heat and chimney safety planner from real user records.

The tool stores your own appliance, sweep, alarm, and wood-moisture notes. It
does not inspect a chimney, test a fire, control a stove, or replace a
qualified chimney professional.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from . import round16_common as common
from . import safety_cards

FILENAME = "wood_heat.json"
SCHEMA = "offgrid.wood-heat/1"
APPLIANCES = ("wood_stove", "fireplace_insert", "fireplace", "pellet_stove", "cook_stove", "other")
CHIMNEYS = ("masonry", "factory_built", "unknown")
SWEEP_DAYS = 365
SWEEP_NOTICE_DAYS = 335
CHECKLIST = [
    "Have a qualified chimney professional inspect and sweep the chimney at least once a year, before heating season.",
    "Keep the manufacturer's required clearances around the stove, hearth, and chimney connector. Never store wood or fuel against the appliance.",
    "Install and test smoke alarms and carbon monoxide alarms. Replace batteries as the maker instructs.",
    "Burn only dry, seasoned wood, ideally at or below 20% moisture. Never burn garbage, treated wood, painted wood, or driftwood.",
    "Store firewood off the ground with only the top covered, away from the building.",
    "Never use gasoline, kerosene, charcoal starter, or other flammable liquids to start a fire.",
    "Leave the damper open while burning and until the fire is out and ashes are cold.",
    "Put wood ashes in a metal container with a metal lid and set it outside on bare ground, away from the building and other fuel.",
]


WoodHeatError = common.Round16Error


def _empty() -> Dict[str, Any]:
    return {
        "schema": SCHEMA,
        "setup": {
            "appliance": "",
            "chimney": "",
            "clearances_confirmed": False,
            "co_alarm": False,
            "smoke_alarm": False,
            "notes": "",
        },
        "sweep": {"last_swept_on": "", "swept_by": "", "notes": ""},
        "wood": {"moisture_pct": None, "seasoned_months": None, "measured_on": ""},
        "sweeps": [],
        "updated_at": "",
    }


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, _empty)


def _stored_moisture(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    try:
        pct = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(pct) or pct <= 0.0 or pct > 100.0:
        return None
    return pct


def setup(
    workspace: Any,
    *,
    appliance: Any,
    chimney: Any,
    clearances_confirmed: bool = False,
    co_alarm: bool = False,
    smoke_alarm: bool = False,
    notes: Any = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    app = str(appliance or "").strip().lower()
    if app not in APPLIANCES:
        raise WoodHeatError("appliance must be: " + ", ".join(APPLIANCES))
    chim = str(chimney or "").strip().lower()
    if chim not in CHIMNEYS:
        raise WoodHeatError("chimney must be: " + ", ".join(CHIMNEYS))
    state = _state(workspace)
    entry = {
        "appliance": app,
        "chimney": chim,
        "clearances_confirmed": bool(clearances_confirmed),
        "co_alarm": bool(co_alarm),
        "smoke_alarm": bool(smoke_alarm),
        "notes": common.clean_text(notes, 300, "notes"),
    }
    state["setup"] = entry
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {"message": "Saved wood-heat setup. Records are your own notes; OffGrid did not inspect the appliance.", "setup": entry, "safety": safety_cards.get_card("wood_heat")}


def sweep(
    workspace: Any,
    on: Any,
    by: Any,
    *,
    notes: Any = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    when = common.parse_date(on, "sweep date")
    if when > common.today(now):
        raise WoodHeatError("sweep date cannot be in the future")
    who = common.clean_text(by, 100, "swept by", required=True)
    note = common.clean_text(notes, 300, "notes")
    state = _state(workspace)
    previous = state.get("sweeps") if isinstance(state.get("sweeps"), list) else []
    record = {"on": when.isoformat(), "by": who, "notes": note}
    existing = state.get("sweep") if isinstance(state.get("sweep"), dict) else {}
    keep_new = True
    if existing.get("last_swept_on"):
        try:
            keep_new = when >= common.parse_date(existing["last_swept_on"], "last sweep date")
        except common.Round16Error:
            keep_new = True
    if keep_new:
        state["sweep"] = {"last_swept_on": when.isoformat(), "swept_by": who, "notes": note}
    previous.append(record)
    state["sweeps"] = previous
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    message = f"Recorded chimney inspection/sweep on {when.isoformat()} by {who}."
    if not keep_new:
        message += " A newer sweep is already on file, so status keeps the newer date."
    return {"message": message, "sweep": record, "latest_sweep": state["sweep"]}


def wood(
    workspace: Any,
    *,
    moisture: Any,
    seasoned_months: Any = None,
    measured_on: Any = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    pct = common.as_number(moisture, "wood moisture percent", low=0.0, high=100.0, allow_zero=False)
    months = None
    if seasoned_months not in (None, ""):
        months = common.whole_number(seasoned_months, "seasoned months", low=0, high=120)
    when = common.parse_date(measured_on, "measured on") if measured_on not in (None, "") else common.today(now)
    if when > common.today(now):
        raise WoodHeatError("measured-on date cannot be in the future")
    state = _state(workspace)
    entry = {"moisture_pct": pct, "seasoned_months": months, "measured_on": when.isoformat()}
    state["wood"] = entry
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {"message": f"Saved wood moisture reading: {pct:.1f}% (measured {when.isoformat()}).", "wood": entry}


def checklist() -> Dict[str, Any]:
    card = safety_cards.get_card("wood_heat")
    return {"items": list(CHECKLIST), "safety": card, "sources": list(card["sources"]), "note": "Seasonal checklist only. OffGrid does not inspect chimneys, light fires, or control heating equipment."}


def status(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    today = common.today(now)
    setup_row = state.get("setup") if isinstance(state.get("setup"), dict) else {}
    sweep_row = state.get("sweep") if isinstance(state.get("sweep"), dict) else {}
    wood_row = state.get("wood") if isinstance(state.get("wood"), dict) else {}
    stop: List[str] = []
    cautions: List[str] = []

    appliance = str(setup_row.get("appliance") or "").strip()
    chimney = str(setup_row.get("chimney") or "").strip()
    if appliance not in APPLIANCES:
        stop.append("Record the appliance type with --appliance.")
    if chimney not in CHIMNEYS:
        stop.append("Record the chimney type with --chimney.")
    if setup_row.get("clearances_confirmed") is not True:
        stop.append("Confirm the manufacturer's clearances around the stove, hearth, and connector.")
    if setup_row.get("co_alarm") is not True:
        stop.append("Install and test a working carbon monoxide alarm before burning.")
    if setup_row.get("smoke_alarm") is not True:
        stop.append("Install and test working smoke alarms before burning.")

    days_since: Optional[int] = None
    due_on = ""
    last_swept = str(sweep_row.get("last_swept_on") or "").strip()
    if not last_swept:
        stop.append("Have a qualified chimney professional inspect and sweep, then record the date and who did it.")
    else:
        try:
            swept_date = common.parse_date(last_swept, "last sweep date")
        except common.Round16Error:
            stop.append("The recorded sweep date is not valid. Record the real inspection date again.")
        else:
            days_since = (today - swept_date).days
            due_on = (swept_date + timedelta(days=SWEEP_DAYS)).isoformat()
            if days_since < 0:
                stop.append("The recorded sweep date is in the future. Record the real inspection date.")
            elif days_since > SWEEP_DAYS:
                stop.append(f"Chimney inspection/sweep is overdue by {days_since - SWEEP_DAYS} day(s). Have it inspected before burning.")
            elif days_since >= SWEEP_NOTICE_DAYS:
                cautions.append(f"Chimney inspection/sweep is due soon on {due_on}.")

    moisture = wood_row.get("moisture_pct")
    months = wood_row.get("seasoned_months")
    if moisture is None:
        cautions.append("Test wood moisture with a meter; burn only dry wood at or below 20% moisture.")
    else:
        pct = _stored_moisture(moisture)
        if pct is None:
            stop.append("The recorded wood moisture is not valid. Test the wood again.")
        elif pct > 20.0:
            stop.append(f"Wood moisture is {pct:.1f}%, above 20%. Do not burn wet wood; dry it longer to reduce creosote.")
        elif pct >= 18.0:
            cautions.append(f"Wood moisture is {pct:.1f}%, close to the 20% limit. Confirm with a fresh test and dry longer if unsure.")
    if months is None:
        cautions.append("Record how long the wood has seasoned; aim for at least 6 months.")
    else:
        try:
            month_count = int(months)
        except (TypeError, ValueError):
            cautions.append("The recorded seasoning time is not valid. Record the months the wood has dried.")
        else:
            if month_count < 6:
                cautions.append(f"Wood has seasoned {month_count} month(s). Aim for at least 6 months before burning.")

    verdict = "NOT_READY" if stop else ("CAUTION" if cautions else "READY")
    headlines = {
        "READY": "Wood heat records pass the safety checklist. Recheck conditions before every fire.",
        "CAUTION": "Wood heat records need a few checks before burning.",
        "NOT_READY": "Wood heat is NOT ready. Fix the stop items before burning.",
    }
    card = safety_cards.get_card("wood_heat")
    return {
        "schema": SCHEMA,
        "verdict": verdict,
        "headline": headlines[verdict],
        "setup": dict(setup_row),
        "sweep": dict(sweep_row),
        "wood": dict(wood_row),
        "days_since_sweep": days_since,
        "sweep_due_on": due_on,
        "stop_reasons": stop,
        "cautions": cautions,
        "checklist": list(CHECKLIST),
        "safety": card,
        "sources": list(card["sources"]),
        "note": "Records are your own notes. OffGrid does not inspect chimneys, test alarms, light fires, or control heating equipment. Follow local fire codes and the manufacturer's instructions.",
        "checked_at": common.now_iso(now),
    }


def format_status(report: Dict[str, Any]) -> List[str]:
    lines = [f"Wood heat: {report['verdict']}", "  " + report["headline"]]
    sweep = report.get("sweep") or {}
    if sweep.get("last_swept_on"):
        lines.append(f"  Last sweep: {sweep['last_swept_on']} by {sweep.get('swept_by') or 'not recorded'}" + (f"  Next due: {report['sweep_due_on']}" if report.get("sweep_due_on") else ""))
    else:
        lines.append("  Last sweep: not recorded")
    wood = report.get("wood") or {}
    if wood.get("moisture_pct") is not None:
        pct = _stored_moisture(wood.get("moisture_pct"))
        moisture_text = "invalid recorded value" if pct is None else f"{pct:.1f}%"
        lines.append(f"  Wood moisture: {moisture_text}  |  Seasoned: {wood.get('seasoned_months') if wood.get('seasoned_months') is not None else 'not recorded'} month(s)")
    else:
        lines.append("  Wood moisture: not tested")
    if report["stop_reasons"]:
        lines.append("Stop and fix:")
        lines.extend("  - " + item for item in report["stop_reasons"])
    if report["cautions"]:
        lines.append("Review:")
        lines.extend("  - " + item for item in report["cautions"])
    lines.append("Seasonal checklist:")
    lines.extend("  - " + item for item in report["checklist"])
    lines.extend(safety_cards.format_card(report["safety"]))
    lines.append("Note: " + report["note"])
    return lines
