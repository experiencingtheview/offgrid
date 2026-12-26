"""Medication reminder notes and refill forecast with local storage warnings.

This is a local note keeper for medicine schedules, remaining supply and storage
reminders.  It is not medical advice, not a pharmacy and not an emergency
service.  OffGrid does not order refills, contact a pharmacy or send reminders
automatically.  Everything stays in this workspace and is never uploaded.

Privacy note: medicine names, schedules and supply are sensitive health data.
The state file is stored locally unencrypted, so keep the device private.

Safety sources: FDA medication storage tips, FDA expiration date questions and
answers, Poison Help and MedlinePlus first aid.  A reminder never tells a person
to start, stop or change a dose.  Talk to a clinician or pharmacist.
"""

from __future__ import annotations

import argparse
import json
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .field_log import FieldLogError, record as log_record
from .field_sources import source_records
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "meds.json"
SCHEMA_VERSION = 1
MAX_MEDS = 200
MAX_TEXT = 240
MAX_NAME = 120
MAX_NOTE = 500
MAX_UNIT = 30
EXPIRES_SOON_DAYS = 30

PRIVACY_NOTE = (
    "Medication names, schedules and supply are sensitive health data. They are "
    "stored locally and unencrypted in .offgrid/field/meds.json. OffGrid does not "
    "upload, sync or share them; they are never uploaded. Keep this device private."
)

LIMITS = (
    "This is a local reminder and supply forecast helper, not medical advice or "
    "a medical record. OffGrid does not order refills, contact a pharmacy or "
    "send reminders automatically. Days left and run-out dates are estimates "
    "from the supply and rate you enter. Never start, stop or change a dose "
    "without your clinician or pharmacist. For suspected poisoning or a severe "
    "reaction, call local emergency services; Poison Help can advise on "
    "poisoning. Do not use expired medicine without asking a pharmacist."
)

STORAGES = ("room", "cool_dry", "refrigerate", "freezer", "protect_light", "other")

STORAGE_LABELS = {
    "room": "room temperature, cool and dry",
    "cool_dry": "cool and dry place",
    "refrigerate": "refrigerator",
    "freezer": "freezer",
    "protect_light": "protected from light in the original container",
    "other": "special storage on the label",
}

_SAFETY_SOURCE_IDS: Tuple[str, ...] = (
    "fda-medication-storage",
    "fda-expiration-dates",
    "poisonhelp",
    "medlineplus-first-aid",
)

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class MedsError(ValueError):
    """A plain-language medication input problem the owner can fix."""


def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).split())
    return text[:limit]


def _text(value: Any, label: str, *, required: bool = False, limit: int = MAX_TEXT) -> str:
    text = _clean(value, limit)
    if required and not text:
        raise MedsError(f"{label} cannot be empty")
    return text


def _number(value: Any, label: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool):
        raise MedsError(f"{label} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise MedsError(f"{label} must be a number") from None
    if number != number or number < minimum or number > maximum:
        raise MedsError(f"{label} must be between {minimum:g} and {maximum:g}")
    return round(number, 2)


def _whole(value: Any, label: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool):
        raise MedsError(f"{label} must be a whole number")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise MedsError(f"{label} must be a whole number") from None
    if str(number) != str(value).strip() and not isinstance(value, int):
        raise MedsError(f"{label} must be a whole number")
    if number < minimum or number > maximum:
        raise MedsError(f"{label} must be between {minimum} and {maximum}")
    return number


def _parse_date(value: Any, label: str, *, required: bool = False) -> str:
    text = _clean(value, 20)
    if not text:
        if required:
            raise MedsError(f"{label} must be a date in YYYY-MM-DD form")
        return ""
    if not _DATE_RE.match(text):
        raise MedsError(f"{label} must be a date in YYYY-MM-DD form")
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        raise MedsError(f"{label} must be a real date in YYYY-MM-DD form") from None
    return parsed.isoformat()


def _as_date(value: Any, label: str = "date") -> date:
    return date.fromisoformat(_parse_date(value, label, required=True))


def _today(clock: Optional[Callable[[], float]] = None, value: Any = None) -> date:
    if value is not None and str(value).strip():
        return _as_date(value, "today")
    if clock is not None:
        try:
            return datetime.fromtimestamp(float(clock()), timezone.utc).date()
        except (TypeError, ValueError, OverflowError, OSError):
            pass
    return datetime.now(timezone.utc).date()


def _state_path(root: Path) -> Path:
    return root / STATE_DIRECTORY / STATE_FILENAME


def _safety(
    why: str,
    recognize: str,
    safe_procedure: str,
    stop_and_get_help: str,
    *,
    title: str = "",
    level: str = "warning",
    kind: str = "medication",
    med_id: str = "",
) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "type": kind,
        "level": level,
        "title": title or kind,
        "why": why,
        "recognize": recognize,
        "safe_procedure": safe_procedure,
        "stop_and_get_help": stop_and_get_help,
        "sources": source_records(_SAFETY_SOURCE_IDS),
    }
    if med_id:
        out["med_id"] = med_id
    return out


def safety_block() -> Dict[str, Any]:
    """General medication safety block with verified sources."""
    out = _safety(
        why=(
            "Medicines can stop working or cause harm when they are expired, "
            "stored improperly, kept where children can reach them, or when "
            "the supply runs out and a dose is missed."
        ),
        recognize=(
            "Expired date passed, medicine left in a hot or cold car, changed "
            "color or texture, a supply that will run out before the next "
            "refill, or medicine within reach of a child."
        ),
        safe_procedure=(
            "Follow the label and pharmacist directions. Keep medicines up and "
            "away in a cool, dry place unless the label says refrigerate or "
            "freeze. Keep them in the original container, away from children "
            "and away from extreme heat or cold. Track the supply and ask a "
            "pharmacist or prescriber about a refill before it runs out. Do not "
            "start, stop or change a dose on your own."
        ),
        stop_and_get_help=(
            "Call local emergency services if a person is not breathing, has a "
            "severe reaction or is seriously ill. For suspected poisoning or a "
            "child who swallowed medicine, call Poison Help and follow their "
            "instructions; do not use activated charcoal on your own. Talk to "
            "your clinician or pharmacist before changing any medicine."
        ),
        title="Medication safety",
        kind="medication_general",
        level="warning",
    )
    out["privacy_note"] = PRIVACY_NOTE
    out["limits"] = LIMITS
    return out


def _empty_state() -> Dict[str, Any]:
    return {"version": SCHEMA_VERSION, "meds": []}


def _normalize_med(row: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(row, Mapping):
        return None
    name = _clean(row.get("name"), MAX_NAME)
    if not name:
        return None
    ident = _clean(row.get("id"), 64) or uuid.uuid4().hex[:10]
    storage = str(row.get("storage") or "room").strip().lower()
    if storage not in STORAGES:
        storage = "other"
    try:
        times = max(1, min(24, int(row.get("times_per_day") or 1)))
    except (TypeError, ValueError):
        times = 1
    try:
        quantity = round(max(0.0, float(row.get("quantity") or 0.0)), 2)
    except (TypeError, ValueError):
        quantity = 0.0
    try:
        lead = max(1, min(120, int(row.get("lead_days") or 7)))
    except (TypeError, ValueError):
        lead = 7
    try:
        taken_count = max(0, int(row.get("taken_count") or 0))
    except (TypeError, ValueError):
        taken_count = 0
    return {
        "id": ident,
        "name": name,
        "dose": _clean(row.get("dose"), 80),
        "times_per_day": times,
        "quantity": quantity,
        "unit": _clean(row.get("unit"), MAX_UNIT) or "pills",
        "refill_date": _clean(row.get("refill_date"), 20),
        "expiry_date": _clean(row.get("expiry_date"), 20),
        "storage": storage,
        "lead_days": lead,
        "note": _clean(row.get("note"), MAX_NOTE),
        "added_at": _clean(row.get("added_at"), 40),
        "last_taken_at": _clean(row.get("last_taken_at"), 40),
        "taken_count": taken_count,
    }


def _load_state(root: Path) -> Dict[str, Any]:
    raw = read_private_json(root, _state_path(root))
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    rows = raw.get("meds") if isinstance(raw.get("meds"), list) else []
    state["meds"] = [item for item in (_normalize_med(row) for row in rows[:MAX_MEDS]) if item]
    return state


def _save_state(root: Path, state: Mapping[str, Any]) -> None:
    path = _state_path(root)
    if not safe_state_path(root, path):
        raise MedsError("the medication state path is not safe to write")
    write_private_json(
        root,
        path,
        {"version": SCHEMA_VERSION, "meds": [dict(row) for row in state.get("meds", [])][:MAX_MEDS]},
        error_cls=MedsError,
        invalid_message="the medication state path is not safe to write",
        failure_prefix="the medication state could not be saved",
    )


class MedTracker:
    """One local medication list, supply forecast and storage reminder set."""

    def __init__(self, root: Any, *, clock: Optional[Callable[[], float]] = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self, at: Any = None) -> str:
        if at is not None and str(at).strip():
            return _clean(at, 40)
        return utc_stamp(self.clock)

    def _log(
        self,
        category: str,
        title: str,
        detail: str = "",
        meta: Optional[Mapping[str, Any]] = None,
    ) -> None:
        try:
            log_record(
                self.root,
                category,
                "meds",
                title,
                detail,
                meta=dict(meta) if isinstance(meta, Mapping) else None,
                clock=self.clock,
            )
        except FieldLogError:
            pass

    def _find(self, state: Mapping[str, Any], ref: Any) -> Dict[str, Any]:
        ident = _clean(ref, 64)
        if not ident:
            raise MedsError("give a medicine id or name from the list")
        for med in state["meds"]:
            if med["id"] == ident:
                return med
        folded = ident.casefold()
        matches = [med for med in state["meds"] if med["name"].casefold() == folded]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise MedsError("more than one medicine has that name; use the medicine id")
        raise MedsError(f"No medicine with id or name {ident!r} is saved")

    def add_med(
        self,
        name: Any,
        *,
        dose: Any = "",
        times_per_day: Any = 1,
        quantity: Any = 30.0,
        unit: Any = "pills",
        refill_date: Any = "",
        expiry_date: Any = "",
        storage: Any = "room",
        lead_days: Any = 7,
        note: Any = "",
    ) -> Dict[str, Any]:
        clean_name = _text(name, "medicine name", required=True, limit=MAX_NAME)
        state = _load_state(self.root)
        if len(state["meds"]) >= MAX_MEDS:
            raise MedsError("the medicine list is full; keep at most 200 medicines")
        storage_key = str(storage or "room").strip().lower()
        if storage_key not in STORAGES:
            raise MedsError("storage must be one of: " + ", ".join(STORAGES))
        now = utc_stamp(self.clock)
        med = {
            "id": uuid.uuid4().hex[:10],
            "name": clean_name,
            "dose": _text(dose, "dose", limit=80),
            "times_per_day": _whole(times_per_day, "times per day", 1, 24),
            "quantity": _number(quantity, "quantity", 0.0, 10000.0),
            "unit": _text(unit, "unit", limit=MAX_UNIT) or "pills",
            "refill_date": _parse_date(refill_date, "refill date"),
            "expiry_date": _parse_date(expiry_date, "expiry date"),
            "storage": storage_key,
            "lead_days": _whole(lead_days, "lead days", 1, 120),
            "note": _text(note, "note", limit=MAX_NOTE),
            "added_at": now,
            "last_taken_at": "",
            "taken_count": 0,
        }
        state["meds"].append(med)
        _save_state(self.root, state)
        self._log(
            "action",
            "Added a medicine reminder",
            f"{med['name']}: {med['quantity']:g} {med['unit']}, {med['times_per_day']} time(s) a day.",
            {"med_id": med["id"], "storage": storage_key},
        )
        return dict(med)

    def list_meds(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in _load_state(self.root)["meds"]]

    def show_med(self, med_id: Any) -> Dict[str, Any]:
        state = _load_state(self.root)
        med = self._find(state, med_id)
        out = dict(med)
        out.update(self._forecast_item(med, _today(self.clock)))
        out["storage_warnings"] = self.storage_warnings(med["id"])
        return out

    def take(self, med_id: Any, *, amount: Any = 1.0, at: Any = None) -> Dict[str, Any]:
        state = _load_state(self.root)
        med = self._find(state, med_id)
        used = _number(amount, "amount", 0.1, 10000.0)
        if used > med["quantity"]:
            raise MedsError(
                f"Only {med['quantity']:g} {med['unit']} are recorded. "
                "Do not take more than the supply you recorded."
            )
        med["quantity"] = round(med["quantity"] - used, 2)
        med["last_taken_at"] = self._now(at)
        med["taken_count"] = int(med.get("taken_count") or 0) + 1
        _save_state(self.root, state)
        self._log(
            "action",
            "Recorded a medicine dose from supply",
            f"{med['name']}: {used:g} {med['unit']} recorded. Remaining: {med['quantity']:g}.",
            {"med_id": med["id"]},
        )
        out = dict(med)
        out["recorded_amount"] = used
        out["note"] = (
            "Owner-recorded supply change only. OffGrid does not tell you when or "
            "how much medicine to take. Follow your clinician or pharmacist."
        )
        return out

    def _forecast_item(
        self,
        med: Mapping[str, Any],
        today: date,
        *,
        lead_override: Optional[int] = None,
    ) -> Dict[str, Any]:
        times = int(med.get("times_per_day") or 1)
        quantity = float(med.get("quantity") or 0.0)
        days_left = int(quantity // times) if times > 0 else 0
        run_out = today + timedelta(days=days_left)
        lead = int(lead_override) if lead_override is not None else int(med.get("lead_days") or 7)
        refill = _parse_date(med.get("refill_date"), "refill date") if med.get("refill_date") else ""
        expiry = _parse_date(med.get("expiry_date"), "expiry date") if med.get("expiry_date") else ""
        flags: List[str] = []
        alerts: List[Dict[str, Any]] = []
        med_id = str(med.get("id") or "")
        name = str(med.get("name") or "Medicine")

        if days_left <= lead:
            flags.append("low_supply")
            alerts.append(
                _safety(
                    title="Supply is low",
                    kind="refill_low",
                    level="warning",
                    med_id=med_id,
                    why=(
                        f"{name} has about {days_left} day(s) of supply left at the "
                        f"owner-entered rate of {times} time(s) per day, which is at "
                        "or below the refill lead time. Running out can mean missed doses."
                    ),
                    recognize=(
                        f"{quantity:g} {med.get('unit', 'pills')} recorded, "
                        f"{times} time(s) per day, lead time {lead} day(s)."
                    ),
                    safe_procedure=(
                        "Contact your prescriber or pharmacist about a refill before "
                        "the supply runs out. Do not skip, double or change a dose on "
                        "your own. OffGrid sent no refill request and no message."
                    ),
                    stop_and_get_help=(
                        "Call your clinician or pharmacist for refill help. If you "
                        "cannot get a needed medicine and feel unwell, call local "
                        "emergency services."
                    ),
                )
            )
        if refill:
            refill_days = (date.fromisoformat(refill) - today).days
            if 0 <= refill_days <= lead:
                flags.append("refill_soon")
                if "low_supply" not in flags:
                    alerts.append(
                        _safety(
                            title="Refill date is near",
                            kind="refill_soon",
                            level="notice",
                            med_id=med_id,
                            why=(
                                f"The owner-entered refill date for {name} is in "
                                f"{refill_days} day(s)."
                            ),
                            recognize=f"Refill date {refill} and today {today.isoformat()}.",
                            safe_procedure=(
                                "Call your prescriber or pharmacist if you still need "
                                "a refill. OffGrid did not send a request."
                            ),
                            stop_and_get_help=(
                                "Call your clinician or pharmacist with refill questions."
                            ),
                        )
                    )
        if expiry:
            expiry_date = date.fromisoformat(expiry)
            if expiry_date < today:
                flags.append("expired")
                alerts.append(
                    _safety(
                        title="Medicine is past its expiration date",
                        kind="expired",
                        level="warning",
                        med_id=med_id,
                        why=(
                            f"The owner-entered expiration date for {name} is "
                            f"{expiry}, before today ({today.isoformat()}). Expiration "
                            "dates reflect stability only when stored per labeled conditions."
                        ),
                        recognize=f"Expiry date {expiry} is before {today.isoformat()}.",
                        safe_procedure=(
                            "Do not use expired medicine unless a pharmacist or "
                            "prescriber says it is safe for your situation. Ask a "
                            "pharmacist about safe disposal and keep it away from "
                            "children. Do not start or stop a prescribed medicine on "
                            "your own."
                        ),
                        stop_and_get_help=(
                            "Talk to your pharmacist or clinician about a replacement. "
                            "For suspected poisoning or a severe reaction, call local "
                            "emergency services and Poison Help."
                        ),
                    )
                )
            elif (expiry_date - today).days <= EXPIRES_SOON_DAYS:
                flags.append("expires_soon")
                alerts.append(
                    _safety(
                        title="Medicine expires soon",
                        kind="expires_soon",
                        level="notice",
                        med_id=med_id,
                        why=(
                            f"{name} expires on {expiry}, within the 30-day planning "
                            "window. This 30-day window is an OffGrid planning note, "
                            "not a medical rule."
                        ),
                        recognize=f"Expiry date {expiry} and today {today.isoformat()}.",
                        safe_procedure=(
                            "Ask your pharmacist about refill timing and safe storage. "
                            "Keep the medicine in its original container per the label."
                        ),
                        stop_and_get_help=(
                            "Call your pharmacist or clinician with questions about "
                            "an expiring medicine."
                        ),
                    )
                )
        return {
            "id": med_id,
            "name": name,
            "dose": med.get("dose", ""),
            "quantity": quantity,
            "unit": med.get("unit", "pills"),
            "times_per_day": times,
            "days_left": days_left,
            "run_out_date": run_out.isoformat(),
            "refill_date": refill,
            "refill_due_date": refill or run_out.isoformat(),
            "expiry_date": expiry,
            "lead_days": lead,
            "storage": med.get("storage", "room"),
            "flags": flags,
            "alerts": alerts,
            "note": "Estimate from owner-entered supply and rate. Not medical advice.",
        }

    def forecast(self, *, today: Any = None, lead_days: Any = None) -> Dict[str, Any]:
        day = _today(self.clock, today)
        override: Optional[int] = None
        if lead_days is not None:
            override = _whole(lead_days, "lead days", 1, 120)
        state = _load_state(self.root)
        items: List[Dict[str, Any]] = []
        alerts: List[Dict[str, Any]] = []
        for med in state["meds"]:
            item = self._forecast_item(med, day, lead_override=override)
            items.append(item)
            alerts.extend(item["alerts"])
        order = {"critical": 0, "warning": 1, "notice": 2}
        alerts.sort(key=lambda row: order.get(str(row.get("level")), 3))
        for item in items:
            item["alerts"].sort(key=lambda row: order.get(str(row.get("level")), 3))
        has_warning = any(row.get("level") in ("warning", "critical") for row in alerts)
        return {
            "today": day.isoformat(),
            "items": items,
            "alerts": alerts,
            "count": len(items),
            "has_warning": has_warning,
            "messages_sent": 0,
            "note": (
                "Local forecast only. OffGrid sent no refill request, alert or "
                "message to anyone. Days left and run-out dates are estimates "
                "from the supply you entered."
            ),
            "safety": safety_block(),
        }

    def storage_warnings(self, med_id: Any = None) -> List[Dict[str, Any]]:
        state = _load_state(self.root)
        meds = [self._find(state, med_id)] if str(med_id or "").strip() else state["meds"]
        today = _today(self.clock)
        out: List[Dict[str, Any]] = []
        for med in meds:
            storage = med["storage"]
            label = STORAGE_LABELS.get(storage, STORAGE_LABELS["other"])
            procedure_parts = {
                "room": (
                    "Store up and away in a cool, dry place away from heat, moisture, "
                    "direct sun and extreme cold. Do not leave it in a car in summer or winter."
                ),
                "cool_dry": (
                    "Store up and away in a cool, dry place. Avoid heat, moisture and "
                    "extreme cold such as a car in summer or winter."
                ),
                "refrigerate": (
                    "Store in the refrigerator as the label directs. Keep it in the "
                    "original container, do not freeze unless the label says so, and "
                    "check the temperature if power is out."
                ),
                "freezer": (
                    "Store in the freezer only if the label directs it. Keep it in the "
                    "original container and follow label directions if power is out."
                ),
                "protect_light": (
                    "Keep it in the original container and away from light, heat, "
                    "moisture and extreme cold."
                ),
                "other": (
                    "Follow the storage instructions on the label or ask a pharmacist. "
                    "Do not leave it in a car in summer or winter."
                ),
            }.get(storage, STORAGE_LABELS["other"])
            out.append(
                _safety(
                    title=f"Storage: {label}",
                    kind="storage",
                    level="warning",
                    med_id=med["id"],
                    why=(
                        "Medicines that are not stored properly may not work as well "
                        "or may cause harm, even if they are not expired. Children are "
                        "at risk from accidental poisoning."
                    ),
                    recognize=(
                        f"{med['name']} is marked for {label}. Check the label if the "
                        "medicine was left in a hot or cold place or is within reach of a child."
                    ),
                    safe_procedure=(
                        procedure_parts
                        + " Do not leave it in a car in summer or winter."
                        + " Keep all medicines up and away from children."
                    ),
                    stop_and_get_help=(
                        "Ask a pharmacist or health care professional if you are unsure "
                        "how to store a medicine. For a child who swallowed medicine or "
                        "suspected poisoning, call Poison Help and local emergency "
                        "services if the person is not breathing or is seriously ill."
                    ),
                )
            )
            if med.get("expiry_date") and date.fromisoformat(med["expiry_date"]) < today:
                out.append(
                    _safety(
                        title="Expired medicine in storage",
                        kind="expired_storage",
                        level="warning",
                        med_id=med["id"],
                        why=(
                            f"{med['name']} is past its owner-entered expiration date "
                            f"({med['expiry_date']})."
                        ),
                        recognize="Expiration date before today.",
                        safe_procedure=(
                            "Keep it away from children. Ask a pharmacist about safe "
                            "disposal or replacement. Do not use it unless a pharmacist "
                            "or prescriber says it is safe for your situation."
                        ),
                        stop_and_get_help=(
                            "Ask your pharmacist or clinician about a replacement. For "
                            "suspected poisoning, call Poison Help."
                        ),
                    )
                )
        return out

    def status(self) -> Dict[str, Any]:
        state = _load_state(self.root)
        today = _today(self.clock)
        items = [self._forecast_item(med, today) for med in state["meds"]]
        alert_count = sum(len(item["alerts"]) for item in items)
        return {
            "count": len(state["meds"]),
            "meds": [dict(med) for med in state["meds"]],
            "today": today.isoformat(),
            "alerts": alert_count,
            "messages_sent": 0,
            "privacy_note": PRIVACY_NOTE,
            "limits": LIMITS,
            "note": "OffGrid does not order refills or contact a pharmacy.",
            "safety": safety_block(),
        }

    def safety(self) -> Dict[str, Any]:
        return safety_block()

    def sources(self) -> List[Dict[str, str]]:
        return source_records(_SAFETY_SOURCE_IDS)


def format_med(med: Mapping[str, Any]) -> str:
    lines = [f"{med.get('name', 'Medicine')} [{med.get('id', '')}]"]
    if med.get("dose"):
        lines.append(f"  Dose on label: {med['dose']}")
    lines.append(
        f"  Supply: {med.get('quantity', 0):g} {med.get('unit', 'pills')}; "
        f"{med.get('times_per_day', 1)} time(s) per day"
    )
    if med.get("days_left") is not None:
        lines.append(
            f"  Estimated days left: {med.get('days_left')} (run-out around {med.get('run_out_date')})"
        )
    if med.get("refill_date"):
        lines.append(f"  Refill date on file: {med['refill_date']}")
    if med.get("expiry_date"):
        lines.append(f"  Expiry date on file: {med['expiry_date']}")
    lines.append(f"  Storage: {STORAGE_LABELS.get(str(med.get('storage')), STORAGE_LABELS['other'])}")
    if med.get("note"):
        lines.append(f"  Note: {med['note']}")
    return "\n".join(lines)


def format_forecast(data: Mapping[str, Any]) -> str:
    lines = [f"Medication forecast for {data.get('today', '')}"]
    items = data.get("items") or []
    if not items:
        lines.append("No medicines are saved.")
    else:
        for item in items:
            lines.append("")
            lines.append(format_med(item))
            for alert in item.get("alerts") or []:
                lines.append(f"  ALERT [{alert.get('level', 'notice')}] {alert.get('title', '')}: {alert.get('why', '')}")
                lines.append(f"    Do: {alert.get('safe_procedure', '')}")
                lines.append(f"    Stop and get help: {alert.get('stop_and_get_help', '')}")
    lines.append("")
    lines.append(str(data.get("note", "")))
    lines.append(
        "This is a local reminder and estimate, not medical advice. OffGrid does "
        "not order refills, contact a pharmacy or send alerts automatically."
    )
    return "\n".join(lines)


def format_storage(rows: Sequence[Mapping[str, Any]]) -> str:
    if not rows:
        print_text = "No medicines are saved, so there are no storage warnings."
        return print_text
    lines: List[str] = []
    for row in rows:
        lines.append(f"- {row.get('title', 'Storage warning')}")
        lines.append(f"  Why: {row.get('why', '')}")
        lines.append(f"  Recognize: {row.get('recognize', '')}")
        lines.append(f"  Safe procedure: {row.get('safe_procedure', '')}")
        lines.append(f"  Stop and get help: {row.get('stop_and_get_help', '')}")
    return "\n".join(lines)


def format_status(data: Mapping[str, Any]) -> str:
    lines = [
        f"Medicines saved: {data.get('count', 0)}",
        f"Forecast alerts today: {data.get('alerts', 0)}",
        f"Privacy: {data.get('privacy_note', PRIVACY_NOTE)}",
        f"Limits: {data.get('limits', LIMITS)}",
    ]
    return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "add",
            "list",
            "show",
            "take",
            "forecast",
            "storage",
            "status",
            "safety",
            "sources",
        ],
        help="add, list, show, take, forecast, storage, status, safety or sources (default status)",
    )
    parser.add_argument("value", nargs="?", default="", help="medicine id or name, or medicine name for add")
    parser.add_argument("--med", default="", help="medicine id or name")
    parser.add_argument("--name", default="", help="medicine name")
    parser.add_argument("--dose", default="", help="dose text from the label")
    parser.add_argument("--times-per-day", dest="times_per_day", type=int, default=1, help="owner-entered doses per day (default 1)")
    parser.add_argument("--quantity", type=float, default=30.0, help="remaining supply (default 30)")
    parser.add_argument("--amount", type=float, default=1.0, help="amount to subtract in take (default 1)")
    parser.add_argument("--unit", default="pills", help="unit label (default pills)")
    parser.add_argument("--refill-date", dest="refill_date", default="", help="refill date YYYY-MM-DD")
    parser.add_argument("--expiry-date", dest="expiry_date", default="", help="expiry date YYYY-MM-DD")
    parser.add_argument("--storage", default="room", help="room, cool_dry, refrigerate, freezer, protect_light or other")
    parser.add_argument("--lead-days", dest="lead_days", type=int, default=7, help="refill planning lead days (1-120, default 7)")
    parser.add_argument("--today", default="", help="forecast date YYYY-MM-DD (default today)")
    parser.add_argument("--at", default="", help="take: time the owner recorded the dose")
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
    tracker = MedTracker(workspace)
    try:
        if action == "add":
            med = tracker.add_med(
                getattr(args, "name", "") or value,
                dose=getattr(args, "dose", ""),
                times_per_day=getattr(args, "times_per_day", 1),
                quantity=getattr(args, "quantity", 30.0),
                unit=getattr(args, "unit", "pills"),
                refill_date=getattr(args, "refill_date", ""),
                expiry_date=getattr(args, "expiry_date", ""),
                storage=getattr(args, "storage", "room"),
                lead_days=getattr(args, "lead_days", 7),
                note=getattr(args, "note", ""),
            )
            if as_json:
                _print_json({"ok": True, "med": med, **med})
            else:
                print(format_med(med))
                print("Medicine reminder saved locally.")
            return 0
        if action == "list":
            rows = tracker.list_meds()
            if as_json:
                _print_json({"meds": rows, "count": len(rows), "privacy_note": PRIVACY_NOTE})
            elif not rows:
                print("No medicines are saved.")
            else:
                for med in rows:
                    print(format_med(med))
                    print("")
            return 0
        if action == "show":
            ref = getattr(args, "med", "") or value
            med = tracker.show_med(ref)
            if as_json:
                _print_json({"ok": True, "med": med, **med})
            else:
                print(format_med(med))
                for alert in med.get("alerts") or []:
                    print(f"  ALERT [{alert.get('level')}] {alert.get('title')}: {alert.get('why')}")
            return 0
        if action == "take":
            ref = getattr(args, "med", "") or value
            med = tracker.take(ref, amount=getattr(args, "amount", 1.0), at=getattr(args, "at", ""))
            if as_json:
                _print_json({"ok": True, "med": med, **med})
            else:
                print(format_med(med))
                print(med["note"])
            return 0
        if action == "forecast":
            data = tracker.forecast(today=getattr(args, "today", "") or None)
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(format_forecast(data))
            return 1 if data.get("has_warning") else 0
        if action == "storage":
            ref = getattr(args, "med", "") or value
            rows = tracker.storage_warnings(ref or None)
            if as_json:
                _print_json({"ok": True, "warnings": rows, "privacy_note": PRIVACY_NOTE})
            else:
                print(format_storage(rows))
            return 0
        if action == "safety":
            data = tracker.safety()
            if as_json:
                _print_json(data)
            else:
                print("Medication safety")
                print("Why: " + data["why"])
                print("Recognize: " + data["recognize"])
                print("Safe procedure: " + data["safe_procedure"])
                print("Stop and get help: " + data["stop_and_get_help"])
                print("Sources: " + ", ".join(row["title"] for row in data["sources"]))
                print(data["privacy_note"])
            return 0
        if action == "sources":
            rows = tracker.sources()
            if as_json:
                _print_json({"sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
                    print(f"  {row['supports']}")
            return 0
        data = tracker.status()
        if as_json:
            _print_json({"ok": True, **data})
        else:
            print(format_status(data))
        return 0
    except (MedsError, OSError) as exc:
        if as_json:
            _print_json({"ok": False, "error": str(exc)})
        else:
            print(f"Medication reminder could not finish: {exc}")
        return 2


__all__ = [
    "EXPIRES_SOON_DAYS",
    "LIMITS",
    "MAX_MEDS",
    "MedsError",
    "MedTracker",
    "PRIVACY_NOTE",
    "STORAGES",
    "STORAGE_LABELS",
    "add_arguments",
    "format_forecast",
    "format_med",
    "format_status",
    "format_storage",
    "handle_cli",
    "safety_block",
]
