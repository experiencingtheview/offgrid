import {
  CLIMATE_ZONE_KEYS,
  clamp,
  copy,
  iso,
  logEvent,
  refreshSafety,
  round,
  waterSupply,
} from "./core.js";
import { derive, setAlarm, syncAlerts } from "./alerts.js";

function clampBattery(state, now) {
  const pct = state.power.batteryPct;
  if (pct <= 0.5 && state.power.inverterOn) {
    state.power.batteryPct = 0;
    state.power.inverterOn = false;
    logEvent(
      state,
      "critical",
      "Battery depleted; inverter shut down.",
      now,
    );
  }
}

export function tick(input, now = Date.now()) {
  const state = copy(input);
  refreshSafety(state, now);
  const previous = Date.parse(state.updatedAt);
  const dtSec = Number.isFinite(previous)
    ? clamp((now - previous) / 1000, 0, 60)
    : 0;
  state.updatedAt = iso(now);
  if (dtSec <= 0) return syncAlerts(state, now);

  let derived = derive(state);
  const fuel = state.power.fuelPct;
  if (
    state.mode === "auto" &&
    !derived.shoreActive &&
    state.power.batteryPct <= 20 &&
    fuel > 10 &&
    !state.power.generatorOn
  ) {
    state.power.generatorOn = true;
    logEvent(state, "info", "Auto-start: generator started for low battery.", now);
  }

  if (state.power.generatorOn) {
    const stop =
      fuel <= 0 ||
      (state.mode === "auto" && state.power.batteryPct >= 65) ||
      (state.mode === "shore" && derived.shoreActive);
    if (stop) {
      state.power.generatorOn = false;
      logEvent(state, "info", "Generator stopped.", now);
    }
  }

  derived = derive(state);
  const hours = dtSec / 3600;
  const deltaPct =
    (derived.netW * hours) / (state.power.batteryKwh * 1000) * 100;
  state.power.batteryPct = clamp(state.power.batteryPct + deltaPct, 0, 100);
  clampBattery(state, now);

  if (derived.generatorActive) {
    state.power.fuelPct = clamp(
      state.power.fuelPct -
        (0.55 * hours) / state.power.fuelCapacityGal * 100,
      0,
      100,
    );
    if (state.power.fuelPct <= 0 && state.power.generatorOn) {
      state.power.generatorOn = false;
      logEvent(state, "critical", "Generator ran out of fuel.", now);
    }
  }

  if (state.vehicle.engineOn) {
    state.vehicle.hours = round(state.vehicle.hours + hours, 2);
    state.vehicle.engineTempF = round(
      Math.min(240, state.vehicle.engineTempF + 12 * hours),
      1,
    );
    state.vehicle.chassisFuelPct = clamp(
      state.vehicle.chassisFuelPct -
        (0.35 * hours) / state.vehicle.fuelCapacityGal * 100,
      0,
      100,
    );
    state.vehicle.batteryV = 13.9;
    if (state.vehicle.chassisFuelPct <= 0) {
      state.vehicle.engineOn = false;
      logEvent(state, "critical", "Vehicle engine stopped: chassis fuel empty.", now);
    }
  } else {
    state.vehicle.engineTempF = round(
      Math.max(
        state.climate.outsideF,
        state.vehicle.engineTempF - 4 * hours,
      ),
      1,
    );
    state.vehicle.batteryV = 12.6;
  }

  const water = waterSupply(state);
  if (water.available && (state.water.valves.city || state.water.pumpOn)) {
    const usedGal = 0.18 * hours;
    if (!state.water.valves.city) {
      state.water.freshPct = round(
        clamp(state.water.freshPct - (usedGal / state.water.freshGal) * 100, 0, 100),
        2,
      );
    }
    state.water.greyPct = round(
      clamp(state.water.greyPct + (usedGal / state.water.greyGal) * 100, 0, 100),
      2,
    );
  }

  let propaneUse = 0;
  if (state.water.heaterOn) propaneUse += 0.06 * hours;
  const heatingZones = derived.hvac.activeZones.filter(
    (key) => derived.hvac.zones[key].running === "heating",
  );
  if (heatingZones.length) propaneUse += 0.12 * hours * heatingZones.length;
  if (propaneUse > 0) {
    state.propanePct = clamp(state.propanePct - propaneUse, 0, 100);
    if (state.propanePct <= 0 && state.water.heaterOn) {
      state.water.heaterOn = false;
      logEvent(state, "warning", "Water heater stopped: propane empty.", now);
    }
  }

  if (state.water.heaterOn && !waterSupply(state).available) {
    state.water.heaterOn = false;
    logEvent(state, "critical", "Water heater stopped: no open water supply.", now);
  }

  for (const key of CLIMATE_ZONE_KEYS) {
    const zone = state.climate.zones[key];
    const zoneHvac = derived.hvac.zones[key];
    if (zoneHvac.active) {
      const delta = zone.targetF - zone.insideF;
      if (zoneHvac.running === "fan") {
        zone.insideF += (state.climate.outsideF - zone.insideF) * 0.002 * dtSec;
      } else {
        zone.insideF += Math.sign(delta) * Math.min(Math.abs(delta), 0.02 * dtSec);
      }
    } else {
      zone.insideF += (state.climate.outsideF - zone.insideF) * 0.0008 * dtSec;
    }
    zone.insideF = round(clamp(zone.insideF, -20, 120), 1);
    const outsideHumidity = Number.isFinite(state.climate.outsideHumidity)
      ? state.climate.outsideHumidity
      : 46;
    if (!Number.isFinite(zone.humidity)) {
      zone.humidity = outsideHumidity;
    }
    if (!state.climate.humidityReported) {
      // A rough estimate; this is not a model of a real HVAC or dehumidifier.
      zone.humidity += (outsideHumidity - zone.humidity) * 0.0008 * dtSec;
    }
    zone.humidity = round(clamp(zone.humidity, 0, 100), 1);
  }

  setAlarm(state, now);
  return syncAlerts(state, now);
}
