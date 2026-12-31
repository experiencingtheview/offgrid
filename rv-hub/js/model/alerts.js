import {
  CLIMATE_ZONE_KEYS,
  CLIMATE_ZONE_LABELS,
  LINK_KEYS,
  LINK_LABELS,
  SAFETY_SENSOR_KEYS,
  climatePriorityOrder,
  logEvent,
  round,
  waterSupply,
} from "./core.js";
import { loadShedReason } from "./format.js";

function zoneHvac(zone, acAvailable, heatAvailable) {
  let running = null;
  if (zone.mode === "auto") {
    if (zone.insideF < zone.targetF - 0.5 && heatAvailable) running = "heating";
    else if (zone.insideF > zone.targetF + 0.5) running = "cooling";
  } else if (zone.mode === "heat") {
    if (heatAvailable) running = "heating";
  } else if (zone.mode === "cool") {
    running = "cooling";
  } else if (zone.mode === "fan") {
    running = "fan";
  }
  return {
    ...zone,
    running,
    active: Boolean(running) && acAvailable,
    shed: false,
    available: acAvailable,
    demandW: Boolean(running) && acAvailable ? (running === "fan" ? 55 : 480) : 0,
  };
}

function hvacFor(state, acAvailable) {
  const heatAvailable = state.propanePct > 5;
  const zones = {};
  for (const key of CLIMATE_ZONE_KEYS) {
    zones[key] = zoneHvac(state.climate.zones[key], acAvailable, heatAvailable);
  }
  const activeZone = state.climate.activeZone;
  const priorityOrder = climatePriorityOrder(state);
  const activeZones = priorityOrder.filter((key) => zones[key].active);
  return {
    ...zones[activeZone],
    zones,
    activeZones,
    anyActive: activeZones.length > 0,
    totalW: activeZones.reduce((sum, key) => sum + zones[key].demandW, 0),
    available: acAvailable,
    heatAvailable,
    priorityOrder,
    shedZones: [],
  };
}

function summarizeHvac(hvac, state) {
  const activeZones = hvac.priorityOrder.filter((key) => hvac.zones[key].active);
  const active = hvac.zones[state.climate.activeZone];
  hvac.activeZones = activeZones;
  hvac.anyActive = activeZones.length > 0;
  hvac.totalW = activeZones.reduce((sum, key) => sum + hvac.zones[key].demandW, 0);
  hvac.active = active.active;
  hvac.running = active.running;
}

function shedForCapacity({
  hvac,
  batteryPct,
  loadW,
  baseLoadW,
  acLoadW,
  hvacW,
  supplyLimit,
  shedLoads,
}) {
  const shedZones = [];
  const activeBefore = [...hvac.activeZones];
  const shedClimateZone = (key, label = true) => {
    const zone = hvac.zones[key];
    if (!zone.active) return;
    zone.active = false;
    zone.shed = true;
    shedZones.push(key);
    if (label) shedLoads.push(`${CLIMATE_ZONE_LABELS[key]} climate`);
    hvacW -= zone.demandW;
    loadW -= zone.demandW;
  };
  const dropAc = (label = true) => {
    if (acLoadW <= 0) return;
    acLoadW = 0;
    if (label) shedLoads.push("AC outlets");
  };

  if (activeBefore.length <= 1) {
    // Preserve the original single-zone behavior: low power drops the active
    // climate load and the AC outlets together.
    if (hvacW > 0) {
      for (const key of activeBefore) shedClimateZone(key, false);
      dropAc(false);
      shedLoads.push("HVAC and AC outlets");
    } else if (acLoadW > 0) {
      dropAc();
    }
  } else if (batteryPct <= 20) {
    for (const key of [...activeBefore].reverse()) shedClimateZone(key);
    dropAc();
  } else {
    const lowestFirst = [...activeBefore].reverse();
    for (let index = 0; index < lowestFirst.length; index += 1) {
      if (loadW <= supplyLimit) break;
      const key = lowestFirst[index];
      if (index === lowestFirst.length - 1) {
        // Do not shed the last climate zone while dropping the AC outlets
        // would keep it within the available supply.
        if (acLoadW > 0 && loadW - acLoadW <= supplyLimit) {
          dropAc();
          break;
        }
        shedClimateZone(key);
        dropAc();
        break;
      }
      shedClimateZone(key);
    }
  }

  return {
    hvacW,
    acLoadW,
    loadW: baseLoadW + acLoadW + hvacW,
    shedZones,
  };
}

function intrusionFor(state) {
  if (state.security.armed === "disarmed") return false;
  if (state.security.zones.entry && state.security.door === "open") return true;
  if (state.security.zones.storage && state.security.storageOpen) return true;
  return (
    state.security.armed === "night" &&
    state.security.zones.interior &&
    state.security.motion
  );
}

const SAFETY_ALARMS = [
  [
    "smoke",
    "smoke-alarm",
    "Smoke alarm active",
    "Evacuate and call emergency services. Do not rely on the hub alarm.",
  ],
  [
    "co",
    "co-alarm",
    "Carbon monoxide alarm active",
    "Move to fresh air and call emergency services. Do not re-enter until cleared.",
  ],
  [
    "propaneLeak",
    "propane-alarm",
    "Propane leak detected",
    "Shut off the propane source, ventilate, and keep ignition sources away.",
  ],
  [
    "waterLeak",
    "water-leak",
    "Water leak detected",
    "Turn off the pump and locate the leak before restoring water.",
  ],
];

const EXPLANATIONS = {
  "battery-critical": {
    trigger: "Battery percentage is 10% or less.",
    data: "Battery state of charge after efficiency and load shedding.",
    rule: "Critical at 10% or less; warning at 20% or less.",
    change: "Change the 10/20% thresholds in rv-hub/js/model/alerts.js, or reduce loads and charge the battery.",
  },
  "battery-low": {
    trigger: "Battery percentage is above 10% and at or below 20%.",
    data: "Battery state of charge percentage.",
    rule: "Warning at 20% or less.",
    change: "Change the 20% threshold in alerts.js, or reduce loads and charge the battery.",
  },
  "fuel-low": {
    trigger: "Generator fuel is 10% or less.",
    data: "Generator fuel percentage.",
    rule: "Warning at 10% fuel or less.",
    change: "Change the 10% threshold in alerts.js or refuel the generator.",
  },
  "propane-low": {
    trigger: "Propane is 15% or less.",
    data: "Propane percentage.",
    rule: "Warning at 15% or less.",
    change: "Change the 15% threshold in alerts.js or refill propane.",
  },
  "heat-no-propane": {
    trigger: "A zone called for heat while propane is 5% or less.",
    data: "Climate mode, inside and target temperature, and propane percentage.",
    rule: "Warn when heat is requested and propane is 5% or less.",
    change: "Change the 5% threshold in alerts.js, refill propane, or switch the zone off.",
  },
  "fresh-low": {
    trigger: "Fresh water is 15% or less.",
    data: "Fresh tank percentage.",
    rule: "Warning at 15% or less.",
    change: "Change the 15% threshold in alerts.js or refill the fresh tank.",
  },
  "grey-full": {
    trigger: "Grey tank is 85% or more.",
    data: "Grey tank percentage.",
    rule: "Warning at 85% or more.",
    change: "Change the 85% threshold in alerts.js or dump the grey tank safely.",
  },
  "black-full": {
    trigger: "Black tank is 85% or more.",
    data: "Black tank percentage.",
    rule: "Critical at 85% or more.",
    change: "Change the 85% threshold in alerts.js or dump the black tank safely.",
  },
  "shore-lost": {
    trigger: "Hub is in shore mode with no shore feed.",
    data: "Power mode and shore connection state.",
    rule: "Critical when mode is shore and shore power is not active.",
    change: "Reconnect shore power or choose another mode on purpose.",
  },
  "generator-inhibited": {
    trigger: "Generator is on while shore power is connected.",
    data: "Generator state and shore connection state.",
    rule: "Warning when the generator is requested on shore power.",
    change: "Disconnect shore power before starting the generator.",
  },
  "security-alarm": {
    trigger: "Hub alarm is on or a monitored security zone is active.",
    data: "Alarm flag and entry, interior, and storage zone state.",
    rule: "Critical whenever the alarm or an intrusion flag is active.",
    change: "Check the rig, disarm on purpose, or change the arm mode.",
  },
  "door-open-armed": {
    trigger: "Entry door is open while security is armed.",
    data: "Arm mode and entry door state.",
    rule: "Critical when armed and the door is open.",
    change: "Close the door or disarm. Edit the rule in alerts.js if needed.",
  },
  "primary-link-offline": {
    trigger: "The selected primary link reports offline.",
    data: "Primary link choice and link online states.",
    rule: "Warning when the primary link is offline.",
    change: "Choose a backup link or restore the primary link.",
  },
  "comms-offline": {
    trigger: "No communication link reports online.",
    data: "Online state of all configured links.",
    rule: "Critical when every link is offline.",
    change: "Restore any link. Radio may still work; check Meshtastic separately.",
  },
  "no-ac-power": {
    trigger: "Inverter is off and no shore or generator feed is active.",
    data: "Inverter, shore, generator, and battery state.",
    rule: "Warning when AC is unavailable while the battery has charge.",
    change: "Turn the inverter on, connect shore power, or change the rule in alerts.js.",
  },
  "heater-dry": {
    trigger: "Water heater is on with no open fresh or city water supply.",
    data: "Water heater state and fresh/city valve state.",
    rule: "Critical when the heater is on without supply.",
    change: "Turn the heater off and restore a safe water supply first.",
  },
  "water-shutoff": {
    trigger: "Emergency water shutoff is active.",
    data: "Water shutoff state.",
    rule: "Warning while the shutoff is active.",
    change: "Check for leaks, then restore the pump and valves on purpose.",
  },
  "water-leak-pump": {
    trigger: "Water leak is active while the pump is running.",
    data: "Leak sensor state and pump state.",
    rule: "Critical when a leak is active and the pump is on.",
    change: "Use the emergency water shutoff and find the leak.",
  },
  "generator-dry": {
    trigger: "Generator is on with 0% fuel.",
    data: "Generator fuel percentage and on/off state.",
    rule: "Critical when fuel is empty and the generator is on.",
    change: "Turn the generator off and refuel.",
  },
  "safety-offline": {
    trigger: "No smoke, CO, propane, or water-leak sensor is reporting.",
    data: "Connected state of the four safety sensors.",
    rule: "Warning when zero safety sensors are connected.",
    change: "Connect the sensors or adapter. Keep working smoke and CO alarms in the RV.",
  },
  "safety-partial": {
    trigger: "Some safety sensors are not reporting.",
    data: "Connected state of the four safety sensors.",
    rule: "Warning when fewer than all four are connected.",
    change: "Connect the missing sensors, or edit the rule in alerts.js if your setup has fewer.",
  },
  "smoke-alarm": {
    trigger: "Smoke sensor reported an alarm.",
    data: "Smoke sensor alarm state.",
    rule: "Critical immediately on a smoke alarm.",
    change: "Evacuate and call emergency services. Do not disable this rule.",
  },
  "co-alarm": {
    trigger: "Carbon monoxide sensor reported an alarm.",
    data: "CO sensor alarm state.",
    rule: "Critical immediately on a CO alarm.",
    change: "Move to fresh air and call emergency services. Do not disable this rule.",
  },
  "propane-alarm": {
    trigger: "Propane leak sensor reported a leak.",
    data: "Propane leak sensor state.",
    rule: "Critical immediately on a propane leak.",
    change: "Shut off propane, ventilate, and keep ignition sources away. Do not disable this rule.",
  },
  "water-leak": {
    trigger: "Water leak sensor reported a leak.",
    data: "Water leak sensor state.",
    rule: "Critical immediately on a water leak.",
    change: "Turn off the pump and find the leak.",
  },
  "battery-hot": {
    trigger: "Battery temperature reached 120 F or more.",
    data: "Battery temperature in Fahrenheit.",
    rule: "Critical at 120 F or more; warning at 110 F or more.",
    change: "Stop charging and inspect the battery bank with a qualified person.",
  },
  "battery-warm": {
    trigger: "Battery temperature is 110 F to below 120 F.",
    data: "Battery temperature in Fahrenheit.",
    rule: "Warning at 110 F or more.",
    change: "Reduce charging or improve ventilation. Follow the battery maker's limits.",
  },
  "tire-critical": {
    trigger: "Lowest tire pressure is below 40 PSI.",
    data: "All tire pressure readings.",
    rule: "Critical below 40 PSI; warning below 55 PSI.",
    change: "Stop and inspect before travel. Follow the tire maker's rating.",
  },
  "tire-low": {
    trigger: "Lowest tire pressure is 40 to below 55 PSI.",
    data: "All tire pressure readings.",
    rule: "Warning below 55 PSI.",
    change: "Check and inflate tires. Follow the tire maker's rating.",
  },
  "jacks-brake": {
    trigger: "Leveling jacks are extended with the parking brake off.",
    data: "Jack position and parking brake state.",
    rule: "Critical when jacks are extended without the parking brake.",
    change: "Set the parking brake or retract the jacks. Do not soften this interlock.",
  },
  "slide-brake": {
    trigger: "Slide-out is extended with the parking brake off.",
    data: "Slide-out position and parking brake state.",
    rule: "Critical when the slide-out is extended without the parking brake.",
    change: "Set the parking brake or retract the slide-out. Do not soften this interlock.",
  },
  "chassis-fuel-low": {
    trigger: "Chassis fuel is 10% or less.",
    data: "Chassis fuel percentage.",
    rule: "Warning at 10% or less.",
    change: "Refuel before travel or change the 10% threshold in alerts.js.",
  },
  "engine-hot": {
    trigger: "Engine temperature reached 230 F or more.",
    data: "Engine temperature in Fahrenheit.",
    rule: "Critical at 230 F or more.",
    change: "Stop safely and inspect cooling. Follow the vehicle maker's limits.",
  },
  "load-shed": {
    trigger: "Battery is at 20% or less with load shedding on, or load is above available supply.",
    data: "Battery percentage, load shedding setting, climate and outlet load, and supply limit.",
    rule: "Shed lower-priority climate zones and AC outlets; keep life-safety loads on their own supply.",
    change: "Turn off load shedding, reduce loads, add power, or edit shedForCapacity in rv-hub/js/model/alerts.js.",
  },
};

function explainAlert(key, severity, detail) {
  const base = EXPLANATIONS[key];
  const safety = severity === "critical"
    ? " Call local emergency services if anyone is in danger. The hub is not a substitute for working safety alarms."
    : "";
  if (!base) {
    return {
      trigger: detail || "The hub reported this condition.",
      data: "The fields reported with this alert. No extra data is claimed for this key.",
      rule: "No specific rule is documented for this alert key.",
      change: "Edit the rule in rv-hub/js/model/alerts.js, or change the hub setting that feeds it.",
      safety,
    };
  }
  return {
    trigger: detail ? `${base.trigger} Hub reading: ${detail}` : base.trigger,
    data: base.data,
    rule: base.rule,
    change: base.change,
    safety,
  };
}

function sourceFor(derived) {
  if (derived.shoreActive) return "Shore";
  if (derived.generatorActive) return "Generator";
  if (derived.alternatorW > 0) return "Alternator";
  if (derived.solarW >= derived.loadW && derived.loadW > 0) return "Solar";
  return derived.batteryAlive ? "Battery" : "No power";
}

function derivedAlerts(state, derived) {
  const alerts = [];
  const add = (key, severity, title, detail) =>
    alerts.push({
      key,
      severity,
      title,
      detail,
      explanation: explainAlert(key, severity, detail),
    });

  if (derived.batteryPct <= 10) {
    add(
      "battery-critical",
      "critical",
      "Battery critically low",
      `${round(derived.batteryPct)}% remaining. Shed loads or start a source.`,
    );
  } else if (derived.batteryPct <= 20) {
    add(
      "battery-low",
      "warning",
      "Battery low",
      `${round(derived.batteryPct)}% remaining.`,
    );
  }
  if (state.power.fuelPct <= 10) {
    add(
      "fuel-low",
      "warning",
      "Generator fuel low",
      `${round(state.power.fuelPct)}% remaining.`,
    );
  }
  if (state.propanePct <= 15) {
    add(
      "propane-low",
      "warning",
      "Propane low",
      `${round(state.propanePct)}% remaining.`,
    );
  }
  const wantsHeat = CLIMATE_ZONE_KEYS.some((key) => {
    const zone = state.climate.zones[key];
    return (
      zone.mode === "heat" ||
      (zone.mode === "auto" && zone.insideF < zone.targetF - 0.5)
    );
  });
  if (wantsHeat && state.propanePct <= 5) {
    add(
      "heat-no-propane",
      "warning",
      "Heating unavailable",
      "A zone is calling for heat, but propane is too low to run the furnace.",
    );
  }
  if (state.water.freshPct <= 15) {
    add(
      "fresh-low",
      "warning",
      "Fresh water low",
      `${round(state.water.freshPct)}% remaining.`,
    );
  }
  if (state.water.greyPct >= 85) {
    add(
      "grey-full",
      "warning",
      "Grey tank nearly full",
      `${round(state.water.greyPct)}% full.`,
    );
  }
  if (state.water.blackPct >= 85) {
    add(
      "black-full",
      "critical",
      "Black tank nearly full",
      `${round(state.water.blackPct)}% full. Stop using the toilet and dump safely.`,
    );
  }
  if (state.mode === "shore" && !derived.shoreActive) {
    add(
      "shore-lost",
      "critical",
      "Shore power lost",
      "The hub is on shore mode but no shore feed is present.",
    );
  }
  if (state.power.generatorOn && state.power.shoreConnected && !derived.generatorActive) {
    add(
      "generator-inhibited",
      "warning",
      "Generator inhibited",
      "Shore power is connected. Disconnect it before starting the generator.",
    );
  }
  if (state.security.alarm || derived.intrusion) {
    add(
      "security-alarm",
      "critical",
      "Security alarm",
      "A monitored entry, interior or storage sensor is active. Check the rig.",
    );
  }
  if (state.security.armed !== "disarmed" && state.security.door === "open" && !state.security.alarm) {
    add(
      "door-open-armed",
      "critical",
      "Door open while armed",
      "Secure the entry or disarm the system.",
    );
  }
  const primary = state.comms.links[state.comms.primary];
  if (primary && !primary.online) {
    add(
      "primary-link-offline",
      "warning",
      "Primary link offline",
      `${LINK_LABELS[state.comms.primary]} is offline. Choose a backup link.`,
    );
  }
  if (!LINK_KEYS.some((key) => state.comms.links[key].online)) {
    add(
      "comms-offline",
      "critical",
      "All communications offline",
      "No data link is available. Radio may still be usable.",
    );
  }
  if (!derived.acAvailable && state.power.batteryPct > 0) {
    add(
      "no-ac-power",
      "warning",
      "No AC power",
      "Inverter is off and no shore or generator feed is active.",
    );
  }
  if (state.water.heaterOn && !waterSupply(state).available) {
    add(
      "heater-dry",
      "critical",
      "Water heater has no water",
      "The heater is on with no open fresh or city supply. Turn it off.",
    );
  }
  if (state.water.shutoff) {
    add(
      "water-shutoff",
      "warning",
      "Emergency water shutoff active",
      "The pump and tank valves are closed. Restore them deliberately after checking for leaks.",
    );
  }
  if (state.safety.waterLeak && state.water.pumpOn) {
    add(
      "water-leak-pump",
      "critical",
      "Water leak while pump is running",
      "Use the emergency water shutoff and locate the leak.",
    );
  }
  if (state.power.fuelPct <= 0 && state.power.generatorOn) {
    add(
      "generator-dry",
      "critical",
      "Generator out of fuel",
      "The generator is requested but has no fuel.",
    );
  }
  const connectedSensors = SAFETY_SENSOR_KEYS.filter(
    (key) => state.safety.connected[key],
  );
  if (connectedSensors.length === 0) {
    add(
      "safety-offline",
      "warning",
      "Safety sensors not connected",
      "The hub cannot report smoke, CO, propane or water-leak status without a sensor feed.",
    );
  } else if (connectedSensors.length < SAFETY_SENSOR_KEYS.length) {
    add(
      "safety-partial",
      "warning",
      "Safety sensors partially connected",
      `${connectedSensors.length} of ${SAFETY_SENSOR_KEYS.length} safety sensors are reporting.`,
    );
  }
  for (const [sensor, key, title, detail] of SAFETY_ALARMS) {
    if (state.safety[sensor]) add(key, "critical", title, detail);
  }
  if (state.power.batteryTempF >= 120) {
    add(
      "battery-hot",
      "critical",
      "Battery temperature high",
      `${Math.round(state.power.batteryTempF)} F. Stop charging and inspect the bank.`,
    );
  } else if (state.power.batteryTempF >= 110) {
    add(
      "battery-warm",
      "warning",
      "Battery temperature elevated",
      `${Math.round(state.power.batteryTempF)} F.`,
    );
  }
  const lowestTire = Math.min(...Object.values(state.coach.tires));
  if (lowestTire < 40) {
    add(
      "tire-critical",
      "critical",
      "Tire pressure critically low",
      `Lowest tire is ${Math.round(lowestTire)} PSI. Stop and inspect before travel.`,
    );
  } else if (lowestTire < 55) {
    add(
      "tire-low",
      "warning",
      "Tire pressure low",
      `Lowest tire is ${Math.round(lowestTire)} PSI.`,
    );
  }
  if (state.coach.jacks === "extended" && !state.coach.parkingBrake) {
    add(
      "jacks-brake",
      "critical",
      "Jacks extended with parking brake off",
      "Set the parking brake before moving or retract the jacks.",
    );
  }
  if (state.coach.slideOut === "out" && !state.coach.parkingBrake) {
    add(
      "slide-brake",
      "critical",
      "Slide-out extended with parking brake off",
      "Set the parking brake before moving or retract the slide.",
    );
  }
  if (state.vehicle.chassisFuelPct <= 10) {
    add(
      "chassis-fuel-low",
      "warning",
      "Chassis fuel low",
      `${round(state.vehicle.chassisFuelPct)}% remaining. Refuel before travel.`,
    );
  }
  if (state.vehicle.engineTempF >= 230) {
    add(
      "engine-hot",
      "critical",
      "Engine temperature high",
      `${Math.round(state.vehicle.engineTempF)} F. Stop safely and inspect cooling.`,
    );
  }
  if (derived.shedLoads.length) {
    add(
      "load-shed",
      "warning",
      "Load shedding active",
      `${derived.shedLoads.join(", ")} shed ${loadShedReason(state)}.`,
    );
  }

  const order = { critical: 0, warning: 1, info: 2 };
  return alerts.sort((a, b) => order[a.severity] - order[b.severity]);
}

export function derive(state) {
  const power = state.power;
  const shoreActive =
    Boolean(power.shoreConnected) && state.mode !== "generator";
  const generatorActive =
    Boolean(power.generatorOn) && !shoreActive && power.fuelPct > 0;
  const externalW = shoreActive
    ? power.shoreLimitW
    : generatorActive
      ? power.generatorW
      : 0;
  const batteryAlive = power.batteryPct > 0.5;
  const inverterActive = Boolean(power.inverterOn) && batteryAlive;
  const acAvailable = externalW > 0 || inverterActive;
  const hvac = hvacFor(state, acAvailable);
  const deviceLoadW =
    (state.devices.cabinLights ? 18 : 0) +
    (state.devices.porchLight ? 8 : 0) +
    (state.devices.ventFan ? 25 : 0) +
    (state.devices.awning ? 15 : 0);
  let baseLoadW = batteryAlive || externalW > 0 ? 95 + deviceLoadW : 0;
  let acLoadW = acAvailable ? 155 : 0;
  let hvacW = hvac.anyActive ? hvac.totalW : 0;
  let loadW = baseLoadW + acLoadW + hvacW;
  const supplyLimit = externalW + (inverterActive ? power.inverterLimitW : 0);
  const shedLoads = [];
  if (
    power.loadShedding &&
    (power.batteryPct <= 20 || loadW > supplyLimit)
  ) {
    const shed = shedForCapacity({
      hvac,
      batteryPct: power.batteryPct,
      loadW,
      baseLoadW,
      acLoadW,
      hvacW,
      supplyLimit,
      shedLoads,
    });
    hvacW = shed.hvacW;
    acLoadW = shed.acLoadW;
    loadW = shed.loadW;
    hvac.shedZones = shed.shedZones;
    summarizeHvac(hvac, state);
  }

  // A depleted battery cannot carry the inverter. The remaining external
  // source powers only what it can; the hub reports the shed load rather than
  // pretending the battery supplied it.
  if (!batteryAlive && externalW > 0) loadW = Math.min(loadW, externalW);
  if (!batteryAlive && externalW === 0) loadW = 0;
  const requestedW = baseLoadW + acLoadW + hvacW;
  if (loadW < requestedW && requestedW > 0) {
    const scale = loadW / requestedW;
    baseLoadW *= scale;
    acLoadW *= scale;
    hvacW *= scale;
  }
  const loadBreakdown = {
    baseW: baseLoadW,
    climateW: hvacW,
    outletsW: acLoadW,
  };

  const solarW = Math.min(power.solarW, power.solarMaxW);
  const alternatorW = state.vehicle.engineOn
    ? Math.max(0, state.vehicle.alternatorW || 800)
    : 0;
  const renewableW = solarW + alternatorW;
  const chargeW = power.batteryPct >= power.chargeLimitPct
    ? 0
    : Math.min(
        power.maxChargeW,
        Math.max(0, externalW + renewableW - loadW) * 0.9,
      );
  const drainW =
    batteryAlive || externalW > 0
      ? Math.max(0, loadW - externalW - renewableW)
      : 0;
  const netW = chargeW - drainW;
  const batteryKwh = (power.batteryPct / 100) * power.batteryKwh;
  const runtimeHours = drainW > 0 ? batteryKwh / (drainW / 1000) : null;
  const source = sourceFor({
    shoreActive,
    generatorActive,
    alternatorW,
    solarW,
    loadW,
    batteryAlive,
  });
  const onlineLinks = LINK_KEYS.filter((key) => state.comms.links[key].online);
  const primaryLink = state.comms.links[state.comms.primary];
  const intrusion = intrusionFor(state);

  const derived = {
    shoreActive,
    generatorActive,
    externalW,
    batteryAlive,
    inverterActive,
    acAvailable,
    hvac,
    loadW,
    loadBreakdown,
    deviceLoadW,
    shedLoads,
    solarW,
    alternatorW,
    chargeW,
    drainW,
    netW,
    batteryKwh,
    runtimeHours,
    source,
    batteryPct: power.batteryPct,
    primaryOnline: primaryLink ? primaryLink.online : false,
    onlineLinks,
    intrusion,
  };
  derived.alerts = derivedAlerts(state, derived);
  return derived;
}

export function syncAlerts(state, now = Date.now()) {
  const alerts = derive(state).alerts;
  const previous = new Map(state.alerts.map((alert) => [alert.key, alert]));
  const currentKeys = new Set(alerts.map((alert) => alert.key));
  for (const alert of alerts) {
    if (!previous.has(alert.key)) {
      logEvent(state, alert.severity, alert.title, now);
    }
  }
  for (const alert of previous.values()) {
    if (!currentKeys.has(alert.key)) {
      logEvent(state, "info", `Cleared: ${alert.title}`, now);
    }
  }
  state.alerts = alerts;
  return state;
}

export function setAlarm(state, now) {
  const intrusion = intrusionFor(state);
  if (!intrusion) return state;
  if (!state.security.alarm) {
    state.security.alarm = true;
    state.security.siren = true;
    logEvent(
      state,
      "critical",
      "Security alarm: a monitored entry, interior or storage sensor is active.",
      now,
    );
  }
  return state;
}
