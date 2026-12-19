"""Shared chat history and memory export/delete for the OffGrid hub.

Studio keeps its chat list in browser storage, so the wall phone and a laptop
see different conversations and a browser reset loses them.  This module keeps
conversations in private hub state under ``<root>/.offgrid/studio-chats.json``
and gives the hub one clear export and delete path for conversations and the
long-term memory database.

All writes are atomic and owner-only on POSIX.  Symbolic links in the state
path are refused instead of followed.  A corrupt conversation file is never
silently replaced: the raw bytes are copied to a private ``.corrupt`` backup
and the caller gets a clear error.
"""

from __future__ import annotations

import json
import math
import os
import re
import secrets
import sqlite3
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file, write_private_text

STATE_DIRECTORY = ".offgrid"
CONVERSATIONS_FILE = "studio-chats.json"
MEMORY_FILE = "memory.db"
CONVERSATIONS_VERSION = 1

MAX_CONVERSATIONS = 200
MAX_MESSAGES = 400
MAX_MESSAGE_CHARS = 200_000
MAX_TITLE_CHARS = 120
MAX_ID_CHARS = 64
MAX_PREVIEW_CHARS = 160
ROLES = ("user", "assistant", "system", "tool")

_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
_MESSAGE_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
_SQL_CHUNK = 400
_BUSY_TIMEOUT_MS = 5000

# One process-wide lock keeps two store instances in the same process from
# losing each other's read-modify-write updates.
_LOCK = threading.RLock()


class HubHistoryError(Exception):
    """Shared history refused an operation, with a reason a person can act on."""


def _has_control(value: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)


def _validate_id(value: Any, *, field: str = "conversation id") -> str:
    if not isinstance(value, str):
        raise HubHistoryError(f"{field} must be a string")
    if not value or len(value) > MAX_ID_CHARS:
        raise HubHistoryError(f"{field} must be 1 to {MAX_ID_CHARS} characters")
    if _has_control(value) or not _ID_PATTERN.fullmatch(value):
        raise HubHistoryError(
            f"{field} may use only letters, numbers, '.', '_', ':' and '-'"
        )
    return value


def _validate_message_id(value: Any) -> str:
    if not isinstance(value, str):
        raise HubHistoryError("message id must be a string")
    if not value or len(value) > MAX_ID_CHARS:
        raise HubHistoryError(f"message id must be 1 to {MAX_ID_CHARS} characters")
    if _has_control(value) or not _MESSAGE_ID_PATTERN.fullmatch(value):
        raise HubHistoryError(
            "message id may use only letters, numbers, '.', '_', ':' and '-'"
        )
    return value


def _clean_title(value: Any) -> str:
    if not isinstance(value, str):
        raise HubHistoryError("title must be a string")
    if _has_control(value):
        raise HubHistoryError("title must not contain control characters")
    title = value.strip()
    if len(title) > MAX_TITLE_CHARS:
        title = title[:MAX_TITLE_CHARS].rstrip()
    return title or "New chat"


def _preview(messages: List[Dict[str, Any]]) -> str:
    for message in reversed(messages):
        text = re.sub(r"\s+", " ", str(message.get("content") or "")).strip()
        if text:
            if len(text) > MAX_PREVIEW_CHARS:
                return text[: MAX_PREVIEW_CHARS - 3].rstrip() + "..."
            return text
    return ""


def _finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


class HubHistoryStore:
    """Private shared conversations and memory export/delete for one hub root."""

    def __init__(self, root: Path, clock: Optional[Callable[[], float]] = None) -> None:
        self.root = Path(root)
        self._clock = clock or time.time
        self._lock = _LOCK
        # Validate the state directory early so a symlinked .offgrid is refused
        # before any read or write can touch its target.
        self._state_dir(create=True)

    # -- private paths ---------------------------------------------------
    def _state_dir(self, *, create: bool) -> Path:
        state = self.root / STATE_DIRECTORY
        if is_link_like(state):
            raise HubHistoryError(
                f"refusing to use symbolic link for private state: {state}"
            )
        if state.exists() and not state.is_dir():
            raise HubHistoryError(f"private state path is not a directory: {state}")
        if create:
            try:
                ensure_private_dir(state)
            except OSError as exc:
                raise HubHistoryError(
                    f"could not create the private state directory: {exc}"
                ) from exc
        return state

    def _conversations_path(self, *, create: bool) -> Path:
        return self._state_dir(create=create) / CONVERSATIONS_FILE

    def _memory_path(self, *, create: bool) -> Path:
        return self._state_dir(create=create) / MEMORY_FILE

    @staticmethod
    def _reject_symlink(path: Path, label: str) -> None:
        if is_link_like(path):
            raise HubHistoryError(f"refusing to use symbolic link for {label}: {path}")

    def _reject_memory_links(self, path: Path) -> None:
        self._reject_symlink(path, "memory database")
        for suffix in ("-wal", "-shm", "-journal"):
            self._reject_symlink(Path(str(path) + suffix), "memory database sidecar")

    def _now(self) -> float:
        return float(self._clock())

    # -- corrupt file preservation --------------------------------------
    def _backup_corrupt(self, path: Path, raw: bytes) -> Path:
        """Save raw corrupt bytes to a new private .corrupt file, never overwrite."""
        base = path.with_name(path.name + ".corrupt")
        for index in range(1000):
            candidate = base if index == 0 else base.with_name(base.name + f".{index}")
            if is_link_like(candidate):
                continue
            if candidate.is_file():
                try:
                    if candidate.read_bytes() == raw:
                        return candidate
                except OSError:
                    pass
                continue
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            if hasattr(os, "O_BINARY"):
                flags |= os.O_BINARY
            try:
                descriptor = os.open(str(candidate), flags, 0o600)
            except FileExistsError:
                continue
            except OSError as exc:
                raise HubHistoryError(
                    f"could not preserve the corrupt history file: {exc}"
                ) from exc
            try:
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(raw)
                    handle.flush()
                    os.fsync(handle.fileno())
                harden_file(candidate)
            except BaseException:
                try:
                    candidate.unlink()
                except OSError:
                    pass
                raise
            return candidate
        raise HubHistoryError("could not find a free name for the corrupt history backup")

    # -- conversation validation ----------------------------------------
    def _validate_stored_conversation(self, item: Any) -> Dict[str, Any]:
        if not isinstance(item, dict):
            raise ValueError("conversation is not an object")
        ident = _validate_id(item.get("id"))
        title = item.get("title")
        if not isinstance(title, str) or _has_control(title):
            raise ValueError("conversation title is invalid")
        if not title or len(title) > MAX_TITLE_CHARS:
            raise ValueError("conversation title is out of bounds")
        created = item.get("created")
        updated = item.get("updated")
        if not _finite_number(created) or not _finite_number(updated):
            raise ValueError("conversation timestamps are invalid")
        messages = item.get("messages")
        if not isinstance(messages, list) or len(messages) > MAX_MESSAGES:
            raise ValueError("conversation messages are invalid")
        clean_messages: List[Dict[str, Any]] = []
        seen_ids = set()
        for message in messages:
            if not isinstance(message, dict):
                raise ValueError("message is not an object")
            mid = _validate_message_id(message.get("id"))
            if mid in seen_ids:
                raise ValueError("duplicate message id")
            seen_ids.add(mid)
            role = message.get("role")
            if not isinstance(role, str) or role not in ROLES:
                raise ValueError("message role is invalid")
            content = message.get("content")
            if not isinstance(content, str) or len(content) > MAX_MESSAGE_CHARS:
                raise ValueError("message content is invalid")
            message_created = message.get("created")
            if not _finite_number(message_created):
                raise ValueError("message timestamp is invalid")
            clean_messages.append(
                {
                    "id": mid,
                    "role": role,
                    "content": content,
                    "created": float(message_created),
                }
            )
        return {
            "id": ident,
            "title": title,
            "created": float(created),
            "updated": float(updated),
            "messages": clean_messages,
        }

    def _load_conversations(self) -> List[Dict[str, Any]]:
        path = self._conversations_path(create=False)
        self._reject_symlink(path, "conversation history")
        if not path.exists():
            return []
        if not path.is_file():
            raise HubHistoryError(f"conversation history is not a file: {path}")
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise HubHistoryError(f"could not read conversation history: {exc}") from exc
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            backup = self._backup_corrupt(path, raw)
            raise HubHistoryError(
                "conversation history is corrupt; the original bytes were kept at "
                f"{backup.name}"
            ) from exc
        try:
            if not isinstance(payload, dict):
                raise ValueError("history root is not an object")
            if payload.get("version") != CONVERSATIONS_VERSION:
                raise ValueError("unsupported history version")
            raw_items = payload.get("conversations")
            if not isinstance(raw_items, list):
                raise ValueError("conversations is not a list")
            conversations: List[Dict[str, Any]] = []
            seen = set()
            for item in raw_items:
                conversation = self._validate_stored_conversation(item)
                if conversation["id"] in seen:
                    raise ValueError("duplicate conversation id")
                seen.add(conversation["id"])
                conversations.append(conversation)
            return conversations
        except (ValueError, HubHistoryError) as exc:
            backup = self._backup_corrupt(path, raw)
            raise HubHistoryError(
                "conversation history is corrupt; the original bytes were kept at "
                f"{backup.name}"
            ) from exc

    def _write_conversations(self, conversations: List[Dict[str, Any]]) -> None:
        path = self._conversations_path(create=True)
        self._reject_symlink(path, "conversation history")
        payload = {"version": CONVERSATIONS_VERSION, "conversations": conversations}
        text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        try:
            write_private_text(path, text)
        except OSError as exc:
            raise HubHistoryError(f"could not save conversation history: {exc}") from exc

    def _clean_messages(
        self,
        raw_messages: Any,
        old_messages: List[Dict[str, Any]],
        now: float,
    ) -> List[Dict[str, Any]]:
        if not isinstance(raw_messages, list):
            raise HubHistoryError("messages must be a list")
        if len(raw_messages) > MAX_MESSAGES:
            raise HubHistoryError(
                f"a conversation may have at most {MAX_MESSAGES} messages"
            )
        old_by_id = {message["id"]: message for message in old_messages}
        used_ids = set()
        clean: List[Dict[str, Any]] = []
        for index, raw in enumerate(raw_messages):
            if not isinstance(raw, dict):
                raise HubHistoryError(f"message {index + 1} must be an object")
            role_value = raw.get("role")
            if not isinstance(role_value, str):
                raise HubHistoryError(f"message {index + 1} role must be a string")
            role = role_value.strip().lower()
            if role not in ROLES:
                raise HubHistoryError(
                    f"message {index + 1} role must be one of: {', '.join(ROLES)}"
                )
            content = raw.get("content")
            if not isinstance(content, str):
                raise HubHistoryError(f"message {index + 1} content must be a string")
            if len(content) > MAX_MESSAGE_CHARS:
                raise HubHistoryError(
                    f"message {index + 1} is longer than {MAX_MESSAGE_CHARS} characters"
                )
            raw_id = raw.get("id")
            if raw_id is None or raw_id == "":
                mid = "m_" + secrets.token_hex(8)
                while mid in used_ids or mid in old_by_id:
                    mid = "m_" + secrets.token_hex(8)
            else:
                mid = _validate_message_id(raw_id)
                if mid in used_ids:
                    raise HubHistoryError(f"duplicate message id: {mid}")
            used_ids.add(mid)
            previous = old_by_id.get(mid)
            created = float(previous["created"]) if previous is not None else now
            clean.append(
                {"id": mid, "role": role, "content": content, "created": created}
            )
        return clean

    @staticmethod
    def _summary(conversation: Dict[str, Any]) -> Dict[str, Any]:
        messages = conversation["messages"]
        return {
            "id": conversation["id"],
            "title": conversation["title"],
            "created": conversation["created"],
            "updated": conversation["updated"],
            "message_count": len(messages),
            "preview": _preview(messages),
        }

    # -- conversations ---------------------------------------------------
    def list_conversations(self) -> List[Dict[str, Any]]:
        """Return summaries only, newest update first."""
        with self._lock:
            conversations = self._load_conversations()
            summaries = [self._summary(item) for item in conversations]
            summaries.sort(key=lambda item: (-item["updated"], item["id"]))
            return summaries

    def get_conversation(self, conversation_id: str) -> Optional[Dict[str, Any]]:
        """Return one full conversation, or None when the id is not present."""
        ident = _validate_id(conversation_id)
        with self._lock:
            for conversation in self._load_conversations():
                if conversation["id"] == ident:
                    return json.loads(json.dumps(conversation))
            return None

    def create_conversation(
        self,
        title: str = "",
        messages: Optional[List[Dict[str, Any]]] = None,
        conversation_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "messages": [] if messages is None else messages,
        }
        if title:
            data["title"] = title
        if conversation_id is not None:
            data["id"] = conversation_id
        return self.upsert_conversation(data)

    def update_conversation(
        self,
        conversation_id: str,
        *,
        title: Optional[str] = None,
        messages: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        data: Dict[str, Any] = {"id": _validate_id(conversation_id)}
        if title is not None:
            data["title"] = title
        if messages is not None:
            data["messages"] = messages
        return self.upsert_conversation(data)

    def upsert_conversation(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Create or replace a conversation. Timestamps are always server-set."""
        if not isinstance(data, dict):
            raise HubHistoryError("conversation must be an object")
        with self._lock:
            conversations = self._load_conversations()
            raw_id = data.get("id")
            if raw_id is None:
                ident = secrets.token_hex(12)
                while any(item["id"] == ident for item in conversations):
                    ident = secrets.token_hex(12)
            else:
                ident = _validate_id(raw_id)
            existing_index = next(
                (i for i, item in enumerate(conversations) if item["id"] == ident),
                None,
            )
            existing = conversations[existing_index] if existing_index is not None else None
            now = self._now()
            if "messages" in data:
                messages = self._clean_messages(
                    data["messages"], existing["messages"] if existing else [], now
                )
            elif existing is not None:
                messages = existing["messages"]
            else:
                messages = []
            if "title" in data and data["title"] is not None and data["title"] != "":
                title = _clean_title(data["title"])
            elif existing is not None:
                title = existing["title"]
            else:
                first_user = next(
                    (m["content"] for m in messages if m["role"] == "user" and m["content"]),
                    "",
                )
                derived = re.sub(r"\s+", " ", first_user).strip()
                title = _clean_title(derived) if derived else "New chat"
            created = existing["created"] if existing is not None else now
            conversation = {
                "id": ident,
                "title": title,
                "created": created,
                "updated": now,
                "messages": messages,
            }
            if existing_index is None:
                if len(conversations) >= MAX_CONVERSATIONS:
                    raise HubHistoryError(
                        f"conversation limit reached ({MAX_CONVERSATIONS}); delete one first"
                    )
                conversations.insert(0, conversation)
            else:
                conversations[existing_index] = conversation
            self._write_conversations(conversations)
            return json.loads(json.dumps(conversation))

    def delete_conversation(self, conversation_id: str) -> bool:
        ident = _validate_id(conversation_id)
        with self._lock:
            conversations = self._load_conversations()
            remaining = [item for item in conversations if item["id"] != ident]
            if len(remaining) == len(conversations):
                return False
            self._write_conversations(remaining)
            return True

    def clear_conversations(self) -> int:
        with self._lock:
            conversations = self._load_conversations()
            if not conversations:
                return 0
            self._write_conversations([])
            return len(conversations)

    def export_conversations(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "version": CONVERSATIONS_VERSION,
                "exported_at": self._now(),
                "conversations": self._load_conversations(),
            }

    # -- memory and lessons ---------------------------------------------
    @staticmethod
    def _empty_memory_export(available: bool = False) -> Dict[str, Any]:
        return {
            "available": available,
            "entries": [],
            "accepted": [],
            "pending": [],
            "lessons": [],
            "rejected": [],
        }

    @staticmethod
    def _row_value(row: sqlite3.Row, key: str, default: Any = "") -> Any:
        return row[key] if key in row.keys() else default

    def _connect_memory(self, path: Path) -> sqlite3.Connection:
        connection = sqlite3.connect(str(path), timeout=_BUSY_TIMEOUT_MS / 1000.0)
        connection.row_factory = sqlite3.Row
        connection.execute(f"PRAGMA busy_timeout = {_BUSY_TIMEOUT_MS}")
        return connection

    @staticmethod
    def _tables(connection: sqlite3.Connection) -> set:
        rows = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
        return {str(row[0]) for row in rows}

    def export_memory(self) -> Dict[str, Any]:
        """Return accepted/pending memory entries, lessons, and rejected lessons.

        A missing database is a normal empty state.  Only the memory tables are
        read; session files, access keys, pairing data and fleet tokens are
        never included.
        """
        with self._lock:
            path = self._memory_path(create=False)
            self._reject_memory_links(path)
            if not path.exists():
                return self._empty_memory_export(False)
            if not path.is_file():
                raise HubHistoryError(f"memory database is not a file: {path}")
            connection = None
            try:
                connection = self._connect_memory(path)
                tables = self._tables(connection)
                entries: List[Dict[str, Any]] = []
                if "memories" in tables:
                    rows = connection.execute(
                        "SELECT * FROM memories ORDER BY created ASC, id ASC"
                    ).fetchall()
                    for row in rows:
                        entries.append(
                            {
                                "id": int(self._row_value(row, "id", 0)),
                                "kind": str(self._row_value(row, "kind", "fact")),
                                "text": str(self._row_value(row, "text", "")),
                                "source": str(self._row_value(row, "source", "")),
                                "confidence": round(
                                    float(self._row_value(row, "confidence", 0.0)), 2
                                ),
                                "created": float(self._row_value(row, "created", 0.0)),
                                "uses": int(self._row_value(row, "uses", 0)),
                                "status": str(
                                    self._row_value(row, "status", "accepted")
                                ),
                                "verify_command": str(
                                    self._row_value(row, "verify_command", "")
                                ),
                                "verify_output": str(
                                    self._row_value(row, "verify_output", "")
                                ),
                            }
                        )
                rejected: List[Dict[str, Any]] = []
                if "lesson_rejections" in tables:
                    rows = connection.execute(
                        "SELECT * FROM lesson_rejections ORDER BY rejected ASC, id ASC"
                    ).fetchall()
                    for row in rows:
                        rejected.append(
                            {
                                "id": int(self._row_value(row, "id", 0)),
                                "kind": str(self._row_value(row, "kind", "lesson")),
                                "text": str(self._row_value(row, "text", "")),
                                "key": str(self._row_value(row, "lesson_key", "")),
                                "source": str(self._row_value(row, "source", "")),
                                "confidence": round(
                                    float(self._row_value(row, "confidence", 0.0)), 2
                                ),
                                "rejected": float(
                                    self._row_value(row, "rejected", 0.0)
                                ),
                                "count": int(self._row_value(row, "count", 1)),
                            }
                        )
            except sqlite3.DatabaseError as exc:
                raise HubHistoryError(f"could not read memory database: {exc}") from exc
            finally:
                if connection is not None:
                    connection.close()
            return {
                "available": True,
                "entries": entries,
                "accepted": [item for item in entries if item["status"] == "accepted"],
                "pending": [item for item in entries if item["status"] == "pending"],
                "lessons": [item for item in entries if item["kind"] == "lesson"],
                "rejected": rejected,
            }

    def delete_memory_item(self, ident: int) -> bool:
        if isinstance(ident, bool) or not isinstance(ident, int):
            raise HubHistoryError("memory id must be an integer")
        with self._lock:
            path = self._memory_path(create=False)
            self._reject_memory_links(path)
            if not path.exists():
                return False
            connection = None
            try:
                connection = self._connect_memory(path)
                if "memories" not in self._tables(connection):
                    return False
                with connection:
                    cursor = connection.execute(
                        "DELETE FROM memories WHERE id = ?", (ident,)
                    )
                return cursor.rowcount > 0
            except sqlite3.DatabaseError as exc:
                raise HubHistoryError(f"could not delete memory item: {exc}") from exc
            finally:
                if connection is not None:
                    connection.close()

    def delete_memory_items(self, ids: Optional[Iterable[int]] = None) -> int:
        """Delete memory entries by id, or every entry when ids is None.

        This removes rows from the ``memories`` table (accepted and pending,
        including lessons).  The rejection ledger is cleared by
        ``delete_lessons`` or ``delete_all``.
        """
        with self._lock:
            path = self._memory_path(create=False)
            self._reject_memory_links(path)
            if not path.exists():
                return 0
            wanted: Optional[List[int]] = None
            if ids is not None:
                wanted = []
                for value in ids:
                    if isinstance(value, bool) or not isinstance(value, int):
                        raise HubHistoryError("memory ids must be integers")
                    if value not in wanted:
                        wanted.append(value)
                if not wanted:
                    return 0
            connection = None
            try:
                connection = self._connect_memory(path)
                if "memories" not in self._tables(connection):
                    return 0
                changed = 0
                with connection:
                    if wanted is None:
                        cursor = connection.execute("DELETE FROM memories")
                        changed = max(0, cursor.rowcount)
                    else:
                        for start in range(0, len(wanted), _SQL_CHUNK):
                            chunk = wanted[start : start + _SQL_CHUNK]
                            placeholders = ", ".join("?" for _ in chunk)
                            cursor = connection.execute(
                                f"DELETE FROM memories WHERE id IN ({placeholders})",
                                chunk,
                            )
                            changed += max(0, cursor.rowcount)
                return changed
            except sqlite3.DatabaseError as exc:
                raise HubHistoryError(f"could not delete memory items: {exc}") from exc
            finally:
                if connection is not None:
                    connection.close()

    def delete_lessons(self) -> Dict[str, int]:
        """Delete all lesson entries and the rejected-lesson ledger."""
        with self._lock:
            path = self._memory_path(create=False)
            self._reject_memory_links(path)
            counts = {"lessons": 0, "rejections": 0}
            if not path.exists():
                return counts
            connection = None
            try:
                connection = self._connect_memory(path)
                tables = self._tables(connection)
                with connection:
                    if "memories" in tables:
                        cursor = connection.execute(
                            "DELETE FROM memories WHERE kind = 'lesson'"
                        )
                        counts["lessons"] = max(0, cursor.rowcount)
                    if "lesson_rejections" in tables:
                        cursor = connection.execute("DELETE FROM lesson_rejections")
                        counts["rejections"] = max(0, cursor.rowcount)
                return counts
            except sqlite3.DatabaseError as exc:
                raise HubHistoryError(f"could not delete lessons: {exc}") from exc
            finally:
                if connection is not None:
                    connection.close()

    # -- combined export and privacy delete -----------------------------
    def export_all(self) -> Dict[str, Any]:
        """Export conversations and memory/lessons as one JSON-safe object."""
        with self._lock:
            return {
                "version": 1,
                "exported_at": self._now(),
                "conversations": self._load_conversations(),
                "memory": self.export_memory(),
            }

    def delete_all(self, confirm: bool = False) -> Dict[str, int]:
        """Delete all conversations, memory entries and rejected lessons.

        ``confirm=True`` is required.  Unrelated files in ``.offgrid`` (keys,
        sessions, fleet tokens, TLS material) are left untouched.
        """
        if confirm is not True:
            raise HubHistoryError("delete_all requires confirm=True")
        with self._lock:
            conversations = self.clear_conversations()
            counts = {"conversations": conversations, "memory": 0, "rejections": 0}
            path = self._memory_path(create=False)
            self._reject_memory_links(path)
            if not path.exists():
                return counts
            connection = None
            try:
                connection = self._connect_memory(path)
                tables = self._tables(connection)
                with connection:
                    if "memories" in tables:
                        cursor = connection.execute("DELETE FROM memories")
                        counts["memory"] = max(0, cursor.rowcount)
                    if "lesson_rejections" in tables:
                        cursor = connection.execute("DELETE FROM lesson_rejections")
                        counts["rejections"] = max(0, cursor.rowcount)
                return counts
            except sqlite3.DatabaseError as exc:
                raise HubHistoryError(f"could not delete memory data: {exc}") from exc
            finally:
                if connection is not None:
                    connection.close()


__all__ = [
    "CONVERSATIONS_FILE",
    "CONVERSATIONS_VERSION",
    "HubHistoryError",
    "HubHistoryStore",
    "MAX_CONVERSATIONS",
    "MAX_MESSAGES",
    "MAX_MESSAGE_CHARS",
    "MAX_TITLE_CHARS",
    "MEMORY_FILE",
    "ROLES",
    "STATE_DIRECTORY",
]
