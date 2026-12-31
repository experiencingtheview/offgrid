// Safety, devices and audit-trail panels.
import { $ } from "../dom.js";
import { SAFETY_SENSOR_KEYS } from "../state.js";
import {
  makeElement,
  setPill,
  setText,
} from "./helpers.js";

export function renderSafety(state) {
  const safety = state.safety;
  const keys = SAFETY_SENSOR_KEYS;
  const alarms = keys.filter((key) => safety[key]);
  const connected = keys.filter((key) => safety.connected[key]);
  for (const key of keys) {
    const box = $(`safety-${key}`);
    if (!box) continue;
    const live = safety.connected[key];
    box.classList.toggle("is-alarm", safety[key]);
    box.classList.toggle("is-offline", !live);
    const label = box.querySelector("strong");
    if (label) {
      label.textContent = safety[key]
        ? live
          ? "ALARM"
          : "ALARM · offline"
        : live
          ? "Clear"
          : "Not connected";
    }
  }
  const tone = alarms.length ? "danger" : connected.length === keys.length ? "good" : "warn";
  setPill(
    "safety-pill",
    alarms.length
      ? "ALARM"
      : connected.length === keys.length
        ? "All clear"
        : connected.length
          ? "Partially connected"
          : "Not connected",
    tone,
  );
  $("safety-panel").classList.toggle("is-alarm", alarms.length > 0);
}

export function renderDevices(state) {
  for (const [key, value] of Object.entries(state.devices)) {
    const button = document.querySelector(`[data-device="${key}"]`);
    if (!button) continue;
    button.setAttribute("aria-pressed", String(value));
    const label = $(`device-${key}`);
    if (label) {
      label.textContent = key === "awning" ? (value ? "Extended" : "Retracted") : value ? "On" : "Off";
    }
  }
}

export function renderEvents(state) {
  const list = $("event-list");
  const events = state.events.slice(0, 30);
  const signature = JSON.stringify(
    events.map((event) => [event.id, event.severity, event.message, event.at]),
  );
  const hasChildren = (list.childNodes?.length ?? list.children?.length ?? 0) > 0;
  if (hasChildren && list.dataset?.eventSignature === signature) return;
  list.replaceChildren();
  if (list.dataset) list.dataset.eventSignature = signature;
  if (!events.length) {
    list.append(makeElement("li", "empty-state", "No events recorded."));
    return;
  }
  for (const event of events) {
    const item = document.createElement("li");
    item.className = "event";
    const time = document.createElement("time");
    const at = new Date(event.at);
    time.dateTime = event.at;
    time.textContent = Number.isNaN(at.valueOf())
      ? "--:--"
      : at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    const message = makeElement("span", `event-${event.severity}`);
    message.append(makeElement("span", "sr-only", `${event.severity}: `));
    message.append(document.createTextNode(event.message));
    const id = makeElement("span", "event-id", `#${event.id}`);
    item.append(time, message, id);
    list.append(item);
  }
}
