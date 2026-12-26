"""Tool library ledger: borrowed tools, due dates, condition photos and mesh exchange.

This is a small local record of the tools a household or camp lends out.  It
keeps everything under ``.offgrid/field/`` in the workspace and never uses the
network, an account, an API key, telemetry or a cloud service.

What it does:

* tracks each tool, who borrowed it, when it is due back and its condition;
* copies a condition photo into private local state and records its SHA-256;
* marks a tool overdue when its due date has passed;
* can send and receive a bounded tool list over the existing
  ``field_convoy.LocalRadioTransport`` file-backed radio interface.  A real
  Meshtastic bridge can implement the same ``Transport`` later.

Honest limits:

* Sharing over the mesh is off by default and needs explicit consent.  The
  shared ledger includes tool names, notes, borrower names and due dates.
* Mesh exchange uses the same local radio envelope layer as convoy mode.  No
  real radio hardware has been tested, and coverage is not promised.
* OffGrid does not identify tools from photos.  A photo is a private reference
  file for a person to look at; original photos are never changed or deleted.
* This is a lending helper, not insurance or a legal record.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from .field_convoy import ConvoyError, LocalRadioTransport
from .field_log import FieldLogError, record as log_record
from .path_safety import is_link_like
from .private import harden_file
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "tools.json"
PHOTO_DIRECTORY = "photos"
DEFAULT_RADIO_FILE = "tool-radio.jsonl"
SCHEMA_VERSION = 1
MESH_TYPE = "offgrid-tool-ledger/1"
MESH_VERSION = 1

MAX_NAME = 120
MAX_CATEGORY = 80
MAX_BORROWER = 80
MAX_NOTE = 500
MAX_TOOLS = 500
MAX_EVENTS = 50
MAX_PHOTO_BYTES = 20 * 1024 * 1024
PHOTO_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic")

_ID_RE = re.compile(r"^[a-f0-9]{6,16}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ToolLedgerError(ValueError):
    """A plain-language tool ledger problem that a person can fix."""


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).split())
    return text[:limit]


def _require_text(value: Any, label: str, limit: int) -> str:
    text = _clean(value, limit)
    if not text:
        raise ToolLedgerError(f"{label} cannot be empty")
    return text


def _state_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _photo_root(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / "tools" / PHOTO_DIRECTORY


def _radio_path(root: Path, path: Any = None) -> Path:
    if path is None or str(path).strip() == "":
        return Path(root).expanduser() / STATE_DIRECTORY / DEFAULT_RADIO_FILE
    return Path(path).expanduser()


def _as_date(value: Any) -> date:
    text = str(value or "").strip()
    if not _DATE_RE.match(text):
        raise ToolLedgerError("due date must look like YYYY-MM-DD")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ToolLedgerError("due date is not a real calendar date") from None


def _today(clock: Optional[Callable[[], float]] = None) -> date:
    try:
        seconds = float(clock()) if callable(clock) else None
    except Exception:  # noqa: BLE001 - keep the ledger usable if a clock fails
        seconds = None
    if seconds is None:
        return date.today()
    try:
        return datetime.fromtimestamp(seconds, timezone.utc).date()
    except (OverflowError, OSError, ValueError):
        return date.today()


def _log(root: Path, category: str, title: str, detail: str, **meta: Any) -> None:
    try:
        log_record(root, category, "tools", title, detail, meta=meta)
    except FieldLogError:
        pass


def _empty_tool(tool_id: str, name: str, *, clock: Optional[Callable[[], float]]) -> Dict[str, Any]:
    stamp = utc_stamp(clock)
    return {
        "id": tool_id,
        "name": name,
        "category": "",
        "notes": "",
        "status": "available",
        "borrower": "",
        "lent_at": "",
        "due_date": "",
        "returned_at": "",
        "condition_events": [],
        "created_at": stamp,
        "updated_at": stamp,
    }


def _clean_event(raw: Any, *, clock: Optional[Callable[[], float]]) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return None
    event: Dict[str, Any] = {
        "type": _clean(raw.get("type"), 20) or "condition",
        "at": _clean(raw.get("at"), 40) or utc_stamp(clock),
        "note": _clean(raw.get("note"), MAX_NOTE),
    }
    photo = raw.get("photo")
    if isinstance(photo, Mapping):
        cleaned_photo = {
            "name": _clean(photo.get("name"), MAX_NAME),
            "path": _clean(photo.get("path"), 300),
            "sha256": _clean(photo.get("sha256"), 64),
            "bytes": 0,
        }
        try:
            cleaned_photo["bytes"] = max(0, int(photo.get("bytes") or 0))
        except (TypeError, ValueError):
            cleaned_photo["bytes"] = 0
        if cleaned_photo["path"] and cleaned_photo["sha256"]:
            event["photo"] = cleaned_photo
    for key in ("borrower", "due_date"):
        value = _clean(raw.get(key), MAX_BORROWER if key == "borrower" else 20)
        if value:
            event[key] = value
    return event


def _clean_tool(raw: Any, *, clock: Optional[Callable[[], float]]) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return None
    tool_id = _clean(raw.get("id"), 16).lower()
    name = _clean(raw.get("name"), MAX_NAME)
    if not _ID_RE.match(tool_id) or not name:
        return None
    tool: Dict[str, Any] = {
        "id": tool_id,
        "name": name,
        "category": _clean(raw.get("category"), MAX_CATEGORY),
        "notes": _clean(raw.get("notes"), MAX_NOTE),
        "status": "borrowed" if raw.get("status") == "borrowed" else "available",
        "borrower": _clean(raw.get("borrower"), MAX_BORROWER),
        "lent_at": _clean(raw.get("lent_at"), 40),
        "due_date": "",
        "returned_at": _clean(raw.get("returned_at"), 40),
        "condition_events": [],
        "created_at": _clean(raw.get("created_at"), 40) or utc_stamp(clock),
        "updated_at": _clean(raw.get("updated_at"), 40) or utc_stamp(clock),
    }
    due = _clean(raw.get("due_date"), 20)
    if due:
        try:
            _as_date(due)
        except ToolLedgerError:
            due = ""
    tool["due_date"] = due if tool["status"] == "borrowed" else ""
    if tool["status"] != "borrowed":
        tool["borrower"] = ""
        tool["lent_at"] = ""
        if not tool["due_date"]:
            tool["due_date"] = ""
    events = raw.get("condition_events")
    if isinstance(events, list):
        cleaned = [_clean_event(item, clock=clock) for item in events[:MAX_EVENTS]]
        tool["condition_events"] = [item for item in cleaned if item]
    return tool


def _sanitize_for_mesh(raw: Any) -> Optional[Dict[str, Any]]:
    """Accept only plain, bounded tool fields from another rig."""
    if not isinstance(raw, Mapping):
        return None
    tool_id = _clean(raw.get("id"), 16).lower()
    name = _clean(raw.get("name"), MAX_NAME)
    if not _ID_RE.match(tool_id) or not name:
        return None
    due = _clean(raw.get("due_date"), 20)
    if due:
        try:
            _as_date(due)
        except ToolLedgerError:
            due = ""
    status = "borrowed" if raw.get("status") == "borrowed" else "available"
    events: List[Dict[str, Any]] = []
    raw_events = raw.get("condition_events")
    if isinstance(raw_events, list):
        for item in raw_events[:MAX_EVENTS]:
            cleaned = _clean_event(item, clock=None)
            if cleaned:
                # Photo paths from another rig are references only; never read them.
                cleaned.pop("photo", None)
                events.append(cleaned)
    return {
        "id": tool_id,
        "name": name,
        "category": _clean(raw.get("category"), MAX_CATEGORY),
        "notes": _clean(raw.get("notes"), MAX_NOTE),
        "status": status,
        "borrower": _clean(raw.get("borrower"), MAX_BORROWER) if status == "borrowed" else "",
        "lent_at": _clean(raw.get("lent_at"), 40) if status == "borrowed" else "",
        "due_date": due if status == "borrowed" else "",
        "returned_at": _clean(raw.get("returned_at"), 40),
        "condition_events": events,
        "created_at": _clean(raw.get("created_at"), 40) or utc_stamp(),
        "updated_at": _clean(raw.get("updated_at"), 40) or utc_stamp(),
    }


# ---------------------------------------------------------------------------
# ledger
# ---------------------------------------------------------------------------
class ToolLedger:
    """Local tool lending ledger with optional explicit mesh exchange."""

    def __init__(self, root: Any, *, clock: Optional[Callable[[], float]] = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    # -- persistence --------------------------------------------------------
    def _load(self) -> Dict[str, Any]:
        raw = read_private_json(self.root, _state_path(self.root))
        state: Dict[str, Any] = {"version": SCHEMA_VERSION, "tools": []}
        if isinstance(raw, Mapping) and raw.get("version") == SCHEMA_VERSION:
            tools = raw.get("tools")
            if isinstance(tools, list):
                cleaned = [
                    _clean_tool(item, clock=self.clock)
                    for item in tools[:MAX_TOOLS]
                ]
                state["tools"] = [item for item in cleaned if item]
        return state

    def _save(self, state: Mapping[str, Any]) -> None:
        path = _state_path(self.root)
        if not safe_state_path(self.root, path):
            raise ToolLedgerError("the tool ledger path is not safe to write")
        write_private_json(
            self.root,
            path,
            {
                "version": SCHEMA_VERSION,
                "tools": list(state.get("tools") or [])[:MAX_TOOLS],
            },
            error_cls=ToolLedgerError,
            invalid_message="the tool ledger path is not safe to write",
            failure_prefix="the tool ledger could not be saved",
        )

    def _new_id(self, taken: set) -> str:
        for _attempt in range(20):
            candidate = uuid.uuid4().hex[:10]
            if candidate not in taken:
                return candidate
        raise ToolLedgerError("could not make a new tool id; try again")

    def _find_index(self, state: Mapping[str, Any], ident_or_name: Any) -> int:
        key = _clean(ident_or_name, MAX_NAME)
        if not key:
            raise ToolLedgerError("name a tool id or tool name")
        tools = state.get("tools") or []
        lowered = key.lower()
        exact = [index for index, item in enumerate(tools) if item.get("id") == lowered]
        if len(exact) == 1:
            return exact[0]
        names = [index for index, item in enumerate(tools) if str(item.get("name") or "").lower() == lowered]
        if len(names) == 1:
            return names[0]
        if len(names) > 1:
            raise ToolLedgerError(
                "more than one tool has that name; use its id instead"
            )
        raise ToolLedgerError(f"no tool found with id or name: {key}")

    # -- tools --------------------------------------------------------------
    def add(self, name: Any, category: Any = "", notes: Any = "") -> Dict[str, Any]:
        clean_name = _require_text(name, "tool name", MAX_NAME)
        state = self._load()
        tools = state["tools"]
        if len(tools) >= MAX_TOOLS:
            raise ToolLedgerError(
                f"the tool ledger is full ({MAX_TOOLS} tools); remove a tool before adding more"
            )
        tool = _empty_tool(
            self._new_id({item["id"] for item in tools}),
            clean_name,
            clock=self.clock,
        )
        tool["category"] = _clean(category, MAX_CATEGORY)
        tool["notes"] = _clean(notes, MAX_NOTE)
        tools.append(tool)
        self._save(state)
        _log(
            self.root,
            "action",
            "Added a tool to the ledger",
            f"Added {clean_name} (id {tool['id']}).",
            tool_id=tool["id"],
        )
        return dict(tool)

    def list(self) -> List[Dict[str, Any]]:
        return [dict(item) for item in self._load()["tools"]]

    def find(self, ident_or_name: Any) -> Dict[str, Any]:
        state = self._load()
        index = self._find_index(state, ident_or_name)
        return dict(state["tools"][index])

    def show(self, ident: Any) -> Dict[str, Any]:
        return self.find(ident)

    def lend(
        self,
        ident: Any,
        borrower: Any,
        due_date: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        clean_borrower = _require_text(borrower, "borrower name", MAX_BORROWER)
        due = _clean(due_date, 20)
        if due:
            _as_date(due)
        state = self._load()
        index = self._find_index(state, ident)
        tool = state["tools"][index]
        if tool.get("status") == "borrowed":
            raise ToolLedgerError(
                f"{tool['name']} is already lent to {tool.get('borrower') or 'someone'}; "
                "return it before lending it again"
            )
        stamp = utc_stamp(self.clock)
        tool["status"] = "borrowed"
        tool["borrower"] = clean_borrower
        tool["lent_at"] = stamp
        tool["due_date"] = due
        tool["returned_at"] = ""
        tool["updated_at"] = stamp
        event_note = _clean(note, MAX_NOTE)
        if event_note or due:
            events = list(tool.get("condition_events") or [])
            events.append(
                {
                    "type": "lent",
                    "at": stamp,
                    "note": event_note,
                    "borrower": clean_borrower,
                    "due_date": due,
                }
            )
            tool["condition_events"] = events[-MAX_EVENTS:]
        self._save(state)
        due_text = f", due {due}" if due else ", no due date"
        _log(
            self.root,
            "action",
            "Lent a tool",
            f"Lent {tool['name']} to {clean_borrower}{due_text}.",
            tool_id=tool["id"],
        )
        return dict(tool)

    def return_tool(self, ident: Any, note: Any = "", photo: Any = None) -> Dict[str, Any]:
        state = self._load()
        index = self._find_index(state, ident)
        tool = state["tools"][index]
        if tool.get("status") != "borrowed":
            raise ToolLedgerError(f"{tool['name']} is not lent out right now")
        previous_borrower = str(tool.get("borrower") or "")
        clean_note = _clean(note, MAX_NOTE)
        photo_record = None
        if photo is not None and str(photo).strip() != "":
            photo_record = self._attach_photo(tool["id"], photo)
        stamp = utc_stamp(self.clock)
        event: Dict[str, Any] = {
            "type": "returned",
            "at": stamp,
            "note": clean_note,
            "borrower": previous_borrower,
        }
        if photo_record:
            event["photo"] = photo_record
        events = list(tool.get("condition_events") or [])
        events.append(event)
        tool["condition_events"] = events[-MAX_EVENTS:]
        tool["status"] = "available"
        tool["borrower"] = ""
        tool["lent_at"] = ""
        tool["due_date"] = ""
        tool["returned_at"] = stamp
        tool["updated_at"] = stamp
        self._save(state)
        _log(
            self.root,
            "action",
            "Tool returned",
            f"{tool['name']} came back from {previous_borrower or 'the borrower'}.",
            tool_id=tool["id"],
        )
        return dict(tool)

    def add_condition(self, ident: Any, note: Any = "", photo: Any = None) -> Dict[str, Any]:
        clean_note = _clean(note, MAX_NOTE)
        if not clean_note and (photo is None or str(photo).strip() == ""):
            raise ToolLedgerError("add a note, a photo, or both for a condition record")
        state = self._load()
        index = self._find_index(state, ident)
        tool = state["tools"][index]
        photo_record = None
        if photo is not None and str(photo).strip() != "":
            photo_record = self._attach_photo(tool["id"], photo)
        stamp = utc_stamp(self.clock)
        event: Dict[str, Any] = {
            "type": "condition",
            "at": stamp,
            "note": clean_note,
        }
        if photo_record:
            event["photo"] = photo_record
        events = list(tool.get("condition_events") or [])
        events.append(event)
        tool["condition_events"] = events[-MAX_EVENTS:]
        tool["updated_at"] = stamp
        self._save(state)
        _log(
            self.root,
            "action",
            "Recorded tool condition",
            f"Added a condition note for {tool['name']}.",
            tool_id=tool["id"],
        )
        return dict(tool)

    # -- condition photos ---------------------------------------------------
    def _attach_photo(self, tool_id: str, photo: Any) -> Dict[str, Any]:
        source = Path(photo).expanduser()
        if is_link_like(source):
            raise ToolLedgerError("the condition photo must be a real file, not a symbolic link")
        if not source.exists() or not source.is_file():
            raise ToolLedgerError(f"the condition photo was not found: {source}")
        ext = source.suffix.lower()
        if ext not in PHOTO_EXTENSIONS:
            allowed = ", ".join(PHOTO_EXTENSIONS)
            raise ToolLedgerError(f"the condition photo must be one of these types: {allowed}")
        try:
            size = source.stat().st_size
        except OSError as exc:
            raise ToolLedgerError(f"the condition photo could not be read: {exc}") from None
        if size <= 0:
            raise ToolLedgerError("the condition photo is empty")
        if size > MAX_PHOTO_BYTES:
            raise ToolLedgerError(
                f"the condition photo is larger than {MAX_PHOTO_BYTES // (1024 * 1024)} MB"
            )
        try:
            data = source.read_bytes()
        except OSError as exc:
            raise ToolLedgerError(f"the condition photo could not be read: {exc}") from None
        digest = hashlib.sha256(data).hexdigest()
        folder = _photo_root(self.root)
        for guard in (
            self.root / ".offgrid",
            self.root / ".offgrid" / "field",
            self.root / ".offgrid" / "field" / "tools",
            folder,
        ):
            if is_link_like(guard):
                raise ToolLedgerError("the tool photo folder must not be a symbolic link")
            if guard.exists() and not guard.is_dir():
                raise ToolLedgerError("the tool photo path is not a folder")
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ToolLedgerError(f"the tool photo folder could not be made: {exc}") from None
        destination = folder / f"{tool_id}-{digest[:12]}{ext}"
        if is_link_like(destination):
            raise ToolLedgerError("the condition photo file must not be a symbolic link")
        if not destination.exists():
            try:
                destination.write_bytes(data)
                harden_file(destination)
            except OSError as exc:
                raise ToolLedgerError(
                    f"the condition photo could not be saved: {exc}"
                ) from None
        relative = destination.relative_to(self.root).as_posix()
        return {
            "name": _clean(source.name, MAX_NAME),
            "path": relative,
            "sha256": digest,
            "bytes": len(data),
        }

    # -- due dates ----------------------------------------------------------
    def overdue(self, today: Any = None) -> List[Dict[str, Any]]:
        if today is None or str(today).strip() == "":
            now_date = _today(self.clock)
        else:
            now_date = today if isinstance(today, date) else _as_date(today)
        out: List[Dict[str, Any]] = []
        for tool in self._load()["tools"]:
            if tool.get("status") != "borrowed":
                continue
            due = str(tool.get("due_date") or "")
            if not due:
                continue
            try:
                if _as_date(due) < now_date:
                    out.append(dict(tool))
            except ToolLedgerError:
                continue
        return out

    def status(self) -> Dict[str, Any]:
        tools = self._load()["tools"]
        borrowed = [item for item in tools if item.get("status") == "borrowed"]
        return {
            "total": len(tools),
            "available": len(tools) - len(borrowed),
            "borrowed": len(borrowed),
            "overdue": len(self.overdue()),
            "tools": [dict(item) for item in tools],
        }

    # -- mesh exchange ------------------------------------------------------
    def mesh_send(self, path: Any = None, *, consent: bool = False) -> Dict[str, Any]:
        if consent is not True:
            raise ToolLedgerError(
                "Sharing tools over the mesh needs explicit consent. "
                "Add --consent only when you want to share this ledger."
            )
        state = self._load()
        tools = state["tools"][:MAX_TOOLS]
        envelope = {
            "type": MESH_TYPE,
            "version": MESH_VERSION,
            "sent_at": utc_stamp(self.clock),
            "sender": "offgrid-rig",
            "tools": tools,
        }
        radio = _radio_path(self.root, path)
        try:
            LocalRadioTransport(radio).send(envelope)
        except ConvoyError as exc:
            raise ToolLedgerError(f"the mesh radio could not send the tool ledger: {exc}") from None
        _log(
            self.root,
            "decision",
            "Shared tool ledger over the mesh radio",
            f"Sent {len(tools)} tool entries after explicit consent.",
            count=len(tools),
        )
        return {"ok": True, "sent": len(tools), "path": str(radio)}

    def mesh_receive(self, path: Any = None) -> Dict[str, Any]:
        radio = _radio_path(self.root, path)
        try:
            envelopes = LocalRadioTransport(radio).receive()
        except ConvoyError as exc:
            raise ToolLedgerError(
                f"the mesh radio could not read the tool ledger: {exc}"
            ) from None
        state = self._load()
        tools = state["tools"]
        known = {item["id"] for item in tools}
        received = 0
        added = 0
        skipped = 0
        for envelope in envelopes:
            if not isinstance(envelope, Mapping):
                continue
            if envelope.get("type") != MESH_TYPE or envelope.get("version") != MESH_VERSION:
                continue
            received += 1
            incoming = envelope.get("tools")
            if not isinstance(incoming, list):
                continue
            for raw in incoming:
                tool = _sanitize_for_mesh(raw)
                if tool is None:
                    skipped += 1
                    continue
                if tool["id"] in known:
                    skipped += 1
                    continue
                if len(tools) >= MAX_TOOLS:
                    skipped += 1
                    continue
                tools.append(tool)
                known.add(tool["id"])
                added += 1
        if added:
            self._save(state)
            _log(
                self.root,
                "action",
                "Received tool ledger over the mesh radio",
                f"Added {added} tool entries and skipped {skipped}.",
                added=added,
                skipped=skipped,
            )
        return {"received": received, "added": added, "skipped": skipped}


# ---------------------------------------------------------------------------
# plain-language formatting and CLI
# ---------------------------------------------------------------------------
def format_tool(tool: Mapping[str, Any]) -> str:
    lines: List[str] = []
    name = str(tool.get("name") or "Unnamed tool")
    category = str(tool.get("category") or "")
    header = f"{name} (id {tool.get('id', '')})"
    if category:
        header += f" [{category}]"
    lines.append(header)
    if tool.get("status") == "borrowed":
        due = str(tool.get("due_date") or "")
        due_text = f" Due back {due}." if due else " No due date is set."
        lines.append(
            f"  Status: lent to {tool.get('borrower') or 'someone'}.{due_text}"
        )
        if tool.get("lent_at"):
            lines.append(f"  Lent at: {tool['lent_at']}")
    else:
        returned = str(tool.get("returned_at") or "")
        lines.append(
            "  Status: available."
            + (f" Last returned: {returned}" if returned else "")
        )
    notes = str(tool.get("notes") or "")
    if notes:
        lines.append(f"  Notes: {notes}")
    events = tool.get("condition_events")
    if isinstance(events, list) and events:
        lines.append(f"  Condition records: {len(events)}")
        last = events[-1]
        if isinstance(last, Mapping):
            detail = str(last.get("note") or "")
            photo = last.get("photo") if isinstance(last.get("photo"), Mapping) else None
            if photo:
                photo_text = f"photo {photo.get('name', '')} (sha256 {str(photo.get('sha256', ''))[:12]}...)"
                detail = f"{detail}; {photo_text}" if detail else photo_text
            if detail:
                lines.append(f"  Last record ({last.get('type', 'condition')}): {detail}")
    return "\n".join(lines)


def format_list(tools: List[Mapping[str, Any]]) -> str:
    if not tools:
        return 'No tools are saved yet. Add one with: offgrid tools add "Drill"'
    return "\n\n".join(format_tool(tool) for tool in tools)


def format_status(status: Mapping[str, Any]) -> str:
    lines = [
        f"Tools: {status.get('total', 0)} total, {status.get('available', 0)} available, "
        f"{status.get('borrowed', 0)} borrowed, {status.get('overdue', 0)} overdue."
    ]
    return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Register the ``offgrid tools`` arguments on *parser*."""
    parser.add_argument(
        "action",
        nargs="?",
        default="list",
        choices=[
            "add",
            "list",
            "show",
            "lend",
            "return",
            "condition",
            "overdue",
            "mesh",
            "status",
        ],
        help="list, add, show, lend, return, condition, overdue, mesh or status",
    )
    parser.add_argument(
        "name",
        nargs="?",
        default="",
        help="tool name for add, or a tool id or name for other actions",
    )
    parser.add_argument("--category", default="", help="add: short tool category")
    parser.add_argument("--notes", dest="notes", default="", help="add: short notes about the tool")
    parser.add_argument("--note", default="", help="a short note for a lend, return or condition record")
    parser.add_argument("--to", dest="borrower", default="", help="lend: borrower name")
    parser.add_argument("--due", default="", help="lend: due date as YYYY-MM-DD")
    parser.add_argument("--photo", default="", help="return or condition: path to a condition photo")
    parser.add_argument(
        "--direction",
        choices=["send", "receive"],
        default="send",
        help="mesh: send this ledger or receive another rig's ledger",
    )
    parser.add_argument("--file", dest="radio_file", default="", help="mesh: radio file path")
    parser.add_argument(
        "--consent",
        action="store_true",
        help="mesh send: explicitly allow sharing this tool ledger",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "--workspace", default=".", help="workspace folder (default: current folder)"
    )


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def handle_cli(args: argparse.Namespace) -> int:
    """Run one ``offgrid tools`` command and return an exit code."""
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    action = getattr(args, "action", "list") or "list"
    as_json = bool(getattr(args, "json", False))
    ledger = ToolLedger(workspace)
    try:
        if action == "add":
            tool = ledger.add(args.name, category=args.category, notes=args.notes)
            if as_json:
                _print_json(tool)
            else:
                print(f"Saved {tool['name']} (id {tool['id']}).")
                print(format_tool(tool))
            return 0
        if action == "list":
            tools = ledger.list()
            if as_json:
                _print_json({"tools": tools, "count": len(tools)})
            else:
                print(format_list(tools))
            return 0
        if action == "show":
            tool = ledger.show(args.name)
            if as_json:
                _print_json(tool)
            else:
                print(format_tool(tool))
            return 0
        if action == "lend":
            tool = ledger.lend(
                args.name,
                args.borrower,
                due_date=args.due,
                note=args.note,
            )
            if as_json:
                _print_json(tool)
            else:
                due = f", due back {tool['due_date']}" if tool.get("due_date") else ""
                print(f"Lent {tool['name']} to {tool['borrower']}{due}.")
            return 0
        if action == "return":
            tool = ledger.return_tool(args.name, note=args.note, photo=args.photo or None)
            if as_json:
                _print_json(tool)
            else:
                print(f"{tool['name']} is back and marked available.")
            return 0
        if action == "condition":
            tool = ledger.add_condition(args.name, note=args.note, photo=args.photo or None)
            if as_json:
                _print_json(tool)
            else:
                print(f"Saved a condition record for {tool['name']}.")
            return 0
        if action == "overdue":
            tools = ledger.overdue()
            if as_json:
                _print_json({"overdue": tools, "count": len(tools)})
            elif not tools:
                print("No tools are overdue.")
            else:
                print(f"{len(tools)} tool(s) overdue:")
                print(format_list(tools))
            return 0
        if action == "mesh":
            direction = getattr(args, "direction", "send") or "send"
            radio = args.radio_file or None
            if direction == "send":
                if not getattr(args, "consent", False):
                    message = (
                        "Sharing tools over the mesh needs explicit consent. "
                        "Add --consent only when you want to share this ledger."
                    )
                    if as_json:
                        _print_json({"ok": False, "error": message})
                    else:
                        print(message)
                    return 1
                result = ledger.mesh_send(radio, consent=True)
            else:
                result = ledger.mesh_receive(radio)
            if as_json:
                _print_json(result)
            elif direction == "send":
                print(
                    f"Shared {result['sent']} tool entries over the mesh radio file "
                    f"at {result['path']}."
                )
            else:
                print(
                    f"Read {result['received']} ledger message(s): added "
                    f"{result['added']} tools, skipped {result['skipped']}."
                )
            return 0
        status = ledger.status()
        if as_json:
            _print_json(status)
        else:
            print(format_status(status))
        return 0
    except (ToolLedgerError, OSError) as exc:
        if as_json:
            _print_json({"ok": False, "error": str(exc)})
        else:
            print(f"Tool ledger could not finish: {exc}")
        return 2


if __name__ == "__main__":  # pragma: no cover - manual convenience
    raise SystemExit(0)
