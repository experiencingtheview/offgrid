"""OffGrid Census: anonymous, opt-in, local-only coarse counts.

This is not an online census and OffGrid never sends anything anywhere.
Consent is explicit and revocable. A response has only fixed coarse choices,
no names, no contact details, no exact location, no device ids, and no free
text. Revoking consent withdraws the local response from reports without
deleting it. Export is a manual local file that you may share yourself.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from . import round10_common as common

FILENAME = "offgrid_census.json"
FIELDS: Dict[str, tuple] = {
    "household": ("1", "2", "3-4", "5+", "prefer_not_to_say"),
    "setting": ("home", "vehicle", "boat", "other", "prefer_not_to_say"),
    "power": ("grid", "solar", "generator", "none", "mixed", "prefer_not_to_say"),
    "water": ("mains", "well", "rain", "stored", "none", "prefer_not_to_say"),
    "connection": ("offline", "local_only", "sometimes", "often", "prefer_not_to_say"),
}


class CensusError(common.Round10Error):
    pass


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"consent": {"granted": False, "granted_at": None, "revoked_at": None}, "response": None, "next_response": 1})


def enable(workspace: Any, *, consent: bool = False, now: Optional[datetime] = None) -> Dict[str, Any]:
    if not consent:
        raise CensusError("explicit consent is required. Run with --consent to opt in")
    state = _state(workspace)
    if not state["consent"].get("granted"):
        state["consent"] = {"granted": True, "granted_at": common.now_iso(now), "revoked_at": None}
    # A withdrawn response stays withdrawn until the user submits new choices.
    common.save_state(workspace, FILENAME, state)
    return {
        "message": "Census consent granted. Only fixed coarse choices are stored. No name, contact details, exact location, or free text. Nothing is sent anywhere.",
        "consent": state["consent"],
        "response": state.get("response"),
        "note": "Local only. OffGrid has no census server and sends no telemetry.",
    }


def revoke(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    state["consent"] = {"granted": False, "granted_at": state["consent"].get("granted_at"), "revoked_at": common.now_iso(now)}
    if state.get("response"):
        state["response"]["withdrawn"] = True
        state["response"]["withdrawn_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {
        "message": "Census consent revoked. Any local response is marked withdrawn and is left out of reports. It is not deleted.",
        "consent": state["consent"],
        "status": status(workspace),
    }


def submit(workspace: Any, *, household: Any, setting: Any, power: Any, water: Any, connection: Any, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    if not state["consent"].get("granted"):
        raise CensusError("census consent is not granted. Run: offgrid offgrid-census enable --consent")
    had_withdrawn = bool(state.get("response") and state["response"].get("withdrawn"))
    if state.get("response") and not had_withdrawn:
        raise CensusError("a local census response already exists. To change your choice, revoke consent, then enable again and submit new choices; nothing is deleted automatically.")
    values = {"household": household, "setting": setting, "power": power, "water": water, "connection": connection}
    clean: Dict[str, str] = {}
    for field, choices in FIELDS.items():
        value = str(values.get(field) or "").strip().lower()
        if value not in choices:
            raise CensusError(f"{field} must be one of: {', '.join(choices)}")
        clean[field] = value
    response_id = f"response-{int(state.get('next_response', 1))}"
    state["next_response"] = int(state.get("next_response", 1)) + 1
    response = {
        "id": response_id,
        "anonymous": True,
        "withdrawn": False,
        **clean,
        "recorded_on": (now or datetime.now()).date().isoformat() if isinstance(now, datetime) else common.today().isoformat(),
    }
    state["response"] = response
    common.save_state(workspace, FILENAME, state)
    return {
        "message": ("Anonymous local census response saved, replacing the withdrawn response. " if had_withdrawn else "Anonymous local census response saved. ") + "No personal details were collected, and nothing was sent anywhere.",
        "response": response,
        "note": "Fixed coarse choices only. No names, contact details, exact location, device ids, or free text.",
    }


def report(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    response = state.get("response")
    active = bool(response and not response.get("withdrawn") and state["consent"].get("granted"))
    counts: Dict[str, Dict[str, int]] = {field: {choice: 0 for choice in choices} for field, choices in FIELDS.items()}
    if active and response:
        for field in FIELDS:
            counts[field][response[field]] = counts[field].get(response[field], 0) + 1
    return {
        "schema": "offgrid.census-report/1",
        "responses": 1 if active else 0,
        "withdrawn_responses": 1 if response and response.get("withdrawn") else 0,
        "counts": counts if active else {},
        "note": "Local anonymous aggregate only. OffGrid has no census server and sends nothing. Share this file only if you choose.",
    }


def export_report(workspace: Any, output: Any) -> Dict[str, Any]:
    path = Path(str(output or "")).expanduser()
    if not str(output or "").strip():
        raise CensusError("give a new local file path: offgrid offgrid-census export ~/Desktop/census-summary.md")
    if path.exists():
        raise CensusError(f"refusing to overwrite existing file: {path}")
    data = report(workspace)
    lines = [
        "# OffGrid Census Summary (anonymous, opt-in, local)",
        "",
        "OffGrid did not upload this report. It is a local aggregate with no names, contact details, exact location, or device ids.",
        "",
        f"Responses included: {data['responses']}",
        f"Withdrawn responses excluded: {data['withdrawn_responses']}",
        "",
    ]
    if not data["responses"]:
        lines.append("_No active census response._")
    else:
        for field, values in data["counts"].items():
            lines.append(f"## {field}")
            for choice, count in values.items():
                if count:
                    lines.append(f"- {choice}: {count}")
            lines.append("")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    except OSError as exc:
        raise CensusError(f"could not write export: {exc}") from None
    return {"message": f"Local census summary saved: {path}. OffGrid uploaded nothing.", "file": str(path), "report": data, "note": data["note"]}


def status(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    response = state.get("response")
    return {
        "configured": bool(state["consent"].get("granted") or response),
        "consent": state["consent"],
        "has_response": bool(response),
        "response": response,
        "withdrawn": bool(response and response.get("withdrawn")),
        "online": False,
        "note": "Anonymous, opt-in, local only. No telemetry, no account, no upload.",
    }


def format_status(report: Mapping[str, Any]) -> List[str]:
    consent = report["consent"]
    lines = [
        "OffGrid Census (anonymous, opt-in, local only)",
        "Consent: " + ("GRANTED" if consent.get("granted") else ("REVOKED" if consent.get("revoked_at") else "not given")),
        f"Local response: {'withdrawn (excluded from reports)' if report.get('withdrawn') else ('saved' if report.get('has_response') else 'none')}",
        "Online upload: never. No name, contact details, exact location, device id, or free text is collected.",
    ]
    if report.get("has_response") and not report.get("withdrawn"):
        row = report["response"]
        lines.append("Choices: " + ", ".join(f"{field}={row[field]}" for field in FIELDS))
    lines.append(report["note"])
    return lines
