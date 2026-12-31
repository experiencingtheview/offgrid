"""Heritage Seed Story Keeper: seed provenance, grow notes, and stories.

Stores what you know about a seed variety and the people and places behind it.
Nothing is shared automatically. Cards and exports are plain local files.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from . import round14_common as common

FILENAME = "seed_stories.json"


SeedError = common.Round14Error


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"seeds": {}, "next_seed": 1, "next_story": 1, "next_note": 1})


def _seed(state: Dict[str, Any], seed_id: str) -> Dict[str, Any]:
    key = common.slug(seed_id, "seed id")
    if key not in state.get("seeds", {}):
        raise SeedError(f"unknown seed id: {seed_id}")
    return state["seeds"][key]


def add_seed(
    workspace: Any,
    name: str,
    crop: str,
    *,
    source: str = "",
    year: Any = None,
    origin: str = "",
    keeper: str = "",
    traits: str = "",
    story: str = "",
) -> Dict[str, Any]:
    clean_name = common.clean_text(name, 80, "seed name", required=True)
    clean_crop = common.clean_text(crop, 60, "crop", required=True)
    state = _state(workspace)
    base = common.slug(clean_name, "seed name")
    seed_id = base
    suffix = 2
    while seed_id in state.get("seeds", {}):
        seed_id = f"{base}-{suffix}"
        suffix += 1
    seed_year = None
    if year not in (None, ""):
        seed_year = int(common.as_number(year, "year", low=1500, high=2200))
    entry: Dict[str, Any] = {
        "id": seed_id,
        "name": clean_name,
        "crop": clean_crop,
        "source": common.clean_text(source, 120, "source"),
        "year": seed_year,
        "origin": common.clean_text(origin, 160, "origin"),
        "keeper": common.clean_text(keeper, 80, "keeper"),
        "traits": common.clean_text(traits, 300, "traits"),
        "story_ids": [],
        "note_ids": [],
        "created_at": common.now_iso(),
    }
    state.setdefault("seeds", {})[seed_id] = entry
    if str(story or "").strip():
        add_story(workspace, seed_id, "Origin story", story, on=None, _state_data=state)
    common.save_state(workspace, FILENAME, state)
    return {"message": f"Seed saved: {seed_id} ({clean_crop}).", "seed": state["seeds"][seed_id]}


def add_story(
    workspace: Any,
    seed_id: str,
    title: str,
    body: str,
    *,
    told_by: str = "",
    on: Any = None,
    _state_data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    state = _state_data if _state_data is not None else _state(workspace)
    seed = _seed(state, seed_id)
    clean_title = common.clean_text(title, 120, "story title", required=True)
    clean_body = common.clean_long_text(body, 4000, "story", required=True)
    story_id = f"story-{int(state.get('next_story', 1))}"
    state["next_story"] = int(state.get("next_story", 1)) + 1
    record = {
        "id": story_id,
        "seed_id": seed["id"],
        "title": clean_title,
        "body": clean_body,
        "told_by": common.clean_text(told_by, 80, "told by"),
        "on": common.human_date(on) if on else common.today().isoformat(),
        "saved_at": common.now_iso(),
    }
    state.setdefault("stories", {})[story_id] = record
    seed.setdefault("story_ids", []).append(story_id)
    if _state_data is None:
        common.save_state(workspace, FILENAME, state)
    return {"message": f"Story saved for {seed['name']}: {clean_title}", "story": record}


def add_note(
    workspace: Any,
    seed_id: str,
    year: Any,
    note: str,
    *,
    outcome: str = "",
) -> Dict[str, Any]:
    state = _state(workspace)
    seed = _seed(state, seed_id)
    clean_year = int(common.as_number(year, "grow year", low=1900, high=2200))
    clean_note = common.clean_long_text(note, 1200, "grow note", required=True)
    note_id = f"note-{int(state.get('next_note', 1))}"
    state["next_note"] = int(state.get("next_note", 1)) + 1
    record = {
        "id": note_id,
        "seed_id": seed["id"],
        "year": clean_year,
        "note": clean_note,
        "outcome": common.clean_text(outcome, 300, "outcome"),
        "saved_at": common.now_iso(),
    }
    state.setdefault("notes", {})[note_id] = record
    seed.setdefault("note_ids", []).append(note_id)
    common.save_state(workspace, FILENAME, state)
    return {"message": f"Grow note saved for {seed['name']} ({clean_year}).", "note": record}


def list_seeds(workspace: Any) -> List[Dict[str, Any]]:
    state = _state(workspace)
    return [state["seeds"][key] for key in sorted(state.get("seeds", {}))]


def seed_detail(workspace: Any, seed_id: str) -> Dict[str, Any]:
    state = _state(workspace)
    seed = _seed(state, seed_id)
    stories = [state.get("stories", {})[sid] for sid in seed.get("story_ids", []) if sid in state.get("stories", {})]
    notes = [state.get("notes", {})[nid] for nid in seed.get("note_ids", []) if nid in state.get("notes", {})]
    return {"seed": seed, "stories": stories, "notes": notes, "shared": False}


def card_text(workspace: Any, seed_id: str) -> Dict[str, Any]:
    detail = seed_detail(workspace, seed_id)
    seed = detail["seed"]
    lines = [
        f"HERITAGE SEED CARD: {seed['name']} ({seed['crop']})",
        f"Source: {seed['source'] or 'not recorded'}  |  Year: {seed['year'] or 'not recorded'}",
        f"Origin: {seed['origin'] or 'not recorded'}  |  Keeper: {seed['keeper'] or 'not recorded'}",
        f"Traits: {seed['traits'] or 'not recorded'}",
    ]
    for story in detail["stories"]:
        lines.append("")
        lines.append(f"Story: {story['title']} (told by {story['told_by'] or 'unknown'}, {story['on']})")
        lines.append(story["body"])
    for note in detail["notes"]:
        lines.append("")
        lines.append(f"Grow note {note['year']}: {note['note']}" + (f" Outcome: {note['outcome']}" if note["outcome"] else ""))
    lines.append("")
    lines.append("Sharing note: share this card only with people you choose. Check current local seed-sharing rules and never share treated seed.")
    return {"seed_id": seed["id"], "title": f"{seed['name']} ({seed['crop']})", "text": "\n".join(lines), "note": "Sharing note: share only with people you choose. Check current local seed-sharing rules and never share treated seed."}


def export_cards(workspace: Any, output: Any) -> Dict[str, Any]:
    path = Path(output).expanduser()
    if path.exists():
        raise SeedError(f"refusing to overwrite existing file: {path}")
    seeds = list_seeds(workspace)
    if not seeds:
        raise SeedError("no seeds saved yet; add a seed first")
    parts = ["# Heritage Seed Story Cards", "", "Local export. Share only with people you choose. Check current local seed-sharing rules and never share treated seed.", ""]
    for seed in seeds:
        parts.append(card_text(workspace, seed["id"])["text"])
        parts.append("\n---\n")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(parts), encoding="utf-8")
    except OSError as exc:
        raise SeedError(f"could not write export file: {exc}") from None
    return {"message": f"Seed story cards exported: {path}", "export_file": str(path), "seeds": len(seeds)}


def format_list(rows: List[Mapping[str, Any]]) -> List[str]:
    lines = [f"Saved seeds: {len(rows)}"]
    for row in rows:
        lines.append(f"  {row['id']}: {row['name']} ({row['crop']}); source {row['source'] or 'not recorded'}; stories {len(row.get('story_ids', []))}; grow notes {len(row.get('note_ids', []))}")
    if not rows:
        lines.append("  None yet. Add one with: offgrid seed-stories add \"Name\" \"Crop\" --source \"...\" --story \"...\"")
    return lines


def format_detail(detail: Mapping[str, Any]) -> List[str]:
    seed = detail["seed"]
    lines = [
        f"Seed {seed['id']}: {seed['name']} ({seed['crop']})",
        f"  Source: {seed['source'] or 'not recorded'}; year: {seed['year'] or 'not recorded'}; origin: {seed['origin'] or 'not recorded'}; keeper: {seed['keeper'] or 'not recorded'}",
        f"  Traits: {seed['traits'] or 'not recorded'}",
    ]
    for story in detail["stories"]:
        lines.append(f"  Story {story['id']}: {story['title']} (told by {story['told_by'] or 'unknown'}, {story['on']})")
        lines.append("    " + story["body"].replace("\n", "\n    "))
    for note in detail["notes"]:
        lines.append(f"  Grow note {note['id']} ({note['year']}): {note['note']}" + (f" Outcome: {note['outcome']}" if note["outcome"] else ""))
    if not detail["stories"]:
        lines.append("  No stories saved yet.")
    lines.append("  Sharing: nothing is sent automatically. Check current local seed-sharing rules and never share treated seed.")
    return lines
