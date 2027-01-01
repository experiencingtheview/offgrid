"""Self-hostable opaque relay for sealed companion packets.

The relay is a small store-and-forward mailbox.  It never sees alert titles,
message text, keys or phone numbers: clients push and pull opaque sealed
bytes.  A phone away from the home network can pull sealed alerts through a
relay host, and the home hub can push them outbound, so no port forwarding is
needed on Starlink CGNAT.

Run the relay on a host the phone can reach and put it behind HTTPS for
public use.  The default bind is loopback only.  There is no account, no
telemetry and no cloud service in this code.  OffGrid does not host a relay
for you.  Delivery is not confirmed: the sender only learns that the relay
accepted the sealed packet.

Security limits enforced here:

* only opaque envelope fields are accepted (``id`` and ``data``);
* each packet is capped at ``MAX_ENVELOPE_BYTES``;
* each mailbox is capped at ``MAX_ENVELOPES_PER_MAILBOX``;
* packets expire after ``ENVELOPE_TTL_SECONDS``;
* push and pull use separate random keys, and only their SHA-256 digests are
  stored;
* redirects and environment proxies are disabled on the client.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from . import private
from .http_servers import OffGridHTTPServer
from .path_safety import is_link_like

MAX_ENVELOPE_BYTES = 2048
MAX_ENVELOPES_PER_MAILBOX = 64
MAX_MAILBOXES = 500
ENVELOPE_TTL_SECONDS = 72 * 60 * 60
MAX_BODY_BYTES = 32768
MAX_RESPONSE_BYTES = 262144
MAX_TOKEN_LENGTH = 128
MIN_TOKEN_LENGTH = 8
RELAY_TIMEOUT_SECONDS = 8.0
RELAY_STATE_FILENAME = "companion-relay-store.json"
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")
ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
PUSH_PATH = "/v1/relay/push"
PULL_PATH = "/v1/relay/pull"
ACK_PATH = "/v1/relay/ack"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class RelayError(ValueError):
    """A relay request that the client can explain."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = int(status)


class RelayClientError(ValueError):
    """The relay client could not complete a request."""

    def __init__(self, message: str, status: int = 0) -> None:
        super().__init__(message)
        self.status = int(status)


def _sha256(text: str) -> str:
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


def mailbox_for_push_key(push_key: Any) -> str:
    """Derive the public mailbox id from the hub-only push key.

    The relay checks this on every push, so a wrong push key cannot register
    or write to a mailbox.  The phone learns the id but not the push key.
    """
    if not _valid_token(push_key):
        raise RelayError("invalid push key", 400)
    digest = hashlib.sha256(
        ("offgrid-mailbox:" + str(push_key)).encode("utf-8")
    ).hexdigest()
    return "mb-" + digest[:32]


def _is_hex64(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(ch in "0123456789abcdef" for ch in value)
    )


def _valid_token(value: Any) -> bool:
    return isinstance(value, str) and bool(TOKEN_RE.fullmatch(value))


def _decode_envelope_data(value: Any) -> Optional[bytes]:
    if not isinstance(value, str) or not value or len(value) > MAX_ENVELOPE_BYTES * 2:
        return None
    try:
        raw = base64.b64decode(value.encode("ascii"), validate=True)
    except (ValueError, UnicodeEncodeError):
        return None
    if not raw or len(raw) > MAX_ENVELOPE_BYTES:
        return None
    return raw


def validate_relay_url(value: Any) -> str:
    """Return a safe relay base URL, or raise ``RelayClientError``.

    Remote relay hosts must use HTTPS.  Plain HTTP is accepted only for
    loopback testing on this computer.
    """

    text = str(value or "").strip()
    if not text:
        raise RelayClientError("a relay URL is required")
    if len(text) > 300 or any(ch.isspace() or ord(ch) < 32 for ch in text):
        raise RelayClientError("the relay URL is not valid")
    if "://" not in text:
        text = "https://" + text
    try:
        parsed = urllib.parse.urlsplit(text)
        port = parsed.port
    except ValueError:
        raise RelayClientError("the relay URL is not valid") from None
    scheme = parsed.scheme.lower()
    if scheme not in ("https", "http"):
        raise RelayClientError("the relay URL must use HTTPS")
    if parsed.username or parsed.password:
        raise RelayClientError("do not put credentials in the relay URL")
    if parsed.query or parsed.fragment:
        raise RelayClientError("the relay URL cannot contain a query or fragment")
    host = (parsed.hostname or "").lower()
    if not host:
        raise RelayClientError("the relay URL needs a host")
    if scheme == "http" and host not in LOOPBACK_HOSTS:
        raise RelayClientError(
            "The relay URL must use HTTPS. Plain HTTP is only for loopback tests."
        )
    if port is not None and not (1 <= port <= 65535):
        raise RelayClientError("the relay URL port is not valid")
    path = parsed.path or ""
    if path.endswith("/"):
        path = path[:-1]
    netloc = parsed.netloc.lower()
    return f"{scheme}://{netloc}{path}"


class RelayMailboxStore:
    """Thread-safe mailbox store that keeps sealed packets only."""

    def __init__(
        self,
        path: Optional[Path] = None,
        *,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.path = Path(path).expanduser() if path else None
        self.clock = clock
        self._lock = threading.RLock()
        self._mailboxes: Dict[str, Dict[str, Any]] = {}
        self._load()

    # -- storage ---------------------------------------------------------
    def _now(self) -> float:
        try:
            value = float(self.clock()) if callable(self.clock) else time.time()
            if value != value:
                value = time.time()
        except Exception:  # noqa: BLE001 - keep timestamps usable
            value = time.time()
        return value

    def _load(self) -> None:
        if self.path is None or not self.path.is_file() or is_link_like(self.path):
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            return
        if not isinstance(raw, Mapping) or raw.get("version") != 1:
            return
        mailboxes = raw.get("mailboxes")
        if not isinstance(mailboxes, Mapping):
            return
        now = self._now()
        for mailbox, item in list(mailboxes.items())[:MAX_MAILBOXES]:
            if not _valid_token(mailbox) or not isinstance(item, Mapping):
                continue
            push_hash = item.get("push_hash")
            pull_hash = item.get("pull_hash")
            if not (_is_hex64(push_hash) and _is_hex64(pull_hash)):
                continue
            envelopes = []
            for entry in item.get("envelopes") or []:
                if not isinstance(entry, Mapping):
                    continue
                ident = entry.get("id")
                if not isinstance(ident, str) or not ID_RE.fullmatch(ident):
                    continue
                data = entry.get("data")
                if _decode_envelope_data(data) is None:
                    continue
                try:
                    expires = float(entry.get("expires_at") or 0)
                    created = float(entry.get("created_at") or now)
                except (TypeError, ValueError):
                    continue
                if expires <= now:
                    continue
                envelopes.append(
                    {
                        "id": ident,
                        "data": data,
                        "created_at": created,
                        "expires_at": expires,
                    }
                )
            self._mailboxes[mailbox] = {
                "push_hash": push_hash,
                "pull_hash": pull_hash,
                "created_at": float(item.get("created_at") or now),
                "envelopes": envelopes[-MAX_ENVELOPES_PER_MAILBOX:],
            }

    def _save_locked(self) -> None:
        if self.path is None:
            return
        if is_link_like(self.path.parent) or is_link_like(self.path):
            raise RelayError("the relay store path is not safe to write", 500)
        try:
            private.ensure_private_dir(self.path.parent)
            private.write_private_text(
                self.path,
                json.dumps(
                    {"version": 1, "mailboxes": self._mailboxes},
                    indent=2,
                    sort_keys=True,
                )
                + "\n",
            )
        except OSError as exc:
            raise RelayError(f"the relay store could not be saved: {exc}", 500) from None

    def _prune_locked(self, now: float) -> bool:
        changed = False
        for mailbox, item in list(self._mailboxes.items()):
            kept = [
                entry
                for entry in item["envelopes"]
                if float(entry.get("expires_at") or 0) > now
            ]
            if len(kept) != len(item["envelopes"]):
                item["envelopes"] = kept
                changed = True
            if not kept and now - float(item.get("created_at") or now) > ENVELOPE_TTL_SECONDS:
                self._mailboxes.pop(mailbox, None)
                changed = True
        return changed

    # -- mailbox operations ---------------------------------------------
    def push(
        self,
        mailbox: Any,
        push_key: Any,
        pull_verifier: Any,
        envelopes: Any,
        *,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        if not _valid_token(mailbox):
            raise RelayError("invalid mailbox", 400)
        if not _valid_token(push_key):
            raise RelayError("invalid push key", 400)
        if not _is_hex64(pull_verifier):
            raise RelayError("invalid pull verifier", 400)
        if not hmac.compare_digest(mailbox_for_push_key(push_key), mailbox):
            raise RelayError("push key is not valid for this mailbox", 403)
        if not isinstance(envelopes, list) or not envelopes:
            raise RelayError("envelopes must be a non-empty list", 400)
        if len(envelopes) > MAX_ENVELOPES_PER_MAILBOX:
            raise RelayError("too many envelopes in one push", 400)
        cleaned: List[Dict[str, str]] = []
        seen_ids = set()
        for entry in envelopes:
            if not isinstance(entry, Mapping) or set(entry) != {"id", "data"}:
                raise RelayError(
                    "each envelope must have only id and data (sealed bytes)", 400
                )
            ident = entry.get("id")
            if not isinstance(ident, str) or not ID_RE.fullmatch(ident):
                raise RelayError("invalid envelope id", 400)
            data = entry.get("data")
            if _decode_envelope_data(data) is None:
                raise RelayError(
                    f"sealed envelope is too large or not base64 (max {MAX_ENVELOPE_BYTES} bytes)",
                    413,
                )
            if ident in seen_ids:
                continue
            seen_ids.add(ident)
            cleaned.append({"id": ident, "data": str(data)})
        current = self._now() if now is None else float(now)
        with self._lock:
            changed = self._prune_locked(current)
            item = self._mailboxes.get(mailbox)
            if item is None:
                if len(self._mailboxes) >= MAX_MAILBOXES:
                    raise RelayError("relay is full; try again later", 503)
                item = {
                    "push_hash": _sha256(push_key),
                    "pull_hash": pull_verifier,
                    "created_at": current,
                    "envelopes": [],
                }
                self._mailboxes[mailbox] = item
            elif not hmac.compare_digest(item["push_hash"], _sha256(push_key)):
                raise RelayError("push key is not valid for this mailbox", 403)
            elif not hmac.compare_digest(item["pull_hash"], pull_verifier):
                raise RelayError("pull verifier does not match this mailbox", 403)
            existing_ids = {entry["id"] for entry in item["envelopes"]}
            added = 0
            for entry in cleaned:
                if entry["id"] in existing_ids:
                    continue
                if len(item["envelopes"]) >= MAX_ENVELOPES_PER_MAILBOX:
                    raise RelayError("mailbox queue is full", 429)
                item["envelopes"].append(
                    {
                        "id": entry["id"],
                        "data": entry["data"],
                        "created_at": current,
                        "expires_at": current + ENVELOPE_TTL_SECONDS,
                    }
                )
                existing_ids.add(entry["id"])
                added += 1
            if added or changed:
                self._save_locked()
            return {
                "ok": True,
                "accepted": added,
                "queued": len(item["envelopes"]),
                "max": MAX_ENVELOPES_PER_MAILBOX,
            }

    def _authorized_locked(self, mailbox: Any, pull_key: Any) -> Dict[str, Any]:
        if not _valid_token(mailbox) or not _valid_token(pull_key):
            raise RelayError("not authorized", 403)
        item = self._mailboxes.get(mailbox)
        if item is None or not hmac.compare_digest(
            item["pull_hash"], _sha256(pull_key)
        ):
            raise RelayError("not authorized", 403)
        return item

    def pull(
        self,
        mailbox: Any,
        pull_key: Any,
        *,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        current = self._now() if now is None else float(now)
        with self._lock:
            item = self._authorized_locked(mailbox, pull_key)
            if self._prune_locked(current):
                self._save_locked()
            rows = [
                {
                    "id": entry["id"],
                    "data": entry["data"],
                    "created_at": entry["created_at"],
                    "expires_at": entry["expires_at"],
                }
                for entry in item["envelopes"]
            ]
            return {"ok": True, "envelopes": rows}

    def ack(
        self,
        mailbox: Any,
        pull_key: Any,
        ids: Any,
        *,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        if not isinstance(ids, list) or len(ids) > MAX_ENVELOPES_PER_MAILBOX:
            raise RelayError("ids must be a list of envelope ids", 400)
        wanted = set()
        for ident in ids:
            if not isinstance(ident, str) or not ID_RE.fullmatch(ident):
                raise RelayError("invalid envelope id", 400)
            wanted.add(ident)
        current = self._now() if now is None else float(now)
        with self._lock:
            item = self._authorized_locked(mailbox, pull_key)
            before = len(item["envelopes"])
            item["envelopes"] = [
                entry for entry in item["envelopes"] if entry["id"] not in wanted
            ]
            if len(item["envelopes"]) != before or self._prune_locked(current):
                self._save_locked()
            return {"ok": True, "removed": before - len(item["envelopes"])}

    def stats(self) -> Dict[str, Any]:
        """Return token-free counts for status checks."""
        with self._lock:
            self._prune_locked(self._now())
            return {
                "mailboxes": len(self._mailboxes),
                "envelopes": sum(
                    len(item["envelopes"]) for item in self._mailboxes.values()
                ),
            }


class _RelayHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 15
    server_version = "OffGridRelay"
    sys_version = ""

    def log_message(self, fmt: str, *args: Any) -> None:  # keep keys out of logs
        return

    def _store(self) -> RelayMailboxStore:
        return self.server.store  # type: ignore[attr-defined]

    def _cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header(
            "Access-Control-Allow-Headers",
            "Content-Type, X-OffGrid-Mailbox, X-OffGrid-Pull, X-OffGrid-Push, X-OffGrid-Pull-Verifier",
        )
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def do_OPTIONS(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        self.send_response(204)
        self._cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _send_json(self, code: int, payload: Dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self._cors_headers()
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; base-uri 'none'; frame-ancestors 'none'",
        )
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def _send_error(self, code: int, message: str) -> None:
        self.close_connection = True
        self._send_json(code, {"ok": False, "error": message, "code": code})

    def _path(self) -> str:
        return urllib.parse.urlsplit(self.path).path

    def _read_json(self) -> Optional[Dict[str, Any]]:
        if self.headers.get("Transfer-Encoding"):
            self._send_error(400, "chunked request bodies are not supported")
            return None
        content_type = (
            self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        )
        if content_type != "application/json":
            self._send_error(415, "Content-Type must be application/json")
            return None
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._send_error(400, "invalid Content-Length")
            return None
        if length <= 0:
            self._send_error(400, "empty request body")
            return None
        if length > MAX_BODY_BYTES:
            self._send_error(413, "request body is too large")
            return None
        raw = self.rfile.read(length)
        if len(raw) != length:
            self._send_error(400, "request body ended early")
            return None
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            self._send_error(400, "request body must be JSON")
            return None
        if not isinstance(body, dict):
            self._send_error(400, "request body must be a JSON object")
            return None
        return body

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        if self._path() != PULL_PATH:
            self._send_error(404, "not found")
            return
        try:
            result = self._store().pull(
                self.headers.get("X-OffGrid-Mailbox", ""),
                self.headers.get("X-OffGrid-Pull", ""),
            )
        except RelayError as exc:
            self._send_error(exc.status, str(exc))
            return
        except Exception:  # noqa: BLE001 - do not leak internals
            self._send_error(500, "relay error")
            return
        self._send_json(200, result)

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        path = self._path()
        if path not in (PUSH_PATH, ACK_PATH):
            self._send_error(404, "not found")
            return
        body = self._read_json()
        if body is None:
            return
        store = self._store()
        try:
            if path == PUSH_PATH:
                if set(body) != {"envelopes"}:
                    raise RelayError("push body must contain only envelopes", 400)
                result = store.push(
                    self.headers.get("X-OffGrid-Mailbox", ""),
                    self.headers.get("X-OffGrid-Push", ""),
                    self.headers.get("X-OffGrid-Pull-Verifier", ""),
                    body.get("envelopes"),
                )
            else:
                if set(body) != {"ids"}:
                    raise RelayError("ack body must contain only ids", 400)
                result = store.ack(
                    self.headers.get("X-OffGrid-Mailbox", ""),
                    self.headers.get("X-OffGrid-Pull", ""),
                    body.get("ids"),
                )
        except RelayError as exc:
            self._send_error(exc.status, str(exc))
            return
        except Exception:  # noqa: BLE001 - do not leak internals
            self._send_error(500, "relay error")
            return
        self._send_json(200, result)


class RelayServer:
    """Small threaded HTTP relay server for sealed companion packets."""

    def __init__(
        self,
        store: Optional[RelayMailboxStore] = None,
        *,
        host: str = "127.0.0.1",
        port: int = 0,
        clock: Optional[Callable[[], float]] = None,
        path: Optional[Path] = None,
    ) -> None:
        self.store = store or RelayMailboxStore(path=path, clock=clock)
        self.host = str(host or "127.0.0.1")
        self._port = int(port)
        self._server: Optional[OffGridHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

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
        host = self.host
        if host in ("0.0.0.0", "::"):
            host = "127.0.0.1"
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        return f"http://{host}:{self.port}"

    def start(self) -> None:
        if self._server is not None:
            return
        httpd = OffGridHTTPServer((self.host, self._port), _RelayHandler)
        httpd.daemon_threads = True
        httpd.store = self.store  # type: ignore[attr-defined]
        self._server = httpd
        self._port = int(httpd.server_address[1])
        self._thread = threading.Thread(
            target=httpd.serve_forever, kwargs={"poll_interval": 0.5}, daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        server = self._server
        thread = self._thread
        self._server = None
        self._thread = None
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


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


class RelayClient:
    """HTTPS client for an opaque relay mailbox."""

    def __init__(self, endpoint: str, *, timeout: float = RELAY_TIMEOUT_SECONDS) -> None:
        self.endpoint = validate_relay_url(endpoint)
        try:
            timeout_value = float(timeout)
        except (TypeError, ValueError):
            timeout_value = RELAY_TIMEOUT_SECONDS
        self.timeout = timeout_value if timeout_value > 0 else RELAY_TIMEOUT_SECONDS

    def _call(
        self,
        method: str,
        path: str,
        headers: Mapping[str, str],
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        data = None
        request_headers = {"Accept": "application/json"}
        request_headers.update(headers)
        if payload is not None:
            try:
                data = json.dumps(payload).encode("utf-8")
            except (TypeError, ValueError) as exc:
                raise RelayClientError(f"request could not be encoded: {exc}") from None
            request_headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            self.endpoint + path,
            data=data,
            method=method,
            headers=request_headers,
        )
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoRedirect()
        )
        try:
            with opener.open(request, timeout=self.timeout) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                body = exc.read(4096)
                parsed = json.loads(body.decode("utf-8", "replace"))
                if isinstance(parsed, dict):
                    detail = str(parsed.get("error") or "")
            except Exception:
                detail = ""
            finally:
                try:
                    exc.close()
                except Exception:
                    pass
            raise RelayClientError(
                detail or f"relay returned HTTP {exc.code}", exc.code
            ) from None
        except (urllib.error.URLError, OSError, TimeoutError):
            raise RelayClientError("the relay did not answer") from None
        if len(raw) > MAX_RESPONSE_BYTES:
            raise RelayClientError("the relay response is too large")
        try:
            data_obj = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise RelayClientError("the relay returned invalid JSON") from None
        if not isinstance(data_obj, dict):
            raise RelayClientError("the relay returned an unexpected answer")
        if data_obj.get("ok") is not True:
            raise RelayClientError(
                str(data_obj.get("error") or "the relay refused the request")
            )
        return data_obj

    def push(
        self,
        mailbox: str,
        push_key: str,
        pull_verifier: str,
        envelopes: List[Dict[str, str]],
    ) -> Dict[str, Any]:
        return self._call(
            "POST",
            PUSH_PATH,
            {
                "X-OffGrid-Mailbox": str(mailbox),
                "X-OffGrid-Push": str(push_key),
                "X-OffGrid-Pull-Verifier": str(pull_verifier),
            },
            {"envelopes": envelopes},
        )

    def pull(self, mailbox: str, pull_key: str) -> Dict[str, Any]:
        return self._call(
            "GET",
            PULL_PATH,
            {
                "X-OffGrid-Mailbox": str(mailbox),
                "X-OffGrid-Pull": str(pull_key),
            },
        )

    def ack(self, mailbox: str, pull_key: str, ids: List[str]) -> Dict[str, Any]:
        return self._call(
            "POST",
            ACK_PATH,
            {
                "X-OffGrid-Mailbox": str(mailbox),
                "X-OffGrid-Pull": str(pull_key),
            },
            {"ids": ids},
        )


def _serve(host: str, port: int, store_path: Optional[Path]) -> None:
    server = RelayServer(host=host, port=port, path=store_path)
    server.start()
    print(f"OffGrid companion relay listens on {server.url_base}")
    print(
        "It stores sealed ciphertext only. Put it behind HTTPS for public use. "
        "Press Ctrl+C to stop."
    )
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("")
    finally:
        server.stop()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the OffGrid opaque companion relay (ciphertext only)."
    )
    parser.add_argument("--host", default="127.0.0.1", help="bind address")
    parser.add_argument("--port", type=int, default=8792, help="bind port")
    parser.add_argument(
        "--store", default="", help="optional private JSON store file path"
    )
    args = parser.parse_args(argv)
    store_path = Path(args.store).expanduser() if args.store else None
    _serve(args.host, args.port, store_path)
    return 0


__all__ = [
    "ACK_PATH",
    "ENVELOPE_TTL_SECONDS",
    "MAX_ENVELOPES_PER_MAILBOX",
    "MAX_ENVELOPE_BYTES",
    "PULL_PATH",
    "PUSH_PATH",
    "RelayClient",
    "RelayClientError",
    "RelayError",
    "RelayMailboxStore",
    "RelayServer",
    "validate_relay_url",
]

if __name__ == "__main__":
    raise SystemExit(main())
