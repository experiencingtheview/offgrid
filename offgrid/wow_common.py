"""Shared local-state helpers for the Wow Tier 2 part 1 tools.

All state lives under ``.offgrid/wow`` with private permissions. Nothing here
calls the network, uses an account, stores API keys, sends telemetry, controls
hardware, or deletes user data.
"""

from __future__ import annotations

import json
import re
import urllib.parse
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional

from .private import ensure_private_dir, harden_file, write_private_text

WOW_DIR = Path(".offgrid") / "wow"


class WowError(ValueError):
    """A Wow Tier 2 action could not be completed, with a plain reason."""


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
        raise WowError(f"{field} is required and must look like YYYY-MM-DD")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        raise WowError(f"{field} must look like YYYY-MM-DD")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise WowError(f"{field} must look like YYYY-MM-DD") from None


def parse_datetime(value: Any, field: str = "date") -> datetime:
    text = str(value or "").strip()
    if not text:
        raise WowError(f"{field} is required and must look like YYYY-MM-DD or an ISO date and time")
    try:
        if len(text) == 10:
            parsed = datetime.fromisoformat(text).replace(tzinfo=timezone.utc)
        else:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise WowError(f"{field} must look like YYYY-MM-DD or an ISO date and time") from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def clean_text(value: Any, limit: int, field: str = "text", *, required: bool = False) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if required and not text:
        raise WowError(f"{field} is required")
    if len(text) > limit:
        raise WowError(f"{field} must be {limit} characters or fewer")
    return text


def clean_long_text(value: Any, limit: int, field: str = "text", *, required: bool = False) -> str:
    text = str(value or "").strip()
    if required and not text:
        raise WowError(f"{field} is required")
    if len(text) > limit:
        raise WowError(f"{field} must be {limit} characters or fewer")
    return text


def validate_https_url(source_url: Any, field: str = "source URL") -> str:
    url = str(source_url or "").strip()
    if not url:
        raise WowError(f"{field} is required and must start with https://")
    if " " in url or any(ord(ch) < 32 for ch in url):
        raise WowError(f"{field} cannot contain spaces or control characters")
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise WowError(f"{field} must be an https link with a host name")
    if parsed.username or parsed.password:
        raise WowError(f"{field} must not contain a username or password")
    return url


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
        raise WowError(f"{field} must be a number") from None
    if number != number or number in (float("inf"), float("-inf")):
        raise WowError(f"{field} must be a finite number")
    if low is None and number < 0:
        raise WowError(f"{field} cannot be negative")
    if not allow_zero and number == 0:
        raise WowError(f"{field} must be greater than zero")
    if low is not None and number < low:
        raise WowError(f"{field} must be at least {low}")
    if high is not None and number > high:
        raise WowError(f"{field} must be at most {high}")
    return number


def slug(value: Any, field: str = "id", limit: int = 48) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", str(value or "").strip().lower()).strip("-")
    if not text:
        raise WowError(f"{field} must contain letters or numbers")
    if len(text) > limit:
        raise WowError(f"{field} must be {limit} characters or fewer")
    return text


def state_path(workspace: Any, filename: str) -> Path:
    return Path(workspace).expanduser() / WOW_DIR / filename


def load_state(workspace: Any, filename: str, default: Callable[[], Dict[str, Any]]) -> Dict[str, Any]:
    path = state_path(workspace, filename)
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return default()
    except UnicodeDecodeError:
        raise WowError(f"local state {filename} is not valid UTF-8. The file was left unchanged.") from None
    except OSError as exc:
        raise WowError(f"could not read local state {filename}: {exc.strerror or exc}. The file was left unchanged.") from None
    try:
        data = json.loads(raw)
    except ValueError:
        raise WowError(f"local state {filename} is not valid JSON. The file was left unchanged.") from None
    if not isinstance(data, dict):
        raise WowError(f"local state {filename} must be a JSON object. The file was left unchanged.")
    return data


def save_state(workspace: Any, filename: str, data: Mapping[str, Any]) -> Path:
    path = state_path(workspace, filename)
    try:
        ensure_private_dir(path.parent)
        write_private_text(path, json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
        harden_file(path)
    except OSError as exc:
        raise WowError(f"could not save local state: {exc}") from None
    return path
