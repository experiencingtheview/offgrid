// Page shell: transport status, alerts, mode note and render orchestration.
import { $ } from "../dom.js";
import {
  TELEMETRY_GROUP_KEYS,
  TELEMETRY_GROUP_LABELS,
  derive,
} from "../state.js";
import { renderClimate } from "./climate.js";
import { renderCoach, renderVehicle } from "./coach.js";
import { renderComms } from "./comms.js";
import { renderHistory } from "./history.js";
import { makeElement, setActiveGroup, setText } from "./helpers.js";
import { renderPower } from "./power.js";
import { renderDevices, renderEvents, renderSafety } from "./safety.js";
import { renderSecurity } from "./security.js";
import { renderWater } from "./water.js";

const MODE_NOTES = {
  auto: "Auto selects available sources and protects the battery.",
  shore: "Shore mode expects an outside feed. The battery remains the backup.",
  boondock: "Boondock disables shore and automatic generator starts.",
  generator: "Generator mode runs the generator manually while fuel is available.",
};

function renderAlerts(derived, simulated = false) {
  const panel = $("alert-panel");
  const list = $("alert-list");
  const count = $("alert-count");
  const alerts = derived.alerts;
  const signature = JSON.stringify([
    simulated,
    alerts.map((alert) => [
      alert.key || "",
      alert.severity || "",
      alert.title || "",
      alert.detail || "",
      alert.explanation || null,
    ]),
  ]);
  const hasChildren = (list.childNodes?.length ?? list.children?.length ?? 0) > 0;
  if (hasChildren && list.dataset?.renderSignature === signature) {
    return;
  }
  count.textContent = String(alerts.length);
  panel.classList.toggle(
    "has-critical",
    alerts.some((alert) => alert.severity === "critical"),
  );
  const openWhy = new Set(
    typeof list.querySelectorAll === "function"
      ? [...list.querySelectorAll("details.alert-why[open]")].map((item) => item.dataset.alertKey || "")
      : [],
  );
  list.replaceChildren();
  if (list.dataset) list.dataset.renderSignature = signature;
  if (simulated) {
    list.append(
      makeElement(
        "p",
        "simulated-note",
        "SIMULATED data: these alerts come from the built-in sensor simulator, not real sensors. They are not real safety alerts.",
      ),
    );
  }
  if (!alerts.length) {
    list.append(
      makeElement(
        "p",
        "empty-state",
        simulated ? "All simulated systems nominal." : "All monitored systems nominal.",
      ),
    );
    return;
  }
  for (const alert of alerts) {
    const row = makeElement("div", `alert alert-${alert.severity}`);
    const copy = document.createElement("div");
    copy.append(makeElement("strong", "", alert.title));
    copy.append(makeElement("p", "", alert.detail));
    const why = alert.explanation;
    if (why) {
      const details = document.createElement("details");
      details.className = "alert-why";
      const alertKey = String(alert.key || alert.title || "");
      details.dataset.alertKey = alertKey;
      if (openWhy.has(alertKey)) details.open = true;
      details.append(makeElement("summary", "", "Why did it do that?"));
      details.append(
        makeElement(
          "p",
          "",
          `Trigger: ${why.trigger} Data used: ${why.data} Rule: ${why.rule} How to change: ${why.change}${why.safety || ""}`,
        ),
      );
      copy.append(details);
    }
    row.append(copy);
    list.append(row);
  }
}

function renderPlainSummary(state, derived, telemetry = {}) {
  const summary = document.getElementById("plain-summary");
  if (!summary) return;
  const mode = telemetry.simulated ? " SIMULATED data (fake demo, not real sensors)." : "";
  const alerts = derived.alerts.length;
  const critical = derived.alerts.filter((alert) => alert.severity === "critical").length;
  const nextText =
    `Plain status: battery ${Math.round(derived.batteryPct)}%, fresh water ${Math.round(state.water.freshPct)}%, ` +
    `${alerts} alert${alerts === 1 ? "" : "s"}` +
    (critical ? ` (${critical} critical)` : "") +
    `.${mode}`;
  if (summary.textContent !== nextText) summary.textContent = nextText;
}

function renderMode(state) {
  setActiveGroup("[data-mode]", "mode", state.mode);
  setText("mode-note", MODE_NOTES[state.mode]);
}

function renderTransport({ transport, connectionNote, telemetry }) {
  const { available, simulated, stale, error, lastReadAt, groups, complete } = telemetry;
  const badge = $("sim-badge");
  const liveGroups = TELEMETRY_GROUP_KEYS.filter((group) =>
    groups.includes(group),
  );
  const partial = !simulated && !complete;
  const missing = TELEMETRY_GROUP_KEYS.filter(
    (group) => !groups.includes(group),
  );
  if (badge) {
    let badgeText = "ADAPTER";
    let badgeTitle = `All telemetry groups live · last read ${lastReadAt || "unknown"}`;
    if (!available) {
      badgeText = "TELEMETRY UNAVAILABLE";
      badgeTitle = error || "The hub did not report telemetry status";
    } else if (simulated) {
      badgeText = "SIMULATED";
      badgeTitle = "Telemetry is simulated until a hardware adapter is connected";
    } else if (stale) {
      badgeText = "ADAPTER STALE";
      badgeTitle = `${error || "No fresh telemetry"}${lastReadAt ? ` · last read ${lastReadAt}` : ""}`;
    } else if (partial) {
      badgeText = "ADAPTER PARTIAL";
      badgeTitle = `Live groups: ${liveGroups.map((group) => TELEMETRY_GROUP_LABELS[group]).join(", ") || "none"}. Missing: ${missing.map((group) => TELEMETRY_GROUP_LABELS[group]).join(", ")}. Commands stay locked until all groups report.`;
    }
    badge.textContent = badgeText;
    badge.classList.toggle("is-live", available && !simulated && !stale && !partial);
    badge.classList.toggle("is-stale", !available || (!simulated && stale));
    badge.classList.toggle("is-partial", available && partial && !stale);
    badge.title = badgeTitle;
  }
  const status = $("transport-status");
  const transportText =
    transport === "server"
      ? "Hub server · local"
      : transport === "locked"
        ? "Hub locked"
        : "Local demo";
  let statusText = transportText;
  if (!available) statusText = error || "Telemetry status unavailable";
  else if (connectionNote) statusText = connectionNote;
  else if (!simulated && stale) {
    statusText = error || "Adapter waiting for telemetry";
  } else if (partial) {
    statusText = `Adapter · ${liveGroups.length}/${TELEMETRY_GROUP_KEYS.length} telemetry groups live · commands locked`;
  }
  if (status.textContent !== statusText) status.textContent = statusText;
  status.classList.toggle(
    "is-offline",
    transport === "local" ||
      transport === "locked" ||
      Boolean(connectionNote) ||
      !available ||
      (!simulated && (stale || partial)),
  );
  setText("clock", new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }));
  const note = $("telemetry-note");
  if (note) {
    note.textContent = !available
      ? "Hub telemetry status is unavailable. Commands are locked until the hub reports a fresh adapter state."
      : simulated
        ? "Local-first control surface. Data stays on this hub. Simulated telemetry until a hardware adapter is connected."
        : stale
          ? "Hardware adapter active, but its telemetry is stale. Panels may show last known values; commands are locked until fresh readings arrive."
          : partial
            ? "Hardware adapter active. Panels marked no live data may still show a live alarm or partial reading; other values are defaults. Commands remain locked until every telemetry group is complete."
            : "Hardware adapter active. All telemetry groups are reporting; commands use the hub interlock model.";
  }
}

function renderTelemetryProvenance({ telemetry }) {
  const { available, simulated, stale, groups } = telemetry;
  const live = new Set(groups);
  for (const panel of document.querySelectorAll("[data-telemetry-group]")) {
    const group = panel.dataset.telemetryGroup;
    const missing = !simulated && (!available || stale || !live.has(group));
    panel.classList.toggle("is-telemetry-missing", missing);
  }
}

function captureFocus() {
  const active = document.activeElement;
  if (!active || active === document.body || active === document.documentElement) {
    return null;
  }
  return {
    id: active.id || "",
    focusKey: active.dataset?.focusKey || "",
  };
}

function restoreFocus(snapshot) {
  if (!snapshot) return;
  let target = snapshot.id ? document.getElementById(snapshot.id) : null;
  if (!target && snapshot.focusKey) {
    target = [...document.querySelectorAll("[data-focus-key]")].find(
      (element) => element.dataset.focusKey === snapshot.focusKey,
    );
  }
  if (target && !target.disabled) target.focus({ preventScroll: true });
}

export function renderView({ state, transport, connectionNote, telemetry, history = null }) {
  const focus = captureFocus();
  const derived = derive(state);
  renderTransport({ transport, connectionNote, telemetry });
  document.body.classList.toggle(
    "is-adapter-stale",
    !telemetry.simulated && (!telemetry.available || telemetry.stale),
  );
  document.body.classList.toggle(
    "is-adapter-partial",
    !telemetry.simulated && !telemetry.complete,
  );
  renderAlerts(derived, Boolean(telemetry?.simulated));
  renderPlainSummary(state, derived, telemetry);
  renderMode(state);
  renderPower(state, derived);
  renderWater(state);
  renderClimate(state, derived, {
    simulated: telemetry.simulated,
    available: telemetry.available,
    stale: telemetry.stale,
    groups: telemetry.groups,
  });
  renderSecurity(state, { simulated: telemetry.simulated });
  renderComms(state, derived);
  renderDevices(state);
  renderCoach(state);
  renderVehicle(state, derived);
  renderSafety(state);
  renderHistory(history, { transport });
  renderEvents(state);
  renderTelemetryProvenance({ telemetry });
  restoreFocus(focus);
}
