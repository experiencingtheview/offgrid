"""Freeze and leak guardian: watch temperature and water, alert, close the valve.

The guardian reads a temperature sensor and a water leak sensor from the normal
OffGrid device registry (``.offgrid/devices.json``), raises plain-language
alerts in steps, and can close a water valve after a leak is confirmed.  A
person can always pause automatic valve moves with a manual override.  Every
alert, decision and valve move is written to the local action record.

Safety limits, stated plainly:

* This is an operator helper, not a safety-rated controller.  Keep your own
  freeze protection and leak detection in place.
* Thresholds are conservative OffGrid defaults that warn before freezing.
  They are not a manufacturer's setting.
* The automatic valve close is only used when it is explicitly configured.
  If the valve cannot be closed, the guardian says so and tells you to close
  the main valve by hand.
* Every check and test here uses the built-in device simulator.  No real
  sensor or valve hardware has been tested or is claimed.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from .field_log import FieldLogError, record as log_record
from .private_state import (
    iso_stamp,
    parse_iso_stamp,
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
CONFIG_FILE = "guardian.json"
STATE_FILE = "guardian-state.json"
SCHEMA_VERSION = 1

LEVEL_RANK = {"none": 0, "notice": 1, "warning": 2, "critical": 3}

# Conservative defaults: warn at 5 C (41 F) and call freeze danger at 2 C
# (36 F).  Water freezes at 0 C (32 F), so both give time to act first.
DEFAULT_FREEZE_WARNING_C = 5.0
DEFAULT_FREEZE_CRITICAL_C = 2.0
DEFAULT_CONFIRM_READINGS = 2
MAX_CONFIRM_READINGS = 10
MAX_OVERRIDE_MINUTES = 7 * 24 * 60

THRESHOLD_SOURCES: Tuple[Dict[str, str], ...] = (
    {
        "claim": "Water in pipes can freeze at 32 F (0 C).",
        "source": "FEMA, Preventing and Thawing Frozen Pipes",
    },
    {
        "claim": (
            "Keep indoor temperatures at 55 F (about 13 C) or higher during a "
            "freeze and let a faucet drip when it is very cold."
        ),
        "source": "FEMA and American Red Cross, cold weather pipe guidance",
    },
    {
        "claim": (
            "OffGrid's frost warning is 5 C (41 F) and freeze danger is 2 C "
            "(36 F). These are earlier than freezing on purpose."
        ),
        "source": "OffGrid conservative default, not a manufacturer limit",
    },
    {
        "claim": (
            "Any active leak sensor reading is treated as an emergency. Close "
            "the main water valve only if you can reach it safely."
        ),
        "source": "FEMA and American Red Cross, water damage guidance",
    },
)

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")


class GuardianError(ValueError):
    """A guardian setting or action was not valid."""


def _slug(value: Any, label: str) -> str:
    text = str(value or "").strip().lower()
    text = re.sub(r"[^a-z0-9_.-]+", "-", text).strip("-.")
    if not text or not _SLUG_RE.match(text) or ".." in text:
        raise GuardianError(
            f"{label} must be a short name using letters, digits, '.', '-' or '_'"
        )
    return text


def _number(value: Any, label: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool):
        raise GuardianError(f"{label} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise GuardianError(f"{label} must be a number") from None
    if number != number or number < minimum or number > maximum:
        raise GuardianError(f"{label} must be between {minimum:g} and {maximum:g}")
    return number


def _device_config() -> SimpleNamespace:
    return SimpleNamespace(
        devices_file=".offgrid/devices.json",
        device_policy="",
        device_timeout=2,
        allow_dangerous_devices=False,
        devices_audit=".offgrid/devices-audit.jsonl",
    )


def _as_bool(value: Any) -> Optional[bool]:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value in (0, 1):
            return bool(value)
        return None
    text = str(value or "").strip().lower()
    if text in ("1", "on", "true", "yes", "wet", "leak", "detected", "open"):
        return True
    if text in ("0", "off", "false", "no", "dry", "clear", "closed"):
        return False
    return None


def _config_path(root: Path) -> Path:
    return root / STATE_DIRECTORY / CONFIG_FILE


def _state_path(root: Path) -> Path:
    return root / STATE_DIRECTORY / STATE_FILE


def load_config(root: Path) -> Optional[Dict[str, Any]]:
    raw = read_private_json(root, _config_path(root))
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return None
    return dict(raw)


def load_state(root: Path) -> Dict[str, Any]:
    raw = read_private_json(root, _state_path(root))
    state: Dict[str, Any] = {
        "override": False,
        "override_until": "",
        "override_note": "",
        "leak_streak": 0,
        "alert_level": "none",
        "valve_state": "unknown",
        "last_run_at": "",
        "temperature_c": None,
        "leak": None,
    }
    if isinstance(raw, Mapping) and raw.get("version") == SCHEMA_VERSION:
        for key in state:
            if key in raw:
                state[key] = raw[key]
    try:
        state["leak_streak"] = max(0, int(state.get("leak_streak") or 0))
    except (TypeError, ValueError):
        state["leak_streak"] = 0
    if state.get("alert_level") not in LEVEL_RANK:
        state["alert_level"] = "none"
    return state


def _save_state(root: Path, state: Mapping[str, Any]) -> None:
    path = _state_path(root)
    if not safe_state_path(root, path):
        raise GuardianError("the guardian state path is not safe to write")
    payload = dict(state)
    payload["version"] = SCHEMA_VERSION
    write_private_json(
        root,
        path,
        payload,
        error_cls=GuardianError,
        invalid_message="the guardian state path is not safe to write",
        failure_prefix="the guardian state could not be saved",
    )


def _log(root: Path, category: str, title: str, detail: str, **meta: Any) -> None:
    try:
        log_record(root, category, "guardian", title, detail, meta=meta)
    except FieldLogError:
        pass


def configure(
    root: Any,
    *,
    device: str,
    temperature_point: str = "",
    leak_point: str = "",
    valve_point: str = "",
    auto_shutoff: bool = True,
    confirm_readings: int = DEFAULT_CONFIRM_READINGS,
    enabled: bool = True,
    freeze_warning_c: float = DEFAULT_FREEZE_WARNING_C,
    freeze_critical_c: float = DEFAULT_FREEZE_CRITICAL_C,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    """Save the guardian setup for one device in the local device registry."""
    ws = Path(root).expanduser()
    device_name = _slug(device, "device")
    temp = _slug(temperature_point, "temperature point") if temperature_point else ""
    leak = _slug(leak_point, "leak point") if leak_point else ""
    valve = _slug(valve_point, "valve point") if valve_point else ""
    if not temp and not leak:
        raise GuardianError("choose a temperature point, a leak point, or both")
    if isinstance(confirm_readings, bool):
        raise GuardianError("confirm readings must be a whole number")
    try:
        confirm = int(confirm_readings)
    except (TypeError, ValueError):
        raise GuardianError("confirm readings must be a whole number") from None
    if confirm < 1 or confirm > MAX_CONFIRM_READINGS:
        raise GuardianError(
            f"confirm readings must be between 1 and {MAX_CONFIRM_READINGS}"
        )
    warning = _number(freeze_warning_c, "frost warning temperature", -40.0, 20.0)
    critical = _number(freeze_critical_c, "freeze danger temperature", -40.0, 20.0)
    if critical >= warning:
        raise GuardianError(
            "the freeze danger temperature must be lower than the frost warning temperature"
        )
    config = {
        "version": SCHEMA_VERSION,
        "enabled": bool(enabled),
        "device": device_name,
        "temperature_point": temp,
        "leak_point": leak,
        "valve_point": valve,
        "auto_shutoff": bool(auto_shutoff),
        "confirm_readings": confirm,
        "freeze_warning_c": warning,
        "freeze_critical_c": critical,
        "updated_at": utc_stamp(clock),
    }
    path = _config_path(ws)
    if not safe_state_path(ws, path):
        raise GuardianError("the guardian config path is not safe to write")
    write_private_json(
        ws,
        path,
        config,
        error_cls=GuardianError,
        invalid_message="the guardian config path is not safe to write",
        failure_prefix="the guardian config could not be saved",
    )
    _log(
        ws,
        "action",
        "Guardian set up",
        f"Watching {device_name} "
        f"(temperature point: {temp or 'none'}, leak point: {leak or 'none'}, "
        f"valve point: {valve or 'none'}, auto shutoff: {'on' if auto_shutoff else 'off'}).",
    )
    return config


def set_enabled(
    root: Any, enabled: bool, *, clock: Optional[Callable[[], float]] = None
) -> Dict[str, Any]:
    ws = Path(root).expanduser()
    config = load_config(ws)
    if config is None:
        raise GuardianError("the guardian is not set up yet; run offgrid guardian setup first")
    config["enabled"] = bool(enabled)
    config["updated_at"] = utc_stamp(clock)
    path = _config_path(ws)
    if not safe_state_path(ws, path):
        raise GuardianError("the guardian config path is not safe to write")
    write_private_json(
        ws,
        path,
        config,
        error_cls=GuardianError,
        invalid_message="the guardian config path is not safe to write",
        failure_prefix="the guardian config could not be saved",
    )
    _log(
        ws,
        "action",
        "Guardian turned " + ("on" if enabled else "off"),
        "Automatic checks are now " + ("on." if enabled else "off."),
    )
    return config


def override_active(state: Mapping[str, Any], now: float) -> bool:
    """True while a manual override is on and has not expired."""
    if not state.get("override"):
        return False
    until = parse_iso_stamp(state.get("override_until"))
    if until is None:
        return True
    return now < until


def set_override(
    root: Any,
    on: bool,
    *,
    minutes: Optional[int] = None,
    note: str = "",
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    """Pause or resume automatic valve moves.  Alerts still work either way."""
    ws = Path(root).expanduser()
    state = load_state(ws)
    now = float(clock() if clock else time.time())
    if on:
        until = ""
        if minutes is not None:
            if isinstance(minutes, bool):
                raise GuardianError("minutes must be a whole number")
            try:
                mins = int(minutes)
            except (TypeError, ValueError):
                raise GuardianError("minutes must be a whole number") from None
            if mins < 1 or mins > MAX_OVERRIDE_MINUTES:
                raise GuardianError(
                    f"minutes must be between 1 and {MAX_OVERRIDE_MINUTES}"
                )
            until = iso_stamp(now + mins * 60)
        state["override"] = True
        state["override_until"] = until
        state["override_note"] = " ".join(str(note or "").split())[:200]
        detail = (
            "Automatic valve moves are paused"
            + (f" for {minutes} minute(s)" if minutes else " until you turn it off")
            + ". Alerts still show."
        )
        _log(ws, "action", "Manual override on", detail)
    else:
        state["override"] = False
        state["override_until"] = ""
        state["override_note"] = ""
        _log(ws, "action", "Manual override off", "Automatic valve moves are allowed again.")
    _save_state(ws, state)
    return {
        "override": state["override"],
        "override_until": state["override_until"],
        "override_note": state["override_note"],
    }


def _read_point(manager: Any, device: str, point: str) -> Tuple[Optional[Any], str]:
    if not point:
        return None, ""
    from .devices import DeviceError

    try:
        reading = manager.read(device, point)[0]
    except Exception as exc:  # noqa: BLE001 - an unknown reading is never a pass
        return None, str(exc)
    if not getattr(reading, "ok", False):
        return None, str(getattr(reading, "detail", "") or "no answer")
    return reading.value, ""


def _load_devices(root: Path) -> Tuple[Any, str]:
    from .devices import DeviceError, DeviceManager

    try:
        manager = DeviceManager(root, _device_config())
    except Exception as exc:  # noqa: BLE001
        return None, str(exc)
    if not manager.devices:
        return None, "no devices are set up in .offgrid/devices.json"
    return manager, ""


class Guardian:
    """One guardian for a workspace.  Pass *manager* to reuse a simulator."""

    def __init__(
        self,
        root: Any,
        *,
        clock: Optional[Callable[[], float]] = None,
        manager: Any = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock
        self.manager = manager

    def _now(self, now: Any = None) -> float:
        if now is not None:
            return float(now)
        if self.clock is not None:
            return float(self.clock())
        return time.time()

    def status(self) -> Dict[str, Any]:
        config = load_config(self.root)
        state = load_state(self.root)
        now = self._now()
        active = override_active(state, now)
        return {
            "configured": config is not None,
            "enabled": bool(config.get("enabled")) if config else False,
            "config": config,
            "state": state,
            "override": active,
            "thresholds": {
                "freeze_warning_c": (config or {}).get(
                    "freeze_warning_c", DEFAULT_FREEZE_WARNING_C
                ),
                "freeze_critical_c": (config or {}).get(
                    "freeze_critical_c", DEFAULT_FREEZE_CRITICAL_C
                ),
                "confirm_readings": (config or {}).get(
                    "confirm_readings", DEFAULT_CONFIRM_READINGS
                ),
                "auto_shutoff": bool((config or {}).get("auto_shutoff", False)),
            },
            "sources": [dict(item) for item in THRESHOLD_SOURCES],
            "hardware_note": (
                "Tested against the built-in sensor simulator only. "
                "No real sensor or valve hardware has been tested."
            ),
        }

    def run_once(self, *, now: Any = None) -> Dict[str, Any]:
        """Read the sensors once, alert, and close the valve if needed."""
        config = load_config(self.root)
        state = load_state(self.root)
        if config is None:
            return {
                "enabled": False,
                "level": "none",
                "alerts": [],
                "actions": [],
                "override": False,
                "message": (
                    "The guardian is not set up. Run: offgrid guardian setup "
                    "--device NAME --temperature-point POINT --leak-point POINT"
                ),
            }
        if not config.get("enabled"):
            return {
                "enabled": False,
                "level": "none",
                "alerts": [],
                "actions": [],
                "override": override_active(state, self._now(now)),
                "message": "The guardian is turned off. No checks were made.",
            }
        current = self._now(now)
        device = str(config.get("device") or "")
        temp_point = str(config.get("temperature_point") or "")
        leak_point = str(config.get("leak_point") or "")
        valve_point = str(config.get("valve_point") or "")
        warning_c = float(config.get("freeze_warning_c", DEFAULT_FREEZE_WARNING_C))
        critical_c = float(config.get("freeze_critical_c", DEFAULT_FREEZE_CRITICAL_C))
        confirm = int(config.get("confirm_readings", DEFAULT_CONFIRM_READINGS))
        auto_shutoff = bool(config.get("auto_shutoff"))

        # Expire a timed manual override.
        actions: List[Dict[str, str]] = []
        alerts: List[Dict[str, str]] = []
        override = override_active(state, current)
        if state.get("override") and not override:
            state["override"] = False
            state["override_until"] = ""
            state["override_note"] = ""
            _log(
                self.root,
                "action",
                "Manual override ended",
                "The timed override ran out. Automatic valve moves are allowed again.",
            )
            actions.append(
                {
                    "type": "override",
                    "title": "Manual override ended",
                    "detail": "The timed override ran out.",
                }
            )

        manager = self.manager
        manager_error = ""
        if manager is None:
            manager, manager_error = _load_devices(self.root)

        temperature: Optional[float] = None
        temp_error = ""
        leak: Optional[bool] = None
        leak_error = ""
        valve_state = str(state.get("valve_state") or "unknown")
        if manager is None:
            if temp_point:
                temp_error = manager_error
            if leak_point:
                leak_error = manager_error
        else:
            if temp_point:
                raw_temp, temp_error = _read_point(manager, device, temp_point)
                if raw_temp is not None:
                    try:
                        temperature = float(raw_temp)
                        if temperature != temperature:
                            temperature = None
                            temp_error = "reading is not a number"
                    except (TypeError, ValueError):
                        temperature = None
                        temp_error = "reading is not a number"
            if leak_point:
                raw_leak, leak_error = _read_point(manager, device, leak_point)
                if raw_leak is not None:
                    leak = _as_bool(raw_leak)
                    if leak is None:
                        leak_error = "reading is not on or off"
            if valve_point:
                raw_valve, valve_err = _read_point(manager, device, valve_point)
                if raw_valve is not None:
                    bit = _as_bool(raw_valve)
                    if bit is not None:
                        valve_state = "open" if bit else "closed"
                elif not valve_err:
                    valve_state = valve_state or "unknown"

        # Build alerts.
        if temp_point and temperature is None:
            alerts.append(
                {
                    "level": "warning",
                    "title": "Temperature sensor is not answering",
                    "detail": (
                        f"{device}.{temp_point} gave no reading"
                        + (f" ({temp_error})" if temp_error else "")
                        + ". The temperature is unknown, not safe."
                    ),
                }
            )
        if leak_point and leak is None:
            alerts.append(
                {
                    "level": "warning",
                    "title": "Water leak sensor is not answering",
                    "detail": (
                        f"{device}.{leak_point} gave no reading"
                        + (f" ({leak_error})" if leak_error else "")
                        + ". Leak status is unknown, not dry."
                    ),
                }
            )
        if temperature is not None:
            shown_t = f"{temperature:g} C"
            if temperature <= critical_c:
                alerts.append(
                    {
                        "level": "critical",
                        "title": "Freeze danger",
                        "detail": (
                            f"It is {shown_t} at {device}.{temp_point} "
                            f"(freeze danger at {critical_c:g} C). Protect pipes now: "
                            "keep a faucet dripping, open cabinet doors, and add heat "
                            "only with a safe, vented heat source."
                        ),
                    }
                )
            elif temperature <= warning_c:
                alerts.append(
                    {
                        "level": "warning",
                        "title": "Frost warning",
                        "detail": (
                            f"It is {shown_t} at {device}.{temp_point} "
                            f"(frost warning at {warning_c:g} C). Keep the space warm "
                            "and watch for colder weather."
                        ),
                    }
                )
        if leak is True:
            alerts.append(
                {
                    "level": "critical",
                    "title": "Water leak detected",
                    "detail": (
                        f"{device}.{leak_point} reports water. Keep away from wet "
                        "electrical parts. Close the main water valve if you can "
                        "reach it safely."
                    ),
                }
            )

        level = "none"
        for alert in alerts:
            if LEVEL_RANK[alert["level"]] > LEVEL_RANK[level]:
                level = alert["level"]

        # Leak streak and valve logic.
        if leak is True:
            streak = int(state.get("leak_streak") or 0) + 1
        else:
            streak = 0
        valve_action = ""
        if leak is True and valve_point and streak >= confirm:
            if override:
                valve_action = "held_by_override"
                detail = (
                    "A water leak is confirmed, but manual override is on. "
                    "The water valve was not moved."
                )
                _log(self.root, "decision", "Valve not moved: manual override is on", detail)
                actions.append({"type": "decision", "title": "Valve not moved", "detail": detail})
            elif not auto_shutoff:
                valve_action = "auto_shutoff_off"
                detail = (
                    "A water leak is confirmed. Automatic valve shutoff is off, "
                    "so close the water valve by hand."
                )
                if state.get("alert_level") != "critical" or streak == confirm:
                    _log(self.root, "decision", "Automatic valve shutoff is off", detail)
                actions.append({"type": "decision", "title": "Valve not moved", "detail": detail})
            elif valve_state == "closed":
                valve_action = "already_closed"
                if streak == confirm:
                    detail = "A water leak is confirmed. The water valve is already closed."
                    _log(self.root, "decision", "Water valve already closed", detail)
                    actions.append(
                        {"type": "decision", "title": "Water valve already closed", "detail": detail}
                    )
            elif manager is None:
                valve_action = "close_failed"
                detail = (
                    "A water leak is confirmed, but the device list could not be "
                    f"read ({manager_error}). Close the main water valve by hand."
                )
                alerts.append(
                    {"level": "critical", "title": "Valve could not be closed", "detail": detail}
                )
                _log(self.root, "decision", "Valve could not be closed", detail)
                actions.append({"type": "decision", "title": "Valve could not be closed", "detail": detail})
            else:
                from .devices import DeviceError

                try:
                    result = manager.set(device, valve_point, False, source="guardian")
                except (DeviceError, Exception) as exc:  # noqa: BLE001
                    result = SimpleNamespace(
                        ok=False, confirmed=False, detail=str(exc)
                    )
                if result.ok and result.confirmed:
                    valve_state = "closed"
                    valve_action = "closed"
                    detail = (
                        "Closed the water valve after a confirmed water leak "
                        f"({streak} reading(s) in a row at {device}.{leak_point})."
                    )
                    _log(
                        self.root,
                        "action",
                        "Closed the water valve after a leak",
                        detail,
                        valve=device + "." + valve_point,
                    )
                    actions.append(
                        {"type": "action", "title": "Closed the water valve after a leak", "detail": detail}
                    )
                elif result.ok:
                    valve_action = "close_unconfirmed"
                    valve_state = "unknown"
                    detail = (
                        "The close command was accepted, but the valve did not "
                        "confirm it is closed. Close the main water valve by hand."
                    )
                    alerts.append(
                        {"level": "critical", "title": "Valve did not confirm it closed", "detail": detail}
                    )
                    _log(self.root, "decision", "Valve did not confirm it closed", detail)
                    actions.append(
                        {"type": "decision", "title": "Valve did not confirm it closed", "detail": detail}
                    )
                else:
                    valve_action = "close_failed"
                    detail = (
                        "The water valve could not be closed automatically: "
                        f"{result.detail}. Close the main water valve by hand."
                    )
                    alerts.append(
                        {"level": "critical", "title": "Valve could not be closed", "detail": detail}
                    )
                    _log(self.root, "decision", "Valve could not be closed", detail)
                    actions.append(
                        {"type": "decision", "title": "Valve could not be closed", "detail": detail}
                    )
        if streak >= 1 and leak is False:
            streak = 0

        # Escalating alert record: log on the way up, and on recovery.
        previous_level = str(state.get("alert_level") or "none")
        if previous_level not in LEVEL_RANK:
            previous_level = "none"
        if LEVEL_RANK[level] > LEVEL_RANK[previous_level]:
            for alert in alerts:
                if alert["level"] == level:
                    _log(
                        self.root,
                        "alert",
                        alert["title"],
                        alert["detail"],
                        level=level,
                    )
        if LEVEL_RANK[level] < LEVEL_RANK[previous_level]:
            detail = f"The guardian alert level dropped from {previous_level} to {level}."
            _log(self.root, "action", "Guardian condition improved", detail)
            actions.append(
                {"type": "action", "title": "Guardian condition improved", "detail": detail}
            )

        state.update(
            {
                "leak_streak": streak,
                "alert_level": level,
                "valve_state": valve_state,
                "last_run_at": iso_stamp(current),
                "temperature_c": temperature,
                "leak": leak,
            }
        )
        _save_state(self.root, state)

        message_parts = [a["title"] + ": " + a["detail"] for a in alerts]
        for item in actions:
            text = str(item.get("detail") or "")
            if text and text not in message_parts:
                message_parts.append(text)
        if not message_parts:
            if temperature is not None or leak is not None:
                bits = []
                if temperature is not None:
                    bits.append(f"temperature {temperature:g} C")
                if leak is not None:
                    bits.append("water sensor dry" if not leak else "water sensor wet")
                message_parts.append("All watched readings are normal (" + ", ".join(bits) + ").")
            else:
                message_parts.append("No readings were available.")
        if override:
            message_parts.append(
                "Manual override is on: automatic valve moves are paused. Alerts still work."
            )
        return {
            "enabled": True,
            "level": level,
            "alerts": alerts,
            "actions": actions,
            "temperature_c": temperature,
            "leak": leak,
            "leak_streak": streak,
            "valve_state": valve_state,
            "valve_action": valve_action,
            "override": override,
            "read_error": temp_error or leak_error,
            "message": " ".join(message_parts),
            "sources": [dict(item) for item in THRESHOLD_SOURCES],
            "hardware_note": (
                "Simulator reading only unless a real device registry is used. "
                "No real hardware is claimed."
            ),
        }


def format_status(status: Mapping[str, Any]) -> str:
    lines: List[str] = []
    if not status.get("configured"):
        lines.append(
            "The guardian is not set up. Set it up with: offgrid guardian setup "
            "--device NAME --temperature-point POINT --leak-point POINT [--valve-point POINT]"
        )
        return "\n".join(lines)
    config = status.get("config") or {}
    state = status.get("state") or {}
    lines.append("Guardian is " + ("on." if status.get("enabled") else "off."))
    lines.append(
        f"Device: {config.get('device')} | temperature point: "
        f"{config.get('temperature_point') or 'none'} | leak point: "
        f"{config.get('leak_point') or 'none'} | valve point: "
        f"{config.get('valve_point') or 'none'}"
    )
    thresholds = status.get("thresholds") or {}
    lines.append(
        f"Frost warning at {thresholds.get('freeze_warning_c')} C, freeze danger at "
        f"{thresholds.get('freeze_critical_c')} C (32 F / 0 C is freezing)."
    )
    lines.append(
        "Automatic valve shutoff is "
        + ("on" if thresholds.get("auto_shutoff") else "off")
        + f", after {thresholds.get('confirm_readings')} leak reading(s) in a row."
    )
    lines.append(
        f"Manual override: {'ON (automatic valve moves paused)' if status.get('override') else 'off'}."
    )
    if state.get("last_run_at"):
        lines.append(
            f"Last check: {state.get('last_run_at')} | alert level: {state.get('alert_level')} | "
            f"valve: {state.get('valve_state')}"
        )
    lines.append(str(status.get("hardware_note") or ""))
    return "\n".join(lines)


def format_run(result: Mapping[str, Any]) -> str:
    if not result.get("enabled"):
        return str(result.get("message") or "The guardian is off.")
    header = {
        "none": "All clear.",
        "notice": "Notice.",
        "warning": "WARNING.",
        "critical": "CRITICAL.",
    }.get(str(result.get("level")), "Check result.")
    lines = [header + " " + str(result.get("message") or "")]
    for item in result.get("actions") or []:
        lines.append("  Did: " + str(item.get("detail")))
    lines.append(
        f"  Readings: temperature {result.get('temperature_c') if result.get('temperature_c') is not None else 'unknown'}, "
        f"water leak {result.get('leak') if result.get('leak') is not None else 'unknown'}, "
        f"valve {result.get('valve_state')}."
    )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI hooks
# ---------------------------------------------------------------------------
def add_arguments(parser: Any) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=["status", "setup", "run", "override", "thresholds", "on", "off"],
        help="status, setup, run, override, thresholds, on or off",
    )
    parser.add_argument("value", nargs="?", default="", help="override: on or off")
    parser.add_argument("--device", default="", help="setup: device name in .offgrid/devices.json")
    parser.add_argument("--temperature-point", dest="temperature_point", default="", help="setup: temperature point name")
    parser.add_argument("--leak-point", dest="leak_point", default="", help="setup: water leak point name")
    parser.add_argument("--valve-point", dest="valve_point", default="", help="setup: water valve point name")
    parser.add_argument(
        "--no-auto-shutoff",
        dest="no_auto_shutoff",
        action="store_true",
        help="setup: never move the valve automatically",
    )
    parser.add_argument("--confirm-readings", dest="confirm_readings", type=int, default=DEFAULT_CONFIRM_READINGS)
    parser.add_argument("--warning-c", dest="warning_c", type=float, default=DEFAULT_FREEZE_WARNING_C)
    parser.add_argument("--critical-c", dest="critical_c", type=float, default=DEFAULT_FREEZE_CRITICAL_C)
    parser.add_argument("--minutes", type=int, default=None, help="override on: minutes until it ends")
    parser.add_argument("--note", default="", help="override: short reason")
    parser.add_argument("--json", action="store_true", help="machine-readable output")


def handle_cli(args: Any) -> int:
    import json as _json

    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    action = getattr(args, "action", "status") or "status"
    try:
        if action == "setup":
            if not str(args.device or "").strip():
                print("Add --device NAME from your device list (run offgrid devices list).")
                return 2
            config = configure(
                workspace,
                device=args.device,
                temperature_point=args.temperature_point,
                leak_point=args.leak_point,
                valve_point=args.valve_point,
                auto_shutoff=not args.no_auto_shutoff,
                confirm_readings=args.confirm_readings,
                freeze_warning_c=args.warning_c,
                freeze_critical_c=args.critical_c,
            )
            if args.json:
                print(_json.dumps(config, indent=2, sort_keys=True))
            else:
                print(
                    "Guardian is set up. It checks every time you run: offgrid guardian run"
                )
                print(
                    "Automatic valve shutoff is "
                    + ("on" if config["auto_shutoff"] else "off")
                    + ". You can pause it any time with: offgrid guardian override on"
                )
            return 0
        if action in ("on", "off"):
            config = set_enabled(workspace, action == "on")
            print("Guardian is now " + ("on." if config["enabled"] else "off."))
            return 0
        if action == "override":
            value = str(args.value or "").strip().lower()
            if value not in ("on", "off"):
                print("Use: offgrid guardian override on [--minutes N] | off")
                return 2
            state = set_override(
                workspace,
                value == "on",
                minutes=args.minutes if value == "on" else None,
                note=args.note,
            )
            if args.json:
                print(_json.dumps(state, indent=2, sort_keys=True))
            elif state["override"]:
                until = state["override_until"] or "until you turn it off"
                print(f"Manual override is on ({until}). Automatic valve moves are paused.")
            else:
                print("Manual override is off. Automatic valve moves are allowed again.")
            return 0
        if action == "thresholds":
            data = {
                "freeze_warning_c": DEFAULT_FREEZE_WARNING_C,
                "freeze_critical_c": DEFAULT_FREEZE_CRITICAL_C,
                "confirm_readings": DEFAULT_CONFIRM_READINGS,
                "sources": [dict(item) for item in THRESHOLD_SOURCES],
            }
            if args.json:
                print(_json.dumps(data, indent=2, sort_keys=True))
            else:
                for item in THRESHOLD_SOURCES:
                    print(f"- {item['claim']} ({item['source']})")
            return 0
        guardian = Guardian(workspace)
        if action == "run":
            result = guardian.run_once()
            if args.json:
                print(_json.dumps(result, indent=2, sort_keys=True))
            else:
                print(format_run(result))
            return 1 if result.get("level") == "critical" else 0
        status = guardian.status()
        if args.json:
            print(_json.dumps(status, indent=2, sort_keys=True))
        else:
            print(format_status(status))
        return 0
    except (GuardianError, OSError) as exc:
        print(f"Guardian could not finish: {exc}")
        return 2
