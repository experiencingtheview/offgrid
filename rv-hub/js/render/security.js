// Security panel: arm state, zones, siren and sensor demos.
import { $ } from "../dom.js";
import { SECURITY_ZONE_LABELS } from "../state.js";
import {
  makeElement,
  setActiveGroup,
  setPill,
  setPressed,
  setText,
} from "./helpers.js";

export function renderSecurity(state, { simulated = true } = {}) {
  const security = state.security;
  const armed = security.armed !== "disarmed";
  setPill(
    "security-pill",
    security.alarm
      ? "ALARM"
      : armed
        ? security.armed === "night"
          ? "Night armed"
          : "Perimeter armed"
        : "Disarmed",
    security.alarm ? "danger" : armed ? "good" : "",
  );
  $("security-panel").classList.toggle("is-alarm", security.alarm);
  setText("door-state", security.door === "open" ? "Open" : "Closed");
  setText("lock-state", security.locked ? "Locked" : "Unlocked");
  setText("motion-state", security.motion ? "Active" : "Clear");
  setText("storage-state", security.storageOpen ? "Open" : "Closed");
  setActiveGroup("[data-security]", "security", state.security.armed);
  setPressed("lock-toggle", security.locked);
  setText("lock-control-state", security.locked ? "Locked" : "Unlocked");
  const zoneLabels = SECURITY_ZONE_LABELS;
  const zoneGrid = $("security-zones");
  zoneGrid.replaceChildren();
  for (const [key, label] of Object.entries(zoneLabels)) {
    const enabled = security.zones[key];
    const button = makeElement(
      "button",
      `button-quiet${enabled ? " is-enabled" : ""}`,
      `${label} ${enabled ? "on" : "off"}`,
    );
    button.type = "button";
    button.dataset.action = "set-security-zone";
    button.dataset.zone = key;
    button.dataset.focusKey = `security-${key}`;
    button.setAttribute("aria-pressed", String(enabled));
    zoneGrid.append(button);
  }
  const sirenButton = $("siren-toggle");
  sirenButton.setAttribute("aria-pressed", String(security.siren));
  sirenButton.classList.toggle("is-on", security.siren);
  sirenButton.disabled = !security.siren;
  setText("siren-state", security.siren ? "Sounding" : "Silent");
  const note = $("security-note");
  if (security.alarm) {
    note.textContent = "Alarm latched. Silence the siren, check the rig, then disarm.";
  } else if (armed) {
    const monitored = [];
    if (security.zones.entry) monitored.push("entry");
    if (security.armed === "night" && security.zones.interior) monitored.push("interior");
    if (security.zones.storage) monitored.push("storage");
    note.textContent =
      monitored.length > 0
        ? `${security.armed === "night" ? "Night" : "Perimeter"} watches ${monitored.join(", ")}.`
        : "Armed, but every monitored zone is disabled.";
  } else {
    note.textContent = "Sensors are reported, but the siren is disabled while disarmed.";
  }
  note.classList.toggle("is-danger", security.alarm);
  for (const button of document.querySelectorAll(
    '[data-action="toggle-door-demo"], [data-action="toggle-motion-demo"], [data-action="toggle-storage-demo"]',
  )) {
    button.disabled = !simulated;
    button.title = simulated
      ? ""
      : "Demo sensors are unavailable while a hardware adapter is active";
  }
}
