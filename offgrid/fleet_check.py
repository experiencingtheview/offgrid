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

import ipaddress
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional

from .config import load_config

MAX_BODY = 8 * 1024 * 1024
_METADATA_ADDRESSES = frozenset(
    {"169.254.169.254", "100.100.100.200", "fd00:ec2::254"}
)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a peer redirect to another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _opener() -> urllib.request.OpenerDirector:
    """An opener for peer requests: no environment proxy and no redirects."""

    return urllib.request.build_opener(_NoRedirect(), urllib.request.ProxyHandler({}))


def _is_lan_url(url: str) -> bool:
    """The same private-address rule as ``fleet.is_lan_url``.

    Keep the two in step.  This copy exists so the watcher check does not
    import the fleet module's model and tool dependencies.
    """

    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    host = parsed.hostname or ""
    if not host:
        return False
    if host.lower() in ("localhost", "::1"):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host.endswith(".local") or "." not in host
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        address = mapped
    if str(address) in _METADATA_ADDRESSES:
        return False
    return address.is_private or address.is_loopback or address.is_link_local


def _last_seen(peer: Dict[str, Any]) -> float:
    try:
        return float(peer.get("last_seen") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _peer_awake(peer: Dict[str, Any], opener: Any, timeout: float) -> bool:
    url = str(peer.get("url") or "").rstrip("/")
    if not url or not _is_lan_url(url):
        return False
    token = str(peer.get("token") or "")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    request = urllib.request.Request(f"{url}/fleet/info", headers=headers, method="GET")
    try:
        with opener.open(request, timeout=timeout) as response:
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
    opener = _opener()
    end = None
    if deadline is not None:
        end = time.monotonic() + max(0.1, float(deadline))
    for peer in peers:
        wait = max(0.1, float(timeout))
        if end is not None:
            remaining = end - time.monotonic()
            if remaining <= 0:
                break
            wait = min(wait, max(0.1, remaining))
        if _peer_awake(peer, opener, wait):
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
