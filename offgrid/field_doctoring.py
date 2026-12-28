"""OffGrid-to-OffGrid Doctoring: consented, read-only hub help over the mesh.

Two paired OffGrid rigs on the same convoy radio can use this tool when one
owner asks a neighbor for help with their hub.  It is only for the OffGrid hub
software and local state.  It is not medical care or a diagnosis of people.

How the help flows
------------------
1. The requester writes a short need and the read-only summary checks they are
   willing to share, with explicit consent, and sends a request.
2. The helper sees the request after ``receive`` and must approve that one
   request with explicit consent.
3. The requester receives the approval and runs ``diagnose``.  OffGrid runs
   the built-in read-only summary checks on the requester's own hub and sends
   only that summary to the helper.  Nothing is shared before approval.
4. The helper reads the summary and may send plain advice with ``advise``.
   Advice is text.  OffGrid never accepts commands, runs shell commands, edits
   files, resets settings, installs software or changes either hub.
5. Either side can revoke consent.  A revoked request, summary and advice are
   hidden from views and not deleted.

The doctoring protocol uses the existing convoy pairing, channel key and
``LocalRadioTransport`` radio file, but a separate envelope kind prefix, a
separate derived key and a separate MAC domain.  Convoy Telepathy ignores
``doc-`` envelopes and doctoring ignores Telepathy, alert and location
envelopes.

No network, account, telemetry, cloud service, remote command or auto-fix is
used.  Coverage depends on radios in range and delivery is not guaranteed.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import secrets
import shutil
import threading
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import __version__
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
    _canonical,
    _clean,
    _key_bytes,
    _keystream,
    _radio_path,
    _xor,
)
from .field_p5common import (
    clean,
    fail,
    load_state,
    log_event,
    print_json,
    safety_block,
    safety_lines,
    save_state,
    stamp,
)
from .field_sources import source_records
from .path_safety import is_link_like

STATE_FILENAME = "doctoring.json"
SCHEMA_VERSION = 1
ENVELOPE_PREFIX = "doc-"
MESSAGE_KINDS = ("request", "approve", "summary", "advice", "revoke")
ALLOWED_CHECKS: Tuple[str, ...] = ("app", "storage", "field_state", "action_log", "radio_pairing")
MAX_REQUESTS = 100
MAX_OUTBOX = 50
MAX_SEEN = 500
MAX_NEED = 400
MAX_REQUEST_ID = 40
MAX_LABEL = 80
MAX_SUMMARY = 900
MAX_ADVICE = 800
MAX_READ_BYTES = 2 * 1024 * 1024

SOURCE_IDS: Tuple[str, ...] = (
    "cisa-home-network",
    "cisa-report-incident",
    "ready-plan",
    "ready-power-outages",
    "cdc-co",
)

LIMITS = (
    "Doctoring is for the OffGrid hub only. It is not medical care, a water "
    "test, an electrical inspection or a safety sign-off. A request needs the "
    "requester's explicit consent and the helper's approval for that one "
    "request. The requester runs built-in read-only summary checks on their "
    "own hub after approval and shares only that summary; the helper reads it "
    "and may send plain text advice. No remote access, remote commands, shell "
    "commands, file edits, resets, installs or auto-fixes are accepted or run. "
    "Advice is one neighbor's opinion, not a guarantee. Revoked requests, "
    "summaries and advice are hidden, not deleted. Radio coverage and delivery "
    "are not guaranteed; data stays local and unencrypted at rest."
)

PRIVACY_NOTE = (
    "Requests, helper labels, summaries, advice and history stay on this "
    "machine. Radio envelopes use the existing convoy channel key with a "
    "separate doctoring key derivation. Summaries hold counts and status only, "
    "not file contents, keys, passwords or contacts. No account, cloud service, "
    "telemetry or automatic upload is used."
)

SAFETY = safety_block(
    "remote_hub_help_and_consent",
    why=(
        "A wrong remote hint can make a hub problem worse, expose private "
        "information or delay real emergency help. Doctoring has no medical "
        "role and cannot check a person, water, wiring, a generator or a "
        "battery. Radio messages can wait, arrive late or never arrive. A "
        "helper is a neighbor, not a licensed technician or emergency service."
    ),
    recognize=(
        "A request with no stated need or consent; a helper who asks for keys, "
        "passwords, contacts, location or file contents; a message that asks "
        "OffGrid to run commands, install software, reset settings or edit "
        "files; an unknown helper or a changed request id; a request for a "
        "summary before the helper approved; smoke, sparks, a burning smell, a "
        "swollen or hot battery, a shock, gas fumes, chest pain, trouble "
        "breathing, severe bleeding or a person who is confused or unresponsive."
    ),
    safe_procedure=(
        "Write a short, plain need and choose the fewest read-only checks you "
        "need. Confirm the helper is the right person by a separate trusted "
        "path when possible. The helper reads the request and approves that one "
        "request. The requester then runs only the built-in read-only summary "
        "checks on their own hub and shares the summary. The helper reads it "
        "and sends plain advice. Share no keys, passwords, contacts or file "
        "contents. The hub owner decides and makes any change by hand. Revoke "
        "consent when help is done. For power, battery or wiring hazards, use "
        "the power emergency card, keep people away and get qualified help."
    ),
    stop_and_get_help=(
        "Stop doctoring for fire, smoke, sparks, gas fumes, a swollen or "
        "smoking battery, a shock or any injury. Call local emergency services "
        "and follow dispatcher instructions. For chest pain, trouble breathing, "
        "severe bleeding, confusion, fainting or a medical emergency, call local "
        "emergency services now; do not use this tool for medical advice."
    ),
    source_ids=SOURCE_IDS,
)


class DoctoringError(ValueError):
    """A plain-language doctoring input problem."""


class DoctoringRefused(DoctoringError):
    """A safe refusal: not paired, no consent, not approved, or revoked."""


def _clean_checks(value: Any) -> List[str]:
    if value is None:
        return list(ALLOWED_CHECKS)
    if isinstance(value, str):
        parts = [part.strip().lower() for part in value.split(",") if part.strip()]
    elif isinstance(value, (list, tuple)):
        parts = [str(part).strip().lower() for part in value if str(part).strip()]
    else:
        raise DoctoringError("checks must be a comma-separated list")
    if not parts:
        return list(ALLOWED_CHECKS)
    chosen: List[str] = []
    for part in parts:
        if part not in ALLOWED_CHECKS:
            raise DoctoringError(
                "unknown check; choose from: " + ", ".join(ALLOWED_CHECKS)
            )
        if part not in chosen:
            chosen.append(part)
    return chosen


def _request_id(value: Any) -> str:
    text = clean(value, MAX_REQUEST_ID)
    if not text or any(ch not in "0123456789abcdef" for ch in text):
        raise DoctoringError("request id is missing or malformed")
    return text


def _member_id(value: Any) -> str:
    text = clean(value, 64)
    if text and any(ch not in "0123456789abcdef" for ch in text):
        raise DoctoringError("helper rig id must be lowercase hex or empty")
    return text


def _doc_key(convoy: Mapping[str, Any]) -> bytes:
    base = _key_bytes(convoy.get("key"))
    return hmac.new(base, b"offgrid-doc-key-v1", hashlib.sha256).digest()


def _doc_mac(key: bytes, body: Mapping[str, Any]) -> str:
    return hmac.new(key, b"offgrid-doc-v1:" + _canonical(body), hashlib.sha256).hexdigest()


def _seal_doc(
    pairing: Mapping[str, Any],
    kind: str,
    payload: Mapping[str, Any],
    *,
    now: str,
) -> Dict[str, Any]:
    if kind not in MESSAGE_KINDS:
        raise DoctoringError("unknown doctoring message kind")
    convoy = pairing["convoy"]
    key = _doc_key(convoy)
    plain = _canonical(payload)
    if len(plain) > MAX_PAYLOAD_BYTES:
        raise DoctoringError("that doctoring message is too long for a radio packet")
    nonce = secrets.token_bytes(NONCE_BYTES)
    cipher = _xor(plain, _keystream(key, nonce, len(plain)))
    body: Dict[str, Any] = {
        "v": ENVELOPE_VERSION,
        "convoy_id": convoy["id"],
        "channel": convoy["channel"],
        "sender": pairing["member_id"],
        "sender_label": _clean(pairing["label"], MAX_STATE_TEXT),
        "id": secrets.token_hex(MESSAGE_ID_BYTES),
        "ts": now,
        "kind": ENVELOPE_PREFIX + kind,
        "nonce": nonce.hex(),
        "ct": cipher.hex(),
    }
    body["mac"] = _doc_mac(key, body)
    return body


class HubDoctoring:
    def __init__(self, root: Any, *, radio_path: Any = None, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock
        resolved = Path(radio_path).expanduser() if radio_path else _radio_path(self.root)
        self.radio_path = resolved
        self.transport = LocalRadioTransport(resolved)
        self._lock = threading.RLock()

    def _now(self) -> str:
        return stamp(self.clock)

    def _convoy(self) -> Convoy:
        return Convoy(self.root, transport=self.transport, radio_path=self.radio_path, clock=self.clock)

    def _pairing(self) -> Dict[str, Any]:
        data = self._convoy().radio_pairing()
        convoy = data.get("convoy")
        member_id = clean(data.get("member_id"), 64)
        if not isinstance(convoy, dict) or not member_id:
            raise DoctoringRefused(
                "This rig is not paired. Create or join a convoy first: "
                "offgrid convoy create NAME"
            )
        try:
            _key_bytes(convoy.get("key"))
        except ConvoyError as exc:
            raise DoctoringRefused(str(exc)) from None
        return {
            "convoy": convoy,
            "member_id": member_id,
            "label": clean(data.get("label"), MAX_LABEL) or "This rig",
        }

    def rig_id(self) -> str:
        """Return this rig's mesh member id, or an empty string if not paired."""
        try:
            return str(self._pairing()["member_id"])
        except DoctoringRefused:
            return ""

    def _default(self) -> Dict[str, Any]:
        return {
            "version": SCHEMA_VERSION,
            "seen_ids": [],
            "outbox": [],
            "outgoing": [],
            "incoming": [],
        }

    def _load(self) -> Dict[str, Any]:
        state = load_state(self.root, STATE_FILENAME, {})
        if state.get("version") != SCHEMA_VERSION:
            return self._default()
        out = self._default()
        for key in ("seen_ids", "outbox", "outgoing", "incoming"):
            rows = state.get(key)
            if isinstance(rows, list):
                out[key] = rows
        return out

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=DoctoringError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "doctoring", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    # -- transport ---------------------------------------------------------
    def _send_envelope(self, envelope: Mapping[str, Any]) -> Optional[str]:
        try:
            self.transport.send(envelope)
        except Exception as exc:  # noqa: BLE001 - a radio failure must not lose a request
            return clean(str(exc), 160) or exc.__class__.__name__
        return None

    def _send_or_queue(self, state: Dict[str, Any], kind: str, payload: Mapping[str, Any]) -> Dict[str, Any]:
        pairing = self._pairing()
        envelope = _seal_doc(pairing, kind, payload, now=self._now())
        error = self._send_envelope(envelope)
        if error is None:
            seen = list(state.get("seen_ids") or [])
            if envelope["id"] not in seen:
                seen.append(envelope["id"])
            state["seen_ids"] = seen[-MAX_SEEN:]
            return {"sent": True, "queued": False, "message_id": envelope["id"], "error": ""}
        outbox = list(state.get("outbox") or [])
        if len(outbox) >= MAX_OUTBOX:
            raise DoctoringRefused(
                "the doctoring outbox is full; nothing was sent or queued and no message was deleted"
            )
        outbox.append(
            {
                "kind": kind,
                "payload": dict(payload),
                "created_at": self._now(),
                "error": error,
            }
        )
        state["outbox"] = outbox
        return {"sent": False, "queued": True, "message_id": "", "error": error}

    # -- per-side lookups --------------------------------------------------
    def _find_outgoing(self, state: Mapping[str, Any], request_id: Any) -> Optional[Dict[str, Any]]:
        ident = clean(request_id, MAX_REQUEST_ID)
        for row in state["outgoing"]:
            if isinstance(row, dict) and row.get("id") == ident:
                return row
        return None

    def _find_incoming(self, state: Mapping[str, Any], request_id: Any) -> Optional[Dict[str, Any]]:
        ident = clean(request_id, MAX_REQUEST_ID)
        for row in state["incoming"]:
            if isinstance(row, dict) and row.get("id") == ident:
                return row
        return None

    @staticmethod
    def _outgoing_view(row: Mapping[str, Any]) -> Dict[str, Any]:
        if row.get("status") == "revoked":
            return {
                "id": row.get("id"),
                "helper_id": row.get("helper_id", ""),
                "status": "revoked",
                "revoked_at": row.get("revoked_at", ""),
                "content_hidden": True,
            }
        item = dict(row)
        item["content_hidden"] = False
        item["summary"] = dict(row["summary"]) if isinstance(row.get("summary"), Mapping) else None
        item["advice"] = dict(row["advice"]) if isinstance(row.get("advice"), Mapping) else None
        return item

    @staticmethod
    def _incoming_view(row: Mapping[str, Any]) -> Dict[str, Any]:
        if row.get("status") == "revoked":
            return {
                "id": row.get("id"),
                "from_id": row.get("from_id", ""),
                "status": "revoked",
                "revoked_at": row.get("revoked_at", ""),
                "content_hidden": True,
            }
        item = dict(row)
        item["content_hidden"] = False
        item["summary"] = dict(row["summary"]) if isinstance(row.get("summary"), Mapping) else None
        item["advice"] = dict(row["advice"]) if isinstance(row.get("advice"), Mapping) else None
        return item

    # -- requester actions -------------------------------------------------
    def request(
        self,
        need: Any,
        *,
        helper_id: Any = "",
        checks: Any = None,
        consent: bool = False,
    ) -> Dict[str, Any]:
        if consent is not True:
            raise DoctoringRefused(
                "Sending a doctoring request needs explicit consent. Add --consent. "
                "Do not include keys, passwords, contacts or file contents."
            )
        clean_need = clean(need, MAX_NEED)
        if not clean_need:
            raise DoctoringError("say what you need help with in a short sentence")
        target = _member_id(helper_id)
        chosen = _clean_checks(checks)
        with self._lock:
            pairing = self._pairing()
            if target == pairing["member_id"]:
                raise DoctoringRefused("choose a different rig as the helper; this is your own rig id")
            state = self._load()
            if len(state["outgoing"]) >= MAX_REQUESTS:
                raise DoctoringRefused("request list is full; no requests were deleted")
            known_request_ids = {str(row.get("id")) for row in state["outgoing"]}
            known_request_ids.update(str(row.get("id")) for row in state["incoming"])
            request_id = secrets.token_hex(6)
            if request_id in known_request_ids:
                request_id = secrets.token_hex(8)
            payload = {
                "kind": "request",
                "request_id": request_id,
                "to_id": target,
                "need": clean_need,
                "checks": chosen,
            }
            delivered = self._send_or_queue(state, "request", payload)
            row = {
                "id": request_id,
                "helper_id": target,
                "helper_label": "",
                "need": clean_need,
                "checks": chosen,
                "consent": True,
                "consent_at": self._now(),
                "created_at": self._now(),
                "status": "pending",
                "approved_at": "",
                "summary_shared_at": "",
                "advised_at": "",
                "revoked_at": "",
                "summary": None,
                "advice": None,
                "delivery": "sent" if delivered["sent"] else "queued",
            }
            state["outgoing"].append(row)
            self._save(state)
            self._log(
                "decision",
                "Doctoring request sent with consent" if delivered["sent"] else "Doctoring request queued with consent",
                clean_need,
                request_id=request_id,
            )
        return {
            "ok": True,
            "request": self._outgoing_view(row),
            "sent": delivered["sent"],
            "queued": delivered["queued"],
            "message": (
                "Request sent. The helper must approve that one request before this hub shares a read-only summary."
                if delivered["sent"]
                else "Radio link unavailable. The request is saved in the outbox; run flush later. "
                "The helper must still approve it."
            ),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    def _read_json_counts(self) -> Dict[str, Any]:
        field_dir = self.root / ".offgrid" / "field"
        result: Dict[str, Any] = {
            "directory_present": field_dir.is_dir(),
            "json_files": 0,
            "valid_json": 0,
            "invalid_json": 0,
            "action_log_present": False,
            "action_log_bytes": 0,
            "action_log_valid": False,
            "action_log_entries": 0,
            "telepathy_present": False,
            "telepathy_peers": 0,
        }
        if field_dir.is_dir() and not is_link_like(field_dir):
            try:
                files = sorted(field_dir.glob("*.json"))[:500]
            except OSError:
                files = []
            for path in files:
                if is_link_like(path) or not path.is_file():
                    continue
                result["json_files"] += 1
                try:
                    if path.stat().st_size > MAX_READ_BYTES:
                        result["invalid_json"] += 1
                        continue
                    data = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError, UnicodeError):
                    result["invalid_json"] += 1
                    continue
                if isinstance(data, (dict, list)):
                    result["valid_json"] += 1
                else:
                    result["invalid_json"] += 1
                if path.name == "actions.json":
                    result["action_log_present"] = True
                    result["action_log_valid"] = isinstance(data, (dict, list))
                    result["action_log_bytes"] = min(path.stat().st_size, MAX_READ_BYTES)
                    if isinstance(data, dict):
                        entries = data.get("entries")
                        if entries is None:
                            entries = data.get("actions")
                        result["action_log_entries"] = len(entries) if isinstance(entries, list) else 0
                    elif isinstance(data, list):
                        result["action_log_entries"] = len(data)
                if path.name == "telepathy.json" and isinstance(data, dict):
                    result["telepathy_present"] = True
                    peers = data.get("peers")
                    result["telepathy_peers"] = len(peers) if isinstance(peers, dict) else 0
        return result

    def _run_readonly_checks(self, check_ids: Sequence[str]) -> Dict[str, Any]:
        chosen = list(check_ids)
        checks: Dict[str, Any] = {}
        if "app" in chosen:
            checks["app"] = {
                "app_version": str(__version__),
                "offline_default": True,
                "summary_only": True,
            }
        if "storage" in chosen:
            try:
                usage = shutil.disk_usage(str(self.root))
                free_gb = round(usage.free / (1024 ** 3), 2)
                total_gb = round(usage.total / (1024 ** 3), 2)
            except OSError:
                free_gb = None
                total_gb = None
            checks["storage"] = {
                "free_gb": free_gb,
                "total_gb": total_gb,
                "workspace_writable": os.access(str(self.root), os.W_OK),
                "summary_only": True,
            }
        counts: Optional[Dict[str, Any]] = None
        if any(name in chosen for name in ("field_state", "action_log", "radio_pairing")):
            counts = self._read_json_counts()
        if "field_state" in chosen and counts is not None:
            checks["field_state"] = {
                "json_files": counts["json_files"],
                "valid_json": counts["valid_json"],
                "invalid_json": counts["invalid_json"],
                "summary_only": True,
            }
        if "action_log" in chosen and counts is not None:
            checks["action_log"] = {
                "present": counts["action_log_present"],
                "bytes": counts["action_log_bytes"],
                "valid_json": counts["action_log_valid"],
                "entries": counts["action_log_entries"],
                "summary_only": True,
            }
        if "radio_pairing" in chosen and counts is not None:
            try:
                pairing = self._pairing()
                paired = True
                own_id = pairing["member_id"]
            except DoctoringRefused:
                paired = False
                own_id = ""
            checks["radio_pairing"] = {
                "paired": paired,
                "rig_id_suffix": own_id[-4:] if own_id else "",
                "telepathy_state_present": counts["telepathy_present"],
                "telepathy_peer_count": counts["telepathy_peers"],
                "radio_file_present": self.radio_path.is_file(),
                "summary_only": True,
            }
        pieces: List[str] = []
        if "app" in checks:
            pieces.append("app " + str(checks["app"]["app_version"]))
        if "storage" in checks:
            pieces.append(
                "workspace writable " + ("yes" if checks["storage"]["workspace_writable"] else "no")
            )
        if "field_state" in checks:
            pieces.append(
                f"field state {checks['field_state']['valid_json']} valid JSON file(s), "
                f"{checks['field_state']['invalid_json']} invalid"
            )
        if "action_log" in checks:
            pieces.append(
                "action log " + ("present" if checks["action_log"]["present"] else "not present")
            )
        if "radio_pairing" in checks:
            pieces.append("radio " + ("paired" if checks["radio_pairing"]["paired"] else "not paired"))
        summary = ("Read-only summary: " + "; ".join(pieces) + ".") if pieces else "No checks requested."
        if len(summary) > MAX_SUMMARY:
            summary = summary[: MAX_SUMMARY - 3].rstrip() + "..."
        return {
            "summary": summary,
            "checks": checks,
            "checked_at": self._now(),
            "read_only": True,
            "auto_fix_applied": False,
            "not_medical_advice": True,
            "commands_run": 0,
            "files_changed": 0,
        }

    def diagnose(self, request_id: Any) -> Dict[str, Any]:
        """Requester: run local read-only summary checks after approval and share them."""
        with self._lock:
            self._pairing()
            state = self._load()
            row = self._find_outgoing(state, request_id)
            if row is None:
                if self._find_incoming(state, request_id) is not None:
                    raise DoctoringRefused(
                        "Only the requester can run and share read-only checks from their own hub. "
                        "The helper waits for the summary with receive, then sends plain advice with advise."
                    )
                raise DoctoringError("request not found: " + (clean(request_id, 60) or "(missing)"))
            if row.get("status") == "revoked":
                raise DoctoringRefused("that request is revoked; no checks were run or sent")
            if row.get("status") == "pending":
                raise DoctoringRefused(
                    "the helper must approve that request before read-only checks can be shared; "
                    "no checks were run or sent"
                )
            if row.get("status") in ("summary_shared", "advised"):
                raise DoctoringRefused("a read-only summary was already shared for that request")
            if row.get("status") != "approved":
                raise DoctoringRefused("that request is not ready for a read-only summary")
            helper_id = str(row.get("helper_id") or "")
            if not helper_id:
                raise DoctoringRefused("the approved helper rig id is missing")
            check_ids = _clean_checks(row.get("checks"))
            summary = self._run_readonly_checks(check_ids)
            delivered = self._send_or_queue(
                state,
                "summary",
                {
                    "kind": "summary",
                    "request_id": row["id"],
                    "to_id": helper_id,
                    "summary": summary,
                },
            )
            row["summary"] = summary
            row["summary_shared_at"] = self._now()
            row["status"] = "summary_shared"
            self._save(state)
            self._log(
                "action",
                "Shared read-only doctoring summary after helper approval",
                row["id"],
                request_id=row["id"],
                sent=delivered["sent"],
            )
        return {
            "ok": True,
            "request": self._outgoing_view(row),
            "summary": summary,
            "sent": delivered["sent"],
            "queued": delivered["queued"],
            "message": (
                "Read-only summary shared with the approved helper. Nothing on this hub was changed "
                "and no remote access was given."
                + ("" if delivered["sent"] else " Radio link unavailable; the summary is in the outbox.")
            ),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    # -- helper actions ----------------------------------------------------
    def approve(self, request_id: Any, *, consent: bool = False) -> Dict[str, Any]:
        if consent is not True:
            raise DoctoringRefused(
                "Approving a doctoring request needs explicit consent for that one request. Add --consent."
            )
        with self._lock:
            pairing = self._pairing()
            state = self._load()
            row = self._find_incoming(state, request_id)
            if row is None:
                if self._find_outgoing(state, request_id) is not None:
                    raise DoctoringRefused(
                        "Only the helper can approve a request. The requester waits for the approval."
                    )
                raise DoctoringError("incoming request not found: " + (clean(request_id, 60) or "(missing)"))
            if row.get("status") == "revoked":
                raise DoctoringRefused("that request is revoked; ask for a new consent request")
            if row.get("status") != "pending":
                raise DoctoringRefused("that request is already approved")
            row["status"] = "approved"
            row["approved_at"] = self._now()
            delivered = self._send_or_queue(
                state,
                "approve",
                {
                    "kind": "approve",
                    "request_id": row["id"],
                    "to_id": row["from_id"],
                },
            )
            self._save(state)
            self._log(
                "decision",
                "Doctoring request approved for a read-only summary",
                request_id=row["id"],
                sent=delivered["sent"],
            )
        return {
            "ok": True,
            "request": self._incoming_view(row),
            "sent": delivered["sent"],
            "queued": delivered["queued"],
            "message": (
                "Approved this one request. Wait for the requester's read-only summary with receive. "
                "No remote access, commands or changes are allowed."
            ),
            "limits": LIMITS,
        }

    def advise(self, request_id: Any, *, note: Any = "") -> Dict[str, Any]:
        """Helper: send plain text advice after reading the requester's summary."""
        clean_note = clean(note, MAX_ADVICE)
        if not clean_note:
            raise DoctoringError("write plain advice with --note")
        with self._lock:
            pairing = self._pairing()
            state = self._load()
            row = self._find_incoming(state, request_id)
            if row is None:
                if self._find_outgoing(state, request_id) is not None:
                    raise DoctoringRefused(
                        "Only the helper can send advice. The requester shares a read-only summary with diagnose."
                    )
                raise DoctoringError("incoming request not found: " + (clean(request_id, 60) or "(missing)"))
            if row.get("status") == "revoked":
                raise DoctoringRefused("that request is revoked; no advice was sent")
            if row.get("status") == "pending":
                raise DoctoringRefused("approve that request first with --consent; no advice was sent")
            if row.get("status") == "approved":
                raise DoctoringRefused(
                    "wait for the requester's read-only summary first with receive; no advice was sent"
                )
            if row.get("status") == "advised":
                raise DoctoringRefused("advice was already sent for that request")
            if row.get("status") != "summary_received":
                raise DoctoringRefused("that request is not ready for advice")
            delivered = self._send_or_queue(
                state,
                "advice",
                {
                    "kind": "advice",
                    "request_id": row["id"],
                    "to_id": row["from_id"],
                    "advice": clean_note,
                },
            )
            row["advice"] = {
                "text": clean_note,
                "from_id": pairing["member_id"],
                "from_label": pairing["label"],
                "at": self._now(),
                "note": "One neighbor's plain advice. Not a guarantee or a repair instruction.",
            }
            row["status"] = "advised"
            row["advised_at"] = self._now()
            self._save(state)
            self._log("decision", "Sent plain doctoring advice after read-only summary", row["id"])
        return {
            "ok": True,
            "request": self._incoming_view(row),
            "advice": dict(row["advice"]),
            "sent": delivered["sent"],
            "queued": delivered["queued"],
            "message": (
                "Plain advice sent. No commands were run and nothing on either hub was changed."
                + ("" if delivered["sent"] else " Radio link unavailable; the advice is in the outbox.")
            ),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    # -- receive -----------------------------------------------------------
    def _open_envelope(self, raw: Any, pairing: Mapping[str, Any]) -> Tuple[Optional[Dict[str, Any]], str]:
        if not isinstance(raw, Mapping):
            return None, "bad_format"
        try:
            if len(_canonical(raw)) > MAX_ENVELOPE_BYTES:
                return None, "bad_format"
        except (TypeError, ValueError):
            return None, "bad_format"
        required = (
            "v", "convoy_id", "channel", "sender", "id", "ts", "kind", "nonce", "ct", "mac",
        )
        if any(field not in raw for field in required) or raw.get("v") != ENVELOPE_VERSION:
            return None, "bad_format"
        kind_raw = str(raw.get("kind") or "")
        if not kind_raw.startswith(ENVELOPE_PREFIX):
            return None, "ignored"
        convoy = pairing["convoy"]
        if raw.get("convoy_id") != convoy["id"] or raw.get("channel") != convoy["channel"]:
            return None, "wrong_convoy"
        try:
            nonce = bytes.fromhex(str(raw["nonce"]))
            cipher = bytes.fromhex(str(raw["ct"]))
        except ValueError:
            return None, "bad_format"
        if len(nonce) != NONCE_BYTES or len(cipher) > MAX_PAYLOAD_BYTES:
            return None, "bad_format"
        body = {field: value for field, value in raw.items() if field != "mac"}
        key = _doc_key(convoy)
        try:
            expected = _doc_mac(key, body)
        except (TypeError, ValueError):
            return None, "bad_format"
        if not hmac.compare_digest(expected, str(raw.get("mac") or "")):
            return None, "bad_mac"
        try:
            plain = _xor(cipher, _keystream(key, nonce, len(cipher)))
            payload = json.loads(plain.decode("utf-8"))
        except (ValueError, UnicodeError):
            return None, "bad_payload"
        if not isinstance(payload, dict):
            return None, "bad_payload"
        kind = str(payload.get("kind") or "")
        if kind not in MESSAGE_KINDS or kind_raw != ENVELOPE_PREFIX + kind:
            return None, "bad_payload"
        try:
            request_id = _request_id(payload.get("request_id"))
        except DoctoringError:
            return None, "bad_payload"
        sender = clean(raw.get("sender"), 64)
        if not sender:
            return None, "bad_payload"
        return {
            "envelope_id": clean(raw.get("id"), 64),
            "sender": sender,
            "sender_label": clean(raw.get("sender_label"), MAX_LABEL) or "Convoy member",
            "kind": kind,
            "request_id": request_id,
            "payload": payload,
        }, "ok"

    def receive(self) -> Dict[str, Any]:
        rejected = {
            "bad_format": 0,
            "ignored": 0,
            "wrong_convoy": 0,
            "bad_mac": 0,
            "bad_payload": 0,
            "own": 0,
            "duplicate": 0,
            "not_addressed": 0,
            "not_approved": 0,
            "list_full": 0,
        }
        accepted: List[Dict[str, Any]] = []
        with self._lock:
            pairing = self._pairing()
            own_id = pairing["member_id"]
            state = self._load()
            try:
                envelopes = self.transport.receive()
            except Exception as exc:  # noqa: BLE001 - radio failure must be reported plainly
                return {
                    "ok": False,
                    "accepted": [],
                    "rejected": rejected,
                    "error": "Radio link unavailable. Nothing was received: "
                    + (clean(str(exc), 160) or exc.__class__.__name__),
                    "limits": LIMITS,
                }
            seen = [str(item) for item in state.get("seen_ids") or []]
            seen_set = set(seen)
            changed = False
            now = self._now()
            for raw in envelopes:
                opened, why = self._open_envelope(raw, pairing)
                if opened is None:
                    rejected[why] += 1
                    continue
                if opened["sender"] == own_id:
                    rejected["own"] += 1
                    continue
                envelope_id = opened["envelope_id"]
                if not envelope_id or envelope_id in seen_set:
                    rejected["duplicate"] += 1
                    continue
                kind = opened["kind"]
                request_id = opened["request_id"]
                sender = opened["sender"]
                payload = opened["payload"]
                to_id = _clean(payload.get("to_id"), 64)
                handled = False
                if kind == "request":
                    if to_id and to_id != own_id:
                        rejected["not_addressed"] += 1
                        continue
                    if self._find_incoming(state, request_id) is not None:
                        rejected["duplicate"] += 1
                        continue
                    try:
                        clean_need = clean(payload.get("need"), MAX_NEED)
                        chosen = _clean_checks(payload.get("checks"))
                    except DoctoringError:
                        rejected["bad_payload"] += 1
                        continue
                    if not clean_need:
                        rejected["bad_payload"] += 1
                        continue
                    if len(state["incoming"]) >= MAX_REQUESTS:
                        # Keep earlier accepted messages from this batch and
                        # count this request as over the cap. Nothing is trimmed.
                        rejected["list_full"] += 1
                        continue
                    state["incoming"].append(
                        {
                            "id": request_id,
                            "from_id": sender,
                            "from_label": opened["sender_label"],
                            "need": clean_need,
                            "checks": chosen,
                            "received_at": now,
                            "consent_required": True,
                            "status": "pending",
                            "approved_at": "",
                            "summary_received_at": "",
                            "advised_at": "",
                            "revoked_at": "",
                            "summary": None,
                            "advice": None,
                        }
                    )
                    accepted.append({"kind": "request", "request_id": request_id, "from": sender})
                    self._log("notice", "Doctoring request received", request_id=request_id)
                    handled = True
                elif kind in ("approve", "summary", "advice") and to_id != own_id:
                    rejected["not_addressed"] += 1
                    continue
                elif kind == "revoke" and to_id and to_id != own_id:
                    rejected["not_addressed"] += 1
                    continue
                elif kind == "approve":
                    row = self._find_outgoing(state, request_id)
                    if row is None:
                        rejected["not_addressed"] += 1
                    elif row.get("status") != "pending":
                        rejected["duplicate"] += 1
                    elif row.get("helper_id") and row.get("helper_id") != sender:
                        rejected["not_addressed"] += 1
                    else:
                        row["helper_id"] = sender
                        row["helper_label"] = opened["sender_label"]
                        row["status"] = "approved"
                        row["approved_at"] = now
                        accepted.append({"kind": "approve", "request_id": request_id})
                        self._log("notice", "Helper approved a doctoring request", request_id=request_id)
                        handled = True
                elif kind == "summary":
                    row = self._find_incoming(state, request_id)
                    if row is None:
                        rejected["not_addressed"] += 1
                    elif row.get("status") != "approved" or row.get("from_id") != sender:
                        rejected["not_approved"] += 1
                    else:
                        summary = payload.get("summary")
                        if (
                            not isinstance(summary, Mapping)
                            or summary.get("read_only") is not True
                            or not isinstance(summary.get("checks"), Mapping)
                        ):
                            rejected["bad_payload"] += 1
                        else:
                            summary_text = clean(summary.get("summary"), MAX_SUMMARY)
                            if not summary_text:
                                rejected["bad_payload"] += 1
                            else:
                                checks = summary.get("checks")
                                row["summary"] = {
                                    "summary": summary_text,
                                    "checks": {str(key): value for key, value in list(checks.items())[: len(ALLOWED_CHECKS)]},
                                    "checked_at": clean(summary.get("checked_at"), 40),
                                    "read_only": True,
                                    "auto_fix_applied": False,
                                    "not_medical_advice": True,
                                    "commands_run": 0,
                                    "files_changed": 0,
                                    "from_id": sender,
                                    "from_label": opened["sender_label"],
                                    "note": "Read-only summary shared by the requester's hub. Not a guarantee.",
                                }
                                row["status"] = "summary_received"
                                row["summary_received_at"] = now
                                accepted.append({"kind": "summary", "request_id": request_id})
                                self._log("notice", "Read-only doctoring summary received", request_id=request_id)
                                handled = True
                elif kind == "advice":
                    row = self._find_outgoing(state, request_id)
                    if row is None:
                        rejected["not_addressed"] += 1
                    elif row.get("status") != "summary_shared" or row.get("helper_id") != sender:
                        rejected["not_approved"] += 1
                    else:
                        advice_text = clean(payload.get("advice"), MAX_ADVICE)
                        if not advice_text:
                            rejected["bad_payload"] += 1
                        else:
                            row["advice"] = {
                                "text": advice_text,
                                "from_id": sender,
                                "from_label": opened["sender_label"],
                                "at": now,
                                "note": "One neighbor's plain advice. Not a guarantee or a repair instruction.",
                            }
                            row["status"] = "advised"
                            row["advised_at"] = now
                            accepted.append({"kind": "advice", "request_id": request_id})
                            self._log("notice", "Plain doctoring advice received", request_id=request_id)
                            handled = True
                elif kind == "revoke":
                    outgoing = self._find_outgoing(state, request_id)
                    incoming = self._find_incoming(state, request_id)
                    changed_revoke = False
                    if (
                        outgoing is not None
                        and outgoing.get("status") != "revoked"
                        and (not outgoing.get("helper_id") or outgoing.get("helper_id") == sender)
                    ):
                        outgoing["status"] = "revoked"
                        outgoing["revoked_at"] = now
                        changed_revoke = True
                    if incoming is not None and incoming.get("status") != "revoked" and incoming.get("from_id") == sender:
                        incoming["status"] = "revoked"
                        incoming["revoked_at"] = now
                        changed_revoke = True
                    if changed_revoke:
                        accepted.append({"kind": "revoke", "request_id": request_id})
                        self._log("notice", "Doctoring request revoked by peer", request_id=request_id)
                        handled = True
                    else:
                        rejected["not_addressed"] += 1
                if why == "ok" and handled:
                    seen_set.add(envelope_id)
                    seen.append(envelope_id)
                    changed = True
            state["seen_ids"] = seen[-MAX_SEEN:]
            if changed:
                self._save(state)
        return {
            "ok": True,
            "accepted": accepted,
            "rejected": rejected,
            "outgoing_count": len(state["outgoing"]),
            "incoming_count": len(state["incoming"]),
            "limits": LIMITS,
        }

    def revoke(self, request_id: Any) -> Dict[str, Any]:
        with self._lock:
            state = self._load()
            outgoing = self._find_outgoing(state, request_id)
            incoming = self._find_incoming(state, request_id)
            if outgoing is None and incoming is None:
                raise DoctoringError("request not found: " + (clean(request_id, 60) or "(missing)"))
            acted = False
            target_id = ""
            now = self._now()
            if outgoing is not None and outgoing.get("status") != "revoked":
                outgoing["status"] = "revoked"
                outgoing["revoked_at"] = now
                target_id = str(outgoing.get("helper_id") or "")
                acted = True
            if incoming is not None and incoming.get("status") != "revoked":
                incoming["status"] = "revoked"
                incoming["revoked_at"] = now
                target_id = target_id or str(incoming.get("from_id") or "")
                acted = True
            if not acted:
                raise DoctoringRefused("that request consent is already revoked")
            ident = clean(request_id, MAX_REQUEST_ID)
            kept_outbox: List[Any] = []
            for queued in state.get("outbox") or []:
                payload = queued.get("payload") if isinstance(queued, Mapping) else None
                if (
                    isinstance(payload, Mapping)
                    and clean(payload.get("request_id"), MAX_REQUEST_ID) == ident
                ):
                    continue
                kept_outbox.append(dict(queued) if isinstance(queued, Mapping) else queued)
            state["outbox"] = kept_outbox
            delivered = {"sent": False, "queued": False, "error": ""}
            try:
                delivered = self._send_or_queue(
                    state,
                    "revoke",
                    {"kind": "revoke", "request_id": clean(request_id, MAX_REQUEST_ID), "to_id": target_id},
                )
            except (DoctoringError, ConvoyError, OSError, ValueError) as exc:
                # A local revocation must never depend on radio pairing, a
                # working link or room in the outbox.
                delivered["error"] = clean(str(exc), 160)
            self._save(state)
            self._log("decision", "Doctoring consent revoked", clean(request_id, 60))
        message = "Consent revoked. The request, summary and advice are hidden and not deleted."
        if not delivered["sent"]:
            if delivered["queued"]:
                message += " The peer notice is queued."
            elif delivered.get("error"):
                message += " The peer was not notified: " + str(delivered["error"])
        return {
            "ok": True,
            "request_id": clean(request_id, MAX_REQUEST_ID),
            "status": "revoked",
            "peer_notified": delivered["sent"],
            "peer_queued": delivered["queued"],
            "peer_error": str(delivered.get("error") or ""),
            "message": message,
            "limits": LIMITS,
        }

    def flush(self) -> Dict[str, Any]:
        with self._lock:
            pairing = self._pairing()
            state = self._load()
            outbox = list(state.get("outbox") or [])
            remaining: List[Dict[str, Any]] = []
            sent = 0
            for item in outbox:
                if not isinstance(item, Mapping):
                    continue
                kind = str(item.get("kind") or "")
                payload = item.get("payload")
                if kind not in MESSAGE_KINDS or not isinstance(payload, Mapping):
                    continue
                request_id = clean(payload.get("request_id"), MAX_REQUEST_ID)
                if request_id and kind != "revoke":
                    outgoing = self._find_outgoing(state, request_id)
                    incoming = self._find_incoming(state, request_id)
                    if (outgoing is not None and outgoing.get("status") == "revoked") or (
                        incoming is not None and incoming.get("status") == "revoked"
                    ):
                        continue
                try:
                    envelope = _seal_doc(pairing, kind, payload, now=self._now())
                except DoctoringError:
                    remaining.append(dict(item))
                    continue
                error = self._send_envelope(envelope)
                if error is None:
                    sent += 1
                    seen = list(state.get("seen_ids") or [])
                    if envelope["id"] not in seen:
                        seen.append(envelope["id"])
                    state["seen_ids"] = seen[-MAX_SEEN:]
                else:
                    copy = dict(item)
                    copy["error"] = error
                    remaining.append(copy)
            state["outbox"] = remaining
            self._save(state)
            if sent:
                self._log("action", "Flushed doctoring outbox", f"Sent {sent} queued message(s).", sent=sent)
        return {
            "ok": len(remaining) == 0,
            "sent": sent,
            "remaining": len(remaining),
            "message": f"Sent {sent} queued doctoring message(s); {len(remaining)} remain.",
            "limits": LIMITS,
        }

    # -- views -------------------------------------------------------------
    def outgoing(self) -> List[Dict[str, Any]]:
        return [self._outgoing_view(row) for row in self._load()["outgoing"] if isinstance(row, dict)]

    def incoming(self) -> List[Dict[str, Any]]:
        return [self._incoming_view(row) for row in self._load()["incoming"] if isinstance(row, dict)]

    def show(self, request_id: Any) -> Dict[str, Any]:
        state = self._load()
        outgoing = self._find_outgoing(state, request_id)
        if outgoing is not None:
            return {
                "ok": True,
                "role": "requester",
                "request": self._outgoing_view(outgoing),
                "limits": LIMITS,
                "privacy_note": PRIVACY_NOTE,
                "safety": self.safety(),
                "sources": self.sources(),
            }
        incoming = self._find_incoming(state, request_id)
        if incoming is not None:
            return {
                "ok": True,
                "role": "helper",
                "request": self._incoming_view(incoming),
                "limits": LIMITS,
                "privacy_note": PRIVACY_NOTE,
                "safety": self.safety(),
                "sources": self.sources(),
            }
        raise DoctoringError("request not found: " + (clean(request_id, 60) or "(missing)"))

    def status(self) -> Dict[str, Any]:
        outgoing = self.outgoing()
        incoming = self.incoming()
        try:
            pairing = self._pairing()
            paired = True
            rig = {"id": pairing["member_id"], "label": pairing["label"]}
            convoy_info = {
                "id": clean(pairing["convoy"].get("id"), 64),
                "name": clean(pairing["convoy"].get("name"), 100),
                "channel": clean(pairing["convoy"].get("channel"), 100),
            }
        except DoctoringRefused:
            paired = False
            rig = None
            convoy_info = None
        return {
            "ok": True,
            "paired": paired,
            "rig": rig,
            "convoy": convoy_info,
            "outbox_count": len(self._load().get("outbox") or []),
            "outgoing_count": len(outgoing),
            "incoming_count": len(incoming),
            "pending_incoming": sum(1 for row in incoming if row.get("status") == "pending"),
            "approved_incoming": sum(1 for row in incoming if row.get("status") == "approved"),
            "outgoing": outgoing,
            "incoming": incoming,
            "allowed_checks": list(ALLOWED_CHECKS),
            "hardware_control": False,
            "remote_access": False,
            "remote_commands_accepted": False,
            "auto_fix": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = ["OffGrid-to-OffGrid Doctoring (consent, read-only hub help)"]
        if not data.get("paired"):
            lines.append("This rig is not paired. Create or join a convoy first.")
        else:
            rig = data.get("rig") or {}
            lines.append(f"This rig: {rig.get('label', '')} [{rig.get('id', '')}]")
        lines.append(
            f"Outgoing: {data.get('outgoing_count', 0)}  Incoming: {data.get('incoming_count', 0)}  "
            f"Pending approval: {data.get('pending_incoming', 0)}  Outbox: {data.get('outbox_count', 0)}"
        )
        for role, rows in (("Outgoing", data.get("outgoing") or []), ("Incoming", data.get("incoming") or [])):
            for row in rows:
                if row.get("content_hidden"):
                    lines.append(f"- {role} {row.get('id')}  revoked  (content hidden)")
                else:
                    lines.append(f"- {role} {row.get('id')}  status={row.get('status')}  need={row.get('need', '')}")
        lines.append(
            "No remote access, remote commands or auto-fix. Requester shares read-only summary checks "
            "only after helper approval. Not medical advice."
        )
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "request",
            "receive",
            "outgoing",
            "incoming",
            "approve",
            "diagnose",
            "advise",
            "revoke",
            "show",
            "flush",
            "status",
            "safety",
            "sources",
        ],
        help="request, receive, outgoing, incoming, approve, diagnose, advise, revoke, show, flush, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="need text or request id")
    parser.add_argument("--request", default="", help="request id")
    parser.add_argument("--need", default="", help="request: short plain need")
    parser.add_argument("--helper", default="", help="request: optional helper rig id (default: any helper on the convoy)")
    parser.add_argument("--checks", default="", help="request: comma-separated read-only checks (default: all)")
    parser.add_argument("--note", default="", help="advise: short plain advice text")
    parser.add_argument("--consent", action="store_true", help="request or approve: explicit consent for this one request")
    parser.add_argument("--radio", default="", help="shared local radio file for the simulated convoy mesh")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def _print_request(row: Mapping[str, Any]) -> None:
    if row.get("content_hidden"):
        print(f"{row.get('id')}  [revoked; content hidden]")
        return
    print(f"{row.get('id')}  status={row.get('status')}")
    print(f"Need: {row.get('need')}")
    print("Read-only checks: " + ", ".join(row.get("checks") or []))
    for key, label in (
        ("approved_at", "Approved"),
        ("summary_received_at", "Summary received"),
        ("summary_shared_at", "Summary shared"),
        ("advised_at", "Advised"),
        ("revoked_at", "Revoked"),
    ):
        if row.get(key):
            print(f"{label}: {row[key]}")
    summary = row.get("summary")
    if isinstance(summary, Mapping):
        print("Read-only summary from the hub: " + str(summary.get("summary", "")))
        print("Read-only: yes. Auto-fix applied: no. Commands run: 0. Not medical advice.")
    advice = row.get("advice")
    if isinstance(advice, Mapping):
        print("Plain advice: " + str(advice.get("text", "")))
        print(str(advice.get("note", "")))


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    radio_raw = str(getattr(args, "radio", "") or "").strip()
    radio_path = Path(radio_raw).expanduser() if radio_raw else None
    doctor = HubDoctoring(workspace, radio_path=radio_path)
    try:
        if action == "request":
            result = doctor.request(
                str(getattr(args, "need", "") or "").strip() or value,
                helper_id=getattr(args, "helper", ""),
                checks=getattr(args, "checks", ""),
                consent=bool(getattr(args, "consent", False)),
            )
            if as_json:
                print_json(result)
            else:
                _print_request(result["request"])
                print(result["message"])
            return 0
        if action == "receive":
            data = doctor.receive()
            if as_json:
                print_json(data)
            else:
                print(f"Accepted {len(data.get('accepted') or [])} doctoring message(s).")
                if data.get("error"):
                    print(data["error"])
                for item in data.get("accepted") or []:
                    print(f"- {item.get('kind')}  {item.get('request_id')}")
            return 0 if data.get("ok") else 1
        if action == "outgoing":
            rows = doctor.outgoing()
            if as_json:
                print_json({"ok": True, "outgoing": rows})
            elif not rows:
                print("No outgoing doctoring requests.")
            else:
                for row in rows:
                    _print_request(row)
            return 0
        if action == "incoming":
            rows = doctor.incoming()
            if as_json:
                print_json({"ok": True, "incoming": rows})
            elif not rows:
                print("No incoming doctoring requests.")
            else:
                for row in rows:
                    _print_request(row)
            return 0
        if action == "approve":
            ident = str(getattr(args, "request", "") or "").strip() or value
            result = doctor.approve(ident, consent=bool(getattr(args, "consent", False)))
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "diagnose":
            ident = str(getattr(args, "request", "") or "").strip() or value
            result = doctor.diagnose(ident)
            if as_json:
                print_json(result)
            else:
                print(result["summary"]["summary"])
                print(result["message"])
            return 0
        if action == "advise":
            ident = str(getattr(args, "request", "") or "").strip() or value
            result = doctor.advise(ident, note=getattr(args, "note", ""))
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "revoke":
            ident = str(getattr(args, "request", "") or "").strip() or value
            result = doctor.revoke(ident)
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "show":
            ident = str(getattr(args, "request", "") or "").strip() or value
            result = doctor.show(ident)
            if as_json:
                print_json(result)
            else:
                _print_request(result["request"])
            return 0
        if action == "flush":
            result = doctor.flush()
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "status":
            data = doctor.status()
            if as_json:
                print_json(data)
            else:
                print(doctor.format_status(data))
            return 0
        if action == "safety":
            block = doctor.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            rows = doctor.sources()
            if as_json:
                print_json({"ok": True, "sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Doctoring could not finish", "unknown action", as_json)
        return 2
    except DoctoringError as exc:
        fail("Doctoring could not finish", str(exc), as_json, refused=isinstance(exc, DoctoringRefused))
        return 1 if isinstance(exc, DoctoringRefused) else 2
    except (ConvoyError, OSError, ValueError) as exc:
        fail("Doctoring could not finish", str(exc), as_json)
        return 2


__all__ = [
    "ALLOWED_CHECKS",
    "DoctoringError",
    "DoctoringRefused",
    "HubDoctoring",
    "LIMITS",
    "MESSAGE_KINDS",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "add_arguments",
    "handle_cli",
]
