"""Raw HTTP helpers for tests that must observe connection reuse or closure."""

import socket
from typing import Dict, Optional, Tuple


def request_bytes(
    port: int,
    target: str,
    *,
    method: str = "GET",
    body: bytes = b"",
    headers: Optional[Dict[str, str]] = None,
) -> bytes:
    """Build one HTTP/1.1 request without normalising the request target."""

    fields: Dict[str, str] = {}
    for key, value in (headers or {}).items():
        fields[key.lower()] = f"{key}: {value}"
    if "host" not in fields:
        fields["host"] = f"Host: 127.0.0.1:{port}"
    if "connection" not in fields:
        fields["connection"] = "Connection: keep-alive"
    if body and "content-length" not in fields:
        fields["content-length"] = f"Content-Length: {len(body)}"
    lines = [f"{method} {target} HTTP/1.1", *fields.values()]
    return "\r\n".join(lines).encode("latin-1") + b"\r\n\r\n" + body


def exchange(
    port: int, request: bytes, *, timeout: float = 5.0
) -> Tuple[int, Dict[str, str], bytes, bool]:
    """Return status, headers, body, and whether the peer closed afterwards.

    Callers may put a second request after the first in ``request``.  A clean
    close after the first response means that second request was never parsed.
    """

    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as sock:
        sock.sendall(request)
        sock.settimeout(timeout)
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = sock.recv(65536)
            if not chunk:
                return 0, {}, b"", True
            data += chunk

        raw_headers, _, rest = data.partition(b"\r\n\r\n")
        lines = raw_headers.split(b"\r\n")
        try:
            status = int(lines[0].split()[1])
        except (IndexError, ValueError):
            raise AssertionError(f"invalid HTTP response line: {lines[0]!r}") from None
        headers: Dict[str, str] = {}
        for line in lines[1:]:
            if b":" not in line:
                continue
            key, value = line.split(b":", 1)
            headers[key.decode("latin-1").strip().lower()] = value.decode(
                "latin-1"
            ).strip()
        try:
            length = int(headers.get("content-length") or 0)
        except ValueError:
            length = 0
        while len(rest) < length:
            chunk = sock.recv(65536)
            if not chunk:
                break
            rest += chunk
        body = rest[:length]
        extra = rest[length:]
        if extra:
            return status, headers, body, False

        sock.settimeout(0.5)
        try:
            trailing = sock.recv(1)
        except socket.timeout:
            return status, headers, body, False
        except (BrokenPipeError, ConnectionResetError):
            return status, headers, body, True
        return status, headers, body, trailing == b""
