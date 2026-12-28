"""Water Quality Log: local readings and plain review flags.

The log stores your own readings for stored, rain, or well water. It is not a
lab test, does not treat water, and never certifies water as safe. A bacteria
result of present is a stop item.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from . import round4_common as common
from . import safety_cards

FILENAME = "water_quality.json"
SCHEMA = "offgrid.water-quality-log/1"
BACTERIA = ("absent", "present", "not_tested")
RANGES = [
    "pH 6.5 to 8.5",
    "turbidity 1 NTU or lower",
    "free chlorine 0.2 to 4.0 ppm",
]
WaterError = common.Round4Error


def _empty() -> Dict[str, Any]:
    return {"schema": SCHEMA, "readings": [], "next_reading": 1, "updated_at": ""}


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, _empty)


def _optional_number(value: Any, field: str, *, high: float) -> Optional[float]:
    if value in (None, ""):
        return None
    return common.as_number(value, field, low=0.0, high=high)


def _evaluate(reading: Dict[str, Any]) -> Dict[str, Any]:
    stop: List[str] = []
    cautions: List[str] = []
    bacteria = str(reading.get("bacteria") or "not_tested").lower()
    if bacteria == "present":
        stop.append("Bacteria result says present. Do not drink, cook, brush teeth, or wash dishes with this water. Use another safe water source and follow your local health department.")
    elif bacteria == "not_tested":
        cautions.append("No bacteria test result is recorded. Clear water or a chlorine reading does not prove water is safe.")
    ph = common.stored_number(reading.get("ph")) if reading.get("ph") is not None else None
    turbidity = common.stored_number(reading.get("turbidity")) if reading.get("turbidity") is not None else None
    chlorine = common.stored_number(reading.get("chlorine")) if reading.get("chlorine") is not None else None
    if ph is not None:
        if ph < 6.5 or ph > 8.5:
            cautions.append(f"pH {ph:g} is outside the general planning range (6.5 to 8.5). Local rules and source type can differ.")
    if turbidity is not None:
        if turbidity > 1.0:
            cautions.append(f"Turbidity {turbidity:g} NTU is above 1 NTU, a common drinking-water planning limit. Cloudy water can hide germs; do not rely on looks.")
    if chlorine is not None:
        if chlorine < 0.2 or chlorine > 4.0:
            cautions.append(f"Free chlorine {chlorine:g} ppm is outside the general planning range (0.2 to 4.0 ppm). Source type and local rules can differ.")
    if stop:
        verdict = "STOP"
        headline = "DO NOT DRINK: a bacteria result says present. Use another water source and get advice from your local health department."
    elif cautions:
        verdict = "REVIEW"
        headline = "Review the flags below before drinking. This log does not certify water as safe."
    else:
        verdict = "IN_RANGE"
        headline = "Recorded readings sit inside common planning ranges. This does not prove water is safe; keep testing and follow local rules."
    return {"verdict": verdict, "headline": headline, "stop_reasons": stop, "cautions": cautions}


def record(
    workspace: Any,
    source: Any,
    *,
    ph: Any = None,
    turbidity: Any = None,
    chlorine: Any = None,
    bacteria: Any = "not_tested",
    on: Any = "",
    notes: Any = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    label = common.clean_text(source, 100, "water source", required=True)
    when = common.parse_date(on, "reading date") if on not in (None, "") else common.today(now)
    if when > common.today(now):
        raise WaterError("reading date cannot be in the future")
    ph_value = _optional_number(ph, "pH", high=14.0)
    turb_value = _optional_number(turbidity, "turbidity NTU", high=1000.0)
    chlor_value = _optional_number(chlorine, "free chlorine ppm", high=20.0)
    germ = str(bacteria or "not_tested").strip().lower()
    if germ not in BACTERIA:
        raise WaterError("bacteria result must be one of: " + ", ".join(BACTERIA))
    if ph_value is None and turb_value is None and chlor_value is None and germ == "not_tested":
        raise WaterError("record at least one reading: pH, turbidity, chlorine, or a bacteria result")
    state = _state(workspace)
    row = {
        "id": f"reading-{int(state.get('next_reading', 1))}",
        "source": label,
        "on": when.isoformat(),
        "ph": ph_value,
        "turbidity": turb_value,
        "chlorine": chlor_value,
        "bacteria": germ,
        "notes": common.clean_text(notes, 400, "notes"),
        "recorded_at": common.now_iso(now),
    }
    state["next_reading"] = int(state.get("next_reading", 1)) + 1
    state.setdefault("readings", []).append(row)
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    evaluation = _evaluate(row)
    card = safety_cards.get_card("rainwater")
    report = {
        "schema": SCHEMA,
        "message": f"Saved reading {row['id']} for {label}: {evaluation['verdict']}.",
        "reading": row,
        "verdict": evaluation["verdict"],
        "headline": evaluation["headline"],
        "stop_reasons": evaluation["stop_reasons"],
        "cautions": evaluation["cautions"],
        "planning_ranges": list(RANGES),
        "safety": card,
        "sources": list(card["sources"]),
        "note": "Local readings only. OffGrid does not test or treat water and never certifies water as safe. Follow local health rules and use a certified lab for important decisions.",
    }
    return report


def _rows(state: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = state.get("readings") if isinstance(state.get("readings"), list) else []
    return [dict(row) for row in rows if isinstance(row, dict)]


def history(workspace: Any, *, source: str = "") -> Dict[str, Any]:
    state = _state(workspace)
    filter_text = str(source or "").strip().lower()
    rows = []
    for row in _rows(state):
        if filter_text and filter_text not in str(row.get("source", "")).lower():
            continue
        evaluation = _evaluate(row)
        rows.append({**row, **evaluation})
    card = safety_cards.get_card("rainwater")
    return {
        "schema": SCHEMA,
        "count": len(rows),
        "readings": rows,
        "filter": source,
        "safety": card,
        "sources": list(card["sources"]),
        "note": "Local reading history only. No network, no lab connection, and no automatic deletion.",
    }


def status(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    rows = _rows(state)
    latest: Dict[str, Dict[str, Any]] = {}
    stop_sources: List[str] = []
    counts: Dict[str, int] = {"STOP": 0, "REVIEW": 0, "IN_RANGE": 0}
    for row in rows:
        evaluation = _evaluate(row)
        counts[evaluation["verdict"]] = counts.get(evaluation["verdict"], 0) + 1
        source = str(row.get("source") or "unknown")
        latest[source.lower()] = {"source": source, **row, **evaluation}
    for entry in latest.values():
        if entry["verdict"] == "STOP":
            stop_sources.append(entry["source"])
    sources = sorted(latest.values(), key=lambda item: str(item.get("source", "")).lower())
    stop = [f"Latest reading for {name} says bacteria present. Do not drink that water." for name in stop_sources]
    card = safety_cards.get_card("rainwater")
    return {
        "schema": SCHEMA,
        "reading_count": len(rows),
        "counts": counts,
        "sources": sources,
        "stop_sources": stop_sources,
        "stop_reasons": stop,
        "safety": card,
        "sources_checked": list(card["sources"]),
        "note": "Latest reading for each source only. OffGrid does not test or treat water and never certifies water as safe. No network and no automatic deletion.",
    }


def format_reading(report: Dict[str, Any]) -> List[str]:
    row = report["reading"]
    lines = [
        f"Water Quality Log: {row['source']} ({row['id']}) on {row['on']} - {report['verdict']}",
        "  " + report["headline"],
    ]
    parts = []
    if row.get("ph") is not None:
        parts.append(f"pH {row['ph']:g}")
    if row.get("turbidity") is not None:
        parts.append(f"turbidity {row['turbidity']:g} NTU")
    if row.get("chlorine") is not None:
        parts.append(f"free chlorine {row['chlorine']:g} ppm")
    parts.append(f"bacteria: {row.get('bacteria')}")
    lines.append("  Readings: " + "  |  ".join(parts))
    if row.get("notes"):
        lines.append("  Notes: " + row["notes"])
    if report["stop_reasons"]:
        lines.append("Stop and fix:")
        lines.extend("  - " + item for item in report["stop_reasons"])
    if report["cautions"]:
        lines.append("Review:")
        lines.extend("  - " + item for item in report["cautions"])
    lines.append("Planning ranges (not a lab standard): " + "; ".join(report["planning_ranges"]))
    lines.extend(safety_cards.format_card(report["safety"]))
    lines.append("Note: " + report["note"])
    return lines


def format_status(report: Dict[str, Any]) -> List[str]:
    lines = [f"Water Quality Log: {report['reading_count']} reading(s) across {len(report['sources'])} source(s)"]
    if not report["sources"]:
        lines.append("  No water readings recorded yet.")
    for entry in report["sources"]:
        lines.append(f"  - [{entry['verdict']}] {entry['source']} latest {entry.get('on')} (reading {entry.get('id')})")
        for item in entry.get("stop_reasons") or []:
            lines.append("      STOP: " + item)
        for item in entry.get("cautions") or []:
            lines.append("      Review: " + item)
    lines.extend(safety_cards.format_card(report["safety"]))
    lines.append("Note: " + report["note"])
    return lines


def format_history(report: Dict[str, Any]) -> List[str]:
    lines = [f"Water Quality Log history: {report['count']} reading(s)"]
    if not report["readings"]:
        lines.append("  No readings recorded yet.")
    for row in report["readings"]:
        lines.append(f"  - [{row.get('verdict')}] {row.get('id')} {row.get('source')} on {row.get('on')} (bacteria: {row.get('bacteria')})")
    lines.extend(safety_cards.format_card(report["safety"]))
    lines.append("Note: " + report["note"])
    return lines
