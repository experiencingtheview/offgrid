"""Salvage Scanner: AR labels with confidence, guided confirmation, price ranges.

Labels come from you or the phone hub. Confidence is capped below certainty
and marked as simulated when no tested phone hub is used. Price ranges only
come from source links and dates you record: https links, checked dates, and
a low and high value. Old entries become stale after 365 days. OffGrid never
fetches live prices, invents listings, or appraises items on its own.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Mapping, Optional

from . import phone_hub, round15_common as common, scavenger_route, safety_cards

FILENAME = "salvage_scanner.json"
CONFIDENCE_CAP_REAL = 0.85
CONFIDENCE_CAP_SIM = 0.55
CONFIDENCE_CAP_UNKNOWN = 0.3
PRICE_MAX_AGE_DAYS = 365
PASS_DECISIONS = ("resell", "reuse", "parts", "scrap", "skip")
LABEL_HINTS: Dict[str, str] = {
    "metal_part": "Metal part",
    "plastic_part": "Plastic part",
    "glass": "Glass",
    "wire_or_cable": "Wire or cable",
    "battery": "Battery",
    "electronics": "Electronics board",
    "furniture": "Furniture",
    "textile": "Fabric or textile",
    "container": "Container",
    "unknown": "Unknown item",
}
SALVAGE_SAFETY_NOTE = "Check the item for damage, sharp edges, chemicals, or stored energy before you move, cut, or sell it. Batteries, fuel tanks, and pressure vessels need special handling."


SalvageError = common.Round15Error


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"prices": {}, "next_price": 1, "assessments": {}, "next_assessment": 1, "latest": None})


def _normal_item(value: Any) -> str:
    return common.clean_text(value, 100, "item", required=True).casefold()


def _parse_labels(labels: Any) -> List[str]:
    if isinstance(labels, str):
        raw = [part.strip() for part in labels.split(",") if part.strip()]
    else:
        raw = [str(part).strip() for part in (labels or []) if str(part).strip()]
    if not raw:
        raise SalvageError("give at least one AR label, for example: --labels metal_part,battery")
    out: List[str] = []
    for part in raw:
        key = part.lower().replace(" ", "_").replace("-", "_")
        if key not in LABEL_HINTS:
            raise SalvageError(f"unknown label {part!r}; choose from: {', '.join(LABEL_HINTS)}. Faces, plates, and audio are not salvage labels.")
        if key not in out:
            out.append(key)
    return out


def assess(
    workspace: Any,
    item: str,
    condition: str,
    pass_decision: str,
    *,
    labels: Any = "",
    notes: str = "",
    simulation: bool = False,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    gate = phone_hub.require_camera(workspace, simulation=simulation)
    clean_item = common.clean_text(item, 100, "item", required=True)
    clean_condition = common.clean_text(condition, 120, "condition", required=True)
    decision = str(pass_decision or "").strip().lower()
    if decision not in PASS_DECISIONS:
        raise SalvageError(f"pass decision must be one of: {', '.join(PASS_DECISIONS)}")
    keys = _parse_labels(labels)
    simulated = bool(gate.get("simulated"))
    ceiling = CONFIDENCE_CAP_SIM if simulated else CONFIDENCE_CAP_REAL
    ar_labels: List[Dict[str, Any]] = []
    for key in keys:
        confidence = min(ceiling, CONFIDENCE_CAP_UNKNOWN) if key == "unknown" else ceiling
        ar_labels.append(
            {
                "id": key,
                "label": LABEL_HINTS[key],
                "confidence": round(confidence, 2),
                "confidence_percent": int(round(confidence * 100)),
                "source": "simulation" if simulated else "phone hub label (supplied)",
                "note": "Label supplied by you or the phone hub. Confidence is a capped ceiling, not a measured recognition score.",
            }
        )
    state = _state(workspace)
    assessment_id = f"salvage-{int(state.get('next_assessment', 1))}"
    state["next_assessment"] = int(state.get("next_assessment", 1)) + 1
    card = safety_cards.get_card("salvage")
    record = {
        "id": assessment_id,
        "item": clean_item,
        "item_key": _normal_item(clean_item),
        "condition": clean_condition,
        "pass_decision": decision,
        "labels": ar_labels,
        "notes": common.clean_text(notes, 500, "notes"),
        "simulation": bool(simulation),
        "simulated": simulated,
        "gate_note": gate["reason"],
        "created_at": common.now_iso(now),
        "safety_note": SALVAGE_SAFETY_NOTE,
        "stop_line": card["stop_line"],
    }
    state.setdefault("assessments", {})[assessment_id] = record
    state["latest"] = assessment_id
    common.save_state(workspace, FILENAME, state)
    confirmation_tests = [
        f"Look at the {LABEL_HINTS[key].lower()} from a second side in good light.",
        "Touch only with gloves if edges or residue may be sharp or dirty.",
        "Check for cracks, leaks, stored energy, or missing guards before you plan a second life for it.",
    ]
    if "battery" in keys:
        confirmation_tests.insert(0, "Check the battery for swelling, splits, or heat. Do not puncture, cut, or short it.")
    return {
        "message": f"Salvage assessment {assessment_id} saved with {len(ar_labels)} label(s). Confidence is capped at {int(ceiling * 100)}%{' and marked simulated' if simulated else ''}.",
        "assessment": record,
        "confirmation_tests": confirmation_tests,
        "gate": gate,
        "safety": card,
    }


def add_price(
    workspace: Any,
    item: str,
    low: Any,
    high: Any,
    source_url: str,
    checked_on: Any,
    *,
    condition: str = "",
    currency: str = "USD",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    clean_item = common.clean_text(item, 100, "item", required=True)
    low_value = common.as_number(low, "low price", low=0.0, high=1_000_000_000.0)
    high_value = common.as_number(high, "high price", low=0.0, high=1_000_000_000.0)
    if high_value < low_value:
        raise SalvageError("high price must be the same as or higher than low price")
    url = common.validate_https_url(source_url)
    today = now.date() if isinstance(now, datetime) else (now or common.today())
    checked = common.parse_date(checked_on, "checked on")
    if checked > today:
        raise SalvageError("checked on date cannot be in the future")
    curr = common.clean_text(currency, 3, "currency", required=True).upper()
    if len(curr) != 3 or not curr.isalpha():
        raise SalvageError("currency must be a three-letter code such as USD")
    state = _state(workspace)
    price_id = f"price-{int(state.get('next_price', 1))}"
    state["next_price"] = int(state.get("next_price", 1)) + 1
    row = {
        "id": price_id,
        "item": clean_item,
        "item_key": _normal_item(clean_item),
        "condition": common.clean_text(condition, 100, "condition"),
        "low": round(low_value, 2),
        "high": round(high_value, 2),
        "currency": curr,
        "source_url": url,
        "checked_on": checked.isoformat(),
        "recorded_at": common.now_iso(now),
        "max_age_days": PRICE_MAX_AGE_DAYS,
        "note": "You recorded this range from the linked source. OffGrid did not fetch a live price.",
    }
    state.setdefault("prices", {})[price_id] = row
    common.save_state(workspace, FILENAME, state)
    age = (today - checked).days
    stale = age > PRICE_MAX_AGE_DAYS
    return {
        "message": f"Price range saved for {clean_item}: {curr} {row['low']:g}-{row['high']:g} from a source checked {checked.isoformat()}"
        + (" (STALE: older than 365 days)." if stale else "."),
        "price": row,
        "stale": stale,
        "age_days": age,
    }


def prices(workspace: Any, item: str = "", *, now: Optional[datetime] = None, max_age_days: int = PRICE_MAX_AGE_DAYS) -> Dict[str, Any]:
    state = _state(workspace)
    today = now.date() if isinstance(now, datetime) else (now or common.today())
    key = _normal_item(item) if item not in (None, "") else ""
    rows: List[Dict[str, Any]] = []
    for price_id in sorted(state.get("prices", {})):
        raw = state["prices"][price_id]
        if key and raw.get("item_key") != key:
            continue
        row = dict(raw)
        checked = common.parse_date(row["checked_on"], "checked on")
        age = (today - checked).days
        row["age_days"] = age
        row["stale"] = age > int(max_age_days)
        rows.append(row)
    fresh = [row for row in rows if not row["stale"]]
    return {
        "item": item,
        "prices": rows,
        "fresh_count": len(fresh),
        "stale_count": len(rows) - len(fresh),
        "max_age_days": int(max_age_days),
        "note": "Only ranges you recorded from dated https sources appear here. No live prices, listings, or appraisals. Stale entries are shown for reference and are not used in a price range.",
        "stop_line": safety_cards.get_card("salvage")["stop_line"],
    }


def price_range(workspace: Any, item: str, *, now: Optional[datetime] = None, max_age_days: int = PRICE_MAX_AGE_DAYS) -> Dict[str, Any]:
    clean_item = common.clean_text(item, 100, "item", required=True)
    report = prices(workspace, clean_item, now=now, max_age_days=max_age_days)
    fresh = [row for row in report["prices"] if not row["stale"]]
    stale = [row for row in report["prices"] if row["stale"]]
    if not fresh:
        if stale:
            dates = ", ".join(sorted({row["checked_on"] for row in stale}))
            raise SalvageError(f"no current sourced price range for {clean_item}; the saved range(s) are stale (checked {dates}, older than {int(max_age_days)} days). Add a newer source with offgrid salvage-scanner price-add.")
        raise SalvageError(f"no sourced price range for {clean_item}. Add one with offgrid salvage-scanner price-add \"{clean_item}\" --low N --high N --source-url https://... --checked-on YYYY-MM-DD. OffGrid never invents prices.")
    currencies = sorted({row["currency"] for row in fresh})
    if len(currencies) != 1:
        raise SalvageError("fresh price ranges use different currencies; add sources in one currency or compare them yourself")
    low = min(float(row["low"]) for row in fresh)
    high = max(float(row["high"]) for row in fresh)
    today = now.date() if isinstance(now, datetime) else (now or common.today())
    card = safety_cards.get_card("salvage")
    return {
        "item": clean_item,
        "low": round(low, 2),
        "high": round(high, 2),
        "currency": currencies[0],
        "range_text": f"{currencies[0]} {low:g}-{high:g}",
        "prices": fresh,
        "sources": [{"url": row["source_url"], "checked_on": row["checked_on"], "id": row["id"]} for row in fresh],
        "stale_count": len(stale),
        "as_of": today.isoformat(),
        "note": "Combined only from the dated https sources shown. This is not an appraisal or an offer. Check local rules for selling or scrapping.",
        "stop_line": card["stop_line"],
    }


def plan(
    workspace: Any,
    item: str,
    condition: str,
    pass_decision: str,
    *,
    labels: Any = "",
    notes: str = "",
    price_item: str = "",
    simulation: bool = False,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    assessment = assess(workspace, item, condition, pass_decision, labels=labels, notes=notes, simulation=simulation, now=now)
    decision = assessment["assessment"]["pass_decision"]
    today = now.date() if isinstance(now, datetime) else (now or common.today())
    price_info: Optional[Dict[str, Any]] = None
    if decision != "skip":
        price_info = price_range(workspace, price_item or item, now=now)
    passport_entry = scavenger_route.add_passport_entry(
        workspace,
        source="salvage scanner",
        item=assessment["assessment"]["item"],
        condition=assessment["assessment"]["condition"],
        safety_note=SALVAGE_SAFETY_NOTE[:220],
        found_on=today.isoformat(),
        now=today,
    )
    state = _state(workspace)
    assessment_id = assessment["assessment"]["id"]
    state["assessments"][assessment_id]["passport_id"] = passport_entry["id"]
    state["assessments"][assessment_id]["price_range"] = price_info
    state["assessments"][assessment_id]["pass_decision"] = decision
    common.save_state(workspace, FILENAME, state)
    card = safety_cards.get_card("salvage")
    return {
        "message": f"Salvage plan saved for {assessment['assessment']['item']}: {decision}"
        + (f", sourced range {price_info['range_text']} (as of {price_info['as_of']})." if price_info else ", no price needed for skip."),
        "assessment": state["assessments"][assessment_id],
        "labels": assessment["assessment"]["labels"],
        "confirmation_tests": assessment["confirmation_tests"],
        "price_range": price_info,
        "passport_entry": passport_entry,
        "gate": assessment["gate"],
        "safety": card,
        "note": "AR labels are text labels with capped confidence, not automatic recognition. Passport records the find locally; nothing is listed, sold, uploaded, or deleted.",
    }


def history(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    rows = [state["assessments"][key] for key in sorted(state.get("assessments", {}))]
    return {"assessments": rows, "count": len(rows), "note": "Local salvage assessments only. No photos are stored."}


def format_assessment(report: Mapping[str, Any]) -> List[str]:
    row = report["assessment"]
    lines = [
        f"Salvage Scanner: {row['id']} - {row['item']} ({row['condition']})",
        f"Pass decision: {row['pass_decision']}",
        ("SIMULATION: no phone camera or NPU was used." if row.get("simulated") else str(row.get("gate_note") or "")),
        "AR labels (from you or the phone hub, confidence capped below certainty):",
    ]
    for label in row.get("labels") or []:
        lines.append(f"  - {label['label']}: {label['confidence_percent']}% confidence (source: {label['source']})")
    lines.append("Guided confirmation tests:")
    for test in report.get("confirmation_tests") or []:
        lines.append("  - " + test)
    price = report.get("price_range")
    if price:
        lines.append(f"Sourced price range for {price['item']}: {price['range_text']} (as of {price['as_of']})")
        for source in price["sources"]:
            lines.append(f"  Source: {source['url']} (checked {source['checked_on']})")
        if price.get("stale_count"):
            lines.append(f"  {price['stale_count']} stale range(s) were not used.")
    elif row.get("pass_decision") == "skip":
        lines.append("Price range: none needed for a skip decision.")
    passport = report.get("passport_entry")
    if passport:
        lines.append(f"Salvage passport updated: {passport['id']} ({passport['item']} from {passport['source']})")
    lines.append("Note: " + str(report.get("note") or row.get("safety_note") or ""))
    lines.append(row.get("stop_line") or "")
    for card_line in safety_cards.format_card(report["safety"]):
        lines.append(card_line)
    return lines


def format_prices(report: Mapping[str, Any]) -> List[str]:
    lines = ["Salvage Scanner sourced price ranges"]
    if not report["prices"]:
        lines.append("  No price ranges saved yet.")
    for row in report["prices"]:
        mark = "STALE" if row["stale"] else "current"
        lines.append(
            f"  - {row['item']}: {row['currency']} {row['low']:g}-{row['high']:g} [{mark}, checked {row['checked_on']}, {row['age_days']} days old]"
        )
        lines.append(f"      Source: {row['source_url']}")
    lines.append("Note: " + report["note"])
    lines.append(report["stop_line"])
    return lines
