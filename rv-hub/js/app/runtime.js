// App runtime: shared state, persistence, dialogs and render entry point.
import { createInitialState, normalizeState } from "../state.js";
import { $ } from "../dom.js";
import { createIdleLock, IDLE_LOCK_MS } from "./idle.js";
import { renderView } from "../render.js";
import { demoTelemetry, unavailableTelemetry } from "../telemetry.js";

const STORAGE_KEY = "rv-hub-state-v1";
const CREDENTIAL_KEY = "rv-hub-token";
const POLL_INTERVAL_MS = 1500;
let pollRunner = null;
let idleLock = null;

const emptyHistory = () => ({
  range: "24h",
  data: null,
  loading: false,
  error: "",
  fetchedAt: 0,
  lastAttemptAt: 0,
});

export const hub = {
  state: createInitialState(),
  localLoaded: false,
  transport: "local",
  connectionNote: "",
  pollTimer: null,
  saveTimer: null,
  localDirty: false,
  reconnectAt: 0,
  memoryCredential: "",
  authMessage: "",
  lockEpoch: 0,
  telemetry: demoTelemetry(),
  history: emptyHistory(),
};

export function render() {
  renderView({
    state: hub.state,
    transport: hub.transport,
    connectionNote: hub.connectionNote,
    telemetry: hub.telemetry,
    history: hub.history,
  });
}

export function loadLocalState() {
  if (hub.localLoaded) return;
  hub.localLoaded = true;
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) hub.state = normalizeState(JSON.parse(raw));
  } catch {
    // Keep the fresh demo state when localStorage is unreadable.
  }
}

export function saveLocal() {
  if (hub.saveTimer) clearTimeout(hub.saveTimer);
  hub.saveTimer = setTimeout(() => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(hub.state));
    } catch {
      // A storage-disabled browser still has the live in-memory dashboard.
    }
  }, 180);
}

export function readAccessCredential() {
  if (hub.memoryCredential) return hub.memoryCredential;
  try {
    return sessionStorage.getItem(CREDENTIAL_KEY) || "";
  } catch {
    return "";
  }
}

export function saveAccessCredential(credential) {
  hub.memoryCredential = credential;
  try {
    sessionStorage.setItem(CREDENTIAL_KEY, credential);
  } catch {
    // The in-memory credential remains usable for this page until reload.
  }
}

export function clearAccessCredential() {
  hub.memoryCredential = "";
  try {
    sessionStorage.removeItem(CREDENTIAL_KEY);
  } catch {
    // Storage-disabled browsers keep only the in-memory credential.
  }
}

export function setPollRunner(run) {
  pollRunner = run;
}

export function stopPolling() {
  if (hub.pollTimer !== null) clearInterval(hub.pollTimer);
  hub.pollTimer = null;
}

export function startPolling() {
  stopPolling();
  if (pollRunner && hub.transport !== "locked") {
    hub.pollTimer = window.setInterval(pollRunner, POLL_INTERVAL_MS);
  }
}

export function startIdleLock() {
  if (!idleLock) {
    // Tests may shorten the idle window; it cannot be made longer.
    const override = Number(globalThis.__RV_HUB_IDLE_LOCK_MS__);
    const timeoutMs =
      Number.isFinite(override) && override > 0
        ? Math.min(override, IDLE_LOCK_MS)
        : IDLE_LOCK_MS;
    idleLock = createIdleLock({
      timeoutMs,
      onIdle: () =>
        lockHub("Hub locked — idle timeout", "Unlock the hub to continue."),
      isActive: () => hub.transport === "server" && Boolean(readAccessCredential()),
    });
  }
  idleLock.start();
}

export function stopIdleLock() {
  idleLock?.stop();
}

export function resumeSession() {
  startPolling();
  startIdleLock();
}

export function setDialogOpen(id, open) {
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

export function resetTelemetry() {
  hub.telemetry = demoTelemetry();
}

export function markTelemetryUnavailable() {
  hub.telemetry = unavailableTelemetry();
}

export function resetViewState() {
  hub.localDirty = false;
  hub.localLoaded = true;
  hub.state = createInitialState();
  hub.history = emptyHistory();
  if (hub.saveTimer) {
    clearTimeout(hub.saveTimer);
    hub.saveTimer = null;
  }
  try {
    localStorage.removeItem(STORAGE_KEY);
  } catch {
    // Storage-disabled browsers have no cached dashboard to clear.
  }
}

export function commitState(next, { note = "", dirty = false, normalize = true } = {}) {
  hub.state = normalize ? normalizeState(next) : next;
  hub.connectionNote = note;
  hub.localDirty = dirty;
  saveLocal();
  render();
}

export function showAuth(message = "") {
  hub.authMessage = message;
  const dialog = $("auth-dialog");
  const error = $("auth-error");
  if (error) error.textContent = message;
  if (!dialog) return;
  setDialogOpen("auth-dialog", true);
  $("auth-token")?.focus();
}

export function hideAuth() {
  setDialogOpen("auth-dialog", false);
}

export function lockHub(note, message = "") {
  hub.lockEpoch += 1;
  stopPolling();
  stopIdleLock();
  clearAccessCredential();
  hub.transport = "locked";
  hub.connectionNote = note;
  resetTelemetry();
  // Do not leave a shared browser showing the last authenticated dashboard
  // behind the lock dialog or after Cancel closes it.
  resetViewState();
  showAuth(message);
  render();
}

export function blockOrigin() {
  hub.transport = "local";
  hub.connectionNote = "Hub rejected this browser origin — check proxy Host/Origin";
  resetTelemetry();
  resetViewState();
  render();
}
