/* OffGrid Home: the small phone surface served by the local phone gateway. */
(() => {
  "use strict";

  const HOME_URL = "/phone/api/home";
  const CONTROL_URL = "/phone/api/control";
  const ARMED_URL = "/phone/api/armed";
  const REMOTE_URL = "/phone/api/remote";
  const REMOTE_ALERT_URL = "/phone/api/remote/alert";
  const SCOUT_URL = "/phone/api/scout";
  const LAYOUT_KEY = "offgrid-phone-dashboard-v1";
  const DEFAULT_WIDGETS = ["battery", "water", "indoor_temp", "armed"];
  const FALLBACK_CATALOG = [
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

  const refresh = document.getElementById("refresh");
  const installCard = document.getElementById("install-card");
  const installButton = document.getElementById("install-button");
  const installCopy = document.getElementById("install-copy");
  const errorBox = document.getElementById("error");
  const status = document.getElementById("status");
  const policy = document.getElementById("policy");
  const updated = document.getElementById("updated");
  const scoutCard = document.getElementById("scout-card");
  const scoutVisual = document.getElementById("scout-visual");
  const scoutImage = document.getElementById("scout-image");
  const scoutLine = document.getElementById("scout-line");
  const dashboardSection = document.getElementById("dashboard-section");
  const dashboardBox = document.getElementById("dashboard");
  const customizeToggle = document.getElementById("customize-toggle");
  const tray = document.getElementById("widget-tray");
  const trayList = document.getElementById("tray-list");
  const controlsSection = document.getElementById("controls-section");
  const controlsBox = document.getElementById("controls");
  const devicesSection = document.getElementById("devices-section");
  const devicesBox = document.getElementById("devices");
  const deviceCount = document.getElementById("device-count");
  const empty = document.getElementById("empty");
  const remoteSection = document.getElementById("remote-section");
  const remoteState = document.getElementById("remote-state");
  const remoteSummary = document.getElementById("remote-summary");
  const remoteBudget = document.getElementById("remote-budget");
  const remoteNote = document.getElementById("remote-note");
  const remoteAlertForm = document.getElementById("remote-alert-form");
  const remoteAlertTitle = document.getElementById("remote-alert-title");
  const remoteAlertText = document.getElementById("remote-alert-text");
  const remoteAlertLevel = document.getElementById("remote-alert-level");
  const remoteAlertSend = document.getElementById("remote-alert-send");
  const remoteAlertResult = document.getElementById("remote-alert-result");

  let deferredInstall = null;
  let loading = false;
  let snapshot = null;
  let armedBusy = false;
  let editing = false;
  let scoutAssetsLoaded = false;

  const text = (element, value) => {
    if (element && element.textContent !== value) element.textContent = value;
  };

  const node = (tag, className, value) => {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (value != null) element.textContent = String(value);
    return element;
  };

  const showError = (message) => {
    if (!errorBox) return;
    text(errorBox, message || "");
    if (message) errorBox.removeAttribute("hidden");
    else errorBox.setAttribute("hidden", "");
  };

  const setPolicy = (value, label) => {
    if (!policy) return;
    policy.textContent = label;
    policy.className = "pill " + value;
  };

  const errorText = (data, fallback) => {
    if (data && typeof data === "object") {
      if (data.error && typeof data.error === "object" && data.error.message) return String(data.error.message);
      if (typeof data.error === "string" && data.error) return data.error;
      if (typeof data.detail === "string" && data.detail) return data.detail;
      if (typeof data.message === "string" && data.message) return data.message;
    }
    return fallback;
  };

  const readError = async (response) => {
    try {
      return errorText(await response.json(), "");
    } catch (error) {
      return "";
    }
  };

  const displayWithUnit = (value, unit) => {
    const numberText = value == null || value === "" ? "" : String(value);
    if (!numberText) return "";
    const unitText = unit == null ? "" : String(unit).trim();
    if (!unitText) return numberText;
    return unitText === "%" ? numberText + "%" : numberText + " " + unitText;
  };

  const pointLabel = (point) =>
    point.description || String(point.name || "").replace(/_/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase());

  const pointAvailable = (point) => {
    if (!point) return false;
    if (typeof point.ok === "boolean") return point.ok;
    if (typeof point.state === "boolean") return true;
    return point.value !== "" && point.value != null;
  };

  const pointValue = (point) => {
    const display = displayWithUnit(point.value, point.unit);
    if (display) return display;
    if (typeof point.state === "boolean") return point.state ? "On" : "Off";
    return "No reading";
  };

  const renderPoints = (device) => {
    const card = node("article", "device");
    card.appendChild(node("h3", "", device.name || "Home"));
    (Array.isArray(device.points) ? device.points : []).forEach((point) => {
      const available = pointAvailable(point);
      const row = node("div", "point");
      const name = node("div", "point-name");
      name.appendChild(node("span", "", pointLabel(point)));
      name.appendChild(node("small", "", available ? point.kind : point.detail || "No reading"));
      row.appendChild(name);
      const value = node("div", "point-value" + (available ? "" : " bad"), available ? pointValue(point) : "Unavailable");
      row.appendChild(value);
      card.appendChild(row);
    });
    return card;
  };

  const renderControl = (control) => {
    const row = node("div", "control" + (control.state === true ? " on" : ""));
    const copy = node("div", "control-copy");
    copy.appendChild(node("strong", "", control.name || control.point));
    copy.appendChild(
      node(
        "small",
        "",
        control.state === true
          ? "On · " + control.device
          : control.state === false
            ? "Off · " + control.device
            : "No reading · " + control.device
      )
    );
    row.appendChild(copy);
    const button = node("button", "", control.state === true ? "Turn off" : "Turn on");
    button.type = "button";
    button.disabled = !control.available;
    button.addEventListener("click", () => {
      if (!button.disabled) sendControl(control, !(control.state === true), button);
    });
    row.appendChild(button);
    return row;
  };

  /* ---------------------------------------------------------------- */
  /* Dashboard layout and tiles                                       */
  /* ---------------------------------------------------------------- */

  const catalogFrom = (dashboard) => {
    const raw = dashboard && Array.isArray(dashboard.catalog) ? dashboard.catalog : [];
    const catalog = [];
    raw.forEach((item) => {
      if (!item || typeof item !== "object") return;
      const id = typeof item.id === "string" ? item.id : "";
      if (!id || catalog.some((entry) => entry.id === id)) return;
      catalog.push({
        id,
        label: typeof item.label === "string" && item.label ? item.label : id,
        kind: typeof item.kind === "string" && item.kind ? item.kind : "reading",
        description: typeof item.description === "string" ? item.description : ""
      });
    });
    return catalog.length ? catalog : FALLBACK_CATALOG.slice();
  };

  const sanitizeLayout = (value, allowed) => {
    if (!Array.isArray(value)) return null;
    const cleaned = [];
    value.forEach((entry) => {
      if (typeof entry !== "string") return;
      const id = entry.trim();
      if (!id || !allowed.has(id) || cleaned.includes(id)) return;
      cleaned.push(id);
    });
    if (value.length > 0 && cleaned.length === 0) return null;
    return cleaned;
  };

  const loadStoredLayout = () => {
    try {
      const raw = window.localStorage.getItem(LAYOUT_KEY);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (!Array.isArray(parsed)) return null;
      const cleaned = [];
      parsed.forEach((entry) => {
        if (typeof entry !== "string") return;
        const id = entry.trim();
        if (!id || cleaned.includes(id)) return;
        cleaned.push(id);
      });
      if (parsed.length > 0 && cleaned.length === 0) return null;
      return cleaned;
    } catch (error) {
      return null;
    }
  };

  let layout = loadStoredLayout();

  const saveLayout = () => {
    try {
      window.localStorage.setItem(LAYOUT_KEY, JSON.stringify(Array.isArray(layout) ? layout : []));
    } catch (error) {
      /* Private mode or full storage: the layout still works for this visit. */
    }
  };

  const fallbackLayout = (catalog) => {
    const items = catalog || catalogFrom(snapshot && snapshot.dashboard);
    const allowed = new Set(items.map((item) => item.id));
    const defaults =
      snapshot && snapshot.dashboard && Array.isArray(snapshot.dashboard.default)
        ? snapshot.dashboard.default
        : DEFAULT_WIDGETS;
    const cleaned = sanitizeLayout(defaults, allowed);
    if (cleaned && cleaned.length) return cleaned;
    return DEFAULT_WIDGETS.slice();
  };

  const editButton = (action, face, labelText, disabled, widgetId) => {
    const button = node("button", "tile-action tile-action-" + action, face);
    button.type = "button";
    button.dataset.action = action;
    button.setAttribute("aria-label", labelText);
    button.title = labelText;
    button.disabled = Boolean(disabled);
    button.addEventListener("click", () => handleTileAction(widgetId, action));
    return button;
  };

  const renderTile = (id, index, catalog, widgets) => {
    const catalogItem = catalog.find((item) => item.id === id) || {
      id,
      label: id,
      kind: "reading",
      description: ""
    };
    const widget = widgets && widgets[id] ? widgets[id] : null;
    const kind = (widget && widget.kind) || catalogItem.kind || "reading";
    const armedTile = kind === "armed" || id === "armed";
    const label = (widget && widget.label) || catalogItem.label || id;
    const tile = node("article", "tile" + (armedTile ? " tile-armed" : ""));
    tile.dataset.widget = id;
    if (editing) tile.classList.add("editing");
    if (armedTile) {
      const armed = Boolean(widget ? widget.value : false);
      tile.classList.toggle("is-armed", armed);
      tile.classList.toggle("is-disarmed", !armed);
      tile.appendChild(node("span", "tile-label", label));
      tile.appendChild(node("p", "tile-value", armed ? "Armed" : "Disarmed"));
      if (!editing) {
        const toggle = node("button", "armed-toggle", armed ? "Disarm house" : "Arm house");
        toggle.type = "button";
        toggle.id = "armed-toggle";
        toggle.setAttribute("aria-pressed", armed ? "true" : "false");
        toggle.setAttribute("aria-label", armed ? "Disarm the house" : "Arm the house");
        toggle.disabled = armedBusy || !widget;
        toggle.addEventListener("click", () => {
          if (!toggle.disabled) setArmed(!armed);
        });
        tile.appendChild(toggle);
      } else {
        tile.appendChild(node("p", "tile-note", "Finish editing to arm or disarm."));
      }
    } else {
      const available = Boolean(widget && widget.available && widget.display != null && widget.display !== "");
      tile.classList.toggle("tile-missing", !available);
      tile.appendChild(node("span", "tile-label", label));
      tile.appendChild(node("p", "tile-value", available ? String(widget.display) : "—"));
      if (!available) tile.appendChild(node("p", "tile-note", "No reading"));
    }
    if (editing) {
      const edit = node("div", "tile-edit");
      edit.appendChild(editButton("earlier", "↑", "Move " + label + " earlier", index === 0, id));
      edit.appendChild(editButton("later", "↓", "Move " + label + " later", index === layout.length - 1, id));
      edit.appendChild(editButton("remove", "Remove", "Remove " + label, false, id));
      tile.appendChild(edit);
    }
    return tile;
  };

  const focusEditControl = (id, preferred) => {
    if (!dashboardBox) return;
    const tile = dashboardBox.querySelector('[data-widget="' + id + '"]');
    if (!tile) {
      if (customizeToggle) customizeToggle.focus();
      return;
    }
    const wanted = tile.querySelector('[data-action="' + preferred + '"]');
    if (wanted && !wanted.disabled) {
      wanted.focus();
      return;
    }
    const enabled = Array.from(tile.querySelectorAll("button")).filter((button) => !button.disabled);
    if (enabled.length) enabled[0].focus();
    else if (customizeToggle) customizeToggle.focus();
  };

  const focusTrayWidget = (id) => {
    if (trayList) {
      const button = trayList.querySelector('[data-add-widget="' + id + '"]');
      if (button) {
        button.focus();
        return;
      }
    }
    if (customizeToggle) customizeToggle.focus();
  };

  const renderTray = (catalog, allowed) => {
    if (!trayList) return;
    trayList.replaceChildren();
    const current = Array.isArray(layout) ? layout : [];
    const available = catalog.filter((item) => allowed.has(item.id) && !current.includes(item.id));
    if (!available.length) {
      trayList.appendChild(node("p", "hint", "All widgets are on your dashboard."));
      return;
    }
    available.forEach((item) => {
      const button = node("button", "tray-item");
      button.type = "button";
      button.dataset.addWidget = item.id;
      button.appendChild(node("strong", "", "Add " + item.label));
      if (item.description) button.appendChild(node("small", "", item.description));
      button.addEventListener("click", () => addWidget(item.id));
      trayList.appendChild(button);
    });
  };

  const renderDashboard = () => {
    if (!dashboardBox) return;
    dashboardBox.replaceChildren();
    if (customizeToggle) {
      customizeToggle.textContent = editing ? "Done" : "Customize";
      customizeToggle.setAttribute("aria-pressed", editing ? "true" : "false");
      customizeToggle.setAttribute("aria-label", editing ? "Finish customizing the dashboard" : "Customize the dashboard");
    }
    if (document.body && document.body.classList) document.body.classList.toggle("editing", editing);
    if (!snapshot) {
      if (dashboardSection) dashboardSection.hidden = true;
      if (tray) tray.hidden = true;
      return;
    }
    if (dashboardSection) dashboardSection.hidden = false;
    const dashboard = snapshot.dashboard && typeof snapshot.dashboard === "object" ? snapshot.dashboard : {};
    const catalog = catalogFrom(dashboard);
    const allowed = new Set(catalog.map((item) => item.id));
    if (!Array.isArray(layout)) {
      layout = fallbackLayout(catalog);
    } else {
      const cleaned = sanitizeLayout(layout, allowed);
      if (cleaned === null) {
        layout = fallbackLayout(catalog);
      } else if (cleaned.length !== layout.length) {
        layout = cleaned;
        saveLayout();
      }
    }
    const widgets = dashboard.widgets && typeof dashboard.widgets === "object" ? dashboard.widgets : {};
    if (!layout.length) {
      dashboardBox.appendChild(node("p", "tile-empty", "Your dashboard is empty. Tap Customize to add widgets."));
    } else {
      layout.forEach((id, index) => {
        dashboardBox.appendChild(renderTile(id, index, catalog, widgets));
      });
    }
    if (tray) tray.hidden = !editing;
    renderTray(catalog, allowed);
  };

  const handleTileAction = (id, action) => {
    if (!Array.isArray(layout)) return;
    const index = layout.indexOf(id);
    if (index < 0) return;
    if (action === "remove") {
      layout = layout.filter((entry) => entry !== id);
      saveLayout();
      renderDashboard();
      focusTrayWidget(id);
      return;
    }
    if (action === "earlier" && index > 0) {
      const copy = layout.slice();
      copy[index - 1] = layout[index];
      copy[index] = layout[index - 1];
      layout = copy;
      saveLayout();
      renderDashboard();
      focusEditControl(id, "earlier");
      return;
    }
    if (action === "later" && index < layout.length - 1) {
      const copy = layout.slice();
      copy[index + 1] = layout[index];
      copy[index] = layout[index + 1];
      layout = copy;
      saveLayout();
      renderDashboard();
      focusEditControl(id, "later");
    }
  };

  const addWidget = (id) => {
    const catalog = catalogFrom(snapshot && snapshot.dashboard);
    if (!catalog.some((item) => item.id === id)) return;
    if (!Array.isArray(layout)) layout = fallbackLayout(catalog);
    if (layout.includes(id)) return;
    layout = layout.concat([id]);
    saveLayout();
    renderDashboard();
    focusEditControl(id, "earlier");
  };

  const toggleEditing = () => {
    editing = !editing;
    renderDashboard();
    if (customizeToggle) customizeToggle.focus();
  };

  const setArmed = async (next) => {
    if (armedBusy || !snapshot) return;
    armedBusy = true;
    renderDashboard();
    showError("");
    try {
      const response = await fetch(ARMED_URL, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json"
        },
        body: JSON.stringify({ armed: Boolean(next) }),
        cache: "no-store"
      });
      if (response.status === 401) {
        pairingNeeded();
        return;
      }
      let data = null;
      try {
        data = await response.json();
      } catch (error) {
        data = null;
      }
      if (!response.ok || !data || !data.ok) {
        showError(errorText(data, "The armed state could not be changed."));
        return;
      }
      const armed = Boolean(data.armed);
      snapshot.house = Object.assign({}, snapshot.house || {}, {
        armed,
        label: data.label || (armed ? "Armed" : "Disarmed"),
        changed_at: data.changed_at || "",
        changed_by: data.changed_by || ""
      });
      if (snapshot.dashboard && snapshot.dashboard.widgets && snapshot.dashboard.widgets.armed) {
        snapshot.dashboard.widgets.armed = Object.assign({}, snapshot.dashboard.widgets.armed, {
          available: true,
          value: armed,
          display: armed ? "Armed" : "Disarmed",
          changed_at: data.changed_at || "",
          changed_by: data.changed_by || ""
        });
      }
      if (navigator.vibrate) navigator.vibrate(12);
    } catch (error) {
      showError(error && error.message ? error.message : "The armed state could not be changed.");
    } finally {
      armedBusy = false;
      renderDashboard();
      renderScout();
    }
  };

  /* ---------------------------------------------------------------- */
  /* Scout companion                                                  */
  /* ---------------------------------------------------------------- */

  const renderScout = () => {
    if (!scoutLine) return;
    if (!snapshot) {
      text(scoutLine, "Scout is checking on your home…");
      return;
    }
    const armed = Boolean(snapshot.house && snapshot.house.armed);
    if (!snapshot.connected) {
      text(
        scoutLine,
        armed
          ? "Scout is on watch. The house is armed."
          : "Scout is ready. Connect Home Assistant in Studio to add readings."
      );
      return;
    }
    text(
      scoutLine,
      armed ? "Scout is on watch. The house is armed." : "Scout is home. Tap Arm house to secure it."
    );
  };

  const pickScoutAsset = (assets) => {
    if (!Array.isArray(assets) || !assets.length) return null;
    const preferred = assets.find((asset) =>
      /scout|companion|mascot/i.test(String((asset && asset.name) || ""))
    );
    return preferred || assets[0];
  };

  const loadScoutAssets = async () => {
    if (scoutAssetsLoaded) return;
    try {
      const response = await fetch(SCOUT_URL, {
        headers: { Accept: "application/json" },
        cache: "no-store"
      });
      if (response.status === 401 || !response.ok) return;
      const data = await response.json();
      scoutAssetsLoaded = true;
      const asset = pickScoutAsset(data && data.assets);
      if (!asset || !scoutImage || !scoutVisual) return;
      const url = String(asset.url || "");
      if (!url.startsWith("/phone/scout/")) return;
      scoutImage.addEventListener(
        "error",
        () => {
          scoutVisual.hidden = true;
          scoutImage.removeAttribute("src");
        },
        { once: true }
      );
      scoutImage.alt = typeof asset.alt === "string" && asset.alt ? asset.alt : "Scout companion";
      scoutImage.src = url;
      scoutVisual.hidden = false;
    } catch (error) {
      /* Scout art is optional; the dashboard still works without it. */
    }
  };

  /* ---------------------------------------------------------------- */
  /* Home snapshot                                                    */
  /* ---------------------------------------------------------------- */

  const render = (data) => {
    snapshot = data && typeof data === "object" ? data : {};
    const connected = Boolean(snapshot.connected);
    const enabled = Boolean(snapshot.controls_enabled);
    const devices = Array.isArray(snapshot.devices) ? snapshot.devices : [];
    const controls = Array.isArray(snapshot.controls) ? snapshot.controls : [];
    text(status, snapshot.message || (connected ? "Home is connected." : "No home connected yet."));
    setPolicy(enabled ? "ready" : "read-only", enabled ? "Control on" : "Read-only");
    const when = snapshot.updated_at ? new Date(snapshot.updated_at * 1000) : null;
    text(updated, when ? "Updated " + when.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "");

    if (controlsBox) controlsBox.replaceChildren();
    if (devicesBox) devicesBox.replaceChildren();
    if (controlsSection) controlsSection.hidden = !connected || !enabled || controls.length === 0;
    if (devicesSection) devicesSection.hidden = !connected || devices.length === 0;
    if (empty) empty.hidden = connected;
    if (deviceCount) {
      deviceCount.textContent = devices.length === 1 ? "1 device" : devices.length + " devices";
    }
    devices.forEach((device) => devicesBox && devicesBox.appendChild(renderPoints(device)));
    controls.forEach((control) => controlsBox && controlsBox.appendChild(renderControl(control)));
    renderDashboard();
    if (scoutCard) scoutCard.hidden = false;
    renderScout();
    showError("");
    if (updated) updated.title = when ? when.toLocaleString() : "";
  };

  const pairingNeeded = () => {
    snapshot = null;
    editing = false;
    armedBusy = false;
    setPolicy("read-only", "Not paired");
    text(status, "This phone is not paired with Studio.");
    text(updated, "");
    renderDashboard();
    if (controlsSection) controlsSection.hidden = true;
    if (devicesSection) devicesSection.hidden = true;
    if (remoteSection) remoteSection.hidden = true;
    if (empty) empty.hidden = true;
    if (controlsBox) controlsBox.replaceChildren();
    if (devicesBox) devicesBox.replaceChildren();
    if (scoutCard) scoutCard.hidden = true;
    text(scoutLine, "Scout needs this phone paired with Studio.");
    showError("Open OffGrid Studio on your computer, choose Phone, and scan the new QR code.");
  };

  /* ---------------------------------------------------------------- */
  /* Remote access                                                    */
  /* ---------------------------------------------------------------- */

  const bytesText = (value) => {
    const size = Number(value) || 0;
    if (size >= 1000000) return (size / 1000000).toFixed(1) + " MB";
    if (size >= 1000) return (size / 1000).toFixed(1) + " KB";
    return size + " B";
  };

  const renderRemote = (data) => {
    if (!remoteSection) return;
    remoteSection.hidden = false;
    const configured = Boolean(data && data.relay_configured);
    const tunnel = (data && data.tunnel) || {};
    const state = configured ? String(tunnel.state || "stopped") : "not set up";
    text(remoteState, state === "up" ? "Tunnel up" : state);
    if (remoteState) remoteState.className = "pill " + (state === "up" ? "ready" : "read-only");
    const inbound = tunnel.inbound_ports == null ? 0 : tunnel.inbound_ports;
    text(
      remoteSummary,
      configured
        ? "Outbound tunnel (" + String(tunnel.mode || "outbound poll") + ", " + String(inbound) + " inbound ports). No router change."
        : "Remote access is not set up yet. Run offgrid remote setup on the hub computer."
    );
    const budget = (data && data.budget) || {};
    text(
      remoteBudget,
      budget.daily_limit_bytes
        ? "Data: " + bytesText(budget.day_used_bytes) + " of " + bytesText(budget.daily_limit_bytes) + " today, " + bytesText(budget.month_used_bytes) + " of " + bytesText(budget.monthly_limit_bytes) + " this month (" + String(budget.plan || "unlimited") + " plan)."
        : ""
    );
    const note = (data && data.note) || "";
    text(remoteNote, tunnel.last_error ? String(tunnel.last_error) + " " + note : note);
    if (remoteAlertForm) remoteAlertForm.hidden = false;
  };

  const loadRemote = async () => {
    try {
      const response = await fetch(REMOTE_URL, {
        headers: { Accept: "application/json" },
        cache: "no-store"
      });
      if (response.status === 401) return;
      if (!response.ok) {
        if (remoteSection) remoteSection.hidden = false;
        text(remoteSummary, "Remote status is unavailable.");
        return;
      }
      renderRemote(await response.json());
    } catch (error) {
      if (remoteSection) remoteSection.hidden = false;
      text(remoteSummary, "Remote status is unavailable.");
    }
  };

  const sendRemoteAlert = async () => {
    if (!remoteAlertForm) return;
    const title = remoteAlertTitle ? remoteAlertTitle.value.trim() : "";
    const message = remoteAlertText ? remoteAlertText.value.trim() : "";
    if (!title && !message) {
      text(remoteAlertResult, "Write a short alert title or text first.");
      return;
    }
    if (remoteAlertSend) remoteAlertSend.disabled = true;
    text(remoteAlertResult, "Sending…");
    try {
      const response = await fetch(REMOTE_ALERT_URL, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json"
        },
        body: JSON.stringify({
          title: title,
          text: message,
          level: remoteAlertLevel ? remoteAlertLevel.value : "notice"
        }),
        cache: "no-store"
      });
      let data = null;
      try {
        data = await response.json();
      } catch (error) {
        data = null;
      }
      if (response.status === 401) {
        pairingNeeded();
        return;
      }
      if (!response.ok || !data) {
        text(remoteAlertResult, errorText(data, "The alert was not sent."));
        return;
      }
      const note = data.truncated ? " The text was trimmed to keep the alert tiny." : "";
      text(remoteAlertResult, (data.message || "Alert handled.") + note);
      if (remoteAlertTitle) remoteAlertTitle.value = "";
      if (remoteAlertText) remoteAlertText.value = "";
      await loadRemote();
    } catch (error) {
      text(
        remoteAlertResult,
        error && error.message ? error.message : "The alert could not be sent."
      );
    } finally {
      if (remoteAlertSend) remoteAlertSend.disabled = false;
    }
  };

  /* ---------------------------------------------------------------- */
  /* Loading and controls                                             */
  /* ---------------------------------------------------------------- */

  const load = async () => {
    if (loading) return;
    loading = true;
    if (refresh) refresh.disabled = true;
    try {
      const response = await fetch(HOME_URL, {
        headers: { Accept: "application/json" },
        cache: "no-store"
      });
      if (response.status === 401) {
        pairingNeeded();
        return;
      }
      if (!response.ok) {
        throw new Error((await readError(response)) || "Home status is unavailable.");
      }
      render(await response.json());
      loadScoutAssets();
    } catch (error) {
      showError(error && error.message ? error.message : "Could not reach OffGrid Studio.");
    } finally {
      loading = false;
      if (refresh) refresh.disabled = false;
    }
    // Remote status is separate from the home snapshot; a home problem must
    // not hide the remote section.
    loadRemote();
  };

  const sendControl = async (control, value, button) => {
    if (button) button.disabled = true;
    showError("");
    try {
      const response = await fetch(CONTROL_URL, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json"
        },
        body: JSON.stringify({
          device: control.device,
          point: control.point,
          value: Boolean(value)
        }),
        cache: "no-store"
      });
      if (response.status === 401) {
        pairingNeeded();
        return;
      }
      let data = null;
      try {
        data = await response.json();
      } catch (error) {
        data = null;
      }
      if (!response.ok || !data || !data.ok) {
        showError(errorText(data, "That control was not accepted."));
        return;
      }
      if (navigator.vibrate) navigator.vibrate(12);
      await load();
    } catch (error) {
      showError(error && error.message ? error.message : "The control could not be sent.");
    } finally {
      if (button) button.disabled = false;
    }
  };

  /* ---------------------------------------------------------------- */
  /* Install prompt and startup                                       */
  /* ---------------------------------------------------------------- */

  const standalone = () =>
    (window.matchMedia && window.matchMedia("(display-mode: standalone)").matches) ||
    window.navigator.standalone === true;

  const prepareInstall = () => {
    if (!installCard) return;
    if (standalone()) {
      installCard.hidden = true;
      return;
    }
    installCard.hidden = false;
    if (window.isSecureContext) {
      text(installCopy, "Install OffGrid Home for one-tap access and a small offline shell.");
      text(installButton, "Install app");
    } else {
      text(
        installCopy,
        "Add OffGrid Home to your Home Screen from your browser's Share or menu. Some browsers only show the full install prompt over HTTPS; the page itself works on your local network."
      );
      text(installButton, "How to install");
    }
  };

  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    deferredInstall = event;
    if (installCard) installCard.hidden = false;
    text(installCopy, "Install OffGrid Home for one-tap access and a small offline shell.");
    text(installButton, "Install app");
  });

  window.addEventListener("appinstalled", () => {
    deferredInstall = null;
    if (installCard) installCard.hidden = true;
  });

  if (installButton) {
    installButton.addEventListener("click", async () => {
      if (deferredInstall) {
        deferredInstall.prompt();
        try {
          await deferredInstall.userChoice;
        } catch (error) {
          // The browser may close the prompt without a choice.
        }
        deferredInstall = null;
        return;
      }
      if (installCopy) {
        installCopy.textContent =
          "iPhone/iPad: Share → Add to Home Screen. Android: browser menu → Add to Home screen. The page is served by Studio on your local network and needs no account.";
      }
    });
  }

  if (customizeToggle) {
    customizeToggle.addEventListener("click", toggleEditing);
  }

  if (remoteAlertForm) {
    remoteAlertForm.addEventListener("submit", (event) => {
      event.preventDefault();
      sendRemoteAlert();
    });
  }

  if (refresh) refresh.addEventListener("click", load);

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) load();
  });

  window.setInterval(() => {
    if (!document.hidden) load();
  }, 30000);

  if ("serviceWorker" in navigator && window.isSecureContext) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("./service-worker.js", { scope: "./" }).catch(() => {
        // A local HTTP page can still be used without the optional offline shell.
      });
    });
  }

  prepareInstall();
  load();
})();
