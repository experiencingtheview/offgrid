import {
  SETTING_FIELDS,
  createInitialState,
  normalizeState,
  reduce,
  tick,
} from "./state.js";
import { $ } from "./dom.js";
import { renderView } from "./render.js";
import {
  demoTelemetry,
  normalizeTelemetry,
  unavailableTelemetry,
} from "./telemetry.js";

const STORAGE_KEY = "rv-hub-state-v1";
const CREDENTIAL_KEY = "rv-hub-token";
const SERVER_TIMEOUT_MS = 2500;
let state = createInitialState();
let localLoaded = false;
let transport = "local";
let connectionNote = "";
let pollTimer = null;
let saveTimer = null;
let localDirty = false;
let reconnectAt = 0;
let authRequired = false;
let memoryCredential = "";
let authMessage = "";
let telemetry = demoTelemetry();

function render() {
  renderView({ state, transport, connectionNote, telemetry });
}

function loadLocalState() {
  if (localLoaded) return;
  localLoaded = true;
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) state = normalizeState(JSON.parse(raw));
  } catch {
    // Keep the fresh demo state when localStorage is unreadable.
  }
}

function saveLocal() {
  if (saveTimer) clearTimeout(saveTimer);
  saveTimer = setTimeout(() => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    } catch {
      // A storage-disabled browser still has the live in-memory dashboard.
    }
  }, 180);
}

function readAccessCredential() {
  if (memoryCredential) return memoryCredential;
  try {
    return sessionStorage.getItem(CREDENTIAL_KEY) || "";
  } catch {
    return "";
  }
}

function saveAccessCredential(credential) {
  memoryCredential = credential;
  try {
    sessionStorage.setItem(CREDENTIAL_KEY, credential);
  } catch {
    // The in-memory credential remains usable for this page until reload.
  }
}

function setDialogOpen(id, open) {
  const dialog = $(id);
  if (!dialog) return;
  if (open) {
    if (!dialog.open) {
      if (typeof dialog.showModal === "function") dialog.showModal();
      else dialog.setAttribute("open", "");
    }
  } else if (typeof dialog.close === "function") {
    dialog.close();
  } else {
    dialog.removeAttribute("open");
  }
}

function resetTelemetry() {
  telemetry = demoTelemetry();
}

function markTelemetryUnavailable() {
  telemetry = unavailableTelemetry();
}

function resetViewState() {
  localDirty = false;
  localLoaded = true;
  state = createInitialState();
  if (saveTimer) {
    clearTimeout(saveTimer);
    saveTimer = null;
  }
  try {
    localStorage.removeItem(STORAGE_KEY);
  } catch {
    // Storage-disabled browsers have no cached dashboard to clear.
  }
}

function commitState(next, { note = "", dirty = false, normalize = true } = {}) {
  state = normalize ? normalizeState(next) : next;
  connectionNote = note;
  localDirty = dirty;
  saveLocal();
  render();
}

function showAuth(message = "") {
  authRequired = true;
  authMessage = message;
  const dialog = $("auth-dialog");
  const error = $("auth-error");
  if (error) error.textContent = message;
  if (!dialog) return;
  setDialogOpen("auth-dialog", true);
  $("auth-token")?.focus();
}

function hideAuth() {
  authRequired = false;
  setDialogOpen("auth-dialog", false);
}

function lockHub(note, message = "") {
  transport = "locked";
  connectionNote = note;
  authMessage = message;
  resetTelemetry();
  // Do not leave a shared browser showing the last authenticated dashboard
  // behind the lock dialog or after Cancel closes it.
  resetViewState();
  showAuth(message);
  render();
}

function blockOrigin() {
  transport = "local";
  connectionNote = "Hub rejected this browser origin — check proxy Host/Origin";
  resetTelemetry();
  resetViewState();
  render();
}

async function request(path, options = {}) {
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
  telemetry = normalizeTelemetry(value) || unavailableTelemetry();
}

async function refreshHealth() {
  try {
    const health = await request("/api/health");
    adoptTelemetry(health.telemetry);
  } catch {
    if (transport === "server") markTelemetryUnavailable();
    else resetTelemetry();
  }
}

function adoptServerState(next, note = "") {
  state = normalizeState(next);
  transport = "server";
  connectionNote = note;
  localDirty = false;
  localLoaded = true;
  authRequired = false;
  authMessage = "";
  saveLocal();
}

async function connectServer() {
  try {
    const note = localDirty
      ? "Reconnected — local-only changes were replaced by the hub state"
      : "";
    adoptServerState(await request("/api/state"), note);
    await refreshHealth();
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
    transport = "local";
    connectionNote = "Hub server unavailable — local demo";
    return false;
  }
}

function goLocal(note = "Hub server unavailable — local demo") {
  loadLocalState();
  transport = "local";
  connectionNote = note;
  resetTelemetry();
  state = normalizeState(state);
  saveLocal();
  render();
}

function newRequestId() {
  if (globalThis.crypto && typeof globalThis.crypto.randomUUID === "function") {
    return globalThis.crypto.randomUUID();
  }
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

async function dispatch(action) {
  if (transport === "locked" || authRequired) {
    showAuth(authMessage || "Unlock the hub before changing controls.");
    return false;
  }
  if (!telemetry.simulated && telemetry.stale) {
    connectionNote = "Hardware adapter telemetry is stale — commands are locked";
    render();
    return false;
  }
  if (!telemetry.simulated && !telemetry.complete) {
    connectionNote = "Hardware adapter telemetry is incomplete — commands are locked";
    render();
    return false;
  }
  const payload = { ...action, requestId: action.requestId || newRequestId() };
  if (transport === "server") {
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
          continue;
        }
        break;
      }
    }
    if (response) {
      commitState(response);
      return true;
    }
    if (lastError && (lastError.status === 401 || lastError.status === 429)) {
      handleAuthFailure(lastError);
      return false;
    }
    const message = lastError instanceof Error ? lastError.message : "request failed";
    connectionNote = `Action failed: ${message}`;
    render();
    return false;
  }

  try {
    commitState(reduce(state, payload), { dirty: true, normalize: false });
    return true;
  } catch (error) {
    connectionNote = error instanceof Error ? error.message : "Action failed";
    render();
    return false;
  }
}

function openSettings() {
  const dialog = $("settings-dialog");
  const form = $("settings-form");
  if (!dialog || !form) return;
  for (const { key, group, type } of SETTING_FIELDS) {
    if (type === "boolean") form.elements[key].checked = state[group][key];
    else form.elements[key].value = String(state[group][key]);
  }
  setDialogOpen("settings-dialog", true);
}

function closeSettings() {
  setDialogOpen("settings-dialog", false);
}

function toggleDevice(device) {
  void dispatch({ type: "toggleDevice", device });
}

function handleAction(target) {
  const action = target.dataset.action;
  switch (action) {
    case "open-settings":
      openSettings();
      break;
    case "close-settings":
      closeSettings();
      break;
    case "close-auth":
      hideAuth();
      break;
    case "toggle-shore":
      void dispatch({ type: "toggleShore" });
      break;
    case "toggle-generator":
      if (!window.confirm("Start or stop the generator? This is a simulated control.")) return;
      void dispatch({ type: "toggleGenerator", confirmation: "GENERATOR" });
      break;
    case "toggle-inverter":
      void dispatch({ type: "toggleInverter" });
      break;
    case "toggle-pump":
      void dispatch({ type: "togglePump" });
      break;
    case "toggle-water-heater":
      void dispatch({ type: "toggleWaterHeater" });
      break;
    case "set-water-valve": {
      const valve = target.dataset.valve;
      const open = !state.water.valves[valve];
      void dispatch({
        type: "setWaterValve",
        valve,
        open,
        confirmation: "SET VALVE",
      });
      break;
    }
    case "set-water-shutoff": {
      const on = target.dataset.on === "true";
      if (
        on &&
        !window.confirm("Close the water pump and every tank valve?")
      ) {
        return;
      }
      void dispatch({
        type: "setWaterShutoff",
        on,
        ...(on ? { confirmation: "SHUT WATER" } : {}),
      });
      break;
    }
    case "toggle-device":
      toggleDevice(target.dataset.device);
      break;
    case "set-jacks":
      void dispatch({
        type: "setJacks",
        position: target.dataset.position,
        confirmation: "MOVE JACKS",
      });
      break;
    case "set-slide-out":
      void dispatch({
        type: "setSlideOut",
        position: target.dataset.position,
        confirmation: "MOVE SLIDE",
      });
      break;
    case "set-parking-brake": {
      const on = target.dataset.brake === "true";
      const prompt = on ? "Set the parking brake?" : "Release the parking brake?";
      if (!window.confirm(prompt)) return;
      void dispatch({
        type: "setParkingBrake",
        on,
        confirmation: "PARKING BRAKE",
      });
      break;
    }
    case "set-engine": {
      const on = target.dataset.engine === "true";
      if (on && !window.confirm("Start the vehicle engine? This is a simulated control.")) return;
      void dispatch({
        type: "setEngine",
        on,
        ...(on ? { confirmation: "START ENGINE" } : {}),
      });
      break;
    }
    case "adjust-target":
      void dispatch({ type: "adjustTarget", delta: Number(target.dataset.delta) });
      break;
    case "toggle-lock": {
      if (state.security.armed !== "disarmed" && state.security.locked) {
        if (!window.confirm("Unlock the entry while the security system is armed?")) return;
      }
      void dispatch({ type: "toggleLock", confirmation: "LOCK TOGGLE" });
      break;
    }
    case "silence-siren":
      void dispatch({ type: "silenceSiren" });
      break;
    case "set-security-zone": {
      const zone = target.dataset.zone;
      const enabled = !state.security.zones[zone];
      if (
        !enabled &&
        state.security.armed !== "disarmed" &&
        !window.confirm(`Disable ${zone} monitoring while the system is armed?`)
      ) {
        return;
      }
      void dispatch({
        type: "setSecurityZone",
        zone,
        enabled,
        confirmation: "SECURITY ZONE",
      });
      break;
    }
    case "toggle-door-demo":
      void dispatch({
        type: "setSensor",
        door: state.security.door === "open" ? "closed" : "open",
        confirmation: "TEST SENSOR",
      });
      break;
    case "toggle-motion-demo":
      void dispatch({
        type: "setSensor",
        motion: !state.security.motion,
        confirmation: "TEST SENSOR",
      });
      break;
    case "toggle-storage-demo":
      void dispatch({
        type: "setSensor",
        storageOpen: !state.security.storageOpen,
        confirmation: "TEST SENSOR",
      });
      break;
    case "check-in":
      void dispatch({ type: "checkIn" });
      break;
    case "queue-message": {
      const text = $("message-text");
      const to = $("message-to");
      const channel = $("message-channel");
      const body = text.value.trim();
      if (!body) {
        text.focus();
        return;
      }
      void dispatch({
        type: "queueMessage",
        to: to.value,
        channel: channel.value,
        text: body,
      }).then((ok) => {
        if (ok) {
          text.value = "";
          to.value = "";
        }
      });
      break;
    }
    case "delete-message":
      void dispatch({ type: "deleteMessage", id: Number(target.dataset.id) });
      break;
    case "dump-tank": {
      const tank = target.dataset.tank;
      if (!window.confirm(`Dump the ${tank} tank? This is a simulated control.`)) return;
      void dispatch({ type: "dumpTank", tank, confirmation: "DUMP TANK" });
      break;
    }
    case "clear-events":
      void dispatch({ type: "clearEvents" });
      break;
    case "reset-hub":
      if (!window.confirm("Reset all hub state to the demo defaults?")) return;
      void dispatch({ type: "reset", confirmation: "RESET" }).then((ok) => {
        if (ok) closeSettings();
      });
      break;
    default:
      break;
  }
}

document.addEventListener("click", (event) => {
  const modeButton = event.target.closest("[data-mode]");
  if (modeButton) {
    const mode = modeButton.dataset.mode;
    if (
      mode === "generator" &&
      !window.confirm("Switch to generator mode? The generator will start if fuel allows.")
    ) {
      return;
    }
    void dispatch({
      type: "setMode",
      mode,
      ...(mode === "generator" ? { confirmation: "GENERATOR MODE" } : {}),
    });
    return;
  }
  const zoneButton = event.target.closest("[data-climate-zone]");
  if (zoneButton) {
    void dispatch({ type: "setClimateZone", zone: zoneButton.dataset.climateZone });
    return;
  }
  const climateButton = event.target.closest("[data-climate]");
  if (climateButton) {
    void dispatch({ type: "setClimateMode", mode: climateButton.dataset.climate });
    return;
  }
  const securityButton = event.target.closest("[data-security]");
  if (securityButton) {
    const mode = securityButton.dataset.security;
    if (
      mode === "disarmed" &&
      state.security.armed !== "disarmed" &&
      !window.confirm("Disarm the security system?")
    ) {
      return;
    }
    void dispatch({
      type: "setSecurityMode",
      mode,
      ...(mode === "disarmed" ? { confirmation: "DISARM" } : {}),
    });
    return;
  }
  const actionButton = event.target.closest("[data-action]");
  if (actionButton) handleAction(actionButton);
});

$("primary-link").addEventListener("change", (event) => {
  void dispatch({ type: "setPrimaryLink", link: event.target.value });
});

document.addEventListener("change", (event) => {
  const priority = event.target.closest("[data-climate-priority]");
  if (!priority) return;
  void dispatch({
    type: "setClimatePriority",
    zone: priority.dataset.climatePriority,
    priority: Number(priority.value),
  });
});

$("auth-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const input = $("auth-token");
  const error = $("auth-error");
  const credential = input ? input.value.trim() : "";
  if (!credential) {
    if (error) error.textContent = "Enter the access token or PIN.";
    return;
  }
  saveAccessCredential(credential);
  if (error) error.textContent = "Checking…";
  void connectServer().then((ok) => {
    if (ok) {
      authMessage = "";
      if (input) input.value = "";
      render();
    } else if (error) {
      error.textContent =
        authMessage || "Hub server unavailable — credential not checked.";
    }
  });
});

$("settings-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const formData = new FormData(form);
  const settings = {};
  for (const { key, type } of SETTING_FIELDS) {
    settings[key] =
      type === "boolean" ? form.elements[key].checked : Number(formData.get(key));
  }
  void dispatch({
    type: "updateSettings",
    settings,
  }).then((ok) => {
    if (ok) closeSettings();
  });
});

async function loop() {
  if (transport === "locked") return;
  if (transport === "server") {
    try {
      await refreshHealth();
      adoptServerState(await request("/api/state"));
      render();
    } catch (error) {
      if (error && (error.status === 401 || error.status === 429)) {
        handleAuthFailure(error);
        return;
      }
      if (error && error.status === 403) {
        blockOrigin();
        return;
      }
      goLocal();
    }
  } else {
    state = tick(state, Date.now());
    if (Date.now() >= reconnectAt) {
      reconnectAt = Date.now() + 5000;
      if (await connectServer()) {
        render();
        return;
      }
    }
    saveLocal();
    render();
  }
}

async function boot() {
  render();
  await connectServer();
  render();
  pollTimer = window.setInterval(() => void loop(), 1500);
}

render();
void boot();

window.addEventListener("beforeunload", () => {
  if (pollTimer) window.clearInterval(pollTimer);
});