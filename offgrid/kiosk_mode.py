"""Boot-into-OffGrid kiosk mode for phones and home hubs.

Two tiers share one local, offline state folder (``.offgrid/kiosk``):

* Phone tier: Termux on Android, no root, no wipe, no bootloader unlock.  The
  phone opens the Command Center full screen, starts at boot, restarts after a
  crash, keeps a short allowlist (Meshtastic, MeshCore and ATAK are required)
  and leaves kiosk mode only through the owner PIN or gesture.
* Home hub tier: an autostart service runs the Command Center, a watchdog
  restarts it after a crash or a hang, and a broken config rolls back to the
  last-known-good copy.

This module records state and gives plain advice.  It never calls the
internet, stores a plaintext PIN, changes Android system settings, or claims
to control real hardware.  The Termux helper ``scripts/termux_kiosk.sh`` does
the small Android/Termux file steps for the phone tier.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import re
import secrets
import sys
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence
from xml.sax.saxutils import escape as xml_escape

from .path_safety import is_link_like
from .private_state import read_private_json, safe_state_path, write_private_json

STATE_DIR = Path(".offgrid") / "kiosk"
ALLOWLIST_REQUIRED = ("OffGrid Command Center", "Meshtastic", "MeshCore", "ATAK")
REQUIRED_COMPANIONS = ("Meshtastic", "MeshCore", "ATAK")
FORBIDDEN_ALLOWLIST_NAMES = {
    "settings",
    "system ui",
    "systemui",
    "launcher",
    "home launcher",
    "play store",
    "google play",
    "phone",
    "dialer",
    "messages",
    "sms",
    "files",
    "file manager",
    "contacts",
    "camera",
    "gallery",
    "chrome",
    "browser",
}
FORBIDDEN_ALLOWLIST_PACKAGES = {
    "com.android.settings",
    "com.android.systemui",
    "com.android.launcher",
    "com.android.launcher2",
    "com.android.launcher3",
    "com.google.android.apps.nexuslauncher",
    "com.android.vending",
    "com.google.android.gms",
    "com.android.dialer",
    "com.android.mms",
    "com.android.contacts",
    "com.android.camera",
    "com.android.chrome",
    "org.mozilla.firefox",
}
DEFAULT_POLICY = {
    "lock_task_enabled": False,
    "home_launcher": False,
    "recents_disabled": False,
    "notifications_disabled": False,
    "status_bar_disabled": False,
    "settings_blocked": False,
    "browser_locked_to_offgrid": False,
}
ALLOWLIST_FORBIDDEN_TOKENS = (
    "launcher",
    "settings",
    "play store",
    "system ui",
    "systemui",
    "browser",
    "chrome",
    "chromium",
    "firefox",
    "edge",
    "opera",
    "safari",
    "webview",
    "files",
    "file manager",
    "phone",
    "dialer",
    "messages",
    "sms",
    "contacts",
    "camera",
    "gallery",
    "recents",
    "notification",
    "status bar",
    "keyboard",
    "input method",
    "termux",
    "terminal",
    "shell",
)
ALLOWLIST_FORBIDDEN_PACKAGE_TOKENS = (
    ".settings",
    ".systemui",
    ".launcher",
    "nexuslauncher",
    ".vending",
    ".gms",
    ".dialer",
    ".mms",
    ".contacts",
    ".camera",
    ".chrome",
    ".browser",
    ".firefox",
    "documentsui",
    ".files",
    ".filemanager",
    "trebuchet",
    "com.google.android.googlequicksearchbox",
)
PASSWORD_ALGORITHM = "pbkdf2_sha256"
PASSWORD_ITERATIONS = 200_000
MIN_PIN_LENGTH = 4
MAX_PIN_LENGTH = 8
MIN_GESTURE_TOKENS = 4
GESTURE_TOKENS = ("up", "down", "left", "right", "tap", "double_tap", "long_press")
DEFAULT_MAX_FAILURES = 5
DEFAULT_BASE_BACKOFF_SECONDS = 30.0
DEFAULT_MAX_BACKOFF_SECONDS = 900.0
THERMAL_HISTORY_LIMIT = 50
BOOT_TIMING_LIMIT = 20
DEFAULT_TARGET_SECONDS = 90.0
DEFAULT_HOME_URL = "http://127.0.0.1:8098/?kiosk=1"
DEFAULT_PHONE_URL = "http://127.0.0.1:8098/?kiosk=1"
CHARGE_GUIDANCE = (
    "For 24/7 charging, keep the battery around 50-80%. Stop charging at the limit when a switch or smart plug can do it.",
    "An unrooted Android phone cannot stop its own charger. Use a smart socket, a charge switch, or unplug it at the limit.",
    "Charge and run the phone in a cool, shaded, ventilated spot. Do not cover it or rest it on bedding.",
    "At 40 C or above, reduce heavy model work. At 45 C or above, pause heavy work and let the battery cool to 38 C.",
)
NO_TODDLER_PHRASES = ("good job", "big kid", "yay", "super easy", "you can do it", "now we")


class KioskError(ValueError):
    """A kiosk action was refused with a plain reason."""


def _clock(clock: Optional[Callable[[], float]]) -> float:
    value = clock() if clock is not None else time.time()
    try:
        number = float(value)
    except (TypeError, ValueError):
        return time.time()
    return number if math.isfinite(number) else time.time()


def _iso(moment: Optional[float] = None) -> str:
    value = datetime.fromtimestamp(float(moment), tz=timezone.utc)
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def _state_path(workspace: Any, name: str) -> Path:
    root = Path(workspace).expanduser()
    return root / STATE_DIR / name


def _read_json(
    workspace: Any,
    name: str,
    default: Any,
    *,
    strict: bool = False,
) -> Any:
    root = Path(workspace).expanduser()
    path = _state_path(root, name)
    if not safe_state_path(root, path):
        if strict:
            raise KioskError(f"kiosk state path is not a private regular file: {path}")
        return default
    if not path.exists():
        return default
    value = read_private_json(root, path)
    if value is None:
        if strict:
            raise KioskError(f"kiosk state file is unreadable or invalid: {path}")
        return default
    return value


def _write_json(workspace: Any, name: str, payload: Any) -> Path:
    root = Path(workspace).expanduser()
    path = _state_path(root, name)
    write_private_json(
        root,
        path,
        payload,
        error_cls=KioskError,
        invalid_message=f"kiosk state path is not a private regular file: {path}",
        failure_prefix="kiosk state could not be saved",
    )
    return path


def _default_state() -> Dict[str, Any]:
    return {
        "version": 1,
        "phone": None,
        "home": None,
        "exit": {
            "pin": None,
            "gesture": None,
            "failed_attempts": 0,
            "backoff_level": 0,
            "lockout_until": 0.0,
        },
        "setup": {
            "experience": "beginner",
            "completed_steps": [],
            "current_step": 0,
            "updated_at": "",
        },
    }


def _load_state(workspace: Any) -> Dict[str, Any]:
    raw = _read_json(workspace, "kiosk.json", None)
    state = _default_state()
    if isinstance(raw, dict):
        for key in ("phone", "home", "exit", "setup"):
            if key == "exit" and isinstance(raw.get(key), dict):
                merged = dict(state["exit"])
                merged.update(raw["exit"])
                state["exit"] = merged
            elif key == "setup" and isinstance(raw.get(key), dict):
                merged = dict(state["setup"])
                merged.update(raw["setup"])
                state["setup"] = merged
            elif key in raw:
                state[key] = raw[key]
    return state


def _save_state(workspace: Any, state: Mapping[str, Any]) -> None:
    payload = dict(state)
    payload["version"] = 1
    _write_json(workspace, "kiosk.json", payload)


def _clean_text(value: Any, field: str, limit: int, *, required: bool = False) -> str:
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or "")).strip()
    text = " ".join(text.split())
    if required and not text:
        raise KioskError(f"{field} is required")
    if len(text) > limit:
        raise KioskError(f"{field} must be {limit} characters or fewer")
    return text


def _number(value: Any, field: str, low: float, high: float) -> float:
    if isinstance(value, bool):
        raise KioskError(f"{field} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise KioskError(f"{field} must be a number") from None
    if not math.isfinite(number) or number < low or number > high:
        raise KioskError(f"{field} must be between {low:g} and {high:g}")
    return number


def validate_loopback_url(url: Any, field: str = "URL") -> str:
    text = str(url or "").strip()
    if not text:
        raise KioskError(f"{field} is required")
    if any(ch.isspace() or ord(ch) < 32 for ch in text):
        raise KioskError(f"{field} cannot contain spaces or control characters")
    parsed = urllib.parse.urlsplit(text)
    if parsed.scheme.lower() not in ("http", "https"):
        raise KioskError(f"{field} must start with http:// or https://")
    if parsed.username or parsed.password:
        raise KioskError(f"{field} must not contain a username or password; use a loopback URL")
    host = (parsed.hostname or "").lower()
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise KioskError(f"{field} must use this device's loopback address (127.0.0.1, localhost or ::1)")
    if len(text) > 500:
        raise KioskError(f"{field} must be 500 characters or fewer")
    return text


# ---------------------------------------------------------------------------
# Phone allowlist and no-escape policy
# ---------------------------------------------------------------------------


def default_allowlist() -> List[Dict[str, str]]:
    return [
        {"name": "OffGrid Command Center", "kind": "offgrid", "package": ""},
        {"name": "Meshtastic", "kind": "companion", "package": ""},
        {"name": "MeshCore", "kind": "companion", "package": ""},
        {"name": "ATAK", "kind": "companion", "package": ""},
    ]


def _allowlist_entry(item: Any) -> Dict[str, str]:
    if isinstance(item, Mapping):
        name = _clean_text(item.get("name"), "allowlist app name", 80, required=True)
        kind = _clean_text(item.get("kind") or "app", "allowlist app kind", 24)
        package = _clean_text(item.get("package"), "allowlist package", 120)
    else:
        name = _clean_text(item, "allowlist app name", 80, required=True)
        kind = "app"
        package = ""
    lowered = name.lower()
    package_lower = package.lower()
    if (
        lowered in FORBIDDEN_ALLOWLIST_NAMES
        or any(token in lowered for token in ALLOWLIST_FORBIDDEN_TOKENS)
        and not any(required.lower() == lowered for required in ALLOWLIST_REQUIRED)
    ):
        raise KioskError(
            f"{name} is a phone UI escape path; kiosk allowlist cannot include settings, launchers, "
            "browsers, stores, phone apps or system UI"
        )
    if package and (
        package_lower in FORBIDDEN_ALLOWLIST_PACKAGES
        or any(token in package_lower for token in ALLOWLIST_FORBIDDEN_PACKAGE_TOKENS)
    ):
        raise KioskError(f"{package} is a phone UI escape path and cannot be in the kiosk allowlist")
    return {"name": name, "kind": kind or "app", "package": package}


def validate_allowlist(entries: Optional[Iterable[Any]] = None) -> List[Dict[str, str]]:
    rows = [_allowlist_entry(item) for item in (entries if entries is not None else default_allowlist())]
    names = {row["name"].lower() for row in rows}
    for required in REQUIRED_COMPANIONS:
        if required.lower() not in names:
            raise KioskError(f"kiosk allowlist must include the companion app {required}")
    if "offgrid command center" not in names and "offgrid" not in names:
        raise KioskError("kiosk allowlist must include OffGrid Command Center")
    return rows


def allowlist_names(entries: Iterable[Any]) -> List[str]:
    return [row["name"] for row in validate_allowlist(entries)]


def _escape_paths(phone: Optional[Mapping[str, Any]]) -> List[str]:
    if not isinstance(phone, Mapping) or not phone.get("enabled"):
        return ["kiosk mode is not enabled"]
    policy = phone.get("policy") if isinstance(phone.get("policy"), dict) else {}
    issues: List[str] = []
    required = {
        "lock_task_enabled": "Android lock task is not enabled",
        "home_launcher": "OffGrid is not set as the home launcher",
        "recents_disabled": "recent apps are still reachable",
        "notifications_disabled": "notification shade is still reachable",
        "status_bar_disabled": "status bar is still reachable",
        "settings_blocked": "Android Settings are still reachable",
        "browser_locked_to_offgrid": "the display browser is not locked to OffGrid",
    }
    for key, message in required.items():
        if not bool(policy.get(key)):
            issues.append(message)
    try:
        rows = validate_allowlist(phone.get("allowlist") or [])
    except KioskError as exc:
        issues.append(str(exc))
        rows = []
    for row in rows:
        lowered = row["name"].lower()
        if lowered in FORBIDDEN_ALLOWLIST_NAMES or row.get("package", "").lower() in FORBIDDEN_ALLOWLIST_PACKAGES:
            issues.append(f"allowlist contains escape path: {row['name']}")
    return issues


def setup_phone(
    workspace: Any,
    *,
    url: str = DEFAULT_PHONE_URL,
    allow_extra: Sequence[str] = (),
    device_owner_component: str = "",
    lock_task: bool = False,
    home_launcher: bool = False,
    escape_paths_closed: bool = False,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    checked_url = validate_loopback_url(url)
    rows = default_allowlist()
    for extra in allow_extra:
        rows.append(_allowlist_entry(extra))
    allowlist = validate_allowlist(rows)
    component = _clean_text(device_owner_component, "device-owner component", 160)
    if component and not re.match(r"^[A-Za-z0-9_.]+/[A-Za-z0-9_.$]+$", component):
        raise KioskError("device-owner component must look like com.example.app/.AdminReceiver")
    policy = dict(DEFAULT_POLICY)
    policy["lock_task_enabled"] = bool(lock_task)
    policy["home_launcher"] = bool(home_launcher)
    if escape_paths_closed:
        policy["recents_disabled"] = True
        policy["notifications_disabled"] = True
        policy["status_bar_disabled"] = True
        policy["settings_blocked"] = True
        policy["browser_locked_to_offgrid"] = True
    now = _iso(_clock(clock))
    phone = {
        "enabled": True,
        "mode": "kiosk",
        "url": checked_url,
        "lock_task": bool(lock_task),
        "home_launcher": bool(home_launcher),
        "device_owner_component": component,
        "allowlist": allowlist,
        "policy": policy,
        "session_exited": False,
        "exit_unlocked_at": "",
        "configured_at": now,
        "disabled_at": "",
    }
    state = _load_state(workspace)
    state["phone"] = phone
    _save_state(workspace, state)
    return phone_status(workspace, clock=clock)


def confirm_lockdown(
    workspace: Any,
    *,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    """Record that the owner completed the Android lock-task and home-app steps."""
    state = _load_state(workspace)
    phone = state.get("phone")
    if not isinstance(phone, dict):
        raise KioskError("phone kiosk mode is not configured; run: offgrid kiosk setup-phone")
    allowlist = validate_allowlist(phone.get("allowlist") or [])
    policy = dict(DEFAULT_POLICY)
    policy.update({key: True for key in DEFAULT_POLICY})
    phone["allowlist"] = allowlist
    phone["policy"] = policy
    phone["lock_task"] = True
    phone["home_launcher"] = True
    phone["lockdown_confirmed_at"] = _iso(_clock(clock))
    state["phone"] = phone
    _save_state(workspace, state)
    return phone_status(workspace, clock=clock)


def disable_phone_kiosk(
    workspace: Any,
    *,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    state = _load_state(workspace)
    phone = state.get("phone")
    if not isinstance(phone, dict):
        raise KioskError("phone kiosk mode is not configured")
    phone["enabled"] = False
    phone["disabled_at"] = _iso(_clock(clock))
    state["phone"] = phone
    _save_state(workspace, state)
    return phone_status(workspace, clock=clock)


def phone_status(
    workspace: Any,
    *,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    state = _load_state(workspace)
    phone = state.get("phone")
    configured = isinstance(phone, dict)
    if configured:
        try:
            names = [row["name"] for row in validate_allowlist(phone.get("allowlist") or [])]
        except KioskError:
            names = []
        missing = [name for name in REQUIRED_COMPANIONS if name.lower() not in {n.lower() for n in names}]
    else:
        names = []
        missing = list(REQUIRED_COMPANIONS)
    exit_gate = exit_gate_status(workspace, clock=clock)
    thermal = thermal_report(workspace)
    return {
        "tier": "phone",
        "configured": configured,
        "enabled": bool(configured and phone.get("enabled")),
        "url": phone.get("url", "") if configured else "",
        "lock_task": bool(configured and phone.get("lock_task")),
        "home_launcher": bool(configured and phone.get("home_launcher")),
        "device_owner_component": phone.get("device_owner_component", "") if configured else "",
        "allowlist": names,
        "required_companions": list(REQUIRED_COMPANIONS),
        "missing_companions": missing,
        "allowlist_ok": configured and not missing,
        "escape_paths": _escape_paths(phone),
        "exit_gate": exit_gate,
        "thermal": thermal,
        "plain": (
            "Phone kiosk mode is on. OffGrid opens full screen and starts at boot."
            if configured and phone.get("enabled") and not _escape_paths(phone)
            else "Phone kiosk mode is on, but the phone is not locked down yet. Fix the issues listed."
            if configured and phone.get("enabled")
            else "Phone kiosk mode is not ready. Run the guided setup or fix the issues listed."
        ),
    }


def uninstall_plan() -> List[str]:
    return [
        "Exit kiosk mode with the owner PIN or gesture, or stop the kiosk supervision process.",
        "Run: sh scripts/termux_kiosk.sh uninstall",
        "This removes the OffGrid boot hook and turns off kiosk mode. Chats, models, keys and backups stay in place.",
        "If a device-owner admin was set, remove it in Android Settings or with: adb shell dpm remove-active-admin COMPONENT",
        "Set the normal Android home app again in Settings > Home app, then restart the phone.",
        "Install or remove Termux:Boot, Meshtastic, MeshCore or ATAK yourself if you no longer want them.",
    ]


# ---------------------------------------------------------------------------
# Owner PIN or gesture exit with lockout
# ---------------------------------------------------------------------------


def _hash_secret(secret: str, salt: bytes, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", secret.encode("utf-8"), salt, iterations, dklen=32)


def _validate_pin(pin: str) -> str:
    if not isinstance(pin, str) or not pin.isascii() or not pin.isdigit():
        raise KioskError("PIN must contain only digits 0-9")
    if not (MIN_PIN_LENGTH <= len(pin) <= MAX_PIN_LENGTH):
        raise KioskError(f"PIN must be {MIN_PIN_LENGTH}-{MAX_PIN_LENGTH} digits long")
    if len(set(pin)) == 1:
        raise KioskError("PIN is too easy to guess; do not use the same digit for every position")
    digits = [int(ch) for ch in pin]
    steps = [digits[index + 1] - digits[index] for index in range(len(digits) - 1)]
    if all(step == 1 for step in steps) or all(step == -1 for step in steps):
        raise KioskError("PIN is too easy to guess; do not use a simple counting sequence")
    return pin


def _normalize_gesture(gesture: Any) -> str:
    if isinstance(gesture, str):
        parts = [part.strip().lower() for part in re.split(r"[\s,>-]+", gesture) if part.strip()]
    elif isinstance(gesture, Sequence) and not isinstance(gesture, (bytes, bytearray)):
        parts = [str(part).strip().lower() for part in gesture if str(part).strip()]
    else:
        raise KioskError("gesture must be a sequence of up, down, left, right, tap, double_tap or long_press")
    if len(parts) < MIN_GESTURE_TOKENS:
        raise KioskError(f"gesture must have at least {MIN_GESTURE_TOKENS} moves")
    if len(parts) > 16:
        raise KioskError("gesture must have 16 moves or fewer")
    if any(part not in GESTURE_TOKENS for part in parts):
        raise KioskError("gesture moves must be: " + ", ".join(GESTURE_TOKENS))
    if len(set(parts)) == 1:
        raise KioskError("gesture is too easy to guess; use more than one move")
    return "-".join(parts)


def _secret_record(secret: str) -> Dict[str, Any]:
    salt = secrets.token_bytes(16)
    digest = _hash_secret(secret, salt, PASSWORD_ITERATIONS)
    return {
        "algorithm": PASSWORD_ALGORITHM,
        "iterations": PASSWORD_ITERATIONS,
        "salt": salt.hex(),
        "hash": digest.hex(),
    }


def _verify_record(record: Optional[Mapping[str, Any]], secret: str) -> bool:
    if not isinstance(record, Mapping):
        return False
    try:
        salt = bytes.fromhex(str(record.get("salt") or ""))
        expected = bytes.fromhex(str(record.get("hash") or ""))
        iterations = int(record.get("iterations") or 0)
    except (TypeError, ValueError):
        return False
    if not salt or not expected or iterations < 10_000 or iterations > 2_000_000:
        return False
    actual = _hash_secret(secret, salt, iterations)
    return hmac.compare_digest(actual, expected)


def set_exit_credentials(
    workspace: Any,
    *,
    pin: Optional[str] = None,
    gesture: Any = None,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    if pin is None and gesture is None:
        raise KioskError("provide an owner PIN or a gesture for kiosk exit")
    state = _load_state(workspace)
    exit_state = state.setdefault("exit", {})
    if pin is not None:
        exit_state["pin"] = _secret_record(_validate_pin(str(pin)))
    if gesture is not None:
        exit_state["gesture"] = _secret_record(_normalize_gesture(gesture))
    exit_state["failed_attempts"] = 0
    exit_state["backoff_level"] = 0
    exit_state["lockout_until"] = 0.0
    state["exit"] = exit_state
    _save_state(workspace, state)
    return exit_gate_status(workspace, clock=clock)


def exit_gate_status(
    workspace: Any,
    *,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    state = _load_state(workspace)
    exit_state = state.get("exit") if isinstance(state.get("exit"), dict) else {}
    now = _clock(clock)
    lockout_until = float(exit_state.get("lockout_until") or 0.0)
    retry_after = max(0.0, lockout_until - now)
    failed = int(exit_state.get("failed_attempts") or 0)
    max_failures = int(exit_state.get("max_failures") or DEFAULT_MAX_FAILURES)
    return {
        "has_pin": bool(exit_state.get("pin")),
        "has_gesture": bool(exit_state.get("gesture")),
        "configured": bool(exit_state.get("pin") or exit_state.get("gesture")),
        "locked": retry_after > 0,
        "retry_after_seconds": round(retry_after, 1),
        "failed_attempts": failed,
        "remaining_attempts": max(0, max_failures - failed) if retry_after <= 0 else 0,
        "max_failures": max_failures,
    }


def verify_exit(
    workspace: Any,
    *,
    pin: Optional[str] = None,
    gesture: Any = None,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    state = _load_state(workspace)
    exit_state = state.get("exit") if isinstance(state.get("exit"), dict) else {}
    if not exit_state.get("pin") and not exit_state.get("gesture"):
        raise KioskError("no kiosk exit PIN or gesture is set; run: offgrid kiosk exit-set")
    if pin is None and gesture is None:
        raise KioskError("enter the owner PIN or gesture to exit kiosk mode")
    now = _clock(clock)
    lockout_until = float(exit_state.get("lockout_until") or 0.0)
    if lockout_until > now:
        remaining = lockout_until - now
        return {
            "ok": False,
            "locked": True,
            "retry_after_seconds": round(remaining, 1),
            "failed_attempts": int(exit_state.get("failed_attempts") or 0),
            "remaining_attempts": 0,
            "plain": f"Too many wrong exit attempts. Try again in {int(math.ceil(remaining))} seconds.",
        }
    max_failures = int(exit_state.get("max_failures") or DEFAULT_MAX_FAILURES)
    matched = False
    if pin is not None and exit_state.get("pin"):
        matched = _verify_record(exit_state.get("pin"), str(pin))
    if not matched and gesture is not None and exit_state.get("gesture"):
        try:
            normalized = _normalize_gesture(gesture)
        except KioskError:
            normalized = ""
        if normalized:
            matched = _verify_record(exit_state.get("gesture"), normalized)
    if matched:
        exit_state["failed_attempts"] = 0
        exit_state["backoff_level"] = 0
        exit_state["lockout_until"] = 0.0
        exit_state["last_success_at"] = _iso(now)
        state["exit"] = exit_state
        _save_state(workspace, state)
        return {
            "ok": True,
            "locked": False,
            "retry_after_seconds": 0.0,
            "failed_attempts": 0,
            "remaining_attempts": max_failures,
            "plain": "Owner code accepted. Kiosk mode can close.",
        }
    failed = int(exit_state.get("failed_attempts") or 0) + 1
    if failed >= max_failures:
        level = int(exit_state.get("backoff_level") or 0) + 1
        delay = min(DEFAULT_MAX_BACKOFF_SECONDS, DEFAULT_BASE_BACKOFF_SECONDS * (2 ** (level - 1)))
        exit_state["failed_attempts"] = 0
        exit_state["backoff_level"] = level
        exit_state["lockout_until"] = now + delay
        state["exit"] = exit_state
        _save_state(workspace, state)
        return {
            "ok": False,
            "locked": True,
            "retry_after_seconds": round(delay, 1),
            "failed_attempts": 0,
            "remaining_attempts": 0,
            "plain": f"Wrong exit code. Kiosk exit is locked for {int(delay)} seconds.",
        }
    exit_state["failed_attempts"] = failed
    state["exit"] = exit_state
    _save_state(workspace, state)
    return {
        "ok": False,
        "locked": False,
        "retry_after_seconds": 0.0,
        "failed_attempts": failed,
        "remaining_attempts": max(0, max_failures - failed),
        "plain": f"Wrong exit code. {max(0, max_failures - failed)} attempts left before a lockout.",
    }


def exit_kiosk(
    workspace: Any,
    *,
    pin: Optional[str] = None,
    gesture: Any = None,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    result = verify_exit(workspace, pin=pin, gesture=gesture, clock=clock)
    if not result.get("ok"):
        return result
    state = _load_state(workspace)
    phone = state.get("phone")
    if isinstance(phone, dict):
        phone["session_exited"] = True
        phone["exit_unlocked_at"] = _iso(_clock(clock))
        state["phone"] = phone
        _save_state(workspace, state)
    mark_exit_requested(workspace, clock=clock)
    return result


def exit_requested(workspace: Any) -> bool:
    path = _state_path(workspace, "exit-requested")
    return bool(safe_state_path(Path(workspace).expanduser(), path) and path.is_file())


def mark_exit_requested(
    workspace: Any,
    *,
    clock: Optional[Callable[[], float]] = None,
) -> Path:
    root = Path(workspace).expanduser()
    path = _state_path(root, "exit-requested")
    if is_link_like(path):
        raise KioskError("kiosk exit marker is a symlink")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_iso(_clock(clock)) + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return path


def clear_exit_requested(workspace: Any) -> bool:
    path = _state_path(Path(workspace).expanduser(), "exit-requested")
    if safe_state_path(Path(workspace).expanduser(), path) and path.is_file() and not is_link_like(path):
        path.unlink()
        return True
    return False


# ---------------------------------------------------------------------------
# Battery and heat guardrails for 24/7 charging
# ---------------------------------------------------------------------------


def _thermal_path(workspace: Any) -> Path:
    return _state_path(workspace, "thermal.json")


def _load_thermal(workspace: Any) -> Dict[str, Any]:
    raw = _read_json(workspace, "thermal.json", None)
    if not isinstance(raw, dict):
        return {"version": 1, "paused": False, "last": None, "history": []}
    history = raw.get("history")
    return {
        "version": 1,
        "paused": bool(raw.get("paused")),
        "last": raw.get("last") if isinstance(raw.get("last"), dict) else None,
        "history": [item for item in history if isinstance(item, dict)][-THERMAL_HISTORY_LIMIT:]
        if isinstance(history, list)
        else [],
    }


def _save_thermal(workspace: Any, thermal: Mapping[str, Any]) -> None:
    _write_json(workspace, "thermal.json", thermal)


def guardrail_policy(
    *,
    charge_limit_pct: Any = 80,
    throttle_temp_c: Any = 40,
    pause_temp_c: Any = 45,
    resume_temp_c: Any = 38,
) -> Dict[str, float]:
    limit = _number(charge_limit_pct, "charge limit", 50, 100)
    throttle = _number(throttle_temp_c, "throttle temperature", 35, 60)
    pause = _number(pause_temp_c, "pause temperature", 36, 70)
    resume = _number(resume_temp_c, "resume temperature", 20, 50)
    if throttle >= pause:
        raise KioskError("throttle temperature must be below the pause temperature")
    if resume >= throttle:
        raise KioskError("resume temperature must be below the throttle temperature")
    return {
        "charge_limit_pct": limit,
        "throttle_temp_c": throttle,
        "pause_temp_c": pause,
        "resume_temp_c": resume,
    }


def evaluate_guardrails(
    workspace: Any,
    charge_pct: Any,
    temp_c: Any,
    *,
    charging: bool = True,
    charge_limit_pct: Any = 80,
    throttle_temp_c: Any = 40,
    pause_temp_c: Any = 45,
    resume_temp_c: Any = 38,
    clock: Optional[Callable[[], float]] = None,
    record: bool = True,
) -> Dict[str, Any]:
    policy = guardrail_policy(
        charge_limit_pct=charge_limit_pct,
        throttle_temp_c=throttle_temp_c,
        pause_temp_c=pause_temp_c,
        resume_temp_c=resume_temp_c,
    )
    charge = _number(charge_pct, "charge percent", 0, 100)
    temp = _number(temp_c, "battery temperature", 0, 100)
    now = _clock(clock)
    thermal = _load_thermal(workspace)
    was_paused = bool(thermal.get("paused"))
    if temp >= policy["pause_temp_c"]:
        action = "pause"
        level = "stop"
        message = f"Battery is {temp:g} C. Pause heavy model work and cool to {policy['resume_temp_c']:g} C or lower."
        thermal["paused"] = True
    elif was_paused and temp > policy["resume_temp_c"]:
        action = "pause"
        level = "stop"
        message = f"Battery is still {temp:g} C. Keep heavy work paused until it cools to {policy['resume_temp_c']:g} C."
        thermal["paused"] = True
    elif was_paused and temp <= policy["resume_temp_c"]:
        action = "resume"
        level = "ok"
        message = f"Battery is {temp:g} C. Heavy work can resume."
        thermal["paused"] = False
    elif temp >= policy["throttle_temp_c"]:
        action = "throttle"
        level = "warn"
        message = f"Battery is {temp:g} C. Throttle heavy work and use a short work/rest cycle until it is cooler."
        thermal["paused"] = False
    else:
        action = "ok"
        level = "ok"
        message = f"Battery temperature {temp:g} C is within the guardrail."
        thermal["paused"] = False
    exceeded = bool(charging and charge >= policy["charge_limit_pct"])
    if exceeded:
        charge_message = (
            f"Charge is {charge:g}%, at or above the {policy['charge_limit_pct']:g}% limit. "
            "Stop charging now: unplug it or switch off the charger."
        )
    elif charging:
        charge_message = (
            f"Charge is {charge:g}%, below the {policy['charge_limit_pct']:g}% limit. "
            "Keep charging until the limit and keep the phone cool."
        )
    else:
        charge_message = f"Phone is on battery at {charge:g}%. Charge it when convenient; the 24/7 limit applies while charging."
    entry = {
        "at": _iso(now),
        "charge_pct": round(charge, 1),
        "charging": bool(charging),
        "temp_c": round(temp, 1),
        "action": action,
        "level": level,
        "charge_limit_exceeded": exceeded,
    }
    thermal["last"] = entry
    if record:
        history = list(thermal.get("history") or [])
        history.append(entry)
        thermal["history"] = history[-THERMAL_HISTORY_LIMIT:]
        _save_thermal(workspace, thermal)
    report_lines = [
        f"Charge: {charge:g}% ({'charging' if charging else 'on battery'}). {charge_message}",
        f"Temperature: {temp:g} C. {message}",
        "Guardrail: " + action + ".",
    ] + list(CHARGE_GUIDANCE)
    return {
        "checked_at": _iso(now),
        "action": action,
        "level": level,
        "paused": bool(thermal.get("paused")),
        "charge": {
            "percent": round(charge, 1),
            "charging": bool(charging),
            "limit_pct": policy["charge_limit_pct"],
            "exceeded": exceeded,
            "message": charge_message,
        },
        "thermal": {
            "temp_c": round(temp, 1),
            "throttle_temp_c": policy["throttle_temp_c"],
            "pause_temp_c": policy["pause_temp_c"],
            "resume_temp_c": policy["resume_temp_c"],
            "action": action,
            "message": message,
        },
        "guidance": list(CHARGE_GUIDANCE),
        "report": report_lines,
        "history_count": len(thermal.get("history") or []),
    }


def thermal_report(workspace: Any) -> Dict[str, Any]:
    thermal = _load_thermal(workspace)
    last = thermal.get("last")
    if not isinstance(last, dict):
        return {
            "paused": bool(thermal.get("paused")),
            "readings": 0,
            "last": None,
            "report": ["No thermal readings recorded yet."],
        }
    report = [
        f"Last check: {last.get('at', '')}",
        f"Charge: {last.get('charge_pct', '?')}% ({'charging' if last.get('charging') else 'on battery'}).",
        f"Temperature: {last.get('temp_c', '?')} C.",
        f"Thermal action: {last.get('action', 'unknown')}.",
    ]
    if last.get("charge_limit_exceeded"):
        report.append("Charge limit was reached while charging. Stop charging at the limit.")
    return {
        "paused": bool(thermal.get("paused")),
        "readings": len(thermal.get("history") or []),
        "last": last,
        "report": report,
    }


# ---------------------------------------------------------------------------
# Guided setup (beginner steps, experienced skip-ahead)
# ---------------------------------------------------------------------------


_GUIDED_STEPS: List[Dict[str, Any]] = [
    {
        "id": "phone_check",
        "number": 1,
        "title": "Check this phone",
        "plain": (
            "OffGrid runs inside Termux. You do not need to root the phone, wipe it, "
            "or unlock the bootloader."
        ),
        "detail": "Termux only. No root, wipe, or bootloader unlock.",
        "commands": ["sh scripts/termux_kiosk.sh status"],
    },
    {
        "id": "exit_code",
        "number": 2,
        "title": "Set the owner exit PIN or gesture",
        "plain": (
            "The exit PIN is the short code you type to leave kiosk mode. "
            "Use 4 to 8 digits that only the owner knows. A gesture is a pattern of up, "
            "down, left, right, tap, double_tap and long_press moves."
        ),
        "detail": "Set a 4-8 digit PIN or gesture. It is stored only as a salted hash.",
        "commands": [
            "OFFGRID_KIOSK_PIN=2468 sh scripts/termux_kiosk.sh install  # choose your own 4-8 digit PIN",
        ],
    },
    {
        "id": "allowlist",
        "number": 3,
        "title": "Allow the companion apps",
        "plain": (
            "Meshtastic, MeshCore and ATAK are the radio and mapping apps allowed beside "
            "OffGrid. Other phone apps, settings, the launcher and the store stay blocked."
        ),
        "detail": "Allowlist: Meshtastic, MeshCore, ATAK, and OffGrid Command Center only.",
        "commands": ["sh scripts/termux_kiosk.sh allowlist"],
    },
    {
        "id": "autostart",
        "number": 4,
        "title": "Start OffGrid after boot",
        "plain": (
            "Termux:Boot is an Android add-on that starts a command after the phone boots. "
            "The installer writes one boot hook that starts OffGrid and the watchdog."
        ),
        "detail": "Install the Termux:Boot hook and keep battery optimization off for Termux.",
        "commands": [
            "Install Termux:Boot from F-Droid and open it once.",
            "sh scripts/termux_kiosk.sh status  # after reboot, check auto-start",
        ],
    },
    {
        "id": "lock_task",
        "number": 5,
        "title": "Lock OffGrid to the screen",
        "plain": (
            "Android lock task keeps one app on screen and blocks Home, Recents and the "
            "notification shade. If this phone has a device-owner admin, set that admin "
            "and allow OffGrid plus the three companion apps. Without one, use Android "
            "screen pinning and set OffGrid as the home app."
        ),
        "detail": (
            "Set the device-owner admin if present; allow OffGrid, Meshtastic, MeshCore and ATAK. "
            "Otherwise use screen pinning and set OffGrid as the home app."
        ),
        "commands": [
            "sh scripts/termux_kiosk.sh lock-setup",
            "sh scripts/termux_kiosk.sh confirm-lockdown",
            "sh scripts/termux_kiosk.sh status",
        ],
    },
    {
        "id": "start",
        "number": 6,
        "title": "Open the Command Center full screen",
        "plain": (
            "The Command Center is OffGrid's local control page. Kiosk mode opens it on "
            "this phone's loopback address with no browser address bar."
        ),
        "detail": "Open the loopback Command Center full screen and check its health.",
        "commands": ["sh scripts/termux_kiosk.sh open"],
    },
    {
        "id": "power",
        "number": 7,
        "title": "Check charging and heat",
        "plain": (
            "A phone that stays plugged in all day should stay around 50-80% charge and "
            "stay cool. OffGrid warns at the charge limit and throttles or pauses heavy "
            "work when the battery gets hot."
        ),
        "detail": "Set the charge limit and thermal guard; keep the phone shaded and ventilated.",
        "commands": ["offgrid kiosk guard --charge 80 --temp 38 --charging"],
    },
]
_GUIDED_BY_ID = {step["id"]: step for step in _GUIDED_STEPS}


def _guide_step(step: Mapping[str, Any], experience: str) -> Dict[str, Any]:
    row = {
        "id": step["id"],
        "number": step["number"],
        "title": step["title"],
        "commands": list(step["commands"]),
    }
    if experience == "beginner":
        row["plain"] = step["plain"]
    else:
        row["detail"] = step["detail"]
    return row


def guided_setup(
    workspace: Any,
    *,
    experience: str = "beginner",
    start_step: Optional[str] = None,
    completed_steps: Optional[Sequence[str]] = None,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    raw_experience = str(experience or "beginner").strip().lower()
    mode = "experienced" if raw_experience in ("experienced", "advanced", "expert", "confident") else "beginner"
    if raw_experience not in ("beginner", "some", "experienced", "advanced", "expert", "confident"):
        raise KioskError("experience must be beginner, some or experienced")
    state = _load_state(workspace)
    setup = state.setdefault("setup", {})
    done = list(setup.get("completed_steps") or [])
    for item in completed_steps or ():
        step_id = str(item or "").strip()
        if step_id not in _GUIDED_BY_ID:
            raise KioskError(f"unknown guided setup step: {step_id}")
        if step_id not in done:
            done.append(step_id)
    start_index = 0
    start_id = str(start_step or "").strip()
    if start_id:
        if start_id not in _GUIDED_BY_ID:
            raise KioskError(f"unknown guided setup step: {start_id}")
        start_index = _GUIDED_STEPS.index(_GUIDED_BY_ID[start_id])
    remaining = _GUIDED_STEPS[start_index:]
    steps = [_guide_step(step, mode) for step in remaining]
    setup.update(
        {
            "experience": mode,
            "completed_steps": done,
            "current_step": remaining[0]["number"] if remaining else len(_GUIDED_STEPS),
            "updated_at": _iso(_clock(clock)),
        }
    )
    state["setup"] = setup
    _save_state(workspace, state)
    command_list = [cmd for step in remaining for cmd in step["commands"]]
    if mode == "beginner":
        lines = [
            "OffGrid guided kiosk setup",
            "Follow the steps in order. Each step says what it does and what to type.",
        ]
        for step in steps:
            lines.append(f"{step['number']}. {step['title']}")
            lines.append(f"   {step['plain']}")
            for command in step["commands"]:
                lines.append(f"   $ {command}")
    else:
        lines = ["OffGrid kiosk setup (experienced)"]
        for step in steps:
            lines.append(f"{step['number']}. {step['title']}: {step['detail']}")
            for command in step["commands"]:
                lines.append(f"   $ {command}")
    joined = "\n".join(lines).lower()
    if any(phrase in joined for phrase in NO_TODDLER_PHRASES):
        raise KioskError("guided setup text must stay direct and adult")
    return {
        "experience": mode,
        "skip_ahead": mode == "experienced",
        "start_step": remaining[0]["id"] if remaining else "",
        "steps": steps,
        "commands": command_list,
        "completed_steps": done,
        "lines": lines,
        "plain": (
            "Guided kiosk setup is ready."
            if mode == "beginner"
            else "Experienced kiosk setup is ready. Steps are short; skip to any step you need."
        ),
    }


# ---------------------------------------------------------------------------
# Home hub config, service files and last-known-good rollback
# ---------------------------------------------------------------------------


def _home_config_path(workspace: Any) -> Path:
    return _state_path(workspace, "home-config.json")


def last_good_path(workspace: Any) -> Path:
    return _state_path(workspace, "last-good.json")


def _validate_home_config(config: Any) -> Dict[str, Any]:
    if not isinstance(config, Mapping):
        raise KioskError("home hub config must be a JSON object")
    url = validate_loopback_url(config.get("url") or DEFAULT_HOME_URL, "home hub URL")
    port = int(_number(config.get("port", 8098), "port", 1, 65535))
    host = _clean_text(config.get("host") or "127.0.0.1", "host", 40)
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise KioskError("home hub host must be loopback")
    display = bool(config.get("display", True))
    browser = _clean_text(config.get("browser") or "", "browser", 120)
    autostart = bool(config.get("autostart", True))
    watchdog = config.get("watchdog") if isinstance(config.get("watchdog"), Mapping) else {}
    interval = _number(watchdog.get("probe_interval", 5), "probe interval", 1, 300)
    hang = _number(watchdog.get("hang_timeout", 30), "hang timeout", 5, 3600)
    restart_delay = _number(watchdog.get("restart_delay", 3), "restart delay", 1, 300)
    max_restarts = int(_number(watchdog.get("max_restarts", 0), "max restarts", 0, 1000))
    command = config.get("command")
    if command is None:
        command = [
            sys.executable,
            "-m",
            "offgrid",
            "command",
            "--host",
            host,
            "--port",
            str(port),
            "--no-open",
        ]
    if not isinstance(command, list) or not command or any(not isinstance(item, str) or not item for item in command):
        raise KioskError("home hub command must be a list of non-empty strings")
    if "--no-open" not in command:
        command = list(command) + ["--no-open"]
    return {
        "version": 1,
        "workspace": str(Path(str(config.get("workspace") or ".")).expanduser()),
        "url": url,
        "host": host,
        "port": port,
        "display": display,
        "browser": browser,
        "autostart": autostart,
        "command": list(command),
        "watchdog": {
            "probe_interval": interval,
            "hang_timeout": hang,
            "restart_delay": restart_delay,
            "max_restarts": max_restarts,
        },
    }


def setup_home(
    workspace: Any,
    *,
    url: Optional[str] = None,
    port: Any = 8098,
    display: bool = True,
    browser: str = "",
    autostart: bool = True,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    root = Path(workspace).expanduser()
    port_number = int(_number(port, "port", 1, 65535))
    checked_url = validate_loopback_url(url or f"http://127.0.0.1:{port_number}/?kiosk=1")
    config = _validate_home_config(
        {
            "workspace": str(root),
            "url": checked_url,
            "host": "127.0.0.1",
            "port": port_number,
            "display": bool(display),
            "browser": browser,
            "autostart": bool(autostart),
            "command": [
                sys.executable,
                "-m",
                "offgrid",
                "command",
                "--host",
                "127.0.0.1",
                "--port",
                str(port_number),
                "--no-open",
            ],
        }
    )
    _write_json(workspace, "home-config.json", config)
    state = _load_state(workspace)
    state["home"] = {
        "enabled": True,
        "configured_at": _iso(_clock(clock)),
        "rollback_at": "",
    }
    _save_state(workspace, state)
    if not _has_last_good(workspace):
        save_last_good(workspace, config=config, clock=clock)
    return home_status(workspace)


def load_home_config(workspace: Any, *, strict: bool = True) -> Optional[Dict[str, Any]]:
    path = _home_config_path(workspace)
    root = Path(workspace).expanduser()
    if not safe_state_path(root, path):
        if strict:
            raise KioskError(f"home hub config path is not a private regular file: {path}")
        return None
    if not path.exists():
        if strict:
            raise KioskError("home hub config is missing; run: offgrid kiosk setup-home")
        return None
    raw = read_private_json(root, path)
    if not isinstance(raw, dict):
        if strict:
            raise KioskError("home hub config is unreadable or invalid")
        return None
    return _validate_home_config(raw)


def save_last_good(
    workspace: Any,
    *,
    config: Optional[Mapping[str, Any]] = None,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    current = _validate_home_config(config) if config is not None else load_home_config(workspace)
    assert current is not None
    record = {"version": 1, "saved_at": _iso(_clock(clock)), "config": current}
    _write_json(workspace, "last-good.json", record)
    return record


def _has_last_good(workspace: Any) -> bool:
    record = _read_json(workspace, "last-good.json", None)
    if not isinstance(record, dict) or not isinstance(record.get("config"), dict):
        return False
    try:
        _validate_home_config(record["config"])
    except KioskError:
        return False
    return True


def rollback_to_last_good(
    workspace: Any,
    *,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    record = _read_json(workspace, "last-good.json", None)
    if not isinstance(record, dict) or not isinstance(record.get("config"), dict):
        raise KioskError("no last-known-good config is saved yet")
    config = _validate_home_config(record["config"])
    _write_json(workspace, "home-config.json", config)
    state = _load_state(workspace)
    home = state.get("home") if isinstance(state.get("home"), dict) else {"enabled": True}
    home["rollback_at"] = _iso(_clock(clock))
    state["home"] = home
    _save_state(workspace, state)
    return {"rolled_back": True, "saved_at": record.get("saved_at", ""), "config": config}


def home_status(workspace: Any) -> Dict[str, Any]:
    config: Optional[Dict[str, Any]]
    config_error = ""
    try:
        config = load_home_config(workspace)
    except KioskError as exc:
        config = None
        config_error = str(exc)
    runtime = _read_json(workspace, "runtime.json", None)
    if not isinstance(runtime, dict):
        runtime = {}
    service = str(runtime.get("service") or ("failed" if config_error else "stopped"))
    last_error = str(runtime.get("last_error") or config_error or "")
    restarts = int(runtime.get("restarts") or 0)
    if config_error and "missing" in config_error.lower():
        service = "stopped"
        plain = "Home hub tier is not configured. Run: offgrid kiosk setup-home"
    elif config_error:
        service = "failed"
        plain = f"OffGrid Command Center cannot start: {config_error}. Run: offgrid kiosk rollback"
    elif service == "failed":
        plain = (
            f"OffGrid Command Center is not running. {last_error or 'The service failed.'} "
            "Next: run offgrid kiosk status or check the service log."
        )
    elif service == "running":
        plain = "OffGrid Command Center is running."
    elif service == "restarting":
        plain = "OffGrid Command Center stopped and is restarting."
    else:
        plain = "OffGrid Command Center is stopped."
    return {
        "tier": "home",
        "configured": config is not None,
        "config": config,
        "config_error": config_error,
        "service": service,
        "restarts": restarts,
        "recovered_from_power_loss": bool(runtime.get("recovered_from_power_loss")),
        "rolled_back": bool(runtime.get("rolled_back")),
        "last_error": last_error,
        "url": config.get("url", "") if config else "",
        "plain": plain,
        "exit_gate": exit_gate_status(workspace),
        "thermal": thermal_report(workspace),
    }


def _home_start_args(workspace: Any, config: Mapping[str, Any]) -> List[str]:
    root = Path(workspace).expanduser()
    args = [
        sys.executable,
        "-m",
        "offgrid",
        "kiosk",
        "home-run",
        "--workspace",
        str(root),
        "--no-open",
    ]
    if config.get("display"):
        args.append("--display")
        if config.get("browser"):
            args.extend(["--browser", str(config["browser"])])
    return args


def _systemd_quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def service_files(
    workspace: Any,
    *,
    config: Optional[Mapping[str, Any]] = None,
    platform: Optional[str] = None,
    home: Optional[Any] = None,
) -> Dict[str, str]:
    root = Path(workspace).expanduser()
    current = _validate_home_config(config) if config is not None else load_home_config(workspace)
    assert current is not None
    platform_name = (platform or sys.platform).lower()
    if platform_name.startswith("linux"):
        kind = "linux"
    elif platform_name == "darwin" or platform_name.startswith("mac"):
        kind = "darwin"
    elif platform_name.startswith("win"):
        kind = "win32"
    else:
        kind = "linux"
    args = _home_start_args(root, current)
    logs = root / STATE_DIR / "home-hub"
    files: Dict[str, str] = {}
    if kind == "linux":
        exec_start = " ".join(_systemd_quote(item) for item in args)
        files["offgrid-command.service"] = (
            "[Unit]\n"
            "Description=OffGrid Command Center home hub\n"
            "After=network-online.target\n"
            "Wants=network-online.target\n\n"
            "[Service]\n"
            "Type=simple\n"
            f"WorkingDirectory={root}\n"
            f"ExecStart={exec_start}\n"
            "Restart=always\n"
            "RestartSec=3\n"
            "Environment=PYTHONUNBUFFERED=1\n\n"
            "[Install]\n"
            "WantedBy=default.target\n"
        )
        install_target = str(Path(home or Path.home()) / ".config" / "systemd" / "user" / "offgrid-command.service")
        commands = [
            ["systemctl", "--user", "daemon-reload"],
            ["systemctl", "--user", "enable", "--now", "offgrid-command.service"],
        ]
        notes = [
            "For boot before login, run once: loginctl enable-linger " + os.environ.get("USER", "your-user"),
            "Service output goes to the systemd user journal.",
        ]
    elif kind == "darwin":
        args_xml = "".join(f"        <string>{xml_escape(item)}</string>\n" for item in args)
        log_file = xml_escape(str(logs / "home-hub.log"))
        files["com.offgrid.command.plist"] = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
            '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
            '<plist version="1.0">\n'
            "<dict>\n"
            "    <key>Label</key>\n"
            "    <string>com.offgrid.command</string>\n"
            "    <key>ProgramArguments</key>\n"
            "    <array>\n"
            f"{args_xml}"
            "    </array>\n"
            "    <key>WorkingDirectory</key>\n"
            f"    <string>{xml_escape(str(root))}</string>\n"
            "    <key>RunAtLoad</key>\n"
            "    <true/>\n"
            "    <key>KeepAlive</key>\n"
            "    <true/>\n"
            "    <key>StandardOutPath</key>\n"
            f"    <string>{log_file}</string>\n"
            "    <key>StandardErrorPath</key>\n"
            f"    <string>{log_file}</string>\n"
            "</dict>\n"
            "</plist>\n"
        )
        install_target = str(
            Path(home or Path.home()) / "Library" / "LaunchAgents" / "com.offgrid.command.plist"
        )
        commands = [
            ["launchctl", "bootstrap", "gui/" + str(os.getuid() if hasattr(os, "getuid") else 501), install_target],
            ["launchctl", "kickstart", "-k", "gui/" + str(os.getuid() if hasattr(os, "getuid") else 501) + "/com.offgrid.command"],
        ]
        notes = ["LaunchAgent starts at login and restarts when it exits."]
    else:
        quoted_args = " ".join(f'"{item}"' if " " in item else item for item in args)
        files["offgrid-command.cmd"] = (
            "@echo off\r\n"
            f'cd /d "{root}"\r\n'
            f"{quoted_args}\r\n"
        )
        install_target = str(
            Path(home or Path.home()) / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu"
            / "Programs" / "Startup" / "offgrid-command.cmd"
        )
        commands = [
            [
                "schtasks",
                "/Create",
                "/SC",
                "ONLOGON",
                "/TN",
                "OffGridCommandCenter",
                "/TR",
                install_target,
                "/F",
            ]
        ]
        notes = ["Run the generated task as the signed-in user. Use ONSTART with an elevated shell for boot before login."]
    files["install-target.txt"] = install_target + "\n"
    files["README.txt"] = "\n".join(notes) + "\n"
    return files


def install_home_hub(
    workspace: Any,
    *,
    apply: bool = False,
    platform: Optional[str] = None,
    home: Optional[Any] = None,
    runner: Optional[Callable[[List[str]], Any]] = None,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    root = Path(workspace).expanduser()
    config = load_home_config(root)
    assert config is not None
    files = service_files(root, config=config, platform=platform, home=home)
    folder = _state_path(root, "home-hub")
    if is_link_like(folder) or (folder.exists() and not folder.is_dir()):
        raise KioskError(f"service file folder is not a private folder: {folder}")
    from .private import ensure_private_dir, write_private_text

    ensure_private_dir(folder)
    written: List[str] = []
    for name, content in files.items():
        path = folder / name
        if is_link_like(path):
            raise KioskError(f"service file path is a symlink: {path}")
        # Service files contain no secrets. Keep them readable only by the owner.
        write_private_text(path, content)
        written.append(str(path))
    target = str(folder / next(name for name in files if name.endswith((".service", ".plist", ".cmd"))))
    # Copy the real service file to its install target when asked to apply.
    platform_name = (platform or sys.platform).lower()
    if platform_name.startswith("linux"):
        source_name = "offgrid-command.service"
        commands = [
            ["systemctl", "--user", "daemon-reload"],
            ["systemctl", "--user", "enable", "--now", "offgrid-command.service"],
        ]
        install_target = str(Path(home or Path.home()) / ".config" / "systemd" / "user" / "offgrid-command.service")
    elif platform_name == "darwin" or platform_name.startswith("mac"):
        source_name = "com.offgrid.command.plist"
        uid = os.getuid() if hasattr(os, "getuid") else 501
        install_target = str(Path(home or Path.home()) / "Library" / "LaunchAgents" / "com.offgrid.command.plist")
        commands = [
            ["launchctl", "bootstrap", f"gui/{uid}", install_target],
            ["launchctl", "kickstart", "-k", f"gui/{uid}/com.offgrid.command"],
        ]
    else:
        source_name = "offgrid-command.cmd"
        install_target = str(
            Path(home or Path.home()) / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu"
            / "Programs" / "Startup" / "offgrid-command.cmd"
        )
        commands = [
            ["schtasks", "/Create", "/SC", "ONLOGON", "/TN", "OffGridCommandCenter", "/TR", install_target, "/F"]
        ]
    applied = False
    command_results: List[Dict[str, Any]] = []
    if apply:
        target_path = Path(install_target)
        if is_link_like(target_path):
            raise KioskError(f"autostart path is a symlink: {target_path}")
        from .private import write_private_text

        write_private_text(target_path, files[source_name])
        applied = True

        def default_runner(argv: List[str]) -> Any:
            import subprocess

            return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", timeout=30)

        run = runner or default_runner
        for argv in commands:
            try:
                result = run(argv)
                code = getattr(result, "returncode", 0)
                command_results.append({"command": argv, "returncode": int(code)})
            except Exception as exc:  # noqa: BLE001 - report the install failure plainly
                command_results.append({"command": argv, "returncode": 1, "error": str(exc)})
                break
    if not _has_last_good(root):
        save_last_good(root, config=config, clock=clock)
    return {
        "applied": applied,
        "install_target": install_target,
        "files": written,
        "commands": [{"command": argv} for argv in commands],
        "command_results": command_results,
        "plain": (
            "OffGrid Command Center home hub service installed and started."
            if applied and all(item.get("returncode") == 0 for item in command_results)
            else "OffGrid Command Center home hub service files written."
        ),
    }


def home_install_plan(
    workspace: Any,
    *,
    platform: Optional[str] = None,
    home: Optional[Any] = None,
) -> Dict[str, Any]:
    root = Path(workspace).expanduser()
    config = load_home_config(root)
    assert config is not None
    files = service_files(root, config=config, platform=platform, home=home)
    return {
        "platform": platform or sys.platform,
        "files": sorted(files),
        "install_target": files["install-target.txt"].strip(),
        "notes": files["README.txt"].splitlines(),
    }


# ---------------------------------------------------------------------------
# Watchdog, boot timing and power-loss recovery
# ---------------------------------------------------------------------------


def _runtime_path(workspace: Any) -> Path:
    return _state_path(workspace, "runtime.json")


def _read_runtime(workspace: Any) -> Dict[str, Any]:
    raw = _read_json(workspace, "runtime.json", None)
    return raw if isinstance(raw, dict) else {}


def _write_runtime(workspace: Any, runtime: Mapping[str, Any]) -> None:
    payload = dict(runtime)
    payload["version"] = 1
    _write_json(workspace, "runtime.json", payload)


def record_boot_timing(
    workspace: Any,
    started_at: float,
    ready_at: float,
    *,
    target_seconds: float = DEFAULT_TARGET_SECONDS,
    boot_id: str = "",
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    start = _number(started_at, "boot start", 0, 10 ** 12)
    ready = _number(ready_at, "ready time", 0, 10 ** 12)
    target = _number(target_seconds, "target seconds", 0.1, 86400)
    if ready < start:
        raise KioskError("ready time cannot be before boot start")
    elapsed = round(ready - start, 3)
    entry = {
        "boot_id": _clean_text(boot_id, "boot id", 80),
        "started_at": _iso(start),
        "ready_at": _iso(ready),
        "elapsed_seconds": elapsed,
        "target_seconds": target,
        "passed": elapsed <= target,
        "recorded_at": _iso(_clock(clock)),
    }
    data = _read_json(workspace, "boot-timing.json", None)
    samples = data.get("samples") if isinstance(data, dict) and isinstance(data.get("samples"), list) else []
    samples = [item for item in samples if isinstance(item, dict)]
    samples.append(entry)
    _write_json(workspace, "boot-timing.json", {"version": 1, "samples": samples[-BOOT_TIMING_LIMIT:]})
    return entry


def boot_timing_report(workspace: Any) -> Dict[str, Any]:
    data = _read_json(workspace, "boot-timing.json", None)
    samples = data.get("samples") if isinstance(data, dict) and isinstance(data.get("samples"), list) else []
    samples = [item for item in samples if isinstance(item, dict)]
    if not samples:
        return {"samples": [], "last": None, "passed": None, "report": ["No boot timing recorded yet."]}
    last = samples[-1]
    passed = bool(last.get("passed"))
    plain = (
        f"Cold boot to Command Center: {last.get('elapsed_seconds', 0):g} s "
        f"(target {last.get('target_seconds', 0):g} s)."
    )
    if not passed:
        plain += " This boot was slower than the target."
    return {"samples": samples, "last": last, "passed": passed, "report": [plain]}


def recover_after_power_loss(
    workspace: Any,
    *,
    boot_id: Optional[str] = None,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    current_boot = _clean_text(
        boot_id if boot_id is not None else f"boot-{int(_clock(clock))}",
        "boot id",
        80,
        required=True,
    )
    runtime = _read_runtime(workspace)
    previous_boot = str(runtime.get("boot_id") or "")
    previous_service = str(runtime.get("service") or "")
    power_loss = bool(
        previous_boot
        and previous_boot != current_boot
        and previous_service != "stopped"
        and runtime.get("desired_running") is not False
    )
    rolled_back = False
    config_error = ""
    config: Optional[Dict[str, Any]] = None
    try:
        config = load_home_config(workspace)
    except KioskError as exc:
        config_error = str(exc)
    if config is None:
        record = _read_json(workspace, "last-good.json", None)
        if isinstance(record, dict) and isinstance(record.get("config"), dict):
            try:
                rollback = rollback_to_last_good(workspace, clock=clock)
            except KioskError as exc:
                raise KioskError(
                    f"{config_error}; the last-known-good config could not be restored: {exc}"
                ) from exc
            config = rollback["config"]
            rolled_back = True
        else:
            raise KioskError(
                f"{config_error or 'home hub config is missing'}; no last-known-good config is saved"
            )
        runtime["boot_id"] = current_boot
        runtime["phase"] = "starting"
        runtime["service"] = "starting"
        runtime["pid"] = None
        runtime["started_at"] = _clock(clock)
        runtime["boot_started_at"] = _clock(clock)
        runtime["recovered_from_power_loss"] = bool(power_loss)
        runtime["rolled_back"] = bool(rolled_back)
        runtime["last_error"] = (
            "OffGrid rolled back to the last-known-good config after an unclean shutdown."
            if rolled_back
            else "Power came back after an unclean shutdown. OffGrid is starting the Command Center."
        )
        _write_runtime(workspace, runtime)
    return {
        "boot_id": current_boot,
        "power_loss": power_loss,
        "rolled_back": rolled_back,
        "config": config,
        "plain": (
            "Power came back after a power loss. OffGrid recovered and restored the last-known-good config."
            if power_loss and rolled_back
            else "Power came back after a power loss. OffGrid recovered and is starting the Command Center."
            if power_loss
            else "Normal boot. No power-loss recovery was needed."
        ),
    }


class HomeWatchdog:
    """Supervise the home hub service: restart on crash or hang, time the boot."""

    def __init__(
        self,
        workspace: Any,
        *,
        start: Callable[[], Any],
        stop: Optional[Callable[[], Any]] = None,
        probe: Callable[[], bool],
        alive: Optional[Callable[[], bool]] = None,
        rollback: Optional[Callable[[], Any]] = None,
        clock: Callable[[], float] = time.time,
        boot_id: str = "boot-test",
        target_seconds: float = DEFAULT_TARGET_SECONDS,
        hang_timeout_seconds: float = 30.0,
        max_restarts: int = 0,
        recovery: Optional[Dict[str, Any]] = None,
        uptime_seconds: Optional[Callable[[], float]] = None,
    ) -> None:
        self.workspace = workspace
        self._start = start
        self._stop = stop
        self._probe = probe
        self._alive = alive
        self._rollback = rollback
        self.clock = clock
        self.boot_id = boot_id
        self.target_seconds = target_seconds
        self.hang_timeout_seconds = hang_timeout_seconds
        self.max_restarts = max_restarts
        self.recovery = recovery
        self.uptime_seconds = uptime_seconds
        self.restarts = 0
        self.restart_attempts = 0
        self.phase = "stopped"
        self.service = "stopped"
        self.started_at: Optional[float] = None
        self.healthy_at: Optional[float] = None
        self.failed_since: Optional[float] = None
        self.last_error = ""
        self.last_tick_reason = ""
        self.rolled_back = bool(recovery.get("rolled_back")) if isinstance(recovery, dict) else False
        self.timing: Optional[Dict[str, Any]] = None

    def _now(self) -> float:
        return _clock(self.clock)

    def _alive_value(self) -> bool:
        if self._alive is not None:
            try:
                return bool(self._alive())
            except Exception:  # noqa: BLE001 - an unknown process is treated as dead
                return False
        return self.service in ("starting", "running", "restarting")

    def _write_status(self, *, service: Optional[str] = None, last_error: Optional[str] = None) -> None:
        if service is not None:
            self.service = service
        if last_error is not None:
            self.last_error = last_error
        now = self._now()
        runtime = _read_runtime(self.workspace)
        runtime.update(
            {
                "boot_id": self.boot_id,
                "phase": self.phase,
                "service": self.service,
                "pid": runtime.get("pid"),
                "restarts": self.restarts,
                "rolled_back": self.rolled_back,
                "recovered_from_power_loss": bool(
                    self.recovery.get("power_loss") if isinstance(self.recovery, dict) else False
                ),
                "last_error": self.last_error,
                "updated_at": _iso(now),
            }
        )
        if self.started_at is not None:
            runtime["boot_started_at"] = self.started_at
        if self.healthy_at is not None:
            runtime["ready_at"] = self.healthy_at
        _write_runtime(self.workspace, runtime)

    def boot(self) -> Dict[str, Any]:
        if self.recovery is None:
            self.recovery = recover_after_power_loss(
                self.workspace, boot_id=self.boot_id, clock=self.clock
            )
        now = self._now()
        boot_uptime = 0.0
        if self.uptime_seconds is not None:
            try:
                boot_uptime = max(0.0, float(self.uptime_seconds()))
            except Exception:  # noqa: BLE001 - keep the service start time when uptime is unknown
                boot_uptime = 0.0
        self.started_at = now - boot_uptime
        self.healthy_at = None
        self.failed_since = None
        self.phase = "starting"
        self.service = "starting"
        self.last_error = ""
        result = self._safe_start()
        if not result:
            return self.tick()
        self._write_status(service="starting")
        return self.snapshot()

    def _safe_start(self) -> bool:
        try:
            self._start()
        except Exception as exc:  # noqa: BLE001 - service start failure is a plain status
            self.last_error = f"OffGrid Command Center did not start: {exc}"
            if self._rollback is not None and not self.rolled_back:
                try:
                    self._rollback()
                    self.rolled_back = True
                    self.restarts += 1
                    self._start()
                    self.last_error = (
                        "OffGrid Command Center failed to start. OffGrid rolled back to the "
                        "last-known-good config and started it."
                    )
                    return True
                except Exception as rollback_exc:  # noqa: BLE001
                    self.last_error = (
                        f"OffGrid Command Center failed to start and the rollback failed: {rollback_exc}"
                    )
            self.phase = "failed"
            self.service = "failed"
            self._write_status(service="failed", last_error=self.last_error)
            return False
        return True

    def _restart(self, reason: str) -> None:
        self.restart_attempts += 1
        if self.max_restarts and self.restart_attempts > self.max_restarts:
            self.phase = "failed"
            self.service = "failed"
            self.last_error = (
                f"OffGrid Command Center stopped again ({reason}). "
                f"It was restarted {self.restarts} times. Check the service log."
            )
            self._write_status(service="failed", last_error=self.last_error)
            return
        if self._stop is not None:
            try:
                self._stop()
            except Exception:  # noqa: BLE001 - stop is best effort before restart
                pass
        rollback_message = ""
        if self._rollback is not None and not self.rolled_back and self.healthy_at is None:
            # A service that exits or hangs before it is ever healthy may have a bad config.
            try:
                self._rollback()
                self.rolled_back = True
                rollback_message = (
                    "OffGrid Command Center failed to start. OffGrid rolled back to the "
                    "last-known-good config and started it."
                )
            except Exception as rollback_exc:  # noqa: BLE001
                self.last_error = f"OffGrid Command Center rollback failed: {rollback_exc}"
        self.phase = "starting"
        self.service = "restarting"
        self.failed_since = None
        boot_healthy_before = self.healthy_at
        self.healthy_at = None
        if boot_healthy_before is not None:
            self.started_at = self._now()
        self.last_tick_reason = reason
        if not self._safe_start():
            return
        self.restarts += 1
        if rollback_message:
            self.last_error = rollback_message
        elif boot_healthy_before is None:
            self.last_error = (
                "OffGrid Command Center stopped before it was ready. OffGrid restarted it."
                if reason == "process_exit"
                else "OffGrid Command Center did not answer before it was ready. OffGrid restarted it."
            )
        else:
            self.last_error = (
                "OffGrid Command Center stopped. OffGrid restarted it."
                if reason == "process_exit"
                else "OffGrid Command Center did not answer. OffGrid restarted it."
            )
        self._write_status(service="restarting")

    def tick(self) -> Dict[str, Any]:
        now = self._now()
        if self.service in ("stopped", "failed"):
            return self.snapshot()
        if not self._alive_value():
            self.phase = "restarting"
            self._restart("process_exit")
            return self.snapshot()
        try:
            healthy = bool(self._probe())
        except Exception:  # noqa: BLE001 - a failed probe is a hang signal
            healthy = False
        if healthy:
            self.failed_since = None
            if self.healthy_at is None:
                self.healthy_at = now
                try:
                    current_config = load_home_config(self.workspace)
                    if current_config is not None:
                        save_last_good(self.workspace, config=current_config, clock=self.clock)
                except KioskError:
                    pass
                if self.started_at is not None:
                    self.timing = record_boot_timing(
                        self.workspace,
                        self.started_at,
                        now,
                        target_seconds=self.target_seconds,
                        boot_id=self.boot_id,
                        clock=self.clock,
                    )
            self.phase = "running"
            self.service = "running"
            self.last_error = ""
            self._write_status(service="running", last_error="")
        else:
            if self.healthy_at is None:
                # Still starting. Give the target boot time before treating it as a hang.
                if self.started_at is not None and now - self.started_at >= self.target_seconds:
                    self._restart("health_check_hang")
            else:
                if self.failed_since is None:
                    self.failed_since = now
                elif now - self.failed_since >= self.hang_timeout_seconds:
                    self._restart("health_check_hang")
        return self.snapshot()

    def snapshot(self) -> Dict[str, Any]:
        plain = {
            "stopped": "OffGrid Command Center is stopped.",
            "starting": self.last_error or "OffGrid Command Center is starting.",
            "running": "OffGrid Command Center is running.",
            "restarting": self.last_error or "OffGrid Command Center is restarting.",
            "failed": self.last_error or "OffGrid Command Center failed. Check the service log.",
        }.get(self.service, "OffGrid Command Center status is unknown.")
        return {
            "service": self.service,
            "phase": self.phase,
            "restarts": self.restarts,
            "restart_attempts": self.restart_attempts,
            "rolled_back": self.rolled_back,
            "recovered_from_power_loss": bool(
                self.recovery.get("power_loss") if isinstance(self.recovery, dict) else False
            ),
            "last_error": self.last_error,
            "last_restart_reason": self.last_tick_reason,
            "timing": self.timing,
            "plain": plain,
        }


def system_uptime_seconds() -> float:
    """Return seconds since this computer booted, or 0 when it is unknown."""
    try:
        if sys.platform.startswith("win"):
            import ctypes

            return max(0.0, float(int(ctypes.windll.kernel32.GetTickCount64()) / 1000.0))
        text = Path("/proc/uptime").read_text(encoding="utf-8").split()[0]
        return max(0.0, float(text))
    except Exception:  # noqa: BLE001 - boot timing falls back to service start time
        return 0.0


def kiosk_display_command(url: str, browser: str = "") -> Optional[List[str]]:
    """Return a browser kiosk command for a local Command Center URL."""
    checked = validate_loopback_url(url)
    import shutil

    candidates: List[str] = []
    if browser:
        candidates.append(browser)
    direct_paths: List[Path] = []
    if sys.platform.startswith("win"):
        candidates.extend(["msedge", "chrome", "firefox"])
        for env_name in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData"):
            base = os.environ.get(env_name)
            if not base:
                continue
            direct_paths.extend(
                [
                    Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                    Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe",
                    Path(base) / "Mozilla Firefox" / "firefox.exe",
                ]
            )
    elif sys.platform == "darwin":
        candidates.extend(["Google Chrome", "Chromium", "Firefox"])
        direct_paths.extend(
            [
                Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
                Path("/Applications/Chromium.app/Contents/MacOS/Chromium"),
                Path("/Applications/Firefox.app/Contents/MacOS/firefox"),
            ]
        )
    else:
        candidates.extend(["chromium", "chromium-browser", "google-chrome", "firefox"])
        direct_paths.extend(
            [
                Path("/usr/bin/chromium"),
                Path("/usr/bin/chromium-browser"),
                Path("/usr/bin/google-chrome"),
                Path("/usr/bin/firefox"),
            ]
        )
    found_candidates: List[str] = []
    for candidate in candidates:
        found = shutil.which(candidate) or (candidate if Path(candidate).is_file() else None)
        if found:
            found_candidates.append(found)
    for path in direct_paths:
        if path.is_file():
            found_candidates.append(str(path))
    for found in found_candidates:
        name = Path(found).name.lower()
        if "firefox" in name:
            return [found, "--kiosk", checked]
        return [found, "--kiosk", "--app=" + checked]
    return None
