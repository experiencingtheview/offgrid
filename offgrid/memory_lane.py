"""Memory Lane Mapper: private local places and stories.

Places, coordinates, and stories stay in private local state under
``.offgrid/round10``. Nothing is published or uploaded. Export writes a new
local Markdown file and leaves coordinates out unless you explicitly ask for
them. No accounts, cloud, or map service are used.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from . import round10_common as common

FILENAME = "memory_lane.json"


class MemoryLaneError(common.Round10Error):
    pass


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"places": {}, "stories": {}, "next_place": 1, "next_story": 1})


def _find_place(state: Mapping[str, Any], ref: Any) -> Dict[str, Any]:
    key = str(ref or "").strip().lower()
    places = state.get("places") or {}
    if key in places:
        return places[key]
    for place in places.values():
        if place["name"].casefold() == key:
            return place
    raise MemoryLaneError(f"no place {ref!r}. Run: offgrid memory-lane list")


def add_place(
    workspace: Any,
    name: str,
    *,
    description: str = "",
    lat: Any = None,
    lon: Any = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    clean_name = common.clean_text(name, 100, "place name", required=True)
    if (lat in (None, "")) != (lon in (None, "")):
        raise MemoryLaneError("give both latitude and longitude, or neither")
    latitude = longitude = None
    if lat not in (None, ""):
        latitude = common.as_number(lat, "latitude", low=-90.0, high=90.0)
        longitude = common.as_number(lon, "longitude", low=-180.0, high=180.0)
    state = _state(workspace)
    if any(place["name"].casefold() == clean_name.casefold() for place in (state.get("places") or {}).values()):
        raise MemoryLaneError(f"a place named {clean_name!r} already exists")
    place_id = f"place-{int(state.get('next_place', 1))}"
    state["next_place"] = int(state.get("next_place", 1)) + 1
    row = {
        "id": place_id,
        "name": clean_name,
        "description": common.clean_long_text(description, 1500, "description"),
        "lat": round(latitude, 6) if latitude is not None else None,
        "lon": round(longitude, 6) if longitude is not None else None,
        "has_coordinates": latitude is not None,
        "created_at": common.now_iso(now),
    }
    state.setdefault("places", {})[place_id] = row
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Private place saved: {place_id} {clean_name}.",
        "place": row,
        "note": "Kept private on this computer. Coordinates are left out of exports unless you ask for them.",
    }


def add_story(
    workspace: Any,
    place: Any,
    title: str,
    body: str,
    *,
    told_by: str = "",
    year: Any = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    state = _state(workspace)
    target = _find_place(state, place)
    clean_title = common.clean_text(title, 140, "story title", required=True)
    clean_body = common.clean_long_text(body, 5000, "story", required=True)
    year_value = None
    if year not in (None, ""):
        number = common.as_number(year, "year", low=1.0, high=9999.0)
        year_value = int(number)
    story_id = f"story-{int(state.get('next_story', 1))}"
    state["next_story"] = int(state.get("next_story", 1)) + 1
    row = {
        "id": story_id,
        "place_id": target["id"],
        "place_name": target["name"],
        "title": clean_title,
        "body": clean_body,
        "told_by": common.clean_text(told_by, 80, "told by"),
        "year": year_value,
        "created_at": common.now_iso(now),
    }
    state.setdefault("stories", {})[story_id] = row
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Private story saved: {story_id} \"{clean_title}\" for {target['name']}.",
        "story": row,
        "note": "This story stays local until you export or copy it yourself.",
    }


def list_places(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    stories = list((state.get("stories") or {}).values())
    rows = []
    for key in sorted(state.get("places") or {}):
        place = state["places"][key]
        count = sum(1 for story in stories if story["place_id"] == place["id"])
        rows.append({"id": place["id"], "name": place["name"], "description": place["description"], "has_coordinates": place["has_coordinates"], "stories": count})
    return {"places": rows, "count": len(rows), "stories": len(stories), "note": "Private local places and stories. No map service or upload is used."}


def show_place(workspace: Any, place: Any) -> Dict[str, Any]:
    state = _state(workspace)
    row = _find_place(state, place)
    stories = [story for story in (state.get("stories") or {}).values() if story["place_id"] == row["id"]]
    return {"place": row, "stories": stories, "count": len(stories)}


def _story_markdown(story: Mapping[str, Any]) -> List[str]:
    by = f" — told by {story['told_by']}" if story.get("told_by") else ""
    year = f" ({story['year']})" if story.get("year") else ""
    lines = [f"### {story['title']}{year}{by}", "", story["body"], ""]
    return lines


def export_stories(workspace: Any, output: Any, *, include_coordinates: bool = False) -> Dict[str, Any]:
    path = Path(str(output or "")).expanduser()
    if not str(output or "").strip():
        raise MemoryLaneError("give a new Markdown file path: offgrid memory-lane export ~/Desktop/memory-lane.md")
    if path.exists():
        raise MemoryLaneError(f"refusing to overwrite existing file: {path}")
    state = _state(workspace)
    places = [state["places"][key] for key in sorted(state.get("places") or {})]
    stories = list((state.get("stories") or {}).values())
    lines = [
        "# Memory Lane Stories (private copy)",
        "",
        "This file is a private local copy. OffGrid did not upload or publish it. Share it only if you choose.",
        "Coordinates are " + ("included because you asked." if include_coordinates else "left out. Re-run with --include-coordinates if you want them in this private file."),
        "",
    ]
    for place in places:
        lines.append(f"## {place['name']}")
        if place.get("description"):
            lines.append(place["description"])
        if include_coordinates and place.get("has_coordinates"):
            lines.append(f"Coordinates: {place['lat']}, {place['lon']}")
        lines.append("")
        place_stories = [story for story in stories if story["place_id"] == place["id"]]
        if not place_stories:
            lines.append("_No stories saved for this place yet._")
            lines.append("")
        for story in place_stories:
            lines.extend(_story_markdown(story))
    orphan = [story for story in stories if story["place_id"] not in (state.get("places") or {})]
    if orphan:
        lines.append("## Other stories")
        lines.append("")
        for story in orphan:
            lines.extend(_story_markdown(story))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    except OSError as exc:
        raise MemoryLaneError(f"could not write export: {exc}") from None
    return {
        "message": f"Private story book saved: {path} ({len(places)} places, {len(stories)} stories).",
        "file": str(path),
        "places": len(places),
        "stories": len(stories),
        "coordinates_included": bool(include_coordinates),
        "note": "OffGrid did not upload or publish this file.",
    }


def status(workspace: Any) -> Dict[str, Any]:
    listing = list_places(workspace)
    return {
        "configured": bool(listing["places"] or listing["stories"]),
        "places": listing["count"],
        "stories": listing["stories"],
        "coordinates_stored": any(row.get("has_coordinates") for row in (state_places(workspace))),
        "note": "Local private memories only. Export is manual and leaves coordinates out by default.",
    }


def state_places(workspace: Any) -> List[Dict[str, Any]]:
    state = _state(workspace)
    return [state["places"][key] for key in sorted(state.get("places") or {})]


def format_place(report: Mapping[str, Any]) -> List[str]:
    place = report["place"]
    lines = [f"{place['id']}: {place['name']}" + (f" at {place['lat']}, {place['lon']}" if place.get("has_coordinates") else "") + " (private)"]
    if place.get("description"):
        lines.append("  " + place["description"])
    for story in report.get("stories") or []:
        lines.append(f"  Story {story['id']}: {story['title']}" + (f" ({story['year']})" if story.get("year") else "") + (f" - told by {story['told_by']}" if story.get("told_by") else ""))
        lines.append("    " + story["body"])
    if not report.get("stories"):
        lines.append("  No stories saved for this place yet.")
    return lines


def format_list(report: Mapping[str, Any]) -> List[str]:
    lines = ["Memory Lane Mapper (private)"]
    if not report["places"]:
        lines.append("  No places yet. Run: offgrid memory-lane add-place \"Old porch\" --description \"...\"")
    for row in report["places"]:
        lines.append(f"  {row['id']}: {row['name']} ({row['stories']} stories)" + (" [coordinates stored privately]" if row["has_coordinates"] else ""))
    lines.append(f"Places: {report['count']}, stories: {report['stories']}. " + report["note"])
    return lines
