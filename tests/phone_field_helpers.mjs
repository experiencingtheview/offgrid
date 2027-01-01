/* Shared fake browser harness for the offline phone Field page tests. */
import vm from "node:vm";

export const FIELD_ASSET_VERSION_TOKEN = "__OFFGRID_FIELD_ASSET_VERSION__";
export const FIELD_CACHE_NAME_TOKEN = "__OFFGRID_FIELD_CACHE_NAME__";
export const TEST_FIELD_ASSET_VERSION = "test-version.1";
export const TEST_FIELD_CACHE_NAME = "test-offgrid-phone-cache";

export class ClassList {
  constructor() {
    this.values = new Set();
  }
  add(value) {
    this.values.add(value);
  }
  remove(value) {
    this.values.delete(value);
  }
  toggle(value, force) {
    if (force === undefined) {
      if (this.values.has(value)) {
        this.values.delete(value);
        return false;
      }
      this.values.add(value);
      return true;
    }
    if (force) this.values.add(value);
    else this.values.delete(value);
    return Boolean(force);
  }
  contains(value) {
    return this.values.has(value);
  }
}

export class Element {
  constructor(tag) {
    this.tagName = String(tag || "div").toUpperCase();
    this.children = [];
    this.listeners = {};
    this.attributes = {};
    this.dataset = {};
    this.classList = new ClassList();
    this.hidden = false;
    this.disabled = false;
    this.checked = false;
    this.value = "";
    this.className = "";
    this._text = "";
  }
  set textContent(value) {
    this._text = String(value === null || value === undefined ? "" : value);
    this.children = [];
  }
  get textContent() {
    return this._text + this.children.map((child) => child.textContent).join("");
  }
  appendChild(child) {
    this.children.push(child);
    return child;
  }
  replaceChildren(...children) {
    this.children = [];
    this._text = "";
    children.forEach((child) => this.appendChild(child));
  }
  setAttribute(name, value) {
    this.attributes[name] = String(value);
    if (name === "hidden") this.hidden = true;
  }
  removeAttribute(name) {
    delete this.attributes[name];
    if (name === "hidden") this.hidden = false;
  }
  getAttribute(name) {
    return Object.prototype.hasOwnProperty.call(this.attributes, name)
      ? this.attributes[name]
      : null;
  }
  addEventListener(name, handler) {
    if (!this.listeners[name]) this.listeners[name] = [];
    this.listeners[name].push(handler);
  }
  dispatch(name) {
    (this.listeners[name] || []).forEach((handler) =>
      handler({ preventDefault() {}, target: this })
    );
  }
  querySelectorAll() {
    return [];
  }
  scrollIntoView() {}
  focus() {}
}

export const wait = () => new Promise((resolve) => setTimeout(resolve, 0));

export function renderFieldSource(
  source,
  { version = TEST_FIELD_ASSET_VERSION, cache = TEST_FIELD_CACHE_NAME } = {}
) {
  return String(source)
    .replaceAll(FIELD_ASSET_VERSION_TOKEN, version)
    .replaceAll(FIELD_CACHE_NAME_TOKEN, cache);
}

export function createPhoneFieldPage({
  source,
  storage = new Map(),
  fetchImpl,
  version = TEST_FIELD_ASSET_VERSION,
  cache = TEST_FIELD_CACHE_NAME,
} = {}) {
  if (typeof fetchImpl !== "function") {
    throw new TypeError("createPhoneFieldPage needs a fetchImpl function");
  }
  const elements = new Map();
  const byId = (id) => {
    if (!elements.has(id)) elements.set(id, new Element("div"));
    return elements.get(id);
  };
  const document = {
    body: new Element("body"),
    documentElement: { lang: "en" },
    hidden: false,
    getElementById: byId,
    createElement: (tag) => new Element(tag),
    addEventListener() {},
  };
  const localStorage = {
    getItem: (key) => (storage.has(key) ? storage.get(key) : null),
    setItem: (key, value) => {
      storage.set(key, String(value));
    },
    removeItem: (key) => {
      storage.delete(key);
    },
  };
  const navigator = { standalone: false, language: "en" };
  const window = {
    localStorage,
    navigator,
    isSecureContext: false,
    location: { reload() {} },
    matchMedia: () => ({ matches: false }),
    addEventListener() {},
  };
  const context = vm.createContext({
    window,
    document,
    navigator,
    localStorage,
    fetch: fetchImpl,
    console,
    setTimeout,
    clearTimeout,
  });
  vm.runInContext(renderFieldSource(source, { version, cache }), context, {
    filename: "field.js",
  });
  const list = byId("field-list");
  return {
    byId,
    document,
    window,
    navigator,
    storage,
    list,
    buttonCount: () =>
      list.children.filter((child) => child.tagName === "BUTTON").length,
    /** Wait for the page load and click handlers to settle. */
    ready: async () => {
      for (let index = 0; index < 4; index += 1) await wait();
    },
  };
}
