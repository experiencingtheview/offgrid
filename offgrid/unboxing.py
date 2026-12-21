"""Unboxing: ten-minute guided discovery with QR pairing and voice intro.

The guide walks through box check, dock power, local Wi-Fi, QR pairing, voice
intro, NPU heat plan, battery-as-UPS watch, a real hub-mode test on this exact
phone model, optional Meshtastic long range, and the Zigbee gate. Steps that
depend on real setup wait for the matching phone-hub record.
"""

from __future__ import annotations

import ipaddress
import urllib.parse
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from . import phone, phone_hub, round15_common as common
from . import safety_cards
from . import voice

FILENAME = "unboxing.json"
DURATION_SECONDS = 600
INTRO_TEXT = (
    "Welcome to OffGrid. This is your ten-minute guided discovery. "
    "Your phone is the hub. It connects over your own local Wi-Fi network and does not need an account or the internet. "
    "The phone's camera and AI recognition chip act as the eyes and brain, and the dock keeps the phone charged while the battery acts as a backup power supply. "
    "The phone AI chip works in short bursts with rest time so it does not get too hot. "
    "Meshtastic can add long-range messages. Zigbee from the phone is not ready yet and stays off until real hardware tests pass on this exact phone model. "
    "We will pair by QR code, test your local voice guide, check the battery and heat plan, and test hub mode on this phone. "
    "You can take more than ten minutes if you need. If a step asks for a password, type it only in the phone settings; OffGrid never stores it. "
    "If anything smells hot, swells, or sparks, stop and unplug it."
)

STEPS: List[Dict[str, Any]] = [
    {"id": "box_check", "title": "Open the box and check the parts", "seconds": 60, "detail": "Find the phone, dock, power cable, and quick card. Check for cracks, bent plugs, or a swollen phone or battery. If a part is damaged, stop and do not plug it in."},
    {"id": "power_on", "title": "Dock the phone and power it on", "seconds": 60, "detail": "Put the phone on the dock, plug the dock in, and start the phone. Keep it on a hard, cool surface with air flow. The phone battery is your backup power supply (UPS) when dock power drops."},
    {"id": "local_wifi", "title": "Make your own local Wi-Fi", "seconds": 60, "detail": "In the phone settings, turn on the hotspot with a strong password. Join the computer to that Wi-Fi. Then run: offgrid phone-hub configure \"PHONE MODEL\" --own-wifi-ssid \"NAME\" --wifi-secured --docked. OffGrid never stores the Wi-Fi password."},
    {"id": "qr_pair", "title": "Pair by QR code", "seconds": 90, "detail": "Start OffGrid Studio and open its Phone panel to create a one-time pairing link, or use your local Studio address. Run: offgrid unboxing qr --pair-url \"LINK\" --output ~/Desktop/offgrid-pair.svg. Scan the QR code with the phone camera and confirm only your local address opens."},
    {"id": "voice_intro", "title": "Hear your voice guide", "seconds": 60, "detail": "Run: offgrid unboxing intro --speak. If no local voice is installed, read the same plain text on screen. The guide speaks short lines and puts stop-now items first."},
    {"id": "npu_heat", "title": "Set the AI chip heat plan", "seconds": 60, "detail": "Run: offgrid phone-hub npu-schedule --work 20 --rest 60 --max-temp 40. The AI chip runs in short bursts and rests to keep heat down. Record a phone temperature with offgrid phone-hub npu-read TEMP_C and pause if it reaches the limit."},
    {"id": "battery_ups", "title": "Check the battery as a UPS", "seconds": 60, "detail": "Run: offgrid phone-hub battery-watch --charge 80 --health 92 --temp 32. Set a charge limit in the phone or dock settings (80% is a common low-wear choice). The watch gives advice only; OffGrid does not stop the charger."},
    {"id": "hub_model_test", "title": "Test hub mode on this exact phone model", "seconds": 90, "detail": "Test local Wi-Fi, camera and AI chip, docked power, battery UPS, Meshtastic, and a heat soak. Then record the real result: offgrid phone-hub record-test \"PHONE MODEL\" --tests local_wifi,camera_npu,docked_power,battery_ups,meshtastic,heat_soak --passed --notes \"what you saw\". If any test fails, mark it failed. Hub mode stays blocked until all required checks pass."},
    {"id": "meshtastic_long_range", "title": "Optional: Meshtastic long range", "seconds": 30, "detail": "Setting up Meshtastic is separate and optional. Use the existing Meshtastic setup and send only a test message on your private channel. Do not promise coverage from other people's nodes."},
    {"id": "zigbee_gated_next", "title": "Zigbee stays gated for now", "seconds": 30, "detail": "Zigbee from the phone is not enabled in this build. Do not buy or plan Zigbee control from the phone until real hardware tests pass on this exact phone model. Finish the guide and keep the phone hub on the steps that passed."},
]
STEP_BY_ID = {step["id"]: step for step in STEPS}
STEP_TOTAL = sum(int(step["seconds"]) for step in STEPS)
assert STEP_TOTAL == DURATION_SECONDS


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"session": None, "next_session": 1})


def _session(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    session = state.get("session")
    if not session:
        raise ValueError("no unboxing guide is in progress. Run: offgrid unboxing start")
    return session


def plan() -> Dict[str, Any]:
    return {
        "schema": "offgrid.unboxing-plan/1",
        "duration_seconds": DURATION_SECONDS,
        "duration_minutes": 10,
        "steps": [dict(step) for step in STEPS],
        "total_step_seconds": STEP_TOTAL,
        "zigbee_gated": True,
        "note": "Ten minutes is a guide, not a timer limit. Take more time if a real test needs it. Safety stops come before finishing quickly.",
    }


def start(workspace: Any, *, owner_name: str = "", now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    existing = state.get("session")
    if existing and not existing.get("completed"):
        raise ValueError("an unboxing guide is already in progress. Finish it or run status to see the next step.")
    session_id = f"unbox-{int(state.get('next_session', 1))}"
    state["next_session"] = int(state.get("next_session", 1)) + 1
    session = {
        "id": session_id,
        "owner_name": common.clean_text(owner_name, 60, "owner name"),
        "started_at": common.now_iso(now),
        "completed_at": None,
        "completed": False,
        "duration_seconds": DURATION_SECONDS,
        "steps": [dict(step, done=False, done_at=None, note="") for step in STEPS],
        "qr_generated": False,
        "intro_seen": False,
    }
    state["session"] = session
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Unboxing guide started: {session_id}. The plan takes about 10 minutes. Step 1: {STEPS[0]['title']}.",
        "session": session,
        "plan": plan(),
        "safety": safety_cards.get_card("electrical"),
    }


def _elapsed_seconds(session: Mapping[str, Any], now: Optional[datetime]) -> float:
    started = common.parse_datetime(session["started_at"], "started at")
    current = now or datetime.now(started.tzinfo)
    if current.tzinfo is None:
        current = current.replace(tzinfo=started.tzinfo)
    return max(0.0, (current.astimezone(started.tzinfo) - started).total_seconds())


def status(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    session = _session(workspace)
    elapsed = _elapsed_seconds(session, now)
    remaining = max(0, DURATION_SECONDS - int(elapsed))
    over = max(0, int(elapsed) - DURATION_SECONDS)
    done = sum(1 for step in session["steps"] if step["done"])
    current = next((step for step in session["steps"] if not step["done"]), None)
    return {
        "session_id": session["id"],
        "completed": bool(session["completed"]),
        "elapsed_seconds": int(elapsed),
        "remaining_seconds": remaining,
        "over_seconds": over,
        "done_steps": done,
        "total_steps": len(session["steps"]),
        "current_step": current,
        "steps": session["steps"],
        "note": "Ten minutes is a guide, not a hard limit. Take more time if a safe real test needs it.",
    }


def _require_hub(workspace: Any) -> Dict[str, Any]:
    report = phone_hub.status(workspace)
    if not report.get("configured"):
        raise ValueError("configure the phone hub first: offgrid phone-hub configure \"PHONE MODEL\" --own-wifi-ssid \"NAME\" --wifi-secured --docked")
    return report


def complete_step(workspace: Any, step_id: str, *, note: str = "", now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    session = state.get("session")
    if not session:
        raise ValueError("no unboxing guide is in progress. Run: offgrid unboxing start")
    if session.get("completed"):
        raise ValueError("this unboxing guide is already complete. Run start for a new guide.")
    key = str(step_id or "").strip().lower()
    if key not in STEP_BY_ID:
        raise ValueError(f"unknown step {step_id!r}; choose one of: {', '.join(STEP_BY_ID)}")
    index = next(i for i, step in enumerate(session["steps"]) if step["id"] == key)
    step = session["steps"][index]
    if step["done"]:
        raise ValueError(f"step {key} is already done")
    earlier = [row["id"] for row in session["steps"][:index] if not row["done"]]
    if earlier:
        raise ValueError(f"finish the earlier steps first: {', '.join(earlier)}")

    warnings: List[str] = []
    if key == "local_wifi":
        report = _require_hub(workspace)
        hub = report["hub"]
        if not hub.get("own_wifi_ssid") or not hub.get("wifi_secured"):
            raise ValueError("record your secured local Wi-Fi name with phone-hub configure before completing this step")
        if not hub.get("docked"):
            warnings.append("The phone hub is not marked docked yet. Dock the phone before you rely on the battery as a UPS.")
    elif key == "qr_pair":
        if not session.get("qr_generated"):
            raise ValueError("generate the pairing QR first: offgrid unboxing qr --pair-url \"LINK\" --output FILE")
    elif key == "voice_intro":
        if not session.get("intro_seen"):
            raise ValueError("read or hear the voice intro first: offgrid unboxing intro --speak")
    elif key == "npu_heat":
        report = _require_hub(workspace)
        if not (report.get("npu") or {}).get("work_seconds"):
            raise ValueError("set the NPU heat plan first: offgrid phone-hub npu-schedule --work 20 --rest 60")
    elif key == "battery_ups":
        report = _require_hub(workspace)
        if not report.get("battery"):
            raise ValueError("record one battery reading first: offgrid phone-hub battery-watch --charge 80 --health 92 --temp 32")
    elif key == "hub_model_test":
        report = _require_hub(workspace)
        ready = report["hub_mode"]
        if not (ready.get("latest") or {}).get("id"):
            raise ValueError("record the real hub test on this phone model first: offgrid phone-hub record-test \"MODEL\" --tests local_wifi,camera_npu,docked_power,battery_ups,meshtastic,heat_soak --passed --notes \"...\"")
        if not ready["ready"]:
            warnings.append("Hub mode is still blocked: " + str(ready.get("reason") or "test did not pass."))
    elif key == "zigbee_gated_next":
        warnings.append(phone_hub.ZIGBEE_REASON)

    step["done"] = True
    step["done_at"] = common.now_iso(now)
    step["note"] = common.clean_text(note, 300, "note")
    if all(row["done"] for row in session["steps"]):
        session["completed"] = True
        session["completed_at"] = common.now_iso(now)
    state["session"] = session
    common.save_state(workspace, FILENAME, state)
    done = sum(1 for row in session["steps"] if row["done"])
    current = next((row for row in session["steps"] if not row["done"]), None)
    hub_status = phone_hub.status(workspace)
    return {
        "message": (
            f"Step {key} done ({done}/{len(session['steps'])})."
            if current
            else f"Unboxing complete. Hub mode on {hub_status['hub_mode']['model'] or 'this phone'}: {'READY' if hub_status['hub_mode']['ready'] else 'BLOCKED'}. Zigbee stays gated."
        ),
        "step": step,
        "next_step": current,
        "completed": bool(session["completed"]),
        "warnings": warnings,
        "hub_mode": hub_status["hub_mode"],
        "zigbee": hub_status["zigbee"],
    }


def _local_url_ok(url: str) -> bool:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    if host == "localhost" or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return bool(ip.is_private or ip.is_loopback or ip.is_link_local)


def qr(workspace: Any, *, pair_url: str = "", base_url: str = "", output: Any = "", now: Optional[datetime] = None) -> Dict[str, Any]:
    url = str(pair_url or base_url or "").strip()
    if not url:
        address = phone.detect_lan_address()
        if not address:
            raise ValueError("no local network address found. Pass --pair-url with the one-time link from OffGrid Studio, or --base-url with your local Studio address.")
        url = f"http://{address}:8099/"
    if not _local_url_ok(url):
        raise ValueError("the QR link must point to a local address on your own network (private IP, localhost, or .local). Public links are refused.")
    svg = phone.qr_svg(url)
    state = _state(workspace)
    session = state.get("session")
    if session and not session.get("completed"):
        session["qr_generated"] = True
        session["qr_host"] = urllib.parse.urlsplit(url).hostname or ""
        state["session"] = session
        common.save_state(workspace, FILENAME, state)
    saved = ""
    if output not in (None, ""):
        path = Path(output).expanduser()
        if path.exists():
            raise ValueError(f"refusing to overwrite existing QR file: {path}")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(svg, encoding="utf-8")
        except OSError as exc:
            raise ValueError(f"could not write QR file: {exc}") from None
        saved = str(path)
    return {
        "message": "QR pairing code ready. Scan it with the phone camera only after you check the local address.",
        "url": url,
        "svg": svg,
        "qr_file": saved,
        "note": "This QR opens a local address only. For a one-time pairing code, paste the link from OffGrid Studio's Phone panel with --pair-url. OffGrid does not start a server here and does not store the one-time code.",
        "local_only": True,
    }


def voice_intro(workspace: Any, *, speak: bool = False, speaker: Optional[Callable[[str], Any]] = None, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    session = state.get("session")
    if session and not session.get("completed"):
        session["intro_seen"] = True
        state["session"] = session
        common.save_state(workspace, FILENAME, state)
    spoken = False
    message = ""
    if speak:
        runner = speaker or voice.speak
        try:
            result = runner(INTRO_TEXT)
            if isinstance(result, tuple) and len(result) == 2:
                spoken, message = bool(result[0]), str(result[1] or "")
            else:
                spoken, message = bool(result), ""
        except Exception as exc:
            spoken, message = False, f"local speech could not run: {exc}"
        if not spoken:
            message = message or "No local voice engine was found. The intro text is ready to read on screen."
    return {
        "message": "Voice intro played." if spoken else ("Voice intro ready as plain text." if not speak else "Voice intro ready as plain text. " + message),
        "script": INTRO_TEXT,
        "spoken": spoken,
        "speak_message": message,
        "safety": safety_cards.get_card("electrical"),
    }


def format_status(report: Mapping[str, Any]) -> List[str]:
    lines = [
        f"Unboxing guided discovery ({report['session_id']})",
        f"Elapsed: {report['elapsed_seconds']} s; time left on the 10-minute guide: {report['remaining_seconds']} s"
        + (f" (over guide by {report['over_seconds']} s; that is fine if you are doing a real test safely)" if report.get("over_seconds") else ""),
        f"Steps done: {report['done_steps']}/{report['total_steps']}",
        "Steps:",
    ]
    for index, step in enumerate(report["steps"], 1):
        mark = "DONE" if step["done"] else ("NOW" if report.get("current_step") and step["id"] == report["current_step"]["id"] else "TODO")
        lines.append(f"  {index}. [{mark}] {step['title']} (~{step['seconds']} s)")
        if mark == "NOW":
            lines.append("     " + step["detail"])
            if step.get("note"):
                lines.append("     Note: " + step["note"])
    if report["completed"]:
        lines.append("Guide complete. Zigbee from the phone stays gated until tested on this exact phone model.")
    lines.append("Note: " + report["note"])
    return lines


def format_step_result(result: Mapping[str, Any]) -> List[str]:
    lines = [result["message"]]
    for warning in result.get("warnings") or []:
        lines.append("Warning: " + warning)
    nxt = result.get("next_step")
    if nxt:
        lines.append(f"Next step: {nxt['title']} - {nxt['detail']}")
    return lines
