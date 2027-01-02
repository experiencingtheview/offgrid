/* OffGrid Command Center: guided first-sensor setup and phone companion pairing. */
"use strict";

const guidedState = {
  snapshot: null,
  busy: false
};

const setGuidedBody = (lines) => {
  const list = byId("guided-body");
  if (!list) return;
  clearNode(list);
  (Array.isArray(lines) ? lines : []).forEach((line) => {
    list.appendChild(make("li", { text: String(line || "") }));
  });
};

const clearGuidedError = () => setError("guided-error", "");

const renderGuidedSetup = (data) => {
  if (!data || typeof data !== "object") return;
  guidedState.snapshot = data;
  const quick = data.depth === "quick";
  setText(
    "guided-progress",
    "Step " + String(data.step_index || 1) + " of " + String(data.step_count || 1) +
      " - " + (quick ? "Quick steps" : "Guided steps") +
      " - Works on this computer without internet"
  );
  setText("guided-title", data.title || "");
  setGuidedBody(data.body);
  setText("guided-detail", data.detail || "");
  const detail = byId("guided-detail");
  if (detail) detail.hidden = !data.detail;

  const controls = byId("guided-controls");
  if (controls) {
    clearNode(controls);
    (Array.isArray(data.controls) ? data.controls : []).forEach((control) => {
      controls.appendChild(
        make("button", {
          type: "button",
          className: "button small secondary",
          text: control.label || control.action,
          on: { click: () => runGuidedAction({ action: control.action }) }
        })
      );
    });
    controls.hidden = !(Array.isArray(data.controls) && data.controls.length);
  }

  const choices = byId("guided-choices");
  if (choices) {
    clearNode(choices);
    (Array.isArray(data.choices) ? data.choices : []).forEach((choice) => {
      choices.appendChild(
        make("button", {
          type: "button",
          className: "button primary",
          text: choice.label || choice.value,
          title: choice.note || "",
          on: { click: () => runGuidedAction({ action: "source", source: choice.value }) }
        })
      );
    });
    choices.hidden = !(Array.isArray(data.choices) && data.choices.length);
  }

  const connectForm = byId("guided-connect-form");
  if (connectForm) connectForm.hidden = data.step !== "connect";
  if (data.step === "connect" && Array.isArray(data.fields)) {
    const fields = data.fields;
    const urlField = fields.find((item) => item && item.name === "url");
    const urlInput = byId("guided-url");
    if (urlField && urlInput && urlField.value && !urlInput.value) {
      urlInput.value = String(urlField.value);
    }
  }

  const entities = byId("guided-entities");
  if (entities) {
    clearNode(entities);
    if (data.step === "pick" && Array.isArray(data.entities)) {
      data.entities.forEach((item) => {
        const unit = item.unit ? " (" + item.unit + ")" : "";
        entities.appendChild(
          make("button", {
            type: "button",
            className: "button small secondary",
            text: String(item.name || item.entity_id || "Sensor") + unit,
            on: {
              click: () => runGuidedAction({ action: "pick", entity_id: item.entity_id })
            }
          })
        );
      });
    }
    entities.hidden = data.step !== "pick";
  }

  const pairButton = byId("guided-pair");
  if (pairButton) pairButton.hidden = data.step !== "pair";
  const verifyButton = byId("guided-verify");
  if (verifyButton) verifyButton.hidden = data.step !== "verify";

  const reading = data.reading && typeof data.reading === "object" ? data.reading : {};
  if (reading.value || reading.ok === false) {
    if (reading.ok) {
      const unit = reading.unit ? " " + reading.unit : "";
      setText("guided-reading", "Reading works: " + String(reading.value || "") + unit);
    } else {
      setText("guided-reading", "Reading failed: " + String(reading.detail || "no answer"));
    }
  } else {
    setText("guided-reading", "");
  }
  setText("guided-note", data.note || "");
};

const runGuidedAction = async (payload) => {
  if (guidedState.busy) return;
  guidedState.busy = true;
  clearGuidedError();
  try {
    const data = await request("/api/guided-setup", { method: "POST", body: payload });
    if (payload.action === "connect") {
      const tokenInput = byId("guided-token");
      if (tokenInput) tokenInput.value = "";
    }
    renderGuidedSetup(data);
  } catch (error) {
    setError("guided-error", friendlyApiError(error, "The guided setup could not continue."));
  } finally {
    guidedState.busy = false;
  }
};

const loadGuidedSetup = async () => {
  clearGuidedError();
  try {
    const data = await request("/api/guided-setup");
    renderGuidedSetup(data);
  } catch (error) {
    setError("guided-error", friendlyApiError(error, "The guided setup could not load."));
  }
};

const bindGuidedSetup = () => {
  const refresh = byId("guided-refresh");
  if (refresh) refresh.addEventListener("click", () => loadGuidedSetup());
  const connectForm = byId("guided-connect-form");
  if (connectForm) {
    connectForm.addEventListener("submit", (event) => {
      event.preventDefault();
      const urlInput = byId("guided-url");
      const tokenInput = byId("guided-token");
      runGuidedAction({
        action: "connect",
        url: urlInput ? urlInput.value : "",
        token: tokenInput ? tokenInput.value : ""
      });
    });
  }
  const pairButton = byId("guided-pair");
  if (pairButton) pairButton.addEventListener("click", () => runGuidedAction({ action: "pair" }));
  const verifyButton = byId("guided-verify");
  if (verifyButton) verifyButton.addEventListener("click", () => runGuidedAction({ action: "verify" }));
  loadGuidedSetup();
};

const renderCompanionPairing = (data) => {
  const result = byId("companion-pair-result");
  if (result) result.hidden = false;
  const qrBox = byId("companion-pair-qr");
  if (qrBox) {
    clearNode(qrBox);
    try {
      const doc = new DOMParser().parseFromString(String(data.qr_svg || ""), "image/svg+xml");
      const root = doc && doc.documentElement;
      if (root && String(root.nodeName || "").toLowerCase() === "svg") {
        qrBox.appendChild(document.importNode(root, true));
      }
    } catch (error) {
      clearNode(qrBox);
    }
  }
  setText("companion-pair-url", data.url || "");
  const minutes = Math.max(1, Math.floor(Number(data.expires_in || 0) / 60));
  setText(
    "companion-pair-expiry",
    "This one-time code expires in about " + minutes + " minutes. The phone must be on the same local Wi-Fi or Ethernet network."
  );
  setText("companion-pair-test", data.pairing_test || "");
  setText("companion-status-line", data.companion_url ? "Companion page: " + data.companion_url : "");
  setText("companion-note", data.privacy || "");
};

const pairPhoneCompanion = async () => {
  const button = byId("companion-pair-button");
  setError("companion-error", "");
  if (button) setBusy(button, true, "Making code...", "Show companion QR code");
  try {
    const data = await request("/api/companion/pair", { method: "POST", body: {} });
    renderCompanionPairing(data);
  } catch (error) {
    setError(
      "companion-error",
      friendlyApiError(error, "The phone companion pairing could not start.")
    );
  } finally {
    if (button) setBusy(button, false, "Making code...", "Show companion QR code");
  }
};

const companionLinkState = {
  snapshot: null,
  audit: null,
  busy: false
};

const showCompanionQr = (boxId, svg) => {
  const box = byId(boxId);
  if (!box) return;
  clearNode(box);
  try {
    const doc = new DOMParser().parseFromString(String(svg || ""), "image/svg+xml");
    const root = doc && doc.documentElement;
    if (root && String(root.nodeName || "").toLowerCase() === "svg") {
      box.appendChild(document.importNode(root, true));
    }
  } catch (error) {
    clearNode(box);
  }
};

const renderCompanionLink = (data) => {
  const payload = data && typeof data === "object" ? data : {};
  const link = payload.link && typeof payload.link === "object" ? payload.link : payload;
  const audit = payload.packet_audit && typeof payload.packet_audit === "object" ? payload.packet_audit : companionLinkState.audit;
  companionLinkState.snapshot = link;
  companionLinkState.audit = audit;

  const tunnel = link.tunnel && typeof link.tunnel === "object" ? link.tunnel : {};
  const relay = link.relay && typeof link.relay === "object" ? link.relay : {};
  const wan = link.wan && typeof link.wan === "object" ? link.wan : {};
  const device = link.device && typeof link.device === "object" ? link.device : {};
  const parts = [];
  parts.push(link.paired ? "Paired with " + String(device.label || "personal phone") + " (sealed packets only)." : "No encrypted link paired yet.");
  parts.push("Path: " + String(link.path_label || "Not checked") + ".");
  if (link.message) parts.push(String(link.message));
  setText("companion-link-status", parts.join(" "));

  if (tunnel.configured) {
    const routes = Array.isArray(tunnel.phone_allowed_ips) ? tunnel.phone_allowed_ips.join(", ") : "";
    setText(
      "companion-link-tunnel",
      "Tunnel ready: relay " + String(tunnel.relay_endpoint || "") + ", phone routes only " + routes +
        ". Outbound only, no port forwarding, Starlink CGNAT safe. Hub config has no listen port and keepalive " +
        String(tunnel.persistent_keepalive || 25) + " seconds."
    );
  } else {
    setText("companion-link-tunnel", "No tunnel yet. Enter a public relay endpoint and set up the secure tunnel.");
  }

  if (audit && Array.isArray(audit.rows)) {
    const rows = audit.rows.map((row) => {
      const item = row && typeof row === "object" ? row : {};
      return String(item.kind || "packet") + " " + String(item.bytes || 0) +
        (item.relayed ? "/" + String(item.limit || 0) + " B" : " B (not relayed)");
    });
    setText(
      "companion-link-audit",
      "Packet-size audit: " + (audit.ok ? "pass" : "check") + " - " + rows.join("; ") + "."
    );
  } else {
    setText("companion-link-audit", "");
  }

  setText(
    "companion-link-note",
    payload.message || link.note || (relay.configured ? "Alert relay: " + String(relay.endpoint || "") + ", sealed packets waiting: " + String(relay.queued || 0) + "." : "No alert relay URL is set yet.")
  );

  const modeSelect = byId("companion-link-wan-mode");
  if (modeSelect && wan.mode && (wan.mode === "unlimited" || wan.mode === "metered")) {
    modeSelect.value = wan.mode;
  }
};

const loadCompanionLink = async () => {
  setError("companion-link-error", "");
  try {
    const data = await request("/api/companion/link");
    renderCompanionLink(data);
  } catch (error) {
    setError("companion-link-error", friendlyApiError(error, "The secure link state could not load."));
  }
};

const runCompanionLinkAction = async (payload, button, busyLabel, idleLabel) => {
  if (companionLinkState.busy) return;
  companionLinkState.busy = true;
  setError("companion-link-error", "");
  if (button) setBusy(button, true, busyLabel, idleLabel);
  try {
    const data = await request("/api/companion/link", { method: "POST", body: payload });
    if (payload.action === "configure_tunnel" && data && data.phone_qr_svg) {
      showCompanionQr("companion-link-config-qr", data.phone_qr_svg);
      const box = byId("companion-link-config-result");
      if (box) box.hidden = false;
    }
    if (payload.action === "link_pairing" && data && data.qr_svg) {
      showCompanionQr("companion-link-pair-qr", data.qr_svg);
      setText("companion-link-pair-text", data.qr_text || "");
      const box = byId("companion-link-pair-result");
      if (box) box.hidden = false;
    }
    renderCompanionLink(data);
  } catch (error) {
    setError("companion-link-error", friendlyApiError(error, "The secure link action failed."));
  } finally {
    companionLinkState.busy = false;
    if (button) setBusy(button, false, busyLabel, idleLabel);
  }
};

const bindCompanionLink = () => {
  const setup = byId("companion-link-setup");
  if (setup) {
    setup.addEventListener("click", () => {
      const relayInput = byId("companion-link-relay");
      const lanInput = byId("companion-link-lan");
      const urlInput = byId("companion-link-relay-url");
      runCompanionLinkAction(
        {
          action: "configure_tunnel",
          relay: relayInput ? relayInput.value : "",
          lan_cidrs: lanInput ? lanInput.value : "",
          relay_url: urlInput ? urlInput.value : ""
        },
        setup,
        "Saving...",
        "Set up secure tunnel"
      );
    });
  }
  const pair = byId("companion-link-pair");
  if (pair) {
    pair.addEventListener("click", () => {
      const urlInput = byId("companion-link-relay-url");
      const payload = { action: "link_pairing" };
      if (urlInput && urlInput.value) payload.relay_url = urlInput.value;
      runCompanionLinkAction(payload, pair, "Making code...", "Show link QR code");
    });
  }
  const push = byId("companion-link-push");
  if (push) {
    push.addEventListener("click", () => {
      runCompanionLinkAction({ action: "relay_push" }, push, "Sending...", "Send queued packets");
    });
  }
  const refresh = byId("companion-link-refresh");
  if (refresh) refresh.addEventListener("click", () => loadCompanionLink());
  const modeSelect = byId("companion-link-wan-mode");
  if (modeSelect) {
    modeSelect.addEventListener("change", () => {
      runCompanionLinkAction({ action: "wan_mode", mode: modeSelect.value }, null, "", "");
    });
  }
  loadCompanionLink();
};

const panicState = {
  snapshot: null,
  busy: false
};

const renderPanic = (data) => {
  const info = data && typeof data === "object" ? data : {};
  panicState.snapshot = info;
  const status = String(info.status || "unavailable");
  setText("panic-status", String(info.status_label || status));
  const trigger = byId("panic-trigger");
  if (trigger) trigger.disabled = status === "active" || status === "test";
  const stop = byId("panic-stop-test");
  if (stop) stop.hidden = status !== "test";
  const who = info.who_alerted && typeof info.who_alerted === "object" ? info.who_alerted : {};
  const whoList = byId("panic-who");
  if (whoList) {
    clearNode(whoList);
    const lines = Array.isArray(who.lines) ? who.lines : [];
    lines.forEach((line) => whoList.appendChild(make("li", { text: String(line) })));
    if (!lines.length) {
      whoList.appendChild(make("li", { text: "Open panic setup in Studio Home to add contacts." }));
    }
  }
  const volunteersList = byId("panic-volunteers");
  if (volunteersList) {
    clearNode(volunteersList);
    const lines = Array.isArray(who.volunteer_lines) ? who.volunteer_lines : [];
    lines.forEach((line) => volunteersList.appendChild(make("li", { text: String(line) })));
    if (!lines.length) {
      volunteersList.appendChild(make("li", { text: "No opt-in volunteers in the Neighbor Skill Map." }));
    }
  }
  setText(
    "panic-emergency",
    info.emergency_note || who.emergency_note || "OffGrid does not call emergency services automatically."
  );
  const select = byId("panic-profile");
  if (select) {
    clearNode(select);
    const profiles = Array.isArray(info.profiles) ? info.profiles : [];
    profiles.forEach((item) => {
      const option = make("option", {
        value: item.id,
        text: String(item.name || item.id) + " (" + (Array.isArray(item.actions) ? item.actions.map((a) => a.kind).join(", ") : "") + ")"
      });
      if (item.id === info.default_profile) option.selected = true;
      select.appendChild(option);
    });
  }
  const auditList = byId("panic-audit");
  if (auditList) {
    clearNode(auditList);
    const entries = Array.isArray(info.audit) ? info.audit.slice(0, 8) : [];
    entries.forEach((entry) => {
      const item = entry && typeof entry === "object" ? entry : {};
      auditList.appendChild(
        make("li", {
          text: String(item.at || "") + " - " + String(item.event || "") +
            (item.test ? " [test]" : "") + ": " + String(item.detail || "")
        })
      );
    });
    if (!entries.length) auditList.appendChild(make("li", { text: "No panic events yet." }));
  }
};

const loadPanic = async () => {
  setError("panic-error", "");
  try {
    const data = await request("/api/panic");
    renderPanic(data);
  } catch (error) {
    setError("panic-error", friendlyApiError(error, "The panic system is not available."));
  }
};

const runPanicAction = async (payload) => {
  if (panicState.busy) return null;
  panicState.busy = true;
  setError("panic-error", "");
  try {
    const data = await request("/api/panic", { method: "POST", body: payload });
    setText("panic-message", (data && data.message) || "");
    if (payload.action === "cancel") {
      const input = byId("panic-cancel-passphrase");
      if (input) input.value = "";
    }
    await loadPanic();
    return data || {};
  } catch (error) {
    setError("panic-error", friendlyApiError(error, "The panic action failed."));
    return null;
  } finally {
    panicState.busy = false;
  }
};

const bindPanic = () => {
  const trigger = byId("panic-trigger");
  if (trigger) {
    trigger.addEventListener("click", () => {
      const longPress = Boolean(byId("panic-long-press") && byId("panic-long-press").checked);
      runPanicAction({ action: "trigger", source: "hub_button", tier: "hub", long_press: longPress });
    });
  }
  const testButton = byId("panic-test");
  if (testButton) testButton.addEventListener("click", () => runPanicAction({ action: "test", tier: "hub" }));
  const stopButton = byId("panic-stop-test");
  if (stopButton) stopButton.addEventListener("click", () => runPanicAction({ action: "stop_test" }));
  const imOk = byId("panic-im-ok");
  if (imOk) imOk.addEventListener("click", () => runPanicAction({ action: "im_ok" }));
  const form = byId("panic-cancel-form");
  if (form) {
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const input = byId("panic-cancel-passphrase");
      const value = String((input && input.value) || "");
      if (!value) {
        setError("panic-error", "Enter the cancel passphrase first.");
        return;
      }
      runPanicAction({ action: "cancel", passphrase: value });
    });
  }
  const useProfile = byId("panic-profile-use");
  if (useProfile) {
    useProfile.addEventListener("click", () => {
      const select = byId("panic-profile");
      if (select && select.value) {
        runPanicAction({ action: "set_default_profile", profile_id: select.value });
      }
    });
  }
  const profileSelect = byId("panic-profile");
  if (profileSelect) {
    profileSelect.addEventListener("change", async () => {
      const profileId = String(profileSelect.value || "");
      if (!profileId) return;
      try {
        const data = await request("/api/panic", {
          method: "POST",
          body: { action: "who_alerted", profile_id: profileId }
        });
        const who = data && typeof data === "object" ? data : {};
        const whoList = byId("panic-who");
        if (whoList) {
          clearNode(whoList);
          const lines = Array.isArray(who.lines) ? who.lines : [];
          lines.forEach((line) => whoList.appendChild(make("li", { text: String(line) })));
          if (!lines.length) {
            whoList.appendChild(make("li", { text: "Open panic setup in Studio Home to add contacts." }));
          }
        }
        const volunteersList = byId("panic-volunteers");
        if (volunteersList) {
          clearNode(volunteersList);
          const lines = Array.isArray(who.volunteer_lines) ? who.volunteer_lines : [];
          lines.forEach((line) => volunteersList.appendChild(make("li", { text: String(line) })));
          if (!lines.length) {
            volunteersList.appendChild(make("li", { text: "No opt-in volunteers in the Neighbor Skill Map." }));
          }
        }
        const emergency = byId("panic-emergency");
        if (emergency) {
          setText("panic-emergency", who.emergency_note || "OffGrid does not call emergency services automatically.");
        }
      } catch (error) {
        // Keep the last rendered list if the refresh fails.
      }
    });
  }
  const refresh = byId("panic-refresh");
  if (refresh) refresh.addEventListener("click", () => loadPanic());
  loadPanic();
};

const bindCompanion = () => {
  const button = byId("companion-pair-button");
  if (button) button.addEventListener("click", () => pairPhoneCompanion());
  bindCompanionLink();
  bindPanic();
};
