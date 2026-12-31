"""Scavenger's Route Planner: legal salvage sources, finds, seasons, route fuel.

The source list is entered and checked by the user. OffGrid ships no business
listings and claims no place is legal to scavenge. A source is route-ready
only after the user confirms the site rules. The planner stays offline and
never deletes saved sources.
"""

from __future__ import annotations

import html
import json
import math
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import safety_cards
from .round6_common import (
    Round6Error,
    as_number,
    clean_text,
    load_state,
    now_iso,
    parse_date,
    save_state,
    slug,
    state_path,
    today,
)

STATE_FILE = "scavenger_route.json"
SCHEMA = "offgrid.scavenger-route/1"

KINDS = {
    "transfer_station": {
        "label": "Transfer station or reuse area",
        "typical_finds": ["scrap lumber", "pallets", "metal offcuts", "bicycles"],
        "season_note": "Spring cleaning and fall moves bring more usable items.",
    },
    "nonprofit_reuse_store": {
        "label": "Nonprofit building reuse store",
        "typical_finds": ["cabinets", "doors", "sinks", "trim", "hardware"],
        "season_note": "Renovation season (spring to fall) brings more stock.",
    },
    "scrap_yard": {
        "label": "Scrap yard (buy-back or resale)",
        "typical_finds": ["steel stock", "aluminum", "copper wire offcuts", "motors"],
        "season_note": "Ask what is for sale; prices and rules are set by the yard.",
    },
    "community_swap": {
        "label": "Community swap or give-away",
        "typical_finds": ["household goods", "tools", "garden gear", "books"],
        "season_note": "Spring and fall community swap events.",
    },
    "farm_surplus": {
        "label": "Farm or ranch surplus sale",
        "typical_finds": ["tanks", "pipe", "fencing", "trailer parts"],
        "season_note": "Late summer and fall after harvest.",
    },
    "estate_sale": {
        "label": "Estate or garage sale",
        "typical_finds": ["hand tools", "kitchen gear", "furniture", "garden tools"],
        "season_note": "Weekends in spring and summer.",
    },
    "other_with_permission": {
        "label": "Other site with written or spoken permission",
        "typical_finds": ["depends on the site"],
        "season_note": "Ask the owner about the best time to visit.",
    },
}

LEGAL_BASIS = {
    "public_reuse_area": "Public reuse or take-back area open to residents",
    "store_resale": "Store or yard sells or gives away the material",
    "owner_permission": "Owner or manager gave permission for this visit",
    "event_permission": "Organized swap or sale open to the public",
}


def _empty_state() -> Dict[str, Any]:
    return {"schema": SCHEMA, "sources": {}, "passport": [], "updated_at": now_iso()}


def _load(workspace: Any) -> Dict[str, Any]:
    data = load_state(workspace, STATE_FILE, _empty_state)
    sources = data.get("sources") if isinstance(data.get("sources"), dict) else {}
    passport = data.get("passport") if isinstance(data.get("passport"), list) else []
    return {"schema": SCHEMA, "sources": sources, "passport": passport, "updated_at": data.get("updated_at", "")}


def _save(workspace: Any, data: Mapping[str, Any]) -> None:
    save_state(workspace, STATE_FILE, {**data, "schema": SCHEMA, "updated_at": now_iso()})


def templates() -> List[Dict[str, Any]]:
    return [
        {"kind": key, "label": value["label"], "typical_finds": list(value["typical_finds"]), "season_note": value["season_note"]}
        for key, value in sorted(KINDS.items())
    ]


def list_sources(workspace: Any) -> List[Dict[str, Any]]:
    return [dict(item) for item in _load(workspace)["sources"].values()]


def get_source(workspace: Any, source_id: Any) -> Dict[str, Any]:
    key = str(source_id or "").strip()
    source = _load(workspace)["sources"].get(key)
    if not isinstance(source, dict):
        raise Round6Error(f"no salvage source matches {key!r}. Run offgrid scavenger-route sources to list them.")
    return dict(source)


def add_source(
    workspace: Any,
    name: Any,
    *,
    kind: Any,
    town: Any = "",
    legal_basis: Any,
    rules: Any,
    rules_checked: bool = False,
    finds: Sequence[Any] = (),
    season_months: Optional[Sequence[Any]] = None,
    season_note: Any = "",
    lat: Any = None,
    lon: Any = None,
    contact: Any = "",
    now: Optional[date] = None,
) -> Dict[str, Any]:
    if not rules_checked:
        raise Round6Error(
            "Read the site's rules and confirm with --rules-checked before saving it. OffGrid cannot decide whether a site is legal for you."
        )
    kind_key = str(kind or "").strip().lower()
    if kind_key not in KINDS:
        raise Round6Error("kind must be one of: " + ", ".join(sorted(KINDS)))
    basis_key = str(legal_basis or "").strip().lower()
    if basis_key not in LEGAL_BASIS:
        raise Round6Error("legal basis must be one of: " + ", ".join(sorted(LEGAL_BASIS)))
    lat_value = None if lat in (None, "") else as_number(lat, "latitude", low=-90, high=90)
    lon_value = None if lon in (None, "") else as_number(lon, "longitude", low=-180, high=180)
    if (lat_value is None) != (lon_value is None):
        raise Round6Error("give both latitude and longitude, or neither")
    months: List[int] = []
    if season_months:
        for item in season_months:
            try:
                month = int(item)
            except (TypeError, ValueError):
                raise Round6Error("season months must be whole numbers from 1 to 12") from None
            if month < 1 or month > 12:
                raise Round6Error("season months must be whole numbers from 1 to 12")
            if month not in months:
                months.append(month)
        months.sort()
    clean_name = clean_text(name, 80, "name", required=True)
    data = _load(workspace)
    source_id = slug(clean_name, "source id")
    base_id, counter = source_id, 2
    while source_id in data["sources"]:
        source_id = f"{base_id}-{counter}"
        counter += 1
    clean_finds = [clean_text(item, 60, "find") for item in finds if str(item or "").strip()][:12]
    if not clean_finds:
        clean_finds = list(KINDS[kind_key]["typical_finds"])
    record = {
        "id": source_id,
        "name": clean_name,
        "kind": kind_key,
        "kind_label": KINDS[kind_key]["label"],
        "town": clean_text(town, 80, "town"),
        "legal_basis": basis_key,
        "legal_basis_label": LEGAL_BASIS[basis_key],
        "rules": clean_text(rules, 400, "rules", required=True),
        "rules_checked": True,
        "rules_checked_on": (now or today()).isoformat(),
        "finds": clean_finds,
        "season_months": months,
        "season_note": clean_text(season_note or KINDS[kind_key]["season_note"], 200, "season note"),
        "lat": lat_value,
        "lon": lon_value,
        "contact": clean_text(contact, 120, "contact"),
        "added_at": now_iso(),
    }
    data["sources"][source_id] = record
    _save(workspace, data)
    return record


def _haversine_km(a: Mapping[str, Any], b: Mapping[str, Any]) -> Optional[float]:
    if a.get("lat") is None or a.get("lon") is None or b.get("lat") is None or b.get("lon") is None:
        return None
    lat1, lon1 = math.radians(float(a["lat"])), math.radians(float(a["lon"]))
    lat2, lon2 = math.radians(float(b["lat"])), math.radians(float(b["lon"]))
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6371.0088 * 2 * math.asin(min(1.0, math.sqrt(h)))


def _route_order(sources: List[Dict[str, Any]], start: Optional[Tuple[float, float]]) -> Tuple[List[Dict[str, Any]], float, bool]:
    if not sources:
        return [], 0.0, True
    with_coords = [item for item in sources if item.get("lat") is not None and item.get("lon") is not None]
    if len(with_coords) == len(sources) and start is not None:
        remaining = list(sources)
        ordered: List[Dict[str, Any]] = []
        cursor: Mapping[str, Any] = {"lat": start[0], "lon": start[1]}
        total = 0.0
        while remaining:
            best = min(remaining, key=lambda item: (_haversine_km(cursor, item), item["id"]))
            leg = _haversine_km(cursor, best) or 0.0
            total += leg
            ordered.append(best)
            remaining.remove(best)
            cursor = best
        return ordered, total, True
    # Without a full coordinate set, use the saved order grouped by town.
    ordered = sorted(sources, key=lambda item: (str(item.get("town") or "").lower(), item["id"]))
    return ordered, 0.0, False


def _start_coords(start: Any) -> Optional[Tuple[float, float]]:
    if isinstance(start, str) and "," in start:
        left, right = start.split(",", 1)
        try:
            lat, lon = as_number(left, "start latitude", low=-90, high=90), as_number(right, "start longitude", low=-180, high=180)
            return lat, lon
        except Round6Error:
            return None
    if isinstance(start, Mapping) and start.get("lat") is not None and start.get("lon") is not None:
        return float(start["lat"]), float(start["lon"])
    return None


def plan_route(
    workspace: Any,
    *,
    start: Any = "",
    month: Optional[int] = None,
    round_trip: bool = False,
    fuel_efficiency: Any = None,
    efficiency_unit: str = "mpg",
    now: Optional[date] = None,
) -> Dict[str, Any]:
    month_value = int(month) if month is not None else (now or today()).month
    if month_value < 1 or month_value > 12:
        raise Round6Error("month must be 1 to 12")
    sources = list_sources(workspace)
    if not sources:
        raise Round6Error("No legal salvage sources saved yet. Run offgrid scavenger-route add SOURCE ... first.")
    coords = _start_coords(start)
    ordered, one_way_km, distance_known = _route_order(sources, coords)
    total_km = one_way_km
    if distance_known and round_trip and ordered:
        back = _haversine_km(ordered[-1], {"lat": coords[0], "lon": coords[1]}) if coords else None
        if back is not None:
            total_km += back
    unit = str(efficiency_unit or "mpg").strip().lower()
    if unit not in ("mpg", "l_per_100km"):
        raise Round6Error("efficiency unit must be mpg or l_per_100km")
    fuel = None
    efficiency = None
    if fuel_efficiency not in (None, ""):
        efficiency = as_number(fuel_efficiency, "fuel efficiency", allow_zero=False)
        if not distance_known:
            raise Round6Error("Add latitude and longitude to every source and give start=latitude,longitude to estimate fuel.")
        if unit == "mpg":
            fuel = {"amount": round((total_km / 1.609344) / efficiency, 2), "unit": "gal"}
        else:
            fuel = {"amount": round((total_km / 100.0) * efficiency, 2), "unit": "L"}
    stops = []
    for index, item in enumerate(ordered, start=1):
        season_ok = (not item.get("season_months")) or month_value in item["season_months"]
        stops.append(
            {
                "order": index,
                "id": item["id"],
                "name": item["name"],
                "town": item.get("town", ""),
                "kind": item.get("kind_label", item.get("kind", "")),
                "finds": list(item.get("finds") or []),
                "season_ok": season_ok,
                "season_note": item.get("season_note", ""),
                "rules": item.get("rules", ""),
                "legal_basis": item.get("legal_basis_label", ""),
                "contact": item.get("contact", ""),
                "lat": item.get("lat"),
                "lon": item.get("lon"),
            }
        )
    warnings = []
    if not distance_known:
        warnings.append("Latitude and longitude are missing for some sources, so no distance or fuel estimate was made.")
    out_of_season = [stop["name"] for stop in stops if not stop["season_ok"]]
    if out_of_season:
        warnings.append("Out of season this month: " + ", ".join(out_of_season) + ". Call first before you drive.")
    return {
        "schema": SCHEMA,
        "month": month_value,
        "start": str(start or ""),
        "round_trip": bool(round_trip),
        "stops": stops,
        "stop_count": len(stops),
        "distance_km_one_way": round(one_way_km, 2) if distance_known else None,
        "distance_km_total": round(total_km, 2) if distance_known else None,
        "distance_known": distance_known,
        "fuel_estimate": fuel,
        "fuel_efficiency": efficiency,
        "efficiency_unit": unit,
        "warnings": warnings,
        "note": "Distances are straight-line estimates, not driving directions. Check roads, access, hours, and site rules before you go.",
        "safety": safety_cards.get_card("salvage"),
    }


def format_route(plan: Mapping[str, Any]) -> List[str]:
    lines = [
        f"Scavenger route for month {plan['month']}: {plan['stop_count']} legal source(s)",
        f"  {plan['note']}",
    ]
    if plan["distance_known"]:
        lines.append(
            f"  Distance: {plan['distance_km_one_way']} km one way, {plan['distance_km_total']} km planned"
            + (" (round trip)" if plan["round_trip"] else "")
        )
    if plan.get("fuel_estimate"):
        lines.append(
            f"  Fuel estimate: {plan['fuel_estimate']['amount']} {plan['fuel_estimate']['unit']} "
            f"(assumes {plan['fuel_efficiency']} {plan['efficiency_unit']}; no fuel price used)"
        )
    for stop in plan["stops"]:
        season = "in season" if stop["season_ok"] else "OUT OF SEASON this month"
        lines.append(f"  {stop['order']}. {stop['name']} - {stop['town'] or 'town not set'} ({stop['kind']}, {season})")
        lines.append(f"     Legal basis: {stop['legal_basis']}. Rules: {stop['rules']}")
        lines.append(f"     Typical finds: {', '.join(stop['finds'])}")
        if stop["season_note"]:
            lines.append(f"     Season note: {stop['season_note']}")
    for warning in plan.get("warnings") or []:
        lines.append(f"  Note: {warning}")
    lines.extend(safety_cards.format_card(plan["safety"]))
    return lines


def export_route_map(workspace: Any, plan: Mapping[str, Any], output: Any) -> Dict[str, Any]:
    stops = [stop for stop in plan.get("stops") or [] if stop.get("lat") is not None and stop.get("lon") is not None]
    if len(stops) != len(plan.get("stops") or []) or not stops:
        raise Round6Error("A map needs latitude and longitude for every stop. Add them with scavenger-route add.")
    target = Path(output).expanduser()
    if target.exists():
        raise Round6Error(f"refusing to overwrite existing file {target}")
    if target.suffix.lower() not in (".html", ".htm"):
        target = target.with_suffix(".html")
    if target.exists():
        raise Round6Error(f"refusing to overwrite existing file {target}")
    lats = [float(stop["lat"]) for stop in stops]
    lons = [float(stop["lon"]) for stop in stops]
    span_lat = max(max(lats) - min(lats), 0.02)
    span_lon = max(max(lons) - min(lons), 0.02)
    pad_lat, pad_lon = span_lat * 0.15, span_lon * 0.15
    width, height, margin = 720, 460, 50

    def xy(stop: Mapping[str, Any]) -> Tuple[float, float]:
        x = margin + (float(stop["lon"]) - (min(lons) - pad_lon)) / (span_lon + 2 * pad_lon) * (width - 2 * margin)
        y = height - margin - (float(stop["lat"]) - (min(lats) - pad_lat)) / (span_lat + 2 * pad_lat) * (height - 2 * margin)
        return x, y

    points = [xy(stop) for stop in stops]
    polyline = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    marks = []
    lines = []
    for stop, (x, y) in zip(stops, points):
        label = html.escape(f"{stop['order']}. {stop['name']}")
        season = "" if stop.get("season_ok") else " (out of season)"
        marks.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="9" fill="#435a2f" stroke="#f7f5ee" stroke-width="2"/>')
        marks.append(f'<text x="{x + 12:.1f}" y="{y + 4:.1f}" font-size="13" fill="#1f2a18">{label}{season}</text>')
        lines.append(f"<li>{label} - {html.escape(stop.get('town') or '')}</li>")
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Scavenger route sketch</title>
<style>body{{font-family:system-ui,sans-serif;margin:24px;background:#f7f5ee;color:#1f2a18}}svg{{max-width:100%;border:1px solid #9aa88a;background:#fff}}li{{margin:4px 0}}</style></head>
<body><h1>Scavenger route sketch (offline, schematic)</h1>
<p>Month {int(plan['month'])}. Not for navigation. Check roads, access, hours, and site rules locally. Map lines are straight-line sketches, not driving routes.</p>
<svg viewBox="0 0 {width} {height}" role="img" aria-label="Schematic map of saved scavenge stops">
<polyline points="{polyline}" fill="none" stroke="#435a2f" stroke-width="3" stroke-dasharray="8 5"/>
{''.join(marks)}
</svg>
<h2>Stops</h2><ol>{''.join(lines)}</ol>
<p>{html.escape(str(plan.get('note') or ''))}</p>
<p>{html.escape(safety_cards.get_card('salvage')['stop_line'])}</p>
</body></html>
"""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(page, encoding="utf-8")
    except OSError as exc:
        raise Round6Error(f"could not write route map: {exc}") from None
    return {"ok": True, "map_file": str(target), "stop_count": len(stops), "note": "Offline schematic only; not for navigation."}


def add_passport_entry(
    workspace: Any,
    *,
    source: Any,
    item: Any,
    condition: Any = "",
    safety_note: Any = "",
    found_on: Any = None,
    now: Optional[date] = None,
) -> Dict[str, Any]:
    data = _load(workspace)
    entry = {
        "id": f"passport-{len(data['passport']) + 1}",
        "found_on": (parse_date(found_on, "found on") if found_on else (now or today())).isoformat(),
        "source": clean_text(source, 80, "source", required=True),
        "item": clean_text(item, 120, "item", required=True),
        "condition": clean_text(condition, 160, "condition"),
        "safety_note": clean_text(safety_note, 240, "safety note"),
        "recorded_at": now_iso(),
    }
    data["passport"].append(entry)
    _save(workspace, data)
    return entry


def passport(workspace: Any) -> List[Dict[str, Any]]:
    return [dict(item) for item in _load(workspace)["passport"]]


def format_passport(entries: Sequence[Mapping[str, Any]]) -> List[str]:
    if not entries:
        return ["Salvage passport is empty. Add your first find with: offgrid scavenger-route passport-add --source SITE --item PART"]
    lines = [f"Salvage passport: {len(entries)} find(s)"]
    for entry in entries:
        lines.append(
            f"  - {entry['found_on']} {entry['item']} from {entry['source']}"
            + (f" ({entry['condition']})" if entry.get("condition") else "")
        )
        if entry.get("safety_note"):
            lines.append(f"      Safety note: {entry['safety_note']}")
    return lines
