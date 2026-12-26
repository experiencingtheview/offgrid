"""Water Witching Honest Edition: site clues without dowsing claims.

This tool helps an owner write down real landscape clues that USGS says may
relate to shallow groundwater.  It does not locate water, does not use a
divining rod and gives no probability or drilling recommendation.  Water
dowsing has no proven scientific basis: USGS notes that apparent successes
are explained by groundwater being common underground, and that depth,
quantity and quality need hydrologic, geologic and geophysical study and
testing.  Groundwater is never drinking water until it is tested or treated.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .field_log import FieldLogError, record as log_record
from .field_sources import source_records
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILE = "dowsing.json"
SCHEMA_VERSION = 1
MAX_SITES = 200
MAX_TEXT = 240
MAX_NOTE = 500

SURFACE_WATER = ("none", "spring", "seep", "swamp", "lake", "unknown")

HONEST_NOTE = (
    "Water dowsing (water witching or divining) uses a forked stick, rod or "
    "pendulum to look for underground water. Case histories may seem "
    "convincing, but scientific examination shows a very different picture "
    "(USGS). Some water exists underground almost everywhere, which explains "
    "why many dowsers appear successful. OffGrid does not use dowsing, has no "
    "dowsing test or score, and gives no guarantee of water at any spot. "
    "Locating groundwater accurately as to depth, quantity and quality needs "
    "hydrologic, geologic and geophysical study and testing."
)

LIMITS = (
    "This is a local notebook for landscape clues only. It cannot locate "
    "water, estimate depth or yield, or replace a licensed well driller or "
    "hydrologist. Clues are not proof. Never drink untreated groundwater; "
    "test it and treat it if you are unsure. No network or cloud is used."
)

SOURCES_USED: Sequence[str] = (
    "usgs-water-dowsing",
    "usgs-locate-groundwater",
    "cdc-water-safe",
    "cdc-water-treatment",
    "ready-water",
)

WATER_PLANTS = (
    "cottonwood",
    "willow",
    "mesquite",
    "sycamore",
    "alder",
    "poplar",
    "aspen",
    "saltcedar",
    "tamarisk",
)

VALLEY_WORDS = (
    "valley",
    "canyon",
    "basin",
    "draw",
    "wash",
    "creek bottom",
    "creekbottom",
    "low ground",
    "lowland",
)

HILL_WORDS = ("hill", "ridge", "uphill", "summit", "bluff", "plateau")


class DowsingError(ValueError):
    """A water clue entry was not valid."""


def _clean(value: Any, limit: int = MAX_TEXT) -> str:
    return " ".join(str(value or "").split())[:limit]


def _safety() -> Dict[str, Any]:
    return {
        "hazard": "Untreated groundwater and unsafe digging",
        "why": (
            "Groundwater can carry germs or harmful chemicals. If you are not "
            "sure whether water is safe to drink, treat it to remove germs; "
            "boiling is the best way to kill germs and filtering then "
            "disinfecting is the next best option. Do not drink water "
            "contaminated with harmful chemicals (CDC). Digging or drilling "
            "can strike utilities or create a collapse hazard."
        ),
        "recognize": (
            "Water that is cloudy, has an odor or color, comes from a shallow "
            "or old well, or sits near septic systems, fuel, pesticides or "
            "road runoff. Any planned digging or drilling near buried lines."
        ),
        "safe_procedure": (
            "Use existing well records and hire a qualified well driller or "
            "hydrologist to test depth, quantity and water quality. Keep the "
            "well area away from septic systems, chemicals and runoff. Before "
            "any digging, call your local utility locate service. Treat water "
            "if you are unsure: filter cloudy water first, then bring clear "
            "water to a rolling boil for 1 minute (3 minutes above 6,500 "
            "feet), or filter and then disinfect with a product used by the "
            "label. Store emergency water cleanly, about one gallon per "
            "person per day for several days (Ready.gov)."
        ),
        "stop_and_get_help": (
            "Do not drink untreated groundwater. If someone drank unsafe "
            "water or has severe vomiting, diarrhea, confusion or weakness, "
            "get medical help. Call local emergency services if someone is "
            "seriously ill or injured. Stop digging if you hit a utility "
            "line, gas, or an unstable hole."
        ),
        "sources": source_records(
            ("usgs-water-dowsing", "usgs-locate-groundwater", "cdc-water-safe", "cdc-water-treatment", "ready-water")
        ),
    }


def _clue_safety() -> Dict[str, Any]:
    safety = _safety()
    safety["why"] = (
        "Landscape clues only suggest where shallow groundwater might be "
        "more likely. USGS says shallow groundwater is more likely under "
        "valleys than hills, some surface water reflects groundwater, and "
        "water-loving plants in arid regions can indicate shallow to "
        "moderate depth. None of this proves water quantity or quality."
    )
    safety["recognize"] = (
        "A valley or low ground, a spring, seep, swamp or lake, water-loving "
        "plants such as cottonwood or willow, or records of nearby wells. "
        "Hills or dry slopes have fewer clues."
    )
    safety["safe_procedure"] = (
        "Write down the clues you can see from public ground or your own "
        "land. Read existing well records. Hire a qualified well driller or "
        "hydrologist to study and test the site. Do not dig by hand in a hole "
        "that can collapse and call your local utility locate service before "
        "any digging."
    )
    return safety


def _empty_state() -> Dict[str, Any]:
    return {"version": SCHEMA_VERSION, "sites": []}


def _state_path(root: Path) -> Path:
    return root / STATE_DIRECTORY / STATE_FILE


def _load_state(root: Path) -> Dict[str, Any]:
    raw = read_private_json(root, _state_path(root))
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    rows = raw.get("sites") if isinstance(raw.get("sites"), list) else []
    sites: List[Dict[str, Any]] = []
    for row in rows[:MAX_SITES]:
        if not isinstance(row, Mapping):
            continue
        name = _clean(row.get("name"), 120)
        if not name:
            continue
        sites.append(
            {
                "id": _clean(row.get("id"), 64) or uuid.uuid4().hex[:10],
                "name": name,
                "terrain": _clean(row.get("terrain"), 160),
                "slope": _clean(row.get("slope"), 120),
                "water_loving_plants": _clean(row.get("water_loving_plants"), MAX_TEXT),
                "surface_water": _surface(row.get("surface_water"), strict=False),
                "existing_wells": _clean(row.get("existing_wells"), MAX_TEXT),
                "note": _clean(row.get("note"), MAX_NOTE),
                "created_at": _clean(row.get("created_at"), 40),
            }
        )
    state["sites"] = sites
    return state


def _surface(value: Any, *, strict: bool = True) -> str:
    text = _clean(value, 40).lower().replace("-", "_").replace(" ", "_")
    if not text:
        return "unknown" if strict else "unknown"
    if text not in SURFACE_WATER:
        if not strict:
            return "unknown"
        raise DowsingError("surface water must be none, spring, seep, swamp, lake or unknown")
    return text


def _save_state(root: Path, state: Mapping[str, Any]) -> None:
    path = _state_path(root)
    if not safe_state_path(root, path):
        raise DowsingError("the water clue state path is not safe to write")
    write_private_json(
        root,
        path,
        state,
        error_cls=DowsingError,
        invalid_message="the water clue state path is not safe to write",
        failure_prefix="the water clue state could not be saved",
    )


class WaterClues:
    """Local site-clue notebook with an honest no-dowsing stance."""

    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return utc_stamp(self.clock)

    def _log(self, category: str, title: str, detail: str = "", meta: Any = None) -> None:
        try:
            log_record(self.root, category, "water-witch", title, detail, meta=meta, clock=self.clock)
        except FieldLogError:
            pass

    def _load(self) -> Dict[str, Any]:
        return _load_state(self.root)

    def _find(self, ref: Any) -> Dict[str, Any]:
        text = _clean(ref, 120)
        if not text:
            raise DowsingError("give a site id or name")
        state = self._load()
        for site in state["sites"]:
            if site["id"] == text:
                return site
        folded = text.casefold()
        for site in state["sites"]:
            if site["name"].casefold() == folded:
                return site
        raise DowsingError(f"No water clue site named or numbered {text!r} is saved")

    # -- sites -------------------------------------------------------------
    def add_site(
        self,
        name: Any,
        *,
        terrain: Any = "",
        slope: Any = "",
        water_loving_plants: Any = "",
        surface_water: Any = "none",
        existing_wells: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        clean_name = _clean(name, 120)
        if not clean_name:
            raise DowsingError("give the site a short name, for example Lower wash")
        state = self._load()
        if len(state["sites"]) >= MAX_SITES:
            raise DowsingError("the water clue notebook is full; remove nothing, use a new workspace")
        site = {
            "id": uuid.uuid4().hex[:10],
            "name": clean_name,
            "terrain": _clean(terrain, 160),
            "slope": _clean(slope, 120),
            "water_loving_plants": _clean(water_loving_plants, MAX_TEXT),
            "surface_water": _surface(surface_water),
            "existing_wells": _clean(existing_wells, MAX_TEXT),
            "note": _clean(note, MAX_NOTE),
            "created_at": self._now(),
        }
        state["sites"].append(site)
        _save_state(self.root, state)
        self._log(
            "action",
            "Saved a water clue site",
            f"Site {site['name']} saved. Clues only; no dowsing and no water guarantee.",
            {"site_id": site["id"]},
        )
        return dict(site)

    def list_sites(self) -> List[Dict[str, Any]]:
        return [dict(site) for site in self._load()["sites"]]

    def show_site(self, site_id: Any) -> Dict[str, Any]:
        return dict(self._find(site_id))

    # -- clues -------------------------------------------------------------
    def assess(self, site_id: Any) -> Dict[str, Any]:
        """List real landscape clues. This is not a drilling recommendation."""
        site = self._find(site_id)
        terrain = f"{site['terrain']} {site['slope']} {site['note']}".casefold()
        clips: List[Dict[str, Any]] = []

        valley_hit = any(word in terrain for word in VALLEY_WORDS)
        hill_hit = any(word in terrain for word in HILL_WORDS)
        if valley_hit:
            clips.append(
                {
                    "clue": "valley or low ground",
                    "present": True,
                    "source_id": "usgs-locate-groundwater",
                    "note": "Shallow groundwater is more likely under valleys than under hills (USGS).",
                }
            )
        elif hill_hit:
            clips.append(
                {
                    "clue": "hill or ridge",
                    "present": False,
                    "source_id": "usgs-locate-groundwater",
                    "note": (
                        "Shallow groundwater is more likely under valleys than under "
                        "hills (USGS). A hill or ridge is not a positive clue."
                    ),
                }
            )
        else:
            clips.append(
                {
                    "clue": "valley or slope",
                    "present": False,
                    "source_id": "usgs-locate-groundwater",
                    "note": "No clear valley or hill clue recorded; add what you see on the ground.",
                }
            )

        plants_text = site["water_loving_plants"].strip()
        plant_hit = bool(plants_text)
        if plant_hit:
            lowered = plants_text.casefold()
            named = [name for name in WATER_PLANTS if name in lowered]
            clips.append(
                {
                    "clue": "water-loving plants",
                    "present": True,
                    "source_id": "usgs-locate-groundwater",
                    "note": (
                        "In arid regions, water-loving plants such as cottonwoods or "
                        "willows indicate shallow to moderate depth (USGS). "
                        + ("Named plants: " + ", ".join(named) + ". " if named else "")
                        + "Plants are a clue only, not proof."
                    ),
                }
            )
        else:
            clips.append(
                {
                    "clue": "water-loving plants",
                    "present": False,
                    "source_id": "usgs-locate-groundwater",
                    "note": "No water-loving plants recorded. Their absence does not rule out water.",
                }
            )

        surface = site["surface_water"]
        if surface in ("spring", "seep", "swamp", "lake"):
            clips.append(
                {
                    "clue": f"surface water: {surface}",
                    "present": True,
                    "source_id": "usgs-locate-groundwater",
                    "note": (
                        "Springs, seeps, swamps and lakes reflect the presence of "
                        "groundwater, but not necessarily a large quantity or usable "
                        "quality (USGS)."
                    ),
                }
            )
        else:
            clips.append(
                {
                    "clue": "surface water",
                    "present": False,
                    "source_id": "usgs-locate-groundwater",
                    "note": "No spring, seep, swamp or lake recorded at the site.",
                }
            )

        wells_text = site["existing_wells"].strip()
        if wells_text:
            clips.append(
                {
                    "clue": "existing well records",
                    "present": True,
                    "source_id": "usgs-locate-groundwater",
                    "note": (
                        "Records of wells already drilled are of great value: their "
                        "locations, depth to water, pumping and rock types (USGS)."
                    ),
                }
            )
        else:
            clips.append(
                {
                    "clue": "existing well records",
                    "present": False,
                    "source_id": "usgs-locate-groundwater",
                    "note": "No nearby well records noted. Gather them from neighbors or local records.",
                }
            )

        clue_count = sum(1 for row in clips if row["present"])
        next_steps = [
            "Read existing well records for the area and note depth to water and rock types.",
            "Hire a qualified well driller or hydrologist to study the site and test depth, quantity and water quality.",
            "Call your local utility locate service before any digging or drilling.",
            "Never drink untreated groundwater. Test it and treat it if you are unsure.",
        ]
        if clue_count == 0:
            recommendation = (
                "No real landscape clue is recorded yet. Walk the site on public ground "
                "or your own land and write down what you see. OffGrid does not locate water."
            )
        else:
            recommendation = (
                "These are landscape clues only, not a probability and not a drilling "
                "recommendation. Use existing well records and hire a qualified well "
                "driller or hydrologist to test the site. OffGrid does not locate water."
            )
        result = {
            "site_id": site["id"],
            "name": site["name"],
            "clues": clips,
            "score": clue_count,
            "score_note": "Count of recorded landscape clues only. Not a probability, not a water-finding score.",
            "certainty": "clues only - not a drilling recommendation",
            "dowsing_supported": False,
            "honest_note": HONEST_NOTE,
            "recommendation": recommendation,
            "next_steps": next_steps,
            "safety": _clue_safety(),
            "sources": source_records(("usgs-water-dowsing", "usgs-locate-groundwater", "cdc-water-safe", "cdc-water-treatment", "ready-water")),
        }
        self._log(
            "decision",
            "Assessed water landscape clues",
            f"Site {site['name']}: {clue_count} clue(s). Dowsing is not supported; no water guarantee.",
            {"site_id": site["id"], "clues": clue_count},
        )
        return result

    def dowsing_note(self) -> Dict[str, Any]:
        return {
            "supported": False,
            "title": "Water witching (dowsing) has no proven scientific basis",
            "honest_note": HONEST_NOTE,
            "apparent_success": (
                "Some water exists underground almost everywhere, which explains why "
                "many dowsers appear successful (USGS). Case histories and "
                "demonstrations may seem convincing, but scientific examination "
                "presents a very different picture."
            ),
            "real_method": (
                "USGS uses hydrologic, geologic and geophysical study and thorough "
                "testing to determine depth, quantity and quality. Existing well "
                "records are valuable. Hire a qualified well driller or hydrologist."
            ),
            "offgrid_action": "OffGrid does not use dowsing and cannot find water for you.",
            "sources": source_records(("usgs-water-dowsing", "usgs-locate-groundwater")),
        }

    def safety(self) -> Dict[str, Any]:
        return _safety()

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCES_USED)

    def status(self) -> Dict[str, Any]:
        sites = self.list_sites()
        return {
            "sites": len(sites),
            "site_names": [site["name"] for site in sites],
            "certainty": "clues only",
            "dowsing_supported": False,
            "honest_note": HONEST_NOTE,
            "limits": LIMITS,
            "safety": _safety(),
            "sources": self.sources(),
        }


# ---------------------------------------------------------------------------
# formatting and CLI
# ---------------------------------------------------------------------------
def format_site(site: Mapping[str, Any]) -> str:
    lines = [
        f"Site {site.get('id', '')}: {site.get('name', '')}",
    ]
    if site.get("terrain"):
        lines.append(f"  Terrain: {site['terrain']}")
    if site.get("slope"):
        lines.append(f"  Slope: {site['slope']}")
    if site.get("water_loving_plants"):
        lines.append(f"  Water-loving plants: {site['water_loving_plants']}")
    lines.append(f"  Surface water: {site.get('surface_water', 'unknown')}")
    if site.get("existing_wells"):
        lines.append(f"  Existing wells: {site['existing_wells']}")
    if site.get("note"):
        lines.append(f"  Note: {site['note']}")
    return "\n".join(lines)


def format_assess(data: Mapping[str, Any]) -> str:
    lines = [
        f"Water clues for {data.get('name', '')} [{data.get('site_id', '')}]",
        "Clues only. This is not a probability and not a drilling recommendation.",
    ]
    for row in data.get("clues") or []:
        mark = "yes" if row.get("present") else "no"
        lines.append(f"  [{mark}] {row.get('clue', '')}: {row.get('note', '')}")
    lines.append(f"Clues recorded: {data.get('score', 0)} ({data.get('score_note', '')})")
    lines.append(f"Certainty: {data.get('certainty', '')}")
    lines.append(str(data.get("recommendation", "")))
    lines.append("Next steps:")
    for step in data.get("next_steps") or []:
        lines.append(f"  - {step}")
    lines.append("Stop and get help: " + str((data.get("safety") or {}).get("stop_and_get_help", "")))
    lines.append("Dowsing: not supported. " + str(data.get("honest_note", "")))
    return "\n".join(lines)


def format_status(data: Mapping[str, Any]) -> str:
    lines = [
        "Water clues notebook",
        f"Sites saved: {data.get('sites', 0)}",
        "Dowsing is not supported and OffGrid does not locate water.",
        str(data.get("honest_note", "")),
        str(data.get("limits", "")),
    ]
    names = data.get("site_names") or []
    if names:
        lines.append("Sites: " + ", ".join(names))
    return "\n".join(lines)


def add_arguments(parser: Any) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=["site-add", "site-list", "site-show", "assess", "dowsing-note", "status", "safety", "sources"],
        help="site-add, site-list, site-show, assess, dowsing-note, status, safety or sources (default status)",
    )
    parser.add_argument("value", nargs="?", default="", help="site name for site-add, or site id/name")
    parser.add_argument("--name", default="", help="site name")
    parser.add_argument("--terrain", default="", help="terrain you can see, for example valley or low ground")
    parser.add_argument("--slope", default="", help="slope note, for example gentle or hill")
    parser.add_argument("--plants", default="", help="water-loving plants seen, for example cottonwood")
    parser.add_argument("--surface", default="none", help="surface water: none, spring, seep, swamp, lake or unknown")
    parser.add_argument("--wells", default="", help="existing well records or nearby wells")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def handle_cli(args: Any) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    clues = WaterClues(workspace)
    action = getattr(args, "action", "status") or "status"
    as_json = bool(getattr(args, "json", False))
    value = _clean(getattr(args, "value", ""), 120)
    try:
        if action == "site-add":
            name = _clean(getattr(args, "name", ""), 120) or value
            if not name:
                message = "Give the site a name with --name or a value, for example: offgrid water-witch site-add \"Lower wash\" --terrain valley"
                if as_json:
                    _print_json({"ok": False, "error": message})
                else:
                    print(message)
                return 2
            site = clues.add_site(
                name,
                terrain=getattr(args, "terrain", ""),
                slope=getattr(args, "slope", ""),
                water_loving_plants=getattr(args, "plants", ""),
                surface_water=getattr(args, "surface", "none"),
                existing_wells=getattr(args, "wells", ""),
                note=getattr(args, "note", ""),
            )
            _print_json({"ok": True, "site": site, **site}) if as_json else print(format_site(site))
            return 0
        if action == "site-list":
            rows = clues.list_sites()
            if as_json:
                _print_json({"ok": True, "sites": rows, "count": len(rows), "honest_note": HONEST_NOTE})
            elif not rows:
                print("No water clue sites are saved. Clues are not proof; OffGrid does not locate water.")
            else:
                for row in rows:
                    print(f"- {row['id']}  {row['name']}  surface: {row['surface_water']}")
            return 0
        if action == "site-show":
            ident = _clean(getattr(args, "ident", ""), 120) or value
            site = clues.show_site(ident)
            _print_json({"ok": True, "site": site, **site}) if as_json else print(format_site(site))
            return 0
        if action == "assess":
            ident = _clean(getattr(args, "ident", ""), 120) or value
            data = clues.assess(ident)
            _print_json({"ok": True, **data}) if as_json else print(format_assess(data))
            return 0
        if action == "dowsing-note":
            data = clues.dowsing_note()
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(data["title"])
                print(data["honest_note"])
                print(data["offgrid_action"])
                for source in data["sources"]:
                    print(f"Source: {source['publisher']}, {source['title']} ({source['url']})")
            return 0
        if action == "safety":
            data = clues.safety()
            if as_json:
                _print_json({"ok": True, **data})
            else:
                for key in ("why", "recognize", "safe_procedure", "stop_and_get_help"):
                    print(data[key])
                for source in data["sources"]:
                    print(f"Source: {source['publisher']}, {source['title']} ({source['url']})")
            return 0
        if action == "sources":
            rows = clues.sources()
            if as_json:
                _print_json({"ok": True, "sources": rows})
            else:
                for source in rows:
                    print(f"- {source['publisher']}, {source['title']} ({source['url']})")
            return 0
        data = clues.status()
        _print_json({"ok": True, **data}) if as_json else print(format_status(data))
        return 0
    except (DowsingError, OSError) as exc:
        if as_json:
            _print_json({"ok": False, "error": str(exc)})
        else:
            print(f"Water clues could not finish: {exc}")
        return 2
