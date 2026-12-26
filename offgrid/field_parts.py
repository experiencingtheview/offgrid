"""Scavenger's parts library: a local catalog of salvaged parts.

Everything lives inside ``.offgrid/field/parts`` in the workspace:
``catalog.json`` holds the entries and ``photos/`` holds local copies of the
photos you chose to attach.

The library is local-first.  It has no account, no network send and no prices.
A share file is written only when you ask for an export by naming an output
file.  Hazard flags are conservative: a known hazard keyword adds a complete
plain-language flag (what it is, how to spot it, protective gear, safe
handling, cleaning, testing, storage, a do-not-use line, proper disposal, and
verified sources).  An entry that matches no rule still gets a full caution
flag instead of a silent green light.  Disposal and recycling steps tell the
reader to check local rules; OffGrid never invents a local rule.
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

from .field_hazard_rules import HAZARD_RULES, rule_sources, validate_rules
from .field_recycling import (
    HAZARD_SCHEMA_VERSION,
    RULESET_ID,
    SOURCES,
    recycling_guidance,
    source_records,
)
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
# hazard assessment
# --------------------------------------------------------------------------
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


def _ppe_list(text: str) -> List[str]:
    parts = [part.strip() for part in str(text or "").split(";") if part.strip()]
    return parts or [str(text or "").strip()]


def _flag_from_rule(rule: Mapping[str, Any]) -> Dict[str, Any]:
    sources = rule_sources(dict(rule))
    first = sources[0] if sources else {}
    return {
        "id": str(rule.get("id") or ""),
        "level": "hazard",
        "label": str(rule.get("label") or ""),
        "why": str(rule.get("why") or ""),
        "recognize": str(rule.get("recognize") or ""),
        "handling": str(rule.get("handling") or ""),
        "cleaning": str(rule.get("cleaning") or ""),
        "testing": str(rule.get("testing") or ""),
        "storage": str(rule.get("storage") or ""),
        "ppe": _ppe_list(str(rule.get("ppe") or "")),
        "do_not_use": str(rule.get("do_not_use") or ""),
        "disposal": str(rule.get("disposal") or ""),
        "recycling": str(rule.get("recycling") or ""),
        "source": (
            f"{first.get('publisher')}, {first.get('title')} ({first.get('url')})"
            if first
            else ""
        ),
        "source_url": str(first.get("url") or ""),
        "sources": sources,
    }


def _generic_flag(
    ident: str,
    level: str,
    label: str,
    why: str,
    recognize: str,
    handling: str,
    cleaning: str,
    testing: str,
    storage: str,
    ppe: Sequence[str],
    do_not_use: str,
    disposal: str,
    recycling: str,
    source_ids: Sequence[str],
) -> Dict[str, Any]:
    sources = source_records(source_ids)
    first = sources[0] if sources else {}
    return {
        "id": ident,
        "level": level,
        "label": label,
        "why": why,
        "recognize": recognize,
        "handling": handling,
        "cleaning": cleaning,
        "testing": testing,
        "storage": storage,
        "ppe": list(ppe),
        "do_not_use": do_not_use,
        "disposal": disposal,
        "recycling": recycling,
        "source": (
            f"{first.get('publisher')}, {first.get('title')} ({first.get('url')})"
            if first
            else ""
        ),
        "source_url": str(first.get("url") or ""),
        "sources": sources,
    }


def _detect_hazards(text: str) -> List[Dict[str, Any]]:
    lower = str(text or "").casefold()
    found: List[Dict[str, Any]] = []
    seen = set()
    for rule in HAZARD_RULES:
        excluded = any(dep in seen for dep in rule.get("exclude", ()))
        if excluded:
            continue
        if re.search(str(rule["pattern"]), lower, re.IGNORECASE):
            seen.add(str(rule["id"]))
            found.append(_flag_from_rule(rule))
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


def _sources_for_flags(flags: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    seen: List[str] = []
    out: List[Dict[str, Any]] = []
    for flag in flags:
        for source in flag.get("sources") or []:
            if not isinstance(source, Mapping):
                continue
            ident = str(source.get("id") or "")
            if ident and ident not in seen:
                seen.append(ident)
                out.append(dict(source))
    return out


def assess_hazards(
    entry: Mapping[str, Any], user_hazards: Sequence[str] = ()
) -> Tuple[bool, List[Dict[str, Any]], str]:
    """Return ``(hazardous, flags, caution)`` with complete flag fields."""
    flags: List[Dict[str, Any]] = _detect_hazards(_hazard_text(entry))
    auto_matched = bool(flags)
    for raw in _as_list(user_hazards):
        text = _clean(raw, 200)
        if not text:
            continue
        flags.append(
            _generic_flag(
                "user-flag",
                "hazard",
                "You flagged this: " + text,
                "You marked this item as hazardous, so treat it as dangerous until you check it.",
                "You noticed something that worried you: " + text + ". Trust that sign.",
                "Keep it sealed, dry and out of reach of children and pets. Do not open, cut or mix it.",
                "Wipe only the outside with a damp cloth and wash your hands; do not wash it down a drain.",
                "Do not smell, taste, light or mix it to test it.",
                "Store sealed, upright and away from heat, food and water.",
                ("Gloves and eye protection if you must move it."),
                "Do not use it, drink from it, eat from it or give it to anyone until a qualified person says it is safe.",
                "Take it to a household hazardous waste site or ask your local waste authority. Check your local rules.",
                "Keep it sealed and separate from other recyclables until you know what it is.",
                ("epa-hhw",),
            )
        )
    hazardous = any(flag["level"] == "hazard" for flag in flags)
    caution = ""
    if not auto_matched:
        caution = CAUTION_TEXT
        flags.append(
            _generic_flag(
                "not-assessed",
                "caution",
                CAUTION_TEXT,
                "OffGrid found no known hazard keyword in this entry. That is not a safety test.",
                "Look for damage, leaks, missing labels, heat marks, unusual smells, exposed wires and sharp edges.",
                CAUTION_HANDLING,
                "Wipe it with a damp cloth before use and wash your hands after handling.",
                "Do not test it by smelling, tasting, lighting or poking it. Ask a qualified person if you cannot tell what it is or what it was used for.",
                "Store it dry and out of reach of children and pets.",
                ("Gloves; eye protection if it is dusty or sharp."),
                "Do not use it for drinking water, food or fire until you know what it is and that it is safe.",
                "If you cannot identify it or what it held, disposal through household hazardous waste is the safe answer. Check your local rules.",
                "Sort it by material only after you know what it is; keep it out of food and water containers.",
                ("epa-hhw",),
            )
        )
    return hazardous, flags, caution


def _enrich_entry(item: Mapping[str, Any]) -> Dict[str, Any]:
    """Return an entry with complete hazard flags, guidance and provenance."""
    entry = dict(item)
    flags = [flag for flag in entry.get("hazards") or [] if isinstance(flag, Mapping)]
    needs_refresh = (
        entry.get("hazard_schema") != HAZARD_SCHEMA_VERSION
        or any(not flag.get("recognize") or not flag.get("disposal") for flag in flags)
    )
    if needs_refresh:
        user_notes = []
        for flag in flags:
            label = str(flag.get("label") or "")
            if flag.get("level") == "hazard" and label.startswith("You flagged this: "):
                user_notes.append(label[len("You flagged this: ") :])
        hazardous, fresh, caution = assess_hazards(entry, user_notes)
        entry["hazards"] = fresh
        entry["hazardous"] = hazardous
        entry["caution"] = caution
    flags = [flag for flag in entry.get("hazards") or [] if isinstance(flag, Mapping)]
    if not isinstance(entry.get("recycling"), Mapping) or not entry.get("recycling"):
        hazard_ids = [str(flag.get("id")) for flag in flags if flag.get("level") == "hazard"]
        entry["recycling"] = recycling_guidance(hazard_ids, item=str(entry.get("name") or ""))
    entry["hazard_schema"] = HAZARD_SCHEMA_VERSION
    entry["hazard_sources"] = _sources_for_flags(flags)
    entry["ruleset"] = RULESET_ID
    return entry


# --------------------------------------------------------------------------
# parts library
# --------------------------------------------------------------------------
class PartsLibrary:
    """Local catalog of salvaged parts with photos and hazard flags."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root).expanduser()
        self.dir = self.root / STATE_DIRECTORY
        self.path = self.dir / CATALOG_FILENAME
        self.photos_dir = self.dir / PHOTOS_DIRNAME

    def _load(self) -> List[Dict[str, Any]]:
        raw = read_private_json(self.root, self.path)
        if not isinstance(raw, Mapping):
            return []
        if raw.get("version") != SCHEMA_VERSION:
            return []
        parts = raw.get("parts")
        if not isinstance(parts, list):
            return []
        return [_enrich_entry(item) for item in parts if isinstance(item, Mapping)]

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
        user_hazards = [
            _clean(item, 200) for item in _as_list(payload.get("hazards")) if _clean(item, 200)
        ]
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
        hazard_ids = [flag["id"] for flag in flags if flag["level"] == "hazard"]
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
            "hazard_schema": HAZARD_SCHEMA_VERSION,
            "hazard_sources": _sources_for_flags(flags),
            "ruleset": RULESET_ID,
            "recycling": recycling_guidance(hazard_ids, item=name),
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
        return _enrich_entry(entry)

    def list(
        self, *, hazardous: Optional[bool] = None, category: str = ""
    ) -> List[Dict[str, Any]]:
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

    def recycling(self, ident: str = "") -> Dict[str, Any]:
        """Recycling and disposal guidance for one part, or in general."""
        if str(ident or "").strip():
            return dict(self.show(ident)["recycling"])
        return recycling_guidance([], item="")

    def search(self, text: str) -> List[Dict[str, Any]]:
        query = _clean(text, 120)
        if not query:
            return []
        terms = [
            term for term in re.findall(r"[a-z0-9]+", query.casefold()) if len(term) >= 2
        ]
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
    def _share_payload(
        self, entries: List[Dict[str, Any]], with_photos: bool
    ) -> Dict[str, Any]:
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
            "hazard_schema": HAZARD_SCHEMA_VERSION,
            "hazard_ruleset": RULESET_ID,
            "hazard_sources": _sources_for_flags(
                [flag for entry in entries for flag in entry.get("hazards") or []]
            ),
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

    def export_entry(
        self, ident: str, out_path: Any, *, with_photos: bool = False
    ) -> Dict[str, Any]:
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
                # Re-check hazards locally; imported labels are kept as user notes.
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
                "not imported and hazards were checked again on this machine. "
                "Nothing was sent anywhere."
            ),
        }


# --------------------------------------------------------------------------
# plain-language output
# --------------------------------------------------------------------------
def _hazard_lines(entry: Mapping[str, Any]) -> List[str]:
    lines: List[str] = []
    for flag in entry.get("hazards") or []:
        if not isinstance(flag, Mapping):
            continue
        head = "HAZARDOUS" if flag.get("level") == "hazard" else "CAUTION"
        lines.append(f"{head}: {flag.get('label')}")
        if flag.get("why"):
            lines.append(f"  What it is: {flag.get('why')}")
        if flag.get("recognize"):
            lines.append(f"  How to spot it: {flag.get('recognize')}")
        ppe = flag.get("ppe")
        if isinstance(ppe, (list, tuple)):
            ppe = "; ".join(str(item) for item in ppe if str(item).strip())
        if ppe:
            lines.append(f"  Protect yourself: {ppe}")
        if flag.get("handling"):
            lines.append(f"  What to do: {flag.get('handling')}")
        if flag.get("cleaning"):
            lines.append(f"  Cleaning: {flag.get('cleaning')}")
        if flag.get("testing"):
            lines.append(f"  Testing: {flag.get('testing')}")
        if flag.get("storage"):
            lines.append(f"  Storage: {flag.get('storage')}")
        if flag.get("do_not_use"):
            lines.append(f"  Do not use: {flag.get('do_not_use')}")
        if flag.get("disposal"):
            lines.append(f"  Dispose properly: {flag.get('disposal')}")
        if flag.get("recycling"):
            lines.append(f"  Recycling: {flag.get('recycling')}")
        sources = flag.get("sources") or []
        if sources:
            for source in sources:
                if isinstance(source, Mapping):
                    lines.append(
                        f"  Source: {source.get('publisher')}, {source.get('title')} "
                        f"({source.get('url')})"
                    )
        elif flag.get("source"):
            lines.append(f"  Source: {flag.get('source')}")
    return lines


def _recycling_lines(guidance: Mapping[str, Any]) -> List[str]:
    lines: List[str] = []
    local = guidance.get("local_rules")
    if isinstance(local, Mapping) and local.get("note"):
        lines.append(f"  Local rules: {local['note']}")
        for question in local.get("questions") or []:
            lines.append(f"    Ask: {question}")
    sorting = list(guidance.get("sorting") or [])
    if sorting:
        lines.append("  Sorting:")
        for item in sorting:
            lines.append(f"    - {item}")
    decon = list(guidance.get("decontamination") or [])
    if decon:
        lines.append("  Decontamination:")
        for item in decon:
            lines.append(f"    - {item}")
    when = list(guidance.get("disposal_is_correct") or [])
    if when:
        lines.append("  When disposal is the correct answer:")
        for item in when:
            lines.append(f"    - {item}")
    sources = list(guidance.get("sources") or [])
    if sources:
        lines.append("  Recycling sources:")
        for source in sources:
            if isinstance(source, Mapping):
                lines.append(
                    f"    - {source.get('publisher')}, {source.get('title')} "
                    f"({source.get('url')})"
                )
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
    guidance = entry.get("recycling")
    if isinstance(guidance, Mapping) and guidance:
        lines.append("  Recycling and disposal:")
        lines.extend(_recycling_lines(guidance))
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
            "recycling",
        ],
        help="add, list, show, search, remove, export, export-all, import or recycling",
    )
    parser.add_argument(
        "target",
        nargs="?",
        default="",
        help="name for add, id for show/remove/export/recycling, text for search, file for import",
    )
    parser.add_argument("--category", default="", help="part category")
    parser.add_argument(
        "--condition", default="", help="condition, for example 'works' or 'cracked case'"
    )
    parser.add_argument(
        "--spec", action="append", default=[], help="spec as key=value (repeatable)"
    )
    parser.add_argument("--use", action="append", default=[], help="possible use (repeatable)")
    parser.add_argument("--source", default="", help="where you found it")
    parser.add_argument("--notes", default="", help="short private note")
    parser.add_argument(
        "--photo", action="append", default=[], help="local photo path (repeatable)"
    )
    parser.add_argument(
        "--hazard", action="append", default=[], help="hazard note you want shown (repeatable)"
    )
    parser.add_argument("--hazardous", action="store_true", help="list: show only flagged parts")
    parser.add_argument("--out", default="", help="export file to write")
    parser.add_argument(
        "--with-photos", dest="with_photos", action="store_true", help="include photos in the export"
    )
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
                print(
                    json.dumps(
                        {"ok": True, "parts": entries, "count": len(entries)},
                        indent=2,
                        sort_keys=True,
                    )
                )
                return 0
            if not entries:
                print(
                    'No saved parts match. Add one with: offgrid parts add "Old microwave" --photo photo.jpg'
                )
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
                print(
                    json.dumps(
                        {"ok": True, "parts": entries, "count": len(entries)},
                        indent=2,
                        sort_keys=True,
                    )
                )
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
                print(
                    "Ask again with --yes to remove this catalog entry. Photo files are kept."
                )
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
        if action == "recycling":
            guidance = library.recycling(target)
            if getattr(args, "json", False):
                print(json.dumps(guidance, indent=2, sort_keys=True))
            else:
                lines = _recycling_lines(guidance)
                print("Recycling and disposal guidance:")
                print("\n".join(lines).lstrip() if lines else "No guidance available.")
            return 0
    except PartsError as exc:
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2, sort_keys=True))
        else:
            print(f"Could not finish that parts request: {exc}")
        return 1
    print(
        "Unknown parts action. Use: add, list, show, search, remove, export, export-all, import, recycling"
    )
    return 2
