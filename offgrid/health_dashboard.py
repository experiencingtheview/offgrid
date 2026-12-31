"""One screen that answers: is everything OK?

Checks the RV Hub, sensors, battery/solar, Meshtastic mesh link, storage, last
backup, and last update. Each area is GREEN, YELLOW, or RED with a plain next
step when it is not GREEN. Every technical word has a plain definition.

The report is read-only. It does not start the hub, send a radio alert, make a
backup, download an update, or change any setting.
"""

from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from . import meshtastic
from .control_backup_schedule import BackupSchedule

DEFAULT_HUB_URL = "http://127.0.0.1:8787"
STATUS_WORDS = {"green": "GREEN", "yellow": "YELLOW", "red": "RED"}
DEFINITIONS = {
    "hub": "The local RV Hub program that collects sensor readings and runs the RV controls.",
    "sensors": "The devices that measure smoke, carbon monoxide, propane, water leaks, tanks, temperature, and power.",
    "mesh link": "Your own Meshtastic radio nodes that can carry an alert to a phone or another node.",
    "storage": "Free space on the disk that holds OffGrid and your data.",
    "backup": "An encrypted copy of your data that you can restore.",
    "update": "A newer version of OffGrid that you choose to download and install.",
    "simulated": "Fake data from the built-in demo, not real sensor readings.",
}
BACKUP_STALE_DAYS = 30
BACKUP_VERIFY_STALE_DAYS = 30
GREEN_FREE_GB = 5.0
YELLOW_FREE_GB = 1.0
YELLOW_BATTERY_PCT = 20.0
RED_BATTERY_PCT = 10.0
YELLOW_BATTERY_TEMP_F = 110.0
RED_BATTERY_TEMP_F = 120.0


def _item(
    ident: str,
    label: str,
    status: str,
    detail: str,
    next_step: str = "",
    data: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    if status not in STATUS_WORDS:
        status = "yellow"
    out: Dict[str, Any] = {
        "id": ident,
        "label": label,
        "status": status,
        "status_word": STATUS_WORDS[status],
        "detail": detail,
        "next_step": "" if status == "green" else (next_step or "Review this check."),
    }
    if data:
        out["data"] = dict(data)
    return out


def _hub_and_sensors(
    workspace: Any,
    hub_url: str,
    hub_token: str,
    reader: Callable[..., Dict[str, Any]],
) -> tuple:
    if not hub_url:
        hub = _item(
            "hub",
            "RV Hub",
            "yellow",
            "The RV Hub was not checked because no hub URL was given.",
            "Pass --hub-url http://127.0.0.1:8787 after starting the RV Hub, or start the hub first.",
        )
        sensors = _item(
            "sensors",
            "Sensors",
            "yellow",
            "Sensors were not checked because the hub was not checked.",
            "Check the hub first, then run this health check again.",
        )
        return hub, sensors, None
    try:
        state = reader(hub_url, token=hub_token)
    except meshtastic.MeshtasticError as exc:
        return (
            _item(
                "hub",
                "RV Hub",
                "red",
                f"The RV Hub did not answer: {exc}",
                "Start the RV Hub on this computer, or check --hub-url and --hub-token-env.",
            ),
            _item(
                "sensors",
                "Sensors",
                "red",
                "Sensor status is unknown because the hub did not answer.",
                "Fix the hub connection first, then run this check again.",
            ),
            None,
        )
    if not isinstance(state, Mapping):
        return (
            _item("hub", "RV Hub", "red", "The hub returned an unexpected answer.", "Check that the hub is the OffGrid RV Hub, then run this check again."),
            _item("sensors", "Sensors", "red", "Sensor status is unknown.", "Fix the hub first."),
            None,
        )
    simulated = state.get("simulated") is True
    hub_note = "SIMULATED hub data (fake demo, not real sensors)." if simulated else "The hub answered on this computer."
    hub = _item(
        "hub",
        "RV Hub",
        "yellow" if simulated else "green",
        "The hub is in SIMULATED mode, so readings are fake." if simulated else hub_note,
        "Connect a real hardware adapter before relying on hub readings.",
        {"simulated": simulated},
    )

    alerts = state.get("alerts") if isinstance(state.get("alerts"), list) else []
    critical = [a for a in alerts if isinstance(a, Mapping) and str(a.get("severity", "")).lower() == "critical"]
    safety = state.get("safety") if isinstance(state.get("safety"), Mapping) else {}
    connected_map = safety.get("connected") if isinstance(safety.get("connected"), Mapping) else {}
    expected = ("smoke", "co", "propaneLeak", "waterLeak")
    connected = sum(1 for key in expected if bool(connected_map.get(key)))
    if critical:
        title = str(critical[0].get("title") or critical[0].get("key") or "critical alert")
        sensors = _item(
            "sensors",
            "Sensors",
            "red",
            f"The hub reports a critical alert: {title}."
            + (" SIMULATED data." if simulated else ""),
            "Open the alert and follow its safety step. Call local emergency services if anyone is in danger.",
            {"critical_alerts": len(critical), "connected_safety_sensors": connected},
        )
    elif simulated:
        sensors = _item(
            "sensors",
            "Sensors",
            "yellow",
            "No real sensors are reporting because the hub is in SIMULATED mode.",
            "Connect a real hardware adapter, then run this check again.",
            {"simulated": True, "connected_safety_sensors": 0},
        )
    elif connected == 0:
        sensors = _item(
            "sensors",
            "Sensors",
            "red",
            "No smoke, CO, propane, or water-leak safety sensors are reporting.",
            "Connect the safety sensors. Keep working smoke and CO alarms in the RV even when the hub is offline.",
            {"connected_safety_sensors": 0},
        )
    elif connected < len(expected):
        sensors = _item(
            "sensors",
            "Sensors",
            "yellow",
            f"{connected} of {len(expected)} safety sensors are reporting.",
            "Connect the missing safety sensors, or check their wiring and adapter.",
            {"connected_safety_sensors": connected},
        )
    else:
        sensors = _item(
            "sensors",
            "Sensors",
            "green",
            "All four safety sensors are reporting and there is no critical alert.",
            data={"connected_safety_sensors": connected},
        )
    return hub, sensors, state


def _power_check(state: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    if not isinstance(state, Mapping):
        return _item(
            "battery_solar",
            "Battery and solar",
            "yellow",
            "Battery and solar were not checked because the hub was not checked.",
            "Check the hub first, then run this health check again.",
        )
    power = state.get("power") if isinstance(state.get("power"), Mapping) else {}
    battery = power.get("batteryPct")
    solar = power.get("solarW")
    temp = power.get("batteryTempF")
    simulated = state.get("simulated") is True
    if not isinstance(battery, (int, float)):
        return _item(
            "battery_solar",
            "Battery and solar",
            "yellow",
            "The hub did not report a battery percentage.",
            "Check the battery sensor wiring or adapter, then run this check again.",
        )
    pct = float(battery)
    if isinstance(temp, (int, float)) and float(temp) >= RED_BATTERY_TEMP_F:
        return _item(
            "battery_solar",
            "Battery and solar",
            "red",
            f"Battery temperature is {float(temp):.0f} F, which is too hot."
            + (" SIMULATED data." if simulated else ""),
            "Stop charging and inspect the battery bank with a qualified person.",
            {"batteryPct": pct, "solarW": solar, "batteryTempF": temp},
        )
    if pct <= RED_BATTERY_PCT:
        status, word, step = "red", "at or below 10%", "Shed loads or connect shore power now. Start the generator only in a safe, ventilated place."
    elif pct <= YELLOW_BATTERY_PCT:
        status, word, step = "yellow", "at or below 20%", "Reduce loads, add solar or shore power, or run the generator safely."
    elif isinstance(temp, (int, float)) and float(temp) >= YELLOW_BATTERY_TEMP_F:
        status, word, step = "yellow", "warm", "Reduce charging or improve ventilation, and check the battery temperature sensor."
    else:
        status, word, step = "green", "", ""
    detail = f"Battery is {pct:.0f}%"
    if isinstance(solar, (int, float)):
        detail += f", solar is making {float(solar):.0f} W"
    if word:
        detail += f"; battery is {word}."
    else:
        detail += "."
    if simulated:
        detail += " SIMULATED data."
    return _item(
        "battery_solar",
        "Battery and solar",
        status,
        detail,
        step,
        {"batteryPct": pct, "solarW": solar, "batteryTempF": temp, "simulated": simulated},
    )


def _mesh_check(workspace: Any, gateway: str = "") -> Dict[str, Any]:
    try:
        status = meshtastic.bridge_status(workspace, gateway)
    except meshtastic.MeshtasticError as exc:
        return _item(
            "mesh_link",
            "Mesh link",
            "red",
            f"The Meshtastic alert bridge could not be checked: {exc}",
            "Run offgrid meshtastic setup-channel with a private key file, then check again.",
        )
    if status.get("channel_error"):
        return _item(
            "mesh_link",
            "Mesh link",
            "red",
            f"The alert channel file could not be read: {status['channel_error']}",
            "Run offgrid meshtastic setup-channel again to save a fresh private channel.",
        )
    channel = status.get("channel")
    if not channel:
        return _item(
            "mesh_link",
            "Mesh link",
            "yellow",
            "No private Meshtastic alert channel is saved.",
            "Run: offgrid meshtastic setup-channel --channel-name alerts --key-file PRIVATE_KEY_FILE",
        )
    if channel.get("public"):
        return _item(
            "mesh_link",
            "Mesh link",
            "yellow",
            "The alert channel is the public LongFast channel (bonus only, anyone in range can read it).",
            "Use a private channel and key for alerts: offgrid meshtastic setup-channel --channel-name alerts --key-file PRIVATE_KEY_FILE",
            {"channel": channel.get("name"), "public": True},
        )
    if gateway:
        if status.get("gateway_loopback"):
            return _item(
                "mesh_link",
                "Mesh link",
                "green",
                f"Private alert channel '{channel.get('name')}' is saved and the local gateway URL is on this computer.",
                data={"channel": channel.get("name"), "gateway": gateway, "public": False},
            )
        return _item(
            "mesh_link",
            "Mesh link",
            "yellow",
            f"Private channel '{channel.get('name')}' is saved, but the gateway URL is not a local loopback address, so send will refuse it.",
            "Use a local gateway URL such as http://127.0.0.1:8788/send.",
            {"channel": channel.get("name"), "gateway": gateway},
        )
    return _item(
        "mesh_link",
        "Mesh link",
        "yellow",
        f"Private alert channel '{channel.get('name')}' is saved, but no local gateway URL was checked.",
        "Pass --gateway http://127.0.0.1:8788/send when your gateway is running. Coverage depends only on nodes you own.",
        {"channel": channel.get("name"), "public": False},
    )


def _storage_check(workspace: Any) -> Dict[str, Any]:
    root = Path(workspace).expanduser()
    target = root if root.exists() else Path(".")
    try:
        usage = shutil.disk_usage(target)
    except OSError as exc:
        return _item(
            "storage",
            "Storage",
            "yellow",
            f"Free disk space could not be checked: {exc}",
            "Check that the OffGrid folder is on a connected disk.",
        )
    free_gb = usage.free / (1024 ** 3)
    if free_gb < YELLOW_FREE_GB:
        status = "red"
        step = "Free space on this disk now, or move OffGrid data to a disk with more room. Do not delete a backup or the only copy of your data."
    elif free_gb < GREEN_FREE_GB:
        status = "yellow"
        step = "Plan to free space soon, or move large files to another disk."
    else:
        status = "green"
        step = ""
    return _item(
        "storage",
        "Storage",
        status,
        f"{free_gb:.1f} GB free on the disk that holds OffGrid.",
        step,
        {"free_gb": round(free_gb, 1), "total_gb": round(usage.total / (1024 ** 3), 1)},
    )


def _backup_check(workspace: Any, now: Optional[float] = None) -> Dict[str, Any]:
    try:
        status = BackupSchedule(workspace).status()
    except Exception as exc:  # noqa: BLE001 - keep the health screen working
        return _item(
            "last_backup",
            "Last backup",
            "yellow",
            f"The backup schedule could not be checked: {exc}",
            "Open the backup schedule, or run: offgrid data-safety backup BACKUP_FILE --passphrase-file FILE",
        )
    count = int(status.get("backup_count") or 0)
    if count == 0:
        return _item(
            "last_backup",
            "Last backup",
            "yellow",
            "No scheduled backup file was found.",
            "Run: offgrid data-safety backup BACKUP_FILE --passphrase-file FILE",
        )
    latest_at = str(status.get("last_backup_at") or "")
    days = _age_days(latest_at, now)
    if status.get("due"):
        return _item(
            "last_backup",
            "Last backup",
            "yellow",
            f"The newest scheduled backup is {days if days is not None else 'of unknown age'} day(s) old and a backup is due.",
            "Run a new encrypted backup and restore drill: offgrid data-safety backup BACKUP_FILE --passphrase-file FILE",
            {"backup_count": count, "last_backup_at": latest_at, "due": True},
        )
    if days is not None and days >= BACKUP_STALE_DAYS:
        return _item(
            "last_backup",
            "Last backup",
            "yellow",
            f"The newest scheduled backup is {days} day(s) old.",
            "Run a new encrypted backup and restore drill.",
            {"backup_count": count, "last_backup_at": latest_at, "age_days": days},
        )
    if status.get("verification_warning"):
        return _item(
            "last_backup",
            "Last backup",
            "yellow",
            str(status.get("verification_warning")),
            "Run: offgrid data-safety drill BACKUP_FILE --passphrase-file FILE",
            {"backup_count": count, "last_backup_at": latest_at},
        )
    return _item(
        "last_backup",
        "Last backup",
        "green",
        f"{count} scheduled backup file(s) found; newest is {days if days is not None else 'recent'} day(s) old and verified.",
        data={"backup_count": count, "last_backup_at": latest_at},
    )


def _age_days(stamp: str, now: Optional[float] = None) -> Optional[int]:
    if not stamp:
        return None
    try:
        parsed = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    import time

    current = time.time() if now is None else float(now)
    return max(0, int((current - parsed.timestamp()) // 86400))


def _update_check(workspace: Any) -> Dict[str, Any]:
    path = Path(workspace).expanduser() / ".offgrid" / "update-manager" / "state.json"
    data: Optional[Mapping[str, Any]] = None
    try:
        if path.is_file():
            import json

            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                data = raw
    except (OSError, ValueError):
        data = None
    if data is None:
        return _item(
            "last_update",
            "Last update",
            "yellow",
            "No update check is recorded.",
            "Run: offgrid update check --source UPDATE_SOURCE (or --offline to see the saved status).",
        )
    last = data.get("last_result") if isinstance(data.get("last_result"), Mapping) else {}
    status_value = str(last.get("status") or "")
    checked_at = str(data.get("last_check_at") or "")
    if status_value == "offline":
        return _item(
            "last_update",
            "Last update",
            "yellow",
            f"The last update check was offline at {checked_at}. You are running version {data.get('current_version', 'unknown')}.",
            "Run offgrid update check --source UPDATE_SOURCE when online. Offline use still works.",
            {"last_check_at": checked_at, "status": "offline", "current_version": data.get("current_version")},
        )
    if status_value == "update_available":
        return _item(
            "last_update",
            "Last update",
            "yellow",
            f"Update {last.get('latest_version') or 'available'} is available ({last.get('size_human') or 'size unknown'}). You choose when to download it.",
            "Run: offgrid update download --source UPDATE_SOURCE, then offgrid update apply --install-dir APP_FOLDER",
            {"last_check_at": checked_at, "status": status_value, "latest_version": last.get("latest_version")},
        )
    if status_value == "error":
        return _item(
            "last_update",
            "Last update",
            "yellow",
            f"The last update check failed: {last.get('detail') or 'unknown error'}",
            "Check the update source and trusted release key, then run offgrid update check again.",
            {"last_check_at": checked_at, "status": status_value},
        )
    if status_value == "current":
        return _item(
            "last_update",
            "Last update",
            "green",
            f"You are current on version {last.get('current_version') or data.get('current_version') or 'unknown'} (checked {checked_at}).",
            data={"last_check_at": checked_at, "status": status_value},
        )
    return _item(
        "last_update",
        "Last update",
        "yellow",
        "The saved update state has no clear status.",
        "Run: offgrid update check --source UPDATE_SOURCE",
    )


def build_health_report(
    config: Any,
    workspace: Any = ".",
    *,
    hub_url: str = DEFAULT_HUB_URL,
    hub_token: str = "",
    gateway: str = "",
    auto_hub: bool = False,
    hub_reader: Optional[Callable[..., Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Return one plain health report with GREEN/YELLOW/RED checks."""
    root = Path(workspace).expanduser()
    url = str(hub_url or "").strip()
    if auto_hub and not url:
        url = DEFAULT_HUB_URL
    reader = hub_reader or meshtastic.read_hub_state
    hub, sensors, state = _hub_and_sensors(root, url, hub_token, reader)
    checks = [
        hub,
        sensors,
        _power_check(state),
        _mesh_check(root, gateway),
        _storage_check(root),
        _backup_check(root),
        _update_check(root),
    ]
    counts = {"green": 0, "yellow": 0, "red": 0}
    for item in checks:
        counts[item["status"]] += 1
    if counts["red"] > 0:
        overall = "red"
        headline = "Something needs action now."
    elif counts["yellow"] > 0:
        overall = "yellow"
        headline = "Some checks need attention."
    else:
        overall = "green"
        headline = "Everything is OK."
    next_steps = [f"{item['label']}: {item['next_step']}" for item in checks if item["status"] != "green" and item["next_step"]]
    return {
        "title": "OffGrid health check",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "overall": overall,
        "overall_word": STATUS_WORDS[overall],
        "headline": headline,
        "next_step": next_steps[0] if next_steps else "No action needed. Run this check again after changes.",
        "counts": counts,
        "checks": checks,
        "definitions": dict(DEFINITIONS),
        "note": "This check is read-only. It does not start the hub, send alerts, make backups, or install updates.",
    }


def format_health_report(report: Mapping[str, Any]) -> List[str]:
    overall = str(report.get("overall", "yellow"))
    lines = [
        f"OffGrid health check: {STATUS_WORDS.get(overall, overall)} - {report.get('headline', '')}",
        f"  Checked: {report.get('generated_at', '')}",
        f"  Next step: {report.get('next_step', '')}",
        "",
    ]
    for item in report.get("checks") or []:
        lines.append(f"[{item.get('status_word', 'YELLOW')}] {item.get('label', '')}: {item.get('detail', '')}")
        if item.get("next_step"):
            lines.append(f"        Next step: {item['next_step']}")
    lines.append("")
    lines.append("Plain words:")
    for term, meaning in (report.get("definitions") or {}).items():
        lines.append(f"  - {term}: {meaning}")
    lines.append("")
    lines.append(str(report.get("note") or ""))
    return lines
