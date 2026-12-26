"""Sound Library of Place: local sound clips, tags and search.

This tool keeps short recordings of a place on this machine only: rain on a
tin roof, a creek, a mill, a generator, morning birds, a market, a workshop.
Each clip has a title, place, time, tags and a SHA-256 record.  Search works
on the notes you entered.

Rules kept here:

* Microphone recording is off until the owner turns it on with explicit
  consent.  Turning it off revokes consent immediately.
* Audio comes from an injected local recorder callback or the existing local
  microphone recorder path.  With no local recorder the tool says so plainly
  and stores nothing.  No audio leaves the machine.
* An owner can import an existing audio file.  OffGrid copies it into the
  library and never changes or deletes the original.
* OffGrid does not identify sounds, places, voices or species from audio.

Honest limits:

* Clips and notes are stored unencrypted under ``.offgrid/field/``.  Keep the
  device private.
* Get consent before recording people or private conversations.
* No real microphone or audio player hardware was tested in this code.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from .field_log import FieldLogError, record as log_record
from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "sounds.json"
AUDIO_SUBDIRECTORY = "sounds/audio"
SCHEMA_VERSION = 1
MAX_CLIPS = 1000
MAX_TITLE = 160
MAX_PLACE = 120
MAX_NOTE = 500
MAX_TAG = 40
MAX_TAGS = 12
MIN_SECONDS = 0.1
MAX_SECONDS = 3600.0
MAX_AUDIO_BYTES = 64 * 1024 * 1024

SAFE_EXTENSIONS = (".wav", ".mp3", ".ogg", ".flac", ".m4a", ".aac", ".opus", ".webm")

STORAGE_NOTE = (
    "Audio clips are copied into .offgrid/field/sounds/audio and indexed in "
    ".offgrid/field/sounds.json on this machine. Nothing is uploaded or sent."
)

PRIVACY_NOTE = (
    "Get consent before recording people or private conversations. "
    "Recordings and notes are stored unencrypted on this machine; keep the "
    "device private. OffGrid never uploads them."
)

NO_RECORDER_MESSAGE = (
    "No local recorder is set up. OffGrid did not record. "
    "No audio left this machine."
)


class SoundError(ValueError):
    """A plain-language sound library problem that the owner can fix."""


# ---------------------------------------------------------------------------
# small cleanup helpers
# ---------------------------------------------------------------------------
def _clean_line(value: Any, limit: int, label: str, *, required: bool = False) -> str:
    text = "" if value is None else " ".join(str(value).split())
    if required and not text:
        raise SoundError(f"{label} cannot be empty")
    if len(text) > limit:
        raise SoundError(f"{label} is too long (maximum {limit} characters)")
    return text


def _clean_note(value: Any, limit: int, label: str) -> str:
    if value is None:
        return ""
    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    lines = [" ".join(line.split()) for line in text.split("\n")]
    text = "\n".join(lines).strip()
    if len(text) > limit:
        raise SoundError(f"{label} is too long (maximum {limit} characters)")
    return text


def _clean_tags(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        parts: Iterable[Any] = value.split(",")
    elif isinstance(value, (list, tuple, set)):
        parts = value
    else:
        raise SoundError("tags must be a list of short words")
    tags: List[str] = []
    seen = set()
    for raw in parts:
        tag = _clean_line(raw, MAX_TAG, "tag")
        if not tag:
            continue
        key = tag.casefold()
        if key in seen:
            continue
        seen.add(key)
        tags.append(tag)
        if len(tags) > MAX_TAGS:
            raise SoundError(f"a clip can have at most {MAX_TAGS} tags")
    return tags


def _seconds(value: Any) -> float:
    if isinstance(value, bool):
        raise SoundError("seconds must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise SoundError("seconds must be a number") from None
    if number != number or number < MIN_SECONDS or number > MAX_SECONDS:
        raise SoundError(
            f"seconds must be between {MIN_SECONDS:g} and {MAX_SECONDS:g}"
        )
    return round(number, 3)


def _safe_ext(value: Any, fallback: str = ".wav") -> str:
    suffix = Path(str(value or "")).suffix.lower()
    if suffix in SAFE_EXTENSIONS:
        return suffix
    return fallback


# ---------------------------------------------------------------------------
# default local recorder and player (never a cloud service)
# ---------------------------------------------------------------------------
def _default_recorder(seconds: float) -> Tuple[bool, Any, str]:
    """Record through a local microphone tool already installed on this machine."""
    try:
        from .voice import find_recorder  # local-only helper, lazy import
    except Exception as exc:  # noqa: BLE001 - keep the failure plain
        return False, None, f"The local recorder could not start: {exc}"
    try:
        recorder = find_recorder()
    except Exception as exc:  # noqa: BLE001
        return False, None, f"The local recorder could not start: {exc}"
    if recorder is None:
        return False, None, NO_RECORDER_MESSAGE

    temporary = ""
    try:
        handle = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        temporary = handle.name
        handle.close()
        command = recorder.command(Path(temporary), seconds)
        completed = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=seconds + 15,
            check=False,
        )
        if completed.returncode != 0:
            detail = (completed.stderr or b"").decode("utf-8", "replace").strip()
            return False, None, "The local recorder failed" + (f": {detail[:200]}" if detail else ".")
        audio = Path(temporary).read_bytes()
        if not audio:
            return False, None, "The local recorder returned no audio."
        return True, audio, "Recorded locally."
    except FileNotFoundError:
        return False, None, NO_RECORDER_MESSAGE
    except subprocess.TimeoutExpired:
        return False, None, "The local recorder took too long and was stopped."
    except OSError as exc:
        return False, None, f"The local recorder could not be used: {exc}"
    finally:
        if temporary:
            try:
                Path(temporary).unlink()
            except OSError:
                pass


def _default_player(path: str, seconds: Optional[float] = None) -> Tuple[bool, str]:
    """Play a clip with a local player already installed, or say plainly."""
    commands = (
        ("ffplay", ["-nodisp", "-autoexit", "-loglevel", "quiet", path]),
        ("aplay", ["-q", path]),
        ("paplay", [path]),
        ("afplay", [path]),
    )
    for executable, args in commands:
        found = shutil.which(executable)
        if not found:
            continue
        try:
            completed = subprocess.run(
                [found] + args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=(seconds + 15) if seconds else 300,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, f"The local player could not play the clip: {exc}"
        if completed.returncode != 0:
            return False, "The local player could not play the clip."
        return True, "Played locally."
    return False, f"No local audio player is set up. The file is at {path}"


# ---------------------------------------------------------------------------
# state helpers
# ---------------------------------------------------------------------------
def _state_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _empty_state() -> Dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "recording_enabled": False,
        "consent": False,
        "clips": [],
    }


def _load_state(root: Path) -> Dict[str, Any]:
    state = _empty_state()
    raw = read_private_json(root, _state_path(root))
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    state["recording_enabled"] = bool(raw.get("recording_enabled", False))
    state["consent"] = bool(raw.get("consent", False))
    if not state["consent"]:
        state["recording_enabled"] = False
    clips = raw.get("clips")
    if isinstance(clips, list):
        state["clips"] = [dict(item) for item in clips[:MAX_CLIPS] if isinstance(item, Mapping)]
    return state


def _format_clip_line(clip: Mapping[str, Any]) -> str:
    bits = [str(clip.get("id") or ""), str(clip.get("title") or "")]
    place = str(clip.get("place") or "")
    if place:
        bits.append(f"at {place}")
    tags = clip.get("tags") or []
    if tags:
        bits.append("tags: " + ", ".join(str(tag) for tag in tags))
    return " | ".join(bits)


def format_clip_line(clip: Mapping[str, Any]) -> str:
    """One plain line for a clip list."""
    return _format_clip_line(clip)


def format_clip(clip: Mapping[str, Any]) -> str:
    """Plain details for one clip."""
    lines = [
        f"Clip {clip.get('id', '')}: {clip.get('title', '')}",
    ]
    if clip.get("place"):
        lines.append(f"  Place: {clip['place']}")
    if clip.get("recorded_at"):
        lines.append(f"  Saved: {clip['recorded_at']}")
    length = clip.get("seconds")
    lines.append(f"  Length: {length if length is not None else 'unknown'} seconds")
    if clip.get("tags"):
        lines.append("  Tags: " + ", ".join(str(tag) for tag in clip["tags"]))
    if clip.get("note"):
        lines.append(f"  Note: {clip['note']}")
    lines.append(
        f"  Audio: {clip.get('audio_file', '')} "
        f"({clip.get('bytes', 0)} bytes, sha256 {str(clip.get('sha256', ''))[:16]}...)"
    )
    lines.append(f"  {STORAGE_NOTE}")
    lines.append(f"  {PRIVACY_NOTE}")
    return "\n".join(lines)


class SoundLibrary:
    """Local sound clips with explicit microphone consent and a search index."""

    def __init__(
        self,
        root: Any,
        *,
        recorder: Optional[Callable[..., Any]] = None,
        player: Optional[Callable[..., Any]] = None,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.recorder = recorder
        self.player = player
        self.clock = clock
        self._state = _load_state(self.root)

    # -- paths and state ---------------------------------------------------
    def _audio_dir(self) -> Path:
        audio = self.root / STATE_DIRECTORY / AUDIO_SUBDIRECTORY
        for guard in (
            self.root / ".offgrid",
            self.root / STATE_DIRECTORY,
            self.root / STATE_DIRECTORY / "sounds",
            audio,
        ):
            if is_link_like(guard):
                raise SoundError("the sound library folder must not be a symbolic link")
            if guard.exists() and not guard.is_dir():
                raise SoundError("the sound library path is not a folder")
        return audio

    def _save(self) -> None:
        path = _state_path(self.root)
        if not safe_state_path(self.root, path):
            raise SoundError("the sound library state path is not safe to write")
        write_private_json(
            self.root,
            path,
            {
                "version": SCHEMA_VERSION,
                "recording_enabled": bool(self._state["recording_enabled"]),
                "consent": bool(self._state["consent"]),
                "clips": [dict(clip) for clip in self._state["clips"][:MAX_CLIPS]],
            },
            error_cls=SoundError,
            invalid_message="the sound library state path is not safe to write",
            failure_prefix="the sound library could not be saved",
        )

    def _log(self, category: str, title: str, detail: str, **meta: Any) -> None:
        try:
            log_record(self.root, category, "sound", title, detail, meta=meta)
        except FieldLogError:
            pass

    # -- consent -----------------------------------------------------------
    def enable(self, *, consent: bool = False) -> Dict[str, Any]:
        """Turn microphone recording on only after explicit consent."""
        if consent is not True:
            raise SoundError(
                "Microphone recording needs explicit consent. "
                "Run: offgrid sound enable --consent"
            )
        self._state["consent"] = True
        self._state["recording_enabled"] = True
        self._save()
        self._log(
            "decision",
            "Microphone recording enabled for the sound library",
            "Owner gave explicit consent. Recording stays on this machine.",
        )
        return self.status()

    def disable(self) -> Dict[str, Any]:
        """Turn microphone recording off and revoke consent."""
        was_on = bool(self._state.get("recording_enabled"))
        self._state["consent"] = False
        self._state["recording_enabled"] = False
        self._save()
        self._log(
            "decision",
            "Microphone recording turned off for the sound library",
            "Owner revoked consent. Saved clips are kept.",
        )
        data = self.status()
        data["was_enabled"] = was_on
        return data

    def status(self) -> Dict[str, Any]:
        return {
            "recording_enabled": bool(self._state.get("recording_enabled")),
            "consent": bool(self._state.get("consent")),
            "clips": len(self._state.get("clips") or []),
            "storage_note": STORAGE_NOTE,
            "privacy_note": PRIVACY_NOTE,
        }

    # -- storing audio -----------------------------------------------------
    def _store_audio(self, audio: Any, *, fallback_ext: str = ".wav") -> Dict[str, Any]:
        if isinstance(audio, (bytes, bytearray)):
            data = bytes(audio)
            ext = fallback_ext
        elif isinstance(audio, (str, Path)):
            source = Path(str(audio)).expanduser()
            if is_link_like(source):
                raise SoundError("the audio file must not be a symbolic link")
            if not source.is_file():
                raise SoundError(f"no such audio file: {source}")
            data = source.read_bytes()
            ext = _safe_ext(source.name, fallback_ext)
        else:
            raise SoundError("the recorder did not return audio bytes or a file path")
        if not data:
            raise SoundError("the audio is empty; nothing was saved")
        if len(data) > MAX_AUDIO_BYTES:
            raise SoundError(
                f"the audio is too large (maximum {MAX_AUDIO_BYTES // (1024 * 1024)} MB)"
            )
        digest = hashlib.sha256(data).hexdigest()
        clip_id = uuid.uuid4().hex[:12]
        filename = f"{clip_id}{ext}"
        audio_dir = self._audio_dir()
        ensure_private_dir(audio_dir)
        target = audio_dir / filename
        if target.exists() or is_link_like(target):
            raise SoundError("the audio file name already exists; try again")
        temporary = audio_dir / (filename + ".tmp")
        if is_link_like(temporary):
            raise SoundError("the audio temporary file must not be a symbolic link")
        try:
            temporary.write_bytes(data)
            temporary.replace(target)
            harden_file(target)
        except OSError as exc:
            try:
                if temporary.exists() and not is_link_like(temporary):
                    temporary.unlink()
            except OSError:
                pass
            raise SoundError(f"the audio file could not be saved: {exc}") from None
        return {
            "id": clip_id,
            "audio_file": f"{STATE_DIRECTORY}/{AUDIO_SUBDIRECTORY}/{filename}",
            "sha256": digest,
            "bytes": len(data),
        }

    def _make_clip(
        self,
        *,
        title: str,
        place: str,
        seconds: Optional[float],
        tags: List[str],
        note: str,
        stored: Dict[str, Any],
    ) -> Dict[str, Any]:
        clip = {
            "id": stored["id"],
            "title": title,
            "place": place,
            "recorded_at": utc_stamp(self.clock),
            "seconds": seconds,
            "tags": tags,
            "note": note,
            "audio_file": stored["audio_file"],
            "sha256": stored["sha256"],
            "bytes": stored["bytes"],
        }
        clips = list(self._state.get("clips") or [])
        clips.append(clip)
        if len(clips) > MAX_CLIPS:
            clips = clips[-MAX_CLIPS:]
        self._state["clips"] = clips
        self._save()
        return clip

    # -- record and import -------------------------------------------------
    def _call_recorder(
        self,
        seconds: float,
        recorder: Optional[Callable[..., Any]],
    ) -> Tuple[bool, Any, str]:
        chosen = recorder or self.recorder or _default_recorder
        try:
            try:
                result = chosen(seconds=seconds)
            except TypeError:
                result = chosen()
        except Exception as exc:  # noqa: BLE001 - show the error, stay usable
            return False, None, f"The local recorder could not be used: {exc}"
        if isinstance(result, Mapping):
            ok = bool(result.get("ok"))
            audio = result.get("audio", result.get("data", result.get("path", "")))
            message = str(result.get("message") or "")
        elif isinstance(result, tuple) and len(result) >= 3:
            ok = bool(result[0])
            audio = result[1]
            message = str(result[2] or "")
        elif isinstance(result, (bytes, bytearray)):
            ok = bool(result)
            audio = bytes(result)
            message = ""
        else:
            return False, None, "The local recorder returned an unexpected answer."
        if not ok:
            return False, None, message or "The local recorder did not return audio."
        if not audio:
            return False, None, message or "The local recorder returned no audio."
        return True, audio, message

    def record(
        self,
        title: Any,
        *,
        place: Any = "",
        seconds: Any = 10.0,
        tags: Any = None,
        note: Any = "",
        recorder: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        """Record one local clip.  Needs recording enabled by explicit consent."""
        if not self._state.get("recording_enabled") or not self._state.get("consent"):
            raise SoundError(
                "Microphone recording is off. Turn it on with: "
                "offgrid sound enable --consent"
            )
        clean_title = _clean_line(title, MAX_TITLE, "title", required=True)
        clean_place = _clean_line(place, MAX_PLACE, "place")
        clean_note = _clean_note(note, MAX_NOTE, "note")
        clean_tags = _clean_tags(tags)
        length = _seconds(seconds)
        ok, audio, message = self._call_recorder(length, recorder)
        if not ok:
            return {"ok": False, "message": message, "clip": None}
        try:
            stored = self._store_audio(audio)
            clip = self._make_clip(
                title=clean_title,
                place=clean_place,
                seconds=length,
                tags=clean_tags,
                note=clean_note,
                stored=stored,
            )
        except (SoundError, OSError) as exc:
            return {"ok": False, "message": str(exc), "clip": None}
        self._log(
            "action",
            "Saved a local sound clip",
            f"Clip {clip['id']} was recorded locally and saved in the library.",
            clip=clip["id"],
        )
        return {
            "ok": True,
            "clip": clip,
            "message": f"Saved clip {clip['id']}: {clip['title']}",
        }

    def import_audio(
        self,
        path: Any,
        title: Any,
        *,
        place: Any = "",
        tags: Any = None,
        note: Any = "",
    ) -> Dict[str, Any]:
        """Copy an owner-supplied audio file into the library without changing it."""
        clean_title = _clean_line(title, MAX_TITLE, "title", required=True)
        clean_place = _clean_line(place, MAX_PLACE, "place")
        clean_note = _clean_note(note, MAX_NOTE, "note")
        clean_tags = _clean_tags(tags)
        source = Path(str(path or "")).expanduser()
        if not str(source) or str(source) == ".":
            raise SoundError("choose an audio file to import")
        if is_link_like(source):
            raise SoundError("the audio file must not be a symbolic link")
        if not source.is_file():
            raise SoundError(f"no such audio file: {source}")
        try:
            stored = self._store_audio(source)
            clip = self._make_clip(
                title=clean_title,
                place=clean_place,
                seconds=None,
                tags=clean_tags,
                note=clean_note,
                stored=stored,
            )
        except OSError as exc:
            raise SoundError(f"the audio file could not be imported: {exc}") from None
        self._log(
            "action",
            "Imported a sound clip into the library",
            f"Clip {clip['id']} was copied from an owner file; the original was not changed.",
            clip=clip["id"],
        )
        return {
            "ok": True,
            "clip": clip,
            "message": f"Imported clip {clip['id']}: {clip['title']}",
        }

    # -- reading, searching and playing -----------------------------------
    def list_clips(self) -> List[Dict[str, Any]]:
        return [dict(clip) for clip in self._state.get("clips") or []]

    def show(self, clip_id: Any) -> Dict[str, Any]:
        wanted = str(clip_id or "").strip()
        if not wanted:
            raise SoundError("give a clip id")
        for clip in self._state.get("clips") or []:
            if str(clip.get("id") or "") == wanted:
                return dict(clip)
        raise SoundError(f"no sound clip with id: {wanted}")

    def search(self, query: Any) -> List[Dict[str, Any]]:
        needle = " ".join(str(query or "").split()).casefold()
        clips = [dict(clip) for clip in self._state.get("clips") or []]
        if not needle:
            return []
        found: List[Dict[str, Any]] = []
        for clip in clips:
            haystack = " ".join(
                [
                    str(clip.get("title") or ""),
                    str(clip.get("place") or ""),
                    str(clip.get("note") or ""),
                    " ".join(str(tag) for tag in (clip.get("tags") or [])),
                ]
            ).casefold()
            if needle in haystack:
                found.append(clip)
        return found

    def _call_player(
        self,
        path: Path,
        seconds: Optional[float],
        player: Optional[Callable[..., Any]],
    ) -> Tuple[bool, str]:
        chosen = player or self.player or _default_player
        try:
            try:
                result = chosen(str(path), seconds=seconds)
            except TypeError:
                result = chosen(str(path))
        except Exception as exc:  # noqa: BLE001
            return False, f"The local player could not be used: {exc}"
        if isinstance(result, Mapping):
            return bool(result.get("ok")), str(result.get("message") or "")
        if isinstance(result, tuple):
            ok = bool(result[0]) if result else False
            message = str(result[1]) if len(result) > 1 and result[1] is not None else ""
            return ok, message
        return bool(result), "" if result else "The local player did not work."

    def play(
        self,
        clip_id: Any,
        *,
        player: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        clip = self.show(clip_id)
        relative = str(clip.get("audio_file") or "")
        path = self.root / relative
        if is_link_like(path) or not path.is_file():
            return {
                "ok": False,
                "message": f"The clip audio file is missing: {path}",
                "clip": clip,
            }
        seconds = clip.get("seconds")
        try:
            seconds_value = float(seconds) if seconds else None
        except (TypeError, ValueError):
            seconds_value = None
        ok, message = self._call_player(path, seconds_value, player)
        if not ok and not message:
            message = f"No local audio player is set up. The file is at {path}"
        self._log(
            "action",
            "Played a sound clip locally" if ok else "Could not play a sound clip",
            message[:300] if message else "Local playback result.",
            clip=clip.get("id"),
        )
        return {"ok": ok, "message": message, "clip": clip, "path": str(path)}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Register the ``offgrid sound`` arguments on *parser*."""
    parser.add_argument(
        "action",
        nargs="?",
        default="list",
        choices=[
            "enable",
            "disable",
            "status",
            "record",
            "import",
            "list",
            "show",
            "search",
            "play",
        ],
        help="enable, disable, status, record, import, list, show, search or play",
    )
    parser.add_argument(
        "value",
        nargs="?",
        default="",
        help="clip id for show/play, or search words for search",
    )
    parser.add_argument("--title", default="", help="record/import: clip title")
    parser.add_argument("--place", default="", help="record/import: place name")
    parser.add_argument(
        "--seconds",
        type=float,
        default=10.0,
        help="record: how long to record locally (default 10)",
    )
    parser.add_argument(
        "--tag",
        dest="tags",
        action="append",
        default=[],
        help="record/import: one tag (repeat for more)",
    )
    parser.add_argument("--note", default="", help="record/import: short note")
    parser.add_argument("--file", default="", help="import: audio file to copy into the library")
    parser.add_argument(
        "--consent",
        action="store_true",
        help="enable: confirm you agree to record locally",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "--workspace", default=".", help="workspace folder (default: current folder)"
    )


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def handle_cli(args: argparse.Namespace) -> int:
    """Run one ``offgrid sound`` command and return an exit code."""
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    action = getattr(args, "action", "list") or "list"
    as_json = bool(getattr(args, "json", False))
    value = str(getattr(args, "value", "") or "").strip()
    try:
        workspace.mkdir(parents=True, exist_ok=True)
        library = SoundLibrary(workspace)
        if action == "enable":
            status = library.enable(consent=bool(getattr(args, "consent", False)))
            if as_json:
                _print_json(status)
            else:
                print("Microphone recording is on for the sound library.")
                print(PRIVACY_NOTE)
            return 0
        if action == "disable":
            status = library.disable()
            if as_json:
                _print_json(status)
            else:
                print("Microphone recording is off. Consent is revoked. Saved clips are kept.")
            return 0
        if action == "status":
            status = library.status()
            if as_json:
                _print_json(status)
            else:
                print(
                    "Microphone recording is "
                    + ("on." if status["recording_enabled"] else "off.")
                )
                print(f"Saved clips: {status['clips']}")
                print(STORAGE_NOTE)
                print(PRIVACY_NOTE)
            return 0
        if action == "record":
            title = str(getattr(args, "title", "") or "").strip()
            if not title:
                print('Add --title "Words on the clip" for a new recording.')
                return 2
            result = library.record(
                title,
                place=getattr(args, "place", "") or "",
                seconds=getattr(args, "seconds", 10.0),
                tags=getattr(args, "tags", []) or [],
                note=getattr(args, "note", "") or "",
            )
            if as_json:
                _print_json(result)
            else:
                print(result.get("message") or "Recording finished.")
                if result.get("clip"):
                    print(PRIVACY_NOTE)
            return 0 if result.get("ok") else 1
        if action == "import":
            file_path = str(getattr(args, "file", "") or "").strip()
            title = str(getattr(args, "title", "") or "").strip()
            if not file_path or not title:
                print("Use: offgrid sound import --file PATH --title \"Words on the clip\"")
                return 2
            result = library.import_audio(
                file_path,
                title,
                place=getattr(args, "place", "") or "",
                tags=getattr(args, "tags", []) or [],
                note=getattr(args, "note", "") or "",
            )
            if as_json:
                _print_json(result)
            else:
                print(result["message"])
                print(STORAGE_NOTE)
            return 0
        if action == "list":
            clips = library.list_clips()
            if as_json:
                _print_json({"clips": clips, "count": len(clips)})
            elif not clips:
                print(
                    "No sound clips are saved yet. Import one with: "
                    'offgrid sound import --file clip.wav --title "Rain on tin"'
                )
            else:
                for clip in clips:
                    print(format_clip_line(clip))
            return 0
        if action == "show":
            if not value:
                print("Use: offgrid sound show CLIP_ID")
                return 2
            clip = library.show(value)
            if as_json:
                _print_json(clip)
            else:
                print(format_clip(clip))
            return 0
        if action == "search":
            if not value:
                print("Use: offgrid sound search WORDS")
                return 2
            found = library.search(value)
            if as_json:
                _print_json({"clips": found, "count": len(found)})
            elif not found:
                print(f"No clips match: {value}")
            else:
                for clip in found:
                    print(format_clip_line(clip))
            return 0
        if action == "play":
            if not value:
                print("Use: offgrid sound play CLIP_ID")
                return 2
            result = library.play(value)
            if as_json:
                _print_json(result)
            else:
                print(result.get("message") or "Playback finished.")
            return 0 if result.get("ok") else 1
        print("Unknown sound library action.")
        return 2
    except SoundError as exc:
        print(f"Sound library could not finish: {exc}")
        return 1
    except OSError as exc:
        print(f"Sound library could not finish: {exc}")
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(0)
