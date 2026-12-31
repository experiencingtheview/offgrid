// Local RV Hub server. It serves the control surface and keeps the canonical
// state on disk. The demo telemetry lives in the js/model modules; configure a
// server-side adapter before connecting real relays or sensors.

import { timingSafeEqual } from "node:crypto";
import { createServer } from "node:http";
import { isIP } from "node:net";
import { mkdir, readFile, rename, writeFile } from "node:fs/promises";
import { dirname, relative, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import {
  AdapterError,
  applyTelemetryPatch,
  assertAdapter,
  createDemoAdapter,
  createHttpAdapter,
  parseTelemetry,
} from "./js/adapter.js";
import { loadAdapterFromModule } from "./js/adapter-loader.js";
import {
  SIMULATED_LABEL,
  applyScenario,
  listScenarios,
  scenarioById,
} from "./js/simulator.js";
import {
  isAllowedBindHost,
  normalizeAuthCredential,
  parsePublicOrigin,
} from "./js/config-policy.js";
import {
  BLOCKED_CODES,
  STATE_VERSION,
  TELEMETRY_GROUP_KEYS,
  confirmationFor,
  createInitialState,
  derive,
  normalizeState,
  reduce,
  tick,
  logEvent,
} from "./js/state.js";
import {
  HISTORY_SAMPLE_MS,
  appendHistorySample,
  createHistoryPoint,
  historyResponse,
  normalizeHistorySamples,
} from "./js/history.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const DEFAULT_HOST = "127.0.0.1";
const DEFAULT_PORT = 8787;
const DEFAULT_TICK_MS = 1000;
const DEFAULT_SAVE_MS = 5000;
const HISTORY_FLUSH_MS = 5 * 60_000;
const ADAPTER_STALE_MS = 15_000;
const DEFAULT_ADAPTER_TIMEOUT_MS = 5_000;
const MAX_BODY_BYTES = 8 * 1024;
const REQUEST_ID_RE = /^[A-Za-z0-9_-]{8,128}$/;
const DEFAULT_AUTH_MAX_FAILURES = 5;
const DEFAULT_AUTH_FAILURE_WINDOW_MS = 60_000;
const DEFAULT_AUTH_LOCKOUT_MS = 30_000;
const MAX_AUTH_CLIENTS = 512;
const DEMO_TOUR = [
  "DEMO MODE: every reading is fake and labelled SIMULATED.",
  "Open Power, Water, and Climate to see simulated battery, solar, temperature, and tank data.",
  "Alerts are labelled SIMULATED and are not real safety alerts.",
  "Load a scenario from /api/simulator/scenarios to teach one lesson at a time.",
  "Stop the demo with Ctrl+C. Real RV Hub data is in a separate folder and was not touched.",
];

const STATIC_FILES = new Map([
  ["/", { file: "index.html", type: "text/html; charset=utf-8" }],
  ["/index.html", { file: "index.html", type: "text/html; charset=utf-8" }],
  ["/styles.css", { file: "styles.css", type: "text/css; charset=utf-8" }],
  ["/js/app.js", { file: "js/app.js", type: "text/javascript; charset=utf-8" }],
  ["/js/demo.js", { file: "js/demo.js", type: "text/javascript; charset=utf-8" }],
  ["/js/accessibility.js", { file: "js/accessibility.js", type: "text/javascript; charset=utf-8" }],
  ["/js/app/runtime.js", { file: "js/app/runtime.js", type: "text/javascript; charset=utf-8" }],
  ["/js/app/client.js", { file: "js/app/client.js", type: "text/javascript; charset=utf-8" }],
  ["/js/app/dispatch.js", { file: "js/app/dispatch.js", type: "text/javascript; charset=utf-8" }],
  ["/js/app/actions.js", { file: "js/app/actions.js", type: "text/javascript; charset=utf-8" }],
  ["/js/app/events.js", { file: "js/app/events.js", type: "text/javascript; charset=utf-8" }],
  ["/js/app/idle.js", { file: "js/app/idle.js", type: "text/javascript; charset=utf-8" }],
  ["/js/adapter.js", { file: "js/adapter.js", type: "text/javascript; charset=utf-8" }],
  ["/js/state.js", { file: "js/state.js", type: "text/javascript; charset=utf-8" }],
  ["/js/history.js", { file: "js/history.js", type: "text/javascript; charset=utf-8" }],
  ["/js/render.js", { file: "js/render.js", type: "text/javascript; charset=utf-8" }],
  ["/js/render/history.js", { file: "js/render/history.js", type: "text/javascript; charset=utf-8" }],
  ["/js/render/helpers.js", { file: "js/render/helpers.js", type: "text/javascript; charset=utf-8" }],
  ["/js/render/power.js", { file: "js/render/power.js", type: "text/javascript; charset=utf-8" }],
  ["/js/render/water.js", { file: "js/render/water.js", type: "text/javascript; charset=utf-8" }],
  ["/js/render/climate.js", { file: "js/render/climate.js", type: "text/javascript; charset=utf-8" }],
  ["/js/render/security.js", { file: "js/render/security.js", type: "text/javascript; charset=utf-8" }],
  ["/js/render/comms.js", { file: "js/render/comms.js", type: "text/javascript; charset=utf-8" }],
  ["/js/render/coach.js", { file: "js/render/coach.js", type: "text/javascript; charset=utf-8" }],
  ["/js/render/safety.js", { file: "js/render/safety.js", type: "text/javascript; charset=utf-8" }],
  ["/js/render/shell.js", { file: "js/render/shell.js", type: "text/javascript; charset=utf-8" }],
  ["/js/telemetry.js", { file: "js/telemetry.js", type: "text/javascript; charset=utf-8" }],
  ["/js/dom.js", { file: "js/dom.js", type: "text/javascript; charset=utf-8" }],
  ["/js/model/core.js", { file: "js/model/core.js", type: "text/javascript; charset=utf-8" }],
  ["/js/model/normalize.js", { file: "js/model/normalize.js", type: "text/javascript; charset=utf-8" }],
  ["/js/model/alerts.js", { file: "js/model/alerts.js", type: "text/javascript; charset=utf-8" }],
  ["/js/model/tick.js", { file: "js/model/tick.js", type: "text/javascript; charset=utf-8" }],
  ["/js/model/actions.js", { file: "js/model/actions.js", type: "text/javascript; charset=utf-8" }],
  ["/js/model/format.js", { file: "js/model/format.js", type: "text/javascript; charset=utf-8" }],
]);

class HttpError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

function securityHeaders(type) {
  return {
    "cache-control": "no-cache",
    "content-type": type,
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "permissions-policy": "camera=(), microphone=(), geolocation=()",
    "content-security-policy":
      "default-src 'self'; connect-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
  };
}

function sendJson(res, status, value, extra = {}) {
  const body = `${JSON.stringify(value)}\n`;
  res.writeHead(status, {
    ...securityHeaders("application/json; charset=utf-8"),
    "cache-control": "no-store",
    ...extra,
  });
  res.end(res.req?.method === "HEAD" ? undefined : body);
}

function sendError(res, status, message, extra = {}) {
  sendJson(res, status, { error: message }, extra);
}

function secretMatches(expected, supplied) {
  const expectedBuffer = Buffer.from(expected, "utf8");
  const actualBuffer = Buffer.from(supplied, "utf8");
  return (
    expectedBuffer.length === actualBuffer.length &&
    timingSafeEqual(expectedBuffer, actualBuffer)
  );
}

function suppliedCredential(req) {
  const bearer = String(req.headers.authorization || "").match(/^Bearer\s+(.+)$/i);
  const supplied = bearer ? bearer[1] : req.headers["x-rv-hub-token"];
  return typeof supplied === "string" ? supplied : null;
}

function accessAllowed(supplied, credential) {
  return supplied !== null && credential !== null && secretMatches(credential, supplied);
}

function clientKey(req, trustProxy) {
  if (trustProxy) {
    const forwarded = req.headers["x-forwarded-for"];
    if (typeof forwarded === "string") {
      const address = forwarded.split(",")[0].trim();
      if (isIP(address)) return address;
    }
  }
  return req.socket.remoteAddress || "local";
}

function sendUnauthorized(res) {
  return sendError(res, 401, "access token or PIN required", {
    "www-authenticate": "Bearer realm=\"rv-hub\"",
  });
}

function sendTooManyAttempts(res, retryAfterMs) {
  return sendError(res, 429, "too many failed access attempts; retry later", {
    "retry-after": String(Math.max(1, Math.ceil(retryAfterMs / 1000))),
  });
}

function requestHostUrl(req, publicOrigin = null) {
  const host = req.headers.host;
  if (!host) return null;
  try {
    const parsed = new URL(`${publicOrigin?.protocol || "http:"}//${host}`);
    if (
      parsed.username ||
      parsed.password ||
      parsed.pathname !== "/" ||
      parsed.search ||
      parsed.hash
    ) {
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

function hostAllowed(req, publicOrigin = null) {
  const parsed = requestHostUrl(req, publicOrigin);
  if (!parsed) return false;
  const name = parsed.hostname.toLowerCase();
  if (["127.0.0.1", "localhost", "[::1]", "::1"].includes(name)) return true;
  return Boolean(
    publicOrigin && parsed.host.toLowerCase() === publicOrigin.host,
  );
}

function originAllowed(req, publicOrigin = null) {
  const origin = req.headers.origin;
  if (!origin) return true; // curl and same-origin navigations may omit it
  try {
    const parsed = new URL(origin);
    const requestHost = requestHostUrl(req, publicOrigin);
    if (!requestHost) return false;
    if (publicOrigin && requestHost.host.toLowerCase() === publicOrigin.host) {
      return parsed.origin === publicOrigin.origin;
    }
    return parsed.host.toLowerCase() === requestHost.host.toLowerCase();
  } catch {
    return false;
  }
}

async function readBody(req) {
  let total = 0;
  const chunks = [];
  for await (const chunk of req) {
    total += chunk.length;
    if (total > MAX_BODY_BYTES) {
      throw new HttpError(413, "request body is too large");
    }
    chunks.push(chunk);
  }
  return Buffer.concat(chunks);
}

function stateFile(dataDir) {
  return resolve(dataDir, "state.json");
}

function commandLedgerFile(dataDir) {
  return resolve(dataDir, "commands.json");
}

function historyFile(dataDir) {
  return resolve(dataDir, "history.json");
}

async function loadCommandLedger(dataDir, { simulated = null } = {}) {
  const ledger = new Map();
  let raw;
  try {
    raw = JSON.parse(await readFile(commandLedgerFile(dataDir), "utf8"));
  } catch (error) {
    if (error && error.code !== "ENOENT") {
      console.warn(`rv-hub: ignoring unreadable command ledger: ${error.message}`);
    }
    return ledger;
  }
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return ledger;
  let entries = raw;
  const wrapped =
    raw.entries && typeof raw.entries === "object" && !Array.isArray(raw.entries);
  if (wrapped) {
    // Simulated and real command ledgers never share entries. A legacy bare
    // ledger has no marker and stays real-only.
    if (simulated === true && raw.simulated !== true) return ledger;
    if (simulated === false && raw.simulated === true) return ledger;
    entries = raw.entries;
  } else if (simulated === true) {
    return ledger;
  }
  for (const [id, record] of Object.entries(entries)) {
    if (
      !REQUEST_ID_RE.test(id) ||
      !record ||
      !["pending", "unknown", "applied"].includes(record.status)
    ) {
      continue;
    }
    ledger.set(id, {
      status: record.status === "pending" ? "unknown" : record.status,
    });
  }
  return ledger;
}

async function saveCommandLedger(dataDir, ledger, { simulated = false } = {}) {
  await mkdir(dataDir, { recursive: true });
  const file = commandLedgerFile(dataDir);
  const temporary = `${file}.${process.pid}.tmp`;
  const payload = {
    simulated: simulated === true,
    entries: Object.fromEntries(ledger),
  };
  await writeFile(temporary, `${JSON.stringify(payload, null, 2)}\n`, {
    encoding: "utf8",
    mode: 0o600,
  });
  await rename(temporary, file);
}

function withAdapterTimeout(work, timeoutMs, label) {
  const result = Promise.resolve().then(work);
  let timer;
  const timeout = new Promise((_resolve, reject) => {
    timer = setTimeout(
      () => reject(new AdapterError(`${label} timed out after ${timeoutMs}ms`)),
      timeoutMs,
    );
  });
  return Promise.race([result, timeout]).finally(() => clearTimeout(timer));
}

async function loadState(dataDir, { simulated = null } = {}) {
  const file = stateFile(dataDir);
  try {
    const parsed = JSON.parse(await readFile(file, "utf8"));
    // Never mix simulated records with a real controller's state. A legacy
    // file with no marker was written by the simulator, so real mode skips it.
    if (simulated !== null) {
      const stored = parsed && parsed.simulated;
      if (simulated && stored === false) return createInitialState();
      if (!simulated && stored !== false) return createInitialState();
    }
    return normalizeState(parsed);
  } catch (error) {
    if (error && error.code !== "ENOENT") {
      console.warn(`rv-hub: ignoring unreadable state at ${file}: ${error.message}`);
    }
    return createInitialState();
  }
}

async function saveState(dataDir, state) {
  await mkdir(dataDir, { recursive: true });
  const file = stateFile(dataDir);
  const temporary = `${file}.${process.pid}.tmp`;
  await writeFile(temporary, `${JSON.stringify(state, null, 2)}\n`, {
    encoding: "utf8",
    mode: 0o600,
  });
  await rename(temporary, file);
}

async function assertDemoFolderSafe(dataDir) {
  // Demo mode must never load over real state or history and then save fake
  // values into the same files. Refuse a folder unless every existing marker
  // explicitly says it is simulated data.
  const checks = [
    ["state", stateFile(dataDir), false],
    ["history", historyFile(dataDir), false],
    ["commands", commandLedgerFile(dataDir), true],
  ];
  for (const [label, file, requireEntries] of checks) {
    let raw;
    try {
      raw = await readFile(file, "utf8");
    } catch (error) {
      if (error && error.code === "ENOENT") continue;
      throw new Error(`demo mode could not check ${label} file safety: ${error.message}`);
    }
    let parsed;
    try {
      parsed = JSON.parse(raw);
    } catch {
      throw new Error(
        `demo mode refuses this folder: ${label}.json is unreadable and may hold real data. Use a separate demo data folder.`,
      );
    }
    const safe =
      parsed &&
      typeof parsed === "object" &&
      !Array.isArray(parsed) &&
      parsed.simulated === true &&
      (!requireEntries ||
        (parsed.entries && typeof parsed.entries === "object" && !Array.isArray(parsed.entries)));
    if (!safe) {
      throw new Error(
        `demo mode refuses this folder because ${label}.json may hold real data (simulated is not true). Use a separate demo data folder.`,
      );
    }
  }
}

async function loadHistory(dataDir, { simulated = null } = {}) {
  const file = historyFile(dataDir);
  try {
    const parsed = JSON.parse(await readFile(file, "utf8"));
    if (simulated !== null && parsed && typeof parsed === "object") {
      // Simulated and real records never share a history. A legacy file with
      // no marker came from the simulator, so real mode skips it.
      if (simulated && parsed.simulated === false) return [];
      if (!simulated && parsed.simulated !== false) return [];
      const samples = Array.isArray(parsed.samples) ? parsed.samples : [];
      const filtered = samples.filter((sample) =>
        simulated ? sample?.simulated !== false : sample?.simulated === false,
      );
      return normalizeHistorySamples({ ...parsed, samples: filtered }, Date.now());
    }
    return normalizeHistorySamples(parsed, Date.now());
  } catch (error) {
    if (error && error.code !== "ENOENT") {
      console.warn(`rv-hub: ignoring unreadable history at ${file}: ${error.message}`);
    }
    return [];
  }
}

async function saveHistory(dataDir, samples, simulated = false) {
  await mkdir(dataDir, { recursive: true });
  const file = historyFile(dataDir);
  const temporary = `${file}.${process.pid}.tmp`;
  await writeFile(
    temporary,
    `${JSON.stringify({ version: 1, simulated: Boolean(simulated), samples })}\n`,
    {
      encoding: "utf8",
      mode: 0o600,
    },
  );
  await rename(temporary, file);
}

async function serveStatic(req, res, pathname) {
  const entry = STATIC_FILES.get(pathname);
  if (!entry) return sendError(res, 404, "not found");
  const file = resolve(HERE, entry.file);
  const local = relative(HERE, file);
  if (local.startsWith("..") || local.includes("..")) {
    return sendError(res, 404, "not found");
  }
  try {
    const body = await readFile(file);
    res.writeHead(200, {
      ...securityHeaders(entry.type),
      "content-length": String(body.length),
    });
    res.end(req.method === "HEAD" ? undefined : body);
  } catch {
    sendError(res, 404, "not found");
  }
}

export { loadAdapterFromModule } from "./js/adapter-loader.js";

export async function createHub({
  dataDir = resolve(HERE, "data"),
  tickMs = DEFAULT_TICK_MS,
  saveMs = DEFAULT_SAVE_MS,
  adapterTimeoutMs = DEFAULT_ADAPTER_TIMEOUT_MS,
  historySampleMs = HISTORY_SAMPLE_MS,
  authToken = process.env.RV_HUB_TOKEN ?? null,
  authPin = process.env.RV_HUB_PIN ?? null,
  publicOrigin = process.env.RV_HUB_PUBLIC_ORIGIN ?? null,
  trustProxy = process.env.RV_HUB_TRUST_PROXY === "1",
  authMaxFailures = DEFAULT_AUTH_MAX_FAILURES,
  authFailureWindowMs = DEFAULT_AUTH_FAILURE_WINDOW_MS,
  authLockoutMs = DEFAULT_AUTH_LOCKOUT_MS,
  adapter = createDemoAdapter(),
  demo = false,
} = {}) {
  assertAdapter(adapter);
  if (!Number.isFinite(adapterTimeoutMs) || adapterTimeoutMs <= 0) {
    throw new AdapterError("adapterTimeoutMs must be a positive number");
  }
  if (!Number.isFinite(historySampleMs) || historySampleMs <= 0) {
    throw new Error("historySampleMs must be a positive number");
  }
  const authCredential = normalizeAuthCredential({ authToken, authPin });
  const allowedPublicOrigin = parsePublicOrigin(publicOrigin);
  if (allowedPublicOrigin && authCredential === null) {
    throw new Error("publicOrigin requires authToken or authPin");
  }
  if (typeof trustProxy !== "boolean") {
    throw new Error("trustProxy must be a boolean");
  }
  if (!Number.isInteger(authMaxFailures) || authMaxFailures < 1) {
    throw new Error("authMaxFailures must be a positive integer");
  }
  if (!Number.isFinite(authFailureWindowMs) || authFailureWindowMs <= 0) {
    throw new Error("authFailureWindowMs must be a positive number");
  }
  if (!Number.isFinite(authLockoutMs) || authLockoutMs <= 0) {
    throw new Error("authLockoutMs must be a positive number");
  }
  const authAttempts = new Map();
  const authGate = (req, res) => {
    if (authCredential === null) return true;
    const now = Date.now();
    const key = clientKey(req, trustProxy);
    let attempt = authAttempts.get(key);
    if (attempt && attempt.lockedUntil > now) {
      sendTooManyAttempts(res, attempt.lockedUntil - now);
      return false;
    }
    const supplied = suppliedCredential(req);
    if (accessAllowed(supplied, authCredential)) {
      authAttempts.delete(key);
      return true;
    }
    if (supplied !== null) {
      if (!attempt) {
        if (authAttempts.size >= MAX_AUTH_CLIENTS) {
          authAttempts.delete(authAttempts.keys().next().value);
        }
        attempt = { failures: [], lockedUntil: 0 };
        authAttempts.set(key, attempt);
      }
      attempt.failures = attempt.failures.filter((at) => now - at < authFailureWindowMs);
      attempt.failures.push(now);
      if (attempt.failures.length >= authMaxFailures) {
        attempt.failures = [];
        attempt.lockedUntil = now + authLockoutMs;
      }
    }
    sendUnauthorized(res);
    return false;
  };
  const simulated = adapter.simulated === true;
  const demoMode = Boolean(demo) && simulated;
  if (demoMode) await assertDemoFolderSafe(dataDir);
  let state = await loadState(dataDir, { simulated });
  state.simulated = simulated;
  let historySamples = await loadHistory(dataDir, { simulated });
  let historyDirty = false;
  let lastHistorySampleAt = historySamples.length
    ? Date.parse(historySamples.at(-1).at)
    : 0;
  let lastHistorySaveAt = 0;
  let dirty = false;
  let lastSave = Date.now();
  let closed = false;
  let ticking = false;
  let adapterLastReadAt = null;
  let adapterError = simulated ? null : "waiting for first telemetry";
  let adapterGroups = [];
  const seenRequests = await loadCommandLedger(dataDir, { simulated });

  const persistHistory = async () => {
    if (!historyDirty) return true;
    try {
      await saveHistory(dataDir, historySamples, simulated);
      historyDirty = false;
      lastHistorySaveAt = Date.now();
      return true;
    } catch (error) {
      console.error("rv-hub history save failed:", error);
      return false;
    }
  };

  const recordHistory = async (now, { force = false } = {}) => {
    // A hardware history must not record defaults or stale readings while the
    // adapter is down or still filling in its telemetry groups.
    if (!simulated && (adapterIsStale() || !adapterIsComplete())) return false;
    if (!force && now - lastHistorySampleAt < historySampleMs) return false;
    const point = createHistoryPoint(state, derive(state), now);
    if (!point) return false;
    historySamples = appendHistorySample(historySamples, point, { now });
    lastHistorySampleAt = now;
    historyDirty = true;
    // Rewriting a full week of samples every minute wears flash. Keep the
    // in-memory history exact and flush it at most every five minutes.
    if (force || Date.now() - lastHistorySaveAt >= HISTORY_FLUSH_MS) {
      await persistHistory();
    }
    return true;
  };

  const rememberRequest = async (requestId, status) => {
    if (!requestId) return;
    seenRequests.delete(requestId);
    seenRequests.set(requestId, { status });
    if (seenRequests.size > 256) {
      const applied = [...seenRequests.entries()].find(
        ([, record]) => record.status === "applied",
      );
      const oldest = applied ? applied[0] : seenRequests.keys().next().value;
      if (oldest) seenRequests.delete(oldest);
    }
    try {
      await saveCommandLedger(dataDir, seenRequests, { simulated });
    } catch (error) {
      // The command is not sent until the pending entry is durable. Drop the
      // in-memory entry so a same-ID retry can run instead of returning a
      // false success.
      if (status === "pending") seenRequests.delete(requestId);
      throw error;
    }
  };

  const adapterIsStale = () => {
    if (simulated) return false;
    if (adapterError) return true;
    if (!adapterLastReadAt) return true;
    return Date.now() - Date.parse(adapterLastReadAt) > ADAPTER_STALE_MS;
  };
  const adapterIsComplete = () =>
    simulated || TELEMETRY_GROUP_KEYS.every((group) => adapterGroups.includes(group));
  const telemetryStatus = () => ({
    simulated,
    adapter: adapter.name,
    lastReadAt: adapterLastReadAt,
    error: adapterError,
    stale: adapterIsStale(),
    groups: [...adapterGroups],
    complete: adapterIsComplete(),
  });

  if (!simulated) {
    state.events = state.events.filter(
      (event) => event.message !== "Hub started in simulated mode.",
    );
    logEvent(
      state,
      "info",
      "Hub started in adapter mode; waiting for telemetry.",
      Date.now(),
    );
    dirty = true;
  }

  // Seed the demo charts immediately. In hardware mode the first point waits
  // for a fresh, complete telemetry read in the tick loop.
  if (simulated) await recordHistory(Date.now(), { force: true });

  // Every state mutation (HTTP command, adapter write and tick) runs through
  // this queue. Without it, two requests that both await a slow adapter can
  // reduce from the same snapshot and the later assignment silently loses the
  // earlier command.
  let mutationQueue = Promise.resolve();
  const withMutation = (work) => {
    const result = mutationQueue.then(work, work);
    mutationQueue = result.catch(() => {});
    return result;
  };

  const persist = async () => {
    if (!dirty) return;
    await saveState(dataDir, state);
    dirty = false;
    lastSave = Date.now();
  };

  const auditBlockedCommand = (code, message) => {
    void withMutation(async () => {
      logEvent(state, "warning", message, Date.now(), code);
      dirty = true;
      await persist().catch((error) => console.error("rv-hub save failed:", error));
    }).catch((error) =>
      console.error("rv-hub blocked-command log failed:", error),
    );
  };

  const refuseCommand = (res, status, code, message, error) => {
    // Queue the audit event without waiting. A slow adapter read can hold the
    // mutation queue longer than the browser's request timeout.
    auditBlockedCommand(code, message);
    return sendError(res, status, error);
  };

  const recordCommandFailure = async (actionName, detail, reason) => {
    logEvent(
      state,
      "critical",
      `Command failed (${actionName}): outcome may be unknown; ${reason}: ${detail}.`,
      Date.now(),
      BLOCKED_CODES.adapter,
    );
    dirty = true;
    await persist().catch((saveError) =>
      console.error("rv-hub save failed:", saveError),
    );
  };

  const server = createServer((req, res) => {
    void (async () => {
      try {
        const method = req.method || "GET";
        if (!hostAllowed(req, allowedPublicOrigin)) {
          return sendError(res, 403, "host not allowed");
        }
        const url = new URL(req.url || "/", "http://rv-hub.local");
        const pathname = decodeURIComponent(url.pathname);

        if (pathname === "/api/health") {
          if (method !== "GET" && method !== "HEAD") return sendError(res, 405, "method not allowed");
          if (!authGate(req, res)) return;
          return sendJson(res, 200, {
            ok: true,
            schema: STATE_VERSION,
            telemetry: telemetryStatus(),
            mode: state.mode,
            updatedAt: state.updatedAt,
            ...(demoMode ? { demo: true, demo_label: "DEMO" } : {}),
          });
        }

        if (pathname === "/api/demo/tour") {
          if (method !== "GET" && method !== "HEAD") return sendError(res, 405, "method not allowed");
          if (!authGate(req, res)) return;
          return sendJson(res, 200, {
            demo: demoMode,
            simulated,
            label: demoMode ? "DEMO" : "",
            isolated: demoMode,
            steps: demoMode ? DEMO_TOUR : [],
          });
        }

        if (pathname === "/api/state") {
          if (method !== "GET" && method !== "HEAD") return sendError(res, 405, "method not allowed");
          if (!authGate(req, res)) return;
          return sendJson(res, 200, state);
        }

        if (pathname === "/api/history") {
          if (method !== "GET" && method !== "HEAD") return sendError(res, 405, "method not allowed");
          if (!authGate(req, res)) return;
          const range = url.searchParams.get("range") || "24h";
          const payload = historyResponse(historySamples, range, Date.now(), {
            sampleMs: historySampleMs,
            simulated,
          });
          if (!payload) {
            return sendError(res, 400, "range must be 24h or 7d");
          }
          return sendJson(res, 200, payload);
        }

        if (pathname === "/api/simulator/scenarios") {
          if (method !== "GET" && method !== "HEAD") return sendError(res, 405, "method not allowed");
          if (!authGate(req, res)) return;
          return sendJson(res, 200, {
            simulated,
            label: SIMULATED_LABEL,
            adapter: adapter.name,
            scenarios: simulated ? listScenarios() : [],
          });
        }

        if (pathname === "/api/simulator/scenario") {
          if (method !== "POST") return sendError(res, 405, "method not allowed");
          if (!authGate(req, res)) return;
          if (!originAllowed(req, allowedPublicOrigin)) {
            return sendError(res, 403, "cross-origin request rejected");
          }
          const type = String(req.headers["content-type"] || "").toLowerCase();
          if (!type.startsWith("application/json")) {
            return sendError(res, 415, "content-type must be application/json");
          }
          const body = await readBody(req);
          let request;
          try {
            request = JSON.parse(body.toString("utf8"));
          } catch {
            return sendError(res, 400, "invalid JSON");
          }
          if (!simulated) {
            return sendError(
              res,
              409,
              "sensor simulator is disabled while a hardware adapter is active",
            );
          }
          const id = typeof request?.id === "string" ? request.id : "";
          if (!scenarioById(id)) {
            return sendError(res, 400, "unknown simulator scenario");
          }
          const result = await withMutation(async () => {
            state = applyScenario(state, id, Date.now());
            state.simulated = true;
            dirty = true;
            await recordHistory(Date.now(), { force: true });
            await persist().catch((error) =>
              console.error("rv-hub save failed:", error),
            );
            return state;
          });
          return sendJson(res, 200, { simulated: true, state: result });
        }

        if (pathname === "/api/action") {
          if (method !== "POST") return sendError(res, 405, "method not allowed");
          if (!authGate(req, res)) return;
          if (!originAllowed(req, allowedPublicOrigin)) {
            return sendError(res, 403, "cross-origin request rejected");
          }
          const type = String(req.headers["content-type"] || "").toLowerCase();
          if (!type.startsWith("application/json")) {
            return sendError(res, 415, "content-type must be application/json");
          }
          const body = await readBody(req);
          let action;
          try {
            action = JSON.parse(body.toString("utf8"));
          } catch {
            return sendError(res, 400, "invalid JSON");
          }
          const actionName =
            typeof action?.type === "string" ? action.type.slice(0, 40) : "unknown";
          if (!simulated && adapterIsStale()) {
            return refuseCommand(
              res,
              503,
              BLOCKED_CODES.telemetryStale,
              `Command blocked (${actionName}): controller data is stale.`,
              "adapter telemetry is stale; commands are locked until a fresh reading arrives",
            );
          }
          if (!simulated && !adapterIsComplete()) {
            return refuseCommand(
              res,
              503,
              BLOCKED_CODES.telemetryIncomplete,
              `Command blocked (${actionName}): controller data is incomplete.`,
              "adapter telemetry is incomplete; commands are locked until every group reports",
            );
          }
          if (
            !simulated &&
            (action?.type === "setSensor" || action?.type === "setSafetySensor")
          ) {
            return sendError(
              res,
              400,
              "demo sensor actions are disabled while a hardware adapter is active",
            );
          }
          const confirmation = confirmationFor(action);
          if (confirmation && action.confirmation !== confirmation) {
            return refuseCommand(
              res,
              400,
              BLOCKED_CODES.confirmation,
              `Command blocked (${actionName}): explicit confirmation required.`,
              "explicit confirmation required",
            );
          }
          const requestId =
            typeof action?.requestId === "string" && REQUEST_ID_RE.test(action.requestId)
              ? action.requestId
              : null;
          const result = await withMutation(async () => {
            if (requestId && seenRequests.has(requestId)) {
              if (seenRequests.get(requestId).status === "unknown") {
                return {
                  status: 502,
                  error:
                    "adapter command outcome is unknown; do not retry this request ID",
                };
              }
              return { state };
            }
            let next;
            try {
              next = reduce(state, action);
            } catch (error) {
              return {
                error: error instanceof Error ? error.message : "invalid action",
              };
            }
            try {
              await rememberRequest(requestId, "pending");
            } catch (error) {
              console.error("rv-hub command ledger save failed:", error);
              return {
                status: 500,
                error:
                  "command ledger could not be recorded; command was not sent",
              };
            }
            if (!simulated) {
              try {
                await withAdapterTimeout(
                  () => adapter.write(action, next),
                  adapterTimeoutMs,
                  "adapter write",
                );
              } catch (error) {
                await rememberRequest(requestId, "unknown").catch((ledgerError) => {
                  console.error("rv-hub command ledger save failed:", ledgerError);
                });
                const detail =
                  error instanceof Error ? error.message : "unknown error";
                await recordCommandFailure(
                  actionName,
                  detail,
                  "adapter write failed",
                );
                return {
                  status: 502,
                  error: `adapter command failed: ${detail}; outcome may be unknown`,
                };
              }
            }
            state = next;
            state.simulated = simulated;
            try {
              await rememberRequest(requestId, "applied");
            } catch (error) {
              console.error("rv-hub command ledger save failed:", error);
              await recordCommandFailure(
                actionName,
                error instanceof Error ? error.message : "unknown error",
                "command ledger failed",
              );
              return {
                status: 500,
                error:
                  "adapter command was sent but its ledger could not be recorded; outcome is unknown",
              };
            }
            dirty = true;
            await persist();
            return { state };
          });
          if (result.error) return sendError(res, result.status || 400, result.error);
          return sendJson(res, 200, result.state);
        }

        if (pathname.startsWith("/api/") || pathname.startsWith("/data")) {
          return sendError(res, 404, "not found");
        }
        if (method !== "GET" && method !== "HEAD") {
          return sendError(res, 405, "method not allowed");
        }
        return serveStatic(req, res, pathname);
      } catch (error) {
        if (error instanceof HttpError) return sendError(res, error.status, error.message);
        console.error("rv-hub request failed:", error);
        sendError(res, 500, "hub error");
      }
    })();
  });

  const runTick = async () => {
    if (ticking || closed) return;
    ticking = true;
    try {
      await withMutation(async () => {
        const now = Date.now();
        if (simulated) {
          state = tick(state, now);
          state.simulated = true;
        } else {
          try {
            const snapshot = await withAdapterTimeout(
              () => adapter.read(),
              adapterTimeoutMs,
              "adapter read",
            );
            const telemetry = parseTelemetry(snapshot);
            if (Object.keys(telemetry.readings).length === 0) {
              throw new Error("adapter returned no telemetry");
            }
            state = applyTelemetryPatch(state, telemetry, now);
            state.simulated = false;
            adapterLastReadAt = new Date(now).toISOString();
            adapterError = null;
            adapterGroups = telemetry.groups;
          } catch (error) {
            // Never replace a live controller snapshot with simulated telemetry.
            const message = error instanceof Error ? error.message : String(error);
            adapterError = message;
            console.error(`rv-hub adapter read failed (${adapter.name}):`, message);
            // A failed or missing adapter feed must still age safety sensors out.
            state = normalizeState(state, now);
          }
        }
        dirty = true;
        await recordHistory(now);
        if (Date.now() - lastSave >= saveMs) {
          await persist().catch((error) => console.error("rv-hub save failed:", error));
        }
      });
    } catch (error) {
      console.error("rv-hub tick failed:", error);
    } finally {
      ticking = false;
    }
  };

  const timer = tickMs > 0
    ? setInterval(() => void runTick(), tickMs)
    : null;
  timer?.unref?.();

  // Cache the whole shutdown promise, not just the closed flag.  Repeat
  // callers then see the same success or failure result, and a failed flush
  // is not restarted by the next call.
  let closePromise = null;
  const close = () => {
    if (closePromise) return closePromise;
    closed = true;
    closePromise = (async () => {
      let closeSucceeded = true;
      if (timer) clearInterval(timer);
      await mutationQueue.catch(() => {});
      try {
        await persist();
      } catch (error) {
        closeSucceeded = false;
        console.error("rv-hub state save failed on close:", error);
      }
      if (!(await persistHistory())) closeSucceeded = false;
      await new Promise((resolveClose) => {
        if (!server.listening) return resolveClose();
        server.close(() => resolveClose());
      });
      if (typeof adapter.close === "function") {
        try {
          await withAdapterTimeout(
            () => adapter.close(),
            adapterTimeoutMs,
            "adapter close",
          );
        } catch (error) {
          closeSucceeded = false;
          console.error(
            `rv-hub adapter close failed (${adapter.name}):`,
            error instanceof Error ? error.message : error,
          );
        }
      }
      return closeSucceeded;
    })();
    return closePromise;
  };

  return {
    server,
    dataDir,
    authRequired: authCredential !== null,
    getState: () => JSON.parse(JSON.stringify(state)),
    close,
  };
}

async function main() {
  const host = process.env.RV_HUB_HOST || DEFAULT_HOST;
  const port = Number(process.env.RV_HUB_PORT || DEFAULT_PORT);
  const adapterTimeoutMs = Number(
    process.env.RV_HUB_ADAPTER_TIMEOUT_MS || DEFAULT_ADAPTER_TIMEOUT_MS,
  );
  const demoRequested = process.env.RV_HUB_DEMO === "1";
  const dataDir = process.env.RV_HUB_DATA
    ? resolve(process.env.RV_HUB_DATA)
    : resolve(HERE, demoRequested ? "demo-data" : "data");
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    console.error("rv-hub: RV_HUB_PORT must be an integer between 1 and 65535");
    process.exitCode = 2;
    return;
  }
  if (!Number.isFinite(adapterTimeoutMs) || adapterTimeoutMs <= 0) {
    console.error("rv-hub: RV_HUB_ADAPTER_TIMEOUT_MS must be a positive number");
    process.exitCode = 2;
    return;
  }
  if (!isAllowedBindHost(host)) {
    console.error(
      "rv-hub: refusing a non-loopback bind. This demo has no TLS. " +
        "Set RV_HUB_TOKEN or RV_HUB_PIN and put it behind a TLS reverse proxy before exposing it to a LAN.",
    );
    process.exitCode = 2;
    return;
  }
  const demoMode = process.env.RV_HUB_DEMO === "1";
  const adapterUrl = process.env.RV_HUB_ADAPTER_URL;
  const adapterModule = process.env.RV_HUB_ADAPTER_MODULE;
  let adapter;
  try {
    if (demoMode) {
      // DEMO mode always uses the built-in simulator and never a real adapter.
      adapter = createDemoAdapter();
    } else {
      adapter = adapterUrl
        ? createHttpAdapter({
            url: adapterUrl,
            token: process.env.RV_HUB_ADAPTER_TOKEN || "",
          })
        : adapterModule
          ? await loadAdapterFromModule(adapterModule, { baseDir: HERE })
          : createDemoAdapter();
    }
  } catch (error) {
    console.error(`rv-hub: ${error instanceof Error ? error.message : String(error)}`);
    process.exitCode = 2;
    return;
  }
  let hub;
  try {
    hub = await createHub({
      dataDir,
      adapter,
      adapterTimeoutMs,
      demo: demoMode,
    });
  } catch (error) {
    console.error(`rv-hub: ${error instanceof Error ? error.message : String(error)}`);
    process.exitCode = 2;
    return;
  }
  hub.server.listen(port, host, () => {
    if (demoMode) {
      console.log("DEMO MODE: fake RV and fake sensors. Every value is SIMULATED and the data folder is isolated.");
    }
    console.log(`RV Hub listening at http://${host}:${port}`);
    console.log(
      hub.authRequired
        ? "Access: token or PIN required for API requests"
        : "Access: no token or PIN configured (loopback demo)",
    );
    console.log(
      `State: ${stateFile(dataDir)} (${adapter.simulated === true ? "simulated" : `adapter: ${adapter.name}`})`,
    );
  });
  const shutdown = async () => {
    const closeSucceeded = await hub.close();
    process.exit(closeSucceeded ? 0 : 1);
  };
  process.once("SIGINT", () => void shutdown());
  process.once("SIGTERM", () => void shutdown());
}

const invoked = process.argv[1]
  ? pathToFileURL(resolve(process.argv[1])).href === import.meta.url
  : false;
if (invoked) {
  await main();
}