import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const html = readFileSync(
  fileURLToPath(new URL("../offgrid/web/phone/index.html", import.meta.url)),
  "utf8"
);
const script = readFileSync(
  fileURLToPath(new URL("../offgrid/web/phone/phone.js", import.meta.url)),
  "utf8"
);

const LAYOUT_KEY = "offgrid-phone-dashboard-v1";
const CATALOG = [
  { id: "battery", label: "Battery", kind: "reading", description: "Battery charge in percent." },
  { id: "water", label: "Water", kind: "reading", description: "Water tank volume in gallons." },
  { id: "indoor_temp", label: "Indoor temp", kind: "reading", description: "Indoor temperature in °F or °C." },
  { id: "armed", label: "Armed state", kind: "armed", description: "Arm or disarm the house." },
  { id: "propane", label: "Propane", kind: "reading", description: "Propane level, always separate from temperature." },
  { id: "humidity", label: "Indoor humidity", kind: "reading", description: "Indoor relative humidity in percent." },
  { id: "outdoor_temp", label: "Outdoor temp", kind: "reading", description: "Outdoor temperature in °F or °C." },
  { id: "solar", label: "Solar power", kind: "reading", description: "Solar input in watts or kilowatts." },
  { id: "power", label: "House power", kind: "reading", description: "House load in watts or kilowatts." },
  { id: "generator", label: "Generator", kind: "state", description: "Generator run state." }
];

const settle = async (count = 12) => {
  for (let index = 0; index < count; index += 1) {
    await new Promise((resolve) => setImmediate(resolve));
  }
};

const attrToProp = (name) => name.replace(/-([a-z])/g, (_, letter) => letter.toUpperCase());

const makeElement = (tag, id = "", options = {}) => {
  const element = {
    nodeType: 1,
    tagName: String(tag).toUpperCase(),
    id: id || "",
    children: [],
    parentNode: null,
    dataset: {},
    attributes: new Map(),
    listeners: new Map(),
    className: options.className || "",
    textContent: "",
    hidden: Boolean(options.hidden),
    disabled: false,
    title: "",
    value: "",
    type: "",
    alt: "",
    src: "",
    ownerDocument: null
  };
  element.classList = {
    _set() {
      return new Set(element.className.split(/\s+/).filter(Boolean));
    },
    _save(names) {
      element.className = [...names].join(" ");
    },
    add(name) {
      const names = this._set();
      names.add(name);
      this._save(names);
    },
    remove(name) {
      const names = this._set();
      names.delete(name);
      this._save(names);
    },
    contains(name) {
      return this._set().has(name);
    },
    toggle(name, force) {
      const names = this._set();
      const on = force === undefined ? !names.has(name) : Boolean(force);
      if (on) names.add(name);
      else names.delete(name);
      this._save(names);
      return on;
    }
  };
  element.appendChild = (child) => {
    if (child) {
      child.parentNode = element;
      element.children.push(child);
    }
    return child;
  };
  element.replaceChildren = (...children) => {
    element.children.forEach((child) => {
      if (child) child.parentNode = null;
    });
    element.children = [];
    children.forEach((child) => element.appendChild(child));
  };
  element.setAttribute = (name, value) => {
    element.attributes.set(name, String(value));
    if (name === "id") element.id = String(value);
    if (name === "class") element.className = String(value);
    if (name === "hidden") element.hidden = true;
    if (name === "aria-label") element.ariaLabel = String(value);
    if (name === "aria-pressed") element.ariaPressed = String(value);
  };
  element.getAttribute = (name) =>
    element.attributes.has(name) ? element.attributes.get(name) : null;
  element.removeAttribute = (name) => {
    element.attributes.delete(name);
    if (name === "hidden") element.hidden = false;
    if (name === "src") element.src = "";
  };
  element.addEventListener = (type, callback) => {
    if (!element.listeners.has(type)) element.listeners.set(type, []);
    element.listeners.get(type).push(callback);
  };
  element.removeEventListener = (type, callback) => {
    const callbacks = element.listeners.get(type) || [];
    element.listeners.set(
      type,
      callbacks.filter((entry) => entry !== callback)
    );
  };
  element.focus = () => {
    if (element.ownerDocument) element.ownerDocument.activeElement = element;
  };
  element.click = () => {
    const event = { preventDefault() {}, target: element };
    (element.listeners.get("click") || []).forEach((callback) => callback(event));
  };
  element.descendants = () => {
    const found = [];
    element.children.forEach((child) => {
      if (child && child.nodeType === 1) {
        found.push(child);
        found.push(...child.descendants());
      }
    });
    return found;
  };
  const matches = (node, selector) => {
    const value = String(selector || "").trim();
    if (value === "button") return node.tagName === "BUTTON";
    if (value === "#armed-toggle") return node.id === "armed-toggle";
    const attribute = /^\[data-([a-z-]+)(?:="([^"]*)")?\]$/.exec(value);
    if (!attribute) return false;
    const property = attrToProp(attribute[1]);
    if (!(property in node.dataset)) return false;
    return attribute[2] === undefined ? true : String(node.dataset[property]) === attribute[2];
  };
  element.querySelectorAll = (selector) =>
    element.descendants().filter((child) => matches(child, selector));
  element.querySelector = (selector) => element.querySelectorAll(selector)[0] || null;
  return element;
};

const parseElements = () => {
  const elements = new Map();
  for (const match of html.matchAll(/<([a-zA-Z0-9]+)\b([^>]*)>/g)) {
    const tag = match[1];
    const attrs = match[2];
    const idMatch = /\bid="([^"]+)"/.exec(attrs);
    if (!idMatch) continue;
    const classMatch = /\bclass="([^"]*)"/.exec(attrs);
    elements.set(
      idMatch[1],
      makeElement(tag, idMatch[1], {
        className: classMatch ? classMatch[1] : "",
        hidden: /\shidden(?:\s|=|$)/.test(attrs)
      })
    );
  }
  return elements;
};

const allText = (element) =>
  [element.textContent || "", ...element.descendants().map((child) => child.textContent || "")]
    .join(" ")
    .replace(/\s+/g, " ")
    .trim();

const homePayload = (armed) => ({
  app: "OffGrid Phone",
  connected: true,
  controls_enabled: true,
  message: "Home is ready.",
  updated_at: 1_800_000_000,
  devices: [{ name: "cabin", points: [] }],
  controls: [],
  house: { armed, label: armed ? "Armed" : "Disarmed" },
  dashboard: {
    default: ["battery", "water", "indoor_temp", "armed"],
    catalog: CATALOG,
    widgets: {
      battery: { id: "battery", label: "Battery", kind: "reading", available: true, value: 88, unit: "%", display: "88%" },
      water: { id: "water", label: "Water", kind: "reading", available: true, value: 42, unit: "gal", display: "42 gal" },
      indoor_temp: { id: "indoor_temp", label: "Indoor temp", kind: "reading", available: true, value: 68.5, unit: "°F", display: "68.5 °F" },
      armed: { id: "armed", label: "Armed state", kind: "armed", available: true, value: armed, unit: "", display: armed ? "Armed" : "Disarmed" },
      propane: { id: "propane", label: "Propane", kind: "reading", available: true, value: 54, unit: "%", display: "54%" },
      humidity: { id: "humidity", label: "Indoor humidity", kind: "reading", available: false, value: null, unit: "", display: "—" },
      outdoor_temp: { id: "outdoor_temp", label: "Outdoor temp", kind: "reading", available: false, value: null, unit: "", display: "—" },
      solar: { id: "solar", label: "Solar power", kind: "reading", available: false, value: null, unit: "", display: "—" },
      power: { id: "power", label: "House power", kind: "reading", available: false, value: null, unit: "", display: "—" },
      generator: { id: "generator", label: "Generator", kind: "state", available: false, value: null, unit: "", display: "—" }
    }
  }
});

const boot = (stored = {}, bootOptions = {}) => {
  const elements = parseElements();
  const storage = new Map(Object.entries(stored));
  const requests = [];
  let armed = false;

  const document = {
    hidden: false,
    activeElement: null,
    body: makeElement("body"),
    listeners: new Map(),
    getElementById: (id) => elements.get(id) || null,
    createElement: (tag) => {
      const element = makeElement(tag);
      element.ownerDocument = document;
      return element;
    },
    addEventListener: (type, callback) => {
      if (!document.listeners.has(type)) document.listeners.set(type, []);
      document.listeners.get(type).push(callback);
    }
  };
  document.body.ownerDocument = document;
  elements.forEach((element) => {
    element.ownerDocument = document;
  });

  const windowListeners = new Map();
  const intervals = [];
  const navigator = { vibrate: () => true };
  const window = {
    isSecureContext: false,
    navigator,
    localStorage: {
      getItem: (key) => (storage.has(key) ? storage.get(key) : null),
      setItem: (key, value) => storage.set(key, String(value)),
      removeItem: (key) => storage.delete(key)
    },
    addEventListener: (type, callback) => {
      if (!windowListeners.has(type)) windowListeners.set(type, []);
      windowListeners.get(type).push(callback);
    },
    setInterval: (callback, ms) => {
      intervals.push({ callback, ms });
      return intervals.length;
    },
    matchMedia: () => ({ matches: false })
  };

  const fetchMock = async (url, options = {}) => {
    const method = (options.method || "GET").toUpperCase();
    const body = options.body ? JSON.parse(options.body) : null;
    requests.push({ url, method, body });
    if (url === "/phone/api/home") {
      return { status: 200, ok: true, json: async () => homePayload(armed) };
    }
    if (url === "/phone/api/scout") {
      const assets = bootOptions.scoutAsset ? [bootOptions.scoutAsset] : [];
      return {
        status: 200,
        ok: true,
        json: async () => ({ ok: true, available: assets.length > 0, assets })
      };
    }
    if (url === "/phone/api/remote") {
      return { status: 401, ok: false, json: async () => ({ error: { message: "pair" } }) };
    }
    if (url === "/phone/api/armed" && method === "POST") {
      armed = Boolean(body && body.armed);
      return {
        status: 200,
        ok: true,
        json: async () => ({
          ok: true,
          armed,
          label: armed ? "Armed" : "Disarmed",
          changed_at: "2027-01-01T00:00:00Z",
          changed_by: "phone"
        })
      };
    }
    return { status: 404, ok: false, json: async () => ({ error: { message: "not found" } }) };
  };

  const context = vm.createContext({
    window,
    document,
    navigator,
    fetch: fetchMock,
    console,
    setImmediate
  });
  vm.runInContext(script, context, { filename: "phone.js" });
  return { elements, document, storage, requests, window };
};

const idsOf = (dashboard) => dashboard.children.map((tile) => tile.dataset.widget);
const tileFor = (dashboard, id) =>
  dashboard.children.find((tile) => tile.dataset.widget === id) || null;

const first = boot();
await settle();
const { elements, storage, requests } = first;
const dashboard = elements.get("dashboard");
const dashboardSection = elements.get("dashboard-section");
const tray = elements.get("widget-tray");
const trayList = elements.get("tray-list");
const customize = elements.get("customize-toggle");

assert.equal(dashboardSection.hidden, false, "dashboard should show after load");
assert.deepEqual(idsOf(dashboard), ["battery", "water", "indoor_temp", "armed"]);
assert.equal(customize.textContent, "Customize");
assert.equal(tray.hidden, true);
assert.equal(customize.getAttribute("aria-pressed"), "false");
assert.match(allText(tileFor(dashboard, "battery")), /88%/);
assert.match(allText(tileFor(dashboard, "water")), /42 gal/);
assert.match(allText(tileFor(dashboard, "indoor_temp")), /68\.5 °F/);
assert.match(allText(tileFor(dashboard, "armed")), /Disarmed/);
for (const tile of dashboard.children) {
  assert.ok(!/warmth/i.test(allText(tile)), "no merged warmth number is allowed");
}

// Customize mode opens the tray and hides the live armed toggle.
customize.click();
assert.equal(customize.textContent, "Done");
assert.equal(customize.getAttribute("aria-pressed"), "true");
assert.equal(tray.hidden, false);
assert.equal(tileFor(dashboard, "armed").querySelector("#armed-toggle"), null);
assert.ok(tileFor(dashboard, "battery").querySelector('[data-action="earlier"]'));
assert.ok(trayList.querySelector('[data-add-widget="propane"]'));

// Add propane from the tray.
trayList.querySelector('[data-add-widget="propane"]').click();
assert.deepEqual(idsOf(dashboard), ["battery", "water", "indoor_temp", "armed", "propane"]);
assert.match(allText(tileFor(dashboard, "propane")), /54%/);
assert.deepEqual(JSON.parse(storage.get(LAYOUT_KEY)), [
  "battery",
  "water",
  "indoor_temp",
  "armed",
  "propane"
]);
assert.equal(trayList.querySelector('[data-add-widget="propane"]'), null);

// Move propane earlier and remove water.
tileFor(dashboard, "propane").querySelector('[data-action="earlier"]').click();
assert.deepEqual(idsOf(dashboard), ["battery", "water", "indoor_temp", "propane", "armed"]);
tileFor(dashboard, "water").querySelector('[data-action="remove"]').click();
assert.deepEqual(idsOf(dashboard), ["battery", "indoor_temp", "propane", "armed"]);
assert.ok(trayList.querySelector('[data-add-widget="water"]'));
assert.deepEqual(JSON.parse(storage.get(LAYOUT_KEY)), [
  "battery",
  "indoor_temp",
  "propane",
  "armed"
]);

// Finish editing: tray closes, armed toggle returns, layout stays custom.
customize.click();
assert.equal(customize.textContent, "Customize");
assert.equal(customize.getAttribute("aria-pressed"), "false");
assert.equal(tray.hidden, true);
assert.ok(tileFor(dashboard, "armed").querySelector("#armed-toggle"));
assert.deepEqual(idsOf(dashboard), ["battery", "indoor_temp", "propane", "armed"]);
assert.match(allText(tileFor(dashboard, "indoor_temp")), /68\.5 °F/);
assert.match(allText(tileFor(dashboard, "propane")), /54%/);

// Arm and disarm through the shared phone API.
tileFor(dashboard, "armed").querySelector("#armed-toggle").click();
await settle();
assert.match(allText(tileFor(dashboard, "armed")), /Armed/);
assert.equal(
  tileFor(dashboard, "armed").querySelector("#armed-toggle").textContent,
  "Disarm house"
);
assert.equal(
  tileFor(dashboard, "armed").querySelector("#armed-toggle").getAttribute("aria-pressed"),
  "true"
);
const armedRequests = requests.filter((entry) => entry.url === "/phone/api/armed");
assert.equal(armedRequests.length, 1);
assert.deepEqual(armedRequests[0].body, { armed: true });
assert.equal(elements.get("error").hidden, true);

tileFor(dashboard, "armed").querySelector("#armed-toggle").click();
await settle();
assert.match(allText(tileFor(dashboard, "armed")), /Disarmed/);
const allArmedRequests = requests.filter((entry) => entry.url === "/phone/api/armed");
assert.equal(allArmedRequests.length, 2);
assert.deepEqual(allArmedRequests[1].body, { armed: false });

// Reload keeps the owner-arranged layout.
const stored = Object.fromEntries(storage);
const second = boot(stored);
await settle();
assert.deepEqual(idsOf(second.elements.get("dashboard")), [
  "battery",
  "indoor_temp",
  "propane",
  "armed"
]);
assert.equal(second.elements.get("widget-tray").hidden, true);
assert.equal(second.elements.get("customize-toggle").textContent, "Customize");

// Scout art attaches when present and hides itself on an image error.
const scoutBoot = boot({}, {
  scoutAsset: {
    name: "scout-happy.svg",
    url: "/phone/scout/scout-happy.svg",
    alt: "Scout companion"
  }
});
await settle();
const scoutVisual = scoutBoot.elements.get("scout-visual");
const scoutImage = scoutBoot.elements.get("scout-image");
assert.equal(scoutBoot.elements.get("scout-card").hidden, false);
assert.equal(scoutVisual.hidden, false);
assert.equal(scoutImage.src, "/phone/scout/scout-happy.svg");
assert.equal(scoutImage.alt, "Scout companion");
(scoutImage.listeners.get("error") || []).forEach((callback) => callback({}));
assert.equal(scoutVisual.hidden, true);
assert.equal(scoutImage.src, "");

console.log("PHONE_DASHBOARD_OK");
