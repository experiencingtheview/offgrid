/* OffGrid Field: phone emergency cards and checklists. */
(() => {
  "use strict";

  const FIELD_URL = "/phone/api/field";
  const LARGE_TEXT_KEY = "offgrid-field-large-text";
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

  const state = {
    cards: [],
    checklists: [],
    selectedKind: "",
    selectedId: "",
    loading: false,
    deferredInstall: null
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
    clearDetail();
    showError("This phone is not paired. Open OffGrid Studio on your computer, show the phone pairing code, and scan or open it again.");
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

  const render = (data) => {
    const cards = Array.isArray(data.cards) ? data.cards : [];
    const checklists = Array.isArray(data.checklists) ? data.checklists : [];
    state.cards = cards.filter((item) => item && item.id && item.text);
    state.checklists = checklists.filter((item) => item && item.id && item.text);
    if (connectionLine) connectionLine.textContent = "Local emergency help";
    if (disclaimer) setText(disclaimer, String(data.disclaimer || "General guidance only, not medical or professional advice."));
    if (updated) {
      const when = data.updated_at ? new Date(Number(data.updated_at) * 1000) : null;
      setText(updated, when && !Number.isNaN(when.getTime()) ? "Updated " + when.toLocaleTimeString() : "");
    }
    renderList();
    const keep = state.selectedId ? findItem(state.selectedKind, state.selectedId) : null;
    if (keep) selectItem(state.selectedKind, state.selectedId, false);
    else if (state.cards.length) selectItem("card", state.cards[0].id, false);
    else clearDetail();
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
        pairingMessage();
        showNotice("");
        return;
      }
      let data = null;
      try { data = await response.json(); } catch (error) { data = null; }
      if (!response.ok || !data || data.ok !== true) {
        const message = data && data.error && data.error.message ? String(data.error.message) : "Field guidance could not load.";
        showError(message);
        showNotice("");
        return;
      }
      render(data);
      showNotice("Field guidance stays on this local network.");
    } catch (error) {
      showError("The local OffGrid phone hub did not answer. Check Wi-Fi and try Refresh.");
      showNotice("");
      if (connectionLine) connectionLine.textContent = "Offline";
    } finally {
      state.loading = false;
      if (refresh) refresh.disabled = false;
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
        ? "Install OffGrid Field for one-tap access to emergency cards and checklists."
        : "Use your browser Share or menu to add this page to your Home Screen. The page still works over your local network.";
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
        installCopy.textContent = "iPhone/iPad: Share → Add to Home Screen. Android: browser menu → Add to Home screen or Install app. No account is needed.";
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
    if (!document.hidden) load();
  });
  window.addEventListener("online", load);

  if ("serviceWorker" in navigator && window.isSecureContext) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("../service-worker.js", { scope: "../" }).catch(() => {
        // The page still works without the optional offline shell.
      });
    });
  }

  prepareInstall();
  load();
})();
