"""Rig That Watches Itself: staged autonomy with two-camera confirmation.

Stages, in order:
  1. observe       - log events only. No alert, light, or track.
  2. alerts_light  - first active version: local alert + light plan only.
  3. light_track   - adds geofence-limited light/track plan after stage 2 history.

Rules that never change:
  - Two different cameras must see a person inside the geofence within 5 s.
  - Events outside the geofence are ignored for alerts, lights, and tracking.
  - Active stages need explicit, revocable consent + a current law check
    (https source, confirmed check, 180 days or newer) + a geofence.
  - No faces, plate numbers, audio, weapons, locks, or vehicles. No hardware
    is controlled: OffGrid returns a plan and records a local in-app alert.
  - Real camera/NPU events need hub mode tested on this exact phone model,
    unless an explicit simulation flag is used.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional

from . import alert_routing, phone_hub, round15_common as common
from . import safety_cards as cards

FILENAME = "rig_watcher.json"
STAGES = ("observe", "alerts_light", "light_track")
STAGE_LABELS = {
    "observe": "Observe only: log events, no alert, light, or track",
    "alerts_light": "Camera, light, and local alert plan only",
    "light_track": "Adds geofence-limited light and track plan",
}
EVENT_KINDS = ("person", "vehicle", "animal", "unknown", "motion")
REFUSED_KINDS = {"face", "faces", "plate", "license_plate", "number_plate", "audio", "voice", "weapon", "weapons"}
CONFIRM_WINDOW_SECONDS = 5.0
LAW_CHECK_MAX_AGE_DAYS = 180
DEFAULT_RETENTION_DAYS = 30


RigWatchError = common.Round15Error


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(
        workspace,
        FILENAME,
        lambda: {"config": None, "rules": None, "consent": None, "events": [], "next_event": 1},
    )


def _card() -> Dict[str, Any]:
    return cards.get_card("rig_watch")


def _parse_cameras(cameras: Any) -> List[str]:
    if isinstance(cameras, str):
        raw = [part.strip() for part in cameras.split(",") if part.strip()]
    else:
        raw = [str(part).strip() for part in (cameras or []) if str(part).strip()]
    out: List[str] = []
    for part in raw:
        clean = common.slug(part, "camera id", limit=32)
        if clean not in out:
            out.append(clean)
    if len(out) < 2:
        raise RigWatchError("name at least two different cameras, for example: --cameras cam-front,cam-rear. Two-camera confirmation needs two cameras.")
    if len(out) > 8:
        raise RigWatchError("name 8 cameras or fewer")
    return out


def _parse_geofence(center_lat: Any, center_lon: Any, radius_m: Any) -> Optional[Dict[str, Any]]:
    radius = common.as_number(radius_m, "geofence radius", low=5.0, high=100.0)
    if center_lat in (None, "") and center_lon in (None, ""):
        return None
    if center_lat in (None, "") or center_lon in (None, ""):
        raise RigWatchError("give both center latitude and center longitude, or neither")
    lat = common.as_number(center_lat, "center latitude", low=-90.0, high=90.0)
    lon = common.as_number(center_lon, "center longitude", low=-180.0, high=180.0)
    return {"center_lat": round(lat, 6), "center_lon": round(lon, 6), "radius_m": round(radius, 1)}


def law_check_status(workspace: Any, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    rules = state.get("rules")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    today = current.date()
    if not rules:
        return {
            "recorded": False,
            "current": False,
            "checked_on": None,
            "age_days": None,
            "max_age_days": LAW_CHECK_MAX_AGE_DAYS,
            "source_url": None,
            "reason": "No camera and privacy law check is recorded yet.",
        }
    checked = common.parse_date(rules.get("checked_on"), "checked on")
    age = (today - checked).days
    is_current = bool(rules.get("confirmed") and 0 <= age <= LAW_CHECK_MAX_AGE_DAYS)
    return {
        "recorded": True,
        "current": is_current,
        "checked_on": checked.isoformat(),
        "age_days": age,
        "max_age_days": LAW_CHECK_MAX_AGE_DAYS,
        "source_url": rules.get("source_url"),
        "reason": "Law check is current." if is_current else f"Law check is older than {LAW_CHECK_MAX_AGE_DAYS} days or not confirmed. Check current local rules again.",
    }


def _validate_stage(stage: Any) -> str:
    key = str(stage or "").strip().lower()
    if key not in STAGES:
        raise RigWatchError(f"unknown stage {stage!r}; choose one of: {', '.join(STAGES)}")
    return key


def _event_expired(row: Mapping[str, Any], retention_days: int, moment: datetime) -> bool:
    try:
        row_at = common.parse_datetime(row.get("at"), "at")
    except (ValueError, TypeError):
        return True
    return moment >= row_at + timedelta(days=int(retention_days))


def _has_alerts_light_history(
    state: Mapping[str, Any],
    *,
    simulated: bool = False,
    moment: Optional[datetime] = None,
    retention_days: int = DEFAULT_RETENTION_DAYS,
) -> bool:
    current = moment or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    for row in state.get("events") or []:
        if row.get("action") != "alert_light":
            continue
        if bool(row.get("simulated") or row.get("simulation")) != bool(simulated):
            continue
        if not _event_expired(row, retention_days, current):
            return True
    return False


def _check_stage_prerequisites(
    workspace: Any,
    state: Mapping[str, Any],
    stage: str,
    geofence: Optional[Mapping[str, Any]],
    *,
    simulation: bool = False,
) -> None:
    if stage == "observe":
        return
    if not geofence:
        raise RigWatchError("set a geofence (center latitude, center longitude, radius) before turning on alerts, lights, or tracking")
    consent = state.get("consent") or {}
    if not consent.get("granted"):
        raise RigWatchError("explicit consent is required before turning on an active stage. Run: offgrid rig-watcher consent --enable --note \"I agree to local camera alerts\"")
    law = law_check_status(workspace)
    if not law["current"]:
        raise RigWatchError("a current law check is required before turning on an active stage. " + law["reason"] + " Run: offgrid rig-watcher law-check --source-url https://... --checked-on YYYY-MM-DD --confirmed")
    if stage == "light_track":
        retention = int((state.get("config") or {}).get("retention_days") or DEFAULT_RETENTION_DAYS)
        if not _has_alerts_light_history(state, simulated=simulation, retention_days=retention):
            if simulation:
                raise RigWatchError("the simulated light/track stage needs at least one simulated camera/light/alert record first. Run a two-camera simulated event in alerts_light.")
            raise RigWatchError("the light/track stage is available only after the camera/light/alert stage has recorded at least one real, non-simulated confirmed alert. Simulated history cannot unlock real tracking.")


def configure(
    workspace: Any,
    *,
    stage: str = "observe",
    center_lat: Any = None,
    center_lon: Any = None,
    radius_m: Any = 30,
    cameras: Any = "cam-front,cam-rear",
    light_name: str = "porch-light",
    retention_days: Any = DEFAULT_RETENTION_DAYS,
    simulation: bool = False,
) -> Dict[str, Any]:
    chosen = _validate_stage(stage)
    camera_ids = _parse_cameras(cameras)
    geofence = _parse_geofence(center_lat, center_lon, radius_m)
    retention = int(common.as_number(retention_days, "retention days", low=1.0, high=90.0))
    clean_light = common.clean_text(light_name, 60, "light name", required=True)
    state = _state(workspace)
    _check_stage_prerequisites(workspace, state, chosen, geofence, simulation=simulation)
    config = {
        "stage": chosen,
        "cameras": camera_ids,
        "geofence": geofence,
        "light_name": clean_light,
        "retention_days": retention,
        "updated_at": common.now_iso(),
    }
    state["config"] = config
    common.save_state(workspace, FILENAME, state)
    status_report = status(workspace)
    return {
        "message": f"Rig watcher saved. Stage: {chosen} ({STAGE_LABELS[chosen]}). No hardware is controlled by OffGrid.",
        "config": config,
        "status": status_report,
    }


def set_stage(workspace: Any, stage: str, *, simulation: bool = False) -> Dict[str, Any]:
    chosen = _validate_stage(stage)
    state = _state(workspace)
    config = state.get("config")
    if not config:
        raise RigWatchError("configure the rig watcher first: offgrid rig-watcher configure --cameras cam-front,cam-rear --center-lat ... --center-lon ...")
    _check_stage_prerequisites(workspace, state, chosen, config.get("geofence"), simulation=simulation)
    config["stage"] = chosen
    config["updated_at"] = common.now_iso()
    state["config"] = config
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Rig watcher stage set to {chosen} ({STAGE_LABELS[chosen]}).",
        "config": config,
        "status": status(workspace),
    }


def law_check(
    workspace: Any,
    source_url: str,
    checked_on: Any,
    *,
    confirmed: bool = False,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    url = common.validate_https_url(source_url)
    current = now or datetime.now(timezone.utc)
    today = current.date() if isinstance(current, datetime) else current
    checked = common.parse_date(checked_on, "checked on")
    if checked > today:
        raise RigWatchError("checked on date cannot be in the future")
    if not confirmed:
        raise RigWatchError("you must confirm you checked current local camera, privacy, light, and recording rules (--confirmed)")
    state = _state(workspace)
    rules = {
        "source_url": url,
        "checked_on": checked.isoformat(),
        "confirmed": True,
        "recorded_at": common.now_iso(current),
        "note": "Not legal advice. Check current local rules before enabling active stages.",
    }
    state["rules"] = rules
    common.save_state(workspace, FILENAME, state)
    law = law_check_status(workspace, now=current)
    return {
        "message": "Law check saved. " + ("It is current." if law["current"] else "It is older than 180 days and must be renewed before an active stage."),
        "rules": rules,
        "law_check": law,
        "safety": _card(),
    }


def consent(workspace: Any, *, enabled: bool, note: str = "") -> Dict[str, Any]:
    state = _state(workspace)
    clean_note = common.clean_text(note, 300, "note")
    if enabled:
        if not clean_note:
            raise RigWatchError("give a short consent note, for example: --note \"I agree to local camera alerts and light plans\"")
        state["consent"] = {"granted": True, "note": clean_note, "granted_at": common.now_iso(), "revoked_at": None}
        message = "Consent recorded. Active stages still need a geofence and a current law check."
    else:
        state["consent"] = {"granted": False, "note": clean_note, "granted_at": None, "revoked_at": common.now_iso()}
        config = state.get("config")
        if config:
            config["stage"] = "observe"
            config["updated_at"] = common.now_iso()
            state["config"] = config
        message = "Consent revoked. Rig watcher is back in observe-only stage and active alerts, lights, and tracking are off."
    common.save_state(workspace, FILENAME, state)
    return {"message": message, "consent": state["consent"], "status": status(workspace)}


def _distance_m(a_lat: float, a_lon: float, b_lat: float, b_lon: float) -> float:
    earth = 6371000.0
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dp = math.radians(b_lat - a_lat)
    dl = math.radians(b_lon - a_lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * earth * math.asin(min(1.0, math.sqrt(h)))


def record_event(
    workspace: Any,
    camera_id: str,
    kind: str,
    *,
    at: Any = None,
    lat: Any = None,
    lon: Any = None,
    simulation: bool = False,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    gate = phone_hub.require_camera(workspace, simulation=simulation)
    state = _state(workspace)
    config = state.get("config")
    if not config:
        raise RigWatchError("configure the rig watcher first: offgrid rig-watcher configure --cameras cam-front,cam-rear")
    cam = common.slug(camera_id, "camera id", limit=32)
    if cam not in config["cameras"]:
        raise RigWatchError(f"camera {camera_id!r} is not in the configured camera list: {', '.join(config['cameras'])}")
    clean_kind = str(kind or "").strip().lower().replace(" ", "_").replace("-", "_")
    if clean_kind in REFUSED_KINDS or any(word in clean_kind for word in ("face", "plate", "audio", "voice", "weapon")):
        raise RigWatchError("faces, plate numbers, audio, and weapons are refused. Use only: " + ", ".join(EVENT_KINDS))
    if clean_kind not in EVENT_KINDS:
        raise RigWatchError(f"unknown event kind {kind!r}; choose one of: {', '.join(EVENT_KINDS)}")
    moment = common.parse_datetime(at, "at") if at not in (None, "") else (now or datetime.now(timezone.utc))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    if (lat in (None, "")) != (lon in (None, "")):
        raise RigWatchError("give both latitude and longitude, or neither")
    event_lat = event_lon = None
    if lat not in (None, ""):
        event_lat = common.as_number(lat, "latitude", low=-90.0, high=90.0)
        event_lon = common.as_number(lon, "longitude", low=-180.0, high=180.0)

    stage = str(config.get("stage") or "observe")
    geofence = config.get("geofence")
    consent_state = state.get("consent") or {}
    law = law_check_status(workspace, now=moment)
    gate_simulated = bool(gate.get("simulated"))
    retention = int(config.get("retention_days") or DEFAULT_RETENTION_DAYS)
    active_problem = ""
    if not geofence:
        active_problem = "No geofence is set. Active actions need a geofence."
    elif not consent_state.get("granted"):
        active_problem = "Consent is not granted. Stage stays passive."
    elif not law["current"]:
        active_problem = "Law check is not current. " + law["reason"]
    elif stage == "light_track" and not gate_simulated and not _has_alerts_light_history(
        state, simulated=False, moment=moment, retention_days=retention
    ):
        active_problem = "The light/track stage needs at least one real, non-simulated camera/light/alert record first. Simulated history cannot unlock real tracking."

    inside = None
    distance = None
    if geofence and event_lat is not None and event_lon is not None:
        distance = _distance_m(event_lat, event_lon, geofence["center_lat"], geofence["center_lon"])
        inside = distance <= geofence["radius_m"]

    event_id = f"rig-event-{int(state.get('next_event', 1))}"
    state["next_event"] = int(state.get("next_event", 1)) + 1
    action = "log_only"
    reason = "Observe stage: event is logged only. No alert, light, or track."
    planned_actions: List[Dict[str, Any]] = []
    alert_id = ""
    confirmed_by: List[str] = []
    confirmation_window_s = None
    matched_event_id = ""

    if stage == "observe":
        pass
    elif active_problem:
        action = "blocked"
        reason = active_problem + " No alert, light, or track was planned."
    elif inside is None:
        action = "needs_position"
        reason = "No position inside the geofence was supplied, so this event cannot trigger an alert, light, or track."
    elif not inside:
        action = "ignored_outside_geofence"
        reason = f"Event is {distance:.1f} m from the geofence center, outside the {geofence['radius_m']:g} m limit. Ignored for alerts, lights, and tracking."
    elif clean_kind != "person":
        action = "logged"
        reason = "Inside the geofence, but only a person confirmed by two cameras can trigger an alert, light, or track."
    else:
        previous = None
        for row in reversed(state.get("events") or []):
            if row.get("action") != "person_awaiting_second_camera":
                continue
            if row.get("paired_with"):
                continue
            if row.get("camera_id") == cam or row.get("kind") != "person":
                continue
            if row.get("camera_id") not in config["cameras"]:
                continue
            if bool(row.get("simulated") or row.get("simulation")) != gate_simulated:
                continue
            if _event_expired(row, retention, moment):
                continue
            try:
                row_at = common.parse_datetime(row["at"], "at")
                row_lat = float(row.get("lat"))
                row_lon = float(row.get("lon"))
            except (ValueError, TypeError):
                continue
            delta = abs((moment - row_at).total_seconds())
            if delta > CONFIRM_WINDOW_SECONDS:
                continue
            # A changed geofence or camera list must not reuse an old waiting event.
            row_distance = _distance_m(row_lat, row_lon, geofence["center_lat"], geofence["center_lon"])
            if row_distance > geofence["radius_m"]:
                continue
            previous = row
            confirmation_window_s = round(delta, 2)
            break
        if previous is None:
            action = "person_awaiting_second_camera"
            reason = "One camera saw a person inside the geofence. A second different camera must confirm within 5 seconds. No alert, light, or track yet."
        else:
            confirmed_by = [str(previous["camera_id"]), cam]
            matched_event_id = str(previous["id"])
            # Mark both cameras' waiting events as paired so one sighting cannot alert twice.
            for row in state.get("events") or []:
                if (
                    row.get("action") == "person_awaiting_second_camera"
                    and not row.get("paired_with")
                    and row.get("camera_id") in confirmed_by
                    and bool(row.get("simulated") or row.get("simulation")) == gate_simulated
                ):
                    try:
                        row_at = common.parse_datetime(row["at"], "at")
                    except ValueError:
                        continue
                    if row_at <= moment:
                        row["paired_with"] = event_id
            if stage == "alerts_light":
                action = "alert_light"
                reason = "Two cameras confirmed a person inside the geofence. Plan: record a local in-app alert and turn on the listed light. Hardware is not controlled by OffGrid."
                planned_actions = [
                    {"device": "alert", "action": "record_local_in_app_alert", "executed": False, "note": "Local alert record only; OffGrid sends no message by itself."},
                    {"device": "light", "id": config["light_name"], "action": "turn_on", "executed": False, "note": "Planned only; no hardware connection exists."},
                ]
            else:
                action = "alert_light_track"
                reason = "Two cameras confirmed a person inside the geofence. Plan: record a local in-app alert, turn on the light, and track only inside the geofence. No faces, audio, or vehicle control."
                planned_actions = [
                    {"device": "alert", "action": "record_local_in_app_alert", "executed": False, "note": "Local alert record only; OffGrid sends no message by itself."},
                    {"device": "light", "id": config["light_name"], "action": "turn_on", "executed": False, "note": "Planned only; no hardware connection exists."},
                    {"device": "light_track", "action": "track_confirmed_person_inside_geofence", "target": "confirmed_person", "outside_geofence": "ignore", "executed": False, "note": "Geofence-limited plan only. No identity, face, plate, or audio data."},
                ]

    if action in ("alert_light", "alert_light_track"):
        alert_result = alert_routing.record_alert(
            workspace,
            {"id": f"rig-watch-{event_id}", "key": "rig_person_confirmed", "title": "Person confirmed near rig by two cameras inside the geofence", "severity": "warning"},
            now=moment,
        )
        alert_id = alert_result["id"]
        for plan_row in planned_actions:
            if plan_row["device"] == "alert":
                plan_row["alert_id"] = alert_id
                plan_row["route_plan_recipients"] = sorted({row.get("recipient", "") for row in alert_result.get("deliveries", []) if row.get("recipient")})
                plan_row["note"] = "Local in-app alert record only. Review who would be alerted; OffGrid sent nothing."

    event = {
        "id": event_id,
        "camera_id": cam,
        "kind": clean_kind,
        "at": common.now_iso(moment),
        "lat": round(event_lat, 6) if event_lat is not None else None,
        "lon": round(event_lon, 6) if event_lon is not None else None,
        "distance_m": round(distance, 1) if distance is not None else None,
        "inside_geofence": inside,
        "stage_at": stage,
        "action": action,
        "reason": reason,
        "confirmed": bool(confirmed_by),
        "confirmed_by": confirmed_by,
        "matched_event_id": matched_event_id or None,
        "confirmation_window_s": confirmation_window_s,
        "paired_with": None,
        "paired_event_id": matched_event_id or None,
        "alert_id": alert_id or None,
        "planned_actions": planned_actions,
        "simulation": gate_simulated,
        "simulated": gate_simulated,
        "gate_note": gate["reason"],
        "recorded_at": common.now_iso(moment),
    }
    state.setdefault("events", []).append(event)
    common.save_state(workspace, FILENAME, state)
    plain = {
        "log_only": "Event logged only. Nothing alerted, switched, or tracked.",
        "observe": "Event logged only. Nothing alerted, switched, or tracked.",
        "blocked": "Event logged. Active action was blocked: " + reason,
        "needs_position": "Event logged. Add a position inside the geofence to allow a later action.",
        "ignored_outside_geofence": "Event outside your geofence was ignored for alerts, lights, and tracking.",
        "logged": "Event logged inside the geofence. No person confirmation, so no action.",
        "person_awaiting_second_camera": "One camera saw a person inside the geofence. Waiting for a second camera within 5 seconds.",
        "alert_light": "Two cameras confirmed a person inside the geofence. Local alert recorded and light turn-on planned. No hardware was switched.",
        "alert_light_track": "Two cameras confirmed a person inside the geofence. Local alert recorded and geofence-limited light and track planned. No hardware was switched.",
    }[action]
    return {
        "message": f"{event_id}: {action}. {plain}",
        "event": event,
        "plain": plain,
        "alert_recorded": bool(alert_id),
        "alert_id": alert_id or "",
        "hardware_controlled": False,
        "gate": gate,
        "safety": _card(),
    }


def status(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    config = state.get("config")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    law = law_check_status(workspace, now=current)
    consent_state = state.get("consent") or {"granted": False, "note": "", "granted_at": None, "revoked_at": None}
    stage = str((config or {}).get("stage") or "observe")
    geofence = (config or {}).get("geofence")
    retention = int((config or {}).get("retention_days") or DEFAULT_RETENTION_DAYS)
    events = list(state.get("events") or [])
    expired_count = sum(1 for row in events if _event_expired(row, retention, current))
    recent = []
    for row in events[-10:]:
        copy = dict(row)
        copy["expired"] = _event_expired(row, retention, current)
        recent.append(copy)
    real_history = _has_alerts_light_history(state, simulated=False, moment=current, retention_days=retention)
    active_ready = bool(
        stage != "observe"
        and geofence
        and consent_state.get("granted")
        and law["current"]
        and (stage != "light_track" or real_history)
    )
    stage_rows = []
    for key in STAGES:
        if key == "observe":
            available = True
            why = "Always available. Logs only."
        elif not config:
            available = False
            why = "Configure cameras first."
        elif key == "alerts_light":
            available = bool(geofence and law["current"] and consent_state.get("granted"))
            why = "Ready." if available else "Needs geofence, explicit consent, and a current law check."
        else:
            available = bool(geofence and law["current"] and consent_state.get("granted") and real_history)
            why = "Ready." if available else "Needs the previous stage active and at least one real, non-simulated alert_light event inside the retention window."
        stage_rows.append({"stage": key, "label": STAGE_LABELS[key], "available": available, "why": why})
    return {
        "schema": "offgrid.rig-watcher/1",
        "configured": bool(config),
        "enabled": active_ready,
        "passive": not active_ready,
        "stage": stage,
        "stage_label": STAGE_LABELS[stage],
        "stages": stage_rows,
        "config": config,
        "geofence": geofence,
        "cameras": (config or {}).get("cameras") or [],
        "light_name": (config or {}).get("light_name"),
        "consent": consent_state,
        "revoked": bool(consent_state.get("revoked_at") and not consent_state.get("granted")),
        "law_check": law,
        "law_check_current": bool(law["current"]),
        "events": {"total": len(events), "recent": len(recent), "expired": expired_count, "last": recent[-1] if recent else None, "last_action": recent[-1]["action"] if recent else None},
        "recent_events": recent,
        "hardware": {"connected": False, "controls": "none", "note": "OffGrid does not control cameras, lights, alarms, locks, or vehicles. It records a local in-app alert and returns a plan."},
        "privacy": {
            "faces": "never",
            "plate_numbers": "never",
            "audio": "never",
            "raw_video_stored": False,
            "retention_days": (config or {}).get("retention_days", DEFAULT_RETENTION_DAYS),
            "retention_note": "Only event metadata is stored locally. Events older than the retention limit are marked expired in reports; OffGrid does not upload or delete them.",
        },
        "notes": [
            "Two different cameras must confirm a person inside the geofence within 5 seconds.",
            "Events outside the geofence are ignored for alerts, lights, and tracking.",
            "Stages: observe, then alerts_light, then light_track after alerts_light history.",
            "Law checks expire after 180 days. This is not legal advice.",
        ],
        "safety": _card(),
    }


def format_status(report: Mapping[str, Any]) -> List[str]:
    config = report.get("config") or {}
    lines = [
        "Rig That Watches Itself: staged status",
        f"Stage: {report['stage']} - {report['stage_label']}",
        f"Active actions enabled: {'YES' if report['enabled'] else 'NO (observe or prerequisites missing)'}",
        f"Configured: {'yes' if report['configured'] else 'no'}  |  Cameras: {', '.join(report.get('cameras') or []) or 'none'}  |  Light: {report.get('light_name') or 'none'}",
    ]
    geofence = report.get("geofence")
    if geofence:
        lines.append(f"Geofence: center {geofence['center_lat']}, {geofence['center_lon']}, radius {geofence['radius_m']:g} m")
    else:
        lines.append("Geofence: not set")
    law = report["law_check"]
    lines.append(f"Law check: {'CURRENT' if law['current'] else 'NOT CURRENT'} - {law['reason']}")
    consent = report["consent"]
    lines.append(f"Consent: {'GRANTED' if consent.get('granted') else ('REVOKED' if report.get('revoked') else 'not given')}" + (f" ({consent.get('note')})" if consent.get("note") else ""))
    lines.append("Stage order:")
    for row in report["stages"]:
        lines.append(f"  - {row['stage']}: {'ready' if row['available'] else 'blocked'} - {row['why']}")
    events = report["events"]
    lines.append(f"Events logged: {events['total']}; expired by retention: {events.get('expired', 0)}; last action: {events['last_action'] or 'none'}")
    lines.append("Hardware: NOT connected. OffGrid records local alerts and returns plans only.")
    lines.append("Privacy: no faces, plate numbers, audio, or stored video.")
    lines.append("Note: " + report["hardware"]["note"])
    for note in report["notes"]:
        lines.append("  - " + note)
    for card_line in cards.format_card(report["safety"]):
        lines.append(card_line)
    return lines


def format_event(result: Mapping[str, Any]) -> List[str]:
    event = result["event"]
    lines = [
        result["message"],
        f"Event {event['id']}: camera={event['camera_id']} kind={event['kind']} at={event['at']} stage={event['stage_at']}",
        f"Geofence: {'inside' if event['inside_geofence'] else ('outside' if event['inside_geofence'] is False else 'no position')}"
        + (f" ({event['distance_m']} m)" if event.get("distance_m") is not None else ""),
        f"Confirmed by two cameras: {'yes (' + ', '.join(event['confirmed_by']) + ')' if event['confirmed'] else 'no'}",
        "Why: " + event["reason"],
    ]
    if event.get("alert_id"):
        lines.append(f"Local alert recorded: {event['alert_id']} (in-app record only; no message sent by OffGrid).")
    for plan in event.get("planned_actions") or []:
        lines.append(f"Planned only (not executed): {plan['device']} {plan['id'] if 'id' in plan else ''} -> {plan['action']}. {plan.get('note', '')}")
    if event.get("simulated"):
        lines.append("SIMULATION: no phone camera or NPU was used.")
    lines.append("Hardware was not controlled by OffGrid.")
    return lines
