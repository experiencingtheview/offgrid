"""Guardian Overwatch MVP: consent-based check-ins and inactivity watch.

Overwatch records local beacons, owner-entered last-known place labels,
trusted-contact plans and inactivity checks.  It sends no messages, makes no
automatic calls, uses no GPS and controls no drones.  Drone notes state the
current FAA legal limits for a later phase only.
"""

from __future__ import annotations

import argparse
import json
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from .field_log import FieldLogError, record as log_record
from .field_sources import format_safety_text, source_records
from .private_state import (
    iso_stamp,
    parse_iso_stamp,
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILE = "overwatch.json"
SCHEMA_VERSION = 1
MAX_PEOPLE = 50
MAX_NAME = 80
MAX_TEXT = 500
MAX_NOTE = 500
MAX_HISTORY = 500
MIN_INTERVAL = 5
MAX_INTERVAL = 1440
MIN_GRACE = 0
MAX_GRACE = 240

SAFETY_SOURCES = (
    "ready-plan",
    "cdc-older-adult-falls",
    "medlineplus-first-aid",
    "poisonhelp",
    "nws-flood",
    "nws-heat",
    "nws-cold",
)

DRONE_SOURCES = (
    "faa-recreational-flyers",
    "faa-drones",
    "fcc-rf-safety",
)

LIMITS = (
    "OffGrid is not a medical alert device, fall detector or GPS tracker. It "
    "records owner check-ins and owner-entered place labels. It never calls or "
    "messages anyone. A real person must check on the contact and call local "
    "emergency services when there is danger. A missed beacon does not prove "
    "an emergency. OffGrid does not control drones in this MVP and no drone "
    "hardware is integrated."
)

PRIVACY_NOTE = (
    "Names, beacon times, place labels and notes stay local and unencrypted "
    "on this machine. There is no cloud and no live tracking. Share only with "
    "explicit consent."
)

DRONE_NOTE = (
    "OffGrid does not control drones in this MVP and no drone hardware is "
    "integrated. Drone flight is a later, legally gated phase. A person flying "
    "a drone must follow FAA rules and local privacy laws, and must never fly "
    "over people, interfere with emergency aircraft, or rely on OffGrid to "
    "dispatch or pilot a drone."
)


class OverwatchError(ValueError):
    """An Overwatch action could not be finished."""


class OverwatchRefused(OverwatchError):
    """An action was refused for consent, safety or legal reasons."""

    def __init__(self, message: str, *, safety: Optional[Mapping[str, Any]] = None) -> None:
        super().__init__(message)
        self.safety = dict(safety) if isinstance(safety, Mapping) else {}


def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())[:limit]


def _require_text(value: Any, label: str, limit: int) -> str:
    text = _clean(value, limit)
    if not text:
        raise OverwatchError(f"{label} cannot be empty")
    return text


def _whole(value: Any, label: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool):
        raise OverwatchError(f"{label} must be a whole number")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise OverwatchError(f"{label} must be a whole number") from None
    if number != value and str(number) != str(value):
        raise OverwatchError(f"{label} must be a whole number")
    if number < minimum or number > maximum:
        raise OverwatchError(f"{label} must be between {minimum} and {maximum}")
    return number


def _state_path(root: Path) -> Path:
    return root / STATE_DIRECTORY / STATE_FILE


def _empty_state() -> Dict[str, Any]:
    return {"version": SCHEMA_VERSION, "people": []}


def _load_state(root: Path) -> Dict[str, Any]:
    raw = read_private_json(root, _state_path(root))
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    people = raw.get("people") if isinstance(raw.get("people"), list) else []
    rows: List[Dict[str, Any]] = []
    for person in people:
        if not isinstance(person, Mapping):
            continue
        row = dict(person)
        for key, default in (("interval_minutes", 60), ("grace_minutes", 15)):
            raw_value = row.get(key)
            if raw_value is None:
                raw_value = default
            try:
                row[key] = int(raw_value)
            except (TypeError, ValueError):
                row[key] = default
        if not isinstance(row.get("history"), list):
            row["history"] = []
        rows.append(row)
    state["people"] = rows[:MAX_PEOPLE]
    return state


def _save_state(root: Path, state: Mapping[str, Any]) -> None:
    path = _state_path(root)
    if not safe_state_path(root, path):
        raise OverwatchError("the overwatch state path is not safe to write")
    write_private_json(
        root,
        path,
        state,
        error_cls=OverwatchError,
        invalid_message="the overwatch state path is not safe to write",
        failure_prefix="the overwatch state could not be saved",
    )


def _stamp_or_clock(value: Any, clock: Optional[Callable[[], float]], label: str) -> str:
    text = _clean(value, 60)
    if not text:
        return utc_stamp(clock)
    parsed = parse_iso_stamp(text)
    if parsed is None:
        raise OverwatchError(f"{label} must be an ISO date and time")
    return iso_stamp(parsed)


def _safety(
    *,
    why: str,
    recognize: str,
    safe_procedure: str,
    stop_and_get_help: str,
    source_ids: Sequence[str] = SAFETY_SOURCES,
) -> Dict[str, Any]:
    return {
        "why": why,
        "recognize": recognize,
        "safe_procedure": safe_procedure,
        "stop_and_get_help": stop_and_get_help,
        "sources": source_records(source_ids),
    }


def _consent_safety() -> Dict[str, Any]:
    return _safety(
        why=(
            "Check-in monitoring can reveal when a person is home or away and "
            "when their routine changes. Monitoring without explicit consent "
            "takes away control over private information."
        ),
        recognize=(
            "The person did not clearly agree, consent was withdrawn, or a "
            "profile was turned off or revoked."
        ),
        safe_procedure=(
            "Ask the person for clear consent before adding a check-in "
            "profile. Explain what is stored, keep the device private, and "
            "stop monitoring when consent is withdrawn. Never use Overwatch to "
            "covertly watch another person."
        ),
        stop_and_get_help=(
            "If someone is in immediate danger, call local emergency services. "
            "Do not use this tool to track a person without consent."
        ),
    )


def _drone_safety() -> Dict[str, Any]:
    return _safety(
        why=(
            "OffGrid does not control drones in this MVP. Flying a drone "
            "without following FAA rules can hurt people, interfere with "
            "aircraft or emergency response, and lead to enforcement action."
        ),
        recognize=(
            "A request to launch, pilot, dispatch or follow a person with a "
            "drone, or to use a drone instead of calling emergency services."
        ),
        safe_procedure=(
            "Use a drone only by hand under current FAA rules: register drones "
            "weighing 250 grams (0.55 pounds) or more, take TRUST and carry "
            "proof, keep within visual line of sight or a co-located observer, "
            "give way to aircraft, get FAA authorization in controlled "
            "airspace, stay at or below 400 feet in Class G, broadcast Remote "
            "ID when required, never endanger people or the airspace, follow "
            "Part 107 for work flights, get a waiver for more than one drone at "
            "once, and check local privacy laws. Call local emergency services "
            "for an emergency; do not rely on a drone."
        ),
        stop_and_get_help=(
            "For a crash, injury, fire or any emergency call local emergency "
            "services. Never fly near emergency aircraft or over people. Stop "
            "any unsafe flight."
        ),
        source_ids=DRONE_SOURCES,
    )


def _safety_text(block: Mapping[str, Any]) -> str:
    return format_safety_text(block)


class Overwatch:
    """Local consent-based beacon and inactivity records."""

    def __init__(self, root: Any, *, clock: Optional[Callable[[], float]] = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return utc_stamp(self.clock)

    def _now_seconds(self) -> float:
        try:
            value = float(self.clock()) if callable(self.clock) else None
        except Exception:  # noqa: BLE001 - clock failures use wall time
            value = None
        if value is None or value != value:
            parsed = parse_iso_stamp(self._now())
            return parsed if parsed is not None else 0.0
        return value

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        try:
            log_record(self.root, category, "overwatch", title, detail, meta=meta or None, clock=self.clock)
        except FieldLogError:
            pass

    def _load(self) -> Dict[str, Any]:
        return _load_state(self.root)

    def _save(self, state: Mapping[str, Any]) -> None:
        _save_state(self.root, state)

    def _find(self, state: Mapping[str, Any], person_ref: Any) -> Dict[str, Any]:
        ident = _clean(person_ref, 64)
        if ident:
            for person in state["people"]:
                if person.get("id") == ident:
                    return person
            lowered = ident.casefold()
            matches = [
                person
                for person in state["people"]
                if str(person.get("name", "")).casefold() == lowered
            ]
            if len(matches) == 1:
                return matches[0]
            if len(matches) > 1:
                raise OverwatchError(
                    "more than one person has that name; use the person id from person-list"
                )
        raise OverwatchError("no Overwatch person matches that id or name")

    def _active(self, state: Mapping[str, Any], person_ref: Any) -> Dict[str, Any]:
        person = self._find(state, person_ref)
        if not person.get("active") or not person.get("consent"):
            raise OverwatchRefused(
                "This person profile is turned off or consent was withdrawn. "
                "Add consent again before recording beacons.",
                safety=_consent_safety(),
            )
        return person

    # -- people -----------------------------------------------------------
    def person_add(
        self,
        name: Any,
        *,
        consent: bool = False,
        interval_minutes: Any = 60,
        grace_minutes: Any = 15,
        contact_label: Any = "",
        last_known: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        clean_name = _require_text(name, "person name", MAX_NAME)
        if consent is not True:
            raise OverwatchRefused(
                "Explicit consent is required before adding a check-in profile. "
                "Add --consent only when the person agrees.",
                safety=_consent_safety(),
            )
        interval = _whole(interval_minutes, "interval minutes", MIN_INTERVAL, MAX_INTERVAL)
        grace = _whole(grace_minutes, "grace minutes", MIN_GRACE, MAX_GRACE)
        state = self._load()
        if len(state["people"]) >= MAX_PEOPLE:
            raise OverwatchError("too many Overwatch profiles are saved")
        now = self._now()
        person = {
            "id": uuid.uuid4().hex[:10],
            "name": clean_name,
            "consent": True,
            "active": True,
            "interval_minutes": interval,
            "grace_minutes": grace,
            "contact_label": _clean(contact_label, MAX_NAME),
            "meeting_place": "",
            "contact_note": "",
            "last_known": _clean(last_known, MAX_TEXT),
            "last_known_at": now if _clean(last_known, MAX_TEXT) else "",
            "last_beacon_at": "",
            "created_at": now,
            "note": _clean(note, MAX_NOTE),
            "history": [],
        }
        state["people"].append(person)
        self._save(state)
        self._log("action", "Overwatch person added with consent", f"{clean_name} ({interval} min check-in).", person_id=person["id"])
        return {
            "ok": True,
            "person": dict(person),
            "safety": self.safety(),
            "messages_sent": 0,
            "message": "Consent-based check-in profile saved locally. OffGrid will not contact anyone.",
        }

    def person_list(self) -> List[Dict[str, Any]]:
        state = self._load()
        return [dict(row) for row in state["people"]]

    def person_show(self, person_id: Any) -> Dict[str, Any]:
        return dict(self._find(self._load(), person_id))

    def person_revoke(self, person_id: Any, *, reason: Any = "") -> Dict[str, Any]:
        state = self._load()
        person = self._find(state, person_id)
        person["consent"] = False
        person["active"] = False
        text = _clean(reason, MAX_NOTE)
        if text:
            person["note"] = text
        self._save(state)
        self._log(
            "decision",
            "Overwatch consent revoked",
            f"{person.get('name', '')}: monitoring stopped. {text}".strip(),
            person_id=person["id"],
        )
        return {
            "ok": True,
            "person": dict(person),
            "message": "Consent withdrawn. Monitoring stopped and records are kept. No messages were sent.",
            "messages_sent": 0,
        }

    def person_reconsent(self, person_id: Any, *, consent: bool = False) -> Dict[str, Any]:
        state = self._load()
        person = self._find(state, person_id)
        if consent is not True:
            raise OverwatchRefused(
                "The person must give explicit consent again before monitoring restarts.",
                safety=_consent_safety(),
            )
        person["consent"] = True
        person["active"] = True
        self._save(state)
        self._log("action", "Overwatch consent restored", f"{person.get('name', '')} consented again.", person_id=person["id"])
        return {"ok": True, "person": dict(person), "message": "Consent recorded again. Monitoring is active."}

    # -- beacons and last-known ------------------------------------------
    def beacon(
        self,
        person_id: Any,
        *,
        at: Any = None,
        location: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        person = self._active(state, person_id)
        stamp = _stamp_or_clock(at, self.clock, "beacon time")
        place = _clean(location, MAX_TEXT)
        person["last_beacon_at"] = stamp
        if place:
            person["last_known"] = place
            person["last_known_at"] = stamp
        history = list(person.get("history") or [])
        history.append({"at": stamp, "location": place, "note": _clean(note, MAX_NOTE)})
        person["history"] = history[-MAX_HISTORY:]
        self._save(state)
        self._log("action", "Overwatch beacon recorded", f"{person.get('name', '')} checked in.", person_id=person["id"])
        return {
            "ok": True,
            "person_id": person["id"],
            "last_beacon_at": person["last_beacon_at"],
            "last_known": person["last_known"],
            "last_known_at": person["last_known_at"],
            "message": "Beacon recorded locally. No one was contacted.",
            "messages_sent": 0,
        }

    def last_known(self, person_id: Any) -> Dict[str, Any]:
        person = self._find(self._load(), person_id)
        age: Optional[float] = None
        if person.get("last_known_at"):
            stamp = parse_iso_stamp(person.get("last_known_at"))
            if stamp is not None:
                age = round(max(0.0, (self._now_seconds() - stamp) / 60.0), 1)
        return {
            "person_id": person["id"],
            "name": person["name"],
            "last_known": person.get("last_known", ""),
            "last_known_at": person.get("last_known_at", ""),
            "last_beacon_at": person.get("last_beacon_at", ""),
            "age_minutes": age,
            "has_location": bool(person.get("last_known")),
            "note": "Owner-entered label only. OffGrid does not use GPS or live tracking.",
        }

    def beacon_history(self, person_ref: Any) -> Dict[str, Any]:
        """List owner-entered beacons for one person with check-in gaps."""
        person = self._find(self._load(), person_ref)
        interval = int(person.get("interval_minutes") or 60)
        grace = int(person.get("grace_minutes") or 0)
        rows: List[Dict[str, Any]] = []
        previous: Optional[float] = None
        items = [row for row in (person.get("history") or []) if isinstance(row, Mapping)]
        ordered: List[Tuple[bool, float, int, Mapping[str, Any], Optional[float]]] = []
        for order, item in enumerate(items):
            seconds = parse_iso_stamp(str(item.get("at") or ""))
            ordered.append((seconds is None, seconds or 0.0, order, item, seconds))
        ordered.sort(key=lambda entry: (entry[0], entry[1], entry[2]))
        for index, (_, _, _, item, seconds) in enumerate(ordered, 1):
            at = str(item.get("at") or "")
            gap: Optional[float] = None
            if previous is not None and seconds is not None:
                gap = round(max(0.0, (seconds - previous) / 60.0), 1)
            rows.append(
                {
                    "number": index,
                    "at": at,
                    "location": item.get("location", ""),
                    "note": item.get("note", ""),
                    "gap_minutes": gap,
                    "late_gap": bool(gap is not None and gap > interval + grace),
                }
            )
            if seconds is not None:
                previous = seconds
        return {
            "ok": True,
            "person_id": person["id"],
            "name": person["name"],
            "active": bool(person.get("active") and person.get("consent")),
            "interval_minutes": interval,
            "grace_minutes": grace,
            "beacons": rows,
            "count": len(rows),
            "late_gaps": sum(1 for row in rows if row["late_gap"]),
            "messages_sent": 0,
            "note": (
                "Owner-entered beacon history, sorted by time stamp. OffGrid "
                "uses no GPS, sends no messages and a gap is not proof of danger."
            ),
            "safety": self.safety(),
        }

    # -- contacts ---------------------------------------------------------
    def contact_set(
        self,
        person_id: Any,
        *,
        contact_label: Any = "",
        meeting_place: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        person = self._find(state, person_id)
        person["contact_label"] = _clean(contact_label, MAX_NAME)
        person["meeting_place"] = _clean(meeting_place, MAX_TEXT)
        person["contact_note"] = _clean(note, MAX_NOTE)
        self._save(state)
        self._log("action", "Overwatch contact plan updated", f"{person.get('name', '')}: contact plan recorded.", person_id=person["id"])
        return {
            "ok": True,
            "person_id": person["id"],
            "contact_label": person["contact_label"],
            "meeting_place": person["meeting_place"],
            "note": person["contact_note"],
            "message": "Trusted contact plan saved locally. OffGrid did not contact anyone.",
            "messages_sent": 0,
        }

    def contact_plan(self, person_id: Any) -> Dict[str, Any]:
        person = self._find(self._load(), person_id)
        steps = [
            "Agree the check-in interval and grace window with the person in advance.",
            "When a beacon is late, try to reach the person by local means such as a knock, call or neighbor.",
            f"Call the trusted contact: {person.get('contact_label') or 'not set'}.",
            f"Use the agreed meeting place: {person.get('meeting_place') or 'not set'}.",
            "Call local emergency services if the person may be in danger. Do not enter unsafe areas or floodwater.",
            "Do not rely on automatic alerts. OffGrid sends no messages and makes no calls.",
        ]
        return {
            "person_id": person["id"],
            "name": person["name"],
            "contact_label": person.get("contact_label", ""),
            "meeting_place": person.get("meeting_place", ""),
            "steps": steps,
            "messages_sent": 0,
            "note": "A real person must check on the contact. OffGrid never contacts anyone.",
            "safety": self.safety(),
        }

    # -- inactivity check -------------------------------------------------
    def _check_safety(self, person: Mapping[str, Any], status: str) -> Dict[str, Any]:
        overdue = status == "overdue"
        name = person.get("name", "the person")
        return _safety(
            why=(
                f"A missed check-in for {name} can be an early sign that the person "
                "needs help, but it does not prove an emergency. Falls, sudden "
                "illness, cold, heat or an unsafe route can make a person unable "
                "to check in."
            ),
            recognize=(
                f"No beacon was recorded within the agreed {person.get('interval_minutes')} "
                f"minute interval and {person.get('grace_minutes')} minute grace window."
            ),
            safe_procedure=(
                "Try to check on the person safely by local means. Call the trusted "
                "contact. If the person may be in danger, call local emergency "
                "services. Do not enter unsafe areas, drive or walk into floodwater, "
                "or put yourself at risk. OffGrid sent no automatic message; a "
                "person must make the contact."
            ),
            stop_and_get_help=(
                "Call local emergency services if the person may be hurt, missing "
                "or in danger. Do not wait for another beacon. For suspected "
                "poisoning call Poison Help."
                if not overdue
                else "Call local emergency services now if the person may be in "
                "danger. Do not wait for another beacon and do not put yourself at "
                "risk. For suspected poisoning call Poison Help."
            ),
        )

    def check(self, *, now: Any = None) -> Dict[str, Any]:
        state = self._load()
        now_stamp = _stamp_or_clock(now, self.clock, "check time")
        now_seconds = parse_iso_stamp(now_stamp)
        if now_seconds is None:
            raise OverwatchError("check time could not be read")
        people_rows: List[Dict[str, Any]] = []
        alerts: List[Dict[str, Any]] = []
        checked = 0
        for person in state["people"]:
            if not person.get("active") or not person.get("consent"):
                continue
            checked += 1
            computed = self._status_for_person(person, now_seconds, now_stamp)
            status = computed["status"]
            people_rows.append(
                {
                    "person_id": person["id"],
                    "name": person["name"],
                    "status": status,
                    "elapsed_minutes": computed["elapsed_minutes"],
                    "interval_minutes": computed["interval_minutes"],
                    "grace_minutes": computed["grace_minutes"],
                    "last_beacon_at": person.get("last_beacon_at", ""),
                    "last_known": person.get("last_known", ""),
                    "last_known_at": person.get("last_known_at", ""),
                }
            )
            if status in ("inactivity_watch", "overdue"):
                block = self._check_safety(person, status)
                alerts.append(self._alert_row(person, status, block))
        if alerts:
            self._log(
                "alert",
                "Overwatch missed check-in",
                "; ".join(f"{row['name']}: {row['status']}" for row in people_rows if row["status"] in ("inactivity_watch", "overdue")),
                alerts=len(alerts),
            )
        return {
            "now": now_stamp,
            "checked": checked,
            "alerts": alerts,
            "people": people_rows,
            "messages_sent": 0,
            "note": (
                "Check-in status is local only. OffGrid contacted no one. "
                "A real person must check on the contact and call emergency "
                "services if there is danger."
            ),
            "safety": self.safety(),
        }

    @staticmethod
    def _alert_row(
        person: Mapping[str, Any], status: str, block: Mapping[str, Any]
    ) -> Dict[str, Any]:
        return {
            "person_id": person["id"],
            "type": f"check_in_{status}",
            "level": "critical" if status == "overdue" else "warning",
            "status": status,
            "name": person["name"],
            "why": block["why"],
            "recognize": block["recognize"],
            "safe_procedure": block["safe_procedure"],
            "stop_and_get_help": block["stop_and_get_help"],
            "sources": block["sources"],
        }

    def _status_for_person(
        self, person: Mapping[str, Any], now_seconds: float, now_stamp: str
    ) -> Dict[str, Any]:
        has_beacon = bool(person.get("last_beacon_at"))
        base_text = person.get("last_beacon_at") or person.get("created_at") or now_stamp
        base_seconds = parse_iso_stamp(base_text)
        if base_seconds is None:
            base_seconds = now_seconds
        elapsed = round(max(0.0, (now_seconds - base_seconds) / 60.0), 1)
        interval = int(person.get("interval_minutes") or 60)
        grace = int(person.get("grace_minutes") or 0)
        if elapsed > interval + grace:
            status = "overdue"
        elif elapsed > interval:
            status = "inactivity_watch"
        elif has_beacon:
            status = "ok"
        else:
            status = "no_beacon"
        return {
            "status": status,
            "elapsed_minutes": elapsed,
            "interval_minutes": interval,
            "grace_minutes": grace,
        }

    def review(self, person_ref: Any = "") -> Dict[str, Any]:
        """Review each check-in plan for missing steps and late check-ins."""
        state = self._load()
        now_stamp = _stamp_or_clock("", self.clock, "review time")
        now_seconds = parse_iso_stamp(now_stamp)
        if now_seconds is None:
            raise OverwatchError("review time could not be read")
        if _clean(person_ref, 64):
            people = [self._find(state, person_ref)]
        else:
            people = list(state["people"])
        rows: List[Dict[str, Any]] = []
        alerts: List[Dict[str, Any]] = []
        for person in people:
            active = bool(person.get("active") and person.get("consent"))
            computed = self._status_for_person(person, now_seconds, now_stamp)
            status = computed["status"] if active else "stopped"
            gaps: List[str] = []
            if not active:
                gaps.append("consent_revoked")
            else:
                if not _clean(person.get("contact_label"), MAX_NAME):
                    gaps.append("contact_missing")
                if not _clean(person.get("meeting_place"), MAX_TEXT):
                    gaps.append("meeting_place_missing")
                if not _clean(person.get("last_known"), MAX_TEXT):
                    gaps.append("last_known_missing")
                if not person.get("last_beacon_at"):
                    gaps.append("no_beacon_yet")
                if status in ("inactivity_watch", "overdue"):
                    gaps.append("check_in_late")
            row = {
                "person_id": person["id"],
                "name": person["name"],
                "active": active,
                "consent": bool(person.get("consent")),
                "status": status,
                "elapsed_minutes": computed["elapsed_minutes"],
                "interval_minutes": computed["interval_minutes"],
                "grace_minutes": computed["grace_minutes"],
                "last_beacon_at": person.get("last_beacon_at", ""),
                "last_known": person.get("last_known", ""),
                "contact_label": person.get("contact_label", ""),
                "meeting_place": person.get("meeting_place", ""),
                "contact_ready": bool(
                    _clean(person.get("contact_label"), MAX_NAME)
                    and _clean(person.get("meeting_place"), MAX_TEXT)
                ),
                "gaps": gaps,
                "ready": bool(active and not gaps),
            }
            rows.append(row)
            if active and status in ("inactivity_watch", "overdue"):
                block = self._check_safety(person, status)
                alerts.append(self._alert_row(person, status, block))
        return {
            "ok": not alerts,
            "now": now_stamp,
            "checked": sum(1 for row in rows if row["active"]),
            "reviewed": len(rows),
            "ready": sum(1 for row in rows if row["ready"]),
            "needs_attention": sum(1 for row in rows if not row["ready"]),
            "people": rows,
            "alerts": alerts,
            "messages_sent": 0,
            "note": (
                "Plan review is local only. OffGrid contacted no one. Gaps are "
                "owner-entered checks, not proof of safety or danger."
            ),
            "safety": self.safety(),
        }

    def drill(self, person_ref: Any, *, now: Any = None) -> Dict[str, Any]:
        """Simulate one check-in check at a chosen time without changing state."""
        state = self._load()
        person = self._active(state, person_ref)
        now_stamp = _stamp_or_clock(now, self.clock, "drill time")
        now_seconds = parse_iso_stamp(now_stamp)
        if now_seconds is None:
            raise OverwatchError("drill time could not be read")
        computed = self._status_for_person(person, now_seconds, now_stamp)
        status = computed["status"]
        alert: Optional[Dict[str, Any]] = None
        safety_block: Mapping[str, Any] = self.safety()
        if status in ("inactivity_watch", "overdue"):
            block = self._check_safety(person, status)
            safety_block = block
            alert = self._alert_row(person, status, block)
        return {
            "ok": True,
            "drill": True,
            "state_changed": False,
            "messages_sent": 0,
            "person_id": person["id"],
            "name": person["name"],
            "at": now_stamp,
            "status": status,
            "would_alert": alert is not None,
            "elapsed_minutes": computed["elapsed_minutes"],
            "interval_minutes": computed["interval_minutes"],
            "grace_minutes": computed["grace_minutes"],
            "simulated_alert": alert,
            "message": (
                "Drill only. No beacon, alert or contact was recorded or sent."
            ),
            "note": "A drill uses a chosen time and changes nothing.",
            "safety": dict(safety_block),
        }

    # -- drone later legal ------------------------------------------------
    def drone_note(self) -> Dict[str, Any]:
        notes = [
            "OffGrid does not control drones in this MVP and no drone hardware is integrated.",
            "Recreational drones weighing 250 grams (0.55 pounds) or more must be registered with the FAA and marked with the registration number.",
            "Recreational flyers must take The Recreational UAS Safety Test (TRUST) and carry proof.",
            "Keep the drone within visual line of sight or use a co-located visual observer.",
            "Give way to and do not interfere with other aircraft.",
            "Get FAA authorization before flying in controlled airspace.",
            "Fly at or below 400 feet in Class G uncontrolled airspace.",
            "Broadcast Remote ID when required.",
            "Never operate in a way that endangers people or the national airspace system.",
            "Flying for work or business needs a remote pilot certificate and Part 107 rules.",
            "A waiver is needed to fly more than one drone at the same time.",
            "Check local privacy laws before flying near people or private property.",
            "For an emergency call local emergency services; do not dispatch a drone from OffGrid.",
        ]
        return {
            "supported": False,
            "status": "MVP: drone control is not implemented",
            "legal_notes": notes,
            "limits": DRONE_NOTE,
            "safety": _drone_safety(),
            "sources": source_records(DRONE_SOURCES),
        }

    def drone_command(self, action: Any = "") -> Dict[str, Any]:
        detail = _clean(action, MAX_TEXT)
        raise OverwatchRefused(
            "OffGrid does not control drones in this MVP. No drone was launched, "
            "moved or dispatched." + (f" Refused request: {detail}." if detail else ""),
            safety=_drone_safety(),
        )

    # -- integration, status and safety ----------------------------------
    def radio_status(self) -> Dict[str, Any]:
        try:
            from .field_convoy import Convoy

            pairing = Convoy(self.root, clock=self.clock).radio_pairing()
            convoy = pairing.get("convoy") if isinstance(pairing, Mapping) else None
            if isinstance(convoy, Mapping):
                members = convoy.get("members")
                member_count = len(members) if isinstance(members, Mapping) else 0
                return {
                    "paired": True,
                    "convoy_name": _clean(convoy.get("name", ""), MAX_NAME),
                    "channel": "[hidden]",
                    "channel_key": "[hidden]",
                    "member_count": member_count,
                    "note": (
                        "A Convoy radio pairing exists for local tests. Beacon "
                        "sharing still needs a person to relay it; OffGrid sends "
                        "no automatic messages."
                    ),
                }
        except Exception:  # noqa: BLE001 - optional integration must not block safety
            pass
        return {
            "paired": False,
            "note": "No convoy radio pairing. Overwatch beacons stay local.",
        }

    def status(self) -> Dict[str, Any]:
        state = self._load()
        people = state["people"]
        return {
            "people": len(people),
            "active": sum(1 for row in people if row.get("active") and row.get("consent")),
            "revoked": sum(1 for row in people if not row.get("consent")),
            "beacons_recorded": sum(len(row.get("history") or []) for row in people),
            "radio": self.radio_status(),
            "drone": {
                "supported": False,
                "status": "MVP: drone control is not implemented",
                "note": DRONE_NOTE,
            },
            "messages_sent": 0,
            "privacy_note": PRIVACY_NOTE,
            "limits": LIMITS,
            "safety": self.safety(),
        }

    def safety(self) -> Dict[str, Any]:
        return _safety(
            why=(
                "A person living or working alone can fall, become ill, or be "
                "hurt and unable to call for help. Missed check-ins can be an "
                "early warning, but a beacon is not proof of safety or danger."
            ),
            recognize=(
                "A usual check-in is late, the person does not answer, the "
                "person seems confused or unsteady, there is a fall, or weather "
                "or flood danger is present."
            ),
            safe_procedure=(
                "Agree a check-in window and grace period with explicit consent. "
                "Keep a trusted contact and a meeting place. A real person "
                "checks on the contact safely and calls local emergency "
                "services when there is danger. Do not rely on automatic alerts; "
                "OffGrid sends no messages. Follow flood, heat and cold safety "
                "steps and never enter unsafe areas. For suspected poisoning "
                "call Poison Help."
            ),
            stop_and_get_help=(
                "Call local emergency services for a fall, trouble breathing, "
                "chest pain, sudden confusion or any danger. Do not move an "
                "injured person unless there is immediate danger. Do not enter "
                "floodwater or unsafe areas. Call Poison Help for suspected "
                "poisoning."
            ),
            source_ids=SAFETY_SOURCES,
        )

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SAFETY_SOURCES)

    # -- formatting -------------------------------------------------------
    def format_person(self, person: Mapping[str, Any]) -> str:
        state = "active" if person.get("active") and person.get("consent") else "stopped"
        return (
            f"Overwatch person {person.get('id', '')}: {person.get('name', '')} ({state})\n"
            f"  Check-in every {person.get('interval_minutes')} min, grace {person.get('grace_minutes')} min\n"
            f"  Last beacon: {person.get('last_beacon_at') or 'none'}\n"
            f"  Last known (owner-entered): {person.get('last_known') or 'none'}\n"
            f"  Trusted contact: {person.get('contact_label') or 'not set'}\n"
            f"  OffGrid sends no messages."
        )

    def format_review(self, data: Mapping[str, Any]) -> str:
        lines = [
            f"Overwatch plan review at {data.get('now', '')}: "
            f"{data.get('ready', 0)} ready, {data.get('needs_attention', 0)} need attention."
        ]
        if not data.get("people"):
            lines.append("No Overwatch people saved.")
        for row in data.get("people") or []:
            gaps = ", ".join(row.get("gaps") or []) or "none"
            lines.append(
                f"- {row.get('name', '')} [{row.get('person_id', '')}]: {row.get('status', '')} "
                f"({row.get('elapsed_minutes', 0)} min since check-in); ready={'yes' if row.get('ready') else 'no'}; gaps: {gaps}"
            )
            lines.append(
                f"  Contact: {row.get('contact_label') or 'not set'}; meeting place: {row.get('meeting_place') or 'not set'}"
            )
        alerts = data.get("alerts") or []
        for alert in alerts:
            lines.append(
                f"Alert [{alert.get('level', 'warning')}] for {alert.get('name', '')}: {alert.get('status', '')}"
            )
            safety_text = _safety_text(alert)
            if safety_text:
                lines.append(safety_text)
        if not alerts:
            safety_text = _safety_text(data.get("safety") or {})
            if safety_text:
                lines.append(safety_text)
        lines.append(str(data.get("note", "")))
        lines.append("OffGrid messages sent: 0")
        return "\n".join(lines)

    def format_drill(self, data: Mapping[str, Any]) -> str:
        lines = [
            f"DRILL ONLY for {data.get('name', '')} at {data.get('at', '')}: {data.get('status', '')}",
            f"Elapsed: {data.get('elapsed_minutes', 0)} min; interval {data.get('interval_minutes', 0)} + grace {data.get('grace_minutes', 0)}; "
            f"would alert: {'yes' if data.get('would_alert') else 'no'}",
            str(data.get("message", "")),
        ]
        alert = data.get("simulated_alert")
        if isinstance(alert, Mapping):
            lines.append(f"Simulated alert for {data.get('name', '')}: {data.get('status', '')}")
            safety_text = _safety_text(alert)
            if safety_text:
                lines.append(safety_text)
        else:
            safety_text = _safety_text(data.get("safety") or {})
            if safety_text:
                lines.append(safety_text)
        lines.append("OffGrid messages sent: 0; state changed: no")
        return "\n".join(lines)

    def format_history(self, data: Mapping[str, Any]) -> str:
        lines = [
            f"Beacon history for {data.get('name', '')} [{data.get('person_id', '')}]: "
            f"{data.get('count', 0)} beacon(s); check-in every {data.get('interval_minutes', 0)} min "
            f"+ grace {data.get('grace_minutes', 0)} min; late gaps: {data.get('late_gaps', 0)}."
        ]
        if not data.get("beacons"):
            lines.append("No beacons recorded.")
        for row in data.get("beacons") or []:
            gap = row.get("gap_minutes")
            gap_text = (
                f"  gap {gap} min" + (" LATE" if row.get("late_gap") else "")
                if gap is not None
                else ""
            )
            lines.append(
                f"- #{row.get('number')} {row.get('at', '')} "
                f"at {row.get('location', '') or 'no place label'}"
                + (f"; note: {row.get('note')}" if row.get("note") else "")
                + (f";{gap_text}" if gap_text else "")
            )
        lines.append(str(data.get("note", "")))
        lines.append("OffGrid messages sent: 0")
        safety_text = _safety_text(data.get("safety") or {})
        if safety_text:
            lines.append(safety_text)
        return "\n".join(lines)

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = [
            "Guardian Overwatch MVP (local check-ins only)",
            f"People saved: {data.get('people', 0)}; active: {data.get('active', 0)}; stopped: {data.get('revoked', 0)}",
            f"Beacons recorded: {data.get('beacons_recorded', 0)}",
            f"OffGrid messages sent: 0",
            f"Convoy radio: {'paired' if data.get('radio', {}).get('paired') else 'not paired'}",
            f"Drone control: not implemented in this MVP",
        ]
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "person-add",
            "person-list",
            "person-show",
            "person-revoke",
            "person-reconsent",
            "beacon",
            "beacon-history",
            "check",
            "review",
            "drill",
            "last-known",
            "contact-set",
            "contact-plan",
            "status",
            "drone-note",
            "drone-command",
            "safety",
            "sources",
        ],
        help="Guardian Overwatch action (default: status)",
    )
    parser.add_argument("value", nargs="?", default="", help="person id or name")
    parser.add_argument("--person", default="", help="person id or name")
    parser.add_argument("--name", default="", help="person name")
    parser.add_argument("--consent", action="store_true", help="explicit consent from the person")
    parser.add_argument("--interval", type=int, default=60, help="check-in interval in minutes (5-1440)")
    parser.add_argument("--grace", type=int, default=15, help="grace window in minutes (0-240)")
    parser.add_argument("--contact", default="", help="trusted contact label")
    parser.add_argument("--meeting-place", dest="meeting_place", default="", help="agreed meeting place")
    parser.add_argument("--last-known", dest="last_known", default="", help="owner-entered place label")
    parser.add_argument("--location", default="", help="owner-entered place label for a beacon")
    parser.add_argument("--at", default="", help="beacon time as ISO date and time")
    parser.add_argument("--now", default="", help="check time as ISO date and time")
    parser.add_argument("--reason", default="", help="reason for revoking consent")
    parser.add_argument(
        "--command",
        dest="drone_command",
        default="",
        help="refused drone request description",
    )
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def _person_ref(args: argparse.Namespace, value: str) -> str:
    return _clean(getattr(args, "person", ""), 64) or _clean(value, 64)


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    overwatch = Overwatch(workspace)
    action = getattr(args, "action", "status") or "status"
    as_json = bool(getattr(args, "json", False))
    value = _clean(getattr(args, "value", ""), MAX_TEXT)
    person_ref = _person_ref(args, value)
    try:
        if action == "person-add":
            name = _clean(getattr(args, "name", ""), MAX_NAME) or value
            result = overwatch.person_add(
                name,
                consent=bool(getattr(args, "consent", False)),
                interval_minutes=getattr(args, "interval", 60),
                grace_minutes=getattr(args, "grace", 15),
                contact_label=getattr(args, "contact", ""),
                last_known=getattr(args, "last_known", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                _print_json(result)
            else:
                print(overwatch.format_person(result["person"]))
                print(result["message"])
            return 0
        if action == "person-list":
            rows = overwatch.person_list()
            if as_json:
                _print_json({"people": rows, "messages_sent": 0})
            else:
                if not rows:
                    print("No Overwatch people saved.")
                for row in rows:
                    print(overwatch.format_person(row))
                    print("")
            return 0
        if action == "person-show":
            person = overwatch.person_show(person_ref)
            if as_json:
                _print_json({"ok": True, "person": person})
            else:
                print(overwatch.format_person(person))
            return 0
        if action == "person-revoke":
            result = overwatch.person_revoke(person_ref, reason=getattr(args, "reason", ""))
            if as_json:
                _print_json(result)
            else:
                print(overwatch.format_person(result["person"]))
                print(result["message"])
            return 0
        if action == "person-reconsent":
            result = overwatch.person_reconsent(person_ref, consent=bool(getattr(args, "consent", False)))
            if as_json:
                _print_json(result)
            else:
                print(overwatch.format_person(result["person"]))
                print(result["message"])
            return 0
        if action == "beacon":
            location = _clean(getattr(args, "location", ""), MAX_TEXT)
            result = overwatch.beacon(person_ref, at=getattr(args, "at", ""), location=location, note=getattr(args, "note", ""))
            if as_json:
                _print_json(result)
            else:
                print(result["message"])
                print(f"Last known (owner-entered): {result['last_known'] or 'none'}")
            return 0
        if action == "check":
            now = _clean(getattr(args, "now", ""), 60)
            result = overwatch.check(now=now or None)
            if as_json:
                _print_json({"ok": not result["alerts"], **result})
            else:
                for row in result["people"]:
                    print(
                        f"{row['name']}: {row['status']} ({row['elapsed_minutes']} min since check-in; "
                        f"interval {row['interval_minutes']} + grace {row['grace_minutes']})"
                    )
                if not result["people"]:
                    print("No active consenting people to check.")
                for alert in result["alerts"]:
                    print(f"Alert [{alert['level']}]: {alert['safe_procedure']}")
                    print("Stop and get help: " + alert["stop_and_get_help"])
                print("OffGrid messages sent: 0")
            return 1 if result["alerts"] else 0
        if action == "review":
            result = overwatch.review(person_ref)
            if as_json:
                _print_json(result)
            else:
                print(overwatch.format_review(result))
            return 1 if result["alerts"] else 0
        if action == "drill":
            if not person_ref:
                raise OverwatchError("drill needs a person id or name")
            now = _clean(getattr(args, "now", ""), 60)
            result = overwatch.drill(person_ref, now=now or None)
            if as_json:
                _print_json(result)
            else:
                print(overwatch.format_drill(result))
            return 0
        if action == "last-known":
            result = overwatch.last_known(person_ref)
            if as_json:
                _print_json(result)
            else:
                print(f"Last known for {result['name']}: {result['last_known'] or 'none'}")
                print(f"Recorded at: {result['last_known_at'] or 'none'}")
                print(result["note"])
            return 0
        if action == "beacon-history":
            if not person_ref:
                raise OverwatchError("beacon-history needs a person id or name")
            result = overwatch.beacon_history(person_ref)
            if as_json:
                _print_json(result)
            else:
                print(overwatch.format_history(result))
            return 0
        if action == "contact-set":
            result = overwatch.contact_set(
                person_ref,
                contact_label=getattr(args, "contact", ""),
                meeting_place=getattr(args, "meeting_place", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                _print_json(result)
            else:
                print(result["message"])
                print(f"Trusted contact: {result['contact_label'] or 'not set'}")
                print(f"Meeting place: {result['meeting_place'] or 'not set'}")
            return 0
        if action == "contact-plan":
            result = overwatch.contact_plan(person_ref)
            if as_json:
                _print_json({"ok": True, **result})
            else:
                print(f"Contact plan for {result['name']}")
                for number, step in enumerate(result["steps"], 1):
                    print(f"{number}. {step}")
                print("OffGrid messages sent: 0")
            return 0
        if action == "status":
            data = overwatch.status()
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(overwatch.format_status(data))
            return 0
        if action == "drone-note":
            data = overwatch.drone_note()
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(data["status"])
                for line in data["legal_notes"]:
                    print(f"- {line}")
                print("Stop and get help: " + data["safety"]["stop_and_get_help"])
            return 0
        if action == "drone-command":
            overwatch.drone_command(_clean(getattr(args, "drone_command", ""), MAX_TEXT) or value)
            return 0
        if action == "safety":
            data = overwatch.safety()
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(data["safe_procedure"])
                print("Stop and get help: " + data["stop_and_get_help"])
                for source in data["sources"]:
                    print(f"- {source['publisher']}: {source['title']} ({source['url']})")
            return 0
        if action == "sources":
            rows = overwatch.sources()
            if as_json:
                _print_json({"sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}: {row['title']} ({row['url']})")
            return 0
        print("Unknown Guardian Overwatch action.")
        return 2
    except OverwatchRefused as exc:
        if as_json:
            _print_json({"ok": False, "error": str(exc), "safety": getattr(exc, "safety", {}), "messages_sent": 0})
        else:
            print(f"Refused: {exc}")
            safety = getattr(exc, "safety", None)
            if isinstance(safety, Mapping) and safety.get("stop_and_get_help"):
                print("Stop and get help: " + str(safety["stop_and_get_help"]))
        return 1
    except (OverwatchError, OSError) as exc:
        if as_json:
            _print_json({"ok": False, "error": str(exc)})
        else:
            print(f"Guardian Overwatch could not finish: {exc}")
        return 2


__all__ = [
    "DRONE_NOTE",
    "DRONE_SOURCES",
    "LIMITS",
    "Overwatch",
    "OverwatchError",
    "OverwatchRefused",
    "PRIVACY_NOTE",
    "SAFETY_SOURCES",
    "add_arguments",
    "handle_cli",
]
