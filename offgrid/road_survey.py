"""Local-only road clearance check for a vehicle, motorhome or convoy.

This module does not fly a drone, capture camera video, read a sensor or drive a
vehicle. It evaluates clearance readings supplied by a person or a local sensor
file and reports worst-case margins with the uncertainty shown plainly. The
driver makes the final decision; a clearance estimate is advice, not a guarantee.

Input JSON schema
-----------------

``load_readings(path)`` reads a local UTF-8 JSON object with this shape::

    {
      "readings": {
        "left":  {"clearance_m": 0.90, "uncertainty_m": 0.05},
        "right": {"clearance_m": 0.45, "uncertainty_m": 0.10},
        "top":   {"clearance_m": 1.20, "uncertainty_m": 0.10}
      },
      "safety_margin_m": 0.15,
      "captured": 1800000000.0,
      "max_age_seconds": 300,
      "vehicle": {"width_m": 2.40, "height_m": 3.10},
      "note": "optional short label"
    }

All numbers are metres. ``left``, ``right`` and ``top`` are the measured
clearances from the vehicle to the obstacle on each side. Every reading needs
both ``clearance_m`` (finite, 0 to 100) and ``uncertainty_m`` (finite, 0 to 20).
``safety_margin_m`` is optional (default 0.15, range 0 to 10).
``captured`` and ``max_age_seconds`` are optional: when ``captured`` is present
it is compared with the evaluation clock, and a reading older than
``max_age_seconds`` (default 300, up to 86400) becomes ``unknown``. When
``captured`` is omitted the reading is treated as current. ``vehicle`` metadata
is optional and never changes the verdict. Unknown fields are ignored.

For each direction::

    worst_case_m = clearance_m - uncertainty_m
    margin_m     = worst_case_m - safety_margin_m

Direction status and overall verdict:

- ``clear``: every direction has a non-negative margin.
- ``caution``: every direction has positive worst-case clearance, but at least
  one margin is negative (it would pass with less than the chosen safety
  margin).
- ``blocked``: at least one direction has zero or negative worst-case clearance.
- ``unknown``: a required reading is missing, invalid, or stale, or the input is
  not a JSON object. A known blocked direction is still listed under
  ``blocked_directions``.

Local storage
-------------

``save_survey(result, directory, now=None)`` writes one JSON report under the
given local directory (for example ``.offgrid/road_survey``) with private
directory permissions ``0700`` and file permissions ``0600``, using a temporary
file and atomic replace. It refuses symlinked directories and symlinked target
files. ``list_surveys`` and ``load_survey`` are read-only and never create the
directory. There is no network or sharing code in this module: every report
has ``local_only=True`` and ``shared=False`` and raw readings stay on this
system.
"""

from __future__ import annotations

import json
import math
import os
import re
import stat
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .private import ensure_private_dir, harden_file

VERSION = 1
DIRECTIONS = ("left", "right", "top")
VERDICTS = ("clear", "caution", "blocked", "unknown")

DEFAULT_SAFETY_MARGIN_M = 0.15
DEFAULT_MAX_AGE_SECONDS = 300.0
MAX_CLEARANCE_M = 100.0
MAX_UNCERTAINTY_M = 20.0
MAX_SAFETY_MARGIN_M = 10.0
MAX_VEHICLE_DIMENSION_M = 20.0
MAX_AGE_SECONDS_LIMIT = 86400.0
MAX_FUTURE_SKEW_SECONDS = 60.0
MAX_INPUT_BYTES = 64 * 1024
MAX_REPORT_BYTES = 256 * 1024
MAX_NOTE_CHARS = 200
MAX_LIST_LIMIT = 100
SURVEY_PREFIX = "survey-"
SURVEY_SUFFIX = ".json"

HONEST_NOTES = (
    "Estimate only: this is advice, not a guarantee. The driver makes the final decision.",
    "Worst-case clearance is measured clearance minus uncertainty; margin subtracts the safety margin.",
    "Manual or local sensor readings only: this module does not capture drone or camera video or drive a vehicle.",
    "Survey data stays on this system. Nothing here sends or shares it over a network.",
)

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]+")


class SurveyError(Exception):
    """A local road survey file or operation was refused or failed."""


def _safe_text(value: Any, limit: int) -> str:
    """One readable line with surrogates replaced and control characters removed."""
    try:
        text = "" if value is None else str(value)
        try:
            text.encode("utf-8")
        except UnicodeEncodeError:
            text = text.encode("utf-8", "replace").decode("utf-8")
    except Exception:  # noqa: BLE001 - untrusted input must never crash rendering
        return ""
    text = _CONTROL_RE.sub(" ", text)
    text = " ".join(text.split())
    return text[:limit]


def _clock(now: Any) -> float:
    if now is None or isinstance(now, bool):
        return time.time()
    try:
        value = float(now)
    except (OverflowError, TypeError, ValueError):
        return time.time()
    if not math.isfinite(value) or value <= 0:
        return time.time()
    return value


def _number(value: Any, low: float, high: float) -> Tuple[Optional[float], str]:
    """Parse a finite JSON number in range; booleans are not numbers here."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None, "must be a number"
    try:
        number = float(value)
    except (OverflowError, TypeError, ValueError):
        return None, "must be a finite number"
    if not math.isfinite(number):
        return None, "must be a finite number"
    if number < low or number > high:
        return None, f"must be between {low:g} and {high:g}"
    return number, ""


def _parse_reading(
    raw: Any,
) -> Tuple[Optional[float], Optional[float], str]:
    if raw is None:
        return None, None, "missing reading"
    if not isinstance(raw, dict):
        return None, None, "reading must be an object with clearance_m and uncertainty_m"
    if "clearance_m" not in raw:
        return None, None, "missing clearance_m"
    clearance, error = _number(raw.get("clearance_m"), 0.0, MAX_CLEARANCE_M)
    if error:
        return None, None, "clearance_m " + error
    if "uncertainty_m" not in raw:
        return None, None, "missing uncertainty_m"
    uncertainty, error = _number(raw.get("uncertainty_m"), 0.0, MAX_UNCERTAINTY_M)
    if error:
        return None, None, "uncertainty_m " + error
    return clearance, uncertainty, ""


def _parse_vehicle(data: Dict[str, Any]) -> Tuple[Dict[str, Optional[float]], List[str]]:
    vehicle = {"width_m": None, "height_m": None}
    errors: List[str] = []
    raw = data.get("vehicle")
    if raw is None:
        return vehicle, errors
    if not isinstance(raw, dict):
        errors.append("vehicle metadata ignored: must be an object")
        return vehicle, errors
    for key in ("width_m", "height_m"):
        if key not in raw or raw.get(key) is None:
            continue
        value, error = _number(raw.get(key), 0.001, MAX_VEHICLE_DIMENSION_M)
        if error:
            errors.append(f"vehicle.{key} ignored ({error})")
        else:
            vehicle[key] = value
    return vehicle, errors


def evaluate_survey(readings: Any, now: Optional[float] = None) -> Dict[str, Any]:
    """Evaluate local clearance readings and return a JSON-safe report.

    The result is always a dict with ``local_only=True`` and ``shared=False``.
    Bad readings never raise: they become an ``unknown`` verdict with the
    reason in each direction and in ``errors``.
    """
    stamp = _clock(now)
    config_errors: List[str] = []
    direction_errors: List[str] = []
    vehicle_errors: List[str] = []

    if not isinstance(readings, dict):
        data: Dict[str, Any] = {}
        config_errors.append("readings must be a JSON object")
    else:
        data = readings

    # Safety margin: an explicit invalid value must not silently become a
    # permissive default, so it makes the whole check unknown.
    raw_margin = data.get("safety_margin_m", DEFAULT_SAFETY_MARGIN_M)
    if raw_margin is None:
        raw_margin = DEFAULT_SAFETY_MARGIN_M
    safety_margin, error = _number(raw_margin, 0.0, MAX_SAFETY_MARGIN_M)
    if error:
        config_errors.append("safety_margin_m " + error)
        safety_margin = None

    raw_age = data.get("max_age_seconds", DEFAULT_MAX_AGE_SECONDS)
    if raw_age is None:
        raw_age = DEFAULT_MAX_AGE_SECONDS
    max_age, error = _number(raw_age, 0.0, MAX_AGE_SECONDS_LIMIT)
    if error:
        config_errors.append("max_age_seconds " + error)
        max_age = None
    elif max_age is not None and max_age <= 0:
        config_errors.append("max_age_seconds must be greater than 0")
        max_age = None

    captured: Optional[float] = None
    age_seconds: Optional[float] = None
    stale = False
    stale_reason = ""
    if "captured" in data and data.get("captured") is not None:
        raw_captured = data.get("captured")
        if isinstance(raw_captured, bool) or not isinstance(raw_captured, (int, float)):
            config_errors.append("captured must be a positive finite timestamp")
        else:
            try:
                captured_value = float(raw_captured)
            except (OverflowError, TypeError, ValueError):
                captured_value = float("nan")
            if not math.isfinite(captured_value) or captured_value <= 0:
                config_errors.append("captured must be a positive finite timestamp")
            else:
                captured = captured_value
                if captured_value > stamp + MAX_FUTURE_SKEW_SECONDS:
                    stale = True
                    stale_reason = "captured timestamp is in the future"
                else:
                    age_seconds = max(0.0, stamp - captured_value)
                    if max_age is not None and age_seconds > max_age:
                        stale = True
                        stale_reason = (
                            f"reading is stale ({age_seconds:.1f}s old; "
                            f"limit {max_age:g}s)"
                        )

    vehicle, vehicle_errors = _parse_vehicle(data)

    raw_readings = data.get("readings")
    if not isinstance(raw_readings, dict):
        if "readings" not in data or raw_readings is None:
            config_errors.append("readings object is missing")
        else:
            config_errors.append("readings must be a JSON object with left, right and top")

    directions: Dict[str, Dict[str, Any]] = {}
    for direction in DIRECTIONS:
        entry: Dict[str, Any] = {
            "clearance_m": None,
            "uncertainty_m": None,
            "worst_case_m": None,
            "margin_m": None,
            "status": "unknown",
            "reason": "",
        }
        raw_reading: Any = None
        if isinstance(raw_readings, dict):
            raw_reading = raw_readings.get(direction)
        clearance, uncertainty, reading_error = _parse_reading(raw_reading)
        if reading_error:
            entry["reason"] = reading_error
            # A completely missing "readings" object is already reported once
            # at the top level; still report the missing direction for clarity.
            direction_errors.append(f"{direction}: {reading_error}")
            directions[direction] = entry
            continue

        entry["clearance_m"] = clearance
        entry["uncertainty_m"] = uncertainty
        worst_case: Optional[float] = None
        if clearance is not None and uncertainty is not None:
            worst_case = clearance - uncertainty
            entry["worst_case_m"] = worst_case
        if worst_case is not None and safety_margin is not None:
            entry["margin_m"] = worst_case - safety_margin

        if config_errors:
            entry["reason"] = "; ".join(config_errors)
            direction_errors.append(f"{direction}: {config_errors[0]}")
            directions[direction] = entry
            continue
        if stale:
            entry["reason"] = stale_reason
            direction_errors.append(f"{direction}: {stale_reason}")
            directions[direction] = entry
            continue

        assert worst_case is not None and safety_margin is not None
        margin = worst_case - safety_margin
        if worst_case <= 0:
            entry["status"] = "blocked"
            entry["reason"] = "worst-case clearance is zero or negative"
        elif margin < 0:
            entry["status"] = "caution"
            entry["reason"] = "worst-case clearance is below the safety margin"
        else:
            entry["status"] = "clear"
            entry["reason"] = ""
        directions[direction] = entry

    statuses = [directions[direction]["status"] for direction in DIRECTIONS]
    if any(status == "unknown" for status in statuses):
        verdict = "unknown"
    elif any(status == "blocked" for status in statuses):
        verdict = "blocked"
    elif any(status == "caution" for status in statuses):
        verdict = "caution"
    else:
        verdict = "clear"

    blocked_directions = [
        direction for direction in DIRECTIONS if directions[direction]["status"] == "blocked"
    ]
    unknown_directions = [
        direction for direction in DIRECTIONS if directions[direction]["status"] == "unknown"
    ]
    errors = config_errors + vehicle_errors + direction_errors
    # Drop consecutive duplicates (a missing readings object mentions each side).
    deduped_errors: List[str] = []
    for item in errors:
        if item not in deduped_errors:
            deduped_errors.append(item)

    return {
        "version": VERSION,
        "verdict": verdict,
        "advisory": True,
        "local_only": True,
        "shared": False,
        "evaluated_at": stamp,
        "captured": captured,
        "age_seconds": age_seconds,
        "stale": stale,
        "max_age_seconds": max_age,
        "safety_margin_m": safety_margin,
        "vehicle": vehicle,
        "directions": directions,
        "blocked_directions": blocked_directions,
        "unknown_directions": unknown_directions,
        "note": _safe_text(data.get("note"), MAX_NOTE_CHARS),
        "errors": deduped_errors,
        "notes": list(HONEST_NOTES),
    }


def _read_regular_file(path: Path, limit: int, what: str) -> bytes:
    target = Path(path).expanduser()
    if target.is_symlink():
        raise SurveyError(f"refusing symlinked {what}: {target}")
    try:
        info = target.stat()
    except OSError as exc:
        raise SurveyError(f"cannot read {what} {target}: {exc}") from None
    if not stat.S_ISREG(info.st_mode):
        raise SurveyError(f"{what} is not a regular file: {target}")
    if info.st_size > limit:
        raise SurveyError(f"{what} is too large ({info.st_size} bytes; limit {limit})")
    try:
        raw = target.read_bytes()
    except OSError as exc:
        raise SurveyError(f"cannot read {what} {target}: {exc}") from None
    if len(raw) > limit:
        raise SurveyError(f"{what} is too large; limit {limit} bytes")
    return raw


def load_readings(path: Path) -> Dict[str, Any]:
    """Read a local readings JSON file; raise SurveyError for unreadable input."""
    raw = _read_regular_file(Path(path), MAX_INPUT_BYTES, "readings file")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise SurveyError("readings file is not valid UTF-8 text") from None
    try:
        data = json.loads(text)
    except (RecursionError, ValueError):
        raise SurveyError("readings file is not valid JSON") from None
    if not isinstance(data, dict):
        raise SurveyError("readings file must contain a JSON object")
    return data


def load_survey(path: Path) -> Dict[str, Any]:
    """Read one saved local survey report without creating or changing files."""
    raw = _read_regular_file(Path(path), MAX_REPORT_BYTES, "survey file")
    try:
        text = raw.decode("utf-8")
        data = json.loads(text)
    except (RecursionError, UnicodeDecodeError, ValueError):
        raise SurveyError("survey file is not valid JSON") from None
    if not isinstance(data, dict) or data.get("verdict") not in VERDICTS:
        raise SurveyError("survey file is not a valid local survey report")
    if data.get("shared"):
        raise SurveyError("survey file claims sharing; only local-only reports are accepted")
    return data


def _json_text(payload: Any) -> str:
    try:
        text = (
            json.dumps(
                payload,
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
                allow_nan=False,
            )
            + "\n"
        )
        text.encode("utf-8")
        return text
    except (TypeError, ValueError, UnicodeEncodeError):
        try:
            return (
                json.dumps(
                    payload,
                    ensure_ascii=True,
                    indent=2,
                    sort_keys=True,
                    allow_nan=False,
                    default=str,
                )
                + "\n"
            )
        except (TypeError, ValueError, UnicodeEncodeError) as exc:
            raise SurveyError("survey report is not JSON-serialisable") from None


def save_survey(result: Dict[str, Any], directory: Path, now: Optional[float] = None) -> Path:
    """Write one local-only survey report privately and atomically."""
    if not isinstance(result, dict):
        raise SurveyError("survey result must be an object")
    if result.get("verdict") not in VERDICTS:
        raise SurveyError("survey result has an invalid verdict")
    if not isinstance(result.get("directions"), dict):
        raise SurveyError("survey result is missing direction details")
    if result.get("local_only") is not True or result.get("shared") is not False:
        raise SurveyError("only local-only, unshared survey reports can be saved")

    stamp = _clock(now)
    text = _json_text(result)
    directory = Path(directory).expanduser()
    if directory.is_symlink():
        raise SurveyError(f"refusing symlinked survey directory: {directory}")
    if directory.exists() and not directory.is_dir():
        raise SurveyError(f"survey storage path is not a directory: {directory}")
    try:
        ensure_private_dir(directory)
    except OSError as exc:
        raise SurveyError(f"cannot prepare survey directory {directory}: {exc}") from None
    if directory.is_symlink():
        raise SurveyError(f"refusing symlinked survey directory: {directory}")

    target: Optional[Path] = None
    for _attempt in range(10):
        name = f"{SURVEY_PREFIX}{int(stamp * 1000)}-{uuid.uuid4().hex[:8]}{SURVEY_SUFFIX}"
        candidate = directory / name
        if candidate.is_symlink():
            raise SurveyError(f"refusing symlinked survey target: {candidate}")
        if candidate.exists():
            continue
        target = candidate
        break
    if target is None:
        raise SurveyError("could not allocate a unique survey file name")

    temp_path: Optional[Path] = None
    descriptor: Optional[int] = None
    try:
        descriptor, temp_name = tempfile.mkstemp(
            prefix=".survey-", suffix=".tmp", dir=str(directory)
        )
        temp_path = Path(temp_name)
        if os.name == "posix":
            try:
                os.fchmod(descriptor, 0o600)
            except OSError:
                pass
        handle = os.fdopen(descriptor, "w", encoding="utf-8", newline="\n")
        descriptor = None
        with handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        harden_file(temp_path, 0o600)
        if target.is_symlink():
            raise SurveyError(f"refusing symlinked survey target: {target}")
        os.replace(str(temp_path), str(target))
        temp_path = None
        harden_file(target, 0o600)
    except SurveyError:
        raise
    except (OSError, UnicodeEncodeError, TypeError, ValueError) as exc:
        raise SurveyError(f"could not save survey locally: {exc}") from None
    finally:
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                pass
        if temp_path is not None:
            try:
                temp_path.unlink()
            except OSError:
                pass
    return target


def list_surveys(directory: Path, limit: int = 20) -> List[Dict[str, Any]]:
    """Return newest saved survey reports; never creates the directory.

    Each item is ``{"name": str, "path": str, "modified": float, "survey": dict}``.
    Symlinked directories are refused and symlinked or unreadable survey files
    are skipped.
    """
    directory = Path(directory).expanduser()
    if directory.is_symlink():
        raise SurveyError(f"refusing symlinked survey directory: {directory}")
    if not directory.exists():
        return []
    if not directory.is_dir():
        raise SurveyError(f"survey storage path is not a directory: {directory}")
    try:
        if isinstance(limit, bool):
            count = 20
        else:
            try:
                count = int(limit)
            except (TypeError, ValueError):
                count = 20
            count = max(1, min(count, MAX_LIST_LIMIT))
        names: List[str] = []
        with os.scandir(str(directory)) as entries:
            for entry in entries:
                name = entry.name
                if not name.startswith(SURVEY_PREFIX) or not name.endswith(SURVEY_SUFFIX):
                    continue
                try:
                    if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                        continue
                except OSError:
                    continue
                names.append(name)
        names.sort(reverse=True)
        items: List[Dict[str, Any]] = []
        for name in names[:count]:
            path = directory / name
            try:
                survey = load_survey(path)
                modified = path.stat().st_mtime
            except (OSError, SurveyError):
                continue
            items.append(
                {"name": name, "path": str(path), "modified": float(modified), "survey": survey}
            )
        return items
    except OSError as exc:
        raise SurveyError(f"could not list surveys: {exc}") from None


def _fmt_number(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "?"
    try:
        number = float(value)
    except (OverflowError, TypeError, ValueError):
        return "?"
    if not math.isfinite(number):
        return "?"
    return f"{number:.2f}"


def describe_survey(result: Any) -> List[str]:
    """Plain lines for a terminal display; never raises on bad report data."""
    lines: List[str] = []
    if not isinstance(result, dict):
        return ["OffGrid road clearance check: no valid result"]
    verdict = str(result.get("verdict") or "unknown")
    labels = {
        "clear": "CLEAR (all directions keep the chosen safety margin)",
        "caution": "CAUTION (worst-case clearance is positive but below the safety margin)",
        "blocked": "BLOCKED (at least one direction has no positive worst-case clearance)",
        "unknown": "UNKNOWN (a reading is missing, invalid or stale)",
    }
    lines.append("OffGrid road clearance check (local only; estimate, not a guarantee)")
    lines.append("verdict: " + labels.get(verdict, "UNKNOWN"))
    vehicle = result.get("vehicle") if isinstance(result.get("vehicle"), dict) else {}
    vehicle_parts: List[str] = []
    if vehicle.get("width_m") is not None:
        vehicle_parts.append("width " + _fmt_number(vehicle.get("width_m")) + " m")
    if vehicle.get("height_m") is not None:
        vehicle_parts.append("height " + _fmt_number(vehicle.get("height_m")) + " m")
    if vehicle_parts:
        lines.append("vehicle: " + ", ".join(vehicle_parts))
    safety = result.get("safety_margin_m")
    if safety is not None:
        lines.append("safety margin: " + _fmt_number(safety) + " m")
    directions = result.get("directions") if isinstance(result.get("directions"), dict) else {}
    for direction in DIRECTIONS:
        entry = directions.get(direction)
        if not isinstance(entry, dict):
            lines.append(f"  {direction}: unknown - missing reading")
            continue
        status = str(entry.get("status") or "unknown")
        reason = _safe_text(entry.get("reason"), 200)
        if entry.get("clearance_m") is None or entry.get("uncertainty_m") is None:
            suffix = " - " + reason if reason else ""
            lines.append(f"  {direction}: {status}{suffix}")
            continue
        raw = _fmt_number(entry.get("clearance_m"))
        uncertainty = _fmt_number(entry.get("uncertainty_m"))
        worst = _fmt_number(entry.get("worst_case_m"))
        margin_value = entry.get("margin_m")
        margin = _fmt_number(margin_value)
        if margin != "?":
            margin = ("+" if float(margin_value) > 0 else "") + margin
        suffix = " - " + reason if reason else ""
        lines.append(
            f"  {direction}: measured {raw} m, uncertainty +/-{uncertainty} m, "
            f"worst case {worst} m, margin {margin} m - {status}{suffix}"
        )
    note = _safe_text(result.get("note"), MAX_NOTE_CHARS)
    if note:
        lines.append("note: " + note)
    if result.get("stale"):
        lines.append("warning: reading is stale; do not rely on it.")
    unknown_directions = result.get("unknown_directions")
    if isinstance(unknown_directions, list) and unknown_directions:
        lines.append(
            "unknown directions: "
            + ", ".join(_safe_text(item, 20) for item in unknown_directions)
        )
    blocked_directions = result.get("blocked_directions")
    if verdict == "unknown" and isinstance(blocked_directions, list) and blocked_directions:
        lines.append(
            "warning: another direction already has no positive worst-case clearance: "
            + ", ".join(_safe_text(item, 20) for item in blocked_directions)
        )
    lines.append("Advice only, not a guarantee. The driver makes the final decision.")
    lines.append(
        "Local only: survey data stays on this system; no drone or camera capture and no network sharing."
    )
    return lines
