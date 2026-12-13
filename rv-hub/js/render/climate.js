// Climate panel: zones, priorities, HVAC state and load shedding.
import { $ } from "../dom.js";
import {
  CLIMATE_ZONE_KEYS,
  CLIMATE_ZONE_LABELS,
  loadShedReason,
} from "../state.js";
import {
  makeElement,
  setActiveGroup,
  setPill,
  setText,
} from "./helpers.js";

const HVAC_RUNNING_LABELS = { heating: "Heating", cooling: "Cooling", fan: "Fan" };

export function renderClimate(
  state,
  derived,
  { simulated = true, available = true, stale = false, groups = [] } = {},
) {
  const activeKey = state.climate.activeZone;
  const activeZone = state.climate.zones[activeKey];
  const climateLive =
    !simulated && available && !stale && groups.includes("climate");
  const measured = climateLive && state.climate.humidityReported;
  const estimated = simulated;
  const humidityText = (value) => {
    if (measured) return `${Math.round(value)}% RH`;
    if (estimated) return `est. ${Math.round(value)}% RH`;
    return "not reported";
  };
  const humidityHint = measured
    ? "Reported humidity from the adapter."
    : estimated
      ? "Estimated humidity; no hardware reading."
      : "Humidity was not reported by the adapter.";
  $("inside-humidity").title = humidityHint;
  $("outside-humidity").title = humidityHint;
  setText("climate-zone-name", CLIMATE_ZONE_LABELS[activeKey]);
  setText("inside-f", `${Math.round(activeZone.insideF)}°F`);
  setText("inside-humidity", humidityText(activeZone.humidity));
  setText("outside-f", `${Math.round(state.climate.outsideF)}°F`);
  setText("outside-humidity", humidityText(state.climate.outsideHumidity));
  setText("target-f", `${Math.round(activeZone.targetF)}°F`);
  const hvac = derived.hvac;
  const activeZoneShed = Boolean(hvac.zones[activeKey].shed);
  const label = activeZoneShed
    ? "Load shed"
    : !hvac.running
      ? "Idle"
      : !hvac.active
        ? "No AC power"
        : HVAC_RUNNING_LABELS[hvac.running] || "Idle";
  setPill(
    "hvac-state",
    label,
    activeZoneShed || (hvac.running && !hvac.active) ? "warn" : hvac.active ? "good" : "",
  );
  setActiveGroup("[data-climate-zone]", "climateZone", activeKey);
  setActiveGroup("[data-climate]", "climate", activeZone.mode);
  const grid = $("climate-zone-grid");
  grid.title = humidityHint;
  grid.replaceChildren();
  for (const key of CLIMATE_ZONE_KEYS) {
    const zone = state.climate.zones[key];
    const zoneDerived = derived.hvac.zones[key];
    const row = makeElement("div", `zone-row${key === activeKey ? " is-active" : ""}`);
    row.append(makeElement("span", "", CLIMATE_ZONE_LABELS[key]));
    row.append(makeElement("strong", "", `${Math.round(zone.insideF)}°F`));
    const priority = makeElement("select", "zone-priority");
    priority.dataset.climatePriority = key;
    priority.dataset.focusKey = `climate-priority-${key}`;
    priority.setAttribute("aria-label", `${CLIMATE_ZONE_LABELS[key]} load priority`);
    priority.setAttribute("aria-describedby", "climate-priority-hint");
    priority.title = "Load priority: P1 is kept longest when zones compete";
    for (let level = 1; level <= CLIMATE_ZONE_KEYS.length; level += 1) {
      const option = makeElement("option", "", `P${level}`);
      option.value = String(level);
      priority.append(option);
    }
    priority.value = String(zone.priority);
    row.append(priority);
    row.append(
      makeElement(
        "small",
        "",
        `${humidityText(zone.humidity)} · ${zone.mode} · target ${Math.round(zone.targetF)}°F${
          zoneDerived.shed ? " · shed" : zoneDerived.active ? " · running" : ""
        }`,
      ),
    );
    grid.append(row);
  }
  const note = $("climate-note");
  const shedNames = hvac.shedZones.map((key) => CLIMATE_ZONE_LABELS[key]).join(", ");
  const keptNames = hvac.activeZones.map((key) => CLIMATE_ZONE_LABELS[key]).join(", ");
  const shedReason = loadShedReason(state);
  const lowBattery = state.power.batteryPct <= 20;
  const shedPrefix = lowBattery ? "Low battery" : "Load priority";
  if (activeZoneShed) {
    note.textContent = `${shedPrefix}: shed ${shedNames} ${shedReason}.`;
  } else if (hvac.shedZones.length) {
    note.textContent = keptNames && !lowBattery
      ? `Load priority kept ${keptNames}; shed ${shedNames} ${shedReason}.`
      : `${shedPrefix}: shed ${shedNames} ${shedReason}.`;
  } else if (activeZone.mode === "off") {
    note.textContent = `${CLIMATE_ZONE_LABELS[activeKey]} climate control is off. Temperature will drift toward outside.`;
  } else if (!derived.acAvailable) {
    note.textContent = "Climate control needs AC power from the inverter, shore or generator.";
  } else if (hvac.running === "fan") {
    note.textContent = "Ventilation only. The fan does not heat or cool.";
  } else {
    note.textContent = `Auto stops within 0.5°F of the ${Math.round(activeZone.targetF)}°F target.`;
  }
  note.classList.toggle(
    "is-danger",
    activeZoneShed || (!derived.acAvailable && activeZone.mode !== "off"),
  );
}
