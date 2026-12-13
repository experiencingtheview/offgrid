// Browser entry point: connect, poll and keep the dashboard current.
import { tick } from "./state.js";
import {
  HISTORY_REFRESH_MS,
  adoptServerState,
  connectServer,
  goLocal,
  handleAuthFailure,
  loadHistory,
  refreshHealth,
  request,
} from "./app/client.js";
import { installEventHandlers } from "./app/events.js";
import {
  blockOrigin,
  hub,
  render,
  resumeSession,
  saveLocal,
  setPollRunner,
  stopPolling,
} from "./app/runtime.js";

async function loop() {
  if (hub.transport === "locked") return;
  if (hub.transport === "server") {
    const epoch = hub.lockEpoch;
    try {
      await refreshHealth();
      if (hub.lockEpoch !== epoch) return;
      const next = await request("/api/state");
      if (hub.lockEpoch !== epoch) return;
      adoptServerState(next);
      if (
        Date.now() -
          Math.max(hub.history.fetchedAt, hub.history.lastAttemptAt) >=
        HISTORY_REFRESH_MS
      ) {
        void loadHistory(hub.history.range, { silent: true });
      }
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
    hub.state = tick(hub.state, Date.now());
    if (Date.now() >= hub.reconnectAt) {
      hub.reconnectAt = Date.now() + 5000;
      if (await connectServer()) {
        resumeSession();
        if (
          Date.now() -
            Math.max(hub.history.fetchedAt, hub.history.lastAttemptAt) >=
          HISTORY_REFRESH_MS
        ) {
          void loadHistory(hub.history.range, { silent: true });
        }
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
  if (hub.transport === "server") void loadHistory();
  resumeSession();
}

setPollRunner(() => void loop());
installEventHandlers();
render();
void boot();

window.addEventListener("beforeunload", () => {
  stopPolling();
});
