"""Phone-hub architecture gates: local Wi-Fi, NPU duty cycle, battery watch.

The phone is the local hub: its camera and AI recognition chip act as the
vision and brain node, it sits on a dock, its battery acts as a UPS, it joins
an OffGrid-owned local Wi-Fi network, and Meshtastic can add long range.
This module only records settings and test results and gives plain advice.
OffGrid does not configure the phone hotspot, run the phone NPU, control the
charger, store Wi-Fi passwords, or enable Zigbee-from-phone.

Hub mode is ready only when a passing test record for that exact phone model
lists every required check. Zigbee-from-phone stays gated in this build.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Mapping, Optional

from . import round15_common as common
from . import safety_cards

FILENAME = "phone_hub.json"
REQUIRED_HUB_TESTS = (
    "local_wifi",
    "camera_npu",
    "docked_power",
    "battery_ups",
    "meshtastic",
    "heat_soak",
)
TEST_LABELS = {
    "local_wifi": "Phone joined the OffGrid local Wi-Fi network",
    "camera_npu": "Camera and AI recognition chip ran on the phone",
    "docked_power": "Docked power kept the hub running",
    "battery_ups": "Battery took over when dock-paper power was removed",
    "meshtastic": "Meshtastic long-range link sent and received a test message",
    "heat_soak": "NPU duty cycle held phone temperature below the limit",
}
ZIGBEE_REASON = "Zigbee from the phone is gated until real hardware tests pass for this exact phone model. This build has no Zigbee control path."


PhoneHubError = common.Round15Error


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(
        workspace,
        FILENAME,
        lambda: {"hub": None, "npu": {}, "battery": None, "model_tests": {}},
    )


def _safety() -> List[Dict[str, Any]]:
    return [safety_cards.get_card("electrical")]


def configure(
    workspace: Any,
    model: str,
    *,
    docked: bool = False,
    own_wifi_ssid: str = "",
    wifi_secured: bool = True,
    meshtastic_long_range: bool = False,
    charge_limit_pct: Any = 80,
    phone_label: str = "",
) -> Dict[str, Any]:
    clean_model = common.clean_text(model, 60, "phone model", required=True)
    ssid = common.clean_text(own_wifi_ssid, 64, "local Wi-Fi name", required=True)
    if not wifi_secured:
        raise PhoneHubError("the OffGrid local Wi-Fi network must use a password. Set it in the phone hotspot settings; OffGrid never stores the password.")
    limit = common.as_number(charge_limit_pct, "charge limit", low=50.0, high=100.0)
    state = _state(workspace)
    hub = {
        "model": clean_model,
        "phone_label": common.clean_text(phone_label, 80, "phone label"),
        "role": "vision_brain_hub",
        "docked": bool(docked),
        "battery_ups": True,
        "own_wifi_ssid": ssid,
        "wifi_secured": True,
        "meshtastic_long_range": bool(meshtastic_long_range),
        "charge_limit_pct": int(limit),
        "configured_at": common.now_iso(),
    }
    state["hub"] = hub
    common.save_state(workspace, FILENAME, state)
    ready = hub_mode_ready(workspace)
    return {
        "message": f"Phone hub saved for {clean_model}. Local Wi-Fi: {ssid} (password kept in phone settings, never stored).",
        "hub": hub,
        "hub_mode_ready": ready["ready"],
        "zigbee": zigbee_status(workspace),
        "notes": [
            "OffGrid does not set up the phone hotspot or store its password. Do that in the phone settings.",
            "The phone battery acts as a UPS only while the phone is docked and the dock has power.",
            "Hub mode stays blocked until the required tests pass on this exact phone model.",
        ],
        "safety": _safety(),
    }


def npu_schedule(
    workspace: Any,
    work_seconds: Any = 20,
    rest_seconds: Any = 60,
    *,
    max_temp_c: Any = 40.0,
) -> Dict[str, Any]:
    work = common.as_number(work_seconds, "work seconds", low=1.0, high=120.0)
    rest = common.as_number(rest_seconds, "rest seconds", low=5.0, high=600.0)
    max_temp = common.as_number(max_temp_c, "maximum temperature", low=35.0, high=50.0)
    duty = work / (work + rest)
    if duty > 0.5:
        raise PhoneHubError("NPU duty cycle must be 50% or less to control heat. Increase rest seconds or lower work seconds.")
    state = _state(workspace)
    if not state.get("hub"):
        raise PhoneHubError("configure the phone hub first: offgrid phone-hub configure \"MODEL\" --own-wifi-ssid \"NAME\" --wifi-secured")
    schedule = {
        "work_seconds": round(work, 1),
        "rest_seconds": round(rest, 1),
        "duty_pct": round(duty * 100.0, 1),
        "max_temp_c": round(max_temp, 1),
        "updated_at": common.now_iso(),
        "last_reading": state.get("npu", {}).get("last_reading"),
        "last_action": state.get("npu", {}).get("last_action"),
    }
    state["npu"] = schedule
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"NPU duty cycle saved: {int(work)} s work, {int(rest)} s rest ({schedule['duty_pct']}% duty). Rest at or above {schedule['max_temp_c']} C.",
        "npu": schedule,
        "note": "This is a heat-control plan only. OffGrid does not control the phone NPU or its thermal policy.",
    }


def record_npu(workspace: Any, temperature_c: Any, *, ran_for_seconds: Any = 0, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    npu = state.get("npu") or {}
    if not npu.get("work_seconds"):
        raise PhoneHubError("set an NPU duty cycle first: offgrid phone-hub npu-schedule --work 20 --rest 60")
    temp = common.as_number(temperature_c, "temperature", low=0.0, high=100.0)
    ran = common.as_number(ran_for_seconds, "ran seconds", low=0.0, high=600.0)
    if temp >= float(npu["max_temp_c"]):
        action = "COOL_DOWN"
        next_step = f"Stop starting NPU tasks. Let the phone cool below {npu['max_temp_c']} C for at least {int(npu['rest_seconds'])} s before the next task."
        plain = "The phone is too hot. Pause camera and AI work and let it cool."
    elif ran >= float(npu["work_seconds"]):
        action = "REST"
        next_step = f"Rest the NPU for at least {int(npu['rest_seconds'])} s before the next burst."
        plain = "The NPU burst is done. Rest before the next burst."
    else:
        action = "RUN"
        next_step = f"Keep the burst under {int(npu['work_seconds'])} s, then rest {int(npu['rest_seconds'])} s."
        plain = "Temperature is below the limit. One short NPU burst may run."
    reading = {
        "temperature_c": round(temp, 1),
        "at": common.now_iso(now),
        "action": action,
        "duty_pct": npu.get("duty_pct"),
    }
    npu["last_reading"] = reading
    npu["last_action"] = action
    state["npu"] = npu
    common.save_state(workspace, FILENAME, state)
    return {"action": action, "plain": plain, "next_step": next_step, "reading": reading, "duty_pct": npu.get("duty_pct"), "npu": npu}


def battery_watch(
    workspace: Any,
    charge_pct: Any,
    health_pct: Any,
    temp_c: Any,
    *,
    power_out: bool = False,
    drain_pct_per_hour: Any = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    state = _state(workspace)
    hub = state.get("hub")
    if not hub:
        raise PhoneHubError("configure the phone hub first: offgrid phone-hub configure \"MODEL\" --own-wifi-ssid \"NAME\" --wifi-secured")
    charge = common.as_number(charge_pct, "charge percent", low=0.0, high=100.0)
    health = common.as_number(health_pct, "battery health percent", low=0.0, high=100.0)
    temp = common.as_number(temp_c, "battery temperature", low=0.0, high=100.0)
    drain = None
    if drain_pct_per_hour not in (None, ""):
        drain = common.as_number(drain_pct_per_hour, "drain percent per hour", low=0.1, high=100.0)
    limit = int(hub.get("charge_limit_pct", 80))
    findings: List[Dict[str, str]] = []

    def add(level: str, topic: str, plain: str, next_step: str) -> None:
        findings.append({"level": level, "topic": topic, "plain": plain, "next_step": next_step})

    if charge > limit and not power_out:
        add(
            "amber",
            "charge_limit",
            f"Phone charge is {charge:g}%, above your {limit}% charge limit, while on dock power.",
            f"Unplug the charger or stop charging at {limit}% when you can. Lower time at full charge reduces battery wear.",
        )
    elif charge <= limit and not power_out:
        add("green", "charge_limit", f"Phone charge is {charge:g}%, within your {limit}% limit.", "Keep the charge limit set in the phone or dock settings.")

    if health < 60:
        add("red", "battery_health", f"Phone battery health is {health:g}%, which is low.", "Plan for short runtime and have the battery checked by a qualified repair shop.")
    elif health < 80:
        add("amber", "battery_health", f"Phone battery health is {health:g}%, below 80%.", "Keep the phone docked when you can and plan for shorter battery runtime.")
    else:
        add("green", "battery_health", f"Phone battery health is {health:g}%.", "Check health again each month.")

    if temp >= 45:
        add("red", "battery_temperature", f"Phone battery temperature is {temp:g} C, which is too hot.", "Stop charging and heavy work. Move the phone to a cooler, shaded place and let it cool.")
    elif temp >= 40:
        add("amber", "battery_temperature", f"Phone battery temperature is {temp:g} C, which is warm.", "Pause charging or heavy NPU work and let it cool below 40 C.")
    else:
        add("green", "battery_temperature", f"Phone battery temperature is {temp:g} C.", "Keep the phone out of direct sun and off soft bedding while docked.")

    runtime_hours = None
    if power_out:
        if charge <= 5:
            add("red", "ups", f"Power is out and the phone UPS is at {charge:g}%.", "Save work and connect another power source or let the hub shut down cleanly.")
        elif charge <= 20:
            add("amber", "ups", f"Power is out. The phone is running as a UPS at {charge:g}%.", "Reduce extra work and connect power soon or plan a clean shutdown.")
        else:
            add("green", "ups", f"Power is out. The phone is running as a UPS at {charge:g}%.", "Keep heavy NPU work off until dock power returns.")
        if drain is not None:
            runtime_hours = round(charge / drain, 1)
    # Replace a plain charge-limit green with the UPS message when power is out.

    ranked = {"red": 3, "amber": 2, "green": 1}
    overall = "green"
    for row in findings:
        if ranked[row["level"]] > ranked[overall]:
            overall = row["level"]
    reading = {
        "charge_pct": round(charge, 1),
        "health_pct": round(health, 1),
        "temp_c": round(temp, 1),
        "power_out": bool(power_out),
        "drain_pct_per_hour": round(drain, 2) if drain is not None else None,
        "runtime_hours_estimate": runtime_hours,
        "at": common.now_iso(now),
    }
    state["battery"] = {"reading": reading, "findings": findings, "overall": overall, "charge_limit_pct": limit}
    common.save_state(workspace, FILENAME, state)
    note = "Battery watch is read-only advice. OffGrid does not stop charging or control the phone power settings."
    if power_out and drain is None:
        note += " Runtime is not estimated until you record a drain percent per hour."
    return {
        "overall": overall,
        "reading": reading,
        "findings": findings,
        "runtime_hours_estimate": runtime_hours,
        "note": note,
        "hub": hub,
    }


def _latest_test(state: Mapping[str, Any], model: str) -> Optional[Dict[str, Any]]:
    key = common.slug(model, "phone model")
    tests = (state.get("model_tests") or {}).get(key) or []
    return tests[-1] if tests else None


def record_model_test(
    workspace: Any,
    model: str,
    *,
    tests: Any,
    passed: bool,
    notes: str = "",
    tested_on: Any = None,
    firmware: str = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    clean_model = common.clean_text(model, 60, "phone model", required=True)
    if isinstance(tests, str):
        raw_tests = [part.strip().lower() for part in tests.split(",") if part.strip()]
    else:
        raw_tests = [str(part).strip().lower() for part in (tests or []) if str(part).strip()]
    if not raw_tests:
        raise PhoneHubError(f"list the tests you ran: {', '.join(REQUIRED_HUB_TESTS)}")
    unknown = [item for item in raw_tests if item not in REQUIRED_HUB_TESTS]
    if unknown:
        raise PhoneHubError(f"unknown hub test: {', '.join(unknown)}. Required checks: {', '.join(REQUIRED_HUB_TESTS)}")
    tested = sorted(set(raw_tests))
    missing = [item for item in REQUIRED_HUB_TESTS if item not in tested]
    today = now.date() if isinstance(now, datetime) else (now or common.today())
    test_day = common.parse_date(tested_on, "tested on") if tested_on not in (None, "") else today
    if test_day > today:
        raise PhoneHubError("tested on date cannot be in the future")
    state = _state(workspace)
    key = common.slug(clean_model, "phone model")
    all_tests = state.setdefault("model_tests", {})
    rows = all_tests.setdefault(key, [])
    record = {
        "id": f"model-test-{len(rows) + 1}",
        "model": clean_model,
        "tests": tested,
        "missing": missing,
        "passed": bool(passed),
        "notes": common.clean_text(notes, 500, "notes"),
        "firmware": common.clean_text(firmware, 80, "firmware"),
        "tested_on": test_day.isoformat(),
        "recorded_at": common.now_iso(),
    }
    rows.append(record)
    common.save_state(workspace, FILENAME, state)
    ready = hub_mode_ready(workspace, clean_model)
    return {
        "message": f"Phone hub test recorded for {clean_model}: {'passed' if passed else 'failed'}"
        + (f", missing checks: {', '.join(missing)}." if missing else "."),
        "test": record,
        "hub_mode": ready,
        "note": "Hub mode is ready only when the latest test on this exact model passed and all required checks are listed. No test result is shared or uploaded.",
    }


def hub_mode_ready(workspace: Any, model: str = "") -> Dict[str, Any]:
    state = _state(workspace)
    hub = state.get("hub") or {}
    target = common.clean_text(model, 60, "phone model") or str(hub.get("model") or "")
    if not target:
        return {
            "ready": False,
            "model": "",
            "reason": "No phone model is configured. Run offgrid phone-hub configure first.",
            "required": list(REQUIRED_HUB_TESTS),
            "tested": [],
            "missing": list(REQUIRED_HUB_TESTS),
            "latest": None,
        }
    latest = _latest_test(state, target)
    if not latest:
        return {
            "ready": False,
            "model": target,
            "reason": f"Hub mode has not been tested on {target} yet.",
            "required": list(REQUIRED_HUB_TESTS),
            "tested": [],
            "missing": list(REQUIRED_HUB_TESTS),
            "latest": None,
        }
    tested = list(latest.get("tests") or [])
    missing = [item for item in REQUIRED_HUB_TESTS if item not in tested]
    ready = bool(latest.get("passed") and not missing)
    if ready:
        reason = f"Hub mode tests passed on {target}."
    elif not latest.get("passed"):
        reason = f"The latest hub mode test failed on {target}. Fix the failure and test again."
    else:
        reason = f"Hub mode test on {target} is missing: {', '.join(missing)}."
    return {
        "ready": ready,
        "model": target,
        "reason": reason,
        "required": list(REQUIRED_HUB_TESTS),
        "tested": tested,
        "missing": missing,
        "latest": latest,
    }


def zigbee_status(workspace: Any) -> Dict[str, Any]:
    return {
        "available": False,
        "gated": True,
        "enabled": False,
        "reason": ZIGBEE_REASON,
        "next_step": "Do not plan Zigbee control from the phone yet. Wait for a build with real Zigbee-from-phone tests on this exact phone model.",
    }


def require_camera(workspace: Any, *, simulation: bool = False) -> Dict[str, Any]:
    if simulation:
        return {"allowed": True, "simulated": True, "reason": "Simulation mode: no phone camera or NPU is used."}
    ready = hub_mode_ready(workspace)
    if not ready["ready"]:
        raise PhoneHubError("Phone hub mode is not ready. " + ready["reason"] + " Run offgrid unboxing and offgrid phone-hub record-test for this phone model, or use an explicit simulation flag.")
    return {
        "allowed": True,
        "simulated": False,
        "reason": "Hub mode is tested on this phone model. This build does not run the phone NPU itself; labels must come from the phone hub.",
    }


def feature_gate(workspace: Any, feature: str, *, simulation: bool = False) -> Dict[str, Any]:
    key = str(feature or "").strip().lower()
    if key == "zigbee":
        return {"allowed": False, "gated": True, **zigbee_status(workspace)}
    if key in ("camera", "vision", "npu"):
        try:
            gate = require_camera(workspace, simulation=simulation)
            return {"allowed": True, **gate}
        except PhoneHubError as exc:
            return {"allowed": False, "gated": False, "reason": str(exc)}
    if key == "meshtastic":
        state = _state(workspace)
        hub = state.get("hub") or {}
        allowed = bool(hub.get("meshtastic_long_range")) and bool(hub_mode_ready(workspace)["ready"])
        return {
            "allowed": allowed,
            "reason": "Meshtastic long range is enabled in the hub plan and hub mode is tested." if allowed else "Meshtastic long range is optional and stays off until hub mode is tested and it is enabled in the phone hub plan.",
        }
    if key == "voice":
        return {"allowed": True, "reason": "Plain voice text works locally. Phone microphone input needs hub mode tested on this phone model."}
    if key == "battery":
        return {"allowed": True, "advisory_only": True, "reason": "Battery and charge-limit watch gives advice only and does not control charging."}
    raise PhoneHubError(f"unknown phone hub feature: {feature}")


def status(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    hub = state.get("hub")
    ready = hub_mode_ready(workspace)
    npu = state.get("npu") or {}
    battery = state.get("battery")
    battery_level = "green"
    if battery:
        battery_level = str(battery.get("overall") or "green")
    return {
        "schema": "offgrid.phone-hub/1",
        "configured": bool(hub),
        "hub": hub,
        "npu": npu,
        "battery": battery,
        "battery_level": battery_level,
        "hub_mode": ready,
        "zigbee": zigbee_status(workspace),
        "architecture": {
            "role": "phone as vision and brain hub",
            "connection": "local Wi-Fi owned by the phone hub",
            "compute": "phone AI recognition chip (NPU), used in bursts for heat control",
            "power": "dock power with phone battery as UPS",
            "long_range": "Meshtastic (optional, separate setup)",
            "zigbee": "gated until tested on this exact phone model",
        },
        "notes": [
            "OffGrid does not configure the phone hotspot, store its password, or control the NPU, dock, charger, or Zigbee radio.",
            "Hub mode requires a passing test record for this exact phone model.",
            ZIGBEE_REASON,
        ],
        "safety": _safety(),
    }


def format_status(report: Mapping[str, Any]) -> List[str]:
    lines = ["Phone Hub architecture status"]
    hub = report.get("hub")
    if hub:
        lines.append(
            f"Phone: {hub['model']} ({hub.get('phone_label') or 'no label'}); docked: {'yes' if hub['docked'] else 'no'}; "
            f"local Wi-Fi: {hub['own_wifi_ssid']} (password not stored); charge limit: {hub['charge_limit_pct']}%"
        )
    else:
        lines.append("Phone hub is not configured yet. Run: offgrid phone-hub configure \"PHONE MODEL\" --own-wifi-ssid \"NAME\" --wifi-secured")
    ready = report["hub_mode"]
    lines.append(f"Hub mode on {ready['model'] or 'no model'}: {'READY' if ready['ready'] else 'BLOCKED'} - {ready['reason']}")
    lines.append("Required tests: " + ", ".join(ready["required"]))
    if ready["tested"]:
        lines.append("Tests recorded: " + ", ".join(ready["tested"]))
    npu = report.get("npu") or {}
    if npu.get("work_seconds"):
        lines.append(f"NPU duty cycle: {int(npu['work_seconds'])} s work / {int(npu['rest_seconds'])} s rest ({npu['duty_pct']}%); heat limit {npu['max_temp_c']} C")
        last = npu.get("last_reading")
        if last:
            lines.append(f"Last NPU reading: {last['temperature_c']} C at {last['at']} -> {last['action']}")
    else:
        lines.append("NPU duty cycle: not set. Run: offgrid phone-hub npu-schedule --work 20 --rest 60")
    battery = report.get("battery")
    if battery:
        reading = battery["reading"]
        lines.append(
            f"Battery watch: {battery['overall'].upper()} - charge {reading['charge_pct']}%, health {reading['health_pct']}%, temp {reading['temp_c']} C, "
            f"power out: {'yes' if reading['power_out'] else 'no'}"
            + (f", UPS runtime estimate {reading['runtime_hours_estimate']} h" if reading.get("runtime_hours_estimate") is not None else "")
        )
        for finding in battery.get("findings", []):
            if finding["level"] != "green":
                lines.append(f"  [{finding['level'].upper()}] {finding['finding'] if 'finding' in finding else finding['plain']} Next: {finding['next_step']}")
    else:
        lines.append("Battery watch: no reading yet. Run: offgrid phone-hub battery-watch --charge 80 --health 92 --temp 32")
    zigbee = report["zigbee"]
    lines.append(f"Zigbee from phone: {'GATED' if zigbee['gated'] else 'available'} - {zigbee['reason']}")
    lines.append("Hard-part facts: phone NPU, 802.11 local Wi-Fi, dock with phone battery as UPS, Meshtastic long range, Zigbee gated until tested.")
    for note in report["notes"]:
        lines.append("  - " + note)
    for card in report["safety"]:
        lines.extend(safety_cards.format_card(card))
    return lines
