"""Local review dates for the offline field guidance.

The guidance text itself is curated in :mod:`offgrid.field_mode`.  This module
lets the local user record when they last checked that guidance, after an
explicit confirmation, in a small owner-only state file.  A local review date
cannot be newer than the current UTC date and cannot be older than the
built-in review date.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from .private_state import iso_stamp, read_private_json, write_private_json

FIELD_REVIEWED_AT = "2026-12-01"
FIELD_REVIEW_MAX_AGE_DAYS = 180
FIELD_REVIEWS_FILENAME = "field-reviews.json"


class FieldReviewError(ValueError):
    """A field guidance review date or confirmation was not valid."""


def _seconds(clock: Any = None) -> float:
    try:
        value = float(clock()) if callable(clock) else time.time()
        if value == value:
            return value
    except Exception:  # noqa: BLE001 - an odd clock must not break field mode
        pass
    return time.time()


def _review_path(root: Any) -> Path:
    return Path(root).expanduser() / ".offgrid" / "command-center" / FIELD_REVIEWS_FILENAME


def _parse_review_date(value: Any) -> str:
    if not isinstance(value, str):
        raise FieldReviewError("review date must use YYYY-MM-DD")
    text = value.strip()
    if len(text) != 10:
        raise FieldReviewError("review date must use YYYY-MM-DD")
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise FieldReviewError("review date must be a real calendar date") from None
    if parsed.isoformat() != text:
        raise FieldReviewError("review date must use YYYY-MM-DD")
    if text < FIELD_REVIEWED_AT:
        raise FieldReviewError(
            f"review date cannot be before {FIELD_REVIEWED_AT}"
        )
    return text


def saved_field_review(root: Any) -> str:
    """Return the saved local review date, or an empty string if none is valid."""
    if root is None:
        return ""
    path = _review_path(root)
    raw = read_private_json(Path(root).expanduser(), path)
    if not isinstance(raw, dict):
        return ""
    stored = raw.get("reviewed_at")
    try:
        return _parse_review_date(stored)
    except FieldReviewError:
        return ""


def effective_field_reviewed_at(root: Any = None) -> str:
    """Return the newer of the built-in review date and any saved local date."""
    stored = saved_field_review(root)
    return stored if stored and stored > FIELD_REVIEWED_AT else FIELD_REVIEWED_AT


def mark_field_reviewed(
    root: Any,
    *,
    reviewed_at: Any = None,
    confirm: Any = False,
    clock: Any = None,
) -> Dict[str, Any]:
    """Save a confirmed local review date for the field guidance."""
    if confirm is not True:
        raise FieldReviewError("confirm the review date before saving")
    if root is None:
        raise FieldReviewError("the workspace path is not available")
    now = _seconds(clock)
    today = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
    raw_date = "" if reviewed_at is None else reviewed_at
    if raw_date == "":
        date_text = today
    else:
        date_text = _parse_review_date(raw_date)
    if date_text < FIELD_REVIEWED_AT:
        raise FieldReviewError(
            f"review date cannot be before {FIELD_REVIEWED_AT}"
        )
    if date_text > today:
        raise FieldReviewError("review date cannot be in the future")
    updated_at = iso_stamp(now)
    payload = {
        "version": 1,
        "reviewed_at": date_text,
        "updated_at": updated_at,
    }
    base = Path(root).expanduser()
    write_private_json(
        base,
        _review_path(base),
        payload,
        error_cls=FieldReviewError,
        invalid_message="the field review file must be a regular local file",
        failure_prefix="the field review date could not be saved",
    )
    return {
        "ok": True,
        "reviewed_at": date_text,
        "static_reviewed_at": FIELD_REVIEWED_AT,
        "updated_at": updated_at,
        "message": "Field guidance marked reviewed on " + date_text + ".",
    }


__all__ = [
    "FIELD_REVIEWED_AT",
    "FIELD_REVIEW_MAX_AGE_DAYS",
    "FIELD_REVIEWS_FILENAME",
    "FieldReviewError",
    "effective_field_reviewed_at",
    "mark_field_reviewed",
    "saved_field_review",
]
