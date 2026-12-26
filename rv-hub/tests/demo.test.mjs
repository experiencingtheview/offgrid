import assert from "node:assert/strict";
import { mkdtemp, readFile, rm } from "node:fs/promises";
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

test("demo label and script are present in the page", async () => {
  const html = await readFile(new URL("../index.html", import.meta.url), "utf8");
  assert.match(html, /id="demo-banner"/);
  assert.match(html, /js\/demo\.js/);
  const script = await readFile(new URL("../js/demo.js", import.meta.url), "utf8");
  assert.match(script, /DEMO MODE/);
  assert.match(script, /fake RV/);
});
