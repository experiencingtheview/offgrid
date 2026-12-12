"""Human-friendly names for local model endpoints.

A name is stored in the workspace so it travels with the project and is easy
to audit.  It is deliberately only a routing label: the model itself stays on
the local OpenAI-compatible server, and endpoints still have to pass OffGrid's
loopback rule unless the user explicitly allowed a remote host.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlsplit

from .config import Config
from .private import ensure_private_dir
from .providers import ProviderError, is_loopback

MAX_NAMED_MODELS = 32
NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,47}$")
MODEL_ID = "offgrid"


class ModelNameError(ValueError):
    """A name or endpoint cannot be stored."""


@dataclass(frozen=True)
class NamedModel:
    """One selectable label and the model server it routes to."""

    name: str
    endpoint: str
    model: str = ""

    def as_dict(self) -> Dict[str, str]:
        return {"name": self.name, "endpoint": self.endpoint, "model": self.model}


def _clean_name(value: Any) -> str:
    name = " ".join(str(value or "").strip().split())
    if not name:
        raise ModelNameError("give the model a name")
    if len(name) > 48:
        raise ModelNameError("model names are limited to 48 characters")
    if not NAME_PATTERN.fullmatch(name):
        raise ModelNameError(
            "model names use letters, numbers, spaces, dots, dashes and underscores"
        )
    if name.casefold() == MODEL_ID:
        raise ModelNameError(f"'{MODEL_ID}' is reserved for the default model")
    return name


def _clean_endpoint(value: Any, config: Config) -> str:
    endpoint = str(value or "").strip().rstrip("/")
    if not endpoint:
        raise ModelNameError("give the model server an endpoint")
    try:
        parsed = urlsplit(endpoint)
    except ValueError as exc:
        raise ModelNameError("model endpoint is not a valid URL") from exc
    if parsed.scheme not in ("http", "https") or not parsed.netloc or not parsed.hostname:
        raise ModelNameError("model endpoints must be http:// or https:// URLs")
    if parsed.username or parsed.password:
        raise ModelNameError(
            "do not put credentials in a model endpoint; keep the token in its own setting"
        )
    if parsed.query or parsed.fragment:
        raise ModelNameError("model endpoints cannot contain a query or fragment")
    try:
        parsed.port
    except ValueError as exc:
        raise ModelNameError("model endpoint has an invalid port") from exc
    if not is_loopback(endpoint) and not config.allow_remote:
        raise ModelNameError(
            "model endpoints must stay on this computer; pass --allow-remote "
            "only if you really mean to use another host"
        )
    return endpoint


def _clean_model(value: Any) -> str:
    model = str(value or "").strip()
    if len(model) > 200:
        raise ModelNameError("model identifiers are limited to 200 characters")
    return model


def _entry_from_dict(raw: Dict[str, Any], config: Config) -> NamedModel:
    return NamedModel(
        name=_clean_name(raw.get("name")),
        endpoint=_clean_endpoint(raw.get("endpoint"), config),
        model=_clean_model(raw.get("model")),
    )


class ModelRegistry:
    """The workspace's named models, loaded from ``.offgrid/models.json``."""

    def __init__(
        self,
        path: Path,
        entries: Sequence[NamedModel] = (),
        warnings: Sequence[str] = (),
        config: Optional[Config] = None,
    ) -> None:
        self.path = Path(path)
        self.entries: Tuple[NamedModel, ...] = tuple(entries)
        self.warnings: Tuple[str, ...] = tuple(warnings)
        self._config_for_validation = config

    @classmethod
    def load(cls, config: Config, workspace_root: Path) -> "ModelRegistry":
        session_dir = str(getattr(config, "session_dir", ".offgrid") or ".offgrid")
        path = Path(workspace_root) / session_dir / "models.json"
        if not path.is_file():
            return cls(path, config=config)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return cls(path, warnings=(f"could not read {path}: {exc}",), config=config)
        raw_entries: Any
        if isinstance(payload, list):
            raw_entries = payload
        elif isinstance(payload, dict):
            raw_entries = payload.get("models", [])
        else:
            raw_entries = []
        if not isinstance(raw_entries, list):
            return cls(path, warnings=(f"{path} does not contain a models list",), config=config)

        entries: List[NamedModel] = []
        warnings: List[str] = []
        seen = set()
        for index, raw in enumerate(raw_entries):
            if not isinstance(raw, dict):
                warnings.append(f"ignored model entry {index + 1}: expected an object")
                continue
            try:
                entry = _entry_from_dict(raw, config)
            except ModelNameError as exc:
                warnings.append(f"ignored model entry {index + 1}: {exc}")
                continue
            key = entry.name.casefold()
            if key in seen:
                warnings.append(f"ignored duplicate model name '{entry.name}'")
                continue
            seen.add(key)
            entries.append(entry)
            if len(entries) >= MAX_NAMED_MODELS:
                warnings.append(f"only the first {MAX_NAMED_MODELS} named models are used")
                break
        return cls(path, entries=entries, warnings=warnings, config=config)

    def names(self) -> Tuple[str, ...]:
        return tuple(entry.name for entry in self.entries)

    def resolve(self, name: str) -> Optional[NamedModel]:
        wanted = str(name or "").strip().casefold()
        if not wanted:
            return None
        for entry in self.entries:
            if entry.name.casefold() == wanted:
                return entry
        return None

    def add(self, name: Any, endpoint: Any, model: Any = "") -> NamedModel:
        config = self._config_for_validation or Config()
        entry = NamedModel(
            name=_clean_name(name),
            endpoint=_clean_endpoint(endpoint, config),
            model=_clean_model(model),
        )
        if self.resolve(entry.name):
            raise ModelNameError(f"a model named '{entry.name}' already exists")
        if len(self.entries) >= MAX_NAMED_MODELS:
            raise ModelNameError(f"at most {MAX_NAMED_MODELS} named models are allowed")
        self.entries = self.entries + (entry,)
        self.save()
        return entry

    def remove(self, name: str) -> bool:
        entry = self.resolve(name)
        if entry is None:
            return False
        self.entries = tuple(item for item in self.entries if item is not entry)
        self.save()
        return True

    def rename(self, old: Any, new: Any) -> NamedModel:
        entry = self.resolve(str(old or ""))
        if entry is None:
            raise ModelNameError(f"no model named '{old}'")
        renamed = NamedModel(
            name=_clean_name(new),
            endpoint=entry.endpoint,
            model=entry.model,
        )
        if renamed.name.casefold() == entry.name.casefold():
            if renamed.name != entry.name:
                self.entries = tuple(
                    renamed if item is entry else item for item in self.entries
                )
                self.save()
            return renamed
        if self.resolve(renamed.name):
            raise ModelNameError(f"a model named '{renamed.name}' already exists")
        self.entries = tuple(
            renamed if item is entry else item for item in self.entries
        )
        self.save()
        return renamed

    def save(self) -> None:
        payload = {"models": [entry.as_dict() for entry in self.entries]}
        try:
            ensure_private_dir(self.path.parent)
            descriptor, temporary_name = tempfile.mkstemp(
                prefix=self.path.name + ".",
                suffix=".tmp",
                dir=str(self.path.parent),
            )
        except OSError as exc:
            raise ModelNameError(f"could not save model names: {exc}") from exc
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(payload, handle, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.chmod(temporary, 0o600)
            except OSError:
                pass
            os.replace(temporary, self.path)
        except OSError as exc:
            try:
                temporary.unlink()
            except OSError:
                pass
            raise ModelNameError(f"could not save model names: {exc}") from exc

    def describe(self) -> str:
        return ", ".join(self.names()) or "(none)"


def load_registry(config: Config, workspace_root: Path) -> ModelRegistry:
    """Load a registry and attach the config used for endpoint validation."""

    return ModelRegistry.load(config, workspace_root)


def config_for_model(config: Config, entry: NamedModel) -> Config:
    """A copy of *config* that points at one named model."""

    return replace(
        config,
        endpoint=entry.endpoint,
        endpoints=(),
        model=entry.model,
    )


def parse_wake_phrase(text: str, registry: ModelRegistry) -> Tuple[Optional[NamedModel], str]:
    """Match ``hey <model name>`` at the start of *text*.

    Names are checked longest-first so "Ada Lovelace" wins over "Ada".  The
    phrase is case-insensitive and accepts a comma, colon or whitespace after
    the name.  The returned remainder is the request without the wake phrase.
    """

    raw = str(text or "").strip()
    if not raw:
        return None, ""
    folded = raw.casefold()
    if not folded.startswith("hey"):
        return None, raw
    after_hey = raw[3:]
    if after_hey and after_hey[0] not in " \t,:-":
        return None, raw
    after_hey = after_hey.lstrip(" \t,:-")
    entries = sorted(registry.entries, key=lambda item: len(item.name), reverse=True)
    for entry in entries:
        prefix = entry.name.casefold()
        if not after_hey.casefold().startswith(prefix):
            continue
        rest = after_hey[len(entry.name) :]
        if rest and rest[0] not in " \t,:-":
            continue
        return entry, rest.lstrip(" \t,:-").strip()
    return None, raw


__all__ = [
    "MAX_NAMED_MODELS",
    "MODEL_ID",
    "ModelNameError",
    "ModelRegistry",
    "NamedModel",
    "config_for_model",
    "load_registry",
    "parse_wake_phrase",
]
