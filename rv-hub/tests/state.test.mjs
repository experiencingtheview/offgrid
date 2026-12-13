import assert from "node:assert/strict";
import test from "node:test";
import {
  BLOCKED_CODES,
  CONFIRMATIONS,
  SAFETY_STALE_MS,
  SETTING_FIELDS,
  confirmationFor,
  createInitialState,
  derive,
  generatorStartReason,
  normalizeState,
  reduce,
  tick,
} from "../js/state.js";

const AT = Date.parse("2026-01-01T12:00:00.000Z");
const at = (seconds = 0) => AT + seconds * 1000;
const blockedEvent = (state, code) => state.events.find((event) => event.code === code);

test("one shared helper defines the confirmation phrase for each action", () => {
  assert.deepEqual(CONFIRMATIONS, {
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
  for (const [type, phrase] of Object.entries(CONFIRMATIONS)) {
    assert.equal(confirmationFor({ type }), phrase, type);
  }
  assert.equal(confirmationFor({ type: "setEngine", on: true }), "START ENGINE");
  assert.equal(confirmationFor({ type: "setEngine", on: false }), null);
  assert.equal(confirmationFor({ type: "setWaterShutoff", on: true }), "SHUT WATER");
  assert.equal(confirmationFor({ type: "setWaterShutoff", on: false }), null);
  assert.equal(
    confirmationFor({ type: "setMode", mode: "generator" }),
    "GENERATOR MODE",
  );
  assert.equal(confirmationFor({ type: "setMode", mode: "auto" }), null);
  assert.equal(
    confirmationFor({ type: "setSecurityMode", mode: "disarmed" }),
    "DISARM",
  );
  assert.equal(confirmationFor({ type: "setSecurityMode", mode: "night" }), null);
  assert.equal(confirmationFor({ type: "toggleShore" }), null);
  assert.equal(confirmationFor({ type: "constructor" }), null);
  assert.equal(confirmationFor(null), null);
});

test("initial state is usable, simulated and honest about missing sensors", () => {
  const state = createInitialState(AT);
  const derived = derive(state);
  assert.equal(state.mode, "auto");
  assert.equal(state.power.batteryPct, 74);
  assert.equal(derived.alerts.length, 1);
  assert.equal(derived.alerts[0].key, "safety-offline");
  assert.equal(derived.acAvailable, true);
  assert.ok(state.events.some((event) => event.message === "Hub started in simulated mode."));
});

test("normalizing an existing state does not duplicate its alerts", () => {
  const first = createInitialState(AT);
  const before = first.events.filter((event) => event.message === "Safety sensors not connected").length;
  const second = normalizeState(first, at(1));
  const after = second.events.filter((event) => event.message === "Safety sensors not connected").length;
  assert.equal(before, 1);
  assert.equal(after, 1);
});

test("normalization clamps unsafe persisted values and shore wins over generator", () => {
  const state = normalizeState(
    {
      mode: "nonsense",
      power: {
        batteryPct: 140,
        batteryKwh: 200,
        shoreConnected: true,
        generatorOn: true,
      },
      water: { freshPct: -4, blackPct: 120 },
      climate: {
        targetF: 150,
        mode: "nonsense",
        outsideHumidity: 150,
        zones: { cabin: { humidity: -5 } },
      },
      security: { armed: "nobody" },
      comms: { primary: "nonsense" },
    },
    AT,
  );
  assert.equal(state.mode, "auto");
  assert.equal(state.power.batteryPct, 100);
  assert.equal(state.power.batteryKwh, 40);
  assert.equal(state.power.generatorOn, false);
  assert.equal(state.water.freshPct, 0);
  assert.equal(state.water.blackPct, 100);
  assert.equal(state.climate.zones.cabin.targetF, 85);
  assert.equal(state.climate.outsideHumidity, 100);
  assert.equal(state.climate.zones.cabin.humidity, 0);
  assert.equal(state.security.armed, "disarmed");
  assert.equal(state.comms.primary, "starlink");
});

test("shore power supplies the load and charges the battery", () => {
  let state = createInitialState(AT);
  state = reduce(state, { type: "toggleShore" }, at(1));
  const derived = derive(state);
  assert.equal(state.power.shoreConnected, true);
  assert.equal(derived.shoreActive, true);
  assert.equal(derived.source, "Shore");
  assert.ok(derived.netW > 0);
});

test("generator is blocked while shore is connected", () => {
  let state = createInitialState(AT);
  state = reduce(state, { type: "toggleShore" }, at(1));
  state = reduce(state, { type: "toggleGenerator" }, at(2));
  assert.equal(state.power.generatorOn, false);
  assert.match(state.events[0].message, /disconnect shore power/i);
});

test("generator mode disconnects shore and starts the generator", () => {
  let state = createInitialState(AT);
  state = reduce(state, { type: "toggleShore" }, at(1));
  state = reduce(state, { type: "setMode", mode: "generator" }, at(2));
  assert.equal(state.mode, "generator");
  assert.equal(state.power.shoreConnected, false);
  assert.equal(state.power.generatorOn, true);
  assert.equal(derive(state).generatorActive, true);
});

test("switching out of generator mode stops the generator", () => {
  let state = createInitialState(AT);
  state = reduce(state, { type: "setMode", mode: "generator" }, at(1));
  assert.equal(state.power.generatorOn, true);
  state = reduce(state, { type: "setMode", mode: "shore" }, at(2));
  assert.equal(state.mode, "shore");
  assert.equal(state.power.generatorOn, false);
  assert.ok(state.events.some((event) => /stopped for shore mode/i.test(event.message)));

  state = reduce(state, { type: "setMode", mode: "generator" }, at(3));
  state = reduce(state, { type: "setMode", mode: "auto" }, at(4));
  assert.equal(state.mode, "auto");
  assert.equal(state.power.generatorOn, false);
  assert.ok(state.events.some((event) => /stopped for auto mode/i.test(event.message)));
});

test("manual generator start is blocked in shore mode", () => {
  let state = reduce(createInitialState(AT), { type: "setMode", mode: "shore" }, at(1));
  state = reduce(state, { type: "toggleGenerator" }, at(2));
  assert.equal(state.power.generatorOn, false);
  assert.ok(state.events.some((event) => /switch to boondock or generator/i.test(event.message)));
});

test("manual generator control is available in auto mode", () => {
  let state = reduce(createInitialState(AT), { type: "toggleGenerator" }, at(1));
  assert.equal(state.power.generatorOn, true);
  assert.equal(generatorStartReason(state), null);

  state = reduce(state, { type: "toggleGenerator" }, at(2));
  assert.equal(state.power.generatorOn, false);
  assert.equal(generatorStartReason(state), null);
});

test("shore mode without a feed raises a critical alert", () => {
  const state = reduce(createInitialState(AT), { type: "setMode", mode: "shore" }, at(1));
  assert.ok(state.alerts.some((alert) => alert.key === "shore-lost"));
  assert.equal(state.alerts[0].severity, "critical");
});

test("auto mode starts and stops the generator around battery thresholds", () => {
  let state = createInitialState(AT);
  state.power.batteryPct = 15;
  state.climate.zones.cabin.mode = "off";
  state = tick(state, at(1));
  assert.equal(state.power.generatorOn, true);

  state.power.batteryPct = 70;
  state = tick(state, at(2));
  assert.equal(state.power.generatorOn, false);
});

test("auto mode can stop a manual generator start at its threshold", () => {
  let state = reduce(createInitialState(AT), { type: "toggleGenerator" }, at(1));
  assert.equal(state.power.generatorOn, true);
  state = tick(state, at(2));
  assert.equal(state.power.generatorOn, false);
  assert.ok(state.events.some((event) => /Generator stopped\./.test(event.message)));
});

test("depleted battery shuts down the inverter and cannot restart it", () => {
  let state = createInitialState(AT);
  state.power.batteryPct = 0.2;
  state.power.inverterOn = true;
  state.power.solarW = 0;
  state.power.shoreConnected = false;
  state.climate.zones.cabin.mode = "off";
  state = tick(state, at(1));
  assert.equal(state.power.batteryPct, 0);
  assert.equal(state.power.inverterOn, false);
  assert.ok(state.events.some((event) => /depleted/i.test(event.message)));
  assert.ok(state.alerts.some((alert) => alert.key === "battery-critical"));

  state = reduce(state, { type: "toggleInverter" }, at(2));
  assert.equal(state.power.inverterOn, false);
  assert.ok(state.events.some((event) => /blocked/i.test(event.message)));
});

test("water heater is blocked without water or propane", () => {
  let state = createInitialState(AT);
  state.water.freshPct = 0;
  state = reduce(state, { type: "toggleWaterHeater" }, at(1));
  assert.equal(state.water.heaterOn, false);

  state = createInitialState(AT);
  state.propanePct = 0;
  state = reduce(state, { type: "toggleWaterHeater" }, at(2));
  assert.equal(state.water.heaterOn, false);
});

test("tanks dump only when they contain something", () => {
  let state = createInitialState(AT);
  state = reduce(state, { type: "dumpTank", tank: "grey" }, at(1));
  assert.equal(state.water.greyPct, 0);
  state = reduce(state, { type: "dumpTank", tank: "grey" }, at(2));
  assert.equal(state.water.greyPct, 0);
  state = reduce(state, { type: "dumpTank", tank: "black" }, at(3));
  assert.equal(state.water.blackPct, 0);
});

test("perimeter and night arm modes enforce entry and motion rules", () => {
  let state = createInitialState(AT);
  state.security.door = "open";
  state = reduce(state, { type: "setSecurityMode", mode: "perimeter" }, at(1));
  assert.equal(state.security.armed, "disarmed");
  assert.match(state.events[0].message, /close the entry door/i);

  state.security.door = "closed";
  state = reduce(state, { type: "setSecurityMode", mode: "perimeter" }, at(2));
  assert.equal(state.security.armed, "perimeter");
  state = reduce(state, { type: "setSensor", door: "open" }, at(3));
  assert.equal(state.security.alarm, true);
  assert.equal(state.security.siren, true);
  assert.ok(state.alerts.some((alert) => alert.key === "security-alarm"));

  state = reduce(state, { type: "silenceSiren" }, at(4));
  assert.equal(state.security.siren, false);
  assert.equal(state.security.alarm, true);
  state = reduce(state, { type: "setSecurityMode", mode: "disarmed" }, at(5));
  assert.equal(state.security.alarm, false);
  assert.equal(state.security.siren, false);
});

test("night mode treats interior motion as an alarm", () => {
  let state = createInitialState(AT);
  state = reduce(state, { type: "setSecurityMode", mode: "night" }, at(1));
  state = reduce(state, { type: "setSensor", motion: true }, at(2));
  assert.equal(state.security.alarm, true);
  assert.equal(state.security.siren, true);
});

test("check-in records only while the primary link is online", () => {
  let state = createInitialState(AT);
  state = reduce(state, { type: "setPrimaryLink", link: "cellular" }, at(1));
  state = reduce(state, { type: "checkIn" }, at(2));
  assert.equal(state.comms.checkins.length, 1);
  assert.equal(state.comms.checkins[0].link, "cellular");

  state.comms.links.cellular.online = false;
  state = reduce(state, { type: "checkIn" }, at(3));
  assert.equal(state.comms.checkins.length, 1);
  assert.ok(state.events.some((event) => /check-in failed/i.test(event.message)));
  assert.ok(state.alerts.some((alert) => alert.key === "primary-link-offline"));
});

test("coach jacks and slide interlocks respect the parking brake", () => {
  let state = createInitialState(AT);
  state.coach.parkingBrake = false;
  state = reduce(state, { type: "setJacks", position: "extended" }, at(1));
  assert.equal(state.coach.jacks, "retracted");
  state = reduce(state, { type: "setSlideOut", position: "out" }, at(2));
  assert.equal(state.coach.slideOut, "in");

  state.coach.parkingBrake = true;
  state = reduce(state, { type: "setJacks", position: "extended" }, at(3));
  state = reduce(state, { type: "setSlideOut", position: "out" }, at(4));
  assert.equal(state.coach.jacks, "extended");
  assert.equal(state.coach.slideOut, "out");
});

test("extended jacks and slide-out block parking-brake release", () => {
  let state = createInitialState(AT);
  state.coach.jacks = "extended";
  state = reduce(state, { type: "setParkingBrake", on: false }, at(1));
  assert.equal(state.coach.parkingBrake, true);

  state = createInitialState(AT);
  state.coach.slideOut = "out";
  state = reduce(state, { type: "setParkingBrake", on: false }, at(2));
  assert.equal(state.coach.parkingBrake, true);
});

test("engine and water-heater interlocks block unsafe starts", () => {
  let state = createInitialState(AT);
  state.vehicle.chassisFuelPct = 0;
  state = reduce(state, { type: "setEngine", on: true }, at(1));
  assert.equal(state.vehicle.engineOn, false);

  state = createInitialState(AT);
  state.propanePct = 0;
  state = reduce(state, { type: "toggleWaterHeater" }, at(2));
  assert.equal(state.water.heaterOn, false);
});

test("every blocked condition records its code and audit message", () => {
  const waterShutoff = (state) => { state.water.shutoff = true; };
  const noParkingBrake = (state) => { state.coach.parkingBrake = false; };
  const jacksExtended = (state) => { state.coach.jacks = "extended"; };
  const slideOut = (state) => { state.coach.slideOut = "out"; };
  const engineRunning = (state) => { state.vehicle.engineOn = true; };
  const cases = [
    {
      code: BLOCKED_CODES.generator,
      message: "Generator blocked: disconnect shore power first.",
      setup: (state) => { state.power.shoreConnected = true; },
      action: { type: "toggleGenerator" },
    },
    {
      code: BLOCKED_CODES.generator,
      message: "Generator blocked: switch to boondock or generator mode first.",
      setup: (state) => { state.mode = "shore"; },
      action: { type: "toggleGenerator" },
    },
    {
      code: BLOCKED_CODES.generator,
      message: "Generator blocked: fuel is too low.",
      setup: (state) => { state.power.fuelPct = 0; },
      action: { type: "toggleGenerator" },
    },
    {
      code: BLOCKED_CODES.generator,
      message: "Generator blocked: fuel is too low.",
      setup: (state) => { state.power.fuelPct = 0; },
      action: { type: "setMode", mode: "generator" },
    },
    {
      code: BLOCKED_CODES.inverter,
      message: "Inverter blocked: battery is depleted.",
      setup: (state) => { state.power.inverterOn = false; state.power.batteryPct = 0; },
      action: { type: "toggleInverter" },
    },
    {
      code: BLOCKED_CODES.pump,
      message: "Water pump blocked: emergency water shutoff is active.",
      setup: (state) => { state.water.pumpOn = false; state.water.shutoff = true; },
      action: { type: "togglePump" },
    },
    {
      code: BLOCKED_CODES.waterHeater,
      message: "Water heater blocked: no open water supply.",
      setup: waterShutoff,
      action: { type: "toggleWaterHeater" },
    },
    {
      code: BLOCKED_CODES.waterHeater,
      message: "Water heater blocked: propane is too low.",
      setup: (state) => { state.propanePct = 0; },
      action: { type: "toggleWaterHeater" },
    },
    {
      code: BLOCKED_CODES.valve,
      message: "Valve blocked: restore the emergency water shutoff first.",
      setup: waterShutoff,
      action: { type: "setWaterValve", valve: "fresh", open: true },
    },
    {
      code: BLOCKED_CODES.engine,
      message: "Engine start blocked: chassis fuel is too low.",
      setup: (state) => { state.vehicle.chassisFuelPct = 0; },
      action: { type: "setEngine", on: true },
    },
    {
      code: BLOCKED_CODES.engine,
      message: "Engine start blocked: set the parking brake first.",
      setup: noParkingBrake,
      action: { type: "setEngine", on: true },
    },
    {
      code: BLOCKED_CODES.engine,
      message: "Engine start blocked: retract the leveling jacks first.",
      setup: jacksExtended,
      action: { type: "setEngine", on: true },
    },
    {
      code: BLOCKED_CODES.engine,
      message: "Engine start blocked: retract the slide-out first.",
      setup: slideOut,
      action: { type: "setEngine", on: true },
    },
    {
      code: BLOCKED_CODES.parkingBrake,
      message: "Parking brake blocked: retract the jacks first.",
      setup: jacksExtended,
      action: { type: "setParkingBrake", on: false },
    },
    {
      code: BLOCKED_CODES.parkingBrake,
      message: "Parking brake blocked: retract the slide first.",
      setup: slideOut,
      action: { type: "setParkingBrake", on: false },
    },
    {
      code: BLOCKED_CODES.jacks,
      message: "Jacks blocked: set the parking brake first.",
      setup: noParkingBrake,
      action: { type: "setJacks", position: "extended" },
    },
    {
      code: BLOCKED_CODES.jacks,
      message: "Jacks blocked: stop the engine before extending.",
      setup: engineRunning,
      action: { type: "setJacks", position: "extended" },
    },
    {
      code: BLOCKED_CODES.slideOut,
      message: "Slide-out blocked: set the parking brake first.",
      setup: noParkingBrake,
      action: { type: "setSlideOut", position: "out" },
    },
    {
      code: BLOCKED_CODES.slideOut,
      message: "Slide-out blocked: stop the engine before extending.",
      setup: engineRunning,
      action: { type: "setSlideOut", position: "out" },
    },
    {
      code: BLOCKED_CODES.dump,
      message: "Dump blocked: grey valve is closed.",
      setup: (state) => { state.water.valves.grey = false; },
      action: { type: "dumpTank", tank: "grey" },
    },
    {
      code: BLOCKED_CODES.dump,
      message: "Dump blocked: black valve is closed.",
      setup: (state) => { state.water.valves.black = false; },
      action: { type: "dumpTank", tank: "black" },
    },
    {
      code: BLOCKED_CODES.dump,
      message: "Dump blocked: tank is empty.",
      setup: (state) => { state.water.blackPct = 0; },
      action: { type: "dumpTank", tank: "black" },
    },
    {
      code: BLOCKED_CODES.security,
      message: "Arm blocked: close the entry door first.",
      setup: (state) => { state.security.door = "open"; },
      action: { type: "setSecurityMode", mode: "perimeter" },
    },
    {
      code: BLOCKED_CODES.security,
      message: "Arm blocked: interior motion is active.",
      setup: (state) => { state.security.motion = true; },
      action: { type: "setSecurityMode", mode: "night" },
    },
    {
      code: BLOCKED_CODES.draft,
      message: "Draft not saved: message is empty.",
      setup: () => {},
      action: { type: "queueMessage", text: "   " },
    },
  ];

  for (const { code, message, setup, action } of cases) {
    const state = createInitialState(AT);
    setup(state);
    const next = reduce(state, action, at(1));
    const event = blockedEvent(next, code);
    assert.equal(event?.code, code, `${action.type} did not record ${code}`);
    assert.equal(event?.message, message, `${action.type} changed its audit message`);
  }
});

test("an empty message draft is refused with an audit event", () => {
  const state = reduce(
    createInitialState(AT),
    { type: "queueMessage", text: "   " },
    at(1),
  );
  assert.equal(state.comms.outbox.length, 0);
  const event = blockedEvent(state, BLOCKED_CODES.draft);
  assert.equal(event?.message, "Draft not saved: message is empty.");
});

test("clearing the event history leaves an audit record", () => {
  let state = createInitialState(AT);
  state = reduce(state, { type: "clearEvents" }, at(1));
  assert.equal(state.events.length, 1);
  assert.equal(state.events[0].code, BLOCKED_CODES.eventsCleared);
  assert.equal(state.events[0].severity, "warning");
  assert.equal(state.events[0].message, "Event history cleared.");

  const reloaded = normalizeState(JSON.parse(JSON.stringify(state)), at(2));
  assert.equal(reloaded.events.length, 1);
  assert.equal(reloaded.events[0].code, BLOCKED_CODES.eventsCleared);
});

test("blocked codes keep their persisted names", () => {
  assert.deepEqual(BLOCKED_CODES, {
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
});

test("blocked event codes survive a state reload", () => {
  let state = createInitialState(AT);
  state.vehicle.chassisFuelPct = 0;
  state = reduce(state, { type: "setEngine", on: true }, at(1));

  const reloaded = normalizeState(JSON.parse(JSON.stringify(state)), at(2));
  const event = blockedEvent(reloaded, BLOCKED_CODES.engine);
  assert.equal(event?.code, BLOCKED_CODES.engine);
  assert.equal(event?.message, "Engine start blocked: chassis fuel is too low.");
});

test("independent safety sensors raise critical alerts", () => {
  let state = createInitialState(AT);
  state = reduce(
    state,
    { type: "setSafetySensor", sensor: "smoke", active: true },
    at(1),
  );
  assert.equal(state.safety.smoke, true);
  assert.equal(state.safety.connected.smoke, true);
  assert.ok(state.alerts.some((alert) => alert.key === "smoke-alarm" && alert.severity === "critical"));
  assert.ok(state.events.some((event) => /smoke/i.test(event.message)));
});

test("an active safety alarm stays visible through a lost feed", () => {
  let state = createInitialState(AT);
  state.safety.smoke = true;
  state = normalizeState(state, at(1));
  assert.equal(state.safety.connected.smoke, false);
  assert.ok(state.alerts.some((alert) => alert.key === "smoke-alarm" && alert.severity === "critical"));
});

test("a stale safety feed fails closed instead of staying all-clear", () => {
  let state = createInitialState(AT);
  state = reduce(
    state,
    { type: "setSafetySensor", sensor: "co", active: false },
    at(1),
  );
  assert.equal(state.safety.connected.co, true);
  assert.ok(!state.alerts.some((alert) => alert.key === "safety-offline"));

  state = normalizeState(state, at(1) + SAFETY_STALE_MS + 1);
  assert.equal(state.safety.connected.co, false);
  assert.ok(state.alerts.some((alert) => alert.key === "safety-offline"));
});

test("tire pressure and battery temperature raise alerts at the limits", () => {
  let state = createInitialState(AT);
  state.coach.tires.frontLeft = 35;
  state.power.batteryTempF = 121;
  state = normalizeState(state, AT);
  assert.ok(state.alerts.some((alert) => alert.key === "tire-critical"));
  assert.ok(state.alerts.some((alert) => alert.key === "battery-hot"));
});

test("climate zones keep independent targets and modes", () => {
  let state = createInitialState(AT);
  assert.equal(state.climate.zones.cabin.mode, "auto");
  assert.equal(state.climate.zones.bedroom.mode, "off");
  assert.equal(state.climate.zones.garage.mode, "off");
  assert.deepEqual(
    [state.climate.zones.cabin.priority, state.climate.zones.bedroom.priority, state.climate.zones.garage.priority],
    [1, 2, 3],
  );
  state = reduce(state, { type: "setClimateZone", zone: "bedroom" }, at(1));
  state = reduce(state, { type: "setClimateMode", mode: "cool" }, at(2));
  state = reduce(state, { type: "setTarget", targetF: 72 }, at(3));
  assert.equal(state.climate.activeZone, "bedroom");
  assert.equal(state.climate.zones.bedroom.mode, "cool");
  assert.equal(state.climate.zones.bedroom.targetF, 72);
  assert.equal(state.climate.zones.cabin.mode, "auto");
  assert.equal(state.climate.zones.cabin.targetF, 68);
});

test("setting a climate priority swaps the displaced zone", () => {
  let state = createInitialState(AT);
  state = reduce(
    state,
    { type: "setClimatePriority", zone: "garage", priority: 1 },
    at(1),
  );
  assert.equal(state.climate.zones.garage.priority, 1);
  assert.equal(state.climate.zones.cabin.priority, 3);
  assert.equal(state.climate.zones.bedroom.priority, 2);
});

test("overload shedding drops lower-priority climate zones first", () => {
  const state = createInitialState(AT);
  state.power.batteryPct = 50;
  state.power.solarW = 0;
  state.power.inverterLimitW = 800;
  state.power.loadShedding = true;
  state.climate.zones.cabin.mode = "cool";
  state.climate.zones.bedroom.mode = "cool";
  state.climate.zones.garage.mode = "cool";
  state.climate.zones.cabin.targetF = 60;
  state.climate.zones.bedroom.targetF = 60;
  state.climate.zones.garage.targetF = 60;

  const derived = derive(state);
  assert.deepEqual(derived.hvac.activeZones, ["cabin"]);
  assert.equal(derived.hvac.zones.cabin.active, true);
  assert.equal(derived.hvac.zones.bedroom.shed, true);
  assert.equal(derived.hvac.zones.garage.shed, true);
  assert.deepEqual(derived.hvac.shedZones, ["garage", "bedroom"]);
  assert.equal(derived.hvac.totalW, 480);
  assert.ok(derived.shedLoads.includes("Bedroom climate"));
  assert.ok(derived.shedLoads.includes("Garage climate"));
});

test("a non-default priority order controls which zone is kept", () => {
  const state = createInitialState(AT);
  state.power.batteryPct = 50;
  state.power.solarW = 0;
  state.power.inverterLimitW = 800;
  state.power.loadShedding = true;
  state.climate.zones.garage.priority = 1;
  state.climate.zones.cabin.priority = 3;
  for (const key of ["cabin", "bedroom", "garage"]) {
    state.climate.zones[key].mode = "cool";
    state.climate.zones[key].targetF = 60;
  }

  const derived = derive(state);
  assert.deepEqual(derived.hvac.activeZones, ["garage"]);
  assert.deepEqual(derived.hvac.shedZones, ["cabin", "bedroom"]);
  assert.equal(derived.hvac.zones.garage.active, true);
  assert.equal(derived.hvac.zones.cabin.shed, true);
  assert.equal(derived.hvac.totalW, 480);
});

test("single-zone overload keeps the original all-off behavior", () => {
  const state = createInitialState(AT);
  state.power.batteryPct = 50;
  state.power.solarW = 0;
  state.power.inverterLimitW = 500;
  state.power.loadShedding = true;
  state.climate.zones.cabin.mode = "cool";
  state.climate.zones.cabin.targetF = 60;

  const derived = derive(state);
  assert.deepEqual(derived.hvac.activeZones, []);
  assert.equal(derived.hvac.totalW, 0);
  assert.deepEqual(derived.hvac.shedZones, ["cabin"]);
  assert.deepEqual(derived.shedLoads, ["HVAC and AC outlets"]);
});

test("the last climate zone is kept before shedding AC outlets", () => {
  const state = createInitialState(AT);
  state.power.batteryPct = 50;
  state.power.solarW = 0;
  state.power.inverterLimitW = 700;
  state.power.loadShedding = true;
  state.climate.zones.cabin.mode = "cool";
  state.climate.zones.bedroom.mode = "cool";
  state.climate.zones.cabin.targetF = 60;
  state.climate.zones.bedroom.targetF = 60;

  const derived = derive(state);
  assert.deepEqual(derived.hvac.activeZones, ["cabin"]);
  assert.deepEqual(derived.hvac.shedZones, ["bedroom"]);
  assert.ok(derived.shedLoads.includes("AC outlets"));
  assert.equal(derived.hvac.totalW, 480);
  assert.equal(derived.loadW, 575);
});

test("vehicle engine charges the house and requires the parking brake", () => {
  let state = createInitialState(AT);
  state = reduce(state, { type: "setParkingBrake", on: false }, at(1));
  state = reduce(state, { type: "setEngine", on: true }, at(2));
  assert.equal(state.vehicle.engineOn, false);
  state = reduce(state, { type: "setParkingBrake", on: true }, at(3));
  state = reduce(state, { type: "setEngine", on: true }, at(4));
  assert.equal(state.vehicle.engineOn, true);
  assert.equal(derive(state).alternatorW, 800);
  state = tick(state, at(3_600_000));
  assert.ok(state.vehicle.hours > 0);
});

test("emergency water shutoff closes the pump and valves and blocks dumps", () => {
  let state = createInitialState(AT);
  state = reduce(state, { type: "setWaterShutoff", on: true }, at(1));
  assert.equal(state.water.shutoff, true);
  assert.equal(state.water.pumpOn, false);
  assert.equal(state.water.valves.fresh, false);
  const grey = state.water.greyPct;
  state = reduce(state, { type: "dumpTank", tank: "grey" }, at(2));
  assert.equal(state.water.greyPct, grey);
  state = reduce(state, { type: "setWaterShutoff", on: false }, at(3));
  state = reduce(state, { type: "setWaterValve", valve: "grey", open: true }, at(4));
  state = reduce(state, { type: "dumpTank", tank: "grey" }, at(5));
  assert.equal(state.water.greyPct, 0);
});

test("low battery sheds HVAC load and raises a clear alert", () => {
  const state = createInitialState(AT);
  state.power.batteryPct = 15;
  state.power.inverterOn = true;
  const derived = derive(state);
  assert.ok(derived.shedLoads.length > 0);
  assert.deepEqual(derived.hvac.shedZones, ["cabin"]);
  assert.deepEqual(derived.shedLoads, ["HVAC and AC outlets"]);
  assert.ok(derived.alerts.some((alert) => alert.key === "load-shed"));
});

test("low battery sheds every active climate zone", () => {
  const state = createInitialState(AT);
  state.power.batteryPct = 15;
  state.climate.zones.cabin.mode = "cool";
  state.climate.zones.bedroom.mode = "cool";
  state.climate.zones.cabin.targetF = 60;
  state.climate.zones.bedroom.targetF = 60;

  const derived = derive(state);
  assert.deepEqual(derived.hvac.activeZones, []);
  assert.deepEqual(derived.hvac.shedZones, ["bedroom", "cabin"]);
  assert.ok(derived.shedLoads.includes("AC outlets"));
  assert.equal(derived.hvac.totalW, 0);
});

test("local message drafts do not claim to transmit", () => {
  let state = createInitialState(AT);
  state = reduce(
    state,
    { type: "queueMessage", to: "Base", channel: "cellular", text: "Arrived safely." },
    at(1),
  );
  assert.equal(state.comms.outbox.length, 1);
  assert.equal(state.comms.outbox[0].text, "Arrived safely.");
  state = reduce(state, { type: "deleteMessage", id: state.comms.outbox[0].id }, at(2));
  assert.equal(state.comms.outbox.length, 0);
});

test("security zones can be disabled independently", () => {
  let state = createInitialState(AT);
  state = reduce(state, { type: "setSecurityZone", zone: "entry", enabled: false }, at(1));
  state = reduce(state, { type: "setSecurityMode", mode: "perimeter" }, at(2));
  state = reduce(state, { type: "setSensor", door: "open" }, at(3));
  assert.equal(state.security.alarm, false);
  state = reduce(state, { type: "setSecurityZone", zone: "entry", enabled: true }, at(4));
  assert.equal(state.security.alarm, true);
});

test("settings are bounded and persisted through normalization", () => {
  let state = createInitialState(AT);
  state = reduce(
    state,
    {
      type: "updateSettings",
      settings: {
        batteryKwh: 40,
        freshGal: 4,
        greyGal: 100,
        blackGal: 200,
        fuelCapacityGal: 1000,
      },
    },
    at(1),
  );
  assert.equal(state.power.batteryKwh, 40);
  assert.equal(state.water.freshGal, 5);
  assert.equal(state.water.greyGal, 100);
  assert.equal(state.water.blackGal, 100);
  assert.equal(state.power.fuelCapacityGal, 100);
});

test("every setting field is clamped by the shared schema", () => {
  const low = { loadShedding: false };
  const high = { loadShedding: true };
  for (const field of SETTING_FIELDS) {
    if (field.type !== "number") continue;
    low[field.key] = field.min - 1000;
    high[field.key] = field.max + 1000;
  }

  let state = reduce(createInitialState(AT), { type: "updateSettings", settings: low }, at(1));
  for (const field of SETTING_FIELDS) {
    if (field.type === "number") {
      assert.equal(state[field.group][field.key], field.min, field.key);
    }
  }
  assert.equal(state.power.loadShedding, false);

  state = reduce(createInitialState(AT), { type: "updateSettings", settings: high }, at(2));
  for (const field of SETTING_FIELDS) {
    if (field.type === "number") {
      assert.equal(state[field.group][field.key], field.max, field.key);
    }
  }
  assert.equal(state.power.loadShedding, true);
});

test("unknown actions are rejected", () => {
  assert.throws(
    () => reduce(createInitialState(AT), { type: "openPodBayDoors" }, AT),
    /unknown action/i,
  );
});

test("the load breakdown adds up to the total load", () => {
  let state = createInitialState(AT);
  let derived = derive(state);
  assert.ok(
    Math.abs(
      derived.loadBreakdown.baseW +
        derived.loadBreakdown.climateW +
        derived.loadBreakdown.outletsW -
        derived.loadW,
    ) < 0.001,
  );

  state.power.batteryPct = 0;
  state.power.shoreConnected = false;
  state.power.generatorOn = false;
  state.power.inverterOn = false;
  derived = derive(state);
  assert.equal(derived.loadW, 0);
  assert.equal(
    derived.loadBreakdown.baseW +
      derived.loadBreakdown.climateW +
      derived.loadBreakdown.outletsW,
    0,
  );
});

test("humidity drifts toward outside and clamps bad values", () => {
  let state = createInitialState(AT);
  const before = state.climate.zones.cabin.humidity;
  state.climate.outsideHumidity = 90;
  state = tick(state, at(3600));
  assert.ok(state.climate.zones.cabin.humidity > before);
  assert.ok(state.climate.zones.cabin.humidity <= 100);

  state.climate.zones.cabin.humidity = Number.NaN;
  state = tick(state, at(7200));
  assert.ok(Number.isFinite(state.climate.zones.cabin.humidity));
});

test("reported humidity is not changed by the simulator", () => {
  let state = createInitialState(AT);
  const before = state.climate.zones.cabin.humidity;
  state.climate.humidityReported = true;
  state.climate.outsideHumidity = 90;
  state = tick(state, at(3600));
  assert.equal(state.climate.zones.cabin.humidity, before);
});

test("tick does not mutate its input", () => {
  const state = createInitialState(AT);
  const before = JSON.stringify(state);
  tick(state, at(10));
  assert.equal(JSON.stringify(state), before);
});

test("closing the last water supply stops the heater", () => {
  let state = createInitialState(AT);
  state = reduce(state, { type: "toggleWaterHeater" }, at(1));
  assert.equal(state.water.heaterOn, true);
  state = reduce(
    state,
    { type: "setWaterValve", valve: "fresh", open: false },
    at(2),
  );
  assert.equal(state.water.heaterOn, false);
  assert.ok(
    state.events.some((event) => /no open water supply/i.test(event.message)),
  );
});

test("an inconsistent shutoff state can still turn the pump off", () => {
  let state = createInitialState(AT);
  state.water.pumpOn = true;
  state.water.shutoff = true;
  state = reduce(state, { type: "togglePump" }, at(1));
  assert.equal(state.water.pumpOn, false);
});

test("city water is a second supply and fresh draw fills grey", () => {
  let state = createInitialState(AT);
  const fresh = state.water.freshPct;
  state = tick(state, at(3600));
  assert.ok(state.water.freshPct < fresh);
  assert.ok(state.water.greyPct > 24);

  state = createInitialState(AT);
  state.water.valves.fresh = false;
  state.water.valves.city = true;
  state = reduce(state, { type: "toggleWaterHeater" }, at(2));
  assert.equal(state.water.heaterOn, true);
  const before = state.water.freshPct;
  state = tick(state, at(7200));
  assert.equal(state.water.freshPct, before);
  assert.ok(state.water.greyPct > 24);
});

test("device loads change the power model", () => {
  let state = createInitialState(AT);
  state.climate.zones.cabin.mode = "off";
  state.climate.zones.bedroom.mode = "off";
  state.climate.zones.garage.mode = "off";
  const before = derive(state).loadW;
  state = reduce(state, { type: "toggleDevice", device: "cabinLights" }, at(1));
  state = reduce(state, { type: "toggleDevice", device: "ventFan" }, at(2));
  assert.equal(derive(state).deviceLoadW, 43);
  assert.equal(derive(state).loadW, before + 43);
});

test("telemetry alternator output is used when the engine is running", () => {
  let state = createInitialState(AT);
  state.coach.parkingBrake = true;
  state = reduce(state, { type: "setEngine", on: true }, at(1));
  assert.equal(derive(state).alternatorW, 800);
  state.vehicle.alternatorW = 2400;
  assert.equal(derive(state).alternatorW, 2400);
});

test("storage zone monitors its own sensor", () => {
  let state = createInitialState(AT);
  state = reduce(state, { type: "setSecurityMode", mode: "perimeter" }, at(1));
  state = reduce(
    state,
    { type: "setSecurityZone", zone: "storage", enabled: true },
    at(2),
  );
  state = reduce(state, { type: "setSensor", storageOpen: true }, at(3));
  assert.equal(state.security.alarm, true);
  state = reduce(state, { type: "setSensor", storageOpen: false }, at(4));
  assert.equal(state.security.alarm, true, "alarm stays latched until disarmed");
});

test("engine temperature can reach the high-temperature alert", () => {
  let state = createInitialState(AT);
  state.vehicle.engineOn = true;
  state.vehicle.alternatorW = 800;
  // Each tick advances at most 60 seconds by design, so run enough simulated
  // minutes to reach the coolant limit instead of jumping the clock.
  for (let minute = 1; minute <= 800; minute += 1) {
    state = tick(state, AT + minute * 60 * 1000);
  }
  assert.ok(state.vehicle.engineTempF >= 230);
  assert.ok(derive(state).alerts.some((alert) => alert.key === "engine-hot"));
});

test("engine start is blocked by extended jacks or slide-out", () => {
  let state = createInitialState(AT);
  state.coach.jacks = "extended";
  state = reduce(state, { type: "setEngine", on: true }, at(1));
  assert.equal(state.vehicle.engineOn, false);

  state = createInitialState(AT);
  state.coach.slideOut = "out";
  state = reduce(state, { type: "setEngine", on: true }, at(2));
  assert.equal(state.vehicle.engineOn, false);
});

test("jacks and slide-out cannot extend while the engine runs", () => {
  let state = createInitialState(AT);
  state = reduce(state, { type: "setEngine", on: true, confirmation: "START ENGINE" }, at(1));
  assert.equal(state.vehicle.engineOn, true);
  state = reduce(state, { type: "setJacks", position: "extended" }, at(2));
  assert.equal(state.coach.jacks, "retracted");
  state = reduce(state, { type: "setSlideOut", position: "out" }, at(3));
  assert.equal(state.coach.slideOut, "in");
});

test("heating does not run without propane", () => {
  const state = createInitialState(AT);
  state.propanePct = 0;
  state.climate.zones.cabin.mode = "heat";
  state.climate.zones.cabin.targetF = 75;
  state.climate.zones.cabin.insideF = 60;
  const derived = derive(state);
  assert.equal(derived.hvac.active, false);
  assert.equal(derived.hvac.totalW, 0);
  assert.ok(derived.alerts.some((alert) => alert.key === "heat-no-propane"));
});