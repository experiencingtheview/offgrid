import assert from "node:assert/strict";
import test, { after } from "node:test";
import { renderView } from "../js/render.js";
import {
  TELEMETRY_GROUP_KEYS,
  createInitialState,
  generatorStartReason,
  inverterStartReason,
  pumpStartReason,
  reduce,
  tankDumpReason,
  valveOpenReason,
  waterHeaterStartReason,
} from "../js/state.js";

const AT = Date.UTC(2026, 0, 1, 12);
const at = (seconds) => AT + seconds * 1000;
const telemetry = {
  available: true,
  simulated: true,
  stale: false,
  complete: true,
  groups: [...TELEMETRY_GROUP_KEYS],
  lastReadAt: null,
  error: null,
};

class ClassList {
  add() {}
  remove() {}
  toggle() {}
}

class Element {
  children = [];
  attributes = new Map();
  dataset = {};
  classList = new ClassList();
  style = { setProperty() {}, width: "" };
  className = "";
  textContent = "";
  value = "";
  disabled = false;
  title = "";

  setAttribute(name, value) {
    this.attributes.set(name, String(value));
  }

  getAttribute(name) {
    return this.attributes.get(name) ?? null;
  }

  append(...children) {
    this.children.push(...children);
  }

  replaceChildren(...children) {
    this.children = [...children];
  }

  querySelector() {
    return null;
  }

  querySelectorAll(selector) {
    if (selector !== "details.alert-why[open]") return [];
    const found = [];
    const visit = (node) => {
      if (node.className === "alert-why" && node.open) found.push(node);
      for (const child of node.children || []) visit(child);
    };
    for (const child of this.children) visit(child);
    return found;
  }
}

class Document {
  constructor() {
    this.elements = new Map();
    this.body = new Element();
    this.activeElement = this.body;
    this.dumps = new Map(
      ["grey", "black"].map((tank) => {
        const button = new Element();
        button.dataset.action = "dump-tank";
        button.dataset.tank = tank;
        return [tank, button];
      }),
    );
  }

  getElementById(id) {
    if (!this.elements.has(id)) this.elements.set(id, new Element());
    return this.elements.get(id);
  }

  createElement() {
    return new Element();
  }

  createTextNode(text) {
    return { textContent: text };
  }

  querySelector(selector) {
    const match = selector.match(
      /^\[data-action="dump-tank"\]\[data-tank="(grey|black)"\]$/,
    );
    return match ? this.dumps.get(match[1]) : null;
  }

  querySelectorAll() {
    return [];
  }
}

const originalDocument = globalThis.document;
after(() => {
  if (originalDocument === undefined) delete globalThis.document;
  else globalThis.document = originalDocument;
});

function render(
  state,
  document = new Document(),
  telemetryOverride = {},
  historyOverride = null,
) {
  globalThis.document = document;
  renderView({
    state,
    transport: "server",
    connectionNote: "",
    telemetry: { ...telemetry, ...telemetryOverride },
    history: historyOverride,
  });
  return document;
}

function valveButtons(document) {
  return document
    .getElementById("water-valves")
    .children.filter((button) => button.dataset.action === "set-water-valve");
}

test("alerts keep an open explainer and unchanged lists are not rebuilt", () => {
  const state = createInitialState(AT);
  state.water.freshPct = 5;
  state.events = [
    { id: 1, at: new Date(AT).toISOString(), severity: "info", message: "First event" },
  ];
  state.comms.outbox = [
    { id: "msg-1", to: "Sam", channel: "sms", text: "First draft" },
  ];
  const document = render(state);
  const alertList = document.getElementById("alert-list");
  const eventList = document.getElementById("event-list");
  const outbox = document.getElementById("outbox-list");
  const findExplainer = (node, key) => {
    if (node.className === "alert-why" && node.dataset.alertKey === key) return node;
    for (const child of node.children || []) {
      const hit = findExplainer(child, key);
      if (hit) return hit;
    }
    return null;
  };
  const firstExplainer = findExplainer(alertList, "fresh-low");
  assert.ok(firstExplainer, "fresh water alert should include an explanation");
  firstExplainer.open = true;
  const firstEvent = eventList.children[0];
  const firstDraft = outbox.children[0];
  assert.ok(firstEvent);
  assert.ok(firstDraft);

  render(state, document);
  assert.equal(eventList.children[0], firstEvent, "unchanged events must not be rebuilt");
  assert.equal(outbox.children[0], firstDraft, "unchanged outbox must not be rebuilt");
  assert.equal(findExplainer(alertList, "fresh-low"), firstExplainer, "unchanged alerts must not be rebuilt");

  const changed = structuredClone(state);
  changed.power.batteryPct = 5;
  changed.events[0].message = "Changed event";
  changed.comms.outbox[0].text = "Changed draft";
  render(changed, document);
  assert.notEqual(eventList.children[0], firstEvent);
  assert.notEqual(outbox.children[0], firstDraft);
  const secondExplainer = findExplainer(alertList, "fresh-low");
  assert.notEqual(secondExplainer, firstExplainer, "changed alerts should rebuild the list");
  assert.equal(secondExplainer.open, true, "open explainer rows stay open after a rebuild");
});

test("power load shows the base, climate and AC breakdown", () => {
  const document = render(createInitialState(AT));
  assert.match(document.getElementById("load-w").textContent, /W$/);
  assert.match(
    document.getElementById("load-breakdown").textContent,
    /^Base .+ · Climate .+ · Outlets .+$/,
  );
});

test("history charts render four local charts for the selected range", () => {
  const from = AT - 60 * 60 * 1000;
  const points = [
    {
      at: new Date(AT - 10 * 60 * 1000).toISOString(),
      batteryPct: 60,
      solarW: 300,
      loadW: 200,
      freshPct: 70,
      greyPct: 20,
      blackPct: 10,
      cabinF: 68,
      bedroomF: 66,
      garageF: 58,
      outsideF: 50,
      batteryTempF: 75,
    },
    {
      at: new Date(AT).toISOString(),
      batteryPct: 70,
      solarW: 500,
      loadW: 260,
      freshPct: 68,
      greyPct: 22,
      blackPct: 11,
      cabinF: 69,
      bedroomF: 67,
      garageF: 59,
      outsideF: 52,
      batteryTempF: 76,
    },
  ];
  const document = render(createInitialState(AT), undefined, {}, {
    range: "24h",
    data: {
      range: "24h",
      from: new Date(from).toISOString(),
      to: new Date(AT).toISOString(),
      bucketMs: 600_000,
      points,
    },
    loading: false,
    error: "",
    fetchedAt: AT,
  });
  const panel = document.getElementById("history-panel");
  const charts = document.getElementById("history-charts");
  assert.equal(panel.dataset.range, "24h");
  assert.match(document.getElementById("history-status").textContent, /Last 24 hours/);
  assert.equal(charts.children.length, 4);
  for (const figure of charts.children) {
    const host = figure.children.at(-2);
    assert.match(host.innerHTML, /<svg/);
    assert.match(host.innerHTML, /history-grid-line/);
    assert.match(host.innerHTML, /history-line/);
  }
  assert.equal(
    charts.children[0].children[0].children[0].textContent,
    "Battery charge",
  );
});

test("history charts break the line across a sample gap", () => {
  const from = AT - 24 * 60 * 60 * 1000;
  const points = [
    {
      at: new Date(AT - 20 * 60 * 60 * 1000).toISOString(),
      batteryPct: 50,
    },
    {
      at: new Date(AT - 20 * 60 * 60 * 1000 + 5 * 60 * 1000).toISOString(),
      batteryPct: 55,
    },
    {
      at: new Date(AT - 60 * 60 * 1000).toISOString(),
      batteryPct: 60,
    },
    {
      at: new Date(AT - 55 * 60 * 1000).toISOString(),
      batteryPct: 65,
    },
  ];
  const document = render(createInitialState(AT), undefined, {}, {
    range: "24h",
    data: {
      range: "24h",
      from: new Date(from).toISOString(),
      to: new Date(AT).toISOString(),
      bucketMs: 600_000,
      points,
    },
    loading: false,
    error: "",
    fetchedAt: AT,
  });
  const host = document.getElementById("history-charts").children[0].children.at(-2);
  assert.equal((host.innerHTML.match(/class="history-line"/g) || []).length, 2);
});

test("climate readout shows temperature and humidity for the active zone", () => {
  const state = createInitialState(AT);
  const document = render(state);
  assert.equal(document.getElementById("inside-f").textContent, "69°F");
  assert.equal(document.getElementById("inside-humidity").textContent, "est. 51% RH");
  assert.equal(document.getElementById("outside-f").textContent, "57°F");
  assert.equal(document.getElementById("outside-humidity").textContent, "est. 46% RH");
  const grid = document.getElementById("climate-zone-grid");
  assert.match(grid.title, /estimated/i);
  const firstZone = grid.children[0];
  assert.match(firstZone.children.at(-1).textContent, /est\. 51% RH/);
});

test("reported humidity is not marked as an estimate", () => {
  const state = createInitialState(AT);
  state.climate.humidityReported = true;
  const document = render(state, undefined, { simulated: false });
  assert.equal(document.getElementById("inside-humidity").textContent, "51% RH");
  assert.equal(document.getElementById("outside-humidity").textContent, "46% RH");
});

test("adapter mode shows when humidity was not reported", () => {
  const state = createInitialState(AT);
  const document = render(state, undefined, { simulated: false });
  assert.equal(
    document.getElementById("inside-humidity").textContent,
    "not reported",
  );
  assert.equal(
    document.getElementById("outside-humidity").textContent,
    "not reported",
  );
  assert.equal(
    document.getElementById("inside-humidity").title,
    "Humidity was not reported by the adapter.",
  );
  const firstZone = document.getElementById("climate-zone-grid").children[0];
  assert.match(firstZone.children.at(-1).textContent, /^not reported · /);
});

test("humidity follows the current live adapter state", () => {
  const state = createInitialState(AT);
  state.climate.humidityReported = true;

  let document = render(state, undefined, { simulated: true });
  assert.equal(document.getElementById("inside-humidity").textContent, "est. 51% RH");

  document = render(state, undefined, { simulated: false, stale: true });
  assert.equal(
    document.getElementById("inside-humidity").textContent,
    "not reported",
  );

  document = render(state, undefined, { simulated: false, available: false });
  assert.equal(
    document.getElementById("inside-humidity").textContent,
    "not reported",
  );

  document = render(state, undefined, {
    simulated: false,
    groups: telemetry.groups.filter((group) => group !== "climate"),
  });
  assert.equal(
    document.getElementById("inside-humidity").textContent,
    "not reported",
  );
});

test("generator and inverter controls mirror reducer interlock state", () => {
  const base = createInitialState(AT);
  const baseDocument = render(base);
  let generator = baseDocument.getElementById("generator-toggle");
  let inverter = baseDocument.getElementById("inverter-toggle");
  assert.equal(generatorStartReason(base), null);
  assert.equal(generator.disabled, false);
  assert.equal(generator.title, "Start or stop the generator");
  assert.equal(inverterStartReason(base), null);
  assert.equal(inverter.disabled, false);
  assert.equal(inverter.title, "Toggle the inverter");

  const shore = reduce(base, { type: "setMode", mode: "shore" }, at(1));
  generator = render(shore).getElementById("generator-toggle");
  const generatorReason = generatorStartReason(shore);
  assert.equal(generatorReason, "switch to boondock or generator mode first");
  assert.equal(generator.disabled, Boolean(generatorReason));
  assert.equal(generator.title, "Generator blocked: Switch to boondock or generator mode first");

  const shoreConnected = createInitialState(AT);
  shoreConnected.power.shoreConnected = true;
  generator = render(shoreConnected).getElementById("generator-toggle");
  const shoreReason = generatorStartReason(shoreConnected);
  assert.equal(shoreReason, "disconnect shore power first");
  assert.equal(generator.disabled, Boolean(shoreReason));
  assert.equal(generator.title, "Generator blocked: Disconnect shore power first");

  const lowFuel = createInitialState(AT);
  lowFuel.power.fuelPct = 0;
  generator = render(lowFuel).getElementById("generator-toggle");
  const fuelReason = generatorStartReason(lowFuel);
  assert.equal(fuelReason, "fuel is too low");
  assert.equal(generator.disabled, Boolean(fuelReason));
  assert.equal(generator.title, "Generator blocked: Fuel is too low");

  const depleted = createInitialState(AT);
  depleted.power.batteryPct = 0;
  depleted.power.inverterOn = false;
  inverter = render(depleted).getElementById("inverter-toggle");
  const inverterReason = inverterStartReason(depleted);
  assert.equal(inverterReason, "battery is depleted");
  assert.equal(inverter.disabled, Boolean(inverterReason));
  assert.equal(inverter.title, "Inverter blocked: Battery is depleted");

  const runningDepleted = createInitialState(AT);
  runningDepleted.power.batteryPct = 0;
  runningDepleted.power.inverterOn = true;
  const runningDocument = render(runningDepleted);
  inverter = runningDocument.getElementById("inverter-toggle");
  assert.equal(inverterStartReason(runningDepleted), null);
  assert.equal(inverter.disabled, false, "the running inverter must still be switchable off");
  assert.equal(inverter.getAttribute("aria-pressed"), "true");
  assert.equal(inverter.title, "Toggle the inverter");
  assert.equal(runningDocument.getElementById("inverter-state").textContent, "On");
});

test("water heater and pump controls mirror reducer interlock state", () => {
  const base = createInitialState(AT);
  const baseDocument = render(base);
  let heater = baseDocument.getElementById("heater-toggle");
  let pump = baseDocument.getElementById("pump-toggle");
  assert.equal(waterHeaterStartReason(base), null);
  assert.equal(heater.disabled, false);
  assert.equal(heater.title, "Toggle the water heater");
  assert.equal(pumpStartReason(base), null);
  assert.equal(pump.disabled, false);
  assert.equal(pump.title, "Toggle the water pump");

  const noPropane = createInitialState(AT);
  noPropane.propanePct = 0;
  heater = render(noPropane).getElementById("heater-toggle");
  const propaneReason = waterHeaterStartReason(noPropane);
  assert.equal(propaneReason, "propane is too low");
  assert.equal(heater.disabled, Boolean(propaneReason));
  assert.equal(heater.title, "Propane is too low");

  const shutoff = reduce(
    base,
    { type: "setWaterShutoff", on: true },
    at(1),
  );
  const shutoffDocument = render(shutoff);
  heater = shutoffDocument.getElementById("heater-toggle");
  pump = shutoffDocument.getElementById("pump-toggle");
  const heaterReason = waterHeaterStartReason(shutoff);
  const pumpReason = pumpStartReason(shutoff);
  assert.equal(heaterReason, "no open water supply");
  assert.equal(heater.disabled, Boolean(heaterReason));
  assert.equal(heater.title, "Restore the water shutoff first");
  assert.equal(pumpReason, "emergency water shutoff is active");
  assert.equal(pump.disabled, Boolean(pumpReason));
  assert.equal(pump.title, "Water pump blocked: Emergency water shutoff is active");
});

test("water valve controls mirror reducer interlock state", () => {
  const base = createInitialState(AT);
  let document = render(base);
  let buttons = valveButtons(document);
  assert.equal(buttons.length, 4);
  assert.equal(valveOpenReason(base), null);
  for (const button of buttons) {
    assert.equal(button.disabled, false);
    assert.equal(button.title, "");
  }

  const shutoff = reduce(
    base,
    { type: "setWaterShutoff", on: true },
    at(1),
  );
  document = render(shutoff);
  buttons = valveButtons(document);
  const reason = valveOpenReason(shutoff);
  assert.equal(reason, "restore the emergency water shutoff first");
  for (const button of buttons) {
    assert.equal(button.getAttribute("aria-pressed"), "false");
    assert.equal(button.disabled, Boolean(reason));
    assert.equal(button.title, "Restore the emergency water shutoff first");
  }
});

test("tank dump controls mirror reducer interlock state", () => {
  const base = createInitialState(AT);
  let document = render(base);
  let grey = document.querySelector('[data-action="dump-tank"][data-tank="grey"]');
  let black = document.querySelector('[data-action="dump-tank"][data-tank="black"]');
  assert.equal(tankDumpReason(base, "grey"), null);
  assert.equal(grey.disabled, false);
  assert.equal(grey.title, "");
  assert.equal(tankDumpReason(base, "black"), null);
  assert.equal(black.disabled, false);
  assert.equal(black.title, "");

  const closedGrey = reduce(
    base,
    { type: "setWaterValve", valve: "grey", open: false },
    at(1),
  );
  document = render(closedGrey);
  grey = document.querySelector('[data-action="dump-tank"][data-tank="grey"]');
  const greyReason = tankDumpReason(closedGrey, "grey");
  assert.equal(greyReason, "grey valve is closed");
  assert.equal(grey.disabled, Boolean(greyReason));
  assert.equal(grey.title, "Grey valve is closed");

  const emptyBlack = createInitialState(AT);
  emptyBlack.water.blackPct = 0;
  document = render(emptyBlack);
  black = document.querySelector('[data-action="dump-tank"][data-tank="black"]');
  const blackReason = tankDumpReason(emptyBlack, "black");
  assert.equal(blackReason, "tank is empty");
  assert.equal(black.disabled, Boolean(blackReason));
  assert.equal(black.title, "Tank is empty");
});

test("one DOM clears every interlock after the reducer allows the actions", () => {
  const document = new Document();
  const blocked = reduce(
    reduce(
      createInitialState(AT),
      { type: "setMode", mode: "shore" },
      at(1),
    ),
    { type: "setWaterShutoff", on: true },
    at(2),
  );
  blocked.power.batteryPct = 0;
  blocked.power.inverterOn = false;
  render(blocked, document);

  const blockedReasons = {
    generator: generatorStartReason(blocked),
    inverter: inverterStartReason(blocked),
    heater: waterHeaterStartReason(blocked),
    pump: pumpStartReason(blocked),
  };
  const blockedIds = [
    ["generator-toggle", blockedReasons.generator, "Generator blocked: Switch to boondock or generator mode first"],
    ["inverter-toggle", blockedReasons.inverter, "Inverter blocked: Battery is depleted"],
    ["heater-toggle", blockedReasons.heater, "Restore the water shutoff first"],
    ["pump-toggle", blockedReasons.pump, "Water pump blocked: Emergency water shutoff is active"],
  ];
  for (const [id, reason, title] of blockedIds) {
    const control = document.getElementById(id);
    assert.equal(control.disabled, Boolean(reason), id);
    assert.equal(control.title, title, id);
  }
  for (const button of valveButtons(document)) {
    assert.equal(button.disabled, true);
    assert.equal(button.title, "Restore the emergency water shutoff first");
  }
  for (const tank of ["grey", "black"]) {
    const button = document.querySelector(
      `[data-action="dump-tank"][data-tank="${tank}"]`,
    );
    const reason = tankDumpReason(blocked, tank);
    assert.equal(button.disabled, Boolean(reason), tank);
    assert.equal(button.title, tank === "grey" ? "Grey valve is closed" : "Black valve is closed", tank);
  }

  const enabled = createInitialState(AT);
  enabled.power.generatorOn = true;
  enabled.propanePct = 0;
  enabled.water.heaterOn = true;
  render(enabled, document);

  const enabledIds = [
    ["generator-toggle", "Start or stop the generator"],
    ["inverter-toggle", "Toggle the inverter"],
    ["heater-toggle", "Toggle the water heater"],
    ["pump-toggle", "Toggle the water pump"],
  ];
  for (const [id, title] of enabledIds) {
    const control = document.getElementById(id);
    assert.equal(control.disabled, false, id);
    assert.equal(control.title, title, id);
  }
  for (const button of valveButtons(document)) {
    assert.equal(button.disabled, false);
    assert.equal(button.title, "");
  }
  for (const tank of ["grey", "black"]) {
    const button = document.querySelector(
      `[data-action="dump-tank"][data-tank="${tank}"]`,
    );
    assert.equal(button.disabled, false, tank);
    assert.equal(button.title, "", tank);
  }
});
