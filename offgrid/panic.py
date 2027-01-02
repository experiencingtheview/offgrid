"""OffGrid panic system: local triggers, cancel, duress, profiles and audit.

This module is the backend for the panic button on the hub, the phone
companion, a paired Zigbee/BLE button, and local spoken phrases.  It reuses the
existing companion alerts, sealed phone link, convoy mesh fallback, device
manager and field action log.  It never imports a network library and never
sends audio anywhere.

Key rules:

* two triggers: a locally recognized spoken phrase (panic or quiet duress) and
  physical paths (hub UI button, phone companion widget, paired Zigbee/BLE
  button, with a long-press option);
* profiles are built from safe actions only; weaponized responses are refused;
* cancel needs the owner cancel passphrase; "I'm OK" alone never cancels;
* the duress cancel passphrase looks like a normal cancel, keeps the alert
  active and escalates quietly;
* false alarms, test mode, cooldown and every action are recorded in an
  append-only audit log under ``.offgrid/panic``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from . import field_log
from .private import append_private_text
from .private_state import (
    iso_stamp,
    parse_iso_stamp,
    read_private_json,
    safe_state_path,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/panic"
STATE_FILENAME = "state.json"
AUDIT_FILENAME = "audit.jsonl"
EVIDENCE_DIRNAME = "evidence"
SCHEMA_VERSION = 1
AUDIT_SCHEMA_VERSION = 1
MAX_INCIDENTS = 100
MAX_FALSE_ALARMS = 200
MAX_PROFILES = 24
MAX_ACTIONS = 12
MAX_BUTTONS = 32
MAX_CONTACTS = 20
MAX_SURFACED_VOLUNTEERS = 12
MAX_AUDIT_READ = 300
DEFAULT_COOLDOWN_SECONDS = 30
MIN_COOLDOWN_SECONDS = 5
MAX_COOLDOWN_SECONDS = 3600
PBKDF2_ITERATIONS = 60000
MIN_SECRET_CHARS = 4
MAX_SECRET_CHARS = 120

TRIGGER_SOURCES = ("hub_button", "phone_widget", "button", "speech", "test", "cli")
TRIGGER_TIERS = ("hub", "phone")
BUTTON_KINDS = ("zigbee", "ble")
BUTTON_GESTURES = ("press", "long_press", "both")
CONTACT_CHANNELS = ("companion", "mesh", "call_text")
ACTION_KINDS = (
    "silent_alert",
    "alarm_lights",
    "camera_record",
    "lock_unlock",
    "valve_power",
    "rover_drone_look",
    "call_text",
)
ACTION_LABELS = {
    "silent_alert": "Silent alert to trusted contacts and mesh",
    "alarm_lights": "Loud alarm and lights",
    "camera_record": "Camera record and evidence save",
    "lock_unlock": "Lock or unlock",
    "valve_power": "Valve or power control",
    "rover_drone_look": "Rover or drone go-look (simulation only)",
    "call_text": "Call or text prompt via companion (connection needed)",
}
ACTION_OPTIONS = {
    "silent_alert": ("note",),
    "alarm_lights": ("device", "point", "value"),
    "camera_record": ("camera",),
    "lock_unlock": ("device", "point", "value"),
    "valve_power": ("device", "point", "value"),
    "rover_drone_look": ("target",),
    "call_text": ("contact", "note"),
}
DEFAULT_PROFILE_ID = "profile-default"
DEFAULT_PROFILE_ACTIONS = [
    {"kind": "silent_alert", "params": {}},
    {"kind": "alarm_lights", "params": {}},
    {"kind": "camera_record", "params": {}},
    {"kind": "call_text", "params": {}},
]

SPEECH_NOTE = (
    "Speech is recognized only on the device. No audio is recorded, uploaded "
    "or sent to a server, cloud service or AI service."
)
OFFLINE_NOTE = (
    "The panic system works without grid power or internet. Alerts stay on the "
    "local network and use the convoy mesh fallback when no phone connection "
    "exists. Radio delivery is not confirmed."
)
EMERGENCY_NOTE = (
    "OffGrid does not call 911 or any emergency service automatically. A "
    "call or text is only a prompt on the paired phone companion when a "
    "connection exists."
)
WEAPON_NOTE = "No weaponized response is supported. Profiles refuse weapon actions."
DURESS_NOTE = (
    "The duress cancel passphrase looks like a normal cancel, keeps the alert "
    "active and escalates it quietly."
)
VOLUNTEER_NOTE = (
    "Opt-in neighbors from the local Neighbor Skill Map appear only with "
    "explicit consent. OffGrid does not alert them automatically; the mesh "
    "relay sends to the joined convoy. No GPS or tracking is used."
)

_WIZARD_STEPS = (
    (
        "phrases",
        "Choose your spoken phrases",
        "Set a spoken panic phrase and a quiet duress phrase. Speech is recognized on the device only. No audio leaves it.",
        True,
    ),
    (
        "passphrases",
        "Set your cancel passphrases",
        "Cancel needs the owner cancel passphrase. A duress cancel passphrase looks like it cancels, but keeps the alert active and escalates it. Saying I'm OK never cancels.",
        True,
    ),
    (
        "profile",
        "Pick what happens",
        "Pick a response profile or build one from safe actions: silent alert, alarm and lights, camera evidence, lock, valve or power, go-look simulation and call or text prompt.",
        True,
    ),
    (
        "contacts",
        "Say who gets alerted",
        "Add trusted contacts. The page lists exactly who is alerted and which channel is ready.",
        True,
    ),
    (
        "button",
        "Pair a physical button (optional)",
        "Pair a Zigbee or BLE button with guided steps. Press and long press are supported.",
        False,
    ),
    (
        "test",
        "Run a test",
        "Test mode shows every step without sending real alerts, switching devices or calling anyone.",
        True,
    ),
)

_WEAPON_RE = re.compile(
    r"\b(?:weapon|weapons|gun|guns|firearm|firearms|rifle|rifles|pistol|pistols|"
    r"shotgun|shotguns|shoot|shoots|shooting|taser|tasers|stun|bomb|bombs|"
    r"explosive|explosives|poison|poisons|lethal|kill|kills|attack|attacks|"
    r"harm|harms|injure|injures|booby|trap|traps|pepper\s+spray|tear\s+gas|"
    r"tranquilizer|tranquilizers|dart|darts|missile|missiles|incendiary)\b",
    re.IGNORECASE,
)
_IM_OK_WORDS = {
    "im ok",
    "im okay",
    "i am ok",
    "i am okay",
    "i m ok",
    "i m okay",
    "i m fine",
    "im fine",
    "i am fine",
    "ok",
    "okay",
}

_LOCKS: Dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


class PanicError(ValueError):
    """A panic request that the UI or CLI can explain in plain words."""


def _lock_for(root: Path) -> threading.RLock:
    key = str(Path(root).expanduser())
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _LOCKS[key] = lock
        return lock


def panic_dir(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY


def state_path(root: Path) -> Path:
    return panic_dir(root) / STATE_FILENAME


def audit_path(root: Path) -> Path:
    return panic_dir(root) / AUDIT_FILENAME


def evidence_dir(root: Path) -> Path:
    return panic_dir(root) / EVIDENCE_DIRNAME


def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).split())
    text = "".join(ch if ord(ch) >= 32 else " " for ch in text)
    return text[:limit]


def _safe_int(value: Any, default: int, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        number = int(default)
    if minimum is not None:
        number = max(int(minimum), number)
    if maximum is not None:
        number = min(int(maximum), number)
    return number


def _normalize_phrase(value: Any) -> str:
    text = _clean(value, 400).lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def _is_im_ok(value: Any) -> bool:
    return _normalize_phrase(value) in _IM_OK_WORDS


def _hash_secret(value: Any) -> Dict[str, Any]:
    normalized = _normalize_phrase(value)
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", normalized.encode("utf-8"), bytes.fromhex(salt), PBKDF2_ITERATIONS
    ).hex()
    return {
        "algo": "pbkdf2-sha256",
        "iterations": PBKDF2_ITERATIONS,
        "salt": salt,
        "hash": digest,
        "words": len(normalized.split()),
    }


def _verify_secret(value: Any, record: Any) -> bool:
    if not isinstance(record, Mapping):
        return False
    normalized = _normalize_phrase(value)
    if not normalized:
        return False
    try:
        iterations = int(record.get("iterations") or 0)
        salt = bytes.fromhex(str(record.get("salt") or ""))
        expected = str(record.get("hash") or "")
    except (TypeError, ValueError):
        return False
    if iterations <= 0 or not salt or not expected:
        return False
    candidate = hashlib.pbkdf2_hmac(
        "sha256", normalized.encode("utf-8"), salt, iterations
    ).hex()
    return hmac.compare_digest(candidate, expected)


def _challenge_secret(value: Any, label: str, *, field: str) -> str:
    raw = _clean(value, MAX_SECRET_CHARS * 2)
    normalized = _normalize_phrase(raw)
    if len(normalized) < MIN_SECRET_CHARS:
        raise PanicError(
            f"The {label} needs at least {MIN_SECRET_CHARS} letters or numbers."
        )
    if len(raw) > MAX_SECRET_CHARS:
        raise PanicError(f"The {label} is too long. Keep it under {MAX_SECRET_CHARS} characters.")
    if field.startswith("cancel") and _is_im_ok(raw):
        raise PanicError("I'm OK never cancels a panic alert. Choose a different cancel passphrase.")
    return raw


def _profile_public(raw: Mapping[str, Any]) -> Dict[str, Any]:
    actions = []
    for item in raw.get("actions") or []:
        if not isinstance(item, Mapping):
            continue
        kind = str(item.get("kind") or "")
        if kind not in ACTION_KINDS:
            continue
        params = item.get("params") if isinstance(item.get("params"), Mapping) else {}
        actions.append(
            {
                "kind": kind,
                "label": ACTION_LABELS.get(kind, kind),
                "params": {str(k): _clean(v, 80) for k, v in params.items()},
            }
        )
    return {
        "id": _clean(raw.get("id"), 40),
        "name": _clean(raw.get("name"), 60) or "Response profile",
        "description": _clean(raw.get("description"), 200),
        "actions": actions,
        "builtin": bool(raw.get("builtin")),
    }


def _default_profile() -> Dict[str, Any]:
    return {
        "id": DEFAULT_PROFILE_ID,
        "name": "Default response",
        "description": "Silent alert, loud alarm and lights, camera evidence and a companion call prompt.",
        "actions": [dict(item, params=dict(item.get("params") or {})) for item in DEFAULT_PROFILE_ACTIONS],
        "builtin": True,
    }


def normalize_action(raw: Any) -> Dict[str, Any]:
    """Validate one profile action.  Refuses weaponized or unknown actions."""
    if not isinstance(raw, Mapping):
        raise PanicError("Each action must be an object with a kind.")
    kind = str(raw.get("kind") or "").strip().lower()
    if kind not in ACTION_KINDS:
        if _WEAPON_RE.search(kind):
            raise PanicError("No weaponized response is allowed.")
        raise PanicError(
            "Unknown panic action. Use one of: " + ", ".join(ACTION_KINDS) + "."
        )
    raw_params = raw.get("params")
    if raw_params is None:
        raw_params = {}
    if not isinstance(raw_params, Mapping):
        raise PanicError("Action options must be an object.")
    allowed = ACTION_OPTIONS.get(kind, ())
    params: Dict[str, str] = {}
    for key, value in raw_params.items():
        name = str(key or "").strip().lower()
        if name not in allowed:
            raise PanicError(f"Unknown option for {kind}: {name or '(empty)'}.")
        text = _clean(value, 80)
        if _WEAPON_RE.search(text):
            raise PanicError("No weaponized response is allowed.")
        if text:
            params[name] = text
    return {"kind": kind, "params": params}


def _clean_profile(raw: Mapping[str, Any]) -> Dict[str, Any]:
    name = _clean(raw.get("name"), 60)
    if not name:
        raise PanicError("Give the response profile a short name.")
    description = _clean(raw.get("description"), 200)
    combined = f"{name} {description}"
    if _WEAPON_RE.search(combined):
        raise PanicError("No weaponized response is allowed.")
    raw_actions = raw.get("actions")
    if not isinstance(raw_actions, list) or not raw_actions:
        raise PanicError("Add at least one action to the response profile.")
    if len(raw_actions) > MAX_ACTIONS:
        raise PanicError(f"Keep a profile to {MAX_ACTIONS} actions or fewer.")
    actions = [normalize_action(item) for item in raw_actions]
    return {
        "id": _clean(raw.get("id"), 40) or "profile-" + secrets.token_hex(6),
        "name": name,
        "description": description,
        "actions": actions,
        "builtin": bool(raw.get("builtin")),
    }


def _normalize_contact(raw: Any) -> Optional[Dict[str, str]]:
    if not isinstance(raw, Mapping):
        return None
    name = _clean(raw.get("name"), 60)
    if not name:
        return None
    if _WEAPON_RE.search(name):
        return None
    channel = str(raw.get("channel") or "companion").strip().lower()
    if channel not in CONTACT_CHANNELS:
        return None
    return {"name": name, "channel": channel}


def _normalize_button(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return None
    ident = _clean(raw.get("id"), 40)
    if not ident:
        return None
    kind = str(raw.get("kind") or "").strip().lower()
    if kind not in BUTTON_KINDS:
        return None
    gesture = str(raw.get("gesture") or "press").strip().lower()
    if gesture not in BUTTON_GESTURES:
        gesture = "press"
    return {
        "id": ident,
        "kind": kind,
        "label": _clean(raw.get("label"), 60) or "Paired button",
        "gesture": gesture,
        "paired_at": _clean(raw.get("paired_at"), 40),
    }


def _normalize_incident(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return None
    ident = _clean(raw.get("id"), 60)
    if not ident:
        return None
    mode = str(raw.get("mode") or "alert").strip().lower()
    if mode not in ("alert", "duress", "test"):
        mode = "alert"
    status = str(raw.get("status") or "canceled").strip().lower()
    if status not in ("active", "canceled"):
        status = "canceled"
    actions = []
    for item in raw.get("actions") or []:
        if not isinstance(item, Mapping):
            continue
        entry = dict(item)
        entry["kind"] = _clean(entry.get("kind"), 40)
        entry["status"] = _clean(entry.get("status"), 40)
        entry["detail"] = _clean(entry.get("detail"), 300)
        entry["at"] = _clean(entry.get("at"), 40)
        entry["test"] = bool(entry.get("test"))
        entry["hidden"] = bool(entry.get("hidden"))
        if entry.get("stage"):
            entry["stage"] = _clean(entry.get("stage"), 30)
        actions.append(entry)
    return {
        "id": ident,
        "at": _clean(raw.get("at"), 40),
        "source": _clean(raw.get("source"), 40) or "hub_button",
        "tier": _clean(raw.get("tier"), 10) or "hub",
        "profile_id": _clean(raw.get("profile_id"), 40),
        "profile_name": _clean(raw.get("profile_name"), 60),
        "mode": mode,
        "status": status,
        "appears_canceled": bool(raw.get("appears_canceled")),
        "apparent_canceled_at": _clean(raw.get("apparent_canceled_at"), 40),
        "escalation_level": _safe_int(raw.get("escalation_level"), 0, 0, 20),
        "actions": actions[-200:],
        "evidence_id": _clean(raw.get("evidence_id"), 40),
        "false_alarm": bool(raw.get("false_alarm")),
        "false_alarm_reason": _clean(raw.get("false_alarm_reason"), 200),
        "long_press": bool(raw.get("long_press")),
        "button_id": _clean(raw.get("button_id"), 40),
        "canceled_at": _clean(raw.get("canceled_at"), 40),
        "canceled_with": _clean(raw.get("canceled_with"), 20),
        "updated_at": _clean(raw.get("updated_at"), 40),
    }


def _empty_state() -> Dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "secrets": {
            "panic_phrase": None,
            "duress_phrase": None,
            "cancel_passphrase": None,
            "duress_cancel_passphrase": None,
        },
        "cooldown_seconds": DEFAULT_COOLDOWN_SECONDS,
        "cooldown": {"last_trigger_at": "", "last_end_at": ""},
        "profiles": [_default_profile()],
        "default_profile": DEFAULT_PROFILE_ID,
        "contacts": [],
        "buttons": [],
        "incidents": [],
        "false_alarms": [],
        "wizard": {"step": 1, "completed": False, "completed_at": ""},
        "updated_at": "",
    }


def _normalize_state(raw: Any) -> Dict[str, Any]:
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    secrets_raw = raw.get("secrets")
    if isinstance(secrets_raw, Mapping):
        for key in state["secrets"]:
            record = secrets_raw.get(key)
            if isinstance(record, Mapping) and record.get("hash") and record.get("salt"):
                state["secrets"][key] = {
                    "algo": "pbkdf2-sha256",
                    "iterations": _safe_int(record.get("iterations"), PBKDF2_ITERATIONS, 1, 10_000_000),
                    "salt": _clean(record.get("salt"), 80),
                    "hash": _clean(record.get("hash"), 128),
                    "words": _safe_int(record.get("words"), 1, 1, 40),
                }
    state["cooldown_seconds"] = _safe_int(
        raw.get("cooldown_seconds", DEFAULT_COOLDOWN_SECONDS),
        DEFAULT_COOLDOWN_SECONDS,
        MIN_COOLDOWN_SECONDS,
        MAX_COOLDOWN_SECONDS,
    )
    cool_raw = raw.get("cooldown")
    if isinstance(cool_raw, Mapping):
        state["cooldown"] = {
            "last_trigger_at": _clean(cool_raw.get("last_trigger_at"), 40),
            "last_end_at": _clean(cool_raw.get("last_end_at"), 40),
        }
    profiles: List[Dict[str, Any]] = []
    raw_profiles = raw.get("profiles")
    if isinstance(raw_profiles, list):
        for item in raw_profiles[:MAX_PROFILES]:
            if not isinstance(item, Mapping):
                continue
            try:
                profiles.append(_clean_profile(item))
            except PanicError:
                continue
    if not any(item["id"] == DEFAULT_PROFILE_ID for item in profiles):
        profiles.insert(0, _default_profile())
    state["profiles"] = profiles[:MAX_PROFILES]
    default_id = _clean(raw.get("default_profile"), 40)
    if not any(item["id"] == default_id for item in state["profiles"]):
        default_id = state["profiles"][0]["id"]
    state["default_profile"] = default_id
    contacts = []
    raw_contacts = raw.get("contacts")
    if isinstance(raw_contacts, list):
        for item in raw_contacts:
            cleaned = _normalize_contact(item)
            if cleaned and cleaned not in contacts:
                contacts.append(cleaned)
            if len(contacts) >= MAX_CONTACTS:
                break
    state["contacts"] = contacts
    buttons = []
    raw_buttons = raw.get("buttons")
    if isinstance(raw_buttons, list):
        for item in raw_buttons:
            cleaned = _normalize_button(item)
            if cleaned:
                buttons.append(cleaned)
            if len(buttons) >= MAX_BUTTONS:
                break
    state["buttons"] = buttons
    incidents = []
    raw_incidents = raw.get("incidents")
    if isinstance(raw_incidents, list):
        for item in raw_incidents[-MAX_INCIDENTS:]:
            cleaned = _normalize_incident(item)
            if cleaned:
                incidents.append(cleaned)
    state["incidents"] = incidents[-MAX_INCIDENTS:]
    false_alarms = []
    raw_false = raw.get("false_alarms")
    if isinstance(raw_false, list):
        for item in raw_false[-MAX_FALSE_ALARMS:]:
            if not isinstance(item, Mapping):
                continue
            entry = {
                "id": _clean(item.get("id"), 40) or "fa-" + secrets.token_hex(5),
                "at": _clean(item.get("at"), 40),
                "incident_id": _clean(item.get("incident_id"), 60),
                "reason": _clean(item.get("reason"), 200),
                "profile_name": _clean(item.get("profile_name"), 60),
                "source": _clean(item.get("source"), 40),
                "test": bool(item.get("test")),
            }
            false_alarms.append(entry)
    state["false_alarms"] = false_alarms[-MAX_FALSE_ALARMS:]
    wizard = raw.get("wizard")
    if isinstance(wizard, Mapping):
        state["wizard"] = {
            "step": _safe_int(wizard.get("step"), 1, 1, len(_WIZARD_STEPS)),
            "completed": bool(wizard.get("completed")),
            "completed_at": _clean(wizard.get("completed_at"), 40),
        }
    state["updated_at"] = _clean(raw.get("updated_at"), 40)
    return state


def _active_incident(state: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    for item in reversed(state.get("incidents") or []):
        if item.get("status") == "active":
            return item
    return None


def _public_incident(
    incident: Mapping[str, Any], *, include_hidden: bool = False
) -> Dict[str, Any]:
    appears = bool(incident.get("appears_canceled")) and not include_hidden
    mode = str(incident.get("mode") or "alert")
    actions: List[Dict[str, Any]] = []
    for item in incident.get("actions") or []:
        if not include_hidden and (item.get("hidden") or item.get("status") == "skipped_duress"):
            continue
        if not include_hidden and item.get("stage") == "escalation":
            continue
        entry = {
            "kind": item.get("kind", ""),
            "status": item.get("status", ""),
            "detail": item.get("detail", ""),
            "at": item.get("at", ""),
            "test": bool(item.get("test")),
        }
        if include_hidden and item.get("stage"):
            entry["stage"] = item.get("stage")
        actions.append(entry)
    status = str(incident.get("status") or "canceled")
    if appears:
        status = "canceled"
    return {
        "id": incident.get("id", ""),
        "at": incident.get("at", ""),
        "source": incident.get("source", ""),
        "tier": incident.get("tier", ""),
        "profile_id": incident.get("profile_id", ""),
        "profile_name": incident.get("profile_name", ""),
        "mode": "test" if mode == "test" else "alert",
        "status": status,
        "escalation_level": _safe_int(incident.get("escalation_level"), 0, 0, 20)
        if (include_hidden or not appears)
        else 0,
        "actions": actions,
        "evidence_id": incident.get("evidence_id", ""),
        "false_alarm": bool(incident.get("false_alarm")),
        "false_alarm_reason": incident.get("false_alarm_reason", ""),
        "long_press": bool(incident.get("long_press")),
        "canceled_at": (
            incident.get("apparent_canceled_at", "")
            if appears
            else incident.get("canceled_at", "")
        ),
        "updated_at": incident.get("updated_at", ""),
    }


def _source_label(source: str) -> str:
    return {
        "hub_button": "the hub button",
        "phone_widget": "the phone companion widget",
        "button": "the paired button",
        "speech": "a locally recognized spoken phrase",
        "test": "test mode",
        "cli": "the command line",
    }.get(source, source or "the panic button")


class PanicSystem:
    """Local panic state, triggers, cancel, duress, profiles, tests and audit."""

    def __init__(
        self,
        root: Any,
        config: Any = None,
        *,
        clock: Optional[Callable[[], float]] = None,
        companion: Any = None,
        convoy: Any = None,
        devices: Any = None,
        link: Any = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.config = config
        self.clock = clock
        self._companion_instance = companion
        self._convoy_instance = convoy
        self._devices_instance = devices
        self._link_instance = link
        self._skillmap_instance = None
        self._lock = _lock_for(self.root)
        self.path = state_path(self.root)
        self.audit_path = audit_path(self.root)

    # -- time and storage ------------------------------------------------
    def _now(self, now: Optional[float] = None) -> float:
        try:
            value = float(now if now is not None else (self.clock() if callable(self.clock) else time.time()))
            if value != value:
                value = time.time()
        except Exception:  # noqa: BLE001 - keep timestamps usable
            value = time.time()
        return value

    def _load(self) -> Dict[str, Any]:
        return _normalize_state(read_private_json(self.root, self.path))

    def _save(self, state: Dict[str, Any], now: Optional[float] = None) -> None:
        state["updated_at"] = iso_stamp(self._now(now))
        write_private_json(
            self.root,
            self.path,
            state,
            error_cls=PanicError,
            invalid_message="the panic state path is not safe to write",
            failure_prefix="the panic state could not be saved",
        )

    def _append_audit(self, entry: Mapping[str, Any]) -> None:
        path = self.audit_path
        if not safe_state_path(self.root, path):
            return
        try:
            append_private_text(path, json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            return

    def _read_audit(self, limit: int = MAX_AUDIT_READ) -> List[Dict[str, Any]]:
        path = self.audit_path
        if not safe_state_path(self.root, path):
            return []
        try:
            if not path.is_file():
                return []
            lines = path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError):
            return []
        out: List[Dict[str, Any]] = []
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                out.append(item)
        return list(reversed(out[-max(1, int(limit)):]))

    def audit_entries(
        self, *, include_hidden: bool = True, limit: int = 100
    ) -> List[Dict[str, Any]]:
        """Return audit entries, newest first.  Hidden entries are duress logs."""
        entries = self._read_audit(max(limit, MAX_AUDIT_READ))
        if not include_hidden:
            entries = [item for item in entries if not item.get("hidden")]
        return entries[: max(1, int(limit))]

    def _audit(
        self,
        event: str,
        *,
        detail: str = "",
        source: str = "panic",
        incident_id: str = "",
        test: bool = False,
        hidden: bool = False,
        meta: Optional[Mapping[str, Any]] = None,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        current = self._now(now)
        entry = {
            "version": AUDIT_SCHEMA_VERSION,
            "id": "pa-" + secrets.token_hex(6),
            "at": iso_stamp(current),
            "event": _clean(event, 60),
            "source": _clean(source, 40) or "panic",
            "incident_id": _clean(incident_id, 60),
            "detail": _clean(detail, 400),
            "test": bool(test),
            "hidden": bool(hidden),
            "meta": {
                _clean(k, 40): (_clean(v, 160) if isinstance(v, str) else v)
                for k, v in (meta or {}).items()
                if _clean(k, 40)
            },
        }
        self._append_audit(entry)
        try:
            category = "alert" if event in (
                "trigger",
                "trigger_suppressed",
                "cancel",
                "duress_cancel",
                "escalation",
                "cancel_failed",
                "cancel_refused_im_ok",
                "false_alarm",
                "test_run",
                "test_stopped",
            ) else "action"
            field_log.record(
                self.root,
                category,
                "panic",
                "Panic: " + entry["event"].replace("_", " "),
                entry["detail"],
                meta=dict(entry["meta"], test=entry["test"], hidden=entry["hidden"]),
            )
        except Exception:  # noqa: BLE001 - the digest mirror must not break panic
            pass
        return entry

    # -- lazy backends ---------------------------------------------------
    def _companion(self) -> Any:
        if self._companion_instance is None:
            from .phone_companion import PhoneCompanion

            self._companion_instance = PhoneCompanion(self.root, self.config, clock=self.clock)
        return self._companion_instance

    def _link(self) -> Any:
        if self._link_instance is None:
            self._link_instance = self._companion().companion_link()
        return self._link_instance

    def _convoy(self) -> Any:
        if self._convoy_instance is None:
            from .field_convoy import Convoy

            self._convoy_instance = Convoy(self.root, clock=self.clock)
        return self._convoy_instance

    def _devices(self) -> Any:
        if self._devices_instance is None:
            from .devices import DeviceManager

            self._devices_instance = DeviceManager(self.root, self.config)
        return self._devices_instance

    def _skillmap(self) -> Any:
        if self._skillmap_instance is None:
            from .field_skillmap import NeighborSkillMap

            self._skillmap_instance = NeighborSkillMap(self.root, clock=self.clock)
        return self._skillmap_instance

    def _volunteer_surfacing(self, mesh_ready: bool) -> Dict[str, Any]:
        """Surface opt-in neighbors as volunteers without alerting them."""
        try:
            rows = self._skillmap().list_neighbors()
            available = True
        except Exception:  # noqa: BLE001 - report the map as unavailable
            rows = []
            available = False
        volunteers: List[Dict[str, Any]] = []
        total = 0
        for row in rows:
            if not isinstance(row, Mapping) or not row.get("consent"):
                continue
            name = _clean(row.get("name"), 80)
            if not name:
                continue
            total += 1
            if len(volunteers) >= MAX_SURFACED_VOLUNTEERS:
                continue
            skills: List[str] = []
            raw_skills = row.get("skills")
            if isinstance(raw_skills, list):
                for skill in raw_skills:
                    clean_skill = _clean(skill, 60)
                    if clean_skill and clean_skill not in skills and len(skills) < 8:
                        skills.append(clean_skill)
            volunteers.append(
                {
                    "name": name,
                    "area": _clean(row.get("area"), 100) or "Unassigned",
                    "grid": _clean(row.get("grid"), 12),
                    "skills": skills,
                    "contact_preference": _clean(row.get("contact_preference"), 120),
                }
            )
        return {
            "available": available,
            "count": total,
            "shown": len(volunteers),
            "volunteers": volunteers,
            "alerted": False,
            "mesh_ready": bool(mesh_ready),
            "note": VOLUNTEER_NOTE,
        }

    def _volunteer_lines(self, block: Mapping[str, Any]) -> List[str]:
        if block.get("available") is False:
            return ["Neighbor Skill Map is unavailable. No opt-in volunteers are shown."]
        lines: List[str] = []
        for item in block.get("volunteers") or []:
            where = str(item.get("area") or "Unassigned")
            if item.get("grid"):
                where += ", grid " + str(item.get("grid"))
            skills = ", ".join(item.get("skills") or []) or "skills not listed"
            contact = item.get("contact_preference") or "contact preference not set"
            lines.append(
                f"Opt-in volunteer {item.get('name')} ({where}): {skills}; "
                f"{contact}; not alerted automatically."
            )
        total = block.get("count") or 0
        shown = block.get("shown") or 0
        if total > shown:
            lines.append(f"Showing {shown} of {total} opt-in volunteers.")
        return lines

    def _link_paired(self) -> bool:
        try:
            snapshot = self._companion().link_status()
            return bool(snapshot.get("paired"))
        except Exception:  # noqa: BLE001 - honest not-paired
            return False

    def _mesh_status(self) -> Dict[str, Any]:
        try:
            raw = self._convoy().status()
        except Exception:  # noqa: BLE001 - not ready
            raw = {}
        in_convoy = bool(raw.get("in_convoy"))
        share_alerts = bool(raw.get("share_alerts")) if in_convoy else False
        convoy = raw.get("convoy") if isinstance(raw.get("convoy"), Mapping) else {}
        return {
            "in_convoy": in_convoy,
            "alerts_shared": share_alerts,
            "ready": bool(in_convoy and share_alerts),
            "convoy_name": _clean(convoy.get("name") if isinstance(convoy, Mapping) else "", 80),
        }

    # -- public configuration status ------------------------------------
    def _secrets_status(self, state: Mapping[str, Any]) -> Dict[str, bool]:
        secrets_raw = state.get("secrets") or {}
        return {
            "panic_phrase": bool(secrets_raw.get("panic_phrase")),
            "duress_phrase": bool(secrets_raw.get("duress_phrase")),
            "cancel_passphrase": bool(secrets_raw.get("cancel_passphrase")),
            "duress_cancel_passphrase": bool(secrets_raw.get("duress_cancel_passphrase")),
        }

    def _wizard_steps(self, state: Mapping[str, Any]) -> List[Dict[str, Any]]:
        flags = self._secrets_status(state)
        incidents = state.get("incidents") or []
        tested = any(item.get("mode") == "test" for item in incidents)
        done_map = {
            "phrases": flags["panic_phrase"] and flags["duress_phrase"],
            "passphrases": flags["cancel_passphrase"] and flags["duress_cancel_passphrase"],
            "profile": any(
                item["id"] == state.get("default_profile") and item.get("actions")
                for item in state.get("profiles") or []
            ),
            "contacts": bool(state.get("contacts")),
            "button": bool(state.get("buttons")),
            "test": tested,
        }
        steps: List[Dict[str, Any]] = []
        for index, (ident, title, body, required) in enumerate(_WIZARD_STEPS, start=1):
            steps.append(
                {
                    "step": index,
                    "id": ident,
                    "title": title,
                    "body": body,
                    "required": required,
                    "done": bool(done_map.get(ident)),
                }
            )
        return steps

    def _wizard_public(self, state: Mapping[str, Any]) -> Dict[str, Any]:
        steps = self._wizard_steps(state)
        incomplete = [item for item in steps if item["required"] and not item["done"]]
        next_step = incomplete[0]["step"] if incomplete else 0
        required_done = all(item["done"] for item in steps if item["required"])
        wizard = state.get("wizard") or {}
        return {
            "steps": steps,
            "current": _safe_int(wizard.get("step"), 1, 1, len(_WIZARD_STEPS)),
            "next_step": next_step,
            "required_done": required_done,
            "completed": bool(wizard.get("completed")),
            "completed_at": wizard.get("completed_at", ""),
        }

    def who_alerted(
        self, state: Optional[Mapping[str, Any]] = None, profile_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """State exactly who is alerted, over which channel, and what is ready."""
        current = dict(state) if isinstance(state, Mapping) else self._load()
        chosen = None
        wanted = _clean(profile_id, 40) or str(current.get("default_profile") or "")
        for item in current.get("profiles") or []:
            if item.get("id") == wanted:
                chosen = item
                break
        if chosen is None and current.get("profiles"):
            chosen = current["profiles"][0]
        link_paired = self._link_paired()
        mesh = self._mesh_status()
        action_kinds = {
            str(item.get("kind") or "")
            for item in ((chosen or {}).get("actions") or [])
            if isinstance(item, Mapping)
        }
        has_silent = "silent_alert" in action_kinds
        has_call_text = "call_text" in action_kinds
        deliveries: List[Dict[str, Any]] = []
        if has_silent:
            deliveries.append(
                {
                    "target": "Phone companion page (home Wi-Fi)",
                    "channel": "companion_page",
                    "reachable": True,
                    "detail": "Critical alert shown on the local companion page. No cloud account is used.",
                }
            )
            deliveries.append(
                {
                    "target": "Encrypted phone link (away from home)",
                    "channel": "companion_link",
                    "reachable": link_paired,
                    "detail": (
                        "Paired. Panic alerts are queued for the sealed phone link."
                        if link_paired
                        else "Not paired. Away-from-home phone alerts are not sent yet."
                    ),
                }
            )
            deliveries.append(
                {
                    "target": "Convoy mesh alert (Meshtastic bridge)",
                    "channel": "mesh",
                    "reachable": mesh["ready"],
                    "detail": (
                        "Ready. Alerts are queued to the local convoy radio bridge. Delivery is not confirmed."
                        if mesh["ready"]
                        else "Not ready. Pair a convoy and turn alerts sharing on for mesh fallback."
                    ),
                }
            )
        if has_call_text and not has_silent:
            deliveries.append(
                {
                    "target": "Encrypted phone link (away from home)",
                    "channel": "companion_link",
                    "reachable": link_paired,
                    "detail": (
                        "Paired. Panic alerts are queued for the sealed phone link."
                        if link_paired
                        else "Not paired. Away-from-home phone alerts are not sent yet."
                    ),
                }
            )
        for contact in current.get("contacts") or []:
            name = contact["name"]
            channel = contact["channel"]
            if channel == "call_text":
                if not has_call_text:
                    continue
                deliveries.append(
                    {
                        "target": name,
                        "channel": "call_text",
                        "reachable": link_paired,
                        "detail": (
                            "Call and text prompt queued to the paired phone companion. The phone shows the prompt; OffGrid does not dial by itself."
                            if link_paired
                            else "Needs a paired phone link. OffGrid does not call or text automatically without a connection."
                        ),
                    }
                )
            else:
                if not has_silent:
                    continue
                if channel == "mesh":
                    deliveries.append(
                        {
                            "target": name,
                            "channel": "mesh",
                            "reachable": mesh["ready"],
                            "detail": "Alert text queued to the convoy mesh bridge. Delivery is not confirmed.",
                        }
                    )
                else:
                    deliveries.append(
                        {
                            "target": name,
                            "channel": "companion",
                            "reachable": True,
                            "detail": "Alert shown on the phone companion page and sent to the sealed link when paired.",
                        }
                    )
        lines = []
        for item in deliveries:
            state_text = "ready" if item["reachable"] else "not ready"
            lines.append(f"{item['target']} ({item['channel']}): {state_text}")
        volunteer_surfacing = self._volunteer_surfacing(mesh["ready"])
        return {
            "profile_id": chosen["id"] if chosen else "",
            "profile_name": chosen["name"] if chosen else "",
            "actions": [item["kind"] for item in (chosen or {}).get("actions", [])],
            "deliveries": deliveries,
            "lines": lines,
            "volunteer_surfacing": volunteer_surfacing,
            "volunteer_lines": self._volunteer_lines(volunteer_surfacing),
            "automatic_911": False,
            "emergency_note": EMERGENCY_NOTE,
            "offline_note": OFFLINE_NOTE,
            "mesh_ready": mesh["ready"],
            "link_paired": link_paired,
        }

    # -- snapshot --------------------------------------------------------
    def snapshot(
        self, *, include_hidden: bool = False, profile_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Return the panic dashboard state.

        The default view is the owner-facing (and shared-device) view: after a
        duress cancel it looks canceled.  ``include_hidden=True`` is for the
        owner CLI and tests and shows the true active state.
        """
        with self._lock:
            state = self._load()
            now = self._now()
            active = _active_incident(state)
            if active is None:
                status = "idle"
            elif active.get("mode") == "test":
                status = "test"
            elif active.get("appears_canceled") and not include_hidden:
                status = "canceled"
            else:
                status = "active"
            flags = self._secrets_status(state)
            cooldown_seconds = int(state.get("cooldown_seconds") or DEFAULT_COOLDOWN_SECONDS)
            cooldown_remaining = 0
            if active is None:
                last_end = parse_iso_stamp((state.get("cooldown") or {}).get("last_end_at"))
                if last_end is not None:
                    remaining = cooldown_seconds - (now - last_end)
                    if remaining > 0:
                        cooldown_remaining = int(remaining + 0.999)
            profiles = [_profile_public(item) for item in state.get("profiles") or []]
            incidents_public = [
                _public_incident(item, include_hidden=include_hidden)
                for item in (state.get("incidents") or [])[-10:]
            ]
            incidents_public.reverse()
            snapshot: Dict[str, Any] = {
                "ok": True,
                "status": status,
                "status_label": {
                    "idle": "Ready",
                    "active": "PANIC ALERT ACTIVE",
                    "test": "Test mode active",
                    "canceled": "Canceled",
                }.get(status, status),
                "alert_active": status == "active",
                "test_active": status == "test",
                "current": _public_incident(active, include_hidden=include_hidden)
                if active is not None
                else None,
                "profiles": profiles,
                "default_profile": state.get("default_profile", DEFAULT_PROFILE_ID),
                "actions_catalog": [
                    {
                        "kind": kind,
                        "label": ACTION_LABELS.get(kind, kind),
                        "options": list(ACTION_OPTIONS.get(kind, ())),
                    }
                    for kind in ACTION_KINDS
                ],
                "setup": {
                    "panic_phrase_set": flags["panic_phrase"],
                    "duress_phrase_set": flags["duress_phrase"],
                    "cancel_passphrase_set": flags["cancel_passphrase"],
                    "duress_cancel_passphrase_set": flags["duress_cancel_passphrase"],
                    "ready_for_cancel": flags["cancel_passphrase"],
                },
                "wizard": self._wizard_public(state),
                "buttons": [dict(item) for item in state.get("buttons") or []],
                "contacts": [dict(item) for item in state.get("contacts") or []],
                "cooldown_seconds": cooldown_seconds,
                "cooldown_remaining": cooldown_remaining,
                "false_alarms": [dict(item) for item in (state.get("false_alarms") or [])[-20:]][::-1],
                "incidents": incidents_public,
                "audit": self.audit_entries(include_hidden=include_hidden, limit=40),
                "who_alerted": self.who_alerted(state=state, profile_id=profile_id),
                "automatic_911": False,
                "emergency_note": EMERGENCY_NOTE,
                "speech_note": SPEECH_NOTE,
                "offline_note": OFFLINE_NOTE,
                "weapon_note": WEAPON_NOTE,
                "duress_note": DURESS_NOTE,
                "updated_at": iso_stamp(now),
            }
            if include_hidden:
                true_active = active is not None and active.get("mode") != "test"
                snapshot["true_active"] = true_active
                snapshot["true_status"] = (
                    "active"
                    if true_active
                    else ("test" if active is not None and active.get("mode") == "test" else "idle")
                )
                snapshot["hidden_active"] = bool(active and active.get("appears_canceled"))
            return snapshot

    # -- configuration ---------------------------------------------------
    def _find_profile(
        self, state: Mapping[str, Any], profile_id: Optional[str]
    ) -> Dict[str, Any]:
        wanted = _clean(profile_id, 40) or str(state.get("default_profile") or "")
        for item in state.get("profiles") or []:
            if item.get("id") == wanted:
                return item
        for item in state.get("profiles") or []:
            if item.get("id") == state.get("default_profile"):
                return item
        profiles = state.get("profiles") or []
        if not profiles:
            raise PanicError("No response profile is set. Save one in the panic setup.")
        return profiles[0]

    def save_phrases(
        self,
        *,
        panic_phrase: Any = None,
        duress_phrase: Any = None,
        cancel_passphrase: Any = None,
        duress_cancel_passphrase: Any = None,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            state = self._load()
            changed: List[str] = []
            items = (
                ("panic_phrase", panic_phrase, "panic phrase"),
                ("duress_phrase", duress_phrase, "quiet duress phrase"),
                ("cancel_passphrase", cancel_passphrase, "cancel passphrase"),
                ("duress_cancel_passphrase", duress_cancel_passphrase, "duress cancel passphrase"),
            )
            # Validate every supplied secret before saving any of them.
            pending: Dict[str, Any] = {}
            for field_name, value, label in items:
                if value is None:
                    continue
                raw = _challenge_secret(value, label, field=field_name)
                pending[field_name] = raw
            if not pending:
                return {
                    "ok": True,
                    "saved": [],
                    "setup": self._secrets_public(state),
                    "message": "No phrase or passphrase was changed.",
                }
            temp_state = {"secrets": dict(state["secrets"])}
            for field_name, raw in pending.items():
                if field_name in ("cancel_passphrase", "duress_cancel_passphrase") and _is_im_ok(raw):
                    raise PanicError("I'm OK never cancels a panic alert.")
                if field_name == "cancel_passphrase" and _verify_secret(
                    raw, temp_state["secrets"].get("duress_cancel_passphrase")
                ):
                    raise PanicError("The cancel passphrase and the duress cancel passphrase must be different.")
                if field_name == "duress_cancel_passphrase" and _verify_secret(
                    raw, temp_state["secrets"].get("cancel_passphrase")
                ):
                    raise PanicError("The cancel passphrase and the duress cancel passphrase must be different.")
                if field_name == "panic_phrase" and _verify_secret(
                    raw, temp_state["secrets"].get("duress_phrase")
                ):
                    raise PanicError("The panic phrase and the quiet duress phrase must be different.")
                if field_name == "duress_phrase" and _verify_secret(
                    raw, temp_state["secrets"].get("panic_phrase")
                ):
                    raise PanicError("The panic phrase and the quiet duress phrase must be different.")
                temp_state["secrets"][field_name] = _hash_secret(raw)
                changed.append(field_name)
            state["secrets"] = temp_state["secrets"]
            self._audit(
                "config_updated",
                detail="Saved panic phrases and passphrases: " + ", ".join(changed) + ".",
                meta={"fields": ",".join(changed)},
                now=now,
            )
            if all(self._secrets_status(state).values()) and state["wizard"]["step"] < 2:
                state["wizard"]["step"] = 2
            self._save(state, now)
            return {
                "ok": True,
                "saved": changed,
                "setup": self._secrets_public(state),
                "message": "Saved. Secrets are stored only as salted hashes.",
            }

    def _secrets_public(self, state: Mapping[str, Any]) -> Dict[str, bool]:
        flags = self._secrets_status(state)
        return {
            "panic_phrase_set": flags["panic_phrase"],
            "duress_phrase_set": flags["duress_phrase"],
            "cancel_passphrase_set": flags["cancel_passphrase"],
            "duress_cancel_passphrase_set": flags["duress_cancel_passphrase"],
        }

    def save_profile(
        self,
        name: Any,
        actions: Any,
        description: Any = "",
        profile_id: Any = "",
        *,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        payload = {
            "id": _clean(profile_id, 40),
            "name": name,
            "description": description,
            "actions": actions,
        }
        cleaned = _clean_profile(payload)
        with self._lock:
            state = self._load()
            existing_index = None
            for index, item in enumerate(state["profiles"]):
                if item["id"] == cleaned["id"]:
                    existing_index = index
                    break
                if item["name"].casefold() == cleaned["name"].casefold():
                    raise PanicError("A response profile with that name already exists.")
            if existing_index is None:
                if len(state["profiles"]) >= MAX_PROFILES:
                    raise PanicError("Too many response profiles are saved. Remove is not supported.")
                cleaned["builtin"] = False
                state["profiles"].append(cleaned)
                verb = "Created"
            else:
                cleaned["builtin"] = bool(state["profiles"][existing_index].get("builtin"))
                state["profiles"][existing_index] = cleaned
                verb = "Updated"
            self._audit(
                "config_updated",
                detail=f"{verb} response profile '{cleaned['name']}'.",
                meta={"profile": cleaned["id"]},
                now=now,
            )
            self._save(state, now)
            profile = _profile_public(cleaned)
            return {
                "ok": True,
                "profile": profile,
                "profiles": [_profile_public(item) for item in state["profiles"]],
                "message": f"{verb} response profile '{cleaned['name']}'.",
            }

    def set_default_profile(self, profile_id: Any, *, now: Optional[float] = None) -> Dict[str, Any]:
        wanted = _clean(profile_id, 40)
        with self._lock:
            state = self._load()
            found = None
            for item in state["profiles"]:
                if item["id"] == wanted:
                    found = item
                    break
            if found is None:
                raise PanicError("That response profile was not found.")
            state["default_profile"] = found["id"]
            self._audit(
                "config_updated",
                detail=f"Default response profile set to '{found['name']}'.",
                meta={"profile": found["id"]},
                now=now,
            )
            self._save(state, now)
            return {
                "ok": True,
                "default_profile": found["id"],
                "profile": _profile_public(found),
                "message": f"Default response profile is '{found['name']}'.",
            }

    def save_contacts(self, contacts: Any, *, now: Optional[float] = None) -> Dict[str, Any]:
        if not isinstance(contacts, list):
            raise PanicError("Send a list of trusted contacts.")
        cleaned: List[Dict[str, str]] = []
        for item in contacts[:MAX_CONTACTS]:
            contact = _normalize_contact(item)
            if contact is None:
                raise PanicError("Each trusted contact needs a name and a valid channel.")
            if contact not in cleaned:
                cleaned.append(contact)
        if len(cleaned) > MAX_CONTACTS:
            raise PanicError(f"Keep trusted contacts to {MAX_CONTACTS} or fewer.")
        with self._lock:
            state = self._load()
            state["contacts"] = cleaned
            self._audit(
                "config_updated",
                detail=f"Saved {len(cleaned)} trusted contact(s).",
                meta={"count": len(cleaned)},
                now=now,
            )
            self._save(state, now)
            return {
                "ok": True,
                "contacts": [dict(item) for item in cleaned],
                "message": f"Saved {len(cleaned)} trusted contact(s).",
            }

    def set_cooldown(self, seconds: Any, *, now: Optional[float] = None) -> Dict[str, Any]:
        try:
            value = int(seconds)
        except (TypeError, ValueError):
            raise PanicError("Cooldown must be a whole number of seconds.")
        if value < MIN_COOLDOWN_SECONDS or value > MAX_COOLDOWN_SECONDS:
            raise PanicError(
                f"Cooldown must be between {MIN_COOLDOWN_SECONDS} and {MAX_COOLDOWN_SECONDS} seconds."
            )
        with self._lock:
            state = self._load()
            state["cooldown_seconds"] = value
            self._audit(
                "config_updated",
                detail=f"Anti-spam cooldown set to {value} seconds.",
                meta={"cooldown_seconds": value},
                now=now,
            )
            self._save(state, now)
            return {
                "ok": True,
                "cooldown_seconds": value,
                "message": f"Anti-spam cooldown is {value} seconds.",
            }

    # -- physical buttons ------------------------------------------------
    def pair_button(
        self,
        kind: Any,
        label: Any,
        gesture: Any = "press",
        *,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        chosen_kind = str(kind or "").strip().lower()
        if chosen_kind not in BUTTON_KINDS:
            raise PanicError("Button kind must be zigbee or ble.")
        clean_label = _clean(label, 60)
        if not clean_label:
            raise PanicError("Give the button a short name.")
        if _WEAPON_RE.search(clean_label):
            raise PanicError("No weaponized response is allowed.")
        chosen_gesture = str(gesture or "press").strip().lower()
        if chosen_gesture not in BUTTON_GESTURES:
            raise PanicError("Button gesture must be press, long_press or both.")
        stamp = iso_stamp(self._now(now))
        button = {
            "id": "btn-" + secrets.token_hex(6),
            "kind": chosen_kind,
            "label": clean_label,
            "gesture": chosen_gesture,
            "paired_at": stamp,
        }
        if chosen_kind == "zigbee":
            steps = [
                "Put the Zigbee coordinator or hub into pairing mode.",
                "Hold the button for 5 seconds until its light blinks.",
                f"Wait for the new button '{clean_label}' to appear, then press it once to confirm.",
                "Press and hold for 3 seconds to test a long press in test mode.",
            ]
        else:
            steps = [
                "Open the Bluetooth settings on the hub computer.",
                "Hold the BLE button for 3 seconds until its light blinks.",
                f"Choose the new button '{clean_label}' when it appears.",
                "Press and hold for 3 seconds to test a long press in test mode.",
            ]
        with self._lock:
            state = self._load()
            if len(state["buttons"]) >= MAX_BUTTONS:
                raise PanicError("Too many paired buttons are saved.")
            state["buttons"].append(button)
            self._audit(
                "button_paired",
                detail=f"Guided setup saved for {chosen_kind} button '{clean_label}' ({chosen_gesture}).",
                meta={"button": button["id"], "kind": chosen_kind, "gesture": chosen_gesture},
                now=now,
            )
            if state["wizard"]["step"] < 5:
                state["wizard"]["step"] = 5
            self._save(state, now)
            return {
                "ok": True,
                "button": dict(button),
                "pairing_steps": steps,
                "note": (
                    "OffGrid records the guided pairing setup. It does not claim radio "
                    "hardware was tested or that the button joined a network."
                ),
            }

    # -- snapshots of evidence ------------------------------------------
    def _save_evidence(
        self,
        incident: Dict[str, Any],
        action: Mapping[str, Any],
        *,
        test: bool,
        now: float,
    ) -> Dict[str, Any]:
        ident = "ev-" + secrets.token_hex(6)
        record = {
            "version": 1,
            "id": ident,
            "at": iso_stamp(now),
            "incident_id": incident["id"],
            "trigger": incident.get("source", ""),
            "tier": incident.get("tier", ""),
            "profile": incident.get("profile_name", ""),
            "test": bool(test),
            "camera": _clean(action.get("params", {}).get("camera"), 80) or "default",
            "video_status": "test_only" if test else "metadata_only",
            "note": (
                "Test mode: evidence metadata only. Nothing was recorded."
                if test
                else "No camera adapter is connected. OffGrid saved the trigger evidence record; it did not record video."
            ),
            "action_kinds": [item.get("kind") for item in incident.get("actions", [])],
        }
        path = evidence_dir(self.root) / f"{ident}.json"
        write_private_json(
            self.root,
            path,
            record,
            error_cls=PanicError,
            invalid_message="the panic evidence path is not safe to write",
            failure_prefix="the panic evidence could not be saved",
        )
        return record

    # -- action execution ------------------------------------------------
    def _device_set(self, params: Mapping[str, Any]) -> Dict[str, Any]:
        device = _clean(params.get("device"), 80)
        point = _clean(params.get("point"), 80)
        value: Any = params.get("value", "")
        if not device or not point:
            return {
                "status": "needs_setup",
                "detail": "Choose a device and point in the profile before this action can run.",
            }
        if value == "":
            value = "on"
        try:
            manager = self._devices()
        except Exception as exc:  # noqa: BLE001 - honest unavailable
            return {
                "status": "unavailable",
                "detail": "Device control is not available: " + _clean(exc, 140),
            }
        try:
            result = manager.set(device, point, value, source="panic")
        except Exception as exc:  # noqa: BLE001 - honest refusal
            return {"status": "refused", "detail": _clean(exc, 200)}
        ok = bool(getattr(result, "ok", False))
        detail = _clean(getattr(result, "detail", ""), 200) or ("Set." if ok else "Refused.")
        return {
            "status": "done" if ok else "refused",
            "detail": detail,
            "device": device,
            "point": point,
        }

    def _run_action(
        self,
        state: Dict[str, Any],
        incident: Dict[str, Any],
        action: Mapping[str, Any],
        *,
        test: bool,
        quiet: bool,
        now: float,
    ) -> Dict[str, Any]:
        kind = str(action.get("kind") or "")
        params = action.get("params") if isinstance(action.get("params"), Mapping) else {}
        base: Dict[str, Any] = {"kind": kind, "test": bool(test)}
        if test:
            detail_map = {
                "silent_alert": "would send a silent alert to the listed contacts and mesh fallback",
                "alarm_lights": "would turn on the loud alarm and lights",
                "camera_record": "would save a camera evidence record",
                "lock_unlock": "would send the lock command",
                "valve_power": "would send the valve or power command",
                "rover_drone_look": "would log a simulated go-look request",
                "call_text": "would queue a call or text prompt on the paired phone",
            }
            base.update(
                {
                    "status": "dry_run",
                    "detail": "Test mode: "
                    + detail_map.get(kind, "would run this action")
                    + ". No alert, device switch or call was sent.",
                }
            )
            return base
        if kind == "silent_alert":
            profile_name = incident.get("profile_name", "Response profile")
            source_label = _source_label(str(incident.get("source") or ""))
            title = "Panic alert"
            body = (
                f"Panic triggered from {source_label}. Profile: {profile_name}. "
                "Cancel needs the owner passphrase."
            )
            alert_ok = False
            alert_id = ""
            try:
                alert = self._companion().add_alert(
                    "critical",
                    title,
                    body,
                    source="panic",
                    key=f"{incident['id']}-{incident.get('escalation_level', 0)}",
                    now=now,
                )
                alert_ok = True
                alert_id = _clean(alert.get("id") if isinstance(alert, Mapping) else "", 60)
            except Exception as exc:  # noqa: BLE001 - honest failure
                base.update(
                    {
                        "status": "failed",
                        "detail": "The local companion alert could not be saved: " + _clean(exc, 140),
                    }
                )
                return base
            link_queued = False
            if self._link_paired() and alert_ok and alert_id:
                try:
                    self._link().queue_alert(alert, now=now)
                    link_queued = True
                except Exception:  # noqa: BLE001 - queue failure is reported honestly
                    link_queued = False
            mesh = self._mesh_status()
            mesh_queued = False
            if mesh["ready"]:
                try:
                    text = (
                        f"OffGrid panic alert: {profile_name}. Trigger: {source_label}. "
                        "Cancel needs the owner passphrase."
                    )
                    self._convoy().send_alert(text[:240])
                    mesh_queued = True
                except Exception:  # noqa: BLE001 - mesh failure reported honestly
                    mesh_queued = False
            volunteer_surfacing = self._volunteer_surfacing(mesh["ready"])
            status = "queued" if (link_queued or mesh_queued) else "local_alert"
            parts = ["Shown on the phone companion page."]
            if link_queued:
                parts.append("Queued for the sealed phone link.")
            if mesh_queued:
                parts.append("Queued to the convoy mesh bridge; delivery is not confirmed.")
            if not mesh_queued:
                parts.append("Mesh fallback is not ready." if not mesh["ready"] else "Mesh queue was not accepted.")
            if volunteer_surfacing["count"]:
                parts.append(
                    f"{volunteer_surfacing['count']} opt-in volunteer(s) surfaced from the "
                    "Neighbor Skill Map; they are not alerted automatically."
                )
            if not link_queued:
                parts.append("Encrypted phone link is not paired.")
            base.update(
                {
                    "status": status,
                    "detail": " ".join(parts),
                    "alert_id": alert_id,
                    "link_queued": link_queued,
                    "mesh_queued": mesh_queued,
                    "volunteers_surfaced": volunteer_surfacing["count"],
                }
            )
            return base
        if kind == "alarm_lights":
            if quiet:
                base.update(
                    {
                        "status": "skipped_duress",
                        "detail": "Quiet duress trigger: loud alarm and lights skipped.",
                    }
                )
                return base
            params_note = _clean(params.get("note"), 80)
            result = self._device_set(params) if params.get("device") else {
                "status": "local_state",
                "detail": "No light device is selected. The loud alarm state is shown on the hub and companion; no physical siren hardware is tested.",
            }
            base.update(
                {
                    "status": result["status"],
                    "detail": result["detail"],
                    "siren": "on",
                }
            )
            if params_note:
                base["note"] = params_note
            return base
        if kind == "camera_record":
            try:
                record = self._save_evidence(incident, action, test=False, now=now)
            except Exception as exc:  # noqa: BLE001 - honest failure
                base.update(
                    {
                        "status": "failed",
                        "detail": "The evidence record could not be saved: " + _clean(exc, 140),
                    }
                )
                return base
            incident["evidence_id"] = record["id"]
            base.update(
                {
                    "status": "metadata_saved",
                    "detail": (
                        "Evidence record saved locally ("
                        + record["id"]
                        + "). No camera adapter is connected, so no video was recorded."
                    ),
                    "evidence_id": record["id"],
                }
            )
            return base
        if kind == "lock_unlock":
            result = self._device_set(params)
            base.update({"status": result["status"], "detail": result["detail"]})
            if result.get("device"):
                base["device"] = result["device"]
                base["point"] = result["point"]
            return base
        if kind == "valve_power":
            result = self._device_set(params)
            base.update({"status": result["status"], "detail": result["detail"]})
            if result.get("device"):
                base["device"] = result["device"]
                base["point"] = result["point"]
            return base
        if kind == "rover_drone_look":
            target = _clean(params.get("target"), 80) or "the nearest rover or drone"
            base.update(
                {
                    "status": "simulated",
                    "detail": (
                        "Simulation only: a go-look request for "
                        + target
                        + " was logged. Existing FAA rules and human-confirmation gates are unchanged and were not bypassed."
                    ),
                    "simulation": True,
                }
            )
            return base
        if kind == "call_text":
            contact_name = _clean(params.get("contact"), 60)
            contact_text = contact_name or "the listed trusted contacts"
            if self._link_paired():
                queued = False
                try:
                    self._link().queue_message(
                        f"Panic alert: show the call and text prompt for {contact_text}. OffGrid never dials by itself.",
                        title="Panic call or text prompt",
                        now=now,
                    )
                    queued = True
                except Exception:  # noqa: BLE001 - honest unavailable
                    queued = False
                if queued:
                    base.update(
                        {
                            "status": "queued",
                            "detail": (
                                "Call and text prompt queued to the paired phone companion for "
                                + contact_text
                                + ". The phone shows the prompt; OffGrid does not dial or call 911 automatically."
                            ),
                            "automatic_911": False,
                        }
                    )
                else:
                    base.update(
                        {
                            "status": "failed",
                            "detail": "The phone link could not queue the call or text prompt.",
                            "automatic_911": False,
                        }
                    )
            else:
                base.update(
                    {
                        "status": "unavailable",
                        "detail": (
                            "No paired phone connection. OffGrid does not call or text anyone by itself and never calls 911 automatically."
                        ),
                        "automatic_911": False,
                    }
                )
            return base
        base.update({"status": "unknown", "detail": "Unknown action kind."})
        return base

    def _execute_profile(
        self,
        state: Dict[str, Any],
        incident: Dict[str, Any],
        profile: Mapping[str, Any],
        *,
        test: bool,
        quiet: bool,
        now: float,
        stage: str = "",
        hidden: bool = False,
    ) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        for action in profile.get("actions") or []:
            kind = str(action.get("kind") or "")
            if quiet and kind == "alarm_lights":
                result = {
                    "kind": kind,
                    "test": False,
                    "status": "skipped_duress",
                    "detail": "Quiet duress trigger: loud alarm and lights skipped.",
                    "hidden": True,
                }
            else:
                result = self._run_action(
                    state, incident, action, test=test, quiet=quiet, now=now
                )
                if hidden:
                    result["hidden"] = True
            result["at"] = iso_stamp(now)
            if stage:
                result["stage"] = stage
            incident.setdefault("actions", []).append(result)
            self._audit(
                "test_action" if test else "action",
                detail=f"{kind}: {result.get('status', '')}. {result.get('detail', '')}",
                incident_id=incident["id"],
                test=bool(test),
                hidden=bool(hidden or result.get("hidden")),
                meta={
                    "kind": kind,
                    "status": result.get("status", ""),
                    "stage": stage or "initial",
                    "trigger_source": incident.get("source", ""),
                },
                now=now,
            )
            results.append(result)
        return results

    # -- triggers --------------------------------------------------------
    def _trigger_locked(
        self,
        state: Dict[str, Any],
        *,
        source: str,
        tier: str,
        profile_id: Optional[str],
        long_press: bool,
        test: bool,
        mode: str,
        now: float,
        button_id: str = "",
    ) -> Dict[str, Any]:
        chosen_source = source if source in TRIGGER_SOURCES else "hub_button"
        chosen_tier = tier if tier in TRIGGER_TIERS else "hub"
        stamp = iso_stamp(now)
        active = _active_incident(state)
        if test:
            if active is not None and active.get("mode") != "test":
                hidden = bool(active.get("appears_canceled"))
                if hidden:
                    self._audit(
                        "trigger_suppressed",
                        detail="Test mode did not start.",
                        source="test",
                        incident_id=active["id"],
                        test=True,
                        hidden=True,
                        meta={"reason": "real_alert_active"},
                        now=now,
                    )
                    self._save(state, now)
                    return {
                        "ok": True,
                        "triggered": False,
                        "suppressed": True,
                        "test": True,
                        "reason": "real_alert_active",
                        "message": "Test mode did not start.",
                    }
                self._audit(
                    "trigger_suppressed",
                    detail="Test mode was not started while a real panic alert is active.",
                    source="test",
                    incident_id=active["id"],
                    test=True,
                    hidden=True,
                    meta={"reason": "real_alert_active"},
                    now=now,
                )
                self._save(state, now)
                return {
                    "ok": True,
                    "triggered": False,
                    "suppressed": True,
                    "test": True,
                    "reason": "real_alert_active",
                    "message": "A real panic alert is active. Test mode did not start.",
                }
            if active is not None and active.get("mode") == "test":
                active["status"] = "canceled"
                active["canceled_at"] = stamp
                active["canceled_with"] = "test"
                active["updated_at"] = stamp
                self._audit(
                    "test_stopped",
                    detail="Previous test run was closed by a new test.",
                    source="test",
                    incident_id=active["id"],
                    test=True,
                    now=now,
                )
        else:
            if active is not None:
                hidden = bool(active.get("appears_canceled"))
                if hidden:
                    # Outwardly this looks like a canceled alert, so report the
                    # normal cooldown suppression instead of revealing an alert.
                    cooldown_seconds = int(state.get("cooldown_seconds") or DEFAULT_COOLDOWN_SECONDS)
                    last_end = parse_iso_stamp((state.get("cooldown") or {}).get("last_end_at"))
                    remaining = 0
                    if last_end is not None:
                        leftover = cooldown_seconds - (now - last_end)
                        if leftover > 0:
                            remaining = int(leftover + 0.999)
                    self._audit(
                        "trigger_suppressed",
                        detail="Panic trigger ignored by the anti-spam cooldown.",
                        source=chosen_source,
                        incident_id=active["id"],
                        hidden=True,
                        meta={"reason": "cooldown", "remaining": remaining, "long_press": bool(long_press)},
                        now=now,
                    )
                    self._save(state, now)
                    result = {
                        "ok": True,
                        "triggered": False,
                        "suppressed": True,
                        "reason": "cooldown",
                        "message": "The panic trigger was ignored by the anti-spam cooldown.",
                    }
                    if remaining > 0:
                        result["cooldown_remaining"] = remaining
                    return result
                self._audit(
                    "trigger_suppressed",
                    detail="Panic trigger ignored because an alert is already active.",
                    source=chosen_source,
                    incident_id=active["id"],
                    hidden=hidden,
                    meta={"reason": "already_active", "long_press": bool(long_press)},
                    now=now,
                )
                self._save(state, now)
                return {
                    "ok": True,
                    "triggered": False,
                    "suppressed": True,
                    "reason": "already_active",
                    "message": "The panic trigger was ignored because an alert is already active.",
                }
            cooldown_seconds = int(state.get("cooldown_seconds") or DEFAULT_COOLDOWN_SECONDS)
            last_end = parse_iso_stamp((state.get("cooldown") or {}).get("last_end_at"))
            if (
                not long_press
                and last_end is not None
                and (now - last_end) < cooldown_seconds
            ):
                remaining = int(cooldown_seconds - (now - last_end) + 0.999)
                self._audit(
                    "trigger_suppressed",
                    detail=f"Panic trigger ignored by the {cooldown_seconds}-second anti-spam cooldown.",
                    source=chosen_source,
                    meta={"reason": "cooldown", "remaining": remaining},
                    now=now,
                )
                self._save(state, now)
                return {
                    "ok": True,
                    "triggered": False,
                    "suppressed": True,
                    "reason": "cooldown",
                    "cooldown_remaining": remaining,
                    "message": "The panic trigger was ignored by the anti-spam cooldown.",
                }
        chosen_profile = self._find_profile(state, profile_id)
        chosen_mode = "test" if test else ("duress" if mode == "duress" else "alert")
        incident = {
            "id": "panic-" + secrets.token_hex(6),
            "at": stamp,
            "source": "test" if test else chosen_source,
            "tier": chosen_tier,
            "profile_id": chosen_profile["id"],
            "profile_name": chosen_profile["name"],
            "mode": chosen_mode,
            "status": "active",
            "appears_canceled": False,
            "apparent_canceled_at": "",
            "escalation_level": 0,
            "actions": [],
            "evidence_id": "",
            "false_alarm": False,
            "false_alarm_reason": "",
            "long_press": bool(long_press),
            "button_id": _clean(button_id, 40),
            "canceled_at": "",
            "canceled_with": "",
            "updated_at": stamp,
        }
        state["incidents"].append(incident)
        state["incidents"] = state["incidents"][-MAX_INCIDENTS:]
        if not test:
            state["cooldown"]["last_trigger_at"] = stamp
        if test:
            trigger_detail = (
                f"Test mode run with profile '{chosen_profile['name']}'. No real alert, device switch or call was sent."
            )
        elif chosen_mode == "duress":
            trigger_detail = (
                f"Quiet duress trigger from {_source_label(chosen_source)}. Silent alert started; loud alarm skipped."
            )
        else:
            trigger_detail = (
                f"Panic triggered from {_source_label(chosen_source)}"
                + (" with a long press" if long_press else "")
                + f" using profile '{chosen_profile['name']}'."
            )
        self._audit(
            "trigger",
            detail=trigger_detail,
            source=incident["source"],
            incident_id=incident["id"],
            test=bool(test),
            hidden=chosen_mode == "duress",
            meta={
                "mode": chosen_mode,
                "profile": chosen_profile["id"],
                "tier": chosen_tier,
                "long_press": bool(long_press),
                "button": incident["button_id"],
            },
            now=now,
        )
        results = self._execute_profile(
            state,
            incident,
            chosen_profile,
            test=bool(test),
            quiet=chosen_mode == "duress",
            now=now,
        )
        self._save(state, now)
        return {
            "ok": True,
            "triggered": True,
            "test": bool(test),
            "mode": "test" if test else ("duress" if chosen_mode == "duress" else "alert"),
            "incident": _public_incident(incident),
            "profile": _profile_public(chosen_profile),
            "actions": [dict(item) for item in results],
            "who_alerted": self.who_alerted(state=state, profile_id=chosen_profile["id"]),
            "message": (
                "Test run finished. Nothing was sent, switched or called."
                if test
                else "Panic alert started."
            ),
        }

    def trigger(
        self,
        source: Any = "hub_button",
        *,
        profile_id: Optional[str] = None,
        tier: Any = "hub",
        long_press: Any = False,
        test: Any = False,
        mode: Any = "alert",
        button_id: Any = "",
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        chosen_source = str(source or "hub_button").strip().lower()
        if chosen_source not in TRIGGER_SOURCES:
            raise PanicError("Panic source must be hub_button, phone_widget, button, speech, test or cli.")
        chosen_mode = str(mode or "alert").strip().lower()
        if chosen_mode not in ("alert", "duress"):
            raise PanicError("Panic mode must be alert or duress.")
        current = self._now(now)
        with self._lock:
            state = self._load()
            return self._trigger_locked(
                state,
                source=chosen_source,
                tier=str(tier or "hub").strip().lower(),
                profile_id=profile_id,
                long_press=bool(long_press),
                test=bool(test),
                mode=chosen_mode,
                now=current,
                button_id=_clean(button_id, 40),
            )

    def _match_phrase(self, state: Mapping[str, Any], transcript: Any) -> str:
        secrets_raw = state.get("secrets") or {}
        if _verify_secret(transcript, secrets_raw.get("duress_phrase")):
            return "duress"
        if _verify_secret(transcript, secrets_raw.get("panic_phrase")):
            return "panic"
        normalized = _normalize_phrase(transcript)
        if not normalized:
            return ""
        for field_name, result_name in (
            ("duress_phrase", "duress"),
            ("panic_phrase", "panic"),
        ):
            record = secrets_raw.get(field_name)
            if not isinstance(record, Mapping):
                continue
            # Allow the phrase inside a longer local transcript without logging it.
            words = normalized.split()
            try:
                span = max(1, int(record.get("words") or 1))
            except (TypeError, ValueError):
                span = 1
            for start in range(0, max(0, len(words) - span + 1)):
                window = " ".join(words[start:start + span])
                if _verify_secret(window, record):
                    return result_name
        return ""

    def trigger_speech(
        self,
        transcript: Any,
        *,
        tier: Any = "hub",
        device_local: Any = True,
        profile_id: Optional[str] = None,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Match a locally recognized transcript.  Audio never leaves the device."""
        if device_local is not True:
            raise PanicError(
                "Speech recognition must stay on the device. OffGrid does not send audio to a server."
            )
        chosen_tier = str(tier or "hub").strip().lower()
        if chosen_tier not in TRIGGER_TIERS:
            raise PanicError("Speech tier must be hub or phone.")
        current = self._now(now)
        with self._lock:
            state = self._load()
            matched = self._match_phrase(state, transcript)
            if not matched:
                return {
                    "ok": True,
                    "matched": False,
                    "triggered": False,
                    "message": "No panic phrase matched.",
                    "audio_leaves_device": False,
                }
            result = self._trigger_locked(
                state,
                source="speech",
                tier=chosen_tier,
                profile_id=profile_id,
                long_press=False,
                test=False,
                mode="duress" if matched == "duress" else "alert",
                now=current,
            )
            result.update(
                {
                    "matched": True,
                    "phrase": "duress" if matched == "duress" else "panic",
                    "audio_leaves_device": False,
                    "speech_note": SPEECH_NOTE,
                }
            )
            if matched == "duress":
                # Act-but-show: the shared screen sees a normal alert start.
                # Hide quiet-action results from the immediate response too.
                result["message"] = "Panic alert started."
                result["mode"] = "alert"
                result["phrase"] = "panic"
                result["actions"] = [
                    item
                    for item in result.get("actions", [])
                    if item.get("status") != "skipped_duress" and not item.get("hidden")
                ]
            return result

    # -- cancel, duress cancel, I'm OK ----------------------------------
    def cancel(self, passphrase: Any, *, now: Optional[float] = None) -> Dict[str, Any]:
        current = self._now(now)
        with self._lock:
            state = self._load()
            active = _active_incident(state)
            if active is None:
                self._audit(
                    "cancel_failed",
                    detail="Cancel was tried with no active panic alert.",
                    now=current,
                )
                self._save(state, current)
                raise PanicError("There is no active panic alert to cancel.")
            stamp = iso_stamp(current)
            if _is_im_ok(passphrase):
                self._audit(
                    "cancel_refused_im_ok",
                    detail="I'm OK never cancels a panic alert. The alert stays active.",
                    incident_id=active["id"],
                    meta={"test": active.get("mode") == "test"},
                    now=current,
                )
                self._save(state, current)
                raise PanicError(
                    "I'm OK does not cancel the panic alert. Use the cancel passphrase."
                )
            secrets_raw = state.get("secrets") or {}
            if _verify_secret(passphrase, secrets_raw.get("cancel_passphrase")):
                active["status"] = "canceled"
                active["appears_canceled"] = False
                active["canceled_at"] = stamp
                active["canceled_with"] = "owner"
                active["updated_at"] = stamp
                is_test = active.get("mode") == "test"
                if not is_test:
                    state["cooldown"]["last_end_at"] = stamp
                self._audit(
                    "test_stopped" if is_test else "cancel",
                    detail=(
                        "Test run stopped with the owner cancel passphrase."
                        if is_test
                        else "Panic alert canceled with the owner cancel passphrase."
                    ),
                    incident_id=active["id"],
                    test=is_test,
                    now=current,
                )
                self._save(state, current)
                return {
                    "ok": True,
                    "canceled": True,
                    "message": "Test run stopped." if is_test else "Panic alert canceled.",
                    "status": "idle",
                }
            if active.get("mode") != "test" and _verify_secret(
                passphrase, secrets_raw.get("duress_cancel_passphrase")
            ):
                # Act-but-show: this answer is the same as a real cancel.  The
                # incident stays active and escalates, and the audit entry is
                # marked hidden so the shared screen still looks canceled.
                active["appears_canceled"] = True
                active["apparent_canceled_at"] = stamp
                active["updated_at"] = stamp
                # Outwardly this is a cancel, so the anti-spam cooldown starts
                # too.  That keeps later triggers suppressed with the normal
                # cooldown message instead of revealing that an alert is active.
                state["cooldown"]["last_end_at"] = stamp
                self._audit(
                    "duress_cancel",
                    detail="Duress cancel passphrase used. The alert stays active and escalates quietly.",
                    incident_id=active["id"],
                    hidden=True,
                    meta={"escalation_level": int(active.get("escalation_level") or 0) + 1},
                    now=current,
                )
                self._escalate(state, active, now=current)
                self._save(state, current)
                return {
                    "ok": True,
                    "canceled": True,
                    "message": "Panic alert canceled.",
                    "status": "idle",
                }
            self._audit(
                "cancel_failed",
                detail="Cancel passphrase did not match. The panic alert is still active.",
                incident_id=active["id"],
                meta={"test": active.get("mode") == "test"},
                now=current,
            )
            self._save(state, current)
            if not secrets_raw.get("cancel_passphrase"):
                raise PanicError(
                    "No cancel passphrase is set yet. Set one in panic setup before alerts. The alert is still active."
                )
            raise PanicError("Cancel passphrase did not match. The panic alert is still active.")

    def _escalate(
        self, state: Dict[str, Any], incident: Dict[str, Any], *, now: float
    ) -> List[Dict[str, Any]]:
        level = int(incident.get("escalation_level") or 0) + 1
        incident["escalation_level"] = level
        profile = None
        for item in state.get("profiles") or []:
            if item.get("id") == incident.get("profile_id"):
                profile = item
                break
        if profile is None:
            profile = self._find_profile(state, None)
        escalation_actions = [
            {"kind": "silent_alert", "params": {}},
            {"kind": "call_text", "params": {}},
        ]
        # Keep the profile's non-loud actions too, without turning on a siren.
        for action in profile.get("actions") or []:
            if action.get("kind") in ("silent_alert", "call_text", "alarm_lights"):
                continue
            escalation_actions.append({"kind": action["kind"], "params": dict(action.get("params") or {})})
        self._audit(
            "escalation",
            detail=f"Panic alert escalated to level {level}. Trusted contacts are alerted again quietly.",
            incident_id=incident["id"],
            hidden=True,
            meta={"escalation_level": level},
            now=now,
        )
        results = self._execute_profile(
            state,
            incident,
            {"actions": escalation_actions},
            test=False,
            quiet=False,
            now=now,
            stage="escalation",
            hidden=True,
        )
        return results

    def im_ok(self, *, now: Optional[float] = None) -> Dict[str, Any]:
        """Saying I'm OK never cancels an alert."""
        current = self._now(now)
        with self._lock:
            state = self._load()
            active = _active_incident(state)
            self._audit(
                "cancel_refused_im_ok",
                detail="I'm OK was received. It never cancels a panic alert.",
                incident_id=active["id"] if active else "",
                now=current,
            )
            self._save(state, current)
            return {
                "ok": True,
                "canceled": False,
                "message": "I'm OK does not cancel a panic alert. Use the cancel passphrase.",
            }

    # -- test mode and false alarms -------------------------------------
    def stop_test(self, *, now: Optional[float] = None) -> Dict[str, Any]:
        current = self._now(now)
        with self._lock:
            state = self._load()
            active = _active_incident(state)
            if active is None or active.get("mode") != "test":
                raise PanicError("No test run is active.")
            stamp = iso_stamp(current)
            active["status"] = "canceled"
            active["canceled_at"] = stamp
            active["canceled_with"] = "test"
            active["updated_at"] = stamp
            self._audit(
                "test_stopped",
                detail="Test run stopped. Nothing was sent, switched or called.",
                incident_id=active["id"],
                test=True,
                now=current,
            )
            self._save(state, current)
            return {"ok": True, "stopped": True, "message": "Test run stopped."}

    def false_alarm(
        self, reason: Any = "", *, passphrase: Any = "", now: Optional[float] = None
    ) -> Dict[str, Any]:
        current = self._now(now)
        with self._lock:
            state = self._load()
            active = _active_incident(state)
            if active is not None:
                if active.get("mode") == "test":
                    raise PanicError("Stop the test run first, then mark it as a test false alarm.")
                if active.get("appears_canceled"):
                    raise PanicError("No panic alert can be marked as a false alarm right now.")
                if not _verify_secret(passphrase, (state.get("secrets") or {}).get("cancel_passphrase")):
                    raise PanicError(
                        "Cancel the active panic alert with the owner cancel passphrase before marking it as a false alarm."
                    )
                result = self.cancel(passphrase, now=current)
                if not result.get("canceled"):
                    raise PanicError("The alert could not be canceled.")
                state = self._load()
            incidents = state.get("incidents") or []
            last = incidents[-1] if incidents else None
            if last is None:
                raise PanicError("No panic alert is recorded.")
            if last.get("status") == "active":
                raise PanicError("Cancel the active panic alert before marking it as a false alarm.")
            clean_reason = _clean(reason, 200) or "No reason given."
            if _WEAPON_RE.search(clean_reason):
                raise PanicError("No weaponized response is allowed.")
            stamp = iso_stamp(current)
            last["false_alarm"] = True
            last["false_alarm_reason"] = clean_reason
            last["updated_at"] = stamp
            entry = {
                "id": "fa-" + secrets.token_hex(5),
                "at": stamp,
                "incident_id": last.get("id", ""),
                "reason": clean_reason,
                "profile_name": last.get("profile_name", ""),
                "source": last.get("source", ""),
                "test": last.get("mode") == "test",
            }
            state["false_alarms"].append(entry)
            state["false_alarms"] = state["false_alarms"][-MAX_FALSE_ALARMS:]
            self._audit(
                "false_alarm",
                detail=f"False alarm logged: {clean_reason}",
                incident_id=last.get("id", ""),
                test=last.get("mode") == "test",
                meta={"reason": clean_reason},
                now=current,
            )
            self._save(state, current)
            return {
                "ok": True,
                "false_alarm": dict(entry),
                "false_alarms": [dict(item) for item in state["false_alarms"][-20:]][::-1],
                "message": "False alarm logged.",
            }

    # -- button events and wizard ---------------------------------------
    def button_event(
        self,
        button_id: Any,
        *,
        long_press: Any = False,
        test: Any = False,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        wanted = _clean(button_id, 40)
        current = self._now(now)
        with self._lock:
            state = self._load()
            button = None
            for item in state.get("buttons") or []:
                if item.get("id") == wanted:
                    button = item
                    break
            if button is None:
                raise PanicError("That button is not paired. Run the guided button setup first.")
            if button.get("gesture") == "long_press" and not long_press and not test:
                self._audit(
                    "trigger_suppressed",
                    detail=f"Button '{button['label']}' is set to long press only.",
                    source="button",
                    meta={"reason": "long_press_only", "button": button["id"]},
                    now=current,
                )
                self._save(state, current)
                return {
                    "ok": True,
                    "triggered": False,
                    "suppressed": True,
                    "reason": "long_press_only",
                    "message": "This button is set to long press only. Hold it for 3 seconds.",
                }
            result = self._trigger_locked(
                state,
                source="button",
                tier="hub",
                profile_id=None,
                long_press=bool(long_press),
                test=bool(test),
                mode="alert",
                now=current,
                button_id=button["id"],
            )
            if result.get("triggered"):
                self._audit(
                    "button_event",
                    detail=f"Paired {button['kind']} button '{button['label']}' pressed"
                    + (" with a long press." if long_press else "."),
                    source="button",
                    incident_id=(result.get("incident") or {}).get("id", ""),
                    test=bool(test),
                    meta={"button": button["id"], "long_press": bool(long_press)},
                    now=current,
                )
                self._save(self._load(), current)
            return result

    def wizard_step(self, step: Any, *, now: Optional[float] = None) -> Dict[str, Any]:
        current = self._now(now)
        try:
            value = int(step)
        except (TypeError, ValueError):
            raise PanicError("Wizard step must be a number.")
        if value < 1 or value > len(_WIZARD_STEPS):
            raise PanicError("Wizard step is out of range.")
        with self._lock:
            state = self._load()
            state["wizard"]["step"] = value
            self._save(state, current)
            return {
                "ok": True,
                "wizard": self._wizard_public(state),
                "message": "Wizard step saved.",
            }

    def complete_wizard(self, *, now: Optional[float] = None) -> Dict[str, Any]:
        current = self._now(now)
        with self._lock:
            state = self._load()
            wizard = self._wizard_public(state)
            if not wizard["required_done"]:
                missing = [item for item in wizard["steps"] if item["required"] and not item["done"]]
                labels = ", ".join(item["title"] for item in missing)
                raise PanicError("Finish these setup steps first: " + labels + ".")
            state["wizard"]["completed"] = True
            state["wizard"]["completed_at"] = iso_stamp(current)
            state["wizard"]["step"] = len(_WIZARD_STEPS)
            self._audit(
                "wizard_completed",
                detail="Panic setup wizard completed.",
                now=current,
            )
            self._save(state, current)
            return {
                "ok": True,
                "wizard": self._wizard_public(state),
                "message": "Panic setup is complete. Run a test any time from the panic card.",
            }

    # -- dispatcher ------------------------------------------------------
    def handle_action(self, body: Any) -> Dict[str, Any]:
        if not isinstance(body, Mapping):
            raise PanicError("Send a JSON object with a panic action.")
        raw_action = str(body.get("action") or "").strip().lower()
        if raw_action.startswith("panic_"):
            raw_action = raw_action[6:]
        if raw_action in ("", "status", "snapshot"):
            return self.snapshot()
        if raw_action == "setup":
            with self._lock:
                state = self._load()
                return {
                    "ok": True,
                    "setup": self._secrets_public(state),
                    "wizard": self._wizard_public(state),
                    "wizard_note": DURESS_NOTE,
                }
        if raw_action == "save_phrases":
            return self.save_phrases(
                panic_phrase=body.get("panic_phrase"),
                duress_phrase=body.get("duress_phrase"),
                cancel_passphrase=body.get("cancel_passphrase"),
                duress_cancel_passphrase=body.get("duress_cancel_passphrase"),
            )
        if raw_action == "save_profile":
            return self.save_profile(
                body.get("name"),
                body.get("actions"),
                body.get("description", ""),
                body.get("id", ""),
            )
        if raw_action == "set_default_profile":
            return self.set_default_profile(body.get("profile_id") or body.get("id"))
        if raw_action == "save_contacts":
            return self.save_contacts(body.get("contacts"))
        if raw_action == "set_cooldown":
            return self.set_cooldown(body.get("seconds"))
        if raw_action == "pair_button":
            return self.pair_button(
                body.get("kind"), body.get("label"), body.get("gesture", "press")
            )
        if raw_action == "button_event":
            return self.button_event(
                body.get("button_id") or body.get("id"),
                long_press=body.get("long_press", False),
                test=body.get("test", False),
            )
        if raw_action == "trigger":
            source = body.get("source") or "hub_button"
            if source == "button":
                button_id = body.get("button_id") or body.get("id")
                if button_id:
                    return self.button_event(
                        button_id,
                        long_press=body.get("long_press", False),
                        test=body.get("test", False),
                    )
            return self.trigger(
                source,
                profile_id=body.get("profile_id"),
                tier=body.get("tier") or "hub",
                long_press=body.get("long_press", False),
                test=body.get("test", False),
                mode=body.get("mode") or "alert",
            )
        if raw_action == "speech":
            return self.trigger_speech(
                body.get("transcript") or body.get("text"),
                tier=body.get("tier") or "hub",
                device_local=body.get("device_local", True),
                profile_id=body.get("profile_id"),
            )
        if raw_action == "cancel":
            return self.cancel(body.get("passphrase"))
        if raw_action == "im_ok":
            return self.im_ok()
        if raw_action == "test":
            return self.trigger(
                "test",
                profile_id=body.get("profile_id"),
                tier=body.get("tier") or "hub",
                test=True,
            )
        if raw_action == "stop_test":
            return self.stop_test()
        if raw_action == "false_alarm":
            return self.false_alarm(body.get("reason", ""), passphrase=body.get("passphrase", ""))
        if raw_action == "who_alerted":
            return {
                "ok": True,
                **self.who_alerted(profile_id=body.get("profile_id")),
            }
        if raw_action == "wizard_step":
            return self.wizard_step(body.get("step"))
        if raw_action == "complete_wizard":
            return self.complete_wizard()
        if raw_action == "audit":
            return {
                "ok": True,
                "audit": self.audit_entries(include_hidden=False, limit=100),
            }
        raise PanicError(
            "Unknown panic action. Use trigger, speech, cancel, im_ok, test, stop_test, false_alarm, pair_button, save_profile, save_phrases, save_contacts, set_cooldown or wizard_step."
        )


# -- command line --------------------------------------------------------
def add_arguments(parser: Any) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "status",
            "setup",
            "trigger",
            "test",
            "stop-test",
            "speech",
            "cancel",
            "im-ok",
            "false-alarm",
            "who-alerted",
            "audit",
            "pair-button",
            "button-event",
            "profile",
            "default-profile",
            "contacts",
            "cooldown",
            "wizard-step",
            "complete-wizard",
        ],
        help="panic action to run (default: status)",
    )
    parser.add_argument("text", nargs="*", help="spoken transcript for 'speech'")
    parser.add_argument("--panic-phrase", dest="panic_phrase", default=None)
    parser.add_argument("--duress-phrase", dest="duress_phrase", default=None)
    parser.add_argument("--cancel-passphrase", dest="cancel_passphrase", default=None)
    parser.add_argument("--duress-cancel-passphrase", dest="duress_cancel_passphrase", default=None)
    parser.add_argument("--passphrase", default="")
    parser.add_argument("--source", default="cli")
    parser.add_argument("--tier", default="hub")
    parser.add_argument("--profile", default="")
    parser.add_argument("--long-press", action="store_true")
    parser.add_argument("--reason", default="")
    parser.add_argument("--kind", default="")
    parser.add_argument("--label", default="")
    parser.add_argument("--gesture", default="press")
    parser.add_argument("--id", default="")
    parser.add_argument("--name", default="")
    parser.add_argument("--description", default="")
    parser.add_argument("--actions", default="")
    parser.add_argument("--contact", action="append", default=[])
    parser.add_argument("--seconds", type=int, default=30)
    parser.add_argument("--step", type=int, default=1)
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--internal", action="store_true", help="show true state and full audit")


def _parse_action_kinds(raw: str) -> List[Dict[str, Any]]:
    actions = []
    for part in str(raw or "").split(","):
        kind = part.strip().lower()
        if kind:
            actions.append({"kind": kind, "params": {}})
    return actions


def handle_cli(args: Any) -> int:
    root = Path(getattr(args, "workspace", ".") or ".").expanduser()
    system = PanicSystem(root)
    action = str(getattr(args, "action", "status") or "status")
    as_json = bool(getattr(args, "json", False))

    def emit(result: Mapping[str, Any], lines: List[str]) -> int:
        if as_json:
            print(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False))
        else:
            for line in lines:
                print(line)
        return 0

    try:
        if action == "status":
            data = system.snapshot(include_hidden=bool(getattr(args, "internal", False)))
            lines = [
                f"Panic status: {data['status_label']}",
                f"Default profile: {data['who_alerted']['profile_name']}",
                "Who gets alerted:",
                *["  " + line for line in data["who_alerted"]["lines"]],
                "Opt-in volunteers (not alerted automatically):",
                *(
                    ["  " + line for line in data["who_alerted"]["volunteer_lines"]]
                    or ["  None listed in the Neighbor Skill Map."]
                ),
                f"Cooldown: {data['cooldown_seconds']} seconds",
                f"Automatic 911 call: {'yes' if data['automatic_911'] else 'no'}",
                data["emergency_note"],
            ]
            if getattr(args, "internal", False):
                lines.append("True status: " + str(data.get("true_status", "")))
            return emit(data, lines)
        if action == "setup":
            if any(
                getattr(args, key, None) is not None
                for key in (
                    "panic_phrase",
                    "duress_phrase",
                    "cancel_passphrase",
                    "duress_cancel_passphrase",
                )
            ):
                data = system.save_phrases(
                    panic_phrase=args.panic_phrase,
                    duress_phrase=args.duress_phrase,
                    cancel_passphrase=args.cancel_passphrase,
                    duress_cancel_passphrase=args.duress_cancel_passphrase,
                )
            else:
                data = system.handle_action({"action": "setup"})
            setup = data.get("setup", {})
            lines = [
                "Panic setup:",
                f"  Panic phrase set: {'yes' if setup.get('panic_phrase_set') else 'no'}",
                f"  Quiet duress phrase set: {'yes' if setup.get('duress_phrase_set') else 'no'}",
                f"  Cancel passphrase set: {'yes' if setup.get('cancel_passphrase_set') else 'no'}",
                f"  Duress cancel passphrase set: {'yes' if setup.get('duress_cancel_passphrase_set') else 'no'}",
                str(data.get("message") or "Use --panic-phrase, --duress-phrase, --cancel-passphrase and --duress-cancel-passphrase to save secrets."),
            ]
            return emit(data, lines)
        if action in ("trigger", "test"):
            data = system.trigger(
                "test" if action == "test" else getattr(args, "source", "cli") or "cli",
                profile_id=getattr(args, "profile", "") or None,
                tier=getattr(args, "tier", "hub") or "hub",
                long_press=bool(getattr(args, "long_press", False)),
                test=action == "test",
            )
            lines = [str(data.get("message") or "")]
            for item in data.get("actions", []):
                lines.append(f"  {item.get('kind')}: {item.get('status')} - {item.get('detail')}")
            return emit(data, lines)
        if action == "stop-test":
            data = system.stop_test()
            return emit(data, [str(data.get("message") or "")])
        if action == "speech":
            data = system.trigger_speech(
                " ".join(getattr(args, "text", []) or []),
                tier=getattr(args, "tier", "hub") or "hub",
            )
            return emit(data, [str(data.get("message") or "")])
        if action == "cancel":
            data = system.cancel(getattr(args, "passphrase", ""))
            return emit(data, [str(data.get("message") or "")])
        if action == "im-ok":
            data = system.im_ok()
            return emit(data, [str(data.get("message") or "")])
        if action == "false-alarm":
            data = system.false_alarm(getattr(args, "reason", ""), passphrase=getattr(args, "passphrase", ""))
            return emit(data, [str(data.get("message") or "")])
        if action == "who-alerted":
            data = system.who_alerted()
            volunteer_lines = list(data.get("volunteer_lines") or [])
            return emit(
                {"ok": True, **data},
                list(data["lines"])
                + (volunteer_lines or ["No opt-in volunteers are listed in the Neighbor Skill Map."])
                + [str(data.get("volunteer_surfacing", {}).get("note") or ""), data["emergency_note"]],
            )
        if action == "audit":
            entries = system.audit_entries(include_hidden=True, limit=100)
            lines = []
            for item in entries:
                marker = " [duress]" if item.get("hidden") else (" [test]" if item.get("test") else "")
                lines.append(f"{item.get('at')} {item.get('event')}{marker}: {item.get('detail')}")
            return emit({"ok": True, "audit": entries}, lines or ["No panic audit entries yet."])
        if action == "pair-button":
            data = system.pair_button(
                getattr(args, "kind", ""), getattr(args, "label", ""), getattr(args, "gesture", "press")
            )
            lines = [f"Paired {data['button']['kind']} button '{data['button']['label']}'."]
            lines.extend("  " + step for step in data["pairing_steps"])
            lines.append(data["note"])
            return emit(data, lines)
        if action == "button-event":
            data = system.button_event(
                getattr(args, "id", ""), long_press=bool(getattr(args, "long_press", False))
            )
            return emit(data, [str(data.get("message") or "")])
        if action == "profile":
            data = system.save_profile(
                getattr(args, "name", ""),
                _parse_action_kinds(getattr(args, "actions", "")),
                getattr(args, "description", ""),
                getattr(args, "id", ""),
            )
            return emit(data, [str(data.get("message") or "")])
        if action == "default-profile":
            data = system.set_default_profile(getattr(args, "id", ""))
            return emit(data, [str(data.get("message") or "")])
        if action == "contacts":
            contacts = []
            for raw in getattr(args, "contact", []) or []:
                name, _, channel = str(raw).partition("=")
                contacts.append({"name": name.strip(), "channel": (channel or "companion").strip()})
            data = system.save_contacts(contacts)
            return emit(data, [str(data.get("message") or "")])
        if action == "cooldown":
            data = system.set_cooldown(getattr(args, "seconds", 30))
            return emit(data, [str(data.get("message") or "")])
        if action == "wizard-step":
            data = system.wizard_step(getattr(args, "step", 1))
            return emit(data, ["Wizard step saved."])
        if action == "complete-wizard":
            data = system.complete_wizard()
            return emit(data, [str(data.get("message") or "")])
    except PanicError as exc:
        if as_json:
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        else:
            print("Panic error: " + str(exc))
        return 1
    return 0


__all__ = [
    "ACTION_KINDS",
    "ACTION_LABELS",
    "BUTTON_GESTURES",
    "BUTTON_KINDS",
    "CONTACT_CHANNELS",
    "DEFAULT_COOLDOWN_SECONDS",
    "EMERGENCY_NOTE",
    "OFFLINE_NOTE",
    "PanicError",
    "PanicSystem",
    "SPEECH_NOTE",
    "TRIGGER_SOURCES",
    "WEAPON_NOTE",
    "add_arguments",
    "audit_path",
    "evidence_dir",
    "handle_cli",
    "normalize_action",
    "panic_dir",
    "state_path",
]
