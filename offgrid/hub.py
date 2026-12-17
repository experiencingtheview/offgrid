"""OffGrid Hub: a secure private mesh for friends and whole villages.

The idea is Meshtastic's, at the level of learning and community instead of
radio. Each OffGrid installation is a node. A node talks to the friends it
explicitly invited, and every node relays envelopes for the others, so A can
reach C through B. Envelopes carry a hop limit and are deduplicated, so a
mesh settles quickly and a loop cannot spin forever. There is no fixed limit
on the number of nodes, linked peers, channel members, wardens or
acknowledgements; each node keeps only its own bounded history and queue, and
larger areas grow by adding nodes, relays and channels.

What crosses the mesh:

- accepted lessons, imported on the far side as **pending** notes that stay
  inert until a local human accepts them;
- debugging help requests, the answers to them, and small mesh pings;
- pending self-improvement requests offered for a friend's opinion, plus the
  advisory verdict that friend sends back. A remote reply never applies code;
- village channels: group messages sealed with a channel key;
- village alerts: sealed alerts from authorised wardens, with expiry and
  acknowledgements;
- drone reports: sealed position/status reports from drone nodes;
- direct messages between linked nodes.

Security that is enforced, not just documented:

- every node has an Ed25519 signing key and an X25519 key-exchange key. Its
  node id is a fingerprint of the signing key;
- every envelope is signed by its origin and verified by every relay, so a
  friend cannot forge another node's name or change a payload;
- direct messages, answers, reviews, channel messages, alerts, drone reports
  and acknowledgements are encrypted (X25519 + ChaCha20-Poly1305 for direct
  payloads, ChaCha20-Poly1305 with a channel key for shared channels).
  Broadcast learning and help requests are signed but not confidential;
- every HTTP request needs a bearer token exchanged through a single-use,
  expiring invite code; a handshake proves the friend's key matches the code;
- public peers must use ``https://``. Plain HTTP needs ``--allow-http`` or
  ``hub_allow_http`` on a trusted network. Application encryption protects
  sealed payloads even on plain HTTP, but a link token can be sniffed there;
- messages from friends are data. They are stored locally, never executed and
  never put into an agent prompt. Incoming lessons pass the pending gate, and
  friend reviews are advisory only;
- per-peer rate limits, strict size limits, timestamp checks and bounded
  queues protect a node from floods and stale replays;
- audit events never contain tokens, keys or message bodies.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import socket
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .config import Config
from .keyrotation import SecurityGuard
from .memory import MemoryStore
from .meshcrypto import (
    CryptoError,
    b64d,
    b64e,
    canonical_bytes,
    derive_node_id,
    ed25519_public,
    ed25519_sign,
    ed25519_verify,
    fine_print,
    new_box_private,
    new_channel_key,
    new_signing_seed,
    open_box,
    open_sym,
    seal_box,
    seal_sym,
    x25519_public,
)
from .private import append_private_text, ensure_private_dir, harden_file, write_private_text
from .sync import import_bundle, is_loopback_url, network_allowed

try:  # POSIX advisory lock for peers.json
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]
try:  # Windows advisory lock for peers.json
    import msvcrt
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore[assignment]

VERSION = 2
DEFAULT_PORT = 8779
DISCOVERY_OFFSET = 1  # UDP beacon port is the hub port + 1, like fleet
BEACON = b"OFFGRID-HUB?/1"
MAX_BODY = 1024 * 1024
MAX_EVENT_BYTES = 512 * 1024
MAX_HOPS = 6
MAX_INVITES = 128
MAX_CODE_CHARS = 8192
MAX_INBOX = 5000
MAX_LESSONS = 1000
MAX_LESSON_PAYLOAD = 768 * 1024
MAX_QUESTION = 4000
MAX_ANSWER = 8000
MAX_NOTE = 2000
MAX_DIFF = 120000
MAX_SUMMARY = 4000
MAX_FILES = 200
MAX_CHANNEL_TEXT = 4000
MAX_ALERT_TEXT = 500
MAX_DRONE_NOTE = 500
MAX_ALERTS = 2000
MAX_CHANNEL_MSGS = 5000
MAX_OUTBOX = 2000
MAX_OUTBOX_PER_PEER = 200
MAX_STORED_AGE = 14 * 86400
MAX_FUTURE_SKEW = 300
INVITE_TTL = 7 * 86400
CHANNEL_INVITE_TTL = 7 * 86400
QUEUE_TTL = 3 * 86400
RATE_BURST = 240
RATE_PER_SECOND = 4.0
AUTH_BURST = 60
AUTH_PER_SECOND = 0.5
ALERT_LEVELS = ("info", "warning", "emergency")
ALERT_DEFAULT_MINUTES = {"info": 60, "warning": 240, "emergency": 720}
MAX_ALERT_MINUTES = 7 * 24 * 60
DRONE_STATUSES = ("ok", "patrol", "low_battery", "alert", "lost_link", "offline")
MAX_CONNECTIONS = 128
HANDSHAKE_BURST = 20
HANDSHAKE_PER_SECOND = 0.2
INVITE_VERSION = 2
CHANNEL_INVITE_VERSION = 2

INFO_PATH = "/hub/v1/info"
HANDSHAKE_PATH = "/hub/v1/handshake"
ENVELOPE_PATH = "/hub/v1/envelope"
KINDS = (
    "ping",
    "pong",
    "lesson_batch",
    "help_request",
    "help_answer",
    "improve_share",
    "improve_review",
    "direct_msg",
    "channel_msg",
    "alert",
    "alert_ack",
    "drone_report",
)
PRIVATE_KINDS = (
    "help_answer",
    "improve_review",
    "direct_msg",
    "channel_msg",
    "alert",
    "alert_ack",
    "drone_report",
)

_ID_RE = re.compile(r"^[0-9a-f]{8,64}$")
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
_CHANNEL_ID_RE = re.compile(r"^[0-9a-f]{16}$")
_NODE_ID_RE = re.compile(r"^[0-9a-f]{24}$")
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
_ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07]*(?:\x07|\x1b\\)|\x1b[@-_]")
_SIG_CONTEXT = "offgrid-hub-envelope-v2"
_JOIN_CONTEXT = "offgrid-hub-join-v2"
_JOIN_ACK_CONTEXT = "offgrid-hub-join-ack-v2"
_CHANNEL_INVITE_CONTEXT = "offgrid-hub-channel-invite-v2"
_CHANNEL_ROSTER_CONTEXT = "offgrid-hub-channel-roster-v2"
_ALERT_ACK_CONTEXT = "offgrid-hub-alert-ack-v2"


class HubError(Exception):
    """A hub operation could not be completed safely."""


class HubUnreachable(HubError):
    """A peer could not be reached right now; a durable envelope may be queued."""


class HubRateLimited(HubError):
    """A peer or address sent too many requests in a short time."""


@contextlib.contextmanager
def _file_lock(lock_path: Path):
    """Serialise ``peers.json`` read-modify-write across processes.

    The server and a CLI command may run at the same time. Without a lock the
    last writer would silently drop the other's invite, removal or result.
    """
    handle = None
    try:
        ensure_private_dir(lock_path.parent)
        handle = open(lock_path, "a+b")
        harden_file(lock_path)
        if fcntl is not None:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        elif msvcrt is not None:
            handle.seek(0)
            if handle.read(1) == b"":
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
    except OSError:
        # If locking is unavailable, continue rather than refusing to work.
        pass
    try:
        yield
    finally:
        if handle is not None:
            try:
                if fcntl is not None:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                elif msvcrt is not None:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
            handle.close()


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def printable(text: Any, limit: int = 400) -> str:
    """Text that is safe to print in a terminal from an untrusted friend.

    Escape sequences and control characters are removed, so a message from a
    peer cannot repaint the terminal or overwrite earlier lines. Newlines and
    tabs are kept because diffs and help questions need them.
    """
    raw = _ANSI_RE.sub("", str(text or ""))
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    try:
        raw.encode("utf-8")
    except UnicodeEncodeError:
        raw = raw.encode("utf-8", "replace").decode("utf-8")
    cleaned = "".join(
        ch for ch in raw if ch in "\n\t" or (ord(ch) >= 32 and ord(ch) != 127)
    )
    limit = int(limit or 0)
    if limit and len(cleaned) > limit:
        if limit <= 1:
            return cleaned[:limit]
        return cleaned[: limit - 1].rstrip() + "\u2026"
    return cleaned


def clean_name(value: Any, fallback: str = "offgrid") -> str:
    """A short single-line node or peer name."""
    text = printable(value, 48).replace("\n", " ").replace("\t", " ")
    text = " ".join(text.split())
    return text or fallback


def lan_address() -> str:
    """Best-effort LAN address, used only to suggest a copyable URL."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(("10.255.255.255", 1))
            return sock.getsockname()[0]
        finally:
            sock.close()
    except OSError:
        return ""


def validate_hub_url(url: str, allow_http: bool = False) -> str:
    """Normalise a hub URL before a token is ever sent to it."""
    url = (url or "").strip().rstrip("/")
    if not url:
        raise HubError("hub URL is required")
    try:
        url.encode("utf-8")
    except UnicodeEncodeError:
        raise HubError("hub URL contains invalid characters") from None
    if any(ord(ch) <= 32 or ord(ch) == 127 for ch in url):
        raise HubError("hub URL must not contain spaces or control characters")
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        raise HubError("hub URL is not valid") from None
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise HubError("hub must be an http:// or https:// URL with a host")
    if parsed.username or parsed.password:
        raise HubError("hub URLs must not contain credentials; the token is the credential")
    if parsed.scheme == "http" and not allow_http and not is_loopback_url(url):
        raise HubError(
            "refusing plain HTTP to a non-loopback hub; use https://, or pass "
            "--allow-http only on a trusted network"
        )
    return url


def hub_dir(config: Config) -> Path:
    return Path(config.workspace) / getattr(config, "hub_dir", ".offgrid/hub")


def hub_peer_count(config: Config) -> int:
    """How many friend hubs this workspace is linked to. Never raises."""
    payload = _read_peers_file(hub_dir(config) / "peers.json")
    peers = payload.get("peers") if isinstance(payload, dict) else None
    return len(peers) if isinstance(peers, list) else 0


def _read_peers_file(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


# ---------------------------------------------------------------------------
# identity, invites and friend links
# ---------------------------------------------------------------------------
class Identity:
    """This node's stable id, display name and private keys (hub dir, 0600).

    The node id is derived from the Ed25519 public key, so nobody can claim
    another node's id without its private signing key. The X25519 private key
    decrypts payloads addressed to this node with its public box key.
    """

    def __init__(
        self,
        node_id: str,
        name: str,
        created: float,
        sign_priv: bytes,
        box_priv: bytes,
        path: Optional[Path] = None,
    ) -> None:
        self.node_id = node_id
        self.name = name
        self.created = float(created)
        self.sign_priv = bytes(sign_priv)
        self.box_priv = bytes(box_priv)
        self.sign_pub = ed25519_public(self.sign_priv)
        self.box_pub = x25519_public(self.box_priv)
        self.path = path

    @classmethod
    def generate(cls, name: str = "offgrid", path: Optional[Path] = None) -> "Identity":
        """Create a fresh identity in memory (used by tests and first run)."""
        sign_priv = new_signing_seed()
        box_priv = new_box_private()
        return cls(
            node_id=derive_node_id(ed25519_public(sign_priv)),
            name=clean_name(name, "offgrid"),
            created=time.time(),
            sign_priv=sign_priv,
            box_priv=box_priv,
            path=path,
        )

    def sign(self, message: bytes) -> str:
        return b64e(ed25519_sign(self.sign_priv, message))

    @classmethod
    def load(cls, directory: Path, name: str = "") -> "Identity":
        path = directory / "identity.json"
        chosen = clean_name(name, "") if name else ""
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except OSError as exc:
                raise HubError(f"could not read {path}: {exc}") from None
            except ValueError:
                raise HubError(f"{path} is not valid JSON") from None
            if not isinstance(data, dict):
                raise HubError(f"{path} must contain a JSON object")
            sign_priv: Optional[bytes] = None
            box_priv: Optional[bytes] = None
            legacy = False
            try:
                if data.get("sign_priv") and data.get("box_priv"):
                    sign_priv = b64d(str(data["sign_priv"]))
                    box_priv = b64d(str(data["box_priv"]))
                elif data.get("node_id"):
                    # An older, key-less identity: keep the name, make keys and a
                    # key-bound node id. Old invites and links must be re-made.
                    legacy = True
                    sign_priv = new_signing_seed()
                    box_priv = new_box_private()
            except CryptoError:
                raise HubError(
                    f"{path} has invalid keys; move it aside to create a new identity"
                ) from None
            if (
                sign_priv is None
                or box_priv is None
                or len(sign_priv) != 32
                or len(box_priv) != 32
            ):
                raise HubError(
                    f"{path} has an invalid node_id; move it aside to create a new identity"
                )
            derived = derive_node_id(ed25519_public(sign_priv))
            stored_id = str(data.get("node_id") or "")
            if not legacy and stored_id != derived:
                raise HubError(
                    f"{path} has an invalid node_id; move it aside to create a new identity"
                )
            identity = cls(
                node_id=derived,
                name=clean_name(data.get("name"), socket.gethostname() or "offgrid"),
                created=float(data.get("created") or time.time()),
                sign_priv=sign_priv,
                box_priv=box_priv,
                path=path,
            )
            if chosen and chosen != identity.name:
                identity.name = chosen
                identity.save()
            elif legacy:
                identity.save()
            return identity
        identity = cls.generate(
            chosen or clean_name(socket.gethostname(), "offgrid"), path=path
        )
        identity.save()
        return identity

    def save(self) -> None:
        if self.path is None:
            return
        ensure_private_dir(self.path.parent)
        data = {
            "offgrid_hub": VERSION,
            "version": 2,
            "node_id": self.node_id,
            "name": self.name,
            "created": self.created,
            "sign_priv": b64e(self.sign_priv),
            "box_priv": b64e(self.box_priv),
            "sign_pub": b64e(self.sign_pub),
            "box_pub": b64e(self.box_pub),
        }
        try:
            write_private_text(
                self.path, json.dumps(data, indent=2, ensure_ascii=False) + "\n"
            )
        except OSError as exc:
            raise HubError(f"could not write {self.path}: {exc}") from None


def _token_hash(token: str) -> str:
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()


def handshake_request(identity: Identity, token: str, url: str) -> Dict[str, Any]:
    """The signed body a joining node sends to the inviter's handshake endpoint."""
    box = b64e(identity.box_pub)
    body: Dict[str, Any] = {
        "name": identity.name,
        "node_id": identity.node_id,
        "url": url,
        "pub": b64e(identity.sign_pub),
        "box": box,
    }
    try:
        proof = canonical_bytes(
            {
                "context": _JOIN_CONTEXT,
                "node_id": identity.node_id,
                "box": box,
                "url": url,
                "token": _token_hash(token),
            }
        )
    except (TypeError, ValueError, UnicodeEncodeError):
        raise HubError("handshake fields are not valid text") from None
    body["proof"] = identity.sign(proof)
    return body


def verify_handshake(body: Dict[str, Any], token: str, allow_http: bool = False) -> Dict[str, Any]:
    """Check a joining node's keys, node id, URL and signature."""
    node_id = str(body.get("node_id") or "")
    pub = str(body.get("pub") or "")
    box = str(body.get("box") or "")
    proof = str(body.get("proof") or "")
    if not _ID_RE.fullmatch(node_id):
        raise HubError("invalid node_id")
    try:
        pub_bytes = b64d(pub)
        box_bytes = b64d(box)
        sig_bytes = b64d(proof)
    except CryptoError:
        raise HubError("handshake keys or proof are invalid") from None
    if len(pub_bytes) != 32 or len(box_bytes) != 32 or len(sig_bytes) != 64:
        raise HubError("handshake keys or proof are invalid")
    if derive_node_id(pub_bytes) != node_id:
        raise HubError("node_id does not match its public key")
    url = validate_hub_url(str(body.get("url") or ""), allow_http=allow_http)
    try:
        expected = canonical_bytes(
            {
                "context": _JOIN_CONTEXT,
                "node_id": node_id,
                "box": box,
                "url": url,
                "token": _token_hash(token),
            }
        )
    except (TypeError, ValueError, UnicodeEncodeError):
        raise HubError("handshake fields are not valid text") from None
    if not ed25519_verify(pub_bytes, expected, sig_bytes):
        raise HubError("handshake proof is invalid")
    return {
        "name": clean_name(body.get("name"), "friend"),
        "node_id": node_id,
        "url": url,
        "pub": pub,
        "box": box,
    }


def public_peer(peer: Dict[str, Any]) -> Dict[str, Any]:
    """A peer as it may be shown or printed: never includes the token."""
    return {
        "name": str(peer.get("name") or ""),
        "node_id": str(peer.get("node_id") or ""),
        "url": str(peer.get("url") or ""),
        "pub": str(peer.get("pub") or ""),
        "box": str(peer.get("box") or ""),
        "added": float(peer.get("added") or 0.0),
        "last_seen": float(peer.get("last_seen") or 0.0),
        "last_error": str(peer.get("last_error") or "")[:200],
    }


class PeerBook:
    """Friend links and unused invites in ``peers.json`` (mode 0600).

    Each friend has one symmetric link token, created with the invite and
    exchanged through the invite code. Removing a friend removes the token, so
    their requests stop being accepted here.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._lock_path = path.with_suffix(".lock")
        self._peers: List[Dict[str, Any]] = []
        self._invites: List[Dict[str, Any]] = []
        self._raw = ""
        with self._lock:
            self._refresh()

    # -- loading and saving ------------------------------------------------
    def _refresh(self) -> None:
        """Re-read the file when it changed on disk (another process wrote it)."""
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            raw = ""
        except OSError as exc:
            raise HubError(f"could not read {self.path}: {exc}") from None
        if raw == self._raw:
            return
        peers: List[Dict[str, Any]] = []
        invites: List[Dict[str, Any]] = []
        if raw.strip():
            try:
                data = json.loads(raw)
            except ValueError:
                raise HubError(f"{self.path} is not valid JSON") from None
            if not isinstance(data, dict):
                raise HubError(f"{self.path} must contain a JSON object")
            raw_peers = data.get("peers")
            if isinstance(raw_peers, list):
                for item in raw_peers:
                    if not isinstance(item, dict):
                        continue
                    name = clean_name(item.get("name"), "")
                    token = str(item.get("token") or "")
                    url = str(item.get("url") or "")
                    if not name or not token or not url:
                        continue
                    peers.append(
                        {
                            "name": name,
                            "node_id": str(item.get("node_id") or ""),
                            "url": url.rstrip("/"),
                            "token": token,
                            "pub": str(item.get("pub") or ""),
                            "box": str(item.get("box") or ""),
                            "remote_name": clean_name(item.get("remote_name"), ""),
                            "added": float(item.get("added") or 0.0),
                            "last_seen": float(item.get("last_seen") or 0.0),
                            "last_error": str(item.get("last_error") or "")[:200],
                        }
                    )
            raw_invites = data.get("invites")
            if isinstance(raw_invites, list):
                for item in raw_invites:
                    if not isinstance(item, dict):
                        continue
                    name = clean_name(item.get("name"), "")
                    token = str(item.get("token") or "")
                    if not name or not token:
                        continue
                    invites.append(
                        {
                            "name": name,
                            "token": token,
                            "created": float(item.get("created") or 0.0),
                            "exp": float(item.get("exp") or 0.0),
                        }
                    )
        self._peers = peers
        self._invites = invites
        self._raw = raw

    def _save(self) -> None:
        ensure_private_dir(self.path.parent)
        data = {
            "version": VERSION,
            "peers": self._peers,
            "invites": self._invites,
        }
        text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
        temporary = self.path.with_name(
            f".{self.path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
        )
        try:
            # Atomic replace: a reader never sees a half-written peers.json.
            write_private_text(temporary, text)
            os.replace(str(temporary), str(self.path))
        except OSError as exc:
            try:
                temporary.unlink()
            except OSError:
                pass
            raise HubError(f"could not write {self.path}: {exc}") from None
        self._raw = text

    def _unique_name(self, name: str) -> str:
        """A display label that no other peer uses, so two friends never collide."""
        taken = {peer["name"].casefold() for peer in self._peers}
        if name.casefold() not in taken:
            return name
        base = name[:40].rstrip() or "friend"
        for index in range(2, 1000):
            candidate = f"{base} ({index})"
            if candidate.casefold() not in taken:
                return candidate
        raise HubError("too many peers with a similar name; rename one first")

    # -- reading -----------------------------------------------------------
    def peers(self) -> List[Dict[str, Any]]:
        with self._lock:
            self._refresh()
            return [dict(peer) for peer in self._peers]

    def invites(self) -> List[Dict[str, Any]]:
        with self._lock:
            self._refresh()
            now = time.time()
            return [dict(invite) for invite in self._invites if invite.get("exp", 0.0) > now]

    def get(self, name: str) -> Optional[Dict[str, Any]]:
        wanted = clean_name(name, "").casefold()
        with self._lock:
            self._refresh()
            for peer in self._peers:
                if peer["name"].casefold() == wanted:
                    return dict(peer)
        return None

    def find_by_token(self, token: str) -> Optional[Dict[str, Any]]:
        if not token:
            return None
        with self._lock:
            self._refresh()
            for peer in self._peers:
                if hmac.compare_digest(peer["token"], token):
                    return dict(peer)
        return None

    def find_by_node(self, node_id: str) -> Optional[Dict[str, Any]]:
        if not node_id:
            return None
        with self._lock:
            self._refresh()
            for peer in self._peers:
                if peer.get("node_id") == node_id:
                    return dict(peer)
        return None

    def find_invite(self, token: str) -> Optional[Dict[str, Any]]:
        if not token:
            return None
        with self._lock:
            self._refresh()
            now = time.time()
            for invite in self._invites:
                if float(invite.get("exp") or 0.0) <= now:
                    continue
                if hmac.compare_digest(invite["token"], token):
                    return dict(invite)
        return None

    # -- changing ----------------------------------------------------------
    def add_invite(self, name: str, token: str, expires_at: float = 0.0) -> None:
        if not _TOKEN_RE.fullmatch(token or ""):
            raise HubError("invite token must be 16 to 128 URL-safe characters")
        now = time.time()
        expires = float(expires_at) if expires_at else now + INVITE_TTL
        if expires <= now:
            raise HubError("invite expiry must be in the future")
        with self._lock:
            with _file_lock(self._lock_path):
                self._refresh()
                if any(peer["name"].casefold() == name.casefold() for peer in self._peers):
                    raise HubError(
                        f"a peer named {name!r} already exists; remove it first to re-invite"
                    )
                self._invites = [
                    invite
                    for invite in self._invites
                    if invite["name"].casefold() != name.casefold()
                    and float(invite.get("exp") or 0.0) > now
                ]
                if len(self._invites) >= MAX_INVITES:
                    raise HubError("too many unused invites; let a friend join or re-run invite")
                self._invites.append(
                    {"name": name, "token": token, "created": now, "exp": expires}
                )
                self._save()

    def register(
        self,
        token: str,
        node_id: str,
        url: str,
        remote_name: str,
        pub: str = "",
        box: str = "",
    ) -> Tuple[Dict[str, Any], bool]:
        """Turn an invite token into a peer, or refresh an existing friend link."""
        now = time.time()
        with self._lock:
            with _file_lock(self._lock_path):
                self._refresh()
                for invite in self._invites:
                    if float(invite.get("exp") or 0.0) <= now:
                        continue
                    if hmac.compare_digest(invite["token"], token):
                        existing = next(
                            (p for p in self._peers if node_id and p["node_id"] == node_id),
                            None,
                        )
                        if existing is not None:
                            existing.update(
                                {
                                    "node_id": node_id,
                                    "url": url,
                                    "token": token,
                                    "pub": pub or existing.get("pub", ""),
                                    "box": box or existing.get("box", ""),
                                    "remote_name": remote_name,
                                    "last_error": "",
                                }
                            )
                            peer = existing
                        else:
                            peer = {
                                "name": self._unique_name(invite["name"]),
                                "node_id": node_id,
                                "url": url,
                                "token": token,
                                "pub": pub,
                                "box": box,
                                "remote_name": remote_name,
                                "added": now,
                                "last_seen": 0.0,
                                "last_error": "",
                            }
                            self._peers.append(peer)
                        self._invites = [
                            item
                            for item in self._invites
                            if not hmac.compare_digest(item["token"], token)
                        ]
                        self._save()
                        return dict(peer), True
                for peer in self._peers:
                    if hmac.compare_digest(peer["token"], token):
                        peer["node_id"] = node_id
                        peer["url"] = url
                        peer["pub"] = pub or peer.get("pub", "")
                        peer["box"] = box or peer.get("box", "")
                        peer["remote_name"] = remote_name
                        self._save()
                        return dict(peer), False
        raise HubError("unknown hub token")

    def upsert_peer(
        self,
        name: str,
        node_id: str,
        url: str,
        token: str,
        remote_name: str = "",
        pub: str = "",
        box: str = "",
    ) -> Dict[str, Any]:
        """Add or refresh a friend link after a successful join handshake.

        Peers are identified by node id, not by display name, so two friends
        whose machines share a hostname both stay linked.
        """
        with self._lock:
            with _file_lock(self._lock_path):
                self._refresh()
                existing = next(
                    (p for p in self._peers if node_id and p["node_id"] == node_id), None
                )
                if existing is not None:
                    existing.update(
                        {
                            "url": url,
                            "token": token,
                            "pub": pub or existing.get("pub", ""),
                            "box": box or existing.get("box", ""),
                            "remote_name": remote_name,
                            "last_error": "",
                        }
                    )
                    taken = {
                        p["name"].casefold() for p in self._peers if p is not existing
                    }
                    if (
                        name
                        and name.casefold() != existing["name"].casefold()
                        and name.casefold() not in taken
                    ):
                        existing["name"] = name
                    peer = existing
                else:
                    peer = {
                        "name": self._unique_name(name),
                        "node_id": node_id,
                        "url": url,
                        "token": token,
                        "pub": pub,
                        "box": box,
                        "remote_name": remote_name,
                        "added": time.time(),
                        "last_seen": 0.0,
                        "last_error": "",
                    }
                    self._peers.append(peer)
                self._save()
                return dict(peer)

    def remove_peer(self, name: str) -> bool:
        wanted = clean_name(name, "").casefold()
        with self._lock:
            with _file_lock(self._lock_path):
                self._refresh()
                before = len(self._peers)
                self._peers = [p for p in self._peers if p["name"].casefold() != wanted]
                removed = len(self._peers) != before
                if removed:
                    self._save()
                return removed

    def note_result(self, name: str, ok: bool, error: str = "") -> None:
        self.note_results([(name, ok, error)])

    def note_results(self, updates: Iterable[Tuple[str, bool, str]]) -> None:
        """Record several send results with one private write."""
        changed = False
        with self._lock:
            with _file_lock(self._lock_path):
                self._refresh()
                for name, ok, error in updates:
                    wanted = clean_name(name, "").casefold()
                    peer = next(
                        (p for p in self._peers if p["name"].casefold() == wanted), None
                    )
                    if peer is None:
                        continue
                    if ok:
                        peer["last_seen"] = time.time()
                        peer["last_error"] = ""
                    else:
                        peer["last_error"] = printable(error, 200)
                    changed = True
                if changed:
                    self._save()


def encode_invite(payload: Dict[str, Any]) -> str:
    raw = json.dumps(
        payload, separators=(",", ":"), sort_keys=True, ensure_ascii=False
    ).encode("utf-8")
    return b64e(raw)


def _decode_code_json(code: str) -> Dict[str, Any]:
    text = "".join(str(code or "").split())
    if not text or len(text) > MAX_CODE_CHARS:
        raise HubError("code is empty or too long")
    try:
        raw = b64d(text)
        data = json.loads(raw.decode("utf-8"))
    except (CryptoError, ValueError, UnicodeDecodeError):
        raise HubError("code is not valid; copy the whole code again") from None
    if not isinstance(data, dict):
        raise HubError("code is not valid; copy the whole code again")
    return data


def decode_invite(code: str) -> Dict[str, Any]:
    """Read a one-time invite code and check its keys, node id and expiry."""
    data = _decode_code_json(code)
    if data.get("offgrid_hub") != INVITE_VERSION:
        raise HubError("not an OffGrid hub invite code (or made by an older hub)")
    url = str(data.get("url") or "").strip().rstrip("/")
    token = str(data.get("token") or "")
    node_id = str(data.get("node_id") or "")
    name = clean_name(data.get("name"), "")
    if not url or not _TOKEN_RE.fullmatch(token):
        raise HubError("invite code is missing its hub URL or token")
    if not _ID_RE.fullmatch(node_id):
        raise HubError("invite code has an invalid node id")
    try:
        pub = b64d(str(data.get("pub") or ""))
        box = b64d(str(data.get("box") or ""))
    except CryptoError:
        raise HubError("invite code has invalid keys") from None
    if len(pub) != 32 or len(box) != 32 or derive_node_id(pub) != node_id:
        raise HubError("invite code has invalid keys or node id")
    exp = data.get("exp")
    if isinstance(exp, bool) or not isinstance(exp, (int, float)) or not math.isfinite(exp):
        raise HubError("invite code has no valid expiry")
    if float(exp) <= time.time():
        raise HubError("invite code has expired; ask for a new one")
    return {
        "url": url,
        "token": token,
        "node_id": node_id,
        "name": name or "friend",
        "pub": b64e(pub),
        "box": b64e(box),
        "exp": float(exp),
    }


def encode_channel_invite(payload: Dict[str, Any]) -> str:
    return encode_invite(payload)


def derive_channel_id(kind: str, key_b64: str, owner: str) -> str:
    """Bind a channel id to its kind, key and creator node id."""
    raw = f"offgrid-hub-channel-v2|{kind}|{key_b64}|{owner}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def _channel_roster_bytes(data: Dict[str, Any]) -> bytes:
    return canonical_bytes(
        {
            "context": _CHANNEL_ROSTER_CONTEXT,
            "id": data["id"],
            "name": data["name"],
            "kind": data["kind"],
            "key": data["key"],
            "owner": data["owner"],
            "owner_pub": data["owner_pub"],
            "wardens": list(data["wardens"]),
        }
    )


def _channel_invite_bytes(data: Dict[str, Any]) -> bytes:
    return canonical_bytes(
        {
            "context": _CHANNEL_INVITE_CONTEXT,
            "offgrid_hub_channel": CHANNEL_INVITE_VERSION,
            "id": data["id"],
            "name": data["name"],
            "kind": data["kind"],
            "key": data["key"],
            "owner": data["owner"],
            "owner_pub": data["owner_pub"],
            "wardens": list(data["wardens"]),
            "by": data["by"],
            "by_pub": data["by_pub"],
            "exp": float(data["exp"]),
            "roster_sig": data.get("roster_sig") or "",
        }
    )


def _decode_key32(value: Any) -> Optional[bytes]:
    try:
        raw = b64d(str(value or ""))
    except CryptoError:
        return None
    return raw if len(raw) == 32 else None


def _decode_sig64(value: Any) -> Optional[bytes]:
    try:
        raw = b64d(str(value or ""))
    except CryptoError:
        return None
    return raw if len(raw) == 64 else None


def decode_channel_invite(code: str) -> Dict[str, Any]:
    """Read and verify a signed channel invite code (it carries the channel key)."""
    data = _decode_code_json(code)
    if data.get("offgrid_hub_channel") != CHANNEL_INVITE_VERSION:
        raise HubError("not an OffGrid channel invite code (or made by an older hub)")
    channel_id = str(data.get("id") or "")
    name = clean_name(data.get("name"), "")
    kind = str(data.get("kind") or "").lower()
    if not _CHANNEL_ID_RE.fullmatch(channel_id) or not name:
        raise HubError("channel invite code is missing its id or name")
    if kind not in ("chat", "alert"):
        raise HubError("channel invite code has an invalid kind")
    key = _decode_key32(data.get("key"))
    if key is None:
        raise HubError("channel invite code has an invalid key")
    key_b64 = b64e(key)
    owner = str(data.get("owner") or "").lower()
    owner_pub_b64 = str(data.get("owner_pub") or "")
    owner_pub = _decode_key32(owner_pub_b64)
    if (
        not _NODE_ID_RE.fullmatch(owner)
        or owner_pub is None
        or derive_node_id(owner_pub) != owner
    ):
        raise HubError("channel invite code has an invalid owner key or node id")
    by = str(data.get("by") or "").lower()
    by_pub_b64 = str(data.get("by_pub") or "")
    by_pub = _decode_key32(by_pub_b64)
    if not _NODE_ID_RE.fullmatch(by) or by_pub is None or derive_node_id(by_pub) != by:
        raise HubError("channel invite code has an invalid signer key or node id")
    wardens_raw = data.get("wardens") or []
    if not isinstance(wardens_raw, list):
        raise HubError("channel invite code has an invalid warden list")
    wardens: List[str] = []
    for item in wardens_raw:
        node_id = str(item or "").lower()
        if not _NODE_ID_RE.fullmatch(node_id):
            raise HubError("channel invite code has an invalid warden node id")
        if node_id not in wardens:
            wardens.append(node_id)
    if kind == "chat":
        if wardens:
            raise HubError("chat channels have no wardens")
    else:
        if owner not in wardens:
            raise HubError("alert channel invite code must list its owner as a warden")
        if by not in wardens:
            raise HubError("only the channel owner or a warden can invite to this alert channel")
    if derive_channel_id(kind, key_b64, owner) != channel_id:
        raise HubError("channel invite code does not match its channel key and owner")
    exp = data.get("exp")
    if isinstance(exp, bool) or not isinstance(exp, (int, float)) or not math.isfinite(exp):
        raise HubError("channel invite code has no valid expiry")
    exp = float(exp)
    roster_sig = str(data.get("roster_sig") or "")
    core = {
        "id": channel_id,
        "name": name,
        "kind": kind,
        "key": key_b64,
        "owner": owner,
        "owner_pub": b64e(owner_pub),
        "wardens": wardens,
    }
    if kind == "alert":
        roster_raw = _decode_sig64(roster_sig)
        if roster_raw is None or not ed25519_verify(
            owner_pub, _channel_roster_bytes(core), roster_raw
        ):
            raise HubError(
                "alert channel roster signature is not valid; ask the channel owner for a fresh code"
            )
    elif roster_sig:
        raise HubError("chat channel invite code has an unexpected roster signature")
    invited = {
        **core,
        "owner_pub": b64e(owner_pub),
        "by": by,
        "by_pub": b64e(by_pub),
        "exp": exp,
        "roster_sig": roster_sig,
    }
    sig_raw = _decode_sig64(data.get("sig"))
    if sig_raw is None or not ed25519_verify(
        by_pub, _channel_invite_bytes(invited), sig_raw
    ):
        raise HubError("channel invite signature is not valid")
    if exp <= time.time():
        raise HubError("channel invite code has expired; ask for a new one")
    invited["sig"] = str(data.get("sig") or "")
    return invited


# ---------------------------------------------------------------------------
# envelopes
# ---------------------------------------------------------------------------
def _envelope_body(env: Dict[str, Any]) -> Dict[str, Any]:
    """The fields covered by the origin signature (ttl and sig are mutable)."""
    return {
        "context": _SIG_CONTEXT,
        "offgrid": env.get("offgrid"),
        "hub": env.get("hub"),
        "id": env.get("id"),
        "origin": env.get("origin"),
        "origin_name": env.get("origin_name"),
        "origin_pub": env.get("origin_pub"),
        "origin_box": env.get("origin_box"),
        "to": env.get("to"),
        "kind": env.get("kind"),
        "created": env.get("created"),
        "payload": env.get("payload"),
    }


def envelope_signing_bytes(env: Dict[str, Any]) -> bytes:
    return canonical_bytes(_envelope_body(env))


def envelope_aad(env: Dict[str, Any]) -> bytes:
    """Associated data for sealed payloads: signed fields except payload/ttl/sig."""
    body = _envelope_body(env)
    body.pop("payload", None)
    return canonical_bytes(body)


def sign_envelope(signer: Identity, env: Dict[str, Any]) -> Dict[str, Any]:
    try:
        signing = envelope_signing_bytes(env)
    except (TypeError, ValueError, UnicodeEncodeError):
        raise HubError("envelope is not JSON-serialisable") from None
    env["sig"] = signer.sign(signing)
    return env


def _base_envelope(
    signer: Identity,
    kind: str,
    to: str = "",
    ttl: int = MAX_HOPS,
    created: Optional[float] = None,
) -> Dict[str, Any]:
    return {
        "offgrid": 1,
        "hub": 1,
        "id": secrets.token_hex(12),
        "origin": signer.node_id,
        "origin_name": signer.name,
        "origin_pub": b64e(signer.sign_pub),
        "origin_box": b64e(signer.box_pub),
        "to": to or "",
        "kind": kind,
        "created": float(created if created is not None else time.time()),
        "ttl": int(ttl),
        "payload": {},
        "sig": "",
    }


def make_envelope(
    signer: Identity,
    kind: str,
    payload: Dict[str, Any],
    to: str = "",
    ttl: int = MAX_HOPS,
    created: Optional[float] = None,
) -> Dict[str, Any]:
    """A signed plaintext envelope (used for broadcasts and pings)."""
    env = _base_envelope(signer, kind, to=to, ttl=ttl, created=created)
    env["payload"] = payload
    return sign_envelope(signer, env)


def make_sealed_envelope(
    signer: Identity,
    kind: str,
    payload: Dict[str, Any],
    to: str = "",
    recipient_box: str = "",
    channel_key: Optional[bytes] = None,
    channel_id: str = "",
    meta: Optional[Dict[str, Any]] = None,
    ttl: int = MAX_HOPS,
    created: Optional[float] = None,
) -> Dict[str, Any]:
    """Build an envelope whose payload is encrypted, then sign it.

    Either ``recipient_box`` (direct, X25519 + ChaCha20-Poly1305) or
    ``channel_key`` (shared channel key) selects encryption. With neither,
    the payload is plaintext and only signed.
    """
    env = _base_envelope(signer, kind, to=to, ttl=ttl, created=created)
    try:
        plain = canonical_bytes(payload)
    except (TypeError, ValueError, UnicodeEncodeError):
        raise HubError("envelope payload is not JSON-serialisable") from None
    try:
        aad = envelope_aad(env)
    except (TypeError, ValueError, UnicodeEncodeError):
        raise HubError("envelope fields are not JSON-serialisable") from None
    wire: Dict[str, Any]
    if recipient_box:
        if not to:
            raise HubError("direct envelopes need a recipient")
        try:
            box_pub = b64d(recipient_box)
        except CryptoError:
            raise HubError("recipient encryption key is invalid") from None
        if len(box_pub) != 32:
            raise HubError("recipient encryption key is invalid")
        try:
            sealed = seal_box(signer.box_priv, box_pub, plain, aad + b"|direct")
        except CryptoError as exc:
            raise HubError(f"could not encrypt the message: {exc}") from None
        wire = {"enc": sealed}
    elif channel_key is not None:
        if not channel_id or not _CHANNEL_ID_RE.fullmatch(channel_id):
            raise HubError("channel envelopes need a channel id")
        if not isinstance(channel_key, (bytes, bytearray)) or len(channel_key) != 32:
            raise HubError("channel key is invalid")
        try:
            sealed = seal_sym(
                bytes(channel_key), plain, aad + b"|channel|" + channel_id.encode("ascii")
            )
        except CryptoError as exc:
            raise HubError(f"could not encrypt the message: {exc}") from None
        wire = {"ch": channel_id, "enc": sealed}
        if meta:
            wire["meta"] = meta
    else:
        wire = payload
    env["payload"] = wire
    return sign_envelope(signer, env)


def validate_envelope(data: Any) -> Dict[str, Any]:
    """Check an envelope from the wire, verify its signature and clean it."""
    if not isinstance(data, dict):
        raise HubError("envelope must be a JSON object")
    if data.get("offgrid") != 1 or data.get("hub") != 1:
        raise HubError("not an OffGrid hub envelope")
    env_id = data.get("id")
    origin = data.get("origin")
    if not isinstance(env_id, str) or not _ID_RE.fullmatch(env_id):
        raise HubError("invalid envelope id")
    if not isinstance(origin, str) or not _ID_RE.fullmatch(origin):
        raise HubError("invalid envelope origin")
    kind = data.get("kind")
    if kind not in KINDS:
        raise HubError("unknown envelope kind")
    to = data.get("to") or ""
    if not isinstance(to, str):
        raise HubError("invalid envelope recipient")
    to = to.strip()
    if to and not _ID_RE.fullmatch(to):
        raise HubError("invalid envelope recipient")
    ttl = data.get("ttl")
    if isinstance(ttl, bool) or not isinstance(ttl, int) or ttl < 1 or ttl > MAX_HOPS:
        raise HubError(f"envelope ttl must be an integer from 1 to {MAX_HOPS}")
    created = data.get("created")
    if (
        isinstance(created, bool)
        or not isinstance(created, (int, float))
        or not math.isfinite(created)
        or created <= 0
    ):
        raise HubError("invalid envelope timestamp")
    now = time.time()
    if float(created) > now + MAX_FUTURE_SKEW:
        raise HubError("envelope timestamp is in the future")
    if float(created) < now - MAX_STORED_AGE:
        raise HubError("envelope is too old to accept")
    payload = data.get("payload")
    if not isinstance(payload, dict):
        raise HubError("envelope payload must be a JSON object")
    origin_pub = str(data.get("origin_pub") or "")
    origin_box = str(data.get("origin_box") or "")
    sig = str(data.get("sig") or "")
    try:
        pub_bytes = b64d(origin_pub)
        box_bytes = b64d(origin_box)
        sig_bytes = b64d(sig)
    except CryptoError:
        raise HubError("envelope keys or signature are malformed") from None
    if len(pub_bytes) != 32 or len(box_bytes) != 32 or len(sig_bytes) != 64:
        raise HubError("envelope keys or signature are malformed")
    if derive_node_id(pub_bytes) != origin:
        raise HubError("envelope origin does not match its public key")
    try:
        signing_bytes = envelope_signing_bytes(data)
    except (TypeError, ValueError, UnicodeEncodeError):
        raise HubError("envelope is not JSON-serialisable") from None
    if not ed25519_verify(pub_bytes, signing_bytes, sig_bytes):
        raise HubError("envelope signature is invalid")
    env = {
        "offgrid": 1,
        "hub": 1,
        "id": env_id,
        "origin": origin,
        "origin_name": clean_name(data.get("origin_name"), "friend"),
        "origin_pub": origin_pub,
        "origin_box": origin_box,
        "to": to,
        "kind": kind,
        "created": float(created),
        "ttl": ttl,
        "payload": payload,
        "sig": sig,
    }
    try:
        size = len(json.dumps(env, ensure_ascii=False, default=str).encode("utf-8"))
    except (TypeError, ValueError, UnicodeEncodeError):
        raise HubError("envelope is not JSON-serialisable") from None
    if size > MAX_BODY:
        raise HubError("envelope is too large")
    return env


def _text(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    value = value.strip()
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        value = value.encode("utf-8", "replace").decode("utf-8")
    return value[:limit]


def _int_or(value: Any, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return default
    return value


def _normalise_drone_report(payload: Any) -> Optional[Dict[str, Any]]:
    """Validate one drone report; returns None when a field is out of range."""
    if not isinstance(payload, dict):
        return None
    drone = clean_name(payload.get("drone"), "")[:24].strip()
    if not drone:
        return None
    status = _text(payload.get("status"), 24).lower() or "ok"
    if status not in DRONE_STATUSES:
        return None
    battery_raw = payload.get("battery")
    battery: Optional[int] = None
    if battery_raw is not None and battery_raw != "":
        if isinstance(battery_raw, bool) or not isinstance(battery_raw, (int, float)):
            return None
        if not math.isfinite(battery_raw) or battery_raw < 0 or battery_raw > 100:
            return None
        battery = int(round(float(battery_raw)))

    def coordinate(key: str, low: float, high: float):
        value = payload.get(key)
        if value is None or value == "":
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(key)
        if not math.isfinite(value) or value < low or value > high:
            raise ValueError(key)
        return float(value)

    try:
        lat = coordinate("lat", -90.0, 90.0)
        lon = coordinate("lon", -180.0, 180.0)
        alt = coordinate("alt", -500.0, 20000.0)
    except ValueError:
        return None
    if (lat is None) != (lon is None):
        return None
    note = _text(payload.get("note"), MAX_DRONE_NOTE)
    seen_raw = payload.get("seen")
    seen: Optional[float] = None
    if (
        isinstance(seen_raw, (int, float))
        and not isinstance(seen_raw, bool)
        and math.isfinite(seen_raw)
        and seen_raw >= 0
    ):
        seen = float(seen_raw)
    return {
        "drone": drone,
        "status": status,
        "battery": battery,
        "lat": lat,
        "lon": lon,
        "alt": alt,
        "note": note,
        "seen": seen,
    }


# ---------------------------------------------------------------------------
# local store: seen ids, inbox, reviews; and a small event log
# ---------------------------------------------------------------------------
class HubStore:
    """SQLite state for one node: dedup ids, the inbox and peer reviews."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        ensure_private_dir(self.path.parent)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(self.path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        harden_file(self.path)
        try:
            # WAL keeps short commits fast for relay traffic; the directory is
            # already owner-only, so the sidecar files stay private too.
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=NORMAL")
        except sqlite3.Error:
            pass
        self._migrate()

    def _migrate(self) -> None:
        with self._lock, self._db:
            self._db.execute(
                """
                CREATE TABLE IF NOT EXISTS seen (
                    id TEXT PRIMARY KEY,
                    origin TEXT DEFAULT '',
                    kind TEXT DEFAULT '',
                    seen REAL NOT NULL
                )
                """
            )
            self._db.execute("CREATE INDEX IF NOT EXISTS idx_seen_time ON seen(seen)")
            self._db.execute(
                """
                CREATE TABLE IF NOT EXISTS inbox (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    envelope_id TEXT DEFAULT '',
                    kind TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    peer_name TEXT DEFAULT '',
                    peer_node TEXT DEFAULT '',
                    peer_box TEXT DEFAULT '',
                    created REAL NOT NULL,
                    status TEXT DEFAULT 'new',
                    reply_to TEXT DEFAULT '',
                    payload TEXT NOT NULL
                )
                """
            )
            columns = {
                str(row["name"])
                for row in self._db.execute("PRAGMA table_info(inbox)").fetchall()
            }
            if "peer_box" not in columns:
                self._db.execute("ALTER TABLE inbox ADD COLUMN peer_box TEXT DEFAULT ''")
            self._db.execute("CREATE INDEX IF NOT EXISTS idx_inbox_kind ON inbox(kind)")
            try:
                self._db.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS idx_inbox_envelope "
                    "ON inbox(envelope_id) WHERE envelope_id != ''"
                )
            except sqlite3.IntegrityError:
                pass
            self._db.execute(
                """
                CREATE TABLE IF NOT EXISTS channels (
                    channel_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'chat',
                    key TEXT NOT NULL,
                    wardens TEXT NOT NULL DEFAULT '[]',
                    created REAL NOT NULL,
                    owner TEXT NOT NULL DEFAULT '',
                    owner_pub TEXT NOT NULL DEFAULT '',
                    roster_sig TEXT NOT NULL DEFAULT ''
                )
                """
            )
            channel_columns = {
                str(row["name"])
                for row in self._db.execute("PRAGMA table_info(channels)").fetchall()
            }
            for column in ("owner", "owner_pub", "roster_sig"):
                if column not in channel_columns:
                    self._db.execute(
                        f"ALTER TABLE channels ADD COLUMN {column} TEXT NOT NULL DEFAULT ''"
                    )
            self._db.execute(
                """
                CREATE TABLE IF NOT EXISTS channel_msgs (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    channel_id TEXT NOT NULL,
                    envelope_id TEXT NOT NULL UNIQUE,
                    origin TEXT DEFAULT '',
                    origin_name TEXT DEFAULT '',
                    kind TEXT NOT NULL DEFAULT 'msg',
                    payload TEXT NOT NULL,
                    direction TEXT NOT NULL DEFAULT 'in',
                    created REAL NOT NULL
                )
                """
            )
            self._db.execute(
                "CREATE INDEX IF NOT EXISTS idx_channel_msgs_channel "
                "ON channel_msgs(channel_id, seq)"
            )
            self._db.execute(
                """
                CREATE TABLE IF NOT EXISTS alerts (
                    alert_id TEXT PRIMARY KEY,
                    channel_id TEXT DEFAULT '',
                    origin TEXT DEFAULT '',
                    origin_name TEXT DEFAULT '',
                    origin_box TEXT DEFAULT '',
                    level TEXT DEFAULT 'warning',
                    text TEXT DEFAULT '',
                    created REAL NOT NULL,
                    expires REAL NOT NULL,
                    acks TEXT NOT NULL DEFAULT '[]',
                    direction TEXT NOT NULL DEFAULT 'in'
                )
                """
            )
            self._db.execute("CREATE INDEX IF NOT EXISTS idx_alerts_created ON alerts(created)")
            self._db.execute(
                """
                CREATE TABLE IF NOT EXISTS alert_acks (
                    alert_id TEXT NOT NULL,
                    node TEXT NOT NULL,
                    name TEXT DEFAULT '',
                    t REAL NOT NULL,
                    UNIQUE(alert_id, node)
                )
                """
            )
            legacy = self._db.execute(
                "SELECT alert_id, acks FROM alerts WHERE acks NOT IN ('', '[]')"
            ).fetchall()
            for row in legacy:
                try:
                    items = json.loads(row["acks"] or "[]")
                except ValueError:
                    items = []
                if isinstance(items, list):
                    for item in items:
                        if not isinstance(item, dict) or not item.get("node"):
                            continue
                        self._db.execute(
                            "INSERT OR IGNORE INTO alert_acks "
                            "(alert_id, node, name, t) VALUES (?, ?, ?, ?)",
                            (
                                str(row["alert_id"]),
                                str(item.get("node"))[:64],
                                clean_name(item.get("name"), "friend")[:80],
                                float(item.get("t") or 0.0),
                            ),
                        )
                self._db.execute(
                    "UPDATE alerts SET acks = '[]' WHERE alert_id = ?",
                    (str(row["alert_id"]),),
                )
            self._db.execute(
                "DELETE FROM alert_acks WHERE alert_id NOT IN (SELECT alert_id FROM alerts)"
            )
            self._db.execute(
                """
                CREATE TABLE IF NOT EXISTS outbox (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    peer_node TEXT NOT NULL,
                    peer_name TEXT DEFAULT '',
                    envelope_id TEXT NOT NULL,
                    envelope TEXT NOT NULL,
                    created REAL NOT NULL,
                    expires REAL NOT NULL,
                    UNIQUE(peer_node, envelope_id)
                )
                """
            )
            self._db.execute("CREATE INDEX IF NOT EXISTS idx_outbox_peer ON outbox(peer_node)")

    # -- dedup -------------------------------------------------------------
    def mark_seen(self, envelope_id: str, origin: str = "", kind: str = "") -> bool:
        """Remember an envelope id. True only the first time it is seen."""
        now = time.time()
        with self._lock, self._db:
            cursor = self._db.execute(
                "INSERT OR IGNORE INTO seen (id, origin, kind, seen) VALUES (?, ?, ?, ?)",
                (envelope_id, origin, kind, now),
            )
            new = cursor.rowcount > 0
            if new:
                # Keep every id for the full acceptance window. A count cap
                # would let high traffic push out live ids and weaken replay
                # protection as a mesh grows.
                self._db.execute(
                    "DELETE FROM seen WHERE seen < ?", (now - MAX_STORED_AGE,)
                )
            return new

    def is_seen(self, envelope_id: str) -> bool:
        with self._lock:
            row = self._db.execute("SELECT 1 FROM seen WHERE id = ?", (envelope_id,)).fetchone()
        return row is not None

    # -- inbox -------------------------------------------------------------
    def add_inbox(
        self,
        envelope_id: str,
        kind: str,
        direction: str,
        peer_name: str = "",
        peer_node: str = "",
        status: str = "new",
        reply_to: str = "",
        payload: Optional[Dict[str, Any]] = None,
        peer_box: str = "",
    ) -> int:
        blob = json.dumps(payload or {}, ensure_ascii=False, default=str)
        with self._lock, self._db:
            cursor = self._db.execute(
                "INSERT OR IGNORE INTO inbox (envelope_id, kind, direction, peer_name, "
                "peer_node, peer_box, created, status, reply_to, payload) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    envelope_id,
                    kind,
                    direction,
                    peer_name[:80],
                    peer_node[:64],
                    peer_box[:128],
                    time.time(),
                    status,
                    reply_to[:64],
                    blob,
                ),
            )
            if cursor.rowcount == 0:
                return 0
            seq = int(cursor.lastrowid)
            self._db.execute(
                "DELETE FROM inbox WHERE seq NOT IN ("
                "SELECT seq FROM inbox ORDER BY seq DESC LIMIT ?)",
                (MAX_INBOX,),
            )
            return seq

    def update_status(self, seq: int, status: str) -> None:
        with self._lock, self._db:
            self._db.execute(
                "UPDATE inbox SET status = ? WHERE seq = ?", (status, int(seq))
            )

    def mark_request_answered(self, request_envelope_id: str) -> None:
        with self._lock, self._db:
            self._db.execute(
                "UPDATE inbox SET status = 'answered' WHERE envelope_id = ? "
                "AND kind = 'help_request' AND status = 'open'",
                (request_envelope_id,),
            )

    def _inbox_row(self, row: sqlite3.Row) -> Dict[str, Any]:
        try:
            payload = json.loads(row["payload"] or "{}")
        except ValueError:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        return {
            "seq": int(row["seq"]),
            "envelope_id": str(row["envelope_id"] or ""),
            "kind": str(row["kind"] or ""),
            "direction": str(row["direction"] or ""),
            "peer_name": str(row["peer_name"] or ""),
            "peer_node": str(row["peer_node"] or ""),
            "peer_box": str(row["peer_box"] or ""),
            "created": float(row["created"] or 0.0),
            "status": str(row["status"] or ""),
            "reply_to": str(row["reply_to"] or ""),
            "payload": payload,
        }

    def get_inbox(self, seq: int) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._db.execute("SELECT * FROM inbox WHERE seq = ?", (int(seq),)).fetchone()
        return self._inbox_row(row) if row is not None else None

    def inbox(self, limit: int = 50) -> List[Dict[str, Any]]:
        limit = max(1, min(int(limit), 500))
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM inbox ORDER BY seq DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._inbox_row(row) for row in rows]

    def reviews(self, request_id: str) -> List[Dict[str, Any]]:
        """Friend verdicts on one self-improvement request, newest first."""
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM inbox WHERE kind = 'improve_review' AND direction = 'in' "
                "ORDER BY seq DESC"
            ).fetchall()
        found: List[Dict[str, Any]] = []
        for row in rows:
            item = self._inbox_row(row)
            payload = item["payload"]
            if str(payload.get("request_id") or "") != request_id:
                continue
            found.append(
                {
                    "seq": item["seq"],
                    "from": item["peer_name"],
                    "verdict": str(payload.get("verdict") or ""),
                    "note": str(payload.get("note") or ""),
                    "created": item["created"],
                }
            )
        return found

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            total = self._db.execute("SELECT COUNT(*) AS c FROM inbox").fetchone()["c"]
            by_kind = {
                row["kind"]: row["c"]
                for row in self._db.execute(
                    "SELECT kind, COUNT(*) AS c FROM inbox GROUP BY kind"
                ).fetchall()
            }
            by_status = {
                row["status"]: row["c"]
                for row in self._db.execute(
                    "SELECT status, COUNT(*) AS c FROM inbox GROUP BY status"
                ).fetchall()
            }
        return {
            "total": int(total),
            "open": int(by_status.get("open", 0)),
            "new": int(by_status.get("new", 0)),
            "by_kind": by_kind,
        }

    def update_inbox_payload(self, seq: int, payload: Dict[str, Any]) -> None:
        blob = json.dumps(payload or {}, ensure_ascii=False, default=str)
        with self._lock, self._db:
            self._db.execute(
                "UPDATE inbox SET payload = ? WHERE seq = ?", (blob, int(seq))
            )

    # -- channels ----------------------------------------------------------
    @staticmethod
    def _channel_row(row: sqlite3.Row) -> Dict[str, Any]:
        try:
            wardens = json.loads(row["wardens"] or "[]")
        except ValueError:
            wardens = []
        if not isinstance(wardens, list):
            wardens = []
        return {
            "channel_id": str(row["channel_id"]),
            "name": str(row["name"]),
            "kind": str(row["kind"] or "chat"),
            "key": str(row["key"]),
            "wardens": [str(item) for item in wardens],
            "created": float(row["created"] or 0.0),
            "owner": str(row["owner"] or "") if "owner" in row.keys() else "",
            "owner_pub": str(row["owner_pub"] or "") if "owner_pub" in row.keys() else "",
            "roster_sig": str(row["roster_sig"] or "") if "roster_sig" in row.keys() else "",
        }

    def add_channel(
        self,
        channel_id: str,
        name: str,
        kind: str,
        key: str,
        wardens: List[str],
        created: float,
        owner: str = "",
        owner_pub: str = "",
        roster_sig: str = "",
    ) -> None:
        with self._lock, self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO channels "
                "(channel_id, name, kind, key, wardens, created, owner, owner_pub, roster_sig) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    channel_id,
                    name,
                    kind,
                    key,
                    json.dumps(list(wardens)),
                    float(created),
                    str(owner or ""),
                    str(owner_pub or ""),
                    str(roster_sig or ""),
                ),
            )

    def channels(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM channels ORDER BY name COLLATE NOCASE"
            ).fetchall()
        return [self._channel_row(row) for row in rows]

    def channel_by_id(self, channel_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM channels WHERE channel_id = ?", (str(channel_id),)
            ).fetchone()
        return self._channel_row(row) if row is not None else None

    def channel_by_name(self, name: str) -> Optional[Dict[str, Any]]:
        wanted = clean_name(name, "").casefold()
        if not wanted:
            return None
        with self._lock:
            rows = self._db.execute("SELECT * FROM channels").fetchall()
        for row in rows:
            channel = self._channel_row(row)
            if channel["name"].casefold() == wanted:
                return channel
        return None

    def remove_channel(self, name: str) -> bool:
        channel = self.channel_by_name(name)
        if channel is None:
            return False
        with self._lock, self._db:
            self._db.execute(
                "DELETE FROM channels WHERE channel_id = ?", (channel["channel_id"],)
            )
        return True

    # -- channel messages and drone reports --------------------------------
    def add_channel_msg(
        self,
        channel_id: str,
        envelope_id: str,
        origin: str,
        origin_name: str,
        kind: str,
        payload: Dict[str, Any],
        direction: str,
        created: float,
    ) -> int:
        blob = json.dumps(payload or {}, ensure_ascii=False, default=str)
        with self._lock, self._db:
            cursor = self._db.execute(
                "INSERT OR IGNORE INTO channel_msgs (channel_id, envelope_id, origin, "
                "origin_name, kind, payload, direction, created) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    channel_id,
                    envelope_id,
                    str(origin)[:64],
                    str(origin_name)[:80],
                    kind,
                    blob,
                    direction,
                    float(created),
                ),
            )
            if cursor.rowcount == 0:
                return 0
            seq = int(cursor.lastrowid)
            self._db.execute(
                "DELETE FROM channel_msgs WHERE seq NOT IN ("
                "SELECT seq FROM channel_msgs ORDER BY seq DESC LIMIT ?)",
                (MAX_CHANNEL_MSGS,),
            )
            return seq

    @staticmethod
    def _channel_msg_row(row: sqlite3.Row) -> Dict[str, Any]:
        try:
            payload = json.loads(row["payload"] or "{}")
        except ValueError:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        return {
            "seq": int(row["seq"]),
            "channel_id": str(row["channel_id"]),
            "envelope_id": str(row["envelope_id"]),
            "origin": str(row["origin"] or ""),
            "origin_name": str(row["origin_name"] or ""),
            "kind": str(row["kind"] or "msg"),
            "payload": payload,
            "direction": str(row["direction"] or "in"),
            "created": float(row["created"] or 0.0),
        }

    def channel_msgs(
        self, channel_id: str, limit: int = 50, kind: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        limit = max(1, min(int(limit), 500))
        with self._lock:
            if kind:
                rows = self._db.execute(
                    "SELECT * FROM channel_msgs WHERE channel_id = ? AND kind = ? "
                    "ORDER BY seq DESC LIMIT ?",
                    (channel_id, kind, limit),
                ).fetchall()
            else:
                rows = self._db.execute(
                    "SELECT * FROM channel_msgs WHERE channel_id = ? "
                    "ORDER BY seq DESC LIMIT ?",
                    (channel_id, limit),
                ).fetchall()
        return [self._channel_msg_row(row) for row in rows]

    def drone_reports(self, limit: int = 100) -> List[Dict[str, Any]]:
        limit = max(1, min(int(limit), 500))
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM channel_msgs WHERE kind = 'drone' ORDER BY seq DESC LIMIT 4000"
            ).fetchall()
        latest: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            item = self._channel_msg_row(row)
            payload = item["payload"]
            drone = str(payload.get("drone") or "")
            if not drone or drone in latest:
                continue
            latest[drone] = {
                **payload,
                "drone": drone,
                "channel_id": item["channel_id"],
                "channel_name": str(payload.get("channel") or ""),
                "origin": item["origin"],
                "origin_name": item["origin_name"],
                "created": item["created"],
                "seq": item["seq"],
            }
            if len(latest) >= limit:
                break
        return sorted(latest.values(), key=lambda entry: entry["created"], reverse=True)[:limit]

    # -- alerts ------------------------------------------------------------
    def _acks_for_alerts(
        self, alert_ids: Sequence[str]
    ) -> Dict[str, List[Dict[str, Any]]]:
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        ids = [str(item) for item in alert_ids]
        for start in range(0, len(ids), 400):
            chunk = ids[start : start + 400]
            marks = ",".join("?" for _ in chunk)
            rows = self._db.execute(
                f"SELECT alert_id, node, name, t FROM alert_acks "
                f"WHERE alert_id IN ({marks}) ORDER BY rowid",
                tuple(chunk),
            ).fetchall()
            for row in rows:
                grouped.setdefault(str(row["alert_id"]), []).append(
                    {
                        "node": str(row["node"]),
                        "name": clean_name(row["name"], "friend")[:80],
                        "t": float(row["t"] or 0.0),
                    }
                )
        return grouped

    @staticmethod
    def _alert_row(
        row: sqlite3.Row, acks: Optional[List[Dict[str, Any]]] = None
    ) -> Dict[str, Any]:
        expires = float(row["expires"] or 0.0)
        return {
            "alert_id": str(row["alert_id"]),
            "channel_id": str(row["channel_id"] or ""),
            "origin": str(row["origin"] or ""),
            "origin_name": str(row["origin_name"] or ""),
            "origin_box": str(row["origin_box"] or ""),
            "level": str(row["level"] or "warning"),
            "text": str(row["text"] or ""),
            "created": float(row["created"] or 0.0),
            "expires": expires,
            "acks": [item for item in (acks or []) if isinstance(item, dict)],
            "direction": str(row["direction"] or "in"),
            "expired": expires <= time.time(),
        }

    def add_alert(
        self,
        alert_id: str,
        channel_id: str,
        origin: str,
        origin_name: str,
        origin_box: str,
        level: str,
        text: str,
        created: float,
        expires: float,
        direction: str = "in",
    ) -> bool:
        with self._lock, self._db:
            cursor = self._db.execute(
                "INSERT OR IGNORE INTO alerts (alert_id, channel_id, origin, origin_name, "
                "origin_box, level, text, created, expires, direction) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    alert_id,
                    channel_id,
                    origin,
                    origin_name[:80],
                    origin_box[:128],
                    level,
                    text,
                    float(created),
                    float(expires),
                    direction,
                ),
            )
            added = cursor.rowcount > 0
            if added:
                self._db.execute(
                    "DELETE FROM alerts WHERE alert_id NOT IN ("
                    "SELECT alert_id FROM alerts ORDER BY created DESC LIMIT ?)",
                    (MAX_ALERTS,),
                )
                self._db.execute(
                    "DELETE FROM alert_acks WHERE alert_id NOT IN "
                    "(SELECT alert_id FROM alerts)"
                )
            return added

    def alerts(self, include_expired: bool = False, limit: int = 200) -> List[Dict[str, Any]]:
        limit = max(1, min(int(limit), 1000))
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM alerts ORDER BY created DESC LIMIT ?", (MAX_ALERTS,)
            ).fetchall()
            acks = self._acks_for_alerts([str(row["alert_id"]) for row in rows])
        items = [
            self._alert_row(row, acks.get(str(row["alert_id"]), [])) for row in rows
        ]
        if not include_expired:
            items = [item for item in items if not item["expired"]]
        return items[:limit]

    def get_alert(self, alert_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM alerts WHERE alert_id = ?", (str(alert_id),)
            ).fetchone()
            if row is None:
                return None
            acks = self._acks_for_alerts([str(row["alert_id"])])
        return self._alert_row(row, acks.get(str(row["alert_id"]), []))

    def find_alerts(self, prefix: str) -> List[Dict[str, Any]]:
        prefix = str(prefix or "").strip().lower()
        if not prefix or not _ID_RE.fullmatch(prefix):
            return []
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM alerts WHERE alert_id LIKE ? ORDER BY created DESC LIMIT 10",
                (prefix + "%",),
            ).fetchall()
            acks = self._acks_for_alerts([str(row["alert_id"]) for row in rows])
        return [
            self._alert_row(row, acks.get(str(row["alert_id"]), [])) for row in rows
        ]

    def ack_alert(self, alert_id: str, by_name: str, by_node: str, when: float) -> bool:
        with self._lock, self._db:
            row = self._db.execute(
                "SELECT 1 FROM alerts WHERE alert_id = ?", (str(alert_id),)
            ).fetchone()
            if row is None:
                return False
            cursor = self._db.execute(
                "INSERT OR IGNORE INTO alert_acks (alert_id, node, name, t) "
                "VALUES (?, ?, ?, ?)",
                (
                    str(alert_id),
                    str(by_node)[:64],
                    clean_name(by_name, "friend")[:80],
                    float(when),
                ),
            )
            return cursor.rowcount > 0

    # -- store-and-forward outbox ------------------------------------------
    def enqueue_outbox(
        self,
        peer_node: str,
        peer_name: str,
        envelope: Dict[str, Any],
        ttl_seconds: float = QUEUE_TTL,
    ) -> bool:
        now = time.time()
        env_id = str(envelope.get("id") or "")
        if not env_id or not peer_node:
            return False
        try:
            blob = json.dumps(envelope, ensure_ascii=False)
        except (TypeError, ValueError):
            return False
        with self._lock, self._db:
            cursor = self._db.execute(
                "INSERT OR IGNORE INTO outbox (peer_node, peer_name, envelope_id, "
                "envelope, created, expires) VALUES (?, ?, ?, ?, ?, ?)",
                (peer_node, str(peer_name)[:80], env_id, blob, now, now + float(ttl_seconds)),
            )
            added = cursor.rowcount > 0
            self._db.execute(
                "DELETE FROM outbox WHERE peer_node = ? AND id NOT IN "
                "(SELECT id FROM outbox WHERE peer_node = ? ORDER BY id DESC LIMIT ?)",
                (peer_node, peer_node, MAX_OUTBOX_PER_PEER),
            )
            self._db.execute(
                "DELETE FROM outbox WHERE id NOT IN "
                "(SELECT id FROM outbox ORDER BY id DESC LIMIT ?)",
                (MAX_OUTBOX,),
            )
            return added

    def outbox(self, limit: int = 100) -> List[Dict[str, Any]]:
        limit = max(1, min(int(limit), 1000))
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM outbox ORDER BY id ASC LIMIT ?", (limit,)
            ).fetchall()
        items: List[Dict[str, Any]] = []
        for row in rows:
            try:
                envelope = json.loads(row["envelope"] or "{}")
            except ValueError:
                continue
            if not isinstance(envelope, dict):
                continue
            items.append(
                {
                    "id": int(row["id"]),
                    "peer_node": str(row["peer_node"]),
                    "peer_name": str(row["peer_name"] or ""),
                    "envelope": envelope,
                    "created": float(row["created"] or 0.0),
                    "expires": float(row["expires"] or 0.0),
                }
            )
        return items

    def outbox_count(self) -> int:
        with self._lock:
            row = self._db.execute("SELECT COUNT(*) AS c FROM outbox").fetchone()
        return int(row["c"]) if row is not None else 0

    def remove_outbox(self, entry_id: int) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM outbox WHERE id = ?", (int(entry_id),))

    def remove_outbox_for_peer(self, peer_node: str) -> None:
        with self._lock, self._db:
            self._db.execute(
                "DELETE FROM outbox WHERE peer_node = ?", (str(peer_node),)
            )

    def prune_outbox(self, now: Optional[float] = None) -> int:
        now = time.time() if now is None else float(now)
        with self._lock, self._db:
            cursor = self._db.execute(
                "DELETE FROM outbox WHERE expires <= ?", (now,)
            )
            return int(cursor.rowcount)

    def close(self) -> None:
        try:
            self._db.close()
        except Exception:
            pass


def _events_path(directory: Path) -> Path:
    return Path(directory) / "events.jsonl"


_EVENT_LOCK = threading.Lock()


def record_event(
    directory: Path,
    action: str,
    peer: str = "",
    counts: Optional[Dict[str, int]] = None,
    error: str = "",
) -> None:
    """Append a small audit record. It never contains tokens or message text."""
    entry = {
        "t": time.time(),
        "action": action,
        "peer": peer,
        "counts": counts or {},
        "error": printable(error, 300),
    }
    path = _events_path(directory)
    with _EVENT_LOCK:
        try:
            if path.stat().st_size > MAX_EVENT_BYTES:
                lines = path.read_text(encoding="utf-8").splitlines()[-400:]
                write_private_text(path, ("\n".join(lines) + "\n") if lines else "")
        except OSError:
            pass
        try:
            append_private_text(path, json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass


def recent_events(directory: Path, limit: int = 20) -> List[Dict[str, Any]]:
    try:
        lines = _events_path(directory).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    events: List[Dict[str, Any]] = []
    for line in lines[-max(1, int(limit)) :]:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


# ---------------------------------------------------------------------------
# HTTP client helpers
# ---------------------------------------------------------------------------
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the bearer token to a new URL, so refuse it."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HubError(f"refusing a hub redirect (HTTP {code}); check the peer URL")


_OPENER = urllib.request.build_opener(_NoRedirect())


def _request_json(
    url: str,
    token: str,
    payload: Optional[Dict[str, Any]] = None,
    timeout: float = 10.0,
) -> Dict[str, Any]:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    method = "GET"
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
        method = "POST"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with _OPENER.open(request, timeout=max(1.0, float(timeout))) as response:
            raw = response.read(MAX_BODY + 1)
            if len(raw) > MAX_BODY:
                raise HubError("peer response was too large")
            decoded = json.loads(raw.decode("utf-8", errors="replace"))
    except HubError:
        raise
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            pass
        message = detail
        try:
            body = json.loads(detail)
            if isinstance(body, dict) and body.get("error"):
                message = str(body["error"])
        except ValueError:
            pass
        error_text = f"HTTP {exc.code}{': ' + printable(message, 200) if message else ''}"
        if exc.code >= 500:
            raise HubUnreachable(error_text) from None
        raise HubError(error_text) from None
    except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as exc:
        raise HubUnreachable(f"unreachable ({getattr(exc, 'reason', exc)})") from None
    except ValueError:
        raise HubError("peer answer was not JSON") from None
    if not isinstance(decoded, dict):
        raise HubError("peer answer was not a JSON object")
    return decoded


# ---------------------------------------------------------------------------
# the node: identity + mesh logic, shared by CLI and server
# ---------------------------------------------------------------------------
class HubNode:
    """One OffGrid installation on the friend mesh."""

    def __init__(
        self,
        config: Config,
        memory_store: Optional[MemoryStore] = None,
        name: str = "",
        port: Optional[int] = None,
        url: str = "",
    ) -> None:
        self.config = config
        self.directory = hub_dir(config)
        ensure_private_dir(self.directory)
        self.security = SecurityGuard(config)
        self.identity = Identity.load(self.directory, name=name)
        self.peers = PeerBook(self.directory / "peers.json")
        self.store = HubStore(self.directory / "hub.db")
        self._owns_memory = memory_store is None
        if memory_store is None:
            try:
                memory_store = MemoryStore(
                    Path(config.workspace)
                    / getattr(config, "memory_dir", ".offgrid")
                    / "memory.db"
                )
            except Exception:
                self.store.close()
                raise
        self.memory = memory_store
        self.port = int(port if port is not None else getattr(config, "hub_port", DEFAULT_PORT))
        self.url = (url or "").strip().rstrip("/")
        self.allow_http = bool(getattr(config, "hub_allow_http", False))
        self.timeout = int(getattr(config, "hub_timeout", 10) or 10)
        self._rate_lock = threading.Lock()
        self._buckets: Dict[str, Tuple[float, float]] = {}
        self._notice_lock = threading.Lock()
        self._notices: List[Dict[str, Any]] = []

    def close(self) -> None:
        self.store.close()
        if self._owns_memory:
            self.memory.close()

    # -- rate limits and live notices -------------------------------------
    def _allow(self, key: str, burst: float, rate: float) -> bool:
        """Token bucket: True while ``key`` has budget, consuming one token."""
        now = time.monotonic()
        burst = max(1.0, float(burst))
        with self._rate_lock:
            tokens, last = self._buckets.get(key, (burst, now))
            tokens = min(burst, tokens + max(0.0, now - last) * max(0.0, float(rate)))
            if tokens < 1.0:
                self._buckets[key] = (tokens, now)
                return False
            self._buckets[key] = (tokens - 1.0, now)
            if len(self._buckets) > 4096:
                cutoff = now - 600.0
                self._buckets = {
                    name: value for name, value in self._buckets.items() if value[1] >= cutoff
                }
            return True

    def _push_notice(self, notice: Dict[str, Any]) -> None:
        with self._notice_lock:
            self._notices.append(dict(notice))
            if len(self._notices) > 200:
                self._notices = self._notices[-200:]

    def drain_notices(self) -> List[Dict[str, Any]]:
        """New alerts, channel messages, direct messages and drone reports."""
        with self._notice_lock:
            items = self._notices
            self._notices = []
        return items

    # -- guards ------------------------------------------------------------
    def _require_network(self) -> None:
        if not network_allowed(self.config):
            raise HubError("hub networking is off; remove --offline or set network to allow")

    def _require_peers(self) -> None:
        if not self.peers.peers():
            raise HubError(
                "no hub peers yet; invite a friend with `offgrid hub invite NAME` "
                "and join with `offgrid hub join CODE`"
            )

    # -- info --------------------------------------------------------------
    def advertised_url(self) -> str:
        if self.url:
            return self.url
        return f"http://{lan_address() or '127.0.0.1'}:{self.port}"

    def info(self) -> Dict[str, Any]:
        stats = self.memory.stats()
        inbox = self.store.stats()
        return {
            "offgrid": 1,
            "hub": 1,
            "version": VERSION,
            "node_id": self.identity.node_id,
            "name": self.identity.name,
            "pub": b64e(self.identity.sign_pub),
            "box": b64e(self.identity.box_pub),
            "crypto": fine_print(),
            "port": self.port,
            "accepted": int(stats.get("total", 0)),
            "pending": int(stats.get("pending", 0)),
            "peers": [
                {"name": peer["name"], "node_id": peer.get("node_id", "")}
                for peer in self.peers.peers()
            ],
            "inbox_open": inbox["open"],
            "outbox": self.store.outbox_count(),
            "channels": len(self.store.channels()),
        }

    # -- invites and joining -----------------------------------------------
    def create_invite(self, friend_name: str, url: str = "") -> Dict[str, Any]:
        name = clean_name(friend_name, "")
        if not name:
            raise HubError("a friend name is required for the invite")
        if self.peers.get(name) is not None:
            raise HubError(
                f"a peer named {name!r} already exists; remove it first to re-invite"
            )
        advertise = (url or "").strip().rstrip("/")
        if not advertise:
            advertise = f"http://{lan_address() or '127.0.0.1'}:{self.port}"
        advertise = validate_hub_url(advertise, allow_http=True)
        token = secrets.token_urlsafe(32)
        expires = time.time() + INVITE_TTL
        self.peers.add_invite(name, token, expires_at=expires)
        code = encode_invite(
            {
                "offgrid_hub": INVITE_VERSION,
                "url": advertise,
                "token": token,
                "node_id": self.identity.node_id,
                "name": self.identity.name,
                "pub": b64e(self.identity.sign_pub),
                "box": b64e(self.identity.box_pub),
                "exp": expires,
            }
        )
        record_event(self.directory, "invite", peer=name)
        return {
            "friend": name,
            "url": advertise,
            "node_id": self.identity.node_id,
            "name": self.identity.name,
            "expires": expires,
            "invite": code,
        }

    def join(self, code: str, advertise_url: str = "", allow_http: bool = False) -> Dict[str, Any]:
        """Accept a friend's invite code and complete the authenticated handshake."""
        self._require_network()
        invite = decode_invite(code)
        url = validate_hub_url(invite["url"], allow_http=allow_http)
        token = invite["token"]
        advertised = (advertise_url or "").strip().rstrip("/") or self.advertised_url()
        advertised = validate_hub_url(advertised, allow_http=True)
        try:
            answer = _request_json(
                f"{url}{HANDSHAKE_PATH}",
                token,
                payload=handshake_request(self.identity, token, advertised),
                timeout=self.timeout,
            )
        except HubError as exc:
            raise HubError(f"could not join the hub at {url}: {exc}") from None
        if not answer.get("ok"):
            raise HubError(f"the hub at {url} refused the handshake")
        node_info = answer.get("node") if isinstance(answer.get("node"), dict) else {}
        peer_name = clean_name(node_info.get("name") or invite["name"], "friend")
        peer_node = str(node_info.get("node_id") or "")
        peer_pub = str(node_info.get("pub") or "")
        peer_box = str(node_info.get("box") or "")
        try:
            pub_bytes = b64d(peer_pub)
            box_bytes = b64d(peer_box)
            sig_bytes = b64d(str(answer.get("proof") or ""))
        except CryptoError:
            raise HubError("the friend's hub returned invalid keys or proof") from None
        if len(pub_bytes) != 32 or len(box_bytes) != 32 or len(sig_bytes) != 64:
            raise HubError("the friend's hub returned invalid keys or proof")
        # The invite code arrived out of band. The responder must match its keys
        # and prove it holds the signing key, so a different hub cannot answer.
        if (
            peer_node != invite["node_id"]
            or not hmac.compare_digest(peer_pub, invite["pub"])
            or not hmac.compare_digest(peer_box, invite["box"])
        ):
            raise HubError(
                "the hub that answered does not match the invite code; check the URL and code"
            )
        expected = canonical_bytes(
            {
                "context": _JOIN_ACK_CONTEXT,
                "node_id": peer_node,
                "box": peer_box,
                "peer": self.identity.node_id,
                "token": _token_hash(token),
            }
        )
        if not ed25519_verify(pub_bytes, expected, sig_bytes):
            raise HubError("the friend's hub did not prove its identity")
        peer = self.peers.upsert_peer(
            name=peer_name,
            node_id=peer_node,
            url=url,
            token=token,
            pub=peer_pub,
            box=peer_box,
        )
        record_event(self.directory, "join", peer=peer["name"], counts={"ok": 1})
        return {"peer": public_peer(peer), "advertised_url": advertised}

    def remove_peer(self, name: str) -> bool:
        peer = self.peers.get(name)
        removed = self.peers.remove_peer(name)
        if removed:
            if peer is not None and peer.get("node_id"):
                self.store.remove_outbox_for_peer(str(peer["node_id"]))
            record_event(self.directory, "remove_peer", peer=clean_name(name, ""))
        return removed

    # -- talking to peers --------------------------------------------------
    def _deliver_one(
        self, peer: Dict[str, Any], envelope: Dict[str, Any]
    ) -> Tuple[bool, str, bool]:
        """Deliver one envelope to one peer. Returns (ok, error, transient)."""
        try:
            answer = _request_json(
                f"{peer['url']}{ENVELOPE_PATH}",
                peer["token"],
                payload=envelope,
                timeout=min(self.timeout, 15),
            )
            if not answer.get("ok"):
                raise HubError(str(answer.get("error") or "peer rejected the envelope"))
        except HubUnreachable as exc:
            return False, str(exc), True
        except HubError as exc:
            return False, str(exc), False
        return True, "", False

    def _queue_for_peer(self, peer: Dict[str, Any], envelope: Dict[str, Any]) -> bool:
        node_id = str(peer.get("node_id") or "")
        if not node_id:
            return False
        return self.store.enqueue_outbox(node_id, str(peer.get("name") or ""), envelope)

    def _send_envelope(
        self,
        envelope: Dict[str, Any],
        exclude: Sequence[str] = (),
        queue: bool = True,
    ) -> List[Dict[str, Any]]:
        try:
            size = len(json.dumps(envelope, ensure_ascii=False).encode("utf-8"))
        except (TypeError, ValueError):
            raise HubError("envelope is not JSON-serialisable") from None
        if size > MAX_BODY:
            raise HubError("envelope is too large to send")
        excluded = {str(value) for value in exclude if value}
        all_peers = self.peers.peers()
        target_to = str(envelope.get("to") or "")
        target_is_peer = bool(target_to) and any(
            str(peer.get("node_id") or "") == target_to for peer in all_peers
        )
        peers = [
            peer
            for peer in all_peers
            if not (peer.get("node_id") and peer["node_id"] in excluded)
        ]
        outcomes: List[Optional[Tuple[bool, str, bool]]] = [None] * len(peers)

        def deliver(index: int, peer: Dict[str, Any]) -> None:
            outcomes[index] = self._deliver_one(peer, envelope)

        if len(peers) > 1:
            # Fan out with a small pool so one slow or offline neighbour does
            # not stall delivery to the rest of the village.
            with ThreadPoolExecutor(max_workers=min(8, len(peers))) as pool:
                futures = [pool.submit(deliver, i, peer) for i, peer in enumerate(peers)]
                for future in futures:
                    future.result()
        else:
            for index, peer in enumerate(peers):
                deliver(index, peer)
        durable = str(envelope.get("kind") or "") not in ("ping", "pong")
        updates: List[Tuple[str, bool, str]] = []
        results: List[Dict[str, Any]] = []
        for index, peer in enumerate(peers):
            ok, error, transient = outcomes[index] or (False, "internal send error", False)
            queued_here = False
            if ok:
                updates.append((peer["name"], True, ""))
            else:
                updates.append((peer["name"], False, error))
                if (
                    queue
                    and durable
                    and transient
                    and (not target_is_peer or str(peer.get("node_id") or "") == target_to)
                ):
                    queued_here = self._queue_for_peer(peer, envelope)
            results.append(
                {
                    "name": peer["name"],
                    "url": peer["url"],
                    "ok": bool(ok),
                    "error": "" if ok else error,
                    "queued": queued_here,
                }
            )
        if updates:
            self.peers.note_results(updates)
        return results

    def _dispatch(
        self,
        envelope: Dict[str, Any],
        stored_payload: Dict[str, Any],
        inbox_kind: str = "",
        peer_name: str = "",
        status: str = "new",
        reply_to: str = "",
        peer_box: str = "",
        peer_node: str = "",
    ) -> Dict[str, Any]:
        # Marking our own envelope seen stops it from being handled again when a
        # friend relays it through a loop back to us.
        self.store.mark_seen(envelope["id"], envelope["origin"], envelope["kind"])
        seq: Optional[int] = None
        if inbox_kind:
            seq = self.store.add_inbox(
                envelope["id"],
                inbox_kind,
                "out",
                peer_name=peer_name,
                peer_node=peer_node or envelope.get("to", ""),
                status=status,
                reply_to=reply_to,
                payload=stored_payload,
                peer_box=peer_box,
            )
        results = self._send_envelope(envelope)
        sent = sum(1 for item in results if item["ok"])
        queued = sum(1 for item in results if item.get("queued"))
        return {
            "envelope": envelope,
            "inbox": seq,
            "peers": results,
            "sent": sent,
            "failed": len(results) - sent,
            "queued": queued,
        }

    def _originate(
        self,
        kind: str,
        payload: Dict[str, Any],
        to: str = "",
        inbox_kind: str = "",
        peer_name: str = "",
        status: str = "new",
        reply_to: str = "",
        recipient_box: str = "",
        channel_key: Optional[bytes] = None,
        channel_id: str = "",
        inbox_payload: Optional[Dict[str, Any]] = None,
        peer_box: str = "",
    ) -> Dict[str, Any]:
        envelope = make_sealed_envelope(
            self.identity,
            kind,
            payload,
            to=to,
            recipient_box=recipient_box,
            channel_key=channel_key,
            channel_id=channel_id,
            ttl=MAX_HOPS,
        )
        return self._dispatch(
            envelope,
            payload if inbox_payload is None else inbox_payload,
            inbox_kind=inbox_kind,
            peer_name=peer_name,
            status=status,
            reply_to=reply_to,
            peer_box=peer_box,
        )

    def flush_outbox(self, limit: int = 100) -> Dict[str, Any]:
        """Retry store-and-forward envelopes for peers that were offline."""
        self.store.prune_outbox()
        entries = self.store.outbox(limit=limit)
        if not entries:
            return {"tried": 0, "delivered": 0, "kept": 0, "dropped": 0}
        peers_by_node = {
            str(peer.get("node_id")): peer
            for peer in self.peers.peers()
            if peer.get("node_id")
        }
        tried = delivered = kept = dropped = 0
        for entry in entries:
            peer = peers_by_node.get(entry["peer_node"])
            if peer is None:
                self.store.remove_outbox(entry["id"])
                dropped += 1
                continue
            tried += 1
            ok, error, transient = self._deliver_one(peer, entry["envelope"])
            if ok:
                self.store.remove_outbox(entry["id"])
                delivered += 1
                self.peers.note_result(peer["name"], True, "")
            elif transient:
                kept += 1
            else:
                self.store.remove_outbox(entry["id"])
                dropped += 1
                self.peers.note_result(peer["name"], False, error)
                record_event(self.directory, "outbox_drop", peer=peer["name"], error=error)
        if delivered or dropped:
            record_event(
                self.directory,
                "outbox_flush",
                counts={"tried": tried, "delivered": delivered, "dropped": dropped, "kept": kept},
            )
        return {"tried": tried, "delivered": delivered, "kept": kept, "dropped": dropped}

    def ping(self, names: Sequence[str] = ()) -> List[Dict[str, Any]]:
        """Call each friend's info endpoint directly and report reachability."""
        self._require_network()
        peers = self.peers.peers()
        if not peers:
            raise HubError("no hub peers yet; exchange invite codes first")
        wanted = [clean_name(name, "") for name in names if str(name).strip()]
        by_name = {peer["name"].casefold(): peer for peer in peers}
        if wanted:
            missing = [name for name in wanted if name.casefold() not in by_name]
            if missing:
                raise HubError("no such hub peer: " + ", ".join(missing))
            peers = [by_name[name.casefold()] for name in wanted]
        results: List[Dict[str, Any]] = []
        updates: List[Tuple[str, bool, str]] = []
        for peer in peers:
            started = time.time()
            try:
                info = _request_json(
                    f"{peer['url']}{INFO_PATH}",
                    peer["token"],
                    timeout=min(self.timeout, 5),
                )
            except HubError as exc:
                message = str(exc)
                updates.append((peer["name"], False, message))
                results.append(
                    {
                        "name": peer["name"],
                        "url": peer["url"],
                        "ok": False,
                        "latency_ms": 0.0,
                        "error": message,
                        "node_id": str(peer.get("node_id") or ""),
                    }
                )
                continue
            elapsed = round((time.time() - started) * 1000, 1)
            updates.append((peer["name"], True, ""))
            results.append(
                {
                    "name": peer["name"],
                    "url": peer["url"],
                    "ok": True,
                    "latency_ms": elapsed,
                    "error": "",
                    "node_id": str(info.get("node_id") or peer.get("node_id") or ""),
                }
            )
        if updates:
            self.peers.note_results(updates)
        return results

    # -- receiving and relaying --------------------------------------------
    def receive(self, envelope: Any, via: str = "") -> Dict[str, Any]:
        """Handle one envelope from a friend and relay it if it has hops left.

        ``via`` is the sender's node id when known; that peer is skipped when
        relaying so the envelope does not bounce straight back.
        """
        if via and not self._allow("peer:" + str(via), RATE_BURST, RATE_PER_SECOND):
            raise HubRateLimited("rate limit exceeded for this peer; slow down")
        env = validate_envelope(envelope)
        if self.security.is_decoy_node(
            env.get("origin"), env.get("origin_pub"), env.get("origin_box")
        ):
            try:
                self.security.tripwire("decoy_envelope", source="receive")
            except Exception:
                pass
            raise HubError("unknown sender")
        duplicate = {
            "accepted": False,
            "duplicate": True,
            "handled": "",
            "forwarded": 0,
            "relay_failed": 0,
        }
        if env["origin"] == self.identity.node_id:
            return duplicate
        if not self.store.mark_seen(env["id"], env["origin"], env["kind"]):
            return duplicate
        to = env["to"]
        mine = (not to) or to == self.identity.node_id
        handled = self._handle(env) if mine else ""
        forwarded = 0
        relay_failed = 0
        if to != self.identity.node_id and int(env["ttl"]) > 1:
            # Relays pass on the sender's signed fields unchanged. The signature
            # covers every field except ``ttl`` and ``sig``, so a relay can lower
            # the hop limit without holding the origin's private key.
            raw = envelope if isinstance(envelope, dict) else {}
            forward = {
                key: raw.get(key)
                for key in (
                    "offgrid",
                    "hub",
                    "id",
                    "origin",
                    "origin_name",
                    "origin_pub",
                    "origin_box",
                    "to",
                    "kind",
                    "created",
                    "ttl",
                    "payload",
                    "sig",
                )
            }
            forward["ttl"] = int(env["ttl"]) - 1
            results = self._send_envelope(forward, exclude=(via,) if via else ())
            forwarded = sum(1 for item in results if item["ok"])
            relay_failed = sum(1 for item in results if not item["ok"])
        return {
            "accepted": True,
            "duplicate": False,
            "handled": handled,
            "forwarded": forwarded,
            "relay_failed": relay_failed,
        }

    def _channel_with_key(self, channel_id: str) -> Optional[Dict[str, Any]]:
        channel = self.store.channel_by_id(channel_id)
        if channel is None:
            return None
        try:
            key = b64d(channel["key"])
        except CryptoError:
            return None
        if len(key) != 32:
            return None
        result = dict(channel)
        result["key_bytes"] = key
        return result

    def _open_payload(
        self, env: Dict[str, Any]
    ) -> Tuple[Optional[Dict[str, Any]], str, Optional[Dict[str, Any]]]:
        """Decrypt a sealed payload. Returns (payload, problem, channel)."""
        payload = env["payload"]
        if "enc" not in payload:
            return None, "plaintext", None
        sealed = payload.get("enc")
        channel_id = payload.get("ch")
        if channel_id is not None:
            if not isinstance(channel_id, str) or not _CHANNEL_ID_RE.fullmatch(channel_id):
                return None, "bad", None
            channel = self._channel_with_key(channel_id)
            if channel is None:
                return None, "unknown_channel", None
            if env["to"]:
                return None, "bad", None
            try:
                raw = open_sym(
                    channel["key_bytes"],
                    sealed,
                    envelope_aad(env) + b"|channel|" + channel_id.encode("ascii"),
                )
            except CryptoError:
                return None, "undecryptable", None
            channel_result: Optional[Dict[str, Any]] = channel
        else:
            if env["to"] != self.identity.node_id:
                return None, "not_for_me", None
            try:
                raw = open_box(
                    self.identity.box_priv,
                    b64d(env["origin_box"]),
                    sealed,
                    envelope_aad(env) + b"|direct",
                )
            except CryptoError:
                return None, "undecryptable", None
            channel_result = None
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None, "undecryptable", None
        if not isinstance(data, dict):
            return None, "undecryptable", None
        return data, "", channel_result

    def _origin_name(self, node: str, claimed: str = "") -> str:
        """A verified local label for direct friends; others are marked unverified."""
        known = self.peers.find_by_node(node)
        if known and known.get("name"):
            return str(known["name"])
        label = clean_name(claimed, "")[:24] or "unknown"
        return f"{label} (unverified {str(node)[:8]})"

    def _handle(self, env: Dict[str, Any]) -> str:
        kind = env["kind"]
        raw_payload = env["payload"]
        node = env["origin"]
        name = self._origin_name(node, env["origin_name"])
        channel: Optional[Dict[str, Any]] = None
        if kind in PRIVATE_KINDS:
            payload, problem, channel = self._open_payload(env)
            if payload is None:
                if problem == "undecryptable":
                    record_event(self.directory, "undecryptable", peer=name)
                return "ignored"
        else:
            if "enc" in raw_payload:
                return "ignored"
            payload = raw_payload

        if kind == "ping":
            if node == self.identity.node_id:
                return "ignored"
            pong = make_envelope(
                self.identity,
                "pong",
                {"re": env["id"], "node": self.identity.name},
                to=node,
                ttl=MAX_HOPS,
            )
            self.store.mark_seen(pong["id"], pong["origin"], "pong")
            results = self._send_envelope(pong, queue=False)
            ok = sum(1 for item in results if item["ok"])
            record_event(self.directory, "pong", peer=name, counts={"sent": ok})
            return "pong_sent"

        if kind == "pong":
            re_id = _text(payload.get("re"), 64)
            self.store.add_inbox(
                env["id"],
                "pong",
                "in",
                peer_name=name,
                peer_node=node,
                status="new",
                reply_to=re_id,
                payload={"re": re_id, "node": name},
                peer_box=env["origin_box"],
            )
            return "pong"

        if kind == "lesson_batch":
            lessons = payload.get("lessons")
            if not isinstance(lessons, list) or len(lessons) > MAX_LESSONS:
                return "ignored"
            counts = import_bundle(
                self.memory,
                {"offgrid": 1, "lessons": lessons},
                source=f"hub:{name}"[:180],
            )
            self.store.add_inbox(
                env["id"],
                "lesson_batch",
                "in",
                peer_name=name,
                peer_node=node,
                status="new",
                payload={
                    "counts": counts,
                    "source": _text(payload.get("source"), 80) or name,
                    "total": _int_or(payload.get("total"), len(lessons)),
                    "sent": len(lessons),
                },
                peer_box=env["origin_box"],
            )
            record_event(
                self.directory,
                "lessons",
                peer=name,
                counts={key: int(value) for key, value in counts.items()},
            )
            return "lessons"

        if kind == "help_request":
            question = _text(payload.get("question"), MAX_QUESTION)
            if not question:
                return "ignored"
            self.store.add_inbox(
                env["id"],
                "help_request",
                "in",
                peer_name=name,
                peer_node=node,
                peer_box=env["origin_box"],
                status="open",
                payload={"question": question, "node": name},
            )
            record_event(self.directory, "help_request", peer=name)
            return "help_request"

        if kind == "help_answer":
            answer = _text(payload.get("answer"), MAX_ANSWER)
            request_id = _text(payload.get("request"), 64)
            if not answer:
                return "ignored"
            self.store.add_inbox(
                env["id"],
                "help_answer",
                "in",
                peer_name=name,
                peer_node=node,
                peer_box=env["origin_box"],
                status="new",
                reply_to=request_id,
                payload={
                    "request": request_id,
                    "question": _text(payload.get("question"), 300),
                    "answer": answer,
                    "node": name,
                },
            )
            self.store.mark_request_answered(request_id)
            record_event(self.directory, "help_answer", peer=name)
            return "help_answer"

        if kind == "improve_share":
            shared = self._normalise_improvement(payload)
            if shared is None:
                return "ignored"
            self.store.add_inbox(
                env["id"],
                "improve_share",
                "in",
                peer_name=name,
                peer_node=node,
                peer_box=env["origin_box"],
                status="open",
                payload=shared,
            )
            record_event(
                self.directory, "improve_share", peer=name, counts={"files": len(shared["files"])}
            )
            return "improve_share"

        if kind == "improve_review":
            request_id = _text(payload.get("request_id"), 80)
            verdict = _text(payload.get("verdict"), 16).lower()
            if not _REQUEST_ID_RE.fullmatch(request_id) or verdict not in ("approve", "reject"):
                return "ignored"
            note = _text(payload.get("note"), MAX_NOTE)
            self.store.add_inbox(
                env["id"],
                "improve_review",
                "in",
                peer_name=name,
                peer_node=node,
                peer_box=env["origin_box"],
                status="new",
                reply_to="",
                payload={
                    "request_id": request_id,
                    "verdict": verdict,
                    "note": note,
                    "summary": _text(payload.get("summary"), 1000),
                },
            )
            record_event(self.directory, "improve_review", peer=name)
            return "improve_review"

        if kind == "direct_msg":
            text = _text(payload.get("text"), MAX_ANSWER)
            if not text:
                return "ignored"
            self.store.add_inbox(
                env["id"],
                "direct_msg",
                "in",
                peer_name=name,
                peer_node=node,
                peer_box=env["origin_box"],
                status="new",
                payload={"text": text, "node": name},
            )
            self._push_notice({"kind": "direct_msg", "from": name, "text": text, "id": env["id"]})
            record_event(self.directory, "direct_msg", peer=name)
            return "direct_msg"

        if kind == "channel_msg" and channel is not None:
            text = _text(payload.get("text"), MAX_CHANNEL_TEXT)
            if not text:
                return "ignored"
            self.store.add_channel_msg(
                channel["channel_id"],
                env["id"],
                node,
                name,
                "msg",
                {"text": text, "node": name, "channel": channel["name"]},
                "in",
                float(env["created"]),
            )
            self.store.add_inbox(
                env["id"],
                "channel_msg",
                "in",
                peer_name=name,
                peer_node=node,
                peer_box=env["origin_box"],
                status="new",
                payload={
                    "channel": channel["name"],
                    "channel_id": channel["channel_id"],
                    "text": text,
                    "node": name,
                },
            )
            self._push_notice(
                {
                    "kind": "channel_msg",
                    "channel": channel["name"],
                    "from": name,
                    "text": text,
                    "id": env["id"],
                }
            )
            record_event(self.directory, "channel_msg", peer=name)
            return "channel_msg"

        if kind == "alert" and channel is not None:
            if channel["kind"] != "alert" or node not in channel["wardens"]:
                record_event(self.directory, "alert_rejected", peer=name)
                return "ignored"
            level = _text(payload.get("level"), 16).lower()
            text = _text(payload.get("text"), MAX_ALERT_TEXT)
            if level not in ALERT_LEVELS or not text:
                return "ignored"
            minutes = _int_or(payload.get("minutes"), ALERT_DEFAULT_MINUTES[level])
            if minutes < 1 or minutes > MAX_ALERT_MINUTES:
                minutes = ALERT_DEFAULT_MINUTES[level]
            created = float(env["created"])
            expires = created + minutes * 60
            if expires <= time.time():
                return "ignored"
            added = self.store.add_alert(
                env["id"],
                channel["channel_id"],
                node,
                name,
                env["origin_box"],
                level,
                text,
                created,
                expires,
                "in",
            )
            if added:
                self.store.add_inbox(
                    env["id"],
                    "alert",
                    "in",
                    peer_name=name,
                    peer_node=node,
                    peer_box=env["origin_box"],
                    status="new",
                    payload={
                        "alert_id": env["id"],
                        "level": level,
                        "text": text,
                        "channel": channel["name"],
                        "channel_id": channel["channel_id"],
                        "expires": expires,
                        "minutes": minutes,
                        "node": name,
                    },
                )
                self._push_notice(
                    {
                        "kind": "alert",
                        "level": level,
                        "from": name,
                        "text": text,
                        "id": env["id"],
                        "channel": channel["name"],
                        "expires": expires,
                    }
                )
                record_event(
                    self.directory,
                    "alert",
                    peer=name,
                    counts={"emergency": 1 if level == "emergency" else 0},
                )
            return "alert"

        if kind == "alert_ack":
            alert_id = _text(payload.get("alert"), 64)
            if not _ID_RE.fullmatch(alert_id):
                return "ignored"
            target = self.store.get_alert(alert_id)
            if target is None or target["direction"] != "out":
                return "ignored"
            channel = self.store.channel_by_id(target["channel_id"])
            try:
                key = self._channel_key(channel) if channel is not None else b""
            except HubError:
                key = b""
            expected = hmac.new(
                key,
                f"{_ALERT_ACK_CONTEXT}|{alert_id}|{node}".encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
            proof = _text(payload.get("proof"), 128)
            ack_channel = _text(payload.get("channel"), 32)
            if (
                not key
                or ack_channel != target["channel_id"]
                or not proof
                or not hmac.compare_digest(proof, expected)
            ):
                record_event(self.directory, "alert_ack_rejected", peer=name)
                return "ignored"
            updated = self.store.ack_alert(alert_id, name, node, time.time())
            self.store.add_inbox(
                env["id"],
                "alert_ack",
                "in",
                peer_name=name,
                peer_node=node,
                peer_box=env["origin_box"],
                status="new",
                reply_to=alert_id,
                payload={"alert": alert_id, "by": name, "new": bool(updated)},
            )
            record_event(self.directory, "alert_ack", peer=name)
            return "alert_ack"

        if kind == "drone_report" and channel is not None:
            report = _normalise_drone_report(payload)
            if report is None:
                return "ignored"
            self.store.add_channel_msg(
                channel["channel_id"],
                env["id"],
                node,
                name,
                "drone",
                {**report, "node": name, "channel": channel["name"]},
                "in",
                float(env["created"]),
            )
            self.store.add_inbox(
                env["id"],
                "drone_report",
                "in",
                peer_name=name,
                peer_node=node,
                peer_box=env["origin_box"],
                status="new",
                payload={
                    **report,
                    "channel": channel["name"],
                    "channel_id": channel["channel_id"],
                    "node": name,
                },
            )
            self._push_notice(
                {
                    "kind": "drone_report",
                    "drone": report["drone"],
                    "status": report["status"],
                    "from": name,
                }
            )
            record_event(self.directory, "drone_report", peer=name)
            return "drone_report"

        return "ignored"

    @staticmethod
    def _normalise_improvement(payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        request_id = _text(payload.get("request_id"), 80)
        if not _REQUEST_ID_RE.fullmatch(request_id):
            return None
        diff = payload.get("diff")
        if diff is None:
            diff = ""
        if not isinstance(diff, str) or len(diff) > MAX_DIFF:
            return None
        raw_files = payload.get("files")
        files: List[Dict[str, str]] = []
        if isinstance(raw_files, list):
            for item in raw_files[:MAX_FILES]:
                if not isinstance(item, dict):
                    continue
                path = _text(item.get("path"), 240)
                if not path:
                    continue
                action = "delete" if str(item.get("action") or "") == "delete" else "write"
                files.append({"path": path, "action": action})
        verify_ok = payload.get("verify_ok")
        if not isinstance(verify_ok, bool):
            verify_ok = None
        created = payload.get("created")
        if isinstance(created, bool) or not isinstance(created, (int, float)):
            created = 0.0
        return {
            "request_id": request_id,
            "summary": _text(payload.get("summary"), MAX_SUMMARY),
            "diff": diff,
            "diff_trimmed": bool(payload.get("diff_trimmed")),
            "files": files,
            "state": _text(payload.get("state"), 24),
            "verify_command": _text(payload.get("verify_command"), 300),
            "verify_ok": verify_ok,
            "created": float(created),
        }

    # -- collaboration actions ---------------------------------------------
    def share_lessons(self, limit: int = MAX_LESSONS) -> Dict[str, Any]:
        """Offer this node's accepted lessons to the mesh, relayed by friends.

        Only accepted notes leave. Pending notes stay here, and every receiving
        node imports what it gets as pending again.
        """
        self._require_network()
        self._require_peers()
        lessons = self.memory.export_sync(limit=limit)
        if not lessons:
            raise HubError("no accepted lessons to share yet")
        fitted: List[Dict[str, Any]] = []
        size = 256
        for lesson in lessons:
            try:
                item_size = len(json.dumps(lesson, ensure_ascii=False).encode("utf-8")) + 2
            except (TypeError, ValueError):
                continue
            if size + item_size > MAX_LESSON_PAYLOAD:
                break
            fitted.append(lesson)
            size += item_size
        if not fitted:
            raise HubError("accepted lessons are too large to share")
        payload = {
            "lessons": fitted,
            "source": self.identity.name,
            "total": len(lessons),
        }
        try:
            envelope_size = len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) + 512
        except (TypeError, ValueError):
            raise HubError("accepted lessons could not be encoded") from None
        while envelope_size > MAX_BODY and len(fitted) > 1:
            fitted.pop()
            payload["lessons"] = fitted
            envelope_size = len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) + 512
        outcome = self._originate(
            "lesson_batch", payload, inbox_kind="lesson_batch", peer_name="", status="sent"
        )
        outcome["lessons"] = len(fitted)
        outcome["total"] = len(lessons)
        record_event(
            self.directory,
            "share",
            counts={
                "lessons": len(fitted),
                "sent": outcome["sent"],
                "failed": outcome["failed"],
            },
        )
        return outcome

    def ask(self, question: str) -> Dict[str, Any]:
        """Broadcast a debugging help request to the mesh."""
        self._require_network()
        self._require_peers()
        text = (question or "").strip()
        if not text:
            raise HubError("a question is required")
        if len(text) > MAX_QUESTION:
            raise HubError(f"the question is longer than {MAX_QUESTION} characters; shorten it")
        payload = {"question": text}
        outcome = self._originate(
            "help_request", payload, inbox_kind="help_request", peer_name="", status="open"
        )
        record_event(
            self.directory,
            "ask",
            counts={"sent": outcome["sent"], "failed": outcome["failed"]},
        )
        return outcome

    def answer(self, inbox_seq: int, text: str) -> Dict[str, Any]:
        """Answer a friend's help request from the inbox."""
        self._require_network()
        self._require_peers()
        item = self.store.get_inbox(inbox_seq)
        if item is None:
            raise HubError(f"no inbox item #{inbox_seq}")
        if item["direction"] != "in" or item["kind"] != "help_request":
            raise HubError(f"inbox item #{inbox_seq} is not a help request from a friend")
        if item["status"] == "answered":
            raise HubError(f"inbox item #{inbox_seq} is already answered")
        answer = (text or "").strip()
        if not answer:
            raise HubError("an answer is required")
        if len(answer) > MAX_ANSWER:
            raise HubError(f"the answer is longer than {MAX_ANSWER} characters; shorten it")
        target = item["peer_node"]
        if not _ID_RE.fullmatch(target):
            raise HubError(f"inbox item #{inbox_seq} has no sender to reply to")
        target_box = str(item.get("peer_box") or "")
        if not target_box:
            raise HubError(
                f"inbox item #{inbox_seq} has no sender key to encrypt an answer; ask them to re-link or resend"
            )
        payload = {
            "request": item["envelope_id"],
            "question": str(item["payload"].get("question") or "")[:300],
            "answer": answer,
        }
        outcome = self._originate(
            "help_answer",
            payload,
            to=target,
            recipient_box=target_box,
            inbox_kind="help_answer",
            peer_name=item["peer_name"],
            status="sent",
            reply_to=item["envelope_id"],
        )
        if outcome["sent"] + outcome["queued"] == 0:
            first = outcome["peers"][0]["error"] if outcome["peers"] else "no hub peers"
            raise HubError(f"could not deliver the answer: {first}")
        self.store.update_status(inbox_seq, "answered")
        record_event(
            self.directory,
            "answer",
            peer=item["peer_name"],
            counts={"sent": outcome["sent"], "queued": outcome["queued"]},
        )
        return outcome

    def share_improvement(self, request_id: str, improver: Any) -> Dict[str, Any]:
        """Offer a pending self-improvement request's diff for friends' opinions."""
        self._require_network()
        self._require_peers()
        request_id = str(request_id or "").strip()
        if not _REQUEST_ID_RE.fullmatch(request_id):
            raise HubError(f"invalid self-improvement request id: {request_id!r}")
        request = improver.get(request_id)
        data = request.data
        diff = str(data.get("diff") or "")
        files: List[Dict[str, str]] = []
        for item in data.get("files") or []:
            if not isinstance(item, dict):
                continue
            path = _text(item.get("path"), 240)
            if path:
                files.append(
                    {"path": path, "action": "delete" if not item.get("after_exists") else "write"}
                )
        verify_ok = data.get("verify_ok")
        if not isinstance(verify_ok, bool):
            verify_ok = None
        created = data.get("created")
        if isinstance(created, bool) or not isinstance(created, (int, float)):
            created = 0.0
        payload = {
            "request_id": request.id,
            "summary": _text(data.get("summary"), MAX_SUMMARY),
            "diff": diff[:MAX_DIFF],
            "diff_trimmed": len(diff) > MAX_DIFF,
            "files": files[:MAX_FILES],
            "state": _text(data.get("state"), 24),
            "verify_command": _text(data.get("verify_command"), 300),
            "verify_ok": verify_ok,
            "created": float(created),
        }
        outcome = self._originate(
            "improve_share", payload, inbox_kind="improve_share", peer_name="", status="shared"
        )
        outcome["request_id"] = request.id
        record_event(
            self.directory,
            "share_improve",
            counts={"sent": outcome["sent"], "failed": outcome["failed"]},
        )
        return outcome

    def review_improvement(self, inbox_seq: int, verdict: str, note: str = "") -> Dict[str, Any]:
        """Send an advisory verdict on a friend's shared improvement request."""
        self._require_network()
        self._require_peers()
        verdict = (verdict or "").strip().lower()
        if verdict not in ("approve", "reject"):
            raise HubError("verdict must be approve or reject")
        item = self.store.get_inbox(inbox_seq)
        if item is None:
            raise HubError(f"no inbox item #{inbox_seq}")
        if item["direction"] != "in" or item["kind"] != "improve_share":
            raise HubError(
                f"inbox item #{inbox_seq} is not a shared improvement from a friend"
            )
        if item["status"] == "reviewed":
            raise HubError(f"inbox item #{inbox_seq} is already reviewed")
        target = item["peer_node"]
        if not _ID_RE.fullmatch(target):
            raise HubError(f"inbox item #{inbox_seq} has no sender to reply to")
        target_box = str(item.get("peer_box") or "")
        if not target_box:
            raise HubError(
                f"inbox item #{inbox_seq} has no sender key to encrypt a review; ask them to resend"
            )
        request_id = str(item["payload"].get("request_id") or "")
        if not _REQUEST_ID_RE.fullmatch(request_id):
            raise HubError(f"inbox item #{inbox_seq} has an invalid request id")
        text = (note or "").strip()
        if len(text) > MAX_NOTE:
            raise HubError(f"the note is longer than {MAX_NOTE} characters; shorten it")
        payload = {
            "request_id": request_id,
            "verdict": verdict,
            "note": text,
            "summary": _text(item["payload"].get("summary"), 1000),
        }
        outcome = self._originate(
            "improve_review",
            payload,
            to=target,
            recipient_box=target_box,
            inbox_kind="improve_review",
            peer_name=item["peer_name"],
            status="sent",
            reply_to=item["envelope_id"],
        )
        if outcome["sent"] + outcome["queued"] == 0:
            first = outcome["peers"][0]["error"] if outcome["peers"] else "no hub peers"
            raise HubError(f"could not deliver the review: {first}")
        self.store.update_status(inbox_seq, "reviewed")
        record_event(
            self.directory,
            "review_improve",
            peer=item["peer_name"],
            counts={"sent": outcome["sent"], "queued": outcome["queued"]},
        )
        return outcome

    def mesh_ping(self) -> Dict[str, Any]:
        """Send a broadcast ping through the mesh; replies land in the inbox."""
        self._require_network()
        self._require_peers()
        outcome = self._originate(
            "ping",
            {"node": self.identity.name},
            inbox_kind="ping",
            peer_name="",
            status="sent",
        )
        record_event(self.directory, "ping", counts={"sent": outcome["sent"]})
        return outcome

    # -- village channels --------------------------------------------------
    @staticmethod
    def _channel_key(channel: Dict[str, Any]) -> bytes:
        try:
            key = b64d(str(channel.get("key") or ""))
        except CryptoError:
            raise HubError("this channel has an invalid key; join it again with a fresh code") from None
        if len(key) != 32:
            raise HubError("this channel has an invalid key; join it again with a fresh code")
        return key

    def _channel_view(self, channel: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "channel_id": channel["channel_id"],
            "name": channel["name"],
            "kind": channel["kind"],
            "wardens": list(channel.get("wardens") or []),
            "created": float(channel.get("created") or 0.0),
        }

    def _require_channel(self, name: str) -> Dict[str, Any]:
        channel = self.store.channel_by_name(name)
        if channel is None:
            raise HubError(
                f"no channel named {name!r}; create one with `offgrid hub channel create NAME` "
                "or join with a channel code"
            )
        return channel

    def create_channel(
        self, name: str, kind: str = "chat", wardens: Sequence[str] = ()
    ) -> Dict[str, Any]:
        """Create a local channel with a fresh 256-bit key."""
        clean = clean_name(name, "")
        if not clean:
            raise HubError("a channel name is required")
        kind = (kind or "chat").strip().lower()
        if kind not in ("chat", "alert"):
            raise HubError("channel kind must be chat or alert")
        if self.store.channel_by_name(clean) is not None:
            raise HubError(f"a channel named {clean!r} already exists")
        wardens_list: List[str] = []
        if kind == "alert":
            for node_id in wardens:
                node_id = str(node_id or "").strip().lower()
                if not _NODE_ID_RE.fullmatch(node_id):
                    raise HubError(f"invalid warden node id: {node_id!r}")
                if node_id not in wardens_list:
                    wardens_list.append(node_id)
            if self.identity.node_id not in wardens_list:
                wardens_list.insert(0, self.identity.node_id)
        elif wardens:
            raise HubError("only alert channels have wardens")
        key = new_channel_key()
        key_b64 = b64e(key)
        owner = self.identity.node_id
        owner_pub = b64e(self.identity.sign_pub)
        channel_id = derive_channel_id(kind, key_b64, owner)
        created = time.time()
        roster_sig = ""
        if kind == "alert":
            roster_sig = self.identity.sign(
                _channel_roster_bytes(
                    {
                        "id": channel_id,
                        "name": clean,
                        "kind": kind,
                        "key": key_b64,
                        "owner": owner,
                        "owner_pub": owner_pub,
                        "wardens": wardens_list,
                    }
                )
            )
        self.store.add_channel(
            channel_id,
            clean,
            kind,
            key_b64,
            wardens_list,
            created,
            owner=owner,
            owner_pub=owner_pub,
            roster_sig=roster_sig,
        )
        record_event(
            self.directory,
            "channel_create",
            peer=clean,
            counts={"alert": 1 if kind == "alert" else 0},
        )
        channel = self.store.channel_by_id(channel_id)
        result = self._channel_view(channel or {})
        result["key"] = key_b64
        return result

    def channels(self) -> List[Dict[str, Any]]:
        return [self._channel_view(channel) for channel in self.store.channels()]

    def channel_invite(
        self,
        name: str,
        extra_wardens: Sequence[str] = (),
        expires_hours: float = 0.0,
    ) -> Dict[str, Any]:
        """Make a channel invite code. It carries the shared channel key."""
        channel = self._require_channel(name)
        wardens_list = list(channel.get("wardens") or [])
        owner = str(channel.get("owner") or "")
        owner_pub = str(channel.get("owner_pub") or "")
        roster_sig = str(channel.get("roster_sig") or "")
        if not _NODE_ID_RE.fullmatch(owner) or not owner_pub:
            raise HubError(
                "this channel has no owner record; leave it and join again with a fresh code"
            )
        if channel["kind"] == "alert":
            if self.identity.node_id not in wardens_list:
                raise HubError(
                    "only a warden of this alert channel can create an invite code"
                )
            if extra_wardens:
                if self.identity.node_id != owner:
                    raise HubError(
                        "only the channel owner can change wardens; wardens can send a regular invite"
                    )
                for node_id in extra_wardens:
                    node_id = str(node_id or "").strip().lower()
                    if not _NODE_ID_RE.fullmatch(node_id):
                        raise HubError(f"invalid warden node id: {node_id!r}")
                    if node_id not in wardens_list:
                        wardens_list.append(node_id)
                roster_sig = self.identity.sign(
                    _channel_roster_bytes(
                        {
                            "id": channel["channel_id"],
                            "name": channel["name"],
                            "kind": channel["kind"],
                            "key": channel["key"],
                            "owner": owner,
                            "owner_pub": owner_pub,
                            "wardens": wardens_list,
                        }
                    )
                )
                self.store.add_channel(
                    channel["channel_id"],
                    channel["name"],
                    channel["kind"],
                    channel["key"],
                    wardens_list,
                    float(channel.get("created") or time.time()),
                    owner=owner,
                    owner_pub=owner_pub,
                    roster_sig=roster_sig,
                )
            if not roster_sig:
                raise HubError(
                    "this alert channel has no signed roster; create it again"
                )
        elif extra_wardens:
            raise HubError("only alert channels have wardens")
        hours = float(expires_hours) if expires_hours else CHANNEL_INVITE_TTL / 3600.0
        if hours < 1 or hours > 24 * 30:
            raise HubError("channel invite expiry must be from 1 hour to 30 days")
        expires = time.time() + hours * 3600.0
        payload: Dict[str, Any] = {
            "offgrid_hub_channel": CHANNEL_INVITE_VERSION,
            "id": channel["channel_id"],
            "name": channel["name"],
            "kind": channel["kind"],
            "key": channel["key"],
            "owner": owner,
            "owner_pub": owner_pub,
            "wardens": wardens_list,
            "by": self.identity.node_id,
            "by_pub": b64e(self.identity.sign_pub),
            "exp": expires,
            "roster_sig": roster_sig,
        }
        payload["sig"] = self.identity.sign(_channel_invite_bytes(payload))
        code = encode_channel_invite(payload)
        if len(code) > MAX_CODE_CHARS:
            raise HubError(
                "the warden list is too large for a channel invite code; use fewer wardens"
            )
        record_event(self.directory, "channel_invite", peer=channel["name"])
        return {
            "channel_id": channel["channel_id"],
            "name": channel["name"],
            "kind": channel["kind"],
            "wardens": wardens_list,
            "expires": expires,
            "invite": code,
        }

    def join_channel(self, code: str) -> Dict[str, Any]:
        """Join a channel from a signed out-of-band invite code (no network needed)."""
        data = decode_channel_invite(code)
        other = self.store.channel_by_id(data["id"])
        if other is not None:
            for field, label in (
                ("name", "name"),
                ("kind", "kind"),
                ("key", "key"),
                ("owner", "owner"),
                ("owner_pub", "owner key"),
            ):
                if str(other.get(field) or "") != str(data[field]):
                    raise HubError(
                        f"this channel code changes the channel {label}; leave it first and join with a new code"
                    )
        clash = self.store.channel_by_name(data["name"])
        if clash is not None and clash["channel_id"] != data["id"]:
            raise HubError(
                f"a different channel named {data['name']!r} already exists; leave it first"
            )
        self.store.add_channel(
            data["id"],
            data["name"],
            data["kind"],
            data["key"],
            data["wardens"],
            time.time(),
            owner=data["owner"],
            owner_pub=data["owner_pub"],
            roster_sig=data["roster_sig"],
        )
        record_event(
            self.directory,
            "channel_join",
            peer=data["name"],
            counts={"alert": 1 if data["kind"] == "alert" else 0},
        )
        channel = self.store.channel_by_id(data["id"])
        return self._channel_view(channel or {})

    def leave_channel(self, name: str) -> bool:
        removed = self.store.remove_channel(name)
        if removed:
            record_event(self.directory, "channel_leave", peer=clean_name(name, ""))
        return removed

    def channel_send(self, name: str, text: str) -> Dict[str, Any]:
        """Send a sealed message to every member of a channel, via the mesh."""
        self._require_network()
        self._require_peers()
        channel = self._require_channel(name)
        message = (text or "").strip()
        if not message:
            raise HubError("a message is required")
        if len(message) > MAX_CHANNEL_TEXT:
            raise HubError(
                f"the message is longer than {MAX_CHANNEL_TEXT} characters; shorten it"
            )
        key = self._channel_key(channel)
        payload = {"text": message}
        outcome = self._originate(
            "channel_msg",
            payload,
            channel_key=key,
            channel_id=channel["channel_id"],
            inbox_kind="channel_msg",
            peer_name="",
            status="sent",
            inbox_payload={
                "channel": channel["name"],
                "channel_id": channel["channel_id"],
                "text": message,
                "node": self.identity.name,
            },
        )
        self.store.add_channel_msg(
            channel["channel_id"],
            outcome["envelope"]["id"],
            self.identity.node_id,
            self.identity.name,
            "msg",
            {"text": message, "node": self.identity.name, "channel": channel["name"]},
            "out",
            float(outcome["envelope"]["created"]),
        )
        record_event(
            self.directory,
            "channel_send",
            peer=channel["name"],
            counts={
                "sent": outcome["sent"],
                "queued": outcome["queued"],
                "failed": outcome["failed"],
            },
        )
        outcome["channel"] = channel["name"]
        return outcome

    def channel_read(self, name: str, limit: int = 50) -> List[Dict[str, Any]]:
        channel = self._require_channel(name)
        return self.store.channel_msgs(channel["channel_id"], limit=limit)

    # -- village alerts ----------------------------------------------------
    def send_alert(
        self,
        text: str,
        level: str = "warning",
        channel: str = "",
        minutes: int = 0,
    ) -> Dict[str, Any]:
        """Broadcast a sealed alert from an alert channel warden."""
        self._require_network()
        self._require_peers()
        level = (level or "warning").strip().lower()
        if level not in ALERT_LEVELS:
            raise HubError("alert level must be info, warning or emergency")
        message = (text or "").strip()
        if not message:
            raise HubError("alert text is required")
        if len(message) > MAX_ALERT_TEXT:
            raise HubError(
                f"the alert is longer than {MAX_ALERT_TEXT} characters; shorten it"
            )
        if channel:
            chosen = self._require_channel(channel)
        else:
            alert_channels = [c for c in self.store.channels() if c["kind"] == "alert"]
            if not alert_channels:
                raise HubError(
                    "no alert channel yet; create one with `offgrid hub channel create NAME --alert`"
                )
            if len(alert_channels) > 1:
                raise HubError("more than one alert channel exists; choose one with --channel NAME")
            chosen = alert_channels[0]
        if chosen["kind"] != "alert":
            raise HubError(f"channel {chosen['name']!r} is a chat channel, not an alert channel")
        if self.identity.node_id not in chosen["wardens"]:
            raise HubError(
                f"you are not a warden of alert channel {chosen['name']!r}; "
                f"ask the channel owner to add your node id: {self.identity.node_id}"
            )
        minutes = int(minutes or 0) or ALERT_DEFAULT_MINUTES[level]
        if minutes < 1 or minutes > MAX_ALERT_MINUTES:
            raise HubError(f"alert lifetime must be 1 to {MAX_ALERT_MINUTES} minutes")
        key = self._channel_key(chosen)
        payload = {"text": message, "level": level, "minutes": minutes}
        outcome = self._originate(
            "alert",
            payload,
            channel_key=key,
            channel_id=chosen["channel_id"],
            inbox_kind="alert",
            peer_name="",
            status="sent",
            inbox_payload={
                "alert_id": "",
                "level": level,
                "text": message,
                "channel": chosen["name"],
                "channel_id": chosen["channel_id"],
                "minutes": minutes,
                "node": self.identity.name,
            },
        )
        alert_id = outcome["envelope"]["id"]
        created = float(outcome["envelope"]["created"])
        expires = created + minutes * 60
        self.store.add_alert(
            alert_id,
            chosen["channel_id"],
            self.identity.node_id,
            self.identity.name,
            b64e(self.identity.box_pub),
            level,
            message,
            created,
            expires,
            "out",
        )
        if outcome["inbox"] is not None:
            self.store.update_inbox_payload(
                outcome["inbox"],
                {
                    "alert_id": alert_id,
                    "level": level,
                    "text": message,
                    "channel": chosen["name"],
                    "channel_id": chosen["channel_id"],
                    "expires": expires,
                    "minutes": minutes,
                    "node": self.identity.name,
                },
            )
        record_event(
            self.directory,
            "alert_send",
            peer=chosen["name"],
            counts={
                "sent": outcome["sent"],
                "queued": outcome["queued"],
                "emergency": 1 if level == "emergency" else 0,
            },
        )
        outcome.update(
            {
                "alert_id": alert_id,
                "expires": expires,
                "channel": chosen["name"],
                "level": level,
                "minutes": minutes,
            }
        )
        return outcome

    def alerts(self, include_expired: bool = False, limit: int = 200) -> List[Dict[str, Any]]:
        return self.store.alerts(include_expired=include_expired, limit=limit)

    def ack_alert(self, prefix: str) -> Dict[str, Any]:
        """Acknowledge a friend's alert; the origin sees who answered."""
        self._require_network()
        self._require_peers()
        matches = self.store.find_alerts(prefix)
        if not matches:
            raise HubError(f"no alert matches {prefix!r}")
        if len(matches) > 1:
            raise HubError(f"{prefix!r} matches more than one alert; use more characters")
        alert = matches[0]
        if alert["direction"] != "in":
            raise HubError("that alert was sent by you; only receivers acknowledge it")
        if not alert["origin_box"]:
            raise HubError("this alert has no sender key to reply to")
        if any(item.get("node") == self.identity.node_id for item in alert["acks"]):
            raise HubError("you already acknowledged this alert")
        channel = self.store.channel_by_id(alert["channel_id"])
        if channel is None:
            raise HubError(
                "you are no longer in the channel for this alert; rejoin it to acknowledge"
            )
        proof = hmac.new(
            self._channel_key(channel),
            f"{_ALERT_ACK_CONTEXT}|{alert['alert_id']}|{self.identity.node_id}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        outcome = self._originate(
            "alert_ack",
            {
                "alert": alert["alert_id"],
                "channel": alert["channel_id"],
                "proof": proof,
            },
            to=alert["origin"],
            recipient_box=alert["origin_box"],
            inbox_kind="alert_ack",
            peer_name=alert["origin_name"],
            status="sent",
            reply_to=alert["alert_id"],
        )
        if outcome["sent"] + outcome["queued"] == 0:
            first = outcome["peers"][0]["error"] if outcome["peers"] else "no hub peers"
            raise HubError(f"could not deliver the acknowledgement: {first}")
        self.store.ack_alert(alert["alert_id"], self.identity.name, self.identity.node_id, time.time())
        record_event(
            self.directory,
            "alert_ack_send",
            peer=alert["origin_name"],
            counts={"sent": outcome["sent"], "queued": outcome["queued"]},
        )
        return outcome

    # -- direct messages and drones ---------------------------------------
    def send_direct(self, peer_name: str, text: str) -> Dict[str, Any]:
        """Send a sealed one-to-one message to a linked friend."""
        self._require_network()
        self._require_peers()
        peer = self.peers.get(peer_name)
        if peer is None:
            raise HubError(f"no hub peer named {peer_name!r}")
        message = (text or "").strip()
        if not message:
            raise HubError("a message is required")
        if len(message) > MAX_ANSWER:
            raise HubError(f"the message is longer than {MAX_ANSWER} characters; shorten it")
        if not peer.get("box"):
            raise HubError(
                f"peer {peer['name']!r} has no encryption key; create a new invite and join again"
            )
        outcome = self._originate(
            "direct_msg",
            {"text": message},
            to=peer["node_id"],
            recipient_box=peer["box"],
            inbox_kind="direct_msg",
            peer_name=peer["name"],
            status="sent",
            inbox_payload={"text": message, "node": peer["name"]},
            peer_box=peer["box"],
        )
        record_event(
            self.directory,
            "direct_msg_send",
            peer=peer["name"],
            counts={"sent": outcome["sent"], "queued": outcome["queued"]},
        )
        return outcome

    def report_drone(
        self,
        drone: str,
        status: str = "ok",
        battery: Optional[int] = None,
        lat: Optional[float] = None,
        lon: Optional[float] = None,
        alt: Optional[float] = None,
        note: str = "",
        channel: str = "",
    ) -> Dict[str, Any]:
        """Send a sealed drone position/status report to a channel."""
        self._require_network()
        self._require_peers()
        if channel:
            chosen = self._require_channel(channel)
        else:
            channels = self.store.channels()
            if not channels:
                raise HubError(
                    "no channel yet; create one with `offgrid hub channel create NAME` first"
                )
            alert_channels = [c for c in channels if c["kind"] == "alert"]
            chosen = alert_channels[0] if alert_channels else channels[0]
        payload = {
            "drone": drone,
            "status": status,
            "battery": battery,
            "lat": lat,
            "lon": lon,
            "alt": alt,
            "note": note,
        }
        report = _normalise_drone_report(payload)
        if report is None:
            raise HubError(
                "invalid drone report: check drone id, status, battery (0-100) and "
                "coordinates (lat -90..90, lon -180..180, given together)"
            )
        key = self._channel_key(chosen)
        outcome = self._originate(
            "drone_report",
            report,
            channel_key=key,
            channel_id=chosen["channel_id"],
            inbox_kind="drone_report",
            peer_name="",
            status="sent",
            inbox_payload={
                **report,
                "channel": chosen["name"],
                "channel_id": chosen["channel_id"],
                "node": self.identity.name,
            },
        )
        self.store.add_channel_msg(
            chosen["channel_id"],
            outcome["envelope"]["id"],
            self.identity.node_id,
            self.identity.name,
            "drone",
            {**report, "node": self.identity.name, "channel": chosen["name"]},
            "out",
            float(outcome["envelope"]["created"]),
        )
        record_event(
            self.directory,
            "drone_report_send",
            peer=chosen["name"],
            counts={"sent": outcome["sent"], "queued": outcome["queued"]},
        )
        outcome.update({"report": report, "channel": chosen["name"]})
        return outcome

    def drone_reports(self, limit: int = 100) -> List[Dict[str, Any]]:
        return self.store.drone_reports(limit=limit)

    # -- inbox views -------------------------------------------------------
    def inbox(self, limit: int = 50) -> List[Dict[str, Any]]:
        return self.store.inbox(limit=limit)

    def get_inbox(self, seq: int) -> Optional[Dict[str, Any]]:
        return self.store.get_inbox(seq)

    def peer_reviews(self, request_id: str) -> List[Dict[str, Any]]:
        return self.store.reviews(request_id)


def peer_reviews(config: Config, request_id: str) -> List[Dict[str, Any]]:
    """Friend verdicts recorded for one improvement request; empty when none."""
    path = hub_dir(config) / "hub.db"
    if not path.is_file():
        return []
    try:
        store = HubStore(path)
    except (OSError, sqlite3.Error):
        return []
    try:
        return store.reviews(request_id)
    except sqlite3.Error:
        return []
    finally:
        store.close()


# ---------------------------------------------------------------------------
# LAN discovery (same idea as fleet: broadcast a probe, hear who answers)
# ---------------------------------------------------------------------------
def discover_hubs(
    discovery_port: int,
    hosts: Sequence[str] = ("255.255.255.255",),
    timeout: float = 1.5,
) -> List[Dict[str, Any]]:
    """Broadcast for hubs on this LAN. Discovery never adds or trusts anyone."""
    replies: List[Dict[str, Any]] = []
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(0.2)
    except OSError:
        return replies
    seen = set()
    try:
        for host in hosts:
            try:
                sock.sendto(BEACON, (host, int(discovery_port)))
            except OSError:
                continue
        deadline = time.time() + max(0.1, float(timeout))
        while time.time() < deadline:
            try:
                payload, address = sock.recvfrom(4096)
            except (socket.timeout, OSError):
                continue
            try:
                data = json.loads(payload.decode("utf-8", errors="replace"))
            except ValueError:
                continue
            if not isinstance(data, dict) or data.get("offgrid") != 1 or data.get("hub") != 1:
                continue
            node_id = str(data.get("node_id") or "")
            if not _ID_RE.fullmatch(node_id) or node_id in seen:
                continue
            seen.add(node_id)
            raw_port = data.get("port")
            port = raw_port if isinstance(raw_port, int) and 0 < raw_port < 65536 else 0
            replies.append(
                {
                    "node_id": node_id,
                    "name": clean_name(data.get("name"), "offgrid"),
                    "port": port,
                    "host": address[0],
                    "url": f"http://{address[0]}:{port}" if port else f"http://{address[0]}",
                }
            )
    finally:
        sock.close()
    return replies


# ---------------------------------------------------------------------------
# the server side
# ---------------------------------------------------------------------------
def _bearer_token(header: Optional[str]) -> str:
    raw = (header or "").strip()
    if len(raw) < 8 or raw[:7].lower() != "bearer ":
        return ""
    return raw[7:].strip()


class _HubHTTPServer(ThreadingHTTPServer):
    """Threaded HTTP server with bounded connections and a village backlog."""

    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 128

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._slots = threading.BoundedSemaphore(MAX_CONNECTIONS)

    def process_request(self, request: Any, client_address: Any) -> None:
        if not self._slots.acquire(blocking=False):
            try:
                request.sendall(
                    b"HTTP/1.1 503 Service Unavailable\r\n"
                    b"Content-Length: 0\r\nConnection: close\r\n\r\n"
                )
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._slots.release()
            raise

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


class HubServer:
    """Serve one node to authenticated friends and answer LAN beacons."""

    def __init__(
        self,
        node: HubNode,
        host: str = "0.0.0.0",
        port: Optional[int] = None,
        flush_interval: float = 5.0,
    ) -> None:
        self.node = node
        self._initial_node = node
        self.host = host or "0.0.0.0"
        self.port = int(port if port is not None else node.port)
        self.flush_interval = float(flush_interval)
        self._generation = node.security.generation()
        self._reload_lock = threading.RLock()
        self._retired_nodes: List[HubNode] = []
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._beacon: Optional[threading.Thread] = None
        self._beacon_stop = threading.Event()
        self._flush_stop = threading.Event()
        self._flush_thread: Optional[threading.Thread] = None

    def info(self) -> Dict[str, Any]:
        return self.node.info()

    # -- live key reload ---------------------------------------------------
    def refresh(self) -> Optional[HubNode]:
        """Return the current node, reloading it after a key rotation.

        Returns None when security state is unreadable or a reload failed, so
        the caller fails closed. During an active lockdown the old node is kept
        only so the request guard can answer 503; after unlock the next request
        swaps in a fresh node built from the rotated files.
        """
        current = self.node.security.generation()
        if current is None:
            return None
        if current == self._generation:
            return self.node
        if self.node.security.locked_down():
            return self.node
        try:
            self._refresh_node()
        except HubError:
            return None
        return self.node

    def _refresh_node(self) -> None:
        """Swap in a node for the rotated identity, peer book and store."""
        with self._reload_lock:
            old = self.node
            current = old.security.generation()
            if current is None:
                raise HubError("security state is unreadable")
            if current == self._generation:
                return
            if old.security.locked_down():
                return
            try:
                fresh = HubNode(old.config, port=self.port, url=old.url)
            except Exception as exc:  # noqa: BLE001 - any reload error fails closed
                raise HubError(f"could not reload hub keys: {exc}") from None
            fresh.port = self.port
            self.node = fresh
            self._generation = current
            # Keep the replaced node open until stop so a request already in
            # flight can finish without touching a closed database.
            self._retired_nodes.append(old)

    def _flush_loop(self) -> None:
        while not self._flush_stop.wait(self.flush_interval):
            node = self.refresh()
            if node is None:
                continue
            if node.security.locked_down():
                break
            try:
                node.flush_outbox()
            except Exception:  # noqa: BLE001 - the retry loop must keep running
                continue

    def _start_beacon(self) -> None:
        port = self.port + DISCOVERY_OFFSET
        if port > 65535:
            return
        stop = self._beacon_stop
        server = self

        def listen() -> None:
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("", port))
                sock.settimeout(0.2)
            except OSError:
                return
            try:
                while not stop.is_set():
                    try:
                        payload, address = sock.recvfrom(1024)
                    except (socket.timeout, OSError):
                        continue
                    if payload != BEACON:
                        continue
                    current = server.refresh()
                    if current is None or current.security.locked_down():
                        continue
                    reply = {
                        "offgrid": 1,
                        "hub": 1,
                        "version": VERSION,
                        "node_id": current.identity.node_id,
                        "name": current.identity.name,
                        "port": server.port,
                    }
                    try:
                        sock.sendto(json.dumps(reply).encode("utf-8"), address)
                    except OSError:
                        continue
            finally:
                sock.close()

        self._beacon = threading.Thread(target=listen, daemon=True)
        self._beacon.start()

    def start(self, host: Optional[str] = None) -> int:
        if host:
            self.host = host
        self._beacon_stop.clear()
        self._flush_stop.clear()
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            server_version = "offgrid-hub"
            sys_version = ""
            timeout = 10

            def log_message(self, *args: Any) -> None:  # keep the terminal clean
                pass

            def _send(self, code: int, payload: Dict[str, Any]) -> None:
                blob = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(blob)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                try:
                    self.wfile.write(blob)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass

            def _path(self) -> str:
                return urllib.parse.urlparse(self.path).path.rstrip("/")

            def _client_ip(self) -> str:
                try:
                    return str(self.client_address[0])
                except Exception:
                    return "?"

            def _security_denied(self, node: HubNode) -> bool:
                if node.security.request_verdict(self._client_ip()) != "ok":
                    self._send(503, {"error": "service temporarily unavailable"})
                    return True
                return False

            def _tripwire(self, node: HubNode, kind: str) -> None:
                try:
                    node.security.tripwire(kind, source=self._client_ip())
                    record_event(
                        node.directory,
                        "tripwire",
                        peer=printable(kind, 64),
                        counts={"locked": 1},
                    )
                except Exception:
                    pass

            def _spend_auth(self, node: HubNode) -> bool:
                # Every failed attempt spends a token, so guessing is slow and 429s.
                return node._allow("auth:" + self._client_ip(), AUTH_BURST, AUTH_PER_SECOND)

            def _reject_auth(
                self, node: HubNode, message: str = "a hub token is required"
            ) -> None:
                if not self._spend_auth(node):
                    self._send(429, {"error": "too many failed attempts; wait a minute"})
                else:
                    self._send(401, {"error": message})

            def _peer(self, node: HubNode) -> Optional[Dict[str, Any]]:
                token = _bearer_token(self.headers.get("Authorization"))
                return node.peers.find_by_token(token) if token else None

            def _read_body(self) -> Tuple[Optional[Dict[str, Any]], Optional[Tuple[int, Dict[str, Any]]]]:
                if self.headers.get("Transfer-Encoding"):
                    return None, (400, {"error": "chunked bodies are not accepted"})
                raw_length = self.headers.get("Content-Length")
                try:
                    length = int(raw_length or 0)
                except ValueError:
                    length = 0
                if length <= 0:
                    return None, (400, {"error": "bad body length"})
                if length > MAX_BODY:
                    return None, (413, {"error": "body too large"})
                try:
                    body = json.loads(self.rfile.read(length).decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    return None, (400, {"error": "invalid json"})
                if not isinstance(body, dict):
                    return None, (400, {"error": "invalid json object"})
                return body, None

            def do_GET(self) -> None:
                node = server.refresh()
                if node is None:
                    self._send(503, {"error": "service temporarily unavailable"})
                    return
                if self._security_denied(node):
                    return
                if self._path() != INFO_PATH:
                    self._send(404, {"error": "not found"})
                    return
                token = _bearer_token(self.headers.get("Authorization"))
                if token and node.security.is_decoy_token(token):
                    self._tripwire(node, "decoy_hub_token")
                    self._reject_auth(node)
                    return
                if self._peer(node) is None:
                    self._reject_auth(node)
                    return
                self._send(200, server.info())

            def do_POST(self) -> None:
                node = server.refresh()
                if node is None:
                    self._send(503, {"error": "service temporarily unavailable"})
                    return
                if self._security_denied(node):
                    return
                path = self._path()
                if path not in (HANDSHAKE_PATH, ENVELOPE_PATH):
                    self._send(404, {"error": "not found"})
                    return
                token = _bearer_token(self.headers.get("Authorization"))
                if not token:
                    self._reject_auth(node)
                    return
                if node.security.is_decoy_token(token):
                    self._tripwire(node, "decoy_hub_token")
                    self._reject_auth(node)
                    return
                if path == HANDSHAKE_PATH:
                    if not node._allow(
                        "handshake:" + self._client_ip(), HANDSHAKE_BURST, HANDSHAKE_PER_SECOND
                    ):
                        self._send(429, {"error": "too many handshake attempts; wait a minute"})
                        return
                    peer = node.peers.find_by_token(token)
                    invite = None if peer is not None else node.peers.find_invite(token)
                    if peer is None and invite is None:
                        self._reject_auth(node)
                        return
                    body, failure = self._read_body()
                    if failure is not None or body is None:
                        self._send(*(failure or (400, {"error": "bad request"})))
                        return
                    if node.security.is_decoy_node(
                        str(body.get("node_id") or ""),
                        str(body.get("pub") or ""),
                        str(body.get("box") or ""),
                    ):
                        self._tripwire(node, "decoy_identity")
                        self._reject_auth(node)
                        return
                    try:
                        checked = verify_handshake(
                            body, token, allow_http=node.allow_http
                        )
                        registered, joined = node.peers.register(
                            token,
                            checked["node_id"],
                            checked["url"],
                            checked["name"],
                            pub=checked["pub"],
                            box=checked["box"],
                        )
                    except HubError as exc:
                        if not self._spend_auth(node):
                            self._send(429, {"error": "too many failed attempts; wait a minute"})
                        else:
                            self._send(400, {"error": str(exc)})
                        return
                    record_event(
                        node.directory,
                        "handshake",
                        peer=registered["name"],
                        counts={"joined": 1 if joined else 0},
                    )
                    node_info = {
                        "node_id": node.identity.node_id,
                        "name": node.identity.name,
                        "pub": b64e(node.identity.sign_pub),
                        "box": b64e(node.identity.box_pub),
                    }
                    ack = canonical_bytes(
                        {
                            "context": _JOIN_ACK_CONTEXT,
                            "node_id": node.identity.node_id,
                            "box": node_info["box"],
                            "peer": checked["node_id"],
                            "token": _token_hash(token),
                        }
                    )
                    self._send(
                        200,
                        {
                            "ok": True,
                            "joined": joined,
                            "node": node_info,
                            "proof": node.identity.sign(ack),
                        },
                    )
                    return

                peer = node.peers.find_by_token(token)
                if peer is None:
                    self._reject_auth(node)
                    return
                body, failure = self._read_body()
                if failure is not None or body is None:
                    self._send(*(failure or (400, {"error": "bad request"})))
                    return
                if node.security.is_decoy_node(
                    str(body.get("origin") or ""),
                    str(body.get("origin_pub") or ""),
                    str(body.get("origin_box") or ""),
                ):
                    self._tripwire(node, "decoy_envelope")
                    self._reject_auth(node)
                    return
                try:
                    result = node.receive(body, via=peer["node_id"])
                except HubRateLimited as exc:
                    self._send(429, {"error": str(exc)})
                    return
                except HubError as exc:
                    self._send(400, {"error": str(exc)})
                    return
                except Exception:  # noqa: BLE001 - one bad envelope must not kill the server
                    self._send(500, {"error": "internal hub error"})
                    return
                self._send(200, {"ok": True, "result": result})

        self._httpd = _HubHTTPServer((self.host, self.port), Handler)
        self.port = self._httpd.server_address[1]
        self.node.port = self.port
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        )
        self._thread.start()
        self._start_beacon()
        if self.flush_interval > 0:
            self._flush_thread = threading.Thread(target=self._flush_loop, daemon=True)
            self._flush_thread.start()
        return self.port

    def stop(self) -> None:
        self._beacon_stop.set()
        self._flush_stop.set()
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread:
            self._thread.join(timeout=2)
            self._thread = None
        if self._beacon:
            self._beacon.join(timeout=2)
            self._beacon = None
        if self._flush_thread:
            self._flush_thread.join(timeout=2)
            self._flush_thread = None
        # A reloaded node is owned by the server; close it and replaced nodes.
        if self.node is not self._initial_node:
            try:
                self.node.close()
            except Exception:
                pass
        for retired in self._retired_nodes:
            try:
                retired.close()
            except Exception:
                pass
        self._retired_nodes.clear()
