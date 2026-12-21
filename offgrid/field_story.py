"""Story Keeper: local oral histories, search and owner-made backups.

Story Keeper keeps spoken or typed family and camp histories on this machine.
Every story is a short text record with an optional reference to an audio file
the owner already keeps.  Nothing is uploaded, synced or sent anywhere.

What it does:

* transcribes one spoken story through a local speech-to-text engine or an
  injected local transcriber;
* saves stories under ``.offgrid/field/stories.json`` with a title, speaker,
  date, tags and transcript;
* searches titles, speakers, text and tags without a network call;
* writes an owner-named JSON backup file with a SHA-256 checksum, verifies it
  later, and merges new stories from a backup without overwriting local edits.

Honest limits:

* A transcript is what the local engine or the owner enters.  It can contain
  errors; read it before you save or share it.
* OffGrid does not record, copy, move or delete the owner's audio files.  An
  ``audio_ref`` is only a text reference.
* Stories and backups are not encrypted.  Keep the device and any backup file
  private.  An owner backup is an ordinary JSON file at the exact path the
  owner names.
* No real microphone or speech-recognition hardware was tested here.  The
  local microphone path uses the same local-only listener as field voice; when
  no engine is installed it says so plainly and no audio leaves the machine.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .path_safety import is_link_like
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "stories.json"
SCHEMA_VERSION = 1
BACKUP_FORMAT = "offgrid-stories-backup/1"
BACKUP_VERSION = 1
MAX_STORIES = 1000
MAX_BACKUPS = 100
MAX_TITLE = 160
MAX_SPEAKER = 120
MAX_TEXT = 20000
MAX_TAG = 40
MAX_TAGS = 12
MAX_DATE = 40
MAX_AUDIO_REF = 500
MAX_BACKUP_BYTES = 64 * 1024 * 1024

PRIVACY_NOTE = (
    "Stories are stored unencrypted in .offgrid/field/stories.json and owner "
    "backups are unencrypted JSON. Keep the device and any backup file "
    "private. OffGrid never uploads them."
)

TRANSCRIBE_LIMIT_NOTE = (
    "A transcript can contain errors. Read it before you save or share it."
)


class StoryError(ValueError):
    """A plain-language story problem that the owner can fix."""


def _clean_line(value: Any, limit: int, label: str, *, required: bool = False) -> str:
    if value is None:
        text = ""
    else:
        text = " ".join(str(value).split())
    if required and not text:
        raise StoryError(f"{label} cannot be empty")
    if len(text) > limit:
        raise StoryError(f"{label} is too long (maximum {limit} characters)")
    return text


def _clean_text(value: Any, limit: int, label: str, *, required: bool = False) -> str:
    if value is None:
        text = ""
    else:
        text = str(value).replace("\r\n", "\n").replace("\r", "\n")
        lines: List[str] = []
        for raw_line in text.split("\n"):
            line = " ".join(raw_line.split())
            lines.append(line)
        text = "\n".join(lines).strip()
    if required and not text:
        raise StoryError(f"{label} cannot be empty")
    if len(text) > limit:
        raise StoryError(f"{label} is too long (maximum {limit} characters)")
    return text


def _clean_tags(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        parts: Iterable[Any] = value.split(",")
    elif isinstance(value, (list, tuple, set)):
        parts = value
    else:
        raise StoryError("tags must be a list of short words")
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
            raise StoryError(f"a story can have at most {MAX_TAGS} tags")
    return tags


def _canonical_stories(stories: Sequence[Mapping[str, Any]]) -> bytes:
    return json.dumps(
        list(stories), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _stories_digest(stories: Sequence[Mapping[str, Any]]) -> str:
    return hashlib.sha256(_canonical_stories(stories)).hexdigest()


def _state_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _empty_state() -> Dict[str, Any]:
    return {"version": SCHEMA_VERSION, "stories": [], "backups": []}


def _sanitize_loaded_story(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return None
    ident = str(raw.get("id") or "").strip()
    if not ident or len(ident) > 40:
        return None
    try:
        title = _clean_line(raw.get("title"), MAX_TITLE, "title", required=True)
        text = _clean_text(raw.get("text"), MAX_TEXT, "text", required=True)
        speaker = _clean_line(raw.get("speaker"), MAX_SPEAKER, "speaker")
        date = _clean_line(raw.get("date"), MAX_DATE, "date")
        audio_ref = _clean_line(raw.get("audio_ref"), MAX_AUDIO_REF, "audio reference")
        tags = _clean_tags(raw.get("tags"))
    except StoryError:
        return None
    added_at = str(raw.get("added_at") or "")
    return {
        "id": ident,
        "title": title,
        "speaker": speaker,
        "text": text,
        "date": date,
        "tags": tags,
        "audio_ref": audio_ref,
        "added_at": added_at,
    }


def _sanitize_loaded_backup(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return None
    path = _clean_line(raw.get("path"), 1000, "backup path")
    sha256 = _clean_line(raw.get("sha256"), 128, "backup checksum")
    if not path or not sha256:
        return None
    try:
        count = max(0, int(raw.get("count") or 0))
    except (TypeError, ValueError):
        count = 0
    return {
        "path": path,
        "sha256": sha256,
        "count": count,
        "created_at": str(raw.get("created_at") or ""),
    }


def _format_story(story: Mapping[str, Any]) -> str:
    lines = [f"{story.get('title', '')} (id {story.get('id', '')})"]
    meta: List[str] = []
    if story.get("speaker"):
        meta.append(f"Speaker: {story['speaker']}")
    if story.get("date"):
        meta.append(f"Date: {story['date']}")
    if story.get("tags"):
        meta.append("Tags: " + ", ".join(str(tag) for tag in story["tags"]))
    if meta:
        lines.append(" | ".join(meta))
    if story.get("audio_ref"):
        lines.append(f"Audio reference: {story['audio_ref']}")
    text = str(story.get("text") or "")
    if text:
        lines.append("")
        lines.append(text)
    return "\n".join(lines)


def _format_story_line(story: Mapping[str, Any]) -> str:
    bits = [f"{story.get('id', '')}  {story.get('title', '')}"]
    if story.get("speaker"):
        bits.append(f"speaker: {story['speaker']}")
    if story.get("date"):
        bits.append(f"date: {story['date']}")
    if story.get("tags"):
        bits.append("tags: " + ", ".join(str(tag) for tag in story["tags"]))
    return " | ".join(bits)


class StoryKeeper:
    """Local oral-history store with search and owner-made backups."""

    def __init__(
        self,
        root: Any = ".",
        *,
        transcriber: Optional[Callable[..., Any]] = None,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.transcriber = transcriber
        self.clock = clock
        self._state = self._load()

    # -- state -------------------------------------------------------------
    def _load(self) -> Dict[str, Any]:
        raw = read_private_json(self.root, _state_path(self.root))
        state = _empty_state()
        if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
            return state
        stories_raw = raw.get("stories")
        if isinstance(stories_raw, list):
            stories: List[Dict[str, Any]] = []
            seen = set()
            for item in stories_raw:
                story = _sanitize_loaded_story(item)
                if story is None or story["id"] in seen:
                    continue
                seen.add(story["id"])
                stories.append(story)
                if len(stories) >= MAX_STORIES:
                    break
            state["stories"] = stories
        backups_raw = raw.get("backups")
        if isinstance(backups_raw, list):
            backups: List[Dict[str, Any]] = []
            for item in backups_raw[:MAX_BACKUPS]:
                backup = _sanitize_loaded_backup(item)
                if backup is not None:
                    backups.append(backup)
            state["backups"] = backups
        return state

    def _save(self) -> None:
        path = _state_path(self.root)
        if not safe_state_path(self.root, path):
            raise StoryError("the stories path is not safe to write")
        write_private_json(
            self.root,
            path,
            {
                "version": SCHEMA_VERSION,
                "stories": list(self._state.get("stories") or []),
                "backups": list(self._state.get("backups") or []),
            },
            error_cls=StoryError,
            invalid_message="the stories path is not safe to write",
            failure_prefix="the stories could not be saved",
        )

    def _now(self, clock: Optional[Callable[[], float]] = None) -> str:
        return utc_stamp(clock if callable(clock) else self.clock)

    def _new_id(self) -> str:
        taken = {story["id"] for story in self._state["stories"]}
        for _ in range(20):
            ident = uuid.uuid4().hex[:12]
            if ident not in taken:
                return ident
        raise StoryError("could not make a new story id; try again")

    def _find(self, ident: Any) -> Dict[str, Any]:
        key = str(ident or "").strip()
        if not key:
            raise StoryError("choose a story id or title")
        for story in self._state["stories"]:
            if story["id"] == key:
                return story
        matches = [
            story
            for story in self._state["stories"]
            if story["title"].casefold() == key.casefold()
        ]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise StoryError("more than one story has that title; use the story id")
        raise StoryError(f"no story found for: {key}")

    # -- transcription -----------------------------------------------------
    def _call_transcriber(self, seconds: float) -> Tuple[bool, str, str]:
        transcriber = self.transcriber
        engine_note = ""
        if transcriber is None:
            try:
                from .voice import listen as local_listen

                transcriber = local_listen
            except Exception as exc:  # noqa: BLE001 - keep the error plain
                return (
                    False,
                    "",
                    f"The local speech-to-text engine could not be loaded: {exc}",
                )
        try:
            try:
                result = transcriber(seconds=seconds)
            except TypeError:
                result = transcriber()
        except Exception as exc:  # noqa: BLE001 - show the error, stay usable
            return False, "", f"The local microphone could not be used: {exc}"
        if isinstance(result, str):
            return True, _clean_text(result, MAX_TEXT, "transcript"), "Transcribed locally."
        if isinstance(result, (tuple, list)) and len(result) >= 3:
            ok = bool(result[0])
            try:
                text = _clean_text(result[1] or "", MAX_TEXT, "transcript")
            except StoryError:
                text = str(result[1] or "")[:MAX_TEXT]
            message = str(result[2] or "")
            if not ok and not engine_note:
                engine_note = message or "The local speech-to-text engine did not answer."
            return ok, text if ok else "", engine_note or message
        return False, "", "The local transcriber returned an unexpected answer."

    def transcribe(self, seconds: float = 8.0) -> Dict[str, Any]:
        """Listen locally and return a transcript candidate to save."""
        try:
            wait = float(seconds)
        except (TypeError, ValueError):
            raise StoryError("seconds must be a number") from None
        if wait != wait:
            raise StoryError("seconds must be a number")
        wait = max(1.0, min(wait, 60.0))
        ok, text, message = self._call_transcriber(wait)
        if not ok:
            note = message or "The local speech-to-text engine did not answer."
            if "no audio left this machine" not in note.lower():
                note = note.rstrip(" .") + ". No audio left this machine."
            return {
                "ok": False,
                "text": "",
                "message": note,
                "local_only": True,
                "note": TRANSCRIBE_LIMIT_NOTE,
            }
        return {
            "ok": True,
            "text": text,
            "message": message or "Transcribed locally.",
            "local_only": True,
            "note": TRANSCRIBE_LIMIT_NOTE,
        }

    # -- stories -----------------------------------------------------------
    def add_story(
        self,
        title: Any,
        speaker: Any = "",
        text: Any = "",
        *,
        date: Any = "",
        tags: Any = None,
        audio_ref: Any = "",
        clock: Optional[Callable[[], float]] = None,
    ) -> Dict[str, Any]:
        clean_title = _clean_line(title, MAX_TITLE, "title", required=True)
        clean_text = _clean_text(text, MAX_TEXT, "text", required=True)
        clean_speaker = _clean_line(speaker, MAX_SPEAKER, "speaker")
        clean_date = _clean_line(date, MAX_DATE, "date")
        clean_tags = _clean_tags(tags)
        clean_audio = _clean_line(audio_ref, MAX_AUDIO_REF, "audio reference")
        if len(self._state["stories"]) >= MAX_STORIES:
            raise StoryError(f"the story list is full (maximum {MAX_STORIES} stories)")
        story = {
            "id": self._new_id(),
            "title": clean_title,
            "speaker": clean_speaker,
            "text": clean_text,
            "date": clean_date,
            "tags": clean_tags,
            "audio_ref": clean_audio,
            "added_at": self._now(clock),
        }
        self._state["stories"].append(story)
        self._save()
        return dict(story)

    def list_stories(self) -> List[Dict[str, Any]]:
        return [dict(story) for story in self._state["stories"]]

    def show(self, ident: Any) -> Dict[str, Any]:
        return dict(self._find(ident))

    def search(self, query: Any) -> List[Dict[str, Any]]:
        words = " ".join(str(query or "").split()).casefold()
        if not words:
            raise StoryError("enter words to search for")
        found: List[Dict[str, Any]] = []
        for story in self._state["stories"]:
            haystack = "\n".join(
                [
                    story.get("title", ""),
                    story.get("speaker", ""),
                    story.get("text", ""),
                    story.get("date", ""),
                    " ".join(story.get("tags") or []),
                ]
            ).casefold()
            if words in haystack:
                found.append(dict(story))
        return found

    def status(self) -> Dict[str, Any]:
        stories = self._state["stories"]
        backups = self._state["backups"]
        return {
            "count": len(stories),
            "total_chars": sum(len(story.get("text", "")) for story in stories),
            "backup_count": len(backups),
            "last_backup_at": backups[-1]["created_at"] if backups else "",
            "privacy_note": PRIVACY_NOTE,
            "note": TRANSCRIBE_LIMIT_NOTE,
        }

    # -- backups -----------------------------------------------------------
    def _backup_destination(self, out_path: Any) -> Path:
        raw = str(out_path or "").strip()
        if not raw:
            raise StoryError("choose a backup file with --out PATH")
        dest = Path(raw).expanduser()
        if is_link_like(dest):
            raise StoryError("the backup path must not be a symbolic link")
        if dest.exists() and dest.is_dir():
            raise StoryError("the backup path must be a file, not a folder")
        parent = dest.parent
        if parent.exists() and not parent.is_dir():
            raise StoryError("the backup folder is not a folder")
        probe = parent
        for _ in range(40):
            if is_link_like(probe):
                raise StoryError("the backup folder must not contain a symbolic link")
            if probe.exists() or probe.parent == probe:
                break
            probe = probe.parent
        return dest

    def backup(self, out_path: Any, *, clock: Optional[Callable[[], float]] = None) -> Dict[str, Any]:
        """Write one owner-named JSON backup file with a checksum."""
        dest = self._backup_destination(out_path)
        stories = [dict(story) for story in self._state["stories"]]
        created_at = self._now(clock)
        digest = _stories_digest(stories)
        payload = {
            "format": BACKUP_FORMAT,
            "version": BACKUP_VERSION,
            "created_at": created_at,
            "count": len(stories),
            "stories": stories,
            "sha256": digest,
        }
        try:
            if not dest.parent.exists():
                dest.parent.mkdir(parents=True, exist_ok=True)
            if is_link_like(dest.parent):
                raise StoryError("the backup folder must not be a symbolic link")
            temporary = dest.with_name(dest.name + ".tmp")
            if is_link_like(temporary):
                raise StoryError("the temporary backup path must not be a symbolic link")
            if is_link_like(dest):
                raise StoryError("the backup path must not be a symbolic link")
            temporary.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            if is_link_like(dest):
                raise StoryError("the backup path must not be a symbolic link")
            temporary.replace(dest)
        except StoryError:
            raise
        except OSError as exc:
            raise StoryError(f"the backup could not be written: {exc}") from None
        record = {
            "path": str(dest),
            "sha256": digest,
            "count": len(stories),
            "created_at": created_at,
        }
        backups = list(self._state.get("backups") or [])
        backups.append(record)
        self._state["backups"] = backups[-MAX_BACKUPS:]
        self._save()
        return {
            "ok": True,
            "path": str(dest),
            "count": len(stories),
            "sha256": digest,
            "created_at": created_at,
            "privacy_note": PRIVACY_NOTE,
        }

    def _read_backup(self, path: Any) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
        source = Path(str(path or "").strip()).expanduser()
        if not str(path or "").strip():
            raise StoryError("choose a backup file with --file PATH")
        if is_link_like(source):
            raise StoryError("the backup file must not be a symbolic link")
        if not source.is_file():
            raise StoryError(f"no such backup file: {source}")
        try:
            if source.stat().st_size > MAX_BACKUP_BYTES:
                raise StoryError("the backup file is too large to read safely")
            raw = source.read_text(encoding="utf-8")
            data = json.loads(raw)
        except StoryError:
            raise
        except (OSError, ValueError, UnicodeError) as exc:
            raise StoryError(f"the backup file could not be read: {exc}") from None
        if not isinstance(data, Mapping):
            return None, {"ok": False, "count": 0, "message": "This is not a Story Keeper backup."}
        if data.get("format") != BACKUP_FORMAT or data.get("version") != BACKUP_VERSION:
            return None, {
                "ok": False,
                "count": 0,
                "message": "This is not a Story Keeper backup, or it is from an unknown version.",
            }
        stories_raw = data.get("stories")
        if not isinstance(stories_raw, list):
            return None, {"ok": False, "count": 0, "message": "The backup has no story list."}
        expected = str(data.get("sha256") or "")
        actual = _stories_digest(stories_raw)
        if not expected or not hmac.compare_digest(expected, actual):
            return None, {
                "ok": False,
                "count": len(stories_raw),
                "message": (
                    "The backup failed its checksum. The file was changed or "
                    "damaged. Do not restore from it."
                ),
            }
        return data, {"ok": True, "count": len(stories_raw), "message": "The backup checksum is good."}

    def verify_backup(self, path: Any) -> Dict[str, Any]:
        """Check one backup file and report plainly if it changed."""
        _data, report = self._read_backup(path)
        return report

    def restore_backup(self, path: Any) -> Dict[str, Any]:
        """Merge new stories from one verified backup without overwriting local ones."""
        data, report = self._read_backup(path)
        if not report.get("ok") or data is None:
            raise StoryError(str(report.get("message") or "the backup could not be used"))
        existing = {story["id"] for story in self._state["stories"]}
        added = 0
        skipped = 0
        for raw in data.get("stories") or []:
            story = _sanitize_loaded_story(raw)
            if story is None or story["id"] in existing:
                skipped += 1
                continue
            if len(self._state["stories"]) >= MAX_STORIES:
                skipped += 1
                continue
            existing.add(story["id"])
            self._state["stories"].append(story)
            added += 1
        if added:
            self._save()
        return {
            "ok": True,
            "added": added,
            "skipped": skipped,
            "total": len(self._state["stories"]),
        }

    def backups(self) -> List[Dict[str, Any]]:
        return [dict(item) for item in self._state.get("backups") or []]


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Register the ``offgrid story`` arguments on *parser*."""
    parser.add_argument(
        "action",
        nargs="?",
        default="list",
        choices=[
            "add",
            "list",
            "show",
            "search",
            "transcribe",
            "backup",
            "verify",
            "restore",
            "backups",
            "status",
        ],
        help="list, add, show, search, transcribe, backup, verify, restore, backups or status",
    )
    parser.add_argument(
        "value",
        nargs="?",
        default="",
        help="story id or title for show, search words, or a backup path for verify/restore",
    )
    parser.add_argument("--title", default="", help="add: story title")
    parser.add_argument("--speaker", default="", help="add: who told the story")
    parser.add_argument("--text", default="", help="add: transcript text")
    parser.add_argument("--date", default="", help="add: date or year the story is about")
    parser.add_argument(
        "--tag",
        dest="tags",
        action="append",
        default=[],
        help="add: one tag (repeat for more)",
    )
    parser.add_argument(
        "--audio-ref",
        dest="audio_ref",
        default="",
        help="add: text reference to an audio file; OffGrid never copies or deletes it",
    )
    parser.add_argument(
        "--seconds",
        type=float,
        default=8.0,
        help="transcribe: how long to listen locally (default 8)",
    )
    parser.add_argument("--out", default="", help="backup: owner-named backup file to write")
    parser.add_argument(
        "--file",
        default="",
        help="verify or restore: backup file to read",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "--workspace", default=".", help="workspace folder (default: current folder)"
    )


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def handle_cli(args: argparse.Namespace) -> int:
    """Run one ``offgrid story`` command and return an exit code."""
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    action = getattr(args, "action", "list") or "list"
    as_json = bool(getattr(args, "json", False))
    value = str(getattr(args, "value", "") or "").strip()
    try:
        keeper = StoryKeeper(workspace)
        if action == "add":
            story = keeper.add_story(
                args.title,
                args.speaker,
                args.text,
                date=args.date,
                tags=getattr(args, "tags", []) or [],
                audio_ref=args.audio_ref,
            )
            if as_json:
                _print_json(story)
            else:
                print(f"Saved story {story['id']}: {story['title']}")
                if not story.get("speaker"):
                    print("Add a speaker next time with --speaker NAME.")
                print(PRIVACY_NOTE)
            return 0
        if action == "list":
            stories = keeper.list_stories()
            if as_json:
                _print_json({"stories": stories, "count": len(stories)})
            elif not stories:
                print("No stories are saved yet. Add one with: offgrid story add --title \"...\" --text \"...\"")
            else:
                for story in stories:
                    print(_format_story_line(story))
            return 0
        if action == "show":
            story = keeper.show(value)
            if as_json:
                _print_json(story)
            else:
                print(_format_story(story))
            return 0
        if action == "search":
            found = keeper.search(value)
            if as_json:
                _print_json({"stories": found, "count": len(found)})
            elif not found:
                print(f"No stories match: {value}")
            else:
                for story in found:
                    print(_format_story_line(story))
            return 0
        if action == "transcribe":
            result = keeper.transcribe(args.seconds)
            if as_json:
                _print_json(result)
            elif result.get("ok"):
                print(result.get("text", ""))
                print("")
                print("Save it with: offgrid story add --title \"...\" --text \"...\"")
                print(TRANSCRIBE_LIMIT_NOTE)
            else:
                print(result.get("message", "The local speech-to-text engine did not answer."))
            return 0 if result.get("ok") else 1
        if action == "backup":
            out = args.out or value
            result = keeper.backup(out)
            if as_json:
                _print_json(result)
            else:
                print(f"Wrote {result['count']} stories to {result['path']}")
                print(f"SHA-256: {result['sha256']}")
                print(PRIVACY_NOTE)
            return 0
        if action == "verify":
            path = args.file or value
            report = keeper.verify_backup(path)
            if as_json:
                _print_json(report)
            else:
                print(report.get("message", ""))
            return 0 if report.get("ok") else 1
        if action == "restore":
            path = args.file or value
            result = keeper.restore_backup(path)
            if as_json:
                _print_json(result)
            else:
                print(
                    f"Restored {result['added']} new stories "
                    f"(skipped {result['skipped']}). Total stories: {result['total']}."
                )
            return 0
        if action == "backups":
            items = keeper.backups()
            if as_json:
                _print_json({"backups": items, "count": len(items)})
            elif not items:
                print("No owner backups are recorded yet.")
            else:
                for item in items:
                    print(
                        f"{item['created_at']}  {item['path']}  "
                        f"({item['count']} stories, sha256 {item['sha256'][:12]}...)"
                    )
            return 0
        status = keeper.status()
        if as_json:
            _print_json(status)
        else:
            print(f"Stories: {status['count']} ({status['total_chars']} characters)")
            print(f"Owner backups recorded: {status['backup_count']}")
            if status["last_backup_at"]:
                print(f"Last backup: {status['last_backup_at']}")
            print(status["privacy_note"])
        return 0
    except (StoryError, OSError) as exc:
        print(f"Story Keeper could not finish: {exc}")
        return 2
