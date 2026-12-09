import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { telemetryGroups } from "../js/adapter.js";
import { TELEMETRY_GROUP_KEYS } from "../js/model/core.js";
import { createHub, loadAdapterFromModule } from "../server.mjs";
import {
  createAdapter,
  createDemoController,
} from "../examples/controller-adapter.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));

test("example adapter maps every telemetry field", async () => {
  const controller = createDemoController();
  Object.assign(controller.battery, {
    soc: 42,
    solarW: 310,
    shoreConnected: true,
    generatorOn: true,
    generatorW: 1250,
    fuelPct: 47,
    inverterOn: false,
    tempF: 81,
  });
  controller.water = {
    freshPct: 51,
    greyPct: 22,
    blackPct: 7,
    pumpOn: true,
    heaterOn: true,
    valves: { fresh: false, city: true, grey: false, black: true },
    shutoff: false,
  };
  controller.climate = {
    outsideF: 44,
    zones: { cabin: 71, bedroom: 66, garage: 52 },
  };
  controller.security = { door: "open", motion: true, storageOpen: true };
  controller.safety = {
    smoke: false,
    co: true,
    propaneLeak: false,
    waterLeak: true,
  };
  controller.coach = {
    parkingBrake: false,
    jacks: "extended",
    slideOut: "out",
    tires: { frontLeft: 61, frontRight: 62, rearLeft: 63, rearRight: 64 },
  };
  controller.vehicle = {
    engineOn: true,
    tempF: 203,
    alternatorW: 900,
    fuelPct: 63,
    odometerMi: 19001,
    batteryV: 13.1,
    hours: 131,
  };
  controller.comms = {
    starlink: { online: false, quality: 0, dataGb: 0 },
    cellular: { online: true, quality: 3, dataGb: 7.5 },
    wifi: { online: true, quality: 2, dataGb: 1.5 },
    radio: { online: false, quality: 0, dataGb: 0 },
  };
  controller.propanePct = 37;

  const snapshot = await createAdapter(controller).read();
  assert.deepEqual(snapshot, {
    power: {
      batteryPct: 42,
      solarW: 310,
      shoreConnected: true,
      generatorOn: true,
      generatorW: 1250,
      fuelPct: 47,
      inverterOn: false,
      batteryTempF: 81,
    },
    water: {
      freshPct: 51,
      greyPct: 22,
      blackPct: 7,
      pumpOn: true,
      heaterOn: true,
      valves: { fresh: false, city: true, grey: false, black: true },
      shutoff: false,
    },
    climate: {
      outsideF: 44,
      zones: {
        cabin: { insideF: 71 },
        bedroom: { insideF: 66 },
        garage: { insideF: 52 },
      },
    },
    security: { door: "open", motion: true, storageOpen: true },
    safety: { smoke: false, co: true, propaneLeak: false, waterLeak: true },
    coach: {
      parkingBrake: false,
      jacks: "extended",
      slideOut: "out",
      tires: { frontLeft: 61, frontRight: 62, rearLeft: 63, rearRight: 64 },
    },
    vehicle: {
      engineOn: true,
      engineTempF: 203,
      alternatorW: 900,
      chassisFuelPct: 63,
      odometerMi: 19001,
      batteryV: 13.1,
      hours: 131,
    },
    comms: {
      links: {
        starlink: { online: false, quality: 0, dataGb: 0 },
        cellular: { online: true, quality: 3, dataGb: 7.5 },
        wifi: { online: true, quality: 2, dataGb: 1.5 },
        radio: { online: false, quality: 0, dataGb: 0 },
      },
    },
    propanePct: 37,
  });
  assert.deepEqual(telemetryGroups(snapshot), TELEMETRY_GROUP_KEYS);
});

test("example adapter loads from the documented module path", async () => {
  const adapter = await loadAdapterFromModule("examples/controller-adapter.mjs", {
    baseDir: join(HERE, ".."),
  });
  assert.equal(adapter.name, "example-controller");
  assert.equal(typeof adapter.write, "function");
  assert.deepEqual(telemetryGroups(await adapter.read()), TELEMETRY_GROUP_KEYS);
});

test("example adapter maps every command through the hub", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-example-"));
  const controller = createDemoController();
  controller.battery.generatorOn = true;
  const hub = await createHub({
    dataDir: dir,
    tickMs: 10,
    adapter: createAdapter(controller),
  });
  try {
    await new Promise((resolve) => hub.server.listen(0, "127.0.0.1", resolve));
    const base = `http://127.0.0.1:${hub.server.address().port}`;
    let health = null;
    for (let attempt = 0; attempt < 50; attempt += 1) {
      await new Promise((resolve) => setTimeout(resolve, 20));
      health = await (await fetch(`${base}/api/health`)).json();
      if (health.telemetry.complete) break;
    }
    assert.equal(health.telemetry.adapter, "example-controller");
    assert.equal(health.telemetry.complete, true);

    const send = async (action) => {
      const response = await fetch(`${base}/api/action`, {
        method: "POST",
        headers: { "content-type": "application/json", origin: base },
        body: JSON.stringify(action),
      });
      assert.equal(response.status, 200, action.type);
      await response.json();
    };

    await send({ type: "toggleShore" });
    assert.equal(controller.battery.shoreConnected, true);
    assert.equal(controller.battery.generatorOn, false);

    await send({ type: "togglePump" });
    assert.equal(controller.water.pumpOn, true);

    await send({ type: "toggleWaterHeater" });
    assert.equal(controller.water.heaterOn, true);

    await send({
      type: "setWaterValve",
      valve: "fresh",
      open: false,
      confirmation: "SET VALVE",
    });
    assert.equal(controller.water.valves.fresh, false);
    assert.equal(controller.water.heaterOn, false);

    await send({ type: "setSlideOut", position: "out", confirmation: "MOVE SLIDE" });
    assert.equal(controller.coach.slideOut, "out");

    await send({ type: "setJacks", position: "extended", confirmation: "MOVE JACKS" });
    assert.equal(controller.coach.jacks, "extended");
  } finally {
    await hub.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("example adapter rejects an unmapped command", async () => {
  const adapter = createAdapter(createDemoController());
  await assert.rejects(
    () => adapter.write({ type: "toggleGenerator" }, {}),
    /does not map action: toggleGenerator/,
  );
});

test("example adapter copies dependent heater state", async () => {
  const controller = createDemoController();
  controller.water.heaterOn = true;
  const adapter = createAdapter(controller);
  await adapter.write(
    { type: "togglePump" },
    { water: { pumpOn: false, heaterOn: false } },
  );
  assert.equal(controller.water.pumpOn, false);
  assert.equal(controller.water.heaterOn, false);
});
