/* OffGrid Home: the small phone surface served by the local phone gateway. */
(() => {
  "use strict";

  const HOME_URL = "/phone/api/home";
  const CONTROL_URL = "/phone/api/control";
  const REMOTE_URL = "/phone/api/remote";
  const REMOTE_ALERT_URL = "/phone/api/remote/alert";
  const refresh = document.getElementById("refresh");
  const installCard = document.getElementById("install-card");
  const installButton = document.getElementById("install-button");
  const installCopy = document.getElementById("install-copy");
  const errorBox = document.getElementById("error");
  const status = document.getElementById("status");
  const policy = document.getElementById("policy");
  const updated = document.getElementById("updated");
  const controlsSection = document.getElementById("controls-section");
  const controlsBox = document.getElementById("controls");
  const devicesSection = document.getElementById("devices-section");
  const devicesBox = document.getElementById("devices");
  const deviceCount = document.getElementById("device-count");
  const empty = document.getElementById("empty");
  const remoteSection = document.getElementById("remote-section");
  const remoteState = document.getElementById("remote-state");
  const remoteSummary = document.getElementById("remote-summary");
  const remoteBudget = document.getElementById("remote-budget");
  const remoteNote = document.getElementById("remote-note");
  const remoteAlertForm = document.getElementById("remote-alert-form");
  const remoteAlertTitle = document.getElementById("remote-alert-title");
  const remoteAlertText = document.getElementById("remote-alert-text");
  const remoteAlertLevel = document.getElementById("remote-alert-level");
  const remoteAlertSend = document.getElementById("remote-alert-send");
  const remoteAlertResult = document.getElementById("remote-alert-result");
  let deferredInstall = null;
  let loading = false;

  const text = (element, value) => {
    if (element && element.textContent !== value) element.textContent = value;
  };

  const node = (tag, className, value) => {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (value != null) element.textContent = String(value);
    return element;
  };

  const showError = (message) => {
    if (!errorBox) return;
    text(errorBox, message || "");
    if (message) errorBox.removeAttribute("hidden");
    else errorBox.setAttribute("hidden", "");
  };

  const setPolicy = (value, label) => {
    if (!policy) return;
    policy.textContent = label;
    policy.className = "pill " + value;
  };

  const pointLabel = (point) =>
    point.description || String(point.name || "").replace(/_/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase());

  const pointValue = (point) => {
    if (!point.ok) return "Unavailable";
    const value = point.value == null || point.value === "" ? "No reading" : point.value;
    return point.unit ? value + " " + point.unit : value;
  };

  const renderPoints = (device) => {
    const card = node("article", "device");
    card.appendChild(node("h3", "", device.name || "Home"));
    (Array.isArray(device.points) ? device.points : []).forEach((point) => {
      const row = node("div", "point");
      const name = node("div", "point-name");
      name.appendChild(node("span", "", pointLabel(point)));
      const detail = point.ok
        ? point.kind
        : point.detail || "No reading";
      name.appendChild(node("small", "", detail));
      row.appendChild(name);
      const value = node("div", "point-value" + (point.ok ? "" : " bad"), pointValue(point));
      row.appendChild(value);
      card.appendChild(row);
    });
    return card;
  };

  const renderControl = (control) => {
    const row = node("div", "control" + (control.state === true ? " on" : ""));
    const copy = node("div", "control-copy");
    copy.appendChild(node("strong", "", control.name || control.point));
    copy.appendChild(
      node(
        "small",
        "",
        control.state === true
          ? "On · " + control.device
          : control.state === false
            ? "Off · " + control.device
            : "No reading · " + control.device
      )
    );
    row.appendChild(copy);
    const button = node("button", "", control.state === true ? "Turn off" : "Turn on");
    button.type = "button";
    button.disabled = !control.available;
    button.addEventListener("click", () => {
      if (!button.disabled) sendControl(control, !(control.state === true), button);
    });
    row.appendChild(button);
    return row;
  };

  const render = (data) => {
    const connected = Boolean(data.connected);
    const enabled = Boolean(data.controls_enabled);
    const devices = Array.isArray(data.devices) ? data.devices : [];
    const controls = Array.isArray(data.controls) ? data.controls : [];
    text(status, data.message || (connected ? "Home is connected." : "No home connected yet."));
    setPolicy(enabled ? "ready" : "read-only", enabled ? "Control on" : "Read-only");
    const when = data.updated_at ? new Date(data.updated_at * 1000) : null;
    text(updated, when ? "Updated " + when.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "");

    if (controlsBox) controlsBox.replaceChildren();
    if (devicesBox) devicesBox.replaceChildren();
    controlsSection.hidden = !connected || !enabled || controls.length === 0;
    devicesSection.hidden = !connected || devices.length === 0;
    empty.hidden = connected;
    if (deviceCount) {
      deviceCount.textContent = devices.length === 1 ? "1 device" : devices.length + " devices";
    }
    devices.forEach((device) => devicesBox && devicesBox.appendChild(renderPoints(device)));
    controls.forEach((control) => controlsBox && controlsBox.appendChild(renderControl(control)));
    showError("");
    if (updated) updated.title = when ? when.toLocaleString() : "";
  };

  const pairingNeeded = () => {
    setPolicy("read-only", "Not paired");
    text(status, "This phone is not paired with Studio.");
    text(updated, "");
    if (controlsSection) controlsSection.hidden = true;
    if (devicesSection) devicesSection.hidden = true;
    if (remoteSection) remoteSection.hidden = true;
    if (empty) empty.hidden = true;
    if (controlsBox) controlsBox.replaceChildren();
    if (devicesBox) devicesBox.replaceChildren();
    showError("Open OffGrid Studio on your computer, choose Phone, and scan the new QR code.");
  };

  const readError = async (response) => {
    try {
      const data = await response.json();
      return (data && data.error && data.error.message) || "";
    } catch (error) {
      return "";
    }
  };

  const bytesText = (value) => {
    const size = Number(value) || 0;
    if (size >= 1000000) return (size / 1000000).toFixed(1) + " MB";
    if (size >= 1000) return (size / 1000).toFixed(1) + " KB";
    return size + " B";
  };

  const renderRemote = (data) => {
    if (!remoteSection) return;
    remoteSection.hidden = false;
    const configured = Boolean(data && data.relay_configured);
    const tunnel = (data && data.tunnel) || {};
    const state = configured ? String(tunnel.state || "stopped") : "not set up";
    text(remoteState, state === "up" ? "Tunnel up" : state);
    if (remoteState) remoteState.className = "pill " + (state === "up" ? "ready" : "read-only");
    const inbound = tunnel.inbound_ports == null ? 0 : tunnel.inbound_ports;
    text(
      remoteSummary,
      configured
        ? "Outbound tunnel (" + String(tunnel.mode || "outbound poll") + ", " + String(inbound) + " inbound ports). No router change."
        : "Remote access is not set up yet. Run offgrid remote setup on the hub computer."
    );
    const budget = (data && data.budget) || {};
    text(
      remoteBudget,
      budget.daily_limit_bytes
        ? "Data: " + bytesText(budget.day_used_bytes) + " of " + bytesText(budget.daily_limit_bytes) + " today, " + bytesText(budget.month_used_bytes) + " of " + bytesText(budget.monthly_limit_bytes) + " this month (" + String(budget.plan || "unlimited") + " plan)."
        : ""
    );
    const note = (data && data.note) || "";
    text(remoteNote, tunnel.last_error ? String(tunnel.last_error) + " " + note : note);
    if (remoteAlertForm) remoteAlertForm.hidden = false;
  };

  const loadRemote = async () => {
    try {
      const response = await fetch(REMOTE_URL, {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (response.status === 401) return;
      if (!response.ok) {
        if (remoteSection) remoteSection.hidden = false;
        text(remoteSummary, "Remote status is unavailable.");
        return;
      }
      renderRemote(await response.json());
    } catch (error) {
      if (remoteSection) remoteSection.hidden = false;
      text(remoteSummary, "Remote status is unavailable.");
    }
  };

  const sendRemoteAlert = async () => {
    if (!remoteAlertForm) return;
    const title = remoteAlertTitle ? remoteAlertTitle.value.trim() : "";
    const message = remoteAlertText ? remoteAlertText.value.trim() : "";
    if (!title && !message) {
      text(remoteAlertResult, "Write a short alert title or text first.");
      return;
    }
    if (remoteAlertSend) remoteAlertSend.disabled = true;
    text(remoteAlertResult, "Sending…");
    try {
      const response = await fetch(REMOTE_ALERT_URL, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json",
        },
        body: JSON.stringify({
          title: title,
          text: message,
          level: remoteAlertLevel ? remoteAlertLevel.value : "notice",
        }),
        cache: "no-store",
      });
      let data = null;
      try {
        data = await response.json();
      } catch (error) {
        data = null;
      }
      if (response.status === 401) {
        pairingNeeded();
        return;
      }
      if (!response.ok || !data) {
        text(
          remoteAlertResult,
          (data && data.error && data.error.message) || "The alert was not sent."
        );
        return;
      }
      const note = data.truncated ? " The text was trimmed to keep the alert tiny." : "";
      text(remoteAlertResult, (data.message || "Alert handled.") + note);
      if (remoteAlertTitle) remoteAlertTitle.value = "";
      if (remoteAlertText) remoteAlertText.value = "";
      await loadRemote();
    } catch (error) {
      text(
        remoteAlertResult,
        error && error.message ? error.message : "The alert could not be sent."
      );
    } finally {
      if (remoteAlertSend) remoteAlertSend.disabled = false;
    }
  };

  const load = async () => {
    if (loading) return;
    loading = true;
    if (refresh) refresh.disabled = true;
    try {
      const response = await fetch(HOME_URL, {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (response.status === 401) {
        pairingNeeded();
        return;
      }
      if (!response.ok) {
        throw new Error((await readError(response)) || "Home status is unavailable.");
      }
      render(await response.json());
    } catch (error) {
      showError(error && error.message ? error.message : "Could not reach OffGrid Studio.");
    } finally {
      loading = false;
      if (refresh) refresh.disabled = false;
    }
    // Remote status is separate from the home snapshot; a home problem must
    // not hide the remote section.
    loadRemote();
  };

  const sendControl = async (control, value, button) => {
    if (button) button.disabled = true;
    showError("");
    try {
      const response = await fetch(CONTROL_URL, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json",
        },
        body: JSON.stringify({
          device: control.device,
          point: control.point,
          value: Boolean(value),
        }),
        cache: "no-store",
      });
      if (response.status === 401) {
        pairingNeeded();
        return;
      }
      let data = null;
      try {
        data = await response.json();
      } catch (error) {
        data = null;
      }
      if (!response.ok || !data || !data.ok) {
        const detail =
          (data && (data.detail || (data.error && data.error.message))) ||
          "That control was not accepted.";
        showError(detail);
        return;
      }
      if (navigator.vibrate) navigator.vibrate(12);
      await load();
    } catch (error) {
      showError(error && error.message ? error.message : "The control could not be sent.");
    } finally {
      if (button) button.disabled = false;
    }
  };

  const standalone = () =>
    (window.matchMedia && window.matchMedia("(display-mode: standalone)").matches) ||
    window.navigator.standalone === true;

  const prepareInstall = () => {
    if (!installCard) return;
    if (standalone()) {
      installCard.hidden = true;
      return;
    }
    installCard.hidden = false;
    if (window.isSecureContext) {
      text(installCopy, "Install OffGrid Home for one-tap access and a small offline shell.");
      text(installButton, "Install app");
    } else {
      text(
        installCopy,
        "Add OffGrid Home to your Home Screen from your browser's Share or menu. Some browsers only show the full install prompt over HTTPS; the page itself works on your local network."
      );
      text(installButton, "How to install");
    }
  };

  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    deferredInstall = event;
    if (installCard) installCard.hidden = false;
    text(installCopy, "Install OffGrid Home for one-tap access and a small offline shell.");
    text(installButton, "Install app");
  });

  window.addEventListener("appinstalled", () => {
    deferredInstall = null;
    if (installCard) installCard.hidden = true;
  });

  if (installButton) {
    installButton.addEventListener("click", async () => {
      if (deferredInstall) {
        deferredInstall.prompt();
        try {
          await deferredInstall.userChoice;
        } catch (error) {
          // The browser may close the prompt without a choice.
        }
        deferredInstall = null;
        return;
      }
      if (installCard) {
        const copy = document.getElementById("install-copy");
        if (copy) {
          copy.textContent =
            "iPhone/iPad: Share → Add to Home Screen. Android: browser menu → Add to Home screen. The page is served by Studio on your local network and needs no account.";
        }
      }
    });
  }

  if (remoteAlertForm) {
    remoteAlertForm.addEventListener("submit", (event) => {
      event.preventDefault();
      sendRemoteAlert();
    });
  }

  if (refresh) refresh.addEventListener("click", load);

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) load();
  });

  window.setInterval(() => {
    if (!document.hidden) load();
  }, 30000);

  if ("serviceWorker" in navigator && window.isSecureContext) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("./service-worker.js", { scope: "./" }).catch(() => {
        // A local HTTP page can still be used without the optional offline shell.
      });
    });
  }

  prepareInstall();
  load();
})();
