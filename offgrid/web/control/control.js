/* OffGrid Command Center: core, system, model and chat. */
"use strict";

  const VIEW_META = {
    home: {
      title: "Chat",
      subtitle: "Ask your local guide."
    },
    control: {
      title: "Control",
      subtitle: "Local status and quick links."
    },
    learn: {
      title: "Learn",
      subtitle: "Short missions chosen from your goals."
    },
    field: {
      title: "Field",
      subtitle: "Emergency cards, checklists and read-aloud."
    },
    hub: {
      title: "Hub",
      subtitle: "Peers, paired devices and guard events."
    },
    security: {
      title: "Security & Drones",
      subtitle: "Checks, incident notes and drone planning."
    },
    library: {
      title: "Library",
      subtitle: "Offline references, notes and manuals."
    },
    coding: {
      title: "Coding",
      subtitle: "Workspace files and local coding tasks."
    },
    system: {
      title: "System & Model",
      subtitle: "Laptop limits and the embedded model."
    }
  };

  const GOAL_OPTIONS = [
    ["coding", "Coding & automation"],
    ["survival", "Survival & preparedness"],
    ["scavenging", "Scavenging & salvage"],
    ["mechanical", "Mechanical & repair"],
    ["electrical", "Electrical safety"],
    ["agriculture", "Agriculture & food"],
    ["homesteading", "Homesteading & water"],
    ["security", "Security & planning"],
    ["other", "Something else"],
    ["not_sure", "I am not sure yet"]
  ];

  const state = {
    firstRun: true,
    activeView: "home",
    onboarding: null,
    overview: null,
    profile: null,
    measured: {},
    model: null,
    learning: null,
    lesson: null,
    stepIndex: 0,
    advanceReady: null,
    lessonComplete: false,
    orderCurrent: [],
    matchAssign: {},
    matchActive: "",
    sortAssign: {},
    buildCurrent: [],
    chatMessages: [],
    chatBusy: false,
    homePersonality: null,
    recommendation: null,
    practiceBusy: false,
    startGameBusy: false,
    onboardingOrder: [],
    onboardingPopulated: false,
    loading: {},
    toastTimer: null,
    fitCard: null,
    fitCardFull: null,
    peers: null,
    fieldMode: null,
    fieldCardId: "",
    fieldChecklistId: "",
    fieldAudio: null,
    fieldAudioUrl: "",
    workbenchProposal: null,
    droneTelemetry: null,
    fieldPack: null,
    chatThreads: [],
    activeThreadId: "",
    chatThreadFilter: "",
    fieldPrintSelection: {},
    fieldAudioRate: 1,
    fieldLargeText: false,
    fieldPacket: null,
    fieldPacketLibrary: null,
    fieldPacketPresets: null,
    chatAbort: null,
    chatRequestId: "",
    chatMemory: null,
    trash: [],
    libraryNoteFilter: "",
    libraryEditingPath: "",
    libraryNoteVersion: "",
    libraryDraftTimer: null,
    noteDrafts: {},
    noteUndoPath: "",
    noteUndoVersion: "",
    backupPreview: null,
    localEndpointCheck: null,
    localEndpointDirty: { enabled: false, url: false, model: false },
    privacyReport: null,
    readinessReport: null,
    libraryManualQuery: "",
    libraryQuery: "",
    hubGuardFilter: "",
    hubGuardEvents: [],
    securityData: null,
    systemHousekeeping: {},
    backupStatus: null,
    backupSchedule: null,
    modelHealth: null,
    lock: null,
    chatStopRequested: false,
    codingGit: null,
    modelJobTimer: null,
    lessonStartController: null,
    lessonCancelRequested: false,
    lastLessonRequest: null,
    searchTimer: 0,
    searchQuery: ""
  };

  const byId = (id) => document.getElementById(id);

  const make = (tag, attrs, children) => {
    const node = document.createElement(tag);
    const options = attrs || {};
    for (const [key, value] of Object.entries(options)) {
      if (value === undefined || value === null || value === false) continue;
      if (key === "text") {
        node.textContent = String(value);
      } else if (key === "className") {
        node.className = String(value);
      } else if (key === "value") {
        node.value = String(value);
      } else if (key === "checked") {
        node.checked = Boolean(value);
      } else if (key === "disabled") {
        node.disabled = Boolean(value);
      } else if (key === "hidden") {
        if (value) node.hidden = true;
      } else if (key === "dataset") {
        for (const [name, item] of Object.entries(value)) {
          node.dataset[name] = String(item);
        }
      } else if (key === "on") {
        for (const [name, handler] of Object.entries(value)) {
          node.addEventListener(name, handler);
        }
      } else if (value === true) {
        node.setAttribute(key, "");
      } else {
        node.setAttribute(key, String(value));
      }
    }
    const append = (child) => {
      if (child === undefined || child === null || child === false) return;
      if (Array.isArray(child)) {
        child.forEach(append);
      } else if (child.nodeType) {
        node.appendChild(child);
      } else {
        node.appendChild(document.createTextNode(String(child)));
      }
    };
    if (children !== undefined) append(children);
    return node;
  };

  const clearNode = (node) => {
    while (node && node.firstChild) node.removeChild(node.firstChild);
  };

  const setText = (id, value) => {
    const node = byId(id);
    if (node) node.textContent = value === undefined || value === null ? "" : String(value);
  };

  const setError = (id, message) => {
    const node = typeof id === "string" ? byId(id) : id;
    if (!node) return;
    if (message) {
      node.textContent = String(message);
      node.hidden = false;
    } else {
      node.textContent = "";
      node.hidden = true;
    }
  };

  const toast = (message, isError, action) => {
    const node = byId("toast");
    if (!node) return;
    clearNode(node);
    node.appendChild(make("span", { text: String(message || "") }));
    let delay = isError ? 7000 : 4000;
    if (action && typeof action === "object" && action.label && typeof action.onClick === "function") {
      const runAction = () => {
        if (state.toastTimer) window.clearTimeout(state.toastTimer);
        toast("", false);
        Promise.resolve(action.onClick()).catch((error) => {
          toast((error && error.message) || "The undo action failed.", true);
        });
      };
      node.appendChild(make("button", {
        type: "button",
        className: "button small secondary toast-action",
        text: String(action.label),
        on: { click: runAction }
      }));
      delay = Math.max(delay, Number(action.durationMs) || 9000);
    }
    node.classList.toggle("error", Boolean(isError));
    node.hidden = !message;
    if (state.toastTimer) window.clearTimeout(state.toastTimer);
    if (message) {
      state.toastTimer = window.setTimeout(() => {
        node.hidden = true;
      }, delay);
    }
  };

  class ApiError extends Error {
    constructor(message, status, data, retryAfter) {
      super(message);
      this.name = "ApiError";
      this.status = status || 0;
      this.data = data || null;
      this.retryAfter = retryAfter || 0;
    }
  }

  const apiErrorMessage = (data, fallback) => {
    if (data && typeof data === "object") {
      if (data.error && typeof data.error === "object" && data.error.message) {
        return String(data.error.message);
      }
      if (typeof data.error === "string" && data.error) return data.error;
      if (typeof data.message === "string" && data.message) return data.message;
      if (typeof data.detail === "string" && data.detail) return data.detail;
    }
    return fallback;
  };

  const friendlyApiError = (error, fallback) => {
    if (error && error.name === "AbortError") return "The request timed out. Check the local service and try again.";
    if (error instanceof ApiError) {
      if (error.status === 401) return "Your local session ended. Reload the page.";
      if (error.status === 403) return error.message || "This action is not allowed.";
      if (error.status === 404) return error.message || "That item was not found.";
      if (error.status === 409) return error.message || "This action conflicts with the current state.";
      if (error.status === 429) {
        const wait = error.retryAfter ? " Wait " + error.retryAfter + " seconds." : "";
        return (error.message || "Please wait before trying again.") + wait;
      }
      if (error.status === 503) return error.message || "This local feature is not available right now.";
      return error.message || fallback;
    }
    if (error && error.message) return error.message;
    return fallback;
  };

  const request = async (path, options) => {
    const settings = options || {};
    const method = (settings.method || (settings.body !== undefined ? "POST" : "GET")).toUpperCase();
    const headers = { Accept: "application/json" };
    let body;
    if (settings.body !== undefined) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(settings.body);
    }
    const controller = new AbortController();
    const timeoutMs = Number(settings.timeout || 30000);
    const timer = window.setTimeout(() => controller.abort(), timeoutMs);
    const externalSignal = settings.signal;
    let externalAbort = null;
    if (externalSignal) {
      if (externalSignal.aborted) controller.abort();
      else if (typeof externalSignal.addEventListener === "function") {
        externalAbort = () => controller.abort();
        externalSignal.addEventListener("abort", externalAbort, { once: true });
      }
    }
    const cleanup = () => {
      window.clearTimeout(timer);
      if (externalAbort && externalSignal && typeof externalSignal.removeEventListener === "function") {
        externalSignal.removeEventListener("abort", externalAbort);
      }
    };
    let response;
    try {
      response = await fetch(path, {
        method,
        credentials: "same-origin",
        cache: "no-store",
        headers,
        body,
        signal: controller.signal
      });
    } catch (error) {
      cleanup();
      if (error && error.name === "AbortError") throw error;
      throw new ApiError("The local Command Center service did not answer. Is it still running?", 0, null, 0);
    }
    let data = null;
    const contentType = response.headers.get("Content-Type") || "";
    try {
      if (contentType.includes("application/json")) {
        data = await response.json();
      } else {
        const raw = await response.text();
        try {
          data = raw ? JSON.parse(raw) : null;
        } catch (ignored) {
          data = raw ? { message: raw } : null;
        }
      }
    } catch (ignored) {
      data = null;
    } finally {
      cleanup();
    }
    if (!response.ok) {
      if (response.status === 423 && data && data.locked) {
        try {
          if (typeof refreshLockStatus === "function") refreshLockStatus().catch(() => {});
          if (typeof showLockOverlay === "function") showLockOverlay();
        } catch (ignored) { /* the lock overlay is optional here */ }
      }
      const retryHeader = response.headers.get("Retry-After");
      let retry = Number(retryHeader);
      if (!Number.isFinite(retry)) retry = 0;
      throw new ApiError(
        apiErrorMessage(data, "The request failed with HTTP " + response.status + "."),
        response.status,
        data,
        retry
      );
    }
    return data || {};
  };

  const setBusy = (button, busy, busyLabel, idleLabel) => {
    if (!button) return;
    button.disabled = Boolean(busy);
    if (busyLabel !== undefined && idleLabel !== undefined) {
      button.textContent = busy ? busyLabel : idleLabel;
    }
  };

  const formatNumber = (value, digits) => {
    const number = Number(value);
    if (!Number.isFinite(number)) return "";
    return number.toFixed(digits === undefined ? 1 : digits).replace(/\.0+$|(\.\d*?)0+$/, "$1");
  };

  const formatGb = (value) => {
    const number = Number(value);
    if (!Number.isFinite(number)) return "—";
    return formatNumber(number, 1) + " GB";
  };

  const masteryInPercent = (value) => {
    const number = Number(value);
    if (!Number.isFinite(number)) return 0;
    const scaled = number >= 0 && number <= 1 ? number * 100 : number;
    return Math.max(0, Math.min(100, Math.round(scaled)));
  };

  const formatTime = (value) => {
    if (!value) return "";
    try {
      const stamp = typeof value === "number" ? new Date(value * 1000) : new Date(value);
      if (Number.isNaN(stamp.getTime())) return String(value);
      return stamp.toLocaleString();
    } catch (ignored) {
      return String(value);
    }
  };

  const formatDuration = (seconds) => {
    const total = Math.max(0, Math.round(Number(seconds)));
    if (!Number.isFinite(total)) return "";
    if (total < 60) return total + " sec";
    const minutes = Math.floor(total / 60);
    if (minutes < 60) return minutes + " min " + (total % 60) + " sec";
    const hours = Math.floor(minutes / 60);
    return hours + " hr " + (minutes % 60) + " min";
  };

  const dateStamp = () => {
    try {
      const now = new Date();
      const month = String(now.getMonth() + 1).padStart(2, "0");
      const day = String(now.getDate()).padStart(2, "0");
      return now.getFullYear() + "-" + month + "-" + day;
    } catch (ignored) {
      return "local";
    }
  };

  const downloadTextFile = (filename, text, mime) => {
    try {
      const blob = new Blob([String(text || "")], { type: String(mime || "text/plain;charset=utf-8") });
      const url = URL.createObjectURL(blob);
      const link = make("a", { href: url, download: String(filename || "offgrid-export.txt") });
      document.body.appendChild(link);
      if (typeof link.click === "function") link.click();
      if (typeof link.remove === "function") link.remove();
      else if (link.parentNode && typeof link.parentNode.removeChild === "function") link.parentNode.removeChild(link);
      window.setTimeout(() => {
        try { URL.revokeObjectURL(url); } catch (ignored) { /* ignore */ }
      }, 1000);
      return true;
    } catch (error) {
      toast("The download could not start in this browser.", true);
      return false;
    }
  };

  const shortText = (value, limit) => {
    const text = String(value === null || value === undefined ? "" : value).trim();
    const max = limit || 120;
    return text.length > max ? text.slice(0, Math.max(0, max - 1)).trimEnd() + "…" : text;
  };

  const splitTags = (value) => {
    const seen = new Set();
    const tags = [];
    String(value || "").split(/[,\n]/).forEach((part) => {
      const tag = part.trim().toLowerCase().slice(0, 32);
      if (tag && !seen.has(tag)) {
        seen.add(tag);
        tags.push(tag);
      }
    });
    return tags.slice(0, 12);
  };

  const keywordSet = (value) => {
    const stop = new Set(["the", "and", "for", "with", "from", "this", "that", "your", "you", "how", "what", "into", "are", "was", "not", "but", "all", "can", "use", "guide"]);
    const words = new Set();
    String(value || "").toLowerCase().split(/[^a-z0-9]+/).forEach((word) => {
      if (word.length >= 3 && !stop.has(word)) words.add(word);
    });
    return words;
  };

  const closestDetails = (node) => {
    let current = node;
    while (current) {
      if (current.tagName === "DETAILS") return current;
      current = current.parentNode;
    }
    return null;
  };

  const askPrompt = (message, fallback) => {
    if (typeof window.prompt !== "function") return null;
    const answer = window.prompt(message, fallback === undefined ? "" : String(fallback));
    if (answer === null || answer === undefined) return null;
    return String(answer);
  };

  const showBanner = (message, isError) => {
    const node = byId("global-banner");
    if (!node) return;
    if (!message) {
      node.hidden = true;
      node.textContent = "";
      return;
    }
    node.textContent = String(message);
    node.style.borderColor = isError ? "rgba(255,107,107,0.45)" : "";
    node.style.background = isError ? "rgba(255,107,107,0.1)" : "";
    node.style.color = isError ? "#ffd0d0" : "";
    node.hidden = false;
  };

  const normalizeRuntime = (data) => {
    if (!data || typeof data !== "object") return {};
    return data.runtime && typeof data.runtime === "object" ? data.runtime : data;
  };

  const fitCardText = (fit) => {
    if (!fit || typeof fit !== "object") return "Not proven yet";
    return String(fit.label || fit.headline || (fit.verdict ? String(fit.verdict).replace(/_/g, " ") : "Not proven yet"));
  };

  const fitCardDetail = (fit) => {
    if (!fit || typeof fit !== "object") return "Run a proof in System & Model to check this laptop.";
    const parts = [];
    if (fit.headline) parts.push(String(fit.headline));
    if (fit.observed_rss_gb !== null && fit.observed_rss_gb !== undefined) parts.push("Observed RAM " + formatGb(fit.observed_rss_gb));
    if (fit.answered_seconds !== null && fit.answered_seconds !== undefined) parts.push("Answer " + formatNumber(fit.answered_seconds, 1) + " s");
    if (fit.reason) parts.push(String(fit.reason).replace(/_/g, " "));
    const advice = Array.isArray(fit.advice) ? fit.advice : [];
    if (advice.length) parts.push(String(advice[0]));
    return parts.filter(Boolean).join(" · ") || "Proof saved locally.";
  };

  const guardText = (guard) => {
    if (!guard || typeof guard !== "object") return "Guard idle";
    if (guard.breach && typeof guard.breach === "object") return "Guard stopped model";
    const stateValue = String(guard.state || "idle").replace(/_/g, " ");
    return "Guard " + stateValue;
  };

  const eventText = (value) => {
    if (value === null || value === undefined) return "";
    if (typeof value !== "object") return String(value);
    if (Array.isArray(value)) return value.map(eventText).filter(Boolean).join(" · ");
    const parts = [
      value.kind || value.event || "",
      value.message || value.detail || value.reason || "",
      value.at || value.time ? formatTime(value.at || value.time) : ""
    ];
    return parts.filter(Boolean).join(" · ");
  };

  const guardDetail = (guard) => {
    if (!guard || typeof guard !== "object") return "Live RAM and disk guard starts with the model.";
    const parts = [];
    const metrics = guard.metrics && typeof guard.metrics === "object" ? guard.metrics : {};
    const rss = metrics.process_rss_gb !== undefined && metrics.process_rss_gb !== null ? metrics.process_rss_gb : metrics.rss_gb;
    if (rss !== undefined && rss !== null) parts.push("RAM " + formatGb(rss));
    if (metrics.free_disk_gb !== undefined && metrics.free_disk_gb !== null) parts.push("free disk " + formatGb(metrics.free_disk_gb));
    if (guard.breach && typeof guard.breach === "object") parts.push(String(guard.breach.message || guard.breach.reason || "limit reached"));
    return parts.join(" · ") || "Live RAM and disk guard starts with the model.";
  };

  const chatSourceLabel = (source) => {
    if (!source || typeof source !== "object") return "";
    const kind = String(source.kind || "");
    const name = String(source.name || "");
    if (kind === "peer") return "trusted local-network machine" + (name ? " " + name : "");
    if (kind === "embedded") return "embedded local model";
    if (kind === "local_endpoint") return "external loopback endpoint model" + (name ? " " + name : "") + " (not covered by embedded guard or proof)";
    return name || kind;
  };

  const localEndpointDisplay = (info) => {
    const record = info && typeof info === "object" ? info : {};
    const local = record.local_endpoint && typeof record.local_endpoint === "object" ? record.local_endpoint : {};
    return {
      route: String(record.active_route || "embedded"),
      model: String(record.local_endpoint_model || local.model || ""),
      error: String(record.local_endpoint_error || local.error || "")
    };
  };

  const updateModelPill = (runtime) => {
    const info = normalizeRuntime(runtime);
    const pill = byId("model-pill");
    const chip = byId("chip-model");
    const routeInfo = localEndpointDisplay(state.peers);
    if (state.peers && routeInfo.route === "local_endpoint") {
      const label = routeInfo.error
        ? "Model: loopback endpoint · needs attention (external)"
        : "Model: loopback endpoint" + (routeInfo.model ? " · " + routeInfo.model : "") + " (external)";
      if (pill) pill.textContent = label + " · not guarded";
      if (chip) chip.textContent = label;
      return;
    }
    let label = "Model: not provisioned";
    if (info.state === "running" || info.running) {
      label = "Model: running" + (info.owned === false ? " (reused)" : "");
    } else if (info.state) {
      const words = String(info.state).replace(/_/g, " ");
      label = "Model: " + words;
    } else if (info.model_found) {
      label = "Model: ready (on demand)";
    }
    if (pill) pill.textContent = label + " · loads on demand";
    if (chip) chip.textContent = label;
  };

  const updateChatRouteNote = () => {
    const note = byId("chat-route-note");
    if (!note) return;
    const info = state.peers && typeof state.peers === "object" ? state.peers : null;
    if (!info) {
      note.textContent = "";
      return;
    }
    if (info.active_route === "local_endpoint") {
      const routeInfo = localEndpointDisplay(info);
      if (routeInfo.error) {
        note.textContent = "Loopback endpoint needs attention: " + routeInfo.error + " (external; not covered by embedded guard or proof)";
        return;
      }
      note.textContent = "Loopback endpoint: " + (routeInfo.model || "model") + " (external; not covered by embedded guard or proof)";
      return;
    }
    if (info.active_route === "peer_router" && info.allow_peer) {
      note.textContent = "Model route: embedded model with a trusted local-network machine allowed";
      return;
    }
    note.textContent = "Model route: embedded local model";
  };

  const updateChips = (measured, runtime, profile) => {
    const system = measured || {};
    const limits = (profile && profile.limits) || (state.profile && state.profile.limits) || {};
    const ram = byId("chip-ram");
    const disk = byId("chip-disk");
    if (ram) ram.textContent = "RAM " + formatGb(limits.ram_limit_gb || system.ram_gb);
    if (disk) disk.textContent = "Disk " + formatGb(limits.disk_limit_gb || system.disk_free_gb);
    updateModelPill(runtime || state.model);
  };

  /* ---------------------------------------------------------------- */
  /* Navigation and initial load                                     */
  /* ---------------------------------------------------------------- */

  const viewFromHash = () => {
    try {
      const raw = window.location && typeof window.location.hash === "string" ? window.location.hash : "";
      const name = decodeURIComponent(raw.replace(/^#/, "").split("/")[0] || "").trim().toLowerCase();
      return VIEW_META[name] ? name : "";
    } catch (ignored) {
      return "";
    }
  };

  const syncHash = (view, push) => {
    try {
      if (!window.location || !window.history) return;
      const target = "#" + encodeURIComponent(view);
      if (window.location.hash === target) return;
      if (push && typeof window.history.pushState === "function") {
        window.history.pushState({ view }, "", target);
      } else if (typeof window.history.replaceState === "function") {
        window.history.replaceState({ view }, "", target);
      }
    } catch (ignored) {
      /* Hash links are optional when the page runs outside a normal browser. */
    }
  };

  const focusViewTitle = () => {
    const title = byId("view-title");
    if (!title || typeof title.focus !== "function") return;
    try {
      title.focus({ preventScroll: true });
    } catch (ignored) {
      try { title.focus(); } catch (ignoredAgain) { /* ignore */ }
    }
  };

  const setActiveView = (view) => {
    const selected = VIEW_META[view] ? view : "home";
    if (selected !== "learn" && typeof stopLessonReadAloud === "function") stopLessonReadAloud("");
    state.activeView = selected;
    document.querySelectorAll(".nav-button").forEach((button) => {
      if (button.dataset.view === selected) button.setAttribute("aria-current", "page");
      else button.removeAttribute("aria-current");
    });
    document.querySelectorAll("[data-view-panel]").forEach((panel) => {
      panel.hidden = panel.dataset.viewPanel !== selected;
    });
    const meta = VIEW_META[selected];
    setText("view-title", meta.title);
    setText("view-subtitle", meta.subtitle);
    document.body.classList.remove("nav-open");
    const menu = byId("menu-toggle");
    if (menu) menu.setAttribute("aria-expanded", "false");
    showBanner("");
  };

  const loadView = async (view) => {
    const selected = view || state.activeView;
    try {
      if (selected === "home") await loadHome();
      else if (selected === "control") await loadOverview();
      else if (selected === "learn") await loadLearning();
      else if (selected === "field") await loadFieldMode();
      else if (selected === "hub") await loadHub();
      else if (selected === "security") {
        await loadSecurity();
        await loadDrones();
      } else if (selected === "library") await loadLibrary();
      else if (selected === "coding") await loadCoding();
      else if (selected === "system") await loadSystem();
    } catch (error) {
      if (selected === "control") setText("overview-system", "Service unavailable");
      toast(friendlyApiError(error, "That section could not load."), true);
      if (selected === "home") setError("home-chat-error", friendlyApiError(error, "The chat could not load."));
      if (selected === "learn") setError("lesson-error", friendlyApiError(error, "Learning data could not load."));
      if (selected === "field") setError("field-error", friendlyApiError(error, "Field mode could not load."));
      if (selected === "hub") setError("hub-error", friendlyApiError(error, "Hub status could not load."));
      if (selected === "security") setError("security-error", friendlyApiError(error, "Security checks could not load."));
      if (selected === "library") setError("library-error", friendlyApiError(error, "Library could not load."));
      if (selected === "coding") setError("coding-error", friendlyApiError(error, "Coding workspace could not load."));
      if (selected === "system") setError("system-error", friendlyApiError(error, "System settings could not load."));
    }
  };

  const showView = (view, options) => {
    const selected = VIEW_META[view] ? view : "home";
    const opts = options && typeof options === "object" ? options : {};
    closeSearchResults();
    setActiveView(selected);
    if (!opts.fromHistory) syncHash(selected, true);
    loadView(selected);
    if (!opts.silentFocus) focusViewTitle();
  };

  const loadInitial = async () => {
    try {
      const [onboarding, overview] = await Promise.all([
        request("/api/onboarding"),
        request("/api/overview")
      ]);
      state.onboarding = onboarding || {};
      state.overview = overview || {};
      state.profile = state.overview.profile || state.onboarding.profile || null;
      state.measured = state.onboarding.measured || (state.overview.system && state.overview.system.measured) || {};
      state.firstRun = Boolean(
        state.onboarding.first_run !== undefined
          ? state.onboarding.first_run
          : state.overview.first_run
      );
      populateOnboardingForm(state.onboarding);
      renderOverview(state.overview);
      updateChips(state.measured, state.overview.runtime || state.overview.model, state.profile);
      if (state.firstRun) {
        openOnboarding(false);
        updateModelPill(state.overview.runtime || state.overview.model);
      } else {
        closeOnboarding();
        await loadView(state.activeView);
        try {
          const modelData = await request("/api/model");
          state.model = normalizeRuntime(modelData);
          updateModelPill(state.model);
        } catch (ignored) {
          /* Model details load again from System & Model. */
        }
        await refreshPeerSettings();
      }
    } catch (error) {
      showBanner("Could not reach the local Command Center service: " + friendlyApiError(error, "unknown error"), true);
      setText("overview-system", "Offline");
    }
  };

  /* ---------------------------------------------------------------- */
  /* Control overview                                                */
  /* ---------------------------------------------------------------- */

  const renderMiniList = (containerId, items, emptyText) => {
    const container = byId(containerId);
    if (!container) return;
    clearNode(container);
    if (!items || !items.length) {
      container.appendChild(make("p", { className: "empty-note", text: emptyText }));
      return;
    }
    items.forEach((item) => {
      const title = typeof item === "string" ? item : item.title || item.name || item.topic_title || "Item";
      const detail = typeof item === "string" ? "" : item.detail || item.summary || item.reason || "";
      container.appendChild(
        make("div", { className: "mini-item" }, [
          make("strong", { text: title }),
          detail ? make("span", { text: detail }) : null
        ])
      );
    });
  };

  const renderOverview = (data) => {
    const overview = data || {};
    if (overview.profile) state.profile = overview.profile;
    const system = overview.system || {};
    const measured = system.measured || state.measured || {};
    const limits = (overview.profile && overview.profile.limits) || {};
    const runtime = normalizeRuntime(overview.runtime || overview.model || {});
    const learning = overview.learning || {};
    const security = overview.security_summary || overview.security || {};
    const profile = overview.profile || {};

    const ram = limits.ram_limit_gb || measured.ram_gb;
    const disk = limits.disk_limit_gb || measured.disk_free_gb;
    const threads = limits.cpu_threads || measured.cpu_count;
    setText(
      "overview-system",
      ram || disk ? "RAM " + formatGb(ram) + " · Disk " + formatGb(disk) + (threads ? " · " + threads + " threads" : "") : "Limits not set"
    );
    setText(
      "overview-system-note",
      measured.cpu_model ? String(measured.cpu_model).slice(0, 90) : "First-run limits keep the app inside your laptop budget."
    );
    const runtimeText = runtime.running || runtime.state === "running"
      ? "Running locally"
      : runtime.model_found
        ? "Ready on demand"
        : "Not provisioned yet";
    setText("overview-model", runtimeText);
    setText("overview-model-note", runtime.message || "Independent runtime. No Ollama required.");
    setText(
      "overview-learning",
      (learning.xp !== undefined ? learning.xp + " XP" : "0 XP") +
        (learning.level ? " · Level " + learning.level : "")
    );
    setText(
      "overview-learning-note",
      profile.preferences && Array.isArray(profile.preferences.goals) && profile.preferences.goals.length
        ? "Goals: " + profile.preferences.goals.map(goalLabel).join(", ")
        : "Interactive lessons built from your goals."
    );
    const securityOverall = security.overall || "check";
    setText("overview-security", String(securityOverall).replace(/^\w/, (c) => c.toUpperCase()));
    setText("overview-security-note", security.summary || "Local checks only. Nothing is uploaded.");
    const fit = overview.fit_card || null;
    state.fitCard = fit;
    setText("overview-fit", fitCardText(fit));
    setText("overview-fit-note", fitCardDetail(fit));
    const guard = overview.guard || runtime.guard || null;
    const projectInfo = overview.project || learning.project || {};
    const manualsCount = Number(overview.manuals_count || 0);
    setText("overview-guard", guardText(guard));
    const readiness = [manualsCount + (manualsCount === 1 ? " manual" : " manuals")];
    if (projectInfo.project) readiness.push("Project: " + String(projectInfo.project));
    setText("overview-guard-note", readiness.join(" · "));
    if (projectInfo.project) {
      setText(
        "overview-learning-note",
        "Project: " + String(projectInfo.project) +
          (projectInfo.total ? " · " + Number(projectInfo.completed || 0) + "/" + Number(projectInfo.total) + " topics mastered" : "")
      );
    }

    if (learning.active_lesson !== undefined) renderResumeCard(learning.active_lesson);
    const plan = learning.plan || overview.plan || overview.next_topics || [];
    setText("overview-plan-count", plan.length ? plan.length + " topics ready" : "");
    renderMiniList(
      "overview-plan",
      plan.slice(0, 5).map((item) => ({
        title: item.title || item.topic_title || item.topic_id || "Mission",
        detail: item.domain ? String(item.domain) + " · mastery " + Math.round((Number(item.mastery) || 0) * 100) + "%" : ""
      })),
      "Your mission path will appear after setup."
    );
    const backupVerification = overview.backup_verification && typeof overview.backup_verification === "object" ? overview.backup_verification : {};
    const backupWarning = String(backupVerification.warning || "").trim();
    const backupWarningBox = byId("overview-backup-warning");
    if (backupWarningBox) backupWarningBox.hidden = !backupWarning;
    setText("overview-backup-warning-text", backupWarning);
    const activity = overview.activity || learning.recent || [];
    if (activity.length) {
      renderMiniList(
        "overview-activity",
        activity.slice(0, 8).map((item) => ({
          title: item.title || item.kind || "Activity",
          detail: [item.detail || "", item.at ? formatTime(item.at) : ""].filter(Boolean).join(" · ")
        })),
        "No local activity yet."
      );
    } else if (guard && guard.breach && typeof guard.breach === "object") {
      renderMiniList("overview-activity", [{ title: "Guard stopped the model", detail: String(guard.breach.message || (Array.isArray(guard.breach.reasons) ? guard.breach.reasons.join(", ") : "A saved limit was reached.")) }], "No local activity yet.");
    } else if (overview.guard && (overview.guard.last_event || overview.guard.last_line)) {
      renderMiniList("overview-activity", [{ title: eventText(overview.guard.last_event) || String(overview.guard.last_line || "") }], "No local activity yet.");
    } else {
      renderMiniList("overview-activity", [], "No local activity yet.");
    }
    updateChips(measured, runtime, overview.profile);
  };

  const loadOverview = async () => {
    const data = await request("/api/overview");
    state.overview = data;
    if (data.profile) state.profile = data.profile;
    if (data.first_run === true && !state.firstRun) {
      state.firstRun = true;
      openOnboarding(false);
    }
    renderOverview(data);
    if (!state.firstRun && !state.learning && data.learning) {
      state.learning = data.learning;
    }
    if (!state.firstRun && data.learning && data.learning.active_lesson === undefined) {
      try {
        const learning = await request("/api/learning");
        renderResumeCard(learning && learning.active_lesson);
      } catch (ignored) {
        /* Resume card stays hidden when learning data is unavailable. */
      }
    }
  };

  /* ---------------------------------------------------------------- */
  /* Onboarding                                                      */
  /* ---------------------------------------------------------------- */

  const measuredMachine = (m) => String((m && (m.arch || m.machine)) || "");

  const measuredGpus = (m) => {
    const raw = m && (m.gpus || m.accelerators);
    if (Array.isArray(raw)) return raw.map((item) => String(item)).filter(Boolean);
    if (typeof raw === "string" && raw.trim()) return [raw.trim()];
    return [];
  };

  const defaultLimits = (measured, questions, profile) => {
    const m = measured || {};
    const existing = (profile && profile.limits) || {};
    const defaults = {};
    (questions || []).forEach((question) => {
      if (question && question.id && question.default !== undefined) defaults[question.id] = question.default;
    });
    const ramMeasured = Number(m.ram_gb) > 0 ? Number(m.ram_gb) : 4;
    const diskMeasured = Number(m.disk_free_gb) > 0 ? Number(m.disk_free_gb) : 10;
    const cpus = Math.max(1, Number(m.cpu_count) || 2);
    const vramMeasured = Number(m.vram_gb) || 0;
    const gpuNames = measuredGpus(m);
    const gpuDefault = gpuNames.length > 0 && (vramMeasured > 0 || gpuNames.some((name) => /apple/i.test(name)));
    const ram = Number(existing.ram_limit_gb > 0 ? existing.ram_limit_gb : defaults.ram_limit_gb > 0 ? defaults.ram_limit_gb : Math.max(0.5, Math.min(ramMeasured * 0.5, 16)));
    const disk = Number(existing.disk_limit_gb > 0 ? existing.disk_limit_gb : defaults.disk_limit_gb > 0 ? defaults.disk_limit_gb : Math.max(0.5, Math.min(diskMeasured * 0.5, 50)));
    return {
      ram_limit_gb: ram,
      disk_limit_gb: disk,
      cpu_threads: Number(existing.cpu_threads || defaults.cpu_threads || Math.min(cpus, Math.max(1, Math.floor(cpus / 2)))),
      vram_limit_gb: Number(existing.vram_limit_gb !== undefined ? existing.vram_limit_gb : defaults.vram_limit_gb !== undefined ? defaults.vram_limit_gb : vramMeasured),
      allow_gpu: existing.allow_gpu !== undefined ? Boolean(existing.allow_gpu) : defaults.allow_gpu !== undefined ? Boolean(defaults.allow_gpu) : gpuDefault,
      model_gb_max: Number(existing.model_gb_max || defaults.model_gb_max || Math.max(0.4, Math.min(disk * 0.5, ram * 0.5))),
      on_demand_model: existing.on_demand_model !== undefined ? Boolean(existing.on_demand_model) : true
    };
  };

  const renderMeasured = (containerId, measured) => {
    const container = byId(containerId);
    if (!container) return;
    clearNode(container);
    const m = measured || {};
    const machine = measuredMachine(m);
    const gpuNames = measuredGpus(m);
    const rows = [
      ["Operating system", (m.os || m.platform || "Unknown") + (machine ? " · " + machine : "")],
      ["CPU", (m.cpu_count ? m.cpu_count + " threads · " : "") + (m.cpu_model || "Unknown")],
      ["Memory", m.ram_gb ? formatGb(m.ram_gb) : "Unknown"],
      ["Disk free", m.disk_free_gb !== undefined ? formatGb(m.disk_free_gb) : "Unknown"],
      ["Graphics", (gpuNames.length ? gpuNames.join(", ") : "None detected") + (m.vram_gb ? " · " + formatGb(m.vram_gb) + " VRAM" : "")],
      ["Workspace", m.workspace || "This computer"]
    ];
    rows.forEach(([label, value]) => {
      if (containerId === "system-measured") {
        const wrap = make("div", {}, [
          make("dt", { text: label }),
          make("dd", { text: String(value) })
        ]);
        container.appendChild(wrap);
      } else {
        container.appendChild(
          make("div", { className: "measured-item" }, [
            make("span", { text: label }),
            make("strong", { text: String(value) })
          ])
        );
      }
    });
  };

  const learningQuestions = (onboarding) => {
    if (!onboarding) return [];
    if (Array.isArray(onboarding.learning_questions)) return onboarding.learning_questions;
    if (Array.isArray(onboarding.questions)) {
      return onboarding.questions.filter((item) => item && item.group === "learning");
    }
    return [];
  };

  const questionDefault = (questions, id) => {
    const found = (questions || []).find((item) => item && item.id === id);
    return found && found.default !== undefined ? found.default : undefined;
  };

  const domainsFrom = (onboarding) => {
    if (onboarding && Array.isArray(onboarding.domains) && onboarding.domains.length) return onboarding.domains;
    if (state.learning && Array.isArray(state.learning.domains) && state.learning.domains.length) return state.learning.domains;
    return Object.keys(VIEW_META).length ? [
      "coding", "survival", "scavenging", "mechanical", "electrical", "agriculture",
      "water", "food", "first_aid", "shelter", "fire", "navigation", "energy",
      "radio", "toolcraft", "animal_care", "textiles", "weather", "repair",
      "security", "planning", "custom"
    ].map((id) => ({ id, name: id.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase()) })) : [];
  };

  const topicsFrom = (onboarding) => {
    const list = [];
    const seen = new Set();
    const add = (item) => {
      if (!item) return;
      const id = typeof item === "string" ? item : item.id || item.topic_id;
      if (!id || seen.has(id)) return;
      seen.add(id);
      list.push({
        id: String(id),
        title: String(item.title || item.name || id).replace(/_/g, " "),
        domain: String(item.domain || "custom")
      });
    };
    (onboarding && (onboarding.topics || (onboarding.learning && onboarding.learning.topics)) || []).forEach(add);
    if (!list.length && state.learning && Array.isArray(state.learning.topics)) state.learning.topics.forEach(add);
    return list;
  };

  const populateOrderControls = (onboarding, profile) => {
    const topics = topicsFrom(onboarding);
    const topicSelect = byId("onboard-order-topic");
    if (topicSelect) {
      clearNode(topicSelect);
      topics.forEach((topic) => {
        topicSelect.appendChild(make("option", { value: topic.id, text: topic.title + " (" + topic.domain + ")" }));
      });
    }
    const prefs = (profile && profile.preferences) || {};
    const existing = Array.isArray(prefs.order) ? prefs.order : Array.isArray(prefs.order_ids) ? prefs.order_ids : [];
    state.onboardingOrder = existing.map(String).filter((id) => topics.some((topic) => topic.id === id));
    renderOnboardOrderList(topics);
  };

  const renderOnboardOrderList = (topics) => {
    const list = byId("onboard-order-list");
    if (!list) return;
    clearNode(list);
    const source = topics || topicsFrom(state.onboarding);
    state.onboardingOrder.forEach((id, index) => {
      const topic = source.find((item) => item.id === id);
      const title = topic ? topic.title : id;
      const item = make("li", {}, [
        make("div", { className: "order-edit" }, [
          make("span", { text: title }),
          make("button", {
            type: "button",
            className: "button small secondary",
            text: "↑",
            disabled: index === 0,
            "aria-label": "Move up",
            on: { click: () => moveOnboardOrder(index, -1) }
          }),
          make("button", {
            type: "button",
            className: "button small secondary",
            text: "↓",
            disabled: index === state.onboardingOrder.length - 1,
            "aria-label": "Move down",
            on: { click: () => moveOnboardOrder(index, 1) }
          }),
          make("button", {
            type: "button",
            className: "button small danger",
            text: "Remove",
            on: { click: () => { state.onboardingOrder.splice(index, 1); renderOnboardOrderList(); } }
          })
        ])
      ]);
      list.appendChild(item);
    });
  };

  const moveOnboardOrder = (index, delta) => {
    const target = index + delta;
    if (target < 0 || target >= state.onboardingOrder.length) return;
    const items = state.onboardingOrder;
    const temp = items[index];
    items[index] = items[target];
    items[target] = temp;
    renderOnboardOrderList();
  };

  const populateOnboardingForm = (onboarding) => {
    const data = onboarding || {};
    const measured = data.measured || state.measured || {};
    const profile = data.profile || state.profile || {};
    const prefs = profile.preferences || {};
    const questions = data.questions || [];
    const limits = defaultLimits(measured, questions, profile);

    renderMeasured("onboarding-measured", measured);
    const setValue = (id, value) => {
      const node = byId(id);
      if (node) node.value = value === undefined || value === null ? "" : String(value);
    };
    setValue("onboard-ram", limits.ram_limit_gb);
    setValue("onboard-disk", limits.disk_limit_gb);
    setValue("onboard-threads", limits.cpu_threads);
    setValue("onboard-vram", limits.vram_limit_gb);
    setValue("onboard-model-gb", limits.model_gb_max);
    const allowGpu = byId("onboard-allow-gpu");
    if (allowGpu) allowGpu.checked = Boolean(limits.allow_gpu);
    const onDemand = byId("onboard-on-demand");
    if (onDemand) onDemand.checked = limits.on_demand_model !== false;
    const ramMax = Number(measured.ram_gb) > 0 ? Number(measured.ram_gb) : 1000000;
    const diskMax = Number(measured.disk_free_gb) > 0 ? Number(measured.disk_free_gb) : 1000000;
    const cpuMax = Math.max(1, Number(measured.cpu_count) || 1);
    const vramMax = Math.max(0, Number(measured.vram_gb) || 0);
    const ramInput = byId("onboard-ram");
    const diskInput = byId("onboard-disk");
    const threadInput = byId("onboard-threads");
    const vramInput = byId("onboard-vram");
    const modelInput = byId("onboard-model-gb");
    if (ramInput) ramInput.max = String(ramMax);
    if (diskInput) diskInput.max = String(diskMax);
    if (threadInput) threadInput.max = String(cpuMax);
    if (vramInput) vramInput.max = String(vramMax);
    setText("onboard-ram-hint", "Measured: " + formatGb(measured.ram_gb));
    setText("onboard-disk-hint", "Free now: " + formatGb(measured.disk_free_gb));
    setText("onboard-threads-hint", "Measured CPU threads: " + cpuMax);
    setText("onboard-vram-hint", measured.vram_gb ? "Measured VRAM: " + formatGb(measured.vram_gb) : "No GPU VRAM detected");
    if (modelInput) modelInput.max = String(Math.max(0.1, Number(limits.disk_limit_gb || diskMax)));

    const goalsBox = byId("onboard-goals");
    if (goalsBox && !state.onboardingPopulated) {
      clearNode(goalsBox);
      const chosen = new Set(Array.isArray(prefs.goals) ? prefs.goals.map(String) : []);
      const goalChoices = [
        ...GOAL_OPTIONS
      ];
      const questionGoals = questions.find((item) => item && item.id === "goals");
      if (!chosen.size) {
        const defaults = questionGoals && (questionGoals.default !== undefined ? questionGoals.default : questionGoals.default_value);
        const list = Array.isArray(defaults) ? defaults : (defaults ? [defaults] : ["not_sure"]);
        list.forEach((item) => {
          const value = typeof item === "string" ? item : (item && (item.value || item.id)) || "";
          if (value) chosen.add(String(value));
        });
      }
      const fromQuestion = questionGoals && Array.isArray(questionGoals.choices) ? questionGoals.choices : [];
      const seen = new Set();
      const merged = [];
      fromQuestion.forEach((choice) => {
        const value = typeof choice === "string" ? choice : choice.value || choice.id || "";
        const label = typeof choice === "string" ? choice : choice.label || choice.name || value;
        if (!value || seen.has(value)) return;
        seen.add(value);
        merged.push([value, label]);
      });
      goalChoices.forEach(([value, label]) => {
        if (!seen.has(value)) {
          seen.add(value);
          merged.push([value, label]);
        }
      });
      merged.forEach(([value, label]) => {
        const input = make("input", {
          type: "checkbox",
          id: "onboard-goal-" + value,
          value,
          checked: chosen.has(value)
        });
        goalsBox.appendChild(
          make("label", { className: "check-line", for: "onboard-goal-" + value }, [input, label])
        );
      });
    }

    const topicsSelect = byId("onboard-topics");
    if (topicsSelect && !state.onboardingPopulated) {
      clearNode(topicsSelect);
      const selected = new Set(Array.isArray(prefs.topics) ? prefs.topics.map(String) : []);
      const allTopics = topicsFrom(data);
      allTopics.forEach((topic) => {
        const option = make("option", {
          value: topic.id,
          text: topic.title + " · " + topic.domain
        });
        if (selected.has(topic.id)) option.selected = true;
        topicsSelect.appendChild(option);
      });
    }
    setValue(
      "onboard-custom-topics",
      Array.isArray(prefs.custom_topics) ? prefs.custom_topics.join("\n") : (prefs.custom_topics ? String(prefs.custom_topics) : "")
    );

    const mode = String(prefs.order_mode || prefs.order || "recommended").toLowerCase() === "user" ? "user" : "recommended";
    const recommended = byId("onboard-order-recommended");
    const userMode = byId("onboard-order-user");
    if (recommended) recommended.checked = mode === "recommended";
    if (userMode) userMode.checked = mode === "user";
    const builder = byId("onboard-order-builder");
    if (builder) builder.hidden = mode !== "user";
    populateOrderControls(data, profile);

    setValue("onboard-experience", prefs.experience || questionDefault(learningQuestions(data), "experience") || "beginner");
    const sessionMinutes = byId("onboard-session-minutes");
    if (sessionMinutes) {
      const sessionDefault = questionDefault(learningQuestions(data), "session_minutes") || 15;
      let minutes = prefs.session_minutes || sessionDefault;
      const number = Number(minutes);
      if (!Array.from(sessionMinutes.options).some((option) => option.value === String(minutes))) {
        if (Number.isFinite(number) && number >= 5 && number <= 180) {
          const rounded = String(Math.round(number));
          sessionMinutes.appendChild(make("option", { value: rounded, text: rounded + " minutes" }));
          minutes = rounded;
        } else {
          minutes = sessionDefault;
        }
      }
      sessionMinutes.value = String(minutes);
    }
    setValue("onboard-style", prefs.style || questionDefault(learningQuestions(data), "style") || "mixed");
    setValue("onboard-local-context", prefs.local_context || "");
    setValue("onboard-region", prefs.region || questionDefault(learningQuestions(data), "region") || "");
    setValue("onboard-units", prefs.units || questionDefault(learningQuestions(data), "units") || "metric");
    setValue("onboard-emergency-number", prefs.emergency_number || questionDefault(learningQuestions(data), "emergency_number") || "");
    state.onboardingPopulated = true;
    const close = byId("onboarding-close");
    if (close) close.hidden = state.firstRun;
  };

  const openOnboarding = (reopen) => {
    const overlay = byId("onboarding-overlay");
    if (!overlay) return;
    if (reopen) {
      request("/api/onboarding").then((data) => {
        state.onboarding = data || state.onboarding;
        state.onboardingPopulated = false;
        populateOnboardingForm(state.onboarding);
        overlay.hidden = false;
        const close = byId("onboarding-close");
        if (close) close.hidden = false;
        const modal = overlay.querySelector(".modal");
        if (modal) modal.focus();
      }).catch((error) => toast(friendlyApiError(error, "Setup could not reload."), true));
      return;
    }
    overlay.hidden = false;
    const modal = overlay.querySelector(".modal");
    if (modal) modal.focus();
    const close = byId("onboarding-close");
    if (close) close.hidden = Boolean(state.firstRun);
  };

  const closeOnboarding = () => {
    const overlay = byId("onboarding-overlay");
    if (overlay) overlay.hidden = true;
  };

  const collectOnboarding = () => {
    const numberValue = (id) => Number(byId(id) ? byId(id).value : 0);
    const limits = {
      ram_limit_gb: numberValue("onboard-ram"),
      disk_limit_gb: numberValue("onboard-disk"),
      cpu_threads: Math.round(numberValue("onboard-threads")),
      vram_limit_gb: numberValue("onboard-vram"),
      model_gb_max: numberValue("onboard-model-gb"),
      allow_gpu: Boolean(byId("onboard-allow-gpu") && byId("onboard-allow-gpu").checked),
      on_demand_model: Boolean(byId("onboard-on-demand") && byId("onboard-on-demand").checked)
    };
    const goals = Array.from(document.querySelectorAll("#onboard-goals input[type=checkbox]:checked")).map((input) => input.value);
    const topics = Array.from(byId("onboard-topics") ? byId("onboard-topics").selectedOptions : []).map((option) => option.value);
    const customText = byId("onboard-custom-topics") ? byId("onboard-custom-topics").value : "";
    const custom = customText.split(/\r?\n/).map((line) => line.trim()).filter(Boolean).slice(0, 100);
    const orderMode = byId("onboard-order-user") && byId("onboard-order-user").checked ? "user" : "recommended";
    const sessionMinutes = Number(byId("onboard-session-minutes") ? byId("onboard-session-minutes").value : 15);
    const preferences = {
      goals,
      topics,
      custom_topics: custom,
      order_mode: orderMode,
      order: orderMode === "user" ? state.onboardingOrder.slice() : [],
      order_ids: orderMode === "user" ? state.onboardingOrder.slice() : [],
      experience: byId("onboard-experience") ? byId("onboard-experience").value : "beginner",
      session_minutes: sessionMinutes,
      style: byId("onboard-style") ? byId("onboard-style").value : "mixed",
      local_context: byId("onboard-local-context") ? byId("onboard-local-context").value.trim() : ""
    };
    const learningFields = {
      region: byId("onboard-region") ? byId("onboard-region").value.trim() : "",
      units: byId("onboard-units") ? byId("onboard-units").value : "metric",
      emergency_number: byId("onboard-emergency-number") ? byId("onboard-emergency-number").value.trim() : ""
    };
    return { limits, preferences, learning: { ...preferences, ...learningFields } };
  };

  const validateOnboarding = (payload) => {
    const limits = payload.limits;
    const m = state.measured || {};
    if (!Number.isFinite(limits.ram_limit_gb) || limits.ram_limit_gb <= 0) return "Enter a RAM limit in GB greater than zero.";
    if (!Number.isFinite(limits.disk_limit_gb) || limits.disk_limit_gb <= 0) return "Enter a disk space limit in GB greater than zero.";
    if (!Number.isFinite(limits.cpu_threads) || limits.cpu_threads < 1) return "Enter at least one CPU thread.";
    if (!Number.isFinite(limits.vram_limit_gb) || limits.vram_limit_gb < 0) return "Enter a VRAM limit of zero or more.";
    if (!Number.isFinite(limits.model_gb_max) || limits.model_gb_max <= 0) return "Enter a maximum model size greater than zero.";
    if (Number(m.ram_gb) > 0 && limits.ram_limit_gb > Number(m.ram_gb) + 0.01) return "RAM limit cannot exceed measured RAM (" + formatGb(m.ram_gb) + ").";
    if (Number(m.disk_free_gb) > 0 && limits.disk_limit_gb > Number(m.disk_free_gb) + 0.01) return "Disk limit cannot exceed free disk space (" + formatGb(m.disk_free_gb) + ").";
    if (Number(m.cpu_count) > 0 && limits.cpu_threads > Number(m.cpu_count)) return "CPU threads cannot exceed " + m.cpu_count + ".";
    if (Number(m.vram_gb) > 0 && limits.vram_limit_gb > Number(m.vram_gb) + 0.01) return "VRAM limit cannot exceed measured VRAM (" + formatGb(m.vram_gb) + ").";
    if (Number(m.vram_gb) <= 0 && limits.vram_limit_gb > 0) return "No GPU VRAM was detected; set VRAM limit to 0.";
    if (limits.model_gb_max > limits.disk_limit_gb + 0.01) return "Maximum model size must fit inside the disk limit.";
    return "";
  };

  const submitOnboarding = async (event) => {
    event.preventDefault();
    setError("onboarding-error", "");
    const payload = collectOnboarding();
    const problem = validateOnboarding(payload);
    if (problem) {
      setError("onboarding-error", problem);
      return;
    }
    const submit = byId("onboarding-submit");
    const notes = byId("onboarding-note");
    if (notes) notes.textContent = "Saving limits and learning goals…";
    setBusy(submit, true, "Saving…", "Save and enter Command Center");
    try {
      if (state.firstRun) {
        const result = await request("/api/onboarding", {
          method: "POST",
          body: { ...payload, confirm: true },
          timeout: 120000
        });
        state.firstRun = false;
        state.profile = result.profile || state.profile || { limits: payload.limits, preferences: payload.preferences, completed: true };
      } else {
        // Save system limits first, then the learning profile. This order keeps
        // the shared learning fields from the older system snapshot.
        const sysResult = await request("/api/system", {
          method: "POST",
          body: { limits: payload.limits, preferences: payload.preferences },
          timeout: 60000
        });
        const learnResult = await request("/api/learning/profile", {
          method: "POST",
          body: payload.learning,
          timeout: 60000
        });
        state.profile = sysResult.profile || state.profile || { limits: payload.limits, preferences: payload.preferences, completed: true };
        if (learnResult && learnResult.profile) {
          if (!state.learning) state.learning = {};
          state.learning.profile = learnResult.profile;
        }
      }
      if (state.profile) {
        state.profile.limits = payload.limits;
        state.profile.preferences = payload.preferences;
      }
      closeOnboarding();
      if (notes) notes.textContent = "";
      toast("Limits and learning goals saved.");
      await loadOverview();
      try {
        const modelData = await request("/api/model");
        state.model = normalizeRuntime(modelData);
        updateModelPill(state.model);
      } catch (ignored) {
        /* Model status can refresh later. */
      }
      await refreshPeerSettings();
      if (state.activeView === "home") await loadHome();
      if (state.activeView === "learn") await loadLearning();
      if (state.activeView === "system") await loadSystem();
    } catch (error) {
      setError("onboarding-error", friendlyApiError(error, "Setup could not be saved."));
    } finally {
      setBusy(submit, false, "Saving…", "Save and enter Command Center");
    }
  };

  const bindOnboarding = () => {
    const form = byId("onboarding-form");
    if (form) form.addEventListener("submit", submitOnboarding);
    const close = byId("onboarding-close");
    if (close) close.addEventListener("click", () => {
      if (!state.firstRun) closeOnboarding();
    });
    const recommended = byId("onboard-order-recommended");
    const user = byId("onboard-order-user");
    const syncMode = () => {
      const builder = byId("onboard-order-builder");
      if (builder) builder.hidden = !(user && user.checked);
    };
    if (recommended) recommended.addEventListener("change", syncMode);
    if (user) user.addEventListener("change", syncMode);
    const addOrder = byId("onboard-order-add");
    if (addOrder) addOrder.addEventListener("click", () => {
      const select = byId("onboard-order-topic");
      const id = select ? select.value : "";
      if (!id) return;
      if (!state.onboardingOrder.includes(id)) state.onboardingOrder.push(id);
      renderOnboardOrderList();
    });
    const defaults = byId("onboarding-defaults");
    if (defaults) defaults.addEventListener("click", () => {
      const safe = defaultLimits(state.measured, (state.onboarding && state.onboarding.questions) || [], null);
      const setValue = (id, value) => { const node = byId(id); if (node) node.value = String(value); };
      setValue("onboard-ram", safe.ram_limit_gb);
      setValue("onboard-disk", safe.disk_limit_gb);
      setValue("onboard-threads", safe.cpu_threads);
      setValue("onboard-vram", safe.vram_limit_gb);
      setValue("onboard-model-gb", safe.model_gb_max);
      const gpu = byId("onboard-allow-gpu");
      if (gpu) gpu.checked = Boolean(safe.allow_gpu);
      const demand = byId("onboard-on-demand");
      if (demand) demand.checked = true;
      setError("onboarding-error", "");
      toast("Safe limits filled in from this computer. Review them and save.");
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !state.firstRun) {
        const overlay = byId("onboarding-overlay");
        if (overlay && !overlay.hidden) closeOnboarding();
      }
    });
  };

  /* ---------------------------------------------------------------- */
  /* System and model                                                */
  /* ---------------------------------------------------------------- */

  const fillSystemForm = (limits) => {
    const values = limits || {};
    const setValue = (id, value) => {
      const node = byId(id);
      if (node && value !== undefined && value !== null) node.value = String(value);
    };
    setValue("system-ram", values.ram_limit_gb);
    setValue("system-disk", values.disk_limit_gb);
    setValue("system-threads", values.cpu_threads);
    setValue("system-vram", values.vram_limit_gb);
    setValue("system-model-gb", values.model_gb_max);
    const gpu = byId("system-allow-gpu");
    if (gpu) gpu.checked = Boolean(values.allow_gpu);
    const demand = byId("system-on-demand");
    if (demand) demand.checked = values.on_demand_model !== false;
  };

  const collectSystemForm = () => {
    const numberValue = (id) => Number(byId(id) ? byId(id).value : 0);
    return {
      ram_limit_gb: numberValue("system-ram"),
      disk_limit_gb: numberValue("system-disk"),
      cpu_threads: Math.round(numberValue("system-threads")),
      vram_limit_gb: numberValue("system-vram"),
      model_gb_max: numberValue("system-model-gb"),
      allow_gpu: Boolean(byId("system-allow-gpu") && byId("system-allow-gpu").checked),
      on_demand_model: Boolean(byId("system-on-demand") && byId("system-on-demand").checked)
    };
  };

  const renderModelCatalog = (runtime) => {
    const container = byId("model-catalog");
    if (!container) return;
    clearNode(container);
    const catalog = runtime.catalog || runtime.models || [];
    if (!Array.isArray(catalog) || !catalog.length) {
      container.appendChild(make("p", { className: "empty-note", text: "No model catalog was reported by the local service." }));
      return;
    }
    catalog.forEach((item) => {
      const key = String(item.key || item.id || item.name || "");
      const label = String(item.label || item.title || item.file || key || "Model");
      const size = item.gb !== undefined ? formatGb(item.gb) : item.size || "";
      const ram = item.ram ? " · needs about " + item.ram : "";
      const note = item.note || item.description || "";
      const installed = Boolean(item.provisioned || item.installed);
      const fits = item.fits_limits !== false;
      const limitReasons = Array.isArray(item.limit_reasons) ? item.limit_reasons.filter(Boolean).map(String) : [];
      const status = [
        installed ? "Installed" : "",
        !fits ? "Does not fit your saved limits" : "",
        ...limitReasons
      ].filter(Boolean).join(" · ");
      const button = make("button", {
        type: "button",
        className: "button small primary",
        text: installed ? "Installed" : fits ? "Provision model" : "Does not fit limits",
        disabled: installed || !fits,
        on: { click: () => provisionModel(key, label, button) }
      });
      container.appendChild(
        make("div", { className: "list-item" }, [
          make("div", { className: "item-main" }, [
            make("strong", { text: label }),
            make("span", { className: "item-detail", text: [key, size + ram, note, status].filter(Boolean).join(" · ") })
          ]),
          make("div", { className: "item-actions" }, [button])
        ])
      );
    });
  };

  const renderModelDiskPlan = (runtime) => {
    const info = runtime && typeof runtime === "object" ? runtime : {};
    const raw = info.provision_disk || (info.runtime && typeof info.runtime === "object" ? info.runtime.provision_disk : null);
    const plan = raw && typeof raw === "object" ? raw : null;
    if (!plan) {
      setText("model-disk-line", "");
      return;
    }
    const parts = [];
    const key = String(plan.model_key || info.model_key || "");
    if (key) parts.push("Disk check for " + key);
    const needed = Number(plan.total_needed_gb !== undefined ? plan.total_needed_gb : plan.needed_gb);
    const freeBefore = Number(plan.free_before_gb);
    const freeAfter = Number(plan.free_after_gb);
    if (Number.isFinite(needed)) parts.push("needs " + formatGb(needed));
    if (Number.isFinite(freeBefore)) parts.push(formatGb(freeBefore) + " free now");
    if (Number.isFinite(freeAfter)) parts.push(formatGb(freeAfter) + " free after");
    const resumed = Number(plan.resumed_bytes || 0);
    if (plan.resume || resumed > 0) parts.push("resumes with " + formatBytes(resumed) + " already saved");
    if (plan.enough_space === false) parts.push("Not enough free disk space. Free space before downloading.");
    else if (plan.enough_space === true) parts.push("Enough disk space is free.");
    setText("model-disk-line", parts.join(" · "));
  };

  const renderModel = (data) => {
    const runtime = normalizeRuntime(data);
    state.model = runtime;
    setText("model-state-line", "State: " + String(runtime.state || (runtime.running ? "running" : "unknown")).replace(/_/g, " "));
    setText("model-message", runtime.message || (runtime.runtime_found && runtime.model_found
      ? "The app-local engine and model are ready. Start it when you want to use AI."
      : "Provision a verified local model and engine once. No download starts until you confirm."));
    renderModelDiskPlan(runtime);
    const start = byId("model-start");
    const stop = byId("model-stop");
    const ready = Boolean(runtime.model_found && runtime.runtime_found);
    const running = Boolean(runtime.running || runtime.state === "running");
    if (start) start.disabled = running || !ready;
    if (stop) stop.disabled = !running;
    const guard = runtime.guard || null;
    setText("model-guard-line", guardText(guard));
    setText("model-guard-detail", guardDetail(guard));
    renderModelCatalog(runtime);
    renderModelHousekeeping(state.systemHousekeeping || {}, runtime);
    updateModelPill(runtime);
    updateChips(state.measured, runtime, state.profile);
  };

  const formatBytes = (value) => {
    const bytes = Number(value);
    if (!Number.isFinite(bytes) || bytes < 0) return "";
    if (bytes >= 1073741824) return formatNumber(bytes / 1073741824, 2) + " GB";
    if (bytes >= 1048576) return formatNumber(bytes / 1048576, 1) + " MB";
    if (bytes >= 1024) return formatNumber(bytes / 1024, 0) + " KB";
    return formatNumber(bytes, 0) + " B";
  };

  const modelKeyOf = (item) => String((item && (item.key || item.model_key || item.id || item.name)) || "");

  const renderModelHousekeeping = (housekeeping, runtime) => {
    const box = byId("model-housekeeping");
    if (!box) return;
    clearNode(box);
    const hk = housekeeping && typeof housekeeping === "object" ? housekeeping : {};
    const hkModels = Array.isArray(hk.models) ? hk.models : [];
    const catalog = runtime ? (Array.isArray(runtime.catalog) ? runtime.catalog : Array.isArray(runtime.models) ? runtime.models : []) : [];
    const order = [];
    const map = new Map();
    const merge = (item) => {
      if (!item || typeof item !== "object") return;
      const key = modelKeyOf(item);
      if (!key) return;
      if (!map.has(key)) {
        order.push(key);
        map.set(key, {});
      }
      const current = map.get(key);
      const hasInstallFlag = item.provisioned !== undefined || item.installed !== undefined || item.downloaded !== undefined || item.on_disk !== undefined;
      const installed = Boolean(item.provisioned || item.installed || item.downloaded || item.on_disk);
      const sizeBytes = Number(item.size_bytes !== undefined ? item.size_bytes : item.bytes);
      const sizeGb = Number(item.size_gb !== undefined ? item.size_gb : item.gb);
      const label = String(item.label || item.title || item.file || current.label || key);
      const next = { ...current };
      next.key = key;
      next.label = label || key;
      if (Number.isFinite(sizeBytes) && sizeBytes >= 0) next.sizeBytes = sizeBytes;
      if (Number.isFinite(sizeGb) && sizeGb >= 0) next.sizeGb = sizeGb;
      if (hasInstallFlag) next.installed = installed;
      if (item.note || item.description) next.note = String(item.note || item.description);
      map.set(key, next);
    };
    hkModels.forEach(merge);
    catalog.forEach(merge);
    const installedKeys = order.filter((key) => Boolean(map.get(key) && map.get(key).installed));
    if (!installedKeys.length) {
      box.appendChild(make("p", { className: "empty-note", text: "No local models are on disk." }));
      return;
    }
    const runtimeInfo = runtime || state.model || {};
    const running = Boolean(runtimeInfo.running || runtimeInfo.state === "running");
    const activeKey = modelKeyOf(runtimeInfo.current || runtimeInfo.active || {}) || String(runtimeInfo.model_key || "");
    installedKeys.forEach((key) => {
      const item = map.get(key) || { key, label: key };
      const size = item.sizeBytes !== undefined ? formatBytes(item.sizeBytes) : item.sizeGb !== undefined ? formatGb(item.sizeGb) : "size unknown";
      const isActive = running && (!activeKey || activeKey === key);
      const actions = [make("button", {
        type: "button",
        className: "button small danger",
        text: "Remove",
        disabled: isActive,
        title: isActive ? "Stop the model before removing it" : "Remove local model files",
        on: { click: (event) => { if (event && event.preventDefault) event.preventDefault(); removeModel(key, item.label, event && event.target ? event.target : null); } }
      })];
      box.appendChild(make("div", { className: "list-item" }, [
        make("div", { className: "item-main" }, [
          make("strong", { text: String(item.label || key) }),
          make("span", { className: "item-detail", text: [key, size, "on disk", item.note || ""].filter(Boolean).join(" · ") })
        ]),
        make("div", { className: "item-actions" }, actions)
      ]));
    });
  };

  const removeModel = async (key, label, button) => {
    if (!key) return;
    if (!window.confirm("Remove the local model files for “" + String(label || key) + "”? You can provision it again later.")) return;
    setError("model-error", "");
    setText("model-download-note", "Removing local model files…");
    setBusy(button, true, "Removing…", "Remove");
    try {
      const data = await request("/api/model/remove", {
        method: "POST",
        body: { model_key: key, confirm: true },
        timeout: 60000
      });
      const hk = state.systemHousekeeping && typeof state.systemHousekeeping === "object" ? state.systemHousekeeping : {};
      if (Array.isArray(hk.models)) {
        state.systemHousekeeping = { ...hk, models: hk.models.filter((item) => modelKeyOf(item) !== key) };
      }
      renderModel(data && data.runtime ? data.runtime : state.model || {});
      toast("Model files removed.");
      await loadSystem();
    } catch (error) {
      setError("model-error", friendlyApiError(error, "That model could not be removed."));
    } finally {
      setText("model-download-note", "");
      setBusy(button, false, "Removing…", "Remove");
    }
  };

  const renderBackupReminder = (housekeeping) => {
    const hk = housekeeping && typeof housekeeping === "object" ? housekeeping : {};
    const stamp = hk.last_backup_at || "";
    const name = String(hk.last_backup_name || "");
    if (!stamp) {
      setText("backup-reminder", "No local backup recorded yet. Create one under Backup and move.");
      return;
    }
    const date = new Date(typeof stamp === "number" ? stamp * 1000 : stamp);
    if (Number.isNaN(date.getTime())) {
      setText("backup-reminder", "Last backup: " + formatTime(stamp) + (name ? " · " + name : ""));
      return;
    }
    const days = Math.floor((Date.now() - date.getTime()) / 86400000);
    let note = "Last backup: " + formatTime(stamp) + (name ? " · " + name : "");
    if (days > 7) note += " · older than 7 days. Make a new backup.";
    else note += " · recent.";
    setText("backup-reminder", note);
  };

  const loadSystem = async () => {
    setError("system-error", "");
    const data = await request("/api/system");
    state.systemHousekeeping = data.housekeeping && typeof data.housekeeping === "object" ? data.housekeeping : {};
    renderBackupReminder(state.systemHousekeeping);
    try {
      renderBackupStatus(await request("/api/backup/status", { timeout: 30000 }));
    } catch (ignored) {
      setText("backup-status-line", "Backup change tracking could not load.");
    }
    await loadBackupSchedule().catch(() => {});
    if (state.modelHealth) renderModelHealth(state.modelHealth);
    else setText("model-health-note", "Choose Check model health to inspect the local engine and model files.");
    const profile = data.profile || state.profile || {};
    const measured = data.measured || (profile && profile.measured) || state.measured || {};
    const limits = data.limits || profile.limits || defaultLimits(measured, [], profile);
    state.profile = { ...(state.profile || {}), ...(profile || {}), limits };
    state.measured = measured;
    renderMeasured("system-measured", measured);
    fillSystemForm(limits);
    updateChips(measured, state.model, state.profile);
    const note = byId("system-measured");
    if (note && data.first_run) setError("system-error", "First-run setup is not complete yet.");
    try {
      const canonicalModel = data && data.model && typeof data.model === "object" ? data.model : null;
      if (canonicalModel) {
        renderModel(canonicalModel);
      } else {
        const modelData = await request("/api/model");
        renderModel(modelData);
      }
      try {
        const proofData = await request("/api/model/proof");
        state.fitCard = proofData.fit_card || null;
        state.fitCardFull = proofData.card || null;
        applyFitCardToSystem(state.fitCard);
      } catch (ignored) {
        applyFitCardToSystem(state.fitCard || null);
      }
      try {
        renderPeers(await request("/api/model/peers"));
      } catch (ignored) {
        setText("peer-status", "Model endpoint settings could not load.");
      }
    } catch (error) {
      setError("model-error", friendlyApiError(error, "Model status could not load."));
    }
  };

  const stopModelJobPolling = () => {
    if (state.modelJobTimer) {
      window.clearTimeout(state.modelJobTimer);
      state.modelJobTimer = 0;
    }
  };

  const setModelJobUi = (job) => {
    const progress = byId("model-download-progress");
    const cancel = byId("model-provision-cancel");
    const active = Boolean(job && (job.active || job.state === "running"));
    if (cancel) cancel.hidden = !active;
    if (progress) {
      progress.hidden = !job;
      if (job) {
        const percent = Number(job.percent);
        progress.max = 100;
        progress.value = Number.isFinite(percent) ? Math.max(0, Math.min(100, percent)) : 0;
      }
    }
    if (job) {
      const parts = [];
      if (job.message) parts.push(String(job.message));
      if (job.percent !== null && job.percent !== undefined && Number.isFinite(Number(job.percent))) parts.push(String(job.percent) + "%");
      if (job.received_bytes) parts.push(formatBytes(job.received_bytes) + (job.total_bytes ? " of " + formatBytes(job.total_bytes) : ""));
      if (job.speed_bps !== null && job.speed_bps !== undefined && Number(job.speed_bps) > 0) parts.push(formatBytes(job.speed_bps) + "/s");
      if (job.eta_seconds !== null && job.eta_seconds !== undefined && Number.isFinite(Number(job.eta_seconds))) parts.push("about " + formatDuration(job.eta_seconds) + " left");
      if (job.resuming || Number(job.resumed_bytes || 0) > 0) parts.push("resumed " + formatBytes(job.resumed_bytes || 0));
      if (job.free_disk_after_gb !== null && job.free_disk_after_gb !== undefined) parts.push(formatGb(job.free_disk_after_gb) + " free after");
      setText("model-job-line", parts.join(" · "));
    } else {
      setText("model-job-line", "");
    }
  };

  const pollModelJob = async (button, key, label) => {
    stopModelJobPolling();
    let data;
    try {
      data = await request("/api/model/provision/status", { timeout: 30000 });
    } catch (error) {
      setModelJobUi(null);
      setError("model-error", friendlyApiError(error, "Download status could not be read."));
      setBusy(button, false, "Downloading or checking files…", "Provision model");
      return;
    }
    const job = data && data.job && typeof data.job === "object" ? data.job : null;
    setModelJobUi(job);
    if (data && data.active) {
      state.modelJobTimer = window.setTimeout(() => { pollModelJob(button, key, label); }, 700);
      return;
    }
    setBusy(button, false, "Downloading or checking files…", "Provision model");
    if (job && job.state === "success") {
      setText("model-download-note", "Model files are ready.");
      setError("model-error", "");
      try {
        renderModel(await request("/api/model"));
      } catch (ignored) { /* keep the job result visible */ }
      toast("Model provisioned and verified.");
    } else if (job && job.state === "cancelled") {
      setText("model-download-note", "Download cancelled. Partial files can resume later.");
      setError("model-error", "");
    } else if (job && job.state === "failed") {
      setText("model-download-note", "");
      setError("model-error", String(job.error || "The model could not be provisioned."));
    } else {
      setText("model-download-note", "");
    }
  };

  const provisionModel = async (key, label, button) => {
    if (!key) return;
    const ok = window.confirm(
      "Download and verify " + label + " plus the app-local engine into this OffGrid folder?\n\n" +
      "This uses network once. It checks pinned SHA-256 values and respects your disk and RAM limits."
    );
    if (!ok) return;
    setError("model-error", "");
    try {
      const statusData = await request("/api/model/provision/status", { timeout: 15000 });
      const plan = statusData && (statusData.provision_disk || (statusData.runtime && statusData.runtime.provision_disk));
      if (plan && plan.enough_space === false && (!plan.model_key || String(plan.model_key) === String(key))) {
        setError("model-error", "Not enough free disk space: need " + formatGb(plan.total_needed_gb || plan.needed_gb) + ", but only " + formatGb(plan.free_before_gb) + " is free.");
        setText("model-download-note", "");
        return;
      }
    } catch (ignored) { /* the server re-checks disk space before download */ }
    setText("model-download-note", "Starting the download job…");
    const progress = byId("model-download-progress");
    if (progress) progress.hidden = false;
    setBusy(button, true, "Downloading or checking files…", "Provision model");
    let useSync = false;
    try {
      const started = await request("/api/model/provision/start", {
        method: "POST",
        body: { model_key: key, allow_download: true },
        timeout: 30000
      });
      const job = started && started.job && typeof started.job === "object" ? started.job : null;
      if (job) {
        setText("model-download-note", "Download in progress. You can keep using other pages or cancel.");
        setModelJobUi(job);
        state.modelJobTimer = window.setTimeout(() => { pollModelJob(button, key, label); }, 150);
        return;
      }
      useSync = true;
    } catch (error) {
      const status = Number(error && error.status);
      if (status !== 404 && status !== 405) {
        setText("model-download-note", "");
        if (progress) progress.hidden = true;
        setBusy(button, false, "Downloading or checking files…", "Provision model");
        setError("model-error", friendlyApiError(error, "The model could not be provisioned."));
        return;
      }
      useSync = true;
    }
    if (useSync) {
      try {
        const data = await request("/api/model/provision", {
          method: "POST",
          body: { model_key: key, allow_download: true },
          timeout: 900000
        });
        setText("model-download-note", "");
        setModelJobUi(null);
        renderModel(data);
        toast("Model provisioned and verified.");
      } catch (error) {
        setError("model-error", friendlyApiError(error, "The model could not be provisioned."));
      } finally {
        setText("model-download-note", "");
        if (progress) progress.hidden = true;
        setBusy(button, false, "Downloading or checking files…", "Provision model");
      }
    }
  };

  const cancelModelDownload = async () => {
    setError("model-error", "");
    try {
      const data = await request("/api/model/provision/cancel", { method: "POST", body: {}, timeout: 30000 });
      setModelJobUi(data && data.job ? data.job : null);
      setText("model-download-note", "Cancelling the download. Partial files stay for resume.");
    } catch (error) {
      setError("model-error", friendlyApiError(error, "The download could not be cancelled."));
    }
  };

  const cleanupModelPartials = async () => {
    if (!window.confirm("Remove partial model downloads and stale staging files? Finished models stay.")) return;
    setError("model-error", "");
    const button = byId("model-cleanup-partials");
    setBusy(button, true, "Cleaning…", "Clean partial downloads");
    try {
      const data = await request("/api/model/provision/cleanup", { method: "POST", body: {}, timeout: 60000 });
      const removed = Array.isArray(data.removed) ? data.removed.length : 0;
      const freed = Number(data.freed_bytes || 0);
      setText("model-job-line", "Removed " + removed + " partial file" + (removed === 1 ? "" : "s") + (freed ? ", freed " + formatBytes(freed) : "") + ".");
      setText("model-download-note", removed ? "Partial downloads cleaned." : "No partial downloads were found.");
      if (data && data.runtime) renderModel(data.runtime);
    } catch (error) {
      setError("model-error", friendlyApiError(error, "Partial downloads could not be cleaned."));
    } finally {
      setBusy(button, false, "Cleaning…", "Clean partial downloads");
    }
  };

  const startModel = async () => {
    const button = byId("model-start");
    setError("model-error", "");
    setBusy(button, true, "Starting…", "Start model");
    try {
      const data = await request("/api/model/start", { method: "POST", body: {}, timeout: 180000 });
      renderModel(data);
      toast("Embedded model started on loopback.");
    } catch (error) {
      setError("model-error", friendlyApiError(error, "The embedded model could not start."));
    } finally {
      setBusy(button, false, "Starting…", "Start model");
    }
  };

  const stopModel = async () => {
    const button = byId("model-stop");
    setError("model-error", "");
    setBusy(button, true, "Stopping…", "Stop model");
    try {
      const data = await request("/api/model/stop", { method: "POST", body: {}, timeout: 60000 });
      renderModel(data);
      toast("Embedded model stopped.");
    } catch (error) {
      setError("model-error", friendlyApiError(error, "The embedded model could not stop."));
    } finally {
      setBusy(button, false, "Stopping…", "Stop model");
    }
  };

  const applyFitCardToSystem = (fit) => {
    setText("system-fit-card", fitCardText(fit));
    const parts = [];
    if (fit && typeof fit === "object") {
      const detail = fitCardDetail(fit);
      if (detail) parts.push(detail);
      const nextSteps = Array.isArray(fit.next_steps) ? fit.next_steps : [];
      if (nextSteps.length) parts.push("Next: " + nextSteps.join(" "));
    } else {
      parts.push("Run Prove model works to test the installed engine and model on this laptop.");
    }
    setText("system-fit-detail", parts.join(" · "));
  };

  let localEndpointCheckToken = 0;
  let localEndpointCheckRun = 0;

  const normalizeLocalEndpointValue = (value) => String(value || "").trim().replace(/\/+$/, "");

  const localEndpointValuesMatch = (leftUrl, leftModel, rightUrl, rightModel) =>
    normalizeLocalEndpointValue(leftUrl) === normalizeLocalEndpointValue(rightUrl)
    && String(leftModel || "").trim() === String(rightModel || "").trim();

  const localEndpointCheckMatchesInputs = (data, urlValue, modelValue) => {
    const info = data && typeof data === "object" ? data : {};
    return localEndpointValuesMatch(info.endpoint_safe, info.model, urlValue, modelValue);
  };

  const localEndpointDirtyState = () => {
    if (!state.localEndpointDirty || typeof state.localEndpointDirty !== "object") {
      state.localEndpointDirty = { enabled: false, url: false, model: false };
    }
    return state.localEndpointDirty;
  };

  const markLocalEndpointFieldEdited = (field) => {
    const dirty = localEndpointDirtyState();
    if (Object.prototype.hasOwnProperty.call(dirty, field)) dirty[field] = true;
  };

  // Apply saved endpoint settings from the server. A background refresh must
  // not erase fields the user edited but has not saved yet. The reply to a
  // save replaces the form so normalized saved values show.
  const applySavedLocalEndpointFields = (info, replace) => {
    const localInfo = info.local_endpoint && typeof info.local_endpoint === "object" ? info.local_endpoint : {};
    const enabled = Boolean(info.local_endpoint_enabled !== undefined ? info.local_endpoint_enabled : localInfo.enabled);
    const url = String(info.local_endpoint_url || localInfo.url || "");
    const model = String(info.local_endpoint_model || localInfo.model || "");
    const dirty = localEndpointDirtyState();
    const enabledBox = byId("local-endpoint-enabled");
    if (enabledBox && (replace || !dirty.enabled)) enabledBox.checked = enabled;
    const urlBox = byId("local-endpoint-url");
    if (urlBox && (replace || !dirty.url)) urlBox.value = url;
    const modelBox = byId("local-endpoint-model");
    if (modelBox && (replace || !dirty.model)) modelBox.value = model;
    if (replace) state.localEndpointDirty = { enabled: false, url: false, model: false };
    return { enabled, url, model };
  };

  const clearLocalEndpointCheckState = (noteText, invalidatePending = true) => {
    if (invalidatePending) localEndpointCheckToken += 1;
    state.localEndpointCheck = null;
    setText("local-endpoint-check-note", noteText || "");
  };

  const localEndpointCheckParts = (data) => {
    const info = data && typeof data === "object" ? data : {};
    const parts = [];
    if (info.message) parts.push(String(info.message));
    if (info.reachable) {
      if (info.model_checked) {
        parts.push(info.model_found ? "Model listed: " + String(info.model) : "Model not listed: " + String(info.model));
      }
      if (Number(info.model_count) > 0) parts.push(String(info.model_count) + " model(s) listed");
    } else if (info.error) {
      parts.push(String(info.error));
    }
    return parts.filter(Boolean);
  };

  const renderLocalEndpointCheck = () => {
    const check = state.localEndpointCheck;
    if (!check || !check.data) {
      // A background refresh with no stored result must not cancel a check
      // that is still in flight or edit fields the user is changing.
      clearLocalEndpointCheckState("", false);
      return;
    }
    setText("local-endpoint-check-note", localEndpointCheckParts(check.data).join(" · "));
  };

  const syncPeerControls = () => {
    const allowBox = byId("peer-allow");
    const modeSelect = byId("peer-mode");
    const nameSelect = byId("peer-name");
    const localBox = byId("local-endpoint-enabled");
    const override = byId("peer-local-override");
    const localActive = Boolean(localBox && localBox.checked);
    if (override) override.hidden = !localActive;
    const allow = Boolean(allowBox && allowBox.checked);
    if (allowBox) allowBox.disabled = localActive;
    if (modeSelect) modeSelect.disabled = localActive || !allow;
    if (nameSelect) nameSelect.disabled = localActive || !allow;
    if (!allow && modeSelect) modeSelect.value = "embedded";
  };

  const renderPeers = (data, options) => {
    const info = data && typeof data === "object" ? data : {};
    state.peers = info;
    const allow = Boolean(info.allow_peer);
    const allowBox = byId("peer-allow");
    if (allowBox) allowBox.checked = allow;
    const modeSelect = byId("peer-mode");
    if (modeSelect) modeSelect.value = String(info.mode || "embedded");
    const nameSelect = byId("peer-name");
    if (nameSelect) {
      const current = String(info.peer_name || "");
      clearNode(nameSelect);
      nameSelect.appendChild(make("option", { value: "", text: "Best trusted machine" }));
      const peers = Array.isArray(info.peers) ? info.peers : [];
      const names = [];
      peers.forEach((peer) => {
        const name = typeof peer === "string" ? peer : String((peer && (peer.name || peer.id || peer.label)) || "");
        if (name && !names.includes(name)) names.push(name);
      });
      names.forEach((name) => nameSelect.appendChild(make("option", { value: name, text: name })));
      if (current && !names.includes(current)) nameSelect.appendChild(make("option", { value: current, text: current }));
      nameSelect.value = current;
    }
    const localInfo = info.local_endpoint && typeof info.local_endpoint === "object" ? info.local_endpoint : {};
    const saved = applySavedLocalEndpointFields(info, Boolean(options && options.replaceLocalEndpoint));
    const localEnabled = saved.enabled;
    const localUrl = byId("local-endpoint-url");
    const localModel = byId("local-endpoint-model");
    if (state.localEndpointCheck && state.localEndpointCheck.data) {
      const currentUrl = localUrl ? localUrl.value : "";
      const currentModel = localModel ? localModel.value : "";
      if (!localEndpointCheckMatchesInputs(state.localEndpointCheck.data, currentUrl, currentModel)) {
        clearLocalEndpointCheckState("");
      }
    }
    const localParts = [localEnabled ? "On" : "Off"];
    if (localEnabled && info.active_route === "local_endpoint") {
      localParts.push("Active route: loopback endpoint (external; takes priority over the embedded model and LAN peer; embedded model proof and guard do not cover it)");
    } else if (localEnabled) {
      localParts.push("Enabled, but the configuration needs attention");
    }
    const savedUrl = saved.url;
    const savedModel = saved.model;
    if (savedModel) localParts.push("Model: " + savedModel);
    if (savedUrl) localParts.push("URL: " + savedUrl);
    if (!localEnabled) localParts.push("Chat uses the embedded model or an enabled local-network machine.");
    setText("local-endpoint-status", localParts.join(" · "));
    const localError = String(localInfo.error || info.local_endpoint_error || "");
    setError("local-endpoint-error", localError);
    syncPeerControls();
    const parts = [allow ? "Allowed" : "Off", "Mode: " + String(info.mode || "embedded")];
    if (info.peer_name) parts.push("Machine: " + String(info.peer_name));
    if (info.active_route === "local_endpoint") parts.push("LAN peer settings are not used while the loopback endpoint is on");
    if (info.description) parts.push(String(info.description));
    else if (info.status && typeof info.status === "object" && info.status.note) parts.push(String(info.status.note));
    const source = chatSourceLabel(info.last_source);
    if (source) parts.push("Last reply: " + source);
    if (info.error) parts.push("Error: " + String(info.error));
    setText("peer-status", parts.join(" · "));
    renderLocalEndpointCheck();
    updateChatRouteNote();
    updateModelPill(state.model || {});
  };

  const refreshPeerSettings = async () => {
    try {
      renderPeers(await request("/api/model/peers"));
    } catch (ignored) {
      updateChatRouteNote();
    }
  };

  const runModelProof = async (event) => {
    event.preventDefault();
    setError("model-proof-error", "");
    setText("model-proof-note", "");
    const allow = Boolean(byId("model-proof-allow-download") && byId("model-proof-allow-download").checked);
    const modelKey = byId("model-proof-model-key") ? byId("model-proof-model-key").value.trim() : "";
    if (allow && !window.confirm("Allow one verified download of the pinned engine or model into this OffGrid folder?")) return;
    const body = { allow_download: allow };
    if (modelKey) body.model_key = modelKey;
    const button = byId("model-proof-run");
    const box = byId("model-proof-result");
    if (box) box.hidden = true;
    setBusy(button, true, "Proving…", "Prove model works");
    setText("model-proof-note", allow ? "Checking the engine and model. A verified download may run once…" : "Checking the installed engine and model…");
    try {
      const data = await request("/api/model/proof", { method: "POST", body, timeout: 900000 });
      state.fitCard = data.fit_card || null;
      state.fitCardFull = data.card || null;
      applyFitCardToSystem(state.fitCard);
      if (data.runtime) renderModel(data.runtime);
      if (box) {
        clearNode(box);
        box.hidden = false;
        const fit = data.fit_card || {};
        box.appendChild(make("strong", { text: "Proof finished: " + fitCardText(fit) }));
        if (fit.headline) box.appendChild(make("p", { text: String(fit.headline) }));
        const advice = Array.isArray(fit.advice) ? fit.advice : [];
        if (advice.length) {
          const list = make("ul");
          advice.forEach((item) => list.appendChild(make("li", { text: String(item) })));
          box.appendChild(list);
        }
      }
      setText("model-proof-note", "Proof finished and saved locally in model-proof.json.");
      toast("Model proof finished.");
    } catch (error) {
      const data = error && error.data ? error.data : null;
      if (data && data.fit_card) {
        state.fitCard = data.fit_card;
        applyFitCardToSystem(data.fit_card);
      }
      if (data && data.runtime) renderModel(data.runtime);
      if (box && data && data.card) {
        clearNode(box);
        box.hidden = false;
        box.appendChild(make("strong", { text: "Proof did not finish" }));
        box.appendChild(make("p", { text: String(data.error || friendlyApiError(error, "The proof did not finish.")) }));
      }
      setText("model-proof-note", "");
      setError("model-proof-error", friendlyApiError(error, "The model proof did not finish."));
    } finally {
      setBusy(button, false, "Proving…", "Prove model works");
    }
  };

  const showFieldPackLines = (box, title, pack) => {
    if (!box) return;
    clearNode(box);
    box.hidden = false;
    box.appendChild(make("strong", { text: title }));
    const info = pack && typeof pack === "object" ? pack : {};
    const lines = [];
    if (info.name) lines.push("Name: " + String(info.name));
    if (info.version) lines.push("Version: " + String(info.version));
    if (info.platform) lines.push("Platform: " + String(info.platform));
    if (info.files !== undefined) lines.push("Files: " + String(info.files) + (info.bytes !== undefined ? " · " + String(info.bytes) + " bytes" : ""));
    if (info.runtime_files !== undefined) lines.push("Runtime files: " + String(info.runtime_files));
    if (info.library_files !== undefined) lines.push("Library files: " + String(info.library_files));
    if (Array.isArray(info.models) && info.models.length) lines.push("Models: " + info.models.join(", "));
    if (Array.isArray(info.library) && info.library.length) lines.push("Library: " + info.library.slice(0, 8).join(", "));
    const signatureStatus = String(info.signature_status || "").trim();
    if (signatureStatus) {
      let signatureLine = "Signature: " + signatureStatus;
      if (info.signature_key_id) signatureLine += " · key " + String(info.signature_key_id);
      if (info.signature_required) signatureLine += " · required";
      if (info.signature_trusted) signatureLine += " · trusted";
      lines.push(signatureLine);
    }
    if (info.signature_error) lines.push("Signature detail: " + String(info.signature_error));
    if (Array.isArray(info.previous_generations) && info.previous_generations.length) lines.push("Previous generations: " + String(info.previous_generations.length));
    if (info.files_written !== undefined) lines.push("Files written: " + String(info.files_written) + (info.bytes_written !== undefined ? " · " + String(info.bytes_written) + " bytes" : ""));
    if (info.backup_dir) lines.push("Backup folder: " + String(info.backup_dir));
    if (info.fit_card_cleared) lines.push("Old model proof card cleared.");
    lines.forEach((line) => box.appendChild(make("p", { text: line })));
  };

  const previewFieldPack = async (event) => {
    event.preventDefault();
    setError("field-pack-error", "");
    setText("field-pack-note", "");
    const path = byId("field-pack-path") ? byId("field-pack-path").value.trim() : "";
    if (!path) {
      setError("field-pack-error", "Enter a field pack folder or zip path first.");
      return;
    }
    const button = byId("field-pack-preview-btn");
    const installBtn = byId("field-pack-install-btn");
    const previewBox = byId("field-pack-preview-result");
    const resultBox = byId("field-pack-result");
    if (previewBox) previewBox.hidden = true;
    if (resultBox) resultBox.hidden = true;
    if (installBtn) installBtn.disabled = true;
    setBusy(button, true, "Checking…", "Check pack");
    try {
      const data = await request("/api/system/field-pack/preview", { method: "POST", body: { path }, timeout: 120000 });
      state.fieldPack = { path, info: data.pack || {} };
      showFieldPackLines(previewBox, "Pack verified", data.pack || {});
      setText("field-pack-note", "Pack checked. Stop the local model, then install if the details are correct.");
      if (installBtn) installBtn.disabled = false;
    } catch (error) {
      state.fieldPack = null;
      setError("field-pack-error", friendlyApiError(error, "The field pack could not be checked."));
    } finally {
      setBusy(button, false, "Checking…", "Check pack");
    }
  };

  const installFieldPack = async () => {
    setError("field-pack-error", "");
    const path = byId("field-pack-path") ? byId("field-pack-path").value.trim() : "";
    if (!path) {
      setError("field-pack-error", "Enter a field pack path first.");
      return;
    }
    if (!state.fieldPack || state.fieldPack.path !== path) {
      setError("field-pack-error", "Check the pack first, then install it.");
      return;
    }
    if (!window.confirm("Install this verified field pack from “" + path + "”?\n\nStop the local model first. Existing engine, model or library files may be replaced; a backup is kept and user state stays untouched.")) return;
    const button = byId("field-pack-install-btn");
    const resultBox = byId("field-pack-result");
    setBusy(button, true, "Installing…", "Install pack");
    try {
      const data = await request("/api/system/field-pack/install", { method: "POST", body: { path, confirm: true }, timeout: 300000 });
      showFieldPackLines(resultBox, "Field pack installed", data);
      setText("field-pack-note", "Field pack installed. Your profile, learning and notes were kept.");
      toast("Field pack installed.");
      state.fieldPack = null;
      await loadSystem();
    } catch (error) {
      setError("field-pack-error", friendlyApiError(error, "The field pack could not be installed."));
    } finally {
      setBusy(button, false, "Installing…", "Install pack");
      if (button && !state.fieldPack) button.disabled = true;
    }
  };

  const savePeerSettings = async (event) => {
    event.preventDefault();
    setError("peer-error", "");
    if (byId("local-endpoint-enabled") && byId("local-endpoint-enabled").checked) {
      setError("peer-error", "Turn off the loopback local-model endpoint before changing LAN peer settings.");
      return;
    }
    const allow = Boolean(byId("peer-allow") && byId("peer-allow").checked);
    const mode = allow && byId("peer-mode") ? byId("peer-mode").value : "embedded";
    const peerName = allow && byId("peer-name") ? byId("peer-name").value : "";
    const form = byId("peer-form");
    const submit = form ? form.querySelector("button[type=submit]") : null;
    setBusy(submit, true, "Saving…", "Save network model settings");
    try {
      const data = await request("/api/model/peer-settings", { method: "POST", body: { allow_peer: allow, mode, peer_name: peerName }, timeout: 30000 });
      renderPeers(data);
      toast("Local-network model settings saved.");
    } catch (error) {
      setError("peer-error", friendlyApiError(error, "The local-network model settings could not be saved."));
    } finally {
      setBusy(submit, false, "Saving…", "Save network model settings");
    }
  };

  const saveLocalEndpointSettings = async (event) => {
    event.preventDefault();
    setError("local-endpoint-error", "");
    const enabled = Boolean(byId("local-endpoint-enabled") && byId("local-endpoint-enabled").checked);
    const url = byId("local-endpoint-url") ? byId("local-endpoint-url").value.trim() : "";
    const model = byId("local-endpoint-model") ? byId("local-endpoint-model").value.trim() : "";
    const form = byId("local-endpoint-form");
    const submit = form ? form.querySelector("button[type=submit]") : null;
    setBusy(submit, true, "Saving…", "Save loopback endpoint settings");
    try {
      const body = enabled
        ? {
            local_endpoint_enabled: true,
            local_endpoint_url: url,
            local_endpoint_model: model
          }
        : { local_endpoint_enabled: false };
      const data = await request("/api/model/peer-settings", {
        method: "POST",
        body,
        timeout: 30000
      });
      renderPeers(data, { replaceLocalEndpoint: true });
      toast("Loopback endpoint settings saved.");
    } catch (error) {
      setError("local-endpoint-error", friendlyApiError(error, "The loopback endpoint settings could not be saved."));
    } finally {
      setBusy(submit, false, "Saving…", "Save loopback endpoint settings");
    }
  };

  const checkLocalEndpoint = async () => {
    setError("local-endpoint-error", "");
    clearLocalEndpointCheckState("");
    const requestToken = localEndpointCheckToken;
    const runId = ++localEndpointCheckRun;
    const url = byId("local-endpoint-url") ? byId("local-endpoint-url").value.trim() : "";
    const model = byId("local-endpoint-model") ? byId("local-endpoint-model").value.trim() : "";
    const inputsMatch = () => {
      const currentUrl = byId("local-endpoint-url") ? byId("local-endpoint-url").value : "";
      const currentModel = byId("local-endpoint-model") ? byId("local-endpoint-model").value : "";
      return localEndpointValuesMatch(url, model, currentUrl, currentModel);
    };
    const button = byId("local-endpoint-check");
    setBusy(button, true, "Checking…", "Check endpoint");
    try {
      const data = await request("/api/model/local-endpoint/check", {
        method: "POST",
        body: { local_endpoint_url: url, local_endpoint_model: model },
        timeout: 30000
      });
      if (requestToken !== localEndpointCheckToken || !inputsMatch()) return;
      state.localEndpointCheck = {
        data: data && typeof data === "object" ? data : {}
      };
      renderLocalEndpointCheck();
    } catch (error) {
      if (requestToken !== localEndpointCheckToken || !inputsMatch()) return;
      setError("local-endpoint-error", friendlyApiError(error, "The loopback endpoint could not be checked."));
    } finally {
      if (runId === localEndpointCheckRun) {
        setBusy(button, false, "Checking…", "Check endpoint");
      }
    }
  };

  const copyPlainText = async (value, noteId, successNote) => {
    const text = String(value || "");
    if (!text) {
      setText(noteId, "Nothing to copy yet.");
      return false;
    }
    let copied = false;
    try {
      if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
        await navigator.clipboard.writeText(text);
        copied = true;
      }
    } catch (ignored) { copied = false; }
    if (!copied) {
      try {
        const area = document.createElement("textarea");
        area.value = text;
        area.setAttribute("readonly", "");
        area.style.position = "fixed";
        area.style.opacity = "0";
        document.body.appendChild(area);
        area.select();
        copied = Boolean(document.execCommand && document.execCommand("copy"));
        document.body.removeChild(area);
      } catch (ignored) { copied = false; }
    }
    setText(noteId, copied ? successNote : "Copy is not available in this browser. Select the report text instead.");
    return copied;
  };

  const renderReadiness = (data) => {
    const box = byId("system-readiness-list");
    const reportBox = byId("system-readiness-report");
    const report = data && typeof data === "object" ? data : {};
    state.readinessReport = report;
    const reportText = String(report.report_text || "");
    if (reportBox) {
      reportBox.textContent = reportText;
      reportBox.hidden = !reportText;
    }
    const checks = Array.isArray(report.checks) ? report.checks : [];
    if (box) {
      clearNode(box);
      if (!checks.length) {
        box.appendChild(make("p", { className: "empty-note", text: "Run the check to see readiness details." }));
      }
      checks.forEach((check) => {
        const status = String(check.status || "warn");
        const label = status === "pass" ? "Ready" : status === "fail" ? "Blocked" : "Check";
        box.appendChild(make("div", { className: "list-item readiness-" + status }, [
          make("div", { className: "item-main" }, [
            make("strong", { text: String(check.label || check.id || "Check") + " · " + label }),
            make("span", { className: "item-detail", text: String(check.detail || "") }),
            check.action ? make("span", { className: "item-detail", text: "Next: " + String(check.action) }) : null
          ])
        ]));
      });
    }
    if (!report.status) {
      setText("system-readiness-note", "");
      return;
    }
    const counts = report.counts && typeof report.counts === "object" ? report.counts : {};
    const label = report.ready ? "Ready" : "Needs attention";
    setText("system-readiness-note", label + ": " + String(counts.pass || 0) + " ready, " + String(counts.warn || 0) + " check, " + String(counts.fail || 0) + " blocked.");
  };

  const runReadinessCheck = async () => {
    setError("system-readiness-error", "");
    const button = byId("system-readiness-run");
    setText("system-readiness-note", "Checking local status without starting the model…");
    setBusy(button, true, "Checking…", "Run readiness check");
    try {
      const data = await request("/api/system/readiness", { timeout: 60000 });
      renderReadiness(data);
    } catch (error) {
      setText("system-readiness-note", "");
      setError("system-readiness-error", friendlyApiError(error, "The readiness check could not run."));
    } finally {
      setBusy(button, false, "Checking…", "Run readiness check");
    }
  };

  const renderPrivacy = (data) => {
    const report = data && typeof data === "object" ? data : {};
    state.privacyReport = report;
    const areas = Array.isArray(report.areas) ? report.areas : [];
    const reportBox = byId("privacy-report");
    const reportText = String(report.report_text || "");
    if (reportBox) {
      reportBox.textContent = reportText;
      reportBox.hidden = !reportText;
    }
    const box = byId("privacy-areas");
    if (box) {
      clearNode(box);
      if (!areas.length) box.appendChild(make("p", { className: "empty-note", text: "No storage areas were reported." }));
      areas.forEach((area) => {
        const detail = [
          String(area.report_path || area.path || ""),
          String(area.files || 0) + " file" + (Number(area.files) === 1 ? "" : "s"),
          area.note || ""
        ].filter(Boolean).join(" · ");
        box.appendChild(make("div", { className: "list-item" }, [
          make("div", { className: "item-main" }, [
            make("strong", { text: String(area.label || area.key || "Folder") }),
            make("span", { className: "item-detail", text: detail })
          ]),
          make("span", { className: "item-detail", text: formatBytes(area.bytes || 0) || "0 B" })
        ]));
      });
    }
    const notes = byId("privacy-notes");
    if (notes) {
      clearNode(notes);
      (Array.isArray(report.privacy) ? report.privacy : []).forEach((line) => {
        notes.appendChild(make("li", { text: String(line) }));
      });
    }
    if (!report.areas) {
      setText("privacy-summary", "Refresh to measure local folders.");
      return;
    }
    setText("privacy-summary", formatBytes(report.total_bytes || 0) + " in " + String(report.total_files || 0) + " files. Secret-looking files and links are skipped. Paths in this report are masked for safe sharing.");
  };

  const runPrivacyCleanup = async (action, confirmText, buttonId) => {
    if (!window.confirm(confirmText)) return;
    const button = byId(buttonId);
    setError("privacy-error", "");
    setText("privacy-cleanup-note", "Cleaning local files…");
    setBusy(button, true, "Cleaning…", action === "old_trash" ? "Remove expired trash" : "Clean partial downloads");
    try {
      const data = await request("/api/privacy/cleanup", {
        method: "POST",
        body: { action, confirm: true },
        timeout: 120000
      });
      const parts = [];
      const partials = data && data.partial_downloads && typeof data.partial_downloads === "object" ? data.partial_downloads : null;
      const trash = data && data.old_trash && typeof data.old_trash === "object" ? data.old_trash : null;
      if (partials) {
        const removed = Number(partials.removed || 0);
        const freed = Number(partials.freed_bytes || 0);
        parts.push("Removed " + removed + " partial download" + (removed === 1 ? "" : "s") + (freed ? " (" + formatBytes(freed) + " freed)" : ""));
        if (Array.isArray(partials.skipped) && partials.skipped.length) parts.push(partials.skipped.length + " skipped");
      }
      if (trash) {
        const removed = Number(trash.removed || 0);
        parts.push("Removed " + removed + " expired trash item" + (removed === 1 ? "" : "s"));
      }
      setText("privacy-cleanup-note", parts.join(" · ") + ".");
      toast("Privacy cleanup finished.");
      await loadPrivacyReport();
      if (trash) { try { await loadTrash(); } catch (ignored) { /* trash may not be loaded */ } }
    } catch (error) {
      setText("privacy-cleanup-note", "");
      setError("privacy-error", friendlyApiError(error, "The cleanup could not run."));
    } finally {
      setBusy(button, false, "Cleaning…", action === "old_trash" ? "Remove expired trash" : "Clean partial downloads");
    }
  };

  const loadPrivacyReport = async () => {
    setError("privacy-error", "");
    const button = byId("privacy-refresh");
    setText("privacy-summary", "Reading local folder sizes…");
    setBusy(button, true, "Reading…", "Refresh storage report");
    try {
      renderPrivacy(await request("/api/privacy", { timeout: 60000 }));
    } catch (error) {
      setText("privacy-summary", "");
      setError("privacy-error", friendlyApiError(error, "The storage report could not load."));
    } finally {
      setBusy(button, false, "Reading…", "Refresh storage report");
    }
  };

  const showBackupText = (lines) => {
    const pre = byId("backup-result");
    if (!pre) return;
    pre.textContent = (lines || []).join("\n");
    pre.hidden = !lines || !lines.length;
  };

  const backupInfoLines = (info) => {
    const value = info && typeof info === "object" ? info : {};
    const lines = [];
    if (value.created_at || value.created) lines.push("Created: " + String(value.created_at || value.created));
    if (value.file_count !== undefined) lines.push("Files: " + String(value.file_count));
    if (value.total_bytes !== undefined) lines.push("Size: " + String(value.total_bytes) + " bytes");
    if (value.sections && typeof value.sections === "object") {
      lines.push("Sections: " + Object.entries(value.sections).map(([key, count]) => key + " " + String(count)).join(", "));
    }
    return lines;
  };

  const backupFields = () => ({
    path: byId("backup-path") ? byId("backup-path").value.trim() : "",
    passphrase: byId("backup-passphrase") ? byId("backup-passphrase").value : "",
    overwrite: Boolean(byId("backup-overwrite") && byId("backup-overwrite").checked),
    replace: Boolean(byId("backup-replace") && byId("backup-replace").checked)
  });

  const clearBackupPassphrase = () => {
    const field = byId("backup-passphrase");
    if (field) field.value = "";
  };

  const requireBackupFields = () => {
    const fields = backupFields();
    if (!fields.path) {
      setError("backup-error", "Enter a backup file path first.");
      return null;
    }
    if (!fields.passphrase) {
      setError("backup-error", "Enter the backup password first.");
      return null;
    }
    return fields;
  };

  const renderBackupStatus = (data) => {
    const status = data && typeof data === "object" ? data : {};
    state.backupStatus = status;
    if (!status.status) {
      setText("backup-status-line", "Backup activity status will appear here after it loads.");
      return;
    }
    const diff = status.diff && typeof status.diff === "object" ? status.diff : {};
    const added = Array.isArray(diff.added) ? diff.added : [];
    const modified = Array.isArray(diff.modified) ? diff.modified : [];
    const removed = Array.isArray(diff.removed) ? diff.removed : [];
    const parts = [
      added.length ? added.length + " added" : "",
      modified.length ? modified.length + " modified" : "",
      removed.length ? removed.length + " removed" : ""
    ].filter(Boolean);
    const examples = added.concat(modified, removed).slice(0, 3).map((item) => {
      if (typeof item === "string") return item;
      return String(item && (item.path || item.name) || "");
    }).filter(Boolean);
    let line = "";
    if (status.status === "never") line = "No backup is recorded yet. Create one below to protect your work.";
    else if (status.status === "current") line = "Changes since last backup: none. Last backup: " + formatTime(status.last_backup_at) + ".";
    else if (status.status === "changed") {
      const detail = parts.length ? parts.join(", ") + (examples.length ? " (" + examples.join(", ") + ")" : "") : "snapshot changed (file list is limited to the first 1,000 entries)";
      line = "Changes since last backup: " + detail + ".";
    }
    else if (status.status === "unknown") line = "A backup is recorded. This version cannot compare changes yet; make a new backup to track them.";
    else line = "Backup status is not available yet.";
    if (status.snapshot_error && status.status === "unknown") line += " " + String(status.snapshot_error);
    setText("backup-status-line", line);
  };

  const loadBackupStatus = async () => {
    try {
      const data = await request("/api/backup/status", { timeout: 30000 });
      renderBackupStatus(data);
    } catch (error) {
      setText("backup-status-line", "Backup change tracking could not load.");
    }
  };

  const verifyBackup = async () => {
    setError("backup-error", "");
    setText("backup-note", "");
    const fields = requireBackupFields();
    if (!fields) return;
    const button = byId("backup-verify");
    setBusy(button, true, "Checking…", "Verify backup");
    try {
      const data = await request("/api/backup/verify", { method: "POST", body: { path: fields.path, passphrase: fields.passphrase }, timeout: 300000 });
      const result = data.verification && typeof data.verification === "object" ? data.verification : {};
      const lines = ["Backup verified", "Message: " + String(result.message || "All checks passed.")];
      if (result.files !== undefined) lines.push("Files: " + String(result.files));
      if (result.bytes !== undefined) lines.push("Size: " + String(result.bytes) + " bytes");
      if (result.created_at) lines.push("Created: " + String(result.created_at));
      showBackupText(lines);
      setText("backup-note", "Backup verified: manifest, sizes and file hashes match. Nothing was restored.");
      await loadBackupSchedule().catch(() => {});
    } catch (error) {
      setError("backup-error", friendlyApiError(error, "The backup could not be verified. Check the password and file."));
    } finally {
      setBusy(button, false, "Checking…", "Verify backup");
    }
  };

  const drillReportLines = (report) => {
    const lines = ["Restore drill", "Result: " + (report.ok ? "passed" : "failed"), "Files: " + String(report.files !== undefined ? report.files : "?")];
    const checks = report.checks && typeof report.checks === "object" ? report.checks : {};
    for (const [name, check] of Object.entries(checks)) {
      if (check && check.ok) lines.push(name + ": ok — " + String(check.detail || "ok"));
      else lines.push(name + ": FAILED — " + String((check && check.detail) || "failed"));
    }
    if (report.kept && report.temp_dir) lines.push("Temporary copy kept at: " + String(report.temp_dir));
    return lines;
  };

  const drillBackup = async () => {
    setError("backup-error", "");
    setText("backup-note", "");
    const fields = requireBackupFields();
    if (!fields) return;
    const button = byId("backup-drill");
    setBusy(button, true, "Checking restore…", "Test restore");
    try {
      const data = await request("/api/backup/drill", { method: "POST", body: { path: fields.path, passphrase: fields.passphrase, keep: false }, timeout: 300000 });
      const report = data.drill && typeof data.drill === "object" ? data.drill : {};
      showBackupText(drillReportLines(report));
      if (report.ok) {
        setText("backup-note", "Restore drill passed. The real workspace was not changed.");
      } else {
        setText("backup-note", "Restore drill failed. The real workspace was not changed. Check the failed step above.");
        setError("backup-error", "The backup did not pass the restore drill.");
      }
    } catch (error) {
      const report = error && error.data && error.data.drill && typeof error.data.drill === "object" ? error.data.drill : null;
      if (report) {
        showBackupText(drillReportLines(report));
        setText("backup-note", "Restore drill failed. The real workspace was not changed. Check the failed step above.");
      }
      setError("backup-error", friendlyApiError(error, "The backup restore drill could not run. Check the password and file."));
    } finally {
      setBusy(button, false, "Checking restore…", "Test restore");
    }
  };

  const createBackup = async () => {
    setError("backup-error", "");
    setText("backup-note", "");
    const fields = requireBackupFields();
    if (!fields) return;
    if (fields.overwrite && !window.confirm("Overwrite the existing backup file at “" + fields.path + "”?")) return;
    const button = byId("backup-create");
    setBusy(button, true, "Saving…", "Create backup");
    try {
      const data = await request("/api/backup/create", { method: "POST", body: { path: fields.path, passphrase: fields.passphrase, overwrite: fields.overwrite }, timeout: 300000 });
      showBackupText(["Backup created", "Path: " + String(data.path || fields.path), "Size: " + String(data.bytes !== undefined ? data.bytes : "?") + " bytes"]);
      setText("backup-note", "Encrypted backup saved. Keep the password safe; it is not stored by the page.");
      clearBackupPassphrase();
      const backupName = String(data.path || fields.path || "").split(/[\\/]/).filter(Boolean).pop() || "backup";
      state.systemHousekeeping = { ...(state.systemHousekeeping || {}), last_backup_at: new Date().toISOString(), last_backup_name: backupName };
      renderBackupReminder(state.systemHousekeeping);
      await loadBackupStatus();
      await loadBackupSchedule().catch(() => {});
      toast("Backup created.");
    } catch (error) {
      setError("backup-error", friendlyApiError(error, "The backup could not be created."));
    } finally {
      setBusy(button, false, "Saving…", "Create backup");
    }
  };

  const inspectBackup = async () => {
    setError("backup-error", "");
    setText("backup-note", "");
    const fields = requireBackupFields();
    if (!fields) return;
    const button = byId("backup-inspect");
    setBusy(button, true, "Checking…", "Inspect backup");
    try {
      const data = await request("/api/backup/inspect", { method: "POST", body: { path: fields.path, passphrase: fields.passphrase }, timeout: 300000 });
      showBackupText(["Backup information"].concat(backupInfoLines(data.backup)));
      setText("backup-note", "Backup verified. Nothing was restored.");
    } catch (error) {
      setError("backup-error", friendlyApiError(error, "The backup could not be inspected. Check the password and file."));
    } finally {
      setBusy(button, false, "Checking…", "Inspect backup");
    }
  };

  const previewBackupRestore = async () => {
    setError("backup-error", "");
    setText("backup-note", "");
    const fields = requireBackupFields();
    if (!fields) return;
    const button = byId("backup-preview");
    setBusy(button, true, "Checking…", "Preview restore");
    try {
      const data = await request("/api/backup/preview", { method: "POST", body: { path: fields.path, passphrase: fields.passphrase, replace: fields.replace }, timeout: 300000 });
      const preview = data.preview && typeof data.preview === "object" ? data.preview : {};
      state.backupPreview = preview;
      const lines = ["Restore preview", "Files: " + String(preview.files !== undefined ? preview.files : "?")];
      if (preview.destination) lines.push("Destination: " + String(preview.destination));
      const conflicts = Array.isArray(preview.conflicts) ? preview.conflicts : [];
      lines.push("Conflicts: " + (conflicts.length ? conflicts.slice(0, 12).join(", ") : "none"));
      const existingCount = Number(preview.existing_file_count !== undefined ? preview.existing_file_count : (Array.isArray(preview.existing_files) ? preview.existing_files.length : 0));
      const newCount = Number(preview.new_file_count !== undefined ? preview.new_file_count : (Array.isArray(preview.new_files) ? preview.new_files.length : 0));
      if (preview.existing_file_count !== undefined || Array.isArray(preview.existing_files)) lines.push("Existing files replaced: " + String(Number.isFinite(existingCount) ? existingCount : 0));
      if (preview.new_file_count !== undefined || Array.isArray(preview.new_files)) lines.push("New files added: " + String(Number.isFinite(newCount) ? newCount : 0));
      if (preview.mixed) lines.push("Mixed restore warning: this backup replaces " + String(Number.isFinite(existingCount) ? existingCount : 0) + " existing file(s) and adds " + String(Number.isFinite(newCount) ? newCount : 0) + " new file(s).");
      lines.push("Needs replace: " + (preview.needs_replace ? "yes" : "no"));
      if (preview.can_restore !== undefined) lines.push("Can restore: " + (preview.can_restore ? "yes" : "no"));
      showBackupText(lines);
      let note = conflicts.length && !fields.replace ? "Conflicts found. Tick “Allow restore to replace” before restoring." : "Preview only. Nothing was restored.";
      if (preview.mixed) note = "Mixed restore: " + String(Number.isFinite(existingCount) ? existingCount : 0) + " existing file(s) will be replaced and " + String(Number.isFinite(newCount) ? newCount : 0) + " new file(s) added. " + note;
      setText("backup-note", note);
    } catch (error) {
      setError("backup-error", friendlyApiError(error, "The backup restore could not be previewed."));
    } finally {
      setBusy(button, false, "Checking…", "Preview restore");
    }
  };

  const restoreBackup = async () => {
    setError("backup-error", "");
    setText("backup-note", "");
    const fields = requireBackupFields();
    if (!fields) return;
    const preview = state.backupPreview && typeof state.backupPreview === "object" ? state.backupPreview : null;
    const mixedWarning = preview && preview.mixed ? "\n\nMixed restore warning: this backup will replace existing files and add new files." : "";
    if (!window.confirm("Restore this backup into the current workspace?\n\nMatching local files may be replaced. If replace is not ticked, conflicts stop the restore." + mixedWarning)) return;
    const button = byId("backup-restore");
    setBusy(button, true, "Restoring…", "Restore backup");
    try {
      const data = await request("/api/backup/restore", { method: "POST", body: { path: fields.path, passphrase: fields.passphrase, replace: fields.replace, confirm: true }, timeout: 300000 });
      const result = data.restore && typeof data.restore === "object" ? data.restore : {};
      const lines = ["Backup restored", "Files: " + String(result.files !== undefined ? result.files : "?")];
      if (result.replaced !== undefined) lines.push("Replaced: " + String(result.replaced));
      if (result.workspace) lines.push("Workspace: " + String(result.workspace));
      showBackupText(lines);
      setText("backup-note", "Restore finished. Refresh each section to see restored data.");
      clearBackupPassphrase();
      state.learning = null;
      state.lesson = null;
      state.lessonComplete = false;
      toast("Backup restored.");
      loadOverview().catch(() => {});
      loadSystem().catch(() => {});
    } catch (error) {
      setError("backup-error", friendlyApiError(error, "The backup could not be restored."));
    } finally {
      setBusy(button, false, "Restoring…", "Restore backup");
    }
  };

  let scheduleVerifyBusy = false;
  const setScheduleVerifyDisabled = (busy) => {
    const box = byId("backup-schedule-list");
    if (!box || typeof box.querySelectorAll !== "function") return;
    box.querySelectorAll("button").forEach((button) => {
      if (String(button.textContent || "").trim() === "Verify") button.disabled = Boolean(busy);
    });
  };
  const verifyScheduledBackup = async (row) => {
    if (scheduleVerifyBusy) return;
    const path = String((row && (row.path || row.name)) || "");
    if (!path) return;
    const pathField = byId("backup-path");
    if (pathField) pathField.value = path;
    const passField = byId("backup-passphrase");
    const schedulePass = byId("backup-schedule-passphrase");
    const scheduleValue = schedulePass ? String(schedulePass.value || "") : "";
    if (passField) passField.value = scheduleValue;
    const copiedPass = Boolean(passField && scheduleValue);
    scheduleVerifyBusy = true;
    setScheduleVerifyDisabled(true);
    try {
      await verifyBackup();
    } finally {
      scheduleVerifyBusy = false;
      setScheduleVerifyDisabled(false);
      if (copiedPass && passField) passField.value = "";
    }
  };

  const renderBackupSchedule = (data) => {
    const info = data && typeof data === "object" ? data : {};
    state.backupSchedule = info;
    let scheduleLine = String(info.message || "Backup reminders are off.");
    if (info.verification_warning) scheduleLine += " " + String(info.verification_warning);
    if (info.last_drill_at) {
      scheduleLine += " Last restore drill: " + (info.last_drill_ok === true ? "passed" : "failed") + " (" + formatTime(info.last_drill_at) + (info.last_drill_name ? " · " + String(info.last_drill_name) : "") + ").";
    } else if (info.drill) {
      scheduleLine += " A restore drill runs after each scheduled backup.";
    }
    setText("backup-schedule-line", scheduleLine);
    const enabled = byId("backup-schedule-enabled");
    if (enabled) enabled.checked = Boolean(info.enabled);
    const folder = byId("backup-schedule-folder");
    if (folder) folder.value = String(info.folder || "");
    const interval = byId("backup-schedule-interval");
    if (interval) interval.value = String(info.interval_days || 7);
    const keep = byId("backup-schedule-keep");
    if (keep) keep.value = String(info.keep_last || 3);
    const drill = byId("backup-schedule-drill");
    if (drill) drill.checked = Boolean(info.drill);
    const box = byId("backup-schedule-list");
    if (box) {
      clearNode(box);
      const rows = Array.isArray(info.backups) ? info.backups : [];
      if (!rows.length) {
        box.appendChild(make("p", { className: "empty-note", text: String(info.password_note || "No scheduled backups are in this folder yet.") }));
      } else {
        rows.forEach((row) => {
          const name = String(row.name || row.path || "Backup");
          const verifyAfter = Number(info.verify_after_days) || 30;
          const verifyText = row.verified_at
            ? "Verified " + formatTime(row.verified_at) + (row.verification_stale ? " (" + verifyAfter + " days or more; verify again)" : "")
            : "Not verified yet";
          const detail = [formatBytes(row.bytes), row.modified_at ? formatTime(row.modified_at) : "", verifyText].filter(Boolean).join(" · ");
          const item = make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: name }),
              make("span", { className: "item-detail", text: detail })
            ])
          ]);
          if (row.path || row.name) {
            item.appendChild(make("div", { className: "item-actions" }, [
              make("button", {
                type: "button",
                className: "button small secondary",
                text: "Verify",
                "aria-label": "Verify " + name,
                on: { click: () => verifyScheduledBackup(row) }
              })
            ]));
          }
          box.appendChild(item);
        });
      }
    }
  };

  const loadBackupSchedule = async () => {
    try {
      renderBackupSchedule(await request("/api/backup/schedule", { timeout: 30000 }));
    } catch (error) {
      setText("backup-schedule-line", "Backup reminder settings could not load.");
      setError("backup-schedule-error", friendlyApiError(error, "Backup reminder settings could not load."));
    }
  };

  const saveBackupSchedule = async () => {
    setError("backup-schedule-error", "");
    setText("backup-schedule-note", "");
    const button = byId("backup-schedule-save");
    const body = {
      enabled: Boolean(byId("backup-schedule-enabled") && byId("backup-schedule-enabled").checked),
      folder: String((byId("backup-schedule-folder") && byId("backup-schedule-folder").value) || "").trim(),
      interval_days: Math.round(Number(byId("backup-schedule-interval") ? byId("backup-schedule-interval").value : 0)),
      keep_last: Math.round(Number(byId("backup-schedule-keep") ? byId("backup-schedule-keep").value : 0)),
      drill: Boolean(byId("backup-schedule-drill") && byId("backup-schedule-drill").checked)
    };
    setBusy(button, true, "Saving…", "Save reminder");
    try {
      const data = await request("/api/backup/schedule", { method: "POST", body, timeout: 30000 });
      renderBackupSchedule(data);
      setText("backup-schedule-note", "Backup reminder saved. The backup password is not stored.");
      toast("Backup reminder saved.");
    } catch (error) {
      setError("backup-schedule-error", friendlyApiError(error, "The backup reminder could not be saved."));
    } finally {
      setBusy(button, false, "Saving…", "Save reminder");
    }
  };

  const runScheduledBackup = async () => {
    setError("backup-schedule-error", "");
    setText("backup-schedule-note", "");
    const field = byId("backup-schedule-passphrase");
    const passphrase = field ? String(field.value || "") : "";
    if (!passphrase) {
      setError("backup-schedule-error", "Enter the backup password before running the backup.");
      return;
    }
    const button = byId("backup-schedule-run");
    setBusy(button, true, "Backing up…", "Run due backup");
    try {
      const data = await request("/api/backup/schedule/run", { method: "POST", body: { passphrase }, timeout: 300000 });
      if (data && data.schedule) renderBackupSchedule(data.schedule);
      else await loadBackupSchedule();
      const rotation = data && data.rotation && typeof data.rotation === "object" ? data.rotation : {};
      const removed = Array.isArray(rotation.removed) ? rotation.removed : [];
      const verification = data && data.verification && typeof data.verification === "object" ? data.verification : {};
      let note = "Backup created and verified: " + String((data && data.path) || "") + ".";
      const verifiedFiles = Number(verification.files);
      if (verification.verified === true && Number.isFinite(verifiedFiles) && verifiedFiles > 0) {
        note += " Checked " + verifiedFiles + " file(s).";
      }
      if (removed.length) note += " Removed " + removed.length + " older backup(s).";
      const drill = data && data.drill && typeof data.drill === "object" ? data.drill : null;
      if (drill) note += drill.ok === true ? " Restore drill passed." : " Restore drill failed.";
      setText("backup-schedule-note", note);
      if (field) field.value = "";
      toast("Scheduled backup finished.");
      loadSystem().catch(() => {});
    } catch (error) {
      setError("backup-schedule-error", friendlyApiError(error, "The scheduled backup could not be created."));
    } finally {
      setBusy(button, false, "Backing up…", "Run due backup");
    }
  };

  const renderModelHealth = (data) => {
    const info = data && typeof data === "object" ? data : {};
    state.modelHealth = info;
    const box = byId("model-health-result");
    const repair = byId("model-health-repair");
    const issues = Array.isArray(info.issues) ? info.issues : [];
    if (box) {
      clearNode(box);
      issues.forEach((issue) => {
        const item = issue && typeof issue === "object" ? issue : {};
        const kind = String(item.kind || "file");
        const file = String(item.file || "unknown file");
        const reason = String(item.reason || item.message || "needs repair");
        box.appendChild(make("div", { className: "list-item" }, [
          make("div", { className: "item-main" }, [
            make("strong", { text: kind + ": " + file }),
            make("span", { className: "item-detail", text: reason })
          ])
        ]));
      });
    }
    if (repair) repair.disabled = !(info.supported !== false && info.healthy === false && issues.length);
    if (info.supported === false) setText("model-health-note", String(info.message || "Model health inspection is not available."));
    else if (info.ok === false) setText("model-health-note", "");
    else if (info.healthy) setText("model-health-note", "The local engine and model files look healthy.");
    else setText("model-health-note", issues.length + " model file issue(s) found. Review the named file before repair.");
  };

  const loadModelHealth = async () => {
    setError("model-health-error", "");
    const button = byId("model-health-check");
    setBusy(button, true, "Checking…", "Check model health");
    try {
      renderModelHealth(await request("/api/model/health", { timeout: 60000 }));
    } catch (error) {
      setError("model-health-error", friendlyApiError(error, "Model health could not be checked."));
    } finally {
      setBusy(button, false, "Checking…", "Check model health");
    }
  };

  const repairModelHealth = async () => {
    setError("model-health-error", "");
    setText("model-health-note", "");
    const allow = byId("model-health-allow");
    if (!allow || !allow.checked) {
      setError("model-health-error", "Tick “Allow one verified download” before repairing the bad file.");
      return;
    }
    const button = byId("model-health-repair");
    setBusy(button, true, "Repairing…", "Repair bad file");
    try {
      const data = await request("/api/model/repair", { method: "POST", body: { allow_download: true }, timeout: 300000 });
      renderModelHealth(data);
      if (data && data.healthy) setText("model-health-note", "The named local file was repaired. The engine and model look healthy.");
      else setText("model-health-note", "Repair finished, but some issues remain. Check the list.");
      if (allow) allow.checked = false;
      loadSystem().catch(() => {});
    } catch (error) {
      setError("model-health-error", friendlyApiError(error, "The local model file could not be repaired."));
    } finally {
      setBusy(button, false, "Repairing…", "Repair bad file");
    }
  };

  const exportSupportBundle = async () => {
    setText("system-support-bundle-note", "Building the masked support bundle…");
    const button = byId("system-support-bundle");
    setBusy(button, true, "Building…", "Export masked support bundle");
    try {
      const data = await request("/api/support/bundle", { method: "POST", body: {}, timeout: 60000 });
      const filename = String((data && data.filename) || ("offgrid-support-" + dateStamp() + ".json"));
      const text = String((data && data.text) || JSON.stringify(data && data.bundle ? data.bundle : data, null, 2) + "\n");
      if (!downloadTextFile(filename, text, "application/json")) {
        throw new Error("The browser did not allow the support bundle download.");
      }
      setText("system-support-bundle-note", "Masked support bundle exported. Review it before sharing; notes, chats and manual text are not included.");
      toast("Masked support bundle exported.");
    } catch (error) {
      setError("system-readiness-error", friendlyApiError(error, "The support bundle could not be exported."));
    } finally {
      setBusy(button, false, "Building…", "Export masked support bundle");
    }
  };

  const loadWhatsNew = async () => {
    setError("whats-new-error", "");
    setText("whats-new-note", "Loading recent changes…");
    const button = byId("whats-new-run");
    const output = byId("whats-new-output");
    if (output) output.hidden = true;
    setBusy(button, true, "Loading…", "Show recent changes");
    try {
      const data = await request("/api/whats-new", { timeout: 30000 });
      if (data && data.ok) {
        if (output) {
          output.textContent = String(data.text || "");
          output.hidden = !output.textContent;
        }
        setText("whats-new-note", "Loaded from local CHANGELOG.md.");
      } else {
        setText("whats-new-note", "");
        setError("whats-new-error", String((data && data.error) || "The changelog could not be read."));
      }
    } catch (error) {
      setText("whats-new-note", "");
      setError("whats-new-error", friendlyApiError(error, "The changelog could not be read."));
    } finally {
      setBusy(button, false, "Loading…", "Show recent changes");
    }
  };

  const bindSystem = () => {
    const form = byId("system-form");
    if (form) form.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("system-error", "");
      setText("system-note", "");
      const limits = collectSystemForm();
      const check = validateOnboarding({ limits, preferences: {}, learning: {} });
      if (check) {
        setError("system-error", check);
        return;
      }
      const submit = form.querySelector("button[type=submit]");
      setBusy(submit, true, "Saving…", "Save limits");
      try {
        const preferences = (state.profile && state.profile.preferences) || {};
        const data = await request("/api/system", {
          method: "POST",
          body: { limits, preferences },
          timeout: 60000
        });
        state.profile = data.profile || { ...(state.profile || {}), limits };
        fillSystemForm(state.profile.limits || limits);
        updateChips(state.measured, state.model, state.profile);
        setText("system-note", "Limits saved locally.");
        toast("System limits saved.");
      } catch (error) {
        setError("system-error", friendlyApiError(error, "Limits could not be saved."));
      } finally {
        setBusy(submit, false, "Saving…", "Save limits");
      }
    });
    const reopen = byId("system-reopen-onboarding");
    if (reopen) reopen.addEventListener("click", () => openOnboarding(true));
    const readiness = byId("system-readiness-run");
    if (readiness) readiness.addEventListener("click", runReadinessCheck);
    const whatsNewRun = byId("whats-new-run");
    if (whatsNewRun) whatsNewRun.addEventListener("click", loadWhatsNew);
    const privacyRefresh = byId("privacy-refresh");
    if (privacyRefresh) privacyRefresh.addEventListener("click", loadPrivacyReport);
    const privacyCopy = byId("privacy-copy-report");
    if (privacyCopy) privacyCopy.addEventListener("click", () => {
      const report = state.privacyReport && typeof state.privacyReport === "object" ? state.privacyReport : {};
      copyPlainText(String(report.report_text || ""), "privacy-cleanup-note", "Masked storage report copied.");
    });
    const privacyCleanupPartials = byId("privacy-cleanup-partials");
    if (privacyCleanupPartials) privacyCleanupPartials.addEventListener("click", () => runPrivacyCleanup(
      "partial_downloads",
      "Remove partial model downloads from local download folders? Finished models and running downloads are not touched.",
      "privacy-cleanup-partials"
    ));
    const privacyCleanupTrash = byId("privacy-cleanup-trash");
    if (privacyCleanupTrash) privacyCleanupTrash.addEventListener("click", () => runPrivacyCleanup(
      "old_trash",
      "Remove trash items older than the retention window? This cannot be undone.",
      "privacy-cleanup-trash"
    ));
    const readinessCopy = byId("system-readiness-copy-report");
    if (readinessCopy) readinessCopy.addEventListener("click", () => {
      const report = state.readinessReport && typeof state.readinessReport === "object" ? state.readinessReport : {};
      copyPlainText(String(report.report_text || ""), "system-readiness-note", "Masked readiness report copied.");
    });
    const modelCancel = byId("model-provision-cancel");
    if (modelCancel) modelCancel.addEventListener("click", cancelModelDownload);
    const modelCleanup = byId("model-cleanup-partials");
    if (modelCleanup) modelCleanup.addEventListener("click", cleanupModelPartials);
    const modelRefresh = byId("model-refresh");
    if (modelRefresh) modelRefresh.addEventListener("click", async () => {
      setError("model-error", "");
      try {
        renderModel(await request("/api/model"));
      } catch (error) {
        setError("model-error", friendlyApiError(error, "Model status could not load."));
      }
    });
    const start = byId("model-start");
    if (start) start.addEventListener("click", startModel);
    const stop = byId("model-stop");
    if (stop) stop.addEventListener("click", stopModel);
    const proofForm = byId("model-proof-form");
    if (proofForm) proofForm.addEventListener("submit", runModelProof);
    const fieldPackForm = byId("field-pack-form");
    if (fieldPackForm) fieldPackForm.addEventListener("submit", previewFieldPack);
    const fieldPackInstall = byId("field-pack-install-btn");
    if (fieldPackInstall) fieldPackInstall.addEventListener("click", installFieldPack);
    const peerForm = byId("peer-form");
    if (peerForm) peerForm.addEventListener("submit", savePeerSettings);
    const localEndpointForm = byId("local-endpoint-form");
    if (localEndpointForm) localEndpointForm.addEventListener("submit", saveLocalEndpointSettings);
    const localEndpointEnabled = byId("local-endpoint-enabled");
    if (localEndpointEnabled) {
      localEndpointEnabled.addEventListener("change", () => {
        markLocalEndpointFieldEdited("enabled");
        syncPeerControls();
      });
    }
    const localEndpointCheck = byId("local-endpoint-check");
    if (localEndpointCheck) localEndpointCheck.addEventListener("click", checkLocalEndpoint);
    const editLocalEndpointField = (field) => () => {
      markLocalEndpointFieldEdited(field);
      clearLocalEndpointCheckState("");
    };
    const localEndpointUrl = byId("local-endpoint-url");
    if (localEndpointUrl) localEndpointUrl.addEventListener("input", editLocalEndpointField("url"));
    const localEndpointModel = byId("local-endpoint-model");
    if (localEndpointModel) localEndpointModel.addEventListener("input", editLocalEndpointField("model"));
    const localEndpointCopies = [
      ["local-endpoint-copy-unix", "local-endpoint-setup-unix", "Linux or macOS server command copied."],
      ["local-endpoint-copy-windows", "local-endpoint-setup-windows", "Windows PowerShell server command copied."],
      ["local-endpoint-copy-pull", "local-endpoint-setup-pull", "Pull command copied."]
    ];
    localEndpointCopies.forEach(([buttonId, boxId, successNote]) => {
      const button = byId(buttonId);
      if (!button) return;
      button.addEventListener("click", () => {
        const box = byId(boxId);
        const text = box ? String(box.textContent || "").trim() : "";
        copyPlainText(text, "local-endpoint-copy-note", successNote);
      });
    });
    const peerAllow = byId("peer-allow");
    if (peerAllow) peerAllow.addEventListener("change", syncPeerControls);
    const backupCreate = byId("backup-create");
    if (backupCreate) backupCreate.addEventListener("click", createBackup);
    const backupInspect = byId("backup-inspect");
    if (backupInspect) backupInspect.addEventListener("click", inspectBackup);
    const backupVerify = byId("backup-verify");
    if (backupVerify) backupVerify.addEventListener("click", verifyBackup);
    const backupDrill = byId("backup-drill");
    if (backupDrill) backupDrill.addEventListener("click", drillBackup);
    const backupPreview = byId("backup-preview");
    if (backupPreview) backupPreview.addEventListener("click", previewBackupRestore);
    const backupRestore = byId("backup-restore");
    if (backupRestore) backupRestore.addEventListener("click", restoreBackup);
    const backupScheduleSave = byId("backup-schedule-save");
    if (backupScheduleSave) backupScheduleSave.addEventListener("click", saveBackupSchedule);
    const backupScheduleRun = byId("backup-schedule-run");
    if (backupScheduleRun) backupScheduleRun.addEventListener("click", runScheduledBackup);
    const healthCheck = byId("model-health-check");
    if (healthCheck) healthCheck.addEventListener("click", loadModelHealth);
    const healthRepair = byId("model-health-repair");
    if (healthRepair) healthRepair.addEventListener("click", repairModelHealth);
    const supportBundle = byId("system-support-bundle");
    if (supportBundle) supportBundle.addEventListener("click", exportSupportBundle);
    const chatForm = byId("model-chat-form");
    if (chatForm) chatForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("model-chat-error", "");
      setText("model-chat-note", "");
      const replyBox = byId("model-chat-reply");
      const prompt = byId("model-chat-prompt") ? byId("model-chat-prompt").value.trim() : "";
      if (!prompt) {
        setError("model-chat-error", "Type a prompt first.");
        return;
      }
      const submit = chatForm.querySelector("button[type=submit]");
      setBusy(submit, true, "Thinking…", "Send test prompt");
      setText("model-chat-note", "Starting the embedded model only if needed…");
      if (replyBox) replyBox.hidden = true;
      try {
        const data = await request("/api/model/chat", {
          method: "POST",
          body: { prompt },
          timeout: 300000
        });
        if (replyBox) {
          replyBox.textContent = String(data.content || data.reply || data.message || "No reply text was returned.");
          replyBox.hidden = false;
        }
        const source = chatSourceLabel(data.source || (data.routing && data.routing.source));
        setText("model-chat-note", source ? "Reply from " + source + "." : "Reply from the local model.");
        if (data.runtime) renderModel(data.runtime);
      } catch (error) {
        setText("model-chat-note", "");
        setError("model-chat-error", friendlyApiError(error, "The local model could not answer."));
      } finally {
        setBusy(submit, false, "Thinking…", "Send test prompt");
      }
    });
  };
