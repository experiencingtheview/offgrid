"""Grandma's Guardian Angel: a gentle local check-in helper.

This tool watches simple event signals that you enter or inject (motion, door,
sound, pressure, routine and shared-space camera metadata), learns what a
normal routine looks like, and asks for agreement from two or more different
signals before it does anything.  When signals agree, it speaks a gentle voice
check and gives the person a grace period to answer before it offers an
escalation.  It never sends a message by itself.

Honest limits:

* This is a helper, not a medical alert system or an emergency service.  It
  does not detect falls, diagnose illness or contact anyone automatically.
* Cameras are never allowed in private spaces such as a bathroom or bedroom.
  A shared-space camera signal is an event label only; no images or audio are
  stored by this tool.
* OffGrid only sees the signals you enter or inject.  Sensor hardware has not
  been tested.
* Monitoring needs explicit consent and can be turned off at any time.
* Everything stays local, unencrypted, with no cloud, account or network.
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .field_log import FieldLogError, record as log_record
from .field_sources import source_records
from .private_state import (
    parse_iso_stamp,
    read_private_json,
    safe_state_path,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "angel.json"
SCHEMA_VERSION = 1

SIGNAL_KINDS = ("motion", "door", "sound", "pressure", "routine", "camera")
MIN_BASELINE_SAMPLES = 5
MAX_SIGNALS = 32
MAX_ANOMALIES = 200
MAX_CHECKS = 100
MAX_ALERTS = 300
MAX_CONTACTS = 8

SOURCE_IDS = (
    "cdc-older-adult-falls",
    "medlineplus-first-aid",
    "ready-plan",
    "cdc-co",
)

PRIVACY_NOTE = (
    "Signals are event metadata only. OffGrid stores no images or audio. "
    "Cameras are never allowed in private spaces such as bathrooms or "
    "bedrooms. Data stays on this machine unencrypted. Monitoring needs the "
    "consent of the person or their caregiver and can be turned off at any time."
)

LIMITS_NOTE = (
    "OffGrid is a helper, not a medical alert system or an emergency service. "
    "It only sees signals you enter or inject and does not detect falls. "
    "No real sensor or camera hardware has been tested."
)

_PRIVATE_RE = re.compile(
    r"(?:\bbath(?:room)?\b|\bbed(?:room)?\b|\btoilet\b|\bshower\b|"
    r"\bdressing\b|\brestroom\b|\bwc\b|\bmaster\s+suite\b)"
)
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,39}$")


class AngelError(ValueError):
    """A guardian angel setting or action was not valid."""


def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())[:limit]


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(float(ts), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _slug(value: Any, label: str) -> str:
    text = _clean(value, 80).lower()
    text = re.sub(r"[^a-z0-9_.-]+", "-", text).strip("-.")
    if not text or ".." in text or not _SLUG_RE.match(text):
        raise AngelError(
            f"{label} must be a short name using letters, digits, '.', '-' or '_'"
        )
    return text


def _number(value: Any, label: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool):
        raise AngelError(f"{label} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise AngelError(f"{label} must be a number") from None
    if number != number or number < minimum or number > maximum:
        raise AngelError(f"{label} must be between {minimum:g} and {maximum:g}")
    return number


def is_private_zone(zone: Any) -> bool:
    """Return True when a zone name looks like a private space."""
    text = " ".join(str(zone or "").lower().replace("_", " ").replace("-", " ").split())
    return bool(_PRIVATE_RE.search(text))


def safety_block() -> Dict[str, Any]:
    """Complete safety block for checks, escalation and status output."""
    return {
        "id": "guardian-angel",
        "why": (
            "Falls are common and serious for older adults, and a change in "
            "routine can be an early sign that something is wrong. This tool "
            "is only a helper: it is not a medical alert system or an emergency "
            "service, and it does not detect falls. Cameras must never be placed "
            "in private spaces such as bathrooms or bedrooms."
        ),
        "recognize": (
            "Two or more different signals changing from the learned routine "
            "within a short window, silence or no answer to a gentle voice "
            "check, or a caregiver or family member noticing a fall, injury, "
            "confusion or unusual quiet."
        ),
        "safe_procedure": [
            "Check on the person in person or by phone as soon as you can. If there is no answer, call the person or a neighbor by phone now.",
            "Keep a family communication plan with contact details and important medical information so people can reconnect and share needs in an emergency.",
            "Never place cameras in bathrooms, bedrooms, toilets, showers or dressing areas. Shared-space camera signals are event labels only, with no images stored.",
            "Turn monitoring on only with consent from the person or their caregiver. Turn it off at any time if the person withdraws consent.",
            "Run a test check on a calm day so the person knows what the gentle voice check sounds like.",
        ],
        "stop_and_get_help": (
            "Call local emergency services now if someone is injured, "
            "unresponsive or confused after a fall, or if you suspect an "
            "emergency. OffGrid does not contact anyone automatically: call "
            "the named contacts or emergency services yourself."
        ),
        "sources": source_records(SOURCE_IDS),
    }


def _default_state() -> Dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "configured": False,
        "enabled": False,
        "consent": False,
        "person_label": "",
        "contacts": [],
        "settings": {
            "grace_seconds": 45,
            "agreement_window_seconds": 120,
            "min_signals": 2,
        },
        "signals": {},
        "baseline": {},
        "anomalies": [],
        "checks": [],
        "alerts": [],
    }


def _state_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _load_state(root: Path) -> Dict[str, Any]:
    base = Path(root).expanduser()
    raw = read_private_json(base, _state_path(base))
    state = _default_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    state["configured"] = bool(raw.get("configured", False))
    state["enabled"] = bool(raw.get("enabled", False)) and state["configured"]
    state["consent"] = bool(raw.get("consent", False)) and state["enabled"]
    state["person_label"] = _clean(raw.get("person_label"), 80)
    contacts = raw.get("contacts")
    if isinstance(contacts, list):
        state["contacts"] = [
            _clean(item, 80) for item in contacts[:MAX_CONTACTS] if _clean(item, 80)
        ]
    settings = raw.get("settings") if isinstance(raw.get("settings"), Mapping) else {}
    try:
        state["settings"] = {
            "grace_seconds": int(_number(settings.get("grace_seconds", 45), "grace seconds", 5, 3600)),
            "agreement_window_seconds": int(
                _number(settings.get("agreement_window_seconds", 120), "agreement window", 10, 3600)
            ),
            "min_signals": int(_number(settings.get("min_signals", 2), "min signals", 2, 4)),
        }
    except AngelError:
        state["settings"] = _default_state()["settings"]
    signals: Dict[str, Dict[str, Any]] = {}
    raw_signals = raw.get("signals") if isinstance(raw.get("signals"), Mapping) else {}
    for name, row in list(raw_signals.items())[:MAX_SIGNALS]:
        if not isinstance(row, Mapping):
            continue
        key = _clean(name, 60)
        kind = _clean(row.get("kind"), 20)
        zone = _clean(row.get("zone"), 60)
        if not key or kind not in SIGNAL_KINDS or not zone:
            continue
        if kind == "camera" and is_private_zone(zone):
            continue
        signals[key] = {
            "name": key,
            "kind": kind,
            "zone": zone,
            "camera_metadata_only": kind == "camera",
            "created_at": _clean(row.get("created_at"), 40),
        }
    state["signals"] = signals
    baseline: Dict[str, Dict[str, Any]] = {}
    raw_baseline = raw.get("baseline") if isinstance(raw.get("baseline"), Mapping) else {}
    for name, row in raw_baseline.items():
        if name not in signals or not isinstance(row, Mapping):
            continue
        buckets: Dict[str, Dict[str, int]] = {}
        raw_buckets = row.get("buckets") if isinstance(row.get("buckets"), Mapping) else {}
        for bucket, counts in raw_buckets.items():
            if not isinstance(counts, Mapping):
                continue
            key = str(bucket)
            if not key.isdigit() or not 0 <= int(key) <= 11:
                continue
            try:
                buckets[key] = {
                    "samples": max(0, int(counts.get("samples") or 0)),
                    "active": max(0, int(counts.get("active") or 0)),
                }
            except (TypeError, ValueError):
                continue
        baseline[name] = {"buckets": buckets}
    state["baseline"] = baseline
    for key, limit in (("anomalies", MAX_ANOMALIES), ("checks", MAX_CHECKS), ("alerts", MAX_ALERTS)):
        rows = raw.get(key) if isinstance(raw.get(key), list) else []
        state[key] = [dict(row) for row in rows if isinstance(row, Mapping)][-limit:]
    return state


def _save_state(root: Path, state: Mapping[str, Any]) -> None:
    base = Path(root).expanduser()
    path = _state_path(base)
    if not safe_state_path(base, path):
        raise AngelError("the guardian angel state path is not safe to write")
    payload = copy.deepcopy(dict(state))
    payload["version"] = SCHEMA_VERSION
    write_private_json(
        base,
        path,
        payload,
        error_cls=AngelError,
        invalid_message="the guardian angel state path is not safe to write",
        failure_prefix="the guardian angel state could not be saved",
    )


class GuardianAngel:
    """One local guardian angel for a workspace.

    ``speaker`` is an optional local callable that speaks a short text.  It
    must not use a network service.  ``contacts`` is an optional list of names
    or phone numbers to show when a check is not answered.
    """

    def __init__(
        self,
        root: Any,
        *,
        clock: Optional[Callable[[], float]] = None,
        speaker: Optional[Callable[[str], Any]] = None,
        contacts: Optional[Sequence[Any]] = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock
        self.speaker = speaker
        self.contacts: Optional[List[str]] = None
        if contacts is not None:
            self.contacts = [
                _clean(item, 80) for item in list(contacts)[:MAX_CONTACTS] if _clean(item, 80)
            ]

    # -- time and persistence ---------------------------------------------
    def _now(self, at: Any = None) -> float:
        if at is not None:
            if isinstance(at, bool):
                raise AngelError("time must be an ISO time or a number")
            if isinstance(at, (int, float)):
                return float(at)
            if parse_iso_stamp(str(at)) is None:
                raise AngelError("time must be an ISO time such as 2026-12-21T08:00:00Z")
            parsed = parse_iso_stamp(str(at))
            assert parsed is not None
            if isinstance(parsed, datetime):
                return parsed.timestamp()
            return float(parsed)
        if self.clock is not None:
            return float(self.clock())
        return time.time()

    def _load(self) -> Dict[str, Any]:
        return _load_state(self.root)

    def _save(self, state: Mapping[str, Any]) -> None:
        _save_state(self.root, state)

    def _log(self, category: str, title: str, detail: str = "", meta: Any = None) -> None:
        try:
            log_record(
                self.root,
                category,
                "angel",
                title,
                detail,
                meta=meta,
                clock=self.clock,
            )
        except FieldLogError:
            pass

    def _contacts(self, state: Mapping[str, Any]) -> List[str]:
        if self.contacts is not None:
            return list(self.contacts)
        return [_clean(item, 80) for item in state.get("contacts") or [] if _clean(item, 80)]

    @staticmethod
    def _append_alert(state: Dict[str, Any], entry: Mapping[str, Any]) -> None:
        alerts = list(state.get("alerts") or [])
        alerts.append(dict(entry))
        state["alerts"] = alerts[-MAX_ALERTS:]

    # -- setup and consent --------------------------------------------------
    def setup(
        self,
        person_label: Any,
        *,
        consent: bool = False,
        grace_seconds: Any = 45,
        agreement_window_seconds: Any = 120,
        min_signals: Any = 2,
        contacts: Optional[Sequence[Any]] = None,
    ) -> Dict[str, Any]:
        """Save who is being watched and the gentle-check settings."""
        label = _clean(person_label, 80)
        if not label:
            raise AngelError("give the person a short label, for example Grandma")
        if not consent:
            raise AngelError(
                "Setting up needs explicit consent from the person or their "
                "caregiver. Add --consent only when you have that consent."
            )
        grace = int(_number(grace_seconds, "grace seconds", 5, 3600))
        window = int(_number(agreement_window_seconds, "agreement window", 10, 3600))
        if isinstance(min_signals, bool):
            raise AngelError("min signals must be a whole number from 2 to 4")
        try:
            minimum = int(min_signals)
        except (TypeError, ValueError):
            raise AngelError("min signals must be a whole number from 2 to 4") from None
        if minimum != min_signals and str(minimum) != str(min_signals):
            raise AngelError("min signals must be a whole number from 2 to 4")
        if minimum < 2 or minimum > 4:
            raise AngelError("min signals must be a whole number from 2 to 4")
        with_state = self._load()
        with_state["configured"] = True
        with_state["enabled"] = True
        with_state["consent"] = True
        with_state["person_label"] = label
        if self.contacts is not None:
            with_state["contacts"] = list(self.contacts)
        elif contacts is not None:
            cleaned_contacts = [
                _clean(item, 80) for item in list(contacts)[:MAX_CONTACTS] if _clean(item, 80)
            ]
            with_state["contacts"] = cleaned_contacts
        with_state["settings"] = {
            "grace_seconds": grace,
            "agreement_window_seconds": window,
            "min_signals": minimum,
        }
        self._save(with_state)
        self._log(
            "decision",
            "Guardian angel set up",
            f"Person label: {label}. A gentle voice check comes before any escalation.",
            {"person_label": label, "grace_seconds": grace, "min_signals": minimum},
        )
        return self.status()

    def enable(self, *, consent: bool = False) -> Dict[str, Any]:
        if not consent:
            raise AngelError(
                "Turning monitoring on needs explicit consent. Add --consent "
                "only when the person or their caregiver agrees."
            )
        state = self._load()
        if not state.get("configured"):
            raise AngelError(
                "Guardian angel is not set up yet. Run: offgrid angel setup --person NAME --consent"
            )
        state["enabled"] = True
        state["consent"] = True
        if self.contacts is not None:
            state["contacts"] = list(self.contacts)
        self._save(state)
        self._log("decision", "Guardian angel turned on", "Monitoring is on with consent.")
        return self.status()

    def disable(self) -> Dict[str, Any]:
        state = self._load()
        state["enabled"] = False
        state["consent"] = False
        self._save(state)
        self._log(
            "decision",
            "Guardian angel turned off",
            "Consent was revoked. New signals are ignored until it is turned on again.",
        )
        return self.status()

    # -- signals ------------------------------------------------------------
    def add_signal(self, name: Any, kind: Any, zone: Any) -> Dict[str, Any]:
        state = self._load()
        if not state.get("configured"):
            raise AngelError(
                "Guardian angel is not set up yet. Run: offgrid angel setup --person NAME --consent"
            )
        key = _slug(name, "signal name")
        signal_kind = str(kind or "").strip().lower()
        if signal_kind not in SIGNAL_KINDS:
            raise AngelError("signal kind must be one of: " + ", ".join(SIGNAL_KINDS))
        zone_text = _clean(zone, 60)
        if not zone_text:
            raise AngelError("give the signal a zone, for example hall, kitchen or living room")
        if signal_kind == "camera" and is_private_zone(zone_text):
            raise AngelError(
                "Cameras are not allowed in private spaces such as bathrooms, "
                "bedrooms, toilets, showers or dressing areas. OffGrid refused "
                "this camera signal. Use a non-camera signal or a shared space."
            )
        signals = dict(state.get("signals") or {})
        if key in signals:
            raise AngelError(f"a signal named {key!r} already exists")
        if len(signals) >= MAX_SIGNALS:
            raise AngelError("this guardian angel already has the maximum number of signals")
        row = {
            "name": key,
            "kind": signal_kind,
            "zone": zone_text,
            "camera_metadata_only": signal_kind == "camera",
            "created_at": _iso(self._now()),
        }
        signals[key] = row
        state["signals"] = signals
        state.setdefault("baseline", {})[key] = {"buckets": {}}
        self._save(state)
        self._log(
            "decision",
            f"Added signal {key} ({signal_kind}) in {zone_text}",
            "Camera signals in shared spaces are event labels only; no images are stored."
            if signal_kind == "camera"
            else "",
            {"signal": key, "kind": signal_kind, "zone": zone_text},
        )
        return dict(row)

    def list_signals(self) -> List[Dict[str, Any]]:
        state = self._load()
        return [dict(row) for _, row in sorted((state.get("signals") or {}).items())]

    # -- baseline and observation ------------------------------------------
    def _bucket_for(self, ts: float) -> str:
        return str(datetime.fromtimestamp(float(ts), timezone.utc).hour // 2)

    def _baseline_view(
        self, state: Mapping[str, Any], signal: str, bucket: str
    ) -> Dict[str, Any]:
        row = (state.get("baseline") or {}).get(signal) or {}
        buckets = row.get("buckets") if isinstance(row.get("buckets"), Mapping) else {}
        counts = buckets.get(bucket) if isinstance(buckets.get(bucket), Mapping) else {}
        samples = max(0, int(counts.get("samples") or 0))
        active = max(0, int(counts.get("active") or 0))
        total = sum(
            max(0, int(item.get("samples") or 0))
            for item in buckets.values()
            if isinstance(item, Mapping)
        )
        return {"bucket": bucket, "samples_in_bucket": samples, "active_in_bucket": active, "total_samples": total}

    def observe(
        self,
        signal: Any,
        active: Any = True,
        *,
        routine: bool = True,
        at: Any = None,
    ) -> Dict[str, Any]:
        """Record a routine baseline sample or a live (non-routine) sample."""
        state = self._load()
        key = _slug(signal, "signal name")
        now = self._now(at)
        stamp = _iso(now)
        if not state.get("configured"):
            raise AngelError(
                "Guardian angel is not set up yet. Run: offgrid angel setup --person NAME --consent"
            )
        if key not in (state.get("signals") or {}):
            raise AngelError(f"no signal named {key!r}. Add it first with: offgrid angel add-signal")
        if isinstance(active, str):
            lowered = active.strip().lower()
            if lowered in ("yes", "true", "on", "1", "active"):
                active_bool = True
            elif lowered in ("no", "false", "off", "0", "inactive"):
                active_bool = False
            else:
                raise AngelError("active must be yes or no")
        else:
            active_bool = bool(active)
        output: Dict[str, Any] = {
            "enabled": bool(state.get("enabled")),
            "processed": False,
            "routine": bool(routine),
            "anomaly": False,
            "agreement": 0,
            "check": None,
            "level": "none",
            "message": "",
        }
        if not state.get("enabled"):
            output["message"] = "The guardian angel is turned off. No check was made."
            return output
        bucket = self._bucket_for(now)
        baseline = state.setdefault("baseline", {}).setdefault(key, {"buckets": {}})
        buckets = baseline.setdefault("buckets", {})
        if routine:
            counts = buckets.setdefault(bucket, {"samples": 0, "active": 0})
            counts["samples"] = max(0, int(counts.get("samples") or 0)) + 1
            counts["active"] = max(0, int(counts.get("active") or 0)) + (1 if active_bool else 0)
            self._save(state)
            view = self._baseline_view(state, key, bucket)
            output.update(
                {
                    "processed": True,
                    "level": "notice",
                    "baseline": view,
                    "baseline_status": "learning" if view["total_samples"] < MIN_BASELINE_SAMPLES else "learned",
                    "message": "Routine sample added to the baseline. No alert was raised.",
                }
            )
            return output
        # A live sample.
        view = self._baseline_view(state, key, bucket)
        output["baseline"] = view
        if view["total_samples"] < MIN_BASELINE_SAMPLES:
            output.update(
                {
                    "processed": True,
                    "level": "notice",
                    "baseline_status": "learning",
                    "message": (
                        "Baseline is still learning for this signal "
                        f"({view['total_samples']} of {MIN_BASELINE_SAMPLES} routine samples). "
                        "No anomaly was raised."
                    ),
                }
            )
            return output
        if not active_bool:
            output.update(
                {
                    "processed": True,
                    "level": "none",
                    "baseline_status": "expected_active" if view["active_in_bucket"] else "no_routine_activity",
                    "message": "Signal is not active. No anomaly was raised.",
                }
            )
            return output
        if view["active_in_bucket"] > 0:
            output.update(
                {
                    "processed": True,
                    "level": "none",
                    "baseline_status": "expected_active",
                    "message": "This activity matches the learned routine. No anomaly was raised.",
                }
            )
            return output
        # Activity at a time with no routine active samples.
        anomaly = {
            "id": "an-" + secrets.token_hex(4),
            "type": "anomaly",
            "signal": key,
            "kind": (state["signals"][key] or {}).get("kind", ""),
            "zone": (state["signals"][key] or {}).get("zone", ""),
            "at": stamp,
            "ts": now,
            "level": "notice",
            "message": f"Signal {key} is active outside its learned routine.",
        }
        anomalies = [row for row in (state.get("anomalies") or []) if isinstance(row, Mapping)]
        anomalies.append(anomaly)
        state["anomalies"] = anomalies[-MAX_ANOMALIES:]
        window = int((state.get("settings") or {}).get("agreement_window_seconds", 120))
        minimum = int((state.get("settings") or {}).get("min_signals", 2))
        recent_signals: List[str] = []
        for row in state["anomalies"]:
            try:
                row_ts = float(row.get("ts"))
            except (TypeError, ValueError):
                continue
            row_signal = str(row.get("signal") or "")
            if row_signal and now - window <= row_ts <= now and row_signal not in recent_signals:
                recent_signals.append(row_signal)
        agreement = len(recent_signals)
        output.update(
            {
                "processed": True,
                "anomaly": True,
                "anomaly_id": anomaly["id"],
                "agreement": agreement,
                "baseline_status": "outside_routine",
            }
        )
        self._append_alert(
            state,
            {
                "type": "anomaly",
                "level": "notice",
                "title": "Signal outside routine",
                "detail": anomaly["message"],
                "signal": key,
                "at": stamp,
                "safety": safety_block(),
            },
        )
        existing = None
        for check in state.get("checks") or []:
            if isinstance(check, Mapping) and check.get("status") == "pending_voice_check":
                existing = check
                break
        if agreement < minimum:
            output["level"] = "notice"
            output["message"] = (
                f"One unusual signal so far ({agreement} of {minimum} needed). "
                "One signal is not enough for a voice check or escalation."
            )
            self._save(state)
            self._log(
                "alert",
                "Signal outside routine",
                anomaly["message"],
                {"signal": key, "agreement": agreement, "min_signals": minimum},
            )
            return output
        if existing is not None:
            output["level"] = "warning"
            output["check"] = dict(existing)
            output["message"] = (
                "Enough signals agree, and a gentle voice check is already pending. "
                "No second check was opened."
            )
            self._save(state)
            self._log(
                "alert",
                "Signals agree; voice check already pending",
                f"{agreement} signals agree within the window.",
                {"signals": recent_signals, "check_id": existing.get("id")},
            )
            return output
        grace = int((state.get("settings") or {}).get("grace_seconds", 45))
        person = str(state.get("person_label") or "there")
        prompt = (
            f"{person}, are you okay? Please answer or move if you can. "
            "A helper will check on you soon."
        )
        spoken, voice_message = self._speak(prompt)
        check = {
            "id": "chk-" + secrets.token_hex(4),
            "type": "check",
            "person_label": person,
            "prompt": prompt,
            "status": "pending_voice_check",
            "created_at": stamp,
            "ts_created": now,
            "due_at": _iso(now + grace),
            "ts_due": now + grace,
            "signals": recent_signals,
            "acknowledged_at": "",
            "okay": None,
            "note": "",
            "escalated_at": "",
            "escalation_ready": False,
            "spoken": spoken,
            "voice_message": voice_message,
            "safety": safety_block(),
        }
        checks = [row for row in (state.get("checks") or []) if isinstance(row, Mapping)]
        checks.append(check)
        state["checks"] = checks[-MAX_CHECKS:]
        self._append_alert(
            state,
            {
                "type": "check",
                "level": "warning",
                "title": "Gentle voice check requested",
                "detail": prompt,
                "check_id": check["id"],
                "at": stamp,
                "spoken": spoken,
                "voice_message": voice_message,
                "safety": safety_block(),
            },
        )
        self._save(state)
        self._log(
            "alert",
            "Gentle voice check requested",
            "Signals agreed: " + ", ".join(recent_signals),
            {"check_id": check["id"], "signals": recent_signals, "spoken": spoken},
        )
        if spoken:
            message = f"Gentle voice check requested: {voice_message}"
        else:
            message = f"Gentle voice check requested. {voice_message}"
        output.update({"level": "warning", "check": dict(check), "message": message})
        return output

    def _speak(self, text: str) -> Tuple[bool, str]:
        if self.speaker is None:
            return False, "No local voice is set up; the gentle check was not spoken."
        try:
            result = self.speaker(text)
        except TypeError:
            try:
                result = self.speaker(text=text)  # type: ignore[call-arg]
            except Exception as exc:  # noqa: BLE001 - keep the check running
                return False, f"The local voice failed: {exc}"
        except Exception as exc:  # noqa: BLE001 - keep the check running
            return False, f"The local voice failed: {exc}"
        if result is None:
            return True, "The gentle check was spoken locally."
        if isinstance(result, bool):
            return result, (
                "The gentle check was spoken locally."
                if result
                else "The local voice did not speak the gentle check."
            )
        if isinstance(result, dict):
            ok = bool(result.get("ok", result.get("spoken", False)))
            note = _clean(result.get("message"), 200)
            return ok, note or ("The gentle check was spoken locally." if ok else "The local voice did not speak the gentle check.")
        if isinstance(result, (tuple, list)) and len(result) >= 2:
            ok = bool(result[0])
            note = _clean(result[1], 200)
            return ok, note or ("The gentle check was spoken locally." if ok else "The local voice did not speak the gentle check.")
        if isinstance(result, str):
            note = _clean(result, 200)
            return True, note or "The gentle check was spoken locally."
        return False, "The local voice returned an unknown answer."

    # -- checks and escalation ---------------------------------------------
    def _escalate(
        self,
        state: Dict[str, Any],
        check: Dict[str, Any],
        now: float,
        *,
        reason: str,
    ) -> Dict[str, Any]:
        stamp = _iso(now)
        contacts = self._contacts(state)
        safety = safety_block()
        note = (
            "OffGrid sent no messages automatically and contacted no one. "
            "Call the listed contacts by phone now. If you suspect an emergency, "
            "call local emergency services."
        )
        check["status"] = "escalated"
        check["escalated_at"] = stamp
        check["escalation_ready"] = True
        check["escalation_note"] = note
        check["escalation_reason"] = _clean(reason, 160)
        check["escalation_contacts"] = list(contacts)
        check["messages_sent"] = 0
        check["safety"] = copy.deepcopy(safety)
        record = {
            "type": "escalation",
            "check_id": check["id"],
            "status": "escalated",
            "at": stamp,
            "reason": _clean(reason, 160),
            "contacts": list(contacts),
            "messages_sent": 0,
            "automatic_contact": False,
            "note": note,
            "stop_and_get_help": safety["stop_and_get_help"],
            "safety": copy.deepcopy(safety),
            "check": copy.deepcopy(check),
        }
        self._append_alert(
            state,
            {
                "type": "escalation",
                "level": "warning",
                "title": "Voice check not answered",
                "detail": note,
                "check_id": check["id"],
                "at": stamp,
                "contacts": list(contacts),
                "messages_sent": 0,
                "safety": copy.deepcopy(safety),
            },
        )
        self._log(
            "alert",
            "Voice check needs a person to call",
            note,
            {"check_id": check["id"], "contacts": contacts, "messages_sent": 0},
        )
        return record

    def run_checks(self, *, at: Any = None) -> Dict[str, Any]:
        state = self._load()
        now = self._now(at)
        stamp = _iso(now)
        safety = safety_block()
        if not state.get("configured"):
            return {
                "enabled": False,
                "checked_at": stamp,
                "escalated": [],
                "pending": 0,
                "pending_past_due": 0,
                "message": "The guardian angel is not set up. No checks were made.",
                "safety": safety,
            }
        if not state.get("enabled"):
            return {
                "enabled": False,
                "checked_at": stamp,
                "escalated": [],
                "pending": 0,
                "pending_past_due": 0,
                "message": "The guardian angel is turned off. No checks were made.",
                "safety": safety,
            }
        escalated: List[Dict[str, Any]] = []
        pending_past_due = 0
        for check in state.get("checks") or []:
            if not isinstance(check, dict) or check.get("status") != "pending_voice_check":
                continue
            try:
                due = float(check.get("ts_due"))
            except (TypeError, ValueError):
                continue
            if now >= due:
                pending_past_due += 1
                escalated.append(
                    self._escalate(state, check, now, reason="the gentle voice check was not answered before the grace period ended")
                )
        pending = sum(
            1
            for row in (state.get("checks") or [])
            if isinstance(row, Mapping) and row.get("status") == "pending_voice_check"
        )
        if escalated or pending_past_due:
            self._save(state)
        message = (
            f"{len(escalated)} voice check(s) need a person to call. OffGrid sent no messages."
            if escalated
            else "No pending voice check is past due."
        )
        return {
            "enabled": True,
            "checked_at": stamp,
            "escalated": escalated,
            "pending": pending,
            "pending_past_due": pending_past_due,
            "message": message,
            "safety": safety,
        }

    def checks(self) -> List[Dict[str, Any]]:
        state = self._load()
        return [copy.deepcopy(dict(row)) for row in state.get("checks") or [] if isinstance(row, Mapping)]

    def acknowledge(self, check_id: Any, *, okay: bool = True, note: Any = "") -> Dict[str, Any]:
        state = self._load()
        ident = _clean(check_id, 64)
        if not ident:
            raise AngelError("choose a check id from: offgrid angel checks")
        target: Optional[Dict[str, Any]] = None
        for check in state.get("checks") or []:
            if isinstance(check, dict) and check.get("id") == ident:
                target = check
                break
        if target is None:
            raise AngelError(f"no check with id {ident!r}")
        now = self._now()
        stamp = _iso(now)
        clean_note = _clean(note, 240)
        if target.get("status") != "pending_voice_check":
            existing_status = str(target.get("status") or "")
            if existing_status == "escalated" and okay is False:
                return {
                    "type": "escalation",
                    "check_id": target.get("id"),
                    "status": "escalated",
                    "at": target.get("escalated_at") or stamp,
                    "reason": target.get("escalation_reason") or "the voice check was not answered",
                    "contacts": list(target.get("escalation_contacts") or self._contacts(state)),
                    "messages_sent": 0,
                    "automatic_contact": False,
                    "note": target.get("escalation_note")
                    or "OffGrid sent no messages automatically. Call the listed contacts by phone now.",
                    "safety": safety_block(),
                    "check": copy.deepcopy(dict(target)),
                    "message": "This check was already escalated. OffGrid sent no messages automatically.",
                }
            return {
                "type": "check",
                "check_id": target.get("id"),
                "status": existing_status,
                "okay": target.get("okay"),
                "note": clean_note or str(target.get("note") or ""),
                "escalated": False,
                "check": copy.deepcopy(dict(target)),
                "safety": safety_block(),
                "message": "This check was already finished. No new escalation was made.",
            }
        target["acknowledged_at"] = stamp
        target["okay"] = bool(okay)
        target["note"] = clean_note
        if okay:
            target["status"] = "resolved_false_alarm"
            target["escalation_ready"] = False
            self._append_alert(
                state,
                {
                    "type": "check",
                    "level": "notice",
                    "title": "Voice check answered okay",
                    "detail": clean_note or "The person or caregiver said the person is okay.",
                    "check_id": target["id"],
                    "at": stamp,
                    "safety": safety_block(),
                },
            )
            self._save(state)
            self._log(
                "decision",
                "Voice check answered okay",
                "No escalation was made.",
                {"check_id": target["id"]},
            )
            return {
                "type": "check",
                "check_id": target["id"],
                "status": "resolved_false_alarm",
                "okay": True,
                "note": clean_note,
                "escalated": False,
                "check": copy.deepcopy(dict(target)),
                "safety": safety_block(),
                "message": "Marked as okay. No escalation was made.",
            }
        record = self._escalate(
            state,
            target,
            now,
            reason=clean_note or "the person or caregiver said they are not okay",
        )
        self._save(state)
        record["message"] = "The person or caregiver said they are not okay. Call now. OffGrid sent no messages automatically."
        return record

    # -- status, alerts and sources ----------------------------------------
    def alerts(self, limit: int = 50) -> List[Dict[str, Any]]:
        state = self._load()
        rows = [copy.deepcopy(dict(row)) for row in state.get("alerts") or [] if isinstance(row, Mapping)]
        try:
            count = max(1, min(200, int(limit)))
        except (TypeError, ValueError):
            count = 50
        return list(reversed(rows[-count:]))

    def status(self) -> Dict[str, Any]:
        state = self._load()
        signals = [dict(row) for _, row in sorted((state.get("signals") or {}).items())]
        summary: List[Dict[str, Any]] = []
        for name, row in sorted((state.get("baseline") or {}).items()):
            buckets = row.get("buckets") if isinstance(row, Mapping) and isinstance(row.get("buckets"), Mapping) else {}
            total = sum(max(0, int(item.get("samples") or 0)) for item in buckets.values() if isinstance(item, Mapping))
            active = sum(max(0, int(item.get("active") or 0)) for item in buckets.values() if isinstance(item, Mapping))
            summary.append({"signal": name, "samples": total, "active": active, "learning": total < MIN_BASELINE_SAMPLES})
        checks = [dict(row) for row in state.get("checks") or [] if isinstance(row, Mapping)]
        pending = [row for row in checks if row.get("status") == "pending_voice_check"]
        return {
            "configured": bool(state.get("configured")),
            "enabled": bool(state.get("enabled")),
            "consent": bool(state.get("consent")),
            "person_label": state.get("person_label"),
            "settings": dict(state.get("settings") or {}),
            "contacts": self._contacts(state),
            "signals": signals,
            "checks": checks,
            "pending_checks": len(pending),
            "baseline_summary": summary,
            "baseline_min_samples": MIN_BASELINE_SAMPLES,
            "privacy_note": PRIVACY_NOTE,
            "limits_note": LIMITS_NOTE,
            "safety": safety_block(),
            "sources": source_records(SOURCE_IDS),
        }

    def safety(self) -> Dict[str, Any]:
        return safety_block()

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)


# ---------------------------------------------------------------------------
# Plain text formatting
# ---------------------------------------------------------------------------
def format_status(status: Mapping[str, Any]) -> str:
    lines: List[str] = []
    if not status.get("configured"):
        lines.append("Guardian angel is not set up. Run: offgrid angel setup --person NAME --consent")
        lines.append(PRIVACY_NOTE)
        return "\n".join(lines)
    lines.append(f"Guardian angel for: {status.get('person_label') or 'Unnamed'}")
    lines.append("Monitoring: " + ("on" if status.get("enabled") else "off"))
    lines.append("Consent: " + ("on record" if status.get("consent") else "not given"))
    settings = status.get("settings") or {}
    lines.append(
        "Gentle voice check: {grace}s grace, {window}s agreement window, {minimum}+ signals".format(
            grace=settings.get("grace_seconds", 45),
            window=settings.get("agreement_window_seconds", 120),
            minimum=settings.get("min_signals", 2),
        )
    )
    contacts = status.get("contacts") or []
    lines.append("Contacts to call yourself: " + (", ".join(contacts) if contacts else "none set"))
    signals = status.get("signals") or []
    lines.append(f"Signals: {len(signals)}")
    for row in signals:
        extra = " (metadata only, no images)" if row.get("camera_metadata_only") else ""
        lines.append(f"  - {row.get('name')} ({row.get('kind')}) in {row.get('zone')}{extra}")
    baseline = status.get("baseline_summary") or []
    lines.append(f"Baseline learning needs {status.get('baseline_min_samples', MIN_BASELINE_SAMPLES)} routine samples per signal.")
    for row in baseline:
        state_text = "still learning" if row.get("learning") else "learned"
        lines.append(
            f"  - {row.get('signal')}: {row.get('samples')} routine samples, {row.get('active')} active ({state_text})"
        )
    lines.append(f"Pending voice checks: {status.get('pending_checks', 0)}")
    lines.append(PRIVACY_NOTE)
    lines.append(LIMITS_NOTE)
    return "\n".join(lines)


def format_result(result: Mapping[str, Any]) -> str:
    lines: List[str] = []
    if result.get("message"):
        lines.append(str(result["message"]))
    check = result.get("check")
    if isinstance(check, Mapping):
        lines.append(f"Check {check.get('id')}: {check.get('status')}")
        lines.append(f"Due: {check.get('due_at')}")
        if check.get("voice_message"):
            lines.append(str(check.get("voice_message")))
    if result.get("type") == "escalation" or result.get("status") == "escalated":
        lines.append("Contacts to call yourself: " + (", ".join(result.get("contacts") or []) or "none set"))
        lines.append(str(result.get("note") or ""))
        stop = result.get("stop_and_get_help")
        if stop:
            lines.append("Get help: " + str(stop))
    elif result.get("stop_and_get_help"):
        lines.append("Get help: " + str(result.get("stop_and_get_help")))
    return "\n".join(line for line in lines if line is not None)


def format_check_list(checks: Sequence[Mapping[str, Any]]) -> str:
    if not checks:
        return "No voice checks are saved."
    lines = ["Voice checks:"]
    for row in checks:
        lines.append(
            f"  - {row.get('id')} [{row.get('status')}] at {row.get('created_at')} "
            f"due {row.get('due_at')} signals: {', '.join(row.get('signals') or [])}"
        )
    return "\n".join(lines)


def format_alerts(alerts: Sequence[Mapping[str, Any]]) -> str:
    if not alerts:
        return "No guardian angel alerts are saved."
    lines = ["Guardian angel alerts:"]
    for row in alerts:
        lines.append(f"  - {row.get('at', '')} [{row.get('level', '')}] {row.get('title', '')}: {row.get('detail', '')}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "setup",
            "enable",
            "disable",
            "add-signal",
            "signals",
            "observe",
            "checks",
            "check",
            "acknowledge",
            "alerts",
            "status",
            "safety",
            "sources",
        ],
        help="setup, enable, disable, add-signal, signals, observe, checks, check, acknowledge, alerts, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="check id, note or other value")
    parser.add_argument("--person", default="", help="setup: short label for the person")
    parser.add_argument("--signal", default="", help="signal name")
    parser.add_argument("--kind", default="", help="signal kind: " + ", ".join(SIGNAL_KINDS))
    parser.add_argument("--zone", default="", help="signal zone, for example hall or kitchen")
    parser.add_argument("--active", choices=["yes", "no"], default="yes", help="observe: signal active (default yes)")
    parser.add_argument("--routine", choices=["yes", "no"], default="yes", help="observe: routine sample (default yes)")
    parser.add_argument("--at", default="", help="observe: local ISO time, for example 2026-12-21T08:00:00Z")
    parser.add_argument("--consent", action="store_true", help="setup or enable: explicit consent was given")
    parser.add_argument("--grace-seconds", type=int, default=None, help="setup: seconds before escalation (5 to 3600, default 45)")
    parser.add_argument("--agreement-seconds", type=int, default=None, help="setup: agreement window in seconds (10 to 3600, default 120)")
    parser.add_argument("--min-signals", type=int, default=None, help="setup: signals needed for agreement (2 to 4, default 2)")
    parser.add_argument("--contacts", default="", help="setup: people to call, separated by commas (names or phone labels)")
    parser.add_argument("--check-id", default="", help="acknowledge: check id from the checks list")
    parser.add_argument("--not-ok", action="store_true", help="acknowledge: person is not okay; escalate now")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    action = getattr(args, "action", "status") or "status"
    as_json = bool(getattr(args, "json", False))
    value = str(getattr(args, "value", "") or "").strip()
    angel = GuardianAngel(workspace)
    try:
        if action == "setup":
            person = str(getattr(args, "person", "") or "").strip() or value
            if not person:
                print("Use: offgrid angel setup --person NAME --consent")
                return 2
            kwargs: Dict[str, Any] = {"consent": bool(getattr(args, "consent", False))}
            if getattr(args, "grace_seconds", None) is not None:
                kwargs["grace_seconds"] = args.grace_seconds
            if getattr(args, "agreement_seconds", None) is not None:
                kwargs["agreement_window_seconds"] = args.agreement_seconds
            if getattr(args, "min_signals", None) is not None:
                kwargs["min_signals"] = args.min_signals
            raw_contacts = str(getattr(args, "contacts", "") or "").strip()
            if raw_contacts:
                kwargs["contacts"] = [
                    part.strip()
                    for part in raw_contacts.replace(";", ",").split(",")
                    if part.strip()
                ]
            status = angel.setup(person, **kwargs)
            if as_json:
                _print_json(status)
            else:
                print(format_status(status))
                print("Guardian angel is set up and monitoring is on.")
            return 0
        if action == "enable":
            status = angel.enable(consent=bool(getattr(args, "consent", False)))
            if as_json:
                _print_json(status)
            else:
                print(format_status(status))
                print("Monitoring is on.")
            return 0
        if action == "disable":
            status = angel.disable()
            if as_json:
                _print_json(status)
            else:
                print(format_status(status))
                print("Consent revoked. Monitoring is off.")
            return 0
        if action == "add-signal":
            name = str(getattr(args, "signal", "") or "").strip() or value
            if not name or not str(getattr(args, "kind", "") or "").strip() or not str(getattr(args, "zone", "") or "").strip():
                print("Use: offgrid angel add-signal --signal NAME --kind KIND --zone ZONE")
                return 2
            row = angel.add_signal(name, args.kind, args.zone)
            if as_json:
                _print_json(row)
            else:
                print(
                    f"Added signal {row['name']} ({row['kind']}) in {row['zone']}."
                    + (" Metadata only; no images are stored." if row.get("camera_metadata_only") else "")
                )
            return 0
        if action == "signals":
            rows = angel.list_signals()
            if as_json:
                _print_json({"signals": rows})
            else:
                if not rows:
                    print("No signals are saved.")
                else:
                    for row in rows:
                        extra = " (metadata only, no images)" if row.get("camera_metadata_only") else ""
                        print(f"- {row['name']} ({row['kind']}) in {row['zone']}{extra}")
            return 0
        if action == "observe":
            signal = str(getattr(args, "signal", "") or "").strip() or value
            if not signal:
                print("Use: offgrid angel observe --signal NAME --active yes|no --routine yes|no")
                return 2
            at = str(getattr(args, "at", "") or "").strip() or None
            result = angel.observe(
                signal,
                getattr(args, "active", "yes") == "yes",
                routine=getattr(args, "routine", "yes") == "yes",
                at=at,
            )
            if as_json:
                _print_json(result)
            else:
                print(format_result(result))
            return 1 if result.get("check") else 0
        if action == "checks":
            rows = angel.checks()
            if as_json:
                _print_json({"checks": rows})
            else:
                print(format_check_list(rows))
            return 0
        if action == "check":
            at = str(getattr(args, "at", "") or "").strip() or None
            result = angel.run_checks(at=at)
            if as_json:
                _print_json(result)
            else:
                print(result.get("message") or "")
                for record in result.get("escalated") or []:
                    print(format_result(record))
            return 1 if (result.get("escalated") or result.get("pending_past_due")) else 0
        if action == "acknowledge":
            ident = str(getattr(args, "check_id", "") or "").strip() or value
            if not ident:
                print("Use: offgrid angel acknowledge --check-id CHECK_ID [--not-ok] [--note TEXT]")
                return 2
            result = angel.acknowledge(
                ident,
                okay=not bool(getattr(args, "not_ok", False)),
                note=getattr(args, "note", "") or "",
            )
            if as_json:
                _print_json(result)
            else:
                print(format_result(result))
            return 1 if result.get("type") == "escalation" or result.get("status") == "escalated" else 0
        if action == "alerts":
            rows = angel.alerts()
            if as_json:
                _print_json({"alerts": rows})
            else:
                print(format_alerts(rows))
            return 0
        if action == "safety":
            block = angel.safety()
            if as_json:
                _print_json(block)
            else:
                print("Why: " + block["why"])
                print("Recognize: " + block["recognize"])
                print("Safe procedure:")
                for step in block["safe_procedure"]:
                    print("  - " + step)
                print("Stop and get help: " + block["stop_and_get_help"])
                for item in block["sources"]:
                    print(f"Source: {item['publisher']}, {item['title']} ({item['url']})")
            return 0
        if action == "sources":
            rows = angel.sources()
            if as_json:
                _print_json({"privacy_note": PRIVACY_NOTE, "limits_note": LIMITS_NOTE, "safety": angel.safety(), "sources": rows})
            else:
                print(PRIVACY_NOTE)
                print(LIMITS_NOTE)
                for item in rows:
                    print(f"- {item['publisher']}, {item['title']} ({item['url']})")
            return 0
        status = angel.status()
        if as_json:
            _print_json(status)
        else:
            print(format_status(status))
        return 0
    except AngelError as exc:
        print(f"Guardian angel could not finish: {exc}")
        return 2
    except OSError as exc:
        print(f"Guardian angel could not finish: {exc}")
        return 2
