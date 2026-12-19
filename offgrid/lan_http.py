"""Private-LAN HTTP helpers with DNS pinning.

Validation resolves a host once and checks every address.  The same validated
addresses are then used for the real socket connection, so a second DNS lookup
cannot move the request to a public host.
"""

from __future__ import annotations

import errno
import http.client
import ipaddress
import socket
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, List, Optional, Tuple

_METADATA_ADDRESSES = frozenset(
    {"169.254.169.254", "100.100.100.200", "fd00:ec2::254"}
)


class LanHttpError(ValueError):
    """A private-LAN URL could not be pinned to a valid local address."""


@dataclass(frozen=True)
class LanAddress:
    family: int
    socktype: int
    proto: int
    sockaddr: Tuple[Any, ...]


@dataclass(frozen=True)
class ResolvedLanUrl:
    url: str
    scheme: str
    host: str
    port: int
    addresses: Tuple[LanAddress, ...]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every HTTP redirect."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


def is_lan_url(url: str) -> bool:
    """True for loopback, private ranges and `.local` names. Never public IPs."""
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
        # A LAN hostname (desk.local, thinkpad). Public DNS names are not peers.
        return host.endswith(".local") or "." not in host
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        address = mapped
    if str(address) in _METADATA_ADDRESSES:
        return False
    if address.is_unspecified or address.is_multicast:
        return False
    if address.is_reserved and not address.is_loopback:
        return False
    return address.is_private or address.is_loopback or address.is_link_local


def _validate_address(raw_address: Any) -> bool:
    try:
        text = str(raw_address).split("%", 1)[0]
        address = ipaddress.ip_address(text)
    except (IndexError, ValueError):
        return False
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        address = mapped
    if str(address) in _METADATA_ADDRESSES:
        return False
    if address.is_unspecified or address.is_multicast:
        return False
    if address.is_reserved and not address.is_loopback:
        return False
    return address.is_private or address.is_loopback or address.is_link_local


def resolve_lan_url(url: str) -> Optional[ResolvedLanUrl]:
    """Resolve *url* once and return pinned addresses, or ``None``."""
    if not isinstance(url, str) or not is_lan_url(url):
        return None
    try:
        parsed = urllib.parse.urlparse(url)
        host = parsed.hostname or ""
        port = (
            parsed.port
            if parsed.port is not None
            else (443 if parsed.scheme == "https" else 80)
        )
    except ValueError:
        return None
    if not host or not (1 <= port <= 65535):
        return None
    try:
        literal_address = ipaddress.ip_address(host)
    except ValueError:
        literal_address = None
    if literal_address is not None:
        if not _validate_address(host):
            return None
        if isinstance(literal_address, ipaddress.IPv6Address):
            sockaddr: Tuple[Any, ...] = (
                str(literal_address),
                port,
                0,
                0,
            )
            family = socket.AF_INET6
        else:
            sockaddr = (str(literal_address), port)
            family = socket.AF_INET
        return ResolvedLanUrl(
            url=url,
            scheme=parsed.scheme,
            host=host,
            port=port,
            addresses=(
                LanAddress(family, socket.SOCK_STREAM, socket.IPPROTO_TCP, sockaddr),
            ),
        )
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError, ValueError):
        return None
    addresses: List[LanAddress] = []
    seen = set()
    for info in infos or []:
        try:
            family, socktype, proto = int(info[0]), int(info[1]), int(info[2])
            sockaddr = tuple(info[4])
        except (IndexError, TypeError, ValueError):
            return None
        if not sockaddr or not _validate_address(sockaddr[0]):
            return None
        key = (family, socktype, proto, sockaddr)
        if key in seen:
            continue
        seen.add(key)
        addresses.append(LanAddress(family, socktype, proto, sockaddr))
    if not addresses:
        return None
    return ResolvedLanUrl(
        url=url,
        scheme=parsed.scheme,
        host=host,
        port=port,
        addresses=tuple(addresses),
    )


def resolves_to_lan(url: str) -> bool:
    """Resolve a LAN URL and require every address to stay on the local network."""
    return resolve_lan_url(url) is not None


def _connect_pinned(connection: Any, addresses: Tuple[LanAddress, ...]) -> socket.socket:
    timeout = connection.timeout
    finite_timeout: Optional[float] = None
    if timeout is not None and timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
        try:
            finite_timeout = float(timeout)
        except (TypeError, ValueError):
            finite_timeout = None
    deadline = None if finite_timeout is None else time.monotonic() + finite_timeout
    last_error: Optional[BaseException] = None
    for entry in addresses:
        remaining: Optional[float] = finite_timeout
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                last_error = socket.timeout("timed out")
                break
        sock = socket.socket(entry.family, entry.socktype, entry.proto)
        try:
            if remaining is not None:
                sock.settimeout(max(0.001, remaining))
            if connection.source_address:
                sock.bind(connection.source_address)
            sock.connect(entry.sockaddr)
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError as exc:
                if exc.errno != errno.ENOPROTOOPT:
                    raise
            return sock
        except OSError as exc:
            last_error = exc
            try:
                sock.close()
            except OSError:
                pass
    if last_error is not None:
        raise last_error
    raise OSError("no validated local address is available")


def _make_connection_class(base: type, addresses: Tuple[LanAddress, ...], tls: bool) -> type:
    class PinnedConnection(base):
        def connect(self) -> None:
            self.sock = _connect_pinned(self, addresses)
            try:
                if tls:
                    server_hostname = self._tunnel_host or self.host
                    self.sock = self._context.wrap_socket(
                        self.sock, server_hostname=server_hostname
                    )
                elif self._tunnel_host:
                    self._tunnel()
            except BaseException:
                try:
                    self.sock.close()
                except OSError:
                    pass
                self.sock = None
                raise

    PinnedConnection.__name__ = "Pinned%sConnection" % (
        "HTTPS" if tls else "HTTP"
    )
    return PinnedConnection


class _PinnedHTTPHandler(urllib.request.HTTPHandler):
    def __init__(self, addresses: Tuple[LanAddress, ...]) -> None:
        super().__init__()
        self._addresses = addresses

    def http_open(self, req: urllib.request.Request) -> Any:
        connection_class = _make_connection_class(
            http.client.HTTPConnection, self._addresses, False
        )
        return self.do_open(connection_class, req)


class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, addresses: Tuple[LanAddress, ...]) -> None:
        super().__init__()
        self._addresses = addresses

    def https_open(self, req: urllib.request.Request) -> Any:
        connection_class = _make_connection_class(
            http.client.HTTPSConnection, self._addresses, True
        )
        return self.do_open(connection_class, req, context=self._context)


def pinned_http_opener(target: Any) -> urllib.request.OpenerDirector:
    """Build an opener that connects only to the validated addresses."""
    if isinstance(target, str):
        resolved = resolve_lan_url(target)
        if resolved is None:
            raise LanHttpError(
                "URL does not resolve to a private local network address"
            )
    elif isinstance(target, ResolvedLanUrl):
        resolved = target
    else:
        raise LanHttpError("invalid resolved LAN target")
    return urllib.request.build_opener(
        _PinnedHTTPHandler(resolved.addresses),
        _PinnedHTTPSHandler(resolved.addresses),
        urllib.request.ProxyHandler({}),
        _NoRedirect(),
    )


__all__ = [
    "LanAddress",
    "LanHttpError",
    "ResolvedLanUrl",
    "is_lan_url",
    "pinned_http_opener",
    "resolve_lan_url",
    "resolves_to_lan",
]
