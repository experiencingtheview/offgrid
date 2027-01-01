/* OffGrid Field: phone emergency cards, checklists and phrasebook. */
(() => {
  "use strict";

  const FIELD_URL = "/phone/api/field";
  const FIELD_ASSET_VERSION = "__OFFGRID_FIELD_ASSET_VERSION__";
  const LARGE_TEXT_KEY = "offgrid-field-large-text";
  const LANGUAGE_KEY = "offgrid-field-language";
  const OFFLINE_CACHE_KEY = "offgrid-field-offline-v1";
  const OFFLINE_CACHE_MAX_ITEMS = 40;
  /* Warn when the saved copy is older than one day. */
  const OFFLINE_STALE_SECONDS = 24 * 60 * 60;
  const list = document.getElementById("field-list");
  const detail = document.getElementById("field-detail");
  const kindLine = document.getElementById("field-kind");
  const heading = document.getElementById("field-heading");
  const summary = document.getElementById("field-summary");
  const textBox = document.getElementById("field-text");
  const readButton = document.getElementById("field-read");
  const stopButton = document.getElementById("field-stop");
  const speechNote = document.getElementById("field-speech-note");
  const errorBox = document.getElementById("field-error");
  const noticeBox = document.getElementById("field-notice");
  const connectionLine = document.getElementById("field-connection");
  const disclaimer = document.getElementById("field-disclaimer");
  const updated = document.getElementById("field-updated");
  const refresh = document.getElementById("field-refresh");
  const largeText = document.getElementById("field-large-text");
  const languageSelect = document.getElementById("field-language");
  const installCard = document.getElementById("field-install-card");
  const installButton = document.getElementById("field-install");
  const installTitle = document.getElementById("field-install-title");
  const installCopy = document.getElementById("field-install-copy");
  const updateCard = document.getElementById("field-update");
  const updateTitle = document.getElementById("field-update-title");
  const updateCopy = document.getElementById("field-update-copy");
  const updateRefresh = document.getElementById("field-update-refresh");
  const pairStatus = document.getElementById("field-pair-status");
  const testButton = document.getElementById("field-test");
  const backLink = document.getElementById("field-back");
  const navAr = document.getElementById("field-nav-ar");
  const titleNode = document.getElementById("field-title");
  const largeTextLabel = document.getElementById("field-large-text-label");
  const languageLabel = document.getElementById("field-language-label");
  const privacyNode = document.getElementById("field-privacy");

  const state = {
    cards: [],
    checklists: [],
    phrases: [],
    phrasebook: null,
    phrasesById: {},
    locale: "en",
    ui: {},
    selectedKind: "",
    selectedId: "",
    loading: false,
    deferredInstall: null,
    swRegistration: null,
    hadController: false,
    serverVersion: "",
    lang: "en",
  };

  const setText = (node, value) => {
    if (node && node.textContent !== value) node.textContent = value;
  };

  const ui = (key, fallback) => {
    const value = state.ui && typeof state.ui[key] === "string" ? state.ui[key] : "";
    return value || fallback || "";
  };

  const uiFormat = (key, fallback, values) => {
    let text = ui(key, fallback);
    Object.keys(values || {}).forEach((name) => {
      text = text.replace("{" + name + "}", String(values[name]));
    });
    return text;
  };

  const requestedLanguage = () => {
    try {
      const params = new URLSearchParams(window.location.search || "");
      const fromUrl = params.get("lang");
      if (fromUrl) return String(fromUrl).toLowerCase().indexOf("es") === 0 ? "es" : "en";
    } catch (error) {
      /* keep the saved language */
    }
    try {
      const saved = window.localStorage.getItem(LANGUAGE_KEY);
      if (saved) return String(saved).toLowerCase().indexOf("es") === 0 ? "es" : "en";
    } catch (error) {
      /* storage may be blocked */
    }
    const browser = String(window.navigator.language || "").toLowerCase();
    return browser.indexOf("es") === 0 ? "es" : "en";
  };

  const showError = (message) => {
    if (!errorBox) return;
    setText(errorBox, message || "");
    if (message) errorBox.removeAttribute("hidden");
    else errorBox.setAttribute("hidden", "");
  };

  const showNotice = (message) => setText(noticeBox, message || "");

  const readOfflineCache = () => {
    try {
      const raw = window.localStorage.getItem(OFFLINE_CACHE_KEY);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== "object" || !parsed.data || typeof parsed.data !== "object") return null;
      if (!Array.isArray(parsed.data.cards) || !Array.isArray(parsed.data.checklists)) return null;
      return { data: parsed.data, saved_at: Number(parsed.saved_at) || 0 };
    } catch (error) {
      return null;
    }
  };

  const writeOfflineCache = (data, savedAt) => {
    try {
      const cards = Array.isArray(data.cards) ? data.cards.slice(0, OFFLINE_CACHE_MAX_ITEMS) : [];
      const checklists = Array.isArray(data.checklists) ? data.checklists.slice(0, OFFLINE_CACHE_MAX_ITEMS) : [];
      /* Keep the last good copy if a server reply comes back empty. */
      if (!cards.length || !checklists.length) return;
      const phrasebook = data.phrasebook && typeof data.phrasebook === "object" ? data.phrasebook : null;
      const phrases = phrasebook && Array.isArray(phrasebook.phrases)
        ? phrasebook.phrases.slice(0, OFFLINE_CACHE_MAX_ITEMS)
        : [];
      window.localStorage.setItem(OFFLINE_CACHE_KEY, JSON.stringify({
        saved_at: Number(savedAt) || Math.floor(Date.now() / 1000),
        data: {
          cards,
          checklists,
          phrasebook: phrasebook && phrases.length
            ? Object.assign({}, phrasebook, { phrases })
            : null,
          locale: data.locale === "es" ? "es" : "en",
          ui: data.ui && typeof data.ui === "object" ? data.ui : {},
          disclaimer: data.disclaimer || "",
          updated_at: data.updated_at || 0
        }
      }));
    } catch (error) {
      /* Private mode or full storage keeps the live page working. */
    }
  };

  const clearOfflineCache = () => {
    try { window.localStorage.removeItem(OFFLINE_CACHE_KEY); } catch (error) { /* ignore */ }
  };

  const cachedTimeText = (savedAt) => {
    const when = savedAt ? new Date(Number(savedAt) * 1000) : null;
    if (!when || Number.isNaN(when.getTime())) return ui("offline_earlier_session", "an earlier session");
    return when.toLocaleString();
  };

  const offlineCopyIsStale = (savedAt) => {
    const saved = Number(savedAt);
    if (!Number.isFinite(saved) || saved <= 0) return true;
    return Math.floor(Date.now() / 1000) - saved > OFFLINE_STALE_SECONDS;
  };

  const setPairStatus = (message, passed) => {
    if (!pairStatus) return;
    setText(pairStatus, message || "");
    if (message) pairStatus.dataset.state = passed ? "passed" : "failed";
    else delete pairStatus.dataset.state;
  };

  const showUpdateNotice = (message) => {
    if (!updateCard) return;
    if (updateCopy && message) setText(updateCopy, message);
    updateCard.hidden = false;
  };

  const checkServerVersion = (data) => {
    const version = data && typeof data.asset_version === "string" ? data.asset_version : "";
    if (!version) return;
    state.serverVersion = version;
    if (version !== FIELD_ASSET_VERSION) {
      showUpdateNotice(uiFormat("update_copy_version", "A newer Field version ({version}) is ready. Refresh to update.", { version }));
      if (connectionLine) setText(connectionLine, ui("connection_update", "Update ready"));
    }
  };

  const relayServiceWorkerVersion = () => {
    if (!navigator.serviceWorker || !state.swRegistration) return;
    const active = state.swRegistration.active;
    if (!active) return;
    try {
      const channel = new MessageChannel();
      channel.port1.onmessage = (event) => {
        const data = event.data || {};
        const version = typeof data.version === "string" ? data.version : "";
        if (version && version !== FIELD_ASSET_VERSION) {
          showUpdateNotice(uiFormat("update_copy_cache", "The offline Field cache has a newer version ({version}). Refresh to update.", { version }));
        }
      };
      active.postMessage({ type: "OFFGRID_FIELD_VERSION" }, [channel.port2]);
    } catch (error) {
      /* the page still works without the service worker version reply */
    }
  };

  const clearDetail = () => {
    state.selectedKind = "";
    state.selectedId = "";
    if (detail) detail.hidden = true;
    setText(kindLine, "");
    setText(heading, "");
    setText(summary, "");
    setText(textBox, "");
    setText(speechNote, "");
  };

  const pairingMessage = () => {
    if (connectionLine) connectionLine.textContent = ui("connection_unpaired", "Not paired");
    stopSpeech();
    state.cards = [];
    state.checklists = [];
    state.phrases = [];
    state.phrasebook = null;
    state.phrasesById = {};
    if (list) {
      list.replaceChildren();
      list.hidden = true;
    }
    clearDetail();
    setText(updated, "");
    setPairStatus(ui("pairing_failed_not_paired", "Pairing test failed: this phone is not paired."), false);
    showError(ui(
      "pairing_error_not_paired",
      "This phone is not paired. On your computer, show the Field pairing code and scan it again. If you only have the Studio phone code, open the Field page from OffGrid Home after pairing."
    ));
  };

  const speechAvailable = () =>
    typeof window.speechSynthesis === "object" &&
    window.speechSynthesis !== null &&
    typeof window.SpeechSynthesisUtterance === "function";

  const stopSpeech = (message) => {
    if (speechAvailable()) {
      try { window.speechSynthesis.cancel(); } catch (error) { /* ignore */ }
    }
    if (message !== undefined) setText(speechNote, message);
  };

  const readAloud = () => {
    if (!state.selectedId) return;
    if (!speechAvailable()) {
      setText(speechNote, ui("speech_missing", "This browser has no built-in speech. The full text is shown above."));
      return;
    }
    stopSpeech();
    const spoken = String(textBox ? textBox.textContent : "").trim();
    if (!spoken) {
      setText(speechNote, ui("speech_empty", "There is no text to read."));
      return;
    }
    try {
      const utterance = new window.SpeechSynthesisUtterance(spoken);
      const spanish = state.selectedKind === "phrase" || state.locale === "es";
      utterance.lang = spanish ? "es-ES" : "en-US";
      utterance.rate = 0.95;
      utterance.onend = () => setText(speechNote, ui("speech_finished", "Finished reading."));
      utterance.onerror = () => setText(speechNote, ui("speech_failed", "The browser voice could not read this text. Read it above."));
      window.speechSynthesis.speak(utterance);
      setText(speechNote, ui("speech_reading", "Reading with the browser voice. OffGrid sends no text to a cloud service; your browser may use its own voice engine."));
    } catch (error) {
      setText(speechNote, ui("speech_start_failed", "The browser voice could not start. Read the text above."));
    }
  };

  const findItem = (kind, id) => {
    if (kind === "phrase") {
      return state.phrasesById[String(id || "")] || null;
    }
    const rows = kind === "checklist" ? state.checklists : state.cards;
    return rows.find((item) => String(item.id || "") === String(id || "")) || null;
  };

  const phraseText = (item) => {
    const lines = [];
    lines.push(ui("phrase_english", "English") + ": " + String(item.en || ""));
    lines.push(ui("phrase_spanish", "Español") + ": " + String(item.es || ""));
    if (item.say) lines.push(ui("phrase_say", "Say it (rough guide)") + ": " + String(item.say));
    if (item.note) lines.push(String(item.note));
    lines.push("");
    lines.push(String(item.category_label || item.category || ""));
    lines.push(ui("phrase_note", "Phrasebook is a communication aid, not medical or legal advice. Use your local emergency number."));
    return lines.join("\n");
  };

  const selectItem = (kind, id, scroll) => {
    const item = findItem(kind, id);
    if (!item) return;
    stopSpeech();
    state.selectedKind = kind;
    state.selectedId = String(item.id || "");
    if (list) {
      Array.from(list.querySelectorAll("button")).forEach((button) => {
        const active = button.dataset.kind === kind && button.dataset.id === state.selectedId;
        button.setAttribute("aria-pressed", active ? "true" : "false");
      });
    }
    if (detail) detail.hidden = false;
    if (kind === "phrase") {
      setText(kindLine, ui("kind_phrase", "Phrasebook"));
      setText(heading, String(item.es || ""));
      setText(summary, String(item.en || ""));
      setText(textBox, phraseText(item));
    } else {
      setText(kindLine, kind === "checklist" ? ui("kind_checklist", "Field checklist") : ui("kind_card", "Emergency card"));
      setText(heading, String(item.title || ui("default_heading", "OffGrid field guidance")));
      setText(summary, String(item.summary || item.intro || ""));
      setText(textBox, String(item.text || ""));
    }
    setText(speechNote, speechAvailable()
      ? ui("speech_ready", "Read aloud uses this browser's built-in voice.")
      : ui("speech_missing", "This browser has no built-in speech. The full text is shown above."));
    if (scroll && detail && typeof detail.scrollIntoView === "function") {
      try { detail.scrollIntoView({ behavior: "smooth", block: "start" }); } catch (error) { /* ignore */ }
    }
  };

  const renderList = () => {
    if (!list) return;
    list.hidden = false;
    list.replaceChildren();
    const addGroup = (kind, label, rows) => {
      if (!rows.length) return;
      const group = document.createElement("span");
      group.className = "field-kind field-group";
      group.textContent = label;
      list.appendChild(group);
      rows.forEach((item) => {
        const id = String(item.id || "");
        if (!id) return;
        const button = document.createElement("button");
        button.type = "button";
        button.className = "field-chip";
        button.dataset.kind = kind;
        button.dataset.id = id;
        button.setAttribute("aria-pressed", state.selectedKind === kind && state.selectedId === id ? "true" : "false");
        button.textContent = String(kind === "phrase" ? item.es || item.en || id : item.title || id);
        button.addEventListener("click", () => selectItem(kind, id, true));
        list.appendChild(button);
      });
    };
    addGroup("card", ui("group_cards", "Emergency cards"), state.cards);
    addGroup("checklist", ui("group_checklists", "Field checklists"), state.checklists);
    addGroup("phrase", ui("group_phrasebook", "Emergency phrasebook"), state.phrases);
    if (!state.cards.length && !state.checklists.length && !state.phrases.length) {
      const empty = document.createElement("p");
      empty.className = "field-muted";
      empty.textContent = ui("empty", "No field cards were returned. Refresh when the local connection is back.");
      list.appendChild(empty);
    }
  };

  const applyUi = () => {
    if (titleNode) setText(titleNode, ui("title", "OffGrid Field"));
    if (backLink) {
      backLink.setAttribute("aria-label", ui("back", "Back to OffGrid Home"));
    }
    if (navAr) setText(navAr, ui("nav_ar", "AR"));
    if (installButton) setText(installButton, ui("install", "Install"));
    if (refresh) setText(refresh, ui("refresh", "Refresh"));
    if (installTitle) setText(installTitle, ui("install_title", "Keep this on your Home Screen"));
    if (updateTitle) setText(updateTitle, ui("update_title", "New Field version ready"));
    if (updateRefresh) setText(updateRefresh, ui("update_refresh", "Refresh to update"));
    if (largeTextLabel) setText(largeTextLabel, ui("large_text", "Large text"));
    if (languageLabel) setText(languageLabel, ui("language", "Language"));
    if (testButton) setText(testButton, ui("test_pairing", "Test pairing"));
    if (document.getElementById("field-toolbar")) {
      document.getElementById("field-toolbar").setAttribute("aria-label", ui("toolbar_label", "Reading options"));
    }
    if (list) list.setAttribute("aria-label", ui("list_label", "Emergency cards and checklists"));
    if (readButton) setText(readButton, ui("read_aloud", "Read aloud"));
    if (stopButton) setText(stopButton, ui("stop", "Stop"));
    if (privacyNode) setText(privacyNode, ui("privacy", "Served by OffGrid on your own network. Cards work as text without speech. No account, cloud service or telemetry."));
    if (disclaimer && !state.cards.length) {
      setText(disclaimer, ui("disclaimer", "General guidance only, not medical or professional advice."));
    }
  };

  const fieldUrl = (extra) => {
    const params = "lang=" + encodeURIComponent(state.lang || "en");
    return FIELD_URL + "?" + (extra ? extra + "&" : "") + params;
  };

  const render = (data, options) => {
    const opts = options && typeof options === "object" ? options : {};
    const offline = Boolean(opts.offline);
    const stale = Boolean(opts.stale);
    const cards = Array.isArray(data.cards) ? data.cards : [];
    const checklists = Array.isArray(data.checklists) ? data.checklists : [];
    const phrasebook = data.phrasebook && typeof data.phrasebook === "object" ? data.phrasebook : null;
    state.cards = cards.filter((item) => item && item.id && item.text);
    state.checklists = checklists.filter((item) => item && item.id && item.text);
    state.phrasebook = phrasebook;
    state.phrases = phrasebook && Array.isArray(phrasebook.phrases)
      ? phrasebook.phrases.filter((item) => item && item.id && item.es)
      : [];
    state.phrasesById = {};
    state.phrases.forEach((item) => { state.phrasesById[String(item.id)] = item; });
    state.locale = data.locale === "es" ? "es" : "en";
    state.ui = data.ui && typeof data.ui === "object" ? data.ui : {};
    document.documentElement.lang = state.locale;
    if (languageSelect) languageSelect.value = state.locale;
    applyUi();
    if (connectionLine) {
      setText(connectionLine, offline
        ? ui(
          stale ? "connection_old_offline_copy" : "connection_offline_copy",
          stale ? "Old offline copy" : "Offline copy"
        )
        : ui("connection", "Local emergency help"));
    }
    if (disclaimer) setText(disclaimer, String(data.disclaimer || ui("disclaimer", "General guidance only, not medical or professional advice.")));
    if (updated) {
      const when = data.updated_at ? new Date(Number(data.updated_at) * 1000) : null;
      setText(updated, when && !Number.isNaN(when.getTime())
        ? uiFormat("updated", "Updated {time}", { time: when.toLocaleTimeString() })
        : "");
    }
    renderList();
    prepareInstall();
    if (offline) {
      setPairStatus("", false);
    } else {
      checkServerVersion(data);
      setPairStatus(
        uiFormat("pairing_passed_count", "Pairing test passed: /phone/api/field loaded {cards} cards and {checklists} checklists.", {
          cards: state.cards.length,
          checklists: state.checklists.length,
        }),
        true
      );
    }
    const keep = state.selectedId ? findItem(state.selectedKind, state.selectedId) : null;
    if (keep) selectItem(state.selectedKind, state.selectedId, false);
    else if (state.cards.length) selectItem("card", state.cards[0].id, false);
    else if (state.phrases.length) selectItem("phrase", state.phrases[0].id, false);
    else clearDetail();
  };

  const showOfflineCopy = (reason) => {
    const cached = readOfflineCache();
    if (!cached) return false;
    const stale = offlineCopyIsStale(cached.saved_at);
    render(cached.data, { offline: true, stale });
    showError(reason || "");
    const when = cachedTimeText(cached.saved_at);
    let notice = uiFormat(
      stale ? "offline_old_copy_loaded" : "offline_copy_loaded",
      stale ? "Old offline copy loaded. Last saved {when}." : "Offline copy loaded. Last saved {when}.",
      { when }
    );
    if (reason) {
      notice += " " + uiFormat("offline_hub_reported", "The local hub reported: {reason}.", { reason });
    }
    if (stale) notice += " " + ui("offline_may_be_out_of_date", "This copy may be out of date.");
    notice += " " + ui("offline_connect_refresh", "Connect to the local hub, then refresh, for the latest guidance.");
    showNotice(notice);
    return true;
  };

  const load = async () => {
    if (state.loading) return;
    state.loading = true;
    if (refresh) refresh.disabled = true;
    showError("");
    showNotice(ui("loading", "Loading field cards…"));
    try {
      const response = await fetch(fieldUrl(""), {
        method: "GET",
        credentials: "same-origin",
        cache: "no-store",
        headers: { Accept: "application/json" }
      });
      if (response.status === 401) {
        clearOfflineCache();
        pairingMessage();
        showNotice("");
        return;
      }
      let data = null;
      try { data = await response.json(); } catch (error) { data = null; }
      if (!response.ok || !data || data.ok !== true) {
        const message = data && data.error && data.error.message ? String(data.error.message) : ui("load_error", "Field guidance could not load.");
        if (showOfflineCopy(message)) return;
        setPairStatus(ui("pairing_failed_load", "Pairing test failed: /phone/api/field did not load."), false);
        showError(message);
        showNotice("");
        return;
      }
      render(data);
      writeOfflineCache(data, Math.floor(Date.now() / 1000));
      showNotice(ui("loaded_note", "Field guidance stays on this local network."));
    } catch (error) {
      if (showOfflineCopy()) return;
      setPairStatus(ui("pairing_failed_hub", "Pairing test failed: the local phone hub did not answer."), false);
      showError(ui("hub_error", "The local OffGrid phone hub did not answer. Check Wi-Fi and try Refresh."));
      showNotice("");
      if (connectionLine) setText(connectionLine, ui("connection_offline", "Offline"));
    } finally {
      state.loading = false;
      if (refresh) refresh.disabled = false;
    }
  };

  const testPairing = async () => {
    if (testButton) testButton.disabled = true;
    showNotice(ui("test_loading", "Testing the phone pairing…"));
    try {
      const response = await fetch(fieldUrl("pair_test=1"), {
        method: "GET",
        credentials: "same-origin",
        cache: "no-store",
        headers: { Accept: "application/json" }
      });
      if (response.status === 401) {
        clearOfflineCache();
        pairingMessage();
        showNotice("");
        return;
      }
      let data = null;
      try { data = await response.json(); } catch (error) { data = null; }
      if (!response.ok || !data || data.ok !== true) {
        setPairStatus(ui("pairing_failed_load", "Pairing test failed: /phone/api/field did not load."), false);
        showNotice(ui("test_failed", "Pairing test failed. Check Wi-Fi and try again."));
        return;
      }
      const cardCount = Array.isArray(data.cards) ? data.cards.length : 0;
      const checklistCount = Array.isArray(data.checklists) ? data.checklists.length : 0;
      checkServerVersion(data);
      setPairStatus(
        uiFormat("pairing_passed_count", "Pairing test passed: /phone/api/field loaded {cards} cards and {checklists} checklists.", {
          cards: cardCount,
          checklists: checklistCount,
        }),
        true
      );
      showNotice(ui("test_passed", "Pairing test passed. This phone can load the Field guidance."));
      /* Refresh live cards so an Offline copy label does not stay after a pass. */
      load();
    } catch (error) {
      setPairStatus(ui("pairing_failed_hub", "Pairing test failed: the local phone hub did not answer."), false);
      showNotice(ui("test_failed", "Pairing test failed. Check Wi-Fi and try again."));
    } finally {
      if (testButton) testButton.disabled = false;
    }
  };

  const applyLargeText = (enabled) => {
    document.body.classList.toggle("large-text", Boolean(enabled));
    if (largeText) largeText.checked = Boolean(enabled);
  };

  const standalone = () =>
    (window.matchMedia && window.matchMedia("(display-mode: standalone)").matches) ||
    window.navigator.standalone === true;

  const prepareInstall = () => {
    if (installCard) installCard.hidden = standalone();
    if (standalone()) {
      if (installButton) installButton.hidden = true;
      return;
    }
    if (installButton) installButton.hidden = false;
    if (installCopy) {
      installCopy.textContent = window.isSecureContext
        ? ui("install_copy_secure", "Install needs HTTPS or localhost. On this secure page, use Install or your browser's Add to Home Screen.")
        : ui("install_copy_http", "Install needs HTTPS or localhost. On an open LAN HTTP link, use your browser's Share or menu to Add to Home Screen. The page still works over your local network.");
    }
  };

  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    state.deferredInstall = event;
    if (installButton) installButton.hidden = false;
    if (installCard) installCard.hidden = false;
  });

  window.addEventListener("appinstalled", () => {
    state.deferredInstall = null;
    if (installButton) installButton.hidden = true;
    if (installCard) installCard.hidden = true;
  });

  if (installButton) {
    installButton.addEventListener("click", async () => {
      if (state.deferredInstall) {
        state.deferredInstall.prompt();
        try { await state.deferredInstall.userChoice; } catch (error) { /* ignore */ }
        state.deferredInstall = null;
        return;
      }
      if (installCopy) {
        installCopy.textContent = ui("install_copy_help", "Install needs HTTPS or localhost. On an open LAN HTTP link, use Add to Home Screen: iPhone/iPad Share → Add to Home Screen; Android browser menu → Add to Home screen. No account is needed.");
      }
      if (installCard) {
        installCard.hidden = false;
        if (typeof installCard.scrollIntoView === "function") {
          try { installCard.scrollIntoView({ behavior: "smooth", block: "start" }); } catch (error) { /* ignore */ }
        }
      }
    });
  }

  if (readButton) readButton.addEventListener("click", readAloud);
  if (stopButton) stopButton.addEventListener("click", () => stopSpeech(ui("audio_stopped", "Audio stopped.")));
  if (refresh) refresh.addEventListener("click", load);
  if (testButton) testButton.addEventListener("click", testPairing);
  if (updateRefresh) updateRefresh.addEventListener("click", () => window.location.reload());
  if (largeText) {
    largeText.addEventListener("change", () => {
      const enabled = Boolean(largeText.checked);
      applyLargeText(enabled);
      try { window.localStorage.setItem(LARGE_TEXT_KEY, enabled ? "1" : "0"); } catch (error) { /* ignore */ }
    });
  }
  if (languageSelect) {
    languageSelect.addEventListener("change", () => {
      state.lang = languageSelect.value === "es" ? "es" : "en";
      try { window.localStorage.setItem(LANGUAGE_KEY, state.lang); } catch (error) { /* ignore */ }
      state.selectedKind = "";
      state.selectedId = "";
      load();
    });
  }
  try {
    applyLargeText(window.localStorage.getItem(LARGE_TEXT_KEY) === "1");
  } catch (error) {
    applyLargeText(false);
  }
  state.lang = requestedLanguage();
  if (languageSelect) languageSelect.value = state.lang;

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) return;
    load();
    if (state.swRegistration) {
      state.swRegistration.update().then(relayServiceWorkerVersion).catch(() => {});
      relayServiceWorkerVersion();
    }
  });
  window.addEventListener("online", load);

  if ("serviceWorker" in navigator && window.isSecureContext) {
    state.hadController = Boolean(navigator.serviceWorker.controller);
    navigator.serviceWorker.addEventListener("controllerchange", () => {
      if (state.hadController) {
        showUpdateNotice(ui("update_copy_ready", "A newer Offline Field version is now ready. Refresh to update."));
      }
      state.hadController = true;
      relayServiceWorkerVersion();
    });
    navigator.serviceWorker.addEventListener("message", (event) => {
      const data = event.data || {};
      if (data.type === "OFFGRID_FIELD_UPDATE" && data.version && data.version !== FIELD_ASSET_VERSION) {
        showUpdateNotice(uiFormat("update_copy_cache", "The offline Field cache has a newer version ({version}). Refresh to update.", { version: data.version }));
      }
    });
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("../service-worker.js", { scope: "../" }).then((registration) => {
        state.swRegistration = registration;
        if (registration.waiting) {
          showUpdateNotice(ui("update_copy_ready", "A newer Offline Field version is now ready. Refresh to update."));
        }
        registration.addEventListener("updatefound", () => {
          const installing = registration.installing;
          if (!installing) return;
          installing.addEventListener("statechange", () => {
            if (installing.state === "installed" && navigator.serviceWorker.controller) {
              showUpdateNotice(ui("update_copy_ready", "A newer Offline Field version is now ready. Refresh to update."));
            }
          });
        });
        registration.update().then(relayServiceWorkerVersion).catch(() => {});
        relayServiceWorkerVersion();
      }).catch(() => {
        // The page still works without the optional offline shell.
      });
    });
  }

  prepareInstall();
  load();
})();
