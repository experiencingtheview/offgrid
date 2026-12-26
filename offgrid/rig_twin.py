"""Rig Health Twin: parts, age, service history, source, and predicted wear.

Predictions are planning estimates from user-entered dates and expected life.
They are not a measurement of part condition. Scavenged and unknown parts get
a labelled shorter planning life, so they show up earlier for inspection.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Mapping, Optional

from . import safety_cards
from .round6_common import (
    Round6Error,
    as_number,
    clean_text,
    load_state,
    now_iso,
    parse_date,
    save_state,
    slug,
    today,
)

STATE_FILE = "rig_twin.json"
SCHEMA = "offgrid.rig-twin/1"

SOURCES = {
    "new": {"label": "new", "life_multiplier": 1.0},
    "refurbished": {"label": "refurbished", "life_multiplier": 0.85},
    "scavenged": {"label": "scavenged", "life_multiplier": 0.70},
    "unknown": {"label": "unknown history", "life_multiplier": 0.65},
}
DAYS_PER_MONTH = 30.4375


def _empty_state() -> Dict[str, Any]:
    return {"schema": SCHEMA, "rig_name": "", "parts": {}, "updated_at": now_iso()}


def _load(workspace: Any) -> Dict[str, Any]:
    data = load_state(workspace, STATE_FILE, _empty_state)
    parts = data.get("parts") if isinstance(data.get("parts"), dict) else {}
    return {"schema": SCHEMA, "rig_name": str(data.get("rig_name") or ""), "parts": parts, "updated_at": data.get("updated_at", "")}


def _save(workspace: Any, data: Mapping[str, Any]) -> None:
    save_state(workspace, STATE_FILE, {**data, "schema": SCHEMA, "updated_at": now_iso()})


def add_part(
    workspace: Any,
    system: Any,
    name: Any,
    *,
    source: Any,
    installed_on: Any,
    expected_life_months: Any,
    service_interval_months: Any = 12,
    note: Any = "",
    now: Optional[date] = None,
) -> Dict[str, Any]:
    system_name = clean_text(system, 60, "system", required=True)
    part_name = clean_text(name, 80, "part name", required=True)
    source_key = str(source or "").strip().lower()
    if source_key not in SOURCES:
        raise Round6Error("source must be one of: " + ", ".join(SOURCES))
    installed = parse_date(installed_on, "installed on")
    today_date = now or today()
    if installed > today_date:
        raise Round6Error("installed on cannot be in the future")
    life = as_number(expected_life_months, "expected life months", low=1, high=600)
    interval = as_number(service_interval_months, "service interval months", low=0, high=240)
    data = _load(workspace)
    part_id = slug(f"{system_name}-{part_name}", "part id")
    base_id, counter = part_id, 2
    while part_id in data["parts"]:
        part_id = f"{base_id}-{counter}"
        counter += 1
    record = {
        "id": part_id,
        "system": system_name,
        "name": part_name,
        "source": source_key,
        "source_label": SOURCES[source_key]["label"],
        "installed_on": installed.isoformat(),
        "expected_life_months": life,
        "service_interval_months": interval,
        "note": clean_text(note, 240, "note"),
        "service_history": [],
        "added_at": now_iso(),
    }
    data["parts"][part_id] = record
    _save(workspace, data)
    return record


def record_service(
    workspace: Any,
    part_id: Any,
    *,
    date: Any = None,
    kind: Any = "service",
    note: Any = "",
    now: Optional[date] = None,
) -> Dict[str, Any]:
    key = str(part_id or "").strip()
    data = _load(workspace)
    part = data["parts"].get(key)
    if not isinstance(part, dict):
        raise Round6Error(f"no part matches {key!r}. Run offgrid rig-twin status to see part ids.")
    done_on = parse_date(date, "service date") if date else (now or today())
    entry = {
        "date": done_on.isoformat(),
        "kind": clean_text(kind, 40, "service kind") or "service",
        "note": clean_text(note, 240, "note"),
        "recorded_at": now_iso(),
    }
    part.setdefault("service_history", []).append(entry)
    part["service_history"].sort(key=lambda item: item["date"])
    _save(workspace, data)
    return {"part_id": key, "service": entry, "service_count": len(part["service_history"])}


def _add_months(start: date, months: float) -> date:
    days = int(round(months * DAYS_PER_MONTH))
    try:
        return date.fromordinal(start.toordinal() + days)
    except (OverflowError, ValueError):
        return date.max


def _predict(part: Mapping[str, Any], today_date: date) -> Dict[str, Any]:
    installed = date.fromisoformat(part["installed_on"])
    age_days = max(0, (today_date - installed).days)
    age_months = age_days / DAYS_PER_MONTH
    multiplier = SOURCES[part["source"]]["life_multiplier"]
    expected = float(part["expected_life_months"])
    effective = expected * multiplier
    remaining = effective - age_months
    predicted_end = _add_months(installed, effective)
    window_days = max(15, int(effective * DAYS_PER_MONTH * 0.15))
    window_start = date.fromordinal(max(installed.toordinal(), predicted_end.toordinal() - window_days))
    window_end = date.fromordinal(min(date.max.toordinal(), predicted_end.toordinal() + window_days))
    history = [item for item in part.get("service_history") or [] if isinstance(item, Mapping)]
    last_service = date.fromisoformat(history[-1]["date"]) if history else installed
    interval = float(part.get("service_interval_months") or 0)
    service_due = _add_months(last_service, interval) if interval > 0 else None
    overdue_days = (today_date - service_due).days if service_due else 0
    service_soon_days = (service_due - today_date).days if service_due else None
    reasons: List[str] = []
    status = "green"
    if remaining <= 0:
        status = "red"
        reasons.append(f"Part is {abs(round(remaining, 1))} month(s) past its planning life.")
    elif remaining <= 3:
        status = "amber"
        reasons.append(f"About {round(remaining, 1)} month(s) of planning life left.")
    if overdue_days > 30:
        status = "red"
        reasons.append(f"Service is {overdue_days} day(s) over the {int(interval)}-month interval.")
    elif overdue_days > 0 or (service_soon_days is not None and service_soon_days <= 30 and status == "green"):
        if status == "green":
            status = "amber"
        if overdue_days > 0:
            reasons.append(f"Service is {overdue_days} day(s) due.")
        elif service_soon_days is not None:
            reasons.append(f"Service is due within {service_soon_days} day(s).")
    if not reasons:
        reasons.append(f"About {round(remaining, 1)} month(s) of planning life left and service is not due soon.")
    next_step = {
        "green": "Keep to the service interval and check the part at the next trip.",
        "amber": "Plan an inspection or service before the next long trip.",
        "red": "Inspect or replace this part before travel, or ask a qualified technician.",
    }[status]
    return {
        **part,
        "age_months": round(age_months, 1),
        "age_days": age_days,
        "life_multiplier": multiplier,
        "effective_life_months": round(effective, 1),
        "remaining_months": round(remaining, 1),
        "predicted_failure_date": predicted_end.isoformat(),
        "predicted_failure_window": {"start": window_start.isoformat(), "end": window_end.isoformat()},
        "service_due": service_due.isoformat() if service_due else None,
        "service_overdue_days": max(0, overdue_days),
        "status": status,
        "reason": " ".join(reasons),
        "next_step": next_step,
        "service_count": len(history),
        "last_service": last_service.isoformat() if history else None,
        "scavenged": part["source"] == "scavenged",
        "estimate_note": "Planning estimate only; not a measured condition.",
    }


def status(workspace: Any, *, now: Optional[date] = None) -> Dict[str, Any]:
    today_date = now or today()
    data = _load(workspace)
    rows = [_predict(part, today_date) for part in data["parts"].values()]
    rank = {"red": 0, "amber": 1, "green": 2}
    rows.sort(key=lambda item: (rank[item["status"]], item["predicted_failure_date"], item["id"]))
    counts = {"red": 0, "amber": 0, "green": 0}
    for row in rows:
        counts[row["status"]] += 1
    if not rows:
        headline = "No rig parts recorded yet."
    elif counts["red"]:
        headline = f"{counts['red']} part(s) need attention soon."
    elif counts["amber"]:
        headline = f"{counts['amber']} part(s) should be checked soon."
    else:
        headline = "All recorded parts look okay for now."
    source_counts: Dict[str, int] = {}
    for row in rows:
        source_counts[row["source"]] = source_counts.get(row["source"], 0) + 1
    return {
        "schema": SCHEMA,
        "as_of": today_date.isoformat(),
        "rig_name": data.get("rig_name", ""),
        "parts": rows,
        "part_count": len(rows),
        "counts": counts,
        "source_counts": source_counts,
        "headline": headline,
        "assumptions": {
            key: {
                "label": value["label"],
                "life_multiplier": value["life_multiplier"],
                "meaning": "Expected life is multiplied by this for planning.",
            }
            for key, value in SOURCES.items()
        },
        "note": "Predictions use dates and expected life you enter. They are planning estimates, not measurements.",
        "safety": safety_cards.get_card("electrical"),
    }


def format_status(report: Mapping[str, Any]) -> List[str]:
    lines = [f"Rig Health Twin: {report['headline']}"]
    if report.get("rig_name"):
        lines.append(f"  Rig: {report['rig_name']}")
    lines.append(
        f"  Parts: {report['part_count']}  Red: {report['counts']['red']}  Amber: {report['counts']['amber']}  Green: {report['counts']['green']}"
    )
    for row in report["parts"]:
        lines.append(
            f"  [{row['status'].upper()}] {row['system']} / {row['name']} ({row['source_label']}, installed {row['installed_on']})"
        )
        lines.append(f"     Age: {row['age_months']} months. Planning life left: {row['remaining_months']} months.")
        lines.append(
            f"     Predicted failure window: {row['predicted_failure_window']['start']} to {row['predicted_failure_window']['end']} (estimate)."
        )
        lines.append(f"     Service: {row['last_service'] or 'none recorded'}; next due {row['service_due'] or 'not set'}.")
        lines.append(f"     Why: {row['reason']}")
        lines.append(f"     Next step: {row['next_step']}")
    lines.append(f"  {report['note']}")
    lines.extend(safety_cards.format_card(report["safety"]))
    return lines


def set_rig_name(workspace: Any, name: Any) -> Dict[str, Any]:
    data = _load(workspace)
    data["rig_name"] = clean_text(name, 80, "rig name")
    _save(workspace, data)
    return {"ok": True, "rig_name": data["rig_name"]}
