"""Soil Doctor: local soil test notes, a photo reference and amendment safety.

This tool keeps what the owner enters from soil tests and a photo reference.
It does not analyze the photo, and it does not calculate fertilizer rates or
replace a laboratory soil test or a local extension service.

Scavenged amendments are common in an off-grid garden.  Each guide says what
the hazard is, how to spot it, how to work safely and when to stop and get
help, using the verified official sources in ``field_sources``.  OffGrid does
not invent pH limits, lead values or local waste rules.  The pH ideal range
(6.0 to 6.5) and the EPA soil lead hazard values (400 ppm in a play area,
1,200 ppm average bare soil in the rest of the yard) come from the cited
sources; states may use other values.  This is general guidance, not medical,
agricultural or legal advice.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from .field_log import FieldLogError, record as log_record
from .field_sources import source_records
from .path_safety import is_link_like
from .private import ensure_private_dir
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "soil.json"
PHOTO_DIRECTORY = ".offgrid/field/soil/photos"
SCHEMA_VERSION = 1

MAX_PHOTO_BYTES = 20 * 1024 * 1024
MAX_NOTE = 600
MAX_TEXT = 80

PH_IDEAL_LOW = 6.0
PH_IDEAL_HIGH = 6.5
EPA_LEAD_PLAY_PPM = 400.0
EPA_LEAD_YARD_PPM = 1200.0

SOURCE_IDS = (
    "epa-lead-gardening",
    "epa-lead-soil",
    "epa-lead-soil-pdf",
    "iastate-wood-ash",
    "missouri-wood-ash",
    "illinois-manure-compost",
    "iastate-composting",
)

COMMON_AVOID = (
    "Meat, bones, grease, dairy products or pet waste",
    "Diseased plants or weeds that have gone to seed",
    "Charcoal ash or coal ash",
    "Pressure-treated wood, plywood or pressed wood products",
)

PHOTO_NOTE = (
    "The photo is a hashed reference copy only. OffGrid does not analyze the image."
)

LIMITS_NOTE = (
    "OffGrid does not calculate fertilizer rates and does not replace a lab soil "
    "test or local extension advice. This is general guidance, not medical or "
    "agricultural advice."
)


class SoilError(ValueError):
    """A soil note, photo or amendment request that the user can fix."""


def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).split())
    return text[:limit]


def _number(
    value: Any,
    label: str,
    minimum: float,
    maximum: float,
    *,
    required: bool = False,
) -> Optional[float]:
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise SoilError(f"{label} is required")
        return None
    if isinstance(value, bool):
        raise SoilError(f"{label} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise SoilError(f"{label} must be a number") from None
    if number != number or number < minimum or number > maximum:
        raise SoilError(f"{label} must be between {minimum:g} and {maximum:g}")
    return number


def _slug(name: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(name or "").strip().lower()).strip("_")


def _state_path(root: Path) -> Path:
    return root / STATE_DIRECTORY / STATE_FILENAME


def _empty_state() -> Dict[str, Any]:
    return {"version": SCHEMA_VERSION, "tests": [], "photos": []}


def _load_state(root: Path) -> Dict[str, Any]:
    raw = read_private_json(root, _state_path(root))
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    tests = raw.get("tests")
    if isinstance(tests, list):
        state["tests"] = [dict(item) for item in tests[-200:] if isinstance(item, Mapping)]
    photos = raw.get("photos")
    if isinstance(photos, list):
        state["photos"] = [dict(item) for item in photos[-200:] if isinstance(item, Mapping)]
    return state


def _safe_extension(path: Path) -> str:
    suffix = path.suffix.lower()
    if re.fullmatch(r"\.[a-z0-9]{1,8}", suffix):
        return suffix
    return ".bin"


def _alert(
    alert_id: str,
    level: str,
    title: str,
    why: str,
    recognize: str,
    safe_procedure: str,
    stop_and_get_help: str,
    source_ids: List[str],
    **extra: Any,
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "id": alert_id,
        "level": level,
        "title": title,
        "why": why,
        "recognize": recognize,
        "safe_procedure": safe_procedure,
        "stop_and_get_help": stop_and_get_help,
        "sources": source_records(source_ids),
    }
    payload.update(extra)
    return payload


def _guide(
    name: str,
    use: str,
    why: str,
    recognize: str,
    safe_procedure: str,
    stop_and_get_help: str,
    source_ids: List[str],
    avoid: List[str],
) -> Dict[str, Any]:
    return {
        "name": name,
        "use": use,
        "why": why,
        "recognize": recognize,
        "safe_procedure": safe_procedure,
        "stop_and_get_help": stop_and_get_help,
        "sources": source_records(source_ids),
        "avoid": list(avoid),
        "source_ids": list(source_ids),
    }


AMENDMENTS: Dict[str, Dict[str, Any]] = {
    "compost": _guide(
        "compost",
        "Adds organic matter and recycles yard and kitchen scraps.",
        (
            "Unsafe compost inputs can spread pathogens, attract pests, create "
            "odors or add substances harmful to plants. Immature compost can "
            "release airborne contaminants when handled."
        ),
        (
            "Meat, bones, grease, dairy, pet waste, diseased plants, weeds with "
            "seeds, charcoal or coal ash, pressure-treated wood, plywood or "
            "pressed wood products; a hot, wet or smelly immature pile."
        ),
        (
            "Use a mix of greens and browns. Keep every item on the avoid list "
            "out of the pile. Turn and cure the pile until it is finished. Wear "
            "gloves and wash hands after handling compost. Keep children away "
            "from raw or immature piles."
        ),
        (
            "If a person may have swallowed raw manure or spoiled compost, or "
            "has severe stomach illness after handling it, contact a doctor or "
            "poison control. Do not use unknown or smelly material on food crops."
        ),
        ["iastate-composting"],
        COMMON_AVOID,
    ),
    "wood_ash": _guide(
        "wood_ash",
        "Raises soil pH and adds some potassium and calcium.",
        (
            "Wood ash is highly alkaline. It can raise soil pH too high and "
            "harm plants, and it can contain trace heavy metals such as lead. "
            "Ash dust and alkaline material can hurt eyes."
        ),
        (
            "Fine gray ash from untreated wood; soil pH above the 6.0 to 6.5 "
            "ideal range or acid-loving plants nearby; ash from treated, "
            "painted, plywood, pressed wood, charcoal or coal."
        ),
        (
            "Get a soil test first. Apply only where pH is below the 6.0 to 6.5 "
            "ideal range and only with local extension advice. Wear protective "
            "glasses. Keep ash out of the eyes and away from acid-loving plants "
            "such as azaleas, rhododendrons and blueberries. Do not use ash "
            "from treated or painted wood. Do not over-apply."
        ),
        (
            "If ash gets in the eyes or is swallowed, get medical help. If a "
            "person has trouble breathing after breathing ash dust, call "
            "emergency services or poison control."
        ),
        ["iastate-wood-ash", "missouri-wood-ash"],
        [
            "Ash from treated, painted, plywood or pressed wood",
            "Ash from charcoal or coal",
            "Ash on acid-loving plants or soil above the ideal pH range",
        ],
    ),
    "manure": _guide(
        "manure",
        "Adds nutrients and organic matter after proper composting.",
        (
            "Raw or improperly composted manure can carry pathogens that cause "
            "illness. Immature compost can release airborne contaminants when "
            "handled, and runoff can carry pathogens to water."
        ),
        (
            "Fresh manure, a strong smell, an unaged pile, manure mixed with "
            "unknown bedding or waste, or raw produce grown where raw manure "
            "was applied."
        ),
        (
            "Wear gloves when handling raw manure or immature compost and "
            "discard the gloves properly after use. Wash hands with soap for at "
            "least 20 seconds afterward. Keep children away from raw manure and "
            "immature compost. Compost properly and use only aged or finished "
            "compost. Do not use raw manure on edible crops. Wash produce."
        ),
        (
            "If someone may have swallowed raw manure or has stomach illness "
            "after handling it, contact a doctor or poison control. Do not use "
            "raw manure on produce."
        ),
        ["illinois-manure-compost"],
        [
            "Raw manure on edible crops",
            "Runoff from a manure pile into a well, stream or garden",
            "Handling raw manure without gloves or handwashing",
        ],
    ),
    "leaves": _guide(
        "leaves",
        "Carbon-rich brown material for compost or mulch.",
        (
            "Unsafe compost inputs can spread pathogens, attract pests or add "
            "substances harmful to plants. Treated or diseased leaves can carry "
            "herbicide or disease into the garden."
        ),
        (
            "Leaves from treated wood, diseased plants, or grass clippings "
            "treated with herbicide; a smelly, wet pile with no air."
        ),
        (
            "Use untreated leaves and keep the avoid list out of the pile. Mix "
            "with greens and turn the pile. Wear gloves and wash hands after "
            "handling raw or immature material."
        ),
        (
            "If a person may have swallowed spoiled compost or has severe "
            "stomach illness after handling it, contact a doctor or poison "
            "control. Keep unknown or smelly material away from food crops."
        ),
        ["iastate-composting"],
        COMMON_AVOID,
    ),
    "coffee_grounds": _guide(
        "coffee_grounds",
        "Nitrogen-rich green material for compost.",
        (
            "Unsafe compost inputs can spread pathogens, attract pests or add "
            "substances harmful to plants. Very wet, dense piles can turn smelly "
            "and release airborne contaminants when handled."
        ),
        (
            "Coffee grounds mixed with meat, dairy, grease or pet waste; a wet, "
            "smelly pile with no browns or air."
        ),
        (
            "Mix coffee grounds with plenty of browns, keep the avoid list out, "
            "and turn the pile. Wear gloves and wash hands after handling raw "
            "or immature material."
        ),
        (
            "If a person may have swallowed spoiled compost or has severe "
            "stomach illness after handling it, contact a doctor or poison "
            "control. Do not use unknown or smelly material on food crops."
        ),
        ["iastate-composting"],
        COMMON_AVOID,
    ),
    "eggshells": _guide(
        "eggshells",
        "Crushed eggshells as a compost input.",
        (
            "Unsafe compost inputs can spread pathogens or attract pests. "
            "Eggshells with raw egg residue need normal hand hygiene after "
            "handling."
        ),
        (
            "Eggshells mixed with meat, grease, dairy or pet waste; a smelly "
            "pile with pests."
        ),
        (
            "Crush and add eggshells to the compost pile, keep the avoid list "
            "out, and turn the pile. Wear gloves and wash hands after handling "
            "raw material or immature compost."
        ),
        (
            "If a person may have swallowed spoiled compost or has severe "
            "stomach illness after handling it, contact a doctor or poison "
            "control. Keep unknown or smelly material away from food crops."
        ),
        ["iastate-composting"],
        COMMON_AVOID,
    ),
}

_ALIASES = {
    "woodash": "wood_ash",
    "wood_ashes": "wood_ash",
    "ashes": "wood_ash",
    "coffee": "coffee_grounds",
    "coffee_ground": "coffee_grounds",
    "eggshell": "eggshells",
    "leaves_and_browns": "leaves",
}


class SoilDoctor:
    """Local soil test notes, photo references and amendment safety guides."""

    def __init__(self, root: Any, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock
        self._state = _load_state(self.root)

    # -- state -------------------------------------------------------------
    def _save(self) -> None:
        path = _state_path(self.root)
        if not safe_state_path(self.root, path):
            raise SoilError("the soil notes path is not safe to write")
        write_private_json(
            self.root,
            path,
            self._state,
            error_cls=SoilError,
            invalid_message="the soil notes path is not safe to write",
            failure_prefix="the soil notes could not be saved",
        )

    def _log(self, level: str, title: str, detail: str, **meta: Any) -> None:
        if level not in ("warning", "critical"):
            return
        try:
            log_record(
                self.root,
                "alert",
                "soil",
                title,
                detail,
                meta=meta,
            )
        except FieldLogError:
            pass

    # -- photos ------------------------------------------------------------
    def add_photo(self, path: Any, note: str = "") -> Dict[str, Any]:
        if not str(path or "").strip():
            raise SoilError("give a photo path to add")
        source = Path(str(path)).expanduser()
        if is_link_like(source):
            raise SoilError("the photo must be a real file, not a symbolic link")
        if not source.is_file():
            raise SoilError("the photo file does not exist")
        try:
            data = source.read_bytes()
        except OSError as exc:
            raise SoilError(f"the photo could not be read: {exc}") from None
        if not data:
            raise SoilError("the photo file is empty")
        if len(data) > MAX_PHOTO_BYTES:
            raise SoilError("the photo is too large (maximum 20 MB)")
        digest = hashlib.sha256(data).hexdigest()
        directory = self.root / PHOTO_DIRECTORY
        if not safe_state_path(self.root, directory / "placeholder"):
            raise SoilError("the soil photo folder is not safe to write")
        try:
            ensure_private_dir(directory)
            target = directory / f"{digest[:16]}{_safe_extension(source)}"
            if is_link_like(target):
                raise SoilError("the soil photo path is a symbolic link")
            if not target.is_file():
                temporary = target.with_name(target.name + ".tmp")
                if is_link_like(temporary):
                    raise SoilError("the soil photo path is a symbolic link")
                temporary.write_bytes(data)
                temporary.replace(target)
        except SoilError:
            raise
        except OSError as exc:
            raise SoilError(f"the photo copy could not be saved: {exc}") from None
        record = {
            "id": uuid.uuid4().hex[:12],
            "name": _clean(source.name, 160),
            "path": f"{PHOTO_DIRECTORY}/{target.name}",
            "sha256": digest,
            "bytes": len(data),
            "added_at": utc_stamp(self.clock),
            "note": _clean(note, MAX_NOTE),
            "analyzed": False,
        }
        self._state["photos"].append(record)
        self._save()
        return dict(record)

    def list_photos(self) -> List[Dict[str, Any]]:
        return [dict(item) for item in self._state["photos"]]

    # -- tests -------------------------------------------------------------
    def add_test(
        self,
        *,
        date: str = "",
        ph: Any = None,
        nitrogen: Any = None,
        phosphorus: Any = None,
        potassium: Any = None,
        organic_matter_pct: Any = None,
        texture: str = "",
        lead_ppm: Any = None,
        use: str = "garden",
        notes: str = "",
    ) -> Dict[str, Any]:
        use_name = _clean(use or "garden", 20).lower()
        if use_name not in ("garden", "play", "yard"):
            raise SoilError("use must be garden, play or yard")
        ph_value = _number(ph, "pH", 0.0, 14.0)
        nitrogen_value = _number(nitrogen, "nitrogen", 0.0, 100000.0)
        phosphorus_value = _number(phosphorus, "phosphorus", 0.0, 100000.0)
        potassium_value = _number(potassium, "potassium", 0.0, 100000.0)
        organic_value = _number(organic_matter_pct, "organic matter percent", 0.0, 100.0)
        lead_value = _number(lead_ppm, "lead ppm", 0.0, 1000000.0)
        date_text = _clean(date, 40) or utc_stamp(self.clock)[:10]
        entry = {
            "id": uuid.uuid4().hex[:12],
            "date": date_text,
            "ph": ph_value,
            "nitrogen": nitrogen_value,
            "phosphorus": phosphorus_value,
            "potassium": potassium_value,
            "organic_matter_pct": organic_value,
            "texture": _clean(texture, MAX_TEXT),
            "lead_ppm": lead_value,
            "use": use_name,
            "notes": _clean(notes, MAX_NOTE),
            "added_at": utc_stamp(self.clock),
        }
        self._state["tests"].append(entry)
        self._save()
        return dict(entry)

    def latest_test(self) -> Optional[Dict[str, Any]]:
        tests = self._state["tests"]
        return dict(tests[-1]) if tests else None

    def list_tests(self) -> List[Dict[str, Any]]:
        return [dict(item) for item in self._state["tests"]]

    # -- interpretation ----------------------------------------------------
    def interpret(self, test: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
        entry = dict(test) if isinstance(test, Mapping) else self.latest_test()
        if entry is None:
            raise SoilError(
                "No soil test is saved yet. Add one with: offgrid soil test-add --ph 6.4"
            )
        notes: List[str] = []
        alerts: List[Dict[str, Any]] = []
        ph = entry.get("ph")
        if ph is None:
            ph_band = "unknown"
            ph_note = (
                "No pH value is recorded. Get a lab soil test before adding lime "
                "or wood ash."
            )
        elif float(ph) < PH_IDEAL_LOW:
            ph_band = "below_ideal"
            ph_note = (
                "Below the 6.0 to 6.5 ideal range for most garden plants. Get a "
                "soil test and local extension advice before adding lime or wood "
                "ash."
            )
        elif float(ph) <= PH_IDEAL_HIGH:
            ph_band = "ideal"
            ph_note = (
                "In the 6.0 to 6.5 range that University of Missouri Extension "
                "calls ideal for most garden plants. Do not add wood ash without "
                "a soil test."
            )
        else:
            ph_band = "above_ideal"
            ph_note = (
                "Above the 6.0 to 6.5 ideal range. Do not add wood ash; it raises "
                "soil pH."
            )
        notes.append(ph_note)

        lead_value = entry.get("lead_ppm")
        use_name = str(entry.get("use") or "garden")
        lead_limit = EPA_LEAD_PLAY_PPM if use_name == "play" else EPA_LEAD_YARD_PPM
        lead_warning: Optional[Dict[str, Any]] = None
        lead_note = ""
        if lead_value is not None:
            lead_number = float(lead_value)
            if lead_number >= lead_limit:
                lead_warning = _alert(
                    "soil-lead",
                    "critical",
                    "Lead in soil is at or above the EPA soil lead hazard value",
                    (
                        "Lead in soil can be swallowed or breathed in as dust. "
                        "Children and pets are at higher risk, and produce grown "
                        "in contaminated soil can carry lead."
                    ),
                    (
                        "A soil test shows lead at or above 400 ppm for a play "
                        "area or 1,200 ppm average bare soil for the rest of the "
                        "yard. Bare soil near old painted buildings or heavy "
                        "traffic is a likely source."
                    ),
                    (
                        "Do not grow root crops or leafy greens in bare "
                        "contaminated soil. Use raised beds with clean soil over "
                        "a barrier, or containers. Wear gloves. Wash hands, "
                        "tools and clothes after gardening. Wash produce, peel "
                        "root crops and discard outer leaves. Keep children and "
                        "pets out of bare soil. Get a lab test and local "
                        "extension advice before planting food crops."
                    ),
                    (
                        "If a child may have eaten soil or paint chips, or you "
                        "are unsure, contact your doctor or poison control. Do "
                        "not let children play in bare soil while lead levels "
                        "are unknown."
                    ),
                    ["epa-lead-soil-pdf", "epa-lead-soil", "epa-lead-gardening"],
                    lead_ppm=lead_number,
                    use=use_name,
                    limit_ppm=lead_limit,
                )
                alerts.append(lead_warning)
                lead_note = (
                    f"Lead reading is at or above the EPA hazard value for this "
                    f"use ({lead_limit:g} ppm). Treat the soil as contaminated "
                    "until a lab test and local extension advice say otherwise."
                )
                self._log(
                    "critical",
                    "Soil lead at or above the EPA hazard value",
                    lead_note,
                    lead_ppm=lead_number,
                    use=use_name,
                )
            else:
                lead_note = (
                    f"Lead reading is below the EPA soil lead hazard value for "
                    f"this use ({lead_limit:g} ppm), but states may use other "
                    "values and a lab test is best. This is not an all-clear."
                )
        else:
            lead_note = (
                "No lead reading is recorded. OffGrid cannot tell whether lead "
                "is present; a lab soil test is the best check, especially near "
                "old painted buildings or heavy traffic."
            )
        notes.append(lead_note)
        notes.append(LIMITS_NOTE)
        if isinstance(entry.get("notes"), str) and entry.get("notes"):
            notes.append("Saved note: " + str(entry["notes"]))
        used_ids = ["missouri-wood-ash", "iastate-wood-ash"]
        if lead_warning is not None or lead_value is not None:
            used_ids.extend(["epa-lead-soil-pdf", "epa-lead-soil", "epa-lead-gardening"])
        return {
            "test_id": entry.get("id", ""),
            "date": entry.get("date", ""),
            "ph": ph,
            "ph_band": ph_band,
            "ph_note": ph_note,
            "use": use_name,
            "lead_ppm": lead_value,
            "lead_warning": lead_warning,
            "lead_note": lead_note,
            "notes": notes,
            "alerts": alerts,
            "sources": source_records(used_ids),
            "limits": LIMITS_NOTE,
        }

    # -- amendments --------------------------------------------------------
    def list_amendments(self) -> List[Dict[str, Any]]:
        return [self._public_guide(key) for key in AMENDMENTS]

    def _canonical(self, name: Any) -> str:
        key = _slug(name)
        return _ALIASES.get(key, key)

    def _public_guide(self, key: str) -> Dict[str, Any]:
        guide = AMENDMENTS[key]
        return {
            "name": guide["name"],
            "use": guide["use"],
            "why": guide["why"],
            "recognize": guide["recognize"],
            "safe_procedure": guide["safe_procedure"],
            "stop_and_get_help": guide["stop_and_get_help"],
            "sources": [dict(item) for item in guide["sources"]],
            "avoid": list(guide["avoid"]),
        }

    def amendment_guide(self, name: Any) -> Dict[str, Any]:
        key = self._canonical(name)
        if key not in AMENDMENTS:
            raise SoilError(
                "unknown amendment. Use one of: " + ", ".join(sorted(AMENDMENTS))
            )
        return self._public_guide(key)

    def check_amendment(
        self,
        name: Any,
        *,
        ph: Any = None,
        for_edible: bool = True,
    ) -> Dict[str, Any]:
        raw_name = _clean(name, 60)
        key = self._canonical(raw_name)
        ph_value = _number(ph, "pH", 0.0, 14.0)
        if key not in AMENDMENTS:
            safety = {
                "why": (
                    "An unknown ash, sludge, dust, sawdust or scrap can contain "
                    "lead, other heavy metals, chemicals, asbestos or pathogens. "
                    "You cannot tell by looking or smelling."
                ),
                "recognize": (
                    "No known source, an unlabeled bag or pile, ash from treated "
                    "or painted wood, floor sweepings, or material from an old "
                    "building or industrial site."
                ),
                "safe_procedure": (
                    "Do not use it in the garden. Keep it in a closed, labeled "
                    "container away from children, pets, wells and food crops. "
                    "Check your local household hazardous waste rules. Choose a "
                    "known amendment from the guide instead."
                ),
                "stop_and_get_help": (
                    "If a person or pet may have swallowed or breathed the "
                    "material, contact poison control or a doctor or vet. Do not "
                    "use unknown scavenged material on food crops."
                ),
                "sources": source_records(["iastate-composting", "epa-lead-soil"]),
            }
            warning = {
                "id": "unknown-amendment",
                "level": "critical",
                "title": "Do not use an unknown scavenged material in the garden",
                "why": safety["why"],
                "recognize": safety["recognize"],
                "safe_procedure": safety["safe_procedure"],
                "stop_and_get_help": safety["stop_and_get_help"],
                "sources": safety["sources"],
            }
            self._log(
                "critical",
                "Unknown scavenged soil amendment blocked",
                "The material is not in the amendment guide; do not use it in the garden.",
            )
            return {
                "amendment": raw_name or "unknown",
                "allowed": False,
                "level": "critical",
                "warnings": [warning],
                "safety": safety,
                "note": "Do not use an unknown scavenged material in the garden.",
            }

        guide = AMENDMENTS[key]
        safety = {
            "why": guide["why"],
            "recognize": guide["recognize"],
            "safe_procedure": guide["safe_procedure"],
            "stop_and_get_help": guide["stop_and_get_help"],
            "sources": [dict(item) for item in guide["sources"]],
        }
        warnings: List[Dict[str, Any]] = []
        level = "none"
        allowed = True
        note = "Follow the avoid list. Wear gloves and wash hands after handling raw or immature material."

        if key == "wood_ash":
            allowed = False
            if ph_value is None:
                level = "warning"
                title = "Get a soil test before using wood ash"
                why = (
                    "Wood ash is highly alkaline and can raise soil pH too high. "
                    "You cannot know whether the soil needs it without a test."
                )
            elif ph_value > PH_IDEAL_HIGH:
                level = "warning"
                title = "Do not apply wood ash above the ideal pH range"
                why = (
                    "Wood ash raises soil pH. The soil pH is already above the "
                    "6.0 to 6.5 range that extension guidance calls ideal for "
                    "most garden plants, so ash can push it too high."
                )
            elif ph_value < PH_IDEAL_LOW:
                level = "warning"
                title = "Use wood ash only with a soil test and extension advice"
                why = (
                    "Wood ash can raise low pH, but it is highly alkaline and "
                    "more soluble than lime. Apply only after a soil test and "
                    "local extension advice, and never around acid-loving plants."
                )
            else:
                level = "warning"
                title = "Wood ash is not needed in the ideal pH range"
                why = (
                    "The soil pH is already in the 6.0 to 6.5 ideal range. Wood "
                    "ash raises pH and can move it above the ideal range."
                )
            warning = _alert(
                "wood-ash",
                level,
                title,
                why,
                guide["recognize"],
                guide["safe_procedure"],
                guide["stop_and_get_help"],
                ["iastate-wood-ash", "missouri-wood-ash"],
                ph=ph_value,
            )
            warnings.append(warning)
            note = (
                "Wood ash is allowed only after a soil test and local extension "
                "advice say it is needed. Wear protective glasses and keep it "
                "away from acid-loving plants."
            )
            self._log(level, title, why, amendment="wood_ash", ph=ph_value)
        elif key == "manure" and for_edible:
            allowed = False
            level = "warning"
            title = "Manure needs gloves, handwashing and proper composting"
            why = (
                "Raw or improperly composted manure can carry pathogens that "
                "cause illness, and immature compost can release airborne "
                "contaminants."
            )
            warning = _alert(
                "manure-edible",
                "warning",
                title,
                why,
                guide["recognize"],
                guide["safe_procedure"],
                guide["stop_and_get_help"],
                ["illinois-manure-compost"],
            )
            warnings.append(warning)
            note = (
                "Use only properly aged or finished compost, not raw manure. "
                "Wear gloves, discard them after use, and wash hands with soap "
                "for at least 20 seconds. Wash produce."
            )
            self._log("warning", title, why, amendment="manure")

        if warnings and level in ("warning", "critical"):
            self._log(
                level,
                warnings[0]["title"],
                warnings[0]["why"],
                amendment=key,
            )
        return {
            "amendment": key,
            "allowed": allowed,
            "level": level,
            "warnings": warnings,
            "safety": safety,
            "note": note,
            "avoid": list(guide["avoid"]),
        }

    # -- overview ----------------------------------------------------------
    def summary(self) -> Dict[str, Any]:
        latest = self.latest_test()
        interpretation = None
        if latest is not None:
            try:
                interpretation = self.interpret(latest)
            except SoilError:
                interpretation = None
        return {
            "tests": len(self._state["tests"]),
            "photos": len(self._state["photos"]),
            "latest_test": latest,
            "interpretation": interpretation,
            "photo_note": PHOTO_NOTE,
            "limits": LIMITS_NOTE,
            "sources": self.sources(),
        }

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)


# ---------------------------------------------------------------------------
# plain text formatting
# ---------------------------------------------------------------------------
def format_test(entry: Mapping[str, Any]) -> str:
    bits = [f"Soil test {entry.get('id', '')} ({entry.get('date', '')})"]
    if entry.get("ph") is not None:
        bits.append(f"pH {entry['ph']}")
    for key, label in (
        ("nitrogen", "nitrogen"),
        ("phosphorus", "phosphorus"),
        ("potassium", "potassium"),
        ("organic_matter_pct", "organic matter %"),
        ("lead_ppm", "lead ppm"),
    ):
        if entry.get(key) is not None:
            bits.append(f"{label} {entry[key]}")
    if entry.get("texture"):
        bits.append(f"texture {entry['texture']}")
    bits.append(f"use {entry.get('use', 'garden')}")
    if entry.get("notes"):
        bits.append(f"note: {entry['notes']}")
    return " | ".join(bits)


def format_alert(alert: Mapping[str, Any]) -> str:
    lines = [f"{str(alert.get('level', 'warning')).upper()}: {alert.get('title', '')}"]
    for key, label in (
        ("why", "Why"),
        ("recognize", "How to spot it"),
        ("safe_procedure", "Safe steps"),
        ("stop_and_get_help", "Stop and get help"),
    ):
        if alert.get(key):
            lines.append(f"  {label}: {alert[key]}")
    for source in alert.get("sources", []):
        lines.append(f"  Source: {source['publisher']}, {source['title']} ({source['url']})")
    return "\n".join(lines)


def format_interpretation(result: Mapping[str, Any]) -> str:
    lines = [
        f"Soil test {result.get('test_id', '')} ({result.get('date', '')})",
        f"pH band: {result.get('ph_band', 'unknown')}",
        f"pH note: {result.get('ph_note', '')}",
    ]
    for note in result.get("notes", []):
        if note != result.get("ph_note"):
            lines.append(note)
    for alert in result.get("alerts", []):
        lines.append("")
        lines.append(format_alert(alert))
    return "\n".join(lines)


def format_guide(guide: Mapping[str, Any]) -> str:
    lines = [
        f"{guide.get('name', '')}: {guide.get('use', '')}",
        f"  Hazard: {guide.get('why', '')}",
        f"  How to spot it: {guide.get('recognize', '')}",
        f"  Safe steps: {guide.get('safe_procedure', '')}",
        f"  Stop and get help: {guide.get('stop_and_get_help', '')}",
    ]
    for item in guide.get("avoid", []):
        lines.append(f"  Avoid: {item}")
    for source in guide.get("sources", []):
        lines.append(f"  Source: {source['publisher']}, {source['title']} ({source['url']})")
    return "\n".join(lines)


def format_check(result: Mapping[str, Any]) -> str:
    lines = [
        f"Amendment: {result.get('amendment', '')}",
        f"Allowed: {'yes' if result.get('allowed') else 'no'} ({result.get('level', 'none')})",
        f"Note: {result.get('note', '')}",
    ]
    for warning in result.get("warnings", []):
        lines.append("")
        lines.append(format_alert(warning))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI hooks
# ---------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="show",
        choices=[
            "test-add",
            "test-list",
            "photo-add",
            "show",
            "interpret",
            "amendments",
            "amendment-check",
            "sources",
        ],
        help="test-add, test-list, photo-add, show, interpret, amendments, amendment-check or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="amendment name for amendment-check")
    parser.add_argument("--date", default="", help="test date (YYYY-MM-DD)")
    parser.add_argument("--ph", type=float, default=None, help="soil pH 0 to 14")
    parser.add_argument("--nitrogen", type=float, default=None, help="soil test nitrogen value")
    parser.add_argument("--phosphorus", type=float, default=None, help="soil test phosphorus value")
    parser.add_argument("--potassium", type=float, default=None, help="soil test potassium value")
    parser.add_argument(
        "--organic-matter",
        dest="organic_matter",
        type=float,
        default=None,
        help="organic matter percent 0 to 100",
    )
    parser.add_argument("--texture", default="", help="soil texture notes")
    parser.add_argument("--lead-ppm", dest="lead_ppm", type=float, default=None, help="lead test result in ppm")
    parser.add_argument(
        "--use",
        choices=["garden", "play", "yard"],
        default="garden",
        help="where the soil is used (default garden)",
    )
    parser.add_argument("--note", default="", help="short note for a test or photo")
    parser.add_argument("--photo", default="", help="photo path for photo-add")
    parser.add_argument("--name", default="", help="amendment name (or photo path if no value)")
    parser.add_argument(
        "--for-edible",
        dest="for_edible",
        choices=["yes", "no"],
        default="yes",
        help="growing edible crops (default yes)",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def handle_cli(args: argparse.Namespace) -> int:
    root = Path(getattr(args, "workspace", ".") or ".").expanduser()
    action = getattr(args, "action", "show") or "show"
    as_json = bool(getattr(args, "json", False))
    try:
        root.mkdir(parents=True, exist_ok=True)
        doctor = SoilDoctor(root)
        if action == "photo-add":
            path = getattr(args, "photo", "") or getattr(args, "value", "") or getattr(args, "name", "")
            if not str(path).strip():
                raise SoilError("give a photo path with --photo PATH")
            record = doctor.add_photo(path, note=getattr(args, "note", "") or "")
            if as_json:
                _print_json(record)
            else:
                print(
                    f"Saved soil photo reference {record['name']} "
                    f"(sha256 {record['sha256'][:16]}...). {PHOTO_NOTE}"
                )
            return 0
        if action == "test-add":
            entry = doctor.add_test(
                date=getattr(args, "date", "") or "",
                ph=getattr(args, "ph", None),
                nitrogen=getattr(args, "nitrogen", None),
                phosphorus=getattr(args, "phosphorus", None),
                potassium=getattr(args, "potassium", None),
                organic_matter_pct=getattr(args, "organic_matter", None),
                texture=getattr(args, "texture", "") or "",
                lead_ppm=getattr(args, "lead_ppm", None),
                use=getattr(args, "use", "garden") or "garden",
                notes=getattr(args, "note", "") or "",
            )
            if as_json:
                _print_json(entry)
            else:
                print("Saved soil test.")
                print(format_test(entry))
            return 0
        if action == "test-list":
            tests = doctor.list_tests()
            if as_json:
                _print_json({"tests": tests, "count": len(tests)})
            elif not tests:
                print("No soil tests are saved yet. Add one with: offgrid soil test-add --ph 6.4")
            else:
                for index, entry in enumerate(tests):
                    if index:
                        print("")
                    print(format_test(entry))
            return 0
        if action == "interpret":
            result = doctor.interpret()
            if as_json:
                _print_json(result)
            else:
                print(format_interpretation(result))
            return 1 if any(a.get("level") in ("warning", "critical") for a in result.get("alerts", [])) else 0
        if action == "amendments":
            items = doctor.list_amendments()
            if as_json:
                _print_json({"amendments": items, "count": len(items)})
            else:
                for index, guide in enumerate(items):
                    if index:
                        print("")
                    print(format_guide(guide))
            return 0
        if action == "amendment-check":
            name = getattr(args, "value", "") or getattr(args, "name", "")
            if not str(name).strip():
                raise SoilError("give an amendment name, for example: offgrid soil amendment-check wood_ash")
            result = doctor.check_amendment(
                name,
                ph=getattr(args, "ph", None),
                for_edible=getattr(args, "for_edible", "yes") != "no",
            )
            if as_json:
                _print_json(result)
            else:
                print(format_check(result))
            return 1 if result.get("level") in ("warning", "critical") else 0
        if action == "sources":
            rows = doctor.sources()
            if as_json:
                _print_json({"sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        # show
        summary = doctor.summary()
        if as_json:
            _print_json(summary)
        else:
            print(f"Soil tests: {summary['tests']}; photos: {summary['photos']}.")
            print(PHOTO_NOTE)
            latest = summary.get("latest_test")
            if latest:
                print(format_test(latest))
                interpretation = summary.get("interpretation")
                if interpretation:
                    print(format_interpretation(interpretation))
            else:
                print("No soil test is saved yet. Add one with: offgrid soil test-add --ph 6.4")
            print(LIMITS_NOTE)
        return 0
    except (SoilError, OSError) as exc:
        print(f"Soil Doctor could not finish: {exc}")
        return 2
