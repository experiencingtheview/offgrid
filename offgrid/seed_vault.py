"""Community Seed Vault: local seed lot inventory, viability tests, and sharing.

Lots stay in private local state. Nothing is shared or uploaded automatically.
A shared withdrawal requires a current (365-day) https local-rules check and
refuses treated seed. The vault never claims a seed is alive or safe to plant
from age alone; it tracks the last germination test and marks old tests for a
retest. Follow current local seed-sharing and plant-health rules.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional

from . import round12_common as common, safety_cards

FILENAME = "seed_vault.json"
UNITS = ("packets", "grams", "seeds")
TEST_MAX_AGE_DAYS = 365


class SeedVaultError(common.Round12Error):
    pass


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(
        workspace,
        FILENAME,
        lambda: {"lots": {}, "next_lot": 1, "withdrawals": [], "next_withdrawal": 1},
    )


def _card() -> Dict[str, Any]:
    return safety_cards.get_card("seed_vault")


def _get_lot(state: Mapping[str, Any], lot_id: Any) -> Dict[str, Any]:
    key = str(lot_id or "").strip().lower()
    lot = (state.get("lots") or {}).get(key)
    if not lot:
        raise SeedVaultError(f"no seed lot with id {lot_id!r}. Run: offgrid seed-vault list")
    return lot


def add_lot(
    workspace: Any,
    name: str,
    crop: str,
    *,
    quantity: Any,
    unit: str = "packets",
    owner: str = "",
    shareable: bool = False,
    treated: bool = False,
    moisture_pct: Any = None,
    stored_on: Any = None,
    location: str = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    clean_name = common.clean_text(name, 80, "lot name", required=True)
    clean_crop = common.clean_text(crop, 60, "crop", required=True)
    amount = common.as_number(quantity, "quantity", low=0.001, high=1000000.0)
    unit_key = str(unit or "packets").strip().lower()
    if unit_key not in UNITS:
        raise SeedVaultError(f"unit must be one of: {', '.join(UNITS)}")
    if treated and shareable:
        raise SeedVaultError("treated seed must never be marked shareable. Keep it out of shared vault withdrawal.")
    moisture = None
    if moisture_pct not in (None, ""):
        moisture = round(common.as_number(moisture_pct, "moisture percent", low=0.0, high=30.0), 1)
    state = _state(workspace)
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    lot_id = f"lot-{int(state.get('next_lot', 1))}"
    state["next_lot"] = int(state.get("next_lot", 1)) + 1
    row = {
        "id": lot_id,
        "name": clean_name,
        "crop": clean_crop,
        "quantity": round(amount, 3),
        "initial_quantity": round(amount, 3),
        "unit": unit_key,
        "owner": common.clean_text(owner, 80, "owner"),
        "shareable": bool(shareable),
        "treated": bool(treated),
        "moisture_pct": moisture,
        "stored_on": common.parse_date(stored_on, "stored on").isoformat() if stored_on not in (None, "") else current.date().isoformat(),
        "location": common.clean_text(location, 120, "location"),
        "tests": [],
        "last_test": None,
        "withdrawn_total": 0.0,
        "created_at": common.now_iso(current),
    }
    state.setdefault("lots", {})[lot_id] = row
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Seed lot saved: {lot_id} {clean_name} ({clean_crop}), {amount:g} {unit_key}. Shareable: {'yes' if shareable else 'no'}.",
        "lot": row,
        "safety": _card(),
        "note": "Local record only. Treated seed is never shared. Follow current local seed-sharing rules.",
    }


def record_test(
    workspace: Any,
    lot_id: str,
    *,
    germinated: Any,
    tested: Any,
    tested_on: Any = None,
    note: str = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    germ = common.as_number(germinated, "germinated seeds", low=0.0, high=100000.0)
    total = common.as_number(tested, "tested seeds", low=1.0, high=100000.0)
    if germ > total:
        raise SeedVaultError("germinated seeds cannot be more than tested seeds")
    if int(germ) != germ or int(total) != total:
        raise SeedVaultError("germinated and tested counts must be whole numbers")
    day = common.parse_date(tested_on, "tested on") if tested_on not in (None, "") else current.date()
    if day > current.date():
        raise SeedVaultError("tested on cannot be in the future")
    state = _state(workspace)
    lot = _get_lot(state, lot_id)
    pct = round(100.0 * germ / total, 1)
    row = {
        "id": f"test-{len(lot.get('tests') or []) + 1}",
        "germinated": int(germ),
        "tested": int(total),
        "germination_pct": pct,
        "tested_on": day.isoformat(),
        "note": common.clean_text(note, 300, "note"),
        "recorded_at": common.now_iso(current),
    }
    lot.setdefault("tests", []).append(row)
    last = lot.get("last_test")
    keep_new = True
    if isinstance(last, Mapping) and last.get("tested_on"):
        try:
            keep_new = day >= common.parse_date(last.get("tested_on"), "tested on")
        except common.Round12Error:
            keep_new = True
    if keep_new:
        lot["last_test"] = row
    common.save_state(workspace, FILENAME, state)
    verdict = "LOW_VIABILITY" if pct < 70.0 else "OK_TEST"
    return {
        "message": f"{lot['id']} test saved: {pct:g}% germinated ({int(germ)} of {int(total)}) on {day.isoformat()}.",
        "test": row,
        "verdict": verdict,
        "lot": lot,
        "safety": _card(),
        "note": "Germination below 70% means low viability. Grow out, compost, or do not share that lot. Test results come from your own count.",
    }


def _valid_rule_check(checked_on: Any, now: datetime) -> str:
    day = common.parse_date(checked_on, "rule check date")
    if day > now.date():
        raise SeedVaultError("rule check date cannot be in the future")
    age = (now.date() - day).days
    if age > TEST_MAX_AGE_DAYS:
        raise SeedVaultError(f"rule check is {age} days old; check current local seed-sharing rules within {TEST_MAX_AGE_DAYS} days first")
    return day.isoformat()


def withdraw(
    workspace: Any,
    lot_id: str,
    *,
    quantity: Any,
    for_sharing: bool = False,
    rule_check_on: Any = None,
    rule_source: str = "",
    recipient: str = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    amount = common.as_number(quantity, "quantity", low=0.001, high=1000000.0)
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    state = _state(workspace)
    lot = _get_lot(state, lot_id)
    if amount > float(lot["quantity"]) + 1e-9:
        raise SeedVaultError(f"only {lot['quantity']:g} {lot['unit']} of {lot['id']} is left")
    checked_on = ""
    source = ""
    if for_sharing:
        if lot.get("treated"):
            raise SeedVaultError("treated seed cannot be shared or withdrawn for sharing")
        if not lot.get("shareable"):
            raise SeedVaultError(f"seed lot {lot['id']} is not marked shareable. Keep it for your own use.")
        if rule_check_on in (None, ""):
            raise SeedVaultError("sharing needs a current local-rules check date (--rule-checked-on YYYY-MM-DD) and https source (--rule-source)")
        checked_on = _valid_rule_check(rule_check_on, current)
        source = common.validate_https_url(rule_source, "rule source URL")
    lot["quantity"] = round(float(lot["quantity"]) - amount, 3)
    lot["withdrawn_total"] = round(float(lot.get("withdrawn_total") or 0.0) + amount, 3)
    withdrawal_id = f"withdrawal-{int(state.get('next_withdrawal', 1))}"
    state["next_withdrawal"] = int(state.get("next_withdrawal", 1)) + 1
    row = {
        "id": withdrawal_id,
        "lot_id": lot["id"],
        "quantity": round(amount, 3),
        "unit": lot["unit"],
        "for_sharing": bool(for_sharing),
        "recipient": common.clean_text(recipient, 80, "recipient"),
        "rule_checked_on": checked_on,
        "rule_source": source,
        "at": common.now_iso(current),
    }
    state.setdefault("withdrawals", []).append(row)
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"{withdrawal_id} saved: {amount:g} {lot['unit']} of {lot['id']} withdrawn" + (" for sharing" if for_sharing else " for your own use") + f". {lot['quantity']:g} {lot['unit']} left.",
        "withdrawal": row,
        "lot": lot,
        "safety": _card(),
        "note": "No seed is shared automatically. The rule check is your record, not a legal permission.",
    }


def _lot_state(lot: Mapping[str, Any], current: datetime) -> Dict[str, Any]:
    last = lot.get("last_test")
    test_age = None
    retest_due = True
    germ_pct = None
    if last:
        germ_pct = last["germination_pct"]
        test_day = common.parse_date(last["tested_on"], "tested on")
        test_age = (current.date() - test_day).days
        retest_due = test_age > TEST_MAX_AGE_DAYS
    if float(lot["quantity"]) <= 0:
        status = "empty"
    elif lot.get("treated"):
        status = "treated_do_not_share"
    elif not last:
        status = "untested"
    elif germ_pct is not None and germ_pct < 70.0:
        status = "low_viability"
    elif retest_due:
        status = "retest_due"
    else:
        status = "ok"
    return {
        "status": status,
        "germination_pct": germ_pct,
        "test_age_days": test_age,
        "retest_due": retest_due,
        "available": lot["quantity"],
    }


def list_lots(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    state = _state(workspace)
    rows = []
    for key in sorted(state.get("lots") or {}):
        lot = state["lots"][key]
        rows.append(dict({k: lot[k] for k in ("id", "name", "crop", "quantity", "unit", "owner", "shareable", "treated", "stored_on", "location")}, **_lot_state(lot, current)))
    return {
        "lots": rows,
        "count": len(rows),
        "withdrawals": len(state.get("withdrawals") or []),
        "note": "Local seed vault records only. Treated seed is never shared.",
    }


def status(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    listing = list_lots(workspace, now=now)
    state = _state(workspace)
    return {
        "configured": bool(listing["lots"]),
        "lots": listing["lots"],
        "counts": {
            "lots": listing["count"],
            "shareable": sum(1 for row in listing["lots"] if row["shareable"]),
            "retest_due": sum(1 for row in listing["lots"] if row["retest_due"] and row["quantity"] > 0),
            "withdrawals": len(state.get("withdrawals") or []),
        },
        "note": "Local seed vault records only. No seed is shared automatically. Follow current local seed-sharing rules.",
        "safety": _card(),
    }


def format_status(report: Mapping[str, Any]) -> List[str]:
    lines = ["Community Seed Vault (local only)"]
    if not report.get("lots"):
        lines.append("  No seed lots yet. Run: offgrid seed-vault add-lot \"Beans\" beans --quantity 20 --unit packets --owner \"Sam\"")
    for row in report.get("lots", []):
        lines.append(
            f"  {row['id']}: {row['name']} ({row['crop']}) {row['quantity']:g} {row['unit']} [{row['status']}]"
            + (" shareable" if row["shareable"] else " not shareable")
            + (" TREATED" if row["treated"] else "")
            + (f", germination {row['germination_pct']:g}%" if row.get("germination_pct") is not None else ", untested")
            + (f", stored {row['stored_on']}" if row.get("stored_on") else "")
        )
        if row.get("test_age_days") is not None and row.get("retest_due"):
            lines.append(f"      Last test is {row['test_age_days']} days old; run a new germination test.")
    lines.append(str(report.get("note") or ""))
    for line in safety_cards.format_card(report.get("safety") or _card()):
        lines.append(line)
    return lines
