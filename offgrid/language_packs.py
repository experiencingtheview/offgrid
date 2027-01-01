"""Optional language packs for the Language lab.

Spanish stays the built-in 33-phrase course in :mod:`offgrid.phrasebook`.  Every
other language is a separate optional pack: a JSON data file plus registration.
A valid pack file in an available-packs folder shows up in the setup page and
the Language lab pack manager; installing it copies only that data file into
``<workspace>/.offgrid/language-packs/<code>.json``.  No per-language code is
needed.

Removing a pack deletes only its installed data file.  Learner progress stays
in ``<workspace>/.offgrid/command-center/learning.json`` keyed per language, so
installing the pack again restores where the learner left off.

Pack format ``offgrid.language-pack/1`` has three depth tiers so later content
does not need a format change:

* Tier 1 (``tiers["1"]["phrases"]``): survival phrases (emergency, medical,
  travel, safety).
* Tier 2 (``tiers["2"]``): everyday ``vocabulary`` and
  ``sentence_building`` material.
* Tier 3 (``tiers["3"]``): ``grammar`` notes and ``conversation`` practice.

Tier 1 is shipped for all 16 languages.  Tiers 2 and 3 keep an explicit empty
schema with an honest note; no unverified content is added.  Everything is
local data; no model, network, account or browser storage is used.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import phrasebook

PACK_FORMAT = "offgrid.language-pack/1"
PACK_VERSION = 1
PACK_DIR_NAME = "language-packs"
CORE_LANGUAGE = "es"
TIER_UNSHIPPED_NOTE = "Only Tier 1 is shipped."
# Tiers the Language lab can run as drills today.  Tier 2 and Tier 3 pack
# sections are accepted by the format, but they are not advertised as
# available until their drills exist.
RUNNABLE_TIERS: Tuple[int, ...] = (1,)

TIER_INFO: Tuple[Dict[str, Any], ...] = (
    {
        "id": 1,
        "title": "Survival phrases",
        "summary": "Emergency, medical, travel and safety phrases.",
    },
    {
        "id": 2,
        "title": "Everyday vocabulary and sentence building",
        "summary": "Daily words and practice building sentences.",
    },
    {
        "id": 3,
        "title": "Grammar and conversation practice",
        "summary": "Grammar notes and guided conversation practice.",
    },
)

_CODE_RE = re.compile(r"^[a-z]{2,12}$")
_PHRASE_IDS = frozenset(str(item["id"]) for item in phrasebook.PHRASES)
_TOP_KEYS = frozenset(
    {
        "format",
        "pack_version",
        "code",
        "order",
        "name",
        "native_name",
        "direction",
        "content_status",
        "review_note",
        "tiers",
    }
)
_INSTALL_LOCK = threading.Lock()


class PackError(ValueError):
    """A language pack file or pack operation is not valid."""


# -- validation ------------------------------------------------------------
def _clean_text(value: Any, field: str, limit: int, required: bool = True) -> str:
    if value is None and not required:
        return ""
    if not isinstance(value, str):
        raise PackError("%s must be text" % field)
    text = value.strip()
    if required and not text:
        raise PackError("%s is required" % field)
    if len(text) > limit:
        raise PackError("%s is too long" % field)
    if any(ord(ch) < 32 and ch not in "\n\t" for ch in text):
        raise PackError("%s has control characters" % field)
    return text


def _check_fields(raw: Mapping[str, Any], allowed: Sequence[str], field: str) -> None:
    unknown = sorted(str(key) for key in raw if key not in allowed)
    if unknown:
        raise PackError("unknown %s field: %s" % (field, ", ".join(unknown)))


def _item_list(value: Any, field: str, limit: int = 500) -> List[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise PackError("%s must be a list" % field)
    if len(value) > limit:
        raise PackError("%s has too many items" % field)
    return value


def _parse_tier1(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise PackError("tier 1 must be an object")
    _check_fields(raw, ("title", "phrases"), "tier 1")
    title = _clean_text(raw.get("title") or TIER_INFO[0]["title"], "tier 1 title", 120)
    raw_phrases = raw.get("phrases")
    if not isinstance(raw_phrases, Mapping) or not raw_phrases:
        raise PackError("tier 1 phrases must be a non-empty object")
    if len(raw_phrases) > len(_PHRASE_IDS):
        raise PackError("tier 1 has too many phrases")
    phrases: Dict[str, Dict[str, str]] = {}
    for key, entry in raw_phrases.items():
        phrase_id = str(key)
        if phrase_id not in _PHRASE_IDS:
            raise PackError("unknown tier 1 phrase id: %s" % phrase_id)
        if not isinstance(entry, Mapping):
            raise PackError("tier 1 phrase %s must be an object" % phrase_id)
        _check_fields(entry, ("text", "say", "note"), "tier 1 phrase %s" % phrase_id)
        text = _clean_text(entry.get("text"), "tier 1 phrase text", 300)
        if len(text.encode("utf-8")) > 200:
            raise PackError("tier 1 phrase %s is longer than one mesh text" % phrase_id)
        if "<" in text or ">" in text:
            raise PackError("tier 1 phrase %s must be plain text" % phrase_id)
        say = _clean_text(entry.get("say"), "tier 1 phrase say", 300)
        note = _clean_text(entry.get("note"), "tier 1 phrase note", 600, required=False)
        phrases[phrase_id] = {"text": text, "say": say, "note": note}
    return {"title": title, "phrases": phrases}


def _parse_tier2(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise PackError("tier 2 must be an object")
    _check_fields(raw, ("title", "vocabulary", "sentence_building", "note"), "tier 2")
    title = _clean_text(raw.get("title") or TIER_INFO[1]["title"], "tier 2 title", 120)
    note = _clean_text(raw.get("note"), "tier 2 note", 600, required=False)
    vocabulary: List[Dict[str, str]] = []
    for entry in _item_list(raw.get("vocabulary"), "tier 2 vocabulary"):
        if not isinstance(entry, Mapping):
            raise PackError("tier 2 vocabulary items must be objects")
        _check_fields(entry, ("term", "translation", "say", "note"), "tier 2 vocabulary")
        vocabulary.append(
            {
                "term": _clean_text(entry.get("term"), "vocabulary term", 120),
                "translation": _clean_text(
                    entry.get("translation"), "vocabulary translation", 200
                ),
                "say": _clean_text(entry.get("say"), "vocabulary say", 200, required=False),
                "note": _clean_text(entry.get("note"), "vocabulary note", 600, required=False),
            }
        )
    sentences: List[Dict[str, Any]] = []
    for entry in _item_list(
        raw.get("sentence_building"), "tier 2 sentence_building"
    ):
        if not isinstance(entry, Mapping):
            raise PackError("tier 2 sentence_building items must be objects")
        _check_fields(
            entry,
            ("prompt", "target", "pieces", "answer", "say", "note"),
            "tier 2 sentence_building",
        )
        target = _clean_text(entry.get("target"), "sentence target", 300)
        raw_pieces = _item_list(entry.get("pieces"), "sentence pieces", 16)
        if not raw_pieces:
            raise PackError("sentence_building pieces must not be empty")
        pieces = [
            _clean_text(piece, "sentence piece", 80) for piece in raw_pieces
        ]
        sentences.append(
            {
                "prompt": _clean_text(entry.get("prompt"), "sentence prompt", 300),
                "target": target,
                "pieces": pieces,
                "answer": _clean_text(
                    entry.get("answer") or target, "sentence answer", 300
                ),
                "say": _clean_text(entry.get("say"), "sentence say", 300, required=False),
                "note": _clean_text(entry.get("note"), "sentence note", 600, required=False),
            }
        )
    return {
        "title": title,
        "vocabulary": vocabulary,
        "sentence_building": sentences,
        "note": note,
    }


def _parse_tier3(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise PackError("tier 3 must be an object")
    _check_fields(raw, ("title", "grammar", "conversation", "note"), "tier 3")
    title = _clean_text(raw.get("title") or TIER_INFO[2]["title"], "tier 3 title", 120)
    note = _clean_text(raw.get("note"), "tier 3 note", 600, required=False)
    grammar: List[Dict[str, Any]] = []
    for entry in _item_list(raw.get("grammar"), "tier 3 grammar"):
        if not isinstance(entry, Mapping):
            raise PackError("tier 3 grammar items must be objects")
        _check_fields(
            entry, ("title", "explanation", "examples", "note"), "tier 3 grammar"
        )
        examples: List[Dict[str, str]] = []
        for example in _item_list(entry.get("examples"), "grammar examples", 20):
            if not isinstance(example, Mapping):
                raise PackError("grammar examples must be objects")
            _check_fields(example, ("target", "en", "say"), "grammar example")
            examples.append(
                {
                    "target": _clean_text(example.get("target"), "example target", 300),
                    "en": _clean_text(example.get("en"), "example en", 300),
                    "say": _clean_text(
                        example.get("say"), "example say", 300, required=False
                    ),
                }
            )
        grammar.append(
            {
                "title": _clean_text(entry.get("title"), "grammar title", 160),
                "explanation": _clean_text(
                    entry.get("explanation"), "grammar explanation", 2000
                ),
                "examples": examples,
                "note": _clean_text(entry.get("note"), "grammar note", 600, required=False),
            }
        )
    conversation: List[Dict[str, Any]] = []
    for entry in _item_list(raw.get("conversation"), "tier 3 conversation"):
        if not isinstance(entry, Mapping):
            raise PackError("tier 3 conversation items must be objects")
        _check_fields(entry, ("title", "turns", "note"), "tier 3 conversation")
        turns: List[Dict[str, str]] = []
        for turn in _item_list(entry.get("turns"), "conversation turns", 40):
            if not isinstance(turn, Mapping):
                raise PackError("conversation turns must be objects")
            _check_fields(turn, ("role", "target", "en", "say"), "conversation turn")
            turns.append(
                {
                    "role": _clean_text(turn.get("role"), "turn role", 40),
                    "target": _clean_text(turn.get("target"), "turn target", 300),
                    "en": _clean_text(turn.get("en"), "turn en", 300),
                    "say": _clean_text(turn.get("say"), "turn say", 300, required=False),
                }
            )
        conversation.append(
            {
                "title": _clean_text(entry.get("title"), "conversation title", 160),
                "turns": turns,
                "note": _clean_text(
                    entry.get("note"), "conversation note", 600, required=False
                ),
            }
        )
    return {
        "title": title,
        "grammar": grammar,
        "conversation": conversation,
        "note": note,
    }


def parse_pack(raw: Any) -> Dict[str, Any]:
    """Validate one pack object and return a clean copy."""
    if not isinstance(raw, Mapping):
        raise PackError("pack must be a JSON object")
    _check_fields(raw, tuple(sorted(_TOP_KEYS)), "pack")
    if raw.get("format") != PACK_FORMAT:
        raise PackError("pack format must be %s" % PACK_FORMAT)
    version = raw.get("pack_version")
    if isinstance(version, bool) or version != PACK_VERSION:
        raise PackError("pack_version must be %d" % PACK_VERSION)
    code = str(raw.get("code") or "").strip().lower()
    if not _CODE_RE.match(code):
        raise PackError("pack code must be 2 to 12 lowercase letters")
    if code == CORE_LANGUAGE:
        raise PackError("Spanish is the built-in core course, not a pack")
    order = raw.get("order")
    if isinstance(order, bool) or not isinstance(order, int) or not 1 <= order <= 999:
        raise PackError("order must be a whole number between 1 and 999")
    name = _clean_text(raw.get("name"), "name", 80)
    native = _clean_text(raw.get("native_name"), "native_name", 80)
    direction = str(raw.get("direction") or "ltr").strip().lower()
    if direction not in ("ltr", "rtl"):
        raise PackError("direction must be ltr or rtl")
    status = _clean_text(raw.get("content_status"), "content_status", 80)
    review_note = _clean_text(raw.get("review_note"), "review_note", 600)
    raw_tiers = raw.get("tiers")
    if not isinstance(raw_tiers, Mapping):
        raise PackError("tiers must be an object")
    unknown_tiers = sorted(
        str(key) for key in raw_tiers if str(key) not in ("1", "2", "3")
    )
    if unknown_tiers:
        raise PackError("unknown tier: " + ", ".join(unknown_tiers))
    if "1" not in raw_tiers:
        raise PackError("tier 1 is required")
    tier2 = (
        _parse_tier2(raw_tiers.get("2"))
        if "2" in raw_tiers
        else {
            "title": TIER_INFO[1]["title"],
            "vocabulary": [],
            "sentence_building": [],
            "note": TIER_UNSHIPPED_NOTE,
        }
    )
    tier3 = (
        _parse_tier3(raw_tiers.get("3"))
        if "3" in raw_tiers
        else {
            "title": TIER_INFO[2]["title"],
            "grammar": [],
            "conversation": [],
            "note": TIER_UNSHIPPED_NOTE,
        }
    )
    return {
        "format": PACK_FORMAT,
        "pack_version": PACK_VERSION,
        "code": code,
        "order": order,
        "name": name,
        "native_name": native,
        "direction": direction,
        "content_status": status,
        "review_note": review_note,
        "tiers": {"1": _parse_tier1(raw_tiers.get("1")), "2": tier2, "3": tier3},
    }


def tier_content_ids(pack: Mapping[str, Any]) -> List[int]:
    """Return tier ids that have material in the pack file."""
    tiers = pack.get("tiers") if isinstance(pack.get("tiers"), Mapping) else {}
    content: List[int] = []
    if (tiers.get("1") or {}).get("phrases"):
        content.append(1)
    tier2 = tiers.get("2") if isinstance(tiers.get("2"), Mapping) else {}
    if tier2.get("vocabulary") or tier2.get("sentence_building"):
        content.append(2)
    tier3 = tiers.get("3") if isinstance(tiers.get("3"), Mapping) else {}
    if tier3.get("grammar") or tier3.get("conversation"):
        content.append(3)
    return content


def tier_status_for(
    runnable_ids: Sequence[int],
    content_ids: Optional[Sequence[int]] = None,
    notes: Optional[Mapping[int, str]] = None,
) -> List[Dict[str, Any]]:
    """Return all three tiers with runnable and content flags."""
    runnable = {int(item) for item in runnable_ids}
    content = (
        set(runnable)
        if content_ids is None
        else {int(item) for item in content_ids}
    )
    out: List[Dict[str, Any]] = []
    for spec in TIER_INFO:
        tier_id = int(spec["id"])
        item: Dict[str, Any] = {
            "id": tier_id,
            "title": spec["title"],
            "summary": spec["summary"],
            "available": tier_id in content and tier_id in runnable,
            "content_present": tier_id in content,
            "drills": tier_id in runnable,
        }
        if not item["available"]:
            if tier_id in content and tier_id not in runnable:
                item["note"] = (
                    "Content is present, but Tier %d practice is not implemented yet."
                    % tier_id
                )
            else:
                item["note"] = str(
                    (notes or {}).get(tier_id) or TIER_UNSHIPPED_NOTE
                )
        out.append(item)
    return out


def tiers_available(pack: Mapping[str, Any]) -> List[int]:
    """Tiers the Language lab can run now (never more than Tier 1 yet)."""
    return [
        tier_id
        for tier_id in tier_content_ids(pack)
        if tier_id in set(RUNNABLE_TIERS)
    ]


def tier_status(pack: Mapping[str, Any]) -> List[Dict[str, Any]]:
    tiers = pack.get("tiers") if isinstance(pack.get("tiers"), Mapping) else {}
    notes = {
        int(spec["id"]): str((tiers.get(str(spec["id"])) or {}).get("note") or "")
        for spec in TIER_INFO
    }
    return tier_status_for(
        RUNNABLE_TIERS, content_ids=tier_content_ids(pack), notes=notes
    )


# -- plain-language size ---------------------------------------------------
def plain_size(size_bytes: Any) -> str:
    """Return a short plain-language size for a pack file."""
    try:
        size = max(0, int(size_bytes))
    except (TypeError, ValueError):
        size = 0
    if size < 1024:
        return "%d bytes" % size if size != 1 else "1 byte"
    if size < 1024 * 1024:
        return "about %d KB" % max(1, round(size / 1024.0))
    return "about %.1f MB" % (size / (1024.0 * 1024.0))


# -- locations -------------------------------------------------------------
def installed_dir(workspace_root: Any) -> Path:
    if workspace_root is None:
        raise PackError("workspace root is required for installed language packs")
    return Path(workspace_root).expanduser() / ".offgrid" / PACK_DIR_NAME


def available_dirs(extra_dirs: Optional[Sequence[Any]] = None) -> List[Path]:
    """Return existing folders that hold available optional pack files."""
    candidates: List[Path] = []
    for item in extra_dirs or ():
        candidates.append(Path(item))
    env = os.environ.get("OFFGRID_LANGUAGE_PACKS_DIR", "")
    for part in env.split(os.pathsep):
        if part.strip():
            candidates.append(Path(part))
    try:
        from ._bundle import assets_root

        assets = assets_root()
        if assets is not None:
            candidates.append(Path(assets) / PACK_DIR_NAME)
    except Exception:
        pass
    candidates.append(Path(__file__).resolve().parent.parent / PACK_DIR_NAME)
    if sys.argv and sys.argv[0]:
        try:
            candidates.append(Path(sys.argv[0]).resolve().parent / PACK_DIR_NAME)
        except OSError:
            pass
    try:
        candidates.append(Path.cwd() / PACK_DIR_NAME)
    except OSError:
        pass
    found: List[Path] = []
    seen = set()
    for candidate in candidates:
        try:
            key = str(candidate.resolve())
        except OSError:
            key = str(candidate)
        if key in seen:
            continue
        seen.add(key)
        try:
            if candidate.is_dir():
                found.append(candidate)
        except OSError:
            continue
    return found


def _read_valid_pack(path: Path) -> Tuple[Optional[Dict[str, Any]], int]:
    try:
        data = path.read_bytes()
        raw = json.loads(data.decode("utf-8"))
        pack = parse_pack(raw)
    except (OSError, ValueError, PackError):
        return None, 0
    return pack, len(data)


def discover(extra_dirs: Optional[Sequence[Any]] = None) -> Dict[str, Dict[str, Any]]:
    """Find valid pack files in the available folders (first folder wins)."""
    found: Dict[str, Dict[str, Any]] = {}
    for directory in available_dirs(extra_dirs):
        try:
            paths = sorted(directory.glob("*.json"))
        except OSError:
            continue
        for path in paths:
            pack, size_bytes = _read_valid_pack(path)
            if pack is None or pack["code"] in found:
                continue
            found[pack["code"]] = {
                "pack": pack,
                "size_bytes": size_bytes,
                "source": path,
            }
    return {
        code: found[code]
        for code in sorted(found, key=lambda item: (found[item]["pack"]["order"], item))
    }


def available_codes(extra_dirs: Optional[Sequence[Any]] = None) -> Tuple[str, ...]:
    return tuple(discover(extra_dirs).keys())


# -- installed state -------------------------------------------------------
def installed_packs(workspace_root: Any) -> Dict[str, Dict[str, Any]]:
    """Return validated packs installed in one workspace (corrupt files skipped)."""
    if workspace_root is None:
        return {}
    directory = installed_dir(workspace_root)
    found: Dict[str, Dict[str, Any]] = {}
    try:
        paths = sorted(directory.glob("*.json"))
    except OSError:
        return {}
    for path in paths:
        stem = path.stem.lower()
        pack, _size = _read_valid_pack(path)
        if pack is None or pack["code"] != stem:
            continue
        found[stem] = pack
    return {
        code: found[code]
        for code in sorted(found, key=lambda item: (found[item]["order"], item))
    }


def installed_codes(workspace_root: Any) -> Tuple[str, ...]:
    return tuple(installed_packs(workspace_root).keys())


def installed_fingerprint(workspace_root: Any) -> Tuple[Any, ...]:
    """Return a content-based fingerprint of the installed pack files."""
    if workspace_root is None:
        return ()
    directory = installed_dir(workspace_root)
    try:
        paths = sorted(directory.glob("*.json"))
    except OSError:
        return ()
    parts: List[Tuple[str, int, str]] = []
    for path in paths:
        try:
            data = path.read_bytes()
        except OSError:
            return ()
        parts.append((path.name, len(data), hashlib.sha256(data).hexdigest()))
    return tuple(parts)


def known_codes(
    workspace_root: Any = None, extra_dirs: Optional[Sequence[Any]] = None
) -> Tuple[str, ...]:
    """Pack codes that should keep saved progress even while not installed."""
    codes = set(available_codes(extra_dirs))
    if workspace_root is not None:
        codes.update(installed_codes(workspace_root))
    return tuple(sorted(codes))


# -- install / removal -----------------------------------------------------
def _normalize_code(code: Any) -> str:
    if not isinstance(code, str):
        raise PackError("pack code must be text")
    return code.strip().lower()


def _write_installed(source: Path, destination: Path) -> None:
    data = Path(source).read_bytes()
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        if destination.is_file() and destination.read_bytes() == data:
            return
    except OSError:
        pass
    try:
        fd, temp_name = tempfile.mkstemp(
            prefix="." + destination.name + ".", suffix=".tmp", dir=str(destination.parent)
        )
    except OSError as exc:
        raise PackError("could not store language pack: %s" % exc) from None
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
        os.replace(temp_name, destination)
    except OSError as exc:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise PackError("could not store language pack: %s" % exc) from None


def normalize_selection(codes: Any) -> List[str]:
    """Validate a list of selected optional pack codes."""
    if not isinstance(codes, (list, tuple)):
        raise PackError("selected must be a list of pack codes")
    if len(codes) > 64:
        raise PackError("too many language packs")
    wanted: List[str] = []
    for item in codes:
        if not isinstance(item, str):
            raise PackError("pack codes must be text")
        key = item.strip().lower()
        if not key:
            continue
        if key == CORE_LANGUAGE:
            raise PackError(
                "Spanish is the built-in core course; it is always included"
            )
        if key not in wanted:
            wanted.append(key)
    return wanted


def parse_selection(payload: Any) -> List[str]:
    """Validate one ``{"selected": [codes]}`` request body."""
    if not isinstance(payload, Mapping):
        raise PackError("request body must be a JSON object")
    unknown = sorted(
        str(key) for key in payload if str(key) not in ("selected",)
    )
    if unknown:
        raise PackError("unknown language pack field: " + ", ".join(unknown))
    if "selected" not in payload:
        raise PackError("selected is required")
    return normalize_selection(payload.get("selected"))


def apply_selection(
    workspace_root: Any,
    codes: Any,
    extra_dirs: Optional[Sequence[Any]] = None,
) -> Dict[str, Any]:
    """Make the installed optional packs match *codes* (Spanish is always in)."""
    wanted = normalize_selection(codes)
    with _INSTALL_LOCK:
        available = discover(extra_dirs)
        unknown = [code for code in wanted if code not in available]
        if unknown:
            raise PackError("unknown language pack: " + ", ".join(unknown))
        directory = installed_dir(workspace_root)
        # Write wanted packs first.  If a write fails, no existing pack is
        # removed yet, so a failed change never loses working packs.
        for code in wanted:
            _write_installed(available[code]["source"], directory / (code + ".json"))
        if directory.is_dir():
            try:
                existing = sorted(directory.glob("*.json"))
            except OSError:
                existing = []
            for path in existing:
                stem = path.stem.lower()
                if stem != CORE_LANGUAGE and stem not in wanted:
                    try:
                        path.unlink()
                    except OSError as exc:
                        raise PackError(
                            "could not remove language pack: %s" % exc
                        ) from None
            for leftover in directory.glob("*.tmp"):
                try:
                    leftover.unlink()
                except OSError:
                    pass
    return describe(workspace_root, extra_dirs)


# -- UI / API payload ------------------------------------------------------
def _core_payload() -> Dict[str, Any]:
    return {
        "code": CORE_LANGUAGE,
        "name": "Spanish",
        "native_name": "Español",
        "direction": "ltr",
        "size_text": "included",
        "size_bytes": 0,
        "installed": True,
        "core": True,
        "phrase_count": len(phrasebook.PHRASES),
        "tiers": tier_status_for([1]),
        "tiers_available": [1],
        "content_status": "phrasebook-reviewed",
        "review_note": "Human-written OffGrid phrasebook, reviewed 2026-12-30.",
    }


def _pack_payload(
    code: str, pack: Mapping[str, Any], size_bytes: int, installed: bool
) -> Dict[str, Any]:
    statuses = tier_status(pack)
    return {
        "code": code,
        "name": pack["name"],
        "native_name": pack["native_name"],
        "direction": pack["direction"],
        "size_bytes": int(size_bytes),
        "size_text": plain_size(size_bytes),
        "installed": bool(installed),
        "core": False,
        "phrase_count": len(pack["tiers"]["1"]["phrases"]),
        "tiers": statuses,
        "tiers_available": [item["id"] for item in statuses if item["available"]],
        "content_status": pack["content_status"],
        "review_note": pack["review_note"],
        "pack_version": pack["pack_version"],
        "format": pack["format"],
    }


def describe(
    workspace_root: Any, extra_dirs: Optional[Sequence[Any]] = None
) -> Dict[str, Any]:
    """Return the pack picker payload for one workspace."""
    available = discover(extra_dirs)
    installed = installed_packs(workspace_root)
    directory = (
        installed_dir(workspace_root)
        if workspace_root is not None
        else Path(".")
    )
    packs: List[Dict[str, Any]] = []
    for code, entry in available.items():
        packs.append(
            _pack_payload(
                code, entry["pack"], entry["size_bytes"], code in installed
            )
        )
    for code, pack in installed.items():
        if code in available:
            continue
        try:
            size_bytes = (directory / (code + ".json")).stat().st_size
        except OSError:
            size_bytes = 0
        packs.append(_pack_payload(code, pack, size_bytes, True))
    installed_list = [CORE_LANGUAGE] + [
        item["code"] for item in packs if item["installed"]
    ]
    return {
        "core": _core_payload(),
        "packs": packs,
        "installed": installed_list,
        "tiers": [
            {
                "id": int(spec["id"]),
                "title": spec["title"],
                "summary": spec["summary"],
            }
            for spec in TIER_INFO
        ],
    }


__all__ = [
    "CORE_LANGUAGE",
    "PACK_DIR_NAME",
    "PACK_FORMAT",
    "PACK_VERSION",
    "TIER_INFO",
    "TIER_UNSHIPPED_NOTE",
    "PackError",
    "RUNNABLE_TIERS",
    "apply_selection",
    "available_codes",
    "available_dirs",
    "describe",
    "discover",
    "installed_codes",
    "installed_dir",
    "installed_fingerprint",
    "installed_packs",
    "known_codes",
    "normalize_selection",
    "parse_pack",
    "parse_selection",
    "plain_size",
    "tier_content_ids",
    "tier_status",
    "tier_status_for",
    "tiers_available",
]
