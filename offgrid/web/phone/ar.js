/* OffGrid AR Field: camera HUD plus full read-only component diagnostics. */
(() => {
  "use strict";

  const API = "/phone/api/ar";
  const MAX_LABELS = 8;
  const $ = (id) => document.getElementById(id);
  const video = $("ar-video");
  const photo = $("ar-photo");
  const empty = $("ar-empty");
  const labels = $("ar-labels");
  const count = $("ar-count");
  const health = $("ar-health");
  const network = $("ar-network");
  const message = $("ar-message");
  const mode = $("ar-mode");
  const cameraButton = $("ar-camera");
  const secureButton = $("ar-secure");
  const fileInput = $("ar-file");
  const refresh = $("ar-refresh");
  const allButton = $("ar-list");
  const dialog = $("ar-dialog");
  const dialogTitle = $("ar-dialog-title");
  const dialogKicker = $("ar-dialog-kicker");
  const dialogSubtitle = $("ar-dialog-subtitle");
  const dialogBody = $("ar-dialog-body");
  const dialogClose = $("ar-dialog-close");
  const dialogRefresh = $("ar-dialog-refresh");
  const dialogUpdated = $("ar-dialog-updated");

  const state = {
    data: null,
    stream: null,
    photoUrl: "",
    selectedId: "",
    listMode: false,
    loading: false,
  };

  const node = (tag, className, text) => {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text != null) element.textContent = String(text);
    return element;
  };

  const setMessage = (value) => {
    if (message) message.textContent = value || "";
  };

  const componentById = (id) => {
    const components = state.data && Array.isArray(state.data.components) ? state.data.components : [];
    return components.find((item) => item.id === id) || null;
  };

  const showPairing = () => {
    state.data = null;
    if (labels) labels.replaceChildren();
    if (network) network.textContent = "Not paired";
    setMessage("This phone is not paired. Return Home and scan a fresh code from Studio.");
    if (count) count.textContent = "Not paired";
    if (health) {
      health.textContent = "pairing";
      health.className = "ar-health warning";
    }
  };

  const renderLabels = () => {
    if (!labels) return;
    labels.replaceChildren();
    const components = state.data && Array.isArray(state.data.components) ? state.data.components : [];
    components.slice(0, MAX_LABELS).forEach((component, index) => {
      const slot = index;
      const button = node("button", "ar-label status-" + (component.status || "ok"));
      button.type = "button";
      button.dataset.slot = String(slot);
      button.dataset.side =
        slot === 0 || slot === 4 ? "center" : slot >= 5 ? "left" : "right";
      button.setAttribute(
        "aria-label",
        `${component.name || "Component"}: ${component.summary || "open diagnostics"}`
      );
      button.appendChild(node("span", "dot"));
      button.appendChild(node("strong", "", component.name || "Component"));
      button.appendChild(node("small", "", component.subtitle || component.summary || ""));
      button.addEventListener("click", () => openDiagnostic(component));
      labels.appendChild(button);
    });
    if (components.length > MAX_LABELS) {
      setMessage(
        `${components.length} components found; ${MAX_LABELS} shown in the HUD overlay. Use All for the full list.`
      );
    } else if (state.data && state.data.message) {
      setMessage(state.data.message);
    }
  };

  const render = () => {
    const data = state.data;
    if (!data) return;
    const summary = data.summary || {};
    if (count) count.textContent = `${summary.components || 0} components`;
    if (health) {
      const errors = Number(summary.errors || 0);
      const warnings = Number(summary.warnings || 0);
      if (errors) {
        health.textContent = `${errors} error${errors === 1 ? "" : "s"}`;
        health.className = "ar-health error";
      } else if (warnings) {
        health.textContent = `${warnings} warning${warnings === 1 ? "" : "s"}`;
        health.className = "ar-health warning";
      } else {
        health.textContent = "all nominal";
        health.className = "ar-health ok";
      }
    }
    if (network) {
      network.textContent = data.phone && data.phone.address
        ? `${data.phone.address} · local network`
        : "Local components";
    }
    renderLabels();
  };

  const load = async () => {
    if (state.loading) return;
    state.loading = true;
    if (refresh) refresh.disabled = true;
    if (dialogRefresh) dialogRefresh.disabled = true;
    try {
      const response = await fetch(API, {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (response.status === 401) {
        showPairing();
        return;
      }
      if (!response.ok) {
        let text = "AR diagnostics are unavailable.";
        try {
          const body = await response.json();
          text = (body && body.error && body.error.message) || text;
        } catch (error) {
          // Keep the generic message when the response is not JSON.
        }
        throw new Error(text);
      }
      state.data = await response.json();
      render();
      const selected = componentById(state.selectedId);
      if (selected && dialog && dialog.open) {
        renderDiagnostic(selected);
      }
    } catch (error) {
      setMessage(error && error.message ? error.message : "Could not reach OffGrid Studio.");
    } finally {
      state.loading = false;
      if (refresh) refresh.disabled = false;
      if (dialogRefresh) dialogRefresh.disabled = false;
    }
  };

  const addSection = (title) => {
    const section = node("section", "diag-section");
    section.appendChild(node("h2", "", title));
    dialogBody.appendChild(section);
    return section;
  };

  const addKeyValues = (section, rows) => {
    const list = node("dl", "diag-kv");
    rows.forEach(([label, value]) => {
      if (value == null || value === "") return;
      const row = node("div");
      row.appendChild(node("dt", "", label));
      row.appendChild(node("dd", "", value));
      list.appendChild(row);
    });
    section.appendChild(list);
  };

  const renderPart = (part) => {
    const row = node("div", "diag-part status-" + (part.status || "ok"));
    const name = node("div", "diag-part-name");
    name.appendChild(node("strong", "", part.label || part.name || "Part"));
    const details = [part.kind, part.access, part.range ? "range " + part.range : ""]
      .filter(Boolean)
      .join(" · ");
    name.appendChild(node("small", "", details || "part"));
    row.appendChild(name);

    const value = node("div", "diag-part-value");
    const healthy = part.ok !== false && part.status !== "error";
    const shown = part.value !== "" && part.value != null
      ? String(part.value) + (part.unit ? " " + part.unit : "")
      : healthy
        ? "No reading"
        : "Unavailable";
    value.appendChild(node("strong", "", shown));
    const note = part.detail || (healthy ? "OK" : "No reading");
    value.appendChild(node("small", "", note));
    row.appendChild(value);
    return row;
  };

  const renderDiagnostic = (component) => {
    if (!dialogBody) return;
    state.selectedId = component.id;
    state.listMode = false;
    dialogKicker.textContent = component.source === "system" ? "This system" : "Local device";
    dialogTitle.textContent = component.name || "Component";
    dialogSubtitle.textContent = [component.subtitle, component.summary].filter(Boolean).join(" · ");
    dialogBody.replaceChildren();

    const summary = component.diagnostics || {};
    const summaryBox = node("p", "diag-summary", summary.summary || component.summary || "No diagnostics reported.");
    dialogBody.appendChild(summaryBox);

    const checks = addSection("Diagnostic summary");
    addKeyValues(checks, [
      ["Parts checked", summary.checked != null ? String(summary.checked) : "—"],
      ["Errors", summary.errors != null ? String(summary.errors) : "—"],
      ["Warnings", summary.warnings != null ? String(summary.warnings) : "—"],
    ]);

    const parts = Array.isArray(component.parts) ? component.parts : [];
    const partsSection = addSection(`All parts (${parts.length})`);
    if (parts.length) {
      const list = node("div", "diag-parts");
      parts.forEach((part) => list.appendChild(renderPart(part)));
      partsSection.appendChild(list);
    } else {
      partsSection.appendChild(node("p", "diag-warning", "No parts were reported for this component."));
    }

    if (component.network) {
      const networkSection = addSection("Network");
      addKeyValues(networkSection, [
        ["Adapter", component.network.adapter || "—"],
        ["Endpoint", component.network.endpoint || "Not configured"],
        ["Scope", component.network.same_wifi ? "Configured local address" : "Unknown"],
      ]);
    }

    const warnings = state.data && Array.isArray(state.data.warnings) ? state.data.warnings : [];
    const relevant = component.source === "wifi" ? warnings : [];
    if (relevant.length) {
      const warningSection = addSection("Warnings");
      relevant.forEach((warning) => warningSection.appendChild(node("p", "diag-warning", warning)));
    }

    if (dialogUpdated && state.data) {
      const when = state.data.generated_at ? new Date(state.data.generated_at * 1000) : null;
      dialogUpdated.textContent = when ? "Readings " + when.toLocaleTimeString() : "";
    }
    showDialog();
  };

  const renderList = () => {
    if (!dialogBody || !state.data) return;
    state.listMode = true;
    dialogKicker.textContent = "Field inventory";
    dialogTitle.textContent = "All components";
    dialogSubtitle.textContent = `${state.data.summary.components || 0} from this system and configured local devices`;
    dialogBody.replaceChildren();
    const components = Array.isArray(state.data.components) ? state.data.components : [];
    if (!components.length) {
      dialogBody.appendChild(node("p", "diag-warning", "No components were discovered yet."));
      showDialog();
      return;
    }
    const list = node("div", "diag-components");
    components.forEach((component) => {
      const button = node("button", "diag-component status-" + (component.status || "ok"));
      button.type = "button";
      button.appendChild(node("span", "dot"));
      const copy = node("span", "diag-component-copy");
      copy.appendChild(node("strong", "", component.name || "Component"));
      copy.appendChild(node("small", "", component.summary || component.subtitle || ""));
      button.appendChild(copy);
      button.addEventListener("click", () => openDiagnostic(component));
      list.appendChild(button);
    });
    dialogBody.appendChild(list);
    showDialog();
  };

  const showDialog = () => {
    if (!dialog) return;
    if (typeof dialog.showModal === "function") {
      if (!dialog.open) dialog.showModal();
    } else {
      dialog.hidden = false;
    }
  };

  const closeDialog = () => {
    if (!dialog) return;
    if (typeof dialog.close === "function" && dialog.open) dialog.close();
    else dialog.hidden = true;
  };

  const openDiagnostic = (component) => {
    if (navigator.vibrate) navigator.vibrate(10);
    renderDiagnostic(component);
  };

  const stopCamera = () => {
    if (state.stream) {
      state.stream.getTracks().forEach((track) => track.stop());
      state.stream = null;
    }
    if (video) {
      video.srcObject = null;
      video.hidden = true;
    }
    document.body.removeAttribute("data-camera");
    if (cameraButton) cameraButton.textContent = "Start camera";
    if (!photo || photo.hidden) {
      if (empty) empty.hidden = false;
      if (mode) mode.textContent = "No camera";
    }
  };

  const cameraUnavailable = () => {
    stopCamera();
    if (mode) mode.textContent = "Snapshot only";
    if (secureButton) secureButton.hidden = false;
    setMessage(
      "Live camera needs a secure page. Enable the local HTTPS view once, or use Take snapshot. The component HUD works with either image."
    );
  };

  const startCamera = async () => {
    if (state.stream) {
      stopCamera();
      return;
    }
    if (!window.isSecureContext) {
      cameraUnavailable();
      return;
    }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      cameraUnavailable();
      return;
    }
    setMessage("Requesting camera permission…");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: { facingMode: { ideal: "environment" } },
      });
      state.stream = stream;
      if (video) {
        video.srcObject = stream;
        video.hidden = false;
        video.play().catch(() => {});
      }
      if (photo) photo.hidden = true;
      if (empty) empty.hidden = true;
      document.body.setAttribute("data-camera", "on");
      if (cameraButton) cameraButton.textContent = "Stop camera";
      if (mode) mode.textContent = "Live camera";
      setMessage("Live field view. Select a highlighted component for diagnostics.");
    } catch (error) {
      const name = error && error.name ? error.name : "";
      const reason =
        name === "NotAllowedError"
          ? "Camera permission was denied."
          : name === "NotFoundError"
            ? "No camera was found."
            : "The camera could not start.";
      stopCamera();
      setMessage(reason + " Use Take snapshot instead, or check the browser permission.");
      if (mode) mode.textContent = "Camera blocked";
    }
  };

  const usePhoto = () => {
    if (!fileInput || !fileInput.files || !fileInput.files[0]) return;
    stopCamera();
    if (state.photoUrl) URL.revokeObjectURL(state.photoUrl);
    state.photoUrl = URL.createObjectURL(fileInput.files[0]);
    if (photo) {
      photo.src = state.photoUrl;
      photo.hidden = false;
    }
    if (empty) empty.hidden = true;
    if (mode) mode.textContent = "Snapshot";
    setMessage("Camera snapshot loaded. Select a highlighted component for its full diagnostics.");
    fileInput.value = "";
  };

  if (refresh) refresh.addEventListener("click", load);
  if (allButton) allButton.addEventListener("click", renderList);
  if (cameraButton) cameraButton.addEventListener("click", startCamera);
  if (fileInput) fileInput.addEventListener("change", usePhoto);
  if (secureButton) {
    secureButton.addEventListener("click", async () => {
      secureButton.disabled = true;
      setMessage("Preparing the local secure camera view…");
      try {
        const response = await fetch("/phone/api/secure", {
          method: "POST",
          headers: { Accept: "application/json" },
          cache: "no-store",
        });
        let data = null;
        try {
          data = await response.json();
        } catch (error) {
          data = null;
        }
        if (!response.ok || !data || !data.url || !data.url.startsWith("https://")) {
          throw new Error(
            (data && data.error && data.error.message) ||
              "The secure camera view could not start."
          );
        }
        setMessage(
          "Opening local HTTPS. Accept the one-time certificate warning, then allow camera access."
        );
        window.location.assign(data.url);
      } catch (error) {
        setMessage(error && error.message ? error.message : "The secure camera view could not start.");
      } finally {
        secureButton.disabled = false;
      }
    });
  }
  if (dialogClose) dialogClose.addEventListener("click", closeDialog);
  if (dialogRefresh) {
    dialogRefresh.addEventListener("click", async () => {
      await load();
      if (state.listMode) renderList();
      else {
        const selected = componentById(state.selectedId);
        if (selected) renderDiagnostic(selected);
      }
    });
  }
  if (dialog) {
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) closeDialog();
    });
  }

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stopCamera();
  });
  window.addEventListener("pagehide", stopCamera);

  if (secureButton) secureButton.hidden = window.isSecureContext;
  load();
})();
