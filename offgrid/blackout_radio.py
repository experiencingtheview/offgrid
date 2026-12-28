"""Blackout Radio Hour: a scheduled local mesh bulletin for outages.

Bulletins are built locally from owner-approved items. OffGrid does not send
them by itself and does not replace emergency services. Items expire so old
road or water news drops out without anyone deleting files.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

from . import safety_cards
from .round6_common import (
    Round6Error,
    clean_text,
    load_state,
    now_iso,
    parse_datetime,
    save_state,
    slug,
)

STATE_FILE = "blackout_radio.json"
SCHEMA = "offgrid.blackout-radio/1"
SECTIONS = {
    "roads": "ROADS",
    "water": "WATER",
    "help_needed": "HELP NEEDED",
    "morale": "MORALE",
}
DEFAULT_SCHEDULE = ["08:00", "18:00"]
DEFAULT_MORALE = [
    "Check on a neighbor if it is safe to do so.",
    "Share a kind word and keep the channel clear for urgent news.",
    "Take a slow breath; good neighbors get through hard days together.",
]
MAX_ITEMS = 100
FORBIDDEN_FIELD_PARTS = ("camera", "image", "photo", "video", "feed", "face", "plate", "audio", "snapshot")


class RadioError(Round6Error):
    """Blackout Radio Hour action was refused, with a plain reason."""


def _empty_state() -> Dict[str, Any]:
    return {
        "schema": SCHEMA,
        "enabled": False,
        "consent_at": "",
        "station_name": "",
        "outage_mode": False,
        "schedule": list(DEFAULT_SCHEDULE),
        "max_chars": 240,
        "items": [],
        "updated_at": now_iso(),
    }


def _load(workspace: Any) -> Dict[str, Any]:
    data = load_state(workspace, STATE_FILE, _empty_state)
    schedule = data.get("schedule") if isinstance(data.get("schedule"), list) else list(DEFAULT_SCHEDULE)
    items = data.get("items") if isinstance(data.get("items"), list) else []
    return {
        "schema": SCHEMA,
        "enabled": data.get("enabled") is True,
        "consent_at": str(data.get("consent_at") or ""),
        "station_name": str(data.get("station_name") or ""),
        "outage_mode": data.get("outage_mode") is True,
        "schedule": [str(item) for item in schedule][:8],
        "max_chars": int(data.get("max_chars") or 240),
        "items": [item for item in items if isinstance(item, dict)],
        "updated_at": str(data.get("updated_at") or ""),
    }


def _save(workspace: Any, data: Mapping[str, Any]) -> None:
    save_state(workspace, STATE_FILE, {**data, "schema": SCHEMA, "updated_at": now_iso()})


def _parse_times(values: Sequence[Any]) -> List[str]:
    cleaned = []
    for value in values:
        text = str(value or "").strip()
        try:
            hour_text, minute_text = text.split(":", 1)
            hour, minute = int(hour_text), int(minute_text)
        except (ValueError, AttributeError):
            raise RadioError("schedule times must look like HH:MM (24-hour clock)") from None
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise RadioError("schedule times must be between 00:00 and 23:59")
        cleaned.append(f"{hour:02d}:{minute:02d}")
    if not cleaned:
        raise RadioError("give at least one schedule time, for example 08:00,18:00")
    return sorted(set(cleaned))


def enable(
    workspace: Any,
    *,
    station_name: Any = "OffGrid Radio",
    consent: bool = False,
    schedule: Any = "",
    max_chars: Any = 240,
) -> Dict[str, Any]:
    if not consent:
        raise RadioError("Explicit consent is required. Pass --consent to enable the Blackout Radio Hour.")
    name = clean_text(station_name, 60, "station name", required=True)
    times = _parse_times(str(schedule).split(",")) if str(schedule or "").strip() else list(DEFAULT_SCHEDULE)
    try:
        limit = int(max_chars)
    except (TypeError, ValueError):
        raise RadioError("max characters must be a whole number from 180 to 500") from None
    if limit < 180 or limit > 500:
        raise RadioError("max characters must be a whole number from 180 to 500")
    data = _load(workspace)
    data["enabled"] = True
    data["consent_at"] = data.get("consent_at") or now_iso()
    data["station_name"] = name
    data["schedule"] = times
    data["max_chars"] = limit
    _save(workspace, data)
    return {"ok": True, "enabled": True, "station_name": name, "schedule": times, "max_chars": limit, "message": "Blackout Radio Hour is enabled locally. OffGrid will not send anything unless you build or send a bulletin."}


def disable(workspace: Any) -> Dict[str, Any]:
    data = _load(workspace)
    data["enabled"] = False
    _save(workspace, data)
    return {"ok": True, "enabled": False, "message": "Blackout Radio Hour is disabled. Saved items were not deleted."}


def set_outage(workspace: Any, outage: bool) -> Dict[str, Any]:
    data = _load(workspace)
    data["outage_mode"] = bool(outage)
    _save(workspace, data)
    return {
        "ok": True,
        "outage_mode": bool(outage),
        "message": "Outage mode is ON. Bulletins are marked BLACKOUT." if outage else "Outage mode is OFF. Bulletins are marked DRILL.",
    }


def _forbidden(value: Any) -> bool:
    if isinstance(value, Mapping):
        return any(
            any(part in str(key).lower() for part in FORBIDDEN_FIELD_PARTS) or _forbidden(item)
            for key, item in value.items()
        )
    if isinstance(value, (list, tuple)):
        return any(_forbidden(item) for item in value)
    return False


def add_item(
    workspace: Any,
    section: Any,
    text: Any,
    *,
    expires_at: Any = None,
    source: Any = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    section_key = str(section or "").strip().lower()
    if section_key not in SECTIONS:
        raise RadioError("section must be one of: " + ", ".join(SECTIONS))
    if _forbidden({"text": text, "source": source}):
        raise RadioError("camera, image, video, or audio items are not accepted in a radio bulletin")
    clean = clean_text(text, 160, "item text", required=True)
    clean_source = clean_text(source, 60, "source")
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    if expires_at in (None, ""):
        expiry = (moment + timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
    else:
        expiry = parse_datetime(expires_at, "expires at").strftime("%Y-%m-%dT%H:%M:%SZ")
    data = _load(workspace)
    existing_ids = {str(existing.get("id") or "") for existing in data["items"] if isinstance(existing, Mapping)}
    number = len(data["items"]) + 1
    item_id = f"item-{number}"
    while item_id in existing_ids:
        number += 1
        item_id = f"item-{number}"
    item = {
        "id": item_id,
        "section": section_key,
        "text": clean,
        "source": clean_source,
        "added_at": now_iso(moment),
        "expires_at": expiry,
    }
    data["items"] = data["items"] + [item]
    _save(workspace, data)
    return {"ok": True, "item": item, "message": f"Saved {SECTIONS[section_key]} item until {expiry}."}


def status(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    data = _load(workspace)
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    active = []
    expired = 0
    for item in data["items"]:
        try:
            expiry = parse_datetime(item.get("expires_at"), "expires at")
        except Round6Error:
            expiry = moment
        if expiry > moment:
            active.append(item)
        else:
            expired += 1
    return {
        "schema": SCHEMA,
        "enabled": data["enabled"],
        "station_name": data["station_name"] or "OffGrid Radio",
        "outage_mode": data["outage_mode"],
        "schedule": data["schedule"],
        "max_chars": data["max_chars"],
        "active_items": active,
        "active_count": len(active),
        "expired_count": expired,
        "next_bulletin": next_bulletin(workspace, now=moment)["plain"],
        "safety": safety_cards.get_card("radio"),
    }


def next_bulletin(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    data = _load(workspace)
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    times = _parse_times(data["schedule"] or DEFAULT_SCHEDULE)
    candidates = []
    for day_offset in (0, 1):
        day = (moment + timedelta(days=day_offset)).date()
        for text in times:
            hour, minute = [int(part) for part in text.split(":")]
            candidate = datetime(day.year, day.month, day.day, hour, minute, tzinfo=moment.tzinfo)
            if candidate > moment:
                candidates.append(candidate)
    chosen = min(candidates) if candidates else moment
    return {"at": chosen.strftime("%Y-%m-%dT%H:%M:%SZ"), "plain": chosen.strftime("%Y-%m-%d %H:%M")}


def build_bulletin(
    workspace: Any,
    *,
    now: Optional[datetime] = None,
    force: bool = False,
) -> Dict[str, Any]:
    data = _load(workspace)
    if not data["enabled"]:
        raise RadioError("Blackout Radio Hour is off. Enable it with explicit consent first: offgrid blackout-radio enable --consent")
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    if not data["outage_mode"] and not force:
        raise RadioError("Outage mode is off. Turn it on with 'offgrid blackout-radio outage on' during an outage, or use --force for a drill.")
    max_chars = data["max_chars"]
    header = ("BLACKOUT BULLETIN" if data["outage_mode"] else "DRILL BULLETIN") + f" | {data['station_name'] or 'OffGrid Radio'} | {moment.strftime('%Y-%m-%d %H:%M')} UTC"
    safety_line = "Emergencies: call local emergency services."
    by_section: Dict[str, List[Dict[str, Any]]] = {key: [] for key in SECTIONS}
    for item in data["items"]:
        try:
            expiry = parse_datetime(item.get("expires_at"), "expires at")
        except Round6Error:
            continue
        if expiry > moment and item.get("section") in by_section:
            by_section[item["section"]].append(item)
    lines = [header]
    held = 0
    for key, label in SECTIONS.items():
        candidates = by_section[key]
        if key == "morale" and not candidates:
            text = DEFAULT_MORALE[moment.timetuple().tm_yday % len(DEFAULT_MORALE)]
            candidates = [{"id": "default-morale", "text": text, "source": ""}]
        included = False
        for item in candidates:
            line = f"{label}: {item['text']}"
            if len("\n".join(lines + [line, safety_line])) <= max_chars:
                lines.append(line)
                included = True
            else:
                held += 1
        if not included:
            held_line = f"{label}: No update" if not candidates else f"{label}: {len(candidates)} held for space"
            if len("\n".join(lines + [held_line, safety_line])) <= max_chars:
                lines.append(held_line)
            else:
                lines.append(f"{label}: held")
    if held:
        note = f"(+{held} item(s) held for space)"
        if len("\n".join(lines + [note, safety_line])) <= max_chars:
            lines.append(note)
    lines.append(safety_line)
    text = "\n".join(lines)
    if len(text) > max_chars:
        # Header and baseline sections fit inside the 180-character minimum.
        text = text[: max_chars - len(safety_line) - 1].rstrip() + "\n" + safety_line
    return {
        "schema": SCHEMA,
        "outage": data["outage_mode"],
        "drill": not data["outage_mode"],
        "station_name": data["station_name"] or "OffGrid Radio",
        "built_at": now_iso(moment),
        "max_chars": max_chars,
        "character_count": len(text),
        "mesh_payload": text,
        "held_items": held,
        "safety": safety_cards.get_card("radio"),
        "note": "Built locally. OffGrid did not send this. Paste it into your own mesh tool.",
    }


def format_bulletin(result: Mapping[str, Any]) -> List[str]:
    lines = [
        f"Blackout Radio Hour: {result['character_count']}/{result['max_chars']} characters ({'outage' if result['outage'] else 'drill'})",
        "--- begin bulletin ---",
        result["mesh_payload"],
        "--- end bulletin ---",
    ]
    if result.get("held_items"):
        lines.append(f"  {result['held_items']} item(s) were held back for space. Shorten items or raise --max-chars.")
    lines.append(f"  {result['note']}")
    lines.extend(safety_cards.format_card(result["safety"]))
    return lines


def format_status(report: Mapping[str, Any]) -> List[str]:
    lines = [
        f"Blackout Radio Hour: {'ON' if report['enabled'] else 'OFF'} | outage mode: {'ON' if report['outage_mode'] else 'OFF'}",
        f"  Station: {report['station_name']} | schedule: {', '.join(report['schedule'])} | max chars: {report['max_chars']}",
        f"  Next scheduled time: {report['next_bulletin']}",
        f"  Active items: {report['active_count']} | expired items ignored: {report['expired_count']}",
    ]
    for item in report["active_items"]:
        lines.append(f"    - {SECTIONS.get(item['section'], item['section'])} until {item['expires_at']}: {item['text']}" + (f" (source: {item['source']})" if item.get("source") else ""))
    lines.extend(safety_cards.format_card(report["safety"]))
    return lines
