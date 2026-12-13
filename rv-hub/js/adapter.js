// Hardware boundary for RV Hub.
//
// The browser never talks to a controller. A server-side adapter reads a
// telemetry snapshot and writes allow-listed commands. The built-in adapter
// returns no telemetry, which keeps the simulator active.
//
// Implement this interface against the real controller:
//   { name, read(): Promise<TelemetrySnapshot|null>, write(action, state) }
// `write` receives the reduced next state before it is committed. The built-in
// HTTP adapter sends only the action on the wire unless `includeState` is set;
// an in-process adapter can always use the state argument.
//
// @typedef {object} HardwareAdapter
// @property {string} name Stable adapter name shown by /api/health.
// @property {boolean} [simulated] Only the built-in demo adapter sets this.
// @property {() => Promise<object|null>} read Read allow-listed readings.
// @property {(action: object, nextState: object) => Promise<void>} write Apply
//   a validated command. The hub has reduced it but has not committed it yet.
// @property {() => Promise<void>} [close] Release serial ports or sockets when
//   the hub shuts down.

import { normalizeState } from "./state.js";
import {
  CLIMATE_ZONE_KEYS,
  SAFETY_SENSOR_KEYS,
  defaultState,
} from "./model/core.js";

// Only readings and actuator feedback belong here. Settings, capacities,
// user modes and zone selections stay under the hub's control.
export const TELEMETRY_KEYS = {
  power: [
    "batteryPct",
    "solarW",
    "shoreConnected",
    "generatorOn",
    "generatorW",
    "fuelPct",
    "inverterOn",
    "batteryTempF",
  ],
  water: [
    "freshPct",
    "greyPct",
    "blackPct",
    "pumpOn",
    "heaterOn",
    "valves",
    "shutoff",
  ],
  climate: ["outsideF", "outsideHumidity", "zones"],
  security: ["door", "motion", "storageOpen"],
  safety: ["smoke", "co", "propaneLeak", "waterLeak"],
  coach: ["parkingBrake", "jacks", "slideOut", "tires"],
  vehicle: [
    "engineOn",
    "engineTempF",
    "alternatorW",
    "chassisFuelPct",
    "odometerMi",
    "batteryV",
    "hours",
  ],
  comms: ["links"],
};

// A few readings are top-level in the state model rather than nested in a
// subsystem. Keep them allow-listed too; an adapter must never be able to
// overwrite the event log or command state.
export const TELEMETRY_TOP_LEVEL = ["propanePct"];

const TELEMETRY_SAMPLE = defaultState(0);
const READING_ENUMS = {
  "security.door": ["closed", "open"],
  "coach.jacks": ["retracted", "extended"],
  "coach.slideOut": ["in", "out"],
};

export class AdapterError extends Error {
  constructor(message) {
    super(message);
    this.name = "AdapterError";
  }
}

const isObject = (value) =>
  value !== null && typeof value === "object" && !Array.isArray(value);
const clone = (value) => JSON.parse(JSON.stringify(value));
const isFiniteNumber = (value) =>
  typeof value === "number" && Number.isFinite(value);
const filteredReading = (value, sample) => {
  if (typeof sample === "number") return isFiniteNumber(value) ? value : undefined;
  if (typeof sample === "boolean") return typeof value === "boolean" ? value : undefined;
  if (typeof sample === "string") {
    return typeof value === "string" && value.length > 0 ? value : undefined;
  }
  if (Array.isArray(sample)) {
    return Array.isArray(value) && value.length > 0 ? value : undefined;
  }
  if (!isObject(sample) || !isObject(value)) return undefined;
  const filtered = {};
  for (const [key, item] of Object.entries(value)) {
    if (!Object.hasOwn(sample, key)) continue;
    const reading = filteredReading(item, sample[key]);
    if (reading !== undefined) filtered[key] = reading;
  }
  return Object.keys(filtered).length > 0 ? filtered : undefined;
};
const completeReading = (value, sample) => {
  if (typeof sample === "number") return isFiniteNumber(value);
  if (typeof sample === "boolean") return typeof value === "boolean";
  if (typeof sample === "string") return typeof value === "string" && value.length > 0;
  if (Array.isArray(sample)) return Array.isArray(value) && value.length > 0;
  if (!isObject(sample) || !isObject(value)) return false;
  return Object.keys(sample).every(
    (key) => Object.hasOwn(value, key) && completeReading(value[key], sample[key]),
  );
};

// One parser decides both what is live and what can be applied. Unknown keys,
// wrong types and malformed nested readings are dropped instead of overwriting
// valid state or making a group look complete.
export function parseTelemetry(snapshot) {
  const groups = [];
  const readings = {};
  if (!isObject(snapshot)) return { groups, readings };
  for (const [group, keys] of Object.entries(TELEMETRY_KEYS)) {
    if (!isObject(snapshot[group])) continue;
    if (group === "safety") {
      const safety = {};
      for (const sensor of SAFETY_SENSOR_KEYS) {
        if (typeof snapshot.safety[sensor] === "boolean") {
          safety[sensor] = snapshot.safety[sensor];
        }
      }
      if (Object.keys(safety).length > 0) readings.safety = safety;
      if (
        SAFETY_SENSOR_KEYS.every(
          (sensor) => typeof snapshot.safety[sensor] === "boolean",
        )
      ) {
        groups.push("safety");
      }
      continue;
    }
    if (group === "climate") {
      const climate = {};
      const outsideF = filteredReading(
        snapshot.climate.outsideF,
        TELEMETRY_SAMPLE.climate.outsideF,
      );
      if (outsideF !== undefined) climate.outsideF = outsideF;
      const outsideHumidity = filteredReading(
        snapshot.climate.outsideHumidity,
        TELEMETRY_SAMPLE.climate.outsideHumidity,
      );
      if (outsideHumidity !== undefined) {
        climate.outsideHumidity = outsideHumidity;
      }
      const zones = {};
      if (isObject(snapshot.climate.zones)) {
        for (const zoneKey of CLIMATE_ZONE_KEYS) {
          const zone = snapshot.climate.zones[zoneKey];
          if (!isObject(zone) || !Object.hasOwn(zone, "insideF")) continue;
          const insideF = filteredReading(
            zone.insideF,
            TELEMETRY_SAMPLE.climate.zones[zoneKey].insideF,
          );
          if (insideF === undefined) continue;
          const humidity = filteredReading(
            zone.humidity,
            TELEMETRY_SAMPLE.climate.zones[zoneKey].humidity,
          );
          zones[zoneKey] =
            humidity === undefined
              ? { insideF }
              : { insideF, humidity };
        }
      }
      if (Object.keys(zones).length > 0) climate.zones = zones;
      if (Object.keys(climate).length > 0) readings.climate = climate;
      if (
        outsideF !== undefined &&
        CLIMATE_ZONE_KEYS.every((zoneKey) => {
          const zone = zones[zoneKey];
          return (
            isObject(zone) &&
            completeReading(
              zone.insideF,
              TELEMETRY_SAMPLE.climate.zones[zoneKey].insideF,
            )
          );
        })
      ) {
        groups.push("climate");
      }
      continue;
    }
    const values = {};
    for (const key of keys) {
      if (!Object.hasOwn(snapshot[group], key)) continue;
      const allowed = READING_ENUMS[`${group}.${key}`];
      if (allowed && !allowed.includes(snapshot[group][key])) continue;
      const reading = filteredReading(
        snapshot[group][key],
        TELEMETRY_SAMPLE[group][key],
      );
      if (reading !== undefined) values[key] = reading;
    }
    if (Object.keys(values).length > 0) readings[group] = values;
    if (
      keys.every(
        (key) =>
          Object.hasOwn(values, key) &&
          completeReading(values[key], TELEMETRY_SAMPLE[group][key]),
      )
    ) {
      groups.push(group);
    }
  }
  for (const key of TELEMETRY_TOP_LEVEL) {
    if (!Object.hasOwn(snapshot, key)) continue;
    const reading = filteredReading(snapshot[key], TELEMETRY_SAMPLE[key]);
    if (reading !== undefined) readings[key] = reading;
  }
  if (TELEMETRY_TOP_LEVEL.some((key) => Object.hasOwn(readings, key))) {
    groups.push("propane");
  }
  return { groups, readings };
}

export function assertAdapter(adapter) {
  if (
    !isObject(adapter) ||
    typeof adapter.name !== "string" ||
    adapter.name.trim().length === 0 ||
    (adapter.simulated !== undefined && typeof adapter.simulated !== "boolean") ||
    typeof adapter.read !== "function" ||
    typeof adapter.write !== "function" ||
    (adapter.close !== undefined && typeof adapter.close !== "function")
  ) {
    throw new AdapterError(
      "adapter must implement { name, read(), write() } with optional simulated and close()",
    );
  }
  return adapter;
}

export function telemetryGroups(snapshot) {
  return parseTelemetry(snapshot).groups;
}

export function createDemoAdapter() {
  return {
    name: "demo",
    simulated: true,
    async read() {
      return null;
    },
    async write() {
      // The simulator applies commands through reduce().
    },
  };
}

const mergeReadings = (current, incoming) => {
  if (!isObject(current) || !isObject(incoming)) return clone(incoming);
  const next = { ...current };
  for (const [key, value] of Object.entries(incoming)) {
    next[key] = mergeReadings(current[key], value);
  }
  return next;
};

// An adapter may provide only the readings it actually reads. Settings,
// capacities, user modes and zone selections stay with the hub, so a bad
// snapshot cannot overwrite the event log, alarms, settings or command state.
export function applyTelemetryPatch(state, patch, now = Date.now()) {
  const next = clone(state);
  next.updatedAt = new Date(now).toISOString();
  for (const [group, values] of Object.entries(patch.readings)) {
    if (TELEMETRY_TOP_LEVEL.includes(group)) continue;
    if (group === "safety") {
      // A safety timestamp by itself is a heartbeat, not a sensor reading.
      // Stamp a feed only when this snapshot carries the actual alarm value.
      for (const [sensor, alarm] of Object.entries(values)) {
        next.safety[sensor] = alarm;
        next.safety.lastSeen[sensor] = new Date(now).toISOString();
      }
      continue;
    }
    if (group === "climate") {
      if (Object.hasOwn(values, "outsideF")) {
        next.climate.outsideF = clone(values.outsideF);
      }
      if (Object.hasOwn(values, "outsideHumidity")) {
        next.climate.outsideHumidity = clone(values.outsideHumidity);
      }
      if (Object.hasOwn(values, "zones")) {
        next.climate.zones = isObject(next.climate.zones)
          ? next.climate.zones
          : {};
        for (const [zoneKey, zone] of Object.entries(values.zones)) {
          const current = isObject(next.climate.zones[zoneKey])
            ? next.climate.zones[zoneKey]
            : {};
          const merged = { ...current };
          if (Object.hasOwn(zone, "insideF")) {
            merged.insideF = clone(zone.insideF);
          }
          if (Object.hasOwn(zone, "humidity")) {
            merged.humidity = clone(zone.humidity);
          }
          next.climate.zones[zoneKey] = merged;
        }
      }
      const allZonesHumidity =
        isObject(values.zones) &&
        CLIMATE_ZONE_KEYS.every((zoneKey) => {
          const zone = values.zones[zoneKey];
          return isObject(zone) && Object.hasOwn(zone, "humidity");
        });
      if (Object.hasOwn(values, "outsideHumidity") && allZonesHumidity) {
        next.climate.humidityReported = true;
      } else if (Object.hasOwn(values, "outsideF")) {
        next.climate.humidityReported = false;
      }
      continue;
    }
    if (!isObject(next[group])) next[group] = {};
    for (const [key, value] of Object.entries(values)) {
      next[group][key] = mergeReadings(next[group][key], value);
    }
  }
  for (const key of TELEMETRY_TOP_LEVEL) {
    if (Object.hasOwn(patch.readings, key)) next[key] = clone(patch.readings[key]);
  }
  return normalizeState(next, now);
}

export function applyTelemetry(state, snapshot, now = Date.now()) {
  if (!isObject(snapshot)) {
    throw new AdapterError("telemetry must be an object");
  }
  return applyTelemetryPatch(state, parseTelemetry(snapshot), now);
}

export function createHttpAdapter({
  url,
  token = "",
  timeoutMs = 2500,
  includeState = false,
  fetchImpl = globalThis.fetch,
} = {}) {
  if (typeof url !== "string" || !/^https?:\/\//.test(url)) {
    throw new AdapterError("adapter URL must be http or https");
  }
  if (typeof fetchImpl !== "function") {
    throw new AdapterError("this runtime has no fetch implementation");
  }
  return {
    name: "http",
    async read() {
      const response = await fetchImpl(url, {
        headers: {
          accept: "application/json",
          ...(token ? { authorization: `Bearer ${token}` } : {}),
        },
        signal: AbortSignal.timeout(timeoutMs),
      });
      if (!response.ok) throw new AdapterError(`adapter returned ${response.status}`);
      return response.json();
    },
    async write(action, state) {
      const response = await fetchImpl(url, {
        method: "POST",
        headers: {
          "content-type": "application/json",
          ...(token ? { authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify(includeState ? { action, state } : { action }),
        signal: AbortSignal.timeout(timeoutMs),
      });
      if (!response.ok) {
        throw new AdapterError(`adapter write returned ${response.status}`);
      }
    },
  };
}
