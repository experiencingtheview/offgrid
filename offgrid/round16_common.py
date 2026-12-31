"""Shared local-state helpers for round sixteen household safety tools.

All round sixteen state lives under ``.offgrid/round16`` with private
permissions. Nothing here uses the network, an account, or deletes user data.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional

from .private import ensure_private_dir, harden_file, write_private_text

ROUND16_DIR = Path(".offgrid") / "round16"


class Round16Error(ValueError):
    """A round sixteen action could not be completed, with a plain reason."""


def now_iso(moment: Optional[datetime] = None) -> str:
    value = moment or datetime.now(timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def today(moment: Any = None) -> date:
    if isinstance(moment, datetime):
        return moment.date()
    if isinstance(moment, date):
        return moment
    return datetime.now(timezone.utc).date()


def parse_date(value: Any, field: str = "date") -> date:
    text = str(value or "").strip()
    if not text:
        raise Round16Error(f"{field} is required and must look like YYYY-MM-DD")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        raise Round16Error(f"{field} must look like YYYY-MM-DD")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise Round16Error(f"{field} must look like YYYY-MM-DD") from None


def parse_datetime(value: Any, field: str = "date") -> datetime:
    text = str(value or "").strip()
    if not text:
        raise Round16Error(f"{field} is required and must look like YYYY-MM-DD or an ISO date and time")
    try:
        if len(text) == 10:
            return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise Round16Error(f"{field} must look like YYYY-MM-DD or an ISO date and time") from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def clean_text(value: Any, limit: int, field: str = "text", *, required: bool = False) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if required and not text:
        raise Round16Error(f"{field} is required")
    if len(text) > limit:
        raise Round16Error(f"{field} must be {limit} characters or fewer")
    return text


def clean_long_text(value: Any, limit: int, field: str = "text", *, required: bool = False) -> str:
    text = str(value or "").strip()
    if required and not text:
        raise Round16Error(f"{field} is required")
    if len(text) > limit:
        raise Round16Error(f"{field} must be {limit} characters or fewer")
    return text


def as_number(
    value: Any,
    field: str,
    *,
    low: Optional[float] = None,
    high: Optional[float] = None,
    allow_zero: bool = True,
) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise Round16Error(f"{field} must be a number") from None
    if number != number or number in (float("inf"), float("-inf")):
        raise Round16Error(f"{field} must be a finite number")
    if low is None and number < 0:
        raise Round16Error(f"{field} cannot be negative")
    if not allow_zero and number == 0:
        raise Round16Error(f"{field} must be greater than zero")
    if low is not None and number < low:
        raise Round16Error(f"{field} must be at least {low}")
    if high is not None and number > high:
        raise Round16Error(f"{field} must be at most {high}")
    return number


def whole_number(value: Any, field: str, *, low: int = 0, high: int = 1000) -> int:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        raise Round16Error(f"{field} must be a whole number") from None
    if number < low or number > high:
        raise Round16Error(f"{field} must be between {low} and {high}")
    return number


def state_path(workspace: Any, filename: str) -> Path:
    return Path(workspace).expanduser() / ROUND16_DIR / filename


def load_state(workspace: Any, filename: str, default: Callable[[], Dict[str, Any]]) -> Dict[str, Any]:
    path = state_path(workspace, filename)
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return default()
    except OSError as exc:
        raise Round16Error(f"could not read local state file {filename}: {exc}. The file was left unchanged.") from None
    try:
        data = json.loads(raw)
    except ValueError:
        raise Round16Error(
            f"local state file {filename} is not valid JSON. The file was left unchanged; restore it or move it aside before saving new data."
        ) from None
    if not isinstance(data, dict):
        raise Round16Error(f"local state file {filename} is not a JSON object. The file was left unchanged.")
    return data


def save_state(workspace: Any, filename: str, data: Mapping[str, Any]) -> Path:
    path = state_path(workspace, filename)
    try:
        ensure_private_dir(path.parent)
        write_private_text(path, json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
        harden_file(path)
    except OSError as exc:
        raise Round16Error(f"could not save local state: {exc}") from None
    return path
