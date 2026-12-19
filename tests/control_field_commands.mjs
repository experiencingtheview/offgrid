import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const source = process.argv[2]
  ? readFileSync(process.argv[2], "utf8")
  : readFileSync(new URL("../offgrid/web/control/control.js", import.meta.url), "utf8");

const settle = async (count = 6) => {
  for (let index = 0; index < count; index += 1) {
    await new Promise((resolve) => setImmediate(resolve));
  }
};

const all = [];
const byId = new Map();
let audioCreated = 0;

const makeElement = (tag = "div", id = "") => {
  const element = {
    nodeType: 1,
    tagName: tag.toUpperCase(),
    id: id || "",
    children: [],
    options: [],
    selectedOptions: [],
    attributes: new Map(),
    listeners: new Map(),
    dataset: {},
    className: "",
    textContent: "",
    value: "",
    checked: false,
    disabled: false,
    hidden: false,
    style: {},
    parentNode: null,
  };
  element.classList = {
    toggle(name, force) {
      const names = new Set(element.className.split(/\s+/).filter(Boolean));
      const add = force === undefined ? !names.has(name) : Boolean(force);
      if (add) names.add(name);
      else names.delete(name);
      element.className = [...names].join(" ");
      return add;
    },
    add(name) {
      this.toggle(name, true);
    },
    remove(name) {
      this.toggle(name, false);
    },
    contains(name) {
      return element.className.split(/\s+/).includes(name);
    },
  };
  Object.defineProperty(element, "firstChild", {
    get() {
      return element.children[0] || null;
    },
  });
  element.appendChild = (child) => {
    element.children.push(child);
    if (child) child.parentNode = element;
    if (element.tagName === "SELECT" && child && child.tagName === "OPTION") element.options.push(child);
    return child;
  };
  element.removeChild = (child) => {
    const index = element.children.indexOf(child);
    if (index >= 0) element.children.splice(index, 1);
    return child;
  };
  element.setAttribute = (name, value) => {
    element.attributes.set(name, String(value));
    if (name === "id") element.id = String(value);
    if (name === "class") element.className = String(value);
    if (name === "hidden") element.hidden = true;
  };
  element.getAttribute = (name) =>
    element.attributes.has(name) ? element.attributes.get(name) : null;
  element.removeAttribute = (name) => {
    element.attributes.delete(name);
    if (name === "hidden") element.hidden = false;
  };
  element.addEventListener = (type, callback) => {
    if (!element.listeners.has(type)) element.listeners.set(type, []);
    element.listeners.get(type).push(callback);
  };
  element.dispatch = async (type, event = {}) => {
    const payload = { target: element, preventDefault() {}, ...event };
    for (const callback of element.listeners.get(type) || []) {
      const result = callback(payload);
      if (result && typeof result.then === "function") await result;
    }
  };
  element.querySelector = (selector) => {
    if (selector.includes("button")) {
      if (!element._submitButton) {
        element._submitButton = makeElement("button");
        element._submitButton.textContent = "Run command";
      }
      return element._submitButton;
    }
    return null;
  };
  element.scrollIntoView = () => {};
  element.focus = () => {};
  if (id) byId.set(id, element);
  all.push(element);
  return element;
};

const document = {
  readyState: "complete",
  body: makeElement("body"),
  activeElement: null,
  listeners: new Map(),
  getElementById(id) {
    return byId.get(id) || makeElement("div", id);
  },
  createElement(tag) {
    return makeElement(tag);
  },
  createTextNode(text) {
    return { nodeType: 3, textContent: String(text) };
  },
  addEventListener(type, callback) {
    if (!this.listeners.has(type)) this.listeners.set(type, []);
    this.listeners.get(type).push(callback);
  },
  querySelector() {
    return null;
  },
  querySelectorAll(selector) {
    if (selector.startsWith(".")) {
      const className = selector.slice(1);
      return all.filter((element) => element.className.split(/\s+/).includes(className));
    }
    return [];
  },
};

const navField = makeElement("button");
navField.className = "nav-button";
navField.dataset.view = "field";

const makeSelect = (id, values, selected) => {
  const select = makeElement("select", id);
  values.forEach((value) => {
    const option = makeElement("option");
    option.value = value;
    option.textContent = value + " minutes";
    select.appendChild(option);
  });
  select.value = selected;
  return select;
};
makeSelect("onboard-session-minutes", ["10", "15", "25", "45"], "15");
const experienceSelect = makeElement("select", "onboard-experience");
experienceSelect.value = "beginner";
const styleSelect = makeElement("select", "onboard-style");
styleSelect.value = "mixed";

const fieldData = {
  ok: true,
  disclaimer: "Offline field guidance only.",
  speech: { available: false, backend: "unconfigured", detail: "local speech is not configured" },
  power: { heavy_jobs_paused: false },
  cards: [
    { id: "first_aid", title: "First aid", intro: "First aid intro", steps: ["Help", "Call", "Check"], do_not: ["Move badly hurt people", "Give food to a drowsy person"], text: "FIRST AID\n\nSteps:\n1. Help" },
    { id: "water", title: "Water", intro: "Water intro", step_count: 2, do_not_count: 1, text: "WATER\n\nSteps:\n1. Boil" },
    { id: "fire", title: "Fire", intro: "Fire intro", step_count: 2, do_not_count: 1, text: "FIRE\n\nSteps:\n1. Leave" },
    { id: "power", title: "Power", intro: "Power intro", step_count: 2, do_not_count: 1, text: "POWER\n\nSteps:\n1. Stop" },
  ],
  checklists: [
    {
      id: "before_work",
      title: "Before field work",
      summary: "A short check",
      text: "BEFORE FIELD WORK\n\n1. Tell someone",
      steps: ["Tell someone", "Check weather"],
      stop_conditions: ["Storm"],
      links: [],
    },
    {
      id: "water",
      title: "Water checklist",
      summary: "Safe water steps",
      step_count: 2,
      text: "WATER CHECKLIST\n\n1. Boil water",
      stop_conditions: ["Cloudy water"],
      links: [],
    },
  ],
};

const onboardingPosts = [];
const onboardingData = {
  first_run: true,
  measured: {
    os: "Windows",
    platform: "Windows",
    arch: "AMD64",
    cpu_count: 4,
    cpu_model: "Test CPU",
    ram_gb: 8,
    disk_free_gb: 20,
    vram_gb: 0,
    gpus: [],
    workspace: "C:\\test-workspace",
  },
  profile: {
    completed: true,
    limits: {
      ram_limit_gb: 4,
      disk_limit_gb: 10,
      cpu_threads: 2,
      vram_limit_gb: 0,
      allow_gpu: false,
      model_gb_max: 2,
      on_demand_model: true,
    },
    preferences: { session_minutes: 20, experience: "beginner", style: "mixed" },
  },
  questions: [],
  learning_questions: [{ id: "session_minutes", default: 15 }],
  topics: [],
  learning: { topics: [] },
};

const speechCalls = [];
let speechHold = false;
const speechReleases = [];
let speechResponse = {
  ok: false,
  available: false,
  detail: "local speech is not configured",
  reason: "local speech is not configured",
  audio_base64: "",
  segments: [],
};

const fetch = async (url, options = {}) => {
  const method = (options.method || "GET").toUpperCase();
  const body = options.body ? JSON.parse(options.body) : null;
  let data = {};
  if (url === "/api/onboarding") {
    if (method === "POST") {
      onboardingPosts.push(body);
      data = { ok: true, first_run: false, profile: onboardingData.profile };
    } else {
      data = onboardingData;
    }
  } else if (url === "/api/overview") {
    data = { profile: {}, system: { measured: {} }, runtime: {}, learning: {}, security_summary: {} };
  } else if (url === "/api/model") data = { state: "stopped", models: [] };
  else if (url === "/api/field-mode") data = fieldData;
  else if (url === "/api/field-mode/voice") {
    const text = String((body && body.text) || "").trim().toLowerCase();
    const intents = {
      next: "next",
      previous: "previous",
      repeat: "repeat",
      stop: "stop",
      emergency: "emergency",
      water: "water",
      fire: "fire",
      "first aid": "first_aid",
      power: "power",
    };
    const intent = intents[text] || "unknown";
    const target = ["water", "fire", "power", "first_aid"].includes(intent) ? intent : null;
    data = { ok: true, intent, target, known: intent !== "unknown", raw: text };
  } else if (url === "/api/field-mode/speech") {
    speechCalls.push(body);
    if (speechHold) {
      await new Promise((resolve) => speechReleases.push(resolve));
    }
    data = speechResponse;
  }
  return {
    ok: true,
    status: 200,
    headers: { get: () => "application/json" },
    json: async () => data,
    text: async () => JSON.stringify(data),
  };
};

class FakeAudio {
  constructor(url) {
    audioCreated += 1;
    this.url = url;
    this.listeners = new Map();
  }
  addEventListener(type, callback) {
    this.listeners.set(type, callback);
  }
  play() {
    return Promise.resolve();
  }
  pause() {}
}

const window = {
  setTimeout: () => 0,
  clearTimeout: () => {},
  atob: (value) => Buffer.from(String(value), "base64").toString("binary"),
  confirm: () => true,
  addEventListener: () => {},
};

vm.runInNewContext(source, {
  document,
  window,
  fetch,
  console,
  AbortController,
  Uint8Array,
  Blob: class {},
  URL: { createObjectURL: () => "blob:test", revokeObjectURL: () => {} },
  Audio: FakeAudio,
});
await settle(10);

const trigger = async (element, type, event) => {
  await element.dispatch(type, event);
  await settle(6);
};

const sessionSelect = document.getElementById("onboard-session-minutes");
assert.equal(sessionSelect.value, "20");
assert.deepEqual(sessionSelect.options.map((option) => option.value), ["10", "15", "25", "45", "20"]);
const onboardingForm = document.getElementById("onboarding-form");
await trigger(onboardingForm, "submit", { target: onboardingForm });
assert.equal(onboardingPosts.length, 1);
assert.equal(onboardingPosts[0].preferences.session_minutes, 20);
assert.equal(onboardingPosts[0].confirm, true);
assert.equal(document.getElementById("onboarding-error").textContent, "");
assert.equal(document.getElementById("onboarding-overlay").hidden, true);

await trigger(navField, "click");
const cardsBox = document.getElementById("field-cards");
const checklistsBox = document.getElementById("field-checklists");
assert.equal(cardsBox.children.length, 4);
assert.equal(checklistsBox.children.length, 2);
assert.equal(cardsBox.children[0].children[2].textContent, "3 steps · 2 warnings");
assert.equal(cardsBox.children[1].children[2].textContent, "2 steps · 1 warnings");
assert.equal(checklistsBox.children[0].children[0].children[1].textContent, "A short check · 2 checks");
assert.equal(checklistsBox.children[1].children[0].children[1].textContent, "Safe water steps · 2 checks");

const input = document.getElementById("field-command-input");
const form = document.getElementById("field-command-form");
const runCommand = async (text) => {
  input.value = text;
  speechCalls.length = 0;
  await trigger(form, "submit");
  return {
    speech: speechCalls.slice(),
    title: document.getElementById("field-card-title").textContent,
    intro: document.getElementById("field-card-intro").textContent,
    text: document.getElementById("field-card-text").textContent,
    note: document.getElementById("field-command-note").textContent,
    detailHidden: document.getElementById("field-card-detail").hidden,
  };
};

let result = await runCommand("repeat");
assert.deepEqual(result.speech, [{ card_id: "first_aid" }]);
assert.equal(result.title, "First aid");
assert.equal(result.note, "Repeating the current emergency card.");

result = await runCommand("next");
assert.deepEqual(result.speech, [{ card_id: "water" }]);
assert.equal(result.title, "Water");
result = await runCommand("next");
assert.equal(result.title, "Fire");
result = await runCommand("next");
assert.equal(result.title, "Power");
result = await runCommand("next");
assert.deepEqual(result.speech, [{ checklist_id: "before_work" }]);
assert.equal(result.title, "Before field work");
assert.match(result.intro, /^Checklist · /);
assert.match(result.text, /BEFORE FIELD WORK/);
assert.equal(result.detailHidden, false);
assert.equal(checklistsBox.children[0].getAttribute("aria-current"), "true");
assert.equal(checklistsBox.children[0].classList.contains("field-item-selected"), true);
assert.equal(checklistsBox.children[1].getAttribute("aria-current"), "false");
assert.equal(cardsBox.children.every((button) => button.getAttribute("aria-pressed") === "false"), true);

result = await runCommand("next");
assert.deepEqual(result.speech, [{ checklist_id: "water" }]);
assert.equal(result.title, "Water checklist");
assert.equal(checklistsBox.children[1].getAttribute("aria-current"), "true");
assert.equal(checklistsBox.children[0].getAttribute("aria-current"), "false");

result = await runCommand("repeat");
assert.deepEqual(result.speech, [{ checklist_id: "water" }]);
assert.equal(result.title, "Water checklist");
assert.equal(result.note, "Repeating the current checklist.");

result = await runCommand("previous");
assert.deepEqual(result.speech, [{ checklist_id: "before_work" }]);
assert.equal(result.title, "Before field work");

result = await runCommand("previous");
assert.deepEqual(result.speech, [{ card_id: "power" }]);
assert.equal(result.title, "Power");
assert.equal(checklistsBox.children.every((node) => node.getAttribute("aria-current") === "false"), true);
assert.equal(cardsBox.children[3].getAttribute("aria-pressed"), "true");

result = await runCommand("next");
assert.deepEqual(result.speech, [{ checklist_id: "before_work" }]);
result = await runCommand("next");
assert.deepEqual(result.speech, [{ checklist_id: "water" }]);
result = await runCommand("next");
assert.deepEqual(result.speech, [{ card_id: "first_aid" }]);
assert.equal(result.title, "First aid");

const stopButton = document.getElementById("field-stop-audio");
result = await runCommand("stop");
assert.equal(result.speech.length, 0);
assert.equal(result.note, "Audio stopped.");

speechResponse = {
  ok: true,
  available: true,
  mime: "audio/wav",
  audio_base64: "UklGRg==",
  segments: [{ index: 0, audio_base64: "UklGRg==", mime: "audio/wav" }],
};
speechHold = true;
speechCalls.length = 0;
input.value = "next";
const pendingCommand = form.dispatch("submit");
await settle(6);
assert.deepEqual(speechCalls, [{ card_id: "water" }]);
await trigger(stopButton, "click");
speechHold = false;
while (speechReleases.length) speechReleases.shift()();
await pendingCommand;
await settle(10);
assert.equal(audioCreated, 0);
assert.equal(document.getElementById("field-card-title").textContent, "Water");
assert.equal(document.getElementById("field-speech-note").textContent, "Audio stopped.");

console.log("CONTROL_FIELD_COMMANDS_OK");
