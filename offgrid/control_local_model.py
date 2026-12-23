"""Settings and status owner for the Command Center loopback endpoint mode."""

from __future__ import annotations

import copy
import threading
import time
import urllib.parse
from collections.abc import Mapping
from typing import Any, Dict, Tuple

from .local_endpoint import (
    MAX_ENDPOINT_LENGTH,
    MAX_MODEL_NAME_LENGTH,
    LocalEndpointError,
    check_loopback_endpoint,
    normalize_loopback_endpoint,
    resolve_loopback_endpoint,
    validate_loopback_model,
)

LOCAL_ENDPOINT_DEFAULTS: Dict[str, Any] = {
    "local_endpoint_enabled": False,
    "local_endpoint_url": "",
    "local_endpoint_model": "",
}
LOCAL_ENDPOINT_FIELDS = frozenset(LOCAL_ENDPOINT_DEFAULTS)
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


def default_local_endpoint_settings() -> Dict[str, Any]:
    return copy.deepcopy(LOCAL_ENDPOINT_DEFAULTS)


def clean_local_endpoint_settings(raw: Any) -> Dict[str, Any]:
    """Keep only safe local-endpoint fields from a saved settings mapping."""
    settings = default_local_endpoint_settings()
    if not isinstance(raw, Mapping):
        return settings
    enabled = raw.get("local_endpoint_enabled")
    if isinstance(enabled, bool):
        settings["local_endpoint_enabled"] = enabled
    url = raw.get("local_endpoint_url")
    if isinstance(url, str):
        cleaned_url = url.strip()
        if len(cleaned_url) <= MAX_ENDPOINT_LENGTH and not any(
            ord(ch) < 32 or ord(ch) == 127 for ch in cleaned_url
        ):
            try:
                cleaned_url = (
                    normalize_loopback_endpoint(cleaned_url) if cleaned_url else ""
                )
            except LocalEndpointError:
                pass
            settings["local_endpoint_url"] = cleaned_url
    model = raw.get("local_endpoint_model")
    if isinstance(model, str):
        cleaned_model = model.strip()
        if len(cleaned_model) <= MAX_MODEL_NAME_LENGTH and not any(
            ord(ch) < 32 or ord(ch) == 127 for ch in cleaned_model
        ):
            settings["local_endpoint_model"] = cleaned_model
    return settings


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
    return check_loopback_endpoint(raw_url, raw_model, timeout=5.0)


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
    "local_endpoint_config_error",
    "local_endpoint_description",
    "local_endpoint_public_payload",
    "run_local_endpoint_check",
]
