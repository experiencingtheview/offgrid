"""Wi-Fi Sensing research notebook with calibration and false-alarm honesty.

OffGrid does not touch Wi-Fi radios, capture channel state information (CSI),
change router firmware or detect people.  This module is a local notebook for
owner-entered research notes, calibration runs, event feedback and false-alarm
counts.  It refuses medical and fall-detection claims outright.

Honest limits:

* Everything stays on this machine in ``.offgrid/field/wifisense.json``.
  There is no cloud, account, telemetry or network import.
* Readings and events are owner-entered or injected notes, not radio
  measurements.  No Wi-Fi hardware, firmware or CSI access exists here.
* Calibration is an owner log.  At least three runs is an owner-set minimum,
  not proof of accuracy.  False alarms are expected.
* OffGrid Wi-Fi sensing does not detect falls, breathing, heart rate, sleep,
  disease or any medical condition, and cannot replace a medical device or an
  emergency call.
* Wi-Fi sensing can reveal occupancy and movement.  Get consent from people in
  the space.  No cameras or microphones are used.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .field_log import FieldLogError, record as log_record
from .field_sources import format_safety_text, source_records
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "wifisense.json"
SCHEMA_VERSION = 1

MAX_NAME = 120
MAX_NOTE = 500
MAX_TEXT = 2000
MAX_STUDIES = 1000
MAX_STUDY_EVENTS = 100000
MAX_CALIBRATIONS = 100000
MAX_FEEDBACK = 100000
MAX_VALUE = 10000.0
MIN_CALIBRATION_RUNS = 3
DEFAULT_DRIFT_TOLERANCE = 0.25

SOURCE_IDS: Tuple[str, ...] = (
    "nist-wifi-sensing",
    "fcc-rf-safety",
    "cdc-older-adult-falls",
    "medlineplus-first-aid",
    "ready-plan",
)

LIMITS = (
    "This is a research notebook, not a working sensor. OffGrid does not access "
    "Wi-Fi radios, capture CSI, modify firmware, control routers or detect "
    "people. Calibration runs, readings and events are owner-entered or "
    "injected notes only. False alarms are expected. OffGrid Wi-Fi sensing "
    "does not detect falls, breathing, heart rate, sleep, vital signs, disease "
    "or any medical condition. Never rely on it for emergency, health or "
    "safety decisions."
)

PRIVACY_NOTE = (
    "Wi-Fi sensing can reveal occupancy and movement. Get consent from people "
    "in the space and stop if anyone withdraws consent. OffGrid uses no "
    "cameras or microphones here. Study names, notes, calibration runs, events "
    "and feedback stay local and unencrypted in .offgrid/field/wifisense.json "
    "and are never uploaded."
)

MEDICAL_REFUSAL = (
    "OffGrid Wi-Fi sensing does not detect falls, breathing, heart rate, "
    "sleep, disease or any medical condition, and cannot replace a medical "
    "device or an emergency call. For a fall, breathing trouble or other "
    "emergency, check on the person and call local emergency services."
)

MEDICAL_TERMS: Tuple[str, ...] = (
    "fall",
    "falls",
    "fallen",
    "fall detection",
    "fall detector",
    "fall monitor",
    "fall risk",
    "falling detection",
    "falling detector",
    "breathing",
    "breath",
    "apnea",
    "heart",
    "heartbeat",
    "pulse",
    "vital",
    "vitals",
    "blood pressure",
    "blood oxygen",
    "oxygen",
    "saturation",
    "sleep",
    "seizure",
    "stroke",
    "cancer",
    "diabetes",
    "asthma",
    "copd",
    "respiratory",
    "illness",
    "diagnose",
    "diagnosis",
    "disease",
    "medical",
    "medication",
    "medicine",
    "patient",
    "health",
    "health care",
    "healthcare",
    "health emergency",
)

_EVENT_KINDS = ("motion", "presence", "unknown")
_CLASSIFICATIONS = ("detected", "not_detected")
_OUTCOMES = ("real", "false_alarm", "unsure")

_ACTIONS = (
    "study-enable",
    "study-disable",
    "study-reconsent",
    "study-list",
    "study-show",
    "calibrate",
    "calibration-status",
    "event-log",
    "event-list",
    "event-show",
    "feedback",
    "summary",
    "needs-review",
    "drift-check",
    "report",
    "claims-check",
    "research-note",
    "status",
    "safety",
    "sources",
)

_CALIBRATION_NOTE = (
    "At least 3 calibration runs are an owner-set minimum, not proof of accuracy."
)
_EVENT_CLAIM = "Owner-recorded radio observation only. Not verified, not medical."
_EVENT_MESSAGE = "Logged as an unverified research event. False alarms are expected."
_SUMMARY_NOTE = (
    "False-alarm rate comes from owner feedback only. It does not validate the "
    "system or prove safety."
)


class WifiSenseError(ValueError):
    """A study, calibration, event or feedback request was not valid."""


class WifiSenseRefused(WifiSenseError):
    """A request was refused for consent, medical-claim or safety reasons."""

    def __init__(self, message: str, safety: Optional[Mapping[str, Any]] = None) -> None:
        super().__init__(message)
        self.safety = dict(safety) if safety else None


def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())[:limit]


def _number(value: Any, label: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool):
        raise WifiSenseError(f"{label} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise WifiSenseError(f"{label} must be a number") from None
    if not math.isfinite(number):
        raise WifiSenseError(f"{label} must be a real number")
    if number < minimum or number > maximum:
        raise WifiSenseError(f"{label} must be between {minimum:g} and {maximum:g}")
    return round(number, 4)


def _whole(value: Any, label: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool):
        raise WifiSenseError(f"{label} must be a whole number")
    if isinstance(value, float) and not value.is_integer():
        raise WifiSenseError(f"{label} must be a whole number")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise WifiSenseError(f"{label} must be a whole number") from None
    if number < minimum or number > maximum:
        raise WifiSenseError(f"{label} must be between {minimum} and {maximum}")
    return number


def _state_path(root: Path) -> Path:
    return root / STATE_DIRECTORY / STATE_FILENAME


def _found_terms(text: str) -> List[str]:
    low = text.casefold()
    found: List[str] = []
    for term in MEDICAL_TERMS:
        # Match whole words only so ordinary words such as rainfall, falling,
        # healthy or hearth do not trigger a medical refusal.
        pattern = r"(?<![a-z])" + re.escape(term.casefold()) + r"(?![a-z])"
        if re.search(pattern, low):
            found.append(term)
    return found


def _safety(why: str, recognize: str, safe: str, stop: str, ids: Sequence[str]) -> Dict[str, Any]:
    return {
        "why": why,
        "recognize": recognize,
        "safe_procedure": safe,
        "stop_and_get_help": stop,
        "sources": source_records(ids),
    }


def _general_safety() -> Dict[str, Any]:
    return _safety(
        (
            "Wi-Fi sensing is an experimental research area. A notebook entry "
            "can miss real events, raise false alarms and reveal who is in a "
            "space. It is not a medical device, fall monitor or emergency "
            "service."
        ),
        (
            "You rely on an unverified event for health or safety, see repeated "
            "false alarms, have too few calibration runs, or someone in the "
            "space has not consented."
        ),
        (
            "Get consent from people in the space. Calibrate with known "
            "conditions such as an empty room and normal activity. Record "
            "owner feedback and check the false-alarm rate. Never rely on this "
            "tool for health, fall or emergency decisions. Keep human checks "
            "and a family emergency plan. Leave router radio settings at the "
            "manufacturer defaults and within FCC rules."
        ),
        (
            "For a fall, breathing trouble or any emergency, check on the "
            "person and call local emergency services. Do not wait for Wi-Fi "
            "data. Stop using the study if anyone withdraws consent."
        ),
        SOURCE_IDS,
    )


def _consent_safety() -> Dict[str, Any]:
    return _safety(
        (
            "Wi-Fi sensing can reveal whether someone is present and how they "
            "move. Studying a space without consent invades privacy."
        ),
        (
            "People in the space did not agree, someone withdrew consent, or "
            "the study is being used to watch a person without their knowledge."
        ),
        (
            "Ask everyone in the space for explicit consent before enabling a "
            "study. Explain what notes you record and that no camera or "
            "microphone is used. Disable the study as soon as anyone withdraws "
            "consent."
        ),
        (
            "Stop the study and remove nothing silently: disable it so the "
            "history stays visible. Ask the people affected if you are unsure "
            "about consent or privacy rules."
        ),
        ("nist-wifi-sensing", "ready-plan"),
    )


def _medical_refusal_safety() -> Dict[str, Any]:
    return _safety(
        (
            MEDICAL_REFUSAL
            + " OffGrid has no radio access and cannot measure breathing, "
            "heart rate, falls or any vital sign."
        ),
        (
            "A note or request mentions a fall, breathing, heart rate, sleep, "
            "vitals, seizure, diagnosis, disease or medical monitoring."
        ),
        (
            "Do not use Wi-Fi notes as a health or safety monitor. Keep human "
            "checks, a working phone and an emergency plan. Use a proper "
            "medical device only as a clinician directs."
        ),
        (
            "If someone has fallen, is struggling to breathe or has another "
            "emergency, check on the person and call local emergency services "
            "immediately. Do not wait for Wi-Fi data."
        ),
        (
            "nist-wifi-sensing",
            "cdc-older-adult-falls",
            "medlineplus-first-aid",
            "ready-plan",
        ),
    )


def _detection_notice() -> Dict[str, Any]:
    return _safety(
        (
            "This event is an owner-entered research note. It is unverified and "
            "false alarms are expected. It does not confirm that anyone is "
            "present or in danger."
        ),
        (
            "You are tempted to treat a detected note as a confirmed presence, "
            "fall or emergency, or to skip checking on someone because no "
            "event was logged."
        ),
        (
            "Check on people yourself. Review events and record real or false "
            "alarm feedback. Remember that missed events are possible and that "
            "no automatic alert is sent."
        ),
        (
            "For a real emergency call local emergency services and check on "
            "the person. Do not rely on this notebook to summon help."
        ),
        ("nist-wifi-sensing", "medlineplus-first-aid", "ready-plan"),
    )


def _as_bool(value: Any) -> bool:
    return value is True


def _normalize_calibration(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return None
    label = _clean(raw.get("label"), MAX_NAME)
    if not label:
        return None
    try:
        baseline = _number(raw.get("baseline", 0.0), "baseline", 0.0, MAX_VALUE)
        variance = _number(raw.get("variance", 0.0), "variance", 0.0, MAX_VALUE)
        samples = _whole(raw.get("samples", 1), "samples", 1, 100000)
    except WifiSenseError:
        return None
    return {
        "id": _clean(raw.get("id"), 40) or uuid.uuid4().hex[:10],
        "label": label,
        "baseline": baseline,
        "variance": variance,
        "samples": samples,
        "at": _clean(raw.get("at"), 40),
        "note": _clean(raw.get("note"), MAX_NOTE),
    }


def _normalize_study(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return None
    name = _clean(raw.get("name"), MAX_NAME)
    if not name:
        return None
    calibrations = []
    for item in raw.get("calibrations") if isinstance(raw.get("calibrations"), list) else []:
        row = _normalize_calibration(item)
        if row is not None:
            calibrations.append(row)
    calibrations = calibrations[-MAX_CALIBRATIONS:]
    return {
        "id": _clean(raw.get("id"), 40) or uuid.uuid4().hex[:10],
        "name": name,
        "space": _clean(raw.get("space"), MAX_NAME),
        "consent": _as_bool(raw.get("consent")),
        "enabled": _as_bool(raw.get("enabled")),
        "note": _clean(raw.get("note"), MAX_NOTE),
        "created_at": _clean(raw.get("created_at"), 40),
        "calibrations": calibrations,
    }


def _normalize_event(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return None
    kind = _clean(raw.get("kind"), 40).lower() or "motion"
    if kind not in _EVENT_KINDS:
        return None
    classification = _clean(raw.get("classification"), 40).lower() or "detected"
    if classification not in _CLASSIFICATIONS:
        return None
    outcome = _clean(raw.get("outcome"), 40).lower() or "unreviewed"
    if outcome not in ("unreviewed",) + _OUTCOMES:
        outcome = "unreviewed"
    try:
        observed = _number(raw.get("observed", 0.0), "observed", 0.0, MAX_VALUE)
        threshold = _number(raw.get("threshold", 0.0), "threshold", 0.0, MAX_VALUE)
    except WifiSenseError:
        return None
    return {
        "id": _clean(raw.get("id"), 40) or uuid.uuid4().hex[:10],
        "study_id": _clean(raw.get("study_id"), 40),
        "kind": kind,
        "observed": observed,
        "threshold": threshold,
        "classification": classification,
        "at": _clean(raw.get("at"), 40),
        "note": _clean(raw.get("note"), MAX_NOTE),
        "outcome": outcome,
        "calibration_ready": _as_bool(raw.get("calibration_ready")),
        "verified": False,
        "claim": _EVENT_CLAIM,
    }


def _normalize_feedback(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return None
    event_id = _clean(raw.get("event_id"), 40)
    outcome = _clean(raw.get("outcome"), 40).lower()
    if not event_id or outcome not in _OUTCOMES:
        return None
    return {
        "id": _clean(raw.get("id"), 40) or uuid.uuid4().hex[:10],
        "event_id": event_id,
        "outcome": outcome,
        "note": _clean(raw.get("note"), MAX_NOTE),
        "at": _clean(raw.get("at"), 40),
    }


def _normalize_state(raw: Any) -> Dict[str, Any]:
    data = raw if isinstance(raw, Mapping) else {}
    studies = []
    for item in data.get("studies") if isinstance(data.get("studies"), list) else []:
        row = _normalize_study(item)
        if row is not None:
            studies.append(row)
    events = []
    for item in data.get("events") if isinstance(data.get("events"), list) else []:
        row = _normalize_event(item)
        if row is not None:
            events.append(row)
    feedback = []
    for item in data.get("feedback") if isinstance(data.get("feedback"), list) else []:
        row = _normalize_feedback(item)
        if row is not None:
            feedback.append(row)
    return {
        "version": SCHEMA_VERSION,
        "studies": studies[-MAX_STUDIES:],
        "events": events[-MAX_STUDY_EVENTS:],
        "feedback": feedback[-MAX_FEEDBACK:],
    }


class WifiSenseLab:
    """One workspace's local Wi-Fi sensing research notebook."""

    def __init__(self, root: Any, *, clock: Optional[Callable[[], float]] = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock
        self._state = self._load()

    # -- state -------------------------------------------------------------
    def _load(self) -> Dict[str, Any]:
        return _normalize_state(read_private_json(self.root, _state_path(self.root)))

    def _save(self) -> None:
        path = _state_path(self.root)
        if not safe_state_path(self.root, path):
            raise WifiSenseError("the Wi-Fi sensing state path is not safe to write")
        write_private_json(
            self.root,
            path,
            self._state,
            error_cls=WifiSenseError,
            invalid_message="the Wi-Fi sensing state path is not safe to write",
            failure_prefix="the Wi-Fi sensing state could not be saved",
        )

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        try:
            log_record(self.root, category, "wifisense", title, detail, meta=meta, clock=self.clock)
        except FieldLogError:
            pass

    def _now(self) -> str:
        return utc_stamp(self.clock)

    def _find_study(self, ref: Any) -> Dict[str, Any]:
        text = _clean(ref, MAX_NAME)
        if not text:
            raise WifiSenseError("Give a study id or name. Run: offgrid wifi-sensing study-list")
        for study in self._state["studies"]:
            if study["id"] == text:
                return study
        matches = [
            study for study in self._state["studies"] if study["name"].casefold() == text.casefold()
        ]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise WifiSenseError(
                f"More than one study is named {text!r}. Use the study id from study-list."
            )
        raise WifiSenseError(f"No study matches {text!r}. Run: offgrid wifi-sensing study-list")

    def _find_event(self, ref: Any) -> Dict[str, Any]:
        text = _clean(ref, MAX_NAME)
        if not text:
            raise WifiSenseError("Give an event id. Run: offgrid wifi-sensing event-list")
        for event in self._state["events"]:
            if event["id"] == text:
                return event
        raise WifiSenseError(f"No event matches {text!r}. Run: offgrid wifi-sensing event-list")

    def _require_enabled(self, study: Mapping[str, Any]) -> None:
        if not study.get("enabled") or not study.get("consent"):
            raise WifiSenseRefused(
                "This study is disabled or has no consent. Re-enable it with consent before logging.",
                _consent_safety(),
            )

    # -- studies -----------------------------------------------------------
    def study_enable(
        self, name: Any, *, space: Any = "", consent: Any = False, note: Any = ""
    ) -> Dict[str, Any]:
        clean_name = _clean(name, MAX_NAME)
        if not clean_name:
            raise WifiSenseError("give the study a short name")
        clean_space = _clean(space, MAX_NAME)
        clean_note = _clean(note, MAX_NOTE)
        if _found_terms(" ".join((clean_name, clean_space, clean_note))):
            raise WifiSenseRefused(MEDICAL_REFUSAL, _medical_refusal_safety())
        if not _as_bool(consent):
            raise WifiSenseRefused(
                "Wi-Fi sensing needs explicit consent from people in the space. Add consent to enable a study.",
                _consent_safety(),
            )
        now = self._now()
        study = {
            "id": uuid.uuid4().hex[:10],
            "name": clean_name,
            "space": clean_space,
            "consent": True,
            "enabled": True,
            "note": clean_note,
            "created_at": now,
            "calibrations": [],
        }
        self._state["studies"].append(study)
        self._save()
        self._log("action", "Wi-Fi sensing study enabled", f"{clean_name} (consent recorded)", study_id=study["id"])
        return {
            "ok": True,
            "study": dict(study),
            "privacy_note": PRIVACY_NOTE,
            "message": "Study enabled with recorded consent. This is a research notebook, not a sensor.",
        }

    def study_disable(self, study_id: Any, *, reason: Any = "") -> Dict[str, Any]:
        study = self._find_study(study_id)
        study["enabled"] = False
        study["consent"] = False
        self._save()
        self._log(
            "decision",
            "Wi-Fi sensing study disabled",
            f"{study['name']}: consent withdrawn" + (f" ({_clean(reason, MAX_NOTE)})" if reason else ""),
            study_id=study["id"],
        )
        return {
            "ok": True,
            "study": dict(study),
            "message": "Study disabled and consent cleared. History is kept; calibrating and logging need new consent.",
        }

    def study_reconsent(self, study_id: Any, *, consent: Any = False) -> Dict[str, Any]:
        study = self._find_study(study_id)
        if not _as_bool(consent):
            raise WifiSenseRefused(
                "Re-enabling a study needs explicit consent again.",
                _consent_safety(),
            )
        study["consent"] = True
        study["enabled"] = True
        self._save()
        self._log("action", "Wi-Fi sensing study re-enabled", f"{study['name']} (consent recorded again)", study_id=study["id"])
        return {"ok": True, "study": dict(study), "message": "Study enabled again with recorded consent."}

    def study_list(self) -> List[Dict[str, Any]]:
        out = []
        for study in self._state["studies"]:
            row = dict(study)
            row["calibrations"] = [dict(item) for item in study["calibrations"]]
            row["calibration_count"] = len(study["calibrations"])
            row["calibration_ready"] = len(study["calibrations"]) >= MIN_CALIBRATION_RUNS
            out.append(row)
        return out

    def study_show(self, study_id: Any) -> Dict[str, Any]:
        study = self._find_study(study_id)
        row = dict(study)
        row["calibrations"] = [dict(item) for item in study["calibrations"]]
        row["calibration_count"] = len(study["calibrations"])
        row["calibration_ready"] = len(study["calibrations"]) >= MIN_CALIBRATION_RUNS
        row["event_count"] = len([item for item in self._state["events"] if item["study_id"] == study["id"]])
        return row

    # -- calibration -------------------------------------------------------
    def calibrate(
        self,
        study_id: Any,
        label: Any,
        *,
        baseline: Any = 0.0,
        variance: Any = 0.0,
        samples: Any = 1,
        note: Any = "",
    ) -> Dict[str, Any]:
        study = self._find_study(study_id)
        self._require_enabled(study)
        clean_label = _clean(label, MAX_NAME)
        if not clean_label:
            raise WifiSenseError("give the calibration run a short label, for example empty_room")
        hits = _found_terms(clean_label + " " + _clean(note, MAX_NOTE))
        if hits:
            raise WifiSenseRefused(MEDICAL_REFUSAL, _medical_refusal_safety())
        base = _number(baseline, "baseline", 0.0, MAX_VALUE)
        var = _number(variance, "variance", 0.0, MAX_VALUE)
        count_samples = _whole(samples, "samples", 1, 100000)
        if len(study["calibrations"]) >= MAX_CALIBRATIONS:
            raise WifiSenseError("this study has reached its calibration record limit")
        row = {
            "id": uuid.uuid4().hex[:10],
            "label": clean_label,
            "baseline": base,
            "variance": var,
            "samples": count_samples,
            "at": self._now(),
            "note": _clean(note, MAX_NOTE),
        }
        study["calibrations"].append(row)
        self._save()
        self._log(
            "action",
            "Wi-Fi sensing calibration logged",
            f"{study['name']}: {clean_label} (owner-entered, no radio measurement)",
            study_id=study["id"],
            calibration_id=row["id"],
        )
        count = len(study["calibrations"])
        by_label: Dict[str, int] = {}
        for item in study["calibrations"]:
            by_label[item["label"]] = by_label.get(item["label"], 0) + 1
        ready = count >= MIN_CALIBRATION_RUNS
        return {
            "ok": True,
            "study_id": study["id"],
            "calibration": dict(row),
            "calibration_count": count,
            "calibration_ready": ready,
            "ready_note": _CALIBRATION_NOTE,
            "calibrations_by_label": by_label,
            "note": "Owner-entered calibration note only. OffGrid did not measure the room or radio.",
        }

    def calibration_status(self, study_id: Any) -> Dict[str, Any]:
        study = self._find_study(study_id)
        count = len(study["calibrations"])
        by_label: Dict[str, int] = {}
        for item in study["calibrations"]:
            by_label[item["label"]] = by_label.get(item["label"], 0) + 1
        return {
            "ok": True,
            "study_id": study["id"],
            "study_name": study["name"],
            "calibration_count": count,
            "calibration_ready": count >= MIN_CALIBRATION_RUNS,
            "labels": by_label,
            "minimum_runs": MIN_CALIBRATION_RUNS,
            "note": _CALIBRATION_NOTE,
        }

    # -- events and feedback ----------------------------------------------
    def log_event(
        self,
        study_id: Any,
        *,
        kind: Any = "motion",
        observed: Any = 0.0,
        threshold: Any = 0.0,
        classification: Any = "detected",
        note: Any = "",
    ) -> Dict[str, Any]:
        study = self._find_study(study_id)
        self._require_enabled(study)
        kind_text = _clean(kind, 40).lower() or "motion"
        note_text = _clean(note, MAX_NOTE)
        hits = _found_terms(kind_text + " " + note_text)
        if hits:
            raise WifiSenseRefused(MEDICAL_REFUSAL, _medical_refusal_safety())
        if kind_text not in _EVENT_KINDS:
            raise WifiSenseError("kind must be one of: " + ", ".join(_EVENT_KINDS))
        obs = _number(observed, "observed", 0.0, MAX_VALUE)
        limit = _number(threshold, "threshold", 0.0, MAX_VALUE)
        cls = _clean(classification, 40).lower() or "detected"
        if cls not in _CLASSIFICATIONS:
            raise WifiSenseError("classification must be one of: " + ", ".join(_CLASSIFICATIONS))
        if len(self._state["events"]) >= MAX_STUDY_EVENTS:
            raise WifiSenseError("this workspace has reached its event record limit")
        ready = len(study["calibrations"]) >= MIN_CALIBRATION_RUNS
        event = {
            "id": uuid.uuid4().hex[:10],
            "study_id": study["id"],
            "kind": kind_text,
            "observed": obs,
            "threshold": limit,
            "classification": cls,
            "at": self._now(),
            "note": note_text,
            "outcome": "unreviewed",
            "calibration_ready": ready,
            "verified": False,
            "claim": _EVENT_CLAIM,
        }
        self._state["events"].append(event)
        self._save()
        self._log(
            "notice",
            "Wi-Fi sensing research event logged",
            f"{study['name']}: {kind_text} {cls} (unverified, calibration_ready={ready})",
            study_id=study["id"],
            event_id=event["id"],
        )
        alert = None
        if cls == "detected":
            alert = {
                "type": "unverified_detection",
                "level": "notice",
                "verified": False,
                "medical_claim": False,
                "why": _detection_notice()["why"],
                "recognize": _detection_notice()["recognize"],
                "safe_procedure": _detection_notice()["safe_procedure"],
                "stop_and_get_help": _detection_notice()["stop_and_get_help"],
                "sources": _detection_notice()["sources"],
            }
        return {
            "ok": True,
            "event": dict(event),
            "calibration_ready": ready,
            "verified": False,
            "alert": alert,
            "message": _EVENT_MESSAGE,
            "note": _CALIBRATION_NOTE if not ready else "Calibration runs are recorded, but readings remain unverified.",
        }

    def list_events(self, study_id: Any = None) -> List[Dict[str, Any]]:
        if study_id:
            study = self._find_study(study_id)
            rows = [dict(item) for item in self._state["events"] if item["study_id"] == study["id"]]
        else:
            rows = [dict(item) for item in self._state["events"]]
        return rows

    def show_event(self, event_id: Any) -> Dict[str, Any]:
        return dict(self._find_event(event_id))

    def feedback(self, event_id: Any, outcome: Any = "unsure", *, note: Any = "") -> Dict[str, Any]:
        event = self._find_event(event_id)
        text = _clean(outcome, 40).lower() or "unsure"
        if text not in _OUTCOMES:
            raise WifiSenseError("outcome must be one of: " + ", ".join(_OUTCOMES))
        note_text = _clean(note, MAX_NOTE)
        if _found_terms(note_text):
            raise WifiSenseRefused(MEDICAL_REFUSAL, _medical_refusal_safety())
        now = self._now()
        event["outcome"] = text
        row = {
            "id": uuid.uuid4().hex[:10],
            "event_id": event["id"],
            "outcome": text,
            "note": note_text,
            "at": now,
        }
        if len(self._state["feedback"]) >= MAX_FEEDBACK:
            raise WifiSenseError("this workspace has reached its feedback record limit")
        self._state["feedback"].append(row)
        self._save()
        self._log(
            "decision",
            "Wi-Fi sensing event feedback recorded",
            f"{event['id']}: {text}",
            study_id=event["study_id"],
            event_id=event["id"],
            outcome=text,
        )
        return {
            "ok": True,
            "event": dict(event),
            "feedback": dict(row),
            "summary": self.summary(event["study_id"]),
        }

    def needs_review(self, study_id: Any = None) -> Dict[str, Any]:
        """List owner events that still need feedback for honest counts."""
        study = self._find_study(study_id) if study_id else None
        rows: List[Dict[str, Any]] = []
        for event in self._state["events"]:
            if event.get("outcome") != "unreviewed":
                continue
            if study and event.get("study_id") != study["id"]:
                continue
            rows.append(
                {
                    "id": event.get("id", ""),
                    "study_id": event.get("study_id", ""),
                    "kind": event.get("kind", ""),
                    "observed": event.get("observed", 0.0),
                    "threshold": event.get("threshold", 0.0),
                    "classification": event.get("classification", ""),
                    "at": event.get("at", ""),
                    "note": event.get("note", ""),
                }
            )
        return {
            "ok": True,
            "study_id": study["id"] if study else "",
            "study_name": study.get("name", "") if study else "",
            "unreviewed": len(rows),
            "events": rows,
            "note": (
                _SUMMARY_NOTE
                + " Record feedback for each event as real, false_alarm or unsure; "
                "unsure is excluded from the rate. No automatic alert is sent."
            ),
            "verified": False,
            "medical_claims": False,
            "claim": (
                "Research review queue only. Owner-entered notes; no radio or CSI "
                "access; no medical claims."
            ),
            "limits": LIMITS,
            "safety": _general_safety(),
        }

    def summary(self, study_id: Any = None) -> Dict[str, Any]:
        study = self._find_study(study_id) if study_id else None
        events = [
            item for item in self._state["events"] if not study or item["study_id"] == study["id"]
        ]
        real = len([item for item in events if item["outcome"] == "real"])
        false = len([item for item in events if item["outcome"] == "false_alarm"])
        unsure = len([item for item in events if item["outcome"] == "unsure"])
        unreviewed = len([item for item in events if item["outcome"] == "unreviewed"])
        decided = real + false
        rate: Optional[float] = round(false / decided, 4) if decided else None
        studies = [study] if study else self._state["studies"]
        calibration = [
            {
                "study_id": item["id"],
                "name": item["name"],
                "calibration_count": len(item["calibrations"]),
                "calibration_ready": len(item["calibrations"]) >= MIN_CALIBRATION_RUNS,
            }
            for item in studies
        ]
        return {
            "ok": True,
            "study_id": study["id"] if study else "",
            "events": len(events),
            "unreviewed": unreviewed,
            "real": real,
            "false_alarm": false,
            "unsure": unsure,
            "decided": decided,
            "false_alarm_rate": rate,
            "calibration": calibration,
            "medical_claims": False,
            "verified": False,
            "false_alarm_note": _SUMMARY_NOTE,
            "note": _SUMMARY_NOTE,
        }

    def calibration_drift(
        self, study_id: Any, *, tolerance: Any = DEFAULT_DRIFT_TOLERANCE
    ) -> Dict[str, Any]:
        """Compare owner-entered calibration runs against an owner-set tolerance."""
        study = self._find_study(study_id)
        tol = _number(tolerance, "tolerance", 0.0, MAX_VALUE)
        runs = [dict(item) for item in study["calibrations"]]
        base: Dict[str, Any] = {
            "ok": True,
            "study_id": study["id"],
            "study_name": study["name"],
            "runs": len(runs),
            "tolerance": tol,
            "sufficient": len(runs) >= 2,
            "baseline_min": None,
            "baseline_max": None,
            "baseline_spread": None,
            "variance_min": None,
            "variance_max": None,
            "variance_spread": None,
            "baseline_drift": False,
            "variance_drift": False,
            "drift_suspected": False,
            "drift_status": "not_enough_runs",
            "latest": None,
            "unverified": True,
            "verified": False,
            "medical_claims": False,
            "safety": _general_safety(),
        }
        if len(runs) < 2:
            base["note"] = (
                _CALIBRATION_NOTE
                + " Add at least two calibration runs to compare drift. Values are "
                "owner-entered only, not radio measurements."
            )
            return base
        baselines: List[float] = []
        variances: List[float] = []
        for item in runs:
            try:
                baselines.append(float(item.get("baseline") or 0.0))
            except (TypeError, ValueError):
                baselines.append(0.0)
            try:
                variances.append(float(item.get("variance") or 0.0))
            except (TypeError, ValueError):
                variances.append(0.0)
        b_min = round(min(baselines), 4)
        b_max = round(max(baselines), 4)
        v_min = round(min(variances), 4)
        v_max = round(max(variances), 4)
        b_spread = round(b_max - b_min, 4)
        v_spread = round(v_max - v_min, 4)
        b_drift = b_spread > tol
        v_drift = v_spread > tol
        drift = b_drift or v_drift
        latest = runs[-1]
        base.update(
            {
                "baseline_min": b_min,
                "baseline_max": b_max,
                "baseline_spread": b_spread,
                "variance_min": v_min,
                "variance_max": v_max,
                "variance_spread": v_spread,
                "baseline_drift": b_drift,
                "variance_drift": v_drift,
                "drift_suspected": drift,
                "drift_status": "drift_cue" if drift else "within_owner_tolerance",
                "latest": {
                    "id": latest.get("id", ""),
                    "label": latest.get("label", ""),
                    "baseline": latest.get("baseline", 0.0),
                    "variance": latest.get("variance", 0.0),
                    "at": latest.get("at", ""),
                },
                "note": (
                    "Drift cue only, using your owner-set tolerance. A drift cue means "
                    "the calibration notes changed; it does not prove or disprove "
                    "detection accuracy. "
                    + _CALIBRATION_NOTE
                    + " Readings remain unverified and owner-entered."
                ),
            }
        )
        return base

    def report(
        self, study_id: Any, *, tolerance: Any = DEFAULT_DRIFT_TOLERANCE
    ) -> Dict[str, Any]:
        """Return an honest local report for one study."""
        study = self._find_study(study_id)
        summary = self.summary(study["id"])
        drift = self.calibration_drift(study["id"], tolerance=tolerance)
        count = len(study["calibrations"])
        return {
            "ok": True,
            "study_id": study["id"],
            "name": study["name"],
            "space": study.get("space", ""),
            "enabled": bool(study.get("enabled")),
            "consent": bool(study.get("consent")),
            "calibration_count": count,
            "calibration_ready": count >= MIN_CALIBRATION_RUNS,
            "drift": drift,
            "events": summary["events"],
            "unreviewed": summary["unreviewed"],
            "real": summary["real"],
            "false_alarm": summary["false_alarm"],
            "unsure": summary["unsure"],
            "decided": summary["decided"],
            "false_alarm_rate": summary["false_alarm_rate"],
            "false_alarm_note": _SUMMARY_NOTE,
            "medical_claims": False,
            "verified": False,
            "claim": "Research report only. Owner-entered notes; no radio or CSI access; no medical claims.",
            "note": _SUMMARY_NOTE + " " + _CALIBRATION_NOTE,
            "limits": LIMITS,
            "safety": _general_safety(),
        }

    # -- research notes ----------------------------------------------------
    def claims_check(self, text: Any) -> Dict[str, Any]:
        clean = _clean(text, MAX_TEXT)
        if not clean:
            raise WifiSenseError("give a short claim or note to check")
        matched = _found_terms(clean)
        medical = bool(matched)
        return {
            "ok": True,
            "text": clean,
            "medical_claim": medical,
            "matched_terms": matched,
            "allowed": not medical,
            "honest_note": MEDICAL_REFUSAL if medical else "No medical claim detected; this is a research note only.",
            "medical_refusal": MEDICAL_REFUSAL,
        }

    def research_note(self) -> Dict[str, Any]:
        return {
            "ok": True,
            "supported_hardware": False,
            "status": "research notebook only - no Wi-Fi radio or CSI access in OffGrid",
            "nist_note": (
                "NIST describes Wi-Fi sensing as an active research and standards "
                "area. IEEE 802.11bf defines a WLAN sensing procedure for uses "
                "such as presence detection, environment monitoring and remote "
                "wellness monitoring. That is research, not a diagnosis or a "
                "medical device, and OffGrid does not implement any of it."
            ),
            "no_medical_claims": True,
            "medical_refusal": MEDICAL_REFUSAL,
            "calibration_note": (
                _CALIBRATION_NOTE
                + " Calibration data here is owner-entered and is not a radio measurement."
            ),
            "false_alarm_note": _SUMMARY_NOTE,
            "privacy_note": PRIVACY_NOTE,
            "rf_note": (
                "Wi-Fi devices sold in the United States must meet FCC RF exposure "
                "guidelines. OffGrid does not change router radio power or firmware. "
                "Do not alter RF settings or add equipment against the manufacturer "
                "instructions or FCC rules."
            ),
            "limits": LIMITS,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def safety(self) -> Dict[str, Any]:
        return _general_safety()

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def status(self) -> Dict[str, Any]:
        studies = self.study_list()
        return {
            "ok": True,
            "studies": len(studies),
            "enabled_studies": len([item for item in studies if item["enabled"]]),
            "calibrations": sum(item["calibration_count"] for item in studies),
            "events": len(self._state["events"]),
            "feedback": len(self._state["feedback"]),
            "supported_hardware": False,
            "medical_claims": False,
            "limits": LIMITS,
        }


def format_study(study: Mapping[str, Any]) -> str:
    calibration = study.get("calibration_count", len(study.get("calibrations") or []))
    return "\n".join(
        [
            f"Study {study.get('id')}: {study.get('name')}",
            f"  Space: {study.get('space') or '(not set)'}",
            f"  Enabled: {'yes' if study.get('enabled') else 'no'}  Consent: {'yes' if study.get('consent') else 'no'}",
            f"  Calibration runs: {calibration} (owner-set minimum is {MIN_CALIBRATION_RUNS}; not proof of accuracy)",
            f"  Note: {study.get('note') or '(none)'}",
        ]
    )


def format_event(event: Mapping[str, Any]) -> str:
    return "\n".join(
        [
            f"Event {event.get('id')} (study {event.get('study_id')}): {event.get('kind')} {event.get('classification')}",
            f"  Observed: {event.get('observed')}  Threshold: {event.get('threshold')} (owner-entered units)",
            f"  At: {event.get('at')}  Outcome: {event.get('outcome')}",
            f"  Calibration ready: {'yes' if event.get('calibration_ready') else 'no'}  Verified: no",
            f"  Note: {event.get('note') or '(none)'}",
            f"  {event.get('claim') or _EVENT_CLAIM}",
        ]
    )


def format_summary(summary: Mapping[str, Any]) -> str:
    rate = summary.get("false_alarm_rate")
    rate_text = "not enough feedback" if rate is None else f"{rate * 100:.2f}%"
    lines = [
        f"Events: {summary.get('events', 0)}",
        f"  Unreviewed: {summary.get('unreviewed', 0)}",
        f"  Real: {summary.get('real', 0)}  False alarm: {summary.get('false_alarm', 0)}  Unsure: {summary.get('unsure', 0)}",
        f"  False-alarm rate (owner feedback only): {rate_text}",
        "  Medical claims: no  Verified: no",
        f"  {summary.get('note') or _SUMMARY_NOTE}",
    ]
    for row in summary.get("calibration") or []:
        lines.append(
            f"  Calibration {row.get('name')}: {row.get('calibration_count')} runs ({'owner minimum met' if row.get('calibration_ready') else 'not ready'})"
        )
    return "\n".join(lines)


def _safety_lines(block: Mapping[str, Any]) -> List[str]:
    text = format_safety_text(block)
    return text.split("\n") if text else []


def format_needs_review(data: Mapping[str, Any]) -> str:
    label = data.get("study_name") or "all studies"
    lines = [
        f"Wi-Fi sensing events needing owner feedback for {label}"
        + (f" ({data.get('study_id', '')})" if data.get("study_id") else "")
        + f": {data.get('unreviewed', 0)}"
    ]
    events = data.get("events") or []
    if not events:
        lines.append("No unreviewed events.")
    for row in events:
        lines.append(
            f"- {row.get('id', '')}: {row.get('kind', '')} {row.get('classification', '')} at "
            f"{row.get('at', '')} (observed {row.get('observed')}, threshold {row.get('threshold')})"
            + (f" note: {row.get('note')}" if row.get("note") else "")
        )
    lines.append(str(data.get("note", "")))
    lines.append("Verified: no  Medical claims: no  No Wi-Fi radio or CSI access.")
    lines.extend(_safety_lines(data.get("safety") or {}))
    return "\n".join(lines)


def format_drift(drift: Mapping[str, Any]) -> str:
    lines = [
        f"Calibration drift check for {drift.get('study_name', '')} ({drift.get('study_id', '')}): "
        f"{drift.get('drift_status', '')}",
        f"  Runs: {drift.get('runs', 0)}; owner-set tolerance: {drift.get('tolerance', 0)}",
    ]
    if drift.get("sufficient"):
        lines.append(
            f"  Baseline spread: {drift.get('baseline_spread')} (min {drift.get('baseline_min')}, max {drift.get('baseline_max')})"
        )
        lines.append(
            f"  Variance spread: {drift.get('variance_spread')} (min {drift.get('variance_min')}, max {drift.get('variance_max')})"
        )
        if drift.get("drift_suspected"):
            lines.append("  Drift cue: calibration notes changed beyond your tolerance. Readings stay unverified.")
    lines.append(f"  Verified: no  Medical claims: no  {drift.get('note', '')}")
    lines.extend(_safety_lines(drift.get("safety") or {}))
    return "\n".join(lines)


def format_report(data: Mapping[str, Any]) -> str:
    drift = data.get("drift") if isinstance(data.get("drift"), Mapping) else {}
    rate = data.get("false_alarm_rate")
    rate_text = "not enough feedback" if rate is None else f"{rate * 100:.2f}%"
    lines = [
        f"Wi-Fi sensing research report: {data.get('name', '')} [{data.get('study_id', '')}]"
        + (f" space={data.get('space', '')}" if data.get("space") else ""),
        f"  Enabled: {'yes' if data.get('enabled') else 'no'}  Consent: {'yes' if data.get('consent') else 'no'}",
        f"  Calibration: {data.get('calibration_count', 0)} runs; owner minimum met: "
        f"{'yes' if data.get('calibration_ready') else 'no'}",
        f"  Drift cue: {drift.get('drift_status', 'not_enough_runs')} "
        f"(baseline spread {drift.get('baseline_spread')}, variance spread {drift.get('variance_spread')}, "
        f"owner tolerance {drift.get('tolerance')})",
        f"  Events: {data.get('events', 0)}; unreviewed: {data.get('unreviewed', 0)}; real: {data.get('real', 0)}; "
        f"false alarm: {data.get('false_alarm', 0)}; unsure: {data.get('unsure', 0)}",
        f"  False-alarm rate (owner feedback only): {rate_text}",
        "  Verified: no  Medical claims: no  No Wi-Fi radio or CSI access.",
        f"  {data.get('note', '')}",
    ]
    lines.extend(_safety_lines(data.get("safety") or {}))
    return "\n".join(lines)


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def _fail(message: str, as_json: bool) -> None:
    if as_json:
        _print_json({"ok": False, "error": message})
    else:
        print(message)


def _print_safety(block: Mapping[str, Any]) -> None:
    print(block["why"])
    print("Recognize: " + block["recognize"])
    print("Safe procedure: " + block["safe_procedure"])
    print("Stop and get help: " + block["stop_and_get_help"])
    for row in block["sources"]:
        print(f"- {row['publisher']}: {row['title']} ({row['url']})")


def _study_and_label(args: argparse.Namespace, value: str) -> Tuple[str, str]:
    study_ref = str(getattr(args, "study", "") or "").strip()
    label = str(getattr(args, "label", "") or "").strip()
    if study_ref:
        return study_ref, label or value
    if label:
        return value, label
    parts = value.split(None, 1)
    if len(parts) == 2:
        return parts[0], parts[1]
    return value, label


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="offgrid wifi-sensing",
        description="Local Wi-Fi sensing research notebook with calibration and false-alarm honesty.",
    )
    parser.add_argument("action", nargs="?", choices=_ACTIONS, default="status", help="action to run (default: status)")
    parser.add_argument("value", nargs="?", default="", help="study or event id, name, label or claim text")
    parser.add_argument("--study", default="", help="study id or name")
    parser.add_argument("--name", default="", help="study name")
    parser.add_argument("--space", default="", help="space being studied, for example living room")
    parser.add_argument("--consent", action="store_true", help="explicit consent recorded for people in the space")
    parser.add_argument("--label", default="", help="calibration run label")
    parser.add_argument("--baseline", type=float, default=0.0, help="owner-entered baseline value (unitless)")
    parser.add_argument("--variance", type=float, default=0.0, help="owner-entered variance value (unitless)")
    parser.add_argument("--samples", type=int, default=1, help="number of samples noted for the calibration run")
    parser.add_argument("--kind", default="motion", help="event kind: motion, presence or unknown")
    parser.add_argument("--observed", type=float, default=0.0, help="owner-entered observed value (unitless)")
    parser.add_argument("--threshold", type=float, default=0.0, help="owner-entered threshold value (unitless)")
    parser.add_argument("--classification", default="detected", help="event classification: detected or not_detected")
    parser.add_argument("--event", default="", help="event id")
    parser.add_argument("--outcome", default="unsure", help="feedback outcome: real, false_alarm or unsure")
    parser.add_argument("--tolerance", type=float, default=DEFAULT_DRIFT_TOLERANCE, help="owner-set drift tolerance (default 0.25)")
    parser.add_argument("--text", default="", help="claim or note text to check")
    parser.add_argument("--reason", default="", help="reason for disabling a study")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")
    return parser


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Attach the round-ten wifi-sensing arguments to an existing subparser."""
    parser.add_argument("action", nargs="?", choices=_ACTIONS, default="status", help="action to run (default: status)")
    parser.add_argument("value", nargs="?", default="", help="study or event id, name, label or claim text")
    parser.add_argument("--study", default="", help="study id or name")
    parser.add_argument("--name", default="", help="study name")
    parser.add_argument("--space", default="", help="space being studied, for example living room")
    parser.add_argument("--consent", action="store_true", help="explicit consent recorded for people in the space")
    parser.add_argument("--label", default="", help="calibration run label")
    parser.add_argument("--baseline", type=float, default=0.0, help="owner-entered baseline value (unitless)")
    parser.add_argument("--variance", type=float, default=0.0, help="owner-entered variance value (unitless)")
    parser.add_argument("--samples", type=int, default=1, help="number of samples noted for the calibration run")
    parser.add_argument("--kind", default="motion", help="event kind: motion, presence or unknown")
    parser.add_argument("--observed", type=float, default=0.0, help="owner-entered observed value (unitless)")
    parser.add_argument("--threshold", type=float, default=0.0, help="owner-entered threshold value (unitless)")
    parser.add_argument("--classification", default="detected", help="event classification: detected or not_detected")
    parser.add_argument("--event", default="", help="event id")
    parser.add_argument("--outcome", default="unsure", help="feedback outcome: real, false_alarm or unsure")
    parser.add_argument("--tolerance", type=float, default=DEFAULT_DRIFT_TOLERANCE, help="owner-set drift tolerance (default 0.25)")
    parser.add_argument("--text", default="", help="claim or note text to check")
    parser.add_argument("--reason", default="", help="reason for disabling a study")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    action = getattr(args, "action", "status") or "status"
    as_json = bool(getattr(args, "json", False))
    value = str(getattr(args, "value", "") or "").strip()
    note = str(getattr(args, "note", "") or "")
    lab = WifiSenseLab(workspace)
    try:
        if action == "study-enable":
            name = str(getattr(args, "name", "") or "").strip() or value
            result = lab.study_enable(
                name,
                space=getattr(args, "space", ""),
                consent=bool(getattr(args, "consent", False)),
                note=note,
            )
            if as_json:
                _print_json({"ok": True, **result, **result["study"]})
            else:
                print(result["message"])
                print(format_study(result["study"]))
            return 0
        if action == "study-disable":
            ref = str(getattr(args, "study", "") or "").strip() or value
            result = lab.study_disable(ref, reason=getattr(args, "reason", ""))
            if as_json:
                _print_json({"ok": True, **result, **result["study"]})
            else:
                print(result["message"])
                print(format_study(result["study"]))
            return 0
        if action == "study-reconsent":
            ref = str(getattr(args, "study", "") or "").strip() or value
            result = lab.study_reconsent(ref, consent=bool(getattr(args, "consent", False)))
            if as_json:
                _print_json({"ok": True, **result, **result["study"]})
            else:
                print(result["message"])
                print(format_study(result["study"]))
            return 0
        if action == "study-list":
            rows = lab.study_list()
            if as_json:
                _print_json({"ok": True, "studies": rows})
            else:
                if not rows:
                    print("No Wi-Fi sensing studies yet. Run: offgrid wifi-sensing study-enable NAME --consent")
                for row in rows:
                    print(format_study(row))
                    print("")
            return 0
        if action == "study-show":
            ref = str(getattr(args, "study", "") or "").strip() or value
            study = lab.study_show(ref)
            if as_json:
                _print_json({"ok": True, "study": study, **study})
            else:
                print(format_study(study))
            return 0
        if action == "calibrate":
            study_ref, label = _study_and_label(args, value)
            result = lab.calibrate(
                study_ref,
                label,
                baseline=getattr(args, "baseline", 0.0),
                variance=getattr(args, "variance", 0.0),
                samples=getattr(args, "samples", 1),
                note=note,
            )
            if as_json:
                _print_json({"ok": True, **result})
            else:
                cal = result["calibration"]
                print(
                    f"Calibration {cal['id']} logged for {result['study_id']}: {cal['label']} "
                    f"baseline={cal['baseline']} variance={cal['variance']} samples={cal['samples']}"
                )
                print(
                    f"Runs: {result['calibration_count']}  Ready: {'yes' if result['calibration_ready'] else 'no'}"
                )
                print(result["ready_note"])
                print(result["note"])
            return 0
        if action == "calibration-status":
            ref = str(getattr(args, "study", "") or "").strip() or value
            data = lab.calibration_status(ref)
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(f"Study {data['study_name']} ({data['study_id']}): {data['calibration_count']} calibration runs")
                print(f"Ready: {'yes' if data['calibration_ready'] else 'no'}. {data['note']}")
                for label, count in sorted(data["labels"].items()):
                    print(f"- {label}: {count}")
            return 0
        if action == "event-log":
            ref = str(getattr(args, "study", "") or "").strip() or value
            result = lab.log_event(
                ref,
                kind=getattr(args, "kind", "motion"),
                observed=getattr(args, "observed", 0.0),
                threshold=getattr(args, "threshold", 0.0),
                classification=getattr(args, "classification", "detected"),
                note=note,
            )
            if as_json:
                _print_json({"ok": True, **result})
            else:
                print(format_event(result["event"]))
                print(result["message"])
                if result["alert"]:
                    print("Unverified detection notice (no automatic alert was sent):")
                    _print_safety(result["alert"])
            return 0
        if action == "event-list":
            ref = str(getattr(args, "study", "") or "").strip() or (value or None)
            rows = lab.list_events(ref)
            if as_json:
                _print_json({"ok": True, "events": rows, "note": _EVENT_MESSAGE})
            else:
                if not rows:
                    print("No Wi-Fi sensing events logged.")
                for row in rows:
                    print(format_event(row))
                    print("")
            return 0
        if action == "event-show":
            ref = str(getattr(args, "event", "") or "").strip() or value
            event = lab.show_event(ref)
            if as_json:
                _print_json({"ok": True, "event": event, **event})
            else:
                print(format_event(event))
            return 0
        if action == "feedback":
            ref = str(getattr(args, "event", "") or "").strip() or value
            result = lab.feedback(ref, getattr(args, "outcome", "unsure"), note=note)
            if as_json:
                _print_json({"ok": True, **result})
            else:
                print(format_event(result["event"]))
                print(format_summary(result["summary"]))
            return 0
        if action == "summary":
            ref = str(getattr(args, "study", "") or "").strip() or (value or None)
            data = lab.summary(ref)
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(format_summary(data))
            return 0
        if action == "needs-review":
            ref = str(getattr(args, "study", "") or "").strip() or (value or None)
            data = lab.needs_review(ref)
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(format_needs_review(data))
            return 0
        if action == "drift-check":
            ref = str(getattr(args, "study", "") or "").strip() or value
            data = lab.calibration_drift(ref, tolerance=getattr(args, "tolerance", DEFAULT_DRIFT_TOLERANCE))
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(format_drift(data))
            return 0
        if action == "report":
            ref = str(getattr(args, "study", "") or "").strip() or value
            data = lab.report(ref, tolerance=getattr(args, "tolerance", DEFAULT_DRIFT_TOLERANCE))
            if as_json:
                _print_json(data)
            else:
                print(format_report(data))
            return 0
        if action == "claims-check":
            text = str(getattr(args, "text", "") or "").strip() or value
            data = lab.claims_check(text)
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(data["honest_note"])
                if data["matched_terms"]:
                    print("Matched terms: " + ", ".join(data["matched_terms"]))
            return 0
        if action == "research-note":
            data = lab.research_note()
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(data["status"])
                print(data["nist_note"])
                print(data["medical_refusal"])
                print(data["calibration_note"])
                print(data["privacy_note"])
                print("Safety:")
                _print_safety(data["safety"])
            return 0
        if action == "status":
            data = lab.status()
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(
                    f"Wi-Fi sensing research notebook: {data['studies']} studies "
                    f"({data['enabled_studies']} enabled), {data['calibrations']} calibrations, "
                    f"{data['events']} events, {data['feedback']} feedback entries."
                )
                print("No radio or CSI access. No medical claims.")
                print(data["limits"])
            return 0
        if action == "safety":
            block = lab.safety()
            if as_json:
                _print_json({"ok": True, "safety": block, "medical_refusal": MEDICAL_REFUSAL})
            else:
                _print_safety(block)
            return 0
        if action == "sources":
            rows = lab.sources()
            if as_json:
                _print_json({"ok": True, "sources": rows, "limits": LIMITS, "medical_refusal": MEDICAL_REFUSAL})
            else:
                print(LIMITS)
                for row in rows:
                    print(f"- {row['publisher']}: {row['title']} ({row['url']})")
            return 0
        raise WifiSenseError(f"unknown action {action!r}")
    except WifiSenseRefused as exc:
        block = exc.safety or lab.safety()
        if as_json:
            payload = {
                "ok": False,
                "refused": True,
                "error": str(exc),
                "safety": block,
                "medical_claims": False,
            }
            if "medical" in str(exc).lower() or block.get("why") == _medical_refusal_safety()["why"]:
                payload["medical_refusal"] = MEDICAL_REFUSAL
            _print_json(payload)
        else:
            print(str(exc))
            _print_safety(block)
        return 1
    except (WifiSenseError, OSError) as exc:
        _fail(f"Wi-Fi sensing could not finish: {exc}", as_json)
        return 2


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return handle_cli(args)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
