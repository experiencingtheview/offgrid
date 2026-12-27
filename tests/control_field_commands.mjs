import assert from "node:assert/strict";
import { readFileSync, statSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const loadScripts = () => {
  const arg = process.argv[2];
  if (arg && !statSync(arg).isDirectory()) return readFileSync(arg, "utf8");
  const dir = arg || fileURLToPath(new URL("../offgrid/web/control/", import.meta.url));
  const indexPath = join(dir, "index.html");
  const html = readFileSync(indexPath, "utf8");
  const names = [...html.matchAll(/<script src="\.\/([^"]+\.js)" defer><\/script>/g)].map((match) => match[1]);
  assert.ok(names.length > 0, "index.html must load local control scripts");
  return names.map((name) => readFileSync(join(dirname(indexPath), name), "utf8")).join("\n;\n");
};

const source = loadScripts();

const settle = async (count = 6) => {
  for (let index = 0; index < count; index += 1) {
    await new Promise((resolve) => setImmediate(resolve));
  }
};

const all = [];
const byId = new Map();
const downloads = [];
const downloadPayloads = [];
let lastDownloadBlob = null;
let printCalls = 0;
let promptReply = null;
let audioCreated = 0;
let noteReadFails = false;
let noteConflict = false;
let fieldModeFails = false;
const confirmMessages = [];
let selectedTextarea = null;
const fallbackCopiedTexts = [];
let execCommandCalls = 0;
let execCommandResult = true;
let holdNextLocalCheck = false;
let releaseHeldLocalCheck = null;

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
  Object.defineProperty(element, "childNodes", {
    get() {
      return element.children;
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
  element.scrollIntoView = () => {
    element.scrollIntoViewCalls = (element.scrollIntoViewCalls || 0) + 1;
  };
  element.closest = (selector) => {
    const wanted = String(selector || "").toLowerCase().split(",").map((part) => part.trim());
    let node = element;
    while (node) {
      if (node.tagName && wanted.includes(String(node.tagName).toLowerCase())) return node;
      node = node.parentNode;
    }
    return null;
  };
  element.focus = () => {
    element.focusCalls = (element.focusCalls || 0) + 1;
  };
  element.select = () => { selectedTextarea = element; };
  element.remove = () => {
    if (element.parentNode && typeof element.parentNode.removeChild === "function") {
      element.parentNode.removeChild(element);
    }
  };
  element.click = () => {
    if (element.tagName === "A") {
      downloads.push(element.getAttribute("download") || "download");
      downloadPayloads.push({
        name: downloads[downloads.length - 1],
        text: lastDownloadBlob ? lastDownloadBlob.parts.join("") : "",
        type: lastDownloadBlob ? lastDownloadBlob.type : "",
      });
    }
    for (const callback of element.listeners.get("click") || []) {
      callback({ target: element, preventDefault() {} });
    }
  };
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
  createElementNS(namespace, tag) {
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
  execCommand(command) {
    execCommandCalls += 1;
    if (command === "copy" && selectedTextarea) {
      fallbackCopiedTexts.push(String(selectedTextarea.value || ""));
      return execCommandResult;
    }
    return false;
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
const navLibrary = makeElement("button");
navLibrary.className = "nav-button";
navLibrary.dataset.view = "library";
const navCoding = makeElement("button");
navCoding.className = "nav-button";
navCoding.dataset.view = "coding";
const navSystem = makeElement("button");
navSystem.className = "nav-button";
navSystem.dataset.view = "system";
const navSecurity = makeElement("button");
navSecurity.className = "nav-button";
navSecurity.dataset.view = "security";
const navHub = makeElement("button");
navHub.className = "nav-button";
navHub.dataset.view = "hub";
const navControl = makeElement("button");
navControl.className = "nav-button";
navControl.dataset.view = "control";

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
  freshness: { reviewed_at: "2026-12-01", static_reviewed_at: "2026-12-01", status: "current", stale: false, due_soon: false, age_days: 19, message: "Field guidance was last reviewed on 2026-12-01 (19 days ago)." },
  reviews: { reviewed_at: "", effective_reviewed_at: "2026-12-01", static_reviewed_at: "2026-12-01" },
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

const hubGuardEvents = Array.from({ length: 15 }, (_, index) => ({
  kind: index % 3 === 0 ? "paused" : "resumed",
  reason: "test event " + index,
  at: "2026-01-01T00:00:00Z",
}));
const hubData = {
  ok: true,
  studio_url: "",
  fleet: { peers: [] },
  devices: [],
  wall: {},
  guard: { last_event: hubGuardEvents[14], recent: hubGuardEvents },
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
  profile: { goals: ["electrical"], style: "mixed", experience: "beginner", preferences: { session_minutes: 20 }, custom_topics: [{ id: "custom-water", title: "Rainwater harvesting", description: "Catch and store rain", domain: "water" }] },
  progress: { xp: 20, level: 1, streak_days: 1, due_count: 0, topics: {} },
  plan: [{ id: "electrical-safety", topic_id: "electrical-safety", title: "Your first safe program", domain: "electrical", domain_name: "Electrical" }],
  topics: [{ id: "electrical-safety", title: "Your first safe program", domain: "electrical" }, { id: "water-safety", title: "Water safety", domain: "water" }],
  topic_progress: [{ topic_id: "electrical-safety", title: "Your first safe program", domain: "electrical", mastery: 0.4, xp: 20, attempts: 2, weak_points: [{ key: "lockout", label: "Lockout order" }], next_review: "2026-01-02T00:00:00Z" }],
  review_planner: {
    due: [{ topic_id: "electrical-safety", title: "Your first safe program", due: true, days_overdue: 0 }],
    upcoming: [{ topic_id: "water-safety", title: "Water safety", due: false, days_until: 2 }],
  },
  active_lesson: {
    lesson_id: "active-lesson",
    title: "Resume test lesson",
    topic_id: "electrical-safety",
    step_index: 1,
    total_steps: 4,
    lesson: {
      lesson_id: "active-lesson",
      topic_id: "electrical-safety",
      title: "Resume test lesson",
      domain: "electrical",
      steps: [{ id: "a1", type: "multiple_choice", prompt: "Check the power.", options: ["Off", "On"], xp: 10 }],
      final_challenge: { id: "af", type: "teach_back", prompt: "Explain the safe check.", rubric: ["Clear"] },
    },
  },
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
const savedThreads = [{ id: "thread-1", title: "Saved chat", message_count: 2, updated_at: "2026-01-01T01:00:00Z" }];
let activeChatThreadId = "thread-1";
let threadSeq = 1;
const chatPosts = [];
const chatClearCalls = [];
const chatThreadPosts = [];
const learningDeletePosts = [];
const practicePosts = [];
const startPosts = [];
const weakClearPosts = [];
const reviewPostponePosts = [];
const topicActionPosts = [];
const searchCalls = [];
const librarySavePosts = [];
const libraryNoteUpdates = [];
const libraryNoteDeletes = [];
const batchImportPosts = [];
const codingReadPosts = [];
const codingWritePosts = [];
const codingRenamePosts = [];
const codingDeletePosts = [];
const modelRemovePosts = [];
const peerSettingsPosts = [];
let peerSettingsGets = 0;
let peerSettingsFail = "";
const localCheckPosts = [];
const copiedTexts = [];
const fakeNavigator = {
  clipboard: {
    writeText: async (text) => {
      copiedTexts.push(String(text || ""));
    },
  },
};
let peerSettingsData = {
  ok: true,
  allow_peer: false,
  mode: "embedded",
  peer_name: "",
  peers: [],
  local_endpoint_enabled: false,
  local_endpoint_url: "",
  local_endpoint_model: "",
  local_endpoint_error: "",
  active_route: "embedded",
  description: "model router: mode=embedded, LAN peer use off",
  local_endpoint: { enabled: false, active: false, url: "", model: "", error: "", limits: [] },
  status: {},
};
const chatReplacePosts = [];
const trashData = { ok: true, items: [], count: 0 };
const trashRestorePosts = [];
const readinessCalls = [];
const privacyCalls = [];
const fieldPacketPosts = [];
let fieldPresets = [];
let libraryFails = false;
let fakeLockEnabled = false;
let fakeLockLocked = false;
let fakeLockReason = "";
let fakeLockedAt = "";
const lockPosts = [];
const fieldPresetPosts = [];
const fieldPresetDeletes = [];
const fieldReviewPosts = [];
const backupVerifyPosts = [];
let backupVerified = false;
let backupScheduleCalls = 0;
let gitCalls = 0;
const libraryData = {
  ok: true,
  stats: { files: 2, searchable: 2, entries: 1 },
  entries: [{ id: "field", title: "Field guides", description: "Local references" }],
  downloaded: [],
  manuals: [{ id: "manual-water", title: "Water field guide", source_name: "water.pdf", source_type: "pdf", imported_at: "2026-01-01T00:00:00Z" }],
  notes: [{ path: "notes/water.md", title: "Water note", tags: ["water", "tools"], preview: "Boil water before drinking.", updated_at: "2026-01-01T00:00:00Z" }],
  pdf_import_available: false,
};
const codingData = {
  ok: true,
  root: "/tmp/workspace",
  tree: "README.md\napp.py",
  files: ["README.md", "app.py"],
  recent_runs: [],
  workbench: {
    pending: [{
      id: "proposal-1",
      path: "app.py",
      summary: "Add a safety check",
      task: "Add a check",
      before: "alpha\nbeta\n",
      after: "alpha\ngamma\n",
      diff: "--- a/app.py\n+++ b/app.py\n@@ -1,2 +1,2 @@\n alpha\n-beta\n+gamma\n",
    }],
    undo: [],
    history: [],
  },
};
const systemData = {
  ok: true,
  measured: {},
  limits: {},
  preferences: {},
  profile: { completed: true, limits: {} },
  housekeeping: {
    models: [
      { key: "0.5b", title: "Small model", size_bytes: 524288000, downloaded: true },
      { key: "3b", title: "Medium model", size_bytes: 3221225472, downloaded: true },
    ],
    last_backup_at: "2026-01-01T00:00:00Z",
    last_backup_name: "backup.offgrid",
  },
};
const securityAutofixPosts = [];
const securityActionPosts = [];
const securityHistoryClearPosts = [];
let securityAutofixStored = true;
let securityAutofixCount = 0;
const backupScheduleData = {
  ok: true,
  enabled: true,
  folder: "/tmp/backups",
  interval_days: 7,
  keep_last: 2,
  last_backup_at: "2026-01-01T00:00:00Z",
  last_backup_name: "offgrid-backup-20260101-000000.ocb",
  message: "Next backup is due 2026-01-08T00:00:00Z.",
  verification_warning: "Last backup verification was 40 days ago. Verify a backup again.",
  verify_after_days: 30,
  verification_stale: true,
  verification_age_days: 40,
  last_verified_at: "2025-11-22T00:00:00Z",
  last_verified_name: "offgrid-backup-20260101-000000.ocb",
  backups: [
    {
      name: "offgrid-backup-20260101-000000.ocb",
      path: "/tmp/backups/offgrid-backup-20260101-000000.ocb",
      bytes: 2048,
      modified_at: "2026-01-01T00:00:00Z",
      verified_at: "2025-11-22T00:00:00Z",
      verification_age_days: 40,
      verification_stale: true,
    },
  ],
  backup_count: 1,
  total_bytes: 2048,
  password_note: "The backup password is never stored.",
  updated_at: "2026-01-01T00:00:00Z",
};
const securityData = {
  ok: true,
  has_issues: true,
  autofix_actions: [{ id: "tighten_permissions", label: "tighten private file permissions" }],
  review: { overall: "warn", summary: "security warn", checks: [{ title: "Local session", status: "pass", detail: "loopback only" }] },
  checklist: ["Keep the backup password safe."],
  events: [],
  actions: [
    { id: "tighten_permissions", title: "Tighten permissions", summary: "Owner only", available: true, changes: [{ path: "state.json", from: "0644", to: "0600" }] },
    { id: "redact_workspace_secrets", title: "Redact workspace secrets", summary: "1 secret value in notes.txt", available: true, steps: ["notes.txt: redact 1 value(s) on line(s) 1"] },
  ],
  pending_undos: [{ undo_id: "undo-1", action: "redact_workspace_secrets", summary: "notes.txt", created_at: "2026-12-19T12:00:00Z" }],
  autofix_history: [
    {
      id: "fix-previous",
      status: "partial",
      ai_used: true,
      summary: "Earlier fix summary.",
      message: "Earlier local AI security fix finished.",
      finished_at: "2026-12-19T12:00:00Z",
      steps: [{ action: "tighten_permissions", title: "tighten permissions", ok: true, detail: "owner only", undoable: true, undo_id: "undo-1" }],
      undo_ids: ["undo-1"],
    },
  ],
  action_log: [],
};
const makeDroneMission = (overrides = {}) => ({
  id: "mis-1",
  drone_id: "sim-1",
  purpose: "Inspect the north fence",
  status: "planned",
  waypoint_count: 2,
  waypoints: [{ lat: 40.0006, lon: -105.0006 }, { lat: 40.001, lon: -104.9994 }],
  geofence: { center: { lat: 40.0, lon: -105.0 }, radius_m: 150 },
  geofence_source: "request",
  distance_m: 260,
  estimated_seconds: 52,
  battery_estimate_percent: 18,
  ai_plan: { summary: "Fly the north fence line and come home." },
  wind_mps: 3.5,
  temp_c: 2,
  battery_multiplier: 1.13,
  ...overrides,
});
const errorResponse = (status, data) => ({
  ok: false,
  status,
  headers: { get: () => "application/json" },
  json: async () => data,
  text: async () => JSON.stringify(data),
});
const droneUpdatePosts = [];
const droneRunPolls = [];
const droneAutoflyStarts = [];
const droneAutoflyStops = [];
const droneAutoflyPlans = [];
const droneMemoryPosts = [];
const droneHailPosts = [];
const droneSpeakPosts = [];
const droneTalkPosts = [];
const droneFindingPosts = [];
const droneAttachmentPosts = [];
let droneAttachmentError = null;
let droneScenarioCalls = 0;
let droneRunPollQueue = [];
let droneAutoflyRunFactory = null;
let droneAutoflyStartError = null;
let droneAutoflyPlanResponse = null;
let droneScenariosResponse = {
  ok: true,
  passed: 1,
  failed: 1,
  total: 2,
  scenarios: [
    { id: "ai_route_outside_fence_refused", title: "AI route outside fence refused", detail: "The planner refused the route.", passed: true },
    { id: "low_battery_returns_home", title: "Low battery returns home", detail: "Expected a return home.", passed: false },
  ],
};
let droneSpeakResponse = {
  ok: true,
  drone_id: "sim-1",
  spoken: "Stay back from the gate.",
  audio_available: false,
  audio_base64: "",
  mime: "audio/wav",
  bytes: 0,
  backend: "local",
  detail: "No local voice is installed, so no audio was played.",
};
let droneTalkResponse = {
  ok: true,
  drone_id: "sim-1",
  reply: "All quiet by the gate.",
  done: false,
  reason: "",
  speech: { text: "All quiet by the gate.", audio_available: true, detail: "No local voice is installed." },
  notes: ["kept the gate in view"],
  agent: { name: "Huginn" },
};
let droneTalkError = null;
const dronesData = { ok: true, drones: [{ id: "sim-1", name: "Scout", kind: "simulator" }], missions: [], log: [], telemetry: {} };
let chatHold = false;
let chatReply = "local test reply";
let chatStreamStuck = false;
let chatStreamPartial = "";
const chatCancelPosts = [];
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
  const threadList = () => savedThreads.map((thread) => ({ ...thread }));
  if (url === "/api/chat/threads") {
    data = { ok: true, active_id: activeChatThreadId, threads: threadList() };
  } else if (url === "/api/chat/history") {
    data = { ok: true, active_id: activeChatThreadId, threads: threadList(), messages: savedChatHistory.slice() };
  } else if (url === "/api/chat/clear") {
    chatClearCalls.push(body);
    const cleared = savedChatHistory.length;
    savedChatHistory = [];
    const active = savedThreads.find((thread) => thread.id === activeChatThreadId);
    if (active) active.message_count = 0;
    data = { ok: true, cleared, active_id: activeChatThreadId, threads: threadList() };
  } else if (url === "/api/chat/threads/new") {
    chatThreadPosts.push({ url, body });
    threadSeq += 1;
    const id = "thread-" + threadSeq;
    savedThreads.push({ id, title: (body && body.title) || "New chat", message_count: 0, updated_at: "2026-02-01T00:00:00Z" });
    activeChatThreadId = id;
    savedChatHistory = [];
    data = { ok: true, active_id: id, threads: threadList(), messages: [] };
  } else if (url === "/api/chat/threads/select") {
    chatThreadPosts.push({ url, body });
    activeChatThreadId = String((body && body.id) || activeChatThreadId);
    savedChatHistory = [];
    data = { ok: true, active_id: activeChatThreadId, threads: threadList(), messages: [] };
  } else if (url === "/api/chat/threads/rename") {
    chatThreadPosts.push({ url, body });
    const target = savedThreads.find((thread) => thread.id === String(body && body.id));
    if (target) target.title = String((body && body.title) || target.title);
    data = { ok: true, active_id: activeChatThreadId, threads: threadList() };
  } else if (url === "/api/chat/threads/delete") {
    chatThreadPosts.push({ url, body });
    const index = savedThreads.findIndex((thread) => thread.id === String(body && body.id));
    if (index >= 0) savedThreads.splice(index, 1);
    if (!savedThreads.length) savedThreads.push({ id: "thread-1", title: "New chat", message_count: 0, updated_at: "2026-02-01T00:00:00Z" });
    if (!savedThreads.some((thread) => thread.id === activeChatThreadId)) activeChatThreadId = savedThreads[0].id;
    savedChatHistory = [];
    data = { ok: true, active_id: activeChatThreadId, threads: threadList(), messages: [], trash: { id: "trash-chat", kind: "chat" } };
  } else if (url === "/api/chat/threads/replace") {
    chatReplacePosts.push(body);
    const messages = Array.isArray(body && body.messages) ? body.messages : [];
    savedChatHistory = messages.slice();
    const active = savedThreads.find((thread) => thread.id === activeChatThreadId);
    if (active) active.message_count = messages.length;
    data = { ok: true, active_id: activeChatThreadId, threads: threadList(), messages: messages.slice(), memory: {
      messages: messages.length, chars: messages.reduce((sum, item) => sum + String(item.content || "").length, 0), max_messages: 20, max_chars: 4000, percent: Math.round(messages.length / 20 * 100),
    } };
  } else if (url === "/api/trash" && method === "GET") {
    data = JSON.parse(JSON.stringify(trashData));
  } else if (url === "/api/trash/restore") {
    trashRestorePosts.push(body);
    const restoredItem = (trashData.items || []).find((item) => item.id === String(body && body.id)) || {};
    data = { ok: true, restored: String(body && body.id), kind: restoredItem.kind || "note" };
  } else if (url === "/api/system/readiness") {
    readinessCalls.push(true);
    data = { ok: true, status: "ready", ready: true, counts: { pass: 1, warn: 0, fail: 0 }, checks: [{ id: "limits", label: "Working limits", status: "pass", detail: "Limits are saved." }] };
  } else if (url === "/api/privacy") {
    privacyCalls.push(true);
    data = { ok: true, total_bytes: 2048, total_files: 2, areas: [{ key: "state", label: "Command Center state", path: ".offgrid/command-center", files: 2, bytes: 2048, note: "Small state" }], privacy: ["No telemetry."] };
  } else if (url === "/api/lock/status") {
    data = { ok: true, enabled: fakeLockEnabled, locked: fakeLockLocked, idle_minutes: 15, lock_on_close: true, warning: "There is no password recovery.", method: fakeLockEnabled ? "password" : "", last_locked_at: fakeLockedAt, last_lock_reason: fakeLockReason };
  } else if (url === "/api/lock/lock") {
    lockPosts.push(body);
    const wasLocked = fakeLockLocked;
    fakeLockEnabled = true;
    fakeLockLocked = true;
    if (!wasLocked) {
      fakeLockReason = String((body && body.reason) || "manual");
      fakeLockedAt = "2026-12-20T12:00:00Z";
    }
    data = { ok: true, enabled: true, locked: true, idle_minutes: 15, lock_on_close: true, warning: "There is no password recovery.", method: "password", last_locked_at: fakeLockedAt, last_lock_reason: fakeLockReason };
  } else if (url === "/api/field-mode/review") {
    fieldReviewPosts.push(body);
    const when = String((body && body.reviewed_at) || "2026-12-20");
    fieldData.reviews = { reviewed_at: when, effective_reviewed_at: when, static_reviewed_at: "2026-12-01" };
    fieldData.freshness = { reviewed_at: when, static_reviewed_at: "2026-12-01", status: "current", stale: false, due_soon: false, age_days: 0, message: "Field guidance was last reviewed on " + when + " (0 days ago)." };
    data = {
      ok: true,
      review: { reviewed_at: when, updated_at: "2026-12-20T12:00:00Z", message: "Field guidance marked reviewed on " + when + "." },
      freshness: fieldData.freshness,
      reviews: fieldData.reviews,
    };
  } else if (url === "/api/field-mode/packet") {
    fieldPacketPosts.push(body);
    data = { ok: true, title: (body && body.title) || "OffGrid field packet", counts: { cards: 1, checklists: 0, notes: 0, manuals: 0, sections: 1 }, sections: [{ kind: "card", id: "water", title: "Water", text: "BOIL WATER FIRST" }], html: "<!doctype html><html><body><h1>Packet</h1></body></html>", markdown: "# Packet", text: "Packet" };
  } else if (url === "/api/field-mode/presets" && method === "GET") {
    data = { ok: true, presets: fieldPresets.slice(), count: fieldPresets.length };
  } else if (url === "/api/field-mode/presets/save") {
    fieldPresetPosts.push(body);
    const existing = fieldPresets.find((item) => item.id === body.id || item.name.toLowerCase() === String(body.name || "").toLowerCase());
    const preset = {
      id: existing ? existing.id : "fp-test-" + (fieldPresets.length + 1),
      name: body.name,
      title: body.title || "",
      cards: body.cards || [],
      checklists: body.checklists || [],
      note_paths: body.note_paths || [],
      manual_ids: body.manual_ids || [],
      manual_lines: body.manual_lines || 25,
      private_items: Boolean((body.note_paths || []).length || (body.manual_ids || []).length),
    };
    if (existing) fieldPresets = fieldPresets.map((item) => (item.id === existing.id ? preset : item));
    else fieldPresets.push(preset);
    data = { ok: true, preset, presets: fieldPresets.slice(), count: fieldPresets.length };
  } else if (url === "/api/field-mode/presets/delete") {
    fieldPresetDeletes.push(body);
    fieldPresets = fieldPresets.filter((item) => item.id !== body.id);
    data = { ok: true, deleted: { id: body.id }, presets: fieldPresets.slice(), count: fieldPresets.length };
  } else if (url === "/api/backup/status") {
    data = { ok: true, status: "current", changed: false, last_backup_at: "2026-01-01T00:00:00Z", diff: { added: [], modified: [], removed: [], total_changes: 0 } };
  } else if (url === "/api/backup/verify") {
    backupVerifyPosts.push(body);
    backupVerified = true;
    data = { ok: true, verification: { ok: true, verified: true, files: 2, bytes: 100, message: "Backup verified." } };
  } else if (url === "/api/backup/schedule" && method === "GET") {
    backupScheduleCalls += 1;
    data = JSON.parse(JSON.stringify(backupScheduleData));
    if (backupVerified) {
      data.verification_warning = "";
      data.verification_stale = false;
      data.verification_age_days = 0;
      data.last_verified_at = "2026-12-20T12:00:00Z";
      data.last_verified_name = data.backups[0].name;
      data.backups[0].verified_at = "2026-12-20T12:00:00Z";
      data.backups[0].verification_age_days = 0;
      data.backups[0].verification_stale = false;
    }
  } else if (url.startsWith("/api/coding/git")) {
    gitCalls += 1;
    data = { ok: true, is_repo: true, branch: "main", clean: false, status: [{ path: "app.py", index: "M", working: " " }], commits: [{ hash: "abc1234", date: "2026-01-01", subject: "Initial commit" }], diff_stat: "1 file changed" };
  } else if (url.startsWith("/api/search?")) {
    searchCalls.push(url);
    data = { ok: true, public_only: true, notice: "Private notes and manuals are hidden while locked.", groups: {
      topics: [{ topic_id: "electrical-safety", title: "Electrical safety", subtitle: "topic" }],
      lessons: [{ topic_id: "electrical-safety", title: "Safe check lesson" }],
      manuals: [{ id: "manual-water", title: "Water field guide", citation: "p1", snippet: "Boil water" }],
      notes: [{ path: "notes/water.md", title: "Water note", preview: "Boil water" }],
      field: [{ id: "water", title: "Water" }],
    } };
  } else if (url === "/api/learning/weak-spot/clear") {
    weakClearPosts.push(body);
    data = { ok: true };
  } else if (url === "/api/learning/review/postpone") {
    reviewPostponePosts.push(body);
    data = { ok: true };
  } else if (url === "/api/learning/topic/update" || url === "/api/learning/topic/archive" || url === "/api/learning/topic/delete") {
    topicActionPosts.push({ url, body });
    data = { ok: true, topic: { id: "custom-water", title: (body && body.title) || "Rainwater harvesting", archived: url.endsWith("/archive") ? Boolean(body && body.archived) : false } };
  } else if (url === "/api/library" && method === "GET") {
    if (libraryFails) {
      data = { ok: false, error: "Private notes and manuals are locked.", code: 423, locked: true };
      return { ok: false, status: 423, headers: { get: () => "application/json" }, json: async () => data, text: async () => JSON.stringify(data) };
    }
    data = JSON.parse(JSON.stringify(libraryData));
  } else if (url === "/api/library/save") {
    librarySavePosts.push(body);
    data = { ok: true, path: "notes/new.md", title: body && body.title };
  } else if (url === "/api/library/notes/update") {
    libraryNoteUpdates.push(body);
    if (noteConflict) {
      data = { ok: false, error: "the note changed since it was opened; reload it before saving" };
      return { ok: false, status: 409, headers: { get: () => "application/json" }, json: async () => data, text: async () => JSON.stringify(data) };
    }
    data = { ok: true, path: body && body.path, title: body && body.title, version: "v2" };
  } else if (url === "/api/library/notes/delete") {
    libraryNoteDeletes.push(body);
    data = { ok: true, path: body && body.path };
  } else if (url === "/api/library/notes/read") {
    if (noteReadFails) {
      data = { ok: false, error: "read failed" };
      return {
        ok: false,
        status: 500,
        headers: { get: () => "application/json" },
        json: async () => data,
        text: async () => JSON.stringify(data),
      };
    }
    data = { ok: true, note: { path: body && body.path, title: "Water note", text: "Boil water before drinking.", version: "v1", tags: ["water", "tools"] }, text: "Boil water before drinking." };
  } else if (url === "/api/library/read") {
    data = { ok: true, path: body && body.path, text: "---\ntitle: Water note\n---\n\n# Water note\n\nBoil water before drinking.\n" };
  } else if (url === "/api/library/manuals/import-batch") {
    batchImportPosts.push(body);
    data = { ok: true, imported: [{ path: body.paths[0], title: "Imported manual" }], errors: [] };
  } else if (url === "/api/coding" && method === "GET") {
    data = JSON.parse(JSON.stringify(codingData));
  } else if (url === "/api/coding/read") {
    codingReadPosts.push(body);
    data = { ok: true, path: body && body.path, content: "print('hi')\n" };
  } else if (url === "/api/coding/write") {
    codingWritePosts.push(body);
    data = { ok: true, path: body && body.path, bytes: 0 };
  } else if (url === "/api/coding/rename") {
    codingRenamePosts.push(body);
    data = { ok: true, path: body && body.path, new_path: body && body.new_path };
  } else if (url === "/api/coding/delete") {
    codingDeletePosts.push(body);
    data = { ok: true, path: body && body.path };
  } else if (url === "/api/system" && method === "GET") {
    data = JSON.parse(JSON.stringify(systemData));
  } else if (url === "/api/model/proof") {
    data = { ok: true, fit_card: null, card: null };
  } else if (url === "/api/model/peers") {
    peerSettingsGets += 1;
    data = JSON.parse(JSON.stringify(peerSettingsData));
  } else if (url === "/api/model/local-endpoint/check" && method === "POST") {
    localCheckPosts.push(body);
    if (!body || !String(body.local_endpoint_url || "").trim()) {
      data = { ok: false, error: "local_endpoint_url is required" };
      return {
        ok: false,
        status: 400,
        headers: { get: () => "application/json" },
        json: async () => data,
        text: async () => JSON.stringify(data),
      };
    }
    const checkModel = String(body.local_endpoint_model || "");
    const checkFound = checkModel === "muse-glimmer-1.5" || checkModel === "muse-glimmer-1.5:latest";
    const checkSuggestions = !checkModel || checkFound ? [] : ["muse-glimmer-1.5:latest"];
    if (holdNextLocalCheck) {
      holdNextLocalCheck = false;
      await new Promise((resolve) => { releaseHeldLocalCheck = resolve; });
    }
    data = {
      ok: true,
      reachable: true,
      endpoint_safe: String(body.local_endpoint_url || "").replace(/\/+$/, ""),
      model: checkModel,
      model_checked: Boolean(checkModel),
      model_found: checkFound,
      models: ["muse-glimmer-1.5:latest", "other-model"],
      model_count: 2,
      suggestions: checkSuggestions,
      message: checkModel
        ? (checkFound
          ? "The loopback endpoint answered and lists " + checkModel + "."
          : "The loopback endpoint answered, but it does not list " + checkModel + ".")
        : "The loopback endpoint answered.",
      error: "",
      checked_at: "2026-12-21T12:00:00Z",
    };
  } else if (url === "/api/model/peer-settings" && method === "POST") {
    peerSettingsPosts.push(body);
    if (peerSettingsFail) {
      data = { ok: false, error: peerSettingsFail };
      return {
        ok: false,
        status: 400,
        headers: { get: () => "application/json" },
        json: async () => data,
        text: async () => JSON.stringify(data),
      };
    }
    const enabled = Boolean(body && body.local_endpoint_enabled);
    const hasField = (key) => Boolean(body && Object.prototype.hasOwnProperty.call(body, key));
    const nextUrl = hasField("local_endpoint_url")
      ? String(body.local_endpoint_url || "")
      : String(peerSettingsData.local_endpoint_url || "");
    const nextModel = hasField("local_endpoint_model")
      ? String(body.local_endpoint_model || "")
      : String(peerSettingsData.local_endpoint_model || "");
    peerSettingsData = {
      ok: true,
      allow_peer: Boolean(peerSettingsData.allow_peer),
      mode: String(peerSettingsData.mode || "embedded"),
      peer_name: String(peerSettingsData.peer_name || ""),
      peers: [],
      local_endpoint_enabled: enabled,
      local_endpoint_url: nextUrl,
      local_endpoint_model: nextModel,
      local_endpoint_error: "",
      active_route: enabled ? "local_endpoint" : "embedded",
      description: enabled
        ? "Loopback local-model endpoint is active. This external server takes priority over the embedded model and the LAN peer. The embedded resource guard and model proof do not cover it."
        : "model router: mode=embedded, LAN peer use off",
      local_endpoint: {
        enabled,
        active: enabled,
        url: nextUrl,
        model: nextModel,
        error: "",
        limits: ["Loopback only", "No API key"],
      },
      status: {},
      last_source: peerSettingsData.last_source || null,
    };
    data = JSON.parse(JSON.stringify(peerSettingsData));
  } else if (url === "/api/model/remove") {
    modelRemovePosts.push(body);
    const removedKey = String((body && body.model_key) || "");
    systemData.housekeeping.models.forEach((item) => {
      if (String(item.key || "") === removedKey) item.downloaded = false;
    });
    data = {
      ok: true,
      runtime: {
        state: "stopped",
        models: [{ key: "0.5b", label: "Small model", size_bytes: 524288000, provisioned: false }],
      },
    };
  } else if (url === "/api/hub") {
    data = JSON.parse(JSON.stringify(hubData));
  } else if (url === "/api/security/autofix") {
    securityAutofixPosts.push(body);
    securityAutofixCount += 1;
    const stored = securityAutofixStored;
    const report = {
      ok: true,
      id: "fix-" + securityAutofixCount,
      status: "partial",
      ai_used: true,
      ai_note: "",
      summary: stored ? "Fixed one local issue." : "Fixed local issues without saving.",
      message: stored
        ? "Local AI security fix finished: 1 safe fix(es) applied; 1 issue(s) still need review."
        : "Local AI security fix finished: all local checks pass now.",
      steps: [{ action: "tighten_permissions", title: "tighten permissions", ok: true, detail: "owner only", undoable: true, undo_id: "undo-1" }],
      manual_steps: ["Review local warnings."],
      remaining_issues: [],
      undo_ids: ["undo-1"],
      finished_at: "2026-12-20T12:00:00Z",
      stored,
    };
    if (stored) {
      securityData.autofix = report;
      securityData.autofix_history = [report].concat(securityData.autofix_history || []).slice(0, 10);
      securityData.pending_undos = [{ undo_id: "undo-1", action: "tighten_permissions", summary: "owner only", created_at: "2026-12-20T12:00:00Z" }];
    }
    data = report;
  } else if (url === "/api/security/autofix/history/clear") {
    securityHistoryClearPosts.push(body);
    const cleared = (securityData.autofix_history || []).length;
    securityData.autofix_history = [];
    data = { ok: true, cleared, detail: "Fix run history cleared. The latest fix report was kept." };
  } else if (url === "/api/security/actions/discard") {
    securityActionPosts.push({ url, body });
    const undoId = String((body && body.undo_id) || "");
    securityData.pending_undos = (securityData.pending_undos || []).filter((item) => String((item && item.undo_id) || "") !== undoId);
    data = { ok: true, undo_id: undoId, action: "redact_workspace_secrets", detail: "Undo copy discarded. Workspace files and settings were not changed." };
  } else if (url === "/api/security/actions/undo") {
    securityActionPosts.push({ url, body });
    const undoId = String((body && body.undo_id) || "");
    securityData.pending_undos = (securityData.pending_undos || []).filter((item) => String((item && item.undo_id) || "") !== undoId);
    data = { ok: true, undo_id: undoId, detail: "Security action undone." };
  } else if (url === "/api/security") {
    data = JSON.parse(JSON.stringify(securityData));
  } else if (url === "/api/drones") {
    data = JSON.parse(JSON.stringify(dronesData));
  } else if (url === "/api/drones/update") {
    droneUpdatePosts.push(body);
    const target = dronesData.drones.find((drone) => drone.id === (body && body.id));
    if (target && body && Array.isArray(body.keep_out)) {
      target.keep_out = body.keep_out.map((zone, index) => ({ ...zone, id: zone.id || "zone-auto-" + (index + 1) }));
    }
    if (target && body && typeof body.person_rule === "boolean") target.person_rule = body.person_rule;
    data = { ok: true, drone: target || { id: body && body.id } };
  } else if (url === "/api/drones/attachment/add") {
    droneAttachmentPosts.push(body);
    if (droneAttachmentError) return errorResponse(400, { ok: false, error: droneAttachmentError });
    data = { ok: true };
  } else if (url === "/api/drones/autopilot/run" || url.startsWith("/api/drones/autopilot/run?")) {
    const polledId = decodeURIComponent((url.split("run_id=")[1] || "").split("&")[0] || "");
    droneRunPolls.push(polledId);
    const next = droneRunPollQueue.length ? droneRunPollQueue.shift() : null;
    if (next && next.errorStatus) return errorResponse(next.errorStatus, { ok: false, error: next.error });
    data = next ? JSON.parse(JSON.stringify(next)) : { ok: true, run: null, active: false };
    if (data && data.run && data.run.state !== "running") {
      dronesData.run = JSON.parse(JSON.stringify(data.run));
    }
  } else if (url === "/api/drones/autopilot/start") {
    droneAutoflyStarts.push(body);
    if (droneAutoflyStartError) return errorResponse(droneAutoflyStartError.status, { ok: false, error: droneAutoflyStartError.error });
    const run = droneAutoflyRunFactory(body);
    dronesData.run = JSON.parse(JSON.stringify(run));
    data = { ok: true, run };
  } else if (url === "/api/drones/autopilot/stop") {
    droneAutoflyStops.push(body);
    const current = dronesData.run && typeof dronesData.run === "object" ? dronesData.run : {};
    const stoppedRun = {
      ...JSON.parse(JSON.stringify(current)),
      stopped: true,
      events: (current.events || []).concat([{ event: "step", step: { step: 2, action: "user_stop", stop: "user_stop" } }]),
    };
    dronesData.run = stoppedRun;
    data = { ok: true, run: JSON.parse(JSON.stringify(stoppedRun)) };
  } else if (url === "/api/drones/autopilot/plan") {
    droneAutoflyPlans.push(body);
    data = JSON.parse(JSON.stringify(droneAutoflyPlanResponse || { ok: true, mission: makeDroneMission({ id: "mis-ai-1" }) }));
  } else if (url === "/api/drones/scenarios/run") {
    droneScenarioCalls += 1;
    data = JSON.parse(JSON.stringify(droneScenariosResponse));
  } else if (url === "/api/drones/agent/memory/update") {
    droneMemoryPosts.push({ url, body });
    const drone = dronesData.drones.find((item) => item.id === (body && body.drone_id));
    const memory = drone && Array.isArray(drone.memories) ? drone.memories.find((item) => item.id === (body && body.memory_id)) : null;
    if (!memory) return errorResponse(404, { ok: false, error: "memory not found" });
    if (typeof body.text === "string") memory.text = body.text;
    if (typeof body.pinned === "boolean") memory.pinned = body.pinned;
    if (typeof body.reviewed === "boolean") memory.reviewed = body.reviewed;
    data = {
      ok: true,
      memory: JSON.parse(JSON.stringify(memory)),
      memories: JSON.parse(JSON.stringify(drone.memories)),
      unreviewed_memories: drone.memories.filter((item) => item.reviewed === false).length,
    };
  } else if (url === "/api/drones/agent/memory/delete") {
    droneMemoryPosts.push({ url, body });
    const drone = dronesData.drones.find((item) => item.id === (body && body.drone_id));
    if (!drone) return errorResponse(404, { ok: false, error: "memory not found" });
    const before = drone.memories.length;
    drone.memories = drone.memories.filter((item) => item.id !== (body && body.memory_id));
    if (drone.memories.length === before) return errorResponse(404, { ok: false, error: "memory not found" });
    data = {
      ok: true,
      deleted: true,
      memories: JSON.parse(JSON.stringify(drone.memories)),
      unreviewed_memories: drone.memories.filter((item) => item.reviewed === false).length,
    };
  } else if (url === "/api/drones/agent/memory/review") {
    droneMemoryPosts.push({ url, body });
    const drone = dronesData.drones.find((item) => item.id === (body && body.drone_id));
    let changed = 0;
    (drone ? drone.memories : []).forEach((item) => {
      if (item.reviewed === false) {
        item.reviewed = true;
        changed += 1;
      }
    });
    data = { ok: true, changed, memories: JSON.parse(JSON.stringify(drone ? drone.memories : [])), unreviewed_memories: 0 };
  } else if (url === "/api/drones/hail/add") {
    droneHailPosts.push({ url, body });
    const drone = dronesData.drones.find((item) => item.id === (body && body.drone_id));
    if (!drone) return errorResponse(404, { ok: false, error: "no saved drone with that id" });
    const hail = { id: "hail-" + (drone.hails.length + 1) + "-new", name: (body && body.name) || "", text: (body && body.text) || "", created_at: "2026-12-27T12:00:00Z" };
    drone.hails = (drone.hails || []).concat([hail]);
    data = { ok: true, hail, hails: JSON.parse(JSON.stringify(drone.hails)) };
  } else if (url === "/api/drones/hail/remove") {
    droneHailPosts.push({ url, body });
    const drone = dronesData.drones.find((item) => item.id === (body && body.drone_id));
    if (!drone) return errorResponse(404, { ok: false, error: "hail not found" });
    drone.hails = (drone.hails || []).filter((item) => item.id !== (body && body.hail_id));
    data = { ok: true, hails: JSON.parse(JSON.stringify(drone.hails)) };
  } else if (url === "/api/drones/speak") {
    droneSpeakPosts.push(body);
    data = JSON.parse(JSON.stringify(droneSpeakResponse));
  } else if (url === "/api/drones/talk") {
    droneTalkPosts.push(body);
    if (droneTalkError) return errorResponse(droneTalkError.status, { ok: false, error: droneTalkError.error });
    data = JSON.parse(JSON.stringify(droneTalkResponse));
  } else if (url === "/api/drones/finding/incident") {
    droneFindingPosts.push({ url, body });
    data = { ok: true, event: { id: "evt-drone-1", kind: "drone", title: "Scout: " + ((body && body.finding) || ""), detail: (body && body.finding) || "", severity: "info" } };
  } else if (url === "/api/drones/finding/note") {
    droneFindingPosts.push({ url, body });
    data = { ok: true, note: { path: "notes/drone-finding.md", title: "Scout finding" } };
  } else if (url === "/api/onboarding") {
    if (method === "POST") {
      onboardingPosts.push(body);
      data = { ok: true, first_run: false, profile: onboardingData.profile };
    } else {
      data = onboardingData;
    }
  } else if (url === "/api/overview") {
    data = {
      profile: {},
      system: { measured: {} },
      runtime: {},
      learning: {},
      security_summary: {},
      backup_verification: {
        warning: "The newest backup has not been verified yet. Verify a backup.",
        stale: true,
        verify_after_days: 30,
        folder: "/tmp/backups",
      },
      activity: [
        { kind: "field", title: "Field guidance reviewed", detail: "Review date saved", at: "2026-12-18T12:00:00Z" },
        { kind: "backup", title: "Backup created", detail: "backup.offgrid", at: "2026-12-19T00:00:00Z" },
        { kind: "lock", title: "Private lock engaged", detail: "manual lock", at: "2026-12-19T10:00:00Z" },
        { kind: "fix", title: "AI security fix", detail: "Fixed one issue.", at: "2026-12-19T12:00:00Z" },
      ],
    };
  } else if (url === "/api/model") data = { state: "stopped", models: [] };
  else if (url === "/api/field-mode") {
    if (fieldModeFails) {
      data = { ok: false, error: "field mode failed" };
      return {
        ok: false,
        status: 500,
        headers: { get: () => "application/json" },
        json: async () => data,
        text: async () => JSON.stringify(data),
      };
    }
    data = fieldData;
  }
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
  } else if (url.startsWith("/api/model/chat/stream?request_id=")) {
    const requestId = decodeURIComponent(url.split("request_id=")[1] || "");
    data = {
      ok: true,
      request_id: requestId,
      status: chatStreamStuck ? "running" : "done",
      done: !chatStreamStuck,
      content: chatStreamPartial,
      sources: [],
    };
  } else if (url === "/api/model/chat/cancel") {
    chatCancelPosts.push(body);
    data = { ok: true, cancelled: true, active: true };
  } else if (url === "/api/model/chat" || url === "/api/model/chat/stream") {
    chatPosts.push(body);
    if (chatHold) {
      await new Promise((resolve) => chatReleases.push(resolve));
    }
    if (chatStreamStuck) {
      data = {
        ok: true,
        request_id: body.request_id || "test-stream",
        status: "running",
        done: false,
        content: chatStreamPartial,
        sources: [],
      };
    } else {
      data = {
        ok: true,
        request_id: body.request_id || "test-stream",
        status: "done",
        done: true,
        content: chatReply,
        source: "local test",
        sources: [],
        personality: { ...learningData.personality, correct_games: 2, wrong_games: 1 },
      };
    }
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

const fakeLocation = { hash: "" };
const fakeHistory = {
  pushState: (state, title, url) => { fakeLocation.hash = String(url || ""); },
  replaceState: (state, title, url) => { fakeLocation.hash = String(url || ""); },
};
let timerSeq = 0;
let timersArmed = false;
const pendingTimers = new Map();
const window = {
  setTimeout: (callback, milliseconds) => {
    if (!timersArmed) return 0;
    timerSeq += 1;
    pendingTimers.set(timerSeq, { fn: callback, ms: Number(milliseconds) || 0 });
    return timerSeq;
  },
  clearTimeout: (id) => {
    pendingTimers.delete(id);
  },
  atob: (value) => Buffer.from(String(value), "base64").toString("binary"),
  confirm: (message) => {
    confirmMessages.push(String(message || ""));
    return true;
  },
  prompt: () => (promptReply === null ? null : promptReply),
  print: () => { printCalls += 1; },
  location: fakeLocation,
  history: fakeHistory,
  addEventListener: () => {},
};

vm.runInNewContext(source, {
  document,
  window,
  fetch,
  console,
  AbortController,
  Uint8Array,
  Blob: class {
    constructor(parts, options) {
      this.parts = (Array.isArray(parts) ? parts : [parts]).map((part) => String(part));
      this.type = String((options && options.type) || "");
    }
  },
  navigator: fakeNavigator,
  URL: {
    createObjectURL: (blob) => {
      lastDownloadBlob = blob;
      return "blob:test";
    },
    revokeObjectURL: () => {},
  },
  Audio: FakeAudio,
});
await settle(10);

const trigger = async (element, type, event) => {
  await element.dispatch(type, event);
  await settle(6);
};

const textOf = (node) => {
  if (!node) return "";
  if (node.nodeType === 3) return String(node.textContent || "");
  let text = String(node.textContent || "");
  for (const child of node.children || []) text += " " + textOf(child);
  return text;
};

const inputsIn = (root) => {
  const found = [];
  const visit = (node) => {
    if (!node) return;
    if (String(node.tagName || "").toUpperCase() === "INPUT") found.push(node);
    for (const child of node.children || []) visit(child);
  };
  visit(root);
  return found;
};

const buttonsIn = (root) => {
  const found = [];
  const visit = (node) => {
    if (!node) return;
    if (node.tagName === "BUTTON") found.push(node);
    for (const child of node.children || []) visit(child);
  };
  visit(root);
  return found;
};

const findButton = (root, needle) => buttonsIn(root).find((button) => textOf(button).toLowerCase().includes(String(needle).toLowerCase()));

const flushTimers = async (ms, after = 0) => {
  const ready = [];
  for (const [id, item] of [...pendingTimers.entries()]) {
    if (id > after && (ms === undefined || item.ms === ms)) {
      pendingTimers.delete(id);
      ready.push(item);
    }
  }
  for (const item of ready) {
    item.fn();
  }
  await settle(50);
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
const activityText = textOf(document.getElementById("overview-activity"));
assert.ok(activityText.includes("Backup created"));
assert.ok(activityText.includes("AI security fix"));
assert.ok(activityText.includes("Private lock engaged"));
assert.ok(activityText.includes("Field guidance reviewed"));
const overviewWarning = document.getElementById("overview-backup-warning");
assert.equal(overviewWarning.hidden, false);
assert.ok(document.getElementById("overview-backup-warning-text").textContent.includes("The newest backup has not been verified yet."));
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
assert.match(confirmMessages[confirmMessages.length - 1], /Clear all messages/);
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
assert.equal(document.getElementById("home-chat-stop").hidden, false);
assert.equal(document.getElementById("chat-messages").children.length, 2);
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
assert.equal(document.getElementById("home-chat-stop").hidden, true);
assert.match(document.getElementById("chat-memory-label").textContent, /2 of 20 messages/);
const retryBefore = chatPosts.length;
await trigger(document.getElementById("home-chat-retry"), "click");
await settle(10);
assert.equal(chatPosts.length, retryBefore + 1);
assert.equal(chatPosts[chatPosts.length - 1].save_history, false);
assert.equal(chatPosts[chatPosts.length - 1].messages[chatPosts[chatPosts.length - 1].messages.length - 1].content, "Hello while busy");
assert.equal(chatReplacePosts.length, 1);
assert.equal(chatReplacePosts[0].messages[chatReplacePosts[0].messages.length - 1].content, "Held reply");
promptReply = "Edited question";
const editBefore = chatPosts.length;
await trigger(document.getElementById("home-chat-edit-last"), "click");
await settle(10);
assert.equal(chatPosts.length, editBefore + 1);
assert.equal(chatPosts[chatPosts.length - 1].messages[chatPosts[chatPosts.length - 1].messages.length - 1].content, "Edited question");
assert.equal(chatReplacePosts.length, 2);
promptReply = null;
assert.equal(document.getElementById("home-chat-retry").disabled, false);

await trigger(clearButton, "click");
assert.equal(chatClearCalls.length, 2);
assert.equal(document.getElementById("chat-messages").children.length, 1);

// Follow-up flows: resume card, chat threads, field print/audio, learn tools, library, coding, system, reports and search.
assert.equal(window.location.hash, "#home");
assert.equal(document.getElementById("home-resume-card").hidden, false);
assert.equal(document.getElementById("home-resume-title").textContent, "Resume test lesson");
assert.match(document.getElementById("home-resume-detail").textContent, /Next checkpoint 2 of 4/);

await trigger(document.getElementById("chat-thread-new"), "click");
assert.equal(chatThreadPosts.length, 1);
assert.match(chatThreadPosts[0].url, /threads\/new$/);
assert.ok(textOf(document.getElementById("chat-thread-list")).includes("New chat"));
assert.ok(document.getElementById("chat-thread-list").children.length >= 2);
promptReply = "Planned chat";
await trigger(document.getElementById("chat-thread-rename"), "click");
assert.equal(chatThreadPosts[1].body.title, "Planned chat");
assert.ok(textOf(document.getElementById("chat-thread-list")).includes("Planned chat"));
promptReply = null;
await trigger(document.getElementById("chat-thread-delete"), "click");
assert.equal(chatThreadPosts[2].url, "/api/chat/threads/delete");
assert.ok(!textOf(document.getElementById("chat-thread-list")).includes("Planned chat"));

await trigger(navField, "click");
await settle(15);
assert.equal(window.location.hash, "#field");
const voiceStatus = document.getElementById("field-voice-status");
assert.equal(voiceStatus.textContent, "Not available");
const printOptionsBox = document.getElementById("field-print-options");
assert.equal(printOptionsBox.children.length, 6);
assert.equal(document.getElementById("field-print-note").textContent, "6 of 6 items selected for printing.");
const firstPrintInput = printOptionsBox.children[0].children[0];
firstPrintInput.checked = false;
await trigger(firstPrintInput, "change", { target: firstPrintInput });
assert.equal(document.getElementById("field-print-note").textContent, "5 of 6 items selected for printing.");
firstPrintInput.checked = true;
await trigger(firstPrintInput, "change", { target: firstPrintInput });
assert.equal(document.getElementById("field-print-note").textContent, "6 of 6 items selected for printing.");
const rateSelect = document.getElementById("field-audio-rate");
rateSelect.value = "1.2";
await trigger(rateSelect, "change");
assert.match(document.getElementById("field-speech-note").textContent, /1\.2×/);
const largeToggle = document.getElementById("field-large-text");
largeToggle.checked = true;
await trigger(largeToggle, "change");
assert.equal(document.getElementById("view-field").classList.contains("field-large-text"), true);
fieldData.speech = { available: true, backend: "sherpa-onnx", detail: "ready" };
await trigger(document.getElementById("field-refresh"), "click");
assert.equal(document.getElementById("field-voice-status").textContent, "Local engine default");
assert.equal(document.getElementById("field-review-note").textContent, "No local review date saved yet.");
const fieldReviewDate = document.getElementById("field-review-date");
fieldReviewDate.value = "2026-12-18";
const confirmsBeforeReview = confirmMessages.length;
await trigger(document.getElementById("field-review-save"), "click");
await settle(10);
assert.equal(fieldReviewPosts.length, 1);
assert.deepEqual(fieldReviewPosts[0], { confirm: true, reviewed_at: "2026-12-18" });
assert.ok(confirmMessages.slice(confirmsBeforeReview).some((message) => /Mark field guidance as reviewed on 2026-12-18/.test(message)));
assert.equal(fieldReviewDate.value, "");
assert.match(document.getElementById("field-freshness").textContent, /2026-12-18/);
assert.match(document.getElementById("field-review-note").textContent, /Field guidance marked reviewed on 2026-12-18\./);
const printsBefore = printCalls;
await trigger(document.getElementById("field-print"), "click");
assert.equal(printCalls, printsBefore + 1);
assert.ok(textOf(document.getElementById("field-print-area")).includes("FIRST AID"));
const packetPanel = document.getElementById("field-packet-panel");
fieldPresets = [{ id: "fp-private", name: "Private kit", title: "", cards: ["water"], checklists: [], note_paths: ["notes/water.md"], manual_ids: [], manual_lines: 25, private_items: true }];
libraryFails = true;
await trigger(packetPanel, "toggle");
await settle(10);
document.getElementById("field-preset-select").value = "fp-private";
await trigger(document.getElementById("field-preset-select"), "change");
assert.match(document.getElementById("field-preset-summary").textContent, /Preset items: 1 card, 0 checklists, 1 note, 0 manuals\./);
assert.match(document.getElementById("field-preset-summary").textContent, /Missing now: note \(notes\/water\.md\)\./);
const packetPostsBeforeFailedPreset = fieldPacketPosts.length;
await trigger(document.getElementById("field-preset-use"), "click");
await settle(10);
assert.equal(fieldPacketPosts.length, packetPostsBeforeFailedPreset);
assert.match(document.getElementById("field-preset-error").textContent, /saved notes and manuals could not load/i);
document.getElementById("field-preset-name").value = "Private kit edited";
const presetPostsBeforeFailedSave = fieldPresetPosts.length;
await trigger(document.getElementById("field-preset-save"), "click");
await settle(10);
assert.equal(fieldPresetPosts.length, presetPostsBeforeFailedSave);
assert.match(document.getElementById("field-preset-error").textContent, /saved notes and manuals could not load/i);
assert.equal(fieldPresets[0].note_paths.length, 1);
libraryFails = false;
await trigger(document.getElementById("field-preset-delete"), "click");
await settle(8);
assert.equal(fieldPresets.length, 0);
assert.equal(document.getElementById("field-preset-delete").disabled, true);
await trigger(packetPanel, "toggle");
await settle(10);
assert.equal(document.getElementById("field-packet-error").hidden, true);
assert.equal(document.getElementById("field-preset-delete").disabled, true);
document.getElementById("field-packet-title").value = "Field kit";
await trigger(document.getElementById("field-packet-build"), "click");
await settle(12);
assert.equal(fieldPacketPosts.length, 1);
assert.equal(fieldPacketPosts[0].title, "Field kit");
assert.equal(fieldPacketPosts[0].cards.length, 4);
assert.equal(fieldPacketPosts[0].checklists.length, 2);
assert.equal(document.getElementById("field-packet-print").disabled, false);
assert.equal(document.getElementById("field-packet-download").disabled, false);
assert.equal(document.getElementById("field-packet-download-markdown").disabled, false);
assert.equal(document.getElementById("field-packet-download-text").disabled, false);
assert.ok(textOf(document.getElementById("field-print-area")).includes("BOIL WATER FIRST"));
const packetPrints = printCalls;
await trigger(document.getElementById("field-packet-print"), "click");
assert.equal(printCalls, packetPrints + 1);
const packetDownloads = downloads.length;
await trigger(document.getElementById("field-packet-download"), "click");
assert.ok(downloads.length > packetDownloads);
assert.match(downloads[downloads.length - 1], /^Field-kit\.html$/);
await trigger(document.getElementById("field-packet-download-markdown"), "click");
assert.match(downloads[downloads.length - 1], /^Field-kit\.md$/);
assert.equal(downloadPayloads[downloadPayloads.length - 1].text, "# Packet");
assert.match(downloadPayloads[downloadPayloads.length - 1].type, /markdown/);
await trigger(document.getElementById("field-packet-download-text"), "click");
assert.match(downloads[downloads.length - 1], /^Field-kit\.txt$/);
assert.equal(downloadPayloads[downloadPayloads.length - 1].text, "Packet");
assert.match(downloadPayloads[downloadPayloads.length - 1].type, /text\/plain/);
document.getElementById("field-preset-name").value = "Winter kit";
await trigger(document.getElementById("field-preset-save"), "click");
await settle(8);
assert.equal(fieldPresetPosts.length, 1);
assert.equal(fieldPresetPosts[0].name, "Winter kit");
assert.equal(fieldPresetPosts[0].title, "Field kit");
assert.equal(fieldPresetPosts[0].cards.length, 4);
assert.equal(fieldPresetPosts[0].checklists.length, 2);
assert.equal(fieldPresets.length, 1);
assert.equal(document.getElementById("field-preset-select").value, fieldPresets[0].id);
assert.match(document.getElementById("field-preset-note").textContent, /Preset saved: Winter kit\./);
assert.match(document.getElementById("field-preset-summary").textContent, /Preset items: 4 cards, 2 checklists, 0 notes, 0 manuals\. All items are available\./);
document.getElementById("field-preset-name").value = "Summer kit";
await trigger(document.getElementById("field-preset-save"), "click");
await settle(8);
assert.equal(fieldPresetPosts.length, 2);
assert.equal(fieldPresetPosts[1].id, fieldPresets[0].id);
assert.equal(fieldPresetPosts[1].name, "Summer kit");
assert.equal(fieldPresets.length, 1);
assert.equal(fieldPresets[0].name, "Summer kit");
assert.equal(document.getElementById("field-preset-select").value, fieldPresets[0].id);
assert.match(document.getElementById("field-preset-note").textContent, /Preset saved: Summer kit\./);
const packetOptionInputs = inputsIn(document.getElementById("field-packet-options")).concat(inputsIn(document.getElementById("field-packet-library-options")));
packetOptionInputs.forEach((input) => { input.checked = false; });
document.getElementById("field-packet-title").value = "Changed title";
document.getElementById("field-packet-manual-lines").value = "5";
await trigger(document.getElementById("field-preset-use"), "click");
await settle(10);
assert.equal(fieldPacketPosts.length, 2);
assert.equal(fieldPacketPosts[1].title, "Field kit");
assert.equal(fieldPacketPosts[1].cards.length, 4);
assert.equal(fieldPacketPosts[1].checklists.length, 2);
assert.equal(fieldPacketPosts[1].manual_lines, 25);
assert.equal(document.getElementById("field-packet-title").value, "Field kit");
assert.match(document.getElementById("field-preset-note").textContent, /Preset loaded: Summer kit\./);
assert.equal(inputsIn(document.getElementById("field-packet-options")).every((input) => input.checked), true);
const presetDeletesBefore = fieldPresetDeletes.length;
await trigger(document.getElementById("field-preset-delete"), "click");
await settle(8);
assert.equal(fieldPresetDeletes.length, presetDeletesBefore + 1);
assert.equal(fieldPresetDeletes[fieldPresetDeletes.length - 1].confirm, true);
assert.equal(fieldPresets.length, 0);
assert.equal(document.getElementById("field-preset-select").value, "");
assert.match(document.getElementById("field-preset-note").textContent, /Preset deleted: Summer kit\./);
assert.match(document.getElementById("field-preset-summary").textContent, /Choose a saved preset/);
const notePresetInput = inputsIn(document.getElementById("field-packet-library-options")).find((input) => input.dataset.packetKind === "note");
assert.ok(notePresetInput);
notePresetInput.checked = true;
document.getElementById("field-preset-name").value = "Stale private kit";
await trigger(document.getElementById("field-preset-save"), "click");
await settle(8);
assert.equal(fieldPresets.length, 1);
assert.equal(fieldPresets[0].private_items, true);
document.getElementById("field-packet-library-options").children = [];
const packetPostsBeforeStalePreset = fieldPacketPosts.length;
await trigger(document.getElementById("field-preset-use"), "click");
await settle(10);
assert.equal(fieldPacketPosts.length, packetPostsBeforeStalePreset);
assert.match(document.getElementById("field-preset-error").textContent, /not available now.*note/i);
const stalePresetPostsBeforeSave = fieldPresetPosts.length;
document.getElementById("field-preset-name").value = "Stale private kit edited";
await trigger(document.getElementById("field-preset-save"), "click");
await settle(10);
assert.equal(fieldPresetPosts.length, stalePresetPostsBeforeSave);
assert.match(document.getElementById("field-preset-error").textContent, /not available now.*note/i);
await trigger(packetPanel, "toggle");
await settle(10);
assert.ok(textOf(document.getElementById("field-packet-library-options")).includes("Water note"));
await trigger(document.getElementById("lock-now"), "click");
await settle(10);
assert.ok(!textOf(document.getElementById("field-packet-library-options")).includes("Water note"));
assert.equal(document.getElementById("field-preset-select").value, "");
assert.ok(textOf(document.getElementById("field-preset-select")).includes("No saved presets"));
assert.equal(document.getElementById("field-preset-delete").disabled, true);
assert.equal(lockPosts[lockPosts.length - 1].reason, "manual");
assert.match(document.getElementById("lock-history").textContent, /Last locked .*\(manual lock\)\./);
assert.equal(document.getElementById("lock-overlay-meta").hidden, false);
assert.match(document.getElementById("lock-overlay-meta").textContent, /Last locked .*\(manual lock\)\./);
assert.equal(document.getElementById("field-packet-download").disabled, true);
assert.equal(document.getElementById("field-packet-download-markdown").disabled, true);
assert.equal(document.getElementById("field-packet-download-text").disabled, true);
libraryData.notes.push({ path: "notes/new.md", title: "New note", tags: ["new"], preview: "Fresh note.", updated_at: "2026-01-02T00:00:00Z" });
await trigger(packetPanel, "toggle");
await settle(10);
assert.ok(textOf(document.getElementById("field-packet-library-options")).includes("New note"));
libraryData.notes = libraryData.notes.filter((note) => note.path !== "notes/new.md");
await trigger(packetPanel, "toggle");
await settle(10);
assert.ok(!textOf(document.getElementById("field-packet-library-options")).includes("New note"));
fieldModeFails = true;
await trigger(document.getElementById("field-refresh"), "click");
assert.equal(document.getElementById("field-voice-status").textContent, "Not available");
assert.match(document.getElementById("field-error").textContent, /field mode failed|could not load/i);
fieldModeFails = false;

await trigger(navLearn, "click");
await settle(25);
assert.equal(window.location.hash, "#learn");
const progressBox = document.getElementById("learn-progress-list");
assert.ok(textOf(progressBox).includes("Lockout order"));
const markFixed = findButton(progressBox, "Mark fixed");
assert.ok(markFixed);
await trigger(markFixed, "click");
assert.deepEqual(weakClearPosts[weakClearPosts.length - 1], { topic_id: "electrical-safety", weak_key: "lockout" });
const reviewList = document.getElementById("learn-review-list");
assert.ok(textOf(reviewList).includes("Water safety"));
const postpone = findButton(reviewList, "Postpone");
assert.ok(postpone);
await trigger(postpone, "click");
assert.deepEqual(reviewPostponePosts[reviewPostponePosts.length - 1], { topic_id: "electrical-safety", days: 1 });
const practiceTopic = document.getElementById("learn-practice-topic");
const practiceGame = document.getElementById("learn-practice-game");
practiceTopic.value = "electrical-safety";
practiceGame.value = "review-remix";
practiceGame.options = [];
const practiceCount = practicePosts.length;
await trigger(document.getElementById("learn-practice-start"), "click");
assert.equal(practicePosts.length, practiceCount + 1);
assert.deepEqual(practicePosts[practicePosts.length - 1], { limit: 4, topic_id: "electrical-safety", game_type: "review-remix" });
const customBox = document.getElementById("learn-custom-topics");
assert.ok(textOf(customBox).includes("Rainwater harvesting"));
const archiveButton = findButton(customBox, "Archive");
assert.ok(archiveButton);
await trigger(archiveButton, "click");
assert.equal(topicActionPosts[topicActionPosts.length - 1].url, "/api/learning/topic/archive");
assert.deepEqual(topicActionPosts[topicActionPosts.length - 1].body, { topic_id: "custom-water", archived: true });

await trigger(navLibrary, "click");
await settle(25);
assert.equal(window.location.hash, "#library");
const notesBox = document.getElementById("library-notes");
assert.ok(textOf(notesBox).includes("Water note"));
const editNote = findButton(notesBox, "Edit");
assert.ok(editNote);
noteReadFails = true;
await trigger(editNote, "click");
await settle(12);
assert.match(document.getElementById("library-error").textContent, /read failed|could not be loaded/i);
assert.equal(document.getElementById("library-note-title").value, "");
assert.equal(document.getElementById("library-note-text").value, "");
assert.equal(document.getElementById("library-note-cancel").hidden, true);
noteReadFails = false;
await trigger(editNote, "click");
assert.equal(document.getElementById("library-note-title").value, "Water note");
assert.equal(document.getElementById("library-note-tags").value, "water, tools");
assert.ok(String(document.getElementById("library-note-text").value).includes("Boil water"));
assert.equal(document.getElementById("library-note-related").hidden, false);
assert.ok(textOf(document.getElementById("library-note-related")).includes("Water safety"));
document.getElementById("library-note-title").value = "Water note edited";
const noteForm = document.getElementById("library-note-form");
await trigger(noteForm, "submit", { target: noteForm });
assert.equal(libraryNoteUpdates.length, 1);
assert.equal(libraryNoteUpdates[0].title, "Water note edited");
assert.deepEqual(libraryNoteUpdates[0].tags, ["water", "tools"]);
assert.equal(libraryNoteUpdates[0].expected_version, "v1");
const deleteNote = findButton(notesBox, "Delete");
assert.ok(deleteNote);
await trigger(deleteNote, "click");
assert.equal(libraryNoteDeletes[0].path, "notes/water.md");
const conflictEdit = findButton(notesBox, "Edit");
assert.ok(conflictEdit);
await trigger(conflictEdit, "click");
noteConflict = true;
document.getElementById("library-note-title").value = "Conflict edit";
await trigger(noteForm, "submit", { target: noteForm });
assert.equal(document.getElementById("library-note-conflict").hidden, false);
assert.match(document.getElementById("library-note-conflict").textContent, /changed since you opened/i);
assert.equal(document.getElementById("library-note-conflict-actions").hidden, false);
noteConflict = false;
await trigger(document.getElementById("library-note-cancel"), "click");
assert.equal(document.getElementById("library-note-conflict").hidden, true);
trashData.items = [{ id: "trash-note-1", kind: "note", title: "Water note", detail: "deleted note", deleted_at: "2026-01-01T00:00:00Z" }];
trashData.count = 1;
await trigger(document.getElementById("trash-refresh"), "click");
await settle(8);
assert.ok(textOf(document.getElementById("trash-list")).includes("Water note"));
const restoreTrash = findButton(document.getElementById("trash-list"), "Restore");
assert.ok(restoreTrash);
await trigger(restoreTrash, "click");
await settle(8);
assert.equal(trashRestorePosts.length, 1);
assert.equal(trashRestorePosts[0].id, "trash-note-1");
trashData.items = [{ id: "trash-chat-1", kind: "chat", title: "Saved chat", detail: "1 message", deleted_at: "2026-01-01T00:00:00Z" }];
savedChatHistory = [{ role: "user", content: "Restored chat question" }];
await trigger(document.getElementById("trash-refresh"), "click");
await settle(8);
const restoreChat = findButton(document.getElementById("trash-list"), "Restore");
assert.ok(restoreChat);
await trigger(restoreChat, "click");
await settle(10);
assert.equal(trashRestorePosts.length, 2);
assert.equal(trashRestorePosts[1].id, "trash-chat-1");
assert.ok(textOf(document.getElementById("chat-messages")).includes("Restored chat question"));
assert.match(document.getElementById("chat-memory-label").textContent, /1 of 20 messages/);
const batchForm = document.getElementById("library-manual-batch-form");
document.getElementById("library-manual-batch-paths").value = "C:\\manuals\\one.pdf\nC:\\manuals\\folder";
await trigger(batchForm, "submit", { target: batchForm });
assert.equal(batchImportPosts.length, 1);
assert.equal(batchImportPosts[0].paths.length, 2);
assert.ok(document.getElementById("library-manual-batch-note").textContent.includes("Imported 1 item"));

await trigger(navCoding, "click");
await settle(25);
assert.equal(window.location.hash, "#coding");
assert.ok(gitCalls >= 1);
assert.match(document.getElementById("coding-git-summary").textContent, /main/);
assert.ok(textOf(document.getElementById("coding-git-status")).includes("app.py"));
assert.ok(textOf(document.getElementById("coding-git-commits")).includes("Initial commit"));
const fileBox = document.getElementById("coding-file-list");
assert.equal(fileBox.children.length, 2);
await trigger(fileBox.children[0], "click");
assert.equal(codingReadPosts[0].path, "README.md");
assert.ok(String(document.getElementById("coding-editor").value).includes("print('hi')"));
promptReply = "renamed.md";
await trigger(document.getElementById("coding-file-rename"), "click");
assert.equal(codingRenamePosts[0].path, "README.md");
assert.equal(codingRenamePosts[0].new_path, "renamed.md");
assert.equal(codingRenamePosts[0].confirm, true);
promptReply = null;
await trigger(document.getElementById("coding-file-delete"), "click");
assert.equal(codingDeletePosts[0].path, "renamed.md");
assert.equal(codingDeletePosts[0].confirm, true);
const pendingBox = document.getElementById("coding-workbench-pending");
const reviewProposal = findButton(pendingBox, "Review");
assert.ok(reviewProposal);
await trigger(reviewProposal, "click");
assert.equal(document.getElementById("coding-workbench-result").hidden, false);
assert.ok(textOf(document.getElementById("coding-workbench-result")).includes("Add a safety check"));
assert.ok(all.some((node) => node.className.split(/\s+/).includes("diff-add")));
assert.ok(all.some((node) => node.className.split(/\s+/).includes("diff-del")));
const downloadsBefore = downloads.length;
await trigger(document.getElementById("coding-workbench-export"), "click");
assert.ok(downloads.length > downloadsBefore);
assert.match(downloads[downloads.length - 1], /^offgrid-workbench-/);

await trigger(navSystem, "click");
await settle(40);
assert.equal(window.location.hash, "#system");
assert.match(document.getElementById("backup-status-line").textContent, /Changes since last backup: none/);
const localForm = document.getElementById("local-endpoint-form");
const localEnabled = document.getElementById("local-endpoint-enabled");
const localUrl = document.getElementById("local-endpoint-url");
const localModel = document.getElementById("local-endpoint-model");
const peerAllow = document.getElementById("peer-allow");
const peerMode = document.getElementById("peer-mode");
const peerOverride = document.getElementById("peer-local-override");
assert.equal(localEnabled.checked, false);
assert.equal(peerAllow.disabled, false);
assert.match(document.getElementById("local-endpoint-status").textContent, /Off/);
assert.equal(peerOverride.hidden, true);
assert.match(document.getElementById("control-route-value").textContent, /Embedded local model/);
assert.match(document.getElementById("control-route-note").textContent, /Loaded on demand/);
peerSettingsData.last_source = { kind: "local_endpoint", name: "muse-glimmer-1.5" };
localEnabled.checked = true;
await trigger(localEnabled, "change");
assert.equal(peerAllow.disabled, true);
assert.equal(peerMode.disabled, true);
assert.equal(peerOverride.hidden, false);
localUrl.value = "http://127.0.0.1:11434/v1";
localModel.value = "muse-glimmer-1.5";
await trigger(localForm, "submit", { target: localForm });
assert.equal(peerSettingsPosts.length, 1);
assert.deepEqual(peerSettingsPosts[0], {
  local_endpoint_enabled: true,
  local_endpoint_url: "http://127.0.0.1:11434/v1",
  local_endpoint_model: "muse-glimmer-1.5",
});
assert.equal(localEnabled.checked, true);
assert.equal(localUrl.value, "http://127.0.0.1:11434/v1");
assert.match(document.getElementById("local-endpoint-status").textContent, /Active route: loopback endpoint/);
assert.match(document.getElementById("local-endpoint-status").textContent, /do not cover it/);
assert.match(document.getElementById("peer-status").textContent, /LAN peer settings are not used while the loopback endpoint is on/);
assert.match(
  document.getElementById("peer-status").textContent,
  /Last reply: external loopback endpoint model muse-glimmer-1.5 \(not covered by embedded guard or proof\)/,
);
assert.match(
  document.getElementById("chat-route-note").textContent,
  /Loopback endpoint: muse-glimmer-1.5 \(external; not covered by embedded guard or proof\)/,
);
assert.match(
  document.getElementById("model-pill").textContent,
  /Model: loopback endpoint · muse-glimmer-1.5 \(external\) · not guarded/,
);
assert.match(
  document.getElementById("chip-model").textContent,
  /Model: loopback endpoint · muse-glimmer-1.5 \(external\)/,
);
assert.match(document.getElementById("control-route-value").textContent, /Loopback endpoint \(external\)/);
assert.match(document.getElementById("control-route-note").textContent, /muse-glimmer-1\.5 · not covered by embedded guard or proof/);
await trigger(document.getElementById("local-endpoint-check"), "click");
assert.equal(localCheckPosts.length, 1);
assert.deepEqual(localCheckPosts[0], {
  local_endpoint_url: "http://127.0.0.1:11434/v1",
  local_endpoint_model: "muse-glimmer-1.5",
});
assert.match(
  document.getElementById("local-endpoint-check-note").textContent,
  /lists muse-glimmer-1\.5\. · Model listed: muse-glimmer-1\.5 · 2 model\(s\) listed · Last checked: /,
);
assert.equal(document.getElementById("local-endpoint-use").hidden, false);
assert.equal(document.getElementById("local-endpoint-models-toggle").hidden, false);
assert.equal(document.getElementById("local-endpoint-models").hidden, true);
assert.equal(buttonsIn(document.getElementById("local-endpoint-models")).length, 0);

// The last check result stays through navigation until a field changes.
await trigger(navHome, "click");
await trigger(navSystem, "click");
await settle(20);
assert.match(
  document.getElementById("local-endpoint-check-note").textContent,
  /lists muse-glimmer-1\.5\. · Model listed: muse-glimmer-1\.5 · 2 model\(s\) listed · Last checked: /,
);

// Unsaved endpoint edits and their check survive a background refresh. A
// background refresh does not reset the unsaved enable checkbox either.
localUrl.value = "http://127.0.0.1:11436/v1";
await trigger(localUrl, "input");
localEnabled.checked = false;
await trigger(localEnabled, "change");
await trigger(document.getElementById("local-endpoint-check"), "click");
assert.match(document.getElementById("local-endpoint-check-note").textContent, /lists muse-glimmer-1\.5/);
assert.equal(document.getElementById("local-endpoint-use").hidden, false);
await trigger(navHome, "click");
await trigger(navSystem, "click");
await settle(20);
assert.equal(localUrl.value, "http://127.0.0.1:11436/v1");
assert.equal(localEnabled.checked, false);
assert.match(document.getElementById("local-endpoint-check-note").textContent, /Model listed: muse-glimmer-1\.5/);
assert.equal(document.getElementById("local-endpoint-use").hidden, false);
localEnabled.checked = true;
await trigger(localEnabled, "change");

// Saving replaces the form, and a later saved change clears a stale check.
await trigger(localForm, "submit", { target: localForm });
assert.equal(peerSettingsPosts.length, 2);
assert.deepEqual(peerSettingsPosts[1], {
  local_endpoint_enabled: true,
  local_endpoint_url: "http://127.0.0.1:11436/v1",
  local_endpoint_model: "muse-glimmer-1.5",
});
assert.match(document.getElementById("local-endpoint-check-note").textContent, /Model listed: muse-glimmer-1\.5/);
peerSettingsData = {
  ...peerSettingsData,
  local_endpoint_url: "http://127.0.0.1:11438/v1",
  local_endpoint: { ...(peerSettingsData.local_endpoint || {}), url: "http://127.0.0.1:11438/v1" },
};
await trigger(document.getElementById("refresh-view"), "click");
await settle(20);
assert.equal(localUrl.value, "http://127.0.0.1:11438/v1");
assert.equal(document.getElementById("local-endpoint-check-note").textContent, "");
assert.equal(document.getElementById("local-endpoint-use").hidden, true);
peerSettingsData = {
  ...peerSettingsData,
  local_endpoint_url: "http://127.0.0.1:11434/v1",
  local_endpoint: { ...(peerSettingsData.local_endpoint || {}), url: "http://127.0.0.1:11434/v1" },
};
await trigger(document.getElementById("refresh-view"), "click");
await settle(20);
assert.equal(localUrl.value, "http://127.0.0.1:11434/v1");

// A check that is still running when a background refresh arrives still shows.
localUrl.value = "http://127.0.0.1:11436/v1";
await trigger(localUrl, "input");
holdNextLocalCheck = true;
releaseHeldLocalCheck = null;
const refreshedCheckClick = document.getElementById("local-endpoint-check").dispatch("click");
await settle(4);
assert.equal(holdNextLocalCheck, false);
assert.equal(typeof releaseHeldLocalCheck, "function");
await trigger(navHome, "click");
await trigger(navSystem, "click");
await settle(20);
releaseHeldLocalCheck();
await refreshedCheckClick;
await settle(6);
assert.equal(localUrl.value, "http://127.0.0.1:11436/v1");
assert.match(document.getElementById("local-endpoint-check-note").textContent, /Model listed: muse-glimmer-1\.5/);
assert.equal(document.getElementById("local-endpoint-use").hidden, false);
localUrl.value = "http://127.0.0.1:11434/v1";
await trigger(localUrl, "input");

// A check that returns after a field edit does not show a stale result.
localUrl.value = "http://127.0.0.1:11437/v1";
holdNextLocalCheck = true;
releaseHeldLocalCheck = null;
const pendingCheckClick = document.getElementById("local-endpoint-check").dispatch("click");
await settle(4);
assert.equal(holdNextLocalCheck, false);
assert.equal(typeof releaseHeldLocalCheck, "function");
localUrl.value = "http://127.0.0.1:11436/v1";
await trigger(localUrl, "input");
releaseHeldLocalCheck();
await pendingCheckClick;
await settle(6);
assert.equal(document.getElementById("local-endpoint-check-note").textContent, "");
assert.equal(document.getElementById("local-endpoint-use").hidden, true);
assert.equal(document.getElementById("local-endpoint-check").disabled, false);
localUrl.value = "http://127.0.0.1:11434/v1";

await trigger(document.getElementById("local-endpoint-check"), "click");
assert.match(document.getElementById("local-endpoint-check-note").textContent, /Model listed: muse-glimmer-1\.5/);

// Show models on demand and let the user pick one instead of typing it.
const modelsBox = document.getElementById("local-endpoint-models");
await trigger(document.getElementById("local-endpoint-models-toggle"), "click");
assert.equal(document.getElementById("local-endpoint-models").hidden, false);
assert.match(document.getElementById("local-endpoint-models-toggle").textContent, /Hide models/);
assert.equal(buttonsIn(modelsBox).length, 2);
await trigger(document.getElementById("local-endpoint-models-toggle"), "click");
assert.equal(document.getElementById("local-endpoint-models").hidden, true);
assert.equal(buttonsIn(modelsBox).length, 0);
await trigger(document.getElementById("local-endpoint-models-toggle"), "click");
assert.equal(document.getElementById("local-endpoint-models").hidden, false);
assert.equal(buttonsIn(modelsBox).length, 2);
assert.ok(textOf(modelsBox).includes("muse-glimmer-1.5:latest"));
assert.ok(textOf(modelsBox).includes("other-model"));
const pickModel = findButton(modelsBox, "muse-glimmer-1.5:latest");
assert.ok(pickModel);
await trigger(pickModel, "click");
assert.equal(localModel.value, "muse-glimmer-1.5:latest");
assert.match(document.getElementById("local-endpoint-check-note").textContent, /Selected model name: muse-glimmer-1\.5:latest/);
assert.equal(document.getElementById("local-endpoint-models-toggle").hidden, true);
assert.equal(document.getElementById("local-endpoint-use").hidden, true);

// Use this endpoint fills the checked values and turns on the checkbox.
localUrl.value = "http://127.0.0.1:11434/v1/";
await trigger(document.getElementById("local-endpoint-check"), "click");
assert.equal(localCheckPosts[localCheckPosts.length - 1].local_endpoint_model, "muse-glimmer-1.5:latest");
assert.match(document.getElementById("local-endpoint-check-note").textContent, /Model listed: muse-glimmer-1\.5:latest/);
assert.equal(document.getElementById("local-endpoint-use").hidden, false);
localEnabled.checked = false;
await trigger(localEnabled, "change");
await trigger(document.getElementById("local-endpoint-use"), "click");
assert.equal(localEnabled.checked, true);
assert.equal(localUrl.value, "http://127.0.0.1:11434/v1");
assert.equal(localModel.value, "muse-glimmer-1.5:latest");
assert.match(document.getElementById("local-endpoint-status").textContent, /Endpoint selected\. Save loopback endpoint settings to turn it on\./);
assert.equal(peerAllow.disabled, true);

// A missing model name shows close matches and hides the Use button.
localModel.value = "muse-glimmer-1.6";
await trigger(document.getElementById("local-endpoint-check"), "click");
assert.match(document.getElementById("local-endpoint-check-note").textContent, /Model not listed: muse-glimmer-1\.6/);
assert.match(document.getElementById("local-endpoint-check-note").textContent, /Close matches: muse-glimmer-1\.5:latest/);
assert.equal(document.getElementById("local-endpoint-use").hidden, true);
localModel.value = "muse-glimmer-1.5";
localUrl.value = "http://127.0.0.1:11435/v1";
await trigger(localUrl, "input");
assert.equal(document.getElementById("local-endpoint-check-note").textContent, "");
assert.equal(document.getElementById("local-endpoint-use").hidden, true);
assert.equal(document.getElementById("local-endpoint-models-toggle").hidden, true);
localUrl.value = "http://127.0.0.1:11434/v1";
document.getElementById("local-endpoint-setup-unix").textContent =
  "OLLAMA_HOST=127.0.0.1:11434 ollama serve";
document.getElementById("local-endpoint-setup-windows").textContent =
  "$env:OLLAMA_HOST=\"127.0.0.1:11434\"; ollama serve";
document.getElementById("local-endpoint-setup-pull").textContent = "ollama pull muse-glimmer-1.5";
await trigger(document.getElementById("local-endpoint-copy-unix"), "click");
await trigger(document.getElementById("local-endpoint-copy-windows"), "click");
await trigger(document.getElementById("local-endpoint-copy-pull"), "click");
assert.equal(copiedTexts.length, 3);
assert.equal(copiedTexts[0], "OLLAMA_HOST=127.0.0.1:11434 ollama serve");
assert.equal(copiedTexts[1], "$env:OLLAMA_HOST=\"127.0.0.1:11434\"; ollama serve");
assert.equal(copiedTexts[2], "ollama pull muse-glimmer-1.5");
assert.match(document.getElementById("local-endpoint-copy-note").textContent, /Pull command copied/);
// Copy fallback when navigator.clipboard is missing uses the textarea path.
fakeNavigator.clipboard = undefined;
execCommandCalls = 0;
execCommandResult = true;
fallbackCopiedTexts.length = 0;
await trigger(document.getElementById("local-endpoint-copy-pull"), "click");
assert.equal(execCommandCalls, 1);
assert.deepEqual(fallbackCopiedTexts, ["ollama pull muse-glimmer-1.5"]);
assert.match(document.getElementById("local-endpoint-copy-note").textContent, /Pull command copied/);
assert.ok(!document.body.children.some((child) => child.tagName === "TEXTAREA"));
fakeNavigator.clipboard = {
  writeText: async (text) => {
    copiedTexts.push(String(text || ""));
  },
};
execCommandResult = false;
assert.equal(peerOverride.hidden, false);
assert.equal(peerAllow.disabled, true);
const peerForm = document.getElementById("peer-form");
await trigger(peerForm, "submit", { target: peerForm });
assert.match(document.getElementById("peer-error").textContent, /Turn off the loopback/);
assert.equal(peerSettingsPosts.length, 2);
peerSettingsFail = "the loopback endpoint host must be 127.0.0.1, localhost or ::1";
localUrl.value = "http://192.168.1.50:11434/v1";
await trigger(localForm, "submit", { target: localForm });
assert.equal(peerSettingsPosts.length, 3);
assert.match(document.getElementById("local-endpoint-error").textContent, /loopback endpoint host must be/);
assert.equal(document.getElementById("local-endpoint-error").hidden, false);
peerSettingsFail = "";
peerSettingsData.local_endpoint_error = "the loopback endpoint host must be 127.0.0.1, localhost or ::1";
peerSettingsData.local_endpoint = {
  ...(peerSettingsData.local_endpoint || {}),
  enabled: true,
  active: true,
  error: peerSettingsData.local_endpoint_error,
};
await trigger(navSystem, "click");
assert.match(document.getElementById("chat-route-note").textContent, /needs attention: the loopback endpoint host must be/);
assert.match(document.getElementById("model-pill").textContent, /Model: loopback endpoint · needs attention \(external\) · not guarded/);
assert.match(document.getElementById("control-route-value").textContent, /Loopback endpoint · needs attention/);
assert.match(document.getElementById("control-route-note").textContent, /not covered by embedded guard or proof/);
localEnabled.checked = false;
await trigger(localEnabled, "change");
assert.equal(peerAllow.disabled, false);
assert.equal(peerOverride.hidden, true);
await trigger(localForm, "submit", { target: localForm });
assert.equal(peerSettingsPosts.length, 4);
assert.deepEqual(peerSettingsPosts[3], { local_endpoint_enabled: false });
assert.match(document.getElementById("chat-route-note").textContent, /Model route: embedded local model/);
assert.doesNotMatch(document.getElementById("model-pill").textContent, /loopback endpoint/i);
assert.match(document.getElementById("control-route-value").textContent, /Embedded local model/);
assert.match(document.getElementById("control-route-note").textContent, /Loaded on demand/);

// Refresh reloads peer settings and updates the Control route card and chat note.
await trigger(navControl, "click");
await settle(40);
assert.match(document.getElementById("control-route-value").textContent, /Embedded local model/);
peerSettingsData = {
  ...peerSettingsData,
  local_endpoint_enabled: true,
  local_endpoint_url: "http://127.0.0.1:11434/v1",
  local_endpoint_model: "muse-glimmer-1.5",
  local_endpoint_error: "",
  active_route: "local_endpoint",
  description: "Loopback local-model endpoint is active.",
  local_endpoint: {
    enabled: true,
    active: true,
    url: "http://127.0.0.1:11434/v1",
    model: "muse-glimmer-1.5",
    error: "",
    limits: [],
  },
};
const peerGetsBeforeRefresh = peerSettingsGets;
await trigger(document.getElementById("refresh-view"), "click");
await settle(60);
assert.ok(peerSettingsGets > peerGetsBeforeRefresh, "Refresh did not reload peer settings");
assert.match(document.getElementById("control-route-value").textContent, /Loopback endpoint \(external\)/);
assert.match(document.getElementById("control-route-note").textContent, /muse-glimmer-1\.5/);
assert.match(document.getElementById("chat-route-note").textContent, /Loopback endpoint: muse-glimmer-1\.5/);
peerSettingsData.local_endpoint_enabled = false;
peerSettingsData.local_endpoint_url = "";
peerSettingsData.local_endpoint_model = "";
peerSettingsData.active_route = "embedded";
peerSettingsData.description = "model router: mode=embedded, LAN peer use off";
peerSettingsData.local_endpoint = { enabled: false, active: false, url: "", model: "", error: "", limits: [] };
await trigger(document.getElementById("system-readiness-run"), "click");
assert.equal(readinessCalls.length, 1);
assert.ok(textOf(document.getElementById("system-readiness-list")).includes("Limits are saved."));
assert.match(document.getElementById("system-readiness-note").textContent, /Ready/);
await trigger(document.getElementById("privacy-refresh"), "click");
assert.equal(privacyCalls.length, 1);
assert.ok(textOf(document.getElementById("privacy-areas")).includes("Command Center state"));
assert.ok(textOf(document.getElementById("privacy-notes")).includes("No telemetry."));
assert.ok(document.getElementById("backup-schedule-line").textContent.includes("40 days ago"));
assert.ok(document.getElementById("backup-schedule-line").textContent.includes("Verify a backup again"));
assert.ok(textOf(document.getElementById("backup-schedule-list")).includes("Verified"));
assert.ok(textOf(document.getElementById("backup-schedule-list")).includes("30 days or more"));
assert.ok(textOf(document.getElementById("backup-schedule-list")).includes("verify again"));
const scheduleCallsBeforeVerify = backupScheduleCalls;
document.getElementById("backup-path").value = "C:/backups/test.ogcb";
document.getElementById("backup-passphrase").value = "test passphrase value";
await trigger(document.getElementById("backup-verify"), "click");
assert.equal(backupVerifyPosts.length, 1);
assert.ok(backupScheduleCalls > scheduleCallsBeforeVerify);
assert.ok(textOf(document.getElementById("backup-result")).includes("Backup verified."));
assert.ok(!document.getElementById("backup-schedule-line").textContent.includes("40 days ago"));
assert.ok(!document.getElementById("backup-schedule-line").textContent.includes("Verify a backup again"));
assert.ok(textOf(document.getElementById("backup-schedule-list")).includes("Verified"));
assert.ok(!textOf(document.getElementById("backup-schedule-list")).includes("verify again"));
const scheduleRowVerify = findButton(document.getElementById("backup-schedule-list"), "Verify");
assert.ok(scheduleRowVerify);
document.getElementById("backup-path").value = "";
document.getElementById("backup-passphrase").value = "stale manual value";
document.getElementById("backup-schedule-passphrase").value = "row passphrase value";
await trigger(scheduleRowVerify, "click");
assert.equal(backupVerifyPosts.length, 2);
assert.equal(backupVerifyPosts[1].path, "/tmp/backups/offgrid-backup-20260101-000000.ocb");
assert.equal(backupVerifyPosts[1].passphrase, "row passphrase value");
assert.equal(document.getElementById("backup-path").value, "/tmp/backups/offgrid-backup-20260101-000000.ocb");
assert.equal(document.getElementById("backup-passphrase").value, "");
assert.ok(textOf(document.getElementById("backup-result")).includes("Backup verified."));
const scheduleRowVerifyAgain = findButton(document.getElementById("backup-schedule-list"), "Verify");
assert.ok(scheduleRowVerifyAgain);
document.getElementById("backup-passphrase").value = "stale manual value";
document.getElementById("backup-schedule-passphrase").value = "";
await trigger(scheduleRowVerifyAgain, "click");
assert.equal(backupVerifyPosts.length, 2);
assert.equal(document.getElementById("backup-passphrase").value, "");
assert.ok(textOf(document.getElementById("backup-error")).includes("Enter the backup password first."));
const housekeeping = document.getElementById("model-housekeeping");
assert.ok(textOf(housekeeping).includes("Small model"));
assert.ok(textOf(housekeeping).includes("500 MB"));
assert.ok(textOf(housekeeping).includes("Medium model"));
assert.equal(buttonsIn(housekeeping).length, 2);
assert.ok(document.getElementById("backup-reminder").textContent.includes("Last backup:"));
const removeButton = findButton(housekeeping, "Remove");
assert.ok(removeButton);
await trigger(removeButton, "click");
assert.equal(modelRemovePosts[0].model_key, "0.5b");
assert.equal(modelRemovePosts[0].confirm, true);
await settle(40);
assert.ok(!textOf(housekeeping).includes("Small model"));
assert.ok(textOf(housekeeping).includes("Medium model"));
assert.equal(buttonsIn(housekeeping).length, 1);
const remainingRemove = findButton(housekeeping, "Remove");
assert.ok(remainingRemove);
await trigger(remainingRemove, "click");
assert.equal(modelRemovePosts[1].model_key, "3b");
assert.equal(modelRemovePosts[1].confirm, true);
await settle(40);
assert.equal(buttonsIn(housekeeping).length, 0);
assert.ok(textOf(housekeeping).includes("No local models are on disk."));

await trigger(navSecurity, "click");
await settle(40);
assert.equal(window.location.hash, "#security");
assert.ok(textOf(document.getElementById("security-actions")).includes("Before → after permission details"));
assert.ok(textOf(document.getElementById("security-actions")).includes("Redact secrets"));
assert.ok(textOf(document.getElementById("security-actions")).includes("notes.txt: redact 1 value(s)"));
const historyWrap = document.getElementById("security-ai-fix-history-wrap");
assert.equal(historyWrap.hidden, false);
assert.ok(textOf(document.getElementById("security-ai-fix-history")).includes("Earlier local AI security fix finished."));
assert.ok(textOf(document.getElementById("security-ai-fix-history")).includes("OK tighten permissions"));
assert.equal(buttonsIn(document.getElementById("security-ai-fix-history")).some((button) => textOf(button) === "Undo"), true);
const undoBox = document.getElementById("security-undos");
assert.ok(textOf(undoBox).includes("redact_workspace_secrets"));
const discardButton = findButton(undoBox, "Discard copy");
assert.ok(discardButton);
await trigger(discardButton, "click");
assert.equal(securityActionPosts.length, 1);
assert.equal(securityActionPosts[0].url, "/api/security/actions/discard");
assert.equal(securityActionPosts[0].body.undo_id, "undo-1");
assert.equal(securityActionPosts[0].body.confirm, true);
assert.ok(confirmMessages[confirmMessages.length - 1].includes("Discard this undo copy"));
assert.ok(textOf(document.getElementById("security-undos")).includes("No security actions can be undone"));
assert.equal(buttonsIn(document.getElementById("security-ai-fix-history")).some((button) => textOf(button) === "Undo"), false);
securityData.pending_undos = [
  { undo_id: "undo-damaged", action: "damaged", summary: "Damaged undo copy. Discard it to remove the saved copy.", created_at: "", damaged: true },
];
await trigger(document.getElementById("security-refresh"), "click");
const damagedBox = document.getElementById("security-undos");
assert.ok(textOf(damagedBox).includes("Damaged undo copy"));
assert.equal(buttonsIn(damagedBox).some((button) => textOf(button) === "Undo"), false);
const damagedDiscard = findButton(damagedBox, "Discard copy");
assert.ok(damagedDiscard);
await trigger(damagedDiscard, "click");
assert.equal(securityActionPosts.length, 2);
assert.equal(securityActionPosts[1].url, "/api/security/actions/discard");
assert.equal(securityActionPosts[1].body.undo_id, "undo-damaged");
assert.ok(textOf(document.getElementById("security-undos")).includes("No security actions can be undone"));
const securityFixButton = document.getElementById("security-ai-fix");
assert.equal(securityFixButton.hidden, false);
assert.equal(securityFixButton.disabled, false);
assert.ok(textOf(document.getElementById("security-ai-fix-note")).includes("Issues found"));
await trigger(securityFixButton, "click");
assert.equal(securityAutofixPosts.length, 1);
assert.equal(securityAutofixPosts[0].confirm, true);
assert.deepEqual(securityAutofixPosts[0].actions, ["tighten_permissions"]);
const fixConfirm = confirmMessages.slice().find((message) => /Start the local AI on fixing security issues/.test(message));
assert.ok(fixConfirm);
assert.ok(/tighten private file permissions/.test(fixConfirm));
assert.equal(securityFixButton.hidden, false);
assert.equal(securityFixButton.disabled, false);
assert.ok(textOf(document.getElementById("security-ai-fix-result")).includes("Local AI security fix finished"));
assert.ok(textOf(document.getElementById("security-ai-fix-result")).includes("tighten permissions"));
assert.ok(textOf(document.getElementById("security-ai-fix-result")).includes("Next steps"));
assert.ok(textOf(document.getElementById("security-ai-fix-result")).includes("Review local warnings."));
assert.ok(textOf(document.getElementById("security-ai-fix-note")).includes("Last run"));
assert.ok(textOf(document.getElementById("security-ai-fix-history")).includes("Local AI security fix finished: 1 safe fix(es) applied; 1 issue(s) still need review."));
assert.equal(buttonsIn(document.getElementById("security-ai-fix-history")).some((button) => textOf(button) === "Undo"), true);
const securityDownloadsBefore = downloads.length;
await trigger(document.getElementById("security-export-report"), "click");
assert.ok(downloads.length > securityDownloadsBefore);
assert.ok(downloadPayloads[downloadPayloads.length - 1].text.includes("Latest AI security fix run"));
assert.ok(downloadPayloads[downloadPayloads.length - 1].text.includes("Review local warnings."));
assert.ok(downloadPayloads[downloadPayloads.length - 1].text.includes("Past AI security fix runs"));
assert.match(downloads[downloads.length - 1], /^offgrid-security-report-/);
const clearHistoryButton = document.getElementById("security-ai-fix-history-clear");
assert.ok(clearHistoryButton);
const confirmsBeforeClear = confirmMessages.length;
await trigger(clearHistoryButton, "click");
assert.equal(securityHistoryClearPosts.length, 1);
assert.equal(securityHistoryClearPosts[0].confirm, true);
assert.ok(confirmMessages.slice(confirmsBeforeClear).some((message) => /Clear the saved fix run history/.test(message)));
assert.equal(historyWrap.hidden, true);
assert.ok(textOf(document.getElementById("security-ai-fix-result")).includes("Local AI security fix finished"));
securityAutofixStored = false;
await trigger(securityFixButton, "click");
assert.ok(textOf(document.getElementById("security-ai-fix-result")).includes("Fixed local issues without saving."));
assert.ok(textOf(document.getElementById("security-ai-fix-result")).includes("report not saved"));
assert.ok(textOf(document.getElementById("security-ai-fix-result")).includes("Next steps"));
securityAutofixStored = true;
securityData.has_issues = false;
securityData.autofix_actions = [];
securityData.review.overall = "ok";
await trigger(document.getElementById("security-refresh"), "click");
assert.equal(securityFixButton.hidden, true);
assert.equal(securityFixButton.disabled, true);
assert.ok(textOf(document.getElementById("security-ai-fix-note")).includes("No open security issues"));
const droneDownloadsBefore = downloads.length;
await trigger(document.getElementById("drones-export-report"), "click");
assert.ok(downloads.length > droneDownloadsBefore);
assert.match(downloads[downloads.length - 1], /^offgrid-drone-report-/);

await trigger(navHub, "click");
await settle(25);
assert.equal(window.location.hash, "#hub");
const hubEventsBox = document.getElementById("hub-guard-events");
assert.equal(hubEventsBox.children.length, 15);
assert.equal(document.getElementById("hub-guard-filter-note").textContent, "15 guard events.");
const hubFilter = document.getElementById("hub-guard-filter");
hubFilter.value = "paused";
await trigger(hubFilter, "input");
assert.equal(hubEventsBox.children.length, 5);
assert.equal(document.getElementById("hub-guard-filter-note").textContent, "5 of 15 guard events shown.");
hubFilter.value = "missing";
await trigger(hubFilter, "input");
assert.equal(hubEventsBox.children.length, 1);
assert.ok(textOf(hubEventsBox).includes("No guard events match this filter."));

const searchForm = document.getElementById("global-search-form");
document.getElementById("global-search-input").value = "water";
await trigger(searchForm, "submit", { target: searchForm });
await settle(20);
assert.equal(searchCalls.length, 1);
assert.equal(searchCalls[0], "/api/search?q=water&limit=5");
const searchPanel = document.getElementById("global-search-results");
assert.equal(searchPanel.hidden, false);
assert.ok(textOf(searchPanel).includes("Water field guide"));
assert.ok(findButton(searchPanel, "Water field guide"));
assert.ok(textOf(searchPanel).includes("Private notes and manuals are hidden while locked."));
await trigger(document.getElementById("global-search-close"), "click");
assert.equal(searchPanel.hidden, true);

// A pending search debounce must not reopen the panel after navigation.
const searchInput = document.getElementById("global-search-input");
searchInput.value = "solar";
await trigger(searchInput, "input");
await trigger(navHub, "click");
await settle(260);
assert.equal(window.location.hash, "#hub");
assert.equal(searchPanel.hidden, true);
assert.equal(searchCalls.length, 1);

// A chat stream that never finishes must cancel and keep partial text as timed out.
await trigger(navHome, "click");
const timeoutInput = document.getElementById("home-chat-input");
const timeoutForm = document.getElementById("home-chat-form");
chatStreamStuck = true;
chatStreamPartial = "Partial timeout answer";
const timeoutPostsBefore = chatPosts.length;
const timeoutCancelsBefore = chatCancelPosts.length;
timeoutInput.value = "Timeout with partial";
const partialSend = timeoutForm.dispatch("submit", { target: timeoutForm });
await partialSend;
await settle(15);
assert.equal(chatPosts.length, timeoutPostsBefore + 1);
assert.ok(chatCancelPosts.length > timeoutCancelsBefore);
assert.match(document.getElementById("home-chat-note").textContent, /took too long/);
assert.match(document.getElementById("home-chat-error").textContent, /did not finish in time/);
const timeoutBox = document.getElementById("chat-messages");
assert.match(chatText(timeoutBox)[timeoutBox.children.length - 1], /Partial timeout answer/);
assert.match(chatText(timeoutBox)[timeoutBox.children.length - 1], /timed out/);
assert.equal(document.getElementById("home-chat-send").disabled, false);
chatStreamPartial = "";
const noTextBefore = chatPosts.length;
const noTextCancelsBefore = chatCancelPosts.length;
timeoutInput.value = "Timeout without text";
const emptySend = timeoutForm.dispatch("submit", { target: timeoutForm });
await emptySend;
await settle(15);
assert.equal(chatPosts.length, noTextBefore + 1);
assert.ok(chatCancelPosts.length > noTextCancelsBefore);
const emptyBox = document.getElementById("chat-messages");
assert.match(chatText(emptyBox)[emptyBox.children.length - 1], /Timeout without text/);
chatStreamStuck = false;

// --- Drone follow-ups: keep-out zones, weather plan, route picture, live run/stop, scenarios, findings, memory journal, hails, speaker test, talk, presets ---
const scoutMemory = (id, text, pinned, reviewed) => ({ id, at: "2026-12-21T10:00:00Z", kind: "flight", text, pinned, reviewed });
dronesData.run = null;
dronesData.run_active = false;
dronesData.agent_catalog = {
  guides: [],
  presets: [
    { name: "Gate contact", kind: "custom", hint: "Reed switch on a gate: reports open or closed." },
    { name: "Soil moisture", kind: "custom", hint: "Soil probe: reports a moisture percentage." },
  ],
  max_hails: 8,
};
dronesData.missions = [makeDroneMission()];
dronesData.drones = [
  {
    id: "sim-1",
    name: "Scout",
    kind: "simulator",
    capabilities: { speaker: true, microphone: true },
    geofence: { center: { lat: 40.0, lon: -105.0 }, radius_m: 150 },
    keep_out: [{ id: "zone-1", name: "Neighbour's house", lat: 40.0002, lon: -105.0002, radius_m: 30 }],
    person_rule: false,
    agent: { name: "Huginn", role: "Fence watch", style: "calm", traits: ["calm"] },
    agent_memory_count: 2,
    memories: [scoutMemory("mem-1", "Gate sensor is on the north post.", false, true), scoutMemory("mem-2", "One person at the gate; kept back.", false, false)],
    unreviewed_memories: 1,
    hails: [{ id: "hail-1", name: "Gate warning", text: "Stay back from the gate.", created_at: "2026-12-20T09:00:00Z" }],
    attachments: [{ id: "att-1", kind: "camera", name: "Nose camera", notes: "" }],
    attachment_suggestions: [],
  },
  {
    id: "sim-2",
    name: "Silent",
    kind: "simulator",
    capabilities: { speaker: false, microphone: false },
    keep_out: [],
    person_rule: false,
    hails: [{ id: "hail-9", name: "No speaker", text: "Nothing to play here.", created_at: "2026-12-20T09:00:00Z" }],
    memories: [],
    unreviewed_memories: 0,
    attachments: [],
    attachment_suggestions: [],
  },
];
await trigger(navSecurity, "click");
await settle(30);
assert.equal(window.location.hash, "#security");

// Keep-out zones panel: list, add, remove, and the person rule save.
const keepOutList = document.getElementById("keepout-list");
assert.ok(textOf(keepOutList).includes("Neighbour's house"));
assert.equal(document.getElementById("keepout-drone").value, "sim-1");
assert.ok(textOf(document.getElementById("keepout-note")).includes("Person rule is off"));
document.getElementById("keepout-name").value = "Road";
document.getElementById("keepout-lat").value = "40.0004";
document.getElementById("keepout-lon").value = "-105.0001";
document.getElementById("keepout-radius").value = "25";
const keepOutForm = document.getElementById("keepout-form");
await trigger(keepOutForm, "submit", { target: keepOutForm });
assert.equal(droneUpdatePosts.length, 1);
assert.equal(droneUpdatePosts[0].id, "sim-1");
assert.equal(droneUpdatePosts[0].keep_out.length, 2);
assert.equal(droneUpdatePosts[0].keep_out[0].id, "zone-1");
assert.deepEqual(droneUpdatePosts[0].keep_out[1], { name: "Road", lat: 40.0004, lon: -105.0001, radius_m: 25 });
const zoneRows = () => keepOutList.children.filter((child) => String(child.className || "").includes("list-item"));
assert.equal(zoneRows().length, 2);
assert.ok(textOf(zoneRows()[1]).includes("Road"));
await trigger(findButton(zoneRows()[1], "Remove"), "click");
assert.equal(droneUpdatePosts.length, 2);
assert.equal(droneUpdatePosts[1].keep_out.length, 1);
assert.equal(droneUpdatePosts[1].keep_out[0].id, "zone-1");
assert.ok(!textOf(keepOutList).includes("Road"));
document.getElementById("keepout-person-rule").checked = true;
await trigger(document.getElementById("keepout-person-save"), "click");
assert.equal(droneUpdatePosts.length, 3);
assert.deepEqual(droneUpdatePosts[2], { id: "sim-1", person_rule: true });
assert.equal(document.getElementById("keepout-person-rule").checked, true);
assert.ok(textOf(document.getElementById("keepout-note")).includes("Person rule is on"));

// Practice scenarios button.
await trigger(document.getElementById("drones-run-scenarios"), "click");
assert.equal(droneScenarioCalls, 1);
const scenarioBox = document.getElementById("drones-scenarios-result");
assert.equal(scenarioBox.hidden, false);
assert.ok(textOf(scenarioBox).includes("Practice scenarios: 1 of 2 passed."));
assert.ok(textOf(scenarioBox).includes("PASS AI route outside fence refused"));
assert.ok(textOf(scenarioBox).includes("FAIL Low battery returns home"));
assert.equal(document.getElementById("drones-scenarios-error").hidden, true);

// Plan with AI: weather inputs and the offline route picture (with and without a geofence).
document.getElementById("mission-drone").value = "sim-1";
document.getElementById("autofly-goal").value = "Inspect the north fence";
document.getElementById("autofly-wind").value = "3.5";
document.getElementById("autofly-temp").value = "2";
droneAutoflyPlanResponse = { ok: true, mission: makeDroneMission({ id: "mis-ai-1" }) };
const autoflyForm = document.getElementById("autofly-form");
await trigger(autoflyForm, "submit", { target: autoflyForm });
assert.equal(droneAutoflyPlans.length, 1);
assert.deepEqual(droneAutoflyPlans[0], { drone_id: "sim-1", goal: "Inspect the north fence", wind_mps: 3.5, temp_c: 2 });
const autoflyResult = document.getElementById("autofly-result");
assert.equal(autoflyResult.hidden, false);
assert.ok(textOf(autoflyResult).includes("AI mission mis-ai-1"));
assert.ok(textOf(autoflyResult).includes("Weather: wind 3.5 m/s"));
const planPicture = autoflyResult.children.find((child) => String(child.className || "").includes("route-picture"));
assert.ok(planPicture, "the plan result must include the offline route picture");
const planSvg = planPicture.children.find((child) => String(child.tagName || "").toUpperCase() === "SVG");
assert.ok(planSvg);
assert.ok(textOf(planSvg).includes("Home"));
assert.ok(textOf(planSvg).includes("Neighbour's house"));
assert.equal(planSvg.children.filter((child) => String(child.tagName || "").toUpperCase() === "CIRCLE").length, 5);
assert.equal(planSvg.children.filter((child) => String(child.tagName || "").toUpperCase() === "POLYLINE").length, 1);
// A plan for a drone with no geofence and no keep-out zones still draws a picture.
document.getElementById("mission-drone").value = "sim-2";
document.getElementById("autofly-goal").value = "Check the yard";
document.getElementById("autofly-wind").value = "";
document.getElementById("autofly-temp").value = "";
droneAutoflyPlanResponse = { ok: true, mission: { id: "mis-ai-2", drone_id: "sim-2", waypoint_count: 1, waypoints: [{ lat: 40.001, lon: -105.001 }], ai_plan: { summary: "Short hop." } } };
await trigger(autoflyForm, "submit", { target: autoflyForm });
assert.equal(droneAutoflyPlans.length, 2);
assert.equal(droneAutoflyPlans[1].wind_mps, undefined);
const barePicture = autoflyResult.children.find((child) => String(child.className || "").includes("route-picture"));
assert.ok(barePicture);
assert.ok(textOf(barePicture).includes("Home"));
assert.ok(!textOf(barePicture).includes("Neighbour's house"));
document.getElementById("mission-drone").value = "sim-1";

// Live auto-fly run: start, progressive polling, stop, and the finished report.
dronesData.run = null;
dronesData.run_active = false;
droneRunPollQueue = [];
droneAutoflyRunFactory = (body) => ({ run_id: "run-1", mission_id: body.mission_id, state: "running", stopped: false, events: [{ event: "start", mission_id: body.mission_id, waypoint_count: 2 }], result: null, error: "", ok: false });
const missionsBox = document.getElementById("drones-missions");
let flyButton = findButton(missionsBox, "AI auto-fly");
assert.ok(flyButton);
timersArmed = true;
const flyMark = timerSeq;
await trigger(flyButton, "click");
assert.equal(droneAutoflyStarts.length, 1);
assert.deepEqual(droneAutoflyStarts[0], { mission_id: "mis-1", confirm: false });
assert.equal(document.getElementById("autofly-live").hidden, false);
assert.equal(document.getElementById("autofly-live-state").textContent, "running");
assert.equal(document.getElementById("autofly-stop").hidden, false);
assert.ok(textOf(document.getElementById("autofly-live-steps")).includes("Started mission mis-1 (2 waypoint(s))."));
const runningStepRun = {
  ok: true,
  active: true,
  run: {
    run_id: "run-1",
    mission_id: "mis-1",
    state: "running",
    stopped: false,
    ok: false,
    error: "",
    result: null,
    events: [
      { event: "start", mission_id: "mis-1", waypoint_count: 2 },
      { event: "step", step: { step: 1, action: "goto", battery_percent: 88, waypoint: { lat: 40.0006, lon: -105.0006 } }, findings: ["North gate post is broken."], conversation: [{ speaker: "drone", text: "Stay back from the gate." }, { speaker: "nearby", text: "Who is that?" }] },
    ],
  },
};
const stoppedRun = {
  ok: true,
  active: true,
  run: {
    ...JSON.parse(JSON.stringify(runningStepRun.run)),
    stopped: true,
    events: runningStepRun.run.events.concat([{ event: "step", step: { step: 2, action: "user_stop", stop: "user_stop", battery_percent: 87 } }]),
  },
};
const finishedRun = {
  ok: true,
  active: false,
  run: {
    run_id: "run-1",
    mission_id: "mis-1",
    state: "finished",
    stopped: true,
    ok: true,
    error: "",
    events: stoppedRun.run.events.concat([{ event: "finish", ok: true, status: "autofly-returned-home", outcome: { stopped_by_user: true } }]),
    result: {
      ok: true,
      mode: "autofly",
      mission_id: "mis-1",
      preflight: { ok: true, checks: [{ id: "keep_out", label: "Keep-out zones", ok: true, detail: "No keep-out zones are set." }] },
      message: "Auto-fly stopped by the user; the drone returned home. No real drone was contacted.",
      report: {
        mission_id: "mis-1",
        ai_used: true,
        agent: { name: "Huginn", style: "calm" },
        weather: { wind_mps: 3.5, temp_c: 2, battery_multiplier: 1.13 },
        steps: [
          { step: 1, action: "goto", waypoint: { lat: 40.0006, lon: -105.0006 }, battery_percent: 88 },
          { step: 2, action: "user_stop", stop: "user_stop", reason: "the user asked the drone to come home" },
        ],
        findings: ["North gate post is broken."],
        conversation: [{ speaker: "drone", text: "Stay back from the gate.", audio_available: false }],
        notes: [],
        outcome: { waypoints_reached: 1, waypoint_count: 2, battery_after_percent: 87, returned_home: true, stopped_by_user: true, safety_stop: null },
      },
    },
  },
};
droneRunPollQueue = [runningStepRun, stoppedRun, finishedRun];
await flushTimers(1000, flyMark);
assert.deepEqual(droneRunPolls, ["run-1"]);
const liveSteps = document.getElementById("autofly-live-steps");
assert.ok(textOf(liveSteps).includes("Step 1: goto · battery 88%"));
assert.ok(textOf(liveSteps).includes("Finding: North gate post is broken."));
assert.ok(textOf(liveSteps).includes("Drone speaker: Stay back from the gate."));
assert.ok(textOf(liveSteps).includes("Nearby: Who is that?"));
assert.equal(document.getElementById("autofly-live-state").textContent, "running");
assert.equal(document.getElementById("autofly-stop").hidden, false);
await trigger(document.getElementById("autofly-stop"), "click");
assert.equal(droneAutoflyStops.length, 1);
assert.deepEqual(droneAutoflyStops[0], { run_id: "run-1" });
assert.equal(document.getElementById("autofly-live-state").textContent, "stopping");
assert.equal(document.getElementById("autofly-stop").textContent, "Stopping…");
assert.equal(document.getElementById("autofly-stop").disabled, true);
assert.ok(textOf(document.getElementById("autofly-live-note")).includes("Stop requested. The drone will come home."));
await flushTimers(1000, flyMark);
assert.equal(droneRunPolls.length, 2);
assert.equal(document.getElementById("autofly-live-state").textContent, "stopping");
await flushTimers(1000, flyMark);
assert.equal(droneRunPolls.length, 3);
assert.equal(document.getElementById("autofly-live-state").textContent, "finished");
assert.equal(document.getElementById("autofly-stop").hidden, true);
assert.ok(textOf(liveSteps).includes("Stopped by you. The drone returned home."));
const missionResult = document.getElementById("mission-result");
assert.equal(missionResult.hidden, false);
assert.ok(textOf(missionResult).includes("Stopped by user: yes"));
assert.ok(textOf(missionResult).includes("Weather: wind 3.5 m/s"));
assert.ok(textOf(missionResult).includes("Auto-fly stopped by the user; the drone returned home."));
// The finished report shows the route picture with home, waypoints, keep-out zones, and the stop marker.
const reportPicture = missionResult.children.find((child) => String(child.className || "").includes("route-picture"));
assert.ok(reportPicture, "the finished report must include the route picture");
const reportSvg = reportPicture.children.find((child) => String(child.tagName || "").toUpperCase() === "SVG");
assert.ok(reportSvg);
assert.ok(textOf(reportSvg).includes("Home"));
assert.ok(textOf(reportSvg).includes("Neighbour's house"));
assert.ok(textOf(reportSvg).includes("user_stop"));
assert.equal(reportSvg.children.filter((child) => String(child.tagName || "").toUpperCase() === "RECT").length, 2);

// Finding actions: save an incident note and a Library note.
const findingWrap = missionResult.children.find((child) => String(child.className || "").includes("finding-actions"));
assert.ok(findingWrap);
assert.ok(textOf(findingWrap).includes("Finding: North gate post is broken."));
const incidentBtn = findButton(findingWrap, "Incident note");
const libraryNoteBtn = findButton(findingWrap, "Library note");
assert.ok(incidentBtn && libraryNoteBtn);
await trigger(incidentBtn, "click");
assert.equal(droneFindingPosts.length, 1);
assert.deepEqual(droneFindingPosts[0], { url: "/api/drones/finding/incident", body: { drone_id: "sim-1", mission_id: "mis-1", finding: "North gate post is broken." } });
assert.equal(incidentBtn.textContent, "Saved incident");
assert.equal(incidentBtn.disabled, true);
await trigger(libraryNoteBtn, "click");
assert.equal(droneFindingPosts.length, 2);
assert.deepEqual(droneFindingPosts[1], { url: "/api/drones/finding/note", body: { drone_id: "sim-1", mission_id: "mis-1", finding: "North gate post is broken." } });
assert.equal(libraryNoteBtn.textContent, "Saved to Library");
assert.equal(libraryNoteBtn.disabled, true);

// A run that fails shows the error, and a start error is shown without leaving the page busy.
droneAutoflyRunFactory = (body) => ({ run_id: "run-2", mission_id: body.mission_id, state: "running", stopped: false, events: [{ event: "start", mission_id: body.mission_id, waypoint_count: 2 }], result: null, error: "", ok: false });
droneRunPollQueue = [{ ok: true, active: false, run: { run_id: "run-2", mission_id: "mis-1", state: "failed", stopped: false, ok: false, error: "Preflight did not pass: battery too low.", events: [], result: null } }];
flyButton = findButton(document.getElementById("drones-missions"), "AI auto-fly");
const failMark = timerSeq;
await trigger(flyButton, "click");
assert.equal(droneAutoflyStarts.length, 2);
await flushTimers(1000, failMark);
assert.equal(document.getElementById("autofly-error").hidden, false);
assert.ok(textOf(document.getElementById("autofly-error")).includes("Preflight did not pass: battery too low."));
assert.equal(document.getElementById("autofly-live-state").textContent, "not started");
assert.equal(document.getElementById("autofly-stop").hidden, true);
droneAutoflyStartError = { status: 409, error: "AI auto-fly is already running; wait for it to finish" };
await trigger(findButton(document.getElementById("drones-missions"), "AI auto-fly"), "click");
assert.equal(droneAutoflyStarts.length, 3);
assert.ok(textOf(document.getElementById("autofly-error")).includes("AI auto-fly is already running; wait for it to finish"));
droneAutoflyStartError = null;

// A running run in the /api/drones payload resumes polling after a refresh.
droneRunPollQueue = [];
dronesData.run = { run_id: "run-resume", mission_id: "mis-1", state: "running", stopped: false, ok: false, error: "", events: [{ event: "start", mission_id: "mis-1", waypoint_count: 2 }], result: null };
const resumeMark = timerSeq;
await trigger(document.getElementById("drones-refresh"), "click");
assert.equal(document.getElementById("autofly-live").hidden, false);
assert.equal(document.getElementById("autofly-live-state").textContent, "running");
assert.equal(document.getElementById("autofly-stop").hidden, false);
assert.equal(buttonsIn(document.getElementById("drones-missions")).filter((button) => textOf(button) === "AI auto-fly").every((button) => button.disabled), true);
droneRunPollQueue = [{ ok: true, active: false, run: { run_id: "run-resume", mission_id: "mis-1", state: "finished", stopped: false, ok: true, error: "", events: [{ event: "start", mission_id: "mis-1", waypoint_count: 2 }, { event: "finish", ok: true, status: "autofly-returned-home", outcome: {} }], result: { ok: true, mode: "autofly", mission_id: "mis-1", preflight: { ok: true, checks: [] }, message: "Auto-fly finished and returned home. No real drone was contacted.", report: { mission_id: "mis-1", ai_used: false, steps: [{ step: 1, action: "goto", waypoint: { lat: 40.0006, lon: -105.0006 }, battery_percent: 82 }, { step: 2, action: "return_home", battery_percent: 80 }], findings: [], conversation: [], notes: [], outcome: { waypoints_reached: 1, waypoint_count: 2, battery_after_percent: 80, returned_home: true, safety_stop: null } } } } }];
await flushTimers(1000, resumeMark);
assert.ok(droneRunPolls.includes("run-resume"));
assert.equal(document.getElementById("autofly-live-state").textContent, "finished");
assert.equal(document.getElementById("autofly-stop").hidden, true);
assert.ok(textOf(document.getElementById("mission-result")).includes("Auto-fly finished and returned home. No real drone was contacted."));
assert.equal(buttonsIn(document.getElementById("drones-missions")).filter((button) => textOf(button) === "AI auto-fly").every((button) => button.disabled), false);
timersArmed = false;
pendingTimers.clear();

// Custom-sense preset fills the sense name, kind, and notes.
const attachmentPreset = document.getElementById("attachment-preset");
assert.ok(textOf(attachmentPreset).includes("Gate contact"));
assert.ok(textOf(attachmentPreset).includes("Soil moisture"));
attachmentPreset.value = "1";
await trigger(attachmentPreset, "change");
assert.equal(document.getElementById("attachment-name").value, "Soil moisture");
assert.equal(document.getElementById("attachment-notes").value, "Soil probe: reports a moisture percentage.");
assert.equal(document.getElementById("attachment-kind").value, "custom");
assert.equal(document.getElementById("attachment-preset-hint").textContent, "Soil probe: reports a moisture percentage.");

// Memory journal: badges, pin/unpin, edit, mark reviewed, review all, delete.
const memoryList = document.getElementById("agent-memory-list");
const memoryRows = () => memoryList.children.filter((child) => String(child.className || "").includes("memory-row"));
assert.equal(memoryRows().length, 2);
assert.equal(document.getElementById("agent-memory-count").textContent, "2 memory notes · 1 new");
assert.equal(document.getElementById("agent-memory-review-all").hidden, false);
assert.ok(textOf(memoryRows()[0]).includes("Gate sensor is on the north post."));
assert.ok(textOf(memoryRows()[1]).includes("New"));
await trigger(findButton(memoryRows()[0], "Pin"), "click");
assert.equal(droneMemoryPosts.length, 1);
assert.deepEqual(droneMemoryPosts[0], { url: "/api/drones/agent/memory/update", body: { drone_id: "sim-1", memory_id: "mem-1", pinned: true } });
assert.ok(textOf(memoryRows()[0]).includes("Pinned"));
assert.ok(findButton(memoryRows()[0], "Unpin"));
await trigger(findButton(memoryRows()[0], "Unpin"), "click");
assert.deepEqual(droneMemoryPosts[1], { url: "/api/drones/agent/memory/update", body: { drone_id: "sim-1", memory_id: "mem-1", pinned: false } });
assert.ok(findButton(memoryRows()[0], "Pin"));
await trigger(findButton(memoryRows()[0], "Edit"), "click");
const editBox = memoryRows()[0].children.find((child) => String(child.tagName || "").toUpperCase() === "TEXTAREA");
assert.ok(editBox);
editBox.value = "Updated: gate sensor is on the north post.";
await trigger(findButton(memoryRows()[0], "Save"), "click");
assert.equal(droneMemoryPosts.length, 3);
assert.deepEqual(droneMemoryPosts[2], { url: "/api/drones/agent/memory/update", body: { drone_id: "sim-1", memory_id: "mem-1", text: "Updated: gate sensor is on the north post." } });
assert.ok(textOf(memoryRows()[0]).includes("Updated: gate sensor is on the north post."));
assert.ok(findButton(memoryRows()[1], "Mark reviewed"));
await trigger(findButton(memoryRows()[1], "Mark reviewed"), "click");
assert.equal(droneMemoryPosts.length, 4);
assert.deepEqual(droneMemoryPosts[3], { url: "/api/drones/agent/memory/update", body: { drone_id: "sim-1", memory_id: "mem-2", reviewed: true } });
assert.equal(document.getElementById("agent-memory-review-all").hidden, true);
assert.equal(document.getElementById("agent-memory-count").textContent, "2 memory notes");
assert.ok(!textOf(memoryRows()[1]).includes("New"));
dronesData.drones[0].memories.push({ id: "mem-3", at: "2026-12-22T10:00:00Z", kind: "flight", text: "A fox crossed the yard.", pinned: false, reviewed: false });
dronesData.drones[0].unreviewed_memories = 1;
await trigger(document.getElementById("drones-refresh"), "click");
assert.equal(memoryRows().length, 3);
assert.equal(document.getElementById("agent-memory-review-all").hidden, false);
await trigger(document.getElementById("agent-memory-review-all"), "click");
assert.equal(droneMemoryPosts.length, 5);
assert.deepEqual(droneMemoryPosts[4], { url: "/api/drones/agent/memory/review", body: { drone_id: "sim-1" } });
assert.equal(document.getElementById("agent-memory-review-all").hidden, true);
assert.ok(!textOf(memoryRows()[2]).includes("New"));
await trigger(findButton(memoryRows()[0], "Delete"), "click");
assert.equal(droneMemoryPosts.length, 6);
assert.deepEqual(droneMemoryPosts[5], { url: "/api/drones/agent/memory/delete", body: { drone_id: "sim-1", memory_id: "mem-1" } });
assert.equal(memoryRows().length, 2);
assert.ok(!textOf(memoryList).includes("Updated: gate sensor is on the north post."));

// Hails and speaker test: add, test, audio guard, playback, typed line, remove, speaker-less drone.
const hailList = document.getElementById("agent-hail-list");
assert.ok(textOf(hailList).includes("Gate warning"));
assert.ok(textOf(hailList).includes("Stay back from the gate."));
assert.ok(textOf(document.getElementById("agent-speaker-note")).includes("This drone has a speaker."));
assert.equal(document.getElementById("speaker-test-submit").disabled, false);
const testSpeakerBtn = findButton(hailList, "Test speaker");
assert.ok(testSpeakerBtn);
assert.equal(testSpeakerBtn.disabled, false);
await trigger(testSpeakerBtn, "click");
assert.equal(droneSpeakPosts.length, 1);
assert.deepEqual(droneSpeakPosts[0], { drone_id: "sim-1", hail_id: "hail-1" });
assert.equal(document.getElementById("agent-speak-note").textContent, "Speaking: Stay back from the gate. · No local voice is installed, so no audio was played.");
droneSpeakResponse = { ok: true, drone_id: "sim-1", spoken: "Stay back from the gate.", audio_available: true, audio_base64: "UklGRgAAAAA=", mime: "audio/wav", bytes: 8, backend: "local", detail: "" };
await trigger(findButton(hailList, "Test speaker"), "click");
assert.equal(droneSpeakPosts.length, 2);
assert.ok(textOf(document.getElementById("agent-speak-note")).includes("Speaking: Stay back from the gate. · Audio is not available in this browser."));
window.Audio = FakeAudio;
const audioBefore = audioCreated;
await trigger(findButton(hailList, "Test speaker"), "click");
assert.equal(droneSpeakPosts.length, 3);
assert.equal(audioCreated, audioBefore + 1);
assert.ok(textOf(document.getElementById("agent-speak-note")).includes("Playing audio."));
delete window.Audio;
document.getElementById("speaker-test-text").value = "Huginn is on station.";
const speakForm = document.getElementById("speaker-test-form");
await trigger(speakForm, "submit", { target: speakForm });
assert.equal(droneSpeakPosts.length, 4);
assert.deepEqual(droneSpeakPosts[3], { drone_id: "sim-1", text: "Huginn is on station." });
document.getElementById("hail-name").value = "All clear";
document.getElementById("hail-text").value = "All clear at the gate.";
const hailForm = document.getElementById("hail-form");
await trigger(hailForm, "submit", { target: hailForm });
assert.equal(droneHailPosts.length, 1);
assert.deepEqual(droneHailPosts[0], { url: "/api/drones/hail/add", body: { drone_id: "sim-1", name: "All clear", text: "All clear at the gate." } });
assert.ok(textOf(hailList).includes("All clear at the gate."));
assert.equal(document.getElementById("hail-text").value, "");
const hailRows = () => hailList.children.filter((child) => String(child.className || "").includes("hail-row"));
assert.equal(hailRows().length, 2);
await trigger(findButton(hailRows()[1], "Remove"), "click");
assert.equal(droneHailPosts.length, 2);
assert.deepEqual(droneHailPosts[1], { url: "/api/drones/hail/remove", body: { drone_id: "sim-1", hail_id: "hail-2-new" } });
assert.equal(hailRows().length, 1);
assert.ok(!textOf(hailList).includes("All clear at the gate."));
const agentSelect = document.getElementById("agent-drone");
agentSelect.value = "sim-2";
await trigger(agentSelect, "change");
assert.ok(textOf(document.getElementById("agent-speaker-note")).includes("This drone has no speaker"));
assert.equal(document.getElementById("speaker-test-submit").disabled, true);
assert.ok(textOf(document.getElementById("agent-hail-list")).includes("Nothing to play here."));
assert.equal(buttonsIn(document.getElementById("agent-hail-list")).filter((button) => textOf(button) === "Test speaker").every((button) => button.disabled), true);
agentSelect.value = "sim-1";
await trigger(agentSelect, "change");
assert.equal(document.getElementById("speaker-test-submit").disabled, false);

// Talk to this drone: success with speech, Speak this line, route error, and Clear.
const talkInput = document.getElementById("drone-talk-message");
const talkForm = document.getElementById("drone-talk-form");
const talkLog = document.getElementById("drone-talk-log");
droneSpeakResponse = { ok: true, drone_id: "sim-1", spoken: "All quiet by the gate.", audio_available: false, audio_base64: "", mime: "audio/wav", bytes: 0, backend: "local", detail: "No local voice is installed, so no audio was played." };
talkInput.value = "Hello Huginn";
await trigger(talkForm, "submit", { target: talkForm });
assert.equal(droneTalkPosts.length, 1);
assert.deepEqual(droneTalkPosts[0], { drone_id: "sim-1", message: "Hello Huginn" });
assert.ok(textOf(talkLog).includes("You: Hello Huginn"));
assert.ok(textOf(talkLog).includes("Huginn: All quiet by the gate."));
assert.ok(textOf(talkLog).includes("Note: kept the gate in view"));
assert.ok(textOf(talkLog).includes("Speech: All quiet by the gate."));
assert.equal(talkInput.value, "");
const speakLineBtn = findButton(talkLog, "Speak this line");
assert.ok(speakLineBtn);
const speakCountBefore = droneSpeakPosts.length;
await trigger(speakLineBtn, "click");
assert.equal(droneSpeakPosts.length, speakCountBefore + 1);
assert.deepEqual(droneSpeakPosts[speakCountBefore], { drone_id: "sim-1", text: "All quiet by the gate." });
const talkEntries = () => talkLog.children.filter((child) => String(child.className || "").includes("talk-entry"));
assert.equal(talkEntries().length, 1);
droneTalkError = { status: 503, error: "Talking with the drone agent needs the local model. Start the embedded model first." };
talkInput.value = "Are you there?";
await trigger(talkForm, "submit", { target: talkForm });
assert.equal(droneTalkPosts.length, 2);
assert.equal(document.getElementById("drone-talk-error").hidden, false);
assert.ok(textOf(document.getElementById("drone-talk-error")).includes("Talking with the drone agent needs the local model."));
assert.equal(talkEntries().length, 1);
droneTalkError = null;
await trigger(document.getElementById("drone-talk-clear"), "click");
assert.ok(textOf(talkLog).includes("No talk yet. Say hello to your drone agent."));
assert.equal(document.getElementById("drone-talk-error").hidden, true);

// Model proof and peers endpoints return plain objects; the system view stays usable.
assert.ok(document.getElementById("model-housekeeping"));
// --- Regression: AI auto-fly busy guard, auto-fly errors shown in view, and stale agent/sense errors cleared on drone switch ---
// showAutoflyError opens the <details> that wraps #autofly-form in index.html; pin that structure here.
const controlDir = process.argv[2] && statSync(process.argv[2]).isDirectory() ? process.argv[2] : fileURLToPath(new URL("../offgrid/web/control/", import.meta.url));
const controlHtml = readFileSync(join(controlDir, "index.html"), "utf8");
const autoflyFormAt = controlHtml.indexOf('<form id="autofly-form"');
assert.ok(
  autoflyFormAt > 0 && controlHtml.lastIndexOf("<details", autoflyFormAt) > controlHtml.lastIndexOf("</details>", autoflyFormAt),
  "index.html must keep #autofly-form inside a <details> so showAutoflyError can open it"
);
const autoflyDetails = document.createElement("details");
autoflyDetails.open = false;
autoflyForm.parentNode = autoflyDetails; // same shape as index.html: the form sits inside a <details>
const autoflyErrorNode = document.getElementById("autofly-error");
const autoflySurroundings = document.getElementById("autofly-surroundings");
const resetAutoflyErrorView = () => {
  autoflyDetails.open = false;
  autoflyErrorNode.hidden = true;
  autoflyErrorNode.textContent = "";
  autoflyErrorNode.scrollIntoViewCalls = 0;
  autoflySurroundings.focusCalls = 0;
};
const assertAutoflyErrorInView = (message, fieldFocused) => {
  assert.equal(autoflyErrorNode.hidden, false);
  assert.ok(textOf(autoflyErrorNode).includes(message));
  assert.equal(autoflyDetails.open, true, "the AI auto-fly details must open so the error shows");
  assert.equal(autoflyErrorNode.scrollIntoViewCalls, 1, "the error must scroll into view");
  if (fieldFocused) assert.equal(autoflySurroundings.focusCalls, 1, "the bad field must get focus");
};
dronesData.run = null;
dronesData.run_active = false;
droneRunPollQueue = [];
dronesData.missions = [makeDroneMission({ id: "mis-g1", purpose: "Guard one" }), makeDroneMission({ id: "mis-g2", purpose: "Guard two" })];
await trigger(document.getElementById("drones-refresh"), "click");
const guardButtons = () => buttonsIn(document.getElementById("drones-missions")).filter((button) => textOf(button) === "AI auto-fly");
assert.equal(guardButtons().length, 2);
const finishedGuardRun = (missionId) => ({
  ok: true,
  active: false,
  run: {
    run_id: "run-guard",
    mission_id: missionId,
    state: "finished",
    stopped: false,
    ok: true,
    error: "",
    events: [{ event: "start", mission_id: missionId, waypoint_count: 2 }, { event: "finish", ok: true, status: "autofly-returned-home", outcome: {} }],
    result: {
      ok: true,
      mode: "autofly",
      mission_id: missionId,
      preflight: { ok: true, checks: [] },
      message: "Auto-fly finished and returned home. No real drone was contacted.",
      report: {
        mission_id: missionId,
        ai_used: false,
        steps: [{ step: 1, action: "goto", waypoint: { lat: 40.0006, lon: -105.0006 }, battery_percent: 82 }, { step: 2, action: "return_home", battery_percent: 80 }],
        findings: [],
        conversation: [],
        notes: [],
        outcome: { waypoints_reached: 1, waypoint_count: 2, battery_after_percent: 80, returned_home: true, safety_stop: null },
      },
    },
  },
});

// Auto-fly errors show in view: the details opens, the error scrolls into view, and the field gets focus.
resetAutoflyErrorView();
autoflySurroundings.value = "bogus: line";
const badStartCount = droneAutoflyStarts.length;
await trigger(guardButtons()[0], "click");
assert.equal(droneAutoflyStarts.length, badStartCount, "bad surroundings must not start a run");
assertAutoflyErrorInView("Unknown sense kind: bogus", true);
autoflySurroundings.value = "";
resetAutoflyErrorView();
droneAutoflyStartError = { status: 409, error: "AI auto-fly is already running; wait for it to finish" };
await trigger(guardButtons()[0], "click");
droneAutoflyStartError = null;
assert.equal(droneAutoflyStarts.length, badStartCount + 1);
assertAutoflyErrorInView("AI auto-fly is already running; wait for it to finish", false);

// Busy guard: a second click while a run is going must not start another run; the guard releases when the run finishes.
droneAutoflyRunFactory = (body) => ({ run_id: "run-guard", mission_id: body.mission_id, state: "running", stopped: false, events: [{ event: "start", mission_id: body.mission_id, waypoint_count: 2 }], result: null, error: "", ok: false });
timersArmed = true;
const guardMark = timerSeq;
const guardStartCount = droneAutoflyStarts.length;
// Two clicks before the first request resolves (click() does not wait): the busy guard must stop the second one.
guardButtons()[0].click();
guardButtons()[1].click();
await settle(20);
assert.equal(droneAutoflyStarts.length, guardStartCount + 1, "a rapid second AI auto-fly click must not start another run");
assert.ok(["mis-g1", "mis-g2"].includes(droneAutoflyStarts[guardStartCount].mission_id));
assert.equal(document.getElementById("autofly-live-state").textContent, "running");
assert.equal(document.getElementById("autofly-stop").hidden, false);
assert.equal(autoflyErrorNode.hidden, true, "a new run clears the stale auto-fly error");
await trigger(guardButtons()[0], "click");
assert.equal(droneAutoflyStarts.length, guardStartCount + 1, "a click while the run is going must be blocked");
droneRunPollQueue = [finishedGuardRun(droneAutoflyStarts[guardStartCount].mission_id)];
await flushTimers(1000, guardMark);
assert.equal(document.getElementById("autofly-live-state").textContent, "finished");
const releaseMark = timerSeq;
const beforeRelease = droneAutoflyStarts.length;
await trigger(guardButtons()[0], "click");
assert.equal(droneAutoflyStarts.length, beforeRelease + 1, "the guard must release when the run finishes");
droneRunPollQueue = [finishedGuardRun(droneAutoflyStarts[beforeRelease].mission_id)];
await flushTimers(1000, releaseMark);
assert.equal(document.getElementById("autofly-live-state").textContent, "finished");
timersArmed = false;
pendingTimers.clear();

// Stale agent and sense errors clear when the agent drone selection changes.
const agentFormEl = document.getElementById("agent-form");
const agentDroneSelect = document.getElementById("agent-drone");
const agentErrorNode = document.getElementById("agent-error");
const attachmentFormEl = document.getElementById("attachment-form");
const attachmentErrorNode = document.getElementById("attachment-error");
agentDroneSelect.value = "sim-1";
await trigger(agentDroneSelect, "change");
assert.equal(agentErrorNode.hidden, true);
assert.equal(attachmentErrorNode.hidden, true);
document.getElementById("agent-name").value = "";
await trigger(agentFormEl, "submit", { target: agentFormEl });
assert.equal(agentErrorNode.hidden, false);
assert.ok(textOf(agentErrorNode).includes("Enter an agent name."));
droneAttachmentError = "sense limit reached for this drone";
document.getElementById("attachment-kind").value = "sonar";
document.getElementById("attachment-name").value = "Belly sonar";
await trigger(attachmentFormEl, "submit", { target: attachmentFormEl });
droneAttachmentError = null;
assert.equal(droneAttachmentPosts.length, 1);
assert.equal(droneAttachmentPosts[0].drone_id, "sim-1");
assert.equal(attachmentErrorNode.hidden, false);
assert.ok(textOf(attachmentErrorNode).includes("sense limit reached for this drone"));
agentDroneSelect.value = "sim-2";
await trigger(agentDroneSelect, "change");
assert.equal(agentErrorNode.hidden, true, "the stale agent error must clear on drone switch");
assert.equal(textOf(agentErrorNode), "");
assert.equal(attachmentErrorNode.hidden, true, "the stale sense error must clear on drone switch");
assert.equal(textOf(attachmentErrorNode), "");
assert.equal(document.getElementById("agent-name").value, "", "the agent form refreshes for the other drone");

console.log("CONTROL_FIELD_COMMANDS_OK");
