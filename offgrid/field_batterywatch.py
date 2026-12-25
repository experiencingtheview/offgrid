"""Battery Fire Watch: owner thermal readings and emergency stop lines.

OffGrid has no temperature sensor, charger control or fire suppression.  The
owner enters battery pack temperatures and warning events.  The tool tracks
the trend and flags an owner-entered temperature limit or any hot, smoking,
hissing, swelling or odor event.

Honest limits
-------------
* A normal-looking reading does not prove a battery is safe.  A damaged or
  recalled battery can fail without a high reading.
* OffGrid sets no temperature threshold of its own.  A limit is used only
  when the owner enters one from the maker or a qualified source.
* Never touch, move or try to cool a hot, swollen, hissing or smoking battery.
  Get everyone out and call local emergency services.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .field_p5common import (
    clean,
    fail,
    finite_number,
    load_state,
    log_event,
    new_id,
    print_json,
    safety_block,
    safety_lines,
    save_state,
    stamp,
)
from .field_sources import source_records

STATE_FILENAME = "batterywatch.json"
SCHEMA_VERSION = 1
MAX_PACKS = 60
MAX_READINGS = 1000
MAX_NAME = 120
MAX_LOCATION = 150
MAX_NOTE = 500

CHEMISTRIES: Tuple[str, ...] = ("li-ion", "lead-acid", "other")
EVENTS: Tuple[str, ...] = ("none", "hot", "smoke", "hissing", "swelling", "odor")

SOURCE_IDS: Tuple[str, ...] = (
    "epa-battery-tip-sheet",
    "epa-liion-faq",
    "epa-liion-storage",
    "usfa-smoke-alarms",
    "redcross-generator-safety",
)

LIMITS = (
    "OffGrid has no temperature sensor and does not control charging or "
    "cooling. Readings and events are owner-entered. A normal reading does "
    "not prove a battery is safe. OffGrid sets no temperature limit; it uses "
    "only an owner-entered limit from the maker or a qualified source. An "
    "owner limit is not a fire alarm. Data stays local."
)

PRIVACY_NOTE = (
    "Battery packs and thermal readings stay on this machine. No account, "
    "cloud service, telemetry or remote monitoring is used."
)

SAFETY = safety_block(
    "battery_thermal_failure",
    why=(
        "A failing lithium-ion or other battery can release heat, toxic gas "
        "and flammable vapor, then catch fire or explode. A hot, swollen, "
        "hissing, smoking or odorous battery may be in thermal runaway. "
        "Damaged batteries need careful handling and escalation."
    ),
    recognize=(
        "A pack that is hot to the touch, swollen or bulging; hissing, "
        "popping, cracking or a sweet or chemical odor; smoke or vapor; "
        "discoloration, melting or scorch marks; a charger that will not stop "
        "or a pack that will not cool; a recalled or damaged battery."
    ),
    safe_procedure=(
        "Do not touch, move, squeeze or cover a hot, swollen, hissing or "
        "smoking battery. Do not use water on electrical or battery fire. Get "
        "everyone away from the pack, close the door if you can do so safely, "
        "and call local emergency services from a safe place. For a small "
        "battery that is damaged or swollen but not hot, smoking or hissing, "
        "follow maker and EPA handling guidance: stop using it, keep it away "
        "from flammable material and take it to a battery recycler or "
        "household hazardous waste point. Store good batteries in a "
        "climate-controlled, ventilated space, away from exits and flammable "
        "items. Install working smoke alarms."
    ),
    stop_and_get_help=(
        "If a battery is hot, swollen, hissing, smoking, leaking or burning, "
        "get everyone out and call local emergency services. Do not re-enter "
        "or move the battery. If you feel dizzy, confused or short of breath, "
        "get fresh air and call emergency services."
    ),
    source_ids=SOURCE_IDS,
)


class BatteryWatchError(ValueError):
    """A plain-language battery watch input problem."""


class BatteryWatchRefused(BatteryWatchError):
    """An owner action was refused to keep the record bounded."""


def _chem(value: Any) -> str:
    text = clean(value, 20).lower()
    if text not in CHEMISTRIES:
        raise BatteryWatchError("chemistry must be one of: " + ", ".join(CHEMISTRIES))
    return text


def _event(value: Any) -> str:
    text = clean(value, 20).lower().replace("-", "_").replace(" ", "_")
    if text not in EVENTS:
        raise BatteryWatchError("event must be one of: " + ", ".join(EVENTS))
    return text


class BatteryFireWatch:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _load(self) -> Dict[str, Any]:
        state = load_state(self.root, STATE_FILENAME, {})
        if state.get("version") != SCHEMA_VERSION:
            return {"version": SCHEMA_VERSION, "packs": [], "readings": []}
        return {
            "version": SCHEMA_VERSION,
            "packs": [dict(row) for row in state.get("packs", []) if isinstance(row, dict)]
            if isinstance(state.get("packs"), list)
            else [],
            "readings": [dict(row) for row in state.get("readings", []) if isinstance(row, dict)]
            if isinstance(state.get("readings"), list)
            else [],
        }

    def _save(self, state: Dict[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, state, error_cls=BatteryWatchError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "battery-watch", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def add_pack(
        self,
        name: Any,
        *,
        chemistry: Any = "li-ion",
        location: Any = "",
        limit_c: Any = None,
        note: Any = "",
    ) -> Dict[str, Any]:
        clean_name = clean(name, MAX_NAME)
        if not clean_name:
            raise BatteryWatchError("pack name cannot be empty")
        chem = _chem(chemistry)
        limit: Optional[float] = None
        if limit_c not in (None, ""):
            limit = finite_number(limit_c, "limit-c", error_cls=BatteryWatchError)
            if limit < -100 or limit > 300:
                raise BatteryWatchError("limit-c is outside a plausible battery temperature range")
        state = self._load()
        if len(state["packs"]) >= MAX_PACKS:
            raise BatteryWatchRefused("pack list is full; no packs were deleted")
        pack = {
            "id": new_id("pack", [row.get("id") for row in state["packs"]]),
            "name": clean_name,
            "chemistry": chem,
            "location": clean(location, MAX_LOCATION),
            "limit_c": limit,
            "note": clean(note, MAX_NOTE),
            "created_at": self._now(),
        }
        state["packs"].append(pack)
        self._save(state)
        self._log("action", "Battery pack added", clean_name, pack_id=pack["id"])
        return {"ok": True, "pack": pack, "limits": LIMITS}

    def _find_pack(self, state: Mapping[str, Any], pack_id: Any) -> Dict[str, Any]:
        ident = clean(pack_id, 60)
        for row in state["packs"]:
            if row.get("id") == ident:
                return row
        raise BatteryWatchError("pack not found: " + (ident or "(missing)"))

    def add_reading(
        self,
        pack_id: Any,
        temp_c: Any,
        *,
        event: Any = "none",
        note: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        pack = self._find_pack(state, pack_id)
        temp = finite_number(temp_c, "temp-c", error_cls=BatteryWatchError)
        if temp < -100 or temp > 300:
            raise BatteryWatchError("temp-c must be between -100 and 300 Celsius")
        ev = _event(event)
        readings = [row for row in state["readings"] if row.get("pack_id") == pack["id"]]
        if len(state["readings"]) >= MAX_READINGS:
            raise BatteryWatchRefused("reading list is full; no readings were deleted")
        previous = readings[-1] if readings else None
        delta = round(temp - float(previous["temp_c"]), 2) if previous else None
        alerts: List[Dict[str, Any]] = []
        if ev != "none":
            alerts.append(
                {
                    "type": "battery_failure_event",
                    "level": "critical",
                    "message": "Battery failure sign recorded: " + ev,
                    "stop_and_get_help": SAFETY["stop_and_get_help"],
                    "safety": dict(SAFETY),
                }
            )
        limit = pack.get("limit_c")
        if limit is not None and temp >= float(limit):
            alerts.append(
                {
                    "type": "owner_temp_limit_reached",
                    "level": "critical",
                    "message": (
                        f"Reading {temp:g} C reached the owner-entered limit of "
                        f"{float(limit):g} C. This is not a fire alarm."
                    ),
                    "stop_and_get_help": SAFETY["stop_and_get_help"],
                    "safety": dict(SAFETY),
                }
            )
        reading = {
            "id": new_id("temp", [row.get("id") for row in state["readings"]]),
            "pack_id": pack["id"],
            "at": self._now(),
            "temp_c": round(temp, 2),
            "delta_c": delta,
            "event": ev,
            "note": clean(note, MAX_NOTE),
            "alerts": [{"type": a["type"], "level": a["level"], "message": a["message"]} for a in alerts],
        }
        state["readings"].append(reading)
        self._save(state)
        self._log(
            "alert" if alerts else "observation",
            "Battery thermal reading recorded",
            f"{pack['name']}: {temp:g} C event={ev}",
            pack_id=pack["id"],
            alerts=len(alerts),
        )
        return {
            "ok": True,
            "reading": reading,
            "pack": self._pack_view(pack, state),
            "alerts": alerts,
            "limits": LIMITS,
        }

    @staticmethod
    def _acknowledged_count(pack: Mapping[str, Any]) -> int:
        try:
            return max(0, int(pack.get("alerts_acknowledged_count") or 0))
        except (TypeError, ValueError):
            return 0

    def _pack_view(self, pack: Mapping[str, Any], state: Mapping[str, Any]) -> Dict[str, Any]:
        readings = [row for row in state.get("readings", []) if row.get("pack_id") == pack.get("id")]
        latest = readings[-1] if readings else None
        recent = readings[-20:]
        acked = self._acknowledged_count(pack)
        unresolved = [row for row in readings[acked:] if row.get("alerts")]
        return {
            "id": pack.get("id"),
            "name": pack.get("name"),
            "chemistry": pack.get("chemistry"),
            "location": pack.get("location", ""),
            "limit_c": pack.get("limit_c"),
            "note": pack.get("note", ""),
            "created_at": pack.get("created_at", ""),
            "reading_count": len(readings),
            "latest": latest,
            "recent_temps": [row.get("temp_c") for row in recent],
            "unresolved_alert_count": sum(len(row.get("alerts") or []) for row in unresolved),
            "has_critical": bool(unresolved),
        }

    def acknowledge(self, pack_id: Any) -> Dict[str, Any]:
        """Acknowledge current alerts for one pack so a later normal reading clears the flag."""
        state = self._load()
        pack = self._find_pack(state, pack_id)
        readings = [row for row in state["readings"] if row.get("pack_id") == pack["id"]]
        cleared = sum(
            len(row.get("alerts") or [])
            for row in readings[self._acknowledged_count(pack):]
            if row.get("alerts")
        )
        pack["alerts_acknowledged_count"] = len(readings)
        pack["acknowledged_at"] = self._now()
        self._save(state)
        self._log("decision", "Battery watch alerts acknowledged", pack["name"], cleared=cleared)
        return {
            "ok": True,
            "pack": self._pack_view(pack, state),
            "cleared_alert_count": cleared,
            "message": "Alerts acknowledged. The pack stays in the log and new alerts still trigger.",
        }

    def list_packs(self) -> List[Dict[str, Any]]:
        state = self._load()
        return [self._pack_view(pack, state) for pack in state["packs"]]

    def history(self, pack_id: Any) -> List[Dict[str, Any]]:
        state = self._load()
        pack = self._find_pack(state, pack_id)
        return [dict(row) for row in state["readings"] if row.get("pack_id") == pack["id"]]

    def status(self) -> Dict[str, Any]:
        packs = self.list_packs()
        return {
            "ok": True,
            "pack_count": len(packs),
            "critical_count": sum(1 for row in packs if row.get("has_critical")),
            "packs": packs,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = ["Battery Fire Watch", f"Packs: {data.get('pack_count', 0)}"]
        for row in data.get("packs") or []:
            latest = row.get("latest") or {}
            limit = row.get("limit_c")
            limit_text = f"{float(limit):g} C" if limit is not None else "not set"
            lines.append(
                f"- {row['id']}  {row['name']}  {row['chemistry']}  latest={latest.get('temp_c', 'none')} C  "
                f"owner limit={limit_text}"
                + ("  STOP AND GET HELP" if row.get("has_critical") else "")
            )
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=["pack-add", "pack-list", "reading-add", "acknowledge", "history", "status", "safety", "sources"],
        help="pack-add, pack-list, reading-add, acknowledge, history, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="pack name or id")
    parser.add_argument("--pack", default="", help="pack id")
    parser.add_argument("--name", default="", help="pack-add: battery pack name")
    parser.add_argument("--chemistry", default="li-ion", help="pack-add: " + ", ".join(CHEMISTRIES))
    parser.add_argument("--location", default="", help="pack-add: pack location")
    parser.add_argument("--limit-c", dest="limit_c", default="", help="pack-add: owner-entered temperature limit in Celsius")
    parser.add_argument("--temp-c", dest="temp_c", default="", help="reading-add: temperature in Celsius")
    parser.add_argument("--event", default="none", help="reading-add: " + ", ".join(EVENTS))
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    watch = BatteryFireWatch(workspace)
    try:
        if action == "pack-add":
            result = watch.add_pack(
                str(getattr(args, "name", "") or "").strip() or value,
                chemistry=getattr(args, "chemistry", "li-ion"),
                location=getattr(args, "location", ""),
                limit_c=getattr(args, "limit_c", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                pack = result["pack"]
                print(f"Added {pack['id']}  {pack['name']}  {pack['chemistry']}")
                print(LIMITS)
            return 0
        if action == "pack-list":
            rows = watch.list_packs()
            if as_json:
                print_json({"ok": True, "packs": rows})
            elif not rows:
                print("No battery packs are saved yet.")
            else:
                for row in rows:
                    latest = row.get("latest") or {}
                    print(f"{row['id']}  {row['name']}  {row['chemistry']}  latest={latest.get('temp_c', 'none')} C")
            return 0
        if action == "reading-add":
            ident = str(getattr(args, "pack", "") or "").strip() or value
            result = watch.add_reading(
                ident,
                getattr(args, "temp_c", ""),
                event=getattr(args, "event", "none"),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                reading = result["reading"]
                print(
                    f"Pack {result['pack']['name']}  {reading['temp_c']} C  "
                    f"delta={reading['delta_c']}  event={reading['event']}"
                )
                for alert in result.get("alerts") or []:
                    print(f"{str(alert.get('level', '')).upper()}: {alert.get('message', '')}")
                    print("Stop: " + str(alert.get("stop_and_get_help", "")))
            return 1 if result.get("alerts") else 0
        if action == "acknowledge":
            ident = str(getattr(args, "pack", "") or "").strip() or value
            result = watch.acknowledge(ident)
            if as_json:
                print_json(result)
            else:
                print(result["message"] + f" Cleared {result['cleared_alert_count']} alert(s).")
            return 0
        if action == "history":
            ident = str(getattr(args, "pack", "") or "").strip() or value
            rows = watch.history(ident)
            if as_json:
                print_json({"ok": True, "readings": rows})
            elif not rows:
                print("No readings are saved for that pack.")
            else:
                for row in rows:
                    print(f"{row['at']}  {row['temp_c']} C  delta={row.get('delta_c')}  event={row.get('event')}")
            return 0
        if action == "status":
            data = watch.status()
            if as_json:
                print_json(data)
            else:
                print(watch.format_status(data))
            return 0
        if action == "safety":
            block = watch.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            rows = watch.sources()
            if as_json:
                print_json({"ok": True, "sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Battery Fire Watch could not finish", "unknown action", as_json)
        return 2
    except BatteryWatchError as exc:
        fail(
            "Battery Fire Watch could not finish",
            str(exc),
            as_json,
            refused=isinstance(exc, BatteryWatchRefused),
        )
        return 1 if isinstance(exc, BatteryWatchRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Battery Fire Watch could not finish", str(exc), as_json)
        return 2


__all__ = [
    "BatteryFireWatch",
    "BatteryWatchError",
    "BatteryWatchRefused",
    "CHEMISTRIES",
    "EVENTS",
    "LIMITS",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "add_arguments",
    "handle_cli",
]
