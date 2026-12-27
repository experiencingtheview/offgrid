"""Multi-hub household sync on the local network with no cloud.

Two hubs pair by a short code that is shown on the serving hub's screen and
typed on the joining hub. Traffic uses TLS on the local network, and the
joining hub pins the serving hub's certificate fingerprint; the short code is
derived from that certificate fingerprint so a wrong peer is refused.

Only alerts and a small status snapshot are shared. Notes, chats, settings,
camera images, files, location, and keys never leave the hub. Pairing and
status work on the local network when the internet is down.
"""

from __future__ import annotations

import hashlib
import hmac
import http.client
import ipaddress
import json
import secrets
import ssl
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional
from urllib.parse import urlparse

from . import phone
from .http_servers import OffGridHTTPServer
from .private import ensure_private_dir, harden_file, write_private_text

SYNC_DIR = Path(".offgrid") / "hub-sync"
IDENTITY_FILE = "identity.json"
PEERS_FILE = "peers.json"
SCHEMA = "offgrid.hub-sync/1"
DEFAULT_PORT = 8792
MAX_BODY = 64 * 1024
MAX_REPLY = 512 * 1024

SHARED_FIELDS = [
    "Alert title, severity, plain detail, alert key, and simulator/real flag",
    "Battery percent and solar watts",
    "Fresh, grey, and black tank percentages",
    "Hub name, hub id, and the time of the snapshot",
]
NOT_SHARED = [
    "Notes, chats, guides, and learning progress",
    "Settings and secrets (keys, tokens, passwords, pairing tokens)",
    "Camera images, files, and backups",
    "Location, map packs, and anything outside this list",
]


class SyncError(ValueError):
    """A hub sync step could not be done, with a plain reason."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sync_dir(workspace: Any) -> Path:
    return Path(workspace).expanduser() / SYNC_DIR


def _read_private_json(path: Path, default: Any) -> Any:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, ValueError):
        return default
    return data if isinstance(data, dict) else default


def _write_private_json(path: Path, data: Mapping[str, Any]) -> None:
    try:
        ensure_private_dir(path.parent)
        write_private_text(path, json.dumps(data, indent=2, sort_keys=True) + "\n")
        harden_file(path)
    except OSError as exc:
        raise SyncError(f"could not save hub sync data: {exc}") from None


def identity(workspace: Any) -> Dict[str, Any]:
    path = _sync_dir(workspace) / IDENTITY_FILE
    data = _read_private_json(path, {})
    if data.get("hub_id") and data.get("schema") == SCHEMA:
        return data
    data = {
        "schema": SCHEMA,
        "hub_id": secrets.token_hex(8),
        "name": "OffGrid RV Hub",
        "created_at": _now_iso(),
    }
    _write_private_json(path, data)
    return data


def _code_for_cert_sha(sha_hex: str) -> str:
    raw = sha_hex.upper()[:8]
    return f"{raw[:4]}-{raw[4:]}"


def _cert_der(cert_path: Path) -> bytes:
    pem = cert_path.read_text(encoding="ascii")
    try:
        return ssl.PEM_cert_to_DER_cert(pem)
    except ValueError as exc:
        raise SyncError(f"the local TLS certificate could not be read: {exc}") from None


def pairing_info(workspace: Any, address: str = "127.0.0.1", port: int = DEFAULT_PORT) -> Dict[str, Any]:
    """Return the short pairing code shown on this hub's screen and its URL."""
    ident = identity(workspace)
    cert, _key = phone.ensure_phone_certificate(workspace, address)
    sha = hashlib.sha256(_cert_der(cert)).hexdigest()
    host = f"[{address}]" if ":" in address and not address.startswith("[") else address
    return {
        "schema": SCHEMA,
        "hub_id": ident["hub_id"],
        "name": ident["name"],
        "code": _code_for_cert_sha(sha),
        "url": f"https://{host}:{port}",
        "cert_sha256": sha,
        "note": "Type this short code on the other hub while it is on the same local network. The code changes when the local certificate is renewed.",
    }


def _normalize_code(code: Any) -> str:
    text = str(code or "").strip().upper().replace("-", "").replace(" ", "")
    if len(text) != 8 or any(ch not in "0123456789ABCDEF" for ch in text):
        raise SyncError("pairing code must look like ABCD-EF12")
    return f"{text[:4]}-{text[4:]}"


def _validate_peer_url(url: Any) -> str:
    text = str(url or "").strip().rstrip("/")
    parsed = urlparse(text)
    if parsed.scheme != "https":
        raise SyncError("peer URL must use https:// on the local network; plain http is refused")
    host = parsed.hostname or ""
    if host == "localhost":
        return text
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        raise SyncError("peer URL must use a local IP address or localhost, not a domain name") from None
    if address.is_loopback or address.is_link_local:
        return text
    if address.is_private and not address.is_unspecified and not address.is_multicast:
        return text
    raise SyncError("peer URL must be on your local network (private or loopback address)")
    return text


def _peers_path(workspace: Any) -> Path:
    return _sync_dir(workspace) / PEERS_FILE


def _load_peers(workspace: Any) -> Dict[str, Any]:
    data = _read_private_json(_peers_path(workspace), {})
    peers = data.get("peers") if isinstance(data.get("peers"), dict) else {}
    return {"schema": SCHEMA, "peers": peers}


def _save_peers(workspace: Any, data: Mapping[str, Any]) -> None:
    _write_private_json(_peers_path(workspace), data)


def _public_peer(peer: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "peer_id": peer.get("hub_id"),
        "name": peer.get("name"),
        "url": peer.get("url"),
        "cert_sha256": peer.get("cert_sha256"),
        "paired_at": peer.get("paired_at"),
        "token_set": bool(peer.get("token")),
    }


def list_peers(workspace: Any) -> List[Dict[str, Any]]:
    peers = _load_peers(workspace)["peers"]
    return [_public_peer(peer) for _key, peer in sorted(peers.items()) if isinstance(peer, Mapping)]


def _https_json(
    url: str,
    *,
    method: str = "GET",
    body: Optional[Mapping[str, Any]] = None,
    token: str = "",
    pinned_sha256: Optional[str] = None,
    timeout: float = 8.0,
) -> tuple:
    safe_url = _validate_peer_url(url)
    parsed = urlparse(safe_url)
    host = parsed.hostname or ""
    port = parsed.port or DEFAULT_PORT
    path = parsed.path or ""
    if not path.startswith("/hub-sync"):
        path = "/hub-sync" + (path if path.startswith("/") else "/" + path)
    context = ssl._create_unverified_context()
    conn = http.client.HTTPSConnection(host, port, timeout=timeout, context=context)
    try:
        conn.connect()
        sock = conn.sock
        der = sock.getpeercert(binary_form=True) if sock is not None else None
        if not der:
            raise SyncError("the peer did not present a TLS certificate")
        cert_sha = hashlib.sha256(der).hexdigest()
        if pinned_sha256 and not hmac.compare_digest(pinned_sha256.lower(), cert_sha):
            raise SyncError("peer certificate changed; pairing was refused")
        headers = {"accept": "application/json", "user-agent": "offgrid-hub-sync/1"}
        payload = None
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            headers["content-type"] = "application/json"
        if token:
            headers["authorization"] = f"Bearer {token}"
        conn.request(method, path, body=payload, headers=headers)
        response = conn.getresponse()
        raw = response.read(MAX_REPLY + 1)
        if len(raw) > MAX_REPLY:
            raise SyncError("peer reply is too large")
        try:
            data = json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, ValueError):
            raise SyncError("peer did not return JSON") from None
        return response.status, data if isinstance(data, dict) else {}, cert_sha
    except SyncError:
        raise
    except (OSError, http.client.HTTPException, ssl.SSLError) as exc:
        raise SyncError(f"could not reach the peer on the local network: {exc}") from None
    finally:
        try:
            conn.close()
        except OSError:
            pass


def _local_hub_state(workspace: Path, hub_url: str = "", hub_token: str = "") -> tuple:
    if hub_url:
        from . import meshtastic

        try:
            return meshtastic.read_hub_state(hub_url, token=hub_token), "hub_url"
        except meshtastic.MeshtasticError as exc:
            return None, f"hub read failed: {exc}"
    data_file = workspace / "rv-hub" / "data" / "state.json"
    try:
        if data_file.is_file() and not data_file.is_symlink() and data_file.stat().st_size <= 2 * 1024 * 1024:
            raw = json.loads(data_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return raw, str(data_file)
    except (OSError, ValueError):
        pass
    return None, "no saved RV Hub state found"


def shared_snapshot(
    workspace: Any,
    *,
    hub_url: str = "",
    hub_token: str = "",
    state: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Build the small status snapshot allowed to leave this hub."""
    root = Path(workspace).expanduser()
    ident = identity(root)
    source = "supplied"
    if state is None:
        state, source = _local_hub_state(root, hub_url, hub_token)
    payload: Dict[str, Any] = {
        "schema": SCHEMA,
        "hub_id": ident["hub_id"],
        "name": ident["name"],
        "shared_at": _now_iso(),
        "state_available": isinstance(state, Mapping),
        "source": source,
        "simulated": False,
        "alerts": [],
        "power": {},
        "water": {},
        "shared_fields": list(SHARED_FIELDS),
        "not_shared": list(NOT_SHARED),
    }
    if not isinstance(state, Mapping):
        payload["note"] = "No local RV Hub state is available yet; only this hub's name is shared."
        return payload
    payload["simulated"] = state.get("simulated") is True
    power = state.get("power") if isinstance(state.get("power"), Mapping) else {}
    water = state.get("water") if isinstance(state.get("water"), Mapping) else {}
    for key in ("batteryPct", "solarW"):
        value = power.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            payload["power"][key] = value
    for key in ("freshPct", "greyPct", "blackPct"):
        value = water.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            payload["water"][key] = value
    alerts = []
    for item in state.get("alerts") or []:
        if not isinstance(item, Mapping):
            continue
        alerts.append(
            {
                "key": str(item.get("key") or ""),
                "severity": str(item.get("severity") or "warning"),
                "title": str(item.get("title") or item.get("key") or "Sensor alert"),
                "detail": str(item.get("detail") or ""),
                "simulated": state.get("simulated") is True,
            }
        )
    payload["alerts"] = alerts[:30]
    return payload


def _handler_for(workspace: Path, expected_code: str, ident: Mapping[str, Any]):
    class Handler(BaseHTTPRequestHandler):
        server_version = "OffGridHubSync/1"

        def log_message(self, *args: Any) -> None:
            return

        def _send(self, status: int, data: Mapping[str, Any]) -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("content-type", "application/json; charset=utf-8")
            self.send_header("content-length", str(len(body)))
            self.send_header("cache-control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _auth_peer(self) -> Optional[Dict[str, Any]]:
            header = str(self.headers.get("authorization") or "")
            if not header.startswith("Bearer "):
                return None
            token = header[7:].strip()
            for peer in (_load_peers(workspace)["peers"].values()):
                if isinstance(peer, Mapping) and hmac.compare_digest(str(peer.get("token") or ""), token):
                    return dict(peer)
            return None

        def do_GET(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            if path == "/hub-sync/info":
                self._send(200, {"ok": True, "schema": SCHEMA, "hub_id": ident["hub_id"], "name": ident["name"]})
                return
            if path == "/hub-sync/status":
                if self._auth_peer() is None:
                    self._send(401, {"ok": False, "error": "pairing required"})
                    return
                self._send(200, {"ok": True, "snapshot": shared_snapshot(workspace)})
                return
            self._send(404, {"ok": False, "error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            if path != "/hub-sync/pair":
                self._send(404, {"ok": False, "error": "not found"})
                return
            try:
                length = int(self.headers.get("content-length") or "0")
            except ValueError:
                length = 0
            if length <= 0 or length > MAX_BODY:
                self._send(400, {"ok": False, "error": "invalid request size"})
                return
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                self._send(400, {"ok": False, "error": "invalid JSON"})
                return
            if not isinstance(body, dict):
                self._send(400, {"ok": False, "error": "invalid request"})
                return
            code = _normalize_code(body.get("code")) if body.get("code") else ""
            if not code or not hmac.compare_digest(code, expected_code):
                self._send(403, {"ok": False, "error": "pairing code does not match this hub"})
                return
            peer_id = str(body.get("hub_id") or "").strip()[:64] or secrets.token_hex(6)
            if not peer_id.replace("-", "").replace("_", "").isalnum():
                self._send(400, {"ok": False, "error": "invalid hub id"})
                return
            peer_name = str(body.get("name") or "Paired hub").strip()[:80] or "Paired hub"
            token = secrets.token_hex(24)
            peers = _load_peers(workspace)
            peers["peers"][peer_id] = {
                "hub_id": peer_id,
                "name": peer_name,
                "url": "",
                "cert_sha256": "",
                "token": token,
                "paired_at": _now_iso(),
            }
            _save_peers(workspace, peers)
            self._send(
                200,
                {"ok": True, "hub_id": ident["hub_id"], "name": ident["name"], "token": token},
            )

    return Handler


def start_sync_server(
    workspace: Any,
    *,
    bind_host: str = "127.0.0.1",
    port: int = DEFAULT_PORT,
    cert_address: Optional[str] = None,
    name: Optional[str] = None,
) -> Dict[str, Any]:
    """Start the local HTTPS sync endpoint. Returns server handles for stop."""
    root = Path(workspace).expanduser()
    ident = identity(root)
    if name:
        ident = {**ident, "name": str(name).strip()[:80] or ident["name"]}
        _write_private_json(_sync_dir(root) / IDENTITY_FILE, ident)
    address = cert_address or ("127.0.0.1" if bind_host in ("127.0.0.1", "localhost", "::1") else bind_host)
    try:
        cert, key = phone.ensure_phone_certificate(root, address)
    except phone.PhoneError as exc:
        raise SyncError(f"local TLS certificate is needed for encrypted sync: {exc}") from None
    expected_code = _code_for_cert_sha(hashlib.sha256(_cert_der(cert)).hexdigest())
    handler = _handler_for(root, expected_code, ident)
    httpd = OffGridHTTPServer((bind_host, port), handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(str(cert), str(key))
    httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    actual_port = int(httpd.server_address[1])
    thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
    thread.start()
    host = f"[{address}]" if ":" in address and not address.startswith("[") else address
    return {
        "server": httpd,
        "thread": thread,
        "port": actual_port,
        "url": f"https://{host}:{actual_port}",
        "code": expected_code,
        "cert_sha256": hashlib.sha256(_cert_der(cert)).hexdigest(),
        "hub_id": ident["hub_id"],
    }


def stop_sync_server(handle: Mapping[str, Any]) -> None:
    server = handle.get("server")
    if server is not None:
        try:
            server.shutdown()
            server.server_close()
        except OSError:
            pass


def join_hub(workspace: Any, peer_url: str, code: Any, *, name: str = "") -> Dict[str, Any]:
    """Pair with a hub using the short code shown on its screen."""
    ident = identity(workspace)
    url = _validate_peer_url(peer_url)
    expected = _normalize_code(code)
    status, info, cert_sha = _https_json(url + "/hub-sync/info")
    if status != 200 or not info.get("ok"):
        raise SyncError("the peer hub did not answer the pairing request")
    derived = _code_for_cert_sha(cert_sha)
    if not hmac.compare_digest(expected, derived):
        raise SyncError(
            "the code does not match the certificate on the other hub. Check the code shown on its screen; nothing was paired."
        )
    status, paired, _sha = _https_json(
        url + "/hub-sync/pair",
        method="POST",
        body={"code": expected, "hub_id": ident["hub_id"], "name": str(name or ident["name"])[:80]},
        pinned_sha256=cert_sha,
    )
    if status != 200 or not paired.get("ok") or not paired.get("token"):
        raise SyncError(str(paired.get("error") or "the peer refused pairing"))
    remote_id = str(paired.get("hub_id") or info.get("hub_id") or "")
    if not remote_id:
        raise SyncError("the peer did not send its hub id")
    peer = {
        "hub_id": remote_id,
        "name": str(paired.get("name") or info.get("name") or "Paired hub"),
        "url": url,
        "cert_sha256": cert_sha,
        "token": str(paired["token"]),
        "paired_at": _now_iso(),
        "code_verified": True,
    }
    peers = _load_peers(workspace)
    peers["peers"][remote_id] = peer
    _save_peers(workspace, peers)
    return _public_peer(peer)


def _find_peer(workspace: Any, key_or_url: Any) -> Dict[str, Any]:
    wanted = str(key_or_url or "").strip()
    peers = _load_peers(workspace)["peers"]
    for key, peer in peers.items():
        if not isinstance(peer, Mapping):
            continue
        if wanted in (key, str(peer.get("url") or "").rstrip("/"), str(peer.get("name") or "")):
            return {**dict(peer), "peer_id": key}
    raise SyncError(f"no paired hub matches {wanted!r}. Run offgrid hub-sync peers to see paired hubs.")


def fetch_peer_status(workspace: Any, peer_key: Any) -> Dict[str, Any]:
    peer = _find_peer(workspace, peer_key)
    status, reply, _sha = _https_json(
        str(peer["url"]) + "/hub-sync/status",
        token=str(peer.get("token") or ""),
        pinned_sha256=str(peer.get("cert_sha256") or ""),
    )
    if status == 401:
        raise SyncError("the peer no longer accepts this pairing. Pair again with a fresh code.")
    if status != 200 or not reply.get("ok"):
        raise SyncError(str(reply.get("error") or "the peer did not return status"))
    snapshot = reply.get("snapshot") if isinstance(reply.get("snapshot"), dict) else {}
    return {"ok": True, "peer": _public_peer(peer), "snapshot": snapshot, "fetched_at": _now_iso()}


def combined_status(
    workspace: Any,
    *,
    hub_url: str = "",
    hub_token: str = "",
) -> Dict[str, Any]:
    """Fetch paired peers and combine shared alerts and status with local data."""
    local = shared_snapshot(workspace, hub_url=hub_url, hub_token=hub_token)
    results: List[Dict[str, Any]] = [
        {"ok": True, "peer": {"name": local["name"], "peer_id": local["hub_id"], "local": True}, "snapshot": local}
    ]
    combined_alerts: List[Dict[str, Any]] = [
        {**item, "hub": local["name"]} for item in local.get("alerts") or []
    ]
    for peer in list_peers(workspace):
        key = str(peer.get("peer_id") or peer.get("name") or "")
        try:
            fetched = fetch_peer_status(workspace, key)
            snapshot = fetched["snapshot"]
            combined_alerts.extend(
                {**item, "hub": snapshot.get("name") or peer.get("name")}
                for item in snapshot.get("alerts") or []
                if isinstance(item, Mapping)
            )
            results.append(
                {
                    "ok": True,
                    "peer": peer,
                    "snapshot": snapshot,
                    "fetched_at": fetched["fetched_at"],
                }
            )
        except SyncError as exc:
            results.append({"ok": False, "peer": peer, "error": str(exc)})
    return {
        "ok": True,
        "schema": SCHEMA,
        "generated_at": _now_iso(),
        "local": local,
        "peers": results,
        "alerts": combined_alerts,
        "alert_count": len(combined_alerts),
        "shared_fields": list(SHARED_FIELDS),
        "not_shared": list(NOT_SHARED),
        "network": "local network only (TLS); no cloud or internet service is used",
    }


def format_status(report: Mapping[str, Any]) -> List[str]:
    local = report.get("local") or {}
    lines = [
        f"Household hub sync: {report.get('alert_count', 0)} alert(s) across {len(report.get('peers') or [])} hub(s)",
        f"  Local hub: {local.get('name')} ({'SIMULATED data' if local.get('simulated') else 'real data' if local.get('state_available') else 'no state yet'})",
    ]
    for row in report.get("peers") or []:
        peer = row.get("peer") or {}
        if row.get("ok"):
            snapshot = row.get("snapshot") or {}
            lines.append(
                f"  - {peer.get('name', 'Hub')}: {len(snapshot.get('alerts') or [])} alert(s), "
                f"battery {snapshot.get('power', {}).get('batteryPct', 'n/a')}%"
                + (" (SIMULATED)" if snapshot.get("simulated") else "")
            )
        else:
            lines.append(f"  - {peer.get('name', 'Hub')}: could not reach on the local network: {row.get('error', '')}")
    if report.get("alerts"):
        lines.append("  Shared alerts:")
        for item in report["alerts"]:
            lines.append(
                f"    - [{str(item.get('severity', 'warning')).upper()}] {item.get('title')} from {item.get('hub')}"
                + (" (SIMULATED)" if item.get("simulated") else "")
            )
    lines.extend(["", "What is shared:"])
    for item in report.get("shared_fields") or []:
        lines.append(f"  - {item}")
    lines.extend(["", "What is NOT shared:"])
    for item in report.get("not_shared") or []:
        lines.append(f"  - {item}")
    lines.extend(["", "  " + str(report.get("network") or ""), "  Works on your local network when the internet is down."])
    return lines
