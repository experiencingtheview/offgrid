"""Salvage vehicle parts cross-reference ledger.

This tool keeps a local record of salvaged or used vehicle parts and the
fitments the owner has recorded.  It is a notebook, not a manufacturer
interchange database:

* OffGrid has no manufacturer, dealer or aftermarket interchange database.
  It never downloads one and never invents a fitment.
* A match only means the owner wrote that vehicle in the record.  OffGrid does
  not verify that the part fits.  Confirm with the part number, VIN or
  manufacturer data, or a qualified mechanic.
* Safety-critical parts (brakes, steering, suspension, airbags and other
  supplemental restraint parts, seatbelts, fuel, wheels and tires, structural
  parts) always carry a safety block and a stop line.  Even a record marked
  verified needs qualified inspection before the part is used or the vehicle
  is driven.
* No prices, no checkout, no ordering and no publishing.  Entries leave this
  machine only when the owner exports them.
* No user data is deleted by this module.

Sources are the official records in :mod:`offgrid.field_sources`.
"""

from __future__ import annotations

import argparse
import json
import re
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from .field_log import FieldLogError, record as log_record
from .field_sources import source_records
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "interchange.json"
SCHEMA_VERSION = 1

MAX_PARTS = 500
MAX_TEXT = 500
MAX_NAME = 160
MAX_OEM = 80
MAX_VEHICLE = 120
MAX_CATEGORY = 40
MAX_CONDITION = 200
MAX_SOURCE_NOTE = 300
MAX_FITS = 20
MAX_SHORT = 120

SAFETY_CRITICAL_CATEGORIES = (
    "brakes",
    "steering",
    "suspension",
    "airbags",
    "seatbelts",
    "fuel",
    "wheels_tires",
    "structure",
)

RESTRAINT_CATEGORIES = ("airbags", "seatbelts")

_CATEGORY_ALIASES = {
    "brake": "brakes",
    "brakes": "brakes",
    "brake_system": "brakes",
    "steer": "steering",
    "steering": "steering",
    "steering_system": "steering",
    "suspension": "suspension",
    "shock": "suspension",
    "shocks": "suspension",
    "strut": "suspension",
    "struts": "suspension",
    "airbag": "airbags",
    "airbags": "airbags",
    "air_bag": "airbags",
    "air_bags": "airbags",
    "srs": "airbags",
    "restraint": "airbags",
    "seatbelt": "seatbelts",
    "seatbelts": "seatbelts",
    "seat_belt": "seatbelts",
    "seat_belts": "seatbelts",
    "pretensioner": "seatbelts",
    "pretensioners": "seatbelts",
    "fuel": "fuel",
    "fuel_system": "fuel",
    "fuel_tank": "fuel",
    "wheel": "wheels_tires",
    "wheels": "wheels_tires",
    "tire": "wheels_tires",
    "tires": "wheels_tires",
    "tyre": "wheels_tires",
    "tyres": "wheels_tires",
    "wheels_tires": "wheels_tires",
    "wheel_tire": "wheels_tires",
    "structure": "structure",
    "frame": "structure",
    "chassis": "structure",
    "structural": "structure",
    "body_structure": "structure",
}

_SAFETY_KEYWORD_RE = re.compile(
    r"\b(?:brakes?|brake\s+(?:pad|pads|rotor|rotors|caliper|calipers|line|lines|"
    r"master\s+cylinder|booster)|abs|steering(?:\s+(?:rack|gear|column|pump|"
    r"knuckle))?|tie\s+rod|ball\s+joint|suspension|shock\s+absorber|"
    r"struts?|air\s?bags?|srs|seat\s?belts?|pretensioners?|fuel\s+"
    r"(?:pump|tank|line|lines|rail|injector|injectors|filter|system)|"
    r"injectors?|tires?|tyres?|wheels?|rims?|frame|chassis|structural|"
    r"body\s+structure)\b",
    re.IGNORECASE,
)

_RESTRAINT_RE = re.compile(
    r"\b(?:air\s?bags?|srs|seat\s?belts?|pretensioners?|supplemental\s+restraint)\b",
    re.IGNORECASE,
)

_ALL_SOURCES = (
    "nhtsa-air-bags",
    "phmsa-vehicle-safety-devices",
    "bar-ca-salvage-inspection",
)

_RESTRAINT_SOURCES = (
    "nhtsa-air-bags",
    "phmsa-vehicle-safety-devices",
    "bar-ca-salvage-inspection",
)

_GENERAL_SOURCES = ("bar-ca-salvage-inspection",)


class InterchangeError(ValueError):
    """A plain-language interchange ledger problem the user can fix."""


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).split())
    return text[:limit]


def _require(value: Any, label: str, limit: int) -> str:
    text = _clean(value, limit)
    if not text:
        raise InterchangeError(f"{label} cannot be empty")
    return text


def _normalize_category(value: Any) -> str:
    raw = _clean(value, MAX_CATEGORY).lower()
    key = re.sub(r"[\s\-/]+", "_", raw).strip("_")
    return _CATEGORY_ALIASES.get(key, key)


def _normalize_fits(fits: Any) -> List[str]:
    if fits is None:
        return []
    if isinstance(fits, str):
        raw_items: Sequence[Any] = [fits]
    elif isinstance(fits, (list, tuple, set)):
        raw_items = list(fits)
    else:
        raise InterchangeError("fits must be a list of vehicle descriptions")
    out: List[str] = []
    seen = set()
    for item in raw_items:
        text = _clean(item, MAX_VEHICLE)
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
    if len(out) > MAX_FITS:
        raise InterchangeError(f"fits can list at most {MAX_FITS} vehicles")
    return out


def _is_restraint(category: str, part_name: str = "", notes: str = "") -> bool:
    if category in RESTRAINT_CATEGORIES:
        return True
    return bool(_RESTRAINT_RE.search(f"{part_name} {notes}"))


def detect_safety_critical(category: Any, part_name: Any, notes: Any = "") -> bool:
    """True when a part is in a safety-critical category or matches a keyword."""
    norm = _normalize_category(category)
    if norm in SAFETY_CRITICAL_CATEGORIES:
        return True
    text = f"{norm} {part_name or ''} {notes or ''}"
    return bool(_SAFETY_KEYWORD_RE.search(text))


def _state_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _load_state(root: Path) -> Dict[str, Any]:
    raw = read_private_json(Path(root).expanduser(), _state_path(root))
    state: Dict[str, Any] = {"version": SCHEMA_VERSION, "parts": []}
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    parts = raw.get("parts")
    if isinstance(parts, list):
        cleaned: List[Dict[str, Any]] = []
        for item in parts[:MAX_PARTS]:
            if isinstance(item, Mapping) and item.get("id") and item.get("part_name"):
                cleaned.append(dict(item))
        state["parts"] = cleaned
    return state


def _save_state(root: Path, state: Mapping[str, Any]) -> None:
    ws = Path(root).expanduser()
    path = _state_path(ws)
    if not safe_state_path(ws, path):
        raise InterchangeError("the interchange state path is not safe to write")
    payload = {
        "version": SCHEMA_VERSION,
        "parts": list(state.get("parts") or [])[:MAX_PARTS],
    }
    write_private_json(
        ws,
        path,
        payload,
        error_cls=InterchangeError,
        invalid_message="the interchange state path is not safe to write",
        failure_prefix="the interchange ledger could not be saved",
    )


def _log(root: Optional[Path], category: str, title: str, detail: str, **meta: Any) -> None:
    if root is None:
        return
    try:
        log_record(Path(root).expanduser(), category, "interchange", title, detail, meta=meta)
    except FieldLogError:
        pass


# ---------------------------------------------------------------------------
# safety blocks
# ---------------------------------------------------------------------------
def _safety_block(restraint: bool) -> Dict[str, Any]:
    if restraint:
        why = (
            "Airbags, seatbelt pretensioners and other supplemental restraint "
            "parts are safety devices that protect people in a crash. Airbags "
            "can deploy only once, and counterfeit or substandard replacement "
            "inflators have failed to deploy and have sent metal fragments "
            "into occupants."
        )
        recognize = (
            "Treat restraint parts as high risk when there is no proof the part "
            "meets OEM specifications, the seller cannot show where it came "
            "from, the airbag or pretensioner came from a crashed or salvage "
            "vehicle, the part is offered at an unusually low cost, labels or "
            "markings look wrong, or an airbag warning light is on."
        )
        procedure = (
            "1. Confirm the exact part number and fitment against OEM or VIN "
            "data. 2. Ask for proof that the part meets OEM specifications. "
            "3. Have a qualified mechanic or authorized repair center inspect "
            "the part and the restraint system. 4. Replace a deployed airbag "
            "at an authorized repair center before driving. 5. Do not buy or "
            "install counterfeit or substandard safety devices."
        )
        stop = (
            "Stop. Do not buy, install or drive on an unverified airbag, "
            "seatbelt or pretensioner part. Get an authorized repair center or "
            "qualified mechanic to inspect and confirm it. Call local emergency "
            "services if an airbag or restraint part has fired or hurt someone."
        )
        ids = _RESTRAINT_SOURCES
    else:
        why = (
            "Brakes, steering, suspension, fuel, wheel and tire, and structural "
            "parts control or contain the vehicle. A worn, damaged, corroded or "
            "mismatched used part can fail and cause loss of control, fire or "
            "injury. A vehicle rebuilt from salvage can still have hidden "
            "damage or open safety recalls."
        )
        recognize = (
            "Treat a part as high risk when its history is unknown, it shows "
            "cracks, bends, heavy rust, leaks or impact marks, it does not "
            "match the exact part number or side, the seller cannot show where "
            "it came from, the vehicle has a salvage, rebuilt or flood title, "
            "or an airbag, brake, steering or check-engine warning is on."
        )
        procedure = (
            "1. Confirm the exact part number, side and fitment against OEM or "
            "VIN data. 2. Check the part for damage, corrosion and signs of a "
            "crash or flood. 3. Have a qualified mechanic inspect and install "
            "safety-critical parts. 4. For a revived salvage vehicle, complete "
            "the required safety systems inspection before driving. 5. Check "
            "for open safety recalls."
        )
        stop = (
            "Stop. Do not install or drive on an unverified brake, steering, "
            "suspension, fuel, wheel, tire or structural part. Get a qualified "
            "mechanic to inspect and confirm it. If the vehicle has a salvage "
            "or rebuilt title, complete the required safety systems inspection "
            "before driving."
        )
        ids = _GENERAL_SOURCES
    return {
        "why": why,
        "recognize": recognize,
        "safe_procedure": procedure,
        "stop_and_get_help": stop,
        "sources": source_records(ids),
    }


def _compatibility_label(verified: bool) -> str:
    if verified:
        return "owner_recorded_verified"
    return "owner_recorded_unverified"


def _compatibility_note(verified: bool) -> str:
    if verified:
        return (
            "The owner recorded this fitment and marked it verified. OffGrid "
            "has not verified it; confirm with the part number, VIN or "
            "manufacturer data or a qualified mechanic before use."
        )
    return (
        "The owner recorded this fitment but it is unverified. OffGrid does "
        "not know whether this part fits; confirm with the part number, VIN "
        "or manufacturer data or a qualified mechanic before use."
    )


def _enrich(record: Mapping[str, Any]) -> Dict[str, Any]:
    row = dict(record)
    verified = bool(row.get("verified"))
    critical = bool(row.get("safety_critical"))
    row["compatibility"] = _compatibility_label(verified)
    row["compatibility_note"] = _compatibility_note(verified)
    sheet = _safety_block(_is_restraint(str(row.get("category") or ""), str(row.get("part_name") or ""), str(row.get("notes") or ""))) if critical else None
    row["warning"] = sheet
    row["safety"] = sheet
    return row


# ---------------------------------------------------------------------------
# ledger
# ---------------------------------------------------------------------------
class InterchangeLedger:
    """Local ledger of owner-recorded salvage part fitments."""

    def __init__(self, root: Any, clock: Optional[Callable[[], float]] = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return utc_stamp(self.clock)

    def list_parts(self) -> List[Dict[str, Any]]:
        state = _load_state(self.root)
        return [_enrich(item) for item in state["parts"]]

    def _find_raw(self, ident: Any) -> Dict[str, Any]:
        key = _clean(ident, 80).lower()
        if not key:
            raise InterchangeError("give a part id")
        for item in _load_state(self.root)["parts"]:
            if str(item.get("id") or "").lower() == key:
                return item
        raise InterchangeError(f"no part with id '{key}' is in the ledger")

    def show_part(self, ident: Any) -> Dict[str, Any]:
        return _enrich(self._find_raw(ident))

    def add_part(
        self,
        part_name: Any,
        *,
        oem_number: Any = "",
        donor_vehicle: Any = "",
        fits: Any = None,
        category: Any = "",
        condition: Any = "",
        source_note: Any = "",
        verified: Any = False,
        notes: Any = "",
    ) -> Dict[str, Any]:
        name = _require(part_name, "part name", MAX_NAME)
        oem = _clean(oem_number, MAX_OEM)
        donor = _clean(donor_vehicle, MAX_VEHICLE)
        fit_list = _normalize_fits(fits)
        norm_category = _normalize_category(category)
        cond = _clean(condition, MAX_CONDITION)
        source = _clean(source_note, MAX_SOURCE_NOTE)
        note = _clean(notes, MAX_TEXT)
        critical = detect_safety_critical(norm_category, name, note)

        state = _load_state(self.root)
        parts = state["parts"]
        if len(parts) >= MAX_PARTS:
            raise InterchangeError(
                f"the ledger holds at most {MAX_PARTS} parts; keep it bounded"
            )
        taken = {str(item.get("id") or "") for item in parts}
        ident = uuid.uuid4().hex[:8]
        while ident in taken:
            ident = uuid.uuid4().hex[:8]
        record = {
            "id": ident,
            "part_name": name,
            "oem_number": oem,
            "donor_vehicle": donor,
            "fits": fit_list,
            "category": norm_category,
            "condition": cond,
            "source_note": source,
            "verified": bool(verified),
            "notes": note,
            "added_at": self._now(),
            "safety_critical": critical,
        }
        parts.append(record)
        _save_state(self.root, state)
        if critical:
            _log(
                self.root,
                "alert",
                "Safety-critical salvage part recorded",
                f"{name} needs qualified inspection before use. OffGrid does not verify fitment.",
                part_id=ident,
            )
        return _enrich(record)

    def search(
        self,
        query: Any = "",
        *,
        part_name: Any = "",
        fits_vehicle: Any = "",
    ) -> List[Dict[str, Any]]:
        q = _clean(query, 120).lower()
        name_filter = _clean(part_name, MAX_NAME).lower()
        vehicle = _clean(fits_vehicle, MAX_VEHICLE).lower()
        out: List[Dict[str, Any]] = []
        for item in self.list_parts():
            haystack = " ".join(
                [
                    str(item.get("part_name") or ""),
                    str(item.get("oem_number") or ""),
                    str(item.get("donor_vehicle") or ""),
                    str(item.get("category") or ""),
                    " ".join(str(x) for x in (item.get("fits") or [])),
                    str(item.get("notes") or ""),
                    str(item.get("source_note") or ""),
                ]
            ).lower()
            if q and q not in haystack:
                continue
            if name_filter and name_filter not in str(item.get("part_name") or "").lower():
                continue
            if vehicle:
                fits = [str(x).lower() for x in (item.get("fits") or [])]
                if not any(vehicle in target for target in fits):
                    continue
            out.append(item)
        return out

    def check_fit(self, part_id: Any, target_vehicle: Any) -> Dict[str, Any]:
        target = _require(target_vehicle, "target vehicle", MAX_VEHICLE)
        raw = self._find_raw(part_id)
        row = _enrich(raw)
        fits = [str(x) for x in (raw.get("fits") or [])]
        recorded = any(target.lower() == item.lower() for item in fits)
        critical = bool(raw.get("safety_critical"))
        restraint = _is_restraint(str(raw.get("category") or ""), str(raw.get("part_name") or ""), str(raw.get("notes") or ""))
        sheet = _safety_block(restraint) if critical else None
        if recorded:
            note = (
                "The owner recorded this vehicle in the fits list. OffGrid has "
                "not verified the fitment; confirm with the part number, VIN or "
                "manufacturer data or a qualified mechanic before use."
            )
            status = "owner_recorded"
        else:
            note = (
                "OffGrid has no record that this part fits that vehicle and "
                "does not know whether it fits. Check the part number, VIN or "
                "manufacturer data or ask a qualified mechanic."
            )
            status = "not_recorded"
        result = {
            "part_id": str(raw.get("id") or ""),
            "part_name": str(raw.get("part_name") or ""),
            "target_vehicle": target,
            "status": status,
            "verified": bool(raw.get("verified")),
            "compatibility": _compatibility_label(bool(raw.get("verified"))),
            "compatibility_note": note,
            "safety_critical": critical,
            "safety": sheet,
            "sources": sheet["sources"] if sheet else [],
        }
        if critical:
            _log(
                self.root,
                "decision",
                "Safety-critical fit check",
                f"Fit check for {raw.get('part_name')} on {target}: {status}. Qualified inspection still required.",
                part_id=str(raw.get("id") or ""),
            )
        return result

    def safety_sheet(self, part_id_or_category: Any = "") -> Dict[str, Any]:
        key = _clean(part_id_or_category, 80)
        restraint = False
        norm = _normalize_category(key)
        if norm in SAFETY_CRITICAL_CATEGORIES:
            restraint = norm in RESTRAINT_CATEGORIES
        else:
            # A matching part id wins, then keywords in the label.
            try:
                raw = self._find_raw(key)
            except InterchangeError:
                raw = None
            if raw is not None:
                restraint = _is_restraint(
                    str(raw.get("category") or ""),
                    str(raw.get("part_name") or ""),
                    str(raw.get("notes") or ""),
                )
            else:
                restraint = bool(_RESTRAINT_RE.search(key))
        sheet = _safety_block(restraint)
        sheet["kind"] = "restraint" if restraint else "general"
        return sheet

    def summary(self) -> Dict[str, Any]:
        rows = self.list_parts()
        return {
            "count": len(rows),
            "safety_critical": sum(1 for row in rows if row.get("safety_critical")),
            "verified": sum(1 for row in rows if row.get("verified")),
            "unverified": sum(1 for row in rows if not row.get("verified")),
            "note": (
                "OffGrid does not verify fitment. Every match is an owner "
                "record; confirm with the part number, VIN or manufacturer "
                "data or a qualified mechanic."
            ),
        }

    def sources(self) -> List[Dict[str, str]]:
        return source_records(_ALL_SOURCES)


# ---------------------------------------------------------------------------
# formatting and CLI
# ---------------------------------------------------------------------------
def format_part(row: Mapping[str, Any]) -> str:
    lines = [
        f"{row.get('part_name', '')}  (id {row.get('id', '')})",
        f"  Part number: {row.get('oem_number') or 'not recorded'}",
        f"  Donor: {row.get('donor_vehicle') or 'not recorded'}",
        f"  Recorded fits: {', '.join(row.get('fits') or []) or 'none recorded'}",
        f"  Category: {row.get('category') or 'not recorded'}",
        f"  Condition: {row.get('condition') or 'not recorded'}",
        f"  Source note: {row.get('source_note') or 'none'}",
        f"  Verified by owner: {'yes' if row.get('verified') else 'no'}",
        f"  Compatibility: {row.get('compatibility', '')}",
        f"  {row.get('compatibility_note', '')}",
    ]
    warning = row.get("warning") or row.get("safety")
    if isinstance(warning, Mapping):
        lines.append("  SAFETY-CRITICAL PART")
        lines.append(f"  Why: {warning.get('why', '')}")
        lines.append(f"  Recognize: {warning.get('recognize', '')}")
        lines.append(f"  Safe procedure: {warning.get('safe_procedure', '')}")
        lines.append(f"  Stop and get help: {warning.get('stop_and_get_help', '')}")
        for source in warning.get("sources") or []:
            lines.append(
                f"  Source: {source.get('publisher', '')}, {source.get('title', '')} ({source.get('url', '')})"
            )
    return "\n".join(lines)


def format_list(rows: Sequence[Mapping[str, Any]]) -> str:
    if not rows:
        return "No salvage parts are recorded yet. Add one with: offgrid interchange add \"Front brake caliper\""
    return "\n\n".join(format_part(row) for row in rows)


def format_check(result: Mapping[str, Any]) -> str:
    lines = [
        f"Fit check: {result.get('part_name', '')} on {result.get('target_vehicle', '')}",
        f"  Status: {result.get('status', '')}",
        f"  {result.get('compatibility_note', '')}",
    ]
    sheet = result.get("safety")
    if isinstance(sheet, Mapping):
        lines.append("  SAFETY-CRITICAL PART: qualified inspection is still required.")
        lines.append(f"  Why: {sheet.get('why', '')}")
        lines.append(f"  Safe procedure: {sheet.get('safe_procedure', '')}")
        lines.append(f"  Stop and get help: {sheet.get('stop_and_get_help', '')}")
        for source in sheet.get("sources") or []:
            lines.append(
                f"  Source: {source.get('publisher', '')}, {source.get('title', '')} ({source.get('url', '')})"
            )
    return "\n".join(lines)


def format_safety(sheet: Mapping[str, Any]) -> str:
    lines = [
        "Safety sheet" + (" (restraint parts)" if sheet.get("kind") == "restraint" else ""),
        f"Why: {sheet.get('why', '')}",
        f"Recognize: {sheet.get('recognize', '')}",
        f"Safe procedure: {sheet.get('safe_procedure', '')}",
        f"Stop and get help: {sheet.get('stop_and_get_help', '')}",
    ]
    for source in sheet.get("sources") or []:
        lines.append(
            f"Source: {source.get('publisher', '')}, {source.get('title', '')} ({source.get('url', '')})"
        )
    return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Register the ``offgrid interchange`` arguments on *parser*."""
    parser.add_argument(
        "action",
        nargs="?",
        default="list",
        choices=["add", "list", "show", "search", "fit", "safety", "summary", "sources"],
        help="add, list, show, search, fit, safety, summary or sources",
    )
    parser.add_argument(
        "value",
        nargs="?",
        default="",
        help="part id, search text, target vehicle or category",
    )
    parser.add_argument("--part", default="", help="add: part name")
    parser.add_argument("--oem", default="", help="add: OEM part number")
    parser.add_argument("--donor", default="", help="add: donor vehicle")
    parser.add_argument(
        "--fits",
        action="append",
        default=[],
        help="add: a vehicle the owner says this part fits (repeat for more)",
    )
    parser.add_argument("--category", default="", help="add: part category")
    parser.add_argument("--condition", default="", help="add: condition notes")
    parser.add_argument("--source-note", dest="source_note", default="", help="add: where the part came from")
    parser.add_argument(
        "--verified",
        action="store_true",
        help="add: owner has verified this fitment (OffGrid has not)",
    )
    parser.add_argument("--notes", default="", help="add: notes")
    parser.add_argument("--target", default="", help="fit: target vehicle")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def handle_cli(args: argparse.Namespace) -> int:
    """Run one ``offgrid interchange`` action and return an exit code."""
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    action = getattr(args, "action", "list") or "list"
    as_json = bool(getattr(args, "json", False))
    ledger = InterchangeLedger(workspace)
    try:
        if action == "add":
            part_name = getattr(args, "part", "") or getattr(args, "value", "")
            record = ledger.add_part(
                part_name,
                oem_number=getattr(args, "oem", ""),
                donor_vehicle=getattr(args, "donor", ""),
                fits=getattr(args, "fits", []) or [],
                category=getattr(args, "category", ""),
                condition=getattr(args, "condition", ""),
                source_note=getattr(args, "source_note", ""),
                verified=bool(getattr(args, "verified", False)),
                notes=getattr(args, "notes", ""),
            )
            if as_json:
                _print_json(record)
            else:
                print(format_part(record))
            return 0
        if action == "list":
            rows = ledger.list_parts()
            if as_json:
                _print_json({"parts": rows, "count": len(rows)})
            else:
                print(format_list(rows))
            return 0
        if action == "show":
            record = ledger.show_part(getattr(args, "value", ""))
            if as_json:
                _print_json(record)
            else:
                print(format_part(record))
            return 0
        if action == "search":
            rows = ledger.search(
                getattr(args, "value", ""),
                part_name=getattr(args, "part", ""),
                fits_vehicle=getattr(args, "target", ""),
            )
            if as_json:
                _print_json({"matches": rows, "count": len(rows)})
            else:
                print(format_list(rows))
            return 0
        if action == "fit":
            result = ledger.check_fit(
                getattr(args, "value", ""), getattr(args, "target", "")
            )
            if as_json:
                _print_json(result)
            else:
                print(format_check(result))
            return 0
        if action == "safety":
            ref = (
                getattr(args, "value", "")
                or getattr(args, "category", "")
                or getattr(args, "part", "")
            )
            sheet = ledger.safety_sheet(ref)
            if as_json:
                _print_json(sheet)
            else:
                print(format_safety(sheet))
            return 0
        if action == "summary":
            data = ledger.summary()
            if as_json:
                _print_json(data)
            else:
                print(
                    f"{data['count']} parts recorded: {data['safety_critical']} safety-critical, "
                    f"{data['verified']} owner-verified, {data['unverified']} unverified."
                )
                print(data["note"])
            return 0
        if action == "sources":
            rows = ledger.sources()
            if as_json:
                _print_json({"sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
                    print(f"  {row['supports']}")
            return 0
        raise InterchangeError(f"unknown action: {action}")
    except (InterchangeError, OSError) as exc:
        print(f"Interchange could not finish: {exc}")
        return 2


__all__ = [
    "InterchangeError",
    "InterchangeLedger",
    "SAFETY_CRITICAL_CATEGORIES",
    "SCHEMA_VERSION",
    "add_arguments",
    "detect_safety_critical",
    "format_check",
    "format_list",
    "format_part",
    "format_safety",
    "handle_cli",
]
