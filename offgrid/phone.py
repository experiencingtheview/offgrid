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

import functools
import hashlib
import hmac
import html
import ipaddress
import json
import os
import secrets
import shutil
import socket
import ssl
import struct
import subprocess
import tempfile
import threading
import time
import urllib.parse
import zlib
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import ar
from . import i18n
from . import phrasebook
from . import private
from ._qrcodegen import QrCode
from .companion_apps import ChecklistError, ChecklistStore
from .companion_link import (
    CompanionLinkError,
    TUNNEL_IPS,
    TUNNEL_SUBNET,
    parse_pairing_qr,
    refuses_personal_phone_action,
)
from .devices import DeviceError, DeviceManager
from .http_servers import OffGridHTTPServer
from .field_mode import (
    CARD_DISCLAIMER,
    FieldModeError,
    card_plain_text,
    checklist_plain_text,
    emergency_cards,
    field_checklists,
)
from .phone_companion import CompanionError, PhoneCompanion, PRIVACY_NOTE

PHONE_DIR = Path(__file__).resolve().parent / "web" / "phone"
DEFAULT_PORT = 8790
SECURE_PORT = 8791
TLS_DIRECTORY = ".offgrid/phone-tls"
TLS_CERT_NAME = "phone.crt"
TLS_KEY_NAME = "phone.key"
TLS_META_NAME = "phone.json"
PAIR_TTL = 10 * 60
SECURE_TICKET_TTL = 5 * 60
SESSION_TTL = 30 * 24 * 60 * 60
MAX_SESSIONS = 8
MAX_BODY = 8192
COOKIE_NAME = "offgrid_phone"
SAFE_CONTROL_KINDS = ("light", "switch", "fan")
FIELD_ASSET_VERSION = "2026-12-31.2"
FIELD_CACHE_NAME = "offgrid-phone-v4"
FIELD_INSTALL_NOTE = (
    "Install needs HTTPS or localhost. On an open LAN HTTP link, "
    "use Add to Home Screen instead."
)
FIELD_PAIRING_TEST = (
    "After pairing, the Field page loads /phone/api/field and shows a "
    "pairing test result."
)
COMPANION_PAIRING_TEST = (
    "After pairing, the Companion page loads /phone/api/companion and shows "
    "alerts, the nightly report and the phone app checklist."
)
COMPANION_INSTALL_NOTE = (
    "Install needs HTTPS or localhost. On an open LAN HTTP link, use Add to "
    "Home Screen instead. The companion works offline on the home Wi-Fi after "
    "the first load."
)
DEFAULT_CSP = (
    "default-src 'self'; style-src 'self'; script-src 'self'; "
    "img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; "
    "manifest-src 'self'; base-uri 'none'; form-action 'self'; "
    "frame-ancestors 'none'"
)

COMPANION_CSP = DEFAULT_CSP.replace(
    "connect-src 'self';",
    "connect-src 'self' https: http://127.0.0.1:*;",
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


def _is_loopback_client(address: Any) -> bool:
    """Return True only for a loopback client address (desktop-only pages)."""
    raw = str(address or "").split("%", 1)[0]
    try:
        ip = ipaddress.ip_address(raw)
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    return bool(ip.is_loopback)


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


@functools.lru_cache(maxsize=4)
def phone_icon_png(size: int) -> bytes:
    """Draw a tiny local app icon so the PWA has real PNG install icons.

    The bytes are cached per size because the 512x512 draw is slow in pure
    Python and the icon request repeats for each new phone or browser profile.
    """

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
        if self.path.is_symlink() or not self.path.is_file():
            # Never chmod or parse a path that a workspace can point elsewhere.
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


def _tls_directory(root: Path) -> Path:
    directory = Path(root) / TLS_DIRECTORY
    try:
        if directory.is_symlink():
            raise PhoneError(
                "The phone TLS folder is a symbolic link; remove it and try again.", 500
            )
        directory.mkdir(parents=True, exist_ok=True)
        directory.chmod(0o700)
    except OSError as exc:
        raise PhoneError(f"OffGrid could not create its phone TLS folder: {exc}", 500) from exc
    return directory


def _require_owner_only_key(key: Path) -> None:
    """Fail closed if a private TLS key is readable by another local user."""

    private.harden_file(key)
    if os.name != "posix":
        return
    try:
        mode = key.stat().st_mode & 0o777
    except OSError as exc:
        raise PhoneError(f"The local TLS key could not be checked: {exc}", 500) from exc
    if mode & 0o077:
        raise PhoneError(
            "The local TLS key is not private. Run: chmod 600 " + str(key), 500
        )


def _certificate_context(certificate: Path, key: Path) -> ssl.SSLContext:
    """Load a hardened certificate context without starting a server."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    # The phone session cookie and the one-time ticket travel over this socket.
    # Disable TLS compression and renegotiation where the interpreter supports
    # them; the defaults are already modern, so this is defence in depth.
    context.options |= getattr(ssl, "OP_NO_COMPRESSION", 0)
    context.options |= getattr(ssl, "OP_NO_RENEGOTIATION", 0)
    context.load_cert_chain(str(certificate), str(key))
    return context


def _url_host(host: str) -> str:
    """Bracket an IPv6 literal so it can be placed in a URL."""
    return f"[{host}]" if ":" in host and not host.startswith("[") else host


def _private_lan_address(value: str) -> str:
    try:
        address = ipaddress.ip_address(str(value or "").strip())
    except ValueError as exc:
        raise PhoneError("The local phone address is not a valid IP address.", 500) from exc
    if address.is_unspecified or address.is_multicast:
        raise PhoneError("Secure phone access is limited to a private LAN address.", 400)
    if address.is_loopback or address.is_link_local:
        return str(address)
    if address.is_reserved or not address.is_private:
        raise PhoneError("Secure phone access is limited to a private LAN address.", 400)
    return str(address)


def ensure_phone_certificate(root: Path, address: str) -> Tuple[Path, Path]:
    """Create or reuse a private self-signed certificate for the phone LAN IP.

    This is opt-in for camera access.  The browser still shows its normal
    self-signed certificate warning; the user must accept it before the camera
    can be requested.  The key and certificate stay inside the private
    ``.offgrid`` folder and are never sent to a browser by the API.
    """
    host = _private_lan_address(address)
    directory = _tls_directory(root)
    certificate = directory / TLS_CERT_NAME
    key = directory / TLS_KEY_NAME
    meta_path = directory / TLS_META_NAME
    for path in (certificate, key, meta_path):
        if path.is_symlink():
            raise PhoneError(
                "A phone TLS file is a symbolic link; remove it and try again.", 500
            )
    if certificate.is_file() and key.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            created = float(meta.get("created") or 0)
            if (
                meta.get("address") == host
                and time.time() - created < 25 * 24 * 60 * 60
            ):
                # Repair permissions left by an older version before loading.
                for path in (certificate, meta_path):
                    private.harden_file(path)
                _require_owner_only_key(key)
                _certificate_context(certificate, key)
                return certificate, key
        except (OSError, ValueError, TypeError, ssl.SSLError):
            pass

    openssl = shutil.which("openssl")
    if not openssl:
        raise PhoneError(
            "Live camera needs a local HTTPS certificate, but openssl is not installed. "
            "Use Take snapshot instead, or install openssl and try again.",
            503,
        )
    config = directory / "openssl.cnf"
    if config.is_symlink():
        raise PhoneError(
            "The phone TLS configuration is a symbolic link; remove it and try again.", 500
        )
    try:
        private.write_private_text(
            config,
            "[req]\n"
            "prompt = no\n"
            "distinguished_name = dn\n"
            "x509_extensions = v3\n"
            "[dn]\n"
            f"CN = {host}\n"
            "[v3]\n"
            f"subjectAltName = IP:{host}, DNS:localhost, IP:127.0.0.1\n"
            "basicConstraints = CA:FALSE\n"
            "keyUsage = digitalSignature, keyEncipherment\n"
            "extendedKeyUsage = serverAuth\n",
        )
    except OSError as exc:
        raise PhoneError(f"The local TLS configuration could not be written: {exc}", 500) from exc
    try:
        completed = subprocess.run(
            [
                openssl,
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-sha256",
                "-days",
                "30",
                "-nodes",
                "-keyout",
                str(key),
                "-out",
                str(certificate),
                "-config",
                str(config),
                "-extensions",
                "v3",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise PhoneError(f"The local phone certificate could not be created: {exc}", 500) from exc
    if completed.returncode != 0:
        raise PhoneError(
            "OpenSSL could not create the local phone certificate: "
            + (completed.stderr or completed.stdout or "unknown error")[-200:].strip(),
            500,
        )
    try:
        _require_owner_only_key(key)
        private.harden_file(certificate)
        private.harden_file(config)
        _certificate_context(certificate, key)
        private.write_private_text(
            meta_path,
            json.dumps({"address": host, "created": time.time()}, indent=2) + "\n",
        )
    except (OSError, ssl.SSLError) as exc:
        raise PhoneError(f"The local phone certificate could not be used: {exc}", 500) from exc
    return certificate, key


class PhoneGateway:
    """The small LAN server behind the phone page."""

    def __init__(
        self,
        workspace: Path,
        config: Any = None,
        port: int = DEFAULT_PORT,
        bind_host: str = "0.0.0.0",
        address: Optional[str] = None,
        secure_port: int = SECURE_PORT,
    ) -> None:
        self.root = Path(workspace).expanduser().resolve()
        self.config = config
        self.bind_host = bind_host
        self._port = int(port)
        self._fixed_address = address is not None
        self.address = str(address or detect_lan_address()).strip()
        self._server: Optional[OffGridHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._secure_server: Optional[OffGridHTTPServer] = None
        self._secure_thread: Optional[threading.Thread] = None
        self._secure_port = int(secure_port or 0)
        self._secure_code = ""
        self._secure_expires = 0.0
        self._secure_lock = threading.Lock()
        self._lock = threading.RLock()
        self._manager_lock = threading.Lock()
        self._manager: Optional[DeviceManager] = None
        self._manager_stamp: Optional[Tuple[int, int]] = None
        self._ar_lock = threading.Lock()
        self._ar_cache: Optional[Tuple[float, Dict[str, Any]]] = None
        self._pair_code = ""
        self._pair_expires = 0.0
        self._field_pair_code = ""
        self._field_pair_expires = 0.0
        self._companion_pair_code = ""
        self._companion_pair_expires = 0.0
        self._companion: Optional[PhoneCompanion] = None
        self._companion_apps: Optional[ChecklistStore] = None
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
        return f"http://{_url_host(self.address)}:{self.port}"

    @property
    def secure_running(self) -> bool:
        return self._secure_server is not None

    @property
    def secure_port(self) -> int:
        if self._secure_server is not None:
            return int(self._secure_server.server_address[1])
        return self._secure_port

    @property
    def secure_url_base(self) -> str:
        if not self.address or not self.secure_running:
            return ""
        return f"https://{_url_host(self.address)}:{self.secure_port}"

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
                httpd = OffGridHTTPServer(
                    (self.bind_host, self._port), _PhoneHandler
                )
            except OSError as exc:
                raise PhoneError(
                    f"Phone access could not start on port {self._port}: {exc}. "
                    "Close the program using that port and try again."
                ) from exc
            httpd.daemon_threads = True
            httpd.gateway = self  # type: ignore[attr-defined]
            from . import immune

            immune.protect(_PhoneHandler)
            immune.attach(httpd, self.root, "phone")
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
            self._field_pair_code = ""
            self._field_pair_expires = 0.0
            self._companion_pair_code = ""
            self._companion_pair_expires = 0.0
            secure_server = self._secure_server
            secure_thread = self._secure_thread
            self._secure_server = None
            self._secure_thread = None
            self._secure_code = ""
            self._secure_expires = 0.0
        for secure in (secure_server,):
            if secure is not None:
                try:
                    secure.shutdown()
                except Exception:
                    pass
                try:
                    secure.server_close()
                except Exception:
                    pass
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
        if secure_thread is not None and secure_thread is not threading.current_thread():
            secure_thread.join(timeout=2.0)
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
        with self._ar_lock:
            self._ar_cache = None

    def summary(self) -> Dict[str, Any]:
        with self._lock:
            pairing = self._pairing_locked()
            field_pairing = self._field_pairing_locked()
            companion_pairing = self._companion_pairing_locked()
            return {
                "available": True,
                "running": self._server is not None,
                "address": self.address,
                "port": self.port,
                "url": self.url_base if self.address else "",
                "paired": self.sessions.count(),
                "secure": {
                    "running": self._secure_server is not None,
                    "url": self.secure_url_base,
                    "port": self.secure_port,
                },
                "pairing": pairing,
                "expires_in": int(max(0, self._pair_expires - time.time()))
                if pairing
                else 0,
                "field": {
                    "url": f"{self.url_base}/phone/field/" if self.address else "",
                    "asset_version": FIELD_ASSET_VERSION,
                    "cache_version": FIELD_ASSET_VERSION,
                    "cache_name": FIELD_CACHE_NAME,
                    "install_note": FIELD_INSTALL_NOTE,
                    "pairing_test": FIELD_PAIRING_TEST,
                    "pairing": field_pairing,
                    "expires_in": int(
                        max(0, self._field_pair_expires - time.time())
                    )
                    if field_pairing
                    else 0,
                },
                "companion": {
                    "url": f"{self.url_base}/phone/companion/" if self.address else "",
                    "asset_version": FIELD_ASSET_VERSION,
                    "cache_version": FIELD_ASSET_VERSION,
                    "cache_name": FIELD_CACHE_NAME,
                    "install_note": COMPANION_INSTALL_NOTE,
                    "pairing_test": COMPANION_PAIRING_TEST,
                    "privacy": PRIVACY_NOTE,
                    "pairing": companion_pairing,
                    "expires_in": int(
                        max(0, self._companion_pair_expires - time.time())
                    )
                    if companion_pairing
                    else 0,
                    "link": self._companion_backend().link_status(),
                },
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

    def _field_pairing_locked(self) -> Optional[Dict[str, Any]]:
        if not self._field_pair_code:
            return None
        remaining = int(self._field_pair_expires - time.time())
        if remaining <= 0:
            self._field_pair_code = ""
            self._field_pair_expires = 0.0
            return None
        code = urllib.parse.quote(self._field_pair_code, safe="")
        url = f"{self.url_base}/phone/pair/field?code={code}"
        return {
            "url": url,
            "qr_svg": qr_svg(url),
            "field_url": f"{self.url_base}/phone/field/",
            "api_url": "/phone/api/field",
            "expires_at": int(self._field_pair_expires),
            "expires_in": remaining,
            "address": self.address,
            "port": self.port,
            "install_note": FIELD_INSTALL_NOTE,
            "pairing_test": FIELD_PAIRING_TEST,
        }

    def _companion_pairing_locked(self) -> Optional[Dict[str, Any]]:
        if not self._companion_pair_code:
            return None
        remaining = int(self._companion_pair_expires - time.time())
        if remaining <= 0:
            self._companion_pair_code = ""
            self._companion_pair_expires = 0.0
            return None
        code = urllib.parse.quote(self._companion_pair_code, safe="")
        url = f"{self.url_base}/phone/pair/companion?code={code}"
        return {
            "url": url,
            "qr_svg": qr_svg(url),
            "companion_url": f"{self.url_base}/phone/companion/",
            "api_url": "/phone/api/companion",
            "expires_at": int(self._companion_pair_expires),
            "expires_in": remaining,
            "address": self.address,
            "port": self.port,
            "install_note": COMPANION_INSTALL_NOTE,
            "pairing_test": COMPANION_PAIRING_TEST,
            "privacy": PRIVACY_NOTE,
        }

    def _secure_ticket_locked(self) -> str:
        if not self.secure_running or not self.address:
            raise PhoneError("Secure phone access is not running.", 503)
        self._secure_code = secrets.token_urlsafe(18)
        self._secure_expires = time.time() + SECURE_TICKET_TTL
        code = urllib.parse.quote(self._secure_code, safe="")
        return f"{self.secure_url_base}/phone/secure?code={code}"

    def start_secure(self) -> str:
        """Start the opt-in HTTPS phone server and return a one-use entry URL."""
        if not self.address:
            raise PhoneError(
                "OffGrid could not find this computer's local network address.", 503
            )
        with self._secure_lock:
            if self._secure_server is None:
                certificate, key = ensure_phone_certificate(self.root, self.address)
                httpd = None
                try:
                    httpd = OffGridHTTPServer(
                        (self.bind_host, self._secure_port), _PhoneHandler
                    )
                    context = _certificate_context(certificate, key)
                    httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
                except (OSError, ssl.SSLError) as exc:
                    if httpd is not None:
                        try:
                            httpd.server_close()
                        except Exception:
                            pass
                    raise PhoneError(
                        f"Secure phone access could not start: {exc}", 503
                    ) from exc
                httpd.daemon_threads = True
                httpd.gateway = self  # type: ignore[attr-defined]
                from . import immune

                immune.protect(_PhoneHandler)
                immune.attach(httpd, self.root, "phone-secure")
                self._secure_server = httpd
                self._secure_port = int(httpd.server_address[1])
                self._secure_thread = threading.Thread(
                    target=httpd.serve_forever,
                    kwargs={"poll_interval": 0.5},
                    daemon=True,
                )
                self._secure_thread.start()
            return self._secure_ticket_locked()

    def claim_secure(self, code: Any) -> str:
        supplied = str(code or "").strip()
        with self._secure_lock:
            if not supplied or not self._secure_code:
                raise PhoneError("This secure-camera link is no longer valid.", 410)
            if self._secure_expires <= time.time():
                self._secure_code = ""
                self._secure_expires = 0.0
                raise PhoneError("This secure-camera link has expired. Try again.", 410)
            if not hmac.compare_digest(supplied, self._secure_code):
                raise PhoneError("That secure-camera link is not valid.", 403)
            self._secure_code = ""
            self._secure_expires = 0.0
        return self.sessions.create()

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

    def pair_field(self) -> Dict[str, Any]:
        """Create a one-time pairing link that opens the phone Field page."""
        if not self._fixed_address:
            self.address = detect_lan_address() or self.address
        self.start()
        with self._lock:
            self._field_pair_code = secrets.token_urlsafe(18)
            self._field_pair_expires = time.time() + PAIR_TTL
            pairing = self._field_pairing_locked()
            assert pairing is not None
            return pairing

    def claim_field(self, code: Any) -> str:
        supplied = str(code or "").strip()
        now = time.time()
        with self._lock:
            self._attempts = [value for value in self._attempts if now - value < 60]
            if len(self._attempts) >= 20:
                raise PhoneError("Too many pairing attempts. Wait a minute and try again.", 429)
            self._attempts.append(now)
            if not supplied:
                raise PhoneError("This Field pairing link is missing its code.", 400)
            if not self._field_pair_code:
                raise PhoneError(
                    "This Field pairing code was already used or replaced. Show a new code on the computer.",
                    410,
                )
            if self._field_pair_expires <= now:
                self._field_pair_code = ""
                self._field_pair_expires = 0.0
                raise PhoneError(
                    "This Field pairing code has expired. Show a new code on the computer.",
                    410,
                )
            if not hmac.compare_digest(supplied, self._field_pair_code):
                raise PhoneError("That Field pairing code is not valid.", 403)
            self._field_pair_code = ""
            self._field_pair_expires = 0.0
        return self.sessions.create()

    def pair_companion(self) -> Dict[str, Any]:
        """Create a one-time pairing link that opens the phone Companion page."""
        if not self._fixed_address:
            self.address = detect_lan_address() or self.address
        self.start()
        with self._lock:
            self._companion_pair_code = secrets.token_urlsafe(18)
            self._companion_pair_expires = time.time() + PAIR_TTL
            pairing = self._companion_pairing_locked()
            assert pairing is not None
            return pairing

    def claim_companion(self, code: Any) -> str:
        supplied = str(code or "").strip()
        now = time.time()
        with self._lock:
            self._attempts = [value for value in self._attempts if now - value < 60]
            if len(self._attempts) >= 20:
                raise PhoneError("Too many pairing attempts. Wait a minute and try again.", 429)
            self._attempts.append(now)
            if not supplied:
                raise PhoneError("This Companion pairing link is missing its code.", 400)
            if not self._companion_pair_code:
                raise PhoneError(
                    "This Companion pairing code was already used or replaced. "
                    "Show a new code on the computer.",
                    410,
                )
            if self._companion_pair_expires <= now:
                self._companion_pair_code = ""
                self._companion_pair_expires = 0.0
                raise PhoneError(
                    "This Companion pairing code has expired. Show a new code on the computer.",
                    410,
                )
            if not hmac.compare_digest(supplied, self._companion_pair_code):
                raise PhoneError("That Companion pairing code is not valid.", 403)
            self._companion_pair_code = ""
            self._companion_pair_expires = 0.0
        return self.sessions.create()

    # -- companion state -------------------------------------------------
    def _companion_backend(self) -> PhoneCompanion:
        if self._companion is None:
            self._companion = PhoneCompanion(
                self.root,
                self.config,
                apps=self._companion_apps_store(),
            )
        return self._companion

    def _companion_apps_store(self) -> ChecklistStore:
        if self._companion_apps is None:
            self._companion_apps = ChecklistStore(self.root)
        return self._companion_apps

    def companion_link(self) -> Any:
        """Return the shared CompanionLink backend for link routes."""
        return self._companion_backend().companion_link()

    def companion_push_relay(self) -> Dict[str, Any]:
        """Push sealed companion packets to the configured relay."""
        return self._companion_backend().push_relay()

    def pair_companion_link(self, relay_url: Any = None) -> Dict[str, Any]:
        """Create a link pairing code whose QR opens the companion with it."""
        if not self._fixed_address:
            self.address = detect_lan_address() or self.address
        self.start()
        result = dict(self.companion_link().create_pairing(relay_url=relay_url))
        qr_text = str(result.get("qr_text") or "")
        url = (
            f"{self.url_base}/phone/companion/?link="
            + urllib.parse.quote(qr_text, safe="")
        )
        result["pairing_url"] = url
        result["url"] = url
        result["pairing_qr_svg"] = qr_svg(url)
        result["qr_svg"] = result["pairing_qr_svg"]
        return result

    def companion_snapshot(self, platform: str = "android", online: bool = True) -> Dict[str, Any]:
        try:
            return self._companion_backend().snapshot(platform=platform, online=online)
        except (CompanionError, ChecklistError) as exc:
            raise PhoneError(str(exc), 400) from exc

    def companion_action(self, body: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(body, dict):
            raise PhoneError("Send a JSON object with an action.", 400)
        action = str(body.get("action") or "")
        if refuses_personal_phone_action(action):
            raise PhoneError(
                "OffGrid never locks or takes over your personal phone.", 403
            )
        companion = self._companion_backend()
        try:
            if action.startswith("panic_"):
                return companion.panic_action(body)
            if action == "mode":
                return companion.set_mode(body.get("value"))
            if action == "talk":
                return companion.talk(body.get("text"), control=self.control)
            if action == "ack":
                return companion.ack(body.get("id"))
            if action == "report":
                return companion.nightly_report(force=body.get("force", True))
            if action == "fallback":
                if "enabled" not in body:
                    raise PhoneError("Send enabled true or false.", 400)
                return companion.set_fallback(body.get("enabled"))
            if action == "run_fallback":
                return companion.queue_meshtastic_fallback()
            if action == "link_probe":
                if "lan_up" not in body or "relay_up" not in body:
                    raise PhoneError("Send lan_up and relay_up true or false.", 400)
                result = companion.update_link(body.get("lan_up"), body.get("relay_up"))
                out = dict(result)
                out["link"] = companion.link_status()
                return out
            if action == "relay_push":
                return companion.push_relay()
            if action == "link_alerts":
                return companion.queue_link_alerts()
            if action == "link_pair":
                qr_text = body.get("qr_text")
                if not isinstance(qr_text, str) or not qr_text.strip():
                    raise PhoneError("Paste or scan the offgrid-link code first.", 400)
                payload = parse_pairing_qr(qr_text)
                return companion.companion_link().claim_pairing(
                    payload["code"],
                    body.get("phone_public_key"),
                    body.get("label") or "Personal phone",
                )
        except CompanionError as exc:
            raise PhoneError(str(exc), 400) from exc
        except CompanionLinkError as exc:
            raise PhoneError(str(exc), 400) from exc
        except ChecklistError as exc:
            raise PhoneError(str(exc), 400) from exc
        raise PhoneError("Unknown companion action.", 400)

    def companion_apps_action(self, body: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(body, dict):
            raise PhoneError("Send a JSON object with an action.", 400)
        try:
            return self._companion_apps_store().apply_action("companion", body)
        except ChecklistError as exc:
            raise PhoneError(str(exc), 400) from exc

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
                "warnings": [_safe_text(item) for item in manager.warnings[:24]],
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
                        "name": _safe_text(point.name, 80),
                        "kind": _safe_text(point.kind, 40),
                        "unit": _safe_text(point.unit, 20),
                        "description": _safe_text(point.description, 160),
                        "writable": bool(point.writable),
                        "dangerous": bool(point.dangerous),
                        "ok": bool(reading and reading.ok),
                        "value": _display_value(reading.value) if reading and reading.ok else "",
                        "state": state,
                        "detail": _safe_text(reading.detail, 160) if reading else "",
                        "range": _safe_text(point.range_note(), 80),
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
                            "device": _safe_text(device.name, 80),
                            "point": _safe_text(point.name, 80),
                            "name": _safe_text(
                                point.description or point.name.replace("_", " ").title(),
                                160,
                            ),
                            "kind": _safe_text(point.kind, 40),
                            "state": state,
                            "available": bool(
                                reading and reading.ok and state is not None
                            ),
                        }
                    )
            devices.append(
                {
                    "name": _safe_text(device.name, 80),
                    "adapter": _safe_text(device.adapter, 40),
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
            "warnings": [_safe_text(item) for item in manager.warnings[:24]],
            "message": _safe_text(message, 300),
            "updated_at": int(time.time()),
        }

    def ar_snapshot(self) -> Dict[str, Any]:
        """Return the read-only field inventory, with a short cache."""
        now = time.monotonic()
        with self._ar_lock:
            cached = self._ar_cache
            if cached is not None and now - cached[0] < 5.0:
                return cached[1]
        try:
            manager = self._configured_manager()
            payload = ar.snapshot(
                self.root,
                manager,
                phone_address=self.address,
                phone_port=self.port,
            )
        except Exception as exc:  # noqa: BLE001 - browser gets a readable error
            raise PhoneError(
                "AR diagnostics could not be built: " + _safe_text(exc, 160), 503
            ) from exc
        with self._ar_lock:
            self._ar_cache = (now, payload)
        return payload

    def field_snapshot(self, lang: str = "en") -> Dict[str, Any]:
        """Return read-only field cards, checklists and phrasebook for the phone page."""
        locale = i18n.normalize_locale(lang)
        cards: List[Dict[str, Any]] = []
        checklists: List[Dict[str, Any]] = []
        try:
            for card in emergency_cards():
                card_id = str(card.get("id") or "")
                cards.append(
                    {
                        "id": card_id,
                        "title": _safe_text(card.get("title"), 160),
                        "intro": _safe_text(card.get("intro"), 300),
                        "text": card_plain_text(card_id),
                    }
                )
            # The phone snapshot has no saved-guide links, so skip the guide
            # folder scan on every Field request.
            for item in field_checklists():
                checklist_id = str(item.get("id") or "")
                checklists.append(
                    {
                        "id": checklist_id,
                        "title": _safe_text(item.get("title"), 160),
                        "summary": _safe_text(item.get("summary"), 300),
                        "text": checklist_plain_text(checklist_id),
                    }
                )
        except FieldModeError as exc:
            raise PhoneError("Field guidance could not be built: " + _safe_text(exc, 160), 503) from exc
        snapshot: Dict[str, Any] = {
            "ok": True,
            "app": "OffGrid Field",
            "cards": cards,
            "checklists": checklists,
            "disclaimer": CARD_DISCLAIMER,
            "asset_version": FIELD_ASSET_VERSION,
            "cache_version": FIELD_ASSET_VERSION,
            "cache_name": FIELD_CACHE_NAME,
            "install_note": FIELD_INSTALL_NOTE,
            "pairing_test": FIELD_PAIRING_TEST,
            "updated_at": int(time.time()),
            "locale": locale,
            "languages": i18n.locale_names(),
            "ui": i18n.ui_strings(locale),
            "phrasebook": phrasebook.payload(locale),
        }
        return i18n.localize_field_snapshot(snapshot, locale)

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
        control_result = result.as_dict()
        for key in ("value", "observed", "detail"):
            if isinstance(control_result.get(key), str):
                control_result[key] = _safe_text(control_result[key], 160)
        return {
            "ok": bool(result.ok),
            "control": control_result,
            "detail": _safe_text(result.detail, 160),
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
        if ip.is_unspecified or ip.is_multicast:
            return False
        if ip.is_loopback or ip.is_link_local:
            return True
        if ip.is_reserved:
            return False
        return bool(ip.is_private)

    @staticmethod
    def _host_name(value: str) -> str:
        raw = str(value or "").strip()
        if not raw or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
            return ""
        try:
            parsed = urllib.parse.urlsplit("//" + raw)
            parsed.port  # force validation of a malformed port
        except ValueError:
            return ""
        if (
            parsed.username
            or parsed.password
            or parsed.path
            or parsed.query
            or parsed.fragment
        ):
            return ""
        host = (parsed.hostname or "").lower().rstrip(".")
        return host

    def _host_allowed(self, handler: BaseHTTPRequestHandler) -> bool:
        """Reject DNS-rebinding hosts; the phone URL always contains an IP."""
        host = self._host_name(handler.headers.get("Host", ""))
        if not host:
            return False
        if host == "localhost":
            return True
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            return False
        mapped = getattr(address, "ipv4_mapped", None)
        if mapped is not None:
            address = mapped
        if address.is_loopback:
            return True
        if str(address) == TUNNEL_IPS["hub"]:
            client = getattr(handler, "client_address", ("", 0))[0]
            try:
                client_ip = ipaddress.ip_address(str(client).split("%", 1)[0])
            except ValueError:
                client_ip = None
            if client_ip is not None and client_ip in ipaddress.ip_network(TUNNEL_SUBNET):
                return True
        try:
            expected = ipaddress.ip_address(str(self.address or ""))
        except ValueError:
            return False
        mapped = getattr(expected, "ipv4_mapped", None)
        if mapped is not None:
            expected = mapped
        return address == expected

    def _same_origin(self, handler: BaseHTTPRequestHandler) -> bool:
        origin = handler.headers.get("Origin")
        if not origin:
            return True
        try:
            parsed = urllib.parse.urlsplit(origin)
        except ValueError:
            parsed = None
        origin_host = parsed.netloc.lower() if parsed is not None else ""
        host = handler.headers.get("Host", "").lower()
        if (
            parsed is not None
            and parsed.scheme.lower() in ("http", "https")
            and origin_host
            and origin_host == host
        ):
            return True
        # The request body, if any, was not consumed.  Do not let it become
        # the next request line on a keep-alive connection.
        handler.close_connection = True
        self._send_error(handler, 403, "cross-origin requests are not allowed")
        return False

    @staticmethod
    def _clean_path(value: str) -> str:
        path = urllib.parse.unquote(value or "/")
        if not path or any(ord(ch) < 32 or ord(ch) == 127 for ch in path):
            return ""
        return path

    def handle_get(self, handler: BaseHTTPRequestHandler) -> None:
        if not self._client_allowed(getattr(handler, "client_address", ("", 0))[0]):
            handler.close_connection = True
            self._send_error(handler, 403, "phone access is limited to this local network")
            return
        if not self._host_allowed(handler):
            handler.close_connection = True
            self._send_error(handler, 403, "unexpected Host header")
            return
        try:
            parsed = urllib.parse.urlparse(handler.path)
        except ValueError:
            handler.close_connection = True
            self._send_error(handler, 400, "invalid request path")
            return
        path = self._clean_path(parsed.path)
        if not path:
            handler.close_connection = True
            self._send_error(handler, 400, "invalid request path")
            return
        query = urllib.parse.parse_qs(parsed.query)
        if path == "/phone":
            self._redirect(handler, "/phone/")
            return
        if path in ("/phone/field-pair", "/phone/field-pair/"):
            client = getattr(handler, "client_address", ("", 0))[0]
            if not _is_loopback_client(client):
                handler.close_connection = True
                self._send_error(
                    handler, 403, "Field pairing is shown on the computer only"
                )
                return
            if path == "/phone/field-pair":
                self._redirect(handler, "/phone/field-pair/")
                return
            try:
                pairing = self.pair_field()
            except PhoneError as exc:
                self._send_error(handler, exc.status, str(exc))
                return
            self._send_field_pair_page(handler, pairing)
            return
        if path in ("/phone/companion-pair", "/phone/companion-pair/"):
            client = getattr(handler, "client_address", ("", 0))[0]
            if not _is_loopback_client(client):
                handler.close_connection = True
                self._send_error(
                    handler, 403, "Companion pairing is shown on the computer only"
                )
                return
            if path == "/phone/companion-pair":
                self._redirect(handler, "/phone/companion-pair/")
                return
            try:
                pairing = self.pair_companion()
            except PhoneError as exc:
                self._send_error(handler, exc.status, str(exc))
                return
            self._send_companion_pair_page(handler, pairing)
            return
        if path == "/phone/secure":
            try:
                token = self.claim_secure((query.get("code") or [""])[0])
            except PhoneError as exc:
                self._send_pair_error(handler, exc.status, str(exc))
                return
            self._redirect(handler, "/phone/ar/", cookie=token, secure=True)
            return
        if path == "/phone/ar":
            self._redirect(handler, "/phone/ar/")
            return
        if path == "/phone/field":
            self._redirect(handler, "/phone/field/")
            return
        if path == "/phone/companion":
            self._redirect(handler, "/phone/companion/")
            return
        if path == "/phone/pair/companion":
            try:
                token = self.claim_companion((query.get("code") or [""])[0])
            except PhoneError as exc:
                self._send_pair_error(handler, exc.status, str(exc))
                return
            self._redirect(handler, "/phone/companion/?paired=1", cookie=token)
            return
        if path == "/phone/pair/field":
            try:
                token = self.claim_field((query.get("code") or [""])[0])
            except PhoneError as exc:
                self._send_pair_error(handler, exc.status, str(exc))
                return
            self._redirect(handler, "/phone/field/?paired=1", cookie=token)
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
        if path in ("/phone/ar", "/phone/ar/", "/phone/ar/index.html"):
            self._serve_static(handler, "ar.html")
            return
        if path in ("/phone/ar.css", "/phone/ar.js"):
            self._serve_static(handler, path.rsplit("/", 1)[-1])
            return
        if path in ("/phone/field/", "/phone/field/index.html", "/phone/field/field.html"):
            self._serve_static(handler, "field.html")
            return
        if path in (
            "/phone/field/field.css",
            "/phone/field/field.js",
            "/phone/field/field-manifest.webmanifest",
            "/phone/field/manifest.webmanifest",
        ):
            name = path.rsplit("/", 1)[-1]
            if name == "manifest.webmanifest":
                name = "field-manifest.webmanifest"
            self._serve_static(handler, name)
            return
        if path in (
            "/phone/companion/",
            "/phone/companion/index.html",
            "/phone/companion/companion.html",
        ):
            self._serve_static(handler, "companion.html")
            return
        if path in (
            "/phone/companion/companion.css",
            "/phone/companion/companion.js",
            "/phone/companion/companion-link.js",
            "/phone/companion/companion-manifest.webmanifest",
            "/phone/companion/manifest.webmanifest",
        ):
            name = path.rsplit("/", 1)[-1]
            if name == "manifest.webmanifest":
                name = "companion-manifest.webmanifest"
            self._serve_static(handler, name)
            return
        if path == "/phone/icon-192.png":
            self._send(handler, 200, "image/png", phone_icon_png(192), cache="public, max-age=86400")
            return
        if path == "/phone/icon-512.png":
            self._send(handler, 200, "image/png", phone_icon_png(512), cache="public, max-age=86400")
            return
        if path.startswith("/phone/api/"):
            if path == "/phone/api/field-pair":
                client = getattr(handler, "client_address", ("", 0))[0]
                if not _is_loopback_client(client):
                    handler.close_connection = True
                    self._send_error(
                        handler, 403, "Field pairing is shown on the computer only"
                    )
                    return
                try:
                    pairing = self.pair_field()
                except PhoneError as exc:
                    self._send_error(handler, exc.status, str(exc))
                    return
                self._send_json(handler, 200, pairing)
                return
            if path == "/phone/api/companion-pair":
                client = getattr(handler, "client_address", ("", 0))[0]
                if not _is_loopback_client(client):
                    handler.close_connection = True
                    self._send_error(
                        handler, 403, "Companion pairing is shown on the computer only"
                    )
                    return
                try:
                    pairing = self.pair_companion()
                except PhoneError as exc:
                    self._send_error(handler, exc.status, str(exc))
                    return
                self._send_json(handler, 200, pairing)
                return
            if not self._authorized(handler):
                self._send_error(handler, 401, "pair this phone again from OffGrid Studio")
                return
            if path in ("/phone/api/home", "/phone/api/status"):
                try:
                    self._send_json(handler, 200, self.home_snapshot())
                except PhoneError as exc:
                    self._send_error(handler, exc.status, str(exc))
                return
            if path == "/phone/api/ar":
                try:
                    self._send_json(handler, 200, self.ar_snapshot())
                except PhoneError as exc:
                    self._send_error(handler, exc.status, str(exc))
                return
            if path == "/phone/api/field":
                try:
                    requested = (query.get("lang") or [""])[0]
                    self._send_json(handler, 200, self.field_snapshot(requested or "en"))
                except PhoneError as exc:
                    self._send_error(handler, exc.status, str(exc))
                return
            if path == "/phone/api/companion":
                platform = (query.get("platform") or ["android"])[0]
                online_raw = (query.get("online") or ["1"])[0].strip().lower()
                online = online_raw not in ("0", "false", "no", "off")
                try:
                    self._send_json(
                        handler, 200, self.companion_snapshot(platform, online)
                    )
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
            handler.close_connection = True
            self._send_error(handler, 403, "phone access is limited to this local network")
            return
        if not self._host_allowed(handler):
            handler.close_connection = True
            self._send_error(handler, 403, "unexpected Host header")
            return
        if not self._same_origin(handler):
            return
        try:
            parsed = urllib.parse.urlparse(handler.path)
        except ValueError:
            handler.close_connection = True
            self._send_error(handler, 400, "invalid request path")
            return
        path = self._clean_path(parsed.path)
        if not path:
            handler.close_connection = True
            self._send_error(handler, 400, "invalid request path")
            return
        if path not in (
            "/phone/api/control",
            "/phone/api/secure",
            "/phone/api/companion",
            "/phone/api/companion/apps",
        ):
            handler.close_connection = True
            self._send_error(handler, 404, "not found")
            return
        if not self._authorized(handler):
            handler.close_connection = True
            self._send_error(handler, 401, "pair this phone again from OffGrid Studio")
            return
        if path == "/phone/api/secure":
            # This route starts a server and has no JSON body.  Closing after
            # the response prevents an unread body becoming a second request.
            handler.close_connection = True
            try:
                url = self.start_secure()
            except PhoneError as exc:
                self._send_error(handler, exc.status, str(exc))
                return
            self._send_json(
                handler,
                200,
                {
                    "ok": True,
                    "url": url,
                    "note": "Accept the local certificate warning once, then allow camera access.",
                },
            )
            return
        body = self._read_json(handler)
        if body is None:
            return
        if path in ("/phone/api/companion", "/phone/api/companion/apps"):
            try:
                if path == "/phone/api/companion":
                    result = self.companion_action(body)
                else:
                    result = self.companion_apps_action(body)
            except PhoneError as exc:
                self._send_error(handler, exc.status, str(exc))
                return
            self._send_json(handler, 200, result)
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
        handler.send_header("Permissions-Policy", "camera=(self), microphone=()")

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

    def _send_field_pair_page(
        self, handler: BaseHTTPRequestHandler, pairing: Dict[str, Any]
    ) -> None:
        """Render the desktop-only Field pairing page with a fresh QR code."""
        url = html.escape(str(pairing.get("url") or ""), quote=True)
        field_url = html.escape(str(pairing.get("field_url") or ""), quote=True)
        install_note = html.escape(FIELD_INSTALL_NOTE)
        pairing_test = html.escape(FIELD_PAIRING_TEST)
        minutes = max(1, int(pairing.get("expires_in") or 0) // 60)
        qr = str(pairing.get("qr_svg") or "")
        body = (
            "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            "<title>Pair OffGrid Field · OffGrid</title></head>"
            "<body style=\"font:16px/1.5 system-ui,sans-serif;max-width:40rem;"
            "margin:6vh auto;padding:0 1.2rem;color:#e4e4e7;background:#101114\">"
            "<h1>Pair OffGrid Field</h1>"
            "<p>Show this page on your computer and scan the code with your phone "
            "camera. The phone must be on the same local Wi-Fi or Ethernet network.</p>"
            f"<div id=\"field-pair-qr\" style=\"display:inline-block;background:#fff;"
            f"padding:12px;border-radius:14px;line-height:0\">{qr}</div>"
            "<p>If the camera cannot scan the code, open this address on the phone:"
            f"<br><code id=\"field-pair-url\" style=\"overflow-wrap:anywhere\">{url}</code></p>"
            f"<p>This one-time code expires in about {minutes} minutes.</p>"
            "<h2>Pairing test</h2>"
            "<ol>"
            "<li>Scan the code. The phone opens OffGrid Field and pairs automatically.</li>"
            f"<li id=\"field-pair-test\">{pairing_test} A pass shows: "
            "<b>Pairing test passed</b>.</li>"
            "<li>If the test does not pass, return to this page for a new code and "
            "check that both devices use the same local network.</li>"
            "</ol>"
            f"<p id=\"field-pair-install-note\">{install_note}</p>"
            f"<p>Field page address: <code>{field_url}</code></p>"
            "<p><a style=\"color:#ff8a3d\" href=\"/phone/\">Open OffGrid Home</a></p>"
            "</body></html>"
        ).encode("utf-8")
        self._send(
            handler,
            200,
            "text/html; charset=utf-8",
            body,
            csp=(
                "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; "
                "form-action 'none'; frame-ancestors 'none'"
            ),
        )

    def _send_companion_pair_page(
        self, handler: BaseHTTPRequestHandler, pairing: Dict[str, Any]
    ) -> None:
        """Render the desktop-only Companion pairing page with a fresh QR code."""
        url = html.escape(str(pairing.get("url") or ""), quote=True)
        companion_url = html.escape(str(pairing.get("companion_url") or ""), quote=True)
        install_note = html.escape(COMPANION_INSTALL_NOTE)
        pairing_test = html.escape(COMPANION_PAIRING_TEST)
        privacy = html.escape(PRIVACY_NOTE)
        minutes = max(1, int(pairing.get("expires_in") or 0) // 60)
        qr = str(pairing.get("qr_svg") or "")
        body = (
            "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            "<title>Pair OffGrid Companion · OffGrid</title></head>"
            "<body style=\"font:16px/1.5 system-ui,sans-serif;max-width:40rem;"
            "margin:6vh auto;padding:0 1.2rem;color:#e4e4e7;background:#101114\">"
            "<h1>Pair OffGrid Companion</h1>"
            "<p>Show this page on your computer and scan the code with your main "
            "phone camera. The phone must be on the same local Wi-Fi or Ethernet "
            "network. No account and no cloud service are used.</p>"
            f"<div id=\"companion-pair-qr\" style=\"display:inline-block;background:#fff;"
            f"padding:12px;border-radius:14px;line-height:0\">{qr}</div>"
            "<p>If the camera cannot scan the code, open this address on the phone:"
            f"<br><code id=\"companion-pair-url\" style=\"overflow-wrap:anywhere\">{url}</code></p>"
            f"<p>This one-time code expires in about {minutes} minutes.</p>"
            "<h2>Pairing test</h2>"
            "<ol>"
            "<li>Scan the code. The phone opens OffGrid Companion and pairs automatically.</li>"
            f"<li id=\"companion-pair-test\">{pairing_test} A pass shows the "
            "<b>Paired</b> note on the Companion page.</li>"
            "<li>If the test does not pass, return to this page for a new code and "
            "check that both devices use the same local network.</li>"
            "</ol>"
            f"<p id=\"companion-pair-install-note\">{install_note}</p>"
            f"<p id=\"companion-pair-privacy\">{privacy}</p>"
            f"<p>Companion page address: <code>{companion_url}</code></p>"
            "<p><a style=\"color:#ff8a3d\" href=\"/phone/companion-pair/\">Show a new code</a></p>"
            "</body></html>"
        ).encode("utf-8")
        self._send(
            handler,
            200,
            "text/html; charset=utf-8",
            body,
            csp=(
                "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; "
                "form-action 'none'; frame-ancestors 'none'"
            ),
        )

    def _redirect(
        self,
        handler: BaseHTTPRequestHandler,
        location: str,
        cookie: str = "",
        secure: bool = False,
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
            if secure:
                jar[COOKIE_NAME]["secure"] = True
            handler.send_header("Set-Cookie", jar.output(header="").strip())
        handler.send_header("Content-Length", "0")
        handler.send_header("Cache-Control", "no-store")
        self._security_headers(handler)
        handler.end_headers()

    def _serve_static(self, handler: BaseHTTPRequestHandler, relative: str) -> None:
        try:
            candidate = (PHONE_DIR / relative).resolve()
            candidate.relative_to(PHONE_DIR)
        except (OSError, ValueError, RuntimeError):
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
        if candidate.name in ("field.js", "service-worker.js"):
            # FIELD_ASSET_VERSION and FIELD_CACHE_NAME in this module are the
            # one source for the Field page version and cache name.
            text = body.decode("utf-8")
            text = text.replace("__OFFGRID_FIELD_ASSET_VERSION__", FIELD_ASSET_VERSION)
            text = text.replace("__OFFGRID_FIELD_CACHE_NAME__", FIELD_CACHE_NAME)
            body = text.encode("utf-8")
        content_type = CONTENT_TYPES.get(
            candidate.suffix.lower(), "application/octet-stream"
        )
        cache = "no-cache" if candidate.suffix.lower() in (".html", ".js", ".css", ".webmanifest") else "public, max-age=3600"
        csp = COMPANION_CSP if relative.startswith("companion") else DEFAULT_CSP
        self._send(handler, 200, content_type, body, cache=cache, csp=csp)

    def _read_json(self, handler: BaseHTTPRequestHandler) -> Optional[Dict[str, Any]]:
        if handler.headers.get("Transfer-Encoding"):
            # Reject ambiguous framing before looking at Content-Length: a
            # chunked request may have neither a length nor a JSON body, and
            # any unread remainder must not become a second request.
            handler.close_connection = True
            self._send_error(handler, 400, "chunked request bodies are not supported")
            return None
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
        if len(raw) != length:
            handler.close_connection = True
            self._send_error(handler, 400, "request body ended early")
            return None
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            handler.close_connection = True
            self._send_error(handler, 400, "request body must be JSON")
            return None
        if not isinstance(body, dict):
            handler.close_connection = True
            self._send_error(handler, 400, "request body must be a JSON object")
            return None
        return body


def _safe_text(value: Any, limit: int = 240) -> str:
    """Bounded, control-free text without credentials for phone responses."""

    return ar._text(value, limit)


def _display_value(value: Any) -> str:
    if isinstance(value, bool):
        return "On" if value else "Off"
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return f"{value:.3f}".rstrip("0").rstrip(".")
    if value is None:
        return ""
    return _safe_text(value, 160)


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
    timeout = 20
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
