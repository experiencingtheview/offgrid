"""Towing and payload margin planner from ratings you enter.

This is a local arithmetic check. It does not weigh a vehicle or trailer, does
not replace a certified scale, does not give legal advice, and controls no
vehicle or brake system.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from . import round16_common as common
from . import safety_cards

UNITS = ("lb", "kg")


TowError = common.Round16Error


def _unit(value: Any) -> str:
    key = str(value or "lb").strip().lower()
    if key in ("lb", "lbs", "pound", "pounds"):
        return "lb"
    if key in ("kg", "kgs", "kilogram", "kilograms"):
        return "kg"
    raise TowError("unit must be lb or kg")


def _fmt(value: Optional[float], unit: str) -> str:
    if value is None:
        return "not entered"
    return f"{value:.1f} {unit}"


def check(
    *,
    vehicle_gvwr: Any,
    vehicle_curb_weight: Any,
    max_tow_rating: Any,
    max_tongue_rating: Any,
    trailer_weight: Any,
    tongue_weight: Any,
    cargo_weight: Any = 0,
    vehicle_gcwr: Any = None,
    trailer_gvwr: Any = None,
    unit: Any = "lb",
) -> Dict[str, Any]:
    unit_name = _unit(unit)
    gvwr = common.as_number(vehicle_gvwr, "vehicle GVWR", allow_zero=False)
    curb = common.as_number(vehicle_curb_weight, "vehicle curb weight", allow_zero=False)
    tow_rating = common.as_number(max_tow_rating, "maximum tow rating", allow_zero=False)
    tongue_rating = common.as_number(max_tongue_rating, "maximum tongue rating", allow_zero=False)
    trailer = common.as_number(trailer_weight, "loaded trailer weight", allow_zero=False)
    tongue = common.as_number(tongue_weight, "loaded tongue weight", allow_zero=False)
    cargo = common.as_number(cargo_weight, "vehicle cargo and passenger weight")

    gcwr: Optional[float] = None
    if vehicle_gcwr not in (None, ""):
        gcwr = common.as_number(vehicle_gcwr, "vehicle GCWR", allow_zero=False)
    trailer_rating: Optional[float] = None
    if trailer_gvwr not in (None, ""):
        trailer_rating = common.as_number(trailer_gvwr, "trailer GVWR", allow_zero=False)

    stop: List[str] = []
    cautions: List[str] = []
    checks: List[Dict[str, Any]] = []

    payload_capacity = gvwr - curb
    payload_used = cargo + tongue
    payload_left = payload_capacity - payload_used
    payload_ratio = (payload_left / payload_capacity * 100.0) if payload_capacity > 0 else 0.0
    payload_ok = payload_capacity > 0 and payload_left >= 0
    checks.append({"id": "payload", "ok": payload_ok, "detail": f"Payload left: {_fmt(payload_left, unit_name)} of {_fmt(payload_capacity, unit_name)}."})
    if payload_capacity <= 0:
        stop.append("Curb weight is at or above GVWR, so there is no payload margin. Check the ratings you entered.")
    elif payload_left < 0:
        stop.append(f"Payload is over GVWR by {_fmt(-payload_left, unit_name)}. Remove weight before towing.")
    elif payload_ratio < 10.0:
        cautions.append(f"Payload margin is only {payload_ratio:.1f}% of capacity. Leave more room for passengers, tools, and tongue weight.")

    trailer_margin = tow_rating - trailer
    trailer_ok = trailer_margin >= 0
    checks.append({"id": "tow_rating", "ok": trailer_ok, "detail": f"Loaded trailer: {_fmt(trailer, unit_name)} vs tow rating {_fmt(tow_rating, unit_name)}."})
    if not trailer_ok:
        stop.append(f"Loaded trailer is over the tow rating by {_fmt(-trailer_margin, unit_name)}.")
    elif tow_rating > 0 and trailer_margin / tow_rating < 0.10:
        cautions.append("Loaded trailer is within 10% of the tow rating. Leave margin for cargo, water, and road conditions.")

    tongue_ok = tongue <= tongue_rating
    checks.append({"id": "tongue_rating", "ok": tongue_ok, "detail": f"Tongue weight: {_fmt(tongue, unit_name)} vs tongue rating {_fmt(tongue_rating, unit_name)}."})
    if not tongue_ok:
        stop.append(f"Tongue weight is over the tongue rating by {_fmt(tongue - tongue_rating, unit_name)}.")

    tongue_ratio = tongue / trailer * 100.0 if trailer > 0 else 0.0
    ratio_ok = 10.0 <= tongue_ratio <= 15.0
    checks.append({"id": "tongue_ratio", "ok": ratio_ok, "detail": f"Tongue weight is {tongue_ratio:.1f}% of trailer weight; common guidance is 10-15%."})
    if tongue > trailer:
        stop.append("Tongue weight cannot be higher than loaded trailer weight. Recheck the scale numbers.")
    elif tongue_ratio < 5.0 or tongue_ratio > 20.0:
        stop.append(f"Tongue weight is {tongue_ratio:.1f}% of trailer weight, outside a safer 10-15% target. Do not tow; ask a qualified towing specialist to help load and weigh it.")
    elif not ratio_ok:
        cautions.append(f"Tongue weight is {tongue_ratio:.1f}% of trailer weight. Aim for 10-15% and confirm with a scale.")

    combined = curb + cargo + trailer
    gcwr_left: Optional[float] = None
    if gcwr is None:
        gcwr_ok = False
        checks.append({"id": "gcwr", "ok": False, "detail": "GCWR not entered; check the door label or owner manual."})
        cautions.append("GCWR was not entered. Check the vehicle door label or owner manual before calling the plan ready.")
    else:
        gcwr_left = gcwr - combined
        gcwr_ok = gcwr_left >= 0
        checks.append({"id": "gcwr", "ok": gcwr_ok, "detail": f"Combined weight: {_fmt(combined, unit_name)} vs GCWR {_fmt(gcwr, unit_name)}."})
        if not gcwr_ok:
            stop.append(f"Combined vehicle and trailer weight is over GCWR by {_fmt(-gcwr_left, unit_name)}.")
        elif gcwr > 0 and gcwr_left / gcwr < 0.10:
            cautions.append("Combined weight is within 10% of GCWR. Leave more margin before towing.")

    trailer_gvwr_left: Optional[float] = None
    if trailer_rating is not None:
        trailer_gvwr_left = trailer_rating - trailer
        trailer_gvwr_ok = trailer_gvwr_left >= 0
        checks.append({"id": "trailer_gvwr", "ok": trailer_gvwr_ok, "detail": f"Loaded trailer: {_fmt(trailer, unit_name)} vs trailer GVWR {_fmt(trailer_rating, unit_name)}."})
        if not trailer_gvwr_ok:
            stop.append(f"Loaded trailer is over its GVWR by {_fmt(-trailer_gvwr_left, unit_name)}.")
    else:
        checks.append({"id": "trailer_gvwr", "ok": None, "detail": "Trailer GVWR not entered; check the trailer plate."})

    verdict = "STOP" if stop else ("CAUTION" if cautions else "PASS")
    headlines = {
        "PASS": "Tow plan PASSES the entered rating checks. Confirm real weights at a certified scale before towing.",
        "CAUTION": "Tow plan needs review before towing. Do not treat it as ready yet.",
        "STOP": "STOP: the entered numbers exceed a rating or stability range. Do not tow.",
    }
    card = safety_cards.get_card("towing")
    return {
        "schema": "offgrid.tow-plan/1",
        "verdict": verdict,
        "headline": headlines[verdict],
        "unit": unit_name,
        "payload_capacity": payload_capacity,
        "payload_used": payload_used,
        "payload_left": payload_left,
        "payload_margin_pct": payload_ratio,
        "tongue_ratio_pct": tongue_ratio,
        "trailer_margin": trailer_margin,
        "gcwr_left": gcwr_left,
        "trailer_gvwr_left": trailer_gvwr_left,
        "checks": checks,
        "stop_reasons": stop,
        "cautions": cautions,
        "assumptions": [
            "All weights are numbers you entered for one loaded setup in the chosen unit.",
            "Curb weight should include a full tank and normal driver, as shown on the scale ticket or manual.",
            "Tongue weight counts as payload on the tow vehicle, and loaded trailer weight includes the tongue.",
            "Common tongue-weight guidance is 10-15% of loaded trailer weight; follow the vehicle and trailer maker ratings.",
        ],
        "safety": card,
        "sources": list(card["sources"]),
        "note": "Planning arithmetic only. OffGrid does not weigh the vehicle, control brakes or axles, or give legal advice. Follow the vehicle door label, trailer plate, and owner manual, and check local towing rules.",
    }


def format_report(report: Dict[str, Any]) -> List[str]:
    unit = report["unit"]
    lines = [
        f"Tow plan: {report['verdict']}",
        "  " + report["headline"],
        f"  Payload left: {_fmt(report['payload_left'], unit)} ({report['payload_margin_pct']:.1f}% of capacity)",
        f"  Tongue weight: {report['tongue_ratio_pct']:.1f}% of loaded trailer",
        "Checks:",
    ]
    for row in report["checks"]:
        mark = "PASS" if row["ok"] is True else ("NOT ENTERED" if row["ok"] is None else "FAIL")
        lines.append(f"  - [{mark}] {row['id']}: {row['detail']}")
    if report["stop_reasons"]:
        lines.append("Stop and fix:")
        lines.extend("  - " + item for item in report["stop_reasons"])
    if report["cautions"]:
        lines.append("Review before towing:")
        lines.extend("  - " + item for item in report["cautions"])
    lines.append("Assumptions:")
    lines.extend("  - " + item for item in report["assumptions"])
    lines.extend(safety_cards.format_card(report["safety"]))
    lines.append("Note: " + report["note"])
    return lines
