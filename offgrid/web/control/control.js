/* OffGrid Command Center: local laptop control terminal and learning game. */
(() => {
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
    ["other", "Something else"]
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
    chatAbort: null,
    chatMemory: null,
    trash: [],
    libraryNoteFilter: "",
    libraryEditingPath: "",
    libraryNoteVersion: "",
    libraryDraftTimer: null,
    noteDrafts: {},
    libraryManualQuery: "",
    libraryQuery: "",
    hubGuardFilter: "",
    hubGuardEvents: [],
    securityData: null,
    systemHousekeeping: {},
    backupStatus: null,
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

  const toast = (message, isError) => {
    const node = byId("toast");
    if (!node) return;
    node.textContent = String(message || "");
    node.classList.toggle("error", Boolean(isError));
    node.hidden = !message;
    if (state.toastTimer) window.clearTimeout(state.toastTimer);
    if (message) {
      state.toastTimer = window.setTimeout(() => {
        node.hidden = true;
      }, isError ? 7000 : 4000);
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
    return name || kind;
  };

  const updateModelPill = (runtime) => {
    const info = normalizeRuntime(runtime);
    const pill = byId("model-pill");
    const chip = byId("chip-model");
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
    const activity = overview.activity || learning.recent || [];
    if (activity.length) {
      renderMiniList(
        "overview-activity",
        activity.slice(0, 5).map((item) => ({
          title: item.title || item.kind || "Activity",
          detail: item.detail || (item.at ? formatTime(item.at) : "") || ""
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
    return { limits, preferences, learning: { ...preferences } };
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
        const [sysResult, learnResult] = await Promise.all([
          request("/api/system", {
            method: "POST",
            body: { limits: payload.limits, preferences: payload.preferences },
            timeout: 60000
          }),
          request("/api/learning/profile", {
            method: "POST",
            body: payload.learning,
            timeout: 60000
          })
        ]);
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

  const renderModel = (data) => {
    const runtime = normalizeRuntime(data);
    state.model = runtime;
    setText("model-state-line", "State: " + String(runtime.state || (runtime.running ? "running" : "unknown")).replace(/_/g, " "));
    setText("model-message", runtime.message || (runtime.runtime_found && runtime.model_found
      ? "The app-local engine and model are ready. Start it when you want to use AI."
      : "Provision a verified local model and engine once. No download starts until you confirm."));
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
        setText("peer-status", "Local-network model settings could not load.");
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

  const syncPeerControls = () => {
    const allowBox = byId("peer-allow");
    const modeSelect = byId("peer-mode");
    const nameSelect = byId("peer-name");
    const allow = Boolean(allowBox && allowBox.checked);
    if (modeSelect) modeSelect.disabled = !allow;
    if (nameSelect) nameSelect.disabled = !allow;
    if (!allow && modeSelect) modeSelect.value = "embedded";
  };

  const renderPeers = (data) => {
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
    syncPeerControls();
    const parts = [allow ? "Allowed" : "Off", "Mode: " + String(info.mode || "embedded")];
    if (info.peer_name) parts.push("Machine: " + String(info.peer_name));
    if (info.description) parts.push(String(info.description));
    else if (info.status && typeof info.status === "object" && info.status.note) parts.push(String(info.status.note));
    const source = chatSourceLabel(info.last_source);
    if (source) parts.push("Last reply: " + source);
    if (info.error) parts.push("Error: " + String(info.error));
    setText("peer-status", parts.join(" · "));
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

  const renderReadiness = (data) => {
    const box = byId("system-readiness-list");
    const report = data && typeof data === "object" ? data : {};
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
    const areas = Array.isArray(report.areas) ? report.areas : [];
    const box = byId("privacy-areas");
    if (box) {
      clearNode(box);
      if (!areas.length) box.appendChild(make("p", { className: "empty-note", text: "No storage areas were reported." }));
      areas.forEach((area) => {
        const detail = [
          String(area.path || ""),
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
    setText("privacy-summary", formatBytes(report.total_bytes || 0) + " in " + String(report.total_files || 0) + " files. Secret-looking files and links are skipped.");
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
    } catch (error) {
      setError("backup-error", friendlyApiError(error, "The backup could not be verified. Check the password and file."));
    } finally {
      setBusy(button, false, "Checking…", "Verify backup");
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
      const lines = ["Restore preview", "Files: " + String(preview.files !== undefined ? preview.files : "?")];
      if (preview.destination) lines.push("Destination: " + String(preview.destination));
      const conflicts = Array.isArray(preview.conflicts) ? preview.conflicts : [];
      lines.push("Conflicts: " + (conflicts.length ? conflicts.slice(0, 12).join(", ") : "none"));
      lines.push("Needs replace: " + (preview.needs_replace ? "yes" : "no"));
      if (preview.can_restore !== undefined) lines.push("Can restore: " + (preview.can_restore ? "yes" : "no"));
      showBackupText(lines);
      setText("backup-note", conflicts.length && !fields.replace ? "Conflicts found. Tick “Allow restore to replace” before restoring." : "Preview only. Nothing was restored.");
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
    if (!window.confirm("Restore this backup into the current workspace?\n\nMatching local files may be replaced. If replace is not ticked, conflicts stop the restore.")) return;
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
    const privacyRefresh = byId("privacy-refresh");
    if (privacyRefresh) privacyRefresh.addEventListener("click", loadPrivacyReport);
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
    const peerAllow = byId("peer-allow");
    if (peerAllow) peerAllow.addEventListener("change", syncPeerControls);
    const backupCreate = byId("backup-create");
    if (backupCreate) backupCreate.addEventListener("click", createBackup);
    const backupInspect = byId("backup-inspect");
    if (backupInspect) backupInspect.addEventListener("click", inspectBackup);
    const backupVerify = byId("backup-verify");
    if (backupVerify) backupVerify.addEventListener("click", verifyBackup);
    const backupPreview = byId("backup-preview");
    if (backupPreview) backupPreview.addEventListener("click", previewBackupRestore);
    const backupRestore = byId("backup-restore");
    if (backupRestore) backupRestore.addEventListener("click", restoreBackup);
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

  /* ---------------------------------------------------------------- */
  /* Main page: chat with the adaptive guide                         */
  /* ---------------------------------------------------------------- */

  const CHAT_SUGGESTIONS = [
    "What should I learn next?",
    "Explain my current project in simple steps.",
    "Suggest a game that fits how I like to learn."
  ];

  const goalLabel = (goal) => {
    const id = String(goal || "").trim();
    return id.toLowerCase() === "offgrid_living" ? "off-grid living" : id.replace(/_/g, " ");
  };

  const personalityStyleLabel = (style) => {
    const id = String(style || "mixed");
    return ({ mixed: "Mixed guide", story: "Story guide", puzzle: "Puzzle coach", "hands-on": "Hands-on coach", code: "Code mentor" })[id] || "OffGrid Guide";
  };

  const renderHomeSuggestions = (plan, recommendation) => {
    const box = byId("chat-suggestions");
    if (!box) return;
    clearNode(box);
    const prompts = CHAT_SUGGESTIONS.slice();
    const top = Array.isArray(plan) && plan.length ? plan[0] : null;
    const suggestionTopic = recommendation && recommendation.title ? recommendation : top;
    if (suggestionTopic && suggestionTopic.title) {
      prompts.splice(1, 0, "Start a game lesson for " + String(suggestionTopic.title) + ".");
    }
    prompts.slice(0, 3).forEach((prompt) => {
      box.appendChild(
        make("button", {
          type: "button",
          className: "suggestion-button",
          text: prompt,
          on: {
            click: () => {
              const input = byId("home-chat-input");
              if (input) {
                input.value = prompt;
                if (input.focus) input.focus();
              }
            }
          }
        })
      );
    });
  };

  const renderHomePersonality = (personality) => {
    const info = personality && typeof personality === "object" ? personality : null;
    if (!info) return;
    state.homePersonality = info;
    const style = String(info.style || "mixed");
    const experience = String(info.experience || "beginner");
    const correct = Number(info.correct_games || 0);
    const missed = Number(info.wrong_games || 0);
    setText("chat-voice-chip", personalityStyleLabel(style));
    let summary = personalityStyleLabel(style) + " · " + experience;
    if (Number.isFinite(correct) && Number.isFinite(missed) && correct + missed > 0) {
      summary += " · game results: " + correct + " correct, " + missed + " missed";
    }
    setText("chat-personality-summary", summary);
    const traits = Array.isArray(info.traits) ? info.traits : [];
    const detail = traits.length
      ? traits.join(". ") + "."
      : "Finish games and lessons to tailor the guide voice.";
    setText("chat-personality-detail", detail);
  };

  const renderHomeRecommendation = (recommendation) => {
    const card = byId("home-next-game-card");
    if (!card) return;
    const rec = recommendation && typeof recommendation === "object" ? recommendation : null;
    if (!rec || !rec.topic_id) {
      state.recommendation = null;
      card.hidden = true;
      return;
    }
    state.recommendation = rec;
    setText("home-next-game-title", String(rec.title || rec.topic_id || "Next game"));
    setText("home-next-game-reason", String(rec.reason || "A short game lesson picked from your progress."));
    const templateName = String(rec.template_title || rec.template_id || "").replace(/-/g, " ");
    setText("home-next-game-template", templateName ? "Template: " + templateName : "");
    const gameList = Array.isArray(rec.games) ? rec.games.map((game) => String(game)).filter(Boolean) : [];
    setText("home-next-game-games", gameList.length ? "Games: " + gameList.join(", ") : "");
    card.hidden = false;
  };

  const activeLessonSummary = (active) => {
    if (!active || typeof active !== "object") return null;
    if (active.completed === true) return null;
    const lesson = active.lesson && typeof active.lesson === "object" ? active.lesson : active;
    const title = String(active.title || lesson.title || active.topic_title || active.topic_id || "Lesson in progress");
    const steps = Array.isArray(lesson.steps) ? lesson.steps.length : 0;
    const total = Number(active.total_steps || lesson.total_steps || (steps ? steps + (lesson.final_challenge ? 1 : 0) : 0));
    const answers = active.answers && typeof active.answers === "object" ? active.answers : {};
    let done = Number(active.step_index !== undefined ? active.step_index : active.current_step !== undefined ? active.current_step : 0);
    if (!Number.isFinite(done) || done < 0) done = 0;
    if (!active.step_index && !active.current_step && Object.keys(answers).length) {
      let next = 0;
      const max = total || Object.keys(answers).length + 1;
      while (next < max && answers[String(next)] && answers[String(next)].correct) next += 1;
      done = next;
    }
    const shownStep = Math.min(done + 1, total || done + 1);
    const detail = [
      String(active.domain || lesson.domain || "").replace(/_/g, " "),
      total ? "Next checkpoint " + shownStep + " of " + total : "Lesson in progress"
    ].filter(Boolean).join(" · ");
    return { title, detail, lessonId: String(active.lesson_id || lesson.lesson_id || "") };
  };

  const renderResumeCard = (active) => {
    const card = byId("home-resume-card");
    if (!card) return;
    const summary = activeLessonSummary(active);
    if (!summary) {
      card.hidden = true;
      return;
    }
    setText("home-resume-title", summary.title);
    setText("home-resume-detail", summary.detail);
    card.hidden = false;
  };

  const resumeActiveLesson = async () => {
    setError("lesson-error", "");
    setActiveView("learn");
    syncHash("learn", true);
    focusViewTitle();
    try {
      await loadLearning();
    } catch (error) {
      setError("lesson-error", friendlyApiError(error, "Learning data could not load."));
      return;
    }
    if (!state.lesson) {
      toast("No lesson is in progress. Pick a topic in Learn.", false);
      return;
    }
    const card = document.querySelector(".lesson-card");
    if (card && typeof card.scrollIntoView === "function") {
      try { card.scrollIntoView({ behavior: "smooth", block: "start" }); } catch (ignored) { /* ignore */ }
    }
  };

  const chatThreadList = () => (Array.isArray(state.chatThreads) ? state.chatThreads : []);

  const applyChatThreads = (data) => {
    if (!data || typeof data !== "object") return;
    if (Array.isArray(data.threads)) state.chatThreads = data.threads.slice();
    if (typeof data.active_id === "string" && data.active_id) state.activeThreadId = data.active_id;
    if (typeof data.thread_id === "string" && data.thread_id) state.activeThreadId = data.thread_id;
    renderChatThreads();
  };

  const renderChatThreads = () => {
    const box = byId("chat-thread-list");
    const threads = chatThreadList();
    const filter = String(state.chatThreadFilter || "").trim().toLowerCase();
    const shown = filter
      ? threads.filter((thread) => [thread.title || "", thread.preview || ""].join(" ").toLowerCase().includes(filter))
      : threads;
    setText("chat-thread-count", threads.length ? "(" + threads.length + ")" : "");
    if (!box) return;
    clearNode(box);
    if (!threads.length) {
      box.appendChild(make("p", { className: "empty-note", text: "No saved chats yet. Start a new chat to keep separate conversations." }));
      return;
    }
    if (!shown.length) {
      box.appendChild(make("p", { className: "empty-note", text: "No saved chats match that filter." }));
      return;
    }
    shown.forEach((thread) => {
      const id = String(thread.id || "");
      if (!id) return;
      const active = id === String(state.activeThreadId || "");
      const title = String(thread.title || "Untitled chat");
      const detail = [
        Number(thread.message_count || 0) + " message" + (Number(thread.message_count || 0) === 1 ? "" : "s"),
        thread.updated_at ? formatTime(thread.updated_at) : ""
      ].filter(Boolean).join(" · ");
      box.appendChild(
        make("button", {
          type: "button",
          className: "chat-thread-button" + (active ? " active" : ""),
          "aria-current": active ? "true" : "false",
          dataset: { threadId: id },
          on: { click: () => selectChatThread(id) }
        }, [
          make("strong", { text: title }),
          make("span", { className: "item-detail", text: detail })
        ])
      );
    });
  };

  const refreshChatThreads = async () => {
    try {
      const data = await request("/api/chat/threads");
      if (data && Array.isArray(data.threads)) {
        state.chatThreads = data.threads.slice();
        if (data.active_id) state.activeThreadId = String(data.active_id);
        renderChatThreads();
      }
    } catch (ignored) {
      /* Thread list is optional when only one chat exists. */
    }
  };

  const selectChatThread = async (id) => {
    if (!id || state.chatBusy) {
      if (state.chatBusy) setError("home-chat-error", "Wait for the current reply, then switch chats.");
      return;
    }
    setError("home-chat-error", "");
    setText("home-chat-note", "");
    try {
      const data = await request("/api/chat/threads/select", { method: "POST", body: { id }, timeout: 30000 });
      applyChatThreads(data);
      let messages = data && Array.isArray(data.messages) ? data.messages : null;
      if (messages === null) {
        const history = await request("/api/chat/history");
        applyChatThreads(history);
        messages = history && Array.isArray(history.messages) ? history.messages : [];
      }
      state.chatMessages = chatMessagesFrom(messages);
      renderHomeChat();
      renderChatThreads();
    } catch (error) {
      setError("home-chat-error", friendlyApiError(error, "That chat could not be opened."));
    }
  };

  const newChatThread = async () => {
    if (state.chatBusy) {
      setError("home-chat-error", "Wait for the current reply, then start a new chat.");
      return;
    }
    setError("home-chat-error", "");
    setText("home-chat-note", "");
    try {
      const data = await request("/api/chat/threads/new", { method: "POST", body: {}, timeout: 30000 });
      state.chatMessages = [];
      applyChatThreads(data);
      renderHomeChat();
      renderChatThreads();
      setText("home-chat-note", "New chat started.");
      const input = byId("home-chat-input");
      if (input && typeof input.focus === "function") input.focus();
    } catch (error) {
      setError("home-chat-error", friendlyApiError(error, "A new chat could not be started."));
    }
  };

  const renameChatThread = async () => {
    const id = String(state.activeThreadId || "");
    if (!id) {
      setError("home-chat-error", "Open a saved chat before renaming it.");
      return;
    }
    const current = chatThreadList().find((thread) => String(thread.id) === id);
    const title = askPrompt("Rename this chat", current && current.title ? current.title : "");
    if (title === null) return;
    const clean = title.trim().slice(0, 80);
    if (!clean) {
      setError("home-chat-error", "Enter a chat title first.");
      return;
    }
    setError("home-chat-error", "");
    try {
      const data = await request("/api/chat/threads/rename", { method: "POST", body: { id, title: clean }, timeout: 30000 });
      applyChatThreads(data);
      setText("home-chat-note", "Chat renamed.");
    } catch (error) {
      setError("home-chat-error", friendlyApiError(error, "The chat could not be renamed."));
    }
  };

  const deleteChatThread = async () => {
    const id = String(state.activeThreadId || "");
    if (!id) return;
    if (state.chatBusy) {
      setError("home-chat-error", "Wait for the current reply, then delete a chat.");
      return;
    }
    const active = chatThreadList().find((thread) => String(thread.id) === id);
    if (!window.confirm("Delete saved chat “" + String((active && active.title) || "this chat") + "”? You can restore it from Recently deleted in Library.")) return;
    setError("home-chat-error", "");
    try {
      const data = await request("/api/chat/threads/delete", { method: "POST", body: { id }, timeout: 30000 });
      applyChatThreads(data);
      let messages = data && Array.isArray(data.messages) ? data.messages : null;
      if (messages === null) {
        const history = await request("/api/chat/history");
        applyChatThreads(history);
        messages = history && Array.isArray(history.messages) ? history.messages : [];
      }
      state.chatMessages = chatMessagesFrom(messages);
      renderHomeChat();
      renderChatThreads();
      setText("home-chat-note", data && data.trash ? "Chat moved to the trash." : "Chat deleted.");
    } catch (error) {
      setError("home-chat-error", friendlyApiError(error, "The chat could not be deleted."));
    }
  };

  const exportChatMarkdown = () => {
    if (!state.chatMessages.length) {
      setError("home-chat-error", "There are no messages to export yet.");
      return;
    }
    const active = chatThreadList().find((thread) => String(thread.id) === String(state.activeThreadId || ""));
    const lines = ["# " + String((active && active.title) || "OffGrid chat"), "", "Saved locally: " + formatTime(new Date()), ""];
    state.chatMessages.forEach((entry) => {
      lines.push("## " + (entry.role === "user" ? "You" : "OffGrid Guide"), "");
      lines.push(String(entry.content || ""), "");
      if (entry.meta) lines.push("_" + String(entry.meta) + "_", "");
    });
    if (downloadTextFile("offgrid-chat-" + dateStamp() + ".md", lines.join("\n"), "text/markdown")) {
      setText("home-chat-note", "Chat exported as Markdown.");
      setError("home-chat-error", "");
    }
  };

  const renderHomeChat = () => {
    const box = byId("chat-messages");
    if (!box) return;
    clearNode(box);
    if (!state.chatMessages.length) {
      box.appendChild(make("article", { className: "chat-message assistant" }, [
        make("span", { className: "chat-role", text: "OffGrid Guide" }),
        make("p", { text: "Hello. I am your local OffGrid Guide. Ask me about a project or a lesson. I will match your style, goals and favorite games." })
      ]));
      return;
    }
    state.chatMessages.forEach((entry) => {
      const node = make("article", { className: "chat-message " + (entry.role === "user" ? "user" : "assistant") }, [
        make("span", { className: "chat-role", text: entry.role === "user" ? "You" : "OffGrid Guide" })
      ]);
      node.appendChild(make("p", { text: String(entry.content || "") }));
      if (entry.meta) node.appendChild(make("span", { className: "chat-meta", text: String(entry.meta) }));
      box.appendChild(node);
    });
    if (box.scrollHeight !== undefined) box.scrollTop = box.scrollHeight;
  };

  const renderChatMemory = (memory) => {
    const info = memory && typeof memory === "object" ? memory : null;
    const progress = byId("chat-memory-progress");
    if (!info) {
      const count = state.chatMessages.length;
      const chars = state.chatMessages.reduce((sum, entry) => sum + String(entry.content || "").length, 0);
      setText("chat-memory-label", count + " of 20 messages");
      setText("chat-memory-detail", chars + " of 4,000 saved characters kept in this local chat.");
      if (progress) {
        progress.max = 100;
        progress.value = Math.max(count ? Math.round(count / 20 * 100) : 0, chars ? Math.round(chars / 4000 * 100) : 0);
      }
      return;
    }
    state.chatMemory = info;
    const maxMessages = Number(info.max_messages || 20);
    const maxChars = Number(info.max_chars || 4000);
    const usedMessages = Number(info.messages || 0);
    const usedChars = Number(info.chars || 0);
    const percent = Number.isFinite(Number(info.percent)) ? Number(info.percent) : 0;
    setText("chat-memory-label", usedMessages + " of " + maxMessages + " messages");
    setText("chat-memory-detail", usedChars + " of " + maxChars + " saved characters. Older messages drop off first.");
    if (progress) {
      progress.max = 100;
      progress.value = Math.max(0, Math.min(100, percent));
    }
  };

  const setChatBusyUi = (busy) => {
    const submit = byId("home-chat-send");
    const stop = byId("home-chat-stop");
    const retry = byId("home-chat-retry");
    const edit = byId("home-chat-edit-last");
    setBusy(submit, busy, "Thinking…", "Send message");
    if (stop) stop.hidden = !busy;
    if (retry) retry.disabled = Boolean(busy);
    if (edit) edit.disabled = Boolean(busy);
  };

  const runChatReply = async (replaceHistory, restoreOnError) => {
    if (state.chatBusy) return;
    state.chatBusy = true;
    const submit = byId("home-chat-send");
    const stop = byId("home-chat-stop");
    setChatBusyUi(true);
    setText("home-chat-note", "Starting the embedded model only if needed…");
    const controller = new AbortController();
    state.chatAbort = controller;
    const history = state.chatMessages.slice(-12).map((entry) => ({ role: entry.role, content: entry.content }));
    try {
      const data = await request("/api/model/chat", {
        method: "POST",
        body: { messages: history, save_history: !replaceHistory },
        timeout: 300000,
        signal: controller.signal
      });
      const content = String((data && data.content) || "").trim() || "The local model returned an empty reply.";
      const source = chatSourceLabel((data && data.source) || (data && data.routing && data.routing.source));
      state.chatMessages.push({ role: "assistant", content, meta: source ? "Reply from " + source : "" });
      if (data && data.personality) renderHomePersonality(data.personality);
      setError("home-chat-error", "");
      setText("home-chat-note", source ? "Reply from " + source + "." : "Reply from the local model.");
      renderHomeChat();
      renderChatMemory(data && data.memory ? data.memory : null);
      if (replaceHistory) {
        try {
          const saved = await request("/api/chat/threads/replace", {
            method: "POST",
            body: { messages: state.chatMessages.slice(-40).map((entry) => ({ role: entry.role, content: entry.content })) },
            timeout: 30000
          });
          if (saved && saved.memory) renderChatMemory(saved.memory);
        } catch (ignored) { /* the reply is still visible in this page */ }
      }
      await refreshChatThreads();
    } catch (error) {
      if (error && error.name === "AbortError") {
        setText("home-chat-note", "Reply stopped.");
        setError("home-chat-error", "");
      } else {
        setText("home-chat-note", "");
        setError("home-chat-error", friendlyApiError(error, "The local model could not answer. Check System & Model."));
      }
      if (restoreOnError) {
        state.chatMessages = restoreOnError.slice();
        renderChatMemory(null);
      } else if (!replaceHistory) {
        // Stop or failure on a normal send: replace the saved thread with the
        // visible user message so a late server save cannot revive a stopped reply.
        try {
          const saved = await request("/api/chat/threads/replace", {
            method: "POST",
            body: { messages: state.chatMessages.slice(-40).map((entry) => ({ role: entry.role, content: entry.content })) },
            timeout: 30000
          });
          if (saved && saved.memory) renderChatMemory(saved.memory);
        } catch (ignored) { /* the page still shows the stopped turn */ }
        await refreshChatThreads();
      }
      renderHomeChat();
    } finally {
      state.chatBusy = false;
      state.chatAbort = null;
      setChatBusyUi(false);
      if (stop) stop.hidden = true;
      if (submit) setBusy(submit, false, "Thinking…", "Send message");
    }
  };

  const sendHomeChat = async (event) => {
    if (event && event.preventDefault) event.preventDefault();
    if (state.chatBusy) return;
    setError("home-chat-error", "");
    setText("home-chat-note", "");
    const input = byId("home-chat-input");
    const text = input ? String(input.value || "").trim() : "";
    if (!text) {
      setError("home-chat-error", "Type a message first.");
      return;
    }
    state.chatMessages.push({ role: "user", content: text });
    if (input) input.value = "";
    renderHomeChat();
    renderChatMemory(null);
    await runChatReply(false);
  };

  const stopHomeChat = () => {
    if (!state.chatBusy || !state.chatAbort) {
      setText("home-chat-note", "No reply is running.");
      return;
    }
    try { state.chatAbort.abort(); } catch (ignored) { /* ignore */ }
    setText("home-chat-note", "Stopping the local reply…");
    setError("home-chat-error", "");
  };

  const lastUserIndex = () => {
    for (let index = state.chatMessages.length - 1; index >= 0; index -= 1) {
      if (state.chatMessages[index].role === "user") return index;
    }
    return -1;
  };

  const retryLastReply = async () => {
    if (state.chatBusy) {
      setError("home-chat-error", "Wait for the current reply, then retry.");
      return;
    }
    const index = lastUserIndex();
    if (index < 0) {
      setError("home-chat-error", "Send a message before retrying a reply.");
      return;
    }
    const previous = state.chatMessages.slice();
    state.chatMessages = state.chatMessages.slice(0, index + 1);
    setError("home-chat-error", "");
    renderHomeChat();
    await runChatReply(true, previous);
  };

  const editLastMessage = async () => {
    if (state.chatBusy) {
      setError("home-chat-error", "Wait for the current reply, then edit.");
      return;
    }
    const index = lastUserIndex();
    if (index < 0) {
      setError("home-chat-error", "Send a message before editing it.");
      return;
    }
    const current = String(state.chatMessages[index].content || "");
    const reply = window.prompt("Edit your last message", current);
    if (reply === null || reply === undefined) return;
    const text = String(reply).trim();
    if (!text) {
      setError("home-chat-error", "The edited message cannot be empty.");
      return;
    }
    const previous = state.chatMessages.slice();
    state.chatMessages = state.chatMessages.slice(0, index + 1);
    state.chatMessages[index] = { role: "user", content: text };
    setError("home-chat-error", "");
    renderHomeChat();
    await runChatReply(true, previous);
  };

  const clearSavedChat = async () => {
    if (state.chatBusy) {
      setError("home-chat-error", "Wait for the current reply, then clear the chat.");
      return;
    }
    if (!window.confirm("Clear all messages in the active chat? This cannot be undone.")) return;
    state.chatMessages = [];
    setError("home-chat-error", "");
    setText("home-chat-note", "");
    renderHomeChat();
    try {
      const data = await request("/api/chat/clear", { method: "POST", body: {}, timeout: 30000 });
      const activeId = String(state.activeThreadId || "");
      if (activeId) {
        state.chatThreads = chatThreadList().map((thread) => String(thread.id) === activeId ? { ...thread, message_count: 0, preview: "" } : thread);
      }
      if (data && Array.isArray(data.threads)) applyChatThreads(data);
      renderChatThreads();
    } catch (error) {
      setText("home-chat-note", "Chat cleared here, but saved history could not be cleared.");
    }
  };

  const chatMessagesFrom = (raw) => (Array.isArray(raw) ? raw : [])
    .filter((entry) => entry && (entry.role === "user" || entry.role === "assistant") && String(entry.content || "").trim())
    .slice(-20)
    .map((entry) => ({
      role: entry.role,
      content: String(entry.content),
      meta: entry.at ? formatTime(entry.at) : ""
    }));

  const loadChatHistory = async () => {
    try {
      const data = await request("/api/chat/history");
      if (data && typeof data === "object") {
        if (Array.isArray(data.threads)) state.chatThreads = data.threads.slice();
        if (data.active_id) state.activeThreadId = String(data.active_id);
        if (data.thread_id && !state.activeThreadId) state.activeThreadId = String(data.thread_id);
        if (data.memory) renderChatMemory(data.memory);
        const saved = chatMessagesFrom(data.messages);
        if (saved.length && !state.chatMessages.length && !state.chatBusy) {
          state.chatMessages = saved;
        }
      }
      if (!state.chatMemory) renderChatMemory(null);
      if (!Array.isArray(state.chatThreads) || !state.chatThreads.length) {
        await refreshChatThreads();
      }
    } catch (ignored) {
      /* The chat still works when saved history is not available. */
    }
    renderChatThreads();
    renderHomeChat();
  };

  const startRecommendedGame = async () => {
    if (state.startGameBusy) return;
    setError("lesson-error", "");
    const rec = state.recommendation;
    if (!rec || !rec.topic_id) {
      toast("No next game yet. Pick a topic in Learn.", true);
      return;
    }
    state.startGameBusy = true;
    const startButton = byId("home-start-game");
    setBusy(startButton, true, "Starting…", "Start game lesson");
    try {
      setActiveView("learn");
      syncHash("learn", true);
      const templateSelect = byId("learn-game-template");
      if (templateSelect && rec.template_id) {
        const options = Array.from(templateSelect.options || []);
        if (options.some((option) => String(option.value) === String(rec.template_id))) {
          templateSelect.value = String(rec.template_id);
        }
      }
      await startLesson(rec.topic_id, { gameTemplate: rec.template_id });
      const errorNode = byId("lesson-error");
      if (state.lesson && (!errorNode || errorNode.hidden)) loadLearning().catch(() => {});
    } catch (error) {
      const message = friendlyApiError(error, "The next game could not start.");
      setError("lesson-error", message);
      toast(message, true);
    } finally {
      state.startGameBusy = false;
      setBusy(startButton, false, "Starting…", "Start game lesson");
    }
  };

  const applyPracticeSession = (data) => {
    const session = extractSession(data);
    if (!session) throw new Error("The practice drill returned no lesson.");
    setActiveView("learn");
    syncHash("learn", true);
    state.lesson = session.lesson;
    state.stepIndex = 0;
    state.advanceReady = null;
    state.lessonComplete = false;
    state.lastAnswer = null;
    if (session.progress) updateLearnStats(progressFrom(session.progress));
    const focusText = practiceFocusText(data, session);
    setText("learn-practice-note", focusText);
    renderLesson();
    const card = document.querySelector(".lesson-card");
    if (card && card.scrollIntoView) card.scrollIntoView({ behavior: "smooth", block: "start" });
    loadLearning().catch(() => {});
    return { session, focusText };
  };

  const practiceWeakGames = async () => {
    if (state.practiceBusy) return;
    state.practiceBusy = true;
    setError("lesson-error", "");
    setText("learn-practice-note", "");
    const homeButton = byId("home-practice-weak");
    const learnButton = byId("learn-practice-weak");
    setBusy(homeButton, true, "Building drill…", "Practice weak spots");
    setBusy(learnButton, true, "Building drill…", "Practice weak games");
    try {
      const data = await request("/api/learning/practice", { method: "POST", body: {}, timeout: 300000 });
      applyPracticeSession(data);
    } catch (error) {
      const message = friendlyApiError(error, "The practice drill could not start.");
      setError("lesson-error", message);
      setActiveView("learn");
      toast(message, true);
    } finally {
      state.practiceBusy = false;
      setBusy(homeButton, false, "Building drill…", "Practice weak spots");
      setBusy(learnButton, false, "Building drill…", "Practice weak games");
    }
  };

  const startPracticeDrill = async () => {
    if (state.practiceBusy) return;
    state.practiceBusy = true;
    setError("lesson-error", "");
    const button = byId("learn-practice-start");
    setBusy(button, true, "Building practice…", "Start practice");
    setText("learn-practice-note", "Building a practice drill…");
    try {
      const length = Number(byId("learn-practice-length") ? byId("learn-practice-length").value : 4);
      const limit = [2, 4, 6].includes(length) ? length : 4;
      const topicId = byId("learn-practice-topic") ? String(byId("learn-practice-topic").value || "") : "";
      const gameType = byId("learn-practice-game") ? String(byId("learn-practice-game").value || "") : "";
      const body = { limit };
      if (topicId) body.topic_id = topicId;
      if (gameType) body.game_type = gameType;
      const data = await request("/api/learning/practice", { method: "POST", body, timeout: 300000 });
      applyPracticeSession(data);
    } catch (error) {
      const message = friendlyApiError(error, "The practice drill could not start.");
      setText("learn-practice-note", "");
      setError("lesson-error", message);
      toast(message, true);
    } finally {
      state.practiceBusy = false;
      setBusy(button, false, "Building practice…", "Start practice");
    }
  };

  const loadHome = async () => {
    setError("home-chat-error", "");
    let learning = null;
    let recommendation = null;
    try {
      learning = await request("/api/learning");
      state.learning = learning || state.learning;
      if (learning && learning.personality) renderHomePersonality(learning.personality);
      recommendation = learning && learning.recommendation ? learning.recommendation : null;
      renderHomeRecommendation(recommendation);
      renderResumeCard(learning && learning.active_lesson);
      renderHomeSuggestions(learning && learning.plan ? learning.plan : [], recommendation);
    } catch (ignored) {
      renderHomeRecommendation(null);
      renderResumeCard(null);
      renderHomeSuggestions([]);
    }
    await loadChatHistory();
    try {
      const modelData = await request("/api/model");
      state.model = normalizeRuntime(modelData);
      updateModelPill(state.model);
    } catch (ignored) {
      /* Model details can load from System & Model later. */
    }
  };

  const bindHome = () => {
    const threadFilter = byId("chat-thread-filter");
    if (threadFilter) threadFilter.addEventListener("input", () => {
      state.chatThreadFilter = String(threadFilter.value || "");
      renderChatThreads();
    });
    const form = byId("home-chat-form");
    if (form) form.addEventListener("submit", sendHomeChat);
    const clear = byId("home-chat-clear");
    if (clear) clear.addEventListener("click", clearSavedChat);
    const stopChat = byId("home-chat-stop");
    if (stopChat) stopChat.addEventListener("click", stopHomeChat);
    const retryChat = byId("home-chat-retry");
    if (retryChat) retryChat.addEventListener("click", retryLastReply);
    const editChat = byId("home-chat-edit-last");
    if (editChat) editChat.addEventListener("click", editLastMessage);
    const startGame = byId("home-start-game");
    if (startGame) startGame.addEventListener("click", startRecommendedGame);
    const practiceHome = byId("home-practice-weak");
    if (practiceHome) practiceHome.addEventListener("click", practiceWeakGames);
    const openLearn = byId("chat-open-learn");
    if (openLearn) openLearn.addEventListener("click", () => showView("learn"));
    const openGames = byId("chat-open-games");
    if (openGames) openGames.addEventListener("click", () => {
      showView("learn");
      const select = byId("learn-game-template");
      if (select) {
        const holder = select.closest ? select.closest("details") : closestDetails(select);
        if (holder) holder.open = true;
        if (select.focus) select.focus();
      }
    });
    const resumeBtn = byId("home-resume-btn");
    if (resumeBtn) resumeBtn.addEventListener("click", () => {
      resumeActiveLesson().catch((error) => setError("lesson-error", friendlyApiError(error, "The lesson could not resume.")));
    });
    const threadNew = byId("chat-thread-new");
    if (threadNew) threadNew.addEventListener("click", newChatThread);
    const threadRename = byId("chat-thread-rename");
    if (threadRename) threadRename.addEventListener("click", renameChatThread);
    const threadDelete = byId("chat-thread-delete");
    if (threadDelete) threadDelete.addEventListener("click", deleteChatThread);
    const threadExport = byId("chat-thread-export");
    if (threadExport) threadExport.addEventListener("click", exportChatMarkdown);
  };

  /* ---------------------------------------------------------------- */
  /* Learn game                                                      */
  /* ---------------------------------------------------------------- */

  const progressFrom = (data) => {
    if (!data) return {};
    if (data.progress && typeof data.progress === "object") return data.progress;
    return data;
  };

  const updateLearnStats = (progress) => {
    const p = progress || {};
    setText("learn-xp", p.xp !== undefined ? p.xp : 0);
    setText(
      "learn-level",
      (p.level || 1) + (p.level_title ? " · " + p.level_title : "")
    );
    setText("learn-streak", (p.streak_days || 0) + (Number(p.streak_days || 0) === 1 ? " day" : " days"));
    const due = Array.isArray(p.due_reviews) ? p.due_reviews.length : Number(p.due_reviews || 0);
    setText("learn-due", Number.isFinite(due) ? due : 0);
  };

  const populateDomainSelect = (domains) => {
    const select = byId("learn-topic-domain");
    if (!select) return;
    const current = select.value;
    clearNode(select);
    domainsFrom({ domains }).forEach((domain) => {
      const id = String(domain.id || domain);
      const name = String(domain.name || id);
      select.appendChild(make("option", { value: id, text: name.endsWith("Custom") ? name : name + (id === "custom" ? "" : " · " + id) }));
    });
    if (!domainsFrom({ domains }).some((domain) => String(domain.id || domain) === "custom")) {
      select.appendChild(make("option", { value: "custom", text: "Custom topic" }));
    }
    if (current) select.value = current;
  };

  const renderPlan = (plan) => {
    const container = byId("learn-plan-list");
    if (!container) return;
    clearNode(container);
    if (!Array.isArray(plan) || !plan.length) {
      container.appendChild(make("p", { className: "empty-note", text: "No topics yet. Add any topic below to build your path." }));
      return;
    }
    plan.forEach((item, index) => {
      const mastery = Math.max(0, Math.min(100, masteryInPercent(item.mastery))) / 100;
      const reasons = Array.isArray(item.reasons) ? item.reasons : [];
      const itemNode = make("article", { className: "plan-item", dataset: { topicId: String(item.topic_id || "") } });
      itemNode.appendChild(
        make("div", { className: "plan-top" }, [
          make("div", {}, [
            make("strong", { text: item.title || item.topic_id || "Topic" }),
            make("div", { className: "plan-meta", text: [item.domain || "topic", "mastery " + Math.round(mastery * 100) + "%"].join(" · ") })
          ]),
          make("span", { className: "badge " + (item.status === "review" || item.due ? "warn" : "info"), text: item.due ? "Review due" : (item.status || "ready") })
        ])
      );
      if (reasons.length) {
        const list = make("ul", { className: "reason-list" });
        reasons.slice(0, 1).forEach((reason) => list.appendChild(make("li", { text: String(reason) })));
        itemNode.appendChild(list);
      }
      const track = make("div", { className: "mastery-track", "aria-hidden": "true" }, [
        make("div", { className: "mastery-fill", style: "width: " + Math.round(mastery * 100) + "%" })
      ]);
      itemNode.appendChild(track);
      itemNode.appendChild(
        make("div", { className: "plan-actions" }, [
          make("button", {
            type: "button",
            className: "button small primary",
            text: index === 0 ? "Start next mission" : "Start mission",
            on: { click: () => startLesson(item.topic_id) }
          }),
          make("button", {
            type: "button",
            className: "button small secondary",
            text: "↑",
            "aria-label": "Move topic up",
            disabled: index === 0,
            on: { click: () => movePlanTopic(index, -1, plan) }
          }),
          make("button", {
            type: "button",
            className: "button small secondary",
            text: "↓",
            "aria-label": "Move topic down",
            disabled: index === plan.length - 1,
            on: { click: () => movePlanTopic(index, 1, plan) }
          })
        ])
      );
      container.appendChild(itemNode);
    });
  };

  const movePlanTopic = async (index, delta, plan) => {
    const target = index + delta;
    if (target < 0 || target >= plan.length) return;
    const ids = plan.map((item) => item.topic_id);
    const temp = ids[index];
    ids[index] = ids[target];
    ids[target] = temp;
    try {
      await request("/api/learning/order", { method: "POST", body: { order: ids } });
      await loadLearning();
    } catch (error) {
      toast(friendlyApiError(error, "The order could not be saved."), true);
    }
  };

  const renderProjectBlock = (info) => {
    const project = (info && info.project) || {};
    const templates = Array.isArray(info && info.project_templates) ? info.project_templates : [];
    const select = byId("learn-project-template");
    if (select) {
      const current = select.value;
      clearNode(select);
      select.appendChild(make("option", { value: "", text: "Choose a template (optional)" }));
      templates.forEach((tpl) => {
        const id = String(tpl.id || "");
        if (!id) return;
        select.appendChild(make("option", { value: id, text: String(tpl.title || id), title: String(tpl.summary || "") }));
      });
      if (current && templates.some((tpl) => String(tpl.id) === current)) select.value = current;
      if (project.stored_template && templates.some((tpl) => String(tpl.id) === project.stored_template)) {
        select.value = String(project.stored_template);
      }
    }
    const nameInput = byId("learn-project-name");
    if (nameInput && document.activeElement !== nameInput) {
      nameInput.value = String(project.stored_project || "");
    }
    const stored = String(project.stored_project || "");
    if (stored) {
      const parts = ["Project: " + stored];
      if (project.title && project.title !== stored) parts.push(String(project.title));
      if (Number(project.total)) parts.push(Number(project.completed || 0) + " of " + Number(project.total) + " topics mastered");
      if (project.next_topic && project.next_topic.title) parts.push("Next: " + String(project.next_topic.title));
      setText("learn-project-summary", parts.join(" · "));
    } else {
      setText("learn-project-summary", "No real project set yet. Pick a template or type a task you want to finish.");
    }
    const rowsBox = byId("learn-project-rows");
    if (rowsBox) {
      clearNode(rowsBox);
      const rows = Array.isArray(project.topic_rows) ? project.topic_rows : [];
      if (!rows.length) {
        rowsBox.appendChild(make("p", { className: "empty-note", text: "Set a project to see its topics and progress here." }));
      }
      rows.slice(0, 6).forEach((row) => {
        const mastery = Math.round((Number(row.mastery) || 0) * 100);
        rowsBox.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(row.title || row.topic_id || "Topic") }),
              make("span", { className: "item-detail", text: String(row.status || "new") + " · mastery " + mastery + "%" })
            ]),
            make("div", { className: "item-actions" }, [
              make("button", {
                type: "button",
                className: "button small secondary",
                text: "Start",
                on: { click: () => startLesson(row.topic_id) }
              })
            ])
          ])
        );
      });
    }
    const reviewBox = byId("learn-review-list");
    if (reviewBox) {
      clearNode(reviewBox);
      const planner = info && info.review_planner && typeof info.review_planner === "object" ? info.review_planner : null;
      let schedule = [];
      if (planner) {
        const due = Array.isArray(planner.due) ? planner.due.map((row) => ({ ...(row || {}), due: true })) : [];
        const upcoming = Array.isArray(planner.upcoming) ? planner.upcoming : [];
        schedule = due.concat(upcoming);
      } else if (Array.isArray(info && info.review_schedule)) {
        schedule = info.review_schedule;
      }
      if (!schedule.length) {
        reviewBox.appendChild(make("p", { className: "empty-note", text: "No reviews scheduled yet. Finish a mission to start the review queue." }));
      }
      schedule.slice(0, 8).forEach((row) => {
        const weak = Array.isArray(row.weak_points) && row.weak_points.length ? " · weak: " + row.weak_points.slice(0, 2).map((item) => String(item && item.label ? item.label : item)).join(", ") : "";
        let when = "";
        if (row.due) when = row.days_overdue ? "overdue " + Number(row.days_overdue) + " day(s)" : "due now";
        else if (row.days_until !== undefined) when = "in " + Number(row.days_until) + " day(s)";
        else if (row.next_review || row.due_at) when = "next " + formatTime(row.next_review || row.due_at);
        const topicId = String(row.topic_id || row.id || "");
        reviewBox.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(row.title || row.topic_title || row.topic_id || "Review") }),
              make("span", { className: "item-detail", text: [when, row.reason || "", weak].filter(Boolean).join(" · ") || (row.due ? "due now" : "upcoming") })
            ]),
            make("div", { className: "item-actions" }, [
              make("button", {
                type: "button",
                className: "button small primary",
                text: "Start review",
                disabled: !topicId,
                on: { click: () => startLesson(topicId) }
              }),
              topicId ? make("button", {
                type: "button",
                className: "button small secondary",
                text: "Postpone",
                on: { click: () => postponeReview(topicId) }
              }) : null
            ])
          ])
        );
      });
    }
  };

  const renderTopicProgress = (info) => {
    const box = byId("learn-progress-list");
    if (!box) return;
    clearNode(box);
    const data = info || {};
    let rows = Array.isArray(data.topic_progress) ? data.topic_progress.slice() : [];
    if (!rows.length && data.progress && data.progress.topics && typeof data.progress.topics === "object") {
      rows = Object.entries(data.progress.topics).map(([topicId, record]) => ({
        ...(record && typeof record === "object" ? record : {}),
        topic_id: topicId
      }));
    }
    const known = [];
    (Array.isArray(data.topics) ? data.topics : []).forEach((item) => known.push(item));
    (Array.isArray(data.plan) ? data.plan : []).forEach((item) => known.push(item));
    const titleFor = (row) => {
      if (row.title || row.topic_title) return String(row.title || row.topic_title);
      const found = known.find((item) => String(item.topic_id || item.id || "") === String(row.topic_id || ""));
      return found ? String(found.title || found.topic_id || "Topic") : String(row.topic_id || "Topic").replace(/[-_]+/g, " ");
    };
    if (!rows.length) {
      box.appendChild(make("p", { className: "empty-note", text: "Finish a lesson to see topic progress and weak spots here." }));
      return;
    }
    rows.slice(0, 20).forEach((row) => {
      const topicId = String(row.topic_id || row.id || "");
      const masteryPercent = masteryInPercent(row.mastery);
      const mastery = masteryPercent / 100;
      const weakRaw = row.weak_points || row.weak_spots || [];
      const weakItems = Array.isArray(weakRaw) ? weakRaw.map((item) => {
        if (item && typeof item === "object") {
          const key = String(item.key || item.id || item.label || "");
          return { key: key || String(item.label || ""), label: String(item.label || item.title || key) };
        }
        const key = String(item || "");
        return { key, label: key.replace(/_/g, " ") };
      }).filter((item) => item.key) : [];
      const next = row.next_review || row.due_at || row.next_review_at || "";
      const attempts = row.attempts !== undefined ? row.attempts : row.games_played !== undefined ? row.games_played : row.sessions;
      const detail = [
        "mastery " + masteryPercent + "%",
        row.xp !== undefined ? Number(row.xp) + " XP" : "",
        attempts !== undefined ? Number(attempts) + " attempt" + (Number(attempts) === 1 ? "" : "s") : "",
        next ? "next review " + formatTime(next) : ""
      ].filter(Boolean).join(" · ");
      const item = make("div", { className: "list-item progress-item" }, [
        make("div", { className: "item-main" }, [
          make("strong", { text: titleFor(row) }),
          make("span", { className: "item-detail", text: detail }),
          make("div", { className: "mastery-track", "aria-hidden": "true" }, [
            make("div", { className: "mastery-fill", style: "width: " + masteryPercent + "%" })
          ])
        ])
      ]);
      if (weakItems.length) {
        const weakRow = make("div", { className: "weak-row" });
        weakItems.slice(0, 4).forEach((weak) => {
          weakRow.appendChild(make("span", { className: "weak-chip" }, [
            make("span", { text: weak.label }),
            make("button", {
              type: "button",
              className: "button small secondary",
              text: "Mark fixed",
              "aria-label": "Mark weak spot fixed: " + weak.label,
              on: { click: () => clearWeakSpot(topicId, weak.key) }
            })
          ]));
        });
        item.appendChild(weakRow);
      }
      box.appendChild(item);
    });
  };

  const clearWeakSpot = async (topicId, weakKey) => {
    if (!topicId || !weakKey) return;
    setError("lesson-error", "");
    try {
      await request("/api/learning/weak-spot/clear", {
        method: "POST",
        body: { topic_id: topicId, weak_key: weakKey },
        timeout: 30000
      });
      toast("Weak spot marked fixed.");
      await loadLearning();
    } catch (error) {
      setError("lesson-error", friendlyApiError(error, "That weak spot could not be updated."));
    }
  };

  const postponeReview = async (topicId) => {
    if (!topicId) return;
    setError("lesson-error", "");
    try {
      await request("/api/learning/review/postpone", {
        method: "POST",
        body: { topic_id: topicId, days: 1 },
        timeout: 30000
      });
      toast("Review postponed by one day.");
      await loadLearning();
    } catch (error) {
      setError("lesson-error", friendlyApiError(error, "That review could not be postponed."));
    }
  };

  const renderCustomTopics = (info) => {
    const box = byId("learn-custom-topics");
    if (!box) return;
    clearNode(box);
    const data = info || {};
    const profile = data.profile || {};
    const prefs = profile.preferences || profile;
    let custom = Array.isArray(profile.custom_topics) ? profile.custom_topics.slice() : [];
    if (!custom.length && Array.isArray(prefs.custom_topics)) custom = prefs.custom_topics.slice();
    custom = custom.map((item) => typeof item === "object" && item ? item : { title: String(item || "") }).filter((item) => item.title || item.id || item.topic_id);
    if (!custom.length) {
      box.appendChild(make("p", { className: "empty-note", text: "No custom topics yet. Add one in “Add any topic” above." }));
      return;
    }
    custom.forEach((topic) => {
      const id = String(topic.id || topic.topic_id || "");
      const title = String(topic.title || id || "Custom topic");
      const archived = Boolean(topic.archived);
      box.appendChild(
        make("div", { className: "list-item", dataset: { topicId: id } }, [
          make("div", { className: "item-main" }, [
            make("strong", { text: title + (archived ? " · Archived" : "") }),
            make("span", { className: "item-detail", text: [topic.domain || "", topic.description || topic.summary || ""].filter(Boolean).join(" · ") })
          ]),
          make("div", { className: "item-actions" }, [
            make("button", { type: "button", className: "button small secondary", text: "Edit", disabled: !id, on: { click: () => editCustomTopic(topic) } }),
            make("button", { type: "button", className: "button small secondary", text: archived ? "Restore" : "Archive", disabled: !id, on: { click: () => toggleCustomTopic(topic) } }),
            make("button", { type: "button", className: "button small danger", text: "Delete", disabled: !id, on: { click: () => deleteCustomTopic(topic) } })
          ])
        ])
      );
    });
  };

  const editCustomTopic = async (topic) => {
    const id = String((topic && (topic.id || topic.topic_id)) || "");
    if (!id) return;
    const title = askPrompt("Topic title", String(topic.title || ""));
    if (title === null) return;
    const cleanTitle = title.trim().slice(0, 100);
    if (!cleanTitle) {
      setError("lesson-error", "Enter a topic title first.");
      return;
    }
    const description = askPrompt("Topic description (optional)", String(topic.description || topic.summary || ""));
    const body = { topic_id: id, title: cleanTitle };
    if (description !== null) body.description = description.trim().slice(0, 1000);
    if (topic.domain) body.domain = String(topic.domain);
    setError("lesson-error", "");
    try {
      await request("/api/learning/topic/update", { method: "POST", body, timeout: 30000 });
      toast("Custom topic updated.");
      await loadLearning();
    } catch (error) {
      setError("lesson-error", friendlyApiError(error, "That custom topic could not be updated."));
    }
  };

  const toggleCustomTopic = async (topic) => {
    const id = String((topic && (topic.id || topic.topic_id)) || "");
    if (!id) return;
    const archived = !Boolean(topic.archived);
    setError("lesson-error", "");
    try {
      await request("/api/learning/topic/archive", {
        method: "POST",
        body: { topic_id: id, archived },
        timeout: 30000
      });
      toast(archived ? "Custom topic archived." : "Custom topic restored.");
      await loadLearning();
    } catch (error) {
      setError("lesson-error", friendlyApiError(error, "That custom topic could not be changed."));
    }
  };

  const deleteCustomTopic = async (topic) => {
    const id = String((topic && (topic.id || topic.topic_id)) || "");
    if (!id) return;
    if (!window.confirm("Delete custom topic “" + String(topic.title || id) + "”? Its saved progress will also be removed.")) return;
    setError("lesson-error", "");
    try {
      await request("/api/learning/topic/delete", { method: "POST", body: { topic_id: id }, timeout: 30000 });
      toast("Custom topic deleted.");
      await loadLearning();
    } catch (error) {
      setError("lesson-error", friendlyApiError(error, "That custom topic could not be deleted."));
    }
  };

  const populatePracticeControls = (info) => {
    const topicSelect = byId("learn-practice-topic");
    if (topicSelect) {
      const current = String(topicSelect.value || "");
      clearNode(topicSelect);
      topicSelect.appendChild(make("option", { value: "", text: "Weak spots from all topics" }));
      const rows = Array.isArray(info && info.topics) && info.topics.length ? info.topics : (Array.isArray(info && info.plan) ? info.plan : []);
      const seen = new Set();
      rows.forEach((row) => {
        const id = String((row && (row.topic_id || row.id)) || "");
        if (!id || seen.has(id) || row.archived) return;
        seen.add(id);
        topicSelect.appendChild(make("option", { value: id, text: String(row.title || row.topic_title || id) }));
      });
      if (current && seen.has(current)) topicSelect.value = current;
    }
    const gameSelect = byId("learn-practice-game");
    if (gameSelect) {
      const current = String(gameSelect.value || "");
      clearNode(gameSelect);
      gameSelect.appendChild(make("option", { value: "", text: "Mixed games" }));
      const templates = Array.isArray(info && info.game_templates) ? info.game_templates : [];
      const seen = new Set();
      templates.forEach((tpl) => {
        const id = String((tpl && (tpl.id || tpl.template_id)) || "");
        if (!id || seen.has(id)) return;
        seen.add(id);
        gameSelect.appendChild(make("option", { value: id, text: String(tpl.title || id) }));
      });
      if (current && seen.has(current)) gameSelect.value = current;
    }
  };

  const practiceFocusText = (data, session) => {
    const raw = data && (data.focus_label || data.focus || data.practice_focus) || (session && session.lesson && (session.lesson.focus_label || session.lesson.practice_focus));
    if (!raw) return "";
    if (typeof raw === "string") return "Focus: " + raw;
    if (typeof raw === "object") {
      const parts = [];
      if (raw.topic_title || raw.title || raw.topic_id) parts.push(String(raw.topic_title || raw.title || raw.topic_id));
      if (raw.game_type || raw.game || raw.template_title) parts.push(String(raw.template_title || raw.game_type || raw.game));
      if (raw.label) parts.unshift(String(raw.label));
      if (parts.length) return "Focus: " + parts.join(" · ");
    }
    return "";
  };

  const renderLearning = (data) => {
    const info = data || {};
    state.learning = info;
    if (info.profile) state.profile = { ...(state.profile || {}), preferences: { ...((state.profile && state.profile.preferences) || {}), ...(info.profile.preferences || {}), ...(info.profile || {}) } };
    const profile = info.profile || {};
    const prefs = profile.preferences || profile || {};
    const progress = progressFrom(info);
    updateLearnStats(progress);
    populateDomainSelect(info.domains || domainsFrom(state.onboarding));
    const goals = Array.isArray(prefs.goals) ? prefs.goals : [];
    const selectedTopics = Array.isArray(prefs.topics) ? prefs.topics : [];
    const custom = Array.isArray(profile.custom_topics)
      ? profile.custom_topics.map((item) => item.title || item).join(", ")
      : Array.isArray(prefs.custom_topics)
        ? prefs.custom_topics.map((item) => item.title || item).join(", ")
        : "";
    const summaryParts = [];
    if (goals.length) summaryParts.push("Goals: " + goals.map(goalLabel).join(", "));
    if (selectedTopics.length) summaryParts.push("Starter topics: " + selectedTopics.length);
    if (custom) summaryParts.push("Your topics: " + custom);
    if (!summaryParts.length) summaryParts.push("Your path starts with safety and practical basics. Add topics any time.");
    setText("learn-profile-summary", summaryParts.join(" · "));
    if (info.personality) {
      renderHomePersonality(info.personality);
      const traits = Array.isArray(info.personality.traits) ? info.personality.traits : [];
      const games = Array.isArray(info.personality.preferred_games) ? info.personality.preferred_games : [];
      setText(
        "learn-personality",
        personalityStyleLabel(info.personality.style) +
          (games.length ? " · favorite: " + games.slice(0, 2).join(", ") : "") +
          (traits.length ? " · " + traits[0] : "")
      );
    }
    const templateSelect = byId("learn-game-template");
    if (templateSelect) {
      const currentTemplate = templateSelect.value;
      const templates = Array.isArray(info.game_templates) ? info.game_templates : [];
      clearNode(templateSelect);
      templateSelect.appendChild(make("option", { value: "", text: "Auto (tailored to me)" }));
      templates.forEach((tpl) => {
        const id = String(tpl.id || "");
        if (!id) return;
        templateSelect.appendChild(make("option", { value: id, text: String(tpl.title || id), title: String(tpl.summary || "") }));
      });
      if (currentTemplate && templates.some((tpl) => String(tpl.id) === currentTemplate)) templateSelect.value = currentTemplate;
    }
    renderProjectBlock(info);
    renderTopicProgress(info);
    populatePracticeControls(info);
    renderCustomTopics(info);
    renderResumeCard(info.active_lesson);
    const plan = info.plan || [];
    renderPlan(plan);
    setText("overview-plan-count", plan.length ? plan.length + " topics ready" : "");
    const active = info.active_lesson;
    if (active && typeof active === "object" && active.lesson && active.completed !== true && !state.lesson) {
      const lesson = { ...active.lesson };
      lesson.lesson_id = active.lesson_id || lesson.lesson_id || "@active";
      state.lesson = lesson;
      state.lessonComplete = false;
      state.advanceReady = null;
      const answers = active.answers && typeof active.answers === "object" ? active.answers : {};
      const checkpoints = Array.isArray(lesson.steps) ? lesson.steps.length + (lesson.final_challenge ? 1 : 0) : 0;
      let next = 0;
      while (next < checkpoints && answers[String(next)] && answers[String(next)].correct) next += 1;
      state.stepIndex = Math.min(next, Math.max(0, checkpoints - 1));
      renderLesson();
    } else if (!state.lesson) {
      showLessonEmpty();
    }
  };

  const loadLearning = async () => {
    setError("lesson-error", "");
    const data = await request("/api/learning");
    if (!state.profile && data.profile) state.profile = data.profile;
    renderLearning(data);
    const aiNote = byId("learn-ai-note");
    if (aiNote) {
      let modelReady = state.model && state.model.model_found && state.model.runtime_found;
      if (!modelReady) {
        try {
          const modelData = await request("/api/model");
          state.model = normalizeRuntime(modelData);
          modelReady = state.model.model_found && state.model.runtime_found;
        } catch (ignored) {
          modelReady = false;
        }
      }
      aiNote.textContent = modelReady
        ? "Embedded model ready: AI lessons start it only when you press Start."
        : "No embedded model yet: offline lessons still work. Provision one in System & Model.";
      const startStatus = byId("learn-start-status");
      const useAiBox = byId("learn-use-ai");
      if (startStatus && !state.lessonStartController) {
        if (useAiBox && useAiBox.checked && !modelReady) {
          startStatus.textContent = "Embedded model is not ready, so the offline lesson bank will be used.";
        } else if (!useAiBox || !useAiBox.checked) {
          startStatus.textContent = "";
        }
      }
    }
  };

  const showLessonEmpty = () => {
    const empty = byId("lesson-empty");
    const view = byId("lesson-view");
    if (empty) empty.hidden = false;
    if (view) view.hidden = true;
  };

  const extractSession = (data) => {
    const container = data && typeof data === "object" ? data : {};
    const session = container.session && typeof container.session === "object" ? container.session : container;
    let lesson = session.lesson && typeof session.lesson === "object" ? session.lesson : container.lesson;
    if (!lesson && Array.isArray(session.steps)) lesson = session;
    if (!lesson && Array.isArray(container.steps)) lesson = container;
    if (!lesson) return null;
    if (container.active_lesson && container.active_lesson.lesson && !lesson.steps) {
      lesson = container.active_lesson.lesson;
    }
    lesson = { ...lesson };
    lesson.lesson_id = String(
      session.lesson_id || lesson.lesson_id || container.lesson_id || "@active"
    );
    const progress = container.progress || session.progress || null;
    return { lesson, progress };
  };

  const checkpointsFor = (lesson) => {
    const steps = Array.isArray(lesson && lesson.steps) ? lesson.steps.slice() : [];
    if (lesson && lesson.final_challenge && typeof lesson.final_challenge === "object") steps.push(lesson.final_challenge);
    return steps;
  };

  const startLesson = async (topicId, options) => {
    setError("lesson-error", "");
    const opts = options && typeof options === "object" ? options : {};
    const offline = opts.offline === true || opts.forceOffline === true;
    const useAi = !offline && Boolean(byId("learn-use-ai") && byId("learn-use-ai").checked);
    state.lastLessonRequest = { topicId: topicId || null, gameTemplate: opts.gameTemplate || "" };
    const buttons = document.querySelectorAll("#learn-plan-list button");
    buttons.forEach((button) => { button.disabled = true; });
    const status = byId("learn-start-status");
    const cancelBtn = byId("learn-cancel-start");
    const offlineBtn = byId("learn-offline-start");
    if (status) status.textContent = useAi ? "Contacting embedded model for a richer lesson…" : "Building lesson from the offline bank…";
    if (cancelBtn) {
      cancelBtn.hidden = false;
      cancelBtn.disabled = false;
    }
    if (offlineBtn) offlineBtn.hidden = true;
    const controller = new AbortController();
    state.lessonStartController = controller;
    state.lessonCancelRequested = false;
    try {
      const styleSelect = byId("learn-style");
      const templateSelect = byId("learn-game-template");
      const startBody = { topic_id: topicId || null, use_ai: useAi };
      if (styleSelect && styleSelect.value) startBody.style = styleSelect.value;
      if (opts.gameTemplate) startBody.game_template = String(opts.gameTemplate);
      else if (templateSelect && templateSelect.value) startBody.game_template = templateSelect.value;
      const data = await request("/api/learning/start", {
        method: "POST",
        body: startBody,
        timeout: 300000,
        signal: controller.signal
      });
      const session = extractSession(data);
      if (!session) throw new Error("The learning service returned no lesson.");
      state.lesson = session.lesson;
      state.stepIndex = 0;
      state.advanceReady = null;
      state.lessonComplete = false;
      state.lastAnswer = null;
      if (session.progress) updateLearnStats(progressFrom(session.progress));
      if (status) status.textContent = "Lesson ready.";
      renderLesson();
      const card = document.querySelector(".lesson-card");
      if (card && card.scrollIntoView) card.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (error) {
      if (error && error.name === "AbortError" && state.lessonCancelRequested) {
        if (status) status.textContent = "";
        setError("lesson-error", "Lesson start cancelled. You can try the offline lesson instead.");
        if (offlineBtn) offlineBtn.hidden = false;
      } else {
        const message = friendlyApiError(error, "The lesson could not start.");
        if (status) status.textContent = "";
        setError("lesson-error", message);
        showLessonEmpty();
        toast(message, true);
        if (offlineBtn && useAi) offlineBtn.hidden = false;
      }
    } finally {
      if (state.lessonStartController === controller) state.lessonStartController = null;
      if (cancelBtn) {
        cancelBtn.hidden = true;
        cancelBtn.disabled = false;
      }
      state.lessonCancelRequested = false;
      buttons.forEach((button) => { button.disabled = false; });
    }
  };

  const renderLessonExtras = (lesson) => {
    const fieldBox = byId("lesson-field-task");
    const task = lesson && lesson.field_task && typeof lesson.field_task === "object" ? lesson.field_task : null;
    if (fieldBox) fieldBox.hidden = !task;
    if (task) {
      setText("lesson-field-task-title", String(task.title || "Field task"));
      setText("lesson-field-task-summary", String(task.summary || ""));
      const stepsBox = byId("lesson-field-task-steps");
      if (stepsBox) {
        clearNode(stepsBox);
        (Array.isArray(task.steps) ? task.steps : []).forEach((step) => stepsBox.appendChild(make("li", { text: String(step) })));
      }
      const tools = Array.isArray(task.tools) ? task.tools : [];
      const toolsBox = byId("lesson-field-task-tools-box");
      if (toolsBox) toolsBox.hidden = !tools.length;
      const toolsList = byId("lesson-field-task-tools");
      if (toolsList) {
        clearNode(toolsList);
        tools.forEach((tool) => toolsList.appendChild(make("li", { text: String(tool) })));
      }
      const taskSafety = Array.isArray(task.safety) ? task.safety : [];
      const safetyBox = byId("lesson-field-task-safety-box");
      if (safetyBox) safetyBox.hidden = !taskSafety.length;
      const safetyList = byId("lesson-field-task-safety");
      if (safetyList) {
        clearNode(safetyList);
        taskSafety.forEach((note) => safetyList.appendChild(make("li", { text: String(note) })));
      }
    }
    const sourcesBox = byId("lesson-sources-box");
    const sources = Array.isArray(lesson && lesson.sources) ? lesson.sources : [];
    if (sourcesBox) sourcesBox.hidden = !sources.length;
    const sourcesList = byId("lesson-sources");
    if (sourcesList) {
      clearNode(sourcesList);
      sources.forEach((source) => {
        if (typeof source === "string") {
          sourcesList.appendChild(make("li", { text: source }));
        } else if (source && typeof source === "object") {
          const title = String(source.title || source.name || "Source");
          const detail = String(source.detail || "");
          sourcesList.appendChild(make("li", {}, [make("strong", { text: title }), detail ? make("span", { text: " — " + detail }) : null]));
        }
      });
    }
  };

  const renderLesson = () => {
    const lesson = state.lesson;
    if (!lesson) {
      showLessonEmpty();
      return;
    }
    const empty = byId("lesson-empty");
    const view = byId("lesson-view");
    if (empty) empty.hidden = true;
    if (view) view.hidden = false;
    const checkpoints = checkpointsFor(lesson);
    const total = Math.max(1, checkpoints.length);
    const currentIndex = Math.min(state.stepIndex, total - 1);
    setText("lesson-title", lesson.title || "Learning mission");
    const domainInfo = domainsFrom(state.onboarding || (state.learning && state.learning.domains)).find((item) => String(item.id || item) === String(lesson.domain));
    setText("lesson-domain", (domainInfo && (domainInfo.name || domainInfo.id)) || String(lesson.domain || "Topic").replace(/_/g, " "));
    const source = String(lesson.source_kind || "");
    setText("lesson-source", source.includes("offline") ? "Offline lesson bank" : source.includes("ai") ? "Local AI lesson" : "Interactive lesson");
    setText("lesson-minutes", lesson.estimated_minutes ? lesson.estimated_minutes + " min" : "");
    setText("lesson-level", "Level " + (lesson.level || 1));
    const templateName = String(lesson.game_title || lesson.game_template || lesson.template || "").replace(/-/g, " ");
    setText("lesson-game", templateName ? "Game: " + templateName : "");
    const fill = byId("lesson-progress");
    if (fill) fill.style.width = Math.round(((state.lessonComplete ? total : currentIndex) / total) * 100) + "%";
    setText("lesson-step-count", state.lessonComplete ? "Mission complete" : "Checkpoint " + (currentIndex + 1) + " of " + total);
    setText("lesson-hook", lesson.hook || "");
    setText("lesson-story", lesson.story || "");

    const objectives = byId("lesson-objectives");
    if (objectives) {
      clearNode(objectives);
      (Array.isArray(lesson.objectives) ? lesson.objectives : []).forEach((item) => objectives.appendChild(make("li", { text: String(item) })));
    }
    const safety = byId("lesson-safety");
    if (safety) {
      clearNode(safety);
      (Array.isArray(lesson.safety) ? lesson.safety : []).forEach((item) => safety.appendChild(make("li", { text: String(item) })));
    }
    const safetyBox = byId("lesson-safety-box");
    if (safetyBox) safetyBox.hidden = !(Array.isArray(lesson.safety) && lesson.safety.length);
    renderLessonExtras(lesson);

    const finalPanel = byId("lesson-final");
    const stepForm = byId("lesson-step-form");
    if (state.lessonComplete) {
      if (finalPanel) finalPanel.hidden = false;
      if (stepForm) stepForm.hidden = true;
      renderLessonReward(lesson);
      return;
    }
    if (finalPanel) finalPanel.hidden = true;
    if (stepForm) stepForm.hidden = false;
    renderCheckpoint(checkpoints[currentIndex], currentIndex, total);
  };

  const renderLessonReward = (lesson) => {
    const reward = lesson.reward && typeof lesson.reward === "object" ? lesson.reward : {};
    const last = state.lastAnswer || {};
    const xp = last.xp_awarded !== undefined ? last.xp_awarded : reward.xp;
    const badge = reward.badge || reward.title || "Mission badge";
    const progress = last.progress ? progressFrom(last.progress) : {};
    const level = progress.level || (progressFrom(state.learning).level) || 1;
    setText("lesson-final-title", "Mission complete: " + (lesson.title || "lesson"));
    let text = "You earned " + (xp || 0) + " XP";
    if (badge) text += " and the badge “" + badge + "”.";
    else text += ".";
    if (level) text += " Level " + level + ".";
    if (progress.streak_days) text += " Streak: " + progress.streak_days + " day(s).";
    setText("lesson-final-text", text);
  };

  const renderChoiceInput = (checkpoint) => {
    const container = byId("lesson-input");
    if (!container) return;
    clearNode(container);
    const options = Array.isArray(checkpoint.options) && checkpoint.options.length
      ? checkpoint.options
      : checkpoint.type === "true_false" ? ["true", "false"] : [];
    options.forEach((option, index) => {
      const id = "lesson-choice-" + index;
      const input = make("input", {
        type: "radio",
        id,
        name: "lesson-choice",
        value: String(option)
      });
      container.appendChild(
        make("label", { className: "choice-line", for: id }, [
          input,
          make("span", { text: String(option) })
        ])
      );
    });
  };

  const renderOrderInput = (checkpoint) => {
    const container = byId("lesson-input");
    if (!container) return;
    clearNode(container);
    state.orderCurrent.forEach((value, index) => {
      container.appendChild(
        make("div", { className: "order-item" }, [
          make("span", { text: String(index + 1) }),
          make("span", { className: "order-text", text: String(value) }),
          make("span", { className: "order-actions" }, [
            make("button", {
              type: "button",
              className: "button small secondary",
              text: "↑",
              "aria-label": "Move item up",
              disabled: index === 0,
              on: { click: () => moveOrderInput(index, -1, checkpoint) }
            }),
            make("button", {
              type: "button",
              className: "button small secondary",
              text: "↓",
              "aria-label": "Move item down",
              disabled: index === state.orderCurrent.length - 1,
              on: { click: () => moveOrderInput(index, 1, checkpoint) }
            })
          ])
        ])
      );
    });
  };

  const moveOrderInput = (index, delta, checkpoint) => {
    const target = index + delta;
    if (target < 0 || target >= state.orderCurrent.length) return;
    const items = state.orderCurrent;
    const temp = items[index];
    items[index] = items[target];
    items[target] = temp;
    renderOrderInput(checkpoint);
  };

  const shuffleGameItems = (items, seedText) => {
    const list = (Array.isArray(items) ? items : []).map((value) => String(value));
    const seedBase = String(seedText || "");
    let seed = 7;
    for (let index = 0; index < seedBase.length; index += 1) {
      seed = (seed * 31 + seedBase.charCodeAt(index)) >>> 0;
    }
    const ranked = list.map((value, index) => ({
      value,
      rank: (seed + (index + 1) * 2654435761) >>> 0,
      index
    }));
    ranked.sort((left, right) => (left.rank === right.rank ? left.index - right.index : left.rank - right.rank));
    const result = ranked.map((entry) => entry.value);
    if (result.length > 1 && result.join("|") === list.join("|")) {
      result.push(result.shift());
    }
    return result;
  };

  const renderMatchInput = (checkpoint) => {
    const container = byId("lesson-input");
    if (!container) return;
    clearNode(container);
    const pairs = (Array.isArray(checkpoint.pairs) ? checkpoint.pairs : [])
      .filter((pair) => pair && typeof pair === "object")
      .map((pair) => ({ left: String(pair.left || ""), right: String(pair.right || "") }))
      .filter((pair) => pair.left && pair.right);
    if (!pairs.length) {
      container.appendChild(make("p", { className: "muted small", text: "This matching game has no clues yet." }));
      return;
    }
    const lefts = pairs.map((pair) => pair.left);
    const matchedCount = lefts.filter((left) => Boolean(state.matchAssign[left])).length;
    const rightValues = shuffleGameItems(pairs.map((pair) => pair.right), String(checkpoint.prompt || "") + lefts.join("|"));
    container.appendChild(make("p", { className: "game-help", text: "Tap a clue on the left, then tap the answer that matches it on the right." }));
    container.appendChild(make("p", { className: "game-progress", "aria-live": "polite", text: "Matched " + matchedCount + " of " + lefts.length }));
    const grid = make("div", { className: "match-grid" });
    const leftColumn = make("div", { className: "match-column" }, [make("h4", { text: "Clues" })]);
    lefts.forEach((left) => {
      const assigned = state.matchAssign[left];
      leftColumn.appendChild(
        make("button", {
          type: "button",
          className: "match-button match-left" + (state.matchActive === left ? " active" : "") + (assigned ? " matched" : ""),
          "aria-pressed": state.matchActive === left ? "true" : "false",
          on: {
            click: () => {
              state.matchActive = left;
              renderMatchInput(checkpoint);
            }
          }
        }, [
          make("span", { text: left }),
          assigned ? make("small", { className: "match-tag", text: "Matched: " + assigned }) : null
        ])
      );
    });
    const rightColumn = make("div", { className: "match-column" }, [make("h4", { text: "Answers" })]);
    rightValues.forEach((right) => {
      const usedBy = Object.keys(state.matchAssign).find((key) => state.matchAssign[key] === right);
      rightColumn.appendChild(
        make("button", {
          type: "button",
          className: "match-button match-right" + (usedBy ? " matched" : ""),
          on: {
            click: () => {
              let target = state.matchActive;
              if (!target) target = lefts.find((left) => !state.matchAssign[left]) || lefts[0];
              Object.keys(state.matchAssign).forEach((key) => {
                if (state.matchAssign[key] === right) delete state.matchAssign[key];
              });
              state.matchAssign[target] = right;
              state.matchActive = lefts.find((left) => !state.matchAssign[left]) || "";
              renderMatchInput(checkpoint);
            }
          }
        }, [
          make("span", { text: right }),
          usedBy ? make("small", { className: "match-tag", text: "Used" }) : null
        ])
      );
    });
    grid.appendChild(leftColumn);
    grid.appendChild(rightColumn);
    container.appendChild(grid);
    container.appendChild(
      make("button", {
        type: "button",
        className: "button small secondary",
        text: "Clear matches",
        on: {
          click: () => {
            state.matchAssign = {};
            state.matchActive = "";
            renderMatchInput(checkpoint);
          }
        }
      })
    );
  };

  const renderSortInput = (checkpoint) => {
    const container = byId("lesson-input");
    if (!container) return;
    clearNode(container);
    const options = Array.isArray(checkpoint.options) ? checkpoint.options.map((item) => String(item)) : [];
    const buckets = Array.isArray(checkpoint.buckets) ? checkpoint.buckets.map((item) => String(item)) : [];
    if (!options.length || !buckets.length) {
      container.appendChild(make("p", { className: "muted small", text: "This sorting game has no items yet." }));
      return;
    }
    const sortedCount = options.filter((item) => Boolean(state.sortAssign[item])).length;
    container.appendChild(make("p", { className: "game-help", text: "Tap the best bucket for each item. Tap again to change your choice." }));
    container.appendChild(make("p", { className: "game-progress", "aria-live": "polite", text: "Sorted " + sortedCount + " of " + options.length }));
    options.forEach((item) => {
      const selected = state.sortAssign[item] || "";
      const row = make("div", { className: "sort-row" }, [make("strong", { className: "sort-text", text: item })]);
      const buttons = make("div", { className: "sort-buckets" });
      buckets.forEach((bucket) => {
        buttons.appendChild(
          make("button", {
            type: "button",
            className: "sort-bucket" + (selected === bucket ? " selected" : ""),
            "aria-pressed": selected === bucket ? "true" : "false",
            text: bucket,
            on: {
              click: () => {
                state.sortAssign[item] = bucket;
                renderSortInput(checkpoint);
              }
            }
          })
        );
      });
      row.appendChild(buttons);
      container.appendChild(row);
    });
  };

  const renderBuildInput = (checkpoint) => {
    const container = byId("lesson-input");
    if (!container) return;
    clearNode(container);
    const options = Array.isArray(checkpoint.options) ? checkpoint.options.map((item) => String(item)) : [];
    const built = Array.isArray(state.buildCurrent) ? state.buildCurrent : [];
    container.appendChild(make("p", { className: "game-help", text: "Tap the right steps in order. Leave out risky shortcuts. Tap a chosen step to remove it." }));
    container.appendChild(make("p", { className: "game-progress", "aria-live": "polite", text: "Steps chosen: " + built.length }));
    const sequence = make("div", { className: "build-sequence" });
    if (!built.length) {
      sequence.appendChild(make("p", { className: "empty-note", text: "Your build is empty. Pick the first safe step below." }));
    }
    built.forEach((item, index) => {
      sequence.appendChild(
        make("button", {
          type: "button",
          className: "build-item",
          "aria-label": "Remove step " + (index + 1),
          on: {
            click: () => {
              state.buildCurrent.splice(index, 1);
              renderBuildInput(checkpoint);
            }
          }
        }, [
          make("span", { className: "build-index", text: String(index + 1) }),
          make("span", { text: item }),
          make("small", { className: "build-remove", text: "remove" })
        ])
      );
    });
    container.appendChild(sequence);
    const pool = make("div", { className: "build-pool" });
    options.forEach((option) => {
      const added = built.includes(option);
      pool.appendChild(
        make("button", {
          type: "button",
          className: "build-option" + (added ? " added" : ""),
          disabled: added,
          text: option,
          on: {
            click: () => {
              if (!state.buildCurrent.includes(option)) state.buildCurrent.push(option);
              renderBuildInput(checkpoint);
            }
          }
        })
      );
    });
    container.appendChild(pool);
  };

  const renderCheckpoint = (checkpoint, index, total) => {
    if (!checkpoint || typeof checkpoint !== "object") return;
    const form = byId("lesson-step-form");
    if (form) form.hidden = false;
    setText("lesson-step-prompt", checkpoint.prompt || "What do you do next?");
    const input = byId("lesson-input");
    if (input) clearNode(input);
    const type = String(checkpoint.type || "multiple_choice");
    if (["multiple_choice", "scenario_choice", "true_false"].includes(type)) {
      renderChoiceInput(checkpoint);
    } else if (type === "order") {
      const options = Array.isArray(checkpoint.options) ? checkpoint.options.map(String) : [];
      state.orderCurrent = options.slice();
      renderOrderInput(checkpoint);
    } else if (type === "match") {
      state.matchAssign = {};
      state.matchActive = "";
      renderMatchInput(checkpoint);
    } else if (type === "sort") {
      state.sortAssign = {};
      renderSortInput(checkpoint);
    } else if (type === "build") {
      state.buildCurrent = [];
      renderBuildInput(checkpoint);
    } else if (type === "fill_blank") {
      if (input) input.appendChild(make("input", {
        type: "text",
        id: "lesson-text-answer",
        maxlength: "300",
        autocomplete: "off",
        placeholder: "Type the missing word or short answer"
      }));
    } else if (type === "code") {
      if (input) input.appendChild(make("textarea", {
        id: "lesson-text-answer",
        rows: "6",
        maxlength: "4000",
        spellcheck: "false",
        placeholder: "Write your code or check here. It is not run automatically."
      }));
    } else if (type === "plan") {
      if (input) input.appendChild(make("textarea", {
        id: "lesson-text-answer",
        rows: "4",
        maxlength: "2000",
        placeholder: "First step, one tool or material, and your stop rule."
      }));
    } else if (type === "reflection") {
      if (input) input.appendChild(make("textarea", {
        id: "lesson-text-answer",
        rows: "3",
        maxlength: "2000",
        placeholder: "Write your answer in one or two sentences."
      }));
    } else if (type === "teach_back") {
      const rubric = Array.isArray(checkpoint.rubric) ? checkpoint.rubric : [];
      if (input && rubric.length) {
        const rubricBox = make("div", { className: "teach-back-rubric" }, [
          make("strong", { text: "Explain it in your own words" }),
          make("ul", { className: "check-list" }, rubric.map((item) => make("li", { text: String(item) })))
        ]);
        input.appendChild(rubricBox);
      }
      if (input) input.appendChild(make("textarea", {
        id: "lesson-text-answer",
        rows: "4",
        maxlength: "2000",
        placeholder: "Explain the main idea and one safe action in your own words. There is no penalty for a first try."
      }));
    } else {
      if (input) input.appendChild(make("textarea", {
        id: "lesson-text-answer",
        rows: "3",
        maxlength: "2000",
        placeholder: "Write your answer in one or two sentences."
      }));
    }
    const hint = byId("lesson-hint");
    if (hint) {
      hint.textContent = "";
      hint.hidden = true;
    }
    const feedback = byId("lesson-feedback");
    if (feedback) {
      feedback.hidden = true;
      feedback.textContent = "";
      feedback.className = "feedback-box";
    }
    setError("lesson-error", "");
    const submit = byId("lesson-submit");
    if (submit) submit.textContent = "Submit answer";
    state.advanceReady = null;
    if (feedback) feedback.hidden = true;
  };

  const readResponse = (checkpoint) => {
    const type = String(checkpoint.type || "multiple_choice");
    if (["multiple_choice", "scenario_choice", "true_false"].includes(type)) {
      const selected = document.querySelector("#lesson-input input[name=lesson-choice]:checked");
      return selected ? selected.value : "";
    }
    if (type === "order") {
      return state.orderCurrent.slice();
    }
    if (type === "match") {
      const pairs = (Array.isArray(checkpoint.pairs) ? checkpoint.pairs : [])
        .filter((pair) => pair && typeof pair === "object")
        .map((pair) => ({ left: String(pair.left || ""), right: String(pair.right || "") }))
        .filter((pair) => pair.left && pair.right);
      return pairs
        .map((pair) => [pair.left, state.matchAssign[pair.left] || ""])
        .filter((entry) => entry[1]);
    }
    if (type === "sort") {
      const options = Array.isArray(checkpoint.options) ? checkpoint.options.map((item) => String(item)) : [];
      return options.map((item) => state.sortAssign[item] || "");
    }
    if (type === "build") {
      return state.buildCurrent.slice();
    }
    const field = byId("lesson-text-answer");
    return field ? field.value.trim() : "";
  };

  const showFeedback = (result) => {
    const feedback = byId("lesson-feedback");
    if (!feedback) return;
    feedback.hidden = false;
    feedback.className = "feedback-box " + (result.correct ? "good" : "bad");
    clearNode(feedback);
    const title = result.correct ? "Correct" : "Not quite yet";
    feedback.appendChild(make("strong", { text: title + (result.xp_awarded ? " · +" + result.xp_awarded + " XP" : "") }));
    if (result.feedback) feedback.appendChild(make("p", { text: String(result.feedback) }));
    if (result.explanation) feedback.appendChild(make("p", { text: String(result.explanation) }));
    if (!result.correct && result.hint) {
      const hint = byId("lesson-hint");
      if (hint) {
        hint.textContent = String(result.hint);
        hint.hidden = false;
      }
    }
  };

  const submitAnswer = async (event) => {
    event.preventDefault();
    setError("lesson-error", "");
    const lesson = state.lesson;
    if (!lesson) return;
    const checkpoints = checkpointsFor(lesson);
    if (state.advanceReady !== null) {
      const next = state.advanceReady;
      state.advanceReady = null;
      state.stepIndex = next;
      renderLesson();
      return;
    }
    if (state.stepIndex >= checkpoints.length) return;
    const checkpoint = checkpoints[state.stepIndex];
    const response = readResponse(checkpoint);
    const responseType = String(checkpoint.type || "multiple_choice");
    if (responseType === "match") {
      const pairs = Array.isArray(checkpoint.pairs) ? checkpoint.pairs : [];
      if (!Array.isArray(response) || response.length < pairs.length) {
        setError("lesson-error", "Connect every clue to an answer first.");
        return;
      }
    } else if (responseType === "sort") {
      if (!Array.isArray(response) || response.some((item) => !String(item || "").trim())) {
        setError("lesson-error", "Put every item into a bucket first.");
        return;
      }
    } else if (responseType === "build") {
      if (!Array.isArray(response) || !response.length) {
        setError("lesson-error", "Pick the steps for your build first.");
        return;
      }
    } else if (Array.isArray(response) ? !response.length : !String(response || "").trim()) {
      setError("lesson-error", "Choose or write an answer first.");
      return;
    }
    const submit = byId("lesson-submit");
    setBusy(submit, true, "Checking…", "Submit answer");
    try {
      const result = await request("/api/learning/answer", {
        method: "POST",
        body: {
          lesson_id: lesson.lesson_id,
          step_index: state.stepIndex,
          response
        },
        timeout: 120000
      });
      state.lastAnswer = result;
      if (result.progress) {
        updateLearnStats(progressFrom(result.progress));
        if (!state.learning) state.learning = {};
        state.learning.progress = progressFrom(result.progress);
      }
      if (result.correct) {
        showFeedback(result);
        if (result.completed || state.stepIndex >= checkpoints.length - 1) {
          state.lessonComplete = true;
          state.advanceReady = null;
          renderLesson();
        } else {
          const next = Number.isInteger(result.next_step) ? result.next_step : state.stepIndex + 1;
          state.advanceReady = next;
          if (submit) submit.textContent = "Next checkpoint";
        }
      } else {
        showFeedback(result);
      }
    } catch (error) {
      setError("lesson-error", friendlyApiError(error, "The answer could not be checked."));
    } finally {
      setBusy(submit, false, "Checking…", state.advanceReady !== null ? "Next checkpoint" : "Submit answer");
    }
  };

  const addLearnTopic = async (event) => {
    event.preventDefault();
    setError("learn-topic-error", "");
    const title = byId("learn-topic-title") ? byId("learn-topic-title").value.trim() : "";
    const description = byId("learn-topic-description") ? byId("learn-topic-description").value.trim() : "";
    const domain = byId("learn-topic-domain") ? byId("learn-topic-domain").value : "custom";
    if (!title) {
      setError("learn-topic-error", "Enter a topic title first.");
      return;
    }
    const button = event.target.querySelector("button[type=submit]");
    setBusy(button, true, "Adding…", "Add topic");
    try {
      await request("/api/learning/topics", {
        method: "POST",
        body: { title, description, domain },
        timeout: 60000
      });
      if (byId("learn-topic-title")) byId("learn-topic-title").value = "";
      if (byId("learn-topic-description")) byId("learn-topic-description").value = "";
      toast("Topic added to your path.");
      await loadLearning();
    } catch (error) {
      setError("learn-topic-error", friendlyApiError(error, "The topic could not be added."));
    } finally {
      setBusy(button, false, "Adding…", "Add topic");
    }
  };

  const exportLearning = async () => {
    setText("learn-data-note", "Preparing export…");
    try {
      const data = await request("/api/learning/export");
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const link = make("a", { href: url, download: "offgrid-learning.json" });
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setText("learn-data-note", "Export downloaded as offgrid-learning.json.");
    } catch (error) {
      setText("learn-data-note", "");
      setError("lesson-error", friendlyApiError(error, "Learning data could not be exported."));
    }
  };

  const resetLearning = async () => {
    if (!window.confirm("Reset XP, levels, history and topic mastery? Your profile and custom topics stay.")) return;
    setError("lesson-error", "");
    try {
      await request("/api/learning/reset", { method: "POST", body: { confirm: true } });
      state.lesson = null;
      state.lessonComplete = false;
      state.lastAnswer = null;
      setText("learn-data-note", "Progress reset.");
      showLessonEmpty();
      await loadLearning();
    } catch (error) {
      setError("lesson-error", friendlyApiError(error, "Progress could not be reset."));
    }
  };

  const deleteLearning = async () => {
    if (state.chatBusy) {
      setError("lesson-error", "Wait for the current chat reply, then delete learning data.");
      return;
    }
    if (!window.confirm("Delete ALL learning data: profile, custom topics, progress, history and saved guide chat? This cannot be undone.")) return;
    if (!window.confirm("Are you sure? Choose OK to permanently delete local learning data.")) return;
    setError("lesson-error", "");
    try {
      await request("/api/learning/delete", { method: "POST", body: { confirm: true } });
      state.lesson = null;
      state.lessonComplete = false;
      state.lastAnswer = null;
      state.chatMessages = [];
      renderHomeChat();
      setText("learn-data-note", "Learning data deleted.");
      showLessonEmpty();
      await loadLearning();
    } catch (error) {
      setError("lesson-error", friendlyApiError(error, "Learning data could not be deleted."));
    }
  };

  const bindLearn = () => {
    const form = byId("lesson-step-form");
    if (form) form.addEventListener("submit", submitAnswer);
    const hintBtn = byId("lesson-hint-btn");
    if (hintBtn) hintBtn.addEventListener("click", () => {
      const lesson = state.lesson;
      if (!lesson) return;
      const checkpoints = checkpointsFor(lesson);
      const checkpoint = checkpoints[state.stepIndex];
      const hint = byId("lesson-hint");
      if (hint && checkpoint) {
        hint.textContent = checkpoint.hint || "Read the prompt again and choose the safest small step.";
        hint.hidden = false;
      }
    });
    const nextBtn = byId("lesson-next");
    if (nextBtn) nextBtn.addEventListener("click", () => {
      const finishedTopic = state.lesson ? state.lesson.topic_id : null;
      state.lesson = null;
      state.lessonComplete = false;
      state.lastAnswer = null;
      showLessonEmpty();
      loadLearning().then(() => startLesson(finishedTopic || null)).catch((error) => {
        setError("lesson-error", friendlyApiError(error, "The next mission could not start."));
      });
    });
    const againBtn = byId("lesson-again");
    if (againBtn) againBtn.addEventListener("click", () => {
      const topic = state.lesson ? state.lesson.topic_id : null;
      state.lesson = null;
      state.lessonComplete = false;
      startLesson(topic);
    });
    const topicForm = byId("learn-topic-form");
    if (topicForm) topicForm.addEventListener("submit", addLearnTopic);
    const projectForm = byId("learn-project-form");
    if (projectForm) projectForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("learn-project-error", "");
      const name = byId("learn-project-name") ? byId("learn-project-name").value.trim() : "";
      const template = byId("learn-project-template") ? byId("learn-project-template").value : "";
      if (!name && !template) {
        setError("learn-project-error", "Choose a project template or type your own project first.");
        return;
      }
      const body = template ? { project: name, template } : { project: name };
      const submit = projectForm.querySelector("button[type=submit]");
      setBusy(submit, true, "Saving…", "Set project");
      try {
        await request("/api/learning/project", { method: "POST", body, timeout: 30000 });
        toast("Project saved.");
        await loadLearning();
      } catch (error) {
        setError("learn-project-error", friendlyApiError(error, "The project could not be saved."));
      } finally {
        setBusy(submit, false, "Saving…", "Set project");
      }
    });
    const projectClear = byId("learn-project-clear");
    if (projectClear) projectClear.addEventListener("click", async () => {
      setError("learn-project-error", "");
      try {
        await request("/api/learning/project", { method: "POST", body: { project: "" }, timeout: 30000 });
        if (byId("learn-project-name")) byId("learn-project-name").value = "";
        if (byId("learn-project-template")) byId("learn-project-template").value = "";
        toast("Project cleared.");
        await loadLearning();
      } catch (error) {
        setError("learn-project-error", friendlyApiError(error, "The project could not be cleared."));
      }
    });
    const projectTemplate = byId("learn-project-template");
    if (projectTemplate) projectTemplate.addEventListener("change", () => {
      const input = byId("learn-project-name");
      if (!input) return;
      const templates = (state.learning && Array.isArray(state.learning.project_templates)) ? state.learning.project_templates : [];
      const found = templates.find((tpl) => String(tpl.id) === String(projectTemplate.value));
      if (found) input.value = String(found.title || "");
    });
    const practiceBtn = byId("learn-practice-weak");
    if (practiceBtn) practiceBtn.addEventListener("click", practiceWeakGames);
    const practiceStart = byId("learn-practice-start");
    if (practiceStart) practiceStart.addEventListener("click", startPracticeDrill);
    const cancelStart = byId("learn-cancel-start");
    if (cancelStart) cancelStart.addEventListener("click", () => {
      if (!state.lessonStartController) return;
      state.lessonCancelRequested = true;
      cancelStart.disabled = true;
      setText("learn-start-status", "Cancelling lesson start…");
      try { state.lessonStartController.abort(); } catch (ignored) { /* ignore */ }
    });
    const offlineStart = byId("learn-offline-start");
    if (offlineStart) offlineStart.addEventListener("click", () => {
      const last = state.lastLessonRequest;
      if (!last) return;
      startLesson(last.topicId, { gameTemplate: last.gameTemplate, forceOffline: true });
    });
    const refresh = byId("learn-refresh");
    if (refresh) refresh.addEventListener("click", () => loadLearning().catch((error) => toast(friendlyApiError(error, "Learning data could not load."), true)));
    const exportBtn = byId("learn-export");
    if (exportBtn) exportBtn.addEventListener("click", exportLearning);
    const resetBtn = byId("learn-reset");
    if (resetBtn) resetBtn.addEventListener("click", resetLearning);
    const deleteBtn = byId("learn-delete");
    if (deleteBtn) deleteBtn.addEventListener("click", deleteLearning);
    const useAi = byId("learn-use-ai");
    if (useAi) useAi.addEventListener("change", () => {
      const note = byId("learn-ai-note");
      const status = byId("learn-start-status");
      const modelReady = Boolean(state.model && state.model.model_found && state.model.runtime_found);
      if (note) {
        if (useAi.checked) note.textContent = "AI lessons ask the local model for a richer mission. The embedded model loads only when you press Start.";
        else note.textContent = "Offline lesson bank only. No model will load.";
      }
      if (status) {
        if (useAi.checked && !modelReady) status.textContent = "Embedded model is not ready, so the offline lesson bank will be used.";
        else if (!useAi.checked) status.textContent = "";
      }
    });
  };

  /* ---------------------------------------------------------------- */
  /* Field mode                                                      */
  /* ---------------------------------------------------------------- */

  const fieldStopAudio = () => {
    state.fieldAudioToken = Number(state.fieldAudioToken || 0) + 1;
    state.fieldSpeechToken = Number(state.fieldSpeechToken || 0) + 1;
    if (state.fieldAudio) {
      try { state.fieldAudio.pause(); } catch (ignored) { /* audio may already be closed */ }
      state.fieldAudio = null;
    }
    if (state.fieldAudioUrl) {
      try { URL.revokeObjectURL(state.fieldAudioUrl); } catch (ignored) { /* ignore */ }
      state.fieldAudioUrl = "";
    }
  };

  const decodeAudioBytes = (encoded) => {
    const binary = window.atob(String(encoded || ""));
    const bytes = new Uint8Array(binary.length);
    for (let index = 0; index < binary.length; index += 1) {
      bytes[index] = binary.charCodeAt(index);
    }
    return bytes;
  };

  const playFieldAudio = (base64, mime) => {
    fieldStopAudio();
    const token = Number(state.fieldAudioToken || 0);
    const bytes = decodeAudioBytes(base64);
    const blob = new Blob([bytes], { type: String(mime || "audio/wav") });
    const url = URL.createObjectURL(blob);
    state.fieldAudioUrl = url;
    const audio = new Audio(url);
    audio.playbackRate = Number(state.fieldAudioRate) || 1;
    state.fieldAudio = audio;
    const cleanup = () => {
      if (state.fieldAudio === audio) state.fieldAudio = null;
      if (state.fieldAudioUrl === url) {
        try { URL.revokeObjectURL(url); } catch (ignored) { /* ignore */ }
        state.fieldAudioUrl = "";
      }
    };
    audio.addEventListener("ended", () => {
      cleanup();
      if (token === Number(state.fieldAudioToken || 0)) setText("field-speech-note", "Finished reading.");
    });
    audio.addEventListener("error", () => {
      cleanup();
      if (token === Number(state.fieldAudioToken || 0)) setText("field-speech-note", "The local audio could not play. The card text is shown above.");
    });
    const played = audio.play();
    if (played && typeof played.catch === "function") {
      played.catch(() => {
        cleanup();
        if (token === Number(state.fieldAudioToken || 0)) setText("field-speech-note", "Audio is ready, but the browser blocked automatic playback. Press Read aloud again.");
      });
    }
  };

  const playFieldAudioSegments = (segments) => {
    const playable = (Array.isArray(segments) ? segments : []).filter((segment) => segment && segment.audio_base64);
    if (!playable.length) {
      setText("field-speech-note", "Local speech returned no audio. The text is shown above.");
      return;
    }
    fieldStopAudio();
    const token = Number(state.fieldAudioToken || 0);
    const playAt = (index) => {
      if (token !== Number(state.fieldAudioToken || 0)) return;
      if (index >= playable.length) {
        setText("field-speech-note", "Finished reading.");
        return;
      }
      const segment = playable[index];
      let bytes;
      try {
        bytes = decodeAudioBytes(String(segment.audio_base64 || ""));
      } catch (error) {
        if (token === Number(state.fieldAudioToken || 0)) setText("field-speech-note", "The local audio could not be decoded. The text is shown above.");
        return;
      }
      const blob = new Blob([bytes], { type: String(segment.mime || "audio/wav") });
      const url = URL.createObjectURL(blob);
      state.fieldAudioUrl = url;
      const audio = new Audio(url);
      audio.playbackRate = Number(state.fieldAudioRate) || 1;
      state.fieldAudio = audio;
      let finished = false;
      const cleanup = () => {
        if (state.fieldAudio === audio) state.fieldAudio = null;
        if (state.fieldAudioUrl === url) {
          try { URL.revokeObjectURL(url); } catch (ignored) { /* ignore */ }
          state.fieldAudioUrl = "";
        }
      };
      const next = () => {
        if (finished) return;
        finished = true;
        cleanup();
        if (token === Number(state.fieldAudioToken || 0)) playAt(index + 1);
      };
      audio.addEventListener("ended", next);
      audio.addEventListener("error", () => {
        if (finished) return;
        finished = true;
        cleanup();
        if (token === Number(state.fieldAudioToken || 0)) setText("field-speech-note", "The local audio could not play. The text is shown above.");
      });
      const played = audio.play();
      if (played && typeof played.catch === "function") {
        played.catch(() => {
          if (finished) return;
          finished = true;
          cleanup();
          if (token === Number(state.fieldAudioToken || 0)) setText("field-speech-note", "Audio is ready, but the browser blocked automatic playback. Press Read aloud again.");
        });
      }
    };
    playAt(0);
  };

  const fieldPowerText = (power) => {
    if (!power || typeof power !== "object") return "";
    const parts = [];
    if (power.message) parts.push(String(power.message));
    if (Array.isArray(power.reasons) && power.reasons.length) parts.push(power.reasons.map(String).join("; "));
    if (!parts.length && power.reason) parts.push(String(power.reason));
    if (power.battery_percent !== undefined && power.battery_percent !== null) parts.push("Battery " + formatNumber(power.battery_percent, 0) + "%");
    if (power.temperature_c !== undefined && power.temperature_c !== null) parts.push("Temperature " + formatNumber(power.temperature_c, 0) + " C");
    return parts.join(" · ");
  };

  const openFieldLink = (link) => {
    if (!link || typeof link !== "object") return;
    const section = String(link.section || "");
    const target = String(link.target || "");
    if (section === "learn") {
      setActiveView("learn");
      syncHash("learn", true);
      focusViewTitle();
      Promise.resolve(loadLearning()).catch(() => {}).then(() => {
        if (target) startLesson(target);
      });
    } else if (section === "library") {
      setActiveView("library");
      syncHash("library", true);
      focusViewTitle();
      loadView("library").catch(() => {});
    } else {
      toast("Saved guide: " + (String(link.label || "Guide")) + (target ? " · " + target : ""), false);
    }
  };

  const renderFieldChecklists = (info) => {
    const container = byId("field-checklists");
    const guidesBox = byId("field-guides");
    const checklists = Array.isArray(info && info.checklists) ? info.checklists : [];
    const guideMap = new Map();
    if (container) {
      clearNode(container);
      if (!checklists.length) container.appendChild(make("p", { className: "empty-note", text: "No field checklists were returned." }));
      checklists.forEach((item) => {
        const links = Array.isArray(item.links) ? item.links : [];
        const actions = [];
        const checklistText = String(item.text || (Array.isArray(item.steps) ? item.steps.join(" ") : "")).trim();
        const checklistId = String(item.id || "");
        if (checklistText) {
          actions.push(make("button", {
            type: "button",
            className: "button small secondary",
            text: "Read steps",
            on: { click: () => {
              if (checklistId) {
                openFieldChecklist(checklistId, true).catch((error) => {
                  setError("field-error", friendlyApiError(error, "Local speech could not be prepared."));
                });
              } else {
                setError("field-error", "");
                setText("field-speech-note", "Preparing local speech…");
                requestFieldSpeech({ text: checklistText }, true).catch((error) => {
                  setError("field-error", friendlyApiError(error, "Local speech could not be prepared."));
                });
              }
            } }
          }));
        }
        links.forEach((link) => {
          actions.push(make("button", {
            type: "button",
            className: "button small secondary",
            text: String(link.label || "Open link"),
            on: { click: () => openFieldLink(link) }
          }));
        });
        const steps = Array.isArray(item.steps) ? item.steps : [];
        const stepCount = steps.length || Number(item.step_count || 0);
        const stopConditions = Array.isArray(item.stop_conditions) ? item.stop_conditions : [];
        const stepList = steps.length
          ? make("ol", { className: "field-checklist-steps" }, steps.map((step) => make("li", { text: String(step) })))
          : null;
        const stopNote = stopConditions.length
          ? make("p", { className: "muted small", text: "Stop if: " + stopConditions.map(String).join(" ") })
          : null;
        container.appendChild(
          make("div", {
            id: checklistId ? "field-checklist-" + checklistId : undefined,
            className: "list-item field-checklist-item",
            dataset: { checklistId },
            "aria-current": checklistId && state.fieldChecklistId === checklistId ? "true" : "false"
          }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(item.title || item.id || "Checklist") }),
              make("span", { className: "item-detail", text: [String(item.summary || "").trim(), stepCount ? stepCount + " checks" : ""].filter(Boolean).join(" · ") }),
              stepList,
              stopNote
            ]),
            actions.length ? make("div", { className: "item-actions" }, actions) : null
          ])
        );
        (Array.isArray(item.saved_guides) ? item.saved_guides : []).forEach((guide) => {
          const key = String(guide.target || guide.label || "") + "|" + String(guide.label || "");
          if (key && !guideMap.has(key)) guideMap.set(key, guide);
        });
      });
    }
    if (guidesBox) {
      clearNode(guidesBox);
      if (!guideMap.size) {
        guidesBox.appendChild(make("p", { className: "empty-note", text: "No saved guides found in this workspace." }));
      }
      guideMap.forEach((guide) => {
        guidesBox.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(guide.label || "Saved guide") }),
              make("span", { className: "item-detail", text: String(guide.target || "") })
            ])
          ])
        );
      });
    }
  };

  const fieldCardText = (card) => {
    if (!card || typeof card !== "object") return "";
    if (typeof card.text === "string" && card.text) return card.text;
    const lines = [];
    if (card.title) lines.push(String(card.title).toUpperCase(), "");
    if (card.intro) lines.push(String(card.intro), "");
    if (card.call_first) lines.push("CALL FIRST: " + String(card.call_first), "");
    if (Array.isArray(card.steps) && card.steps.length) {
      lines.push("Steps:");
      card.steps.forEach((step, index) => lines.push(String(index + 1) + ". " + String(step)));
      lines.push("");
    }
    if (Array.isArray(card.do_not) && card.do_not.length) {
      lines.push("Do not:");
      card.do_not.forEach((item) => lines.push("- " + String(item)));
      lines.push("");
    }
    if (card.disclaimer) lines.push(String(card.disclaimer));
    return lines.join("\n").trim();
  };

  const fieldChecklistText = (item) => {
    if (!item || typeof item !== "object") return "";
    if (typeof item.text === "string" && item.text) return item.text;
    const lines = [];
    if (item.title) lines.push(String(item.title).toUpperCase(), "");
    if (item.summary) lines.push(String(item.summary), "");
    if (Array.isArray(item.steps) && item.steps.length) {
      lines.push("Checks:");
      item.steps.forEach((step, index) => lines.push(String(index + 1) + ". " + String(step)));
      lines.push("");
    }
    if (Array.isArray(item.stop_conditions) && item.stop_conditions.length) {
      lines.push("Stop conditions:");
      item.stop_conditions.forEach((entry) => lines.push("- " + String(entry)));
    }
    return lines.join("\n").trim();
  };

  const fieldSequence = () => {
    const info = state.fieldMode || {};
    const cards = Array.isArray(info.cards) ? info.cards : [];
    const checklists = Array.isArray(info.checklists) ? info.checklists : [];
    const items = [];
    cards.forEach((card) => {
      const id = String(card.id || "");
      if (id) items.push({ kind: "card", id, title: String(card.title || id) });
    });
    checklists.forEach((item) => {
      const id = String(item.id || "");
      if (id) items.push({ kind: "checklist", id, title: String(item.title || id) });
    });
    return items;
  };

  const syncFieldSelectionControls = () => {
    document.querySelectorAll(".field-card-button").forEach((button) => {
      button.setAttribute("aria-pressed", !state.fieldChecklistId && button.dataset.cardId === state.fieldCardId ? "true" : "false");
    });
    document.querySelectorAll(".field-checklist-item").forEach((node) => {
      const selected = Boolean(state.fieldChecklistId) && node.dataset.checklistId === state.fieldChecklistId;
      node.setAttribute("aria-current", selected ? "true" : "false");
      node.classList.toggle("field-item-selected", selected);
    });
  };

  const showFieldDetail = (kind, item) => {
    const detail = byId("field-card-detail");
    if (!detail || !item) {
      if (detail) detail.hidden = true;
      return;
    }
    detail.hidden = false;
    setText("field-card-title", String(item.title || item.id || (kind === "checklist" ? "Checklist" : "Emergency card")));
    const intro = kind === "checklist"
      ? ["Checklist", String(item.summary || "")].filter(Boolean).join(" · ")
      : String(item.intro || "");
    setText("field-card-intro", intro);
    setText("field-card-text", kind === "checklist" ? fieldChecklistText(item) : fieldCardText(item));
  };

  const fieldPrintKey = (kind, id) => String(kind || "item") + ":" + String(id || "");

  const fieldPrintEntries = (info) => {
    const cards = Array.isArray(info && info.cards) ? info.cards : [];
    const checklists = Array.isArray(info && info.checklists) ? info.checklists : [];
    const entries = [];
    cards.forEach((card) => {
      const id = String(card.id || "");
      if (id) entries.push({ kind: "card", id, title: String(card.title || id), text: fieldCardText(card) });
    });
    checklists.forEach((item) => {
      const id = String(item.id || "");
      if (id) entries.push({ kind: "checklist", id, title: String(item.title || id), text: fieldChecklistText(item) });
    });
    return entries;
  };

  const renderFieldPrintOptions = (info) => {
    const box = byId("field-print-options");
    if (!box) return;
    clearNode(box);
    const entries = fieldPrintEntries(info);
    if (!entries.length) {
      box.appendChild(make("p", { className: "empty-note", text: "No field cards or checklists to print." }));
      return;
    }
    const updatePrintNote = () => {
      const count = entries.filter((entry) => state.fieldPrintSelection[fieldPrintKey(entry.kind, entry.id)] !== false).length;
      setText("field-print-note", count + " of " + entries.length + " items selected for printing.");
    };
    entries.forEach((entry) => {
      const key = fieldPrintKey(entry.kind, entry.id);
      const checked = state.fieldPrintSelection[key] !== false;
      const boxInput = make("input", {
        type: "checkbox",
        checked,
        dataset: { printKey: key },
        on: {
          change: (event) => {
            const target = event && event.target ? event.target : boxInput;
            state.fieldPrintSelection[key] = Boolean(target.checked);
            renderFieldPrintArea();
            updatePrintNote();
          }
        }
      });
      box.appendChild(make("label", { className: "check-line" }, [
        boxInput,
        make("span", { text: (entry.kind === "card" ? "Card: " : "Checklist: ") + entry.title })
      ]));
    });
    updatePrintNote();
  };

  const renderFieldPrintArea = () => {
    const area = byId("field-print-area");
    if (!area) return false;
    clearNode(area);
    const info = state.fieldMode || {};
    const entries = fieldPrintEntries(info);
    const chosen = entries.filter((entry) => state.fieldPrintSelection[fieldPrintKey(entry.kind, entry.id)] !== false);
    if (!chosen.length) return false;
    chosen.forEach((entry) => {
      area.appendChild(make("article", { className: "print-item" }, [
        make("h2", { text: entry.title }),
        make("pre", { text: entry.text })
      ]));
    });
    const disclaimer = String(info.disclaimer || "Offline field guidance only. Call local emergency services first when needed.");
    area.appendChild(make("p", { className: "print-note", text: disclaimer + " Local offline copy. Voice commands and speech need no cloud account." }));
    return true;
  };

  const printSelectedField = () => {
    if (!renderFieldPrintArea()) {
      setText("field-print-note", "Choose at least one card or checklist to print.");
      return;
    }
    if (typeof window.print === "function") {
      try {
        window.print();
        return;
      } catch (ignored) { /* fall through */ }
    }
    setText("field-print-note", "The print dialog is not available in this browser. The selected text is ready in the print area.");
  };

  const packetInputs = (root) => {
    const found = [];
    const walk = (node) => {
      if (!node) return;
      if (String(node.tagName || "").toUpperCase() === "INPUT") found.push(node);
      const children = node.children || node.childNodes || [];
      for (let index = 0; index < children.length; index += 1) walk(children[index]);
    };
    walk(root);
    return found;
  };

  const renderFieldPacketOptions = (info, library) => {
    const cardsBox = byId("field-packet-options");
    const libraryBox = byId("field-packet-library-options");
    if (cardsBox) {
      clearNode(cardsBox);
      const entries = fieldPrintEntries(info);
      if (!entries.length) cardsBox.appendChild(make("p", { className: "empty-note", text: "No field cards or checklists are available." }));
      entries.forEach((entry) => {
        const label = (entry.kind === "card" ? "Card: " : "Checklist: ") + entry.title;
        cardsBox.appendChild(make("label", { className: "check-line" }, [
          make("input", { type: "checkbox", checked: true, dataset: { packetKind: entry.kind, packetId: entry.id } }),
          make("span", { text: label })
        ]));
      });
    }
    if (libraryBox) {
      clearNode(libraryBox);
      const data = library && typeof library === "object" ? library : {};
      const notes = Array.isArray(data.notes) ? data.notes : [];
      const manuals = Array.isArray(data.manuals) ? data.manuals : [];
      if (!notes.length && !manuals.length) {
        libraryBox.appendChild(make("p", { className: "empty-note", text: "Open this panel to load saved notes and manuals." }));
      }
      notes.forEach((note) => {
        const path = String(note.path || "");
        if (!path) return;
        libraryBox.appendChild(make("label", { className: "check-line" }, [
          make("input", { type: "checkbox", dataset: { packetKind: "note", packetId: path } }),
          make("span", { text: "Note: " + String(note.title || path) })
        ]));
      });
      manuals.forEach((manual) => {
        const id = String(manual.id || "");
        if (!id) return;
        libraryBox.appendChild(make("label", { className: "check-line" }, [
          make("input", { type: "checkbox", dataset: { packetKind: "manual", packetId: id } }),
          make("span", { text: "Manual: " + String(manual.title || id) })
        ]));
      });
    }
  };

  const loadFieldPacketLibrary = async () => {
    try {
      const data = await request("/api/library", { timeout: 60000 });
      state.fieldPacketLibrary = data && typeof data === "object" ? data : {};
      renderFieldPacketOptions(state.fieldMode || {}, state.fieldPacketLibrary);
      setError("field-packet-error", "");
      setText("field-packet-note", "Choose items, then build the packet.");
    } catch (error) {
      setError("field-packet-error", friendlyApiError(error, "Saved notes and manuals could not load."));
    }
  };

  const renderFieldPacketPrintArea = (packet) => {
    const area = byId("field-print-area");
    if (!area || !packet) return false;
    clearNode(area);
    const sections = Array.isArray(packet.sections) ? packet.sections : [];
    if (!sections.length) return false;
    area.appendChild(make("h1", { text: String(packet.title || "OffGrid field packet") }));
    sections.forEach((section) => {
      const kindLabel = { card: "Emergency card", checklist: "Field checklist", note: "Saved note", manual: "Manual excerpt" }[String(section.kind || "")] || "Field item";
      area.appendChild(make("article", { className: "print-item" }, [
        make("p", { className: "print-kind", text: kindLabel }),
        make("h2", { text: String(section.title || "") }),
        make("pre", { text: String(section.text || "") })
      ]));
    });
    area.appendChild(make("p", { className: "print-note", text: "Generated locally from OffGrid data. Check official sources and local emergency services for important decisions." }));
    return true;
  };

  const buildFieldPacket = async () => {
    setError("field-packet-error", "");
    setText("field-packet-note", "");
    const cardsBox = byId("field-packet-options");
    const libraryBox = byId("field-packet-library-options");
    if (libraryBox && !state.fieldPacketLibrary) await loadFieldPacketLibrary();
    const inputs = packetInputs(cardsBox).concat(packetInputs(libraryBox));
    const cards = [];
    const checklists = [];
    const notePaths = [];
    const manualIds = [];
    inputs.forEach((input) => {
      if (!input.checked) return;
      const kind = String(input.dataset && input.dataset.packetKind || "");
      const id = String(input.dataset && input.dataset.packetId || "");
      if (!id) return;
      if (kind === "card") cards.push(id);
      else if (kind === "checklist") checklists.push(id);
      else if (kind === "note") notePaths.push(id);
      else if (kind === "manual") manualIds.push(id);
    });
    if (!cards.length && !checklists.length && !notePaths.length && !manualIds.length) {
      setError("field-packet-error", "Choose at least one card, checklist, note or manual.");
      return;
    }
    const manualLinesValue = Number(byId("field-packet-manual-lines") ? byId("field-packet-manual-lines").value : 25);
    const manualLines = Number.isFinite(manualLinesValue) ? Math.max(1, Math.min(80, Math.round(manualLinesValue))) : 25;
    const title = byId("field-packet-title") ? byId("field-packet-title").value.trim() : "";
    const body = {
      cards,
      checklists,
      note_paths: notePaths,
      manual_ids: manualIds,
      manual_lines: manualLines
    };
    if (title) body.title = title;
    const button = byId("field-packet-build");
    setBusy(button, true, "Building…", "Build packet");
    setText("field-packet-note", "Building the local packet…");
    try {
      const data = await request("/api/field-mode/packet", { method: "POST", body, timeout: 60000 });
      state.fieldPacket = data && typeof data === "object" ? data : null;
      const rendered = renderFieldPacketPrintArea(state.fieldPacket);
      const printBtn = byId("field-packet-print");
      const downloadBtn = byId("field-packet-download");
      if (printBtn) printBtn.disabled = !rendered;
      if (downloadBtn) downloadBtn.disabled = !(state.fieldPacket && state.fieldPacket.html);
      const counts = state.fieldPacket && state.fieldPacket.counts ? state.fieldPacket.counts : {};
      setText("field-packet-note", "Packet ready: " + String(counts.sections || 0) + " section" + (Number(counts.sections) === 1 ? "" : "s") + " · " + String(counts.cards || 0) + " cards, " + String(counts.checklists || 0) + " checklists, " + String(counts.notes || 0) + " notes, " + String(counts.manuals || 0) + " manuals. Print or download it.");
    } catch (error) {
      state.fieldPacket = null;
      setText("field-packet-note", "");
      setError("field-packet-error", friendlyApiError(error, "The field packet could not be built."));
    } finally {
      setBusy(button, false, "Building…", "Build packet");
    }
  };

  const printFieldPacket = () => {
    if (!state.fieldPacket || !renderFieldPacketPrintArea(state.fieldPacket)) {
      setError("field-packet-error", "Build a packet before printing.");
      return;
    }
    if (typeof window.print === "function") {
      try {
        window.print();
        return;
      } catch (ignored) { /* fall through */ }
    }
    setText("field-packet-note", "The print dialog is not available in this browser. The packet is ready in the print area.");
  };

  const downloadFieldPacket = () => {
    const packet = state.fieldPacket;
    if (!packet || !packet.html) {
      setError("field-packet-error", "Build a packet before downloading.");
      return;
    }
    const base = String(packet.title || "offgrid-field-packet").replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^-+|-+$/g, "") || "offgrid-field-packet";
    if (downloadTextFile(base + ".html", String(packet.html), "text/html")) {
      setText("field-packet-note", "Field packet downloaded as " + base + ".html.");
    }
  };

  const setFieldVoiceStatus = (speech) => {
    const voice = byId("field-voice-status");
    if (!voice) return;
    voice.textContent = speech && typeof speech === "object" && speech.available ? "Local engine default" : "Not available";
  };

  const applyFieldAudioSettings = () => {
    const view = byId("view-field");
    if (view && view.classList) view.classList.toggle("field-large-text", Boolean(state.fieldLargeText));
    const rate = byId("field-audio-rate");
    if (rate) rate.value = String(Number(state.fieldAudioRate) || 1);
    const large = byId("field-large-text");
    if (large) large.checked = Boolean(state.fieldLargeText);
    const info = state.fieldMode || {};
    const speech = info.speech && typeof info.speech === "object" ? info.speech : {};
    setFieldVoiceStatus(speech);
  };

  const renderFieldSelection = () => {
    const info = state.fieldMode || {};
    const cards = Array.isArray(info.cards) ? info.cards : [];
    const checklists = Array.isArray(info.checklists) ? info.checklists : [];
    if (state.fieldCardId) {
      const card = cards.find((item) => String(item.id) === state.fieldCardId);
      if (card) {
        state.fieldChecklistId = "";
        showFieldDetail("card", card);
        return;
      }
      state.fieldCardId = "";
    }
    if (state.fieldChecklistId) {
      const checklist = checklists.find((item) => String(item.id) === state.fieldChecklistId);
      if (checklist) {
        showFieldDetail("checklist", checklist);
        return;
      }
      state.fieldChecklistId = "";
    }
    showFieldDetail("", null);
  };

  const renderFieldMode = (data) => {
    const info = data || {};
    state.fieldMode = info;
    setText("field-disclaimer", String(info.disclaimer || "Offline field guidance only. Call local emergency services first when needed."));
    const speech = info.speech && typeof info.speech === "object" ? info.speech : {};
    setText(
      "field-speech-status",
      (speech.available
        ? "Local speech is ready" + (speech.backend ? " (" + String(speech.backend) + ")" : "") + ". No cloud voice is used."
        : "Local speech is not configured. Text still works; no cloud voice is used.") +
        " Voice commands are typed; no microphone or cloud voice is used."
    );
    applyFieldAudioSettings();
    const banner = byId("field-power-banner");
    const power = info.power && typeof info.power === "object" ? info.power : {};
    if (banner) {
      banner.hidden = !power.heavy_jobs_paused;
      if (power.heavy_jobs_paused) {
        const detail = fieldPowerText(power);
        banner.textContent = "Heavy model work is paused to protect this computer." + (detail ? " " + detail : "");
      } else {
        banner.textContent = "";
      }
    }
    const cards = Array.isArray(info.cards) ? info.cards : [];
    const grid = byId("field-cards");
    if (grid) {
      clearNode(grid);
      if (!cards.length) grid.appendChild(make("p", { className: "empty-note", text: "No emergency cards were returned." }));
      cards.forEach((card) => {
        const id = String(card.id || "");
        const stepCount = Array.isArray(card.steps) ? card.steps.length : Number(card.step_count || 0);
        const warningCount = Array.isArray(card.do_not) ? card.do_not.length : Number(card.do_not_count || 0);
        const button = make("button", {
          type: "button",
          className: "field-card-button",
          "aria-pressed": !state.fieldChecklistId && state.fieldCardId === id ? "true" : "false",
          dataset: { cardId: id },
          on: { click: () => openFieldCard(id, false) }
        }, [
          make("strong", { text: String(card.title || id) }),
          make("span", { text: String(card.intro || "") }),
          make("span", { text: stepCount + " steps · " + warningCount + " warnings" })
        ]);
        grid.appendChild(button);
      });
    }
    const checklists = Array.isArray(info.checklists) ? info.checklists : [];
    if (state.fieldCardId && !cards.some((card) => String(card.id) === state.fieldCardId)) state.fieldCardId = "";
    if (state.fieldChecklistId && !checklists.some((item) => String(item.id) === state.fieldChecklistId)) state.fieldChecklistId = "";
    renderFieldChecklists(info);
    renderFieldSelection();
    syncFieldSelectionControls();
    renderFieldPrintOptions(info);
    renderFieldPrintArea();
    renderFieldPacketOptions(info, state.fieldPacketLibrary || null);
    state.fieldPacket = null;
    const packetPrint = byId("field-packet-print");
    const packetDownload = byId("field-packet-download");
    if (packetPrint) packetPrint.disabled = true;
    if (packetDownload) packetDownload.disabled = true;
  };

  const loadFieldMode = async () => {
    setError("field-error", "");
    try {
      const data = await request("/api/field-mode", { timeout: 30000 });
      renderFieldMode(data);
    } catch (error) {
      setFieldVoiceStatus(null);
      throw error;
    }
  };

  const requestFieldSpeech = async (payload, autoPlay) => {
    if (autoPlay) fieldStopAudio();
    const audioToken = Number(state.fieldAudioToken || 0);
    const speechToken = Number(state.fieldSpeechToken || 0);
    const data = await request("/api/field-mode/speech", { method: "POST", body: payload, timeout: 120000 });
    if (audioToken !== Number(state.fieldAudioToken || 0) || speechToken !== Number(state.fieldSpeechToken || 0)) {
      return data;
    }
    const segments = Array.isArray(data.segments) ? data.segments.filter((segment) => segment && segment.audio_base64) : [];
    if (data.ok && data.available && segments.length) {
      if (autoPlay) {
        setText("field-speech-note", "Playing with local speech…");
        playFieldAudioSegments(segments);
      } else {
        setText("field-speech-note", "Local speech is ready.");
      }
    } else if (data.ok && data.available && data.audio_base64) {
      if (autoPlay) {
        setText("field-speech-note", "Playing with local speech…");
        playFieldAudio(data.audio_base64, data.mime);
      } else {
        setText("field-speech-note", "Local speech is ready.");
      }
    } else {
      fieldStopAudio();
      setText(
        "field-speech-note",
        String(data.detail || data.reason || (data.available === false ? "Local speech is not available. The card text is shown above." : "Local speech returned no audio."))
      );
    }
    return data;
  };

  const openFieldCard = async (cardId, speak) => {
    const info = state.fieldMode || {};
    const cards = Array.isArray(info.cards) ? info.cards : [];
    const card = cards.find((item) => String(item.id) === String(cardId));
    if (!card) {
      setError("field-error", "That emergency card was not found.");
      return;
    }
    state.fieldCardId = String(cardId);
    state.fieldChecklistId = "";
    showFieldDetail("card", card);
    syncFieldSelectionControls();
    setText("field-speech-note", speak ? "Preparing local speech…" : "");
    setError("field-error", "");
    if (!speak) return;
    try {
      await requestFieldSpeech({ card_id: state.fieldCardId }, true);
    } catch (error) {
      setError("field-error", friendlyApiError(error, "Local speech could not be prepared."));
    }
  };

  const openFieldChecklist = async (checklistId, speak) => {
    const info = state.fieldMode || {};
    const checklists = Array.isArray(info.checklists) ? info.checklists : [];
    const key = String(checklistId || "");
    const item = checklists.find((entry) => String(entry.id) === key);
    if (!item) {
      setError("field-error", "That checklist was not found.");
      return;
    }
    state.fieldChecklistId = key;
    state.fieldCardId = "";
    showFieldDetail("checklist", item);
    syncFieldSelectionControls();
    setText("field-speech-note", speak ? "Preparing local speech…" : "");
    setError("field-error", "");
    const row = byId("field-checklist-" + key);
    if (row && typeof row.scrollIntoView === "function") {
      try { row.scrollIntoView({ behavior: "smooth", block: "nearest" }); } catch (ignored) { /* ignore */ }
    }
    if (!speak) return;
    try {
      await requestFieldSpeech({ checklist_id: key }, true);
    } catch (error) {
      setError("field-error", friendlyApiError(error, "Local speech could not be prepared."));
    }
  };

  const readCurrentFieldItem = async () => {
    if (state.fieldChecklistId) {
      await openFieldChecklist(state.fieldChecklistId, true);
      return;
    }
    if (state.fieldCardId) {
      await openFieldCard(state.fieldCardId, true);
      return;
    }
    setError("field-error", "Choose an emergency card or checklist first.");
  };

  const handleFieldCommand = async (event) => {
    event.preventDefault();
    setError("field-error", "");
    setText("field-command-note", "");
    const input = byId("field-command-input");
    const text = input ? input.value.trim() : "";
    if (!text) {
      setError("field-error", "Type a command first.");
      return;
    }
    const form = byId("field-command-form");
    const submit = form ? form.querySelector("button[type=submit]") : null;
    setBusy(submit, true, "Running…", "Run command");
    try {
      const data = await request("/api/field-mode/voice", { method: "POST", body: { text }, timeout: 30000 });
      const intent = String(data.intent || "unknown");
      const target = String(data.target || "");
      const sequence = fieldSequence();
      const ids = sequence.filter((item) => item.kind === "card").map((item) => item.id);
      const currentKey = state.fieldChecklistId
        ? "checklist:" + state.fieldChecklistId
        : state.fieldCardId ? "card:" + state.fieldCardId : "";
      const currentIndex = sequence.findIndex((item) => item.kind + ":" + item.id === currentKey);
      let note = "";
      if (intent === "stop") {
        fieldStopAudio();
        note = "Audio stopped.";
      } else if (intent === "next" || intent === "previous") {
        if (!sequence.length) throw new Error("No field cards or checklists are loaded.");
        let nextIndex = currentIndex;
        if (intent === "next") nextIndex = currentIndex < 0 ? 0 : (currentIndex + 1) % sequence.length;
        else nextIndex = currentIndex < 0 ? sequence.length - 1 : (currentIndex - 1 + sequence.length) % sequence.length;
        const item = sequence[nextIndex];
        if (item.kind === "card") await openFieldCard(item.id, true);
        else await openFieldChecklist(item.id, true);
        note = "Opened " + item.title + ".";
      } else if (intent === "repeat") {
        const item = currentIndex >= 0 ? sequence[currentIndex] : sequence[0];
        if (!item) throw new Error("No field cards or checklists are loaded.");
        if (item.kind === "card") await openFieldCard(item.id, true);
        else await openFieldChecklist(item.id, true);
        note = "Repeating " + (item.kind === "checklist" ? "the current checklist." : "the current emergency card.");
      } else if (intent === "emergency") {
        const id = ids.includes("first_aid") ? "first_aid" : ids[0];
        if (id) {
          await openFieldCard(id, true);
          note = "Opened first aid. Choose water, fire or power if needed.";
        }
      } else if (ids.includes(target || intent)) {
        await openFieldCard(target || intent, true);
        note = "Opened " + String(intent).replace(/_/g, " ") + ".";
      } else {
        note = "Unknown command. Try next, previous, repeat, stop, emergency, first aid, water, fire or power.";
      }
      setText("field-command-note", note);
      if (input && data.known) input.value = "";
    } catch (error) {
      setText("field-command-note", "");
      setError("field-error", friendlyApiError(error, "The field command could not run."));
    } finally {
      setBusy(submit, false, "Running…", "Run command");
    }
  };

  const bindField = () => {
    const refresh = byId("field-refresh");
    if (refresh) refresh.addEventListener("click", () => loadFieldMode().catch((error) => setError("field-error", friendlyApiError(error, "Field mode could not load."))));
    const commandForm = byId("field-command-form");
    if (commandForm) commandForm.addEventListener("submit", handleFieldCommand);
    const readAloud = byId("field-read-aloud");
    if (readAloud) readAloud.addEventListener("click", () => {
      readCurrentFieldItem().catch((error) => setError("field-error", friendlyApiError(error, "Local speech could not be prepared.")));
    });
    const stopAudio = byId("field-stop-audio");
    if (stopAudio) stopAudio.addEventListener("click", () => {
      fieldStopAudio();
      setText("field-speech-note", "Audio stopped.");
    });
    const rate = byId("field-audio-rate");
    if (rate) rate.addEventListener("change", () => {
      const value = Number(rate.value);
      state.fieldAudioRate = Number.isFinite(value) && value > 0 ? value : 1;
      if (state.fieldAudio) {
        try { state.fieldAudio.playbackRate = state.fieldAudioRate; } catch (ignored) { /* ignore */ }
      }
      setText("field-speech-note", "Read-aloud speed set to " + formatNumber(state.fieldAudioRate, 1) + "×.");
    });
    const large = byId("field-large-text");
    if (large) large.addEventListener("change", () => {
      state.fieldLargeText = Boolean(large.checked);
      applyFieldAudioSettings();
      setText("field-speech-note", state.fieldLargeText ? "Large text is on." : "Large text is off.");
    });
    const printTop = byId("field-print");
    if (printTop) printTop.addEventListener("click", printSelectedField);
    const printBtn = byId("field-print-btn");
    if (printBtn) printBtn.addEventListener("click", printSelectedField);
    const packetPanel = byId("field-packet-panel");
    if (packetPanel) packetPanel.addEventListener("toggle", () => {
      if (!state.fieldPacketLibrary) loadFieldPacketLibrary();
    });
    const packetBuild = byId("field-packet-build");
    if (packetBuild) packetBuild.addEventListener("click", buildFieldPacket);
    const packetPrint = byId("field-packet-print");
    if (packetPrint) packetPrint.addEventListener("click", printFieldPacket);
    const packetDownload = byId("field-packet-download");
    if (packetDownload) packetDownload.addEventListener("click", downloadFieldPacket);
  };

  /* ---------------------------------------------------------------- */
  /* Hub                                                             */
  /* ---------------------------------------------------------------- */

  const renderListEmpty = (container, message) => {
    container.appendChild(make("p", { className: "empty-note", text: message }));
  };

  const hubGuardEventLabel = (event) => {
    if (typeof event === "string") return event;
    const value = event && typeof event === "object" ? event : {};
    return [value.kind || "event", value.reason || value.detail || "", value.at || value.time ? formatTime(value.at || value.time) : ""].filter(Boolean).join(" · ");
  };

  const hubDeviceActivity = (device) => {
    const stamp = device && (device.last_seen_at || device.last_active_at || device.seen_at || device.last_seen);
    if (!stamp) return "no activity recorded";
    const date = new Date(typeof stamp === "number" ? stamp * 1000 : stamp);
    if (Number.isNaN(date.getTime())) return "last active " + formatTime(stamp);
    const days = Math.floor((Date.now() - date.getTime()) / 86400000);
    if (days >= 7) return "last active " + formatTime(stamp) + " · not seen for " + days + " days";
    return "last active " + formatTime(stamp);
  };

  const renderHubGuardEvents = () => {
    const eventsBox = byId("hub-guard-events");
    // The hub overview returns at most 20 events; cap legacy payloads too.
    const events = (Array.isArray(state.hubGuardEvents) ? state.hubGuardEvents : []).slice(0, 20);
    const filter = String(state.hubGuardFilter || "").trim().toLowerCase();
    const labels = events.map((event) => String(hubGuardEventLabel(event)));
    const filtered = filter ? labels.filter((label) => label.toLowerCase().includes(filter)) : labels;
    setText("hub-guard-filter-note", events.length ? (filter ? filtered.length + " of " + events.length + " guard events shown." : events.length + " guard events.") : "");
    if (!eventsBox) return;
    clearNode(eventsBox);
    if (!events.length) {
      eventsBox.appendChild(make("li", { text: "No pause, resume or unavailable events have been recorded." }));
      return;
    }
    if (!filtered.length) {
      eventsBox.appendChild(make("li", { text: "No guard events match this filter." }));
      return;
    }
    filtered.forEach((label) => eventsBox.appendChild(make("li", { text: String(label) })));
  };

  const renderHub = (data) => {
    const hub = data || {};
    const studioUrl = hub.studio_url || hub.studio || "";
    setText("hub-studio-line", studioUrl ? "Local Studio: " + studioUrl : "Local hub state for this workspace.");
    const peersBox = byId("hub-peers");
    if (peersBox) {
      clearNode(peersBox);
      const fleet = hub.fleet || {};
      const peers = Array.isArray(fleet.peers) ? fleet.peers : Array.isArray(hub.peers) ? hub.peers : [];
      if (!peers.length) renderListEmpty(peersBox, "No LAN peers are registered.");
      peers.forEach((peer) => {
        const name = String(peer.name || peer.id || "peer");
        const hasMac = Boolean(peer.mac || peer.can_wake || peer.wake_available);
        const actions = [];
        if (hasMac) {
          actions.push(make("button", {
            type: "button",
            className: "button small secondary",
            text: "Wake",
            on: { click: () => wakePeer(name, peer) }
          }));
        }
        peersBox.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: name }),
              make("span", { className: "item-detail", text: [peer.url || "", peer.mac ? "MAC " + peer.mac : "", peer.awake !== undefined ? (peer.awake ? "awake" : "sleeping") : peer.reachable !== undefined ? (peer.reachable ? "reachable" : "unreachable") : ""].filter(Boolean).join(" · ") })
            ]),
            actions.length ? make("div", { className: "item-actions" }, actions) : null
          ])
        );
      });
    }
    const devicesBox = byId("hub-devices");
    if (devicesBox) {
      clearNode(devicesBox);
      const devices = (Array.isArray(hub.devices) ? hub.devices.slice() : []).sort((a, b) => {
        const aTime = new Date((a && (a.last_seen_at || a.updated_at || a.created_at)) || 0).getTime() || 0;
        const bTime = new Date((b && (b.last_seen_at || b.updated_at || b.created_at)) || 0).getTime() || 0;
        return bTime - aTime;
      });
      if (!devices.length) renderListEmpty(devicesBox, "No paired devices yet.");
      devices.forEach((device) => {
        const id = String(device.id || "");
        devicesBox.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(device.label || device.name || "Device") }),
              make("span", { className: "item-detail", text: [device.created_at ? "paired " + formatTime(device.created_at) : "", hubDeviceActivity(device)].filter(Boolean).join(" · ") || id })
            ]),
            make("div", { className: "item-actions" }, [
              make("button", {
                type: "button",
                className: "button small danger",
                text: "Revoke",
                on: { click: () => revokeDevice(id, device) }
              })
            ])
          ])
        );
      });
    }
    const revokeAll = byId("hub-revoke-all");
    if (revokeAll) revokeAll.disabled = !(Array.isArray(hub.devices) && hub.devices.length);
    const guard = hub.guard || {};
    const events = Array.isArray(guard.recent) ? guard.recent : Array.isArray(hub.guard_events) ? hub.guard_events : [];
    state.hubGuardEvents = events;
    setText("hub-guard-last", eventText(guard.last_event) || guard.last_line || (events.length ? "" : "No guard events yet."));
    const filterInput = byId("hub-guard-filter");
    if (filterInput && filterInput.value !== state.hubGuardFilter) filterInput.value = state.hubGuardFilter || "";
    renderHubGuardEvents();
    const wall = hub.wall || {};
    const wallBits = [];
    if (wall.locked !== undefined) wallBits.push(wall.locked ? "Wall lock active" : "Wall unlocked");
    if (wall.pin_set !== undefined) wallBits.push(wall.pin_set ? "PIN set" : "No PIN set");
    setText("hub-wall-line", wallBits.join(" · "));
  };

  const loadHub = async () => {
    setError("hub-error", "");
    const data = await request("/api/hub");
    renderHub(data);
  };

  const wakePeer = async (name) => {
    setError("hub-error", "");
    try {
      const result = await request("/api/hub/fleet-wake", { method: "POST", body: { name }, timeout: 30000 });
      toast(result.ok === false ? (result.error || "Wake packet failed.") : "Wake packet sent to " + name + ".");
      await loadHub();
    } catch (error) {
      setError("hub-error", friendlyApiError(error, "The peer could not be woken."));
    }
  };

  const revokeDevice = async (id, device) => {
    if (!id) return;
    if (!window.confirm("Revoke paired device “" + String((device && device.label) || id) + "”? Other sessions stay signed in.")) return;
    setError("hub-error", "");
    try {
      await request("/api/hub/revoke", { method: "POST", body: { id } });
      toast("Device revoked.");
      await loadHub();
    } catch (error) {
      setError("hub-error", friendlyApiError(error, "That device could not be revoked."));
    }
  };

  const bindHub = () => {
    const refresh = byId("hub-refresh");
    if (refresh) refresh.addEventListener("click", () => loadHub().catch((error) => setError("hub-error", friendlyApiError(error, "Hub status could not load."))));
    const guardFilter = byId("hub-guard-filter");
    if (guardFilter) {
      const applyFilter = () => {
        state.hubGuardFilter = String(guardFilter.value || "");
        renderHubGuardEvents();
      };
      guardFilter.addEventListener("input", applyFilter);
      guardFilter.addEventListener("change", applyFilter);
    }
    const pairForm = byId("hub-pair-form");
    if (pairForm) pairForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("hub-error", "");
      const labelInput = byId("hub-pair-label");
      const label = labelInput ? labelInput.value.trim() : "";
      const button = pairForm.querySelector("button[type=submit]");
      setBusy(button, true, "Creating…", "Create pairing code");
      try {
        const data = await request("/api/hub/pair", { method: "POST", body: { label }, timeout: 30000 });
        const code = data.code || (data.pairing && data.pairing.code) || "";
        const result = byId("hub-pair-result");
        setText("hub-pair-code", code || "No code returned");
        let expiry = "Works once.";
        if (data.expires_at) expiry = "Expires " + formatTime(data.expires_at) + ".";
        else if (data.expires_in) expiry = "Expires in " + Math.round(Number(data.expires_in) / 60) + " minutes.";
        setText("hub-pair-expiry", expiry);
        if (result) result.hidden = false;
        if (labelInput) labelInput.value = "";
        await loadHub();
      } catch (error) {
        setError("hub-error", friendlyApiError(error, "A pairing code could not be created."));
      } finally {
        setBusy(button, false, "Creating…", "Create pairing code");
      }
    });
    const revokeAll = byId("hub-revoke-all");
    if (revokeAll) revokeAll.addEventListener("click", async () => {
      if (!window.confirm("Revoke all paired devices? They will all need new pairing codes, but owner sign-in stays.")) return;
      setError("hub-error", "");
      try {
        await request("/api/hub/revoke-all", { method: "POST", body: {} });
        toast("All paired devices revoked.");
        await loadHub();
      } catch (error) {
        setError("hub-error", friendlyApiError(error, "Paired devices could not be revoked."));
      }
    });
  };

  /* ---------------------------------------------------------------- */
  /* Security and drones                                             */
  /* ---------------------------------------------------------------- */

  const renderSecurity = (data) => {
    const payload = data || {};
    state.securityData = payload;
    const review = payload.status || payload.review || payload;
    const checks = Array.isArray(review.checks) ? review.checks : [];
    const checklist = Array.isArray(payload.checklist) ? payload.checklist : Array.isArray(review.checklist) ? review.checklist : [];
    const events = Array.isArray(payload.events) ? payload.events : Array.isArray(review.events) ? review.events : [];
    const overall = review.overall || (checks.some((item) => item.status === "fail") ? "fail" : checks.some((item) => item.status === "warn") ? "warn" : "ok");
    setText("security-overall", "Local posture: " + String(overall).toUpperCase() + (review.summary ? " · " + review.summary : ""));
    const checksBox = byId("security-checks");
    if (checksBox) {
      clearNode(checksBox);
      if (!checks.length) renderListEmpty(checksBox, "No checks were returned.");
      checks.forEach((item) => {
        checksBox.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(item.title || item.id || "Check") }),
              make("span", { className: "item-detail", text: [item.detail || "", item.hint ? "Hint: " + item.hint : ""].filter(Boolean).join(" · ") })
            ]),
            make("span", { className: "badge " + String(item.status || "info"), text: String(item.status || "info") })
          ])
        );
      });
    }
    const checklistBox = byId("security-checklist");
    if (checklistBox) {
      clearNode(checklistBox);
      if (!checklist.length) checklistBox.appendChild(make("li", { text: "No action items." }));
      checklist.forEach((item) => {
        const label = typeof item === "string" ? item : [item.done ? "Done:" : "To do:", item.title || item.label || item.text || ""][0] + " " + (item.detail || "");
        checklistBox.appendChild(make("li", { text: String(label).trim() }));
      });
    }
    const eventsBox = byId("security-events");
    if (eventsBox) {
      clearNode(eventsBox);
      if (!events.length) eventsBox.appendChild(make("li", { text: "No incident notes yet." }));
      events.forEach((event) => {
        const id = event.id || "";
        const line = make("li", {}, [
          "[" + String(event.severity || "info").toUpperCase() + "] " + String(event.title || event.kind || "Event") +
            (event.detail ? " — " + String(event.detail) : "") +
            (event.created_at || event.at ? " · " + formatTime(event.created_at || event.at) : "") +
            (event.acknowledged ? " · acknowledged" : "")
        ]);
        if (id && !event.acknowledged) {
          line.appendChild(make("button", {
            type: "button",
            className: "button small secondary list-action",
            text: "Acknowledge",
            on: { click: () => acknowledgeSecurity(id) }
          }));
        }
        eventsBox.appendChild(line);
      });
    }
    renderSecurityActions(payload);
  };

  const securityActionButton = (label, handler, kind) => make("button", {
    type: "button",
    className: "button small " + (kind || "secondary"),
    text: label,
    on: { click: handler }
  });

  const renderSecurityActions = (payload) => {
    const actionsBox = byId("security-actions");
    setText("security-actions-note", String((payload && payload.actions_error) || ""));
    if (actionsBox) {
      clearNode(actionsBox);
      const actions = Array.isArray(payload && payload.actions) ? payload.actions : [];
      if (!actions.length) actionsBox.appendChild(make("p", { className: "empty-note", text: "No guided security actions were returned." }));
      actions.forEach((action) => {
        const id = String(action.id || "");
        const title = String(action.title || id || "Security action");
        const why = String(action.why || "");
        const summary = String(action.summary || "");
        const reason = String(action.reason || "");
        const hint = String(action.hint || "");
        const available = Boolean(action.available) && action.apply_supported !== false;
        const details = [summary, reason, hint].filter(Boolean);
        const main = make("div", { className: "item-main" }, [
          make("strong", { text: title }),
          why ? make("p", { className: "action-detail", text: why }) : null,
          details.length ? make("p", { className: "action-detail", text: details.join(" · ") }) : null
        ]);
        if (Array.isArray(action.changes) && action.changes.length) {
          main.appendChild(make("p", { className: "action-detail", text: "Before → after permission details" }));
          const list = make("ul", { className: "action-steps" });
          action.changes.slice(0, 6).forEach((change) => {
            list.appendChild(make("li", { text: String(change.path || "path") + ": before " + String(change.from || "?") + " → after " + String(change.to || "?") }));
          });
          main.appendChild(list);
        }
        if (Array.isArray(action.steps) && action.steps.length) {
          const list = make("ol", { className: "action-steps" });
          action.steps.slice(0, 8).forEach((step) => list.appendChild(make("li", { text: String(step) })));
          main.appendChild(list);
        }
        const row = make("div", { className: "item-actions" });
        if (id === "revoke_paired_device" && available) {
          const targets = Array.isArray(action.targets) ? action.targets : [];
          if (targets.length) {
            const targetWrap = make("div", { className: "mini-actions" });
            targets.slice(0, 8).forEach((target) => {
              const label = String(target.label || target.id || "Device");
              targetWrap.appendChild(make("div", { className: "target-row" }, [
                make("span", { text: label + " · " + String(target.id || "") + (target.stale ? " · not seen recently" : "") }),
                securityActionButton("Revoke", () => applySecurityAction(id, { device_id: String(target.id || "") }, "Revoke paired device “" + label + "”?"), "danger")
              ]));
            });
            main.appendChild(targetWrap);
          }
          const staleIds = Array.isArray(action.stale_ids) ? action.stale_ids : [];
          if (staleIds.length) row.appendChild(securityActionButton("Revoke " + staleIds.length + " stale device(s)", () => applySecurityAction(id, { stale: true }, "Revoke " + staleIds.length + " stale paired device(s)?"), "danger"));
          if (targets.length) row.appendChild(securityActionButton("Revoke all paired devices", () => applySecurityAction(id, { all: true }, "Revoke every paired hub device? Every device will need a new pairing code."), "danger"));
        } else if (id === "tighten_permissions" && available) {
          row.appendChild(securityActionButton("Tighten permissions", () => applySecurityAction(id, null, "Change private OffGrid file permissions to owner-only?")));
        } else if (available) {
          row.appendChild(securityActionButton(id === "verify_runtime" ? "Verify files" : "Apply", () => applySecurityAction(id, null, "Apply: " + title + "?")));
        }
        const card = make("article", { className: "list-item", dataset: { actionId: id } }, [main]);
        if (row.childNodes.length) card.appendChild(row);
        actionsBox.appendChild(card);
      });
    }
    const undoBox = byId("security-undos");
    if (undoBox) {
      clearNode(undoBox);
      const undos = Array.isArray(payload && payload.pending_undos) ? payload.pending_undos : [];
      if (!undos.length) undoBox.appendChild(make("p", { className: "empty-note", text: "No security actions can be undone right now." }));
      undos.forEach((entry) => {
        const undoId = String(entry.undo_id || entry.id || "");
        undoBox.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(entry.action || "Security action") }),
              make("span", { className: "item-detail", text: [String(entry.summary || ""), entry.created_at ? formatTime(entry.created_at) : ""].filter(Boolean).join(" · ") })
            ]),
            make("div", { className: "item-actions" }, [
              undoId ? securityActionButton("Undo", () => undoSecurityAction(undoId, entry), "secondary") : null
            ])
          ])
        );
      });
    }
    const logBox = byId("security-action-log");
    if (logBox) {
      clearNode(logBox);
      const log = Array.isArray(payload && payload.action_log) ? payload.action_log : [];
      if (!log.length) logBox.appendChild(make("li", { text: "No security actions recorded yet." }));
      log.slice(-10).forEach((entry) => {
        logBox.appendChild(make("li", { text: [entry.at ? formatTime(entry.at) : "", String(entry.event || "event"), String(entry.action || ""), entry.ok ? "ok" : "failed", String(entry.summary || "")].filter(Boolean).join(" · ") }));
      });
    }
  };

  const exportSecurityReport = () => {
    const payload = state.securityData || {};
    const review = payload.status || payload.review || payload;
    const checks = Array.isArray(review.checks) ? review.checks : [];
    const checklist = Array.isArray(payload.checklist) ? payload.checklist : [];
    const lines = ["# OffGrid security report", "", "Generated: " + formatTime(new Date()), "", "Local posture: " + String(review.overall || "unknown").toUpperCase()];
    if (review.summary) lines.push(String(review.summary));
    lines.push("", "Local checks only. Nothing was uploaded or sent to the network.", "", "## Checks", "");
    if (!checks.length) lines.push("- No checks were returned.");
    checks.forEach((item) => lines.push("- [" + String(item.status || "info").toUpperCase() + "] " + String(item.title || item.id || "Check") + (item.detail ? " — " + String(item.detail) : "")));
    lines.push("", "## Action checklist", "");
    if (!checklist.length) lines.push("- No action items.");
    checklist.forEach((item) => lines.push("- " + (typeof item === "string" ? item : String(item.text || item.title || item.label || ""))));
    lines.push("", "## Guided actions before and after", "");
    const actions = Array.isArray(payload.actions) ? payload.actions : [];
    let changeLines = 0;
    actions.forEach((action) => {
      const changes = Array.isArray(action.changes) ? action.changes : [];
      changes.forEach((change) => {
        lines.push("- " + String(action.title || action.id || "Action") + " · " + String(change.path || "path") + ": before " + String(change.from || "?") + " → after " + String(change.to || "?"));
        changeLines += 1;
      });
    });
    if (!changeLines) lines.push("- No guided permission changes were listed.");
    lines.push("", "## Pending undos", "");
    const undos = Array.isArray(payload.pending_undos) ? payload.pending_undos : [];
    if (!undos.length) lines.push("- None.");
    undos.forEach((entry) => lines.push("- " + String(entry.action || "Action") + (entry.summary ? ": " + String(entry.summary) : "") + (entry.created_at ? " · " + formatTime(entry.created_at) : "")));
    lines.push("", "## Action log", "");
    const log = Array.isArray(payload.action_log) ? payload.action_log : [];
    if (!log.length) lines.push("- No security actions recorded yet.");
    log.slice(-20).forEach((entry) => lines.push("- " + [entry.at ? formatTime(entry.at) : "", String(entry.event || "event"), String(entry.action || ""), entry.ok ? "ok" : "failed", String(entry.summary || "")].filter(Boolean).join(" · ")));
    lines.push("", "This report is a local self-check, not a guarantee of safety.", "");
    if (downloadTextFile("offgrid-security-report-" + dateStamp() + ".md", lines.join("\n"), "text/markdown")) {
      toast("Security report exported.");
    }
  };

  const applySecurityAction = async (actionId, options, confirmText) => {
    if (!window.confirm(confirmText || "Apply this security action?")) return;
    setError("security-error", "");
    setText("security-actions-note", "Applying security action…");
    const body = { action_id: actionId, confirm: true };
    if (options && typeof options === "object") body.options = options;
    try {
      const data = await request("/api/security/actions/apply", { method: "POST", body, timeout: 60000 });
      toast(String(data.detail || "Security action applied."));
      await loadSecurity();
    } catch (error) {
      setText("security-actions-note", "");
      setError("security-error", friendlyApiError(error, "The security action could not be applied."));
    }
  };

  const undoSecurityAction = async (undoId, entry) => {
    if (!undoId) return;
    if (!window.confirm("Undo this security action? " + String((entry && entry.summary) || undoId))) return;
    setError("security-error", "");
    try {
      const data = await request("/api/security/actions/undo", { method: "POST", body: { undo_id: undoId, confirm: true }, timeout: 60000 });
      toast(String(data.detail || "Security action undone."));
      await loadSecurity();
    } catch (error) {
      setError("security-error", friendlyApiError(error, "The security action could not be undone."));
    }
  };

  const runSafetyEval = async () => {
    const button = byId("security-run-safety-eval");
    const box = byId("security-safety-result");
    setError("security-error", "");
    setBusy(button, true, "Running…", "Run safety checks");
    try {
      const data = await request("/api/security/safety-eval", { method: "POST", body: {}, timeout: 120000 });
      if (box) {
        clearNode(box);
        box.hidden = false;
        const passed = Number(data.passed || 0);
        const total = Number(data.total || 0);
        box.appendChild(make("strong", { text: "Safety checks: " + passed + " of " + total + " passed" }));
        const cases = Array.isArray(data.cases) ? data.cases : [];
        const failed = cases.filter((item) => {
          if (!item) return false;
          if (item.passed === true || item.ok === true) return false;
          const status = String(item.status || "").toLowerCase();
          return !(status === "pass" || status === "passed" || status === "ok");
        });
        if (failed.length) {
          const list = make("ul");
          failed.slice(0, 8).forEach((item) => list.appendChild(make("li", { text: String(item.title || item.id || "Case") + (item.detail ? ": " + String(item.detail) : "") })));
          box.appendChild(list);
        } else {
          box.appendChild(make("p", { text: "No failed cases. These are offline checks, not a guarantee of safety." }));
        }
        if (data.disclaimer) box.appendChild(make("p", { className: "muted small", text: String(data.disclaimer) }));
      }
      toast(data.ok ? "Safety checks passed." : "Safety checks found issues.");
    } catch (error) {
      setError("security-error", friendlyApiError(error, "Safety checks could not run."));
    } finally {
      setBusy(button, false, "Running…", "Run safety checks");
    }
  };

  const loadSecurity = async () => {
    setError("security-error", "");
    const data = await request("/api/security", { timeout: 60000 });
    renderSecurity(data);
  };

  const acknowledgeSecurity = async (id) => {
    setError("security-error", "");
    try {
      await request("/api/security/ack", { method: "POST", body: id ? { id } : {} });
      await loadSecurity();
    } catch (error) {
      setError("security-error", friendlyApiError(error, "The event could not be acknowledged."));
    }
  };

  const renderDrones = (data) => {
    const payload = data || {};
    state.drones = payload;
    const drones = Array.isArray(payload.drones) ? payload.drones : [];
    const missions = Array.isArray(payload.missions) ? payload.missions : [];
    const log = Array.isArray(payload.log) ? payload.log : Array.isArray(payload.mission_log) ? payload.mission_log : [];
    const telemetryMap = payload.telemetry && typeof payload.telemetry === "object" ? payload.telemetry : {};
    const list = byId("drones-list");
    if (list) {
      clearNode(list);
      if (!drones.length) renderListEmpty(list, "No drones yet. Add a simulator drone to plan a practice mission.");
      drones.forEach((drone) => {
        const id = String(drone.id || "");
        const telemetry = (drone.telemetry && typeof drone.telemetry === "object" ? drone.telemetry : telemetryMap[id]) || null;
        const detailParts = [drone.kind || "simulator", drone.endpoint || "local simulator", drone.serial ? "serial " + drone.serial : ""];
        if (telemetry) {
          detailParts.push(
            "battery " + (telemetry.battery_percent !== undefined ? telemetry.battery_percent + "%" : "?") +
            " · GPS " + (telemetry.gps_satellites !== undefined ? telemetry.gps_satellites : "?") +
            " · link " + (telemetry.link_ok === false ? "down" : "ok")
          );
        }
        list.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(drone.name || drone.id || "Drone") }),
              make("span", { className: "item-detail", text: detailParts.filter(Boolean).join(" · ") })
            ]),
            make("div", { className: "item-actions" }, [
              make("button", {
                type: "button",
                className: "button small secondary",
                text: "Telemetry",
                on: { click: () => checkDroneTelemetry(id) }
              }),
              make("button", {
                type: "button",
                className: "button small danger",
                text: "Remove",
                on: { click: () => removeDrone(id, drone) }
              })
            ])
          ])
        );
      });
    }
    const select = byId("mission-drone");
    if (select) {
      const current = select.value;
      clearNode(select);
      drones.forEach((drone) => {
        select.appendChild(make("option", { value: String(drone.id || ""), text: String(drone.name || drone.id || "Drone") }));
      });
      if (current && drones.some((drone) => String(drone.id) === current)) select.value = current;
    }
    const missionsBox = byId("drones-missions");
    if (missionsBox) {
      clearNode(missionsBox);
      if (!missions.length) renderListEmpty(missionsBox, "No missions planned yet.");
      missions.slice().reverse().forEach((mission) => {
        const id = String(mission.id || mission.mission_id || "");
        const summary = [
          "drone " + (mission.drone_id || "?"),
          mission.distance_m !== undefined ? formatNumber(mission.distance_m, 0) + " m" : "",
          mission.estimated_seconds !== undefined ? formatNumber(mission.estimated_seconds, 0) + " s" : "",
          mission.battery_estimate_percent !== undefined ? "battery est. " + formatNumber(mission.battery_estimate_percent, 0) + "%" : "",
          mission.status || "planned"
        ].filter(Boolean).join(" · ");
        missionsBox.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(mission.purpose || "Mission") + " · " + id }),
              make("span", { className: "item-detail", text: summary })
            ]),
            make("div", { className: "item-actions" }, [
              make("button", {
                type: "button",
                className: "button small secondary",
                text: "Preflight",
                on: { click: () => preflightMission(id) }
              }),
              make("button", {
                type: "button",
                className: "button small secondary",
                text: "Simulate",
                on: { click: () => executeMission(id, false) }
              })
            ])
          ])
        );
      });
    }
    const logBox = byId("drones-log");
    if (logBox) {
      clearNode(logBox);
      if (!log.length) logBox.appendChild(make("li", { text: "No drone activity yet." }));
      log.slice(0, 20).forEach((entry) => {
        const line = typeof entry === "string" ? entry : [entry.at || entry.time ? formatTime(entry.at || entry.time) : "", entry.kind || entry.event || "", entry.detail || entry.message || entry.mission_id || ""].filter(Boolean).join(" · ");
        logBox.appendChild(make("li", { text: String(line) }));
      });
    }
  };

  const loadDrones = async () => {
    setError("drone-add-error", "");
    const data = await request("/api/drones", { timeout: 60000 });
    renderDrones(data);
  };

  const telemetryAgeLabel = (stamp) => {
    if (!stamp) return "age unknown";
    const date = new Date(typeof stamp === "number" ? stamp * 1000 : stamp);
    if (Number.isNaN(date.getTime())) return "age unknown";
    const seconds = Math.max(0, Math.floor((Date.now() - date.getTime()) / 1000));
    if (seconds < 60) return "age " + seconds + " s";
    const minutes = Math.floor(seconds / 60);
    if (minutes < 60) return "age " + minutes + " min" + (minutes >= 5 ? " (stale)" : "");
    const hours = Math.floor(minutes / 60);
    if (hours < 48) return "age " + hours + " h (stale)";
    return "age " + Math.floor(hours / 24) + " days (stale)";
  };

  const showTelemetryAge = (data) => {
    const stamp = data && (data.read_at || data.readAt || data.fetched_at || data.at);
    setText("drone-telemetry-age", stamp ? "Snapshot read at " + formatTime(stamp) + " · " + telemetryAgeLabel(stamp) + ". Preflight uses your reviewed values." : "");
  };

  const exportDroneReport = () => {
    const payload = state.drones || {};
    const drones = Array.isArray(payload.drones) ? payload.drones : [];
    const missions = Array.isArray(payload.missions) ? payload.missions : [];
    const log = Array.isArray(payload.log) ? payload.log : Array.isArray(payload.mission_log) ? payload.mission_log : [];
    const lines = [
      "# OffGrid drone mission report",
      "",
      "Generated: " + formatTime(new Date()),
      "",
      "Read-only notice: this page only reads telemetry and plans or simulates missions. It never sends arm, takeoff, mission upload or other flight commands.",
      "",
      "## Drones",
      ""
    ];
    if (!drones.length) lines.push("- No drones saved.");
    drones.forEach((drone) => {
      lines.push("- " + String(drone.name || drone.id || "Drone") + " · " + String(drone.kind || "simulator") + (drone.serial ? " · serial " + String(drone.serial) : "") + (drone.endpoint ? " · endpoint " + String(drone.endpoint) : ""));
    });
    lines.push("", "## Missions", "");
    if (!missions.length) lines.push("- No missions planned.");
    missions.forEach((mission) => {
      lines.push(
        "- " + String(mission.purpose || "Mission") + " · " + String(mission.id || mission.mission_id || "") +
        (mission.drone_id ? " · drone " + String(mission.drone_id) : "") +
        (mission.status ? " · " + String(mission.status) : "") +
        (mission.distance_m !== undefined ? " · " + formatNumber(mission.distance_m, 0) + " m" : "") +
        (mission.estimated_seconds !== undefined ? " · " + formatNumber(mission.estimated_seconds, 0) + " s" : "") +
        (mission.battery_estimate_percent !== undefined ? " · battery est. " + formatNumber(mission.battery_estimate_percent, 0) + "%" : "")
      );
    });
    lines.push("", "## Latest read-only telemetry snapshot", "");
    const telemetryData = state.droneTelemetry;
    if (!telemetryData) {
      lines.push("- No live telemetry has been read in this session.");
    } else {
      const inputs = telemetryData.preflight_inputs && typeof telemetryData.preflight_inputs === "object" ? telemetryData.preflight_inputs : {};
      const stamp = telemetryData.read_at || telemetryData.fetched_at || "";
      if (stamp) lines.push("- Read at: " + formatTime(stamp) + " (" + telemetryAgeLabel(stamp) + ")");
      lines.push("- Battery: " + (inputs.battery_percent !== undefined ? formatNumber(inputs.battery_percent, 1) + "%" : "?") + " · GPS: " + (inputs.gps_satellites !== undefined ? String(inputs.gps_satellites) : "?") + " · Link: " + (inputs.link_ok === false ? "down" : inputs.link_ok === true ? "up" : "?") + " · Home: " + (inputs.home_set === false ? "not set" : inputs.home_set === true ? "set" : "?"));
      const warnings = Array.isArray(telemetryData.warnings) ? telemetryData.warnings : [];
      warnings.forEach((warning) => lines.push("- Warning: " + String(warning)));
    }
    lines.push("", "## Recent activity", "");
    if (!log.length) lines.push("- No drone activity yet.");
    log.slice(0, 20).forEach((entry) => {
      const line = typeof entry === "string" ? entry : [entry.at || entry.time ? formatTime(entry.at || entry.time) : "", entry.kind || entry.event || "", entry.detail || entry.message || entry.mission_id || ""].filter(Boolean).join(" · ");
      lines.push("- " + String(line));
    });
    lines.push("", "Simulation and planning only. Keep a person ready whenever real hardware is used.", "");
    if (downloadTextFile("offgrid-drone-report-" + dateStamp() + ".md", lines.join("\n"), "text/markdown")) {
      toast("Drone mission report exported.");
    }
  };

  const clearDroneTelemetry = () => {
    state.droneTelemetry = null;
    setText("drone-telemetry-age", "");
    ["drone-preflight-battery", "drone-preflight-gps", "drone-preflight-altitude", "drone-preflight-distance"].forEach((id) => {
      const node = byId(id);
      if (node) node.value = "";
    });
    if (byId("drone-preflight-link")) byId("drone-preflight-link").checked = false;
    if (byId("drone-preflight-home")) byId("drone-preflight-home").checked = false;
    const inputs = byId("drone-preflight-inputs");
    if (inputs) inputs.hidden = true;
    const box = byId("drone-telemetry-result");
    if (box) {
      clearNode(box);
      box.hidden = true;
    }
  };

  const readDroneTelemetry = async (event) => {
    event.preventDefault();
    setError("drone-telemetry-error", "");
    clearDroneTelemetry();
    setText("drone-telemetry-note", "Reading a read-only snapshot…");
    const url = byId("drone-telemetry-url") ? byId("drone-telemetry-url").value.trim() : "";
    if (!url) {
      setText("drone-telemetry-note", "");
      setError("drone-telemetry-error", "Enter a private-LAN telemetry address first.");
      return;
    }
    const form = byId("drone-telemetry-read-form");
    const button = form ? form.querySelector("button[type=submit]") : null;
    setBusy(button, true, "Reading…", "Read live telemetry (read-only)");
    try {
      const data = await request("/api/drones/telemetry/read", { method: "POST", body: { url }, timeout: 30000 });
      if (data && typeof data === "object" && !data.read_at) data.read_at = new Date().toISOString();
      state.droneTelemetry = data;
      showTelemetryAge(data);
      const inputs = data.preflight_inputs && typeof data.preflight_inputs === "object" ? data.preflight_inputs : {};
      const inputMap = [
        ["drone-preflight-battery", inputs.battery_percent],
        ["drone-preflight-gps", inputs.gps_satellites],
        ["drone-preflight-altitude", inputs.altitude_m],
        ["drone-preflight-distance", inputs.distance_m]
      ];
      inputMap.forEach(([id, value]) => {
        const node = byId(id);
        if (node) node.value = value === undefined || value === null ? "" : String(value);
      });
      if (byId("drone-preflight-link")) byId("drone-preflight-link").checked = Boolean(inputs.link_ok);
      if (byId("drone-preflight-home")) byId("drone-preflight-home").checked = Boolean(inputs.home_set);
      if (byId("drone-preflight-inputs")) byId("drone-preflight-inputs").hidden = false;
      const box = byId("drone-telemetry-result");
      if (box) {
        clearNode(box);
        box.hidden = false;
        const telemetry = data.telemetry && typeof data.telemetry === "object" ? data.telemetry : {};
        box.appendChild(make("strong", { text: "Read-only telemetry snapshot" }));
        const summary = [
          "Battery " + (inputs.battery_percent !== undefined ? formatNumber(inputs.battery_percent, 1) + "%" : "?"),
          "GPS " + (inputs.gps_satellites !== undefined ? String(inputs.gps_satellites) : "?"),
          "Link " + (inputs.link_ok === false ? "down" : inputs.link_ok === true ? "up" : "?"),
          "Home " + (inputs.home_set === false ? "not set" : inputs.home_set === true ? "set" : "?")
        ];
        box.appendChild(make("p", { text: summary.join(" · ") }));
        if (telemetry.source) box.appendChild(make("p", { className: "muted small", text: "Source: " + String(telemetry.source) }));
        if (data.read_at) box.appendChild(make("p", { className: "muted small", text: "Read at " + formatTime(data.read_at) + " · " + telemetryAgeLabel(data.read_at) }));
        const warnings = Array.isArray(data.warnings) ? data.warnings : [];
        warnings.forEach((warning) => box.appendChild(make("p", { text: "Warning: " + String(warning) })));
        box.appendChild(make("p", { className: "muted small", text: "Read-only snapshot. No arm, takeoff or upload command was sent. Preflight inputs below are filled for review." }));
      }
      setText("drone-telemetry-note", "Read-only snapshot loaded. The drone was not contacted for control.");
    } catch (error) {
      clearDroneTelemetry();
      setText("drone-telemetry-note", "");
      setError("drone-telemetry-error", friendlyApiError(error, "The read-only telemetry could not be read."));
    } finally {
      setBusy(button, false, "Reading…", "Read live telemetry (read-only)");
    }
  };

  const showMissionResult = (data) => {
    const box = byId("mission-result");
    if (!box) return;
    clearNode(box);
    box.hidden = false;
    const parts = [];
    if (data && data.mission) Object.assign(parts, []);
    const mission = data && data.mission ? data.mission : data;
    if (mission && typeof mission === "object") {
      if (mission.id) box.appendChild(make("strong", { text: "Mission " + mission.id }));
      const lines = [];
      if (mission.distance_m !== undefined) lines.push("Distance: " + formatNumber(mission.distance_m, 0) + " m");
      if (mission.estimated_seconds !== undefined) lines.push("Time estimate: " + formatNumber(mission.estimated_seconds, 0) + " s");
      if (mission.battery_estimate_percent !== undefined) lines.push("Battery estimate: " + formatNumber(mission.battery_estimate_percent, 0) + "%");
      if (mission.status) lines.push("Status: " + mission.status);
      if (mission.error) lines.push("Error: " + mission.error);
      if (Array.isArray(mission.safety)) lines.push("Safety: " + mission.safety.join(" "));
      lines.forEach((line) => box.appendChild(make("p", { text: line })));
    }
    const result = data && data.result ? data.result : data;
    if (result && (result.ok !== undefined || Array.isArray(result.checks))) {
      const preflight = data.preflight || result.preflight || result;
      if (preflight && preflight.ok !== undefined) {
        box.appendChild(make("p", { text: preflight.ok ? "Preflight passed." : "Preflight did not pass." }));
      }
      const checks = preflight && Array.isArray(preflight.checks) ? preflight.checks : [];
      checks.forEach((check) => {
        box.appendChild(make("p", { text: (check.ok ? "✓ " : "✗ ") + (check.label || check.id || "check") + (check.detail ? ": " + check.detail : "") }));
      });
    }
    if (data && Array.isArray(data.telemetry_warnings)) {
      data.telemetry_warnings.forEach((warning) => {
        box.appendChild(make("p", { className: "muted small", text: "Telemetry note: " + String(warning) }));
      });
    }
    if (data && data.message) box.appendChild(make("p", { text: String(data.message) }));
  };

  const checkDroneTelemetry = async (id) => {
    setError("drone-add-error", "");
    try {
      const data = await request("/api/drones/telemetry", { method: "POST", body: { id }, timeout: 30000 });
      const telemetry = data.telemetry || data;
      toast(
        "Telemetry: battery " + (telemetry.battery_percent !== undefined ? telemetry.battery_percent + "%" : "?") +
        ", GPS " + (telemetry.gps_satellites !== undefined ? telemetry.gps_satellites : "?") +
        ", link " + (telemetry.link_ok === false ? "down" : "ok") + "."
      );
      await loadDrones();
    } catch (error) {
      setError("drone-add-error", friendlyApiError(error, "Telemetry could not be read."));
    }
  };

  const removeDrone = async (id, drone) => {
    if (!id) return;
    if (!window.confirm("Remove drone “" + String((drone && drone.name) || id) + "”? Its saved missions stay in the local log.")) return;
    setError("drone-add-error", "");
    try {
      await request("/api/drones/remove", { method: "POST", body: { id } });
      toast("Drone removed.");
      await loadDrones();
    } catch (error) {
      setError("drone-add-error", friendlyApiError(error, "The drone could not be removed."));
    }
  };

  const planMission = async (event) => {
    event.preventDefault();
    setError("mission-error", "");
    const resultBox = byId("mission-result");
    if (resultBox) resultBox.hidden = true;
    const waypointText = byId("mission-waypoints") ? byId("mission-waypoints").value.trim() : "";
    const lines = waypointText.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
    const waypoints = [];
    for (const line of lines) {
      const rawParts = line.split(",").map((part) => part.trim());
      const parts = rawParts.map((part) => Number(part));
      if (rawParts.length !== 2 || rawParts.some((part) => part === "") || !Number.isFinite(parts[0]) || !Number.isFinite(parts[1])) {
        setError("mission-error", "Each waypoint must look like: 37.7749,-122.4194");
        return;
      }
      waypoints.push({ lat: parts[0], lon: parts[1] });
    }
    if (!waypoints.length) {
      setError("mission-error", "Add at least one waypoint.");
      return;
    }
    const droneId = byId("mission-drone") ? byId("mission-drone").value : "";
    if (!droneId) {
      setError("mission-error", "Add and select a drone first.");
      return;
    }
    const altitudeRaw = byId("mission-altitude") ? byId("mission-altitude").value.trim() : "30";
    const speedRaw = byId("mission-speed") ? byId("mission-speed").value.trim() : "5";
    const altitude = Number(altitudeRaw);
    const speed = Number(speedRaw);
    if (altitudeRaw === "" || speedRaw === "" || !Number.isFinite(altitude) || !Number.isFinite(speed)) {
      setError("mission-error", "Enter a valid altitude and speed.");
      return;
    }
    const body = {
      drone_id: droneId,
      waypoints,
      altitude_m: altitude,
      speed_mps: speed,
      purpose: byId("mission-purpose") ? byId("mission-purpose").value.trim() || "inspection" : "inspection",
      payload: byId("mission-payload") ? byId("mission-payload").value : "camera"
    };
    const button = event.target.querySelector("button[type=submit]");
    setBusy(button, true, "Planning…", "Plan mission");
    try {
      const data = await request("/api/drones/plan", { method: "POST", body, timeout: 30000 });
      showMissionResult(data);
      toast("Mission planned. Check preflight before any simulation.");
      await loadDrones();
    } catch (error) {
      setError("mission-error", friendlyApiError(error, "The mission could not be planned."));
    } finally {
      setBusy(button, false, "Planning…", "Plan mission");
    }
  };

  const readPreflightTelemetryInputs = () => {
    const box = byId("drone-preflight-inputs");
    if (!box || box.hidden) return null;
    const telemetry = {};
    const numeric = [
      ["drone-preflight-battery", "battery_percent"],
      ["drone-preflight-gps", "gps_satellites"],
      ["drone-preflight-altitude", "altitude_m"],
      ["drone-preflight-distance", "distance_m"]
    ];
    numeric.forEach(([fieldId, key]) => {
      const node = byId(fieldId);
      if (!node) return;
      const raw = String(node.value || "").trim();
      if (!raw) return;
      const value = Number(raw);
      if (Number.isFinite(value)) telemetry[key] = value;
    });
    const link = byId("drone-preflight-link");
    if (link) telemetry.link_ok = Boolean(link.checked);
    const home = byId("drone-preflight-home");
    if (home) telemetry.home_set = Boolean(home.checked);
    return Object.keys(telemetry).length ? telemetry : null;
  };

  const preflightMission = async (id) => {
    setError("mission-error", "");
    try {
      const body = { mission_id: id };
      const telemetry = readPreflightTelemetryInputs();
      if (telemetry) body.telemetry = telemetry;
      const data = await request("/api/drones/preflight", { method: "POST", body, timeout: 30000 });
      const preflight = data.preflight || data;
      showMissionResult({ ...data, preflight });
      const box = byId("mission-result");
      if (box) {
        box.hidden = false;
        box.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    } catch (error) {
      setError("mission-error", friendlyApiError(error, "Preflight could not run."));
    }
  };

  const executeMission = async (id, confirmHardware) => {
    setError("mission-error", "");
    if (confirmHardware && !window.confirm("Run this mission on connected hardware? Confirm the preflight checks and keep a person ready to stop it.")) return;
    try {
      const data = await request("/api/drones/execute", {
        method: "POST",
        body: { mission_id: id, confirm: Boolean(confirmHardware) },
        timeout: 60000
      });
      showMissionResult(data);
      toast(data.message || "Simulation finished.");
      await loadDrones();
    } catch (error) {
      setError("mission-error", friendlyApiError(error, "The simulated mission could not run."));
    }
  };

  const bindSecurity = () => {
    const refresh = byId("security-refresh");
    if (refresh) refresh.addEventListener("click", () => loadSecurity().catch((error) => setError("security-error", friendlyApiError(error, "Security checks could not run."))));
    const exportReport = byId("security-export-report");
    if (exportReport) exportReport.addEventListener("click", exportSecurityReport);
    const safetyEval = byId("security-run-safety-eval");
    if (safetyEval) safetyEval.addEventListener("click", runSafetyEval);
    const telemetryForm = byId("drone-telemetry-read-form");
    if (telemetryForm) telemetryForm.addEventListener("submit", readDroneTelemetry);
    const ackAll = byId("security-ack-all");
    if (ackAll) ackAll.addEventListener("click", () => acknowledgeSecurity(""));
    const eventForm = byId("security-event-form");
    if (eventForm) eventForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("security-error", "");
      const title = byId("security-event-title") ? byId("security-event-title").value.trim() : "";
      const detail = byId("security-event-detail") ? byId("security-event-detail").value.trim() : "";
      const severity = byId("security-event-severity") ? byId("security-event-severity").value : "info";
      if (!title) {
        setError("security-error", "Enter a title for the note.");
        return;
      }
      try {
        await request("/api/security/events", {
          method: "POST",
          body: { kind: "note", title, detail, severity },
          timeout: 30000
        });
        if (byId("security-event-title")) byId("security-event-title").value = "";
        if (byId("security-event-detail")) byId("security-event-detail").value = "";
        toast("Incident note saved locally.");
        await loadSecurity();
      } catch (error) {
        setError("security-error", friendlyApiError(error, "The note could not be saved."));
      }
    });
    const dronesRefresh = byId("drones-refresh");
    if (dronesRefresh) dronesRefresh.addEventListener("click", () => loadDrones().catch((error) => setError("drone-add-error", friendlyApiError(error, "Drones could not load."))));
    const dronesExport = byId("drones-export-report");
    if (dronesExport) dronesExport.addEventListener("click", exportDroneReport);
    const droneForm = byId("drone-form");
    if (droneForm) droneForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("drone-add-error", "");
      const button = droneForm.querySelector("button[type=submit]");
      setBusy(button, true, "Adding…", "Add drone");
      try {
        await request("/api/drones/add", {
          method: "POST",
          body: {
            name: byId("drone-name") ? byId("drone-name").value.trim() : "",
            kind: byId("drone-kind") ? byId("drone-kind").value : "simulator",
            endpoint: byId("drone-endpoint") ? byId("drone-endpoint").value.trim() : "",
            notes: byId("drone-notes") ? byId("drone-notes").value.trim() : ""
          },
          timeout: 30000
        });
        if (byId("drone-name")) byId("drone-name").value = "";
        if (byId("drone-endpoint")) byId("drone-endpoint").value = "";
        if (byId("drone-notes")) byId("drone-notes").value = "";
        toast("Drone added.");
        await loadDrones();
      } catch (error) {
        setError("drone-add-error", friendlyApiError(error, "The drone could not be added."));
      } finally {
        setBusy(button, false, "Adding…", "Add drone");
      }
    });
    const missionForm = byId("mission-form");
    if (missionForm) missionForm.addEventListener("submit", planMission);
  };

  /* ---------------------------------------------------------------- */
  /* Library                                                         */
  /* ---------------------------------------------------------------- */

  const noteTags = (note) => {
    if (Array.isArray(note && note.tags)) return note.tags.map((tag) => String(tag)).filter(Boolean);
    return splitTags(note && note.tags);
  };

  const renderNoteRelated = (note) => {
    const box = byId("library-note-related");
    if (!box) return;
    clearNode(box);
    if (!note) {
      box.hidden = true;
      return;
    }
    const tags = noteTags(note);
    const words = keywordSet([String(note.title || ""), tags.join(" ")].join(" "));
    if (!words.size) {
      box.hidden = true;
      return;
    }
    const info = state.library || {};
    const matches = (title) => {
      const candidate = keywordSet(title);
      if (!candidate.size) return false;
      for (const word of words) {
        if (candidate.has(word)) return true;
      }
      return false;
    };
    const manuals = (Array.isArray(info.manuals) ? info.manuals : []).filter((manual) => matches(manual.title || manual.source_name || "")).slice(0, 4);
    const learning = state.learning || {};
    const topicRows = (Array.isArray(learning.topics) && learning.topics.length ? learning.topics : Array.isArray(learning.plan) ? learning.plan : []).filter((topic) => matches(topic.title || topic.topic_title || "")).slice(0, 4);
    box.hidden = false;
    box.appendChild(make("strong", { text: "Related to “" + String(note.title || "note") + "”" }));
    if (!manuals.length && !topicRows.length) {
      box.appendChild(make("p", { className: "muted small", text: "No matching topics or manual titles yet." }));
      return;
    }
    if (topicRows.length) {
      const row = make("div", { className: "button-row wrap" });
      row.appendChild(make("span", { className: "muted small", text: "Topics:" }));
      topicRows.forEach((topic) => {
        const id = String(topic.topic_id || topic.id || "");
        row.appendChild(make("button", {
          type: "button",
          className: "button small secondary",
          text: String(topic.title || id || "Topic"),
          disabled: !id,
          on: { click: () => { showView("learn"); startLesson(id); } }
        }));
      });
      box.appendChild(row);
    }
    if (manuals.length) {
      const row = make("div", { className: "button-row wrap" });
      row.appendChild(make("span", { className: "muted small", text: "Manuals:" }));
      manuals.forEach((manual) => {
        const id = String(manual.id || "");
        row.appendChild(make("button", {
          type: "button",
          className: "button small secondary",
          text: String(manual.title || manual.source_name || id || "Manual"),
          disabled: !id,
          on: { click: () => openManual(id, String(manual.title || "Manual")) }
        }));
      });
      box.appendChild(row);
    }
  };

  const trashKindLabel = (kind) => ({ note: "Note", manual: "Manual", chat: "Chat" }[String(kind || "")] || "Item");

  const renderTrash = (data) => {
    const items = Array.isArray(data && data.items) ? data.items : [];
    state.trash = items;
    setText("trash-count", items.length ? "(" + items.length + ")" : "");
    const box = byId("trash-list");
    if (!box) return;
    clearNode(box);
    if (!items.length) {
      box.appendChild(make("p", { className: "empty-note", text: "Trash is empty." }));
      return;
    }
    items.forEach((item) => {
      const id = String(item.id || "");
      const detail = [
        trashKindLabel(item.kind),
        item.detail || "",
        item.deleted_at ? "deleted " + formatTime(item.deleted_at) : ""
      ].filter(Boolean).join(" · ");
      box.appendChild(make("div", { className: "list-item" }, [
        make("div", { className: "item-main" }, [
          make("strong", { text: String(item.title || "Deleted item") }),
          make("span", { className: "item-detail", text: detail })
        ]),
        make("div", { className: "item-actions" }, [
          make("button", { type: "button", className: "button small primary", text: "Restore", disabled: !id, on: { click: () => restoreTrashEntry(item) } }),
          make("button", { type: "button", className: "button small danger", text: "Delete forever", disabled: !id, on: { click: () => deleteTrashEntry(item) } })
        ])
      ]));
    });
  };

  const loadTrash = async () => {
    setError("trash-error", "");
    const data = await request("/api/trash", { timeout: 30000 });
    renderTrash(data);
  };

  const restoreTrashEntry = async (item) => {
    if (!item || !item.id) return;
    if (!window.confirm("Restore “" + String(item.title || "this item") + "” from the trash?")) return;
    setError("trash-error", "");
    setText("trash-note", "Restoring…");
    try {
      const data = await request("/api/trash/restore", { method: "POST", body: { id: String(item.id) }, timeout: 60000 });
      const kind = String(data.kind || item.kind || "");
      setText("trash-note", trashKindLabel(kind) + " restored: “" + String(item.title || "item") + "”.");
      toast(trashKindLabel(kind) + " restored.");
      await loadTrash();
      if (kind === "chat") {
        const history = await request("/api/chat/history", { timeout: 30000 });
        applyChatThreads(history);
        state.chatMessages = chatMessagesFrom(history && Array.isArray(history.messages) ? history.messages : []);
        renderChatMemory(history && history.memory ? history.memory : null);
        renderHomeChat();
        renderChatThreads();
      } else {
        await loadLibrary();
      }
    } catch (error) {
      setText("trash-note", "");
      setError("trash-error", friendlyApiError(error, "The item could not be restored."));
    }
  };

  const deleteTrashEntry = async (item) => {
    if (!item || !item.id) return;
    if (!window.confirm("Delete “" + String(item.title || "this item") + "” forever? This cannot be undone.")) return;
    setError("trash-error", "");
    try {
      await request("/api/trash/delete", { method: "POST", body: { id: String(item.id) }, timeout: 30000 });
      setText("trash-note", "Item deleted forever.");
      await loadTrash();
    } catch (error) {
      setError("trash-error", friendlyApiError(error, "The item could not be deleted."));
    }
  };

  const clearTrash = async () => {
    if (!window.confirm("Empty the trash? All deleted notes, manuals and chats in it will be removed forever.")) return;
    setError("trash-error", "");
    try {
      const data = await request("/api/trash/clear", { method: "POST", body: { confirm: true }, timeout: 30000 });
      setText("trash-note", data && data.cleared ? "Trash emptied." : "Trash was already empty.");
      await loadTrash();
    } catch (error) {
      setError("trash-error", friendlyApiError(error, "The trash could not be emptied."));
    }
  };

  const renderLibraryNotes = (info) => {
    const box = byId("library-notes");
    if (!box) return;
    clearNode(box);
    const data = info || {};
    const notes = Array.isArray(data.notes) ? data.notes : [];
    const filter = String(state.libraryNoteFilter || "").trim().toLowerCase();
    const filtered = notes.filter((note) => {
      if (!filter) return true;
      return [note.title || "", note.path || "", note.preview || "", noteTags(note).join(" ")].join(" ").toLowerCase().includes(filter);
    });
    if (!notes.length) {
      box.appendChild(make("p", { className: "empty-note", text: "No saved notes yet. Add one with the note form below." }));
      return;
    }
    if (!filtered.length) {
      box.appendChild(make("p", { className: "empty-note", text: "No notes match that filter." }));
      return;
    }
    filtered.slice(0, 30).forEach((note) => {
      const path = String(note.path || "");
      const title = String(note.title || "Saved note");
      const tags = noteTags(note);
      const detail = [
        tags.length ? "tags: " + tags.join(", ") : "",
        note.updated_at ? formatTime(note.updated_at) : "",
        shortText(note.preview || note.text || "", 120)
      ].filter(Boolean).join(" · ");
      box.appendChild(
        make("div", { className: "list-item" }, [
          make("div", { className: "item-main" }, [
            make("strong", { text: title }),
            make("span", { className: "item-detail", text: detail })
          ]),
          make("div", { className: "item-actions" }, [
            make("button", { type: "button", className: "button small secondary", text: "Edit", disabled: !path, on: { click: () => openLibraryNoteForEdit(note) } }),
            make("button", { type: "button", className: "button small danger", text: "Delete", disabled: !path, on: { click: () => deleteLibraryNote(note) } })
          ])
        ])
      );
    });
  };

  const noteDraftKey = (path) => path ? "note:" + path : "new";

  const noteDrafts = () => {
    if (!state.noteDrafts || typeof state.noteDrafts !== "object") state.noteDrafts = {};
    return state.noteDrafts;
  };

  const readNoteDraft = (path) => {
    const draft = noteDrafts()[noteDraftKey(path)];
    return draft && typeof draft === "object" ? { ...draft } : null;
  };

  const writeNoteDraft = (path, draft) => {
    const key = noteDraftKey(path);
    if (!draft || (!String(draft.title || "").trim() && !String(draft.text || "").trim())) {
      delete noteDrafts()[key];
      return false;
    }
    noteDrafts()[key] = { ...draft };
    return true;
  };

  const clearNoteDraft = (path) => {
    delete noteDrafts()[noteDraftKey(path)];
    const actions = byId("library-note-draft-actions");
    const note = byId("library-note-draft-note");
    if (actions) actions.hidden = true;
    if (note) note.textContent = "";
  };

  const currentNoteDraft = () => ({
    title: byId("library-note-title") ? byId("library-note-title").value : "",
    tags: byId("library-note-tags") ? byId("library-note-tags").value : "",
    text: byId("library-note-text") ? byId("library-note-text").value : "",
    saved_at: new Date().toISOString()
  });

  const refreshNoteDraftPrompt = () => {
    const path = String(state.libraryEditingPath || "");
    const draft = readNoteDraft(path);
    const actions = byId("library-note-draft-actions");
    const note = byId("library-note-draft-note");
    const current = currentNoteDraft();
    const hasDraft = Boolean(draft && (String(draft.text || "").trim() || String(draft.title || "").trim()));
    const differs = hasDraft && (String(draft.text || "") !== String(current.text || "") || String(draft.title || "") !== String(current.title || "") || String(draft.tags || "") !== String(current.tags || ""));
    if (actions) actions.hidden = !differs;
    if (note) {
      if (differs) {
        note.textContent = "Saved draft found" + (draft.saved_at ? " from " + formatTime(draft.saved_at) : "") + ". Restore it or discard it.";
      } else if (!hasDraft) {
        note.textContent = "";
      }
    }
  };

  const scheduleNoteDraftSave = () => {
    if (state.libraryDraftTimer) window.clearTimeout(state.libraryDraftTimer);
    state.libraryDraftTimer = window.setTimeout(() => {
      state.libraryDraftTimer = 0;
      const draft = currentNoteDraft();
      if (!String(draft.title || "").trim() && !String(draft.text || "").trim()) return;
      const path = String(state.libraryEditingPath || "");
      if (writeNoteDraft(path, draft)) {
        setText("library-note-draft-note", "Draft autosaved " + formatTime(draft.saved_at) + ". Save the note to keep it.");
      }
    }, 400);
  };

  const fetchLibraryNote = async (note) => {
    if (note && typeof note.text === "string") {
      return { text: note.text.replace(/\s+$/, "") + "\n", version: String(note.version || "") };
    }
    const data = await request("/api/library/notes/read", {
      method: "POST",
      body: { path: String((note && note.path) || "") },
      timeout: 30000
    });
    const clean = data && typeof data.note === "object" && data.note ? data.note : data;
    const text = String((clean && typeof clean.text === "string" && clean.text) || "");
    if (!text.trim()) throw new Error("The saved note text is empty.");
    return {
      text: text.replace(/\s+$/, "") + "\n",
      version: String((clean && clean.version) || (data && data.version) || (note && note.version) || "")
    };
  };

  const openLibraryNoteForEdit = async (note) => {
    if (!note || !note.path) return;
    setError("library-error", "");
    const conflict = byId("library-note-conflict");
    const conflictActions = byId("library-note-conflict-actions");
    if (conflict) { conflict.hidden = true; conflict.textContent = ""; }
    if (conflictActions) conflictActions.hidden = true;
    state.libraryEditingPath = String(note.path);
    state.libraryNoteVersion = String(note.version || "");
    if (byId("library-note-title")) byId("library-note-title").value = String(note.title || "");
    if (byId("library-note-tags")) byId("library-note-tags").value = noteTags(note).join(", ");
    if (byId("library-note-overwrite")) byId("library-note-overwrite").checked = false;
    setText("library-note-note", "Loading “" + String(note.title || note.path) + "” for editing…");
    const form = byId("library-note-form");
    const details = closestDetails(form);
    if (details) details.open = true;
    const cancel = byId("library-note-cancel");
    if (cancel) cancel.hidden = false;
    const box = byId("library-note-text");
    try {
      const loaded = await fetchLibraryNote(note);
      if (box) box.value = loaded.text;
      if (loaded.version) state.libraryNoteVersion = loaded.version;
    } catch (error) {
      resetLibraryNoteForm();
      setText("library-note-note", "");
      setError("library-error", friendlyApiError(error, "The full note could not be loaded for editing."));
      return;
    }
    setText("library-note-note", "Editing “" + String(note.title || note.path) + "”. Save to update this note.");
    renderNoteRelated(note);
    refreshNoteDraftPrompt();
    if (box && typeof box.focus === "function") box.focus();
  };

  const resetLibraryNoteForm = () => {
    state.libraryEditingPath = "";
    state.libraryNoteVersion = "";
    if (byId("library-note-title")) byId("library-note-title").value = "";
    if (byId("library-note-tags")) byId("library-note-tags").value = "";
    if (byId("library-note-text")) byId("library-note-text").value = "";
    if (byId("library-note-overwrite")) byId("library-note-overwrite").checked = false;
    const cancel = byId("library-note-cancel");
    if (cancel) cancel.hidden = true;
    const related = byId("library-note-related");
    if (related) related.hidden = true;
    const conflict = byId("library-note-conflict");
    const conflictActions = byId("library-note-conflict-actions");
    if (conflict) { conflict.hidden = true; conflict.textContent = ""; }
    if (conflictActions) conflictActions.hidden = true;
    const draftNote = byId("library-note-draft-note");
    const draftActions = byId("library-note-draft-actions");
    if (draftNote) draftNote.textContent = "";
    if (draftActions) draftActions.hidden = true;
  };

  const deleteLibraryNote = async (note) => {
    if (!note || !note.path) return;
    if (!window.confirm("Delete saved note “" + String(note.title || note.path) + "”? This removes the local note file.")) return;
    setError("library-error", "");
    try {
      const data = await request("/api/library/notes/delete", {
        method: "POST",
        body: { path: String(note.path), confirm: true },
        timeout: 30000
      });
      if (state.libraryEditingPath === String(note.path)) resetLibraryNoteForm();
      toast(data && data.trash ? "Note moved to the trash." : "Note deleted.");
      await loadLibrary();
    } catch (error) {
      setError("library-error", friendlyApiError(error, "The note could not be deleted."));
    }
  };

  const renderLibrary = (data) => {
    const info = data || {};
    state.library = info;
    const noteFilter = byId("library-note-filter");
    if (noteFilter && noteFilter.value !== state.libraryNoteFilter) noteFilter.value = state.libraryNoteFilter || "";
    const manualQuery = byId("library-manual-query");
    if (manualQuery && !manualQuery.value && state.libraryManualQuery) manualQuery.value = state.libraryManualQuery;
    const libQuery = byId("library-query");
    if (libQuery && !libQuery.value && state.libraryQuery) libQuery.value = state.libraryQuery;
    renderLibraryNotes(info);
    const stats = info.stats || {};
    const bits = [];
    if (stats.files !== undefined) bits.push(stats.files + " files");
    if (stats.text_files !== undefined) bits.push(stats.text_files + " searchable");
    else if (stats.searchable !== undefined) bits.push(stats.searchable + " searchable");
    if (stats.entries !== undefined) bits.push(stats.entries + " collections");
    if (info.root) bits.push("Folder: " + info.root);
    setText("library-stats", bits.length ? bits.join(" · ") : "Your offline references and local notes.");
    const collectionsBox = byId("library-collections");
    if (collectionsBox) {
      clearNode(collectionsBox);
      const collections = Array.isArray(info.entries) ? info.entries : Array.isArray(info.collections) ? info.collections : [];
      if (!collections.length) collectionsBox.appendChild(make("li", { text: "Collections can be added by the library tools; local notes work right away." }));
      collections.forEach((entry) => {
        const label = typeof entry === "string" ? entry : (entry.title || entry.name || entry.id || "Collection") + (entry.description ? " — " + entry.description : "");
        collectionsBox.appendChild(make("li", { text: String(label) }));
      });
    }
    const downloaded = Array.isArray(info.downloaded) ? info.downloaded : [];
    const container = byId("library-results");
    if (container && !container.childNodes.length) {
      if (downloaded.length) {
        clearNode(container);
        downloaded.slice(0, 20).forEach((item) => {
          const path = String(item.path || item.relative_path || item);
          const title = typeof item === "string" ? item : item.title || path;
          container.appendChild(
            make("div", { className: "list-item" }, [
              make("div", { className: "item-main" }, [make("strong", { text: title }), make("span", { className: "item-detail", text: path })]),
              make("div", { className: "item-actions" }, [
                make("button", {
                  type: "button",
                  className: "button small secondary",
                  text: "Open",
                  on: { click: () => openLibraryFile(path) }
                })
              ])
            ])
          );
        });
      }
    }
    renderManuals(info);
  };

  const renderManuals = (info) => {
    const pdfNote = byId("library-manual-pdf-note");
    if (pdfNote) {
      pdfNote.textContent = info.pdf_import_available
        ? "PDF import is available with the local PDF text tool."
        : "PDF import needs the local pdftotext tool. Text, Markdown, HTML and EPUB still work.";
    }
    const box = byId("library-manuals");
    if (!box) return;
    clearNode(box);
    const manuals = Array.isArray(info.manuals) ? info.manuals : [];
    if (state.openManualId && !manuals.some((manual) => String(manual && manual.id) === String(state.openManualId))) {
      clearManualReader();
    }
    if (!manuals.length) {
      box.appendChild(make("p", { className: "empty-note", text: "No imported manuals yet. Add a local file above." }));
      return;
    }
    manuals.forEach((manual) => {
      const id = String(manual.id || "");
      const title = String(manual.title || manual.source_name || id || "Manual");
      const detail = [manual.source_type || "document", manual.source_name || "", manual.imported_at ? formatTime(manual.imported_at) : ""].filter(Boolean).join(" · ");
      box.appendChild(
        make("div", { className: "list-item" }, [
          make("div", { className: "item-main" }, [make("strong", { text: title }), make("span", { className: "item-detail", text: detail })]),
          make("div", { className: "item-actions" }, [
            make("button", {
              type: "button",
              className: "button small secondary",
              text: "Read",
              disabled: !id,
              on: { click: () => openManual(id, title) }
            }),
            make("button", {
              type: "button",
              className: "button small danger",
              text: "Remove",
              disabled: !id,
              on: { click: () => removeManual(id, title) }
            })
          ])
        ])
      );
    });
  };

  const clearManualReader = () => {
    state.openManualId = "";
    setText("library-manual-reader-title", "");
    setText("library-manual-reader", "");
  };

  const openManual = async (manualId, title) => {
    setError("library-error", "");
    if (!manualId) return;
    state.openManualId = String(manualId);
    setText("library-manual-reader-title", "Loading " + (title || "manual") + "…");
    setText("library-manual-reader", "");
    try {
      const data = await request("/api/library/manuals/read?id=" + encodeURIComponent(manualId) + "&offset=1&limit=200", { timeout: 30000 });
      const total = data.total_lines !== undefined ? " · " + Number(data.total_lines) + " lines total" : "";
      setText("library-manual-reader-title", String(data.title || title || manualId) + (data.path ? " · " + String(data.path) : "") + total);
      setText("library-manual-reader", String(data.text || "(empty document)"));
      const reader = byId("library-manual-reader");
      if (reader) reader.scrollTop = 0;
    } catch (error) {
      clearManualReader();
      setError("library-error", friendlyApiError(error, "That manual could not be read."));
    }
  };

  const removeManual = async (manualId, title) => {
    if (!manualId) return;
    if (!window.confirm("Remove imported manual “" + String(title || manualId) + "”? The original file stays where it was. You can restore it from Recently deleted in Library.")) return;
    setError("library-error", "");
    try {
      const data = await request("/api/library/manuals/remove", { method: "POST", body: { id: manualId }, timeout: 30000 });
      toast(data && data.trash ? "Manual moved to the trash." : "Manual removed.");
      setText("library-manual-note", "Removed “" + String(title || manualId) + "”.");
      if (String(state.openManualId || "") === String(manualId)) clearManualReader();
      await loadLibrary();
    } catch (error) {
      setError("library-error", friendlyApiError(error, "The manual could not be removed."));
    }
  };

  const loadLibrary = async () => {
    setError("library-error", "");
    const data = await request("/api/library");
    renderLibrary(data);
    if (!state.libraryEditingPath) refreshNoteDraftPrompt();
    try {
      renderTrash(await request("/api/trash", { timeout: 30000 }));
    } catch (ignored) {
      setText("trash-note", "Trash could not load.");
    }
  };

  const openLibraryFile = async (path) => {
    setError("library-error", "");
    if (!path) return;
    setText("library-reader-path", "Loading " + path + "…");
    setText("library-reader", "");
    try {
      const data = await request("/api/library/read", {
        method: "POST",
        body: { path, offset: 1, limit: 200 },
        timeout: 30000
      });
      const text = typeof data === "string" ? data : data.text || data.content || "(empty file)";
      const shownPath = typeof data === "object" && data.path ? data.path : path;
      setText("library-reader-path", shownPath);
      setText("library-reader", text);
      const reader = byId("library-reader");
      if (reader) reader.scrollTop = 0;
    } catch (error) {
      setText("library-reader-path", "Could not read " + path);
      setText("library-reader", "");
      setError("library-error", friendlyApiError(error, "That file could not be read."));
    }
  };

  const bindLibrary = () => {
    const refresh = byId("library-refresh");
    if (refresh) refresh.addEventListener("click", () => loadLibrary().catch((error) => setError("library-error", friendlyApiError(error, "Library could not load."))));
    const trashRefresh = byId("trash-refresh");
    if (trashRefresh) trashRefresh.addEventListener("click", () => loadTrash().catch((error) => setError("trash-error", friendlyApiError(error, "Trash could not load."))));
    const trashClear = byId("trash-clear");
    if (trashClear) trashClear.addEventListener("click", clearTrash);
    const searchForm = byId("library-search-form");
    if (searchForm) searchForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("library-error", "");
      const query = byId("library-query") ? byId("library-query").value.trim() : "";
      if (!query) {
        setError("library-error", "Type a word or question to search.");
        return;
      }
      state.libraryQuery = query;
      const container = byId("library-results");
      if (container) {
        clearNode(container);
        container.appendChild(make("p", { className: "empty-note", text: "Searching local library…" }));
      }
      try {
        const data = await request("/api/library/search", {
          method: "POST",
          body: { query, limit: 10 },
          timeout: 60000
        });
        const results = Array.isArray(data) ? data : Array.isArray(data.results) ? data.results : [];
        if (container) {
          clearNode(container);
          if (!results.length) renderListEmpty(container, "No local matches. Try other words or add references.");
          results.forEach((item) => {
            const path = typeof item === "string" ? item.split(" (")[0].split(":")[0] : String(item.path || "");
            const title = typeof item === "string" ? item : item.title || item.path || "Result";
            const detail = typeof item === "string" ? (item === path ? "" : item) : item.snippet || item.detail || "";
            container.appendChild(
              make("div", { className: "list-item" }, [
                make("div", { className: "item-main" }, [make("strong", { text: title }), make("span", { className: "item-detail", text: detail })]),
                make("div", { className: "item-actions" }, [
                  make("button", {
                    type: "button",
                    className: "button small secondary",
                    text: "Open",
                    disabled: !path,
                    on: { click: () => openLibraryFile(path) }
                  })
                ])
              ])
            );
          });
        }
      } catch (error) {
        if (container) clearNode(container);
        setError("library-error", friendlyApiError(error, "The library search failed."));
      }
    });
    const noteFilter = byId("library-note-filter");
    if (noteFilter) {
      const applyNoteFilter = () => {
        state.libraryNoteFilter = String(noteFilter.value || "");
        renderLibraryNotes(state.library || {});
      };
      noteFilter.addEventListener("input", applyNoteFilter);
      noteFilter.addEventListener("change", applyNoteFilter);
    }
    const noteForm = byId("library-note-form");
    if (noteForm) noteForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("library-error", "");
      setText("library-note-note", "");
      const title = byId("library-note-title") ? byId("library-note-title").value.trim() : "";
      const text = byId("library-note-text") ? byId("library-note-text").value : "";
      const tags = splitTags(byId("library-note-tags") ? byId("library-note-tags").value : "");
      if (!title || !text.trim()) {
        setError("library-error", "Enter a title and some text for the note.");
        return;
      }
      const editingPath = String(state.libraryEditingPath || "");
      const overwrite = Boolean(byId("library-note-overwrite") && byId("library-note-overwrite").checked);
      if (!editingPath && overwrite && !window.confirm("Replace the existing note “" + title + "”?")) return;
      const button = noteForm.querySelector("button[type=submit]");
      const idleLabel = editingPath ? "Update note" : "Save note";
      setBusy(button, true, "Saving…", idleLabel);
      try {
        if (editingPath) {
          const body = { path: editingPath, title, text, tags };
          if (state.libraryNoteVersion) body.expected_version = state.libraryNoteVersion;
          await request("/api/library/notes/update", {
            method: "POST",
            body,
            timeout: 30000
          });
          setText("library-note-note", "Updated local note “" + title + "”.");
        } else {
          await request("/api/library/save", {
            method: "POST",
            body: { title, text, overwrite, tags },
            timeout: 30000
          });
          setText("library-note-note", "Saved locally as “" + title + "”.");
        }
        clearNoteDraft(editingPath);
        resetLibraryNoteForm();
        await loadLibrary();
      } catch (error) {
        const status = Number(error && error.status);
        const message = friendlyApiError(error, "The note could not be saved.");
        if (editingPath && (status === 409 || /changed since it was opened/i.test(String(message)))) {
          const conflict = byId("library-note-conflict");
          const conflictActions = byId("library-note-conflict-actions");
          if (conflict) {
            conflict.hidden = false;
            conflict.textContent = "This note changed since you opened it. Your edits are still in the form. Reload the latest note before saving again.";
          }
          if (conflictActions) conflictActions.hidden = false;
          setText("library-note-note", "Conflict: the note changed on another edit. Reload the latest note to continue.");
        } else {
          setError("library-error", message);
        }
      } finally {
        setBusy(button, false, "Saving…", editingPath ? "Update note" : "Save note");
      }
    });
    const noteCancel = byId("library-note-cancel");
    if (noteCancel) noteCancel.addEventListener("click", () => {
      resetLibraryNoteForm();
      setText("library-note-note", "Edit cancelled.");
    });
    ["library-note-title", "library-note-tags", "library-note-text"].forEach((id) => {
      const field = byId(id);
      if (field) field.addEventListener("input", scheduleNoteDraftSave);
    });
    const restoreDraft = byId("library-note-restore-draft");
    if (restoreDraft) restoreDraft.addEventListener("click", () => {
      const draft = readNoteDraft(String(state.libraryEditingPath || ""));
      if (!draft) {
        setText("library-note-draft-note", "No saved draft was found.");
        return;
      }
      if (byId("library-note-title")) byId("library-note-title").value = String(draft.title || "");
      if (byId("library-note-tags")) byId("library-note-tags").value = String(draft.tags || "");
      if (byId("library-note-text")) byId("library-note-text").value = String(draft.text || "");
      setText("library-note-draft-note", "Draft restored into the form.");
      setText("library-note-note", "Draft restored. Save to keep it.");
      const actions = byId("library-note-draft-actions");
      if (actions) actions.hidden = true;
    });
    const discardDraft = byId("library-note-discard-draft");
    if (discardDraft) discardDraft.addEventListener("click", () => {
      clearNoteDraft(String(state.libraryEditingPath || ""));
      setText("library-note-draft-note", "Draft discarded.");
    });
    const reloadNote = byId("library-note-reload");
    if (reloadNote) reloadNote.addEventListener("click", () => {
      const path = String(state.libraryEditingPath || "");
      const title = byId("library-note-title") ? byId("library-note-title").value.trim() : "";
      if (!path) return;
      const keepDraft = currentNoteDraft();
      writeNoteDraft(path, keepDraft);
      openLibraryNoteForEdit({ path, title }).then(() => {
        refreshNoteDraftPrompt();
        const draftNote = byId("library-note-draft-note");
        if (draftNote && keepDraft.text) draftNote.textContent = "Latest note loaded. Your unsaved edits are still saved as a draft; restore them if needed.";
        const actions = byId("library-note-draft-actions");
        if (actions) actions.hidden = false;
      }).catch((error) => setError("library-error", friendlyApiError(error, "The latest note could not be loaded.")));
    });
    const importForm = byId("library-manual-import-form");
    if (importForm) importForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("library-error", "");
      setText("library-manual-note", "");
      const path = byId("library-manual-path") ? byId("library-manual-path").value.trim() : "";
      const title = byId("library-manual-title") ? byId("library-manual-title").value.trim() : "";
      if (!path) {
        setError("library-error", "Enter the full path of a local file to import.");
        return;
      }
      const submit = importForm.querySelector("button[type=submit]");
      setBusy(submit, true, "Importing…", "Import manual");
      try {
        const body = title ? { path, title } : { path };
        const data = await request("/api/library/import", { method: "POST", body, timeout: 120000 });
        const importedTitle = data.manual && data.manual.title ? data.manual.title : (title || path);
        setText("library-manual-note", "Imported “" + String(importedTitle) + "”.");
        if (byId("library-manual-path")) byId("library-manual-path").value = "";
        if (byId("library-manual-title")) byId("library-manual-title").value = "";
        await loadLibrary();
      } catch (error) {
        setError("library-error", friendlyApiError(error, "The manual could not be imported."));
      } finally {
        setBusy(submit, false, "Importing…", "Import manual");
      }
    });
    const batchForm = byId("library-manual-batch-form");
    if (batchForm) batchForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("library-error", "");
      setText("library-manual-batch-note", "");
      setError("library-manual-batch-error", "");
      const raw = byId("library-manual-batch-paths") ? byId("library-manual-batch-paths").value : "";
      const paths = String(raw || "").split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
      if (!paths.length) {
        setError("library-manual-batch-error", "Enter at least one local file or folder path to import.");
        return;
      }
      const submit = batchForm.querySelector("button[type=submit]");
      setBusy(submit, true, "Importing batch…", "Import batch");
      setText("library-manual-batch-note", "Importing " + paths.length + " path(s). Large folders may take a moment…");
      try {
        const data = await request("/api/library/manuals/import-batch", {
          method: "POST",
          body: { paths },
          timeout: 300000
        });
        const imported = Array.isArray(data.imported) ? data.imported : [];
        const errors = Array.isArray(data.errors) ? data.errors : [];
        const lines = [];
        if (imported.length) lines.push("Imported " + imported.length + " item(s).");
        errors.slice(0, 5).forEach((item) => {
          lines.push("Failed: " + String((item && (item.path || item.source)) || "path") + " — " + String((item && (item.error || item.message)) || "could not import"));
        });
        if (errors.length > 5) lines.push("…and " + (errors.length - 5) + " more error(s).");
        setText("library-manual-batch-note", lines.join(" ") || "Batch import finished.");
        if (errors.length) setError("library-manual-batch-error", errors.length + " path(s) could not be imported. Other files were kept.");
        if (imported.length && byId("library-manual-batch-paths")) byId("library-manual-batch-paths").value = "";
        if (imported.length) await loadLibrary();
      } catch (error) {
        setText("library-manual-batch-note", "");
        setError("library-manual-batch-error", friendlyApiError(error, "The batch import failed."));
      } finally {
        setBusy(submit, false, "Importing batch…", "Import batch");
      }
    });
    const manualSearchForm = byId("library-manual-search-form");
    if (manualSearchForm) manualSearchForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("library-error", "");
      const query = byId("library-manual-query") ? byId("library-manual-query").value.trim() : "";
      const box = byId("library-manual-results");
      if (!query) {
        setError("library-error", "Type words to find in your manuals.");
        return;
      }
      state.libraryManualQuery = query;
      const submit = manualSearchForm.querySelector("button[type=submit]");
      setBusy(submit, true, "Searching…", "Search my manuals");
      try {
        const data = await request("/api/library/manuals/search", { method: "POST", body: { query, limit: 10 }, timeout: 60000 });
        const results = Array.isArray(data.results) ? data.results : [];
        if (box) {
          clearNode(box);
          if (!results.length) box.appendChild(make("p", { className: "empty-note", text: "No matches in your imported manuals." }));
          results.forEach((hit) => {
            const hitTitle = String(hit.title || "Manual");
            const citation = String(hit.citation || "");
            const snippet = String(hit.snippet || "");
            box.appendChild(
              make("div", { className: "list-item" }, [
                make("div", { className: "item-main" }, [
                  make("strong", { text: hitTitle + (citation ? " · " + citation : "") }),
                  make("span", { className: "item-detail", text: snippet })
                ]),
                make("div", { className: "item-actions" }, [
                  make("button", {
                    type: "button",
                    className: "button small secondary",
                    text: "Read",
                    disabled: !hit.id,
                    on: { click: () => openManual(String(hit.id || ""), hitTitle) }
                  })
                ])
              ])
            );
          });
        }
        setText("library-manual-note", results.length + " match(es) in your manuals.");
      } catch (error) {
        setError("library-error", friendlyApiError(error, "The manual search failed."));
      } finally {
        setBusy(submit, false, "Searching…", "Search my manuals");
      }
    });
  };

  /* ---------------------------------------------------------------- */
  /* Coding                                                          */
  /* ---------------------------------------------------------------- */

  const openCodingFile = async (path) => {
    setError("coding-error", "");
    setText("coding-save-note", "");
    const clean = String(path || "").trim();
    if (!clean) {
      setError("coding-error", "Enter a workspace file path.");
      return;
    }
    try {
      const data = await request("/api/coding/read", { method: "POST", body: { path: clean }, timeout: 30000 });
      const content = typeof data === "string" ? data : data.content !== undefined ? data.content : data.text || "";
      const shown = typeof data === "object" && data.path ? data.path : clean;
      if (byId("coding-file-path")) byId("coding-file-path").value = shown;
      if (byId("coding-editor")) byId("coding-editor").value = content;
      state.codingOpenPath = shown;
      setText("coding-save-note", "Opened " + shown + ". Save writes only after your confirmation.");
    } catch (error) {
      state.codingOpenPath = "";
      if (byId("coding-editor")) byId("coding-editor").value = "";
      setText("coding-save-note", "");
      setError("coding-error", friendlyApiError(error, "That file could not be opened."));
    }
  };

  const renderCodingFileList = (info) => {
    const box = byId("coding-file-list");
    if (!box) return;
    clearNode(box);
    const files = Array.isArray(info && info.files) ? info.files : [];
    if (!files.length) {
      box.appendChild(make("p", { className: "empty-note", text: "No workspace files yet." }));
      return;
    }
    files.slice(0, 120).forEach((path) => {
      const clean = String(path || "");
      if (!clean) return;
      box.appendChild(make("button", {
        type: "button",
        className: "file-button",
        text: clean,
        title: "Open " + clean,
        disabled: !clean,
        on: { click: () => openCodingFile(clean) }
      }));
    });
  };

  const createCodingFile = async () => {
    const path = byId("coding-file-path") ? byId("coding-file-path").value.trim() : "";
    if (!path) {
      setError("coding-error", "Enter a workspace file path in the open field first.");
      return;
    }
    if (!window.confirm("Create a new empty file at “" + path + "”?")) return;
    setError("coding-error", "");
    try {
      await request("/api/coding/write", {
        method: "POST",
        body: { path, content: "", confirm: true },
        timeout: 30000
      });
      await loadCoding();
      await openCodingFile(path);
      setText("coding-save-note", "Created empty file " + path + ".");
      toast("Empty file created.");
    } catch (error) {
      setError("coding-error", friendlyApiError(error, "The file could not be created."));
    }
  };

  const renameCodingFile = async () => {
    const current = String(state.codingOpenPath || (byId("coding-file-path") ? byId("coding-file-path").value.trim() : ""));
    if (!current) {
      setError("coding-error", "Open a file before renaming it.");
      return;
    }
    const next = askPrompt("Rename “" + current + "” to a new workspace path", current);
    if (next === null) return;
    const newPath = next.trim();
    if (!newPath || newPath === current) return;
    if (!window.confirm("Rename “" + current + "” to “" + newPath + "”?")) return;
    setError("coding-error", "");
    try {
      await request("/api/coding/rename", {
        method: "POST",
        body: { path: current, new_path: newPath, confirm: true },
        timeout: 30000
      });
      state.codingOpenPath = newPath;
      if (byId("coding-file-path")) byId("coding-file-path").value = newPath;
      toast("File renamed.");
      await loadCoding();
    } catch (error) {
      setError("coding-error", friendlyApiError(error, "The file could not be renamed."));
    }
  };

  const deleteCodingFile = async () => {
    const path = String(state.codingOpenPath || (byId("coding-file-path") ? byId("coding-file-path").value.trim() : ""));
    if (!path) {
      setError("coding-error", "Open a file before deleting it.");
      return;
    }
    if (!window.confirm("Delete “" + path + "” from this local workspace? This cannot be undone.")) return;
    setError("coding-error", "");
    try {
      await request("/api/coding/delete", {
        method: "POST",
        body: { path, confirm: true },
        timeout: 30000
      });
      state.codingOpenPath = "";
      if (byId("coding-editor")) byId("coding-editor").value = "";
      if (byId("coding-file-path")) byId("coding-file-path").value = "";
      setText("coding-save-note", "Deleted " + path + ".");
      toast("File deleted.");
      await loadCoding();
    } catch (error) {
      setError("coding-error", friendlyApiError(error, "The file could not be deleted."));
    }
  };

  const renderCoding = (data) => {
    const info = data || {};
    state.coding = info;
    setText("coding-root", info.root ? "Workspace: " + info.root : "Workspace files and the local coding team.");
    const tree = byId("coding-tree");
    if (tree) tree.textContent = typeof info.tree === "string" ? info.tree : (Array.isArray(info.files) ? info.files.join("\n") : "No files listed yet.");
    renderCodingFileList(info);
    const recentBox = byId("coding-recent");
    if (recentBox) {
      clearNode(recentBox);
      const runs = Array.isArray(info.recent_runs) ? info.recent_runs : Array.isArray(info.runs) ? info.runs : [];
      if (!runs.length) recentBox.appendChild(make("li", { text: "No recent coding runs. Start a local task when the model is ready." }));
      runs.slice(0, 8).forEach((run) => {
        const line = typeof run === "string" ? run : [run.task || run.title || "Run", run.at || run.created_at ? formatTime(run.at || run.created_at) : "", run.verify_ok === true ? "tests passed" : run.verify_ok === false ? "tests failed" : ""].filter(Boolean).join(" · ");
        recentBox.appendChild(make("li", { text: String(line) }));
      });
    }
    renderWorkbench(info.workbench || {});
  };

  const renderWorkbench = (workbench) => {
    const wb = workbench && typeof workbench === "object" ? workbench : {};
    const pending = Array.isArray(wb.pending) ? wb.pending : [];
    const undo = Array.isArray(wb.undo) ? wb.undo : [];
    setText("coding-workbench-state", "Pending: " + Number(wb.pending_count !== undefined ? wb.pending_count : pending.length) + " · Undo steps: " + Number(wb.undo_count !== undefined ? wb.undo_count : undo.length));
    const pendingBox = byId("coding-workbench-pending");
    if (pendingBox) {
      clearNode(pendingBox);
      if (!pending.length) pendingBox.appendChild(make("p", { className: "empty-note", text: "No pending proposals." }));
      pending.forEach((item) => {
        const id = String(item.id || "");
        const pathName = String(item.path || "file");
        pendingBox.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: pathName + (item.is_new ? " (new)" : "") }),
              make("span", { className: "item-detail", text: String(item.summary || item.task || "") })
            ]),
            make("div", { className: "item-actions" }, [
              make("button", {
                type: "button",
                className: "button small secondary",
                text: "Review",
                on: { click: () => showWorkbenchProposal(item) }
              }),
              make("button", {
                type: "button",
                className: "button small danger",
                text: "Reject",
                disabled: !id,
                on: { click: () => rejectWorkbenchProposal(id) }
              })
            ])
          ])
        );
      });
    }
    const undoBox = byId("coding-workbench-undo");
    if (undoBox) {
      clearNode(undoBox);
      if (!undo.length) undoBox.appendChild(make("p", { className: "empty-note", text: "No applied changes to undo." }));
      undo.slice().reverse().forEach((entry) => {
        undoBox.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(entry.path || "file") }),
              make("span", { className: "item-detail", text: [String(entry.summary || ""), entry.applied_at ? formatTime(entry.applied_at) : ""].filter(Boolean).join(" · ") })
            ])
          ])
        );
      });
    }
    const historyBox = byId("coding-workbench-history");
    if (historyBox) {
      clearNode(historyBox);
      const history = Array.isArray(wb.history) ? wb.history : [];
      if (!history.length) historyBox.appendChild(make("p", { className: "empty-note", text: "No workbench history yet." }));
      history.slice().reverse().forEach((entry) => {
        const when = entry.at || entry.applied_at || entry.created_at || entry.time || 0;
        historyBox.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(entry.action || "change") + " · " + String(entry.path || "file") }),
              make("span", { className: "item-detail", text: [String(entry.summary || ""), when ? formatTime(when) : ""].filter(Boolean).join(" · ") })
            ])
          ])
        );
      });
    }
    const undoBtn = byId("coding-workbench-undo-btn");
    if (undoBtn) undoBtn.disabled = !undo.length;
  };

  const buildProposalDiffLines = (proposal) => {
    const rows = [];
    const before = proposal && typeof proposal.before === "string" ? proposal.before : null;
    const after = proposal && typeof proposal.after === "string" ? proposal.after : null;
    if (before !== null && after !== null) {
      const oldLines = before.split(/\r?\n/);
      const newLines = after.split(/\r?\n/);
      if (oldLines.length <= 500 && newLines.length <= 500) {
        const dp = Array.from({ length: oldLines.length + 1 }, () => new Uint16Array(newLines.length + 1));
        for (let i = oldLines.length - 1; i >= 0; i -= 1) {
          for (let j = newLines.length - 1; j >= 0; j -= 1) {
            dp[i][j] = oldLines[i] === newLines[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
          }
        }
        let i = 0;
        let j = 0;
        let oldNo = 1;
        let newNo = 1;
        while (i < oldLines.length && j < newLines.length) {
          if (oldLines[i] === newLines[j]) {
            rows.push({ kind: "same", text: oldLines[i], oldNo: oldNo++, newNo: newNo++ });
            i += 1;
            j += 1;
          } else if (dp[i + 1][j] >= dp[i][j + 1]) {
            rows.push({ kind: "del", text: oldLines[i], oldNo: oldNo++, newNo: "" });
            i += 1;
          } else {
            rows.push({ kind: "add", text: newLines[j], oldNo: "", newNo: newNo++ });
            j += 1;
          }
        }
        while (i < oldLines.length) rows.push({ kind: "del", text: oldLines[i++], oldNo: oldNo++, newNo: "" });
        while (j < newLines.length) rows.push({ kind: "add", text: newLines[j++], oldNo: "", newNo: newNo++ });
        return rows;
      }
    }
    const diff = String((proposal && proposal.diff) || "").split(/\r?\n/);
    let oldNo = 1;
    let newNo = 1;
    diff.forEach((line) => {
      if (line.startsWith("--- ") || line.startsWith("+++ ") || line.startsWith("\\ No newline")) return;
      const hunk = /^@@\s+-(\d+)(?:,\d+)?\s+\+(\d+)/.exec(line);
      if (hunk) {
        oldNo = Number(hunk[1]) || 1;
        newNo = Number(hunk[2]) || 1;
        return;
      }
      if (line.startsWith("+")) rows.push({ kind: "add", text: line.slice(1), oldNo: "", newNo: newNo++ });
      else if (line.startsWith("-")) rows.push({ kind: "del", text: line.slice(1), oldNo: oldNo++, newNo: "" });
      else {
        const text = line.startsWith(" ") ? line.slice(1) : line;
        rows.push({ kind: "same", text, oldNo: oldNo++, newNo: newNo++ });
      }
    });
    return rows;
  };

  const renderProposalDiff = (proposal) => {
    const rows = buildProposalDiffLines(proposal || {});
    const adds = rows.filter((row) => row.kind === "add").length;
    const dels = rows.filter((row) => row.kind === "del").length;
    const wrap = make("div", { className: "diff-wrap" }, [
      make("p", { className: "diff-meta muted small", text: "+" + adds + " additions · −" + dels + " removals · line numbers show before and after" })
    ]);
    if (!rows.length) {
      wrap.appendChild(make("pre", { text: String((proposal && proposal.diff) || "(no diff text)") }));
      return wrap;
    }
    const diffBox = make("div", { className: "diff-box", role: "region", "aria-label": "Proposed before and after diff" });
    rows.forEach((row) => {
      const sign = row.kind === "add" ? "+" : row.kind === "del" ? "−" : " ";
      diffBox.appendChild(make("div", { className: "diff-line diff-" + row.kind }, [
        make("span", { className: "diff-lineno", text: row.oldNo === "" ? "" : String(row.oldNo) }),
        make("span", { className: "diff-lineno", text: row.newNo === "" ? "" : String(row.newNo) }),
        make("span", { className: "diff-sign", text: sign }),
        make("code", { text: row.text })
      ]));
    });
    wrap.appendChild(diffBox);
    return wrap;
  };

  const exportWorkbenchSummary = () => {
    const wb = state.coding && state.coding.workbench && typeof state.coding.workbench === "object" ? state.coding.workbench : {};
    const pending = Array.isArray(wb.pending) ? wb.pending : [];
    const proposal = state.workbenchProposal || pending[0] || null;
    const lines = ["# OffGrid coding change summary", "", "Generated: " + formatTime(new Date()), ""];
    if (proposal) {
      lines.push("## Pending change", "", "- File: " + String(proposal.path || "file"), "- New file: " + (proposal.is_new ? "yes" : "no"));
      if (proposal.summary) lines.push("- Summary: " + String(proposal.summary));
      if (proposal.task) lines.push("- Task: " + String(proposal.task));
      lines.push("", "```diff", String(proposal.diff || "(no diff text)"), "```", "");
    } else {
      lines.push("No pending workbench change is selected.", "");
    }
    const undo = Array.isArray(wb.undo) ? wb.undo : [];
    if (undo.length) {
      lines.push("## Undo history", "");
      undo.forEach((entry) => lines.push("- " + String((entry && (entry.path || "file")) || "file") + (entry && entry.summary ? ": " + String(entry.summary) : "")));
      lines.push("");
    }
    const history = Array.isArray(wb.history) ? wb.history : [];
    if (history.length) {
      lines.push("## Workbench history", "");
      history.slice(-20).forEach((entry) => lines.push("- " + String((entry && (entry.action || "change")) || "change") + " · " + String((entry && (entry.path || "file")) || "file") + (entry && entry.summary ? ": " + String(entry.summary) : "")));
      lines.push("");
    }
    if (downloadTextFile("offgrid-workbench-" + dateStamp() + ".md", lines.join("\n"), "text/markdown")) {
      setText("coding-workbench-note", "Change summary exported as Markdown.");
    }
  };

  const showWorkbenchProposal = (proposal) => {
    const box = byId("coding-workbench-result");
    if (!box || !proposal) return;
    clearNode(box);
    box.hidden = false;
    state.workbenchProposal = proposal;
    setError("coding-workbench-error", "");
    const pathName = String(proposal.path || "file");
    box.appendChild(make("strong", { text: (proposal.is_new ? "New file: " : "Change: ") + pathName }));
    if (proposal.summary) box.appendChild(make("p", { text: String(proposal.summary) }));
    if (proposal.task) box.appendChild(make("p", { className: "muted small", text: "Task: " + String(proposal.task) }));
    box.appendChild(renderProposalDiff(proposal));
    box.appendChild(
      make("div", { className: "button-row" }, [
        make("button", {
          type: "button",
          className: "button primary",
          text: "Apply change",
          on: { click: () => applyWorkbenchProposal(proposal.id, pathName) }
        }),
        make("button", {
          type: "button",
          className: "button secondary",
          text: "Reject",
          on: { click: () => rejectWorkbenchProposal(proposal.id) }
        })
      ])
    );
  };

  const renderCodingGit = (data) => {
    const info = data && typeof data === "object" ? data : {};
    state.codingGit = info;
    const statusBox = byId("coding-git-status");
    const commitsBox = byId("coding-git-commits");
    const diffBox = byId("coding-git-diff");
    setError("coding-git-error", "");
    if (diffBox) diffBox.hidden = true;
    if (!info.is_repo) {
      setText("coding-git-summary", "");
      setText("coding-git-note", String(info.message || "This coding folder is not a Git repository."));
      if (statusBox) {
        clearNode(statusBox);
        statusBox.appendChild(make("p", { className: "empty-note", text: "No Git repository found in the coding folder." }));
      }
      if (commitsBox) {
        clearNode(commitsBox);
        commitsBox.appendChild(make("p", { className: "empty-note", text: "No commits to show." }));
      }
      return;
    }
    const branch = String(info.branch || "HEAD");
    const changed = Array.isArray(info.status) ? info.status : [];
    setText("coding-git-summary", branch + " · " + (info.clean ? "clean" : changed.length + " changed"));
    setText("coding-git-note", info.clean ? "No local changes in this repository." : changed.length + " changed file" + (changed.length === 1 ? "" : "s") + " in this repository. Choose a file to read its diff.");
    if (statusBox) {
      clearNode(statusBox);
      if (!changed.length) statusBox.appendChild(make("p", { className: "empty-note", text: "Working tree is clean." }));
      changed.slice(0, 40).forEach((item) => {
        const path = String(item.path || "");
        const label = [item.index || item.status || "", item.working || "", item.kind || ""].filter(Boolean).join(" ").trim();
        statusBox.appendChild(make("div", { className: "list-item" }, [
          make("div", { className: "item-main" }, [
            make("strong", { text: path || "Changed file" }),
            make("span", { className: "item-detail", text: [label, item.old_path ? "from " + String(item.old_path) : "", item.untracked ? "untracked" : ""].filter(Boolean).join(" · ") })
          ]),
          make("div", { className: "item-actions" }, [
            make("button", { type: "button", className: "button small secondary", text: "View diff", disabled: !path, on: { click: () => loadCodingGit(path) } })
          ])
        ]));
      });
    }
    if (commitsBox) {
      clearNode(commitsBox);
      const commits = Array.isArray(info.commits) ? info.commits : [];
      if (!commits.length) commitsBox.appendChild(make("p", { className: "empty-note", text: "No commits yet." }));
      commits.forEach((commit) => {
        commitsBox.appendChild(make("div", { className: "list-item" }, [
          make("div", { className: "item-main" }, [
            make("strong", { text: String(commit.subject || "(no subject)") }),
            make("span", { className: "item-detail", text: [String(commit.hash || ""), String(commit.date || "")].filter(Boolean).join(" · ") })
          ])
        ]));
      });
    }
    if (diffBox && info.diff_path) {
      const lines = ["File: " + String(info.diff_path)];
      if (info.diff_untracked) lines.push("Untracked preview:");
      if (info.diff_error) lines.push(String(info.diff_error));
      lines.push(String(info.diff || "No text differences are shown for this file."));
      if (info.diff_truncated) lines.push("[diff truncated]");
      diffBox.textContent = lines.join("\n");
      diffBox.hidden = false;
    }
  };

  const loadCodingGit = async (path) => {
    setError("coding-git-error", "");
    const button = byId("coding-git-refresh");
    if (button) setBusy(button, true, "Reading…", "Refresh Git view");
    try {
      const query = path ? "?path=" + encodeURIComponent(String(path)) : "";
      renderCodingGit(await request("/api/coding/git" + query, { timeout: 30000 }));
      if (path) setText("coding-git-note", "Read-only diff for " + String(path) + ". OffGrid did not change any file.");
    } catch (error) {
      setError("coding-git-error", friendlyApiError(error, "The Git view could not load."));
    } finally {
      if (button) setBusy(button, false, "Reading…", "Refresh Git view");
    }
  };

  const loadCoding = async () => {
    setError("coding-error", "");
    const data = await request("/api/coding", { timeout: 30000 });
    renderCoding(data);
    try {
      await loadCodingGit();
    } catch (ignored) { /* Git view is an optional extra */ }
  };

  const proposeWorkbenchChange = async (event) => {
    event.preventDefault();
    setError("coding-workbench-error", "");
    setText("coding-workbench-note", "");
    const task = byId("coding-workbench-task") ? byId("coding-workbench-task").value.trim() : "";
    const target = byId("coding-workbench-target") ? byId("coding-workbench-target").value.trim() : "";
    if (!task) {
      setError("coding-workbench-error", "Describe the change you want first.");
      return;
    }
    const form = byId("coding-workbench-form");
    const submit = form ? form.querySelector("button[type=submit]") : null;
    const resultBox = byId("coding-workbench-result");
    if (resultBox) resultBox.hidden = true;
    setBusy(submit, true, "Proposing…", "Propose change");
    setText("coding-workbench-note", "Asking the local model for a preview. Nothing is written yet…");
    try {
      const body = target ? { task, target } : { task };
      const data = await request("/api/coding/workbench/propose", { method: "POST", body, timeout: 300000 });
      setText("coding-workbench-note", "Proposal ready. Review the change before applying.");
      await loadCoding();
      showWorkbenchProposal(data);
    } catch (error) {
      setText("coding-workbench-note", "");
      setError("coding-workbench-error", friendlyApiError(error, "The coding workbench could not make a proposal."));
    } finally {
      setBusy(submit, false, "Proposing…", "Propose change");
    }
  };

  const hintWorkbench = async () => {
    setError("coding-workbench-error", "");
    setText("coding-workbench-note", "");
    const task = byId("coding-workbench-task") ? byId("coding-workbench-task").value.trim() : "";
    if (!task) {
      setError("coding-workbench-error", "Describe the task or problem first.");
      return;
    }
    const button = byId("coding-workbench-hint");
    setBusy(button, true, "Thinking…", "Hint only");
    try {
      const data = await request("/api/coding/workbench/hint", { method: "POST", body: { task }, timeout: 180000 });
      const box = byId("coding-workbench-result");
      if (box) {
        clearNode(box);
        box.hidden = false;
        box.appendChild(make("strong", { text: "Hint only — no files changed" }));
        box.appendChild(make("pre", { text: String(data.guidance || data.content || "No hints were returned.") }));
      }
      state.workbenchProposal = null;
      setText("coding-workbench-note", "Hint only. No files were changed.");
    } catch (error) {
      setError("coding-workbench-error", friendlyApiError(error, "The hint could not be generated."));
    } finally {
      setBusy(button, false, "Thinking…", "Hint only");
    }
  };

  const applyWorkbenchProposal = async (proposalId, pathName) => {
    if (!proposalId) return;
    if (!window.confirm("Apply this change to “" + String(pathName || "file") + "”? You can undo it after.")) return;
    setError("coding-workbench-error", "");
    try {
      const data = await request("/api/coding/workbench/apply", { method: "POST", body: { id: proposalId, confirm: true }, timeout: 60000 });
      toast("Change applied to " + String(pathName || "file") + ".");
      const box = byId("coding-workbench-result");
      if (box) box.hidden = true;
      state.workbenchProposal = null;
      setText("coding-workbench-note", "Applied change to " + String(data.path || pathName || "file") + ". Use Undo last change to restore it.");
      if (byId("coding-workbench-task")) byId("coding-workbench-task").value = "";
      await loadCoding();
    } catch (error) {
      setError("coding-workbench-error", friendlyApiError(error, "The change could not be applied."));
    }
  };

  const rejectWorkbenchProposal = async (proposalId) => {
    if (!proposalId) return;
    setError("coding-workbench-error", "");
    try {
      await request("/api/coding/workbench/reject", { method: "POST", body: { id: proposalId }, timeout: 30000 });
      toast("Proposal rejected. No files changed.");
      if (state.workbenchProposal && state.workbenchProposal.id === proposalId) {
        const box = byId("coding-workbench-result");
        if (box) box.hidden = true;
        state.workbenchProposal = null;
      }
      setText("coding-workbench-note", "Proposal rejected. No files changed.");
      await loadCoding();
    } catch (error) {
      setError("coding-workbench-error", friendlyApiError(error, "The proposal could not be rejected."));
    }
  };

  const undoWorkbench = async () => {
    if (!window.confirm("Undo the most recent applied change? This restores the file only if it has not changed since.")) return;
    setError("coding-workbench-error", "");
    const button = byId("coding-workbench-undo-btn");
    setBusy(button, true, "Undoing…", "Undo last change");
    try {
      const data = await request("/api/coding/workbench/undo", { method: "POST", body: { confirm: true }, timeout: 60000 });
      toast(data.removed_new_file ? "New file removed." : "Change undone.");
      setText("coding-workbench-note", "Undid the last change to " + String(data.path || "file") + ".");
      await loadCoding();
    } catch (error) {
      setError("coding-workbench-error", friendlyApiError(error, "The change could not be undone."));
    } finally {
      setBusy(button, false, "Undoing…", "Undo last change");
      const workbench = state.coding && state.coding.workbench ? state.coding.workbench : {};
      const remaining = Array.isArray(workbench.undo) ? workbench.undo.length : 0;
      if (button) button.disabled = !remaining;
    }
  };

  const runWorkbenchCheck = async (event) => {
    event.preventDefault();
    setError("coding-workbench-error", "");
    setText("coding-workbench-check-note", "Running allowed tests…");
    const target = byId("coding-workbench-check-target") ? byId("coding-workbench-check-target").value.trim() || "." : ".";
    const mode = byId("coding-workbench-check-mode") ? byId("coding-workbench-check-mode").value : "unittest";
    const form = byId("coding-workbench-check-form");
    const submit = form ? form.querySelector("button[type=submit]") : null;
    const pre = byId("coding-workbench-check-result");
    setBusy(submit, true, "Running…", "Run tests");
    try {
      const data = await request("/api/coding/workbench/check", { method: "POST", body: { target, mode }, timeout: 150000 });
      const result = data.result && typeof data.result === "object" ? data.result : {};
      const header = [
        data.passed ? "Tests passed" : "Tests failed",
        result.returncode !== undefined ? "exit " + result.returncode : "",
        result.duration_seconds !== undefined ? formatNumber(result.duration_seconds, 1) + " s" : "",
        result.timed_out ? "timed out" : "",
        result.truncated ? "output shortened" : ""
      ].filter(Boolean).join(" · ");
      if (pre) {
        pre.textContent = header + (result.output ? "\n\n" + String(result.output) : "\n\n(no output)");
        pre.hidden = false;
      }
      setText("coding-workbench-check-note", header);
    } catch (error) {
      setText("coding-workbench-check-note", "");
      setError("coding-workbench-error", friendlyApiError(error, "The test check could not run."));
    } finally {
      setBusy(submit, false, "Running…", "Run tests");
    }
  };

  const bindCoding = () => {
    const refresh = byId("coding-refresh");
    if (refresh) refresh.addEventListener("click", () => loadCoding().catch((error) => setError("coding-error", friendlyApiError(error, "Coding workspace could not load."))));
    const createForm = byId("coding-create-form");
    if (createForm) createForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("coding-error", "");
      setText("coding-create-note", "");
      const name = byId("coding-project-name") ? byId("coding-project-name").value.trim() : "";
      const template = byId("coding-project-template") ? byId("coding-project-template").value : "blank";
      if (!name) {
        setError("coding-error", "Enter a project name first.");
        return;
      }
      try {
        const data = await request("/api/coding/create", { method: "POST", body: { name, template }, timeout: 30000 });
        const created = data.path || data.project || name;
        setText("coding-create-note", "Created project at " + created + ".");
        if (byId("coding-project-name")) byId("coding-project-name").value = "";
        await loadCoding();
      } catch (error) {
        setError("coding-error", friendlyApiError(error, "The project could not be created."));
      }
    });
    const readForm = byId("coding-read-form");
    if (readForm) readForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      const path = byId("coding-file-path") ? byId("coding-file-path").value.trim() : "";
      await openCodingFile(path);
    });
    const fileNew = byId("coding-file-new");
    if (fileNew) fileNew.addEventListener("click", createCodingFile);
    const fileRename = byId("coding-file-rename");
    if (fileRename) fileRename.addEventListener("click", renameCodingFile);
    const fileDelete = byId("coding-file-delete");
    if (fileDelete) fileDelete.addEventListener("click", deleteCodingFile);
    const saveBtn = byId("coding-save");
    if (saveBtn) saveBtn.addEventListener("click", async () => {
      setError("coding-error", "");
      const path = byId("coding-file-path") ? byId("coding-file-path").value.trim() : "";
      const content = byId("coding-editor") ? byId("coding-editor").value : "";
      if (!path) {
        setError("coding-error", "Open a file before saving.");
        return;
      }
      if (!state.codingOpenPath || path !== state.codingOpenPath) {
        setError("coding-error", "Open this file before saving; the path changed since the last open.");
        return;
      }
      if (!window.confirm("Save changes to “" + path + "” in this local workspace?")) return;
      setBusy(saveBtn, true, "Saving…", "Save file");
      try {
        await request("/api/coding/write", {
          method: "POST",
          body: { path, content, confirm: true },
          timeout: 30000
        });
        setText("coding-save-note", "Saved " + path + ".");
        toast("File saved locally.");
        await loadCoding();
      } catch (error) {
        setError("coding-error", friendlyApiError(error, "The file could not be saved."));
      } finally {
        setBusy(saveBtn, false, "Saving…", "Save file");
      }
    });
    const runForm = byId("coding-run-form");
    if (runForm) runForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("coding-error", "");
      setText("coding-run-note", "");
      const task = byId("coding-task") ? byId("coding-task").value.trim() : "";
      if (!task) {
        setError("coding-error", "Describe the coding task first.");
        return;
      }
      const useAi = Boolean(byId("coding-use-ai") && byId("coding-use-ai").checked);
      const submit = runForm.querySelector("button[type=submit]");
      const resultBox = byId("coding-run-result");
      setBusy(submit, true, "Running…", "Run task");
      setText("coding-run-note", useAi ? "Running with the embedded model on demand. It starts only if needed…" : "Running local task…");
      if (resultBox) resultBox.hidden = true;
      try {
        const data = await request("/api/coding/run", {
          method: "POST",
          body: { task, use_ai: useAi },
          timeout: 600000
        });
        const content = data.content || data.summary || data.message || "Task finished.";
        if (resultBox) {
          clearNode(resultBox);
          resultBox.hidden = false;
          resultBox.appendChild(make("strong", { text: data.ok === false ? "Task did not finish" : "Local run result" }));
          resultBox.appendChild(make("pre", { text: String(content) }));
          if (data.meta && data.meta.changed && data.meta.changed.length) {
            resultBox.appendChild(make("p", { text: "Changed files: " + data.meta.changed.join(", ") }));
          }
        }
        setText("coding-run-note", "Task finished. Check the result and files before trusting changes.");
        await loadCoding();
      } catch (error) {
        setText("coding-run-note", "");
        setError("coding-error", friendlyApiError(error, "The coding task could not run."));
      } finally {
        setBusy(submit, false, "Running…", "Run task");
      }
    });
    const workbenchForm = byId("coding-workbench-form");
    if (workbenchForm) workbenchForm.addEventListener("submit", proposeWorkbenchChange);
    const hintBtn = byId("coding-workbench-hint");
    if (hintBtn) hintBtn.addEventListener("click", hintWorkbench);
    const undoBtn = byId("coding-workbench-undo-btn");
    if (undoBtn) undoBtn.addEventListener("click", undoWorkbench);
    const checkForm = byId("coding-workbench-check-form");
    if (checkForm) checkForm.addEventListener("submit", runWorkbenchCheck);
    const exportBtn = byId("coding-workbench-export");
    if (exportBtn) exportBtn.addEventListener("click", exportWorkbenchSummary);
    const gitRefresh = byId("coding-git-refresh");
    if (gitRefresh) gitRefresh.addEventListener("click", () => loadCodingGit());
  };

  /* ---------------------------------------------------------------- */
  /* Global bindings                                                 */
  /* ---------------------------------------------------------------- */

  const closeSearchResults = () => {
    if (state.searchTimer) {
      window.clearTimeout(state.searchTimer);
      state.searchTimer = 0;
    }
    const panel = byId("global-search-results");
    if (panel) panel.hidden = true;
    const close = byId("global-search-close");
    if (close) close.hidden = true;
  };

  const openSearchResult = (group, item) => {
    const entry = item && typeof item === "object" ? item : { title: String(item || "") };
    closeSearchResults();
    if (group === "topics" || group === "lessons") {
      const topicId = String(entry.topic_id || entry.id || "");
      setActiveView("learn");
      syncHash("learn", true);
      focusViewTitle();
      Promise.resolve(loadLearning()).catch(() => {}).then(() => {
        if (topicId) startLesson(topicId);
        else {
          const plan = byId("learn-plan-list");
          if (plan && typeof plan.scrollIntoView === "function") {
            try { plan.scrollIntoView({ behavior: "smooth", block: "start" }); } catch (ignored) { /* ignore */ }
          }
        }
      });
      return;
    }
    if (group === "manuals") {
      const title = String(entry.title || state.searchQuery || "");
      setActiveView("library");
      syncHash("library", true);
      focusViewTitle();
      Promise.resolve(loadLibrary()).catch(() => {}).then(() => {
        const input = byId("library-manual-query");
        if (input) input.value = title;
        state.libraryManualQuery = title;
        if (entry.id) openManual(String(entry.id), title);
      });
      return;
    }
    if (group === "notes") {
      const query = String(entry.title || entry.path || state.searchQuery || "");
      setActiveView("library");
      syncHash("library", true);
      focusViewTitle();
      Promise.resolve(loadLibrary()).catch(() => {}).then(() => {
        state.libraryNoteFilter = query;
        const filter = byId("library-note-filter");
        if (filter) filter.value = query;
        renderLibraryNotes(state.library || {});
      });
      return;
    }
    if (group === "field") {
      const id = String(entry.id || entry.card_id || "");
      setActiveView("field");
      syncHash("field", true);
      focusViewTitle();
      Promise.resolve(loadFieldMode()).catch(() => {}).then(() => {
        if (!id) return;
        const info = state.fieldMode || {};
        const cards = Array.isArray(info.cards) ? info.cards : [];
        const checklists = Array.isArray(info.checklists) ? info.checklists : [];
        if (cards.some((card) => String(card.id) === id)) openFieldCard(id, false);
        else if (checklists.some((item) => String(item.id) === id)) openFieldChecklist(id, false);
      });
      return;
    }
    showView(entry.view || "library");
  };

  const renderSearchResults = (data, query) => {
    const panel = byId("global-search-results");
    if (!panel) return;
    clearNode(panel);
    panel.hidden = false;
    const close = byId("global-search-close");
    if (close) close.hidden = false;
    const groups = data && data.groups && typeof data.groups === "object" ? data.groups : {};
    const labels = [
      ["topics", "Topics"],
      ["lessons", "Lessons"],
      ["manuals", "Manuals"],
      ["notes", "Notes"],
      ["field", "Field cards and checklists"]
    ];
    let total = 0;
    panel.appendChild(make("div", { className: "search-head" }, [
      make("strong", { text: query ? "Local search: " + query : "Local search" }),
      make("span", { className: "muted small", text: "Searching only this computer" })
    ]));
    labels.forEach(([key, label]) => {
      const items = Array.isArray(groups[key]) ? groups[key] : [];
      if (!items.length) return;
      total += items.length;
      const section = make("section", { className: "search-group" }, [
        make("h3", { text: label })
      ]);
      items.slice(0, 5).forEach((item) => {
        const value = item && typeof item === "object" ? item : { title: String(item || "") };
        const title = String(value.title || value.name || value.label || value.topic_id || value.id || "Result");
        const detail = String(value.subtitle || value.detail || value.snippet || value.reason || value.preview || value.path || "");
        section.appendChild(make("button", {
          type: "button",
          className: "search-result-button",
          on: { click: () => openSearchResult(key, value) }
        }, [
          make("strong", { text: title }),
          detail ? make("span", { className: "item-detail", text: shortText(detail, 160) }) : null
        ]));
      });
      panel.appendChild(section);
    });
    if (!total) {
      panel.appendChild(make("p", { className: "empty-note", text: "No local matches. Try other words or add manuals and notes." }));
    }
  };

  const runGlobalSearch = async (query) => {
    const text = String(query || "").trim();
    const panel = byId("global-search-results");
    if (!text) {
      closeSearchResults();
      return;
    }
    state.searchQuery = text;
    if (panel) {
      clearNode(panel);
      panel.hidden = false;
      panel.appendChild(make("p", { className: "empty-note", text: "Searching local topics, manuals, notes and field cards…" }));
    }
    const close = byId("global-search-close");
    if (close) close.hidden = false;
    try {
      const data = await request("/api/search" + "?q=" + encodeURIComponent(text) + "&limit=5", { timeout: 30000 });
      renderSearchResults(data, text);
    } catch (error) {
      if (panel) {
        clearNode(panel);
        panel.hidden = false;
        panel.appendChild(make("p", { className: "empty-note", text: "Local search failed: " + friendlyApiError(error, "try again") }));
      }
    }
  };

  const bindGlobalSearch = () => {
    const form = byId("global-search-form");
    const input = byId("global-search-input");
    const close = byId("global-search-close");
    if (close) close.addEventListener("click", closeSearchResults);
    if (form) form.addEventListener("submit", (event) => {
      if (event && event.preventDefault) event.preventDefault();
      if (state.searchTimer) {
        window.clearTimeout(state.searchTimer);
        state.searchTimer = 0;
      }
      const query = input ? String(input.value || "").trim() : "";
      if (!query) {
        closeSearchResults();
        return;
      }
      runGlobalSearch(query);
    });
    if (input) {
      input.addEventListener("input", () => {
        const query = String(input.value || "").trim();
        if (!query) {
          closeSearchResults();
          return;
        }
        if (state.searchTimer) window.clearTimeout(state.searchTimer);
        state.searchTimer = window.setTimeout(() => {
          runGlobalSearch(query);
        }, 220);
      });
    }
  };

  const bindGlobal = () => {
    bindGlobalSearch();
    document.querySelectorAll(".nav-button").forEach((button) => {
      button.addEventListener("click", () => showView(button.dataset.view));
    });
    document.querySelectorAll("[data-goto]").forEach((button) => {
      button.addEventListener("click", () => showView(button.dataset.goto));
    });
    const menu = byId("menu-toggle");
    if (menu) menu.addEventListener("click", () => {
      const open = document.body.classList.toggle("nav-open");
      menu.setAttribute("aria-expanded", open ? "true" : "false");
    });
    const heroLearn = byId("hero-continue-learning");
    if (heroLearn) heroLearn.addEventListener("click", () => showView("learn"));
    const heroModel = byId("hero-open-model");
    if (heroModel) heroModel.addEventListener("click", () => showView("system"));
    const refresh = byId("refresh-view");
    if (refresh) refresh.addEventListener("click", async () => {
      try {
        const [overview, onboarding] = await Promise.all([
          request("/api/overview"),
          state.firstRun ? Promise.resolve(state.onboarding) : request("/api/onboarding")
        ]);
        state.overview = overview;
        if (state.firstRun) state.onboarding = onboarding;
        if (overview.profile) state.profile = overview.profile;
        renderOverview(overview);
        await loadView(state.activeView);
      } catch (error) {
        showBanner(friendlyApiError(error, "Refresh failed."), true);
      }
    });
    bindHome();
    bindOnboarding();
    bindSystem();
    bindLearn();
    bindField();
    bindHub();
    bindSecurity();
    bindLibrary();
    bindCoding();
    setActiveView(state.activeView);
    syncHash(state.activeView, false);
    const handleLocationChange = () => {
      const next = viewFromHash();
      if (!next || next === state.activeView) return;
      setActiveView(next);
      loadView(next);
      focusViewTitle();
    };
    if (window.addEventListener) {
      window.addEventListener("popstate", handleLocationChange);
      window.addEventListener("hashchange", handleLocationChange);
    }
    document.addEventListener("keydown", (event) => {
      const key = String((event && event.key) || "").toLowerCase();
      const target = (event && event.target) || document.activeElement;
      const tag = target && target.tagName ? String(target.tagName).toUpperCase() : "";
      const typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || Boolean(target && target.isContentEditable);
      if ((event && (event.ctrlKey || event.metaKey)) && key === "k") {
        if (event.preventDefault) event.preventDefault();
        const input = byId("global-search-input");
        if (input && typeof input.focus === "function") input.focus();
        return;
      }
      if (key === "/" && !typing) {
        if (event.preventDefault) event.preventDefault();
        const input = byId("global-search-input");
        if (input && typeof input.focus === "function") input.focus();
        return;
      }
      if (key === "escape") {
        closeSearchResults();
        if (document.body && document.body.classList && document.body.classList.contains("nav-open")) {
          document.body.classList.remove("nav-open");
          const menu = byId("menu-toggle");
          if (menu) menu.setAttribute("aria-expanded", "false");
        }
      }
    });
  };

  const start = () => {
    const initial = viewFromHash();
    if (initial) state.activeView = initial;
    bindGlobal();
    loadInitial();
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
