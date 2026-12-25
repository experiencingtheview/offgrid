"""Garden That Feeds You: local harvest forecast and preservation safety.

OffGrid forecasts harvest windows from the owner's planting date and days to
maturity, keeps a local harvest log and checks a preservation plan against
sourced botulism and food-safety rules.  It is not a crop database, a tested
recipe or a guarantee that home-preserved food is safe.

Limits, stated plainly:

* Harvest dates are estimates from owner-entered planting dates and days to
  maturity.  OffGrid has no soil, weather feed or crop maturity database.
* Preservation plans are safety checklists, not tested recipes.  Follow the
  current USDA Complete Guide to Home Canning and current tested recipes.
* Low-acid foods must be pressure canned.  A boiling water canner or an
  electric multi-cooker does not protect against botulism.
* You cannot see, smell or taste the botulism toxin.  Never taste suspect
  food.  Throw it out when in doubt.
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from .field_log import FieldLogError, record as log_record
from .field_sources import format_safety_text, source_records
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "garden.json"
SCHEMA_VERSION = 1
MAX_PLANTINGS = 300
MAX_HARVESTS = 2000
MAX_PLANS = 500
MAX_NAME = 120
MAX_TEXT = 500
MAX_BODY = 4000

METHODS = ("can", "freeze", "dry", "root_cellar", "ferment", "other")
ACIDITIES = ("low", "high", "unknown")

LIMITS = (
    "Harvest dates are estimates from owner-entered planting dates and days "
    "to maturity. OffGrid has no soil data, weather feed or crop database. "
    "Preservation plans are safety checklists, not tested recipes or a "
    "guarantee of safety. Always follow the current USDA Complete Guide to "
    "Home Canning and up-to-date tested recipes for the food, jar size and "
    "altitude. Low-acid foods need pressure canning; never use a boiling "
    "water canner or electric multi-cooker for low-acid foods. Never taste "
    "suspect food."
)

PRIVACY_NOTE = (
    "Garden plantings, harvests and preservation notes stay local and "
    "unencrypted under .offgrid/field. Nothing is uploaded and there is no "
    "cloud sync. Keep the device private."
)

SAFETY_SOURCE_IDS = (
    "cdc-botulism-home-canning",
    "fsis-botulism",
    "fsis-shelf-stable",
    "fsis-food-safety",
    "nws-heat",
    "nws-cold",
    "nws-flood",
    "ready-power-outages",
    "epa-composting-home",
)


class GardenError(ValueError):
    """Bad garden input."""


class GardenRefused(GardenError):
    """A preservation plan was refused.  Carries the refusal and stored plan."""

    def __init__(self, message: str, *, block: Optional[Mapping[str, Any]] = None,
                 plan: Optional[Mapping[str, Any]] = None) -> None:
        super().__init__(message)
        self.block: Dict[str, Any] = copy.deepcopy(dict(block or {}))
        self.plan: Dict[str, Any] = copy.deepcopy(dict(plan or {}))


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _clean(value: Any, limit: int = MAX_TEXT) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit]


def _require_text(value: Any, label: str, limit: int = MAX_TEXT) -> str:
    text = _clean(value, limit)
    if not text:
        raise GardenError(f"{label} is required")
    return text


def _number(value: Any, label: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool):
        raise GardenError(f"{label} must be a number")
    try:
        num = float(value)
    except (TypeError, ValueError):
        raise GardenError(f"{label} must be a number") from None
    if num != num or num < minimum or num > maximum:
        raise GardenError(f"{label} must be between {minimum:g} and {maximum:g}")
    return num


def _whole(value: Any, label: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool):
        raise GardenError(f"{label} must be a whole number")
    try:
        num = int(str(value).strip())
    except (TypeError, ValueError):
        raise GardenError(f"{label} must be a whole number") from None
    if num < minimum or num > maximum:
        raise GardenError(f"{label} must be between {minimum} and {maximum}")
    return num


def _parse_date(value: Any, label: str) -> date:
    text = _clean(value, 40)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        raise GardenError(f"{label} must use YYYY-MM-DD")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise GardenError(f"{label} is not a valid date") from None


def _clock_today(clock: Optional[Callable[[], float]] = None) -> date:
    if clock is not None:
        try:
            return datetime.fromtimestamp(float(clock()), tz=timezone.utc).date()
        except (TypeError, ValueError, OSError):
            pass
    return datetime.now(timezone.utc).date()


def _state_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _empty_state() -> Dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "plantings": [],
        "harvests": [],
        "plans": [],
    }


def _load_state(root: Path) -> Dict[str, Any]:
    raw = read_private_json(root, _state_path(root))
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    plantings = raw.get("plantings") if isinstance(raw.get("plantings"), list) else []
    harvests = raw.get("harvests") if isinstance(raw.get("harvests"), list) else []
    plans = raw.get("plans") if isinstance(raw.get("plans"), list) else []
    # Keep every stored row on load, but normalize fields that later code
    # converts to numbers. New writes refuse at the cap instead of dropping.
    for row in plantings:
        if isinstance(row, Mapping):
            cleaned = _clean_planting(row)
            if cleaned is not None:
                state["plantings"].append(cleaned)
    for row in harvests:
        if not isinstance(row, Mapping):
            continue
        item = dict(row)
        try:
            item["quantity"] = float(item.get("quantity") or 0.0)
        except (TypeError, ValueError):
            item["quantity"] = 0.0
        state["harvests"].append(item)
    for row in plans:
        if isinstance(row, Mapping):
            cleaned = _clean_plan(row)
            if cleaned is not None:
                state["plans"].append(cleaned)
    return state


def _block(
    hazard: str,
    *,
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


def _general_safety() -> Dict[str, Any]:
    return _block(
        "Garden harvest and home preservation",
        why=(
            "Home-canned low-acid foods can grow the botulism toxin, which you "
            "cannot see, smell or taste; a small taste can be deadly. Garden "
            "work also brings heat, cold and flood hazards, and spoiled food "
            "after a power outage can cause illness."
        ),
        recognize=(
            "Leaking, bulging or swollen jars, damaged or cracked containers, "
            "liquid or foam spurting when opened, or food that is discolored, "
            "moldy or smells bad. Also watch for hot or cold weather, flood "
            "water, and a refrigerator above 40 F or freezer above 0 F."
        ),
        safe_procedure=(
            "Follow the current USDA Complete Guide to Home Canning and "
            "tested recipes for the food, jar size and altitude. Pressure "
            "can low-acid foods; never use a boiling water canner or an "
            "electric multi-cooker for them. Boil home-canned tomatoes and all "
            "low-acid home-canned foods for 10 minutes below 1,000 feet, adding "
            "1 minute for each 1,000 feet of elevation. Label and date jars and "
            "store them clean, cool and dark, not above 95 F. Refrigerate "
            "leftovers within 2 hours (1 hour above 90 F). Keep fridge food at "
            "40 F or below and freezer at 0 F or below. Stay out of flood water "
            "and protect yourself from heat and cold."
        ),
        stop_and_get_help=(
            "Never taste food to check if it is safe; throw out any suspect "
            "container without tasting it. If a person has signs of botulism "
            "such as difficulty swallowing or breathing, blurred vision or "
            "weakness, call local emergency services immediately. For "
            "poisoning help contact Poison Help; for flood, heat or cold "
            "emergencies call local emergency services."
        ),
        source_ids=SAFETY_SOURCE_IDS,
    )


def _can_low_safety() -> Dict[str, Any]:
    return _block(
        "Botulism risk with low-acid home canning",
        why=(
            "Low-acid foods have a pH higher than 4.6. They include fresh "
            "vegetables, figs, meats, poultry, fish, seafood and some tomatoes. "
            "Home-canned vegetables are the most common cause of botulism "
            "outbreaks in the United States. You cannot see, smell or taste the "
            "toxin."
        ),
        recognize=(
            "Low-acid food put up in a boiling water canner, water bath or "
            "electric multi-cooker, an untested or old recipe, or a jar that is "
            "leaking, bulging, swollen or damaged, spurts or foams when opened, "
            "or is discolored, moldy or smells bad."
        ),
        safe_procedure=(
            "Pressure canning is the only recommended method for low-acid "
            "foods. Use a recommended pressure canner, a current USDA guide "
            "tested recipe, the correct processing time and pressure for the "
            "food, jar size and altitude, an accurate gauge, clean gaskets, "
            "proper venting and the maker's cooling steps. Never use a boiling "
            "water canner or an electric multi-cooker even if it has a canning "
            "button. Label and date jars, store cool and dark, and boil all "
            "low-acid home-canned foods for 10 minutes below 1,000 feet plus 1 "
            "minute for each 1,000 feet of elevation before eating."
        ),
        stop_and_get_help=(
            "Never taste suspect food. Throw out any leaking, bulging, "
            "swollen, damaged or abnormal container without tasting it. If a "
            "person has difficulty swallowing or breathing, blurred vision, "
            "weakness or other signs of botulism, call local emergency "
            "services immediately."
        ),
        source_ids=("cdc-botulism-home-canning", "fsis-botulism", "fsis-shelf-stable"),
    )


def _can_high_safety() -> Dict[str, Any]:
    return _block(
        "Home canning safety for high-acid food",
        why=(
            "Acidic foods such as most fruits, tomatoes and pickles can be "
            "processed in a water bath canner when a tested recipe is followed. "
            "Some tomatoes are borderline, and untested recipes, wrong "
            "processing times or damaged jars can still spoil."
        ),
        recognize=(
            "An untested or old recipe, an electric multi-cooker used instead "
            "of a tested canner, or a jar that is leaking, bulging, swollen, "
            "damaged, foamy, discolored, moldy or smells bad."
        ),
        safe_procedure=(
            "Use a current USDA guide tested recipe and the right processing "
            "time for the food, jar size and altitude. Use a boiling water "
            "canner or pressure canner as the tested recipe directs, never an "
            "electric multi-cooker. Label and date jars and store them clean, "
            "cool and dark. Boil home-canned tomatoes and foods containing "
            "home-canned tomatoes for 10 minutes below 1,000 feet, adding 1 "
            "minute for each 1,000 feet of elevation. Refrigerate after opening."
        ),
        stop_and_get_help=(
            "Throw out any leaking, bulging, swollen, damaged or abnormal "
            "container without tasting it. If a person has signs of botulism "
            "such as difficulty swallowing or breathing, blurred vision or "
            "weakness, call local emergency services immediately."
        ),
        source_ids=("cdc-botulism-home-canning", "fsis-botulism", "fsis-shelf-stable"),
    )


def _freeze_safety() -> Dict[str, Any]:
    return _block(
        "Freezer preservation and power-outage food safety",
        why=(
            "Freezing slows spoilage but does not make unsafe food safe. A "
            "freezer above 0 F or food held above 40 F for more than 2 hours "
            "can spoil, and leftovers left out too long can grow bacteria."
        ),
        recognize=(
            "A freezer thermometer above 0 F, an outage or opened door, a "
            "refrigerator above 40 F, food above 40 F for more than 2 hours, "
            "or thawed food that is warm or smells bad."
        ),
        safe_procedure=(
            "Keep the freezer at 0 F or below and the refrigerator at 40 F or "
            "below. Cool food promptly and refrigerate leftovers within 2 "
            "hours (1 hour if it is above 90 F). Label and date packages, use "
            "airtight packaging and thaw in the refrigerator. During an outage "
            "keep doors closed; a full freezer holds about 48 hours and a "
            "half-full freezer about 24 hours. Discard food held above 40 F "
            "for more than 2 hours, or when in doubt."
        ),
        stop_and_get_help=(
            "Do not eat suspect food; when in doubt throw it out. For severe "
            "foodborne illness symptoms call local emergency services, and for "
            "local food-safety rules call the local health department."
        ),
        source_ids=("fsis-food-safety", "ready-power-outages", "fsis-botulism"),
    )


def _preserve_method_safety(method: str) -> Dict[str, Any]:
    if method == "dry":
        return _block(
            "Home drying safety",
            why=(
                "Improperly preserved foods, including foods dried without "
                "tested instructions, can grow harmful germs or mold. OffGrid "
                "does not supply drying times or temperatures."
            ),
            recognize=(
                "An untested method, food that is not fully dry, mold, damp "
                "packages, off smells or damaged containers."
            ),
            safe_procedure=(
                "Use only current tested USDA or extension drying instructions "
                "for the food. Dry food thoroughly, cool it, pack it in clean "
                "airtight containers in a cool dark place, label and date it, "
                "and check it for mold or moisture before use. Throw out food "
                "that looks or smells wrong."
            ),
            stop_and_get_help=(
                "Never taste suspect food. For signs of botulism such as "
                "difficulty swallowing or breathing, blurred vision or "
                "weakness call local emergency services immediately; for "
                "poisoning help contact Poison Help."
            ),
            source_ids=("cdc-botulism-home-canning", "fsis-shelf-stable", "fsis-botulism"),
        )
    if method == "ferment":
        return _block(
            "Home fermentation botulism risk",
            why=(
                "Improperly fermented foods are common sources of foodborne "
                "botulism. The toxin cannot be seen, smelled or tasted, and "
                "not every spoilage sign appears."
            ),
            recognize=(
                "An untested or improvised ferment, wrong acidity or salt, "
                "unclean containers, mold, slime, off smell, or a container "
                "that spurts or foams."
            ),
            safe_procedure=(
                "Use only a current tested USDA or extension fermenting "
                "instructions and recipe. Keep containers clean, follow the "
                "stated acidity, salt, time and temperature, label and date, "
                "refrigerate after opening, and throw out any suspect batch "
                "without tasting it."
            ),
            stop_and_get_help=(
                "Throw out suspect food without tasting it. If a person has "
                "difficulty swallowing or breathing, blurred vision, weakness "
                "or other signs of botulism, call local emergency services "
                "immediately."
            ),
            source_ids=("cdc-botulism-home-canning", "fsis-botulism"),
        )
    if method == "root_cellar":
        return _block(
            "Root cellar storage safety",
            why=(
                "Root cellar storage can spoil produce when temperature, "
                "humidity, airflow or cleaning are wrong, and improperly "
                "preserved food can carry harmful germs."
            ),
            recognize=(
                "Mold, rot, soft or oozing produce, damp walls, pests, strong "
                "off smells, or food stored without a tested method."
            ),
            safe_procedure=(
                "Use current tested extension guidance for the crop. Keep the "
                "cellar clean, cool, dark and ventilated, keep produce dry and "
                "off the floor, inspect regularly, remove spoiled items safely "
                "and never eat moldy, rotting or suspect food."
            ),
            stop_and_get_help=(
                "Do not taste suspect food; throw it out. For poisoning or "
                "severe illness call local emergency services or Poison Help."
            ),
            source_ids=("fsis-shelf-stable", "fsis-botulism", "cdc-botulism-home-canning"),
        )
    return _general_safety()


def _refusal(
    hazard: str,
    *,
    why: str,
    recognize: str,
    safe_procedure: str,
    stop_and_get_help: str,
    source_ids: Sequence[str],
) -> Dict[str, Any]:
    return _block(
        hazard,
        why=why,
        recognize=recognize,
        safe_procedure=safe_procedure,
        stop_and_get_help=stop_and_get_help,
        source_ids=source_ids,
    )


def _norm_equipment(value: Any) -> str:
    text = _clean(value, 200).lower().replace("-", "_").replace(" ", "_")
    return re.sub(r"_+", "_", text).strip("_")


def _equipment_phrases(value: Any) -> List[str]:
    """Split equipment text into positive phrases; drop negated items."""
    text = _clean(value, 200).lower()
    phrases: List[str] = []
    for piece in re.split(r"[;,]", text):
        for part in re.split(r"\b(?:and|or|with|plus)\b", piece):
            words = re.sub(r"[^a-z0-9]+", " ", part).split()
            if not words:
                continue
            if any(
                word in ("no", "not", "without", "never", "absent", "missing")
                for word in words
            ):
                continue
            phrases.append("_" + "_".join(words) + "_")
    return phrases


def _clean_planting(raw: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    name = _clean(raw.get("name"), MAX_NAME)
    if not name or not raw.get("id"):
        return None
    try:
        days = int(str(raw.get("days_to_maturity") or 0).strip())
    except (TypeError, ValueError):
        days = 0
    try:
        window = int(str(raw.get("window_days") or 0).strip())
    except (TypeError, ValueError):
        window = 0
    return {
        "id": str(raw.get("id")),
        "name": name,
        "variety": _clean(raw.get("variety"), MAX_NAME),
        "bed": _clean(raw.get("bed"), MAX_NAME),
        "planted_date": _clean(raw.get("planted_date"), 20),
        "days_to_maturity": days,
        "window_days": window,
        "note": _clean(raw.get("note"), MAX_TEXT),
        "created_at": _clean(raw.get("created_at"), 40),
    }


def _build_planting(
    name: str,
    planted_iso: str,
    days: int,
    window: int,
    variety: str,
    bed: str,
    note: str,
    created_at: str,
) -> Dict[str, Any]:
    return {
        "id": uuid.uuid4().hex[:10],
        "name": name,
        "variety": _clean(variety, MAX_NAME),
        "bed": _clean(bed, MAX_NAME),
        "planted_date": planted_iso,
        "days_to_maturity": days,
        "window_days": window,
        "note": _clean(note, MAX_TEXT),
        "created_at": created_at,
    }


def _clean_plan(raw: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    if not raw.get("id") or not raw.get("produce"):
        return None
    row = dict(raw)
    row.setdefault("allowed", False)
    row.setdefault("steps", [])
    row.setdefault("warnings", [])
    row.setdefault("refusal", None)
    return row


# ---------------------------------------------------------------------------
# planner
# ---------------------------------------------------------------------------
class GardenPlanner:
    """Local harvest forecast, harvest log and preservation safety checks."""

    def __init__(self, root: Path, *, clock: Optional[Callable[[], float]] = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    # -- state -------------------------------------------------------------
    def _now(self) -> str:
        try:
            return utc_stamp(self.clock)
        except Exception:  # pragma: no cover - defensive fallback
            return datetime.now(timezone.utc).isoformat(timespec="seconds")

    def _today(self) -> date:
        return _clock_today(self.clock)

    def _load(self) -> Dict[str, Any]:
        return _load_state(self.root)

    def _save(self, state: Mapping[str, Any]) -> None:
        path = _state_path(self.root)
        if not safe_state_path(self.root, path):
            raise GardenError("the garden state path is not safe to write")
        write_private_json(
            self.root,
            path,
            state,
            error_cls=GardenError,
            invalid_message="the garden state path is not safe to write",
            failure_prefix="the garden state could not be saved",
        )

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        try:
            log_record(self.root, category, "garden", title, detail, meta=meta, clock=self.clock)
        except (FieldLogError, OSError, TypeError, ValueError):
            pass

    # -- plantings and harvest forecast -----------------------------------
    def add_planting(
        self,
        name: Any,
        planted_date: Any,
        days_to_maturity: Any,
        *,
        window_days: Any = 7,
        variety: Any = "",
        bed: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        clean_name = _require_text(name, "planting name", MAX_NAME)
        planted = _parse_date(planted_date, "planted date")
        days = _whole(days_to_maturity, "days to maturity", 1, 730)
        window = _whole(window_days, "window days", 0, 60)
        state = self._load()
        if len(state["plantings"]) >= MAX_PLANTINGS:
            raise GardenError(
                f"planting limit reached ({MAX_PLANTINGS}). No old records were removed; keep the current list first."
            )
        record = _build_planting(
            clean_name, planted.isoformat(), days, window, variety, bed, note, self._now()
        )
        state["plantings"].append(record)
        self._save(state)
        self._log(
            "action",
            "Planting added",
            f"{clean_name}: planted {planted.isoformat()}, {days} days to maturity.",
            planting_id=record["id"],
        )
        return {"ok": True, "planting": copy.deepcopy(record), "note": "Owner-entered days to maturity; estimate only."}

    def _find(self, state: Mapping[str, Any], ident: Any, key: str, label: str) -> Dict[str, Any]:
        needle = _clean(ident, 240).lower()
        if not needle:
            raise GardenError(f"{label} id is required")
        for row in state.get(key) or []:
            if str(row.get("id", "")).lower() == needle:
                return row
        for row in state.get(key) or []:
            if str(row.get("name", "")).lower() == needle:
                return row
        raise GardenError(f"{label} not found: {_clean(ident, 80)}")

    def show_planting(self, planting_id: Any) -> Dict[str, Any]:
        state = self._load()
        return copy.deepcopy(self._find(state, planting_id, "plantings", "planting"))

    def list_plantings(self) -> List[Dict[str, Any]]:
        return [copy.deepcopy(row) for row in self._load()["plantings"]]

    def forecast(self, *, as_of: Any = None, days_ahead: Any = 30) -> Dict[str, Any]:
        today = _parse_date(as_of, "as of date") if _clean(as_of) else self._today()
        ahead = _whole(days_ahead, "days ahead", 1, 365)
        state = self._load()
        upcoming: List[Dict[str, Any]] = []
        overdue: List[Dict[str, Any]] = []
        harvested: List[Dict[str, Any]] = []
        harvested_ids = {str(row.get("planting_id", "")) for row in state["harvests"]}
        for row in state["plantings"]:
            try:
                planted = date.fromisoformat(str(row.get("planted_date")))
            except ValueError:
                continue
            earliest = planted + timedelta(days=int(row.get("days_to_maturity") or 0))
            latest = earliest + timedelta(days=int(row.get("window_days") or 0))
            days_until = (earliest - today).days
            if row["id"] in harvested_ids:
                status = "harvested"
            elif today > latest:
                status = "overdue"
            elif earliest <= today <= latest:
                status = "due_now"
            elif days_until <= ahead:
                status = "soon"
            else:
                status = "later"
            item = {
                "planting_id": row["id"],
                "name": row["name"],
                "variety": row.get("variety", ""),
                "earliest": earliest.isoformat(),
                "latest": latest.isoformat(),
                "days_until": days_until,
                "status": status,
                "note": "Owner-entered days to maturity; estimate only.",
            }
            if status in ("due_now", "soon"):
                upcoming.append(item)
            elif status == "overdue":
                overdue.append(item)
            elif status == "harvested":
                harvested.append(item)
        upcoming.sort(key=lambda item: (item["earliest"], item["name"].lower()))
        overdue.sort(key=lambda item: (item["latest"], item["name"].lower()))
        harvested.sort(key=lambda item: (item["latest"], item["name"].lower()))
        return {
            "ok": True,
            "as_of": today.isoformat(),
            "days_ahead": ahead,
            "upcoming": copy.deepcopy(upcoming),
            "overdue": copy.deepcopy(overdue),
            "harvested": copy.deepcopy(harvested),
            "total_plantings": len(state["plantings"]),
            "note": (
                "Harvest windows are estimates from owner-entered planting dates "
                "and days to maturity. Check the crop and weather yourself."
            ),
            "safety": _general_safety(),
            "limits": LIMITS,
        }

    def succession_plan(
        self,
        name: Any,
        start_date: Any,
        *,
        days_to_maturity: Any,
        interval_days: Any = 14,
        rounds: Any = 4,
        window_days: Any = 7,
        variety: Any = "",
        bed: Any = "",
        as_of: Any = None,
        note: Any = "",
    ) -> Dict[str, Any]:
        """Build a staggered planting schedule from owner-entered maturity days."""
        clean_name = _require_text(name, "planting name", MAX_NAME)
        start = _parse_date(start_date, "start date")
        days = _whole(days_to_maturity, "days to maturity", 1, 730)
        interval = _whole(interval_days, "interval days", 1, 365)
        round_count = _whole(rounds, "rounds", 1, 24)
        window = _whole(window_days, "window days", 0, 60)
        today = _parse_date(as_of, "as of date") if _clean(as_of) else self._today()
        schedule: List[Dict[str, Any]] = []
        previous_earliest: Optional[date] = None
        previous_latest: Optional[date] = None
        try:
            for index in range(round_count):
                planted = start + timedelta(days=interval * index)
                earliest = planted + timedelta(days=days)
                latest = earliest + timedelta(days=window)
                days_until = (earliest - today).days
                if today > latest:
                    status = "window_passed"
                elif earliest <= today <= latest:
                    status = "due_now"
                elif days_until <= 30:
                    status = "soon"
                else:
                    status = "scheduled"
                overlap_days = 0
                if previous_earliest is not None and previous_latest is not None:
                    overlap_end = min(latest, previous_latest)
                    overlap_start = max(earliest, previous_earliest)
                    if overlap_end >= overlap_start:
                        overlap_days = (overlap_end - overlap_start).days + 1
                schedule.append(
                    {
                        "round": index + 1,
                        "planted_date": planted.isoformat(),
                        "earliest": earliest.isoformat(),
                        "latest": latest.isoformat(),
                        "days_until": days_until,
                        "status": status,
                        "overlap_with_previous_days": overlap_days,
                    }
                )
                previous_earliest = earliest
                previous_latest = latest
        except OverflowError:
            raise GardenError(
                "succession dates are out of range; choose an earlier start date or fewer rounds"
            ) from None
        return {
            "ok": True,
            "name": clean_name,
            "variety": _clean(variety, MAX_NAME),
            "bed": _clean(bed, MAX_NAME),
            "owner_note": _clean(note, MAX_TEXT),
            "start_date": start.isoformat(),
            "interval_days": interval,
            "rounds_requested": round_count,
            "days_to_maturity": days,
            "window_days": window,
            "as_of": today.isoformat(),
            "rounds": schedule,
            "has_overlap": any(row["overlap_with_previous_days"] > 0 for row in schedule),
            "note": (
                "Dates are estimates from owner-entered maturity days and a chosen "
                "interval. They are a planning aid, not a crop calendar. Check local "
                "frost, heat and weather yourself."
            ),
            "safety": _general_safety(),
            "limits": LIMITS,
        }

    def apply_succession(
        self,
        name: Any,
        start_date: Any,
        *,
        days_to_maturity: Any,
        interval_days: Any = 14,
        rounds: Any = 4,
        window_days: Any = 7,
        variety: Any = "",
        bed: Any = "",
        as_of: Any = None,
        note: Any = "",
    ) -> Dict[str, Any]:
        """Save each round of a succession plan as a planting in one write."""
        plan = self.succession_plan(
            name,
            start_date,
            days_to_maturity=days_to_maturity,
            interval_days=interval_days,
            rounds=rounds,
            window_days=window_days,
            variety=variety,
            bed=bed,
            as_of=as_of,
            note=note,
        )
        state = self._load()
        if len(state["plantings"]) + len(plan["rounds"]) > MAX_PLANTINGS:
            raise GardenError(
                f"planting limit reached ({MAX_PLANTINGS}). No records were changed; keep the current list under the limit first."
            )
        now = self._now()
        created: List[Dict[str, Any]] = []
        for round_row in plan["rounds"]:
            record = _build_planting(
                plan["name"],
                round_row["planted_date"],
                plan["days_to_maturity"],
                plan["window_days"],
                plan["variety"],
                plan["bed"],
                plan["owner_note"],
                now,
            )
            state["plantings"].append(record)
            created.append(copy.deepcopy(record))
        self._save(state)
        self._log(
            "action",
            "Succession plantings added",
            f"{plan['name']}: {len(created)} round(s) saved from succession plan.",
        )
        return {
            "ok": True,
            "name": plan["name"],
            "start_date": plan["start_date"],
            "created": created,
            "count": len(created),
            "note": (
                "Succession rounds saved as plantings. Harvest dates stay "
                "estimates from owner-entered maturity days."
            ),
            "safety": _general_safety(),
            "limits": LIMITS,
        }

    # -- harvests ----------------------------------------------------------
    def log_harvest(
        self,
        planting_id: Any,
        quantity: Any,
        *,
        unit: Any = "lb",
        date: Any = None,
        note: Any = "",
    ) -> Dict[str, Any]:
        amount = _number(quantity, "harvest quantity", 0.01, 100000.0)
        unit_text = _clean(unit, 24) or "lb"
        when = _parse_date(date, "harvest date") if _clean(date) else self._today()
        state = self._load()
        planting = self._find(state, planting_id, "plantings", "planting")
        row = {
            "id": uuid.uuid4().hex[:10],
            "planting_id": planting["id"],
            "name": planting["name"],
            "quantity": round(amount, 2),
            "unit": unit_text,
            "date": when.isoformat(),
            "note": _clean(note, MAX_TEXT),
            "logged_at": self._now(),
        }
        if len(state["harvests"]) >= MAX_HARVESTS:
            raise GardenError(
                f"harvest limit reached ({MAX_HARVESTS}). No old records were removed; keep the current list first."
            )
        state["harvests"].append(row)
        self._save(state)
        self._log(
            "action",
            "Harvest logged",
            f"{planting['name']}: {row['quantity']:g} {unit_text} on {row['date']}.",
            planting_id=planting["id"],
            harvest_id=row["id"],
        )
        return {"ok": True, "harvest": copy.deepcopy(row)}

    def list_harvests(self) -> List[Dict[str, Any]]:
        return [copy.deepcopy(row) for row in self._load()["harvests"]]

    def harvest_summary(self) -> Dict[str, Any]:
        rows = self._load()["harvests"]
        by_unit: Dict[str, float] = {}
        by_planting: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            unit = str(row.get("unit") or "lb")
            try:
                qty = float(row.get("quantity") or 0.0)
            except (TypeError, ValueError):
                qty = 0.0
            by_unit[unit] = round(by_unit.get(unit, 0.0) + qty, 2)
            key = str(row.get("planting_id") or row.get("name") or "")
            entry = by_planting.setdefault(
                key, {"planting_id": key, "name": row.get("name", ""), "totals": {}}
            )
            entry["totals"][unit] = round(entry["totals"].get(unit, 0.0) + qty, 2)
        return {
            "ok": True,
            "harvest_count": len(rows),
            "by_unit": by_unit,
            "by_planting": list(by_planting.values()),
            "note": "Owner-entered harvest totals only. No prices, money or sales.",
        }

    # -- preservation safety ----------------------------------------------
    def plan_preservation(
        self,
        produce: Any,
        method: Any,
        *,
        acidity: Any = "unknown",
        tested_recipe: Any = False,
        equipment: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        clean_produce = _require_text(produce, "produce", MAX_NAME)
        clean_method = _clean(method, 30).lower()
        if clean_method not in METHODS:
            raise GardenError("method must be one of: " + ", ".join(METHODS))
        clean_acidity = _clean(acidity, 20).lower() or "unknown"
        if clean_acidity not in ACIDITIES:
            raise GardenError("acidity must be low, high or unknown")
        if not isinstance(tested_recipe, bool):
            raise GardenError("tested_recipe must be true or false")
        equip = _norm_equipment(equipment)
        phrases = _equipment_phrases(equipment)

        def _has_words(*groups: Sequence[str]) -> bool:
            for phrase in phrases:
                if any(
                    all(f"_{word}_" in phrase for word in group) for group in groups
                ):
                    return True
            return False

        has_pressure = _has_words(
            ("pressure", "canner"),
            ("pressure", "can"),
            ("pressure", "canning"),
        )
        has_water_bath = _has_words(
            ("boiling", "water"),
            ("water", "bath"),
            ("waterbath",),
        )
        has_multicooker = _has_words(
            ("multicooker",),
            ("multi", "cooker"),
            ("electric", "cooker"),
        )
        now = self._now()
        state = self._load()
        plan_id = uuid.uuid4().hex[:10]
        steps: List[str] = []
        warnings: List[Dict[str, Any]] = []
        refusal: Optional[Dict[str, Any]] = None
        allowed = False

        if clean_method == "can":
            if clean_acidity == "unknown":
                refusal = _refusal(
                    "Unknown acidity for canning",
                    why=(
                        "Safe canning depends on the food acidity: low-acid "
                        "(pH higher than 4.6) or high-acid. Guessing the "
                        "acidity can allow botulism toxin to form, and you "
                        "cannot see, smell or taste it."
                    ),
                    recognize=(
                        "Not knowing the tested recipe's acidity group, or "
                        "treating vegetables, meats, poultry, fish, seafood, "
                        "figs or some tomatoes as high-acid."
                    ),
                    safe_procedure=(
                        "Use a current USDA Complete Guide to Home Canning or "
                        "extension tested recipe that states the acidity group. "
                        "Low-acid foods need a pressure canner; do not use a "
                        "boiling water canner or electric multi-cooker for "
                        "them."
                    ),
                    stop_and_get_help=(
                        "Do not can the food until you know its tested method. "
                        "Throw out any suspect jar without tasting it. Call "
                        "local emergency services for signs of botulism such "
                        "as difficulty swallowing or breathing."
                    ),
                    source_ids=("cdc-botulism-home-canning", "fsis-botulism"),
                )
            elif clean_acidity == "low":
                if not has_pressure and (has_multicooker or has_water_bath or equip):
                    refusal = _refusal(
                        "Low-acid food cannot be water-bath or multi-cooker canned",
                        why=(
                            "Pressure canning is the only recommended method "
                            "for low-acid foods. A boiling water canner or "
                            "electric multi-cooker does not get hot enough to "
                            "destroy botulism spores, and you cannot see, smell "
                            "or taste the toxin."
                        ),
                        recognize=(
                            f"Low-acid {clean_produce} planned with "
                            f"{equip or 'no pressure canner'}. Low-acid foods "
                            "include fresh vegetables, figs, meats, poultry, "
                            "fish, seafood and some tomatoes."
                        ),
                        safe_procedure=(
                            "Use a recommended pressure canner and a current "
                            "USDA guide tested recipe with the right time and "
                            "pressure for the food, jar size and altitude. Do "
                            "not use a boiling water canner or electric "
                            "multi-cooker even if it has a canning button. "
                            "Check the gauge, vent and cool as directed, label "
                            "and date jars, and boil low-acid home-canned food "
                            "for 10 minutes below 1,000 feet plus 1 minute per "
                            "1,000 feet of elevation before eating."
                        ),
                        stop_and_get_help=(
                            "Throw out leaking, bulging, swollen, damaged or "
                            "abnormal jars without tasting. Call local "
                            "emergency services immediately for difficulty "
                            "swallowing or breathing, blurred vision or "
                            "weakness."
                        ),
                        source_ids=("cdc-botulism-home-canning", "fsis-botulism", "fsis-shelf-stable"),
                    )
                elif not tested_recipe:
                    refusal = _refusal(
                        "Untested low-acid canning recipe",
                        why=(
                            "The best way to prevent botulism is to follow "
                            "current tested canning instructions. Untested or "
                            "old recipes may not reach a safe process, and the "
                            "toxin cannot be seen, smelled or tasted."
                        ),
                        recognize=(
                            "A recipe from a friend, an old cookbook, a "
                            "non-USDA source, or no stated tested processing "
                            "time and pressure."
                        ),
                        safe_procedure=(
                            "Choose a current USDA Complete Guide to Home "
                            "Canning or extension tested recipe and use a "
                            "pressure canner. Confirm processing time and "
                            "pressure for the food, jar size and altitude, "
                            "label and date jars, and boil low-acid home-canned "
                            "food 10 minutes below 1,000 feet plus 1 minute "
                            "per 1,000 feet before eating."
                        ),
                        stop_and_get_help=(
                            "Do not eat or taste the food if safe canning "
                            "guidelines were not followed; throw it out. Call "
                            "local emergency services for botulism signs."
                        ),
                        source_ids=("cdc-botulism-home-canning", "fsis-botulism"),
                    )
                elif not has_pressure:
                    refusal = _refusal(
                        "Pressure canner missing for low-acid food",
                        why=(
                            "Low-acid foods must be processed under pressure. "
                            "Without a pressure canner the food may grow "
                            "botulism toxin."
                        ),
                        recognize=(
                            f"Low-acid {clean_produce} with equipment "
                            f"{equip or 'not stated'}, but no pressure canner."
                        ),
                        safe_procedure=(
                            "Pressure can only, using a recommended pressure "
                            "canner whose gauge is accurate, a current USDA "
                            "tested recipe, correct venting and cooling, and "
                            "the stated time and pressure for the food, jar "
                            "size and altitude. Label, date, store cool and "
                            "dark, and boil before eating."
                        ),
                        stop_and_get_help=(
                            "Do not taste suspect food. Call local emergency "
                            "services for difficulty swallowing or breathing, "
                            "blurred vision or weakness."
                        ),
                        source_ids=("cdc-botulism-home-canning", "fsis-botulism"),
                    )
                else:
                    allowed = True
                    steps = [
                        "Use a current USDA Complete Guide to Home Canning or extension tested recipe for this low-acid food, jar size and altitude.",
                        "Use a recommended pressure canner; check the gauge and clean gaskets, vent before pressurizing and follow the maker's cooling steps.",
                        "Process for the tested time and pressure for the food, jar size and altitude; never shorten the tested process.",
                        "Label and date jars; store them clean, cool and dark, not above 95 F and away from hot pipes, stove, furnace or sunlight.",
                        "Before eating, boil low-acid home-canned food for 10 minutes below 1,000 feet, adding 1 minute for each 1,000 feet of elevation.",
                        "Throw out any leaking, bulging, swollen, damaged, foamy, discolored, moldy or bad-smelling jar without tasting it.",
                    ]
                    warnings = [_can_low_safety()]
            else:  # high acid
                if has_multicooker and not (has_water_bath or has_pressure):
                    refusal = _refusal(
                        "Electric multi-cooker not safe for canning",
                        why=(
                            "Do not use an electric multi-cooker for canning "
                            "even if it has a canning or steam canning button. "
                            "Improperly processed food can grow botulism toxin "
                            "that you cannot see, smell or taste."
                        ),
                        recognize=(
                            "A multi-cooker or electric canning appliance used "
                            "instead of a tested boiling water canner or "
                            "pressure canner."
                        ),
                        safe_procedure=(
                            "Use a current USDA tested recipe for high-acid "
                            "food with a boiling water canner or pressure "
                            "canner as directed. Label, date and store jars "
                            "cool and dark, and boil home-canned tomatoes and "
                            "foods containing them for 10 minutes below 1,000 "
                            "feet plus 1 minute per 1,000 feet."
                        ),
                        stop_and_get_help=(
                            "Throw out suspect containers without tasting. Call "
                            "local emergency services for botulism signs."
                        ),
                        source_ids=("cdc-botulism-home-canning", "fsis-botulism"),
                    )
                elif not tested_recipe:
                    refusal = _refusal(
                        "Untested high-acid canning recipe",
                        why=(
                            "Acidic foods can be water-bath canned only with a "
                            "tested recipe and the right processing time. "
                            "Untested recipes or some borderline tomatoes can "
                            "still allow spoilage."
                        ),
                        recognize=(
                            "An untested, old or friend's recipe with no "
                            "stated tested processing time for the food and "
                            "jar size."
                        ),
                        safe_procedure=(
                            "Follow a current USDA Complete Guide to Home "
                            "Canning or extension tested recipe for the "
                            "high-acid food, jar size and altitude. Use a "
                            "boiling water canner or pressure canner as "
                            "directed, label and date jars, store cool and "
                            "dark, and boil home-canned tomatoes before eating."
                        ),
                        stop_and_get_help=(
                            "Do not taste suspect food; throw it out. Call "
                            "local emergency services for botulism signs."
                        ),
                        source_ids=("cdc-botulism-home-canning", "fsis-botulism"),
                    )
                elif not (has_water_bath or has_pressure):
                    refusal = _refusal(
                        "Canner missing for high-acid food",
                        why=(
                            "High-acid food still needs a tested canning "
                            "process in a boiling water canner or pressure "
                            "canner. An untested appliance or no canner does "
                            "not protect against spoilage."
                        ),
                        recognize=(
                            f"High-acid {clean_produce} with equipment "
                            f"{equip or 'not stated'} and no tested canner."
                        ),
                        safe_procedure=(
                            "Use a boiling water canner or pressure canner "
                            "with a current USDA tested recipe and the right "
                            "time for the food, jar size and altitude. Label, "
                            "date and store jars cool and dark, then boil "
                            "home-canned tomatoes before eating."
                        ),
                        stop_and_get_help=(
                            "Throw out suspect jars without tasting. Call local "
                            "emergency services for botulism signs."
                        ),
                        source_ids=("cdc-botulism-home-canning", "fsis-botulism"),
                    )
                else:
                    allowed = True
                    steps = [
                        "Use a current USDA Complete Guide to Home Canning or extension tested recipe for this high-acid food, jar size and altitude.",
                        "Use a boiling water canner or pressure canner as the tested recipe directs; never an electric multi-cooker.",
                        "Process for the tested time; label and date jars and store clean, cool and dark.",
                        "Boil home-canned tomatoes and foods containing them for 10 minutes below 1,000 feet, adding 1 minute for each 1,000 feet of elevation.",
                        "Refrigerate after opening and throw out leaking, bulging, swollen, damaged, foamy, discolored, moldy or bad-smelling jars without tasting.",
                    ]
                    warnings = [_can_high_safety()]
        elif clean_method == "freeze":
            allowed = True
            steps = [
                "Use clean airtight packaging, remove as much air as practical, label and date each package.",
                "Cool food promptly and refrigerate leftovers within 2 hours (1 hour if the temperature is above 90 F).",
                "Keep the freezer at 0 F or below; thaw food in the refrigerator, never on the counter.",
                "During a power outage keep the freezer door closed; discard food held above 40 F for more than 2 hours or when in doubt.",
            ]
            warnings = [_freeze_safety()]
        elif clean_method in ("dry", "root_cellar", "ferment"):
            if not tested_recipe:
                block = _preserve_method_safety(clean_method)
                refusal = _refusal(
                    f"Untested {clean_method.replace('_', ' ')} method",
                    why=block["why"],
                    recognize=block["recognize"],
                    safe_procedure=block["safe_procedure"],
                    stop_and_get_help=block["stop_and_get_help"],
                    source_ids=(
                        "cdc-botulism-home-canning",
                        "fsis-botulism",
                        "fsis-shelf-stable",
                    ),
                )
            else:
                allowed = True
                if clean_method == "dry":
                    steps = [
                        "Use only current tested USDA or extension drying instructions for this food.",
                        "Dry thoroughly, cool, pack in clean airtight containers, label and date, and store in a cool dark place.",
                        "Check for mold, dampness or off smells before use and throw out suspect food without tasting.",
                    ]
                elif clean_method == "ferment":
                    steps = [
                        "Use only a current tested USDA or extension fermenting recipe and clean containers.",
                        "Follow the stated acidity, salt, time and temperature, label and date, and refrigerate after opening.",
                        "Check for mold, slime or off smells and throw out any suspect batch without tasting.",
                    ]
                else:
                    steps = [
                        "Use current tested extension guidance for this crop and root cellar storage.",
                        "Keep the cellar clean, cool, dark and ventilated; keep produce dry and off the floor.",
                        "Inspect regularly, remove spoiled produce safely and never eat moldy, rotting or suspect food.",
                    ]
                warnings = [_preserve_method_safety(clean_method)]
        else:  # other
            refusal = _refusal(
                "Unsupported preservation method",
                why=(
                    "OffGrid has no sourced safety check for this preservation "
                    "method. Improperly preserved foods can grow harmful germs "
                    "including the botulism toxin."
                ),
                recognize=(
                    f"Method {clean_method!r} for {clean_produce}. Unsupported "
                    "or improvised preserving methods without tested guidance."
                ),
                safe_procedure=(
                    "Choose a method with current tested USDA or extension "
                    "instructions: pressure canning for low-acid foods, tested "
                    "water-bath canning for tested high-acid recipes, freezing, "
                    "tested drying, tested fermentation or tested root cellar "
                    "storage. Ask your local extension office for tested "
                    "guidance."
                ),
                stop_and_get_help=(
                    "Do not taste suspect food; throw it out. Call local "
                    "emergency services for botulism signs or Poison Help for "
                    "possible poisoning."
                ),
                source_ids=("cdc-botulism-home-canning", "fsis-botulism"),
            )

        plan = {
            "id": plan_id,
            "produce": clean_produce,
            "method": clean_method,
            "acidity": clean_acidity,
            "equipment": equip,
            "tested_recipe": tested_recipe,
            "allowed": allowed,
            "refusal": refusal,
            "steps": steps,
            "warnings": [copy.deepcopy(item) for item in warnings],
            "safety": _general_safety(),
            "note": _clean(note, MAX_TEXT),
            "created_at": now,
        }
        if len(state["plans"]) >= MAX_PLANS:
            raise GardenError(
                f"preservation plan limit reached ({MAX_PLANS}). No old records were removed; keep the current list first."
            )
        state["plans"].append(plan)
        self._save(state)
        self._log(
            "decision" if allowed else "alert",
            "Preservation plan checked" if allowed else "Preservation plan refused",
            f"{clean_method} for {clean_produce}: {'allowed with warnings' if allowed else 'refused'}.",
            plan_id=plan_id,
            allowed=allowed,
        )
        if refusal is not None:
            raise GardenRefused(
                refusal["why"],
                block=refusal,
                plan=plan,
            )
        return {"ok": True, "plan": copy.deepcopy(plan), "limits": LIMITS}

    def list_plans(self) -> List[Dict[str, Any]]:
        return [copy.deepcopy(row) for row in self._load()["plans"]]

    def show_plan(self, plan_id: Any) -> Dict[str, Any]:
        state = self._load()
        return copy.deepcopy(self._find(state, plan_id, "plans", "preservation plan"))

    # -- general -----------------------------------------------------------
    def safety(self) -> Dict[str, Any]:
        return _general_safety()

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SAFETY_SOURCE_IDS)

    def status(self, *, include_safety: bool = False) -> Dict[str, Any]:
        state = self._load()
        data: Dict[str, Any] = {
            "ok": True,
            "plantings": len(state["plantings"]),
            "harvests": len(state["harvests"]),
            "plans": len(state["plans"]),
            "refused_plans": sum(1 for row in state["plans"] if not row.get("allowed")),
            "today": self._today().isoformat(),
            "privacy_note": PRIVACY_NOTE,
            "limits": LIMITS,
        }
        if include_safety:
            data["safety"] = _general_safety()
        return data

    def format_status(self, data: Mapping[str, Any]) -> str:
        return (
            f"Garden: {data.get('plantings', 0)} plantings, "
            f"{data.get('harvests', 0)} harvests, {data.get('plans', 0)} preservation checks "
            f"({data.get('refused_plans', 0)} refused)."
        )

    def format_forecast(self, data: Mapping[str, Any]) -> str:
        lines = [f"Harvest forecast as of {data['as_of']} (next {data['days_ahead']} days):"]
        upcoming = data.get("upcoming") or []
        if not upcoming:
            lines.append("  No harvests due soon.")
        for item in upcoming:
            lines.append(
                f"  - {item['name']}: {item['status']} ({item['earliest']} to {item['latest']})"
            )
        overdue = data.get("overdue") or []
        if overdue:
            lines.append("Overdue:")
            for item in overdue:
                lines.append(f"  - {item['name']}: window ended {item['latest']}")
        lines.append("  " + str(data.get("note", "")))
        return "\n".join(lines)

    def format_succession(self, data: Mapping[str, Any]) -> str:
        lines = [
            f"Succession plan for {data.get('name', '')} from {data.get('start_date', '')}: "
            f"{len(data.get('rounds') or [])} round(s), every {data.get('interval_days', 0)} day(s), "
            f"{data.get('days_to_maturity', 0)} day(s) to maturity."
        ]
        if data.get("variety"):
            lines.append("Variety: " + str(data.get("variety")))
        if data.get("bed"):
            lines.append("Bed: " + str(data.get("bed")))
        if data.get("owner_note"):
            lines.append("Note: " + str(data.get("owner_note")))
        for row in data.get("rounds") or []:
            overlap = row.get("overlap_with_previous_days", 0)
            lines.append(
                f"  {row['round']}. plant {row['planted_date']}  harvest window {row['earliest']} to {row['latest']} "
                f"({row['status']}" + (f", overlaps previous by {overlap} day(s)" if overlap else "") + ")"
            )
        lines.append(str(data.get("note", "")))
        lines.append("Limits: " + str(data.get("limits", LIMITS)))
        safety_text = format_safety_text(data.get("safety"))
        if safety_text:
            lines.append(safety_text)
        return "\n".join(lines)

    def format_plan(self, plan: Mapping[str, Any]) -> str:
        lines = [f"Preservation plan {plan.get('id', '')}: {plan.get('method')} {plan.get('produce')}"]
        lines.append(f"  Allowed: {'yes, with warnings' if plan.get('allowed') else 'NO'}")
        if not plan.get("allowed") and plan.get("refusal"):
            block = plan["refusal"]
            lines.append("  Why: " + str(block.get("why", "")))
            lines.append("  Recognize: " + str(block.get("recognize", "")))
            lines.append("  Safe procedure: " + str(block.get("safe_procedure", "")))
            lines.append("  Stop and get help: " + str(block.get("stop_and_get_help", "")))
        for number, step in enumerate(plan.get("steps") or [], 1):
            lines.append(f"  {number}. {step}")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=(
            "add-planting",
            "planting-list",
            "planting-show",
            "forecast",
            "succession-plan",
            "succession-apply",
            "harvest-add",
            "harvest-list",
            "harvest-summary",
            "preserve-plan",
            "preserve-list",
            "preserve-show",
            "status",
            "safety",
            "sources",
        ),
        help="garden action (default: status)",
    )
    parser.add_argument("value", nargs="?", default="", help="id, name or produce")
    parser.add_argument("--planting", default="", help="planting id or name")
    parser.add_argument("--name", default="", help="planting name")
    parser.add_argument("--planted", default="", help="planting date YYYY-MM-DD")
    parser.add_argument("--start", default="", help="start date for succession-plan YYYY-MM-DD")
    parser.add_argument("--interval-days", dest="interval_days", type=int, default=14, help="days between succession rounds (default 14)")
    parser.add_argument("--rounds", type=int, default=4, help="number of succession rounds (1-24, default 4)")
    parser.add_argument("--days", type=int, default=0, help="owner-entered days to maturity")
    parser.add_argument("--window-days", dest="window_days", type=int, default=7, help="harvest window in days")
    parser.add_argument("--variety", default="", help="variety")
    parser.add_argument("--bed", default="", help="bed or place")
    parser.add_argument("--as-of", dest="as_of", default="", help="forecast date YYYY-MM-DD")
    parser.add_argument("--days-ahead", dest="days_ahead", type=int, default=30, help="forecast days ahead")
    parser.add_argument("--quantity", type=float, default=0.0, help="harvest quantity")
    parser.add_argument("--unit", default="lb", help="harvest unit")
    parser.add_argument("--date", default="", help="harvest date YYYY-MM-DD")
    parser.add_argument("--method", default="", help="can, freeze, dry, root_cellar, ferment or other")
    parser.add_argument("--acidity", default="unknown", help="low, high or unknown (for canning)")
    parser.add_argument("--tested-recipe", dest="tested_recipe", action="store_true", help="using a current tested recipe")
    parser.add_argument("--equipment", default="", help="pressure_canner, boiling_water_canner, water_bath, electric_multicooker, freezer, dehydrator, cellar")
    parser.add_argument("--produce", default="", help="produce name for preserve-plan")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def _fail(message: str, as_json: bool, code: int) -> int:
    if as_json:
        _print_json({"ok": False, "error": message})
    else:
        print(message)
    return code


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    action = getattr(args, "action", "status") or "status"
    as_json = bool(getattr(args, "json", False))
    value = _clean(getattr(args, "value", ""), 240)
    planner = GardenPlanner(workspace)
    try:
        if action == "sources":
            rows = planner.sources()
            if as_json:
                _print_json({"ok": True, "sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        if action == "safety":
            data = planner.safety()
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(f"{data.get('hazard', 'Safety')}: {data['why']}")
                print("Recognize: " + data["recognize"])
                print("Safe procedure: " + data["safe_procedure"])
                print("Stop and get help: " + data["stop_and_get_help"])
                print("Limits: " + LIMITS)
            return 0
        if action == "status":
            data = planner.status()
            if as_json:
                _print_json(data)
            else:
                print(planner.format_status(data))
            return 0
        if action == "add-planting":
            name = _clean(getattr(args, "name", ""), MAX_NAME) or value
            if not name:
                return _fail("Use: offgrid garden add-planting \"Tomato\" --planted 2026-05-01 --days 75", as_json, 2)
            data = planner.add_planting(
                name,
                getattr(args, "planted", ""),
                getattr(args, "days", 0),
                window_days=getattr(args, "window_days", 7),
                variety=getattr(args, "variety", ""),
                bed=getattr(args, "bed", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                _print_json(data)
            else:
                p = data["planting"]
                print(f"Added planting {p['id']}: {p['name']} (earliest {p['planted_date']} + {p['days_to_maturity']} days).")
            return 0
        if action == "planting-list":
            rows = planner.list_plantings()
            if as_json:
                _print_json({"ok": True, "plantings": rows, "count": len(rows)})
            else:
                if not rows:
                    print("No plantings saved yet.")
                for row in rows:
                    print(f"- {row['id']}  {row['name']}  planted={row['planted_date']}  days={row['days_to_maturity']}")
            return 0
        if action == "planting-show":
            ref = value or getattr(args, "planting", "") or getattr(args, "name", "")
            row = planner.show_planting(ref)
            if as_json:
                _print_json({"ok": True, "planting": row})
            else:
                print(f"{row['id']}  {row['name']}  planted {row['planted_date']}  {row['days_to_maturity']} days")
            return 0
        if action == "forecast":
            data = planner.forecast(as_of=getattr(args, "as_of", ""), days_ahead=getattr(args, "days_ahead", 30))
            if as_json:
                _print_json(data)
            else:
                print(planner.format_forecast(data))
            return 0
        if action == "succession-plan":
            name = _clean(getattr(args, "name", ""), MAX_NAME) or value
            start = str(getattr(args, "start", "") or "").strip() or str(getattr(args, "planted", "") or "").strip()
            if not name or not start or not getattr(args, "days", 0):
                return _fail(
                    'Use: offgrid garden succession-plan "Green beans" --start 2026-05-01 --days 60 --interval-days 14 --rounds 4',
                    as_json,
                    2,
                )
            data = planner.succession_plan(
                name,
                start,
                days_to_maturity=getattr(args, "days", 0),
                interval_days=getattr(args, "interval_days", 14),
                rounds=getattr(args, "rounds", 4),
                window_days=getattr(args, "window_days", 7),
                variety=getattr(args, "variety", ""),
                bed=getattr(args, "bed", ""),
                as_of=getattr(args, "as_of", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                _print_json(data)
            else:
                print(planner.format_succession(data))
            return 0
        if action == "succession-apply":
            name = _clean(getattr(args, "name", ""), MAX_NAME) or value
            start = str(getattr(args, "start", "") or "").strip() or str(getattr(args, "planted", "") or "").strip()
            if not name or not start or not getattr(args, "days", 0):
                return _fail(
                    'Use: offgrid garden succession-apply "Green beans" --start 2026-05-01 --days 60 --interval-days 14 --rounds 4',
                    as_json,
                    2,
                )
            data = planner.apply_succession(
                name,
                start,
                days_to_maturity=getattr(args, "days", 0),
                interval_days=getattr(args, "interval_days", 14),
                rounds=getattr(args, "rounds", 4),
                window_days=getattr(args, "window_days", 7),
                variety=getattr(args, "variety", ""),
                bed=getattr(args, "bed", ""),
                as_of=getattr(args, "as_of", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                _print_json(data)
            else:
                print(f"Succession applied for {data['name']}: {data['count']} planting(s) saved.")
                for row in data["created"]:
                    print(f"  - plant {row['planted_date']}  [{row['id']}]")
                print(data["note"])
                print("Limits: " + LIMITS)
                safety_text = format_safety_text(data.get("safety"))
                if safety_text:
                    print(safety_text)
            return 0
        if action == "harvest-add":
            ref = getattr(args, "planting", "") or value
            data = planner.log_harvest(
                ref,
                getattr(args, "quantity", 0.0),
                unit=getattr(args, "unit", "lb"),
                date=getattr(args, "date", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                _print_json(data)
            else:
                h = data["harvest"]
                print(f"Logged {h['quantity']:g} {h['unit']} of {h['name']} on {h['date']}.")
            return 0
        if action == "harvest-list":
            rows = planner.list_harvests()
            if as_json:
                _print_json({"ok": True, "harvests": rows, "count": len(rows)})
            else:
                if not rows:
                    print("No harvests logged yet.")
                for row in rows:
                    print(f"- {row['date']}  {row['name']}  {row['quantity']:g} {row['unit']}")
            return 0
        if action == "harvest-summary":
            data = planner.harvest_summary()
            if as_json:
                _print_json(data)
            else:
                print("Harvest totals:")
                for unit, total in data["by_unit"].items():
                    print(f"  {unit}: {total:g}")
                print(data["note"])
            return 0
        if action == "preserve-plan":
            produce = getattr(args, "produce", "") or value
            if not produce:
                return _fail("Use: offgrid garden preserve-plan --produce \"Green beans\" --method can --acidity low --equipment pressure_canner --tested-recipe", as_json, 2)
            try:
                data = planner.plan_preservation(
                    produce,
                    getattr(args, "method", ""),
                    acidity=getattr(args, "acidity", "unknown"),
                    tested_recipe=bool(getattr(args, "tested_recipe", False)),
                    equipment=getattr(args, "equipment", ""),
                    note=getattr(args, "note", ""),
                )
            except GardenRefused as refused:
                if as_json:
                    _print_json(
                        {
                            "ok": False,
                            "allowed": False,
                            "refusal": refused.block,
                            "plan": refused.plan,
                            "limits": LIMITS,
                        }
                    )
                else:
                    plan = refused.plan or {}
                    print(planner.format_plan(plan))
                return 1
            if as_json:
                _print_json(data)
            else:
                print(planner.format_plan(data["plan"]))
            return 0
        if action == "preserve-list":
            rows = planner.list_plans()
            if as_json:
                _print_json({"ok": True, "plans": rows, "count": len(rows)})
            else:
                if not rows:
                    print("No preservation plans saved yet.")
                for row in rows:
                    print(f"- {row['id']}  {row['method']}  {row['produce']}  allowed={row['allowed']}")
            return 0
        if action == "preserve-show":
            ref = value or getattr(args, "produce", "")
            row = planner.show_plan(ref)
            if as_json:
                _print_json({"ok": True, "plan": row})
            else:
                print(planner.format_plan(row))
            return 0
        return _fail("Unknown garden action.", as_json, 2)
    except GardenError as exc:
        return _fail(str(exc), as_json, 2)
    except OSError as exc:
        return _fail(f"garden state error: {exc}", as_json, 2)


__all__ = [
    "GardenError",
    "GardenRefused",
    "GardenPlanner",
    "LIMITS",
    "PRIVACY_NOTE",
    "SCHEMA_VERSION",
    "add_arguments",
    "handle_cli",
]
