"""Roof Rainwater Quality Tester: local screen of roof rainwater test results.

You record lab results and roof details you have. The tool gives a plain
screen and next steps. It is not a laboratory, does not test water, does not
give treatment doses, and never certifies water as safe to drink. Untreated
roof rainwater is not drinkable. Ask your local health department and a
certified lab before you drink, cook, or bathe with harvested water.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional

from . import round12_common as common, safety_cards

FILENAME = "rainwater_quality.json"
ROOF_MATERIALS = ("metal", "tile", "concrete", "asphalt_shingle", "wood_shingle", "unknown")
HIGH_RISK_ROOFS = ("asphalt_shingle", "wood_shingle", "unknown")
LIMITS = {
    "turbidity_ntu": 1.0,
    "lead_ppb": 15.0,
    "nitrate_mg_l": 10.0,
    "ph_low": 6.5,
    "ph_high": 8.5,
}
VERDICTS = (
    "CONTAMINATION_DETECTED",
    "ACTION_REQUIRED",
    "TREAT_AND_RETEST",
    "UNTREATED_UNKNOWN",
    "ADVISORY_ONLY_GET_HEALTH_DEPARTMENT_ADVICE",
)


class RainwaterQualityError(common.Round12Error):
    pass


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"assessments": [], "next_assessment": 1})


def _card() -> Dict[str, Any]:
    return safety_cards.get_card("rainwater")


def assess(
    workspace: Any,
    *,
    roof_material: str,
    first_flush_diverted: bool = False,
    lab_verified: bool = False,
    e_coli_detected: Optional[bool] = None,
    coliform_detected: Optional[bool] = None,
    turbidity_ntu: Any = None,
    ph: Any = None,
    lead_ppb: Any = None,
    nitrate_mg_l: Any = None,
    sampled_on: Any = None,
    notes: str = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    roof = str(roof_material or "").strip().lower().replace("-", "_").replace(" ", "_")
    if roof not in ROOF_MATERIALS:
        raise RainwaterQualityError(f"roof material must be one of: {', '.join(ROOF_MATERIALS)}")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    day = common.parse_date(sampled_on, "sampled on") if sampled_on not in (None, "") else current.date()
    if day > current.date():
        raise RainwaterQualityError("sampled on cannot be in the future")
    values: Dict[str, Optional[float]] = {
        "turbidity_ntu": common.as_number(turbidity_ntu, "turbidity", low=0.0, high=10000.0) if turbidity_ntu not in (None, "") else None,
        "ph": common.as_number(ph, "pH", low=0.0, high=14.0) if ph not in (None, "") else None,
        "lead_ppb": common.as_number(lead_ppb, "lead", low=0.0, high=100000.0) if lead_ppb not in (None, "") else None,
        "nitrate_mg_l": common.as_number(nitrate_mg_l, "nitrate", low=0.0, high=100000.0) if nitrate_mg_l not in (None, "") else None,
    }
    has_results = any(value is not None for value in values.values()) or e_coli_detected is not None or coliform_detected is not None
    reasons: List[str] = []
    warnings: List[str] = []
    verdict = "ADVISORY_ONLY_GET_HEALTH_DEPARTMENT_ADVICE"
    if e_coli_detected is True:
        verdict = "CONTAMINATION_DETECTED"
        reasons.append("E. coli was detected in the sample")
    if coliform_detected is True:
        verdict = "CONTAMINATION_DETECTED"
        reasons.append("total coliform was detected in the sample")
    if lead_ppb not in (None, "") and values["lead_ppb"] is not None and values["lead_ppb"] > LIMITS["lead_ppb"]:
        if verdict != "CONTAMINATION_DETECTED":
            verdict = "ACTION_REQUIRED"
        reasons.append(f"lead is {values['lead_ppb']:g} ppb, above {LIMITS['lead_ppb']:g} ppb")
    if nitrate_mg_l not in (None, "") and values["nitrate_mg_l"] is not None and values["nitrate_mg_l"] > LIMITS["nitrate_mg_l"]:
        if verdict not in ("CONTAMINATION_DETECTED", "ACTION_REQUIRED"):
            verdict = "ACTION_REQUIRED"
        reasons.append(f"nitrate is {values['nitrate_mg_l']:g} mg/L, above {LIMITS['nitrate_mg_l']:g} mg/L")
    if ph not in (None, "") and values["ph"] is not None and not (LIMITS["ph_low"] <= values["ph"] <= LIMITS["ph_high"]):
        if verdict not in ("CONTAMINATION_DETECTED", "ACTION_REQUIRED"):
            verdict = "TREAT_AND_RETEST"
        reasons.append(f"pH is {values['ph']:g}, outside {LIMITS['ph_low']:g} to {LIMITS['ph_high']:g}")
    if turbidity_ntu not in (None, "") and values["turbidity_ntu"] is not None and values["turbidity_ntu"] > LIMITS["turbidity_ntu"]:
        if verdict not in ("CONTAMINATION_DETECTED", "ACTION_REQUIRED"):
            verdict = "TREAT_AND_RETEST"
        reasons.append(f"turbidity is {values['turbidity_ntu']:g} NTU, above {LIMITS['turbidity_ntu']:g} NTU")
    if roof in HIGH_RISK_ROOFS:
        warnings.append(f"Roof material '{roof}' can add chemicals or germs. Test and treat before any drinking, cooking, or bathing use.")
    if not first_flush_diverted:
        warnings.append("A first-flush diverter was not recorded. The first rain carries the most dirt and germs from the roof.")
    if not has_results:
        if verdict != "CONTAMINATION_DETECTED":
            verdict = "UNTREATED_UNKNOWN"
        reasons.append("no test results were entered")
    elif not lab_verified:
        if verdict not in ("CONTAMINATION_DETECTED", "ACTION_REQUIRED"):
            verdict = "UNTREATED_UNKNOWN"
        reasons.append("results were not recorded as from a certified lab")
    elif roof in HIGH_RISK_ROOFS or not first_flush_diverted:
        if verdict not in ("CONTAMINATION_DETECTED", "ACTION_REQUIRED"):
            verdict = "TREAT_AND_RETEST"
    if verdict == "CONTAMINATION_DETECTED":
        plain = "Germ contamination was detected. Do not drink, cook, or bathe with this water."
        action = "Stop using this water for drinking, cooking, or bathing. Clean and check the roof, gutters, first-flush diverter, and tank. Ask your local health department what treatment and retest to do."
    elif verdict == "ACTION_REQUIRED":
        plain = "A chemical result is above a drinking-water limit."
        action = "Do not drink, cook, or bathe with this water. Find the source (roof, pipes, tank, or surroundings). Ask your local health department and a certified lab for treatment and retest steps."
    elif verdict == "TREAT_AND_RETEST":
        plain = "The screen found a reason to treat or check the system before any drinking use."
        action = "Use this water for plants and washing only for now. Improve the roof, first-flush diverter, and tank cleaning. Have a certified lab retest after treatment."
    elif verdict == "UNTREATED_UNKNOWN":
        plain = "This water is untreated and not shown safe. There is not enough verified testing to judge it."
        action = "Do not drink untreated rainwater. If you plan to drink, cook, or bathe with it, test and treat it with advice from your local health department."
    else:
        plain = "The recorded lab results are within the screen limits, but this is not a certificate that water is safe."
        action = "Keep the roof, gutters, first-flush diverter, and tank clean. Retest on a schedule and ask your local health department before drinking, cooking, or bathing with it."
    state = _state(workspace)
    assessment_id = f"assessment-{int(state.get('next_assessment', 1))}"
    state["next_assessment"] = int(state.get("next_assessment", 1)) + 1
    row = {
        "id": assessment_id,
        "roof_material": roof,
        "first_flush_diverted": bool(first_flush_diverted),
        "lab_verified": bool(lab_verified),
        "e_coli_detected": e_coli_detected,
        "coliform_detected": coliform_detected,
        "values": values,
        "limits": LIMITS,
        "verdict": verdict,
        "potable_certified": False,
        "reasons": reasons,
        "warnings": warnings,
        "sampled_on": day.isoformat(),
        "notes": common.clean_text(notes, 500, "notes"),
        "recorded_at": common.now_iso(current),
    }
    state.setdefault("assessments", []).append(row)
    state["assessments"] = state["assessments"][-200:]
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"{assessment_id} saved: {verdict}. Not a lab certification and not safe to drink without local health department advice.",
        "assessment": row,
        "plain": plain,
        "action": action,
        "warnings": warnings,
        "safety": _card(),
        "note": "This tool does not test water, make water safe, or give treatment doses. Untreated rainwater is not drinkable.",
    }


def history(workspace: Any) -> List[Dict[str, Any]]:
    return list(_state(workspace).get("assessments") or [])


def status(workspace: Any) -> Dict[str, Any]:
    rows = history(workspace)
    latest = rows[-1] if rows else None
    return {
        "configured": bool(rows),
        "count": len(rows),
        "latest": latest,
        "message": (f"Latest rainwater screen: {latest['verdict']} ({latest['id']})" if latest else "No rainwater quality screen yet. Run: offgrid rainwater-quality assess --roof metal --first-flush --lab-verified ..."),
        "note": "A local screen only. It never certifies water as safe to drink.",
        "safety": _card(),
    }


def format_assessment(result: Mapping[str, Any]) -> List[str]:
    row = result["assessment"]
    lines = [
        "Roof Rainwater Quality Tester (local screen, not a lab)",
        f"Assessment: {row['id']}  |  Roof: {row['roof_material']}  |  Verdict: {row['verdict']}",
        f"Sampled on: {row['sampled_on']}  |  First-flush diverted: {'yes' if row['first_flush_diverted'] else 'no'}  |  Lab verified: {'yes' if row['lab_verified'] else 'no'}",
        "Plain status: " + str(result.get("plain") or ""),
        "Action: " + str(result.get("action") or ""),
    ]
    shown = []
    for key, label, unit in (
        ("turbidity_ntu", "turbidity", "NTU"),
        ("ph", "pH", ""),
        ("lead_ppb", "lead", "ppb"),
        ("nitrate_mg_l", "nitrate", "mg/L"),
    ):
        value = row["values"].get(key)
        if value is not None:
            shown.append(f"{label} {value:g} {unit}".strip())
    if row.get("e_coli_detected") is not None:
        shown.append("E. coli " + ("detected" if row["e_coli_detected"] else "not detected"))
    if row.get("coliform_detected") is not None:
        shown.append("total coliform " + ("detected" if row["coliform_detected"] else "not detected"))
    if shown:
        lines.append("Recorded results: " + "; ".join(shown))
    if row.get("reasons"):
        lines.append("Reasons: " + "; ".join(row["reasons"]))
    for warning in result.get("warnings") or row.get("warnings") or []:
        lines.append("Warning: " + warning)
    lines.append("Potable certified: no. " + str(result.get("note") or ""))
    if row.get("notes"):
        lines.append("Notes: " + row["notes"])
    for line in safety_cards.format_card(result.get("safety") or _card()):
        lines.append(line)
    return lines
