// Browser rendering. This module owns DOM construction; app.js owns transport,
// persistence and interaction dispatch.
import {
  CLIMATE_ZONE_KEYS,
  CLIMATE_ZONE_LABELS,
  LINK_LABELS,
  SAFETY_SENSOR_KEYS,
  SECURITY_ZONE_LABELS,
  TELEMETRY_GROUP_KEYS,
  TELEMETRY_GROUP_LABELS,
  WATER_VALVE_LABELS,
  brakeReleaseReason,
  coachExtendReason,
  derive,
  engineStartReason,
  formatGallons,
  formatRuntime,
  formatWatts,
  generatorStartReason,
  inverterStartReason,
  loadShedReason,
  pumpStartReason,
  tankDumpReason,
  valveOpenReason,
  waterHeaterStartReason,
} from "./state.js";
import { $ } from "./dom.js";

const MODE_NOTES = {
  auto: "Auto selects available sources and protects the battery.",
  shore: "Shore mode expects an outside feed. The battery remains the backup.",
  boondock: "Boondock disables shore and automatic generator starts.",
  generator: "Generator mode runs the generator manually while fuel is available.",
};

const HVAC_RUNNING_LABELS = { heating: "Heating", cooling: "Cooling", fan: "Fan" };

function setText(id, value) {
  const element = $(id);
  if (element) element.textContent = value;
}

function setPressed(id, pressed) {
  const element = $(id);
  if (!element) return;
  element.setAttribute("aria-pressed", String(pressed));
  element.classList.toggle("is-on", pressed);
}

function setActiveGroup(selector, datasetKey, active) {
  for (const button of document.querySelectorAll(selector)) {
    button.setAttribute("aria-pressed", String(button.dataset[datasetKey] === active));
  }
}

function capitalize(value) {
  return value ? `${value[0].toUpperCase()}${value.slice(1)}` : "";
}

function setBlocked(button, reason, { idle = "", blocked = "" } = {}) {
  if (!button) return;
  const isBlocked = Boolean(reason);
  button.disabled = isBlocked;
  button.classList.toggle("is-blocked", isBlocked);
  button.title = isBlocked ? blocked : idle;
}

function setPill(id, text, tone = "") {
  const element = $(id);
  if (!element) return;
  element.textContent = text;
  element.classList.remove("is-good", "is-warn", "is-danger");
  if (tone) element.classList.add(`is-${tone}`);
}

function makeElement(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function renderAlerts(derived) {
  const panel = $("alert-panel");
  const list = $("alert-list");
  const count = $("alert-count");
  const alerts = derived.alerts;
  count.textContent = String(alerts.length);
  panel.classList.toggle(
    "has-critical",
    alerts.some((alert) => alert.severity === "critical"),
  );
  list.replaceChildren();
  if (!alerts.length) {
    list.append(makeElement("p", "empty-state", "All monitored systems nominal."));
    return;
  }
  for (const alert of alerts) {
    const row = makeElement("div", `alert alert-${alert.severity}`);
    const copy = document.createElement("div");
    copy.append(makeElement("strong", "", alert.title));
    copy.append(makeElement("p", "", alert.detail));
    row.append(copy);
    list.append(row);
  }
}

function renderMode(state) {
  setActiveGroup("[data-mode]", "mode", state.mode);
  setText("mode-note", MODE_NOTES[state.mode]);
}

function renderPower(state, derived) {
  const pct = Math.round(state.power.batteryPct);
  setText("battery-pct", String(pct));
  setText("battery-kwh", `${derived.batteryKwh.toFixed(1)} kWh`);
  $("battery-ring").style.setProperty("--soc", String(pct));
  $("battery-ring").setAttribute("aria-label", `Battery at ${pct} percent`);
  setText("solar-w", formatWatts(derived.solarW));
  setText("load-w", formatWatts(derived.loadW));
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

function renderWater(state) {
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

function renderClimate(state, derived) {
  const activeKey = state.climate.activeZone;
  const activeZone = state.climate.zones[activeKey];
  setText("climate-zone-name", CLIMATE_ZONE_LABELS[activeKey]);
  setText("inside-f", `${Math.round(activeZone.insideF)}°F`);
  setText("outside-f", `${Math.round(state.climate.outsideF)}°F`);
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
        `${zone.mode} · target ${Math.round(zone.targetF)}°F${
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

function renderSecurity(state, { simulated = true } = {}) {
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

function signalBars(quality) {
  const wrap = makeElement("span", "signal");
  wrap.setAttribute("aria-hidden", "true");
  for (let index = 1; index <= 4; index += 1) {
    const bar = document.createElement("i");
    if (index <= quality) bar.className = "on";
    wrap.append(bar);
  }
  return wrap;
}

function renderComms(state, derived) {
  const list = $("link-list");
  list.replaceChildren();
  for (const [key, label] of Object.entries(LINK_LABELS)) {
    const link = state.comms.links[key];
    const row = makeElement(
      "div",
      `link-row${state.comms.primary === key ? " is-primary" : ""}`,
    );
    const name = makeElement("div", "link-name");
    name.append(makeElement("strong", "", label));
    if (state.comms.primary === key) name.append(makeElement("span", "primary-tag", "PRIMARY"));
    row.append(name, signalBars(link.quality));
    row.append(
      makeElement(
        "span",
        `link-state ${link.online ? "is-online" : "is-offline"}`,
        link.online
          ? `Online · Q${link.quality}${link.dataGb > 0 ? ` · ${link.dataGb.toFixed(1)} GB` : ""}`
          : `Offline${link.dataGb > 0 ? ` · ${link.dataGb.toFixed(1)} GB` : ""}`,
      ),
    );
    list.append(row);
  }
  setPill(
    "comms-pill",
    derived.primaryOnline ? "Primary online" : "Primary offline",
    derived.primaryOnline ? "good" : "danger",
  );
  const select = $("primary-link");
  select.value = state.comms.primary;
  const last = state.comms.checkins[0];
  if (last) {
    const when = new Date(last.at);
    setText(
      "checkin-status",
      `Last check-in ${Number.isNaN(when.valueOf()) ? "recorded" : when.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}`,
    );
  } else {
    setText("checkin-status", "No check-ins yet");
  }
  const outbox = $("outbox-list");
  outbox.replaceChildren();
  if (!state.comms.outbox.length) {
    outbox.append(makeElement("p", "outbox-empty", "No local drafts."));
  } else {
    for (const item of state.comms.outbox) {
      const row = makeElement("div", "outbox-item");
      const copy = document.createElement("div");
      copy.append(
        makeElement(
          "strong",
          "",
          `${item.to || "Unaddressed"} · ${LINK_LABELS[item.channel]}`,
        ),
      );
      copy.append(makeElement("p", "", item.text));
      const remove = makeElement("button", "button-quiet", "Delete");
      remove.type = "button";
      remove.dataset.action = "delete-message";
      remove.dataset.id = String(item.id);
      remove.dataset.focusKey = `outbox-${item.id}`;
      row.append(copy, remove);
      outbox.append(row);
    }
  }
}

function renderCoach(state) {
  const coach = state.coach;
  setPill(
    "brake-pill",
    coach.parkingBrake ? "Parking brake set" : "PARKING BRAKE OFF",
    coach.parkingBrake ? "good" : "danger",
  );
  setText("jacks-state", coach.jacks === "extended" ? "Extended" : "Retracted");
  setText("slide-state", coach.slideOut === "out" ? "Extended" : "Retracted");
  for (const [key, value] of Object.entries(coach.tires)) {
    const exact = `tire-${key}`;
    setText(exact, `${Math.round(value)}`);
  }
  const extendReason = coachExtendReason(state);
  for (const button of document.querySelectorAll('[data-action="set-jacks"][data-position="extended"], [data-action="set-slide-out"][data-position="out"]')) {
    button.disabled = Boolean(extendReason);
    button.title = capitalize(extendReason);
  }
  for (const button of document.querySelectorAll('[data-action="set-parking-brake"]')) {
    const release = button.dataset.brake === "false";
    const releaseReason = release && coach.parkingBrake ? brakeReleaseReason(state) : null;
    button.disabled = release
      ? !coach.parkingBrake || Boolean(releaseReason)
      : coach.parkingBrake;
    button.title = release
      ? !coach.parkingBrake
        ? "Parking brake is already released"
        : capitalize(releaseReason)
      : coach.parkingBrake
        ? "Parking brake is already set"
        : "";
  }
}

function renderVehicle(state, derived) {
  const vehicle = state.vehicle;
  setPill(
    "vehicle-pill",
    vehicle.engineOn ? "Engine running" : "Engine off",
    vehicle.engineOn ? "good" : "",
  );
  setText("engine-state", vehicle.engineOn ? "Running" : "Off");
  setText("engine-temp", `${Math.round(vehicle.engineTempF)}°F`);
  setText("alternator-w", formatWatts(derived.alternatorW));
  setText("chassis-fuel", `${Math.round(vehicle.chassisFuelPct)}%`);
  setText("odometer", `${Math.round(vehicle.odometerMi).toLocaleString()} mi`);
  setText("vehicle-battery", `${vehicle.batteryV.toFixed(1)} V`);
  const startReason = engineStartReason(state);
  for (const button of document.querySelectorAll("[data-action=\"set-engine\"]")) {
    const wantsOn = button.dataset.engine === "true";
    button.disabled = wantsOn ? vehicle.engineOn || Boolean(startReason) : !vehicle.engineOn;
    button.title = wantsOn
      ? vehicle.engineOn
        ? "Engine is already running"
        : capitalize(startReason) || "Start the engine"
      : "Stop the engine";
  }
}

function renderSafety(state) {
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

function renderDevices(state) {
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

function renderEvents(state) {
  const list = $("event-list");
  list.replaceChildren();
  const events = state.events.slice(0, 30);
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
  status.textContent = statusText;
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

export function renderView({ state, transport, connectionNote, telemetry }) {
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
  renderAlerts(derived);
  renderMode(state);
  renderPower(state, derived);
  renderWater(state);
  renderClimate(state, derived);
  renderSecurity(state, { simulated: telemetry.simulated });
  renderComms(state, derived);
  renderDevices(state);
  renderCoach(state);
  renderVehicle(state, derived);
  renderSafety(state);
  renderEvents(state);
  renderTelemetryProvenance({ telemetry });
  restoreFocus(focus);
}
