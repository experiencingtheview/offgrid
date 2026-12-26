"""River & Arroyo Watch: local flash-flood trend warning from your readings.

You enter water-level readings from a fixed local mark or safe sensor. The
module computes rise rate, compares it with limits you set, and records a
local alert when the level is warning or danger. It does not fetch weather or
official warnings and never pretends to be an official flood warning. If the
latest reading is stale, the state is unknown, not safe.

It links to the existing flood safety card and evacuation-drill module.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional

from . import alert_routing, evac_drills, round10_common as common, safety_cards

FILENAME = "river_watch.json"
MAX_READING_AGE_MINUTES = 120
LEVEL_ORDER = {"normal": 0, "watch": 1, "warning": 2, "danger": 3}


class RiverWatchError(common.Round10Error):
    pass


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"config": None, "readings": [], "next_reading": 1, "last_alert_id": "", "last_alert_level": "", "last_alert_reading_id": ""})


def _card() -> Dict[str, Any]:
    return safety_cards.get_card("flood")


def configure(
    workspace: Any,
    location_name: str,
    reference_label: str,
    *,
    bankfull_cm: Any,
    danger_cm: Any,
    rise_watch_cm_per_hour: Any = 5,
    rise_danger_cm_per_hour: Any = 15,
    rain_warning_mm: Any = 25,
) -> Dict[str, Any]:
    name = common.clean_text(location_name, 80, "location name", required=True)
    reference = common.clean_text(reference_label, 80, "reference label", required=True)
    bank = common.as_number(bankfull_cm, "bank-full level", low=0.0, high=10000.0)
    danger = common.as_number(danger_cm, "danger level", low=0.0, high=10000.0)
    rise_watch = common.as_number(rise_watch_cm_per_hour, "watch rise rate", low=0.1, high=1000.0)
    rise_danger = common.as_number(rise_danger_cm_per_hour, "danger rise rate", low=0.1, high=1000.0)
    rain_warn = common.as_number(rain_warning_mm, "rain warning", low=0.1, high=2000.0)
    if danger <= bank:
        raise RiverWatchError("danger level must be higher than the bank-full level")
    if rise_danger <= rise_watch:
        raise RiverWatchError("danger rise rate must be higher than the watch rise rate")
    state = _state(workspace)
    config = {
        "location_name": name,
        "reference_label": reference,
        "bankfull_cm": round(bank, 1),
        "danger_cm": round(danger, 1),
        "rise_watch_cm_per_hour": round(rise_watch, 1),
        "rise_danger_cm_per_hour": round(rise_danger, 1),
        "rain_warning_mm": round(rain_warn, 1),
        "max_age_minutes": MAX_READING_AGE_MINUTES,
        "updated_at": common.now_iso(),
        "note": "Your marks and limits are local choices, not official flood stages.",
    }
    state["config"] = config
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"River watch saved for {name}: bank-full {bank:g} cm, danger {danger:g} cm, watch rise {rise_watch:g} cm/h. This is local only, not an official warning.",
        "config": config,
        "safety": _card(),
    }


def record(
    workspace: Any,
    water_cm: Any,
    *,
    observed_at: Any = None,
    rain_mm: Any = None,
    notes: str = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    state = _state(workspace)
    config = state.get("config")
    if not config:
        raise RiverWatchError("configure the river watch first: offgrid river-watch configure \"Creek\" \"Bridge mark\" --bankfull-cm 80 --danger-cm 120")
    water = common.as_number(water_cm, "water level", low=0.0, high=10000.0)
    rain = None
    if rain_mm not in (None, ""):
        rain = common.as_number(rain_mm, "rain", low=0.0, high=2000.0)
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    moment = common.parse_datetime(observed_at, "observed at") if observed_at not in (None, "") else current
    if moment > current + timedelta(minutes=10):
        raise RiverWatchError("observed at cannot be in the future; use your local reading time")
    readings = state.setdefault("readings", [])
    if readings:
        last_at = common.parse_datetime(readings[-1]["observed_at"], "observed at")
        if moment <= last_at:
            raise RiverWatchError("observed at must be later than the previous reading")
    reading_id = f"reading-{int(state.get('next_reading', 1))}"
    state["next_reading"] = int(state.get("next_reading", 1)) + 1
    row = {
        "id": reading_id,
        "water_cm": round(water, 1),
        "rain_mm": round(rain, 1) if rain is not None else None,
        "observed_at": common.now_iso(moment),
        "recorded_at": common.now_iso(current),
        "notes": common.clean_text(notes, 300, "notes"),
    }
    readings.append(row)
    state["readings"] = readings[-500:]
    common.save_state(workspace, FILENAME, state)
    evaluation = _evaluate(workspace, state, config, now=current)
    return {
        "message": f"{reading_id} saved at {row['observed_at']}: {row['water_cm']:g} cm. Level: {evaluation['level'].upper()}.",
        "reading": row,
        "evaluation": evaluation,
        "safety": _card(),
    }


def _evaluate(workspace: Any, state: Mapping[str, Any], config: Mapping[str, Any], *, now: Optional[datetime] = None) -> Dict[str, Any]:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    readings = list(state.get("readings") or [])
    card = _card()
    base: Dict[str, Any] = {
        "location_name": config["location_name"],
        "reference_label": config["reference_label"],
        "current_time": common.now_iso(current),
        "config": config,
        "reading_count": len(readings),
        "latest": readings[-1] if readings else None,
        "rate_cm_per_hour": None,
        "rate_note": "Need at least two readings to know the rise rate.",
        "stale": False,
        "age_minutes": None,
        "level": "unknown",
        "plain": "No readings yet. This is not a safe reading.",
        "action": "Record a water-level reading, or check the water by eye and follow official local warnings.",
        "alert_recorded": False,
        "alert_id": state.get("last_alert_id") or "",
        "not_official": True,
        "stop_line": card["stop_line"],
        "safety": card,
    }
    if not readings:
        return base
    latest = readings[-1]
    latest_at = common.parse_datetime(latest["observed_at"], "observed at")
    age_minutes = max(0.0, (current - latest_at).total_seconds() / 60.0)
    base["age_minutes"] = round(age_minutes, 1)
    if age_minutes > MAX_READING_AGE_MINUTES:
        base.update(
            {
                "stale": True,
                "plain": f"The latest reading is {int(age_minutes)} minutes old, so the water level is unknown. Do not assume it is safe.",
                "action": "Check the water by eye from a safe place and follow official local warnings. Record a new reading when it is safe.",
                "next_check": "Record a new reading and watch the rise rate.",
            }
        )
        return base
    rate = None
    if len(readings) >= 2:
        prev = readings[-2]
        prev_at = common.parse_datetime(prev["observed_at"], "observed at")
        hours = (latest_at - prev_at).total_seconds() / 3600.0
        if hours > 0:
            rate = (float(latest["water_cm"]) - float(prev["water_cm"])) / hours
            base["rate_cm_per_hour"] = round(rate, 2)
            base["rate_note"] = "Rise rate uses the two newest readings."
    water = float(latest["water_cm"])
    rain = float(latest["rain_mm"]) if latest.get("rain_mm") is not None else 0.0
    reasons: List[str] = []
    level = "normal"
    if water >= float(config["danger_cm"]):
        level = "danger"
        reasons.append(f"water is at or above the danger mark ({config['danger_cm']:g} cm)")
    if rate is not None and rate >= float(config["rise_danger_cm_per_hour"]):
        level = "danger"
        reasons.append(f"water is rising at {rate:.1f} cm/h, at or above the danger rate ({config['rise_danger_cm_per_hour']:g} cm/h)")
    if water >= float(config["bankfull_cm"]):
        if LEVEL_ORDER[level] < LEVEL_ORDER["warning"]:
            level = "warning"
        reasons.append(f"water is at or above the bank-full mark ({config['bankfull_cm']:g} cm)")
    if rate is not None and rate >= float(config["rise_watch_cm_per_hour"]):
        if LEVEL_ORDER[level] < LEVEL_ORDER["warning"]:
            level = "warning"
        reasons.append(f"water is rising at {rate:.1f} cm/h, at or above the watch rate ({config['rise_watch_cm_per_hour']:g} cm/h)")
    if rain >= float(config["rain_warning_mm"]):
        if LEVEL_ORDER[level] < LEVEL_ORDER["warning"]:
            level = "warning"
        reasons.append(f"rain is {rain:g} mm, at or above the rain watch limit ({config['rain_warning_mm']:g} mm)")
    if level == "normal" and (
        (rate is not None and rate >= float(config["rise_watch_cm_per_hour"]) * 0.5)
        or water >= float(config["bankfull_cm"]) * 0.8
    ):
        level = "watch"
        reasons.append("water is high or rising toward the watch limits")
    base["level"] = level
    base["reasons"] = reasons
    if rate is None:
        base["rate_note"] = "Only one recent reading, so the rise rate is unknown. Record a second reading."
    if level == "normal":
        base["plain"] = "The water reading is below your warning limits."
        base["action"] = "Keep checking the water, rain, and official warnings. Stay clear of fast-moving water."
    elif level == "watch":
        base["plain"] = "The water is getting higher or rising toward your limits."
        base["action"] = "Check the water often by eye from a safe place. Be ready to move to higher ground. Follow official warnings."
    elif level == "warning":
        base["plain"] = "Flash-flood warning level from your reading: the water is high or rising fast."
        base["action"] = "Be ready to leave now. Move people, pets, and vehicles to higher ground. Do not walk or drive through moving water. Follow official warnings and be ready to evacuate."
    else:
        base["plain"] = "DANGER: the water is at or above your danger mark, or rising at the danger rate."
        base["action"] = "Move to higher ground NOW. Do not walk or drive through moving water. Call your local emergency number if you are in danger. Do not wait for an official warning."
    # Link to existing evacuation drills.
    try:
        drills = evac_drills.status(workspace, now=current)
        flood = next((row for row in drills.get("drills") or [] if row.get("kind") == "flood"), None)
        base["flood_drill_due"] = bool(flood and flood.get("due"))
        if base["flood_drill_due"]:
            base["evacuation_note"] = "Your flood evacuation drill is due. Run: offgrid evac-drills script flood"
    except Exception as exc:
        base["flood_drill_due"] = None
        base["evacuation_note"] = f"Could not read evacuation drill status: {exc}"
    return base


def watch(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    config = state.get("config")
    if not config:
        raise RiverWatchError("configure the river watch first: offgrid river-watch configure \"Creek\" \"Bridge mark\" --bankfull-cm 80 --danger-cm 120")
    report = _evaluate(workspace, state, config, now=now)
    level = report["level"]
    latest = report.get("latest") or {}
    if level in ("warning", "danger") and latest:
        same = state.get("last_alert_reading_id") == latest.get("id") and state.get("last_alert_level") == level
        if not same:
            severity = "critical" if level == "danger" else "warning"
            title = "River watch DANGER: move to higher ground now" if level == "danger" else "River watch warning: water high or rising fast"
            alert_id = f"river-watch-{latest.get('id', 'reading')}-{level}"
            result = alert_routing.record_alert(
                workspace,
                {"id": alert_id, "key": "river_watch_flood", "title": title, "severity": severity},
                now=now or datetime.now(timezone.utc),
            )
            state["last_alert_id"] = result["id"]
            state["last_alert_level"] = level
            state["last_alert_reading_id"] = latest.get("id")
            common.save_state(workspace, FILENAME, state)
            report["alert_recorded"] = True
            report["alert_id"] = result["id"]
            report["alert_route"] = "Local in-app alert recorded. OffGrid sends no message by itself."
        else:
            report["alert_recorded"] = False
            report["alert_id"] = state.get("last_alert_id") or ""
            report["alert_note"] = "The local alert was already recorded for this reading and level."
    report["message"] = f"{config['location_name']}: {level.upper()} - {report['plain']}"
    report["official_warning_note"] = "This is a local watch from your readings. It is not an official flood warning. Follow official emergency alerts and local officials."
    report["safety"] = _card()
    return report


def status(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    if not state.get("config"):
        return {
            "configured": False,
            "message": "No river watch configured yet. Run: offgrid river-watch configure \"Creek\" \"Bridge mark\" --bankfull-cm 80 --danger-cm 120",
            "readings": [],
            "note": "Local watch only. Not an official flood warning.",
        }
    report = _evaluate(workspace, state, state["config"], now=now)
    report.update(
        {
            "configured": True,
            "readings_count": len(state.get("readings") or []),
            "last_alert_id": state.get("last_alert_id") or "",
            "official_warning_note": "This is a local watch from your readings. It is not an official flood warning. Follow official emergency alerts and local officials.",
            "safety": _card(),
            "message": f"{state['config']['location_name']}: {report['level'].upper()}",
        }
    )
    return report


def history(workspace: Any) -> List[Dict[str, Any]]:
    return list(_state(workspace).get("readings") or [])


def format_report(report: Mapping[str, Any]) -> List[str]:
    lines = [
        "River & Arroyo Watch (local only, not an official flood warning)",
        f"Location: {report.get('location_name', 'not configured')}  |  Level: {str(report.get('level', 'unknown')).upper()}",
    ]
    latest = report.get("latest")
    if latest:
        lines.append(
            f"Latest reading: {latest['water_cm']:g} cm at {latest['observed_at']}"
            + (f", rain {latest['rain_mm']:g} mm" if latest.get("rain_mm") is not None else "")
            + (f" ({latest['notes']})" if latest.get("notes") else "")
        )
    if report.get("rate_cm_per_hour") is not None:
        lines.append(f"Rise rate: {report['rate_cm_per_hour']:g} cm/h ({report['rate_note']})")
    else:
        lines.append(report.get("rate_note") or "Rise rate: unknown")
    lines.append("Plain status: " + str(report.get("plain") or ""))
    lines.append("Action: " + str(report.get("action") or ""))
    if report.get("reasons"):
        lines.append("Triggers: " + "; ".join(report["reasons"]))
    if report.get("alert_id"):
        lines.append("Local alert: " + str(report["alert_id"]))
    if report.get("evacuation_note"):
        lines.append("Evacuation drill: " + str(report["evacuation_note"]))
    lines.append("Note: " + str(report.get("official_warning_note") or "Local watch only. Not an official flood warning."))
    lines.append(str(report.get("stop_line") or _card()["stop_line"]))
    for line in safety_cards.format_card(report.get("safety") or _card()):
        lines.append(line)
    return lines
