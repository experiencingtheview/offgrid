"""Community Radio Station Kit: local plan, law checks, and readiness.

This tool does not grant a licence, interpret the law for you, or verify a
licence for you. It helps you keep a current official rule check, your
licence or permission details, and a practical station checklist together.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, Mapping, Optional

from . import round14_common as common
from . import safety_cards

FILENAME = "radio_station_kit.json"
LICENSE_STATUSES = ("unknown", "pending", "licensed", "unlicensed_allowed")
CURRENT_DAYS = 180

CHECKLIST = [
    "Find the radio regulator for your country and area and read the current official rules.",
    "Record your licence or permission, call sign, frequency, power limit, and antenna rules.",
    "Check whether your licence allows the content, music, sponsorship, and station identification you plan.",
    "Check local rules for emergency alerts, station logs, antenna safety, and interference.",
    "Keep a copy of the current rules and the date you checked them with the station plan.",
    "Repeat the check when the rules change, or at least every 180 days, and before any equipment change.",
]


RadioKitError = common.Round14Error


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"station": None, "checks": [], "next_check": 1})


def _check_date(value: Any, field: str, now: Optional[datetime]) -> Any:
    parsed = common.parse_date(value, field)
    current = (now or datetime.now()).date() if isinstance(now, datetime) else (now or common.today())
    if parsed > current:
        raise RadioKitError(f"{field} cannot be in the future")
    return parsed


def plan(
    workspace: Any,
    station_name: str,
    *,
    country: str,
    region: str = "",
    regulator: str = "",
    license_status: str = "unknown",
    reference: str = "",
    call_sign: str = "",
    frequency: str = "",
    power: str = "",
) -> Dict[str, Any]:
    name = common.clean_text(station_name, 100, "station name", required=True)
    country_clean = common.clean_text(country, 80, "country", required=True)
    status = str(license_status or "unknown").strip().lower()
    if status not in LICENSE_STATUSES:
        raise RadioKitError(f"licence status must be one of: {', '.join(LICENSE_STATUSES)}")
    ref = common.clean_text(reference, 160, "licence reference")
    if status in ("licensed", "unlicensed_allowed") and not ref:
        raise RadioKitError("record the licence number or the rule or written permission reference with --reference")
    station = {
        "name": name,
        "country": country_clean,
        "region": common.clean_text(region, 80, "region"),
        "regulator": common.clean_text(regulator, 120, "regulator"),
        "license_status": status,
        "reference": ref,
        "call_sign": common.clean_text(call_sign, 40, "call sign"),
        "frequency": common.clean_text(frequency, 60, "frequency"),
        "power": common.clean_text(power, 60, "power"),
        "updated_at": common.now_iso(),
    }
    state = _state(workspace)
    state["station"] = station
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Radio station plan saved: {name}. This is not a licence or legal advice.",
        "station": station,
        "checklist": list(CHECKLIST),
        "safety": safety_cards.get_card("radio_station"),
    }


def set_license(workspace: Any, status: str, *, reference: str = "", call_sign: str = "") -> Dict[str, Any]:
    state = _state(workspace)
    station = state.get("station")
    if not station:
        raise RadioKitError("save the station plan first: offgrid radio-station-kit plan \"Name\" --country \"...\"")
    value = str(status or "").strip().lower()
    if value not in LICENSE_STATUSES:
        raise RadioKitError(f"licence status must be one of: {', '.join(LICENSE_STATUSES)}")
    ref = common.clean_text(reference, 160, "licence reference")
    if value in ("licensed", "unlicensed_allowed") and not ref:
        raise RadioKitError("record the licence number or the rule or written permission reference with --reference")
    station["license_status"] = value
    station["reference"] = ref
    if str(call_sign or "").strip():
        station["call_sign"] = common.clean_text(call_sign, 40, "call sign")
    station["updated_at"] = common.now_iso()
    common.save_state(workspace, FILENAME, state)
    return {"message": f"Licence status recorded as {value}. OffGrid does not verify this with the regulator.", "station": station}


def add_law_check(
    workspace: Any,
    source: str,
    url: str,
    checked_on: Any,
    *,
    notes: str,
    confirmed_current: bool = False,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    state = _state(workspace)
    if not state.get("station"):
        raise RadioKitError("save the station plan first: offgrid radio-station-kit plan ...")
    if not confirmed_current:
        raise RadioKitError("confirm that you checked the current official rules with --confirmed-current before saving this check")
    clean_source = common.clean_text(source, 160, "source", required=True)
    clean_url = str(url or "").strip()
    if not clean_url.startswith("https://") or " " in clean_url or len(clean_url) > 500:
        raise RadioKitError("source URL must be a single https:// link to the regulator or official rules")
    day = _check_date(checked_on, "checked on", now)
    clean_notes = common.clean_text(notes, 600, "notes", required=True)
    check_id = f"law-check-{int(state.get('next_check', 1))}"
    state["next_check"] = int(state.get("next_check", 1)) + 1
    record = {
        "id": check_id,
        "source": clean_source,
        "url": clean_url,
        "checked_on": day.isoformat(),
        "notes": clean_notes,
        "confirmed_current": True,
        "recorded_at": common.now_iso(),
    }
    state.setdefault("checks", []).append(record)
    common.save_state(workspace, FILENAME, state)
    return {"message": f"Current-law check saved: {check_id} from {clean_source} on {record['checked_on']}.", "check": record}


def readiness(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    station = state.get("station")
    current = now.date() if isinstance(now, datetime) else (now or common.today())
    checks = sorted(state.get("checks", []), key=lambda row: str(row.get("checked_on") or ""))
    latest = checks[-1] if checks else None
    age_days = (current - common.parse_date(latest["checked_on"], "checked on")).days if latest else None
    law_current = bool(latest and age_days is not None and 0 <= age_days <= CURRENT_DAYS)
    issues: List[str] = []
    if not station:
        issues.append("No station plan saved yet.")
    else:
        if not latest:
            issues.append("No current-law check recorded yet.")
        elif not law_current:
            issues.append(f"Your latest law check is {age_days} days old (limit {CURRENT_DAYS} days). Check the current rules again.")
        if station.get("license_status") in ("unknown", "pending"):
            issues.append("Licence or permission status is not confirmed yet. Do not transmit until you check the rules.")
        elif not station.get("reference"):
            issues.append("No licence or rule reference is recorded.")
        if not station.get("regulator"):
            issues.append("Regulator name is not recorded. Add it to the plan or notes so the next check is clear.")
    ready = bool(station and law_current and station.get("license_status") in ("licensed", "unlicensed_allowed") and station.get("reference"))
    if ready:
        verdict = "RECORDED READY: your saved law check is current and your licence status is recorded. This is not legal advice or a licence."
    else:
        verdict = "STOP: CHECK CURRENT LAW AND LICENCE. Do not transmit until the issues above are fixed and you confirm the current rules with the regulator."
    return {
        "schema": "offgrid.radio-station-kit/1",
        "station": station,
        "latest_law_check": latest,
        "law_check_current": law_current,
        "age_days": age_days,
        "current_days": CURRENT_DAYS,
        "recorded_ready": ready,
        "verdict": verdict,
        "issues": issues,
        "checklist": list(CHECKLIST),
        "not_legal_advice": True,
        "safety": safety_cards.get_card("radio_station"),
    }


def format_readiness(report: Mapping[str, Any]) -> List[str]:
    lines = ["Community Radio Station Kit", str(report["verdict"]), "This is not legal advice. OffGrid does not verify licences or grant permission to transmit."]
    station = report.get("station")
    if station:
        lines.append(f"Station: {station['name']} ({station['country']}{', ' + station['region'] if station['region'] else ''})")
        lines.append(f"Regulator: {station['regulator'] or 'not recorded'}  |  Licence status: {station['license_status']}  |  Reference: {station['reference'] or 'not recorded'}")
        if station["call_sign"] or station["frequency"] or station["power"]:
            lines.append(f"Call sign: {station['call_sign'] or 'not set'}  |  Frequency: {station['frequency'] or 'not set'}  |  Power: {station['power'] or 'not set'}")
    latest = report.get("latest_law_check")
    if latest:
        lines.append(f"Latest law check: {latest['checked_on']} ({report['age_days']} days old) - {latest['source']} - {latest['url']}")
        lines.append(f"  Notes: {latest['notes']}")
    else:
        lines.append("Latest law check: none recorded.")
    if report["issues"]:
        lines.append("Issues to fix:")
        lines.extend("  - " + issue for issue in report["issues"])
    lines.append("Legal-awareness checklist:")
    lines.extend("  - " + item for item in report["checklist"])
    lines.extend(safety_cards.format_card(report["safety"]))
    return lines
