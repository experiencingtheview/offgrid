"""Borrow computing power from the other devices you own.

A phone, a tablet, a spare laptop and a good desktop can all be on the same
network. This module lets one of them ask the others to run a model call: the
requesting machine keeps the workspace, the plan and the reviews, and the
strongest available peer does the token generation. Nothing touches the
internet - peers are LAN addresses only, and the whole feature is off unless
you ask for it.

Three parts:

- `Fleet` / `FleetProvider` - the requesting side. Keeps a registry of peers,
  ranks them by measured capability, routes each model call to the best one,
  and falls back to the local model when nobody answers.
- `FleetServer` - the donating side. `offgrid fleet serve` exposes this
  machine's model server over the LAN behind a shared token. With
  `--allow-exec`, it can also run commands for peers that have the token.
- Remote command execution is a separate opt-in on both sides. It keeps the
  private-LAN and token checks; destructive commands are refused.

Honesty rules that are enforced, not just documented:

- a peer that does not answer is marked with its error and skipped; the run
  continues locally instead of pretending the work happened elsewhere;
- the report says how many calls ran on which machine;
- public IP addresses are refused, so "peer" can never quietly mean "cloud".
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import wake_on_lan
from .config import Config
from .hardware import Capability, probe
from .http_servers import OffGridHTTPServer
from .lan_http import is_lan_url, pinned_http_opener, resolve_lan_url
from .models import Completion, Message
from .providers import LocalProvider, ProviderError, local_http_opener
from .tools import (
    DESTRUCTIVE,
    FORBIDDEN,
    MAX_OUTPUT,
    MAX_TIMEOUT,
    NETWORK,
    OFFLINE_SAFE,
    _matches,
)

DEFAULT_PORT = 8776
PEER_COOLDOWN_SECONDS = 30.0
DEFAULT_WAKE_COOLDOWN_SECONDS = 60.0
DEFAULT_WAKE_WAIT_SECONDS = 10.0
DISCOVERY_TIMEOUT = 0.8
BEACON = b"OFFGRID?/1"
MAX_BODY = 8 * 1024 * 1024


class FleetError(Exception):
    """A peer could not be used."""


def _env_bool(name: str, default: bool = True) -> bool:
    """Read a yes/no setting from the environment with a safe default."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    setting = str(raw).strip().lower()
    if setting in ("1", "true", "yes", "on"):
        return True
    if setting in ("0", "false", "no", "off"):
        return False
    return default


def _env_seconds(name: str, default: float, minimum: float, maximum: float) -> float:
    """Read a bounded duration from the environment."""
    try:
        value = float(os.environ.get(name, ""))
    except (TypeError, ValueError):
        return float(default)
    if not (value == value) or value in (float("inf"), float("-inf")):
        return float(default)
    return max(float(minimum), min(float(maximum), value))


def _post(url: str, payload: Dict[str, Any], token: str = "", timeout: int = 120) -> Dict[str, Any]:
    target = resolve_lan_url(url)
    if target is None:
        raise FleetError("peer URL does not resolve to a private local network address")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with pinned_http_opener(target).open(request, timeout=timeout) as response:
            raw = response.read(MAX_BODY + 1)
        if len(raw) > MAX_BODY:
            raise FleetError("peer response was too large")
        return json.loads(raw.decode("utf-8", errors="replace"))
    except ProviderError as exc:
        raise FleetError(str(exc)) from None
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            pass
        raise FleetError(f"HTTP {exc.code}{': ' + detail if detail else ''}") from None
    except (urllib.error.URLError, socket.timeout, TimeoutError) as exc:
        raise FleetError(f"unreachable ({getattr(exc, 'reason', exc)})") from None
    except ValueError:
        raise FleetError("answer was not JSON") from None


def _get(url: str, token: str = "", timeout: int = 5) -> Dict[str, Any]:
    target = resolve_lan_url(url)
    if target is None:
        raise FleetError("peer URL does not resolve to a private local network address")
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with pinned_http_opener(target).open(request, timeout=timeout) as response:
            raw = response.read(MAX_BODY + 1)
        if len(raw) > MAX_BODY:
            raise FleetError("peer response was too large")
        return json.loads(raw.decode("utf-8", errors="replace"))
    except ProviderError as exc:
        raise FleetError(str(exc)) from None
    except urllib.error.HTTPError as exc:
        raise FleetError(f"HTTP {exc.code}") from None
    except (urllib.error.URLError, socket.timeout, TimeoutError) as exc:
        raise FleetError(f"unreachable ({getattr(exc, 'reason', exc)})") from None
    except ValueError:
        raise FleetError("answer was not JSON") from None


# --------------------------------------------------------------------------
# peers
# --------------------------------------------------------------------------
def _peer_key(peer: "Peer") -> Tuple[str, str, str]:
    """Identity of a registry entry whose runtime state can be kept on reload."""
    return (peer.name, peer.url, peer.token)


def _base_peer_name(name: str) -> str:
    """Return a hostname without OffGrid's collision suffix (for example desk-2)."""
    text = str(name or "").strip().casefold()
    return re.sub(r"-\d+$", "", text)


def _names_match(known: str, discovered: str) -> bool:
    """True for the same hostname, including a unique-name numeric suffix."""
    known_text = str(known or "").strip().casefold()
    found_text = str(discovered or "").strip().casefold()
    if not known_text or not found_text:
        return False
    if known_text == found_text:
        return True
    known_base = _base_peer_name(known_text)
    found_base = _base_peer_name(found_text)
    if known_base != found_base:
        return False
    # Allow a suffix on one side only: desk-2 <-> desk.  Two different
    # suffixed names (desk-2 and desk-3) are different machines.
    return known_text == known_base or found_text == found_base


@dataclass
class Peer:
    name: str
    url: str
    token: str = ""
    tier: str = ""
    ram_gb: float = 0.0
    vram_gb: float = 0.0
    accelerators: Tuple[str, ...] = ()
    models: Tuple[str, ...] = ()
    last_seen: float = 0.0
    latency_ms: float = 0.0
    last_error: str = ""
    mac: str = ""

    def __post_init__(self) -> None:
        self.url = self.url.rstrip("/")
        if not is_lan_url(self.url):
            raise FleetError(
                f"{self.url} is not on your local network. Fleet peers must be private "
                "addresses (192.168.x.x, 10.x.x.x, .local) - OffGrid does not farm work out "
                "to the internet."
            )
        if self.mac:
            try:
                self.mac = wake_on_lan.normalize_mac(self.mac)
            except wake_on_lan.WakeError as exc:
                raise FleetError(f"invalid MAC address for {self.name}: {exc}") from None
        else:
            self.mac = ""

    @property
    def healthy(self) -> bool:
        return self.last_seen > 0 and not self.last_error

    @property
    def score(self) -> float:
        tier_weight = {"minimal": 1.0, "modest": 2.0, "capable": 3.0, "workstation": 4.0}
        return round(tier_weight.get(self.tier, 1.0) * 100 + self.ram_gb + 2 * self.vram_gb, 2)

    def as_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["accelerators"] = list(self.accelerators)
        data["models"] = list(self.models)
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Peer":
        return cls(
            name=str(data.get("name") or "peer"),
            url=str(data.get("url") or ""),
            token=str(data.get("token") or ""),
            tier=str(data.get("tier") or ""),
            ram_gb=float(data.get("ram_gb") or 0.0),
            vram_gb=float(data.get("vram_gb") or 0.0),
            accelerators=tuple(data.get("accelerators") or ()),
            models=tuple(data.get("models") or ()),
            last_seen=float(data.get("last_seen") or 0.0),
            latency_ms=float(data.get("latency_ms") or 0.0),
            last_error=str(data.get("last_error") or ""),
            mac=str(data.get("mac") or ""),
        )


def peer_from_discovery(
    entry: Dict[str, Any], token: str = "", fallback_port: int = DEFAULT_PORT
) -> Peer:
    """Build a peer from one UDP discovery reply.

    The beacon advertises only what is needed to connect. It never carries the
    shared token, so the caller has to supply that separately.
    """
    host = str(entry.get("host") or "").strip()
    if not host:
        raise FleetError("discovery reply had no address")
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    try:
        port = int(entry.get("port") or fallback_port)
    except (TypeError, ValueError):
        raise FleetError("discovery reply had an invalid port") from None
    peer = Peer(
        name=str(entry.get("name") or "peer").strip() or "peer",
        url=f"http://{host}:{port}",
        token=token,
    )
    peer.tier = str(entry.get("tier") or "")
    peer.accelerators = tuple(str(item) for item in (entry.get("accelerators") or ()))
    peer.models = tuple(str(item) for item in (entry.get("models") or ()))
    for field_name in ("ram_gb", "vram_gb"):
        try:
            setattr(peer, field_name, float(entry.get(field_name) or 0.0))
        except (TypeError, ValueError):
            setattr(peer, field_name, 0.0)
    peer.last_seen = time.time()
    return peer


@dataclass
class Fleet:
    """The peers this machine knows about, in a small JSON file."""

    config: Config
    peers: List[Peer] = field(default_factory=list)
    # A peer that just failed is skipped for a short while, so a sleeping mini
    # PC costs one slow attempt instead of one on every message.
    _retry_after: Dict[str, float] = field(
        default_factory=dict, repr=False, compare=False, init=False
    )
    _lock: Any = field(
        default_factory=threading.RLock, repr=False, compare=False, init=False
    )
    _signature: Optional[Tuple[int, int, str]] = field(
        default=None, repr=False, compare=False, init=False
    )
    _registry_seen: bool = field(
        default=False, repr=False, compare=False, init=False
    )

    @property
    def path(self) -> Path:
        return Path(self.config.workspace) / self.config.fleet_file

    # -- registry --------------------------------------------------------
    def _read_registry(self) -> Tuple[Optional[bytes], Optional[Tuple[int, int, str]]]:
        """Read the registry bytes and a content signature.

        The file holds only a small peer list.  Reading and hashing it is cheap
        and catches same-size rewrites that a coarse mtime check can miss.
        """
        try:
            raw = self.path.read_bytes()
            stat = self.path.stat()
        except OSError:
            return None, None
        signature = (
            int(stat.st_mtime_ns),
            int(stat.st_size),
            hashlib.sha256(raw).hexdigest(),
        )
        return raw, signature

    @staticmethod
    def _decode_registry(raw: bytes) -> Optional[List[Peer]]:
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeError, ValueError):
            return None
        entries = data.get("peers") if isinstance(data, dict) else None
        if not isinstance(entries, list):
            return None
        peers: List[Peer] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            try:
                peers.append(Peer.from_dict(entry))
            except FleetError:
                continue
        return peers

    def load(self) -> "Fleet":
        raw, signature = self._read_registry()
        if raw is None:
            with self._lock:
                self._signature = None
                self._registry_seen = False
            return self
        loaded = self._decode_registry(raw)
        if loaded is None:
            return self
        with self._lock:
            self.peers = loaded
            self._signature = signature
            self._registry_seen = True
            urls = {peer.url for peer in loaded}
            self._retry_after = {
                url: deadline
                for url, deadline in self._retry_after.items()
                if url in urls
            }
        return self

    def refresh(self, force: bool = False) -> bool:
        """Reload the registry when its file changed since the last read.

        Returns True when the peer list was reloaded.  Runtime fields for
        unchanged entries (name, URL and token) survive the reload, including
        their cooldown so a failing peer does not get retried too soon.  A
        removed or replaced peer loses its old runtime state.  A corrupt or
        unreadable registry is ignored, leaving the last good peer list live.
        """
        raw, signature = self._read_registry()
        with self._lock:
            if raw is None:
                if self._registry_seen or self._signature is not None:
                    self.peers = []
                    self._retry_after = {}
                    self._signature = None
                    self._registry_seen = False
                    return True
                self._signature = None
                return False
            if not force and signature is not None and signature == self._signature:
                return False
            loaded = self._decode_registry(raw)
            if loaded is None:
                # Keep the last good list if another process is mid-write or
                # the file is damaged.  Leave the old signature in place so
                # the next refresh tries again.
                return False
            old_by_key = {_peer_key(peer): peer for peer in self.peers}
            old_retry = dict(self._retry_after)
            for peer in loaded:
                previous = old_by_key.get(_peer_key(peer))
                if previous is None:
                    continue
                peer.last_seen = previous.last_seen
                peer.latency_ms = previous.latency_ms
                peer.last_error = previous.last_error
                if previous.models and not peer.models:
                    peer.models = previous.models
            kept_retry: Dict[str, float] = {}
            for peer in loaded:
                key = _peer_key(peer)
                if key in old_by_key and peer.url in old_retry:
                    kept_retry[peer.url] = old_retry[peer.url]
            self.peers = loaded
            self._retry_after = kept_retry
            self._signature = signature
            self._registry_seen = True
            return True

    def save(self) -> None:
        with self._lock:
            text = json.dumps(
                {"peers": [peer.as_dict() for peer in self.peers]}, indent=2
            )
            try:
                from .private import write_private_text

                # Peer entries contain bearer tokens.  Use the no-follow private
                # writer so a workspace symlink cannot redirect them elsewhere.
                write_private_text(self.path, text)
                raw = self.path.read_bytes()
                stat = self.path.stat()
                self._signature = (
                    int(stat.st_mtime_ns),
                    int(stat.st_size),
                    hashlib.sha256(raw).hexdigest(),
                )
                self._registry_seen = True
            except OSError:
                pass

    def unique_name(self, base: str) -> str:
        """Keep two different machines with the same hostname from colliding."""
        base = (base or "peer").strip() or "peer"
        with self._lock:
            names = {peer.name for peer in self.peers}
        if base not in names:
            return base
        index = 2
        while f"{base}-{index}" in names:
            index += 1
        return f"{base}-{index}"

    def register(self, peer: Peer) -> Peer:
        """Add or replace a peer by name or URL, then save the registry."""
        with self._lock:
            self.peers = [
                existing
                for existing in self.peers
                if existing.name != peer.name and existing.url != peer.url
            ]
            self.peers.append(peer)
            self._retry_after.pop(peer.url, None)
            self.save()
        return peer

    def add(self, name: str, url: str, token: str = "", mac: str = "") -> Peer:
        return self.register(Peer(name=name, url=url, token=token, mac=mac))

    def set_mac(self, name: str, mac: str) -> Peer:
        """Save the Wake-on-LAN MAC address for one registered peer."""
        self.refresh()
        wanted = str(name or "").strip()
        if not wanted:
            raise FleetError("a peer name is required to save a MAC address")
        try:
            normalized = wake_on_lan.normalize_mac(mac)
        except wake_on_lan.WakeError as exc:
            raise FleetError(f"invalid MAC address: {exc}") from None
        with self._lock:
            matches = [peer for peer in self.peers if peer.name == wanted]
            if not matches:
                folded = wanted.casefold()
                matches = [
                    peer for peer in self.peers if peer.name.casefold() == folded
                ]
            if not matches:
                raise FleetError(f"no peer named {wanted!r} is registered")
            if len(matches) > 1:
                raise FleetError(
                    f"more than one peer matches {wanted!r}; use the exact saved name"
                )
            matches[0].mac = normalized
            self.save()
            return matches[0]

    def wake_peer(
        self,
        name: str,
        broadcast: str = "255.255.255.255",
        port: int = 9,
        timeout: float = 1.0,
        repeats: int = 3,
        interval: float = 0.05,
        bind_address: str = "",
        sock_factory: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Send a private-LAN Wake-on-LAN magic packet to a saved peer."""
        self.refresh()
        wanted = str(name or "").strip()
        if not wanted:
            raise FleetError("a peer name is required to wake a peer")
        with self._lock:
            matches = [peer for peer in self.peers if peer.name == wanted]
            if not matches:
                folded = wanted.casefold()
                matches = [
                    peer for peer in self.peers if peer.name.casefold() == folded
                ]
            if not matches:
                raise FleetError(f"no peer named {wanted!r} is registered")
            if len(matches) > 1:
                raise FleetError(
                    f"more than one peer matches {wanted!r}; use the exact saved name"
                )
            peer = matches[0]
            mac = peer.mac
            peer_name = peer.name
        if not mac:
            raise FleetError(
                f"no MAC saved for {peer_name}; run `offgrid fleet set-mac {peer_name} "
                "AA:BB:CC:DD:EE:FF` first"
            )
        try:
            report = wake_on_lan.wake(
                mac,
                broadcast=broadcast,
                port=port,
                bind_address=bind_address,
                timeout=timeout,
                sock_factory=sock_factory,
                repeats=repeats,
                interval=interval,
            )
        except wake_on_lan.WakeError as exc:
            raise FleetError(str(exc)) from None
        result = {"name": peer_name}
        result.update(report)
        return result

    def remove(self, name: str) -> bool:
        with self._lock:
            before = len(self.peers)
            removed = [peer for peer in self.peers if peer.name == name]
            self.peers = [peer for peer in self.peers if peer.name != name]
            for peer in removed:
                self._retry_after.pop(peer.url, None)
            if len(self.peers) != before:
                self.save()
                return True
            return False

    # -- liveness --------------------------------------------------------
    def _cool_down(self, peer: Peer) -> None:
        with self._lock:
            self._retry_after[peer.url] = time.time() + PEER_COOLDOWN_SECONDS

    @staticmethod
    def _auto_rediscover(peer: Peer, rediscover: Optional[bool]) -> bool:
        """Whether a failed ping should look for this peer at a new address.

        Automatic discovery is limited to peers that answered before (so a
        never-seen dead address does not add a UDP wait to every request) and
        can be switched off with OFFGRID_FLEET_REDISCOVER=0.  Passing
        rediscover=True asks for the search even on a first failure.
        """
        if rediscover is not None:
            return bool(rediscover)
        setting = os.environ.get("OFFGRID_FLEET_REDISCOVER", "1").strip().lower()
        if setting in ("0", "false", "no", "off"):
            return False
        return peer.last_seen > 0

    def ping(
        self,
        peer: Peer,
        timeout: float = 5.0,
        cooldown: bool = False,
        rediscover: Optional[bool] = None,
        discover_timeout: float = DISCOVERY_TIMEOUT,
    ) -> bool:
        if cooldown:
            with self._lock:
                retry_at = self._retry_after.get(peer.url, 0.0)
            if time.time() < retry_at:
                return False
        started = time.time()
        tried_move = False
        current = peer
        while True:
            try:
                info = _get(
                    f"{current.url}/fleet/info", token=current.token, timeout=timeout
                )
                break
            except FleetError as exc:
                if not tried_move and self._auto_rediscover(current, rediscover):
                    tried_move = True
                    old_url = current.url
                    moved = self.find_moved(current.name, timeout=discover_timeout)
                    if moved is not None and moved.url != old_url:
                        current = moved
                        started = time.time()
                        continue
                current.last_error = str(exc)
                current.last_seen = 0.0
                if cooldown:
                    self._cool_down(current)
                return False
        with self._lock:
            self._retry_after.pop(current.url, None)
        current.last_error = ""
        current.last_seen = time.time()
        current.latency_ms = round((current.last_seen - started) * 1000, 1)
        current.tier = str(info.get("tier") or current.tier or "")
        current.ram_gb = float(info.get("ram_gb") or current.ram_gb or 0.0)
        current.vram_gb = float(info.get("vram_gb") or current.vram_gb or 0.0)
        current.accelerators = tuple(
            info.get("accelerators") or current.accelerators
        )
        if "models" in info:
            current.models = tuple(info.get("models") or ())
        return True

    def ping_all(self, timeout: int = 3) -> List[Peer]:
        with self._lock:
            peers = list(self.peers)
        for peer in peers:
            self.ping(peer, timeout=timeout)
        self.save()
        return peers

    def available(
        self,
        limit: int = 3,
        timeout: int = 3,
        cooldown: bool = False,
        rediscover: Optional[bool] = None,
        discover_timeout: float = DISCOVERY_TIMEOUT,
    ) -> List[Peer]:
        """Peers that answer right now, best first. Pings each at most once."""
        with self._lock:
            peers = list(self.peers)
        answering = [
            peer
            for peer in peers
            if self.ping(
                peer,
                timeout=timeout,
                cooldown=cooldown,
                rediscover=rediscover,
                discover_timeout=discover_timeout,
            )
        ]
        answering.sort(key=lambda peer: peer.score, reverse=True)
        if answering:
            self.save()
        return answering[:limit]

    def best(self, cooldown: bool = False) -> Optional[Peer]:
        candidates = self.available(limit=1, cooldown=cooldown)
        return candidates[0] if candidates else None

    def any_awake(self, timeout: float = 1.0) -> Optional[Peer]:
        """The first peer that answers right now, or None.

        This is the cheap question a phone asks before it loads its own
        model: a recently seen peer is tried first, and the search stops at
        the first answer.  A failed peer is left alone; it is not marked for
        cooldown, because this check runs again while the hub keeps working.
        """
        with self._lock:
            peers = list(self.peers)
        ordered = sorted(peers, key=lambda peer: peer.last_seen, reverse=True)
        for peer in ordered:
            if self.ping(peer, timeout=timeout) and peer.models:
                return peer
        return None

    def mark_failed(self, peer: Peer, error: str = "") -> None:
        """Skip a peer for a short while after its model call fails.

        A peer can answer `/fleet/info` and still fail a chat, for example
        when its model server stopped. Without this, every message would
        wait for the same broken peer.
        """
        if error:
            peer.last_error = error
        self._cool_down(peer)
        self.save()

    # -- remote commands -------------------------------------------------
    def execute(
        self, peer: Peer, command: str, cwd: str = ".", timeout: int = 120
    ) -> Dict[str, Any]:
        """Run one command on a peer that was started with `--allow-exec`."""
        if not (command or "").strip():
            raise FleetError("empty command")
        try:
            seconds = max(1, min(int(timeout or 120), MAX_TIMEOUT))
        except (TypeError, ValueError):
            raise FleetError("timeout must be an integer") from None
        result = _post(
            f"{peer.url}/fleet/v1/exec",
            {"command": command, "cwd": cwd or ".", "timeout": seconds},
            token=peer.token,
            timeout=seconds + 5,
        )
        if not isinstance(result, dict):
            raise FleetError("peer returned an invalid command result")
        return result

    def execute_all(
        self, command: str, cwd: str = ".", timeout: int = 120
    ) -> List[Dict[str, Any]]:
        """Run one command on every peer that answers right now."""
        results: List[Dict[str, Any]] = []
        for peer in self.available(limit=max(1, len(self.peers))):
            try:
                result = self.execute(peer, command, cwd=cwd, timeout=timeout)
            except FleetError as exc:
                results.append({"peer": peer.name, "ok": False, "error": str(exc)})
                continue
            result["peer"] = peer.name
            result["ok"] = True
            results.append(result)
        return results

    # -- discovery -------------------------------------------------------
    def _match_discovery_entry(
        self, name: str, replies: Sequence[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        """Pick the discovery reply for one known peer, or None if ambiguous."""
        known = str(name or "").strip().casefold()
        exact = [
            entry
            for entry in replies
            if isinstance(entry, dict)
            and str(entry.get("name") or "").strip().casefold() == known
        ]
        if len(exact) == 1:
            return exact[0]
        if len(exact) > 1:
            return None
        loose = []
        for entry in replies:
            if not isinstance(entry, dict):
                continue
            found = str(entry.get("name") or "").strip().casefold()
            if not found or found == known:
                continue
            if _names_match(known, found):
                loose.append(entry)
        if len(loose) == 1:
            return loose[0]
        return None

    def find_moved(
        self, name: str, timeout: float = DISCOVERY_TIMEOUT
    ) -> Optional[Peer]:
        """Find a known peer by name after its LAN address changed.

        Discovery is a short UDP broadcast on the local network.  A reply is
        accepted only when it matches one known peer name (including a
        collision suffix such as ``desk-2``) and has a private LAN address.
        The known peer's token is kept; discovery replies never carry a token.
        """
        target_name = str(name or "").strip()
        if not target_name:
            return None
        with self._lock:
            known_peers = list(self.peers)
        target = next(
            (peer for peer in known_peers if peer.name == target_name), None
        )
        if target is None:
            folded = target_name.casefold()
            target = next(
                (
                    peer
                    for peer in known_peers
                    if peer.name.strip().casefold() == folded
                ),
                None,
            )
        if target is None:
            return None
        try:
            seconds = max(0.05, min(float(timeout), 5.0))
        except (TypeError, ValueError):
            seconds = DISCOVERY_TIMEOUT
        try:
            replies = self.discover(timeout=seconds)
        except OSError:
            return None
        entry = self._match_discovery_entry(target.name, replies)
        if entry is None:
            return None
        try:
            moved = peer_from_discovery(
                entry, token=target.token, fallback_port=self.config.fleet_port
            )
        except FleetError:
            return None
        with self._lock:
            current = next(
                (peer for peer in self.peers if peer.name == target.name), None
            )
            if current is None:
                return None
            previous_url = current.url
            changed = False
            if moved.url and moved.url != previous_url:
                self._retry_after.pop(previous_url, None)
                self._retry_after.pop(moved.url, None)
                current.url = moved.url
                current.last_error = ""
                # Keep the previous last_seen until the ping proves the new
                # address works; ping updates or clears it immediately after.
                changed = True
            for attr in ("tier", "ram_gb", "vram_gb", "accelerators", "models"):
                value = getattr(moved, attr)
                if value and getattr(current, attr) != value:
                    setattr(current, attr, value)
                    changed = True
            if changed:
                self.save()
            return current

    def discover(self, hosts: Sequence[str] = ("255.255.255.255",), timeout: float = 1.5) -> List[Dict[str, Any]]:
        """Broadcast for machines running `offgrid fleet serve` on this LAN."""
        replies: List[Dict[str, Any]] = []
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.settimeout(0.2)
        except OSError:
            return replies
        port = self.config.fleet_port + 1
        try:
            for host in hosts:
                try:
                    sock.sendto(BEACON, (host, port))
                except OSError:
                    continue
            deadline = time.time() + timeout
            while time.time() < deadline:
                try:
                    payload, address = sock.recvfrom(4096)
                except (socket.timeout, OSError):
                    continue
                try:
                    data = json.loads(payload.decode("utf-8", errors="replace"))
                except ValueError:
                    continue
                if isinstance(data, dict) and data.get("offgrid") == 1:
                    data.setdefault("host", address[0])
                    replies.append(data)
        finally:
            sock.close()
        return replies

    # -- stats -----------------------------------------------------------
    def describe(self) -> List[str]:
        if not self.peers:
            return [
                "no peers configured (run `offgrid fleet scan`, or add one with "
                "`offgrid fleet add NAME URL --token ...`)"
            ]
        with self._lock:
            peers = list(self.peers)
        lines = []
        for peer in sorted(peers, key=lambda item: item.score, reverse=True):
            state = "ok" if peer.healthy else (peer.last_error or "not checked")
            extra = f"{peer.tier or '?'} tier"
            if peer.vram_gb:
                extra += f", {peer.vram_gb:g} GB VRAM"
            lines.append(f"{peer.name:<12} {peer.url:<28} {extra:<22} {state}")
        return lines


def lan_address() -> str:
    """Best-effort LAN address, used only to print a copyable URL."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(("10.255.255.255", 1))
            return sock.getsockname()[0]
        finally:
            sock.close()
    except OSError:
        return ""


def token_path(config: Config) -> Path:
    return Path(config.workspace) / ".offgrid" / "fleet-token"


def load_or_create_token(config: Config) -> str:
    """The shared LAN token, generated once per workspace and kept private."""
    import secrets

    if config.fleet_token:
        return config.fleet_token
    path = token_path(config)
    try:
        existing = path.read_text(encoding="utf-8").strip()
        if existing:
            return existing
    except OSError:
        pass
    token = secrets.token_urlsafe(24)
    try:
        from .private import write_private_text

        # O_NOFOLLOW inside write_private_text prevents a workspace symlink
        # from redirecting the shared LAN token into another file.
        write_private_text(path, token + "\n")
    except OSError:
        pass
    return token


# --------------------------------------------------------------------------
# requesting side
# --------------------------------------------------------------------------
class FleetProvider:
    """A LocalProvider that can hand a model call to a peer machine.

    Same interface as `LocalProvider`, so nothing else in the codebase needs to
    know whether a call ran here or three metres away.
    """

    def __init__(self, local: LocalProvider, fleet: Fleet, config: Config) -> None:
        self.local = local
        self.fleet = fleet
        self.config = config
        self.model = local.model
        self.native_tools = local.native_tools
        self.routes: Dict[str, int] = {}
        self.failures = 0
        self.last_route = ""
        self.last_peer_failure = ""
        self.wake_attempts = 0
        self.last_wake = ""
        self.last_wake_error = ""
        self._woken_at: Dict[str, float] = {}

    @property
    def endpoint(self) -> str:
        return self.local.endpoint

    @property
    def remote_calls(self) -> int:
        return sum(count for name, count in self.routes.items() if name != "local")

    def _refresh_fleet(self) -> None:
        """Pick up peer registry changes made by another command or process."""
        refresh = getattr(self.fleet, "refresh", None)
        if callable(refresh):
            try:
                refresh()
            except Exception:
                # A registry read must never stop a chat from using the
                # current peer list.
                pass

    def models(self) -> List[str]:
        return self.local.models()

    def health(self) -> Tuple[bool, str]:
        self._refresh_fleet()
        local_ok, local_message = self.local.health()
        if local_ok:
            return True, local_message
        # A Wi-Fi or busy peer can take more than a second to answer /fleet/info.
        peer = self.fleet.any_awake(timeout=3.0)
        if peer is not None:
            return True, f"peer {peer.name} answers; this machine's model is not loaded"
        return False, local_message

    def _count(self, where: str) -> None:
        self.routes[where] = self.routes.get(where, 0) + 1

    def _peer_failed(self, peer: Peer, error: str) -> None:
        self.failures += 1
        self.fleet.mark_failed(peer, error)
        if not self.last_peer_failure:
            self.last_peer_failure = peer.name

    @staticmethod
    def _auto_wake_settings() -> Tuple[bool, float, float]:
        """Return (enabled, cooldown seconds, wait seconds) for automatic wake."""
        enabled = _env_bool("OFFGRID_FLEET_AUTO_WAKE", True)
        cooldown = _env_seconds(
            "OFFGRID_FLEET_WAKE_COOLDOWN_SECONDS",
            DEFAULT_WAKE_COOLDOWN_SECONDS,
            0.0,
            24 * 60 * 60.0,
        )
        wait = _env_seconds(
            "OFFGRID_FLEET_WAKE_WAIT_SECONDS",
            DEFAULT_WAKE_WAIT_SECONDS,
            0.0,
            60.0,
        )
        return enabled, cooldown, wait

    def _wake_sleeping_peers(self) -> Tuple[bool, float]:
        """Wake peers with a saved MAC, at most once per cooldown interval.

        Returns ``(woken, wait_seconds)``.  A failed wake is remembered for
        the same cooldown so an offline PC cannot slow every chat request.
        """
        enabled, cooldown, wait = self._auto_wake_settings()
        if not enabled:
            return False, wait
        try:
            peers = list(self.fleet.peers)
        except Exception:
            return False, wait
        now = time.time()
        woken = False
        for peer in peers:
            mac = str(getattr(peer, "mac", "") or "").strip()
            if not mac:
                continue
            key = str(getattr(peer, "name", "") or "").casefold()
            last = self._woken_at.get(key)
            if last is not None and now - last < cooldown:
                continue
            self._woken_at[key] = now
            self.wake_attempts += 1
            try:
                result = self.fleet.wake_peer(peer.name)
            except Exception as exc:  # noqa: BLE001 - chat falls back locally
                self.last_wake_error = f"{peer.name}: {str(exc)[:200]}"
                continue
            if isinstance(result, dict) and result.get("ok"):
                woken = True
                self.last_wake = peer.name
                self.last_wake_error = ""
            else:
                detail = ""
                if isinstance(result, dict):
                    detail = str(result.get("error") or "")[:200]
                self.last_wake_error = f"{peer.name}: {detail or 'wake packet was not sent'}"
        return woken, wait

    def _wait_for_woken_peer(self, wait_seconds: float) -> List[Peer]:
        """Check again for a peer after a wake packet, bounded by wait_seconds.

        The wait bypasses the short failed-ping cooldown so a peer that just
        booted can answer.  It still pings only registered LAN peers through
        the normal ``Fleet.available`` path.
        """
        wait = max(0.0, float(wait_seconds))
        try:
            fleet_timeout = min(1.0, max(0.2, float(self.config.fleet_timeout)))
        except (TypeError, ValueError, AttributeError):
            fleet_timeout = 1.0
        deadline = time.monotonic() + wait
        first = True
        while True:
            remaining = deadline - time.monotonic()
            if wait > 0 and remaining <= 0 and not first:
                break
            if wait <= 0:
                timeout = fleet_timeout
            else:
                timeout = min(fleet_timeout, max(0.2, remaining))
            candidates = self.fleet.available(
                limit=2, timeout=timeout, cooldown=False
            )
            if candidates:
                return list(candidates)
            first = False
            remaining = deadline - time.monotonic()
            if wait <= 0 or remaining <= 0:
                break
            time.sleep(min(0.5, remaining))
        return []

    def _chat_payload(
        self,
        messages: Sequence[Message],
        tools: Optional[List[Dict[str, Any]]],
        temperature: Optional[float],
        max_tokens: Optional[int],
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "messages": [message.to_api() for message in messages],
            "temperature": self.config.temperature if temperature is None else temperature,
            "max_tokens": max_tokens or self.config.max_tokens,
            "stream": False,
        }
        if tools and self.native_tools is not False:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        return payload

    def _chat_peer(
        self,
        peer: Peer,
        payload: Dict[str, Any],
        *,
        tool_names: Sequence[str] = (),
    ) -> Completion:
        """Send one payload to one peer; raise FleetError when it cannot answer."""

        started = time.time()
        try:
            envelope = _post(
                f"{peer.url}/fleet/v1/chat/completions",
                payload,
                token=peer.token,
                timeout=self.config.fleet_timeout,
            )
        except FleetError as exc:
            self._peer_failed(peer, str(exc) or "peer did not answer")
            raise
        if not isinstance(envelope, dict):
            self._peer_failed(peer, "peer returned an invalid answer")
            raise FleetError(f"{peer.name} returned an invalid answer")
        if not isinstance(envelope.get("choices"), list) or not envelope.get("choices"):
            self._peer_failed(peer, "peer returned no choices")
            raise FleetError(f"{peer.name} returned no choices")
        try:
            completion = self.local._parse(  # reuse the same parsing, so behaviour matches
                envelope,
                text_protocol=self.native_tools is False,
                tool_names=tool_names,
                started=started,
            )
        except Exception as exc:  # noqa: BLE001 - a bad answer is a peer failure
            self._peer_failed(peer, f"unusable answer: {exc}")
            raise FleetError(f"{peer.name} returned an unusable answer") from exc
        # Count and route only after a usable answer, so a broken reply is not
        # recorded as successful peer work.
        peer.last_error = ""
        peer.last_seen = time.time()
        self._count(peer.name)
        self.last_route = peer.name
        return completion

    def chat_on_peer(
        self,
        peer: Peer,
        messages: Sequence[Message],
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_names: Sequence[str] = (),
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> Completion:
        """Send one chat call to this exact peer; no fallback is tried here.

        The tier router uses this to hand a question to one chosen layer and
        then decides the hand-down itself when the call raises FleetError.
        """

        payload = self._chat_payload(messages, tools, temperature, max_tokens)
        return self._chat_peer(peer, payload, tool_names=tool_names)

    def chat(
        self,
        messages: Sequence[Message],
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_names: Sequence[str] = (),
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> Completion:
        payload = self._chat_payload(messages, tools, temperature, max_tokens)

        self._refresh_fleet()
        self.last_peer_failure = ""
        candidates = self.fleet.available(
            limit=2, timeout=self.config.fleet_timeout, cooldown=True
        )
        if not candidates:
            woken, wait = self._wake_sleeping_peers()
            if woken:
                candidates = self._wait_for_woken_peer(wait)
        if not candidates and self.fleet.peers:
            # Every peer is asleep or cooling down. Name one, so the reply can
            # say why the phone answered.
            self.last_peer_failure = self.fleet.peers[0].name
        for peer in candidates:
            try:
                return self._chat_peer(peer, payload, tool_names=tool_names)
            except FleetError:
                continue

        self._count("local")
        self.last_route = "local"
        return self.local.chat(
            messages,
            tools=tools,
            tool_names=tool_names,
            temperature=temperature,
            max_tokens=max_tokens,
        )

    def summary(self) -> str:
        if not self.routes:
            return ""
        self._refresh_fleet()
        parts = [f"{count} on {name}" for name, count in sorted(self.routes.items())]
        text = "compute: " + ", ".join(parts)
        if self.failures:
            text += f" ({self.failures} peer attempt(s) failed, fell back to this machine)"
        elif not self.remote_calls and self.fleet.peers:
            text += " (no peer answered, everything ran on this machine)"
        return text


# --------------------------------------------------------------------------
# donating side
# --------------------------------------------------------------------------
class _FleetHTTPServer(OffGridHTTPServer):
    daemon_threads = True

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._handler_threads: List[threading.Thread] = []
        self._handler_threads_lock = threading.Lock()

    def process_request(self, request: Any, client_address: Any) -> None:
        thread = threading.Thread(
            target=self.process_request_thread,
            args=(request, client_address),
            daemon=True,
        )
        with self._handler_threads_lock:
            self._handler_threads = [
                item for item in self._handler_threads if item.is_alive()
            ]
            self._handler_threads.append(thread)
        thread.start()

    def server_close(self) -> None:
        HTTPServer.server_close(self)
        with self._handler_threads_lock:
            threads = list(self._handler_threads)
        deadline = time.monotonic() + 2.0
        for thread in threads:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            thread.join(remaining)


class FleetServer:
    """Expose this machine's model server to peers on the LAN, behind a token.

    Command execution is a separate opt-in: `allow_exec=True` (CLI:
    `offgrid fleet serve --allow-exec`) adds `/fleet/v1/exec`. It is still
    token-authenticated and LAN-only, and destructive commands are refused.
    """

    def __init__(
        self,
        config: Config,
        provider: LocalProvider,
        token: str,
        port: Optional[int] = None,
        name: Optional[str] = None,
        capability: Optional[Capability] = None,
        allow_exec: bool = False,
    ) -> None:
        self.config = config
        self.provider = provider
        self.token = token
        self.port = int(port if port is not None else config.fleet_port)
        self.name = name or socket.gethostname()
        self.capability = capability or probe(config.workspace or ".")
        self.allow_exec = bool(allow_exec)
        self._httpd: Optional[_FleetHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._beacon: Optional[threading.Thread] = None
        self._beacon_stop = threading.Event()
        self._lock = threading.Lock()
        self._load = 0
        self.served = 0
        self.executed = 0

    # -- info ------------------------------------------------------------
    def info(self) -> Dict[str, Any]:
        caps = self.capability
        try:
            models = self.provider.models()
        except ProviderError:
            models = []
        return {
            "offgrid": 1,
            "name": self.name,
            "port": self.port,
            "model": self.provider.model,
            "models": models,
            "tier": caps.tier,
            "ram_gb": caps.ram_gb,
            "vram_gb": caps.vram_gb,
            "accelerators": list(caps.accelerators),
            "load": self._load,
            "served": self.served,
            "exec": self.allow_exec,
            "executed": self.executed,
        }

    # -- request handling -------------------------------------------------
    def _authorised(self, header: Optional[str]) -> bool:
        if not self.token:
            return False
        expected = f"Bearer {self.token}"
        return hmac.compare_digest((header or "").strip(), expected)

    def handle_chat(self, body: Dict[str, Any]) -> Dict[str, Any]:
        """Forward one chat completion to the local model server."""
        payload: Dict[str, Any] = {
            key: body[key]
            for key in ("messages", "temperature", "max_tokens", "top_p", "stop")
            if key in body
        }
        payload["stream"] = False
        if self.provider.model:
            payload["model"] = self.provider.model
        if body.get("tools") and self.provider.native_tools is not False:
            payload["tools"] = body["tools"]
            payload["tool_choice"] = body.get("tool_choice", "auto")

        url = f"{self.config.resolved_endpoint()}/chat/completions"
        if is_lan_url(url):
            target = resolve_lan_url(url)
            if target is None:
                raise FleetError(
                    "local server URL does not resolve to a private local network address"
                )
            opener = pinned_http_opener(target)
        else:
            opener = local_http_opener()
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        request = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with self._lock:
            self._load += 1
        try:
            with opener.open(
                request, timeout=self.config.request_timeout
            ) as response:
                raw = response.read(MAX_BODY + 1)
            if len(raw) > MAX_BODY:
                raise FleetError("local server response was too large")
            data = json.loads(raw.decode("utf-8", errors="replace"))
        except FleetError:
            raise
        except ProviderError as exc:
            raise FleetError(str(exc)) from None
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:300]
            except Exception:
                pass
            raise FleetError(f"local server said HTTP {exc.code}{': ' + detail if detail else ''}") from None
        except (urllib.error.URLError, socket.timeout, TimeoutError) as exc:
            raise FleetError(f"local server unreachable ({getattr(exc, 'reason', exc)})") from None
        except ValueError:
            raise FleetError("local server returned invalid JSON") from None
        finally:
            with self._lock:
                self._load -= 1
        self.served += 1
        return data

    def handle_exec(self, body: Dict[str, Any]) -> Dict[str, Any]:
        """Run one command for an authenticated peer, if exec was enabled."""
        if not self.allow_exec:
            raise FleetError("remote command execution is disabled on this peer")
        command = str(body.get("command") or "").strip()
        if not command:
            raise FleetError("command is required")
        if len(command) > 8000:
            raise FleetError("command is too long")
        refusal = _matches(FORBIDDEN, command)
        if refusal:
            raise FleetError(f"refused: {refusal[1]} is never allowed")
        refusal = _matches(DESTRUCTIVE, command)
        if refusal:
            raise FleetError(
                f"refused: {refusal[1]} needs human approval and is not allowed on a fleet peer"
            )
        if self.config.network != "allow" and not any(
            flag in command for flag in OFFLINE_SAFE
        ):
            refusal = _matches(NETWORK, command)
            if refusal:
                raise FleetError(
                    f"refused: {refusal[1]} needs the network, and this peer is offline"
                )

        cwd = str(body.get("cwd") or ".").strip() or "."
        if len(cwd) > 1000:
            raise FleetError("cwd is too long")
        root = Path(self.config.workspace or ".").expanduser().resolve()
        try:
            cwd_path = (root / cwd).resolve()
            cwd_path.relative_to(root)
        except (OSError, ValueError):
            raise FleetError("cwd must stay inside this peer's workspace") from None
        if not cwd_path.is_dir():
            raise FleetError(f"cwd is not a directory: {cwd}")

        try:
            seconds = max(1, min(int(body.get("timeout") or 120), MAX_TIMEOUT))
        except (TypeError, ValueError):
            raise FleetError("timeout must be an integer") from None
        env = dict(os.environ)
        env.update(
            {
                "OFFGRID": "1",
                "CI": "1",
                "PYTHONUNBUFFERED": "1",
                "PAGER": "cat",
                "GIT_PAGER": "cat",
                "GIT_TERMINAL_PROMPT": "0",
                "TERM": "dumb",
            }
        )
        try:
            proc = subprocess.run(
                command,
                shell=True,
                cwd=str(cwd_path),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=seconds,
                stdin=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired:
            raise FleetError(f"command timed out after {seconds}s") from None
        except OSError as exc:
            raise FleetError(f"could not run command: {exc}") from None

        output = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
        output = output.strip() or "(no output)"
        truncated = len(output) > MAX_OUTPUT
        if truncated:
            output = (
                output[: MAX_OUTPUT // 2]
                + f"\n... [{len(output) - MAX_OUTPUT} chars trimmed] ...\n"
                + output[-MAX_OUTPUT // 2 :]
            )
        self.executed += 1
        return {
            "peer": self.name,
            "cwd": "." if cwd_path == root else str(cwd_path.relative_to(root)),
            "exit_code": proc.returncode,
            "output": output,
            "truncated": truncated,
        }

    # -- lifecycle --------------------------------------------------------
    def start(self, host: str = "0.0.0.0") -> int:
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            timeout = 20

            def log_message(self, *args: Any) -> None:  # keep the terminal clean
                pass

            def _send(self, code: int, payload: Dict[str, Any]) -> None:
                blob = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(blob)))
                self.end_headers()
                self.wfile.write(blob)

            def do_GET(self) -> None:
                if self.path.rstrip("/") == "/fleet/info":
                    self._send(200, server.info())
                else:
                    self._send(404, {"error": "not found"})

            def do_POST(self) -> None:
                path = self.path.rstrip("/")
                if path not in ("/fleet/v1/chat/completions", "/fleet/v1/exec"):
                    # An unread body must not become the next keep-alive request.
                    self.close_connection = True
                    self._send(404, {"error": "not found"})
                    return
                if not server._authorised(self.headers.get("Authorization")):
                    self.close_connection = True
                    self._send(401, {"error": "a fleet token is required"})
                    return
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    self.close_connection = True
                    self._send(400, {"error": "bad body length"})
                    return
                if length <= 0 or length > MAX_BODY:
                    self.close_connection = True
                    self._send(400, {"error": "bad body length"})
                    return
                try:
                    body = json.loads(self.rfile.read(length).decode("utf-8", errors="replace"))
                except ValueError:
                    self._send(400, {"error": "invalid json"})
                    return
                if not isinstance(body, dict):
                    self._send(400, {"error": "invalid json"})
                    return
                if path == "/fleet/v1/exec":
                    if not server.allow_exec:
                        self._send(
                            403,
                            {"error": "remote command execution is disabled on this peer"},
                        )
                        return
                    try:
                        self._send(200, server.handle_exec(body))
                    except FleetError as exc:
                        self._send(502, {"error": str(exc)})
                    return
                if not isinstance(body.get("messages"), list):
                    self._send(400, {"error": "messages is required"})
                    return
                try:
                    self._send(200, server.handle_chat(body))
                except FleetError as exc:
                    self._send(502, {"error": str(exc)})

        from . import immune

        immune.protect(Handler)
        self._httpd = _FleetHTTPServer((host, self.port), Handler)
        self._httpd.daemon_threads = True
        immune.attach(self._httpd, Path(self.config.workspace or "."), "fleet")
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        self._start_beacon()
        return self.port

    def _start_beacon(self) -> None:
        """Answer broadcast probes so a new device can find this one."""
        port = self.config.fleet_port + 1
        stop = self._beacon_stop

        def listen() -> None:
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("", port))
                sock.settimeout(0.5)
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
                    try:
                        sock.sendto(json.dumps(self.info()).encode("utf-8"), address)
                    except OSError:
                        continue
            finally:
                sock.close()

        self._beacon = threading.Thread(target=listen, daemon=True)
        self._beacon.start()

    def stop(self) -> None:
        self._beacon_stop.set()
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()
        if self._thread:
            self._thread.join(timeout=2)
        if self._beacon:
            self._beacon.join(timeout=2)
