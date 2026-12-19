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
const navHome = makeElement("button");
navHome.className = "nav-button";
navHome.dataset.view = "home";
const navLearn = makeElement("button");
navLearn.className = "nav-button";
navLearn.dataset.view = "learn";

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

const learningData = {
  ok: true,
  profile: { goals: ["electrical"], style: "mixed", experience: "beginner", preferences: { session_minutes: 20 } },
  progress: { xp: 20, level: 1, streak_days: 1, due_count: 0, topics: {} },
  plan: [{ id: "electrical-safety", title: "Your first safe program", domain: "electrical", domain_name: "Electrical" }],
  personality: {
    style: "mixed",
    experience: "beginner",
    preferred_games: ["match"],
    traits: ["Calm and clear"],
    correct_games: 1,
    wrong_games: 0,
  },
  recommendation: {
    topic_id: "electrical-safety",
    title: "Your first safe program",
    reason: "Fits your goal: electrical.",
    template_id: "review-remix",
    template_title: "Review remix",
    template_summary: "Refresh weak spots.",
    games: ["sort", "match"],
    minutes: 8,
  },
  game_templates: [{ id: "review-remix", title: "Review remix", summary: "Refresh weak spots." }],
};
let savedChatHistory = [
  { role: "user", content: "Saved question", at: "2026-01-01T00:00:00Z" },
  { role: "assistant", content: "Saved reply", at: "2026-01-01T01:00:00Z" },
];
const chatPosts = [];
const chatClearCalls = [];
const learningDeletePosts = [];
const practicePosts = [];
const startPosts = [];
let chatHold = false;
let chatReply = "local test reply";
const chatReleases = [];
const startedLesson = {
  ok: true,
  lesson_id: "lesson-start",
  title: "Started game lesson",
  game_template: "review-remix",
  game_title: "Review remix",
  source_kind: "offline-fallback",
  domain: "electrical",
  estimated_minutes: 6,
  level: 1,
  hook: "Start safe.",
  story: "A short safe story.",
  objectives: ["Check the power."],
  safety: ["Keep water away."],
  steps: [
    { id: "step-1", type: "match", prompt: "Match the safe steps.", pairs: [{ left: "Check", right: "Power is off" }, { left: "Test", right: "Meter reads zero" }], xp: 10 },
  ],
  final_challenge: { id: "final", type: "teach_back", prompt: "Explain the safe check.", rubric: ["Clear"] },
  reward: { xp: 30, badge: "Safe start" },
  progress: { xp: 50, level: 1, streak_days: 1, due_count: 0, topics: {} },
};
const practiceLesson = {
  ok: true,
  lesson_id: "practice-test",
  title: "Game drill: Your first safe program",
  game_template: "practice-drill",
  game_title: "Mixed game drill",
  practice: true,
  source_kind: "practice-drill",
  domain: "electrical",
  estimated_minutes: 6,
  level: 1,
  hook: "Warm up.",
  story: "Quick games for safe habits.",
  objectives: ["Match and sort."],
  safety: ["Keep water away."],
  steps: [
    { id: "step-1", type: "match", prompt: "Match drill clues.", pairs: [{ left: "Check", right: "Power is off" }, { left: "Test", right: "Meter reads zero" }], xp: 10 },
  ],
  final_challenge: { id: "final", type: "teach_back", prompt: "Explain the safe check.", rubric: ["Clear"] },
  reward: { xp: 40, badge: "Game drill" },
  progress: { xp: 60, level: 1, streak_days: 1, due_count: 0, topics: {} },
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
  } else if (url === "/api/learning") {
    data = JSON.parse(JSON.stringify(learningData));
  } else if (url === "/api/chat/history") {
    data = { ok: true, messages: savedChatHistory.slice() };
  } else if (url === "/api/chat/clear") {
    chatClearCalls.push(body);
    const cleared = savedChatHistory.length;
    savedChatHistory = [];
    data = { ok: true, cleared };
  } else if (url === "/api/learning/start") {
    startPosts.push(body);
    data = JSON.parse(JSON.stringify(startedLesson));
  } else if (url === "/api/learning/delete") {
    learningDeletePosts.push(body);
    const cleared = savedChatHistory.length;
    savedChatHistory = [];
    data = { ok: true, deleted: true, chat_history_cleared: cleared, profile: {}, progress: {} };
  } else if (url === "/api/learning/practice") {
    practicePosts.push(body);
    data = JSON.parse(JSON.stringify(practiceLesson));
  } else if (url === "/api/model/chat") {
    chatPosts.push(body);
    if (chatHold) {
      await new Promise((resolve) => chatReleases.push(resolve));
    }
    data = {
      ok: true,
      content: chatReply,
      source: "local test",
      personality: { ...learningData.personality, correct_games: 2, wrong_games: 1 },
    };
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

// Home recommendation, saved chat, and weak-spot practice flows.
await trigger(navHome, "click");
const nextCard = document.getElementById("home-next-game-card");
assert.equal(nextCard.hidden, false);
assert.equal(document.getElementById("home-next-game-title").textContent, "Your first safe program");
assert.equal(document.getElementById("home-next-game-reason").textContent, "Fits your goal: electrical.");
assert.equal(document.getElementById("home-next-game-template").textContent, "Template: Review remix");
assert.equal(document.getElementById("home-next-game-games").textContent, "Games: sort, match");
assert.match(document.getElementById("chat-personality-summary").textContent, /game results: 1 correct, 0 missed/);
const savedBox = document.getElementById("chat-messages");
const chatText = (box) => box.children.map((node) => node.children.map((child) => child.textContent).join(" "));
assert.equal(savedBox.children.length, 2);
assert.match(chatText(savedBox)[0], /Saved question/);
assert.match(chatText(savedBox)[1], /Saved reply/);
assert.ok(savedBox.children[0].children.some((node) => node.className === "chat-meta" && node.textContent));

const startButton = document.getElementById("home-start-game");
await trigger(startButton, "click");
assert.equal(startPosts.length, 1);
assert.equal(startPosts[0].topic_id, "electrical-safety");
assert.equal(startPosts[0].game_template, "review-remix");
assert.equal(document.getElementById("lesson-title").textContent, "Started game lesson");
assert.equal(document.getElementById("lesson-game").textContent, "Game: Review remix");
assert.equal(document.getElementById("lesson-view").hidden, false);
assert.equal(startButton.disabled, false);

const practiceButton = document.getElementById("home-practice-weak");
await trigger(practiceButton, "click");
assert.equal(practicePosts.length, 1);
assert.deepEqual(practicePosts[0], {});
assert.equal(document.getElementById("lesson-title").textContent, "Game drill: Your first safe program");
assert.equal(document.getElementById("lesson-game").textContent, "Game: Mixed game drill");
assert.equal(document.getElementById("lesson-view").hidden, false);
assert.equal(practiceButton.disabled, false);
const progressLine = document.getElementById("lesson-input").children.find(
  (node) => String(node.className || "").split(/\s+/).includes("game-progress")
);
assert.ok(progressLine);
assert.equal(progressLine.textContent, "Matched 0 of 2");
const learnPractice = document.getElementById("learn-practice-weak");
await trigger(learnPractice, "click");
assert.equal(practicePosts.length, 2);
assert.equal(learnPractice.disabled, false);

await trigger(navHome, "click");
const clearButton = document.getElementById("home-chat-clear");
await trigger(clearButton, "click");
assert.equal(chatClearCalls.length, 1);
assert.deepEqual(chatClearCalls[0], {});
assert.equal(document.getElementById("chat-messages").children.length, 1);

const homeChatInput = document.getElementById("home-chat-input");
const homeChatForm = document.getElementById("home-chat-form");
chatHold = true;
chatReply = "Held reply";
homeChatInput.value = "Hello while busy";
const pendingSend = homeChatForm.dispatch("submit", { target: homeChatForm });
await settle(6);
assert.equal(chatPosts.length, 1);
assert.equal(chatPosts[0].save_history, true);
assert.equal(chatPosts[0].messages[chatPosts[0].messages.length - 1].content, "Hello while busy");
await trigger(clearButton, "click");
assert.equal(chatClearCalls.length, 1);
assert.match(document.getElementById("home-chat-error").textContent, /Wait for the current reply/);
assert.equal(document.getElementById("chat-messages").children.length, 1);
await trigger(navLearn, "click");
await trigger(document.getElementById("learn-delete"), "click");
assert.equal(learningDeletePosts.length, 0);
assert.match(document.getElementById("lesson-error").textContent, /Wait for the current chat reply/);
await trigger(navHome, "click");
chatHold = false;
while (chatReleases.length) chatReleases.shift()();
await pendingSend;
await settle(6);
assert.equal(document.getElementById("home-chat-error").textContent, "");
assert.equal(document.getElementById("chat-messages").children.length, 2);
assert.match(chatText(document.getElementById("chat-messages"))[1], /Held reply/);
assert.equal(document.getElementById("home-chat-send").disabled, false);

await trigger(clearButton, "click");
assert.equal(chatClearCalls.length, 2);
assert.equal(document.getElementById("chat-messages").children.length, 1);

console.log("CONTROL_FIELD_COMMANDS_OK");
