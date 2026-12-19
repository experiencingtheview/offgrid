/* OffGrid Studio: hub tools for pairing, shared history, guard status, wall lock, HTTPS and peer wake. */
(() => {
  "use strict";

  const badge = document.getElementById("offgrid-badge");
  if (!badge || typeof fetch !== "function") return;
  const actions = badge.querySelector(".offgrid-actions");
  if (!actions) return;
  const logout = document.getElementById("offgrid-logout");

  class HubApiError extends Error {
    constructor(message, status, data, retryAfter) {
      super(message);
      this.name = "HubApiError";
      this.status = status || 0;
      this.data = data || null;
      this.retryAfter = retryAfter || 0;
    }
  }

  const make = (tag, attrs, children) => {
    const element = document.createElement(tag);
    const options = attrs || {};
    for (const [key, value] of Object.entries(options)) {
      if (value === undefined || value === null || value === false) continue;
      if (key === "text") {
        element.textContent = String(value);
      } else if (key === "className") {
        element.className = String(value);
      } else if (key === "hidden") {
        if (value) element.hidden = true;
      } else if (key === "value") {
        element.value = String(value);
      } else if (key === "dataset") {
        for (const [name, item] of Object.entries(value)) {
          element.dataset[name] = String(item);
        }
      } else if (key.startsWith("on") && typeof value === "function") {
        element.addEventListener(key.slice(2).toLowerCase(), value);
      } else if (value === true) {
        element.setAttribute(key, "");
      } else {
        element.setAttribute(key, String(value));
      }
    }
    for (const child of children || []) {
      for (const item of Array.isArray(child) ? child.flat(Infinity) : [child]) {
        if (item === undefined || item === null || item === false) continue;
        element.appendChild(
          item && item.nodeType ? item : document.createTextNode(String(item))
        );
      }
    }
    return element;
  };

  const clearNode = (element) => {
    while (element && element.firstChild) element.removeChild(element.firstChild);
  };

  const setError = (element, message) => {
    if (!element) return;
    if (message) {
      element.textContent = String(message);
      element.hidden = false;
    } else {
      element.textContent = "";
      element.hidden = true;
    }
  };

  const setStatus = (element, message) => {
    if (element) element.textContent = message ? String(message) : "";
  };

  const errorMessage = (data, fallback) => {
    if (data && typeof data === "object") {
      if (data.error && typeof data.error === "object" && data.error.message) {
        return String(data.error.message);
      }
      if (typeof data.error === "string" && data.error) return data.error;
      if (typeof data.message === "string" && data.message) return data.message;
    }
    return fallback;
  };

  const readRetryAfter = (response, data) => {
    let wait = 0;
    const header = response.headers.get("Retry-After");
    if (header) {
      const number = Number(header);
      if (Number.isFinite(number) && number > wait) wait = number;
    }
    if (data && typeof data === "object") {
      for (const key of ["retry_after", "retryAfter"]) {
        const number = Number(data[key]);
        if (Number.isFinite(number) && number > wait) wait = number;
      }
    }
    return Math.ceil(wait);
  };

  const requestJson = async (path, options) => {
    const settings = options || {};
    const method = (settings.method || (settings.body !== undefined ? "POST" : "GET")).toUpperCase();
    const headers = { Accept: "application/json" };
    let body;
    if (settings.body !== undefined) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(settings.body);
    }
    let response;
    try {
      response = await fetch(path, {
        method,
        credentials: "same-origin",
        cache: "no-store",
        headers,
        body,
        signal: settings.signal
      });
    } catch (error) {
      if (error && error.name === "AbortError") throw error;
      throw new HubApiError(
        "Studio could not be reached. Check that it is still running.",
        0,
        null,
        0
      );
    }
    let data = null;
    try {
      data = await response.json();
    } catch (ignored) {
      data = null;
    }
    if (!response.ok) {
      const fallback = response.status === 401
        ? "Your Studio session ended. Sign in again."
        : "The hub returned HTTP " + response.status + ".";
      throw new HubApiError(
        errorMessage(data, fallback),
        response.status,
        data,
        readRetryAfter(response, data)
      );
    }
    return data || {};
  };

  const friendlyError = (error, fallback) => {
    if (error && error.name === "AbortError") return "Request cancelled.";
    if (error instanceof HubApiError) {
      const base = error.message || fallback;
      if (error.status === 429 && error.retryAfter > 0 && !/wait/i.test(base)) {
        return base + " Wait " + error.retryAfter + " seconds and try again.";
      }
      return base;
    }
    if (error && typeof error.message === "string" && error.message) return error.message;
    return fallback;
  };

  const gracefulMessage = (error, feature) => {
    if (!(error instanceof HubApiError)) return "";
    if (error.status === 401) return "Your Studio session ended. Sign in again.";
    if (error.status === 403) {
      if (feature === "devices") return "Only the owner access-key session can manage paired devices.";
      if (feature === "history") return "Shared history is not available for this session.";
      if (feature === "wall") return "Wall lock is not available for this session.";
      return "This feature is not available for this session.";
    }
    if (error.status === 404 || error.status === 503) {
      if (feature === "devices") return "Device pairing is not available on this Studio.";
      if (feature === "history") return "Shared chat history is not available on this Studio.";
      if (feature === "wall") return "Wall lock is not available on this Studio.";
      return "This feature is not available on this Studio.";
    }
    return "";
  };

  const formatTime = (value) => {
    const number = Number(value);
    if (!Number.isFinite(number) || number <= 0) return "";
    try {
      const date = new Date(number > 100000000000 ? number : number * 1000);
      return date.toLocaleString([], {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit"
      });
    } catch (ignored) {
      return "";
    }
  };

  const plural = (count, singular, pluralWord) =>
    String(count) + " " + (Number(count) === 1 ? singular : (pluralWord || singular + "s"));

  /* ------------------------------------------------------------------ */
  /* Toggle button and panel                                             */
  /* ------------------------------------------------------------------ */
  const toggle = make("button", {
    id: "offgrid-hub-toggle",
    type: "button",
    text: "Hub",
    title: "Hub tools: pairing, shared chats, guard, wall lock and HTTPS",
    "aria-expanded": "false",
    "aria-controls": "offgrid-hub-panel",
    "aria-label": "Hub tools"
  });
  actions.insertBefore(toggle, logout || null);

  const panel = make("section", {
    id: "offgrid-hub-panel",
    className: "offgrid-hub-panel",
    hidden: true,
    "aria-label": "Hub tools"
  });

  const panelClose = make("button", {
    type: "button",
    className: "offgrid-hub-small",
    text: "Close",
    "aria-label": "Close hub tools"
  });

  const tabDefs = [
    { name: "devices", label: "Devices", title: "Paired devices" },
    { name: "history", label: "Chats", title: "Shared chats" },
    { name: "wall", label: "Wall lock", title: "Wall lock" },
    { name: "security", label: "Security", title: "Connection security" }
  ];
  const tabButtons = [];
  const tabPanels = [];
  const tabs = make("div", { className: "offgrid-hub-tabs", role: "tablist", "aria-label": "Hub tools sections" });
  const panelBody = make("div", { className: "offgrid-hub-body" });
  for (const tab of tabDefs) {
    const button = make("button", {
      id: "offgrid-hub-tab-" + tab.name,
      type: "button",
      role: "tab",
      text: tab.label,
      "data-hub-tab": tab.name,
      "aria-controls": "offgrid-hub-" + tab.name,
      "aria-selected": "false",
      tabindex: "-1"
    });
    tabButtons.push(button);
    tabs.appendChild(button);
    const section = make("section", {
      id: "offgrid-hub-" + tab.name,
      role: "tabpanel",
      "aria-labelledby": button.id,
      "data-hub-panel": tab.name,
      hidden: true
    });
    tabPanels.push(section);
    panelBody.appendChild(section);
  }
  panel.append(
    make("div", { className: "offgrid-hub-head" }, [
      make("strong", { text: "Hub tools" }),
      panelClose
    ]),
    tabs,
    panelBody
  );
  badge.appendChild(panel);

  /* ------------------------------------------------------------------ */
  /* Devices section                                                     */
  /* ------------------------------------------------------------------ */
  const devicesSection = tabPanels[0];
  devicesSection.append(
    make("h3", { text: "Pair a device" }),
    make("p", {
      text: "Create a one-time code for a phone, tablet or laptop on this local network. The code expires after 10 minutes."
    })
  );
  const devicesNote = make("p", { className: "offgrid-hub-status", role: "status", "aria-live": "polite" });
  const devicesError = make("p", { className: "offgrid-hub-error", role: "alert", hidden: true });
  const devicesBody = make("div", { className: "offgrid-hub-devices-body" });
  const pairLabel = make("input", {
    id: "offgrid-hub-pair-label",
    type: "text",
    maxlength: "80",
    autocomplete: "off",
    placeholder: "Kitchen tablet"
  });
  const pairCreate = make("button", {
    id: "offgrid-hub-pair-create",
    type: "submit",
    className: "offgrid-hub-primary",
    text: "Create pairing code"
  });
  const pairForm = make("form", { id: "offgrid-hub-pair-form" }, [
    make("label", { for: "offgrid-hub-pair-label", text: "Device name hint" }),
    pairLabel,
    make("div", { className: "offgrid-hub-row" }, [pairCreate])
  ]);
  const pairCode = make("code", { id: "offgrid-hub-pair-code", className: "offgrid-hub-mono" });
  const pairQr = make("div", { id: "offgrid-hub-pair-qr", className: "offgrid-hub-qr" });
  const pairExpiry = make("p", { id: "offgrid-hub-pair-expiry", className: "offgrid-hub-status", role: "status", "aria-live": "polite", hidden: true });
  const pairResult = make("div", { className: "offgrid-hub-pair-result", hidden: true }, [
    make("p", { text: "Enter this code on the other device. It works once." }),
    pairCode,
    pairQr,
    pairExpiry
  ]);
  pairQr.hidden = true;
  const devicesRefresh = make("button", {
    id: "offgrid-hub-devices-refresh",
    type: "button",
    className: "offgrid-hub-small",
    text: "Refresh"
  });
  const devicesList = make("ul", { id: "offgrid-hub-devices-list", "aria-live": "polite" });
  const devicesRevokeAll = make("button", {
    id: "offgrid-hub-devices-revoke-all",
    type: "button",
    className: "offgrid-hub-danger",
    text: "Revoke all paired devices"
  });
  devicesBody.append(
    pairForm,
    pairResult,
    make("h3", { text: "Signed-in devices" }),
    make("p", { text: "Each paired device has its own session. Revoke one without signing out the others." }),
    make("div", { className: "offgrid-hub-row" }, [devicesRefresh, devicesRevokeAll]),
    devicesList
  );
  devicesSection.append(devicesNote, devicesError, devicesBody);

  let devicesAvailable = true;
  let devicesLoading = false;
  let devicesBusy = false;
  let pairExpiryTimer = null;
  let pairExpiresAt = 0;

  const updatePairExpiry = () => {
    if (!pairExpiresAt || pairResult.hidden) return;
    const remaining = Math.max(0, Math.ceil(pairExpiresAt - Date.now() / 1000));
    if (remaining <= 0) {
      pairExpiry.textContent = "This pairing code has expired. Create a new one.";
      return;
    }
    const minutes = Math.floor(remaining / 60);
    const seconds = String(remaining % 60).padStart(2, "0");
    pairExpiry.textContent = "Expires in " + minutes + ":" + seconds + ". Works once.";
  };

  const startPairCountdown = (expiresAt) => {
    pairExpiresAt = expiresAt;
    if (pairExpiryTimer) clearInterval(pairExpiryTimer);
    pairExpiryTimer = setInterval(updatePairExpiry, 1000);
    updatePairExpiry();
  };

  const renderQrSvg = (container, svgText) => {
    clearNode(container);
    if (typeof svgText !== "string" || !svgText.trim()) return;
    try {
      const parsed = new DOMParser().parseFromString(svgText, "image/svg+xml");
      const source = parsed && parsed.documentElement;
      if (!source || String(source.localName || "").toLowerCase() !== "svg") return;
      const allowedElements = new Set([
        "svg", "g", "path", "rect", "line", "circle", "polygon", "polyline", "ellipse"
      ]);
      const allowedAttributes = /^(viewBox|width|height|fill|stroke|stroke-width|stroke-linecap|stroke-linejoin|d|transform|x|y|x1|x2|y1|y2|cx|cy|r|rx|ry|points|fill-rule|clip-rule|shape-rendering)$/i;
      const copyNode = (node) => {
        const tag = String(node.localName || "").toLowerCase();
        if (!allowedElements.has(tag)) return null;
        const clone = document.createElementNS("http://www.w3.org/2000/svg", tag);
        for (const attribute of Array.from(node.attributes || [])) {
          if (!allowedAttributes.test(attribute.name)) continue;
          clone.setAttribute(attribute.name, attribute.value);
        }
        for (const child of Array.from(node.childNodes || [])) {
          if (child.nodeType === 1) {
            const copied = copyNode(child);
            if (copied) clone.appendChild(copied);
          }
        }
        return clone;
      };
      const clean = copyNode(source);
      if (!clean) return;
      clean.setAttribute("role", "img");
      clean.setAttribute("aria-label", "Pairing QR code");
      container.appendChild(clean);
    } catch (ignored) {
      // An invalid QR image must not stop the code from being shown.
    }
  };

  const markDevicesUnavailable = (message) => {
    devicesAvailable = false;
    devicesBody.hidden = true;
    pairResult.hidden = true;
    setError(devicesError, "");
    setStatus(devicesNote, message);
  };

  const renderDevices = (payload) => {
    const devices = Array.isArray(payload)
      ? payload
      : (Array.isArray(payload && payload.devices) ? payload.devices : []);
    const count = Number(payload && payload.count);
    const max = Number(payload && payload.max_devices);
    clearNode(devicesList);
    if (!devices.length) {
      devicesList.appendChild(
        make("li", { className: "offgrid-hub-empty", text: "No paired devices yet." })
      );
    } else {
      for (const device of devices) {
        if (!device || typeof device !== "object" || !device.id) continue;
        const label = String(device.label || "Unnamed device");
        const expiry = formatTime(device.expires_at);
        const seen = formatTime(device.last_seen_at);
        const meta = [];
        if (seen) meta.push("Last seen " + seen);
        if (expiry) meta.push("Expires " + expiry);
        const revoke = make("button", {
          type: "button",
          className: "offgrid-hub-small offgrid-hub-danger",
          text: "Revoke",
          "aria-label": "Revoke " + label
        });
        revoke.addEventListener("click", () => {
          revokeDevice(device);
        });
        devicesList.appendChild(
          make("li", {}, [
            make("span", { className: "offgrid-hub-device-label", text: label }),
            revoke,
            make("span", { className: "offgrid-hub-meta", text: meta.join(" · ") })
          ])
        );
      }
    }
    const summary = [];
    if (Number.isFinite(count) && count >= 0) summary.push(plural(count, "paired device"));
    if (Number.isFinite(max) && max > 0) summary.push("limit " + max);
    if (!devicesAvailable) setStatus(devicesNote, "");
    else if (summary.length) setStatus(devicesNote, summary.join(" · "));
    devicesRevokeAll.disabled = devicesBusy || !devices.length;
  };

  const loadDevices = async () => {
    if (devicesLoading) return;
    if (!devicesAvailable) return;
    devicesLoading = true;
    setError(devicesError, "");
    try {
      const data = await requestJson("/v1/offgrid/devices");
      devicesAvailable = true;
      devicesBody.hidden = false;
      renderDevices(data);
    } catch (error) {
      const message = gracefulMessage(error, "devices");
      if (message) {
        markDevicesUnavailable(message);
      } else {
        setError(devicesError, friendlyError(error, "Paired devices could not be loaded."));
      }
    } finally {
      devicesLoading = false;
    }
  };

  const createPairingCode = async (event) => {
    event.preventDefault();
    if (devicesBusy || !devicesAvailable) return;
    devicesBusy = true;
    pairCreate.disabled = true;
    pairCreate.textContent = "Creating…";
    setError(devicesError, "");
    try {
      const data = await requestJson("/v1/offgrid/pair/code", {
        method: "POST",
        body: { label: pairLabel.value.trim() }
      });
      const code = data.code || (data.pairing && data.pairing.code) || "";
      if (!code) throw new Error("The hub did not return a pairing code.");
      const qrSvg = data.qr_svg || (data.pairing && data.pairing.qr_svg) || "";
      let expiresAt = Number(data.expires_at);
      if (!Number.isFinite(expiresAt) || expiresAt <= 0) {
        const expiresIn = Number(data.expires_in);
        expiresAt = Date.now() / 1000 + (Number.isFinite(expiresIn) && expiresIn > 0 ? expiresIn : 600);
      }
      pairCode.textContent = String(code);
      pairResult.hidden = false;
      pairExpiry.hidden = false;
      if (qrSvg) {
        renderQrSvg(pairQr, qrSvg);
        pairQr.hidden = !pairQr.firstChild;
      } else {
        pairQr.hidden = true;
        clearNode(pairQr);
      }
      startPairCountdown(expiresAt);
      setStatus(devicesNote, "Pairing code created. It works once and expires soon.");
    } catch (error) {
      const message = gracefulMessage(error, "devices");
      if (message && error.status !== 400 && error.status !== 429) {
        markDevicesUnavailable(message);
      } else {
        setError(devicesError, friendlyError(error, "A pairing code could not be created."));
      }
    } finally {
      devicesBusy = false;
      pairCreate.disabled = false;
      pairCreate.textContent = "Create pairing code";
      devicesRevokeAll.disabled = !devicesList.querySelector("button");
    }
  };

  const revokeDevice = async (device) => {
    if (devicesBusy || !device || !device.id) return;
    const label = String(device.label || "this device");
    if (!window.confirm('Revoke access for "' + label + '"? It will need a new pairing code.')) return;
    devicesBusy = true;
    setError(devicesError, "");
    try {
      await requestJson("/v1/offgrid/devices/revoke", {
        method: "POST",
        body: { id: device.id }
      });
      setStatus(devicesNote, "Device revoked.");
      await loadDevices();
    } catch (error) {
      const message = gracefulMessage(error, "devices");
      if (message) markDevicesUnavailable(message);
      else setError(devicesError, friendlyError(error, "The device could not be revoked."));
    } finally {
      devicesBusy = false;
    }
  };

  const revokeAllDevices = async () => {
    if (devicesBusy || !devicesAvailable) return;
    if (!window.confirm("Revoke all paired devices? They will all need new pairing codes.")) return;
    devicesBusy = true;
    setError(devicesError, "");
    try {
      await requestJson("/v1/offgrid/devices/revoke-all", { method: "POST", body: {} });
      setStatus(devicesNote, "All paired devices were revoked.");
      await loadDevices();
    } catch (error) {
      const message = gracefulMessage(error, "devices");
      if (message) markDevicesUnavailable(message);
      else setError(devicesError, friendlyError(error, "The devices could not be revoked."));
    } finally {
      devicesBusy = false;
    }
  };

  pairForm.addEventListener("submit", createPairingCode);
  devicesRefresh.addEventListener("click", loadDevices);
  devicesRevokeAll.addEventListener("click", revokeAllDevices);

  /* ------------------------------------------------------------------ */
  /* Shared history section                                              */
  /* ------------------------------------------------------------------ */
  const historySection = tabPanels[1];
  historySection.append(
    make("h3", { text: "Shared chats" }),
    make("p", {
      text: "Chats are stored in the hub state so you can open one on another device. Export or delete them here."
    })
  );
  const historyNote = make("p", { className: "offgrid-hub-status", role: "status", "aria-live": "polite" });
  const historyError = make("p", { className: "offgrid-hub-error", role: "alert", hidden: true });
  const historyBody = make("div", { className: "offgrid-hub-history-body" });
  const historyRefresh = make("button", { type: "button", className: "offgrid-hub-small", text: "Refresh" });
  const historyExport = make("button", { type: "button", className: "offgrid-hub-small", text: "Export JSON" });
  const historyNew = make("button", { type: "button", className: "offgrid-hub-small offgrid-hub-primary", text: "New chat" });
  const historySummary = make("p", { className: "offgrid-hub-status" });
  const historyList = make("ul", { id: "offgrid-hub-history-list", "aria-live": "polite" });
  const historyDeleteAll = make("button", {
    type: "button",
    className: "offgrid-hub-danger offgrid-hub-small",
    text: "Delete all chats + memory"
  });
  const historyDeleteMemory = make("button", {
    type: "button",
    className: "offgrid-hub-danger offgrid-hub-small",
    text: "Delete all memory"
  });
  historyBody.append(
    make("div", { className: "offgrid-hub-row" }, [historyRefresh, historyExport, historyNew]),
    historySummary,
    historyList,
    make("div", { className: "offgrid-hub-row" }, [historyDeleteAll, historyDeleteMemory])
  );

  const historyViewer = make("div", { id: "offgrid-hub-history-viewer", className: "offgrid-hub-viewer", hidden: true });
  const viewerTitle = make("strong", { id: "offgrid-hub-history-title", text: "Chat" });
  const viewerClose = make("button", { type: "button", className: "offgrid-hub-small", text: "Close" });
  const historyMessages = make("div", {
    id: "offgrid-hub-history-messages",
    className: "offgrid-hub-messages",
    "aria-live": "polite"
  });
  const historyInput = make("textarea", {
    id: "offgrid-hub-history-input",
    rows: "2",
    maxlength: "12000",
    placeholder: "Ask a follow-up…",
    "aria-label": "Continue this chat"
  });
  const historySend = make("button", { type: "submit", className: "offgrid-hub-primary", text: "Send" });
  const historyStop = make("button", {
    type: "button",
    className: "offgrid-hub-small",
    text: "Cancel",
    hidden: true
  });
  const historySendForm = make("form", { id: "offgrid-hub-history-continue" }, [
    make("label", { for: "offgrid-hub-history-input", text: "Continue this chat" }),
    historyInput,
    make("div", { className: "offgrid-hub-row" }, [historySend, historyStop])
  ]);
  const historySendNote = make("p", { className: "offgrid-hub-note", role: "status", "aria-live": "polite" });
  historyViewer.append(
    make("div", { className: "offgrid-hub-head" }, [viewerTitle, viewerClose]),
    historyMessages,
    historySendForm,
    historySendNote
  );
  historySection.append(historyNote, historyError, historyBody, historyViewer);

  let historyConversations = [];
  let currentConversation = null;
  let historyAvailable = true;
  let historyLoading = false;
  let historyBusy = false;
  let sendController = null;
  let activeRequestId = "";
  let cancelRequested = false;

  const normalizeRole = (role) => {
    const value = String(role || "").toLowerCase();
    return ["user", "assistant", "system", "tool"].includes(value) ? value : "assistant";
  };

  const normalizeConversation = (conversation) => {
    const source = conversation && typeof conversation === "object" ? conversation : {};
    const messages = Array.isArray(source.messages)
      ? source.messages
          .filter((message) => message && typeof message === "object")
          .map((message) => ({
            role: normalizeRole(message.role),
            content: typeof message.content === "string" ? message.content : String(message.content == null ? "" : message.content)
          }))
      : [];
    return {
      id: typeof source.id === "string" ? source.id : "",
      title: typeof source.title === "string" && source.title ? source.title : "New chat",
      messages
    };
  };

  const extractConversation = (data) => {
    if (!data || typeof data !== "object") return null;
    if (data.conversation && typeof data.conversation === "object" && !Array.isArray(data.conversation)) {
      return data.conversation;
    }
    if (Array.isArray(data.messages)) return data;
    return null;
  };

  const extractHistoryList = (data) => {
    if (Array.isArray(data)) return data;
    if (data && typeof data === "object") {
      if (Array.isArray(data.conversations)) return data.conversations;
      if (Array.isArray(data.items)) return data.items;
    }
    return [];
  };

  const memorySummaryText = (data, count) => {
    const parts = [plural(count, "chat")];
    const memory = data && typeof data === "object" && data.memory && typeof data.memory === "object"
      ? data.memory
      : {};
    if (memory.available === false) {
      parts.push("memory not available");
      return parts.join(" · ");
    }
    let entries = Array.isArray(memory.entries) ? memory.entries.length : 0;
    if (!entries) {
      entries = (Array.isArray(memory.accepted) ? memory.accepted.length : 0) +
        (Array.isArray(memory.pending) ? memory.pending.length : 0);
    }
    if (!entries) {
      const direct = Number(memory.count != null ? memory.count : (data && data.memory_count));
      if (Number.isFinite(direct) && direct > 0) entries = direct;
    }
    parts.push(plural(entries, "memory item"));
    const lessons = Array.isArray(memory.lessons) ? memory.lessons.length : 0;
    if (lessons) parts.push(plural(lessons, "lesson"));
    const rejected = Array.isArray(memory.rejected) ? memory.rejected.length : 0;
    if (rejected) parts.push(plural(rejected, "rejected lesson"));
    return parts.join(" · ");
  };

  const renderHistoryList = () => {
    clearNode(historyList);
    if (!historyConversations.length) {
      historyList.appendChild(
        make("li", { className: "offgrid-hub-empty", text: "No shared chats yet. Start one here or in Studio chat." })
      );
      return;
    }
    for (const item of historyConversations) {
      if (!item || typeof item !== "object" || !item.id) continue;
      const title = String(item.title || "Untitled chat");
      const id = String(item.id);
      const messageCount = Number(
        item.message_count != null
          ? item.message_count
          : (Array.isArray(item.messages) ? item.messages.length : 0)
      );
      const updated = formatTime(item.updated);
      const preview = typeof item.preview === "string" ? item.preview : "";
      const metaParts = [];
      if (Number.isFinite(messageCount)) metaParts.push(plural(messageCount, "message"));
      if (updated) metaParts.push(updated);
      if (preview) metaParts.push(preview);
      const open = make("button", {
        type: "button",
        className: "offgrid-hub-history-open",
        "aria-label": "Open chat: " + title
      }, [
        make("span", { className: "offgrid-hub-history-title", text: title }),
        make("span", { className: "offgrid-hub-history-meta", text: metaParts.join(" · ") })
      ]);
      open.addEventListener("click", () => openConversation(id));
      const remove = make("button", {
        type: "button",
        className: "offgrid-hub-small offgrid-hub-danger",
        text: "Delete",
        "aria-label": "Delete chat: " + title
      });
      remove.addEventListener("click", () => deleteConversationItem(item));
      historyList.appendChild(
        make("li", { className: "offgrid-hub-history-item" }, [open, remove])
      );
    }
  };

  const renderMessages = () => {
    clearNode(historyMessages);
    if (!currentConversation) return;
    const messages = currentConversation.messages || [];
    if (!messages.length) {
      historyMessages.appendChild(
        make("p", { className: "offgrid-hub-empty", text: "No messages yet. Ask a question below to start this chat." })
      );
      return;
    }
    for (const message of messages) {
      const role = normalizeRole(message.role);
      const content = typeof message.content === "string" ? message.content : String(message.content == null ? "" : message.content);
      historyMessages.appendChild(
        make("article", { className: "offgrid-hub-message offgrid-hub-message-" + role }, [
          make("span", { className: "offgrid-hub-message-role", text: role }),
          make("div", { className: "offgrid-hub-message-content", text: content })
        ])
      );
    }
    historyMessages.scrollTop = historyMessages.scrollHeight;
  };

  const renderConversationViewer = () => {
    if (!currentConversation) {
      historyViewer.hidden = true;
      return;
    }
    historyViewer.hidden = false;
    viewerTitle.textContent = currentConversation.title || "New chat";
    renderMessages();
  };

  const loadHistory = async () => {
    if (historyLoading || !historyAvailable) return;
    historyLoading = true;
    setError(historyError, "");
    try {
      const data = await requestJson("/v1/offgrid/history");
      historyConversations = extractHistoryList(data);
      historyBody.hidden = false;
      renderHistoryList();
      historySummary.textContent = memorySummaryText(data, historyConversations.length);
    } catch (error) {
      const message = gracefulMessage(error, "history");
      if (message) {
        historyAvailable = false;
        historyBody.hidden = true;
        historyViewer.hidden = true;
        setStatus(historyNote, message);
      } else {
        setError(historyError, friendlyError(error, "Shared history could not be loaded."));
      }
    } finally {
      historyLoading = false;
    }
  };

  const openConversation = async (id) => {
    if (!id || historyBusy) return;
    historyBusy = true;
    setError(historyError, "");
    setStatus(historyNote, "Opening chat…");
    try {
      const data = await requestJson("/v1/offgrid/history/get", {
        method: "POST",
        body: { id }
      });
      const conversation = extractConversation(data);
      if (!conversation) throw new Error("The hub did not return this chat.");
      currentConversation = normalizeConversation(conversation);
      renderConversationViewer();
      setStatus(historyNote, "");
      setStatus(historySendNote, "");
    } catch (error) {
      const message = gracefulMessage(error, "history");
      if (message && error.status !== 404) {
        historyAvailable = false;
        historyBody.hidden = true;
        setStatus(historyNote, message);
      } else {
        setStatus(historyNote, "");
        setError(historyError, friendlyError(error, "That chat could not be opened."));
      }
    } finally {
      historyBusy = false;
    }
  };

  const startNewChat = () => {
    if (!historyAvailable) return;
    currentConversation = { id: "", title: "New chat", messages: [] };
    setError(historyError, "");
    setStatus(historySendNote, "");
    renderConversationViewer();
    historyInput.focus();
  };

  const closeConversation = () => {
    currentConversation = null;
    historyViewer.hidden = true;
  };

  const deriveTitle = (text) => {
    const compact = String(text || "").replace(/\s+/g, " ").trim();
    if (!compact) return "New chat";
    return compact.length > 80 ? compact.slice(0, 77).trimEnd() + "…" : compact;
  };

  const extractReplyContent = (data) => {
    if (!data) return "";
    if (Array.isArray(data.choices) && data.choices.length) {
      const choice = data.choices[0];
      if (choice && choice.message && typeof choice.message.content === "string") return choice.message.content;
      if (choice && choice.delta && typeof choice.delta.content === "string") return choice.delta.content;
      if (choice && typeof choice.text === "string") return choice.text;
    }
    if (typeof data.content === "string") return data.content;
    if (typeof data.reply === "string") return data.reply;
    return "";
  };

  const parseSseResponse = (rawText) => {
    let text = "";
    let conversationId = "";
    let requestId = "";
    for (const line of String(rawText || "").split(/\r?\n/)) {
      const trimmed = line.trim();
      if (!trimmed.startsWith("data:")) continue;
      const payload = trimmed.slice(5).trim();
      if (!payload || payload === "[DONE]") continue;
      try {
        const parsed = JSON.parse(payload);
        text += extractReplyContent(parsed);
        if (!conversationId && typeof parsed.conversation_id === "string" && parsed.conversation_id) {
          conversationId = parsed.conversation_id;
        }
        if (!requestId && typeof parsed.id === "string" && parsed.id) requestId = parsed.id;
      } catch (ignored) {
        // Ignore keepalive or malformed SSE lines.
      }
    }
    return { text, conversationId, requestId };
  };

  const responseHeader = (response, name) => {
    try {
      return String(response.headers.get(name) || "").trim();
    } catch (ignored) {
      return "";
    }
  };

  const makeClientRequestId = () => {
    try {
      if (window.crypto && typeof window.crypto.randomUUID === "function") {
        return "hub-req-" + window.crypto.randomUUID();
      }
    } catch (ignored) {
      // Fall through to a timestamp id for older browsers.
    }
    return "hub-req-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);
  };

  const conversationIdFromPayload = (data) => {
    if (!data || typeof data !== "object") return "";
    if (typeof data.conversation_id === "string" && data.conversation_id) return data.conversation_id;
    if (typeof data.conversationId === "string" && data.conversationId) return data.conversationId;
    if (data.conversation && typeof data.conversation === "object" && typeof data.conversation.id === "string") {
      return data.conversation.id;
    }
    return "";
  };

  const saveCurrentConversation = async () => {
    if (!currentConversation) return null;
    const payload = {
      conversation: {
        title: currentConversation.title,
        messages: currentConversation.messages.map((message) => ({
          role: message.role,
          content: message.content
        }))
      }
    };
    if (currentConversation.id) payload.conversation.id = currentConversation.id;
    const saved = await requestJson("/v1/offgrid/history/save", {
      method: "POST",
      body: payload
    });
    const conversation = extractConversation(saved);
    if (conversation && conversation.id) currentConversation.id = String(conversation.id);
    else if (saved && typeof saved.id === "string" && saved.id) currentConversation.id = saved.id;
    return saved;
  };

  const sendContinuation = async (event) => {
    event.preventDefault();
    if (historyBusy) return;
    const text = historyInput.value.trim();
    if (!text) {
      setError(historyError, "Type a message before you send it.");
      historyInput.focus();
      return;
    }
    if (!currentConversation) currentConversation = { id: "", title: "New chat", messages: [] };
    const userMessage = { role: "user", content: text };
    currentConversation.messages.push(userMessage);
    if (!currentConversation.title || currentConversation.title === "New chat") {
      currentConversation.title = deriveTitle(text);
    }
    historyInput.value = "";
    setError(historyError, "");
    renderConversationViewer();
    historyBusy = true;
    historySend.disabled = true;
    historySend.textContent = "Waiting…";
    historyStop.hidden = false;
    historyStop.disabled = false;
    setStatus(historySendNote, "Waiting for the chat queue and the local model…");
    const controller = new AbortController();
    sendController = controller;
    cancelRequested = false;
    const clientRequestId = makeClientRequestId();
    activeRequestId = clientRequestId;
    let succeeded = false;
    try {
      const requestBody = {
        messages: currentConversation.messages.map((message) => ({
          role: message.role,
          content: message.content
        })),
        stream: false,
        request_id: clientRequestId
      };
      if (currentConversation.id) requestBody.conversation_id = currentConversation.id;
      const response = await fetch("/v1/chat/completions", {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        headers: {
          "Content-Type": "application/json",
          "Accept": "application/json, text/event-stream"
        },
        body: JSON.stringify(requestBody),
        signal: controller.signal
      });
      const contentType = String(response.headers.get("Content-Type") || "").toLowerCase();
      const responseRequestId = responseHeader(response, "X-OffGrid-Request-Id");
      if (responseRequestId) activeRequestId = responseRequestId;
      let responseConversationId = responseHeader(response, "X-OffGrid-Conversation");
      let data = null;
      let replyText = "";
      if (contentType.includes("text/event-stream")) {
        const rawText = await response.text();
        if (response.ok) {
          const sse = parseSseResponse(rawText);
          replyText = sse.text;
          if (!responseConversationId && sse.conversationId) responseConversationId = sse.conversationId;
          if (!responseRequestId && sse.requestId) activeRequestId = sse.requestId;
        } else {
          try { data = rawText ? JSON.parse(rawText) : null; } catch (ignored) { data = null; }
        }
      } else {
        const rawText = await response.text();
        try { data = rawText ? JSON.parse(rawText) : null; } catch (ignored) { data = null; }
        if (response.ok) replyText = extractReplyContent(data);
      }
      if (!responseConversationId) responseConversationId = conversationIdFromPayload(data);
      if (responseConversationId) currentConversation.id = String(responseConversationId);
      if (!response.ok) {
        const fallback = response.status === 429
          ? "The hub chat queue is full. Wait a moment and try again."
          : "The chat could not continue (HTTP " + response.status + ").";
        throw new HubApiError(
          errorMessage(data, fallback),
          response.status,
          data,
          readRetryAfter(response, data)
        );
      }
      if (!replyText.trim()) throw new Error("The model returned an empty reply.");
      currentConversation.messages.push({ role: "assistant", content: replyText });
      renderConversationViewer();
      succeeded = true;
      setStatus(historySendNote, "Refreshing saved chats…");
      // The hub auto-saves every chat turn. Refresh the list first so a new
      // chat uses the server's conversation id and is never saved twice.
      if (historyAvailable) await loadHistory();
      if (!currentConversation.id) {
        const matches = historyConversations.filter((item) => item && item.id && item.title === currentConversation.title);
        if (matches.length === 1) currentConversation.id = String(matches[0].id);
      }
      const listed = Boolean(
        currentConversation.id &&
        historyConversations.some((item) => item && String(item.id) === currentConversation.id)
      );
      if (listed) {
        setStatus(historySendNote, "Saved to the hub. Another device can continue this chat.");
      } else if (currentConversation.id) {
        try {
          await saveCurrentConversation();
          setStatus(historySendNote, "Saved to the hub. Another device can continue this chat.");
        } catch (saveError) {
          const saveMessage = gracefulMessage(saveError, "history");
          if (saveMessage) {
            historyAvailable = false;
            setStatus(historySendNote, "Reply received, but shared history is not available to save it.");
          } else {
            setStatus(historySendNote, "Reply received, but the hub did not confirm the save. Refresh the chat list to check.");
          }
        }
      } else {
        setStatus(historySendNote, "Reply received, but the hub did not return a conversation id to save it.");
      }
    } catch (error) {
      if (error && error.name === "AbortError") {
        if (!succeeded && currentConversation && currentConversation.messages[currentConversation.messages.length - 1] === userMessage) {
          currentConversation.messages.pop();
        }
        historyInput.value = text;
        renderConversationViewer();
        setStatus(
          historySendNote,
          cancelRequested
            ? "Cancellation requested; the local model may finish its current step."
            : "Request cancelled."
        );
      } else {
        if (!succeeded && currentConversation && currentConversation.messages[currentConversation.messages.length - 1] === userMessage) {
          currentConversation.messages.pop();
        }
        historyInput.value = text;
        renderConversationViewer();
        setStatus(historySendNote, "");
        const message = gracefulMessage(error, "history");
        setError(historyError, message || friendlyError(error, "The chat could not continue."));
      }
    } finally {
      historyBusy = false;
      sendController = null;
      activeRequestId = "";
      cancelRequested = false;
      historySend.disabled = false;
      historySend.textContent = "Send";
      historyStop.hidden = true;
      historyStop.disabled = false;
    }
  };

  const deleteConversationItem = async (item) => {
    if (!item || !item.id || historyBusy) return;
    const title = String(item.title || "this chat");
    if (!window.confirm('Delete chat "' + title + '"? This cannot be undone.')) return;
    historyBusy = true;
    setError(historyError, "");
    try {
      await requestJson("/v1/offgrid/history/delete", {
        method: "POST",
        body: { id: item.id }
      });
      if (currentConversation && currentConversation.id === item.id) closeConversation();
      setStatus(historyNote, "Chat deleted.");
      await loadHistory();
    } catch (error) {
      const message = gracefulMessage(error, "history");
      if (message) {
        historyAvailable = false;
        historyBody.hidden = true;
        setStatus(historyNote, message);
      } else {
        setError(historyError, friendlyError(error, "That chat could not be deleted."));
      }
    } finally {
      historyBusy = false;
    }
  };

  const deleteAllHistory = async () => {
    if (historyBusy || !historyAvailable) return;
    if (!window.confirm("Delete all shared chats and saved memory from the hub? This cannot be undone.")) return;
    historyBusy = true;
    setError(historyError, "");
    try {
      await requestJson("/v1/offgrid/history/delete-all", {
        method: "POST",
        body: { confirm: true }
      });
      currentConversation = null;
      historyViewer.hidden = true;
      setStatus(historyNote, "All shared chats and saved memory were deleted.");
      await loadHistory();
    } catch (error) {
      const message = gracefulMessage(error, "history");
      if (message) {
        historyAvailable = false;
        historyBody.hidden = true;
        setStatus(historyNote, message);
      } else {
        setError(historyError, friendlyError(error, "Shared history could not be deleted."));
      }
    } finally {
      historyBusy = false;
    }
  };

  const deleteAllMemory = async () => {
    if (historyBusy || !historyAvailable) return;
    if (!window.confirm("Delete all saved memory and lessons from the hub? Shared chats stay. This cannot be undone.")) return;
    historyBusy = true;
    setError(historyError, "");
    try {
      await requestJson("/v1/offgrid/history/delete-memory", {
        method: "POST",
        body: { all: true, confirm: true }
      });
      setStatus(historyNote, "Saved memory and lessons were deleted.");
      await loadHistory();
    } catch (error) {
      const message = gracefulMessage(error, "history");
      if (message) {
        historyAvailable = false;
        historyBody.hidden = true;
        setStatus(historyNote, message);
      } else {
        setError(historyError, friendlyError(error, "Saved memory could not be deleted."));
      }
    } finally {
      historyBusy = false;
    }
  };

  const exportHistory = async () => {
    if (historyBusy || !historyAvailable) return;
    historyBusy = true;
    setError(historyError, "");
    setStatus(historyNote, "Preparing export…");
    try {
      let response;
      try {
        response = await fetch("/v1/offgrid/history/export", {
          method: "GET",
          credentials: "same-origin",
          cache: "no-store",
          headers: { Accept: "application/json" }
        });
      } catch (error) {
        throw new HubApiError("Studio could not be reached. Check that it is still running.", 0, null, 0);
      }
      let data = null;
      const rawText = await response.text();
      try { data = rawText ? JSON.parse(rawText) : null; } catch (ignored) { data = null; }
      if (!response.ok) {
        throw new HubApiError(
          errorMessage(data, "Shared history could not be exported."),
          response.status,
          data,
          readRetryAfter(response, data)
        );
      }
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const stamp = new Date().toISOString().slice(0, 10);
      const filename = "offgrid-history-" + stamp + ".json";
      const link = make("a", { href: url, download: filename, hidden: true });
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setStatus(historyNote, "Exported " + filename + ".");
    } catch (error) {
      const message = gracefulMessage(error, "history");
      if (message) {
        setStatus(historyNote, "");
        setError(historyError, message);
      } else {
        setStatus(historyNote, "");
        setError(historyError, friendlyError(error, "Shared history could not be exported."));
      }
    } finally {
      historyBusy = false;
    }
  };

  historyRefresh.addEventListener("click", loadHistory);
  historyExport.addEventListener("click", exportHistory);
  historyNew.addEventListener("click", startNewChat);
  historyDeleteAll.addEventListener("click", deleteAllHistory);
  historyDeleteMemory.addEventListener("click", deleteAllMemory);
  historySendForm.addEventListener("submit", sendContinuation);
  viewerClose.addEventListener("click", closeConversation);
  historyStop.addEventListener("click", async () => {
    const requestId = activeRequestId;
    cancelRequested = true;
    if (sendController) sendController.abort();
    if (requestId) {
      try {
        await requestJson("/v1/offgrid/chat/cancel", {
          method: "POST",
          body: { id: requestId }
        });
      } catch (ignored) {
        // The request may already have finished; cancellation is best effort.
      }
    }
    setStatus(historySendNote, "Cancellation requested; the local model may finish its current step.");
  });

  /* ------------------------------------------------------------------ */
  /* Wall lock section and overlay                                       */
  /* ------------------------------------------------------------------ */
  const wallSection = tabPanels[2];
  wallSection.append(
    make("h3", { text: "Wall lock" }),
    make("p", {
      text: "Lock this screen with a short PIN. Other signed-in devices stay signed in. Your access key also unlocks it."
    })
  );
  const wallNote = make("p", { className: "offgrid-hub-status", role: "status", "aria-live": "polite" });
  const wallError = make("p", { className: "offgrid-hub-error", role: "alert", hidden: true });
  const wallBody = make("div", { className: "offgrid-hub-wall-body" });
  const wallStatusText = make("p", { id: "offgrid-hub-wall-status", className: "offgrid-hub-wall-status", role: "status", "aria-live": "polite" });
  const wallCurrentWrap = make("div", { id: "offgrid-hub-wall-current-wrap", hidden: true });
  const wallCurrentPin = make("input", {
    id: "offgrid-hub-wall-current",
    type: "password",
    inputmode: "numeric",
    autocomplete: "off",
    maxlength: "12",
    pattern: "[0-9]*"
  });
  wallCurrentWrap.append(
    make("label", { for: "offgrid-hub-wall-current", text: "Current PIN" }),
    wallCurrentPin
  );
  const wallNewPin = make("input", {
    id: "offgrid-hub-wall-new",
    type: "password",
    inputmode: "numeric",
    autocomplete: "new-password",
    minlength: "4",
    maxlength: "12",
    pattern: "[0-9]*"
  });
  const wallConfirmPin = make("input", {
    id: "offgrid-hub-wall-confirm",
    type: "password",
    inputmode: "numeric",
    autocomplete: "new-password",
    minlength: "4",
    maxlength: "12",
    pattern: "[0-9]*"
  });
  const wallSavePin = make("button", { id: "offgrid-hub-wall-save", type: "submit", className: "offgrid-hub-primary", text: "Set PIN" });
  const wallClearPin = make("button", { id: "offgrid-hub-wall-clear", type: "button", className: "offgrid-hub-danger offgrid-hub-small", text: "Clear PIN", hidden: true });
  const wallPinForm = make("form", { id: "offgrid-hub-wall-pin-form" }, [
    wallCurrentWrap,
    make("label", { for: "offgrid-hub-wall-new", text: "New PIN (4–12 digits)" }),
    wallNewPin,
    make("label", { for: "offgrid-hub-wall-confirm", text: "Confirm new PIN" }),
    wallConfirmPin,
    make("div", { className: "offgrid-hub-row" }, [wallSavePin, wallClearPin])
  ]);
  const wallAutoLock = make("select", { id: "offgrid-hub-wall-auto" }, [
    make("option", { value: "0", text: "Off" }),
    make("option", { value: "60", text: "1 minute" }),
    make("option", { value: "300", text: "5 minutes" }),
    make("option", { value: "900", text: "15 minutes" })
  ]);
  const wallLockButton = make("button", { id: "offgrid-hub-wall-lock", type: "button", className: "offgrid-hub-primary", text: "Lock now" });
  const wallRefreshButton = make("button", { id: "offgrid-hub-wall-refresh", type: "button", className: "offgrid-hub-small", text: "Refresh status" });
  wallBody.append(
    wallStatusText,
    wallPinForm,
    make("label", { for: "offgrid-hub-wall-auto", text: "Auto-lock this screen" }),
    wallAutoLock,
    make("div", { className: "offgrid-hub-row" }, [wallLockButton, wallRefreshButton])
  );
  wallSection.append(wallNote, wallError, wallBody);

  const wallState = {
    available: true,
    loaded: false,
    pinSet: false,
    locked: false,
    autoLockSeconds: 0,
    retryAfter: 0,
    minPinLength: 4,
    maxPinLength: 12,
    idle: {}
  };
  let wallLoading = false;
  let wallBusy = false;
  let unlockBusy = false;
  let wallPollBusy = false;
  let lastActivity = Date.now();
  let lastActivityReport = 0;
  let activityReportBusy = false;

  const lockOverlay = make("div", {
    id: "offgrid-hub-lock-overlay",
    className: "offgrid-hub-lock-overlay",
    role: "dialog",
    "aria-modal": "true",
    "aria-labelledby": "offgrid-hub-lock-title",
    hidden: true
  });
  const lockPin = make("input", {
    id: "offgrid-hub-unlock-pin",
    type: "password",
    inputmode: "numeric",
    autocomplete: "off",
    maxlength: "12",
    pattern: "[0-9]*"
  });
  const lockPinSubmit = make("button", { id: "offgrid-hub-unlock-submit", type: "submit", className: "offgrid-hub-primary", text: "Unlock" });
  const lockPinForm = make("form", { id: "offgrid-hub-unlock-form" }, [
    make("label", { for: "offgrid-hub-unlock-pin", text: "PIN" }),
    lockPin,
    lockPinSubmit
  ]);
  const lockKey = make("input", {
    id: "offgrid-hub-unlock-key",
    type: "password",
    autocomplete: "current-password",
    spellcheck: "false"
  });
  const lockKeySubmit = make("button", { type: "submit", className: "offgrid-hub-primary", text: "Unlock with access key" });
  const lockKeyForm = make("form", { id: "offgrid-hub-key-unlock-form" }, [
    make("label", { for: "offgrid-hub-unlock-key", text: "Studio access key" }),
    lockKey,
    lockKeySubmit
  ]);
  const lockFallback = make("details", { id: "offgrid-hub-key-fallback", className: "offgrid-hub-key-fallback" }, [
    make("summary", { text: "Use access key instead" }),
    lockKeyForm
  ]);
  const lockError = make("p", { id: "offgrid-hub-lock-error", className: "offgrid-hub-error", role: "alert", "aria-live": "polite", hidden: true });
  const lockTime = make("p", { id: "offgrid-hub-lock-time", className: "offgrid-hub-lock-time", "aria-hidden": "true" });
  const lockIdle = make("p", { id: "offgrid-hub-lock-idle", className: "offgrid-hub-lock-idle" });
  lockOverlay.appendChild(
    make("div", { className: "offgrid-hub-lock-card" }, [
      make("div", { className: "offgrid-hub-lock-brand" }, [
        make("span", { className: "offgrid-hub-lock-mark", text: "OG", "aria-hidden": "true" }),
        make("span", {}, [
          make("strong", { text: "OffGrid" }),
          make("small", { text: "private Studio" })
        ])
      ]),
      make("p", { className: "offgrid-hub-lock-eyebrow", text: "Wall lock" }),
      make("h2", { id: "offgrid-hub-lock-title", text: "Studio is locked" }),
      lockTime,
      lockIdle,
      lockPinForm,
      lockFallback,
      lockError,
      make("p", { className: "offgrid-hub-hint", text: "Other signed-in devices stay signed in." })
    ])
  );

  const autoLockLabel = (seconds) => {
    if (seconds === 0) return "Off";
    if (seconds === 60) return "1 minute";
    if (seconds === 300) return "5 minutes";
    if (seconds === 900) return "15 minutes";
    return String(seconds) + " seconds";
  };

  const updateLockClock = () => {
    try {
      lockTime.textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    } catch (ignored) {
      lockTime.textContent = "";
    }
    const title = wallState.idle && typeof wallState.idle.latest_title === "string"
      ? wallState.idle.latest_title.trim()
      : "";
    lockIdle.textContent = title ? "Last chat: " + title.slice(0, 120) : "Locked and idle.";
  };

  const showLockOverlay = (locked) => {
    if (locked) {
      if (lockOverlay.hidden) {
        setError(lockError, "");
        lockPin.value = "";
        lockKey.value = "";
        lockFallback.open = false;
      }
      lockOverlay.hidden = false;
      document.body.classList.add("offgrid-hub-locked");
      updateLockClock();
      if (!lockOverlay.contains(document.activeElement)) {
        setTimeout(() => {
          if (!lockOverlay.hidden && !lockOverlay.contains(document.activeElement)) {
            try { lockPin.focus(); } catch (ignored) { /* ignore */ }
          }
        }, 0);
      }
    } else {
      lockOverlay.hidden = true;
      document.body.classList.remove("offgrid-hub-locked");
      setError(lockError, "");
      lockPin.value = "";
      lockKey.value = "";
      lockFallback.open = false;
    }
  };

  const setAutoLockSelect = (seconds) => {
    const value = String(seconds);
    let found = false;
    for (const option of Array.from(wallAutoLock.options)) {
      if (option.value === value) found = true;
    }
    if (!found) {
      wallAutoLock.appendChild(make("option", { value: value, text: autoLockLabel(seconds) }));
    }
    if (document.activeElement !== wallAutoLock) wallAutoLock.value = value;
  };

  const extractWall = (payload) => {
    const root = payload && typeof payload === "object" ? payload : {};
    const nestedWall = root.wall && typeof root.wall === "object" ? root.wall : {};
    let status = root;
    if (root.status && typeof root.status === "object") status = root.status;
    else if (root.wall && typeof root.wall === "object") status = root.wall;
    const idleCandidates = [
      root.idle_view,
      nestedWall.idle_view,
      status.idle_view,
      root.idle,
      nestedWall.idle,
      status.idle
    ];
    let idle = {};
    for (const candidate of idleCandidates) {
      if (candidate && typeof candidate === "object" && Object.keys(candidate).length) {
        idle = candidate;
        break;
      }
    }
    return { status, idle };
  };

  const applyWallStatus = (payload) => {
    const parsed = extractWall(payload);
    const status = parsed.status;
    if (typeof status.pin_set === "boolean") wallState.pinSet = status.pin_set;
    else if (typeof status.pinSet === "boolean") wallState.pinSet = status.pinSet;
    if (typeof status.locked === "boolean") wallState.locked = status.locked;
    const autoLock = Number(status.auto_lock_seconds != null ? status.auto_lock_seconds : status.autoLockSeconds);
    if (Number.isFinite(autoLock) && autoLock >= 0) wallState.autoLockSeconds = Math.round(autoLock);
    const retry = Number(status.retry_after != null ? status.retry_after : status.retryAfter);
    wallState.retryAfter = Number.isFinite(retry) && retry > 0 ? retry : 0;
    const minPin = Number(status.min_pin_length);
    if (Number.isFinite(minPin) && minPin >= 4 && minPin <= 12) wallState.minPinLength = Math.round(minPin);
    const maxPin = Number(status.max_pin_length);
    if (Number.isFinite(maxPin) && maxPin >= wallState.minPinLength && maxPin <= 12) wallState.maxPinLength = Math.round(maxPin);
    wallState.idle = parsed.idle && typeof parsed.idle === "object" ? parsed.idle : {};
    wallState.loaded = true;
    renderWallPanel();
    showLockOverlay(wallState.locked);
  };

  const renderWallPanel = () => {
    if (!wallState.available) {
      wallBody.hidden = true;
      return;
    }
    wallBody.hidden = false;
    const parts = [];
    if (wallState.loaded) {
      parts.push(wallState.pinSet ? "PIN is set" : "No PIN set");
      parts.push(wallState.locked ? "Locked" : "Unlocked");
      parts.push("Auto-lock: " + autoLockLabel(wallState.autoLockSeconds));
      if (wallState.retryAfter > 1) parts.push("Try again in " + Math.ceil(wallState.retryAfter) + "s");
    } else {
      parts.push("Checking wall lock…");
    }
    wallStatusText.textContent = parts.join(" · ");
    wallCurrentWrap.hidden = !wallState.pinSet;
    wallCurrentPin.minLength = wallState.minPinLength;
    wallCurrentPin.maxLength = wallState.maxPinLength;
    wallNewPin.minLength = wallState.minPinLength;
    wallNewPin.maxLength = wallState.maxPinLength;
    wallConfirmPin.minLength = wallState.minPinLength;
    wallConfirmPin.maxLength = wallState.maxPinLength;
    wallSavePin.textContent = wallState.pinSet ? "Change PIN" : "Set PIN";
    wallClearPin.hidden = !wallState.pinSet;
    wallSavePin.disabled = wallBusy || !wallState.available;
    wallClearPin.disabled = wallBusy || !wallState.pinSet;
    wallLockButton.disabled = wallBusy || !wallState.available;
    wallRefreshButton.disabled = wallLoading || !wallState.available;
    wallAutoLock.disabled = wallBusy || !wallState.available;
    setAutoLockSelect(wallState.autoLockSeconds);
  };

  const markWallUnavailable = (message) => {
    wallState.available = false;
    wallBody.hidden = true;
    showLockOverlay(false);
    setError(wallError, "");
    setStatus(wallNote, message);
  };

  const loadWallStatus = async (options) => {
    const settings = options || {};
    const silent = Boolean(settings.silent);
    if (wallLoading || !wallState.available) return;
    wallLoading = true;
    if (!silent) setError(wallError, "");
    try {
      const data = await requestJson("/v1/offgrid/wall");
      wallState.available = true;
      applyWallStatus(data);
    } catch (error) {
      const message = gracefulMessage(error, "wall");
      if (message) {
        markWallUnavailable(message);
      } else if (!silent) {
        setError(wallError, friendlyError(error, "Wall lock status could not be loaded."));
      }
    } finally {
      wallLoading = false;
      renderWallPanel();
    }
  };

  const reportWallActivity = async (force) => {
    if (!wallState.available || wallState.locked || activityReportBusy) return;
    if (unlockBusy && force !== true) return;
    const now = Date.now();
    if (!force && now - lastActivityReport < 10000) return;
    lastActivityReport = now;
    activityReportBusy = true;
    try {
      await requestJson("/v1/offgrid/wall/activity", { method: "POST", body: {} });
    } catch (ignored) {
      // Activity reporting is non-fatal; the local timer still works.
    } finally {
      activityReportBusy = false;
    }
  };

  const markActivity = (force) => {
    lastActivity = Date.now();
    if (force === true) lastActivityReport = 0;
    return reportWallActivity(force === true);
  };

  const lockWall = async (fromAutoLock) => {
    if (wallBusy || !wallState.available) return;
    wallBusy = true;
    setError(wallError, "");
    renderWallPanel();
    try {
      const data = await requestJson("/v1/offgrid/wall/lock", { method: "POST", body: {} });
      wallState.locked = true;
      if (data && typeof data === "object" && (data.locked !== undefined || (data.status && data.status.locked !== undefined) || (data.wall && data.wall.locked !== undefined))) {
        applyWallStatus(data);
        wallState.locked = true;
        showLockOverlay(true);
      } else {
        renderWallPanel();
        showLockOverlay(true);
      }
      setStatus(wallNote, fromAutoLock ? "Locked after idle time." : "Wall locked.");
      await loadWallStatus({ silent: true });
    } catch (error) {
      const message = gracefulMessage(error, "wall");
      if (message) markWallUnavailable(message);
      else setError(wallError, friendlyError(error, "This screen could not be locked."));
    } finally {
      wallBusy = false;
      renderWallPanel();
    }
  };

  const unlockWall = async (body, errorElement) => {
    if (unlockBusy) return;
    unlockBusy = true;
    unlockBusySetButtons(true);
    setError(errorElement, "");
    try {
      await requestJson("/v1/offgrid/wall/unlock", { method: "POST", body });
      wallState.locked = false;
      lockPin.value = "";
      lockKey.value = "";
      showLockOverlay(false);
      await markActivity(true);
      setStatus(wallNote, "Wall unlocked.");
      await loadWallStatus({ silent: true });
    } catch (error) {
      if (error instanceof HubApiError) {
        if (error.status === 401 || error.status === 403) {
          setError(errorElement, "That PIN or access key was not accepted.");
        } else if (error.status === 429) {
          const wait = error.retryAfter > 0 ? " Wait " + error.retryAfter + " seconds." : " Wait a moment.";
          setError(errorElement, (error.message || "Too many tries.") + wait);
        } else if (error.status === 404 || error.status === 503) {
          setError(errorElement, "Wall unlock is not available on this Studio.");
        } else {
          setError(errorElement, friendlyError(error, "The wall could not be unlocked."));
        }
      } else {
        setError(errorElement, friendlyError(error, "The wall could not be unlocked."));
      }
      lockPin.value = "";
      lockKey.value = "";
      try { lockPin.focus(); } catch (ignored) { /* ignore */ }
    } finally {
      unlockBusy = false;
      unlockBusySetButtons(false);
    }
  };

  const unlockBusySetButtons = (busy) => {
    lockPinSubmit.disabled = busy;
    lockKeySubmit.disabled = busy;
    lockPin.disabled = busy;
    lockKey.disabled = busy;
  };

  wallPinForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (wallBusy || !wallState.available) return;
    setError(wallError, "");
    const current = wallCurrentPin.value.trim();
    const newPin = wallNewPin.value.trim();
    const confirmPin = wallConfirmPin.value.trim();
    const digits = /^\d+$/;
    if (!digits.test(newPin) || newPin.length < wallState.minPinLength || newPin.length > wallState.maxPinLength) {
      setError(wallError, "Use " + wallState.minPinLength + " to " + wallState.maxPinLength + " digits for the new PIN.");
      wallNewPin.focus();
      return;
    }
    if (newPin !== confirmPin) {
      setError(wallError, "The new PIN and confirmation do not match.");
      wallConfirmPin.focus();
      return;
    }
    if (wallState.pinSet && (!digits.test(current) || current.length < wallState.minPinLength)) {
      setError(wallError, "Enter your current PIN to change it.");
      wallCurrentPin.focus();
      return;
    }
    wallBusy = true;
    renderWallPanel();
    try {
      const body = { action: wallState.pinSet ? "change" : "set", new_pin: newPin };
      if (wallState.pinSet) body.current_pin = current;
      await requestJson("/v1/offgrid/wall/pin", { method: "POST", body });
      setStatus(wallNote, wallState.pinSet ? "PIN changed." : "PIN set.");
      await loadWallStatus({ silent: true });
      markActivity();
    } catch (error) {
      const message = gracefulMessage(error, "wall");
      if (message) markWallUnavailable(message);
      else setError(wallError, friendlyError(error, "The PIN could not be saved."));
    } finally {
      wallBusy = false;
      wallCurrentPin.value = "";
      wallNewPin.value = "";
      wallConfirmPin.value = "";
      renderWallPanel();
    }
  });

  wallClearPin.addEventListener("click", async () => {
    if (wallBusy || !wallState.available || !wallState.pinSet) return;
    setError(wallError, "");
    const current = wallCurrentPin.value.trim();
    if (!/^\d+$/.test(current) || current.length < wallState.minPinLength) {
      setError(wallError, "Enter your current PIN before clearing it.");
      wallCurrentPin.focus();
      return;
    }
    if (!window.confirm("Clear the wall PIN? Access-key unlock will still work.")) return;
    wallBusy = true;
    renderWallPanel();
    try {
      await requestJson("/v1/offgrid/wall/pin", {
        method: "POST",
        body: { action: "clear", current_pin: current }
      });
      setStatus(wallNote, "PIN cleared. Access-key unlock still works.");
      await loadWallStatus({ silent: true });
    } catch (error) {
      const message = gracefulMessage(error, "wall");
      if (message) markWallUnavailable(message);
      else setError(wallError, friendlyError(error, "The PIN could not be cleared."));
    } finally {
      wallBusy = false;
      wallCurrentPin.value = "";
      wallNewPin.value = "";
      wallConfirmPin.value = "";
      renderWallPanel();
    }
  });

  wallAutoLock.addEventListener("change", async () => {
    if (wallBusy || !wallState.available) return;
    const seconds = Number(wallAutoLock.value);
    if (!Number.isFinite(seconds) || seconds < 0) return;
    wallBusy = true;
    setError(wallError, "");
    renderWallPanel();
    try {
      await requestJson("/v1/offgrid/wall/auto-lock", {
        method: "POST",
        body: { seconds }
      });
      await markActivity(true);
      setStatus(wallNote, seconds > 0 ? "Auto-lock set to " + autoLockLabel(seconds) + "." : "Auto-lock is off.");
      await loadWallStatus({ silent: true });
    } catch (error) {
      const message = gracefulMessage(error, "wall");
      if (message) markWallUnavailable(message);
      else setError(wallError, friendlyError(error, "Auto-lock could not be changed."));
      await loadWallStatus({ silent: true });
    } finally {
      wallBusy = false;
      renderWallPanel();
    }
  });

  wallLockButton.addEventListener("click", () => lockWall(false));
  wallRefreshButton.addEventListener("click", () => loadWallStatus({ silent: false }));

  lockPinForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const pin = lockPin.value.trim();
    if (!/^\d+$/.test(pin)) {
      setError(lockError, "Enter your PIN.");
      lockPin.focus();
      return;
    }
    await unlockWall({ pin }, lockError);
  });

  lockKeyForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const key = lockKey.value.trim();
    if (!key) {
      setError(lockError, "Enter the Studio access key.");
      lockKey.focus();
      return;
    }
    await unlockWall({ access_key: key }, lockError);
  });

  for (const name of ["pointerdown", "keydown", "touchstart", "input", "scroll", "click"]) {
    document.addEventListener(name, () => markActivity(false), { passive: true });
  }

  setInterval(() => {
    if (lockOverlay.hidden || document.hidden) return;
    updateLockClock();
  }, 1000);

  setInterval(() => {
    if (document.hidden || !wallState.available || wallState.locked || wallBusy) return;
    if (wallState.autoLockSeconds > 0 && Date.now() - lastActivity >= wallState.autoLockSeconds * 1000) {
      lockWall(true);
    }
  }, 5000);

  setInterval(() => {
    if (document.hidden || !wallState.available || wallPollBusy) return;
    wallPollBusy = true;
    Promise.resolve(loadWallStatus({ silent: true })).finally(() => {
      wallPollBusy = false;
    });
  }, 20000);

  /* ------------------------------------------------------------------ */
  /* Security (HTTPS) section                                            */
  /* ------------------------------------------------------------------ */
  const securitySection = tabPanels[3];
  const tlsStatus = make("p", { id: "offgrid-hub-tls-status", className: "offgrid-hub-status", role: "status", "aria-live": "polite", text: "Checking HTTPS status…" });
  const tlsFingerprintWrap = make("div", { id: "offgrid-hub-tls-fingerprint-wrap", hidden: true }, [
    make("p", { text: "Certificate SHA-256 fingerprint" }),
    make("code", { id: "offgrid-hub-tls-fingerprint", className: "offgrid-hub-mono offgrid-hub-fingerprint" })
  ]);
  const tlsGuidance = make("p", { id: "offgrid-hub-tls-guidance", className: "offgrid-hub-note" });
  securitySection.append(
    make("h3", { text: "Connection security" }),
    make("p", {
      text: "HTTPS protects the access key, cookie and chat text on local Wi-Fi. It also enables microphone, screen wake lock and installable-page features."
    }),
    tlsStatus,
    tlsFingerprintWrap,
    tlsGuidance
  );
  let tlsLoading = false;

  const loadTlsStatus = async () => {
    if (tlsLoading) return;
    tlsLoading = true;
    try {
      const data = await requestJson("/v1/offgrid/tls");
      const info = data && data.tls && typeof data.tls === "object" ? data.tls : data;
      if (info && info.enabled === true) {
        tlsStatus.textContent = "HTTPS is on.";
        const fingerprint = typeof info.fingerprint === "string" ? info.fingerprint : "";
        if (fingerprint) {
          tlsFingerprintWrap.hidden = false;
          const target = tlsFingerprintWrap.querySelector("#offgrid-hub-tls-fingerprint");
          if (target) target.textContent = fingerprint;
        } else {
          tlsFingerprintWrap.hidden = true;
        }
        tlsGuidance.textContent = typeof info.guidance === "string" && info.guidance
          ? info.guidance
          : "Compare this fingerprint with the browser certificate details before you continue.";
      } else {
        tlsStatus.textContent = "HTTPS is off.";
        tlsFingerprintWrap.hidden = true;
        tlsGuidance.textContent = typeof info.guidance === "string" && info.guidance
          ? info.guidance
          : "Start the hub with HTTPS to protect keys and chat text on Wi-Fi.";
      }
    } catch (error) {
      const message = gracefulMessage(error, "security");
      if (message) {
        tlsStatus.textContent = "HTTPS status is not available.";
        tlsFingerprintWrap.hidden = true;
        tlsGuidance.textContent = "";
      } else {
        tlsStatus.textContent = "HTTPS status could not be checked.";
        tlsFingerprintWrap.hidden = true;
        tlsGuidance.textContent = "";
      }
    } finally {
      tlsLoading = false;
    }
  };

  /* ------------------------------------------------------------------ */
  /* Guard banner                                                        */
  /* ------------------------------------------------------------------ */
  const guardBanner = make("section", {
    id: "offgrid-hub-guard-banner",
    className: "offgrid-hub-guard-banner",
    role: "status",
    "aria-live": "polite",
    "aria-label": "Hub guard status",
    hidden: true
  });
  const guardTitle = make("strong", { id: "offgrid-hub-guard-title", className: "offgrid-hub-guard-title", text: "Guard" });
  const guardDetail = make("span", { id: "offgrid-hub-guard-detail", className: "offgrid-hub-guard-detail" });
  const guardCancel = make("button", {
    id: "offgrid-hub-guard-cancel",
    type: "button",
    className: "offgrid-hub-small offgrid-hub-danger",
    text: "Cancel active chat",
    hidden: true
  });
  const guardLast = make("p", { id: "offgrid-hub-guard-last", className: "offgrid-hub-guard-last", text: "last event: none" });
  guardBanner.append(
    make("div", { className: "offgrid-hub-guard-row" }, [guardTitle, guardDetail, guardCancel]),
    guardLast
  );

  let guardInFlight = false;
  let guardStopped = false;
  let guardCancelBusy = false;
  let currentGuardActiveId = "";

  const lastOfKind = (recent, kind) => {
    for (let index = recent.length - 1; index >= 0; index -= 1) {
      const item = recent[index];
      if (item && typeof item === "object" && item.kind === kind) return item;
    }
    return null;
  };

  const renderGuardBanner = (payload) => {
    const data = payload && typeof payload === "object" ? payload : {};
    const load = data.load && typeof data.load === "object" ? data.load : {};
    const events = data.events && typeof data.events === "object" ? data.events : {};
    const recent = Array.isArray(data.recent) ? data.recent : [];
    let lastEvent = events.last_event && typeof events.last_event === "object" ? events.last_event : null;
    if (!lastEvent && recent.length) {
      const candidate = recent[recent.length - 1];
      if (candidate && typeof candidate === "object") lastEvent = candidate;
    }
    if (!lastEvent && data.last_event && typeof data.last_event === "object") lastEvent = data.last_event;

    const activeId = typeof load.active === "string" ? load.active : "";
    currentGuardActiveId = activeId;
    let queuedCount = 0;
    if (Array.isArray(load.queued)) queuedCount = load.queued.length;
    else {
      const queuedNumber = Number(load.queued);
      if (Number.isFinite(queuedNumber) && queuedNumber > 0) queuedCount = queuedNumber;
    }
    const cooldown = Number(load.cooldown_remaining);
    const cooldownSeconds = Number.isFinite(cooldown) && cooldown > 0 ? cooldown : 0;
    const paused = events.paused === true || (lastEvent && lastEvent.kind === "paused" && events.paused === undefined);
    const reasonFor = (event) => {
      if (!event || typeof event !== "object") return "";
      return String(event.reason || event.detail || "");
    };
    let stateClass = "offgrid-hub-guard-ready";
    let title = "Guard ready";
    let detail = "";
    let lastLine = "";
    if (typeof data.last_event === "string" && data.last_event.trim()) {
      lastLine = data.last_event.trim();
    } else if (typeof data.last_event_line === "string" && data.last_event_line.trim()) {
      lastLine = data.last_event_line.trim();
    } else if (lastEvent) {
      const reason = reasonFor(lastEvent);
      lastLine = "last event: " + String(lastEvent.kind || "event") + (reason ? " (" + reason + ")" : "");
    } else {
      lastLine = "last event: none";
    }

    if (paused) {
      stateClass = "offgrid-hub-guard-paused";
      title = "Paused";
      const pausedEvent = lastOfKind(recent, "paused") || (lastEvent && lastEvent.kind === "paused" ? lastEvent : null);
      detail = reasonFor(pausedEvent) || "The battery or heat guard paused Studio.";
    } else if (lastEvent && lastEvent.kind === "unavailable") {
      stateClass = "offgrid-hub-guard-unavailable";
      title = "Guard unavailable";
      const unavailableEvent = lastOfKind(recent, "unavailable") || lastEvent;
      detail = reasonFor(unavailableEvent) || "Battery reading or guard policy is unavailable.";
    } else if (activeId) {
      stateClass = "offgrid-hub-guard-busy";
      title = "Chat busy";
      const busy = ["1 active"];
      if (queuedCount) busy.push(plural(queuedCount, "waiting"));
      if (cooldownSeconds > 0) busy.push("cool-down " + Math.ceil(cooldownSeconds) + "s");
      detail = busy.join(" · ");
    } else if (queuedCount) {
      stateClass = "offgrid-hub-guard-busy";
      title = "Chats waiting";
      detail = plural(queuedCount, "waiting");
      if (cooldownSeconds > 0) detail += " · cool-down " + Math.ceil(cooldownSeconds) + "s";
    } else if (cooldownSeconds > 0) {
      stateClass = "offgrid-hub-guard-busy";
      title = "Cooling down";
      detail = "Next chat in " + Math.ceil(cooldownSeconds) + "s.";
    }

    guardTitle.textContent = title;
    guardDetail.textContent = detail;
    guardLast.textContent = lastLine;
    guardBanner.classList.remove(
      "offgrid-hub-guard-ready",
      "offgrid-hub-guard-paused",
      "offgrid-hub-guard-unavailable",
      "offgrid-hub-guard-busy"
    );
    guardBanner.classList.add(stateClass);
    guardBanner.hidden = false;
    guardCancel.hidden = !activeId;
    guardCancel.disabled = guardCancelBusy;
    guardCancel.textContent = guardCancelBusy ? "Cancelling…" : "Cancel active chat";
    if (activeId) guardCancel.title = "Cancel active chat request";
  };

  const loadGuard = async () => {
    if (guardInFlight || guardStopped) return;
    guardInFlight = true;
    try {
      const data = await requestJson("/v1/offgrid/guard");
      renderGuardBanner(data);
    } catch (error) {
      if (error instanceof HubApiError && [401, 403].includes(error.status)) {
        guardBanner.hidden = true;
      } else if (error instanceof HubApiError && [404, 503].includes(error.status)) {
        guardStopped = true;
        guardBanner.hidden = true;
      }
    } finally {
      guardInFlight = false;
    }
  };

  guardCancel.addEventListener("click", async () => {
    const id = currentGuardActiveId;
    if (!id || guardCancelBusy) return;
    guardCancelBusy = true;
    guardCancel.disabled = true;
    guardCancel.textContent = "Cancelling…";
    try {
      await requestJson("/v1/offgrid/chat/cancel", {
        method: "POST",
        body: { id }
      });
      guardDetail.textContent = "Cancel requested.";
    } catch (error) {
      guardDetail.textContent = friendlyError(error, "The chat could not be cancelled.");
    } finally {
      setTimeout(() => {
        guardCancelBusy = false;
        loadGuard();
      }, 500);
    }
  });

  /* ------------------------------------------------------------------ */
  /* Peer wake buttons                                                   */
  /* ------------------------------------------------------------------ */
  const peersList = document.getElementById("offgrid-peers-list");
  const peerWakeInfo = new Map();
  let peerWakeInFlight = false;
  let peerWakeUnavailableUntil = 0;

  const removeWakeButtons = () => {
    if (!peersList) return;
    for (const button of Array.from(peersList.querySelectorAll(".offgrid-hub-wake"))) {
      button.remove();
    }
  };

  const wakePeer = async (name, button) => {
    if (!name || !button || button.disabled) return;
    button.disabled = true;
    button.textContent = "Waking…";
    button.classList.remove("offgrid-hub-wake-ok", "offgrid-hub-wake-error");
    let ok = false;
    let detail = "";
    try {
      const data = await requestJson("/v1/offgrid/fleet/wake", {
        method: "POST",
        body: { name }
      });
      const result = data && data.wake && typeof data.wake === "object" ? data.wake : data;
      if (result && result.ok === false) {
        throw new Error(errorMessage(result, "The wake packet could not be sent."));
      }
      ok = true;
      button.textContent = "Woke";
      button.classList.add("offgrid-hub-wake-ok");
      button.title = "Wake packet sent to " + name + ".";
      detail = button.title;
    } catch (error) {
      button.textContent = "Failed";
      button.classList.add("offgrid-hub-wake-error");
      button.title = friendlyError(error, "Wake failed.");
      detail = button.title;
    }
    button.setAttribute("aria-label", detail || ("Wake " + name));
    setTimeout(() => {
      if (!button.isConnected) return;
      button.disabled = false;
      button.textContent = "Wake";
      button.classList.remove("offgrid-hub-wake-ok", "offgrid-hub-wake-error");
      button.title = "Wake " + name + " over the LAN";
      button.setAttribute("aria-label", "Wake " + name);
    }, ok ? 3000 : 4500);
  };

  const syncPeerWakeButtons = () => {
    if (!peersList) return;
    const rows = Array.from(peersList.querySelectorAll("li.offgrid-peer"));
    for (const row of rows) {
      const nameNode = row.querySelector(".offgrid-peer-name");
      const name = nameNode ? String(nameNode.textContent || "").trim() : "";
      const peer = name ? peerWakeInfo.get(name) : null;
      const existing = row.querySelector(".offgrid-hub-wake");
      if (!peer) {
        if (existing) existing.remove();
        continue;
      }
      if (existing) continue;
      const button = make("button", {
        type: "button",
        className: "offgrid-hub-wake",
        text: "Wake",
        title: "Wake " + name + " over the LAN",
        "aria-label": "Wake " + name,
        "data-peer-name": name
      });
      button.addEventListener("click", (event) => {
        event.preventDefault();
        event.stopPropagation();
        wakePeer(name, button);
      });
      row.appendChild(button);
    }
    if (!rows.length) removeWakeButtons();
  };

  const loadPeerWakeInfo = async () => {
    if (!peersList || peerWakeInFlight) return;
    if (Date.now() < peerWakeUnavailableUntil) return;
    peerWakeInFlight = true;
    try {
      const response = await fetch("/v1/offgrid/fleet", {
        method: "GET",
        credentials: "same-origin",
        cache: "no-store",
        headers: { Accept: "application/json" }
      });
      if (!response.ok) {
        if ([401, 403, 404, 503].includes(response.status)) {
          peerWakeInfo.clear();
          peerWakeUnavailableUntil = Date.now() + 60000;
          removeWakeButtons();
        }
        return;
      }
      let data = null;
      try { data = await response.json(); } catch (ignored) { data = null; }
      const peers = data && Array.isArray(data.peers) ? data.peers : [];
      const next = new Map();
      for (const peer of peers) {
        if (!peer || typeof peer !== "object" || !peer.name) continue;
        if (peer.mac || peer.wake_available) next.set(String(peer.name), peer);
      }
      peerWakeInfo.clear();
      for (const [name, peer] of next.entries()) peerWakeInfo.set(name, peer);
      syncPeerWakeButtons();
    } catch (ignored) {
      // Fleet wake is optional; a failed poll must not disturb the page.
    } finally {
      peerWakeInFlight = false;
    }
  };

  let wakeSyncScheduled = false;
  const scheduleWakeSync = () => {
    if (wakeSyncScheduled) return;
    wakeSyncScheduled = true;
    Promise.resolve().then(() => {
      wakeSyncScheduled = false;
      syncPeerWakeButtons();
    });
  };
  if (peersList && typeof MutationObserver === "function") {
    const observer = new MutationObserver(scheduleWakeSync);
    observer.observe(peersList, { childList: true });
  }

  /* ------------------------------------------------------------------ */
  /* Tabs, open/close and startup                                        */
  /* ------------------------------------------------------------------ */
  let activeTab = "devices";

  const selectTab = (name, focus, refresh) => {
    activeTab = name;
    for (const button of tabButtons) {
      const selected = button.dataset.hubTab === name;
      button.setAttribute("aria-selected", selected ? "true" : "false");
      button.tabIndex = selected ? 0 : -1;
      if (selected && focus) button.focus();
    }
    for (const section of tabPanels) {
      section.hidden = section.dataset.hubPanel !== name;
    }
    if (!refresh) return;
    if (name === "devices") loadDevices();
    else if (name === "history") loadHistory();
    else if (name === "wall") loadWallStatus({ silent: false });
    else if (name === "security") loadTlsStatus();
  };

  const openPanel = () => {
    panel.hidden = false;
    toggle.setAttribute("aria-expanded", "true");
    selectTab(activeTab, false, true);
  };

  const closePanel = () => {
    panel.hidden = true;
    toggle.setAttribute("aria-expanded", "false");
  };

  toggle.addEventListener("click", () => {
    if (panel.hidden) openPanel();
    else closePanel();
  });
  panelClose.addEventListener("click", () => {
    closePanel();
    toggle.focus();
  });
  for (const button of tabButtons) {
    button.addEventListener("click", () => selectTab(button.dataset.hubTab, false, true));
    button.addEventListener("keydown", (event) => {
      if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
      event.preventDefault();
      const index = tabButtons.indexOf(button);
      const next = (index + (event.key === "ArrowRight" ? 1 : -1) + tabButtons.length) % tabButtons.length;
      selectTab(tabButtons[next].dataset.hubTab, true, true);
    });
  }
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !lockOverlay.hidden || panel.hidden) return;
    closePanel();
    toggle.focus();
  });

  document.body.appendChild(guardBanner);
  document.body.appendChild(lockOverlay);
  renderWallPanel();

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) return;
    loadGuard();
    if (wallState.available) loadWallStatus({ silent: true });
    if (!historyAvailable) return;
  });

  setInterval(() => loadGuard(), 10000);
  setInterval(() => {
    if (!document.hidden) loadPeerWakeInfo();
  }, 15000);

  loadGuard();
  loadWallStatus({ silent: false });
  loadPeerWakeInfo();
})();
