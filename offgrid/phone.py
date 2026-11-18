"""Local phone access for OffGrid Studio.

The phone surface is deliberately separate from Studio's main HTTP server.
Studio normally listens on loopback and can contain chats, tools and the home
setup form.  Enabling phone access starts a second, small server on the local
network that knows only four things:

* a one-time pairing link rendered as a QR code in Studio;
* the paired phone's session cookie;
* read-only home status; and
* an explicit allowlist of light, fan and simple-switch controls.

It never forwards the Studio API, the Studio access key, or a Home Assistant
token.  There is no cloud account, telemetry or external asset.

The server only accepts clients whose address is private, loopback or
link-local.  A router forwarding the port to the internet is not a supported
configuration, and the address check makes that clear.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import ipaddress
import json
import os
import secrets
import socket
import struct
import tempfile
import threading
import time
import urllib.parse
import zlib
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ._qrcodegen import QrCode
from .devices import DeviceError, DeviceManager

PHONE_DIR = Path(__file__).resolve().parent / "web" / "phone"
DEFAULT_PORT = 8790
PAIR_TTL = 10 * 60
SESSION_TTL = 30 * 24 * 60 * 60
MAX_SESSIONS = 8
MAX_BODY = 8192
COOKIE_NAME = "offgrid_phone"
SAFE_CONTROL_KINDS = ("light", "switch", "fan")
DEFAULT_CSP = (
    "default-src 'self'; style-src 'self'; script-src 'self'; "
    "img-src 'self' data:; connect-src 'self'; manifest-src 'self'; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)

CONTENT_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".webmanifest": "application/manifest+json; charset=utf-8",
}


class PhoneError(Exception):
    """A phone pairing or home request that the browser can explain."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def _private_ipv4(value: str) -> Optional[ipaddress.IPv4Address]:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address):
        mapped = address.ipv4_mapped
        if mapped is None:
            return None
        address = mapped
    if address.version != 4:
        return None
    if address.is_loopback or address.is_link_local or address.is_multicast:
        return None
    if address.is_unspecified or address.is_reserved:
        return None
    return address


def _address_score(address: ipaddress.IPv4Address) -> int:
    text = str(address)
    if text.startswith("192.168."):
        return 40
    if text.startswith("10."):
        return 30
    if text.startswith("172."):
        try:
            second = int(text.split(".", 2)[1])
        except (IndexError, ValueError):
            second = 0
        if 16 <= second <= 31:
            return 20
    if address.is_private:
        return 10
    return 0


def local_addresses() -> List[str]:
    """Return likely LAN IPv4 addresses, best first, without internet access.

    A connected UDP socket does not send a packet; it asks the operating
    system which local address it would use for the default route.  That is
    usually the Wi-Fi/Ethernet address a phone can reach.  Hostname resolution
    is a fallback for machines with an unusual route table.
    """

    found: List[str] = []
    for target in ("1.1.1.1", "10.255.255.255"):
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.settimeout(0.25)
            sock.connect((target, 9))
            candidate = str(sock.getsockname()[0])
        except OSError:
            candidate = ""
        finally:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
        address = _private_ipv4(candidate)
        if address is not None and str(address) not in found:
            found.append(str(address))

    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            address = _private_ipv4(str(info[4][0]))
            if address is not None and str(address) not in found:
                found.append(str(address))
    except OSError:
        pass

    found.sort(key=lambda item: _address_score(ipaddress.ip_address(item)), reverse=True)
    return found


def detect_lan_address() -> str:
    addresses = local_addresses()
    return addresses[0] if addresses else ""


def qr_svg(value: str) -> str:
    """Return a self-contained SVG QR code for a local pairing URL."""

    code = QrCode.encode_text(value, QrCode.Ecc.MEDIUM)
    size = code.get_size()
    border = 4
    dimension = size + border * 2
    paths: List[str] = []
    for y in range(size):
        run = 0
        for x in range(size + 1):
            dark = x < size and code.get_module(x, y)
            if dark:
                run += 1
            elif run:
                paths.append(f"M{x - run + border} {y + border}h{run}v1h-{run}z")
                run = 0
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="0 0 {dimension} {dimension}" width="256" height="256" '
        'shape-rendering="crispEdges" role="img" aria-label="Phone pairing QR code">'
        f'<rect width="{dimension}" height="{dimension}" fill="#ffffff"/>'
        f'<path d="{"".join(paths)}" fill="#101114"/>'
        "</svg>"
    )


def _png_chunk(kind: bytes, payload: bytes) -> bytes:
    return (
        struct.pack(">I", len(payload))
        + kind
        + payload
        + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
    )


def phone_icon_png(size: int) -> bytes:
    """Draw a tiny local app icon so the PWA has real PNG install icons."""

    if size not in (192, 512):
        raise ValueError("phone icon size must be 192 or 512")
    background = (23, 25, 29, 255)
    orange = (255, 138, 61, 255)
    centre = size / 2.0
    outer = size * 0.41
    inner = size * 0.30
    rows = bytearray()
    for y in range(size):
        rows.append(0)  # PNG filter type: none
        for x in range(size):
            dx = x + 0.5 - centre
            dy = y + 0.5 - centre
            distance = (dx * dx + dy * dy) ** 0.5
            colour = orange if inner <= distance <= outer else background
            rows.extend(colour)
    raw = bytes(rows)
    header = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        header
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", zlib.compress(raw, 9))
        + _png_chunk(b"IEND", b"")
    )


class PhoneSessionStore:
    """Small, private store of hashed phone session tokens."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self._sessions: Dict[str, Dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.is_file():
            return
        try:
            # Older or hand-created files should not stay world-readable just
            # because they already existed when this process started.
            try:
                self.path.chmod(0o600)
            except OSError:
                pass
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        sessions = raw.get("sessions") if isinstance(raw, dict) else None
        if not isinstance(sessions, dict):
            return
        now = time.time()
        for digest, item in sessions.items():
            if not isinstance(digest, str) or not isinstance(item, dict):
                continue
            try:
                expires = float(item.get("expires") or 0)
            except (TypeError, ValueError):
                continue
            if expires > now:
                self._sessions[digest] = {
                    "created": float(item.get("created") or now),
                    "expires": expires,
                }

    @staticmethod
    def _digest(token: str) -> str:
        return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()

    def _save(self) -> None:
        payload = {
            "version": 1,
            "sessions": {
                key: {"created": value["created"], "expires": value["expires"]}
                for key, value in self._sessions.items()
            },
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            try:
                self.path.parent.chmod(0o700)
            except OSError:
                pass
            descriptor, temporary = tempfile.mkstemp(
                prefix=self.path.name + ".", suffix=".tmp", dir=str(self.path.parent)
            )
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
                    handle.write(json.dumps(payload, indent=2) + "\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                try:
                    os.chmod(temporary, 0o600)
                except OSError:
                    pass
                os.replace(temporary, self.path)
            finally:
                try:
                    if os.path.exists(temporary):
                        os.unlink(temporary)
                except OSError:
                    pass
        except OSError as exc:
            raise PhoneError(f"OffGrid could not save the phone pairing: {exc}") from exc

    def _prune_locked(self) -> bool:
        now = time.time()
        expired = [key for key, value in self._sessions.items() if value["expires"] <= now]
        for key in expired:
            self._sessions.pop(key, None)
        return bool(expired)

    def create(self) -> str:
        token = secrets.token_urlsafe(32)
        digest = self._digest(token)
        with self._lock:
            self._prune_locked()
            if len(self._sessions) >= MAX_SESSIONS:
                oldest = min(
                    self._sessions,
                    key=lambda key: self._sessions[key]["created"],
                )
                self._sessions.pop(oldest, None)
            now = time.time()
            self._sessions[digest] = {"created": now, "expires": now + SESSION_TTL}
            self._save()
        return token

    def valid(self, token: str) -> bool:
        digest = self._digest(token)
        with self._lock:
            changed = self._prune_locked()
            item = self._sessions.get(digest)
            valid = bool(item and item["expires"] > time.time())
            if changed:
                try:
                    self._save()
                except PhoneError:
                    pass
            return valid

    def count(self) -> int:
        with self._lock:
            changed = self._prune_locked()
            count = len(self._sessions)
            if changed:
                try:
                    self._save()
                except PhoneError:
                    pass
            return count

    def revoke_all(self) -> None:
        with self._lock:
            self._sessions.clear()
            try:
                self._save()
            except PhoneError:
                pass


class PhoneGateway:
    """The small LAN server behind the phone page."""

    def __init__(
        self,
        workspace: Path,
        config: Any = None,
        port: int = DEFAULT_PORT,
        bind_host: str = "0.0.0.0",
        address: Optional[str] = None,
    ) -> None:
        self.root = Path(workspace).expanduser().resolve()
        self.config = config
        self.bind_host = bind_host
        self._port = int(port)
        self._fixed_address = address is not None
        self.address = str(address or detect_lan_address()).strip()
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.RLock()
        self._manager_lock = threading.Lock()
        self._manager: Optional[DeviceManager] = None
        self._manager_stamp: Optional[Tuple[int, int]] = None
        self._pair_code = ""
        self._pair_expires = 0.0
        self._attempts: List[float] = []
        configured = str(
            getattr(config, "phone_sessions_file", ".offgrid/phone-sessions.json")
            or ".offgrid/phone-sessions.json"
        )
        session_path = Path(configured).expanduser()
        if not session_path.is_absolute():
            session_path = self.root / session_path
        self.sessions = PhoneSessionStore(session_path)

    # -- lifecycle -------------------------------------------------------
    @property
    def running(self) -> bool:
        return self._server is not None

    @property
    def port(self) -> int:
        if self._server is not None:
            return int(self._server.server_address[1])
        return self._port

    @property
    def url_base(self) -> str:
        if not self.address:
            return ""
        return f"http://{self.address}:{self.port}"

    def start(self) -> None:
        with self._lock:
            if self._server is not None:
                return
            if not self.address:
                raise PhoneError(
                    "OffGrid could not find this computer's local network address. "
                    "Connect to Wi-Fi or Ethernet, then try again."
                )
            try:
                httpd = ThreadingHTTPServer(
                    (self.bind_host, self._port), _PhoneHandler
                )
            except OSError as exc:
                raise PhoneError(
                    f"Phone access could not start on port {self._port}: {exc}. "
                    "Close the program using that port and try again."
                ) from exc
            httpd.daemon_threads = True
            httpd.gateway = self  # type: ignore[attr-defined]
            self._server = httpd
            self._thread = threading.Thread(
                target=httpd.serve_forever, kwargs={"poll_interval": 0.5}, daemon=True
            )
            self._thread.start()

    def stop(self, revoke: bool = False) -> None:
        with self._lock:
            server = self._server
            thread = self._thread
            self._server = None
            self._thread = None
            self._pair_code = ""
            self._pair_expires = 0.0
        if server is not None:
            try:
                server.shutdown()
            except Exception:
                pass
            try:
                server.server_close()
            except Exception:
                pass
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        if revoke:
            self.sessions.revoke_all()
        with self._manager_lock:
            if self._manager is not None:
                try:
                    self._manager.close()
                except Exception:
                    pass
            self._manager = None
            self._manager_stamp = None

    def summary(self) -> Dict[str, Any]:
        with self._lock:
            pairing = self._pairing_locked()
            return {
                "available": True,
                "running": self._server is not None,
                "address": self.address,
                "port": self.port,
                "url": self.url_base if self.address else "",
                "paired": self.sessions.count(),
                "pairing": pairing,
                "expires_in": int(max(0, self._pair_expires - time.time()))
                if pairing
                else 0,
            }

    # -- pairing ---------------------------------------------------------
    def _pairing_locked(self) -> Optional[Dict[str, Any]]:
        if not self._pair_code:
            return None
        remaining = int(self._pair_expires - time.time())
        if remaining <= 0:
            self._pair_code = ""
            self._pair_expires = 0.0
            return None
        code = urllib.parse.quote(self._pair_code, safe="")
        url = f"{self.url_base}/phone/pair?code={code}"
        return {
            "url": url,
            "qr_svg": qr_svg(url),
            "expires_at": int(self._pair_expires),
            "expires_in": remaining,
            "address": self.address,
            "port": self.port,
        }

    def pair(self) -> Dict[str, Any]:
        """Start the LAN server if needed and create a fresh one-time code."""

        if not self._fixed_address:
            # A laptop may have joined Wi-Fi after Studio started.  Re-check
            # before every code so the QR does not keep pointing at an old or
            # missing interface.
            self.address = detect_lan_address() or self.address
        self.start()
        with self._lock:
            self._pair_code = secrets.token_urlsafe(18)
            self._pair_expires = time.time() + PAIR_TTL
            pairing = self._pairing_locked()
            assert pairing is not None
            return pairing

    def claim(self, code: Any) -> str:
        supplied = str(code or "").strip()
        now = time.time()
        with self._lock:
            self._attempts = [value for value in self._attempts if now - value < 60]
            if len(self._attempts) >= 20:
                raise PhoneError("Too many pairing attempts. Wait a minute and try again.", 429)
            self._attempts.append(now)
            if not supplied:
                raise PhoneError("This pairing link is missing its code.", 400)
            if not self._pair_code:
                raise PhoneError(
                    "This pairing code was already used or replaced. Show a new code in Studio.",
                    410,
                )
            if self._pair_expires <= now:
                self._pair_code = ""
                self._pair_expires = 0.0
                raise PhoneError("This pairing code has expired. Show a new code in Studio.", 410)
            if not hmac.compare_digest(supplied, self._pair_code):
                raise PhoneError("That pairing code is not valid.", 403)
            self._pair_code = ""
            self._pair_expires = 0.0
        return self.sessions.create()

    # -- home state ------------------------------------------------------
    def _configured_manager(self) -> DeviceManager:
        with self._manager_lock:
            if self._manager is None:
                self._manager = DeviceManager(self.root, self.config)
                self._manager_stamp = self._stamp(self._manager)
                return self._manager
            stamp = self._stamp(self._manager)
            if stamp != self._manager_stamp:
                try:
                    self._manager.close()
                except Exception:
                    pass
                self._manager = DeviceManager(self.root, self.config)
                self._manager_stamp = self._stamp(self._manager)
            return self._manager

    @staticmethod
    def _stamp(manager: DeviceManager) -> Optional[Tuple[int, int]]:
        try:
            stat = manager.path.stat()
        except OSError:
            return None
        return (stat.st_mtime_ns, stat.st_size)

    def home_snapshot(self) -> Dict[str, Any]:
        try:
            manager = self._configured_manager()
        except Exception as exc:
            raise PhoneError(f"OffGrid could not read the home setup: {exc}", 500) from exc
        if not manager.devices:
            return {
                "app": "OffGrid Phone",
                "connected": False,
                "policy": manager.policy,
                "read_only": True,
                "controls_enabled": False,
                "devices": [],
                "controls": [],
                "warnings": list(manager.warnings),
                "message": "Connect Home Assistant in Studio on your computer.",
                "updated_at": int(time.time()),
            }
        try:
            readings = manager.read()
        except DeviceError as exc:
            raise PhoneError(str(exc), 503) from exc
        except Exception as exc:
            raise PhoneError(f"Home status could not be read: {exc}", 503) from exc
        by_point = {(item.device, item.point): item for item in readings}
        controls_enabled = manager.policy == "auto"
        devices: List[Dict[str, Any]] = []
        controls: List[Dict[str, Any]] = []
        for device in manager.devices.values():
            points = []
            for point in device.points.values():
                reading = by_point.get((device.name, point.name))
                state = _on_state(reading.value) if reading and reading.ok else None
                points.append(
                    {
                        "name": point.name,
                        "kind": point.kind,
                        "unit": point.unit,
                        "description": point.description,
                        "writable": bool(point.writable),
                        "dangerous": bool(point.dangerous),
                        "ok": bool(reading and reading.ok),
                        "value": _display_value(reading.value) if reading and reading.ok else "",
                        "state": state,
                        "detail": str(reading.detail)[:160] if reading else "",
                        "range": point.range_note(),
                    }
                )
                if (
                    controls_enabled
                    and point.writable
                    and not point.dangerous
                    and point.kind in SAFE_CONTROL_KINDS
                ):
                    controls.append(
                        {
                            "device": device.name,
                            "point": point.name,
                            "name": point.description or point.name.replace("_", " ").title(),
                            "kind": point.kind,
                            "state": state,
                            "available": bool(
                                reading and reading.ok and state is not None
                            ),
                        }
                    )
            devices.append(
                {
                    "name": device.name,
                    "adapter": device.adapter,
                    "points": points,
                }
            )
        if controls_enabled:
            message = "Only the safe controls enabled in Studio are shown here."
        elif manager.policy == "ask":
            message = (
                "Controls need approval in Studio, so this phone stays read-only. "
                "Set the device policy to auto there to enable safe phone controls."
            )
        else:
            message = (
                "Read-only. Enable control in Studio's Home panel to switch lights, "
                "fans and simple switches."
            )
        return {
            "app": "OffGrid Phone",
            "connected": True,
            "policy": manager.policy,
            "read_only": not controls_enabled,
            "controls_enabled": controls_enabled,
            "devices": devices,
            "controls": controls,
            "warnings": list(manager.warnings),
            "message": message,
            "updated_at": int(time.time()),
        }

    def control(self, device: Any, point: Any, value: Any) -> Dict[str, Any]:
        try:
            manager = self._configured_manager()
        except Exception as exc:
            raise PhoneError(f"OffGrid could not read the home setup: {exc}", 500) from exc
        device_name = str(device or "").strip()
        point_name = str(point or "").strip()
        if len(device_name) > 80 or len(point_name) > 80:
            raise PhoneError("That control is not available on the phone.", 403)
        device_obj = manager.devices.get(device_name)
        point_obj = device_obj.points.get(point_name) if device_obj else None
        if point_obj is None:
            raise PhoneError("That control is not in the home setup.", 404)
        if (
            not point_obj.writable
            or point_obj.dangerous
            or point_obj.kind not in SAFE_CONTROL_KINDS
        ):
            raise PhoneError("That control is not available on the phone.", 403)
        if manager.policy != "auto":
            raise PhoneError(
                "Control is read-only in Studio. Enable it in the Home panel first.", 403
            )
        desired = _on_state(value)
        if desired is None:
            raise PhoneError("Send only on or off from the phone.", 400)
        try:
            result = manager.set(
                device_name, point_name, desired, source="phone"
            )
        except DeviceError as exc:
            raise PhoneError(str(exc), 400) from exc
        except Exception as exc:
            raise PhoneError(f"The control could not be sent: {exc}", 500) from exc
        return {
            "ok": bool(result.ok),
            "control": result.as_dict(),
            "detail": result.detail,
        }

    # -- request handling ------------------------------------------------
    def _authorized(self, handler: BaseHTTPRequestHandler) -> bool:
        cookie = SimpleCookie()
        try:
            cookie.load(handler.headers.get("Cookie", ""))
        except Exception:
            return False
        morsel = cookie.get(COOKIE_NAME)
        return bool(morsel and self.sessions.valid(morsel.value))

    def _client_allowed(self, address: str) -> bool:
        raw = str(address or "").split("%", 1)[0]
        try:
            ip = ipaddress.ip_address(raw)
        except ValueError:
            return False
        mapped = getattr(ip, "ipv4_mapped", None)
        if mapped is not None:
            ip = mapped
        if ip.is_unspecified:
            return False
        return bool(ip.is_private or ip.is_loopback or ip.is_link_local)

    def _same_origin(self, handler: BaseHTTPRequestHandler) -> bool:
        origin = handler.headers.get("Origin")
        if not origin:
            return True
        try:
            origin_host = urllib.parse.urlparse(origin).netloc.lower()
        except ValueError:
            origin_host = ""
        host = handler.headers.get("Host", "").lower()
        if origin_host and origin_host == host:
            return True
        # The request body, if any, was not consumed.  Do not let it become
        # the next request line on a keep-alive connection.
        handler.close_connection = True
        self._send_error(handler, 403, "cross-origin requests are not allowed")
        return False

    def handle_get(self, handler: BaseHTTPRequestHandler) -> None:
        if not self._client_allowed(getattr(handler, "client_address", ("", 0))[0]):
            self._send_error(handler, 403, "phone access is limited to this local network")
            return
        parsed = urllib.parse.urlparse(handler.path)
        path = urllib.parse.unquote(parsed.path or "/")
        query = urllib.parse.parse_qs(parsed.query)
        if path == "/phone":
            self._redirect(handler, "/phone/")
            return
        if path == "/phone/pair":
            try:
                token = self.claim((query.get("code") or [""])[0])
            except PhoneError as exc:
                self._send_pair_error(handler, exc.status, str(exc))
                return
            self._redirect(handler, "/phone/", cookie=token)
            return
        if path in ("/phone/", "/phone/index.html"):
            self._serve_static(handler, "index.html")
            return
        if path == "/phone/icon-192.png":
            self._send(handler, 200, "image/png", phone_icon_png(192), cache="public, max-age=86400")
            return
        if path == "/phone/icon-512.png":
            self._send(handler, 200, "image/png", phone_icon_png(512), cache="public, max-age=86400")
            return
        if path.startswith("/phone/api/"):
            if not self._authorized(handler):
                self._send_error(handler, 401, "pair this phone again from OffGrid Studio")
                return
            if path in ("/phone/api/home", "/phone/api/status"):
                try:
                    self._send_json(handler, 200, self.home_snapshot())
                except PhoneError as exc:
                    self._send_error(handler, exc.status, str(exc))
                return
            self._send_error(handler, 404, "not found")
            return
        relative = path[len("/phone/") :] if path.startswith("/phone/") else ""
        if relative and "/" not in relative and "." in relative:
            self._serve_static(handler, relative)
            return
        self._send_error(handler, 404, "not found")

    def handle_post(self, handler: BaseHTTPRequestHandler) -> None:
        if not self._client_allowed(getattr(handler, "client_address", ("", 0))[0]):
            self._send_error(handler, 403, "phone access is limited to this local network")
            return
        if not self._same_origin(handler):
            return
        path = urllib.parse.unquote(urllib.parse.urlparse(handler.path).path or "/")
        if path != "/phone/api/control":
            handler.close_connection = True
            self._send_error(handler, 404, "not found")
            return
        if not self._authorized(handler):
            handler.close_connection = True
            self._send_error(handler, 401, "pair this phone again from OffGrid Studio")
            return
        body = self._read_json(handler)
        if body is None:
            return
        try:
            result = self.control(body.get("device"), body.get("point"), body.get("value"))
        except PhoneError as exc:
            self._send_error(handler, exc.status, str(exc))
            return
        self._send_json(handler, 200 if result.get("ok") else 409, result)

    # -- response helpers ------------------------------------------------
    @staticmethod
    def _security_headers(handler: BaseHTTPRequestHandler, csp: str = DEFAULT_CSP) -> None:
        handler.send_header("Content-Security-Policy", csp)
        handler.send_header("X-Frame-Options", "DENY")
        handler.send_header("X-Content-Type-Options", "nosniff")
        handler.send_header("Referrer-Policy", "no-referrer")
        handler.send_header("Cross-Origin-Resource-Policy", "same-origin")

    def _send(
        self,
        handler: BaseHTTPRequestHandler,
        code: int,
        content_type: str,
        body: bytes,
        cache: str = "no-store",
        extra: Optional[Dict[str, str]] = None,
        csp: str = DEFAULT_CSP,
    ) -> None:
        handler.send_response(code)
        handler.send_header("Content-Type", content_type)
        handler.send_header("Content-Length", str(len(body)))
        handler.send_header("Cache-Control", cache)
        self._security_headers(handler, csp)
        for key, value in (extra or {}).items():
            handler.send_header(key, value)
        handler.end_headers()
        if body:
            try:
                handler.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass

    def _send_json(
        self, handler: BaseHTTPRequestHandler, code: int, payload: Dict[str, Any]
    ) -> None:
        self._send(
            handler,
            code,
            "application/json; charset=utf-8",
            json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        )

    def _send_error(
        self, handler: BaseHTTPRequestHandler, code: int, message: str
    ) -> None:
        self._send_json(
            handler,
            code,
            {"error": {"message": message, "type": "offgrid_phone_error", "code": code}},
        )

    def _send_pair_error(
        self, handler: BaseHTTPRequestHandler, code: int, message: str
    ) -> None:
        safe = html.escape(message, quote=True)
        body = (
            "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            "<title>Pairing link unavailable · OffGrid</title></head>"
            "<body style=\"font:16px/1.5 system-ui,sans-serif;max-width:34rem;"
            "margin:12vh auto;padding:0 1.2rem;color:#e4e4e7;background:#101114\">"
            "<h1>Pairing link unavailable</h1>"
            f"<p>{safe}</p>"
            "<p>Open OffGrid Studio on your computer and choose <b>Phone → Show pairing code</b> again.</p>"
            "<p><a style=\"color:#ff8a3d\" href=\"/phone/\">Open OffGrid Home</a></p>"
            "</body></html>"
        ).encode("utf-8")
        # The small error page is the only place with an inline style; keep
        # the CSP explicit so a future asset cannot accidentally inject one.
        self._send(
            handler,
            code,
            "text/html; charset=utf-8",
            body,
            csp=(
                "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; "
                "form-action 'self'; frame-ancestors 'none'"
            ),
        )

    def _redirect(
        self, handler: BaseHTTPRequestHandler, location: str, cookie: str = ""
    ) -> None:
        handler.send_response(302)
        handler.send_header("Location", location)
        if cookie:
            jar = SimpleCookie()
            jar[COOKIE_NAME] = cookie
            jar[COOKIE_NAME]["path"] = "/phone"
            jar[COOKIE_NAME]["max-age"] = str(SESSION_TTL)
            jar[COOKIE_NAME]["httponly"] = True
            jar[COOKIE_NAME]["samesite"] = "Strict"
            handler.send_header("Set-Cookie", jar.output(header="").strip())
        handler.send_header("Content-Length", "0")
        handler.send_header("Cache-Control", "no-store")
        self._security_headers(handler)
        handler.end_headers()

    def _serve_static(self, handler: BaseHTTPRequestHandler, relative: str) -> None:
        candidate = (PHONE_DIR / relative).resolve()
        try:
            candidate.relative_to(PHONE_DIR)
        except ValueError:
            self._send_error(handler, 404, "not found")
            return
        if candidate.is_dir():
            candidate = candidate / "index.html"
        if not candidate.is_file():
            self._send_error(handler, 404, "not found")
            return
        try:
            body = candidate.read_bytes()
        except OSError:
            self._send_error(handler, 404, "not found")
            return
        content_type = CONTENT_TYPES.get(
            candidate.suffix.lower(), "application/octet-stream"
        )
        cache = "no-cache" if candidate.suffix.lower() in (".html", ".js", ".css", ".webmanifest") else "public, max-age=3600"
        self._send(handler, 200, content_type, body, cache=cache)

    def _read_json(self, handler: BaseHTTPRequestHandler) -> Optional[Dict[str, Any]]:
        content_type = (
            handler.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        )
        if content_type != "application/json":
            handler.close_connection = True
            self._send_error(handler, 415, "Content-Type must be application/json")
            return None
        try:
            length = int(handler.headers.get("Content-Length") or 0)
        except ValueError:
            handler.close_connection = True
            self._send_error(handler, 400, "invalid Content-Length")
            return None
        if length <= 0:
            handler.close_connection = True
            self._send_error(handler, 400, "empty request body")
            return None
        if length > MAX_BODY:
            handler.close_connection = True
            self._send_error(handler, 413, "request body is too large")
            return None
        raw = handler.rfile.read(length)
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            self._send_error(handler, 400, "request body must be JSON")
            return None
        if not isinstance(body, dict):
            self._send_error(handler, 400, "request body must be a JSON object")
            return None
        return body


def _display_value(value: Any) -> str:
    if isinstance(value, bool):
        return "On" if value else "Off"
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return f"{value:.3f}".rstrip("0").rstrip(".")
    if value is None:
        return ""
    text = str(value).replace("\r", " ").replace("\n", " ")
    return text[:160]


def _on_state(value: Any) -> Optional[bool]:
    if isinstance(value, bool):
        return value
    if value is None:
        return None
    text = str(value).strip().lower()
    if text in ("1", "on", "true", "yes", "open", "enable", "enabled"):
        return True
    if text in ("0", "off", "false", "no", "close", "closed", "disable", "disabled"):
        return False
    return None


class _PhoneHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "OffGridPhone"
    sys_version = ""

    def log_message(self, fmt: str, *args: Any) -> None:  # keep pairing codes quiet
        return

    def do_GET(self) -> None:
        self.server.gateway.handle_get(self)  # type: ignore[attr-defined]

    def do_POST(self) -> None:
        self.server.gateway.handle_post(self)  # type: ignore[attr-defined]

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Allow", "GET, POST, OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()
