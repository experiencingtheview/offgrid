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
    alerts.push({ key, severity, title, detail });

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
