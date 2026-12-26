"""Convoy Telepathy: local mesh positions, status, pins, towns and roads.

Convoy Telepathy extends the existing ``offgrid convoy`` pairing and radio
link.  It does not create a second radio or a second key.  It adds five
message kinds over the same authenticated private channel:

* **position**: a position this rig or a peer reported;
* **status**: a short state note such as ``ok`` or ``need-help``;
* **pin**: a named place with a note that a peer shared;
* **town**: a short town event with optional text, need and offer;
* **road**: a short trail or road condition report shared by ``offgrid road-report``.

What OffGrid promises
---------------------
* Sharing is off by default for every kind.  Turning a kind on needs explicit
  consent, and it can be turned off again at any time.  Turning a kind off
  drops queued outbox messages of that kind and stops new sends.  For road
  reports, turning sharing off also drops queued relay rows of that kind and
  stops relaying peer road envelopes; other kinds keep relaying as before.
* A message that cannot go out now is saved in a local outbox and can be sent
  later.  A message heard from another rig is relayed up to three hops, then
  stops.  This is store-and-forward, not guaranteed delivery.
* **Last heard** is the last valid radio packet received from that rig.  It is
  not live location.  OffGrid never predicts, extrapolates or invents a
  position.  An old time is shown with ``- may be old``.  A rig that was never
  heard shows ``unknown``.
* A pin is a peer's note.  OffGrid does not verify that the place exists or
  that the note is true.
* No network, account, telemetry or cloud.  Tests use simulated radio files;
  no real Meshtastic radio or phone hardware has been tested or is claimed.

The radio envelope format and encryption come from ``field_convoy``.  This
module uses the same channel key, encrypt-then-MAC construction and local
radio file so convoy and telepathy messages travel on the same link.
"""

from __future__ import annotations

import argparse
import hmac
import json
import math
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from .field_convoy import (
    ENVELOPE_VERSION,
    MAX_ENVELOPE_BYTES,
    MAX_PAYLOAD_BYTES,
    MAX_STATE_TEXT,
    MESSAGE_ID_BYTES,
    NONCE_BYTES,
    Convoy,
    ConvoyError,
    LocalRadioTransport,
    Transport,
    _canonical,
    _clean,
    _key_bytes,
    _keystream,
    _mac,
    _radio_path,
    _xor,
)
from .field_log import FieldLogError, record as log_record
from .private_state import (
    parse_iso_stamp,
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "telepathy.json"
SCHEMA_VERSION = 1
STALE_AFTER_SECONDS = 300
MAX_HOPS = 3

MAX_LABEL = 80
MAX_TEXT = 500
MAX_NAME = 120
MAX_NOTE = 500
MAX_EVENT = 60
MAX_ROAD_LOCATION = 160
MAX_PEERS = 64
MAX_PINS = 200
MAX_PACKETS = 200
MAX_INBOX = 200
MAX_SEEN = 500
MAX_OUTBOX = 100
MAX_RELAY_QUEUE = 200

KINDS = ("position", "status", "pin", "town", "road")
ENVELOPE_PREFIX = "tp-"

COVERAGE_NOTE = (
    "Coverage depends on radios in range. OffGrid does not promise delivery "
    "or coverage from other people's nodes."
)
LAST_HEARD_NOTE = (
    "Last heard is the last valid radio packet received from that rig. It is "
    "not live location. A stale or missing time means the rig may be out of "
    "range, off, or not yet heard."
)
SOURCES_NOTE = (
    "Convoy Telepathy makes no safety claim. It shares positions, status, "
    "pins, towns and road reports over a local mesh. " + COVERAGE_NOTE
)
PIN_NOTE = "Shared by a peer. OffGrid did not verify this pin."
POSITION_NOTE = "last reported position, not live tracking"
STORE_FORWARD_MESSAGE = (
    "Radio link unavailable. Saved for store-and-forward."
)


class TelepathyError(ValueError):
    """A plain-language telepathy problem that the user can fix."""


class TelepathyRefused(TelepathyError):
    """A safe refusal: not paired, sharing is off, consent missing, or no link."""


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def _state_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _seal_envelope(
    convoy: Mapping[str, Any],
    member_id: str,
    kind: str,
    payload: Mapping[str, Any],
    *,
    now: str,
    sender_label: str = "",
) -> Dict[str, Any]:
    """Build the same encrypt-then-MAC envelope that field_convoy uses."""
    key = _key_bytes(convoy["key"])
    plain = _canonical(payload)
    if len(plain) > MAX_PAYLOAD_BYTES:
        raise ConvoyError("that message is too long for a radio packet")
    nonce = secrets.token_bytes(NONCE_BYTES)
    cipher = _xor(plain, _keystream(key, nonce, len(plain)))
    body: Dict[str, Any] = {
        "v": ENVELOPE_VERSION,
        "convoy_id": convoy["id"],
        "channel": convoy["channel"],
        "sender": member_id,
        "sender_label": _clean(sender_label, MAX_STATE_TEXT),
        "id": secrets.token_hex(MESSAGE_ID_BYTES),
        "ts": now,
        "kind": kind,
        "nonce": nonce.hex(),
        "ct": cipher.hex(),
    }
    body["mac"] = _mac(key, body)
    return body


def _empty_state() -> Dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "shares": {kind: False for kind in KINDS},
        # Road relaying follows road sharing.  Other kinds keep relaying even
        # when this rig does not send its own messages of that kind.
        "relay": {kind: (kind != "road") for kind in KINDS},
        "peers": {},
        "pins": {},
        "packets": [],
        "inbox": [],
        "seen_ids": [],
        "outbox": [],
        "relay_queue": [],
    }


def _relay_state(state: Mapping[str, Any]) -> Dict[str, bool]:
    """Return whether this rig relays peer messages of each kind."""
    shares = state.get("shares") if isinstance(state.get("shares"), Mapping) else {}
    relay = state.get("relay") if isinstance(state.get("relay"), Mapping) else {}
    result: Dict[str, bool] = {}
    for kind in KINDS:
        if kind == "road":
            result[kind] = bool(shares.get("road")) and bool(relay.get("road", True))
        else:
            result[kind] = bool(relay.get(kind, True))
    return result


def _as_bool(value: Any) -> bool:
    return bool(value) if isinstance(value, bool) else False


def _number(value: Any, label: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool):
        raise TelepathyError(f"{label} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise TelepathyError(f"{label} must be a number") from None
    if not math.isfinite(number) or number < minimum or number > maximum:
        raise TelepathyError(f"{label} must be between {minimum:g} and {maximum:g}")
    return number


def _lat(value: Any) -> float:
    return round(_number(value, "latitude", -90.0, 90.0), 5)


def _lon(value: Any) -> float:
    return round(_number(value, "longitude", -180.0, 180.0), 5)


def _now_seconds(clock: Optional[Callable[[], float]] = None) -> float:
    try:
        value = float(clock()) if callable(clock) else time.time()
        if value != value:
            return time.time()
        return value
    except Exception:  # noqa: BLE001 - keep timing usable if a clock fails
        return time.time()


def _format_age(seconds: int) -> str:
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{seconds // 60} min ago"
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    return f"{hours} h {minutes} min ago"


def _freshness(last_heard_at: Any, now: float) -> Dict[str, Any]:
    stamp = parse_iso_stamp(last_heard_at)
    if stamp is None:
        return {
            "last_heard_at": "",
            "last_heard_age_seconds": None,
            "last_heard_display": "unknown",
            "freshness": "unknown",
        }
    age = max(0, int(now - stamp))
    if age <= STALE_AFTER_SECONDS:
        freshness = "fresh"
        display = _format_age(age)
    else:
        freshness = "stale"
        display = _format_age(age) + " - may be old"
    return {
        "last_heard_at": _clean(last_heard_at, 40),
        "last_heard_age_seconds": age,
        "last_heard_display": display,
        "freshness": freshness,
    }


def _clean_fields(kind: str, raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise TelepathyError("the message fields must be a mapping")
    if kind == "position":
        return {
            "lat": _lat(raw.get("lat")),
            "lon": _lon(raw.get("lon")),
            "label": _clean(raw.get("label"), MAX_LABEL),
        }
    if kind == "status":
        state = _clean(raw.get("state"), 40) or "ok"
        text = _clean(raw.get("text"), MAX_TEXT)
        if not text:
            raise TelepathyError("status needs a short text message")
        return {"state": state, "text": text}
    if kind == "pin":
        name = _clean(raw.get("name"), MAX_NAME)
        if not name:
            raise TelepathyError("a pin needs a short name")
        return {
            "name": name,
            "lat": _lat(raw.get("lat")),
            "lon": _lon(raw.get("lon")),
            "note": _clean(raw.get("note"), MAX_NOTE),
        }
    if kind == "town":
        event = _clean(raw.get("event"), MAX_EVENT)
        if not event:
            raise TelepathyError("a town message needs a short event name")
        return {
            "event": event,
            "text": _clean(raw.get("text"), MAX_TEXT),
            "need": _clean(raw.get("need"), MAX_TEXT),
            "offer": _clean(raw.get("offer"), MAX_TEXT),
        }
    if kind == "road":
        location = _clean(raw.get("location"), MAX_ROAD_LOCATION)
        condition = _clean(raw.get("condition"), 30).lower()
        confidence = _clean(raw.get("confidence"), 20).lower()
        observed_at = _clean(raw.get("observed_at"), 40)
        if not location or not condition:
            raise TelepathyError("a road report needs a location and condition")
        if confidence not in ("low", "medium", "high"):
            raise TelepathyError("road report confidence must be low, medium or high")
        if parse_iso_stamp(observed_at) is None:
            raise TelepathyError("a road report needs a valid observed_at time")
        return {
            "location": location,
            "condition": condition,
            "confidence": confidence,
            "observed_at": observed_at,
            "notes": _clean(raw.get("notes"), MAX_TEXT),
        }
    raise TelepathyError("choose position, status, pin, town or road")


def _normalize_peer(row: Any) -> Dict[str, Any]:
    peer: Dict[str, Any] = {}
    if not isinstance(row, Mapping):
        return peer
    peer["label"] = _clean(row.get("label"), MAX_LABEL)
    peer["last_heard_at"] = _clean(row.get("last_heard_at"), 40)
    position = row.get("position")
    if isinstance(position, Mapping):
        try:
            lat = _lat(position.get("lat"))
            lon = _lon(position.get("lon"))
        except TelepathyError:
            lat = lon = None
        if lat is not None and lon is not None:
            peer["position"] = {
                "lat": lat,
                "lon": lon,
                "reported_at": _clean(position.get("reported_at"), 40),
                "label": _clean(position.get("label"), MAX_LABEL),
            }
    status = row.get("status")
    if isinstance(status, Mapping):
        text = _clean(status.get("text"), MAX_TEXT)
        if text:
            peer["status"] = {
                "state": _clean(status.get("state"), 40) or "ok",
                "text": text,
                "at": _clean(status.get("at"), 40),
            }
    try:
        peer["last_heard_seq"] = int(row.get("last_heard_seq") or 0)
    except (TypeError, ValueError):
        peer["last_heard_seq"] = 0
    return peer


def _normalize_packet(row: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(row, Mapping):
        return None
    kind = str(row.get("kind") or "")
    if kind not in KINDS:
        return None
    message_id = _clean(row.get("message_id"), 64)
    origin_id = _clean(row.get("origin_id"), 64)
    if not message_id or not origin_id:
        return None
    fields = row.get("fields")
    if not isinstance(fields, Mapping):
        return None
    try:
        clean_fields = _clean_fields(kind, fields)
    except TelepathyError:
        return None
    try:
        hops = int(row.get("hops") or 0)
    except (TypeError, ValueError):
        hops = 0
    return {
        "message_id": message_id,
        "kind": kind,
        "origin_id": origin_id,
        "origin_label": _clean(row.get("origin_label"), MAX_LABEL),
        "sent_at": _clean(row.get("sent_at"), 40),
        "received_at": _clean(row.get("received_at"), 40),
        "hops": max(0, min(MAX_HOPS, hops)),
        "drill": _as_bool(row.get("drill")),
        "fields": clean_fields,
    }


def _normalize_state(raw: Any) -> Dict[str, Any]:
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    raw_shares = raw.get("shares")
    if isinstance(raw_shares, Mapping):
        for kind in KINDS:
            state["shares"][kind] = _as_bool(raw_shares.get(kind))
    # Older state files have no relay map.  Keep the old relay behavior for
    # other kinds, and let road relaying follow the saved road share setting.
    state["relay"] = {
        kind: (bool(state["shares"].get("road")) if kind == "road" else True)
        for kind in KINDS
    }
    raw_relay = raw.get("relay")
    if isinstance(raw_relay, Mapping):
        for kind in KINDS:
            if kind in raw_relay:
                state["relay"][kind] = _as_bool(raw_relay.get(kind))
    state["relay"]["road"] = bool(state["shares"].get("road")) and bool(
        state["relay"].get("road", True)
    )
    raw_peers = raw.get("peers")
    if isinstance(raw_peers, Mapping):
        for ident, row in list(raw_peers.items())[:MAX_PEERS]:
            clean_id = _clean(ident, 64)
            clean_peer = _normalize_peer(row)
            if clean_id and clean_peer:
                state["peers"][clean_id] = clean_peer
    raw_pins = raw.get("pins")
    if isinstance(raw_pins, Mapping):
        for pin_id, row in list(raw_pins.items())[:MAX_PINS]:
            if not isinstance(row, Mapping):
                continue
            try:
                lat = _lat(row.get("lat"))
                lon = _lon(row.get("lon"))
            except TelepathyError:
                continue
            key = _clean(pin_id, 80)
            name = _clean(row.get("name"), MAX_NAME)
            if not key or not name:
                continue
            state["pins"][key] = {
                "message_id": key,
                "name": name,
                "lat": lat,
                "lon": lon,
                "note": _clean(row.get("note"), MAX_NOTE),
                "origin_id": _clean(row.get("origin_id"), 64),
                "origin_label": _clean(row.get("origin_label"), MAX_LABEL),
                "sent_at": _clean(row.get("sent_at"), 40),
                "last_heard_at": _clean(row.get("last_heard_at"), 40),
            }
    for list_key, limit in (
        ("packets", MAX_PACKETS),
        ("inbox", MAX_INBOX),
    ):
        rows = raw.get(list_key)
        if isinstance(rows, list):
            cleaned = []
            for row in rows:
                packet = _normalize_packet(row)
                if packet is not None:
                    cleaned.append(packet)
            state[list_key] = cleaned[:limit]
    seen = raw.get("seen_ids")
    if isinstance(seen, list):
        state["seen_ids"] = [
            _clean(item, 64) for item in seen if _clean(item, 64)
        ][-MAX_SEEN:]
    outbox = raw.get("outbox")
    if isinstance(outbox, list):
        cleaned_outbox = []
        for row in outbox[:MAX_OUTBOX]:
            if not isinstance(row, Mapping):
                continue
            kind = str(row.get("kind") or "")
            if kind not in KINDS:
                continue
            try:
                fields = _clean_fields(kind, row.get("fields"))
            except TelepathyError:
                continue
            message_id = _clean(row.get("message_id"), 64)
            if not message_id:
                continue
            cleaned_outbox.append(
                {
                    "message_id": message_id,
                    "kind": kind,
                    "fields": fields,
                    "drill": _as_bool(row.get("drill")),
                    "created_at": _clean(row.get("created_at"), 40),
                    "error": _clean(row.get("error"), 200),
                }
            )
        state["outbox"] = cleaned_outbox
    relay = raw.get("relay_queue")
    if isinstance(relay, list):
        cleaned_relay = []
        for row in relay[:MAX_RELAY_QUEUE]:
            if not isinstance(row, Mapping):
                continue
            kind = str(row.get("kind") or "")
            if kind not in KINDS:
                continue
            try:
                fields = _clean_fields(kind, row.get("fields"))
            except TelepathyError:
                continue
            message_id = _clean(row.get("message_id"), 64)
            if not message_id:
                continue
            try:
                hops = int(row.get("hops") or 0)
            except (TypeError, ValueError):
                hops = 0
            cleaned_relay.append(
                {
                    "message_id": message_id,
                    "kind": kind,
                    "fields": fields,
                    "drill": _as_bool(row.get("drill")),
                    "created_at": _clean(row.get("created_at"), 40),
                    "origin_id": _clean(row.get("origin_id"), 64),
                    "origin_label": _clean(row.get("origin_label"), MAX_LABEL),
                    "hops": max(0, min(MAX_HOPS, hops)),
                }
            )
        state["relay_queue"] = cleaned_relay
    return state


# ---------------------------------------------------------------------------
# Telepathy
# ---------------------------------------------------------------------------
class Telepathy:
    """One rig's convoy telepathy state, using the existing convoy pairing."""

    def __init__(
        self,
        root: Any,
        *,
        transport: Optional[Transport] = None,
        radio_path: Optional[Path] = None,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock
        if transport is None:
            resolved = Path(radio_path).expanduser() if radio_path else _radio_path(self.root)
            self.radio_path: Optional[Path] = resolved
            self.transport: Transport = LocalRadioTransport(resolved)
        else:
            self.radio_path = Path(radio_path).expanduser() if radio_path else None
            self.transport = transport
        self._lock = threading.Lock()

    # -- state ------------------------------------------------------------
    def _now(self) -> str:
        return utc_stamp(self.clock)

    def _now_seconds(self) -> float:
        return _now_seconds(self.clock)

    def _convoy(self) -> Convoy:
        return Convoy(
            self.root,
            transport=self.transport,
            radio_path=self.radio_path,
            clock=self.clock,
        )

    def _pairing(self) -> Dict[str, Any]:
        data = self._convoy().radio_pairing()
        convoy = data.get("convoy")
        member_id = _clean(data.get("member_id"), 64)
        if not isinstance(convoy, dict) or not member_id:
            raise TelepathyRefused(
                "This rig is not paired. Create or join a convoy first: "
                "offgrid convoy create NAME"
            )
        _key_bytes(convoy.get("key"))
        return {
            "raw": data,
            "convoy": convoy,
            "member_id": member_id,
            "label": _clean(data.get("label"), MAX_LABEL) or "This rig",
        }

    def _paired_status(self) -> Optional[Dict[str, Any]]:
        try:
            return self._pairing()
        except TelepathyRefused:
            return None

    def _load(self) -> Dict[str, Any]:
        return _normalize_state(read_private_json(self.root, _state_path(self.root)))

    def _save(self, state: Mapping[str, Any]) -> None:
        path = _state_path(self.root)
        if not safe_state_path(self.root, path):
            raise TelepathyError("the telepathy state path is not safe to write")
        write_private_json(
            self.root,
            path,
            state,
            error_cls=TelepathyError,
            invalid_message="the telepathy state path is not safe to write",
            failure_prefix="the telepathy state could not be saved",
        )

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        try:
            log_record(
                self.root,
                category,
                "telepathy",
                title,
                detail,
                meta=meta,
                clock=self.clock,
            )
        except (FieldLogError, OSError):
            pass

    # -- sharing ----------------------------------------------------------
    def shares(self) -> Dict[str, bool]:
        with self._lock:
            state = self._load()
            return {kind: bool(state["shares"].get(kind, False)) for kind in KINDS}

    def share(self, kind: Any, enabled: bool, *, consent: bool = False) -> Dict[str, Any]:
        name = str(kind or "").strip().lower()
        if name not in KINDS:
            raise TelepathyError("choose position, status, pin, town or road")
        if enabled and not consent:
            raise TelepathyRefused(
                f"Turning on {name} sharing needs your consent. It shares "
                f"{name} messages with your convoy over the radio. Add --consent."
            )
        with self._lock:
            state = self._load()
            state["shares"][name] = bool(enabled)
            dropped = 0
            dropped_relay = 0
            if not enabled:
                outbox = list(state.get("outbox") or [])
                kept = [row for row in outbox if row.get("kind") != name]
                dropped = len(outbox) - len(kept)
                state["outbox"] = kept
            if name == "road":
                if not enabled:
                    relay_queue = list(state.get("relay_queue") or [])
                    kept_relay = [
                        row for row in relay_queue if row.get("kind") != "road"
                    ]
                    dropped_relay = len(relay_queue) - len(kept_relay)
                    state["relay_queue"] = kept_relay
                state["relay"][name] = bool(enabled)
            self._save(state)
            relay_state = _relay_state(state)
            self._log(
                "decision",
                f"{'Enabled' if enabled else 'Stopped'} telepathy {name} sharing",
                "Sharing is controlled on this rig and can be turned off at any time.",
                kind=name,
                enabled=bool(enabled),
                dropped_queued=dropped,
                dropped_relay=dropped_relay,
            )
            shares = {key: bool(state["shares"].get(key, False)) for key in KINDS}
        return {
            "ok": True,
            "kind": name,
            "enabled": bool(enabled),
            "dropped_queued": dropped,
            "dropped_relay": dropped_relay,
            "relay": relay_state,
            "relaying": relay_state.get(name, False),
            "shares": shares,
        }

    def _require_share(self, state: Mapping[str, Any], kind: str) -> None:
        if not state["shares"].get(kind):
            raise TelepathyRefused(
                f"{kind} sharing is off. Turn it on first: offgrid telepathy share "
                f"{kind} --on --consent"
            )

    # -- sending ----------------------------------------------------------
    def _seal_payload(
        self,
        pairing: Mapping[str, Any],
        kind: str,
        fields: Mapping[str, Any],
        *,
        drill: bool = False,
        message_id: Optional[str] = None,
        hops: int = 0,
        created_at: Optional[str] = None,
        origin_id: Optional[str] = None,
        origin_label: Optional[str] = None,
    ) -> tuple:
        payload = {
            "message_id": message_id or secrets.token_hex(MESSAGE_ID_BYTES),
            "kind": kind,
            "origin_id": origin_id or pairing["member_id"],
            "origin_label": origin_label or pairing["label"],
            "created_at": created_at or self._now(),
            "hops": int(hops),
            "drill": bool(drill),
            "fields": dict(fields),
        }
        try:
            envelope = _seal_envelope(
                pairing["convoy"],
                pairing["member_id"],
                ENVELOPE_PREFIX + kind,
                payload,
                now=self._now(),
                sender_label=pairing["label"],
            )
        except ConvoyError as exc:
            raise TelepathyError(str(exc)) from None
        return payload, envelope

    def _try_send(self, envelope: Mapping[str, Any]) -> Optional[str]:
        try:
            self.transport.send(envelope)
        except Exception as exc:  # noqa: BLE001 - a radio failure must not lose a message
            return _clean(str(exc), 200) or exc.__class__.__name__
        return None

    def _send(
        self,
        kind: str,
        fields: Mapping[str, Any],
        *,
        drill: bool = False,
    ) -> Dict[str, Any]:
        if kind not in KINDS:
            raise TelepathyError("choose position, status, pin, town or road")
        clean = _clean_fields(kind, fields)
        with self._lock:
            pairing = self._pairing()
            state = self._load()
            self._require_share(state, kind)
            payload, envelope = self._seal_payload(pairing, kind, clean, drill=drill)
            message_id = payload["message_id"]
            error = self._try_send(envelope)
            if error is not None:
                record = {
                    "message_id": message_id,
                    "kind": kind,
                    "fields": clean,
                    "drill": bool(drill),
                    "created_at": payload["created_at"],
                    "error": error,
                }
                outbox = list(state.get("outbox") or [])
                if len(outbox) >= MAX_OUTBOX:
                    raise TelepathyRefused(
                        "the telepathy outbox is full; nothing was sent or queued "
                        "and no queued messages were deleted"
                    )
                outbox.append(record)
                state["outbox"] = outbox
                self._save(state)
                self._log(
                    "action",
                    f"Queued telepathy {kind} for later delivery",
                    STORE_FORWARD_MESSAGE,
                    message_id=message_id,
                    kind=kind,
                )
                return {
                    "ok": False,
                    "sent": False,
                    "queued": True,
                    "message": STORE_FORWARD_MESSAGE,
                    "message_id": message_id,
                    "coverage_note": COVERAGE_NOTE,
                }
            seen = list(state.get("seen_ids") or [])
            if message_id not in seen:
                seen.append(message_id)
            state["seen_ids"] = seen[-MAX_SEEN:]
            self._save(state)
            self._log(
                "action",
                f"Sent telepathy {kind}",
                "",
                message_id=message_id,
                kind=kind,
                drill=bool(drill),
            )
            return {
                "ok": True,
                "sent": True,
                "queued": False,
                "message_id": message_id,
                "coverage_note": COVERAGE_NOTE,
            }

    def send_raw(self, kind: Any, fields: Mapping[str, Any]) -> Dict[str, Any]:
        name = str(kind or "").strip().lower()
        return self._send(name, fields)

    def send_position(self, lat: Any, lon: Any, *, label: Any = "") -> Dict[str, Any]:
        return self._send(
            "position",
            {"lat": _lat(lat), "lon": _lon(lon), "label": _clean(label, MAX_LABEL)},
        )

    def send_status(self, text: Any, *, state: Any = "ok") -> Dict[str, Any]:
        return self._send(
            "status",
            {"state": _clean(state, 40) or "ok", "text": _clean(text, MAX_TEXT)},
        )

    def send_pin(
        self, name: Any, lat: Any, lon: Any, *, note: Any = ""
    ) -> Dict[str, Any]:
        return self._send(
            "pin",
            {
                "name": _clean(name, MAX_NAME),
                "lat": _lat(lat),
                "lon": _lon(lon),
                "note": _clean(note, MAX_NOTE),
            },
        )

    def send_town(
        self,
        event: Any,
        *,
        text: Any = "",
        need: Any = "",
        offer: Any = "",
        drill: bool = False,
    ) -> Dict[str, Any]:
        return self._send(
            "town",
            {
                "event": _clean(event, MAX_EVENT),
                "text": _clean(text, MAX_TEXT),
                "need": _clean(need, MAX_TEXT),
                "offer": _clean(offer, MAX_TEXT),
            },
            drill=bool(drill),
        )

    def flush(self, kind: Optional[str] = None) -> Dict[str, Any]:
        """Retry saved outbox and relay messages, in order. Optional kind filter."""
        wanted = str(kind or "").strip().lower() or None
        if wanted is not None and wanted not in KINDS:
            raise TelepathyError("choose position, status, pin, town or road")
        with self._lock:
            pairing = self._pairing()
            state = self._load()
            sent_outbox = 0
            failed_outbox = 0
            sent_outbox_ids: List[str] = []
            failed_outbox_ids: List[str] = []
            remaining_outbox: List[Dict[str, Any]] = []
            for row in state.get("outbox") or []:
                row_kind = row["kind"]
                if wanted is not None and row_kind != wanted:
                    remaining_outbox.append(row)
                    continue
                if row_kind == "road" and not state["shares"].get("road"):
                    # Road sharing is off.  Do not send this row; it stays as a
                    # visible unsent row until the owner flushes or re-enables.
                    failed_outbox += 1
                    failed_outbox_ids.append(str(row.get("message_id") or ""))
                    copy = dict(row)
                    copy["error"] = "road sharing is off"
                    remaining_outbox.append(copy)
                    continue
                payload, envelope = self._seal_payload(
                    pairing,
                    row_kind,
                    row["fields"],
                    drill=bool(row.get("drill")),
                    message_id=row["message_id"],
                    created_at=row.get("created_at") or self._now(),
                )
                error = self._try_send(envelope)
                if error is None:
                    sent_outbox += 1
                    sent_outbox_ids.append(str(payload["message_id"]))
                    seen = list(state.get("seen_ids") or [])
                    if payload["message_id"] not in seen:
                        seen.append(payload["message_id"])
                    state["seen_ids"] = seen[-MAX_SEEN:]
                else:
                    failed_outbox += 1
                    failed_outbox_ids.append(str(payload["message_id"]))
                    row = dict(row)
                    row["error"] = error
                    remaining_outbox.append(row)
            state["outbox"] = remaining_outbox[-MAX_OUTBOX:]

            sent_relay = 0
            failed_relay = 0
            dropped_relay = 0
            relay_state = _relay_state(state)
            remaining_relay: List[Dict[str, Any]] = []
            for row in state.get("relay_queue") or []:
                if wanted is not None and row.get("kind") != wanted:
                    remaining_relay.append(row)
                    continue
                if not relay_state.get(str(row.get("kind") or ""), True):
                    dropped_relay += 1
                    continue
                if int(row.get("hops") or 0) >= MAX_HOPS:
                    failed_relay += 1
                    continue
                payload, envelope = self._seal_payload(
                    pairing,
                    row["kind"],
                    row["fields"],
                    drill=bool(row.get("drill")),
                    message_id=row["message_id"],
                    hops=int(row.get("hops") or 0) + 1,
                    created_at=row.get("created_at") or self._now(),
                    origin_id=row.get("origin_id") or None,
                    origin_label=row.get("origin_label") or None,
                )
                error = self._try_send(envelope)
                if error is None:
                    sent_relay += 1
                else:
                    failed_relay += 1
                    copy = dict(row)
                    copy["error"] = error
                    remaining_relay.append(copy)
            state["relay_queue"] = remaining_relay[-MAX_RELAY_QUEUE:]
            self._save(state)
            if sent_outbox or sent_relay:
                self._log(
                    "action",
                    "Flushed telepathy store-and-forward queue",
                    f"Sent {sent_outbox} saved message(s) and relayed {sent_relay}.",
                    sent_outbox=sent_outbox,
                    sent_relay=sent_relay,
                )
            return {
                "ok": failed_outbox == 0,
                "sent_outbox": sent_outbox,
                "failed_outbox": failed_outbox,
                "sent_outbox_ids": sent_outbox_ids,
                "failed_outbox_ids": failed_outbox_ids,
                "sent_relay": sent_relay,
                "failed_relay": failed_relay,
                "dropped_relay": dropped_relay,
                "outbox_remaining": len(state["outbox"]),
                "relay_remaining": len(state["relay_queue"]),
                "coverage_note": COVERAGE_NOTE,
            }

    # -- receiving --------------------------------------------------------
    def _reject_raw(
        self,
        raw: Any,
        pairing: Mapping[str, Any],
        rejected: Dict[str, int],
    ) -> Optional[Dict[str, Any]]:
        """Check an envelope and return its payload, or count a rejection."""
        if not isinstance(raw, Mapping):
            rejected["bad_format"] += 1
            return None
        try:
            if len(_canonical(raw)) > MAX_ENVELOPE_BYTES:
                rejected["bad_format"] += 1
                return None
        except (TypeError, ValueError):
            rejected["bad_format"] += 1
            return None
        required = (
            "v",
            "convoy_id",
            "channel",
            "sender",
            "id",
            "ts",
            "kind",
            "nonce",
            "ct",
            "mac",
        )
        if any(field not in raw for field in required) or raw.get("v") != ENVELOPE_VERSION:
            rejected["bad_format"] += 1
            return None
        kind_raw = str(raw.get("kind") or "")
        if not kind_raw.startswith(ENVELOPE_PREFIX):
            rejected["ignored"] += 1
            return None
        convoy = pairing["convoy"]
        if raw.get("convoy_id") != convoy["id"] or raw.get("channel") != convoy["channel"]:
            rejected["wrong_convoy"] += 1
            return None
        try:
            nonce = bytes.fromhex(str(raw["nonce"]))
            cipher = bytes.fromhex(str(raw["ct"]))
        except ValueError:
            rejected["bad_format"] += 1
            return None
        if len(nonce) != NONCE_BYTES or len(cipher) > MAX_PAYLOAD_BYTES:
            rejected["bad_format"] += 1
            return None
        body = {field: value for field, value in raw.items() if field != "mac"}
        key = _key_bytes(convoy["key"])
        try:
            expected_mac = _mac(key, body)
        except (TypeError, ValueError):
            rejected["bad_format"] += 1
            return None
        if not hmac.compare_digest(expected_mac, str(raw.get("mac") or "")):
            rejected["bad_mac"] += 1
            return None
        try:
            plain = _xor(cipher, _keystream(key, nonce, len(cipher)))
            payload = json.loads(plain.decode("utf-8"))
        except (ValueError, UnicodeError):
            rejected["bad_payload"] += 1
            return None
        if not isinstance(payload, dict):
            rejected["bad_payload"] += 1
            return None
        kind = str(payload.get("kind") or "")
        if kind not in KINDS or kind_raw != ENVELOPE_PREFIX + kind:
            rejected["bad_payload"] += 1
            return None
        message_id = _clean(payload.get("message_id"), 64)
        origin_id = _clean(payload.get("origin_id"), 64)
        if not message_id or not origin_id:
            rejected["bad_payload"] += 1
            return None
        try:
            hops = int(payload.get("hops"))
        except (TypeError, ValueError):
            rejected["bad_payload"] += 1
            return None
        if hops < 0 or hops > MAX_HOPS:
            rejected["bad_payload"] += 1
            return None
        try:
            clean_fields = _clean_fields(kind, payload.get("fields"))
        except TelepathyError:
            rejected["bad_payload"] += 1
            return None
        return {
            "raw": dict(raw),
            "message_id": message_id,
            "kind": kind,
            "origin_id": origin_id,
            "origin_label": _clean(payload.get("origin_label"), MAX_LABEL),
            "created_at": _clean(payload.get("created_at"), 40) or _clean(raw.get("ts"), 40),
            "hops": hops,
            "drill": _as_bool(payload.get("drill")),
            "fields": clean_fields,
        }

    def receive(
        self, *, kind_limits: Optional[Mapping[str, int]] = None
    ) -> Dict[str, Any]:
        """Read radio envelopes, verify them, update peers/pins and relay new ones.

        ``kind_limits`` optionally caps the total stored packets for a kind
        (for example road reports).  When a requested kind or the whole packet
        list is already full, receive refuses before reading or changing
        anything.  A packet over a limit during one batch is counted in
        ``over_limit`` and is not stored, marked seen or relayed.  Stored
        packets are never trimmed or deleted to make room.
        """
        limits: Dict[str, int] = {}
        if isinstance(kind_limits, Mapping):
            for kind, value in kind_limits.items():
                if kind in KINDS:
                    try:
                        limits[kind] = max(0, int(value))
                    except (TypeError, ValueError):
                        continue
        accepted: List[Dict[str, Any]] = []
        over_limit = 0
        rejected = {
            "bad_format": 0,
            "ignored": 0,
            "wrong_convoy": 0,
            "bad_mac": 0,
            "bad_payload": 0,
            "own": 0,
        }
        duplicates = 0
        relayed = 0
        queued = 0
        with self._lock:
            pairing = self._pairing()
            state = self._load()
            stored_packets = list(state.get("packets") or [])
            packet_counts = {
                kind: sum(1 for row in stored_packets if row.get("kind") == kind)
                for kind in KINDS
            }
            if limits:
                full_kind = next(
                    (
                        kind
                        for kind, limit in limits.items()
                        if packet_counts.get(kind, 0) >= limit
                    ),
                    None,
                )
                if full_kind is not None:
                    raise TelepathyRefused(
                        "the packet list is full; no packets were deleted"
                    )
                if len(stored_packets) >= MAX_PACKETS:
                    raise TelepathyRefused(
                        "the packet list is full; no packets were deleted"
                    )
            try:
                envelopes = self.transport.receive()
            except Exception as exc:  # noqa: BLE001 - a radio failure is reported plainly
                return {
                    "ok": False,
                    "paired": True,
                    "accepted": [],
                    "rejected": rejected,
                    "duplicates": 0,
                    "relayed": 0,
                    "queued": 0,
                    "over_limit": 0,
                    "error": "Radio link unavailable. Nothing was received: "
                    + (_clean(str(exc), 160) or exc.__class__.__name__),
                    "coverage_note": COVERAGE_NOTE,
                    "last_heard_note": LAST_HEARD_NOTE,
                }
            seen = list(state.get("seen_ids") or [])
            seen_set = set(seen)
            total_packets = len(stored_packets)
            relay_state = _relay_state(state)
            changed = False
            now = self._now()
            now_seconds = self._now_seconds()
            members = pairing["convoy"].get("members") or {}
            for raw in envelopes:
                checked = self._reject_raw(raw, pairing, rejected)
                if checked is None:
                    continue
                message_id = checked["message_id"]
                raw_dict = checked["raw"]
                sender = _clean(raw_dict.get("sender"), 64)
                if sender == pairing["member_id"] or checked["origin_id"] == pairing["member_id"]:
                    rejected["own"] += 1
                    continue
                if message_id in seen_set:
                    duplicates += 1
                    continue
                limit = limits.get(checked["kind"])
                if total_packets >= MAX_PACKETS or (
                    limit is not None and packet_counts.get(checked["kind"], 0) >= limit
                ):
                    over_limit += 1
                    continue
                seen_set.add(message_id)
                seen.append(message_id)
                sender_label = ""
                known = members.get(sender) if isinstance(members, Mapping) else None
                if isinstance(known, Mapping):
                    sender_label = _clean(known.get("label"), MAX_LABEL)
                sender_label = (
                    sender_label
                    or _clean(raw_dict.get("sender_label"), MAX_LABEL)
                    or "Convoy member"
                )
                origin_label = checked["origin_label"] or sender_label
                packet: Dict[str, Any] = {
                    "message_id": message_id,
                    "kind": checked["kind"],
                    "origin_id": checked["origin_id"],
                    "origin_label": origin_label,
                    "sent_at": checked["created_at"],
                    "received_at": now,
                    "hops": checked["hops"],
                    "drill": checked["drill"],
                    "fields": dict(checked["fields"]),
                }
                peers = state["peers"]
                peer = peers.get(checked["origin_id"])
                if not isinstance(peer, dict):
                    peer = {"label": origin_label, "last_heard_at": "", "last_heard_seq": 0}
                peer["label"] = origin_label
                peer["last_heard_at"] = now
                try:
                    peer["last_heard_seq"] = int(peer.get("last_heard_seq") or 0) + 1
                except (TypeError, ValueError):
                    peer["last_heard_seq"] = 1
                fields = checked["fields"]
                if checked["kind"] == "position":
                    peer["position"] = {
                        "lat": fields["lat"],
                        "lon": fields["lon"],
                        "reported_at": checked["created_at"],
                        "label": fields.get("label", ""),
                    }
                elif checked["kind"] == "status":
                    peer["status"] = {
                        "state": fields.get("state", "ok"),
                        "text": fields.get("text", ""),
                        "at": checked["created_at"],
                    }
                elif checked["kind"] == "pin":
                    pin = {
                        "message_id": message_id,
                        "name": fields["name"],
                        "lat": fields["lat"],
                        "lon": fields["lon"],
                        "note": fields.get("note", ""),
                        "origin_id": checked["origin_id"],
                        "origin_label": origin_label,
                        "sent_at": checked["created_at"],
                        "last_heard_at": now,
                    }
                    pins = dict(state.get("pins") or {})
                    pins[message_id] = pin
                    if len(pins) > MAX_PINS:
                        ordered = sorted(
                            pins.values(),
                            key=lambda row: str(row.get("last_heard_at") or ""),
                            reverse=True,
                        )
                        pins = {
                            row["message_id"]: row
                            for row in ordered[:MAX_PINS]
                            if isinstance(row, dict)
                        }
                    state["pins"] = pins
                peers[checked["origin_id"]] = peer
                state["peers"] = dict(list(peers.items())[-MAX_PEERS:])

                # Never trim stored packets to make room.  The cap checks above
                # refuse new packets instead.
                state["packets"] = [packet] + list(state.get("packets") or [])
                total_packets += 1
                packet_counts[checked["kind"]] = packet_counts.get(checked["kind"], 0) + 1
                inbox = [packet] + list(state.get("inbox") or [])
                state["inbox"] = inbox[:MAX_INBOX]
                accepted.append(packet)
                changed = True

                # Store-and-forward: relay a new message that did not start here.
                # Road relaying stops when road sharing is off.
                if checked["hops"] < MAX_HOPS and relay_state.get(checked["kind"], True):
                    relay_payload, relay_envelope = self._seal_payload(
                        pairing,
                        checked["kind"],
                        fields,
                        drill=checked["drill"],
                        message_id=message_id,
                        hops=checked["hops"] + 1,
                        created_at=checked["created_at"],
                        origin_id=checked["origin_id"],
                        origin_label=origin_label,
                    )
                    error = self._try_send(relay_envelope)
                    if error is None:
                        relayed += 1
                    else:
                        relay_queue = list(state.get("relay_queue") or [])
                        if not any(
                            row.get("message_id") == message_id
                            and int(row.get("hops") or 0) == checked["hops"] + 1
                            for row in relay_queue
                        ):
                            relay_queue.append(
                                {
                                    "message_id": message_id,
                                    "kind": checked["kind"],
                                    "fields": dict(fields),
                                    "drill": checked["drill"],
                                    "created_at": checked["created_at"],
                                    "origin_id": checked["origin_id"],
                                    "origin_label": origin_label,
                                    "hops": checked["hops"],
                                    "error": error,
                                }
                            )
                            queued += 1
                        state["relay_queue"] = relay_queue[-MAX_RELAY_QUEUE:]
                        changed = True
            if changed:
                state["seen_ids"] = seen[-MAX_SEEN:]
                self._save(state)
                if accepted:
                    self._log(
                        "notice",
                        f"Received {len(accepted)} telepathy message(s)",
                        f"{relayed} relayed, {queued} queued for relay.",
                        accepted=len(accepted),
                        duplicates=duplicates,
                        relayed=relayed,
                    )
        return {
            "ok": True,
            "paired": True,
            "accepted": accepted,
            "rejected": rejected,
            "duplicates": duplicates,
            "relayed": relayed,
            "queued": queued,
            "over_limit": over_limit,
            "coverage_note": COVERAGE_NOTE,
            "last_heard_note": LAST_HEARD_NOTE,
        }

    # -- views ------------------------------------------------------------
    def peers(self) -> List[Dict[str, Any]]:
        with self._lock:
            pairing = self._paired_status()
            state = self._load()
        now = self._now_seconds()
        rows: List[Dict[str, Any]] = []
        self_id = pairing["member_id"] if pairing else ""
        for ident, peer in state["peers"].items():
            if ident == self_id:
                continue
            timing = _freshness(peer.get("last_heard_at"), now)
            position = peer.get("position")
            status = peer.get("status")
            row: Dict[str, Any] = {
                "id": ident,
                "label": peer.get("label") or "Convoy member",
                **timing,
                "position": dict(position) if isinstance(position, Mapping) else None,
                "status": dict(status) if isinstance(status, Mapping) else None,
            }
            if row["position"] is not None:
                row["position"]["note"] = POSITION_NOTE
            rows.append(row)
        rows.sort(key=lambda row: (str(row.get("label") or "").casefold(), str(row.get("id"))))
        return rows

    def pins(self) -> List[Dict[str, Any]]:
        with self._lock:
            state = self._load()
        now = self._now_seconds()
        rows: List[Dict[str, Any]] = []
        for pin in state["pins"].values():
            timing = _freshness(pin.get("last_heard_at"), now)
            rows.append(
                {
                    "id": pin.get("message_id", ""),
                    "name": pin.get("name", ""),
                    "lat": pin.get("lat"),
                    "lon": pin.get("lon"),
                    "note": pin.get("note", ""),
                    "origin_id": pin.get("origin_id", ""),
                    "origin_label": pin.get("origin_label", ""),
                    "sent_at": pin.get("sent_at", ""),
                    **timing,
                    "verified_by_offgrid": False,
                    "pin_note": PIN_NOTE,
                }
            )
        rows.sort(key=lambda row: str(row.get("sent_at") or ""), reverse=True)
        return rows

    def packets(self, *, kind: Optional[str] = None, include_drill: bool = True) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._load().get("packets") or []
        out: List[Dict[str, Any]] = []
        for row in rows:
            if kind is not None and row.get("kind") != kind:
                continue
            if not include_drill and row.get("drill"):
                continue
            out.append(dict(row))
        return out

    def inbox(self, limit: int = 50) -> List[Dict[str, Any]]:
        try:
            count = max(1, min(MAX_INBOX, int(limit)))
        except (TypeError, ValueError):
            count = 50
        with self._lock:
            rows = self._load().get("inbox") or []
        return [dict(row) for row in rows[:count]]

    def outbox(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._load().get("outbox") or []
        return [dict(row) for row in rows]

    def sources(self) -> List[Dict[str, str]]:
        return []

    def status(self) -> Dict[str, Any]:
        with self._lock:
            pairing = self._paired_status()
            state = self._load()
        shares = {kind: bool(state["shares"].get(kind, False)) for kind in KINDS}
        relay = _relay_state(state)
        if pairing is None:
            return {
                "paired": False,
                "message": (
                    "This rig is not paired. Create or join a convoy first: "
                    "offgrid convoy create NAME"
                ),
                "shares": shares,
                "relay": relay,
                "peers": [],
                "pins": [],
                "outbox_count": len(state.get("outbox") or []),
                "packets": [],
                "inbox": [],
                "coverage_note": COVERAGE_NOTE,
                "last_heard_note": LAST_HEARD_NOTE,
                "sources": [],
                "sources_note": SOURCES_NOTE,
            }
        convoy = pairing["convoy"]
        return {
            "paired": True,
            "rig": {"id": pairing["member_id"], "label": pairing["label"]},
            "convoy": {
                "id": _clean(convoy.get("id"), 64),
                "name": _clean(convoy.get("name"), MAX_STATE_TEXT),
                "channel": _clean(convoy.get("channel"), MAX_STATE_TEXT),
            },
            "shares": shares,
            "relay": relay,
            "peers": self.peers(),
            "pins": self.pins(),
            "outbox_count": len(state.get("outbox") or []),
            "outbox": self.outbox(),
            "packets": self.packets()[:20],
            "inbox": self.inbox(20),
            "coverage_note": COVERAGE_NOTE,
            "last_heard_note": LAST_HEARD_NOTE,
            "sources": [],
            "sources_note": SOURCES_NOTE,
        }

    @staticmethod
    def format_status(data: Mapping[str, Any]) -> str:
        lines: List[str] = []
        if not data.get("paired"):
            lines.append(str(data.get("message") or "This rig is not paired."))
            lines.append(COVERAGE_NOTE)
            return "\n".join(lines)
        convoy = data.get("convoy") or {}
        rig = data.get("rig") or {}
        lines.append(f"Convoy: {convoy.get('name', '')} [{convoy.get('id', '')}]")
        lines.append(f"This rig: {rig.get('label', '')} [{rig.get('id', '')}]")
        shares = data.get("shares") or {}
        lines.append(
            "Sharing: "
            + ", ".join(f"{kind}={'on' if shares.get(kind) else 'off'}" for kind in KINDS)
        )
        relay = data.get("relay") or {}
        road_relay = "on" if relay.get("road") else "off"
        if not shares.get("road"):
            road_relay += " while road sharing is off"
        lines.append(f"Relaying peer road reports: {road_relay}")
        lines.append(f"Peers: {len(data.get('peers') or [])}")
        for peer in data.get("peers") or []:
            lines.append(
                f"  - {peer.get('label', 'Convoy member')}: last heard "
                f"{peer.get('last_heard_display', 'unknown')} "
                f"[{peer.get('freshness', 'unknown')}]"
            )
            position = peer.get("position")
            if isinstance(position, Mapping):
                lines.append(
                    f"      last reported position {position.get('lat')}, "
                    f"{position.get('lon')} ({POSITION_NOTE})"
                )
            status = peer.get("status")
            if isinstance(status, Mapping):
                lines.append(
                    f"      status {status.get('state', 'ok')}: {status.get('text', '')}"
                )
        lines.append(f"Pins: {len(data.get('pins') or [])}")
        for pin in data.get("pins") or []:
            lines.append(
                f"  - {pin.get('name', '')} {pin.get('lat')}, {pin.get('lon')} "
                f"by {pin.get('origin_label', '')} ({pin.get('last_heard_display', 'unknown')})"
            )
            lines.append(f"      {PIN_NOTE}")
        lines.append(f"Messages waiting to send: {data.get('outbox_count', 0)}")
        lines.append(COVERAGE_NOTE)
        lines.append(LAST_HEARD_NOTE)
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "share",
            "position",
            "send-status",
            "send-pin",
            "send-town",
            "receive",
            "peers",
            "pins",
            "flush",
            "inbox",
            "outbox",
            "status",
            "sources",
        ],
        help="mesh action (default: status)",
    )
    parser.add_argument("value", nargs="?", default="", help="status text, pin name or town event")
    parser.add_argument("--kind", default="", help="share kind: position, status, pin, town or road")
    parser.add_argument("--on", dest="on", action="store_true", help="turn sharing on")
    parser.add_argument("--off", dest="off", action="store_true", help="turn sharing off")
    parser.add_argument("--consent", action="store_true", help="confirm you agree to share this kind")
    parser.add_argument("--lat", type=float, default=None, help="latitude")
    parser.add_argument("--lon", type=float, default=None, help="longitude")
    parser.add_argument("--label", default="", help="short position label")
    parser.add_argument("--state", default="ok", help="short status state, for example ok or need-help")
    parser.add_argument("--text", default="", help="status or town text")
    parser.add_argument("--name", default="", help="pin name")
    parser.add_argument("--note", default="", help="pin note")
    parser.add_argument("--event", default="", help="town event name")
    parser.add_argument("--need", default="", help="town need text")
    parser.add_argument("--offer", default="", help="town offer text")
    parser.add_argument("--drill", action="store_true", help="mark a town message as a drill")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")
    parser.add_argument(
        "--radio",
        default="",
        help="shared local radio file path for multi-rig testing or a local bridge",
    )


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def _print_peers(rows: List[Dict[str, Any]]) -> None:
    if not rows:
        print("No peers heard yet.")
        print(LAST_HEARD_NOTE)
        return
    for peer in rows:
        print(
            f"- {peer.get('label', 'Convoy member')} [{peer.get('id', '')}]: "
            f"last heard {peer.get('last_heard_display', 'unknown')} "
            f"({peer.get('freshness', 'unknown')})"
        )
        position = peer.get("position")
        if isinstance(position, Mapping):
            print(
                f"    last reported position {position.get('lat')}, {position.get('lon')} "
                f"({POSITION_NOTE})"
            )
        status = peer.get("status")
        if isinstance(status, Mapping):
            print(f"    status {status.get('state', 'ok')}: {status.get('text', '')}")
    print(LAST_HEARD_NOTE)


def _print_pins(rows: List[Dict[str, Any]]) -> None:
    if not rows:
        print("No pins have been shared yet.")
        return
    for pin in rows:
        print(
            f"- {pin.get('name', '')} at {pin.get('lat')}, {pin.get('lon')} "
            f"from {pin.get('origin_label', 'Convoy member')}"
        )
        if pin.get("note"):
            print(f"    note: {pin['note']}")
        print(
            f"    last heard {pin.get('last_heard_display', 'unknown')}; {PIN_NOTE}"
        )


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    radio_path = Path(args.radio).expanduser() if str(getattr(args, "radio", "") or "").strip() else None
    telepathy = Telepathy(workspace, radio_path=radio_path)
    try:
        if action == "sources":
            rows = telepathy.sources()
            if as_json:
                _print_json({"sources": rows, "note": SOURCES_NOTE})
            else:
                print(SOURCES_NOTE)
            return 0
        if action == "share":
            kind = str(getattr(args, "kind", "") or "").strip().lower() or value.lower()
            if not kind:
                print("Choose a kind: --kind position|status|pin|town|road")
                return 2
            if bool(getattr(args, "on", False)) == bool(getattr(args, "off", False)):
                print("Choose --on or --off.")
                return 2
            result = telepathy.share(kind, bool(args.on), consent=bool(args.consent))
            if as_json:
                _print_json(result)
            else:
                line = f"Sharing {result['kind']} is now " + (
                    "on." if result["enabled"] else "off."
                )
                if result["kind"] == "road":
                    line += " Relaying peer road reports is " + (
                        "on." if result.get("relaying") else "off."
                    )
                print(line)
            return 0
        if action == "position":
            if args.lat is None or args.lon is None:
                print("Add --lat and --lon.")
                return 2
            result = telepathy.send_position(args.lat, args.lon, label=args.label)
            if as_json:
                _print_json(result)
            else:
                print(result.get("message") or "Position sent over the mesh.")
                print(result.get("coverage_note") or COVERAGE_NOTE)
            return 0 if result.get("sent") else 1
        if action == "send-status":
            text = str(getattr(args, "text", "") or value)
            result = telepathy.send_status(text, state=args.state)
            if as_json:
                _print_json(result)
            else:
                print(result.get("message") or "Status sent over the mesh.")
                print(result.get("coverage_note") or COVERAGE_NOTE)
            return 0 if result.get("sent") else 1
        if action == "send-pin":
            name = str(getattr(args, "name", "") or value)
            if args.lat is None or args.lon is None:
                print("Add --lat and --lon.")
                return 2
            result = telepathy.send_pin(name, args.lat, args.lon, note=args.note)
            if as_json:
                _print_json(result)
            else:
                print(result.get("message") or "Pin sent over the mesh.")
                print(result.get("coverage_note") or COVERAGE_NOTE)
            return 0 if result.get("sent") else 1
        if action == "send-town":
            event = str(getattr(args, "event", "") or value)
            result = telepathy.send_town(
                event,
                text=args.text,
                need=args.need,
                offer=args.offer,
                drill=bool(getattr(args, "drill", False)),
            )
            if as_json:
                _print_json(result)
            else:
                print(result.get("message") or "Town message sent over the mesh.")
                print(result.get("coverage_note") or COVERAGE_NOTE)
            return 0 if result.get("sent") else 1
        if action == "receive":
            result = telepathy.receive()
            if as_json:
                _print_json(result)
            else:
                print(
                    f"Received {len(result.get('accepted') or [])} new message(s); "
                    f"{result.get('duplicates', 0)} duplicate(s), "
                    f"{result.get('relayed', 0)} relayed, {result.get('queued', 0)} queued."
                )
                if not result.get("ok"):
                    print(result.get("error") or "Radio link unavailable.")
                print(COVERAGE_NOTE)
            return 0 if result.get("ok") else 1
        if action == "peers":
            rows = telepathy.peers()
            if as_json:
                _print_json({"peers": rows, "last_heard_note": LAST_HEARD_NOTE})
            else:
                _print_peers(rows)
            return 0
        if action == "pins":
            rows = telepathy.pins()
            if as_json:
                _print_json({"pins": rows, "pin_note": PIN_NOTE})
            else:
                _print_pins(rows)
            return 0
        if action == "flush":
            result = telepathy.flush()
            if as_json:
                _print_json(result)
            else:
                print(
                    f"Sent {result['sent_outbox']} saved message(s) and relayed "
                    f"{result['sent_relay']}; {result['outbox_remaining']} still waiting."
                )
            return 0 if result.get("ok") else 1
        if action == "inbox":
            rows = telepathy.inbox()
            if as_json:
                _print_json({"inbox": rows, "last_heard_note": LAST_HEARD_NOTE})
            else:
                if not rows:
                    print("No mesh messages received yet.")
                for row in rows:
                    print(
                        f"- {row.get('received_at', '')} {row.get('origin_label', 'Convoy member')} "
                        f"{row.get('kind', '')}: {row.get('fields', {})}"
                    )
            return 0
        if action == "outbox":
            rows = telepathy.outbox()
            if as_json:
                _print_json({"outbox": rows, "coverage_note": COVERAGE_NOTE})
            else:
                if not rows:
                    print("Nothing is waiting to send.")
                for row in rows:
                    print(
                        f"- {row.get('created_at', '')} {row.get('kind', '')} "
                        f"waiting: {row.get('error', '')}"
                    )
            return 0
        data = telepathy.status()
        if as_json:
            _print_json(data)
        else:
            print(Telepathy.format_status(data))
        return 0
    except TelepathyRefused as exc:
        if as_json:
            _print_json({"ok": False, "error": str(exc)})
        else:
            print(f"Telepathy refused: {exc}")
        return 1
    except (TelepathyError, OSError) as exc:
        if as_json:
            _print_json({"ok": False, "error": str(exc)})
        else:
            print(f"Telepathy could not finish: {exc}")
        return 2


if __name__ == "__main__":  # pragma: no cover
    _parser = argparse.ArgumentParser(prog="offgrid telepathy")
    add_arguments(_parser)
    raise SystemExit(handle_cli(_parser.parse_args()))
