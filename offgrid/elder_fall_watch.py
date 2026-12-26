"""Elder Fall Watch: privacy-first fall watch with no private-space cameras.

The watch uses only the check-ins and non-camera sensor choices you record.
Cameras, video, audio, and microphones are refused everywhere, especially in
private spaces such as bedrooms and bathrooms. The monitored person must give
explicit consent, and consent can be revoked at any time. A missed check-in is
unknown, never "fine". A fall or help event records one local in-app alert
through the existing alert routing. OffGrid never calls emergency services,
sends messages, or stores camera feeds.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

from . import alert_routing, round12_common as common, safety_cards

FILENAME = "elder_fall_watch.json"
NON_CAMERA_SENSORS = (
    "bed_pressure",
    "chair_pressure",
    "floor_mat",
    "wearable_button",
    "door_contact",
    "living_room_motion",
)
ROOMS = ("bedroom", "bathroom", "living_room", "kitchen", "hallway", "entry", "other")
PRIVATE_SPACES = ("bathroom", "bedroom", "toilet", "shower", "dressing_area")
DEFAULT_PLACEMENTS = [
    {"sensor": "bed_pressure", "space": "bedroom"},
    {"sensor": "wearable_button", "space": "other"},
    {"sensor": "living_room_motion", "space": "living_room"},
]
EVENT_KINDS = ("fall", "button_press", "no_motion", "help_request")
CAMERA_WORDS = ("camera", "cam", "video", "webcam", "audio", "microphone", "mic")


class FallWatchError(common.Round12Error):
    pass


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(
        workspace,
        FILENAME,
        lambda: {
            "config": None,
            "checkins": [],
            "events": [],
            "next_checkin": 1,
            "next_event": 1,
            "last_alert": {},
        },
    )


def _card() -> Dict[str, Any]:
    return safety_cards.get_card("elder_fall")


def _has_camera_word(value: Any) -> bool:
    text = str(value or "").strip().lower().replace("-", "_")
    return any(word in text.split("_") or word == text for word in CAMERA_WORDS)


def configure(
    workspace: Any,
    person_name: str,
    *,
    consent: bool = False,
    checkin_interval_hours: Any = 12,
    sensors: Optional[Sequence[str]] = None,
    placements: Optional[Sequence[str]] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    name = common.clean_text(person_name, 80, "person name", required=True)
    if not consent:
        raise FallWatchError("the monitored person must give explicit consent first. Run again with --consent.")
    hours = common.as_number(checkin_interval_hours, "check-in interval", low=1.0, high=168.0)
    chosen = list(sensors) if sensors else ["bed_pressure", "wearable_button", "living_room_motion"]
    clean_sensors: List[str] = []
    for item in chosen:
        key = str(item or "").strip().lower().replace("-", "_")
        if _has_camera_word(key):
            raise FallWatchError("cameras, video, audio, and microphones are not allowed anywhere in Elder Fall Watch, including private spaces.")
        if key not in NON_CAMERA_SENSORS:
            raise FallWatchError(f"unknown sensor {item!r}; choose only non-camera sensors: {', '.join(NON_CAMERA_SENSORS)}")
        if key not in clean_sensors:
            clean_sensors.append(key)
    clean_placements: List[Dict[str, str]] = []
    for raw in placements or []:
        text = str(raw or "").strip()
        if not text:
            continue
        if "=" not in text:
            raise FallWatchError("placement must look like SENSOR=ROOM, for example bed_pressure=bedroom")
        sensor, room = (part.strip().lower().replace("-", "_") for part in text.split("=", 1))
        if _has_camera_word(sensor) or _has_camera_word(room):
            raise FallWatchError("cameras, video, audio, and microphones are not allowed anywhere in Elder Fall Watch, including private spaces.")
        if sensor not in NON_CAMERA_SENSORS:
            raise FallWatchError(f"unknown placement sensor {sensor!r}; choose one of: {', '.join(NON_CAMERA_SENSORS)}")
        if room not in ROOMS:
            raise FallWatchError(f"unknown room {room!r}; choose one of: {', '.join(ROOMS)}")
        clean_placements.append({"sensor": sensor, "space": room})
    if not clean_placements:
        clean_placements = [dict(item) for item in DEFAULT_PLACEMENTS if item["sensor"] in clean_sensors]
    state = _state(workspace)
    config = {
        "person_name": name,
        "consent": True,
        "consented_at": common.now_iso(now),
        "checkin_interval_hours": round(hours, 1),
        "sensors": clean_sensors,
        "placements": clean_placements,
        "camera_allowed": False,
        "recording_allowed": False,
        "private_space_cameras": False,
        "note": "No cameras, video, audio, or microphones. Sensors are non-camera only. The person may revoke consent at any time.",
        "updated_at": common.now_iso(now),
    }
    state["config"] = config
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Fall watch saved for {name}: check in every {hours:g} hours using non-camera sensors only. No private-space cameras are allowed.",
        "config": config,
        "safety": _card(),
        "note": "No cameras, video, audio, or microphones anywhere. A missed check-in is unknown, never fine. OffGrid records local alerts only and sends no messages.",
    }


def revoke(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    config = state.get("config")
    if not config:
        raise FallWatchError("no fall watch is configured")
    config["consent"] = False
    config["revoked_at"] = common.now_iso(now)
    state["config"] = config
    common.save_state(workspace, FILENAME, state)
    return {
        "message": "Fall watch consent revoked. The watch is inactive and no alerts will be recorded. Saved check-ins and events are not deleted.",
        "config": config,
        "safety": _card(),
    }


def check_in(workspace: Any, *, at: Any = None, note: str = "", now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    config = state.get("config")
    if not config:
        raise FallWatchError("configure the fall watch first: offgrid elder-fall-watch configure \"Name\" --consent")
    if not config.get("consent"):
        raise FallWatchError("fall watch consent is revoked. Get the person's consent again before recording check-ins.")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    moment = common.parse_datetime(at, "check-in time") if at not in (None, "") else current
    if moment > current + timedelta(minutes=10):
        raise FallWatchError("check-in time cannot be in the future")
    checkins = state.setdefault("checkins", [])
    if checkins and moment <= common.parse_datetime(checkins[-1]["at"], "check-in time"):
        raise FallWatchError("check-in time must be later than the previous check-in")
    checkin_id = f"checkin-{int(state.get('next_checkin', 1))}"
    state["next_checkin"] = int(state.get("next_checkin", 1)) + 1
    row = {
        "id": checkin_id,
        "at": common.now_iso(moment),
        "recorded_at": common.now_iso(current),
        "note": common.clean_text(note, 300, "note"),
    }
    checkins.append(row)
    state["checkins"] = checkins[-500:]
    common.save_state(workspace, FILENAME, state)
    evaluation = _evaluate(state, config, now=current)
    return {
        "message": f"{checkin_id} saved for {config['person_name']} at {row['at']}. Status: {evaluation['level']}.",
        "checkin": row,
        "evaluation": evaluation,
        "safety": _card(),
    }


def _evaluate(state: Mapping[str, Any], config: Mapping[str, Any], *, now: Optional[datetime] = None) -> Dict[str, Any]:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    card = _card()
    checkins = list(state.get("checkins") or [])
    events = list(state.get("events") or [])
    open_events = [row for row in events if not row.get("resolved")]
    base: Dict[str, Any] = {
        "person_name": config["person_name"],
        "consent": bool(config.get("consent")),
        "current_time": common.now_iso(current),
        "latest_checkin": checkins[-1] if checkins else None,
        "age_minutes": None,
        "interval_hours": config["checkin_interval_hours"],
        "level": "inactive",
        "plain": "The fall watch is inactive because consent is revoked.",
        "action": "Get the person's consent again before watching.",
        "open_events": open_events,
        "alert_recorded": False,
        "alert_id": state.get("last_alert", {}).get("id", ""),
        "camera_allowed": False,
        "recording_allowed": False,
        "stop_line": card["stop_line"],
        "safety": card,
    }
    if not config.get("consent"):
        return base
    if open_events:
        latest_event = open_events[-1]
        base.update(
            {
                "level": "fall_event",
                "plain": f"Open {latest_event['kind'].replace('_', ' ')} event reported for {config['person_name']}.",
                "action": "Check on the person now from a safe place. Call your local emergency number if they are hurt, confused, or not responding.",
            }
        )
        return base
    if not checkins:
        base.update(
            {
                "level": "unknown",
                "plain": "No check-in recorded yet. This is unknown, not fine.",
                "action": "Ask the person to check in, or check on them safely.",
            }
        )
        return base
    latest = checkins[-1]
    latest_at = common.parse_datetime(latest["at"], "check-in time")
    age_minutes = max(0.0, (current - latest_at).total_seconds() / 60.0)
    interval_minutes = float(config["checkin_interval_hours"]) * 60.0
    base["age_minutes"] = round(age_minutes, 1)
    if age_minutes <= interval_minutes:
        base.update(
            {
                "level": "checked_in",
                "plain": f"Last check-in was {int(age_minutes)} minutes ago, within the {config['checkin_interval_hours']:g}-hour interval.",
                "action": "Keep the check-in routine. A check-in does not detect every fall.",
            }
        )
    elif age_minutes <= interval_minutes * 2:
        base.update(
            {
                "level": "check_in_due",
                "plain": f"The last check-in is {int(age_minutes)} minutes old, past the {config['checkin_interval_hours']:g}-hour interval. This is unknown, not fine.",
                "action": "Call or safely visit the person now. Do not assume they are fine.",
            }
        )
    else:
        base.update(
            {
                "level": "missed_check_in",
                "plain": f"MISSED CHECK-IN: the last check-in is {int(age_minutes)} minutes old, more than twice the {config['checkin_interval_hours']:g}-hour interval.",
                "action": "Call or visit the person safely now. If there is no answer, call a trusted contact or your local emergency number.",
            }
        )
    return base


def record_event(workspace: Any, kind: str = "fall", *, note: str = "", now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    config = state.get("config")
    if not config:
        raise FallWatchError("configure the fall watch first: offgrid elder-fall-watch configure \"Name\" --consent")
    if not config.get("consent"):
        raise FallWatchError("consent was revoked. Record fresh explicit consent with configure before recording events.")
    key = str(kind or "").strip().lower().replace("-", "_")
    if key not in EVENT_KINDS:
        raise FallWatchError(f"event kind must be one of: {', '.join(EVENT_KINDS)}")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    event_id = f"event-{int(state.get('next_event', 1))}"
    state["next_event"] = int(state.get("next_event", 1)) + 1
    row = {
        "id": event_id,
        "kind": key,
        "person_name": config["person_name"],
        "at": common.now_iso(current),
        "note": common.clean_text(note, 500, "note"),
        "resolved": False,
        "resolved_at": None,
        "resolution": "",
    }
    state.setdefault("events", []).append(row)
    severity = "critical" if key in ("fall", "help_request") else "warning"
    title = f"Elder Fall Watch: {key.replace('_', ' ')} reported for {config['person_name']}"
    alert = alert_routing.record_alert(
        workspace,
        {"id": f"elder-fall-{event_id}", "key": "elder_fall_watch", "title": title, "severity": severity},
        now=current,
    )
    row["alert_id"] = alert["id"]
    state["last_event_alert"] = {"id": alert["id"], "event_id": event_id, "at": common.now_iso(current)}
    common.save_state(workspace, FILENAME, state)
    if key == "fall":
        steps = [
            "Do not move the person quickly if they are in pain, hit their head, or may have a neck, back, or hip injury, unless there is immediate danger such as fire or water.",
            "Call your local emergency number if they are hurt, confused, or not responding. Stay with them and keep them warm.",
            "If they say they are fine, still check for injury and tell a clinician or trusted person about the fall. Watch for headache, confusion, or sleepiness after a head injury.",
            "Do not give food, drink, or medicine after a fall unless a clinician or pharmacist says it is safe.",
        ]
    elif key == "button_press":
        steps = [
            "Check on the person safely now or call them.",
            "If they do not answer or need help, call a trusted contact or your local emergency number.",
            "Write down what happened after they are safe.",
        ]
    elif key == "no_motion":
        steps = [
            "Check on the person safely now. A quiet sensor can be wrong or the person may need help.",
            "If there is no answer, call a trusted contact or your local emergency number.",
            "Do not rely on the sensor alone to decide someone is fine.",
        ]
    else:
        steps = [
            "Call or check on the person safely now.",
            "Call your local emergency number if there is danger to life, injury, or no response.",
            "Stay on the line with emergency staff and follow their steps.",
        ]
    return {
        "message": f"{event_id} saved: {key.replace('_', ' ')} for {config['person_name']}. A local alert was recorded. OffGrid sends no message by itself.",
        "event": row,
        "steps": steps,
        "alert_id": alert["id"],
        "theft_protection_note": "Only local check-ins, events, and non-camera sensor states are stored. No video, audio, or location is recorded.",
        "safety": _card(),
    }


def resolve_event(workspace: Any, event_id: str, *, note: str, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    clean_note = common.clean_text(note, 500, "resolution note", required=True)
    key = str(event_id or "").strip().lower()
    event = next((row for row in state.get("events") or [] if row["id"] == key), None)
    if not event:
        raise FallWatchError(f"no event with id {event_id!r}")
    if event.get("resolved"):
        raise FallWatchError(f"event {key} is already resolved")
    event["resolved"] = True
    event["resolved_at"] = common.now_iso(now)
    event["resolution"] = clean_note
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"{key} marked resolved: {clean_note}",
        "event": event,
        "safety": _card(),
    }


def watch(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    config = state.get("config")
    if not config:
        raise FallWatchError("configure the fall watch first: offgrid elder-fall-watch configure \"Name\" --consent")
    report = _evaluate(state, config, now=now)
    if config.get("consent") and report["level"] == "missed_check_in":
        latest = report.get("latest_checkin") or {}
        marker = f"missed:{latest.get('id', 'none')}"
        last = state.get("last_alert") or {}
        if last.get("marker") != marker:
            current = now or datetime.now(timezone.utc)
            if current.tzinfo is None:
                current = current.replace(tzinfo=timezone.utc)
            alert = alert_routing.record_alert(
                workspace,
                {
                    "id": f"elder-fall-{marker.replace(':', '-')}",
                    "key": "elder_fall_watch",
                    "title": f"Elder Fall Watch: missed check-in for {config['person_name']}",
                    "severity": "critical",
                },
                now=current,
            )
            state["last_alert"] = {"id": alert["id"], "marker": marker, "at": common.now_iso(current)}
            common.save_state(workspace, FILENAME, state)
            report["alert_recorded"] = True
            report["alert_id"] = alert["id"]
            report["alert_route"] = "Local in-app alert recorded. OffGrid sends no message by itself."
        else:
            report["alert_note"] = "The local alert was already recorded for this missed check-in."
    report["message"] = f"{config['person_name']}: {report['level'].upper()} - {report['plain']}"
    report["privacy_note"] = "No cameras, video, audio, or microphones are used. Private spaces have no cameras. Consent can be revoked at any time."
    report["safety"] = _card()
    return report


def status(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    config = state.get("config")
    if not config:
        return {
            "configured": False,
            "message": "No fall watch configured yet. Run: offgrid elder-fall-watch configure \"Name\" --consent",
            "privacy_note": "No cameras, video, audio, or microphones. The person must consent.",
            "safety": _card(),
        }
    report = _evaluate(state, config, now=now)
    report.update(
        {
            "configured": True,
            "checkins_count": len(state.get("checkins") or []),
            "events_count": len(state.get("events") or []),
            "last_alert_id": (state.get("last_alert") or {}).get("id", ""),
            "privacy_note": "No cameras, video, audio, or microphones are used. Private spaces have no cameras. Consent can be revoked at any time.",
            "message": f"{config['person_name']}: {report['level'].upper()}",
            "safety": _card(),
        }
    )
    return report


def history(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    return {
        "checkins": list(state.get("checkins") or []),
        "events": list(state.get("events") or []),
        "last_alert": state.get("last_alert") or {},
        "note": "Local check-ins and events only. No video or audio is stored.",
    }


def format_status(report: Mapping[str, Any]) -> List[str]:
    lines = [
        "Elder Fall Watch (privacy-first, no private-space cameras)",
        f"Person: {report.get('person_name', 'not configured')}  |  Level: {str(report.get('level', 'inactive')).upper()}",
    ]
    latest = report.get("latest_checkin")
    if latest:
        lines.append(f"Latest check-in: {latest['at']}" + (f" ({latest['note']})" if latest.get("note") else ""))
    if report.get("age_minutes") is not None:
        lines.append(f"Check-in age: {int(report['age_minutes'])} minutes  |  Interval: {report.get('interval_hours')} hours")
    lines.append("Plain status: " + str(report.get("plain") or ""))
    lines.append("Action: " + str(report.get("action") or ""))
    for event in report.get("open_events") or []:
        lines.append(f"Open event: {event['id']} {event['kind']} at {event['at']}" + (f" ({event['note']})" if event.get("note") else ""))
    if report.get("alert_id"):
        lines.append("Local alert: " + str(report["alert_id"]))
    lines.append("Privacy: " + str(report.get("privacy_note") or "No cameras, video, audio, or microphones."))
    lines.append(str(report.get("stop_line") or _card()["stop_line"]))
    for line in safety_cards.format_card(report.get("safety") or _card()):
        lines.append(line)
    return lines
