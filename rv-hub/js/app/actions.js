// Control action map and settings dialog.
import { SETTING_FIELDS } from "../state.js";
import { $ } from "../dom.js";
import { dispatch } from "./dispatch.js";
import { hideAuth, hub, lockHub, setDialogOpen } from "./runtime.js";

function openSettings() {
  const dialog = $("settings-dialog");
  const form = $("settings-form");
  if (!dialog || !form) return;
  for (const { key, group, type } of SETTING_FIELDS) {
    if (type === "boolean") form.elements[key].checked = hub.state[group][key];
    else form.elements[key].value = String(hub.state[group][key]);
  }
  setDialogOpen("settings-dialog", true);
}

export function closeSettings() {
  setDialogOpen("settings-dialog", false);
}

function toggleDevice(device) {
  void dispatch({ type: "toggleDevice", device });
}

export function handleAction(target) {
  const action = target.dataset.action;
  switch (action) {
    case "open-settings":
      openSettings();
      break;
    case "close-settings":
      closeSettings();
      break;
    case "close-auth":
      hideAuth();
      break;
    case "lock-hub":
      lockHub("Hub locked", "Unlock the hub to continue.");
      break;
    case "toggle-shore":
      void dispatch({ type: "toggleShore" });
      break;
    case "toggle-generator":
      if (!window.confirm("Start or stop the generator? This is a simulated control.")) return;
      void dispatch({ type: "toggleGenerator" });
      break;
    case "toggle-inverter":
      void dispatch({ type: "toggleInverter" });
      break;
    case "toggle-pump":
      void dispatch({ type: "togglePump" });
      break;
    case "toggle-water-heater":
      void dispatch({ type: "toggleWaterHeater" });
      break;
    case "set-water-valve": {
      const valve = target.dataset.valve;
      const open = !hub.state.water.valves[valve];
      void dispatch({
        type: "setWaterValve",
        valve,
        open,
      });
      break;
    }
    case "set-water-shutoff": {
      const on = target.dataset.on === "true";
      if (
        on &&
        !window.confirm("Close the water pump and every tank valve?")
      ) {
        return;
      }
      void dispatch({
        type: "setWaterShutoff",
        on,
      });
      break;
    }
    case "toggle-device":
      toggleDevice(target.dataset.device);
      break;
    case "set-jacks":
      void dispatch({
        type: "setJacks",
        position: target.dataset.position,
      });
      break;
    case "set-slide-out":
      void dispatch({
        type: "setSlideOut",
        position: target.dataset.position,
      });
      break;
    case "set-parking-brake": {
      const on = target.dataset.brake === "true";
      const prompt = on ? "Set the parking brake?" : "Release the parking brake?";
      if (!window.confirm(prompt)) return;
      void dispatch({
        type: "setParkingBrake",
        on,
      });
      break;
    }
    case "set-engine": {
      const on = target.dataset.engine === "true";
      if (on && !window.confirm("Start the vehicle engine? This is a simulated control.")) return;
      void dispatch({
        type: "setEngine",
        on,
      });
      break;
    }
    case "adjust-target":
      void dispatch({ type: "adjustTarget", delta: Number(target.dataset.delta) });
      break;
    case "toggle-lock": {
      if (hub.state.security.armed !== "disarmed" && hub.state.security.locked) {
        if (!window.confirm("Unlock the entry while the security system is armed?")) return;
      }
      void dispatch({ type: "toggleLock" });
      break;
    }
    case "silence-siren":
      void dispatch({ type: "silenceSiren" });
      break;
    case "set-security-zone": {
      const zone = target.dataset.zone;
      const enabled = !hub.state.security.zones[zone];
      if (
        !enabled &&
        hub.state.security.armed !== "disarmed" &&
        !window.confirm(`Disable ${zone} monitoring while the system is armed?`)
      ) {
        return;
      }
      void dispatch({
        type: "setSecurityZone",
        zone,
        enabled,
      });
      break;
    }
    case "toggle-door-demo":
      void dispatch({
        type: "setSensor",
        door: hub.state.security.door === "open" ? "closed" : "open",
      });
      break;
    case "toggle-motion-demo":
      void dispatch({
        type: "setSensor",
        motion: !hub.state.security.motion,
      });
      break;
    case "toggle-storage-demo":
      void dispatch({
        type: "setSensor",
        storageOpen: !hub.state.security.storageOpen,
      });
      break;
    case "check-in":
      void dispatch({ type: "checkIn" });
      break;
    case "queue-message": {
      const text = $("message-text");
      const to = $("message-to");
      const channel = $("message-channel");
      const body = text.value.trim();
      if (!body) {
        text.focus();
        // Send the empty draft so the hub records the refusal. Do not clear the
        // recipient field because no draft was saved.
        void dispatch({
          type: "queueMessage",
          to: to.value,
          channel: channel.value,
          text: "",
        });
        return;
      }
      void dispatch({
        type: "queueMessage",
        to: to.value,
        channel: channel.value,
        text: body,
      }).then((ok) => {
        if (ok) {
          text.value = "";
          to.value = "";
        }
      });
      break;
    }
    case "delete-message":
      void dispatch({ type: "deleteMessage", id: Number(target.dataset.id) });
      break;
    case "dump-tank": {
      const tank = target.dataset.tank;
      if (!window.confirm(`Dump the ${tank} tank? This is a simulated control.`)) return;
      void dispatch({ type: "dumpTank", tank });
      break;
    }
    case "clear-events":
      if (!window.confirm("Clear the event history? This cannot be undone.")) return;
      void dispatch({ type: "clearEvents" });
      break;
    case "reset-hub":
      if (!window.confirm("Reset all hub state to the demo defaults?")) return;
      void dispatch({ type: "reset" }).then((ok) => {
        if (ok) closeSettings();
      });
      break;
    default:
      break;
  }
}
