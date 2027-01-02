"""Tinstring-style offline agent mailbox with owner grants and store-and-forward.

The mailbox lets local agents exchange short messages without a cloud, account,
telemetry or hidden network call.  Every grant is made by the owner, is off by
default, and can be revoked.  Messages can wait in a local outbox when a
transport is offline, then move over a LAN spool or a Meshtastic spool later.
Tiers (phone, hub, server) can hand a message up or down while keeping an
audit trail.

This module is a local state and transport-envelope layer.  The default LAN
and Meshtastic transports are file-backed simulation spools; a real LAN or
radio bridge can implement the same small transport interface later.  No real
radio hardware or LAN socket is opened or claimed here.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .path_safety import is_link_like, validated_local_path
from .private import append_private_text, ensure_private_dir, write_private_text
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/mailbox"
STATE_FILENAME = "mailbox.json"
AUDIT_FILENAME = "audit.jsonl"
STATE_LOCK_FILE = ".state.lock"
STATE_LOCK_TIMEOUT_SECONDS = 10.0
ENVELOPE_VERSION = 1
SCHEMA_VERSION = 1

TIERS = ("phone", "hub", "server")
CHANNELS = ("lan", "meshtastic")
SCOPES = ("send", "receive", "handoff")
STATUSES = ("queued", "sent", "delivered", "blocked_revoked")

MAX_AGENT_ID = 64
MAX_AGENT_LABEL = 80
MAX_SUBJECT = 160
MAX_BODY = 4000
MAX_NOTE = 300
MAX_AGENTS = 200
MAX_GRANTS = 500
MAX_MESSAGES = 1000
MAX_OUTBOX = 500
MAX_INBOX = 500
MAX_SEEN = 2000
MAX_AUDIT_ENTRIES = 20000
MAX_HANDOFFS = 32
MAX_SPOOL_LINES = 2000
MAX_ENVELOPE_BYTES = 16384
AUDIT_ZERO_HASH = "0" * 64

LIMITS = (
    "Agent mailbox is local state only. There is no cloud, account, API key, "
    "telemetry, network socket or real radio driver. The LAN and Meshtastic "
    "transports are file-backed store-and-forward spools or injected bridges; "
    "no real radio or LAN link has been tested. Grants are default-off, set by "
    "the owner and revocable at any time. Revocation stops new sends, blocks "
    "queued outbound mail and refuses later receipt; it does not recall mail "
    "that was already delivered. The audit log is local and hash-chained, not "
    "tamper-proof against the owner of the machine. OffGrid does not verify "
    "agent identity or encrypt message bodies at rest beyond private file "
    "permissions."
)

PRIVACY_NOTE = (
    "Agents, grants, queued mail and the audit log stay under .offgrid/mailbox "
    "on this machine. Message bodies are kept only in local state and the "
    "transport spool until received. Nothing is uploaded or sent over the "
    "internet."
)

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


class MailboxError(ValueError):
    """A plain-language mailbox problem that the user can fix."""


class MailboxRefused(MailboxError):
    """An action was refused by an owner grant, tier or revocation rule."""


class MailboxTransportError(MailboxError):
    """A transport could not send or receive right now."""


def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).split())
    return text[:limit]


def _clean_body(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).replace("\r\n", "\n").replace("\r", "\n").strip()
    return text[:MAX_BODY]


def _agent_id(value: Any, label: str = "agent id") -> str:
    text = _clean(value, MAX_AGENT_ID).lower()
    if not text or not _ID_RE.match(text):
        raise MailboxError(
            f"{label} must use lowercase letters, numbers, dots, dashes or underscores (1-{MAX_AGENT_ID} characters)"
        )
    return text


def _choice_list(
    raw: Any,
    allowed: Sequence[str],
    fallback: Sequence[str],
    label: str,
) -> List[str]:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        values: Iterable[Any] = fallback
    elif isinstance(raw, str):
        values = [part.strip() for part in raw.replace(";", ",").split(",")]
    elif isinstance(raw, (list, tuple, set)):
        values = list(raw)
    else:
        raise MailboxError(f"{label} must be a comma list")
    cleaned: List[str] = []
    for item in values:
        key = str(item or "").strip().lower()
        if not key:
            continue
        if key not in allowed:
            raise MailboxError(f"{label} must use: {', '.join(allowed)}")
        if key not in cleaned:
            cleaned.append(key)
    if not cleaned:
        raise MailboxError(f"choose at least one of: {', '.join(allowed)}")
    return [item for item in allowed if item in cleaned]


def _clean_meta(value: Any) -> Dict[str, Any]:
    if not isinstance(value, Mapping):
        return {}
    out: Dict[str, Any] = {}
    for key, raw in list(value.items())[:20]:
        name = _clean(key, 40)
        if not name:
            continue
        if isinstance(raw, bool) or raw is None:
            out[name] = raw
        elif isinstance(raw, (int, float)):
            out[name] = raw
        else:
            out[name] = _clean(raw, 200)
    return out


def _state_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _audit_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / AUDIT_FILENAME


def _default_spool_path(root: Path, channel: str) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / "transports" / f"{channel}.jsonl"


def _checked_local_path(value: Any, label: str) -> Path:
    """Validate a local path and turn a refusal into a MailboxError."""
    try:
        return validated_local_path(value, label=label)
    except ValueError as exc:
        raise MailboxError(str(exc)) from None


def _spool_file_path(value: Any, channel: str) -> Path:
    """Return a local spool file path; refuse URL-like and unsafe values."""
    text = str(value or "").strip()
    if not text or "://" in text or "\x00" in text:
        raise MailboxError(f"the {channel} spool path must be a local file path")
    return _checked_local_path(text, f"{channel} spool")


@contextmanager
def _locked_file(
    lock_path: Path,
    *,
    open_label: str,
    busy_message: str,
    error_cls: type[MailboxError] = MailboxError,
    timeout: Optional[float] = None,
):
    """Hold a non-blocking cross-process lock on one local lock file."""
    if timeout is None:
        timeout = STATE_LOCK_TIMEOUT_SECONDS
    try:
        ensure_private_dir(lock_path.parent)
    except OSError as exc:
        raise error_cls(f"could not open the {open_label}: {exc}") from None
    if is_link_like(lock_path):
        raise error_cls(f"the {open_label} must not be a symbolic link")
    descriptor = None
    try:
        flags = os.O_RDWR | os.O_CREAT
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY
        try:
            descriptor = os.open(str(lock_path), flags, 0o600)
        except OSError as exc:
            raise error_cls(f"could not open the {open_label}: {exc}") from None
        deadline = time.time() + timeout
        while True:
            try:
                if os.name == "nt":
                    import msvcrt

                    if os.fstat(descriptor).st_size == 0:
                        os.write(descriptor, b"\0")
                    os.lseek(descriptor, 0, os.SEEK_SET)
                    msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.time() >= deadline:
                    raise error_cls(busy_message) from None
                time.sleep(0.05)
        yield
    finally:
        if descriptor is not None:
            try:
                if os.name == "nt":
                    import msvcrt

                    os.lseek(descriptor, 0, os.SEEK_SET)
                    msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(descriptor, fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(descriptor)
            except OSError:
                pass


@contextmanager
def _mailbox_lock(root: Path):
    """Serialize mailbox state and audit writes within and across processes."""
    lock_path = Path(root).expanduser() / STATE_DIRECTORY / STATE_LOCK_FILE
    with _locked_file(
        lock_path,
        open_label="mailbox state lock",
        busy_message="mailbox state is busy in another process; try again shortly",
    ):
        yield


def _empty_state() -> Dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "node": {"label": "", "tier": "phone"},
        "agents": {},
        "grants": {},
        "messages": {},
        "outbox": [],
        "inbox": [],
        "seen_ids": [],
    }


def _normalize_handoff(row: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(row, Mapping):
        return None
    from_tier = _clean(row.get("from_tier"), 20).lower()
    to_tier = _clean(row.get("to_tier"), 20).lower()
    direction = _clean(row.get("direction"), 20).lower()
    if from_tier not in TIERS or to_tier not in TIERS or direction not in ("up", "down"):
        return None
    return {
        "at": _clean(row.get("at"), 40),
        "direction": direction,
        "from_tier": from_tier,
        "to_tier": to_tier,
        "channel": _clean(row.get("channel"), 20) or "lan",
        "actor": _clean(row.get("actor"), 64) or "owner",
    }


def _normalize_message(row: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(row, Mapping):
        return None
    message_id = _clean(row.get("id"), 80)
    sender = _clean(row.get("from"), MAX_AGENT_ID).lower()
    recipient = _clean(row.get("to"), MAX_AGENT_ID).lower()
    if not message_id or not sender or not recipient:
        return None
    status = _clean(row.get("status"), 30).lower()
    if status not in STATUSES:
        status = "queued"
    channel = _clean(row.get("channel"), 20).lower()
    if channel not in CHANNELS:
        channel = "lan"
    tier = _clean(row.get("tier"), 20).lower()
    if tier not in TIERS:
        tier = "phone"
    raw_handoffs = row.get("handoffs")
    handoffs: List[Dict[str, Any]] = []
    if isinstance(raw_handoffs, list):
        for item in raw_handoffs[:MAX_HANDOFFS]:
            clean = _normalize_handoff(item)
            if clean:
                handoffs.append(clean)
    return {
        "id": message_id,
        "from": sender,
        "to": recipient,
        "subject": _clean(row.get("subject"), MAX_SUBJECT),
        "body": _clean_body(row.get("body")),
        "created_at": _clean(row.get("created_at"), 40),
        "channel": channel,
        "tier": tier,
        "status": status,
        "error": _clean(row.get("error"), 200),
        "tries": max(0, min(10000, int(row.get("tries") or 0))) if str(row.get("tries") or "0").isdigit() else 0,
        "received_at": _clean(row.get("received_at"), 40),
        "handoffs": handoffs,
    }


def _normalize_grant(row: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(row, Mapping):
        return None
    grant_id = _clean(row.get("id"), 80)
    sender = _clean(row.get("from"), MAX_AGENT_ID).lower()
    recipient = _clean(row.get("to"), MAX_AGENT_ID).lower()
    if not grant_id or not sender or not recipient:
        return None
    try:
        channels = _choice_list(row.get("channels"), CHANNELS, ("lan", "meshtastic"), "channels")
        scopes = _choice_list(row.get("scopes"), SCOPES, ("send", "receive"), "scopes")
    except MailboxError:
        return None
    return {
        "id": grant_id,
        "from": sender,
        "to": recipient,
        "channels": channels,
        "scopes": scopes,
        "note": _clean(row.get("note"), MAX_NOTE),
        "created_at": _clean(row.get("created_at"), 40),
        "revoked_at": _clean(row.get("revoked_at"), 40),
        "revoked_reason": _clean(row.get("revoked_reason"), MAX_NOTE),
    }


def _normalize_state(raw: Any) -> Dict[str, Any]:
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    node = raw.get("node")
    if isinstance(node, Mapping):
        state["node"]["label"] = _clean(node.get("label"), 80)
        tier = _clean(node.get("tier"), 20).lower()
        if tier in TIERS:
            state["node"]["tier"] = tier
    raw_agents = raw.get("agents")
    if isinstance(raw_agents, Mapping):
        for raw_id, row in list(raw_agents.items())[:MAX_AGENTS]:
            try:
                ident = _agent_id(raw_id)
            except MailboxError:
                continue
            if not isinstance(row, Mapping):
                continue
            tier = _clean(row.get("tier"), 20).lower()
            state["agents"][ident] = {
                "id": ident,
                "label": _clean(row.get("label"), MAX_AGENT_LABEL) or ident,
                "tier": tier if tier in TIERS else state["node"]["tier"],
                "created_at": _clean(row.get("created_at"), 40),
            }
    raw_grants = raw.get("grants")
    if isinstance(raw_grants, Mapping):
        for grant_id, row in list(raw_grants.items())[:MAX_GRANTS]:
            clean = _normalize_grant(row)
            if clean and clean["id"] == _clean(grant_id, 80):
                state["grants"][clean["id"]] = clean
    raw_messages = raw.get("messages")
    if isinstance(raw_messages, Mapping):
        for message_id, row in list(raw_messages.items())[:MAX_MESSAGES]:
            clean = _normalize_message(row)
            if clean and clean["id"] == _clean(message_id, 80):
                state["messages"][clean["id"]] = clean
    raw_outbox = raw.get("outbox")
    if isinstance(raw_outbox, list):
        ids = [_clean(item, 80) for item in raw_outbox if _clean(item, 80) in state["messages"]]
        state["outbox"] = list(dict.fromkeys(ids))[:MAX_OUTBOX]
    raw_inbox = raw.get("inbox")
    if isinstance(raw_inbox, list):
        ids = [_clean(item, 80) for item in raw_inbox if _clean(item, 80) in state["messages"]]
        state["inbox"] = list(dict.fromkeys(ids))[:MAX_INBOX]
    raw_seen = raw.get("seen_ids")
    if isinstance(raw_seen, list):
        state["seen_ids"] = [
            _clean(item, 80) for item in raw_seen if _clean(item, 80)
        ][-MAX_SEEN:]
    return state


def _audit_digest(entry: Mapping[str, Any]) -> str:
    body = {
        "seq": entry.get("seq"),
        "at": entry.get("at"),
        "action": entry.get("action"),
        "actor": entry.get("actor"),
        "subject": entry.get("subject"),
        "message_id": entry.get("message_id"),
        "detail": entry.get("detail"),
        "meta": entry.get("meta"),
        "prev_hash": entry.get("prev_hash"),
    }
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()


def _read_audit_rows(root: Path) -> Tuple[List[Dict[str, Any]], str]:
    """Read raw JSONL audit rows and report the first damage, if any."""
    path = _audit_path(root)
    if not safe_state_path(root, path):
        return [], "audit path is not safe"
    if not path.is_file():
        return [], ""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return [], "audit file is unreadable"
    rows: List[Dict[str, Any]] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError:
            return rows, f"audit entry {number} is not valid JSON"
        if not isinstance(item, dict):
            return rows, f"audit entry {number} is not an object"
        rows.append(item)
    return rows, ""


def _clean_audit_row(item: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "seq": item.get("seq"),
        "at": _clean(item.get("at"), 40),
        "action": _clean(item.get("action"), 80),
        "actor": _clean(item.get("actor"), 64) or "owner",
        "subject": _clean(item.get("subject"), 120),
        "message_id": _clean(item.get("message_id"), 80),
        "detail": _clean(item.get("detail"), 300),
        "meta": _clean_meta(item.get("meta")),
        "prev_hash": _clean(item.get("prev_hash"), 64),
        "hash": _clean(item.get("hash"), 64),
    }


def _load_audit(root: Path) -> List[Dict[str, Any]]:
    rows, damage = _read_audit_rows(root)
    if damage:
        return []
    return [_clean_audit_row(item) for item in rows]


def _verify_audit_rows(rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    if not rows:
        return {"ok": True, "entries": 0, "reason": "no audit entries yet", "first_bad": 0}
    prev = AUDIT_ZERO_HASH
    for index, item in enumerate(rows, start=1):
        if not isinstance(item, Mapping):
            return {"ok": False, "entries": index - 1, "reason": "audit entry is not an object", "first_bad": index}
        if item.get("seq") != index:
            return {"ok": False, "entries": index - 1, "reason": "audit sequence is broken", "first_bad": index}
        if item.get("prev_hash") != prev:
            return {"ok": False, "entries": index - 1, "reason": "audit chain is broken", "first_bad": index}
        expected = _audit_digest(item)
        if item.get("hash") != expected:
            return {"ok": False, "entries": index - 1, "reason": "audit entry hash does not match", "first_bad": index}
        prev = expected
    return {"ok": True, "entries": len(rows), "reason": "audit chain is intact", "first_bad": 0}


def _append_audit_unlocked(
    root: Path,
    action: str,
    *,
    actor: str = "owner",
    subject: str = "",
    message_id: str = "",
    detail: str = "",
    meta: Optional[Mapping[str, Any]] = None,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    clean_action = _clean(action, 80)
    if not clean_action:
        raise MailboxError("an audit action name is required")
    rows, damage = _read_audit_rows(root)
    if damage:
        raise MailboxError(
            "the mailbox audit log is damaged; repair or archive it before new actions: " + damage
        )
    report = _verify_audit_rows(rows)
    if not report["ok"]:
        raise MailboxError(
            "the mailbox audit log is damaged; repair or archive it before new actions: "
            + str(report["reason"])
        )
    if len(rows) >= MAX_AUDIT_ENTRIES:
        raise MailboxError("the mailbox audit log is full; archive old entries before new actions")
    try:
        last_seq = int(rows[-1].get("seq")) if rows else 0
    except (TypeError, ValueError):
        last_seq = len(rows)
    prev_hash = str(rows[-1].get("hash") or "") if rows else AUDIT_ZERO_HASH
    if len(prev_hash) != 64:
        prev_hash = AUDIT_ZERO_HASH
    body: Dict[str, Any] = {
        "seq": last_seq + 1,
        "at": utc_stamp(clock),
        "action": clean_action,
        "actor": _clean(actor, 64) or "owner",
        "subject": _clean(subject, 120),
        "message_id": _clean(message_id, 80),
        "detail": _clean(detail, 300),
        "meta": _clean_meta(meta),
        "prev_hash": prev_hash,
    }
    entry = dict(body)
    entry["hash"] = _audit_digest(body)
    path = _audit_path(root)
    if not safe_state_path(root, path):
        raise MailboxError("the mailbox audit path is not safe to write")
    try:
        append_private_text(
            path,
            json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n",
        )
    except OSError as exc:
        raise MailboxError(f"the mailbox audit log could not be saved: {exc}") from None
    return dict(entry)


def append_audit(
    root: Path,
    action: str,
    *,
    actor: str = "owner",
    subject: str = "",
    message_id: str = "",
    detail: str = "",
    meta: Optional[Mapping[str, Any]] = None,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    """Append one hash-chained audit entry to the local mailbox audit log."""
    with _mailbox_lock(root):
        return _append_audit_unlocked(
            root,
            action,
            actor=actor,
            subject=subject,
            message_id=message_id,
            detail=detail,
            meta=meta,
            clock=clock,
        )


def verify_audit_log(root: Path) -> Dict[str, Any]:
    """Check the audit file chain and return its plain verification result."""
    rows, damage = _read_audit_rows(root)
    if damage:
        if rows:
            return {"ok": False, "entries": len(rows), "reason": damage, "first_bad": len(rows) + 1}
        return {"ok": False, "entries": 0, "reason": damage, "first_bad": 1}
    return _verify_audit_rows(rows)


# ---------------------------------------------------------------------------
# transports
# ---------------------------------------------------------------------------
class MailboxTransport:
    """Two-method transport interface for a LAN or Meshtastic bridge."""

    channel = "lan"

    def send(self, envelope: Mapping[str, Any]) -> None:  # pragma: no cover - interface
        raise NotImplementedError

    def receive(self) -> List[Dict[str, Any]]:  # pragma: no cover - interface
        raise NotImplementedError


class SpoolTransport(MailboxTransport):
    """File-backed store-and-forward spool for tests, demos and local bridges."""

    channel = "lan"

    def __init__(
        self,
        path: Path,
        channel: str = "lan",
        *,
        available: bool = True,
        max_lines: int = MAX_SPOOL_LINES,
    ) -> None:
        name = str(channel or "lan").strip().lower()
        if name not in CHANNELS:
            raise MailboxError("channel must be lan or meshtastic")
        self.path = _checked_local_path(path, f"{name} spool")
        self.channel = name
        self.available = bool(available)
        self.max_lines = max(1, min(MAX_SPOOL_LINES, int(max_lines)))

    def _check_path(self) -> None:
        parent = self.path.parent
        for guard in (parent.parent, parent):
            if is_link_like(guard):
                raise MailboxTransportError("the mailbox spool folder must not be a symbolic link")
            if guard.exists() and not guard.is_dir():
                raise MailboxTransportError("the mailbox spool path is not a folder")
        if is_link_like(self.path):
            raise MailboxTransportError("the mailbox spool file must not be a symbolic link")
        if self.path.exists() and self.path.is_dir():
            raise MailboxTransportError("the mailbox spool file is a folder")

    def _lines(self) -> List[str]:
        if not self.path.is_file():
            return []
        try:
            text = self.path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return []
        return [line for line in text.splitlines() if line.strip()][-self.max_lines:]

    def _spool_lock_path(self) -> Path:
        digest = hashlib.sha256(
            os.path.normcase(str(self.path)).encode("utf-8")
        ).hexdigest()[:16]
        return self.path.with_name(f".offgrid-spool-{digest}.lock")

    @contextmanager
    def _spool_lock(self):
        """Serialize spool read-modify-write cycles across processes."""
        with _locked_file(
            self._spool_lock_path(),
            open_label=f"{self.channel} mailbox spool lock",
            busy_message=(
                f"the {self.channel} mailbox spool is busy in another process; try again shortly"
            ),
            error_cls=MailboxTransportError,
        ):
            yield

    def send(self, envelope: Mapping[str, Any]) -> None:
        if not self.available:
            raise MailboxTransportError(f"the {self.channel} mailbox transport is offline")
        self._check_path()
        line = json.dumps(envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        if len(line.encode("utf-8")) > MAX_ENVELOPE_BYTES:
            raise MailboxTransportError("the mailbox envelope is too large to send")
        try:
            with self._spool_lock():
                lines = self._lines()
                lines.append(line)
                write_private_text(self.path, "\n".join(lines[-self.max_lines:]) + "\n")
        except OSError as exc:
            raise MailboxTransportError(f"could not write the {self.channel} mailbox spool: {exc}") from None

    def receive(self) -> List[Dict[str, Any]]:
        if not self.available:
            raise MailboxTransportError(f"the {self.channel} mailbox transport is offline")
        self._check_path()
        if not self.path.is_file():
            return []
        with self._spool_lock():
            lines = self._lines()
        envelopes: List[Dict[str, Any]] = []
        for line in lines:
            if len(line.encode("utf-8")) > MAX_ENVELOPE_BYTES:
                continue
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                envelopes.append(item)
        return envelopes


class LanSpoolTransport(SpoolTransport):
    """Local file spool that stands in for a LAN store-and-forward bridge."""

    def __init__(self, path: Path, *, available: bool = True) -> None:
        super().__init__(path, "lan", available=available)


class MeshtasticSpoolTransport(SpoolTransport):
    """Local file spool that stands in for a Meshtastic store-and-forward bridge."""

    def __init__(self, path: Path, *, available: bool = True) -> None:
        super().__init__(path, "meshtastic", available=available)


# ---------------------------------------------------------------------------
# mailbox
# ---------------------------------------------------------------------------
class AgentMailbox:
    """One node's local agent mailbox, grants, store-and-forward and audit log."""

    def __init__(
        self,
        root: Any,
        *,
        clock: Optional[Callable[[], float]] = None,
        transports: Optional[Mapping[str, MailboxTransport]] = None,
        lan_path: Optional[Any] = None,
        meshtastic_path: Optional[Any] = None,
    ) -> None:
        self.root = _checked_local_path(root, "mailbox workspace")
        self.clock = clock
        if transports is None:
            lan_file = (
                _spool_file_path(lan_path, "lan")
                if lan_path is not None
                else _default_spool_path(self.root, "lan")
            )
            mesh_file = (
                _spool_file_path(meshtastic_path, "meshtastic")
                if meshtastic_path is not None
                else _default_spool_path(self.root, "meshtastic")
            )
            self.transports = {
                "lan": LanSpoolTransport(lan_file),
                "meshtastic": MeshtasticSpoolTransport(mesh_file),
            }
        else:
            self.transports = {}
            for name, transport in transports.items():
                key = str(name or "").strip().lower()
                if key in CHANNELS and isinstance(transport, MailboxTransport):
                    self.transports[key] = transport
        self._lock = threading.RLock()

    @contextmanager
    def _transaction(self):
        """Hold the mailbox lock and roll back state/audit on a storage error."""
        with self._lock:
            with _mailbox_lock(self.root):
                state_path = _state_path(self.root)
                audit_path = _audit_path(self.root)
                old_state = state_path.read_bytes() if state_path.is_file() else None
                old_audit = audit_path.read_bytes() if audit_path.is_file() else None
                try:
                    yield
                except MailboxRefused:
                    raise
                except BaseException:
                    self._restore_file(state_path, old_state)
                    self._restore_file(audit_path, old_audit)
                    raise

    @staticmethod
    def _restore_file(path: Path, old: Optional[bytes]) -> None:
        try:
            if old is None:
                if path.is_file():
                    path.unlink()
            else:
                write_private_text(path, old.decode("utf-8"))
        except (OSError, UnicodeError):
            pass

    # -- state and audit --------------------------------------------------
    def _now(self) -> str:
        return utc_stamp(self.clock)

    def _load(self) -> Dict[str, Any]:
        return _normalize_state(read_private_json(self.root, _state_path(self.root)))

    def _save(self, state: Mapping[str, Any]) -> None:
        path = _state_path(self.root)
        if not safe_state_path(self.root, path):
            raise MailboxError("the mailbox state path is not safe to write")
        write_private_json(
            self.root,
            path,
            state,
            error_cls=MailboxError,
            invalid_message="the mailbox state path is not safe to write",
            failure_prefix="the mailbox state could not be saved",
        )

    def _audit(
        self,
        action: str,
        *,
        actor: str = "owner",
        subject: str = "",
        message_id: str = "",
        detail: str = "",
        meta: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        return _append_audit_unlocked(
            self.root,
            action,
            actor=actor,
            subject=subject,
            message_id=message_id,
            detail=detail,
            meta=meta,
            clock=self.clock,
        )

    def audit_entries(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in _load_audit(self.root)]

    def recent_audit(self, limit: int = 50) -> List[Dict[str, Any]]:
        try:
            count = max(1, min(MAX_AUDIT_ENTRIES, int(limit)))
        except (TypeError, ValueError):
            count = 50
        entries = self.audit_entries()
        return list(reversed(entries[-count:]))

    def verify_audit(self) -> Dict[str, Any]:
        with self._lock:
            return verify_audit_log(self.root)

    # -- node and agents --------------------------------------------------
    def configure(self, label: Any, *, tier: Any = "phone") -> Dict[str, Any]:
        name = _clean(label, 80)
        if not name:
            raise MailboxError("give this mailbox node a short name")
        tier_key = str(tier or "phone").strip().lower()
        if tier_key not in TIERS:
            raise MailboxError("tier must be phone, hub or server")
        with self._transaction():
            state = self._load()
            state["node"]["label"] = name
            state["node"]["tier"] = tier_key
            self._save(state)
            self._audit(
                "node_configured",
                subject=name,
                detail=f"Node tier set to {tier_key}.",
                meta={"tier": tier_key},
            )
        return {"ok": True, "node": dict(state["node"])}

    def add_agent(self, agent: Any, *, label: Any = "", tier: Any = "") -> Dict[str, Any]:
        ident = _agent_id(agent)
        with self._transaction():
            state = self._load()
            if ident in state["agents"]:
                self._audit(
                    "agent_refused",
                    subject=ident,
                    detail="An agent with this id already exists.",
                    meta={"reason": "duplicate"},
                )
                raise MailboxRefused(f"agent {ident} already exists")
            if len(state["agents"]) >= MAX_AGENTS:
                raise MailboxError("the agent list is full")
            tier_key = str(tier or state["node"]["tier"]).strip().lower()
            if tier_key not in TIERS:
                raise MailboxError("tier must be phone, hub or server")
            row = {
                "id": ident,
                "label": _clean(label, MAX_AGENT_LABEL) or ident,
                "tier": tier_key,
                "created_at": self._now(),
            }
            state["agents"][ident] = row
            self._save(state)
            self._audit("agent_added", subject=ident, detail=f"Agent {row['label']} added on {tier_key} tier.")
        return {"ok": True, "agent": dict(row)}

    def list_agents(self) -> List[Dict[str, Any]]:
        with self._lock:
            state = self._load()
            return [dict(item) for item in state["agents"].values()]

    # -- grants -----------------------------------------------------------
    def _new_grant_id(self, state: Mapping[str, Any]) -> str:
        number = len(state.get("grants") or {}) + 1
        while f"grant-{number}" in state["grants"]:
            number += 1
        return f"grant-{number}"

    def grant(
        self,
        from_agent: Any,
        to_agent: Any,
        *,
        channels: Any = None,
        scopes: Any = None,
        consent: bool = False,
        note: Any = "",
    ) -> Dict[str, Any]:
        sender = _agent_id(from_agent, "from agent")
        recipient = _agent_id(to_agent, "to agent")
        if not consent:
            with self._transaction():
                self._audit(
                    "grant_refused",
                    subject=f"{sender}->{recipient}",
                    detail="Explicit owner consent is required for a mailbox grant.",
                    meta={"reason": "consent_missing"},
                )
            raise MailboxRefused(
                "A mailbox grant needs explicit owner consent. Add --consent and name the agents and channels."
            )
        clean_channels = _choice_list(channels, CHANNELS, ("lan", "meshtastic"), "channels")
        clean_scopes = _choice_list(scopes, SCOPES, ("send", "receive"), "scopes")
        with self._transaction():
            state = self._load()
            if len(state["grants"]) >= MAX_GRANTS:
                raise MailboxError("the grant list is full; revoke an old grant first")
            grant_id = self._new_grant_id(state)
            row = {
                "id": grant_id,
                "from": sender,
                "to": recipient,
                "channels": clean_channels,
                "scopes": clean_scopes,
                "note": _clean(note, MAX_NOTE),
                "created_at": self._now(),
                "revoked_at": "",
                "revoked_reason": "",
            }
            state["grants"][grant_id] = row
            self._save(state)
            self._audit(
                "grant_created",
                subject=f"{sender}->{recipient}",
                detail=f"Granted {', '.join(clean_scopes)} on {', '.join(clean_channels)}.",
                meta={
                    "grant_id": grant_id,
                    "from": sender,
                    "to": recipient,
                    "channels": clean_channels,
                    "scopes": clean_scopes,
                },
            )
        return {"ok": True, "grant": dict(row)}

    def list_grants(self, *, include_revoked: bool = False) -> List[Dict[str, Any]]:
        with self._lock:
            rows = [dict(item) for item in self._load()["grants"].values()]
        if not include_revoked:
            rows = [row for row in rows if not row.get("revoked_at")]
        return rows

    def _active_grant(
        self,
        state: Mapping[str, Any],
        sender: str,
        recipient: str,
        channel: str,
        scope: str,
    ) -> Optional[Dict[str, Any]]:
        matches = [
            row
            for row in state["grants"].values()
            if not row.get("revoked_at")
            and row.get("from") == sender
            and row.get("to") == recipient
            and channel in (row.get("channels") or [])
            and scope in (row.get("scopes") or [])
        ]
        if not matches:
            return None
        return matches[-1]

    def revoke_grant(
        self,
        ref: Any,
        *,
        to_agent: Any = "",
        reason: Any = "",
        actor: str = "owner",
    ) -> Dict[str, Any]:
        key = _clean(ref, 80).lower()
        target = _clean(to_agent, MAX_AGENT_ID).lower()
        if not key:
            raise MailboxError("give a grant id or the from agent to revoke")
        with self._transaction():
            state = self._load()
            matches: List[Dict[str, Any]] = []
            if key in state["grants"]:
                matches = [state["grants"][key]]
            else:
                matches = [
                    row
                    for row in state["grants"].values()
                    if row.get("from") == key and (not target or row.get("to") == target)
                ]
            active = [row for row in matches if not row.get("revoked_at")]
            if not active:
                self._audit(
                    "grant_revoke_refused",
                    actor=actor,
                    subject=key,
                    detail="No active grant matches that id or agent pair.",
                    meta={"reason": "not_found"},
                )
                raise MailboxRefused("no active grant matches that id or agent pair")
            now = self._now()
            clean_reason = _clean(reason, MAX_NOTE)
            blocked = 0
            pairs = {(row["from"], row["to"]) for row in active}
            for row in active:
                row["revoked_at"] = now
                row["revoked_reason"] = clean_reason
            # Block queued mail only when no other active grant still allows
            # sending it on its channel. Revoking a handoff-only grant must not
            # stop mail with its own active send grant.
            for message_id in list(state["outbox"]):
                message = state["messages"].get(message_id)
                if not isinstance(message, dict) or message.get("status") != "queued":
                    continue
                pair = (message.get("from"), message.get("to"))
                if pair not in pairs:
                    continue
                channel = str(message.get("channel") or "lan")
                if self._active_grant(state, pair[0], pair[1], channel, "send") is not None:
                    continue
                message["status"] = "blocked_revoked"
                message["error"] = "grant revoked before send"
                blocked += 1
                self._audit(
                    "message_blocked",
                    actor=actor,
                    subject=f"{pair[0]}->{pair[1]}",
                    message_id=message_id,
                    detail="Queued message blocked because no active send grant remains.",
                    meta={"channel": channel},
                )
            self._save(state)
            revoked_ids = [row["id"] for row in active]
            self._audit(
                "grant_revoked",
                actor=actor,
                subject=f"{active[0]['from']}->{active[0]['to']}",
                detail=f"Revoked {len(active)} grant(s); blocked {blocked} queued message(s).",
                meta={
                    "grant_ids": revoked_ids,
                    "blocked_messages": blocked,
                    "reason": clean_reason,
                },
            )
        return {
            "ok": True,
            "revoked": revoked_ids,
            "blocked_queued": blocked,
            "note": "Delivered messages stay in inboxes; revocation is not a recall.",
        }

    # -- sending, queueing and flushing ----------------------------------
    def _envelope(self, message: Mapping[str, Any]) -> Dict[str, Any]:
        return {
            "version": ENVELOPE_VERSION,
            "id": message["id"],
            "from": message["from"],
            "to": message["to"],
            "subject": message["subject"],
            "body": message["body"],
            "created_at": message["created_at"],
            "channel": message["channel"],
            "tier": message["tier"],
            "handoffs": [dict(item) for item in message.get("handoffs") or []],
        }

    def _try_send(self, channel: str, envelope: Mapping[str, Any]) -> Optional[str]:
        transport = self.transports.get(channel)
        if transport is None:
            return f"no {channel} mailbox transport is configured"
        try:
            transport.send(envelope)
        except Exception as exc:  # noqa: BLE001 - a radio or LAN failure must queue mail
            return _clean(str(exc), 200) or exc.__class__.__name__
        return None

    def send(
        self,
        from_agent: Any,
        to_agent: Any,
        subject: Any,
        body: Any,
        *,
        channel: Any = "lan",
    ) -> Dict[str, Any]:
        sender = _agent_id(from_agent, "from agent")
        recipient = _agent_id(to_agent, "to agent")
        clean_subject = _clean(subject, MAX_SUBJECT)
        clean_body = _clean_body(body)
        if not clean_body:
            raise MailboxError("write a short message body")
        channel_key = str(channel or "lan").strip().lower()
        if channel_key not in CHANNELS:
            raise MailboxError("channel must be lan or meshtastic")
        with self._transaction():
            state = self._load()
            if sender not in state["agents"]:
                self._audit(
                    "send_refused",
                    actor=sender,
                    subject=f"{sender}->{recipient}",
                    detail="Sender is not a local agent in this mailbox.",
                    meta={"reason": "unknown_sender", "channel": channel_key},
                )
                raise MailboxRefused(
                    f"agent {sender} is not registered here. Run: offgrid mailbox agent-add {sender}"
                )
            active = self._active_grant(state, sender, recipient, channel_key, "send")
            if active is None:
                self._audit(
                    "send_refused",
                    actor=sender,
                    subject=f"{sender}->{recipient}",
                    detail=f"No active owner grant allows send on {channel_key}.",
                    meta={"reason": "grant_missing_or_revoked", "channel": channel_key},
                )
                raise MailboxRefused(
                    f"no active owner grant lets {sender} send to {recipient} on {channel_key}. "
                    "Ask the owner to grant it with --consent."
                )
            if len(state["messages"]) >= MAX_MESSAGES:
                raise MailboxError("the mailbox message store is full; nothing was deleted")
            if len(state["outbox"]) >= MAX_OUTBOX:
                raise MailboxError("the outbox is full; flush it before sending more mail")
            message_id = "msg-" + secrets.token_hex(8)
            while message_id in state["messages"] or message_id in state["seen_ids"]:
                message_id = "msg-" + secrets.token_hex(8)
            seen = list(state["seen_ids"])
            if message_id not in seen:
                seen.append(message_id)
            state["seen_ids"] = seen[-MAX_SEEN:]
            message = {
                "id": message_id,
                "from": sender,
                "to": recipient,
                "subject": clean_subject,
                "body": clean_body,
                "created_at": self._now(),
                "channel": channel_key,
                "tier": state["node"]["tier"],
                "status": "queued",
                "error": "",
                "tries": 0,
                "received_at": "",
                "handoffs": [],
            }
            # Both agents on the same node can exchange mail locally.
            if recipient in state["agents"]:
                if len(state["inbox"]) >= MAX_INBOX:
                    raise MailboxError("the inbox is full; nothing was deleted")
                message["status"] = "delivered"
                message["received_at"] = self._now()
                state["messages"][message_id] = message
                state["inbox"].append(message_id)
                self._save(state)
                self._audit(
                    "message_delivered",
                    actor=recipient,
                    subject=f"{sender}->{recipient}",
                    message_id=message_id,
                    detail=f"Delivered locally from {sender} on tier {message['tier']}.",
                    meta={"channel": "local", "tier": message["tier"], "grant_id": active["id"]},
                )
                return {
                    "ok": True,
                    "sent": True,
                    "queued": False,
                    "local": True,
                    "message": dict(message),
                }
            state["messages"][message_id] = message
            state["outbox"].append(message_id)
            error = self._try_send(channel_key, self._envelope(message))
            message["tries"] = 1
            if error is None:
                message["status"] = "sent"
                message["error"] = ""
                self._save(state)
                self._audit(
                    "message_sent",
                    actor=sender,
                    subject=f"{sender}->{recipient}",
                    message_id=message_id,
                    detail=f"Sent on {channel_key} (tier {message['tier']}).",
                    meta={"channel": channel_key, "tier": message["tier"], "grant_id": active["id"]},
                )
                return {"ok": True, "sent": True, "queued": False, "message": dict(message)}
            message["status"] = "queued"
            message["error"] = error
            self._save(state)
            self._audit(
                "message_queued",
                actor=sender,
                subject=f"{sender}->{recipient}",
                message_id=message_id,
                detail=f"Saved for store-and-forward on {channel_key}: {error}",
                meta={"channel": channel_key, "tier": message["tier"], "grant_id": active["id"]},
            )
            return {
                "ok": True,
                "sent": False,
                "queued": True,
                "message": dict(message),
                "note": "Transport is offline. The message is saved for store-and-forward.",
            }

    def flush(self, *, channel: Optional[str] = None) -> Dict[str, Any]:
        wanted = str(channel or "").strip().lower() or None
        if wanted is not None and wanted not in CHANNELS:
            raise MailboxError("channel must be lan or meshtastic")
        with self._transaction():
            state = self._load()
            sent = 0
            failed = 0
            blocked = 0
            for message_id in list(state["outbox"]):
                message = state["messages"].get(message_id)
                if not isinstance(message, dict) or message.get("status") != "queued":
                    continue
                message_channel = str(message.get("channel") or "lan")
                if wanted is not None and message_channel != wanted:
                    continue
                active = self._active_grant(
                    state, message["from"], message["to"], message_channel, "send"
                )
                if active is None:
                    message["status"] = "blocked_revoked"
                    message["error"] = "grant revoked or missing"
                    blocked += 1
                    self._audit(
                        "message_blocked",
                        subject=f"{message['from']}->{message['to']}",
                        message_id=message_id,
                        detail="Queued message blocked because its send grant is no longer active.",
                        meta={"channel": message_channel},
                    )
                    continue
                error = self._try_send(message_channel, self._envelope(message))
                message["tries"] = int(message.get("tries") or 0) + 1
                if error is None:
                    message["status"] = "sent"
                    message["error"] = ""
                    sent += 1
                    self._audit(
                        "message_sent",
                        actor=message["from"],
                        subject=f"{message['from']}->{message['to']}",
                        message_id=message_id,
                        detail=f"Flushed on {message_channel} (tier {message.get('tier', '')}).",
                        meta={"channel": message_channel, "tier": message.get("tier", ""), "grant_id": active["id"]},
                    )
                else:
                    message["error"] = error
                    failed += 1
            self._save(state)
            self._audit(
                "flush_completed",
                detail=f"Flush sent {sent}, failed {failed}, blocked {blocked}.",
                meta={"channel": wanted or "all", "sent": sent, "failed": failed, "blocked": blocked},
            )
            remaining = sum(
                1 for message_id in state["outbox"]
                if isinstance(state["messages"].get(message_id), dict)
                and state["messages"][message_id].get("status") == "queued"
            )
        return {
            "ok": failed == 0,
            "sent": sent,
            "failed": failed,
            "blocked": blocked,
            "queued_remaining": remaining,
        }

    # -- receiving --------------------------------------------------------
    def receive(self, *, channel: Optional[str] = None) -> Dict[str, Any]:
        wanted = str(channel or "").strip().lower() or None
        if wanted is not None and wanted not in CHANNELS:
            raise MailboxError("channel must be lan or meshtastic")
        channels = [wanted] if wanted is not None else list(CHANNELS)
        with self._transaction():
            state = self._load()
            accepted: List[Dict[str, Any]] = []
            refused = 0
            duplicates = 0
            errors: Dict[str, str] = {}
            seen = list(state["seen_ids"])
            seen_set = set(seen)
            changed = False
            for channel_name in channels:
                transport = self.transports.get(channel_name)
                if transport is None:
                    continue
                try:
                    envelopes = transport.receive()
                except Exception as exc:  # noqa: BLE001 - an offline transport is reported plainly
                    errors[channel_name] = _clean(str(exc), 200) or exc.__class__.__name__
                    continue
                for raw in envelopes:
                    if not isinstance(raw, Mapping):
                        continue
                    message_id = _clean(raw.get("id"), 80)
                    sender = _clean(raw.get("from"), MAX_AGENT_ID).lower()
                    recipient = _clean(raw.get("to"), MAX_AGENT_ID).lower()
                    if not message_id or not sender or not recipient:
                        continue
                    if message_id in seen_set:
                        duplicates += 1
                        continue
                    seen_set.add(message_id)
                    seen.append(message_id)
                    changed = True
                    if recipient not in state["agents"]:
                        refused += 1
                        self._audit(
                            "receive_refused",
                            actor=recipient,
                            subject=f"{sender}->{recipient}",
                            message_id=message_id,
                            detail="Recipient agent is not registered in this mailbox.",
                            meta={"reason": "unknown_recipient", "channel": channel_name},
                        )
                        continue
                    active = self._active_grant(state, sender, recipient, channel_name, "receive")
                    if active is None:
                        refused += 1
                        self._audit(
                            "receive_refused",
                            actor=recipient,
                            subject=f"{sender}->{recipient}",
                            message_id=message_id,
                            detail=f"No active owner grant allows receive from {sender} on {channel_name}.",
                            meta={"reason": "grant_missing_or_revoked", "channel": channel_name},
                        )
                        continue
                    if len(state["messages"]) >= MAX_MESSAGES or len(state["inbox"]) >= MAX_INBOX:
                        raise MailboxError("the inbox is full; nothing was deleted")
                    tier = _clean(raw.get("tier"), 20).lower()
                    if tier not in TIERS:
                        tier = state["node"]["tier"]
                    handoffs: List[Dict[str, Any]] = []
                    raw_handoffs = raw.get("handoffs")
                    if isinstance(raw_handoffs, list):
                        for item in raw_handoffs[:MAX_HANDOFFS]:
                            clean_handoff = _normalize_handoff(item)
                            if clean_handoff:
                                handoffs.append(clean_handoff)
                    record = {
                        "id": message_id,
                        "from": sender,
                        "to": recipient,
                        "subject": _clean(raw.get("subject"), MAX_SUBJECT),
                        "body": _clean_body(raw.get("body")),
                        "created_at": _clean(raw.get("created_at"), 40),
                        "channel": channel_name,
                        "tier": tier,
                        "status": "delivered",
                        "error": "",
                        "tries": 0,
                        "received_at": self._now(),
                        "handoffs": handoffs,
                    }
                    if not record["body"]:
                        refused += 1
                        self._audit(
                            "receive_refused",
                            actor=recipient,
                            subject=f"{sender}->{recipient}",
                            message_id=message_id,
                            detail="The received message has an empty body.",
                            meta={"reason": "empty_body", "channel": channel_name},
                        )
                        continue
                    state["messages"][message_id] = record
                    state["inbox"].append(message_id)
                    accepted.append(dict(record))
                    self._audit(
                        "message_delivered",
                        actor=recipient,
                        subject=f"{sender}->{recipient}",
                        message_id=message_id,
                        detail=f"Delivered on {channel_name} (tier {tier}).",
                        meta={"channel": channel_name, "tier": tier, "grant_id": active["id"]},
                    )
            if changed:
                state["seen_ids"] = seen[-MAX_SEEN:]
                self._save(state)
            self._audit(
                "receive_completed",
                detail=f"Receive accepted {len(accepted)}, refused {refused}, duplicates {duplicates}.",
                meta={
                    "channel": wanted or "all",
                    "accepted": len(accepted),
                    "refused": refused,
                    "duplicates": duplicates,
                    "errors": errors,
                },
            )
        return {
            "ok": not errors,
            "accepted": accepted,
            "refused": refused,
            "duplicates": duplicates,
            "errors": errors,
            "note": "Receive is store-and-forward. Revoked grants refuse later receipt of queued mail.",
        }

    # -- tier hand-up/down ------------------------------------------------
    def _handoff_refuse(
        self,
        *,
        message_id: str,
        direction: str,
        actor: str,
        reason: str,
        detail: str,
    ) -> None:
        self._audit(
            "handoff_refused",
            actor=actor,
            message_id=message_id,
            detail=detail,
            meta={"direction": direction, "reason": reason},
        )
        raise MailboxRefused(detail)

    def _handoff(
        self,
        message_id: Any,
        direction: str,
        *,
        to_tier: Any = "",
        channel: Any = "",
        actor: str = "owner",
    ) -> Dict[str, Any]:
        ident = _clean(message_id, 80)
        if direction not in ("up", "down"):
            raise MailboxError("handoff direction must be up or down")
        with self._transaction():
            state = self._load()
            message = state["messages"].get(ident)
            if not isinstance(message, dict):
                self._handoff_refuse(
                    message_id=ident,
                    direction=direction,
                    actor=actor,
                    reason="not_found",
                    detail=f"no message matches {ident!r}",
                )
            current_tier = str(message.get("tier") or state["node"]["tier"]).lower()
            if current_tier not in TIERS:
                current_tier = state["node"]["tier"]
            if str(to_tier or "").strip():
                target_tier = str(to_tier).strip().lower()
                if target_tier not in TIERS:
                    self._handoff_refuse(
                        message_id=ident,
                        direction=direction,
                        actor=actor,
                        reason="bad_tier",
                        detail="target tier must be phone, hub or server",
                    )
            else:
                index = TIERS.index(current_tier)
                next_index = index + 1 if direction == "up" else index - 1
                if next_index < 0 or next_index >= len(TIERS):
                    self._handoff_refuse(
                        message_id=ident,
                        direction=direction,
                        actor=actor,
                        reason="tier_limit",
                        detail=f"message is already at the {direction} tier limit ({current_tier})",
                    )
                target_tier = TIERS[next_index]
            current_index = TIERS.index(current_tier)
            target_index = TIERS.index(target_tier)
            if direction == "up" and target_index <= current_index:
                self._handoff_refuse(
                    message_id=ident,
                    direction=direction,
                    actor=actor,
                    reason="not_higher",
                    detail=f"hand-up must move to a higher tier than {current_tier}",
                )
            if direction == "down" and target_index >= current_index:
                self._handoff_refuse(
                    message_id=ident,
                    direction=direction,
                    actor=actor,
                    reason="not_lower",
                    detail=f"hand-down must move to a lower tier than {current_tier}",
                )
            channel_key = str(channel or message.get("channel") or "lan").strip().lower()
            if channel_key not in CHANNELS:
                self._handoff_refuse(
                    message_id=ident,
                    direction=direction,
                    actor=actor,
                    reason="bad_channel",
                    detail="channel must be lan or meshtastic",
                )
            active = self._active_grant(
                state, message["from"], message["to"], channel_key, "handoff"
            )
            if active is None:
                self._handoff_refuse(
                    message_id=ident,
                    direction=direction,
                    actor=actor,
                    reason="grant_missing_or_revoked",
                    detail=(
                        f"no active owner grant allows handoff for {message['from']}->{message['to']} "
                        f"on {channel_key}; grant the handoff scope first"
                    ),
                )
            if len(message.get("handoffs") or []) >= MAX_HANDOFFS:
                raise MailboxError("this message has reached the handoff record limit")
            action = "tier_handed_up" if direction == "up" else "tier_handed_down"
            message["tier"] = target_tier
            message["channel"] = channel_key
            message.setdefault("handoffs", []).append(
                {
                    "at": self._now(),
                    "direction": direction,
                    "from_tier": current_tier,
                    "to_tier": target_tier,
                    "channel": channel_key,
                    "actor": _clean(actor, 64) or "owner",
                }
            )
            self._save(state)
            self._audit(
                action,
                actor=actor,
                subject=f"{message['from']}->{message['to']}",
                message_id=ident,
                detail=f"Handed {direction} from {current_tier} to {target_tier} on {channel_key}.",
                meta={
                    "direction": direction,
                    "from_tier": current_tier,
                    "to_tier": target_tier,
                    "channel": channel_key,
                    "grant_id": active["id"],
                },
            )
        return {"ok": True, "message": dict(message)}

    def hand_up(
        self,
        message_id: Any,
        *,
        to_tier: Any = "",
        channel: Any = "",
        actor: str = "owner",
    ) -> Dict[str, Any]:
        return self._handoff(message_id, "up", to_tier=to_tier, channel=channel, actor=actor)

    def hand_down(
        self,
        message_id: Any,
        *,
        to_tier: Any = "",
        channel: Any = "",
        actor: str = "owner",
    ) -> Dict[str, Any]:
        return self._handoff(message_id, "down", to_tier=to_tier, channel=channel, actor=actor)

    # -- views ------------------------------------------------------------
    def outbox(self) -> List[Dict[str, Any]]:
        with self._lock:
            state = self._load()
            return [
                dict(state["messages"][message_id])
                for message_id in state["outbox"]
                if isinstance(state["messages"].get(message_id), dict)
            ]

    def inbox(self) -> List[Dict[str, Any]]:
        with self._lock:
            state = self._load()
            return [
                dict(state["messages"][message_id])
                for message_id in reversed(state["inbox"])
                if isinstance(state["messages"].get(message_id), dict)
            ]

    def status(self) -> Dict[str, Any]:
        with self._lock:
            state = self._load()
            audit = verify_audit_log(self.root)
        grants = list(state["grants"].values())
        outbox = [
            state["messages"][message_id]
            for message_id in state["outbox"]
            if isinstance(state["messages"].get(message_id), dict)
        ]
        return {
            "ok": True,
            "node": dict(state["node"]),
            "agents": len(state["agents"]),
            "grants_active": sum(1 for row in grants if not row.get("revoked_at")),
            "grants_revoked": sum(1 for row in grants if row.get("revoked_at")),
            "outbox": {
                "total": len(outbox),
                "queued": sum(1 for row in outbox if row.get("status") == "queued"),
                "sent": sum(1 for row in outbox if row.get("status") == "sent"),
                "blocked_revoked": sum(1 for row in outbox if row.get("status") == "blocked_revoked"),
            },
            "inbox": len(state["inbox"]),
            "audit": audit,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        node = data.get("node") or {}
        outbox = data.get("outbox") or {}
        audit = data.get("audit") or {}
        lines = [
            "Agent mailbox",
            f"Node: {node.get('label') or 'not named'} (tier {node.get('tier', 'phone')})",
            f"Agents: {data.get('agents', 0)}; grants active: {data.get('grants_active', 0)}; revoked: {data.get('grants_revoked', 0)}",
            f"Outbox: {outbox.get('total', 0)} total ({outbox.get('queued', 0)} queued, {outbox.get('sent', 0)} sent, {outbox.get('blocked_revoked', 0)} blocked); Inbox: {data.get('inbox', 0)}",
            "Audit: " + ("intact" if audit.get("ok") else "BROKEN") + f" ({audit.get('entries', 0)} entries)",
            "Limits: " + LIMITS,
        ]
        return "\n".join(lines)

    def format_message(self, row: Mapping[str, Any]) -> str:
        lines = [
            f"{row.get('id', '')}  {row.get('from', '')} -> {row.get('to', '')}  [{row.get('status', '')}] tier={row.get('tier', '')} channel={row.get('channel', '')}",
            f"  {row.get('subject', '') or '(no subject)'}",
            f"  {row.get('body', '')}",
        ]
        if row.get("error"):
            lines.append(f"  Error: {row['error']}")
        for item in row.get("handoffs") or []:
            lines.append(
                f"  Handoff {item.get('direction', '')}: {item.get('from_tier', '')} -> {item.get('to_tier', '')} on {item.get('channel', '')}"
            )
        return "\n".join(lines)


def _print_json(data: Any) -> None:
    print(json.dumps(data, indent=2, sort_keys=True))


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=(
            "status", "configure", "agent-add", "agent-list", "grant", "grants",
            "grant-revoke", "send", "flush", "receive", "outbox", "inbox",
            "hand-up", "hand-down", "audit", "audit-verify",
        ),
        help="mailbox action (default: status)",
    )
    parser.add_argument("value", nargs="?", default="", help="agent, message or grant reference")
    parser.add_argument("value2", nargs="?", default="", help="second reference (recipient or to-agent)")
    parser.add_argument("--from", dest="from_agent", default="", help="sender agent id")
    parser.add_argument("--to", default="", help="recipient agent id")
    parser.add_argument("--channel", default="", help="lan or meshtastic")
    parser.add_argument("--channels", default="", help="comma list: lan,meshtastic")
    parser.add_argument("--scopes", default="", help="comma list: send,receive,handoff (default send,receive)")
    parser.add_argument("--subject", default="", help="message subject")
    parser.add_argument("--body", default="", help="message body")
    parser.add_argument("--message", default="", help="message id")
    parser.add_argument("--tier", default="", help="node or agent tier: phone, hub or server")
    parser.add_argument("--to-tier", dest="to_tier", default="", help="target tier for hand-up/hand-down")
    parser.add_argument("--name", default="", help="node or agent label")
    parser.add_argument("--label", default="", help="agent label")
    parser.add_argument("--agent", default="", help="agent id")
    parser.add_argument("--grant", default="", help="grant id")
    parser.add_argument("--consent", action="store_true", help="explicit owner consent for a grant")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--reason", default="", help="reason for revocation")
    parser.add_argument("--limit", type=int, default=50, help="number of audit entries to show")
    parser.add_argument("--lan-path", default=None, help="shared LAN spool file for store-and-forward")
    parser.add_argument("--meshtastic-path", default=None, help="shared Meshtastic spool file for store-and-forward")
    parser.add_argument("--all", dest="include_revoked", action="store_true", help="include revoked grants")
    parser.add_argument("--json", action="store_true", help="JSON output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default .)")


def handle_cli(args: argparse.Namespace) -> int:
    try:
        mailbox = AgentMailbox(
            Path(args.workspace),
            clock=getattr(args, "clock", None),
            lan_path=getattr(args, "lan_path", None),
            meshtastic_path=getattr(args, "meshtastic_path", None),
        )
        action = str(getattr(args, "action", "status") or "status").lower()
        value = str(getattr(args, "value", "") or "").strip()
        value2 = str(getattr(args, "value2", "") or "").strip()

        def emit(data: Any, text: str, code: int = 0) -> int:
            if getattr(args, "json", False):
                _print_json(data)
            else:
                print(text)
            return code

        if action == "status":
            data = mailbox.status()
            return emit(data, mailbox.format_status(data))
        if action == "configure":
            name = str(getattr(args, "name", "") or "").strip() or value
            data = mailbox.configure(name, tier=getattr(args, "tier", "phone"))
            return emit(data, f"Mailbox node {data['node']['label']} set to tier {data['node']['tier']}.")
        if action == "agent-add":
            ident = str(getattr(args, "agent", "") or "").strip() or value
            label = str(getattr(args, "label", "") or "").strip() or str(getattr(args, "name", "") or "").strip()
            data = mailbox.add_agent(ident, label=label, tier=getattr(args, "tier", ""))
            row = data["agent"]
            return emit(data, f"Agent {row['id']} added ({row['label']}) on tier {row['tier']}.")
        if action == "agent-list":
            rows = mailbox.list_agents()
            text = "\n".join(
                f"{row['id']}  {row['label']}  tier={row['tier']}" for row in rows
            ) or "No agents registered yet."
            return emit({"ok": True, "agents": rows}, text)
        if action == "grant":
            sender = str(getattr(args, "from_agent", "") or "").strip() or value
            recipient = str(getattr(args, "to", "") or "").strip() or value2
            data = mailbox.grant(
                sender,
                recipient,
                channels=getattr(args, "channels", ""),
                scopes=getattr(args, "scopes", ""),
                consent=bool(getattr(args, "consent", False)),
                note=getattr(args, "note", ""),
            )
            row = data["grant"]
            return emit(
                data,
                f"Grant {row['id']}: {row['from']} -> {row['to']} on {', '.join(row['channels'])}; scopes {', '.join(row['scopes'])}. Revoke with grant-revoke {row['id']}.",
            )
        if action == "grants":
            rows = mailbox.list_grants(include_revoked=bool(getattr(args, "include_revoked", False)))
            lines = []
            for row in rows:
                state = "revoked" if row.get("revoked_at") else "active"
                lines.append(
                    f"{row['id']}  {row['from']} -> {row['to']}  {state}  channels={','.join(row['channels'])} scopes={','.join(row['scopes'])}"
                )
            return emit({"ok": True, "grants": rows}, "\n".join(lines) or "No grants yet. Grants are off by default.")
        if action == "grant-revoke":
            ref = value or str(getattr(args, "grant", "") or "").strip()
            to_agent = str(getattr(args, "to", "") or "").strip() or value2
            data = mailbox.revoke_grant(
                ref,
                to_agent=to_agent,
                reason=getattr(args, "reason", ""),
            )
            return emit(
                data,
                f"Revoked {len(data['revoked'])} grant(s); blocked {data['blocked_queued']} queued message(s). {data['note']}",
            )
        if action == "send":
            sender = str(getattr(args, "from_agent", "") or "").strip() or value
            recipient = str(getattr(args, "to", "") or "").strip() or value2
            subject = str(getattr(args, "subject", "") or "").strip()
            body = str(getattr(args, "body", "") or "")
            data = mailbox.send(
                sender,
                recipient,
                subject,
                body,
                channel=getattr(args, "channel", "lan") or "lan",
            )
            message = data["message"]
            text = mailbox.format_message(message)
            if data.get("queued"):
                text += "\n" + str(data.get("note", ""))
            return emit(data, text)
        if action == "flush":
            data = mailbox.flush(channel=getattr(args, "channel", "") or None)
            return emit(
                data,
                f"Flush: sent {data['sent']}, failed {data['failed']}, blocked {data['blocked']}, remaining queued {data['queued_remaining']}.",
                0 if data.get("ok") else 1,
            )
        if action == "receive":
            data = mailbox.receive(channel=getattr(args, "channel", "") or None)
            lines = [
                f"Receive: accepted {len(data['accepted'])}, refused {data['refused']}, duplicates {data['duplicates']}."
            ]
            for row in data["accepted"]:
                lines.append(mailbox.format_message(row))
            for channel_name, error in (data.get("errors") or {}).items():
                lines.append(f"  {channel_name}: {error}")
            lines.append(str(data.get("note", "")))
            return emit(data, "\n".join(lines), 0 if data.get("ok") else 1)
        if action == "outbox":
            rows = mailbox.outbox()
            return emit({"ok": True, "outbox": rows}, "\n\n".join(mailbox.format_message(row) for row in rows) or "Outbox is empty.")
        if action == "inbox":
            rows = mailbox.inbox()
            return emit({"ok": True, "inbox": rows}, "\n\n".join(mailbox.format_message(row) for row in rows) or "Inbox is empty.")
        if action in ("hand-up", "hand-down"):
            ident = str(getattr(args, "message", "") or "").strip() or value
            target = str(getattr(args, "to_tier", "") or "").strip() or str(getattr(args, "tier", "") or "").strip()
            channel = getattr(args, "channel", "") or ""
            if action == "hand-up":
                data = mailbox.hand_up(ident, to_tier=target, channel=channel)
            else:
                data = mailbox.hand_down(ident, to_tier=target, channel=channel)
            return emit(data, mailbox.format_message(data["message"]))
        if action == "audit":
            rows = mailbox.recent_audit(limit=getattr(args, "limit", 50))
            lines = []
            for row in rows:
                lines.append(
                    f"#{row['seq']} {row['at']} {row['action']} actor={row['actor']} subject={row['subject']} message={row['message_id']} {row['detail']}"
                )
            return emit({"ok": True, "entries": rows}, "\n".join(lines) or "No audit entries yet.")
        if action == "audit-verify":
            data = mailbox.verify_audit()
            return emit(data, ("Audit OK: " if data["ok"] else "Audit BROKEN: ") + f"{data['reason']} ({data['entries']} entries).", 0 if data["ok"] else 1)
        raise MailboxError("unknown mailbox action")
    except MailboxRefused as exc:
        if getattr(args, "json", False):
            _print_json({"ok": False, "refused": True, "error": str(exc)})
        else:
            print("Refused: " + str(exc))
        return 1
    except (MailboxError, OSError) as exc:
        if getattr(args, "json", False):
            _print_json({"ok": False, "error": str(exc)})
        else:
            print("Error: " + str(exc))
        return 2


__all__ = [
    "AgentMailbox",
    "AUDIT_FILENAME",
    "CHANNELS",
    "ENVELOPE_VERSION",
    "LIMITS",
    "LanSpoolTransport",
    "MAX_AUDIT_ENTRIES",
    "MailboxError",
    "MailboxRefused",
    "MailboxTransport",
    "MailboxTransportError",
    "MeshtasticSpoolTransport",
    "PRIVACY_NOTE",
    "SCHEMA_VERSION",
    "SCOPES",
    "STATE_DIRECTORY",
    "TIERS",
    "add_arguments",
    "append_audit",
    "handle_cli",
    "verify_audit_log",
]


if __name__ == "__main__":
    _parser = argparse.ArgumentParser(description="OffGrid offline agent mailbox")
    add_arguments(_parser)
    raise SystemExit(handle_cli(_parser.parse_args()))
