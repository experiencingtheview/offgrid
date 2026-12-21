"""Livestock and pet guardian: fence, water, movement, heat and coyote notes.

This local helper keeps a small log for each pasture or pen and turns your
entries into plain warnings:

* a fence breach raises an immediate critical alert;
* a trough reading raises a warning only when you set a low level for that
  pasture (OffGrid ships no default low percentage);
* a movement change (low, high or none) raises a warning to check the animals;
* heat stress signs (panting, drooling, weakness, collapse) raise a warning or
  critical alert whatever the temperature, and a hot-weather watch uses only
  the temperature limit you set from your veterinarian or extension guide;
* coyote sightings are summarized from your own notes by time of day and
  place.  That summary is not a forecast or a prediction.

Honest limits:

* Readings are what you enter by hand or what the built-in device simulator
  provides.  No real sensor hardware has been tested or is claimed.
* OffGrid does not identify animals from a camera.  Movement is the level you
  enter.
* This is not veterinary advice.  Call a veterinarian for a sick or injured
  animal.
* Everything stays in ``.offgrid/field/livestock.json`` in the workspace.
  Nothing is sent anywhere.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .field_log import FieldLogError, record as log_record
from .field_sources import source_records
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "livestock.json"
SCHEMA_VERSION = 1
MAX_PASTURES = 64
MAX_COYOTE_SIGHTINGS = 200
MAX_HEAT_LOGS = 100
MAX_TEXT = 500
MAX_NAME = 80

FENCE_STATUSES = ("open", "closed", "breach")
MOVEMENT_LEVELS = ("normal", "low", "high", "none")
LEVEL_RANK = {"none": 0, "notice": 1, "warning": 2, "critical": 3}
COYOTE_BANDS = ("night", "dawn", "day", "dusk", "unknown")

NOTE = (
    "These alerts use readings and notes you entered. "
    "This is not veterinary advice; call a veterinarian for a sick or injured "
    "animal."
)

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


class LivestockError(ValueError):
    """A pasture setting or entry was not valid."""


def _clean(value: Any, limit: int = MAX_TEXT) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).split())
    return text[:limit]


def _slug(value: Any, label: str = "pasture") -> str:
    text = _clean(value, MAX_NAME).lower()
    text = re.sub(r"[^a-z0-9_.-]+", "-", text).strip("-.")
    if not text or not _SLUG_RE.match(text) or ".." in text:
        raise LivestockError(
            f"{label} must be a short name using letters, digits, '.', '-' or '_'"
        )
    return text


def _number(
    value: Any,
    label: str,
    minimum: float,
    maximum: float,
    *,
    optional: bool = False,
) -> Optional[float]:
    if value is None or (isinstance(value, str) and not value.strip()):
        if optional:
            return None
        raise LivestockError(f"{label} must be a number")
    if isinstance(value, bool):
        raise LivestockError(f"{label} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise LivestockError(f"{label} must be a number") from None
    if number != number or number < minimum or number > maximum:
        raise LivestockError(f"{label} must be between {minimum:g} and {maximum:g}")
    return number


def _path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _empty_state() -> Dict[str, Any]:
    return {"version": SCHEMA_VERSION, "pastures": {}, "created_at": ""}


def _load_state(root: Path) -> Dict[str, Any]:
    base = Path(root).expanduser()
    raw = read_private_json(base, _path(base))
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    state["created_at"] = _clean(raw.get("created_at"), 40)
    pastures = raw.get("pastures")
    if isinstance(pastures, Mapping):
        for key, value in list(pastures.items())[:MAX_PASTURES]:
            if not isinstance(value, Mapping):
                continue
            try:
                name = _slug(key)
            except LivestockError:
                continue
            state["pastures"][name] = _clean_pasture(name, value)
    return state


def _clean_pasture(name: str, raw: Mapping[str, Any]) -> Dict[str, Any]:
    def _maybe_number(value: Any) -> Optional[float]:
        if value is None or isinstance(value, bool):
            return None
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if number == number else None

    pasture: Dict[str, Any] = {
        "name": name,
        "trough_low_pct": _maybe_number(raw.get("trough_low_pct")),
        "heat_watch_c": _maybe_number(raw.get("heat_watch_c")),
        "notes": _clean(raw.get("notes"), MAX_TEXT),
        "fence": None,
        "trough": None,
        "movement": None,
        "coyote": [],
        "heat": [],
    }
    fence = raw.get("fence")
    if isinstance(fence, Mapping) and fence.get("status") in FENCE_STATUSES:
        pasture["fence"] = {
            "status": str(fence["status"]),
            "note": _clean(fence.get("note")),
            "at": _clean(fence.get("at"), 40),
        }
    trough = raw.get("trough")
    if isinstance(trough, Mapping):
        level = _maybe_number(trough.get("level_pct"))
        if level is not None:
            pasture["trough"] = {
                "level_pct": level,
                "note": _clean(trough.get("note")),
                "at": _clean(trough.get("at"), 40),
            }
    movement = raw.get("movement")
    if isinstance(movement, Mapping) and movement.get("level") in MOVEMENT_LEVELS:
        pasture["movement"] = {
            "level": str(movement["level"]),
            "note": _clean(movement.get("note")),
            "at": _clean(movement.get("at"), 40),
        }
    coyote = raw.get("coyote")
    if isinstance(coyote, list):
        for item in coyote[:MAX_COYOTE_SIGHTINGS]:
            if not isinstance(item, Mapping):
                continue
            pasture["coyote"].append(
                {
                    "time": _clean(item.get("time"), 5),
                    "note": _clean(item.get("note")),
                    "at": _clean(item.get("at"), 40),
                }
            )
    heat = raw.get("heat")
    if isinstance(heat, list):
        for item in heat[:MAX_HEAT_LOGS]:
            if not isinstance(item, Mapping):
                continue
            signs = item.get("signs") if isinstance(item.get("signs"), Mapping) else {}
            temp = _maybe_number(item.get("temp_c"))
            pasture["heat"].append(
                {
                    "animal": _clean(item.get("animal"), MAX_NAME),
                    "temp_c": temp,
                    "panting": bool(signs.get("panting")),
                    "drooling": bool(signs.get("drooling")),
                    "weakness": bool(signs.get("weakness")),
                    "collapse": bool(signs.get("collapse")),
                    "note": _clean(item.get("note")),
                    "at": _clean(item.get("at"), 40),
                }
            )
    return pasture


def _save_state(root: Path, state: Mapping[str, Any]) -> None:
    base = Path(root).expanduser()
    path = _path(base)
    if not safe_state_path(base, path):
        raise LivestockError("the livestock state path is not safe to write")
    payload = dict(state)
    payload["version"] = SCHEMA_VERSION
    write_private_json(
        base,
        path,
        payload,
        error_cls=LivestockError,
        invalid_message="the livestock state path is not safe to write",
        failure_prefix="the livestock state could not be saved",
    )


def _log(
    root: Path,
    category: str,
    title: str,
    detail: str,
    **meta: Any,
) -> None:
    try:
        log_record(root, category, "livestock", title, detail, meta=meta)
    except FieldLogError:
        pass


def _band(time_text: str) -> str:
    text = _clean(time_text, 5)
    match = _TIME_RE.match(text)
    if not match:
        return "unknown"
    hour = int(match.group(1))
    if hour >= 20 or hour <= 5:
        return "night"
    if 6 <= hour <= 8:
        return "dawn"
    if 9 <= hour <= 16:
        return "day"
    return "dusk"


def _alert(
    alert_id: str,
    level: str,
    title: str,
    pasture: str,
    why: str,
    recognize: str,
    safe_procedure: str,
    stop_and_get_help: str,
    source_ids: Sequence[str],
    **extra: Any,
) -> Dict[str, Any]:
    alert: Dict[str, Any] = {
        "id": alert_id,
        "level": level,
        "title": title,
        "pasture": pasture,
        "why": why,
        "recognize": recognize,
        "safe_procedure": safe_procedure,
        "stop_and_get_help": stop_and_get_help,
        "sources": source_records(source_ids),
    }
    alert.update(extra)
    return alert


_FENCE_WHY = (
    "Loose animals can be hit on roads, get into water or poisonous plants, "
    "hurt each other, or be attacked by predators."
)
_FENCE_RECOGNIZE = (
    "Broken wire, a down gate, tracks through a gap, animals outside the "
    "expected count, or a neighbor calling about your animals."
)
_FENCE_SAFE = (
    "Close the gate or block the gap only if it is safe. Count every animal "
    "and write down which are missing. Ask a neighbor for help. Keep people "
    "off the road and do not chase animals on foot or with a vehicle."
)
_FENCE_STOP = (
    "If an animal is on a road, is hurt, or acts dangerous, call local "
    "emergency services and animal control. Do not approach a panicked or "
    "injured animal."
)

_TROUGH_WHY = (
    "Animals can go downhill fast without enough clean water. Low water "
    "raises heat stress and can cause stomach problems."
)
_TROUGH_RECOGNIZE = (
    "The trough level is at or below the low level you set, the float or valve "
    "is stuck, there is wet mud around the trough, or animals crowd and call "
    "at the empty trough."
)
_TROUGH_SAFE = (
    "Refill with clean water. Check the float, valve, pipe and any leaks. "
    "Clean out algae and dirt. Check water more often in hot weather and move "
    "hard work to cooler hours."
)
_TROUGH_STOP = (
    "If an animal is weak, will not drink, or is panting hard, move it to "
    "shade with air flow and call a veterinarian."
)

_MOVEMENT_WHY = (
    "A change in how animals move or group can be an early sign of injury, "
    "illness, predators, or a fence or water problem."
)
_MOVEMENT_RECOGNIZE = (
    "Animals staying apart, lying down more, pacing, bunched together, not "
    "coming to feed or water, or moving in a way you have not seen before."
)
_MOVEMENT_SAFE = (
    "Walk the fence line and check water and feed. Count every animal. Look "
    "for tracks, damage or a gap. Move sick or injured animals as little as "
    "possible and keep notes in your log."
)
_MOVEMENT_STOP = (
    "If an animal is injured, cannot stand, or struggles to breathe, call a "
    "veterinarian now. If a predator is present, keep people and pets back "
    "and call local animal control or the wildlife agency."
)

_HEAT_WHY = (
    "Heat can cause heat stress and death in animals. Panting, drooling, "
    "weakness or collapse are warning signs. Young, old, sick, pregnant, "
    "heavy-coated and dark-colored animals are at higher risk."
)
_HEAT_RECOGNIZE = (
    "Fast breathing or panting, drooling, open-mouth breathing, weakness or "
    "stumbling, confusion, animals crowding shade or water, less eating, or "
    "collapse."
)
_HEAT_SAFE = (
    "Move the animal to shade and moving air. Offer cool clean water. Wet the "
    "legs and body with cool water, not ice-cold water. Stop handling and "
    "working the animals. Check water and shade for the whole group."
)
_HEAT_STOP = (
    "Call a veterinarian now for collapse, weakness, confusion, or signs that "
    "do not improve. Do not force water into an animal that is not conscious."
)

_HEAT_WATCH_WHY = (
    "The temperature has reached the hot-weather level you set for this "
    "pasture. Heat stress risk rises with heat and humidity."
)
_HEAT_WATCH_RECOGNIZE = (
    "Check for panting, drooling, shade-seeking, crowding at the water trough "
    "and less eating."
)
_HEAT_WATCH_SAFE = (
    "Check water and shade now. Stop hard work and movement in the hottest "
    "hours. Give airflow and shade. Wet coats or legs with cool water if it "
    "is safe for the animal."
)
_HEAT_WATCH_STOP = (
    "If any animal is weak, confused, collapsed, or panting hard, move it to "
    "shade and call a veterinarian."
)

_COYOTE_ADVICE: Dict[str, Any] = {
    "why": (
        "Coyotes can take small animals, especially at night and near feed or "
        "water. Sightings are a reason to secure animals, feed and trash, not "
        "a reason to chase wildlife."
    ),
    "recognize": (
        "Sightings you logged at night, dawn or dusk; animals missing, nervous "
        "or bunched together; tracks; howling close by; feed or garbage pulled "
        "out of containers."
    ),
    "safe_procedure": (
        "Bring small animals and vulnerable young in at night. Secure feed, "
        "trash and water. Use sturdy fencing and lights. Never feed or approach "
        "wildlife, and keep pets leashed."
    ),
    "stop_and_get_help": (
        "For a sick, hurt or aggressive wild animal, keep back and call local "
        "animal control or the wildlife agency. For a missing or hurt animal, "
        "call a veterinarian or animal control."
    ),
    "sources": source_records(["ready-animals"]),
}


def _source_ids() -> List[str]:
    return ["cdc-heat-pets", "nws-heat", "ready-animals", "ready-plan"]


class LivestockGuardian:
    """Local pasture, water, movement, heat and coyote log."""

    def __init__(
        self,
        root: Any,
        *,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock
        self._state = _load_state(self.root)

    # -- internal ---------------------------------------------------------
    def _pasture(self, name: Any) -> Dict[str, Any]:
        key = _slug(name)
        pasture = self._state["pastures"].get(key)
        if pasture is None:
            raise LivestockError(
                f"no pasture named '{key}' yet; add it first with: "
                f"offgrid livestock setup {key}"
            )
        return pasture

    def _save(self) -> None:
        _save_state(self.root, self._state)

    # -- setup ------------------------------------------------------------
    def setup_pasture(
        self,
        name: Any,
        *,
        trough_low_pct: Any = None,
        heat_watch_c: Any = None,
        notes: Any = "",
    ) -> Dict[str, Any]:
        """Create or update a pasture, pen or group."""
        key = _slug(name)
        low = _number(
            trough_low_pct, "trough low percentage", 0.0, 100.0, optional=True
        )
        hot = _number(heat_watch_c, "heat watch temperature", -40.0, 60.0, optional=True)
        if key not in self._state["pastures"]:
            if len(self._state["pastures"]) >= MAX_PASTURES:
                raise LivestockError(
                    f"you can save up to {MAX_PASTURES} pastures or pens"
                )
            self._state["pastures"][key] = {
                "name": key,
                "trough_low_pct": None,
                "heat_watch_c": None,
                "notes": "",
                "fence": None,
                "trough": None,
                "movement": None,
                "coyote": [],
                "heat": [],
            }
            if not self._state.get("created_at"):
                self._state["created_at"] = utc_stamp(self.clock)
        pasture = self._state["pastures"][key]
        # Only overwrite optional settings when the caller supplied them (or an
        # explicit empty value is meaningful for notes).
        if trough_low_pct is not None:
            pasture["trough_low_pct"] = low
        if heat_watch_c is not None:
            pasture["heat_watch_c"] = hot
        if notes is not None and str(notes).strip():
            pasture["notes"] = _clean(notes, MAX_TEXT)
        self._save()
        return dict(pasture)

    def list_pastures(self) -> List[Dict[str, Any]]:
        return [dict(item) for item in self._state["pastures"].values()]

    # -- entries ----------------------------------------------------------
    def set_fence(self, pasture: Any, status: Any, note: Any = "") -> Dict[str, Any]:
        record = self._pasture(pasture)
        value = _clean(status, 20).lower()
        if value not in FENCE_STATUSES:
            raise LivestockError("fence status must be open, closed or breach")
        record["fence"] = {
            "status": value,
            "note": _clean(note),
            "at": utc_stamp(self.clock),
        }
        self._save()
        return dict(record["fence"])

    def set_trough(
        self, pasture: Any, level_pct: Any, note: Any = ""
    ) -> Dict[str, Any]:
        record = self._pasture(pasture)
        level = _number(level_pct, "trough level percentage", 0.0, 100.0)
        record["trough"] = {
            "level_pct": level,
            "note": _clean(note),
            "at": utc_stamp(self.clock),
        }
        self._save()
        return dict(record["trough"])

    def set_movement(self, pasture: Any, level: Any, note: Any = "") -> Dict[str, Any]:
        record = self._pasture(pasture)
        value = _clean(level, 20).lower()
        if value not in MOVEMENT_LEVELS:
            raise LivestockError("movement level must be normal, low, high or none")
        record["movement"] = {
            "level": value,
            "note": _clean(note),
            "at": utc_stamp(self.clock),
        }
        self._save()
        return dict(record["movement"])

    def log_coyote(
        self, pasture: Any, *, time: Any = "", note: Any = ""
    ) -> Dict[str, Any]:
        record = self._pasture(pasture)
        time_text = _clean(time, 5)
        if time_text and not _TIME_RE.match(time_text):
            raise LivestockError("coyote sighting time must look like HH:MM (24-hour)")
        entry = {
            "time": time_text,
            "note": _clean(note),
            "at": utc_stamp(self.clock),
        }
        record["coyote"].append(entry)
        if len(record["coyote"]) > MAX_COYOTE_SIGHTINGS:
            record["coyote"] = record["coyote"][-MAX_COYOTE_SIGHTINGS:]
        self._save()
        return dict(entry)

    def log_heat_sign(
        self,
        pasture: Any,
        *,
        animal: Any = "",
        temp_c: Any = None,
        panting: bool = False,
        drooling: bool = False,
        weakness: bool = False,
        collapse: bool = False,
        note: Any = "",
    ) -> Dict[str, Any]:
        record = self._pasture(pasture)
        temp = _number(temp_c, "temperature", -40.0, 60.0, optional=True)
        entry = {
            "animal": _clean(animal, MAX_NAME),
            "temp_c": temp,
            "panting": bool(panting),
            "drooling": bool(drooling),
            "weakness": bool(weakness),
            "collapse": bool(collapse),
            "note": _clean(note),
            "at": utc_stamp(self.clock),
        }
        record["heat"].append(entry)
        if len(record["heat"]) > MAX_HEAT_LOGS:
            record["heat"] = record["heat"][-MAX_HEAT_LOGS:]
        self._save()
        return dict(entry)

    # -- evaluation -------------------------------------------------------
    def _pasture_alerts(self, pasture: Mapping[str, Any]) -> List[Dict[str, Any]]:
        name = str(pasture.get("name") or "")
        alerts: List[Dict[str, Any]] = []
        fence = pasture.get("fence")
        if isinstance(fence, Mapping) and fence.get("status") == "breach":
            alerts.append(
                _alert(
                    "fence-breach",
                    "critical",
                    f"Fence breach at {name}",
                    name,
                    _FENCE_WHY,
                    _FENCE_RECOGNIZE,
                    _FENCE_SAFE,
                    _FENCE_STOP,
                    ["ready-animals", "ready-plan"],
                )
            )
        trough = pasture.get("trough")
        if isinstance(trough, Mapping):
            low = pasture.get("trough_low_pct")
            level = trough.get("level_pct")
            if low is None:
                alerts.append(
                    _alert(
                        "trough-level",
                        "notice",
                        f"Trough level recorded at {name}; no low level is set",
                        name,
                        _TROUGH_WHY,
                        _TROUGH_RECOGNIZE,
                        _TROUGH_SAFE,
                        _TROUGH_STOP,
                        ["ready-animals"],
                        level_pct=level,
                    )
                )
            elif isinstance(level, (int, float)) and level <= float(low):
                alerts.append(
                    _alert(
                        "trough-low",
                        "warning",
                        f"Trough low at {name}",
                        name,
                        _TROUGH_WHY,
                        _TROUGH_RECOGNIZE,
                        _TROUGH_SAFE,
                        _TROUGH_STOP,
                        ["ready-animals", "nws-heat"],
                        level_pct=level,
                        low_pct=float(low),
                    )
                )
        movement = pasture.get("movement")
        if isinstance(movement, Mapping) and movement.get("level") in (
            "low",
            "high",
            "none",
        ):
            alerts.append(
                _alert(
                    "movement-change",
                    "warning",
                    f"Movement change ({movement['level']}) at {name}",
                    name,
                    _MOVEMENT_WHY,
                    _MOVEMENT_RECOGNIZE,
                    _MOVEMENT_SAFE,
                    _MOVEMENT_STOP,
                    ["ready-animals"],
                    movement=movement["level"],
                )
            )
        heat_logs = pasture.get("heat") or []
        if heat_logs:
            latest = heat_logs[-1]
            signs = [
                label
                for key, label in (
                    ("panting", "panting"),
                    ("drooling", "drooling"),
                    ("weakness", "weakness"),
                    ("collapse", "collapse"),
                )
                if latest.get(key)
            ]
            if latest.get("collapse") or latest.get("weakness"):
                level = "critical"
            elif signs:
                level = "warning"
            else:
                level = ""
            if level:
                animal = latest.get("animal") or "an animal"
                alerts.append(
                    _alert(
                        "heat-stress",
                        level,
                        f"Heat stress signs at {name} ({animal})",
                        name,
                        _HEAT_WHY,
                        _HEAT_RECOGNIZE,
                        _HEAT_SAFE,
                        _HEAT_STOP,
                        ["nws-heat", "cdc-heat-pets"],
                        signs=signs,
                        animal=latest.get("animal", ""),
                        temp_c=latest.get("temp_c"),
                    )
                )
            hot_limit = pasture.get("heat_watch_c")
            temp = latest.get("temp_c")
            if (
                hot_limit is not None
                and isinstance(temp, (int, float))
                and float(temp) >= float(hot_limit)
            ):
                alerts.append(
                    _alert(
                        "hot-weather-watch",
                        "warning",
                        f"Hot weather watch at {name}",
                        name,
                        _HEAT_WATCH_WHY,
                        _HEAT_WATCH_RECOGNIZE,
                        _HEAT_WATCH_SAFE,
                        _HEAT_WATCH_STOP,
                        ["nws-heat", "cdc-heat-pets"],
                        temp_c=float(temp),
                        heat_watch_c=float(hot_limit),
                    )
                )
        return alerts

    def check(self, pasture: Any = None) -> Dict[str, Any]:
        """Evaluate the latest entries for one pasture or all pastures."""
        if pasture is not None and str(pasture).strip():
            names = [_slug(pasture)]
            if names[0] not in self._state["pastures"]:
                self._pasture(pasture)
        else:
            names = list(self._state["pastures"].keys())
        alerts: List[Dict[str, Any]] = []
        status_by_pasture: Dict[str, Any] = {}
        for name in names:
            record = self._state["pastures"][name]
            alerts.extend(self._pasture_alerts(record))
            heat = record.get("heat") or []
            status_by_pasture[name] = {
                "fence": (record.get("fence") or {}).get("status", "unknown"),
                "trough_pct": (
                    (record.get("trough") or {}).get("level_pct")
                    if record.get("trough")
                    else None
                ),
                "movement": (record.get("movement") or {}).get("level", "unknown"),
                "heat_last": dict(heat[-1]) if heat else None,
                "coyote_sightings": len(record.get("coyote") or []),
                "trough_low_pct": record.get("trough_low_pct"),
                "heat_watch_c": record.get("heat_watch_c"),
            }
        overall = "none"
        for alert in alerts:
            if LEVEL_RANK.get(alert["level"], 0) > LEVEL_RANK.get(overall, 0):
                overall = alert["level"]
        if not self._state["pastures"]:
            message = "No pastures or pens are set up yet. Add one with: offgrid livestock setup NAME"
        elif not alerts:
            message = "No alerts. Keep checking fence, water and animals."
        else:
            message = (
                f"{len(alerts)} alert(s), highest level {overall}. "
                "Read each alert for why it matters and the safe next step."
            )
        for alert in alerts:
            if alert["level"] in ("warning", "critical"):
                _log(
                    self.root,
                    "alert",
                    alert["title"],
                    alert["why"],
                    pasture=alert["pasture"],
                    alert_id=alert["id"],
                    level=alert["level"],
                )
            else:
                _log(
                    self.root,
                    "decision",
                    alert["title"],
                    alert["why"],
                    pasture=alert["pasture"],
                    alert_id=alert["id"],
                )
        return {
            "level": overall,
            "alerts": alerts,
            "status_by_pasture": status_by_pasture,
            "note": NOTE,
            "message": message,
        }

    def status(self) -> Dict[str, Any]:
        pastures = list(self._state["pastures"].values())
        return {
            "configured": bool(pastures),
            "count": len(pastures),
            "pastures": [
                {
                    "name": item["name"],
                    "trough_low_pct": item.get("trough_low_pct"),
                    "heat_watch_c": item.get("heat_watch_c"),
                    "notes": item.get("notes", ""),
                    "fence": (item.get("fence") or {}).get("status", "unknown"),
                    "trough_pct": (
                        (item.get("trough") or {}).get("level_pct")
                        if item.get("trough")
                        else None
                    ),
                    "movement": (item.get("movement") or {}).get("level", "unknown"),
                    "coyote_sightings": len(item.get("coyote") or []),
                }
                for item in pastures
            ],
            "note": NOTE,
        }

    def coyote_patterns(self) -> Dict[str, Any]:
        """Summarize coyote sightings from your notes only; not a forecast."""
        by_band = {band: 0 for band in COYOTE_BANDS}
        by_pasture: Dict[str, int] = {}
        sightings: List[Dict[str, Any]] = []
        for name, record in self._state["pastures"].items():
            for item in record.get("coyote") or []:
                band = _band(str(item.get("time") or ""))
                by_band[band] += 1
                by_pasture[name] = by_pasture.get(name, 0) + 1
                sightings.append(
                    {
                        "pasture": name,
                        "time": item.get("time", ""),
                        "band": band,
                        "note": item.get("note", ""),
                        "at": item.get("at", ""),
                    }
                )
        total = len(sightings)
        if total:
            busiest = max(by_band.items(), key=lambda pair: pair[1])
            summary = (
                f"{total} coyote sighting(s) in your notes. Most are logged in "
                f"the {busiest[0]} band ({busiest[1]}). This is a summary of "
                "your notes, not a forecast or a prediction."
            )
        else:
            summary = (
                "No coyote sightings are logged yet. This is a summary of your "
                "notes, not a forecast or a prediction."
            )
        return {
            "total": total,
            "by_band": by_band,
            "by_pasture": by_pasture,
            "sightings": sightings[-20:],
            "summary": summary,
            "note": (
                "Patterns come only from the sightings you entered by hand. "
                "They are not a forecast, and OffGrid does not track wildlife."
            ),
            "advice": {
                "why": _COYOTE_ADVICE["why"],
                "recognize": _COYOTE_ADVICE["recognize"],
                "safe_procedure": _COYOTE_ADVICE["safe_procedure"],
                "stop_and_get_help": _COYOTE_ADVICE["stop_and_get_help"],
                "sources": [dict(row) for row in _COYOTE_ADVICE["sources"]],
            },
            "sources": source_records(["ready-animals"]),
        }

    def sources(self) -> List[Dict[str, str]]:
        return source_records(_source_ids())


# ---------------------------------------------------------------------------
# Plain text formatting
# ---------------------------------------------------------------------------
def format_alert(alert: Mapping[str, Any]) -> str:
    lines = [
        f"[{alert.get('level', '').upper()}] {alert.get('title', '')}",
        f"  What and why: {alert.get('why', '')}",
        f"  How to spot it: {alert.get('recognize', '')}",
        f"  Safe next step: {alert.get('safe_procedure', '')}",
        f"  Get help: {alert.get('stop_and_get_help', '')}",
    ]
    for source in alert.get("sources") or []:
        lines.append(
            f"  Source: {source.get('publisher', '')}, {source.get('title', '')} "
            f"({source.get('url', '')})"
        )
    return "\n".join(lines)


def format_check(result: Mapping[str, Any]) -> str:
    lines = [f"Livestock check: {result.get('message', '')}"]
    alerts = result.get("alerts") or []
    if alerts:
        lines.append("")
        for alert in alerts:
            lines.append(format_alert(alert))
            lines.append("")
    note = str(result.get("note") or "")
    if note:
        lines.append(note)
    return "\n".join(lines).rstrip()


def format_patterns(data: Mapping[str, Any]) -> str:
    lines = [str(data.get("summary") or "")]
    bands = data.get("by_band") or {}
    lines.append(
        "By time of day: "
        + ", ".join(f"{name} {count}" for name, count in bands.items())
    )
    if data.get("by_pasture"):
        lines.append(
            "By pasture: "
            + ", ".join(
                f"{name} {count}" for name, count in data["by_pasture"].items()
            )
        )
    advice = data.get("advice") or {}
    if advice:
        lines.append("")
        lines.append(f"Why it matters: {advice.get('why', '')}")
        lines.append(f"How to spot it: {advice.get('recognize', '')}")
        lines.append(f"Safe next step: {advice.get('safe_procedure', '')}")
        lines.append(f"Get help: {advice.get('stop_and_get_help', '')}")
    for source in data.get("sources") or []:
        lines.append(
            f"Source: {source.get('publisher', '')}, {source.get('title', '')} "
            f"({source.get('url', '')})"
        )
    if data.get("note"):
        lines.append("")
        lines.append(str(data["note"]))
    return "\n".join(lines)


def format_status(status: Mapping[str, Any]) -> str:
    if not status.get("configured"):
        return (
            "No pastures or pens are set up yet. "
            "Add one with: offgrid livestock setup NAME"
        )
    lines = [f"Pastures or pens: {status.get('count', 0)}"]
    for item in status.get("pastures") or []:
        low = item.get("trough_low_pct")
        hot = item.get("heat_watch_c")
        lines.append(f"- {item.get('name')}:")
        lines.append(f"  fence: {item.get('fence', 'unknown')}")
        lines.append(
            f"  trough: {item.get('trough_pct') if item.get('trough_pct') is not None else 'unknown'}"
            f" (low level: {low if low is not None else 'not set'})"
        )
        lines.append(f"  movement: {item.get('movement', 'unknown')}")
        lines.append(
            f"  hot-weather watch: {hot if hot is not None else 'temperature not set'}"
        )
        lines.append(f"  coyote sightings: {item.get('coyote_sightings', 0)}")
    if status.get("note"):
        lines.append("")
        lines.append(str(status["note"]))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI hooks
# ---------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="check",
        choices=[
            "setup",
            "fence",
            "trough",
            "movement",
            "coyote",
            "heat",
            "check",
            "status",
            "patterns",
            "sources",
        ],
        help="setup, fence, trough, movement, coyote, heat, check, status, patterns or sources",
    )
    parser.add_argument(
        "name", nargs="?", default="", help="pasture or pen name"
    )
    parser.add_argument(
        "--status",
        dest="fence_status",
        choices=list(FENCE_STATUSES),
        help="fence: open, closed or breach",
    )
    parser.add_argument(
        "--level-pct", dest="level_pct", default=None, help="trough level, 0 to 100 percent"
    )
    parser.add_argument(
        "--movement",
        choices=list(MOVEMENT_LEVELS),
        help="movement: normal, low, high or none",
    )
    parser.add_argument(
        "--trough-low-pct",
        dest="trough_low_pct",
        default=None,
        help="setup: your low-water percentage (no default is shipped)",
    )
    parser.add_argument(
        "--heat-watch-c",
        dest="heat_watch_c",
        default=None,
        help="setup: your hot-weather temperature in C from your vet or extension guide",
    )
    parser.add_argument("--animal", default="", help="heat: animal or group name")
    parser.add_argument("--temp-c", dest="temp_c", default=None, help="heat: temperature in C")
    parser.add_argument("--panting", action="store_true", help="heat: animal is panting")
    parser.add_argument("--drooling", action="store_true", help="heat: animal is drooling")
    parser.add_argument("--weakness", action="store_true", help="heat: weakness or stumbling")
    parser.add_argument("--collapse", action="store_true", help="heat: animal has collapsed")
    parser.add_argument("--time", default="", help="coyote: sighting time HH:MM (24-hour)")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "--workspace", default=".", help="workspace folder (default: current folder)"
    )


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    action = getattr(args, "action", "check") or "check"
    name = str(getattr(args, "name", "") or "").strip()
    as_json = bool(getattr(args, "json", False))
    try:
        guardian = LivestockGuardian(workspace)
        if action == "setup":
            if not name:
                print("Add a pasture or pen name, for example: offgrid livestock setup north")
                return 2
            record = guardian.setup_pasture(
                name,
                trough_low_pct=getattr(args, "trough_low_pct", None),
                heat_watch_c=getattr(args, "heat_watch_c", None),
                notes=getattr(args, "note", ""),
            )
            if as_json:
                _print_json(record)
            else:
                low = record.get("trough_low_pct")
                hot = record.get("heat_watch_c")
                print(f"Pasture or pen saved: {record['name']}")
                print(
                    "Trough low level: "
                    + (f"{low:g}%" if low is not None else "not set (no default is shipped)")
                )
                print(
                    "Hot-weather watch: "
                    + (
                        f"{hot:g} C"
                        if hot is not None
                        else "temperature not set (use your vet or extension guide)"
                    )
                )
            return 0
        if action == "fence":
            if not name:
                print("Name the pasture or pen for the fence check.")
                return 2
            if not getattr(args, "fence_status", None):
                print("Add --status open, closed or breach.")
                return 2
            guardian.set_fence(name, args.fence_status, note=getattr(args, "note", ""))
            result = guardian.check(name)
            if as_json:
                _print_json(result)
            else:
                print(format_check(result))
            return 1 if result["level"] in ("warning", "critical") else 0
        if action == "trough":
            if not name:
                print("Name the pasture or pen for the trough reading.")
                return 2
            if getattr(args, "level_pct", None) is None:
                print("Add --level-pct 0 to 100.")
                return 2
            guardian.set_trough(
                name, args.level_pct, note=getattr(args, "note", "")
            )
            result = guardian.check(name)
            if as_json:
                _print_json(result)
            else:
                print(format_check(result))
            return 1 if result["level"] in ("warning", "critical") else 0
        if action == "movement":
            if not name:
                print("Name the pasture or pen for the movement entry.")
                return 2
            if not getattr(args, "movement", None):
                print("Add --movement normal, low, high or none.")
                return 2
            guardian.set_movement(name, args.movement, note=getattr(args, "note", ""))
            result = guardian.check(name)
            if as_json:
                _print_json(result)
            else:
                print(format_check(result))
            return 1 if result["level"] in ("warning", "critical") else 0
        if action == "heat":
            if not name:
                print("Name the pasture or pen for the heat entry.")
                return 2
            entry = guardian.log_heat_sign(
                name,
                animal=getattr(args, "animal", ""),
                temp_c=getattr(args, "temp_c", None),
                panting=bool(getattr(args, "panting", False)),
                drooling=bool(getattr(args, "drooling", False)),
                weakness=bool(getattr(args, "weakness", False)),
                collapse=bool(getattr(args, "collapse", False)),
                note=getattr(args, "note", ""),
            )
            result = guardian.check(name)
            if as_json:
                _print_json({"entry": entry, **result})
            else:
                print(format_check(result))
            return 1 if result["level"] in ("warning", "critical") else 0
        if action == "coyote":
            if not name:
                print("Name the pasture or pen for the coyote sighting.")
                return 2
            entry = guardian.log_coyote(
                name, time=getattr(args, "time", ""), note=getattr(args, "note", "")
            )
            if as_json:
                _print_json(entry)
            else:
                print(
                    "Coyote sighting logged. "
                    "Run 'offgrid livestock patterns' to see your notes summarized."
                )
            return 0
        if action == "check":
            result = guardian.check(name or None)
            if as_json:
                _print_json(result)
            else:
                print(format_check(result))
            return 1 if result["level"] in ("warning", "critical") else 0
        if action == "status":
            status = guardian.status()
            if as_json:
                _print_json(status)
            else:
                print(format_status(status))
            return 0
        if action == "patterns":
            data = guardian.coyote_patterns()
            if as_json:
                _print_json(data)
            else:
                print(format_patterns(data))
            return 0
        if action == "sources":
            rows = guardian.sources()
            if as_json:
                _print_json(rows)
            else:
                for row in rows:
                    print(
                        f"- {row['publisher']}, {row['title']} ({row['url']})\n"
                        f"  {row['supports']}"
                    )
            return 0
        print(f"Unknown livestock action: {action}")
        return 2
    except (LivestockError, OSError) as exc:
        print(f"Livestock guardian could not finish: {exc}")
        return 2
