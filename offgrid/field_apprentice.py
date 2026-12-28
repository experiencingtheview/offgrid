"""Apprentice Mode: guided first-time tasks with checklists and stop lines.

The guided tasks reuse the existing offline field checklists from
:mod:`offgrid.field_mode`, so safety text is not copied into a second place.
Starting a session saves a snapshot of the checklist steps and stop lines.
The apprentice and mentor names need explicit consent, and consent can be
withdrawn; withdrawn sessions keep the record, hide the labels and consenting-person label, and mark consent withdrawn.

This is a checklist helper, not a course, certificate or proof of competence.
It never performs a physical task, runs commands or contacts anyone.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple

from . import field_mode
from .field_p5common import (
    clean,
    fail,
    load_state,
    log_event,
    new_id,
    print_json,
    safety_block,
    safety_lines,
    save_state,
    stamp,
)
from .field_sources import source_records

STATE_FILENAME = "apprentice.json"
SCHEMA_VERSION = 1
MAX_SESSIONS = 500
MAX_NAME = 120
MAX_NOTE = 500

SOURCE_IDS: Tuple[str, ...] = (
    "ready-plan",
    "nws-heat",
    "nws-cold",
    "cdc-co",
    "cdc-water-safe",
    "osha-1910-133",
    "osha-1910-212",
)

LIMITS = (
    "Apprentice Mode is a guided checklist, not a course, certificate, license "
    "or proof that a person is competent. A mentor must watch and stop unsafe "
    "work. The guided tasks reuse the offline field checklists and keep their "
    "stop lines. Apprentice and mentor names need explicit consent and can be "
    "withdrawn; withdrawn sessions hide the labels and consent marker and keep "
    "the record. Data stays local and unencrypted."
)

PRIVACY_NOTE = (
    "Apprentice names, mentor names, checklist notes and session history stay "
    "on this machine. No account, cloud service, telemetry or messaging is used."
)

SAFETY = safety_block(
    "guided_first_time_work",
    why=(
        "A first-time task can involve water, fire, electricity, tools, heat, "
        "cold or heights. A checklist can be read too fast, and a mentor can "
        "miss a hazard. Injury, shock, burns, carbon monoxide or contaminated "
        "water can follow a small mistake."
    ),
    recognize=(
        "A step skipped or rushed; no mentor nearby; missing eye, hand or "
        "breathing protection; a generator or fuel heater near a door, window or "
        "garage; sparks, smoke, a burning smell, a swollen battery or a damaged "
        "cord; flood water, ice, lightning or extreme heat or cold; unclear "
        "water; a person who feels unsure, dizzy or unwell."
    ),
    safe_procedure=(
        "Read the whole checklist and all stop lines before starting. Have a "
        "mentor watch the first attempt and keep the area clear. Wear the right "
        "protective gear. Do low-risk steps first and do not touch live mains "
        "wiring, open a service panel, climb a risky roof or enter flood water. "
        "Keep generators outdoors and away from windows, doors and vents. Follow "
        "official guidance for water, heat, cold and first aid. Stop at any step "
        "that feels unsafe and ask a qualified person."
    ),
    stop_and_get_help=(
        "Stop for fire, smoke, fumes, a shock, deep cut, burn, eye injury, a fall "
        "or chest pain. Call local emergency services and follow dispatcher "
        "instructions. Do not continue the task until a qualified person says it "
        "is safe."
    ),
    source_ids=SOURCE_IDS,
)


class ApprenticeError(ValueError):
    """A plain-language Apprentice Mode input problem."""


class ApprenticeRefused(ApprenticeError):
    """An owner action was refused to keep consent, order or limits honest."""


def _step_number(value: Any) -> int:
    if isinstance(value, bool):
        raise ApprenticeError("step must be a whole number from 1 to the number of steps")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ApprenticeError("step must be a whole number from 1 to the number of steps") from None
    if str(value).strip() != str(number):
        raise ApprenticeError("step must be a whole number from 1 to the number of steps")
    return number


def _guided_tasks() -> List[Dict[str, Any]]:
    tasks: List[Dict[str, Any]] = []
    for row in field_mode.field_checklists():
        tasks.append(
            {
                "id": row["id"],
                "title": row["title"],
                "summary": row["summary"],
                "steps": list(row["steps"]),
                "stop_conditions": list(row["stop_conditions"]),
                "reviewed_at": row.get("reviewed_at", ""),
            }
        )
    return tasks


class ApprenticeMode:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _load(self) -> Dict[str, Any]:
        state = load_state(self.root, STATE_FILENAME, {})
        if state.get("version") != SCHEMA_VERSION:
            return {"version": SCHEMA_VERSION, "sessions": []}
        rows = state.get("sessions") if isinstance(state.get("sessions"), list) else []
        return {
            "version": SCHEMA_VERSION,
            "sessions": [dict(row) for row in rows if isinstance(row, dict)],
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=ApprenticeError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "apprentice-mode", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def tasks(self) -> Dict[str, Any]:
        return {
            "ok": True,
            "tasks": _guided_tasks(),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def _find(self, state: Mapping[str, Any], session_id: Any) -> Dict[str, Any]:
        ident = clean(session_id, 60)
        for row in state["sessions"]:
            if row.get("id") == ident:
                return row
        raise ApprenticeError("session not found: " + (ident or "(missing)"))

    @staticmethod
    def _view(row: Mapping[str, Any]) -> Dict[str, Any]:
        item = dict(row)
        item["steps"] = [dict(step) for step in row.get("steps") or [] if isinstance(step, Mapping)]
        item["stop_lines"] = list(row.get("stop_lines") or [])
        if item.get("names_withdrawn"):
            item["names_hidden"] = True
            item["apprentice"] = "withdrawn"
            item["mentor"] = "withdrawn"
            item["consent"] = False
            item["consent_by"] = "withdrawn"
        else:
            item["names_hidden"] = False
        return item

    def start(
        self,
        task_id: Any,
        *,
        apprentice: Any,
        mentor: Any,
        consent: bool = False,
        consent_by: Any = "",
    ) -> Dict[str, Any]:
        if consent is not True:
            raise ApprenticeRefused(
                "Starting an Apprentice Mode session needs explicit consent to record the names. "
                "Add --consent and --consent-by."
            )
        clean_apprentice = clean(apprentice, MAX_NAME)
        clean_mentor = clean(mentor, MAX_NAME)
        if not clean_apprentice or not clean_mentor:
            raise ApprenticeError("apprentice and mentor names or labels are required")
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise ApprenticeError("consent-by is required: name the person who gave consent")
        try:
            task = field_mode.get_field_checklist(task_id, None)
        except field_mode.FieldModeError as exc:
            raise ApprenticeError(str(exc)) from None
        state = self._load()
        if len(state["sessions"]) >= MAX_SESSIONS:
            raise ApprenticeRefused("session list is full; no sessions were deleted")
        row = {
            "id": new_id("session", [item.get("id") for item in state["sessions"]]),
            "task_id": task["id"],
            "task_title": task["title"],
            "apprentice": clean_apprentice,
            "mentor": clean_mentor,
            "consent": True,
            "consent_by": by,
            "consent_at": self._now(),
            "names_withdrawn": False,
            "names_withdrawn_at": "",
            "status": "active",
            "steps": [
                {"number": index, "text": str(text), "done": False, "done_at": "", "note": ""}
                for index, text in enumerate(task["steps"], 1)
            ],
            "stop_lines": list(task["stop_conditions"]),
            "created_at": self._now(),
            "completed_at": "",
            "stopped_at": "",
            "stop_reason": "",
        }
        state["sessions"].append(row)
        self._save(state)
        self._log("decision", "Apprentice session started", str(task["title"]), session_id=row["id"])
        return {
            "ok": True,
            "session": self._view(row),
            "message": "Read every step and stop line before starting. A mentor must watch.",
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    def step_done(self, session_id: Any, step: Any, *, note: Any = "") -> Dict[str, Any]:
        number = _step_number(step)
        state = self._load()
        row = self._find(state, session_id)
        if row.get("status") != "active":
            raise ApprenticeRefused("that session is not active")
        steps = [item for item in row.get("steps") or [] if isinstance(item, Mapping)]
        if number < 1 or number > len(steps):
            raise ApprenticeError(f"step must be between 1 and {len(steps)}")
        target = steps[number - 1]
        if target.get("done"):
            raise ApprenticeRefused("that step is already done")
        for item in steps[: number - 1]:
            if not item.get("done"):
                raise ApprenticeRefused(
                    f"complete step {item.get('number')} before step {number}"
                )
        target["done"] = True
        target["done_at"] = self._now()
        target["note"] = clean(note, MAX_NOTE)
        self._save(state)
        self._log("action", "Apprentice checklist step done", f"{row['task_title']} step {number}", session_id=row["id"])
        return {
            "ok": True,
            "session": self._view(row),
            "stop_lines": list(row.get("stop_lines") or []),
            "message": "Step recorded. Stop if any stop line applies.",
        }

    def stop(self, session_id: Any, *, reason: Any = "") -> Dict[str, Any]:
        clean_reason = clean(reason, MAX_NOTE)
        if not clean_reason:
            raise ApprenticeError("say why the task stopped with --reason")
        state = self._load()
        row = self._find(state, session_id)
        if row.get("status") != "active":
            raise ApprenticeRefused("that session is not active")
        row["status"] = "stopped"
        row["stopped_at"] = self._now()
        row["stop_reason"] = clean_reason
        self._save(state)
        self._log("decision", "Apprentice session stopped", f"{row['task_title']}: {clean_reason}", session_id=row["id"])
        return {
            "ok": True,
            "session": self._view(row),
            "message": "Session stopped. Do not continue the task. Get help if anyone is in danger.",
        }

    def complete(self, session_id: Any, *, confirm: bool = False) -> Dict[str, Any]:
        if confirm is not True:
            raise ApprenticeRefused("Completing a session needs --confirm from the mentor.")
        state = self._load()
        row = self._find(state, session_id)
        if row.get("status") == "stopped":
            raise ApprenticeRefused("that session was stopped; start a new session instead")
        if row.get("status") == "completed":
            raise ApprenticeRefused("that session is already complete")
        steps = [item for item in row.get("steps") or [] if isinstance(item, Mapping)]
        missing = [int(item.get("number") or 0) for item in steps if not item.get("done")]
        if missing:
            raise ApprenticeRefused(
                "not all steps are done; next step is " + str(missing[0])
            )
        row["status"] = "completed"
        row["completed_at"] = self._now()
        self._save(state)
        self._log("observation", "Apprentice session completed", row["task_title"], session_id=row["id"])
        return {
            "ok": True,
            "session": self._view(row),
            "message": "Checklist complete. This is not a certificate or proof of competence.",
            "limits": LIMITS,
        }

    def withdraw_names(self, session_id: Any) -> Dict[str, Any]:
        state = self._load()
        row = self._find(state, session_id)
        if row.get("names_withdrawn"):
            raise ApprenticeRefused("those names are already withdrawn")
        row["apprentice"] = "withdrawn"
        row["mentor"] = "withdrawn"
        row["consent"] = False
        row["consent_by"] = "withdrawn"
        row["names_withdrawn"] = True
        row["names_withdrawn_at"] = self._now()
        if row.get("status") == "active":
            row["status"] = "stopped"
            row["stopped_at"] = self._now()
            row["stop_reason"] = "consent withdrawn"
        self._save(state)
        self._log("decision", "Apprentice session names withdrawn", "", session_id=row["id"])
        return {
            "ok": True,
            "session": self._view(row),
            "message": "Names withdrawn. The session record is kept; labels and the consent marker are hidden.",
        }

    def show(self, session_id: Any) -> Dict[str, Any]:
        state = self._load()
        row = self._find(state, session_id)
        return {
            "ok": True,
            "session": self._view(row),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def sessions(self) -> List[Dict[str, Any]]:
        return [self._view(row) for row in self._load()["sessions"]]

    def status(self) -> Dict[str, Any]:
        rows = self.sessions()
        return {
            "ok": True,
            "session_count": len(rows),
            "active_count": sum(1 for row in rows if row.get("status") == "active"),
            "completed_count": sum(1 for row in rows if row.get("status") == "completed"),
            "stopped_count": sum(1 for row in rows if row.get("status") == "stopped"),
            "sessions": rows,
            "tasks": _guided_tasks(),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_session(self, row: Mapping[str, Any]) -> str:
        lines = [
            f"{row.get('task_title')}  [{row.get('id')}]  status={row.get('status')}",
        ]
        if row.get("names_withdrawn"):
            lines.append("Names: withdrawn")
        else:
            lines.append(f"Apprentice: {row.get('apprentice')}  Mentor: {row.get('mentor')}")
        for step in row.get("steps") or []:
            mark = "x" if step.get("done") else " "
            lines.append(f"[{mark}] {step.get('number')}. {step.get('text')}")
            if step.get("note"):
                lines.append(f"    note: {step.get('note')}")
        lines.append("STOP LINES:")
        for note in row.get("stop_lines") or []:
            lines.append("- " + str(note))
        if row.get("stop_reason"):
            lines.append("Stopped: " + str(row["stop_reason"]))
        lines.append("Checklist helper only. Not a certificate or proof of competence.")
        return "\n".join(lines)

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = [
            "Apprentice Mode (guided checklists with stop lines)",
            f"Guided tasks: {len(data.get('tasks') or [])}  Sessions: {data.get('session_count', 0)}  "
            f"Active: {data.get('active_count', 0)}  Completed: {data.get('completed_count', 0)}  "
            f"Stopped: {data.get('stopped_count', 0)}",
        ]
        for row in data.get("sessions") or []:
            who = "names withdrawn" if row.get("names_withdrawn") else f"{row.get('apprentice')} with {row.get('mentor')}"
            lines.append(f"- {row.get('id')}  {row.get('task_title')}  {row.get('status')}  {who}")
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "tasks",
            "start",
            "show",
            "step-done",
            "stop",
            "complete",
            "session-revoke",
            "sessions",
            "status",
            "safety",
            "sources",
        ],
        help="tasks, start, show, step-done, stop, complete, session-revoke, sessions, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="task id or session id")
    parser.add_argument("--session", default="", help="session id")
    parser.add_argument("--task", default="", help="start: guided task id")
    parser.add_argument("--apprentice", default="", help="start: apprentice name or label")
    parser.add_argument("--mentor", default="", help="start: mentor name or label")
    parser.add_argument("--consent", action="store_true", help="start: explicit consent to record the names")
    parser.add_argument("--consent-by", dest="consent_by", default="", help="name of the person who gave consent")
    parser.add_argument("--step", default="", help="step-done: step number")
    parser.add_argument("--note", default="", help="step-done: short note")
    parser.add_argument("--reason", default="", help="stop: why the task stopped")
    parser.add_argument("--confirm", action="store_true", help="complete: mentor confirms all steps are done")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    mode = ApprenticeMode(workspace)
    try:
        if action == "tasks":
            data = mode.tasks()
            if as_json:
                print_json(data)
            elif not data["tasks"]:
                print("No guided tasks are available.")
            else:
                for row in data["tasks"]:
                    print(f"- {row['id']}  {row['title']}  ({len(row['steps'])} steps)")
                    print("  " + str(row["summary"]))
            return 0
        if action == "start":
            task_id = str(getattr(args, "task", "") or "").strip() or value
            result = mode.start(
                task_id,
                apprentice=getattr(args, "apprentice", ""),
                mentor=getattr(args, "mentor", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print(f"Started session {result['session']['id']}")
                print(mode.format_session(result["session"]))
            return 0
        if action == "show":
            ident = str(getattr(args, "session", "") or "").strip() or value
            result = mode.show(ident)
            if as_json:
                print_json(result)
            else:
                print(mode.format_session(result["session"]))
            return 0
        if action == "step-done":
            ident = str(getattr(args, "session", "") or "").strip() or value
            result = mode.step_done(ident, getattr(args, "step", ""), note=getattr(args, "note", ""))
            if as_json:
                print_json(result)
            else:
                session = result["session"]
                done = sum(1 for item in session.get("steps") or [] if item.get("done"))
                print(f"Step recorded. {done}/{len(session.get('steps') or [])} steps done.")
                for note in result.get("stop_lines") or []:
                    print("STOP: " + str(note))
            return 0
        if action == "stop":
            ident = str(getattr(args, "session", "") or "").strip() or value
            result = mode.stop(ident, reason=getattr(args, "reason", ""))
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "complete":
            ident = str(getattr(args, "session", "") or "").strip() or value
            result = mode.complete(ident, confirm=bool(getattr(args, "confirm", False)))
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "session-revoke":
            ident = str(getattr(args, "session", "") or "").strip() or value
            result = mode.withdraw_names(ident)
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "sessions":
            rows = mode.sessions()
            if as_json:
                print_json({"ok": True, "sessions": rows})
            elif not rows:
                print("No Apprentice Mode sessions are saved.")
            else:
                for row in rows:
                    who = "names withdrawn" if row.get("names_withdrawn") else f"{row.get('apprentice')} with {row.get('mentor')}"
                    print(f"{row['id']}  {row.get('task_title')}  {row.get('status')}  {who}")
            return 0
        if action == "status":
            data = mode.status()
            if as_json:
                print_json(data)
            else:
                print(mode.format_status(data))
            return 0
        if action == "safety":
            block = mode.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            rows = mode.sources()
            if as_json:
                print_json({"ok": True, "sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Apprentice Mode could not finish", "unknown action", as_json)
        return 2
    except ApprenticeError as exc:
        fail("Apprentice Mode could not finish", str(exc), as_json, refused=isinstance(exc, ApprenticeRefused))
        return 1 if isinstance(exc, ApprenticeRefused) else 2
    except (field_mode.FieldModeError, OSError, ValueError) as exc:
        fail("Apprentice Mode could not finish", str(exc), as_json)
        return 2


__all__ = [
    "ApprenticeError",
    "ApprenticeMode",
    "ApprenticeRefused",
    "LIMITS",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "add_arguments",
    "handle_cli",
]
