"""Offline Spanish phrase drills tied to the verified phrasebook.

The language lab uses the same 33 human-written English/Spanish phrase pairs
and pronunciation guides as :mod:`offgrid.phrasebook`.  It adds short daily
lessons, reading, writing, listening-style and speaking-style drills, spaced
repetition and phrase mastery on top of the existing Learning Center store.

No model, network, account, telemetry or browser storage is used.  Listening
drills play the phrase with the local voice helper when one is installed and
otherwise fall back to the written pronunciation guide.  Speaking drills are
self-checks.  A Spanish voice and speech recognition are not verified on
phone hardware in this round, and the payload says so.
"""

from __future__ import annotations

import copy
import math
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from . import phrasebook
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
COURSE_ID = "es-phrasebook"
SOURCE_LANGUAGE = "en"
TARGET_LANGUAGE = "es"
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

GROUPS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "emergency",
        "label": "Emergency help",
        "label_es": "Ayuda de emergencia",
        "categories": ("emergency",),
    },
    {
        "id": "medical",
        "label": "Medical",
        "label_es": "Médico",
        "categories": ("medical",),
    },
    {
        "id": "travel",
        "label": "Travel essentials",
        "label_es": "Viaje esencial",
        "categories": ("water_food", "shelter", "navigation"),
    },
    {
        "id": "safety",
        "label": "Safety",
        "label_es": "Seguridad",
        "categories": ("safety",),
    },
)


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


def _norm_text(value: Any) -> str:
    """Fold case, accents and punctuation for a friendly answer check."""
    folded = phrasebook._fold(value)
    folded = re.sub(r"[^a-z0-9\s]", " ", folded)
    return re.sub(r"\s+", " ", folded).strip()


def _build_phrases() -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for group in GROUPS:
        for item in phrasebook.PHRASES:
            if item["category"] not in group["categories"]:
                continue
            stored = phrasebook.get_phrase(item["id"])
            encoded = stored["es"].encode("utf-8")
            rows.append(
                {
                    "id": stored["id"],
                    "phrase_id": stored["id"],
                    "en": stored["en"],
                    "es": stored["es"],
                    "say": stored["say"],
                    "note": stored["note"],
                    "category": stored["category"],
                    "group": group["id"],
                    "group_label": group["label"],
                    "group_label_es": group["label_es"],
                    "mesh_bytes": len(encoded),
                    "mesh_limit_bytes": MESH_MAX_BYTES,
                    "mesh_fits": len(encoded) <= MESH_MAX_BYTES,
                }
            )
    return rows


ALL_PHRASES: List[Dict[str, Any]] = _build_phrases()
PHRASE_BY_ID: Dict[str, Dict[str, Any]] = {item["id"]: item for item in ALL_PHRASES}
PHRASE_ORDER: Dict[str, int] = {item["id"]: index for index, item in enumerate(ALL_PHRASES)}


def _build_units() -> List[Dict[str, Any]]:
    units: List[Dict[str, Any]] = []
    for group in GROUPS:
        ids = [item["id"] for item in ALL_PHRASES if item["group"] == group["id"]]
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


def _mesh_summary() -> Dict[str, Any]:
    too_big = [item["id"] for item in ALL_PHRASES if not item["mesh_fits"]]
    largest = max((item["mesh_bytes"] for item in ALL_PHRASES), default=0)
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


def honesty_payload() -> Dict[str, Any]:
    return {
        "offline": True,
        "drills": {
            "reading": {"status": "offline", "verified_on_phone": True},
            "writing": {"status": "offline", "verified_on_phone": True},
            "listening": {
                "status": "local-voice-or-pronunciation-guide",
                "verified_on_phone": False,
                "note": (
                    "Listening drills play the phrase with the local voice helper when one is "
                    "installed. Without a voice, the phrasebook pronunciation guide is the offline "
                    "fallback. A Spanish voice is not verified on phone hardware yet."
                ),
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
        "phone_note": (
            "Reading and writing drills work offline and were checked in a real Android phone "
            "browser. Listening uses the local voice or the written pronunciation guide. "
            "Speaking is a self-check. A Spanish voice and speech recognition are not verified "
            "on phone hardware."
        ),
        "source_note": (
            "Phrases and pronunciation guides come from the human-written OffGrid phrasebook "
            "(reviewed %s), not from a model." % phrasebook.REVIEWED_AT
        ),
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


def _empty_state() -> Dict[str, Any]:
    return {
        "version": COURSE_VERSION,
        "target": TARGET_LANGUAGE,
        "records": {},
        "skills": {
            skill: {"attempts": 0, "correct": 0, "wrong": 0} for skill in SKILLS
        },
        "history": [],
        "active_lesson": None,
        "daily": {"date": "", "lessons_completed": 0, "target": DAILY_GOAL},
    }


def _clean_step(raw: Any, index: int) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return None
    phrase_id = str(raw.get("phrase_id") or "")
    skill = str(raw.get("skill") or "")
    if phrase_id not in PHRASE_BY_ID or skill not in SKILLS:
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
    }


def _clean_lesson(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return None
    raw_steps = raw.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        return None
    steps: List[Dict[str, Any]] = []
    for index, item in enumerate(raw_steps[:MAX_LESSON_STEPS]):
        step = _clean_step(item, index)
        if step is None:
            return None
        steps.append(step)
    raw_ids = raw.get("phrase_ids")
    phrase_ids = (
        [str(item)[:80] for item in raw_ids if isinstance(item, str) and item in PHRASE_BY_ID][
            :MAX_LESSON_STEPS
        ]
        if isinstance(raw_ids, list)
        else []
    )
    return {
        "lesson_id": _clean_stamp(raw.get("lesson_id"), 64),
        "kind": "language",
        "mode": _clean_stamp(raw.get("mode"), 20) or "daily",
        "group": _clean_stamp(raw.get("group"), 40),
        "title": _clean_stamp(raw.get("title"), 160) or "Spanish phrase lesson",
        "subtitle": _clean_stamp(raw.get("subtitle"), 300),
        "target_language": TARGET_LANGUAGE,
        "source_language": SOURCE_LANGUAGE,
        "phrase_ids": phrase_ids,
        "steps": steps,
        "total": len(steps),
        "xp_reward": _clean_int(raw.get("xp_reward"), 0, 0, 500),
        "created_at": _clean_stamp(raw.get("created_at"), 40),
        "phrasebook_reviewed_at": phrasebook.REVIEWED_AT,
    }


def _clean_active_lesson(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return None
    lesson = _clean_lesson(raw.get("lesson"))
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


def normalize_language_state(
    raw: Any, clock: Optional[Callable[[], float]] = None
) -> Dict[str, Any]:
    """Return a bounded, clean copy of saved language progress."""
    base = _empty_state()
    if not isinstance(raw, Mapping):
        return base
    raw_records = raw.get("records")
    if isinstance(raw_records, Mapping):
        for phrase_id in PHRASE_BY_ID:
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
                [str(value)[:80] for value in raw_ids if isinstance(value, str) and value in PHRASE_BY_ID][
                    :MAX_LESSON_STEPS
                ]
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
    base["active_lesson"] = _clean_active_lesson(raw.get("active_lesson"))
    base["version"] = COURSE_VERSION
    base["target"] = TARGET_LANGUAGE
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


def _build_step(
    phrase: Dict[str, Any],
    skill: str,
    index: int,
    pool: Sequence[Dict[str, Any]],
) -> Dict[str, Any]:
    english = str(phrase["en"] or "")
    english_end = "" if english.endswith((".", "?", "!", "…")) else "."
    explanation = "%s = %s%s Pronunciation: %s." % (
        phrase["es"],
        english,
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
        "source_text": phrase["en"],
        "target_text": phrase["es"],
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
    }
    seed = PHRASE_ORDER.get(phrase["id"], 0) * 7 + index
    if skill == "reading":
        step["prompt"] = "Choose the English meaning of the Spanish phrase."
        others = _distractors(phrase, pool, "en", 3)
        step["options"] = _rotate([item["en"] for item in [phrase] + others], seed)
        step["answer"] = phrase["en"]
        step["hint"] = "Read the Spanish words and pick the closest English meaning."
    elif skill == "listening":
        step["prompt"] = "Listen and choose the Spanish phrase you heard."
        step["audio_text"] = phrase["es"]
        step["target_text"] = phrase["es"]
        others = _distractors(phrase, pool, "es", 3)
        step["options"] = _rotate([item["es"] for item in [phrase] + others], seed)
        step["answer"] = phrase["es"]
        step["hint"] = "No audio? Read the pronunciation guide: %s" % phrase["say"]
    elif skill == "writing":
        step["prompt"] = "Write this in Spanish."
        step["source_text"] = phrase["en"]
        step["target_text"] = phrase["es"]
        step["answer"] = phrase["es"]
        step["hint"] = (
            "Type the Spanish phrase. Accents and punctuation are accepted gently. "
            "It fits in one mesh text (%d/%d UTF-8 bytes)."
            % (phrase["mesh_bytes"], MESH_MAX_BYTES)
        )
    else:
        step["prompt"] = "Say this aloud in Spanish. Then check yourself."
        step["source_text"] = phrase["en"]
        step["target_text"] = phrase["es"]
        step["answer"] = phrase["es"]
        step["self_check"] = True
        step["hint"] = "Say the whole phrase aloud, then press Show phrase to compare."
        step["explanation"] += " Speaking is a self-check; speech recognition is not available offline."
    return step


class LanguageCourse:
    """Daily Spanish phrase drills, spaced repetition and local mastery."""

    def __init__(
        self,
        store: Any,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.clock = clock or time.time
        if hasattr(store, "load") and hasattr(store, "save"):
            self.store = store
        else:
            self.store = LearningStore(Path(store), clock=self.clock)

    # -- state -----------------------------------------------------------
    def _load(self) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        state = self.store.load()
        language = normalize_language_state(state.get("language"), self.clock)
        return state, language

    def _save(self, state: Dict[str, Any], language: Dict[str, Any]) -> None:
        state["language"] = language
        self.store.save(state)

    # -- read models -----------------------------------------------------
    def _rows(self, language: Mapping[str, Any], now: float) -> List[Dict[str, Any]]:
        records = language.get("records") or {}
        rows: List[Dict[str, Any]] = []
        for order, phrase in enumerate(ALL_PHRASES):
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
        now: float,
    ) -> Dict[str, Any]:
        progress = state.get("progress") if isinstance(state.get("progress"), Mapping) else {}
        rows = self._rows(language, now)
        xp = _clean_int(progress.get("xp"), 0, 0, 10_000_000)
        level = _level_for_xp(xp)
        today = _today(self.clock)
        daily_raw = language.get("daily") or {}
        daily_done = (
            _clean_int(daily_raw.get("lessons_completed"), 0, 0, 1000)
            if str(daily_raw.get("date") or "") == today
            else 0
        )
        target = _clean_int(daily_raw.get("target"), DAILY_GOAL, 1, 20)
        return {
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
            "language_lessons": len(language.get("history") or []),
        }

    def overview(self) -> Dict[str, Any]:
        state, language = self._load()
        now = float(self.clock())
        rows = self._rows(language, now)
        groups = self._group_summaries(rows)
        progress = self._progress_summary(state, language, now)
        total = len(rows)
        mastered = sum(1 for row in rows if row["status"] == "mastered")
        due = sum(1 for row in rows if row["due"])
        learning = sum(1 for row in rows if row["status"] == "learning")
        new = sum(1 for row in rows if row["status"] == "new")
        units = _build_units()
        unit_rows = {row["id"]: row for row in rows}
        for unit in units:
            for lesson in unit["lessons"]:
                lesson_rows = [
                    unit_rows[ident]
                    for ident in lesson["phrase_ids"]
                    if ident in unit_rows
                ]
                lesson["mastered"] = sum(
                    1 for row in lesson_rows if row["status"] == "mastered"
                )
                lesson["due"] = sum(1 for row in lesson_rows if row["due"])
                lesson["started"] = any(int(row["attempts"]) > 0 for row in lesson_rows)
        raw_skills = language.get("skills") or {}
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
        active = language.get("active_lesson")
        active_out = None
        if isinstance(active, Mapping):
            active_out = copy.deepcopy(active)
            if isinstance(active_out.get("lesson"), Mapping):
                active_out["lesson"]["honesty"] = honesty_payload()
                active_out["lesson"]["mesh_text"] = _mesh_summary()
                active_out["lesson"]["phrasebook_reviewed_at"] = phrasebook.REVIEWED_AT
        categories = phrasebook.categories("en")
        return {
            "ok": True,
            "version": COURSE_VERSION,
            "course": {
                "id": COURSE_ID,
                "title": "Spanish phrase drills",
                "subtitle": (
                    "Short offline lessons from the verified emergency phrasebook: "
                    "emergency, medical, travel and safety phrases."
                ),
                "source_language": SOURCE_LANGUAGE,
                "target_language": TARGET_LANGUAGE,
                "phrasebook_version": phrasebook.PHRASEBOOK_VERSION,
                "phrasebook_reviewed_at": phrasebook.REVIEWED_AT,
            },
            "phrasebook": {
                "phrases": total,
                "reviewed_at": phrasebook.REVIEWED_AT,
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
            "honesty": honesty_payload(),
            "mesh_text": _mesh_summary(),
            "privacy": "Offline text and local progress. No account, cloud service, model or telemetry.",
        }

    def active_lesson(self) -> Optional[Dict[str, Any]]:
        _state, language = self._load()
        active = language.get("active_lesson")
        if not isinstance(active, Mapping):
            return None
        out = copy.deepcopy(dict(active))
        lesson = out.get("lesson")
        if isinstance(lesson, dict):
            lesson["honesty"] = honesty_payload()
            lesson["mesh_text"] = _mesh_summary()
            lesson["phrasebook_reviewed_at"] = phrasebook.REVIEWED_AT
        return out

    # -- lesson selection ------------------------------------------------
    def _select(
        self,
        rows: Sequence[Mapping[str, Any]],
        mode: str,
        limit: int,
    ) -> List[Dict[str, Any]]:
        ordered = sorted(rows, key=lambda row: int(row["path_order"]))
        due = sorted(
            [row for row in ordered if row["due"]],
            key=lambda row: (row["due_at"] or 0.0, int(row["path_order"])),
        )
        new = [row for row in ordered if int(row["attempts"]) == 0]
        seen = sorted(
            [row for row in ordered if int(row["attempts"]) > 0 and not row["due"]],
            key=lambda row: (
                float(row["mastery"]),
                str(row["last_seen"] or ""),
                int(row["path_order"]),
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
                    int(row["path_order"]),
                ),
            )[:limit]:
                picked.append(dict(row))
        return picked[:limit]

    def start_lesson(
        self,
        mode: Any = "daily",
        group: Any = "",
        limit: Any = None,
    ) -> Dict[str, Any]:
        mode_key = str(mode or "daily").strip().lower()
        if mode_key not in ("daily", "review", "group"):
            raise LearningError("mode must be daily, review or group")
        group_key = str(group or "").strip().lower()
        group_info: Optional[Dict[str, Any]] = None
        if mode_key == "group":
            group_info = next((item for item in GROUPS if item["id"] == group_key), None)
            if group_info is None:
                known = ", ".join(item["id"] for item in GROUPS)
                raise LearningError("unknown phrase group; choose one of: " + known)
        elif group_key:
            raise LearningError("group is only used with mode=group")
        if limit is None:
            step_limit = {
                "daily": DAILY_TARGET,
                "review": REVIEW_LIMIT,
                "group": DAILY_TARGET,
            }[mode_key]
        else:
            if isinstance(limit, bool) or not isinstance(limit, int):
                raise LearningError("limit must be a whole number between 1 and 8")
            if limit < 1 or limit > MAX_LESSON_STEPS:
                raise LearningError("limit must be between 1 and 8")
            step_limit = limit
        state, language = self._load()
        now = float(self.clock())
        rows = self._rows(language, now)
        pool = rows
        if group_info is not None:
            pool = [row for row in rows if row["group"] == group_info["id"]]
        selected = self._select(pool, mode_key, step_limit)
        if not selected:
            raise LearningError("no phrases are available for this lesson")
        steps: List[Dict[str, Any]] = []
        for index, row in enumerate(selected):
            skill = SKILL_CYCLE[index % len(SKILL_CYCLE)]
            steps.append(_build_step(PHRASE_BY_ID[row["id"]], skill, index, pool))
        lesson_id = "language-" + uuid.uuid4().hex[:12]
        if mode_key == "daily":
            title = "Daily Spanish lesson"
        elif mode_key == "review":
            title = "Spanish review drill"
        else:
            title = "%s practice" % (group_info or {}).get("label", "Spanish")
        lesson: Dict[str, Any] = {
            "lesson_id": lesson_id,
            "kind": "language",
            "mode": mode_key,
            "group": group_key if group_info is not None else "",
            "title": title,
            "subtitle": (
                "Offline drills from the verified phrasebook (reviewed %s)."
                % phrasebook.REVIEWED_AT
            ),
            "target_language": TARGET_LANGUAGE,
            "source_language": SOURCE_LANGUAGE,
            "phrase_ids": [row["id"] for row in selected],
            "steps": steps,
            "total": len(steps),
            "xp_reward": sum(int(step.get("xp") or 0) for step in steps)
            + COMPLETION_BONUS_XP,
            "created_at": _now_iso(self.clock),
            "phrasebook_reviewed_at": phrasebook.REVIEWED_AT,
            "honesty": honesty_payload(),
            "mesh_text": _mesh_summary(),
        }
        active = {
            "lesson_id": lesson_id,
            "mode": mode_key,
            "group": group_key if group_info is not None else "",
            "started_at": _now_iso(self.clock),
            "lesson": lesson,
            "answers": {},
            "completed": False,
            "completed_at": "",
            "xp_earned": 0,
            "wrong_attempts": 0,
        }
        language["active_lesson"] = active
        self._save(state, language)
        out = copy.deepcopy(lesson)
        out["progress"] = self._progress_summary(state, language, now)
        return out

    # -- grading ---------------------------------------------------------
    @staticmethod
    def _grade_choice(step: Mapping[str, Any], response: Any) -> Tuple[bool, str]:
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
        if _norm_text(text) == _norm_text(answer):
            return True, ""
        return False, "Not quite. Read the prompt again and try another option."

    @staticmethod
    def _grade_writing(step: Mapping[str, Any], response: Any) -> Tuple[bool, str, str]:
        raw = str(response or "").strip()
        target = str(step.get("answer") or "")
        if not raw:
            return False, "Write the Spanish phrase first.", ""
        if raw == target:
            return True, "", ""
        if _norm_text(raw) == _norm_text(target):
            return (
                True,
                "",
                "Exact spelling: %s" % target,
            )
        return False, "Not quite. Check the Spanish spelling and word order.", ""

    @staticmethod
    def _grade_speaking(
        step: Mapping[str, Any], response: Any
    ) -> Tuple[bool, str, bool]:
        text = str(response or "").strip()
        norm = _norm_text(text)
        target = _norm_text(step.get("answer") or "")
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
        active = language.get("active_lesson")
        if not isinstance(active, Mapping) or active.get("lesson_id") != lesson_id:
            raise LearningError("this lesson is not active; start a lesson first")
        lesson = active.get("lesson") or {}
        steps = lesson.get("steps") or []
        if index < 0 or index >= len(steps):
            raise LearningError("step_index is out of range")
        step = steps[index]
        skill = str(step.get("skill") or "reading")
        phrase_id = str(step.get("phrase_id") or "")
        if phrase_id not in PHRASE_BY_ID:
            raise LearningError("this lesson step has no phrase")
        phrase = PHRASE_BY_ID[phrase_id]
        answers = active.setdefault("answers", {})
        key = str(index)
        existing = answers.get(key) if isinstance(answers.get(key), Mapping) else None
        now = float(self.clock())
        stamp = _now_iso(self.clock)
        if existing and existing.get("correct"):
            rows = {row["id"]: row for row in self._rows(language, now)}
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
                "progress": self._progress_summary(state, language, now),
            }
        prior_wrong = _clean_int((existing or {}).get("wrong"), 0, 0, 1000)
        accent_note = ""
        self_reported = False
        if skill in ("reading", "listening"):
            correct, feedback = self._grade_choice(step, response)
        elif skill == "writing":
            correct, feedback, accent_note = self._grade_writing(step, response)
        else:
            correct, feedback, self_reported = self._grade_speaking(step, response)
        records = language.setdefault("records", {})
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
        language["records"] = records
        skill_row = language.setdefault("skills", {}).setdefault(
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
            daily = language.get("daily")
            if not isinstance(daily, dict) or daily.get("date") != today:
                daily = {"date": today, "lessons_completed": 0, "target": DAILY_GOAL}
            daily["lessons_completed"] = _clean_int(
                daily.get("lessons_completed"), 0, 0, 1000
            ) + 1
            daily["target"] = _clean_int(daily.get("target"), DAILY_GOAL, 1, 20)
            language["daily"] = daily
            history = language.get("history")
            if not isinstance(history, list):
                history = []
            history.append(
                {
                    "lesson_id": lesson_id,
                    "mode": str(active.get("mode") or "daily"),
                    "group": str(active.get("group") or ""),
                    "title": str(lesson.get("title") or "Spanish phrase lesson"),
                    "phrase_ids": list(lesson.get("phrase_ids") or []),
                    "steps": total_steps,
                    "xp": _clean_int(active.get("xp_earned"), 0, 0, 10000),
                    "wrong": _clean_int(active.get("wrong_attempts"), 0, 0, 1000),
                    "completed_at": stamp,
                }
            )
            language["history"] = history[-MAX_HISTORY:]
            result["feedback"] = "Lesson complete. " + result["feedback"]
        result["next_step"] = self._next_step(active, total_steps)
        result["completed"] = bool(active.get("completed"))
        rows = {row["id"]: row for row in self._rows(language, now)}
        result["phrase"] = copy.deepcopy(rows.get(phrase_id))
        result["lesson"] = copy.deepcopy(lesson)
        result["progress"] = self._progress_summary(state, language, now)
        language["active_lesson"] = active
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
    "COURSE_ID",
    "COURSE_VERSION",
    "DAILY_GOAL",
    "DAILY_TARGET",
    "GROUPS",
    "MESH_MAX_BYTES",
    "PHRASE_BY_ID",
    "SKILLS",
    "LanguageCourse",
    "honesty_payload",
    "normalize_language_state",
]
