/* OffGrid Field: phone emergency cards and checklists. */
(() => {
  "use strict";

  const FIELD_URL = "/phone/api/field";
  const FIELD_ASSET_VERSION = "__OFFGRID_FIELD_ASSET_VERSION__";
  const LARGE_TEXT_KEY = "offgrid-field-large-text";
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
  const installCard = document.getElementById("field-install-card");
  const installButton = document.getElementById("field-install");
  const installCopy = document.getElementById("field-install-copy");
  const updateCard = document.getElementById("field-update");
  const updateCopy = document.getElementById("field-update-copy");
  const updateRefresh = document.getElementById("field-update-refresh");
  const pairStatus = document.getElementById("field-pair-status");
  const testButton = document.getElementById("field-test");

  const state = {
    cards: [],
    checklists: [],
    selectedKind: "",
    selectedId: "",
    loading: false,
    deferredInstall: null,
    swRegistration: null,
    hadController: false,
    serverVersion: ""
  };

  const setText = (node, value) => {
    if (node && node.textContent !== value) node.textContent = value;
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
      window.localStorage.setItem(OFFLINE_CACHE_KEY, JSON.stringify({
        saved_at: Number(savedAt) || Math.floor(Date.now() / 1000),
        data: {
          cards,
          checklists,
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
    if (!when || Number.isNaN(when.getTime())) return "an earlier session";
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
      showUpdateNotice("A newer Field version (" + version + ") is ready. Refresh to update.");
      if (connectionLine) setText(connectionLine, "Update ready");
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
          showUpdateNotice("The offline Field cache has a newer version (" + version + "). Refresh to update.");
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
    if (connectionLine) connectionLine.textContent = "Not paired";
    stopSpeech();
    state.cards = [];
    state.checklists = [];
    if (list) {
      list.replaceChildren();
      list.hidden = true;
    }
    clearDetail();
    setText(updated, "");
    setPairStatus("Pairing test failed: this phone is not paired.", false);
    showError("This phone is not paired. On your computer, show the Field pairing code and scan it again. If you only have the Studio phone code, open the Field page from OffGrid Home after pairing.");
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
      setText(speechNote, "This browser has no built-in speech. The full text is shown above.");
      return;
    }
    stopSpeech();
    const spoken = String(textBox ? textBox.textContent : "").trim();
    if (!spoken) {
      setText(speechNote, "There is no text to read.");
      return;
    }
    try {
      const utterance = new window.SpeechSynthesisUtterance(spoken);
      utterance.lang = "en-US";
      utterance.rate = 0.95;
      utterance.onend = () => setText(speechNote, "Finished reading.");
      utterance.onerror = () => setText(speechNote, "The browser voice could not read this text. Read it above.");
      window.speechSynthesis.speak(utterance);
      setText(speechNote, "Reading with the browser voice. OffGrid sends no text to a cloud service; your browser may use its own voice engine.");
    } catch (error) {
      setText(speechNote, "The browser voice could not start. Read the text above.");
    }
  };

  const findItem = (kind, id) => {
    const rows = kind === "checklist" ? state.checklists : state.cards;
    return rows.find((item) => String(item.id || "") === String(id || "")) || null;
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
    setText(kindLine, kind === "checklist" ? "Field checklist" : "Emergency card");
    setText(heading, String(item.title || "OffGrid field guidance"));
    setText(summary, String(item.summary || item.intro || ""));
    setText(textBox, String(item.text || ""));
    setText(speechNote, speechAvailable()
      ? "Read aloud uses this browser's built-in voice."
      : "This browser has no built-in speech. The full text is shown above.");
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
        button.textContent = String(item.title || id);
        button.addEventListener("click", () => selectItem(kind, id, true));
        list.appendChild(button);
      });
    };
    addGroup("card", "Emergency cards", state.cards);
    addGroup("checklist", "Field checklists", state.checklists);
    if (!state.cards.length && !state.checklists.length) {
      const empty = document.createElement("p");
      empty.className = "field-muted";
      empty.textContent = "No field cards were returned. Refresh when the local connection is back.";
      list.appendChild(empty);
    }
  };

  const render = (data, options) => {
    const opts = options && typeof options === "object" ? options : {};
    const offline = Boolean(opts.offline);
    const stale = Boolean(opts.stale);
    const cards = Array.isArray(data.cards) ? data.cards : [];
    const checklists = Array.isArray(data.checklists) ? data.checklists : [];
    state.cards = cards.filter((item) => item && item.id && item.text);
    state.checklists = checklists.filter((item) => item && item.id && item.text);
    if (connectionLine) {
      connectionLine.textContent = offline ? (stale ? "Old offline copy" : "Offline copy") : "Local emergency help";
    }
    if (disclaimer) setText(disclaimer, String(data.disclaimer || "General guidance only, not medical or professional advice."));
    if (updated) {
      const when = data.updated_at ? new Date(Number(data.updated_at) * 1000) : null;
      setText(updated, when && !Number.isNaN(when.getTime()) ? "Updated " + when.toLocaleTimeString() : "");
    }
    renderList();
    if (offline) {
      setPairStatus("", false);
    } else {
      checkServerVersion(data);
      setPairStatus(
        "Pairing test passed: /phone/api/field loaded " + state.cards.length +
          " cards and " + state.checklists.length + " checklists.",
        true
      );
    }
    const keep = state.selectedId ? findItem(state.selectedKind, state.selectedId) : null;
    if (keep) selectItem(state.selectedKind, state.selectedId, false);
    else if (state.cards.length) selectItem("card", state.cards[0].id, false);
    else clearDetail();
  };

  const showOfflineCopy = (reason) => {
    const cached = readOfflineCache();
    if (!cached) return false;
    const stale = offlineCopyIsStale(cached.saved_at);
    render(cached.data, { offline: true, stale });
    showError(reason || "");
    showNotice(
      (stale ? "Old offline copy loaded. Last saved " : "Offline copy loaded. Last saved ") +
        cachedTimeText(cached.saved_at) + "." +
        (reason ? " The local hub reported: " + reason + "." : "") +
        (stale ? " This copy may be out of date." : "") +
        " Connect to the local hub, then refresh, for the latest guidance."
    );
    return true;
  };

  const load = async () => {
    if (state.loading) return;
    state.loading = true;
    if (refresh) refresh.disabled = true;
    showError("");
    showNotice("Loading field cards…");
    try {
      const response = await fetch(FIELD_URL, {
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
        const message = data && data.error && data.error.message ? String(data.error.message) : "Field guidance could not load.";
        if (showOfflineCopy(message)) return;
        setPairStatus("Pairing test failed: /phone/api/field did not load.", false);
        showError(message);
        showNotice("");
        return;
      }
      render(data);
      writeOfflineCache(data, Math.floor(Date.now() / 1000));
      showNotice("Field guidance stays on this local network.");
    } catch (error) {
      if (showOfflineCopy()) return;
      setPairStatus("Pairing test failed: the local phone hub did not answer.", false);
      showError("The local OffGrid phone hub did not answer. Check Wi-Fi and try Refresh.");
      showNotice("");
      if (connectionLine) connectionLine.textContent = "Offline";
    } finally {
      state.loading = false;
      if (refresh) refresh.disabled = false;
    }
  };

  const testPairing = async () => {
    if (testButton) testButton.disabled = true;
    showNotice("Testing the phone pairing…");
    try {
      const response = await fetch(FIELD_URL + "?pair_test=1", {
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
        setPairStatus("Pairing test failed: /phone/api/field did not load.", false);
        showNotice("Pairing test failed. Check Wi-Fi and try again.");
        return;
      }
      const cardCount = Array.isArray(data.cards) ? data.cards.length : 0;
      const checklistCount = Array.isArray(data.checklists) ? data.checklists.length : 0;
      checkServerVersion(data);
      setPairStatus(
        "Pairing test passed: /phone/api/field loaded " + cardCount +
          " cards and " + checklistCount + " checklists.",
        true
      );
      showNotice("Pairing test passed. This phone can load the Field guidance.");
      /* Refresh live cards so an Offline copy label does not stay after a pass. */
      load();
    } catch (error) {
      setPairStatus("Pairing test failed: the local phone hub did not answer.", false);
      showNotice("Pairing test failed. Check Wi-Fi and try again.");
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
        ? "Install needs HTTPS or localhost. On this secure page, use Install or your browser's Add to Home Screen."
        : "Install needs HTTPS or localhost. On an open LAN HTTP link, use your browser's Share or menu to Add to Home Screen. The page still works over your local network.";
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
        installCopy.textContent = "Install needs HTTPS or localhost. On an open LAN HTTP link, use Add to Home Screen: iPhone/iPad Share → Add to Home Screen; Android browser menu → Add to Home screen. No account is needed.";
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
  if (stopButton) stopButton.addEventListener("click", () => stopSpeech("Audio stopped."));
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
  try {
    applyLargeText(window.localStorage.getItem(LARGE_TEXT_KEY) === "1");
  } catch (error) {
    applyLargeText(false);
  }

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
        showUpdateNotice("A newer Offline Field version is now ready. Refresh to update.");
      }
      state.hadController = true;
      relayServiceWorkerVersion();
    });
    navigator.serviceWorker.addEventListener("message", (event) => {
      const data = event.data || {};
      if (data.type === "OFFGRID_FIELD_UPDATE" && data.version && data.version !== FIELD_ASSET_VERSION) {
        showUpdateNotice("The offline Field cache has a newer version (" + data.version + "). Refresh to update.");
      }
    });
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("../service-worker.js", { scope: "../" }).then((registration) => {
        state.swRegistration = registration;
        if (registration.waiting) {
          showUpdateNotice("A newer Offline Field version is ready. Refresh to update.");
        }
        registration.addEventListener("updatefound", () => {
          const installing = registration.installing;
          if (!installing) return;
          installing.addEventListener("statechange", () => {
            if (installing.state === "installed" && navigator.serviceWorker.controller) {
              showUpdateNotice("A newer Offline Field version is ready. Refresh to update.");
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
