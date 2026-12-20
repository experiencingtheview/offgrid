"""Saved field packet presets for the OffGrid Command Center.

A preset stores only the choices for a field packet: card and checklist IDs,
saved note paths, manual IDs, an excerpt line limit and a title.  The file is
local private state and is encrypted while the private lock is locked.
"""

from __future__ import annotations

import copy
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from .control_packets import PacketError, normalize_packet_selection
from .private_state import read_private_json, utc_stamp, write_private_json
from .security_center import redact_secrets

PRESETS_FILENAME = "field-packet-presets.json"
MAX_PRESETS = 20
MAX_NAME_CHARS = 80
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
_SAVE_KEYS = frozenset(
    {"id", "name", "title", "cards", "checklists", "note_paths", "manual_ids", "manual_lines"}
)


class PacketPresetError(ValueError):
    """A saved field packet preset request was not valid."""


def _clean_name(value: Any) -> str:
    if not isinstance(value, str):
        raise PacketPresetError("name must be text")
    if any((ord(ch) < 32 and ch not in "\t") or ord(ch) == 127 for ch in value):
        raise PacketPresetError("name must not contain control characters")
    text = re.sub(r"\s+", " ", value).strip()
    if not text:
        raise PacketPresetError("preset name is required")
    if len(text) > MAX_NAME_CHARS:
        raise PacketPresetError(
            f"preset name is too long (maximum {MAX_NAME_CHARS} characters)"
        )
    try:
        text = redact_secrets(text, MAX_NAME_CHARS).strip()
    except Exception:  # noqa: BLE001 - keep the name bounded if redaction fails
        text = text[:MAX_NAME_CHARS]
    if not text:
        raise PacketPresetError("preset name is required")
    return text


class FieldPacketPresetStore:
    """Store up to 20 saved field packet presets in private local state."""

    def __init__(
        self, root: Path, clock: Optional[Callable[[], float]] = None
    ) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock or time.time
        self.path = self.root / ".offgrid" / "command-center" / PRESETS_FILENAME
        self._lock = threading.Lock()

    def _stamp(self) -> str:
        return utc_stamp(self.clock)

    @staticmethod
    def _public(row: Mapping[str, Any]) -> Dict[str, Any]:
        cards = list(row.get("cards") or [])
        checklists = list(row.get("checklists") or [])
        note_paths = list(row.get("note_paths") or [])
        manual_ids = list(row.get("manual_ids") or [])
        return {
            "id": str(row.get("id") or ""),
            "name": str(row.get("name") or ""),
            "title": str(row.get("title") or ""),
            "cards": cards,
            "checklists": checklists,
            "note_paths": note_paths,
            "manual_ids": manual_ids,
            "manual_lines": int(row.get("manual_lines") or 25),
            "private_items": bool(note_paths or manual_ids),
            "created_at": str(row.get("created_at") or ""),
            "updated_at": str(row.get("updated_at") or ""),
        }

    def _normalize_loaded(self, raw: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
        try:
            ident = str(raw.get("id") or "")
            if not _ID_RE.match(ident):
                return None
            name = _clean_name(raw.get("name"))
            selection = normalize_packet_selection(
                {key: raw[key] for key in _SAVE_KEYS if key not in {"id", "name"} and key in raw}
            )
        except (PacketError, PacketPresetError):
            return None
        return {
            "id": ident,
            "name": name,
            **selection,
            "created_at": str(raw.get("created_at") or "")[:40],
            "updated_at": str(raw.get("updated_at") or "")[:40],
        }

    def _read_unlocked(self) -> List[Dict[str, Any]]:
        raw = read_private_json(self.root, self.path)
        rows = raw.get("presets") if isinstance(raw, Mapping) else None
        if not isinstance(rows, list):
            return []
        presets: List[Dict[str, Any]] = []
        seen_ids = set()
        seen_names = set()
        for row in rows[:MAX_PRESETS]:
            if not isinstance(row, Mapping):
                continue
            clean = self._normalize_loaded(row)
            if clean is None:
                continue
            name_key = clean["name"].casefold()
            if clean["id"] in seen_ids or name_key in seen_names:
                continue
            seen_ids.add(clean["id"])
            seen_names.add(name_key)
            presets.append(clean)
        return presets

    def _write_unlocked(self, presets: List[Dict[str, Any]]) -> None:
        payload = {
            "version": 1,
            "presets": [
                {
                    "id": row["id"],
                    "name": row["name"],
                    "title": row["title"],
                    "cards": row["cards"],
                    "checklists": row["checklists"],
                    "note_paths": row["note_paths"],
                    "manual_ids": row["manual_ids"],
                    "manual_lines": row["manual_lines"],
                    "created_at": row.get("created_at", ""),
                    "updated_at": row.get("updated_at", ""),
                }
                for row in presets
            ],
        }
        write_private_json(
            self.root,
            self.path,
            payload,
            error_cls=PacketPresetError,
            invalid_message="the saved presets file must be a regular local file",
            failure_prefix="the saved presets could not be written",
        )

    def list(self) -> List[Dict[str, Any]]:
        with self._lock:
            presets = self._read_unlocked()
        presets.sort(
            key=lambda row: (str(row.get("updated_at") or ""), row.get("name", "").casefold()),
            reverse=True,
        )
        return [self._public(row) for row in presets]

    def save(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        if not isinstance(body, Mapping):
            raise PacketPresetError("preset request must be an object")
        unknown = sorted(set(body) - _SAVE_KEYS)
        if unknown:
            raise PacketPresetError(
                "unknown preset field: " + ", ".join(str(item) for item in unknown)
            )
        name = _clean_name(body.get("name"))
        selection = normalize_packet_selection(
            {key: body[key] for key in _SAVE_KEYS if key not in {"id", "name"} and key in body}
        )
        requested_id = body.get("id")
        if requested_id is not None:
            if not isinstance(requested_id, str) or not _ID_RE.match(requested_id):
                raise PacketPresetError("preset id is not valid")
        with self._lock:
            presets = self._read_unlocked()
            name_key = name.casefold()
            for row in presets:
                if row["id"] != requested_id and row["name"].casefold() == name_key:
                    raise PacketPresetError(
                        f'a preset named "{row["name"]}" already exists; choose another name'
                    )
            timestamp = self._stamp()
            if requested_id is not None:
                existing = next((row for row in presets if row["id"] == requested_id), None)
                if existing is None:
                    raise PacketPresetError("no saved preset has that id")
                existing.update(selection)
                existing["name"] = name
                existing["updated_at"] = timestamp
                if not existing.get("created_at"):
                    existing["created_at"] = timestamp
                saved = existing
            else:
                if len(presets) >= MAX_PRESETS:
                    raise PacketPresetError(
                        f"the preset limit is {MAX_PRESETS}; delete one before saving another"
                    )
                ident = f"fp-{secrets.token_hex(6)}"
                while any(row["id"] == ident for row in presets):
                    ident = f"fp-{secrets.token_hex(6)}"
                saved = {
                    "id": ident,
                    "name": name,
                    **selection,
                    "created_at": timestamp,
                    "updated_at": timestamp,
                }
                presets.append(saved)
            self._write_unlocked(presets)
        return self._public(copy.deepcopy(saved))

    def delete(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        if not isinstance(body, Mapping):
            raise PacketPresetError("preset delete request must be an object")
        allowed = {"id", "confirm"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise PacketPresetError(
                "unknown preset delete field: " + ", ".join(str(item) for item in unknown)
            )
        if body.get("confirm") is not True:
            raise PacketPresetError("confirm=true is required to delete a saved preset")
        ident = body.get("id")
        if not isinstance(ident, str) or not _ID_RE.match(ident):
            raise PacketPresetError("preset id is not valid")
        with self._lock:
            presets = self._read_unlocked()
            existing = next((row for row in presets if row["id"] == ident), None)
            if existing is None:
                raise PacketPresetError("no saved preset has that id")
            remaining = [row for row in presets if row["id"] != ident]
            self._write_unlocked(remaining)
        return {"id": ident, "name": existing["name"]}
