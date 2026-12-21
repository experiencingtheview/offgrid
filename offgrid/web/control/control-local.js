/* OffGrid Command Center: loopback local-model endpoint UI. */
"use strict";

  /* ---------------------------------------------------------------- */
  /* Loopback local-model endpoint                                    */
  /* ---------------------------------------------------------------- */

  const localEndpointCheckParts = (data) => {
    const info = data && typeof data === "object" ? data : {};
    const parts = [];
    if (info.message) parts.push(String(info.message));
    if (info.reachable) {
      if (info.model_checked) {
        parts.push(info.model_found ? "Model listed: " + String(info.model) : "Model not listed: " + String(info.model));
      }
      if (Number(info.model_count) > 0) parts.push(String(info.model_count) + " model(s) listed");
      const suggestions = Array.isArray(info.suggestions) ? info.suggestions.map(String).filter(Boolean).slice(0, 5) : [];
      if (info.model_checked && info.model_found === false && suggestions.length) {
        parts.push("Close matches: " + suggestions.join(", "));
      }
    } else if (info.error) {
      parts.push(String(info.error));
    }
    return parts.filter(Boolean);
  };

  let localEndpointCheckToken = 0;
  let localEndpointCheckRun = 0;

  const clearLocalEndpointCheckState = (noteText) => {
    localEndpointCheckToken += 1;
    state.localEndpointCheck = null;
    setText("local-endpoint-check-note", noteText || "");
    const useButton = byId("local-endpoint-use");
    if (useButton) useButton.hidden = true;
    const toggle = byId("local-endpoint-models-toggle");
    if (toggle) {
      toggle.hidden = true;
      toggle.setAttribute("aria-expanded", "false");
      toggle.textContent = "Show models";
    }
    const box = byId("local-endpoint-models");
    if (box) {
      clearNode(box);
      box.hidden = true;
    }
  };

  const chooseLocalEndpointModel = (name) => {
    const model = String(name || "").trim();
    if (!model) return;
    const input = byId("local-endpoint-model");
    if (input) input.value = model;
    clearLocalEndpointCheckState("Selected model name: " + model + ". Check endpoint again before you use it.");
    setError("local-endpoint-error", "");
  };

  const renderLocalEndpointCheck = () => {
    const check = state.localEndpointCheck;
    if (!check || !check.data) {
      clearLocalEndpointCheckState("");
      return;
    }
    const data = check.data;
    const parts = localEndpointCheckParts(data);
    const stamp = data.checked_at || check.at || "";
    if (stamp) parts.push("Last checked: " + formatTime(stamp));
    setText("local-endpoint-check-note", parts.join(" · "));
    const models = Array.isArray(data.models)
      ? data.models.map((item) => String(item || "").trim()).filter(Boolean)
      : [];
    const canUse = Boolean(data.reachable && data.model_checked && data.model_found === true);
    const useButton = byId("local-endpoint-use");
    if (useButton) useButton.hidden = !canUse;
    const toggle = byId("local-endpoint-models-toggle");
    const hasModels = Boolean(data.reachable && models.length);
    if (toggle) {
      toggle.hidden = !hasModels;
      toggle.textContent = check.modelsOpen ? "Hide models" : "Show models";
      toggle.setAttribute("aria-expanded", check.modelsOpen && hasModels ? "true" : "false");
    }
    const box = byId("local-endpoint-models");
    const open = Boolean(hasModels && check.modelsOpen);
    if (box) {
      clearNode(box);
      if (open) {
        models.slice(0, 50).forEach((name) => {
          box.appendChild(make("button", {
            type: "button",
            className: "button small secondary",
            text: name,
            title: "Choose model " + name,
            on: { click: () => chooseLocalEndpointModel(name) }
          }));
        });
      }
      box.hidden = !open;
    }
  };

  const toggleLocalEndpointModels = () => {
    const check = state.localEndpointCheck;
    if (!check || !check.data) return;
    check.modelsOpen = !check.modelsOpen;
    renderLocalEndpointCheck();
  };

  const useLocalEndpoint = () => {
    const check = state.localEndpointCheck;
    const data = check && check.data && typeof check.data === "object" ? check.data : null;
    if (!data || !data.reachable || !data.model_checked || data.model_found !== true) {
      setError("local-endpoint-error", "Check the endpoint and confirm the model name first.");
      return;
    }
    const urlInput = byId("local-endpoint-url");
    if (urlInput) urlInput.value = String(data.endpoint_safe || urlInput.value || "");
    const modelInput = byId("local-endpoint-model");
    if (modelInput) modelInput.value = String(data.model || modelInput.value || "");
    const enabled = byId("local-endpoint-enabled");
    if (enabled) enabled.checked = true;
    syncPeerControls();
    setError("local-endpoint-error", "");
    setText("local-endpoint-status", "Endpoint selected. Save loopback endpoint settings to turn it on.");
    toast("Endpoint selected. Save loopback endpoint settings to turn it on.");
  };

  const saveLocalEndpointSettings = async (event) => {
    event.preventDefault();
    setError("local-endpoint-error", "");
    const enabled = Boolean(byId("local-endpoint-enabled") && byId("local-endpoint-enabled").checked);
    const url = byId("local-endpoint-url") ? byId("local-endpoint-url").value.trim() : "";
    const model = byId("local-endpoint-model") ? byId("local-endpoint-model").value.trim() : "";
    const form = byId("local-endpoint-form");
    const submit = form ? form.querySelector("button[type=submit]") : null;
    setBusy(submit, true, "Saving…", "Save loopback endpoint settings");
    try {
      const body = enabled
        ? {
            local_endpoint_enabled: true,
            local_endpoint_url: url,
            local_endpoint_model: model
          }
        : { local_endpoint_enabled: false };
      const data = await request("/api/model/peer-settings", {
        method: "POST",
        body,
        timeout: 30000
      });
      renderPeers(data);
      toast("Loopback endpoint settings saved.");
    } catch (error) {
      setError("local-endpoint-error", friendlyApiError(error, "The loopback endpoint settings could not be saved."));
    } finally {
      setBusy(submit, false, "Saving…", "Save loopback endpoint settings");
    }
  };

  const checkLocalEndpoint = async () => {
    setError("local-endpoint-error", "");
    clearLocalEndpointCheckState("");
    const requestToken = localEndpointCheckToken;
    const runId = ++localEndpointCheckRun;
    const url = byId("local-endpoint-url") ? byId("local-endpoint-url").value.trim() : "";
    const model = byId("local-endpoint-model") ? byId("local-endpoint-model").value.trim() : "";
    const inputsMatch = () => {
      const currentUrl = byId("local-endpoint-url") ? byId("local-endpoint-url").value.trim() : "";
      const currentModel = byId("local-endpoint-model") ? byId("local-endpoint-model").value.trim() : "";
      return currentUrl === url && currentModel === model;
    };
    const button = byId("local-endpoint-check");
    setBusy(button, true, "Checking…", "Check endpoint");
    try {
      const data = await request("/api/model/local-endpoint/check", {
        method: "POST",
        body: { local_endpoint_url: url, local_endpoint_model: model },
        timeout: 30000
      });
      if (requestToken !== localEndpointCheckToken || !inputsMatch()) return;
      state.localEndpointCheck = {
        data: data && typeof data === "object" ? data : {},
        at: new Date().toISOString(),
        modelsOpen: false
      };
      renderLocalEndpointCheck();
    } catch (error) {
      if (requestToken !== localEndpointCheckToken || !inputsMatch()) return;
      setError("local-endpoint-error", friendlyApiError(error, "The loopback endpoint could not be checked."));
    } finally {
      if (runId === localEndpointCheckRun) {
        setBusy(button, false, "Checking…", "Check endpoint");
      }
    }
  };

  const bindLocalEndpoint = () => {
    const localEndpointForm = byId("local-endpoint-form");
    if (localEndpointForm) localEndpointForm.addEventListener("submit", saveLocalEndpointSettings);
    const localEndpointEnabled = byId("local-endpoint-enabled");
    if (localEndpointEnabled) localEndpointEnabled.addEventListener("change", syncPeerControls);
    const localEndpointCheck = byId("local-endpoint-check");
    if (localEndpointCheck) localEndpointCheck.addEventListener("click", checkLocalEndpoint);
    const localEndpointUse = byId("local-endpoint-use");
    if (localEndpointUse) localEndpointUse.addEventListener("click", useLocalEndpoint);
    const localEndpointModelsToggle = byId("local-endpoint-models-toggle");
    if (localEndpointModelsToggle) localEndpointModelsToggle.addEventListener("click", toggleLocalEndpointModels);
    const clearLocalEndpointCheck = () => clearLocalEndpointCheckState("");
    const localEndpointUrl = byId("local-endpoint-url");
    if (localEndpointUrl) localEndpointUrl.addEventListener("input", clearLocalEndpointCheck);
    const localEndpointModel = byId("local-endpoint-model");
    if (localEndpointModel) localEndpointModel.addEventListener("input", clearLocalEndpointCheck);
    const localEndpointCopies = [
      ["local-endpoint-copy-unix", "local-endpoint-setup-unix", "Linux or macOS server command copied."],
      ["local-endpoint-copy-windows", "local-endpoint-setup-windows", "Windows PowerShell server command copied."],
      ["local-endpoint-copy-pull", "local-endpoint-setup-pull", "Pull command copied."]
    ];
    localEndpointCopies.forEach(([buttonId, boxId, successNote]) => {
      const button = byId(buttonId);
      if (!button) return;
      button.addEventListener("click", () => {
        const box = byId(boxId);
        const text = box ? String(box.textContent || "").trim() : "";
        copyPlainText(text, "local-endpoint-copy-note", successNote);
      });
    });
  };
