"""Teach mode: instructor lesson plan, printable handouts, and local class progress.

The Learning Center content is owned by another workstream. This module only
READS it through the public functions in ``offgrid.learning_content``. It never
edits lessons, topics, or content.

Class progress is stored locally under ``.offgrid/teach/classes/`` as private
JSON files. Nothing here uses the network, an account, or a model.
"""

from __future__ import annotations

import html
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from . import learning_content

PROGRESS_STATES = ("not_started", "practicing", "confident")
SAFETY_STOP_LINE = (
    "STOP AND GET HELP: stop if anything feels unsafe, and ask a qualified "
    "person before electrical, fuel, water-treatment, or high-risk work."
)


class TeachError(ValueError):
    """A teach-mode input is invalid, with a plain reason."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _slug(value: Any, label: str, limit: int = 60) -> str:
    text = str(value or "").strip()
    if not text:
        raise TeachError(f"{label} is required")
    if len(text) > limit:
        raise TeachError(f"{label} must be {limit} characters or fewer")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]*", text):
        raise TeachError(
            f"{label} may use letters, numbers, spaces, dot, dash, and underscore only"
        )
    return text


def _class_path(workspace: Any, class_name: str) -> Path:
    slug = _slug(class_name, "class name").strip().lower().replace(" ", "-")
    return Path(workspace).expanduser() / ".offgrid" / "teach" / "classes" / f"{slug}.json"


def _topic_or_error(topic_id: Any) -> Dict[str, Any]:
    ident = str(topic_id or "").strip()
    topic = learning_content.topic_by_id(ident) if ident else None
    if topic is None:
        raise TeachError(f"unknown learning topic: {ident!r}")
    return topic


def list_topics(domain: str = "") -> List[Dict[str, Any]]:
    """Read-only list of Learning Center topics, optionally filtered by domain."""
    wanted = str(domain or "").strip().lower()
    out: List[Dict[str, Any]] = []
    for topic in learning_content.all_topics():
        if wanted and str(topic.get("domain") or "").lower() != wanted:
            continue
        out.append(
            {
                "id": topic.get("id", ""),
                "title": topic.get("title", ""),
                "domain": topic.get("domain", ""),
                "summary": topic.get("summary", ""),
                "risk": topic.get("risk", "low"),
                "estimated_minutes": topic.get("estimated_minutes", 10),
                "custom": bool(topic.get("custom")),
            }
        )
    return out


def read_topic_lesson(topic_id: Any, experience: str = "beginner") -> Dict[str, Any]:
    """Read one topic and its deterministic lesson without changing content."""
    topic = _topic_or_error(topic_id)
    lesson = learning_content.fallback_lesson(
        topic, profile={"experience": experience}, mastery=0.0
    )
    return {"topic": topic, "lesson": lesson}


def build_lesson_plan(
    topic_ids: Sequence[Any],
    *,
    class_name: str = "",
    experience: str = "beginner",
) -> Dict[str, Any]:
    """Build an instructor lesson plan from Learning Center topics."""
    ids = [str(item).strip() for item in (topic_ids or []) if str(item).strip()]
    if not ids:
        raise TeachError("give at least one topic id (see: offgrid teach topics)")
    seen: set = set()
    unique: List[str] = []
    for ident in ids:
        if ident not in seen:
            seen.add(ident)
            unique.append(ident)
    items: List[Dict[str, Any]] = []
    total_minutes = 0
    for ident in unique:
        data = read_topic_lesson(ident, experience=experience)
        topic = data["topic"]
        lesson = data["lesson"]
        minutes = int(topic.get("estimated_minutes") or 10)
        total_minutes += minutes
        items.append(
            {
                "id": topic.get("id", ident),
                "title": topic.get("title", ident),
                "domain": topic.get("domain", ""),
                "summary": topic.get("summary", ""),
                "estimated_minutes": minutes,
                "risk": topic.get("risk", "low"),
                "objectives": list(lesson.get("objectives") or [])[:4],
                "principles": list(lesson.get("principles") or [])[:3],
                "safety": list(lesson.get("safety") or [])[:4],
                "field_task": (lesson.get("field_task") or {}).get("title", ""),
                "sources": [
                    {
                        "title": source.get("title", ""),
                        "publisher": source.get("publisher", ""),
                        "url": source.get("url", ""),
                    }
                    for source in (lesson.get("sources") or [])[:2]
                ],
            }
        )
    return {
        "class_name": str(class_name or "").strip(),
        "experience": experience,
        "topics": items,
        "total_minutes": total_minutes,
        "safety_stop_line": SAFETY_STOP_LINE,
        "source": "OffGrid Learning Center (read-only)",
    }


def format_lesson_plan(plan: Mapping[str, Any]) -> List[str]:
    lines = [
        f"Lesson plan{': ' + plan['class_name'] if plan.get('class_name') else ''}",
        f"  Topics: {len(plan.get('topics') or [])}  Estimated time: {plan.get('total_minutes')} minutes",
        "",
    ]
    for index, item in enumerate(plan.get("topics") or [], 1):
        lines.append(f"  {index}. {item['title']} ({item['estimated_minutes']} min, {item['domain']})")
        lines.append(f"     Goal: {item.get('summary', '')}")
        if item.get("objectives"):
            lines.append("     By the end, students can:")
            for goal in item["objectives"]:
                lines.append(f"       - {goal}")
        if item.get("safety"):
            lines.append("     Safety notes:")
            for note in item["safety"]:
                lines.append(f"       - {note}")
        if item.get("field_task"):
            lines.append(f"     Practice task: {item['field_task']}")
        lines.append("")
    lines.append(f"  {SAFETY_STOP_LINE}")
    return lines


def build_handout(topic_id: Any, experience: str = "beginner") -> Dict[str, Any]:
    """Create printable Markdown and HTML from one Learning Center topic."""
    data = read_topic_lesson(topic_id, experience=experience)
    topic = data["topic"]
    lesson = data["lesson"]
    title = str(topic.get("title") or topic_id)
    lines: List[str] = [f"# {title}", ""]
    if topic.get("summary"):
        lines.extend([str(topic["summary"]), ""])
    lines.append(
        f"Topic: {topic.get('domain', '')} · About {topic.get('estimated_minutes', 10)} minutes · "
        f"Risk: {topic.get('risk', 'low')}"
    )
    lines.append("")
    lines.append(f"> {SAFETY_STOP_LINE}")
    lines.append("")

    steps = [
        item
        for item in (lesson.get("steps") or [])
        if isinstance(item, dict) and item.get("prompt")
    ]
    objectives = list(lesson.get("objectives") or [])
    principles = list(lesson.get("principles") or [])
    safety = list(lesson.get("safety") or [])
    worked = lesson.get("worked_example") or {}
    field_task = lesson.get("field_task") or {}
    glossary = list(lesson.get("glossary") or [])
    sources = list(lesson.get("sources") or [])

    if objectives:
        lines.append("## What you will learn")
        lines.extend(f"- {item}" for item in objectives)
        lines.append("")
    if principles:
        lines.append("## Key ideas")
        lines.extend(f"- {item}" for item in principles)
        lines.append("")
    if safety:
        lines.append("## Safety first")
        lines.extend(f"- {item}" for item in safety)
        lines.append("")
    lines.append("## Learn by doing")
    if field_task:
        lines.append(f"**{field_task.get('title', 'Practice task')}**")
        if field_task.get("summary"):
            lines.append(str(field_task["summary"]))
        for index, step in enumerate(field_task.get("steps") or [], 1):
            lines.append(f"{index}. {step}")
        lines.append("")
    if worked and worked.get("prompt"):
        lines.append("### Worked example")
        lines.append(str(worked.get("prompt", "")))
        for item in worked.get("thinking") or []:
            lines.append(f"- {item}")
        if worked.get("answer"):
            lines.append(f"Answer: {worked['answer']}")
        lines.append("")
    questions = steps[:6]
    if questions:
        lines.append("## Practice questions")
        for index, item in enumerate(questions, 1):
            lines.append(f"{index}. {item.get('prompt')}")
        lines.append("")
        lines.append("## Answer notes (for the instructor)")
        for index, item in enumerate(questions, 1):
            answer = item.get("answer")
            if isinstance(answer, list):
                answer = ", ".join(str(part) for part in answer)
            if item.get("explanation"):
                lines.append(f"{index}. {item.get('explanation')}")
            elif answer:
                lines.append(f"{index}. {answer}")
            else:
                lines.append(f"{index}. Use your own words; the key ideas above are the check.")
        lines.append("")
    if glossary:
        lines.append("## Words to know")
        for item in glossary:
            if isinstance(item, dict):
                lines.append(f"- **{item.get('term', '')}**: {item.get('definition', '')}")
        lines.append("")
    if sources:
        lines.append("## Sources")
        for source in sources:
            if not isinstance(source, dict):
                continue
            bits = [str(source.get("title") or "Source")]
            if source.get("publisher"):
                bits.append(str(source["publisher"]))
            if source.get("url"):
                bits.append(str(source["url"]))
            lines.append("- " + " - ".join(bits))
            if source.get("attribution"):
                lines.append(f"  Attribution: {source['attribution']}")
            if source.get("license"):
                lines.append(f"  Licence: {source['license']}")
        lines.append("")
    lines.append(
        "Printed from the OffGrid Learning Center. Check your local rules, product "
        "manual, and emergency services before high-risk work."
    )
    markdown = "\n".join(lines).rstrip() + "\n"

    html_lines = [
        "<!doctype html>",
        '<html lang="en"><head><meta charset="utf-8">',
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">",
        f"<title>{html.escape(title)} - OffGrid handout</title>",
        "<style>body{font-family:system-ui,sans-serif;line-height:1.45;max-width:820px;margin:24px auto;padding:0 20px;color:#111}"
        "h1{font-size:1.7rem}h2{margin-top:1.3rem;border-bottom:1px solid #ccc}"
        ".safety{background:#fff5d6;border-left:5px solid #a66a00;padding:10px 14px;margin:12px 0}"
        "li{margin:4px 0}@media print{.safety{background:#fff;border-left:3px solid #000}body{margin:0;max-width:none}}</style>",
        "</head><body>",
        f"<h1>{html.escape(title)}</h1>",
    ]
    if topic.get("summary"):
        html_lines.append(f"<p>{html.escape(str(topic['summary']))}</p>")
    html_lines.append(f'<div class="safety"><strong>{html.escape(SAFETY_STOP_LINE)}</strong></div>')
    if objectives:
        html_lines.append("<h2>What you will learn</h2><ul>")
        html_lines.extend(f"<li>{html.escape(str(item))}</li>" for item in objectives)
        html_lines.append("</ul>")
    if principles:
        html_lines.append("<h2>Key ideas</h2><ul>")
        html_lines.extend(f"<li>{html.escape(str(item))}</li>" for item in principles)
        html_lines.append("</ul>")
    if safety:
        html_lines.append("<h2>Safety first</h2><ul>")
        html_lines.extend(f"<li>{html.escape(str(item))}</li>" for item in safety)
        html_lines.append("</ul>")
    if field_task:
        html_lines.append("<h2>Learn by doing</h2>")
        html_lines.append(f"<p><strong>{html.escape(str(field_task.get('title', 'Practice task')))}</strong></p>")
        steps_text = list(field_task.get("steps") or [])
        if steps_text:
            html_lines.append("<ol>")
            html_lines.extend(f"<li>{html.escape(str(item))}</li>" for item in steps_text)
            html_lines.append("</ol>")
    if questions:
        html_lines.append("<h2>Practice questions</h2><ol>")
        html_lines.extend(
            f"<li>{html.escape(str(item.get('prompt')))}</li>" for item in questions
        )
        html_lines.append("</ol>")
        html_lines.append("<h2>Answer notes (for the instructor)</h2><ol>")
        for item in questions:
            answer = item.get("answer")
            if isinstance(answer, list):
                answer = ", ".join(str(part) for part in answer)
            note = item.get("explanation") or answer or "Use your own words; check the key ideas."
            html_lines.append(f"<li>{html.escape(str(note))}</li>")
        html_lines.append("</ol>")
    if glossary:
        html_lines.append("<h2>Words to know</h2><ul>")
        for item in glossary:
            if isinstance(item, dict):
                html_lines.append(
                    f"<li><strong>{html.escape(str(item.get('term', '')))}</strong>: "
                    f"{html.escape(str(item.get('definition', '')))}</li>"
                )
        html_lines.append("</ul>")
    if sources:
        html_lines.append("<h2>Sources</h2><ul>")
        for source in sources:
            if not isinstance(source, dict):
                continue
            label = " - ".join(
                part
                for part in (
                    str(source.get("title") or "Source"),
                    str(source.get("publisher") or ""),
                    str(source.get("url") or ""),
                )
                if part
            )
            html_lines.append(f"<li>{html.escape(label)}</li>")
        html_lines.append("</ul>")
    html_lines.append(
        "<p><small>Printed from the OffGrid Learning Center. Check your local rules, "
        "product manual, and emergency services before high-risk work.</small></p>"
    )
    html_lines.append("</body></html>")
    return {
        "topic_id": topic.get("id", str(topic_id)),
        "title": title,
        "markdown": markdown,
        "html": "\n".join(html_lines) + "\n",
        "safety_stop_line": SAFETY_STOP_LINE,
        "source": "OffGrid Learning Center (read-only)",
        "sources": sources,
    }


def _new_class(class_name: str) -> Dict[str, Any]:
    return {
        "schema": 1,
        "class_name": _slug(class_name, "class name"),
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
        "students": {},
    }


def _read_class(path: Path, class_name: str) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise TeachError(
            f"no class named {class_name!r} yet. Create it with: offgrid teach class-create NAME"
        ) from None
    except (OSError, ValueError) as exc:
        raise TeachError(f"the class file could not be read: {exc}") from None
    if not isinstance(data, dict) or not isinstance(data.get("students"), dict):
        raise TeachError("the class file is damaged or has an unexpected format")
    return data


def _write_class(path: Path, data: Dict[str, Any]) -> None:
    from .private import ensure_private_dir, harden_file, write_private_text

    try:
        ensure_private_dir(path.parent)
        write_private_text(path, json.dumps(data, indent=2, sort_keys=True) + "\n")
        harden_file(path)
    except OSError as exc:
        raise TeachError(f"could not save class progress: {exc}") from None


def create_class(workspace: Any, class_name: str) -> Dict[str, Any]:
    path = _class_path(workspace, class_name)
    name = _slug(class_name, "class name")
    if path.exists():
        raise TeachError(
            f"class {name!r} already exists. Open it with: offgrid teach class-show NAME"
        )
    data = _new_class(name)
    _write_class(path, data)
    return data


def record_progress(
    workspace: Any,
    class_name: str,
    student: str,
    topic_id: str,
    status: str,
    note: str = "",
) -> Dict[str, Any]:
    path = _class_path(workspace, class_name)
    data = _read_class(path, class_name)
    student_name = _slug(student, "student name")
    state = str(status or "").strip().lower()
    if state not in PROGRESS_STATES:
        raise TeachError("status must be one of: " + ", ".join(PROGRESS_STATES))
    topic = _topic_or_error(topic_id)
    topic_key = str(topic.get("id"))
    students = data.setdefault("students", {})
    entry = students.setdefault(student_name, {"topics": {}})
    entry.setdefault("topics", {})[topic_key] = {
        "status": state,
        "note": str(note or "")[:200],
        "updated_at": _now_iso(),
    }
    data["updated_at"] = _now_iso()
    _write_class(path, data)
    return {
        "class_name": data["class_name"],
        "student": student_name,
        "topic_id": topic_key,
        "topic_title": topic.get("title", topic_key),
        "status": state,
        "note": str(note or "")[:200],
        "updated_at": data["updated_at"],
    }


def class_summary(workspace: Any, class_name: str) -> Dict[str, Any]:
    path = _class_path(workspace, class_name)
    data = _read_class(path, class_name)
    students_out: List[Dict[str, Any]] = []
    status_counts = {state: 0 for state in PROGRESS_STATES}
    for student_name in sorted(data.get("students") or {}):
        topics = (data["students"][student_name].get("topics") or {})
        topic_rows = []
        for topic_key in sorted(topics):
            row = topics[topic_key]
            status = str(row.get("status") or "not_started")
            status_counts[status] = status_counts.get(status, 0) + 1
            topic_title = topic_key
            topic = learning_content.topic_by_id(topic_key)
            if isinstance(topic, dict):
                topic_title = str(topic.get("title") or topic_key)
            topic_rows.append(
                {
                    "topic_id": topic_key,
                    "title": topic_title,
                    "status": status,
                    "note": row.get("note", ""),
                    "updated_at": row.get("updated_at", ""),
                }
            )
        students_out.append({"student": student_name, "topics": topic_rows})
    return {
        "class_name": data.get("class_name", class_name),
        "created_at": data.get("created_at", ""),
        "updated_at": data.get("updated_at", ""),
        "students": students_out,
        "status_counts": status_counts,
        "source": "local class progress file (no account, no cloud)",
    }


def format_class_summary(summary: Mapping[str, Any]) -> List[str]:
    lines = [
        f"Class: {summary.get('class_name', '')}",
        f"  Stored locally. Updated: {summary.get('updated_at', '')}",
    ]
    counts = summary.get("status_counts") or {}
    lines.append(
        "  Progress: "
        + ", ".join(f"{state.replace('_', ' ')} {counts.get(state, 0)}" for state in PROGRESS_STATES)
    )
    students = summary.get("students") or []
    if not students:
        lines.append("  No student progress recorded yet.")
    for student in students:
        lines.append(f"  Student: {student['student']}")
        if not student.get("topics"):
            lines.append("    No topics recorded yet.")
        for row in student.get("topics") or []:
            note = f" - {row['note']}" if row.get("note") else ""
            lines.append(f"    - {row['title']}: {row['status'].replace('_', ' ')}{note}")
    return lines
