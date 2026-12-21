"""Dream journal and sleep coach: local notes, local search, sourced habits.

This tool keeps two kinds of owner notes on this machine:

* dreams: title, text, optional date, tags, mood and notes;
* sleep logs: date, hours slept, optional 1 to 5 quality and notes.

The sleep coach reads your own sleep logs and gives general guidance from the
cited official sources.  It does not diagnose a sleep disorder, does not
prescribe treatment and does not send anything anywhere.

Honest limits:

* Dreams and sleep notes are stored unencrypted in
  ``.offgrid/field/sleep.json``.  Keep the device and account locked.  OffGrid
  does not sync or upload them.  Copy that file yourself if you want a backup.
* The recommended adult sleep range (7 to 9 hours) and the healthy sleep
  habits come from the NHLBI; the CDC says adults should get at least 7 hours.
  These are general recommendations, not a diagnosis or a personal target.
* Talk to a clinician about ongoing sleep problems.  A 1 to 2 week sleep diary
  can help a doctor understand them.
"""

from __future__ import annotations

import argparse
import json
import uuid
from datetime import date as _date
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional

from .field_sources import source_records
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "sleep.json"
SCHEMA_VERSION = 1

MAX_ID = 40
MAX_TITLE = 160
MAX_TEXT = 20_000
MAX_TAG = 40
MAX_TAGS = 12
MAX_MOOD = 80
MAX_NOTES = 1_000
MAX_DATE = 10
MAX_SLEEP_RECORDS = 2_000
MAX_DREAM_RECORDS = 2_000

RECOMMENDED_ADULT_HOURS = "7 to 9"
MIN_RECOMMENDED_ADULT_HOURS = 7.0

PRIVACY_NOTE = (
    "Dreams and sleep notes stay on this machine in .offgrid/field/sleep.json. "
    "They are stored unencrypted, so keep your device and account locked. "
    "OffGrid does not sync or upload them."
)

DISCLAIMER = (
    "General sleep guidance only, not a diagnosis or medical advice. Talk to a "
    "doctor if sleep problems affect your daily activities."
)

STOP_AND_GET_HELP = (
    "If sleep problems affect your daily activities, talk to a doctor. A sleep "
    "diary for 1 to 2 weeks can help your doctor understand your sleep. "
    "Chronic insomnia is trouble falling or staying asleep at least 3 nights "
    "a week for 3 months or longer. Call local emergency services if you are "
    "in immediate danger."
)

SOURCE_IDS = (
    "nhlbi-sleep-duration",
    "nhlbi-healthy-sleep-habits",
    "nhlbi-insomnia-diagnosis",
    "cdc-sleep-adults",
)

# Healthy habits kept close to the wording of the NHLBI source.
HABITS = (
    {
        "id": "consistent-schedule",
        "habit": "Go to bed and wake up at the same time every day.",
        "source_ids": ("nhlbi-healthy-sleep-habits",),
    },
    {
        "id": "weekend-schedule",
        "habit": (
            "Keep the same sleep schedule on weeknights and weekends, and limit "
            "the difference to no more than about an hour."
        ),
        "source_ids": ("nhlbi-healthy-sleep-habits",),
    },
    {
        "id": "quiet-hour",
        "habit": "Use the hour before bed for quiet time.",
        "source_ids": ("nhlbi-healthy-sleep-habits",),
    },
    {
        "id": "light-and-exercise",
        "habit": (
            "Avoid intense exercise and bright artificial light such as from a "
            "TV or computer screen before bed."
        ),
        "source_ids": ("nhlbi-healthy-sleep-habits",),
    },
    {
        "id": "meals-and-alcohol",
        "habit": (
            "Avoid heavy or large meals within a few hours of bedtime, and "
            "avoid alcoholic drinks before bed."
        ),
        "source_ids": ("nhlbi-healthy-sleep-habits",),
    },
    {
        "id": "nicotine-caffeine",
        "habit": "Avoid nicotine and caffeine, including caffeinated drinks and chocolate.",
        "source_ids": ("nhlbi-healthy-sleep-habits",),
    },
)


class SleepError(ValueError):
    """A dream or sleep entry was empty, too long, or out of range."""


def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).split())
    return text[:limit]


def _require_text(value: Any, label: str, limit: int) -> str:
    text = _clean(value, limit)
    if not text:
        raise SleepError(f"{label} cannot be empty")
    return text


def _check_id(value: Any) -> str:
    text = _clean(value, MAX_ID)
    if not text:
        raise SleepError("an entry id is required")
    return text


def _check_iso_date(value: Any, label: str = "date", *, required: bool = False) -> str:
    text = _clean(value, MAX_DATE)
    if not text:
        if required:
            raise SleepError(f"{label} is required in YYYY-MM-DD form")
        return ""
    try:
        parsed = _date.fromisoformat(text)
    except ValueError:
        raise SleepError(f"{label} must be a real date in YYYY-MM-DD form") from None
    if parsed.isoformat() != text:
        raise SleepError(f"{label} must be a real date in YYYY-MM-DD form")
    return text


def _check_hours(value: Any) -> float:
    if isinstance(value, bool):
        raise SleepError("hours must be a number between 0 and 24")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise SleepError("hours must be a number between 0 and 24") from None
    if number != number or number <= 0 or number > 24:
        raise SleepError("hours must be a number greater than 0 and at most 24")
    return round(number, 2)


def _check_quality(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise SleepError("quality must be a whole number from 1 to 5")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise SleepError("quality must be a whole number from 1 to 5") from None
    if str(value).strip() not in (str(number),):
        raise SleepError("quality must be a whole number from 1 to 5")
    if number < 1 or number > 5:
        raise SleepError("quality must be a whole number from 1 to 5")
    return number


def _check_tags(tags: Any) -> List[str]:
    if tags is None:
        return []
    if isinstance(tags, str):
        raw: Iterable[Any] = [part for part in tags.split(",")]
    elif isinstance(tags, (list, tuple)):
        raw = tags
    else:
        raise SleepError("tags must be a list of short words")
    cleaned: List[str] = []
    seen = set()
    for item in raw:
        tag = _clean(item, MAX_TAG)
        if not tag:
            continue
        key = tag.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(tag)
        if len(cleaned) > MAX_TAGS:
            raise SleepError(f"use at most {MAX_TAGS} tags")
    return cleaned


def _path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _empty_state() -> Dict[str, Any]:
    return {"version": SCHEMA_VERSION, "dreams": [], "sleep": []}


def _load(root: Path) -> Dict[str, Any]:
    raw = read_private_json(Path(root).expanduser(), _path(root))
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    dreams = raw.get("dreams")
    if isinstance(dreams, list):
        state["dreams"] = [dict(item) for item in dreams[:MAX_DREAM_RECORDS] if isinstance(item, Mapping)]
    logs = raw.get("sleep")
    if isinstance(logs, list):
        state["sleep"] = [dict(item) for item in logs[:MAX_SLEEP_RECORDS] if isinstance(item, Mapping)]
    return state


def _save(root: Path, state: Mapping[str, Any]) -> None:
    base = Path(root).expanduser()
    path = _path(base)
    if not safe_state_path(base, path):
        raise SleepError("the dream journal path is not safe to write")
    payload = {
        "version": SCHEMA_VERSION,
        "dreams": list(state.get("dreams") or [])[:MAX_DREAM_RECORDS],
        "sleep": list(state.get("sleep") or [])[:MAX_SLEEP_RECORDS],
    }
    write_private_json(
        base,
        path,
        payload,
        error_cls=SleepError,
        invalid_message="the dream journal path is not safe to write",
        failure_prefix="the dream journal could not be saved",
    )


def _source_list(ids: Iterable[str]) -> List[Dict[str, str]]:
    return source_records(tuple(ids))


class SleepJournal:
    """Local dream journal and sleep log with a sourced sleep coach."""

    def __init__(self, root: Any, *, clock: Optional[Any] = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock
        self._state = _load(self.root)

    # -- dreams ---------------------------------------------------------
    def add_dream(
        self,
        title: Any,
        text: Any,
        *,
        date: Any = "",
        tags: Any = None,
        mood: Any = "",
        notes: Any = "",
        clock: Optional[Any] = None,
    ) -> Dict[str, Any]:
        entry = {
            "id": uuid.uuid4().hex[:10],
            "title": _require_text(title, "dream title", MAX_TITLE),
            "text": _require_text(text, "dream text", MAX_TEXT),
            "date": _check_iso_date(date, "dream date"),
            "tags": _check_tags(tags),
            "mood": _clean(mood, MAX_MOOD),
            "notes": _clean(notes, MAX_NOTES),
            "added_at": utc_stamp(clock or self.clock),
        }
        self._state["dreams"].append(entry)
        _save(self.root, self._state)
        return dict(entry)

    def list_dreams(self) -> List[Dict[str, Any]]:
        return [dict(item) for item in self._state["dreams"]]

    def show_dream(self, ident: Any) -> Dict[str, Any]:
        wanted = _check_id(ident)
        for item in self._state["dreams"]:
            if str(item.get("id")) == wanted:
                return dict(item)
        raise SleepError(f"no dream entry with id {wanted}")

    def search_dreams(self, query: Any) -> List[Dict[str, Any]]:
        needle = _clean(query, MAX_TEXT).casefold()
        if not needle:
            raise SleepError("give a word or phrase to search for")
        found: List[Dict[str, Any]] = []
        for item in self._state["dreams"]:
            haystack = " ".join(
                [
                    str(item.get("title") or ""),
                    str(item.get("text") or ""),
                    " ".join(str(tag) for tag in item.get("tags") or []),
                    str(item.get("mood") or ""),
                    str(item.get("notes") or ""),
                ]
            ).casefold()
            if needle in haystack:
                found.append(dict(item))
        return found

    # -- sleep logs -----------------------------------------------------
    def add_sleep(
        self,
        date: Any,
        hours: Any,
        *,
        quality: Any = None,
        notes: Any = "",
        clock: Optional[Any] = None,
    ) -> Dict[str, Any]:
        entry = {
            "id": uuid.uuid4().hex[:10],
            "date": _check_iso_date(date, "sleep date", required=True),
            "hours": _check_hours(hours),
            "quality": _check_quality(quality),
            "notes": _clean(notes, MAX_NOTES),
            "added_at": utc_stamp(clock or self.clock),
        }
        self._state["sleep"].append(entry)
        _save(self.root, self._state)
        return dict(entry)

    def list_sleep(self) -> List[Dict[str, Any]]:
        return [dict(item) for item in self._state["sleep"]]

    def sleep_summary(self) -> Dict[str, Any]:
        logs = self._state["sleep"]
        hours: List[float] = []
        for item in logs:
            try:
                value = float(item.get("hours"))
            except (TypeError, ValueError):
                continue
            if value == value and 0 < value <= 24:
                hours.append(value)
        note = (
            "Average from your own sleep logs. The NHLBI recommends 7 to 9 hours "
            "a night for adults, and the CDC says adults should get at least 7 "
            "hours. This is not a diagnosis."
        )
        return {
            "count": len(hours),
            "average_hours": round(sum(hours) / len(hours), 2) if hours else None,
            "min_hours": round(min(hours), 2) if hours else None,
            "max_hours": round(max(hours), 2) if hours else None,
            "recommended_adult_hours": RECOMMENDED_ADULT_HOURS,
            "privacy_note": PRIVACY_NOTE,
            "note": note,
        }

    # -- coach ----------------------------------------------------------
    def habits(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for row in HABITS:
            out.append(
                {
                    "id": row["id"],
                    "habit": row["habit"],
                    "sources": _source_list(row["source_ids"]),
                }
            )
        return out

    def coach(self) -> Dict[str, Any]:
        summary = self.sleep_summary()
        habits = self.habits()
        alerts: List[Dict[str, Any]] = []
        level = "none"
        average = summary.get("average_hours")
        if summary["count"] and average is not None and float(average) < MIN_RECOMMENDED_ADULT_HOURS:
            level = "warning"
            habit_text = " ".join(f"- {row['habit']}" for row in habits)
            alerts.append(
                {
                    "id": "short-sleep",
                    "level": "warning",
                    "title": "Average sleep is below 7 hours",
                    "why": (
                        "The NHLBI recommends 7 to 9 hours of sleep a night for "
                        "adults, and the CDC says adults should get at least 7 "
                        f"hours. Your {summary['count']} sleep log(s) average "
                        f"{average} hours."
                    ),
                    "recognize": (
                        "Your own sleep logs average less than 7 hours a night. "
                        "This is a pattern in your notes, not a medical finding."
                    ),
                    "safe_procedure": (
                        "Give yourself enough time to sleep and try these habits "
                        f"from the NHLBI: {habit_text}"
                    ),
                    "stop_and_get_help": STOP_AND_GET_HELP,
                    "sources": _source_list(
                        (
                            "nhlbi-sleep-duration",
                            "cdc-sleep-adults",
                            "nhlbi-healthy-sleep-habits",
                            "nhlbi-insomnia-diagnosis",
                        )
                    ),
                }
            )
            note = (
                "Your average is below the cited 7-hour minimum. Follow the "
                "habits, keep logging sleep, and talk to a doctor if sleep "
                "problems affect your daily activities. This is not a diagnosis."
            )
        elif summary["count"]:
            note = (
                "Your logged average is within or above the cited adult "
                "recommendation of 7 to 9 hours. Keep logging if you want to see "
                "a pattern. This is not a diagnosis."
            )
        else:
            note = (
                "No sleep logs yet. Add one with: offgrid sleep sleep-add "
                "--date YYYY-MM-DD --hours 7.5"
            )
        return {
            "summary": summary,
            "level": level,
            "alerts": alerts,
            "habits": habits,
            "stop_and_get_help": STOP_AND_GET_HELP,
            "sources": self.sources(),
            "privacy_note": PRIVACY_NOTE,
            "note": note,
        }

    def summary(self) -> Dict[str, Any]:
        return {
            "dreams": len(self._state["dreams"]),
            "sleep_logs": len(self._state["sleep"]),
            "sleep": self.sleep_summary(),
            "privacy_note": PRIVACY_NOTE,
            "note": DISCLAIMER,
        }

    def sources(self) -> List[Dict[str, str]]:
        return _source_list(SOURCE_IDS)


# ---------------------------------------------------------------------------
# plain text formatting
# ---------------------------------------------------------------------------
def format_dream(entry: Mapping[str, Any]) -> str:
    lines = [f"{entry.get('title', '')} (id {entry.get('id', '')})"]
    if entry.get("date"):
        lines.append(f"Date: {entry['date']}")
    if entry.get("mood"):
        lines.append(f"Mood: {entry['mood']}")
    if entry.get("tags"):
        lines.append("Tags: " + ", ".join(str(tag) for tag in entry["tags"]))
    lines.append(str(entry.get("text", "")))
    if entry.get("notes"):
        lines.append(f"Notes: {entry['notes']}")
    return "\n".join(lines)


def format_sleep(entry: Mapping[str, Any]) -> str:
    quality = entry.get("quality")
    bits = [f"{entry.get('date', '')}: {entry.get('hours', '')} hours"]
    if quality is not None:
        bits.append(f"quality {quality}/5")
    line = " | ".join(bits) + f" (id {entry.get('id', '')})"
    if entry.get("notes"):
        line += f"\n  {entry['notes']}"
    return line


def format_sources(records: Iterable[Mapping[str, Any]]) -> List[str]:
    lines: List[str] = []
    for row in records:
        lines.append(
            f"- {row.get('publisher', '')}, {row.get('title', '')} ({row.get('url', '')})"
        )
    return lines


def format_summary(data: Mapping[str, Any]) -> str:
    sleep = data.get("sleep") if isinstance(data.get("sleep"), Mapping) else {}
    lines = [
        f"Dreams saved: {data.get('dreams', 0)}",
        f"Sleep logs saved: {data.get('sleep_logs', 0)}",
    ]
    if sleep.get("count"):
        lines.append(
            "Average sleep: "
            f"{sleep.get('average_hours')} hours over {sleep.get('count')} log(s) "
            f"(min {sleep.get('min_hours')}, max {sleep.get('max_hours')})."
        )
    else:
        lines.append("Average sleep: no sleep logs yet.")
    lines.append(
        "Recommended for adults: "
        f"{sleep.get('recommended_adult_hours', RECOMMENDED_ADULT_HOURS)} hours "
        "(NHLBI); CDC says adults should get at least 7 hours."
    )
    lines.append(str(data.get("note", DISCLAIMER)))
    lines.append("Privacy: " + PRIVACY_NOTE)
    return "\n".join(lines)


def format_coach(result: Mapping[str, Any]) -> str:
    lines = [f"Sleep coach level: {result.get('level', 'none')}"]
    for alert in result.get("alerts") or []:
        lines.append("")
        lines.append(f"[{str(alert.get('level', '')).upper()}] {alert.get('title', '')}")
        lines.append(f"Why: {alert.get('why', '')}")
        lines.append(f"Recognize: {alert.get('recognize', '')}")
        lines.append(f"Safe path: {alert.get('safe_procedure', '')}")
        lines.append(f"Get help: {alert.get('stop_and_get_help', '')}")
        lines.extend(format_sources(alert.get("sources") or []))
    lines.append("")
    lines.append("Healthy sleep habits (NHLBI):")
    for row in result.get("habits") or []:
        lines.append(f"- {row.get('habit', '')}")
    lines.append("")
    lines.append(f"Get help: {result.get('stop_and_get_help', STOP_AND_GET_HELP)}")
    lines.append(str(result.get("note", "")))
    lines.append("Sources:")
    lines.extend(format_sources(result.get("sources") or []))
    lines.append("Privacy: " + str(result.get("privacy_note", PRIVACY_NOTE)))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI hooks
# ---------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Register the ``offgrid sleep`` arguments on *parser*."""
    parser.add_argument(
        "action",
        nargs="?",
        default="summary",
        choices=[
            "dream-add",
            "dream-list",
            "dream-show",
            "dream-search",
            "sleep-add",
            "sleep-list",
            "summary",
            "coach",
            "habits",
            "sources",
        ],
        help="dream entry, sleep log, summary, coach, habits or sources",
    )
    parser.add_argument(
        "value", nargs="?", default="", help="dream id for show, or search words"
    )
    parser.add_argument("--title", default="", help="dream title")
    parser.add_argument("--text", default="", help="dream text")
    parser.add_argument("--date", default="", help="entry date in YYYY-MM-DD form")
    parser.add_argument(
        "--tag", action="append", default=[], help="tag for a dream (repeat for more)"
    )
    parser.add_argument("--mood", default="", help="short mood word for a dream")
    parser.add_argument("--hours", type=float, default=None, help="hours slept")
    parser.add_argument(
        "--quality", type=int, default=None, help="optional sleep quality from 1 to 5"
    )
    parser.add_argument("--notes", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "--workspace", default=".", help="workspace folder (default: current folder)"
    )


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def handle_cli(args: argparse.Namespace) -> int:
    """Run one ``offgrid sleep`` command and return an exit code."""
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    action = getattr(args, "action", "summary") or "summary"
    as_json = bool(getattr(args, "json", False))
    value = str(getattr(args, "value", "") or "").strip()
    try:
        workspace.mkdir(parents=True, exist_ok=True)
        journal = SleepJournal(workspace)
        if action == "dream-add":
            entry = journal.add_dream(
                getattr(args, "title", ""),
                getattr(args, "text", ""),
                date=getattr(args, "date", ""),
                tags=getattr(args, "tag", None),
                mood=getattr(args, "mood", ""),
                notes=getattr(args, "notes", ""),
            )
            if as_json:
                _print_json(entry)
            else:
                print(format_dream(entry))
            return 0
        if action == "dream-list":
            dreams = journal.list_dreams()
            if as_json:
                _print_json({"dreams": dreams, "count": len(dreams), "privacy_note": PRIVACY_NOTE})
            elif not dreams:
                print("No dreams saved yet. Add one with: offgrid sleep dream-add")
            else:
                for index, entry in enumerate(dreams):
                    if index:
                        print("")
                    print(format_dream(entry))
            return 0
        if action == "dream-show":
            entry = journal.show_dream(value)
            if as_json:
                _print_json(entry)
            else:
                print(format_dream(entry))
            return 0
        if action == "dream-search":
            matches = journal.search_dreams(value)
            if as_json:
                _print_json({"matches": matches, "count": len(matches)})
            elif not matches:
                print(f"No dreams match {value!r}.")
            else:
                for index, entry in enumerate(matches):
                    if index:
                        print("")
                    print(format_dream(entry))
            return 0
        if action == "sleep-add":
            entry = journal.add_sleep(
                getattr(args, "date", ""),
                getattr(args, "hours", None),
                quality=getattr(args, "quality", None),
                notes=getattr(args, "notes", ""),
            )
            if as_json:
                _print_json(entry)
            else:
                print(format_sleep(entry))
            return 0
        if action == "sleep-list":
            logs = journal.list_sleep()
            if as_json:
                _print_json({"logs": logs, "count": len(logs)})
            elif not logs:
                print("No sleep logs saved yet. Add one with: offgrid sleep sleep-add")
            else:
                for entry in logs:
                    print(format_sleep(entry))
            return 0
        if action == "summary":
            data = journal.summary()
            if as_json:
                _print_json(data)
            else:
                print(format_summary(data))
            return 0
        if action == "coach":
            result = journal.coach()
            if as_json:
                _print_json(result)
            else:
                print(format_coach(result))
            return 1 if result.get("level") == "warning" else 0
        if action == "habits":
            rows = journal.habits()
            if as_json:
                _print_json({"habits": rows})
            else:
                for row in rows:
                    print(f"- {row['habit']}")
            return 0
        if action == "sources":
            rows = journal.sources()
            if as_json:
                _print_json({"sources": rows})
            else:
                print("\n".join(format_sources(rows)))
            return 0
        raise SleepError(f"unknown action: {action}")
    except (SleepError, OSError) as exc:
        print(f"Sleep journal could not finish: {exc}")
        return 2


if __name__ == "__main__":  # pragma: no cover - manual convenience
    _parser = argparse.ArgumentParser(prog="offgrid sleep")
    add_arguments(_parser)
    raise SystemExit(handle_cli(_parser.parse_args()))
