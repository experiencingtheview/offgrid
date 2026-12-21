"""Quiet hours for OffGrid's own non-urgent notifications and sounds.

Quiet hours hold back only OffGrid notices, info messages and reminders during
a schedule you set.  Safety warnings, critical alerts and emergency messages
always pass, even inside quiet hours.  Silence is off by default, turning it
on needs explicit consent, and turning it off revokes that consent.

Honest limits:

* This tool filters OffGrid's own notifications and sounds only.  It never
  controls phones, radios, alarms, apps or physical devices.
* It never silences, disables or removes the batteries from physical smoke or
  carbon monoxide alarms.  Those alarms are outside OffGrid's control.
* The schedule uses the local clock of this machine.  Crossing midnight is
  allowed (for example 22:00 to 06:00).
* No cloud, no account, no network.
"""

from __future__ import annotations

import argparse
import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from .field_log import FieldLogError, record as log_record
from .field_sources import source_records
from .private_state import (
    iso_stamp,
    parse_iso_stamp,
    read_private_json,
    safe_state_path,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "quiet.json"
SCHEMA_VERSION = 1

LEVELS = ("notice", "info", "reminder", "warning", "critical", "emergency")
SUPPRESSIBLE_LEVELS = ("notice", "info", "reminder")
ALWAYS_ALLOWED_LEVELS = ("warning", "critical", "emergency")
DEFAULT_START = "22:00"
DEFAULT_END = "06:00"
MAX_OVERRIDE_MINUTES = 1440
SOURCE_IDS = ("usfa-smoke-alarms", "cpsc-smoke-alarms", "cdc-co")

PHYSICAL_ALARMS_NOTE = (
    "OffGrid cannot silence or disable physical smoke or carbon monoxide "
    "alarms. Never remove batteries or disable an alarm. If an alarm sounds, "
    "get out and call local emergency services. Test alarms monthly and "
    "replace batteries yearly."
)

_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


class QuietError(ValueError):
    """A quiet-hours setting or action was not valid."""


def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).split())
    return text[:limit]


def _parse_hhmm(value: Any, label: str) -> Tuple[str, int]:
    text = str(value or "").strip()
    match = _HHMM_RE.match(text)
    if not match:
        raise QuietError(
            f"{label} must be 24-hour time in HH:MM form, for example 22:00"
        )
    hours = int(match.group(1))
    minutes = int(match.group(2))
    return text, hours * 60 + minutes


def _minutes_since_midnight(value: str) -> int:
    return int(value[:2]) * 60 + int(value[3:5])


def _in_window(minutes: int, start: str, end: str) -> bool:
    start_min = _minutes_since_midnight(start)
    end_min = _minutes_since_midnight(end)
    if start_min < end_min:
        return start_min <= minutes < end_min
    return minutes >= start_min or minutes < end_min


def physical_alarm_safety() -> Dict[str, Any]:
    """Return the complete safety block about physical smoke and CO alarms."""
    return {
        "id": "physical-alarms",
        "why": (
            "Smoke and carbon monoxide alarms save lives, and carbon monoxide "
            "is an invisible, odorless gas that can kill. Disabling a smoke "
            "alarm or removing its battery can be a deadly mistake."
        ),
        "recognize": (
            "A chirping alarm, a removed battery, a covered alarm, an alarm "
            "disabled while cooking, a missing alarm on a sleeping level, or "
            "a generator or fuel-burning device running indoors."
        ),
        "safe_procedure": [
            "Never remove smoke or carbon monoxide alarm batteries or disable an alarm.",
            "If cooking smoke sets off an alarm, open a window or door and press the hush button or wave a towel instead of removing the battery.",
            "Test alarms monthly and replace batteries at least once a year, unless the alarm has a sealed long-life battery.",
            "If an alarm sounds, get everyone out, stay out and call local emergency services.",
            "Never run a generator, grill, camp stove or unvented fuel-burning heater indoors or in an enclosed space.",
        ],
        "stop_and_get_help": (
            "If an alarm sounds, if someone has a headache, dizziness, nausea or "
            "confusion around a fuel-burning device, or if anyone is unresponsive, "
            "get to fresh air and call local emergency services."
        ),
        "sources": source_records(SOURCE_IDS),
    }


def _default_state() -> Dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "enabled": False,
        "start": DEFAULT_START,
        "end": DEFAULT_END,
        "override_until": "",
        "override_note": "",
    }


def _state_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _load_state(root: Path) -> Dict[str, Any]:
    base = Path(root).expanduser()
    raw = read_private_json(base, _state_path(base))
    state = _default_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    state["enabled"] = bool(raw.get("enabled", False))
    try:
        start, _ = _parse_hhmm(raw.get("start", DEFAULT_START), "start")
        end, _ = _parse_hhmm(raw.get("end", DEFAULT_END), "end")
        if start != end:
            state["start"] = start
            state["end"] = end
    except QuietError:
        pass
    until = _clean(raw.get("override_until"), 64)
    if until and parse_iso_stamp(until) is not None:
        state["override_until"] = until
    state["override_note"] = _clean(raw.get("override_note"), 200)
    return state


def _save_state(root: Path, state: Mapping[str, Any]) -> None:
    base = Path(root).expanduser()
    path = _state_path(base)
    if not safe_state_path(base, path):
        raise QuietError("the quiet hours path is not safe to write")
    write_private_json(
        base,
        path,
        {
            "version": SCHEMA_VERSION,
            "enabled": bool(state.get("enabled")),
            "start": state.get("start") or DEFAULT_START,
            "end": state.get("end") or DEFAULT_END,
            "override_until": state.get("override_until") or "",
            "override_note": state.get("override_note") or "",
        },
        error_cls=QuietError,
        invalid_message="the quiet hours path is not safe to write",
        failure_prefix="quiet hours could not be saved",
    )


def _log(
    root: Path,
    category: str,
    title: str,
    detail: str = "",
    *,
    at: Any = None,
    **meta: Any
) -> None:
    try:
        log_record(root, category, "quiet", title, detail, meta=meta, at=at)
    except FieldLogError:
        pass


class QuietHours:
    """Local quiet-hours schedule for OffGrid's own notifications."""

    def __init__(self, root: Any, clock: Optional[Callable[[], float]] = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    # -- time helpers -----------------------------------------------------
    def _now_seconds(self, now: Any = None) -> float:
        if now is None:
            try:
                return float(self.clock()) if callable(self.clock) else time.time()
            except (TypeError, ValueError, OSError):
                return time.time()
        if isinstance(now, datetime):
            if now.tzinfo is None:
                return now.timestamp()
            return now.timestamp()
        if isinstance(now, bool):
            raise QuietError("now must be a time")
        try:
            return float(now)
        except (TypeError, ValueError):
            raise QuietError("now must be a time") from None

    def _local_minutes(self, seconds: float) -> int:
        local = datetime.fromtimestamp(seconds).astimezone()
        return local.hour * 60 + local.minute

    def _override_active(self, state: Mapping[str, Any], now_seconds: float) -> bool:
        until = parse_iso_stamp(state.get("override_until"))
        return until is not None and until > now_seconds

    # -- settings ---------------------------------------------------------
    def enable(self, *, consent: bool = False) -> Dict[str, Any]:
        """Turn quiet hours on.  Needs explicit consent."""
        if consent is not True:
            raise QuietError(
                "Turning on quiet hours needs explicit consent. "
                "Use --consent to agree to hold non-urgent notices."
            )
        state = _load_state(self.root)
        state["enabled"] = True
        _save_state(self.root, state)
        _log(
            self.root,
            "action",
            "Quiet hours enabled",
            "Non-urgent OffGrid notices are held during the quiet schedule. "
            "Safety warnings, critical alerts and emergencies always pass.",
        )
        return self.status()

    def disable(self) -> Dict[str, Any]:
        """Turn quiet hours off and revoke the consent."""
        state = _load_state(self.root)
        state["enabled"] = False
        state["override_until"] = ""
        state["override_note"] = ""
        _save_state(self.root, state)
        _log(
            self.root,
            "action",
            "Quiet hours disabled",
            "Consent revoked. OffGrid notifications are no longer held back.",
        )
        return self.status()

    def set_schedule(self, start: Any, end: Any) -> Dict[str, Any]:
        """Save a local-clock schedule.  Start and end may cross midnight."""
        start_text, _ = _parse_hhmm(start, "start")
        end_text, _ = _parse_hhmm(end, "end")
        if start_text == end_text:
            raise QuietError("start and end must be different times")
        state = _load_state(self.root)
        state["start"] = start_text
        state["end"] = end_text
        _save_state(self.root, state)
        _log(
            self.root,
            "decision",
            "Quiet hours schedule set",
            f"Quiet hours run from {start_text} to {end_text} local time.",
            start=start_text,
            end=end_text,
        )
        return self.status()

    def set_override(
        self,
        on: bool,
        minutes: int = 60,
        note: str = "",
        *,
        now: Any = None,
    ) -> Dict[str, Any]:
        """Pause quiet hours for a short time, or clear the pause."""
        state = _load_state(self.root)
        if on:
            if isinstance(minutes, bool):
                raise QuietError("override minutes must be a whole number")
            try:
                count = int(minutes)
            except (TypeError, ValueError):
                raise QuietError("override minutes must be a whole number") from None
            if count < 1 or count > MAX_OVERRIDE_MINUTES:
                raise QuietError(
                    f"override minutes must be between 1 and {MAX_OVERRIDE_MINUTES}"
                )
            now_seconds = self._now_seconds(now)
            until = iso_stamp(now_seconds + count * 60)
            state["override_until"] = until
            state["override_note"] = _clean(note, 200)
            _save_state(self.root, state)
            _log(
                self.root,
                "decision",
                "Quiet hours override on",
                f"Notifications are allowed for {count} minutes."
                + (f" Note: {state['override_note']}" if state["override_note"] else ""),
                minutes=count,
            )
        else:
            state["override_until"] = ""
            state["override_note"] = ""
            _save_state(self.root, state)
            _log(
                self.root,
                "decision",
                "Quiet hours override off",
                "Quiet hours apply again when the schedule is active.",
            )
        return self.status(now=now)

    def clear_override(self, *, now: Any = None) -> Dict[str, Any]:
        return self.set_override(False, now=now)

    # -- read and check ---------------------------------------------------
    def status(self, now: Any = None) -> Dict[str, Any]:
        now_seconds = self._now_seconds(now)
        state = _load_state(self.root)
        minutes = self._local_minutes(now_seconds)
        in_window = _in_window(minutes, state["start"], state["end"])
        override = self._override_active(state, now_seconds)
        active = bool(state["enabled"] and in_window and not override)
        return {
            "enabled": bool(state["enabled"]),
            "start": state["start"],
            "end": state["end"],
            "override": override,
            "override_until": state["override_until"] if override else "",
            "override_note": state["override_note"] if override else "",
            "during_quiet_hours": in_window,
            "active": active,
            "note": (
                "Quiet hours hold back only OffGrid notices, info messages and "
                "reminders. Warnings, critical alerts and emergencies always "
                "pass. Physical smoke and CO alarms are never touched."
            ),
            "physical_alarms_note": PHYSICAL_ALARMS_NOTE,
            "safety": physical_alarm_safety(),
            "sources": source_records(SOURCE_IDS),
        }

    def check(
        self,
        level: Any,
        *,
        title: str = "",
        source: str = "",
        now: Any = None,
    ) -> Dict[str, Any]:
        """Decide whether one OffGrid notification may show or sound now."""
        key = str(level or "").strip().lower()
        if key not in LEVELS:
            raise QuietError(
                "level must be one of: " + ", ".join(LEVELS)
            )
        now_seconds = self._now_seconds(now)
        state = _load_state(self.root)
        minutes = self._local_minutes(now_seconds)
        in_window = _in_window(minutes, state["start"], state["end"])
        override = self._override_active(state, now_seconds)
        enabled = bool(state["enabled"])
        clean_title = _clean(title, 160)
        clean_source = _clean(source, 80)

        suppressed = False
        if key in ALWAYS_ALLOWED_LEVELS:
            allowed = True
            reason = "Safety warnings and emergency alerts always pass, even in quiet hours."
        elif not enabled:
            allowed = True
            reason = "Quiet hours are off."
        elif not in_window:
            allowed = True
            reason = f"Outside quiet hours ({state['start']} to {state['end']} local time)."
        elif override:
            allowed = True
            reason = "A manual override is on."
        else:
            allowed = False
            suppressed = True
            reason = (
                f"Quiet hours are on ({state['start']} to {state['end']} local time): "
                "this non-urgent notice is held back."
            )

        if suppressed:
            _log(
                self.root,
                "decision",
                "Notification held during quiet hours",
                f"{key}" + (f": {clean_title}" if clean_title else ""),
                at=iso_stamp(now_seconds),
                level=key,
                notification_title=clean_title,
                source_name=clean_source,
            )

        return {
            "allowed": allowed,
            "suppressed": suppressed,
            "level": key,
            "title": clean_title,
            "source": clean_source,
            "during_quiet_hours": in_window,
            "enabled": enabled,
            "override": override,
            "reason": reason,
            "note": (
                "This decision covers OffGrid's own notifications only. "
                "Physical alarms are never controlled or silenced."
            ),
            "physical_alarms_note": PHYSICAL_ALARMS_NOTE,
            "safety": physical_alarm_safety(),
            "sources": source_records(SOURCE_IDS),
        }

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)


# ---------------------------------------------------------------------------
# plain-language formatting and CLI
# ---------------------------------------------------------------------------
def format_status(status: Mapping[str, Any]) -> str:
    lines = [
        "Quiet hours are " + ("on." if status.get("enabled") else "off by default."),
        f"Schedule: {status.get('start')} to {status.get('end')} local time.",
        f"Right now: {'inside' if status.get('during_quiet_hours') else 'outside'} the quiet schedule"
        + (", manual override on." if status.get("override") else "."),
    ]
    if status.get("override") and status.get("override_until"):
        lines.append(
            "Override until " + str(status.get("override_until"))
            + (f" ({status.get('override_note')})." if status.get("override_note") else ".")
        )
    lines.append(
        "Only OffGrid notices, info messages and reminders are held. "
        "Warnings, critical alerts and emergencies always pass."
    )
    lines.append(PHYSICAL_ALARMS_NOTE)
    return "\n".join(lines)


def format_check(result: Mapping[str, Any]) -> str:
    if result.get("allowed"):
        verdict = f"ALLOWED ({result.get('level')})."
    else:
        verdict = f"HELD BACK ({result.get('level')})."
    lines = [verdict, str(result.get("reason") or "")]
    if result.get("title"):
        lines.insert(1, f"Notification: {result.get('title')}")
    lines.append(PHYSICAL_ALARMS_NOTE)
    return "\n".join(line for line in lines if line)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "enable",
            "disable",
            "schedule",
            "override",
            "clear-override",
            "status",
            "check",
            "sources",
        ],
        help="enable, disable, schedule, override, clear-override, status, check or sources",
    )
    parser.add_argument("--start", default="", help="schedule start in 24-hour HH:MM form")
    parser.add_argument("--end", default="", help="schedule end in 24-hour HH:MM form")
    parser.add_argument(
        "--minutes",
        type=int,
        default=60,
        help="override duration in minutes (1 to 1440, default 60)",
    )
    parser.add_argument("--note", default="", help="short note for an override or schedule")
    parser.add_argument(
        "--override",
        choices=["on", "off"],
        default=None,
        help="override on or off (action override)",
    )
    parser.add_argument(
        "--level",
        choices=list(LEVELS),
        default="notice",
        help="check: notification level (default notice)",
    )
    parser.add_argument("--title", default="", help="check: short notification title")
    parser.add_argument(
        "--consent",
        action="store_true",
        help="enable: agree to hold non-urgent OffGrid notices during quiet hours",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "--workspace", default=".", help="workspace folder (default: current folder)"
    )


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    action = getattr(args, "action", "status") or "status"
    as_json = bool(getattr(args, "json", False))
    quiet = QuietHours(workspace)
    try:
        if action == "enable":
            status = quiet.enable(consent=bool(getattr(args, "consent", False)))
            if as_json:
                _print_json(status)
            else:
                print(format_status(status))
                print("Quiet hours are on.")
            return 0
        if action == "disable":
            status = quiet.disable()
            if as_json:
                _print_json(status)
            else:
                print(format_status(status))
                print("Consent revoked. Quiet hours are off.")
            return 0
        if action == "schedule":
            start = str(getattr(args, "start", "") or "").strip()
            end = str(getattr(args, "end", "") or "").strip()
            if not start or not end:
                print("Use: offgrid quiet schedule --start HH:MM --end HH:MM")
                return 2
            status = quiet.set_schedule(start, end)
            if as_json:
                _print_json(status)
            else:
                print(format_status(status))
            return 0
        if action == "override":
            value = getattr(args, "override", None)
            if value not in ("on", "off"):
                print("Use: offgrid quiet override --override on|off [--minutes N] [--note TEXT]")
                return 2
            status = quiet.set_override(
                value == "on",
                minutes=getattr(args, "minutes", 60),
                note=str(getattr(args, "note", "") or ""),
            )
            if as_json:
                _print_json(status)
            else:
                print(format_status(status))
            return 0
        if action == "clear-override":
            status = quiet.clear_override()
            if as_json:
                _print_json(status)
            else:
                print(format_status(status))
            return 0
        if action == "check":
            result = quiet.check(
                getattr(args, "level", "notice"),
                title=str(getattr(args, "title", "") or ""),
                source="cli",
            )
            if as_json:
                _print_json(result)
            else:
                print(format_check(result))
            return 0
        if action == "sources":
            payload = {
                "physical_alarms_note": PHYSICAL_ALARMS_NOTE,
                "safety": physical_alarm_safety(),
                "sources": quiet.sources(),
            }
            if as_json:
                _print_json(payload)
            else:
                print(PHYSICAL_ALARMS_NOTE)
                for item in payload["sources"]:
                    print(
                        f"- {item['publisher']}, {item['title']} ({item['url']})"
                    )
            return 0
        status = quiet.status()
        if as_json:
            _print_json(status)
        else:
            print(format_status(status))
        return 0
    except QuietError as exc:
        print(f"Quiet hours could not finish: {exc}")
        return 1
    except OSError as exc:
        print(f"Quiet hours could not finish: {exc}")
        return 2

