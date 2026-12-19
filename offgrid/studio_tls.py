"""Optional HTTPS for the local OffGrid Studio hub.

The Studio hub normally listens on plain HTTP on a private LAN.  This module
adds an opt-in local TLS certificate so the access key, session cookie and chat
text are encrypted on Wi-Fi.  It also lets browsers treat the hub as a secure
context, which enables the microphone, screen wake lock and installable-page
features that plain HTTP blocks.

The certificate is self-signed and created with the system ``openssl`` command.
The private key stays in ``<root>/.offgrid/studio-tls`` with owner-only
permissions and is never written to metadata or sent by an API.  Browsers still
show their normal self-signed certificate warning; the user can compare the
SHA-256 fingerprint printed by the hub with the browser's certificate details.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import math
import os
import re
import shutil
import socket
import ssl
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional, Sequence, Tuple, Union

from . import private
from .path_safety import is_link_like

TLS_DIRECTORY = ".offgrid/studio-tls"
TLS_CERT_NAME = "studio.crt"
TLS_KEY_NAME = "studio.key"
TLS_META_NAME = "studio.json"
CERT_DAYS = 365
RENEW_BEFORE_DAYS = 30
META_VERSION = 1

CERTIFICATE_WARNING_GUIDANCE = (
    "The browser will show a certificate warning because this is a local "
    "self-signed certificate. Compare the SHA-256 fingerprint shown by the hub "
    "with the browser certificate details before you continue."
)
SECURE_CONTEXT_FEATURES = (
    "microphone",
    "screen wake lock",
    "installable page",
)
HTTPS_GUIDANCE = (
    "HTTPS protects the access key, session cookie and chat text on the local "
    "network. It also enables the microphone, screen wake lock and installable "
    "page features that browsers block on plain HTTP. " + CERTIFICATE_WARNING_GUIDANCE
)

_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$"
)


class StudioTlsError(Exception):
    """HTTPS could not be prepared, with a reason a person can act on."""


@dataclass(frozen=True)
class TLSCertificate:
    """Paths and public details of the Studio hub certificate."""

    certificate: Path
    key: Path
    fingerprint: str
    address: str
    sans: Tuple[str, ...] = ()
    created: float = 0.0
    reused: bool = False

    @property
    def url_host(self) -> str:
        """Return the address formatted for a URL authority."""

        return format_url_host(self.address)

    @property
    def scheme(self) -> str:
        return "https"

    @property
    def url_scheme(self) -> str:
        return "https"

    @property
    def hosts(self) -> Tuple[str, ...]:
        """Alias for the certificate's subject alternative names."""

        return self.sans


def format_url_host(address: str) -> str:
    """Bracket an IPv6 literal so it can be placed in a URL."""

    host = str(address or "").strip()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    return f"[{host}]" if ":" in host else host


def fingerprint_pem(pem_bytes: Union[bytes, str]) -> str:
    """Return the SHA-256 fingerprint of a PEM certificate as colon-hex."""

    if isinstance(pem_bytes, bytes):
        try:
            text = pem_bytes.decode("ascii")
        except UnicodeDecodeError as exc:
            raise StudioTlsError("The Studio TLS certificate is not valid PEM text.") from exc
    else:
        text = str(pem_bytes)
    try:
        der = ssl.PEM_cert_to_DER_cert(text)
    except (ValueError, ssl.SSLError) as exc:
        raise StudioTlsError("The Studio TLS certificate is not valid PEM text.") from exc
    digest = hashlib.sha256(der).hexdigest().upper()
    return ":".join(digest[index : index + 2] for index in range(0, len(digest), 2))


def fingerprint_hex(pem_bytes: Union[bytes, str]) -> str:
    """Return the SHA-256 fingerprint without separators (lowercase hex)."""

    return fingerprint_pem(pem_bytes).replace(":", "").lower()


def fingerprint_file(path: Path) -> str:
    """Read a PEM certificate file and return its SHA-256 fingerprint."""

    try:
        return fingerprint_pem(Path(path).read_bytes())
    except OSError as exc:
        raise StudioTlsError(f"The Studio TLS certificate could not be read: {exc}") from exc


def _detect_lan_address() -> str:
    """Best-effort private LAN address, falling back to loopback."""

    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(("10.255.255.255", 1))
            address = sock.getsockname()[0]
        finally:
            sock.close()
        if address:
            return str(ipaddress.ip_address(address))
    except (OSError, ValueError):
        pass
    return "127.0.0.1"


def _normalize_address(value: Any) -> str:
    text = str(value or "").strip()
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    if not text:
        text = _detect_lan_address()
    if text.lower() == "localhost":
        return "127.0.0.1"
    try:
        address = ipaddress.ip_address(text)
    except ValueError as exc:
        raise StudioTlsError(
            "The Studio HTTPS address must be a private LAN or loopback IP address."
        ) from exc
    if address.is_unspecified or address.is_multicast:
        raise StudioTlsError(
            "The Studio HTTPS address must be a private LAN or loopback IP address, "
            "not an unspecified or multicast address."
        )
    if not (address.is_loopback or address.is_link_local or address.is_private):
        raise StudioTlsError(
            "HTTPS is for the local Studio hub. Use a private LAN or loopback "
            "address, not a public IP address."
        )
    return str(address)


def _normalize_extra_host(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        raise StudioTlsError("An extra HTTPS host name cannot be empty.")
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        host = text.rstrip(".").lower()
        if not _HOSTNAME_RE.fullmatch(host):
            raise StudioTlsError(
                f"The extra HTTPS host {text!r} is not a valid IP address or local host name."
            )
        return f"DNS:{host}"
    if address.is_unspecified or address.is_multicast:
        raise StudioTlsError(
            f"The extra HTTPS host {text!r} cannot be an unspecified or multicast address."
        )
    return f"IP:{address}"


def _subject_alt_names(address: str, extra_hosts: Sequence[str] = ()) -> Tuple[str, ...]:
    if isinstance(extra_hosts, str):
        extra_hosts = [extra_hosts]
    candidates = [f"IP:{address}", "DNS:localhost", "IP:127.0.0.1", "IP:::1"]
    candidates.extend(_normalize_extra_host(host) for host in extra_hosts)
    seen = set()
    result = []
    for item in candidates:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return tuple(result)


def _tls_directory(root: Path) -> Path:
    root = Path(root).expanduser()
    offgrid_dir = root / ".offgrid"
    if is_link_like(offgrid_dir):
        raise StudioTlsError(
            "The .offgrid folder is a symbolic link; remove it and try again."
        )
    if offgrid_dir.exists() and not offgrid_dir.is_dir():
        raise StudioTlsError(
            "The .offgrid path is not a folder; move it and try again."
        )
    try:
        private.ensure_private_dir(offgrid_dir)
    except OSError as exc:
        raise StudioTlsError(
            f"OffGrid could not create its private state folder: {exc}"
        ) from exc
    directory = root / TLS_DIRECTORY
    if is_link_like(directory):
        raise StudioTlsError(
            "The Studio TLS folder is a symbolic link; remove it and try again."
        )
    if directory.exists() and not directory.is_dir():
        raise StudioTlsError(
            "The Studio TLS path is not a folder; remove it and try again."
        )
    try:
        private.ensure_private_dir(directory)
    except OSError as exc:
        raise StudioTlsError(
            f"OffGrid could not create its Studio TLS folder: {exc}"
        ) from exc
    return directory


def _check_tls_paths(certificate: Path, key: Path, meta_path: Path) -> None:
    for path in (certificate, key, meta_path):
        if is_link_like(path):
            raise StudioTlsError(
                "A Studio TLS file is a symbolic link; remove it and try again."
            )
        if path.exists() and not path.is_file():
            raise StudioTlsError(
                f"The Studio TLS path is not a file: {path}. Remove it and try again."
            )


def _require_owner_only_key(key: Path) -> None:
    """Fail closed if a private TLS key is readable by another local user."""

    private.harden_file(key)
    if os.name != "posix":
        return
    try:
        mode = key.stat().st_mode & 0o777
    except OSError as exc:
        raise StudioTlsError(f"The Studio TLS key could not be checked: {exc}") from exc
    if mode & 0o077:
        raise StudioTlsError(
            "The Studio TLS key is not private. Run: chmod 600 " + str(key)
        )


def _certificate_context(certificate: Path, key: Path) -> ssl.SSLContext:
    """Load a hardened server context without starting a server."""

    _require_owner_only_key(key)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.options |= getattr(ssl, "OP_NO_COMPRESSION", 0)
    context.options |= getattr(ssl, "OP_NO_RENEGOTIATION", 0)
    try:
        context.load_cert_chain(str(certificate), str(key))
    except (OSError, ssl.SSLError) as exc:
        raise StudioTlsError(
            f"The Studio TLS certificate could not be loaded: {exc}"
        ) from exc
    return context


def _coerce_paths(cert_obj: Any) -> Tuple[Path, Path]:
    if isinstance(cert_obj, TLSCertificate):
        return Path(cert_obj.certificate), Path(cert_obj.key)
    if isinstance(cert_obj, (tuple, list)) and len(cert_obj) == 2:
        return Path(cert_obj[0]), Path(cert_obj[1])
    certificate = getattr(cert_obj, "certificate", None)
    key = getattr(cert_obj, "key", None)
    if certificate is not None and key is not None:
        return Path(certificate), Path(key)
    raise StudioTlsError("Pass a TLSCertificate or a (certificate, key) pair.")


def server_ssl_context(cert_obj: Any) -> ssl.SSLContext:
    """Return a hardened TLS server context for a Studio certificate."""

    certificate, key = _coerce_paths(cert_obj)
    for path in (certificate, key):
        if is_link_like(path):
            raise StudioTlsError(
                "A Studio TLS file is a symbolic link; remove it and try again."
            )
    if not certificate.is_file() or not key.is_file():
        raise StudioTlsError(
            "The Studio TLS certificate or key is missing; run the HTTPS setup again."
        )
    return _certificate_context(certificate, key)


def wrap_socket(server: Any, cert_obj: Any) -> Any:
    """Wrap an HTTP server's listening socket with TLS and mark it HTTPS."""

    context = server_ssl_context(cert_obj)
    try:
        server.socket = context.wrap_socket(server.socket, server_side=True)
    except (OSError, ssl.SSLError) as exc:
        raise StudioTlsError(f"The Studio TLS socket could not be wrapped: {exc}") from exc
    server.url_scheme = "https"
    return server


def _openssl_config(address: str, sans: Sequence[str]) -> str:
    common_name = address if len(address) <= 64 else "OffGrid Studio"
    ip_entries = []
    dns_entries = []
    for item in sans:
        kind, _, value = item.partition(":")
        if kind == "IP":
            ip_entries.append(value)
        elif kind == "DNS":
            dns_entries.append(value)
    lines = [
        "[req]",
        "prompt = no",
        "distinguished_name = dn",
        "x509_extensions = v3",
        "[dn]",
        f"CN = {common_name}",
        "[v3]",
        "subjectAltName = @alt_names",
        "basicConstraints = critical, CA:FALSE",
        "keyUsage = critical, digitalSignature, keyEncipherment",
        "extendedKeyUsage = serverAuth",
        "[alt_names]",
    ]
    for index, value in enumerate(ip_entries, start=1):
        lines.append(f"IP.{index} = {value}")
    for index, value in enumerate(dns_entries, start=1):
        lines.append(f"DNS.{index} = {value}")
    return "\n".join(lines) + "\n"


def _metadata(
    address: str, sans: Sequence[str], created: float, fingerprint: str
) -> dict:
    return {
        "version": META_VERSION,
        "address": address,
        "sans": list(sans),
        "created": created,
        "days": CERT_DAYS,
        "fingerprint": fingerprint,
    }


def _reuse_existing(
    certificate: Path,
    key: Path,
    meta_path: Path,
    address: str,
    sans: Sequence[str],
) -> Optional[TLSCertificate]:
    if not (certificate.is_file() and key.is_file() and meta_path.is_file()):
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if not isinstance(meta, dict) or meta.get("version") != META_VERSION:
            return None
        if meta.get("address") != address:
            return None
        stored_sans = meta.get("sans")
        if not isinstance(stored_sans, list) or set(stored_sans) != set(sans):
            return None
        created = float(meta.get("created") or 0)
        if not math.isfinite(created):
            return None
        age = time.time() - created
        if age < -300 or age >= (CERT_DAYS - RENEW_BEFORE_DAYS) * 86400:
            return None
        for path in (certificate, meta_path):
            private.harden_file(path)
        _require_owner_only_key(key)
        _certificate_context(certificate, key)
        fingerprint = fingerprint_file(certificate)
        if meta.get("fingerprint") != fingerprint:
            return None
        return TLSCertificate(
            certificate=certificate,
            key=key,
            fingerprint=fingerprint,
            address=address,
            sans=tuple(sans),
            created=created,
            reused=True,
        )
    except (OSError, ValueError, TypeError, ssl.SSLError, StudioTlsError):
        return None


def ensure_studio_certificate(
    root: Path,
    address: str = "",
    extra_hosts: Sequence[str] = (),
) -> TLSCertificate:
    """Create or reuse a private self-signed certificate for Studio HTTPS.

    The certificate covers the given private LAN or loopback address, localhost,
    loopback addresses and any extra hosts.  A valid certificate is reused when
    the address and subject alternative names are unchanged; a changed address
    or host list creates a new certificate.
    """

    host = _normalize_address(address)
    sans = _subject_alt_names(host, extra_hosts)
    directory = _tls_directory(root)
    certificate = directory / TLS_CERT_NAME
    key = directory / TLS_KEY_NAME
    meta_path = directory / TLS_META_NAME
    _check_tls_paths(certificate, key, meta_path)

    reused = _reuse_existing(certificate, key, meta_path, host, sans)
    if reused is not None:
        return reused

    openssl = shutil.which("openssl")
    if not openssl:
        raise StudioTlsError(
            "Studio HTTPS needs a local certificate, but openssl is not installed. "
            "Install openssl (for example: pkg install openssl) and try again."
        )

    temporary_dir: Optional[Path] = None
    try:
        temporary_dir = Path(
            tempfile.mkdtemp(prefix=".studio-tls-", dir=str(directory))
        )
        config = temporary_dir / "openssl.cnf"
        temp_key = temporary_dir / TLS_KEY_NAME
        temp_cert = temporary_dir / TLS_CERT_NAME
        private.write_private_text(config, _openssl_config(host, sans))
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
                    str(CERT_DAYS),
                    "-nodes",
                    "-keyout",
                    str(temp_key),
                    "-out",
                    str(temp_cert),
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
            raise StudioTlsError(
                f"The Studio TLS certificate could not be created: {exc}"
            ) from exc
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "unknown error").strip()
            raise StudioTlsError(
                "OpenSSL could not create the Studio TLS certificate: "
                + detail[-300:]
            )
        private.harden_file(temp_key)
        private.harden_file(temp_cert)
        _certificate_context(temp_cert, temp_key)
        fingerprint = fingerprint_file(temp_cert)
        created = time.time()

        _check_tls_paths(certificate, key, meta_path)
        for source, target in ((temp_key, key), (temp_cert, certificate)):
            if is_link_like(target):
                raise StudioTlsError(
                    "A Studio TLS file is a symbolic link; remove it and try again."
                )
            os.replace(source, target)
            private.harden_file(target)
        private.write_private_text(
            meta_path,
            json.dumps(_metadata(host, sans, created, fingerprint), indent=2) + "\n",
        )
        _require_owner_only_key(key)
        _certificate_context(certificate, key)
    except StudioTlsError:
        raise
    except OSError as exc:
        raise StudioTlsError(
            f"The Studio TLS files could not be written: {exc}"
        ) from exc
    finally:
        if temporary_dir is not None:
            shutil.rmtree(temporary_dir, ignore_errors=True)

    return TLSCertificate(
        certificate=certificate,
        key=key,
        fingerprint=fingerprint,
        address=host,
        sans=tuple(sans),
        created=created,
        reused=False,
    )
