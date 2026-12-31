"""Household shutoff map: local utility shutoff locations and printable card.

This tool only stores notes you choose to enter. It does not touch a valve,
breaker, or gas meter, does not call a utility, and does not upload anything.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import round16_common as common
from . import safety_cards

FILENAME = "shutoff_map.json"
SYSTEMS = ("water", "electric", "gas")
SYSTEM_LABELS = {
    "water": "Water main valve",
    "electric": "Electric main breaker",
    "gas": "Gas meter valve",
}
SYSTEM_ALIASES = {
    "water": "water",
    "main_water": "water",
    "electric": "electric",
    "electricity": "electric",
    "power": "electric",
    "main_electric": "electric",
    "gas": "gas",
    "natural_gas": "gas",
    "propane": "gas",
}
TIPS = [
    "Keep a printed card near each main exit and a suitable wrench near the gas meter if you have gas service.",
    "Never practice turning off the gas meter valve. If gas is shut off for any reason, only a qualified professional may turn it back on.",
    "If you smell gas or hear hissing, get everyone out first. Do not touch electrical switches, light matches, or use a phone inside. Call from a safe place.",
    "Only shut off electricity if it is dry and safe to reach. Never wade through standing water to reach a breaker panel.",
    "Label each breaker or valve in plain words so another household member can find it in the dark.",
]


ShutoffError = common.Round16Error


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(
        workspace,
        FILENAME,
        lambda: {"schema": "offgrid.shutoff-map/1", "locations": {}, "labels": [], "next_label": 1, "updated_at": ""},
    )


def _system(value: Any) -> str:
    key = str(value or "").strip().lower()
    key = SYSTEM_ALIASES.get(key, key)
    if key not in SYSTEMS:
        raise ShutoffError("system must be water, electric, or gas")
    return key


def record(
    workspace: Any,
    system: Any,
    location: Any = "",
    *,
    notes: Any = "",
    not_applicable: bool = False,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    key = _system(system)
    state = _state(workspace)
    note_text = common.clean_text(notes, 300, "notes")
    if not_applicable:
        if str(location or "").strip():
            raise ShutoffError("give a location or --not-applicable, not both")
        entry = {
            "system": key,
            "label": SYSTEM_LABELS[key],
            "status": "not_applicable",
            "location": "",
            "notes": note_text,
            "updated_at": common.now_iso(now),
        }
        message = f"Marked {SYSTEM_LABELS[key]} as not applicable. Confirm with your utility or landlord that this utility is truly not present."
    else:
        place = common.clean_text(location, 200, "location", required=True)
        entry = {
            "system": key,
            "label": SYSTEM_LABELS[key],
            "status": "recorded",
            "location": place,
            "notes": note_text,
            "updated_at": common.now_iso(now),
        }
        message = f"Saved {SYSTEM_LABELS[key]} location: {place}. No utility was turned off."
    state.setdefault("locations", {})[key] = entry
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {"message": message, "entry": entry, "safety": safety_cards.get_card("shutoffs")}


def add_label(
    workspace: Any,
    name: Any,
    location: Any = "",
    *,
    system: Any = "electric",
    notes: Any = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    key = _system(system)
    label_name = common.clean_text(name, 80, "label name", required=True)
    place = common.clean_text(location, 160, "location")
    state = _state(workspace)
    label = {
        "id": f"label-{int(state.get('next_label', 1))}",
        "system": key,
        "name": label_name,
        "location": place,
        "notes": common.clean_text(notes, 240, "notes"),
    }
    state["next_label"] = int(state.get("next_label", 1)) + 1
    state.setdefault("labels", []).append(label)
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Saved {key} label {label['id']}: {label_name}" + (f" at {place}" if place else "") + ".",
        "label": label,
    }


def status(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    locations = state.get("locations") if isinstance(state.get("locations"), dict) else {}
    missing: List[str] = []
    rows: List[Dict[str, Any]] = []
    for system in SYSTEMS:
        entry = locations.get(system)
        if isinstance(entry, dict) and entry.get("status") in ("recorded", "not_applicable"):
            if entry["status"] == "recorded" and not entry.get("location"):
                missing.append(f"Record the place for the {SYSTEM_LABELS[system].lower()}.")
            else:
                rows.append(dict(entry))
        else:
            missing.append(f"Record where the {SYSTEM_LABELS[system].lower()} is, or mark it not applicable.")
    labels = list(state.get("labels") or []) if isinstance(state.get("labels"), list) else []
    card = safety_cards.get_card("shutoffs")
    ready = not missing
    return {
        "schema": "offgrid.shutoff-map/1",
        "readiness": "ready" if ready else "not_ready",
        "headline": "Shutoff map is ready. Keep a printed copy where everyone can find it." if ready else "Shutoff map is not ready yet.",
        "locations": rows,
        "labels": labels,
        "missing_steps": missing,
        "tips": list(TIPS),
        "safety": card,
        "sources": list(card["sources"]),
        "note": "Local private notes only. OffGrid does not turn off utilities, call utilities, or replace local utility instructions. Practice shutoff steps without actually turning off the gas.",
        "checked_at": common.now_iso(now),
    }


def format_status(report: Dict[str, Any]) -> List[str]:
    lines = [report["headline"], "Shutoff locations:"]
    locations = {row.get("system"): row for row in report.get("locations") or []}
    for system in SYSTEMS:
        row = locations.get(system)
        if not row:
            lines.append(f"  - {SYSTEM_LABELS[system]}: NOT RECORDED")
        elif row.get("status") == "not_applicable":
            lines.append(f"  - {SYSTEM_LABELS[system]}: marked not applicable" + (f" ({row['notes']})" if row.get("notes") else ""))
        else:
            lines.append(f"  - {SYSTEM_LABELS[system]}: {row.get('location', '')}" + (f" ({row['notes']})" if row.get("notes") else ""))
    for step in report.get("missing_steps") or []:
        lines.append(f"  Open step: {step}")
    labels = report.get("labels") or []
    if labels:
        lines.append("Breaker and valve labels:")
        for row in labels:
            lines.append(f"  - [{row['id']}] {row['system']}: {row['name']}" + (f" at {row['location']}" if row.get("location") else ""))
    else:
        lines.append("Breaker and valve labels: none recorded yet.")
    lines.append("Remember:")
    lines.extend("  - " + tip for tip in report.get("tips") or [])
    lines.extend(safety_cards.format_card(report["safety"]))
    lines.append("Note: " + report["note"])
    return lines


def build_card(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    report = status(workspace, now=now)
    lines = [
        "# Emergency utility shutoff card",
        "",
        "Keep this card near an exit. OffGrid did not turn off any utility.",
        "",
        "## If you smell gas or hear hissing",
        "- Get everyone out first. Do not touch electrical switches or use a phone inside.",
        "- Call your gas utility or local emergency number from a safe place.",
        "- Only a qualified professional can turn gas back on after it is shut off.",
        "",
        "## Shutoff locations",
    ]
    locations = {row.get("system"): row for row in report.get("locations") or []}
    for system in SYSTEMS:
        row = locations.get(system)
        if not row:
            lines.append(f"- {SYSTEM_LABELS[system]}: NOT RECORDED")
        elif row.get("status") == "not_applicable":
            lines.append(f"- {SYSTEM_LABELS[system]}: marked not applicable")
        else:
            lines.append(f"- {SYSTEM_LABELS[system]}: {row.get('location', '')}" + (f" ({row['notes']})" if row.get("notes") else ""))
    if report.get("missing_steps"):
        lines.extend(["", "## Open steps"])
        lines.extend("- " + step for step in report["missing_steps"])
    labels = report.get("labels") or []
    if labels:
        lines.extend(["", "## Breaker and valve labels"])
        lines.extend(f"- {row['name']}: {row.get('location', '')} ({row['system']})" for row in labels)
    lines.extend(["", "## Safe reminders"])
    lines.extend("- " + tip for tip in report.get("tips") or [])
    lines.extend(["", "STOP AND GET HELP: " + report["safety"]["stop_line"], "", "Sources (checked by OffGrid; pages are not fetched at runtime):"])
    lines.extend(f"- {source['authority']}: {source['title']} - {source['url']}" for source in report["sources"])
    lines.append("")
    return {"markdown": "\n".join(lines), "report": report}


def write_card(workspace: Any, output: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    text = common.clean_text(output, 500, "output path", required=True)
    path = Path(text).expanduser()
    if path.exists() or path.is_symlink():
        raise ShutoffError(f"refusing to overwrite existing file: {path}")
    card = build_card(workspace, now=now)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(card["markdown"], encoding="utf-8")
    except OSError as exc:
        raise ShutoffError(f"could not write the shutoff card: {exc}") from None
    return {
        "message": f"Emergency shutoff card written to {path}. It was not uploaded or sent anywhere.",
        "output": str(path),
        "readiness": card["report"]["readiness"],
        "safety": card["report"]["safety"],
    }
