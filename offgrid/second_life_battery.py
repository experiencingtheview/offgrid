"""Second-Life Battery Grader: conservative grades from your own battery tests.

Grades come only from recorded measurements and physical condition. The tool
does not charge, discharge, test, or certify a battery, and it refuses a damaged
battery or a very low resting voltage.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from . import round4_common as common
from . import safety_cards

FILENAME = "battery_grades.json"
SCHEMA = "offgrid.second-life-battery/1"
CHEMISTRIES = ("lead_acid", "agm", "gel", "lifepo4", "li_ion", "nimh", "other")
CONDITIONS = ("good", "worn", "swollen", "leaking", "damaged")
ASSUMPTIONS = [
    "Capacity percent uses only the rated Ah and measured Ah you enter. It does not verify the test rate, temperature, or cut-off voltage.",
    "A rested voltage below half of the nominal voltage is treated as a stop item. Voltage alone does not prove capacity or health.",
    "Grade A is 80% or more of rated capacity, B is 70-79.9%, C is 60-69.9%, and below 60% is RETIRE. A worn condition caps the grade at B.",
    "Swollen, leaking, or damaged batteries get DO_NOT_USE. Do not charge, move, or open a damaged battery; ask a battery recycler or fire service.",
    "OffGrid does not test batteries, certify safety, estimate price, or give insurance or legal advice.",
]

HEADLINES = {
    "GRADE_A": "Grade A by your recorded capacity test. Retest before critical use; this is not a certification.",
    "GRADE_B": "Grade B by your recorded capacity test. Use for lighter duties and retest before critical use.",
    "GRADE_C": "Grade C: capacity is low. Use only for light non-critical tasks or plan to recycle.",
    "RETIRE": "RETIRE: recorded capacity or voltage is below the safe planning line.",
    "INSPECT": "INSPECT: record a capacity test result before using this battery in service.",
    "DO_NOT_USE": "DO NOT USE: physical damage or a very low resting voltage is a stop item.",
}

BatteryError = common.Round4Error


def _empty() -> Dict[str, Any]:
    return {"schema": SCHEMA, "grades": [], "next_grade": 1, "updated_at": ""}


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, _empty)


def grade_battery(
    workspace: Any,
    *,
    label: Any,
    chemistry: Any,
    nominal_v: Any,
    rated_ah: Any,
    measured_ah: Any = None,
    condition: Any = "good",
    rested_v: Any = None,
    measured_on: Any = "",
    notes: Any = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    name = common.clean_text(label, 100, "battery label", required=True)
    chem = str(chemistry or "").strip().lower()
    if chem not in CHEMISTRIES:
        raise BatteryError("chemistry must be one of: " + ", ".join(CHEMISTRIES))
    nominal = common.as_number(nominal_v, "nominal voltage", low=0.1, high=400.0)
    rated = common.as_number(rated_ah, "rated Ah", low=0.1, high=5000.0)
    measured: Optional[float] = None
    if measured_ah not in (None, ""):
        measured = common.as_number(measured_ah, "measured Ah", low=0.0, high=10000.0)
    cond = str(condition or "good").strip().lower()
    if cond not in CONDITIONS:
        raise BatteryError("condition must be one of: " + ", ".join(CONDITIONS))
    rested: Optional[float] = None
    if rested_v not in (None, ""):
        rested = common.as_number(rested_v, "rested voltage", low=0.0, high=1000.0)
    when = common.parse_date(measured_on, "measured on") if measured_on not in (None, "") else common.today(now)
    if when > common.today(now):
        raise BatteryError("measured-on date cannot be in the future")

    stop: List[str] = []
    cautions: List[str] = []
    if cond in ("swollen", "leaking", "damaged"):
        stop.append(f"Physical condition is {cond}. Do not use or charge this battery. Keep it away from heat and ask a battery recycler or fire service.")
    if rested is not None:
        if rested < nominal * 0.5:
            stop.append(f"Rested voltage {rested:.2f} V is below half of the nominal {nominal:.2f} V. Treat the battery as over-discharged or damaged; do not charge it without a qualified check.")
        elif rested < nominal * 0.8:
            cautions.append(f"Rested voltage {rested:.2f} V is below 80% of nominal. Recheck after a full resting period and confirm chemistry-specific limits.")
    capacity_pct: Optional[float] = None
    grade_pct: Optional[float] = None
    if measured is None:
        cautions.append("No capacity test result recorded. Record a measured Ah result from a proper capacity test before using this grade.")
    else:
        raw_pct = measured / rated * 100.0
        capacity_pct = round(raw_pct, 2)
        grade_pct = raw_pct
        if raw_pct < 60.0:
            stop.append(f"Measured capacity is {raw_pct:.2f}% of rated Ah, below the 60% retire line. Retire the battery from service and recycle it.")
        elif raw_pct < 70.0:
            cautions.append(f"Measured capacity is {raw_pct:.2f}% of rated Ah (grade C). Use only for light non-critical tasks and test again soon.")
        elif raw_pct < 80.0:
            cautions.append(f"Measured capacity is {raw_pct:.2f}% of rated Ah (grade B). Test again before critical use.")
        if cond == "worn" and raw_pct >= 80.0:
            cautions.append("Condition is worn, so the grade is capped at B even though measured capacity is 80% or more.")
            grade_pct = min(raw_pct, 79.999)

    if any(item.startswith("Physical condition") or item.startswith("Rested voltage") for item in stop):
        verdict = "DO_NOT_USE"
    elif any("below the 60% retire line" in item for item in stop):
        verdict = "RETIRE"
    elif measured is None:
        verdict = "INSPECT"
    elif grade_pct is not None and grade_pct >= 80.0:
        verdict = "GRADE_A"
    elif grade_pct is not None and grade_pct >= 70.0:
        verdict = "GRADE_B"
    else:
        verdict = "GRADE_C"

    state = _state(workspace)
    record = {
        "id": f"battery-{int(state.get('next_grade', 1))}",
        "label": name,
        "chemistry": chem,
        "nominal_v": nominal,
        "rated_ah": rated,
        "measured_ah": measured,
        "capacity_pct": capacity_pct,
        "condition": cond,
        "rested_v": rested,
        "measured_on": when.isoformat(),
        "notes": common.clean_text(notes, 400, "notes"),
        "verdict": verdict,
        "stop_reasons": stop,
        "cautions": cautions,
        "recorded_at": common.now_iso(now),
    }
    state["next_grade"] = int(state.get("next_grade", 1)) + 1
    state.setdefault("grades", []).append(record)
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    report = _report_from_record(record)
    return {"message": f"Saved battery record {record['id']}: {name} -> {verdict}.", **report}


def _report_from_record(record: Dict[str, Any]) -> Dict[str, Any]:
    verdict = str(record.get("verdict") or "INSPECT")
    card = safety_cards.get_card("electrical")
    return {
        "schema": SCHEMA,
        "record": dict(record),
        "verdict": verdict,
        "headline": HEADLINES.get(verdict, HEADLINES["INSPECT"]),
        "capacity_pct": record.get("capacity_pct"),
        "stop_reasons": list(record.get("stop_reasons") or []),
        "cautions": list(record.get("cautions") or []),
        "assumptions": list(ASSUMPTIONS),
        "safety": card,
        "sources": list(card["sources"]),
        "note": "Local planning record only. OffGrid did not test this battery. Use a proper capacity test, follow the battery maker, and recycle batteries safely.",
    }


def history(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    rows = [dict(row) for row in (state.get("grades") if isinstance(state.get("grades"), list) else []) if isinstance(row, dict)]
    counts: Dict[str, int] = {}
    for row in rows:
        verdict = str(row.get("verdict") or "UNKNOWN")
        counts[verdict] = counts.get(verdict, 0) + 1
    card = safety_cards.get_card("electrical")
    return {
        "schema": SCHEMA,
        "count": len(rows),
        "counts": counts,
        "grades": rows,
        "safety": card,
        "sources": list(card["sources"]),
        "note": "Local battery grade history only. No network, no prices, and no automatic deletion.",
    }


def show(workspace: Any, grade_id: Any) -> Dict[str, Any]:
    key = str(grade_id or "").strip().lower()
    if not key:
        raise BatteryError("give a battery record id, for example battery-1")
    for row in history(workspace)["grades"]:
        if str(row.get("id", "")).lower() == key:
            return _report_from_record(row)
    raise BatteryError(f"unknown battery record id: {grade_id}")


def format_grade(report: Dict[str, Any]) -> List[str]:
    record = report["record"]
    lines = [
        f"Second-Life Battery Grader: {record['label']} ({record['id']}) - {report['verdict']}",
        "  " + report["headline"],
        f"  Chemistry: {record['chemistry']}  |  Nominal: {record['nominal_v']:.2f} V  |  Rated: {record['rated_ah']:.2f} Ah",
        f"  Condition: {record['condition']}  |  Measured on: {record['measured_on']}",
    ]
    if record.get("measured_ah") is not None:
        lines.append(f"  Measured capacity: {record['measured_ah']:.2f} Ah ({record.get('capacity_pct')}% of rated)")
    else:
        lines.append("  Measured capacity: not recorded")
    if record.get("rested_v") is not None:
        lines.append(f"  Rested voltage: {record['rested_v']:.2f} V")
    if report.get("stop_reasons"):
        lines.append("Stop and fix:")
        lines.extend("  - " + item for item in report["stop_reasons"])
    if report.get("cautions"):
        lines.append("Review:")
        lines.extend("  - " + item for item in report["cautions"])
    lines.append("Assumptions:")
    lines.extend("  - " + item for item in report.get("assumptions") or ASSUMPTIONS)
    lines.extend(safety_cards.format_card(report["safety"]))
    lines.append("Note: " + report["note"])
    return lines


def format_history(report: Dict[str, Any]) -> List[str]:
    lines = [f"Second-Life Battery Grader history: {report['count']} record(s)"]
    if not report["grades"]:
        lines.append("  No battery grades recorded yet.")
    for row in report["grades"]:
        pct = f"{row.get('capacity_pct')}%" if row.get("capacity_pct") is not None else "no capacity result"
        lines.append(f"  - [{row.get('verdict')}] {row.get('id')} {row.get('label')} ({row.get('chemistry')}, {pct}, {row.get('condition')})")
    lines.extend(safety_cards.format_card(report["safety"]))
    lines.append("Note: " + report["note"])
    return lines
