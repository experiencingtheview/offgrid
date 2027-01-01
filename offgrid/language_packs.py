"""Optional language packs for the OffGrid Language lab.

Every language is an optional data pack.  A pack is a JSON file plus
registration, not new code per language.  Valid pack files in an
available-packs folder show up in the setup page and the Language lab pack
manager.  Installing one copies only that data file into
``<workspace>/.offgrid/language-packs/<code>.json``.  No language is bundled
into a fresh workspace: the base install registers no course until the owner
chooses packs in setup or in the Language lab.

Removing a pack deletes only its installed data file.  Learner progress stays
in ``<workspace>/.offgrid/command-center/learning.json`` keyed per language, so
installing the pack again restores where the learner left off.

Pack format ``offgrid.language-pack/1`` has four depth tiers so later content
does not need a format change:

* Tier 1 (``tiers["1"]["phrases"]``): survival phrases (emergency, medical,
  travel, safety).
* Tier 2 (``tiers["2"]``): everyday ``vocabulary`` and
  ``sentence_building`` material (goal: 1,500-2,500 most useful words).
* Tier 3 (``tiers["3"]``): ``grammar`` notes and ``conversation`` practice.
* Tier 4 (``tiers["4"]``): fluency ``dialogues``, honest ``listening`` items
  and ``free_form`` production prompts.

Tier 1 is shipped for all 18 languages.  Tiers 2, 3 and 4 keep an explicit
empty schema with an honest note; no unverified content is added.  Everything
is local data; no model, network, account or browser storage is used.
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
CHOICE_FILENAME = "language-choice.json"
# Tiers the Language lab can run as drills today.  Tier 2, 3 and 4 pack
# sections are accepted by the format, but they are not advertised as
# available until their drills and verified content exist.
RUNNABLE_TIERS: Tuple[int, ...] = (1,)
TIER2_VOCAB_TARGET = "1,500-2,500"

TIER_INFO: Tuple[Dict[str, Any], ...] = (
    {
        "id": 1,
        "title": "Survival phrases",
        "summary": "Emergency, medical, travel and safety phrases.",
    },
    {
        "id": 2,
        "title": "Everyday vocabulary and sentence building",
        "summary": "Daily words and practice building sentences (goal: 1,500-2,500 most useful words).",
    },
    {
        "id": 3,
        "title": "Grammar and conversation practice",
        "summary": "Grammar notes and guided conversation practice.",
    },
    {
        "id": 4,
        "title": "Fluency practice",
        "summary": "Dialogues, listening where audio honestly exists, and free-form production.",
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
_INSTALL_LOCK = threading.RLock()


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


def _parse_tier4(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise PackError("tier 4 must be an object")
    _check_fields(
        raw, ("title", "dialogues", "listening", "free_form", "note"), "tier 4"
    )
    title = _clean_text(raw.get("title") or TIER_INFO[3]["title"], "tier 4 title", 120)
    note = _clean_text(raw.get("note"), "tier 4 note", 600, required=False)
    dialogues: List[Dict[str, Any]] = []
    for entry in _item_list(raw.get("dialogues"), "tier 4 dialogues"):
        if not isinstance(entry, Mapping):
            raise PackError("tier 4 dialogue items must be objects")
        _check_fields(entry, ("title", "turns", "note"), "tier 4 dialogue")
        turns: List[Dict[str, str]] = []
        for turn in _item_list(entry.get("turns"), "dialogue turns", 60):
            if not isinstance(turn, Mapping):
                raise PackError("dialogue turns must be objects")
            _check_fields(
                turn, ("role", "target", "base", "en", "say"), "dialogue turn"
            )
            turns.append(
                {
                    "role": _clean_text(turn.get("role"), "dialogue role", 40),
                    "target": _clean_text(turn.get("target"), "dialogue target", 300),
                    "base": _clean_text(
                        turn.get("base") or turn.get("en") or "",
                        "dialogue base",
                        300,
                        required=False,
                    ),
                    "say": _clean_text(
                        turn.get("say"), "dialogue say", 300, required=False
                    ),
                }
            )
        if not turns:
            raise PackError("tier 4 dialogue turns must not be empty")
        dialogues.append(
            {
                "title": _clean_text(entry.get("title"), "dialogue title", 160),
                "turns": turns,
                "note": _clean_text(entry.get("note"), "dialogue note", 600, required=False),
            }
        )
    listening: List[Dict[str, Any]] = []
    for entry in _item_list(raw.get("listening"), "tier 4 listening"):
        if not isinstance(entry, Mapping):
            raise PackError("tier 4 listening items must be objects")
        _check_fields(
            entry,
            ("title", "target", "en", "say", "audio_available", "note"),
            "tier 4 listening",
        )
        audio = entry.get("audio_available", False)
        if not isinstance(audio, bool):
            raise PackError("tier 4 listening audio_available must be true or false")
        listening.append(
            {
                "title": _clean_text(entry.get("title"), "listening title", 160),
                "target": _clean_text(entry.get("target"), "listening target", 300),
                "en": _clean_text(entry.get("en"), "listening en", 300, required=False),
                "say": _clean_text(entry.get("say"), "listening say", 300, required=False),
                "audio_available": audio,
                "note": _clean_text(entry.get("note"), "listening note", 600, required=False),
            }
        )
    free_form: List[Dict[str, Any]] = []
    for entry in _item_list(raw.get("free_form"), "tier 4 free_form"):
        if not isinstance(entry, Mapping):
            raise PackError("tier 4 free_form items must be objects")
        _check_fields(
            entry, ("title", "prompt", "target", "say", "note"), "tier 4 free_form"
        )
        free_form.append(
            {
                "title": _clean_text(entry.get("title"), "free_form title", 160),
                "prompt": _clean_text(entry.get("prompt"), "free_form prompt", 400),
                "target": _clean_text(entry.get("target"), "free_form target", 300, required=False),
                "say": _clean_text(entry.get("say"), "free_form say", 300, required=False),
                "note": _clean_text(entry.get("note"), "free_form note", 600, required=False),
            }
        )
    return {
        "title": title,
        "dialogues": dialogues,
        "listening": listening,
        "free_form": free_form,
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
        str(key) for key in raw_tiers if str(key) not in ("1", "2", "3", "4")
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
            "note": "No verified Tier 2 content is available yet. Only Tier 1 is shipped.",
        }
    )
    tier3 = (
        _parse_tier3(raw_tiers.get("3"))
        if "3" in raw_tiers
        else {
            "title": TIER_INFO[2]["title"],
            "grammar": [],
            "conversation": [],
            "note": "No verified Tier 3 content is available yet. Only Tier 1 is shipped.",
        }
    )
    tier4 = (
        _parse_tier4(raw_tiers.get("4"))
        if "4" in raw_tiers
        else {
            "title": TIER_INFO[3]["title"],
            "dialogues": [],
            "listening": [],
            "free_form": [],
            "note": "No verified Tier 4 content is available yet. Only Tier 1 is shipped.",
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
        "tiers": {
            "1": _parse_tier1(raw_tiers.get("1")),
            "2": tier2,
            "3": tier3,
            "4": tier4,
        },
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
    tier4 = tiers.get("4") if isinstance(tiers.get("4"), Mapping) else {}
    if tier4.get("dialogues") or tier4.get("listening") or tier4.get("free_form"):
        content.append(4)
    return content


def tier_status_for(
    runnable_ids: Sequence[int],
    content_ids: Optional[Sequence[int]] = None,
    notes: Optional[Mapping[int, str]] = None,
) -> List[Dict[str, Any]]:
    """Return all four tiers with runnable and content flags."""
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
                    (notes or {}).get(tier_id)
                    or "No verified Tier %d content is available yet. Only Tier 1 is shipped."
                    % tier_id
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


def _choice_path(workspace_root: Any) -> Path:
    if workspace_root is None:
        raise PackError("workspace root is required for the language choice")
    return Path(workspace_root).expanduser() / ".offgrid" / CHOICE_FILENAME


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
    """Validate a list of selected optional pack codes (all languages optional)."""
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
    """Make the installed optional packs match *codes*."""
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
                if stem not in wanted:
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


# -- language choice (setup step one) -------------------------------------
def _valid_choices(
    workspace_root: Any = None, extra_dirs: Optional[Sequence[Any]] = None
) -> Dict[str, Dict[str, Any]]:
    available = discover(extra_dirs)
    installed = installed_packs(workspace_root) if workspace_root is not None else {}
    choices: Dict[str, Dict[str, Any]] = {}
    for code, entry in available.items():
        choices[code] = entry["pack"]
    for code, pack in installed.items():
        choices.setdefault(code, pack)
    return choices


def get_install_language(
    workspace_root: Any = None, extra_dirs: Optional[Sequence[Any]] = None
) -> str:
    """Return the saved setup/base language code, or ``en`` by default."""
    choices = _valid_choices(workspace_root, extra_dirs)
    default = "en" if ("en" in choices or not choices) else sorted(choices)[0]
    if workspace_root is None:
        return default
    path = _choice_path(workspace_root)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    code = str(raw.get("language") or "").strip().lower() if isinstance(raw, Mapping) else ""
    if not code:
        return default
    if choices and code not in choices:
        return default
    return code


def set_install_language(
    workspace_root: Any,
    code: Any,
    extra_dirs: Optional[Sequence[Any]] = None,
) -> Dict[str, Any]:
    """Save setup step one language choice and ensure its base pack exists.

    Choosing a language makes it the setup/UI language and default base
    language in the Language lab.  Its own pack is installed automatically
    when one exists, so it can act as the source language; the setup picker
    then offers the other packs as targets.
    """
    key = _normalize_code(code)
    choices = _valid_choices(workspace_root, extra_dirs)
    if key not in choices:
        raise PackError(
            "unknown language choice: %s; choose one of: %s"
            % (key, ", ".join(sorted(choices)))
        )
    with _INSTALL_LOCK:
        if key != "en":
            installed = installed_codes(workspace_root)
            if key not in installed:
                available = discover(extra_dirs)
                if key in available:
                    try:
                        apply_selection(
                            workspace_root,
                            list(installed) + [key],
                            extra_dirs,
                        )
                    except PackError:
                        raise
        path = _choice_path(workspace_root)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": 1, "language": key}
        fd, temp_name = tempfile.mkstemp(
            prefix="." + path.name + ".", suffix=".tmp", dir=str(path.parent)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            os.replace(temp_name, path)
        except OSError as exc:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise PackError("could not save language choice: %s" % exc) from None
    return describe(workspace_root, extra_dirs)


# -- UI / API payload ------------------------------------------------------
def _scenario_counts_for_pack(pack: Mapping[str, Any]) -> Dict[str, Any]:
    from . import language_scenarios

    tier1 = pack.get("tiers", {}).get("1", {})
    phrases = tier1.get("phrases") if isinstance(tier1, Mapping) else {}
    rows = [{"id": str(ident)} for ident in (phrases or {})]
    report = language_scenarios.scenario_report(rows, str(pack.get("code") or ""))
    return {
        "counts": report["counts"],
        "total": report["total"],
        "planned": report["planned"],
        "planned_total": report["planned_total"],
    }


def _count_js_strings(path: Path) -> int:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return 0
    return len(re.findall(r'^    "[^"]+":', text, re.M))


def ui_languages() -> List[Dict[str, Any]]:
    """Return honest interface translation coverage for the Language lab."""
    web = Path(__file__).resolve().parent / "web"
    control_count = _count_js_strings(web / "control" / "control-i18n.js")
    setup_count = _count_js_strings(web / "setup-i18n.js")
    total = control_count + setup_count
    return [
        {
            "code": "en",
            "name": "English",
            "translated_strings": 0,
            "coverage_percent": 100.0,
            "fallback": "none",
            "note": "English is the source interface.",
        },
        {
            "code": "es",
            "name": "Spanish",
            "translated_strings": total,
            "coverage_percent": None,
            "language_lab_static_coverage_percent": 100.0,
            "fallback": "English for long help, dynamic server messages and untranslated interface strings",
            "note": (
                "%d Command Center interface strings (including the language lab) and "
                "%d setup wizard strings are translated in control-i18n.js and setup-i18n.js."
                % (control_count, setup_count)
            ),
        },
    ]


def _ui_coverage_for(code: str, name: str = "") -> Dict[str, Any]:
    for item in ui_languages():
        if item["code"] == code:
            return dict(item)
    return {
        "code": code,
        "name": name or code,
        "translated_strings": 0,
        "coverage_percent": 0.0,
        "fallback": "en",
        "note": "Interface text falls back to English.",
    }


def _pack_payload(
    code: str, pack: Mapping[str, Any], size_bytes: int, installed: bool, install_language: str = "en"
) -> Dict[str, Any]:
    statuses = tier_status(pack)
    scenarios = _scenario_counts_for_pack(pack)
    return {
        "code": code,
        "name": pack["name"],
        "native_name": pack["native_name"],
        "direction": pack["direction"],
        "size_bytes": int(size_bytes),
        "size_text": plain_size(size_bytes),
        "installed": bool(installed),
        "core": False,
        "offered": code != install_language,
        "is_base": code == install_language,
        "phrase_count": len(pack["tiers"]["1"]["phrases"]),
        "tiers": statuses,
        "tiers_available": [item["id"] for item in statuses if item["available"]],
        "tiers_reached": tiers_available(pack),
        "scenario_counts": scenarios["counts"],
        "scenarios_total": scenarios["total"],
        "content_status": pack["content_status"],
        "review_note": pack["review_note"],
        "pack_version": pack["pack_version"],
        "format": pack["format"],
        "ui_coverage": _ui_coverage_for(code, str(pack["name"])),
    }


def _missing_for_next_tier(pack: Mapping[str, Any], next_tier: int) -> str:
    tiers = pack.get("tiers") if isinstance(pack.get("tiers"), Mapping) else {}
    if next_tier == 2:
        vocab = len(((tiers.get("2") or {}).get("vocabulary") or []))
        sentences = len(((tiers.get("2") or {}).get("sentence_building") or []))
        return (
            "Tier 2 needs 1,500-2,500 verified everyday words plus sentence-building "
            "practice; %d words and %d sentence exercises are shipped." % (vocab, sentences)
        )
    if next_tier == 3:
        tier3 = tiers.get("3") or {}
        return (
            "Tier 3 needs verified grammar notes and guided conversation practice; "
            "%d grammar notes and %d conversations are shipped."
            % (len(tier3.get("grammar") or []), len(tier3.get("conversation") or []))
        )
    if next_tier == 4:
        tier4 = tiers.get("4") or {}
        return (
            "Tier 4 needs verified dialogues, listening items with honest audio status "
            "and free-form production prompts; %d dialogues, %d listening items and %d "
            "free-form prompts are shipped."
            % (
                len(tier4.get("dialogues") or []),
                len(tier4.get("listening") or []),
                len(tier4.get("free_form") or []),
            )
        )
    return "All four tiers are present."


def coverage_report(
    workspace_root: Any = None, extra_dirs: Optional[Sequence[Any]] = None
) -> List[Dict[str, Any]]:
    """Return honest per-language tier, scenario, UI and unverified-item report."""
    available = discover(extra_dirs)
    installed = installed_packs(workspace_root) if workspace_root is not None else {}
    directory = installed_dir(workspace_root) if workspace_root is not None else Path(".")
    combined: Dict[str, Tuple[Dict[str, Any], int]] = {}
    for code, entry in available.items():
        combined[code] = (entry["pack"], entry["size_bytes"])
    for code, pack in installed.items():
        if code in combined:
            continue
        try:
            size_bytes = (directory / (code + ".json")).stat().st_size
        except OSError:
            size_bytes = 0
        combined[code] = (pack, size_bytes)
    out: List[Dict[str, Any]] = []
    ordered = sorted(combined.items(), key=lambda item: (item[1][0].get("order", 999), item[0]))
    for code, (pack, _size) in ordered:
        tiers = pack.get("tiers") if isinstance(pack.get("tiers"), Mapping) else {}
        reached = tiers_available(pack)
        next_tier = next((spec["id"] for spec in TIER_INFO if spec["id"] not in reached), None)
        scenarios = _scenario_counts_for_pack(pack)
        tier2 = tiers.get("2") or {}
        tier3 = tiers.get("3") or {}
        tier4 = tiers.get("4") or {}
        counts = {
            "1": {
                "phrases": len((tiers.get("1") or {}).get("phrases") or {}),
                "scenarios": scenarios["total"],
            },
            "2": {
                "vocabulary": len(tier2.get("vocabulary") or []),
                "sentence_building": len(tier2.get("sentence_building") or []),
                "vocabulary_goal": TIER2_VOCAB_TARGET,
            },
            "3": {
                "grammar": len(tier3.get("grammar") or []),
                "conversation": len(tier3.get("conversation") or []),
            },
            "4": {
                "dialogues": len(tier4.get("dialogues") or []),
                "listening": len(tier4.get("listening") or []),
                "free_form": len(tier4.get("free_form") or []),
            },
        }
        out.append(
            {
                "code": code,
                "name": str(pack.get("name") or code),
                "native_name": str(pack.get("native_name") or ""),
                "direction": str(pack.get("direction") or "ltr"),
                "installed": bool(workspace_root is not None and code in installed),
                "phrase_count": counts["1"]["phrases"],
                "tiers_reached": reached,
                "tier_reached": max(reached) if reached else 0,
                "tiers": counts,
                "next_tier": next_tier,
                "missing_for_next_tier": (
                    _missing_for_next_tier(pack, next_tier) if next_tier else ""
                ),
                "scenario_counts": scenarios["counts"],
                "scenarios_total": scenarios["total"],
                "scenarios_planned": scenarios["planned"],
                "scenarios_planned_total": scenarios["planned_total"],
                "ui_coverage": _ui_coverage_for(code, str(pack.get("name") or code)),
                "unverified": [
                    "voice_playback",
                    "speech_recognition",
                    "model_translation",
                ],
                "unverified_note": (
                    "Voice playback, speech recognition and model translation are "
                    "unverified on a real phone for %s." % str(pack.get("name") or code)
                ),
                "content_status": str(pack.get("content_status") or ""),
                "review_note": str(pack.get("review_note") or ""),
            }
        )
    return out


def describe(
    workspace_root: Any, extra_dirs: Optional[Sequence[Any]] = None
) -> Dict[str, Any]:
    """Return the pack picker and language-choice payload for one workspace."""
    available = discover(extra_dirs)
    installed = installed_packs(workspace_root)
    directory = (
        installed_dir(workspace_root)
        if workspace_root is not None
        else Path(".")
    )
    install_language = get_install_language(workspace_root, extra_dirs)
    packs: List[Dict[str, Any]] = []
    for code, entry in available.items():
        packs.append(
            _pack_payload(
                code,
                entry["pack"],
                entry["size_bytes"],
                code in installed,
                install_language,
            )
        )
    for code, pack in installed.items():
        if code in available:
            continue
        try:
            size_bytes = (directory / (code + ".json")).stat().st_size
        except OSError:
            size_bytes = 0
        packs.append(_pack_payload(code, pack, size_bytes, True, install_language))
    packs.sort(key=lambda item: (int(available.get(item["code"], {}).get("pack", {}).get("order", 999)) if item["code"] in available else 999, item["code"]))
    installed_list = [item["code"] for item in packs if item["installed"]]
    choices: List[Dict[str, Any]] = []
    for item in packs:
        choices.append(
            {
                "code": item["code"],
                "name": item["name"],
                "native_name": item["native_name"],
                "direction": item["direction"],
                "is_base": item["code"] == install_language,
                "installed": item["installed"],
                "offered": item["offered"],
                "ui_coverage": item["ui_coverage"],
            }
        )
    return {
        "core": None,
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
        "install_language": install_language,
        "language_choices": choices,
        "ui_languages": ui_languages(),
        "report": coverage_report(workspace_root, extra_dirs),
    }


__all__ = [
    "CHOICE_FILENAME",
    "PACK_DIR_NAME",
    "PACK_FORMAT",
    "PACK_VERSION",
    "TIER2_VOCAB_TARGET",
    "TIER_INFO",
    "PackError",
    "RUNNABLE_TIERS",
    "apply_selection",
    "available_codes",
    "available_dirs",
    "coverage_report",
    "describe",
    "discover",
    "get_install_language",
    "installed_codes",
    "installed_dir",
    "installed_fingerprint",
    "installed_packs",
    "known_codes",
    "normalize_selection",
    "parse_pack",
    "parse_selection",
    "plain_size",
    "set_install_language",
    "tier_content_ids",
    "tier_status",
    "tier_status_for",
    "tiers_available",
    "ui_languages",
]
