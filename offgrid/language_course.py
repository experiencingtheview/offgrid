"""Offline phrase drills tied to the verified phrasebook.

The language lab uses the same human-written English/Spanish phrase pairs and
pronunciation guides as :mod:`offgrid.phrasebook`, plus checked starter
translations for other languages from installed optional language packs (see
:mod:`offgrid.language_packs` and :mod:`offgrid.language_catalog`).  It adds
short daily lessons, reading, writing, listening-style and speaking-style
drills, spaced repetition and phrase mastery on top of the existing Learning
Center store.  Tier 1 is the survival phrasebook; the pack format also
reserves Tier 2 (vocabulary and sentence building) and Tier 3 (grammar and
conversation practice) without shipping unverified content.

All languages share one XP, streak and review model under ``state["language"]``
in ``learning.json``; each course keeps its own records, daily goal and active
lesson.  No model, network, account, telemetry or browser storage is used.
Listening drills play the phrase with the local voice helper when one is
installed and otherwise fall back to the written pronunciation guide.
Speaking drills are self-checks.  Voice playback, speech recognition and
model translation are unverified roadmap items per language, and the payload
says so.
"""

from __future__ import annotations

import copy
import math
import re
import time
import unicodedata
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from . import language_catalog, language_life, language_packs, language_scenarios, phrasebook
from .learning_game import (
    LEVEL_XP,
    LearningError,
    LearningStore,
    _level_for_xp,
    _level_title,
    _now_iso,
    _parse_review_time,
    _today,
    advance_streak,
    review_interval_days,
)

COURSE_VERSION = 1
STATE_VERSION = 2
SOURCE_LANGUAGE = "en"
DEFAULT_LANGUAGE = "es"
MESH_MAX_BYTES = 200
DAILY_GOAL = 1
DAILY_TARGET = 6
REVIEW_LIMIT = 8
MAX_LESSON_STEPS = 8
LESSON_PHRASE_SIZE = 4
MAX_HISTORY = 200
MASTERY_THRESHOLD = 0.85
CORRECT_GAIN = 0.25
WRONG_LOSS = 0.15
COMPLETION_BONUS_XP = 20

SKILLS: Tuple[str, ...] = ("reading", "writing", "listening", "speaking")
SKILL_CYCLE: Tuple[str, ...] = (
    "reading",
    "listening",
    "writing",
    "speaking",
    "reading",
    "writing",
    "listening",
    "speaking",
)
SKILL_LABELS = {
    "reading": {"en": "Reading", "es": "Lectura"},
    "writing": {"en": "Writing", "es": "Escritura"},
    "listening": {"en": "Listening", "es": "Escuchar"},
    "speaking": {"en": "Speaking", "es": "Hablar"},
}
STATUS_LABELS = {
    "new": {"en": "New", "es": "Nueva"},
    "learning": {"en": "Learning", "es": "Aprendiendo"},
    "mastered": {"en": "Mastered", "es": "Dominada"},
    "due": {"en": "Due for review", "es": "Para repasar"},
}

GROUPS = language_catalog.GROUPS


def _clean_int(value: Any, default: int = 0, low: int = 0, high: int = 1_000_000) -> int:
    if isinstance(value, bool):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return max(low, min(high, number))


def _clean_float(value: Any, low: float = 0.0, high: float = 1.0) -> float:
    if isinstance(value, bool):
        return low
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return low
    if not math.isfinite(number):
        return low
    return max(low, min(high, number))


def _clean_stamp(value: Any, limit: int = 40) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip()[:limit]


def _iso_at(timestamp: float) -> str:
    return datetime.fromtimestamp(float(timestamp), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _norm_text(value: Any, language: str = DEFAULT_LANGUAGE) -> str:
    """Fold case, accents and punctuation for a friendly answer check.

    Latin and Cyrillic text loses accents and punctuation.  Arabic and Urdu
    lose diacritics and tatweel.  Han, kana and Hangul drop spaces.  Indic
    scripts keep their combining vowel signs.
    """
    code = str(language or DEFAULT_LANGUAGE).strip().lower()
    raw = str(value if value is not None else "")
    if code in ("ar", "ur"):
        decomposed = unicodedata.normalize("NFKD", raw)
        decomposed = "".join(
            ch for ch in decomposed if not unicodedata.combining(ch) and ch != "\u0640"
        )
        kept = "".join(
            ch if (ch.isalnum() or ch.isspace()) else " " for ch in decomposed.casefold()
        )
        return re.sub(r"\s+", " ", kept).strip()
    if code in ("zh", "ja", "ko"):
        text = unicodedata.normalize("NFKC", raw).casefold()
        return "".join(ch for ch in text if ch.isalnum())
    if code in ("hi", "bn"):
        text = unicodedata.normalize("NFC", raw).casefold()
        kept = "".join(
            ch
            if (
                ch.isalnum()
                or ch.isspace()
                or unicodedata.category(ch).startswith("M")
            )
            else " "
            for ch in text
        )
        return re.sub(r"\s+", " ", kept).strip()
    text = unicodedata.normalize("NFKD", raw).casefold()
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    for source, target in (("đ", "d"), ("ł", "l"), ("ё", "е")):
        text = text.replace(source, target)
    kept = "".join(ch if (ch.isalnum() or ch.isspace()) else " " for ch in text)
    return re.sub(r"\s+", " ", kept).strip()


_DETACHED = object()
_PHRASE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_PACK_CODE_RE = re.compile(r"^[a-z]{2,12}$")
_DEFAULT_CATALOG: Optional[Any] = None


def _default_catalog() -> Any:
    global _DEFAULT_CATALOG
    if _DEFAULT_CATALOG is None:
        _DEFAULT_CATALOG = language_catalog.build_catalog()
    return _DEFAULT_CATALOG


def _catalog_or_default(catalog: Any = None) -> Any:
    return catalog if catalog is not None else _default_catalog()


def require_language(code: Any, catalog: Any = None) -> Dict[str, Any]:
    """Return the language entry for *code* or raise a LearningError."""
    current = _catalog_or_default(catalog)
    info = current.info(code)
    if info is None:
        known = ", ".join(current.codes())
        raise LearningError("unknown or not installed language; choose one of: " + known)
    return info


def _language_name(code: str, catalog: Any = None) -> str:
    info = _catalog_or_default(catalog).info(code)
    if info:
        return str(info["name"])
    return "Spanish" if str(code) == "es" else str(code).upper()


def phrases_for(code: Any = DEFAULT_LANGUAGE, catalog: Any = None) -> List[Dict[str, Any]]:
    """Return phrase rows for a language code in one catalog."""
    current = _catalog_or_default(catalog)
    info = require_language(code, current)
    return current.phrases(info["code"])


def phrase_by_id(
    code: Any = DEFAULT_LANGUAGE, catalog: Any = None
) -> Dict[str, Dict[str, Any]]:
    """Return phrase rows keyed by phrase id for a language code."""
    current = _catalog_or_default(catalog)
    info = require_language(code, current)
    return current.phrase_map(info["code"])


ALL_PHRASES: List[Dict[str, Any]] = language_catalog._rows_for(
    "es",
    {item["id"]: {"text": item["es"], "say": item["say"], "note": item.get("note", "")} for item in phrasebook.PHRASES},
)
PHRASE_BY_ID: Dict[str, Dict[str, Any]] = {row["id"]: row for row in ALL_PHRASES}
PHRASE_ORDER: Dict[str, int] = {item["id"]: index for index, item in enumerate(ALL_PHRASES)}


def _units_for(code: str, catalog: Any = None) -> List[Dict[str, Any]]:
    rows = phrases_for(code, catalog)
    units: List[Dict[str, Any]] = []
    for group in GROUPS:
        ids = [item["id"] for item in rows if item["group"] == group["id"]]
        lessons: List[Dict[str, Any]] = []
        for start in range(0, len(ids), LESSON_PHRASE_SIZE):
            chunk = ids[start : start + LESSON_PHRASE_SIZE]
            lessons.append(
                {
                    "id": "%s-%d" % (group["id"], len(lessons) + 1),
                    "title": "%s %d" % (group["label"], len(lessons) + 1),
                    "phrase_ids": chunk,
                    "phrase_count": len(chunk),
                    "minutes": max(3, len(chunk)),
                }
            )
        units.append(
            {
                "id": group["id"],
                "title": group["label"],
                "title_es": group["label_es"],
                "phrase_count": len(ids),
                "lessons": lessons,
            }
        )
    return units


def _mesh_summary(code: str = DEFAULT_LANGUAGE, catalog: Any = None) -> Dict[str, Any]:
    rows = phrases_for(code, catalog)
    too_big = [item["id"] for item in rows if not item["mesh_fits"]]
    largest = max((item["mesh_bytes"] for item in rows), default=0)
    return {
        "max_bytes": MESH_MAX_BYTES,
        "largest_phrase_bytes": largest,
        "all_phrases_fit": not too_big,
        "over_limit": too_big,
        "note": (
            "Every phrase fits in one OffGrid mesh text (200 UTF-8 bytes). "
            "Mesh text is message formatting only; OffGrid has no radio transport."
        ),
    }


def honesty_payload(
    language: Any = DEFAULT_LANGUAGE, catalog: Any = None, base: Any = None
) -> Dict[str, Any]:
    info = require_language(language, catalog)
    code = str(info["code"])
    name = str(info["name"])
    is_spanish = code == "es"
    is_english = code == "en"
    total = len(phrasebook.PHRASES)
    covered = len(phrases_for(code, catalog))
    if is_spanish:
        phone_note = (
            "Reading and writing drills work offline and were checked in a real Android phone "
            "browser. Listening uses the local voice or the written pronunciation guide. "
            "Speaking is a self-check. A Spanish voice and speech recognition are not verified "
            "on phone hardware."
        )
        source_note = (
            "Phrases and pronunciation guides come from the human-written OffGrid phrasebook "
            "(reviewed %s), not from a model." % phrasebook.REVIEWED_AT
        )
        listening_note = (
            "Listening drills play the phrase with the local voice helper when one is "
            "installed. Without a voice, the phrasebook pronunciation guide is the offline "
            "fallback. A Spanish voice is not verified on phone hardware yet."
        )
    elif is_english:
        phone_note = (
            "Reading and writing drills work offline. English is the source language and "
            "a learnable pack with all 33 phrasebook phrases. English drills were not tested "
            "on a phone as a course. Listening shows the written English phrase and "
            "pronunciation guide; a local voice for English practice is not verified on phone "
            "hardware. Speaking is a self-check. Tier 2, Tier 3 and Tier 4 material is not "
            "available yet. Voice playback, speech recognition and model translation are "
            "unverified on a real phone for English."
        )
        source_note = (
            "English phrases are the source side of the human-written OffGrid phrasebook "
            "(reviewed %s), shared with Spanish as base→target pairs. No model wrote them."
            % phrasebook.REVIEWED_AT
        )
        listening_note = (
            "Listening drills show the written English phrase and pronunciation guide. A "
            "local voice for English practice is not verified on phone hardware yet."
        )
    else:
        phone_note = (
            "Reading and writing drills work offline. This %s starter set covers %d of %d "
            "phrasebook phrases and was not reviewed by a native speaker or tested on a phone. "
            "Listening shows the written pronunciation guide; a local voice for this language "
            "is not available or verified on phone hardware. Speaking is a self-check. Tier 2, "
            "Tier 3 and Tier 4 material is not available yet. Voice playback, speech recognition and "
            "model translation are unverified on a real phone for %s." % (name, covered, total, name)
        )
        source_note = (
            "Phrases come from the OffGrid phrasebook. %s starter translations were checked "
            "against dictionaries; a native speaker has not reviewed them." % name
        )
        listening_note = (
            "Listening drills show the written pronunciation guide. A %s voice is not "
            "available or verified on phone hardware yet." % name
        )
    flags = [
        {
            "id": "voice_playback",
            "label": "Voice playback",
            "status": "unverified",
            "verified_on_phone": False,
            "verified_for_language": False,
            "language": code,
            "note": "Voice playback for %s is unverified on a real phone." % name,
        },
        {
            "id": "speech_recognition",
            "label": "Speech recognition",
            "status": "unverified",
            "verified_on_phone": False,
            "verified_for_language": False,
            "language": code,
            "note": "Speech recognition for %s is unverified on a real phone." % name,
        },
        {
            "id": "model_translation",
            "label": "Model translation",
            "status": "unverified",
            "verified_on_phone": False,
            "verified_for_language": False,
            "language": code,
            "note": "Model translation for %s is unverified on a real phone." % name,
        },
    ]
    return {
        "offline": True,
        "language": code,
        "language_name": name,
        "base_language": str(base or SOURCE_LANGUAGE),
        "content_status": str(info.get("content_status") or ""),
        "review_note": str(info.get("review_note") or ""),
        "tiers_available": list(info.get("tiers_available") or [1]),
        "tiers": copy.deepcopy(info.get("tiers") or []),
        "drills": {
            "reading": {"status": "offline", "verified_on_phone": is_spanish, "verified_for_language": is_spanish},
            "writing": {"status": "offline", "verified_on_phone": is_spanish, "verified_for_language": is_spanish},
            "listening": {
                "status": (
                    "local-voice-or-pronunciation-guide"
                    if is_spanish
                    else "pronunciation-guide-only"
                ),
                "verified_on_phone": False,
                "note": listening_note,
            },
            "speaking": {
                "status": "self-check",
                "speech_recognition": "not available; unverified",
                "verified_on_phone": False,
                "note": (
                    "Speaking drills ask you to say the phrase aloud and check yourself. Speech "
                    "recognition needs a local speech model on a phone and is not verified on this "
                    "device."
                ),
            },
        },
        "voice_playback": {
            "status": "unverified",
            "verified_on_phone": False,
            "verified_for_language": False,
            "language": code,
            "note": "A local %s voice is not verified on a real phone for %s." % (name, name),
        },
        "speech_recognition": {
            "status": "unverified",
            "verified_on_phone": False,
            "verified_for_language": False,
            "language": code,
            "note": "%s speech recognition is not verified on a real phone for %s." % (name, name),
        },
        "model_translation": {
            "status": "unverified",
            "verified_on_phone": False,
            "verified_for_language": False,
            "language": code,
            "note": "Model translation for %s is unverified on a real phone for %s." % (name, name),
        },
        "flags": flags,
        "phone_note": phone_note,
        "source_note": source_note,
    }


def _new_record() -> Dict[str, Any]:
    return {
        "mastery": 0.0,
        "attempts": 0,
        "correct": 0,
        "wrong": 0,
        "skill_attempts": {skill: 0 for skill in SKILLS},
        "skill_correct": {skill: 0 for skill in SKILLS},
        "last_result": "",
        "last_seen": "",
        "next_review": "",
        "interval_days": 0,
    }


def _empty_course(code: str = DEFAULT_LANGUAGE) -> Dict[str, Any]:
    return {
        "version": COURSE_VERSION,
        "target": code,
        "records": {},
        "skills": {
            skill: {"attempts": 0, "correct": 0, "wrong": 0} for skill in SKILLS
        },
        "history": [],
        "active_lesson": None,
        "daily": {"date": "", "lessons_completed": 0, "target": DAILY_GOAL},
    }


def _empty_state() -> Dict[str, Any]:
    return {
        "version": STATE_VERSION,
        "selected": DEFAULT_LANGUAGE,
        "base": "",
        "courses": {},
    }


def _clean_step(
    raw: Any,
    index: int,
    code: str = DEFAULT_LANGUAGE,
    catalog: Any = None,
    by_id: Any = None,
) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return None
    if by_id is None:
        by_id = phrase_by_id(code, catalog)
    phrase_id = str(raw.get("phrase_id") or "")
    skill = str(raw.get("skill") or "")
    if not _PHRASE_ID_RE.match(phrase_id) or skill not in SKILLS:
        return None
    if by_id is not _DETACHED and phrase_id not in by_id:
        return None
    raw_options = raw.get("options")
    options = (
        [str(item)[:400] for item in raw_options if isinstance(item, str)][:8]
        if isinstance(raw_options, list)
        else []
    )
    return {
        "id": _clean_stamp(raw.get("id"), 40) or "step-%d" % (index + 1),
        "type": "language",
        "skill": skill,
        "phrase_id": phrase_id,
        "group": _clean_stamp(raw.get("group"), 40),
        "prompt": _clean_stamp(raw.get("prompt"), 400),
        "source_text": _clean_stamp(raw.get("source_text"), 400),
        "target_text": _clean_stamp(raw.get("target_text"), 400),
        "audio_text": _clean_stamp(raw.get("audio_text"), 400),
        "say": _clean_stamp(raw.get("say"), 300),
        "options": options,
        "answer": _clean_stamp(raw.get("answer"), 400),
        "hint": _clean_stamp(raw.get("hint"), 400),
        "explanation": _clean_stamp(raw.get("explanation"), 600),
        "self_check": bool(raw.get("self_check")),
        "xp": _clean_int(raw.get("xp"), 10, 0, 100),
        "mesh_bytes": _clean_int(raw.get("mesh_bytes"), 0, 0, 100000),
        "mesh_limit_bytes": _clean_int(
            raw.get("mesh_limit_bytes"), MESH_MAX_BYTES, 1, 100000
        ),
        "base_language": _clean_stamp(raw.get("base_language"), 12) or SOURCE_LANGUAGE,
        "npc_text": _clean_stamp(raw.get("npc_text"), 400),
        "npc_role": _clean_stamp(raw.get("npc_role"), 160),
        "learner_role": _clean_stamp(raw.get("learner_role"), 160),
        "npc_language": _clean_stamp(raw.get("npc_language"), 12) or SOURCE_LANGUAGE,
        "npc_fallback": bool(raw.get("npc_fallback")),
        "register": _clean_stamp(raw.get("register"), 40),
    }


def _clean_scenario(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return None
    ident = _clean_stamp(raw.get("id"), 80)
    if not ident:
        return None
    return {
        "id": ident,
        "register": _clean_stamp(raw.get("register"), 40),
        "title": _clean_stamp(raw.get("title"), 160),
        "learner_role": _clean_stamp(raw.get("learner_role"), 160),
        "npc_role": _clean_stamp(raw.get("npc_role"), 160),
        "scout_costume": _clean_stamp(raw.get("scout_costume"), 80),
        "scout_pose": _clean_stamp(raw.get("scout_pose"), 80),
        "turn_count": _clean_int(raw.get("turn_count"), 0, 0, 60),
        "script_language": _clean_stamp(raw.get("script_language"), 12) or SOURCE_LANGUAGE,
        "script_fallback": bool(raw.get("script_fallback")),
    }


def _clean_lesson(
    raw: Any,
    code: str = DEFAULT_LANGUAGE,
    catalog: Any = None,
    by_id: Any = None,
) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return None
    raw_steps = raw.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        return None
    if by_id is None:
        by_id = phrase_by_id(code, catalog)
    steps: List[Dict[str, Any]] = []
    for index, item in enumerate(raw_steps[:MAX_LESSON_STEPS]):
        step = _clean_step(item, index, code, catalog, by_id)
        if step is None:
            return None
        steps.append(step)
    raw_ids = raw.get("phrase_ids")
    phrase_ids = (
        [
            str(item)[:80]
            for item in raw_ids
            if isinstance(item, str)
            and _PHRASE_ID_RE.match(item)
            and (by_id is _DETACHED or item in by_id)
        ][:MAX_LESSON_STEPS]
        if isinstance(raw_ids, list)
        else []
    )
    scenario = _clean_scenario(raw.get("scenario"))
    base_language = _clean_stamp(raw.get("base_language") or raw.get("source_language"), 12) or SOURCE_LANGUAGE
    out: Dict[str, Any] = {
        "lesson_id": _clean_stamp(raw.get("lesson_id"), 64),
        "kind": "language",
        "mode": _clean_stamp(raw.get("mode"), 20) or "daily",
        "group": _clean_stamp(raw.get("group"), 40),
        "title": _clean_stamp(raw.get("title"), 160)
        or "%s phrase lesson" % _language_name(code, catalog),
        "subtitle": _clean_stamp(raw.get("subtitle"), 300),
        "target_language": code,
        "base_language": base_language,
        "source_language": base_language,
        "phrase_ids": phrase_ids,
        "steps": steps,
        "total": len(steps),
        "xp_reward": _clean_int(raw.get("xp_reward"), 0, 0, 500),
        "created_at": _clean_stamp(raw.get("created_at"), 40),
        "phrasebook_reviewed_at": phrasebook.REVIEWED_AT if code in ("es", "en") else "",
    }
    if scenario is not None:
        out["scenario"] = scenario
    return out


def _clean_active_lesson(
    raw: Any,
    code: str = DEFAULT_LANGUAGE,
    catalog: Any = None,
    by_id: Any = None,
) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return None
    lesson = _clean_lesson(raw.get("lesson"), code, catalog, by_id)
    lesson_id = _clean_stamp(raw.get("lesson_id"), 64)
    if lesson is None or not lesson_id:
        return None
    lesson["lesson_id"] = lesson_id
    answers: Dict[str, Dict[str, Any]] = {}
    raw_answers = raw.get("answers")
    if isinstance(raw_answers, Mapping):
        for key, entry in raw_answers.items():
            if not isinstance(key, str) or not key.isdigit() or not isinstance(entry, Mapping):
                continue
            if int(key) >= len(lesson["steps"]):
                continue
            answers[key] = {
                "response": _clean_stamp(entry.get("response"), 400),
                "correct": bool(entry.get("correct")),
                "wrong": _clean_int(entry.get("wrong"), 0, 0, 1000),
                "xp": _clean_int(entry.get("xp"), 0, 0, 500),
                "answered_at": _clean_stamp(entry.get("answered_at"), 40),
            }
    return {
        "lesson_id": lesson_id,
        "mode": _clean_stamp(raw.get("mode"), 20) or lesson["mode"],
        "group": _clean_stamp(raw.get("group"), 40) or lesson["group"],
        "started_at": _clean_stamp(raw.get("started_at"), 40),
        "lesson": lesson,
        "answers": answers,
        "completed": bool(raw.get("completed")),
        "completed_at": _clean_stamp(raw.get("completed_at"), 40),
        "xp_earned": _clean_int(raw.get("xp_earned"), 0, 0, 10000),
        "wrong_attempts": _clean_int(raw.get("wrong_attempts"), 0, 0, 10000),
    }


def _normalize_course(
    raw: Any, code: str, catalog: Any = None, by_id: Any = None
) -> Dict[str, Any]:
    base = _empty_course(code)
    if not isinstance(raw, Mapping):
        return base
    catalog = _catalog_or_default(catalog)
    if by_id is None:
        by_id = phrase_by_id(code, catalog) if catalog.has(code) else _DETACHED
    raw_records = raw.get("records")
    if isinstance(raw_records, Mapping):
        if by_id is _DETACHED:
            record_ids = [
                str(key)
                for key in list(raw_records.keys())[:500]
                if isinstance(key, str) and _PHRASE_ID_RE.match(key)
            ]
        else:
            record_ids = list(by_id.keys())
        for phrase_id in record_ids:
            record = raw_records.get(phrase_id)
            if not isinstance(record, Mapping):
                continue
            clean = _new_record()
            clean["mastery"] = _clean_float(record.get("mastery"), 0.0, 1.0)
            for field, high in (
                ("attempts", 100000),
                ("correct", 100000),
                ("wrong", 100000),
                ("interval_days", 3650),
            ):
                clean[field] = _clean_int(record.get(field), 0, 0, high)
            last_result = str(record.get("last_result") or "")
            clean["last_result"] = last_result if last_result in ("correct", "wrong") else ""
            clean["last_seen"] = _clean_stamp(record.get("last_seen"), 40)
            clean["next_review"] = _clean_stamp(record.get("next_review"), 40)
            raw_attempts = record.get("skill_attempts")
            raw_correct = record.get("skill_correct")
            if isinstance(raw_attempts, Mapping):
                for skill in SKILLS:
                    clean["skill_attempts"][skill] = _clean_int(
                        raw_attempts.get(skill), 0, 0, 100000
                    )
            if isinstance(raw_correct, Mapping):
                for skill in SKILLS:
                    clean["skill_correct"][skill] = _clean_int(
                        raw_correct.get(skill), 0, 0, 100000
                    )
            base["records"][phrase_id] = clean
    raw_skills = raw.get("skills")
    if isinstance(raw_skills, Mapping):
        for skill in SKILLS:
            row = raw_skills.get(skill)
            if not isinstance(row, Mapping):
                continue
            for field in ("attempts", "correct", "wrong"):
                base["skills"][skill][field] = _clean_int(row.get(field), 0, 0, 1000000)
    raw_history = raw.get("history")
    if isinstance(raw_history, list):
        history: List[Dict[str, Any]] = []
        for item in raw_history[-MAX_HISTORY:]:
            if not isinstance(item, Mapping):
                continue
            raw_ids = item.get("phrase_ids")
            ids = (
                [
                    str(value)[:80]
                    for value in raw_ids
                    if isinstance(value, str)
                    and _PHRASE_ID_RE.match(value)
                    and (by_id is _DETACHED or value in by_id)
                ][:MAX_LESSON_STEPS]
                if isinstance(raw_ids, list)
                else []
            )
            history.append(
                {
                    "lesson_id": _clean_stamp(item.get("lesson_id"), 64),
                    "mode": _clean_stamp(item.get("mode"), 20),
                    "group": _clean_stamp(item.get("group"), 40),
                    "title": _clean_stamp(item.get("title"), 160),
                    "phrase_ids": ids,
                    "steps": _clean_int(item.get("steps"), 0, 0, MAX_LESSON_STEPS),
                    "xp": _clean_int(item.get("xp"), 0, 0, 10000),
                    "wrong": _clean_int(item.get("wrong"), 0, 0, 1000),
                    "completed_at": _clean_stamp(item.get("completed_at"), 40),
                }
            )
        base["history"] = history
    raw_daily = raw.get("daily")
    if isinstance(raw_daily, Mapping):
        base["daily"] = {
            "date": _clean_stamp(raw_daily.get("date"), 10),
            "lessons_completed": _clean_int(raw_daily.get("lessons_completed"), 0, 0, 100000),
            "target": _clean_int(raw_daily.get("target"), DAILY_GOAL, 1, 20),
        }
    base["active_lesson"] = _clean_active_lesson(
        raw.get("active_lesson"), code, catalog, by_id
    )
    base["version"] = COURSE_VERSION
    base["target"] = code
    return base


def normalize_language_state(
    raw: Any,
    catalog: Any = None,
    known_codes: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Return a bounded, clean copy of saved language progress.

    Older single-course Spanish state (records, skills, history, active_lesson,
    daily and target at the top level) is migrated into ``courses["es"]``.
    Courses for optional packs stay saved while the pack is not installed or
    its pack file is missing, so removing and reinstalling a pack keeps
    progress.  Malformed junk codes are dropped.
    """
    base = _empty_state()
    if not isinstance(raw, Mapping):
        return base
    catalog = _catalog_or_default(catalog)
    if known_codes is None:
        known_codes = language_packs.known_codes()
    known = set(catalog.codes()) | {
        str(code).strip().lower() for code in known_codes if isinstance(code, str)
    }
    legacy_keys = ("records", "skills", "history", "active_lesson", "daily", "target")
    has_courses = isinstance(raw.get("courses"), Mapping)
    if not has_courses and any(key in raw for key in legacy_keys):
        raw_courses: Mapping[str, Any] = {"es": raw}
        selected = "es"
    else:
        raw_courses = raw.get("courses") if has_courses else {}
        selected = str(raw.get("selected") or DEFAULT_LANGUAGE).strip().lower()
    if selected not in known:
        selected = DEFAULT_LANGUAGE
    ordered = list(catalog.codes())
    for code in sorted(
        str(key).strip().lower() for key in raw_courses if isinstance(key, str)
    ):
        if code in ordered:
            continue
        if code in known or _PACK_CODE_RE.match(code):
            ordered.append(code)
    for code in ordered:
        if code in raw_courses and isinstance(raw_courses.get(code), Mapping):
            base["courses"][code] = _normalize_course(raw_courses[code], code, catalog)
    raw_base = str(raw.get("base") or "").strip().lower()
    if raw_base and _PACK_CODE_RE.match(raw_base) and (not known or raw_base in known or raw_base == "en"):
        base["base"] = raw_base
    base["selected"] = selected
    return base


def _rotate(items: Sequence[Any], seed: int) -> List[Any]:
    values = list(items)
    if not values:
        return values
    start = abs(int(seed)) % len(values)
    return values[start:] + values[:start]


def _distractors(
    phrase: Dict[str, Any], pool: Sequence[Dict[str, Any]], key: str, count: int
) -> List[Dict[str, Any]]:
    same = [
        item
        for item in pool
        if item["id"] != phrase["id"] and item["group"] == phrase["group"]
    ]
    other = [item for item in pool if item["id"] != phrase["id"] and item["group"] != phrase["group"]]
    picked: List[Dict[str, Any]] = []
    seen = {phrase[key]}
    for bucket in (same, other):
        for item in bucket:
            if item[key] in seen:
                continue
            picked.append(item)
            seen.add(item[key])
            if len(picked) >= count:
                return picked
    return picked


def _base_label(base: str, catalog: Any = None) -> str:
    key = str(base or "en").strip().lower() or "en"
    if key == "en":
        return "English"
    if key == "es":
        return "Spanish"
    info = _catalog_or_default(catalog).base_info(key) if catalog is not None else None
    return str((info or {}).get("name") or key.upper())


def _build_step(
    phrase: Dict[str, Any],
    skill: str,
    index: int,
    pool: Sequence[Dict[str, Any]],
    code: str = DEFAULT_LANGUAGE,
    catalog: Any = None,
    base: str = SOURCE_LANGUAGE,
) -> Dict[str, Any]:
    name = _language_name(code, catalog)
    base_key = str(base or SOURCE_LANGUAGE).strip().lower() or SOURCE_LANGUAGE
    base_name = _base_label(base_key, catalog)
    base_text = str(phrase.get("base_text") or phrase.get("en") or "")
    english_end = "" if base_text.endswith((".", "?", "!", "…")) else "."
    explanation = "%s = %s%s Pronunciation: %s." % (
        phrase["target"],
        base_text,
        english_end,
        phrase["say"],
    )
    if phrase.get("note"):
        explanation += " " + phrase["note"]
    step: Dict[str, Any] = {
        "id": "step-%d" % (index + 1),
        "type": "language",
        "skill": skill,
        "phrase_id": phrase["id"],
        "group": phrase["group"],
        "prompt": "",
        "source_text": base_text,
        "target_text": phrase["target"],
        "audio_text": "",
        "say": phrase["say"],
        "options": [],
        "answer": "",
        "hint": "",
        "explanation": explanation,
        "self_check": False,
        "xp": 10,
        "mesh_bytes": phrase["mesh_bytes"],
        "mesh_limit_bytes": MESH_MAX_BYTES,
        "base_language": base_key,
    }
    seed = PHRASE_ORDER.get(phrase["id"], 0) * 7 + index
    if skill == "reading":
        field = "en" if base_key == "en" else "base_text"
        step["prompt"] = "Choose the %s meaning of the %s phrase." % (base_name, name)
        others = _distractors(phrase, pool, field, 3)
        step["options"] = _rotate([item.get(field, item.get("en", "")) for item in [phrase] + others], seed)
        step["answer"] = phrase.get(field, base_text)
        step["hint"] = "Read the %s words and pick the closest %s meaning." % (name, base_name)
    elif skill == "listening":
        step["prompt"] = "Listen and choose the %s phrase you heard." % name
        step["audio_text"] = phrase["target"]
        step["target_text"] = phrase["target"]
        others = _distractors(phrase, pool, "target", 3)
        step["options"] = _rotate([item["target"] for item in [phrase] + others], seed)
        step["answer"] = phrase["target"]
        step["hint"] = "No audio? Read the pronunciation guide: %s" % phrase["say"]
    elif skill == "writing":
        step["prompt"] = "Write this in %s." % name
        step["source_text"] = base_text
        step["target_text"] = phrase["target"]
        step["answer"] = phrase["target"]
        step["hint"] = (
            "Type the %s phrase. Accents and punctuation are accepted gently. "
            "It fits in one mesh text (%d/%d UTF-8 bytes)."
            % (name, phrase["mesh_bytes"], MESH_MAX_BYTES)
        )
    else:
        step["prompt"] = "Say this aloud in %s. Then check yourself." % name
        step["source_text"] = base_text
        step["target_text"] = phrase["target"]
        step["answer"] = phrase["target"]
        step["self_check"] = True
        step["hint"] = "Say the whole phrase aloud, then press Show phrase to compare."
        step["explanation"] += " Speaking is a self-check; speech recognition is not available offline."
    return step


class LanguageCourse:
    """Daily phrase drills, spaced repetition and local mastery for many languages."""

    def __init__(
        self,
        store: Any,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.clock = clock or time.time
        if hasattr(store, "load") and hasattr(store, "save"):
            self.store = store
            root = getattr(store, "root", None)
            self.workspace_root = (
                Path(root).expanduser() if root is not None else Path.cwd()
            )
        else:
            self.store = LearningStore(Path(store), clock=self.clock)
            self.workspace_root = Path(store).expanduser()
        self._catalog_cache: Optional[Tuple[Any, Any]] = None

    def catalog(self) -> Any:
        """Return the catalog for the packs installed in this workspace."""
        fingerprint = language_packs.installed_fingerprint(self.workspace_root)
        cached = self._catalog_cache
        if cached is not None and cached[0] == fingerprint:
            return cached[1]
        current = language_catalog.build_catalog(self.workspace_root)
        self._catalog_cache = (fingerprint, current)
        return current

    # -- state -----------------------------------------------------------
    def _load(self) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        state = self.store.load()
        current = self.catalog()
        language = normalize_language_state(
            state.get("language"),
            catalog=current,
            known_codes=language_packs.known_codes(self.workspace_root),
        )
        return state, language

    def _save(self, state: Dict[str, Any], language: Dict[str, Any]) -> None:
        state["language"] = language
        self.store.save(state)

    @staticmethod
    def _existing_course(language: Mapping[str, Any], code: str) -> Optional[Dict[str, Any]]:
        courses = language.get("courses")
        if not isinstance(courses, Mapping):
            return None
        course = courses.get(code)
        return course if isinstance(course, dict) else None

    @staticmethod
    def _ensure_course(language: Dict[str, Any], code: str) -> Dict[str, Any]:
        courses = language.get("courses")
        if not isinstance(courses, dict):
            courses = {}
            language["courses"] = courses
        course = courses.get(code)
        if not isinstance(course, dict):
            course = _empty_course(code)
            courses[code] = course
        return course

    # -- read models -----------------------------------------------------
    def _rows(
        self,
        course: Mapping[str, Any],
        code: str,
        now: float,
        catalog: Any = None,
        base: str = SOURCE_LANGUAGE,
    ) -> List[Dict[str, Any]]:
        records = course.get("records") or {}
        rows: List[Dict[str, Any]] = []
        current = _catalog_or_default(catalog)
        source_rows = (
            current.pair_rows(code, base)
            if current.has(code)
            else phrases_for(code, current)
        )
        for order, phrase in enumerate(source_rows):
            record = records.get(phrase["id"]) if isinstance(records, Mapping) else None
            record = record if isinstance(record, Mapping) else {}
            mastery = _clean_float(record.get("mastery"), 0.0, 1.0)
            attempts = _clean_int(record.get("attempts"), 0, 0, 100000)
            due_at = _parse_review_time(record.get("next_review"))
            due = bool(attempts > 0 and due_at is not None and due_at <= now)
            if attempts == 0 and mastery <= 0:
                status = "new"
            elif due:
                status = "due"
            elif mastery >= MASTERY_THRESHOLD:
                status = "mastered"
            else:
                status = "learning"
            row = dict(phrase)
            row.update(
                {
                    "path_order": order,
                    "mastery": mastery,
                    "mastery_percent": round(mastery * 100.0, 1),
                    "status": status,
                    "status_label": STATUS_LABELS[status]["en"],
                    "status_label_es": STATUS_LABELS[status]["es"],
                    "due": due,
                    "due_at": due_at,
                    "next_review": str(record.get("next_review") or ""),
                    "interval_days": _clean_int(record.get("interval_days"), 0, 0, 3650),
                    "attempts": attempts,
                    "correct": _clean_int(record.get("correct"), 0, 0, 100000),
                    "wrong": _clean_int(record.get("wrong"), 0, 0, 100000),
                    "last_seen": str(record.get("last_seen") or ""),
                    "last_result": str(record.get("last_result") or ""),
                }
            )
            rows.append(row)
        return rows

    @staticmethod
    def _group_summaries(rows: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
        summaries: List[Dict[str, Any]] = []
        for group in GROUPS:
            group_rows = [row for row in rows if row["group"] == group["id"]]
            total = len(group_rows)
            mastery_sum = sum(float(row["mastery"]) for row in group_rows)
            summaries.append(
                {
                    "id": group["id"],
                    "label": group["label"],
                    "label_es": group["label_es"],
                    "categories": list(group["categories"]),
                    "total": total,
                    "new": sum(1 for row in group_rows if row["status"] == "new"),
                    "learning": sum(1 for row in group_rows if row["status"] == "learning"),
                    "mastered": sum(
                        1 for row in group_rows if row["status"] == "mastered"
                    ),
                    "due": sum(1 for row in group_rows if row["status"] == "due"),
                    "touched": sum(
                        1 for row in group_rows if int(row["attempts"]) > 0
                    ),
                    "percent": round(100.0 * mastery_sum / total, 1) if total else 0.0,
                }
            )
        return summaries

    def _progress_summary(
        self,
        state: Mapping[str, Any],
        language: Mapping[str, Any],
        course: Mapping[str, Any],
        code: str,
        now: float,
        catalog: Any = None,
        base: str = SOURCE_LANGUAGE,
    ) -> Dict[str, Any]:
        progress = state.get("progress") if isinstance(state.get("progress"), Mapping) else {}
        rows = self._rows(course, code, now, catalog, base)
        xp = _clean_int(progress.get("xp"), 0, 0, 10_000_000)
        level = _level_for_xp(xp)
        today = _today(self.clock)
        daily_raw = course.get("daily") or {}
        daily_done = (
            _clean_int(daily_raw.get("lessons_completed"), 0, 0, 1000)
            if str(daily_raw.get("date") or "") == today
            else 0
        )
        target = _clean_int(daily_raw.get("target"), DAILY_GOAL, 1, 20)
        return {
            "language": code,
            "xp": xp,
            "level": level,
            "level_title": _level_title(level),
            "next_level_xp": level * LEVEL_XP,
            "streak_days": _clean_int(progress.get("streak_days"), 0, 0, 100000),
            "streak_grace_remaining": _clean_int(
                progress.get("streak_grace_remaining"), 0, 0, 1
            ),
            "completed_lessons": _clean_int(
                progress.get("completed_lessons"), 0, 0, 1000000
            ),
            "mastered": sum(1 for row in rows if row["status"] == "mastered"),
            "due": sum(1 for row in rows if row["due"]),
            "total": len(rows),
            "daily": {
                "date": today,
                "lessons_completed": daily_done,
                "target": target,
                "done_today": daily_done >= target,
            },
            "language_lessons": len(course.get("history") or []),
        }

    def _languages_payload(
        self, language: Mapping[str, Any], now: float, catalog: Any = None
    ) -> List[Dict[str, Any]]:
        current = _catalog_or_default(catalog)
        out: List[Dict[str, Any]] = []
        total_book = len(phrasebook.PHRASES)
        for info in current.entries.values():
            code = str(info["code"])
            course = self._existing_course(language, code) or _empty_course(code)
            base_for_rows = SOURCE_LANGUAGE
            if code == SOURCE_LANGUAGE:
                for candidate in ("es",) + current.base_codes():
                    if candidate != code and current.has(candidate):
                        base_for_rows = candidate
                        break
            rows = self._rows(course, code, now, current, base_for_rows)
            count = len(phrases_for(code, current))
            out.append(
                {
                    "code": code,
                    "name": str(info["name"]),
                    "native_name": str(info["native_name"]),
                    "direction": str(info.get("direction") or "ltr"),
                    "phrase_count": count,
                    "phrasebook_total": total_book,
                    "missing": max(0, total_book - count),
                    "coverage_percent": round(100.0 * count / total_book, 1) if total_book else 0.0,
                    "mastered": sum(1 for row in rows if row["status"] == "mastered"),
                    "due": sum(1 for row in rows if row["due"]),
                    "content_status": str(info.get("content_status") or ""),
                    "review_note": str(info.get("review_note") or ""),
                    "is_core": bool(info.get("is_core")),
                    "tiers_available": list(info.get("tiers_available") or [1]),
                }
            )
        return out

    def _profile_for_life_first(self, state: Mapping[str, Any]) -> Dict[str, Any]:
        profile: Dict[str, Any] = {}
        for key in ("profile", "owner_profile"):
            raw = state.get(key)
            if isinstance(raw, Mapping):
                profile.update(copy.deepcopy(dict(raw)))
        try:
            from .system_profile import SystemProfileStore

            stored = SystemProfileStore(self.workspace_root).load()
            prefs = stored.get("preferences") if isinstance(stored, Mapping) else None
            if isinstance(prefs, Mapping):
                for key, value in prefs.items():
                    if not profile.get(key) and value not in (None, "", [], {}):
                        profile[key] = copy.deepcopy(value)
        except Exception:
            pass
        return profile

    def _tier_report(self, code: str) -> Optional[Dict[str, Any]]:
        try:
            for item in language_packs.coverage_report(self.workspace_root):
                if item.get("code") == code:
                    out = copy.deepcopy(item)
                    out["reached"] = list(out.get("tiers_reached") or [])
                    return out
        except Exception:
            return None
        return None

    def _resolve_context(
        self,
        current: language_catalog.Catalog,
        lang_state: Mapping[str, Any],
        requested_language: Any = None,
        requested_base: Any = None,
    ) -> Tuple[str, Dict[str, Any], str, Dict[str, Any]]:
        requested = str(requested_language or "").strip().lower()
        if requested:
            info = require_language(requested, current)
            code = str(info["code"])
        else:
            stored_selected = str(lang_state.get("selected") or "")
            codes = current.codes()
            if not codes:
                raise LearningError("no language pack is installed; install an optional pack first")
            code = stored_selected if current.has(stored_selected) else codes[0]
            info = current.info(code)
            assert info is not None
            code = str(info["code"])
        bases = list(current.base_codes())
        requested_base_key = str(requested_base or "").strip().lower()
        if requested_base_key and requested_base_key not in bases:
            raise LearningError(
                "unknown base language: %s; choose one of: %s"
                % (requested_base_key, ", ".join(bases))
            )
        stored_base = str(lang_state.get("base") or "").strip().lower()
        install_base = str(language_packs.get_install_language(self.workspace_root) or "en").strip().lower()
        base = ""
        for candidate in (requested_base_key, stored_base, install_base, "en"):
            if candidate and candidate in bases:
                base = candidate
                break
        if not base:
            base = bases[0]
        if base == code and len(bases) > 1:
            fallback = [item for item in ("es", "en") if item in bases and item != code]
            fallback += [item for item in bases if item != code]
            base = fallback[0]
        base_info = current.base_info(base) or {"code": base, "name": base, "direction": "ltr"}
        return code, info, base, base_info

    def _units_for_base(
        self, code: str, current: Any, unit_rows: Mapping[str, Any]
    ) -> List[Dict[str, Any]]:
        raw_units = copy.deepcopy(_units_for(code, current))
        units: List[Dict[str, Any]] = []
        for unit in raw_units:
            lessons: List[Dict[str, Any]] = []
            for lesson in unit.get("lessons") or []:
                ids = [ident for ident in lesson.get("phrase_ids") or [] if ident in unit_rows]
                if not ids:
                    continue
                lesson["phrase_ids"] = ids
                rows = [unit_rows[ident] for ident in ids]
                lesson["mastered"] = sum(1 for row in rows if row["status"] == "mastered")
                lesson["due"] = sum(1 for row in rows if row["due"])
                lesson["started"] = any(int(row["attempts"]) > 0 for row in rows)
                lessons.append(lesson)
            if not lessons:
                continue
            unit["lessons"] = lessons
            units.append(unit)
        return units

    def _empty_overview(
        self,
        state: Mapping[str, Any],
        lang_state: Mapping[str, Any],
        current: language_catalog.Catalog,
        base: str,
        base_info: Mapping[str, Any],
        now: float,
    ) -> Dict[str, Any]:
        install_base = language_packs.get_install_language(self.workspace_root)
        base_key = str(base or install_base or "en").strip().lower() or "en"
        base_info = current.base_info(base_key) or {
            "code": base_key,
            "name": _base_label(base_key, current),
            "direction": "ltr",
        }
        progress = state.get("progress") if isinstance(state.get("progress"), Mapping) else {}
        xp = _clean_int(progress.get("xp"), 0, 0, 10_000_000)
        level = _level_for_xp(xp)
        total_book = len(phrasebook.PHRASES)
        return {
            "ok": True,
            "version": COURSE_VERSION,
            "selected_language": "",
            "base_language": base_key,
            "base_language_name": str(base_info.get("name") or _base_label(base_key, current)),
            "base_languages": [
                {
                    "code": item,
                    "name": str((current.base_info(item) or {}).get("name") or _base_label(item, current)),
                    "native_name": str((current.base_info(item) or {}).get("native_name") or ""),
                    "direction": str((current.base_info(item) or {}).get("direction") or "ltr"),
                }
                for item in current.base_codes()
            ],
            "course": None,
            "languages": [],
            "phrasebook": {
                "phrases": 0,
                "total": total_book,
                "missing": total_book,
                "missing_ids": [item["id"] for item in phrasebook.PHRASES],
                "content_status": "no-pack-installed",
                "review_note": "No optional language pack is installed yet.",
                "reviewed_at": "",
                "safety_line": phrasebook.SAFETY_LINE,
                "categories": phrasebook.categories("en"),
            },
            "groups": [],
            "units": [],
            "mastery": {
                "total": 0, "new": 0, "learning": 0, "mastered": 0,
                "due": 0, "touched": 0, "percent": 0.0,
            },
            "daily": {
                "date": _today(self.clock), "lessons_completed": 0,
                "target": DAILY_GOAL, "done_today": False,
            },
            "progress": {
                "language": "", "xp": xp, "level": level,
                "level_title": _level_title(level), "next_level_xp": level * LEVEL_XP,
                "streak_days": _clean_int(progress.get("streak_days"), 0, 0, 100000),
                "streak_grace_remaining": _clean_int(progress.get("streak_grace_remaining"), 0, 0, 1),
                "completed_lessons": _clean_int(progress.get("completed_lessons"), 0, 0, 1000000),
                "mastered": 0, "due": 0, "total": 0,
                "daily": {
                    "date": _today(self.clock), "lessons_completed": 0,
                    "target": DAILY_GOAL, "done_today": False,
                },
                "language_lessons": 0,
            },
            "skills": {},
            "records": [],
            "active_lesson": None,
            "life_first": None,
            "scenarios": None,
            "pair": None,
            "pairs": [],
            "tiers_report": None,
            "scout": {
                "guide": "Scout",
                "language": base_key,
                "target_language": "",
                "voice": "warm-witty-supportive",
                "instruction_language": base_key,
                "note": "Install a language pack to start. Scout guides in your base language and teaches the target language.",
            },
            "honesty": {
                "offline": True,
                "language": "",
                "language_name": "",
                "flags": [],
                "note": "Voice playback, speech recognition and model translation are unverified on a real phone for every language.",
            },
            "mesh_text": {"fits": True, "note": "No language pack is installed yet."},
            "language_packs": language_packs.describe(self.workspace_root),
            "empty": True,
            "privacy": "Offline text and local progress. No account, cloud service, model or telemetry.",
        }

    def overview(
        self, language: Any = None, base: Any = None
    ) -> Dict[str, Any]:
        state, lang_state = self._load()
        current = self.catalog()
        now = float(self.clock())
        if not current.codes():
            requested = str(language or "").strip().lower()
            if requested:
                require_language(requested, current)
            install_base = language_packs.get_install_language(self.workspace_root)
            base_key = str(base or lang_state.get("base") or install_base or "en").strip().lower() or "en"
            if str(base or "").strip() and base_key not in ("en", install_base):
                # Unknown base on an empty catalog is reported honestly as English fallback.
                base_key = "en"
            return self._empty_overview(
                state, lang_state, current, base_key, current.base_info(base_key) or {}, now
            )
        code, info, base_key, base_info = self._resolve_context(
            current, lang_state, language, base
        )
        stored_selected = str(lang_state.get("selected") or "")
        selected_out = stored_selected if current.has(stored_selected) else code
        name = str(info["name"])
        course = self._existing_course(lang_state, code) or _empty_course(code)
        rows = self._rows(course, code, now, current, base_key)
        groups = self._group_summaries(rows)
        progress = self._progress_summary(
            state, lang_state, course, code, now, current, base_key
        )
        total = len(rows)
        book_total = len(phrasebook.PHRASES)
        mastered = sum(1 for row in rows if row["status"] == "mastered")
        due = sum(1 for row in rows if row["due"])
        learning = sum(1 for row in rows if row["status"] == "learning")
        new = sum(1 for row in rows if row["status"] == "new")
        unit_rows = {row["id"]: row for row in rows}
        units = self._units_for_base(code, current, unit_rows)
        raw_skills = course.get("skills") or {}
        skills: Dict[str, Any] = {}
        for skill in SKILLS:
            row = raw_skills.get(skill) if isinstance(raw_skills, Mapping) else None
            row = row if isinstance(row, Mapping) else {}
            skills[skill] = {
                "label": SKILL_LABELS[skill]["en"],
                "label_es": SKILL_LABELS[skill]["es"],
                "attempts": _clean_int(row.get("attempts"), 0, 0, 1000000),
                "correct": _clean_int(row.get("correct"), 0, 0, 1000000),
                "wrong": _clean_int(row.get("wrong"), 0, 0, 1000000),
            }
        honesty = honesty_payload(code, current, base_key)
        active = course.get("active_lesson")
        active_out = None
        if isinstance(active, Mapping):
            active_out = copy.deepcopy(active)
            if isinstance(active_out.get("lesson"), Mapping):
                lesson_base = str(active_out["lesson"].get("base_language") or base_key)
                active_out["lesson"].setdefault("direction", str(info.get("direction") or "ltr"))
                active_out["lesson"]["honesty"] = honesty_payload(code, current, lesson_base)
                active_out["lesson"]["mesh_text"] = _mesh_summary(code, current)
                active_out["lesson"]["phrasebook_reviewed_at"] = (
                    phrasebook.REVIEWED_AT if code in ("es", "en") else ""
                )
        profile = self._profile_for_life_first(state)
        life_first = language_life.build_life_first(profile, rows, code, base_key)
        scenarios = language_scenarios.build_scenarios(rows, code, base_key)
        pair = current.pair_status(base_key, code)
        pair["target_direction"] = str(info.get("direction") or "ltr")
        tiers_report = self._tier_report(code)
        categories = phrasebook.categories("en")
        if code == "es":
            subtitle = (
                "Short offline lessons from the verified emergency phrasebook: "
                "emergency, medical, travel and safety phrases."
            )
        elif code == "en":
            subtitle = (
                "Short offline lessons from the English source phrases in the human-written "
                "phrasebook: emergency, medical, travel and safety phrases shared with Spanish."
            )
        else:
            subtitle = (
                "Short offline %s starter lessons from the OffGrid phrasebook: "
                "emergency, medical, travel and safety phrases (%d of %d phrases)."
                % (name, total, book_total)
            )
        missing_ids = current.missing_ids(
            code, tuple(item["id"] for item in phrasebook.PHRASES)
        )
        reviewed_at = phrasebook.REVIEWED_AT if code in ("es", "en") else ""
        base_languages = [
            {
                "code": item,
                "name": str((current.base_info(item) or {}).get("name") or _base_label(item, current)),
                "native_name": str((current.base_info(item) or {}).get("native_name") or ""),
                "direction": str((current.base_info(item) or {}).get("direction") or "ltr"),
            }
            for item in current.base_codes()
        ]
        return {
            "ok": True,
            "version": COURSE_VERSION,
            "selected_language": selected_out,
            "language": code,
            "base_language": base_key,
            "base_language_name": str(base_info.get("name") or _base_label(base_key, current)),
            "base_languages": base_languages,
            "course": {
                "id": "%s-phrasebook" % code,
                "title": "%s phrase drills" % name,
                "subtitle": subtitle,
                "source_language": base_key,
                "base_language": base_key,
                "base_language_name": str(base_info.get("name") or _base_label(base_key, current)),
                "base_direction": str(base_info.get("direction") or "ltr"),
                "target_language": code,
                "target_language_name": name,
                "native_name": str(info["native_name"]),
                "direction": str(info.get("direction") or "ltr"),
                "content_status": str(info.get("content_status") or ""),
                "review_note": str(info.get("review_note") or ""),
                "is_core": False,
                "tiers_available": list(info.get("tiers_available") or [1]),
                "tiers": copy.deepcopy(info.get("tiers") or []),
                "phrasebook_version": phrasebook.PHRASEBOOK_VERSION,
                "phrasebook_reviewed_at": reviewed_at,
                "pair_status": pair.get("status"),
            },
            "languages": self._languages_payload(lang_state, now, current),
            "phrasebook": {
                "phrases": total,
                "total": book_total,
                "missing": len(missing_ids),
                "missing_ids": missing_ids,
                "content_status": str(info.get("content_status") or ""),
                "review_note": str(info.get("review_note") or ""),
                "reviewed_at": reviewed_at,
                "safety_line": phrasebook.SAFETY_LINE,
                "categories": categories,
            },
            "groups": groups,
            "units": units,
            "mastery": {
                "total": total,
                "new": new,
                "learning": learning,
                "mastered": mastered,
                "due": due,
                "touched": total - new,
                "percent": round(
                    100.0 * sum(float(row["mastery"]) for row in rows) / total, 1
                )
                if total
                else 0.0,
            },
            "daily": progress["daily"],
            "progress": progress,
            "skills": skills,
            "records": rows,
            "active_lesson": active_out,
            "life_first": life_first,
            "scenarios": scenarios,
            "pair": pair,
            "pairs": current.pair_summary(),
            "tiers_report": tiers_report,
            "scout": {
                "guide": "Scout",
                "language": base_key,
                "target_language": code,
                "voice": "warm-witty-supportive",
                "instruction_language": base_key,
                "pose": life_first.get("scout_pose"),
                "note": "Scout guides in the base language and teaches the target language. Voice playback is unverified on a real phone.",
            },
            "honesty": honesty,
            "mesh_text": _mesh_summary(code, current),
            "language_packs": language_packs.describe(self.workspace_root),
            "privacy": "Offline text and local progress. No account, cloud service, model or telemetry.",
        }

    def active_lesson(self, language: Any = None) -> Optional[Dict[str, Any]]:
        _state, lang_state = self._load()
        current = self.catalog()
        if not current.codes():
            return None
        requested = str(language or "").strip().lower()
        codes: List[str] = []
        if requested:
            codes = [require_language(requested, current)["code"]]
        else:
            selected = str(lang_state.get("selected") or "")
            if not current.has(selected):
                selected = current.codes()[0]
            codes = [selected] + [code for code in current.codes() if code != selected]
        for code in codes:
            course = self._existing_course(lang_state, code)
            if course is None:
                continue
            active = course.get("active_lesson")
            if not isinstance(active, Mapping):
                continue
            out = copy.deepcopy(dict(active))
            lesson = out.get("lesson")
            if isinstance(lesson, dict):
                lesson_base = str(lesson.get("base_language") or lang_state.get("base") or "en")
                lesson.setdefault(
                    "direction",
                    str((current.info(code) or {}).get("direction") or "ltr"),
                )
                lesson["honesty"] = honesty_payload(code, current, lesson_base)
                lesson["mesh_text"] = _mesh_summary(code, current)
                lesson["phrasebook_reviewed_at"] = (
                    phrasebook.REVIEWED_AT if code in ("es", "en") else ""
                )
            return out
        return None

    # -- lesson selection ------------------------------------------------
    def _select(
        self,
        rows: Sequence[Mapping[str, Any]],
        mode: str,
        limit: int,
        priority_ids: Optional[Sequence[str]] = None,
    ) -> List[Dict[str, Any]]:
        rank = (
            {str(ident): index for index, ident in enumerate(priority_ids or ())}
            if priority_ids
            else {}
        )

        def path_key(row: Mapping[str, Any]) -> Any:
            return (rank.get(str(row["id"]), 9999), int(row["path_order"]))

        ordered = sorted(rows, key=path_key)
        due = sorted(
            [row for row in ordered if row["due"]],
            key=lambda row: (row["due_at"] or 0.0, path_key(row)),
        )
        new = [row for row in ordered if int(row["attempts"]) == 0]
        seen = sorted(
            [row for row in ordered if int(row["attempts"]) > 0 and not row["due"]],
            key=lambda row: (
                float(row["mastery"]),
                str(row["last_seen"] or ""),
                path_key(row),
            ),
        )
        if mode == "review":
            picked = due[:limit]
            if not picked:
                raise LearningError(
                    "no phrases are due for review yet; start a daily lesson first"
                )
            return picked
        picked: List[Dict[str, Any]] = []
        picked_ids = set()
        for bucket in (due, new, seen):
            for row in bucket:
                if len(picked) >= limit:
                    break
                if row["id"] in picked_ids:
                    continue
                picked.append(dict(row))
                picked_ids.add(row["id"])
        if not picked:
            for row in sorted(
                ordered,
                key=lambda row: (
                    float(row["mastery"]),
                    str(row["last_seen"] or ""),
                    path_key(row),
                ),
            )[:limit]:
                picked.append(dict(row))
        return picked[:limit]

    def _scenario_step(
        self,
        scenario: Mapping[str, Any],
        turn: Mapping[str, Any],
        index: int,
        pool: Sequence[Mapping[str, Any]],
        code: str,
        catalog: Any,
        base_key: str,
    ) -> Optional[Dict[str, Any]]:
        phrase = next(
            (row for row in pool if row["id"] == turn.get("phrase_id")), None
        )
        if phrase is None:
            return None
        name = _language_name(code, catalog)
        base_name = _base_label(base_key, catalog)
        npc = str(turn.get("npc") or "")
        base_text = str(turn.get("base_text") or phrase.get("base_text") or "")
        explanation = "%s = %s Pronunciation: %s." % (
            phrase["target"], base_text, phrase["say"]
        )
        others = _distractors(phrase, pool, "target", 3)
        seed = PHRASE_ORDER.get(phrase["id"], 0) * 7 + index
        return {
            "id": "step-%d" % (index + 1),
            "type": "language",
            "skill": "reading",
            "phrase_id": phrase["id"],
            "group": phrase["group"],
            "prompt": (
                "Role-play: %s. You are %s. %s Role-play your side in %s and "
                "choose what you say."
                % (
                    scenario.get("title") or "Scenario",
                    scenario.get("learner_role") or "yourself",
                    npc,
                    name,
                )
            ),
            "source_text": npc,
            "target_text": npc,
            "audio_text": "",
            "say": phrase["say"],
            "options": _rotate(
                [item["target"] for item in [phrase] + others], seed
            ),
            "answer": phrase["target"],
            "hint": "Choose the %s phrase that answers %s in this role-play."
            % (name, base_name),
            "explanation": explanation,
            "self_check": False,
            "xp": 10,
            "mesh_bytes": phrase["mesh_bytes"],
            "mesh_limit_bytes": MESH_MAX_BYTES,
            "base_language": base_key,
            "npc_text": npc,
            "npc_role": scenario.get("npc_role") or "",
            "learner_role": scenario.get("learner_role") or "",
            "npc_language": str(scenario.get("script_language") or "en"),
            "npc_fallback": bool(scenario.get("script_fallback")),
            "register": scenario.get("register") or "",
        }

    def start_lesson(
        self,
        mode: Any = "daily",
        group: Any = "",
        limit: Any = None,
        language: Any = None,
        base: Any = None,
        scenario: Any = None,
    ) -> Dict[str, Any]:
        mode_key = str(mode or "daily").strip().lower()
        if mode_key not in ("daily", "review", "group", "life_first", "scenario"):
            raise LearningError(
                "mode must be daily, review, group, life_first or scenario"
            )
        group_key = str(group or "").strip().lower()
        group_info: Optional[Dict[str, Any]] = None
        if mode_key == "group":
            group_info = next((item for item in GROUPS if item["id"] == group_key), None)
            if group_info is None:
                known = ", ".join(item["id"] for item in GROUPS)
                raise LearningError("unknown phrase group; choose one of: " + known)
        elif group_key and mode_key != "life_first":
            raise LearningError("group is only used with mode=group")
        if limit is None:
            step_limit = {
                "daily": DAILY_TARGET,
                "review": REVIEW_LIMIT,
                "group": DAILY_TARGET,
                "life_first": DAILY_TARGET,
                "scenario": MAX_LESSON_STEPS,
            }[mode_key]
        else:
            if isinstance(limit, bool) or not isinstance(limit, int):
                raise LearningError("limit must be a whole number between 1 and 8")
            if limit < 1 or limit > MAX_LESSON_STEPS:
                raise LearningError("limit must be between 1 and 8")
            step_limit = limit
        state, lang_state = self._load()
        current = self.catalog()
        if not current.codes():
            raise LearningError("no language pack is installed; install an optional pack first")
        code, info, base_key, base_info = self._resolve_context(
            current, lang_state, language, base
        )
        if base_key == code:
            raise LearningError(
                "base and target languages are the same; choose a different base "
                "language or add another pack to learn this one"
            )
        name = str(info["name"])
        course = self._ensure_course(lang_state, code)
        now = float(self.clock())
        rows = self._rows(course, code, now, current, base_key)
        lesson_id = "language-" + uuid.uuid4().hex[:12]
        lesson: Dict[str, Any]
        if mode_key == "scenario":
            scenario_id = str(scenario or "").strip()
            if not scenario_id:
                raise LearningError("scenario is required for mode=scenario")
            scenario_data = language_scenarios.scenario_by_id(
                rows, scenario_id, code, base_key
            )
            if scenario_data is None:
                raise LearningError(
                    "this scenario is not available for this language pack yet"
                )
            turns = list(scenario_data.get("turns") or [])[:step_limit]
            if not turns:
                raise LearningError("this scenario has no turns")
            steps = []
            phrase_ids: List[str] = []
            for index, turn in enumerate(turns):
                step = self._scenario_step(
                    scenario_data, turn, index, rows, code, current, base_key
                )
                if step is not None:
                    steps.append(step)
                    phrase_ids.append(str(turn.get("phrase_id") or ""))
            if not steps:
                raise LearningError("this scenario has no available phrases")
            scenario_summary = {
                "id": scenario_data["id"],
                "register": scenario_data["register"],
                "title": scenario_data["title"],
                "summary": scenario_data["summary"],
                "learner_role": scenario_data["learner_role"],
                "npc_role": scenario_data["npc_role"],
                "scout_costume": scenario_data["scout_costume"],
                "scout_pose": scenario_data["scout_pose"],
                "script_language": str(scenario_data.get("script_language") or "en"),
                "script_fallback": bool(scenario_data.get("script_fallback")),
                "turn_count": len(steps),
                "phrase_ids": phrase_ids,
            }
            lesson = {
                "lesson_id": lesson_id,
                "kind": "language",
                "mode": "scenario",
                "group": "",
                "title": str(scenario_data.get("title") or "Role-play"),
                "subtitle": str(scenario_data.get("summary") or ""),
                "scenario": scenario_summary,
                "target_language": code,
                "base_language": base_key,
                "source_language": base_key,
                "base_language_name": str(base_info.get("name") or _base_label(base_key, current)),
                "base_direction": str(base_info.get("direction") or "ltr"),
                "direction": str(info.get("direction") or "ltr"),
                "phrase_ids": phrase_ids,
                "steps": steps,
                "total": len(steps),
                "xp_reward": sum(int(step.get("xp") or 0) for step in steps)
                + COMPLETION_BONUS_XP,
                "created_at": _now_iso(self.clock),
                "phrasebook_reviewed_at": (
                    phrasebook.REVIEWED_AT if code in ("es", "en") else ""
                ),
                "honesty": honesty_payload(code, current, base_key),
                "mesh_text": _mesh_summary(code, current),
            }
        else:
            pool = rows
            if group_info is not None:
                pool = [row for row in rows if row["group"] == group_info["id"]]
            priority_ids: Optional[Sequence[str]] = None
            if mode_key in ("life_first", "daily", "group"):
                profile = self._profile_for_life_first(state)
                life_first = language_life.build_life_first(
                    profile, rows, code, base_key
                )
                priority_ids = life_first.get("phrase_ids") or []
            selected = self._select(pool, mode_key, step_limit, priority_ids)
            if not selected:
                raise LearningError("no phrases are available for this lesson")
            by_id = {row["id"]: row for row in rows}
            steps = []
            for index, row in enumerate(selected):
                skill = SKILL_CYCLE[index % len(SKILL_CYCLE)]
                steps.append(
                    _build_step(
                        by_id[row["id"]],
                        skill,
                        index,
                        pool,
                        code,
                        current,
                        base_key,
                    )
                )
            if mode_key == "daily":
                title = "Daily %s lesson" % name
            elif mode_key == "review":
                title = "%s review drill" % name
            elif mode_key == "life_first":
                title = "Life First: %s" % name
            else:
                title = "%s practice" % (group_info or {}).get("label", name)
            reviewed_at = phrasebook.REVIEWED_AT if code in ("es", "en") else ""
            lesson = {
                "lesson_id": lesson_id,
                "kind": "language",
                "mode": mode_key,
                "group": (
                    "life_first"
                    if mode_key == "life_first"
                    else (group_key if group_info is not None else "")
                ),
                "title": title,
                "subtitle": (
                    "Offline drills from the phrasebook%s."
                    % ((" (reviewed %s)" % phrasebook.REVIEWED_AT) if code == "es" else "")
                ),
                "target_language": code,
                "base_language": base_key,
                "source_language": base_key,
                "base_language_name": str(base_info.get("name") or _base_label(base_key, current)),
                "base_direction": str(base_info.get("direction") or "ltr"),
                "direction": str(info.get("direction") or "ltr"),
                "phrase_ids": [row["id"] for row in selected],
                "steps": steps,
                "total": len(steps),
                "xp_reward": sum(int(step.get("xp") or 0) for step in steps)
                + COMPLETION_BONUS_XP,
                "created_at": _now_iso(self.clock),
                "phrasebook_reviewed_at": reviewed_at,
                "honesty": honesty_payload(code, current, base_key),
                "mesh_text": _mesh_summary(code, current),
            }
        active = {
            "lesson_id": lesson_id,
            "mode": mode_key,
            "group": str(lesson.get("group") or ""),
            "started_at": _now_iso(self.clock),
            "lesson": lesson,
            "answers": {},
            "completed": False,
            "completed_at": "",
            "xp_earned": 0,
            "wrong_attempts": 0,
        }
        course["active_lesson"] = active
        lang_state["courses"][code] = course
        lang_state["selected"] = code
        install_base = str(
            language_packs.get_install_language(self.workspace_root) or "en"
        ).strip().lower()
        if str(base or "").strip() or base_key == install_base:
            lang_state["base"] = base_key
        self._save(state, lang_state)
        out = copy.deepcopy(lesson)
        out["progress"] = self._progress_summary(
            state, lang_state, course, code, now, current, base_key
        )
        return out

    # -- grading ---------------------------------------------------------
    @staticmethod
    def _grade_choice(
        step: Mapping[str, Any], response: Any, language: str = DEFAULT_LANGUAGE
    ) -> Tuple[bool, str]:
        options = [str(item) for item in (step.get("options") or [])]
        answer = str(step.get("answer") or "")
        text = str(response or "").strip()
        if not text:
            return False, "Choose one of the options."
        if isinstance(response, (int, float)) and not isinstance(response, bool):
            index = int(response)
            if 0 <= index < len(options):
                text = options[index]
        elif len(text) == 1 and text.isalpha():
            index = ord(text.lower()) - ord("a")
            if 0 <= index < len(options):
                text = options[index]
        elif text.isdigit():
            index = int(text) - 1
            if 0 <= index < len(options):
                text = options[index]
        if _norm_text(text, language) == _norm_text(answer, language):
            return True, ""
        return False, "Not quite. Read the prompt again and try another option."

    @staticmethod
    def _grade_writing(
        step: Mapping[str, Any],
        response: Any,
        language: str = DEFAULT_LANGUAGE,
        catalog: Any = None,
    ) -> Tuple[bool, str, str]:
        raw = str(response or "").strip()
        target = str(step.get("answer") or "")
        name = _language_name(language, catalog)
        if not raw:
            return False, "Write the %s phrase first." % name, ""
        if raw == target:
            return True, "", ""
        if _norm_text(raw, language) == _norm_text(target, language):
            return True, "", "Exact spelling: %s" % target
        return False, "Not quite. Check the %s spelling and word order." % name, ""

    @staticmethod
    def _grade_speaking(
        step: Mapping[str, Any], response: Any, language: str = DEFAULT_LANGUAGE
    ) -> Tuple[bool, str, bool]:
        text = str(response or "").strip()
        norm = _norm_text(text, language)
        target = _norm_text(step.get("answer") or "", language)
        if not norm:
            return False, "Say the phrase aloud, then press I said it.", False
        if norm in ("yes", "said", "i said it", "done", "true", "si"):
            return True, "Recorded as a self-check.", True
        if target and norm == target:
            return True, "", False
        if norm in ("no", "try again", "false"):
            return False, "Not yet. Read the pronunciation guide and try again.", False
        return (
            False,
            "Say the phrase aloud, then press I said it, or type the phrase.",
            False,
        )

    # -- answer loop -----------------------------------------------------
    def answer(self, lesson_id: Any, step_index: Any, response: Any) -> Dict[str, Any]:
        if not isinstance(lesson_id, str) or not lesson_id.strip():
            raise LearningError("lesson_id is required")
        if isinstance(step_index, bool):
            raise LearningError("step_index must be a number")
        try:
            index = int(step_index)
        except (TypeError, ValueError):
            raise LearningError("step_index must be a number") from None
        if isinstance(response, (dict, list, tuple)):
            raise LearningError("answer must be text or a number")
        response_text = "" if response is None else str(response)
        if len(response_text) > 4000:
            raise LearningError("response is too long")
        if not response_text.strip():
            raise LearningError("write or choose an answer first")
        if len(response_text.encode("utf-8")) > MESH_MAX_BYTES:
            raise LearningError(
                "response is longer than a mesh text (%d UTF-8 bytes maximum)"
                % MESH_MAX_BYTES
            )
        state, language = self._load()
        current = self.catalog()
        courses = language.get("courses") if isinstance(language.get("courses"), Mapping) else {}
        code = ""
        course: Optional[Dict[str, Any]] = None
        active: Optional[Mapping[str, Any]] = None
        for candidate in current.codes():
            item = courses.get(candidate) if isinstance(courses, Mapping) else None
            if not isinstance(item, dict):
                continue
            raw_active = item.get("active_lesson")
            if isinstance(raw_active, Mapping) and raw_active.get("lesson_id") == lesson_id:
                code = candidate
                course = item
                active = raw_active
                break
        if course is None or active is None:
            raise LearningError("this lesson is not active; start a lesson first")
        lesson = active.get("lesson") or {}
        lesson_base = str(
            lesson.get("base_language") or language.get("base") or "en"
        ).strip().lower() or "en"
        steps = lesson.get("steps") or []
        if index < 0 or index >= len(steps):
            raise LearningError("step_index is out of range")
        step = steps[index]
        skill = str(step.get("skill") or "reading")
        phrase_id = str(step.get("phrase_id") or "")
        phrase = phrase_by_id(code, current).get(phrase_id)
        if phrase is None:
            raise LearningError("this lesson step has no phrase")
        answers = active.setdefault("answers", {})
        key = str(index)
        existing = answers.get(key) if isinstance(answers.get(key), Mapping) else None
        now = float(self.clock())
        stamp = _now_iso(self.clock)
        if existing and existing.get("correct"):
            rows = {
                row["id"]: row
                for row in self._rows(course, code, now, current, lesson_base)
            }
            return {
                "lesson_id": lesson_id,
                "step_index": index,
                "correct": True,
                "duplicate": True,
                "feedback": "You already completed this step.",
                "explanation": str(step.get("explanation") or ""),
                "hint": "",
                "accent_note": "",
                "self_reported": False,
                "xp_awarded": 0,
                "next_step": self._next_step(active, len(steps)),
                "completed": bool(active.get("completed")),
                "phrase": copy.deepcopy(rows.get(phrase_id)),
                "lesson": copy.deepcopy(lesson),
                "progress": self._progress_summary(
                    state, language, course, code, now, current, lesson_base
                ),
                "language": code,
            }
        prior_wrong = _clean_int((existing or {}).get("wrong"), 0, 0, 1000)
        accent_note = ""
        self_reported = False
        if skill in ("reading", "listening"):
            correct, feedback = self._grade_choice(step, response, code)
        elif skill == "writing":
            correct, feedback, accent_note = self._grade_writing(step, response, code, current)
        else:
            correct, feedback, self_reported = self._grade_speaking(step, response, code)
        records = course.setdefault("records", {})
        record = records.get(phrase_id)
        if not isinstance(record, dict):
            record = _new_record()
        old_mastery = _clean_float(record.get("mastery"), 0.0, 1.0)
        attempts = _clean_int(record.get("attempts"), 0, 0, 100000)
        correct_count = _clean_int(record.get("correct"), 0, 0, 100000)
        wrong_count = _clean_int(record.get("wrong"), 0, 0, 100000)
        skill_attempts = record.get("skill_attempts")
        if not isinstance(skill_attempts, dict):
            skill_attempts = {name: 0 for name in SKILLS}
        skill_correct = record.get("skill_correct")
        if not isinstance(skill_correct, dict):
            skill_correct = {name: 0 for name in SKILLS}
        skill_attempts[skill] = _clean_int(skill_attempts.get(skill), 0, 0, 100000) + 1
        if correct:
            skill_correct[skill] = _clean_int(skill_correct.get(skill), 0, 0, 100000) + 1
        xp_awarded = 0
        if correct:
            new_mastery = min(
                1.0,
                round(old_mastery + CORRECT_GAIN * (1.0 - old_mastery) + 0.05, 3),
            )
            interval = review_interval_days(new_mastery, 1 if prior_wrong else 0)
            next_review = _iso_at(now + interval * 86400.0)
            record.update(
                {
                    "attempts": attempts + 1,
                    "correct": correct_count + 1,
                    "mastery": new_mastery,
                    "last_result": "correct",
                    "last_seen": stamp,
                    "next_review": next_review,
                    "interval_days": interval,
                }
            )
            if not active.get("completed"):
                step_xp = _clean_int(step.get("xp"), 0, 0, 100)
                if step_xp:
                    active["xp_earned"] = _clean_int(
                        active.get("xp_earned"), 0, 0, 10000
                    ) + step_xp
                    state["progress"]["xp"] = _clean_int(
                        state["progress"].get("xp"), 0, 0, 10_000_000
                    ) + step_xp
                    xp_awarded += step_xp
            answers[key] = {
                "response": response_text[:400],
                "correct": True,
                "wrong": prior_wrong,
                "xp": xp_awarded,
                "answered_at": stamp,
            }
        else:
            new_mastery = max(0.0, round(old_mastery - WRONG_LOSS, 3))
            record.update(
                {
                    "mastery": new_mastery,
                    "attempts": attempts + 1,
                    "wrong": wrong_count + 1,
                    "last_result": "wrong",
                    "last_seen": stamp,
                    "next_review": _iso_at(now + 86400.0),
                    "interval_days": 1,
                }
            )
            active["wrong_attempts"] = _clean_int(
                active.get("wrong_attempts"), 0, 0, 10000
            ) + 1
            answers[key] = {
                "response": response_text[:400],
                "correct": False,
                "wrong": prior_wrong + 1,
                "xp": 0,
                "answered_at": stamp,
            }
        # Update the per-skill totals and the per-phrase record.
        record["skill_attempts"] = skill_attempts
        record["skill_correct"] = skill_correct
        records[phrase_id] = record
        course["records"] = records
        raw_skills = course.setdefault("skills", {})
        skill_row = raw_skills.setdefault(
            skill, {"attempts": 0, "correct": 0, "wrong": 0}
        )
        skill_row["attempts"] = _clean_int(skill_row.get("attempts"), 0, 0, 1000000) + 1
        if correct:
            skill_row["correct"] = _clean_int(skill_row.get("correct"), 0, 0, 1000000) + 1
        else:
            skill_row["wrong"] = _clean_int(skill_row.get("wrong"), 0, 0, 1000000) + 1
        result: Dict[str, Any] = {
            "lesson_id": lesson_id,
            "step_index": index,
            "correct": bool(correct),
            "duplicate": False,
            "feedback": "",
            "explanation": "",
            "hint": "",
            "accent_note": accent_note,
            "self_reported": bool(self_reported),
            "xp_awarded": xp_awarded,
            "next_step": None,
            "completed": False,
            "phrase": None,
            "lesson": None,
            "progress": None,
            "language": code,
        }
        total_steps = len(steps)
        if correct:
            result["feedback"] = "Correct. " + (
                "The final phrase is done." if index == total_steps - 1 else "Move to the next phrase."
            )
            result["explanation"] = str(step.get("explanation") or "")
            if accent_note:
                result["feedback"] = "Correct."
        else:
            result["feedback"] = feedback or "Not quite. Try again."
            if prior_wrong + 1 >= 2:
                result["explanation"] = str(step.get("explanation") or "")
                result["hint"] = str(step.get("hint") or "")
            else:
                result["hint"] = str(step.get("hint") or "")
        all_done = all(
            isinstance(answers.get(str(i)), Mapping) and answers[str(i)].get("correct")
            for i in range(total_steps)
        )
        if all_done and not active.get("completed"):
            active["completed"] = True
            active["completed_at"] = stamp
            bonus = COMPLETION_BONUS_XP
            state["progress"]["xp"] = _clean_int(
                state["progress"].get("xp"), 0, 0, 10_000_000
            ) + bonus
            active["xp_earned"] = _clean_int(active.get("xp_earned"), 0, 0, 10000) + bonus
            result["xp_awarded"] = _clean_int(result.get("xp_awarded"), 0, 0, 10000) + bonus
            state["progress"]["completed_lessons"] = _clean_int(
                state["progress"].get("completed_lessons"), 0, 0, 1000000
            ) + 1
            advance_streak(state["progress"], self.clock)
            today = _today(self.clock)
            daily = course.get("daily")
            if not isinstance(daily, dict) or daily.get("date") != today:
                daily = {"date": today, "lessons_completed": 0, "target": DAILY_GOAL}
            daily["lessons_completed"] = _clean_int(
                daily.get("lessons_completed"), 0, 0, 1000
            ) + 1
            daily["target"] = _clean_int(daily.get("target"), DAILY_GOAL, 1, 20)
            course["daily"] = daily
            history = course.get("history")
            if not isinstance(history, list):
                history = []
            history.append(
                {
                    "lesson_id": lesson_id,
                    "mode": str(active.get("mode") or "daily"),
                    "group": str(active.get("group") or ""),
                    "title": str(lesson.get("title") or "%s phrase lesson" % _language_name(code, current)),
                    "phrase_ids": list(lesson.get("phrase_ids") or []),
                    "steps": total_steps,
                    "xp": _clean_int(active.get("xp_earned"), 0, 0, 10000),
                    "wrong": _clean_int(active.get("wrong_attempts"), 0, 0, 1000),
                    "completed_at": stamp,
                }
            )
            course["history"] = history[-MAX_HISTORY:]
            result["feedback"] = "Lesson complete. " + result["feedback"]
        result["next_step"] = self._next_step(active, total_steps)
        result["completed"] = bool(active.get("completed"))
        rows = {
            row["id"]: row
            for row in self._rows(course, code, now, current, lesson_base)
        }
        result["phrase"] = copy.deepcopy(rows.get(phrase_id))
        lesson["honesty"] = honesty_payload(code, current, lesson_base)
        lesson["mesh_text"] = _mesh_summary(code, current)
        result["lesson"] = copy.deepcopy(lesson)
        result["progress"] = self._progress_summary(
            state, language, course, code, now, current, lesson_base
        )
        course["active_lesson"] = active
        language["courses"][code] = course
        self._save(state, language)
        return result

    @staticmethod
    def _next_step(active: Mapping[str, Any], total: int) -> Optional[int]:
        answers = active.get("answers") or {}
        for index in range(total):
            item = answers.get(str(index))
            if not isinstance(item, Mapping) or not item.get("correct"):
                return index
        return None


__all__ = [
    "ALL_PHRASES",
    "COURSE_VERSION",
    "DAILY_GOAL",
    "DAILY_TARGET",
    "DEFAULT_LANGUAGE",
    "GROUPS",
    "MESH_MAX_BYTES",
    "PHRASE_BY_ID",
    "SKILLS",
    "STATE_VERSION",
    "LanguageCourse",
    "honesty_payload",
    "normalize_language_state",
    "phrase_by_id",
    "phrases_for",
    "require_language",
]
