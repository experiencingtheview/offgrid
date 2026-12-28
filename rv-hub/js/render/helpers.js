// Shared DOM helpers for the render modules.
import { $ } from "../dom.js";

export function setText(id, value) {
  const element = $(id);
  if (element && element.textContent !== value) element.textContent = value;
}

export function setPressed(id, pressed) {
  const element = $(id);
  if (!element) return;
  element.setAttribute("aria-pressed", String(pressed));
  element.classList.toggle("is-on", pressed);
}

export function setActiveGroup(selector, datasetKey, active) {
  for (const button of document.querySelectorAll(selector)) {
    button.setAttribute("aria-pressed", String(button.dataset[datasetKey] === active));
  }
}

export function capitalize(value) {
  return value ? `${value[0].toUpperCase()}${value.slice(1)}` : "";
}

export function setBlocked(button, reason, { idle = "", blocked = "" } = {}) {
  if (!button) return;
  const isBlocked = Boolean(reason);
  button.disabled = isBlocked;
  button.classList.toggle("is-blocked", isBlocked);
  button.title = isBlocked ? blocked : idle;
}

export function setPill(id, text, tone = "") {
  const element = $(id);
  if (!element) return;
  if (element.textContent !== text) element.textContent = text;
  element.classList.remove("is-good", "is-warn", "is-danger");
  if (tone) element.classList.add(`is-${tone}`);
}

export function makeElement(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}
