"""Settings and status owner for the Command Center loopback endpoint mode."""

from __future__ import annotations

import threading
import time
import urllib.parse
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from .control_peer_settings import (
    LOCAL_ENDPOINT_DEFAULTS,
    LOCAL_ENDPOINT_FIELDS,
    clean_local_endpoint_settings,
    default_local_endpoint_settings,
    load_peer_settings_mapping,
)
from .local_endpoint import (
    LocalEndpointError,
    check_loopback_endpoint,
    loopback_check_result,
    normalize_loopback_endpoint,
    resolve_loopback_endpoint,
    validate_loopback_model,
)

LOCAL_ENDPOINT_LIMITS = (
    "Loopback only: the host must be 127.0.0.1, localhost or ::1, and the URL must end with /v1.",
    "No API key, account, cloud fallback or telemetry.",
    "OffGrid does not start, stop, download or guard this external model server.",
    "Embedded model proof and the live resource guard do not cover it.",
)
LOCAL_ENDPOINT_ACTIVE_DESCRIPTION = (
    "Loopback local-model endpoint is active. This external server takes priority "
    "over the embedded model and the LAN peer. The embedded resource guard and "
    "model proof do not cover it."
)
_CONFIG_ERROR_CACHE_TTL = 5.0
_CONFIG_ERROR_CACHE_LIMIT = 32
_config_error_cache: Dict[Tuple[str, str], Tuple[float, str]] = {}
_config_error_lock = threading.Lock()


def clear_local_endpoint_status_cache() -> None:
    """Forget cached localhost status failures (used by tests)."""
    with _config_error_lock:
        _config_error_cache.clear()


def _is_localhost_url(url: str) -> bool:
    try:
        return (urllib.parse.urlsplit(url).hostname or "").lower() == "localhost"
    except ValueError:
        return False


def load_saved_local_endpoint(root: Path) -> Dict[str, Any]:
    """Read only the cleaned loopback endpoint fields from saved settings."""
    raw = load_peer_settings_mapping(root)
    if isinstance(raw, Mapping):
        return clean_local_endpoint_settings(raw)
    return default_local_endpoint_settings()


def local_endpoint_active(settings: Mapping[str, Any]) -> bool:
    return bool(settings.get("local_endpoint_enabled"))


def local_endpoint_config_error(settings: Mapping[str, Any]) -> str:
    raw_url = str(settings.get("local_endpoint_url") or "")
    raw_model = str(settings.get("local_endpoint_model") or "")
    use_cache = _is_localhost_url(raw_url)
    key = (raw_url, raw_model)
    now = time.monotonic()
    if use_cache:
        with _config_error_lock:
            cached = _config_error_cache.get(key)
        if cached is not None and cached[0] > now:
            return cached[1]
    try:
        url = normalize_loopback_endpoint(raw_url)
        validate_loopback_model(raw_model)
        resolve_loopback_endpoint(url)
        error = ""
    except LocalEndpointError as exc:
        error = str(exc)
    if use_cache:
        with _config_error_lock:
            # Cache failures only: a cached success could hide a DNS change.
            if error:
                for stale_key, (expiry, _detail) in list(_config_error_cache.items()):
                    if expiry <= now:
                        _config_error_cache.pop(stale_key, None)
                if key not in _config_error_cache and len(_config_error_cache) >= _CONFIG_ERROR_CACHE_LIMIT:
                    oldest = min(
                        _config_error_cache,
                        key=lambda item: _config_error_cache[item][0],
                    )
                    _config_error_cache.pop(oldest, None)
                _config_error_cache[key] = (now + _CONFIG_ERROR_CACHE_TTL, error)
            else:
                _config_error_cache.pop(key, None)
    return error


def apply_local_endpoint_update(
    settings: Mapping[str, Any], body: Mapping[str, Any]
) -> Dict[str, Any]:
    """Apply local-endpoint fields from a settings request, with validation."""
    updated = dict(settings)
    for key, default in LOCAL_ENDPOINT_DEFAULTS.items():
        updated.setdefault(key, default)
    if "local_endpoint_enabled" in body:
        if not isinstance(body.get("local_endpoint_enabled"), bool):
            raise LocalEndpointError("local_endpoint_enabled must be true or false")
        updated["local_endpoint_enabled"] = body["local_endpoint_enabled"]
    disabling = body.get("local_endpoint_enabled") is False
    if "local_endpoint_url" in body:
        raw_url = body.get("local_endpoint_url")
        if raw_url is None:
            raw_url = ""
        if not isinstance(raw_url, str):
            raise LocalEndpointError("local_endpoint_url must be text")
        if raw_url.strip():
            try:
                updated["local_endpoint_url"] = normalize_loopback_endpoint(raw_url)
            except LocalEndpointError:
                # Let a user turn off a saved invalid endpoint from the card.
                if disabling and raw_url.strip() == str(
                    settings.get("local_endpoint_url") or ""
                ):
                    updated["local_endpoint_url"] = raw_url.strip()
                else:
                    raise
        else:
            updated["local_endpoint_url"] = ""
    if "local_endpoint_model" in body:
        raw_model = body.get("local_endpoint_model")
        if raw_model is None:
            raw_model = ""
        if not isinstance(raw_model, str):
            raise LocalEndpointError("local_endpoint_model must be text")
        if raw_model.strip():
            try:
                updated["local_endpoint_model"] = validate_loopback_model(raw_model)
            except LocalEndpointError:
                if disabling and raw_model.strip() == str(
                    settings.get("local_endpoint_model") or ""
                ):
                    updated["local_endpoint_model"] = raw_model.strip()
                else:
                    raise
        else:
            updated["local_endpoint_model"] = ""
    if updated.get("local_endpoint_enabled"):
        url = str(updated.get("local_endpoint_url") or "")
        model = str(updated.get("local_endpoint_model") or "")
        if not url:
            raise LocalEndpointError(
                "a loopback endpoint URL is required before enabling it"
            )
        if not model:
            raise LocalEndpointError(
                "a model name is required before enabling the loopback endpoint"
            )
        if "local_endpoint_url" not in body:
            url = normalize_loopback_endpoint(url)
        if "local_endpoint_model" not in body:
            model = validate_loopback_model(model)
        updated["local_endpoint_url"] = url
        updated["local_endpoint_model"] = model
        resolve_loopback_endpoint(url)
    return updated


def run_local_endpoint_check(body: Mapping[str, Any]) -> Dict[str, Any]:
    """Validate a Check endpoint request and run the read-only model list GET."""
    allowed = {"local_endpoint_url", "local_endpoint_model"}
    unknown = sorted(set(body) - allowed)
    if unknown:
        raise LocalEndpointError(
            "unknown loopback endpoint field: " + ", ".join(unknown)
        )
    raw_url = body.get("local_endpoint_url")
    if not isinstance(raw_url, str) or not raw_url.strip():
        raise LocalEndpointError("local_endpoint_url is required")
    raw_model = body.get("local_endpoint_model")
    if raw_model is None:
        raw_model = ""
    if not isinstance(raw_model, str):
        raise LocalEndpointError("local_endpoint_model must be text")
    return normalize_local_endpoint_check_result(
        check_loopback_endpoint(raw_url, raw_model, timeout=5.0)
    )


def normalize_local_endpoint_check_result(result: Mapping[str, Any]) -> Dict[str, Any]:
    """Normalize check status fields for UI, CLI and logging consumers."""
    normalized = dict(result)
    reachable = bool(result.get("reachable"))
    model_checked = bool(result.get("model_checked")) and reachable
    model_found = bool(result.get("model_found")) if model_checked else None
    normalized["ok"] = reachable and (not model_checked or bool(model_found))
    normalized["reachable"] = reachable
    normalized["model_checked"] = model_checked
    normalized["model_found"] = model_found
    return normalized


def local_endpoint_failure_result(message: str, model: str = "") -> Dict[str, Any]:
    """Build the stable error result shape for an invalid check request."""
    result = loopback_check_result("", str(model or ""))
    result["model_checked"] = False
    result["model_found"] = None
    result["error"] = str(message or "")
    return result


def local_endpoint_change_event(
    previous: Mapping[str, Any],
    updated: Mapping[str, Any],
    previous_route: str,
    new_route: str,
) -> Optional[Tuple[str, str]]:
    """Return the activity title and detail for a route or endpoint change."""
    previous_endpoint = {key: previous.get(key) for key in LOCAL_ENDPOINT_FIELDS}
    updated_endpoint = {key: updated.get(key) for key in LOCAL_ENDPOINT_FIELDS}
    endpoint_changed = previous_endpoint != updated_endpoint
    if not endpoint_changed and previous_route == new_route:
        return None
    old_url = str(previous_endpoint.get("local_endpoint_url") or "")
    new_url = str(updated_endpoint.get("local_endpoint_url") or "")
    old_model = str(previous_endpoint.get("local_endpoint_model") or "")
    new_model = str(updated_endpoint.get("local_endpoint_model") or "")
    if not endpoint_changed:
        title = "Chat route changed"
        detail = f"Chat source changed from {previous_route} to {new_route}."
    elif updated_endpoint.get("local_endpoint_enabled"):
        if previous_route == "local_endpoint":
            title = "Loopback endpoint settings changed"
            detail = (
                f"Chat source stays loopback endpoint; URL {old_url or 'none'} -> {new_url}; "
                f"model {old_model or 'none'} -> {new_model}"
            )
        else:
            title = "Loopback endpoint enabled"
            detail = (
                f"Chat source changed from {previous_route} to loopback endpoint: "
                f"{new_model} at {new_url}"
            )
    elif previous_route == "local_endpoint" or previous_endpoint.get(
        "local_endpoint_enabled"
    ):
        title = "Loopback endpoint disabled"
        detail = f"Chat source changed from loopback endpoint to {new_route}."
    else:
        title = "Loopback endpoint settings changed"
        detail = f"Chat source stays {new_route}; loopback endpoint off."
    return title, detail


def local_endpoint_failure_detail(result: Mapping[str, Any]) -> str:
    """Build one redactable detail line for a failed loopback endpoint check."""
    parts = []
    if result.get("endpoint_safe"):
        parts.append(str(result["endpoint_safe"]))
    if result.get("model"):
        parts.append("model " + str(result["model"]))
    if result.get("error"):
        parts.append(str(result["error"]))
    elif result.get("message"):
        parts.append(str(result["message"]))
    return " · ".join(parts) or "check failed"


def local_endpoint_description(enabled: bool, error: str) -> str:
    if not enabled:
        return ""
    if error:
        return "loopback local-model endpoint needs attention: " + error
    return LOCAL_ENDPOINT_ACTIVE_DESCRIPTION


def local_endpoint_public_payload(settings: Mapping[str, Any]) -> Dict[str, Any]:
    enabled = local_endpoint_active(settings)
    error = local_endpoint_config_error(settings) if enabled else ""
    url = str(settings.get("local_endpoint_url") or "")
    model = str(settings.get("local_endpoint_model") or "")
    return {
        "local_endpoint_enabled": enabled,
        "local_endpoint_url": url,
        "local_endpoint_model": model,
        "local_endpoint_error": error,
        "local_endpoint": {
            "enabled": enabled,
            "active": enabled,
            "url": url,
            "model": model,
            "error": error,
            "limits": list(LOCAL_ENDPOINT_LIMITS),
        },
    }


__all__ = [
    "LOCAL_ENDPOINT_DEFAULTS",
    "LOCAL_ENDPOINT_FIELDS",
    "LOCAL_ENDPOINT_LIMITS",
    "apply_local_endpoint_update",
    "clean_local_endpoint_settings",
    "clear_local_endpoint_status_cache",
    "default_local_endpoint_settings",
    "local_endpoint_active",
    "local_endpoint_change_event",
    "local_endpoint_config_error",
    "local_endpoint_description",
    "local_endpoint_failure_detail",
    "local_endpoint_failure_result",
    "local_endpoint_public_payload",
    "load_saved_local_endpoint",
    "normalize_local_endpoint_check_result",
    "run_local_endpoint_check",
]
