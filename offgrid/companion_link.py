"""Companion link: QR pairing, WireGuard-class tunnel plan, sealed relay packets.

This module closes the gap between the local companion page and a personal
phone that leaves the house:

* **QR link pairing** creates a one-time code and a small QR payload with the
  hub's X25519 public key.  The phone generates its own key pair and claims
  the code; both sides derive the same sealed-packet key with X25519 and
  HKDF-SHA256.  The raw code is never stored.
* **WireGuard-class tunnel plan** writes real WireGuard config files for the
  home hub, a relay host and the phone using Curve25519 keys.  The hub and the
  phone both dial out to the relay with ``PersistentKeepalive = 25``.  The hub
  config has no ``ListenPort``, so Starlink CGNAT needs no port forwarding.
  The phone config routes only the tunnel subnet and the home LAN subnet
  through the tunnel (split tunnel): ordinary internet traffic stays on the
  phone's own connection and local traffic stays on the LAN.
* **Sealed relay packets** carry alerts, short messages and the nightly
  report summary as ChaCha20 + HMAC-SHA256 ciphertext (encrypt-then-MAC).
  Every packet is capped to a tiny byte budget and video is never queued.
* **Path state** tracks the phone's reports: home Wi-Fi first, then the
  encrypted relay, then offline with bounded reconnect backoff.  When the
  Starlink WAN drops and the phone is still on the home Wi-Fi, the companion
  stays local.
* **Personal phone rule**: the companion never locks the screen, never turns
  on Wall lock or kiosk mode and never changes phone settings.

Honest limits: OffGrid does not run a WireGuard implementation, does not
install WireGuard, does not host a public relay and does not test carrier,
Starlink or real phone behaviour.  Config files and keys are real and can be
imported into a WireGuard app; the state machine uses the phone's reports.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import math
import os
import re
import secrets
import struct
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from . import private
from .companion_relay import (
    ENVELOPE_TTL_SECONDS,
    RelayClient,
    RelayClientError,
    mailbox_for_push_key,
    validate_relay_url,
)
from .path_safety import is_link_like
from .private_state import (
    iso_stamp,
    parse_iso_stamp,
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid"
STATE_FILENAME = "companion-link.json"
KEY_DIRECTORY = "companion-link"
KEYS_FILENAME = "keys.json"
OUTBOX_FILENAME = "companion-relay-outbox.json"
SCHEMA_VERSION = 1
PAIR_TTL = 10 * 60
PAIR_PREFIX = "offgrid-link:"
TUNNEL_SUBNET = "10.77.0.0/24"
TUNNEL_IPS = {"relay": "10.77.0.1", "hub": "10.77.0.2", "phone": "10.77.0.3"}
DEFAULT_RELAY_PORT = 51820
PERSISTENT_KEEPALIVE = 25
DEFAULT_LAN_CIDRS = ("192.168.1.0/24",)
WAN_MODES = ("unlimited", "metered")
WAN_LABELS = {
    "unlimited": "Starlink Residential (unlimited WAN)",
    "metered": "Starlink Mini (metered WAN)",
}
MAX_ALERT_BYTES = 768
MAX_MESSAGE_BYTES = 512
MAX_REPORT_BYTES = 768
MAX_ACK_BYTES = 192
PACKET_LIMITS = {
    "alert": MAX_ALERT_BYTES,
    "message": MAX_MESSAGE_BYTES,
    "report_summary": MAX_REPORT_BYTES,
    "ack": MAX_ACK_BYTES,
}
MAX_OUTBOX = 64
RELAY_TIMEOUT = 8.0
RECONNECT_BASE = 1.0
RECONNECT_MAX = 60.0
RECONNECT_HISTORY = 20
MAX_HISTORY_ENTRIES = 20
PATHS = ("unknown", "lan", "relay", "offline")
PATH_LABELS = {
    "unknown": "Not checked",
    "lan": "Home Wi-Fi (local)",
    "relay": "Encrypted tunnel through relay",
    "offline": "Offline",
}
PERSONAL_PHONE_POLICY = (
    "The companion is a normal app on your personal phone. It never locks the "
    "screen, never takes over the display, never turns on Wall lock or kiosk "
    "mode, and never changes phone settings."
)
PERSONAL_PHONE_REFUSED_ACTIONS = (
    "kiosk",
    "wall_lock",
    "wall-lock",
    "lock_screen",
    "fullscreen",
    "pin_lock",
)
LINK_NOTE = (
    "The companion prefers the home Wi-Fi when the phone is there. Away from "
    "home it can use the encrypted tunnel through a relay. OffGrid tracks the "
    "phone's reports and does not claim a tunnel is up without one."
)
TUNNEL_NOTE = (
    "WireGuard-class tunnel: both the hub and the phone dial out to the relay, "
    "so Starlink CGNAT needs no port forwarding. OffGrid prepares the config; "
    "it does not install WireGuard or prove the tunnel state."
)
RELAY_NOTE = (
    "Sealed alerts and short messages go to the relay as ciphertext only. "
    "The relay cannot read them. Delivery to the phone is not confirmed."
)
WAN_NOTE = (
    "Own router is the LAN core. Starlink is only the WAN. Alerts are small "
    "sealed packets, video loads only when you ask, and local traffic never "
    "leaves the LAN."
)
VIDEO_NOTE = (
    "Video stays on demand. OffGrid never queues video in the alert relay; it "
    "loads only when you ask."
)
PAIR_NOTE = (
    "Show this one-time link pairing QR on the computer and scan it on the "
    "phone while the phone is on the home Wi-Fi. The code is single use and "
    "expires in about 10 minutes."
)

SEALED_MAGIC = b"OGL1"
NONCE_LEN = 12
TAG_LEN = 32
_P = (1 << 255) - 19
_A24 = 121665
_BASE_POINT = b"\x09" + b"\x00" * 31
_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$"
)


class CompanionLinkError(ValueError):
    """A companion link request that the page can explain."""


# ---------------------------------------------------------------------------
# Crypto: X25519 (RFC 7748), HKDF-SHA256, ChaCha20 + HMAC-SHA256
# ---------------------------------------------------------------------------


def x25519(private_key: bytes, u_coordinate: bytes) -> bytes:
    """Return the X25519 scalar multiplication result (RFC 7748)."""
    if len(private_key) != 32 or len(u_coordinate) != 32:
        raise CompanionLinkError("X25519 keys must be 32 bytes")
    scalar = bytearray(private_key)
    scalar[0] &= 248
    scalar[31] &= 127
    scalar[31] |= 64
    point = bytearray(u_coordinate)
    point[31] &= 127
    x_1 = int.from_bytes(point, "little")
    x_2, z_2 = 1, 0
    x_3, z_3 = x_1, 1
    swap = 0
    for bit in range(254, -1, -1):
        k_t = (scalar[bit >> 3] >> (bit & 7)) & 1
        swap ^= k_t
        if swap:
            x_2, x_3 = x_3, x_2
            z_2, z_3 = z_3, z_2
        swap = k_t
        a = (x_2 + z_2) % _P
        aa = (a * a) % _P
        b = (x_2 - z_2) % _P
        bb = (b * b) % _P
        e = (aa - bb) % _P
        c = (x_3 + z_3) % _P
        d = (x_3 - z_3) % _P
        da = (d * a) % _P
        cb = (c * b) % _P
        x_3 = pow(da + cb, 2, _P)
        z_3 = (x_1 * pow(da - cb, 2, _P)) % _P
        x_2 = (aa * bb) % _P
        z_2 = (e * (aa + _A24 * e)) % _P
    if swap:
        x_2, x_3 = x_3, x_2
        z_2, z_3 = z_3, z_2
    return ((x_2 * pow(z_2, _P - 2, _P)) % _P).to_bytes(32, "little")


def x25519_public(private_key: bytes) -> bytes:
    """Return the X25519 public key for a 32-byte private key."""
    return x25519(private_key, _BASE_POINT)


def generate_keypair() -> Tuple[bytes, bytes]:
    """Return a new (private, public) X25519 key pair."""
    private_key = secrets.token_bytes(32)
    return private_key, x25519_public(private_key)


def b64e(raw: bytes) -> str:
    return base64.b64encode(bytes(raw)).decode("ascii")


def b64d(value: Any) -> bytes:
    text = str(value or "").strip()
    if not text or len(text) > 8192:
        raise CompanionLinkError("a base64 value is missing or too long")
    try:
        return base64.b64decode(text.encode("ascii"), validate=True)
    except (ValueError, UnicodeEncodeError):
        raise CompanionLinkError("a base64 value is damaged") from None


def _unb64_key(value: Any, label: str = "key") -> bytes:
    try:
        raw = b64d(value)
    except CompanionLinkError:
        raise CompanionLinkError(f"the {label} is not valid base64") from None
    if len(raw) != 32:
        raise CompanionLinkError(f"the {label} must be 32 bytes")
    return raw


def _hkdf_sha256(ikm: bytes, salt: bytes, info: bytes, length: int = 32) -> bytes:
    if not salt:
        salt = b"\x00" * 32
    prk = hmac.new(salt, bytes(ikm), hashlib.sha256).digest()
    output = b""
    block = b""
    counter = 1
    while len(output) < length:
        block = hmac.new(
            prk, block + info + bytes([counter]), hashlib.sha256
        ).digest()
        output += block
        counter += 1
    return output[:length]


def _rotl32(value: int, bits: int) -> int:
    return ((value << bits) & 0xFFFFFFFF) | (value >> (32 - bits))


def _chacha20_block(key: bytes, counter: int, nonce: bytes) -> bytes:
    state = [0x61707865, 0x3320646E, 0x79622D32, 0x6B206574]
    state.extend(struct.unpack("<8I", key))
    state.append(counter & 0xFFFFFFFF)
    state.extend(struct.unpack("<3I", nonce))
    working = state[:]

    def quarter_round(a: int, b: int, c: int, d: int) -> None:
        working[a] = (working[a] + working[b]) & 0xFFFFFFFF
        working[d] = _rotl32(working[d] ^ working[a], 16)
        working[c] = (working[c] + working[d]) & 0xFFFFFFFF
        working[b] = _rotl32(working[b] ^ working[c], 12)
        working[a] = (working[a] + working[b]) & 0xFFFFFFFF
        working[d] = _rotl32(working[d] ^ working[a], 8)
        working[c] = (working[c] + working[d]) & 0xFFFFFFFF
        working[b] = _rotl32(working[b] ^ working[c], 7)

    for _ in range(10):
        quarter_round(0, 4, 8, 12)
        quarter_round(1, 5, 9, 13)
        quarter_round(2, 6, 10, 14)
        quarter_round(3, 7, 11, 15)
        quarter_round(0, 5, 10, 15)
        quarter_round(1, 6, 11, 12)
        quarter_round(2, 7, 8, 13)
        quarter_round(3, 4, 9, 14)
    return struct.pack(
        "<16I",
        *((working[index] + state[index]) & 0xFFFFFFFF for index in range(16)),
    )


def _chacha20_xor(key: bytes, nonce: bytes, data: bytes, *, counter: int = 1) -> bytes:
    if len(key) != 32 or len(nonce) != NONCE_LEN:
        raise CompanionLinkError("invalid ChaCha20 key or nonce length")
    if not data:
        return b""
    output = bytearray()
    block_counter = counter & 0xFFFFFFFF
    offset = 0
    while offset < len(data):
        block = _chacha20_block(key, block_counter, nonce)
        chunk = data[offset : offset + 64]
        output.extend(a ^ b for a, b in zip(chunk, block[: len(chunk)]))
        offset += len(chunk)
        block_counter = (block_counter + 1) & 0xFFFFFFFF
    return bytes(output)


def derive_shared_key(ecdh_secret: bytes, pair_id: str) -> bytes:
    """Derive the 32-byte sealed-packet key from the ECDH secret and pair id."""
    if not isinstance(ecdh_secret, (bytes, bytearray)) or len(ecdh_secret) != 32:
        raise CompanionLinkError("the shared secret must be 32 bytes")
    if not pair_id:
        raise CompanionLinkError("the pair id is required")
    return _hkdf_sha256(
        bytes(ecdh_secret),
        str(pair_id).encode("utf-8"),
        b"offgrid-companion-link/v1",
        32,
    )


def _subkeys(shared_key: bytes) -> Tuple[bytes, bytes, bytes]:
    if not isinstance(shared_key, (bytes, bytearray)) or len(shared_key) != 32:
        raise CompanionLinkError("the sealed-packet key must be 32 bytes")
    base = bytes(shared_key)
    enc_key = _hkdf_sha256(base, b"offgrid-seal-v1", b"enc", 32)
    mac_key = _hkdf_sha256(base, b"offgrid-seal-v1", b"mac", 32)
    return base, enc_key, mac_key


def seal(shared_key: bytes, plaintext: bytes, aad: bytes = b"", *, nonce: Optional[bytes] = None) -> bytes:
    """Encrypt and authenticate bytes with ChaCha20 + HMAC-SHA256."""
    if not isinstance(plaintext, (bytes, bytearray)):
        raise CompanionLinkError("plaintext must be bytes")
    _, enc_key, mac_key = _subkeys(shared_key)
    nonce_value = os.urandom(NONCE_LEN) if nonce is None else bytes(nonce)
    if len(nonce_value) != NONCE_LEN:
        raise CompanionLinkError("the nonce must be 12 bytes")
    ciphertext = _chacha20_xor(enc_key, nonce_value, bytes(plaintext))
    header = SEALED_MAGIC + nonce_value
    tag = hmac.new(mac_key, header + bytes(aad) + ciphertext, hashlib.sha256).digest()
    return header + ciphertext + tag


def open_sealed(shared_key: bytes, token: bytes, aad: bytes = b"") -> bytes:
    """Check and decrypt one sealed packet, or raise ``CompanionLinkError``."""
    if not isinstance(token, (bytes, bytearray)):
        raise CompanionLinkError("the sealed packet must be bytes")
    raw = bytes(token)
    if len(raw) < len(SEALED_MAGIC) + NONCE_LEN + TAG_LEN:
        raise CompanionLinkError("the sealed packet is truncated")
    if not hmac.compare_digest(raw[: len(SEALED_MAGIC)], SEALED_MAGIC):
        raise CompanionLinkError("the sealed packet has an unknown format")
    _, enc_key, mac_key = _subkeys(shared_key)
    header = raw[: len(SEALED_MAGIC) + NONCE_LEN]
    nonce = header[len(SEALED_MAGIC) :]
    ciphertext = raw[len(header) : -TAG_LEN]
    tag = raw[-TAG_LEN:]
    expected = hmac.new(
        mac_key, header + bytes(aad) + ciphertext, hashlib.sha256
    ).digest()
    if not hmac.compare_digest(expected, tag):
        raise CompanionLinkError(
            "the sealed packet was changed or the key does not match"
        )
    return _chacha20_xor(enc_key, nonce, ciphertext)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _clean(value: Any, limit: int) -> str:
    return " ".join(str(value if value is not None else "").split())[:limit]


def _whole_bool(value: Any, label: str) -> bool:
    if not isinstance(value, bool):
        raise CompanionLinkError(f"{label} must be true or false")
    return value


def _number(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return number


def _host_port(host: str, port: int) -> str:
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def _relay_aad(mailbox: Any) -> bytes:
    return b"offgrid-relay:" + str(mailbox or "").encode("utf-8")


def _sha256_hex(text: str) -> str:
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


def refuses_personal_phone_action(action: Any) -> bool:
    """Return True for kiosk or lock actions that the companion must refuse."""
    return str(action or "").strip().lower() in PERSONAL_PHONE_REFUSED_ACTIONS


def personal_phone_status() -> Dict[str, Any]:
    return {
        "kiosk_locked": False,
        "lock_or_kiosk_supported": False,
        "policy": PERSONAL_PHONE_POLICY,
    }


def _parse_relay_endpoint(
    value: Any, *, allow_private: bool = False
) -> Tuple[str, str, int]:
    text = str(value or "").strip()
    if (
        not text
        or len(text) > 220
        or any(ch.isspace() or ord(ch) < 32 for ch in text)
        or "/" in text
        or "@" in text
    ):
        raise CompanionLinkError(
            "Write the relay as host:port, for example relay.example.net:51820."
        )
    if text.startswith("["):
        end = text.find("]")
        if end < 0 or not text[end + 1 :].startswith(":"):
            raise CompanionLinkError(
                "Write the relay as host:port, for example relay.example.net:51820."
            )
        host = text[1:end].strip().lower()
        port_text = text[end + 2 :]
    else:
        if text.count(":") != 1:
            raise CompanionLinkError(
                "Write the relay as host:port, for example relay.example.net:51820."
            )
        host, port_text = text.rsplit(":", 1)
        host = host.strip().lower().rstrip(".")
    if not port_text.isdigit():
        raise CompanionLinkError("The relay port must be a number from 1 to 65535.")
    port = int(port_text)
    if not 1 <= port <= 65535:
        raise CompanionLinkError("The relay port must be a number from 1 to 65535.")
    if not host:
        raise CompanionLinkError("The relay needs a host name or address.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if not _HOSTNAME_RE.fullmatch(host):
            raise CompanionLinkError("The relay host name is not valid.") from None
        local_name = (
            host == "localhost"
            or "." not in host
            or host.endswith(".local")
            or host.endswith(".localhost")
        )
        if local_name and not allow_private:
            raise CompanionLinkError(
                "The relay must be reachable from the internet. Use a public "
                "relay host:port, not a local name."
            )
    else:
        if address.is_unspecified or address.is_multicast or address.is_reserved:
            raise CompanionLinkError("The relay address is not a usable host.")
        if (
            address.is_private or address.is_loopback or address.is_link_local
        ) and not allow_private:
            raise CompanionLinkError(
                "The relay must be reachable from the internet. A private or "
                "loopback relay cannot pass Starlink CGNAT."
            )
    return _host_port(host, port), host, port


def _validate_lan_cidrs(values: Any) -> List[str]:
    if values is None:
        values = list(DEFAULT_LAN_CIDRS)
    if isinstance(values, str) or not isinstance(values, (list, tuple)):
        raise CompanionLinkError(
            "lan_cidrs must be a list of private IPv4 subnets like 192.168.1.0/24."
        )
    if not values or len(values) > 8:
        raise CompanionLinkError("List between 1 and 8 private home LAN subnets.")
    tunnel_net = ipaddress.ip_network(TUNNEL_SUBNET)
    result: List[str] = []
    for raw in values:
        text = str(raw or "").strip()
        try:
            network = ipaddress.ip_network(text, strict=False)
        except ValueError:
            raise CompanionLinkError(
                f"{text!r} is not a valid subnet. Use a private IPv4 subnet like 192.168.1.0/24."
            ) from None
        if network.version != 4:
            raise CompanionLinkError("LAN subnets must be private IPv4 networks.")
        if network.prefixlen == 0:
            raise CompanionLinkError(
                "The phone tunnel cannot route the whole internet (0.0.0.0/0). "
                "Use only your home LAN subnet."
            )
        if (
            network.is_loopback
            or network.is_link_local
            or network.is_multicast
            or network.is_unspecified
            or network.is_reserved
            or not network.is_private
        ):
            raise CompanionLinkError(f"{network} is not a private home LAN subnet.")
        if network.overlaps(tunnel_net):
            raise CompanionLinkError(
                f"{network} overlaps the tunnel subnet {TUNNEL_SUBNET}."
            )
        canonical = str(network)
        if canonical not in result:
            result.append(canonical)
    return result


def _tunnel_configs(
    host: str,
    port: int,
    lan_cidrs: List[str],
    hub_priv: str,
    hub_pub: str,
    phone_priv: str,
    phone_pub: str,
    relay_priv: str,
    relay_pub: str,
) -> Dict[str, str]:
    endpoint = _host_port(host, port)
    phone_allowed = ", ".join([TUNNEL_SUBNET] + list(lan_cidrs))
    hub = (
        "[Interface]\n"
        f"PrivateKey = {hub_priv}\n"
        f"Address = {TUNNEL_IPS['hub']}/32\n"
        "\n"
        "[Peer]\n"
        "# Relay. The hub dials out, so no port forwarding is needed on Starlink CGNAT.\n"
        f"PublicKey = {relay_pub}\n"
        f"Endpoint = {endpoint}\n"
        f"AllowedIPs = {TUNNEL_IPS['phone']}/32\n"
        f"PersistentKeepalive = {PERSISTENT_KEEPALIVE}\n"
    )
    phone = (
        "[Interface]\n"
        f"PrivateKey = {phone_priv}\n"
        f"Address = {TUNNEL_IPS['phone']}/32\n"
        "\n"
        "[Peer]\n"
        "# Relay. The phone routes only the home LAN through the tunnel.\n"
        f"PublicKey = {relay_pub}\n"
        f"Endpoint = {endpoint}\n"
        f"AllowedIPs = {phone_allowed}\n"
        f"PersistentKeepalive = {PERSISTENT_KEEPALIVE}\n"
    )
    relay = (
        "[Interface]\n"
        f"PrivateKey = {relay_priv}\n"
        f"Address = {TUNNEL_IPS['relay']}/24\n"
        f"ListenPort = {port}\n"
        "# Turn on IP forwarding on the relay host between its WireGuard peers.\n"
        "\n"
        "[Peer]\n"
        "# Home hub\n"
        f"PublicKey = {hub_pub}\n"
        f"AllowedIPs = {TUNNEL_IPS['hub']}/32\n"
        "\n"
        "[Peer]\n"
        "# Personal phone\n"
        f"PublicKey = {phone_pub}\n"
        f"AllowedIPs = {TUNNEL_IPS['phone']}/32\n"
    )
    return {"hub": hub, "phone": phone, "relay": relay}


def parse_pairing_qr(value: Any) -> Dict[str, str]:
    """Decode an ``offgrid-link:`` QR payload, or raise ``CompanionLinkError``."""
    text = str(value or "").strip()
    if not text.startswith(PAIR_PREFIX):
        raise CompanionLinkError("That is not an OffGrid link pairing code.")
    try:
        raw = b64d(text[len(PAIR_PREFIX) :])
        payload = json.loads(raw.decode("utf-8"))
    except (CompanionLinkError, ValueError, UnicodeError):
        raise CompanionLinkError("The link pairing code is damaged.") from None
    if (
        not isinstance(payload, dict)
        or payload.get("v") != 1
        or payload.get("kind") != "offgrid-link"
    ):
        raise CompanionLinkError("The link pairing code has an unknown format.")
    code = _clean(payload.get("code"), 120)
    pair_id = _clean(payload.get("pair_id"), 80)
    hub = _clean(payload.get("hub"), 120)
    relay = _clean(payload.get("relay"), 300)
    if not code or not pair_id:
        raise CompanionLinkError("The link pairing code is incomplete.")
    _unb64_key(hub, "hub public key")
    return {
        "v": 1,
        "kind": "offgrid-link",
        "code": code,
        "pair_id": pair_id,
        "hub": hub,
        "relay": relay,
    }


# ---------------------------------------------------------------------------
# State normalization
# ---------------------------------------------------------------------------


def _empty_state() -> Dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "device": {
            "paired": False,
            "label": "",
            "paired_at": "",
            "mailbox": "",
            "hub_public_key": "",
            "phone_public_key": "",
            "pair_id": "",
        },
        "pairing": {
            "pending": False,
            "code_hash": "",
            "pair_id": "",
            "expires_at": 0.0,
            "hub_public_key": "",
        },
        "tunnel": {
            "configured": False,
            "relay_endpoint": "",
            "relay_host": "",
            "relay_port": 0,
            "lan_cidrs": [],
            "tunnel_subnet": TUNNEL_SUBNET,
            "relay_ip": TUNNEL_IPS["relay"],
            "hub_ip": TUNNEL_IPS["hub"],
            "phone_ip": TUNNEL_IPS["phone"],
            "hub_public_key": "",
            "phone_public_key": "",
            "relay_public_key": "",
            "created_at": "",
        },
        "wan_mode": "unlimited",
        "link": {
            "path": "unknown",
            "changed_at": "",
            "lan_up": False,
            "wan_up": False,
            "attempt": 0,
            "next_retry_at": 0.0,
            "last_probe_at": 0.0,
            "last_ok_at": 0.0,
            "message": "",
            "history": [],
        },
        "relay": {"endpoint": "", "last_push_at": "", "last_error": ""},
        "updated_at": "",
    }


def _normalize_state(raw: Any) -> Dict[str, Any]:
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state

    device = raw.get("device")
    if isinstance(device, Mapping):
        state["device"] = {
            "paired": bool(device.get("paired")),
            "label": _clean(device.get("label"), 80),
            "paired_at": _clean(device.get("paired_at"), 40),
            "mailbox": _clean(device.get("mailbox"), 120),
            "hub_public_key": _clean(device.get("hub_public_key"), 120),
            "phone_public_key": _clean(device.get("phone_public_key"), 120),
            "pair_id": _clean(device.get("pair_id"), 80),
        }

    pairing = raw.get("pairing")
    if isinstance(pairing, Mapping):
        state["pairing"] = {
            "pending": bool(pairing.get("pending")),
            "code_hash": _clean(pairing.get("code_hash"), 80),
            "pair_id": _clean(pairing.get("pair_id"), 80),
            "expires_at": _number(pairing.get("expires_at")),
            "hub_public_key": _clean(pairing.get("hub_public_key"), 120),
        }

    tunnel = raw.get("tunnel")
    if isinstance(tunnel, Mapping):
        configured = bool(tunnel.get("configured"))
        cidrs: List[str] = []
        endpoint, host, port = "", "", 0
        if configured:
            # Re-check tampered state with the same rules as configure_tunnel.
            try:
                cidrs = _validate_lan_cidrs(tunnel.get("lan_cidrs"))
                endpoint, host, port = _parse_relay_endpoint(
                    tunnel.get("relay_endpoint"), allow_private=True
                )
                if host != _clean(tunnel.get("relay_host"), 200):
                    raise CompanionLinkError("tunnel relay host mismatch")
                if port != int(_number(tunnel.get("relay_port"), 0)):
                    raise CompanionLinkError("tunnel relay port mismatch")
            except (CompanionLinkError, TypeError, ValueError):
                configured = False
                cidrs = []
                endpoint, host, port = "", "", 0
        state["tunnel"] = {
            "configured": configured,
            "relay_endpoint": endpoint,
            "relay_host": host,
            "relay_port": port,
            "lan_cidrs": cidrs,
            "tunnel_subnet": TUNNEL_SUBNET,
            "relay_ip": TUNNEL_IPS["relay"],
            "hub_ip": TUNNEL_IPS["hub"],
            "phone_ip": TUNNEL_IPS["phone"],
            "hub_public_key": _clean(tunnel.get("hub_public_key"), 120),
            "phone_public_key": _clean(tunnel.get("phone_public_key"), 120),
            "relay_public_key": _clean(tunnel.get("relay_public_key"), 120),
            "created_at": _clean(tunnel.get("created_at"), 40),
        }

    mode = str(raw.get("wan_mode") or "unlimited")
    state["wan_mode"] = mode if mode in WAN_MODES else "unlimited"

    link = raw.get("link")
    if isinstance(link, Mapping):
        path = str(link.get("path") or "unknown")
        history = []
        if isinstance(link.get("history"), list):
            for item in link["history"][-MAX_HISTORY_ENTRIES:]:
                if isinstance(item, Mapping):
                    item_path = str(item.get("path") or "")
                    if item_path in PATHS:
                        history.append(
                            {"path": item_path, "at": _clean(item.get("at"), 40)}
                        )
        state["link"] = {
            "path": path if path in PATHS else "unknown",
            "changed_at": _clean(link.get("changed_at"), 40),
            "lan_up": bool(link.get("lan_up")),
            "wan_up": bool(link.get("wan_up")),
            "attempt": max(0, min(int(_number(link.get("attempt"), 0)), 1000)),
            "next_retry_at": max(0.0, _number(link.get("next_retry_at"))),
            "last_probe_at": max(0.0, _number(link.get("last_probe_at"))),
            "last_ok_at": max(0.0, _number(link.get("last_ok_at"))),
            "message": _clean(link.get("message"), 200),
            "history": history,
        }

    relay = raw.get("relay")
    if isinstance(relay, Mapping):
        state["relay"] = {
            "endpoint": _clean(relay.get("endpoint"), 300),
            "last_push_at": _clean(relay.get("last_push_at"), 40),
            "last_error": _clean(relay.get("last_error"), 160),
        }
    state["updated_at"] = _clean(raw.get("updated_at"), 40)
    return state


def _empty_outbox() -> Dict[str, Any]:
    return {"version": 1, "rows": []}


def _normalize_outbox(raw: Any) -> Dict[str, Any]:
    box = _empty_outbox()
    if not isinstance(raw, Mapping) or raw.get("version") != 1:
        return box
    rows = raw.get("rows")
    if not isinstance(rows, list):
        return box
    for item in rows[-MAX_OUTBOX:]:
        if not isinstance(item, Mapping):
            continue
        ident = _clean(item.get("id"), 64)
        kind = str(item.get("kind") or "")
        data = _clean(item.get("data"), 4096)
        if not ident or kind not in PACKET_LIMITS or not data:
            continue
        try:
            raw_bytes = b64d(data)
        except CompanionLinkError:
            continue
        if len(raw_bytes) > PACKET_LIMITS[kind]:
            continue
        box["rows"].append(
            {
                "id": ident,
                "kind": kind,
                "dedupe": _clean(item.get("dedupe"), 120),
                "data": data,
                "bytes": len(raw_bytes),
                "created_at": _clean(item.get("created_at"), 40),
                "expires_at": max(0.0, _number(item.get("expires_at"))),
            }
        )
    return box


# ---------------------------------------------------------------------------
# CompanionLink
# ---------------------------------------------------------------------------


class CompanionLink:
    """Local state for QR link pairing, tunnel plan, relay packets and path."""

    def __init__(
        self,
        root: Any,
        config: Any = None,
        *,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.config = config
        self.clock = clock
        self._lock = threading.RLock()
        self.path = self.root / STATE_DIRECTORY / STATE_FILENAME
        self.keys_path = self.root / STATE_DIRECTORY / KEY_DIRECTORY / KEYS_FILENAME
        self.outbox_path = self.root / STATE_DIRECTORY / OUTBOX_FILENAME

    # -- storage ---------------------------------------------------------
    def _now(self, now: Optional[float] = None) -> float:
        if now is not None:
            return _number(now, time.time())
        try:
            value = float(self.clock()) if callable(self.clock) else time.time()
            if value != value:
                value = time.time()
        except Exception:  # noqa: BLE001 - keep timestamps usable
            value = time.time()
        return value

    def _stamp(self, now: Optional[float] = None) -> str:
        return iso_stamp(self._now(now))

    def _load(self) -> Dict[str, Any]:
        return _normalize_state(read_private_json(self.root, self.path))

    def _save(self, state: Dict[str, Any], now: Optional[float] = None) -> None:
        state["updated_at"] = self._stamp(now)
        if not safe_state_path(self.root, self.path):
            raise CompanionLinkError("the companion link state path is not safe to write")
        write_private_json(
            self.root,
            self.path,
            state,
            error_cls=CompanionLinkError,
            invalid_message="the companion link state path is not safe to write",
            failure_prefix="the companion link state could not be saved",
        )

    def _load_keys(self) -> Dict[str, Any]:
        raw = read_private_json(self.root, self.keys_path)
        if not isinstance(raw, Mapping) or raw.get("version") != 1:
            return {"version": 1}
        return {"version": 1, **{k: v for k, v in raw.items() if k != "version"}}

    def _save_keys(self, keys: Mapping[str, Any]) -> None:
        if not safe_state_path(self.root, self.keys_path):
            raise CompanionLinkError("the companion link key path is not safe to write")
        write_private_json(
            self.root,
            self.keys_path,
            {"version": 1, **{k: v for k, v in keys.items() if k != "version"}},
            error_cls=CompanionLinkError,
            invalid_message="the companion link key path is not safe to write",
            failure_prefix="the companion link keys could not be saved",
        )

    def _load_outbox(self) -> Dict[str, Any]:
        return _normalize_outbox(read_private_json(self.root, self.outbox_path))

    def _save_outbox(self, box: Dict[str, Any]) -> None:
        if not safe_state_path(self.root, self.outbox_path):
            raise CompanionLinkError("the relay outbox path is not safe to write")
        write_private_json(
            self.root,
            self.outbox_path,
            box,
            error_cls=CompanionLinkError,
            invalid_message="the relay outbox path is not safe to write",
            failure_prefix="the relay outbox could not be saved",
        )

    def _config_dir(self) -> Path:
        directory = self.root / STATE_DIRECTORY / KEY_DIRECTORY
        for guard in (self.root / STATE_DIRECTORY, directory):
            if is_link_like(guard) or (guard.exists() and not guard.is_dir()):
                raise CompanionLinkError(
                    "the companion link folder is not safe to use; remove the linked path"
                )
        try:
            private.ensure_private_dir(directory)
        except OSError as exc:
            raise CompanionLinkError(
                f"the companion link folder could not be created: {exc}"
            ) from None
        return directory

    # -- tunnel ----------------------------------------------------------
    def configure_tunnel(
        self,
        relay: Any,
        *,
        lan_cidrs: Any = None,
        allow_private: bool = False,
        relay_url: Any = None,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Create WireGuard configs for hub, relay and phone (CGNAT-safe)."""
        endpoint, host, port = _parse_relay_endpoint(
            relay, allow_private=bool(allow_private)
        )
        cidrs = _validate_lan_cidrs(lan_cidrs)
        hub_private, hub_public = generate_keypair()
        phone_private, phone_public = generate_keypair()
        relay_private, relay_public = generate_keypair()
        keys_b64 = {
            "hub_private": b64e(hub_private),
            "hub_public": b64e(hub_public),
            "phone_private": b64e(phone_private),
            "phone_public": b64e(phone_public),
            "relay_private": b64e(relay_private),
            "relay_public": b64e(relay_public),
        }
        configs = _tunnel_configs(
            host,
            port,
            cidrs,
            keys_b64["hub_private"],
            keys_b64["hub_public"],
            keys_b64["phone_private"],
            keys_b64["phone_public"],
            keys_b64["relay_private"],
            keys_b64["relay_public"],
        )
        directory = self._config_dir()
        try:
            for name, text in configs.items():
                target = directory / f"{name}.conf"
                if is_link_like(target):
                    raise CompanionLinkError(
                        f"the {name} tunnel config path is a symbolic link; remove it"
                    )
                private.write_private_text(target, text)
        except OSError as exc:
            raise CompanionLinkError(f"the tunnel config could not be saved: {exc}") from None
        with self._lock:
            keys = self._load_keys()
            keys["tunnel"] = {
                "hub_private": keys_b64["hub_private"],
                "phone_private": keys_b64["phone_private"],
                "relay_private": keys_b64["relay_private"],
            }
            self._save_keys(keys)
            state = self._load()
            state["tunnel"] = {
                "configured": True,
                "relay_endpoint": endpoint,
                "relay_host": host,
                "relay_port": port,
                "lan_cidrs": cidrs,
                "tunnel_subnet": TUNNEL_SUBNET,
                "relay_ip": TUNNEL_IPS["relay"],
                "hub_ip": TUNNEL_IPS["hub"],
                "phone_ip": TUNNEL_IPS["phone"],
                "hub_public_key": keys_b64["hub_public"],
                "phone_public_key": keys_b64["phone_public"],
                "relay_public_key": keys_b64["relay_public"],
                "created_at": self._stamp(now),
            }
            self._save(state, now)
            if relay_url is not None and str(relay_url).strip():
                self.set_relay_url(relay_url)
            state = self._load()
            return {
                "ok": True,
                "tunnel": self._tunnel_public(state),
                "phone_config": configs["phone"],
                "phone_qr_svg": self.phone_config_qr_svg(),
                "message": (
                    "Tunnel configs are saved on this computer. Import the "
                    "phone config in the WireGuard app, put the relay config "
                    "on a reachable relay host, and put the hub config on the "
                    "router or hub computer. No port forwarding is needed."
                ),
            }

    def _tunnel_public(self, state: Mapping[str, Any]) -> Dict[str, Any]:
        tunnel = state["tunnel"]
        base = {
            "configured": bool(tunnel.get("configured")),
            "cgnat_safe": True,
            "outbound_only": True,
            "port_forwarding_required": False,
            "split_tunnel": True,
            "persistent_keepalive": PERSISTENT_KEEPALIVE,
            "tunnel_subnet": TUNNEL_SUBNET,
            "note": TUNNEL_NOTE,
        }
        if not tunnel.get("configured"):
            return {
                **base,
                "relay_endpoint": "",
                "lan_cidrs": [],
                "phone_allowed_ips": [],
                "hub_allowed_ips": [],
                "hub_public_key": "",
                "phone_public_key": "",
                "relay_public_key": "",
                "created_at": "",
            }
        cidrs = list(tunnel.get("lan_cidrs") or [])
        return {
            **base,
            "relay_endpoint": tunnel.get("relay_endpoint") or "",
            "lan_cidrs": cidrs,
            "phone_allowed_ips": [TUNNEL_SUBNET] + cidrs,
            "hub_allowed_ips": [f"{TUNNEL_IPS['phone']}/32"],
            "hub_ip": TUNNEL_IPS["hub"],
            "phone_ip": TUNNEL_IPS["phone"],
            "relay_ip": TUNNEL_IPS["relay"],
            "hub_public_key": tunnel.get("hub_public_key") or "",
            "phone_public_key": tunnel.get("phone_public_key") or "",
            "relay_public_key": tunnel.get("relay_public_key") or "",
            "created_at": tunnel.get("created_at") or "",
        }

    def tunnel_configs(self) -> Dict[str, str]:
        """Return the hub, relay and phone config text for local setup.

        The configs contain private keys.  Use this only on the hub computer;
        it is never part of a phone snapshot or log line.
        """
        with self._lock:
            state = self._load()
            if not state["tunnel"].get("configured"):
                raise CompanionLinkError("No companion tunnel is set up yet.")
            keys = self._load_keys()
            tunnel_keys = keys.get("tunnel") if isinstance(keys.get("tunnel"), Mapping) else {}
            try:
                hub_private = _unb64_key(tunnel_keys.get("hub_private"), "hub key")
                phone_private = _unb64_key(tunnel_keys.get("phone_private"), "phone key")
                relay_private = _unb64_key(tunnel_keys.get("relay_private"), "relay key")
            except CompanionLinkError:
                raise CompanionLinkError(
                    "The tunnel keys are missing. Set up the tunnel again."
                ) from None
            host = str(state["tunnel"].get("relay_host") or "")
            port = int(state["tunnel"].get("relay_port") or 0)
            cidrs = list(state["tunnel"].get("lan_cidrs") or [])
        return _tunnel_configs(
            host,
            port,
            cidrs,
            b64e(hub_private),
            b64e(x25519_public(hub_private)),
            b64e(phone_private),
            b64e(x25519_public(phone_private)),
            b64e(relay_private),
            b64e(x25519_public(relay_private)),
        )

    def phone_config_qr_svg(self) -> str:
        """Return a QR SVG for the phone WireGuard config (private key inside)."""
        from .phone import qr_svg  # lazy: avoid a circular import

        return qr_svg(self.tunnel_configs()["phone"])

    # -- relay endpoint and WAN plan -------------------------------------
    def set_relay_url(self, value: Any) -> Dict[str, Any]:
        try:
            endpoint = validate_relay_url(value)
        except RelayClientError as exc:
            raise CompanionLinkError(str(exc)) from None
        with self._lock:
            state = self._load()
            state["relay"]["endpoint"] = endpoint
            state["relay"]["last_error"] = ""
            self._save(state)
        return {
            "ok": True,
            "endpoint": endpoint,
            "message": "Alert relay URL is set. It carries sealed packets only.",
        }

    def set_wan_mode(self, mode: Any) -> Dict[str, Any]:
        chosen = str(mode or "").strip().lower()
        if chosen not in WAN_MODES:
            raise CompanionLinkError("WAN mode must be unlimited or metered.")
        with self._lock:
            state = self._load()
            state["wan_mode"] = chosen
            self._save(state)
        return {
            "ok": True,
            "mode": chosen,
            "label": WAN_LABELS[chosen],
            "message": (
                "Starlink Residential is set to unlimited WAN. Alerts stay tiny "
                "and local traffic stays on the LAN."
                if chosen == "unlimited"
                else "Starlink Mini is set to metered WAN. Alerts are capped at "
                f"{MAX_ALERT_BYTES} bytes, video loads only when you ask, and "
                "local traffic stays on the LAN."
            ),
        }

    # -- pairing ---------------------------------------------------------
    def create_pairing(self, *, relay_url: Any = None, now: Optional[float] = None) -> Dict[str, Any]:
        """Create a one-time link pairing code and QR payload."""
        if relay_url is not None and str(relay_url).strip():
            self.set_relay_url(relay_url)
        current = self._now(now)
        hub_private, hub_public = generate_keypair()
        code = secrets.token_urlsafe(18)
        pair_id = secrets.token_urlsafe(12)
        expires_at = current + PAIR_TTL
        with self._lock:
            keys = self._load_keys()
            keys["pending_pairing"] = {
                "hub_private": b64e(hub_private),
                "pair_id": pair_id,
            }
            self._save_keys(keys)
            state = self._load()
            state["pairing"] = {
                "pending": True,
                "code_hash": _sha256_hex(code),
                "pair_id": pair_id,
                "expires_at": expires_at,
                "hub_public_key": b64e(hub_public),
            }
            self._save(state, now)
            relay = state["relay"]["endpoint"]
        payload = {
            "v": 1,
            "kind": "offgrid-link",
            "code": code,
            "pair_id": pair_id,
            "hub": b64e(hub_public),
            "relay": relay,
        }
        raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        qr_text = PAIR_PREFIX + b64e(raw)
        from .phone import qr_svg  # lazy: avoid a circular import

        return {
            "ok": True,
            "code": code,
            "pair_id": pair_id,
            "qr_text": qr_text,
            "qr_svg": qr_svg(qr_text),
            "expires_in": PAIR_TTL,
            "expires_at": expires_at,
            "hub_public_key": b64e(hub_public),
            "relay": relay,
            "note": PAIR_NOTE,
        }

    def claim_pairing(
        self,
        code: Any,
        phone_public_key: Any,
        device_label: Any = "Personal phone",
        *,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Redeem one link pairing code with the phone's X25519 public key."""
        supplied = str(code or "").strip()
        label = _clean(device_label, 80) or "Personal phone"
        phone_public = _unb64_key(phone_public_key, "phone public key")
        if phone_public == b"\x00" * 32:
            raise CompanionLinkError("The phone public key is not valid.")
        current = self._now(now)
        with self._lock:
            state = self._load()
            pairing = state["pairing"]
            if not pairing.get("pending"):
                raise CompanionLinkError(
                    "This link pairing code was already used. Show a new code on the computer."
                )
            if float(pairing.get("expires_at") or 0) <= current:
                state["pairing"] = {
                    "pending": False,
                    "code_hash": "",
                    "pair_id": "",
                    "expires_at": 0.0,
                    "hub_public_key": "",
                }
                self._save(state, now)
                raise CompanionLinkError(
                    "This link pairing code has expired. Show a new code on the computer."
                )
            if not supplied or not hmac.compare_digest(
                _sha256_hex(supplied), str(pairing.get("code_hash") or "")
            ):
                raise CompanionLinkError("That link pairing code is not valid.")
            keys = self._load_keys()
            pending = (
                keys.get("pending_pairing")
                if isinstance(keys.get("pending_pairing"), Mapping)
                else {}
            )
            if pending.get("pair_id") != pairing.get("pair_id"):
                raise CompanionLinkError(
                    "The link pairing keys are missing. Show a new code on the computer."
                )
            try:
                hub_private = _unb64_key(pending.get("hub_private"), "hub key")
            except CompanionLinkError:
                raise CompanionLinkError(
                    "The link pairing keys are missing. Show a new code on the computer."
                ) from None
            shared_secret = x25519(hub_private, phone_public)
            if shared_secret == b"\x00" * 32:
                raise CompanionLinkError("The phone public key is not valid.")
            pair_id = str(pairing.get("pair_id") or "")
            shared_key = derive_shared_key(shared_secret, pair_id)
            push_key = secrets.token_urlsafe(24)
            pull_key = secrets.token_urlsafe(24)
            mailbox = mailbox_for_push_key(push_key)
            keys.pop("pending_pairing", None)
            keys["pairing"] = {
                "shared_key": b64e(shared_key),
                "push_key": push_key,
                "pull_key": pull_key,
                "hub_public_key": str(pairing.get("hub_public_key") or ""),
                "phone_public_key": b64e(phone_public),
                "pair_id": pair_id,
            }
            self._save_keys(keys)
            state["device"] = {
                "paired": True,
                "label": label,
                "paired_at": self._stamp(now),
                "mailbox": mailbox,
                "hub_public_key": str(pairing.get("hub_public_key") or ""),
                "phone_public_key": b64e(phone_public),
                "pair_id": pair_id,
            }
            state["pairing"] = {
                "pending": False,
                "code_hash": "",
                "pair_id": "",
                "expires_at": 0.0,
                "hub_public_key": "",
            }
            self._save(state, now)
            relay = state["relay"]["endpoint"]
            tunnel = self._tunnel_public(state)
        return {
            "ok": True,
            "label": label,
            "mailbox": mailbox,
            "pull_key": pull_key,
            "hub_public_key": b64e(x25519_public(hub_private)),
            "pair_id": pair_id,
            "relay": relay,
            "tunnel": tunnel,
            "message": (
                "Linked. Keep the pull key on the phone. Both sides now derive "
                "the same sealed-packet key; the relay sees ciphertext only."
            ),
        }

    # -- path state ------------------------------------------------------
    def update_reachability(
        self,
        *,
        lan_up: Any,
        relay_up: Any,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Record the phone's path report and update reconnect state.

        The home Wi-Fi path wins when it works: local traffic never leaves
        the LAN even when the WAN is also up.  A WAN drop while the phone is
        on the home Wi-Fi keeps the companion local.  When no path works,
        reconnect attempts back off from 1 second up to 60 seconds.
        """
        lan_ok = _whole_bool(lan_up, "lan_up")
        relay_ok = _whole_bool(relay_up, "relay_up")
        current = self._now(now)
        with self._lock:
            state = self._load()
            link = state["link"]
            previous = str(link.get("path") or "unknown")
            attempt = int(link.get("attempt") or 0)
            next_retry = float(link.get("next_retry_at") or 0.0)
            was_reconnecting = previous == "offline" and attempt > 0
            if lan_ok:
                path = "lan"
                attempt = 0
                next_retry = 0.0
                if was_reconnecting:
                    message = "The phone is back on the home Wi-Fi."
                elif not relay_ok:
                    message = (
                        "Starlink WAN is down. The phone is on the home Wi-Fi, "
                        "so the companion stays on the local network."
                    )
                else:
                    message = (
                        "The phone is on the home Wi-Fi. Local traffic stays on the LAN."
                    )
            elif relay_ok:
                path = "relay"
                attempt = 0
                next_retry = 0.0
                if was_reconnecting:
                    message = "Encrypted tunnel is back through the relay."
                elif previous == "lan":
                    message = (
                        "The phone left the home Wi-Fi and reconnected through the "
                        "encrypted tunnel."
                    )
                else:
                    message = "Encrypted tunnel through the relay is up."
            else:
                path = "offline"
                if previous in ("lan", "relay"):
                    attempt = 1
                    delay = RECONNECT_BASE
                    next_retry = current + delay
                elif next_retry <= 0.0 or current >= next_retry:
                    attempt = attempt + 1
                    delay = min(
                        RECONNECT_MAX,
                        RECONNECT_BASE * (2 ** min(attempt - 1, 10)),
                    )
                    next_retry = current + delay
                else:
                    delay = max(0.0, next_retry - current)
                message = (
                    f"No path to the hub. Reconnect attempt {max(attempt, 1)} "
                    f"starts in {int(math.ceil(delay))} seconds."
                )
            changed = path != previous
            history = list(link.get("history") or [])
            if changed:
                history.append({"path": path, "at": self._stamp(now)})
                history = history[-RECONNECT_HISTORY:]
            link.update(
                {
                    "path": path,
                    "changed_at": self._stamp(now) if changed or not link.get("changed_at") else link.get("changed_at"),
                    "lan_up": lan_ok,
                    "wan_up": relay_ok,
                    "attempt": attempt,
                    "next_retry_at": next_retry,
                    "last_probe_at": current,
                    "last_ok_at": current if path in ("lan", "relay") else float(link.get("last_ok_at") or 0.0),
                    "message": message,
                    "history": history,
                }
            )
            self._save(state, now)
            snapshot = self.snapshot(now=current)
        return {"ok": True, "message": message, "link": snapshot}

    # -- sealed packets --------------------------------------------------
    def _require_paired_keys(self) -> Tuple[Dict[str, Any], bytes, str]:
        state = self._load()
        if not state["device"].get("paired"):
            raise CompanionLinkError(
                "Pair the encrypted link first. Create a link pairing code on the computer."
            )
        keys = self._load_keys()
        pairing = keys.get("pairing") if isinstance(keys.get("pairing"), Mapping) else {}
        try:
            shared_key = _unb64_key(pairing.get("shared_key"), "shared key")
        except CompanionLinkError:
            raise CompanionLinkError(
                "The encrypted link keys are missing. Pair the link again."
            ) from None
        mailbox = str(state["device"].get("mailbox") or "")
        if not mailbox:
            raise CompanionLinkError("The link mailbox is missing. Pair the link again.")
        return state, shared_key, mailbox

    @staticmethod
    def _seal_sized(
        kind: str,
        fields: Mapping[str, Any],
        shared_key: bytes,
        aad: bytes,
        limit: int,
    ) -> bytes:
        payload = dict(fields)
        for _ in range(12):
            try:
                raw = json.dumps(
                    payload, separators=(",", ":"), ensure_ascii=False, sort_keys=True
                ).encode("utf-8")
            except (TypeError, ValueError):
                raise CompanionLinkError("the packet could not be encoded") from None
            token = seal(shared_key, raw, aad)
            if len(token) <= limit:
                return token
            trimmed = False
            for key in ("body", "text", "summary", "title"):
                value = payload.get(key)
                if isinstance(value, str) and value:
                    keep = max(0, (len(value) - 1) // 2)
                    payload[key] = value[:keep]
                    trimmed = True
                    break
            if not trimmed:
                break
        raise CompanionLinkError(
            f"The {kind.replace('_', ' ')} packet is larger than the {limit}-byte budget."
        )

    def _queue(
        self,
        kind: str,
        dedupe: str,
        fields: Mapping[str, Any],
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        if kind not in PACKET_LIMITS:
            raise CompanionLinkError(
                "Video stays on demand. Only small sealed packets can be queued."
            )
        current = self._now(now)
        with self._lock:
            state, shared_key, mailbox = self._require_paired_keys()
            aad = _relay_aad(mailbox)
            token = self._seal_sized(kind, fields, shared_key, aad, PACKET_LIMITS[kind])
            box = self._load_outbox()
            box["rows"] = [
                row
                for row in box["rows"]
                if float(row.get("expires_at") or 0) > current
            ]
            if dedupe:
                for row in box["rows"]:
                    if row.get("dedupe") == dedupe:
                        return {
                            "ok": True,
                            "duplicate": True,
                            "id": row["id"],
                            "kind": kind,
                            "bytes": row["bytes"],
                        }
            row = {
                "id": "pkt-" + secrets.token_hex(8),
                "kind": kind,
                "dedupe": dedupe,
                "data": b64e(token),
                "bytes": len(token),
                "created_at": self._stamp(now),
                "expires_at": current + ENVELOPE_TTL_SECONDS,
            }
            box["rows"].append(row)
            if len(box["rows"]) > MAX_OUTBOX:
                box["rows"] = box["rows"][-MAX_OUTBOX:]
            self._save_outbox(box)
        return {
            "ok": True,
            "duplicate": False,
            "id": row["id"],
            "kind": kind,
            "bytes": row["bytes"],
        }

    def queue_alert(self, alert: Mapping[str, Any], *, now: Optional[float] = None) -> Dict[str, Any]:
        """Seal one warning, critical or notice alert for the relay queue."""
        if not isinstance(alert, Mapping):
            raise CompanionLinkError("an alert object is required")
        alert_id = _clean(alert.get("id"), 60)
        if not alert_id:
            raise CompanionLinkError("the alert id is required")
        level = str(alert.get("level") or "warning").strip().lower()
        if level not in ("notice", "warning", "critical"):
            level = "warning"
        fields = {
            "kind": "alert",
            "id": alert_id,
            "level": level,
            "title": _clean(alert.get("title"), 140) or "Alert",
            "body": _clean(alert.get("body"), 400),
            "created_at": _clean(alert.get("created_at"), 40) or self._stamp(now),
        }
        return self._queue("alert", f"alert:{alert_id}", fields, now)

    def queue_message(
        self, text: Any, *, title: Any = "Message", now: Optional[float] = None
    ) -> Dict[str, Any]:
        clean = _clean(text, 300)
        if not clean:
            raise CompanionLinkError("Write a short message first.")
        fields = {
            "kind": "message",
            "id": "msg-" + secrets.token_hex(6),
            "title": _clean(title, 60) or "Message",
            "text": clean,
            "created_at": self._stamp(now),
        }
        return self._queue("message", "", fields, now)

    def queue_report_summary(
        self, report: Mapping[str, Any], *, now: Optional[float] = None
    ) -> Dict[str, Any]:
        if not isinstance(report, Mapping):
            raise CompanionLinkError("a report object is required")
        date = _clean(report.get("date"), 20)
        summary = _clean(report.get("summary"), 500)
        if not date or not summary:
            raise CompanionLinkError("the report needs a date and summary.")
        fields = {
            "kind": "report_summary",
            "date": date,
            "summary": summary,
            "created_at": self._stamp(now),
        }
        return self._queue("report_summary", f"report:{date}", fields, now)

    def queue_video(self, *_args: Any, **_kwargs: Any) -> Dict[str, Any]:
        raise CompanionLinkError(VIDEO_NOTE)

    def outbox(self) -> Dict[str, Any]:
        """Return queue metadata without sealed data or keys."""
        current = self._now()
        with self._lock:
            box = self._load_outbox()
            rows = [
                {
                    "id": row["id"],
                    "kind": row["kind"],
                    "bytes": row["bytes"],
                    "created_at": row["created_at"],
                }
                for row in box["rows"]
                if float(row.get("expires_at") or 0) > current
            ]
        return {"ok": True, "queued": len(rows), "rows": rows}

    def push_outbox(self, *, now: Optional[float] = None) -> Dict[str, Any]:
        """Push sealed packets to the relay.  Honest about failure."""
        current = self._now(now)
        with self._lock:
            state = self._load()
            if not state["device"].get("paired"):
                return {
                    "ok": True,
                    "pushed": 0,
                    "status": "not_paired",
                    "queued": 0,
                    "message": (
                        "No encrypted link is paired yet. Create a link pairing "
                        "code on the computer first."
                    ),
                }
            endpoint = str(state["relay"].get("endpoint") or "")
            if not endpoint:
                return {
                    "ok": True,
                    "pushed": 0,
                    "status": "not_configured",
                    "queued": self._queued_count(current),
                    "message": (
                        "No alert relay is set. Set a relay URL first; sealed "
                        "alerts stay in the local queue."
                    ),
                }
            box = self._load_outbox()
            rows = [
                row for row in box["rows"] if float(row.get("expires_at") or 0) > current
            ]
            if len(rows) != len(box["rows"]):
                box["rows"] = rows
                self._save_outbox(box)
            if not rows:
                return {
                    "ok": True,
                    "pushed": 0,
                    "status": "idle",
                    "queued": 0,
                    "message": "No sealed alerts are waiting.",
                }
            keys = self._load_keys()
            pairing = keys.get("pairing") if isinstance(keys.get("pairing"), Mapping) else {}
            push_key = str(pairing.get("push_key") or "")
            pull_key = str(pairing.get("pull_key") or "")
            if not push_key or not pull_key:
                return {
                    "ok": True,
                    "pushed": 0,
                    "status": "not_paired",
                    "queued": len(rows),
                    "message": (
                        "The relay keys are missing. Pair the encrypted link again."
                    ),
                }
            mailbox = str(state["device"].get("mailbox") or "")
            pull_verifier = _sha256_hex(pull_key)
            envelopes = [{"id": row["id"], "data": row["data"]} for row in rows]
            sent_ids = {row["id"] for row in rows}
        try:
            client = RelayClient(endpoint, timeout=RELAY_TIMEOUT)
            client.push(mailbox, push_key, pull_verifier, envelopes)
        except (RelayClientError, ValueError, OSError) as exc:
            with self._lock:
                state = self._load()
                state["relay"]["last_error"] = _clean(str(exc), 160)
                self._save(state, now)
                queued = self._queued_count(current)
            return {
                "ok": True,
                "pushed": 0,
                "status": "offline",
                "queued": queued,
                "message": (
                    "The relay did not answer. Sealed alerts stay in the local queue."
                ),
            }
        with self._lock:
            latest = self._load_outbox()
            remaining = [row for row in latest["rows"] if row["id"] not in sent_ids]
            latest["rows"] = remaining
            self._save_outbox(latest)
            state = self._load()
            state["relay"]["last_push_at"] = self._stamp(now)
            state["relay"]["last_error"] = ""
            self._save(state, now)
            queued = self._queued_count(current)
        return {
            "ok": True,
            "pushed": len(sent_ids),
            "status": "pushed",
            "queued": queued,
            "message": (
                f"Pushed {len(sent_ids)} sealed packet(s) to the relay. The "
                "relay holds ciphertext only. Delivery to the phone is not confirmed."
            ),
            "note": RELAY_NOTE,
        }

    def _queued_count(self, current: float) -> int:
        box = self._load_outbox()
        return sum(1 for row in box["rows"] if float(row.get("expires_at") or 0) > current)

    # -- packet-size audit ----------------------------------------------
    def audit_packet_sizes(self) -> Dict[str, Any]:
        """Measure worst-case sealed packets against the tiny-packet budget."""
        sample_key = bytes(range(32))
        aad = _relay_aad("sample-mailbox-0001")
        stamp = "2026-01-01T00:00:00Z"

        def measured(kind: str, fields: Mapping[str, Any]) -> int:
            raw = json.dumps(
                fields, separators=(",", ":"), ensure_ascii=False, sort_keys=True
            ).encode("utf-8")
            return len(seal(sample_key, raw, aad, nonce=b"\x00" * NONCE_LEN))

        alert_fields = {
            "kind": "alert",
            "id": "alert-ffffffffffff",
            "level": "critical",
            "title": "T" * 140,
            "body": "B" * 400,
            "created_at": stamp,
        }
        message_fields = {
            "kind": "message",
            "id": "msg-ffffffffffff",
            "title": "M" * 60,
            "text": "X" * 300,
            "created_at": stamp,
        }
        report_fields = {
            "kind": "report_summary",
            "date": "2026-01-01",
            "summary": "S" * 500,
            "created_at": stamp,
        }
        ack_fields = {
            "kind": "ack",
            "id": "pkt-ffffffffffffffff",
            "created_at": stamp,
        }
        rows = [
            {
                "kind": "alert",
                "limit": MAX_ALERT_BYTES,
                "bytes": measured("alert", alert_fields),
                "relayed": True,
                "note": "Warning and critical alerts are sealed and capped.",
            },
            {
                "kind": "message",
                "limit": MAX_MESSAGE_BYTES,
                "bytes": measured("message", message_fields),
                "relayed": True,
                "note": "Short text messages are sealed and capped.",
            },
            {
                "kind": "report_summary",
                "limit": MAX_REPORT_BYTES,
                "bytes": measured("report_summary", report_fields),
                "relayed": True,
                "note": "Only the nightly report summary goes to the relay; full text stays on the hub.",
            },
            {
                "kind": "ack",
                "limit": MAX_ACK_BYTES,
                "bytes": measured("ack", ack_fields),
                "relayed": True,
                "note": "Ack is a tiny control packet from the phone.",
            },
            {
                "kind": "video",
                "limit": 0,
                "bytes": 0,
                "relayed": False,
                "on_demand": True,
                "note": VIDEO_NOTE,
            },
            {
                "kind": "local_action",
                "limit": 0,
                "bytes": 0,
                "relayed": False,
                "note": "On the home Wi-Fi, local actions stay on the LAN and use no WAN bytes.",
            },
        ]
        for row in rows:
            if row["relayed"]:
                row["ok"] = bool(0 < row["bytes"] <= row["limit"])
            else:
                row["ok"] = row["bytes"] == 0
        alert_bytes = int(rows[0]["bytes"])
        message_bytes = int(rows[1]["bytes"])
        report_bytes = int(rows[2]["bytes"])
        daily_bytes = 20 * alert_bytes + 10 * message_bytes + 1 * report_bytes
        return {
            "ok": all(row["ok"] for row in rows),
            "rows": rows,
            "limits": dict(PACKET_LIMITS),
            "max_relayed_bytes": max(int(row["bytes"]) for row in rows if row["relayed"]),
            "daily_estimate": {
                "alerts_per_day": 20,
                "messages_per_day": 10,
                "reports_per_day": 1,
                "bytes_per_day": daily_bytes,
                "note": (
                    f"20 alerts, 10 messages and 1 report summary a day are "
                    f"about {daily_bytes} bytes on the WAN."
                ),
            },
            "video": {"relayed": False, "on_demand": True, "note": VIDEO_NOTE},
            "local_traffic_stays_on_lan": True,
            "updated_at": self._stamp(),
        }

    # -- snapshot --------------------------------------------------------
    def _wan_public(self, state: Mapping[str, Any]) -> Dict[str, Any]:
        mode = state["wan_mode"] if state["wan_mode"] in WAN_MODES else "unlimited"
        return {
            "mode": mode,
            "label": WAN_LABELS[mode],
            "alerts_tiny": True,
            "alert_packet_limit": MAX_ALERT_BYTES,
            "message_packet_limit": MAX_MESSAGE_BYTES,
            "report_packet_limit": MAX_REPORT_BYTES,
            "video_on_demand": True,
            "video_relayed": False,
            "local_traffic_never_leaves_lan": True,
            "note": WAN_NOTE,
        }

    def snapshot(self, now: Optional[float] = None) -> Dict[str, Any]:
        """Return public link state.  Keys and tokens are never included."""
        current = self._now(now)
        with self._lock:
            state = self._load()
            link = state["link"]
            path = link.get("path") if link.get("path") in PATHS else "unknown"
            next_retry_in = (
                int(math.ceil(max(0.0, float(link.get("next_retry_at") or 0.0) - current)))
                if path == "offline"
                else 0
            )
            paired = bool(state["device"].get("paired"))
            device = state["device"]
            tunnel = self._tunnel_public(state)
            relay_state = state["relay"]
            queued = self._queued_count(current)
            pairing_block = {
                "pending": bool(state["pairing"].get("pending")),
                "expires_in": max(
                    0, int(float(state["pairing"].get("expires_at") or 0) - current)
                )
                if state["pairing"].get("pending")
                else 0,
            }
            return {
                "ok": True,
                "paired": paired,
                "device": {
                    "label": device.get("label") if paired else "",
                    "paired_at": device.get("paired_at") if paired else "",
                },
                "pairing": pairing_block,
                "path": path,
                "path_label": PATH_LABELS.get(path, "Not checked"),
                "local_only": path == "lan",
                "relay_used": path == "relay",
                "lan_available": bool(link.get("lan_up")),
                "wan_available": bool(link.get("wan_up")),
                "reconnecting": bool(path == "offline" and int(link.get("attempt") or 0) > 0),
                "reconnect_attempt": int(link.get("attempt") or 0),
                "next_retry_in": next_retry_in,
                "message": str(link.get("message") or ""),
                "history": [
                    {
                        "path": str(item.get("path") or ""),
                        "at": str(item.get("at") or ""),
                    }
                    for item in link.get("history") or []
                    if isinstance(item, Mapping)
                ],
                "tunnel": tunnel,
                "relay": {
                    "configured": bool(relay_state.get("endpoint")),
                    "endpoint": str(relay_state.get("endpoint") or ""),
                    "queued": queued,
                    "last_push_at": str(relay_state.get("last_push_at") or ""),
                    "last_error": str(relay_state.get("last_error") or ""),
                    "note": RELAY_NOTE,
                },
                "wan": self._wan_public(state),
                "personal_phone": personal_phone_status(),
                "note": LINK_NOTE,
                "updated_at": current,
            }

    def status(self) -> Dict[str, Any]:
        """Short alias used by callers that just need the public snapshot."""
        return self.snapshot()


__all__ = [
    "CompanionLink",
    "CompanionLinkError",
    "DEFAULT_LAN_CIDRS",
    "MAX_ACK_BYTES",
    "MAX_ALERT_BYTES",
    "MAX_MESSAGE_BYTES",
    "MAX_REPORT_BYTES",
    "PACKET_LIMITS",
    "PAIR_PREFIX",
    "PATH_LABELS",
    "PERSONAL_PHONE_POLICY",
    "PERSONAL_PHONE_REFUSED_ACTIONS",
    "PERSISTENT_KEEPALIVE",
    "TUNNEL_SUBNET",
    "WAN_LABELS",
    "WAN_MODES",
    "b64d",
    "b64e",
    "derive_shared_key",
    "generate_keypair",
    "open_sealed",
    "parse_pairing_qr",
    "personal_phone_status",
    "refuses_personal_phone_action",
    "seal",
    "x25519",
    "x25519_public",
]
