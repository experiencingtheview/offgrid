"""Herb and Medicine Garden Planner: an owner-entered garden plan only.

This is a local garden planner for culinary, tea, aromatic, topical, ornamental
and other herbs.  It gives no medical advice, dosage, diagnosis, cure claim or
treatment instruction and never tells anyone to replace prescribed medicine.
Each bed and plant note can hold sensitive personal information, so the tool
needs explicit revocable consent; revoking consent hides the bed and plant
records while keeping them in local state.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .field_p5common import (
    fail,
    finite_number,
    log_event,
    new_id,
    print_json,
    safety_block,
    safety_lines,
    save_state,
    stamp,
)
from .field_r8common import (
    clean,
    default_consent,
    ensure_consent,
    load_consent,
    load_state,
    reject_contact_text,
    renew_consent,
    require_consent,
    rows,
)
from .field_sources import source_records

STATE_FILENAME = "herbgarden.json"
SCHEMA_VERSION = 1
MAX_BEDS = 100
MAX_PLANTS = 1000
MAX_NAME = 120
MAX_NOTE = 400
MAX_DAYS = 3650
SUN_OPTIONS: Tuple[str, ...] = ("full", "part", "shade")
SOIL_OPTIONS: Tuple[str, ...] = ("moist", "dry", "well-drained", "other")
PURPOSES: Tuple[str, ...] = ("culinary", "tea", "aromatic", "topical", "ornamental", "other")

SOURCE_IDS: Tuple[str, ...] = (
    "nccih-herbs",
    "nccih-supplements",
    "nccih-interactions",
    "poisonhelp",
    "epa-pesticides-iaq",
)

LIMITS = (
    "Herb and Medicine Garden Planner is a local garden planning notebook only. "
    "It gives no medical advice, diagnosis, cure claim, dosage, preparation "
    "recipe or treatment instruction, and it never advises anyone to stop, "
    "change or replace prescribed medicine. It does not identify plants, test "
    "soil, inspect pesticides or verify a harvest. It refuses addresses, "
    "coordinates, email, phone numbers and web links. Data stays local and "
    "unencrypted; keep the device private."
)

PRIVACY_NOTE = (
    "Bed labels, garden notes and personal health-related details stay on this "
    "machine. Use a general label and the minimum detail you need. No account, "
    "cloud service, telemetry, map or location service is used. Consent is "
    "explicit and can be revoked; hidden beds, plants and notes stay in local "
    "state and are not deleted."
)

SAFETY = safety_block(
    "herb_garden_plant_poisoning_medicine_interaction_and_pesticide",
    why=(
        "Some plants are poisonous, look like edible plants or cause harm when "
        "eaten, touched, inhaled or used during pregnancy. Herbs and dietary "
        "supplements can interact with prescription or over-the-counter "
        "medicines, raise or lower their effects, or cause side effects. "
        "Products may contain something different from the label, and natural "
        "does not mean safe. Pesticides can hurt people and pets when they are "
        "mixed, applied or stored unsafely. OffGrid cannot identify a plant, "
        "check an interaction or decide whether a herb is safe for you."
    ),
    recognize=(
        "A plant you cannot identify with certainty; a plant that looks like "
        "an edible herb; a child or pet eating a plant or berry; numbness, "
        "vomiting, stomach pain, confusion, fast heartbeat, trouble breathing, "
        "swelling or a rash after eating or touching a plant; a plan to use a "
        "herb instead of prescribed medicine; a new supplement while taking a "
        "prescription medicine; pregnancy, nursing, planning surgery or a "
        "young child; a pesticide with no label, a wrong dose or use near food, "
        "children or pets."
    ),
    safe_procedure=(
        "Use this tool only to plan garden space, sun, soil, purpose and the "
        "owner's own days-to-harvest notes. Identify every plant with a "
        "reliable local source before eating or touching it, and never forage or "
        "use an unknown plant. Ask a qualified clinician or pharmacist about "
        "possible interactions before using a herb as medicine, especially if "
        "you take prescription medicine, are pregnant or nursing, are a child "
        "or plan surgery. Never stop, change or replace prescribed medicine "
        "because of a garden plan. Add no dosage or treatment to this notebook. "
        "Keep plants, seeds, berries, oils and supplements away from children "
        "and pets. Follow every pesticide label exactly; apply only the "
        "recommended amount, mix outdoors or in a well-ventilated area, keep "
        "away from food and water, and ventilate after use. Wash hands and "
        "wear gloves for soil and plants. If a poisoning is possible, get "
        "fresh air, remove soiled clothing and rinse skin or eyes with running "
        "water; call Poison Help or local emergency services for advice."
    ),
    stop_and_get_help=(
        "If a person is not breathing, call local emergency services now and "
        "start CPR if trained. For suspected poisoning or a bad reaction after "
        "eating, drinking, touching or breathing a plant, pesticide or herb "
        "product, call Poison Help at 1-800-222-1222 or local emergency "
        "services immediately; get fresh air and rinse skin or eyes with "
        "running water. Call emergency services for trouble breathing, chest "
        "pain, severe allergic swelling, confusion or a seizure. Stop using a "
        "herb and contact a qualified clinician or pharmacist for side effects, "
        "interactions or before changing any medicine. Do not cause vomiting "
        "unless a poison expert tells you to."
    ),
    source_ids=SOURCE_IDS,
)

PURPOSE_NOTES = {
    "culinary": "Kitchen use; identify the plant accurately before eating any part.",
    "tea": "Tea or infusion planning only; no dosage or treatment guidance is given.",
    "aromatic": "Scent or craft use; keep oils and fresh plant material away from children and pets.",
    "topical": "Skin-contact planning only; stop for rash or irritation and ask a clinician for side-effect advice.",
    "ornamental": "Decorative planting only; not an edible plant.",
    "other": "Owner-chosen garden purpose; not medical advice.",
}


class HerbGardenError(ValueError):
    """A plain-language herb garden input problem."""


class HerbGardenRefused(HerbGardenError):
    """An owner action was refused to keep consent, privacy or caps honest."""


def _choice(value: Any, allowed: Tuple[str, ...], label: str) -> str:
    text = clean(value, 30).lower().replace("_", "-").replace(" ", "-")
    if text not in allowed:
        raise HerbGardenError(f"{label} must be one of: " + ", ".join(allowed))
    return text


def _clean_text(value: Any, label: str, limit: int) -> str:
    return reject_contact_text(value, label, HerbGardenError, limit=limit)


def _days(value: Any) -> Optional[int]:
    if value in (None, ""):
        return None
    parsed = finite_number(value, "days-to-harvest", error_cls=HerbGardenError)
    if parsed != int(parsed):
        raise HerbGardenError("days-to-harvest must be a whole number")
    days = int(parsed)
    if days < 1 or days > MAX_DAYS:
        raise HerbGardenError(f"days-to-harvest must be between 1 and {MAX_DAYS}")
    return days


class HerbGardenPlanner:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {
            "version": SCHEMA_VERSION,
            "consent": default_consent(),
            "beds": [],
            "plants": [],
        }

    def _load(self) -> Dict[str, Any]:
        state = load_state(
            self.root,
            STATE_FILENAME,
            version=SCHEMA_VERSION,
            error_cls=HerbGardenError,
            make_default=self._default,
        )
        return {
            "version": SCHEMA_VERSION,
            "consent": load_consent(state, HerbGardenError),
            "beds": rows(state, "beds"),
            "plants": rows(state, "plants"),
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=HerbGardenError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "herb-garden", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def _find_bed(self, state: Mapping[str, Any], bed_id: Any) -> Dict[str, Any]:
        ident = clean(bed_id, 60)
        for row in state["beds"]:
            if row.get("id") == ident:
                return row
        raise HerbGardenError("garden bed not found: " + (ident or "(missing)"))

    def add_bed(
        self,
        name: Any,
        *,
        sun: Any = "part",
        soil: Any = "other",
        note: Any = "",
        consent: bool = False,
        consent_by: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        now = self._now()
        ensure_consent(
            state,
            consent=consent,
            consent_by=consent_by,
            refused_cls=HerbGardenRefused,
            error_cls=HerbGardenError,
            now=now,
            message="Adding a garden bed needs explicit consent. Add --consent and --consent-by.",
        )
        clean_name = _clean_text(name, "bed name", MAX_NAME)
        if not clean_name:
            raise HerbGardenError("bed name cannot be empty")
        clean_sun = _choice(sun, SUN_OPTIONS, "sun")
        clean_soil = _choice(soil, SOIL_OPTIONS, "soil")
        clean_note = _clean_text(note, "note", MAX_NOTE)
        if len(state["beds"]) >= MAX_BEDS:
            raise HerbGardenRefused("garden bed list is full; no beds were deleted")
        row = {
            "id": new_id("bed", [item.get("id") for item in state["beds"]]),
            "name": clean_name,
            "sun": clean_sun,
            "soil": clean_soil,
            "note": clean_note,
            "created_at": now,
        }
        state["beds"].append(row)
        self._save(state)
        self._log("action", "Herb garden bed added", clean_name, bed_id=row["id"])
        return {
            "ok": True,
            "bed": row,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    def _bed_view(self, row: Mapping[str, Any], state: Mapping[str, Any]) -> Dict[str, Any]:
        plants = [item for item in state["plants"] if item.get("bed_id") == row.get("id")]
        item = dict(row)
        item["plant_count"] = len(plants)
        item["content_hidden"] = False
        return item

    def list_beds(self, *, include_hidden: bool = False) -> List[Dict[str, Any]]:
        state = self._load()
        if not state["consent"].get("active"):
            if not include_hidden:
                return []
            return [{"id": row.get("id"), "content_hidden": True} for row in state["beds"]]
        return [self._bed_view(row, state) for row in state["beds"]]

    def _plant_view(self, row: Mapping[str, Any], state: Mapping[str, Any]) -> Dict[str, Any]:
        bed = next((item for item in state["beds"] if item.get("id") == row.get("bed_id")), None)
        item = dict(row)
        item["bed_name"] = bed.get("name", "") if bed else ""
        item["purpose_note"] = PURPOSE_NOTES.get(str(row.get("purpose") or "other"), PURPOSE_NOTES["other"])
        item["content_hidden"] = False
        return item

    def list_plants(self, bed_id: Any = "", *, include_hidden: bool = False) -> List[Dict[str, Any]]:
        state = self._load()
        wanted = clean(bed_id, 60)
        if not state["consent"].get("active"):
            if not include_hidden:
                return []
            return [
                {"id": row.get("id"), "content_hidden": True}
                for row in state["plants"]
                if not wanted or row.get("bed_id") == wanted
            ]
        out = [
            self._plant_view(row, state)
            for row in state["plants"]
            if not wanted or row.get("bed_id") == wanted
        ]
        out.sort(
            key=lambda row: (
                str(row.get("bed_name") or "").casefold(),
                str(row.get("name") or "").casefold(),
                str(row.get("id") or ""),
            )
        )
        return out

    def add_plant(
        self,
        bed_id: Any,
        *,
        name: Any,
        purpose: Any = "culinary",
        days_to_harvest: Any = None,
        note: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        require_consent(
            state["consent"],
            HerbGardenRefused,
            "Herb garden consent is not active. Add a bed with --consent or renew consent first.",
        )
        bed = self._find_bed(state, bed_id)
        clean_name = _clean_text(name, "plant name", MAX_NAME)
        if not clean_name:
            raise HerbGardenError("plant name cannot be empty")
        clean_purpose = _choice(purpose, PURPOSES, "purpose")
        days = _days(days_to_harvest)
        clean_note = _clean_text(note, "note", MAX_NOTE)
        if len(state["plants"]) >= MAX_PLANTS:
            raise HerbGardenRefused("plant list is full; no plants were deleted")
        row = {
            "id": new_id("plant", [item.get("id") for item in state["plants"]]),
            "bed_id": bed["id"],
            "name": clean_name,
            "purpose": clean_purpose,
            "days_to_harvest": days,
            "note": clean_note,
            "created_at": self._now(),
        }
        state["plants"].append(row)
        self._save(state)
        self._log("action", "Herb garden plant added", clean_name, bed_id=bed["id"], plant_id=row["id"])
        return {
            "ok": True,
            "plant": self._plant_view(row, state),
            "bed": self._bed_view(bed, state),
            "medical_advice": False,
            "dosage_guidance": False,
            "medical_claim_checked": False,
            "stop_line": SAFETY["stop_and_get_help"],
            "limits": LIMITS,
            "safety": self.safety(),
        }

    def plan(self) -> Dict[str, Any]:
        state = self._load()
        if not state["consent"].get("active"):
            return {
                "ok": True,
                "content_hidden": True,
                "bed_count": 0,
                "plant_count": 0,
                "hidden_bed_count": len(state["beds"]),
                "hidden_plant_count": len(state["plants"]),
                "beds": [],
                "medical_advice": False,
                "dosage_guidance": False,
                "medical_claim_checked": False,
                "consent": dict(state["consent"]),
                "limits": LIMITS,
                "privacy_note": PRIVACY_NOTE,
                "safety": self.safety(),
                "sources": self.sources(),
            }
        beds = []
        for bed in state["beds"]:
            plants = [self._plant_view(row, state) for row in state["plants"] if row.get("bed_id") == bed.get("id")]
            item = dict(bed)
            item["plants"] = plants
            beds.append(item)
        beds.sort(key=lambda row: (str(row.get("name") or "").casefold(), str(row.get("id") or "")))
        return {
            "ok": True,
            "content_hidden": False,
            "bed_count": len(beds),
            "plant_count": len(state["plants"]),
            "hidden_bed_count": 0,
            "hidden_plant_count": 0,
            "beds": beds,
            "medical_advice": False,
            "dosage_guidance": False,
            "medical_claim_checked": False,
            "stop_line": SAFETY["stop_and_get_help"],
            "consent": dict(state["consent"]),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def guide(self) -> Dict[str, Any]:
        steps = [
            "Use this garden plan to track space, sun, soil and the owner's own days-to-harvest notes. It gives no medical advice, dosage, cure claim or treatment instruction.",
            "Identify every plant with a reliable local source before eating or touching it. Never forage or use a plant you cannot identify with certainty, and keep unknown berries, seeds, oils and plant material away from children and pets.",
            "Ask a qualified clinician or pharmacist about possible herb-medicine interactions before using any herb as medicine. Take extra care in pregnancy, while nursing, for children, before surgery or with prescription medicine.",
            "Never stop, change or replace prescribed medicine because of a garden plan. Stop using a herb and ask a clinician or pharmacist about side effects or interactions.",
            "Follow every pesticide label exactly: apply only the recommended amount, mix outdoors or in a well-ventilated area, keep pesticides away from food, children and pets, and ventilate after use.",
            "For suspected poisoning, get fresh air and rinse skin or eyes with running water. Call Poison Help at 1-800-222-1222 or local emergency services. Call emergency services for trouble breathing, chest pain, severe swelling, confusion or a seizure.",
        ]
        return {
            "ok": True,
            "steps": steps,
            "medical_advice": False,
            "dosage_guidance": False,
            "identifies_plants": False,
            "checks_interactions": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def revoke(self) -> Dict[str, Any]:
        state = self._load()
        if state["consent"].get("active") is not True:
            raise HerbGardenRefused("herb garden consent is already revoked")
        state["consent"]["active"] = False
        state["consent"]["revoked_at"] = self._now()
        self._save(state)
        self._log("decision", "Herb garden consent revoked", "", hidden_beds=len(state["beds"]))
        return {
            "ok": True,
            "consent": dict(state["consent"]),
            "hidden_beds": len(state["beds"]),
            "hidden_plants": len(state["plants"]),
            "content_hidden": True,
            "message": "Consent revoked. Garden beds, plants and notes are hidden and not deleted.",
            "limits": LIMITS,
        }

    def reconsent(self, *, consent: bool = False, consent_by: Any = "") -> Dict[str, Any]:
        state = self._load()
        renew_consent(
            state,
            consent=consent,
            consent_by=consent_by,
            refused_cls=HerbGardenRefused,
            error_cls=HerbGardenError,
            now=self._now(),
        )
        self._save(state)
        self._log("decision", "Herb garden consent renewed", "")
        return {"ok": True, "consent": dict(state["consent"]), "limits": LIMITS}

    def status(self) -> Dict[str, Any]:
        data = self.plan()
        data["bed_count"] = data.get("bed_count", 0)
        return data

    def format_plan(self, data: Mapping[str, Any]) -> str:
        lines = ["Herb and Medicine Garden Planner (garden plan only; no medical advice or dosage)"]
        if data.get("content_hidden"):
            lines.append("Garden beds and plants are hidden by revoked consent (or no active consent).")
            lines.append(
                f"Hidden beds: {data.get('hidden_bed_count', 0)}  "
                f"Hidden plants: {data.get('hidden_plant_count', 0)}"
            )
        else:
            lines.append(f"Garden beds: {data.get('bed_count', 0)}  Plants: {data.get('plant_count', 0)}")
            for bed in data.get("beds") or []:
                lines.append(
                    f"- {bed.get('name')}  sun={bed.get('sun')}  soil={bed.get('soil')}  "
                    f"plants={len(bed.get('plants') or [])}"
                )
                for plant in bed.get("plants") or []:
                    days = plant.get("days_to_harvest")
                    day_text = f"  days_to_harvest={days}" if days is not None else ""
                    lines.append(
                        f"    - {plant.get('name')}  purpose={plant.get('purpose')}{day_text}"
                    )
                    note = plant.get("note")
                    if note:
                        lines.append(f"      note: {note}")
        lines.append(str(data.get("limits", LIMITS)))
        lines.append("Stop and get help: " + str(SAFETY["stop_and_get_help"]))
        return "\n".join(lines)

    def format_guide(self, data: Mapping[str, Any]) -> str:
        lines = ["Herb garden safety guide (no medical advice, dosage or treatment instructions)"]
        for index, step in enumerate(data.get("steps") or [], start=1):
            lines.append(f"{index}. {step}")
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "bed-add",
            "bed-list",
            "plant-add",
            "plant-list",
            "plan",
            "guide",
            "revoke",
            "reconsent",
            "status",
            "safety",
            "sources",
        ],
        help=(
            "bed-add, bed-list, plant-add, plant-list, plan, guide, revoke, "
            "reconsent, status, safety or sources"
        ),
    )
    parser.add_argument("value", nargs="?", default="", help="bed name/id or plant filter")
    parser.add_argument("--bed", default="", help="garden bed id for plant-add or plant-list filter")
    parser.add_argument("--name", default="", help="bed-add or plant-add: name")
    parser.add_argument("--sun", default="part", help="bed-add: " + ", ".join(SUN_OPTIONS))
    parser.add_argument("--soil", default="other", help="bed-add: " + ", ".join(SOIL_OPTIONS))
    parser.add_argument("--purpose", default="culinary", help="plant-add: " + ", ".join(PURPOSES))
    parser.add_argument(
        "--days-to-harvest",
        dest="days_to_harvest",
        default="",
        help="plant-add: owner-entered days to harvest (1 to 3650)",
    )
    parser.add_argument("--note", default="", help="short note without medical instructions or contact details")
    parser.add_argument("--consent", action="store_true", help="explicit consent for garden records")
    parser.add_argument("--consent-by", dest="consent_by", default="", help="name of the person who gave consent")
    parser.add_argument("--all", dest="include_all", action="store_true", help="list: include hidden markers")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    planner = HerbGardenPlanner(workspace)
    try:
        if action == "bed-add":
            result = planner.add_bed(
                str(getattr(args, "name", "") or "").strip() or value,
                sun=getattr(args, "sun", "part"),
                soil=getattr(args, "soil", "other"),
                note=getattr(args, "note", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["bed"]
                print(f"Added garden bed {row['id']}  {row['name']}  sun={row['sun']}  soil={row['soil']}")
            return 0
        if action == "bed-list":
            list_rows = planner.list_beds(include_hidden=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "beds": list_rows})
            elif not list_rows:
                print("No garden beds are visible.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (consent revoked)")
                    else:
                        print(
                            f"{row['id']}  {row['name']}  sun={row['sun']}  soil={row['soil']}  "
                            f"plants={row.get('plant_count', 0)}"
                        )
            return 0
        if action == "plant-add":
            ident = str(getattr(args, "bed", "") or "").strip() or value
            result = planner.add_plant(
                ident,
                name=getattr(args, "name", ""),
                purpose=getattr(args, "purpose", "culinary"),
                days_to_harvest=getattr(args, "days_to_harvest", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["plant"]
                days = f"  days_to_harvest={row['days_to_harvest']}" if row.get("days_to_harvest") else ""
                print(
                    f"Added plant {row['id']}  {row['name']}  bed={row['bed_name']}  "
                    f"purpose={row['purpose']}{days}"
                )
                print("This is a garden plan only, not medical advice or a dosage.")
            return 0
        if action == "plant-list":
            ident = str(getattr(args, "bed", "") or "").strip() or value
            list_rows = planner.list_plants(
                ident if ident else "",
                include_hidden=bool(getattr(args, "include_all", False)),
            )
            if as_json:
                print_json({"ok": True, "plants": list_rows})
            elif not list_rows:
                print("No garden plants are visible.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (consent revoked)")
                    else:
                        days = f"  days_to_harvest={row['days_to_harvest']}" if row.get("days_to_harvest") else ""
                        print(
                            f"{row['id']}  {row['name']}  bed={row.get('bed_name', '')}  "
                            f"purpose={row['purpose']}{days}"
                        )
            return 0
        if action in ("plan", "status"):
            data = planner.plan()
            if as_json:
                print_json(data)
            else:
                print(planner.format_plan(data))
            return 0
        if action == "guide":
            data = planner.guide()
            if as_json:
                print_json(data)
            else:
                print(planner.format_guide(data))
            return 0
        if action == "revoke":
            result = planner.revoke()
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "reconsent":
            result = planner.reconsent(
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print("Consent renewed for herb garden records.")
            return 0
        if action == "safety":
            block = planner.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            list_rows = planner.sources()
            if as_json:
                print_json({"ok": True, "sources": list_rows})
            else:
                for row in list_rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Herb and Medicine Garden Planner could not finish", "unknown action", as_json)
        return 2
    except HerbGardenError as exc:
        fail(
            "Herb and Medicine Garden Planner could not finish",
            str(exc),
            as_json,
            refused=isinstance(exc, HerbGardenRefused),
        )
        return 1 if isinstance(exc, HerbGardenRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Herb and Medicine Garden Planner could not finish", str(exc), as_json)
        return 2


__all__ = [
    "LIMITS",
    "MAX_BEDS",
    "MAX_DAYS",
    "MAX_PLANTS",
    "PRIVACY_NOTE",
    "PURPOSES",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOIL_OPTIONS",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "SUN_OPTIONS",
    "HerbGardenError",
    "HerbGardenPlanner",
    "HerbGardenRefused",
    "add_arguments",
    "handle_cli",
]
