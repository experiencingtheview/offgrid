"""Explicit loopback-only OpenAI-compatible endpoint for Command Center chat.

This is an external local server such as Ollama on the same computer.  The
endpoint must use an allowed loopback host, is resolved once to loopback
addresses only, and every request uses the pinned addresses.  Redirects and
environment proxies are disabled.  No API key, account, cloud fallback or
telemetry is used.
"""

from __future__ import annotations

import difflib
import ipaddress
import json
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .lan_http import LanAddress, ResolvedLanUrl, pinned_http_opener
from .models import Completion, Message
from .openai_compat import (
    ResponseParseError,
    build_chat_payload,
    parse_chat_completion,
    run_cancellable,
    stream_chat_completion,
)
from .providers import MAX_RESPONSE, ProviderError

LOOPBACK_ENDPOINT_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
MAX_ENDPOINT_LENGTH = 300
MAX_MODEL_NAME_LENGTH = 160
MAX_LISTED_MODELS = 200
DEFAULT_TIMEOUT_SECONDS = 120.0
DEFAULT_MAX_TOKENS = 1024
EXTERNAL_MODEL_NOTE = (
    "external loopback endpoint; embedded model proof and resource guard do not cover it"
)


class LocalEndpointError(ValueError):
    """The loopback endpoint setting is not valid."""


def normalize_loopback_endpoint(raw: Any) -> str:
    """Return a strict loopback OpenAI-compatible base URL ending in /v1."""
    if not isinstance(raw, str):
        raise LocalEndpointError("a loopback endpoint URL is required")
    text = raw.strip()
    if not text:
        raise LocalEndpointError("a loopback endpoint URL is required")
    if len(text) > MAX_ENDPOINT_LENGTH:
        raise LocalEndpointError("the loopback endpoint URL is too long")
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise LocalEndpointError("the loopback endpoint URL is not valid")
    if "\\" in text:
        raise LocalEndpointError("the loopback endpoint URL is not valid")
    try:
        parsed = urllib.parse.urlsplit(text)
        port = parsed.port
    except ValueError:
        raise LocalEndpointError("the loopback endpoint URL is not valid") from None
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise LocalEndpointError("the loopback endpoint must use http:// or https://")
    if parsed.username or parsed.password:
        raise LocalEndpointError("do not put credentials in the loopback endpoint URL")
    if parsed.query or parsed.fragment:
        raise LocalEndpointError(
            "the loopback endpoint URL cannot contain a query or fragment"
        )
    host = (parsed.hostname or "").lower()
    if host not in LOOPBACK_ENDPOINT_HOSTS:
        raise LocalEndpointError(
            "the loopback endpoint host must be 127.0.0.1, localhost or ::1"
        )
    if port is not None and not (1 <= port <= 65535):
        raise LocalEndpointError("the loopback endpoint port is not valid")
    path = parsed.path or ""
    if path in ("", "/"):
        path = "/v1"
    elif path.rstrip("/") == "/v1":
        path = "/v1"
    else:
        raise LocalEndpointError("the loopback endpoint URL must end with /v1")
    host_part = f"[{host}]" if ":" in host else host
    netloc = host_part + (f":{port}" if port is not None else "")
    return f"{scheme}://{netloc}{path}"


def validate_loopback_model(raw: Any) -> str:
    """Return a clean model name for a loopback endpoint."""
    if not isinstance(raw, str):
        raise LocalEndpointError("a model name is required")
    text = raw.strip()
    if not text:
        raise LocalEndpointError("a model name is required")
    if len(text) > MAX_MODEL_NAME_LENGTH or any(
        ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in text
    ):
        raise LocalEndpointError("the model name is not valid")
    return text


def _is_loopback_address(raw: Any) -> bool:
    try:
        address = ipaddress.ip_address(str(raw).split("%", 1)[0])
    except ValueError:
        return False
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        address = mapped
    return bool(
        address.is_loopback
        and not address.is_unspecified
        and not address.is_multicast
    )


def resolve_loopback_endpoint(raw: Any) -> ResolvedLanUrl:
    """Validate *raw* and pin it to loopback addresses only."""
    url = normalize_loopback_endpoint(raw)
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or "").lower()
    port = parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else 80)
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        if not _is_loopback_address(literal):
            raise LocalEndpointError("the loopback endpoint host is not a loopback address")
        if isinstance(literal, ipaddress.IPv6Address):
            address = LanAddress(
                socket.AF_INET6,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                (str(literal), port, 0, 0),
            )
        else:
            address = LanAddress(
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                (str(literal), port),
            )
        return ResolvedLanUrl(
            url=url,
            scheme=parsed.scheme,
            host=host,
            port=port,
            addresses=(address,),
        )
    if host != "localhost":
        raise LocalEndpointError(
            "the loopback endpoint host must be 127.0.0.1, localhost or ::1"
        )
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError, ValueError):
        raise LocalEndpointError("localhost could not be resolved to a loopback address") from None
    addresses: List[LanAddress] = []
    seen = set()
    for info in infos or []:
        try:
            family, socktype, proto = int(info[0]), int(info[1]), int(info[2])
            sockaddr = tuple(info[4])
        except (IndexError, TypeError, ValueError):
            raise LocalEndpointError("localhost resolved to an invalid address") from None
        if not sockaddr or not _is_loopback_address(sockaddr[0]):
            raise LocalEndpointError("localhost resolved to a non-loopback address")
        key = (family, socktype, proto, sockaddr)
        if key in seen:
            continue
        seen.add(key)
        addresses.append(LanAddress(family, socktype, proto, sockaddr))
    if not addresses:
        raise LocalEndpointError("localhost did not resolve to a loopback address")
    return ResolvedLanUrl(
        url=url,
        scheme=parsed.scheme,
        host=host,
        port=port,
        addresses=tuple(addresses),
    )


class LoopbackEndpointProvider:
    """OpenAI-compatible chat client pinned to one validated loopback target."""

    def __init__(
        self,
        endpoint: str,
        model: str,
        *,
        request_timeout: Optional[float] = None,
    ) -> None:
        self._target = resolve_loopback_endpoint(endpoint)
        self.endpoint = self._target.url
        self.model = validate_loopback_model(model)
        timeout = request_timeout if request_timeout is not None else DEFAULT_TIMEOUT_SECONDS
        try:
            timeout_value = float(timeout)
        except (TypeError, ValueError):
            timeout_value = DEFAULT_TIMEOUT_SECONDS
        if timeout_value <= 0:
            timeout_value = DEFAULT_TIMEOUT_SECONDS
        self.request_timeout = timeout_value
        self.native_tools: Optional[bool] = None
        self.last_result: Optional[Dict[str, Any]] = None
        self.last_source: Dict[str, Any] = {
            "kind": "local_endpoint",
            "name": self.model,
            "endpoint_safe": self.endpoint,
        }

    # -- transport -------------------------------------------------------
    def _request_url(self) -> str:
        return f"{self.endpoint}/chat/completions"

    def _open(self, payload: Dict[str, Any], *, stream: bool = False) -> Any:
        url = self._request_url()
        try:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise ProviderError(f"the loopback request could not be encoded: {exc}") from None
        headers = {"Content-Type": "application/json"}
        if stream:
            headers["Accept"] = "text/event-stream"
        request = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            return pinned_http_opener(self._target).open(request, timeout=self.request_timeout)
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:800]
            except Exception:
                detail = ""
            suffix = f": {detail}" if detail.strip() else ""
            raise ProviderError(
                f"HTTP {exc.code} from the loopback model endpoint{suffix}"
            ) from None
        except (urllib.error.URLError, socket.timeout, TimeoutError) as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(exc, (socket.timeout, TimeoutError)) or isinstance(
                reason, (socket.timeout, TimeoutError)
            ):
                raise ProviderError(
                    f"the loopback model endpoint timed out after {self.request_timeout:g}s"
                ) from None
            raise ProviderError(
                f"cannot reach the loopback model endpoint ({reason}). "
                "Is the local model server running?"
            ) from None
        except OSError as exc:
            raise ProviderError(
                f"the loopback model endpoint connection failed ({exc})"
            ) from None

    def _request(
        self,
        payload: Dict[str, Any],
        *,
        cancel_event: Optional[threading.Event] = None,
    ) -> Dict[str, Any]:
        url = self._request_url()

        def read_once() -> Dict[str, Any]:
            with self._open(payload) as response:
                raw = response.read(MAX_RESPONSE + 1)
            if len(raw) > MAX_RESPONSE:
                raise ProviderError("the loopback model response is too large")
            try:
                data = json.loads(raw.decode("utf-8", errors="replace"))
            except ValueError:
                raise ProviderError(
                    f"{url} did not return JSON"
                ) from None
            if not isinstance(data, dict):
                raise ProviderError("the loopback model response is not a JSON object")
            return data

        data = run_cancellable(
            read_once,
            cancel_event,
            thread_name="offgrid-loopback-request",
            error_mapper=lambda exc: ProviderError(
                f"the loopback model request failed: {exc}"
            ),
        )
        return data if isinstance(data, dict) else {}

    def _request_streaming(
        self,
        payload: Dict[str, Any],
        cancel_event: Optional[threading.Event],
        stream_callback: Callable[[str], None],
    ) -> Dict[str, Any]:
        return stream_chat_completion(
            lambda: self._open(payload, stream=True),
            url=self._request_url(),
            model=self.model,
            cancel_event=cancel_event,
            stream_callback=stream_callback,
            max_response=MAX_RESPONSE,
            thread_name="offgrid-loopback-stream",
            error_mapper=lambda exc: ProviderError(
                f"the loopback model request failed: {exc}"
            ),
            report_event_errors=True,
            event_error_prefix="the loopback model endpoint reported an error: ",
        )

    # -- chat ------------------------------------------------------------
    def chat(
        self,
        messages: Sequence[Message],
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_names: Sequence[str] = (),
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        cancel_event: Optional[threading.Event] = None,
        stream_callback: Optional[Callable[[str], None]] = None,
    ) -> Completion:
        payload = build_chat_payload(
            model=self.model,
            messages=messages,
            temperature=0.2 if temperature is None else temperature,
            max_tokens=max_tokens or DEFAULT_MAX_TOKENS,
            stream=False,
            tools=tools,
            include_tools=self.native_tools is not False,
        )
        started = time.time()
        use_stream = callable(stream_callback) and not tools
        if use_stream:
            payload["stream"] = True
            data = self._request_streaming(payload, cancel_event, stream_callback)
        else:
            try:
                data = self._request(payload, cancel_event=cancel_event)
            except ProviderError as exc:
                if cancel_event is not None and cancel_event.is_set():
                    raise ProviderError("chat request was cancelled") from None
                message = str(exc).lower()
                if tools and self.native_tools is None and (
                    "tool" in message
                    or "function" in message
                    or "http 400" in message
                    or "http 422" in message
                ):
                    self.native_tools = False
                    retry_payload = {
                        key: value
                        for key, value in payload.items()
                        if key not in ("tools", "tool_choice")
                    }
                    data = self._request(retry_payload, cancel_event=cancel_event)
                else:
                    raise
        completion = self._parse(
            data,
            text_protocol=self.native_tools is False,
            tool_names=tool_names,
            started=started,
        )
        self.last_result = {
            "source": dict(self.last_source),
            "mode": "local_endpoint",
            "fallback": False,
            "note": EXTERNAL_MODEL_NOTE,
        }
        return completion

    def _parse(
        self,
        data: Dict[str, Any],
        *,
        text_protocol: bool,
        tool_names: Sequence[str],
        started: float,
    ) -> Completion:
        try:
            return parse_chat_completion(
                data,
                model=self.model,
                tool_names=tool_names,
                started=started,
                empty_message="empty response from the loopback model endpoint",
            )
        except ResponseParseError as exc:
            raise ProviderError(str(exc)) from None


def _listed_model_name(raw: Any) -> str:
    """Return a bounded safe model name from an endpoint listing, or empty."""
    if not isinstance(raw, str):
        return ""
    try:
        return validate_loopback_model(raw)
    except LocalEndpointError:
        return ""


def _model_is_listed(models: Sequence[str], model: str) -> bool:
    if model in models:
        return True
    if ":" not in model and f"{model}:latest" in models:
        return True
    if model.endswith(":latest") and model[:-7] in models:
        return True
    return False


def _model_parts(name: str) -> Tuple[str, str]:
    """Split a model name into a normalized base family and explicit tag."""
    value = name.strip().lower()
    base = value
    tag = ""
    if ":" in value:
        base, tag = value.rsplit(":", 1)
    if tag == "latest":
        tag = ""
    family = base.replace("_", "-").replace(" ", "-")
    return family, tag


def _model_family(name: str) -> str:
    return _model_parts(name)[0]


def _model_suggestions(
    models: Sequence[str], model: str, limit: int = 5
) -> List[str]:
    """Return bounded close model-name matches for a missing model."""
    target = model.strip().lower()
    target_family, target_tag = _model_parts(target)
    if not target_family:
        return []
    ranked: List[Tuple[int, float, int, str]] = []
    for index, raw_name in enumerate(models[:200]):
        name = str(raw_name).strip()
        if not name:
            continue
        lower = name.lower()
        family, tag = _model_parts(lower)
        if lower == target or (family == target_family and tag == target_tag):
            rank = 0
            score = 1.0
        elif target_tag and tag and target_tag != tag:
            # Different explicit tags can mean a different size or quantisation.
            continue
        elif target_family in family or family in target_family:
            rank = 1
            score = difflib.SequenceMatcher(None, target_family, family).ratio()
        else:
            score = difflib.SequenceMatcher(None, target_family, family).ratio()
            if score < 0.72:
                continue
            rank = 2
        ranked.append((rank, -score, index, name))
    ranked.sort()
    out: List[str] = []
    seen = set()
    for _rank, _score, _index, name in ranked:
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(name)
        if len(out) >= max(1, limit):
            break
    return out


def loopback_check_result(
    endpoint_safe: str, model: str = "", *, checked_at: str = ""
) -> Dict[str, Any]:
    """Return the stable shape for a loopback endpoint check result."""
    return {
        "ok": False,
        "reachable": False,
        "endpoint_safe": str(endpoint_safe or ""),
        "model": str(model or ""),
        "model_checked": bool(model),
        "model_found": False if model else None,
        "models": [],
        "model_count": 0,
        "suggestions": [],
        "message": "",
        "error": "",
        "checked_at": checked_at,
    }


def check_loopback_endpoint(
    raw_url: Any, raw_model: Any = "", *, timeout: float = 5.0
) -> Dict[str, Any]:
    """Read /models from a loopback endpoint without loading a model."""
    target = resolve_loopback_endpoint(raw_url)
    model = ""
    if raw_model is not None and str(raw_model).strip():
        model = validate_loopback_model(raw_model)
    result = loopback_check_result(
        target.url,
        model,
        checked_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    )
    url = f"{target.url}/models"
    try:
        request = urllib.request.Request(
            url, headers={"Accept": "application/json"}, method="GET"
        )
        with pinned_http_opener(target).open(request, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise ProviderError("the loopback model list is too large")
        try:
            payload = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            raise ProviderError("the loopback endpoint did not return JSON") from None
        if not isinstance(payload, dict):
            raise ProviderError("the loopback endpoint did not return a model list")
        raw_entries = payload.get("data")
        if not isinstance(raw_entries, list):
            raw_entries = payload.get("models")
        if not isinstance(raw_entries, list):
            raise ProviderError("the loopback endpoint did not return a model list")
        models: List[str] = []
        seen_models = set()
        for item in raw_entries:
            if len(models) >= MAX_LISTED_MODELS:
                break
            if isinstance(item, dict):
                name = item.get("id") or item.get("name") or item.get("model")
            else:
                name = item
            cleaned = _listed_model_name(name)
            if cleaned and cleaned not in seen_models:
                seen_models.add(cleaned)
                models.append(cleaned)
    except ProviderError as exc:
        result["error"] = str(exc)
        result["message"] = "The loopback endpoint could not be checked."
        return result
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:800]
        except Exception:
            detail = ""
        suffix = f": {detail}" if detail.strip() else ""
        result["error"] = f"HTTP {exc.code} from the loopback endpoint{suffix}"
        result["message"] = "The loopback endpoint could not be checked."
        return result
    except (urllib.error.URLError, socket.timeout, TimeoutError) as exc:
        reason = getattr(exc, "reason", exc)
        result["error"] = f"cannot reach the loopback endpoint ({reason})"
        result["message"] = "The loopback endpoint could not be checked."
        return result
    except OSError as exc:
        result["error"] = f"the loopback endpoint connection failed ({exc})"
        result["message"] = "The loopback endpoint could not be checked."
        return result
    result["ok"] = True
    result["reachable"] = True
    result["models"] = models[:50]
    result["model_count"] = len(models)
    if model:
        found = _model_is_listed(models, model)
        result["model_found"] = found
        if found:
            result["message"] = (
                "The loopback endpoint answered and lists " + model + "."
            )
        else:
            result["suggestions"] = _model_suggestions(models, model)
            result["message"] = (
                "The loopback endpoint answered, but it does not list " + model + "."
            )
    else:
        result["message"] = "The loopback endpoint answered."
    return result


__all__ = [
    "EXTERNAL_MODEL_NOTE",
    "LOOPBACK_ENDPOINT_HOSTS",
    "LocalEndpointError",
    "LoopbackEndpointProvider",
    "check_loopback_endpoint",
    "loopback_check_result",
    "normalize_loopback_endpoint",
    "resolve_loopback_endpoint",
    "validate_loopback_model",
]
