import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { createHub } from "../server.mjs";

async function listen(hub) {
  await new Promise((resolve) => hub.server.listen(0, "127.0.0.1", resolve));
  return `http://127.0.0.1:${hub.server.address().port}`;
}

test("demo mode reports DEMO on health and exposes a guided tour", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-demo-"));
  const hub = await createHub({ dataDir: dir, tickMs: 0, demo: true });
  try {
    const base = await listen(hub);
    const health = await (await fetch(`${base}/api/health`)).json();
    assert.equal(health.demo, true);
    assert.equal(health.demo_label, "DEMO");
    const state = await (await fetch(`${base}/api/state`)).json();
    assert.equal(state.simulated, true);
    const tour = await (await fetch(`${base}/api/demo/tour`)).json();
    assert.equal(tour.demo, true);
    assert.equal(tour.simulated, true);
    assert.equal(tour.label, "DEMO");
    assert.equal(tour.isolated, true);
    assert.ok(tour.steps.length >= 3);
    assert.match(tour.steps.join(" "), /SIMULATED/);
  } finally {
    await hub.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("normal mode is not labelled demo", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-nodemo-"));
  const hub = await createHub({ dataDir: dir, tickMs: 0 });
  try {
    const base = await listen(hub);
    const health = await (await fetch(`${base}/api/health`)).json();
    assert.equal(health.demo, undefined);
    assert.equal(health.demo_label, undefined);
    const tour = await (await fetch(`${base}/api/demo/tour`)).json();
    assert.equal(tour.demo, false);
    assert.deepEqual(tour.steps, []);
  } finally {
    await hub.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("demo mode refuses a folder that holds real state or history", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-demo-real-"));
  const realState = JSON.stringify({ simulated: false, marker: "REAL", power: { batteryPct: 55 } });
  const realHistory = JSON.stringify({ simulated: false, samples: [{ at: new Date().toISOString(), batteryPct: 55 }] });
  await writeFile(join(dir, "state.json"), realState);
  await writeFile(join(dir, "history.json"), realHistory);
  try {
    await assert.rejects(
      () => createHub({ dataDir: dir, tickMs: 10, demo: true }),
      /demo mode refuses this folder/i,
    );
    assert.equal(await readFile(join(dir, "state.json"), "utf8"), realState);
    assert.equal(await readFile(join(dir, "history.json"), "utf8"), realHistory);
    const parsed = JSON.parse(await readFile(join(dir, "state.json"), "utf8"));
    assert.equal(parsed.simulated, false);
    assert.equal(parsed.marker, "REAL");
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

test("demo mode refuses unmarked legacy files in a shared folder", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-demo-legacy-"));
  const legacy = JSON.stringify({ marker: "possibly real" });
  await writeFile(join(dir, "history.json"), legacy);
  try {
    await assert.rejects(
      () => createHub({ dataDir: dir, tickMs: 0, demo: true }),
      /demo mode refuses this folder/i,
    );
    assert.equal(await readFile(join(dir, "history.json"), "utf8"), legacy);
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

test("demo mode refuses a folder that holds a real command ledger", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-demo-ledger-"));
  const realLedger = JSON.stringify({ "cmd-123": { status: "applied" } });
  await writeFile(join(dir, "commands.json"), realLedger);
  try {
    await assert.rejects(
      () => createHub({ dataDir: dir, tickMs: 0, demo: true }),
      /demo mode refuses this folder/i,
    );
    assert.equal(await readFile(join(dir, "commands.json"), "utf8"), realLedger);
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

test("demo command ledger is marked simulated and reusable", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-demo-ledger-ok-"));
  try {
    let hub = await createHub({ dataDir: dir, tickMs: 0, demo: true });
    try {
      const base = await listen(hub);
      const response = await fetch(`${base}/api/action`, {
        method: "POST",
        headers: { "content-type": "application/json", origin: base },
        body: JSON.stringify({ type: "toggleShore", requestId: "demo-cmd-123" }),
      });
      assert.equal(response.status, 200);
    } finally {
      await hub.close();
    }
    const ledger = JSON.parse(await readFile(join(dir, "commands.json"), "utf8"));
    assert.equal(ledger.simulated, true);
    assert.equal(ledger.entries["demo-cmd-123"].status, "applied");
    hub = await createHub({ dataDir: dir, tickMs: 0, demo: true });
    await hub.close();
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

test("demo label and script are present in the page", async () => {
  const html = await readFile(new URL("../index.html", import.meta.url), "utf8");
  assert.match(html, /id="demo-banner"/);
  assert.match(html, /js\/demo\.js/);
  const script = await readFile(new URL("../js/demo.js", import.meta.url), "utf8");
  assert.match(script, /DEMO MODE/);
  assert.match(script, /fake RV/);
});
