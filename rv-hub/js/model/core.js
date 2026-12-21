// RV Hub's control model. This module is intentionally DOM-free so the same
// rules run in the browser demo, the local server, and tests.
//
// The current telemetry is simulated. A real installation must replace the
// tick/telemetry boundary with a hardware adapter and enforce the same interlocks
// server-side. The UI never talks to relays directly.

export const STATE_VERSION = 2;
export const MODES = ["auto", "shore", "boondock", "generator"];
export const SECURITY_MODES = ["disarmed", "perimeter", "night"];
export const CLIMATE_MODES = ["auto", "heat", "cool", "fan", "off"];
export const CLIMATE_ZONE_KEYS = ["cabin", "bedroom", "garage"];
export const CLIMATE_ZONE_LABELS = {
  cabin: "Living area",
  bedroom: "Bedroom",
  garage: "Garage",
};
export const LINK_KEYS = ["starlink", "cellular", "wifi", "radio"];
export const SECURITY_ZONE_KEYS = ["entry", "interior", "storage"];
export const SECURITY_ZONE_LABELS = {
  entry: "Entry",
  interior: "Interior",
  storage: "Storage",
};
export const WATER_VALVE_KEYS = ["fresh", "city", "grey", "black"];
export const WATER_VALVE_LABELS = {
  fresh: "Fresh",
  city: "City",
  grey: "Grey",
  black: "Black",
};
export const DEVICE_KEYS = ["cabinLights", "porchLight", "ventFan", "awning"];
export const SETTING_FIELDS = [
  { key: "batteryKwh", group: "power", type: "number", min: 2, max: 40 },
  { key: "freshGal", group: "water", type: "number", min: 5, max: 100 },
  { key: "greyGal", group: "water", type: "number", min: 5, max: 100 },
  { key: "blackGal", group: "water", type: "number", min: 5, max: 100 },
  { key: "fuelCapacityGal", group: "power", type: "number", min: 2, max: 100 },
  { key: "solarMaxW", group: "power", type: "number", min: 0, max: 5000 },
  { key: "shoreLimitW", group: "power", type: "number", min: 500, max: 6000 },
  { key: "chargeLimitPct", group: "power", type: "number", min: 50, max: 100 },
  { key: "maxChargeW", group: "power", type: "number", min: 100, max: 5000 },
  { key: "inverterLimitW", group: "power", type: "number", min: 500, max: 6000 },
  { key: "loadShedding", group: "power", type: "boolean" },
];
export const SAFETY_SENSOR_KEYS = ["smoke", "co", "propaneLeak", "waterLeak"];
// Stable audit codes for blocked controls, server-side command refusals and
// audit actions.
export const BLOCKED_CODES = Object.freeze({
  generator: "generator-blocked",
  inverter: "inverter-blocked",
  pump: "water-pump-blocked",
  waterHeater: "water-heater-blocked",
  valve: "valve-blocked",
  engine: "engine-start-blocked",
  parkingBrake: "parking-brake-blocked",
  jacks: "jacks-blocked",
  slideOut: "slide-out-blocked",
  dump: "dump-blocked",
  security: "security-arm-blocked",
  draft: "draft-blocked",
  telemetryStale: "command-blocked-stale",
  telemetryIncomplete: "command-blocked-incomplete",
  confirmation: "command-blocked-confirmation",
  adapter: "command-failed-adapter",
  eventsCleared: "events-cleared",
});
const BLOCKED_CODE_VALUES = new Set(Object.values(BLOCKED_CODES));
export const SAFETY_STALE_MS = 2 * 60 * 1000;
export const TELEMETRY_GROUP_KEYS = [
  "power",
  "water",
  "climate",
  "security",
  "safety",
  "coach",
  "vehicle",
  "comms",
  "propane",
];
export const TELEMETRY_GROUP_LABELS = {
  power: "Power",
  water: "Water",
  climate: "Climate",
  security: "Security",
  safety: "Safety",
  coach: "Coach",
  vehicle: "Vehicle",
  comms: "Communications",
  propane: "Propane",
};
export const LINK_LABELS = {
  starlink: "Starlink",
  cellular: "LTE",
  wifi: "Camp Wi-Fi",
  radio: "VHF radio",
};

export const ACTION_TYPES = new Set([
  "setMode",
  "toggleShore",
  "toggleGenerator",
  "toggleInverter",
  "togglePump",
  "toggleWaterHeater",
  "setWaterValve",
  "setWaterShutoff",
  "toggleDevice",
  "setJacks",
  "setSlideOut",
  "setEngine",
  "setParkingBrake",
  "setSafetySensor",
  "setClimateMode",
  "setClimateZone",
  "setClimatePriority",
  "adjustTarget",
  "setTarget",
  "setSecurityMode",
  "setSecurityZone",
  "toggleLock",
  "silenceSiren",
  "setPrimaryLink",
  "checkIn",
  "queueMessage",
  "deleteMessage",
  "dumpTank",
  "setSensor",
  "clearEvents",
  "updateSettings",
  "reset",
]);

// Actions that need an explicit confirmation phrase, keyed by action type.
// The server gate and the browser dispatch both read this map, so a phrase
// change lands in both places at once.
export const CONFIRMATIONS = Object.freeze({
  dumpTank: "DUMP TANK",
  setSensor: "TEST SENSOR",
  setSafetySensor: "TEST SAFETY",
  setJacks: "MOVE JACKS",
  setSlideOut: "MOVE SLIDE",
  setParkingBrake: "PARKING BRAKE",
  setWaterValve: "SET VALVE",
  setSecurityZone: "SECURITY ZONE",
  toggleGenerator: "GENERATOR",
  toggleLock: "LOCK TOGGLE",
  reset: "RESET",
  clearEvents: "CLEAR EVENTS",
});

// The phrase the server expects for an action, or null when the action needs
// no confirmation.
export function confirmationFor(action) {
  if (!isObject(action)) return null;
  if (action.type === "setSecurityMode" && action.mode === "disarmed") {
    return "DISARM";
  }
  if (action.type === "setMode" && action.mode === "generator") {
    return "GENERATOR MODE";
  }
  if (action.type === "setEngine" && action.on) return "START ENGINE";
  if (action.type === "setWaterShutoff" && action.on) return "SHUT WATER";
  return Object.hasOwn(CONFIRMATIONS, action.type)
    ? CONFIRMATIONS[action.type]
    : null;
}

export const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
export const isObject = (value) =>
  value !== null && typeof value === "object" && !Array.isArray(value);
export const copy = (value) => JSON.parse(JSON.stringify(value));
export const round = (value, places = 0) => {
  const factor = 10 ** places;
  return Math.round(value * factor) / factor;
};
export const asNumber = (value, fallback, min, max) => {
  const number = typeof value === "number" ? value : Number(value);
  return Number.isFinite(number) ? clamp(number, min, max) : fallback;
};
export const asBool = (value, fallback) =>
  typeof value === "boolean" ? value : fallback;
export const asEnum = (value, allowed, fallback) =>
  allowed.includes(value) ? value : fallback;
export const validTimestamp = (value) =>
  typeof value === "string" && !Number.isNaN(Date.parse(value)) ? value : null;

export function waterSupply(state) {
  const fresh = Boolean(
    state.water.valves.fresh &&
      state.water.freshPct > 5 &&
      state.water.pumpOn &&
      !state.water.shutoff,
  );
  const city = Boolean(state.water.valves.city && !state.water.shutoff);
  return { fresh, city, available: fresh || city };
}

export function climatePriorityOrder(state) {
  return [...CLIMATE_ZONE_KEYS].sort((a, b) => {
    const priority = state.climate.zones[a].priority - state.climate.zones[b].priority;
    return priority || CLIMATE_ZONE_KEYS.indexOf(a) - CLIMATE_ZONE_KEYS.indexOf(b);
  });
}

export function waterHeaterStartReason(state) {
  if (!waterSupply(state).available) return "no open water supply";
  if (state.propanePct <= 5) return "propane is too low";
  return null;
}

export function pumpStartReason(state) {
  if (state.water.pumpOn) return null;
  return state.water.shutoff ? "emergency water shutoff is active" : null;
}

export function valveOpenReason(state) {
  return state.water.shutoff ? "restore the emergency water shutoff first" : null;
}

export function tankDumpReason(state, tank) {
  if (!state.water.valves[tank]) return `${tank} valve is closed`;
  if (state.water[`${tank}Pct`] <= 0) return "tank is empty";
  return null;
}

export function inverterStartReason(state) {
  if (state.power.inverterOn) return null;
  if (state.power.batteryPct <= 5) return "battery is depleted";
  return null;
}

// One coach interlock vocabulary for commands and the disabled-button UI.
export function engineStartReason(state) {
  if (state.vehicle.chassisFuelPct <= 5) return "chassis fuel is too low";
  if (!state.coach.parkingBrake) return "set the parking brake first";
  if (state.coach.jacks === "extended") return "retract the leveling jacks first";
  if (state.coach.slideOut === "out") return "retract the slide-out first";
  return null;
}

export function coachExtendReason(state) {
  if (!state.coach.parkingBrake) return "set the parking brake first";
  if (state.vehicle.engineOn) return "stop the engine before extending";
  return null;
}

export function brakeReleaseReason(state) {
  if (state.coach.jacks === "extended") return "retract the jacks first";
  if (state.coach.slideOut === "out") return "retract the slide first";
  return null;
}

export function generatorStartReason(state) {
  if (state.power.generatorOn) return null;
  if (state.power.shoreConnected) return "disconnect shore power first";
  if (state.mode === "shore") return "switch to boondock or generator mode first";
  if (state.power.fuelPct <= 5) return "fuel is too low";
  return null;
}

export const iso = (now = Date.now()) => new Date(now).toISOString();

function defaultLinks() {
  return {
    starlink: { online: true, quality: 4, dataGb: 18.2 },
    cellular: { online: true, quality: 2, dataGb: 4.6 },
    wifi: { online: false, quality: 0, dataGb: 0 },
    radio: { online: true, quality: 3, dataGb: 0 },
  };
}

export function defaultState(now = Date.now()) {
  const at = iso(now);
  return {
    version: STATE_VERSION,
    simulated: true,
    updatedAt: at,
    mode: "auto",
    power: {
      batteryPct: 74,
      batteryKwh: 10,
      solarW: 520,
      solarMaxW: 800,
      shoreConnected: false,
      shoreLimitW: 3000,
      generatorOn: false,
      generatorW: 2800,
      fuelPct: 68,
      fuelCapacityGal: 24,
      inverterOn: true,
      batteryTempF: 78,
      chargeLimitPct: 80,
      maxChargeW: 900,
      inverterLimitW: 2000,
      loadShedding: true,
    },
    safety: {
      smoke: false,
      co: false,
      propaneLeak: false,
      waterLeak: false,
      connected: {
        smoke: false,
        co: false,
        propaneLeak: false,
        waterLeak: false,
      },
      lastSeen: {
        smoke: null,
        co: null,
        propaneLeak: null,
        waterLeak: null,
      },
    },
    coach: {
      parkingBrake: true,
      jacks: "retracted",
      slideOut: "in",
      tires: {
        frontLeft: 65,
        frontRight: 65,
        rearLeft: 65,
        rearRight: 65,
      },
    },
    vehicle: {
      engineOn: false,
      engineTempF: 118,
      alternatorW: 0,
      chassisFuelPct: 72,
      fuelCapacityGal: 30,
      odometerMi: 18420,
      batteryV: 12.6,
      hours: 0,
    },
    water: {
      freshPct: 66,
      greyPct: 24,
      blackPct: 31,
      freshGal: 40,
      greyGal: 30,
      blackGal: 20,
      pumpOn: true,
      heaterOn: false,
      shutoff: false,
      valves: {
        fresh: true,
        city: false,
        grey: true,
        black: true,
      },
    },
    propanePct: 61,
    climate: {
      outsideF: 57,
      outsideHumidity: 46,
      humidityReported: false,
      activeZone: "cabin",
      zones: {
        cabin: { insideF: 69, humidity: 51, targetF: 68, mode: "auto", priority: 1 },
        bedroom: { insideF: 66, humidity: 54, targetF: 65, mode: "off", priority: 2 },
        garage: { insideF: 57, humidity: 58, targetF: 60, mode: "off", priority: 3 },
      },
    },
    security: {
      armed: "disarmed",
      door: "closed",
      motion: false,
      storageOpen: false,
      locked: true,
      siren: false,
      alarm: false,
      zones: { entry: true, interior: true, storage: false },
    },
    comms: {
      primary: "starlink",
      links: defaultLinks(),
      checkins: [],
      outbox: [],
    },
    devices: {
      cabinLights: false,
      porchLight: false,
      ventFan: false,
      awning: false,
    },
    alerts: [],
    events: [
      {
        id: 1,
        at,
        severity: "info",
        message: "Hub started in simulated mode.",
      },
    ],
    nextEventId: 2,
  };
}

export function normaliseEvents(value, fallback, at) {
  if (!Array.isArray(value)) return fallback;
  return value
    .filter((event) => isObject(event) && typeof event.message === "string")
    .slice(0, 80)
    .map((event, index) => {
      const normalised = {
        id: Number.isSafeInteger(event.id) ? event.id : index + 1,
        at:
          typeof event.at === "string" && !Number.isNaN(Date.parse(event.at))
            ? event.at
            : at,
        severity: ["info", "warning", "critical"].includes(event.severity)
          ? event.severity
          : "info",
        message: event.message.slice(0, 240),
      };
      if (BLOCKED_CODE_VALUES.has(event.code)) normalised.code = event.code;
      return normalised;
    });
}

export function logEvent(state, severity, message, now, code = null) {
  const id = Number.isSafeInteger(state.nextEventId) ? state.nextEventId : 1;
  const event = { id, at: iso(now), severity, message };
  if (code) event.code = code;
  state.events.unshift(event);
  state.events = state.events.slice(0, 80);
  state.nextEventId = id + 1;
}

export function refreshSafety(state, now) {
  for (const key of SAFETY_SENSOR_KEYS) {
    const last = Date.parse(state.safety.lastSeen?.[key]);
    state.safety.connected[key] =
      Number.isFinite(last) && now >= last && now - last <= SAFETY_STALE_MS;
  }
}
