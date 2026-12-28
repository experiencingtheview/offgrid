"""Water Harvesting Optimizer: roof, rainfall, tank, and barrel planning math.

All results use numbers you enter and clearly labelled assumptions. The tool
does not measure rainfall and does not make harvested water safe to drink.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence

from . import safety_cards
from .round6_common import Round6Error, as_number

MM_PER_INCH = 25.4
LITERS_PER_GALLON = 3.785411784
SQFT_PER_M2 = 10.7639104167
MONTH_DAYS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


class WaterError(Round6Error):
    """Water harvesting inputs were not valid."""


def _in_list(value: Any, label: str, count: int = 12) -> List[float]:
    if isinstance(value, str):
        parts = [part.strip() for part in value.split(",") if part.strip() != ""]
    elif isinstance(value, (list, tuple)):
        parts = list(value)
    else:
        parts = [value]
    if len(parts) == 1 and count > 1:
        parts = parts * count
    if len(parts) != count:
        raise WaterError(f"{label} needs {count} monthly values separated by commas, or one value used for every month")
    return [as_number(item, label, low=0) for item in parts]


def plan_harvest(
    *,
    roof_length: Any,
    roof_width: Any,
    roof_unit: str = "ft",
    rainfall: Any,
    rainfall_unit: str = "in",
    rain_events: Any = 8,
    runoff_coefficient: Any = 0.85,
    filter_efficiency: Any = 0.90,
    first_flush_mm: Any = 2.0,
    daily_use: Any,
    volume_unit: str = "gal",
    tank_size: Any = None,
    barrel_size: Any = None,
    storage_days: Any = 14,
) -> Dict[str, Any]:
    r_unit = str(roof_unit or "ft").strip().lower()
    if r_unit not in ("ft", "m"):
        raise WaterError("roof unit must be ft or m")
    rain_unit = str(rainfall_unit or "in").strip().lower()
    if rain_unit not in ("in", "mm"):
        raise WaterError("rainfall unit must be in or mm")
    v_raw = str(volume_unit or "gal").strip().lower()
    if v_raw not in ("gal", "l"):
        raise WaterError("volume unit must be gal or L")
    v_unit = "L" if v_raw == "l" else "gal"
    length = as_number(roof_length, "roof length", allow_zero=False)
    width = as_number(roof_width, "roof width", allow_zero=False)
    runoff = as_number(runoff_coefficient, "runoff coefficient", low=0.1, high=1.0)
    eff = as_number(filter_efficiency, "filter efficiency", low=0.1, high=1.0)
    flush = as_number(first_flush_mm, "first flush depth", low=0.0, high=20.0)
    use = as_number(daily_use, "daily use", allow_zero=False)
    storage = as_number(storage_days, "storage days", low=1, high=365)
    rain_values = _in_list(rainfall, "rainfall")
    event_values = _in_list(rain_events, "rain events")
    events = []
    for value in event_values:
        rounded = int(round(value))
        if rounded < 0 or rounded > 31:
            raise WaterError("rain events per month must be whole numbers from 0 to 31")
        events.append(rounded)
    if r_unit == "ft":
        length_ft, width_ft = length, width
        length_m, width_m = length / 3.280839895, width / 3.280839895
    else:
        length_m, width_m = length, width
        length_ft, width_ft = length * 3.280839895, width * 3.280839895
    area_m2 = length_m * width_m
    area_ft2 = length_ft * width_ft
    factor = LITERS_PER_GALLON if v_unit == "gal" else 1.0

    def volume_out(liters: float) -> float:
        return round(liters / factor, 1)

    tank_limit = None if tank_size in (None, "") else as_number(tank_size, "tank size", low=0)
    if barrel_size in (None, ""):
        barrel = 55.0 if v_unit == "gal" else 200.0
        barrel_default = True
    else:
        barrel = as_number(barrel_size, "barrel size", allow_zero=False)
        barrel_default = False
    suggested = use * storage
    barrels_needed = math.ceil((suggested - 1e-9) / barrel)
    monthly = []
    annual_gross = annual_runoff = annual_flush = annual_harvest = annual_overflow_risk = 0.0
    for index in range(12):
        rain_mm = rain_values[index] * MM_PER_INCH if rain_unit == "in" else rain_values[index]
        gross_l = area_m2 * rain_mm
        runoff_l = gross_l * runoff
        flush_l = min(runoff_l, area_m2 * flush * events[index])
        harvest_l = max(0.0, runoff_l - flush_l) * eff
        annual_gross += gross_l
        annual_runoff += runoff_l
        annual_flush += flush_l
        annual_harvest += harvest_l
        use_month = use * MONTH_DAYS[index]
        overflow_risk = 0.0
        if tank_limit is not None:
            # Without daily drawdown modeling, flag only when a month's harvest alone exceeds the tank.
            overflow_risk = max(0.0, (harvest_l / factor) - tank_limit)
            annual_overflow_risk += overflow_risk
        monthly.append(
            {
                "month": index + 1,
                "rainfall_mm": round(rain_mm, 1),
                "events": events[index],
                "gross": volume_out(gross_l),
                "first_flush_discarded": volume_out(flush_l),
                "harvest_estimate": volume_out(harvest_l),
                "use_estimate": round(use_month, 1),
                "harvest_minus_use": round(volume_out(harvest_l) - use_month, 1),
                "largest_overflow_risk": round(overflow_risk, 1) if tank_limit is not None else None,
            }
        )
    first_flush_per_event = volume_out(area_m2 * flush)
    gutter_length = 2 * (length + width)
    # A simple check of whether tank storage is smaller than one month's harvest.
    largest_month = max((row["harvest_estimate"] for row in monthly), default=0.0)
    tank_meets = None if tank_limit is None else tank_limit >= suggested
    return {
        "schema": "offgrid.water-harvest/1",
        "units": {"roof": r_unit, "rainfall": rain_unit, "volume": v_unit},
        "inputs": {
            "roof_length": length,
            "roof_width": width,
            "area_m2": round(area_m2, 2),
            "area_ft2": round(area_ft2, 1),
            "daily_use": use,
            "storage_days": storage,
            "tank_size": tank_limit,
            "barrel_size": barrel,
            "barrel_size_is_default": barrel_default,
            "runoff_coefficient": runoff,
            "filter_efficiency": eff,
            "first_flush_mm": flush,
        },
        "assumptions": {
            "runoff_coefficient": "You entered this. It accounts for roof material and splash loss.",
            "filter_efficiency": "You entered this. A filter does not make water safe to drink.",
            "first_flush": "The first flush depth is discarded once per rain event, up to the water collected.",
            "rain_events": "Monthly counts you entered. The same count is used for every month if you gave one value.",
            "tank_overflow": "Largest overflow risk is the month's harvest minus tank size when it is positive; tank use during the month is not subtracted.",
            "barrel": "Barrel size is a labelled default unless you entered one." if barrel_default else "Barrel size was entered by you.",
        },
        "monthly": monthly,
        "annual": {
            "gross": volume_out(annual_gross),
            "after_runoff": volume_out(annual_runoff),
            "first_flush_discarded": volume_out(annual_flush),
            "harvest_estimate": volume_out(annual_harvest),
            "largest_overflow_risk_sum": volume_out(annual_overflow_risk) if tank_limit is not None else None,
        },
        "tank": {
            "suggested_storage": round(suggested, 1),
            "suggested_rule": f"Daily use {use} {v_unit} x {storage:g} storage days.",
            "tank_size": tank_limit,
            "meets_suggested": tank_meets,
            "largest_month_harvest": round(largest_month, 1),
            "barrels_needed": barrels_needed,
            "barrel_size": barrel,
            "message": (
                "Add --tank-size to compare your planned tank with suggested storage."
                if tank_limit is None
                else f"Suggested storage is {round(suggested, 1)} {v_unit}; your tank is {tank_limit:g} {v_unit} and "
                + ("meets or exceeds it." if tank_meets else "is smaller than suggested.")
            ),
        },
        "gutter": {
            "roof_perimeter": round(gutter_length, 2),
            "perimeter_unit": r_unit,
            "first_flush_needed_per_event": first_flush_per_event,
            "message": (
                "Measure the actual gutter runs and confirm downspout capacity with the gutter maker or a qualified installer. "
                "A simple gable roof usually has a downspout at each low end."
            ),
        },
        "filter": {
            "first_flush_diverter_size": first_flush_per_event,
            "filter_efficiency": eff,
            "message": (
                f"Size a first-flush diverter to hold at least {first_flush_per_event} {v_unit} per rain event, "
                "clean the gutter screen and filter regularly, and replace filter media as the maker says."
            ),
        },
        "potable_warning": "Do not drink untreated rainwater. If you plan to drink, cook, or bathe with it, test and treat it with advice from your local health department.",
        "note": "All results are estimates from numbers you entered. This is a planning tool, not a plumbing or structural design.",
        "safety": safety_cards.get_card("rainwater"),
    }


def format_plan(report: Mapping[str, Any]) -> List[str]:
    u = report["units"]
    v = u["volume"]
    lines = [
        f"Water Harvesting Optimizer (volumes in {v}; rainfall in {u['rainfall']}; roof in {u['roof']})",
        f"  Roof footprint: {report['inputs']['area_m2']} m2 ({report['inputs']['area_ft2']} ft2)",
        f"  Annual harvest estimate: {report['annual']['harvest_estimate']} {v}",
        f"    Gross rain on roof: {report['annual']['gross']} {v}; after runoff: {report['annual']['after_runoff']} {v}; first flush discarded: {report['annual']['first_flush_discarded']} {v}",
        "  Monthly estimate:",
        "    Month  Rain(mm)  Events  Gross  First-flush  Harvest  Use  Harvest-Use",
    ]
    for row in report["monthly"]:
        risk = "" if row["largest_overflow_risk"] is None else f"  Overflow risk: {row['largest_overflow_risk']}"
        lines.append(
            f"    {row['month']:>5}  {row['rainfall_mm']:>8}  {row['events']:>6}  {row['gross']:>5}  {row['first_flush_discarded']:>11}  {row['harvest_estimate']:>7}  {row['use_estimate']:>3}  {row['harvest_minus_use']:>11}{risk}"
        )
    tank = report["tank"]
    lines.append(f"  Tank: {tank['message']}")
    lines.append(f"  Barrels: {tank['barrels_needed']} x {tank['barrel_size']} {v} ({tank['suggested_rule']})")
    lines.append(f"  Gutter: perimeter {report['gutter']['roof_perimeter']} {report['gutter']['perimeter_unit']}. {report['gutter']['message']}")
    lines.append(f"  Filter: {report['filter']['message']}")
    lines.append(f"  {report['potable_warning']}")
    lines.append("  Assumptions:")
    for key, text in report["assumptions"].items():
        lines.append(f"    - {key}: {text}")
    lines.append(f"  {report['note']}")
    lines.extend(safety_cards.format_card(report["safety"]))
    return lines
