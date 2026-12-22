"""Fishing & Foraging Log: local harvest notes with local-rules awareness.

You record a dated check of current local fishing, hunting, or foraging rules
from an https source before you log a kept harvest. A rule check is current for
365 days and is tied to the place name you enter. The tool does not know the
law, does not issue a permit, and does not tell you a plant or fish is safe to
eat. Never eat a wild plant or fungus unless you are certain of its identity.
Check local fish advisories and land rules each time.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional

from . import round12_common as common, safety_cards

FILENAME = "fishing_foraging_log.json"
KINDS = ("fish", "foraging")
CHECK_MAX_AGE_DAYS = 365


class HarvestLogError(common.Round12Error):
    pass


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(
        workspace,
        FILENAME,
        lambda: {"checks": {}, "entries": {}, "next_check": 1, "next_entry": 1},
    )


def _card() -> Dict[str, Any]:
    return safety_cards.get_card("foraging")


def check_rules(
    workspace: Any,
    location_label: str,
    *,
    rule_source: str,
    checked_on: Any = None,
    kind: str = "both",
    notes: str = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    place = common.clean_text(location_label, 100, "location", required=True)
    kind_key = str(kind or "both").strip().lower()
    if kind_key not in ("fish", "foraging", "both"):
        raise HarvestLogError("kind must be fish, foraging, or both")
    source = common.validate_https_url(rule_source, "rule source URL")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    day = common.parse_date(checked_on, "checked on") if checked_on not in (None, "") else current.date()
    if day > current.date():
        raise HarvestLogError("checked on cannot be in the future")
    state = _state(workspace)
    check_id = f"rulecheck-{int(state.get('next_check', 1))}"
    state["next_check"] = int(state.get("next_check", 1)) + 1
    row = {
        "id": check_id,
        "location": place,
        "location_key": place.casefold(),
        "kind": kind_key,
        "rule_source": source,
        "checked_on": day.isoformat(),
        "max_age_days": CHECK_MAX_AGE_DAYS,
        "notes": common.clean_text(notes, 500, "notes"),
        "recorded_at": common.now_iso(current),
    }
    state.setdefault("checks", {})[check_id] = row
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Local rules check saved: {check_id} for {place} ({kind_key}) on {day.isoformat()} from {source}. Your record, not a legal permission.",
        "check": row,
        "safety": _card(),
        "note": "Rules and fish advisories change. Check the current official source before each harvest and keep this date.",
    }


def _current_check(state: Mapping[str, Any], place: str, kind: str, on_date: Any) -> Dict[str, Any]:
    key = place.casefold()
    matches = []
    for row in (state.get("checks") or {}).values():
        if row["location_key"] != key:
            continue
        if row["kind"] not in ("both", kind):
            continue
        age = (on_date - common.parse_date(row["checked_on"])).days
        if age < 0:
            continue
        if age <= CHECK_MAX_AGE_DAYS:
            matches.append((row["checked_on"], row))
    if not matches:
        raise HarvestLogError(f"no current local-rules check for {place!r} within {CHECK_MAX_AGE_DAYS} days. Run: offgrid fishing-foraging check-rules \"{place}\" --source-url https://... --checked-on YYYY-MM-DD")
    matches.sort(key=lambda item: item[0])
    return matches[-1][1]


def log_entry(
    workspace: Any,
    kind: str,
    species: str,
    location_label: str,
    *,
    count: Any = 1,
    kept: bool = True,
    confident_id: bool = False,
    notes: str = "",
    harvested_on: Any = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    kind_key = str(kind or "").strip().lower()
    if kind_key not in KINDS:
        raise HarvestLogError("kind must be fish or foraging")
    clean_species = common.clean_text(species, 100, "species", required=True)
    place = common.clean_text(location_label, 100, "location", required=True)
    amount = common.as_number(count, "count", low=1.0, high=10000.0)
    if int(amount) != amount:
        raise HarvestLogError("count must be a whole number")
    if kind_key == "foraging" and kept and not confident_id:
        raise HarvestLogError("never eat a wild plant or fungus unless you are certain of its identity. Ask an expert or extension office first, then log with --confident-id.")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    day = common.parse_date(harvested_on, "harvested on") if harvested_on not in (None, "") else current.date()
    if day > current.date():
        raise HarvestLogError("harvested on cannot be in the future")
    state = _state(workspace)
    check = _current_check(state, place, kind_key, day)
    entry_id = f"entry-{int(state.get('next_entry', 1))}"
    state["next_entry"] = int(state.get("next_entry", 1)) + 1
    row = {
        "id": entry_id,
        "kind": kind_key,
        "species": clean_species,
        "location": place,
        "count": int(amount),
        "kept": bool(kept),
        "confident_id": bool(confident_id),
        "harvested_on": day.isoformat(),
        "rule_check_id": check["id"],
        "rule_source": check["rule_source"],
        "rule_checked_on": check["checked_on"],
        "notes": common.clean_text(notes, 500, "notes"),
        "logged_at": common.now_iso(current),
    }
    state.setdefault("entries", {})[entry_id] = row
    common.save_state(workspace, FILENAME, state)
    warnings = ["This log is your record, not a legal permission and not an identification or food-safety check."]
    if kind_key == "fish":
        warnings.append("Check local fish consumption advisories before eating your catch. You cannot tell if fish are contaminated by look or smell.")
    else:
        warnings.append("Wash foraged food well, avoid busy roads and sprayed or contaminated ground, and cook until steaming hot when making warm dishes.")
    return {
        "message": f"{entry_id} saved: {kind_key} {clean_species} at {place} x{int(amount)} on {day.isoformat()} (rule check {check['id']}).",
        "entry": row,
        "warnings": warnings,
        "safety": _card(),
        "note": "Local log only. Rules, seasons, limits, and advisories can change. Check the current official source.",
    }


def list_entries(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    entries = [state["entries"][key] for key in sorted(state.get("entries") or {})]
    checks = [state["checks"][key] for key in sorted(state.get("checks") or {})]
    return {"entries": entries, "checks": checks, "count": len(entries), "note": "Local harvest log only."}


def status(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    entries = [state["entries"][key] for key in sorted(state.get("entries") or {})]
    checks = [state["checks"][key] for key in sorted(state.get("checks") or {})]
    return {
        "configured": bool(entries or checks),
        "counts": {"entries": len(entries), "rule_checks": len(checks), "kept": sum(1 for row in entries if row["kept"])},
        "entries": entries,
        "checks": checks,
        "message": f"Harvest log: {len(entries)} entr(ies), {len(checks)} local rules check(s)." if entries or checks else "No harvest log yet. Run: offgrid fishing-foraging check-rules \"Creek\" --source-url https://... --checked-on YYYY-MM-DD",
        "note": "Local harvest log only. Check current local rules and advisories. Never eat a wild plant or fungus unless you are certain of its identity.",
        "safety": _card(),
    }


def format_entries(report: Mapping[str, Any]) -> List[str]:
    lines = ["Fishing & Foraging Log (local, local-rules aware)"]
    if not report.get("entries"):
        lines.append("  No harvest entries yet.")
    for row in report.get("entries", []):
        lines.append(
            f"  {row['id']}: {row['harvested_on']} {row['kind']} {row['species']} x{row['count']} at {row['location']}"
            + (" (kept)" if row["kept"] else " (released)")
            + f" [rule check {row['rule_check_id']} on {row['rule_checked_on']}]"
        )
        if row.get("notes"):
            lines.append("      " + row["notes"])
    if report.get("checks"):
        lines.append("Local rules checks:")
        for row in report["checks"]:
            lines.append(f"  - {row['id']}: {row['location']} ({row['kind']}) checked {row['checked_on']} - {row['rule_source']}")
    lines.append(str(report.get("note") or ""))
    for line in safety_cards.format_card(report.get("safety") or _card()):
        lines.append(line)
    return lines
