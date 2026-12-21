"""Client for any OpenAI-compatible model server on localhost.

Covers llama.cpp (`llama-server`), Ollama, LM Studio, vLLM and
llama-cpp-python. Nothing here ever contacts a remote host unless the user has
explicitly opted in with --allow-remote.
"""

from __future__ import annotations

import http.client
import json
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Sequence, Union

from .config import CANDIDATE_ENDPOINTS, Config
from .models import Completion, Message
from .openai_compat import (
    ResponseParseError,
    build_chat_payload,
    parse_chat_completion,
    stream_chat_completion,
)

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "0.0.0.0", "host.docker.internal"}
MAX_RESPONSE = 8 * 1024 * 1024


class ProviderError(Exception):
    """Something went wrong talking to the local model server."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a model-server redirect to another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ProviderError(f"HTTP endpoint attempted a redirect ({code})")


def local_http_opener() -> urllib.request.OpenerDirector:
    """An opener for local services: no environment proxy and no redirects.

    Local model, home-automation and peer requests carry bearer tokens.  A
    proxy inherited from ``HTTP_PROXY`` must not see those tokens, and an HTTP
    redirect must not be able to move a request to another host.
    """

    return urllib.request.build_opener(_NoRedirect(), urllib.request.ProxyHandler({}))


def is_loopback(endpoint: str) -> bool:
    try:
        host = urllib.parse.urlparse(endpoint).hostname or ""
    except ValueError:
        return False
    return host.lower() in LOOPBACK_HOSTS


class LocalProvider:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.endpoint = config.resolved_endpoint()
        self.model = config.model
        self.native_tools: Optional[bool] = config.native_tools
        self._probed = False

        # An endpoint is not a general URL fetch: only HTTP(S) model servers
        # are valid.  This matters most with --allow-remote, where a file:// or
        # other urllib scheme would otherwise escape the loopback rule.
        try:
            parsed_endpoint = urllib.parse.urlparse(self.endpoint)
        except ValueError as exc:
            raise ProviderError("the model endpoint is not a valid URL") from exc
        if parsed_endpoint.scheme not in ("http", "https") or not parsed_endpoint.hostname:
            raise ProviderError("model endpoints must be http:// or https:// URLs")
        if parsed_endpoint.username or parsed_endpoint.password:
            raise ProviderError(
                "do not put credentials in a model endpoint; set the API key separately"
            )
        if parsed_endpoint.query or parsed_endpoint.fragment:
            raise ProviderError("model endpoints cannot contain a query or fragment")

        if not is_loopback(self.endpoint) and not config.allow_remote:
            raise ProviderError(
                f"endpoint {self.endpoint} is not on this machine. OffGrid is offline by design; "
                "pass --allow-remote only if you really want to talk to another host."
            )

    # -- transport -------------------------------------------------------
    def _request(
        self,
        path: str,
        payload: Optional[Dict[str, Any]] = None,
        timeout: Optional[int] = None,
        cancel_event: Optional[threading.Event] = None,
    ):
        if cancel_event is not None:
            return self._request_cancellable(path, payload, timeout, cancel_event)
        url = f"{self.endpoint}{path}"
        data = None
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
        try:
            with local_http_opener().open(
                request, timeout=timeout or self.config.request_timeout
            ) as response:
                raw = response.read(MAX_RESPONSE + 1)
            if len(raw) > MAX_RESPONSE:
                raise ProviderError("model server response is too large")
            body = raw.decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:800]
            except Exception:
                pass
            raise ProviderError(f"HTTP {exc.code} from {url}: {detail or exc.reason}") from None
        except urllib.error.URLError as exc:
            raise ProviderError(
                f"cannot reach {url} ({exc.reason}). Is the model server running? "
                "Try `offgrid doctor`."
            ) from None
        except (socket.timeout, TimeoutError):
            raise ProviderError(f"{url} timed out after {timeout or self.config.request_timeout}s") from None
        try:
            return json.loads(body)
        except ValueError:
            raise ProviderError(f"{url} did not return JSON: {body[:300]}") from None

    def _request_cancellable(
        self,
        path: str,
        payload: Optional[Dict[str, Any]],
        timeout: Optional[int],
        cancel_event: threading.Event,
    ):
        """Send one request in a worker thread so cancel returns at once."""
        url = f"{self.endpoint}{path}"
        if cancel_event.is_set():
            raise ProviderError("chat request was cancelled")
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ProviderError("model endpoints must be http:// or https:// URLs")
        host = parsed.hostname
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        target = parsed.path or "/"
        if parsed.query:
            target += "?" + parsed.query
        data = None
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        wait_seconds = timeout or self.config.request_timeout
        connection_cls = (
            http.client.HTTPSConnection
            if parsed.scheme == "https"
            else http.client.HTTPConnection
        )
        conn = connection_cls(host, port, timeout=wait_seconds)
        result_box: Dict[str, Any] = {}

        def run_request() -> None:
            try:
                conn.request("POST" if data is not None else "GET", target, body=data, headers=headers)
                response = conn.getresponse()
                raw = response.read(MAX_RESPONSE + 1)
                if response.status >= 400:
                    detail = raw[:800].decode("utf-8", errors="replace")
                    raise ProviderError(
                        f"HTTP {response.status} from {url}: {detail or response.reason}"
                    )
                if len(raw) > MAX_RESPONSE:
                    raise ProviderError("model server response is too large")
                try:
                    result_box["data"] = json.loads(raw.decode("utf-8", errors="replace"))
                except ValueError:
                    raise ProviderError(f"{url} did not return JSON") from None
            except BaseException as exc:  # noqa: BLE001 - returned to the caller
                result_box["error"] = exc

        worker = threading.Thread(target=run_request, name="offgrid-provider-request", daemon=True)
        worker.start()
        try:
            while worker.is_alive():
                if cancel_event.is_set():
                    raise ProviderError("chat request was cancelled")
                worker.join(0.05)
            if cancel_event.is_set():
                raise ProviderError("chat request was cancelled")
            if "error" in result_box:
                exc = result_box["error"]
                if isinstance(exc, ProviderError):
                    raise exc
                if isinstance(exc, (socket.timeout, TimeoutError)):
                    raise ProviderError(f"{url} timed out after {wait_seconds}s") from None
                raise ProviderError(
                    f"cannot reach {url} ({exc}). Is the model server running? Try `offgrid doctor`."
                ) from None
            return result_box.get("data")
        finally:
            try:
                conn.close()
            except OSError:
                pass

    # -- discovery -------------------------------------------------------
    def models(self) -> List[str]:
        payload = self._request("/models", timeout=10)
        entries = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(entries, list):
            return []
        return [str(item.get("id")) for item in entries if isinstance(item, dict) and item.get("id")]

    def health(self) -> tuple:
        try:
            names = self.models()
        except ProviderError as exc:
            return False, str(exc)
        if not names:
            return False, "server answered but reported no models"
        if not self.model:
            self.model = names[0]
        elif self.model not in names:
            return True, (
                f"reachable, but model '{self.model}' is not loaded. Available: {', '.join(names[:6])}"
            )
        return True, f"ok, model '{self.model}'"

    def _ensure_model(self) -> None:
        if self.model or self._probed:
            return
        self._probed = True
        try:
            names = self.models()
        except ProviderError:
            names = []
        self.model = names[0] if names else ""

    def _request_streaming(
        self,
        path: str,
        payload: Dict[str, Any],
        timeout: Optional[int],
        cancel_event: Optional[threading.Event],
        stream_callback: Callable[[str], None],
    ) -> Dict[str, Any]:
        """Read OpenAI-compatible SSE chunks and pass text deltas to the caller."""
        url = f"{self.endpoint}{path}"
        if cancel_event is not None and cancel_event.is_set():
            raise ProviderError("chat request was cancelled")
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ProviderError("model endpoints must be http:// or https:// URLs")
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        wait_seconds = timeout or self.config.request_timeout

        def open_response() -> Any:
            request = urllib.request.Request(
                url, data=data, headers=headers, method="POST"
            )
            try:
                return local_http_opener().open(request, timeout=wait_seconds)
            except urllib.error.HTTPError as exc:
                detail = ""
                try:
                    detail = exc.read().decode("utf-8", errors="replace")[:800]
                except Exception:
                    detail = ""
                raise ProviderError(
                    f"HTTP {exc.code} from {url}: {detail or exc.reason}"
                ) from None
            except urllib.error.URLError as exc:
                reason = getattr(exc, "reason", exc)
                if isinstance(exc, (socket.timeout, TimeoutError)) or isinstance(
                    reason, (socket.timeout, TimeoutError)
                ):
                    raise ProviderError(
                        f"{url} timed out after {wait_seconds}s"
                    ) from None
                raise ProviderError(
                    f"cannot reach {url} ({reason}). Is the model server running? "
                    "Try `offgrid doctor`."
                ) from None
            except (socket.timeout, TimeoutError):
                raise ProviderError(f"{url} timed out after {wait_seconds}s") from None

        def map_error(exc: BaseException) -> BaseException:
            if isinstance(exc, (socket.timeout, TimeoutError)):
                return ProviderError(f"{url} timed out after {wait_seconds}s")
            return ProviderError(
                f"cannot reach {url} ({exc}). Is the model server running? "
                "Try `offgrid doctor`."
            )

        return stream_chat_completion(
            open_response,
            url=url,
            model=self.model,
            cancel_event=cancel_event,
            stream_callback=stream_callback,
            max_response=MAX_RESPONSE,
            thread_name="offgrid-provider-stream",
            error_mapper=map_error,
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
        self._ensure_model()
        payload = build_chat_payload(
            model=self.model,
            messages=messages,
            temperature=self.config.temperature if temperature is None else temperature,
            max_tokens=max_tokens or self.config.max_tokens,
            stream=False,
            tools=tools,
            include_tools=self.native_tools is not False,
        )

        started = time.time()
        use_stream = callable(stream_callback) and not tools
        if use_stream:
            payload["stream"] = True
            streamed = self._request_streaming(
                "/chat/completions",
                payload,
                None,
                cancel_event,
                stream_callback,
            )
            return self._parse(
                streamed,
                text_protocol=self.native_tools is False,
                tool_names=tool_names,
                started=started,
            )
        try:
            data = self._request(
                "/chat/completions", payload, cancel_event=cancel_event
            )
        except ProviderError as exc:
            if cancel_event is not None and cancel_event.is_set():
                raise ProviderError("chat request was cancelled") from None
            message = str(exc).lower()
            if tools and self.native_tools is None and (
                "tool" in message or "function" in message or "400" in message or "422" in message
            ):
                # Server refuses native tools: fall back to the text protocol.
                self.native_tools = False
                data = self._request(
                    "/chat/completions",
                    {k: v for k, v in payload.items() if k not in ("tools", "tool_choice")},
                    cancel_event=cancel_event,
                )
            else:
                raise

        return self._parse(data, text_protocol=self.native_tools is False, tool_names=tool_names, started=started)

    def _parse(
        self,
        data: Dict[str, Any],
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
            )
        except ResponseParseError as exc:
            raise ProviderError(str(exc)) from None


class LoadBalancedProvider:
    """Round-robin across configured OpenAI-compatible model servers.

    The interface matches ``LocalProvider``. Each call goes to the next
    endpoint in order; if that endpoint fails, the call tries the others before
    reporting that every backend is unavailable. This is deliberately simple:
    it distributes calls and survives a dead server, but does not claim to
    measure queue depth or latency.
    """

    def __init__(self, config: Config, endpoints: Optional[Sequence[str]] = None) -> None:
        raw = endpoints if endpoints is not None else config.endpoints
        if isinstance(raw, str):
            raw = (raw,)
        seen = set()
        normalized = []
        for item in raw or ():
            endpoint = str(item or "").strip().rstrip("/")
            if endpoint and endpoint not in seen:
                seen.add(endpoint)
                normalized.append(endpoint)
        if not normalized:
            raise ProviderError("no endpoints configured for load balancing")

        self.config = config
        self.endpoints = tuple(normalized)
        self.backends: List[LocalProvider] = []
        for endpoint in self.endpoints:
            probe = Config(**config.as_dict())
            probe.endpoint = endpoint
            probe.endpoints = ()
            try:
                self.backends.append(LocalProvider(probe))
            except ProviderError as exc:
                raise ProviderError(f"balanced endpoint {endpoint}: {exc}") from None
        self.endpoint = self.endpoints[0]
        self.model = config.model
        self.native_tools = config.native_tools
        self._next = 0
        self._lock = threading.Lock()
        self.routes: Dict[str, int] = {}
        self.failures = 0

    @property
    def label(self) -> str:
        return f"{len(self.backends)} balanced endpoint(s)"

    def models(self) -> List[str]:
        names: List[str] = []
        for backend in self.backends:
            try:
                for name in backend.models():
                    if name not in names:
                        names.append(name)
            except ProviderError:
                continue
        return names

    def health(self) -> tuple:
        healthy = []
        unavailable = 0
        for backend in self.backends:
            ok, _message = backend.health()
            if ok:
                healthy.append(backend)
            else:
                unavailable += 1
        if not healthy:
            return False, "no balanced endpoint answered; check the servers and `offgrid doctor`"
        first = healthy[0]
        if first.model:
            self.model = first.model
        if self.native_tools is None and first.native_tools is not None:
            self.native_tools = first.native_tools
        detail = f"{len(healthy)}/{len(self.backends)} endpoint(s) ready"
        if unavailable:
            detail += f", {unavailable} unavailable"
        return True, detail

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
        if not self.backends:
            raise ProviderError("no balanced endpoints are available")
        count = len(self.backends)
        with self._lock:
            start = self._next
        errors: List[str] = []
        for offset in range(count):
            index = (start + offset) % count
            backend = self.backends[index]
            try:
                completion = backend.chat(
                    messages,
                    tools=tools,
                    tool_names=tool_names,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    cancel_event=cancel_event,
                    stream_callback=stream_callback,
                )
            except ProviderError as exc:
                if cancel_event is not None and cancel_event.is_set():
                    raise ProviderError("chat request was cancelled") from None
                self.failures += 1
                errors.append(f"{backend.endpoint}: {exc}")
                continue
            with self._lock:
                self._next = (index + 1) % count
                self.routes[backend.endpoint] = self.routes.get(backend.endpoint, 0) + 1
            self.native_tools = backend.native_tools
            if completion.model:
                self.model = completion.model
            return completion
        raise ProviderError("all balanced endpoints failed: " + "; ".join(errors))

    def _parse(
        self,
        data: Dict[str, Any],
        text_protocol: bool,
        tool_names: Sequence[str],
        started: float,
    ) -> Completion:
        """Match LocalProvider for FleetProvider's peer-response parsing."""
        return self.backends[0]._parse(data, text_protocol, tool_names, started)

    def summary(self) -> str:
        if not self.routes:
            return ""
        parts = [f"{count} on {endpoint}" for endpoint, count in sorted(self.routes.items())]
        text = "balance: " + ", ".join(parts)
        if self.failures:
            text += f" ({self.failures} failed attempt(s))"
        return text


def discover(config: Config, candidates: Sequence[str] = CANDIDATE_ENDPOINTS) -> List[tuple]:
    """Probe localhost for a running OpenAI-compatible server."""
    found: List[tuple] = []
    for endpoint in candidates:
        probe = Config(**config.as_dict())
        probe.endpoint = endpoint
        probe.endpoints = ()
        probe.request_timeout = 2
        try:
            provider = LocalProvider(probe)
        except ProviderError:
            continue
        try:
            names = provider.models()
        except ProviderError:
            continue
        found.append((endpoint, names))
    return found


def open_provider(config: Config) -> Union[LocalProvider, LoadBalancedProvider]:
    """Build a provider, autodiscovering a local endpoint if none was given."""
    if config.endpoints:
        return LoadBalancedProvider(config)
    if config.endpoint:
        return LocalProvider(config)
    for endpoint, names in discover(config):
        config.endpoint = endpoint
        if not config.model and names:
            config.model = names[0]
        return LocalProvider(config)
    # Nothing listening: hand back the default so the error message is useful.
    return LocalProvider(config)
