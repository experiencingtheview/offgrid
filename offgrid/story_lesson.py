"""Story-to-Lesson Converter with a safety review gate.

You paste a story you have the right to use. The tool builds a plain lesson
draft from the story's own sentences without AI or the internet: it does not
invent facts, steps, or safety claims. It scans for hazard words and attaches
the matching local safety cards. A draft stays blocked for use until a named
reviewer confirms the safety card review and approves it. Approval is a local
record, not a licence or a safety certification. Nothing is uploaded.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from . import round12_common as common, safety_cards

FILENAME = "story_lesson.json"
HAZARDS = [
    ("fire", "fire_evacuation", ("fire", "smoke", "flame", "flames", "burn", "burning", "ember", "embers")),
    ("electrical", "electrical", ("wire", "wires", "wiring", "electric", "electrical", "battery", "batteries", "solar", "shock", "inverter")),
    ("water", "rainwater", ("water", "rainwater", "rain", "flood", "flooding", "stream", "river")),
    ("tool", "machinery", ("saw", "sawmill", "tool", "tools", "machine", "machinery", "grinder", "blade")),
    ("vehicle", "vehicle_dwelling", ("vehicle", "truck", "van", "winch", "jack", "tire", "road", "trailer")),
    ("food", "preservation", ("canning", "canned", "ferment", "fermenting", "pickle", "pickling", "meat", "fish", "preserving")),
    ("fall", "falls", ("roof", "ladder", "fall", "fell", "climb", "climbing")),
    ("carbon", "carbon_monoxide", ("propane", "generator", "heater", "exhaust", "stove", "furnace")),
    ("tech", "elder_tech", ("password", "scam", "account", "phone", "email")),
]
STATUS = ("NEEDS_SAFETY_REVIEW", "CHANGES_REQUESTED", "APPROVED_FOR_USE")
REVIEW_MAX_NOTE = 1000


class StoryLessonError(common.Round12Error):
    pass


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"lessons": {}, "next_lesson": 1})


def _card() -> Dict[str, Any]:
    return safety_cards.get_card("mentoring")


def _words(text: str) -> List[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _detect_hazards(text: str) -> List[Dict[str, Any]]:
    words = set(_words(text))
    found: List[Dict[str, Any]] = []
    for name, card_id, keys in HAZARDS:
        matched = sorted(word for word in keys if word in words)
        if not matched:
            continue
        try:
            card = safety_cards.get_card(card_id)
        except ValueError:
            continue
        found.append(
            {
                "hazard": name,
                "matched_words": matched,
                "card_id": card["id"],
                "card_title": card["title"],
                "stop_line": card["stop_line"],
                "safe_procedure": list(card["safe_procedure"]),
            }
        )
    return found


def _sentences(text: str) -> List[str]:
    clean = re.sub(r"\s+", " ", text).strip()
    parts = re.split(r"(?<=[.!?])\s+", clean)
    return [part.strip() for part in parts if part.strip()]


def draft(
    workspace: Any,
    story_title: str,
    story_text: str,
    *,
    told_by: str = "",
    lesson_title: str = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    clean_title = common.clean_text(story_title, 140, "story title", required=True)
    clean_text = common.clean_long_text(story_text, 8000, "story text", required=True)
    if len(clean_text) < 20:
        raise StoryLessonError("story text must be at least 20 characters so a lesson can be built from it")
    state = _state(workspace)
    lesson_id = f"lesson-{int(state.get('next_lesson', 1))}"
    state["next_lesson"] = int(state.get("next_lesson", 1)) + 1
    sentences = _sentences(clean_text)
    key_points = [sentence[:400] for sentence in sentences[:5]]
    hazards = _detect_hazards(clean_text)
    title = common.clean_text(lesson_title, 140, "lesson title") or f"Lesson from: {clean_title}"
    row = {
        "id": lesson_id,
        "story_title": clean_title,
        "story_text": clean_text,
        "told_by": common.clean_text(told_by, 80, "told by"),
        "lesson_title": title,
        "summary": " ".join(sentences[:2])[:600],
        "key_points": key_points,
        "discussion_questions": [
            "What did the story teach? Name one thing you would remember.",
            "What would you do the same, and what would you do differently to be safer?",
        ],
        "practice_idea": "Tell the story to someone else and show the safe step from the matching safety card.",
        "hazards": hazards,
        "safety_card_ids": [row["card_id"] for row in hazards],
        "safety_review": None,
        "reviews": [],
        "status": "NEEDS_SAFETY_REVIEW",
        "created_at": common.now_iso(now),
        "note": "Draft built only from the story sentences. It is not approved for use until a named reviewer confirms the safety review.",
    }
    state.setdefault("lessons", {})[lesson_id] = row
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Lesson draft {lesson_id} saved: {len(hazards)} hazard area(s) detected. Status: NEEDS_SAFETY_REVIEW.",
        "lesson": row,
        "safety": _card(),
        "note": row["note"],
    }


def revise(
    workspace: Any,
    lesson_id: str,
    story_text: str,
    *,
    story_title: str = "",
    lesson_title: str = "",
    told_by: Optional[str] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    clean_text = common.clean_long_text(story_text, 8000, "story text", required=True)
    if len(clean_text) < 20:
        raise StoryLessonError("story text must be at least 20 characters so a lesson can be built from it")
    state = _state(workspace)
    key = str(lesson_id or "").strip().lower()
    lesson = (state.get("lessons") or {}).get(key)
    if not lesson:
        raise StoryLessonError(f"no lesson with id {lesson_id!r}. Run: offgrid story-lesson list")
    sentences = _sentences(clean_text)
    hazards = _detect_hazards(clean_text)
    lesson["story_text"] = clean_text
    if story_title:
        lesson["story_title"] = common.clean_text(story_title, 140, "story title", required=True)
    if told_by is not None and str(told_by).strip():
        lesson["told_by"] = common.clean_text(told_by, 80, "told by")
    if lesson_title:
        lesson["lesson_title"] = common.clean_text(lesson_title, 140, "lesson title")
    lesson["summary"] = " ".join(sentences[:2])[:600]
    lesson["key_points"] = [sentence[:400] for sentence in sentences[:5]]
    lesson["hazards"] = hazards
    lesson["safety_card_ids"] = [row["card_id"] for row in hazards]
    lesson["safety_review"] = None
    lesson["status"] = "NEEDS_SAFETY_REVIEW"
    lesson["revised_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"{key} revised: {len(hazards)} hazard area(s) detected. Status: NEEDS_SAFETY_REVIEW. A named reviewer must approve it again.",
        "lesson": lesson,
        "safety": _card(),
        "note": lesson["note"],
    }


def review(
    workspace: Any,
    lesson_id: str,
    *,
    reviewer: str,
    approved: bool = False,
    safety_card_ack: bool = False,
    notes: str = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    clean_reviewer = common.clean_text(reviewer, 80, "reviewer", required=True)
    clean_notes = common.clean_text(notes, REVIEW_MAX_NOTE, "review notes", required=True)
    state = _state(workspace)
    key = str(lesson_id or "").strip().lower()
    lesson = (state.get("lessons") or {}).get(key)
    if not lesson:
        raise StoryLessonError(f"no lesson with id {lesson_id!r}. Run: offgrid story-lesson list")
    if lesson["hazards"] and not safety_card_ack:
        raise StoryLessonError("this lesson mentions a hazard. The reviewer must confirm the safety card review (--safety-card-ack) before a review is recorded.")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    record = {
        "reviewer": clean_reviewer,
        "approved": bool(approved),
        "safety_card_ack": bool(safety_card_ack),
        "notes": clean_notes,
        "reviewed_at": common.now_iso(current),
    }
    lesson.setdefault("reviews", []).append(record)
    lesson["safety_review"] = record
    lesson["status"] = "APPROVED_FOR_USE" if approved else "CHANGES_REQUESTED"
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"{key} reviewed by {clean_reviewer}: {'APPROVED_FOR_USE' if approved else 'CHANGES_REQUESTED'}.",
        "review": record,
        "lesson": lesson,
        "safety": _card(),
        "note": "A local reviewer record only. It is not a licence or safety certification. The reviewer must confirm the safety steps.",
    }


def show(workspace: Any, lesson_id: str) -> Dict[str, Any]:
    state = _state(workspace)
    key = str(lesson_id or "").strip().lower()
    lesson = (state.get("lessons") or {}).get(key)
    if not lesson:
        raise StoryLessonError(f"no lesson with id {lesson_id!r}. Run: offgrid story-lesson list")
    return {"lesson": lesson, "safety": _card(), "note": lesson["note"]}


def list_lessons(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    rows = []
    for key in sorted(state.get("lessons") or {}):
        lesson = state["lessons"][key]
        rows.append(
            {
                "id": lesson["id"],
                "lesson_title": lesson["lesson_title"],
                "story_title": lesson["story_title"],
                "status": lesson["status"],
                "hazards": [row["hazard"] for row in lesson["hazards"]],
            }
        )
    return {"lessons": rows, "count": len(rows), "note": "Lesson drafts stay local. Only approved lessons can be exported."}


def export_lesson(workspace: Any, lesson_id: str, output: Any) -> Dict[str, Any]:
    path = Path(str(output or "")).expanduser()
    if not str(output or "").strip():
        raise StoryLessonError("give a new Markdown file path: offgrid story-lesson export lesson-1 ~/Desktop/lesson.md")
    if path.exists():
        raise StoryLessonError(f"refusing to overwrite existing file: {path}")
    state = _state(workspace)
    key = str(lesson_id or "").strip().lower()
    lesson = (state.get("lessons") or {}).get(key)
    if not lesson:
        raise StoryLessonError(f"no lesson with id {lesson_id!r}. Run: offgrid story-lesson list")
    if lesson["status"] != "APPROVED_FOR_USE":
        raise StoryLessonError(f"lesson {key} is not approved for use (status: {lesson['status']}). A named reviewer must approve it first.")
    lines = [
        f"# {lesson['lesson_title']}",
        "",
        f"Status: {lesson['status']}",
        f"Story: {lesson['story_title']}" + (f" (told by {lesson['told_by']})" if lesson.get("told_by") else ""),
        f"Reviewed by: {lesson['safety_review']['reviewer']} on {lesson['safety_review']['reviewed_at']}",
        "",
        "## Summary",
        "",
        lesson["summary"],
        "",
        "## Key points",
        "",
    ]
    for point in lesson["key_points"]:
        lines.append(f"- {point}")
    lines += ["", "## Discussion questions", ""]
    for question in lesson["discussion_questions"]:
        lines.append(f"- {question}")
    lines += ["", "## Practice idea", "", lesson["practice_idea"], "", "## Safety review", ""]
    lines.append(f"Review notes: {lesson['safety_review']['notes']}")
    lines.append("")
    if lesson["hazards"]:
        for hazard in lesson["hazards"]:
            lines.append(f"### Hazard: {hazard['hazard']} (card {hazard['card_id']} - {hazard['card_title']})")
            lines.append("")
            lines.append(f"Stop line: {hazard['stop_line']}")
            lines.append("Safe steps:")
            for step in hazard["safe_procedure"]:
                lines.append(f"- {step}")
            lines.append("")
    else:
        lines.append("No hazard words were detected in this story. The reviewer still confirmed the content.")
        lines.append("")
    lines.append("This is a local draft reviewed by a person, not a safety certification. Check the current safety card sources for your situation.")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    except OSError as exc:
        raise StoryLessonError(f"could not write export: {exc}") from None
    return {
        "message": f"Approved lesson saved: {path}.",
        "file": str(path),
        "lesson_id": key,
        "safety_review": lesson["safety_review"],
        "note": "Local copy only. OffGrid did not upload or publish it.",
    }


def status(workspace: Any) -> Dict[str, Any]:
    listing = list_lessons(workspace)
    rows = list((_state(workspace).get("lessons") or {}).values())
    return {
        "configured": bool(rows),
        "count": len(rows),
        "approved": sum(1 for row in rows if row["status"] == "APPROVED_FOR_USE"),
        "needs_review": sum(1 for row in rows if row["status"] == "NEEDS_SAFETY_REVIEW"),
        "changes_requested": sum(1 for row in rows if row["status"] == "CHANGES_REQUESTED"),
        "lessons": listing["lessons"],
        "note": "Local lesson drafts only. Only approved lessons can be exported.",
        "safety": _card(),
    }


def format_lesson(report: Mapping[str, Any]) -> List[str]:
    lesson = report["lesson"]
    lines = [
        "Story-to-Lesson Converter (local, safety reviewed)",
        f"Lesson: {lesson['id']} - {lesson['lesson_title']}  |  Status: {lesson['status']}",
        f"Story: {lesson['story_title']}" + (f" (told by {lesson['told_by']})" if lesson.get("told_by") else ""),
        "Summary: " + lesson["summary"],
        "Key points:",
    ]
    lines.extend("  - " + point for point in lesson["key_points"])
    lines.append("Discussion questions:")
    lines.extend("  - " + question for question in lesson["discussion_questions"])
    lines.append("Practice idea: " + lesson["practice_idea"])
    if lesson["hazards"]:
        lines.append("Hazards detected and matching safety cards:")
        for hazard in lesson["hazards"]:
            lines.append(f"  - {hazard['hazard']}: card {hazard['card_id']} - {hazard['card_title']} (words: {', '.join(hazard['matched_words'])})")
            lines.append("      " + hazard["stop_line"])
        lines.append("Safe card steps:")
        for hazard in lesson["hazards"]:
            for step in hazard["safe_procedure"]:
                lines.append("  - " + step)
    else:
        lines.append("Hazards detected: none from the fixed word list. A reviewer still confirms the lesson.")
    review = lesson.get("safety_review")
    if review:
        lines.append(f"Safety review: {review['reviewer']} on {review['reviewed_at']} - {'APPROVED' if review['approved'] else 'CHANGES REQUESTED'} (card review ack: {'yes' if review['safety_card_ack'] else 'no'})")
        lines.append("Review notes: " + review["notes"])
    else:
        lines.append("Safety review: not done yet. Status is blocked until a named reviewer checks the safety cards and approves.")
    lines.append("Note: " + lesson["note"])
    for line in safety_cards.format_card(report.get("safety") or _card()):
        lines.append(line)
    return lines
