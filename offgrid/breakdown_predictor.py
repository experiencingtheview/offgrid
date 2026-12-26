"""Predict the Breakdown: rule-based equipment risk from your local records.

This tool reads only the equipment details and service, repair, symptom, and
runtime records you enter. It does not read sensors, call the network, control
hardware, or certify equipment. The score is a plain warning aid, not a
certified prediction. Follow the maker's manual and use a qualified technician.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from . import safety_cards, wow_common as common

FILENAME = "breakdown.json"
KINDS = ("generator", "battery", "pump", "vehicle", "appliance", "other")
EVENT_KINDS = ("service", "repair", "symptom", "runtime")
SEVERITIES = ("low", "medium", "high")


PredictError = common.WowError


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"equipment": {}})


def _equipment(state: Dict[str, Any], name: str) -> Dict[str, Any]:
    key = common.slug(name, "equipment name")
    item = (state.get("equipment") or {}).get(key)
    if not item:
        raise PredictError(f"no equipment named {name!r}. Add it first: offgrid predict-breakdown add-equipment \"NAME\" --installed-on YYYY-MM-DD")
    return item


def add_equipment(
    workspace: Any,
    name: str,
    *,
    kind: str = "other",
    installed_on: Any = None,
    expected_life_years: Any = 10,
    service_interval_days: Any = 180,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    clean_name = common.clean_text(name, 80, "equipment name", required=True)
    key = common.slug(clean_name, "equipment name")
    clean_kind = str(kind or "other").strip().lower()
    if clean_kind not in KINDS:
        raise PredictError(f"kind must be one of: {', '.join(KINDS)}")
    today = common.today(now)
    installed = common.parse_date(installed_on, "installed on") if installed_on not in (None, "") else today
    if installed > today:
        raise PredictError("installed on date cannot be in the future")
    life = common.as_number(expected_life_years, "expected life years", low=1.0, high=50.0)
    interval = common.as_number(service_interval_days, "service interval days", low=7.0, high=730.0)
    state = _state(workspace)
    items = state.setdefault("equipment", {})
    if key in items:
        raise PredictError(f"equipment {clean_name!r} already exists. Use record to add events.")
    item = {
        "name": clean_name,
        "kind": clean_kind,
        "installed_on": installed.isoformat(),
        "expected_life_years": round(life, 1),
        "service_interval_days": int(interval),
        "events": [],
        "predictions": [],
    }
    items[key] = item
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Saved equipment {clean_name} ({clean_kind}). Add service, repair, symptom, or runtime records, then run predict.",
        "equipment": {k: item[k] for k in ("name", "kind", "installed_on", "expected_life_years", "service_interval_days")},
        "note": "OffGrid does not read sensors or control this equipment. Records stay local.",
    }


def record_event(
    workspace: Any,
    name: str,
    kind: str,
    *,
    at: Any = None,
    runtime_hours: Any = None,
    severity: str = "",
    note: str = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    state = _state(workspace)
    item = _equipment(state, name)
    clean_kind = str(kind or "").strip().lower()
    if clean_kind not in EVENT_KINDS:
        raise PredictError(f"event kind must be one of: {', '.join(EVENT_KINDS)}")
    today = common.today(now)
    when = common.parse_date(at, "event date") if at not in (None, "") else today
    if when > today:
        raise PredictError("event date cannot be in the future")
    installed = common.parse_date(item["installed_on"], "installed on")
    if when < installed:
        raise PredictError("event date cannot be before the equipment install date")
    clean_note = common.clean_text(note, 500, "note")
    hours = None
    clean_severity = ""
    if clean_kind == "runtime":
        hours = common.as_number(runtime_hours, "runtime hours", low=0.0, high=1000000.0, allow_zero=False) if runtime_hours is not None else None
        if hours is None:
            raise PredictError("runtime events need --runtime-hours")
    elif clean_kind == "symptom":
        clean_severity = str(severity or "medium").strip().lower()
        if clean_severity not in SEVERITIES:
            raise PredictError(f"symptom severity must be one of: {', '.join(SEVERITIES)}")
    elif runtime_hours not in (None, ""):
        raise PredictError("runtime hours are only used with the runtime event kind")
    events = item.setdefault("events", [])
    event = {
        "id": f"event-{len(events) + 1}",
        "kind": clean_kind,
        "at": when.isoformat(),
        "note": clean_note,
        "runtime_hours": round(hours, 1) if hours is not None else None,
        "severity": clean_severity,
        "recorded_at": common.now_iso(now),
    }
    events.append(event)
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Recorded {clean_kind} for {item['name']} on {event['at']}.",
        "event": event,
        "event_count": len(events),
        "note": "Records stay local. OffGrid does not test the equipment.",
    }


def _prediction(item: Dict[str, Any], now_date: date) -> Dict[str, Any]:
    installed = common.parse_date(item["installed_on"])
    age_days = max(0, (now_date - installed).days)
    life_days = float(item["expected_life_years"]) * 365.25
    interval = int(item["service_interval_days"])
    events = item.get("events") or []
    services = sorted(event["at"] for event in events if event["kind"] == "service")
    repairs = [event for event in events if event["kind"] == "repair"]
    symptoms = [event for event in events if event["kind"] == "symptom"]
    runtime_hours = sum(float(event.get("runtime_hours") or 0.0) for event in events if event["kind"] == "runtime")

    factors: List[Dict[str, Any]] = []
    age_ratio = age_days / life_days
    age_points = min(40.0, age_ratio * 40.0)
    factors.append(
        {
            "name": "age",
            "points": round(age_points, 1),
            "detail": f"{age_days} days old of an expected {item['expected_life_years']} years ({round(age_ratio * 100)}% of expected life).",
        }
    )

    service_points = 0.0
    if services:
        last_service = common.parse_date(services[-1])
        since = (now_date - last_service).days
        overdue = since - interval
        if overdue > 0:
            service_points = min(30.0, 10.0 + (overdue / interval) * 20.0)
        service_detail = f"Last service was {since} days ago; your interval is {interval} days."
    else:
        overdue = age_days - interval
        if overdue > 0:
            service_points = min(20.0, 5.0 + (overdue / interval) * 10.0)
        service_detail = "No service record yet; a known service history is missing."
    factors.append({"name": "service", "points": round(service_points, 1), "detail": service_detail})

    repair_points = min(15.0, len(repairs) * 5.0)
    factors.append({"name": "repairs", "points": round(repair_points, 1), "detail": f"{len(repairs)} repair record(s) saved."})

    symptom_points = 0.0
    recent_window = now_date - timedelta(days=90)
    recent = [event for event in symptoms if common.parse_date(event["at"]) >= recent_window]
    weights = {"low": 3.0, "medium": 7.0, "high": 12.0}
    for event in recent:
        symptom_points += weights.get(event.get("severity") or "medium", 7.0)
    symptom_points = min(20.0, symptom_points)
    factors.append(
        {
            "name": "symptoms",
            "points": round(symptom_points, 1),
            "detail": f"{len(recent)} symptom record(s) in the last 90 days.",
        }
    )

    runtime_points = min(10.0, runtime_hours / 100.0)
    if runtime_hours:
        factors.append(
            {"name": "runtime", "points": round(runtime_points, 1), "detail": f"{round(runtime_hours, 1)} runtime hours recorded."}
        )

    score = round(min(100.0, age_points + service_points + repair_points + symptom_points + runtime_points), 1)
    if score >= 60.0:
        level = "HIGH"
        window = "within 30 days"
        actions = [
            "Plan a qualified service or inspection now.",
            "Stop using the equipment if you see smoke, sparks, leaks, heat, smell, or unusual noise, and follow its safety card.",
            "Keep a backup plan for the job this equipment does.",
        ]
    elif score >= 30.0:
        level = "MEDIUM"
        window = "within 90 days"
        actions = [
            "Schedule service or a careful inspection soon.",
            "Check the maker's service manual and record what you find.",
            "Watch for new symptoms and record them here.",
        ]
    else:
        level = "LOW"
        window = "no early failure signal in your records"
        actions = [
            "Keep to the maker's service schedule.",
            "Record service, repairs, symptoms, and runtime hours so the estimate stays useful.",
        ]
    return {
        "level": level,
        "score": score,
        "max_score": 100.0,
        "estimated_window": window,
        "factors": factors,
        "actions": actions,
        "as_of": now_date.isoformat(),
        "records_used": len(events),
        "rule_based_estimate": True,
        "certified_prediction": False,
    }


def predict(workspace: Any, name: str, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    item = _equipment(state, name)
    now_date = common.today(now)
    result = _prediction(item, now_date)
    rows = item.setdefault("predictions", [])
    record = {
        "id": f"prediction-{len(rows) + 1}",
        "at": common.now_iso(now),
        "level": result["level"],
        "score": result["score"],
    }
    rows.append(record)
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"{item['name']}: {result['level']} risk ({result['score']}/100). Rule-based estimate from your local records: {result['estimated_window']}.",
        "equipment": item["name"],
        "kind": item["kind"],
        "installed_on": item["installed_on"],
        "prediction": result,
        "prediction_id": record["id"],
        "note": "This is a rule-based estimate from the records you entered. It does not read sensors, control hardware, or certify equipment. Follow the maker's manual and use a qualified technician for repairs, fuel, or electrical work.",
        "safety": [safety_cards.get_card("machinery"), safety_cards.get_card("electrical")],
    }


def status(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    items = state.get("equipment") or {}
    rows = []
    for key in sorted(items):
        item = items[key]
        latest = (item.get("predictions") or [None])[-1]
        rows.append(
            {
                "name": item["name"],
                "kind": item["kind"],
                "installed_on": item["installed_on"],
                "events": len(item.get("events") or []),
                "last_level": latest["level"] if latest else None,
                "last_score": latest["score"] if latest else None,
            }
        )
    count = len(rows)
    message = (
        "No equipment saved yet. Run: offgrid predict-breakdown add-equipment \"Generator\" --kind generator --installed-on 2024-01-01"
        if not rows
        else f"{count} equipment item{'s' if count != 1 else ''} saved. Run predict on an item to update its risk estimate."
    )
    return {
        "configured": bool(rows),
        "count": count,
        "equipment": rows,
        "message": message,
        "note": "Local records only. OffGrid does not read sensors, control equipment, or certify a failure date.",
        "safety": [safety_cards.get_card("machinery"), safety_cards.get_card("electrical")],
    }


def format_prediction(result: Dict[str, Any]) -> List[str]:
    prediction = result["prediction"]
    lines = [
        result["message"],
        f"Risk: {prediction['level']} ({prediction['score']}/100). Estimate from your records: {prediction['estimated_window']}.",
        "Factors:",
    ]
    for factor in prediction["factors"]:
        lines.append(f"  - {factor['name']}: +{factor['points']} points - {factor['detail']}")
    lines.append("Do this:")
    for action in prediction["actions"]:
        lines.append("  - " + action)
    lines.append(result["note"])
    for card in result.get("safety") or []:
        lines.extend(safety_cards.format_card(card))
    return lines
