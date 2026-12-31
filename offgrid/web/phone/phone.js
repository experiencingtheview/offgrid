/* OffGrid Home: the small phone surface served by the local phone gateway. */
(() => {
  "use strict";

  const I18N = window.PhoneI18n;
  const tr = (value) => (I18N ? I18N.t(value) : value);

  const HOME_URL = "/phone/api/home";
  const CONTROL_URL = "/phone/api/control";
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
    if (!point.ok) return tr("Unavailable");
    const value = point.value == null || point.value === "" ? tr("No reading") : point.value;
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
        : point.detail || tr("No reading");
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
          ? tr("On") + " · " + control.device
          : control.state === false
            ? tr("Off") + " · " + control.device
            : tr("No reading") + " · " + control.device
      )
    );
    row.appendChild(copy);
    const button = node("button", "", tr(control.state === true ? "Turn off" : "Turn on"));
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
    text(status, data.message || tr(connected ? "Home is connected." : "No home connected yet."));
    setPolicy(enabled ? "ready" : "read-only", tr(enabled ? "Control on" : "Read-only"));
    const when = data.updated_at ? new Date(data.updated_at * 1000) : null;
    text(updated, when ? tr("Updated") + " " + when.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "");

    if (controlsBox) controlsBox.replaceChildren();
    if (devicesBox) devicesBox.replaceChildren();
    controlsSection.hidden = !connected || !enabled || controls.length === 0;
    devicesSection.hidden = !connected || devices.length === 0;
    empty.hidden = connected;
    if (deviceCount) {
      deviceCount.textContent = devices.length === 1 ? tr("1 device") : devices.length + " " + tr("devices");
    }
    devices.forEach((device) => devicesBox && devicesBox.appendChild(renderPoints(device)));
    controls.forEach((control) => controlsBox && controlsBox.appendChild(renderControl(control)));
    showError("");
    if (updated) updated.title = when ? when.toLocaleString() : "";
  };

  const pairingNeeded = () => {
    setPolicy("read-only", tr("Not paired"));
    text(status, tr("This phone is not paired with Studio."));
    text(updated, "");
    if (controlsSection) controlsSection.hidden = true;
    if (devicesSection) devicesSection.hidden = true;
    if (empty) empty.hidden = true;
    if (controlsBox) controlsBox.replaceChildren();
    if (devicesBox) devicesBox.replaceChildren();
    showError(tr("Open OffGrid Studio on your computer, choose Phone, and scan the new QR code."));
  };

  const readError = async (response) => {
    try {
      const data = await response.json();
      return (data && data.error && data.error.message) || "";
    } catch (error) {
      return "";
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
        throw new Error((await readError(response)) || tr("Home status is unavailable."));
      }
      render(await response.json());
    } catch (error) {
      showError(error && error.message ? error.message : "Could not reach OffGrid Studio.");
    } finally {
      loading = false;
      if (refresh) refresh.disabled = false;
    }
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
          tr("That control was not accepted.");
        showError(detail);
        return;
      }
      if (navigator.vibrate) navigator.vibrate(12);
      await load();
    } catch (error) {
      showError(error && error.message ? error.message : tr("The control could not be sent."));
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
