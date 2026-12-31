"""Rig Clearance Scout: low-clearance check from your own route records.

This is a local arithmetic check of heights, widths, and weight limits you
enter. It reads no sensors, uses no GPS or map data, controls no vehicle, and
never replaces signs, a spotter, or getting out to look.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from . import round4_common as common
from . import safety_cards

FILENAME = "rig_clearance.json"
SCHEMA = "offgrid.rig-clearance/1"

RigError = common.Round4Error


def _empty() -> Dict[str, Any]:
    return {
        "schema": SCHEMA,
        "rig": {"height_ft": None, "width_ft": None, "weight_lb": None, "margin_in": 6.0},
        "obstacles": [],
        "next_obstacle": 1,
        "updated_at": "",
    }


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, _empty)


def _optional_limit(value: Any, field: str, *, high: float) -> Optional[float]:
    if value in (None, ""):
        return None
    return common.as_number(value, field, low=0.1, high=high)


def set_rig(
    workspace: Any,
    *,
    height_ft: Any,
    width_ft: Any,
    weight_lb: Any,
    margin_in: Any = 6,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    rig = {
        "height_ft": common.as_number(height_ft, "rig height in feet", low=0.1, high=60.0),
        "width_ft": common.as_number(width_ft, "rig width in feet", low=0.1, high=30.0),
        "weight_lb": common.as_number(weight_lb, "rig weight in pounds", low=1.0, high=200000.0),
        "margin_in": common.as_number(margin_in, "safety margin in inches", low=0.0, high=60.0),
    }
    state = _state(workspace)
    state["rig"] = rig
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {
        "message": (
            f"Saved rig profile: {rig['height_ft']} ft tall, {rig['width_ft']} ft wide, "
            f"{rig['weight_lb']:.0f} lb, with {rig['margin_in']} in clearance margin."
        ),
        "rig": rig,
        "safety": safety_cards.get_card("rig_spotter"),
    }


def add_obstacle(
    workspace: Any,
    name: Any,
    location: Any = "",
    *,
    height_ft: Any = None,
    width_ft: Any = None,
    weight_lb: Any = None,
    source: Any = "",
    checked_on: Any = "",
    notes: Any = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    label = common.clean_text(name, 100, "obstacle name", required=True)
    where = common.clean_text(location, 160, "location", required=True)
    origin = common.clean_text(source, 100, "source", required=True)
    when = common.parse_date(checked_on, "checked on") if checked_on not in (None, "") else common.today(now)
    if when > common.today(now):
        raise RigError("checked-on date cannot be in the future")
    obstacle = {
        "id": "",
        "name": label,
        "location": where,
        "height_ft": _optional_limit(height_ft, "height limit in feet", high=100.0),
        "width_ft": _optional_limit(width_ft, "width limit in feet", high=100.0),
        "weight_lb": _optional_limit(weight_lb, "weight limit in pounds", high=500000.0),
        "source": origin,
        "checked_on": when.isoformat(),
        "notes": common.clean_text(notes, 300, "notes"),
        "added_at": common.now_iso(now),
    }
    if obstacle["height_ft"] is None and obstacle["width_ft"] is None and obstacle["weight_lb"] is None:
        raise RigError("record at least one posted limit: height, width, or weight")
    state = _state(workspace)
    obstacle["id"] = f"obstacle-{int(state.get('next_obstacle', 1))}"
    state["next_obstacle"] = int(state.get("next_obstacle", 1)) + 1
    state.setdefault("obstacles", []).append(obstacle)
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Saved clearance record {obstacle['id']}: {label} ({where}) from {origin}.",
        "obstacle": obstacle,
        "safety": safety_cards.get_card("rig_spotter"),
    }


def _fmt_limit(row: Dict[str, Any]) -> str:
    parts = []
    if row.get("height_ft") is not None:
        parts.append(f"height {row['height_ft']} ft")
    if row.get("width_ft") is not None:
        parts.append(f"width {row['width_ft']} ft")
    if row.get("weight_lb") is not None:
        parts.append(f"weight {row['weight_lb']:.0f} lb")
    return ", ".join(parts)


def check(workspace: Any, *, route: str = ""):
    state = _state(workspace)
    rig = state.get("rig") if isinstance(state.get("rig"), dict) else {}
    for field in ("height_ft", "width_ft", "weight_lb"):
        if common.stored_number(rig.get(field)) is None:
            raise RigError("set the rig profile first: offgrid rig-clearance rig --height-ft H --width-ft W --weight-lb L")
    height = float(rig["height_ft"])
    width = float(rig["width_ft"])
    weight = float(rig["weight_lb"])
    margin_in = common.stored_number(rig.get("margin_in"))
    margin_ft = (margin_in if margin_in is not None else 6.0) / 12.0
    obstacles = [row for row in (state.get("obstacles") if isinstance(state.get("obstacles"), list) else []) if isinstance(row, dict)]
    route_filter = str(route or "").strip().lower()
    if route_filter:
        obstacles = [
            row for row in obstacles
            if route_filter in str(row.get("name", "")).lower() or route_filter in str(row.get("location", "")).lower()
        ]
        if not obstacles:
            raise RigError(f"no recorded obstacle matches route {route!r}")
    if not obstacles:
        raise RigError("no route obstacles recorded yet. Add one with: offgrid rig-clearance add NAME LOCATION --height-ft H --source SIGN")

    stop: List[str] = []
    cautions: List[str] = []
    rows: List[Dict[str, Any]] = []
    for row in obstacles:
        name = f"{row.get('name', 'Obstacle')} ({row.get('location', '')})"
        limit_h = common.stored_number(row.get("height_ft"))
        limit_w = common.stored_number(row.get("width_ft"))
        limit_lb = common.stored_number(row.get("weight_lb"))
        row_stop: List[str] = []
        row_caution: List[str] = []
        if limit_h is None and limit_w is None and limit_lb is None:
            row_caution.append("No usable limit is recorded. Measure or check the sign in person.")
        if limit_h is not None:
            if height + margin_ft > limit_h:
                row_stop.append(f"Rig height {height} ft plus {margin_in:.0f} in margin exceeds the {limit_h} ft height limit.")
        if limit_w is not None:
            if width + margin_ft > limit_w:
                row_stop.append(f"Rig width {width} ft plus {margin_in:.0f} in margin exceeds the {limit_w} ft width limit.")
        if limit_lb is not None:
            if weight > limit_lb:
                row_stop.append(f"Rig weight {weight:.0f} lb exceeds the {limit_lb:.0f} lb weight limit.")
        if limit_h is None:
            row_caution.append("Height limit was not recorded. Verify the sign or measure before travel.")
        if limit_w is None:
            row_caution.append("Width limit was not recorded. Verify the sign or measure before travel.")
        if limit_lb is None:
            row_caution.append("Weight limit was not recorded. Verify the bridge or road posting.")
        status = "STOP" if row_stop else ("CAUTION" if row_caution else "CLEAR")
        if row_stop:
            stop.append(f"{name}: " + " ".join(row_stop))
        if row_caution:
            cautions.append(f"{name}: " + " ".join(row_caution))
        rows.append(
            {
                "id": row.get("id", ""),
                "name": row.get("name", ""),
                "location": row.get("location", ""),
                "limits": _fmt_limit(row),
                "source": row.get("source", ""),
                "checked_on": row.get("checked_on", ""),
                "status": status,
                "reasons": row_stop + row_caution,
            }
        )
    verdict = "STOP" if stop else ("CAUTION" if cautions else "CLEAR")
    headlines = {
        "CLEAR": "Recorded limits clear your rig with the margin you set. Signs and measurements can be wrong: slow down and look.",
        "CAUTION": "Some limits are missing or unverified. Slow down, get out and look, or ask a spotter before you commit.",
        "STOP": "STOP: your recorded rig size exceeds a recorded limit. Do not drive through; turn around or find another route.",
    }
    card = safety_cards.get_card("rig_spotter")
    return {
        "schema": SCHEMA,
        "verdict": verdict,
        "headline": headlines[verdict],
        "rig": {"height_ft": height, "width_ft": width, "weight_lb": weight, "margin_in": margin_in if margin_in is not None else 6.0},
        "margin_ft": round(margin_ft, 3),
        "route_filter": route,
        "checks": rows,
        "stop_reasons": stop,
        "cautions": cautions,
        "safety": card,
        "sources": list(card["sources"]),
        "note": "Uses only your recorded notes, not a sensor, GPS, or live road data. Get out and look or use a spotter when unsure. Controls no vehicle. Check posted signs and local rules.",
    }


def status(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    rig = state.get("rig") if isinstance(state.get("rig"), dict) else {}
    obstacles = [dict(row) for row in (state.get("obstacles") if isinstance(state.get("obstacles"), list) else []) if isinstance(row, dict)]
    card = safety_cards.get_card("rig_spotter")
    return {
        "schema": SCHEMA,
        "rig": rig,
        "rig_set": all(common.stored_number(rig.get(field)) is not None for field in ("height_ft", "width_ft", "weight_lb")),
        "obstacle_count": len(obstacles),
        "obstacles": obstacles,
        "safety": card,
        "sources": list(card["sources"]),
        "note": "Local route records only. No network, no map data, and no automatic deletion.",
    }


def format_check(report: Dict[str, Any]) -> List[str]:
    rig = report["rig"]
    lines = [
        f"Rig Clearance Scout: {report['verdict']}",
        "  " + report["headline"],
        f"  Rig: {rig['height_ft']} ft tall, {rig['width_ft']} ft wide, {rig['weight_lb']:.0f} lb; margin {rig['margin_in']:.0f} in",
    ]
    for row in report["checks"]:
        lines.append(f"  - [{row['status']}] {row['name']} ({row['location']}) - {row['limits'] or 'no limits recorded'} via {row['source']} checked {row['checked_on']}")
        for reason in row["reasons"]:
            lines.append(f"      {reason}")
    if report["stop_reasons"]:
        lines.append("Stop and fix:")
        lines.extend("  - " + item for item in report["stop_reasons"])
    if report["cautions"]:
        lines.append("Review:")
        lines.extend("  - " + item for item in report["cautions"])
    lines.extend(safety_cards.format_card(report["safety"]))
    lines.append("Note: " + report["note"])
    return lines


def format_status(report: Dict[str, Any]) -> List[str]:
    lines = [f"Rig Clearance Scout: {report['obstacle_count']} route record(s)"]
    rig = report["rig"]
    if report["rig_set"]:
        lines.append(f"  Rig: {rig.get('height_ft')} ft tall, {rig.get('width_ft')} ft wide, {rig.get('weight_lb')} lb, margin {rig.get('margin_in')} in")
    else:
        lines.append("  Rig profile: not set")
    for row in report["obstacles"]:
        lines.append(f"  - {row.get('id')} {row.get('name')} ({row.get('location')}): {_fmt_limit(row)} via {row.get('source')} on {row.get('checked_on')}")
    lines.extend(safety_cards.format_card(report["safety"]))
    lines.append("Note: " + report["note"])
    return lines
