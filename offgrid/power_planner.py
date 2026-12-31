"""Power budget planner: panels, battery, and loads in plain numbers.

Every number is either entered by the user or a clearly labelled default. This
module does simple arithmetic and shows every assumption. It does not invent
panel, battery, or appliance specifications, and it does not measure power.

Safety: this is a planning estimate only. Keep medical and life-safety loads on
their own supply. Stop and get qualified help before changing wiring or
batteries.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Mapping, Optional

# Clear defaults. Any default used is listed in the report assumptions.
DEFAULT_SUN_HOURS = 3.5
DEFAULT_SYSTEM_LOSS_PCT = 15.0
DEFAULT_DOD_PCT = 50.0

SAFETY_LINES = [
    "This is arithmetic from your entries, not a measurement.",
    "It ignores cloudy days, panel heat, battery age, and wiring losses beyond the labelled defaults.",
    "Keep medical and life-safety loads on their own supply. Do not shed them.",
    "Stop and get qualified help before changing wiring, fuses, or batteries.",
]


class PowerPlanError(ValueError):
    """A planner input is invalid, with a plain reason."""


def _number(value: Any, field: str, *, minimum: float = 0.0) -> Optional[float]:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise PowerPlanError(f"{field} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise PowerPlanError(f"{field} must be a number") from None
    if not math.isfinite(number):
        raise PowerPlanError(f"{field} must be a finite number")
    if number < minimum:
        raise PowerPlanError(f"{field} must be at least {minimum:g}")
    return number


def _round(value: Optional[float], places: int = 1) -> Optional[float]:
    if value is None:
        return None
    return round(float(value), places)


def parse_load(item: Any) -> Dict[str, Any]:
    """Accept a mapping or 'name:watts:hours[:priority]' text."""
    if isinstance(item, Mapping):
        name = str(item.get("name") or "load").strip() or "load"
        watts = _number(item.get("watts"), "load watts", minimum=0.0)
        hours = _number(item.get("hours", item.get("hours_day")), "load hours", minimum=0.0)
        priority = item.get("priority", 2)
        essential = bool(item.get("essential", False))
    else:
        parts = [part.strip() for part in str(item).split(":")]
        if len(parts) < 3:
            raise PowerPlanError(
                "each load needs name:watts:hours[:priority], for example fridge:60:8"
            )
        name = parts[0] or "load"
        watts = _number(parts[1], "load watts", minimum=0.0)
        hours = _number(parts[2], "load hours", minimum=0.0)
        priority = parts[3] if len(parts) > 3 and parts[3] else 2
        essential = False
    if watts is None or hours is None:
        raise PowerPlanError(f"load {name!r} needs watts and hours per day")
    if hours > 24:
        raise PowerPlanError(f"load {name!r} hours per day cannot be more than 24")
    if isinstance(priority, str):
        lowered = priority.strip().lower()
        if lowered in ("essential", "keep", "1"):
            priority = 1
        else:
            try:
                priority = int(priority)
            except ValueError:
                raise PowerPlanError(
                    f"load {name!r} priority must be 1 (keep), 2 (normal), or 3 (shed first)"
                ) from None
    if isinstance(priority, bool):
        priority = 2
    try:
        priority = int(priority)
    except (TypeError, ValueError):
        raise PowerPlanError(f"load {name!r} priority must be 1, 2, or 3") from None
    if priority not in (1, 2, 3):
        raise PowerPlanError(f"load {name!r} priority must be 1 (keep), 2 (normal), or 3 (shed first)")
    if essential:
        priority = 1
    return {
        "name": name[:60],
        "watts": float(watts),
        "hours": float(hours),
        "wh_day": _round(float(watts) * float(hours), 1),
        "priority": priority,
        "priority_word": {1: "keep", 2: "normal", 3: "shed first"}[priority],
        "essential": priority == 1,
    }


def plan_power(
    *,
    panels_w: float = 0.0,
    panel_count: int = 1,
    sun_hours: Optional[float] = None,
    battery_wh: Optional[float] = None,
    battery_ah: Optional[float] = None,
    battery_v: Optional[float] = None,
    dod_pct: Optional[float] = None,
    system_loss_pct: Optional[float] = None,
    loads: Optional[Iterable[Any]] = None,
) -> Dict[str, Any]:
    """Estimate daily balance, battery runtime, and what to shed first."""
    panel_w = _number(panels_w, "panel watts", minimum=0.0) or 0.0
    count = _number(panel_count, "panel count", minimum=0.0)
    if count is None:
        count = 1
    if int(count) != count or count < 1:
        raise PowerPlanError("panel count must be a whole number of 1 or more")
    count_i = int(count)

    assumptions: List[str] = []
    if sun_hours is None:
        sun_value = DEFAULT_SUN_HOURS
        assumptions.append(
            f"Sun hours: {sun_value:g} hours of full sun per day - labelled default, "
            "not measured. Replace it with your local value."
        )
    else:
        sun_value = _number(sun_hours, "sun hours", minimum=0.0) or 0.0
        assumptions.append(f"Sun hours: {sun_value:g} hours per day - entered by you.")
    if system_loss_pct is None:
        loss_value = DEFAULT_SYSTEM_LOSS_PCT
        assumptions.append(
            f"System loss: {loss_value:g}% - labelled default for heat and wiring, not measured."
        )
    else:
        loss_value = _number(system_loss_pct, "system loss percent", minimum=0.0) or 0.0
        if loss_value >= 100:
            raise PowerPlanError("system loss percent must be under 100")
        assumptions.append(f"System loss: {loss_value:g}% - entered by you.")
    if dod_pct is None:
        dod_value = DEFAULT_DOD_PCT
        assumptions.append(
            f"Battery depth of discharge: {dod_value:g}% - labelled default so you do "
            "not drain the battery flat. Replace it with your battery maker's limit."
        )
    else:
        dod_value = _number(dod_pct, "depth of discharge percent", minimum=0.0) or 0.0
        if dod_value <= 0 or dod_value > 100:
            raise PowerPlanError("depth of discharge percent must be above 0 and at most 100")
        assumptions.append(f"Battery depth of discharge: {dod_value:g}% - entered by you.")

    capacity_wh: Optional[float] = None
    if battery_wh is not None:
        capacity_wh = _number(battery_wh, "battery watt-hours", minimum=0.0)
        assumptions.append(f"Battery capacity: {capacity_wh:g} Wh - entered by you.")
    elif battery_ah is not None or battery_v is not None:
        ah = _number(battery_ah, "battery amp-hours", minimum=0.0)
        volts = _number(battery_v, "battery volts", minimum=0.0)
        if ah is not None and volts is not None:
            capacity_wh = ah * volts
            assumptions.append(
                f"Battery capacity: {ah:g} Ah x {volts:g} V = {capacity_wh:g} Wh - entered by you."
            )
        else:
            assumptions.append(
                "Battery capacity is incomplete: enter both amp-hours and volts, or watt-hours."
            )
    else:
        assumptions.append(
            "Battery capacity: not entered. No battery runtime estimate is made."
        )

    parsed_loads = [parse_load(item) for item in (loads or [])]
    if not parsed_loads:
        raise PowerPlanError("add at least one load, for example fridge:60:8")
    for load in parsed_loads:
        assumptions.append(
            f"{load['name']}: {load['watts']:g} W for {load['hours']:g} hours per day "
            f"= {load['wh_day']:g} Wh per day - entered by you (priority {load['priority']})."
        )

    panels_total_w = panel_w * count_i
    if panel_w:
        assumptions.append(
            f"Panels: {count_i} x {panel_w:g} W = {panels_total_w:g} W - entered by you."
        )
    else:
        assumptions.append("Panels: none entered, so daily solar generation is 0 Wh.")
    generation_wh = panels_total_w * sun_value * (1.0 - loss_value / 100.0)
    load_wh = sum(float(item["wh_day"] or 0.0) for item in parsed_loads)
    daily_balance = generation_wh - load_wh
    average_load_w = load_wh / 24.0 if load_wh else 0.0
    usable_wh = capacity_wh * (dod_value / 100.0) if capacity_wh is not None else None
    runtime_battery_only_hours = (
        usable_wh / average_load_w if usable_wh is not None and average_load_w > 0 else None
    )
    shortfall_wh = max(0.0, -daily_balance)
    battery_days = (
        usable_wh / shortfall_wh if usable_wh is not None and shortfall_wh > 0 else None
    )
    surplus_wh = max(0.0, daily_balance)

    # Shed order: lowest priority first (3, then 2), biggest daily use first.
    # Priority 1 (keep) is never suggested for shedding.
    candidates = sorted(
        (item for item in parsed_loads if item["priority"] > 1),
        key=lambda item: (-item["priority"], -(item["wh_day"] or 0.0), item["name"]),
    )
    shed_first: List[Dict[str, Any]] = []
    remaining = shortfall_wh
    for item in candidates:
        saved = 0.0
        if remaining > 0:
            take = min(remaining, float(item["wh_day"] or 0.0))
            saved = take
            remaining -= take
        shed_first.append(
            {
                "name": item["name"],
                "priority": item["priority"],
                "priority_word": item["priority_word"],
                "wh_day": item["wh_day"],
                "saves_wh_day": _round(saved, 1) if remaining <= 0 or saved else 0.0,
                "needed": saved > 0,
                "plain": (
                    f"{item['name']}: {item['wh_day']:g} Wh/day, priority {item['priority']} "
                    f"({item['priority_word']})"
                ),
            }
        )
    # Recompute clean savings for the selected shed set: sequential fill.
    selected: List[Dict[str, Any]] = []
    left = shortfall_wh
    if left > 0:
        for item in shed_first:
            if left <= 0:
                item["needed"] = False
                item["saves_wh_day"] = 0.0
                continue
            saved = min(left, float(item["wh_day"] or 0.0))
            left -= saved
            item["needed"] = True
            item["saves_wh_day"] = _round(saved, 1)
            selected.append(item)
    kept = [item for item in parsed_loads if item["priority"] == 1]

    if daily_balance >= 0:
        balance_plain = (
            f"Solar makes about {generation_wh:.0f} Wh/day and loads use {load_wh:.0f} Wh/day. "
            f"Daily balance: {daily_balance:+.0f} Wh (surplus)."
        )
    else:
        balance_plain = (
            f"Solar makes about {generation_wh:.0f} Wh/day and loads use {load_wh:.0f} Wh/day. "
            f"Daily shortfall: {shortfall_wh:.0f} Wh."
        )

    if runtime_battery_only_hours is None:
        runtime_plain = "Battery runtime: not estimated (battery capacity or load is missing)."
    else:
        runtime_plain = (
            f"Battery-only runtime: about {runtime_battery_only_hours:.1f} hours at the average "
            f"load of {average_load_w:.1f} W, using {usable_wh:.0f} Wh usable."
        )

    warnings: List[str] = []
    if shortfall_wh > 0 and remaining > 0:
        warnings.append(
            f"Even after shedding all listed priority 2 and 3 loads, {remaining:.0f} Wh/day "
            "of the shortfall remains. Reduce use, add panels, or add battery."
        )
    if kept:
        warning_names = ", ".join(item["name"] for item in kept)
        warnings.append(
            f"Kept loads are not shed: {warning_names}. Keep medical and life-safety loads on "
            "their own supply and check them with a qualified person."
        )

    return {
        "ok": True,
        "panels": {"panel_w": panel_w, "count": count_i, "total_w": panels_total_w},
        "sun_hours": sun_value,
        "system_loss_pct": loss_value,
        "generation_wh_day": _round(generation_wh, 1),
        "loads": parsed_loads,
        "load_wh_day": _round(load_wh, 1),
        "average_load_w": _round(average_load_w, 1),
        "daily_balance_wh": _round(daily_balance, 1),
        "surplus_wh_day": _round(surplus_wh, 1),
        "shortfall_wh_day": _round(shortfall_wh, 1),
        "battery_wh": _round(capacity_wh, 1),
        "usable_battery_wh": _round(usable_wh, 1),
        "dod_pct": dod_value,
        "runtime_battery_only_hours": _round(runtime_battery_only_hours, 1),
        "battery_days_without_sun": _round(battery_days, 1),
        "shed_first": shed_first,
        "shed_needed": [item["name"] for item in selected],
        "remaining_shortfall_wh_day": _round(remaining, 1) if shortfall_wh > 0 else 0.0,
        "kept_essential": [item["name"] for item in kept],
        "balance_plain": balance_plain,
        "runtime_plain": runtime_plain,
        "warnings": warnings,
        "assumptions": assumptions,
        "safety": SAFETY_LINES,
    }


def format_plan(report: Dict[str, Any]) -> List[str]:
    """Plain text for a terminal."""
    lines = [
        "Power budget planner",
        f"  {report.get('balance_plain')}",
        f"  {report.get('runtime_plain')}",
    ]
    days = report.get("battery_days_without_sun")
    if days is not None:
        lines.append(
            f"  Without sun, the usable battery covers about {days:g} day(s) of the shortfall."
        )
    lines.append("")
    lines.append("  Loads:")
    for item in report.get("loads", []):
        lines.append(
            f"    - {item['name']}: {item['watts']:g} W x {item['hours']:g} h = "
            f"{item['wh_day']:g} Wh/day, priority {item['priority']} ({item['priority_word']})"
        )
    lines.append("")
    lines.append("  What to shed first:")
    shed = report.get("shed_first") or []
    if not shed:
        lines.append("    No shed-able loads listed. Keep essential loads on their own supply.")
    else:
        for index, item in enumerate(shed, 1):
            status = (
                f"needed now, saves {item['saves_wh_day']:g} Wh/day"
                if item.get("needed")
                else "if you still need to shed"
            )
            lines.append(
                f"    {index}. {item['name']} ({item['wh_day']:g} Wh/day, priority "
                f"{item['priority']} {item['priority_word']}): {status}"
            )
    if report.get("shed_needed"):
        lines.append(f"  Needed now: {', '.join(report['shed_needed'])}")
    lines.append("")
    for warning in report.get("warnings", []):
        lines.append(f"  Warning: {warning}")
    lines.append("")
    lines.append("  Assumptions:")
    for item in report.get("assumptions", []):
        lines.append(f"    - {item}")
    lines.append("")
    lines.append("  Safety:")
    for item in report.get("safety", []):
        lines.append(f"    - {item}")
    return lines
