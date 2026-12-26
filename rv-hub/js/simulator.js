// Sensor simulator for RV Hub demos and teaching with zero hardware.
//
// Every value produced here is fake and labelled SIMULATED. The server refuses
// to apply a scenario while a real hardware adapter is active, and simulated
// state and history are marked so they can never be mixed with real records.

import { copy, iso, logEvent } from "./model/core.js";
import { normalizeState } from "./state.js";

export const SIMULATED_LABEL = "SIMULATED";

export const SIMULATOR_SCENARIOS = Object.freeze([
  {
    id: "typical-day",
    label: "Typical day",
    teaches: "A normal boondocking afternoon: solar covers the load and tanks are partly full.",
    outsideF: 68,
    zones: { cabin: 72, bedroom: 69, garage: 65 },
    power: {
      batteryPct: 74,
      solarW: 520,
      batteryTempF: 78,
      fuelPct: 68,
      inverterOn: true,
      shoreConnected: false,
      generatorOn: false,
    },
    water: { freshPct: 68, greyPct: 22, blackPct: 18 },
    security: { armed: "disarmed", door: "closed", motion: false, storageOpen: false },
    propanePct: 61,
  },
  {
    id: "low-battery",
    label: "Low battery",
    teaches: "A low battery with weak solar. Watch load shedding and the low-battery alerts.",
    outsideF: 42,
    zones: { cabin: 61, bedroom: 58, garage: 48 },
    power: {
      batteryPct: 14,
      solarW: 90,
      batteryTempF: 64,
      fuelPct: 41,
      inverterOn: true,
      shoreConnected: false,
      generatorOn: false,
    },
    water: { freshPct: 41, greyPct: 55, blackPct: 35 },
    security: { armed: "disarmed", door: "closed", motion: false, storageOpen: false },
    propanePct: 28,
  },
  {
    id: "tanks-full",
    label: "Tanks full",
    teaches: "Full waste tanks and high water use. Watch the tank alerts and dump controls.",
    outsideF: 84,
    zones: { cabin: 76, bedroom: 74, garage: 70 },
    power: {
      batteryPct: 88,
      solarW: 640,
      batteryTempF: 86,
      fuelPct: 80,
      inverterOn: true,
      shoreConnected: false,
      generatorOn: false,
    },
    water: { freshPct: 92, greyPct: 88, blackPct: 82 },
    security: { armed: "disarmed", door: "closed", motion: false, storageOpen: false },
    propanePct: 74,
  },
  {
    id: "night-motion",
    label: "Night motion",
    teaches: "Night security mode with the interior motion sensor active. Alerts are simulated.",
    outsideF: 48,
    zones: { cabin: 66, bedroom: 63, garage: 54 },
    power: {
      batteryPct: 62,
      solarW: 0,
      batteryTempF: 68,
      fuelPct: 60,
      inverterOn: true,
      shoreConnected: false,
      generatorOn: false,
    },
    water: { freshPct: 58, greyPct: 31, blackPct: 24 },
    security: { armed: "night", door: "closed", motion: true, storageOpen: false },
    propanePct: 52,
  },
  {
    id: "cold-night",
    label: "Cold night",
    teaches: "A cold night with the heater running. Watch propane use and cabin temperature.",
    outsideF: 22,
    zones: { cabin: 58, bedroom: 55, garage: 40 },
    power: {
      batteryPct: 55,
      solarW: 0,
      batteryTempF: 58,
      fuelPct: 55,
      inverterOn: true,
      shoreConnected: false,
      generatorOn: false,
    },
    water: { freshPct: 64, greyPct: 26, blackPct: 20 },
    security: { armed: "disarmed", door: "closed", motion: false, storageOpen: false },
    propanePct: 44,
  },
]);

export function listScenarios() {
  return SIMULATOR_SCENARIOS.map((scenario) => ({
    id: scenario.id,
    label: scenario.label,
    teaches: scenario.teaches,
    simulated: true,
  }));
}

export function scenarioById(id) {
  return SIMULATOR_SCENARIOS.find((scenario) => scenario.id === id) || null;
}

export function applyScenario(input, id, now = Date.now()) {
  const scenario = scenarioById(String(id || ""));
  if (!scenario) throw new Error("unknown simulator scenario");
  const state = copy(input);
  state.updatedAt = iso(now);
  state.simulated = true;
  state.power = { ...state.power, ...scenario.power };
  state.water = { ...state.water, ...scenario.water };
  state.security = {
    ...state.security,
    ...scenario.security,
    zones: { ...state.security.zones },
  };
  state.climate = {
    ...state.climate,
    outsideF: scenario.outsideF,
    humidityReported: false,
    zones: {
      ...state.climate.zones,
      ...Object.fromEntries(
        Object.entries(scenario.zones).map(([key, insideF]) => [
          key,
          { ...state.climate.zones[key], insideF },
        ]),
      ),
    },
  };
  state.propanePct = scenario.propanePct;
  logEvent(
    state,
    "info",
    `${SIMULATED_LABEL} scenario loaded: ${scenario.label}. This is fake data for demo and teaching.`,
    now,
  );
  const next = normalizeState(state, now);
  next.simulated = true;
  return next;
}
