"""Convoy mode: explicit, revocable alert and location sharing between rigs.

Convoy mode lets two or more rigs share alerts and location over a Meshtastic
radio link.  Every step is opt-in:

* creating or joining a convoy shares nothing;
* an invite code is shown only when the user asks for it, and never sent;
* alerts and location each have their own switch, off by default;
* every switch can be turned off again, a member can be removed (which
  replaces the channel key), and leaving wipes the pairing and the key.

Private channel
---------------
A convoy has a private channel name and a random 32-byte channel key.  The
key is stored in ``.offgrid/field/convoy.json`` with private file permissions
and is never written to the action record or printed in logs.  An invite code
is compact URL-safe base64 JSON that carries the channel name, convoy id and
key; it is shown to the user to hand over in person or over a trusted path.

Radio envelopes carry a payload encrypted with a SHA-256 counter-mode stream
derived from the channel key and a random nonce.  The whole envelope (convoy
id, channel, sender, message id, time, nonce and ciphertext) is authenticated
with HMAC-SHA256 using the channel key (encrypt-then-MAC).  A wrong key, a
tampered envelope, an unknown convoy or a repeated message id is rejected.

This stdlib-only layer is an authenticated private channel for the local
simulation and for the transport envelope.  On a real radio link, the
Meshtastic channel PSK provides the radio encryption as well.  This code has
not been independently audited, and it is not a replacement for a vetted
cryptographic library when stronger protection is required.

Transport
---------
``Transport`` is a two-method interface (``send(envelope)`` and
``receive()``).  A Meshtastic bridge can plug in later without changing this
module.  The default ``LocalRadioTransport`` stores bounded JSON lines in a
file so tests and demos can simulate several rigs on one shared radio file.

Coverage
--------
Coverage depends on radios in range.  OffGrid does not promise coverage from
other people's nodes.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import secrets
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from .field_log import record as log_record
from .path_safety import is_link_like
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "convoy.json"
SCHEMA_VERSION = 1
ENVELOPE_VERSION = 1

MAX_STATE_TEXT = 80
MAX_MESSAGE_TEXT = 500
MAX_INBOX = 200
MAX_SEEN = 400
MAX_MEMBERS = 32
MAX_RADIO_LINES = 2000
MAX_ENVELOPE_BYTES = 4096
MAX_PAYLOAD_BYTES = 2048
KEY_BYTES = 32
NONCE_BYTES = 16
MESSAGE_ID_BYTES = 12

COVERAGE_NOTE = (
    "Coverage depends on radios in range. "
    "OffGrid does not promise coverage from other people's nodes."
)


class ConvoyError(ValueError):
    """A plain-language convoy problem that the user can fix."""


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).split())
    return text[:limit]


def _state_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _empty_state() -> Dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "member_id": "",
        "label": "",
        "convoy": None,
        "retired_key_ids": [],
    }


def _key_bytes(hex_key: Any) -> bytes:
    text = str(hex_key or "").strip()
    try:
        raw = bytes.fromhex(text)
    except ValueError:
        raise ConvoyError("the convoy key is damaged; leave and join again") from None
    if len(raw) != KEY_BYTES:
        raise ConvoyError("the convoy key is damaged; leave and join again")
    return raw


def _key_id(key: bytes) -> str:
    return hashlib.sha256(b"offgrid-convoy-key-id:" + key).hexdigest()[:12]


def _canonical(value: Mapping[str, Any]) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
        "utf-8"
    )


def _keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    blocks = bytearray()
    counter = 0
    while len(blocks) < length:
        counter_bytes = counter.to_bytes(8, "big")
        blocks.extend(hashlib.sha256(key + nonce + counter_bytes).digest())
        counter += 1
    return bytes(blocks[:length])


def _xor(data: bytes, stream: bytes) -> bytes:
    return bytes(first ^ second for first, second in zip(data, stream))


def _mac(key: bytes, envelope_without_mac: Mapping[str, Any]) -> str:
    body = _canonical(envelope_without_mac)
    return hmac.new(key, b"offgrid-convoy-v1:" + body, hashlib.sha256).hexdigest()


def _radio_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / "convoy-radio" / "radio.jsonl"


# ---------------------------------------------------------------------------
# transport
# ---------------------------------------------------------------------------
class Transport:
    """Two-method radio interface that a Meshtastic bridge can implement."""

    def send(self, envelope: Mapping[str, Any]) -> None:  # pragma: no cover - interface
        raise NotImplementedError

    def receive(self) -> List[Dict[str, Any]]:  # pragma: no cover - interface
        raise NotImplementedError


class LocalRadioTransport(Transport):
    """File-backed radio for tests and demos: several rigs share one file."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path).expanduser()

    def _check(self) -> None:
        parent = self.path.parent
        for guard in (parent.parent, parent):
            if is_link_like(guard):
                raise ConvoyError("the local radio folder must not be a symbolic link")
            if guard.exists() and not guard.is_dir():
                raise ConvoyError("the local radio path is not a folder")
        if is_link_like(self.path):
            raise ConvoyError("the local radio file must not be a symbolic link")

    def send(self, envelope: Mapping[str, Any]) -> None:
        self._check()
        line = json.dumps(envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        if len(line.encode("utf-8")) > MAX_ENVELOPE_BYTES:
            raise ConvoyError("the radio message is too large to send")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        existing = self._lines()
        existing.append(line)
        trimmed = existing[-MAX_RADIO_LINES:]
        temporary = self.path.with_name(self.path.name + ".tmp")
        if is_link_like(temporary):
            raise ConvoyError("the local radio file must not be a symbolic link")
        temporary.write_text("\n".join(trimmed) + "\n", encoding="utf-8")
        temporary.replace(self.path)

    def _lines(self) -> List[str]:
        if not self.path.is_file():
            return []
        try:
            text = self.path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return []
        return [line for line in text.splitlines() if line.strip()][-MAX_RADIO_LINES:]

    def receive(self) -> List[Dict[str, Any]]:
        self._check()
        envelopes: List[Dict[str, Any]] = []
        for line in self._lines():
            if len(line.encode("utf-8")) > MAX_ENVELOPE_BYTES:
                continue
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                envelopes.append(item)
        return envelopes


# ---------------------------------------------------------------------------
# invite codes
# ---------------------------------------------------------------------------
def _encode_invite(payload: Mapping[str, Any]) -> str:
    data = _canonical(payload)
    return "ogc1." + base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def preview_invite(code: Any) -> Dict[str, Any]:
    """Read an invite code without joining.  Never returns the key."""
    text = _clean(code, 4096)
    if text.startswith("ogc1."):
        text = text[5:]
    if not text or len(text) > 2048:
        raise ConvoyError("that does not look like a convoy invite code")
    padded = text + "=" * (-len(text) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeError):
        raise ConvoyError("that does not look like a convoy invite code") from None
    if not isinstance(payload, dict) or payload.get("v") != 1:
        raise ConvoyError("that invite code is for a different convoy version")
    for field in ("convoy_id", "channel", "key", "member_id"):
        if not isinstance(payload.get(field), str) or not payload[field]:
            raise ConvoyError("that invite code is incomplete")
    _key_bytes(payload["key"])
    return {
        "convoy_id": _clean(payload["convoy_id"], 64),
        "channel": _clean(payload["channel"], MAX_STATE_TEXT),
        "member_id": _clean(payload["member_id"], 64),
        "label": _clean(payload.get("label"), MAX_STATE_TEXT),
        "key_id": _key_id(_key_bytes(payload["key"])),
    }


# ---------------------------------------------------------------------------
# Convoy
# ---------------------------------------------------------------------------
class Convoy:
    """One rig's convoy state.  All sharing is off until the user turns it on."""

    def __init__(
        self,
        root: Path,
        *,
        transport: Optional[Transport] = None,
        radio_path: Optional[Path] = None,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.transport = transport or LocalRadioTransport(radio_path or _radio_path(self.root))
        self.clock = clock
        self._lock = threading.Lock()

    # -- state ------------------------------------------------------------
    def _now(self) -> str:
        return utc_stamp(self.clock)

    def _load(self) -> Dict[str, Any]:
        raw = read_private_json(self.root, _state_path(self.root))
        if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
            return _empty_state()
        convoy = raw.get("convoy")
        clean: Optional[Dict[str, Any]] = None
        if isinstance(convoy, Mapping) and isinstance(convoy.get("key"), str):
            members: Dict[str, Dict[str, str]] = {}
            raw_members = convoy.get("members")
            if isinstance(raw_members, Mapping):
                for ident, row in list(raw_members.items())[:MAX_MEMBERS]:
                    if not isinstance(row, Mapping):
                        continue
                    members[_clean(ident, 64)] = {
                        "label": _clean(row.get("label"), MAX_STATE_TEXT),
                        "joined_at": _clean(row.get("joined_at"), 40),
                    }
            seen = [
                _clean(item, 64)
                for item in (convoy.get("seen_ids") if isinstance(convoy.get("seen_ids"), list) else [])
                if _clean(item, 64)
            ][:MAX_SEEN]
            inbox = [
                dict(item)
                for item in (convoy.get("inbox") if isinstance(convoy.get("inbox"), list) else [])
                if isinstance(item, Mapping)
            ][:MAX_INBOX]
            clean = {
                "id": _clean(convoy.get("id"), 64),
                "name": _clean(convoy.get("name"), MAX_STATE_TEXT),
                "channel": _clean(convoy.get("channel"), MAX_STATE_TEXT),
                "key": convoy["key"],
                "joined_at": _clean(convoy.get("joined_at"), 40),
                "share_alerts": bool(convoy.get("share_alerts")),
                "share_location": bool(convoy.get("share_location")),
                "members": members,
                "seen_ids": seen,
                "inbox": inbox,
            }
            if not clean["id"] or not clean["key"]:
                clean = None
        retired = [
            _clean(item, 32)
            for item in (
                raw.get("retired_key_ids") if isinstance(raw.get("retired_key_ids"), list) else []
            )
            if _clean(item, 32)
        ][:100]
        return {
            "version": SCHEMA_VERSION,
            "member_id": _clean(raw.get("member_id"), 64),
            "label": _clean(raw.get("label"), MAX_STATE_TEXT),
            "convoy": clean,
            "retired_key_ids": retired,
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        path = _state_path(self.root)
        if not safe_state_path(self.root, path):
            raise ConvoyError("the convoy state path is not safe to write")
        write_private_json(
            self.root,
            path,
            state,
            error_cls=ConvoyError,
            invalid_message="the convoy state path is not safe to write",
            failure_prefix="the convoy state could not be saved",
        )

    def radio_pairing(self) -> Dict[str, Any]:
        """Return a copy of the pairing state for trusted helpers in this package.

        Callers must not print or log the channel key.  This public accessor
        keeps radio helpers such as Convoy Telepathy off the private loader.
        """
        return self._load()

    def _require_convoy(self, state: Mapping[str, Any]) -> Dict[str, Any]:
        convoy = state.get("convoy")
        if not isinstance(convoy, dict):
            raise ConvoyError(
                "this rig is not in a convoy. Create one or join with an invite code."
            )
        return convoy

    def _log(self, category: str, title: str, detail: str = "", meta: Any = None) -> None:
        try:
            log_record(self.root, category, "convoy", title, detail, meta=meta, clock=self.clock)
        except Exception:  # noqa: BLE001 - the action record must not block a safety action
            pass

    # -- pairing ----------------------------------------------------------
    def create(self, name: Any, label: Any = "") -> Dict[str, Any]:
        """Create a convoy on this rig.  Shares nothing until a switch is on."""
        convoy_name = _clean(name, MAX_STATE_TEXT)
        if not convoy_name:
            raise ConvoyError("give the convoy a short name, for example Camp Convoy")
        member_label = _clean(label, MAX_STATE_TEXT) or "This rig"
        with self._lock:
            state = self._load()
            if state.get("convoy"):
                raise ConvoyError(
                    "this rig is already in a convoy. Leave it first if you want a new one."
                )
            convoy_id = secrets.token_hex(8)
            channel = "og-" + secrets.token_hex(6)
            key = secrets.token_bytes(KEY_BYTES)
            member_id = secrets.token_hex(8)
            state["member_id"] = member_id
            state["label"] = member_label
            state["convoy"] = {
                "id": convoy_id,
                "name": convoy_name,
                "channel": channel,
                "key": key.hex(),
                "joined_at": self._now(),
                "share_alerts": False,
                "share_location": False,
                "members": {
                    member_id: {"label": member_label, "joined_at": self._now()}
                },
                "seen_ids": [],
                "inbox": [],
            }
            self._save(state)
            self._log(
                "decision",
                f"Created convoy {convoy_name}",
                "No alerts or location are shared yet.",
                {"convoy_id": convoy_id, "share_alerts": False, "share_location": False},
            )
        return self.status()

    def invite_code(self, *, with_key: bool = False) -> str:
        """Build a pairing code for this convoy.  Shown only when asked for."""
        state = self._load()
        convoy = self._require_convoy(state)
        _key_bytes(convoy["key"])
        payload = {
            "v": 1,
            "convoy_id": convoy["id"],
            "channel": convoy["channel"],
            "key": convoy["key"],
            "member_id": state["member_id"],
            "label": state["label"],
        }
        return _encode_invite(payload)

    def preview_invite(self, code: Any) -> Dict[str, Any]:
        return preview_invite(code)

    def join(self, code: Any, *, consent: bool = False, label: Any = "") -> Dict[str, Any]:
        """Join a convoy with an invite code.  Needs explicit consent."""
        if not consent:
            raise ConvoyError(
                "Joining needs your consent. The invite gives this rig the private "
                "channel name and key. Nothing is shared when you join: alerts and "
                "location stay off until you turn them on. Add --consent to join."
            )
        info = preview_invite(code)
        member_label = _clean(label, MAX_STATE_TEXT) or "This rig"
        with self._lock:
            state = self._load()
            if state.get("convoy"):
                raise ConvoyError(
                    "this rig is already in a convoy. Leave it first if you want to join another."
                )
            if info["key_id"] in state.get("retired_key_ids", []):
                raise ConvoyError(
                    "this invite uses a key that was replaced. Ask the convoy owner for a new invite."
                )
            payload_text = _clean(code, 4096)
            if payload_text.startswith("ogc1."):
                payload_text = payload_text[5:]
            padded = payload_text + "=" * (-len(payload_text) % 4)
            payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
            key = _key_bytes(payload["key"])
            member_id = secrets.token_hex(8)
            members = {
                _clean(payload.get("member_id"), 64) or "owner": {
                    "label": _clean(payload.get("label"), MAX_STATE_TEXT) or "Owner rig",
                    "joined_at": _clean(payload.get("joined_at"), 40),
                },
                member_id: {"label": member_label, "joined_at": self._now()},
            }
            state["member_id"] = member_id
            state["label"] = member_label
            state["convoy"] = {
                "id": info["convoy_id"],
                "name": info["channel"],
                "channel": info["channel"],
                "key": key.hex(),
                "joined_at": self._now(),
                "share_alerts": False,
                "share_location": False,
                "members": members,
                "seen_ids": [],
                "inbox": [],
            }
            self._save(state)
            self._log(
                "decision",
                "Joined a convoy",
                "Nothing is shared yet. Alerts and location are off.",
                {"convoy_id": info["convoy_id"], "share_alerts": False, "share_location": False},
            )
        return self.status()

    def leave(self, *, confirm: bool = False) -> Dict[str, Any]:
        """Leave the convoy and wipe the key and pairing from this rig."""
        if not confirm:
            raise ConvoyError(
                "Leaving wipes this rig's convoy pairing and channel key. "
                "Add --yes to confirm."
            )
        with self._lock:
            state = self._load()
            convoy = self._require_convoy(state)
            convoy_id = convoy["id"]
            retired = list(state.get("retired_key_ids") or [])
            retired.append(_key_id(_key_bytes(convoy["key"])))
            state["retired_key_ids"] = retired[-100:]
            state["convoy"] = None
            self._save(state)
            self._log(
                "decision",
                "Left the convoy",
                "The pairing and channel key were removed from this rig.",
                {"convoy_id": convoy_id},
            )
        return {
            "ok": True,
            "message": "You left the convoy. Its pairing and key were removed from this rig.",
            "coverage_note": COVERAGE_NOTE,
        }

    # -- sharing switches -------------------------------------------------
    def set_share(self, kind: Any, enabled: bool) -> Dict[str, Any]:
        key = str(kind or "").strip().lower()
        if key not in ("alerts", "location"):
            raise ConvoyError("choose alerts or location")
        with self._lock:
            state = self._load()
            convoy = self._require_convoy(state)
            convoy["share_alerts" if key == "alerts" else "share_location"] = bool(enabled)
            self._save(state)
            self._log(
                "decision",
                f"{'Enabled' if enabled else 'Stopped'} sharing {key} with the convoy",
                "Sharing is controlled on this rig and can be turned off at any time.",
                {"convoy_id": convoy["id"], "kind": key, "enabled": bool(enabled)},
            )
        return self.status()

    def revoke(self, target: Any, member_id: Any = "") -> Dict[str, Any]:
        """Turn off sharing, remove a member (rotating the key), or both.

        ``target`` is ``alerts``, ``location``, ``all`` or ``member``.
        """
        name = str(target or "").strip().lower()
        with self._lock:
            state = self._load()
            convoy = self._require_convoy(state)
            if name == "alerts":
                convoy["share_alerts"] = False
                self._save(state)
                self._log("decision", "Revoked alerts sharing", "", {"convoy_id": convoy["id"]})
            elif name == "location":
                convoy["share_location"] = False
                self._save(state)
                self._log("decision", "Revoked location sharing", "", {"convoy_id": convoy["id"]})
            elif name == "all":
                convoy["share_alerts"] = False
                convoy["share_location"] = False
                convoy["inbox"] = []
                self._save(state)
                self._log(
                    "decision",
                    "Revoked all convoy sharing",
                    "Alerts and location are off and the message list was cleared.",
                    {"convoy_id": convoy["id"]},
                )
            elif name == "member":
                ident = _clean(member_id, 64)
                if not ident or ident not in convoy["members"]:
                    raise ConvoyError("choose a member id from the convoy status")
                if ident == state["member_id"]:
                    raise ConvoyError("to remove this rig, use leave")
                convoy["members"].pop(ident, None)
                self._rotate_key(state, convoy, reason="a member was removed")
            else:
                raise ConvoyError("choose alerts, location, all or member")
        return self.status()

    def _rotate_key(self, state: Dict[str, Any], convoy: Dict[str, Any], *, reason: str) -> None:
        old_key = _key_bytes(convoy["key"])
        retired = list(state.get("retired_key_ids") or [])
        retired.append(_key_id(old_key))
        state["retired_key_ids"] = retired[-100:]
        convoy["key"] = secrets.token_bytes(KEY_BYTES).hex()
        convoy["seen_ids"] = []
        self._save(state)
        self._log(
            "decision",
            "Replaced the convoy channel key",
            "All members must be invited again with a new invite code. "
            "Reason: " + _clean(reason, 120) + ".",
            {"convoy_id": convoy["id"]},
        )

    # -- sending ----------------------------------------------------------
    def _seal(
        self,
        convoy: Mapping[str, Any],
        member_id: str,
        kind: str,
        payload: Mapping[str, Any],
        *,
        now: Optional[str] = None,
        sender_label: str = "",
    ) -> Dict[str, Any]:
        key = _key_bytes(convoy["key"])
        plain = _canonical(payload)
        if len(plain) > MAX_PAYLOAD_BYTES:
            raise ConvoyError("that message is too long for a radio packet")
        nonce = secrets.token_bytes(NONCE_BYTES)
        cipher = _xor(plain, _keystream(key, nonce, len(plain)))
        message_id = secrets.token_hex(MESSAGE_ID_BYTES)
        body: Dict[str, Any] = {
            "v": ENVELOPE_VERSION,
            "convoy_id": convoy["id"],
            "channel": convoy["channel"],
            "sender": member_id,
            "sender_label": _clean(sender_label, MAX_STATE_TEXT),
            "id": message_id,
            "ts": now or self._now(),
            "kind": kind,
            "nonce": nonce.hex(),
            "ct": cipher.hex(),
        }
        body["mac"] = _mac(key, body)
        return body

    def _transmit(self, convoy: Dict[str, Any], envelope: Dict[str, Any]) -> None:
        size = len(json.dumps(envelope, sort_keys=True, separators=(",", ":")).encode("utf-8"))
        if size > MAX_ENVELOPE_BYTES:
            raise ConvoyError("that message is too large for a radio packet")
        self.transport.send(envelope)
        seen = list(convoy.get("seen_ids") or [])
        if envelope["id"] not in seen:
            seen.append(envelope["id"])
        convoy["seen_ids"] = seen[-MAX_SEEN:]

    def send_alert(self, text: Any) -> Dict[str, Any]:
        """Send an alert to the convoy.  Needs alerts sharing turned on."""
        message = _clean(text, MAX_MESSAGE_TEXT)
        if not message:
            raise ConvoyError("write the alert text to send")
        with self._lock:
            state = self._load()
            convoy = self._require_convoy(state)
            if not convoy.get("share_alerts"):
                raise ConvoyError(
                    "Alerts sharing is off. Turn it on with: convoy share alerts on"
                )
            payload = {"kind": "alert", "text": message, "at": self._now()}
            envelope = self._seal(
                convoy, state["member_id"], "alert", payload, sender_label=state.get("label", "")
            )
            self._transmit(convoy, envelope)
            self._save(state)
            self._log(
                "alert",
                "Shared a convoy alert",
                message,
                {"convoy_id": convoy["id"], "message_id": envelope["id"]},
            )
        return {
            "ok": True,
            "sent": True,
            "kind": "alert",
            "message_id": envelope["id"],
            "coverage_note": COVERAGE_NOTE,
        }

    def share_location(self, lat: Any, lon: Any) -> Dict[str, Any]:
        """Send this rig's location.  Needs location sharing turned on."""
        try:
            latitude = float(lat)
            longitude = float(lon)
        except (TypeError, ValueError):
            raise ConvoyError("latitude and longitude must be numbers") from None
        if not math.isfinite(latitude) or not math.isfinite(longitude):
            raise ConvoyError("latitude and longitude must be real numbers")
        if latitude < -90 or latitude > 90:
            raise ConvoyError("latitude must be between -90 and 90")
        if longitude < -180 or longitude > 180:
            raise ConvoyError("longitude must be between -180 and 180")
        with self._lock:
            state = self._load()
            convoy = self._require_convoy(state)
            if not convoy.get("share_location"):
                raise ConvoyError(
                    "Location sharing is off. Turn it on with: convoy share location on"
                )
            payload = {
                "kind": "location",
                "lat": round(latitude, 5),
                "lon": round(longitude, 5),
                "at": self._now(),
            }
            envelope = self._seal(
                convoy, state["member_id"], "location", payload, sender_label=state.get("label", "")
            )
            self._transmit(convoy, envelope)
            self._save(state)
            self._log(
                "action",
                "Shared this rig's location with the convoy",
                f"{payload['lat']}, {payload['lon']}",
                {"convoy_id": convoy["id"], "message_id": envelope["id"]},
            )
        return {
            "ok": True,
            "sent": True,
            "kind": "location",
            "lat": payload["lat"],
            "lon": payload["lon"],
            "message_id": envelope["id"],
            "coverage_note": COVERAGE_NOTE,
        }

    # -- receiving --------------------------------------------------------
    def receive(self) -> Dict[str, Any]:
        """Read radio envelopes, verify them and add valid ones to the inbox."""
        accepted: List[Dict[str, Any]] = []
        rejected = {"bad_format": 0, "wrong_convoy": 0, "bad_mac": 0, "replay": 0, "bad_payload": 0}
        with self._lock:
            state = self._load()
            convoy = state.get("convoy")
            if not isinstance(convoy, dict):
                raise ConvoyError("this rig is not in a convoy yet")
            key = _key_bytes(convoy["key"])
            seen = set(convoy.get("seen_ids") or [])
            inbox = list(convoy.get("inbox") or [])
            changed = False
            for raw in self.transport.receive():
                if not isinstance(raw, Mapping):
                    rejected["bad_format"] += 1
                    continue
                try:
                    if len(_canonical(raw)) > MAX_ENVELOPE_BYTES:
                        rejected["bad_format"] += 1
                        continue
                except (TypeError, ValueError):
                    rejected["bad_format"] += 1
                    continue
                required = ("v", "convoy_id", "channel", "sender", "id", "ts", "kind", "nonce", "ct", "mac")
                if any(field not in raw for field in required) or raw.get("v") != ENVELOPE_VERSION:
                    rejected["bad_format"] += 1
                    continue
                if raw.get("convoy_id") != convoy["id"] or raw.get("channel") != convoy["channel"]:
                    rejected["wrong_convoy"] += 1
                    continue
                try:
                    nonce = bytes.fromhex(str(raw["nonce"]))
                    cipher = bytes.fromhex(str(raw["ct"]))
                except ValueError:
                    rejected["bad_format"] += 1
                    continue
                if len(nonce) != NONCE_BYTES or len(cipher) > MAX_PAYLOAD_BYTES:
                    rejected["bad_format"] += 1
                    continue
                body = {field: value for field, value in raw.items() if field != "mac"}
                expected_mac = _mac(key, body)
                if not hmac.compare_digest(expected_mac, str(raw.get("mac") or "")):
                    rejected["bad_mac"] += 1
                    continue
                message_id = str(raw["id"])
                if message_id in seen or raw.get("sender") == state.get("member_id"):
                    rejected["replay"] += 1
                    continue
                try:
                    plain = _xor(cipher, _keystream(key, nonce, len(cipher)))
                    payload = json.loads(plain.decode("utf-8"))
                except (ValueError, UnicodeError):
                    rejected["bad_payload"] += 1
                    continue
                if not isinstance(payload, dict) or payload.get("kind") != raw.get("kind"):
                    rejected["bad_payload"] += 1
                    continue
                sender = _clean(raw.get("sender"), 64)
                members = convoy.setdefault("members", {})
                known = members.get(sender) if isinstance(members, dict) else None
                envelope_label = _clean(raw.get("sender_label"), MAX_STATE_TEXT)
                label = (
                    _clean(known.get("label"), MAX_STATE_TEXT)
                    if isinstance(known, Mapping)
                    else ""
                ) or envelope_label or "Convoy member"
                if isinstance(members, dict) and sender and sender not in members and len(members) < MAX_MEMBERS:
                    members[sender] = {"label": label, "joined_at": str(raw.get("ts") or "")}
                entry: Dict[str, Any] = {
                    "id": message_id,
                    "from": sender,
                    "from_label": label,
                    "at": _clean(payload.get("at") or raw.get("ts"), 40),
                    "kind": str(raw["kind"]),
                }
                if entry["kind"] == "alert":
                    text = _clean(payload.get("text"), MAX_MESSAGE_TEXT)
                    if not text:
                        rejected["bad_payload"] += 1
                        continue
                    entry["text"] = text
                elif entry["kind"] == "location":
                    try:
                        lat = float(payload.get("lat"))
                        lon = float(payload.get("lon"))
                    except (TypeError, ValueError):
                        rejected["bad_payload"] += 1
                        continue
                    if not (math.isfinite(lat) and math.isfinite(lon)) or not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
                        rejected["bad_payload"] += 1
                        continue
                    entry["lat"] = lat
                    entry["lon"] = lon
                else:
                    rejected["bad_payload"] += 1
                    continue
                seen.add(message_id)
                inbox.insert(0, entry)
                accepted.append(entry)
                changed = True
            if changed:
                convoy["seen_ids"] = sorted(seen)[-MAX_SEEN:]
                convoy["inbox"] = inbox[:MAX_INBOX]
                self._save(state)
                if any(item["kind"] == "alert" for item in accepted):
                    self._log(
                        "alert",
                        f"Received {sum(1 for item in accepted if item['kind'] == 'alert')} convoy alert(s)",
                        "",
                        {"convoy_id": convoy["id"], "accepted": len(accepted)},
                    )
        return {
            "ok": True,
            "accepted": accepted,
            "rejected": rejected,
            "coverage_note": COVERAGE_NOTE,
        }

    # -- status -----------------------------------------------------------
    def status(self) -> Dict[str, Any]:
        state = self._load()
        convoy = state.get("convoy")
        if not isinstance(convoy, dict):
            return {
                "in_convoy": False,
                "message": "This rig is not in a convoy.",
                "coverage_note": COVERAGE_NOTE,
            }
        members = [
            {"id": ident, "label": row.get("label", ""), "this_rig": ident == state["member_id"]}
            for ident, row in sorted((convoy.get("members") or {}).items())
        ]
        return {
            "in_convoy": True,
            "convoy": {
                "id": convoy["id"],
                "name": convoy["name"],
                "channel": convoy["channel"],
                "joined_at": convoy["joined_at"],
            },
            "this_rig": {"id": state["member_id"], "label": state["label"]},
            "share_alerts": bool(convoy.get("share_alerts")),
            "share_location": bool(convoy.get("share_location")),
            "members": members,
            "inbox": [dict(item) for item in convoy.get("inbox") or []],
            "coverage_note": COVERAGE_NOTE,
        }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _print_status(data: Mapping[str, Any], *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, indent=2, sort_keys=True))
        return
    if not data.get("in_convoy"):
        print("This rig is not in a convoy.")
        print(COVERAGE_NOTE)
        return
    print(f"Convoy: {data['convoy']['name']} (channel {data['convoy']['channel']})")
    print(f"This rig: {data['this_rig']['label']} ({data['this_rig']['id']})")
    print("Share alerts: " + ("on" if data["share_alerts"] else "off"))
    print("Share location: " + ("on" if data["share_location"] else "off"))
    print("Members:")
    for member in data["members"]:
        mark = " (this rig)" if member["this_rig"] else ""
        print(f"  - {member['label'] or 'Unnamed rig'} [{member['id']}]{mark}")
    inbox = data.get("inbox") or []
    print(f"Messages: {len(inbox)}")
    for item in inbox[:10]:
        if item.get("kind") == "location":
            body = f"location {item.get('lat')}, {item.get('lon')}"
        else:
            body = str(item.get("text") or "")
        print(f"  - {item.get('at', '')} {item.get('from_label', 'Member')}: {body}")
    print(COVERAGE_NOTE)


def add_arguments(parser: Any) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "create",
            "invite",
            "join",
            "status",
            "share",
            "share-location",
            "send",
            "inbox",
            "revoke",
            "leave",
        ],
    )
    parser.add_argument("args", nargs="*", help="words for the chosen action")
    parser.add_argument("--member", default="", help="create: this rig's short label")
    parser.add_argument("--name", default="", help="join: this rig's short label")
    parser.add_argument(
        "--consent", action="store_true", help="join: agree to pair this rig with the convoy"
    )
    parser.add_argument("--yes", action="store_true", help="leave: confirm removing the pairing")
    parser.add_argument("--radio", default="", help="local radio file to use instead of the default")
    parser.add_argument("--json", action="store_true", help="machine-readable output")


def handle_cli(args: Any) -> int:
    root = Path(getattr(args, "workspace", ".") or ".").expanduser()
    radio = Path(args.radio).expanduser() if getattr(args, "radio", "") else None
    convoy = Convoy(root, radio_path=radio)
    action = getattr(args, "action", "status")
    words = list(getattr(args, "args", []) or [])
    as_json = bool(getattr(args, "json", False))
    try:
        if action == "create":
            data = convoy.create(" ".join(words), getattr(args, "member", ""))
            _print_status(data, as_json=as_json)
        elif action == "invite":
            code = convoy.invite_code()
            if as_json:
                print(json.dumps({"invite": code, "coverage_note": COVERAGE_NOTE}, indent=2))
            else:
                print("Convoy invite code (give it only to people you trust):")
                print(code)
                print("Anyone with this code can join the channel. Keep it private.")
                print(COVERAGE_NOTE)
        elif action == "join":
            data = convoy.join(" ".join(words), consent=bool(args.consent), label=getattr(args, "name", ""))
            _print_status(data, as_json=as_json)
        elif action == "status":
            _print_status(convoy.status(), as_json=as_json)
        elif action == "share":
            if len(words) < 2 or str(words[1]).lower() not in ("on", "off"):
                raise ConvoyError("use: convoy share alerts on|off  or  convoy share location on|off")
            data = convoy.set_share(words[0], str(words[1]).lower() == "on")
            _print_status(data, as_json=as_json)
        elif action == "share-location":
            if len(words) < 2:
                raise ConvoyError("use: convoy share-location LAT LON")
            data = convoy.share_location(words[0], words[1])
            if as_json:
                print(json.dumps(data, indent=2, sort_keys=True))
            else:
                print(f"Location shared: {data['lat']}, {data['lon']}")
                print(COVERAGE_NOTE)
        elif action == "send":
            data = convoy.send_alert(" ".join(words))
            if as_json:
                print(json.dumps(data, indent=2, sort_keys=True))
            else:
                print("Alert added to the convoy radio. Other rigs show it when they check in.")
                print(COVERAGE_NOTE)
        elif action == "inbox":
            data = convoy.receive()
            if as_json:
                print(json.dumps(data, indent=2, sort_keys=True))
            else:
                accepted = data["accepted"]
                print(f"New convoy messages: {len(accepted)}")
                for item in accepted:
                    if item.get("kind") == "location":
                        body = f"location {item.get('lat')}, {item.get('lon')}"
                    else:
                        body = str(item.get("text") or "")
                    print(f"  - {item.get('from_label', 'Member')}: {body}")
                rejected = sum(data["rejected"].values())
                if rejected:
                    print(f"Rejected messages: {rejected} (bad key, changed data, or repeat).")
                print(COVERAGE_NOTE)
        elif action == "revoke":
            if not words:
                raise ConvoyError("use: convoy revoke alerts|location|all|member MEMBER_ID")
            member = words[1] if len(words) > 1 else ""
            data = convoy.revoke(words[0], member)
            _print_status(data, as_json=as_json)
        elif action == "leave":
            data = convoy.leave(confirm=bool(args.yes))
            if as_json:
                print(json.dumps(data, indent=2, sort_keys=True))
            else:
                print(data["message"])
                print(COVERAGE_NOTE)
        else:
            print("Unknown convoy action.")
            return 2
    except ConvoyError as exc:
        if as_json:
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        else:
            print(f"Convoy: {exc}")
        return 1
    return 0
