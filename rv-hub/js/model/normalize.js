import {
  CLIMATE_MODES,
  CLIMATE_ZONE_KEYS,
  DEVICE_KEYS,
  LINK_KEYS,
  MODES,
  SAFETY_SENSOR_KEYS,
  SECURITY_MODES,
  SECURITY_ZONE_KEYS,
  SETTING_FIELDS,
  STATE_VERSION,
  WATER_VALVE_KEYS,
  asBool,
  asEnum,
  asNumber,
  defaultState,
  isObject,
  iso,
  normaliseEvents,
  refreshSafety,
  validTimestamp,
} from "./core.js";
import { setAlarm, syncAlerts } from "./alerts.js";

function settingValues(source, base, group) {
  return Object.fromEntries(
    SETTING_FIELDS.filter((field) => field.group === group).map(
      ({ key, type, min, max }) => [
        key,
        type === "boolean"
          ? asBool(source[key], base[key])
          : asNumber(source[key], base[key], min, max),
      ],
    ),
  );
}

export function normalizeState(raw, now = Date.now()) {
  const base = defaultState(now);
  const src = isObject(raw) ? raw : {};
  const power = isObject(src.power) ? src.power : {};
  const water = isObject(src.water) ? src.water : {};
  const waterValves = isObject(water.valves) ? water.valves : {};
  const safety = isObject(src.safety) ? src.safety : {};
  const safetyConnected = isObject(safety.connected) ? safety.connected : {};
  const safetyLastSeen = isObject(safety.lastSeen) ? safety.lastSeen : {};
  const coach = isObject(src.coach) ? src.coach : {};
  const vehicle = isObject(src.vehicle) ? src.vehicle : {};
  const tyres = isObject(coach.tires) ? coach.tires : {};
  const climate = isObject(src.climate) ? src.climate : {};
  const climateZones = isObject(climate.zones) ? climate.zones : {};
  const security = isObject(src.security) ? src.security : {};
  const securityZones = isObject(security.zones) ? security.zones : {};
  const comms = isObject(src.comms) ? src.comms : {};
  const sourceLinks = isObject(comms.links) ? comms.links : {};
  const devices = isObject(src.devices) ? src.devices : {};
  const at = iso(now);

  const links = {};
  for (const key of LINK_KEYS) {
    const link = isObject(sourceLinks[key]) ? sourceLinks[key] : {};
    links[key] = {
      online: asBool(link.online, base.comms.links[key].online),
      quality: asNumber(link.quality, base.comms.links[key].quality, 0, 4),
      dataGb: asNumber(link.dataGb, base.comms.links[key].dataGb, 0, 100000),
    };
  }

  const events = normaliseEvents(src.events, base.events, at);
  const nextId = Math.max(
    Number.isSafeInteger(src.nextEventId) ? src.nextEventId : 2,
    ...events.map((event) => event.id + 1),
    2,
  );

  const state = {
    version: STATE_VERSION,
    simulated: asBool(src.simulated, base.simulated),
    updatedAt:
      typeof src.updatedAt === "string" && !Number.isNaN(Date.parse(src.updatedAt))
        ? src.updatedAt
        : at,
    mode: asEnum(src.mode, MODES, base.mode),
    power: {
      ...settingValues(power, base.power, "power"),
      batteryPct: asNumber(power.batteryPct, base.power.batteryPct, 0, 100),
      solarW: asNumber(power.solarW, base.power.solarW, 0, 3000),
      shoreConnected: asBool(
        power.shoreConnected,
        base.power.shoreConnected,
      ),
      generatorOn: asBool(power.generatorOn, base.power.generatorOn),
      generatorW: asNumber(power.generatorW, base.power.generatorW, 500, 6000),
      fuelPct: asNumber(power.fuelPct, base.power.fuelPct, 0, 100),
      inverterOn: asBool(power.inverterOn, base.power.inverterOn),
      batteryTempF: asNumber(
        power.batteryTempF,
        base.power.batteryTempF,
        -40,
        200,
      ),
    },
    safety: {
      ...Object.fromEntries(
        SAFETY_SENSOR_KEYS.map((key) => [key, asBool(safety[key], base.safety[key])]),
      ),
      connected: Object.fromEntries(
        SAFETY_SENSOR_KEYS.map((key) => [key, asBool(safetyConnected[key], false)]),
      ),
      lastSeen: Object.fromEntries(
        SAFETY_SENSOR_KEYS.map((key) => [key, validTimestamp(safetyLastSeen[key])]),
      ),
    },
    coach: {
      parkingBrake: asBool(coach.parkingBrake, base.coach.parkingBrake),
      jacks: asEnum(coach.jacks, ["retracted", "extended"], base.coach.jacks),
      slideOut: asEnum(coach.slideOut, ["in", "out"], base.coach.slideOut),
      tires: {
        frontLeft: asNumber(tyres.frontLeft, base.coach.tires.frontLeft, 0, 150),
        frontRight: asNumber(tyres.frontRight, base.coach.tires.frontRight, 0, 150),
        rearLeft: asNumber(tyres.rearLeft, base.coach.tires.rearLeft, 0, 150),
        rearRight: asNumber(tyres.rearRight, base.coach.tires.rearRight, 0, 150),
      },
    },
    vehicle: {
      engineOn: asBool(vehicle.engineOn, base.vehicle.engineOn),
      engineTempF: asNumber(vehicle.engineTempF, base.vehicle.engineTempF, -40, 300),
      alternatorW: asNumber(vehicle.alternatorW, base.vehicle.alternatorW, 0, 3000),
      chassisFuelPct: asNumber(vehicle.chassisFuelPct, base.vehicle.chassisFuelPct, 0, 100),
      fuelCapacityGal: asNumber(vehicle.fuelCapacityGal, base.vehicle.fuelCapacityGal, 5, 150),
      odometerMi: asNumber(vehicle.odometerMi, base.vehicle.odometerMi, 0, 2000000),
      batteryV: asNumber(vehicle.batteryV, base.vehicle.batteryV, 8, 16),
      hours: asNumber(vehicle.hours, base.vehicle.hours, 0, 100000),
    },
    water: {
      ...settingValues(water, base.water, "water"),
      freshPct: asNumber(water.freshPct, base.water.freshPct, 0, 100),
      greyPct: asNumber(water.greyPct, base.water.greyPct, 0, 100),
      blackPct: asNumber(water.blackPct, base.water.blackPct, 0, 100),
      pumpOn: asBool(water.pumpOn, base.water.pumpOn),
      heaterOn: asBool(water.heaterOn, base.water.heaterOn),
      shutoff: asBool(water.shutoff, base.water.shutoff),
      valves: Object.fromEntries(
        WATER_VALVE_KEYS.map((key) => [key, asBool(waterValves[key], base.water.valves[key])]),
      ),
    },
    propanePct: asNumber(src.propanePct, base.propanePct, 0, 100),
    climate: {
      outsideF: asNumber(climate.outsideF, base.climate.outsideF, -40, 130),
      outsideHumidity: asNumber(
        climate.outsideHumidity,
        base.climate.outsideHumidity,
        0,
        100,
      ),
      humidityReported: asBool(
        climate.humidityReported,
        base.climate.humidityReported,
      ),
      activeZone: asEnum(
        climate.activeZone,
        CLIMATE_ZONE_KEYS,
        base.climate.activeZone,
      ),
      zones: Object.fromEntries(
        CLIMATE_ZONE_KEYS.map((key) => {
          const zone = isObject(climateZones[key]) ? climateZones[key] : {};
          const fallback = base.climate.zones[key];
          const legacy = key === "cabin" ? climate : {};
          return [
            key,
            {
              insideF: asNumber(
                zone.insideF ?? legacy.insideF,
                fallback.insideF,
                -20,
                120,
              ),
              humidity: asNumber(
                zone.humidity,
                fallback.humidity,
                0,
                100,
              ),
              targetF: asNumber(
                zone.targetF ?? legacy.targetF,
                fallback.targetF,
                55,
                85,
              ),
              mode: asEnum(
                zone.mode ?? legacy.mode,
                CLIMATE_MODES,
                fallback.mode,
              ),
              priority: Math.round(
                asNumber(
                  zone.priority,
                  fallback.priority,
                  1,
                  CLIMATE_ZONE_KEYS.length,
                ),
              ),
            },
          ];
        }),
      ),
    },
    security: {
      armed: asEnum(security.armed, SECURITY_MODES, base.security.armed),
      door: asEnum(security.door, ["closed", "open"], base.security.door),
      motion: asBool(security.motion, base.security.motion),
      storageOpen: asBool(security.storageOpen, base.security.storageOpen),
      locked: asBool(security.locked, base.security.locked),
      siren: asBool(security.siren, base.security.siren),
      alarm: asBool(security.alarm, base.security.alarm),
      zones: Object.fromEntries(
        SECURITY_ZONE_KEYS.map((key) => [
          key,
          asBool(securityZones[key], base.security.zones[key]),
        ]),
      ),
    },
    comms: {
      primary: asEnum(comms.primary, LINK_KEYS, base.comms.primary),
      links,
      checkins: Array.isArray(comms.checkins)
        ? comms.checkins
            .filter((item) => isObject(item) && typeof item.at === "string")
            .slice(0, 10)
            .map((item) => ({
              at: item.at,
              link: asEnum(item.link, LINK_KEYS, base.comms.primary),
            }))
        : [],
      outbox: Array.isArray(comms.outbox)
        ? comms.outbox
            .filter(
              (item) =>
                isObject(item) &&
                typeof item.text === "string" &&
                item.text.trim().length > 0,
            )
            .slice(0, 5)
            .map((item, index) => ({
              id: Number.isSafeInteger(item.id) ? item.id : index + 1,
              to: String(item.to || "").slice(0, 80),
              channel: asEnum(item.channel, LINK_KEYS, base.comms.primary),
              text: item.text.slice(0, 280),
              at: validTimestamp(item.at) || at,
            }))
        : [],
    },
    devices: Object.fromEntries(
      DEVICE_KEYS.map((key) => [key, asBool(devices[key], base.devices[key])]),
    ),
    alerts: Array.isArray(src.alerts)
      ? src.alerts
          .filter(
            (alert) =>
              isObject(alert) &&
              typeof alert.key === "string" &&
              ["warning", "critical"].includes(alert.severity),
          )
          .map((alert) => ({
            key: alert.key,
            severity: alert.severity,
            title: String(alert.title || alert.key),
            detail: String(alert.detail || ""),
          }))
      : [],
    events,
    nextEventId: nextId,
  };

  // Shore and generator may not be presented as active together. The
  // generator is the thing that can be unexpectedly energized, so it wins the
  // normalization only when shore is not actually connected.
  if (state.power.shoreConnected) state.power.generatorOn = false;
  refreshSafety(state, now);
  setAlarm(state, now);
  return syncAlerts(state, now);
}

export function createInitialState(now = Date.now()) {
  return syncAlerts(defaultState(now), now);
}
