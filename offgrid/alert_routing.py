"""Household alert routing: who gets which alert, quiet hours, and escalation.

Configuration stays in ``.offgrid/alerts/routing.json`` on this computer.
In-app delivery always records every alert. Quiet hours can hold back
non-critical Meshtastic or local-network delivery, but they never suppress a
critical alert and never remove it from the in-app record. Escalation is
computed locally from unacknowledged alerts and the configured delay.

No cloud, no account, no telemetry. Nothing here sends a message by itself;
the delivery plan is data that the hub or bridge can act on.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .private import ensure_private_dir, harden_file, write_private_text

CONFIG_FILE = Path(".offgrid") / "alerts" / "routing.json"
STATE_FILE = Path(".offgrid") / "alerts" / "state.json"
CHANNELS = ("in_app", "meshtastic", "local_network")
CHANNEL_WORDS = {
    "in_app": "in-app screen alert",
    "meshtastic": "Meshtastic radio alert (your own nodes)",
    "local_network": "local network alert (another hub or device on your LAN)",
}
SEVERITIES = ("info", "warning", "critical")
SEVERITY_RANK = {"info": 0, "warning": 1, "critical": 2}
SAFETY_KEYS = {
    "smoke-alarm",
    "co-alarm",
    "propane-alarm",
    "water-leak",
    "water-leak-pump",
    "security-alarm",
    "heater-dry",
    "shore-lost",
    "battery-hot",
    "jacks-brake",
    "slide-brake",
    "engine-hot",
    "load-shed",
    "river_watch_flood",
    "dust_storm",
    "elder_fall_watch",
}
DEFAULT_CONFIG: Dict[str, Any] = {
    "schema": 1,
    "recipients": [
        {
            "name": "Local user",
            "channels": ["in_app"],
            "min_severity": "info",
        }
    ],
    "quiet_hours": {"enabled": False, "start": "22:00", "end": "07:00"},
    "escalation_minutes": {"critical": 5, "warning": 30},
    "quiet_hours_never_block_critical": True,
}


class AlertRoutingError(ValueError):
    """An alert routing setting or request is invalid, with a plain reason."""


def _config_path(workspace: Any) -> Path:
    return Path(workspace).expanduser() / CONFIG_FILE


def _state_path(workspace: Any) -> Path:
    return Path(workspace).expanduser() / STATE_FILE


def _clean_name(value: Any) -> str:
    text = str(value or "").strip()
    if not text or len(text) > 60 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]*", text):
        raise AlertRoutingError("recipient name must be 1-60 letters, numbers, spaces, dot, dash, or underscore")
    return text


def _clean_time(value: Any, label: str) -> str:
    text = str(value or "").strip()
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", text):
        raise AlertRoutingError(f"{label} must use 24-hour HH:MM, for example 22:00")
    return text


def validate_config(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise AlertRoutingError("routing config must be a JSON object")
    recipients_raw = raw.get("recipients")
    if not isinstance(recipients_raw, list) or not recipients_raw:
        raise AlertRoutingError("at least one recipient is required")
    recipients: List[Dict[str, Any]] = []
    seen = set()
    for item in recipients_raw:
        if not isinstance(item, Mapping):
            raise AlertRoutingError("each recipient must be an object")
        name = _clean_name(item.get("name"))
        if name.casefold() in seen:
            raise AlertRoutingError(f"recipient {name!r} is repeated")
        seen.add(name.casefold())
        channels_raw = item.get("channels")
        if not isinstance(channels_raw, list) or not channels_raw:
            raise AlertRoutingError(f"recipient {name!r} needs at least one channel")
        channels: List[str] = []
        for channel in channels_raw:
            value = str(channel or "").strip().lower()
            if value not in CHANNELS:
                raise AlertRoutingError(
                    f"unknown channel {channel!r}; choose from: " + ", ".join(CHANNELS)
                )
            if value not in channels:
                channels.append(value)
        severity = str(item.get("min_severity") or "info").strip().lower()
        if severity not in SEVERITIES:
            raise AlertRoutingError("min_severity must be info, warning, or critical")
        if "in_app" not in channels:
            # Keep the visible record for every recipient; this is never a wake-up channel.
            channels.insert(0, "in_app")
        recipients.append({"name": name, "channels": channels, "min_severity": severity})
    quiet_raw = raw.get("quiet_hours") if isinstance(raw.get("quiet_hours"), Mapping) else {}
    quiet = {
        "enabled": bool(quiet_raw.get("enabled", False)),
        "start": _clean_time(quiet_raw.get("start", "22:00"), "quiet start"),
        "end": _clean_time(quiet_raw.get("end", "07:00"), "quiet end"),
    }
    escalation_raw = raw.get("escalation_minutes") if isinstance(raw.get("escalation_minutes"), Mapping) else {}
    escalation: Dict[str, int] = {}
    for level, default in (("critical", 5), ("warning", 30)):
        value = escalation_raw.get(level, default)
        if isinstance(value, bool) or not isinstance(value, int) or value < 1 or value > 1440:
            raise AlertRoutingError(f"escalation_minutes.{level} must be a whole number from 1 to 1440")
        escalation[level] = value
    return {
        "schema": 1,
        "recipients": recipients,
        "quiet_hours": quiet,
        "escalation_minutes": escalation,
        "quiet_hours_never_block_critical": True,
    }


def load_config(workspace: Any) -> Dict[str, Any]:
    path = _config_path(workspace)
    if not path.is_file():
        return validate_config(DEFAULT_CONFIG)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise AlertRoutingError(f"the alert routing file could not be read: {exc}") from None
    return validate_config(raw)


def save_config(workspace: Any, raw: Mapping[str, Any]) -> Dict[str, Any]:
    config = validate_config(raw)
    path = _config_path(workspace)
    try:
        ensure_private_dir(path.parent)
        write_private_text(path, json.dumps(config, indent=2, sort_keys=True) + "\n")
        harden_file(path)
    except OSError as exc:
        raise AlertRoutingError(f"could not save alert routing: {exc}") from None
    return config


def add_recipient(
    workspace: Any,
    name: str,
    channels: Sequence[str],
    *,
    min_severity: str = "info",
) -> Dict[str, Any]:
    config = load_config(workspace)
    clean_channels = [str(item or "").strip().lower() for item in channels if str(item or "").strip()]
    if not clean_channels:
        raise AlertRoutingError("give at least one channel: in_app, meshtastic, or local_network")
    recipients = list(config["recipients"])
    clean_name = _clean_name(name)
    recipients = [item for item in recipients if item["name"].casefold() != clean_name.casefold()]
    recipients.append({"name": clean_name, "channels": clean_channels, "min_severity": min_severity})
    return save_config(workspace, {**config, "recipients": recipients})


def configure_quiet_hours(workspace: Any, *, start: str, end: str, enabled: bool = True) -> Dict[str, Any]:
    config = load_config(workspace)
    updated = {**config, "quiet_hours": {"enabled": bool(enabled), "start": start, "end": end}}
    return save_config(workspace, updated)


def _is_quiet_time(quiet: Mapping[str, Any], now: datetime) -> bool:
    if not quiet.get("enabled"):
        return False
    start = quiet.get("start", "22:00")
    end = quiet.get("end", "07:00")
    current = now.strftime("%H:%M")
    if start <= end:
        return start <= current < end
    return current >= start or current < end


def _load_state(workspace: Any) -> Dict[str, Any]:
    path = _state_path(workspace)
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"schema": 1, "alerts": {}}
    except OSError as exc:
        raise AlertRoutingError(f"could not read alert routing state: {exc}. The file was left unchanged.") from None
    try:
        data = json.loads(raw)
    except ValueError:
        raise AlertRoutingError(
            "the alert routing state file is not valid JSON. It was left unchanged; restore it or move it aside before saving new alerts."
        ) from None
    if not isinstance(data, dict):
        raise AlertRoutingError("the alert routing state file is not a JSON object. It was left unchanged.")
    return data


def _save_state(workspace: Any, data: Mapping[str, Any]) -> None:
    path = _state_path(workspace)
    try:
        ensure_private_dir(path.parent)
        write_private_text(path, json.dumps(data, indent=2, sort_keys=True) + "\n")
        harden_file(path)
    except OSError as exc:
        raise AlertRoutingError(f"could not save alert routing state: {exc}") from None


def route_alert(
    alert: Mapping[str, Any],
    config: Mapping[str, Any],
    *,
    now: Optional[datetime] = None,
    acknowledged: bool = False,
) -> Dict[str, Any]:
    """Return the plain delivery plan for one alert. Critical and safety alerts are never held back by quiet hours."""
    moment = now or datetime.now(timezone.utc)
    severity = str(alert.get("severity") or "warning").strip().lower()
    if severity not in SEVERITIES:
        severity = "warning"
    key = str(alert.get("key") or "").strip()
    title = str(alert.get("title") or key or "Sensor alert")
    is_safety = key in SAFETY_KEYS
    quiet_active = _is_quiet_time(config.get("quiet_hours") or {}, moment)
    never_block = severity == "critical" or is_safety
    deliveries: List[Dict[str, Any]] = []
    suppressed: List[Dict[str, Any]] = []
    for recipient in config.get("recipients") or []:
        name = str(recipient.get("name") or "Local user")
        min_sev = str(recipient.get("min_severity") or "info")
        if SEVERITY_RANK[severity] < SEVERITY_RANK.get(min_sev, 0):
            suppressed.append(
                {
                    "recipient": name,
                    "channel": "all",
                    "reason": f"recipient only receives {min_sev} and above",
                }
            )
            continue
        for channel in recipient.get("channels") or []:
            if channel == "in_app":
                deliveries.append(
                    {
                        "recipient": name,
                        "channel": channel,
                        "woken": False,
                        "reason": "in-app record always shows every alert",
                    }
                )
                continue
            if quiet_active and not never_block:
                suppressed.append(
                    {
                        "recipient": name,
                        "channel": channel,
                        "reason": "quiet hours hold back non-critical delivery; the in-app record still shows it",
                    }
                )
                continue
            deliveries.append(
                {
                    "recipient": name,
                    "channel": channel,
                    "woken": True,
                    "reason": (
                        "critical alert: quiet hours never block it"
                        if quiet_active and severity == "critical"
                        else "safety alert: quiet hours never block it"
                        if quiet_active and is_safety
                        else "recipient chose this channel for this severity"
                    ),
                }
            )
    in_app = [item for item in deliveries if item["channel"] == "in_app"]
    if not in_app:
        deliveries.append(
            {
                "recipient": "Local user",
                "channel": "in_app",
                "woken": False,
                "reason": "in-app record always shows every alert",
            }
        )
    escalation = (config.get("escalation_minutes") or {}).get(severity)
    return {
        "alert": {"key": key, "title": title, "severity": severity, "safety": is_safety},
        "severity": severity,
        "quiet_hours_active": quiet_active,
        "critical_never_suppressed": severity == "critical",
        "safety_never_suppressed": is_safety,
        "plan_only": True,
        "acknowledged": bool(acknowledged),
        "deliveries": deliveries,
        "suppressed": suppressed,
        "woken_recipients": sorted({item["recipient"] for item in deliveries if item.get("woken")}),
        "escalation_minutes": int(escalation) if escalation else 0,
        "escalation_note": (
            f"Escalation plan only: if nobody acknowledges within {escalation} minutes, the plan marks the alert to be sent again to all configured channels. OffGrid does not send messages itself."
            if escalation
            else "No escalation is set for this severity."
        ),
    }


def record_alert(
    workspace: Any,
    alert: Mapping[str, Any],
    *,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Route an alert and store its unacknowledged entry in the local state."""
    config = load_config(workspace)
    moment = now or datetime.now(timezone.utc)
    plan = route_alert(alert, config, now=moment)
    state = _load_state(workspace)
    alerts = state.setdefault("alerts", {})
    base_id = str(alert.get("id") or f"{plan['alert']['key'] or 'alert'}-{moment.strftime('%Y%m%dT%H%M%SZ')}")
    alert_id = base_id
    suffix = 2
    while alert_id in alerts:
        alert_id = f"{base_id}-{suffix}"
        suffix += 1
    alerts[alert_id] = {
        "id": alert_id,
        "key": plan["alert"]["key"],
        "title": plan["alert"]["title"],
        "severity": plan["severity"],
        "recorded_at": moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "acknowledged": False,
        "acknowledged_by": "",
        "acknowledged_at": "",
        "plan": plan,
    }
    state["alerts"] = alerts
    _save_state(workspace, state)
    return {"id": alert_id, **plan}


def acknowledge_alert(workspace: Any, alert_id: str, member: str) -> Dict[str, Any]:
    state = _load_state(workspace)
    alerts = state.get("alerts") if isinstance(state.get("alerts"), Mapping) else {}
    entry = alerts.get(alert_id)
    if not isinstance(entry, dict):
        raise AlertRoutingError(f"no recorded alert with id {alert_id!r}")
    entry["acknowledged"] = True
    entry["acknowledged_by"] = _clean_name(member)
    entry["acknowledged_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    _save_state(workspace, state)
    return dict(entry)


def escalation_status(
    workspace: Any,
    *,
    now: Optional[datetime] = None,
    reminder_after_minutes: int = 5,
) -> List[Dict[str, Any]]:
    """List recorded alerts that need an escalation reminder, without sending anything."""
    moment = now or datetime.now(timezone.utc)
    state = _load_state(workspace)
    alerts = state.get("alerts") if isinstance(state.get("alerts"), Mapping) else {}
    out: List[Dict[str, Any]] = []
    for entry in alerts.values():
        if not isinstance(entry, Mapping) or entry.get("acknowledged"):
            continue
        created = str(entry.get("recorded_at") or "")
        try:
            started = datetime.strptime(created, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        elapsed = (moment - started).total_seconds() / 60.0
        plan = entry.get("plan") if isinstance(entry.get("plan"), Mapping) else {}
        delay = int(plan.get("escalation_minutes") or reminder_after_minutes)
        if elapsed >= delay:
            out.append(
                {
                    "id": entry.get("id"),
                    "title": entry.get("title"),
                    "severity": entry.get("severity"),
                    "elapsed_minutes": round(elapsed, 1),
                    "escalation_minutes": delay,
                    "next_step": "Acknowledge the alert or send the escalation reminder to all configured channels.",
                }
            )
    return out


def describe_routes(config: Mapping[str, Any]) -> List[str]:
    """Plain summary of who will be woken up for what."""
    quiet = config.get("quiet_hours") or {}
    escalation = config.get("escalation_minutes") or {}
    lines = ["Who gets which alert (local delivery plan; OffGrid does not send messages itself):"]
    for recipient in config.get("recipients") or []:
        channels = recipient.get("channels") or []
        wake_channels = [CHANNEL_WORDS.get(ch, ch) for ch in channels if ch != "in_app"]
        lines.append(
            f"  - {recipient.get('name')}: plan includes {recipient.get('min_severity')} and above. "
            f"In-app record: yes. Planned wake channels: "
            + (", ".join(wake_channels) if wake_channels else "in-app only (no wake-up channel)")
        )
    lines.append("")
    if quiet.get("enabled"):
        lines.append(
            f"Quiet hours: {quiet.get('start')} to {quiet.get('end')}. "
            "Non-critical Meshtastic and local-network alerts wait until quiet hours end. "
            "The in-app record still shows them."
        )
    else:
        lines.append("Quiet hours: off.")
    lines.append(
        "Critical alerts: ALWAYS kept in the delivery plan for every configured channel. "
        "Quiet hours never suppress a critical or safety alert. "
        if config.get("quiet_hours_never_block_critical", True)
        else "Critical alerts: kept in the in-app record."
    )
    lines.append(
        "Safety alerts (smoke, carbon monoxide, propane, flood, dust storm, fall): "
        "quiet hours never hold them back."
    )
    lines.append(
        f"Escalation plan if unacknowledged: critical after {escalation.get('critical', 5)} minutes, "
        f"warning after {escalation.get('warning', 30)} minutes. "
        "The plan then marks the same alert for all configured channels; it never hides it."
    )
    lines.append(
        "PLAN ONLY: OffGrid writes and records this delivery plan. It does not send radio or network messages by itself."
    )
    lines.append(
        "A radio alert is not a substitute for emergency services. For a critical alert, call "
        "local emergency services if anyone is in danger."
    )
    return lines


def format_plan(plan: Mapping[str, Any]) -> List[str]:
    alert = plan.get("alert") or {}
    lines = [
        f"Alert routing plan (not sent by OffGrid): {alert.get('title', 'Alert')} [{str(plan.get('severity', 'warning')).upper()}]",
        "  Deliveries planned:",
    ]
    for item in plan.get("deliveries") or []:
        lines.append(
            f"    - {item['recipient']} via {CHANNEL_WORDS.get(item['channel'], item['channel'])}"
            + (" (wake channel planned)" if item.get("woken") else " (visible record only)")
            + f": {item.get('reason', '')}"
        )
    if plan.get("suppressed"):
        lines.append("  Held back:")
        for item in plan["suppressed"]:
            lines.append(f"    - {item['recipient']} via {CHANNEL_WORDS.get(item['channel'], item['channel'])}: {item.get('reason', '')}")
    if plan.get("quiet_hours_active"):
        lines.append("  Quiet hours are active. Critical alerts are never suppressed; safety alerts are never suppressed.")
    lines.append("  " + str(plan.get("escalation_note", "")))
    return lines
