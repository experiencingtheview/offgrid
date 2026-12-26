"""Solar Panel Doctor: safe diagnostics from readings you enter.

This is a planning helper, not a certified electrical test. It compares your
meter readings with the panel label, shows plain likely causes, and gives safe
next steps. It never controls hardware, measures power, or asks you to work on
live DC wiring or a roof.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Mapping, Optional

from . import round10_common as common, safety_cards

FILENAME = "solar_panel_doctor.json"
SUN_OPTIONS = ("full", "partial", "low", "unknown")


class SolarDoctorError(common.Round10Error):
    pass


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"history": [], "next_id": 1})


def _card() -> Dict[str, Any]:
    return safety_cards.get_card("solar_panel")


def check(
    workspace: Any,
    *,
    panel_name: str = "Panel",
    rated_watts: Any,
    measured_volts: Any,
    measured_amps: Any,
    rated_vmp: Any = None,
    rated_imp: Any = None,
    rated_voc: Any = None,
    measured_voc: Any = None,
    sun: str = "unknown",
    condition: str = "",
    safety_ack: bool = False,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    if not safety_ack:
        raise SolarDoctorError("confirm the safe measurement gate first (--safety-ack): keep the panel dry, do not climb on a roof, and use a qualified person for live DC wiring")
    name = common.clean_text(panel_name, 80, "panel name") or "Panel"
    rated = common.as_number(rated_watts, "rated watts", low=0.5, high=5000.0)
    volts = common.as_number(measured_volts, "measured volts", low=0.0, high=200.0)
    amps = common.as_number(measured_amps, "measured amps", low=0.0, high=100.0)
    vmp = common.as_number(rated_vmp, "rated Vmp", low=0.5, high=200.0) if rated_vmp not in (None, "") else None
    imp = common.as_number(rated_imp, "rated Imp", low=0.05, high=50.0) if rated_imp not in (None, "") else None
    voc_rated = common.as_number(rated_voc, "rated Voc", low=0.5, high=300.0) if rated_voc not in (None, "") else None
    voc_measured = common.as_number(measured_voc, "measured Voc", low=0.0, high=350.0) if measured_voc not in (None, "") else None
    sun_key = str(sun or "unknown").strip().lower()
    if sun_key not in SUN_OPTIONS:
        raise SolarDoctorError(f"sun must be one of: {', '.join(SUN_OPTIONS)}")
    note = common.clean_text(condition, 300, "condition")
    measured_power = volts * amps
    ratio = measured_power / rated
    voc_ratio = (voc_measured / voc_rated) if (voc_measured is not None and voc_rated) else None
    if vmp is not None and imp is not None and vmp * imp < rated * 0.5:
        raise SolarDoctorError("rated Vmp times rated Imp is far below rated watts; check the panel label values")

    steps: List[str] = []
    if measured_power <= max(0.05 * rated, 0.05) or amps <= 0.01:
        verdict = "NO_OUTPUT"
        plain = "The panel made almost no power. Something is open, disconnected, shaded, dirty, or the meter setup is wrong."
        steps = ["Look at the panel from the ground for shade, dirt, snow, or damage.", "Check the meter leads and range, then check fuses and connectors without touching damaged parts.", "If there is damaged glass, a hot smell, or burnt cable, stop and call a qualified electrician."]
    elif voc_ratio is not None and voc_ratio > 1.15:
        verdict = "CHECK_SYSTEM_VOLTAGE"
        plain = "The measured open-circuit voltage is much higher than the panel label. The panels may be wired in series, the label may be wrong, or the meter may be set wrong."
        steps = ["Do not connect this reading to a controller until a qualified person checks the array voltage.", "Check the panel label and how many panels are in the string.", "Use a meter rated for the full DC voltage and keep dry."]
    elif voc_ratio is not None and voc_ratio < 0.7:
        verdict = "LOW_VOC"
        plain = "The measured open-circuit voltage is much lower than the panel label. Shade, a bad connection, a failed bypass diode, or damaged cells can cause this."
        steps = ["Check for shade or debris on the panel.", "Ask a qualified person to test the connectors and bypass diodes.", "Do not open the panel or junction box in wet conditions."]
    elif ratio > 1.2:
        verdict = "CHECK_SPEC_OR_SUN"
        plain = "The measured power is above the panel rating. Strong cloud-edge sun can do this, or the label or meter reading may be wrong."
        steps = ["Check the panel label and meter settings.", "Repeat the reading after the sun settles.", "Do not assume the panel is safe for a larger controller without checking its voltage."]
    elif ratio >= 0.75:
        verdict = "OK"
        plain = "The panel is making a reasonable share of its rated power for the reported sun."
        steps = ["Keep the panel clean and clear of shade.", "Check mounts and cables after storms.", "Record the reading again on a clear day to compare."]
    elif sun_key != "full":
        verdict = "NEEDS_FULL_SUN_CHECK"
        plain = "Low or unknown sun can explain the low reading. Check again in full sun on a clear day before calling the panel faulty."
        steps = ["Record a new reading in full sun with the panel aimed correctly.", "Compare measured Voc with the panel label.", "If output is still low in full sun, inspect for shade, dirt, heat, connections, and age."]
    elif ratio >= 0.5:
        verdict = "UNDERPERFORMING"
        plain = "The panel is in full sun but makes only about half to three quarters of its rated power. Shade, dirt, heat, cable loss, or age may be the cause."
        steps = ["Clean the panel with water and a soft cloth when it is cool and safe from the ground.", "Check for partial shade and loose or corroded connectors.", "Ask a qualified person to check the cables and bypass diodes."]
    else:
        verdict = "LOW_OUTPUT"
        plain = "The panel is in full sun but makes very little power. Shade, dirt, a bad connection, damaged cells, or a failed panel may be the cause."
        steps = ["Stop using this panel for critical loads until checked.", "Check for shade, dirt, and loose connectors from a safe place.", "Ask a qualified person to test the panel and wiring."]
    if note:
        steps.append("Your note: " + note)
    steps.append("This is a planning guess from your readings, not a certified electrical test.")
    record = {
        "id": f"diagnosis-{int(_state(workspace).get('next_id', 1))}",
        "panel_name": name,
        "rated_watts": round(rated, 1),
        "measured_volts": round(volts, 2),
        "measured_amps": round(amps, 2),
        "measured_watts": round(measured_power, 2),
        "power_ratio": round(ratio, 2),
        "rated_vmp": vmp,
        "rated_imp": imp,
        "rated_voc": voc_rated,
        "measured_voc": voc_measured,
        "voc_ratio": round(voc_ratio, 2) if voc_ratio is not None else None,
        "sun": sun_key,
        "condition": note,
        "verdict": verdict,
        "plain": plain,
        "steps": steps,
        "certified": False,
        "at": common.now_iso(now),
    }
    state = _state(workspace)
    state["next_id"] = int(state.get("next_id", 1)) + 1
    state["history"] = (list(state.get("history") or []) + [record])[-50:]
    state["last"] = record
    common.save_state(workspace, FILENAME, state)
    card = _card()
    return {
        "message": f"{name}: {verdict}. {plain}",
        "diagnosis": record,
        "safety": card,
        "next_step": "Compare with offgrid power-plan before sizing a controller or battery.",
        "note": "OffGrid did not measure the panel and does not control any hardware.",
    }


def history(workspace: Any) -> List[Dict[str, Any]]:
    return list(_state(workspace).get("history") or [])


def status(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    last = state.get("last")
    return {
        "configured": bool(last),
        "last": last,
        "count": len(state.get("history") or []),
        "message": "No solar panel diagnosis yet. Run: offgrid solar-panel-doctor check --watts 200 --volts 18 --amps 9 --sun full --safety-ack",
        "safety": _card(),
        "note": "Planning guesses from your readings only. Not a certified electrical test.",
    }


def format_diagnosis(report: Mapping[str, Any]) -> List[str]:
    row = report.get("diagnosis") or report
    lines = [
        "Solar Panel Doctor",
        f"Panel: {row.get('panel_name', 'Panel')}  |  Verdict: {row.get('verdict')}",
        f"Rated: {row.get('rated_watts')} W  |  Measured: {row.get('measured_volts')} V x {row.get('measured_amps')} A = {row.get('measured_watts')} W ({int(float(row.get('power_ratio') or 0) * 100)}% of rating)",
        ("Voltage check: measured Voc " + str(row.get("measured_voc")) + " V / rated " + str(row.get("rated_voc")) + " V") if row.get("voc_ratio") is not None else "Voltage check: not given",
        "Sun: " + str(row.get("sun")),
        "Plain result: " + str(row.get("plain")),
        "Safe next steps:",
    ] + ["  - " + step for step in row.get("steps") or []] + [str(report.get("next_step") or ""), str(report.get("note") or "")]
    for line in safety_cards.format_card(report.get("safety") or _card()):
        lines.append(line)
    return lines
