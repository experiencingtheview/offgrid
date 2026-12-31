"""Scavenger's First Aid for Machines: triage and temporary-repair risk labels.

This tool never tells anyone to bypass a guard, fuse, brake, or safety switch.
It gives conservative stop or inspect-first triage and prints clear temporary
repair labels with a review date, use limit, and stop line.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, Mapping, Optional

from . import round14_common as common
from . import safety_cards

FILENAME = "machine_first_aid.json"
HAZARD_CARDS = {
    "electrical": "electrical",
    "fuel": "fuel_storage",
    "rotating": "machinery",
    "pressure": "machinery",
    "lifting": "falls",
    "brake": "machinery",
    "structural": "machinery",
    "hot": "machinery",
    "sharp": "machinery",
    "none": "machinery",
}
HIGH_HAZARDS = {"electrical", "fuel", "rotating", "pressure", "lifting", "brake", "structural"}
HAZARDS = tuple(HAZARD_CARDS)

TRIAGE: Dict[str, Dict[str, str]] = {
    "fuel_smell": {"decision": "DO_NOT_USE", "reason": "A fuel smell can mean a leak, fire, or explosion risk.", "first_action": "Stop the machine. Shut off fuel only if it is safe. Keep flames and sparks away and move to fresh air.", "card": "fuel_storage"},
    "smoke": {"decision": "DO_NOT_USE", "reason": "Smoke can mean a fire, overheating, or an electrical fault.", "first_action": "Stop the machine and disconnect power or fuel only if safe. Keep back and call a qualified technician.", "card": "electrical"},
    "sparking": {"decision": "DO_NOT_USE", "reason": "Sparking can shock you or start a fire.", "first_action": "Stop and disconnect power at a safe point. Do not touch damaged wiring. Ask a qualified electrician.", "card": "electrical"},
    "overheating": {"decision": "DO_NOT_USE", "reason": "Overheating can cause burns, fire, or a sudden release of hot fluid or pressure.", "first_action": "Stop the machine and let it cool away from people. Do not open a hot cap or pressurized part.", "card": "machinery"},
    "leak": {"decision": "DO_NOT_USE", "reason": "A fluid leak can cause slips, burns, fire, or a pressure failure.", "first_action": "Stop the machine. Keep ignition sources away. Do not open a pressurized system; call a qualified technician.", "card": "machinery"},
    "strange_noise": {"decision": "INSPECT_FIRST", "reason": "A new noise can mean a loose part, worn bearing, or something caught in moving parts.", "first_action": "Stop the machine, disconnect power or fuel, and wait for moving parts to stop. Do not reach inside. Ask a qualified person.", "card": "machinery"},
    "brake_fault": {"decision": "DO_NOT_USE", "reason": "A brake fault is safety-critical and can cause a crash.", "first_action": "Do not drive or use the machine. Keep it parked in a safe place and call a qualified brake technician.", "card": "machinery"},
    "damaged_cord": {"decision": "DO_NOT_USE", "reason": "A damaged cord or plug can shock you or start a fire.", "first_action": "Do not plug it in. Keep it away from water and ask a qualified electrician.", "card": "electrical"},
    "guard_missing": {"decision": "DO_NOT_USE", "reason": "Moving parts without a guard can crush, cut, or pull in body parts.", "first_action": "Do not run the machine. Have the right guard fitted by a qualified person. Never bypass a guard or safety switch.", "card": "machinery"},
    "cracked_frame": {"decision": "DO_NOT_USE", "reason": "A cracked frame or mount can fail suddenly under load.", "first_action": "Stop using the machine and keep people away from it. Ask a qualified welder or technician.", "card": "machinery"},
    "wont_start": {"decision": "INSPECT_FIRST", "reason": "A machine that will not start may have a simple problem, or a fuel, electrical, or safety-switch fault.", "first_action": "Check that fuel or power is present only if it is safe. Do not bypass interlocks. Ask a qualified technician if unsure.", "card": "machinery"},
}


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"labels": {}, "next_label": 1})


def triage(symptom: str) -> Dict[str, Any]:
    key = str(symptom or "").strip().lower()
    if key not in TRIAGE:
        raise ValueError(f"unknown symptom {symptom!r}; choose one of: {', '.join(sorted(TRIAGE))}")
    row = TRIAGE[key]
    card = safety_cards.get_card(row["card"])
    return {
        "symptom": key,
        "decision": row["decision"],
        "reason": row["reason"],
        "first_action": row["first_action"],
        "stop_line": card["stop_line"],
        "next_step": "Keep it out of use until a qualified person checks it." if row["decision"] == "DO_NOT_USE" else "Inspect only with power or fuel off, or ask a qualified person. Do not reach into moving parts.",
        "safety": card,
    }


def format_triage(report: Mapping[str, Any]) -> List[str]:
    lines = [
        f"Machine first aid: {report['symptom']}",
        f"Decision: {report['decision']}",
        f"Why: {report['reason']}",
        f"First action: {report['first_action']}",
        f"Next step: {report['next_step']}",
        report["stop_line"],
    ]
    lines.extend(safety_cards.format_card(report["safety"]))
    return lines


def _hazard_cards(hazards: List[str]) -> List[Dict[str, Any]]:
    cards: List[Dict[str, Any]] = []
    seen = set()
    for hazard in hazards:
        card_id = HAZARD_CARDS[hazard]
        if card_id not in seen:
            cards.append(safety_cards.get_card(card_id))
            seen.add(card_id)
    return cards


def label_text(row: Mapping[str, Any]) -> str:
    risk = row["risk"]
    header = {
        "high": "TEMPORARY REPAIR - HIGH RISK - HAVE A QUALIFIED PERSON CHECK BEFORE USE",
        "medium": "TEMPORARY REPAIR - MEDIUM RISK - INSPECT BEFORE EACH USE",
        "low": "TEMPORARY REPAIR - LOW RISK - INSPECT BEFORE EACH USE",
    }[risk]
    return "\n".join(
        [
            header,
            f"Machine: {row['machine']}",
            f"Repair: {row['repair']}",
            f"Hazards: {', '.join(row['hazards'])}",
            f"Date: {row['date']}  |  Review by: {row['review_on']}  |  By: {row['performed_by'] or 'not recorded'}",
            f"Use limit: {row['use_limit']}",
            f"Stop if: {row['stop_condition']}",
            "Temporary fix only. Do not bypass guards, fuses, or safety switches. Call a qualified technician for a permanent repair.",
        ]
    )


def add_label(
    workspace: Any,
    machine: str,
    repair: str,
    *,
    hazards: Any,
    review_on: Any,
    performed_by: str = "",
    date: Any = None,
    use_limit: str = "",
    stop_condition: str = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    clean_machine = common.clean_text(machine, 80, "machine", required=True)
    clean_repair = common.clean_text(repair, 300, "repair", required=True)
    hazard_list = [str(item).strip().lower() for item in hazards if str(item).strip()]
    if not hazard_list:
        raise ValueError(f"give at least one hazard from: {', '.join(HAZARDS)}")
    for hazard in hazard_list:
        if hazard not in HAZARD_CARDS:
            raise ValueError(f"unknown hazard {hazard!r}; choose from: {', '.join(HAZARDS)}")
    if "none" in hazard_list and len(hazard_list) > 1:
        raise ValueError("use none alone, or list the real hazards without none")
    today = (now.date() if isinstance(now, datetime) else (now or common.today()))
    repair_day = common.parse_date(date, "date") if date not in (None, "") else today
    if repair_day > today:
        raise ValueError("repair date cannot be in the future")
    review_day = common.parse_date(review_on, "review on")
    if review_day <= repair_day:
        raise ValueError("review on date must be after the repair date")
    if (review_day - repair_day).days > 90:
        raise ValueError("temporary repair review date must be within 90 days of the repair date")
    if any(h in HIGH_HAZARDS for h in hazard_list):
        risk = "high"
    elif any(h in ("hot", "sharp") for h in hazard_list):
        risk = "medium"
    else:
        risk = "low"
    card_list = _hazard_cards(hazard_list)
    stop = common.clean_text(stop_condition, 300, "stop condition") or card_list[0]["stop_line"]
    limit = common.clean_text(use_limit, 200, "use limit") or "Temporary repair only. Inspect before each use and keep out of use if anything changes."
    state = _state(workspace)
    label_id = f"repair-{int(state.get('next_label', 1))}"
    state["next_label"] = int(state.get("next_label", 1)) + 1
    row = {
        "id": label_id,
        "machine": clean_machine,
        "repair": clean_repair,
        "hazards": hazard_list,
        "risk": risk,
        "performed_by": common.clean_text(performed_by, 80, "performed by"),
        "date": repair_day.isoformat(),
        "review_on": review_day.isoformat(),
        "use_limit": limit,
        "stop_condition": stop,
        "safety_card_ids": [card["id"] for card in card_list],
        "status": "active",
        "retired_at": None,
        "retire_note": "",
    }
    row["label_text"] = label_text(row)
    state.setdefault("labels", {})[label_id] = row
    common.save_state(workspace, FILENAME, state)
    return {"message": f"Temporary-repair risk label saved: {label_id} ({risk.upper()} risk). Attach the label to the machine.", "label": row, "safety": card_list}


def list_labels(workspace: Any) -> List[Dict[str, Any]]:
    state = _state(workspace)
    return [state["labels"][key] for key in sorted(state.get("labels", {}))]


def check_labels(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    today = now.date() if isinstance(now, datetime) else (now or common.today())
    rows: List[Dict[str, Any]] = []
    for row in list_labels(workspace):
        if row.get("status") != "active":
            continue
        review = common.parse_date(row["review_on"], "review on")
        days_left = (review - today).days
        if days_left < 0:
            status = "EXPIRED_DO_NOT_USE"
            next_step = "Stop using the machine. The temporary repair is past its review date. Have a qualified person check it."
        elif days_left <= 7:
            status = "REVIEW_SOON"
            next_step = f"Have a qualified person check the temporary repair before {row['review_on']}."
        else:
            status = "ACTIVE_TEMPORARY"
            next_step = f"Temporary repair only. Inspect before each use. Review by {row['review_on']}."
        rows.append({"label": row, "status": status, "days_to_review": days_left, "next_step": next_step})
    counts = {
        "active_temporary": sum(1 for row in rows if row["status"] == "ACTIVE_TEMPORARY"),
        "review_soon": sum(1 for row in rows if row["status"] == "REVIEW_SOON"),
        "expired": sum(1 for row in rows if row["status"] == "EXPIRED_DO_NOT_USE"),
    }
    return {"labels": rows, "counts": counts, "note": "A temporary repair is never a permanent fix. A high-risk label means a qualified person must check the machine before use."}


def retire_label(workspace: Any, label_id: str, *, note: str = "") -> Dict[str, Any]:
    state = _state(workspace)
    key = str(label_id or "").strip()
    if key not in state.get("labels", {}):
        raise ValueError(f"unknown label id: {label_id}")
    row = state["labels"][key]
    if row.get("status") == "retired":
        raise ValueError(f"{key} is already retired")
    row["status"] = "retired"
    row["retired_at"] = common.now_iso()
    row["retire_note"] = common.clean_text(note, 300, "note")
    common.save_state(workspace, FILENAME, state)
    return {"message": f"Label {key} retired from the machine. The record is kept as history.", "label": row}


def format_check(report: Mapping[str, Any]) -> List[str]:
    counts = report["counts"]
    lines = [
        "Temporary-repair risk labels",
        f"Active temporary: {counts['active_temporary']}  |  Review soon: {counts['review_soon']}  |  Expired: {counts['expired']}",
    ]
    for item in report["labels"]:
        row = item["label"]
        lines.append(f"  [{item['status']}] {row['id']} {row['machine']} - {row['risk'].upper()} risk - review by {row['review_on']} ({item['days_to_review']} days)")
        lines.append("     Repair: " + row["repair"])
        lines.append("     Next step: " + item["next_step"])
        lines.append("     Stop line: " + row["stop_condition"])
    if not report["labels"]:
        lines.append("  No active temporary-repair labels.")
    lines.append("  " + report["note"])
    return lines


def format_labels(rows: List[Mapping[str, Any]]) -> List[str]:
    lines = [f"Temporary-repair labels: {len(rows)}"]
    for row in rows:
        lines.append(f"  {row['id']} [{row['status']}] {row['machine']} ({row['risk']} risk, review {row['review_on']})")
        for line in row["label_text"].splitlines():
            lines.append("    " + line)
    if not rows:
        lines.append("  None yet. Add one with: offgrid machine-first-aid label \"Machine\" \"Repair done\" --hazards electrical --review-on YYYY-MM-DD")
    return lines
