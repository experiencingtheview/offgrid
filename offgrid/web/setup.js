// The setup page is deliberately small and dependency-free.  It never needs a
// terminal: every action is a button, and the local Python server does the work.
(() => {
  const statusDot = document.getElementById("status-dot");
  const statusTitle = document.getElementById("status-title");
  const statusText = document.getElementById("status-text");
  const progressWrap = document.getElementById("progress-wrap");
  const progressTrack = document.getElementById("progress-track");
  const progressBar = document.getElementById("progress-bar");
  const progressLabel = document.getElementById("progress-label");
  const errorBox = document.getElementById("error");
  const install = document.getElementById("install");
  const open = document.getElementById("open");
  const retry = document.getElementById("retry");
  const defer = document.getElementById("defer");
  const modelOptions = document.getElementById("model-options");
  const languagePacks = document.getElementById("language-packs");
  const languagePackOptions = document.getElementById("language-pack-options");
  const languagePackStatus = document.getElementById("language-pack-status");
  const setupLanguageStep = document.getElementById("setup-language-step");
  const setupLanguageSelect = document.getElementById("setup-language-select");
  const setupLanguageNote = document.getElementById("setup-language-note");
  const recheck = document.getElementById("recheck");
  const endpoint = document.getElementById("endpoint");
  const connect = document.getElementById("connect");
  const workspace = document.getElementById("workspace");
  const diagnostics = document.getElementById("diagnostics");
  const diagnosticsSummary = document.getElementById("diagnostics-summary");
  const diagnosticsChecks = document.getElementById("diagnostics-checks");
  const diagnosticsReport = document.getElementById("diagnostics-report");
  const diagnosticsRecheck = document.getElementById("diagnostics-recheck");
  const copyDiagnostics = document.getElementById("copy-diagnostics");
  const copyStatus = document.getElementById("copy-status");

  let redirecting = false;
  let busy = false;
  let selectedModel = null;
  let modelChoices = [];
  let modelFingerprint = "";
  let packFingerprint = "";
  let packBusy = false;
  let packInstalled = [];
  let languageFingerprint = "";
  let languageChoices = [];
  let languageBusy = false;
  let lastPreflight = "";
  let lastStage = "";
  let copyTimer = 0;

  function tr(value) {
    const i18n = window.OffGridSetupI18n;
    return i18n && typeof i18n.t === "function" ? i18n.t(value) : String(value == null ? "" : value);
  }

  function applyI18n(language) {
    const i18n = window.OffGridSetupI18n;
    if (i18n && typeof i18n.apply === "function") {
      i18n.apply(document.body, language || "en");
    }
  }

  function setLanguageNote(message) {
    if (!setupLanguageNote) return;
    setupLanguageNote.textContent = String(message || "");
    applyI18n(languageForStatus());
  }

  let lastStatusLanguage = "en";
  function languageForStatus() {
    return lastStatusLanguage;
  }

  async function api(path, method, payload) {
    const response = await fetch(path, {
      method: method || "GET",
      headers: payload
        ? { Accept: "application/json", "Content-Type": "application/json" }
        : { Accept: "application/json" },
      body: payload ? JSON.stringify(payload) : undefined,
      cache: "no-store",
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
      const message = body && body.error && body.error.message;
      throw new Error(message || "The setup service did not answer.");
    }
    return body;
  }

  function titleFor(status) {
    if (status.deferred) return "OffGrid can open without a model";
    const messages = {
      checking: "Checking this computer…",
      preflight: "This computer needs attention",
      "needs-model": "Choose your starter model",
      preparing: "Getting things ready…",
      engine: "Downloading the AI engine…",
      downloading: "Downloading the AI model…",
      loading: "Starting the AI…",
      ready: "OffGrid is ready",
      error: "Setup needs attention",
    };
    return messages[status.stage] || "Working on it…";
  }

  function statusWord(status) {
    return {
      pass: "Passed",
      warn: "Warning",
      fail: "Problem",
      skip: "Not applicable",
    }[status] || "Checked";
  }

  function markFor(status) {
    return {
      pass: "✓",
      warn: "!",
      fail: "×",
      skip: "–",
    }[status] || "?";
  }

  function renderDiagnostics(preflight) {
    if (!preflight) {
      diagnostics.hidden = true;
      lastPreflight = "";
      return;
    }
    diagnostics.hidden = false;
    diagnosticsSummary.textContent = preflight.summary || "";
    const fingerprint = JSON.stringify(preflight);
    if (fingerprint === lastPreflight) return;
    lastPreflight = fingerprint;
    diagnosticsReport.textContent = preflight.report || "";
    diagnosticsChecks.textContent = "";

    const checks = Array.isArray(preflight.checks) ? preflight.checks : [];
    checks.forEach((check) => {
      const state = String(check.status || "skip").toLowerCase();
      const item = document.createElement("li");
      item.className = "diagnostics-check " + state;

      const mark = document.createElement("span");
      mark.className = "diagnostics-mark";
      mark.textContent = markFor(state);
      mark.setAttribute("aria-label", statusWord(state));

      const body = document.createElement("div");
      const title = document.createElement("strong");
      title.textContent = check.label || "Check";
      const detail = document.createElement("span");
      detail.className = "diagnostics-detail";
      detail.textContent = check.detail || "";
      body.appendChild(title);
      body.appendChild(detail);
      if (check.fix) {
        const fix = document.createElement("span");
        fix.className = "diagnostics-fix";
        fix.textContent = "Fix: " + check.fix;
        body.appendChild(fix);
      }
      item.appendChild(mark);
      item.appendChild(body);
      diagnosticsChecks.appendChild(item);
    });
  }

  function updateInstallLabel() {
    const choice = modelChoices.find((item) => item.key === selectedModel) || modelChoices[0];
    install.textContent = choice
      ? "Download " + choice.label + " · " + choice.size
      : "Download starter model";
  }

  function renderModelChoices(status) {
    const models = Array.isArray(status.models) ? status.models : [];
    if (!models.length) return;
    modelChoices = models;
    const fingerprint = JSON.stringify(models.map((item) => [
      item.key, item.label, item.size, item.note,
    ]));
    if (fingerprint !== modelFingerprint) {
      modelFingerprint = fingerprint;
      modelOptions.textContent = "";
      const legend = document.createElement("p");
      legend.className = "model-choices-hint";
      legend.textContent = "Choose one model to download:";
      modelOptions.appendChild(legend);
      models.forEach((spec) => {
        const label = document.createElement("label");
        label.className = "model-option";
        const input = document.createElement("input");
        input.type = "radio";
        input.name = "starter-model";
        input.value = spec.key;
        input.addEventListener("change", () => {
          if (!input.checked) return;
          selectedModel = spec.key;
          updateInstallLabel();
          api("/api/model", "POST", { model: spec.key })
            .then(render)
            .catch(showError);
        });
        const body = document.createElement("span");
        const title = document.createElement("strong");
        title.textContent = spec.label;
        const detail = document.createElement("small");
        detail.textContent = spec.size + " · " + spec.note;
        body.appendChild(title);
        body.appendChild(detail);
        label.appendChild(input);
        label.appendChild(body);
        modelOptions.appendChild(label);
      });
    }
    if (!selectedModel || !models.some((item) => item.key === selectedModel)) {
      selectedModel = status.model_key || models[0].key;
    }
    const working = ["preparing", "engine", "downloading", "loading"].includes(status.stage);
    modelOptions.querySelectorAll("input[name=starter-model]").forEach((input) => {
      input.checked = input.value === selectedModel;
      input.disabled = busy || Boolean(status.ready) || working;
    });
    updateInstallLabel();
  }

  function packTierLabel(pack) {
    const tiers = Array.isArray(pack && pack.tiers) ? pack.tiers : [];
    const labels = {
      1: "Tier 1 · survival phrases",
      2: "Tier 2 · vocabulary and sentence building",
      3: "Tier 3 · grammar and conversation practice",
      4: "Tier 4 · fluency practice",
    };
    const available = tiers
      .filter((item) => item && item.available)
      .map((item) => labels[Number(item.id)] || ("Tier " + Number(item.id)));
    const planned = tiers
      .filter((item) => item && !item.available)
      .map((item) => "Tier " + Number(item.id));
    let text = available.join(" + ") || "No tier available yet";
    if (planned.length) text += " · " + planned.join(" and ") + " not available yet";
    return text;
  }

  function renderSetupLanguage(status) {
    if (!setupLanguageSelect) return;
    const payload = status && status.language_packs && typeof status.language_packs === "object"
      ? status.language_packs
      : null;
    if (!payload) {
      if (setupLanguageStep) setupLanguageStep.hidden = false;
      return;
    }
    const choices = Array.isArray(payload.language_choices) ? payload.language_choices : [];
    const current = String(payload.install_language || "en");
    lastStatusLanguage = current;
    const fingerprint = JSON.stringify({
      current,
      choices: choices.map((item) => [
        item.code, item.name, item.native_name, Boolean(item.is_base), Boolean(item.installed),
      ]),
    });
    const active = document.activeElement === setupLanguageSelect;
    if (fingerprint !== languageFingerprint) {
      languageFingerprint = fingerprint;
      languageChoices = choices;
      const preserve = !languageBusy && setupLanguageSelect.options.length > 1
        ? String(setupLanguageSelect.value || "")
        : "";
      setupLanguageSelect.textContent = "";
      choices.forEach((item) => {
        const code = String(item.code || "");
        if (!code) return;
        const name = String(item.name || code);
        const native = String(item.native_name || "");
        const option = document.createElement("option");
        option.value = code;
        option.textContent = native && native !== name
          ? native + " — " + name
          : name + " — " + (native || name);
        setupLanguageSelect.appendChild(option);
      });
      if (preserve && choices.some((item) => String(item.code || "") === preserve)) {
        setupLanguageSelect.value = preserve;
      } else {
        setupLanguageSelect.value = current;
      }
    } else if (!languageBusy && !active && setupLanguageSelect.value !== current) {
      setupLanguageSelect.value = current;
    }
    setupLanguageSelect.disabled = languageBusy || Boolean(status.ready);
    if (setupLanguageStep) setupLanguageStep.hidden = false;
  }

  async function changeSetupLanguage() {
    if (!setupLanguageSelect || languageBusy) return;
    const code = String(setupLanguageSelect.value || "en");
    languageBusy = true;
    setupLanguageSelect.disabled = true;
    setLanguageNote("Saving language…");
    try {
      await api("/api/language-choice", "POST", { language: code });
      languageFingerprint = "";
      const status = await api("/api/status");
      render(status);
      if (setupLanguageSelect) setupLanguageSelect.value = code;
      languageBusy = false;
      if (setupLanguageSelect) setupLanguageSelect.disabled = Boolean(status.ready);
      languageFingerprint = "";
      renderSetupLanguage(status);
      setLanguageNote("Language saved. You can change it later.");
    } catch (error) {
      languageBusy = false;
      languageFingerprint = "";
      setLanguageNote("The language could not be saved.");
      showError(error);
      await refresh();
    }
  }

  async function updateLanguagePacks() {
    if (packBusy) return null;
    packBusy = true;
    if (languagePackStatus) languagePackStatus.textContent = "Saving language packs…";
    const inputs = Array.from(
      languagePackOptions.querySelectorAll("input[name=language-pack]")
    );
    const offeredCodes = new Set(
      inputs.map((input) => String(input.value || ""))
    );
    const selected = inputs
      .filter((input) => input.checked)
      .map((input) => String(input.value || ""));
    packInstalled.forEach((code) => {
      const key = String(code || "");
      if (key && !offeredCodes.has(key) && !selected.includes(key)) selected.push(key);
    });
    inputs.forEach((input) => {
      input.disabled = true;
    });
    try {
      const next = await api("/api/language-packs", "POST", { selected });
      packFingerprint = "";
      return next;
    } catch (error) {
      packFingerprint = "";
      throw error;
    } finally {
      packBusy = false;
      if (languagePackStatus) languagePackStatus.textContent = "";
    }
  }

  function renderLanguagePacks(status) {
    if (!languagePacks || !languagePackOptions) return;
    const payload = status && status.language_packs && typeof status.language_packs === "object"
      ? status.language_packs
      : null;
    const packs = payload && Array.isArray(payload.packs) ? payload.packs : [];
    if (!payload) {
      languagePacks.hidden = true;
      return;
    }
    const offered = packs.filter((pack) => pack && pack.offered !== false && !pack.is_base);
    packInstalled = Array.isArray(payload.installed)
      ? payload.installed.map((code) => String(code || ""))
      : packs.filter((pack) => pack && pack.installed).map((pack) => String(pack.code || ""));
    const working = ["preparing", "engine", "downloading", "loading"].includes(status.stage);
    languagePacks.hidden = Boolean(status.ready);
    const fingerprint = JSON.stringify({
      base: payload.install_language || "en",
      installed: packInstalled,
      packs: offered.map((item) => [
        item.code, item.name, item.native_name, item.size_text,
        item.installed, item.tiers_available,
      ]),
    });
    if (fingerprint !== packFingerprint && !packBusy) {
      packFingerprint = fingerprint;
      languagePackOptions.textContent = "";
      if (!offered.length) {
        const empty = document.createElement("p");
        empty.className = "model-choices-hint";
        empty.textContent = "No language packs are offered for this base language right now.";
        languagePackOptions.appendChild(empty);
      }
      offered.forEach((pack) => {
        const label = document.createElement("label");
        label.className = "pack-option";
        label.setAttribute("data-pack-code", String(pack.code || ""));
        const input = document.createElement("input");
        input.type = "checkbox";
        input.name = "language-pack";
        input.value = String(pack.code || "");
        input.checked = Boolean(pack.installed);
        input.addEventListener("change", () => {
          if (packBusy) return;
          updateLanguagePacks()
            .then((next) => {
              if (next) render(next);
            })
            .catch((error) => {
              if (languagePackStatus) {
                languagePackStatus.textContent = String(error.message || error);
              }
              refresh();
            });
        });
        const body = document.createElement("span");
        const title = document.createElement("strong");
        title.textContent = String(pack.name || pack.code) +
          (pack.native_name && pack.native_name !== pack.name ? " (" + pack.native_name + ")" : "");
        const detail = document.createElement("small");
        detail.textContent = String(pack.size_text || "") + " · " + packTierLabel(pack);
        body.appendChild(title);
        body.appendChild(detail);
        label.appendChild(input);
        label.appendChild(body);
        languagePackOptions.appendChild(label);
      });
    }
    languagePackOptions.querySelectorAll("input[name=language-pack]").forEach((input) => {
      const code = String(input.value || "");
      const match = offered.find((item) => String(item.code || "") === code);
      if (match && !packBusy) input.checked = Boolean(match.installed);
      input.disabled = busy || packBusy || Boolean(status.ready) || working;
    });
  }

  function showError(error) {
    errorBox.hidden = false;
    errorBox.textContent = String(error.message || error);
  }

  function render(status) {
    statusTitle.textContent = titleFor(status);
    statusText.textContent = status.message || "";
    statusDot.className = "status-dot";
    if (status.stage === "ready") statusDot.classList.add("ready");
    if (status.stage === "error" || status.stage === "preflight") {
      statusDot.classList.add("error");
    }
    if (status.workspace) workspace.textContent = status.workspace;
    renderSetupLanguage(status);
    renderModelChoices(status);
    renderLanguagePacks(status);
    renderDiagnostics(status.preflight);
    if (status.stage === "preflight" && lastStage !== "preflight") {
      diagnostics.open = true;
    }
    lastStage = status.stage || "";

    const progress = status.progress || {};
    const total = Number(progress.total) || 0;
    const done = Number(progress.done) || 0;
    const showProgress = ["engine", "downloading", "loading", "preparing"].includes(status.stage);
    progressWrap.hidden = !showProgress;
    if (showProgress) {
      if (total > 0) {
        const percent = Math.max(0, Math.min(100, Number(progress.percent) || Math.floor((done / total) * 100)));
        progressTrack.classList.remove("indeterminate");
        progressTrack.setAttribute("aria-valuenow", String(percent));
        progressBar.style.width = percent + "%";
        progressLabel.textContent = percent + "%" + (progress.label ? " · " + progress.label : "");
      } else {
        progressTrack.classList.add("indeterminate");
        progressTrack.removeAttribute("aria-valuenow");
        progressBar.style.width = "35%";
        progressLabel.textContent = "This can take a minute.";
      }
    }

    const isReady = Boolean(status.ready && status.studio_url);
    const isError = status.stage === "error";
    const isBlocked = status.stage === "preflight";
    const working = ["preparing", "engine", "downloading", "loading"].includes(status.stage);
    errorBox.hidden = !isError;
    errorBox.textContent = isError ? (status.error || status.message || "Please try again.") : "";
    install.hidden = isReady || isError || isBlocked || busy || working;
    modelOptions.hidden = isReady || working;
    open.hidden = !isReady && !status.studio_url;
    defer.hidden = isReady || working || Boolean(status.deferred);
    retry.hidden = !isError;
    recheck.disabled = busy;
    diagnosticsRecheck.disabled = busy;
    endpoint.disabled = busy || working;
    connect.disabled = busy || working;

    if (isReady && !redirecting) {
      redirecting = true;
      statusText.textContent = "Opening OffGrid…";
      window.setTimeout(() => {
        window.location.href = status.studio_url;
      }, 700);
    }
    applyI18n(status.language_packs && status.language_packs.install_language
      ? status.language_packs.install_language
      : lastStatusLanguage);
  }

  async function refresh() {
    try {
      const status = await api("/api/status");
      render(status);
      return status;
    } catch (error) {
      statusDot.className = "status-dot error";
      statusTitle.textContent = "Setup is not responding";
      statusText.textContent = String(error.message || error);
      errorBox.hidden = false;
      errorBox.textContent = "Close this page and run OffGrid again. The local setup service may have stopped.";
      install.hidden = true;
      modelOptions.hidden = true;
      if (languagePacks) languagePacks.hidden = true;
      defer.hidden = true;
      retry.hidden = true;
      applyI18n(lastStatusLanguage);
      return null;
    }
  }

  async function installModel() {
    if (busy) return;
    busy = true;
    install.disabled = true;
    install.textContent = "Starting setup…";
    try {
      render(await api("/api/install", "POST", selectedModel ? { model: selectedModel } : {}));
    } catch (error) {
      showError(error);
      retry.hidden = false;
      install.hidden = true;
    } finally {
      busy = false;
      install.disabled = false;
      updateInstallLabel();
    }
  }

  async function recheckServers() {
    if (busy) return;
    busy = true;
    recheck.disabled = true;
    diagnosticsRecheck.disabled = true;
    try {
      render(await api("/api/recheck", "POST"));
    } catch (error) {
      showError(error);
    } finally {
      busy = false;
      recheck.disabled = false;
      diagnosticsRecheck.disabled = false;
    }
  }

  async function deferModel() {
    if (busy) return;
    busy = true;
    defer.disabled = true;
    install.disabled = true;
    try {
      render(await api("/api/defer", "POST"));
    } catch (error) {
      showError(error);
    } finally {
      busy = false;
      defer.disabled = false;
      install.disabled = false;
    }
  }

  async function connectEndpoint() {
    if (busy) return;
    const value = endpoint.value.trim();
    if (!value) {
      showError(new Error("Enter the address of your local model server, such as 127.0.0.1:11434/v1."));
      endpoint.focus();
      return;
    }
    busy = true;
    connect.disabled = true;
    endpoint.disabled = true;
    try {
      render(await api("/api/connect", "POST", { endpoint: value }));
    } catch (error) {
      showError(error);
    } finally {
      busy = false;
      connect.disabled = false;
      endpoint.disabled = false;
    }
  }

  async function openStudio() {
    try {
      const result = await api("/api/open", "POST");
      if (result.studio_url) {
        window.location.href = result.studio_url;
      }
    } catch (error) {
      errorBox.hidden = false;
      errorBox.textContent = String(error.message || error);
    }
  }

  function setCopyStatus(message) {
    copyStatus.textContent = message;
    window.clearTimeout(copyTimer);
    copyTimer = window.setTimeout(() => {
      copyStatus.textContent = "";
    }, 5000);
  }

  function selectReport() {
    diagnosticsReport.focus();
    const selection = window.getSelection();
    if (!selection) return;
    const range = document.createRange();
    range.selectNodeContents(diagnosticsReport);
    selection.removeAllRanges();
    selection.addRange(range);
  }

  function legacyCopy(text) {
    const area = document.createElement("textarea");
    area.className = "copy-fallback";
    area.value = text;
    area.setAttribute("readonly", "");
    document.body.appendChild(area);
    area.select();
    let copied = false;
    try {
      copied = document.execCommand("copy");
    } catch (error) {
      copied = false;
    }
    area.remove();
    return copied;
  }

  async function copyReport() {
    const text = diagnosticsReport.textContent || "";
    if (!text) {
      setCopyStatus("The diagnostics report is not ready yet.");
      return;
    }
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
      } else if (!legacyCopy(text)) {
        throw new Error("clipboard unavailable");
      }
      setCopyStatus("Diagnostics copied.");
    } catch (error) {
      selectReport();
      setCopyStatus("Press Ctrl+C or Command+C to copy the selected report.");
    }
  }

  if (setupLanguageSelect) {
    setupLanguageSelect.addEventListener("change", changeSetupLanguage);
  }
  install.addEventListener("click", installModel);
  retry.addEventListener("click", installModel);
  defer.addEventListener("click", deferModel);
  recheck.addEventListener("click", recheckServers);
  diagnosticsRecheck.addEventListener("click", recheckServers);
  connect.addEventListener("click", connectEndpoint);
  endpoint.addEventListener("keydown", (event) => {
    if (event.key === "Enter") connectEndpoint();
  });
  copyDiagnostics.addEventListener("click", copyReport);
  open.addEventListener("click", openStudio);

  refresh();
  window.setInterval(refresh, 1000);
})();
