// Browser event wiring for modes, zones, actions, auth and settings.
import { SETTING_FIELDS } from "../state.js";
import { $ } from "../dom.js";
import { closeSettings, handleAction } from "./actions.js";
import { connectServer, loadHistory } from "./client.js";
import { dispatch } from "./dispatch.js";
import {
  hub,
  render,
  resumeSession,
  saveAccessCredential,
} from "./runtime.js";

export function installEventHandlers() {
  document.addEventListener("click", (event) => {
    const modeButton = event.target.closest("[data-mode]");
    if (modeButton) {
      const mode = modeButton.dataset.mode;
      if (
        mode === "generator" &&
        !window.confirm("Switch to generator mode? The generator will start if fuel allows.")
      ) {
        return;
      }
      void dispatch({ type: "setMode", mode });
      return;
    }
    const zoneButton = event.target.closest("[data-climate-zone]");
    if (zoneButton) {
      void dispatch({ type: "setClimateZone", zone: zoneButton.dataset.climateZone });
      return;
    }
    const climateButton = event.target.closest("[data-climate]");
    if (climateButton) {
      void dispatch({ type: "setClimateMode", mode: climateButton.dataset.climate });
      return;
    }
    const historyButton = event.target.closest("[data-history-range]");
    if (historyButton) {
      const range = historyButton.dataset.historyRange;
      if (range !== hub.history.range) void loadHistory(range);
      return;
    }
    const securityButton = event.target.closest("[data-security]");
    if (securityButton) {
      const mode = securityButton.dataset.security;
      if (
        mode === "disarmed" &&
        hub.state.security.armed !== "disarmed" &&
        !window.confirm("Disarm the security system?")
      ) {
        return;
      }
      void dispatch({ type: "setSecurityMode", mode });
      return;
    }
    const actionButton = event.target.closest("[data-action]");
    if (actionButton) handleAction(actionButton);
  });

  $("primary-link").addEventListener("change", (event) => {
    void dispatch({ type: "setPrimaryLink", link: event.target.value });
  });

  document.addEventListener("change", (event) => {
    const priority = event.target.closest("[data-climate-priority]");
    if (!priority) return;
    void dispatch({
      type: "setClimatePriority",
      zone: priority.dataset.climatePriority,
      priority: Number(priority.value),
    });
  });

  $("auth-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const input = $("auth-token");
    const error = $("auth-error");
    const credential = input ? input.value.trim() : "";
    if (!credential) {
      if (error) error.textContent = "Enter the access token or PIN.";
      return;
    }
    saveAccessCredential(credential);
    if (error) error.textContent = "Checking…";
    void connectServer().then((ok) => {
      if (ok) {
        if (input) input.value = "";
        resumeSession();
        void loadHistory();
        render();
      } else if (error) {
        error.textContent =
          hub.authMessage || "Hub server unavailable — credential not checked.";
      }
    });
  });

  $("settings-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const formData = new FormData(form);
    const settings = {};
    for (const { key, type } of SETTING_FIELDS) {
      settings[key] =
        type === "boolean" ? form.elements[key].checked : Number(formData.get(key));
    }
    void dispatch({
      type: "updateSettings",
      settings,
    }).then((ok) => {
      if (ok) closeSettings();
    });
  });
}
