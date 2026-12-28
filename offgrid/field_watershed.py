"""Map Your Watershed: local observation notebook and mapping checklist.

This tool does not contain a map, GPS, satellite layer, HUC lookup or water
quality test.  The owner records general place labels and observations, then
gets a plain-text local sketch and official lookup steps to use elsewhere.
It never asks for or stores addresses, coordinates or property boundaries.
A site needs explicit consent; revoking consent hides the site and its notes.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple

from .field_p5common import (
    fail,
    log_event,
    new_id,
    print_json,
    safety_block,
    safety_lines,
    save_state,
    stamp,
)
from .field_r13common import (
    clean,
    load_state as load_strict_state,
    parse_day,
    reject_location_text,
    rows,
    today_date,
)
from .field_sources import source_records

STATE_FILENAME = "watershed.json"
SCHEMA_VERSION = 1
MAX_SITES = 50
MAX_FEATURES = 4000
MAX_NAME = 120
MAX_NOTE = 500
FEATURE_KINDS: Tuple[str, ...] = (
    "stream",
    "creek",
    "river",
    "pond",
    "lake",
    "well",
    "spring",
    "seep",
    "wetland",
    "runoff",
    "erosion",
    "ditch",
    "tree_line",
    "other",
)
DIRECTIONS: Tuple[str, ...] = ("upstream", "on_site", "downstream", "unknown")
DIRECTION_ORDER = {"upstream": 0, "on_site": 1, "downstream": 2, "unknown": 3}
FLOW_STATUSES: Tuple[str, ...] = (
    "clear",
    "cloudy",
    "smelly",
    "foam",
    "dead_fish",
    "oil_sheen",
    "fast",
    "dry",
    "unknown",
)

SOURCE_IDS: Tuple[str, ...] = (
    "usgs-watersheds",
    "usgs-hucs",
    "epa-hows-my-waterway",
    "nws-flood",
    "cdc-water-treatment",
    "usgs-locate-groundwater",
)

LIMITS = (
    "Map Your Watershed is a local observation notebook, not a map, GPS, "
    "survey, HUC lookup or water quality test. It does not draw property "
    "boundaries, give legal advice or open web links. Place labels and notes "
    "are owner entries; it refuses addresses, ZIP codes, coordinates and "
    "location hints. Data stays local and unencrypted."
)

PRIVACY_NOTE = (
    "Site labels, observation notes and dates stay on this machine. No "
    "account, cloud service, telemetry, GPS, map service or upload is used. A "
    "site needs explicit consent and can be hidden by revoking it; hidden "
    "records are kept. Do not enter an address, coordinates or other private "
    "location details."
)

SAFETY = safety_block(
    "watershed_flood_and_water_safety",
    why=(
        "Flood water can knock over an adult, carry away a vehicle and hide "
        "washed-out ground, open drains and debris. Stream banks can collapse "
        "and rocks covered with algae are slippery. Surface water can carry "
        "germs, fuel, pesticides and other chemicals that you cannot see, smell "
        "or taste. A dry creek or arroyo can fill with fast-moving water very "
        "quickly, and a spill or dead fish may mean dangerous contamination."
    ),
    recognize=(
        "Rain or dark clouds upstream; water rising or turning muddy; fast-moving "
        "water; undercut or cracked banks; slippery rocks; a dry channel with "
        "storm clouds nearby; foam, oil sheen, unusual color, chemical smell or "
        "dead fish; a pipe, drum or barrel near the water; no safe place to step "
        "back; flood water covering a road or path."
    ),
    safe_procedure=(
        "Observe from safe high ground and keep back from the bank edge, flood "
        "water and storm drains. Never walk, swim or drive through flood water. "
        "Do not drink untreated surface water; follow local advisories and treat "
        "water as directed. Ask the landowner before crossing private land and "
        "stay on public access where allowed. Write only a general place label, "
        "never an address, coordinates or a property boundary. Do not dig, dam "
        "or change a stream. Report a spill, strange discharge or fish kill to "
        "the local health department, environment agency or emergency services. "
        "Use the official lookup steps for HUC and water quality data."
    ),
    stop_and_get_help=(
        "Call local emergency services now for flooding, a fast-rising arroyo, "
        "someone in the water, a downed power line, a fire, a chemical spill or "
        "anyone who is injured or ill. Do not touch drums, chemicals or a person "
        "who may be in contact with electricity. Call the local health department "
        "or environment agency for suspected contamination or a fish kill."
    ),
    source_ids=SOURCE_IDS,
)


class WatershedError(ValueError):
    """A plain-language watershed notebook input problem."""


class WatershedRefused(WatershedError):
    """An owner action was refused to keep consent, privacy or caps honest."""


def _choice(value: Any, allowed: Tuple[str, ...], label: str) -> str:
    text = clean(value, 40).lower().replace("-", "_").replace(" ", "_")
    if text not in allowed:
        raise WatershedError(f"{label} must be one of: " + ", ".join(allowed))
    return text


class WatershedNotebook:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {"version": SCHEMA_VERSION, "sites": [], "features": []}

    def _load(self) -> Dict[str, Any]:
        state = load_strict_state(
            self.root,
            STATE_FILENAME,
            version=SCHEMA_VERSION,
            error_cls=WatershedError,
            make_default=self._default,
        )
        return {
            "version": SCHEMA_VERSION,
            "sites": rows(state, "sites"),
            "features": rows(state, "features"),
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=WatershedError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "watershed", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def _find_site(self, state: Mapping[str, Any], site_id: Any) -> Dict[str, Any]:
        ident = clean(site_id, 60)
        for row in state["sites"]:
            if row.get("id") == ident:
                return row
        raise WatershedError("watershed site not found: " + (ident or "(missing)"))

    @staticmethod
    def _site_view(row: Mapping[str, Any]) -> Dict[str, Any]:
        if row.get("consent"):
            item = dict(row)
            item["content_hidden"] = False
            return item
        return {
            "id": row.get("id"),
            "consent": False,
            "consent_at": row.get("consent_at", ""),
            "revoked_at": row.get("revoked_at", ""),
            "content_hidden": True,
        }

    def add_site(
        self,
        name: Any,
        *,
        note: Any = "",
        consent: bool = False,
        consent_by: Any = "",
    ) -> Dict[str, Any]:
        if consent is not True:
            raise WatershedRefused(
                "Saving a watershed site needs explicit consent. Add --consent and --consent-by."
            )
        clean_name = reject_location_text(name, "site name", WatershedError)
        if not clean_name:
            raise WatershedError("site name or general label cannot be empty")
        clean_note = reject_location_text(note, "note", WatershedError)
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise WatershedError("consent-by is required: name the person who gave consent")
        state = self._load()
        if len(state["sites"]) >= MAX_SITES:
            raise WatershedRefused("site list is full; no sites were deleted")
        row = {
            "id": new_id("site", [item.get("id") for item in state["sites"]]),
            "name": clean_name,
            "note": clean_note,
            "consent": True,
            "consent_by": by,
            "consent_at": self._now(),
            "revoked_at": "",
            "created_at": self._now(),
        }
        state["sites"].append(row)
        self._save(state)
        self._log("decision", "Watershed site consent recorded", clean_name, site_id=row["id"])
        return {
            "ok": True,
            "site": row,
            "no_gps": True,
            "no_map": True,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
        }

    def list_sites(self, *, include_revoked: bool = False) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for row in self._load()["sites"]:
            if row.get("consent") or include_revoked:
                out.append(self._site_view(row))
        return out

    def revoke_site(self, site_id: Any) -> Dict[str, Any]:
        state = self._load()
        row = self._find_site(state, site_id)
        if not row.get("consent"):
            raise WatershedRefused("that site consent is already revoked")
        row["consent"] = False
        row["revoked_at"] = self._now()
        self._save(state)
        self._log("decision", "Watershed site consent revoked", "", site_id=row["id"])
        hidden = sum(1 for item in state["features"] if item.get("site_id") == row["id"])
        return {
            "ok": True,
            "site": self._site_view(row),
            "hidden_features": hidden,
            "message": "Consent revoked. That site and its observations are hidden and not deleted.",
        }

    def reconsent_site(self, site_id: Any, *, consent: bool = False, consent_by: Any = "") -> Dict[str, Any]:
        if consent is not True:
            raise WatershedRefused("Renewing site consent needs --consent and --consent-by.")
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise WatershedError("consent-by is required")
        state = self._load()
        row = self._find_site(state, site_id)
        row["consent"] = True
        row["consent_by"] = by
        row["consent_at"] = self._now()
        row["revoked_at"] = ""
        self._save(state)
        self._log("decision", "Watershed site consent renewed", "", site_id=row["id"])
        return {"ok": True, "site": dict(row)}

    def add_feature(
        self,
        site_id: Any,
        *,
        kind: Any = "stream",
        direction: Any = "unknown",
        status: Any = "unknown",
        on: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        feature_kind = _choice(kind, FEATURE_KINDS, "kind")
        flow_direction = _choice(direction, DIRECTIONS, "direction")
        flow_status = _choice(status, FLOW_STATUSES, "status")
        state = self._load()
        site = self._find_site(state, site_id)
        if not site.get("consent"):
            raise WatershedRefused("that site consent is revoked; the observation cannot be added")
        if len(state["features"]) >= MAX_FEATURES:
            raise WatershedRefused("feature list is full; no features were deleted")
        today = today_date(self.clock)
        day = parse_day(on, "on", WatershedError, default=today)
        if day > today:
            raise WatershedError("observation date cannot be in the future")
        clean_note = reject_location_text(note, "note", WatershedError)
        row = {
            "id": new_id("feature", [item.get("id") for item in state["features"]]),
            "site_id": site["id"],
            "kind": feature_kind,
            "direction": flow_direction,
            "status": flow_status,
            "on": day.isoformat(),
            "note": clean_note,
            "created_at": self._now(),
        }
        state["features"].append(row)
        self._save(state)
        self._log("observation", "Watershed feature recorded", f"{feature_kind} {flow_direction} {flow_status}", site_id=site["id"], feature_id=row["id"])
        warning = ""
        if flow_status in ("foam", "oil_sheen", "dead_fish", "smelly"):
            warning = (
                "This observation can mean contamination. Do not touch the water or any drum or "
                "pipe. Report it to the local health department or environment agency."
            )
            self._log("alert", "Watershed contamination sign recorded", flow_status, site_id=site["id"], feature_id=row["id"])
        return {
            "ok": True,
            "feature": row,
            "warning": warning,
            "no_water_test": True,
            "limits": LIMITS,
            "safety": self.safety(),
        }

    def list_features(self, *, site_id: Any = "", include_hidden: bool = False) -> List[Dict[str, Any]]:
        state = self._load()
        active_ids = {row.get("id") for row in state["sites"] if row.get("consent")}
        wanted = clean(site_id, 60)
        out: List[Dict[str, Any]] = []
        for row in state["features"]:
            if wanted and row.get("site_id") != wanted:
                continue
            if row.get("site_id") in active_ids:
                item = dict(row)
                item["content_hidden"] = False
                out.append(item)
            elif include_hidden:
                out.append({"id": row.get("id"), "site_id": row.get("site_id"), "content_hidden": True})
        return out

    def map_site(self, site_id: Any) -> Dict[str, Any]:
        state = self._load()
        site = self._find_site(state, site_id)
        if not site.get("consent"):
            raise WatershedRefused("that site consent is revoked; the map is hidden")
        features = [dict(row) for row in state["features"] if row.get("site_id") == site["id"]]
        features.sort(key=lambda row: (DIRECTION_ORDER.get(str(row.get("direction")), 9), str(row.get("on") or ""), str(row.get("id") or "")))
        grouped: Dict[str, List[Dict[str, Any]]] = {name: [] for name in DIRECTIONS}
        for row in features:
            grouped.setdefault(str(row.get("direction") or "unknown"), []).append(row)
        lines = [
            "Watershed sketch for " + str(site.get("name")) + " (local notes only; not a survey or map)",
            "No GPS, map layer or address is stored. Use a general label only.",
        ]
        if not features:
            lines.append("No features or observations are saved yet.")
        for direction in DIRECTIONS:
            rows_for = grouped.get(direction) or []
            if not rows_for:
                continue
            lines.append(direction.replace("_", " ").upper() + ":")
            for row in rows_for:
                extra = f" - {row.get('note')}" if row.get("note") else ""
                lines.append(f"- {row.get('on')}  {row.get('kind')}  status={row.get('status')}{extra}")
        return {
            "ok": True,
            "site": dict(site),
            "features": features,
            "feature_count": len(features),
            "direction_counts": {key: len(value) for key, value in grouped.items()},
            "map_text": "\n".join(lines),
            "no_gps": True,
            "no_map": True,
            "not_a_survey": True,
            "water_test_performed": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def guide(self) -> Dict[str, Any]:
        targets = [
            {
                "publisher": row["publisher"],
                "title": row["title"],
                "url": row["url"],
                "opened_by_offgrid": False,
            }
            for row in source_records(("usgs-watersheds", "usgs-hucs", "epa-hows-my-waterway"))
        ]
        steps = [
            "Pick a general place label you will recognize, such as South field or Back creek. Do not enter an address, coordinates or a property line.",
            "After gentle rain, stand on safe high ground and watch where water flows. Never enter flood water or an arroyo.",
            "Find the high ground and ridges that divide one drainage from another.",
            "Trace upstream to downstream. Note streams, creeks, ditches, ponds, springs, wells, runoff paths and erosion.",
            "Record flow status from a safe distance. Do not touch water, drums or pipes; report spills, foam, oil sheen or dead fish to local authorities.",
            "Look up your Hydrologic Unit Code (HUC) and local water quality data with the official USGS and EPA tools listed below. OffGrid does not open links or look up a HUC.",
            "Ask the local watershed group, conservation district, extension office or health department about local rules, testing and cleanup.",
        ]
        return {
            "ok": True,
            "steps": steps,
            "lookup_targets": targets,
            "no_gps": True,
            "no_map": True,
            "network_used": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def status(self) -> Dict[str, Any]:
        state = self._load()
        active = [row for row in state["sites"] if row.get("consent")]
        active_ids = {row.get("id") for row in active}
        visible_features = [row for row in state["features"] if row.get("site_id") in active_ids]
        counts: Dict[str, int] = {}
        for row in visible_features:
            key = str(row.get("kind") or "other")
            counts[key] = counts.get(key, 0) + 1
        return {
            "ok": True,
            "site_count": len(active),
            "revoked_site_count": len(state["sites"]) - len(active),
            "feature_count": len(visible_features),
            "hidden_feature_count": len(state["features"]) - len(visible_features),
            "feature_kind_counts": counts,
            "sites": [self._site_view(row) for row in state["sites"]],
            "no_gps": True,
            "no_map": True,
            "water_test_performed": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = [
            "Map Your Watershed (local notes only; no map, GPS or water test)",
            f"Sites with consent: {data.get('site_count', 0)}  Revoked: {data.get('revoked_site_count', 0)}  "
            f"Observations: {data.get('feature_count', 0)}",
        ]
        for site in data.get("sites") or []:
            if site.get("consent"):
                lines.append(f"- {site.get('id')}  {site.get('name')}")
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)

    def format_guide(self, data: Mapping[str, Any]) -> str:
        lines = ["Map Your Watershed guide (no GPS, no map lookup, no network)"]
        for index, step in enumerate(data.get("steps") or [], start=1):
            lines.append(f"{index}. {step}")
        for row in data.get("lookup_targets") or []:
            lines.append(f"Lookup: {row['publisher']}, {row['title']} ({row['url']})")
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "site-add",
            "site-list",
            "site-revoke",
            "site-reconsent",
            "feature-add",
            "feature-list",
            "map",
            "guide",
            "status",
            "safety",
            "sources",
        ],
        help="site-add, site-list, site-revoke, site-reconsent, feature-add, feature-list, map, guide, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="site name/id")
    parser.add_argument("--site", default="", help="site id")
    parser.add_argument("--name", default="", help="site-add: general place label")
    parser.add_argument("--kind", default="stream", help="feature-add: " + ", ".join(FEATURE_KINDS))
    parser.add_argument("--direction", default="unknown", help="feature-add: " + ", ".join(DIRECTIONS))
    parser.add_argument("--status", default="unknown", help="feature-add: " + ", ".join(FLOW_STATUSES))
    parser.add_argument("--on", default="", help="feature-add: observation date YYYY-MM-DD (default today UTC)")
    parser.add_argument("--note", default="", help="short note without addresses or coordinates")
    parser.add_argument("--consent", action="store_true", help="explicit consent for a site")
    parser.add_argument("--consent-by", dest="consent_by", default="", help="name of the person who gave consent")
    parser.add_argument("--all", dest="include_all", action="store_true", help="list: include hidden records")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    notebook = WatershedNotebook(workspace)
    try:
        if action == "site-add":
            result = notebook.add_site(
                str(getattr(args, "name", "") or "").strip() or value,
                note=getattr(args, "note", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["site"]
                print(f"Added watershed site {row['id']}  {row['name']}  consent by {row['consent_by']}")
                print("No GPS or address is stored. OffGrid does not draw a map or look up a HUC.")
            return 0
        if action == "site-list":
            list_rows = notebook.list_sites(include_revoked=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "sites": list_rows})
            elif not list_rows:
                print("No watershed sites with active consent are saved.")
            else:
                for row in list_rows:
                    if row.get("consent"):
                        print(f"{row['id']}  {row['name']}  consent={row['consent']}")
                    else:
                        print(f"{row['id']}  hidden (consent revoked)")
            return 0
        if action == "site-revoke":
            ident = str(getattr(args, "site", "") or "").strip() or value
            result = notebook.revoke_site(ident)
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "site-reconsent":
            ident = str(getattr(args, "site", "") or "").strip() or value
            result = notebook.reconsent_site(
                ident,
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print("Consent renewed for watershed site " + str(result["site"]["id"]))
            return 0
        if action == "feature-add":
            ident = str(getattr(args, "site", "") or "").strip() or value
            result = notebook.add_feature(
                ident,
                kind=getattr(args, "kind", "stream"),
                direction=getattr(args, "direction", "unknown"),
                status=getattr(args, "status", "unknown"),
                on=getattr(args, "on", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["feature"]
                print(
                    f"Recorded {row['id']}  {row['kind']}  {row['direction']}  "
                    f"status={row['status']}  on {row['on']}"
                )
                if result.get("warning"):
                    print("WARNING: " + str(result["warning"]))
            return 0
        if action == "feature-list":
            ident = str(getattr(args, "site", "") or "").strip()
            list_rows = notebook.list_features(site_id=ident, include_hidden=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "features": list_rows})
            elif not list_rows:
                print("No watershed observations are visible.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (site consent revoked)")
                    else:
                        print(
                            f"{row['id']}  {row['on']}  {row['kind']}  {row['direction']}  "
                            f"status={row['status']}  {row.get('note', '')}".rstrip()
                        )
            return 0
        if action == "map":
            ident = str(getattr(args, "site", "") or "").strip() or value
            result = notebook.map_site(ident)
            if as_json:
                print_json(result)
            else:
                print(result["map_text"])
                print(result["limits"])
            return 0
        if action == "guide":
            data = notebook.guide()
            if as_json:
                print_json(data)
            else:
                print(notebook.format_guide(data))
            return 0
        if action == "status":
            data = notebook.status()
            if as_json:
                print_json(data)
            else:
                print(notebook.format_status(data))
            return 0
        if action == "safety":
            block = notebook.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            list_rows = notebook.sources()
            if as_json:
                print_json({"ok": True, "sources": list_rows})
            else:
                for row in list_rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Map Your Watershed could not finish", "unknown action", as_json)
        return 2
    except WatershedError as exc:
        fail("Map Your Watershed could not finish", str(exc), as_json, refused=isinstance(exc, WatershedRefused))
        return 1 if isinstance(exc, WatershedRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Map Your Watershed could not finish", str(exc), as_json)
        return 2


__all__ = [
    "DIRECTIONS",
    "FEATURE_KINDS",
    "FLOW_STATUSES",
    "LIMITS",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "WatershedNotebook",
    "WatershedError",
    "WatershedRefused",
    "add_arguments",
    "handle_cli",
]
