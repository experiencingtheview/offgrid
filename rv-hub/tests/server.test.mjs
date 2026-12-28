import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { request as httpRequest } from "node:http";
import { createServer as createNetServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { createHub, loadAdapterFromModule } from "../server.mjs";
import { BLOCKED_CODES } from "../js/state.js";
import { withHub } from "./hub-harness.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));
const SERVER_PATH = join(HERE, "..", "server.mjs");

async function waitForEvent(base, code) {
  for (let attempt = 0; attempt < 50; attempt += 1) {
    const state = await (await fetch(`${base}/api/state`)).json();
    const event = state.events.find((item) => item.code === code);
    if (event) return event;
    await new Promise((resolveWait) => setTimeout(resolveWait, 20));
  }
  return null;
}

function completeSnapshot({ batteryPct = 74, freshPct = 60, propanePct = 50 } = {}) {
  return {
    power: {
      batteryPct,
      solarW: 200,
      shoreConnected: false,
      generatorOn: false,
      generatorW: 0,
      fuelPct: 50,
      inverterOn: true,
      batteryTempF: 78,
    },
    water: {
      freshPct,
      greyPct: 20,
      blackPct: 10,
      pumpOn: true,
      heaterOn: false,
      valves: { fresh: true, city: false, grey: true, black: true },
      shutoff: false,
    },
    climate: {
      outsideF: 57,
      zones: {
        cabin: { insideF: 68 },
        bedroom: { insideF: 66 },
        garage: { insideF: 57 },
      },
    },
    security: { door: "closed", motion: false, storageOpen: false },
    safety: { smoke: false, co: false, propaneLeak: false, waterLeak: false },
    coach: {
      parkingBrake: true,
      jacks: "retracted",
      slideOut: "in",
      tires: { frontLeft: 65, frontRight: 65, rearLeft: 65, rearRight: 65 },
    },
    vehicle: {
      engineOn: false,
      engineTempF: 120,
      alternatorW: 0,
      chassisFuelPct: 72,
      odometerMi: 18420,
      batteryV: 12.6,
      hours: 120,
    },
    comms: {
      links: {
        starlink: { online: true, quality: 4, dataGb: 18.2 },
        cellular: { online: true, quality: 2, dataGb: 4.6 },
        wifi: { online: false, quality: 0, dataGb: 0 },
        radio: { online: true, quality: 3, dataGb: 0 },
      },
    },
    propanePct,
  };
}

function requestWithHost(port, host, path = "/api/state") {
  return new Promise((resolve, reject) => {
    const req = httpRequest(
      {
        hostname: "127.0.0.1",
        port,
        path,
        headers: { host },
      },
      (res) => {
        res.resume();
        res.on("end", () => resolve(res.statusCode));
      },
    );
    req.on("error", reject);
    req.end();
  });
}

function rawRequest(port, { path = "/api/health", method = "GET", headers = {}, body = null } = {}) {
  return new Promise((resolve, reject) => {
    const req = httpRequest(
      { hostname: "127.0.0.1", port, path, method, headers },
      (res) => {
        let text = "";
        res.setEncoding("utf8");
        res.on("data", (chunk) => {
          text += chunk;
        });
        res.on("end", () => {
          resolve({ status: res.statusCode, headers: res.headers, body: text });
        });
      },
    );
    req.on("error", reject);
    if (body) req.write(body);
    req.end();
  });
}

async function freePort() {
  const server = createNetServer();
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const port = server.address().port;
  await new Promise((resolve) => server.close(resolve));
  return port;
}

function mainEnv({ dataDir, port, overrides = {} }) {
  const env = { ...process.env };
  for (const key of [
    "RV_HUB_TOKEN",
    "RV_HUB_PIN",
    "RV_HUB_ADAPTER_URL",
    "RV_HUB_ADAPTER_MODULE",
  ]) {
    delete env[key];
  }
  return {
    ...env,
    RV_HUB_PORT: String(port),
    RV_HUB_DATA: dataDir,
    ...overrides,
  };
}

async function startMain({ dataDir, overrides = {} }) {
  const port = await freePort();
  const child = spawn(process.execPath, [SERVER_PATH], {
    env: mainEnv({ dataDir, port, overrides }),
    stdio: ["ignore", "pipe", "pipe"],
  });
  let output = "";
  child.stdout.on("data", (chunk) => {
    output += chunk.toString();
  });
  child.stderr.on("data", (chunk) => {
    output += chunk.toString();
  });
  const exited = new Promise((resolve) => {
    child.once("exit", (code, signal) => resolve({ code, signal }));
  });
  const base = `http://127.0.0.1:${port}`;
  for (let attempt = 0; attempt < 100; attempt += 1) {
    if (child.exitCode !== null) {
      throw new Error(`main exited during startup (${child.exitCode}): ${output}`);
    }
    try {
      const response = await fetch(`${base}/api/health`);
      if (response.status === 200 || response.status === 401) {
        return { child, base, exited, output: () => output };
      }
    } catch {
      // The listener is not ready yet.
    }
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
  child.kill();
  throw new Error(`main did not start: ${output}`);
}

async function stopMain(app) {
  if (app.child.exitCode === null) app.child.kill("SIGTERM");
  await Promise.race([
    app.exited,
    new Promise((resolve) => setTimeout(resolve, 3000)),
  ]);
  if (app.child.exitCode === null) app.child.kill();
}

test("rejects a non-loopback Host header, including DNS-rebinding requests", async () => {
  await withHub(async ({ base }) => {
    const port = Number(new URL(base).port);
    assert.equal(await requestWithHost(port, `evil.example:${port}`), 403);
    assert.equal(await requestWithHost(port, `127.0.0.1:${port}`), 200);
    assert.equal(await requestWithHost(port, "localhost:9000"), 200);
    assert.equal(await requestWithHost(port, `evil.example:${port}`, "/"), 403);
    const forwardedAction = await rawRequest(port, {
      path: "/api/action",
      method: "POST",
      headers: {
        host: "localhost:9000",
        origin: "http://localhost:9000",
        "content-type": "application/json",
      },
      body: JSON.stringify({ type: "toggleShore" }),
    });
    assert.equal(forwardedAction.status, 200);
  });
});

test("an optional access token protects the API routes", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  const hub = await createHub({ dataDir: dir, tickMs: 0, authToken: "test-token" });
  try {
    await new Promise((resolveListen) => hub.server.listen(0, "127.0.0.1", resolveListen));
    const address = hub.server.address();
    const base = `http://127.0.0.1:${address.port}`;
    const lockedHealth = await fetch(`${base}/api/health`);
    assert.equal(lockedHealth.status, 401);
    assert.match(lockedHealth.headers.get("www-authenticate"), /Bearer/);
    const locked = await fetch(`${base}/api/state`);
    assert.equal(locked.status, 401);
    assert.match(locked.headers.get("www-authenticate"), /Bearer/);
    const wrong = await fetch(`${base}/api/state`, {
      headers: { "x-rv-hub-token": "wrong-token" },
    });
    assert.equal(wrong.status, 401);
    const unlocked = await fetch(`${base}/api/state`, {
      headers: { authorization: "Bearer test-token" },
    });
    assert.equal(unlocked.status, 200);
    const headerUnlocked = await fetch(`${base}/api/state`, {
      headers: { "x-rv-hub-token": "test-token" },
    });
    assert.equal(headerUnlocked.status, 200);
    const health = await fetch(`${base}/api/health`, {
      headers: { "x-rv-hub-token": "test-token" },
    });
    assert.equal(health.status, 200);
    const blockedAction = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "toggleShore" }),
    });
    assert.equal(blockedAction.status, 401);
    const action = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        origin: base,
        authorization: "Bearer test-token",
      },
      body: JSON.stringify({ type: "toggleShore" }),
    });
    assert.equal(action.status, 200);
  } finally {
    await hub.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("an optional PIN is accepted for state and action routes", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  const hub = await createHub({ dataDir: dir, tickMs: 0, authPin: "482913" });
  try {
    await new Promise((resolveListen) => hub.server.listen(0, "127.0.0.1", resolveListen));
    const base = `http://127.0.0.1:${hub.server.address().port}`;
    assert.equal((await fetch(`${base}/api/state`)).status, 401);
    assert.equal(
      (await fetch(`${base}/api/state`, {
        headers: { "x-rv-hub-token": "000000" },
      })).status,
      401,
    );
    assert.equal(
      (await fetch(`${base}/api/state`, {
        headers: { "x-rv-hub-token": "482913" },
      })).status,
      200,
    );
    assert.equal(
      (await fetch(`${base}/api/health`, {
        headers: { authorization: "Bearer 482913" },
      })).status,
      200,
    );
    const action = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        origin: base,
        authorization: "Bearer 482913",
      },
      body: JSON.stringify({ type: "toggleShore" }),
    });
    assert.equal(action.status, 200);
    assert.equal((await action.json()).power.shoreConnected, true);
  } finally {
    await hub.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("token and PIN cannot both be configured", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  try {
    await assert.rejects(
      () =>
        createHub({
          dataDir: dir,
          tickMs: 0,
          authToken: "long-random-token",
          authPin: "7391",
        }),
      /configure only one of authToken or authPin/,
    );
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

test("a configured public origin supports reverse-proxy access", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  const hub = await createHub({
    dataDir: dir,
    tickMs: 0,
    authToken: "proxy-token",
    publicOrigin: "https://hub.example.test",
  });
  try {
    await new Promise((resolveListen) => hub.server.listen(0, "127.0.0.1", resolveListen));
    const port = hub.server.address().port;
    const locked = await rawRequest(port, { headers: { host: "hub.example.test" } });
    assert.equal(locked.status, 401);
    const allowed = await rawRequest(port, {
      headers: {
        host: "hub.example.test",
        "x-rv-hub-token": "proxy-token",
      },
    });
    assert.equal(allowed.status, 200);
    const action = await rawRequest(port, {
      path: "/api/action",
      method: "POST",
      headers: {
        host: "hub.example.test",
        origin: "https://hub.example.test",
        "content-type": "application/json",
        "x-rv-hub-token": "proxy-token",
      },
      body: JSON.stringify({ type: "toggleShore" }),
    });
    assert.equal(action.status, 200);
    assert.equal(JSON.parse(action.body).power.shoreConnected, true);
    const wrongOrigin = await rawRequest(port, {
      path: "/api/action",
      method: "POST",
      headers: {
        host: "hub.example.test",
        origin: "http://hub.example.test",
        "content-type": "application/json",
        "x-rv-hub-token": "proxy-token",
      },
      body: JSON.stringify({ type: "toggleShore" }),
    });
    assert.equal(wrongOrigin.status, 403);
    const loopbackOrigin = await rawRequest(port, {
      path: "/api/action",
      method: "POST",
      headers: {
        host: `127.0.0.1:${port}`,
        origin: `http://127.0.0.1:${port}`,
        "content-type": "application/json",
        "x-rv-hub-token": "proxy-token",
      },
      body: JSON.stringify({ type: "toggleShore" }),
    });
    assert.equal(loopbackOrigin.status, 200, "direct loopback writes remain allowed");
    const noOrigin = await rawRequest(port, {
      path: "/api/action",
      method: "POST",
      headers: {
        host: "hub.example.test",
        "content-type": "application/json",
        "x-rv-hub-token": "proxy-token",
      },
      body: JSON.stringify({ type: "toggleShore" }),
    });
    assert.equal(noOrigin.status, 200, "requests without Origin are accepted after auth");
    const otherHost = await rawRequest(port, {
      headers: {
        host: "other.example.test",
        "x-rv-hub-token": "proxy-token",
      },
    });
    assert.equal(otherHost.status, 403);
    await assert.rejects(
      () =>
        createHub({
          dataDir: dir,
          tickMs: 0,
          publicOrigin: "https://hub.example.test",
        }),
      /publicOrigin requires authToken or authPin/,
    );
    await assert.rejects(
      () =>
        createHub({
          dataDir: dir,
          tickMs: 0,
          authToken: "proxy-token",
          publicOrigin: "https://hub.example.test/a-path",
        }),
      /without a path/,
    );
  } finally {
    await hub.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("public Host port must match RV_HUB_PUBLIC_ORIGIN", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  const hub = await createHub({
    dataDir: dir,
    tickMs: 0,
    authToken: "proxy-token",
    publicOrigin: "https://hub.example.test:8443",
  });
  try {
    await new Promise((resolveListen) => hub.server.listen(0, "127.0.0.1", resolveListen));
    const port = hub.server.address().port;
    const exact = await rawRequest(port, {
      headers: {
        host: "hub.example.test:8443",
        "x-rv-hub-token": "proxy-token",
      },
    });
    assert.equal(exact.status, 200);
    const missingPort = await rawRequest(port, {
      headers: {
        host: "hub.example.test",
        "x-rv-hub-token": "proxy-token",
      },
    });
    assert.equal(missingPort.status, 403, "a Host without the public port is rejected");
    const wrongPort = await rawRequest(port, {
      headers: {
        host: "hub.example.test:9443",
        "x-rv-hub-token": "proxy-token",
      },
    });
    assert.equal(wrongPort.status, 403, "a different Host port is rejected");
    const action = await rawRequest(port, {
      path: "/api/action",
      method: "POST",
      headers: {
        host: "hub.example.test:8443",
        origin: "https://hub.example.test:8443",
        "content-type": "application/json",
        "x-rv-hub-token": "proxy-token",
      },
      body: JSON.stringify({ type: "toggleShore" }),
    });
    assert.equal(action.status, 200);
    const wrongOrigin = await rawRequest(port, {
      path: "/api/action",
      method: "POST",
      headers: {
        host: "hub.example.test:8443",
        origin: "https://hub.example.test",
        "content-type": "application/json",
        "x-rv-hub-token": "proxy-token",
      },
      body: JSON.stringify({ type: "toggleShore" }),
    });
    assert.equal(wrongOrigin.status, 403, "the public Origin must include the same port");
    const loopback = await rawRequest(port, {
      path: "/api/action",
      method: "POST",
      headers: {
        host: `127.0.0.1:${port}`,
        origin: `http://127.0.0.1:${port}`,
        "content-type": "application/json",
        "x-rv-hub-token": "proxy-token",
      },
      body: JSON.stringify({ type: "toggleShore" }),
    });
    assert.equal(loopback.status, 200, "direct loopback writes remain allowed");
  } finally {
    await hub.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("public Host default port follows RV_HUB_PUBLIC_ORIGIN", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  const hub = await createHub({
    dataDir: dir,
    tickMs: 0,
    authToken: "proxy-token",
    publicOrigin: "https://hub.example.test",
  });
  try {
    await new Promise((resolveListen) => hub.server.listen(0, "127.0.0.1", resolveListen));
    const port = hub.server.address().port;
    const explicitDefault = await rawRequest(port, {
      headers: {
        host: "hub.example.test:443",
        "x-rv-hub-token": "proxy-token",
      },
    });
    assert.equal(explicitDefault.status, 200, "the HTTPS default port is accepted");
    const wrongDefault = await rawRequest(port, {
      headers: {
        host: "hub.example.test:80",
        "x-rv-hub-token": "proxy-token",
      },
    });
    assert.equal(wrongDefault.status, 403, "the HTTP default port is rejected");
    const action = await rawRequest(port, {
      path: "/api/action",
      method: "POST",
      headers: {
        host: "hub.example.test:443",
        origin: "https://hub.example.test",
        "content-type": "application/json",
        "x-rv-hub-token": "proxy-token",
      },
      body: JSON.stringify({ type: "toggleShore" }),
    });
    assert.equal(action.status, 200);
    const wrongPortAction = await rawRequest(port, {
      path: "/api/action",
      method: "POST",
      headers: {
        host: "hub.example.test:80",
        origin: "https://hub.example.test",
        "content-type": "application/json",
        "x-rv-hub-token": "proxy-token",
      },
      body: JSON.stringify({ type: "toggleShore" }),
    });
    assert.equal(wrongPortAction.status, 403, "an action cannot bypass the Host port check");
  } finally {
    await hub.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("rejects malformed auth credentials at startup", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  try {
    for (const authPin of ["123", "12ab", "1234567890123", "", "   "]) {
      await assert.rejects(
        () => createHub({ dataDir: dir, tickMs: 0, authPin }),
        /authPin must be 4 to 12 digits/,
      );
    }
    await assert.rejects(
      () => createHub({ dataDir: dir, tickMs: 0, authToken: "bad\ntoken" }),
      /control characters/,
    );
    await assert.rejects(
      () => createHub({ dataDir: dir, tickMs: 0, authToken: 1234 }),
      /authToken must be a string/,
    );
    await assert.rejects(
      () => createHub({ dataDir: dir, tickMs: 0, authToken: " spaced " }),
      /surrounding whitespace/,
    );
    await assert.rejects(
      () => createHub({ dataDir: dir, tickMs: 0, authToken: "" }),
      /authToken must not be empty/,
    );
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

test("repeated bad credentials are throttled before they can brute-force a PIN", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  const hub = await createHub({
    dataDir: dir,
    tickMs: 0,
    authPin: "482913",
    authMaxFailures: 2,
    authFailureWindowMs: 1000,
    authLockoutMs: 2000,
  });
  try {
    await new Promise((resolveListen) => hub.server.listen(0, "127.0.0.1", resolveListen));
    const base = `http://127.0.0.1:${hub.server.address().port}`;
    for (let attempt = 0; attempt < 2; attempt += 1) {
      const response = await fetch(`${base}/api/state`, {
        headers: { "x-rv-hub-token": "000000" },
      });
      assert.equal(response.status, 401);
    }
    const throttled = await fetch(`${base}/api/state`, {
      headers: { "x-rv-hub-token": "482913" },
    });
    assert.equal(throttled.status, 429);
    assert.match(throttled.headers.get("retry-after"), /^\d+$/);
    await new Promise((resolveWait) => setTimeout(resolveWait, 2200));
    const recovered = await fetch(`${base}/api/state`, {
      headers: { "x-rv-hub-token": "482913" },
    });
    assert.equal(recovered.status, 200);
  } finally {
    await hub.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("proxy-trusted clients get independent credential throttles", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  const hub = await createHub({
    dataDir: dir,
    tickMs: 0,
    authPin: "482913",
    trustProxy: true,
    authMaxFailures: 1,
    authFailureWindowMs: 1000,
    authLockoutMs: 2000,
  });
  try {
    await new Promise((resolveListen) => hub.server.listen(0, "127.0.0.1", resolveListen));
    const base = `http://127.0.0.1:${hub.server.address().port}`;
    const wrong = await fetch(`${base}/api/state`, {
      headers: { "x-forwarded-for": "203.0.113.10", "x-rv-hub-token": "000000" },
    });
    assert.equal(wrong.status, 401);
    const lockedClient = await fetch(`${base}/api/state`, {
      headers: { "x-forwarded-for": "203.0.113.10", "x-rv-hub-token": "482913" },
    });
    assert.equal(lockedClient.status, 429);
    const otherClient = await fetch(`${base}/api/state`, {
      headers: { "x-forwarded-for": "203.0.113.11", "x-rv-hub-token": "482913" },
    });
    assert.equal(otherClient.status, 200);
  } finally {
    await hub.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("malformed X-Forwarded-For values are ignored for throttling", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  const hub = await createHub({
    dataDir: dir,
    tickMs: 0,
    authPin: "482913",
    trustProxy: true,
    authMaxFailures: 1,
    authFailureWindowMs: 1000,
    authLockoutMs: 2000,
  });
  try {
    await new Promise((resolveListen) => hub.server.listen(0, "127.0.0.1", resolveListen));
    const base = `http://127.0.0.1:${hub.server.address().port}`;
    const malformed = await fetch(`${base}/api/state`, {
      headers: { "x-forwarded-for": "not-an-ip", "x-rv-hub-token": "000000" },
    });
    assert.equal(malformed.status, 401);
    const socketClient = await fetch(`${base}/api/state`, {
      headers: { "x-rv-hub-token": "482913" },
    });
    assert.equal(socketClient.status, 429, "a malformed value uses the socket address");
    const ipv4 = await fetch(`${base}/api/state`, {
      headers: { "x-forwarded-for": "203.0.113.10", "x-rv-hub-token": "482913" },
    });
    assert.equal(ipv4.status, 200, "a valid IPv4 address is used as its own key");
    const ipv6 = await fetch(`${base}/api/state`, {
      headers: { "x-forwarded-for": "2001:db8::1", "x-rv-hub-token": "482913" },
    });
    assert.equal(ipv6.status, 200, "a valid IPv6 address is used as its own key");
    const malformedPort = await fetch(`${base}/api/state`, {
      headers: { "x-forwarded-for": "203.0.113.10:8443", "x-rv-hub-token": "482913" },
    });
    assert.equal(malformedPort.status, 429, "an address with a port is not an IP address");
    const malformedList = await fetch(`${base}/api/state`, {
      headers: { "x-forwarded-for": "not-an-ip, 203.0.113.10", "x-rv-hub-token": "482913" },
    });
    assert.equal(malformedList.status, 429, "a malformed first address falls back");
  } finally {
    await hub.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("main reads an access credential from the environment", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  let app = null;
  try {
    app = await startMain({ dataDir: dir, overrides: { RV_HUB_PIN: "482913" } });
    const locked = await fetch(`${app.base}/api/health`);
    assert.equal(locked.status, 401);
    const unlocked = await fetch(`${app.base}/api/state`, {
      headers: { "x-rv-hub-token": "482913" },
    });
    assert.equal(unlocked.status, 200);
    assert.match(app.output(), /token or PIN required/);
  } finally {
    if (app) await stopMain(app);
    await rm(dir, { recursive: true, force: true });
  }
});

test("main keeps the no-credential loopback demo open", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  let app = null;
  try {
    app = await startMain({ dataDir: dir });
    assert.equal((await fetch(`${app.base}/api/health`)).status, 200);
    assert.equal((await fetch(`${app.base}/api/state`)).status, 200);
    assert.match(app.output(), /no token or PIN configured/);
  } finally {
    if (app) await stopMain(app);
    await rm(dir, { recursive: true, force: true });
  }
});

test("main reports a simulated adapter from its marker, not its name", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  let app = null;
  try {
    const moduleFile = join(dir, "simulated.mjs");
    await writeFile(
      moduleFile,
      [
        "export function createAdapter() {",
        "  return { name: 'named-demo', simulated: true, read: async () => null, write: async () => {} };",
        "}",
      ].join("\n"),
      "utf8",
    );
    app = await startMain({
      dataDir: dir,
      overrides: { RV_HUB_ADAPTER_MODULE: moduleFile },
    });
    assert.match(app.output(), /\(simulated\)/);
    assert.doesNotMatch(app.output(), /adapter: named-demo/);
  } finally {
    if (app) await stopMain(app);
    await rm(dir, { recursive: true, force: true });
  }
});

test("main loads RV_HUB_ADAPTER_MODULE and reports it in health", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  let app = null;
  try {
    const moduleFile = join(dir, "loaded-adapter.mjs");
    await writeFile(
      moduleFile,
      [
        "export function createAdapter() {",
        "  return {",
        "    name: 'loaded-adapter',",
        "    async read() { return { power: { batteryPct: 74 } }; },",
        "    async write() {}",
        "  };",
        "}",
      ].join("\n"),
      "utf8",
    );
    app = await startMain({
      dataDir: dir,
      overrides: { RV_HUB_ADAPTER_MODULE: moduleFile },
    });
    const response = await fetch(`${app.base}/api/health`);
    assert.equal(response.status, 200);
    const health = await response.json();
    assert.equal(health.telemetry.adapter, "loaded-adapter");
    assert.equal(health.telemetry.simulated, false);
  } finally {
    if (app) await stopMain(app);
    await rm(dir, { recursive: true, force: true });
  }
});

test("main reads RV_HUB_TOKEN, RV_HUB_PUBLIC_ORIGIN and RV_HUB_TRUST_PROXY", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  let app = null;
  try {
    app = await startMain({
      dataDir: dir,
      overrides: {
        RV_HUB_TOKEN: "env-token",
        RV_HUB_PUBLIC_ORIGIN: "https://hub.example.test",
        RV_HUB_TRUST_PROXY: "1",
      },
    });
    const port = Number(new URL(app.base).port);
    const locked = await rawRequest(port, {
      headers: { host: "hub.example.test" },
    });
    assert.equal(locked.status, 401);
    const unlocked = await rawRequest(port, {
      headers: {
        host: "hub.example.test",
        "x-rv-hub-token": "env-token",
      },
    });
    assert.equal(unlocked.status, 200);
    for (let attempt = 0; attempt < 5; attempt += 1) {
      const denied = await rawRequest(port, {
        headers: {
          host: "hub.example.test",
          "x-forwarded-for": "203.0.113.10",
          "x-rv-hub-token": "wrong-token",
        },
      });
      assert.equal(denied.status, 401, `failed auth attempt ${attempt + 1}`);
    }
    const throttled = await rawRequest(port, {
      headers: {
        host: "hub.example.test",
        "x-forwarded-for": "203.0.113.10",
        "x-rv-hub-token": "env-token",
      },
    });
    assert.equal(throttled.status, 429);
    const otherClient = await rawRequest(port, {
      headers: {
        host: "hub.example.test",
        "x-forwarded-for": "203.0.113.11",
        "x-rv-hub-token": "env-token",
      },
    });
    assert.equal(otherClient.status, 200);
    assert.match(app.output(), /token or PIN required/);
  } finally {
    if (app) await stopMain(app);
    await rm(dir, { recursive: true, force: true });
  }
});

test("main refuses an invalid PIN from the environment", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  try {
    for (const pin of ["12", "   ", ""]) {
      const port = await freePort();
      const child = spawn(process.execPath, [SERVER_PATH], {
        env: mainEnv({ dataDir: dir, port, overrides: { RV_HUB_PIN: pin } }),
        stdio: ["ignore", "pipe", "pipe"],
      });
      let output = "";
      child.stdout.on("data", (chunk) => {
        output += chunk.toString();
      });
      child.stderr.on("data", (chunk) => {
        output += chunk.toString();
      });
      const result = await new Promise((resolve, reject) => {
        child.once("exit", (code) => resolve(code));
        child.once("error", reject);
      });
      assert.equal(result, 2, `PIN ${JSON.stringify(pin)} should be refused`);
      assert.match(output, /authPin must be 4 to 12 digits/);
    }
    const bothPort = await freePort();
    const both = spawn(process.execPath, [SERVER_PATH], {
      env: mainEnv({
        dataDir: dir,
        port: bothPort,
        overrides: { RV_HUB_TOKEN: "env-token", RV_HUB_PIN: "482913" },
      }),
      stdio: ["ignore", "pipe", "pipe"],
    });
    let bothOutput = "";
    both.stdout.on("data", (chunk) => {
      bothOutput += chunk.toString();
    });
    both.stderr.on("data", (chunk) => {
      bothOutput += chunk.toString();
    });
    const bothCode = await new Promise((resolve, reject) => {
      both.once("exit", resolve);
      both.once("error", reject);
    });
    assert.equal(bothCode, 2);
    assert.match(bothOutput, /configure only one of authToken or authPin/);
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

test("server exposes state, health and the control surface", async () => {
  await withHub(async ({ base }) => {
    const stateResponse = await fetch(`${base}/api/state`);
    assert.equal(stateResponse.status, 200);
    assert.match(stateResponse.headers.get("content-type"), /application\/json/);
    assert.equal(stateResponse.headers.get("cache-control"), "no-store");
    const state = await stateResponse.json();
    assert.equal(state.schema, undefined);
    assert.equal(state.version, 2);
    assert.equal(state.mode, "auto");

    const health = await fetch(`${base}/api/health`);
    assert.equal(health.status, 200);
    assert.deepEqual(await health.json(), {
      ok: true,
      schema: 2,
      telemetry: {
        simulated: true,
        adapter: "demo",
        lastReadAt: null,
        error: null,
        stale: false,
        groups: [],
        complete: true,
      },
      mode: "auto",
      updatedAt: state.updatedAt,
    });

    const page = await fetch(`${base}/`);
    assert.equal(page.status, 200);
    assert.match(page.headers.get("content-type"), /text\/html/);
    assert.match(page.headers.get("content-security-policy"), /default-src 'self'/);
    assert.match(await page.text(), /RV Hub/);

    for (const file of [
      "/js/state.js",
      "/js/render.js",
      "/js/render/helpers.js",
      "/js/render/power.js",
      "/js/render/water.js",
      "/js/render/climate.js",
      "/js/render/security.js",
      "/js/render/comms.js",
      "/js/render/coach.js",
      "/js/render/safety.js",
      "/js/render/shell.js",
      "/js/app/runtime.js",
      "/js/app/client.js",
      "/js/app/dispatch.js",
      "/js/app/actions.js",
      "/js/app/events.js",
      "/js/app/idle.js",
      "/js/telemetry.js",
      "/js/dom.js",
      "/js/model/core.js",
      "/js/model/actions.js",
      "/js/adapter.js",
    ]) {
      const module = await fetch(`${base}${file}`);
      assert.equal(module.status, 200, file);
      assert.match(module.headers.get("content-type"), /javascript/);
    }
  });
});

test("actions update and persist state, with same-origin enforcement", async () => {
  await withHub(async ({ base, dir }) => {
    const response = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        origin: base,
      },
      body: JSON.stringify({ type: "toggleShore" }),
    });
    assert.equal(response.status, 200);
    const state = await response.json();
    assert.equal(state.power.shoreConnected, true);

    const noConfirmation = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "dumpTank", tank: "grey" }),
    });
    assert.equal(noConfirmation.status, 400);

    const confirmed = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({
        type: "dumpTank",
        tank: "grey",
        confirmation: "DUMP TANK",
      }),
    });
    assert.equal(confirmed.status, 200);
    assert.equal((await confirmed.json()).water.greyPct, 0);

    const blocked = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        origin: "https://evil.example",
      },
      body: JSON.stringify({ type: "toggleShore" }),
    });
    assert.equal(blocked.status, 403);

    await fetch(`${base}/api/action`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        origin: base,
      },
      body: JSON.stringify({ type: "updateSettings", settings: { batteryKwh: 20 } }),
    });
    const fresh = await createHub({ dataDir: dir, tickMs: 0 });
    try {
      assert.equal(fresh.getState().power.batteryKwh, 20);
      assert.equal(fresh.getState().power.shoreConnected, true);
    } finally {
      await fresh.close();
    }
  });
});

test("a blocked dump returns its audit code and message in the state response", async () => {
  await withHub(async ({ base }) => {
    const headers = { "content-type": "application/json", origin: base };
    const dump = () =>
      fetch(`${base}/api/action`, {
        method: "POST",
        headers,
        body: JSON.stringify({
          type: "dumpTank",
          tank: "grey",
          confirmation: "DUMP TANK",
        }),
      });

    const first = await dump();
    assert.equal(first.status, 200);
    assert.equal((await first.json()).water.greyPct, 0);

    const blocked = await dump();
    assert.equal(blocked.status, 200);
    const state = await blocked.json();
    assert.equal(state.water.greyPct, 0);
    const event = state.events.find((item) => item.code === "dump-blocked");
    assert.ok(event, "the blocked dump must add an audit event");
    assert.equal(event.severity, "warning");
    assert.equal(event.message, "Dump blocked: tank is empty.");

    const stored = await (await fetch(`${base}/api/state`)).json();
    assert.ok(
      stored.events.some(
        (item) =>
          item.code === "dump-blocked" &&
          item.message === "Dump blocked: tank is empty.",
      ),
      "the audit event must stay in the served state",
    );
  });
});

test("security disarm and lock changes require a server confirmation", async () => {
  await withHub(async ({ base }) => {
    const arm = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "setSecurityMode", mode: "perimeter" }),
    });
    assert.equal(arm.status, 200);
    const noConfirm = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "setSecurityMode", mode: "disarmed" }),
    });
    assert.equal(noConfirm.status, 400);
    const confirmed = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({
        type: "setSecurityMode",
        mode: "disarmed",
        confirmation: "DISARM",
      }),
    });
    assert.equal(confirmed.status, 200);
    assert.equal((await confirmed.json()).security.armed, "disarmed");

    const noLockConfirm = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "toggleLock" }),
    });
    assert.equal(noLockConfirm.status, 400);
    const lockConfirmed = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "toggleLock", confirmation: "LOCK TOGGLE" }),
    });
    assert.equal(lockConfirmed.status, 200);
    assert.equal((await lockConfirmed.json()).security.locked, false);
  });
});

test("a repeated request ID does not toggle a control twice", async () => {
  await withHub(async ({ base }) => {
    const requestId = "request-12345678";
    const headers = {
      "content-type": "application/json",
      origin: base,
    };
    const first = await fetch(`${base}/api/action`, {
      method: "POST",
      headers,
      body: JSON.stringify({ type: "toggleShore", requestId }),
    });
    assert.equal(first.status, 200);
    assert.equal((await first.json()).power.shoreConnected, true);
    const retry = await fetch(`${base}/api/action`, {
      method: "POST",
      headers,
      body: JSON.stringify({ type: "toggleShore", requestId }),
    });
    assert.equal(retry.status, 200);
    assert.equal((await retry.json()).power.shoreConnected, true);
  });
});

test("invalid actions and malformed requests fail closed", async () => {
  await withHub(async ({ base }) => {
    const origin = base;
    const invalid = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin },
      body: JSON.stringify({ type: "launch" }),
    });
    assert.equal(invalid.status, 400);
    assert.match((await invalid.json()).error, /unknown action/i);

    const malformed = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin },
      body: "{not json",
    });
    assert.equal(malformed.status, 400);

    const wrongType = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "text/plain", origin },
      body: "{}",
    });
    assert.equal(wrongType.status, 415);

    const tooLarge = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin },
      body: JSON.stringify({ type: "checkIn", padding: "x".repeat(9000) }),
    });
    assert.equal(tooLarge.status, 413);
  });
});

test("state and data paths are not served as static files", async () => {
  await withHub(async ({ base }) => {
    for (const path of ["/data/state.json", "/server.mjs", "/package.json", "/../server.mjs"]) {
      const response = await fetch(`${base}${path}`);
      assert.equal(response.status, 404, path);
    }
  });
});

test("HEAD state returns headers without a body", async () => {
  await withHub(async ({ base }) => {
    const response = await fetch(`${base}/api/state`, { method: "HEAD" });
    assert.equal(response.status, 200);
    assert.equal(await response.text(), "");
  });
});

test("a corrupt persisted file falls back to fresh state", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  try {
    await writeFile(join(dir, "state.json"), "{broken", "utf8");
    const hub = await createHub({ dataDir: dir, tickMs: 0 });
    try {
      assert.equal(hub.getState().power.batteryPct, 74);
    } finally {
      await hub.close();
    }
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

test("concurrent commands are serialized instead of losing one another", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  let shoreConnected = false;
  let inverterOn = true;
  const adapter = {
    name: "slow",
    async read() {
      const snapshot = completeSnapshot();
      snapshot.power.shoreConnected = shoreConnected;
      snapshot.power.inverterOn = inverterOn;
      return snapshot;
    },
    async write(_action, next) {
      await new Promise((resolveWrite) => setTimeout(resolveWrite, 40));
      shoreConnected = next.power.shoreConnected;
      inverterOn = next.power.inverterOn;
    },
  };
  const hub = await createHub({ dataDir: dir, tickMs: 10, adapter });
  try {
    await new Promise((resolveListen) => hub.server.listen(0, "127.0.0.1", resolveListen));
    const base = `http://127.0.0.1:${hub.server.address().port}`;
    let ready = false;
    for (let attempt = 0; attempt < 50 && !ready; attempt += 1) {
      await new Promise((resolveWait) => setTimeout(resolveWait, 20));
      const health = await (await fetch(`${base}/api/health`)).json();
      ready = health.telemetry.stale === false;
    }
    assert.equal(ready, true, "adapter never produced a fresh reading");
    const send = (body) =>
      fetch(`${base}/api/action`, {
        method: "POST",
        headers: { "content-type": "application/json", origin: base },
        body: JSON.stringify(body),
      });
    const [shore, inverter] = await Promise.all([
      send({ type: "toggleShore" }),
      send({ type: "toggleInverter" }),
    ]);
    assert.equal(shore.status, 200);
    assert.equal(inverter.status, 200);
    const state = await (await fetch(`${base}/api/state`)).json();
    assert.equal(state.power.shoreConnected, true);
    assert.equal(state.power.inverterOn, false);

    const demoAction = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({
        type: "setSafetySensor",
        sensor: "smoke",
        active: true,
        confirmation: "TEST SAFETY",
      }),
    });
    assert.equal(demoAction.status, 400);
  } finally {
    await hub.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("adapter readings cannot overwrite settings or climate choices", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  const adapter = {
    name: "readings-only",
    async read() {
      return {
        ...completeSnapshot(),
        power: {
          batteryPct: 50,
          batteryKwh: 40,
          shoreLimitW: 6000,
        },
        water: { freshPct: 50, freshGal: 100 },
        climate: {
          activeZone: "garage",
          zones: {
            cabin: { insideF: 70, mode: "cool", targetF: 90, priority: 3 },
          },
        },
      };
    },
    async write() {},
  };
  const hub = await createHub({ dataDir: dir, tickMs: 10, adapter });
  try {
    await new Promise((resolveListen) => hub.server.listen(0, "127.0.0.1", resolveListen));
    const base = `http://127.0.0.1:${hub.server.address().port}`;
    for (let attempt = 0; attempt < 50; attempt += 1) {
      await new Promise((resolveWait) => setTimeout(resolveWait, 20));
      const health = await (await fetch(`${base}/api/health`)).json();
      if (health.telemetry.lastReadAt) break;
    }
    const state = await (await fetch(`${base}/api/state`)).json();
    assert.equal(state.power.batteryKwh, 10);
    assert.equal(state.power.shoreLimitW, 3000);
    assert.equal(state.water.freshGal, 40);
    assert.equal(state.climate.activeZone, "cabin");
    assert.equal(state.climate.zones.cabin.insideF, 70);
    assert.equal(state.climate.zones.cabin.mode, "auto");
    assert.equal(state.climate.zones.cabin.targetF, 68);
    assert.equal(state.climate.zones.cabin.priority, 1);
  } finally {
    await hub.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("a custom adapter supplies telemetry and receives commands", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  const writes = [];
  let closed = false;
  const adapter = {
    name: "controller",
    async read() {
      return completeSnapshot({ batteryPct: 43, freshPct: 58, propanePct: 47 });
    },
    async write(action, next) {
      writes.push({ action, next });
    },
    async close() {
      closed = true;
    },
  };
  const hub = await createHub({ dataDir: dir, tickMs: 10, adapter });
  try {
    await new Promise((resolveListen) => hub.server.listen(0, "127.0.0.1", resolveListen));
    const base = `http://127.0.0.1:${hub.server.address().port}`;
    let health = null;
    for (let attempt = 0; attempt < 50; attempt += 1) {
      await new Promise((resolveWait) => setTimeout(resolveWait, 20));
      health = await (await fetch(`${base}/api/health`)).json();
      if (health.telemetry.complete) break;
    }
    assert.equal(health.telemetry.adapter, "controller");
    assert.equal(health.telemetry.simulated, false);
    assert.equal(health.telemetry.complete, true);

    const telemetry = await (await fetch(`${base}/api/state`)).json();
    assert.equal(telemetry.power.batteryPct, 43);
    assert.equal(telemetry.water.freshPct, 58);
    assert.equal(telemetry.propanePct, 47);

    const response = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "toggleShore" }),
    });
    assert.equal(response.status, 200);
    const state = await response.json();
    assert.equal(state.power.shoreConnected, true);
    assert.equal(writes.length, 1);
    assert.equal(writes[0].action.type, "toggleShore");
    assert.equal(writes[0].next.power.shoreConnected, true);
  } finally {
    await hub.close();
    assert.equal(closed, true, "adapter close was not called");
    await rm(dir, { recursive: true, force: true });
  }
});

test("a hardware adapter module can be loaded without changing the server", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-adapter-"));
  try {
    const moduleFile = join(dir, "controller.mjs");
    await writeFile(
      moduleFile,
      [
        "export function createAdapter() {",
        "  return { name: 'file-controller', read: async () => ({}), write: async () => {} };",
        "}",
      ].join("\n"),
      "utf8",
    );
    const adapter = await loadAdapterFromModule("./controller.mjs", { baseDir: dir });
    assert.equal(adapter.name, "file-controller");
    assert.equal(typeof adapter.read, "function");
    assert.equal(typeof adapter.write, "function");

    const invalidFile = join(dir, "invalid.mjs");
    await writeFile(invalidFile, "export default {};\n", "utf8");
    await assert.rejects(
      () => loadAdapterFromModule(invalidFile),
      /createAdapter\(\) or a default factory/,
    );
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

test("a failed adapter write does not commit the command", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  let attempts = 0;
  const adapter = {
    name: "failing-write",
    async read() {
      return completeSnapshot();
    },
    async write() {
      attempts += 1;
      throw new Error("relay bus offline");
    },
  };
  const hub = await createHub({ dataDir: dir, tickMs: 10, adapter });
  try {
    await new Promise((resolveListen) => hub.server.listen(0, "127.0.0.1", resolveListen));
    const base = `http://127.0.0.1:${hub.server.address().port}`;
    for (let attempt = 0; attempt < 50; attempt += 1) {
      await new Promise((resolveWait) => setTimeout(resolveWait, 20));
      const health = await (await fetch(`${base}/api/health`)).json();
      if (health.telemetry.complete) break;
    }
    const body = JSON.stringify({
      type: "toggleShore",
      requestId: "write-unknown-123",
    });
    const response = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body,
    });
    assert.equal(response.status, 502);
    assert.match((await response.json()).error, /relay bus offline/);
    assert.equal(attempts, 1);
    const failed = await (await fetch(`${base}/api/state`)).json();
    const event = failed.events.find(
      (item) => item.code === BLOCKED_CODES.adapter,
    );
    assert.ok(event, "a failed adapter write must add an audit event");
    assert.equal(event.severity, "critical");
    assert.match(event.message, /toggleShore/);
    assert.match(event.message, /relay bus offline/);
    assert.match(event.message, /outcome may be unknown/);
    const retry = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body,
    });
    assert.equal(retry.status, 502);
    assert.match((await retry.json()).error, /outcome is unknown/);
    assert.equal(attempts, 1, "unknown command was delivered twice");
    const state = await (await fetch(`${base}/api/state`)).json();
    assert.equal(
      state.events.filter((item) => item.code === BLOCKED_CODES.adapter).length,
      1,
      "the unknown-outcome retry must not add a second event",
    );
    assert.equal(state.power.shoreConnected, false);
  } finally {
    await hub.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("a bare legacy real-mode command ledger still blocks a repeated action", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-legacy-ledger-"));
  await writeFile(
    join(dir, "commands.json"),
    JSON.stringify({ "legacy-cmd-123": { status: "applied" } }),
  );
  let writes = 0;
  const adapter = {
    name: "legacy-ledger",
    async read() {
      return completeSnapshot();
    },
    async write() {
      writes += 1;
    },
  };
  const hub = await createHub({ dataDir: dir, tickMs: 10, adapter });
  try {
    await new Promise((resolveListen) => hub.server.listen(0, "127.0.0.1", resolveListen));
    const base = `http://127.0.0.1:${hub.server.address().port}`;
    for (let attempt = 0; attempt < 50; attempt += 1) {
      await new Promise((resolveWait) => setTimeout(resolveWait, 20));
      const health = await (await fetch(`${base}/api/health`)).json();
      if (health.telemetry.complete) break;
    }
    const response = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "toggleShore", requestId: "legacy-cmd-123" }),
    });
    assert.equal(response.status, 200);
    const state = await (await fetch(`${base}/api/state`)).json();
    assert.equal(state.power.shoreConnected, false);
    assert.equal(writes, 0, "a repeated legacy request must not reach the adapter");
  } finally {
    await hub.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("a ledger failure after an adapter write is audited", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  const ledger = join(dir, "commands.json");
  const adapter = {
    name: "ledger-fails",
    async read() {
      return completeSnapshot();
    },
    async write() {
      await rm(ledger, { force: true });
      await mkdir(ledger, { recursive: true });
      await writeFile(join(ledger, "blocked"), "x");
    },
  };
  const hub = await createHub({ dataDir: dir, tickMs: 10, adapter });
  try {
    await new Promise((resolveListen) => hub.server.listen(0, "127.0.0.1", resolveListen));
    const base = `http://127.0.0.1:${hub.server.address().port}`;
    for (let attempt = 0; attempt < 50; attempt += 1) {
      await new Promise((resolveWait) => setTimeout(resolveWait, 20));
      const health = await (await fetch(`${base}/api/health`)).json();
      if (health.telemetry.complete) break;
    }
    const response = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({
        type: "toggleShore",
        requestId: "ledger-fails-123",
      }),
    });
    assert.equal(response.status, 500);
    assert.match((await response.json()).error, /ledger could not be recorded/);
    const state = await (await fetch(`${base}/api/state`)).json();
    const event = state.events.find(
      (item) => item.code === BLOCKED_CODES.adapter,
    );
    assert.ok(event, "a ledger failure must add an audit event");
    assert.equal(event.severity, "critical");
    assert.match(event.message, /toggleShore/);
    assert.match(event.message, /ledger/);
    assert.match(event.message, /outcome may be unknown/);
  } finally {
    await hub.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("a pending ledger failure does not make a retry look applied", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-pending-ledger-"));
  const ledger = join(dir, "commands.json");
  const hub = await createHub({ dataDir: dir, tickMs: 0 });
  try {
    await new Promise((resolveListen) => hub.server.listen(0, "127.0.0.1", resolveListen));
    const base = `http://127.0.0.1:${hub.server.address().port}`;
    await mkdir(ledger, { recursive: true });
    await writeFile(join(ledger, "blocked"), "x");
    const requestId = "pending-ledger-123";
    const send = () =>
      fetch(`${base}/api/action`, {
        method: "POST",
        headers: { "content-type": "application/json", origin: base },
        body: JSON.stringify({ type: "toggleShore", requestId }),
      });

    const failed = await send();
    assert.equal(failed.status, 500);
    assert.match((await failed.json()).error, /ledger could not be recorded/);
    const blocked = await (await fetch(`${base}/api/state`)).json();
    assert.equal(blocked.power.shoreConnected, false);

    await rm(ledger, { recursive: true, force: true });
    const retry = await send();
    assert.equal(retry.status, 200);
    assert.equal((await retry.json()).power.shoreConnected, true);
  } finally {
    await hub.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("a slow adapter write is bounded instead of blocking the hub", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  const adapter = {
    name: "slow-write",
    async read() {
      return completeSnapshot();
    },
    write() {
      return new Promise(() => {});
    },
  };
  const hub = await createHub({ dataDir: dir, tickMs: 10, adapterTimeoutMs: 30, adapter });
  try {
    await new Promise((resolveListen) => hub.server.listen(0, "127.0.0.1", resolveListen));
    const base = `http://127.0.0.1:${hub.server.address().port}`;
    for (let attempt = 0; attempt < 50; attempt += 1) {
      await new Promise((resolveWait) => setTimeout(resolveWait, 20));
      const health = await (await fetch(`${base}/api/health`)).json();
      if (health.telemetry.complete) break;
    }
    const started = Date.now();
    const response = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "toggleShore" }),
    });
    assert.equal(response.status, 502);
    assert.match((await response.json()).error, /timed out/);
    assert.ok(Date.now() - started < 1000, "write timeout did not release the hub");
    const state = await (await fetch(`${base}/api/state`)).json();
    const event = state.events.find(
      (item) => item.code === BLOCKED_CODES.adapter,
    );
    assert.ok(event, "a write timeout must add an audit event");
    assert.match(event.message, /timed out/);
    assert.equal(state.power.shoreConnected, false);
  } finally {
    await hub.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("an unknown command outcome survives a hub restart", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  let attempts = 0;
  const adapter = {
    name: "unknown-write",
    async read() {
      return completeSnapshot();
    },
    async write() {
      attempts += 1;
      throw new Error("controller timeout");
    },
  };
  const requestId = "durable-unknown-123";
  const send = async (base) =>
    fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "toggleShore", requestId }),
    });
  const start = async () => {
    const hub = await createHub({ dataDir: dir, tickMs: 10, adapter });
    await new Promise((resolveListen) => hub.server.listen(0, "127.0.0.1", resolveListen));
    const base = `http://127.0.0.1:${hub.server.address().port}`;
    for (let attempt = 0; attempt < 50; attempt += 1) {
      await new Promise((resolveWait) => setTimeout(resolveWait, 20));
      const health = await (await fetch(`${base}/api/health`)).json();
      if (health.telemetry.complete) break;
    }
    return { hub, base };
  };
  try {
    const first = await start();
    try {
      assert.equal((await send(first.base)).status, 502);
      assert.equal(attempts, 1);
    } finally {
      await first.hub.close();
    }
    const second = await start();
    try {
      assert.equal((await send(second.base)).status, 502);
      assert.equal(attempts, 1, "durable unknown outcome was delivered again");
      const state = await (await fetch(`${second.base}/api/state`)).json();
      assert.ok(
        state.events.find((item) => item.code === BLOCKED_CODES.adapter),
        "the failed command event must survive a restart",
      );
    } finally {
      await second.hub.close();
    }
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

test("a slow adapter read is bounded and leaves the hub responsive", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  const adapter = {
    name: "slow-read",
    read() {
      return new Promise(() => {});
    },
    async write() {},
  };
  const hub = await createHub({ dataDir: dir, tickMs: 10, adapterTimeoutMs: 30, adapter });
  try {
    await new Promise((resolveListen) => hub.server.listen(0, "127.0.0.1", resolveListen));
    const base = `http://127.0.0.1:${hub.server.address().port}`;
    let health = null;
    for (let attempt = 0; attempt < 50; attempt += 1) {
      await new Promise((resolveWait) => setTimeout(resolveWait, 20));
      health = await (await fetch(`${base}/api/health`)).json();
      if (/timed out/.test(health.telemetry.error || "")) break;
    }
    assert.match(health.telemetry.error, /timed out/);
    assert.equal(health.telemetry.stale, true);
    const blocked = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "toggleShore" }),
    });
    assert.equal(blocked.status, 503);
  } finally {
    await hub.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("a stale refusal is not delayed by a slow adapter read", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  const adapter = {
    name: "slow-refusal",
    read() {
      return new Promise(() => {});
    },
    async write() {},
  };
  const hub = await createHub({
    dataDir: dir,
    tickMs: 10,
    adapterTimeoutMs: 1000,
    adapter,
  });
  try {
    await new Promise((resolveListen) => hub.server.listen(0, "127.0.0.1", resolveListen));
    const base = `http://127.0.0.1:${hub.server.address().port}`;
    let health = null;
    for (let attempt = 0; attempt < 100; attempt += 1) {
      await new Promise((resolveWait) => setTimeout(resolveWait, 20));
      health = await (await fetch(`${base}/api/health`)).json();
      if (/timed out/.test(health.telemetry.error || "")) break;
    }
    assert.match(health.telemetry.error, /timed out/);
    const started = Date.now();
    const blocked = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "toggleShore" }),
    });
    const elapsed = Date.now() - started;
    assert.equal(blocked.status, 503);
    assert.ok(elapsed < 700, `stale refusal took ${elapsed}ms`);
  } finally {
    await hub.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("adapter close failures are reported without hanging shutdown", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  const adapter = {
    name: "close-fails",
    async read() {
      return completeSnapshot();
    },
    async write() {},
    async close() {
      throw new Error("serial port busy");
    },
  };
  const hub = await createHub({ dataDir: dir, tickMs: 0, adapter });
  try {
    assert.equal(await hub.close(), false);
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

test("a hanging adapter close is bounded", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  const adapter = {
    name: "close-hangs",
    async read() {
      return completeSnapshot();
    },
    async write() {},
    close() {
      return new Promise(() => {});
    },
  };
  const hub = await createHub({ dataDir: dir, tickMs: 0, adapterTimeoutMs: 30, adapter });
  try {
    const started = Date.now();
    assert.equal(await hub.close(), false);
    assert.ok(Date.now() - started < 1000, "adapter close timeout did not release shutdown");
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

test("security zone changes require a confirmation", async () => {
  await withHub(async ({ base }) => {
    const blocked = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "setSecurityZone", zone: "entry", enabled: false }),
    });
    assert.equal(blocked.status, 400);
    const confirmed = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({
        type: "setSecurityZone",
        zone: "entry",
        enabled: false,
        confirmation: "SECURITY ZONE",
      }),
    });
    assert.equal(confirmed.status, 200);
    assert.equal((await confirmed.json()).security.zones.entry, false);
  });
});

test("adapter mode fails closed until fresh telemetry arrives", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  const adapter = {
    name: "empty",
    async read() {
      return {};
    },
    async write() {},
  };
  const hub = await createHub({ dataDir: dir, tickMs: 10, adapter });
  try {
    await new Promise((resolveListen) => hub.server.listen(0, "127.0.0.1", resolveListen));
    const base = `http://127.0.0.1:${hub.server.address().port}`;
    let health = null;
    for (let attempt = 0; attempt < 50; attempt += 1) {
      await new Promise((resolveWait) => setTimeout(resolveWait, 20));
      health = await (await fetch(`${base}/api/health`)).json();
      if (health.telemetry.error) break;
    }
    assert.equal(health.telemetry.simulated, false);
    assert.equal(health.telemetry.stale, true);
    assert.match(health.telemetry.error, /no telemetry/i);
    assert.equal(health.telemetry.lastReadAt, null);

    const state = await (await fetch(`${base}/api/state`)).json();
    assert.ok(
      state.events.some((event) => /adapter mode/.test(event.message)),
      "adapter startup is not recorded",
    );
    assert.ok(
      !state.events.some((event) => /simulated mode/.test(event.message)),
      "adapter startup claims simulated mode",
    );

    const blocked = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "toggleShore" }),
    });
    assert.equal(blocked.status, 503);
    const staleEvent = await waitForEvent(base, BLOCKED_CODES.telemetryStale);
    assert.equal(staleEvent?.severity, "warning");
    assert.equal(
      staleEvent?.message,
      "Command blocked (toggleShore): controller data is stale.",
    );
  } finally {
    await hub.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("a stale refusal event survives a hub restart", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  let first = null;
  let second = null;
  try {
    first = await createHub({
      dataDir: dir,
      tickMs: 10,
      adapter: {
        name: "empty",
        async read() {
          return {};
        },
        async write() {},
      },
    });
    await new Promise((resolveListen) => first.server.listen(0, "127.0.0.1", resolveListen));
    const base = `http://127.0.0.1:${first.server.address().port}`;
    for (let attempt = 0; attempt < 50; attempt += 1) {
      await new Promise((resolveWait) => setTimeout(resolveWait, 20));
      const health = await (await fetch(`${base}/api/health`)).json();
      if (health.telemetry.stale) break;
    }
    const blocked = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "toggleShore" }),
    });
    assert.equal(blocked.status, 503);
    assert.ok(await waitForEvent(base, BLOCKED_CODES.telemetryStale));
    await first.close();
    first = null;

    second = await createHub({
      dataDir: dir,
      tickMs: 0,
      adapter: {
        name: "complete",
        async read() {
          return completeSnapshot();
        },
        async write() {},
      },
    });
    await new Promise((resolveListen) => second.server.listen(0, "127.0.0.1", resolveListen));
    const reopenedBase = `http://127.0.0.1:${second.server.address().port}`;
    const state = await (await fetch(`${reopenedBase}/api/state`)).json();
    const event = state.events.find(
      (item) => item.code === BLOCKED_CODES.telemetryStale,
    );
    assert.equal(
      event?.message,
      "Command blocked (toggleShore): controller data is stale.",
    );
  } finally {
    if (first) await first.close();
    if (second) await second.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("partial adapter telemetry is reported and keeps commands locked", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  const adapter = {
    name: "partial",
    async read() {
      return { power: { batteryPct: 42, inverterOn: true } };
    },
    async write() {},
  };
  const hub = await createHub({ dataDir: dir, tickMs: 10, adapter });
  try {
    await new Promise((resolveListen) => hub.server.listen(0, "127.0.0.1", resolveListen));
    const base = `http://127.0.0.1:${hub.server.address().port}`;
    let health = null;
    for (let attempt = 0; attempt < 50; attempt += 1) {
      await new Promise((resolveWait) => setTimeout(resolveWait, 20));
      health = await (await fetch(`${base}/api/health`)).json();
      if (health.telemetry.lastReadAt) break;
    }
    assert.equal(health.telemetry.stale, false);
    assert.equal(health.telemetry.complete, false);
    assert.deepEqual(health.telemetry.groups, []);
    assert.equal(health.telemetry.simulated, false);
    const blocked = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "toggleShore" }),
    });
    assert.equal(blocked.status, 503);
    assert.match((await blocked.json()).error, /incomplete/i);
    const incompleteEvent = await waitForEvent(
      base,
      BLOCKED_CODES.telemetryIncomplete,
    );
    assert.equal(incompleteEvent?.severity, "warning");
    assert.equal(
      incompleteEvent?.message,
      "Command blocked (toggleShore): controller data is incomplete.",
    );
  } finally {
    await hub.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("a lone safety alarm is shown while commands stay locked", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  const adapter = {
    name: "safety-only",
    async read() {
      return { safety: { smoke: true } };
    },
    async write() {},
  };
  const hub = await createHub({ dataDir: dir, tickMs: 10, adapter });
  try {
    await new Promise((resolveListen) => hub.server.listen(0, "127.0.0.1", resolveListen));
    const base = `http://127.0.0.1:${hub.server.address().port}`;
    let health = null;
    for (let attempt = 0; attempt < 50; attempt += 1) {
      await new Promise((resolveWait) => setTimeout(resolveWait, 20));
      health = await (await fetch(`${base}/api/health`)).json();
      if (health.telemetry.lastReadAt) break;
    }
    assert.equal(health.telemetry.error, null);
    assert.deepEqual(health.telemetry.groups, []);
    assert.equal(health.telemetry.complete, false);

    const state = await (await fetch(`${base}/api/state`)).json();
    assert.equal(state.safety.smoke, true);
    assert.equal(state.safety.connected.smoke, true);
    assert.ok(state.alerts.some((alert) => alert.key === "smoke-alarm"));

    const blocked = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "toggleShore" }),
    });
    assert.equal(blocked.status, 503);
    assert.match((await blocked.json()).error, /incomplete/i);
  } finally {
    await hub.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("one reading per group is applied but cannot unlock commands", async () => {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  const adapter = {
    name: "thin",
    async read() {
      return {
        power: { batteryPct: 42 },
        water: { freshPct: 50 },
        climate: { outsideF: 57 },
        security: { door: "closed" },
        safety: { smoke: false },
        coach: { parkingBrake: true },
        vehicle: { engineOn: false },
        comms: { links: { starlink: { online: true } } },
      };
    },
    async write() {},
  };
  const hub = await createHub({ dataDir: dir, tickMs: 10, adapter });
  try {
    await new Promise((resolveListen) => hub.server.listen(0, "127.0.0.1", resolveListen));
    const base = `http://127.0.0.1:${hub.server.address().port}`;
    let health = null;
    for (let attempt = 0; attempt < 50; attempt += 1) {
      await new Promise((resolveWait) => setTimeout(resolveWait, 20));
      health = await (await fetch(`${base}/api/health`)).json();
      if (health.telemetry.lastReadAt) break;
    }
    assert.equal(health.telemetry.complete, false);
    assert.deepEqual(health.telemetry.groups, []);
    const state = await (await fetch(`${base}/api/state`)).json();
    assert.equal(state.power.batteryPct, 42);

    const blocked = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "toggleShore" }),
    });
    assert.equal(blocked.status, 503);
    assert.match((await blocked.json()).error, /incomplete/i);
  } finally {
    await hub.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("an empty message draft is refused with an audit event", async () => {
  await withHub(async ({ base }) => {
    const response = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "queueMessage", text: "   " }),
    });
    assert.equal(response.status, 200);
    const state = await response.json();
    assert.equal(state.comms.outbox.length, 0);
    const event = state.events.find((item) => item.code === BLOCKED_CODES.draft);
    assert.equal(event?.message, "Draft not saved: message is empty.");
  });
});

test("confirmation refusals are audited once and a correct retry is silent", async () => {
  await withHub(async ({ base }) => {
    const confirmationEvents = async (minimum) => {
      for (let attempt = 0; attempt < 50; attempt += 1) {
        const state = await (await fetch(`${base}/api/state`)).json();
        const events = state.events.filter(
          (item) => item.code === BLOCKED_CODES.confirmation,
        );
        if (events.length >= minimum) return events;
        await new Promise((resolveWait) => setTimeout(resolveWait, 20));
      }
      return [];
    };

    const send = (action) =>
      fetch(`${base}/api/action`, {
        method: "POST",
        headers: { "content-type": "application/json", origin: base },
        body: JSON.stringify(action),
      });

    const missing = await send({
      type: "setSafetySensor",
      sensor: "smoke",
      active: true,
    });
    assert.equal(missing.status, 400);
    assert.equal((await missing.json()).error, "explicit confirmation required");
    let events = await confirmationEvents(1);
    assert.equal(events.length, 1);
    assert.equal(events[0].severity, "warning");
    assert.match(events[0].message, /setSafetySensor/);
    assert.match(events[0].message, /explicit confirmation required/);

    const wrong = await send({
      type: "setSafetySensor",
      sensor: "smoke",
      active: true,
      confirmation: "WRONG",
    });
    assert.equal(wrong.status, 400);
    events = await confirmationEvents(2);
    assert.equal(events.length, 2);
    assert.match(events[0].message, /setSafetySensor/);

    const conditional = await send({ type: "setSecurityMode", mode: "disarmed" });
    assert.equal(conditional.status, 400);
    events = await confirmationEvents(3);
    assert.equal(events.length, 3);
    assert.match(events[0].message, /setSecurityMode/);

    const confirmed = await send({
      type: "setSafetySensor",
      sensor: "smoke",
      active: true,
      confirmation: "TEST SAFETY",
    });
    assert.equal(confirmed.status, 200);
    // Give a stray log a moment to appear; a correct action must add none.
    await new Promise((resolveWait) => setTimeout(resolveWait, 200));
    const state = await (await fetch(`${base}/api/state`)).json();
    assert.equal(
      state.events.filter((item) => item.code === BLOCKED_CODES.confirmation).length,
      3,
    );
  });
});

test("clearing the event history requires confirmation and records the clear", async () => {
  await withHub(async ({ base }) => {
    const refused = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "clearEvents" }),
    });
    assert.equal(refused.status, 400);
    assert.equal((await refused.json()).error, "explicit confirmation required");
    const refusal = await waitForEvent(base, BLOCKED_CODES.confirmation);
    assert.ok(refusal, "the refused clear must be audited");
    const refusedState = await (await fetch(`${base}/api/state`)).json();
    assert.ok(
      refusedState.events.some(
        (item) => item.message === "Hub started in simulated mode.",
      ),
      "the refused clear must not wipe the trail",
    );

    const cleared = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({
        type: "clearEvents",
        confirmation: "CLEAR EVENTS",
      }),
    });
    assert.equal(cleared.status, 200);
    const state = await cleared.json();
    assert.equal(state.events.length, 1);
    assert.equal(state.events[0].code, BLOCKED_CODES.eventsCleared);
    assert.equal(state.events[0].severity, "warning");
    assert.equal(state.events[0].message, "Event history cleared.");
  });
});

test("generator actions require confirmation and malformed payloads are rejected", async () => {
  await withHub(async ({ base }) => {
    const noConfirm = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "toggleGenerator" }),
    });
    assert.equal(noConfirm.status, 400);
    const autoStarted = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "toggleGenerator", confirmation: "GENERATOR" }),
    });
    assert.equal(autoStarted.status, 200);
    assert.equal((await autoStarted.json()).power.generatorOn, true);
    const boondock = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "setMode", mode: "boondock" }),
    });
    assert.equal(boondock.status, 200);
    const confirmed = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "toggleGenerator", confirmation: "GENERATOR" }),
    });
    assert.equal(confirmed.status, 200);
    assert.equal((await confirmed.json()).power.generatorOn, true);

    const modeNoConfirm = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({ type: "setMode", mode: "generator" }),
    });
    assert.equal(modeNoConfirm.status, 400);
    const modeConfirmed = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({
        type: "setMode",
        mode: "generator",
        confirmation: "GENERATOR MODE",
      }),
    });
    assert.equal(modeConfirmed.status, 200);

    const malformed = await fetch(`${base}/api/action`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: base },
      body: JSON.stringify({
        type: "setSecurityZone",
        zone: "entry",
        confirmation: "SECURITY ZONE",
      }),
    });
    assert.equal(malformed.status, 400);
    assert.match((await malformed.json()).error, /invalid action payload/i);
  });
});