"""Why did it do that? Plain explanations for hub alerts and autonomous actions.

Each explanation says what triggered it, what data it used, the rule behind it,
and how to change the rule. Explanations can be appended to a private local
review log (``.offgrid/explainer/records.jsonl``) so the user can review what
the system did later.

The rules mirror the real alert rules in ``rv-hub/js/model/alerts.js``. If a
key has no specific rule text, the explanation says so instead of guessing.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .private import ensure_private_dir, harden_file, write_private_text

RECORDS_PATH = Path(".offgrid") / "explainer" / "records.jsonl"
RULE_SOURCE = "rv-hub/js/model/alerts.js (derivedAlerts)"
DEFAULT_CHANGE = (
    "Edit the threshold in rv-hub/js/model/alerts.js, or change the hub setting "
    "that feeds it. The rule is in your local copy; no cloud rule changes it."
)

# key: (trigger, data_used, rule, how_to_change)
ALERT_RULES: Dict[str, Dict[str, str]] = {
    "battery-critical": {
        "trigger": "The usable battery percentage reached 10% or less.",
        "data_used": "Battery state of charge percentage after efficiency and load shedding.",
        "rule": "Warning if battery is 20% or less; critical if 10% or less.",
        "how_to_change": "Change the 10/20% thresholds in alerts.js, add solar or shore power, or turn off loads before the battery gets low.",
    },
    "battery-low": {
        "trigger": "The usable battery percentage is above 10% and at or below 20%.",
        "data_used": "Battery state of charge percentage.",
        "rule": "Low battery warning at 20% or less.",
        "how_to_change": "Change the 20% threshold in alerts.js or reduce loads and charge the battery.",
    },
    "fuel-low": {
        "trigger": "The generator fuel level reached 10% or less.",
        "data_used": "Generator fuel percentage.",
        "rule": "Warning at 10% fuel or less.",
        "how_to_change": "Change the 10% threshold in alerts.js or refuel the generator.",
    },
    "propane-low": {
        "trigger": "The propane level reached 15% or less.",
        "data_used": "Propane percentage.",
        "rule": "Warning at 15% propane or less.",
        "how_to_change": "Change the 15% threshold in alerts.js or refill propane.",
    },
    "heat-no-propane": {
        "trigger": "A climate zone called for heat while propane is at 5% or less.",
        "data_used": "Climate zone mode and inside/target temperature, and propane percentage.",
        "rule": "Warn when heat is requested and propane is 5% or less.",
        "how_to_change": "Change the 5% threshold in alerts.js, refill propane, or switch the zone to off/fan.",
    },
    "fresh-low": {
        "trigger": "Fresh water reached 15% or less.",
        "data_used": "Fresh tank percentage.",
        "rule": "Warning at 15% fresh water or less.",
        "how_to_change": "Change the 15% threshold in alerts.js or refill the fresh tank.",
    },
    "grey-full": {
        "trigger": "The grey tank reached 85% or more.",
        "data_used": "Grey tank percentage.",
        "rule": "Warning at 85% grey tank or more.",
        "how_to_change": "Change the 85% threshold in alerts.js or dump the grey tank safely.",
    },
    "black-full": {
        "trigger": "The black tank reached 85% or more.",
        "data_used": "Black tank percentage.",
        "rule": "Critical at 85% black tank or more.",
        "how_to_change": "Change the 85% threshold in alerts.js or dump the black tank safely. Stop using the toilet when it is near full.",
    },
    "shore-lost": {
        "trigger": "The hub is in shore mode but no shore feed is present.",
        "data_used": "Power mode and shore connection state.",
        "rule": "Critical when mode is shore and shore power is not active.",
        "how_to_change": "Reconnect shore power, switch to boondock or generator mode on purpose, or edit the rule in alerts.js.",
    },
    "generator-inhibited": {
        "trigger": "The generator is switched on while shore power is connected.",
        "data_used": "Generator on/off state and shore connection state.",
        "rule": "Warning when the generator is requested while shore is connected.",
        "how_to_change": "Disconnect shore power before starting the generator, or turn the generator off.",
    },
    "security-alarm": {
        "trigger": "The hub alarm is on or a monitored security zone is intruded.",
        "data_used": "Security alarm flag and monitored entry, interior, and storage zones.",
        "rule": "Critical whenever the alarm or an intrusion flag is active.",
        "how_to_change": "Check the rig, disarm on purpose, or change the security arm mode. Keep the siren and alarm rules conservative.",
    },
    "door-open-armed": {
        "trigger": "The entry door is open while the security system is armed.",
        "data_used": "Security arm mode and door sensor state.",
        "rule": "Critical when armed and the entry door is open.",
        "how_to_change": "Close the door or disarm the system. Change the rule in alerts.js if your setup needs different wording or timing.",
    },
    "primary-link-offline": {
        "trigger": "The selected primary communication link reports offline.",
        "data_used": "Primary link choice and each link's online state.",
        "rule": "Warning when the primary link is offline.",
        "how_to_change": "Choose a backup link or restore the primary link. Edit the rule in alerts.js.",
    },
    "comms-offline": {
        "trigger": "No communication link reports online.",
        "data_used": "Online state of all configured links.",
        "rule": "Critical when every link is offline.",
        "how_to_change": "Restore any link. Radio may still work; check your Meshtastic setup separately.",
    },
    "no-ac-power": {
        "trigger": "The inverter is off and no shore or generator feed is active.",
        "data_used": "Inverter state, shore connection, generator state, and battery percentage.",
        "rule": "Warning when AC is unavailable while the battery still has charge.",
        "how_to_change": "Turn the inverter on, connect shore power, or change the rule in alerts.js.",
    },
    "heater-dry": {
        "trigger": "The water heater is on with no open fresh or city water supply.",
        "data_used": "Water heater state and fresh/city supply valve state.",
        "rule": "Critical when the heater is on without supply.",
        "how_to_change": "Turn the water heater off and restore a safe water supply first. Edit the rule in alerts.js if needed.",
    },
    "water-shutoff": {
        "trigger": "The emergency water shutoff is active.",
        "data_used": "Water shutoff state.",
        "rule": "Warning while the shutoff is active.",
        "how_to_change": "Check for leaks, then restore the pump and valves on purpose.",
    },
    "water-leak-pump": {
        "trigger": "A water leak sensor is active while the pump is running.",
        "data_used": "Water leak sensor state and pump state.",
        "rule": "Critical when a leak is active and the pump is on.",
        "how_to_change": "Use the emergency water shutoff and find the leak. Keep the leak rule conservative.",
    },
    "generator-dry": {
        "trigger": "The generator is switched on with no fuel.",
        "data_used": "Generator fuel percentage and on/off state.",
        "rule": "Critical when fuel is 0% and the generator is on.",
        "how_to_change": "Turn the generator off and refuel. Edit the rule in alerts.js if needed.",
    },
    "safety-offline": {
        "trigger": "No smoke, CO, propane, or water-leak safety sensor is reporting.",
        "data_used": "Connected state of the four safety sensors.",
        "rule": "Warning when zero safety sensors are connected.",
        "how_to_change": "Connect the safety sensors or the hardware adapter. Do not rely on the hub instead of working smoke and CO alarms.",
    },
    "safety-partial": {
        "trigger": "Some, but not all, safety sensors are reporting.",
        "data_used": "Connected state of the four safety sensors.",
        "rule": "Warning when fewer than all safety sensors are connected.",
        "how_to_change": "Connect the missing safety sensors. Edit the rule in alerts.js if your setup has fewer sensors.",
    },
    "smoke-alarm": {
        "trigger": "The smoke safety sensor reported an alarm.",
        "data_used": "Smoke sensor alarm state.",
        "rule": "Critical immediately on a smoke alarm.",
        "how_to_change": "Evacuate and call emergency services. Do not disable this rule. The rule is in alerts.js.",
    },
    "co-alarm": {
        "trigger": "The carbon monoxide safety sensor reported an alarm.",
        "data_used": "CO sensor alarm state.",
        "rule": "Critical immediately on a CO alarm.",
        "how_to_change": "Move to fresh air and call emergency services. Do not disable this rule. The rule is in alerts.js.",
    },
    "propane-alarm": {
        "trigger": "The propane leak sensor reported a leak.",
        "data_used": "Propane leak sensor alarm state.",
        "rule": "Critical immediately on a propane leak.",
        "how_to_change": "Shut off the propane source, ventilate, and keep ignition sources away. Do not disable this rule.",
    },
    "water-leak": {
        "trigger": "The water leak safety sensor reported a leak.",
        "data_used": "Water leak sensor alarm state.",
        "rule": "Critical immediately on a water leak.",
        "how_to_change": "Turn off the pump and find the leak. Change the rule in alerts.js only if your setup needs a different response.",
    },
    "battery-hot": {
        "trigger": "Battery temperature reached 120 F or more.",
        "data_used": "Battery temperature in Fahrenheit.",
        "rule": "Critical at 120 F or more; warning at 110 F or more.",
        "how_to_change": "Stop charging and inspect the battery bank with a qualified person. Change the threshold in alerts.js only with battery-maker limits.",
    },
    "battery-warm": {
        "trigger": "Battery temperature is 110 F to below 120 F.",
        "data_used": "Battery temperature in Fahrenheit.",
        "rule": "Warning at 110 F or more.",
        "how_to_change": "Reduce charging or improve ventilation. Change the threshold in alerts.js only with battery-maker limits.",
    },
    "tire-critical": {
        "trigger": "The lowest tire pressure is below 40 PSI.",
        "data_used": "All tire pressure readings; the lowest value is used.",
        "rule": "Critical below 40 PSI; warning below 55 PSI.",
        "how_to_change": "Stop and inspect before travel. Change the threshold in alerts.js only against your tire maker's rating.",
    },
    "tire-low": {
        "trigger": "The lowest tire pressure is 40 to below 55 PSI.",
        "data_used": "All tire pressure readings; the lowest value is used.",
        "rule": "Warning below 55 PSI.",
        "how_to_change": "Check and inflate tires. Change the threshold in alerts.js only against your tire maker's rating.",
    },
    "jacks-brake": {
        "trigger": "Leveling jacks are extended while the parking brake is off.",
        "data_used": "Jack position and parking brake state.",
        "rule": "Critical when jacks are extended without the parking brake.",
        "how_to_change": "Set the parking brake or retract the jacks. Do not soften this interlock.",
    },
    "slide-brake": {
        "trigger": "The slide-out is extended while the parking brake is off.",
        "data_used": "Slide-out position and parking brake state.",
        "rule": "Critical when the slide-out is extended without the parking brake.",
        "how_to_change": "Set the parking brake or retract the slide-out. Do not soften this interlock.",
    },
    "chassis-fuel-low": {
        "trigger": "Chassis fuel reached 10% or less.",
        "data_used": "Chassis fuel percentage.",
        "rule": "Warning at 10% or less.",
        "how_to_change": "Refuel before travel or change the 10% threshold in alerts.js.",
    },
    "engine-hot": {
        "trigger": "Engine temperature reached 230 F or more.",
        "data_used": "Engine temperature in Fahrenheit.",
        "rule": "Critical at 230 F or more.",
        "how_to_change": "Stop safely and inspect cooling. Change the threshold in alerts.js only with the vehicle maker's limits.",
    },
    "load-shed": {
        "trigger": "The battery is at 20% or less while load shedding is enabled, or the load is higher than the available supply.",
        "data_used": "Battery percentage, load shedding setting, climate demand, outlet load, and supply limit.",
        "rule": "Shed lower-priority climate zones and AC outlets first; keep life-safety loads on their own supply.",
        "how_to_change": "Turn off load shedding, reduce loads, add power, or change the rules in rv-hub/js/model/alerts.js (shedForCapacity).",
    },
}

SEVERITY_EMERGENCY_LINE = (
    "This alert can involve danger to life. Call local emergency services when "
    "anyone is in danger, and follow the safety steps in the alert. The hub is "
    "not a substitute for working safety alarms or emergency services."
)


def explain_alert(
    alert: Mapping[str, Any],
    *,
    state: Optional[Mapping[str, Any]] = None,
    source: str = "rv-hub",
) -> Dict[str, Any]:
    """Explain one alert from what triggered it and the real rule behind it."""
    key = str(alert.get("key") or "").strip()
    severity = str(alert.get("severity") or "warning").lower()
    title = str(alert.get("title") or key or "Sensor alert")
    detail = str(alert.get("detail") or alert.get("message") or "").strip()
    known = ALERT_RULES.get(key)
    if known is None:
        result = {
            "key": key,
            "title": title,
            "severity": severity,
            "simulated": bool(alert.get("simulated", False)),
            "trigger": detail or "The hub reported this condition.",
            "data_used": "The fields reported with this alert. This key has no specific rule entry, so no extra data is claimed.",
            "rule": "No specific rule is documented for this alert key.",
            "how_to_change": DEFAULT_CHANGE,
            "rule_source": RULE_SOURCE,
            "source": source,
            "known_rule": False,
        }
    else:
        trigger = known["trigger"]
        if detail:
            trigger = f"{trigger} Hub reading: {detail}"
        result = {
            "key": key,
            "title": title,
            "severity": severity,
            "simulated": bool(alert.get("simulated", False)),
            "trigger": trigger,
            "data_used": known["data_used"],
            "rule": known["rule"],
            "how_to_change": known["how_to_change"],
            "rule_source": RULE_SOURCE,
            "source": source,
            "known_rule": True,
        }
    if severity == "critical":
        result["safety"] = SEVERITY_EMERGENCY_LINE
    if state is not None and isinstance(state, Mapping):
        observed = _observed_values(key, state)
        if observed:
            result["observed"] = observed
    return result


def _observed_values(key: str, state: Mapping[str, Any]) -> Dict[str, Any]:
    """Return only values that actually exist in the supplied hub state."""
    out: Dict[str, Any] = {}
    power = state.get("power") if isinstance(state.get("power"), Mapping) else {}
    water = state.get("water") if isinstance(state.get("water"), Mapping) else {}
    climate = state.get("climate") if isinstance(state.get("climate"), Mapping) else {}
    if key.startswith("battery") and "batteryPct" in power:
        out["batteryPct"] = power.get("batteryPct")
    if key == "load-shed" and "batteryPct" in power:
        out["batteryPct"] = power.get("batteryPct")
        out["loadShedding"] = power.get("loadShedding")
    if key.startswith("fresh") and "freshPct" in water:
        out["freshPct"] = water.get("freshPct")
    if key.startswith("grey") and "greyPct" in water:
        out["greyPct"] = water.get("greyPct")
    if key.startswith("black") and "blackPct" in water:
        out["blackPct"] = water.get("blackPct")
    if key == "propane-low" and "propanePct" in state:
        out["propanePct"] = state.get("propanePct")
    if key.startswith("battery-") and key != "battery-low" and "batteryTempF" in power:
        out["batteryTempF"] = power.get("batteryTempF")
    if key in ("battery-critical", "battery-low") and "solarW" in power:
        out["solarW"] = power.get("solarW")
    if key == "heat-no-propane" and climate.get("zones"):
        out["climateZones"] = sorted(climate.get("zones").keys())
    return out


def explain_hub_state(state: Mapping[str, Any], source: str = "rv-hub") -> List[Dict[str, Any]]:
    """Explain every alert in one RV Hub state."""
    alerts = state.get("alerts") if isinstance(state, Mapping) else None
    if not isinstance(alerts, list):
        return []
    out: List[Dict[str, Any]] = []
    for alert in alerts:
        if isinstance(alert, Mapping):
            out.append(explain_alert(alert, state=state, source=source))
    return out


def _records_path(workspace: Any) -> Path:
    return Path(workspace).expanduser() / RECORDS_PATH


def record_explanations(
    workspace: Any,
    explanations: Sequence[Mapping[str, Any]],
    *,
    source: str = "hub",
) -> Dict[str, Any]:
    """Append explanations to the private local review record. Never deletes."""
    path = _records_path(workspace)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    written = 0
    try:
        ensure_private_dir(path.parent)
        with path.open("a", encoding="utf-8") as handle:
            for item in explanations:
                record = dict(item)
                record["explained_at"] = now
                record["record_source"] = source
                handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
                written += 1
        harden_file(path)
    except OSError as exc:
        return {"ok": False, "error": f"could not write the explainer record: {exc}", "written": 0}
    return {"ok": True, "path": str(path), "written": written, "is_private": True}


def recent_records(workspace: Any, limit: int = 20) -> List[Dict[str, Any]]:
    path = _records_path(workspace)
    if not path.is_file():
        return []
    rows: List[Dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except ValueError:
                    continue
                if isinstance(data, dict):
                    rows.append(data)
    except OSError:
        return []
    wanted = max(0, int(limit))
    return rows[-wanted:] if wanted else []


def format_explanation(explanation: Mapping[str, Any]) -> List[str]:
    lines = [
        f"{explanation.get('title', 'Alert')} [{str(explanation.get('severity', 'warning')).upper()}]"
        + (" - SIMULATED" if explanation.get("simulated") else ""),
        f"  What triggered it: {explanation.get('trigger', '')}",
        f"  What data it used: {explanation.get('data_used', '')}",
        f"  The rule: {explanation.get('rule', '')}",
        f"  How to change the rule: {explanation.get('how_to_change', '')}",
    ]
    observed = explanation.get("observed")
    if isinstance(observed, Mapping) and observed:
        lines.append(
            "  Values seen: "
            + ", ".join(f"{key}={value}" for key, value in observed.items())
        )
    if explanation.get("safety"):
        lines.append(f"  Safety: {explanation['safety']}")
    return lines


def format_records(records: Sequence[Mapping[str, Any]]) -> List[str]:
    if not records:
        return ["No explainer records yet. Run: offgrid explain --hub-url http://127.0.0.1:8787 --record"]
    lines = ["Explainer record (local, newest last):"]
    for item in records:
        stamp = item.get("explained_at", "")
        lines.append("")
        lines.extend(format_explanation(item))
        lines[-1] = lines[-1] + (f"  [{stamp}]" if stamp else "")
    return lines
