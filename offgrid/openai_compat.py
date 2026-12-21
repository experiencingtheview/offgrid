"""Shared OpenAI-compatible chat payload and response helpers."""

from __future__ import annotations

import json
import queue
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .models import Completion, Message, ToolCall
from .protocol import parse_text_tool_calls, strip_tool_blocks


class ResponseParseError(ValueError):
    """An OpenAI-compatible response could not be parsed."""


def build_chat_payload(
    *,
    model: str = "",
    messages: Sequence[Message] = (),
    temperature: Any = 0.2,
    max_tokens: int = 1024,
    stream: bool = False,
    tools: Optional[List[Dict[str, Any]]] = None,
    include_tools: bool = True,
) -> Dict[str, Any]:
    """Build one chat/completions request body."""
    payload: Dict[str, Any] = {
        "messages": [message.to_api() for message in messages],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": bool(stream),
    }
    if model:
        payload["model"] = model
    if include_tools and tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    return payload


def parse_chat_completion(
    data: Any,
    *,
    model: str = "",
    tool_names: Sequence[str] = (),
    started: Optional[float] = None,
    empty_message: str = "",
) -> Completion:
    """Parse one non-stream or assembled streaming chat completion."""
    started_at = time.time() if started is None else started
    if not isinstance(data, dict):
        raise ResponseParseError("the model response is not a JSON object")
    choices = data.get("choices") or []
    if not isinstance(choices, list) or not choices:
        detail = json.dumps(data, ensure_ascii=False)[:300]
        raise ResponseParseError(
            empty_message or f"empty response from model server: {detail}"
        )
    first = choices[0] if isinstance(choices[0], dict) else {}
    message = first.get("message") if isinstance(first.get("message"), dict) else {}
    text = message.get("content") or ""
    if isinstance(text, list):
        text = "".join(
            str(part.get("text", "")) for part in text if isinstance(part, dict)
        )
    elif not isinstance(text, str):
        text = str(text)

    calls: List[ToolCall] = []
    for raw in message.get("tool_calls") or []:
        if not isinstance(raw, dict):
            continue
        parsed = Message.from_api({"role": "assistant", "tool_calls": [raw]})
        calls.extend(parsed.tool_calls)

    # Some small models emit a fenced tool block even when native tools were
    # offered. Parse it either way: a missed block would look like a silent stop.
    if not calls and tool_names:
        calls = parse_text_tool_calls(text, tool_names)
        if calls:
            text = strip_tool_blocks(text)

    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    try:
        prompt_tokens = int(usage.get("prompt_tokens") or 0)
    except (TypeError, ValueError):
        prompt_tokens = 0
    try:
        completion_tokens = int(usage.get("completion_tokens") or 0)
    except (TypeError, ValueError):
        completion_tokens = 0
    return Completion(
        text=text,
        tool_calls=calls,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        model=str(data.get("model") or model or ""),
        finish_reason=str(first.get("finish_reason") or ""),
        elapsed=time.time() - started_at,
    )


def _provider_error_type() -> type:
    # Imported lazily: providers imports this module for the shared helpers.
    from .providers import ProviderError

    return ProviderError


def _provider_error(message: str) -> Exception:
    return _provider_error_type()(message)


def run_cancellable(
    work: Callable[[], Any],
    cancel_event: Optional[threading.Event],
    *,
    thread_name: str,
    error_mapper: Optional[Callable[[BaseException], BaseException]] = None,
) -> Any:
    """Run blocking work in a daemon thread so cancel returns at once."""
    if cancel_event is None:
        return work()
    if cancel_event.is_set():
        raise _provider_error("chat request was cancelled")
    result_box: Dict[str, Any] = {}

    def worker_run() -> None:
        try:
            result_box["data"] = work()
        except BaseException as exc:  # noqa: BLE001 - returned to the caller
            result_box["error"] = exc

    worker = threading.Thread(target=worker_run, name=thread_name, daemon=True)
    worker.start()
    while worker.is_alive():
        if cancel_event.is_set():
            raise _provider_error("chat request was cancelled")
        worker.join(0.05)
    if cancel_event.is_set():
        raise _provider_error("chat request was cancelled")
    if "error" in result_box:
        exc = result_box["error"]
        if isinstance(exc, _provider_error_type()):
            raise exc
        if error_mapper is not None:
            raise error_mapper(exc) from None
        raise exc
    return result_box.get("data")


def stream_chat_completion(
    open_response: Callable[[], Any],
    *,
    url: str,
    model: str,
    cancel_event: Optional[threading.Event],
    stream_callback: Callable[[str], None],
    max_response: int,
    thread_name: str,
    error_mapper: Optional[Callable[[BaseException], BaseException]] = None,
    report_event_errors: bool = False,
    event_error_prefix: str = "the model endpoint reported an error: ",
) -> Dict[str, Any]:
    """Read OpenAI-compatible SSE chunks and pass text deltas to the caller."""
    if cancel_event is not None and cancel_event.is_set():
        raise _provider_error("chat request was cancelled")
    items: "queue.Queue[Any]" = queue.Queue()
    response_lock = threading.Lock()
    response_holder: Dict[str, Any] = {}
    response_closed = False

    def close_response() -> None:
        nonlocal response_closed
        with response_lock:
            response_closed = True
            response = response_holder.pop("response", None)
        if response is not None:
            try:
                response.close()
            except Exception:
                pass

    def read_response() -> None:
        try:
            with open_response() as response:
                with response_lock:
                    if response_closed:
                        return
                    response_holder["response"] = response
                try:
                    content_type = str(response.getheader("Content-Type") or "").lower()
                    if "text/event-stream" not in content_type:
                        raw = response.read(max_response + 1)
                        if len(raw) > max_response:
                            items.put(_provider_error("model server response is too large"))
                            return
                        items.put(("raw", raw))
                        return
                    total = 0
                    while True:
                        raw_line = response.readline()
                        if not raw_line:
                            break
                        total += len(raw_line)
                        if total > max_response:
                            items.put(_provider_error("model server response is too large"))
                            return
                        items.put(("line", raw_line))
                    items.put(("done", b""))
                finally:
                    with response_lock:
                        if response_holder.get("response") is response:
                            response_holder.pop("response", None)
        except BaseException as exc:  # noqa: BLE001 - passed to the main thread
            items.put(exc)

    worker = threading.Thread(target=read_response, name=thread_name, daemon=True)
    worker.start()
    text_parts: List[str] = []
    model_name = ""
    finish_reason = "stop"
    usage: Dict[str, Any] = {}

    def emit(chunk: str) -> None:
        stream_callback(chunk)

    try:
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise _provider_error("chat request was cancelled")
            try:
                item = items.get(timeout=0.05)
            except queue.Empty:
                if not worker.is_alive():
                    break
                continue
            if isinstance(item, BaseException):
                if isinstance(item, _provider_error_type()):
                    raise item
                if error_mapper is not None:
                    raise error_mapper(item) from None
                raise item
            kind, raw = item
            if kind == "done":
                break
            if kind == "raw":
                try:
                    parsed_body = json.loads(raw.decode("utf-8", errors="replace"))
                except ValueError:
                    raise _provider_error(f"{url} did not return JSON") from None
                if not isinstance(parsed_body, dict):
                    raise _provider_error(f"{url} did not return a JSON object")
                choices = parsed_body.get("choices") if isinstance(parsed_body, dict) else []
                first = (
                    choices[0]
                    if isinstance(choices, list) and choices and isinstance(choices[0], dict)
                    else {}
                )
                message = first.get("message") if isinstance(first.get("message"), dict) else {}
                content = message.get("content") if isinstance(message, dict) else ""
                if isinstance(content, str) and content:
                    text_parts.append(content)
                    if cancel_event is not None and cancel_event.is_set():
                        raise _provider_error("chat request was cancelled")
                    emit(content)
                return {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "".join(text_parts),
                            },
                            "finish_reason": str(first.get("finish_reason") or "stop"),
                        }
                    ],
                    "model": str(parsed_body.get("model") or model or ""),
                    "usage": parsed_body.get("usage") or {},
                }
            line = raw.decode("utf-8", errors="replace").strip()
            if not line or line.startswith(":"):
                continue
            if not line.startswith("data:"):
                continue
            payload_text = line[5:].strip()
            if payload_text == "[DONE]":
                break
            try:
                event = json.loads(payload_text)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            if report_event_errors:
                error_value = event.get("error")
                if error_value:
                    if isinstance(error_value, dict):
                        error_value = error_value.get("message") or json.dumps(error_value)
                    raise _provider_error(f"{event_error_prefix}{error_value}")
            event_model, event_finish, chunk, event_usage = extract_stream_event(event)
            if event_model:
                model_name = event_model
            if event_usage is not None:
                usage = event_usage
            if event_finish:
                finish_reason = event_finish
            if chunk:
                text_parts.append(chunk)
                if cancel_event is not None and cancel_event.is_set():
                    raise _provider_error("chat request was cancelled")
                emit(chunk)
        if cancel_event is not None and cancel_event.is_set():
            raise _provider_error("chat request was cancelled")
        return {
            "choices": [
                {
                    "message": {"role": "assistant", "content": "".join(text_parts)},
                    "finish_reason": finish_reason,
                }
            ],
            "model": model_name or model or "",
            "usage": usage,
        }
    finally:
        close_response()


def extract_stream_event(
    event: Any,
) -> Tuple[str, str, str, Optional[Dict[str, Any]]]:
    """Return model, finish reason, text delta and usage from one SSE event."""
    if not isinstance(event, dict):
        return "", "", "", None
    model = str(event.get("model") or "")
    raw_usage = event.get("usage")
    usage = raw_usage if isinstance(raw_usage, dict) else None
    choices = event.get("choices")
    if not isinstance(choices, list) or not choices:
        return model, "", "", usage
    choice = choices[0] if isinstance(choices[0], dict) else {}
    finish = str(choice.get("finish_reason") or "")
    delta = choice.get("delta") if isinstance(choice.get("delta"), dict) else {}
    chunk = delta.get("content")
    if not isinstance(chunk, str) or not chunk:
        message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
        chunk = message.get("content") if isinstance(message, dict) else ""
    if not isinstance(chunk, str):
        chunk = ""
    return model, finish, chunk, usage


__all__ = [
    "ResponseParseError",
    "build_chat_payload",
    "extract_stream_event",
    "parse_chat_completion",
    "run_cancellable",
    "stream_chat_completion",
]
