"""Multi-hub household sync on the local network with no cloud.

Two hubs pair by a random short code shown on the serving hub's screen and
typed on the joining hub. Traffic uses TLS on the local network, and the
joining hub pins the serving hub's certificate fingerprint. A pairing request
must also be approved on the serving hub by a local person before a token is
issued. Pairing requests are rate-limited and expire; a paired hub can be
removed or revoked.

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
import os
import secrets
import ssl
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional
from urllib.parse import urlparse

from . import phone
from .http_servers import OffGridHTTPServer
from .private import create_private_file, ensure_private_dir, write_private_text

SYNC_DIR = Path(".offgrid") / "hub-sync"
IDENTITY_FILE = "identity.json"
PEERS_FILE = "peers.json"
PAIRING_FILE = "pairing.json"
PENDING_FILE = "pending.json"
SCHEMA = "offgrid.hub-sync/1"
PAIR_REQUEST_TTL_SECONDS = 600
PAIR_MAX_FAILURES = 5
PAIR_FAILURE_WINDOW_SECONDS = 300
PAIR_LOCKOUT_SECONDS = 300
PAIR_POLL_SECONDS = 90
DEFAULT_PORT = 8792
MAX_BODY = 64 * 1024
MAX_REPLY = 512 * 1024

# Serialize hub sync state read-modify-write across threads and processes.
_STATE_LOCK = threading.RLock()
_THREAD_STATE = threading.local()
STATE_LOCK_FILE = ".state.lock"
STATE_LOCK_TIMEOUT_SECONDS = 10.0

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


def _acquire_state_file_lock(workspace: Any) -> int:
    path = _sync_dir(workspace) / STATE_LOCK_FILE
    try:
        create_private_file(path)
    except FileExistsError:
        pass
    except OSError as exc:
        raise SyncError(f"could not open the hub sync state lock: {exc}") from None
    try:
        fd = os.open(str(path), os.O_RDWR)
    except OSError as exc:
        raise SyncError(f"could not open the hub sync state lock: {exc}") from None
    deadline = time.time() + STATE_LOCK_TIMEOUT_SECONDS
    while True:
        try:
            if os.name == "nt":
                import msvcrt

                if os.fstat(fd).st_size == 0:
                    os.write(fd, b"\0")
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except OSError:
            if time.time() >= deadline:
                os.close(fd)
                raise SyncError("hub sync state is busy in another process; try again shortly") from None
            time.sleep(0.05)


def _release_state_file_lock(fd: int) -> None:
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


@contextmanager
def _locked_state(workspace: Any):
    """Serialize one hub's sync state across threads and processes."""
    root = Path(workspace).expanduser()
    key = os.path.normcase(os.path.abspath(str(_sync_dir(root))))
    held = getattr(_THREAD_STATE, "held", None)
    if held is None:
        held = {}
        _THREAD_STATE.held = held
    if held.get(key, 0) > 0:
        held[key] += 1
        try:
            yield
        finally:
            held[key] -= 1
        return
    with _STATE_LOCK:
        fd = _acquire_state_file_lock(root)
        held[key] = 1
        try:
            yield
        finally:
            held.pop(key, None)
            _release_state_file_lock(fd)


def _read_private_json(path: Path, default: Any) -> Any:
    for attempt in range(5):
        try:
            raw = path.read_text(encoding="utf-8")
            break
        except FileNotFoundError:
            return default
        except PermissionError as exc:
            # Windows can briefly deny a read while another thread tightens
            # the file's owner-only permissions. Retry shortly.
            if attempt == 4:
                raise SyncError(f"could not read hub sync file {path.name}: {exc}. The file was left unchanged.") from None
            time.sleep(0.02)
        except OSError as exc:
            raise SyncError(f"could not read hub sync file {path.name}: {exc}. The file was left unchanged.") from None
    try:
        data = json.loads(raw)
    except ValueError:
        raise SyncError(
            f"hub sync file {path.name} is not valid JSON. The file was left unchanged; restore it or move it aside."
        ) from None
    if not isinstance(data, dict):
        raise SyncError(f"hub sync file {path.name} is not a JSON object. The file was left unchanged.")
    return data


def _write_private_json(path: Path, data: Mapping[str, Any]) -> None:
    try:
        ensure_private_dir(path.parent)
        write_private_text(path, json.dumps(data, indent=2, sort_keys=True) + "\n")
    except OSError as exc:
        raise SyncError(f"could not save hub sync data: {exc}") from None


def identity(workspace: Any) -> Dict[str, Any]:
    with _locked_state(workspace):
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


def _new_code() -> str:
    raw = secrets.token_hex(4).upper()
    return f"{raw[:4]}-{raw[4:]}"


def _pairing_path(workspace: Any) -> Path:
    return _sync_dir(workspace) / PAIRING_FILE


def pairing_code(workspace: Any) -> str:
    """Return this hub's random pairing code. It is not derived from the TLS cert."""
    with _locked_state(workspace):
        path = _pairing_path(workspace)
        data = _read_private_json(path, {})
        code = str(data.get("code") or "").strip().upper()
        try:
            normalized = _normalize_code(code) if code else ""
        except SyncError:
            normalized = ""
        if normalized:
            return normalized
        code = _new_code()
        _write_private_json(
            path,
            {"schema": SCHEMA, "code": code, "created_at": _now_iso()},
        )
        return code


def rotate_pairing_code(workspace: Any) -> Dict[str, Any]:
    """Create a fresh random pairing code and cancel pending pairing requests."""
    with _locked_state(workspace):
        code = _new_code()
        _write_private_json(_pairing_path(workspace), {"schema": SCHEMA, "code": code, "created_at": _now_iso()})
        _write_private_json(_pending_path(workspace), {"schema": SCHEMA, "requests": {}})
        return {"code": code, "message": "New random pairing code saved. Old pending requests were cancelled."}


def _pending_path(workspace: Any) -> Path:
    return _sync_dir(workspace) / PENDING_FILE


def _load_pending(workspace: Any) -> Dict[str, Any]:
    data = _read_private_json(_pending_path(workspace), {})
    requests = data.get("requests") if isinstance(data.get("requests"), dict) else {}
    cutoff = time.time() - PAIR_REQUEST_TTL_SECONDS
    clean: Dict[str, Any] = {}
    for request_id, entry in requests.items():
        if not isinstance(entry, Mapping):
            continue
        try:
            created = float(entry.get("created_epoch", 0))
        except (TypeError, ValueError):
            created = 0.0
        if created >= cutoff:
            clean[str(request_id)] = dict(entry)
    return {"schema": SCHEMA, "requests": clean}


def _save_pending(workspace: Any, data: Mapping[str, Any]) -> None:
    _write_private_json(_pending_path(workspace), data)


def _approval_response(workspace: Path, request_id: str, ident: Mapping[str, Any]) -> tuple:
    """Return the HTTP status and JSON body for one pairing approval poll."""
    pending = _load_pending(workspace)
    entry = pending["requests"].get(request_id)
    if not isinstance(entry, dict):
        return 404, {"ok": False, "error": "unknown or expired pairing request"}
    if entry.get("denied"):
        return 403, {"ok": False, "error": "pairing request was denied on the serving hub"}
    if not entry.get("approved") or not entry.get("token"):
        return 202, {"ok": True, "pending": True, "request_id": request_id}
    token = str(entry.get("token") or "")
    hub_id = str(entry.get("serving_hub_id") or ident["hub_id"])
    name = str(entry.get("serving_name") or ident["name"])
    pending["requests"].pop(request_id, None)
    _save_pending(workspace, pending)
    return 200, {"ok": True, "approved": True, "hub_id": hub_id, "name": name, "token": token}


def list_pairing_requests(workspace: Any) -> List[Dict[str, Any]]:
    """List pending pairing requests waiting for local approval on this hub."""
    requests = _load_pending(workspace)["requests"]
    rows = []
    for request_id, entry in requests.items():
        if entry.get("approved") or entry.get("denied"):
            continue
        rows.append(
            {
                "request_id": request_id,
                "hub_id": entry.get("hub_id"),
                "name": entry.get("name"),
                "peer_host": entry.get("peer_host"),
                "requested_at": entry.get("requested_at"),
            }
        )
    return rows


def approve_pairing(workspace: Any, request_id: Any, *, approve: bool = True) -> Dict[str, Any]:
    """Approve or deny one pending pairing request on the serving hub."""
    with _locked_state(workspace):
        key = str(request_id or "").strip()
        pending = _load_pending(workspace)
        requests = pending["requests"]
        entry = requests.get(key)
        if not isinstance(entry, dict):
            raise SyncError(f"no pending pairing request with id {key!r}")
        if entry.get("approved") or entry.get("denied"):
            raise SyncError("that pairing request was already handled")
        if not approve:
            entry["denied"] = True
            entry["denied_at"] = _now_iso()
            requests[key] = entry
            _save_pending(workspace, pending)
            return {"ok": True, "approved": False, "request_id": key, "message": "Pairing request denied."}
        ident = identity(workspace)
        peer_id = str(entry.get("hub_id") or "").strip()[:64] or secrets.token_hex(6)
        token = secrets.token_hex(24)
        peer_name = str(entry.get("name") or "Paired hub").strip()[:80] or "Paired hub"
        peers = _load_peers(workspace)
        peers["peers"][peer_id] = {
            "hub_id": peer_id,
            "name": peer_name,
            "url": "",
            "cert_sha256": "",
            "token": token,
            "paired_at": _now_iso(),
            "approved_by": "local user",
        }
        _save_peers(workspace, peers)
        entry["approved"] = True
        entry["approved_at"] = _now_iso()
        entry["token"] = token
        entry["serving_hub_id"] = ident["hub_id"]
        entry["serving_name"] = ident["name"]
        requests[key] = entry
        _save_pending(workspace, pending)
        return {
            "ok": True,
            "approved": True,
            "request_id": key,
            "hub_id": peer_id,
            "name": peer_name,
            "message": f"Pairing request from {peer_name} approved. A one-time token is ready for that hub.",
        }


def _cert_der(cert_path: Path) -> bytes:
    pem = cert_path.read_text(encoding="ascii")
    try:
        return ssl.PEM_cert_to_DER_cert(pem)
    except ValueError as exc:
        raise SyncError(f"the local TLS certificate could not be read: {exc}") from None


def pairing_info(workspace: Any, address: str = "127.0.0.1", port: int = DEFAULT_PORT) -> Dict[str, Any]:
    """Return the random pairing code shown on this hub's screen and its URL."""
    ident = identity(workspace)
    cert, _key = phone.ensure_phone_certificate(workspace, address)
    sha = hashlib.sha256(_cert_der(cert)).hexdigest()
    host = f"[{address}]" if ":" in address and not address.startswith("[") else address
    return {
        "schema": SCHEMA,
        "hub_id": ident["hub_id"],
        "name": ident["name"],
        "code": pairing_code(workspace),
        "url": f"https://{host}:{port}",
        "cert_sha256": sha,
        "note": (
            "Type this random short code on the other hub while it is on the same local network. "
            "The code is not derived from the TLS certificate. Approve the request on this hub before pairing finishes."
        ),
    }


def _normalize_code(code: Any) -> str:
    text = str(code or "").strip().upper().replace("-", "").replace(" ", "")
    if len(text) != 8 or any(ch not in "0123456789ABCDEF" for ch in text):
        raise SyncError("pairing code must look like ABCD-EF12")
    return f"{text[:4]}-{text[4:]}"


def _validate_peer_url(url: Any) -> str:
    text = str(url or "").strip().rstrip("/")
    try:
        parsed = urlparse(text)
        port = parsed.port
    except ValueError:
        raise SyncError("peer URL has an invalid port") from None
    if parsed.scheme != "https":
        raise SyncError("peer URL must use https:// on the local network; plain http is refused")
    if port is not None and not (1 <= port <= 65535):
        raise SyncError("peer URL port must be from 1 to 65535")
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
    if parsed.query:
        path += "?" + parsed.query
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
        except meshtastic.MeshtasticError:
            return None, "hub_unavailable"
    data_file = workspace / "rv-hub" / "data" / "state.json"
    try:
        if data_file.is_file() and not data_file.is_symlink() and data_file.stat().st_size <= 2 * 1024 * 1024:
            raw = json.loads(data_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return raw, "local_file"
    except (OSError, ValueError):
        pass
    return None, "unavailable"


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
        "source": source if source in ("supplied", "hub_url", "local_file") else "unavailable",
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


def _handler_for(workspace: Path, ident: Mapping[str, Any]):
    pair_attempts: Dict[str, Dict[str, Any]] = {}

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
            if not token:
                return None
            token_bytes = token.encode("utf-8")
            for peer in (_load_peers(workspace)["peers"].values()):
                if not isinstance(peer, Mapping):
                    continue
                expected = str(peer.get("token") or "")
                if expected and hmac.compare_digest(expected.encode("utf-8"), token_bytes):
                    return dict(peer)
            return None

        def do_GET(self) -> None:  # noqa: N802
            try:
                self._handle_get()
            except SyncError as exc:
                self._send(500, {"ok": False, "error": str(exc)})

        def _handle_get(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            if path == "/hub-sync/info":
                self._send(200, {"ok": True, "schema": SCHEMA, "hub_id": ident["hub_id"], "name": ident["name"]})
                return
            if path == "/hub-sync/approval":
                from urllib.parse import parse_qs

                request_id = (parse_qs(parsed.query).get("request_id") or [""])[0]
                with _locked_state(workspace):
                    status, reply = _approval_response(workspace, request_id, ident)
                self._send(status, reply)
                return
            if path == "/hub-sync/status":
                if self._auth_peer() is None:
                    self._send(401, {"ok": False, "error": "pairing required"})
                    return
                self._send(200, {"ok": True, "snapshot": shared_snapshot(workspace)})
                return
            self._send(404, {"ok": False, "error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            try:
                self._handle_post()
            except SyncError as exc:
                self._send(500, {"ok": False, "error": str(exc)})

        def _handle_post(self) -> None:
            path = urlparse(self.path).path
            if path == "/hub-sync/revoke":
                peer = self._auth_peer()
                if peer is None:
                    self._send(401, {"ok": False, "error": "pairing required"})
                    return
                with _locked_state(workspace):
                    peers = _load_peers(workspace)
                    peer_id = str(peer.get("hub_id") or "")
                    if peer_id in peers["peers"]:
                        peers["peers"].pop(peer_id, None)
                        _save_peers(workspace, peers)
                self._send(200, {"ok": True, "revoked": True})
                return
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
            with _locked_state(workspace):
                peer_host = str(self.client_address[0])
                now_epoch = time.time()
                attempt = pair_attempts.get(peer_host)
                if attempt and attempt["locked_until"] > now_epoch:
                    retry = int(attempt["locked_until"] - now_epoch) + 1
                    self._send(429, {"ok": False, "error": f"too many pairing attempts; try again in {retry} seconds"})
                    return
                try:
                    code = _normalize_code(body.get("code")) if body.get("code") else ""
                except SyncError:
                    code = ""
                expected = pairing_code(workspace)
                if not code or not hmac.compare_digest(code, expected):
                    if attempt is None:
                        if len(pair_attempts) >= 64:
                            pair_attempts.pop(next(iter(pair_attempts)))
                        attempt = {"failures": [], "locked_until": 0.0}
                        pair_attempts[peer_host] = attempt
                    failures = [stamp for stamp in attempt["failures"] if now_epoch - stamp < PAIR_FAILURE_WINDOW_SECONDS]
                    failures.append(now_epoch)
                    if len(failures) >= PAIR_MAX_FAILURES:
                        attempt["failures"] = []
                        attempt["locked_until"] = now_epoch + PAIR_LOCKOUT_SECONDS
                        self._send(429, {"ok": False, "error": "too many wrong pairing codes; pairing is locked here for a few minutes"})
                        return
                    attempt["failures"] = failures
                    self._send(403, {"ok": False, "error": "pairing code does not match this hub"})
                    return
                pair_attempts.pop(peer_host, None)
                peer_id = str(body.get("hub_id") or "").strip()[:64] or secrets.token_hex(6)
                if not peer_id.replace("-", "").replace("_", "").isalnum():
                    self._send(400, {"ok": False, "error": "invalid hub id"})
                    return
                peer_name = str(body.get("name") or "Paired hub").strip()[:80] or "Paired hub"
                pending = _load_pending(workspace)
                if len(pending["requests"]) >= 20:
                    self._send(429, {"ok": False, "error": "too many pending pairing requests; approve or deny them first"})
                    return
                request_id = secrets.token_hex(8)
                pending["requests"][request_id] = {
                    "hub_id": peer_id,
                    "name": peer_name,
                    "peer_host": peer_host,
                    "requested_at": _now_iso(),
                    "created_epoch": now_epoch,
                    "approved": False,
                    "denied": False,
                }
                _save_pending(workspace, pending)
                self._send(
                    202,
                    {
                        "ok": True,
                        "pending": True,
                        "request_id": request_id,
                        "error": "pairing request waits for local approval on the serving hub",
                    },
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
    expected_code = pairing_code(root)
    handler = _handler_for(root, ident)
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


def join_hub(
    workspace: Any,
    peer_url: str,
    code: Any,
    *,
    name: str = "",
    on_pending: Optional[Any] = None,
    wait_seconds: float = PAIR_POLL_SECONDS,
) -> Dict[str, Any]:
    """Ask to pair with a hub, then wait until a local person approves it there."""
    ident = identity(workspace)
    url = _validate_peer_url(peer_url)
    expected = _normalize_code(code)
    status, info, cert_sha = _https_json(url + "/hub-sync/info")
    if status != 200 or not info.get("ok"):
        raise SyncError("the peer hub did not answer the pairing request")
    status, paired, _sha = _https_json(
        url + "/hub-sync/pair",
        method="POST",
        body={"code": expected, "hub_id": ident["hub_id"], "name": str(name or ident["name"])[:80]},
        pinned_sha256=cert_sha,
    )
    if status == 403:
        raise SyncError(
            "the pairing code does not match this hub. Check the random code shown on its screen; nothing was paired."
        )
    if status == 429:
        raise SyncError(str(paired.get("error") or "the serving hub is rate-limiting pairing attempts; try again later"))
    if status not in (200, 202) or not paired.get("ok"):
        raise SyncError(str(paired.get("error") or "the peer refused pairing"))
    request_id = str(paired.get("request_id") or "")
    approved: Mapping[str, Any] = paired
    if status == 202 and request_id:
        if callable(on_pending):
            on_pending({"request_id": request_id, "url": url})
        deadline = time.time() + max(1.0, float(wait_seconds))
        while True:
            status, reply, _sha = _https_json(
                url + "/hub-sync/approval?request_id=" + request_id,
                pinned_sha256=cert_sha,
                timeout=8.0,
            )
            if status == 200 and reply.get("ok") and reply.get("token"):
                approved = reply
                break
            if status == 403:
                raise SyncError(str(reply.get("error") or "the pairing request was denied on the serving hub"))
            if status not in (200, 202):
                raise SyncError(str(reply.get("error") or "could not check pairing approval"))
            if time.time() >= deadline:
                raise SyncError(
                    f"pairing request {request_id} was not approved on the serving hub in time. On that hub run: offgrid hub-sync approve {request_id}"
                )
            time.sleep(0.2)
    if not approved.get("token"):
        raise SyncError("the peer did not issue a pairing token; pairing was refused")
    remote_id = str(approved.get("hub_id") or info.get("hub_id") or "")
    if not remote_id:
        raise SyncError("the peer did not send its hub id")
    peer = {
        "hub_id": remote_id,
        "name": str(approved.get("name") or info.get("name") or "Paired hub"),
        "url": url,
        "cert_sha256": cert_sha,
        "token": str(approved["token"]),
        "paired_at": _now_iso(),
        "code_verified": True,
    }
    with _locked_state(workspace):
        peers = _load_peers(workspace)
        peers["peers"][remote_id] = peer
        _save_peers(workspace, peers)
    return _public_peer(peer)


def revoke_peer(workspace: Any, peer_key: Any) -> Dict[str, Any]:
    """Remove a paired hub from this serving hub so its token stops working now."""
    with _locked_state(workspace):
        peer = _find_peer(workspace, peer_key)
        peer_id = str(peer.get("peer_id") or "")
        peers = _load_peers(workspace)
        if peer_id in peers["peers"]:
            peers["peers"].pop(peer_id)
            _save_peers(workspace, peers)
    return {"ok": True, "revoked": True, "peer_id": peer_id, "message": "Pairing revoked on this hub. The old token no longer works."}


def unpair_hub(workspace: Any, peer_key: Any) -> Dict[str, Any]:
    """Forget a paired hub locally and ask it to revoke this hub's token when reachable."""
    with _locked_state(workspace):
        peer = _find_peer(workspace, peer_key)
    peer_id = str(peer.get("peer_id") or "")
    revoked = False
    warning = ""
    url = str(peer.get("url") or "")
    token = str(peer.get("token") or "")
    if url and token:
        try:
            status, reply, _sha = _https_json(
                url + "/hub-sync/revoke",
                method="POST",
                body={},
                token=token,
                pinned_sha256=str(peer.get("cert_sha256") or "") or None,
            )
            revoked = status == 200 and bool(reply.get("ok"))
            if not revoked:
                warning = "The other hub did not confirm revocation; this hub forgot the pairing locally."
        except SyncError as exc:
            warning = f"Could not reach the other hub to revoke: {exc}. This hub forgot the pairing locally."
    with _locked_state(workspace):
        peers = _load_peers(workspace)
        if peer_id in peers["peers"]:
            peers["peers"].pop(peer_id)
            _save_peers(workspace, peers)
    return {
        "ok": True,
        "unpaired": True,
        "peer_id": peer_id,
        "remote_revoked": revoked,
        "warning": warning,
        "message": "Pairing removed from this hub" + (" and revoked on the other hub." if revoked else "."),
    }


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
