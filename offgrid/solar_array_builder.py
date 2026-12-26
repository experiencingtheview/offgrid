"""Scavenged Solar Array Builder: mismatched panels kept separate and safe.

The builder groups panels only when every pair in a group has rated Vmp and
Imp within 5% of each other. Each group gets its own controller or MPPT input
and a conservative cold open-circuit voltage check (Voc x 1.25) against the
controller limit. Parallel strings are used only when you give the controller
current limit and Isc for every panel in the group; cold current is estimated
as Isc x 1.25. Panels that do not fit a full string or the current limit are
left unused instead of mixing string lengths. This is not a wiring diagram or
code compliance; a qualified installer must check the real array.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Mapping, Optional

from . import round10_common as common, safety_cards

FILENAME = "solar_array_builder.json"
COMPATIBILITY_TOLERANCE = 0.05
COLD_VOC_FACTOR = 1.25
COLD_ISC_FACTOR = 1.25


class ArrayBuilderError(common.Round10Error):
    pass


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"arrays": {}, "active": None, "next_array": 1})


def _card() -> Dict[str, Any]:
    return safety_cards.get_card("solar_panel")


def _active(state: Mapping[str, Any]) -> Dict[str, Any]:
    array_id = state.get("active")
    array = (state.get("arrays") or {}).get(array_id) if array_id else None
    if not array:
        raise ArrayBuilderError("no solar array project yet. Run: offgrid solar-array-builder new \"Camp array\" --max-voc 100")
    return array


def new_array(workspace: Any, name: str, *, max_controller_voc: Any, max_controller_amps: Any = None) -> Dict[str, Any]:
    clean_name = common.clean_text(name, 80, "array name", required=True)
    max_voc = common.as_number(max_controller_voc, "controller maximum voltage", low=10.0, high=1000.0)
    max_amps = None
    if max_controller_amps not in (None, ""):
        max_amps = round(common.as_number(max_controller_amps, "controller maximum current", low=0.1, high=200.0), 1)
    state = _state(workspace)
    array_id = f"array-{int(state.get('next_array', 1))}"
    state["next_array"] = int(state.get("next_array", 1)) + 1
    row = {
        "id": array_id,
        "name": clean_name,
        "max_controller_voc": round(max_voc, 1),
        "max_controller_amps": max_amps,
        "cold_voc_factor": COLD_VOC_FACTOR,
        "cold_isc_factor": COLD_ISC_FACTOR,
        "compatibility_tolerance": COMPATIBILITY_TOLERANCE,
        "panels": [],
        "next_panel": 1,
        "built": None,
        "created_at": common.now_iso(),
    }
    state.setdefault("arrays", {})[array_id] = row
    state["active"] = array_id
    common.save_state(workspace, FILENAME, state)
    amp_text = f" and current limit {max_amps:g} A" if max_amps is not None else " (no current limit set, so parallel strings will not be used)"
    return {
        "message": f"Array project saved: {array_id} {clean_name} with controller limit {max_voc:g} V{amp_text}.",
        "array": row,
        "safety": _card(),
        "note": "Cold Voc is estimated as Voc x 1.25 and cold current as Isc x 1.25. Check the real panel datasheet and ask a qualified installer.",
    }


def add_panel(
    workspace: Any,
    name: str,
    *,
    watts: Any,
    vmp: Any,
    imp: Any,
    voc: Any,
    isc: Any = None,
    condition: str = "",
) -> Dict[str, Any]:
    clean_name = common.clean_text(name, 80, "panel name", required=True)
    w = common.as_number(watts, "watts", low=1.0, high=2000.0)
    v_mp = common.as_number(vmp, "Vmp", low=0.5, high=200.0)
    i_mp = common.as_number(imp, "Imp", low=0.1, high=50.0)
    v_oc = common.as_number(voc, "Voc", low=v_mp, high=300.0)
    i_sc = common.as_number(isc, "Isc", low=i_mp, high=100.0) if isc not in (None, "") else None
    state = _state(workspace)
    array = _active(state)
    panel_id = f"panel-{int(array.get('next_panel', 1))}"
    array["next_panel"] = int(array.get("next_panel", 1)) + 1
    row = {
        "id": panel_id,
        "name": clean_name,
        "watts": round(w, 1),
        "vmp": round(v_mp, 2),
        "imp": round(i_mp, 2),
        "voc": round(v_oc, 2),
        "isc": round(i_sc, 2) if i_sc is not None else None,
        "condition": common.clean_text(condition, 200, "condition"),
    }
    array["panels"].append(row)
    array["built"] = None
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Panel {panel_id} added to {array['id']}: {clean_name} ({w:g} W, Vmp {v_mp:g} V, Imp {i_mp:g} A, Voc {v_oc:g} V).",
        "panel": row,
        "array": {"id": array["id"], "name": array["name"], "panel_count": len(array["panels"])},
        "note": "Test each scavenged panel first with offgrid solar-panel-doctor check. Add --isc too if you plan parallel strings.",
    }


def _compatible(ref: Mapping[str, Any], panel: Mapping[str, Any]) -> bool:
    for key in ("vmp", "imp"):
        base = float(ref[key])
        if abs(float(panel[key]) - base) / base > COMPATIBILITY_TOLERANCE:
            return False
    return True


def build(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    array = _active(state)
    panels = list(array.get("panels") or [])
    if not panels:
        raise ArrayBuilderError("add at least one panel first: offgrid solar-array-builder add-panel \"Old 100W\" --watts 100 --vmp 18 --imp 5.5 --voc 22")
    # Sort first so grouping does not depend on the order panels were added.
    ordered = sorted(panels, key=lambda p: (float(p["vmp"]), float(p["imp"]), str(p["id"])))
    groups: List[List[Dict[str, Any]]] = []
    for panel in ordered:
        placed = False
        for group in groups:
            # Every pair in a group must be within 5%, not just the first panel.
            if all(_compatible(other, panel) for other in group):
                group.append(panel)
                placed = True
                break
        if not placed:
            groups.append([panel])
    max_controller_voc = float(array["max_controller_voc"])
    max_controller_amps = array.get("max_controller_amps")
    group_reports: List[Dict[str, Any]] = []
    warnings: List[str] = []
    total_usable = 0.0
    for index, group in enumerate(groups, 1):
        avg_vmp = sum(float(p["vmp"]) for p in group) / len(group)
        avg_imp = sum(float(p["imp"]) for p in group) / len(group)
        worst_voc = max(float(p["voc"]) for p in group)
        cold_voc = worst_voc * COLD_VOC_FACTOR
        max_series = int(max_controller_voc // cold_voc) if cold_voc > 0 else 0
        all_isc = all(p.get("isc") is not None for p in group)
        worst_isc = max(float(p["isc"]) for p in group) if all_isc else None
        cold_isc = worst_isc * COLD_ISC_FACTOR if worst_isc is not None else None
        report: Dict[str, Any] = {
            "group": f"group-{index}",
            "panel_ids": [p["id"] for p in group],
            "panel_names": [p["name"] for p in group],
            "panel_count": len(group),
            "avg_vmp": round(avg_vmp, 2),
            "avg_imp": round(avg_imp, 2),
            "worst_voc": round(worst_voc, 2),
            "cold_voc_estimate": round(cold_voc, 2),
            "worst_isc": round(worst_isc, 2) if worst_isc is not None else None,
            "cold_isc_estimate": round(cold_isc, 2) if cold_isc is not None else None,
            "max_series_for_controller": max_series,
            "max_parallel_for_controller": None,
            "controller": "separate controller or MPPT input",
            "series_count": 0,
            "parallel_strings": 0,
            "strings": [],
            "unused_panel_ids": [],
            "estimated_vmp": None,
            "estimated_imp": None,
            "estimated_watts": 0.0,
            "status": "ready",
            "current_limit_note": "",
        }
        if max_series < 1:
            report["status"] = "controller_too_small"
            report["unused_panel_ids"] = [p["id"] for p in group]
            warnings.append(
                f"{report['group']}: one panel's cold Voc estimate ({cold_voc:g} V) is above the controller limit ({max_controller_voc:g} V). Do not connect this group to that controller. Use a controller with a higher DC voltage rating or get qualified advice."
            )
        else:
            series_count = min(max_series, len(group))
            possible_strings = len(group) // series_count
            selected_strings = possible_strings
            report["series_count"] = series_count
            if max_controller_amps is None:
                if possible_strings > 1:
                    selected_strings = 1
                    report["status"] = "current_limit_unknown"
                    report["current_limit_note"] = "Controller current limit is not set, so only one string is used. Start a project with --max-amps to allow parallel strings."
                    warnings.append(f"{report['group']}: {report['current_limit_note']}")
                else:
                    report["current_limit_note"] = "Check the controller current limit and panel Isc on the labels before connecting."
            else:
                report["max_parallel_for_controller"] = int(float(max_controller_amps) // cold_isc) if cold_isc and cold_isc > 0 else None
                if not all_isc:
                    if possible_strings > 1:
                        selected_strings = 1
                        report["status"] = "isc_unknown"
                        report["current_limit_note"] = "At least one panel has no Isc value, so only one string is used. Add --isc for every panel to allow parallel strings."
                        warnings.append(f"{report['group']}: {report['current_limit_note']}")
                    else:
                        report["current_limit_note"] = "Some panels have no Isc value. Check the controller current limit and panel labels before connecting."
                elif cold_isc and report["max_parallel_for_controller"] < 1:
                    selected_strings = 0
                    report["status"] = "controller_current_too_small"
                    report["current_limit_note"] = f"One string's cold Isc estimate ({cold_isc:g} A) is above the controller current limit ({max_controller_amps:g} A). Do not connect this group to that controller."
                    warnings.append(f"{report['group']}: {report['current_limit_note']}")
                else:
                    max_parallel = report["max_parallel_for_controller"] or 1
                    selected_strings = min(possible_strings, max_parallel)
                    report["current_limit_note"] = f"Cold Isc estimate {cold_isc:g} A per string; controller limit {max_controller_amps:g} A allows up to {max_parallel} parallel string(s)."
                    if selected_strings < possible_strings:
                        warnings.append(
                            f"{report['group']}: {len(group) - series_count * selected_strings} panel(s) left unused to stay within the controller current limit and keep equal string lengths."
                        )
            if selected_strings < 1:
                report["unused_panel_ids"] = [p["id"] for p in group]
            else:
                used = series_count * selected_strings
                used_panels = group[:used]
                unused = group[used:]
                report["parallel_strings"] = selected_strings
                report["estimated_vmp"] = round(avg_vmp * series_count, 1)
                report["estimated_imp"] = round(avg_imp * selected_strings, 1)
                report["estimated_watts"] = round(sum(float(p["watts"]) for p in used_panels), 1)
                report["strings"] = [
                    {"series": series_count, "panel_ids": [p["id"] for p in used_panels[i * series_count:(i + 1) * series_count]]}
                    for i in range(selected_strings)
                ]
                report["unused_panel_ids"] = [p["id"] for p in unused]
                total_usable += report["estimated_watts"]
                if unused and report["status"] == "ready":
                    warnings.append(
                        f"{report['group']}: {len(unused)} panel(s) left unused so every string has the same number of panels. Do not mix string lengths; use a separate controller for leftovers or leave them out."
                    )
        group_reports.append(report)
    if len(groups) > 1:
        warnings.append(
            "Mismatched panel groups are kept separate. Do not mix panels in series or parallel across groups. Use a separate controller or MPPT input for each group, or ask a qualified installer."
        )
    warnings.extend(
        [
            "Every group uses its own controller or MPPT input. Check the controller's maximum DC input voltage and current on its label.",
            "Parallel strings are used only when you set --max-amps and give Isc for every panel in the group.",
            "Cold Voc is estimated as Voc x 1.25 and cold current as Isc x 1.25 as planning margins. They are not a code calculation and do not replace the panel datasheet or local electrical rules.",
            "Use fuses, disconnects, and wiring sized by a qualified person. Do not work on live DC wiring.",
        ]
    )
    result = {
        "array_id": array["id"],
        "name": array["name"],
        "max_controller_voc": max_controller_voc,
        "max_controller_amps": max_controller_amps,
        "cold_voc_factor": COLD_VOC_FACTOR,
        "cold_isc_factor": COLD_ISC_FACTOR,
        "compatibility_tolerance": COMPATIBILITY_TOLERANCE,
        "group_count": len(group_reports),
        "groups": group_reports,
        "total_usable_watts": round(total_usable, 1),
        "warnings": warnings,
        "hardware_controlled": False,
        "qualified_installer_required": True,
        "built_at": common.now_iso(now),
        "note": "A conservative planning result only. It is not a wiring diagram, permit, or code approval.",
    }
    array["built"] = result
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Array build ready: {len(group_reports)} compatible group(s), about {result['total_usable_watts']:g} W usable with separate controllers.",
        "design": result,
        "warnings": warnings,
        "safety": _card(),
        "next_step": "Ask a qualified solar installer to check the wiring, fuses, and controller limits before connecting anything.",
    }


def list_arrays(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    rows = []
    for key in sorted(state.get("arrays") or {}):
        row = state["arrays"][key]
        rows.append({"id": row["id"], "name": row["name"], "panels": len(row["panels"]), "max_controller_voc": row["max_controller_voc"], "max_controller_amps": row.get("max_controller_amps"), "has_build": bool(row.get("built"))})
    return {"arrays": rows, "active": state.get("active"), "count": len(rows), "note": "Local planning projects only. No hardware is controlled."}


def show_array(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    array = _active(state)
    return {"array": array, "built": array.get("built"), "safety": _card(), "note": "Planning only. Ask a qualified installer before wiring."}


def format_design(report: Mapping[str, Any]) -> List[str]:
    design = report["design"]
    amp_limit = f"{design['max_controller_amps']:g} A" if design.get("max_controller_amps") is not None else "not set"
    lines = [
        "Scavenged Solar Array Builder",
        f"Array: {design['name']} ({design['array_id']})  |  Controller limit: {design['max_controller_voc']:g} V, {amp_limit}  |  Compatible groups: {design['group_count']}",
        f"Estimated usable power with separate controllers: {design['total_usable_watts']:g} W",
        "Groups:",
    ]
    for group in design["groups"]:
        lines.append(
            f"  {group['group']} [{group['status']}]: {group['panel_count']} panel(s) {', '.join(group['panel_names'])}; avg Vmp {group['avg_vmp']} V, avg Imp {group['avg_imp']} A; worst Voc {group['worst_voc']} V; cold Voc estimate {group['cold_voc_estimate']} V"
        )
        if group["status"] in ("controller_too_small", "controller_current_too_small"):
            lines.append("      Not usable with this controller. Panels left unused: " + ", ".join(group["unused_panel_ids"]))
        elif group["parallel_strings"]:
            lines.append(f"      Suggested: {group['parallel_strings']} string(s) x {group['series_count']} in series; estimated {group['estimated_vmp']} V, {group['estimated_imp']} A, {group['estimated_watts']} W")
            for string in group["strings"]:
                lines.append("      String: " + ", ".join(string["panel_ids"]))
            if group.get("unused_panel_ids"):
                lines.append("      Unused (do not mix string lengths or exceed current): " + ", ".join(group["unused_panel_ids"]))
        if group.get("current_limit_note"):
            lines.append("      Current check: " + group["current_limit_note"])
    if design.get("warnings"):
        lines.append("Warnings:")
        for warning in design["warnings"]:
            lines.append("  - " + warning)
    lines.append("Hardware controlled: no. Qualified installer required: yes.")
    lines.append(design["note"])
    lines.append(str(report.get("next_step") or ""))
    for line in safety_cards.format_card(report.get("safety") or _card()):
        lines.append(line)
    return lines
