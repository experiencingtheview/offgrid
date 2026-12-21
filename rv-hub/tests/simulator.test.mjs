import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { createAdapter, createDemoController } from "../examples/controller-adapter.mjs";
import { createInitialState, derive } from "../js/state.js";
import {
  SIMULATED_LABEL,
  applyScenario,
  listScenarios,
} from "../js/simulator.js";
import { createHub } from "../server.mjs";

const AT = Date.parse("2026-01-01T12:00:00.000Z");

async function listen(hub) {
  await new Promise((resolve) => hub.server.listen(0, "127.0.0.1", resolve));
  return `http://127.0.0.1:${hub.server.address().port}`;
}

async function remove(dir) {
  await rm(dir, { recursive: true, force: true });
}

test("simulator scenarios cover temperature, water, battery, solar, motion and tanks", () => {
  assert.equal(SIMULATED_LABEL, "SIMULATED");
  const scenarios = listScenarios();
  assert.ok(scenarios.length >= 4);
  for (const scenario of scenarios) {
    assert.equal(scenario.simulated, true);
    const state = applyScenario(createInitialState(AT), scenario.id, AT);
    assert.equal(state.simulated, true);
    assert.equal(typeof state.climate.outsideF, "number");
    assert.equal(typeof state.climate.zones.cabin.insideF, "number");
    assert.equal(typeof state.water.freshPct, "number");
    assert.equal(typeof state.water.greyPct, "number");
    assert.equal(typeof state.water.blackPct, "number");
    assert.equal(typeof state.power.batteryPct, "number");
    assert.equal(typeof state.power.solarW, "number");
    assert.equal(typeof state.security.motion, "boolean");
    assert.equal(typeof state.propanePct, "number");
    assert.ok(
      state.events.some(
        (event) =>
          event.message.startsWith("SIMULATED scenario loaded") &&
          event.message.includes(scenario.label),
      ),
    );
    // Derived alerts are still produced, and the UI labels them simulated.
    assert.ok(Array.isArray(derive(state).alerts));
  }
});

test("low-battery scenario shows a low battery and motion scenario shows motion", () => {
  const low = applyScenario(createInitialState(AT), "low-battery", AT);
  assert.equal(low.power.batteryPct, 14);
  const motion = applyScenario(createInitialState(AT), "night-motion", AT);
  assert.equal(motion.security.motion, true);
  assert.equal(motion.security.armed, "night");
});

test("an unknown scenario is refused", () => {
  assert.throws(
    () => applyScenario(createInitialState(AT), "no-such-scenario", AT),
    /unknown simulator scenario/,
  );
});

test("simulated scenario API works and labels state and history SIMULATED", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-sim-"));
  const hub = await createHub({ dataDir: dir, tickMs: 0 });
  try {
    const base = await listen(hub);
    const list = await (await fetch(`${base}/api/simulator/scenarios`)).json();
    assert.equal(list.simulated, true);
    assert.equal(list.label, "SIMULATED");
    assert.ok(list.scenarios.length >= 4);

    const response = await fetch(`${base}/api/simulator/scenario`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ id: "tanks-full" }),
    });
    assert.equal(response.status, 200);
    const body = await response.json();
    assert.equal(body.simulated, true);
    assert.equal(body.state.simulated, true);
    assert.equal(body.state.water.greyPct, 88);
    assert.equal(body.state.water.blackPct, 82);

    const history = await (await fetch(`${base}/api/history?range=24h`)).json();
    assert.equal(history.simulated, true);
    assert.ok(history.points.length >= 1);

    const bad = await fetch(`${base}/api/simulator/scenario`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ id: "unknown" }),
    });
    assert.equal(bad.status, 400);

    await hub.close();
    const saved = JSON.parse(await readFile(join(dir, "history.json"), "utf8"));
    assert.equal(saved.simulated, true);
    assert.ok(saved.samples.every((sample) => sample.simulated === true));
    const savedState = JSON.parse(await readFile(join(dir, "state.json"), "utf8"));
    assert.equal(savedState.simulated, true);
  } finally {
    await remove(dir);
  }
});

test("hardware mode refuses simulator scenarios and never loads simulated records", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-sim-real-"));
  const baseAdapter = createAdapter(createDemoController());
  const adapter = {
    name: "real-controller",
    simulated: false,
    async read() {
      throw new Error("controller offline");
    },
    write: (action, next) => baseAdapter.write(action, next),
  };
  // Simulated files from an earlier demo must not leak into real records.
  await writeFile(
    join(dir, "state.json"),
    JSON.stringify({ ...createInitialState(AT), simulated: true }),
    "utf8",
  );
  await writeFile(
    join(dir, "history.json"),
    JSON.stringify({
      version: 1,
      simulated: true,
      samples: [
        {
          at: new Date(AT).toISOString(),
          simulated: true,
          batteryPct: 99,
          solarW: 1,
          loadW: 1,
          freshPct: 1,
          greyPct: 1,
          blackPct: 1,
          cabinF: 70,
          bedroomF: 70,
          garageF: 70,
          outsideF: 70,
          batteryTempF: 70,
        },
      ],
    }),
    "utf8",
  );
  const hub = await createHub({ dataDir: dir, tickMs: 0, adapter });
  try {
    const base = await listen(hub);
    const scenarios = await (await fetch(`${base}/api/simulator/scenarios`)).json();
    assert.equal(scenarios.simulated, false);
    assert.deepEqual(scenarios.scenarios, []);

    const refused = await fetch(`${base}/api/simulator/scenario`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ id: "low-battery" }),
    });
    assert.equal(refused.status, 409);

    const state = await (await fetch(`${base}/api/state`)).json();
    assert.equal(state.simulated, false);
    assert.ok(
      !state.events.some((event) => event.message.startsWith("SIMULATED scenario")),
    );
    const history = await (await fetch(`${base}/api/history?range=24h`)).json();
    assert.equal(history.simulated, false);
    assert.equal(history.points.length, 0, "simulated history is not shown as real");
  } finally {
    await hub.close();
    await remove(dir);
  }
});
