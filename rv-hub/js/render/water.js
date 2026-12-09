// Water panel: tanks, valves, pump, heater and dump controls.
import { $ } from "../dom.js";
import {
  WATER_VALVE_LABELS,
  formatGallons,
  pumpStartReason,
  tankDumpReason,
  valveOpenReason,
  waterHeaterStartReason,
} from "../state.js";
import {
  capitalize,
  makeElement,
  setBlocked,
  setPill,
  setPressed,
  setText,
} from "./helpers.js";

export function renderWater(state) {
  const water = state.water;
  for (const key of ["fresh", "grey", "black"]) {
    const pct = Math.round(water[`${key}Pct`]);
    setText(`${key}-text`, `${pct}% · ${formatGallons((pct / 100) * water[`${key}Gal`])}`);
    $(`${key}-bar`).style.width = `${pct}%`;
  }
  setText("propane-text", `${Math.round(state.propanePct)}%`);
  setText("fuel-text", `${Math.round(state.power.fuelPct)}%`);
  const valveGrid = $("water-valves");
  valveGrid.replaceChildren();
  for (const [key, label] of Object.entries(WATER_VALVE_LABELS)) {
    const open = water.valves[key];
    const button = makeElement(
      "button",
      `button-quiet valve${open ? " is-open" : ""}`,
      `${label} ${open ? "open" : "closed"}`,
    );
    button.type = "button";
    button.dataset.action = "set-water-valve";
    button.dataset.valve = key;
    button.dataset.focusKey = `water-${key}`;
    button.setAttribute("aria-pressed", String(open));
    const reason = open ? null : valveOpenReason(state);
    setBlocked(button, reason, { blocked: capitalize(reason) });
    valveGrid.append(button);
  }
  setPill(
    "water-pump-pill",
    water.shutoff ? "Shutoff active" : water.pumpOn ? "Pump on" : "Pump off",
    water.shutoff ? "danger" : water.pumpOn ? "good" : "warn",
  );
  const shutoffButton = $("water-shutoff-button");
  shutoffButton.textContent = water.shutoff ? "Restore water (valves stay closed)" : "Emergency water shutoff";
  shutoffButton.dataset.on = String(!water.shutoff);
  shutoffButton.classList.toggle("button-primary", water.shutoff);
  shutoffButton.classList.toggle("button-danger", !water.shutoff);
  setPressed("pump-toggle", water.pumpOn);
  setText("pump-state", water.pumpOn ? "On" : "Off");
  setPressed("heater-toggle", water.heaterOn);
  setText("heater-state", water.heaterOn ? "On" : "Off");
  const heaterReason = waterHeaterStartReason(state);
  const heaterBlocked = !water.heaterOn && Boolean(heaterReason);
  const heaterBlockedTitle = heaterBlocked
    ? heaterReason === "no open water supply"
      ? water.shutoff
        ? "Restore the water shutoff first"
        : "Open the fresh or city-water valve and check the pump"
      : "Propane is too low"
    : "";
  setBlocked($("heater-toggle"), heaterBlocked ? heaterReason : null, {
    idle: "Toggle the water heater",
    blocked: heaterBlockedTitle,
  });
  const pumpReason = pumpStartReason(state);
  setBlocked($("pump-toggle"), pumpReason, {
    idle: "Toggle the water pump",
    blocked: `Water pump blocked: ${capitalize(pumpReason)}`,
  });
  for (const key of ["grey", "black"]) {
    const button = document.querySelector(`[data-action="dump-tank"][data-tank="${key}"]`);
    if (button) {
      const reason = tankDumpReason(state, key);
      setBlocked(button, reason, { blocked: capitalize(reason) });
    }
  }
}
