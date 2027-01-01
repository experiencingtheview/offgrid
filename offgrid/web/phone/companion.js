/* OffGrid Companion: local phone companion PWA. */
(() => {
  "use strict";

  const SNAPSHOT_URL = "/phone/api/companion";
  const ACTION_URL = "/phone/api/companion";
  const APPS_URL = "/phone/api/companion/apps";
  const COPY_KEY = "offgrid-companion-copy-v1";
  const CHECK_KEY = "offgrid-companion-open-checks-v1";
  const LINK_KEY = "offgrid-companion-link-v1";
  const INBOX_KEY = "offgrid-companion-inbox-v1";

  const els = {
    offline: document.getElementById("companion-offline"),
    note: document.getElementById("companion-note"),
    updated: document.getElementById("companion-updated"),
    refresh: document.getElementById("companion-refresh"),
    modeTitle: document.getElementById("companion-mode-title"),
    modeDetail: document.getElementById("companion-mode-detail"),
    modeHome: document.getElementById("companion-mode-home"),
    modeLeaving: document.getElementById("companion-mode-leaving"),
    panicStatus: document.getElementById("companion-panic-status"),
    panicMessage: document.getElementById("companion-panic-message"),
    panicTrigger: document.getElementById("companion-panic-trigger"),
    panicCancelForm: document.getElementById("companion-panic-cancel-form"),
    panicCancelPassphrase: document.getElementById("companion-panic-cancel-passphrase"),
    panicImOk: document.getElementById("companion-panic-im-ok"),
    panicTest: document.getElementById("companion-panic-test"),
    panicStopTest: document.getElementById("companion-panic-stop-test"),
    panicSpeechForm: document.getElementById("companion-panic-speech-form"),
    panicSpeechText: document.getElementById("companion-panic-speech-text"),
    panicSpeechNote: document.getElementById("companion-panic-speech-note"),
    panicWho: document.getElementById("companion-panic-who"),
    panicVolunteers: document.getElementById("companion-panic-volunteers"),
    panicEmergency: document.getElementById("companion-panic-emergency"),
    panicFalseForm: document.getElementById("companion-panic-false-form"),
    panicFalseReason: document.getElementById("companion-panic-false-reason"),
    panicAudit: document.getElementById("companion-panic-audit"),
    alerts: document.getElementById("companion-alerts"),
    alertsEmpty: document.getElementById("companion-alerts-empty"),
    homeSummary: document.getElementById("companion-home-summary"),
    readings: document.getElementById("companion-readings"),
    reportSummary: document.getElementById("companion-report-summary"),
    reportText: document.getElementById("companion-report-text"),
    reportRefresh: document.getElementById("companion-report-refresh"),
    talkForm: document.getElementById("companion-talk-form"),
    talkText: document.getElementById("companion-talk-text"),
    talkReply: document.getElementById("companion-talk-reply"),
    talks: document.getElementById("companion-talks"),
    fallbackStatus: document.getElementById("companion-fallback-status"),
    fallbackToggle: document.getElementById("companion-fallback-toggle"),
    linkStatus: document.getElementById("companion-link-status"),
    linkTunnel: document.getElementById("companion-link-tunnel"),
    linkWan: document.getElementById("companion-link-wan"),
    linkPolicy: document.getElementById("companion-link-policy"),
    linkQueue: document.getElementById("companion-link-queue"),
    linkHome: document.getElementById("companion-link-home"),
    linkAway: document.getElementById("companion-link-away"),
    linkPush: document.getElementById("companion-link-push"),
    linkForm: document.getElementById("companion-link-form"),
    linkCode: document.getElementById("companion-link-code"),
    linkInboxRefresh: document.getElementById("companion-link-inbox-refresh"),
    linkInboxNote: document.getElementById("companion-link-inbox-note"),
    linkInbox: document.getElementById("companion-link-inbox"),
    apps: document.getElementById("companion-apps"),
    privacy: document.getElementById("companion-privacy"),
  };

  const state = {
    platform: "other",
    snapshot: null,
    refreshing: false,
    busyApps: {},
    linkPaired: null,
    inbox: [],
  };

  const ua = String(navigator.userAgent || "");
  if (/android/i.test(ua)) state.platform = "android";
  else if (/iphone|ipad|ipod/i.test(ua)) state.platform = "ios";

  function node(tag, className, text) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }

  function show(el, visible) {
    if (el) el.hidden = !visible;
  }

  function setNote(message) {
    els.note.textContent = message || "";
    els.note.hidden = !message;
  }

  function formatWhen(value) {
    if (!value) return "";
    const date = typeof value === "number" ? new Date(value * 1000) : new Date(value);
    if (Number.isNaN(date.getTime())) return "";
    try {
      return date.toLocaleString([], {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      });
    } catch (error) {
      return "";
    }
  }

  function readJson(key, fallback) {
    try {
      const raw = window.localStorage.getItem(key);
      if (!raw) return fallback;
      const value = JSON.parse(raw);
      return value === null || value === undefined ? fallback : value;
    } catch (error) {
      return fallback;
    }
  }

  function writeJson(key, value) {
    try {
      window.localStorage.setItem(key, JSON.stringify(value));
    } catch (error) {
      /* private mode or full storage: keep the page usable */
    }
  }

  function getChecks() {
    const value = readJson(CHECK_KEY, {});
    return value && typeof value === "object" ? value : {};
  }

  function setCheck(appId, value) {
    const checks = getChecks();
    if (value) checks[appId] = value;
    else delete checks[appId];
    writeJson(CHECK_KEY, checks);
  }

  function markChecksObserved() {
    const checks = getChecks();
    let changed = false;
    Object.keys(checks).forEach((key) => {
      const item = checks[key];
      if (item && item.attempt_id && !item.observed) {
        item.observed = true;
        changed = true;
      }
    });
    if (changed) writeJson(CHECK_KEY, checks);
  }

  function applySavedCopy(message) {
    const saved = readJson(COPY_KEY, null);
    if (saved && saved.snapshot) {
      state.snapshot = saved.snapshot;
      show(els.offline, true);
      setNote(message || "Showing the last saved copy on this phone.");
      render();
      return true;
    }
    show(els.offline, true);
    setNote(message || "No saved copy yet. Connect to the home Wi-Fi once to load the companion.");
    return false;
  }

  async function readSnapshot() {
    const online = navigator.onLine !== false;
    const url =
      SNAPSHOT_URL +
      "?platform=" +
      encodeURIComponent(state.platform) +
      "&online=" +
      (online ? "1" : "0");
    let failure = null;
    try {
      const response = await fetch(url, {
        method: "GET",
        credentials: "same-origin",
        cache: "no-store",
        headers: { Accept: "application/json" },
      });
      if (!response.ok) {
        let detail = "The hub did not answer.";
        try {
          const data = await response.json();
          if (data && (data.detail || data.error)) detail = String(data.detail || data.error);
        } catch (error) {
          /* keep the default message */
        }
        if (response.status === 401) {
          detail = "Pairing ended. Ask the hub computer for a new QR code.";
        }
        failure = new Error(detail);
        failure.hubAnswered = true;
        throw failure;
      }
      const data = await response.json();
      if (!data || data.ok !== true) throw new Error("The hub sent an unexpected answer.");
      state.snapshot = data;
      writeJson(COPY_KEY, { saved_at: Date.now(), snapshot: data });
      show(els.offline, false);
      return data;
    } catch (error) {
      if (error && error.hubAnswered) {
        show(els.offline, false);
        setNote(String(error.message || "The hub did not accept the request."));
        return null;
      }
      applySavedCopy("Offline. Showing the last saved copy. Actions wait until this phone is on the hub's local network.");
      return null;
    }
  }

  async function postJson(url, payload, allowWhenOffline) {
    if (navigator.onLine === false && !allowWhenOffline) {
      setNote("This phone is offline. Connect to the home Wi-Fi and try again. Nothing was sent.");
      return null;
    }
    let response = null;
    let data = {};
    try {
      response = await fetch(url, {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(payload),
      });
      try {
        data = await response.json();
      } catch (error) {
        data = {};
      }
    } catch (error) {
      setNote("The hub did not answer. Check that this phone is on the home Wi-Fi, then try again.");
      return null;
    }
    if (!response.ok) {
      if (response.status === 401) {
        setNote("Pairing ended. Ask the hub computer for a new QR code.");
      } else {
        const message = data && (data.detail || data.error || data.message);
        setNote(String(message || "The hub did not accept that action."));
      }
      return null;
    }
    return data;
  }

  async function refresh() {
    if (state.refreshing) return;
    state.refreshing = true;
    try {
      await readSnapshot();
      render();
    } finally {
      state.refreshing = false;
    }
  }

  function render() {
    const snap = state.snapshot;
    if (!snap) return;
    els.modeTitle.textContent = snap.mode_label || "Home";
    els.modeDetail.textContent = snap.mode_changed_at
      ? "Last changed " + formatWhen(snap.mode_changed_at)
      : "Alerts stay on the local network.";
    els.modeHome.classList.toggle("active", snap.mode === "home");
    els.modeLeaving.classList.toggle("active", snap.mode === "leaving");
    els.updated.textContent = "updated " + (formatWhen(snap.updated_at) || "now");
    els.privacy.textContent = snap.privacy || "";
    renderAlerts(Array.isArray(snap.alerts) ? snap.alerts : []);
    renderHome(snap.home || {});
    renderReport(snap.report || {});
    renderTalks(Array.isArray(snap.talks) ? snap.talks : []);
    renderFallback(snap.fallback || {});
    renderPanic(snap.panic || {});
    renderLink(snap.link || {});
    renderApps(snap.apps || {});
  }

  function renderPanic(panic) {
    const info = panic && typeof panic === "object" ? panic : {};
    const status = String(info.status || "unavailable");
    const label = String(info.status_label || (status === "active" ? "PANIC ALERT ACTIVE" : "Ready"));
    if (els.panicStatus) {
      els.panicStatus.textContent = label;
      els.panicStatus.className = "muted panic-status panic-" + status;
    }
    if (els.panicTrigger) {
      els.panicTrigger.disabled = status === "active" || status === "test";
    }
    show(els.panicStopTest, status === "test");
    const who = info.who_alerted && typeof info.who_alerted === "object" ? info.who_alerted : {};
    if (els.panicWho) {
      els.panicWho.replaceChildren();
      const lines = Array.isArray(who.lines) ? who.lines : [];
      lines.forEach((line) => {
        els.panicWho.append(node("li", "alert-item", String(line)));
      });
      if (!lines.length) {
        els.panicWho.append(node("li", "muted", "Open panic setup on the hub to add contacts and see who gets alerted."));
      }
    }
    if (els.panicVolunteers) {
      els.panicVolunteers.replaceChildren();
      const lines = Array.isArray(who.volunteer_lines) ? who.volunteer_lines : [];
      lines.forEach((line) => {
        els.panicVolunteers.append(node("li", "hint", String(line)));
      });
      if (!lines.length) {
        els.panicVolunteers.append(node("li", "muted", "No opt-in volunteers on the hub's Neighbor Skill Map."));
      }
    }
    if (els.panicEmergency) {
      els.panicEmergency.textContent = String(
        info.emergency_note || who.emergency_note || "OffGrid does not call emergency services automatically."
      );
    }
    if (els.panicSpeechNote) {
      els.panicSpeechNote.textContent = String(
        info.speech_note || "Speech is recognized only on the device. No audio leaves it."
      );
    }
    if (els.panicAudit) {
      els.panicAudit.replaceChildren();
      const entries = Array.isArray(info.audit) ? info.audit.slice(0, 5) : [];
      entries.forEach((entry) => {
        const item = entry && typeof entry === "object" ? entry : {};
        const when = item.at ? formatWhen(item.at) + " - " : "";
        els.panicAudit.append(
          node("li", "hint", when + String(item.event || "") + ": " + String(item.detail || ""))
        );
      });
      if (!entries.length) {
        els.panicAudit.append(node("li", "muted", "No panic events yet."));
      }
    }
  }

  async function panicAction(payload) {
    const data = await postJson(ACTION_URL, payload, true);
    if (els.panicMessage) {
      els.panicMessage.textContent = data ? String(data.message || "") : "";
    }
    if (payload.action === "panic_cancel" && els.panicCancelPassphrase) {
      els.panicCancelPassphrase.value = "";
    }
    if (payload.action === "panic_speech" && els.panicSpeechText) {
      els.panicSpeechText.value = "";
    }
    await refresh();
    return data;
  }

  function bindPanic() {
    let pressTimer = null;
    let longFired = false;
    const clearPress = () => {
      if (pressTimer) {
        window.clearTimeout(pressTimer);
        pressTimer = null;
      }
    };
    if (els.panicTrigger) {
      els.panicTrigger.addEventListener("click", () => {
        if (longFired) {
          longFired = false;
          return;
        }
        panicAction({ action: "panic_trigger", source: "phone_widget", tier: "phone", long_press: false });
      });
      els.panicTrigger.addEventListener("pointerdown", () => {
        clearPress();
        pressTimer = window.setTimeout(() => {
          pressTimer = null;
          longFired = true;
          window.setTimeout(() => {
            longFired = false;
          }, 700);
          panicAction({ action: "panic_trigger", source: "phone_widget", tier: "phone", long_press: true });
        }, 1200);
      });
      ["pointerup", "pointerleave", "pointercancel"].forEach((type) => {
        els.panicTrigger.addEventListener(type, clearPress);
      });
    }
    if (els.panicCancelForm) {
      els.panicCancelForm.addEventListener("submit", (event) => {
        event.preventDefault();
        const value = String((els.panicCancelPassphrase && els.panicCancelPassphrase.value) || "");
        if (!value) {
          if (els.panicMessage) els.panicMessage.textContent = "Enter the cancel passphrase first.";
          return;
        }
        panicAction({ action: "panic_cancel", passphrase: value });
      });
    }
    if (els.panicImOk) {
      els.panicImOk.addEventListener("click", () => {
        panicAction({ action: "panic_im_ok" });
      });
    }
    if (els.panicTest) {
      els.panicTest.addEventListener("click", () => {
        panicAction({ action: "panic_test", tier: "phone" });
      });
    }
    if (els.panicStopTest) {
      els.panicStopTest.addEventListener("click", () => {
        panicAction({ action: "panic_stop_test" });
      });
    }
    if (els.panicSpeechForm) {
      els.panicSpeechForm.addEventListener("submit", (event) => {
        event.preventDefault();
        const transcript = String((els.panicSpeechText && els.panicSpeechText.value) || "").trim();
        if (!transcript) {
          if (els.panicMessage) els.panicMessage.textContent = "Type the spoken phrase first.";
          return;
        }
        panicAction({
          action: "panic_speech",
          transcript: transcript,
          tier: "phone",
          device_local: true,
        });
      });
    }
    if (els.panicFalseForm) {
      els.panicFalseForm.addEventListener("submit", (event) => {
        event.preventDefault();
        const reason = String((els.panicFalseReason && els.panicFalseReason.value) || "").trim();
        const passphrase = String((els.panicCancelPassphrase && els.panicCancelPassphrase.value) || "");
        panicAction({ action: "panic_false_alarm", reason: reason, passphrase: passphrase });
      });
    }
  }

  function renderAlerts(alerts) {
    els.alerts.replaceChildren();
    alerts.forEach((alert) => {
      const item = node("li", "alert-item" + (alert.read ? " is-read" : ""));
      const head = node("div", "alert-head");
      const level = String(alert.level || "notice");
      head.append(node("span", "level level-" + level, level.toUpperCase()));
      head.append(node("strong", "", alert.title || "Alert"));
      item.append(head);
      if (alert.body) item.append(node("p", "muted", alert.body));
      const meta = node("div", "alert-meta");
      meta.append(node("span", "muted", formatWhen(alert.created_at)));
      if (alert.mesh && alert.mesh.status === "queued") {
        meta.append(node("span", "pill", "Queued to convoy radio"));
      }
      if (alert.read) {
        meta.append(node("span", "pill", "Seen"));
      } else {
        const ack = node("button", "small secondary", "Mark seen");
        ack.type = "button";
        ack.addEventListener("click", () => {
          companionAction({ action: "ack", id: alert.id });
        });
        meta.append(ack);
      }
      item.append(meta);
      els.alerts.append(item);
    });
    show(els.alertsEmpty, alerts.length === 0);
  }

  function renderHome(home) {
    els.homeSummary.textContent = home.message || "No home devices are connected yet.";
    els.readings.replaceChildren();
    const readings = Array.isArray(home.readings) ? home.readings : [];
    readings.forEach((reading) => {
      const item = node("li", "alert-item");
      const line = node("div", "alert-head");
      line.append(node("strong", "", reading.name || reading.point || "Sensor"));
      const unit = reading.unit ? " " + reading.unit : "";
      line.append(
        node(
          "span",
          reading.ok ? "pill" : "pill level-warning",
          reading.ok ? String(reading.value || "") + unit : "not answering"
        )
      );
      item.append(line);
      if (!reading.ok && reading.detail) item.append(node("p", "muted", reading.detail));
      els.readings.append(item);
    });
  }

  function renderReport(report) {
    els.reportSummary.textContent = report.summary || "No report yet.";
    els.reportText.textContent = report.text || "Press \"Make report now\" to build the nightly report.";
  }

  function renderTalks(talks) {
    els.talks.replaceChildren();
    talks.slice(0, 8).forEach((talk) => {
      const item = node("li", "talk-item");
      item.append(node("p", "hint", (talk.at ? formatWhen(talk.at) + " - " : "") + "You: " + (talk.text || "")));
      item.append(node("p", "muted", "Companion: " + (talk.reply || "")));
      els.talks.append(item);
    });
  }

  function renderFallback(fallback) {
    const parts = [fallback.enabled ? "Fallback is on." : "Fallback is off."];
    if (fallback.ready) {
      parts.push("Convoy bridge ready" + (fallback.convoy_name ? ": " + fallback.convoy_name + "." : "."));
    } else {
      parts.push("Needs a paired convoy with alerts sharing turned on.");
    }
    els.fallbackStatus.textContent = parts.join(" ") + " " + (fallback.note || "");
    els.fallbackToggle.textContent = fallback.enabled ? "Turn off" : "Turn on";
  }

  function readLinkState() {
    const value = readJson(LINK_KEY, null);
    if (value && typeof value === "object" && value.mailbox && value.pull_key && value.shared_key) {
      return value;
    }
    return null;
  }

  function relayBase(value) {
    const raw = String(value || "").trim();
    if (!raw) throw new Error("No alert relay URL is stored yet. Set it on the hub and pair the link again.");
    let parsed;
    try {
      parsed = new URL(raw);
    } catch (error) {
      throw new Error("The stored alert relay URL is not valid.");
    }
    const protocol = parsed.protocol.toLowerCase();
    const host = parsed.hostname.toLowerCase();
    const loopback = host === "127.0.0.1" || host === "localhost" || host === "::1" || host === "[::1]";
    if (protocol !== "https:" && !(protocol === "http:" && loopback)) {
      throw new Error("The alert relay URL must use HTTPS.");
    }
    if (parsed.username || parsed.password || parsed.search || parsed.hash) {
      throw new Error("The stored alert relay URL is not valid.");
    }
    let path = parsed.pathname || "";
    if (path.endsWith("/")) path = path.slice(0, -1);
    return protocol + "//" + parsed.host + path;
  }

  async function relayRequest(base, path, method, headers, body) {
    const response = await fetch(base + path, {
      method: method,
      cache: "no-store",
      credentials: "omit",
      headers: headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    let data = {};
    try {
      data = await response.json();
    } catch (error) {
      data = {};
    }
    if (!response.ok || !data || data.ok !== true) {
      const detail = data && data.error ? String(data.error) : "The relay did not answer with a sealed inbox.";
      throw new Error(detail);
    }
    return data;
  }

  function renderLinkInbox() {
    if (!els.linkInbox) return;
    els.linkInbox.replaceChildren();
    const rows = Array.isArray(state.inbox) ? state.inbox : [];
    rows.forEach((packet) => {
      const item = node("li", "alert-item");
      const head = node("div", "alert-head");
      const kind = String(packet.kind || "alert");
      const level = String(packet.level || kind);
      head.append(node("span", "pill", level.toUpperCase()));
      head.append(node("strong", "", packet.title || (kind === "report_summary" ? "Nightly report summary" : "Sealed packet")));
      item.append(head);
      const body = packet.body || packet.text || packet.summary || "";
      if (body) item.append(node("p", "muted", body));
      item.append(node("span", "muted", formatWhen(packet.created_at || packet.date || "")));
      els.linkInbox.append(item);
    });
  }

  async function pairWithLinkCode(text) {
    const helper = window.OffGridLink;
    if (!helper) {
      setNote("The encrypted link helper did not load. Refresh the page.");
      return false;
    }
    let parsed;
    try {
      parsed = helper.parsePairingText(text);
    } catch (error) {
      setNote(String((error && error.message) || "The link pairing code is not valid."));
      return false;
    }
    const keys = helper.generateKeypair();
    const data = await postJson(ACTION_URL, {
      action: "link_pair",
      qr_text: String(text).trim(),
      phone_public_key: helper.b64encode(keys.publicKey),
      label: "Personal phone",
    });
    if (!data || data.ok !== true) return false;
    const hubPublic = helper.b64decode(data.hub_public_key || parsed.hub);
    const secret = helper.x25519(keys.privateKey, hubPublic);
    const shared = helper.deriveSharedKey(secret, String(data.pair_id || parsed.pair_id));
    const record = {
      v: 1,
      mailbox: String(data.mailbox || ""),
      pull_key: String(data.pull_key || ""),
      shared_key: helper.b64encode(shared),
      relay: String(data.relay || parsed.relay || ""),
      hub_public_key: helper.b64encode(hubPublic),
      pair_id: String(data.pair_id || parsed.pair_id),
      label: String(data.label || "Personal phone"),
      paired_at: new Date().toISOString(),
    };
    writeJson(LINK_KEY, record);
    state.linkPaired = record;
    try {
      const url = new URL(window.location.href);
      url.searchParams.delete("link");
      window.history.replaceState({}, "", url.pathname + (url.search ? url.search : "") + (url.hash || ""));
    } catch (error) {
      /* keep the address if history is unavailable */
    }
    setNote("Encrypted phone link paired. Check the relay inbox for sealed alerts.");
    await refresh();
    return true;
  }

  async function handleLinkParam() {
    let text = "";
    try {
      text = new URLSearchParams(window.location.search || "").get("link") || "";
    } catch (error) {
      text = "";
    }
    if (text) await pairWithLinkCode(text);
  }

  async function checkRelayInbox() {
    const saved = readLinkState();
    if (!saved) {
      setNote("Pair this phone with the encrypted link first. Show the link QR code on the hub computer, or paste the offgrid-link code above.");
      return;
    }
    if (!window.OffGridLink) {
      setNote("The encrypted link helper did not load. Refresh the page.");
      return;
    }
    if (els.linkInboxNote) els.linkInboxNote.textContent = "Checking the sealed relay inbox...";
    try {
      const base = relayBase(saved.relay);
      const pulled = await relayRequest(base, "/v1/relay/pull", "GET", {
        Accept: "application/json",
        "X-OffGrid-Mailbox": String(saved.mailbox),
        "X-OffGrid-Pull": String(saved.pull_key),
      });
      const helper = window.OffGridLink;
      const sharedKey = helper.b64decode(saved.shared_key);
      const aad = helper.utf8("offgrid-relay:" + saved.mailbox);
      const envelopes = Array.isArray(pulled.envelopes) ? pulled.envelopes : [];
      const opened = [];
      const ackIds = [];
      let failed = 0;
      for (const envelope of envelopes) {
        try {
          const raw = helper.openSealed(sharedKey, helper.b64decode(envelope.data), aad);
          const packet = JSON.parse(helper.utf8Decode(raw));
          packet.envelope_id = String(envelope.id || "");
          opened.push(packet);
          ackIds.push(packet.envelope_id);
        } catch (error) {
          failed += 1;
        }
      }
      if (ackIds.length) {
        await relayRequest(base, "/v1/relay/ack", "POST", {
          "Content-Type": "application/json",
          Accept: "application/json",
          "X-OffGrid-Mailbox": String(saved.mailbox),
          "X-OffGrid-Pull": String(saved.pull_key),
        }, { ids: ackIds });
      }
      const existing = readJson(INBOX_KEY, []);
      const openedIds = new Set(opened.map((packet) => packet.envelope_id));
      const previous = Array.isArray(existing) ? existing.filter((packet) => !openedIds.has(packet.envelope_id)) : [];
      state.inbox = opened.concat(previous).slice(0, 20);
      writeJson(INBOX_KEY, state.inbox);
      renderLinkInbox();
      if (els.linkInboxNote) {
        els.linkInboxNote.textContent = opened.length
          ? "Opened " + opened.length + " sealed packet(s) from the relay." + (failed ? " " + failed + " packet(s) could not be opened." : "")
          : failed
            ? "The relay had " + failed + " packet(s) that could not be opened."
            : "No sealed packets are waiting on the relay.";
      }
    } catch (error) {
      if (els.linkInboxNote) {
        els.linkInboxNote.textContent = String((error && error.message) || "The relay inbox could not be reached.");
      }
    }
  }

  function renderLink(linkBox) {
    const info = linkBox && typeof linkBox === "object" ? linkBox : {};
    const device = info.device && typeof info.device === "object" ? info.device : {};
    const local = state.linkPaired || readLinkState();
    const parts = [];
    parts.push(
      info.paired || local
        ? "Linked to " + (device.label || (local && local.label) || "this phone") + "."
        : "No encrypted link pairing yet. Show the link QR code on the hub computer, or paste the offgrid-link code above."
    );
    if (info.path_label) parts.push(String(info.path_label) + ".");
    if (info.message) parts.push(String(info.message));
    if (els.linkStatus) els.linkStatus.textContent = parts.join(" ");

    const tunnel = info.tunnel && typeof info.tunnel === "object" ? info.tunnel : {};
    if (els.linkTunnel) {
      if (tunnel.configured) {
        const routes = Array.isArray(tunnel.phone_allowed_ips) ? tunnel.phone_allowed_ips.join(", ") : "";
        els.linkTunnel.textContent =
          "Encrypted tunnel is set up. Relay endpoint " + String(tunnel.relay_endpoint || "") +
          ". This phone routes only " + routes +
          " through the tunnel. Outbound only, no port forwarding, safe behind Starlink CGNAT.";
      } else {
        els.linkTunnel.textContent =
          "Encrypted tunnel is not set up yet. Set it up on the hub computer, then import the phone config in the WireGuard app.";
      }
    }

    const wan = info.wan && typeof info.wan === "object" ? info.wan : {};
    if (els.linkWan) {
      els.linkWan.textContent = wan.label
        ? "Internet plan: " + String(wan.label) + ". Alerts are tiny sealed packets, video stays on demand, and local traffic never leaves the LAN."
        : "";
    }

    const phone = info.personal_phone && typeof info.personal_phone === "object" ? info.personal_phone : {};
    if (els.linkPolicy) {
      els.linkPolicy.textContent =
        phone.policy || "Your personal phone stays yours. OffGrid never locks the screen or takes over the display.";
    }

    const relay = info.relay && typeof info.relay === "object" ? info.relay : {};
    if (els.linkQueue) {
      const saved = local ? ". This phone holds the link keys; use Check relay inbox for sealed alerts." : "";
      els.linkQueue.textContent = relay.configured
        ? "Relay: " + String(relay.endpoint || "") + ". Sealed packets waiting on the hub: " + String(relay.queued || 0) + saved
        : "No alert relay is set yet. Alerts wait in the local queue." + saved;
    }
  }

  function renderApps(appsBox) {
    els.apps.replaceChildren();
    const apps = Array.isArray(appsBox.apps) ? appsBox.apps : [];
    if (!apps.length) {
      els.apps.append(node("p", "muted", "The checklist is not ready yet. Refresh in a moment."));
      return;
    }
    if (Array.isArray(appsBox.pending) && appsBox.pending.length) {
      const names = appsBox.pending.map((item) => item.name).join(", ");
      els.apps.append(
        node("p", "pending-note", "Queued for the next internet connection: " + names + ".")
      );
    }
    apps.forEach((app) => {
      els.apps.append(buildAppCard(app));
    });
  }

  function buildAppCard(app) {
    const card = node("article", "app-card status-" + String(app.status || "not_started"));
    const head = node("div", "app-head");
    head.append(node("h3", "", app.name || "App"));
    head.append(node("span", "pill status-pill", app.status_label || "Not started"));
    card.append(head);
    card.append(node("p", "muted", app.purpose || ""));
    if (app.config_summary) card.append(node("p", "hint", "First-open setup: " + app.config_summary));

    const actions = node("div", "app-actions");
    const store = app.store && typeof app.store === "object" ? app.store : {};
    const storeUrl = typeof store.url === "string" ? store.url : "";
    const storeLabel = store.label || "Open official store";
    if (storeUrl) {
      const link = node("a", "button-link", storeLabel);
      link.href = storeUrl;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.addEventListener("click", (event) => handleStoreClick(event, app));
      actions.append(link);
    } else if (store.note) {
      card.append(node("p", "hint", store.note));
    }

    const checks = getChecks();
    const activeCheck = checks[app.id] && checks[app.id].attempt_id ? checks[app.id] : null;

    if (app.verified) {
      if (app.config_skipped) {
        card.append(node("p", "hint", "First-open steps are skipped. You can do them later."));
      } else {
        card.append(buildConfigSteps(app));
      }
      card.append(node("p", "muted", app.safety || ""));
      if (app.official && app.official.url) {
        const docs = node("a", "button-link", app.official.label || "Official guide");
        docs.href = app.official.url;
        docs.target = "_blank";
        docs.rel = "noopener noreferrer";
        actions.append(docs);
      }
      card.append(actions);
      return card;
    }

    if (app.deferred_offline) {
      card.append(
        node(
          "p",
          "hint",
          "Needs internet once. It is queued for the next connection. OffGrid has not installed it."
        )
      );
      const resume = node("button", "small", "Internet is back - clear queue");
      resume.type = "button";
      resume.addEventListener("click", () => resumeDeferred(app));
      actions.append(resume);
    } else if (activeCheck) {
      card.append(
        node(
          "p",
          "hint",
          "Open " +
            (app.name || "the app") +
            " on your phone, then come back here and confirm that it opened."
        )
      );
      if (app.android_package) {
        const openApp = node("a", "button-link", "Open " + (app.name || "app"));
        openApp.href = "intent:#Intent;package=" + encodeURIComponent(app.android_package) + ";end";
        actions.append(openApp);
      }
      const yes = node("button", "small", "Yes, it opened");
      yes.type = "button";
      yes.addEventListener("click", () => confirmVerify(app, true));
      const no = node("button", "small secondary", "No, not yet");
      no.type = "button";
      no.addEventListener("click", () => confirmVerify(app, false));
      actions.append(yes, no);
    } else {
      const check = node("button", "small", "Check that it opens");
      check.type = "button";
      check.addEventListener("click", () => beginVerify(app));
      actions.append(check);
      if (app.android_package) {
        const openApp = node("a", "button-link", "Open " + (app.name || "app"));
        openApp.href = "intent:#Intent;package=" + encodeURIComponent(app.android_package) + ";end";
        actions.append(openApp);
      }
    }

    if (!app.deferred_offline && storeUrl) {
      const queue = node("button", "small secondary", "No internet now - queue it");
      queue.type = "button";
      queue.addEventListener("click", () => queueOfflineStore(app));
      actions.append(queue);
    }
    const skip = node("button", "small secondary", "Skip");
    skip.type = "button";
    skip.addEventListener("click", () => {
      setCheck(app.id, null);
      appAction({ action: "skip", app_id: app.id, platform: state.platform });
    });
    actions.append(skip);
    card.append(actions);
    card.append(node("p", "muted", app.install_note || ""));
    if (!app.verified) card.append(node("p", "muted", app.verify_note || ""));
    return card;
  }

  function buildConfigSteps(app) {
    const box = node("div", "config-steps");
    box.append(node("p", "hint", "First-open steps. Tick each one after you do it."));
    const steps = Array.isArray(app.config_steps) ? app.config_steps : [];
    steps.forEach((step) => {
      const row = node("label", "check-row");
      const box2 = document.createElement("input");
      box2.type = "checkbox";
      box2.checked = step.done === true;
      box2.addEventListener("change", () => {
        appAction({
          action: "config_step",
          app_id: app.id,
          step_id: step.id,
          done: box2.checked,
        });
      });
      row.append(box2, node("span", "", step.text || ""));
      box.append(row);
    });
    if (app.config_complete) {
      box.append(node("p", "done-note", "All first-open steps are done."));
    } else {
      const skipConfig = node("button", "small secondary", "Skip first-open steps");
      skipConfig.type = "button";
      skipConfig.addEventListener("click", () => {
        appAction({ action: "skip_config", app_id: app.id, platform: state.platform });
      });
      box.append(skipConfig);
    }
    return box;
  }

  function handleStoreClick(event, app) {
    const store = app.store && typeof app.store === "object" ? app.store : {};
    const url = typeof store.url === "string" ? store.url : "";
    if (!url) {
      event.preventDefault();
      setNote("No official store link is listed for this device.");
      return;
    }
    if (navigator.onLine === false) {
      event.preventDefault();
      queueOfflineStore(app);
      return;
    }
    setNote(
      "Store page opened. Install " +
        (app.name || "the app") +
        " yourself, then come back and tap \"Check that it opens\"."
    );
    fetch(APPS_URL, {
      method: "POST",
      credentials: "same-origin",
      keepalive: true,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        action: "open_store",
        app_id: app.id,
        platform: state.platform,
        online: true,
      }),
    })
      .then(() => refresh())
      .catch(() => {
        /* the store still opens; the next refresh shows the true state */
      });
  }

  async function queueOfflineStore(app) {
    const data = await postJson(
      APPS_URL,
      { action: "open_store", app_id: app.id, platform: state.platform, online: false },
      true
    );
    if (!data) {
      setNote(
        "This phone has no connection to the hub. Connect to the home Wi-Fi once to queue the download."
      );
      return;
    }
    if (data.message) setNote(data.message);
    await refresh();
    if (data.message) setNote(data.message);
  }

  async function resumeDeferred(app) {
    const online = navigator.onLine !== false;
    if (!online) {
      setNote("The phone is still offline. The download stays queued until there is internet once.");
      return;
    }
    const data = await appAction({
      action: "resume",
      app_id: app.id,
      platform: state.platform,
      online: true,
    });
    if (data && data.store_url) {
      setNote(
        "The connection is back. The store link above is ready to open for " +
          (app.name || "the app") +
          ". OffGrid has not marked it installed."
      );
    }
  }

  async function beginVerify(app) {
    if (state.busyApps[app.id]) return;
    state.busyApps[app.id] = true;
    const data = await postJson(APPS_URL, {
      action: "begin_verify",
      app_id: app.id,
      platform: state.platform,
    });
    state.busyApps[app.id] = false;
    if (!data) return;
    if (data.attempt_id) {
      setCheck(app.id, { attempt_id: data.attempt_id, observed: false });
    }
    await refresh();
    if (data.message) setNote(data.message);
  }

  async function confirmVerify(app, confirmed) {
    if (state.busyApps[app.id]) return;
    const checks = getChecks();
    const check = checks[app.id];
    const attemptId = check && check.attempt_id ? check.attempt_id : app.attempt_id || "";
    if (!attemptId) {
      setNote("Start the open check first, then confirm it opened.");
      return;
    }
    state.busyApps[app.id] = true;
    const data = await postJson(APPS_URL, {
      action: "record_open_check",
      app_id: app.id,
      attempt_id: attemptId,
      observed_switch: !!(check && check.observed),
      user_confirmed: confirmed === true,
      platform: state.platform,
    });
    state.busyApps[app.id] = false;
    if (!data) return;
    if (data.verified) setCheck(app.id, null);
    await refresh();
    if (data.message) setNote(data.message);
  }

  async function appAction(payload) {
    const data = await postJson(APPS_URL, payload);
    if (!data) return null;
    await refresh();
    if (data.message) setNote(data.message);
    return data;
  }

  async function companionAction(payload) {
    const data = await postJson(ACTION_URL, payload);
    if (!data) return null;
    if (payload.action === "talk") {
      els.talkReply.textContent = data.reply || "";
    }
    await refresh();
    if (data.message) setNote(data.message);
    return data;
  }

  async function sendTalk(event) {
    event.preventDefault();
    const text = String(els.talkText.value || "").trim();
    if (!text) {
      setNote("Type a message first.");
      return;
    }
    const data = await companionAction({ action: "talk", text: text });
    if (data) els.talkText.value = "";
  }

  function bind() {
    els.refresh.addEventListener("click", () => refresh());
    bindPanic();
    els.modeHome.addEventListener("click", () => {
      companionAction({ action: "mode", value: "home" });
    });
    els.modeLeaving.addEventListener("click", () => {
      companionAction({ action: "mode", value: "leaving" });
    });
    els.reportRefresh.addEventListener("click", () => {
      companionAction({ action: "report", force: true });
    });
    els.talkForm.addEventListener("submit", sendTalk);
    els.fallbackToggle.addEventListener("click", () => {
      const fallback =
        state.snapshot && state.snapshot.fallback ? state.snapshot.fallback : {};
      companionAction({ action: "fallback", enabled: !fallback.enabled });
    });
    if (els.linkHome) {
      els.linkHome.addEventListener("click", () => {
        companionAction({ action: "link_probe", lan_up: true, relay_up: navigator.onLine !== false });
      });
    }
    if (els.linkAway) {
      els.linkAway.addEventListener("click", () => {
        companionAction({ action: "link_probe", lan_up: false, relay_up: navigator.onLine !== false });
      });
    }
    if (els.linkPush) {
      els.linkPush.addEventListener("click", () => {
        companionAction({ action: "relay_push" });
      });
    }
    if (els.linkForm) {
      els.linkForm.addEventListener("submit", async (event) => {
        event.preventDefault();
        const code = String((els.linkCode && els.linkCode.value) || "").trim();
        if (!code) {
          setNote("Paste the offgrid-link pairing code first.");
          return;
        }
        const paired = await pairWithLinkCode(code);
        if (paired && els.linkCode) els.linkCode.value = "";
      });
    }
    if (els.linkInboxRefresh) {
      els.linkInboxRefresh.addEventListener("click", () => {
        checkRelayInbox();
      });
    }
    window.addEventListener("online", () => refresh());
    window.addEventListener("offline", () => {
      show(els.offline, true);
      setNote("This phone is offline. Showing the last saved copy. Actions wait until the local network is back.");
    });
    window.addEventListener("pagehide", markChecksObserved);
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "hidden") {
        markChecksObserved();
      } else {
        render();
        refresh();
      }
    });
    if ("serviceWorker" in navigator) {
      window.addEventListener("load", () => {
        navigator.serviceWorker.register("../service-worker.js", { scope: "../" }).catch(() => {
          /* offline shell is optional; the page still works on the LAN */
        });
      });
    }
  }

  async function start() {
    state.linkPaired = readLinkState();
    const savedInbox = readJson(INBOX_KEY, []);
    state.inbox = Array.isArray(savedInbox) ? savedInbox : [];
    bind();
    await refresh();
    const params = new URLSearchParams(window.location.search || "");
    if (params.get("paired") === "1" && state.snapshot) {
      setNote("Paired. Keep this page on your Home Screen for one-tap access.");
    }
    await handleLinkParam();
    renderLinkInbox();
  }

  start().catch(() => {
    show(els.offline, true);
    setNote("The companion could not load. Refresh once you are on the home Wi-Fi.");
  });
})();
