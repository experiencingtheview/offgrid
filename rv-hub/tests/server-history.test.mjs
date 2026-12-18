import assert from "node:assert/strict";
import { access, mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { HISTORY_FIELDS } from "../js/history.js";
import {
  createAdapter,
  createDemoController,
} from "../examples/controller-adapter.mjs";
import { createHub } from "../server.mjs";

async function listen(hub) {
  await new Promise((resolve) => hub.server.listen(0, "127.0.0.1", resolve));
  return `http://127.0.0.1:${hub.server.address().port}`;
}

async function remove(dir) {
  await rm(dir, { recursive: true, force: true });
}

test("the history API serves 24-hour and 7-day series", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-history-"));
  const hub = await createHub({ dataDir: dir, tickMs: 0 });
  try {
    const base = await listen(hub);
    const dayResponse = await fetch(`${base}/api/history?range=24h`);
    assert.equal(dayResponse.status, 200);
    const day = await dayResponse.json();
    assert.equal(day.range, "24h");
    assert.ok(day.points.length >= 1);
    assert.ok(Date.parse(day.from) <= Date.parse(day.points[0].at));
    for (const key of HISTORY_FIELDS) {
      assert.equal(typeof day.points[0][key], "number", key);
    }

    const week = await (await fetch(`${base}/api/history?range=7d`)).json();
    assert.equal(week.range, "7d");
    assert.ok(week.points.length >= 1);

    const invalid = await fetch(`${base}/api/history?range=30d`);
    assert.equal(invalid.status, 400);
    const noRange = await (await fetch(`${base}/api/history`)).json();
    assert.equal(noRange.range, "24h");
  } finally {
    await hub.close();
    await remove(dir);
  }
});

test("history is written to the data directory and survives a restart", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-history-"));
  let hub = await createHub({ dataDir: dir, tickMs: 0 });
  try {
    const base = await listen(hub);
    const before = await (await fetch(`${base}/api/history?range=7d`)).json();
    assert.ok(before.points.length >= 1);
    await hub.close();

    const saved = JSON.parse(
      await readFile(join(dir, "history.json"), "utf8"),
    );
    assert.equal(saved.version, 1);
    assert.ok(saved.samples.length >= 1);
    for (const key of HISTORY_FIELDS) {
      assert.equal(typeof saved.samples[0][key], "number", key);
    }

    hub = await createHub({ dataDir: dir, tickMs: 0 });
    const restartedBase = await listen(hub);
    const after = await (await fetch(`${restartedBase}/api/history?range=7d`)).json();
    assert.ok(after.points.length >= 1);
  } finally {
    await hub.close();
    await remove(dir);
  }
});

test("the hub records new points as telemetry ticks", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-history-"));
  const hub = await createHub({
    dataDir: dir,
    tickMs: 25,
    historySampleMs: 25,
    saveMs: 1000,
  });
  try {
    await new Promise((resolve) => setTimeout(resolve, 140));
  } finally {
    await hub.close();
  }
  try {
    const saved = JSON.parse(
      await readFile(join(dir, "history.json"), "utf8"),
    );
    assert.ok(
      saved.samples.length >= 2,
      "the startup and tick samples are both saved",
    );
  } finally {
    await remove(dir);
  }
});

test("hardware history waits for a fresh, complete adapter read", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-history-"));
  const baseAdapter = createAdapter(createDemoController());
  let mode = "fail";
  const adapter = {
    name: "history-hardware",
    simulated: false,
    async read() {
      if (mode === "fail") throw new Error("controller offline");
      const snapshot = await baseAdapter.read();
      return mode === "partial" ? { power: snapshot.power } : snapshot;
    },
    write: (action, next) => baseAdapter.write(action, next),
  };
  const hub = await createHub({
    dataDir: dir,
    tickMs: 20,
    historySampleMs: 10,
    saveMs: 1000,
    adapter,
  });
  try {
    const base = await listen(hub);
    const points = async () =>
      (await (await fetch(`${base}/api/history?range=24h`)).json()).points;
    const series = async () =>
      await (await fetch(`${base}/api/history?range=24h`)).json();
    await new Promise((resolve) => setTimeout(resolve, 80));
    assert.equal((await points()).length, 0, "failed reads do not record history");
    await assert.rejects(access(join(dir, "history.json")));

    mode = "partial";
    await new Promise((resolve) => setTimeout(resolve, 80));
    assert.equal(
      (await points()).length,
      0,
      "partial reads do not record history",
    );

    mode = "complete";
    let recorded = [];
    for (let attempt = 0; attempt < 50 && !recorded.length; attempt += 1) {
      await new Promise((resolve) => setTimeout(resolve, 20));
      recorded = await points();
    }
    assert.ok(recorded.length >= 1, "a fresh complete read records history");
    assert.equal((await series()).sampleMs, 10);
  } finally {
    await hub.close();
    await remove(dir);
  }
});

test("a history save failure makes close fail", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-history-"));
  await mkdir(join(dir, "history.json"));
  const hub = await createHub({ dataDir: dir, tickMs: 0 });
  try {
    const [first, second] = await Promise.all([hub.close(), hub.close()]);
    assert.equal(first, false, "a failed history flush is not a clean shutdown");
    assert.equal(
      second,
      false,
      "a concurrent close keeps the failed history flush result",
    );
    assert.equal(
      await hub.close(),
      false,
      "a repeated close keeps the failed history flush result",
    );
  } finally {
    await remove(dir);
  }
});

test("a successful close returns true when repeated", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-history-"));
  const hub = await createHub({ dataDir: dir, tickMs: 0 });
  try {
    assert.equal(await hub.close(), true);
    assert.equal(await hub.close(), true);
  } finally {
    await remove(dir);
  }
});

test("the history API requires the configured credential", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-history-"));
  const hub = await createHub({
    dataDir: dir,
    tickMs: 0,
    authToken: "test-token",
  });
  try {
    const base = await listen(hub);
    assert.equal((await fetch(`${base}/api/history?range=24h`)).status, 401);
    const unlocked = await fetch(`${base}/api/history?range=24h`, {
      headers: { authorization: "Bearer test-token" },
    });
    assert.equal(unlocked.status, 200);
  } finally {
    await hub.close();
    await remove(dir);
  }
});
