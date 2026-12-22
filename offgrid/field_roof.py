"""Roof and leak inspector: a local owner log with fall and electrical safety.

This tool helps an owner record a ground, binocular, attic or ceiling
inspection.  It gives general safety checks and next steps.  It does not see
the roof, does not analyze photos, and cannot judge structural safety or
certify that a roof is leak-free.  Any roof work or height or electrical
danger needs a qualified roofer or electrician.

Every warning carries why, recognize, safe_procedure, stop_and_get_help and
verified official source records.  State stays under ``.offgrid/field/`` and
nothing is sent over a network.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

from .field_log import FieldLogError, record as log_record
from .field_sources import source_records
from .path_safety import is_link_like
from .private_state import (
    ensure_private_dir,
    harden_file,
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILE = "roof.json"
PHOTO_DIRECTORY = ".offgrid/field/roof/photos"
SCHEMA_VERSION = 1
MAX_TEXT = 600
MAX_NOTE = 300
MAX_PHOTO_BYTES = 20 * 1024 * 1024
MAX_OBSERVATIONS = 500
MAX_PHOTOS = 100
MAX_INSPECTIONS = 100

AREAS = (
    "roof",
    "gutters",
    "attic",
    "ceiling",
    "flashing",
    "vents",
    "chimney",
    "skylight",
    "wall",
)
WEATHERS = ("dry", "wet", "icy", "snow", "storm", "hot")
ACCESSES = ("ground", "binoculars", "attic", "ladder")
SEVERITIES = ("notice", "warning", "critical")

CHECK_LABELS: Dict[str, str] = {
    "safe_from_ground": "I stayed on the ground or in the attic/at ceiling level from a safe place.",
    "ladder_inspected": "I did not use a ladder, or I inspected it and it is sound and steady.",
    "no_power_lines": "There are no power lines, service drops or electrical hazards near the work area.",
    "weather_safe": "The weather is dry and safe, or I stayed off the roof in wet, icy, snowy or stormy weather.",
    "near_electrical_stop": "I did not touch anything near water and electricity; I stopped and called for help.",
    "no_roof_climb": "I did not climb onto the roof alone or without proper fall protection.",
    "professional_contacted": "I called a qualified roofer or electrician for any height, roof-work or electrical danger.",
}
REQUIRED_CHECKS = tuple(CHECK_LABELS)

LIMITS = (
    "OffGrid cannot see your roof and does not analyze photos. It cannot judge "
    "structural safety or certify that a roof is leak-free or safe. This is an "
    "owner inspection log and a general safety checklist. Never climb a roof "
    "alone or without proper fall protection, and never work near power lines. "
    "Hire a qualified roofer or electrician for roof work, height danger or any "
    "electrical hazard."
)
PHOTO_NOTE = (
    "The photo was copied and hashed as an owner reference. OffGrid did not "
    "look at the photo and does not analyze images."
)
VERIFICATION_NOTE = (
    "Owner-recorded inspection checklist only. OffGrid did not inspect the roof "
    "and cannot certify it is leak-free or safe."
)


class RoofError(ValueError):
    """A roof inspector value or action was not valid."""


class RoofRefused(RoofError):
    """A roof action was refused for safety."""


# ---------------------------------------------------------------------------
# safety blocks
# ---------------------------------------------------------------------------
def _safety(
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


def _ladder_safety() -> Dict[str, Any]:
    return _safety(
        "ladder_fall",
        why=(
            "Falls are serious and can cause broken bones or head injury. "
            "Ladder defects and unprotected roof edges cause falls."
        ),
        recognize=(
            "A wobbly, bent, cracked, missing-rung or slippery ladder; "
            "climbing alone; working near an unprotected roof edge; wet, icy "
            "or windy roof; roof work at height."
        ),
        safe_procedure=(
            "Inspect the ladder before each use. Face the ladder when climbing "
            "and keep three points of contact. Do not use a damaged ladder; "
            "tag it and remove it from service. Stay off wet, icy or stormy "
            "roofs. Do not climb onto the roof alone or without proper fall "
            "protection and a safe plan. Use binoculars or inspect from the "
            "ground or attic when you can."
        ),
        stop_and_get_help=(
            "Do not climb if you are alone, unsure, or the roof is wet, icy, "
            "stormy or damaged. Call a qualified roofer. Call local emergency "
            "services for a fall, head injury or someone stuck at height."
        ),
        source_ids=(
            "osha-ladders-1910-23",
            "osha-fall-protection-1910-28",
            "cdc-older-adult-falls",
            "medlineplus-first-aid",
        ),
    )


def _weather_safety(weather: str = "wet") -> Dict[str, Any]:
    return _safety(
        f"wet_or_storm_roof_{weather}",
        why=(
            "Wet, icy, snowy and storm-damaged roofs are slippery and may have "
            "hidden damage. Storm water and flood water can knock a person "
            "down or carry them away, and wind can make roofs and ladders "
            "unsafe."
        ),
        recognize=(
            "Rain, ice, snow, high wind, storms, flood water or debris; "
            "wet or slick shingles; sagging or torn roofing; a roof that looks "
            "or feels unstable."
        ),
        safe_procedure=(
            "Do not climb the roof during wet, icy, snowy or stormy weather. "
            "Wait for dry, calm conditions. Inspect from the ground with "
            "binoculars or from the attic. Never walk, swim or drive through "
            "flood water. Keep away from downed wires and damaged trees."
        ),
        stop_and_get_help=(
            "If the roof is damaged, sagging or leaking badly, keep people "
            "out of the room and call a qualified roofer. Call local emergency "
            "services for a collapse, a downed power line, flood danger or "
            "someone who is hurt."
        ),
        source_ids=(
            "osha-fall-protection-1910-28",
            "nws-flood",
            "nws-wind",
            "medlineplus-first-aid",
        ),
    )


def _water_electrical_safety() -> Dict[str, Any]:
    return _safety(
        "water_near_electrical",
        why=(
            "Water near electrical outlets, wiring or a breaker panel can cause "
            "electric shock or fire. Electrical smoke can be deadly."
        ),
        recognize=(
            "An active leak near a ceiling light, fan, outlet, panel or wiring; "
            "sparking, buzzing, burning smell or smoke; warm or discolored "
            "wiring; water running down a wall near electrical equipment."
        ),
        safe_procedure=(
            "Do not touch water or wet electrical equipment. Keep everyone "
            "away from the room. Do not switch anything on or off. If you see "
            "smoke or fire, get everyone out and call local emergency services "
            "from a safe place."
        ),
        stop_and_get_help=(
            "Call a qualified electrician. If there is smoke, burning, "
            "sparking or fire, get out and call local emergency services. Do "
            "not enter until a professional says it is safe."
        ),
        source_ids=(
            "redcross-generator-safety",
            "usfa-smoke-alarms",
            "ready-power-outages",
            "medlineplus-first-aid",
        ),
    )


def _smoke_safety() -> Dict[str, Any]:
    return _safety(
        "smoke_or_burning",
        why=(
            "Smoke, burning or sparking from electrical equipment or a roof "
            "can mean a fire. Smoke alarms give early warning and save lives."
        ),
        recognize=(
            "Smoke, a burning smell, sparking, flames, a hot wall or ceiling, "
            "or a smoke alarm sounding."
        ),
        safe_procedure=(
            "Get everyone out of the building. Do not use water on electrical "
            "equipment. Call local emergency services from a safe place. Stay "
            "out until the fire department says it is safe. Keep working smoke "
            "alarms on every level."
        ),
        stop_and_get_help=(
            "Get out and call local emergency services. Do not re-enter the "
            "building for belongings."
        ),
        source_ids=(
            "usfa-smoke-alarms",
            "redcross-generator-safety",
            "medlineplus-first-aid",
        ),
    )


def _structural_safety() -> Dict[str, Any]:
    return _safety(
        "structural_damage",
        why=(
            "A sagging or bowed ceiling or roof can collapse and cause serious "
            "injury. Falls and falling objects hurt people of any age."
        ),
        recognize=(
            "A ceiling or roof that sags or bows, new cracks, a door or window "
            "that sticks, creaking or cracking sounds, or a bulge holding "
            "water."
        ),
        safe_procedure=(
            "Keep everyone out of the room or building. Do not poke the "
            "bulge or try to prop up the roof yourself. Move to a safe place "
            "and keep the area clear until a qualified professional inspects "
            "it."
        ),
        stop_and_get_help=(
            "If the ceiling or roof is sagging, cracking or collapsing, leave "
            "and call local emergency services if anyone is hurt or in danger. "
            "Call a qualified roofer or building professional before returning."
        ),
        source_ids=(
            "osha-fall-protection-1910-28",
            "cdc-older-adult-falls",
            "medlineplus-first-aid",
        ),
    )


def _general_safety() -> Dict[str, Any]:
    return _safety(
        "roof_and_leak_inspection",
        why=(
            "Roof inspection can expose you to falls, electricity and weather. "
            "A small leak can also hide structural or electrical damage."
        ),
        recognize=(
            "A leak, stain, missing shingle, damaged flashing, clogged gutter, "
            "wet insulation, roof damage after a storm, near electrical wires."
        ),
        safe_procedure=(
            "Inspect from the ground with binoculars or from the attic. Do not "
            "climb the roof alone or without proper fall protection. Stay away "
            "from power lines, wet electrical equipment and storm damage. "
            "Record what you see and take photos from a safe place."
        ),
        stop_and_get_help=(
            "Call a qualified roofer for roof work or height danger, and a "
            "qualified electrician for water near electrical equipment. Call "
            "local emergency services for smoke, fire, a collapse, a fall or "
            "a downed power line."
        ),
        source_ids=(
            "osha-ladders-1910-23",
            "osha-fall-protection-1910-28",
            "cdc-older-adult-falls",
            "medlineplus-first-aid",
        ),
    )


def _next_steps(area: str) -> List[str]:
    table = {
        "roof": [
            "Look for missing, lifted, cracked or curled shingles from the ground with binoculars.",
            "Note the location and size of any damaged area. Do not climb onto the roof.",
            "Call a qualified roofer for missing shingles, sagging or storm damage.",
        ],
        "gutters": [
            "Look for overflow, stains, separated joints or plants growing in the gutter from the ground.",
            "Clear light debris only from the ground with a stable tool; do not climb a ladder alone.",
            "Call a roofer for sagging gutters or damage near electrical service.",
        ],
        "attic": [
            "Use a flashlight from a safe standing place. Do not walk on unsupported ceiling boards.",
            "Look for stains, damp wood, daylight gaps, mold or wet insulation. Mark the spot.",
            "Photograph from the access point and call a roofer if you see water or damage.",
        ],
        "ceiling": [
            "Mark the edge of any stain with a light pencil line to see if it grows.",
            "Do not poke, press or cut the ceiling. Keep away if it is wet or sagging.",
            "Call a roofer for an active leak and an electrician if water is near a light or outlet.",
        ],
        "flashing": [
            "Note staining or gaps near chimneys, walls and roof valleys from a safe view.",
            "Do not seal or repair flashing from an unsafe position. Call a roofer.",
            "Take a ground photo and record the location.",
        ],
        "vents": [
            "Check for missing or damaged vent covers from the ground or attic.",
            "Look for water staining around the vent. Do not reach into a vent.",
            "Call a roofer for a missing cover or active leak.",
        ],
        "chimney": [
            "Look for leaning, loose bricks, cracks or missing caps from the ground.",
            "Do not climb the roof or chimney. Keep people away from falling bricks.",
            "Call a qualified chimney or roof professional for damage.",
        ],
        "skylight": [
            "Look for cracked glass, fogging, water stains or a damaged seal.",
            "Keep away from broken glass. Do not climb onto the roof to repair it.",
            "Call a qualified professional for a cracked skylight or leak.",
        ],
        "wall": [
            "Note water stains, bubbling paint, swelling or cracks on walls and ceilings below the roof.",
            "Do not touch wet electrical outlets or switches.",
            "Take a photo from a safe place and call a roofer; call an electrician for electrical signs.",
        ],
    }
    return list(table.get(area, table["roof"]))


URGENT_WORDS = (
    "smoke",
    "burning",
    "sparking",
    "spark",
    "flames",
    "fire",
    "sagging",
    "sag",
    "bowed",
    "bowing",
    "collapse",
    "collapsing",
    "live wire",
    "downed line",
    "power line",
)
ELECTRICAL_WORDS = (
    "electrical",
    "outlet",
    "panel",
    "breaker",
    "wiring",
    "wire",
    "light",
    "switch",
    "fixture",
)


# ---------------------------------------------------------------------------
# validation and state helpers
# ---------------------------------------------------------------------------
def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())[:limit]


def _require_text(value: Any, label: str, limit: int = MAX_TEXT) -> str:
    text = _clean(value, limit)
    if not text:
        raise RoofError(f"give a short {label}")
    return text


def _state_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILE


def _empty_state() -> Dict[str, Any]:
    return {"version": SCHEMA_VERSION, "inspections": []}


def _normalize_check(row: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(row, Mapping):
        return None
    key = _clean(row.get("key"), 60)
    if key not in CHECK_LABELS:
        return None
    return {
        "key": key,
        "passed": bool(row.get("passed")),
        "note": _clean(row.get("note"), MAX_NOTE),
        "at": _clean(row.get("at"), 40),
    }


def _normalize_inspection(row: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(row, Mapping):
        return None
    ident = _clean(row.get("id"), 64)
    name = _clean(row.get("name"), 120)
    if not ident or not name:
        return None
    areas = [
        _clean(area, 30)
        for area in (row.get("areas") if isinstance(row.get("areas"), list) else [])
        if _clean(area, 30) in AREAS
    ]
    weather = _clean(row.get("weather"), 20)
    if weather not in WEATHERS:
        weather = "dry"
    access = _clean(row.get("access"), 20)
    if access not in ACCESSES:
        access = "ground"
    checks = [
        item
        for item in (_normalize_check(entry) for entry in (row.get("checks") or []))
        if item
    ]
    observations = [
        dict(item)
        for item in (row.get("observations") or [])
        if isinstance(item, Mapping)
    ][-MAX_OBSERVATIONS:]
    photos = [
        dict(item) for item in (row.get("photos") or []) if isinstance(item, Mapping)
    ][-MAX_PHOTOS:]
    alerts = [
        dict(item) for item in (row.get("alerts") or []) if isinstance(item, Mapping)
    ][-MAX_OBSERVATIONS:]
    return {
        "id": ident,
        "name": name,
        "areas": areas or ["roof", "gutters", "attic", "ceiling"],
        "weather": weather,
        "access": access,
        "note": _clean(row.get("note"), MAX_NOTE),
        "created_at": _clean(row.get("created_at"), 40),
        "observations": observations,
        "photos": photos,
        "checks": checks,
        "alerts": alerts,
        "status": _clean(row.get("status"), 40) or "open",
        "verified": bool(row.get("verified")),
        "urgent": bool(row.get("urgent")),
        "verified_at": _clean(row.get("verified_at"), 40),
        "verification": dict(row.get("verification"))
        if isinstance(row.get("verification"), Mapping)
        else None,
        "warnings": [dict(item) for item in (row.get("warnings") or []) if isinstance(item, Mapping)],
        "log": [dict(item) for item in (row.get("log") or []) if isinstance(item, Mapping)][-500:],
    }


def _load_state(root: Path) -> Dict[str, Any]:
    state = _empty_state()
    raw = read_private_json(root, _state_path(root))
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    rows = raw.get("inspections") if isinstance(raw.get("inspections"), list) else []
    for row in rows[-MAX_INSPECTIONS:]:
        item = _normalize_inspection(row)
        if item:
            state["inspections"].append(item)
    return state


def _save_state(root: Path, state: Mapping[str, Any]) -> None:
    path = _state_path(root)
    if not safe_state_path(root, path):
        raise RoofError("the roof inspection state path is not safe to write")
    write_private_json(
        root,
        path,
        state,
        error_cls=RoofError,
        invalid_message="the roof inspection state path is not safe to write",
        failure_prefix="the roof inspection state could not be saved",
    )


def _safe_extension(path: Path) -> str:
    suffix = path.suffix.lower()
    if 1 <= len(suffix) <= 8 and all(ch.isalnum() or ch == "." for ch in suffix):
        return suffix
    return ".bin"


# ---------------------------------------------------------------------------
# inspector
# ---------------------------------------------------------------------------
class RoofInspector:
    """One workspace's local roof and leak inspection records."""

    def __init__(self, root: Any, *, clock: Optional[Callable[[], float]] = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock
        self._state = _load_state(self.root)

    def _now(self) -> str:
        return utc_stamp(self.clock)

    def _save(self) -> None:
        _save_state(self.root, self._state)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        try:
            log_record(self.root, category, "roof", title, detail, meta=meta or None, clock=self.clock)
        except FieldLogError:
            pass

    def _find(self, inspection_id: Any) -> Dict[str, Any]:
        ident = _clean(inspection_id, 64)
        if not ident:
            raise RoofError("give an inspection id")
        for row in self._state["inspections"]:
            if row.get("id") == ident:
                return row
        raise RoofError(f"No roof inspection with id {ident!r} is saved")

    # -- start -------------------------------------------------------------
    def start(
        self,
        name: Any,
        *,
        areas: Any = None,
        weather: Any = "dry",
        access: Any = "ground",
        note: Any = "",
    ) -> Dict[str, Any]:
        clean_name = _require_text(name, "inspection name", 120)
        weather_text = _clean(weather, 20).lower() or "dry"
        if weather_text not in WEATHERS:
            raise RoofError("weather must be one of: " + ", ".join(WEATHERS))
        access_text = _clean(access, 20).lower() or "ground"
        if access_text not in ACCESSES:
            raise RoofError("access must be one of: " + ", ".join(ACCESSES))
        if areas is None:
            area_list = ["roof", "gutters", "attic", "ceiling"]
        elif isinstance(areas, str):
            area_list = [
                part.strip().lower().replace(" ", "_")
                for part in areas.replace(";", ",").split(",")
                if part.strip()
            ]
        else:
            try:
                area_list = [str(part).strip().lower() for part in areas if str(part).strip()]
            except TypeError:
                raise RoofError("areas must be a list of roof areas") from None
        cleaned_areas: List[str] = []
        for area in area_list:
            if area not in AREAS:
                raise RoofError("area must be one of: " + ", ".join(AREAS))
            if area not in cleaned_areas:
                cleaned_areas.append(area)
        if not cleaned_areas:
            raise RoofError("choose at least one inspection area")

        now = self._now()
        warnings: List[Dict[str, Any]] = []
        if weather_text in ("wet", "icy", "snow", "storm"):
            warnings.append(_weather_safety(weather_text))
        if access_text == "ladder":
            warnings.append(_ladder_safety())
        if "roof" in cleaned_areas and access_text != "attic":
            warnings.append(
                _safety(
                    "roof_area_ground_view",
                    why="A roof can be high, steep, wet or damaged. Falls from a roof are serious.",
                    recognize="Any roof edge, missing shingle, damaged area or need to climb.",
                    safe_procedure=(
                        "Inspect the roof area from the ground with binoculars or from an "
                        "attic access point. Do not climb onto the roof."
                    ),
                    stop_and_get_help=(
                        "Call a qualified roofer for any roof work, height danger or storm "
                        "damage. Call local emergency services for a fall or a downed line."
                    ),
                    source_ids=(
                        "osha-ladders-1910-23",
                        "osha-fall-protection-1910-28",
                        "cdc-older-adult-falls",
                    ),
                )
            )
        ident = uuid.uuid4().hex[:12]
        inspection: Dict[str, Any] = {
            "id": ident,
            "name": clean_name,
            "areas": cleaned_areas,
            "weather": weather_text,
            "access": access_text,
            "note": _clean(note, MAX_NOTE),
            "created_at": now,
            "observations": [],
            "photos": [],
            "checks": [],
            "alerts": [],
            "status": "open",
            "verified": False,
            "urgent": False,
            "verified_at": "",
            "verification": None,
            "warnings": warnings,
            "log": [{"at": now, "event": "started", "detail": f"Inspection started for {', '.join(cleaned_areas)}."}],
        }
        self._state["inspections"].append(inspection)
        self._state["inspections"] = self._state["inspections"][-MAX_INSPECTIONS:]
        self._save()
        self._log(
            "action",
            "Roof inspection started",
            f"{clean_name}: {', '.join(cleaned_areas)} ({weather_text}, {access_text}).",
            inspection_id=ident,
        )
        return {"ok": True, "inspection": copy.deepcopy(inspection), **copy.deepcopy(inspection), "safety": _general_safety()}

    # -- observe -----------------------------------------------------------
    def observe(
        self,
        inspection_id: Any,
        area: Any,
        observation: Any,
        *,
        severity: Any = "notice",
        active_leak: bool = False,
        near_electrical: bool = False,
        at: Any = None,
    ) -> Dict[str, Any]:
        inspection = self._find(inspection_id)
        area_text = _clean(area, 30).lower()
        if area_text not in AREAS:
            raise RoofError("area must be one of: " + ", ".join(AREAS))
        text = _require_text(observation, "observation", MAX_TEXT)
        level = _clean(severity, 20).lower() or "notice"
        if level not in SEVERITIES:
            raise RoofError("severity must be one of: " + ", ".join(SEVERITIES))
        stamp = _clean(at, 40) or self._now()
        low = text.lower()
        urgent_alerts: List[Dict[str, Any]] = []
        if any(word in low for word in ("smoke", "burning", "sparking", "spark", "flames", "fire")):
            urgent_alerts.append({"type": "smoke_or_burning", "level": "critical", "stop_and_get_help": True, "safety": _smoke_safety()})
        if any(word in low for word in URGENT_WORDS) and not urgent_alerts:
            urgent_alerts.append({"type": "structural_damage", "level": "critical", "stop_and_get_help": True, "safety": _structural_safety()})
        if any(word in low for word in URGENT_WORDS) and any(word in low for word in ("wire", "line", "power")):
            if not any(item["type"] == "structural_damage" for item in urgent_alerts):
                urgent_alerts.append({"type": "structural_damage", "level": "critical", "stop_and_get_help": True, "safety": _structural_safety()})
        electrical_context = near_electrical or any(word in low for word in ELECTRICAL_WORDS)
        if (active_leak and electrical_context) or (
            electrical_context and any(word in low for word in ("water", "leak", "drip", "wet"))
        ):
            urgent_alerts.append({"type": "water_near_electrical", "level": "critical", "stop_and_get_help": True, "safety": _water_electrical_safety()})
        if any(word in low for word in ("downed line", "power line", "live wire")):
            urgent_alerts.append(
                {
                    "type": "power_line",
                    "level": "critical",
                    "stop_and_get_help": True,
                    "safety": _safety(
                        "downed_or_live_line",
                        why="A live or downed power line can kill. Keep far away and report it.",
                        recognize="A downed wire, sparking line, sagging service drop or line near water or metal.",
                        safe_procedure="Keep everyone far away. Do not touch the line or anything it touches. Call the utility and local emergency services from a safe place.",
                        stop_and_get_help="Call local emergency services and the electric utility. Stay away until they say it is safe.",
                        source_ids=("ready-power-outages", "redcross-generator-safety", "medlineplus-first-aid"),
                    ),
                }
            )
        # Deduplicate alert types while keeping order.
        seen_types: set = set()
        deduped: List[Dict[str, Any]] = []
        for item in urgent_alerts:
            if item["type"] in seen_types:
                continue
            seen_types.add(item["type"])
            deduped.append(item)
        urgent = bool(deduped)
        steps = _next_steps(area_text)
        if urgent:
            steps = [
                item["safety"]["safe_procedure"]
                for item in deduped
                if item.get("safety")
            ]
        obs_id = uuid.uuid4().hex[:10]
        observation_row = {
            "id": obs_id,
            "area": area_text,
            "observation": text,
            "severity": "critical" if urgent else level,
            "active_leak": bool(active_leak),
            "near_electrical": bool(near_electrical),
            "at": stamp,
            "urgent": urgent,
            "alerts": deduped,
            "next_steps": steps,
        }
        inspection["observations"].append(observation_row)
        inspection["observations"] = inspection["observations"][-MAX_OBSERVATIONS:]
        # A new observation invalidates an earlier owner verification.
        inspection["verified"] = False
        inspection["verified_at"] = ""
        inspection["verification"] = None
        inspection["log"].append(
            {
                "at": stamp,
                "event": "observation",
                "detail": f"{area_text}: {text[:120]}" + (" [STOP AND GET HELP]" if urgent else ""),
            }
        )
        if urgent:
            inspection["urgent"] = True
            inspection["status"] = "stop_and_get_help"
            inspection["verified"] = False
            for item in deduped:
                alert_row = {"at": stamp, "observation_id": obs_id, **item}
                inspection["alerts"].append(alert_row)
            inspection["alerts"] = inspection["alerts"][-MAX_OBSERVATIONS:]
            self._save()
            self._log(
                "alert",
                "Roof inspection stops and gets help",
                f"{inspection['name']} ({area_text}): {text[:120]}",
                inspection_id=inspection["id"],
                observation_id=obs_id,
                alerts=[item["type"] for item in deduped],
            )
        else:
            if level in ("warning", "critical") and inspection["status"] == "open":
                inspection["status"] = "needs_review"
            self._save()
            self._log(
                "notice" if level == "notice" else "alert",
                "Roof observation recorded",
                f"{inspection['name']} ({area_text}): {text[:120]}",
                inspection_id=inspection["id"],
                observation_id=obs_id,
                severity=level,
            )
        safety = deduped[0]["safety"] if deduped else _general_safety()
        return {
            "ok": True,
            "inspection_id": inspection["id"],
            "observation": copy.deepcopy(observation_row),
            "alerts": copy.deepcopy(deduped),
            "status": inspection["status"],
            "next_steps": list(steps),
            "safety": copy.deepcopy(safety),
            "message": (
                "STOP AND GET HELP. " + safety["stop_and_get_help"]
                if urgent
                else "Observation saved."
            ),
        }

    # -- photos ------------------------------------------------------------
    def _copy_photo(self, photo_path: Any, *, area: str = "") -> Dict[str, Any]:
        if not str(photo_path or "").strip():
            raise RoofError("give a photo path with --photo")
        source = Path(str(photo_path)).expanduser()
        if is_link_like(source):
            raise RoofError("the photo must be a real file, not a symbolic link")
        if not source.is_file():
            raise RoofError("the photo file does not exist")
        try:
            data = source.read_bytes()
        except OSError as exc:
            raise RoofError(f"the photo could not be read: {exc}") from None
        if not data:
            raise RoofError("the photo file is empty")
        if len(data) > MAX_PHOTO_BYTES:
            raise RoofError("the photo is too large (maximum 20 MB)")
        digest = hashlib.sha256(data).hexdigest()
        directory = self.root / PHOTO_DIRECTORY
        if not safe_state_path(self.root, directory / "placeholder"):
            raise RoofError("the roof photo folder is not safe to write")
        target = directory / f"{uuid.uuid4().hex[:12]}{_safe_extension(source)}"
        try:
            ensure_private_dir(directory)
            if is_link_like(target):
                raise RoofError("the roof photo path is a symbolic link")
            temporary = target.with_name(target.name + ".tmp")
            if is_link_like(temporary):
                raise RoofError("the roof photo path is a symbolic link")
            temporary.write_bytes(data)
            temporary.replace(target)
            harden_file(target)
        except RoofError:
            raise
        except OSError as exc:
            raise RoofError(f"the photo copy could not be saved: {exc}") from None
        return {
            "name": _clean(source.name, 160),
            "path": f"{PHOTO_DIRECTORY}/{target.name}",
            "sha256": digest,
            "bytes": len(data),
        }

    def photo_add(
        self,
        inspection_id: Any,
        photo_path: Any,
        *,
        area: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        inspection = self._find(inspection_id)
        area_text = _clean(area, 30).lower()
        if area_text and area_text not in AREAS:
            raise RoofError("area must be one of: " + ", ".join(AREAS))
        copied = self._copy_photo(photo_path, area=area_text)
        now = self._now()
        photo = {
            "id": uuid.uuid4().hex[:10],
            "area": area_text,
            "name": copied["name"],
            "path": copied["path"],
            "sha256": copied["sha256"],
            "bytes": copied["bytes"],
            "note": _clean(note, MAX_NOTE),
            "added_at": now,
            "image_analysis": "none",
            "image_note": PHOTO_NOTE,
        }
        inspection["photos"].append(photo)
        inspection["photos"] = inspection["photos"][-MAX_PHOTOS:]
        # A new photo reference invalidates an earlier owner verification.
        inspection["verified"] = False
        inspection["verified_at"] = ""
        inspection["verification"] = None
        inspection["log"].append(
            {"at": now, "event": "photo_added", "detail": f"Photo {copied['name']} copied and hashed. No image analysis."}
        )
        self._save()
        self._log(
            "action",
            "Roof reference photo saved",
            f"{inspection['name']}: {copied['name']} (hashed, not analyzed).",
            inspection_id=inspection["id"],
            photo_id=photo["id"],
        )
        return {
            "ok": True,
            "inspection_id": inspection["id"],
            "photo": copy.deepcopy(photo),
            "note": PHOTO_NOTE,
            "message": PHOTO_NOTE,
        }

    # -- checklist and verification ----------------------------------------
    def checklist(self) -> List[Dict[str, str]]:
        return [{"key": key, "label": label} for key, label in CHECK_LABELS.items()]

    def check(
        self,
        inspection_id: Any,
        key: Any,
        *,
        passed: bool,
        note: Any = "",
    ) -> Dict[str, Any]:
        inspection = self._find(inspection_id)
        name = _clean(key, 60).lower()
        if name not in CHECK_LABELS:
            raise RoofError("unknown check key. Choose one of: " + ", ".join(CHECK_LABELS))
        if not isinstance(passed, bool):
            raise RoofError("passed must be true or false")
        now = self._now()
        row = {"key": name, "passed": bool(passed), "note": _clean(note, MAX_NOTE), "at": now}
        existing = next((item for item in inspection["checks"] if item.get("key") == name), None)
        if existing is None:
            inspection["checks"].append(row)
        else:
            existing.update(row)
        inspection["log"].append(
            {"at": now, "event": "check", "detail": f"{name}: {'passed' if passed else 'FAILED'}"}
        )
        # Any checklist change invalidates an earlier owner verification.
        inspection["verified"] = False
        inspection["verified_at"] = ""
        inspection["verification"] = None
        any_failed = any(not item.get("passed") for item in inspection["checks"])
        if any_failed and inspection["status"] != "stop_and_get_help":
            inspection["status"] = "waiting_for_safety"
        elif not any_failed and passed and inspection["status"] == "waiting_for_safety":
            inspection["status"] = "open"
        self._save()
        self._log(
            "decision",
            "Roof safety check recorded",
            f"{inspection['name']}: {name} {'passed' if passed else 'failed'}.",
            inspection_id=inspection["id"],
            check=name,
            passed=bool(passed),
        )
        return {
            "ok": True,
            "inspection_id": inspection["id"],
            "check": copy.deepcopy(row),
            "checks": copy.deepcopy(inspection["checks"]),
            "status": inspection["status"],
        }

    def verify(self, inspection_id: Any, *, owner_confirmed: bool = False) -> Dict[str, Any]:
        inspection = self._find(inspection_id)
        now = self._now()

        def _result(verified: bool, status: str, message: str, safety: Mapping[str, Any]) -> Dict[str, Any]:
            inspection["status"] = status
            inspection["verified"] = bool(verified)
            if not verified:
                inspection["verified_at"] = ""
                inspection["verification"] = None
            inspection["log"].append(
                {"at": now, "event": "verify", "detail": f"{status}: {message}"}
            )
            self._save()
            return {
                "ok": bool(verified),
                "verified": bool(verified),
                "inspection_id": inspection["id"],
                "status": status,
                "message": message,
                "verification_note": VERIFICATION_NOTE,
                "inspection": copy.deepcopy(inspection),
                "safety": copy.deepcopy(dict(safety)),
            }

        if inspection.get("urgent") or any(
            item.get("stop_and_get_help") for item in inspection.get("alerts") or []
        ):
            alert = next(
                (item for item in inspection.get("alerts") or [] if item.get("safety")),
                None,
            )
            safety = alert["safety"] if alert else _general_safety()
            return _result(
                False,
                "stop_and_get_help",
                "This inspection has an urgent hazard. Follow the stop-and-get-help steps "
                "and wait for a qualified professional. It cannot be marked verified.",
                safety,
            )
        check_map = {item["key"]: item for item in inspection.get("checks") or []}
        failed = [key for key in REQUIRED_CHECKS if key in check_map and not check_map[key].get("passed")]
        if failed:
            safety = _general_safety()
            if "weather_safe" in failed or "no_roof_climb" in failed or "ladder_inspected" in failed:
                safety = _ladder_safety()
            elif "near_electrical_stop" in failed:
                safety = _water_electrical_safety()
            return _result(
                False,
                "waiting_for_safety",
                "One or more safety checks failed (" + ", ".join(failed) + "). "
                "Stop, fix the safety problem, or call a qualified professional.",
                safety,
            )
        missing = [key for key in REQUIRED_CHECKS if key not in check_map]
        suggested = _weather_safety(inspection.get("weather") or "wet") if inspection.get("weather") in ("wet", "icy", "snow", "storm") else _general_safety()
        if missing or not owner_confirmed:
            parts = []
            if missing:
                parts.append("missing checks: " + ", ".join(missing))
            if not owner_confirmed:
                parts.append("owner confirmation is missing")
            return _result(
                False,
                "waiting_for_checks",
                "Not verified yet (" + "; ".join(parts) + "). Complete every safety check "
                "and add --owner-confirmed only when you agree the checklist is true.",
                suggested,
            )
        inspection["verified"] = True
        inspection["verified_at"] = now
        inspection["verification"] = {
            "owner_confirmed": True,
            "verification_note": VERIFICATION_NOTE,
            "checked_at": now,
        }
        self._log(
            "decision",
            "Roof inspection checklist recorded by owner",
            f"{inspection['name']}: owner-recorded checklist only, not a certification.",
            inspection_id=inspection["id"],
        )
        return _result(
            True,
            "owner_recorded_checked",
            VERIFICATION_NOTE,
            _general_safety(),
        )

    # -- reads -------------------------------------------------------------
    def show(self, inspection_id: Any) -> Dict[str, Any]:
        return copy.deepcopy(self._find(inspection_id))

    def list_inspections(self, limit: int = 50) -> List[Dict[str, Any]]:
        try:
            count = max(1, int(limit))
        except (TypeError, ValueError):
            count = 50
        rows = []
        for row in self._state["inspections"][-count:]:
            rows.append(
                {
                    "id": row.get("id"),
                    "name": row.get("name"),
                    "areas": list(row.get("areas") or []),
                    "weather": row.get("weather"),
                    "access": row.get("access"),
                    "status": row.get("status"),
                    "verified": bool(row.get("verified")),
                    "urgent": bool(row.get("urgent")),
                    "created_at": row.get("created_at"),
                    "observations": len(row.get("observations") or []),
                    "photos": len(row.get("photos") or []),
                }
            )
        return rows

    def status(self) -> Dict[str, Any]:
        rows = self._state["inspections"]
        return {
            "ok": True,
            "inspections": len(rows),
            "verified": sum(1 for row in rows if row.get("verified")),
            "stop_and_get_help": sum(
                1 for row in rows if row.get("status") == "stop_and_get_help" or row.get("urgent")
            ),
            "limits": LIMITS,
            "photo_note": PHOTO_NOTE,
            "safety": _general_safety(),
            "sources": self.sources(),
        }

    def safety(self, weather: Any = "", access: Any = "") -> Dict[str, Any]:
        weather_text = _clean(weather, 20).lower()
        access_text = _clean(access, 20).lower()
        if weather_text in ("wet", "icy", "snow", "storm"):
            block = _weather_safety(weather_text)
        elif access_text == "ladder":
            block = _ladder_safety()
        else:
            block = _general_safety()
        block = copy.deepcopy(block)
        if weather_text:
            block["weather"] = weather_text
        if access_text:
            block["access"] = access_text
        return block

    def sources(self) -> List[Dict[str, str]]:
        ids = [
            "osha-ladders-1910-23",
            "osha-fall-protection-1910-28",
            "cdc-older-adult-falls",
            "nws-flood",
            "nws-wind",
            "ready-power-outages",
            "redcross-generator-safety",
            "medlineplus-first-aid",
            "usfa-smoke-alarms",
        ]
        return source_records(ids)

    # -- formatting --------------------------------------------------------
    def format_inspection(self, inspection: Mapping[str, Any]) -> str:
        lines = [
            f"Roof inspection {inspection.get('id', '')}: {inspection.get('name', '')}",
            f"  Areas: {', '.join(inspection.get('areas') or [])}",
            f"  Weather: {inspection.get('weather', '')}; access: {inspection.get('access', '')}",
            f"  Status: {inspection.get('status', '')}",
            f"  Observations: {len(inspection.get('observations') or [])}; photos: {len(inspection.get('photos') or [])}",
        ]
        if inspection.get("urgent"):
            lines.append("  STOP AND GET HELP: an urgent hazard was recorded.")
        if inspection.get("verified"):
            lines.append("  Owner-recorded checklist complete. " + VERIFICATION_NOTE)
        for warning in inspection.get("warnings") or []:
            lines.append("  Warning: " + str(warning.get("why", "")))
            lines.append("    Stop: " + str(warning.get("stop_and_get_help", "")))
        for obs in (inspection.get("observations") or [])[-5:]:
            lines.append(f"  - {obs.get('at', '')} [{obs.get('area', '')}] {obs.get('observation', '')}")
        return "\n".join(lines)

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = [
            f"Roof inspections: {data.get('inspections', 0)}",
            f"Owner-recorded checked: {data.get('verified', 0)}",
            f"Stop and get help: {data.get('stop_and_get_help', 0)}",
            LIMITS,
        ]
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
            "start",
            "observe",
            "photo-add",
            "check",
            "verify",
            "show",
            "list",
            "status",
            "safety",
            "sources",
        ],
        help="start, observe, photo-add, check, verify, show, list, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="inspection id, name or observation text")
    parser.add_argument("--inspection", default="", help="inspection id")
    parser.add_argument("--name", default="", help="start: short inspection name")
    parser.add_argument("--area", default="", help="area: " + ", ".join(AREAS))
    parser.add_argument("--areas", default="", help="start: comma-separated areas (default roof,gutters,attic,ceiling)")
    parser.add_argument("--weather", default="dry", help="start: " + ", ".join(WEATHERS))
    parser.add_argument("--access", default="ground", help="start: " + ", ".join(ACCESSES))
    parser.add_argument("--observation", default="", help="observe: what you saw")
    parser.add_argument("--severity", default="notice", help="observe: notice, warning or critical")
    parser.add_argument("--active-leak", dest="active_leak", action="store_true", help="observe: leak is active now")
    parser.add_argument("--near-electrical", dest="near_electrical", action="store_true", help="observe: leak or damage is near electrical equipment")
    parser.add_argument("--photo", default="", help="photo-add: path to a photo")
    parser.add_argument("--key", default="", help="check: key from the checklist")
    parser.add_argument("--pass", dest="pass_check", action="store_true", help="check: this check passed")
    parser.add_argument("--fail", dest="fail_check", action="store_true", help="check: this check FAILED")
    parser.add_argument("--owner-confirmed", dest="owner_confirmed", action="store_true", help="verify: owner confirms the checklist is true")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def _fail(message: str, as_json: bool, *, refused: bool = False) -> None:
    if as_json:
        _print_json({"ok": False, "error": message, "refused": refused})
    else:
        print(("Refused: " if refused else "Roof inspector could not finish: ") + message)


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    inspector = RoofInspector(workspace)
    try:
        if action == "start":
            name = str(getattr(args, "name", "") or "").strip() or value
            result = inspector.start(
                name,
                areas=getattr(args, "areas", "") or None,
                weather=getattr(args, "weather", "dry"),
                access=getattr(args, "access", "ground"),
                note=getattr(args, "note", ""),
            )
            if as_json:
                _print_json(result)
            else:
                print(inspector.format_inspection(result["inspection"]))
                for warning in result["inspection"].get("warnings") or []:
                    print("STOP: " + str(warning.get("stop_and_get_help", "")))
                print(LIMITS)
            return 0
        if action == "observe":
            ident = str(getattr(args, "inspection", "") or "").strip() or value
            observation = str(getattr(args, "observation", "") or "").strip()
            if not observation and getattr(args, "inspection", ""):
                observation = value
            if not ident or not observation:
                _fail("Use: offgrid roof observe --inspection ID --area roof --observation TEXT", as_json)
                return 2
            area = str(getattr(args, "area", "") or "").strip()
            if not area:
                _fail("Add --area with a roof area, for example roof, attic or ceiling.", as_json)
                return 2
            result = inspector.observe(
                ident,
                area,
                observation,
                severity=getattr(args, "severity", "notice"),
                active_leak=bool(getattr(args, "active_leak", False)),
                near_electrical=bool(getattr(args, "near_electrical", False)),
            )
            if as_json:
                _print_json(result)
            else:
                print(result["message"])
                for step in result.get("next_steps") or []:
                    print("- " + step)
                if result.get("alerts"):
                    for alert in result["alerts"]:
                        print("Why: " + str(alert["safety"]["why"]))
                        print("Stop: " + str(alert["safety"]["stop_and_get_help"]))
            return 1 if result.get("alerts") else 0
        if action == "photo-add":
            ident = str(getattr(args, "inspection", "") or "").strip() or value
            result = inspector.photo_add(
                ident,
                getattr(args, "photo", ""),
                area=getattr(args, "area", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                _print_json(result)
            else:
                photo = result["photo"]
                print(f"Photo saved and hashed: {photo['path']}")
                print(PHOTO_NOTE)
            return 0
        if action == "check":
            ident = str(getattr(args, "inspection", "") or "").strip() or value
            pass_check = bool(getattr(args, "pass_check", False))
            fail_check = bool(getattr(args, "fail_check", False))
            if pass_check == fail_check:
                _fail("Use exactly one of --pass or --fail for a check.", as_json)
                return 2
            result = inspector.check(
                ident,
                getattr(args, "key", ""),
                passed=pass_check,
                note=getattr(args, "note", ""),
            )
            if as_json:
                _print_json(result)
            else:
                state = "passed" if pass_check else "FAILED"
                print(f"Check {result['check']['key']} {state}. Status: {result['status']}")
            return 0
        if action == "verify":
            ident = str(getattr(args, "inspection", "") or "").strip() or value
            result = inspector.verify(
                ident, owner_confirmed=bool(getattr(args, "owner_confirmed", False))
            )
            if as_json:
                _print_json(result)
            else:
                print(result["message"])
                print(f"Status: {result['status']}")
            return 0 if result.get("verified") else 1
        if action == "show":
            ident = str(getattr(args, "inspection", "") or "").strip() or value
            inspection = inspector.show(ident)
            if as_json:
                _print_json({"ok": True, "inspection": inspection, **inspection})
            else:
                print(inspector.format_inspection(inspection))
            return 0
        if action == "list":
            rows = inspector.list_inspections()
            if as_json:
                _print_json({"ok": True, "inspections": rows})
            elif not rows:
                print("No roof inspections are saved yet.")
            else:
                for row in rows:
                    print(
                        f"{row['id']}  {row['created_at']}  {row['name']}  "
                        f"{row['status']}" + ("  STOP AND GET HELP" if row.get("urgent") else "")
                    )
            return 0
        if action == "status":
            data = inspector.status()
            if as_json:
                _print_json(data)
            else:
                print(inspector.format_status(data))
            return 0
        if action == "safety":
            result = inspector.safety(
                weather=getattr(args, "weather", ""),
                access=getattr(args, "access", ""),
            )
            if as_json:
                _print_json({"ok": True, **result})
            else:
                print("Hazard: " + str(result["hazard"]))
                print("Why: " + str(result["why"]))
                print("Recognize: " + str(result["recognize"]))
                print("Safe procedure: " + str(result["safe_procedure"]))
                print("Stop and get help: " + str(result["stop_and_get_help"]))
                for source in result["sources"]:
                    print(f"Source: {source['publisher']}, {source['title']} ({source['url']})")
            return 0
        if action == "sources":
            rows = inspector.sources()
            if as_json:
                _print_json({"ok": True, "sources": rows})
            else:
                for source in rows:
                    print(f"- {source['publisher']}, {source['title']} ({source['url']})")
            return 0
        _fail("unknown action", as_json)
        return 2
    except RoofError as exc:
        _fail(str(exc), as_json, refused=isinstance(exc, RoofRefused))
        return 1 if isinstance(exc, RoofRefused) else 2
    except (OSError, ValueError) as exc:
        _fail(str(exc), as_json)
        return 2


__all__ = [
    "ACCESSES",
    "AREAS",
    "CHECK_LABELS",
    "LIMITS",
    "PHOTO_NOTE",
    "REQUIRED_CHECKS",
    "RoofError",
    "RoofInspector",
    "RoofRefused",
    "SCHEMA_VERSION",
    "VERIFICATION_NOTE",
    "WEATHERS",
    "add_arguments",
    "handle_cli",
]
