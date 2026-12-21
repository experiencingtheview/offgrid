"""Scavenger's parts library: a local catalog of salvaged parts.

Everything lives inside ``.offgrid/field/parts`` in the workspace:

* ``catalog.json`` holds the entries;
* ``photos/`` holds local copies of the photos you chose to attach.

The library is local-first.  It has no account, no network send and no
prices.  A share file is written only when you ask for an export by naming an
output file.  Hazard flags are conservative: a known hazard keyword adds a
plain warning with basic handling, and an entry that matches no rule still
shows a caution instead of a silent green light.  Nothing here is a substitute
for a qualified person or the product manual.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file
from .private_state import read_private_json, safe_state_path, write_private_json

STATE_DIRECTORY = ".offgrid/field/parts"
CATALOG_FILENAME = "catalog.json"
PHOTOS_DIRNAME = "photos"
SCHEMA_VERSION = 1
SHARE_FORMAT = "offgrid-part-share"
SHARE_VERSION = 1

MAX_PARTS = 500
MAX_NAME = 120
MAX_CATEGORY = 60
MAX_CONDITION = 80
MAX_SOURCE = 200
MAX_NOTES = 1000
MAX_SPECS = 30
MAX_SPEC_KEY = 40
MAX_SPEC_VALUE = 200
MAX_USES = 20
MAX_USE = 160
MAX_USER_HAZARDS = 10
MAX_PHOTOS = 8
MAX_PHOTO_BYTES = 5 * 1024 * 1024
MAX_EXPORT_PHOTO_BYTES = 20 * 1024 * 1024
ALLOWED_PHOTO_TYPES = (".jpg", ".jpeg", ".png", ".gif", ".webp")
CAUTION_TEXT = "Not assessed. Check it over before you trust it."
CAUTION_HANDLING = (
    "Look for damage, leaks, missing labels, heat marks and sharp edges before "
    "you reuse it."
)


class PartsError(ValueError):
    """A plain-language problem with a parts library request."""


# --------------------------------------------------------------------------
# hazard rules
# --------------------------------------------------------------------------
# Each rule is applied to the entry's own words (name, category, condition,
# source, notes, uses and spec text).  The handling lines are basic care only:
# they tell the reader to stop, not how to open or repair a dangerous item.
HAZARD_RULES: Tuple[Dict[str, str], ...] = (
    {
        "id": "lithium-battery",
        "pattern": r"\blithium\b|\bli[-\s]?ion\b|\bli[-\s]?po\b|\bbattery\s+(?:pack|cell|module)s?\b|\bpower\s?bank\b",
        "label": "Lithium battery: fire risk if damaged",
        "why": "A damaged, hot, wet or swollen lithium battery can catch fire and is hard to put out.",
        "handling": (
            "Do not puncture, crush, bend, short or open it. Keep it away from "
            "heat. If it is swollen, hot, smoking or damaged, move away and call "
            "for help; do not carry it in a vehicle."
        ),
        "source": "Fire services and makers' guides on lithium battery safety.",
    },
    {
        "id": "battery",
        "pattern": r"\bbatter(?:y|ies)\b|\blead[-\s]?acid\b|\bcar\s+battery\b",
        "exclude": ("lithium-battery",),
        "label": "Battery or battery pack: chemical and fire hazard",
        "why": "Batteries can leak acid, short out or make explosive gas.",
        "handling": (
            "Do not short the terminals or puncture the case. Keep sparks and "
            "flames away. Wash your hands after touching it and keep it out of "
            "reach of children."
        ),
        "source": "Battery maker safety sheets and local hazardous waste guides.",
    },
    {
        "id": "capacitor",
        "pattern": r"\bcapacitor\b|\bmicrowave\b|\binverter\b|\bups\b|\bpower\s+supply\b|\bballast\b|\bamplifier\b|\bflash\s+unit\b|\bstarter\b",
        "label": "Capacitor or mains appliance: stored electric charge",
        "why": "Large capacitors can hold a dangerous charge after the power is off.",
        "handling": (
            "Do not open the case or touch the inside. Only a qualified person "
            "should discharge or remove capacitors and power supplies."
        ),
        "source": "Electrical safety guidance on stored energy and lockout.",
    },
    {
        "id": "crt",
        "pattern": r"\bcrt\b|\bcathode\s+ray\b|\btv\s+tube\b|\btelevision\b|\bold\s+monitor\b",
        "label": "CRT tube or old monitor: implosion and shock risk",
        "why": "The glass tube is under vacuum and can implode and cut; it also holds a charge.",
        "handling": (
            "Do not bump, cut or remove the tube. Keep the case closed and take "
            "it to an e-waste or repair professional."
        ),
        "source": "E-waste handling guidance for CRT displays.",
    },
    {
        "id": "fuel-gas",
        "pattern": r"\bpropane\b|\bbutane\b|\blpg\b|\bgas\s+(?:tank|canister|cylinder|line|valve|bottle)\b|\bfuel\s+(?:tank|line|pump|can|bottle)\b|\bgasoline\b|\bpetrol\b|\bkerosene\b|\bdiesel\b|\bgas\s+can\b|\bbong\s+barrel\b",
        "label": "Fuel or gas container or line: fire and explosion risk",
        "why": "Leftover fuel or gas can ignite or explode, even in a container that looks empty.",
        "handling": (
            "Do not open, cut, heat or puncture it. Keep it away from flames and "
            "sparks. If you smell gas, leave the area and call for help. A tank "
            "or line needs a qualified fuel or gas technician."
        ),
        "source": "CDC and CPSC generator and fuel safety alerts.",
    },
    {
        "id": "compressed-gas",
        "pattern": r"\bcompressed\s+(?:gas|air)\b|\bair\s+(?:tank|cylinder)\b|\bco2\b|\boxygen\s+(?:tank|cylinder)\b|\bnitrous\b|\bcylinder\b",
        "label": "Compressed gas cylinder: sudden release and projectile risk",
        "why": "A dented or heated cylinder can release gas hard enough to injure or become a projectile.",
        "handling": "Do not drop, dent, heat or remove the valve. Let a gas supplier handle it.",
        "source": "Compressed gas cylinder handling guidance.",
    },
    {
        "id": "asbestos",
        "pattern": r"\basbestos\b|\binsulation\b|\bpopcorn\s+ceiling\b|\bpipe\s+wrap\b|\bfloor\s+tile\b|\bfloor\s+vinyl\b|\broofing\b|\bsiding\b",
        "label": "Old insulation or building material: possible asbestos",
        "why": "Old insulation, pipe wrap, floor tile and roofing can contain asbestos fibers that harm the lungs.",
        "handling": (
            "Do not break, sand, cut, sweep or vacuum it dry. Keep it damp and "
            "sealed. Assume old material can contain asbestos until it is tested."
        ),
        "source": "Public health guidance on asbestos in older buildings.",
    },
    {
        "id": "lead-paint",
        "pattern": r"\blead\s+paint\b|\blead\b|\bold\s+paint\b|\bwindow\s+sash\b|\bdoor\s+trim\b",
        "label": "Old paint or coated surface: possible lead",
        "why": "Old paint on windows, doors and trim can contain lead, which harms the brain and nerves.",
        "handling": (
            "Do not sand, scrape or burn it. Wash your hands after touching it, "
            "keep children away and test the paint before disturbing it."
        ),
        "source": "Public health guidance on lead paint in older homes.",
    },
    {
        "id": "mercury",
        "pattern": r"\bmercury\b|\bthermometer\b|\bfluorescent\b|\bcompact\s+fluorescent\b|\bold\s+thermostat\b",
        "label": "Mercury: toxic liquid metal",
        "why": "Mercury from thermometers, switches, thermostats and some bulbs is toxic and gives off vapor.",
        "handling": (
            "Do not break it or touch the beads. If it breaks, do not vacuum it; "
            "ventilate the room and follow local hazardous waste advice."
        ),
        "source": "Hazardous waste guidance for mercury products.",
    },
    {
        "id": "smoke-detector",
        "pattern": r"\bsmoke\s+(?:detector|alarm)\b|\bionization\b|\bamericium\b",
        "label": "Smoke detector: some contain a radioactive source",
        "why": "Some ionization smoke detectors contain a tiny radioactive source that is safe in the housing only.",
        "handling": (
            "Do not take it apart or burn it. Return it to the maker or a "
            "hazardous waste site."
        ),
        "source": "Local hazardous waste guidance for smoke detectors.",
    },
    {
        "id": "sharps",
        "pattern": r"\bsharps?\b|\bbroken\s+glass\b|\bglass\s+shards?\b|\bneedles?\b|\bsyringe\b|\brazor\b|\bblade\b",
        "label": "Sharps or broken glass: cut risk",
        "why": "Broken glass, blades and needles can cut or carry contamination.",
        "handling": (
            "Wear cut-resistant gloves and eye protection. Put sharp pieces in a "
            "rigid, labeled container. Do not press on broken glass or blades."
        ),
        "source": "Basic workshop and sharps handling guidance.",
    },
    {
        "id": "mold-contamination",
        "pattern": r"\bmold\b|\bmould\b|\bsewage\b|\bblack\s+water\b|\bgrey\s+water\b|\bcontaminated\b",
        "label": "Mold or contaminated material: breathing and skin risk",
        "why": "Mold, sewage and flood water can make people sick when breathed or touched.",
        "handling": (
            "Do not breathe dust or touch it with bare skin. Wear gloves, eye "
            "protection and a suitable mask. A large area needs a professional."
        ),
        "source": "Public health and flood cleanup guidance.",
    },
    {
        "id": "mains-voltage",
        "pattern": r"\bmains\b|\bhigh[-\s]?voltage\b|\b120\s?v\b|\b230\s?v\b|\b240\s?v\b|\bbreaker\s+panel\b|\bservice\s+panel\b|\bhouse\s+wiring\b|\bdistribution\s+board\b",
        "label": "Mains-voltage part: electric shock risk",
        "why": "Mains voltage can kill. Parts can stay live after the switch is off.",
        "handling": (
            "Treat it as live. Unplug it or switch off at the breaker and test for "
            "power before touching it. Do not open a service panel."
        ),
        "source": "OSHA electrical safety guidance.",
    },
    {
        "id": "unknown-chemical",
        "pattern": r"\bunlabeled\b|\bunknown\s+(?:liquid|chemical|substance|jug|bottle|can|powder)\b|\bchemical\b|\bjug\b|\bcanister\b|\bsolvent\b|\bpaint\s+thinner\b|\bpesticide\b|\bantifreeze\b|\bacid\b|\bdrain\s+cleaner\b",
        "label": "Unknown or unlabeled liquid or chemical",
        "why": "An unlabeled or unknown substance can be toxic, burn skin, give off fumes or react with other products.",
        "handling": (
            "Do not open, sniff, taste or mix it. Keep it sealed, upright and "
            "away from children and pets. Take it to a hazardous waste site; if "
            "it leaks, call local hazmat or your waste authority."
        ),
        "source": "Household hazardous waste guidance.",
    },
)


def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text[:limit]


def _as_list(value: Any) -> List[Any]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    if isinstance(value, str):
        return [value] if value.strip() else []
    return [value]


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _safe_photo_name(value: str) -> str:
    text = re.sub(r"[^A-Za-z0-9_.-]+", "-", Path(value).stem).strip("-.") or "photo"
    return text[:60]


def _detect_hazards(text: str) -> List[Dict[str, str]]:
    lower = text.casefold()
    found: List[Dict[str, str]] = []
    seen = set()
    for rule in HAZARD_RULES:
        excluded = any(dep in seen for dep in rule.get("exclude", ()))
        if excluded:
            continue
        if re.search(rule["pattern"], lower, re.IGNORECASE):
            seen.add(rule["id"])
            found.append(
                {
                    "id": rule["id"],
                    "level": "hazard",
                    "label": rule["label"],
                    "why": rule["why"],
                    "handling": rule["handling"],
                    "source": rule["source"],
                }
            )
    return found


def _hazard_text(entry: Mapping[str, Any]) -> str:
    bits: List[str] = [
        str(entry.get("name") or ""),
        str(entry.get("category") or ""),
        str(entry.get("condition") or ""),
        str(entry.get("source") or ""),
        str(entry.get("notes") or ""),
    ]
    bits.extend(str(item) for item in entry.get("uses") or [])
    specs = entry.get("specs") or {}
    if isinstance(specs, Mapping):
        for key, value in specs.items():
            bits.append(f"{key} {value}")
    return " | ".join(bits)


def assess_hazards(entry: Mapping[str, Any], user_hazards: Sequence[str] = ()) -> Tuple[bool, List[Dict[str, Any]], str]:
    """Return ``(hazardous, flags, caution)`` for an entry."""
    flags: List[Dict[str, Any]] = _detect_hazards(_hazard_text(entry))
    auto_matched = bool(flags)
    for raw in _as_list(user_hazards):
        text = _clean(raw, 200)
        if not text:
            continue
        flags.append(
            {
                "id": "user-flag",
                "level": "hazard",
                "label": "You flagged this: " + text,
                "why": "You marked this item as hazardous.",
                "handling": "Treat it as hazardous until you check it.",
                "source": "Your own note.",
            }
        )
    hazardous = any(flag["level"] == "hazard" for flag in flags)
    caution = ""
    if not auto_matched:
        caution = CAUTION_TEXT
        flags.append(
            {
                "id": "not-assessed",
                "level": "caution",
                "label": CAUTION_TEXT,
                "why": "OffGrid found no known hazard keyword in this entry.",
                "handling": CAUTION_HANDLING,
                "source": "",
            }
        )
    return hazardous, flags, caution


class PartsLibrary:
    """Local catalog of salvaged parts with photos and hazard flags."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root).expanduser()
        self.dir = self.root / STATE_DIRECTORY
        self.path = self.dir / CATALOG_FILENAME
        self.photos_dir = self.dir / PHOTOS_DIRNAME

    # -- storage ----------------------------------------------------------
    def _load(self) -> List[Dict[str, Any]]:
        raw = read_private_json(self.root, self.path)
        if not isinstance(raw, Mapping):
            return []
        if raw.get("version") != SCHEMA_VERSION:
            return []
        parts = raw.get("parts")
        if not isinstance(parts, list):
            return []
        return [dict(item) for item in parts if isinstance(item, Mapping)]

    def _save(self, parts: List[Dict[str, Any]]) -> None:
        if not safe_state_path(self.root, self.path):
            raise PartsError("the parts catalog path is not safe to write")
        write_private_json(
            self.root,
            self.path,
            {"version": SCHEMA_VERSION, "parts": parts[:MAX_PARTS]},
            error_cls=PartsError,
            invalid_message="the parts catalog path is not safe to write",
            failure_prefix="the parts catalog could not be saved",
        )

    def _find(self, ident: Any) -> Tuple[List[Dict[str, Any]], int]:
        clean = _clean(ident, 80)
        if not clean:
            raise PartsError("choose a part by its id from the list")
        parts = self._load()
        for index, item in enumerate(parts):
            if str(item.get("id") or "").casefold() == clean.casefold():
                return parts, index
        raise PartsError(f"no saved part has the id {clean}")

    # -- photos -----------------------------------------------------------
    def _validate_photos(self, photos: Iterable[Any]) -> List[Path]:
        checked: List[Path] = []
        for raw in _as_list(photos):
            text = str(raw or "").strip()
            if not text:
                continue
            source = Path(text).expanduser()
            if is_link_like(source):
                raise PartsError(f"photo must not be a symbolic link: {source}")
            if not source.is_file():
                raise PartsError(f"photo was not found: {source}")
            suffix = source.suffix.lower()
            if suffix not in ALLOWED_PHOTO_TYPES:
                raise PartsError(
                    "photo must be a JPG, PNG, GIF or WEBP file: " + source.name
                )
            size = source.stat().st_size
            if size <= 0:
                raise PartsError(f"photo is empty: {source.name}")
            if size > MAX_PHOTO_BYTES:
                raise PartsError(
                    f"photo is larger than {MAX_PHOTO_BYTES // (1024 * 1024)} MB: {source.name}"
                )
            checked.append(source)
        if len(checked) > MAX_PHOTOS:
            raise PartsError(f"a part can keep at most {MAX_PHOTOS} photos")
        return checked

    def _store_photo(self, entry_id: str, index: int, source: Path) -> Dict[str, Any]:
        ensure_private_dir(self.photos_dir)
        suffix = source.suffix.lower()
        name = f"{entry_id}-{index}-{_safe_photo_name(source.name)}{suffix}"
        target = self.photos_dir / name
        descriptor, temporary = tempfile.mkstemp(
            prefix=".part-photo-", suffix=suffix, dir=str(self.photos_dir)
        )
        os.close(descriptor)
        try:
            shutil.copyfile(source, temporary)
            harden_file(Path(temporary))
            os.replace(temporary, target)
        finally:
            try:
                os.unlink(temporary)
            except OSError:
                pass
        harden_file(target)
        data = target.read_bytes()
        return {
            "file": name,
            "original": source.name[:120],
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }

    # -- public API -------------------------------------------------------
    def add(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        if not isinstance(payload, Mapping):
            raise PartsError("part details must be a mapping")
        # Prices and checkout are out of scope.  Unknown money fields are ignored.
        name = _clean(payload.get("name"), MAX_NAME)
        if not name:
            raise PartsError("a part name is required")
        category = _clean(payload.get("category"), MAX_CATEGORY)
        condition = _clean(payload.get("condition"), MAX_CONDITION)
        source = _clean(payload.get("source"), MAX_SOURCE)
        notes = _clean(payload.get("notes"), MAX_NOTES)
        uses_raw = _as_list(payload.get("uses"))
        if len(uses_raw) > MAX_USES:
            raise PartsError(f"a part can list at most {MAX_USES} possible uses")
        uses = []
        for item in uses_raw:
            text = _clean(item, MAX_USE)
            if text and text not in uses:
                uses.append(text)
        specs_raw = payload.get("specs") or {}
        specs: Dict[str, str] = {}
        if isinstance(specs_raw, Mapping):
            pairs = list(specs_raw.items())
        else:
            pairs = []
            for item in _as_list(specs_raw):
                text = str(item or "")
                if "=" not in text:
                    raise PartsError("each spec must look like key=value")
                pairs.append(tuple(text.split("=", 1)))
        if len(pairs) > MAX_SPECS:
            raise PartsError(f"a part can list at most {MAX_SPECS} specs")
        for key, value in pairs:
            clean_key = _clean(key, MAX_SPEC_KEY)
            clean_value = _clean(value, MAX_SPEC_VALUE)
            if clean_key.lower() in ("price", "cost", "value", "money", "checkout"):
                continue
            if clean_key:
                specs[clean_key] = clean_value
        photo_paths = self._validate_photos(payload.get("photos"))
        user_hazards = [_clean(item, 200) for item in _as_list(payload.get("hazards")) if _clean(item, 200)]
        if len(user_hazards) > MAX_USER_HAZARDS:
            raise PartsError(f"a part can list at most {MAX_USER_HAZARDS} hazard notes")
        now = _now_iso()
        parts = self._load()
        if len(parts) >= MAX_PARTS:
            raise PartsError(f"the parts catalog is full (maximum {MAX_PARTS})")
        taken = {str(item.get("id") or "") for item in parts}
        slug = re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-")[:36] or "part"
        ident = slug
        while ident in taken or not ident:
            ident = f"{slug}-{uuid.uuid4().hex[:6]}"
        draft = {
            "name": name,
            "category": category,
            "condition": condition,
            "source": source,
            "notes": notes,
            "uses": uses,
            "specs": specs,
        }
        hazardous, flags, caution = assess_hazards(draft, user_hazards)
        stored: List[Dict[str, Any]] = []
        try:
            for index, photo in enumerate(photo_paths, start=1):
                stored.append(self._store_photo(ident, index, photo))
        except OSError as exc:
            raise PartsError(f"the photo could not be copied: {exc}") from None
        entry: Dict[str, Any] = {
            "id": ident,
            "name": name,
            "category": category,
            "condition": condition,
            "specs": specs,
            "uses": uses,
            "source": source,
            "notes": notes,
            "photos": stored,
            "hazards": flags,
            "hazardous": hazardous,
            "caution": caution,
            "created": now,
            "updated": now,
        }
        parts.append(entry)
        try:
            self._save(parts)
        except Exception:
            for item in stored:
                try:
                    (self.photos_dir / item["file"]).unlink()
                except OSError:
                    pass
            raise
        return dict(entry)

    def list(self, *, hazardous: Optional[bool] = None, category: str = "") -> List[Dict[str, Any]]:
        wanted_category = _clean(category, MAX_CATEGORY).casefold()
        out: List[Dict[str, Any]] = []
        for item in self._load():
            if hazardous is not None and bool(item.get("hazardous")) != bool(hazardous):
                continue
            if wanted_category and str(item.get("category") or "").casefold() != wanted_category:
                continue
            out.append(dict(item))
        return out

    def show(self, ident: str) -> Dict[str, Any]:
        parts, index = self._find(ident)
        return dict(parts[index])

    get = show

    def search(self, text: str) -> List[Dict[str, Any]]:
        query = _clean(text, 120)
        if not query:
            return []
        terms = [term for term in re.findall(r"[a-z0-9]+", query.casefold()) if len(term) >= 2]
        if not terms:
            return []
        scored: List[Tuple[int, str, Dict[str, Any]]] = []
        for item in self._load():
            haystack = _hazard_text(item).casefold()
            hits = sum(1 for term in terms if term in haystack)
            if hits == len(terms):
                scored.append((hits, str(item.get("name") or "").casefold(), dict(item)))
        scored.sort(key=lambda row: (-row[0], row[1]))
        return [row[2] for row in scored]

    def remove(self, ident: str) -> Dict[str, Any]:
        parts, index = self._find(ident)
        entry = parts.pop(index)
        self._save(parts)
        kept = [item.get("file") for item in entry.get("photos") or []]
        return {
            "removed": True,
            "entry": entry,
            "photos_kept": kept,
            "message": (
                "Removed the catalog entry. Photo files were left in the parts "
                "folder so nothing of yours is deleted. Nothing was sent anywhere."
            ),
        }

    # -- explicit share ---------------------------------------------------
    def _share_payload(self, entries: List[Dict[str, Any]], with_photos: bool) -> Dict[str, Any]:
        photos: List[Dict[str, Any]] = []
        total = 0
        if with_photos:
            for entry in entries:
                for photo in entry.get("photos") or []:
                    name = str(photo.get("file") or "")
                    path = self.photos_dir / name
                    if not name or is_link_like(path) or not path.is_file():
                        continue
                    data = path.read_bytes()
                    total += len(data)
                    if total > MAX_EXPORT_PHOTO_BYTES:
                        raise PartsError(
                            "the photos are too large for one share file; export without photos"
                        )
                    photos.append(
                        {
                            "entry_id": entry.get("id"),
                            "file": name,
                            "sha256": hashlib.sha256(data).hexdigest(),
                            "content_base64": base64.b64encode(data).decode("ascii"),
                        }
                    )
        return {
            "format": SHARE_FORMAT,
            "version": SHARE_VERSION,
            "exported_at": _now_iso(),
            "origin": "Exported from OffGrid. Review the safety flags before reuse.",
            "entries": entries,
            "photos": photos,
        }

    def _write_share(self, out_path: Any, payload: Mapping[str, Any]) -> Path:
        target = Path(str(out_path or "")).expanduser()
        if not str(out_path or "").strip():
            raise PartsError("name an output file with --out")
        if is_link_like(target):
            raise PartsError("the export file must not be a symbolic link")
        if target.exists() and target.is_dir():
            raise PartsError("the export path is a folder; choose a file name")
        if not target.parent.is_dir():
            raise PartsError(f"the export folder was not found: {target.parent}")
        text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
        descriptor, temporary = tempfile.mkstemp(
            prefix=".parts-share-", suffix=".json", dir=str(target.parent)
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
        finally:
            try:
                os.unlink(temporary)
            except OSError:
                pass
        return target

    def export_entry(self, ident: str, out_path: Any, *, with_photos: bool = False) -> Dict[str, Any]:
        entry = self.show(ident)
        payload = self._share_payload([entry], bool(with_photos))
        target = self._write_share(out_path, payload)
        return {
            "ok": True,
            "path": str(target),
            "entries": 1,
            "photos": len(payload["photos"]),
            "with_photos": bool(with_photos),
            "message": f"Exported to {target}. Nothing was sent anywhere.",
        }

    def export_all(self, out_path: Any, *, with_photos: bool = False) -> Dict[str, Any]:
        entries = self.list()
        payload = self._share_payload(entries, bool(with_photos))
        target = self._write_share(out_path, payload)
        return {
            "ok": True,
            "path": str(target),
            "entries": len(entries),
            "photos": len(payload["photos"]),
            "with_photos": bool(with_photos),
            "message": f"Exported to {target}. Nothing was sent anywhere.",
        }

    def import_share(self, share_path: Any) -> Dict[str, Any]:
        """Add a copy of entries from a share file the user chose."""
        source = Path(str(share_path or "")).expanduser()
        if is_link_like(source) or not source.is_file():
            raise PartsError(f"share file was not found: {source}")
        if source.stat().st_size > 64 * 1024 * 1024:
            raise PartsError("the share file is too large")
        try:
            raw = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError) as exc:
            raise PartsError(f"the share file could not be read: {exc}") from None
        if not isinstance(raw, Mapping) or raw.get("format") != SHARE_FORMAT:
            raise PartsError("that file is not an OffGrid parts share file")
        if raw.get("version") != SHARE_VERSION:
            raise PartsError("that share file uses a version OffGrid does not know")
        entries = raw.get("entries")
        if not isinstance(entries, list) or not entries:
            raise PartsError("the share file has no parts in it")
        if len(entries) > MAX_PARTS:
            raise PartsError("the share file has too many parts")
        imported: List[Dict[str, Any]] = []
        for item in entries:
            if not isinstance(item, Mapping):
                raise PartsError("the share file has a malformed part")
            payload = {
                "name": item.get("name"),
                "category": item.get("category"),
                "condition": item.get("condition"),
                "specs": item.get("specs") if isinstance(item.get("specs"), Mapping) else {},
                "uses": item.get("uses") if isinstance(item.get("uses"), list) else [],
                "source": item.get("source"),
                "notes": item.get("notes"),
                "hazards": [
                    str(flag.get("label") or "")
                    for flag in item.get("hazards") or []
                    if isinstance(flag, Mapping) and flag.get("level") == "hazard"
                ],
            }
            entry = self.add(payload)
            imported.append(entry)
        return {
            "ok": True,
            "imported": len(imported),
            "entries": imported,
            "message": (
                f"Imported {len(imported)} part(s) from {source.name}. Photos were "
                "not imported. Nothing was sent anywhere."
            ),
        }


# --------------------------------------------------------------------------
# command line
# --------------------------------------------------------------------------
def _hazard_lines(entry: Mapping[str, Any]) -> List[str]:
    lines: List[str] = []
    for flag in entry.get("hazards") or []:
        if not isinstance(flag, Mapping):
            continue
        if flag.get("level") == "hazard":
            lines.append(f"HAZARDOUS: {flag.get('label')}")
            if flag.get("why"):
                lines.append(f"  Why: {flag.get('why')}")
            if flag.get("handling"):
                lines.append(f"  What to do: {flag.get('handling')}")
        else:
            lines.append(f"CAUTION: {flag.get('label')}")
            if flag.get("handling"):
                lines.append(f"  What to do: {flag.get('handling')}")
    return lines


def format_entry(entry: Mapping[str, Any]) -> str:
    lines = _hazard_lines(entry)
    lines.append(f"{entry.get('id')}: {entry.get('name')}")
    if entry.get("category"):
        lines.append(f"  Category: {entry.get('category')}")
    if entry.get("condition"):
        lines.append(f"  Condition: {entry.get('condition')}")
    if entry.get("source"):
        lines.append(f"  Found at: {entry.get('source')}")
    specs = entry.get("specs") or {}
    if specs:
        lines.append("  Specs: " + ", ".join(f"{k}={v}" for k, v in specs.items()))
    uses = entry.get("uses") or []
    if uses:
        lines.append("  Possible uses: " + "; ".join(str(item) for item in uses))
    photos = entry.get("photos") or []
    if photos:
        lines.append("  Photos: " + ", ".join(str(item.get("file")) for item in photos))
    if entry.get("notes"):
        lines.append(f"  Notes: {entry.get('notes')}")
    return "\n".join(lines)


def add_arguments(parser: Any) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="list",
        choices=[
            "add",
            "list",
            "show",
            "search",
            "remove",
            "export",
            "export-all",
            "import",
        ],
        help="add, list, show, search, remove, export, export-all or import",
    )
    parser.add_argument(
        "target",
        nargs="?",
        default="",
        help="name for add, id for show/remove/export, text for search, file for import",
    )
    parser.add_argument("--category", default="", help="part category")
    parser.add_argument("--condition", default="", help="condition, for example 'works' or 'cracked case'")
    parser.add_argument("--spec", action="append", default=[], help="spec as key=value (repeatable)")
    parser.add_argument("--use", action="append", default=[], help="possible use (repeatable)")
    parser.add_argument("--source", default="", help="where you found it")
    parser.add_argument("--notes", default="", help="short private note")
    parser.add_argument("--photo", action="append", default=[], help="local photo path (repeatable)")
    parser.add_argument("--hazard", action="append", default=[], help="hazard note you want shown (repeatable)")
    parser.add_argument("--hazardous", action="store_true", help="list: show only flagged parts")
    parser.add_argument("--out", default="", help="export file to write")
    parser.add_argument("--with-photos", dest="with_photos", action="store_true", help="include photos in the export")
    parser.add_argument("--yes", action="store_true", help="remove: confirm without a prompt")
    parser.add_argument("--json", action="store_true", help="machine-readable output")


def handle_cli(args: Any) -> int:
    root = Path(getattr(args, "workspace", "") or ".").expanduser()
    action = getattr(args, "action", "list") or "list"
    target = getattr(args, "target", "") or ""
    library = PartsLibrary(root)
    try:
        if action == "add":
            entry = library.add(
                {
                    "name": target,
                    "category": getattr(args, "category", ""),
                    "condition": getattr(args, "condition", ""),
                    "specs": list(getattr(args, "spec", []) or []),
                    "uses": list(getattr(args, "use", []) or []),
                    "source": getattr(args, "source", ""),
                    "notes": getattr(args, "notes", ""),
                    "photos": list(getattr(args, "photo", []) or []),
                    "hazards": list(getattr(args, "hazard", []) or []),
                }
            )
            if getattr(args, "json", False):
                print(json.dumps(entry, indent=2, sort_keys=True))
            else:
                print("Saved part.")
                print(format_entry(entry))
            return 0
        if action == "list":
            entries = library.list(
                hazardous=True if getattr(args, "hazardous", False) else None,
                category=getattr(args, "category", ""),
            )
            if getattr(args, "json", False):
                print(json.dumps({"ok": True, "parts": entries, "count": len(entries)}, indent=2, sort_keys=True))
                return 0
            if not entries:
                print("No saved parts match. Add one with: offgrid parts add \"Old microwave\" --photo photo.jpg")
                return 0
            for entry in entries:
                print(format_entry(entry))
                print("")
            return 0
        if action == "show":
            entry = library.show(target)
            if getattr(args, "json", False):
                print(json.dumps(entry, indent=2, sort_keys=True))
            else:
                print(format_entry(entry))
            return 0
        if action == "search":
            entries = library.search(target)
            if getattr(args, "json", False):
                print(json.dumps({"ok": True, "parts": entries, "count": len(entries)}, indent=2, sort_keys=True))
                return 0
            if not entries:
                print("No saved parts match that search.")
                return 0
            for entry in entries:
                print(format_entry(entry))
                print("")
            return 0
        if action == "remove":
            if not getattr(args, "yes", False):
                print("Ask again with --yes to remove this catalog entry. Photo files are kept.")
                return 2
            result = library.remove(target)
            if getattr(args, "json", False):
                print(json.dumps(result, indent=2, sort_keys=True))
            else:
                print(result["message"])
            return 0
        if action == "export":
            result = library.export_entry(
                target,
                getattr(args, "out", ""),
                with_photos=bool(getattr(args, "with_photos", False)),
            )
            if getattr(args, "json", False):
                print(json.dumps(result, indent=2, sort_keys=True))
            else:
                print(result["message"])
            return 0
        if action == "export-all":
            result = library.export_all(
                getattr(args, "out", ""),
                with_photos=bool(getattr(args, "with_photos", False)),
            )
            if getattr(args, "json", False):
                print(json.dumps(result, indent=2, sort_keys=True))
            else:
                print(result["message"])
            return 0
        if action == "import":
            result = library.import_share(target)
            if getattr(args, "json", False):
                print(json.dumps(result, indent=2, sort_keys=True))
            else:
                for entry in result["entries"]:
                    print(format_entry(entry))
                    print("")
                print(result["message"])
            return 0
    except PartsError as exc:
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2, sort_keys=True))
        else:
            print(f"Could not finish that parts request: {exc}")
        return 1
    print("Unknown parts action. Use: add, list, show, search, remove, export, export-all, import")
    return 2
