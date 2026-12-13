// Power panel: battery, sources, generator and inverter controls.
import { $ } from "../dom.js";
import {
  formatRuntime,
  formatWatts,
  generatorStartReason,
  inverterStartReason,
} from "../state.js";
import {
  capitalize,
  setBlocked,
  setPill,
  setPressed,
  setText,
} from "./helpers.js";

export function renderPower(state, derived) {
  const pct = Math.round(state.power.batteryPct);
  setText("battery-pct", String(pct));
  setText("battery-kwh", `${derived.batteryKwh.toFixed(1)} kWh`);
  $("battery-ring").style.setProperty("--soc", String(pct));
  $("battery-ring").setAttribute("aria-label", `Battery at ${pct} percent`);
  setText("solar-w", formatWatts(derived.solarW));
  setText("load-w", formatWatts(derived.loadW));
  const keepTogether = (value) => String(value).replace(/ /g, "\u00a0");
  setText(
    "load-breakdown",
    `Base ${keepTogether(formatWatts(derived.loadBreakdown.baseW))} · Climate ${keepTogether(formatWatts(derived.loadBreakdown.climateW))} · Outlets ${keepTogether(formatWatts(derived.loadBreakdown.outletsW))}`,
  );
  const net = $("net-w");
  net.textContent = derived.netW >= 0
    ? `+${formatWatts(derived.netW)}`
    : formatWatts(derived.netW);
  net.classList.toggle("is-positive", derived.netW > 5);
  net.classList.toggle("is-negative", derived.netW < -5);
  setText("runtime", formatRuntime(derived.runtimeHours));
  setText("battery-temp", `${Math.round(state.power.batteryTempF)}°F`);
  setPill(
    "power-source",
    derived.source,
    derived.source === "No power" ? "danger" : derived.source === "Battery" ? "warn" : "good",
  );

  const notes = [];
  if (state.mode === "shore" && !derived.shoreActive) {
    notes.push("Shore mode is selected but no shore feed is connected.");
  }
  if (state.power.generatorOn && !derived.generatorActive) {
    notes.push("Generator requested but inhibited by the current source.");
  }
  if (derived.shedLoads.length) {
    notes.unshift(`Load shedding active: ${derived.shedLoads.join(", ")}.`);
  }
  if (!derived.acAvailable) {
    notes.push("No AC source. Turn on the inverter or connect shore power.");
  }
  if (!notes.length) {
    notes.push(
      derived.netW >= 0
        ? "Charging or holding steady. Surplus is limited by battery acceptance."
        : "Battery is carrying the difference between supply and load.",
    );
  }
  const powerNote = $("power-note");
  powerNote.textContent = notes.join(" ");
  powerNote.classList.toggle("is-danger", !derived.acAvailable || (state.mode === "shore" && !derived.shoreActive));

  setPressed("shore-toggle", state.power.shoreConnected);
  setText("shore-state", state.power.shoreConnected ? "Connected" : "Off");
  setPressed("generator-toggle", state.power.generatorOn);
  setText(
    "generator-state",
    state.power.generatorOn ? "Running" : `${Math.round(state.power.fuelPct)}% fuel`,
  );
  const generatorButton = $("generator-toggle");
  const generatorReason = generatorStartReason(state);
  setBlocked(generatorButton, generatorReason, {
    idle: "Start or stop the generator",
    blocked: `Generator blocked: ${capitalize(generatorReason)}`,
  });
  setPressed("inverter-toggle", state.power.inverterOn);
  setText("inverter-state", state.power.inverterOn ? "On" : "Off");
  const inverterReason = inverterStartReason(state);
  setBlocked($("inverter-toggle"), inverterReason, {
    idle: "Toggle the inverter",
    blocked: `Inverter blocked: ${capitalize(inverterReason)}`,
  });
}
