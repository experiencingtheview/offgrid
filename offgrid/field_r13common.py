"""Shared small helpers for the Round 13 field tools.

These helpers keep strict local state loading, date and time parsing, and a
small privacy screen consistent across the ten Round 13 modules.  They use no
network, account, telemetry or cloud service.

A corrupt, non-object, wrong-version or unsafe state file raises a plain error
and is left exactly as it is.  Callers must not overwrite it.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Type

from .private_state import iso_stamp, read_private_json, safe_state_path

STATE_DIRECTORY = ".offgrid/field"


def clean(value: Any, limit: int) -> str:
    """Collapse whitespace and refuse over-limit text instead of truncating it."""
    if value is None:
        return ""
    text = " ".join(str(value).split())
    if limit >= 0 and len(text) > limit:
        raise ValueError(
            f"text is too long; the limit is {limit} characters and nothing was changed"
        )
    return text

_NUMBER_WORDS = (
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|"
    r"thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million)"
)
_CURRENCY_WORDS = (
    r"(?:dollars?|bucks|euros?|yen|rupees?|usd|eur|gbp|cad|aud|jpy|inr|"
    r"pounds?\s+sterling)"
)
_MONEY_RE = re.compile(
    r"(?:[$€£¥₹]\s*\d|\d\s*[$€£¥₹]|"
    r"\b\d+(?:[.,]\d+)?\s*(?:in\s+)?cash\b|\bcash\s*\d|"
    r"\b\d+(?:[.,]\d+)?\s*(?:dollars?|usd|bucks|euros?|yen|rupees?|eur|gbp|cad|aud|jpy|inr)\b|"
    r"\b(?:usd|eur|gbp|cad|aud|jpy|inr)\s*\d|"
    r"\b" + _NUMBER_WORDS + r"(?:[\s-]+" + _NUMBER_WORDS + r"){0,5}\s+"
    + _CURRENCY_WORDS + r"\b|"
    r"\b" + _NUMBER_WORDS + r"(?:[\s-]+" + _NUMBER_WORDS + r"){0,5}\s+(?:in\s+)?cash\b)",
    re.IGNORECASE,
)
_COORD_RE = re.compile(r"-?\d{1,3}\.\d+\s*,\s*-?\d{1,3}\.\d+")
_STREET_RE = re.compile(
    r"\b\d{1,5}\s+[A-Za-z0-9 .'-]{2,40}\s+"
    r"(?:street|st|avenue|ave|road|rd|lane|ln|drive|dr|court|ct|boulevard|blvd|"
    r"way|place|pl|circle|cir|trail|trl|highway|hwy)\b",
    re.IGNORECASE,
)
_ZIP_RE = re.compile(
    r"\b\d{5}(?:-\d{4})?\b(?!\s*(?:gallons?|liters?|litres?|lb|lbs|pounds?|kg|"
    r"grams?|g|feet|ft|miles?|mi|km|meters?|metres?|m|watts?|w|hours?|hrs?|days?|"
    r"weeks?|months?|years?|people|persons?|servings?|cans?|jars?|bottles?|"
    r"bags?|boxes?|items?|units?|boards?|pieces?|plants?|seeds?|animals?|"
    r"birds?|chickens?|goats?)\b)",
    re.IGNORECASE,
)
_LOCATION_WORD_RE = re.compile(
    r"\b(?:gps|latitude|longitude|coordinates?|map pin|hiding place|hiding spot|"
    r"stash location|stash spot|home address|street address|under the mattress|"
    r"in the mattress|under the bed|under the floor|in the closet|closet floor|"
    r"closet shelf|floorboard|buried cash|buried in the yard|under the stairs|"
    r"wall safe|floor safe)\b",
    re.IGNORECASE,
)


def state_file(root: Any, filename: str) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / filename


def load_state(
    root: Any,
    filename: str,
    *,
    version: int,
    error_cls: Type[Exception],
    make_default: Callable[[], Dict[str, Any]],
) -> Dict[str, Any]:
    """Load local state strictly, or raise without changing the file.

    Missing state returns a fresh default.  A corrupt, linked, non-regular,
    unreadable or wrong-version file raises *error_cls* and stays untouched.
    """
    root_path = Path(root).expanduser()
    path = state_file(root_path, filename)
    if not safe_state_path(root_path, path):
        raise error_cls(
            f"the local state path for {filename} is not safe to use. It was left unchanged."
        )
    if not path.exists():
        return make_default()
    if not path.is_file():
        raise error_cls(
            f"the saved state path for {filename} is not a regular file. It was left unchanged."
        )
    raw = read_private_json(root_path, path)
    if raw is None:
        raise error_cls(
            f"the saved state file {filename} could not be read. OffGrid left it "
            "unchanged. Inspect or move it before trying again."
        )
    if not isinstance(raw, dict):
        raise error_cls(
            f"the saved state file {filename} is not a valid state object. OffGrid "
            "left it unchanged. Inspect or move it before trying again."
        )
    if raw.get("version") != version:
        raise error_cls(
            f"the saved state file {filename} has an unsupported version. OffGrid "
            "left it unchanged. Inspect or move it before trying again."
        )
    return raw


def rows(state: Dict[str, Any], key: str) -> list:
    """Return state rows, or raise so a malformed list is left unchanged."""
    if key not in state or not isinstance(state.get(key), list):
        raise ValueError(
            f"the saved state file has a malformed {key} list. OffGrid left it "
            "unchanged. Inspect or move it before trying again."
        )
    value = state.get(key)
    if any(not isinstance(row, dict) for row in value):
        raise ValueError(
            f"the saved state file has a malformed {key} list. OffGrid left it "
            "unchanged. Inspect or move it before trying again."
        )
    return [dict(row) for row in value]


def today_date(clock: Any = None) -> date:
    try:
        seconds = float(clock()) if callable(clock) else datetime.now(timezone.utc).timestamp()
        return datetime.fromtimestamp(seconds, timezone.utc).date()
    except Exception:  # noqa: BLE001 - keep tools usable with an odd clock
        return datetime.now(timezone.utc).date()


def parse_day(
    value: Any,
    label: str,
    error_cls: Type[Exception],
    *,
    default: Optional[date] = None,
) -> date:
    text = "" if value is None else " ".join(str(value).split())
    if not text and default is not None:
        return default
    if not text:
        raise error_cls(f"{label} must use YYYY-MM-DD")
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        raise error_cls(f"{label} must use YYYY-MM-DD") from None
    if parsed.isoformat() != text:
        raise error_cls(f"{label} must use YYYY-MM-DD")
    return parsed


def parse_stamp(
    value: Any,
    label: str,
    error_cls: Type[Exception],
    *,
    default_seconds: Optional[float] = None,
) -> tuple:
    """Parse an ISO UTC timestamp and return (seconds, canonical Z stamp)."""
    text = "" if value is None else " ".join(str(value).split())
    if not text:
        if default_seconds is None:
            raise error_cls(f"{label} must use an ISO UTC time such as 2026-12-28T14:30:00Z")
        seconds = float(default_seconds)
        return seconds, iso_stamp(seconds)
    normalized = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        raise error_cls(f"{label} must use an ISO UTC time such as 2026-12-28T14:30:00Z") from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    seconds = parsed.timestamp()
    return seconds, iso_stamp(seconds)


def parse_clock_time(value: Any, label: str, error_cls: Type[Exception]) -> str:
    """Parse a 24-hour HH:MM clock time."""
    text = "" if value is None else " ".join(str(value).split())
    match = re.fullmatch(r"(\d{2}):(\d{2})", text)
    if not match:
        raise error_cls(f"{label} must use 24-hour HH:MM")
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 23 or minute > 59:
        raise error_cls(f"{label} must use 24-hour HH:MM")
    return f"{hour:02d}:{minute:02d}"


def minutes_since_midnight(value: Any, label: str, error_cls: Type[Exception]) -> int:
    text = parse_clock_time(value, label, error_cls)
    hour, minute = text.split(":")
    return int(hour) * 60 + int(minute)


def reject_money_text(value: Any, label: str, error_cls: Type[Exception]) -> str:
    """Reject exact cash or currency amounts; return cleaned text."""
    text = clean(value, 400)
    if text and _MONEY_RE.search(text):
        raise error_cls(
            f"{label} must not contain exact cash amounts, prices or currency values. "
            "Use a coverage band or a quantity of goods instead."
        )
    return text


def reject_location_text(
    value: Any,
    label: str,
    error_cls: Type[Exception],
    *,
    limit: int = 400,
) -> str:
    """Reject addresses, coordinates and location hints; return cleaned text."""
    text = clean(value, limit)
    if not text:
        return text
    if (
        _COORD_RE.search(text)
        or _STREET_RE.search(text)
        or _ZIP_RE.search(text)
        or _LOCATION_WORD_RE.search(text)
    ):
        raise error_cls(
            f"{label} must not contain an address, ZIP code, coordinates or a place "
            "where valuables are kept. Use a general label only."
        )
    return text


def reject_money_and_location(value: Any, label: str, error_cls: Type[Exception]) -> str:
    text = reject_money_text(value, label, error_cls)
    return reject_location_text(text, label, error_cls)


__all__ = [
    "STATE_DIRECTORY",
    "clean",
    "load_state",
    "minutes_since_midnight",
    "parse_clock_time",
    "parse_day",
    "parse_stamp",
    "reject_location_text",
    "reject_money_and_location",
    "reject_money_text",
    "rows",
    "state_file",
    "today_date",
]
