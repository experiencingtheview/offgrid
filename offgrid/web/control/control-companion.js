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

const bindCompanion = () => {
  const button = byId("companion-pair-button");
  if (button) button.addEventListener("click", () => pairPhoneCompanion());
};
