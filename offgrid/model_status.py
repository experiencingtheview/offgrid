"""One canonical shape for local model status in the Command Center.

Every route and UI view should describe the embedded model with the same keys.
This module only reads status data.  It never starts, provisions, or downloads
a model.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Mapping
from typing import Any, Dict, List

try:  # Keep this module usable in small tests without the full security stack.
    from .security_center import redact_secrets as _redact_secrets
except Exception:  # pragma: no cover - only used when the import fails
    _redact_secrets = None

MAX_MESSAGE_CHARS = 500
_MAX_MODELS = 100
_SECRET_KEY_RE = re.compile(
    r"(?:^|[-_.])(?:"
    r"token|tokens|secret|secrets|password|passwd|authorization|auth|"
    r"cookie|cookies|credential|credentials|api[_-]?key|apikey|"
    r"access[_-]?key|private[_-]?key|signing[_-]?key"
    r")(?:[-_.]|$)",
    re.IGNORECASE,
)
_ALLOWED_KEYS = frozenset(
    {
        "model_key",
        "model_label",
        "model_file",
        "runtime_found",
        "model_found",
        "models",
        "catalog",
        "guard",
        "provision",
        "peer",
        "gpu_enabled",
        "gpu_supported",
        "on_demand",
        "needs_provision",
        "endpoint",
        "owned",
        "running",
        "state",
        "message",
        "ok",
    }
)


def _is_secret_key(key: Any) -> bool:
    name = str(key or "")
    lowered = name.strip().lower()
    if not lowered:
        return False
    if lowered == "model_key":
        return False
    return bool(_SECRET_KEY_RE.search(name))


def _safe_text(value: Any, limit: int = 500) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list, tuple, set)):
        return ""
    text = str(value)
    text = "".join(ch if (ord(ch) >= 32 or ch in "\n\t") else " " for ch in text)
    text = text.strip()
    if _redact_secrets is not None:
        try:
            text = _redact_secrets(text, limit)
        except Exception:  # noqa: BLE001 - redaction must not break status
            text = text[:limit]
    return text[: max(0, int(limit))]


def _safe_message(value: Any) -> str:
    text = _safe_text(value, MAX_MESSAGE_CHARS)
    return text or ""


def _bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return bool(default)
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("1", "true", "yes", "on", "ready", "running"):
            return True
        if lowered in ("0", "false", "no", "off", "stopped", "missing"):
            return False
    return bool(value)


def _mapping(value: Any) -> Dict[str, Any]:
    """Return a plain dict from a mapping or a simple attribute object."""
    if isinstance(value, Mapping):
        return {key: item for key, item in value.items()}
    if value is None:
        return {}
    for method_name in ("as_dict", "to_dict"):
        method = getattr(value, method_name, None)
        if callable(method):
            try:
                result = method()
            except Exception:  # noqa: BLE001 - status must still render
                result = None
            if isinstance(result, Mapping):
                return {key: item for key, item in result.items()}
    data = getattr(value, "__dict__", None)
    if isinstance(data, Mapping):
        return {key: item for key, item in data.items() if not str(key).startswith("_")}
    return {}


def _safe_value(value: Any, depth: int = 0) -> Any:
    """Copy plain JSON-like data and drop secret-looking mapping keys."""
    if depth > 6:
        return None
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Mapping):
        out: Dict[str, Any] = {}
        for key, item in value.items():
            name = str(key)
            if _is_secret_key(name):
                continue
            out[name] = _safe_value(item, depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        return [_safe_value(item, depth + 1) for item in value[:_MAX_MODELS]]
    if isinstance(value, (bytes, bytearray)):
        return ""
    try:
        copied = copy.deepcopy(value)
    except Exception:  # noqa: BLE001 - unexpected objects become plain text
        return _safe_text(value, 300)
    if isinstance(copied, Mapping):
        return _safe_value(copied, depth + 1)
    if isinstance(copied, (list, tuple)):
        return [_safe_value(item, depth + 1) for item in copied[:_MAX_MODELS]]
    if isinstance(copied, (bool, int, float, str)) or copied is None:
        return copied
    return _safe_text(copied, 300)


def _dict_or_none(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, Mapping):
        clean = _safe_value(value)
        return clean if isinstance(clean, dict) else None
    data = _mapping(value)
    if data:
        clean = _safe_value(data)
        return clean if isinstance(clean, dict) else None
    return None


def _model_list(raw: Mapping[str, Any]) -> List[Any]:
    source = raw.get("models")
    if not isinstance(source, (list, tuple)):
        source = raw.get("catalog")
    if not isinstance(source, (list, tuple)):
        return []
    out: List[Any] = []
    for item in source[:_MAX_MODELS]:
        clean = _safe_value(item)
        if isinstance(clean, Mapping):
            out.append(dict(clean))
        elif clean is not None:
            out.append(clean)
    return out


def _state_from(raw: Mapping[str, Any], running: bool, runtime_found: bool, model_found: bool) -> str:
    state = _safe_text(raw.get("state"), 40).lower().replace("-", "_").replace(" ", "_")
    if state:
        return state
    if running:
        return "running"
    if runtime_found or model_found:
        return "stopped"
    return "unknown"


def normalize_model_status(raw: Any) -> Dict[str, Any]:
    """Return a fresh, safe, stable model status dictionary.

    ``raw`` may be ``None``, a mapping, or an object with a mapping-like
    ``as_dict``/``to_dict``/``__dict__``.  The input is never changed.
    """
    data = _mapping(raw)
    raw_ok = _bool(data.get("ok"), True) if data else False
    raw_state = _safe_text(data.get("state"), 40).lower()
    running = _bool(data.get("running"), raw_state in ("running", "ready", "started"))
    if raw_state in ("running", "ready", "started"):
        running = True
    runtime_found = _bool(data.get("runtime_found"), False)
    model_found = _bool(data.get("model_found"), False)
    state = _state_from(data, running, runtime_found, model_found)
    if state in ("running", "ready", "started"):
        running = True
    models = _model_list(data)
    result: Dict[str, Any] = {
        "ok": raw_ok,
        "state": state,
        "running": running,
        "runtime_found": runtime_found,
        "model_found": model_found,
        "model_key": _safe_text(data.get("model_key"), 80),
        "model_label": _safe_text(data.get("model_label"), 160),
        "model_file": _safe_text(data.get("model_file"), 240),
        "endpoint": _safe_text(data.get("endpoint"), 300),
        "owned": _bool(data.get("owned"), False),
        "on_demand": _bool(data.get("on_demand"), True),
        "needs_provision": _bool(
            data.get("needs_provision"),
            (not runtime_found) or (not model_found),
        ),
        "models": models,
        "catalog": copy.deepcopy(models),
        "guard": _dict_or_none(data.get("guard")),
        "message": _safe_message(data.get("message")),
        "provision": _dict_or_none(data.get("provision")),
        "peer": _dict_or_none(data.get("peer")),
        "gpu_enabled": _bool(data.get("gpu_enabled"), False),
        "gpu_supported": _bool(data.get("gpu_supported"), False),
    }
    # Preserve additional harmless fields (for example effective_limits,
    # log, or limits) without letting an extra field replace the canonical
    # shape or leak secret-like values.
    for key, value in data.items():
        name = str(key)
        if name in _ALLOWED_KEYS or _is_secret_key(name):
            continue
        if name not in result:
            result[name] = _safe_value(value)
    return result


def model_status_from_runtime(runtime: Any) -> Dict[str, Any]:
    """Read status from a runtime read-only.  Never starts or provisions it."""
    if runtime is None:
        empty = normalize_model_status(None)
        empty["ok"] = False
        empty["state"] = "unknown"
        return empty
    try:
        reader = getattr(runtime, "status", None)
        raw = reader() if callable(reader) else runtime
        result = normalize_model_status(raw)
        if not isinstance(raw, Mapping) and not _mapping(raw):
            result["ok"] = False
            if not result.get("state") or result.get("state") == "unknown":
                result["state"] = "unknown"
        return result
    except Exception as exc:  # noqa: BLE001 - status stays safe and useful
        fallback = normalize_model_status(None)
        fallback["ok"] = False
        fallback["state"] = "unknown"
        fallback["message"] = _safe_message("Model status could not be read: " + str(exc))
        return fallback


def _meaningful(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, dict, set)):
        return bool(value)
    return True


def merge_model_status(primary: Any, fallback: Any = None) -> Dict[str, Any]:
    """Combine two statuses, keeping primary data and filling gaps from fallback."""
    first = normalize_model_status(primary)
    second = normalize_model_status(fallback)
    merged = copy.deepcopy(second)

    for key in (
        "state",
        "model_key",
        "model_label",
        "model_file",
        "endpoint",
        "message",
        "guard",
        "provision",
        "peer",
    ):
        value = first.get(key)
        if key == "state" and not _meaningful(value):
            continue
        if key == "state" and value == "unknown" and _meaningful(second.get(key)) and second.get(key) != "unknown":
            continue
        if _meaningful(value):
            merged[key] = copy.deepcopy(value)

    if first.get("models"):
        merged["models"] = copy.deepcopy(first["models"])
    elif second.get("models"):
        merged["models"] = copy.deepcopy(second["models"])
    merged["catalog"] = copy.deepcopy(merged.get("models") or [])

    for key in ("runtime_found", "model_found", "gpu_enabled", "gpu_supported"):
        merged[key] = bool(first.get(key)) or bool(second.get(key))

    primary_state = str(first.get("state") or "unknown")
    primary_known = primary_state not in ("", "unknown")
    if primary_known:
        merged["running"] = bool(first.get("running"))
        merged["owned"] = bool(first.get("owned"))
        merged["on_demand"] = bool(first.get("on_demand"))
        merged["needs_provision"] = bool(first.get("needs_provision"))
    else:
        merged["running"] = bool(first.get("running")) or bool(second.get("running"))
        merged["owned"] = bool(first.get("owned")) or bool(second.get("owned"))
        merged["on_demand"] = bool(first.get("on_demand")) or bool(second.get("on_demand"))
        merged["needs_provision"] = bool(first.get("needs_provision")) and bool(
            second.get("needs_provision")
        )
        if second.get("state") not in ("", "unknown", None):
            merged["state"] = second.get("state")

    merged["ok"] = bool(first.get("ok")) or bool(second.get("ok"))
    if merged.get("running"):
        merged["state"] = "running"
    return normalize_model_status(merged)
