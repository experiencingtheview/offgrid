"""Workshop Project Planner: salvage-first materials and safe task order.

Materials default to salvaged or scrap. A new part needs a short recorded
reason so salvage comes first. The planner uses no prices and gives no
structural, electrical, or fuel-system design approval.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from . import round14_common as common
from . import safety_cards

FILENAME = "workshop_projects.json"
SOURCES = ("scavenged", "scrap", "reused", "new")
SOURCE_RANK = {"scavenged": 0, "scrap": 1, "reused": 2, "new": 3}
SOURCE_LABELS = {
    "scavenged": "Salvaged (free or reuse site)",
    "scrap": "Scrap or offcut",
    "reused": "Reused from your own stock",
    "new": "New part (reason recorded)",
}
GENERAL_CARD = "salvage"


WorkshopError = common.Round14Error


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"projects": {}, "next_project": 1, "next_material": 1, "next_step": 1})


def _project(state: Dict[str, Any], project_id: str) -> Dict[str, Any]:
    key = str(project_id or "").strip().lower()
    if key not in state.get("projects", {}):
        raise WorkshopError(f"unknown project id: {project_id}")
    return state["projects"][key]


def create_project(workspace: Any, name: str, *, goal: str = "", safety_card: str = "") -> Dict[str, Any]:
    clean_name = common.clean_text(name, 100, "project name", required=True)
    card_id = str(safety_card or "").strip().lower()
    if card_id:
        try:
            safety_cards.get_card(card_id)
        except ValueError as exc:
            raise WorkshopError(str(exc)) from None
    state = _state(workspace)
    project_id = f"project-{int(state.get('next_project', 1))}"
    state["next_project"] = int(state.get("next_project", 1)) + 1
    record = {
        "id": project_id,
        "name": clean_name,
        "goal": common.clean_text(goal, 500, "goal"),
        "safety_card": card_id or "machinery",
        "materials": [],
        "steps": [],
        "created_at": common.now_iso(),
    }
    state.setdefault("projects", {})[project_id] = record
    common.save_state(workspace, FILENAME, state)
    return {"message": f"Project saved: {project_id} - {clean_name}", "project": record}


def add_material(
    workspace: Any,
    project_id: str,
    name: str,
    *,
    quantity: Any = 1,
    unit: str = "pcs",
    source: str = "scavenged",
    why_new: str = "",
    notes: str = "",
) -> Dict[str, Any]:
    state = _state(workspace)
    project = _project(state, project_id)
    clean_name = common.clean_text(name, 100, "material name", required=True)
    qty = common.as_number(quantity, "quantity", low=0.001, high=100000.0)
    src = str(source or "scavenged").strip().lower()
    if src not in SOURCES:
        raise WorkshopError(f"source must be one of: {', '.join(SOURCES)}")
    reason = common.clean_text(why_new, 300, "why new")
    if src == "new" and not reason:
        raise WorkshopError("salvage first: a new part needs a short reason. Add --why-new \"why no salvaged option works\".")
    mat_id = f"mat-{int(state.get('next_material', 1))}"
    state["next_material"] = int(state.get("next_material", 1)) + 1
    record = {
        "id": mat_id,
        "name": clean_name,
        "quantity": qty,
        "unit": common.clean_text(unit, 20, "unit", required=True),
        "source": src,
        "why_new": reason,
        "notes": common.clean_text(notes, 300, "notes"),
        "have": False,
    }
    project.setdefault("materials", []).append(record)
    common.save_state(workspace, FILENAME, state)
    return {"message": f"Material added to {project['name']}: {qty:g} {record['unit']} {clean_name} ({src}).", "material": record}


def add_step(workspace: Any, project_id: str, text: str, *, safety_card: str = "") -> Dict[str, Any]:
    state = _state(workspace)
    project = _project(state, project_id)
    clean = common.clean_text(text, 240, "step", required=True)
    card_id = str(safety_card or "").strip().lower()
    if card_id:
        try:
            safety_cards.get_card(card_id)
        except ValueError as exc:
            raise WorkshopError(str(exc)) from None
    step_id = f"step-{int(state.get('next_step', 1))}"
    state["next_step"] = int(state.get("next_step", 1)) + 1
    record = {"id": step_id, "text": clean, "done": False, "safety_card": card_id}
    project.setdefault("steps", []).append(record)
    common.save_state(workspace, FILENAME, state)
    return {"message": f"Step added to {project['name']}: {step_id} - {clean}", "step": record}


def mark_material(workspace: Any, project_id: str, material_id: str, *, have: bool = True) -> Dict[str, Any]:
    state = _state(workspace)
    project = _project(state, project_id)
    for row in project.get("materials", []):
        if row["id"] == material_id:
            row["have"] = bool(have)
            common.save_state(workspace, FILENAME, state)
            return {"message": f"Material {material_id} marked {'have' if have else 'still needed'}.", "material": row}
    raise WorkshopError(f"unknown material id: {material_id}")


def complete_step(workspace: Any, project_id: str, step_id: str, *, done: bool = True) -> Dict[str, Any]:
    state = _state(workspace)
    project = _project(state, project_id)
    for row in project.get("steps", []):
        if row["id"] == step_id:
            row["done"] = bool(done)
            common.save_state(workspace, FILENAME, state)
            return {"message": f"Step {step_id} marked {'done' if done else 'not done'}.", "step": row}
    raise WorkshopError(f"unknown step id: {step_id}")


def plan(workspace: Any, project_id: str) -> Dict[str, Any]:
    state = _state(workspace)
    project = _project(state, project_id)
    materials = sorted(project.get("materials", []), key=lambda row: (SOURCE_RANK.get(row["source"], 9), not row["have"], row["id"]))
    counts = {src: 0 for src in SOURCES}
    for row in materials:
        counts[row["source"]] = counts.get(row["source"], 0) + 1
    cards = [safety_cards.get_card(GENERAL_CARD)]
    wanted = [project.get("safety_card") or "machinery"] + [row["safety_card"] for row in project.get("steps", []) if row.get("safety_card")]
    seen = {GENERAL_CARD}
    for card_id in wanted:
        if card_id and card_id not in seen:
            try:
                cards.append(safety_cards.get_card(card_id))
                seen.add(card_id)
            except ValueError:
                pass
    prompts = [
        "Collect salvaged, scrap, and reused parts first. Check repair shops, reuse sites, and your own scrap pile.",
        "Ask the site owner or staff before taking anything. Follow the salvage safety card.",
        "Write a reason for every new part. Buy new only after no safe salvaged option works.",
        "Do not use a salvaged part if it is cracked, bent, burned, or from a safety-critical system without a qualified check.",
    ]
    return {
        "schema": "offgrid.workshop-plan/1",
        "project": project,
        "materials_ordered": materials,
        "counts": counts,
        "salvage_first": [row for row in materials if row["source"] in ("scavenged", "scrap", "reused")],
        "new_parts": [row for row in materials if row["source"] == "new"],
        "steps": project.get("steps", []),
        "prompts": prompts,
        "safety": cards,
        "note": "No prices are used. Quantities and sources are your entries. This is a materials plan, not an engineering or code approval.",
    }


def status(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    projects = [state["projects"][key] for key in sorted(state.get("projects", {}))]
    return {"projects": projects, "count": len(projects)}


def format_plan(report: Mapping[str, Any]) -> List[str]:
    project = report["project"]
    lines = [
        f"Workshop Project: {project['name']} ({project['id']})",
        f"Goal: {project['goal'] or 'not recorded'}",
        "Salvage-first material plan:",
    ]
    if not report["materials_ordered"]:
        lines.append("  No materials listed yet. Add materials with: offgrid workshop-planner add-material PROJECT NAME --source scavenged")
    for row in report["materials_ordered"]:
        mark = "HAVE" if row["have"] else "NEED"
        lines.append(f"  [{mark}] {row['id']} {row['quantity']:g} {row['unit']} {row['name']} - {SOURCE_LABELS.get(row['source'], row['source'])}")
        if row["notes"]:
            lines.append("     Note: " + row["notes"])
        if row["why_new"]:
            lines.append("     Why new: " + row["why_new"])
    lines.append("Counts by source: " + ", ".join(f"{key} {report['counts'].get(key, 0)}" for key in SOURCES))
    lines.append("Salvage-first prompts:")
    lines.extend("  - " + item for item in report["prompts"])
    if report["steps"]:
        lines.append("Steps:")
        for row in report["steps"]:
            lines.append(f"  [{'DONE' if row['done'] else 'TODO'}] {row['id']}: {row['text']}" + (f" (safety card: {row['safety_card']})" if row["safety_card"] else ""))
    lines.append("Note: " + report["note"])
    for card in report["safety"]:
        lines.extend(safety_cards.format_card(card))
    return lines


def format_status(report: Mapping[str, Any]) -> List[str]:
    lines = [f"Workshop projects: {report['count']}"]
    for project in report["projects"]:
        have = sum(1 for row in project.get("materials", []) if row.get("have"))
        new = sum(1 for row in project.get("materials", []) if row.get("source") == "new")
        done = sum(1 for row in project.get("steps", []) if row.get("done"))
        lines.append(f"  {project['id']}: {project['name']} - materials {have}/{len(project.get('materials', []))} have (new parts {new}); steps {done}/{len(project.get('steps', []))} done")
    if not report["projects"]:
        lines.append("  None yet. Create one with: offgrid workshop-planner create \"Name\" --goal \"...\"")
    return lines
