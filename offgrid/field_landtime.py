"""Time Machine for Your Land: local event capture, tag cycling and voice search.

OffGrid keeps a local timeline of land events.  At capture time a local NPU
tagger may add labels, routine events are kept and cycled into a local archive,
and the owner can search event metadata by typed words or a local voice query.

Honest limits:

* Everything stays on this machine in ``.offgrid/field/landtime.json`` and
  ``.offgrid/field/landtime/``.  There is no cloud, account or telemetry.
* The NPU tagger is an injected local callback.  OffGrid does not bundle an NPU
  model and has not tested real NPU hardware.  With no tagger, an event is
  saved without automatic tags and says so.
* OffGrid does not identify people, animals or vehicles.  Local labels are
  descriptive tags only, with no identity claim and no facial recognition.
* Voice search uses a local speech recognizer callback.  With no recognizer it
  says so and records no audio.  Searches read metadata only and never open or
  transcribe media.
* Captured media and metadata are stored unencrypted on this machine, so keep
  the device private.  Capture is off until the owner gives explicit consent.
* Routine cycling appends old routine event metadata to an archive file.  It
  never deletes owner media files or archived metadata.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from .field_log import FieldLogError, record as log_record
from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file
from .private_state import (
    iso_stamp,
    parse_iso_stamp,
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "landtime.json"
LANDTIME_SUBDIRECTORY = "landtime"
MEDIA_SUBDIRECTORY = "landtime/media"
ARCHIVE_FILENAME = "landtime/archive.jsonl"
SCHEMA_VERSION = 1

MAX_ID = 40
MAX_TITLE = 160
MAX_PLACE = 120
MAX_NOTE = 500
MAX_TAG = 40
MAX_TAGS = 12
MAX_QUERY = 500
MAX_EVENTS = 2000
MAX_ARCHIVE = 5000
MAX_MEDIA_BYTES = 100 * 1024 * 1024
DEFAULT_KEEP = 100
MIN_KEEP = 10
MAX_KEEP = 1000

ROUTINE_LABELS = frozenset(
    {
        "person",
        "car",
        "vehicle",
        "pet",
        "dog",
        "cat",
        "bird",
        "wind",
        "leaves",
        "rain",
        "tree",
        "shadow",
        "empty",
    }
)

LIMITS = (
    "Metadata and copied media stay local. The NPU tagger is an injected local "
    "callback; no NPU model is bundled and no real NPU hardware was tested. "
    "OffGrid makes no identity claims and does no facial recognition. Voice "
    "search uses a local speech recognizer callback or says one is not set up. "
    "Routine cycling archives old routine metadata and never deletes owner files."
)

PRIVACY_NOTE = (
    "Event metadata and copied media are stored unencrypted on this machine in "
    ".offgrid/field/landtime.json and .offgrid/field/landtime/. They never leave "
    "this machine. Keep the device private, get consent before recording people "
    "or private places, and copy the state folder yourself for a backup."
)

NO_TAGGER_MESSAGE = (
    "No local NPU tagger is set up. Event saved without automatic tags. "
    "Nothing was sent to the cloud."
)

TAGGER_OK_MESSAGE = (
    "Tagged locally at capture. No cloud service and no identity claim."
)

NO_LISTENER_MESSAGE = (
    "No local speech recognizer is set up. The voice query was not recorded. "
    "Type the search words instead."
)

VOICE_SEARCH_NOTE = "Searched local event metadata only. Audio was not uploaded."

SOURCES_NOTE = (
    "This tool makes no safety claims and cites no hazard sources. It is a local "
    "event journal with privacy limits stated above."
)


class LandTimeError(ValueError):
    """An event, media file or query was not valid."""


def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).split())
    return text[:limit]


def _require_text(value: Any, label: str, limit: int) -> str:
    text = _clean(value, limit)
    if not text:
        raise LandTimeError(f"{label} cannot be empty")
    return text


def _normalize_tags(
    values: Any,
    *,
    limit: int = MAX_TAGS,
    strict: bool = False,
) -> List[str]:
    if values is None:
        return []
    if isinstance(values, str):
        parts: Iterable[Any] = values.split(",")
    elif isinstance(values, (list, tuple, set)):
        parts = values
    else:
        if strict:
            raise LandTimeError("tags must be a list of short words")
        return []
    tags: List[str] = []
    seen = set()
    for raw in parts:
        if raw is None:
            continue
        text = _clean(raw, MAX_TAG).lower()
        if not text:
            continue
        if text.casefold() in seen:
            continue
        seen.add(text.casefold())
        tags.append(text)
        if len(tags) > limit:
            if strict:
                raise LandTimeError(f"an event can have at most {MAX_TAGS} tags")
            tags.pop()
            break
    return tags


def _check_keep(value: Any) -> int:
    if isinstance(value, bool) or value is None:
        raise LandTimeError(
            f"keep must be a whole number between {MIN_KEEP} and {MAX_KEEP}"
        )
    try:
        keep = int(value)
    except (TypeError, ValueError):
        raise LandTimeError(
            f"keep must be a whole number between {MIN_KEEP} and {MAX_KEEP}"
        ) from None
    if keep != value or keep < MIN_KEEP or keep > MAX_KEEP:
        raise LandTimeError(
            f"keep must be a whole number between {MIN_KEEP} and {MAX_KEEP}"
        )
    return keep


def _safe_ext(value: Any) -> str:
    suffix = Path(str(value or "")).suffix.lower()
    if re.fullmatch(r"\.[a-z0-9]{1,8}", suffix):
        return suffix
    return ".bin"


def _stamp(value: Any, clock: Optional[Callable[[], float]]) -> str:
    text = str(value or "").strip()
    if not text:
        return utc_stamp(clock)
    parsed = parse_iso_stamp(text)
    if parsed is None:
        raise LandTimeError("at must be an ISO date and time, for example 2026-12-21T08:00:00Z")
    return iso_stamp(parsed)


def _state_path(root: Path) -> Path:
    return root / STATE_DIRECTORY / STATE_FILENAME


def _landtime_dir(root: Path) -> Path:
    directory = root / STATE_DIRECTORY / LANDTIME_SUBDIRECTORY
    for guard in (
        root / ".offgrid",
        root / STATE_DIRECTORY,
        directory,
    ):
        if is_link_like(guard):
            raise LandTimeError("the land time folder must not be a symbolic link")
        if guard.exists() and not guard.is_dir():
            raise LandTimeError("the land time path is not a folder")
    return directory


def _media_dir(root: Path) -> Path:
    directory = root / STATE_DIRECTORY / MEDIA_SUBDIRECTORY
    for guard in (
        root / ".offgrid",
        root / STATE_DIRECTORY,
        root / STATE_DIRECTORY / LANDTIME_SUBDIRECTORY,
        directory,
    ):
        if is_link_like(guard):
            raise LandTimeError("the land time media folder must not be a symbolic link")
        if guard.exists() and not guard.is_dir():
            raise LandTimeError("the land time media path is not a folder")
    return directory


def _archive_path(root: Path) -> Path:
    _landtime_dir(root)
    return root / STATE_DIRECTORY / ARCHIVE_FILENAME


def _empty_state() -> Dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "capture_enabled": False,
        "consent": False,
        "keep": DEFAULT_KEEP,
        "events": [],
        "last_voice_query": "",
    }


def _load_state(root: Path) -> Dict[str, Any]:
    state = _empty_state()
    raw = read_private_json(root, _state_path(root))
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    state["consent"] = bool(raw.get("consent", False))
    state["capture_enabled"] = bool(raw.get("capture_enabled", False)) and state["consent"]
    try:
        state["keep"] = _check_keep(raw.get("keep", DEFAULT_KEEP))
    except LandTimeError:
        state["keep"] = DEFAULT_KEEP
    events = raw.get("events")
    if isinstance(events, list):
        rows = [dict(item) for item in events if isinstance(item, Mapping)]
        if len(rows) > MAX_EVENTS:
            _append_archive(root, rows[:-MAX_EVENTS])
            rows = rows[-MAX_EVENTS:]
        state["events"] = rows
    state["last_voice_query"] = _clean(raw.get("last_voice_query"), MAX_QUERY)
    return state


def _read_archive(root: Path) -> List[Dict[str, Any]]:
    path = _archive_path(root)
    if is_link_like(path) or not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    rows: List[Dict[str, Any]] = []
    for line in text.splitlines()[-MAX_ARCHIVE:]:
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, Mapping):
            row = dict(item)
            row["archived"] = True
            rows.append(row)
    return rows


def _append_archive(root: Path, rows: Iterable[Mapping[str, Any]]) -> int:
    path = _archive_path(root)
    if is_link_like(path) or (path.exists() and not path.is_file()):
        raise LandTimeError("the land time archive path is not safe to write")
    ensure_private_dir(path.parent)
    try:
        with path.open("a", encoding="utf-8") as handle:
            for row in rows:
                payload = dict(row)
                payload["archived"] = True
                handle.write(
                    json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n"
                )
        harden_file(path)
    except OSError as exc:
        raise LandTimeError(f"the land time archive could not be saved: {exc}") from None
    return len(_read_archive(root))


def format_event(event: Mapping[str, Any]) -> str:
    """Plain details for one event."""
    lines = [f"Event {event.get('id', '')}: {event.get('title', '')}"]
    if event.get("at"):
        lines.append(f"  When: {event['at']}")
    if event.get("place"):
        lines.append(f"  Place: {event['place']}")
    lines.append("  Routine: " + ("yes" if event.get("routine") else "no"))
    tags = event.get("tags") or []
    lines.append("  Tags: " + (", ".join(str(tag) for tag in tags) if tags else "none"))
    if event.get("tag_status"):
        status = str(event["tag_status"])
        if status == "local_npu":
            status = "local NPU tagger"
        elif status == "unavailable":
            status = "unavailable"
        lines.append(f"  Tagging: {status}")
    if event.get("tagger_message"):
        lines.append(f"  Tagger note: {event['tagger_message']}")
    if event.get("note"):
        lines.append(f"  Note: {event['note']}")
    if event.get("media_file"):
        lines.append(
            f"  Media: {event.get('media_file', '')} "
            f"({event.get('bytes', 0)} bytes, sha256 {str(event.get('sha256', ''))[:16]}...)"
        )
    else:
        lines.append("  Media: metadata only")
    if event.get("archived"):
        lines.append("  Archived: yes (routine cycle)")
    lines.append("  " + PRIVACY_NOTE)
    return "\n".join(lines)


def format_status(data: Mapping[str, Any]) -> str:
    lines = [
        "Time Machine for Your Land",
        "Capture: " + ("on" if data.get("capture_enabled") else "off"),
        "Consent: " + ("given" if data.get("consent") else "not given"),
        f"Active events: {data.get('events', 0)} "
        f"(routine {data.get('routine_active', 0)}, non-routine {data.get('nonroutine_active', 0)})",
        f"Archived routine events: {data.get('archived', 0)}",
        f"Routine events kept active: {data.get('keep', DEFAULT_KEEP)}",
        str(data.get("limits", LIMITS)),
        "Privacy: " + str(data.get("privacy_note", PRIVACY_NOTE)),
        str(data.get("sources_note", SOURCES_NOTE)),
    ]
    return "\n".join(lines)


def format_results(data: Mapping[str, Any]) -> str:
    if isinstance(data, list):
        data = {"results": data, "query": ""}
    rows = list(data.get("results") or [])
    query = str(data.get("query") or "")
    if data.get("ok") is False:
        return str(data.get("message") or "The search did not run.")
    if not rows:
        return f"No events match {query!r}." if query else "No events saved yet."
    lines = [f"{len(rows)} event(s) match {query!r}:" if query else f"{len(rows)} event(s):"]
    for row in rows:
        tags = ", ".join(str(tag) for tag in (row.get("tags") or []))
        extra = f" [{tags}]" if tags else ""
        archived = " (archived)" if row.get("archived") else ""
        lines.append(f"- {row.get('id', '')} {row.get('at', '')}: {row.get('title', '')}{extra}{archived}")
    if data.get("note"):
        lines.append(str(data["note"]))
    return "\n".join(lines)


class LandTime:
    """Local land event journal with optional local tagger and voice listener."""

    def __init__(
        self,
        root: Any,
        *,
        clock: Optional[Callable[[], float]] = None,
        tagger: Optional[Callable[..., Any]] = None,
        listener: Optional[Callable[..., Any]] = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock
        self.tagger = tagger
        self.listener = listener
        self._state = _load_state(self.root)

    # -- state -------------------------------------------------------------
    def _save(self) -> None:
        path = _state_path(self.root)
        if not safe_state_path(self.root, path):
            raise LandTimeError("the land time state path is not safe to write")
        events = [dict(event) for event in self._state["events"]]
        if len(events) > MAX_EVENTS:
            _append_archive(self.root, events[:-MAX_EVENTS])
            events = events[-MAX_EVENTS:]
            self._state["events"] = events
        write_private_json(
            self.root,
            path,
            {
                "version": SCHEMA_VERSION,
                "capture_enabled": bool(self._state["capture_enabled"]),
                "consent": bool(self._state["consent"]),
                "keep": int(self._state.get("keep") or DEFAULT_KEEP),
                "events": events,
                "last_voice_query": str(self._state.get("last_voice_query") or ""),
            },
            error_cls=LandTimeError,
            invalid_message="the land time state path is not safe to write",
            failure_prefix="the land time state could not be saved",
        )

    def _log(
        self,
        category: str,
        title: str,
        detail: str = "",
        meta: Optional[Mapping[str, Any]] = None,
    ) -> None:
        try:
            log_record(
                self.root,
                category,
                "landtime",
                title,
                detail,
                meta=dict(meta) if isinstance(meta, Mapping) else None,
            )
        except FieldLogError:
            pass

    # -- consent -----------------------------------------------------------
    def enable(self, *, consent: bool = False) -> Dict[str, Any]:
        """Turn local capture on only with explicit owner consent."""
        if consent is not True:
            raise LandTimeError(
                "Local capture needs explicit consent. Run: offgrid land-time enable --consent"
            )
        self._state["consent"] = True
        self._state["capture_enabled"] = True
        self._save()
        self._log(
            "decision",
            "Local land event capture enabled",
            "Owner gave explicit consent. Capture, media and metadata stay on this machine.",
        )
        return self.status()

    def disable(self) -> Dict[str, Any]:
        """Turn capture off and revoke consent. Existing events stay."""
        was_on = bool(self._state.get("capture_enabled"))
        self._state["consent"] = False
        self._state["capture_enabled"] = False
        self._save()
        self._log(
            "decision",
            "Local land event capture turned off",
            "Owner revoked consent. Saved events and archived metadata are kept.",
        )
        data = self.status()
        data["was_enabled"] = was_on
        return data

    def configure_keep(self, keep: Any) -> Dict[str, Any]:
        """Set how many routine events stay active before older ones cycle."""
        value = _check_keep(keep)
        self._state["keep"] = value
        self._save()
        return self.status()

    def status(self) -> Dict[str, Any]:
        events = list(self._state.get("events") or [])
        routine_count = sum(1 for row in events if row.get("routine"))
        archived = len(_read_archive(self.root))
        return {
            "capture_enabled": bool(self._state.get("capture_enabled")),
            "consent": bool(self._state.get("consent")),
            "events": len(events),
            "routine_active": routine_count,
            "nonroutine_active": len(events) - routine_count,
            "archived": archived,
            "keep": int(self._state.get("keep") or DEFAULT_KEEP),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "sources_note": SOURCES_NOTE,
        }

    # -- media -------------------------------------------------------------
    def _copy_media(self, media: Any, event_id: str) -> Dict[str, Any]:
        source = Path(str(media)).expanduser()
        if is_link_like(source):
            raise LandTimeError("the media file must not be a symbolic link")
        if not source.exists():
            raise LandTimeError(f"no such media file: {source}")
        if not source.is_file():
            raise LandTimeError("media must be a regular file")
        try:
            size = source.stat().st_size
        except OSError as exc:
            raise LandTimeError(f"the media file could not be read: {exc}") from None
        if size > MAX_MEDIA_BYTES:
            raise LandTimeError(
                f"the media file is too large (maximum {MAX_MEDIA_BYTES // (1024 * 1024)} MB)"
            )
        try:
            data = source.read_bytes()
        except OSError as exc:
            raise LandTimeError(f"the media file could not be read: {exc}") from None
        if not data:
            raise LandTimeError("the media file is empty; nothing was saved")
        digest = hashlib.sha256(data).hexdigest()
        ext = _safe_ext(source.name)
        filename = f"{event_id}{ext}"
        media_dir = _media_dir(self.root)
        ensure_private_dir(media_dir)
        target = media_dir / filename
        if target.exists() or is_link_like(target):
            raise LandTimeError("the media file name already exists; try again")
        temporary = media_dir / (filename + ".tmp")
        if is_link_like(temporary):
            raise LandTimeError("the media temporary file must not be a symbolic link")
        try:
            temporary.write_bytes(data)
            temporary.replace(target)
            harden_file(target)
        except OSError as exc:
            raise LandTimeError(f"the media file could not be saved: {exc}") from None
        return {
            "media_file": f"{STATE_DIRECTORY}/{MEDIA_SUBDIRECTORY}/{filename}",
            "media_name": _clean(source.name, 160),
            "sha256": digest,
            "bytes": len(data),
        }

    # -- tagging -----------------------------------------------------------
    def _run_tagger(
        self,
        media_path: Optional[str],
        info: Mapping[str, Any],
        tagger: Optional[Callable[..., Any]],
    ) -> Tuple[str, List[str], str]:
        callback = tagger if tagger is not None else self.tagger
        if callback is None:
            return "unavailable", [], NO_TAGGER_MESSAGE
        try:
            try:
                result = callback(media_path, dict(info))
            except TypeError:
                result = callback(media_path)
        except Exception as exc:  # noqa: BLE001 - keep tagger failure plain
            return (
                "unavailable",
                [],
                f"The local NPU tagger failed: {_clean(exc, 160)}. "
                "Event saved without automatic tags.",
            )
        raw_tags: Any = result
        if isinstance(result, Mapping):
            raw_tags = result.get("tags", result.get("labels", []))
        elif isinstance(result, (str, bytes)):
            raw_tags = []
        if raw_tags is None:
            raw_tags = []
        if not isinstance(raw_tags, (list, tuple, set)):
            return (
                "unavailable",
                [],
                "The local NPU tagger returned an unsupported result. "
                "Event saved without automatic tags.",
            )
        labels = _normalize_tags(raw_tags, limit=MAX_TAGS)
        return "local_npu", labels, TAGGER_OK_MESSAGE

    # -- capture and cycle -------------------------------------------------
    def capture(
        self,
        title: Any,
        *,
        media: Any = "",
        place: Any = "",
        note: Any = "",
        routine: Optional[bool] = None,
        tags: Any = None,
        at: Any = "",
        source: Any = "camera",
        tagger: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        """Save one local event, tag it at capture and cycle old routine events."""
        if not self._state.get("capture_enabled") or not self._state.get("consent"):
            raise LandTimeError(
                "Local capture is off. Turn it on with explicit consent first: "
                "offgrid land-time enable --consent"
            )
        clean_title = _require_text(title, "title", MAX_TITLE)
        clean_place = _clean(place, MAX_PLACE)
        clean_note = _clean(note, MAX_NOTE)
        clean_source = _clean(source, 60) or "camera"
        stamp = _stamp(at, self.clock)
        owner_tags = _normalize_tags(tags, strict=True)
        event_id = uuid.uuid4().hex[:12]

        media_fields: Dict[str, Any] = {
            "media_file": "",
            "media_name": "",
            "sha256": "",
            "bytes": 0,
        }
        media_path: Optional[str] = None
        if media not in (None, ""):
            media_fields = self._copy_media(media, event_id)
            media_path = str(self.root / str(media_fields["media_file"]))

        info = {
            "title": clean_title,
            "place": clean_place,
            "note": clean_note,
            "at": stamp,
            "source": clean_source,
            "routine": routine,
        }
        tag_status, npu_tags, tagger_message = self._run_tagger(
            media_path, info, tagger
        )
        combined: List[str] = []
        seen = set()
        for tag in list(owner_tags) + list(npu_tags):
            key = tag.casefold()
            if key in seen:
                continue
            seen.add(key)
            combined.append(tag)
        combined = combined[:MAX_TAGS]

        if routine is None:
            is_routine = bool(combined) and set(combined).issubset(ROUTINE_LABELS)
        else:
            is_routine = bool(routine)

        event: Dict[str, Any] = {
            "id": event_id,
            "title": clean_title,
            "tags": combined,
            "tag_status": tag_status,
            "tagger_message": tagger_message,
            "place": clean_place,
            "note": clean_note,
            "routine": is_routine,
            "at": stamp,
            "source": clean_source,
            **media_fields,
        }
        events = list(self._state.get("events") or [])
        events.append(event)
        if len(events) > MAX_EVENTS:
            _append_archive(self.root, events[:-MAX_EVENTS])
            events = events[-MAX_EVENTS:]
        self._state["events"] = events
        self._save()
        self._log(
            "action",
            "Captured a local land event",
            f"Event {event_id} saved. Tagging: {tag_status}. Routine: {is_routine}.",
            {"event_id": event_id, "has_media": bool(media_fields["media_file"])},
        )
        self.cycle()
        return dict(event)

    def cycle(self, *, keep: Optional[int] = None) -> Dict[str, Any]:
        """Archive oldest routine events past *keep*; never delete anything."""
        limit = int(self._state.get("keep") or DEFAULT_KEEP) if keep is None else _check_keep(keep)
        events = [dict(row) for row in (self._state.get("events") or [])]
        routine_indices = [index for index, row in enumerate(events) if row.get("routine")]
        move_indices = set(routine_indices[: max(0, len(routine_indices) - limit)])
        moved = [events[index] for index in sorted(move_indices)]
        kept = [row for index, row in enumerate(events) if index not in move_indices]
        archived_total = len(_read_archive(self.root))
        if moved:
            archived_total = _append_archive(self.root, moved)
            self._state["events"] = kept
            self._save()
            self._log(
                "decision",
                "Cycled routine land events into the local archive",
                f"{len(moved)} routine event(s) archived; {len(kept)} active event(s) kept.",
                {"moved": len(moved), "kept": len(kept)},
            )
        return {
            "moved": len(moved),
            "kept": len(kept),
            "archived_total": archived_total,
            "keep": limit,
            "note": "Routine metadata was appended to the local archive. Nothing was deleted.",
        }

    # -- reading and search ------------------------------------------------
    def events(
        self,
        *,
        include_archived: bool = False,
        routine: Optional[bool] = None,
    ) -> List[Dict[str, Any]]:
        """Return active events, optionally with archived copies."""
        rows = [dict(row) for row in (self._state.get("events") or [])]
        if include_archived:
            rows.extend(_read_archive(self.root))
        if routine is not None:
            wanted = bool(routine)
            rows = [row for row in rows if bool(row.get("routine")) is wanted]
        return rows

    def show_event(self, event_id: Any) -> Dict[str, Any]:
        """Return one event by id from active events or the archive."""
        ident = _clean(event_id, MAX_ID)
        if not ident:
            raise LandTimeError("an event id is required")
        for row in self.events(include_archived=True):
            if row.get("id") == ident:
                return row
        raise LandTimeError(f"no event found with id {ident!r}")

    def search_events(self, query: Any) -> List[Dict[str, Any]]:
        """Case-insensitive search over event metadata only, never media bytes."""
        needle = _clean(query, MAX_QUERY).casefold()
        if not needle:
            return []
        matches: List[Dict[str, Any]] = []
        for row in self.events(include_archived=True):
            tags = row.get("tags") if isinstance(row.get("tags"), list) else []
            parts = [
                str(row.get("id") or ""),
                str(row.get("title") or ""),
                " ".join(str(tag) for tag in tags),
                str(row.get("place") or ""),
                str(row.get("note") or ""),
                str(row.get("at") or ""),
                str(row.get("source") or ""),
                str(row.get("media_name") or ""),
                "routine" if row.get("routine") else "unusual",
                "archived" if row.get("archived") else "active",
            ]
            haystack = "\n".join(parts).casefold()
            if needle in haystack:
                matches.append(row)
        return matches

    # -- voice search ------------------------------------------------------
    def _run_listener(
        self, listener: Optional[Callable[..., Any]]
    ) -> Tuple[bool, str, str]:
        callback = listener if listener is not None else self.listener
        if callback is None:
            return False, "", NO_LISTENER_MESSAGE
        try:
            try:
                result = callback()
            except TypeError:
                result = callback(None)
        except Exception as exc:  # noqa: BLE001 - keep listener failure plain
            return False, "", f"The local speech recognizer failed: {_clean(exc, 160)}"
        if isinstance(result, str):
            text = _clean(result, MAX_QUERY)
            if not text:
                return False, "", "The local speech recognizer returned no words."
            return True, text, "Heard locally."
        if isinstance(result, Mapping):
            ok = bool(result.get("ok", bool(result.get("text"))))
            text = _clean(result.get("text"), MAX_QUERY)
            message = _clean(result.get("message"), 200)
            if not ok or not text:
                return False, text, message or "The local speech recognizer returned no words."
            return True, text, message or "Heard locally."
        if isinstance(result, (list, tuple)) and len(result) >= 2:
            ok = bool(result[0])
            text = _clean(result[1], MAX_QUERY)
            message = _clean(result[2], 200) if len(result) > 2 else ""
            if not ok or not text:
                return False, text, message or "The local speech recognizer returned no words."
            return True, text, message or "Heard locally."
        return False, "", "The local speech recognizer returned an unsupported result."

    def voice_search(
        self,
        *,
        heard: Any = "",
        listener: Optional[Callable[..., Any]] = None,
        save_transcript: bool = True,
    ) -> Dict[str, Any]:
        """Search event metadata using an owner transcript or local recognizer."""
        query = _clean(heard, MAX_QUERY)
        if not query:
            ok, query, message = self._run_listener(listener)
            if not ok or not query:
                return {
                    "ok": False,
                    "message": message or NO_LISTENER_MESSAGE,
                    "query": "",
                    "results": [],
                    "note": "Metadata was not searched. No audio left this machine.",
                }
        results = self.search_events(query)
        if save_transcript:
            self._state["last_voice_query"] = query
            self._save()
        self._log(
            "action",
            "Searched land event metadata from a voice query",
            f"{len(results)} match(es). Metadata only; audio was not uploaded.",
            {"matches": len(results)},
        )
        return {
            "ok": True,
            "query": query,
            "results": results,
            "note": VOICE_SEARCH_NOTE,
        }

    # -- sources -----------------------------------------------------------
    def sources(self) -> Dict[str, Any]:
        return {
            "sources": [],
            "note": SOURCES_NOTE,
            "privacy_note": PRIVACY_NOTE,
            "limits": LIMITS,
        }


# ---------------------------------------------------------------------------
# CLI hooks
# ---------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Register the ``offgrid land-time`` arguments on *parser*."""
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "enable",
            "disable",
            "capture",
            "list",
            "show",
            "search",
            "voice-search",
            "cycle",
            "status",
            "sources",
        ],
        help="enable, disable, capture, list, show, search, voice-search, cycle, status or sources",
    )
    parser.add_argument(
        "value", nargs="?", default="", help="event id, search words or heard text"
    )
    parser.add_argument("--title", default="", help="event title for capture")
    parser.add_argument("--media", default="", help="local media file to copy into the event")
    parser.add_argument("--place", default="", help="short place label")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument(
        "--tag", action="append", default=[], help="owner tag (repeat for more)"
    )
    parser.add_argument(
        "--routine",
        choices=["yes", "no"],
        default=None,
        help="mark the event routine (yes/no); omitted derives it from tags when possible",
    )
    parser.add_argument("--at", default="", help="event time in ISO form")
    parser.add_argument("--source", default="camera", help="event source label")
    parser.add_argument(
        "--keep", type=int, default=None, help="routine events to keep active before cycling"
    )
    parser.add_argument(
        "--consent", action="store_true", help="explicit owner consent for local capture"
    )
    parser.add_argument(
        "--heard", default="", help="typed transcript for voice-search without a recognizer"
    )
    parser.add_argument(
        "--include-archived", action="store_true", help="list or search includes archived events"
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "--workspace", default=".", help="workspace folder (default: current folder)"
    )


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def handle_cli(args: argparse.Namespace) -> int:
    """Run one ``offgrid land-time`` command and return an exit code."""
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    action = getattr(args, "action", "status") or "status"
    as_json = bool(getattr(args, "json", False))
    value = str(getattr(args, "value", "") or "").strip()
    try:
        workspace.mkdir(parents=True, exist_ok=True)
        journal = LandTime(workspace)
        if action == "enable":
            data = journal.enable(consent=bool(getattr(args, "consent", False)))
            if as_json:
                _print_json(data)
            else:
                print(format_status(data))
            return 0
        if action == "disable":
            data = journal.disable()
            if as_json:
                _print_json(data)
            else:
                print(format_status(data))
            return 0
        if action == "capture":
            if not journal.status()["capture_enabled"]:
                message = (
                    "Local capture is off. Turn it on with explicit consent first: "
                    "offgrid land-time enable --consent"
                )
                if as_json:
                    _print_json({"ok": False, "message": message})
                else:
                    print(message)
                return 1
            routine_text = getattr(args, "routine", None)
            routine = None if routine_text is None else routine_text == "yes"
            event = journal.capture(
                getattr(args, "title", "") or value,
                media=getattr(args, "media", ""),
                place=getattr(args, "place", ""),
                note=getattr(args, "note", ""),
                routine=routine,
                tags=getattr(args, "tag", None),
                at=getattr(args, "at", ""),
                source=getattr(args, "source", "camera"),
            )
            if as_json:
                _print_json(event)
            else:
                print(format_event(event))
            return 0
        if action == "list":
            routine = None
            routine_text = getattr(args, "routine", None)
            if routine_text is not None:
                routine = routine_text == "yes"
            rows = journal.events(
                include_archived=bool(getattr(args, "include_archived", False)),
                routine=routine,
            )
            if as_json:
                _print_json({"events": rows, "count": len(rows), "privacy_note": PRIVACY_NOTE})
            elif not rows:
                print("No events saved yet. Capture one with: offgrid land-time capture --title ...")
            else:
                for index, row in enumerate(rows):
                    if index:
                        print("")
                    print(format_event(row))
            return 0
        if action == "show":
            event = journal.show_event(value)
            if as_json:
                _print_json(event)
            else:
                print(format_event(event))
            return 0
        if action == "search":
            if not value:
                raise LandTimeError("write the search words to find events")
            rows = journal.search_events(value)
            payload = {"ok": True, "query": value, "results": rows, "note": VOICE_SEARCH_NOTE}
            if as_json:
                _print_json(payload)
            else:
                print(format_results(payload))
            return 0
        if action == "voice-search":
            heard = str(getattr(args, "heard", "") or "").strip() or value
            result = journal.voice_search(heard=heard)
            if as_json:
                _print_json(result)
            else:
                print(format_results(result))
            return 0 if result.get("ok") else 1
        if action == "cycle":
            result = journal.cycle(keep=getattr(args, "keep", None))
            if as_json:
                _print_json(result)
            else:
                print(
                    f"Cycled {result['moved']} routine event(s) into the local archive. "
                    f"{result['kept']} active event(s) kept; {result['archived_total']} archived total."
                )
            return 0
        if action == "sources":
            data = journal.sources()
            if as_json:
                _print_json(data)
            else:
                print(data["note"])
                print("Privacy: " + data["privacy_note"])
            return 0
        data = journal.status()
        if as_json:
            _print_json(data)
        else:
            print(format_status(data))
        return 0
    except (LandTimeError, OSError) as exc:
        if as_json:
            _print_json({"ok": False, "message": str(exc)})
        else:
            print(f"Time Machine for Your Land could not finish: {exc}")
        return 2


if __name__ == "__main__":  # pragma: no cover - manual convenience
    _parser = argparse.ArgumentParser(prog="offgrid land-time")
    add_arguments(_parser)
    raise SystemExit(handle_cli(_parser.parse_args()))
