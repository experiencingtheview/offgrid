"""The quick "is any peer awake?" check for the Termux hub watcher.

The full ``offgrid fleet ping --awake`` command imports the CLI and the whole
agent stack.  The hub watcher asks this question every interval, so that
startup cost dominates its reaction time.  This module reads the same registry
and asks the same question with only the standard library and the config
loader.

It answers 0 when a registered peer returns an info document with a model, and
1 otherwise.  The registry and peer rules stay the same as ``Fleet``; only the
process startup is smaller.
"""

from __future__ import annotations

import json
import os
import re
import socket
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import load_config
from .lan_http import pinned_http_opener, resolve_lan_url

MAX_BODY = 8 * 1024 * 1024
BEACON = b"OFFGRID?/1"
DISCOVERY_TIMEOUT = 0.8
def _last_seen(peer: Dict[str, Any]) -> float:
    try:
        return float(peer.get("last_seen") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _base_name(name: str) -> str:
    return re.sub(r"-\d+$", "", str(name or "").strip().casefold())


def _names_match(known: str, discovered: str) -> bool:
    known_text = str(known or "").strip().casefold()
    found_text = str(discovered or "").strip().casefold()
    if not known_text or not found_text:
        return False
    if known_text == found_text:
        return True
    known_base = _base_name(known_text)
    found_base = _base_name(found_text)
    if known_base != found_base:
        return False
    return known_text == known_base or found_text == found_base


def _match_entry(
    name: str, replies: List[Dict[str, Any]]
) -> Optional[Dict[str, Any]]:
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
        if found and found != known and _names_match(known, found):
            loose.append(entry)
    return loose[0] if len(loose) == 1 else None


def _discover_replies(port: int, timeout: float) -> List[Dict[str, Any]]:
    """Broadcast once and collect OffGrid LAN peer replies."""
    replies: List[Dict[str, Any]] = []
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.settimeout(0.2)
        except OSError:
            return replies
        try:
            sock.sendto(BEACON, ("255.255.255.255", port))
        except OSError:
            return replies
        deadline = time.time() + max(0.05, timeout)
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


def _find_moved(
    peer: Dict[str, Any], config: Any, timeout: float
) -> Optional[Dict[str, Any]]:
    """Look up one previously seen peer by name at a new LAN address."""
    name = str(peer.get("name") or "").strip()
    if not name:
        return None
    replies = _discover_replies(config.fleet_port + 1, timeout)
    entry = _match_entry(name, replies)
    if entry is None:
        return None
    host = str(entry.get("host") or "").strip()
    if not host:
        return None
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    try:
        port = int(entry.get("port") or config.fleet_port)
    except (TypeError, ValueError):
        return None
    url = f"http://{host}:{port}".rstrip("/")
    if resolve_lan_url(url) is None:
        return None
    updated = dict(peer)
    updated["url"] = url
    for field in ("tier", "ram_gb", "vram_gb", "accelerators", "models"):
        if entry.get(field):
            updated[field] = entry[field]
    return updated


def _save_moved(registry: Path, previous_url: str, updated: Dict[str, Any]) -> None:
    """Persist a moved peer URL so the hub's Fleet reload picks it up."""
    try:
        data = json.loads(registry.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    entries = data.get("peers") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return
    changed = False
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            continue
        if entry.get("name") == updated.get("name") and entry.get("url") == previous_url:
            entries[index] = updated
            changed = True
            break
    if not changed:
        return
    try:
        from .private import write_private_text

        write_private_text(registry, json.dumps(data, indent=2))
    except OSError:
        pass


def _peer_awake(peer: Dict[str, Any], opener: Any, timeout: float) -> bool:
    url = str(peer.get("url") or "").rstrip("/")
    if not url:
        return False
    target = resolve_lan_url(url)
    if target is None:
        return False
    token = str(peer.get("token") or "")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    request = urllib.request.Request(f"{url}/fleet/info", headers=headers, method="GET")
    active = opener if opener is not None else pinned_http_opener(target)
    try:
        with active.open(request, timeout=timeout) as response:
            raw = response.read(MAX_BODY + 1)
        if len(raw) > MAX_BODY:
            return False
        info = json.loads(raw.decode("utf-8", errors="replace"))
    except Exception:
        return False
    if not isinstance(info, dict):
        return False
    models = info["models"] if "models" in info else peer.get("models")
    return bool(models)


def any_peer_awake(
    workspace: Path, timeout: float = 1.0, deadline: Optional[float] = None
) -> bool:
    """True if the first answering registered peer has a model.

    ``deadline`` caps the whole search, in seconds.  Without it each peer gets
    ``timeout``, which is the same rule as the full CLI.
    """

    try:
        config = load_config(workspace)
    except Exception:
        return False
    config.workspace = str(workspace)
    registry = Path(config.workspace) / config.fleet_file
    try:
        data = json.loads(registry.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    entries = data.get("peers") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return False
    peers = [entry for entry in entries if isinstance(entry, dict)]
    peers.sort(key=_last_seen, reverse=True)
    opener = None
    end = None
    if deadline is not None:
        end = time.monotonic() + max(0.1, float(deadline))
    rediscover_setting = os.environ.get("OFFGRID_FLEET_REDISCOVER", "1").strip().lower()
    rediscover = rediscover_setting not in ("0", "false", "no", "off")
    for peer in peers:
        wait = max(0.1, float(timeout))
        if end is not None:
            remaining = end - time.monotonic()
            if remaining <= 0:
                break
            wait = min(wait, max(0.1, remaining))
        if _peer_awake(peer, opener, wait):
            return True
        # A peer that answered before may have a new DHCP address.  Only
        # look for it after a failure, and keep the UDP search short.
        if not rediscover or _last_seen(peer) <= 0:
            continue
        discover_wait = DISCOVERY_TIMEOUT
        if end is not None:
            remaining = end - time.monotonic()
            if remaining <= 0:
                break
            discover_wait = min(discover_wait, max(0.05, remaining))
        moved = _find_moved(peer, config, discover_wait)
        if moved is None:
            continue
        _save_moved(registry, str(peer.get("url") or "").rstrip("/"), moved)
        retry_wait = max(0.1, float(timeout))
        if end is not None:
            remaining = end - time.monotonic()
            if remaining <= 0:
                break
            retry_wait = min(retry_wait, max(0.1, remaining))
        if _peer_awake(moved, opener, retry_wait):
            return True
    return False


def main(argv: Optional[list] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    deadline = None
    if "--deadline" in args:
        index = args.index("--deadline")
        try:
            deadline = float(args[index + 1])
        except (IndexError, ValueError):
            return 1
        del args[index:index + 2]
    workspace = Path(args[0]).expanduser() if args else Path.cwd()
    return 0 if any_peer_awake(workspace, deadline=deadline) else 1


if __name__ == "__main__":
    sys.exit(main())
