"""Wake a sleeping desktop peer with a private-LAN magic packet.

Wake-on-LAN is a link-layer request: the magic packet carries the target's MAC
address and is sent to a local broadcast or unicast IPv4 address.  It must never
leave the private network or turn into a public "wake" service, so this module
accepts only numeric private, loopback, link-local, or limited-broadcast IPv4
destinations.  It never resolves host names.

The low-level packet builder and LAN checks are separate from `wake` so callers
can validate a saved peer before offering a Wake button on the wall phone.
"""

from __future__ import annotations

import ipaddress
import math
import re
import socket
import time
from typing import Any, Callable, Dict, Optional, Union

__all__ = [
    "WakeError",
    "normalize_mac",
    "magic_packet",
    "is_lan_target",
    "broadcast_for",
    "wake",
]

MAC_PACKET_REPEATS = 16
MAGIC_PACKET_SIZE = 6 + 6 * MAC_PACKET_REPEATS  # 102 bytes

# The cloud metadata endpoints that must never be used as a wake target, even
# when a link-local range would otherwise accept them.  The IPv4 entries match
# the fleet rules plus common task-metadata addresses.
METADATA_ADDRESSES = frozenset(
    {
        "169.254.169.254",
        "169.254.170.2",
        "169.254.169.253",
        "100.100.100.200",
        "192.0.0.192",
    }
)

_LAN_NETWORKS = (
    ipaddress.IPv4Network("10.0.0.0/8"),
    ipaddress.IPv4Network("172.16.0.0/12"),
    ipaddress.IPv4Network("192.168.0.0/16"),
    ipaddress.IPv4Network("127.0.0.0/8"),
    ipaddress.IPv4Network("169.254.0.0/16"),
)
_LIMITED_BROADCAST = ipaddress.IPv4Address("255.255.255.255")
_PORT_MAX = 65535
_MAX_REPEATS = 10


class WakeError(ValueError):
    """A MAC address, target, or option was refused before any packet was sent."""


_IPAddressLike = Union[str, ipaddress.IPv4Address]


def normalize_mac(value: Any) -> str:
    """Return a lower-case, colon-separated MAC address.

    Accepted spellings are ``aa:bb:cc:dd:ee:ff``, ``aa-bb-cc-dd-ee-ff``,
    dotted Cisco ``aabb.ccdd.eeff``, and bare ``aabbccddeeff`` (any letter
    case, with optional outer whitespace).  Broadcast, multicast, and all-zero
    addresses are rejected because a magic packet must name one real NIC.
    """
    if not isinstance(value, str):
        raise WakeError("MAC address must be text, such as aa:bb:cc:dd:ee:ff")
    if not value.isascii():
        raise WakeError("MAC address must contain only ASCII hex digits and separators")
    text = value.strip(" ")
    if not text:
        raise WakeError("MAC address is empty")

    if re.fullmatch(r"[0-9a-fA-F]{12}", text):
        bare = text
    elif re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", text):
        bare = text.replace(":", "")
    elif re.fullmatch(r"(?:[0-9a-fA-F]{2}-){5}[0-9a-fA-F]{2}", text):
        bare = text.replace("-", "")
    elif re.fullmatch(r"(?:[0-9a-fA-F]{4}\.){2}[0-9a-fA-F]{4}", text):
        bare = text.replace(".", "")
    else:
        raise WakeError(
            f"not a valid MAC address: {value!r}; use aa:bb:cc:dd:ee:ff, "
            "aa-bb-cc-dd-ee-ff, aabb.ccdd.eeff, or 12 hex digits"
        )

    octets = bytes.fromhex(bare)
    if len(octets) != 6:
        raise WakeError(f"not a valid MAC address: {value!r}")
    if octets == b"\x00" * 6:
        raise WakeError("all-zero MAC address cannot be woken")
    if octets == b"\xff" * 6:
        raise WakeError("broadcast MAC address cannot be woken")
    if octets[0] & 0x01:
        raise WakeError("multicast MAC address cannot be woken; use the device's own MAC")
    return ":".join(f"{octet:02x}" for octet in octets)


def magic_packet(mac: Any) -> bytes:
    """Build the 102-byte Wake-on-LAN magic packet for *mac*."""
    normalized = normalize_mac(mac)
    target = bytes(int(part, 16) for part in normalized.split(":"))
    return b"\xff" * 6 + target * MAC_PACKET_REPEATS


def _as_ipv4(value: Any) -> Optional[ipaddress.IPv4Address]:
    """Parse an IPv4 literal without doing any name resolution."""
    if isinstance(value, ipaddress.IPv4Address):
        return value
    if isinstance(value, ipaddress.IPv4Interface):
        return value.ip
    if not isinstance(value, str):
        return None
    if not value.isascii():
        return None
    text = value.strip()
    if not text:
        return None
    try:
        return ipaddress.IPv4Address(text)
    except (ipaddress.AddressValueError, ValueError):
        return None


def _is_lan_ipv4(address: ipaddress.IPv4Address, *, allow_limited_broadcast: bool) -> bool:
    if str(address) in METADATA_ADDRESSES:
        return False
    if address == _LIMITED_BROADCAST:
        return allow_limited_broadcast
    if address.is_unspecified or address.is_multicast:
        return False
    if not any(address in network for network in _LAN_NETWORKS):
        return False
    return True


def is_lan_target(host: Any) -> bool:
    """True only for a numeric IPv4 private, loopback, link-local, or limited-broadcast target.

    Public addresses, cloud metadata addresses, multicast, the unspecified
    address, IPv6, and all host names are false.  Host names are false on
    purpose: a wake call must never trigger DNS lookup or internet traffic.
    """
    address = _as_ipv4(host)
    if address is None:
        return False
    return _is_lan_ipv4(address, allow_limited_broadcast=True)


def _lan_address(value: Any, what: str, *, allow_limited_broadcast: bool = False) -> ipaddress.IPv4Address:
    address = _as_ipv4(value)
    if address is None:
        raise WakeError(
            f"{what} must be a numeric IPv4 address on the private LAN, got {value!r}"
        )
    if not _is_lan_ipv4(address, allow_limited_broadcast=allow_limited_broadcast):
        raise WakeError(
            f"{what} must be a private, loopback, or link-local LAN IPv4 address, got {address}"
        )
    return address


def broadcast_for(
    address: Any,
    netmask_or_prefix: Optional[Union[str, int]] = None,
) -> str:
    """Return the IPv4 broadcast address to use for a LAN address.

    With no netmask or prefix, this returns the limited broadcast address
    ``255.255.255.255``.  With a prefix length (for example ``24`` or ``"24"``)
    or dotted netmask, or with an address string that already carries a
    ``/prefix`` or ``/netmask``, it returns that subnet's broadcast address.
    A host name, public address, metadata address, or a netmask that produces
    a non-LAN broadcast is refused with `WakeError`.
    """
    supplied_netmask = netmask_or_prefix
    if isinstance(address, ipaddress.IPv4Interface):
        if supplied_netmask is not None:
            raise WakeError("give the network prefix or netmask once")
        base = address.ip
        address_network: Optional[ipaddress.IPv4Network] = address.network
    else:
        address_network = None
        if isinstance(address, str) and address.isascii() and "/" in address:
            if supplied_netmask is not None:
                raise WakeError("give the network prefix or netmask once")
            host, supplied_netmask = address.split("/", 1)
            base = _parse_lan_base(host)
        else:
            base = _parse_lan_base(address)

    if not _is_lan_ipv4(base, allow_limited_broadcast=False):
        # _parse_lan_base already validated strings; this catches interface
        # objects and IPv4Address values that skipped it.
        raise WakeError(
            "address must be a private, loopback, or link-local LAN IPv4 address, "
            f"got {base}"
        )

    if address_network is None and supplied_netmask is None:
        return str(_LIMITED_BROADCAST)

    if address_network is None:
        prefix_or_mask: Union[str, int]
        if isinstance(supplied_netmask, bool):
            raise WakeError("network prefix or netmask must not be a boolean")
        if isinstance(supplied_netmask, int):
            if supplied_netmask < 0 or supplied_netmask > 32:
                raise WakeError("network prefix must be between 0 and 32")
            prefix_or_mask = supplied_netmask
        elif isinstance(supplied_netmask, str):
            text = supplied_netmask.strip()
            if not text or not text.isascii():
                raise WakeError("network prefix or netmask is invalid")
            if text.isdigit():
                prefix = int(text)
                if prefix < 0 or prefix > 32:
                    raise WakeError("network prefix must be between 0 and 32")
                prefix_or_mask = prefix
            else:
                prefix_or_mask = text
        else:
            raise WakeError("network prefix or netmask must be a number or dotted netmask")
        try:
            interface = ipaddress.IPv4Interface(f"{base}/{prefix_or_mask}")
            address_network = interface.network
        except (ipaddress.AddressValueError, ipaddress.NetmaskValueError, ValueError) as exc:
            raise WakeError(f"invalid network prefix or netmask: {supplied_netmask!r}") from exc

    derived = address_network.broadcast_address
    if not _is_lan_ipv4(derived, allow_limited_broadcast=True):
        raise WakeError(
            "network prefix or netmask gives a non-LAN broadcast address; "
            "use a private LAN netmask"
        )
    return str(derived)


def _parse_lan_base(value: Any) -> ipaddress.IPv4Address:
    if isinstance(value, ipaddress.IPv4Address):
        address = value
    elif isinstance(value, str) and value.isascii():
        address = _as_ipv4(value)  # type: ignore[assignment]
        if address is None:
            raise WakeError(
                f"address must be a numeric IPv4 address on the private LAN, got {value!r}"
            )
    elif isinstance(value, ipaddress.IPv4Interface):
        address = value.ip
    else:
        raise WakeError(
            f"address must be a numeric IPv4 address on the private LAN, got {value!r}"
        )
    if not _is_lan_ipv4(address, allow_limited_broadcast=False):
        raise WakeError(
            f"address must be a private, loopback, or link-local LAN IPv4 address, got {address}"
        )
    return address


def _validate_port(port: Any) -> int:
    if isinstance(port, bool) or not isinstance(port, int):
        raise WakeError("port must be a whole number between 1 and 65535")
    if port < 1 or port > _PORT_MAX:
        raise WakeError("port must be between 1 and 65535")
    return port


def _validate_timeout(timeout: Any) -> float:
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise WakeError("timeout must be a positive number of seconds")
    value = float(timeout)
    if not math.isfinite(value) or value <= 0:
        raise WakeError("timeout must be a positive number of seconds")
    return value


def _validate_repeats(repeats: Any) -> int:
    if isinstance(repeats, bool) or not isinstance(repeats, int):
        raise WakeError(f"repeats must be a whole number from 1 to {_MAX_REPEATS}")
    if repeats < 1 or repeats > _MAX_REPEATS:
        raise WakeError(f"repeats must be between 1 and {_MAX_REPEATS}")
    return repeats


def _validate_interval(interval: Any) -> float:
    if isinstance(interval, bool) or not isinstance(interval, (int, float)):
        raise WakeError("interval must be zero or a positive number of seconds")
    value = float(interval)
    if not math.isfinite(value) or value < 0:
        raise WakeError("interval must be zero or a positive number of seconds")
    return value


def wake(
    mac: Any,
    broadcast: _IPAddressLike = "255.255.255.255",
    port: int = 9,
    bind_address: str = "",
    timeout: float = 1.0,
    sock_factory: Optional[Callable[..., Any]] = None,
    repeats: int = 3,
    interval: float = 0.05,
    *,
    sleep: Optional[Callable[[float], None]] = None,
) -> Dict[str, Any]:
    """Send a Wake-on-LAN magic packet to a private LAN target.

    Bad arguments raise `WakeError` before a socket is opened.  Network or
    socket failures (for example an unreachable LAN) never raise: they return
    ``{"ok": False, ..., "sent": <count>, "error": "<clear reason>"}``.  The
    result on success is ``{"ok": True, "mac", "target", "port", "sent",
    "repeats"}``.

    ``broadcast`` may be ``255.255.255.255``, a private subnet broadcast such
    as ``192.168.1.255``, or a private/loopback/link-local unicast IPv4
    address.  It is never a host name, and no DNS lookup is done.  The packet
    is sent ``repeats`` times (default 3) with ``interval`` seconds between
    sends because a sleeping NIC can miss the first frame.
    """
    normalized = normalize_mac(mac)
    target = _lan_address(broadcast, "wake target", allow_limited_broadcast=True)
    target_text = str(target)
    port_number = _validate_port(port)
    wait_seconds = _validate_timeout(timeout)
    repeat_count = _validate_repeats(repeats)
    interval_seconds = _validate_interval(interval)

    bind_text = ""
    if bind_address not in ("", None):
        bind_ip = _as_ipv4(bind_address)
        if bind_ip is None:
            raise WakeError(
                f"bind address must be a numeric LAN IPv4 address, got {bind_address!r}"
            )
        # 0.0.0.0 is the normal wildcard bind for an outbound broadcast socket.
        if bind_ip.is_unspecified:
            if str(bind_ip) != "0.0.0.0":
                raise WakeError(f"bind address is not valid: {bind_address!r}")
        elif not _is_lan_ipv4(bind_ip, allow_limited_broadcast=False):
            raise WakeError(
                "bind address must be 0.0.0.0 or a private, loopback, or "
                f"link-local LAN IPv4 address, got {bind_ip}"
            )
        bind_text = str(bind_ip)

    packet = magic_packet(normalized)
    factory = sock_factory or socket.socket
    result: Dict[str, Any] = {
        "ok": False,
        "mac": normalized,
        "target": target_text,
        "port": port_number,
        "sent": 0,
        "repeats": repeat_count,
    }

    sock: Any = None
    try:
        try:
            sock = factory(socket.AF_INET, socket.SOCK_DGRAM)
        except OSError as exc:
            result["error"] = f"socket failed: {exc}"
            return result

        try:
            if hasattr(sock, "settimeout"):
                sock.settimeout(wait_seconds)
            if hasattr(sock, "setsockopt"):
                # Broadcast targets need SO_BROADCAST.  Setting it for every
                # wake target keeps the code path simple; it has no effect on
                # a unicast datagram.
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            if bind_text and hasattr(sock, "bind"):
                sock.bind((bind_text, 0))
        except OSError as exc:
            result["error"] = f"socket setup failed: {exc}"
            return result
        except (AttributeError, TypeError) as exc:
            result["error"] = f"socket setup failed: {exc}"
            return result

        sleeper = sleep or time.sleep
        for index in range(repeat_count):
            try:
                sock.sendto(packet, (target_text, port_number))
            except OSError as exc:
                result["error"] = f"send failed: {exc}"
                return result
            result["sent"] = index + 1
            if index + 1 < repeat_count and interval_seconds > 0:
                sleeper(interval_seconds)
        result["ok"] = True
        return result
    finally:
        if sock is not None and hasattr(sock, "close"):
            try:
                sock.close()
            except OSError:
                pass
