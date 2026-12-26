"""Schema and safe persistence for Command Center peer and endpoint settings."""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Dict

from .local_endpoint import (
    MAX_ENDPOINT_LENGTH,
    MAX_MODEL_NAME_LENGTH,
    LocalEndpointError,
    normalize_loopback_endpoint,
)
from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file, write_private_text

LOCAL_ENDPOINT_DEFAULTS: Dict[str, Any] = {
    "local_endpoint_enabled": False,
    "local_endpoint_url": "",
    "local_endpoint_model": "",
}
LOCAL_ENDPOINT_FIELDS = frozenset(LOCAL_ENDPOINT_DEFAULTS)


class PeerSettingsError(ValueError):
    """Raised when saved peer settings cannot be written safely."""


def peer_settings_path(root: Path) -> Path:
    return Path(root).expanduser() / ".offgrid" / "command-center" / "peer-settings.json"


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


def default_peer_settings() -> Dict[str, Any]:
    settings: Dict[str, Any] = {
        "allow_peer": False,
        "mode": "embedded",
        "peer_name": "",
    }
    settings.update(default_local_endpoint_settings())
    return settings


def clean_peer_settings(raw: Any) -> Dict[str, Any]:
    settings = default_peer_settings()
    if not isinstance(raw, Mapping):
        return settings
    allow = raw.get("allow_peer")
    if isinstance(allow, bool):
        settings["allow_peer"] = allow
    mode = str(raw.get("mode") or "embedded").strip().lower()
    if mode in ("embedded", "auto", "peer"):
        settings["mode"] = mode
    name = raw.get("peer_name")
    if isinstance(name, str):
        cleaned_name = name.strip()
        if len(cleaned_name) <= 80 and not any(
            ord(ch) < 32 or ord(ch) == 127 for ch in cleaned_name
        ):
            settings["peer_name"] = cleaned_name
    settings.update(clean_local_endpoint_settings(raw))
    return settings


def load_peer_settings_mapping(root: Path) -> Any:
    """Read raw peer-settings JSON with symlink guards, or return None."""
    base = Path(root).expanduser()
    path = peer_settings_path(base)
    try:
        for guard in (base / ".offgrid", path.parent):
            if is_link_like(guard):
                return None
        if is_link_like(path) or not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return None


def load_peer_settings(root: Path) -> Dict[str, Any]:
    return clean_peer_settings(load_peer_settings_mapping(root))


def save_peer_settings(root: Path, settings: Mapping[str, Any]) -> None:
    base = Path(root).expanduser()
    state_dir = base / ".offgrid" / "command-center"
    for guard in (base / ".offgrid", state_dir):
        if is_link_like(guard):
            raise PeerSettingsError(
                "the command center state folder must not be a symlink or junction"
            )
        if guard.exists() and not guard.is_dir():
            raise PeerSettingsError("the command center state path is not a folder")
    path = peer_settings_path(base)
    if is_link_like(path) or path.is_dir():
        raise PeerSettingsError("the peer settings file is not a regular file")
    ensure_private_dir(state_dir)
    write_private_text(
        path,
        json.dumps(dict(settings), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )
    harden_file(path)
