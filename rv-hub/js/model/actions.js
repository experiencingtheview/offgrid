import {
  ACTION_TYPES,
  BLOCKED_CODES,
  CLIMATE_MODES,
  CLIMATE_ZONE_KEYS,
  CLIMATE_ZONE_LABELS,
  DEVICE_KEYS,
  LINK_KEYS,
  LINK_LABELS,
  MODES,
  SECURITY_MODES,
  SECURITY_ZONE_KEYS,
  SAFETY_SENSOR_KEYS,
  SETTING_FIELDS,
  WATER_VALVE_KEYS,
  asBool,
  asNumber,
  brakeReleaseReason,
  clamp,
  coachExtendReason,
  copy,
  defaultState,
  engineStartReason,
  generatorStartReason,
  inverterStartReason,
  isObject,
  iso,
  logEvent,
  pumpStartReason,
  refreshSafety,
  round,
  tankDumpReason,
  valveOpenReason,
  waterSupply,
  waterHeaterStartReason,
} from "./core.js";
import { setAlarm, syncAlerts } from "./alerts.js";

function assertValidAction(action) {
  const validators = {
    setMode: (value) => MODES.includes(value.mode),
    toggleDevice: (value) => DEVICE_KEYS.includes(value.device),
    setClimateZone: (value) => CLIMATE_ZONE_KEYS.includes(value.zone),
    setClimatePriority: (value) =>
      CLIMATE_ZONE_KEYS.includes(value.zone) &&
      Number.isInteger(Number(value.priority)) &&
      Number(value.priority) >= 1 &&
      Number(value.priority) <= CLIMATE_ZONE_KEYS.length,
    setClimateMode: (value) => CLIMATE_MODES.includes(value.mode),
    setTarget: (value) => Number.isFinite(Number(value.targetF)),
    adjustTarget: (value) => Number.isFinite(Number(value.delta)),
    setSecurityMode: (value) => SECURITY_MODES.includes(value.mode),
    setSecurityZone: (value) =>
      SECURITY_ZONE_KEYS.includes(value.zone) && typeof value.enabled === "boolean",
    setSensor: (value) =>
      ["open", "closed"].includes(value.door) ||
      typeof value.motion === "boolean" ||
      typeof value.storageOpen === "boolean",
    setSafetySensor: (value) =>
      SAFETY_SENSOR_KEYS.includes(value.sensor) && typeof value.active === "boolean",
    setWaterValve: (value) =>
      WATER_VALVE_KEYS.includes(value.valve) && typeof value.open === "boolean",
    setWaterShutoff: (value) => typeof value.on === "boolean",
    setEngine: (value) => typeof value.on === "boolean",
    setParkingBrake: (value) => typeof value.on === "boolean",
    setJacks: (value) => ["retracted", "extended"].includes(value.position),
    setSlideOut: (value) => ["in", "out"].includes(value.position),
    setPrimaryLink: (value) => LINK_KEYS.includes(value.link),
    dumpTank: (value) => ["grey", "black"].includes(value.tank),
    queueMessage: (value) => typeof value.text === "string",
    deleteMessage: (value) => Number.isInteger(Number(value.id)),
    updateSettings: (value) => isObject(value.settings),
  };
  const validator = validators[action.type];
  if (validator && !validator(action)) {
    throw new Error("Invalid action payload");
  }
}

function logBlocked(state, code, label, reason, now) {
  logEvent(state, "warning", `${label} blocked: ${reason}.`, now, code);
}

export function reduce(input, action, now = Date.now()) {
  if (!isObject(action) || !ACTION_TYPES.has(action.type)) {
    throw new Error("Unknown action");
  }
  assertValidAction(action);
  const state = copy(input);
  state.updatedAt = iso(now);
  refreshSafety(state, now);

  switch (action.type) {
    case "setMode": {
      if (!MODES.includes(action.mode)) break;
      if (action.mode === "generator") {
        state.power.shoreConnected = false;
        state.power.generatorOn = false;
        const reason = generatorStartReason({ ...state, mode: "generator" });
        if (reason) {
          logBlocked(state, BLOCKED_CODES.generator, "Generator", reason, now);
        } else {
          state.power.generatorOn = true;
          logEvent(state, "info", "Mode set to generator.", now);
        }
      } else if (action.mode === "boondock") {
        state.power.shoreConnected = false;
        state.power.generatorOn = false;
        logEvent(state, "info", "Mode set to boondock.", now);
      } else if (action.mode === "shore") {
        if (state.power.generatorOn) {
          state.power.generatorOn = false;
          logEvent(state, "info", "Generator stopped for shore mode.", now);
        }
        logEvent(state, "info", "Mode set to shore.", now);
      } else {
        // Auto manages sources itself; do not leave a generator running just
        // because the user came from generator mode.
        if (state.power.generatorOn) {
          state.power.generatorOn = false;
          logEvent(state, "info", "Generator stopped for auto mode.", now);
        }
        logEvent(state, "info", "Mode set to auto.", now);
      }
      state.mode = action.mode;
      break;
    }
    case "toggleShore": {
      state.power.shoreConnected = !state.power.shoreConnected;
      if (state.power.shoreConnected) {
        state.power.generatorOn = false;
        if (state.mode === "generator" || state.mode === "boondock") {
          state.mode = "auto";
        }
        logEvent(state, "info", "Shore power connected.", now);
      } else {
        logEvent(state, "info", "Shore power disconnected.", now);
      }
      break;
    }
    case "toggleGenerator": {
      const reason = generatorStartReason(state);
      if (reason) {
        logBlocked(state, BLOCKED_CODES.generator, "Generator", reason, now);
        break;
      }
      state.power.generatorOn = !state.power.generatorOn;
      logEvent(
        state,
        "info",
        state.power.generatorOn
          ? "Generator started."
          : "Generator stopped.",
        now,
      );
      break;
    }
    case "toggleInverter": {
      const reason = inverterStartReason(state);
      if (reason) {
        logBlocked(state, BLOCKED_CODES.inverter, "Inverter", reason, now);
        break;
      }
      state.power.inverterOn = !state.power.inverterOn;
      logEvent(
        state,
        "info",
        state.power.inverterOn ? "Inverter enabled." : "Inverter disabled.",
        now,
      );
      break;
    }
    case "togglePump": {
      const reason = pumpStartReason(state);
      if (reason) {
        logBlocked(state, BLOCKED_CODES.pump, "Water pump", reason, now);
        break;
      }
      state.water.pumpOn = !state.water.pumpOn;
      if (!state.water.pumpOn && state.water.heaterOn && !waterSupply(state).available) {
        state.water.heaterOn = false;
        logEvent(state, "critical", "Water heater stopped: pump and city supply are off.", now);
      }
      logEvent(
        state,
        "info",
        state.water.pumpOn ? "Water pump enabled." : "Water pump disabled.",
        now,
      );
      break;
    }
    case "toggleWaterHeater": {
      if (!state.water.heaterOn) {
        const reason = waterHeaterStartReason(state);
        if (reason) {
          logBlocked(state, BLOCKED_CODES.waterHeater, "Water heater", reason, now);
          break;
        }
      }
      state.water.heaterOn = !state.water.heaterOn;
      logEvent(
        state,
        "info",
        state.water.heaterOn
          ? "Water heater enabled."
          : "Water heater disabled.",
        now,
      );
      break;
    }
    case "setWaterValve": {
      if (!Object.hasOwn(state.water.valves, action.valve)) break;
      if (typeof action.open !== "boolean") break;
      if (action.open) {
        const reason = valveOpenReason(state);
        if (reason) {
          logBlocked(state, BLOCKED_CODES.valve, "Valve", reason, now);
          break;
        }
      }
      state.water.valves[action.valve] = action.open;
      if (!action.open && state.water.heaterOn && !waterSupply(state).available) {
        state.water.heaterOn = false;
        logEvent(state, "critical", "Water heater stopped: no open water supply.", now);
      }
      logEvent(
        state,
        "info",
        `${action.valve} water valve ${action.open ? "opened" : "closed"}.`,
        now,
      );
      break;
    }
    case "setWaterShutoff": {
      if (typeof action.on !== "boolean") break;
      state.water.shutoff = action.on;
      if (action.on) {
        state.water.pumpOn = false;
        for (const key of Object.keys(state.water.valves)) state.water.valves[key] = false;
        state.water.heaterOn = false;
      }
      logEvent(
        state,
        action.on ? "critical" : "info",
        action.on ? "Emergency water shutoff activated." : "Emergency water shutoff restored; valves remain closed.",
        now,
      );
      break;
    }
    case "toggleDevice": {
      if (!Object.hasOwn(state.devices, action.device)) break;
      state.devices[action.device] = !state.devices[action.device];
      logEvent(
        state,
        "info",
        `${action.device} ${state.devices[action.device] ? "on" : "off"}.`,
        now,
      );
      break;
    }
    case "setEngine": {
      if (typeof action.on !== "boolean") break;
      if (action.on) {
        const reason = engineStartReason(state);
        if (reason) {
          logBlocked(state, BLOCKED_CODES.engine, "Engine start", reason, now);
          break;
        }
      }
      state.vehicle.engineOn = action.on;
      state.vehicle.alternatorW = action.on ? Math.max(800, state.vehicle.alternatorW) : 0;
      if (action.on) state.vehicle.engineTempF = Math.max(118, state.vehicle.engineTempF);
      logEvent(
        state,
        "info",
        action.on ? "Vehicle engine started." : "Vehicle engine stopped.",
        now,
      );
      break;
    }
    case "setParkingBrake": {
      if (typeof action.on !== "boolean") break;
      if (!action.on) {
        const reason = brakeReleaseReason(state);
        if (reason) {
          logBlocked(state, BLOCKED_CODES.parkingBrake, "Parking brake", reason, now);
          break;
        }
      }
      state.coach.parkingBrake = action.on;
      logEvent(
        state,
        "info",
        action.on ? "Parking brake set." : "Parking brake released.",
        now,
      );
      break;
    }
    case "setJacks": {
      if (!["retracted", "extended"].includes(action.position)) break;
      if (action.position === "extended") {
        const reason = coachExtendReason(state);
        if (reason) {
          logBlocked(state, BLOCKED_CODES.jacks, "Jacks", reason, now);
          break;
        }
      }
      state.coach.jacks = action.position;
      logEvent(
        state,
        "info",
        action.position === "extended" ? "Leveling jacks extended." : "Leveling jacks retracted.",
        now,
      );
      break;
    }
    case "setSlideOut": {
      if (!["in", "out"].includes(action.position)) break;
      if (action.position === "out") {
        const reason = coachExtendReason(state);
        if (reason) {
          logBlocked(state, BLOCKED_CODES.slideOut, "Slide-out", reason, now);
          break;
        }
      }
      state.coach.slideOut = action.position;
      logEvent(
        state,
        "info",
        action.position === "out" ? "Slide-out extended." : "Slide-out retracted.",
        now,
      );
      break;
    }
    case "setSafetySensor": {
      if (!SAFETY_SENSOR_KEYS.includes(action.sensor)) break;
      if (typeof action.active !== "boolean") break;
      state.safety[action.sensor] = action.active;
      state.safety.connected[action.sensor] = true;
      state.safety.lastSeen[action.sensor] = iso(now);
      logEvent(
        state,
        action.active ? "critical" : "info",
        `${action.sensor} sensor ${action.active ? "active" : "clear"}.`,
        now,
      );
      break;
    }
    case "setClimateZone": {
      if (!CLIMATE_ZONE_KEYS.includes(action.zone)) break;
      state.climate.activeZone = action.zone;
      logEvent(
        state,
        "info",
        `Climate view set to ${CLIMATE_ZONE_LABELS[action.zone]}.`,
        now,
      );
      break;
    }
    case "setClimatePriority": {
      if (!CLIMATE_ZONE_KEYS.includes(action.zone)) break;
      const priority = Number(action.priority);
      if (
        !Number.isInteger(priority) ||
        priority < 1 ||
        priority > CLIMATE_ZONE_KEYS.length
      ) {
        break;
      }
      const zones = state.climate.zones;
      const previous = zones[action.zone].priority;
      if (previous === priority) break;
      const displaced = CLIMATE_ZONE_KEYS.find(
        (key) => key !== action.zone && zones[key].priority === priority,
      );
      if (displaced) zones[displaced].priority = previous;
      zones[action.zone].priority = priority;
      logEvent(
        state,
        "info",
        `${CLIMATE_ZONE_LABELS[action.zone]} load priority set to ${priority}.`,
        now,
      );
      break;
    }
    case "setClimateMode": {
      if (!CLIMATE_MODES.includes(action.mode)) break;
      const zoneKey = CLIMATE_ZONE_KEYS.includes(action.zone)
        ? action.zone
        : state.climate.activeZone;
      state.climate.zones[zoneKey].mode = action.mode;
      logEvent(
        state,
        "info",
        `${CLIMATE_ZONE_LABELS[zoneKey]} climate mode set to ${action.mode}.`,
        now,
      );
      break;
    }
    case "adjustTarget": {
      const delta = Number(action.delta);
      if (!Number.isFinite(delta)) break;
      const zoneKey = CLIMATE_ZONE_KEYS.includes(action.zone)
        ? action.zone
        : state.climate.activeZone;
      const zone = state.climate.zones[zoneKey];
      zone.targetF = round(clamp(zone.targetF + delta, 55, 85));
      logEvent(
        state,
        "info",
        `${CLIMATE_ZONE_LABELS[zoneKey]} target set to ${zone.targetF} F.`,
        now,
      );
      break;
    }
    case "setTarget": {
      const zoneKey = CLIMATE_ZONE_KEYS.includes(action.zone)
        ? action.zone
        : state.climate.activeZone;
      const zone = state.climate.zones[zoneKey];
      zone.targetF = round(
        asNumber(action.targetF, zone.targetF, 55, 85),
      );
      logEvent(
        state,
        "info",
        `${CLIMATE_ZONE_LABELS[zoneKey]} target set to ${zone.targetF} F.`,
        now,
      );
      break;
    }
    case "setSecurityMode": {
      if (!SECURITY_MODES.includes(action.mode)) break;
      if (action.mode !== "disarmed") {
        if (state.security.door === "open") {
          logBlocked(state, BLOCKED_CODES.security, "Arm", "close the entry door first", now);
          break;
        }
        if (action.mode === "night" && state.security.motion) {
          logBlocked(state, BLOCKED_CODES.security, "Arm", "interior motion is active", now);
          break;
        }
      }
      state.security.armed = action.mode;
      state.security.alarm = false;
      state.security.siren = false;
      if (action.mode !== "disarmed") state.security.locked = true;
      logEvent(
        state,
        action.mode === "disarmed" ? "info" : "warning",
        `Security ${action.mode === "disarmed" ? "disarmed" : `armed: ${action.mode}`}.`,
        now,
      );
      setAlarm(state, now);
      break;
    }
    case "setSecurityZone": {
      if (!SECURITY_ZONE_KEYS.includes(action.zone)) break;
      if (typeof action.enabled !== "boolean") break;
      state.security.zones[action.zone] = action.enabled;
      logEvent(
        state,
        "info",
        `Security zone ${action.zone} ${action.enabled ? "enabled" : "disabled"}.`,
        now,
      );
      setAlarm(state, now);
      break;
    }
    case "toggleLock": {
      state.security.locked = !state.security.locked;
      logEvent(
        state,
        state.security.armed !== "disarmed" && !state.security.locked
          ? "warning"
          : "info",
        state.security.locked ? "Entry locked." : "Entry unlocked.",
        now,
      );
      break;
    }
    case "silenceSiren": {
      state.security.siren = false;
      logEvent(state, "info", "Siren silenced.", now);
      break;
    }
    case "setPrimaryLink": {
      if (!LINK_KEYS.includes(action.link)) break;
      state.comms.primary = action.link;
      logEvent(
        state,
        state.comms.links[action.link].online ? "info" : "warning",
        `Primary link set to ${LINK_LABELS[action.link]}.`,
        now,
      );
      break;
    }
    case "checkIn": {
      const primary = state.comms.links[state.comms.primary];
      if (!primary || !primary.online) {
        logEvent(state, "warning", "Check-in failed: primary link offline.", now);
        break;
      }
      state.comms.checkins.unshift({ at: iso(now), link: state.comms.primary });
      state.comms.checkins = state.comms.checkins.slice(0, 10);
      logEvent(
        state,
        "info",
        `Check-in recorded over ${LINK_LABELS[state.comms.primary]}.`,
        now,
      );
      break;
    }
    case "queueMessage": {
      const text = typeof action.text === "string" ? action.text.trim() : "";
      if (!text) {
        logEvent(
          state,
          "warning",
          "Draft not saved: message is empty.",
          now,
          BLOCKED_CODES.draft,
        );
        break;
      }
      const channel = LINK_KEYS.includes(action.channel)
        ? action.channel
        : state.comms.primary;
      const id = state.comms.outbox.reduce((max, item) => Math.max(max, item.id), 0) + 1;
      state.comms.outbox.unshift({
        id,
        to: String(action.to || "").trim().slice(0, 80),
        channel,
        text: text.slice(0, 280),
        at: iso(now),
      });
      state.comms.outbox = state.comms.outbox.slice(0, 5);
      logEvent(state, "info", "Message draft saved to the local outbox (not transmitted).", now);
      break;
    }
    case "deleteMessage": {
      state.comms.outbox = state.comms.outbox.filter(
        (item) => item.id !== Number(action.id),
      );
      logEvent(state, "info", "Message draft removed.", now);
      break;
    }
    case "dumpTank": {
      if (action.tank !== "grey" && action.tank !== "black") break;
      const reason = tankDumpReason(state, action.tank);
      if (reason) {
        logBlocked(state, BLOCKED_CODES.dump, "Dump", reason, now);
        break;
      }
      const key = `${action.tank}Pct`;
      state.water[key] = 0;
      logEvent(state, "warning", `${action.tank} tank dumped.`, now);
      break;
    }
    case "setSensor": {
      if (action.door === "open" || action.door === "closed") {
        state.security.door = action.door;
        logEvent(state, "info", `Entry door ${action.door}.`, now);
      }
      if (typeof action.motion === "boolean") {
        state.security.motion = action.motion;
        logEvent(
          state,
          "info",
          action.motion ? "Interior motion detected." : "Interior motion cleared.",
          now,
        );
      }
      if (typeof action.storageOpen === "boolean") {
        state.security.storageOpen = action.storageOpen;
        logEvent(
          state,
          "info",
          action.storageOpen ? "Storage compartment opened." : "Storage compartment closed.",
          now,
        );
      }
      setAlarm(state, now);
      break;
    }
    case "clearEvents": {
      state.events = [];
      logEvent(
        state,
        "warning",
        "Event history cleared.",
        now,
        BLOCKED_CODES.eventsCleared,
      );
      break;
    }
    case "updateSettings": {
      const settings = isObject(action.settings) ? action.settings : {};
      for (const { key, group, type, min, max } of SETTING_FIELDS) {
        const target = state[group];
        target[key] =
          type === "boolean"
            ? asBool(settings[key], target[key])
            : asNumber(settings[key], target[key], min, max);
      }
      logEvent(state, "info", "Hub settings updated.", now);
      break;
    }
    case "reset": {
      return syncAlerts(defaultState(now), now);
    }
    default:
      break;
  }

  return syncAlerts(state, now);
}
