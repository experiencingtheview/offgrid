// Hub client: HTTP requests, auth failure handling and telemetry state.
import { normalizeState } from "../state.js";
import { normalizeTelemetry, unavailableTelemetry } from "../telemetry.js";
import {
  blockOrigin,
  hideAuth,
  hub,
  loadLocalState,
  lockHub,
  markTelemetryUnavailable,
  readAccessCredential,
  render,
  resetTelemetry,
  saveLocal,
} from "./runtime.js";

const SERVER_TIMEOUT_MS = 2500;

export async function request(path, options = {}) {
  const credential = readAccessCredential();
  const response = await fetch(path, {
    cache: "no-store",
    ...options,
    signal: AbortSignal.timeout(SERVER_TIMEOUT_MS),
    headers: {
      accept: "application/json",
      ...(options.body ? { "content-type": "application/json" } : {}),
      ...(credential ? { "x-rv-hub-token": credential } : {}),
      ...(options.headers || {}),
    },
  });
  if (!response.ok) {
    let detail = `${response.status}`;
    try {
      const body = await response.json();
      if (body && typeof body.error === "string") detail = body.error;
    } catch {
      // Keep the status code as the useful error.
    }
    const error = new Error(detail);
    error.status = response.status;
    const retryAfter = Number(response.headers.get("retry-after"));
    if (Number.isFinite(retryAfter) && retryAfter > 0) error.retryAfter = retryAfter;
    throw error;
  }
  return response.json();
}

function handleAuthFailure(error) {
  const tooMany = error && error.status === 429;
  const retryAfter = Number(error?.retryAfter);
  const message = tooMany
    ? `Too many failed attempts. Wait ${
        Number.isFinite(retryAfter) && retryAfter > 0 ? `${retryAfter}s` : "a moment"
      } and try again.`
    : readAccessCredential()
      ? "That token or PIN was not accepted."
      : "";
  lockHub(
    tooMany ? "Hub locked — too many attempts" : "Hub locked — access token or PIN required",
    message,
  );
}

function adoptTelemetry(value) {
  hub.telemetry = normalizeTelemetry(value) || unavailableTelemetry();
}

export async function refreshHealth() {
  try {
    const health = await request("/api/health");
    adoptTelemetry(health.telemetry);
  } catch {
    if (hub.transport === "server") markTelemetryUnavailable();
    else resetTelemetry();
  }
}

export function adoptServerState(next, note = "") {
  hub.state = normalizeState(next);
  hub.transport = "server";
  hub.connectionNote = note;
  hub.localDirty = false;
  hub.localLoaded = true;
  hub.authMessage = "";
  saveLocal();
}

export async function connectServer() {
  const epoch = hub.lockEpoch;
  try {
    const note = hub.localDirty
      ? "Reconnected — local-only changes were replaced by the hub state"
      : "";
    const next = await request("/api/state");
    if (hub.lockEpoch !== epoch) return false;
    adoptServerState(next, note);
    await refreshHealth();
    if (hub.lockEpoch !== epoch) return false;
    hideAuth();
    return true;
  } catch (error) {
    if (error && (error.status === 401 || error.status === 429)) {
      handleAuthFailure(error);
      return false;
    }
    if (error && error.status === 403) {
      blockOrigin();
      return false;
    }
    loadLocalState();
    hub.transport = "local";
    hub.connectionNote = "Hub server unavailable — local demo";
    return false;
  }
}

export function goLocal(note = "Hub server unavailable — local demo") {
  loadLocalState();
  hub.transport = "local";
  hub.connectionNote = note;
  resetTelemetry();
  hub.state = normalizeState(hub.state);
  saveLocal();
  render();
}

export { handleAuthFailure };
