"""Tool Sharpening Coach: hand-tool sharpening log and stop cards.

This tool gives general hand-tool sharpening steps and records owner sessions.
It gives no angle or grit numbers and no powered sharpening procedure.  Grinder
sessions are refused unless the owner confirms a fitted guard, eye protection
and a wheel inspection.  Mower blades and grinders get a stop card that points
to the maker instructions or a qualified shop.  No hardware is controlled.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple

from .field_p5common import (
    fail,
    log_event,
    new_id,
    print_json,
    safety_block,
    safety_lines,
    save_state,
    stamp,
)
from .field_r13common import clean, load_state as load_strict_state, parse_stamp, rows
from .field_sources import source_records

STATE_FILENAME = "sharpening.json"
SCHEMA_VERSION = 1
MAX_TOOLS = 500
MAX_SESSIONS = 5000
MAX_NAME = 120
MAX_NOTE = 400
TOOL_KINDS: Tuple[str, ...] = ("axe", "knife", "scissors", "chisel", "pruners", "other")
COACH_KINDS: Tuple[str, ...] = TOOL_KINDS + ("mower_blade", "grinder")
METHODS: Tuple[str, ...] = ("file", "whetstone", "strop", "grinder", "other")
OUTCOMES: Tuple[str, ...] = ("better", "same", "worse", "unknown")
GUARD_STATES: Tuple[str, ...] = ("fitted", "missing", "not_applicable")
EYE_STATES: Tuple[str, ...] = ("yes", "no", "not_applicable")
WHEEL_STATES: Tuple[str, ...] = ("yes", "no", "not_applicable")

SOURCE_IDS: Tuple[str, ...] = (
    "osha-1910-215",
    "osha-1910-133",
    "osha-1910-212",
)

LIMITS = (
    "Tool Sharpening Coach is a local log and general hand-tool guide only. It "
    "gives no edge angle, grit or powered sharpening procedure, does not inspect "
    "a tool or wheel and controls no equipment. Grinder sessions are refused "
    "without confirmed guard, eye protection and wheel inspection. Mower blade "
    "and grinder coach requests return a stop card. No prices are recorded. Data "
    "stays local and unencrypted."
)

PRIVACY_NOTE = (
    "Tool names, sharpening sessions and notes stay on this machine. No "
    "account, cloud service, telemetry or upload is used."
)

SAFETY = safety_block(
    "sharpening_edge_and_abrasive_wheel_safety",
    why=(
        "A sharp edge cuts people quickly when a tool slips. A chipped or bent "
        "blade, a loose handle or an unsteady work surface makes a slip more "
        "likely. Powered grinders and abrasive wheels can shatter, throw hot "
        "fragments, catch loose clothing or gloves and cause eye or face injury. "
        "Mower blades store spring energy and can cut hands or feet. Metal dust "
        "and sparks can irritate the lungs and start a fire."
    ),
    recognize=(
        "A cracked, chipped, bent or heavily rusted blade; a loose or cracked "
        "handle; an unsteady tool or work surface; fingers in front of the edge; "
        "no eye protection when filing, grinding or using a wheel; a grinder with "
        "a missing guard, work rest or tongue guard; a cracked wheel, wrong wheel "
        "speed or missing ring test; loose sleeves, jewelry or gloves near a "
        "spinning wheel; a mower with fuel or a battery connected or a blade still "
        "mounted; sparks near fuel, rags or dust."
    ),
    safe_procedure=(
        "For hand tools, read the maker's instructions for the edge angle and "
        "method, clean and dry the tool, secure it on a stable surface, keep "
        "fingers behind the cutting edge, use light passes, and wear eye "
        "protection when using a file, stone or powered tool. Wipe the edge, "
        "remove metal dust safely, oil or wax carbon steel as the maker says, and "
        "store the tool dry in a guard or sheath. For a grinder, use only a "
        "guarded machine with a properly adjusted work rest and tongue guard, "
        "inspect and ring test the wheel, confirm the rated speed, wear eye and "
        "face protection and keep loose clothing away. Read the grinder and wheel "
        "maker instructions. For a mower blade, follow the mower manual: "
        "disconnect the spark plug lead or battery, remove the blade safely and "
        "use a shop if you do not have the right tools. OffGrid gives no powered "
        "steps, angle or grit numbers."
    ),
    stop_and_get_help=(
        "Call local emergency services for a deep cut, severe bleeding, an eye "
        "injury, a crushed hand or foot, a fire, smoke, a shock or any medical "
        "emergency. Apply firm steady pressure to bleeding and do not remove an "
        "object stuck in a wound. Stop using a cracked, chipped or unstable tool "
        "and ask a qualified repair shop or the maker."
    ),
    source_ids=SOURCE_IDS,
)


class SharpeningError(ValueError):
    """A plain-language sharpening input problem."""


class SharpeningRefused(SharpeningError):
    """An owner action was refused to keep safety or caps honest."""


def _choice(value: Any, allowed: Tuple[str, ...], label: str) -> str:
    text = clean(value, 40).lower().replace("-", "_").replace(" ", "_")
    if text not in allowed:
        raise SharpeningError(f"{label} must be one of: " + ", ".join(allowed))
    return text


def _hand_steps() -> List[str]:
    return [
        "Read the tool maker's instructions for the edge angle and sharpening method. OffGrid gives no angle or grit number.",
        "Clean and dry the tool, then set it on a stable, well-lit work surface.",
        "Secure the tool so it cannot slip. Keep fingers behind the cutting edge and keep the edge pointed away from your body.",
        "Wear eye protection when using a file, stone or powered tool. Wear cut-resistant gloves only if they do not make the tool unsteady.",
        "Use light passes at the maker's angle. Check the edge by looking along it, not by running a finger along it.",
        "Wipe off metal dust safely, oil or wax carbon steel as the maker says, and store the tool dry in a guard or sheath.",
        "Stop for a cracked, chipped or bent blade, a loose handle, or any powered tool with a missing guard.",
    ]


class SharpeningCoach:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now_seconds(self) -> float:
        try:
            return float(self.clock()) if callable(self.clock) else time.time()
        except Exception:  # noqa: BLE001 - keep timestamps usable with an odd clock
            return time.time()

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {"version": SCHEMA_VERSION, "tools": [], "sessions": []}

    def _load(self) -> Dict[str, Any]:
        state = load_strict_state(
            self.root,
            STATE_FILENAME,
            version=SCHEMA_VERSION,
            error_cls=SharpeningError,
            make_default=self._default,
        )
        return {
            "version": SCHEMA_VERSION,
            "tools": rows(state, "tools"),
            "sessions": rows(state, "sessions"),
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=SharpeningError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "sharpening", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def _find_tool(self, state: Mapping[str, Any], tool_id: Any) -> Dict[str, Any]:
        ident = clean(tool_id, 60)
        for row in state["tools"]:
            if row.get("id") == ident:
                return row
        raise SharpeningError("tool not found: " + (ident or "(missing)"))

    def add_tool(self, name: Any, *, kind: Any = "other", note: Any = "") -> Dict[str, Any]:
        clean_name = clean(name, MAX_NAME)
        if not clean_name:
            raise SharpeningError("tool name cannot be empty")
        clean_kind = _choice(kind, TOOL_KINDS, "kind")
        state = self._load()
        if len(state["tools"]) >= MAX_TOOLS:
            raise SharpeningRefused("tool list is full; no tools were deleted")
        row = {
            "id": new_id("tool", [item.get("id") for item in state["tools"]]),
            "name": clean_name,
            "kind": clean_kind,
            "note": clean(note, MAX_NOTE),
            "created_at": self._now(),
        }
        state["tools"].append(row)
        self._save(state)
        self._log("action", "Sharpening tool added", clean_name, tool_id=row["id"])
        return {"ok": True, "tool": row, "limits": LIMITS, "privacy_note": PRIVACY_NOTE}

    def list_tools(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in self._load()["tools"]]

    def add_session(
        self,
        tool_id: Any,
        *,
        method: Any = "whetstone",
        outcome: Any = "unknown",
        guard: Any = "not_applicable",
        eye_protection: Any = "not_applicable",
        wheel_inspected: Any = "not_applicable",
        note: Any = "",
        at: Any = "",
    ) -> Dict[str, Any]:
        clean_method = _choice(method, METHODS, "method")
        clean_outcome = _choice(outcome, OUTCOMES, "outcome")
        guard_state = _choice(guard, GUARD_STATES, "guard")
        eye_state = _choice(eye_protection, EYE_STATES, "eye-protection")
        wheel_state = _choice(wheel_inspected, WHEEL_STATES, "wheel-inspected")
        if clean_method == "grinder":
            problems: List[str] = []
            if guard_state != "fitted":
                problems.append("guard must be fitted")
            if eye_state != "yes":
                problems.append("eye protection must be used")
            if wheel_state != "yes":
                problems.append("the wheel must be inspected")
            if problems:
                raise SharpeningRefused(
                    "A powered grinder session was not saved: "
                    + ", ".join(problems)
                    + ". Stop. Fit the guard, use eye protection and inspect and ring test the wheel, "
                    "or use a qualified shop. OffGrid gives no powered sharpening steps."
                )
        state = self._load()
        tool = self._find_tool(state, tool_id)
        if len(state["sessions"]) >= MAX_SESSIONS:
            raise SharpeningRefused("sharpening session log is full; no sessions were deleted")
        now_seconds = self._now_seconds()
        at_seconds, at_stamp = parse_stamp(at, "at", SharpeningError, default_seconds=now_seconds)
        if at_seconds > now_seconds + 60:
            raise SharpeningError("session time cannot be in the future")
        row = {
            "id": new_id("session", [item.get("id") for item in state["sessions"]]),
            "tool_id": tool["id"],
            "method": clean_method,
            "outcome": clean_outcome,
            "guard": guard_state,
            "eye_protection": eye_state,
            "wheel_inspected": wheel_state,
            "note": clean(note, MAX_NOTE),
            "at": at_stamp,
            "created_at": self._now(),
        }
        state["sessions"].append(row)
        self._save(state)
        self._log("observation", "Sharpening session logged", f"{tool['name']}: {clean_method} {clean_outcome}", tool_id=tool["id"], session_id=row["id"])
        return {
            "ok": True,
            "session": row,
            "limits": LIMITS,
            "safety": self.safety(),
        }

    def list_sessions(self, *, tool_id: Any = "") -> List[Dict[str, Any]]:
        state = self._load()
        tools = {row.get("id"): row for row in state["tools"]}
        wanted = clean(tool_id, 60)
        out: List[Dict[str, Any]] = []
        for row in state["sessions"]:
            if wanted and row.get("tool_id") != wanted:
                continue
            item = dict(row)
            item["tool_name"] = tools.get(row.get("tool_id"), {}).get("name", "")
            out.append(item)
        return out

    def coach(self, kind: Any) -> Dict[str, Any]:
        coach_kind = _choice(kind, COACH_KINDS, "tool kind")
        if coach_kind == "mower_blade":
            return {
                "ok": True,
                "tool_kind": coach_kind,
                "stop_card": True,
                "steps": [],
                "message": (
                    "Stop. Follow the mower manual exactly: disconnect the spark plug lead or battery, "
                    "remove the blade safely, and use a qualified shop if you do not have the right "
                    "tools. Never reach under a mower or sharpen a mounted blade. OffGrid gives no "
                    "powered blade steps."
                ),
                "angles_or_grit": False,
                "powered_steps": False,
                "limits": LIMITS,
                "safety": self.safety(),
                "sources": self.sources(),
            }
        if coach_kind == "grinder":
            return {
                "ok": True,
                "tool_kind": coach_kind,
                "stop_card": True,
                "steps": [],
                "message": (
                    "Stop. Abrasive wheels need a proper guard, an adjusted work rest and tongue "
                    "guard, eye and face protection, a wheel inspection and ring test, and a wheel "
                    "rated for the machine speed. Read the grinder and wheel maker instructions or "
                    "use a qualified shop. OffGrid gives no powered grinding steps."
                ),
                "angles_or_grit": False,
                "powered_steps": False,
                "limits": LIMITS,
                "safety": self.safety(),
                "sources": self.sources(),
            }
        return {
            "ok": True,
            "tool_kind": coach_kind,
            "stop_card": False,
            "steps": _hand_steps(),
            "message": (
                "General hand-tool sharpening steps. Follow the tool maker's angle and method. "
                "OffGrid gives no angle or grit numbers and no powered sharpening steps."
            ),
            "angles_or_grit": False,
            "powered_steps": False,
            "limits": LIMITS,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def status(self) -> Dict[str, Any]:
        state = self._load()
        sessions = self.list_sessions()
        return {
            "ok": True,
            "tool_count": len(state["tools"]),
            "session_count": len(sessions),
            "grinder_session_count": sum(1 for row in sessions if row.get("method") == "grinder"),
            "recent_sessions": sessions[-10:],
            "powered_sharpening_instructions": False,
            "angles_or_grit": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = [
            "Tool Sharpening Coach (hand-tool guide and local log; no powered instructions)",
            f"Tools: {data.get('tool_count', 0)}  Sessions: {data.get('session_count', 0)}  "
            f"Grinder sessions: {data.get('grinder_session_count', 0)}",
        ]
        for row in data.get("recent_sessions") or []:
            lines.append(
                f"- {row.get('at')}  {row.get('tool_name')}  {row.get('method')}  "
                f"outcome={row.get('outcome')}"
            )
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "tool-add",
            "tool-list",
            "session-add",
            "session-list",
            "coach",
            "status",
            "safety",
            "sources",
        ],
        help="tool-add, tool-list, session-add, session-list, coach, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="tool name/id or coach tool kind")
    parser.add_argument("--tool", default="", help="tool id")
    parser.add_argument("--name", default="", help="tool-add: tool name")
    parser.add_argument("--kind", default="other", help="tool-add: " + ", ".join(TOOL_KINDS) + "; coach positional: " + ", ".join(COACH_KINDS))
    parser.add_argument("--method", default="whetstone", help="session-add: " + ", ".join(METHODS))
    parser.add_argument("--outcome", default="unknown", help="session-add: " + ", ".join(OUTCOMES))
    parser.add_argument("--guard", default="not_applicable", help="session-add: " + ", ".join(GUARD_STATES))
    parser.add_argument("--eye-protection", dest="eye_protection", default="not_applicable", help="session-add: " + ", ".join(EYE_STATES))
    parser.add_argument("--wheel-inspected", dest="wheel_inspected", default="not_applicable", help="session-add: " + ", ".join(WHEEL_STATES))
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--at", default="", help="session-add: ISO UTC time (default now)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    coach = SharpeningCoach(workspace)
    try:
        if action == "tool-add":
            result = coach.add_tool(
                str(getattr(args, "name", "") or "").strip() or value,
                kind=getattr(args, "kind", "other"),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["tool"]
                print(f"Added tool {row['id']}  {row['name']}  kind={row['kind']}")
            return 0
        if action == "tool-list":
            list_rows = coach.list_tools()
            if as_json:
                print_json({"ok": True, "tools": list_rows})
            elif not list_rows:
                print("No sharpening tools are saved.")
            else:
                for row in list_rows:
                    print(f"{row['id']}  {row['name']}  kind={row['kind']}  {row.get('note', '')}".rstrip())
            return 0
        if action == "session-add":
            ident = str(getattr(args, "tool", "") or "").strip() or value
            result = coach.add_session(
                ident,
                method=getattr(args, "method", "whetstone"),
                outcome=getattr(args, "outcome", "unknown"),
                guard=getattr(args, "guard", "not_applicable"),
                eye_protection=getattr(args, "eye_protection", "not_applicable"),
                wheel_inspected=getattr(args, "wheel_inspected", "not_applicable"),
                note=getattr(args, "note", ""),
                at=getattr(args, "at", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["session"]
                print(f"Logged session {row['id']}  {row['method']}  outcome={row['outcome']}  at {row['at']}")
            return 0
        if action == "session-list":
            ident = str(getattr(args, "tool", "") or "").strip()
            list_rows = coach.list_sessions(tool_id=ident)
            if as_json:
                print_json({"ok": True, "sessions": list_rows})
            elif not list_rows:
                print("No sharpening sessions are saved.")
            else:
                for row in list_rows:
                    print(
                        f"{row['id']}  {row.get('tool_name')}  {row['method']}  "
                        f"outcome={row['outcome']}  at {row['at']}"
                    )
            return 0
        if action == "coach":
            kind = value or str(getattr(args, "kind", "other") or "other")
            result = coach.coach(kind)
            if as_json:
                print_json(result)
            else:
                print(f"Tool Sharpening Coach: {result['tool_kind']}")
                print(result["message"])
                for index, step in enumerate(result.get("steps") or [], start=1):
                    print(f"{index}. {step}")
                print(result["limits"])
            return 0
        if action == "status":
            data = coach.status()
            if as_json:
                print_json(data)
            else:
                print(coach.format_status(data))
            return 0
        if action == "safety":
            block = coach.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            list_rows = coach.sources()
            if as_json:
                print_json({"ok": True, "sources": list_rows})
            else:
                for row in list_rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Tool Sharpening Coach could not finish", "unknown action", as_json)
        return 2
    except SharpeningError as exc:
        fail("Tool Sharpening Coach could not finish", str(exc), as_json, refused=isinstance(exc, SharpeningRefused))
        return 1 if isinstance(exc, SharpeningRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Tool Sharpening Coach could not finish", str(exc), as_json)
        return 2


__all__ = [
    "COACH_KINDS",
    "GUARD_STATES",
    "LIMITS",
    "METHODS",
    "OUTCOMES",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "TOOL_KINDS",
    "SharpeningCoach",
    "SharpeningError",
    "SharpeningRefused",
    "add_arguments",
    "handle_cli",
]
