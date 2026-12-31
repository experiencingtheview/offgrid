"""Apprentice in Your Pocket: camera and voice repair coach with honesty gates.

This is a guided repair helper, not a certified diagnosis and not a learning
course. It uses the existing machine-first-aid triage and safety cards. A real
camera or NPU session needs hub mode tested on this exact phone model; an
explicit simulation flag lets you try the workflow and is marked as simulated.

Labels must come from you or the phone hub. OffGrid does not identify objects,
faces, plates, or people. Confidence is shown as a capped value, never as
certainty, and a finding needs repeated agreeing checks before a report.
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from . import machine_first_aid, phone_hub, round15_common as common
from . import safety_cards

FILENAME = "pocket_apprentice.json"
CONFIDENCE_CAP_REAL = 0.85
CONFIDENCE_CAP_SIM = 0.55
CONFIDENCE_CAP_EMPTY = 0.5
CONFIRM_THRESHOLD = 0.75
MAX_IMAGE_BYTES = 5 * 1024 * 1024
IMAGE_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpeg"),
)

FINDING_LABELS: Dict[str, str] = {
    "loose_part": "Loose part or fastener",
    "worn_belt": "Worn belt",
    "damaged_cord": "Damaged cord or plug",
    "guard_missing": "Missing guard",
    "cracked_frame": "Cracked frame or mount",
    "fuel_leak": "Fuel or fluid leak",
    "brake_fault": "Brake fault",
    "overheating": "Overheating or hot surface",
    "water_damage": "Water damage",
    "other_unknown": "Something else I cannot name",
}
REFUSED_LABELS = {"face", "faces", "person", "people", "plate", "plates", "license plate", "number plate", "audio", "voice", "fingerprint", "biometric"}
REPAIR_STEPS: Dict[str, List[str]] = {
    "loose_part": ["Stop the machine and turn off power or fuel.", "Wait for all moving parts to stop.", "Ask a qualified person to tighten or replace the loose part."],
    "worn_belt": ["Stop the machine and turn off power.", "Do not touch a hot or moving belt.", "Ask a qualified person to replace the belt and check alignment."],
    "damaged_cord": ["Do not plug in or patch a damaged cord.", "Keep it away from water.", "Ask a qualified electrician to replace the cord or plug."],
    "guard_missing": ["Do not run the machine.", "Have the correct guard fitted by a qualified person.", "Never bypass a guard or safety switch."],
    "cracked_frame": ["Stop using the machine and keep people away.", "Do not weld or load it yourself unless you are qualified.", "Ask a qualified welder or technician to check it."],
    "fuel_leak": ["Stop the machine. Keep flames and sparks away.", "Do not patch a fuel leak.", "Move to fresh air and call a qualified technician. Call emergency services if there is a fire or danger."],
    "brake_fault": ["Do not drive or use the machine.", "Keep it parked in a safe place.", "Call a qualified brake technician."],
    "overheating": ["Stop the machine and let it cool away from people.", "Do not open a hot cap or pressurized part.", "Ask a qualified technician to find the cause."],
    "water_damage": ["Do not power it on.", "Disconnect power only if it is safe to reach.", "Ask a qualified electrician or technician to check it."],
    "other_unknown": ["Stop using the machine.", "Turn off power or fuel if safe.", "Ask a qualified person to check it before use."],
}


ApprenticeError = common.Round15Error


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"session": None, "next_session": 1})


def _session(state: Mapping[str, Any]) -> Dict[str, Any]:
    session = state.get("session")
    if not session:
        raise ApprenticeError("no repair session is open. Run: offgrid pocket-apprentice start SYMPTOM --machine \"NAME\"")
    if session.get("closed"):
        raise ApprenticeError("the last repair session is closed. Start a new one.")
    return session


def _label_key(value: Any) -> str:
    text = common.clean_text(value, 80, "label", required=True).lower().replace(" ", "_").replace("-", "_")
    if text in FINDING_LABELS:
        return text
    for key, title in FINDING_LABELS.items():
        if text == title.lower().replace(" ", "_"):
            return key
    if text in REFUSED_LABELS or any(word in text for word in ("face", "plate", "audio", "fingerprint", "biometric")):
        raise ApprenticeError("face, person, plate, audio, and biometric labels are refused. This tool only coaches machine repair.")
    raise ApprenticeError(f"unknown finding label {value!r}; choose one of: {', '.join(FINDING_LABELS)}")


def _parse_labels(labels: Any, *, required: bool = True) -> List[str]:
    if isinstance(labels, str):
        raw = [part.strip() for part in labels.split(",") if part.strip()]
    else:
        raw = [str(part).strip() for part in (labels or []) if str(part).strip()]
    if required and not raw:
        raise ApprenticeError("give at least one finding label. OffGrid does not identify objects by itself.")
    out: List[str] = []
    for part in raw:
        key = _label_key(part)
        if key not in out:
            out.append(key)
    return out


def start(
    workspace: Any,
    symptom: str,
    *,
    machine: str = "",
    description: str = "",
    simulation: bool = False,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    gate = phone_hub.require_camera(workspace, simulation=simulation)
    tri = machine_first_aid.triage(symptom)
    state = _state(workspace)
    previous = state.get("session")
    if previous and not previous.get("closed"):
        raise ApprenticeError("a repair session is already open. Run confirm or close it first.")
    session_id = f"apprentice-{int(state.get('next_session', 1))}"
    state["next_session"] = int(state.get("next_session", 1)) + 1
    session = {
        "id": session_id,
        "symptom": tri["symptom"],
        "machine": common.clean_text(machine, 80, "machine"),
        "description": common.clean_text(description, 500, "description"),
        "simulation": bool(simulation),
        "simulated": bool(gate.get("simulated")),
        "gate_note": gate["reason"],
        "started_at": common.now_iso(now),
        "closed": False,
        "closed_at": None,
        "safety_acknowledged": False,
        "safety_acknowledged_at": None,
        "safety_note": "",
        "triage": {
            "symptom": tri["symptom"],
            "decision": tri["decision"],
            "reason": tri["reason"],
            "first_action": tri["first_action"],
            "next_step": tri["next_step"],
            "stop_line": tri["stop_line"],
        },
        "safety": tri["safety"],
        "photo": None,
        "findings": {},
        "checks": [],
        "confirmation": None,
    }
    state["session"] = session
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Repair session {session_id} started for {tri['symptom']}. Read the safety gates first.",
        "decision": tri["decision"],
        "reason": tri["reason"],
        "first_action": tri["first_action"],
        "stop_line": tri["stop_line"],
        "safety_gates": [
            "Do not use a machine marked DO_NOT_USE.",
            "Acknowledge the safety card before any guided check.",
            "Labels come from you or the phone hub. OffGrid does not identify parts.",
            "Confidence stays below certainty and is capped at 85% (55% in simulation).",
            "A finding is confirmed only after repeated agreeing checks.",
            "Never bypass guards, fuses, brakes, or safety switches.",
        ],
        "session": session,
        "gate": gate,
        "safety": tri["safety"],
    }


def acknowledge_safety(workspace: Any, *, note: str = "", now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    session = _session(state)
    session["safety_acknowledged"] = True
    session["safety_acknowledged_at"] = common.now_iso(now)
    session["safety_note"] = common.clean_text(note, 300, "note")
    common.save_state(workspace, FILENAME, state)
    return {
        "message": "Safety gate acknowledged. You can record photo labels and guided checks now. A stop decision still means do not use the machine.",
        "session_id": session["id"],
        "safety_acknowledged": True,
        "stop_line": session["triage"]["stop_line"],
    }


def _gate_session_check(session: Mapping[str, Any]) -> None:
    if not session.get("safety_acknowledged"):
        raise ApprenticeError("acknowledge the safety card first: offgrid pocket-apprentice acknowledge")


def analyze_image(
    workspace: Any,
    image_path: Any,
    *,
    labels: Any = "",
    simulation: bool = False,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    state = _state(workspace)
    session = _session(state)
    _gate_session_check(session)
    gate = phone_hub.require_camera(workspace, simulation=bool(simulation or session.get("simulation")))
    label_keys = _parse_labels(labels, required=False)
    path = Path(str(image_path or "")).expanduser()
    try:
        size = path.stat().st_size
    except OSError:
        raise ApprenticeError(f"image file not found or not readable: {path}") from None
    if size <= 0:
        raise ApprenticeError("image file is empty")
    if size > MAX_IMAGE_BYTES:
        raise ApprenticeError("image file is larger than 5 MB; use a smaller local photo")
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise ApprenticeError(f"could not read image file: {exc}") from None
    kind = None
    for magic, name in IMAGE_MAGIC:
        if data.startswith(magic):
            kind = name
            break
    if not kind:
        raise ApprenticeError("only local PNG or JPEG photos are accepted")
    photo = {
        "filename": path.name[:120],
        "format": kind,
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "labels": label_keys,
        "label_titles": [FINDING_LABELS[key] for key in label_keys],
        "simulated": bool(gate.get("simulated")),
        "recorded_at": common.now_iso(now),
        "note": "Only the file hash, format, size, and your supplied labels are saved. OffGrid does not store or upload the photo and does not recognize objects.",
    }
    session["photo"] = photo
    session["findings"] = {}
    session["checks"] = []
    session["confirmation"] = None
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Photo metadata saved for {session['id']}. Labels come from you or the phone hub; no image recognition was run by OffGrid.",
        **photo,
        "gate": gate,
        "confidence_ceiling": CONFIDENCE_CAP_EMPTY if not label_keys else (CONFIDENCE_CAP_SIM if gate.get("simulated") else CONFIDENCE_CAP_REAL),
    }


def record_check(
    workspace: Any,
    prediction: Any,
    observed: Any,
    *,
    note: str = "",
    photo_hash: str = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    state = _state(workspace)
    session = _session(state)
    _gate_session_check(session)
    pred = _label_key(prediction)
    observed_text = str(observed).strip().lower()
    if observed_text in ("yes", "true", "1"):
        agreed = True
    elif observed_text in ("no", "false", "0"):
        agreed = False
    else:
        raise ApprenticeError("observed must be yes or no")
    photo = session.get("photo")
    if not photo:
        raise ApprenticeError("add a local photo and labels first: offgrid pocket-apprentice photo FILE --labels loose_part")
    if pred not in (photo.get("labels") or []):
        raise ApprenticeError(f"{pred} is not in the photo label set. Labels come from you or the phone hub; add it only if it is a real supplied label.")
    finding = session.setdefault("findings", {}).get(pred) or {
        "finding": pred,
        "label": FINDING_LABELS[pred],
        "stability": 0,
        "confidence": 0.0,
        "confirmed": False,
        "checks": 0,
        "last_checked_at": None,
    }
    ceiling = CONFIDENCE_CAP_SIM if photo.get("simulated") else CONFIDENCE_CAP_REAL
    if not agreed:
        finding["stability"] = 0
        finding["confidence"] = 0.0
        finding["confirmed"] = False
        result = "disagreed"
        reason = "The guided test disagreed. The finding is not confirmed. Recheck safely or ask a qualified person."
    else:
        finding["stability"] = int(finding.get("stability", 0)) + 1
        ladder = {1: 0.4, 2: 0.5} if photo.get("simulated") else {1: 0.5, 2: 0.75}
        base = ceiling if finding["stability"] >= 3 else ladder.get(finding["stability"], ceiling)
        if pred == "other_unknown":
            base = min(base, 0.3)
        finding["confidence"] = round(min(ceiling, base), 2)
        finding["confirmed"] = bool(finding["confidence"] >= CONFIRM_THRESHOLD and finding["stability"] >= 2 and pred != "other_unknown")
        result = "confirmed" if finding["confirmed"] else "agreed"
        if pred == "other_unknown":
            reason = "An unknown finding cannot be confirmed by this tool. Ask a qualified person to check it."
        elif finding["confirmed"]:
            reason = f"{FINDING_LABELS[pred]} is confirmed by {finding['stability']} agreeing guided checks at {int(finding['confidence'] * 100)}% confidence."
        else:
            reason = f"One check agreed. Record more guided checks before this finding is confirmed."
    finding["checks"] = int(finding.get("checks", 0)) + 1
    finding["last_checked_at"] = common.now_iso(now)
    session["findings"][pred] = finding
    check_row = {
        "id": f"check-{len(session['checks']) + 1}",
        "finding": pred,
        "label": FINDING_LABELS[pred],
        "prediction": FINDING_LABELS[pred],
        "observed": "yes" if agreed else "no",
        "agreed": agreed,
        "confidence": finding["confidence"],
        "stability": finding["stability"],
        "confirmed": finding["confirmed"],
        "note": common.clean_text(note, 300, "note"),
        "photo_hash": common.clean_text(photo_hash, 64, "photo hash") or str(photo.get("sha256") or ""),
        "simulated": bool(photo.get("simulated")),
        "at": common.now_iso(now),
    }
    session["checks"].append(check_row)
    common.save_state(workspace, FILENAME, state)
    return {
        "message": reason,
        "result": result,
        "finding": finding,
        "check": check_row,
        "confidence_ceiling": ceiling,
        "confidence_note": "Confidence is capped below certainty (85% real, 55% simulation) and is never a guaranteed diagnosis.",
    }


def confirm(workspace: Any, finding: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    session = _session(state)
    _gate_session_check(session)
    key = _label_key(finding)
    row = (session.get("findings") or {}).get(key)
    if not row or not row.get("confirmed"):
        checks = int((row or {}).get("checks", 0))
        stability = int((row or {}).get("stability", 0))
        raise ApprenticeError(
            f"{FINDING_LABELS[key]} is not confirmed yet ({checks} check(s), {stability} agreeing in a row). "
            f"Run guided checks with observed=yes until confidence reaches {int(CONFIRM_THRESHOLD * 100)}% and stability is at least 2."
        )
    confirmation = {
        "finding": key,
        "label": FINDING_LABELS[key],
        "confidence": row["confidence"],
        "confidence_percent": int(round(row["confidence"] * 100)),
        "stability": row["stability"],
        "confirmed": True,
        "confirmed_at": common.now_iso(now),
        "decision": session["triage"]["decision"],
        "simulation": bool(session.get("simulation")),
        "simulated": bool(session.get("simulated")),
        "safe_steps": list(REPAIR_STEPS[key]),
        "ask_qualified_person": True,
        "stop_line": session["triage"]["stop_line"],
        "note": "This is a guided finding, not a certified diagnosis. Stop using the machine if it is unsafe.",
    }
    if session["triage"]["decision"] == "DO_NOT_USE":
        confirmation["decision_plain"] = "DO NOT USE this machine until a qualified person checks it."
    else:
        confirmation["decision_plain"] = "Do not use it until the safe steps are done, or ask a qualified person."
    confirmation["next_triage_command"] = (
        f"offgrid machine-first-aid triage {session['symptom']}"
    )
    confirmation["next_step"] = (
        "Follow the safe steps and ask a qualified person to check the machine. "
        "If you make a temporary repair, add a dated risk label with: offgrid machine-first-aid label"
    )
    session["confirmation"] = confirmation
    session["closed"] = True
    session["closed_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Confirmed: {confirmation['label']} at {confirmation['confidence_percent']}% confidence ({confirmation['stability']} agreeing checks). {confirmation['decision_plain']}",
        "confirmation": confirmation,
        "safety": session["safety"],
        "safety_acknowledged": True,
        "photo": session.get("photo"),
        "triage": session["triage"],
    }


def close_session(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    session = _session(state)
    session["closed"] = True
    session["closed_at"] = common.now_iso(now)
    session["confirmation"] = session.get("confirmation") or {"confirmed": False, "note": "Session closed without a confirmed finding."}
    common.save_state(workspace, FILENAME, state)
    return {"message": f"Repair session {session['id']} closed with no confirmed repair finding. Ask a qualified person if you are unsure.", "session": session}


def status(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    session = state.get("session")
    if not session:
        return {"configured": False, "message": "No repair session yet. Run: offgrid pocket-apprentice start fuel_smell --machine \"Generator\"", "session": None}
    return {
        "configured": True,
        "session": session,
        "summary": {
            "id": session["id"],
            "symptom": session["symptom"],
            "machine": session.get("machine"),
            "decision": session["triage"]["decision"],
            "safety_acknowledged": session.get("safety_acknowledged"),
            "photo": bool(session.get("photo")),
            "checks": len(session.get("checks") or []),
            "confirmed": [key for key, row in (session.get("findings") or {}).items() if row.get("confirmed")],
            "closed": bool(session.get("closed")),
        },
        "note": "All state is local and private. No photo bytes, videos, or audio are stored.",
    }


def format_session(session: Optional[Mapping[str, Any]]) -> List[str]:
    if not session:
        return ["No repair session yet. Run: offgrid pocket-apprentice start SYMPTOM --machine \"NAME\""]
    if "summary" in session and "triage" not in session:
        return ["Pocket Apprentice status", str(session.get("message", ""))]
    lines = [
        f"Apprentice in Your Pocket: {session['id']}",
        f"Machine: {session.get('machine') or 'not named'}  |  Symptom: {session['symptom']}  |  Decision: {session['triage']['decision']}",
        f"Why: {session['triage']['reason']}",
        f"First action: {session['triage']['first_action']}",
        f"Safety acknowledged: {'yes' if session.get('safety_acknowledged') else 'NO'}",
        ("SIMULATION: no phone camera or NPU was used." if session.get("simulated") else session.get("gate_note") or ""),
    ]
    photo = session.get("photo")
    if photo:
        lines.append(f"Photo metadata: {photo['format']} {photo['bytes']} bytes, sha256 {photo['sha256'][:16]}..., labels: {', '.join(photo.get('labels') or []) or 'none'}")
    else:
        lines.append("Photo metadata: none yet.")
    checks = session.get("checks") or []
    lines.append(f"Guided checks: {len(checks)}")
    for row in checks:
        lines.append(f"  - {row['label']}: observed={row['observed']} confidence={int(row['confidence'] * 100)}% stability={row['stability']} confirmed={'yes' if row['confirmed'] else 'no'}")
    confirmation = session.get("confirmation")
    if confirmation and confirmation.get("confirmed"):
        lines.append(f"CONFIRMED: {confirmation['label']} at {confirmation['confidence_percent']}% confidence. {confirmation['decision_plain']}")
        for step in confirmation.get("safe_steps") or []:
            lines.append("  Safe step: " + step)
        lines.append("Next: " + str(confirmation.get("next_step") or ""))
    elif session.get("closed"):
        lines.append("Session closed without a confirmed finding. Ask a qualified person if unsure.")
    else:
        lines.append("Confidence stays below certainty: 85% cap real, 55% cap simulation. Never bypass guards, fuses, brakes, or safety switches.")
    lines.append(session["triage"]["stop_line"])
    lines.extend(safety_cards.format_card(session["safety"]))
    return lines
