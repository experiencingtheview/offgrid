// Action dispatch: local reducer or server request, with telemetry locks.
import { reduce } from "../state.js";
import { handleAuthFailure, request } from "./client.js";
import { commitState, hub, render, showAuth } from "./runtime.js";

function newRequestId() {
  if (globalThis.crypto && typeof globalThis.crypto.randomUUID === "function") {
    return globalThis.crypto.randomUUID();
  }
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

export async function dispatch(action) {
  if (hub.transport === "locked") {
    showAuth(hub.authMessage || "Unlock the hub before changing controls.");
    return false;
  }
  if (!hub.telemetry.simulated && hub.telemetry.stale) {
    hub.connectionNote = "Hardware adapter telemetry is stale — commands are locked";
    render();
    return false;
  }
  if (!hub.telemetry.simulated && !hub.telemetry.complete) {
    hub.connectionNote = "Hardware adapter telemetry is incomplete — commands are locked";
    render();
    return false;
  }
  const payload = { ...action, requestId: action.requestId || newRequestId() };
  if (hub.transport === "server") {
    const epoch = hub.lockEpoch;
    let response = null;
    let lastError = null;
    for (let attempt = 0; attempt < 2; attempt += 1) {
      try {
        response = await request("/api/action", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        break;
      } catch (error) {
        lastError = error;
        const retryable = !error || typeof error.status !== "number" || error.status >= 500;
        if (attempt === 0 && retryable) {
          await new Promise((resolve) => setTimeout(resolve, 150));
          if (hub.lockEpoch !== epoch) return false;
          continue;
        }
        break;
      }
    }
    if (hub.lockEpoch !== epoch) return false;
    if (response) {
      commitState(response);
      return true;
    }
    if (lastError && (lastError.status === 401 || lastError.status === 429)) {
      handleAuthFailure(lastError);
      return false;
    }
    const message = lastError instanceof Error ? lastError.message : "request failed";
    hub.connectionNote = `Action failed: ${message}`;
    render();
    return false;
  }

  try {
    commitState(reduce(hub.state, payload), { dirty: true, normalize: false });
    return true;
  } catch (error) {
    hub.connectionNote = error instanceof Error ? error.message : "Action failed";
    render();
    return false;
  }
}
