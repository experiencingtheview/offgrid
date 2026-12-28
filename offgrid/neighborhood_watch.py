"""Neighborhood Watch Reimagined: opt-in alert patterns over mesh, no cameras.

Sharing is off until the owner enables it. Outbound bulletins contain counts
and coarse time buckets for alert keys, plus a neighbor-chosen area label.
Camera, image, video, audio, face, or plate fields are refused everywhere.
Disabling sharing stops all future outbound bulletins; it does not delete data.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

from . import safety_cards
from .round6_common import Round6Error, clean_text, load_state, now_iso, parse_datetime, save_state, slug

STATE_FILE = "neighborhood_watch.json"
SCHEMA = "offgrid.neighborhood-watch/1"
BULLETIN_SCHEMA = "offgrid.neighborhood-watch.bulletin/1"
NEVER_SHARE = [
    "Camera feeds, images, video, or audio",
    "Faces, license plates, or personal descriptions",
    "Exact home locations, GPS tracks, or device identifiers",
    "Raw alert text, names, phone numbers, or medical details",
]
FORBIDDEN_FIELD_PARTS = (
    "camera",
    "image",
    "photo",
    "video",
    "feed",
    "face",
    "plate",
    "frame",
    "audio",
    "snapshot",
    "record",
    "stream",
)
SEVERITIES = ("info", "warning", "critical")
# Only fixed, non-identifying alert keys are shared. Any unknown key or a key
# that looks like a person, place, or camera term becomes the generic key.
SHAREABLE_KEYS = {
    "motion",
    "door",
    "window",
    "glass",
    "smoke-alarm",
    "co-alarm",
    "propane-alarm",
    "water-leak",
    "water-leak-pump",
    "security-alarm",
    "heater-dry",
    "shore-lost",
    "battery-hot",
    "battery-low",
    "jacks-brake",
    "slide-brake",
    "engine-hot",
    "load-shed",
    "river_watch_flood",
    "dust_storm",
    "elder_fall_watch",
    "fresh-low",
    "grey-full",
    "black-full",
    "solar-low",
    "power-out",
    "weather",
    "unknown-alert",
}
SAFE_FALLBACK_KEY = "other-alert"


class WatchError(Round6Error):
    """Neighborhood watch action refused, with a plain reason."""


def _empty_state() -> Dict[str, Any]:
    return {
        "schema": SCHEMA,
        "enabled": False,
        "neighborhood": "",
        "consent_at": "",
        "revoked_at": "",
        "buckets": {},
        "received": [],
        "updated_at": now_iso(),
    }


def _load(workspace: Any) -> Dict[str, Any]:
    data = load_state(workspace, STATE_FILE, _empty_state)
    buckets = data.get("buckets") if isinstance(data.get("buckets"), dict) else {}
    received = data.get("received") if isinstance(data.get("received"), list) else []
    return {
        "schema": SCHEMA,
        "enabled": data.get("enabled") is True,
        "neighborhood": str(data.get("neighborhood") or ""),
        "consent_at": str(data.get("consent_at") or ""),
        "revoked_at": str(data.get("revoked_at") or ""),
        "buckets": buckets,
        "received": received,
        "updated_at": str(data.get("updated_at") or ""),
    }


def _save(workspace: Any, data: Mapping[str, Any]) -> None:
    save_state(workspace, STATE_FILE, {**data, "schema": SCHEMA, "updated_at": now_iso()})


def _forbidden_keys(value: Any, path: str = "") -> List[str]:
    found: List[str] = []
    if isinstance(value, Mapping):
        for key, item in value.items():
            name = str(key).lower()
            here = f"{path}.{name}" if path else name
            if name == "contains_camera_data" and item is False:
                continue
            if any(part in name for part in FORBIDDEN_FIELD_PARTS):
                found.append(here)
            found.extend(_forbidden_keys(item, here))
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            found.extend(_forbidden_keys(item, f"{path}[{index}]"))
    return found


def _no_media(value: Any, label: str = "payload") -> None:
    bad = _forbidden_keys(value)
    if bad:
        raise WatchError(
            f"{label} was refused because it contains camera or media fields ({', '.join(bad[:3])}). "
            "Neighborhood Watch shares alert patterns only and never camera feeds, images, video, or audio."
        )


def status(workspace: Any) -> Dict[str, Any]:
    data = _load(workspace)
    return {
        "schema": SCHEMA,
        "enabled": data["enabled"],
        "neighborhood": data["neighborhood"],
        "consent_at": data["consent_at"],
        "revoked_at": data["revoked_at"],
        "bucket_count": len(data["buckets"]),
        "received_count": len(data["received"]),
        "shares": "Alert patterns only (counts by alert key and severity in coarse time buckets, plus your area label).",
        "never_share": list(NEVER_SHARE),
        "camera_feeds": "Never shared. Camera, image, video, and audio fields are refused.",
        "safety": safety_cards.get_card("community_watch"),
    }


def format_status(report: Mapping[str, Any]) -> List[str]:
    lines = [
        "Neighborhood Watch: " + ("ON (you opted in)" if report["enabled"] else "OFF (sharing is disabled)"),
        f"  Area label: {report['neighborhood'] or 'not set'}",
        f"  Local alert pattern buckets: {report['bucket_count']}  Received neighbor bulletins: {report['received_count']}",
        f"  Shares: {report['shares']}",
        f"  Camera feeds: {report['camera_feeds']}",
        "  Never shared:",
    ]
    lines.extend(f"    - {item}" for item in report["never_share"])
    lines.extend(safety_cards.format_card(report["safety"]))
    return lines


def enable(workspace: Any, neighborhood: Any, *, consent: bool = False) -> Dict[str, Any]:
    label = clean_text(neighborhood, 60, "area label", required=True)
    if not consent:
        raise WatchError("Explicit consent is required. Pass --consent to opt in to sharing alert patterns over mesh.")
    _no_media({"neighborhood": label}, "area label")
    lowered = label.lower()
    if any(word in lowered for word in ("camera", "video", "photo", "image", "feed", "rtsp", "face", "plate number")):
        raise WatchError("area label was refused because it mentions cameras or media. Use a coarse place label only.")
    data = _load(workspace)
    data["enabled"] = True
    data["neighborhood"] = label
    data["consent_at"] = now_iso()
    data["revoked_at"] = ""
    _save(workspace, data)
    return {"ok": True, "enabled": True, "neighborhood": label, "message": "Neighborhood Watch sharing is ON. You can revoke it at any time with offgrid neighborhood-watch disable."}


def disable(workspace: Any) -> Dict[str, Any]:
    data = _load(workspace)
    data["enabled"] = False
    data["revoked_at"] = now_iso()
    _save(workspace, data)
    return {
        "ok": True,
        "enabled": False,
        "message": "Neighborhood Watch sharing is OFF. No future bulletins will be built. Saved local patterns were not deleted.",
    }


def _bucket_key(moment: datetime, hours: int = 6) -> str:
    hour = (moment.hour // hours) * hours
    return moment.strftime("%Y-%m-%dT") + f"{hour:02d}:00Z"


def ingest_alerts(workspace: Any, alerts: Sequence[Mapping[str, Any]], *, now: Optional[datetime] = None) -> Dict[str, Any]:
    data = _load(workspace)
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    added = 0
    for alert in alerts:
        if not isinstance(alert, Mapping):
            raise WatchError("each alert must be an object with key and severity")
        _no_media(alert, "alert")
        raw_key = str(alert.get("key") or alert.get("name") or "unknown-alert").strip().lower()
        key = raw_key if raw_key in SHAREABLE_KEYS else SAFE_FALLBACK_KEY
        severity = str(alert.get("severity") or "warning").strip().lower()
        if severity not in SEVERITIES:
            raise WatchError("alert severity must be info, warning, or critical")
        at = alert.get("at")
        when = parse_datetime(at, "alert time") if at else moment
        bucket = _bucket_key(when)
        compound = f"{bucket}|{key}|{severity}"
        current = data["buckets"].get(compound)
        if isinstance(current, Mapping):
            data["buckets"][compound] = {"bucket": bucket, "key": key, "severity": severity, "count": int(current.get("count") or 0) + 1}
        else:
            data["buckets"][compound] = {"bucket": bucket, "key": key, "severity": severity, "count": 1}
        added += 1
    _save(workspace, data)
    return {"ok": True, "alerts_counted": added, "bucket_count": len(data["buckets"]), "note": "Only alert keys, severities, and counts were stored. Raw text and media were not saved."}


def build_bulletin(workspace: Any, *, now: Optional[datetime] = None, hours: int = 24) -> Dict[str, Any]:
    data = _load(workspace)
    if not data["enabled"]:
        raise WatchError("Sharing is OFF. Enable it with explicit consent first: offgrid neighborhood-watch enable AREA --consent")
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    window = max(6, min(int(hours), 168))
    current_start = moment - timedelta(hours=window)
    previous_start = current_start - timedelta(hours=window)
    current: Dict[str, Dict[str, int]] = {}
    previous: Dict[str, Dict[str, int]] = {}
    for item in data["buckets"].values():
        if not isinstance(item, Mapping):
            continue
        try:
            when = datetime.fromisoformat(str(item.get("bucket", "")).replace("Z", "+00:00"))
        except ValueError:
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        target = current if current_start <= when <= moment else previous if previous_start <= when < current_start else None
        if target is None:
            continue
        key = str(item.get("key", ""))
        severity = str(item.get("severity", "warning"))
        slot = target.setdefault(key, {"info": 0, "warning": 0, "critical": 0, "total": 0})
        slot[severity] = slot.get(severity, 0) + int(item.get("count") or 0)
        slot["total"] += int(item.get("count") or 0)
    patterns = []
    for key in sorted(set(current) | set(previous)):
        now_counts = current.get(key, {"info": 0, "warning": 0, "critical": 0, "total": 0})
        before_total = previous.get(key, {}).get("total", 0)
        if before_total == 0 and now_counts["total"] > 0:
            trend = "new"
        elif now_counts["total"] > before_total:
            trend = "more"
        elif now_counts["total"] < before_total:
            trend = "fewer"
        else:
            trend = "same"
        patterns.append(
            {
                "key": key,
                "info": now_counts["info"],
                "warning": now_counts["warning"],
                "critical": now_counts["critical"],
                "total": now_counts["total"],
                "trend": trend,
            }
        )
    patterns = patterns[:20]
    bulletin = {
        "schema": BULLETIN_SCHEMA,
        "neighborhood": data["neighborhood"],
        "window_hours": window,
        "window_start": current_start.replace(minute=0, second=0, microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window_end": moment.replace(minute=0, second=0, microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "patterns": patterns,
        "contains_camera_data": False,
        "opt_in": True,
        "policy": "Alert patterns only. No camera feeds. No raw alert text. No personal details.",
        "never_share": list(NEVER_SHARE),
        "safety_line": safety_cards.get_card("community_watch")["stop_line"],
    }
    _no_media(bulletin, "bulletin")
    return bulletin


def format_bulletin(bulletin: Mapping[str, Any]) -> List[str]:
    lines = [
        f"Neighborhood Watch pattern bulletin: {bulletin['neighborhood']}",
        f"  Window: last {bulletin['window_hours']} hour(s), ending {bulletin['window_end']}",
        f"  {bulletin['policy']}",
    ]
    if not bulletin["patterns"]:
        lines.append("  No alert patterns in this window.")
    for item in bulletin["patterns"]:
        lines.append(
            f"  - {item['key']}: {item['total']} alert(s) "
            f"(critical {item['critical']}, warning {item['warning']}, info {item['info']}); trend: {item['trend']}"
        )
    lines.append("  Camera feeds: never shared (contains_camera_data: false).")
    lines.append(f"  {bulletin['safety_line']}")
    return lines


def receive_bulletin(workspace: Any, payload: Any) -> Dict[str, Any]:
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            raise WatchError("bulletin must be JSON") from None
    if not isinstance(payload, Mapping):
        raise WatchError("bulletin must be a JSON object")
    _no_media(payload, "received bulletin")
    if payload.get("schema") != BULLETIN_SCHEMA:
        raise WatchError("bulletin schema is not " + BULLETIN_SCHEMA)
    if payload.get("contains_camera_data") is not False:
        raise WatchError("bulletin must state contains_camera_data: false")
    neighborhood = clean_text(payload.get("neighborhood"), 60, "neighborhood", required=True)
    raw_patterns = payload.get("patterns")
    if not isinstance(raw_patterns, list):
        raise WatchError("bulletin patterns must be a list")
    patterns = []
    for item in raw_patterns[:20]:
        if not isinstance(item, Mapping):
            raise WatchError("each pattern must be an object")
        raw_key = str(item.get("key") or "").strip().lower()
        key = raw_key if raw_key in SHAREABLE_KEYS else SAFE_FALLBACK_KEY
        entry = {"key": key}
        for field in ("info", "warning", "critical", "total"):
            try:
                value = int(item.get(field) or 0)
            except (TypeError, ValueError):
                raise WatchError(f"pattern {field} must be a whole number") from None
            if value < 0 or value > 100000:
                raise WatchError(f"pattern {field} is out of range")
            entry[field] = value
        entry["trend"] = str(item.get("trend") or "same")[:12]
        patterns.append(entry)
    data = _load(workspace)
    received = {"received_at": now_iso(), "neighborhood": neighborhood, "window_hours": int(payload.get("window_hours") or 24), "window_end": str(payload.get("window_end") or "")[:30], "patterns": patterns}
    data["received"] = data["received"] + [received]
    _save(workspace, data)
    return {"ok": True, "received_count": len(data["received"]), "patterns": patterns, "note": "Saved locally without a sender identity."}


def summary(workspace: Any) -> Dict[str, Any]:
    data = _load(workspace)
    totals: Dict[str, Dict[str, int]] = {}
    for item in data["received"]:
        for pattern in item.get("patterns") or []:
            slot = totals.setdefault(pattern["key"], {"info": 0, "warning": 0, "critical": 0, "total": 0})
            for field in ("info", "warning", "critical", "total"):
                slot[field] += int(pattern.get(field) or 0)
    return {
        "schema": SCHEMA,
        "enabled": data["enabled"],
        "neighborhood": data["neighborhood"],
        "neighbor_patterns": [
            {"key": key, **values} for key, values in sorted(totals.items())
        ],
        "received_bulletins": len(data["received"]),
        "note": "Neighbor patterns are counts people chose to share. They are not confirmed reports.",
        "safety": safety_cards.get_card("community_watch"),
    }


def format_summary(report: Mapping[str, Any]) -> List[str]:
    lines = [
        f"Neighborhood Watch summary: {'ON' if report['enabled'] else 'OFF'}",
        f"  Received neighbor bulletins: {report['received_bulletins']}",
    ]
    for item in report["neighbor_patterns"]:
        lines.append(f"  - {item['key']}: {item['total']} pattern alert(s) reported by neighbors")
    if not report["neighbor_patterns"]:
        lines.append("  No neighbor pattern reports saved yet.")
    lines.append(f"  {report['note']}")
    lines.extend(safety_cards.format_card(report["safety"]))
    return lines
