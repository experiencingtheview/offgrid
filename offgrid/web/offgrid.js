/* OffGrid Studio: title, team badge and guided home setup, independent of the chat bundle. */
(() => {
  const TITLE = "OffGrid Studio";

  const keepTitle = () => {
    if (document.title !== TITLE) document.title = TITLE;
  };
  const titleElement = document.querySelector("title");
  if (titleElement && window.MutationObserver) {
    new MutationObserver(keepTitle).observe(titleElement, { childList: true });
  }
  keepTitle();

  const badge = document.getElementById("offgrid-badge");
  const panel = document.getElementById("offgrid-team");
  const toggle = document.getElementById("offgrid-team-toggle");
  const status = document.getElementById("offgrid-status");
  const summary = document.getElementById("offgrid-summary");
  const logout = document.getElementById("offgrid-logout");
  if (!badge || !panel || !toggle) return;

  const homePanel = document.getElementById("offgrid-home");
  const homeToggle = document.getElementById("offgrid-home-toggle");
  const homeStatus = document.getElementById("offgrid-home-status");
  const homeConnected = document.getElementById("offgrid-home-connected");
  const homeConnectedSummary = document.getElementById("offgrid-home-connected-summary");
  const homeAdd = document.getElementById("offgrid-home-add");
  const homeForm = document.getElementById("offgrid-home-form");
  const homeUrl = document.getElementById("offgrid-home-url");
  const homeToken = document.getElementById("offgrid-home-token");
  const homeScan = document.getElementById("offgrid-home-scan");
  const homeError = document.getElementById("offgrid-home-error");
  const homeDevices = document.getElementById("offgrid-home-devices");
  const homeFound = document.getElementById("offgrid-home-found");
  const homeEntities = document.getElementById("offgrid-home-entities");
  const homeName = document.getElementById("offgrid-home-name");
  const homeControl = document.getElementById("offgrid-home-control");
  const homeSave = document.getElementById("offgrid-home-save");
  const homeBack = document.getElementById("offgrid-home-back");
  const homePreview = document.getElementById("offgrid-home-preview");
  const homePreviewSummary = document.getElementById("offgrid-home-preview-summary");
  const homePreviewList = document.getElementById("offgrid-home-preview-list");
  const homePreviewNote = document.getElementById("offgrid-home-preview-note");
  const homeConfirm = document.getElementById("offgrid-home-confirm");
  const homeCancel = document.getElementById("offgrid-home-cancel");
  const homeUndo = document.getElementById("offgrid-home-undo");
  const homeSuccess = document.getElementById("offgrid-home-success");
  const homeRecipeList = document.getElementById("offgrid-home-recipe-list");
  const homeRecipeStatus = document.getElementById("offgrid-home-recipe-status");

  const phonePanel = document.getElementById("offgrid-phone");
  const phoneToggle = document.getElementById("offgrid-phone-toggle");
  const phoneStatus = document.getElementById("offgrid-phone-status");
  const phonePairing = document.getElementById("offgrid-phone-pairing");
  const phoneQr = document.getElementById("offgrid-phone-qr");
  const phoneUrl = document.getElementById("offgrid-phone-url");
  const phoneExpiry = document.getElementById("offgrid-phone-expiry");
  const phoneError = document.getElementById("offgrid-phone-error");
  const phoneStart = document.getElementById("offgrid-phone-start");
  const phoneStop = document.getElementById("offgrid-phone-stop");

  let loadingState = null;
  let lastPanelMarkup = "";
  let homeState = null;
  let pendingHome = null;
  let phoneExpiryTimer = null;

  const setLoading = (loading) => {
    if (loadingState === loading) return;
    loadingState = loading;
    badge.setAttribute("aria-busy", String(loading));
    if (!summary) return;
    summary.classList.toggle("offgrid-skeleton", loading);
    if (loading) summary.setAttribute("aria-hidden", "true");
    else summary.removeAttribute("aria-hidden");
  };

  const setText = (element, value) => {
    if (element && element.textContent !== value) element.textContent = value;
  };

  const setPanel = (markup) => {
    if (lastPanelMarkup === markup) return;
    lastPanelMarkup = markup;
    panel.innerHTML = markup;
  };

  const setStatus = (text, className) => {
    if (!status) return;
    if (status.textContent !== text) status.textContent = text;
    if (status.className !== className) status.className = className;
  };

  const escape = (value) =>
    String(value == null ? "" : value).replace(/[&<>"']/g, (character) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[character]));

  const setHomeError = (message) => {
    if (!homeError) return;
    setText(homeError, message || "");
    if (message) homeError.removeAttribute("hidden");
    else homeError.setAttribute("hidden", "");
  };

  const setHomeSuccess = (message) => {
    if (!homeSuccess) return;
    setText(homeSuccess, message || "");
    if (message) homeSuccess.removeAttribute("hidden");
    else homeSuccess.setAttribute("hidden", "");
  };

  const setRecipeStatus = (message, isError) => {
    if (!homeRecipeStatus) return;
    setText(homeRecipeStatus, message || "");
    homeRecipeStatus.className = "offgrid-home-recipe-status" +
      (isError ? " offgrid-home-recipe-error" : "");
    if (message) homeRecipeStatus.removeAttribute("hidden");
    else homeRecipeStatus.setAttribute("hidden", "");
  };

  const recipeAutomation = (recipe) => {
    const raw = String(recipe.automation_state || "").toLowerCase();
    const state = ["active", "missing", "unverified"].includes(raw)
      ? raw
      : "unverified";
    const label = state.charAt(0).toUpperCase() + state.slice(1);
    const stamp = Number(recipe.last_checked);
    const checked = Number.isFinite(stamp) && stamp > 0
      ? new Date(stamp * 1000)
      : null;
    const checkedTime = checked && !Number.isNaN(checked.getTime())
      ? checked.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
      : "";
    return {
      state,
      label,
      checked: checkedTime ? "last checked " + checkedTime : "not checked yet",
      checkedTitle: checked && !Number.isNaN(checked.getTime())
        ? checked.toLocaleString()
        : "No completed automation check yet",
    };
  };

  const renderHomeRecipes = (recipes) => {
    if (!homeRecipeList) return;
    const items = Array.isArray(recipes) ? recipes : [];
    if (!items.length) {
      homeRecipeList.innerHTML =
        '<p class="offgrid-home-recipe-empty">Recipes are unavailable right now.</p>';
      return;
    }
    homeRecipeList.innerHTML = items.map((recipe) => {
      const title = recipe.title || "Recipe";
      const available = Boolean(recipe.available);
      const enabled = Boolean(recipe.enabled);
      const automation = recipeAutomation(recipe);
      const reason = recipe.reason || "";
      const preview = recipe.preview || "";
      const action = recipe.action || "";
      const home = recipe.home || "";
      const entity = recipe.entity || recipe.entity_id || "";
      const entityName = recipe.entity_name || "";
      const candidates = Array.isArray(recipe.candidates)
        ? recipe.candidates.filter((candidate) =>
          candidate && candidate.home && (candidate.entity || candidate.entity_id)
        )
        : [];
      const multiple = Boolean(recipe.selection_required) || candidates.length > 1;
      const showSelection = multiple && !enabled;
      const canEnable = available && !enabled;
      const needsChoice = multiple && (!home || !entity);
      const buttonLabel = enabled
        ? (automation.state === "active"
          ? (home ? "Enabled in " + home : "Enabled")
          : "Enabled locally")
        : !available
          ? "Enable"
          : needsChoice
            ? "Choose home and entity"
            : "Enable in " + home;
      const buttonDisabled = !canEnable || needsChoice;
      const button = '<button type="button" data-recipe-enable="' +
        escape(recipe.id) + '" data-recipe-home="' + escape(home) +
        '" data-recipe-entity="' + escape(entity) + '"' +
        (buttonDisabled ? " disabled" : "") + ">" + escape(buttonLabel) + "</button>";
      const removeButton = enabled && automation.state === "active"
        ? '<button type="button" class="offgrid-recipe-remove" data-recipe-remove="' +
          escape(recipe.id) + '" data-recipe-home="' + escape(home) +
          '" data-recipe-entity="' + escape(entity) + '">Remove</button>'
        : "";

      let target = "";
      let entityLine = "";
      if (showSelection) {
        const homes = [];
        candidates.forEach((candidate) => {
          if (homes.indexOf(candidate.home) === -1) homes.push(candidate.home);
        });
        homes.sort();
        const homeOptions = '<option value="">Choose home</option>' +
          homes.map((value) =>
            '<option value="' + escape(value) + '"' +
            (value === home ? " selected" : "") + ">" + escape(value) + "</option>"
          ).join("");
        const entityOptions = '<option value="">Choose entity</option>' +
          candidates.map((candidate) => {
            const candidateHome = candidate.home;
            const candidateEntity = candidate.entity || candidate.entity_id;
            const candidateName = candidate.entity_name || candidateEntity;
            const selected = candidateHome === home && candidateEntity === entity;
            const unavailable = candidateHome !== home;
            return '<option value="' + escape(candidateEntity) +
              '" data-home="' + escape(candidateHome) +
              '" data-preview="' + escape(candidate.preview || "") + '"' +
              (selected ? " selected" : "") +
              (unavailable ? " disabled hidden" : "") + ">" +
              escape(candidateName + " — " + candidateEntity) + "</option>";
          }).join("");
        target = '<div class="offgrid-recipe-selection">' +
          '<label>Target home<select data-recipe-home-select>' + homeOptions +
          "</select></label>" +
          '<label>Entity<select data-recipe-entity-select>' + entityOptions +
          "</select></label></div>";
        entityLine = '<p class="offgrid-recipe-entity">Entity ID: <code data-recipe-entity-id>' +
          escape(entity || "Choose an entity") + "</code></p>";
      } else {
        target = '<p class="offgrid-recipe-target">Target home: <strong>' +
          escape(home || "not selected") + "</strong>" +
          (entityName ? " · Entity: <strong>" + escape(entityName) + "</strong>" : "") +
          "</p>";
        if (entity) {
          entityLine = '<p class="offgrid-recipe-entity">Entity ID: <code>' +
            escape(entity) + "</code></p>";
        }
      }

      let note;
      if (enabled) {
        note = automation.state === "active"
          ? "Active in Home Assistant"
          : "Enabled locally; verification pending";
      } else if (automation.state === "missing") {
        note = available ? "Not in Home Assistant" : reason;
      } else if (automation.state === "active") {
        note = "Found in Home Assistant";
      } else if (!available) {
        note = reason;
      } else if (automation.state === "unverified") {
        note = "Could not verify with Home Assistant";
      } else {
        note = needsChoice ? "Choose a home and entity" : "Ready to enable";
      }
      return '<article class="offgrid-recipe" data-recipe="' + escape(recipe.id || "") +
        '" data-choose-preview="' + escape(preview) + '">' +
        '<div class="offgrid-recipe-title"><strong>' + escape(title) + "</strong>" +
        (action ? '<span>' + escape(action) + "</span>" : "") + "</div>" +
        '<p class="offgrid-recipe-automation">' +
        '<span class="offgrid-recipe-state offgrid-recipe-state-' + automation.state + '">' +
        escape(automation.label) + "</span>" +
        '<span class="offgrid-recipe-checked" title="' + escape(automation.checkedTitle) + '">' +
        escape(automation.checked) + "</span></p>" +
        target + entityLine +
        (preview
          ? '<div class="offgrid-recipe-preview"><span>Preview</span><p data-recipe-preview>' +
            escape(preview) + "</p></div>"
          : "") +
        '<div class="offgrid-recipe-foot">' + button + removeButton +
        '<span class="offgrid-recipe-note">' + escape(note) + "</span></div>" +
        "</article>";
    }).join("");
    homeRecipeList.querySelectorAll("[data-recipe-home-select]").forEach((select) => {
      updateRecipeSelection(select.closest(".offgrid-recipe"));
    });
  };

  const updateRecipeSelection = (card) => {
    if (!card) return;
    const homeSelect = card.querySelector("[data-recipe-home-select]");
    const entitySelect = card.querySelector("[data-recipe-entity-select]");
    const button = card.querySelector("button[data-recipe-enable]");
    const entityId = card.querySelector("[data-recipe-entity-id]");
    const preview = card.querySelector("[data-recipe-preview]");
    if (!homeSelect || !entitySelect) return;
    const home = homeSelect.value;
    Array.from(entitySelect.options).forEach((option) => {
      if (!option.value) return;
      const matches = option.getAttribute("data-home") === home;
      option.disabled = !matches;
      option.hidden = !matches;
    });
    let selected = entitySelect.options[entitySelect.selectedIndex];
    if (!selected || selected.disabled || !selected.value) {
      entitySelect.value = "";
      selected = entitySelect.options[0];
    }
    const entity = selected && !selected.disabled ? selected.value : "";
    if (entityId) setText(entityId, entity || "Choose an entity");
    if (preview) {
      setText(
        preview,
        (entity && selected.getAttribute("data-preview")) ||
          card.getAttribute("data-choose-preview") || ""
      );
    }
    if (!button) return;
    button.setAttribute("data-recipe-home", home);
    button.setAttribute("data-recipe-entity", entity);
    button.disabled = !home || !entity;
    setText(button, home && entity ? "Enable in " + home : "Choose home and entity");
  };

  const hideHomePreview = (restoreSelection) => {
    pendingHome = null;
    if (homePreview) homePreview.setAttribute("hidden", "");
    if (restoreSelection && homeDevices) homeDevices.removeAttribute("hidden");
  };

  const setPhoneError = (message) => {
    if (!phoneError) return;
    setText(phoneError, message || "");
    if (message) phoneError.removeAttribute("hidden");
    else phoneError.setAttribute("hidden", "");
  };

  const clearPhonePairing = (message) => {
    if (phoneExpiryTimer) {
      window.clearInterval(phoneExpiryTimer);
      phoneExpiryTimer = null;
    }
    if (phoneQr) phoneQr.innerHTML = "";
    if (phoneUrl) setText(phoneUrl, "");
    if (phonePairing) {
      if (message) phonePairing.removeAttribute("hidden");
      else phonePairing.setAttribute("hidden", "");
    }
    if (phoneExpiry) setText(phoneExpiry, message || "");
  };

  const renderPhonePairing = (pairing) => {
    if (!pairing || !pairing.url) {
      clearPhonePairing("");
      return;
    }
    if (phoneExpiryTimer) window.clearInterval(phoneExpiryTimer);
    if (phonePairing) phonePairing.removeAttribute("hidden");
    if (phoneQr) phoneQr.innerHTML = pairing.qr_svg || "";
    if (phoneUrl) setText(phoneUrl, pairing.url);
    const deadline = Number(pairing.expires_at) * 1000 || Date.now() + 10 * 60 * 1000;
    const updateExpiry = () => {
      const seconds = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
      if (!seconds) {
        if (phoneExpiryTimer) window.clearInterval(phoneExpiryTimer);
        phoneExpiryTimer = null;
        if (phoneQr) phoneQr.innerHTML = "";
        if (phoneUrl) setText(phoneUrl, "");
        if (phoneExpiry) setText(phoneExpiry, "This code expired. Show a new pairing code.");
        return;
      }
      const minutes = Math.floor(seconds / 60);
      const rest = seconds % 60;
      if (phoneExpiry) {
        setText(phoneExpiry, "Expires in " + minutes + ":" + String(rest).padStart(2, "0") + " · one use only");
      }
    };
    updateExpiry();
    phoneExpiryTimer = window.setInterval(updateExpiry, 1000);
  };

  const busy = (button, active, label) => {
    if (!button) return;
    button.disabled = active;
    if (active) {
      button.dataset.label = button.textContent;
      button.textContent = label;
    } else if (button.dataset.label) {
      button.textContent = button.dataset.label;
      delete button.dataset.label;
    }
  };

  toggle.addEventListener("click", () => {
    const opening = panel.hasAttribute("hidden");
    if (opening) panel.removeAttribute("hidden");
    else panel.setAttribute("hidden", "");
    toggle.setAttribute("aria-expanded", String(opening));
    if (opening && homePanel && homeToggle) {
      homePanel.setAttribute("hidden", "");
      homeToggle.setAttribute("aria-expanded", "false");
    }
    if (opening && phonePanel && phoneToggle) {
      phonePanel.setAttribute("hidden", "");
      phoneToggle.setAttribute("aria-expanded", "false");
    }
  });

  const load = async () => {
    try {
      const response = await fetch("/v1/offgrid/info", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (response.status === 401) {
        requireLogin();
        return;
      }
      if (!response.ok) throw new Error("HTTP " + response.status);
      const info = await response.json();
      const agents = Array.isArray(info.agents) ? info.agents : [];
      const rows = agents.map((agent) =>
        "<li><b>" + escape(agent.name) + "</b> <span>" + escape(agent.title) + "</span>" +
        (agent.custom ? " <em>custom</em>" : "") + "</li>"
      ).join("");
      setLoading(false);
      setText(summary, (info.model || "auto") + " · " + agents.length + " agents");
      setPanel(
        '<p class="offgrid-workspace">' + escape(info.workspace || "") + "</p>" +
        "<ul>" + rows + "</ul>" +
        (info.warnings && info.warnings.length
          ? '<p class="offgrid-warning">' + escape(info.warnings.join(" ")) + "</p>"
          : "")
      );
      setStatus("ready", "offgrid-status offgrid-ready");
    } catch (error) {
      setLoading(false);
      setText(summary, "start a local model server to chat");
      setPanel(
        '<p class="offgrid-warning">No model answered. Start llama-server, Ollama or LM Studio, ' +
        "then reload this page.</p>"
      );
      setStatus("model offline", "offgrid-status offgrid-offline");
    }
  };

  const requireLogin = () => {
    const target = window.location.pathname || "/";
    window.location.replace("/login?next=" + encodeURIComponent(target));
  };

  const postJson = async (path, body) => {
    const response = await fetch(path, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify(body),
      cache: "no-store",
    });
    let data = null;
    try {
      data = await response.json();
    } catch (error) {
      data = null;
    }
    if (response.status === 401) {
      requireLogin();
      throw new Error("Your Studio session expired. Sign in again.");
    }
    if (!response.ok) {
      const message = data && data.error && data.error.message;
      throw new Error(message || ("HTTP " + response.status));
    }
    return data || {};
  };

  const loadSession = async () => {
    if (!logout) return;
    try {
      const response = await fetch("/v1/offgrid/session", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (!response.ok) throw new Error("HTTP " + response.status);
      const session = await response.json();
      logout.hidden = !(session.required && session.authenticated);
    } catch (error) {
      logout.hidden = true;
    }
  };

  const renderHomeStatus = (data) => {
    if (!data) return;
    homeState = data;
    const connected = Boolean(data.connected);
    setText(homeStatus, connected ? "connected" : "not connected");
    renderHomeRecipes(data.recipes);
    if (homeConnected) {
      if (connected) homeConnected.removeAttribute("hidden");
      else homeConnected.setAttribute("hidden", "");
    }
    if (homeForm) {
      if (connected) homeForm.setAttribute("hidden", "");
      else homeForm.removeAttribute("hidden");
    }
    if (connected && homePreview) hideHomePreview(false);
    if (!connected && homeDevices) homeDevices.setAttribute("hidden", "");
    const undo = data.undo && data.undo.available;
    if (homeUndo) {
      homeUndo.hidden = !undo;
      if (undo) {
        setText(homeUndo, "Undo connection to " + (data.undo.device || "this home"));
      }
    }
    if (connected && homeConnectedSummary) {
      const devices = Array.isArray(data.devices) ? data.devices : [];
      const policy = data.policy === "auto"
        ? "control allowed"
        : data.policy === "ask"
          ? "asks before switching"
          : "read-only";
      const rows = devices.map((device) =>
        "<div><b>" + escape(device.name) + "</b> · " +
        escape(String(device.points || 0)) + " device(s) · " +
        escape(device.url || "") + "</div>"
      ).join("");
      homeConnectedSummary.innerHTML =
        rows + '<div class="offgrid-home-hint">Policy: ' + escape(policy) + "</div>";
    }
    const defaults = data.defaults || {};
    if (homeUrl && !homeUrl.value) homeUrl.value = defaults.url || "http://homeassistant.local:8123";
    if (homeName && !homeName.value) homeName.value = defaults.name || "home";
  };

  const loadHome = async () => {
    if (!homePanel) return;
    try {
      const response = await fetch("/v1/offgrid/home", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (response.status === 401) {
        requireLogin();
        return;
      }
      if (!response.ok) throw new Error("HTTP " + response.status);
      renderHomeStatus(await response.json());
      setHomeError("");
    } catch (error) {
      setText(homeStatus, "unavailable");
      setHomeError("Home setup is not available in this Studio.");
      renderHomeRecipes([]);
    }
  };

  const renderPhoneStatus = (data) => {
    const running = Boolean(data && data.running);
    const paired = Number(data && data.paired) || 0;
    setText(
      phoneStatus,
      running ? (paired ? "running · " + paired + " paired" : "running") : "not running"
    );
    if (phoneStop) phoneStop.hidden = !running;
    if (phoneStart) setText(phoneStart, running ? "New pairing code" : "Show pairing code");
    if (data && data.pairing) {
      renderPhonePairing(data.pairing);
    } else {
      clearPhonePairing("");
    }
  };

  const loadPhone = async () => {
    if (!phonePanel) return;
    try {
      const response = await fetch("/v1/offgrid/phone", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (response.status === 401) {
        requireLogin();
        return;
      }
      if (!response.ok) throw new Error("HTTP " + response.status);
      renderPhoneStatus(await response.json());
      setPhoneError("");
    } catch (error) {
      setText(phoneStatus, "unavailable");
      setPhoneError("Phone access is not available in this Studio.");
    }
  };

  const renderEntities = (entities) => {
    if (!homeEntities) return;
    const groups = {};
    entities.forEach((entity) => {
      const group = entity.group || "Devices";
      if (!groups[group]) groups[group] = [];
      groups[group].push(entity);
    });
    const order = ["Lights & switches", "Sensors", "Numbers"];
    const names = Object.keys(groups).sort((a, b) => {
      const left = order.indexOf(a);
      const right = order.indexOf(b);
      if (left === -1 && right === -1) return a.localeCompare(b);
      if (left === -1) return 1;
      if (right === -1) return -1;
      return left - right;
    });
    homeEntities.innerHTML = names.map((name) => {
      const rows = groups[name].map((entity) => {
        const checked = entity.selected ? " checked" : "";
        const value = entity.state || "no value";
        const kind = entity.writable ? "switchable" : "read-only";
        return '<label class="offgrid-entity"><input type="checkbox" data-entity="' +
          escape(entity.entity_id) + '"' + checked + "><span><b>" +
          escape(entity.name) + "</b><small>" + escape(value) + " · " +
          escape(entity.entity_id) + " · " + kind + "</small></span></label>";
      }).join("");
      return '<div class="offgrid-home-group">' + escape(name) + "</div>" + rows;
    }).join("");
  };

  const renderHomePreview = (result) => {
    if (!homePreview) return;
    const devices = Array.isArray(result.entities) ? result.entities : [];
    const changes = Array.isArray(result.changes) ? result.changes : [];
    if (homePreviewSummary) {
      homePreviewSummary.innerHTML = changes.map((change) =>
        "<div>" + escape(change) + "</div>"
      ).join("");
    }
    if (homePreviewList) {
      homePreviewList.innerHTML = devices.map((device) => {
        const access = device.access || (device.writable ? "control" : "read-only");
        const accessLabel = access === "ask" ? "asks before switching" : access;
        return "<li><b>" + escape(device.name || device.entity_id) + "</b><small>" +
          escape(device.entity_id) + " · " + escape(device.kind || "device") + " · " +
          escape(accessLabel) + "</small></li>";
      }).join("") || "<li>No devices selected.</li>";
    }
    if (homePreviewNote) {
      const writes = Array.isArray(result.writes) ? result.writes : [];
      setText(
        homePreviewNote,
        writes.length
          ? "Writes: " + writes.join(", ") + ". No device is controlled by connecting."
          : "No device is controlled by connecting."
      );
    }
    if (homeConfirm) {
      setText(homeConfirm, result.control ? "Connect and enable" : "Connect read-only");
    }
    if (homeDevices) homeDevices.setAttribute("hidden", "");
    homePreview.removeAttribute("hidden");
  };

  const showSetup = () => {
    hideHomePreview(false);
    if (homeConnected) homeConnected.setAttribute("hidden", "");
    if (homeForm) homeForm.removeAttribute("hidden");
    if (homeDevices) homeDevices.setAttribute("hidden", "");
    if (homeUndo) homeUndo.hidden = true;
    setHomeSuccess("");
    setHomeError("");
    setText(homeStatus, "not connected");
    if (homeToken) homeToken.value = "";
    if (homeControl) homeControl.checked = false;
    if (homeFound) setText(homeFound, "");
    if (homeName) {
      const count = homeState && Array.isArray(homeState.devices)
        ? homeState.devices.length
        : 0;
      homeName.value = count ? "home" + (count + 1) : "home";
    }
    if (homeUrl) homeUrl.focus();
  };

  if (homeForm && homeScan) {
    homeForm.addEventListener("submit", (event) => {
      event.preventDefault();
      homeScan.click();
    });
  }

  if (homePanel && homeToggle) {
    homeToggle.addEventListener("click", () => {
      const opening = homePanel.hasAttribute("hidden");
      if (opening) homePanel.removeAttribute("hidden");
      else homePanel.setAttribute("hidden", "");
      homeToggle.setAttribute("aria-expanded", String(opening));
      if (opening) {
        panel.setAttribute("hidden", "");
        toggle.setAttribute("aria-expanded", "false");
        if (phonePanel && phoneToggle) {
          phonePanel.setAttribute("hidden", "");
          phoneToggle.setAttribute("aria-expanded", "false");
        }
        loadHome();
      }
    });
  }

  if (phonePanel && phoneToggle) {
    phoneToggle.addEventListener("click", () => {
      const opening = phonePanel.hasAttribute("hidden");
      if (opening) phonePanel.removeAttribute("hidden");
      else phonePanel.setAttribute("hidden", "");
      phoneToggle.setAttribute("aria-expanded", String(opening));
      if (opening) {
        panel.setAttribute("hidden", "");
        toggle.setAttribute("aria-expanded", "false");
        if (homePanel && homeToggle) {
          homePanel.setAttribute("hidden", "");
          homeToggle.setAttribute("aria-expanded", "false");
        }
        loadPhone();
      }
    });
  }

  if (phoneStart) {
    phoneStart.addEventListener("click", async () => {
      setPhoneError("");
      busy(phoneStart, true, "Starting…");
      try {
        const pairing = await postJson("/v1/offgrid/phone/pair", {});
        renderPhonePairing(pairing);
        setText(phoneStatus, "running · scan the code");
        if (phoneStop) phoneStop.hidden = false;
      } catch (error) {
        setPhoneError(error.message || "Phone access could not start.");
      } finally {
        busy(phoneStart, false);
        if (phoneStart) {
          setText(phoneStart, phoneStop && !phoneStop.hidden ? "New pairing code" : "Show pairing code");
        }
      }
    });
  }

  if (logout) {
    logout.addEventListener("click", async () => {
      busy(logout, true, "Signing out…");
      try {
        await postJson("/v1/offgrid/logout", {});
      } catch (error) {
        // The cookie is cleared by the server when it can be reached.  Even if
        // the request failed, send the browser back to the sign-in page.
      }
      window.location.replace("/login");
    });
  }

  if (phoneStop) {
    phoneStop.addEventListener("click", async () => {
      setPhoneError("");
      busy(phoneStop, true, "Stopping…");
      try {
        await postJson("/v1/offgrid/phone/stop", {});
        clearPhonePairing("");
        renderPhoneStatus({ running: false, paired: 0, pairing: null });
      } catch (error) {
        setPhoneError(error.message || "Phone access could not be stopped.");
      } finally {
        busy(phoneStop, false);
        if (phoneStart) setText(phoneStart, "Show pairing code");
      }
    });
  }

  if (homeRecipeList) {
    homeRecipeList.addEventListener("change", (event) => {
      const select = event.target && event.target.closest
        ? event.target.closest("select[data-recipe-home-select], select[data-recipe-entity-select]")
        : null;
      if (!select) return;
      const card = select.closest(".offgrid-recipe");
      if (!card) return;
      if (select.hasAttribute("data-recipe-home-select")) {
        const entities = card.querySelector("[data-recipe-entity-select]");
        if (entities) entities.value = "";
      }
      updateRecipeSelection(card);
    });

    homeRecipeList.addEventListener("click", async (event) => {
      const button = event.target && event.target.closest
        ? event.target.closest(
          "button[data-recipe-enable], button[data-recipe-remove]"
        )
        : null;
      if (!button) return;
      const removing = button.hasAttribute("data-recipe-remove");
      const recipeId = button.getAttribute(
        removing ? "data-recipe-remove" : "data-recipe-enable"
      );
      if (!recipeId) return;
      const expectedHome = button.getAttribute("data-recipe-home") || "";
      const expectedEntity = button.getAttribute("data-recipe-entity") || "";
      setHomeError("");
      setHomeSuccess("");
      setRecipeStatus("");
      busy(button, true, removing ? "Removing…" : "Enabling…");
      try {
        const result = await postJson(
          removing
            ? "/v1/offgrid/home/recipes/remove"
            : "/v1/offgrid/home/recipes/enable",
          {
            id: recipeId,
            home: expectedHome,
            entity: expectedEntity,
          }
        );
        if (result.status) renderHomeStatus(result.status);
        setRecipeStatus(
          result.message || (removing
            ? "Recipe removed from Home Assistant."
            : "Recipe enabled in Home Assistant.")
        );
      } catch (error) {
        setRecipeStatus(
          error.message || (removing
            ? "The recipe could not be removed."
            : "The recipe could not be enabled."),
          true
        );
        loadHome();
      } finally {
        busy(button, false);
      }
    });
  }

  if (homeScan) {
    homeScan.addEventListener("click", async () => {
      const url = homeUrl ? homeUrl.value.trim() : "";
      const token = homeToken ? homeToken.value.trim() : "";
      setHomeError("");
      setHomeSuccess("");
      hideHomePreview(false);
      if (!url) {
        setHomeError("Enter the Home Assistant address.");
        return;
      }
      if (!token) {
        setHomeError(
          "Create a long-lived access token in Home Assistant: Profile → Security."
        );
        return;
      }
      busy(homeScan, true, "Testing…");
      try {
        const result = await postJson("/v1/offgrid/home/scan", {
          url: url,
          token: token,
        });
        const entities = Array.isArray(result.entities) ? result.entities : [];
        if (!entities.length) throw new Error("No supported devices were found.");
        renderEntities(entities);
        if (homeFound) {
          setText(
            homeFound,
            result.count + " supported device(s). Uncheck anything you do not want OffGrid to see."
          );
        }
        if (homeForm) homeForm.setAttribute("hidden", "");
        if (homeDevices) homeDevices.removeAttribute("hidden");
        if (result.truncated) {
          setHomeError(
            "Only the first " + entities.length + " devices are shown. You can connect those now and add the rest later."
          );
        }
      } catch (error) {
        setHomeError(error.message || "The connection test failed.");
      } finally {
        busy(homeScan, false);
      }
    });
  }

  if (homeBack) {
    homeBack.addEventListener("click", () => {
      hideHomePreview(false);
      if (homeDevices) homeDevices.setAttribute("hidden", "");
      if (homeForm) homeForm.removeAttribute("hidden");
      setHomeError("");
    });
  }

  if (homeAdd) {
    homeAdd.addEventListener("click", showSetup);
  }

  if (homeSave) {
    homeSave.addEventListener("click", async () => {
      const selected = homeEntities
        ? Array.from(homeEntities.querySelectorAll("input[data-entity]"))
          .filter((input) => input.checked)
          .map((input) => input.getAttribute("data-entity"))
        : [];
      setHomeError("");
      setHomeSuccess("");
      if (!selected.length) {
        setHomeError("Choose at least one device.");
        return;
      }
      const request = {
        url: homeUrl ? homeUrl.value.trim() : "",
        token: homeToken ? homeToken.value.trim() : "",
        name: homeName ? homeName.value.trim() : "home",
        entities: selected,
        allow_control: Boolean(homeControl && homeControl.checked),
      };
      busy(homeSave, true, "Checking…");
      try {
        const preview = await postJson("/v1/offgrid/home/preview", request);
        pendingHome = request;
        renderHomePreview(preview);
      } catch (error) {
        setHomeError(error.message || "The preview could not be prepared.");
      } finally {
        busy(homeSave, false);
      }
    });
  }

  if (homeConfirm) {
    homeConfirm.addEventListener("click", async () => {
      setHomeError("");
      setHomeSuccess("");
      if (!pendingHome) {
        setHomeError("Preview the changes again before connecting.");
        return;
      }
      busy(homeConfirm, true, "Connecting…");
      try {
        const result = await postJson("/v1/offgrid/home/connect", pendingHome);
        hideHomePreview(false);
        if (homeToken) homeToken.value = "";
        setHomeSuccess(result.message || "Home connected.");
        renderHomeStatus(result.status);
      } catch (error) {
        setHomeError(error.message || "The home could not be connected.");
      } finally {
        busy(homeConfirm, false);
      }
    });
  }

  if (homeCancel) {
    homeCancel.addEventListener("click", () => {
      hideHomePreview(true);
      setHomeError("");
      setHomeSuccess("");
      if (homeSave) homeSave.focus();
    });
  }

  if (homeUndo) {
    homeUndo.addEventListener("click", async () => {
      setHomeError("");
      setHomeSuccess("");
      busy(homeUndo, true, "Undoing…");
      try {
        const result = await postJson("/v1/offgrid/home/undo", {});
        hideHomePreview(false);
        if (homeToken) homeToken.value = "";
        if (homeControl) homeControl.checked = false;
        setHomeSuccess(result.message || "Undid the guided home connection.");
        renderHomeStatus(result.status);
      } catch (error) {
        setHomeError(error.message || "The guided connection could not be undone.");
      } finally {
        busy(homeUndo, false);
      }
    });
  }

  load();
  loadSession();
  loadHome();
  loadPhone();
  window.setInterval(load, 30000);
})();
