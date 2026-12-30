"""Shared helpers for the Round 8 household and community field tools.

The helpers keep strict state loading, explicit revocable consent and a small
privacy screen consistent across the ten modules.  They use no network,
account, telemetry or cloud service.  A corrupt state file or malformed inner
record raises a plain error and stays unchanged.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Mapping, Type

from .field_r13common import (
    STATE_DIRECTORY,
    clean,
    load_state,
    parse_clock_time,
    parse_day,
    reject_location_text,
    rows,
    state_file,
    today_date,
)

MAX_CONSENT_NAME = 120
_EMAIL_RE = re.compile(
    r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
    re.IGNORECASE,
)
_URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_PHONE_RE = re.compile(
    # Require phone formatting: a country-code plus, a bracketed area code,
    # US-style 3-3-4 groups with separators, or 2-2-4-4 international groups.
    # A bare run of 10 digits is not a phone number; it can be a quantity,
    # lot code or other plain number.  A shaped group like 100 200 3000 is
    # still refused, because it matches the US phone shape.
    r"(?<!\d)(?:"
    r"\(\d{3}\)[\s.-]?\d{3}[\s.-]?\d{4}"
    r"|(?:\+?1[\s.-])?\d{3}[\s.-]\d{3}[\s.-]\d{4}"
    r"|(?:00)?\d{2}[\s.-]\d{2}[\s.-]\d{4}[\s.-]\d{4}"
    r"|\+\d(?:[\s().-]*\d){6,14}"
    r")(?!\d)"
)
_MALFORMED_CONSENT = (
    "the saved state file has a malformed consent record. OffGrid left it "
    "unchanged. Inspect or move it before trying again."
)


def default_consent() -> Dict[str, Any]:
    """Return a fresh inactive consent record."""
    return {"active": False, "by": "", "at": "", "revoked_at": ""}


def consent_active(consent: Mapping[str, Any]) -> bool:
    """Return True only when consent is explicitly active."""
    return consent.get("active") is True


def load_consent(state: Mapping[str, Any], error_cls: Type[Exception]) -> Dict[str, Any]:
    """Return a valid consent record, or raise without changing the file."""
    value = state.get("consent")
    if not isinstance(value, Mapping):
        raise error_cls(_MALFORMED_CONSENT)
    try:
        by = clean(value.get("by"), MAX_CONSENT_NAME)
        at = clean(value.get("at"), 40)
        revoked_at = clean(value.get("revoked_at"), 40)
    except ValueError:
        raise error_cls(_MALFORMED_CONSENT) from None
    return {
        "active": value.get("active") is True,
        "by": by,
        "at": at,
        "revoked_at": revoked_at,
    }


def consent_record(by: Any, now: str) -> Dict[str, Any]:
    """Return a new active consent record for the named person."""
    return {"active": True, "by": by, "at": now, "revoked_at": ""}


def require_consent(
    consent: Mapping[str, Any],
    refused_cls: Type[Exception],
    message: str,
) -> None:
    """Raise the caller's refusal when consent is not active."""
    if not consent_active(consent):
        raise refused_cls(message)


def ensure_consent(
    state: Dict[str, Any],
    *,
    consent: bool,
    consent_by: Any,
    refused_cls: Type[Exception],
    error_cls: Type[Exception],
    now: str,
    message: str,
) -> None:
    """Keep active consent, or grant it from explicit first-use flags."""
    if consent_active(state.get("consent") or {}):
        return
    if consent is not True:
        raise refused_cls(message)
    by = clean(consent_by, MAX_CONSENT_NAME)
    if not by:
        raise error_cls("consent-by is required: name the person who gave consent")
    state["consent"] = consent_record(by, now)


def renew_consent(
    state: Dict[str, Any],
    *,
    consent: bool,
    consent_by: Any,
    refused_cls: Type[Exception],
    error_cls: Type[Exception],
    now: str,
) -> None:
    """Renew revoked consent from explicit flags, or raise a plain refusal."""
    if consent_active(state.get("consent") or {}):
        raise refused_cls("consent is already active")
    if consent is not True:
        raise refused_cls("Renewing consent needs --consent and --consent-by.")
    by = clean(consent_by, MAX_CONSENT_NAME)
    if not by:
        raise error_cls("consent-by is required: name the person who gave consent")
    state["consent"] = consent_record(by, now)


def reject_contact_text(
    value: Any,
    label: str,
    error_cls: Type[Exception],
    *,
    limit: int = 400,
) -> str:
    """Refuse addresses, coordinates, email, phone numbers and web links."""
    text = reject_location_text(value, label, error_cls, limit=limit)
    if text and (_EMAIL_RE.search(text) or _URL_RE.search(text) or _PHONE_RE.search(text)):
        raise error_cls(
            f"{label} must not contain an email address, phone number or web link. "
            "Keep contact details off this local record."
        )
    return text


__all__ = [
    "MAX_CONSENT_NAME",
    "STATE_DIRECTORY",
    "clean",
    "consent_active",
    "consent_record",
    "default_consent",
    "ensure_consent",
    "load_consent",
    "load_state",
    "parse_clock_time",
    "parse_day",
    "reject_contact_text",
    "reject_location_text",
    "renew_consent",
    "require_consent",
    "rows",
    "state_file",
    "today_date",
]
