"""Dust Storm Guardian: local dust-storm readiness and trend warning.

You enter visibility, wind, and fine-dust readings from your own safe spot.
The tool compares them with limits you set and gives plain steps for home,
pets, and vehicle. A reading older than 180 minutes is unknown, never safe.
On warning or danger it records one local in-app alert through the existing
alert routing. It does not fetch weather or official warnings, and it is not
an official dust storm warning. Follow official alerts and local officials.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional

from . import alert_routing, round12_common as common, safety_cards

FILENAME = "dust_storm_guardian.json"
MAX_READING_AGE_MINUTES = 180
LEVEL_ORDER = {"normal": 0, "watch": 1, "warning": 2, "danger": 3}


class DustStormError(common.Round12Error):
    pass


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(
        workspace,
        FILENAME,
        lambda: {"config": None, "readings": [], "next_reading": 1, "last_alert": {}},
    )


def _card() -> Dict[str, Any]:
    return safety_cards.get_card("dust_storm")


def configure(
    workspace: Any,
    location_name: str,
    *,
    watch_visibility_miles: Any = 3.0,
    warning_visibility_miles: Any = 1.0,
    danger_visibility_miles: Any = 0.25,
    wind_warning_mph: Any = 55.0,
    sealed_room_ready: bool = False,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    name = common.clean_text(location_name, 80, "location name", required=True)
    watch = common.as_number(watch_visibility_miles, "watch visibility", low=0.05, high=50.0)
    warning = common.as_number(warning_visibility_miles, "warning visibility", low=0.05, high=50.0)
    danger = common.as_number(danger_visibility_miles, "danger visibility", low=0.01, high=50.0)
    wind_warning = common.as_number(wind_warning_mph, "wind warning", low=10.0, high=200.0)
    if not (watch > warning > danger):
        raise DustStormError("visibility limits must satisfy: watch > warning > danger")
    state = _state(workspace)
    config = {
        "location_name": name,
        "watch_visibility_miles": round(watch, 2),
        "warning_visibility_miles": round(warning, 2),
        "danger_visibility_miles": round(danger, 2),
        "wind_warning_mph": round(wind_warning, 1),
        "sealed_room_ready": bool(sealed_room_ready),
        "max_age_minutes": MAX_READING_AGE_MINUTES,
        "updated_at": common.now_iso(now),
        "note": "Your local limits, not official dust storm thresholds.",
    }
    state["config"] = config
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Dust storm watch saved for {name}: watch under {watch:g} mi, warning under {warning:g} mi, danger under {danger:g} mi. Local only, not an official warning.",
        "config": config,
        "safety": _card(),
    }


def record(
    workspace: Any,
    *,
    visibility_miles: Any,
    wind_mph: Any = None,
    pm25: Any = None,
    notes: str = "",
    observed_at: Any = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    state = _state(workspace)
    config = state.get("config")
    if not config:
        raise DustStormError("configure the dust storm watch first: offgrid dust-storm configure \"Home\" --watch-vis 3 --warning-vis 1 --danger-vis 0.25")
    visibility = common.as_number(visibility_miles, "visibility", low=0.0, high=50.0)
    wind = common.as_number(wind_mph, "wind", low=0.0, high=200.0) if wind_mph not in (None, "") else None
    fine = common.as_number(pm25, "PM2.5", low=0.0, high=5000.0) if pm25 not in (None, "") else None
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    moment = common.parse_datetime(observed_at, "observed at") if observed_at not in (None, "") else current
    if moment > current + timedelta(minutes=10):
        raise DustStormError("observed at cannot be in the future")
    readings = state.setdefault("readings", [])
    if readings and moment <= common.parse_datetime(readings[-1]["observed_at"], "observed at"):
        raise DustStormError("observed at must be later than the previous reading")
    reading_id = f"reading-{int(state.get('next_reading', 1))}"
    state["next_reading"] = int(state.get("next_reading", 1)) + 1
    row = {
        "id": reading_id,
        "visibility_miles": round(visibility, 2),
        "wind_mph": round(wind, 1) if wind is not None else None,
        "pm25": round(fine, 1) if fine is not None else None,
        "observed_at": common.now_iso(moment),
        "recorded_at": common.now_iso(current),
        "notes": common.clean_text(notes, 300, "notes"),
    }
    readings.append(row)
    state["readings"] = readings[-500:]
    common.save_state(workspace, FILENAME, state)
    evaluation = _evaluate(state, config, now=current)
    return {
        "message": f"{reading_id} saved: visibility {row['visibility_miles']:g} mi. Level: {evaluation['level'].upper()}.",
        "reading": row,
        "evaluation": evaluation,
        "safety": _card(),
    }


def _guidance(level: str, config: Mapping[str, Any]) -> Dict[str, Any]:
    sealed = "Your sealed-room check is marked ready." if config.get("sealed_room_ready") else "Seal a room now: close windows and doors, block gaps with damp towels, and set cooling to recirculate if safe."
    home = [
        "Go indoors and stay inside. Close doors and windows. Bring pets inside.",
        "Seal the room you use: damp towels at gaps, and run air conditioning or a HEPA cleaner on recirculate if you have one.",
        "Do not dry sweep or burn anything. Use wet cleaning or a HEPA vacuum after the dust settles.",
        "Keep water and any medicines you need close by. Cancel outdoor work and exercise.",
        "If you must go outside, cover your nose and mouth with a NIOSH-approved N95 respirator if you have one that fits. A cloth does not stop fine dust.",
    ]
    vehicle = [
        "Do not drive into blowing dust if you can delay or avoid the trip.",
        "If dust catches you on the road, pull off the pavement as far as you can. Stop, turn off all lights, set the parking brake, and take your foot off the brake so tail lights are not lit.",
        "Stay in the vehicle with your seat belt on. Do not stop on the traveled lane. Wait until visibility clears.",
    ]
    if level == "normal":
        return {
            "plain": "Visibility is above your watch limit.",
            "action": "Keep checking official warnings and the sky. Stay ready to go inside if dust starts.",
            "home_steps": home[:2],
            "vehicle_steps": vehicle[:1],
            "stop_line": _card()["stop_line"],
        }
    if level == "watch":
        return {
            "plain": "Dust is getting closer to your watch limits.",
            "action": "Be ready to go inside now. Move pets and outdoor items in. Delay travel.",
            "home_steps": home[:2],
            "vehicle_steps": vehicle[:1],
            "stop_line": _card()["stop_line"],
        }
    if level == "warning":
        return {
            "plain": "Dust storm warning level from your reading: visibility is low.",
            "action": "Go inside and seal a room. Do not drive. Follow official alerts and local officials.",
            "home_steps": [sealed] + home[1:],
            "vehicle_steps": vehicle,
            "stop_line": _card()["stop_line"],
        }
    return {
        "plain": "DANGER: visibility is near zero or wind is severe.",
        "action": "Stay inside the sealed room. Do not drive or go outside. If you are in a vehicle, pull off the road, turn off all lights, and stay buckled inside. Call your local emergency number for danger to life.",
        "home_steps": [sealed] + home[1:],
        "vehicle_steps": vehicle,
        "stop_line": _card()["stop_line"],
    }


def _evaluate(state: Mapping[str, Any], config: Mapping[str, Any], *, now: Optional[datetime] = None) -> Dict[str, Any]:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    readings = list(state.get("readings") or [])
    card = _card()
    base: Dict[str, Any] = {
        "location_name": config["location_name"],
        "current_time": common.now_iso(current),
        "config": config,
        "reading_count": len(readings),
        "latest": readings[-1] if readings else None,
        "stale": False,
        "age_minutes": None,
        "level": "unknown",
        "plain": "No readings yet. This is unknown, not safe.",
        "action": "Record a safe visibility reading, or stay inside if dust is blowing, and follow official local warnings.",
        "alert_recorded": False,
        "alert_id": (state.get("last_alert") or {}).get("id", ""),
        "not_official": True,
        "stop_line": card["stop_line"],
        "safety": card,
    }
    if not readings:
        base.update(_guidance("watch", config))
        base["level"] = "unknown"
        base["plain"] = "No readings yet. This is unknown, not safe."
        return base
    latest = readings[-1]
    latest_at = common.parse_datetime(latest["observed_at"], "observed at")
    age_minutes = max(0.0, (current - latest_at).total_seconds() / 60.0)
    base["age_minutes"] = round(age_minutes, 1)
    if age_minutes > MAX_READING_AGE_MINUTES:
        guide = _guidance("watch", config)
        base.update(guide)
        base.update(
            {
                "stale": True,
                "level": "unknown",
                "plain": f"The latest reading is {int(age_minutes)} minutes old, so the dust level is unknown. Do not assume it is safe.",
                "action": "Look outside from a safe place, stay inside if dust is blowing, and follow official warnings. Record a new reading when it is safe.",
            }
        )
        return base
    reasons: List[str] = []
    level = "normal"
    visibility = float(latest["visibility_miles"])
    if visibility <= float(config["danger_visibility_miles"]):
        level = "danger"
        reasons.append(f"visibility is at or below the danger limit ({config['danger_visibility_miles']:g} mi)")
    elif visibility <= float(config["warning_visibility_miles"]):
        level = "warning"
        reasons.append(f"visibility is at or below the warning limit ({config['warning_visibility_miles']:g} mi)")
    elif visibility <= float(config["watch_visibility_miles"]):
        level = "watch"
        reasons.append(f"visibility is at or below the watch limit ({config['watch_visibility_miles']:g} mi)")
    if latest.get("wind_mph") is not None:
        wind = float(latest["wind_mph"])
        if wind >= float(config["wind_warning_mph"]):
            if LEVEL_ORDER[level] < LEVEL_ORDER["warning"]:
                level = "warning"
            reasons.append(f"wind is {wind:g} mph, at or above the wind warning limit ({config['wind_warning_mph']:g} mph)")
        elif wind >= float(config["wind_warning_mph"]) * 0.7 and LEVEL_ORDER[level] < LEVEL_ORDER["watch"]:
            level = "watch"
            reasons.append(f"wind is {wind:g} mph, near the wind warning limit")
    if latest.get("pm25") is not None:
        fine = float(latest["pm25"])
        if fine >= 150.0:
            if LEVEL_ORDER[level] < LEVEL_ORDER["warning"]:
                level = "warning"
            reasons.append(f"PM2.5 is {fine:g}, at or above the very unhealthy level")
        elif fine >= 55.0 and LEVEL_ORDER[level] < LEVEL_ORDER["watch"]:
            level = "watch"
            reasons.append(f"PM2.5 is {fine:g}, at or above the unhealthy level")
    base.update(_guidance(level, config))
    base["level"] = level
    base["reasons"] = reasons
    return base


def watch(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    config = state.get("config")
    if not config:
        raise DustStormError("configure the dust storm watch first: offgrid dust-storm configure \"Home\" --watch-vis 3 --warning-vis 1 --danger-vis 0.25")
    report = _evaluate(state, config, now=now)
    latest = report.get("latest") or {}
    if report["level"] in ("warning", "danger") and latest:
        marker = f"{latest.get('id', 'reading')}:{report['level']}"
        last = state.get("last_alert") or {}
        if last.get("marker") != marker:
            current = now or datetime.now(timezone.utc)
            if current.tzinfo is None:
                current = current.replace(tzinfo=timezone.utc)
            title = "Dust Storm DANGER: stay inside and do not drive" if report["level"] == "danger" else "Dust storm warning: go inside and seal a room"
            alert = alert_routing.record_alert(
                workspace,
                {"id": f"dust-storm-{latest.get('id', 'reading')}-{report['level']}", "key": "dust_storm", "title": title, "severity": "critical" if report["level"] == "danger" else "warning"},
                now=current,
            )
            state["last_alert"] = {"id": alert["id"], "marker": marker, "at": common.now_iso(current)}
            common.save_state(workspace, FILENAME, state)
            report["alert_recorded"] = True
            report["alert_id"] = alert["id"]
            report["alert_route"] = "Local in-app alert recorded. OffGrid sends no message by itself."
        else:
            report["alert_note"] = "The local alert was already recorded for this reading and level."
    report["message"] = f"{config['location_name']}: {report['level'].upper()} - {report['plain']}"
    report["official_warning_note"] = "This is a local watch from your readings. It is not an official dust storm warning. Follow official emergency alerts and local officials."
    report["safety"] = _card()
    return report


def status(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    if not state.get("config"):
        return {
            "configured": False,
            "message": "No dust storm watch configured yet. Run: offgrid dust-storm configure \"Home\" --watch-vis 3 --warning-vis 1 --danger-vis 0.25",
            "note": "Local watch only. Not an official dust storm warning.",
            "safety": _card(),
        }
    report = _evaluate(state, state["config"], now=now)
    report.update(
        {
            "configured": True,
            "readings_count": len(state.get("readings") or []),
            "last_alert_id": (state.get("last_alert") or {}).get("id", ""),
            "official_warning_note": "This is a local watch from your readings. It is not an official dust storm warning. Follow official emergency alerts and local officials.",
            "safety": _card(),
            "message": f"{state['config']['location_name']}: {report['level'].upper()}",
        }
    )
    return report


def history(workspace: Any) -> List[Dict[str, Any]]:
    return list(_state(workspace).get("readings") or [])


def format_report(report: Mapping[str, Any]) -> List[str]:
    lines = [
        "Dust Storm Guardian (local only, not an official dust storm warning)",
        f"Location: {report.get('location_name', 'not configured')}  |  Level: {str(report.get('level', 'unknown')).upper()}",
    ]
    latest = report.get("latest")
    if latest:
        parts = [f"visibility {latest['visibility_miles']:g} mi"]
        if latest.get("wind_mph") is not None:
            parts.append(f"wind {latest['wind_mph']:g} mph")
        if latest.get("pm25") is not None:
            parts.append(f"PM2.5 {latest['pm25']:g}")
        lines.append(f"Latest reading at {latest['observed_at']}: " + ", ".join(parts))
    if report.get("reasons"):
        lines.append("Triggers: " + "; ".join(report["reasons"]))
    lines.append("Plain status: " + str(report.get("plain") or ""))
    lines.append("Action: " + str(report.get("action") or ""))
    if report.get("home_steps"):
        lines.append("Home steps:")
        lines.extend("  - " + step for step in report["home_steps"])
    if report.get("vehicle_steps"):
        lines.append("Vehicle steps:")
        lines.extend("  - " + step for step in report["vehicle_steps"])
    if report.get("alert_id"):
        lines.append("Local alert: " + str(report["alert_id"]))
    lines.append("Note: " + str(report.get("official_warning_note") or "Local watch only. Not an official dust storm warning."))
    lines.append(str(report.get("stop_line") or _card()["stop_line"]))
    for line in safety_cards.format_card(report.get("safety") or _card()):
        lines.append(line)
    return lines
