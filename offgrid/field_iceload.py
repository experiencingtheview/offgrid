"""Ice & Snow Load Monitor: owner roof snow observations and stop lines.

Honest limits
-------------
* OffGrid has no roof sensor, weather feed or structural calculator.  Readings
  are owner-entered observations.
* Snow load is estimated only from an owner-entered snow water equivalent:
  1 inch of water weighs 5.2 pounds per square foot (NWS).  Melt a core sample
  indoors to measure water equivalent.  Roof shape, drifting and ice change
  the real load, so this is an estimate, never an engineering judgment.
* OffGrid does not know any roof's safe capacity.  A limit is used only when
  the owner enters one from a qualified source (for example a truss or
  structural document).  Without a limit, no pass/fail claim is made.
* Never climb a snowy, icy or damaged roof.  Use a roof rake from the ground
  only when it is safe.  Call a qualified roofer or emergency services for
  sagging, cracks, collapse signs, downed lines or injury.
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

STATE_FILENAME = "iceload.json"
SCHEMA_VERSION = 1
MAX_SITES = 50
MAX_READINGS = 500
MAX_NAME = 120
MAX_NOTE = 500
WATER_PSF_PER_INCH = 5.2

SIGNS = (
    "sagging",
    "cracks",
    "sticking_doors",
    "creaking",
    "leak",
    "ice_dam",
    "icicles",
)

SOURCE_IDS: Tuple[str, ...] = (
    "nws-snowloads",
    "nws-snow",
    "nws-ice-dams",
    "nws-shoveling",
    "nws-cold",
    "osha-ladders-1910-23",
    "osha-fall-protection-1910-28",
)

LIMITS = (
    "OffGrid has no roof sensor and cannot judge structural safety. Snow load "
    "is estimated only from owner-entered water equivalent using NWS guidance "
    "(5.2 lb per square foot per inch of water). A roof capacity is used only "
    "when the owner enters one. Never climb a snowy, icy or damaged roof. "
    "Consult a qualified roofer or engineer for roof capacity and repairs. "
    "Open alerts stay on the site until ice-load acknowledge; a later plain "
    "reading does not clear a recorded warning sign."
)

PRIVACY_NOTE = (
    "Roof sites and readings stay on this machine. No account, cloud service, "
    "telemetry or automatic weather data is used."
)


class IceLoadError(ValueError):
    """A plain-language ice-load input problem."""


class IceLoadRefused(IceLoadError):
    """An owner action was refused to keep the record safe."""


SAFETY = safety_block(
    "roof_snow_ice",
    why=(
        "Heavy snow can collapse a roof and knock down trees and power lines. "
        "Ice dams can push water under shingles and into ceilings and walls. "
        "Falling ice, roof work at height and heavy shoveling can cause falls, "
        "head injuries, back injuries and heart attacks."
    ),
    recognize=(
        "A sagging or bowed roof or ceiling; new cracks; doors or windows that "
        "stick; creaking or cracking sounds; water stains or an active leak; "
        "ice dams or icicles at the roof edge; snow sliding off the roof; "
        "downed or sagging power lines; feeling exhausted or chest pain while "
        "shoveling."
    ),
    safe_procedure=(
        "Stay off snowy, icy and damaged roofs. Use binoculars or look from "
        "the ground or attic. Measure snow water equivalent by melting a core "
        "sample indoors. Remove snow only from the ground with a long-handled "
        "roof rake when it is safe, away from fallen or low power lines. Keep "
        "gutters and downspouts clear of snow and icicles from the ground. "
        "Shovel small amounts, take breaks, stay hydrated and stop if "
        "exhausted. Keep people out from under icicles and snow overhangs."
    ),
    stop_and_get_help=(
        "If the roof or ceiling sags, cracks, sticks or feels unsafe, keep "
        "everyone out of the room and call a qualified roofer or engineer. "
        "Call local emergency services for a collapse, a downed power line, "
        "falling ice injury, chest pain, trouble breathing or any injury."
    ),
    source_ids=SOURCE_IDS,
)


def _signs(value: Any) -> List[str]:
    found: List[str] = []
    for raw in str(value or "").replace(";", ",").split(","):
        key = clean(raw, 40).lower().replace("-", "_").replace(" ", "_")
        if not key:
            continue
        if key not in SIGNS:
            raise IceLoadError("unknown sign: " + key + ". Use: " + ", ".join(SIGNS))
        if key not in found:
            found.append(key)
    return found


class IceLoadMonitor:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _load(self) -> Dict[str, Any]:
        state = load_state(self.root, STATE_FILENAME, {})
        if state.get("version") != SCHEMA_VERSION:
            return {"version": SCHEMA_VERSION, "sites": []}
        sites = state.get("sites")
        return {
            "version": SCHEMA_VERSION,
            "sites": [dict(row) for row in sites if isinstance(row, dict)]
            if isinstance(sites, list)
            else [],
        }

    def _save(self, state: Dict[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, state, error_cls=IceLoadError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "ice-load", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def add_site(
        self,
        name: Any,
        *,
        limit_psf: Any = None,
        area_sqft: Any = None,
        note: Any = "",
    ) -> Dict[str, Any]:
        clean_name = clean(name, MAX_NAME)
        if not clean_name:
            raise IceLoadError("site name cannot be empty")
        state = self._load()
        if len(state["sites"]) >= MAX_SITES:
            raise IceLoadRefused("site list is full; no sites were deleted")
        limit: Optional[float] = None
        if limit_psf not in (None, ""):
            limit = finite_number(limit_psf, "limit-psf", error_cls=IceLoadError)
            if limit <= 0:
                raise IceLoadError("limit-psf must be greater than zero")
        area: Optional[float] = None
        if area_sqft not in (None, ""):
            area = finite_number(area_sqft, "area-sqft", error_cls=IceLoadError)
            if area <= 0:
                raise IceLoadError("area-sqft must be greater than zero")
        site = {
            "id": new_id("site", [row.get("id") for row in state["sites"]]),
            "name": clean_name,
            "limit_psf": limit,
            "area_sqft": area,
            "note": clean(note, MAX_NOTE),
            "created_at": self._now(),
            "readings": [],
        }
        state["sites"].append(site)
        self._save(state)
        self._log("action", "Snow load site added", clean_name, site_id=site["id"])
        return {"ok": True, "site": self._site_view(site), "limits": LIMITS}

    def _find(self, state: Mapping[str, Any], site_id: Any) -> Dict[str, Any]:
        ident = clean(site_id, 60)
        for site in state["sites"]:
            if site.get("id") == ident:
                return site
        raise IceLoadError("site not found: " + (ident or "(missing)"))

    def add_reading(
        self,
        site_id: Any,
        water_inches: Any,
        *,
        depth_inches: Any = None,
        signs: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        site = self._find(state, site_id)
        readings = site.setdefault("readings", [])
        if len(readings) >= MAX_READINGS:
            raise IceLoadRefused("reading list is full for this site; no readings were deleted")
        water = finite_number(water_inches, "water-inches", error_cls=IceLoadError)
        if water <= 0 or water > 1000:
            raise IceLoadError("water-inches must be greater than 0 and at most 1000")
        depth: Optional[float] = None
        if depth_inches not in (None, ""):
            depth = finite_number(depth_inches, "depth-inches", error_cls=IceLoadError)
            if depth <= 0:
                raise IceLoadError("depth-inches must be greater than zero")
        found_signs = _signs(signs)
        estimate = round(water * WATER_PSF_PER_INCH, 1)
        limit = site.get("limit_psf")
        alerts: List[Dict[str, Any]] = []
        structural = [s for s in found_signs if s in ("sagging", "cracks", "sticking_doors", "creaking", "leak")]
        edge = [s for s in found_signs if s in ("ice_dam", "icicles")]
        if structural:
            alerts.append(
                {
                    "type": "structural_warning",
                    "level": "critical",
                    "message": "Roof warning sign recorded: " + ", ".join(structural),
                    "stop_and_get_help": SAFETY["stop_and_get_help"],
                    "safety": dict(SAFETY),
                }
            )
        if edge:
            alerts.append(
                {
                    "type": "ice_edge_warning",
                    "level": "warning",
                    "message": "Ice dam or icicle sign recorded: " + ", ".join(edge),
                    "stop_and_get_help": "Keep people away from falling ice and call a qualified roofer for ice dam damage.",
                    "safety": dict(SAFETY),
                }
            )
        if limit is not None and estimate >= float(limit):
            alerts.append(
                {
                    "type": "owner_limit_reached",
                    "level": "critical",
                    "message": (
                        f"Estimated load {estimate} lb/sq ft reached the owner-entered "
                        f"limit of {float(limit):g} lb/sq ft."
                    ),
                    "stop_and_get_help": SAFETY["stop_and_get_help"],
                    "safety": dict(SAFETY),
                }
            )
        reading = {
            "id": new_id("read", [row.get("id") for row in readings]),
            "at": self._now(),
            "water_inches": round(water, 2),
            "depth_inches": round(depth, 2) if depth is not None else None,
            "estimated_psf": estimate,
            "signs": found_signs,
            "note": clean(note, MAX_NOTE),
            "alerts": [{"type": a["type"], "level": a["level"], "message": a["message"]} for a in alerts],
        }
        readings.append(reading)
        self._save(state)
        self._log(
            "alert" if alerts else "observation",
            "Snow load reading recorded",
            f"{site['name']}: {estimate} lb/sq ft estimated",
            site_id=site["id"],
            alerts=len(alerts),
        )
        return {
            "ok": True,
            "reading": reading,
            "site": self._site_view(site),
            "alerts": alerts,
            "limit_known": limit is not None,
            "note": (
                "Estimate only. It uses the NWS relation of 5.2 lb per square foot "
                "per inch of water equivalent. Drift, ice and roof shape can make "
                "the real load different."
            ),
            "limits": LIMITS,
        }

    def _site_view(self, site: Mapping[str, Any]) -> Dict[str, Any]:
        readings = list(site.get("readings") or [])
        latest = readings[-1] if readings else None
        limit = site.get("limit_psf")
        latest_alerts = list(latest.get("alerts") or []) if isinstance(latest, Mapping) else []
        acked = self._acknowledged_count(site, len(readings))
        unresolved: List[Dict[str, Any]] = []
        for row in readings[acked:]:
            for alert in row.get("alerts") or []:
                if not isinstance(alert, Mapping):
                    continue
                unresolved.append(
                    {
                        "reading_id": row.get("id"),
                        "at": row.get("at"),
                        "type": alert.get("type"),
                        "level": alert.get("level"),
                        "message": alert.get("message"),
                    }
                )
        return {
            "id": site.get("id"),
            "name": site.get("name"),
            "limit_psf": limit,
            "area_sqft": site.get("area_sqft"),
            "note": site.get("note", ""),
            "created_at": site.get("created_at", ""),
            "reading_count": len(readings),
            "latest": latest,
            "latest_alert_count": len(latest_alerts),
            "unresolved_alert_count": len(unresolved),
            "unresolved_alerts": unresolved,
            "has_critical": any(a.get("level") == "critical" for a in unresolved),
            "limit_known": limit is not None,
        }

    @staticmethod
    def _acknowledged_count(site: Mapping[str, Any], reading_count: int) -> int:
        try:
            acked = int(site.get("alerts_acknowledged_count") or 0)
        except (TypeError, ValueError):
            acked = 0
        return max(0, min(reading_count, acked))

    def acknowledge(self, site_id: Any) -> Dict[str, Any]:
        """Acknowledge open alerts on one site so a later normal reading does not hide them."""
        state = self._load()
        site = self._find(state, site_id)
        readings = list(site.get("readings") or [])
        acked = self._acknowledged_count(site, len(readings))
        cleared = sum(
            len(row.get("alerts") or []) for row in readings[acked:] if row.get("alerts")
        )
        site["alerts_acknowledged_count"] = len(readings)
        site["acknowledged_at"] = self._now()
        self._save(state)
        self._log("decision", "Snow load alerts acknowledged", site["name"], cleared=cleared)
        return {
            "ok": True,
            "site": self._site_view(site),
            "cleared_alert_count": cleared,
            "message": "Alerts acknowledged. The readings stay in the log and new alerts still trigger.",
        }

    def list_sites(self) -> List[Dict[str, Any]]:
        state = self._load()
        return [self._site_view(site) for site in state["sites"]]

    def show(self, site_id: Any) -> Dict[str, Any]:
        state = self._load()
        site = self._find(state, site_id)
        return self._site_view(site)

    def status(self) -> Dict[str, Any]:
        sites = self.list_sites()
        return {
            "ok": True,
            "site_count": len(sites),
            "sites": sites,
            "critical_count": sum(1 for site in sites if site.get("has_critical")),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_site(self, site: Mapping[str, Any]) -> str:
        limit = site.get("limit_psf")
        limit_text = f"{float(limit):g} lb/sq ft (owner-entered)" if limit is not None else "not entered"
        lines = [
            f"Site {site.get('id')}  {site.get('name')}",
            f"Roof limit: {limit_text}",
            f"Readings: {site.get('reading_count', 0)}",
        ]
        latest = site.get("latest")
        if isinstance(latest, Mapping):
            lines.append(
                f"Latest: {latest.get('at')}  water {latest.get('water_inches')} in  "
                f"estimated {latest.get('estimated_psf')} lb/sq ft"
            )
            if latest.get("signs"):
                lines.append("Signs: " + ", ".join(str(s) for s in latest["signs"]))
        else:
            lines.append("No readings yet.")
        unresolved = site.get("unresolved_alerts") or []
        if unresolved:
            lines.append(f"Open alerts: {len(unresolved)}")
            for alert in unresolved:
                lines.append(f"{str(alert.get('level', '')).upper()}: {alert.get('message', '')}")
                if alert.get("level") == "critical":
                    lines.append("Stop and get help: " + SAFETY["stop_and_get_help"])
        return "\n".join(lines)

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = ["Ice & Snow Load Monitor", f"Sites: {data.get('site_count', 0)}"]
        for site in data.get("sites") or []:
            latest = site.get("latest") or {}
            lines.append(
                f"- {site.get('id')}  {site.get('name')}  readings={site.get('reading_count', 0)}  "
                f"latest={latest.get('estimated_psf', 'none')} lb/sq ft  "
                f"open alerts={site.get('unresolved_alert_count', 0)}"
                + ("  STOP AND GET HELP" if site.get("has_critical") else "")
            )
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=["site-add", "reading-add", "acknowledge", "list", "show", "status", "safety", "sources"],
        help="site-add, reading-add, acknowledge, list, show, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="site name or id")
    parser.add_argument("--site", default="", help="site id")
    parser.add_argument("--name", default="", help="site-add: roof or building name")
    parser.add_argument("--limit-psf", dest="limit_psf", default="", help="site-add: owner-entered roof load limit in lb/sq ft")
    parser.add_argument("--area-sqft", dest="area_sqft", default="", help="site-add: roof area in square feet (optional)")
    parser.add_argument("--water-inches", dest="water_inches", default="", help="reading-add: melted snow water equivalent in inches")
    parser.add_argument("--depth-inches", dest="depth_inches", default="", help="reading-add: snow depth in inches (optional)")
    parser.add_argument("--signs", default="", help="reading-add: comma-separated signs: " + ", ".join(SIGNS))
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    monitor = IceLoadMonitor(workspace)
    try:
        if action == "site-add":
            result = monitor.add_site(
                str(getattr(args, "name", "") or "").strip() or value,
                limit_psf=getattr(args, "limit_psf", ""),
                area_sqft=getattr(args, "area_sqft", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                print(monitor.format_site(result["site"]))
                print(LIMITS)
            return 0
        if action == "reading-add":
            site_id = str(getattr(args, "site", "") or "").strip() or value
            result = monitor.add_reading(
                site_id,
                getattr(args, "water_inches", ""),
                depth_inches=getattr(args, "depth_inches", ""),
                signs=getattr(args, "signs", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                print(monitor.format_site(result["site"]))
                print(result["note"])
                for alert in result.get("alerts") or []:
                    print(f"{str(alert.get('level', '')).upper()}: {alert.get('message', '')}")
                    print("Stop: " + str(alert.get("stop_and_get_help", "")))
            return 1 if result.get("alerts") else 0
        if action == "acknowledge":
            site_id = str(getattr(args, "site", "") or "").strip() or value
            result = monitor.acknowledge(site_id)
            if as_json:
                print_json(result)
            else:
                print(result["message"] + f" Cleared {result['cleared_alert_count']} alert(s).")
            return 0
        if action == "list":
            rows = monitor.list_sites()
            if as_json:
                print_json({"ok": True, "sites": rows})
            elif not rows:
                print("No snow load sites are saved yet.")
            else:
                for row in rows:
                    print(f"{row['id']}  {row['name']}  readings={row['reading_count']}")
            return 0
        if action == "show":
            site = monitor.show(str(getattr(args, "site", "") or "").strip() or value)
            if as_json:
                print_json({"ok": True, "site": site, **site})
            else:
                print(monitor.format_site(site))
            return 0
        if action == "status":
            data = monitor.status()
            if as_json:
                print_json(data)
            else:
                print(monitor.format_status(data))
            return 0
        if action == "safety":
            block = monitor.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            rows = monitor.sources()
            if as_json:
                print_json({"ok": True, "sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Ice & Snow Load Monitor could not finish", "unknown action", as_json)
        return 2
    except IceLoadError as exc:
        fail(
            "Ice & Snow Load Monitor could not finish",
            str(exc),
            as_json,
            refused=isinstance(exc, IceLoadRefused),
        )
        return 1 if isinstance(exc, IceLoadRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Ice & Snow Load Monitor could not finish", str(exc), as_json)
        return 2


__all__ = [
    "IceLoadError",
    "IceLoadMonitor",
    "IceLoadRefused",
    "LIMITS",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SIGNS",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "add_arguments",
    "handle_cli",
]
