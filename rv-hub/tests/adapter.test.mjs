import assert from "node:assert/strict";
import test from "node:test";
import {
  TELEMETRY_KEYS,
  assertAdapter,
  applyTelemetry,
  createDemoAdapter,
  createHttpAdapter,
  telemetryGroups,
} from "../js/adapter.js";
import { TELEMETRY_GROUP_KEYS } from "../js/model/core.js";
import { createInitialState } from "../js/state.js";

const AT = Date.parse("2026-01-01T12:00:00.000Z");

test("demo adapter leaves the simulator in charge", async () => {
  const adapter = createDemoAdapter();
  assert.equal(adapter.name, "demo");
  assert.equal(adapter.simulated, true);
  assert.equal(await adapter.read(), null);
});

test("the adapter contract rejects incomplete implementations", () => {
  assert.throws(() => assertAdapter(null), /must implement/);
  assert.throws(() => assertAdapter({ name: "read-only", read: async () => ({}) }), /must implement/);
  assert.throws(
    () =>
      assertAdapter({
        name: "bad-marker",
        simulated: "yes",
        read: async () => ({}),
        write: async () => {},
      }),
    /simulated/,
  );
  assert.throws(
    () =>
      assertAdapter({
        name: "bad-close",
        read: async () => ({}),
        write: async () => {},
        close: true,
      }),
    /close/,
  );
  const adapter = createDemoAdapter();
  assert.equal(assertAdapter(adapter), adapter);
});

test("telemetry merge applies allow-listed values and preserves command state", () => {
  const state = createInitialState(AT);
  const next = applyTelemetry(
    state,
    {
      power: { batteryPct: 42, solarW: 310 },
      water: { freshPct: 55 },
      events: [{ message: "not allowed" }],
      safety: {
        smoke: true,
        lastSeen: { smoke: new Date(AT).toISOString() },
      },
    },
    AT + 1000,
  );
  assert.equal(next.power.batteryPct, 42);
  assert.equal(next.power.solarW, 310);
  assert.equal(next.water.freshPct, 55);
  assert.equal(next.safety.smoke, true);
  assert.ok(next.events.some((event) => event.message === "Hub started in simulated mode."));
  assert.ok(!next.events.some((event) => event.message === "not allowed"));
});

test("the adapter contract advertises the supported telemetry groups", () => {
  assert.deepEqual(
    Object.keys(TELEMETRY_KEYS),
    TELEMETRY_GROUP_KEYS.filter((group) => group !== "propane"),
  );
});

test("top-level telemetry and live sensor fields are allow-listed", () => {
  const state = createInitialState(AT);
  const next = applyTelemetry(
    state,
    { propanePct: 42, security: { storageOpen: true } },
    AT + 1000,
  );
  assert.equal(next.propanePct, 42);
  assert.equal(next.security.storageOpen, true);
});

test("climate telemetry accepts temperatures but not user zone settings", () => {
  const state = createInitialState(AT);
  state.climate.zones.cabin.priority = 3;
  state.climate.zones.bedroom.priority = 2;
  state.climate.zones.garage.priority = 1;

  const next = applyTelemetry(
    state,
    {
      climate: {
        outsideHumidity: 65,
        zones: {
          cabin: { insideF: 72, humidity: 58, mode: "cool", targetF: 90 },
          bedroom: { insideF: 66, humidity: 55, mode: "cool" },
          garage: { insideF: 57, humidity: 60, targetF: 58 },
        },
      },
    },
    AT + 1000,
  );
  assert.equal(next.climate.zones.cabin.insideF, 72);
  assert.equal(next.climate.outsideHumidity, 65);
  assert.equal(next.climate.zones.cabin.humidity, 58);
  assert.equal(next.climate.humidityReported, true);
  assert.equal(next.climate.zones.cabin.mode, state.climate.zones.cabin.mode);
  assert.equal(next.climate.zones.cabin.targetF, state.climate.zones.cabin.targetF);
  assert.equal(next.climate.zones.bedroom.mode, state.climate.zones.bedroom.mode);
  assert.equal(next.climate.zones.garage.targetF, state.climate.zones.garage.targetF);
  assert.deepEqual(
    [next.climate.zones.cabin.priority, next.climate.zones.bedroom.priority, next.climate.zones.garage.priority],
    [3, 2, 1],
  );
});

test("climate humidity is optional and a temperature patch keeps it", () => {
  const state = createInitialState(AT);
  const first = applyTelemetry(
    state,
    {
      climate: {
        outsideHumidity: 65,
        zones: { cabin: { insideF: 72, humidity: 58 } },
      },
    },
    AT + 1000,
  );
  const second = applyTelemetry(
    first,
    { climate: { zones: { cabin: { insideF: 71 } } } },
    AT + 2000,
  );
  assert.equal(second.climate.zones.cabin.insideF, 71);
  assert.equal(second.climate.zones.cabin.humidity, 58);
  assert.equal(second.climate.outsideHumidity, 65);
  assert.equal(second.climate.humidityReported, false);

  const climate = JSON.parse(JSON.stringify(state.climate));
  delete climate.outsideHumidity;
  for (const zone of Object.values(climate.zones)) delete zone.humidity;
  assert.ok(telemetryGroups({ climate }).includes("climate"));
});

test("a temperature-only climate snapshot marks humidity as estimated", () => {
  const state = createInitialState(AT);
  state.climate.humidityReported = true;
  const next = applyTelemetry(
    state,
    {
      climate: {
        outsideF: 60,
        zones: {
          cabin: { insideF: 70 },
          bedroom: { insideF: 68 },
          garage: { insideF: 58 },
        },
      },
    },
    AT + 1000,
  );
  assert.equal(next.climate.humidityReported, false);
});

test("telemetry cannot overwrite settings, capacities, or zone selections", () => {
  const state = createInitialState(AT);
  const next = applyTelemetry(
    state,
    {
      power: {
        batteryKwh: 40,
        shoreLimitW: 6000,
        fuelCapacityGal: 100,
        chargeLimitPct: 100,
        maxChargeW: 5000,
        inverterLimitW: 6000,
      },
      water: { freshGal: 100, greyGal: 100, blackGal: 100 },
      climate: {
        activeZone: "garage",
        zones: { cabin: { priority: 2 } },
      },
    },
    AT + 1000,
  );
  assert.equal(next.power.batteryKwh, state.power.batteryKwh);
  assert.equal(next.power.shoreLimitW, state.power.shoreLimitW);
  assert.equal(next.power.fuelCapacityGal, state.power.fuelCapacityGal);
  assert.equal(next.power.chargeLimitPct, state.power.chargeLimitPct);
  assert.equal(next.power.maxChargeW, state.power.maxChargeW);
  assert.equal(next.power.inverterLimitW, state.power.inverterLimitW);
  assert.equal(next.water.freshGal, state.water.freshGal);
  assert.equal(next.water.greyGal, state.water.greyGal);
  assert.equal(next.water.blackGal, state.water.blackGal);
  assert.equal(next.climate.activeZone, state.climate.activeZone);
  assert.equal(next.climate.zones.cabin.priority, state.climate.zones.cabin.priority);
});

test("the HTTP adapter reads telemetry and writes allow-listed actions", async () => {
  const calls = [];
  const adapter = createHttpAdapter({
    url: "https://controller.test/telemetry",
    token: "adapter-token",
    fetchImpl: async (url, options) => {
      calls.push({ url, options });
      return {
        ok: true,
        status: 200,
        async json() {
          return { power: { batteryPct: 50 } };
        },
      };
    },
  });
  const reading = await adapter.read();
  assert.equal(reading.power.batteryPct, 50);
  await adapter.write({ type: "toggleShore" });
  assert.equal(calls[1].options.method, "POST");
  assert.deepEqual(JSON.parse(calls[1].options.body), {
    action: { type: "toggleShore" },
  });
  assert.match(calls[1].options.headers.authorization, /adapter-token/);
});

test("the HTTP adapter can include reduced state for controllers that need it", async () => {
  let body = null;
  const adapter = createHttpAdapter({
    url: "https://controller.test/telemetry",
    includeState: true,
    fetchImpl: async (_url, options) => {
      body = JSON.parse(options.body);
      return { ok: true, status: 200, json: async () => ({}) };
    },
  });
  await adapter.write({ type: "toggleShore" }, { power: { shoreConnected: true } });
  assert.deepEqual(body.action, { type: "toggleShore" });
  assert.equal(body.state.power.shoreConnected, true);
});

test("safety telemetry requires an alarm value and stamps the feed at receipt", () => {
  const state = createInitialState(AT);
  const heartbeatOnly = applyTelemetry(
    state,
    { safety: { lastSeen: { smoke: new Date(AT).toISOString() } } },
    AT + 1000,
  );
  assert.equal(heartbeatOnly.safety.connected.smoke, false);
  assert.equal(heartbeatOnly.safety.smoke, false);

  const clearReading = applyTelemetry(
    state,
    { safety: { smoke: false } },
    AT + 2000,
  );
  assert.equal(clearReading.safety.connected.smoke, true);
  assert.equal(clearReading.safety.lastSeen.smoke, new Date(AT + 2000).toISOString());

  const alarm = applyTelemetry(state, { safety: { smoke: true } }, AT + 3000);
  assert.equal(alarm.safety.connected.smoke, true);
  assert.equal(alarm.safety.smoke, true);
  assert.ok(alarm.alerts.some((alert) => alert.key === "smoke-alarm"));
});

test("telemetry groups distinguish live, partial and empty snapshots", () => {
  const full = createInitialState(AT);
  assert.deepEqual(telemetryGroups({ power: { batteryPct: 42 } }), []);
  assert.deepEqual(telemetryGroups({ power: full.power }), ["power"]);
  assert.deepEqual(telemetryGroups({ climate: { zones: {} } }), []);
  assert.deepEqual(telemetryGroups({ climate: { zones: { cabin: { mode: "cool" } } } }), []);
  assert.deepEqual(telemetryGroups({ climate: { zones: { cabin: { insideF: 70 } } } }), []);
  assert.deepEqual(telemetryGroups({ climate: full.climate }), ["climate"]);
  assert.deepEqual(telemetryGroups({ propanePct: 30 }), ["propane"]);
  assert.deepEqual(telemetryGroups({ safety: { lastSeen: { smoke: new Date(AT).toISOString() } } }), []);
  assert.deepEqual(telemetryGroups({ safety: { smoke: false } }), []);
  assert.deepEqual(
    telemetryGroups({
      safety: { smoke: false, co: false, propaneLeak: false, waterLeak: false },
    }),
    ["safety"],
  );
});

test("one valid field per group does not make the snapshot complete", () => {
  const partial = {
    power: { batteryPct: 42 },
    water: { freshPct: 50 },
    climate: { outsideF: 57 },
    security: { door: "closed" },
    safety: { smoke: false },
    coach: { parkingBrake: true },
    vehicle: { engineOn: false },
    comms: { links: { starlink: { online: true } } },
    propanePct: 40,
  };
  assert.deepEqual(telemetryGroups(partial), ["propane"]);
});

test("malformed nested readings do not overwrite valid siblings", () => {
  const state = createInitialState(AT);
  state.water.valves.city = false;
  state.coach.tires.frontLeft = 70;
  state.comms.links.starlink.quality = 3;
  const next = applyTelemetry(
    state,
    {
      water: { valves: { fresh: false, city: { bad: 1 } } },
      coach: { tires: { frontLeft: 72, frontRight: { bad: 1 } } },
      comms: { links: { starlink: { online: false, quality: "bad" } } },
    },
    AT + 1000,
  );
  assert.equal(next.water.valves.fresh, false);
  assert.equal(next.water.valves.city, false);
  assert.equal(next.coach.tires.frontLeft, 72);
  assert.equal(next.coach.tires.frontRight, state.coach.tires.frontRight);
  assert.equal(next.comms.links.starlink.online, false);
  assert.equal(next.comms.links.starlink.quality, 3);
});

test("wrong-typed readings do not report live groups or overwrite defaults", () => {
  const state = createInitialState(AT);
  const wrong = {
    power: { batteryPct: { bad: 1 } },
    water: { freshPct: "55", valves: { bad: true } },
    climate: { outsideF: {}, zones: { cabin: { insideF: "70" } } },
    security: { door: "ajar", motion: "no" },
    safety: { smoke: "no" },
    coach: { parkingBrake: "yes", jacks: "bad", tires: { frontLeft: "x" } },
    vehicle: { engineOn: "no", odometerMi: {} },
    comms: { links: { bad: 1 } },
    propanePct: "40",
  };
  assert.deepEqual(telemetryGroups(wrong), []);

  const next = applyTelemetry(state, wrong, AT + 1000);
  assert.equal(next.power.batteryPct, state.power.batteryPct);
  assert.equal(next.water.freshPct, state.water.freshPct);
  assert.equal(next.climate.outsideF, state.climate.outsideF);
  assert.equal(next.climate.zones.cabin.insideF, state.climate.zones.cabin.insideF);
  assert.equal(next.security.door, state.security.door);
  assert.equal(next.safety.smoke, state.safety.smoke);
  assert.equal(next.coach.jacks, state.coach.jacks);
  assert.equal(next.vehicle.engineOn, state.vehicle.engineOn);
  assert.equal(next.comms.links.starlink.online, state.comms.links.starlink.online);
  assert.equal(next.propanePct, state.propanePct);
});
