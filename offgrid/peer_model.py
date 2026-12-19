"""Optional trusted LAN peer for heavy model calls.

The embedded local model is always the default and stays independent.  This
module adds a small router that can hand a call to a peer from the existing
Fleet registry, but only after the user turns that option on.  It never scans
the network, wakes a machine, starts a remote model, changes the Fleet file,
or contacts a public address.

Three modes:

- ``embedded`` (default): use only the app-owned embedded model.
- ``peer``: prefer a trusted private-LAN Fleet peer, then fall back to the
  embedded model when peers are off, missing, or fail.
- ``auto``: use the embedded model when it is ready; if peers are on and the
  embedded model is not running, busy, overloaded, or fails, try a peer and
  still fall back to the embedded model as a last resort.

Every result carries safe metadata with the source (kind, name, and endpoint
without query values or credentials).  Peer tokens are never returned in
metadata, errors, or status text.
"""

from __future__ import annotations

import copy
import inspect
import json
import math
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .lan_http import is_lan_url, pinned_http_opener, resolve_lan_url
from .models import Completion, Message, ToolCall

MODES = ("embedded", "auto", "peer", "heavy")
EFFECTIVE_MODES = ("embedded", "auto", "peer")
DEFAULT_TIMEOUT = 180.0
MIN_TIMEOUT = 1.0
MAX_TIMEOUT = 1800.0
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
DEFAULT_MAX_PEERS = 2
DEFAULT_MAX_QUEUE_DEPTH = 2
MAX_LABEL_CHARS = 80


class PeerModelError(Exception):
    """A peer or embedded model call could not be completed."""


class RouterError(RuntimeError):
    """No model could answer the routed call.  The message is safe to show."""

    def __init__(self, message: str, attempts: Optional[Sequence[Dict[str, Any]]] = None) -> None:
        super().__init__(message)
        self.attempts: List[Dict[str, Any]] = copy.deepcopy(list(attempts or []))


@dataclass
class RouteResult:
    """One routed model answer plus safe source metadata."""

    completion: Completion
    source: Dict[str, Any]
    mode: str = "embedded"
    fallback: bool = False
    peer_enabled: bool = False
    note: str = ""
    error: str = ""
    attempts: List[Dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "ok": True,
            "source": copy.deepcopy(self.source),
            "mode": self.mode,
            "fallback": bool(self.fallback),
            "peer_enabled": bool(self.peer_enabled),
            "note": self.note,
            "error": self.error,
            "attempts": copy.deepcopy(self.attempts),
        }

    # A short alias that reads well from callers that ask for metadata.
    def metadata(self) -> Dict[str, Any]:
        return self.as_dict()


# ---------------------------------------------------------------------------
# safe text helpers
# ---------------------------------------------------------------------------

def _as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if value is None:
        return default
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off", ""):
        return False
    return default


def _field(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _safe_label(value: Any, limit: int = MAX_LABEL_CHARS) -> str:
    text = "".join(
        ch for ch in str(value or "") if (ord(ch) >= 32 and ord(ch) != 127)
    ).strip()
    if len(text) > limit:
        text = text[: max(1, limit - 1)].rstrip() + "…"
    return text


def _safe_endpoint(url: Any) -> str:
    """Return an endpoint without credentials, query values, or fragments."""
    raw = str(url or "").strip()
    if not raw or any(ch.isspace() or ord(ch) < 32 for ch in raw):
        return ""
    try:
        parsed = urllib.parse.urlsplit(raw)
    except ValueError:
        return ""
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return ""
    host = parsed.hostname
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    try:
        port = parsed.port
    except ValueError:
        port = None
    netloc = host + (f":{port}" if port is not None else "")
    path = parsed.path or ""
    if path == "/":
        path = ""
    return f"{parsed.scheme}://{netloc}{path}"


def _safe_error_text(
    value: Any, secrets: Sequence[str] = (), limit: int = 300
) -> str:
    """Make one short, single-line error string with known secrets removed."""
    text = str(value or "")
    text = "".join(
        ch if (ord(ch) >= 32 or ch in "\n\t") else " " for ch in text
    ).strip()
    for secret in sorted(
        {str(item) for item in secrets if item and len(str(item)) >= 3},
        key=len,
        reverse=True,
    ):
        text = text.replace(secret, "[redacted]")
    text = _replace_pattern(text, r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{4,}", "[redacted]")
    text = _replace_pattern(
        text, r"(https?://)([^/\s:@]+):([^/\s@]+)@", r"\1[redacted]@"
    )
    text = _replace_pattern(
        text,
        r"(?i)\b(api[_-]?key|token|secret|password|passwd)\b\s*[:=]\s*['\"]?[^\s'\",;]+",
        r"\1=[redacted]",
    )
    text = " ".join(text.split())
    if len(text) > limit:
        text = text[: max(1, limit - 1)].rstrip() + "…"
    return text or "request failed"


def _replace_pattern(text: str, pattern: str, replacement: str) -> str:
    return re.sub(pattern, replacement, text)


def _normalize_mode(mode: Any, default: str = "embedded", heavy: bool = False) -> str:
    raw = mode
    if raw is None:
        raw = "peer" if heavy else default
    if not isinstance(raw, str):
        raise ValueError("mode must be 'embedded', 'auto', or 'peer'")
    text = raw.strip().lower()
    if text == "heavy":
        text = "peer"
    if text not in EFFECTIVE_MODES:
        raise ValueError("mode must be 'embedded', 'auto', or 'peer'")
    return text


def _normalize_init_mode(mode: Any) -> str:
    raw = str(mode if mode is not None else "embedded").strip().lower()
    if raw == "heavy":
        raw = "peer"
    if raw not in EFFECTIVE_MODES:
        raise ValueError("mode must be 'embedded', 'auto', or 'peer'")
    return raw


def _normalize_timeout(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT
    if not math.isfinite(number) or number <= 0:
        return DEFAULT_TIMEOUT
    return max(MIN_TIMEOUT, min(MAX_TIMEOUT, number))


def _bounded_int(value: Any, default: int, low: int, high: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


# ---------------------------------------------------------------------------
# peer registry helpers (read-only)
# ---------------------------------------------------------------------------

def _peer_base_url(peer: Any) -> str:
    """Validated LAN base URL for a peer, or an empty string."""
    raw = str(_field(peer, "url", "") or "").strip()
    if not raw or any(ch.isspace() or ord(ch) < 32 for ch in raw):
        return ""
    if not is_lan_url(raw):
        return ""
    try:
        parsed = urllib.parse.urlsplit(raw)
    except ValueError:
        return ""
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return ""
    if parsed.username is not None or parsed.password is not None:
        return ""
    if parsed.query or parsed.fragment:
        return ""
    if parsed.path not in ("", "/"):
        return ""
    try:
        port = parsed.port
    except ValueError:
        return ""
    if port is not None and not (1 <= port <= 65535):
        return ""
    return raw.rstrip("/")


def _peer_score(peer: Any) -> float:
    try:
        score = float(_field(peer, "score", 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0
    return score if math.isfinite(score) else 0.0


def _parse_envelope(
    envelope: Any,
    started: float,
    *,
    default_model: str = "",
    tool_names: Sequence[str] = (),
) -> Completion:
    """Turn an OpenAI-compatible response into a Completion."""
    if not isinstance(envelope, Mapping):
        raise PeerModelError("the model server returned an invalid answer")
    choices = envelope.get("choices")
    if not isinstance(choices, list) or not choices:
        raise PeerModelError("the model server returned no choices")
    first = choices[0] if isinstance(choices[0], Mapping) else {}
    message = first.get("message")
    if not isinstance(message, Mapping):
        raise PeerModelError("the model server returned no message")
    content = message.get("content") or ""
    if isinstance(content, list):
        content = "".join(
            str(part.get("text", ""))
            for part in content
            if isinstance(part, Mapping)
        )
    elif content is None:
        content = ""
    elif not isinstance(content, str):
        content = str(content)

    calls: List[ToolCall] = []
    raw_calls = message.get("tool_calls") or []
    if isinstance(raw_calls, list):
        for raw_call in raw_calls:
            if not isinstance(raw_call, Mapping):
                continue
            parsed = Message.from_api(
                {"role": "assistant", "tool_calls": [dict(raw_call)]}
            )
            calls.extend(parsed.tool_calls)

    if not calls and tool_names:
        try:
            from .protocol import parse_text_tool_calls, strip_tool_blocks

            calls = parse_text_tool_calls(content, tool_names)
            if calls:
                content = strip_tool_blocks(content)
        except Exception:
            pass

    usage = envelope.get("usage")
    if not isinstance(usage, Mapping):
        usage = {}

    def _int(name: str) -> int:
        try:
            return int(usage.get(name) or 0)
        except (TypeError, ValueError):
            return 0

    return Completion(
        text=content,
        tool_calls=calls,
        prompt_tokens=_int("prompt_tokens"),
        completion_tokens=_int("completion_tokens"),
        model=str(envelope.get("model") or default_model or ""),
        finish_reason=str(first.get("finish_reason") or ""),
        elapsed=max(0.0, time.time() - started),
    )


def _coerce_completion(value: Any, started: float) -> Completion:
    if isinstance(value, Completion):
        if value.elapsed <= 0:
            value.elapsed = max(0.0, time.time() - started)
        return value
    if isinstance(value, str):
        return Completion(text=value, elapsed=max(0.0, time.time() - started))
    if isinstance(value, Mapping):
        return _parse_envelope(value, started)
    text = getattr(value, "text", None)
    if isinstance(text, str):
        return Completion(
            text=text,
            tool_calls=list(getattr(value, "tool_calls", None) or []),
            prompt_tokens=int(getattr(value, "prompt_tokens", 0) or 0),
            completion_tokens=int(getattr(value, "completion_tokens", 0) or 0),
            model=str(getattr(value, "model", "") or ""),
            finish_reason=str(getattr(value, "finish_reason", "") or ""),
            elapsed=max(0.0, time.time() - started),
        )
    raise PeerModelError("the model returned an unsupported response")


def _invoke_chat(target: Any, messages: Sequence[Any], **kwargs: Any) -> Any:
    fn = getattr(target, "chat", None)
    if not callable(fn):
        if callable(target):
            fn = target
        else:
            raise PeerModelError("the model provider has no chat method")
    wanted = {
        key: value
        for key, value in kwargs.items()
        if value is not None
        and not (key in ("tools", "tool_names") and not value)
    }
    if not wanted:
        return fn(messages)
    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError):
        return fn(messages, **wanted)
    params = signature.parameters
    if any(param.kind == inspect.Parameter.VAR_KEYWORD for param in params.values()):
        return fn(messages, **wanted)
    filtered = {
        key: value
        for key, value in wanted.items()
        if key in params
        and params[key].kind
        in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
    }
    return fn(messages, **filtered)


def _build_peer_payload(
    messages: Sequence[Any],
    *,
    tools: Any = None,
    temperature: Any = None,
    max_tokens: Any = None,
) -> Dict[str, Any]:
    items: List[Dict[str, Any]] = []
    for message in messages:
        if hasattr(message, "to_api") and callable(message.to_api):
            items.append(message.to_api())
        elif isinstance(message, Mapping):
            items.append(copy.deepcopy(dict(message)))
        else:
            raise PeerModelError("messages must be Message objects or dictionaries")
    payload: Dict[str, Any] = {"messages": items, "stream": False}
    if temperature is not None:
        try:
            payload["temperature"] = float(temperature)
        except (TypeError, ValueError):
            pass
    if max_tokens is not None:
        try:
            payload["max_tokens"] = int(max_tokens)
        except (TypeError, ValueError):
            pass
    if tools:
        payload["tools"] = copy.deepcopy(list(tools))
        payload["tool_choice"] = "auto"
    return payload


# ---------------------------------------------------------------------------
# router
# ---------------------------------------------------------------------------

class RoutedProvider:
    """Provider-shaped adapter around :class:`ModelRouter`.

    ``chat()`` returns a normal ``Completion`` so existing code (lessons,
    coding helpers) can use the router without knowing about source metadata.
    The metadata is kept in ``router.last_result`` and ``self.last_result``.
    """

    def __init__(
        self,
        router: "ModelRouter",
        *,
        mode: Optional[str] = None,
        allow_peer: Optional[bool] = None,
        peer_name: Optional[str] = None,
        heavy: bool = False,
    ) -> None:
        self.router = router
        self.mode = mode
        self.allow_peer = allow_peer
        self.peer_name = peer_name
        self.heavy = bool(heavy)

    @property
    def last_result(self) -> Optional[Dict[str, Any]]:
        return self.router.last_result

    @property
    def last_source(self) -> Dict[str, Any]:
        return self.router.last_source

    def health(self) -> Tuple[bool, str]:
        """Cheap, side-effect-free health text for provider callers."""
        return True, self.router.describe()

    def chat(
        self,
        messages: Sequence[Any],
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_names: Sequence[str] = (),
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        cancel_event: Any = None,
        **kwargs: Any,
    ) -> Completion:
        # Allow call-time mode overrides only if a caller passes them, without
        # changing the router's saved defaults.
        mode = kwargs.pop("mode", self.mode)
        allow_peer = kwargs.pop("allow_peer", self.allow_peer)
        peer_name = kwargs.pop("peer_name", self.peer_name)
        result = self.router.chat_with_meta(
            messages,
            mode=mode,
            allow_peer=allow_peer,
            peer_name=peer_name,
            heavy=self.heavy,
            tools=tools,
            tool_names=tool_names,
            temperature=temperature,
            max_tokens=max_tokens,
            cancel_event=cancel_event,
        )
        return result.completion


class ModelRouter:
    """Choose the embedded model or an explicitly enabled trusted LAN peer."""

    def __init__(
        self,
        embedded_runtime: Any,
        fleet: Any = None,
        *,
        allow_peer: bool = False,
        mode: str = "embedded",
        peer_name: str = "",
        max_peers: int = DEFAULT_MAX_PEERS,
        timeout: Optional[float] = None,
        config: Any = None,
        peer_transport: Optional[Callable[[Any, Dict[str, Any], float], Any]] = None,
        overloaded_check: Optional[Callable[[Any], bool]] = None,
        max_queue_depth: int = DEFAULT_MAX_QUEUE_DEPTH,
    ) -> None:
        self.embedded = embedded_runtime
        self.fleet = fleet
        self.allow_peer = _as_bool(allow_peer, False)
        self.mode = _normalize_init_mode(mode)
        self.peer_name = _safe_label(peer_name)
        self.max_peers = _bounded_int(max_peers, DEFAULT_MAX_PEERS, 1, 8)
        self.config = config
        default_timeout = timeout
        if default_timeout is None and config is not None:
            default_timeout = getattr(config, "fleet_timeout", None)
        self.timeout = _normalize_timeout(default_timeout)
        if peer_transport is not None and not callable(peer_transport):
            raise TypeError("peer_transport must be callable")
        if overloaded_check is not None and not callable(overloaded_check):
            raise TypeError("overloaded_check must be callable")
        self.peer_transport = peer_transport
        self.overloaded_check = overloaded_check
        self.max_queue_depth = _bounded_int(
            max_queue_depth, DEFAULT_MAX_QUEUE_DEPTH, 1, 100
        )
        self._lock = threading.RLock()
        self._last_source: Dict[str, Any] = {}
        self._last_error = ""
        self._last_note = ""
        self._last_result: Optional[Dict[str, Any]] = None

    # -- saved state / metadata -----------------------------------------
    @property
    def last_source(self) -> Dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._last_source)

    @property
    def last_error(self) -> str:
        with self._lock:
            return self._last_error

    @property
    def last_note(self) -> str:
        with self._lock:
            return self._last_note

    @property
    def last_result(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self._last_result)

    def describe(self) -> str:
        state = "on" if self.allow_peer else "off"
        return f"model router: mode={self.mode}, LAN peer use {state}"

    def status(self) -> Dict[str, Any]:
        """Safe router state for a settings panel or diagnostics."""
        peers = self.peer_options()
        raw_peers = self._fleet_peers()
        with self._lock:
            last_source = copy.deepcopy(self._last_source) or None
            last_error = self._last_error
            last_note = self._last_note
            last_result = copy.deepcopy(self._last_result)
        return {
            "mode": self.mode,
            "allow_peer": bool(self.allow_peer),
            "peer_name": self.peer_name,
            "peer_count": len(raw_peers),
            "peers": peers,
            "last_source": last_source,
            "last_error": last_error,
            "last_note": last_note,
            "last_result": last_result,
        }

    def peer_options(self) -> List[Dict[str, Any]]:
        """Trusted private-LAN peer choices, without tokens or network calls."""
        result: List[Dict[str, Any]] = []
        secrets = self._known_secrets()
        for peer in self._fleet_peers():
            base = _peer_base_url(peer)
            if not base:
                continue
            name = _safe_error_text(_field(peer, "name", "peer") or "peer", secrets, 80)
            try:
                healthy = bool(_field(peer, "healthy", False))
            except Exception:
                healthy = False
            models: List[str] = []
            raw_models = _field(peer, "models", ()) or ()
            if isinstance(raw_models, (list, tuple)):
                models = [
                    _safe_error_text(item, secrets, 80)
                    for item in list(raw_models)[:8]
                    if str(item).strip()
                ]
            result.append(
                {
                    "name": name,
                    "endpoint_safe": _safe_endpoint(base),
                    "score": round(_peer_score(peer), 2),
                    "healthy": healthy,
                    "tier": _safe_error_text(_field(peer, "tier", "") or "", secrets, 40),
                    "models": models,
                }
            )
        result.sort(key=lambda item: (-float(item["score"]), str(item["name"]).casefold()))
        return result

    # -- routing API -----------------------------------------------------
    def provider(
        self,
        *,
        mode: Optional[str] = None,
        allow_peer: Optional[bool] = None,
        peer_name: Optional[str] = None,
        heavy: bool = False,
    ) -> RoutedProvider:
        return RoutedProvider(
            self,
            mode=mode,
            allow_peer=allow_peer,
            peer_name=peer_name,
            heavy=heavy,
        )

    def chat(self, messages: Sequence[Any], **kwargs: Any) -> Completion:
        """Drop-in chat call that returns a Completion.

        The source metadata from this call stays available in
        ``chat_with_meta()`` and ``last_result``.
        """
        return self.chat_with_meta(messages, **kwargs).completion

    def chat_with_meta(
        self,
        messages: Sequence[Any],
        *,
        mode: Optional[str] = None,
        allow_peer: Optional[bool] = None,
        peer_name: Optional[str] = None,
        heavy: bool = False,
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_names: Sequence[str] = (),
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        timeout: Optional[float] = None,
        cancel_event: Any = None,
    ) -> RouteResult:
        if not isinstance(messages, (list, tuple)) or not messages:
            raise ValueError("messages must be a non-empty list")
        effective_mode = _normalize_mode(mode, self.mode, heavy)
        peer_allowed = self._resolve_allow_peer(allow_peer)
        chosen_name = (
            self.peer_name
            if peer_name is None
            else _safe_label(peer_name)
        )
        temperature = self._generation_setting("temperature", temperature)
        max_tokens = self._generation_setting("max_tokens", max_tokens)
        seconds = _normalize_timeout(self.timeout if timeout is None else timeout)
        attempts: List[Dict[str, Any]] = []

        def try_embedded() -> Tuple[Optional[Completion], str, str]:
            started = time.time()
            try:
                target = self._embedded_target()
                raw = _invoke_chat(
                    target,
                    messages,
                    tools=tools,
                    tool_names=tool_names,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    cancel_event=cancel_event,
                )
                completion = _coerce_completion(raw, started)
                endpoint = self._embedded_endpoint(target)
                attempts.append({"kind": "embedded", "name": "embedded", "ok": True})
                return completion, endpoint, ""
            except Exception as exc:
                detail = _safe_error_text(exc, self._known_secrets())
                attempts.append(
                    {
                        "kind": "embedded",
                        "name": "embedded",
                        "ok": False,
                        "error": detail,
                    }
                )
                return None, "", detail

        def try_peer() -> Tuple[Optional[Completion], Optional[Dict[str, Any]], str]:
            if cancel_event is not None and cancel_event.is_set():
                return None, None, "chat request was cancelled"
            if not peer_allowed:
                attempts.append(
                    {
                        "kind": "peer",
                        "name": "",
                        "ok": False,
                        "skipped": True,
                        "error": "LAN peer use is off",
                    }
                )
                return None, None, "LAN peer use is off"
            candidates, reason = self._peer_candidates(chosen_name)
            if not candidates:
                safe_reason = _safe_error_text(
                    reason or "no trusted LAN peer is registered",
                    self._known_secrets(),
                    140,
                )
                attempts.append(
                    {
                        "kind": "peer",
                        "name": chosen_name,
                        "ok": False,
                        "skipped": True,
                        "error": safe_reason,
                    }
                )
                return None, None, safe_reason
            failures: List[str] = []
            payload: Optional[Dict[str, Any]] = None
            for peer in candidates:
                pname = _safe_label(_field(peer, "name", "peer") or "peer")
                base = _peer_base_url(peer)
                if not base:
                    detail = "the peer address is not a private LAN address"
                    attempts.append(
                        {
                            "kind": "peer",
                            "name": pname,
                            "ok": False,
                            "skipped": True,
                            "error": detail,
                        }
                    )
                    failures.append(f"{pname}: {detail}")
                    continue
                token = str(_field(peer, "token", "") or "")
                started = time.time()
                try:
                    if payload is None:
                        payload = _build_peer_payload(
                            messages,
                            tools=tools,
                            temperature=temperature,
                            max_tokens=max_tokens,
                        )
                    if self.peer_transport is not None:
                        envelope = self.peer_transport(peer, payload, seconds)
                    else:
                        envelope = self._http_peer_chat(peer, payload, seconds)
                    completion = _parse_envelope(
                        envelope,
                        started,
                        tool_names=tool_names,
                    )
                except Exception as exc:
                    detail = _safe_error_text(exc, self._known_secrets([token]))
                    attempts.append(
                        {
                            "kind": "peer",
                            "name": pname,
                            "ok": False,
                            "error": detail,
                        }
                    )
                    failures.append(f"{pname}: {detail}")
                    continue
                source = {
                    "kind": "peer",
                    "name": pname,
                    "endpoint_safe": _safe_endpoint(base),
                }
                attempts.append({"kind": "peer", "name": pname, "ok": True})
                return completion, source, ""
            return None, None, "; ".join(failures) or "no LAN peer answered"

        if effective_mode == "embedded":
            completion, endpoint, embedded_error = try_embedded()
            if completion is None:
                message = _safe_error_text(
                    f"the embedded model failed: {embedded_error}",
                    self._known_secrets(),
                )
                self._record_failure(message, attempts)
                raise RouterError(message, attempts)
            result = RouteResult(
                completion=completion,
                source={
                    "kind": "embedded",
                    "name": "embedded",
                    "endpoint_safe": endpoint,
                },
                mode="embedded",
                fallback=False,
                peer_enabled=peer_allowed,
                attempts=attempts,
            )
            self._record_result(result)
            return result

        if effective_mode == "peer":
            if not peer_allowed:
                attempts.append(
                    {
                        "kind": "peer",
                        "name": "",
                        "ok": False,
                        "skipped": True,
                        "error": "LAN peer use is off",
                    }
                )
                completion, endpoint, embedded_error = try_embedded()
                if completion is None:
                    message = _safe_error_text(
                        "LAN peer use is off and the embedded model failed: "
                        + embedded_error,
                        self._known_secrets(),
                    )
                    self._record_failure(message, attempts)
                    raise RouterError(message, attempts)
                result = RouteResult(
                    completion=completion,
                    source={
                        "kind": "embedded",
                        "name": "embedded",
                        "endpoint_safe": endpoint,
                    },
                    mode="peer",
                    fallback=True,
                    peer_enabled=False,
                    note="LAN peer use is off; used the embedded model.",
                    error="",
                    attempts=attempts,
                )
                self._record_result(result)
                return result

            completion, source, peer_error = try_peer()
            if completion is not None and source is not None:
                result = RouteResult(
                    completion=completion,
                    source=source,
                    mode="peer",
                    fallback=False,
                    peer_enabled=True,
                    attempts=attempts,
                )
                self._record_result(result)
                return result

            completion, endpoint, embedded_error = try_embedded()
            if completion is not None:
                result = RouteResult(
                    completion=completion,
                    source={
                        "kind": "embedded",
                        "name": "embedded",
                        "endpoint_safe": endpoint,
                    },
                    mode="peer",
                    fallback=True,
                    peer_enabled=True,
                    note="The LAN peer did not work; used the embedded model.",
                    error=peer_error,
                    attempts=attempts,
                )
                self._record_result(result)
                return result

            message = _safe_error_text(
                f"no LAN peer worked ({peer_error}) and the embedded model "
                f"failed ({embedded_error})",
                self._known_secrets(),
            )
            self._record_failure(message, attempts)
            raise RouterError(message, attempts)

        # auto mode
        if not peer_allowed:
            completion, endpoint, embedded_error = try_embedded()
            if completion is None:
                message = _safe_error_text(
                    f"the embedded model failed: {embedded_error}",
                    self._known_secrets(),
                )
                self._record_failure(message, attempts)
                raise RouterError(message, attempts)
            result = RouteResult(
                completion=completion,
                source={
                    "kind": "embedded",
                    "name": "embedded",
                    "endpoint_safe": endpoint,
                },
                mode="auto",
                fallback=False,
                peer_enabled=False,
                attempts=attempts,
            )
            self._record_result(result)
            return result

        ready, reason = self._embedded_readiness()
        if ready:
            completion, endpoint, embedded_error = try_embedded()
            if completion is not None:
                result = RouteResult(
                    completion=completion,
                    source={
                        "kind": "embedded",
                        "name": "embedded",
                        "endpoint_safe": endpoint,
                    },
                    mode="auto",
                    fallback=False,
                    peer_enabled=True,
                    attempts=attempts,
                )
                self._record_result(result)
                return result

            completion, source, peer_error = try_peer()
            if completion is not None and source is not None:
                result = RouteResult(
                    completion=completion,
                    source=source,
                    mode="auto",
                    fallback=True,
                    peer_enabled=True,
                    note="The embedded model failed; used a LAN peer.",
                    error=embedded_error,
                    attempts=attempts,
                )
                self._record_result(result)
                return result

            message = _safe_error_text(
                f"the embedded model failed ({embedded_error}) and no LAN peer "
                f"worked ({peer_error})",
                self._known_secrets(),
            )
            self._record_failure(message, attempts)
            raise RouterError(message, attempts)

        safe_reason = _safe_error_text(reason, self._known_secrets(), 160)
        attempts.append(
            {
                "kind": "embedded",
                "name": "embedded",
                "ok": False,
                "skipped": True,
                "error": safe_reason,
            }
        )
        completion, source, peer_error = try_peer()
        if completion is not None and source is not None:
            note = _safe_error_text(
                safe_reason[:1].upper() + safe_reason[1:] + "; used a LAN peer.",
                self._known_secrets(),
                220,
            )
            result = RouteResult(
                completion=completion,
                source=source,
                mode="auto",
                fallback=True,
                peer_enabled=True,
                note=note,
                attempts=attempts,
            )
            self._record_result(result)
            return result

        completion, endpoint, embedded_error = try_embedded()
        if completion is not None:
            result = RouteResult(
                completion=completion,
                source={
                    "kind": "embedded",
                    "name": "embedded",
                    "endpoint_safe": endpoint,
                },
                mode="auto",
                fallback=True,
                peer_enabled=True,
                note="No LAN peer worked; used the embedded model.",
                error=peer_error,
                attempts=attempts,
            )
            self._record_result(result)
            return result

        message = _safe_error_text(
            f"{safe_reason}; no LAN peer worked ({peer_error}); the embedded "
            f"model failed ({embedded_error})",
            self._known_secrets(),
        )
        self._record_failure(message, attempts)
        raise RouterError(message, attempts)

    # -- internals -------------------------------------------------------
    def _record_result(self, result: RouteResult) -> None:
        metadata = result.as_dict()
        with self._lock:
            self._last_result = metadata
            self._last_source = copy.deepcopy(result.source)
            self._last_error = result.error
            self._last_note = result.note

    def _record_failure(self, message: str, attempts: Sequence[Dict[str, Any]]) -> None:
        with self._lock:
            self._last_result = {
                "ok": False,
                "source": None,
                "error": message,
                "attempts": copy.deepcopy(list(attempts)),
            }
            self._last_source = {}
            self._last_error = message
            self._last_note = ""

    def _resolve_allow_peer(self, allow_peer: Optional[bool]) -> bool:
        if allow_peer is None:
            return bool(self.allow_peer)
        return _as_bool(allow_peer, False)

    def _generation_setting(self, name: str, value: Any) -> Any:
        if value is not None:
            return value
        if self.config is not None:
            return getattr(self.config, name, None)
        return None

    def _fleet_peers(self) -> List[Any]:
        fleet = self.fleet
        if fleet is None:
            return []
        if isinstance(fleet, (list, tuple)):
            return list(fleet)
        try:
            peers = getattr(fleet, "peers", None)
        except Exception:
            return []
        if peers is None:
            return []
        if isinstance(peers, (list, tuple)):
            return list(peers)
        try:
            return list(peers)
        except Exception:
            return []

    def _peer_candidates(self, peer_name: str) -> Tuple[List[Any], str]:
        raw = self._fleet_peers()
        if not raw:
            return [], "no trusted LAN peers are registered"
        wanted = _safe_label(peer_name).casefold()
        matched = []
        for peer in raw:
            name = _safe_label(_field(peer, "name", "") or "")
            if not name:
                continue
            if wanted and name.casefold() != wanted:
                continue
            matched.append(peer)
        if wanted and not matched:
            return [], f"LAN peer '{wanted}' is not in the trusted fleet"
        candidates = [peer for peer in matched if _peer_base_url(peer)]
        if not candidates:
            return [], "no usable private-LAN peer is registered"
        candidates.sort(
            key=lambda peer: (
                -_peer_score(peer),
                _safe_label(_field(peer, "name", "") or "").casefold(),
            )
        )
        limit = 1 if wanted else self.max_peers
        return candidates[:limit], ""

    def _known_secrets(self, extra: Sequence[str] = ()) -> List[str]:
        values: set = set()
        for item in extra:
            text = str(item or "")
            if text:
                values.add(text)
        for peer in self._fleet_peers():
            token = _field(peer, "token", "")
            if isinstance(token, str) and token:
                values.add(token)
        for obj in (self.config, getattr(self.embedded, "config", None)):
            if obj is not None:
                key = getattr(obj, "api_key", "")
                if isinstance(key, str) and key:
                    values.add(key)
        return sorted(values, key=len, reverse=True)

    def _embedded_target(self) -> Any:
        embedded = self.embedded
        if embedded is None:
            raise PeerModelError("no embedded model is configured")
        if callable(getattr(embedded, "chat", None)) or callable(embedded):
            return embedded
        provider_fn = getattr(embedded, "provider", None)
        if callable(provider_fn):
            provider = provider_fn()
            if provider is not None and (
                callable(getattr(provider, "chat", None)) or callable(provider)
            ):
                return provider
        raise PeerModelError("the embedded model provider is not available")

    def _embedded_endpoint(self, target: Any = None) -> str:
        for obj in (target, self.embedded):
            if obj is None:
                continue
            endpoint = getattr(obj, "endpoint", None)
            if isinstance(endpoint, str) and endpoint:
                safe = _safe_endpoint(endpoint)
                if safe:
                    return safe
        for obj in (self.embedded, target):
            if obj is None:
                continue
            status_fn = getattr(obj, "status", None)
            if callable(status_fn):
                try:
                    status = status_fn()
                except Exception:
                    status = None
                if isinstance(status, Mapping):
                    endpoint = status.get("endpoint")
                    if isinstance(endpoint, str) and endpoint:
                        safe = _safe_endpoint(endpoint)
                        if safe:
                            return safe
        return ""

    def _embedded_readiness(self) -> Tuple[bool, str]:
        status: Any = None
        status_fn = getattr(self.embedded, "status", None)
        if callable(status_fn):
            try:
                status = status_fn()
            except Exception as exc:
                detail = _safe_error_text(exc, self._known_secrets())
                return False, f"the embedded model status failed: {detail}"
            if isinstance(status, Mapping):
                state = str(status.get("state") or "").strip().lower()
                if state and state != "running":
                    return False, f"the embedded model is {state.replace('_', ' ')}"
                if status.get("overloaded") is True or status.get("busy") is True:
                    return False, "the embedded model is overloaded"
                queue = status.get("queue_depth")
                try:
                    depth = float(queue)
                except (TypeError, ValueError):
                    depth = None
                if depth is not None and math.isfinite(depth) and depth >= self.max_queue_depth:
                    return False, "the embedded model is busy"
        if self.overloaded_check is not None:
            try:
                if self.overloaded_check(status):
                    return False, "the embedded model is overloaded"
            except Exception:
                pass
        return True, ""

    def _http_peer_chat(
        self, peer: Any, payload: Dict[str, Any], timeout: float
    ) -> Any:
        base = _peer_base_url(peer)
        if not base:
            raise PeerModelError("the peer address is not a private LAN address")
        target = resolve_lan_url(base)
        if target is None:
            raise PeerModelError(
                "the peer address does not resolve to a private LAN address"
            )
        token = str(_field(peer, "token", "") or "")
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise PeerModelError(f"the request could not be encoded: {exc}") from None
        request = urllib.request.Request(
            f"{base}/fleet/v1/chat/completions",
            data=body,
            headers=headers,
            method="POST",
        )
        try:
            with pinned_http_opener(target).open(request, timeout=timeout) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise PeerModelError("the peer response was too large")
        except PeerModelError:
            raise
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:240]
            except Exception:
                detail = ""
            suffix = f": {detail}" if detail.strip() else ""
            raise PeerModelError(f"HTTP {exc.code}{suffix}") from None
        except (urllib.error.URLError, socket.timeout, TimeoutError) as exc:
            reason = getattr(exc, "reason", exc)
            raise PeerModelError(f"unreachable ({reason})") from None
        except OSError as exc:
            raise PeerModelError(f"the peer connection failed: {exc}") from None
        try:
            return json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            raise PeerModelError("the peer answer was not JSON") from None
