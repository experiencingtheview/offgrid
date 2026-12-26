"""Community fridge, freezer and pantry commons with local food-safety notes.

The commons is a shared local list of cold and dry storage units, their
temperature readings, power-outage timing and the food inside.  It runs on one
machine with no network, account, telemetry or cloud sync.  Sharing the device
with other people is a local choice; the notes are stored unencrypted.

Honest limits
-------------
* OffGrid does not inspect food and cannot guarantee any food is safe.
* Food safety is owner-recorded.  Temperature limits and outage windows come
  from USDA FSIS and Ready.gov guidance.
* OffGrid does not set prices, take payment or manage money.  A claim is only
  a record of who took what.
* Lists are bounded, but items and claim history are not silently deleted.
* Pantry items are not temperature controlled, so this tool makes no cooling
  claim for a pantry.

Key food-safety facts cited from official sources
-------------------------------------------------
* A refrigerator should be at 40 F or below; a freezer at 0 F or below.
* Keep doors closed during a power outage.  A refrigerator keeps food safe for
  up to 4 hours; a full freezer about 48 hours and a half-full freezer about
  24 hours.
* Transfer food to a cooler with ice to keep it at 40 F or below.
* Foods held above 40 F for more than 2 hours should not be consumed.
* When in doubt, throw it out.  Keep appliance thermometers in both units.
"""

from __future__ import annotations

import argparse
import json
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .field_log import FieldLogError, record as log_record
from .field_sources import source_records
from .private_state import (
    parse_iso_stamp,
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "commons.json"
SCHEMA_VERSION = 1
MAX_UNITS = 60
MAX_ITEMS = 1000
MAX_CLAIMS = 500
MAX_ALERTS = 200
MAX_NAME = 120
MAX_TEXT = 500
MAX_UNIT_LABEL = 40

UNIT_KINDS = ("fridge", "freezer", "pantry")
UNIT_LABELS = {"fridge": "Fridge", "freezer": "Freezer", "pantry": "Pantry"}

FRIDGE_SAFE_F = 40.0
FREEZER_SAFE_F = 0.0
FRIDGE_OUTAGE_HOURS = 4.0
FREEZER_FULL_HOURS = 48.0
FREEZER_HALF_HOURS = 24.0
TWO_HOURS_MINUTES = 120.0

LIMITS = (
    "OffGrid does not inspect food and cannot guarantee food is safe. Food "
    "safety readings and claims are owner-recorded. This tool does not set "
    "prices, take payment or manage money. Data stays local and unencrypted; "
    "share this device only with people you trust. No cloud sync or account."
)

PRIVACY_NOTE = (
    "Commons units, food notes and claims stay on this machine and are not "
    "uploaded or synced. The file is stored unencrypted, so keep the device "
    "private and share it only with people you trust."
)

FOOD_SAFETY_NOTE = (
    "Keep appliance thermometers in the fridge and freezer. Keep the fridge "
    "at 40 F or below and the freezer at 0 F or below. Keep doors closed in a "
    "power outage: fridge food is safe up to 4 hours, a full freezer about "
    "48 hours and a half-full freezer about 24 hours. Transfer food to a "
    "cooler with ice to keep it at 40 F or below. Foods held above 40 F for "
    "more than 2 hours should not be consumed. When in doubt, throw it out."
)

_SOURCE_IDS: Tuple[str, ...] = (
    "fsis-food-safety",
    "ready-power-outages",
    "cdc-co",
    "nws-heat",
    "ready-water",
    "ready-plan",
)


class CommonsError(ValueError):
    """A plain-language commons input problem that the owner can fix."""


class CommonsRefused(CommonsError):
    """An owner action was refused, such as taking more than is available."""


def _clean(value: Any, limit: int = MAX_TEXT) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())[:limit]


def _text(value: Any, label: str, *, required: bool = False, limit: int = MAX_NAME) -> str:
    text = _clean(value, limit)
    if required and not text:
        raise CommonsError(f"{label} cannot be empty")
    return text


def _number(
    value: Any,
    label: str,
    *,
    minimum: float = 0.0,
    maximum: float = 1_000_000.0,
) -> float:
    if isinstance(value, bool):
        raise CommonsError(f"{label} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise CommonsError(f"{label} must be a number") from None
    if number != number or number < minimum or number > maximum:
        raise CommonsError(f"{label} must be between {minimum:g} and {maximum:g}")
    return round(number, 3)


def _stamp(clock: Optional[Callable[[], float]] = None, at: Any = None) -> str:
    parsed = parse_iso_stamp(at)
    if parsed is not None:
        return utc_stamp(lambda: parsed)
    return utc_stamp(clock)


def _seconds(clock: Optional[Callable[[], float]] = None, at: Any = None) -> float:
    parsed = parse_iso_stamp(at)
    if parsed is not None:
        return parsed
    if callable(clock):
        try:
            return float(clock())
        except Exception:  # noqa: BLE001 - fall back to wall clock
            pass
    return time.time()


def _state_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _empty_state() -> Dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "units": [],
        "items": [],
        "claims": [],
        "alerts": [],
        "updated_at": "",
    }


def _normalize_unit(row: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(row, Mapping):
        return None
    ident = _clean(row.get("id"), 64)
    name = _clean(row.get("name"), MAX_NAME)
    kind = _clean(row.get("kind"), 20).lower()
    if not ident or not name or kind not in UNIT_KINDS:
        return None
    temp = row.get("last_temp_f")
    try:
        temp_value = None if temp is None else round(float(temp), 3)
    except (TypeError, ValueError):
        temp_value = None
    return {
        "id": ident,
        "name": name,
        "kind": kind,
        "location": _clean(row.get("location"), 160),
        "note": _clean(row.get("note"), MAX_TEXT),
        "last_temp_f": temp_value,
        "last_temp_at": _clean(row.get("last_temp_at"), 40),
        "power_out_since": _clean(row.get("power_out_since"), 40),
        "added_at": _clean(row.get("added_at"), 40),
    }


def _normalize_item(row: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(row, Mapping):
        return None
    ident = _clean(row.get("id"), 64)
    unit_id = _clean(row.get("unit_id"), 64)
    name = _clean(row.get("name"), MAX_NAME)
    if not ident or not unit_id or not name:
        return None
    try:
        quantity = round(max(0.0, float(row.get("quantity") or 0.0)), 3)
    except (TypeError, ValueError):
        quantity = 0.0
    return {
        "id": ident,
        "unit_id": unit_id,
        "name": name,
        "quantity": quantity,
        "unit_label": _clean(row.get("unit_label"), MAX_UNIT_LABEL) or "servings",
        "owner": _clean(row.get("owner"), MAX_NAME),
        "use_by": _clean(row.get("use_by"), 40),
        "note": _clean(row.get("note"), MAX_TEXT),
        "added_at": _clean(row.get("added_at"), 40),
    }


def _normalize_claim(row: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(row, Mapping):
        return None
    item_id = _clean(row.get("item_id"), 64)
    who = _clean(row.get("who"), MAX_NAME)
    if not item_id or not who:
        return None
    try:
        quantity = round(max(0.0, float(row.get("quantity") or 0.0)), 3)
    except (TypeError, ValueError):
        quantity = 0.0
    return {
        "id": _clean(row.get("id"), 64) or uuid.uuid4().hex[:12],
        "item_id": item_id,
        "name": _clean(row.get("name"), MAX_NAME),
        "who": who,
        "quantity": quantity,
        "at": _clean(row.get("at"), 40),
        "note": _clean(row.get("note"), MAX_TEXT),
    }


def _load_state(root: Path) -> Dict[str, Any]:
    raw = read_private_json(root, _state_path(root))
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    units = raw.get("units") if isinstance(raw.get("units"), list) else []
    state["units"] = [row for row in (_normalize_unit(item) for item in units[:MAX_UNITS]) if row]
    items = raw.get("items") if isinstance(raw.get("items"), list) else []
    state["items"] = [row for row in (_normalize_item(item) for item in items[-MAX_ITEMS:]) if row]
    claims = raw.get("claims") if isinstance(raw.get("claims"), list) else []
    state["claims"] = [row for row in (_normalize_claim(item) for item in claims[-MAX_CLAIMS:]) if row]
    alerts = raw.get("alerts") if isinstance(raw.get("alerts"), list) else []
    state["alerts"] = [dict(item) for item in alerts[-MAX_ALERTS:] if isinstance(item, Mapping)]
    state["updated_at"] = _clean(raw.get("updated_at"), 40)
    return state


def _save_state(root: Path, state: Mapping[str, Any]) -> None:
    path = _state_path(root)
    if not safe_state_path(root, path):
        raise CommonsError("the commons state path is not safe to write")
    payload = dict(state)
    payload["version"] = SCHEMA_VERSION
    write_private_json(
        root,
        path,
        payload,
        error_cls=CommonsError,
        invalid_message="the commons state path is not safe to write",
        failure_prefix="the commons state could not be saved",
    )


def _source_list() -> List[Dict[str, str]]:
    return source_records(_SOURCE_IDS)


def _block(
    hazard: str,
    why: str,
    recognize: str,
    safe_procedure: str,
    stop_and_get_help: str,
    source_ids: Sequence[str],
) -> Dict[str, Any]:
    return {
        "hazard": hazard,
        "why": why,
        "recognize": recognize,
        "safe_procedure": safe_procedure,
        "stop_and_get_help": stop_and_get_help,
        "sources": source_records(source_ids),
    }


def general_safety() -> Dict[str, Any]:
    """Complete food-safety block for shared cold storage."""
    return _block(
        "Food spoilage in shared cold storage",
        (
            "Bacteria grow rapidly in the 40 F to 140 F danger zone. A power "
            "cut, a warm fridge or a freezer above 0 F can let food spoil "
            "without a visible change in smell or look."
        ),
        (
            "A fridge thermometer above 40 F, a freezer above 0 F, doors left "
            "open, an outage longer than the safe window, or food that feels "
            "warm or looks or smells odd."
        ),
        (
            "Keep an appliance thermometer in the fridge and freezer. Keep the "
            "fridge at 40 F or below and the freezer at 0 F or below. Keep "
            "doors closed during an outage. A fridge keeps food safe up to 4 "
            "hours; a full freezer about 48 hours and a half-full freezer about "
            "24 hours. Transfer food to a cooler with ice to keep it at 40 F or "
            "below. Foods held above 40 F for more than 2 hours should not be "
            "consumed. When in doubt, throw it out. Record the reading and tell "
            "the other people who use the commons."
        ),
        (
            "Do not eat suspect food. Throw it out when in doubt. Call your "
            "local health department for local food rules or foodborne illness "
            "concerns. Call local emergency services for severe symptoms such "
            "as trouble breathing, confusion or fainting."
        ),
        ("fsis-food-safety", "ready-power-outages"),
    )


def _temp_safety(level: str, *, kind: str, temp_f: float) -> Dict[str, Any]:
    safe_limit = FRIDGE_SAFE_F if kind == "fridge" else FREEZER_SAFE_F
    label = UNIT_LABELS.get(kind, kind)
    if kind == "fridge":
        why = (
            "A refrigerator above 40 F lets bacteria grow in food. Food held "
            "above 40 F for more than 2 hours should not be consumed."
        )
        recognize = (
            f"The fridge thermometer reads {temp_f:g} F, above the 40 F safe "
            "limit. A warm fridge, a door left open or a power cut can cause this."
        )
    else:
        why = (
            "A freezer above 0 F can let frozen food thaw and spoil even if it "
            "still looks cold."
        )
        recognize = (
            f"The freezer thermometer reads {temp_f:g} F, above the 0 F safe "
            "limit. A door left open, a warm room or a power cut can cause this."
        )
    procedure = (
        "Close the doors. Check the appliance thermometer again. Move food to "
        "a cooler with ice if it can stay at 40 F or below. Throw out food "
        f"that has been above 40 F for more than 2 hours or when in doubt."
    )
    return _block(
        f"{label} above safe temperature",
        why,
        recognize,
        procedure,
        (
            "Do not eat suspect food. Throw it out when in doubt. Call your "
            "local health department for local food rules. Call local "
            "emergency services for severe symptoms."
        ),
        ("fsis-food-safety", "ready-power-outages"),
    )


def _outage_safety(
    level: str,
    *,
    kind: str,
    hours: float,
    window: float,
    full: bool,
) -> Dict[str, Any]:
    label = UNIT_LABELS.get(kind, kind)
    if kind == "fridge":
        why = (
            "A closed refrigerator keeps food safe for up to 4 hours without "
            "power. After that, food may enter the danger zone and spoil. "
            "Foods held above 40 F for more than 2 hours should not be consumed."
        )
        recognize = (
            f"The fridge was without power for {hours:g} hours, longer than "
            "the 4 hour safe window."
        )
        procedure = (
            "Keep the doors closed while power is out. Transfer food to a "
            "cooler with ice to keep it at 40 F or below. After the safe time "
            "window, throw out perishable food that could not be kept cold. "
            "When in doubt, throw it out."
        )
    else:
        window_text = "48 hours when full" if full else "24 hours when half full"
        why = (
            "A closed freezer keeps food safe for about 48 hours when full and "
            "about 24 hours when half full without power."
        )
        recognize = (
            f"The freezer was without power for {hours:g} hours, longer than "
            f"the safe window of {window:g} hours ({window_text})."
        )
        procedure = (
            "Keep the freezer door closed while power is out. Transfer food to "
            "a cooler with ice to keep it at 40 F or below. Discard perishable "
            "food after the safe time window if it could not be kept cold. "
            "When in doubt, throw it out."
        )
    return _block(
        f"{label} outage longer than the safe window",
        why,
        recognize,
        procedure,
        (
            "Do not eat suspect food. Throw it out when in doubt. Call your "
            "local health department for local food rules. Call local "
            "emergency services for severe symptoms."
        ),
        ("fsis-food-safety", "ready-power-outages"),
    )


class FoodCommons:
    """Local shared fridge, freezer and pantry commons."""

    def __init__(self, root: Any, *, clock: Optional[Callable[[], float]] = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    # -- internals ---------------------------------------------------------
    def _now_seconds(self, at: Any = None) -> float:
        return _seconds(self.clock, at)

    def _now(self, at: Any = None) -> str:
        return _stamp(self.clock, at)

    def _log(self, category: str, title: str, detail: str = "", meta: Any = None) -> None:
        try:
            log_record(
                self.root,
                category,
                "commons",
                title,
                detail,
                meta=meta,
                clock=self.clock,
            )
        except FieldLogError:
            pass

    def _find_unit(self, state: Mapping[str, Any], ref: Any) -> Dict[str, Any]:
        text = _clean(ref, 64)
        if not text:
            raise CommonsError("choose a unit id or name")
        for unit in state["units"]:
            if unit["id"] == text:
                return unit
        folded = text.casefold()
        for unit in state["units"]:
            if unit["name"].casefold() == folded:
                return unit
        raise CommonsError(f"No commons unit with id or name {text!r} is saved")

    def _find_item(self, state: Mapping[str, Any], ref: Any) -> Dict[str, Any]:
        text = _clean(ref, 64)
        if not text:
            raise CommonsError("choose an item id")
        for item in state["items"]:
            if item["id"] == text:
                return item
        raise CommonsError(f"No commons item with id {text!r} is saved")

    def _append_alert(self, state: Dict[str, Any], alert: Mapping[str, Any]) -> None:
        alerts = list(state.get("alerts") or [])
        alerts.append(dict(alert))
        state["alerts"] = alerts[-MAX_ALERTS:]

    def _save(self, state: Dict[str, Any], *, at: Any = None) -> None:
        state["updated_at"] = self._now(at)
        _save_state(self.root, state)

    # -- units -------------------------------------------------------------
    def add_unit(
        self,
        name: Any,
        kind: Any = "fridge",
        *,
        location: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        clean_name = _text(name, "unit name", required=True)
        clean_kind = _clean(kind, 20).lower()
        if clean_kind not in UNIT_KINDS:
            raise CommonsError("unit kind must be fridge, freezer or pantry")
        state = _load_state(self.root)
        if len(state["units"]) >= MAX_UNITS:
            raise CommonsRefused(
                f"The commons already has the maximum of {MAX_UNITS} units. "
                "Do not delete someone else's unit; use a new workspace for a "
                "separate commons."
            )
        now = self._now()
        unit = {
            "id": uuid.uuid4().hex[:10],
            "name": clean_name,
            "kind": clean_kind,
            "location": _clean(location, 160),
            "note": _clean(note, MAX_TEXT),
            "last_temp_f": None,
            "last_temp_at": "",
            "power_out_since": "",
            "added_at": now,
        }
        state["units"].append(unit)
        self._save(state, at=now)
        self._log(
            "action",
            f"Added commons {clean_kind} unit",
            f"{clean_name} was added to the local commons.",
            {"unit_id": unit["id"], "kind": clean_kind},
        )
        return dict(unit)

    def list_units(self) -> List[Dict[str, Any]]:
        return [dict(unit) for unit in _load_state(self.root)["units"]]

    def show_unit(self, ref: Any) -> Dict[str, Any]:
        return dict(self._find_unit(_load_state(self.root), ref))

    # -- temperature and power --------------------------------------------
    def log_temp(
        self,
        unit_ref: Any,
        temp_f: Any,
        *,
        at: Any = None,
        door_open_minutes: Any = 0.0,
    ) -> Dict[str, Any]:
        temp = _number(temp_f, "temperature in F", minimum=-40.0, maximum=140.0)
        opened = _number(
            door_open_minutes,
            "door open minutes",
            minimum=0.0,
            maximum=1440.0,
        )
        state = _load_state(self.root)
        unit = self._find_unit(state, unit_ref)
        stamp = self._now(at)
        unit["last_temp_f"] = temp
        unit["last_temp_at"] = stamp
        kind = unit["kind"]
        alerts: List[Dict[str, Any]] = []
        if kind == "pantry":
            status = "not_applicable"
            message = (
                "Pantry is not temperature controlled. The reading was saved, "
                "but this tool makes no food-safety claim for a pantry."
            )
            safety = general_safety()
        else:
            safe_limit = FRIDGE_SAFE_F if kind == "fridge" else FREEZER_SAFE_F
            label = UNIT_LABELS[kind]
            if temp <= safe_limit:
                status = "safe"
                message = f"{label} is at {temp:g} F, within the {safe_limit:g} F limit."
                safety = general_safety()
            else:
                level = "warning"
                if kind == "fridge" and opened > TWO_HOURS_MINUTES:
                    level = "critical"
                status = level
                safety = _temp_safety(level, kind=kind, temp_f=temp)
                alert = {
                    "id": uuid.uuid4().hex[:10],
                    "type": "temperature",
                    "level": level,
                    "unit_id": unit["id"],
                    "unit_name": unit["name"],
                    "kind": kind,
                    "temp_f": temp,
                    "safe_limit_f": safe_limit,
                    "door_open_minutes": opened,
                    "at": stamp,
                    "message": (
                        f"{label} {unit['name']} reads {temp:g} F, above the "
                        f"{safe_limit:g} F safe limit."
                    ),
                    **safety,
                }
                alerts.append(alert)
                self._append_alert(state, alert)
                message = (
                    alert["message"]
                    + " Close the doors and check the food. When in doubt, throw it out."
                )
        self._save(state, at=stamp)
        if alerts:
            self._log(
                "alert",
                f"Commons {kind} temperature alert",
                alerts[0]["message"],
                {"unit_id": unit["id"], "temp_f": temp, "level": alerts[0]["level"]},
            )
        return {
            "unit": dict(unit),
            "reading": {
                "unit_id": unit["id"],
                "temp_f": temp,
                "at": stamp,
                "door_open_minutes": opened,
            },
            "status": status,
            "safe_limit_f": (
                None if kind == "pantry" else (FRIDGE_SAFE_F if kind == "fridge" else FREEZER_SAFE_F)
            ),
            "alerts": alerts,
            "safety": safety,
            "message": message,
        }

    def log_power_out(self, unit_ref: Any, *, at: Any = None) -> Dict[str, Any]:
        state = _load_state(self.root)
        unit = self._find_unit(state, unit_ref)
        stamp = self._now(at)
        if unit["power_out_since"]:
            stale = unit["power_out_since"]
            raise CommonsError(
                f"Power outage was already logged for this unit at {stale}. "
                "Log power back before starting a new outage."
            )
        unit["power_out_since"] = stamp
        self._save(state, at=stamp)
        self._log(
            "decision",
            "Commons power outage started",
            f"{unit['name']}: keep doors closed and watch the time.",
            {"unit_id": unit["id"], "at": stamp},
        )
        return {
            "unit": dict(unit),
            "message": (
                f"Power outage logged for {unit['name']} at {stamp}. Keep doors "
                "closed. Log power back when it returns."
            ),
            "safety": general_safety(),
        }

    def log_power_back(
        self,
        unit_ref: Any,
        *,
        hours: Any = None,
        at: Any = None,
        full: bool = True,
    ) -> Dict[str, Any]:
        state = _load_state(self.root)
        unit = self._find_unit(state, unit_ref)
        stamp = self._now(at)
        if hours is not None:
            duration = _number(hours, "outage hours", minimum=0.0, maximum=24.0 * 365.0)
        else:
            started = unit.get("power_out_since") or ""
            if not started:
                raise CommonsError(
                    "No power outage start is logged for this unit. Use "
                    "--hours to give the outage length, or log power-out first."
                )
            start_sec = parse_iso_stamp(started)
            end_sec = parse_iso_stamp(stamp)
            if start_sec is None or end_sec is None:
                raise CommonsError(
                    "The outage start or end time is not a valid time. Use "
                    "--hours to give the outage length."
                )
            duration = round(max(0.0, (end_sec - start_sec) / 3600.0), 3)
        unit["power_out_since"] = ""
        kind = unit["kind"]
        safety = general_safety()
        alert: Optional[Dict[str, Any]] = None
        if kind == "pantry":
            window: Optional[float] = None
            within = True
            message = (
                "Power back logged. Pantry is not temperature controlled, so "
                "this tool makes no cooling-window claim for a pantry."
            )
        elif kind == "fridge":
            window = FRIDGE_OUTAGE_HOURS
            within = duration <= FRIDGE_OUTAGE_HOURS
            if within:
                message = (
                    f"Fridge was out for {duration:g} hours, within the 4 hour "
                    "safe window. Check the thermometer and keep doors closed."
                )
            else:
                safety = _outage_safety(
                    "critical", kind=kind, hours=duration, window=window, full=full
                )
                alert = {
                    "id": uuid.uuid4().hex[:10],
                    "type": "power_outage",
                    "level": "critical",
                    "unit_id": unit["id"],
                    "unit_name": unit["name"],
                    "kind": kind,
                    "hours": duration,
                    "safe_window_hours": window,
                    "at": stamp,
                    "message": (
                        f"Fridge {unit['name']} was out for {duration:g} hours, "
                        "longer than the 4 hour safe window."
                    ),
                    **safety,
                }
                message = alert["message"] + " Throw out perishable food that could not be kept cold."
        else:
            window = FREEZER_FULL_HOURS if full else FREEZER_HALF_HOURS
            within = duration <= window
            fill = "full" if full else "half full"
            if within:
                message = (
                    f"Freezer was out for {duration:g} hours, within the "
                    f"{window:g} hour safe window for a {fill} freezer. Check "
                    "the thermometer before using the food."
                )
            else:
                safety = _outage_safety(
                    "warning", kind=kind, hours=duration, window=window, full=full
                )
                alert = {
                    "id": uuid.uuid4().hex[:10],
                    "type": "power_outage",
                    "level": "warning",
                    "unit_id": unit["id"],
                    "unit_name": unit["name"],
                    "kind": kind,
                    "hours": duration,
                    "safe_window_hours": window,
                    "full": bool(full),
                    "at": stamp,
                    "message": (
                        f"Freezer {unit['name']} was out for {duration:g} hours, "
                        f"longer than the {window:g} hour safe window for a {fill} freezer."
                    ),
                    **safety,
                }
                message = alert["message"] + " Discard perishable food that could not be kept cold."
        if alert is not None:
            self._append_alert(state, alert)
        self._save(state, at=stamp)
        if alert is not None:
            self._log(
                "alert",
                "Commons power outage exceeded safe window",
                alert["message"],
                {"unit_id": unit["id"], "hours": duration, "kind": kind},
            )
        return {
            "unit": dict(unit),
            "unit_id": unit["id"],
            "kind": kind,
            "hours": duration,
            "safe_window_hours": window,
            "within_window": within,
            "full": bool(full) if kind == "freezer" else None,
            "alert": alert,
            "message": message,
            "safety": safety,
        }

    # -- items and claims --------------------------------------------------
    def add_item(
        self,
        unit_ref: Any,
        name: Any,
        quantity: Any,
        *,
        unit_label: Any = "servings",
        owner: Any = "",
        use_by: Any = "",
        note: Any = "",
        at: Any = None,
    ) -> Dict[str, Any]:
        state = _load_state(self.root)
        unit = self._find_unit(state, unit_ref)
        clean_name = _text(name, "item name", required=True)
        amount = _number(quantity, "quantity", minimum=0.1, maximum=10000.0)
        if len(state["items"]) >= MAX_ITEMS:
            raise CommonsRefused(
                f"The commons already has the maximum of {MAX_ITEMS} items. "
                "No item was deleted; use a new workspace for a separate commons."
            )
        stamp = self._now(at)
        item = {
            "id": uuid.uuid4().hex[:10],
            "unit_id": unit["id"],
            "name": clean_name,
            "quantity": amount,
            "unit_label": _clean(unit_label, MAX_UNIT_LABEL) or "servings",
            "owner": _clean(owner, MAX_NAME),
            "use_by": _clean(use_by, 40),
            "note": _clean(note, MAX_TEXT),
            "added_at": stamp,
        }
        state["items"].append(item)
        self._save(state, at=stamp)
        self._log(
            "action",
            "Added food to the commons",
            f"{clean_name} ({amount:g} {item['unit_label']}) in {unit['name']}.",
            {"item_id": item["id"], "unit_id": unit["id"]},
        )
        return dict(item)

    def list_items(self, unit_ref: Any = "") -> List[Dict[str, Any]]:
        state = _load_state(self.root)
        unit_id = ""
        if _clean(unit_ref):
            unit_id = self._find_unit(state, unit_ref)["id"]
        rows = [
            dict(item)
            for item in state["items"]
            if not unit_id or item["unit_id"] == unit_id
        ]
        return rows

    def show_item(self, item_ref: Any) -> Dict[str, Any]:
        return dict(self._find_item(_load_state(self.root), item_ref))

    def take_item(
        self,
        item_ref: Any,
        who: Any,
        quantity: Any,
        *,
        at: Any = None,
        note: Any = "",
    ) -> Dict[str, Any]:
        taker = _text(who, "who", required=True)
        amount = _number(quantity, "quantity", minimum=0.1, maximum=10000.0)
        state = _load_state(self.root)
        item = self._find_item(state, item_ref)
        available = float(item.get("quantity") or 0.0)
        if amount > available + 1e-9:
            raise CommonsRefused(
                f"Only {available:g} {item['unit_label']} of {item['name']} is "
                "available. The claim was refused."
            )
        stamp = self._now(at)
        item["quantity"] = round(max(0.0, available - amount), 3)
        claim = {
            "id": uuid.uuid4().hex[:12],
            "item_id": item["id"],
            "name": item["name"],
            "who": taker,
            "quantity": amount,
            "at": stamp,
            "note": _clean(note, MAX_TEXT),
        }
        claims = list(state.get("claims") or [])
        claims.append(claim)
        state["claims"] = claims[-MAX_CLAIMS:]
        self._save(state, at=stamp)
        self._log(
            "action",
            "Food taken from the commons",
            f"{taker} took {amount:g} {item['unit_label']} of {item['name']}.",
            {"item_id": item["id"], "claim_id": claim["id"]},
        )
        return {
            "item": dict(item),
            "claim": dict(claim),
            "message": (
                f"Recorded {taker} taking {amount:g} {item['unit_label']} of "
                f"{item['name']}. {item['quantity']:g} left. No payment was taken."
            ),
        }

    # -- reads -------------------------------------------------------------
    def alerts(self, limit: int = 50) -> List[Dict[str, Any]]:
        try:
            count = max(1, int(limit))
        except (TypeError, ValueError):
            count = 50
        return [dict(row) for row in _load_state(self.root)["alerts"][-count:]]

    def status(self) -> Dict[str, Any]:
        state = _load_state(self.root)
        by_kind = {kind: 0 for kind in UNIT_KINDS}
        for unit in state["units"]:
            by_kind[unit["kind"]] = by_kind.get(unit["kind"], 0) + 1
        active_items = [item for item in state["items"] if float(item.get("quantity") or 0.0) > 0]
        return {
            "ok": True,
            "units": len(state["units"]),
            "units_by_kind": by_kind,
            "items": len(state["items"]),
            "items_available": len(active_items),
            "claims": len(state["claims"]),
            "alerts": len(state["alerts"]),
            "recent_alerts": [dict(row) for row in state["alerts"][-5:]],
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "food_safety_note": FOOD_SAFETY_NOTE,
            "safety": general_safety(),
            "updated_at": state.get("updated_at", ""),
        }

    def safety(self) -> Dict[str, Any]:
        return general_safety()

    def sources(self) -> List[Dict[str, str]]:
        return _source_list()


# ---------------------------------------------------------------------------
# formatting
# ---------------------------------------------------------------------------
def format_unit(unit: Mapping[str, Any]) -> str:
    lines = [
        f"Unit {unit.get('id', '')}: {unit.get('name', '')} "
        f"({UNIT_LABELS.get(str(unit.get('kind')), unit.get('kind'))})"
    ]
    if unit.get("location"):
        lines.append(f"  Location: {unit['location']}")
    if unit.get("last_temp_f") is not None:
        lines.append(
            f"  Last temperature: {unit['last_temp_f']:g} F at {unit.get('last_temp_at', '')}"
        )
    else:
        lines.append("  Last temperature: not recorded")
    if unit.get("power_out_since"):
        lines.append(f"  Power outage logged since: {unit['power_out_since']}")
    if unit.get("note"):
        lines.append(f"  Note: {unit['note']}")
    return "\n".join(lines)


def format_item(item: Mapping[str, Any]) -> str:
    lines = [
        f"Item {item.get('id', '')}: {item.get('name', '')} - "
        f"{float(item.get('quantity') or 0.0):g} {item.get('unit_label', 'servings')}"
    ]
    if item.get("owner"):
        lines.append(f"  Owner: {item['owner']}")
    if item.get("use_by"):
        lines.append(f"  Use by: {item['use_by']}")
    if item.get("note"):
        lines.append(f"  Note: {item['note']}")
    return "\n".join(lines)


def format_status(data: Mapping[str, Any]) -> str:
    lines = [
        "Community fridge/freezer commons",
        f"Units: {data.get('units', 0)} "
        f"(fridge {data.get('units_by_kind', {}).get('fridge', 0)}, "
        f"freezer {data.get('units_by_kind', {}).get('freezer', 0)}, "
        f"pantry {data.get('units_by_kind', {}).get('pantry', 0)})",
        f"Items: {data.get('items', 0)} total, {data.get('items_available', 0)} available",
        f"Claims: {data.get('claims', 0)}",
        f"Alerts: {data.get('alerts', 0)}",
        f"Note: {data.get('food_safety_note', FOOD_SAFETY_NOTE)}",
        f"Privacy: {data.get('privacy_note', PRIVACY_NOTE)}",
        f"Limits: {data.get('limits', LIMITS)}",
    ]
    recent = data.get("recent_alerts") or []
    if recent:
        lines.append("Recent alerts:")
        for alert in recent[-5:]:
            lines.append(f"  - {alert.get('message', '')}")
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
            "unit-add",
            "unit-list",
            "unit-show",
            "temp",
            "power-out",
            "power-back",
            "item-add",
            "item-list",
            "item-show",
            "take",
            "status",
            "safety",
            "sources",
        ],
        help="commons action (default: status)",
    )
    parser.add_argument("value", nargs="?", default="", help="unit or item id, or a name")
    parser.add_argument("--unit", default="", help="unit id or name")
    parser.add_argument("--unit-id", dest="unit_id", default="", help="unit id")
    parser.add_argument("--item", default="", help="item id")
    parser.add_argument("--name", default="", help="unit or item name")
    parser.add_argument("--kind", default="fridge", help="unit kind: fridge, freezer or pantry")
    parser.add_argument("--location", default="", help="unit location")
    parser.add_argument("--temp", type=float, default=None, help="temperature in F")
    parser.add_argument("--hours", type=float, default=None, help="power outage hours")
    parser.add_argument(
        "--door-open-minutes",
        dest="door_open_minutes",
        type=float,
        default=0.0,
        help="how long the door was open in minutes",
    )
    parser.add_argument("--full", dest="full", action="store_true", help="freezer is full (default)")
    parser.add_argument(
        "--half-full",
        dest="half_full",
        action="store_true",
        help="freezer is half full",
    )
    parser.add_argument("--quantity", type=float, default=None, help="item quantity")
    parser.add_argument("--unit-label", dest="unit_label", default="servings", help="item unit label")
    parser.add_argument("--owner", default="", help="item owner or donor label")
    parser.add_argument("--use-by", dest="use_by", default="", help="owner use-by date")
    parser.add_argument("--who", default="", help="who is taking the item")
    parser.add_argument("--at", default="", help="ISO time for the reading or log")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def _unit_ref(args: argparse.Namespace, value: str) -> str:
    return (
        str(getattr(args, "unit_id", "") or "").strip()
        or str(getattr(args, "unit", "") or "").strip()
        or value
    )


def _item_ref(args: argparse.Namespace, value: str) -> str:
    return (
        str(getattr(args, "item", "") or "").strip()
        or value
    )


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    commons = FoodCommons(workspace)
    try:
        if action == "sources":
            rows = commons.sources()
            if as_json:
                _print_json({"ok": True, "sources": rows})
            elif not rows:
                print("No safety sources.")
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        if action == "safety":
            block = commons.safety()
            if as_json:
                _print_json({"ok": True, **block})
            else:
                print("Food safety for the commons")
                for key in ("why", "recognize", "safe_procedure", "stop_and_get_help"):
                    print(f"{key.replace('_', ' ').title()}: {block[key]}")
                for row in block["sources"]:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        if action == "unit-add":
            name = str(getattr(args, "name", "") or "").strip() or value
            unit = commons.add_unit(
                name,
                getattr(args, "kind", "fridge") or "fridge",
                location=getattr(args, "location", "") or "",
                note=getattr(args, "note", "") or "",
            )
            if as_json:
                _print_json({"ok": True, "unit": unit, **unit})
            else:
                print(format_unit(unit))
            return 0
        if action == "unit-list":
            rows = commons.list_units()
            if as_json:
                _print_json({"ok": True, "units": rows})
            elif not rows:
                print("No commons units are saved yet.")
            else:
                for unit in rows:
                    print(format_unit(unit))
            return 0
        if action == "unit-show":
            unit = commons.show_unit(_unit_ref(args, value))
            if as_json:
                _print_json({"ok": True, "unit": unit, **unit})
            else:
                print(format_unit(unit))
            return 0
        if action == "temp":
            ref = _unit_ref(args, value)
            if getattr(args, "temp", None) is None:
                print("Use: offgrid commons temp UNIT --temp 38")
                return 2
            result = commons.log_temp(
                ref,
                args.temp,
                at=getattr(args, "at", "") or None,
                door_open_minutes=getattr(args, "door_open_minutes", 0.0),
            )
            if as_json:
                _print_json({"ok": not result["alerts"], **result})
            else:
                print(result["message"])
                for alert in result["alerts"]:
                    print(f"ALERT [{alert['level']}]: {alert['why']}")
                    print(f"  Safe procedure: {alert['safe_procedure']}")
                    print(f"  Stop and get help: {alert['stop_and_get_help']}")
            return 1 if result["alerts"] else 0
        if action == "power-out":
            result = commons.log_power_out(
                _unit_ref(args, value), at=getattr(args, "at", "") or None
            )
            if as_json:
                _print_json({"ok": True, **result})
            else:
                print(result["message"])
            return 0
        if action == "power-back":
            ref = _unit_ref(args, value)
            hours = getattr(args, "hours", None)
            half = bool(getattr(args, "half_full", False))
            full = not half
            result = commons.log_power_back(
                ref,
                hours=hours,
                at=getattr(args, "at", "") or None,
                full=full,
            )
            if as_json:
                _print_json({"ok": result["within_window"], **result})
            else:
                print(result["message"])
                alert = result.get("alert")
                if alert:
                    print(f"ALERT [{alert['level']}]: {alert['why']}")
                    print(f"  Safe procedure: {alert['safe_procedure']}")
                    print(f"  Stop and get help: {alert['stop_and_get_help']}")
            return 0 if result["within_window"] else 1
        if action == "item-add":
            ref = _unit_ref(args, value)
            name = str(getattr(args, "name", "") or "").strip()
            if getattr(args, "quantity", None) is None:
                print("Use: offgrid commons item-add --unit UNIT --name ITEM --quantity 4")
                return 2
            item = commons.add_item(
                ref,
                name,
                args.quantity,
                unit_label=getattr(args, "unit_label", "servings") or "servings",
                owner=getattr(args, "owner", "") or "",
                use_by=getattr(args, "use_by", "") or "",
                note=getattr(args, "note", "") or "",
                at=getattr(args, "at", "") or None,
            )
            if as_json:
                _print_json({"ok": True, "item": item, **item})
            else:
                print(format_item(item))
            return 0
        if action == "item-list":
            ref = _unit_ref(args, value)
            rows = commons.list_items(ref)
            if as_json:
                _print_json({"ok": True, "items": rows})
            elif not rows:
                print("No food items are saved yet.")
            else:
                for item in rows:
                    print(format_item(item))
            return 0
        if action == "item-show":
            item = commons.show_item(_item_ref(args, value))
            if as_json:
                _print_json({"ok": True, "item": item, **item})
            else:
                print(format_item(item))
            return 0
        if action == "take":
            ref = _item_ref(args, value)
            if getattr(args, "quantity", None) is None:
                print("Use: offgrid commons take ITEM --who NAME --quantity 1")
                return 2
            result = commons.take_item(
                ref,
                getattr(args, "who", "") or "",
                args.quantity,
                at=getattr(args, "at", "") or None,
                note=getattr(args, "note", "") or "",
            )
            if as_json:
                _print_json({"ok": True, **result})
            else:
                print(result["message"])
            return 0
        data = commons.status()
        if as_json:
            _print_json(data)
        else:
            print(format_status(data))
        return 0
    except (CommonsError, OSError) as exc:
        if as_json:
            _print_json({"ok": False, "error": str(exc)})
        else:
            print(f"Commons could not finish: {exc}")
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(handle_cli(argparse.ArgumentParser().parse_args()))
