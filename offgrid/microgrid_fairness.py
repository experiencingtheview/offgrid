"""Microgrid Fairness Engine: shared solar metering and fair allocation.

You record the shared production, grid import and export, and each member's
metered use for a month. The tool splits the shared pool by a rule you choose
(equal, member shares, metered use, or contribution) and caps each member's
share at the energy they actually used. Unused allocation goes back to the
pool and is shared with the other members; any extra use is the member's own
shortfall. It does not collect money, control hardware, read meters, or give
legal or utility advice. Records stay local.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict, List, Mapping, Optional

from . import round12_common as common, safety_cards

FILENAME = "microgrid_fairness.json"
RULES = ("equal", "shares", "usage", "contribution")
RULE_LABELS = {
    "equal": "Every member has the same weight.",
    "shares": "Weight follows each member's agreed share.",
    "usage": "Weight follows each member's metered use.",
    "contribution": "Weight follows each member's recorded contribution.",
}
MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


class MicrogridError(common.Round12Error):
    pass


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(
        workspace,
        FILENAME,
        lambda: {"grids": {}, "active": None, "next_grid": 1, "next_member": 1, "next_month": 1},
    )


def _card() -> Dict[str, Any]:
    return safety_cards.get_card("electrical")


def _active(state: Mapping[str, Any]) -> Dict[str, Any]:
    grid_id = state.get("active")
    grid = (state.get("grids") or {}).get(grid_id) if grid_id else None
    if not grid:
        raise MicrogridError("no microgrid yet. Run: offgrid microgrid-fairness new \"Camp solar\" --rule equal")
    return grid


def select_microgrid(workspace: Any, ref: Any) -> Dict[str, Any]:
    state = _state(workspace)
    key = str(ref or "").strip()
    if not key:
        raise MicrogridError("give a microgrid id or name: offgrid microgrid-fairness use grid-1")
    match = None
    for grid_id, grid in (state.get("grids") or {}).items():
        if grid_id.lower() == key.lower() or grid["name"].casefold() == key.casefold():
            match = grid
            break
    if not match:
        raise MicrogridError(f"no microgrid with id or name {ref!r}. Run: offgrid microgrid-fairness list")
    state["active"] = match["id"]
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Active microgrid is now {match['id']} {match['name']}.",
        "grid": {"id": match["id"], "name": match["name"], "rule": match["rule"], "reserve_pct": match["reserve_pct"]},
        "safety": _card(),
        "note": "Use offgrid microgrid-fairness use GRID_ID to switch between saved ledgers. Local records only.",
    }


def _find_member(grid: Mapping[str, Any], ref: Any) -> Optional[Dict[str, Any]]:
    key = str(ref or "").strip().lower()
    for member in grid.get("members") or []:
        if member["id"] == key or member["name"].casefold() == key:
            return member
    return None


def new_microgrid(workspace: Any, name: str, *, rule: str = "equal", reserve_pct: Any = 0) -> Dict[str, Any]:
    clean_name = common.clean_text(name, 80, "microgrid name", required=True)
    rule_key = str(rule or "equal").strip().lower()
    if rule_key not in RULES:
        raise MicrogridError(f"rule must be one of: {', '.join(RULES)}")
    reserve = common.as_number(reserve_pct, "reserve percent", low=0.0, high=50.0)
    state = _state(workspace)
    grid_id = f"grid-{int(state.get('next_grid', 1))}"
    state["next_grid"] = int(state.get("next_grid", 1)) + 1
    row = {
        "id": grid_id,
        "name": clean_name,
        "rule": rule_key,
        "rule_label": RULE_LABELS[rule_key],
        "reserve_pct": round(reserve, 1),
        "members": [],
        "next_member": 1,
        "months": {},
        "next_month": 1,
        "created_at": common.now_iso(),
    }
    state.setdefault("grids", {})[grid_id] = row
    state["active"] = grid_id
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Microgrid saved: {grid_id} {clean_name} with rule {rule_key} and {reserve:g}% reserve.",
        "grid": row,
        "safety": _card(),
        "note": "Local metering and allocation only. No payments, no hardware control, and not legal or utility advice.",
    }


def add_member(
    workspace: Any,
    name: str,
    *,
    share: Any = 1,
    contributed_kwh: Any = 0,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    clean_name = common.clean_text(name, 80, "member name", required=True)
    share_value = common.as_number(share, "share", low=0.01, high=1000.0)
    contributed = common.as_number(contributed_kwh, "contributed kWh", low=0.0, high=1000000.0)
    state = _state(workspace)
    grid = _active(state)
    if _find_member(grid, clean_name):
        raise MicrogridError(f"a member named {clean_name!r} already exists")
    member_id = f"member-{int(grid.get('next_member', 1))}"
    grid["next_member"] = int(grid.get("next_member", 1)) + 1
    row = {
        "id": member_id,
        "name": clean_name,
        "share": round(share_value, 3),
        "contributed_kwh": round(contributed, 3),
        "added_at": common.now_iso(now),
    }
    grid.setdefault("members", []).append(row)
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Member added to {grid['id']}: {member_id} {clean_name} (share {share_value:g}, contributed {contributed:g} kWh).",
        "member": row,
        "safety": _card(),
    }


def _weights(grid: Mapping[str, Any], usage: Mapping[str, float]) -> Dict[str, float]:
    rule = grid["rule"]
    weights: Dict[str, float] = {}
    for member in grid.get("members") or []:
        mid = member["id"]
        if rule == "equal":
            weight = 1.0
        elif rule == "shares":
            weight = float(member["share"])
        elif rule == "usage":
            weight = float(usage.get(mid, 0.0))
        else:
            weight = float(member["contributed_kwh"])
        weights[mid] = weight
    if sum(weights.values()) <= 0:
        # No positive weight data (for example zero use or zero contribution):
        # fall back to equal weights so the pool is still split in a stated way.
        weights = {mid: 1.0 for mid in weights}
    return weights


def _allocate(pool: float, weights: Mapping[str, float], usage: Mapping[str, float]) -> Dict[str, float]:
    """Split ``pool`` by weight, cap at use, and share unused back fairly."""
    allocation: Dict[str, float] = {mid: 0.0 for mid in weights}
    remaining = {mid for mid, weight in weights.items() if weight > 0}
    remaining_pool = max(0.0, float(pool))
    while remaining and remaining_pool > 1e-9:
        total_weight = sum(weights[mid] for mid in remaining)
        if total_weight <= 0:
            break
        capped: List[str] = []
        for mid in sorted(remaining):
            entitlement = remaining_pool * weights[mid] / total_weight
            room = max(0.0, float(usage.get(mid, 0.0)) - allocation[mid])
            if entitlement >= room - 1e-9:
                allocation[mid] += room
                capped.append(mid)
        if not capped:
            for mid in sorted(remaining):
                allocation[mid] += remaining_pool * weights[mid] / total_weight
            remaining_pool = 0.0
            break
        remaining_pool = max(0.0, remaining_pool - sum(allocation[mid] for mid in capped))
        for mid in capped:
            remaining.discard(mid)
    return allocation


def record_month(
    workspace: Any,
    month: str,
    *,
    produced_kwh: Any,
    usage_kwh: Mapping[str, Any],
    grid_import_kwh: Any = 0,
    grid_export_kwh: Any = 0,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    month_key = str(month or "").strip()
    if not MONTH_RE.match(month_key):
        raise MicrogridError("month must look like YYYY-MM")
    produced = common.as_number(produced_kwh, "produced kWh", low=0.0, high=10000000.0)
    imported = common.as_number(grid_import_kwh, "grid import kWh", low=0.0, high=10000000.0)
    exported = common.as_number(grid_export_kwh, "grid export kWh", low=0.0, high=10000000.0)
    if exported > produced + imported:
        raise MicrogridError("grid export cannot be more than produced plus grid import")
    state = _state(workspace)
    grid = _active(state)
    members = list(grid.get("members") or [])
    if not members:
        raise MicrogridError("add at least one member first: offgrid microgrid-fairness add-member \"Name\"")
    if month_key in (grid.get("months") or {}):
        raise MicrogridError(f"month {month_key} is already recorded for {grid['name']}. Use a different month, or start a new microgrid and switch back with: offgrid microgrid-fairness use {grid['id']}")
    if not isinstance(usage_kwh, Mapping):
        raise MicrogridError("usage must map every member to metered kWh")
    known_names = {}
    for member in members:
        known_names[member["id"]] = member["id"]
        known_names[member["name"].casefold()] = member["id"]
    usage: Dict[str, float] = {}
    for raw_key, raw_value in usage_kwh.items():
        target = known_names.get(str(raw_key).strip().lower())
        if not target:
            raise MicrogridError(f"usage includes unknown member {raw_key!r}")
        if target in usage:
            raise MicrogridError(f"usage for member {raw_key!r} was given more than once")
        usage[target] = common.as_number(raw_value, f"usage for {raw_key}", low=0.0, high=10000000.0)
    missing = [member["name"] for member in members if member["id"] not in usage]
    if missing:
        raise MicrogridError("usage is required for every member; missing: " + ", ".join(missing))
    pool = max(0.0, produced + imported - exported)
    reserve = pool * float(grid["reserve_pct"]) / 100.0
    distributable = max(0.0, pool - reserve)
    weights = _weights(grid, usage)
    allocation = _allocate(distributable, weights, usage)
    total_weight = sum(weights.values())
    rows: List[Dict[str, Any]] = []
    for member in members:
        mid = member["id"]
        used = usage[mid]
        allocated = min(used, max(0.0, allocation[mid]))
        rows.append(
            {
                "member_id": mid,
                "name": member["name"],
                "weight": round(weights[mid], 3),
                "weight_pct": round(100.0 * weights[mid] / total_weight, 1) if total_weight else 0.0,
                "usage_kwh": round(used, 3),
                "allocated_kwh": round(allocated, 3),
                "shortfall_kwh": round(max(0.0, used - allocated), 3),
                "share_pct_of_pool": round(100.0 * allocated / pool, 1) if pool > 0 else 0.0,
            }
        )
    total_allocated = sum(float(row["allocated_kwh"]) for row in rows)
    month_id = f"month-{int(grid.get('next_month', 1))}"
    grid["next_month"] = int(grid.get("next_month", 1)) + 1
    record = {
        "id": month_id,
        "month": month_key,
        "rule": grid["rule"],
        "rule_label": RULE_LABELS[grid["rule"]],
        "produced_kwh": round(produced, 3),
        "grid_import_kwh": round(imported, 3),
        "grid_export_kwh": round(exported, 3),
        "pool_kwh": round(pool, 3),
        "reserve_pct": grid["reserve_pct"],
        "reserve_kwh": round(reserve, 3),
        "distributable_kwh": round(distributable, 3),
        "allocated_kwh": round(total_allocated, 3),
        "leftover_pool_kwh": round(max(0.0, distributable - total_allocated), 3),
        "members": rows,
        "weight_note": RULE_LABELS[grid["rule"]],
        "recorded_at": common.now_iso(now),
        "note": "Local energy allocation only, not a bill, payment, or utility settlement. Unused allocation is shared fairly among the other members under the same rule.",
    }
    grid.setdefault("months", {})[month_key] = record
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"{month_key} recorded for {grid['name']}: {total_allocated:g} of {distributable:g} distributable kWh allocated across {len(rows)} member(s).",
        "month": record,
        "safety": _card(),
        "note": record["note"],
    }


def statement(workspace: Any, month: str) -> Dict[str, Any]:
    state = _state(workspace)
    grid = _active(state)
    key = str(month or "").strip()
    record = (grid.get("months") or {}).get(key)
    if not record:
        raise MicrogridError(f"no recorded month {month!r}. Run: offgrid microgrid-fairness record YYYY-MM ...")
    return {"grid": {"id": grid["id"], "name": grid["name"], "rule": grid["rule"]}, "month": record, "safety": _card(), "note": record["note"]}


def status(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    grid_id = state.get("active")
    grid = (state.get("grids") or {}).get(grid_id) if grid_id else None
    if not grid:
        return {
            "configured": False,
            "message": "No microgrid yet. Run: offgrid microgrid-fairness new \"Camp solar\" --rule equal",
            "safety": _card(),
            "note": "Local metering and allocation only. No payments, no hardware control.",
        }
    months = list((grid.get("months") or {}).values())
    return {
        "configured": True,
        "grid": {
            "id": grid["id"],
            "name": grid["name"],
            "rule": grid["rule"],
            "rule_label": grid["rule_label"],
            "reserve_pct": grid["reserve_pct"],
        },
        "members": grid.get("members") or [],
        "months": [{"month": row["month"], "allocated_kwh": row["allocated_kwh"], "leftover_pool_kwh": row["leftover_pool_kwh"]} for row in months],
        "counts": {"members": len(grid.get("members") or []), "months": len(months)},
        "safety": _card(),
        "note": "Local metering and allocation only. No payments, no hardware control, and not legal or utility advice.",
        "message": f"{grid['name']}: {len(grid.get('members') or [])} member(s), {len(months)} recorded month(s), rule {grid['rule']}.",
    }


def list_microgrids(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    rows = []
    for key in sorted(state.get("grids") or {}):
        grid = state["grids"][key]
        rows.append({"id": grid["id"], "name": grid["name"], "rule": grid["rule"], "members": len(grid.get("members") or []), "months": len(grid.get("months") or {})})
    return {"grids": rows, "active": state.get("active"), "count": len(rows), "note": "Local energy ledgers only."}


def format_statement(report: Mapping[str, Any]) -> List[str]:
    grid = report["grid"]
    month = report["month"]
    lines = [
        "Microgrid Fairness Engine (local allocation, not a bill)",
        f"Grid: {grid['name']} ({grid['id']})  |  Month: {month['month']}  |  Rule: {month['rule']} - {month['rule_label']}",
        f"Produced: {month['produced_kwh']:g} kWh  |  Import: {month['grid_import_kwh']:g} kWh  |  Export: {month['grid_export_kwh']:g} kWh",
        f"Pool: {month['pool_kwh']:g} kWh  |  Reserve ({month['reserve_pct']:g}%): {month['reserve_kwh']:g} kWh  |  Distributable: {month['distributable_kwh']:g} kWh",
        "Members:",
    ]
    for row in month["members"]:
        lines.append(
            f"  - {row['member_id']} {row['name']}: used {row['usage_kwh']:g} kWh, allocated {row['allocated_kwh']:g} kWh, own shortfall {row['shortfall_kwh']:g} kWh, weight {row['weight_pct']:g}%"
        )
    lines.append(f"Allocated: {month['allocated_kwh']:g} kWh  |  Leftover shared pool: {month['leftover_pool_kwh']:g} kWh")
    lines.append("Note: " + month["note"])
    for line in safety_cards.format_card(report.get("safety") or _card()):
        lines.append(line)
    return lines


def format_status(report: Mapping[str, Any]) -> List[str]:
    if not report.get("configured"):
        return [report["message"], report["note"]]
    grid = report["grid"]
    lines = [
        "Microgrid Fairness Engine (local)",
        f"Grid: {grid['id']} {grid['name']}  |  Rule: {grid['rule']} - {grid['rule_label']}  |  Reserve: {grid['reserve_pct']:g}%",
        f"Members: {report['counts']['members']}  |  Recorded months: {report['counts']['months']}",
    ]
    for member in report["members"]:
        lines.append(f"  - {member['id']}: {member['name']} (share {member['share']:g}, contributed {member['contributed_kwh']:g} kWh)")
    for row in report["months"]:
        lines.append(f"  Month {row['month']}: allocated {row['allocated_kwh']:g} kWh, leftover {row['leftover_pool_kwh']:g} kWh")
    lines.append(report["note"])
    return lines
