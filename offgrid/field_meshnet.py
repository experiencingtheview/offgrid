"""Mesh Internet From Nothing: local keys, routes and abuse controls.

Mesh Internet plans a small community store-and-forward network.  It does not
open sockets, talk to the internet or drive radio hardware.  Peers give
explicit consent before they take part, keys are kept only as salted PBKDF2
hashes, routes are local plans, and abuse reports, blocks and quotas keep the
local commons usable without deleting anyone's records.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import hmac
import json
import re
import secrets
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .field_log import FieldLogError, record as log_record
from .field_sources import format_safety_text, source_records
from .private_state import (
    parse_iso_stamp,
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "meshnet.json"
SCHEMA_VERSION = 1
KEY_ITERATIONS = 120000
MAX_NAME = 120
MAX_TEXT = 500
MAX_BODY = 4000
MAX_NOTE = 500
MAX_HOPS = 8
MAX_BUNDLES = 500
MAX_REPORTS = 500
MAX_KEYS = 1000
MAX_PEERS = 1000
MAX_ROUTES = 200
MAX_RELAYS = 8
MAX_RECEIPTS_PER_BUNDLE = 50

MODES = ("store_and_forward", "local_library", "relay_plan")
ROLES = ("reader", "source", "relay")
CATEGORIES = ("spam", "harassment", "malware", "phishing", "illegal", "other")
RECEIPT_STATUSES = ("delivered", "failed")

LIMITS = (
    "OffGrid has no internet gateway, no radio hardware driver, no anonymity "
    "service and no encryption or security audit. Routes and bundles are local "
    "plans only. OffGrid does not guarantee that any content is safe or legal, "
    "and it cannot verify a peer's identity."
)

PRIVACY_NOTE = (
    "Peers, bundles, routes and reports stay in local state on this machine "
    "and are not uploaded. Access keys are kept only as salted PBKDF2 hashes; "
    "OffGrid cannot show a key again. Do not publish private or sensitive data "
    "on a shared mesh."
)

SOURCE_IDS: Tuple[str, ...] = (
    "cisa-home-wifi",
    "cisa-home-network",
    "cisa-report-incident",
    "cisa-dos",
    "ftc-wireless-network",
)


def _safety_block(
    hazard: str,
    why: str,
    recognize: str,
    safe_procedure: str,
    stop_and_get_help: str,
    source_ids: Sequence[str] = SOURCE_IDS,
) -> Dict[str, Any]:
    return {
        "hazard": hazard,
        "why": why,
        "recognize": recognize,
        "safe_procedure": safe_procedure,
        "stop_and_get_help": stop_and_get_help,
        "sources": source_records(source_ids),
    }


def _general_safety() -> Dict[str, Any]:
    return _safety_block(
        "Mesh network and abuse safety",
        (
            "An open or weakly protected local network can let strangers read "
            "or change things, flood the mesh so it stops working, or spread "
            "malware, phishing and harassment. OffGrid plans the network but "
            "cannot filter or verify every message."
        ),
        (
            "Default router or device logins, a reused or short Wi-Fi "
            "password, old WPA or WEP encryption, remote management or WPS "
            "left on, unknown peers asking to relay, a sudden flood of "
            "bundles, or messages that ask for passwords, money or private "
            "data."
        ),
        (
            "Use strong unique local keys: a passphrase of 5 to 7 unrelated "
            "words with at least 16 characters, not reused anywhere else. "
            "Keep router and device software updated. Use WPA3 Personal or "
            "WPA2 AES; replace WEP, WPA or WPA2 TKIP. Disable remote "
            "management, WPS and UPnP, keep the router in a secure physical "
            "place, and use guest Wi-Fi for guests and smart devices. Require "
            "explicit consent for every peer, set bundle quotas, block and "
            "report abusive peers, quarantine suspect bundles, and never "
            "forward suspicious content. Keep a recovery plan and a firewall "
            "in place for floods."
        ),
        (
            "For immediate danger, fire, threats or a crime in progress, call "
            "local emergency services. Report cyber incidents, phishing, "
            "malware and vulnerabilities to CISA through its reporting page. "
            "Contact local authorities for illegal content and do not forward "
            "it. If a device may be compromised, disconnect it and get help "
            "from a qualified technician."
        ),
    )


def _consent_safety() -> Dict[str, Any]:
    return _safety_block(
        "Peer consent",
        (
            "A mesh peer can see or relay shared bundles. Adding a person or "
            "device without clear consent takes away their choice about what "
            "they share and where their data goes."
        ),
        "A peer added without an explicit yes, or a peer who asked to leave but still has access.",
        (
            "Ask each peer before adding them and record their explicit "
            "consent. Explain what is shared and who can relay it. Revoke "
            "consent at any time; revoked peers keep their history but cannot "
            "publish, relay or use routes."
        ),
        (
            "If someone reports unwanted sharing or harassment, stop sharing, "
            "revoke their access and block the peer, and call local emergency "
            "services if anyone is in danger."
        ),
    )


def _route_safety() -> Dict[str, Any]:
    return _safety_block(
        "No active route",
        (
            "A bundle cannot reach a destination without a consented, "
            "unblocked relay peer and an active local route. Sending into an "
            "unknown or blocked path can leak data or fail silently."
        ),
        "The target has no active route, the relay peer is blocked, revoked or not consented, or the hop count is over the network limit.",
        (
            "Add a route through a trusted peer who agreed to relay, keep hop "
            "counts small, check the route list for inactive routes, and ask "
            "the destination to confirm what they want to receive."
        ),
        (
            "If a route stops working during an emergency, use your family "
            "plan or call local emergency services. Do not ask a stranger to "
            "relay private data."
        ),
    )


def _abuse_safety() -> Dict[str, Any]:
    return _safety_block(
        "Flood or abusive peer",
        (
            "A peer can flood the local commons with bundles, spread malware "
            "or phishing, harass neighbors or share illegal content. Abuse "
            "can make the mesh unusable and put people at risk."
        ),
        "Many bundles in a short time, repeated unwanted messages, requests for passwords or money, suspicious links or files, threats, or reports from several peers.",
        (
            "Set a small bundle quota per peer and keep it. Do not forward "
            "suspect bundles. Quarantine the bundle, record a report, block "
            "the peer and revoke consent. Keep the report local and contact "
            "CISA for cyber incidents or local authorities for illegal "
            "content. Never take revenge or publish private data."
        ),
        (
            "For threats, stalking or immediate danger call local emergency "
            "services. For malware, phishing or a cyber incident report it to "
            "CISA. Do not open or forward suspicious attachments."
        ),
    )


class MeshNetError(ValueError):
    """A plain-language mesh problem that the user can fix."""


class MeshNetRefused(MeshNetError):
    """An action was refused by consent, routing or abuse rules."""

    def __init__(self, message: str, *, safety: Optional[Mapping[str, Any]] = None) -> None:
        super().__init__(message)
        self.safety = dict(safety) if isinstance(safety, Mapping) else {}


_WS_RE = re.compile(r"\s+")


def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    text = _WS_RE.sub(" ", str(value).replace("\x00", " ")).strip()
    return text[:limit]


def _whole(value: Any, label: str, minimum: int, maximum: int) -> int:
    try:
        if isinstance(value, bool):
            raise ValueError
        if isinstance(value, float) and not value.is_integer():
            raise ValueError
        number = int(value)
    except (TypeError, ValueError):
        raise MeshNetError(f"{label} must be a whole number") from None
    if number < minimum or number > maximum:
        raise MeshNetError(f"{label} must be between {minimum} and {maximum}")
    return number


def _number(value: Any, label: str, minimum: float, maximum: float) -> float:
    try:
        if isinstance(value, bool):
            raise ValueError
        number = float(value)
    except (TypeError, ValueError):
        raise MeshNetError(f"{label} must be a number") from None
    if number != number or number < minimum or number > maximum:
        raise MeshNetError(f"{label} must be between {minimum:g} and {maximum:g}")
    return number


def _now_seconds(clock: Optional[Callable[[], float]] = None) -> float:
    try:
        value = float(clock()) if callable(clock) else time.time()
        if value != value:
            return time.time()
        return value
    except Exception:  # noqa: BLE001 - keep timing usable if a clock fails
        return time.time()


def _state_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _empty_state() -> Dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "network": None,
        "keys": [],
        "peers": [],
        "routes": [],
        "bundles": [],
        "reports": [],
    }


def _as_bool(value: Any) -> bool:
    return value is True


def _normalize_state(raw: Any) -> Dict[str, Any]:
    state = _empty_state()
    if not isinstance(raw, Mapping):
        return state
    network = raw.get("network")
    if isinstance(network, Mapping):
        state["network"] = {
            "id": _clean(network.get("id"), 40),
            "name": _clean(network.get("name"), MAX_NAME),
            "mode": _clean(network.get("mode"), 40) or "store_and_forward",
            "max_hops": _whole(network.get("max_hops", 4), "max hops", 1, MAX_HOPS),
            "created_at": _clean(network.get("created_at"), 40),
        }
    for table in ("keys", "peers", "routes", "bundles", "reports"):
        rows = raw.get(table)
        if isinstance(rows, list):
            state[table] = [copy.deepcopy(row) for row in rows if isinstance(row, Mapping)]
    for bundle in state["bundles"]:
        receipts = bundle.get("receipts")
        bundle["receipts"] = (
            [copy.deepcopy(row) for row in receipts if isinstance(row, Mapping)]
            if isinstance(receipts, list)
            else []
        )
    return state


def _find(rows: Sequence[Mapping[str, Any]], ident: Any) -> Optional[Dict[str, Any]]:
    text = _clean(ident, 80).lower()
    if not text:
        return None
    for row in rows:
        if str(row.get("id", "")).lower() == text:
            return dict(row)
    for row in rows:
        if str(row.get("name", "")).lower() == text or str(row.get("title", "")).lower() == text:
            return dict(row)
    return None


class MeshNet:
    """Local mesh network planner, key store, router and abuse ledger."""

    def __init__(self, root: Any, *, clock: Optional[Callable[[], float]] = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    # -- storage ----------------------------------------------------------
    def _now(self) -> str:
        return utc_stamp(self.clock)

    def _now_seconds(self) -> float:
        return _now_seconds(self.clock)

    def _load(self) -> Dict[str, Any]:
        return _normalize_state(read_private_json(self.root, _state_path(self.root)))

    def _save(self, state: Mapping[str, Any]) -> None:
        path = _state_path(self.root)
        if not safe_state_path(self.root, path):
            raise MeshNetError("the mesh state path is not safe to write")
        write_private_json(
            self.root,
            path,
            state,
            error_cls=MeshNetError,
            invalid_message="the mesh state path is not safe to write",
            failure_prefix="the mesh state could not be saved",
        )

    def _log(self, category: str, title: str, detail: str = "", meta: Any = None) -> None:
        try:
            log_record(self.root, category, "mesh-internet", title, detail, meta=meta, clock=self.clock)
        except FieldLogError:
            pass
        except Exception:  # noqa: BLE001 - logging must not block a safety action
            pass

    # -- network ----------------------------------------------------------
    def configure(
        self,
        name: Any,
        *,
        mode: Any = "store_and_forward",
        max_hops: Any = 4,
    ) -> Dict[str, Any]:
        clean_name = _clean(name, MAX_NAME)
        if not clean_name:
            raise MeshNetError("give the mesh network a short name")
        clean_mode = _clean(mode, 40).lower() or "store_and_forward"
        if clean_mode not in MODES:
            raise MeshNetError("mode must be one of: " + ", ".join(MODES))
        hops = _whole(max_hops, "max hops", 1, MAX_HOPS)
        state = self._load()
        existing = state.get("network")
        if isinstance(existing, Mapping):
            network = dict(existing)
            network.update({"name": clean_name, "mode": clean_mode, "max_hops": hops})
        else:
            network = {
                "id": uuid.uuid4().hex[:10],
                "name": clean_name,
                "mode": clean_mode,
                "max_hops": hops,
                "created_at": self._now(),
            }
        state["network"] = network
        self._save(state)
        self._log("action", "Mesh network configured", f"{clean_name} ({clean_mode})", {"network_id": network["id"]})
        return {"ok": True, "network": copy.deepcopy(network), "limits": LIMITS}

    # -- local keys -------------------------------------------------------
    def create_key(self, label: Any = "", *, key_id: Any = "") -> Dict[str, Any]:
        clean_label = _clean(label, MAX_NAME)
        clean_id = _clean(key_id, 40) or ("key-" + uuid.uuid4().hex[:8])
        state = self._load()
        if len(state["keys"]) >= MAX_KEYS:
            raise MeshNetError(f"the key list is full ({MAX_KEYS}); keep using existing keys")
        if any(str(row.get("key_id", "")).lower() == clean_id.lower() for row in state["keys"]):
            raise MeshNetError("a key with that id already exists")
        access_key = "ogm-" + secrets.token_urlsafe(24)
        salt = secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac("sha256", access_key.encode("utf-8"), salt, KEY_ITERATIONS)
        row = {
            "key_id": clean_id,
            "label": clean_label,
            "salt_hex": salt.hex(),
            "hash_hex": digest.hex(),
            "iterations": KEY_ITERATIONS,
            "created_at": self._now(),
            "revoked": False,
        }
        state["keys"].append(row)
        self._save(state)
        self._log("action", "Local mesh access key created", f"Key {clean_id} created; plaintext not stored.", {"key_id": clean_id})
        return {
            "ok": True,
            "key_id": clean_id,
            "access_key": access_key,
            "label": clean_label,
            "notice": "Store this key now. OffGrid keeps only a salted hash and cannot show it again.",
            "created_at": row["created_at"],
        }

    def list_keys(self) -> List[Dict[str, Any]]:
        state = self._load()
        return [
            {
                "key_id": row.get("key_id", ""),
                "label": row.get("label", ""),
                "created_at": row.get("created_at", ""),
                "revoked": bool(row.get("revoked")),
            }
            for row in state["keys"]
        ]

    def _key_row(self, state: Mapping[str, Any], key_id: Any) -> Optional[Dict[str, Any]]:
        text = _clean(key_id, 40).lower()
        if not text:
            return None
        for row in state["keys"]:
            if str(row.get("key_id", "")).lower() == text:
                return dict(row)
        return None

    def verify_key(self, key_id: Any, access_key: Any) -> bool:
        state = self._load()
        row = self._key_row(state, key_id)
        if row is None or row.get("revoked"):
            return False
        key_text = str(access_key or "")
        if not key_text:
            return False
        try:
            salt = bytes.fromhex(str(row.get("salt_hex", "")))
            expected = bytes.fromhex(str(row.get("hash_hex", "")))
            iterations = int(row.get("iterations", KEY_ITERATIONS))
        except (TypeError, ValueError):
            return False
        if not salt or not expected or iterations < 1 or iterations > 2000000:
            return False
        digest = hashlib.pbkdf2_hmac("sha256", key_text.encode("utf-8"), salt, iterations)
        return hmac.compare_digest(digest, expected)

    def revoke_key(self, key_id: Any) -> Dict[str, Any]:
        state = self._load()
        row = self._key_row(state, key_id)
        if row is None:
            raise MeshNetError("key not found")
        for stored in state["keys"]:
            if stored.get("key_id") == row.get("key_id"):
                stored["revoked"] = True
        unlinked = 0
        for peer in state["peers"]:
            if peer.get("key_id") == row.get("key_id"):
                peer["key_revoked"] = True
                unlinked += 1
        self._save(state)
        self._log("decision", "Local mesh key revoked", f"Key {row['key_id']} revoked; peers unlinked: {unlinked}.", {"key_id": row["key_id"]})
        return {"ok": True, "key_id": row["key_id"], "revoked": True, "peers_unlinked": unlinked}

    # -- peers ------------------------------------------------------------
    def _peer_row(self, state: Mapping[str, Any], peer_ref: Any) -> Optional[Dict[str, Any]]:
        return _find(state["peers"], peer_ref)

    def _peer_active(self, peer: Mapping[str, Any]) -> bool:
        return bool(
            peer.get("consent")
            and peer.get("trusted")
            and not peer.get("blocked")
            and not peer.get("revoked")
            and not peer.get("key_revoked")
        )

    def add_peer(
        self,
        name: Any,
        *,
        role: Any = "reader",
        key_id: Any = "",
        consent: Any = False,
        note: Any = "",
    ) -> Dict[str, Any]:
        clean_name = _clean(name, MAX_NAME)
        if not clean_name:
            raise MeshNetError("give the peer a short name")
        clean_role = _clean(role, 20).lower() or "reader"
        if clean_role not in ROLES:
            raise MeshNetError("role must be one of: " + ", ".join(ROLES))
        if not _as_bool(consent):
            raise MeshNetRefused(
                "Adding a peer needs explicit consent. Ask them first and pass --consent. "
                + _consent_safety()["safe_procedure"]
            )
        state = self._load()
        if len(state["peers"]) >= MAX_PEERS:
            raise MeshNetError(f"the peer list is full ({MAX_PEERS}); keep using existing peers")
        existing = self._peer_row(state, clean_name)
        if existing is not None:
            raise MeshNetError("a peer with that name already exists")
        key_text = _clean(key_id, 40)
        if key_text:
            key_row = self._key_row(state, key_text)
            if key_row is None:
                raise MeshNetError("key id not found")
            if key_row.get("revoked"):
                raise MeshNetRefused("That access key is revoked. Create a new key before adding the peer.")
            key_text = str(key_row.get("key_id"))
        now = self._now()
        peer = {
            "id": uuid.uuid4().hex[:10],
            "name": clean_name,
            "role": clean_role,
            "key_id": key_text,
            "consent": True,
            "trusted": True,
            "blocked": False,
            "revoked": False,
            "key_revoked": False,
            "quota": {"max_bundles": 10, "window_hours": 24},
            "note": _clean(note, MAX_NOTE),
            "added_at": now,
        }
        state["peers"].append(peer)
        self._save(state)
        self._log("action", "Mesh peer added with consent", f"{clean_name} ({clean_role})", {"peer_id": peer["id"]})
        return {"ok": True, "peer": copy.deepcopy(peer), "safety": _general_safety()}

    def list_peers(self) -> List[Dict[str, Any]]:
        state = self._load()
        out = []
        for peer in state["peers"]:
            row = copy.deepcopy(peer)
            row["active"] = self._peer_active(peer)
            out.append(row)
        return out

    def show_peer(self, peer_ref: Any) -> Dict[str, Any]:
        state = self._load()
        peer = self._peer_row(state, peer_ref)
        if peer is None:
            raise MeshNetError("peer not found")
        row = copy.deepcopy(peer)
        row["active"] = self._peer_active(peer)
        return row

    def revoke_peer(self, peer_ref: Any, *, reason: Any = "") -> Dict[str, Any]:
        state = self._load()
        peer = self._peer_row(state, peer_ref)
        if peer is None:
            raise MeshNetError("peer not found")
        for row in state["peers"]:
            if row.get("id") == peer["id"]:
                row["consent"] = False
                row["revoked"] = True
                row["trusted"] = False
                row["revoked_at"] = self._now()
                row["revoke_reason"] = _clean(reason, MAX_NOTE)
        routes_disabled = sum(1 for route in state["routes"] if route.get("via_peer") == peer["id"] and route.get("enabled"))
        for route in state["routes"]:
            if route.get("via_peer") == peer["id"]:
                route["enabled"] = False
                route["disabled_reason"] = "relay peer revoked"
        self._save(state)
        self._log("decision", "Mesh peer consent revoked", f"{peer['name']} revoked; routes disabled: {routes_disabled}.", {"peer_id": peer["id"]})
        return {
            "ok": True,
            "peer": copy.deepcopy(peer),
            "revoked": True,
            "routes_disabled": routes_disabled,
            "safety": _consent_safety(),
        }

    def block_peer(self, peer_ref: Any, *, reason: Any = "") -> Dict[str, Any]:
        state = self._load()
        peer = self._peer_row(state, peer_ref)
        if peer is None:
            raise MeshNetError("peer not found")
        for row in state["peers"]:
            if row.get("id") == peer["id"]:
                row["blocked"] = True
                row["trusted"] = False
                row["consent"] = False
                row["blocked_at"] = self._now()
                row["block_reason"] = _clean(reason, MAX_NOTE)
        routes_disabled = 0
        for route in state["routes"]:
            if route.get("via_peer") == peer["id"] and route.get("enabled"):
                routes_disabled += 1
            if route.get("via_peer") == peer["id"]:
                route["enabled"] = False
                route["disabled_reason"] = "relay peer blocked"
        quarantined = 0
        for bundle in state["bundles"]:
            if bundle.get("from_peer") == peer["id"] and not bundle.get("quarantined"):
                bundle["quarantined"] = True
                bundle["quarantine_reason"] = "sender peer blocked"
                quarantined += 1
        self._save(state)
        self._log("alert", "Mesh peer blocked", f"{peer['name']} blocked; quarantined bundles: {quarantined}.", {"peer_id": peer["id"]})
        return {
            "ok": True,
            "peer_id": peer["id"],
            "blocked": True,
            "routes_disabled": routes_disabled,
            "bundles_quarantined": quarantined,
            "safety": _abuse_safety(),
        }

    def unblock_peer(self, peer_ref: Any) -> Dict[str, Any]:
        state = self._load()
        peer = self._peer_row(state, peer_ref)
        if peer is None:
            raise MeshNetError("peer not found")
        for row in state["peers"]:
            if row.get("id") == peer["id"]:
                row["blocked"] = False
                row["trusted"] = False
                row["consent"] = False
        self._save(state)
        self._log("decision", "Mesh peer unblocked", f"{peer['name']} unblocked; consent stays off and quarantined bundles stay quarantined.", {"peer_id": peer["id"]})
        return {
            "ok": True,
            "peer_id": peer["id"],
            "blocked": False,
            "note": "Consent stays off and quarantined bundles stay quarantined. Ask again for consent and re-enable routes only when it is safe.",
        }

    def peer_reconsent(
        self, peer_ref: Any, *, consent: Any = False, key_id: Any = ""
    ) -> Dict[str, Any]:
        if not _as_bool(consent):
            raise MeshNetRefused(
                "Restoring peer consent needs explicit consent again. Ask the person first and pass --consent. "
                + _consent_safety()["safe_procedure"]
            )
        state = self._load()
        peer = self._peer_row(state, peer_ref)
        if peer is None:
            raise MeshNetError("peer not found")
        if peer.get("blocked"):
            raise MeshNetRefused("Unblock the peer before restoring consent.")
        key_text = _clean(key_id, 40)
        if key_text:
            key_row = self._key_row(state, key_text)
            if key_row is None:
                raise MeshNetError("key id not found")
            if key_row.get("revoked"):
                raise MeshNetRefused("That access key is revoked. Create a new key first.")
            key_text = str(key_row.get("key_id"))
        elif peer.get("key_revoked"):
            raise MeshNetRefused(
                "The peer's access key is revoked. Create a new key and pass --key-id."
            )
        now = self._now()
        for row in state["peers"]:
            if row.get("id") == peer["id"]:
                row["consent"] = True
                row["trusted"] = True
                row["revoked"] = False
                if key_text:
                    row["key_id"] = key_text
                    row["key_revoked"] = False
                row["reconsented_at"] = now
        self._save(state)
        updated = self.show_peer(peer["id"])
        self._log(
            "decision",
            "Mesh peer consent restored",
            f"{peer['name']} consented again.",
            {"peer_id": peer["id"]},
        )
        return {
            "ok": True,
            "peer": updated,
            "message": "Consent recorded again. Re-enable routes only when it is safe.",
            "safety": _consent_safety(),
        }

    def set_quota(self, peer_ref: Any, *, max_bundles: Any = 10, window_hours: Any = 24) -> Dict[str, Any]:
        max_count = _whole(max_bundles, "max bundles", 1, 100)
        hours = _whole(window_hours, "window hours", 1, 168)
        state = self._load()
        peer = self._peer_row(state, peer_ref)
        if peer is None:
            raise MeshNetError("peer not found")
        for row in state["peers"]:
            if row.get("id") == peer["id"]:
                row["quota"] = {"max_bundles": max_count, "window_hours": hours}
        self._save(state)
        self._log("action", "Mesh peer quota set", f"{peer['name']}: {max_count} bundles per {hours} h.", {"peer_id": peer["id"]})
        return {"ok": True, "peer_id": peer["id"], "quota": {"max_bundles": max_count, "window_hours": hours}}

    # -- routes -----------------------------------------------------------
    def add_route(
        self,
        destination: Any,
        *,
        via_peer: Any,
        hops: Any = 1,
        note: Any = "",
    ) -> Dict[str, Any]:
        dest = _clean(destination, MAX_NAME)
        if not dest:
            raise MeshNetError("give the route a destination name")
        state = self._load()
        if len(state["routes"]) >= MAX_ROUTES:
            raise MeshNetError(f"the route list is full ({MAX_ROUTES}); keep using existing routes")
        network = state.get("network") or {"max_hops": 4}
        hop_count = _whole(hops, "hops", 1, MAX_HOPS)
        if hop_count > int(network.get("max_hops", 4)):
            raise MeshNetError(f"hops cannot be more than the network max_hops ({network.get('max_hops', 4)})")
        peer = self._peer_row(state, via_peer)
        if peer is None:
            raise MeshNetError("relay peer not found")
        if not self._peer_active(peer):
            raise MeshNetRefused("The relay peer is not active or has not consented. " + _route_safety()["safe_procedure"])
        for route in state["routes"]:
            if str(route.get("destination", "")).casefold() == dest.casefold() and route.get("via_peer") == peer["id"]:
                raise MeshNetError("route already exists for that destination and relay peer")
        route = {
            "id": uuid.uuid4().hex[:10],
            "destination": dest,
            "via_peer": peer["id"],
            "hops": hop_count,
            "note": _clean(note, MAX_NOTE),
            "created_at": self._now(),
            "enabled": True,
            "disabled_reason": "",
        }
        state["routes"].append(route)
        self._save(state)
        self._log("action", "Mesh route added", f"{dest} via {peer['name']} ({hop_count} hops).", {"route_id": route["id"]})
        return {"ok": True, "route": copy.deepcopy(route), "active": True}

    def _route_rows(self, state: Mapping[str, Any]) -> List[Dict[str, Any]]:
        out = []
        for route in state["routes"]:
            row = copy.deepcopy(route)
            peer = next((p for p in state["peers"] if p.get("id") == route.get("via_peer")), None)
            if not route.get("enabled"):
                row["active"] = False
                row["reason_if_inactive"] = route.get("disabled_reason") or "route disabled"
            elif peer is None:
                row["active"] = False
                row["reason_if_inactive"] = "relay peer missing"
            elif not self._peer_active(peer):
                row["active"] = False
                row["reason_if_inactive"] = "relay peer is blocked, revoked or not consented"
            else:
                row["active"] = True
                row["reason_if_inactive"] = ""
            row["via_peer_name"] = peer.get("name", "") if peer else ""
            out.append(row)
        return out

    def list_routes(self) -> List[Dict[str, Any]]:
        return self._route_rows(self._load())

    def disable_route(self, route_ref: Any, *, disabled: bool = True) -> Dict[str, Any]:
        state = self._load()
        route = _find(state["routes"], route_ref)
        if route is None:
            raise MeshNetError("route not found")
        for row in state["routes"]:
            if row.get("id") == route["id"]:
                row["enabled"] = not bool(disabled)
                row["disabled_reason"] = "disabled by owner" if disabled else ""
        self._save(state)
        self._log("action", "Mesh route updated", f"Route {route['id']} {'disabled' if disabled else 'enabled'}.", {"route_id": route["id"]})
        return {"ok": True, "route_id": route["id"], "enabled": not bool(disabled)}

    # -- bundles ----------------------------------------------------------
    def quota_report(self, peer_ref: Any = "") -> Dict[str, Any]:
        """Show per-peer bundle quota use for the current window."""
        state = self._load()
        needle = _clean(peer_ref, MAX_NAME).casefold()
        rows: List[Dict[str, Any]] = []
        for peer in state["peers"]:
            if needle and needle not in (
                str(peer.get("id", "")).casefold(),
                str(peer.get("name", "")).casefold(),
            ):
                continue
            max_bundles, window_hours = self._quota_for(peer)
            recent = self._recent_bundles(state, peer)
            rows.append(
                {
                    "id": peer.get("id", ""),
                    "name": peer.get("name", ""),
                    "role": peer.get("role", ""),
                    "active": self._peer_active(peer),
                    "max_bundles": max_bundles,
                    "window_hours": window_hours,
                    "recent_bundles": recent,
                    "remaining": max(0, max_bundles - recent),
                    "at_limit": recent >= max_bundles,
                }
            )
        if needle and not rows:
            raise MeshNetError("peer not found")
        return {
            "ok": True,
            "peers": rows,
            "count": len(rows),
            "summary": {
                "peers": len(rows),
                "active_peers": sum(1 for row in rows if row["active"]),
                "at_limit": sum(1 for row in rows if row["at_limit"]),
            },
            "as_of": self._now(),
            "note": (
                "Owner-entered local quota view. OffGrid sent nothing. Quotas "
                "limit bundle floods; they do not verify message content."
            ),
            "safety": _abuse_safety(),
        }

    def _recent_bundles(self, state: Mapping[str, Any], peer: Mapping[str, Any]) -> int:
        """Count bundles sent by one peer inside its quota window."""
        _, window_hours = self._quota_for(peer)
        now_sec = self._now_seconds()
        recent = 0
        for bundle in state["bundles"]:
            if bundle.get("from_peer") != peer.get("id"):
                continue
            sent = parse_iso_stamp(bundle.get("created_at"))
            if sent is not None and 0 <= now_sec - sent <= window_hours * 3600:
                recent += 1
        return recent

    def _quota_for(self, peer: Mapping[str, Any]) -> Tuple[int, int]:
        quota = peer.get("quota") if isinstance(peer.get("quota"), Mapping) else {}
        return int(quota.get("max_bundles", 10)), int(quota.get("window_hours", 24))

    def _has_active_route(self, state: Mapping[str, Any], to_peer: Any) -> bool:
        target = _clean(to_peer, MAX_NAME).casefold()
        if not target:
            return True
        if target in ("all", "broadcast"):
            return any(self._route_active(state, route) for route in state["routes"])
        for route in state["routes"]:
            dest = str(route.get("destination", "")).casefold()
            if dest in ("all", "broadcast") or dest == target:
                if self._route_active(state, route):
                    return True
        peer = self._peer_row(state, to_peer)
        if peer is not None:
            for route in state["routes"]:
                if str(route.get("destination", "")).casefold() == str(peer.get("name", "")).casefold():
                    if self._route_active(state, route):
                        return True
            # A direct destination that is itself an active peer needs a route.
        return False

    def _route_active(self, state: Mapping[str, Any], route: Mapping[str, Any]) -> bool:
        if not route.get("enabled"):
            return False
        peer = next((p for p in state["peers"] if p.get("id") == route.get("via_peer")), None)
        return bool(peer and self._peer_active(peer))

    def publish_bundle(
        self,
        title: Any,
        body: Any,
        *,
        from_peer: Any,
        to_peer: Any = "",
        size_kb: Any = 0.0,
        key_id: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        clean_title = _clean(title, MAX_NAME)
        clean_body = _clean(body, MAX_BODY)
        if not clean_title:
            raise MeshNetError("give the bundle a title")
        if not clean_body:
            raise MeshNetError("give the bundle some body text")
        size = _number(size_kb, "size_kb", 0.0, 10000.0)
        state = self._load()
        sender = self._peer_row(state, from_peer)
        if sender is None:
            raise MeshNetError("sender peer not found")
        if not self._peer_active(sender):
            raise MeshNetRefused(
                "This peer is blocked, revoked or has not consented, so it cannot publish. "
                + _abuse_safety()["safe_procedure"]
            )
        max_bundles, window_hours = self._quota_for(sender)
        recent = self._recent_bundles(state, sender)
        if recent >= max_bundles:
            raise MeshNetRefused(
                f"Bundle quota reached for {sender['name']}: {max_bundles} bundles per {window_hours} hours. "
                + _abuse_safety()["safe_procedure"]
            )
        target = _clean(to_peer, MAX_NAME)
        if target and not self._has_active_route(state, target):
            raise MeshNetRefused(
                "No active route reaches that destination. Add a route through a consented relay peer first. "
                + _route_safety()["safe_procedure"]
            )
        key_text = _clean(key_id, 40)
        if key_text:
            key_row = self._key_row(state, key_text)
            if key_row is None or key_row.get("revoked"):
                raise MeshNetRefused("That access key is missing or revoked.")
            key_text = str(key_row.get("key_id"))
        bundle = {
            "id": uuid.uuid4().hex[:10],
            "title": clean_title,
            "body": clean_body,
            "from_peer": sender["id"],
            "from_peer_name": sender["name"],
            "to_peer": target,
            "size_kb": round(size, 2),
            "key_id": key_text,
            "note": _clean(note, MAX_NOTE),
            "created_at": self._now(),
            "quarantined": False,
            "quarantine_reason": "",
            "relays": [],
        }
        state["bundles"].append(bundle)
        if len(state["bundles"]) > MAX_BUNDLES:
            state["bundles"] = state["bundles"][-MAX_BUNDLES:]
        self._save(state)
        self._log("action", "Mesh bundle published", f"{clean_title} from {sender['name']} to {target or 'local only'}.", {"bundle_id": bundle["id"]})
        return {
            "ok": True,
            "bundle": copy.deepcopy(bundle),
            "quota": {"max_bundles": max_bundles, "window_hours": window_hours, "recent_bundles": recent + 1},
            "safety": _general_safety(),
        }

    def list_bundles(self, include_quarantined: bool = True) -> List[Dict[str, Any]]:
        state = self._load()
        rows = [copy.deepcopy(row) for row in state["bundles"]]
        if not include_quarantined:
            rows = [row for row in rows if not row.get("quarantined")]
        return rows

    def show_bundle(self, bundle_ref: Any) -> Dict[str, Any]:
        state = self._load()
        row = _find(state["bundles"], bundle_ref)
        if row is None:
            raise MeshNetError("bundle not found")
        return copy.deepcopy(row)

    def relay_bundle(self, bundle_ref: Any, *, via_peer: Any) -> Dict[str, Any]:
        state = self._load()
        bundle = _find(state["bundles"], bundle_ref)
        if bundle is None:
            raise MeshNetError("bundle not found")
        if bundle.get("quarantined"):
            raise MeshNetRefused("A quarantined bundle cannot be relayed. " + _abuse_safety()["safe_procedure"])
        peer = self._peer_row(state, via_peer)
        if peer is None:
            raise MeshNetError("relay peer not found")
        if not self._peer_active(peer):
            raise MeshNetRefused("The relay peer is blocked, revoked or has not consented. " + _route_safety()["safe_procedure"])
        if peer.get("id") == bundle.get("from_peer"):
            raise MeshNetError("the sender cannot be the relay peer for its own bundle")
        relays = bundle.get("relays") if isinstance(bundle.get("relays"), list) else []
        network = state.get("network") or {"max_hops": MAX_HOPS}
        try:
            hop_limit = max(1, min(MAX_RELAYS, int(network.get("max_hops", MAX_HOPS))))
        except (TypeError, ValueError):
            hop_limit = MAX_RELAYS
        if len(relays) >= hop_limit:
            raise MeshNetRefused("This bundle has reached the network hop limit.")
        if any(
            isinstance(relay, Mapping) and relay.get("via_peer") == peer["id"]
            for relay in relays
        ):
            raise MeshNetRefused("This peer already relayed this bundle.")
        for row in state["bundles"]:
            if row.get("id") == bundle["id"]:
                row.setdefault("relays", []).append({"via_peer": peer["id"], "via_peer_name": peer["name"], "at": self._now()})
        self._save(state)
        self._log("action", "Mesh bundle relayed", f"{bundle['title']} via {peer['name']}.", {"bundle_id": bundle["id"], "peer_id": peer["id"]})
        return {"ok": True, "bundle_id": bundle["id"], "relay": {"via_peer": peer["id"], "via_peer_name": peer["name"]}, "relay_count": len(relays)}

    @staticmethod
    def _delivery_status(bundle: Mapping[str, Any]) -> str:
        """Return the latest owner-recorded receipt status, or unconfirmed."""
        if bundle.get("quarantined"):
            return "quarantined"
        receipts = bundle.get("receipts")
        if not isinstance(receipts, list) or not receipts:
            return "unconfirmed"
        last = receipts[-1]
        if isinstance(last, Mapping) and last.get("status") in RECEIPT_STATUSES:
            return str(last["status"])
        return "unconfirmed"

    def add_receipt(
        self,
        bundle_ref: Any,
        peer_ref: Any,
        *,
        status: Any = "delivered",
        note: Any = "",
    ) -> Dict[str, Any]:
        status_text = _clean(status, 20).lower() or "delivered"
        if status_text not in RECEIPT_STATUSES:
            raise MeshNetError("receipt status must be one of: " + ", ".join(RECEIPT_STATUSES))
        state = self._load()
        bundle = _find(state["bundles"], bundle_ref)
        if bundle is None:
            raise MeshNetError("bundle not found")
        if bundle.get("quarantined"):
            raise MeshNetRefused(
                "A quarantined bundle cannot get a delivery receipt. "
                + _abuse_safety()["safe_procedure"],
                safety=_abuse_safety(),
            )
        if not _clean(bundle.get("to_peer"), MAX_NAME):
            raise MeshNetError("this bundle is local only and has no destination")
        peer = self._peer_row(state, peer_ref)
        if peer is None:
            raise MeshNetError("peer not found")
        if status_text == "delivered" and not self._peer_active(peer):
            raise MeshNetRefused(
                "Only an active consented peer can confirm delivery. "
                + _route_safety()["safe_procedure"],
                safety=_route_safety(),
            )
        for row in state["bundles"]:
            if row.get("id") != bundle["id"]:
                continue
            receipts = row.get("receipts") if isinstance(row.get("receipts"), list) else []
            if len(receipts) >= MAX_RECEIPTS_PER_BUNDLE:
                raise MeshNetError(
                    f"this bundle already has the maximum {MAX_RECEIPTS_PER_BUNDLE} delivery receipts"
                )
            receipt = {
                "id": uuid.uuid4().hex[:10],
                "via_peer": peer["id"],
                "via_peer_name": peer["name"],
                "status": status_text,
                "note": _clean(note, MAX_NOTE),
                "at": self._now(),
            }
            receipts.append(receipt)
            row["receipts"] = receipts
            break
        delivery = status_text
        self._save(state)
        self._log(
            "action",
            "Mesh delivery receipt recorded",
            f"{bundle['title']} via {peer['name']}: {status_text} (owner-entered).",
            {"bundle_id": bundle["id"], "peer_id": peer["id"], "status": status_text},
        )
        return {
            "ok": True,
            "bundle_id": bundle["id"],
            "receipt": copy.deepcopy(receipt),
            "delivery_status": delivery,
            "note": (
                "Owner-entered receipt only. OffGrid did not send the bundle or "
                "verify delivery."
            ),
            "safety": _general_safety(),
        }

    def quarantine_bundle(self, bundle_ref: Any, *, reason: Any = "") -> Dict[str, Any]:
        state = self._load()
        bundle = _find(state["bundles"], bundle_ref)
        if bundle is None:
            raise MeshNetError("bundle not found")
        for row in state["bundles"]:
            if row.get("id") == bundle["id"]:
                row["quarantined"] = True
                row["quarantine_reason"] = _clean(reason, MAX_NOTE) or "quarantined by owner"
        self._save(state)
        self._log("decision", "Mesh bundle quarantined", f"{bundle['title']} quarantined; not deleted.", {"bundle_id": bundle["id"]})
        return {"ok": True, "bundle_id": bundle["id"], "quarantined": True, "safety": _abuse_safety()}

    def unquarantine_bundle(self, bundle_ref: Any) -> Dict[str, Any]:
        state = self._load()
        bundle = _find(state["bundles"], bundle_ref)
        if bundle is None:
            raise MeshNetError("bundle not found")
        for row in state["bundles"]:
            if row.get("id") == bundle["id"]:
                row["quarantined"] = False
                row["quarantine_reason"] = ""
        self._save(state)
        self._log("decision", "Mesh bundle unquarantined by owner", bundle.get("title", ""), {"bundle_id": bundle["id"]})
        return {"ok": True, "bundle_id": bundle["id"], "quarantined": False}

    def failover_report(self, destination: Any = "") -> Dict[str, Any]:
        """Show active and inactive routes plus bundles that have no active route."""
        state = self._load()
        target = _clean(destination, MAX_NAME).casefold()
        bundle_filter = "" if target in ("all", "broadcast") else target
        routes = self._route_rows(state)

        def route_matches(route: Mapping[str, Any]) -> bool:
            if not bundle_filter:
                return True
            dest = str(route.get("destination", "")).casefold()
            return dest == bundle_filter or dest in ("all", "broadcast")

        active_routes = [
            {
                "id": row.get("id", ""),
                "destination": row.get("destination", ""),
                "via_peer": row.get("via_peer", ""),
                "via_peer_name": row.get("via_peer_name", ""),
                "hops": row.get("hops", 1),
            }
            for row in routes
            if row.get("active") and route_matches(row)
        ]
        inactive_routes = [
            {
                "id": row.get("id", ""),
                "destination": row.get("destination", ""),
                "via_peer": row.get("via_peer", ""),
                "via_peer_name": row.get("via_peer_name", ""),
                "hops": row.get("hops", 1),
                "reason_if_inactive": row.get("reason_if_inactive", ""),
            }
            for row in routes
            if not row.get("active") and route_matches(row)
        ]
        active_peers = [
            {"id": row.get("id", ""), "name": row.get("name", ""), "role": row.get("role", "")}
            for row in state["peers"]
            if self._peer_active(row)
        ]
        stuck_bundles: List[Dict[str, Any]] = []
        for bundle in state["bundles"]:
            if bundle.get("quarantined"):
                continue
            to_peer = _clean(bundle.get("to_peer"), MAX_NAME)
            if not to_peer or (bundle_filter and to_peer.casefold() != bundle_filter):
                continue
            delivery = self._delivery_status(bundle)
            if delivery == "delivered":
                continue
            if self._has_active_route(state, to_peer):
                continue
            stuck_bundles.append(
                {
                    "id": bundle.get("id", ""),
                    "title": bundle.get("title", ""),
                    "to_peer": to_peer,
                    "created_at": bundle.get("created_at", ""),
                    "delivery_status": delivery,
                }
            )
        return {
            "ok": True,
            "destination": target,
            "active_routes": active_routes,
            "inactive_routes": inactive_routes,
            "active_peers": active_peers,
            "stuck_bundles": stuck_bundles,
            "summary": {
                "active_routes": len(active_routes),
                "inactive_routes": len(inactive_routes),
                "active_peers": len(active_peers),
                "stuck_bundles": len(stuck_bundles),
            },
            "message": (
                "OffGrid does not reroute automatically. Add a new route through "
                "an active consented peer or wait for consent again. Keep "
                "failed bundles and receipts; nothing was deleted."
            ),
            "note": "Failover report is local only. OffGrid sent nothing.",
            "safety": _route_safety(),
        }

    # -- abuse reports ----------------------------------------------------
    def report_add(
        self,
        target: Any,
        reporter: Any,
        reason: Any,
        *,
        category: Any = "other",
    ) -> Dict[str, Any]:
        state = self._load()
        target_text = _clean(target, 80)
        reporter_text = _clean(reporter, MAX_NAME)
        reason_text = _clean(reason, MAX_TEXT)
        if not target_text or not reporter_text or not reason_text:
            raise MeshNetError("target, reporter and reason are required")
        clean_category = _clean(category, 20).lower() or "other"
        if clean_category not in CATEGORIES:
            raise MeshNetError("category must be one of: " + ", ".join(CATEGORIES))
        target_kind = ""
        bundle = _find(state["bundles"], target_text)
        peer = _find(state["peers"], target_text)
        if bundle is not None:
            target_kind = "bundle"
            target_id = bundle["id"]
        elif peer is not None:
            target_kind = "peer"
            target_id = peer["id"]
        else:
            raise MeshNetError("report target not found as a bundle or peer")
        report = {
            "id": uuid.uuid4().hex[:10],
            "target_kind": target_kind,
            "target_id": target_id,
            "reporter": reporter_text,
            "reason": reason_text,
            "category": clean_category,
            "created_at": self._now(),
            "status": "open",
        }
        state["reports"].append(report)
        if len(state["reports"]) > MAX_REPORTS:
            state["reports"] = state["reports"][-MAX_REPORTS:]
        self._save(state)
        self._log("alert", "Mesh abuse report recorded", f"{target_kind} {target_id}: {clean_category}.", {"report_id": report["id"]})
        severe = clean_category in ("malware", "phishing", "illegal")
        suggested = "Block the sender peer and quarantine the bundle. Do not forward suspect content."
        if severe:
            suggested += " Report to CISA and local authorities as appropriate; for immediate danger call local emergency services."
        return {
            "ok": True,
            "report": copy.deepcopy(report),
            "suggested_action": suggested,
            "note": "The report is recorded locally. OffGrid does not delete bundles, auto-block peers or contact anyone for you.",
            "safety": _abuse_safety(),
        }

    def list_reports(self) -> List[Dict[str, Any]]:
        state = self._load()
        return list(reversed([copy.deepcopy(row) for row in state["reports"]]))

    def abuse_summary(self) -> Dict[str, Any]:
        state = self._load()
        return {
            "open_reports": sum(1 for row in state["reports"] if row.get("status") == "open"),
            "reports_total": len(state["reports"]),
            "blocked_peers": sum(1 for row in state["peers"] if row.get("blocked")),
            "revoked_peers": sum(1 for row in state["peers"] if row.get("revoked")),
            "quarantined_bundles": sum(1 for row in state["bundles"] if row.get("quarantined")),
            "limits": "Reports and blocks are owner actions. OffGrid does not contact anyone or delete records.",
        }

    # -- integration and status ------------------------------------------
    def _convoy_integration(self) -> Dict[str, Any]:
        try:
            from .field_convoy import Convoy, ConvoyError

            pairing = Convoy(self.root, clock=self.clock).radio_pairing()
            convoy = pairing.get("convoy") if isinstance(pairing, Mapping) else None
            if isinstance(convoy, Mapping):
                members = convoy.get("members") if isinstance(convoy.get("members"), Mapping) else {}
                # Never expose the channel key.  Only count members.
                return {
                    "paired": True,
                    "convoy_name": str(convoy.get("name") or ""),
                    "channel": str(convoy.get("channel") or ""),
                    "channel_key": "[hidden]",
                    "member_count": len(members),
                    "note": "Convoy pairing exists for local radio tests. OffGrid still has no internet gateway.",
                }
        except (ImportError, ConvoyError, OSError, KeyError, TypeError, ValueError):
            pass
        except Exception:  # noqa: BLE001 - status must still work without a radio kit
            pass
        return {
            "paired": False,
            "note": "No convoy radio pairing yet. Mesh Internet works locally without it.",
        }

    def status(self) -> Dict[str, Any]:
        state = self._load()
        network = state.get("network")
        return {
            "ok": True,
            "configured": bool(network),
            "network": copy.deepcopy(network),
            "counts": {
                "keys": len(state["keys"]),
                "peers": len(state["peers"]),
                "active_peers": sum(1 for row in state["peers"] if self._peer_active(row)),
                "routes": len(state["routes"]),
                "active_routes": sum(1 for row in state["routes"] if self._route_active(state, row)),
                "bundles": len(state["bundles"]),
                "receipts": sum(
                    len(row.get("receipts") or [])
                    for row in state["bundles"]
                    if isinstance(row.get("receipts"), list)
                ),
                "delivered_bundles": sum(
                    1 for row in state["bundles"] if self._delivery_status(row) == "delivered"
                ),
                "failed_bundles": sum(
                    1 for row in state["bundles"] if self._delivery_status(row) == "failed"
                ),
                "reports": len(state["reports"]),
            },
            "abuse": self.abuse_summary(),
            "integration": self._convoy_integration(),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": _general_safety(),
        }

    def safety(self) -> Dict[str, Any]:
        block = _general_safety()
        block["consent"] = _consent_safety()
        block["route"] = _route_safety()
        block["abuse"] = _abuse_safety()
        block["limits"] = LIMITS
        block["privacy_note"] = PRIVACY_NOTE
        return block

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    # -- formatting -------------------------------------------------------
    def format_status(self, data: Mapping[str, Any]) -> str:
        network = data.get("network") or {}
        counts = data.get("counts") or {}
        integration = data.get("integration") or {}
        lines = ["Mesh Internet From Nothing"]
        if network:
            lines.append(
                f"Network: {network.get('name', '')} [{network.get('id', '')}] mode={network.get('mode', '')} max_hops={network.get('max_hops', '')}"
            )
        else:
            lines.append("Network: not configured yet. Run: offgrid mesh-internet configure \"Neighborhood mesh\"")
        lines.append(
            f"Peers: {counts.get('peers', 0)} ({counts.get('active_peers', 0)} active); routes: {counts.get('routes', 0)} "
            f"({counts.get('active_routes', 0)} active); bundles: {counts.get('bundles', 0)}; keys: {counts.get('keys', 0)}"
        )
        if integration.get("paired"):
            lines.append(
                f"Convoy radio: paired with {integration.get('convoy_name', '')} on {integration.get('channel', '')} "
                f"({integration.get('member_count', 0)} members); channel_key [hidden]."
            )
        else:
            lines.append("Convoy radio: not paired. " + str(integration.get("note", "")))
        lines.append("Limits: " + LIMITS)
        return "\n".join(lines)

    def format_quota_report(self, data: Mapping[str, Any]) -> str:
        summary = data.get("summary") or {}
        lines = [
            f"Mesh peer quota report: {summary.get('peers', 0)} peer(s), "
            f"{summary.get('active_peers', 0)} active, {summary.get('at_limit', 0)} at limit."
        ]
        if not data.get("peers"):
            lines.append("No peers match.")
        for row in data.get("peers") or []:
            lines.append(
                f"- {row.get('name', '')} [{row.get('id', '')}] role={row.get('role', '')} "
                f"active={'yes' if row.get('active') else 'no'} "
                f"recent={row.get('recent_bundles', 0)}/{row.get('max_bundles', 0)} "
                f"per {row.get('window_hours', 0)} h; remaining={row.get('remaining', 0)}"
                + (" AT LIMIT" if row.get("at_limit") else "")
            )
        lines.append(str(data.get("note", "")))
        safety_text = _safety_text(data.get("safety") or {})
        if safety_text:
            lines.append(safety_text)
        return "\n".join(lines)

    def format_peer(self, row: Mapping[str, Any]) -> str:
        return (
            f"Peer {row.get('name', '')} [{row.get('id', '')}] role={row.get('role', '')} "
            f"active={'yes' if row.get('active', self._peer_active(row)) else 'no'} "
            f"blocked={'yes' if row.get('blocked') else 'no'} revoked={'yes' if row.get('revoked') else 'no'} "
            f"quota={row.get('quota', {}).get('max_bundles', '')}/{row.get('quota', {}).get('window_hours', '')}h"
        )

    def format_route(self, row: Mapping[str, Any]) -> str:
        status = "active" if row.get("active") else "inactive: " + str(row.get("reason_if_inactive", "disabled"))
        return (
            f"Route {row.get('destination', '')} via {row.get('via_peer_name', row.get('via_peer', ''))} "
            f"[{row.get('id', '')}] hops={row.get('hops', 1)} {status}"
        )

    def format_bundle(self, row: Mapping[str, Any]) -> str:
        lines = [
            f"Bundle {row.get('title', '')} [{row.get('id', '')}] from {row.get('from_peer_name', row.get('from_peer', ''))} "
            f"to {row.get('to_peer', '') or 'local only'} at {row.get('created_at', '')}",
            f"  Quarantined: {'yes' if row.get('quarantined') else 'no'}; relays: {len(row.get('relays') or [])}; "
            f"delivery: {self._delivery_status(row)} (owner-entered receipts: {len(row.get('receipts') or [])})",
            f"  {row.get('body', '')}",
        ]
        if row.get("quarantined"):
            lines.append("  Do not forward this bundle. Safety: " + _abuse_safety()["safe_procedure"])
        return "\n".join(lines)

    def format_failover(self, data: Mapping[str, Any]) -> str:
        summary = data.get("summary") or {}
        lines = [
            "Mesh route failover report"
            + (f" for {data.get('destination')}" if data.get("destination") else "")
            + ": "
            f"{summary.get('active_routes', 0)} active route(s), "
            f"{summary.get('inactive_routes', 0)} inactive route(s), "
            f"{summary.get('active_peers', 0)} active peer(s), "
            f"{summary.get('stuck_bundles', 0)} stuck bundle(s)."
        ]
        for row in data.get("active_routes") or []:
            lines.append(
                f"  Active route: {row.get('destination', '')} via {row.get('via_peer_name', row.get('via_peer', ''))} "
                f"[{row.get('id', '')}] hops={row.get('hops', 1)}"
            )
        for row in data.get("inactive_routes") or []:
            lines.append(
                f"  Inactive route: {row.get('destination', '')} via {row.get('via_peer_name', row.get('via_peer', ''))} "
                f"[{row.get('id', '')}]: {row.get('reason_if_inactive', 'inactive')}"
            )
        for row in data.get("active_peers") or []:
            lines.append(f"  Active peer: {row.get('name', '')} [{row.get('id', '')}] role={row.get('role', '')}")
        for row in data.get("stuck_bundles") or []:
            lines.append(
                f"  Stuck bundle: {row.get('title', '')} [{row.get('id', '')}] to {row.get('to_peer', '')} "
                f"delivery={row.get('delivery_status', 'unconfirmed')}"
            )
        lines.append(str(data.get("message", "")))
        lines.append(str(data.get("note", "")))
        safety_text = _safety_text(data.get("safety") or {})
        if safety_text:
            lines.append(safety_text)
        return "\n".join(lines)


def _safety_text(block: Mapping[str, Any]) -> str:
    return format_safety_text(block)


# -- CLI ------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=(
            "configure", "status", "key-create", "key-list", "key-verify", "key-revoke",
            "peer-add", "peer-list", "peer-show", "peer-revoke", "peer-reconsent", "peer-block", "peer-unblock",
            "quota-set", "quota-report", "route-add", "route-list", "route-disable", "failover",
            "bundle-publish", "bundle-list", "bundle-show", "relay-bundle", "receipt-add",
            "bundle-quarantine", "bundle-unquarantine", "report-add", "reports",
            "safety", "sources",
        ),
        help="mesh action (default: status)",
    )
    parser.add_argument("value", nargs="?", default="", help="name, id, title or target")
    parser.add_argument("--network", default="", help="network name")
    parser.add_argument("--name", default="", help="network, key label, peer name or destination")
    parser.add_argument("--mode", default="store_and_forward", help="network mode: store_and_forward, local_library or relay_plan")
    parser.add_argument("--max-hops", type=int, default=4, help="network maximum hops (default 4)")
    parser.add_argument("--label", default="", help="key label")
    parser.add_argument("--key", default="", help="access key for verify (use env/file in real use; kept out of state)")
    parser.add_argument("--key-id", default="", help="local key id")
    parser.add_argument("--role", default="reader", help="peer role: reader, source or relay")
    parser.add_argument("--peer", default="", help="peer id or name")
    parser.add_argument("--via", default="", help="relay peer id or name")
    parser.add_argument("--to", default="", help="destination peer or name")
    parser.add_argument("--hops", type=int, default=1, help="route hops (default 1)")
    parser.add_argument("--destination", default="", help="route destination name")
    parser.add_argument("--route", default="", help="route id or destination")
    parser.add_argument("--title", default="", help="bundle title")
    parser.add_argument("--body", default="", help="bundle body text")
    parser.add_argument("--size-kb", type=float, default=0.0, help="bundle size in KB")
    parser.add_argument("--max-bundles", type=int, default=10, help="bundle quota count (default 10)")
    parser.add_argument("--window-hours", type=int, default=24, help="quota window hours (default 24)")
    parser.add_argument("--reporter", default="", help="who is reporting")
    parser.add_argument("--reason", default="", help="reason for a report, block or revoke")
    parser.add_argument("--category", default="other", help="report category: spam, harassment, malware, phishing, illegal or other")
    parser.add_argument("--status", default="delivered", help="receipt status: delivered or failed")
    parser.add_argument("--bundle", default="", help="bundle id or title")
    parser.add_argument("--consent", action="store_true", help="explicit peer consent")
    parser.add_argument("--undo", action="store_true", help="re-enable a disabled route")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="JSON output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default .)")


def _print_json(data: Any) -> None:
    print(json.dumps(data, indent=2, sort_keys=True))


def handle_cli(args: argparse.Namespace) -> int:
    try:
        net = MeshNet(Path(args.workspace), clock=getattr(args, "clock", None))
        action = str(getattr(args, "action", "status") or "status").lower()
        value = str(getattr(args, "value", "") or "").strip()
        peer_ref = str(getattr(args, "peer", "") or "").strip() or value
        via_ref = str(getattr(args, "via", "") or "").strip()
        to_ref = str(getattr(args, "to", "") or "").strip()
        bundle_ref = str(getattr(args, "bundle", "") or "").strip() or value
        route_ref = str(getattr(args, "route", "") or "").strip() or value

        def emit(data: Any, text: str, code: int = 0) -> int:
            if getattr(args, "json", False):
                _print_json(data)
            else:
                print(text)
            return code

        if action == "configure":
            name = str(getattr(args, "network", "") or "").strip() or value or str(getattr(args, "name", "")).strip()
            data = net.configure(name, mode=getattr(args, "mode", "store_and_forward"), max_hops=getattr(args, "max_hops", 4))
            row = data["network"]
            return emit(data, f"Mesh network {row['name']} [{row['id']}] configured. Mode: {row['mode']}; max hops: {row['max_hops']}.\nLimits: {LIMITS}")
        if action == "status":
            data = net.status()
            return emit(data, net.format_status(data))
        if action == "key-create":
            label = str(getattr(args, "label", "") or "").strip() or str(getattr(args, "name", "")).strip() or value
            key_id = str(getattr(args, "key_id", "") or "").strip()
            data = net.create_key(label, key_id=key_id)
            return emit(data, f"Key {data['key_id']} created.\nAccess key: {data['access_key']}\n{data['notice']}")
        if action == "key-list":
            rows = net.list_keys()
            return emit({"ok": True, "keys": rows}, "\n".join(f"{r['key_id']}  {r['label']}  revoked={'yes' if r['revoked'] else 'no'}" for r in rows) or "No keys yet.")
        if action == "key-verify":
            key_id = str(getattr(args, "key_id", "") or "").strip() or value
            access_key = str(getattr(args, "key", "") or "").strip()
            ok = net.verify_key(key_id, access_key)
            data = {"ok": ok, "key_id": key_id, "verified": ok}
            return emit(data, "Key matches." if ok else "Key does not match or is revoked.", 0 if ok else 1)
        if action == "key-revoke":
            key_id = str(getattr(args, "key_id", "") or "").strip() or value
            data = net.revoke_key(key_id)
            return emit(data, f"Key {data['key_id']} revoked. Peers unlinked: {data['peers_unlinked']}.")
        if action == "peer-add":
            name = str(getattr(args, "name", "") or "").strip() or value
            key_id = str(getattr(args, "key_id", "") or "").strip()
            data = net.add_peer(name, role=getattr(args, "role", "reader"), key_id=key_id, consent=bool(getattr(args, "consent", False)), note=getattr(args, "note", ""))
            return emit(data, net.format_peer(data["peer"]) + "\nConsent recorded. Revoke at any time with peer-revoke.")
        if action == "peer-list":
            rows = net.list_peers()
            return emit({"ok": True, "peers": rows}, "\n".join(net.format_peer(r) for r in rows) or "No peers yet.")
        if action == "peer-show":
            row = net.show_peer(peer_ref)
            return emit({"ok": True, "peer": row}, net.format_peer(row))
        if action == "peer-revoke":
            data = net.revoke_peer(peer_ref, reason=getattr(args, "reason", ""))
            return emit(data, f"Peer consent revoked. Routes disabled: {data['routes_disabled']}.")
        if action == "peer-reconsent":
            key_id = str(getattr(args, "key_id", "") or "").strip()
            data = net.peer_reconsent(
                peer_ref,
                consent=bool(getattr(args, "consent", False)),
                key_id=key_id,
            )
            return emit(data, data["message"])
        if action == "peer-block":
            data = net.block_peer(peer_ref, reason=getattr(args, "reason", ""))
            return emit(data, f"Peer blocked. Routes disabled: {data['routes_disabled']}; bundles quarantined: {data['bundles_quarantined']}.")
        if action == "peer-unblock":
            data = net.unblock_peer(peer_ref)
            return emit(data, "Peer unblocked. " + data["note"])
        if action == "quota-set":
            data = net.set_quota(peer_ref, max_bundles=getattr(args, "max_bundles", 10), window_hours=getattr(args, "window_hours", 24))
            return emit(data, f"Quota set: {data['quota']['max_bundles']} bundles per {data['quota']['window_hours']} hours.")
        if action == "quota-report":
            ref = peer_ref or value
            data = net.quota_report(ref)
            return emit(data, net.format_quota_report(data))
        if action == "route-add":
            dest = str(getattr(args, "destination", "") or "").strip() or str(getattr(args, "name", "")).strip() or value
            data = net.add_route(dest, via_peer=via_ref or peer_ref, hops=getattr(args, "hops", 1), note=getattr(args, "note", ""))
            return emit(data, net.format_route({**data["route"], "active": True, "via_peer_name": (net.show_peer(via_ref or peer_ref).get("name", ""))}))
        if action == "route-list":
            rows = net.list_routes()
            return emit({"ok": True, "routes": rows}, "\n".join(net.format_route(r) for r in rows) or "No routes yet.")
        if action == "route-disable":
            data = net.disable_route(route_ref, disabled=not bool(getattr(args, "undo", False)))
            return emit(data, f"Route {data['route_id']} {'enabled' if data['enabled'] else 'disabled'}.")
        if action == "bundle-publish":
            title = str(getattr(args, "title", "") or "").strip() or value
            sender = str(getattr(args, "from_peer", "") or "") if hasattr(args, "from_peer") else ""
            sender = sender or peer_ref
            data = net.publish_bundle(title, getattr(args, "body", ""), from_peer=sender, to_peer=to_ref, size_kb=getattr(args, "size_kb", 0.0), key_id=getattr(args, "key_id", ""), note=getattr(args, "note", ""))
            return emit(data, net.format_bundle(data["bundle"]) + f"\nQuota: {data['quota']['recent_bundles']}/{data['quota']['max_bundles']} in {data['quota']['window_hours']} h.")
        if action == "bundle-list":
            rows = net.list_bundles()
            return emit({"ok": True, "bundles": rows}, "\n\n".join(net.format_bundle(r) for r in rows) or "No bundles yet.")
        if action == "bundle-show":
            row = net.show_bundle(bundle_ref)
            return emit({"ok": True, "bundle": row}, net.format_bundle(row))
        if action == "relay-bundle":
            data = net.relay_bundle(bundle_ref, via_peer=via_ref or peer_ref)
            return emit(data, f"Bundle {data['bundle_id']} relayed via {data['relay']['via_peer_name']} (relay {data['relay_count']}).")
        if action == "receipt-add":
            receipt_bundle = str(getattr(args, "bundle", "") or "").strip() or value
            receipt_peer = str(getattr(args, "peer", "") or "").strip()
            if not receipt_bundle or not receipt_peer:
                raise MeshNetError("receipt-add needs a bundle and a peer")
            data = net.add_receipt(
                receipt_bundle,
                receipt_peer,
                status=getattr(args, "status", "delivered"),
                note=getattr(args, "note", ""),
            )
            receipt = data["receipt"]
            text = (
                f"Receipt {receipt['id']} recorded for bundle {data['bundle_id']} via {receipt['via_peer_name']}: "
                f"{receipt['status']} (delivery: {data['delivery_status']}).\n{data['note']}"
            )
            safety_text = _safety_text(data.get("safety") or {})
            if safety_text:
                text += "\n" + safety_text
            return emit(data, text)
        if action == "failover":
            dest = str(getattr(args, "destination", "") or "").strip() or str(getattr(args, "name", "")).strip() or value
            data = net.failover_report(dest)
            return emit(data, net.format_failover(data))
        if action == "bundle-quarantine":
            data = net.quarantine_bundle(bundle_ref, reason=getattr(args, "reason", ""))
            return emit(data, f"Bundle {data['bundle_id']} quarantined. It is kept but cannot be relayed.")
        if action == "bundle-unquarantine":
            data = net.unquarantine_bundle(bundle_ref)
            return emit(data, f"Bundle {data['bundle_id']} unquarantined by owner.")
        if action == "report-add":
            target = str(getattr(args, "bundle", "") or "").strip() or value or peer_ref
            reporter = str(getattr(args, "reporter", "") or "").strip()
            reason = str(getattr(args, "reason", "") or "").strip()
            data = net.report_add(target, reporter, reason, category=getattr(args, "category", "other"))
            return emit(data, f"Report {data['report']['id']} recorded ({data['report']['category']}).\n{data['suggested_action']}\n{data['note']}")
        if action == "reports":
            rows = net.list_reports()
            return emit({"ok": True, "reports": rows, "abuse": net.abuse_summary()}, "\n".join(f"{r['id']}  {r['created_at']}  {r['category']}  {r['target_kind']}:{r['target_id']}  by {r['reporter']}: {r['reason']}" for r in rows) or "No reports yet.")
        if action == "safety":
            return emit({"ok": True, "safety": net.safety()}, json.dumps(net.safety(), indent=2, sort_keys=True))
        if action == "sources":
            rows = net.sources()
            return emit({"ok": True, "sources": rows}, "\n".join(f"{r['id']}: {r['publisher']}, {r['title']} ({r['url']})" for r in rows))
        raise MeshNetError("unknown action")
    except MeshNetRefused as exc:
        safety = getattr(exc, "safety", None) or _abuse_safety()
        if getattr(args, "json", False):
            _print_json({"ok": False, "refused": True, "error": str(exc), "safety": safety})
        else:
            print("Refused: " + str(exc))
        return 1
    except (MeshNetError, OSError) as exc:
        if getattr(args, "json", False):
            _print_json({"ok": False, "error": str(exc)})
        else:
            print("Error: " + str(exc))
        return 2


__all__ = [
    "LIMITS",
    "MeshNet",
    "MeshNetError",
    "MeshNetRefused",
    "PRIVACY_NOTE",
    "SCHEMA_VERSION",
    "add_arguments",
    "handle_cli",
]


if __name__ == "__main__":
    _parser = argparse.ArgumentParser(description="Mesh Internet From Nothing local mesh planner")
    add_arguments(_parser)
    raise SystemExit(handle_cli(_parser.parse_args()))
