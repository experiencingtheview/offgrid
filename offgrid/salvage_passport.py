"""Salvage Safety Passport: local safety record for salvaged parts and equipment.

Records come from your own notes and checks. This passport is not a safety
certification, never tests an item, and refuses to mark an item ready when a
hazard is unknown or a check failed.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from . import round4_common as common
from . import safety_cards

FILENAME = "salvage_passports.json"
SCHEMA = "offgrid.salvage-passport/1"
HAZARDS = ("electrical", "fuel", "pressure", "lifting", "rotating", "sharp", "heat", "structural", "unknown", "none")
HIGH_RISK = ("electrical", "fuel", "pressure", "lifting", "rotating", "structural")
CHECKS = ("visual", "function", "safety", "insulation", "leak", "load")
DECISIONS = ("pass", "fail")
REQUIRED_CHECKS = ("visual", "function", "safety")

SalvageError = common.Round4Error


def _empty() -> Dict[str, Any]:
    return {"schema": SCHEMA, "items": [], "next_item": 1, "updated_at": ""}


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, _empty)


def _hazards(value: Any) -> List[str]:
    if isinstance(value, (list, tuple)):
        parts = [str(part).strip().lower() for part in value]
    else:
        parts = [part.strip().lower() for part in str(value or "").split(",")]
    rows: List[str] = []
    for part in parts:
        if not part:
            continue
        if part not in HAZARDS:
            raise SalvageError("hazard must be one of: " + ", ".join(HAZARDS))
        if part not in rows:
            rows.append(part)
    if not rows:
        return ["unknown"]
    if "none" in rows and len(rows) > 1:
        raise SalvageError("hazard 'none' cannot be combined with another hazard")
    return rows


def add_item(
    workspace: Any,
    name: Any,
    *,
    source: Any = "",
    intended_use: Any = "",
    hazards: Any = "",
    notes: Any = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    item_name = common.clean_text(name, 100, "item name", required=True)
    origin = common.clean_text(source, 120, "source", required=True)
    use = common.clean_text(intended_use, 160, "intended use", required=True)
    state = _state(workspace)
    item = {
        "id": f"item-{int(state.get('next_item', 1))}",
        "name": item_name,
        "source": origin,
        "intended_use": use,
        "hazards": _hazards(hazards),
        "notes": common.clean_text(notes, 400, "notes"),
        "checks": {},
        "created_at": common.now_iso(now),
        "updated_at": common.now_iso(now),
    }
    state["next_item"] = int(state.get("next_item", 1)) + 1
    state.setdefault("items", []).append(item)
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Saved passport {item['id']} for {item_name}. Record checks before use; this is not a certification.",
        "item": item,
        "safety": safety_cards.get_card("salvage"),
    }


def _find(state: Dict[str, Any], item_id: Any) -> Dict[str, Any]:
    key = str(item_id or "").strip().lower()
    if not key:
        raise SalvageError("give an item id, for example item-1")
    for row in state.get("items") if isinstance(state.get("items"), list) else []:
        if isinstance(row, dict) and str(row.get("id", "")).lower() == key:
            return row
    raise SalvageError(f"unknown passport item id: {item_id}")


def record_check(
    workspace: Any,
    item_id: Any,
    check: Any,
    decision: Any,
    *,
    performed_by: Any = "",
    qualified: bool = False,
    notes: Any = "",
    on: Any = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    check_key = str(check or "").strip().lower()
    if check_key not in CHECKS:
        raise SalvageError("check must be one of: " + ", ".join(CHECKS))
    decision_key = str(decision or "").strip().lower()
    if decision_key not in DECISIONS:
        raise SalvageError("decision must be pass or fail")
    who = common.clean_text(performed_by, 100, "performed by", required=True)
    when = common.parse_date(on, "check date") if on not in (None, "") else common.today(now)
    if when > common.today(now):
        raise SalvageError("check date cannot be in the future")
    state = _state(workspace)
    item = _find(state, item_id)
    checks = item.get("checks") if isinstance(item.get("checks"), dict) else {}
    row = {
        "decision": decision_key,
        "by": who,
        "qualified": bool(qualified),
        "on": when.isoformat(),
        "notes": common.clean_text(notes, 300, "notes"),
        "recorded_at": common.now_iso(now),
    }
    history = item.get("history") if isinstance(item.get("history"), list) else []
    history.append({"check": check_key, **row})
    item["history"] = history
    checks[check_key] = row
    item["checks"] = checks
    item["updated_at"] = common.now_iso(now)
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    detail_row = detail_from_item(item)
    return {
        "message": f"Recorded {check_key} {decision_key} for {item['name']} ({item['id']}).",
        "item": detail_row["item"],
        "verdict": detail_row["verdict"],
        "safety": safety_cards.get_card("salvage"),
    }


def evaluate(item: Dict[str, Any]) -> Dict[str, Any]:
    hazards = item.get("hazards") if isinstance(item.get("hazards"), list) else ["unknown"]
    checks = item.get("checks") if isinstance(item.get("checks"), dict) else {}
    stop: List[str] = []
    cautions: List[str] = []
    missing: List[str] = []
    if "unknown" in hazards:
        stop.append("The hazard is unknown. Do not use this item until a qualified person identifies the hazards.")
    if any("fail" == str((checks.get(name) or {}).get("decision", "")).lower() for name in CHECKS):
        failed = [
            name for name in CHECKS
            if isinstance(checks.get(name), dict) and str(checks[name].get("decision", "")).lower() == "fail"
        ]
        stop.append("A recorded check failed (" + ", ".join(failed) + "). Do not use this item.")
    for name in REQUIRED_CHECKS:
        row = checks.get(name)
        if not isinstance(row, dict) or str(row.get("decision", "")).lower() != "pass":
            missing.append(name)
    if missing:
        cautions.append("Missing passing checks: " + ", ".join(missing) + ".")
    high = [hazard for hazard in hazards if hazard in HIGH_RISK]
    if high:
        safety_row = checks.get("safety") if isinstance(checks.get("safety"), dict) else {}
        if str(safety_row.get("decision", "")).lower() != "pass" or safety_row.get("qualified") is not True:
            stop.append(
                "This item has a high-risk hazard (" + ", ".join(high) + "). A qualified person must record a passing safety check before use."
            )
    if stop:
        verdict = "DO_NOT_USE"
    elif missing:
        verdict = "INSPECT"
    else:
        verdict = "READY"
    headlines = {
        "READY": "Recorded checks pass. This is your own record, not a safety certification.",
        "INSPECT": "More checks are needed before this item is ready to use.",
        "DO_NOT_USE": "DO NOT USE this item until the stop items are fixed by a qualified person.",
    }
    return {
        "verdict": verdict,
        "headline": headlines[verdict],
        "hazards": list(hazards),
        "stop_reasons": stop,
        "cautions": cautions,
    }


def detail_from_item(item: Dict[str, Any]) -> Dict[str, Any]:
    evaluation = evaluate(item)
    card = safety_cards.get_card("salvage")
    return {
        "schema": SCHEMA,
        "item": dict(item),
        "verdict": evaluation["verdict"],
        "headline": evaluation["headline"],
        "hazards": evaluation["hazards"],
        "stop_reasons": evaluation["stop_reasons"],
        "cautions": evaluation["cautions"],
        "safety": card,
        "sources": list(card["sources"]),
        "note": "Local notes only. OffGrid does not test, certify, repair, or price salvaged items. Ask a qualified person about electrical, fuel, pressure, lifting, or structural risks.",
    }


def show(workspace: Any, item_id: Any) -> Dict[str, Any]:
    return detail_from_item(_find(_state(workspace), item_id))


def status(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    rows = []
    counts = {"READY": 0, "INSPECT": 0, "DO_NOT_USE": 0}
    items = state.get("items") if isinstance(state.get("items"), list) else []
    for item in items:
        if not isinstance(item, dict):
            continue
        detail = detail_from_item(item)
        counts[detail["verdict"]] += 1
        rows.append(
            {
                "id": item.get("id", ""),
                "name": item.get("name", ""),
                "verdict": detail["verdict"],
                "hazards": detail["hazards"],
                "headline": detail["headline"],
            }
        )
    card = safety_cards.get_card("salvage")
    return {
        "schema": SCHEMA,
        "count": len(rows),
        "counts": counts,
        "items": rows,
        "safety": card,
        "sources": list(card["sources"]),
        "note": "Local passport records only. No network, no certification, and no automatic deletion.",
    }


def build_card(workspace: Any, item_id: Any) -> Dict[str, Any]:
    detail = show(workspace, item_id)
    item = detail["item"]
    lines = [
        f"# Salvage Safety Passport - {item['name']} ({item['id']})",
        "",
        f"Verdict: {detail['verdict']}",
        detail["headline"],
        "",
        f"Source: {item.get('source', '')}",
        f"Intended use: {item.get('intended_use', '')}",
        "Hazards: " + ", ".join(detail["hazards"]),
        "",
        "## Checks",
    ]
    checks = item.get("checks") if isinstance(item.get("checks"), dict) else {}
    if not checks:
        lines.append("- No checks recorded.")
    for name in CHECKS:
        row = checks.get(name)
        if not isinstance(row, dict):
            continue
        qualified = " (qualified person)" if row.get("qualified") else ""
        lines.append(f"- {name}: {str(row.get('decision', '')).upper()} by {row.get('by', '')}{qualified} on {row.get('on', '')}")
        if row.get("notes"):
            lines.append(f"  Note: {row['notes']}")
    if detail["stop_reasons"]:
        lines.extend(["", "## Do not use"])
        lines.extend("- " + reason for reason in detail["stop_reasons"])
    if detail["cautions"]:
        lines.extend(["", "## Review"])
        lines.extend("- " + reason for reason in detail["cautions"])
    card = detail["safety"]
    lines.extend(["", card["stop_line"], "", "Sources (checked by OffGrid; pages are not fetched at runtime):"])
    lines.extend(f"- {source['authority']}: {source['title']} - {source['url']}" for source in detail["sources"])
    lines.extend(["", "This passport is your own record, not a certification. Local file only; not uploaded or sent."])
    return {"markdown": "\n".join(lines) + "\n", "detail": detail}


def write_card(workspace: Any, item_id: Any, output: Any) -> Dict[str, Any]:
    card = build_card(workspace, item_id)
    path = common.write_new_text(output, card["markdown"], "passport card")
    return {
        "message": f"Passport card written to {path}. It was not uploaded or sent anywhere.",
        "output": str(path),
        "verdict": card["detail"]["verdict"],
        "safety": card["detail"]["safety"],
    }


def format_status(report: Dict[str, Any]) -> List[str]:
    counts = report["counts"]
    lines = [
        f"Salvage Safety Passport: {report['count']} item(s) (READY {counts['READY']}, INSPECT {counts['INSPECT']}, DO_NOT_USE {counts['DO_NOT_USE']})"
    ]
    if not report["items"]:
        lines.append("  No salvaged items recorded yet.")
    for row in report["items"]:
        lines.append(f"  - [{row['verdict']}] {row['id']} {row['name']} ({', '.join(row['hazards'])})")
    lines.extend(safety_cards.format_card(report["safety"]))
    lines.append("Note: " + report["note"])
    return lines


def format_detail(detail: Dict[str, Any]) -> List[str]:
    item = detail["item"]
    lines = [
        f"Salvage Safety Passport: {item['name']} ({item['id']}) - {detail['verdict']}",
        "  " + detail["headline"],
        f"  Source: {item.get('source', '')}  |  Intended use: {item.get('intended_use', '')}",
        "  Hazards: " + ", ".join(detail["hazards"]),
    ]
    checks = item.get("checks") if isinstance(item.get("checks"), dict) else {}
    for name in CHECKS:
        row = checks.get(name)
        if isinstance(row, dict):
            qualified = " (qualified person)" if row.get("qualified") else ""
            lines.append(f"  - {name}: {str(row.get('decision', '')).upper()} by {row.get('by', '')}{qualified} on {row.get('on', '')}")
    if detail["stop_reasons"]:
        lines.append("Do not use:")
        lines.extend("  - " + reason for reason in detail["stop_reasons"])
    if detail["cautions"]:
        lines.append("Review:")
        lines.extend("  - " + reason for reason in detail["cautions"])
    lines.extend(safety_cards.format_card(detail["safety"]))
    lines.append("Note: " + detail["note"])
    return lines
