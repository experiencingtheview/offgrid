"""Seed and harvest ledger: plantings, germination, yields, saved seed, swaps.

This is a local record book for a garden or small plot.  Every number comes
from the owner: what was sown, how many seeds were tested, how many sprouted,
what was harvested and which saved seed lots were traded.

Plain limits:

* Germination percentage is a simple calculation (germinated / tested).
* The advice shown with a germination result follows the cited University of
  Illinois Extension guidance and USDA seed testing information.  It is not an
  OffGrid guarantee and not a promise about a specific seed lot.
* Days to harvest are never invented here.  The owner enters the number from
  their seed packet.
* Swaps are a local ledger only.  Nothing is published, offered for sale or
  sent to another person by this module.  There are no prices and no checkout.
* Everything stays in ``.offgrid/field/seeds.json`` in the workspace.
"""

from __future__ import annotations

import argparse
import json
import math
import uuid
from datetime import datetime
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
STATE_FILENAME = "seeds.json"
SCHEMA_VERSION = 1
MIN_TESTED = 1
MAX_TESTED = 1000
SWAP_STATUSES = ("open", "completed")
SOURCE_IDS = ("uiuc-seed-germination", "usda-seed-testing")

GERMINATION_SOURCE_NOTE = (
    "These bands follow University of Illinois Extension seedling-test "
    "guidance and USDA seed testing information. They are general guidance, "
    "not an OffGrid guarantee or a promise about this seed lot."
)


class SeedError(ValueError):
    """A plain-language seed ledger problem the owner can fix."""


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).split())
    return text[:limit]


def _text(value: Any, label: str, *, required: bool = False, limit: int = 120) -> str:
    text = _clean(value, limit)
    if required and not text:
        raise SeedError(f"{label} cannot be empty")
    return text


def _iso_date(value: Any, label: str, *, required: bool = False) -> str:
    text = _clean(value, 40)
    if not text:
        if required:
            raise SeedError(f"{label} must be a date in YYYY-MM-DD form")
        return ""
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        raise SeedError(f"{label} must be a date in YYYY-MM-DD form") from None
    return parsed.strftime("%Y-%m-%d")


def _today(clock: Optional[Callable[[], float]] = None) -> str:
    stamp = utc_stamp(clock)
    return stamp[:10]


def _positive_int(value: Any, label: str) -> int:
    if isinstance(value, bool):
        raise SeedError(f"{label} must be a whole number")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise SeedError(f"{label} must be a whole number") from None
    if number < 1:
        raise SeedError(f"{label} must be greater than zero")
    return number


def _positive_amount(value: Any, label: str = "amount") -> float:
    if isinstance(value, bool):
        raise SeedError(f"{label} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise SeedError(f"{label} must be a number") from None
    if number != number or math.isinf(number) or number <= 0:
        raise SeedError(f"{label} must be a number greater than zero")
    return round(number, 3)


def _counts(tested: Any, germinated: Any) -> tuple:
    if isinstance(tested, bool) or isinstance(germinated, bool):
        raise SeedError("tested and germinated counts must be whole numbers")
    for value in (tested, germinated):
        if isinstance(value, float) and not value.is_integer():
            raise SeedError("tested and germinated counts must be whole numbers")
    try:
        tested_count = int(tested)
        germinated_count = int(germinated)
    except (TypeError, ValueError):
        raise SeedError("tested and germinated counts must be whole numbers") from None
    if tested_count < MIN_TESTED or tested_count > MAX_TESTED:
        raise SeedError(
            f"tested count must be between {MIN_TESTED} and {MAX_TESTED}"
        )
    if germinated_count < 0 or germinated_count > tested_count:
        raise SeedError("germinated count must be between 0 and the tested count")
    return tested_count, germinated_count


# ---------------------------------------------------------------------------
# germination calculation and sourced interpretation
# ---------------------------------------------------------------------------
def germination_percent(tested: Any, germinated: Any) -> float:
    """Return germinated / tested * 100, rounded to one decimal place."""
    tested_count, germinated_count = _counts(tested, germinated)
    return round(germinated_count / tested_count * 100.0, 1)


def germination_interpretation(percent: Any) -> Dict[str, Any]:
    """Return the sourced, plain-language advice for one germination percent."""
    if isinstance(percent, bool):
        raise SeedError("germination percent must be a number")
    try:
        value = float(percent)
    except (TypeError, ValueError):
        raise SeedError("germination percent must be a number") from None
    if value != value or value < 0 or value > 100:
        raise SeedError("germination percent must be between 0 and 100")
    value = round(value, 1)
    if value >= 90.0:
        band = "high"
        advice = (
            "High germination: you can plant normally. The source notes that "
            "if all tested seeds germinate, plant normally."
        )
    elif value >= 70.0:
        band = "fair"
        advice = (
            "Between 70 and 90 percent: the seed can still be used, but sow a "
            "little heavier than normal."
        )
    elif value >= 60.0:
        band = "borderline"
        advice = (
            "Between the source's bands: the source does not give a firm rule "
            "here. Consider sowing heavier or testing again."
        )
    else:
        band = "low"
        advice = (
            "Fewer than 50 to 60 percent: it is probably best to buy new "
            "seeds, or test again with a fresh sample."
        )
    return {
        "percent": value,
        "band": band,
        "advice": advice,
        "source_note": GERMINATION_SOURCE_NOTE,
        "sources": source_records(SOURCE_IDS),
    }


def format_interpretation(result: Mapping[str, Any]) -> str:
    return "\n".join(
        [
            f"Germination: {result.get('percent')}% ({result.get('band')})",
            f"Advice: {result.get('advice')}",
            f"Note: {result.get('source_note')}",
        ]
    )


# ---------------------------------------------------------------------------
# ledger
# ---------------------------------------------------------------------------
def _empty_state() -> Dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "plantings": [],
        "germination_tests": [],
        "yields": [],
        "seed_lots": [],
        "viability_tests": [],
        "swaps": [],
    }


def _state_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _bounded_rows(value: Any) -> List[Dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [dict(item) for item in value if isinstance(item, Mapping)]


class SeedLedger:
    """Local seed, planting, yield and swap record book."""

    def __init__(
        self,
        root: Any = ".",
        *,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock
        self._state = self._load()

    # -- state -------------------------------------------------------------
    def _load(self) -> Dict[str, Any]:
        state = _empty_state()
        raw = read_private_json(self.root, _state_path(self.root))
        if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
            return state
        for key in state:
            if key == "version":
                continue
            state[key] = _bounded_rows(raw.get(key))
        return state

    def _save(self) -> None:
        path = _state_path(self.root)
        if not safe_state_path(self.root, path):
            raise SeedError("the seed ledger path is not safe to write")
        write_private_json(
            self.root,
            path,
            self._state,
            error_cls=SeedError,
            invalid_message="the seed ledger path is not safe to write",
            failure_prefix="the seed ledger could not be saved",
        )

    def _log(self, title: str, detail: str, **meta: Any) -> None:
        try:
            log_record(self.root, "action", "seeds", title, detail, meta=meta)
        except FieldLogError:
            pass

    def _new_id(self, prefix: str, rows: Sequence[Mapping[str, Any]]) -> str:
        taken = {str(row.get("id") or "") for row in rows}
        for _ in range(20):
            candidate = f"{prefix}-{uuid.uuid4().hex[:8]}"
            if candidate not in taken:
                return candidate
        raise SeedError("could not make a new entry id; try again")

    def _row(self, key: str, ident: Any) -> Dict[str, Any]:
        needle = _clean(ident, 120).lower()
        if not needle:
            raise SeedError("choose an entry id or name")
        rows = self._state.get(key) or []
        for row in rows:
            if str(row.get("id") or "").lower() == needle:
                return row
        raise SeedError(f"no {key.replace('_', ' ')} entry matches that id")

    def _planting(self, ident: Any) -> Dict[str, Any]:
        needle = _clean(ident, 120).lower()
        if not needle:
            raise SeedError("choose a planting id or crop name")
        plantings = self._state.get("plantings") or []
        for row in plantings:
            if str(row.get("id") or "").lower() == needle:
                return row
        matches = [
            row
            for row in plantings
            if str(row.get("crop") or "").lower() == needle
        ]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise SeedError(
                "more than one planting has that crop name; use the planting id"
            )
        raise SeedError("no planting matches that id or crop name")

    def _lot(self, ident: Any) -> Dict[str, Any]:
        needle = _clean(ident, 120).lower()
        if not needle:
            raise SeedError("choose a seed lot id or crop name")
        lots = self._state.get("seed_lots") or []
        for row in lots:
            if str(row.get("id") or "").lower() == needle:
                return row
        matches = [
            row
            for row in lots
            if str(row.get("crop") or "").lower() == needle
        ]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise SeedError(
                "more than one seed lot has that crop name; use the lot id"
            )
        raise SeedError("no seed lot matches that id or crop name")

    # -- plantings ---------------------------------------------------------
    def add_planting(
        self,
        crop: Any,
        variety: Any = "",
        location: Any = "",
        sow_date: Any = "",
        count: Any = None,
        notes: Any = "",
    ) -> Dict[str, Any]:
        name = _text(crop, "crop", required=True, limit=80)
        amount = None if count is None else _positive_int(count, "count")
        row = {
            "id": self._new_id("planting", self._state["plantings"]),
            "crop": name,
            "variety": _text(variety, "variety", limit=80),
            "location": _text(location, "location", limit=120),
            "sow_date": _iso_date(sow_date, "sow date"),
            "count": amount,
            "notes": _text(notes, "notes", limit=500),
            "added_at": utc_stamp(self.clock),
        }
        self._state["plantings"].append(row)
        self._save()
        self._log("Planting saved", f"{row['crop']} planting recorded", id=row["id"])
        return dict(row)

    def list_plantings(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in self._state["plantings"]]

    # -- germination -------------------------------------------------------
    def record_germination(
        self,
        planting_id: Any,
        tested: Any,
        germinated: Any,
        *,
        notes: Any = "",
        clock: Optional[Callable[[], float]] = None,
    ) -> Dict[str, Any]:
        planting = self._planting(planting_id)
        tested_count, germinated_count = _counts(tested, germinated)
        percent = round(germinated_count / tested_count * 100.0, 1)
        interpretation = germination_interpretation(percent)
        row = {
            "id": self._new_id("germ", self._state["germination_tests"]),
            "planting_id": planting["id"],
            "crop": planting["crop"],
            "tested": tested_count,
            "germinated": germinated_count,
            "percent": percent,
            "band": interpretation["band"],
            "advice": interpretation["advice"],
            "source_note": interpretation["source_note"],
            "notes": _text(notes, "notes", limit=500),
            "tested_at": utc_stamp(clock or self.clock),
        }
        self._state["germination_tests"].append(row)
        self._save()
        self._log(
            "Germination test saved",
            f"{planting['crop']}: {percent}% germinated",
            id=row["id"],
        )
        result = dict(row)
        result["sources"] = interpretation["sources"]
        return result

    # -- yields ------------------------------------------------------------
    def add_yield(
        self,
        planting_id_or_crop: Any,
        amount: Any,
        unit: Any,
        *,
        date: Any = "",
        notes: Any = "",
    ) -> Dict[str, Any]:
        planting = self._planting(planting_id_or_crop)
        value = _positive_amount(amount, "yield amount")
        unit_text = _text(unit, "unit", required=True, limit=40)
        when = _iso_date(date, "harvest date") or _today(self.clock)
        row = {
            "id": self._new_id("yield", self._state["yields"]),
            "planting_id": planting["id"],
            "crop": planting["crop"],
            "variety": planting.get("variety", ""),
            "amount": value,
            "unit": unit_text,
            "date": when,
            "notes": _text(notes, "notes", limit=500),
            "added_at": utc_stamp(self.clock),
        }
        self._state["yields"].append(row)
        self._save()
        self._log(
            "Harvest saved",
            f"{planting['crop']}: {value} {unit_text}",
            id=row["id"],
        )
        return dict(row)

    def yields(self, planting_id_or_crop: Any = "") -> List[Dict[str, Any]]:
        rows = self._state["yields"]
        needle = _clean(planting_id_or_crop, 120).lower()
        if not needle:
            return [dict(row) for row in rows]
        planting = self._planting(planting_id_or_crop)
        return [
            dict(row)
            for row in rows
            if str(row.get("planting_id") or "") == str(planting["id"])
        ]

    def yield_summary(self) -> Dict[str, Any]:
        by_unit: Dict[str, float] = {}
        for row in self._state["yields"]:
            unit = str(row.get("unit") or "")
            try:
                amount = float(row.get("amount") or 0)
            except (TypeError, ValueError):
                amount = 0.0
            by_unit[unit] = round(by_unit.get(unit, 0.0) + amount, 3)
        return {"by_unit": by_unit, "count": len(self._state["yields"])}

    # -- saved seed lots and viability ------------------------------------
    def add_seed_lot(
        self,
        crop: Any,
        variety: Any = "",
        source: Any = "saved",
        saved_date: Any = "",
        notes: Any = "",
    ) -> Dict[str, Any]:
        row = {
            "id": self._new_id("lot", self._state["seed_lots"]),
            "crop": _text(crop, "crop", required=True, limit=80),
            "variety": _text(variety, "variety", limit=80),
            "source": _text(source, "source", limit=80) or "saved",
            "saved_date": _iso_date(saved_date, "saved date"),
            "notes": _text(notes, "notes", limit=500),
            "added_at": utc_stamp(self.clock),
        }
        self._state["seed_lots"].append(row)
        self._save()
        self._log("Seed lot saved", f"{row['crop']} seed lot recorded", id=row["id"])
        return dict(row)

    def list_seed_lots(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in self._state["seed_lots"]]

    def test_viability(
        self,
        lot_id: Any,
        tested: Any,
        germinated: Any,
        *,
        notes: Any = "",
        clock: Optional[Callable[[], float]] = None,
    ) -> Dict[str, Any]:
        lot = self._lot(lot_id)
        tested_count, germinated_count = _counts(tested, germinated)
        percent = round(germinated_count / tested_count * 100.0, 1)
        interpretation = germination_interpretation(percent)
        row = {
            "id": self._new_id("viability", self._state["viability_tests"]),
            "lot_id": lot["id"],
            "crop": lot["crop"],
            "variety": lot.get("variety", ""),
            "tested": tested_count,
            "germinated": germinated_count,
            "percent": percent,
            "band": interpretation["band"],
            "advice": interpretation["advice"],
            "source_note": interpretation["source_note"],
            "notes": _text(notes, "notes", limit=500),
            "tested_at": utc_stamp(clock or self.clock),
        }
        self._state["viability_tests"].append(row)
        self._save()
        self._log(
            "Seed viability test saved",
            f"{lot['crop']} lot: {percent}% germinated",
            id=row["id"],
        )
        result = dict(row)
        result["sources"] = interpretation["sources"]
        return result

    # -- swaps -------------------------------------------------------------
    def add_swap(
        self,
        lot_id_or_crop: Any,
        with_person: Any,
        *,
        offered: Any = "",
        wanted: Any = "",
        status: Any = "open",
        date: Any = "",
        notes: Any = "",
    ) -> Dict[str, Any]:
        lot = self._lot(lot_id_or_crop)
        person = _text(with_person, "swap person", required=True, limit=80)
        state = _clean(status, 30).lower() or "open"
        if state not in SWAP_STATUSES:
            raise SeedError("swap status must be open or completed")
        offered_text = _text(offered, "offered", limit=160) or (
            f"{lot['crop']} {lot.get('variety', '')}".strip()
        )
        row = {
            "id": self._new_id("swap", self._state["swaps"]),
            "lot_id": lot["id"],
            "crop": lot["crop"],
            "with": person,
            "offered": offered_text,
            "wanted": _text(wanted, "wanted", limit=160),
            "status": state,
            "date": _iso_date(date, "swap date") or _today(self.clock),
            "notes": _text(notes, "notes", limit=500),
            "added_at": utc_stamp(self.clock),
            "completed_at": "",
        }
        self._state["swaps"].append(row)
        self._save()
        self._log("Seed swap saved", f"Swap with {person} recorded", id=row["id"])
        return dict(row)

    def list_swaps(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in self._state["swaps"]]

    def complete_swap(self, swap_id: Any, note: Any = "") -> Dict[str, Any]:
        row = self._row("swaps", swap_id)
        if row.get("status") != "completed":
            row["status"] = "completed"
            row["completed_at"] = utc_stamp(self.clock)
        extra = _text(note, "note", limit=300)
        if extra:
            existing = str(row.get("notes") or "")
            row["notes"] = (existing + " " + extra).strip()[:500]
        self._save()
        self._log("Seed swap completed", "Swap marked completed", id=row["id"])
        return dict(row)

    # -- summary and sources ----------------------------------------------
    def summary(self) -> Dict[str, Any]:
        swaps = self._state["swaps"]
        return {
            "plantings": len(self._state["plantings"]),
            "germination_tests": len(self._state["germination_tests"]),
            "yields": self.yield_summary(),
            "seed_lots": len(self._state["seed_lots"]),
            "viability_tests": len(self._state["viability_tests"]),
            "swaps_open": sum(1 for row in swaps if row.get("status") == "open"),
            "swaps_completed": sum(
                1 for row in swaps if row.get("status") == "completed"
            ),
            "sources": self.sources(),
            "note": (
                "All numbers come from your own entries. Germination advice is "
                "general guidance, not a guarantee."
            ),
        }

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)


# ---------------------------------------------------------------------------
# plain formatting
# ---------------------------------------------------------------------------
def format_planting(row: Mapping[str, Any]) -> str:
    bits = [f"{row.get('id')}: {row.get('crop')}"]
    if row.get("variety"):
        bits[0] += f" ({row['variety']})"
    if row.get("location"):
        bits.append(f"at {row['location']}")
    if row.get("sow_date"):
        bits.append(f"sown {row['sow_date']}")
    if row.get("count") is not None:
        bits.append(f"{row['count']} seeds")
    if row.get("notes"):
        bits.append(f"note: {row['notes']}")
    return " | ".join(bits)


def format_lot(row: Mapping[str, Any]) -> str:
    bits = [f"{row.get('id')}: {row.get('crop')}"]
    if row.get("variety"):
        bits[0] += f" ({row['variety']})"
    if row.get("source"):
        bits.append(f"from {row['source']}")
    if row.get("saved_date"):
        bits.append(f"saved {row['saved_date']}")
    if row.get("notes"):
        bits.append(f"note: {row['notes']}")
    return " | ".join(bits)


def format_swap(row: Mapping[str, Any]) -> str:
    bits = [
        f"{row.get('id')}: {row.get('crop')} with {row.get('with')} [{row.get('status')}]",
        f"offered: {row.get('offered') or 'not set'}",
    ]
    if row.get("wanted"):
        bits.append(f"wanted: {row['wanted']}")
    if row.get("date"):
        bits.append(f"date {row['date']}")
    if row.get("notes"):
        bits.append(f"note: {row['notes']}")
    return " | ".join(bits)


def format_yield(row: Mapping[str, Any]) -> str:
    bits = [
        f"{row.get('id')}: {row.get('crop')} {row.get('amount')} {row.get('unit')}",
        f"on {row.get('date')}",
    ]
    if row.get("notes"):
        bits.append(f"note: {row['notes']}")
    return " | ".join(bits)


def format_summary(summary: Mapping[str, Any]) -> str:
    lines = [
        f"Plantings: {summary.get('plantings', 0)}",
        f"Germination tests: {summary.get('germination_tests', 0)}",
        f"Seed lots: {summary.get('seed_lots', 0)}",
        f"Viability tests: {summary.get('viability_tests', 0)}",
        f"Swaps: {summary.get('swaps_open', 0)} open, {summary.get('swaps_completed', 0)} completed",
    ]
    yields = summary.get("yields") or {}
    by_unit = yields.get("by_unit") or {}
    if by_unit:
        parts = [f"{total} {unit}" for unit, total in sorted(by_unit.items())]
        lines.append("Harvest totals: " + ", ".join(parts))
    else:
        lines.append("Harvest totals: none recorded yet")
    lines.append(str(summary.get("note") or ""))
    return "\n".join(line for line in lines if line)


# ---------------------------------------------------------------------------
# CLI hooks
# ---------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="summary",
        choices=[
            "planting-add",
            "planting-list",
            "germination",
            "yield-add",
            "yield-list",
            "lot-add",
            "lot-list",
            "viability",
            "swap-add",
            "swap-list",
            "swap-done",
            "summary",
            "sources",
        ],
        help="record plantings, germination, harvests, seed lots, viability or swaps",
    )
    parser.add_argument(
        "value",
        nargs="?",
        default="",
        help="entry id, crop or seed lot for the action",
    )
    parser.add_argument("--crop", default="", help="crop name")
    parser.add_argument("--variety", default="", help="variety or cultivar")
    parser.add_argument("--location", default="", help="garden bed or plot")
    parser.add_argument("--sow-date", dest="sow_date", default="", help="sow date YYYY-MM-DD")
    parser.add_argument("--count", default=None, help="number of seeds sown")
    parser.add_argument("--tested", default=None, help="seeds tested in a germination or viability test")
    parser.add_argument("--germinated", default=None, help="seeds that germinated")
    parser.add_argument("--amount", default=None, help="harvest amount")
    parser.add_argument("--unit", default="", help="harvest unit, for example kg or lb")
    parser.add_argument("--date", default="", help="harvest or swap date YYYY-MM-DD")
    parser.add_argument("--source", default="saved", help="seed lot source, for example saved or bought")
    parser.add_argument("--saved-date", dest="saved_date", default="", help="seed lot saved date YYYY-MM-DD")
    parser.add_argument("--with", dest="with_person", default="", help="person or group in a swap")
    parser.add_argument("--offered", default="", help="what you offer in a swap")
    parser.add_argument("--wanted", default="", help="what you want in a swap")
    parser.add_argument(
        "--status",
        default="open",
        choices=list(SWAP_STATUSES),
        help="swap status (default open)",
    )
    parser.add_argument("--notes", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "--workspace",
        default=".",
        help="workspace folder (default: current folder)",
    )


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def handle_cli(args: argparse.Namespace) -> int:
    ledger = SeedLedger(Path(getattr(args, "workspace", ".") or "."))
    action = getattr(args, "action", "summary") or "summary"
    as_json = bool(getattr(args, "json", False))
    value = getattr(args, "value", "") or ""
    try:
        if action == "planting-add":
            row = ledger.add_planting(
                getattr(args, "crop", "") or value,
                variety=args.variety,
                location=args.location,
                sow_date=args.sow_date,
                count=args.count,
                notes=args.notes,
            )
            if as_json:
                _print_json(row)
            else:
                print("Planting saved.")
                print(format_planting(row))
            return 0
        if action == "planting-list":
            rows = ledger.list_plantings()
            if as_json:
                _print_json({"plantings": rows, "count": len(rows)})
            elif not rows:
                print("No plantings are saved yet. Add one with: offgrid seeds planting-add --crop Tomato")
            else:
                for row in rows:
                    print(format_planting(row))
            return 0
        if action == "germination":
            if args.tested is None or args.germinated is None:
                print("Give --tested and --germinated counts for the germination test.")
                return 2
            planting_id = value or args.crop
            row = ledger.record_germination(
                planting_id,
                args.tested,
                args.germinated,
                notes=args.notes,
            )
            if as_json:
                _print_json(row)
            else:
                print(f"Germination test saved for {row['crop']}.")
                print(format_interpretation(row))
            return 0
        if action == "yield-add":
            if args.amount is None or not str(args.unit or "").strip():
                print("Give --amount and --unit for the harvest.")
                return 2
            row = ledger.add_yield(
                value or args.crop,
                args.amount,
                args.unit,
                date=args.date,
                notes=args.notes,
            )
            if as_json:
                _print_json(row)
            else:
                print("Harvest saved.")
                print(format_yield(row))
            return 0
        if action == "yield-list":
            rows = ledger.yields(value or args.crop)
            if as_json:
                _print_json(
                    {
                        "yields": rows,
                        "count": len(rows),
                        "summary": ledger.yield_summary(),
                    }
                )
            elif not rows:
                print("No harvests are recorded yet.")
            else:
                for row in rows:
                    print(format_yield(row))
                summary = ledger.yield_summary()
                parts = [
                    f"{total} {unit}"
                    for unit, total in sorted((summary.get("by_unit") or {}).items())
                ]
                print("Totals: " + (", ".join(parts) if parts else "none"))
            return 0
        if action == "lot-add":
            row = ledger.add_seed_lot(
                getattr(args, "crop", "") or value,
                variety=args.variety,
                source=args.source,
                saved_date=args.saved_date,
                notes=args.notes,
            )
            if as_json:
                _print_json(row)
            else:
                print("Seed lot saved.")
                print(format_lot(row))
            return 0
        if action == "lot-list":
            rows = ledger.list_seed_lots()
            if as_json:
                _print_json({"seed_lots": rows, "count": len(rows)})
            elif not rows:
                print("No seed lots are saved yet. Add one with: offgrid seeds lot-add --crop Bean")
            else:
                for row in rows:
                    print(format_lot(row))
            return 0
        if action == "viability":
            if args.tested is None or args.germinated is None:
                print("Give --tested and --germinated counts for the viability test.")
                return 2
            row = ledger.test_viability(
                value or args.crop,
                args.tested,
                args.germinated,
                notes=args.notes,
            )
            if as_json:
                _print_json(row)
            else:
                print(f"Viability test saved for {row['crop']} seed lot.")
                print(format_interpretation(row))
            return 0
        if action == "swap-add":
            row = ledger.add_swap(
                value or args.crop,
                args.with_person,
                offered=args.offered,
                wanted=args.wanted,
                status=args.status,
                date=args.date,
                notes=args.notes,
            )
            if as_json:
                _print_json(row)
            else:
                print("Seed swap saved.")
                print(format_swap(row))
            return 0
        if action == "swap-list":
            rows = ledger.list_swaps()
            if as_json:
                _print_json({"swaps": rows, "count": len(rows)})
            elif not rows:
                print("No seed swaps are saved yet.")
            else:
                for row in rows:
                    print(format_swap(row))
            return 0
        if action == "swap-done":
            row = ledger.complete_swap(value, note=args.notes)
            if as_json:
                _print_json(row)
            else:
                print("Seed swap marked completed.")
                print(format_swap(row))
            return 0
        if action == "sources":
            rows = ledger.sources()
            if as_json:
                _print_json({"sources": rows})
            else:
                for item in rows:
                    print(f"- {item['publisher']}, {item['title']} ({item['url']})")
                    print(f"  {item['supports']}")
            return 0
        summary = ledger.summary()
        if as_json:
            _print_json(summary)
        else:
            print(format_summary(summary))
        return 0
    except (SeedError, OSError) as exc:
        print(f"Seeds could not finish: {exc}")
        return 2
