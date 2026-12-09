// Coach and vehicle panels: jacks, slide, brake, engine and chassis.
import { $ } from "../dom.js";
import {
  brakeReleaseReason,
  coachExtendReason,
  engineStartReason,
  formatWatts,
} from "../state.js";
import {
  capitalize,
  setPill,
  setText,
} from "./helpers.js";

export function renderCoach(state) {
  const coach = state.coach;
  setPill(
    "brake-pill",
    coach.parkingBrake ? "Parking brake set" : "PARKING BRAKE OFF",
    coach.parkingBrake ? "good" : "danger",
  );
  setText("jacks-state", coach.jacks === "extended" ? "Extended" : "Retracted");
  setText("slide-state", coach.slideOut === "out" ? "Extended" : "Retracted");
  for (const [key, value] of Object.entries(coach.tires)) {
    const exact = `tire-${key}`;
    setText(exact, `${Math.round(value)}`);
  }
  const extendReason = coachExtendReason(state);
  for (const button of document.querySelectorAll('[data-action="set-jacks"][data-position="extended"], [data-action="set-slide-out"][data-position="out"]')) {
    button.disabled = Boolean(extendReason);
    button.title = capitalize(extendReason);
  }
  for (const button of document.querySelectorAll('[data-action="set-parking-brake"]')) {
    const release = button.dataset.brake === "false";
    const releaseReason = release && coach.parkingBrake ? brakeReleaseReason(state) : null;
    button.disabled = release
      ? !coach.parkingBrake || Boolean(releaseReason)
      : coach.parkingBrake;
    button.title = release
      ? !coach.parkingBrake
        ? "Parking brake is already released"
        : capitalize(releaseReason)
      : coach.parkingBrake
        ? "Parking brake is already set"
        : "";
  }
}

export function renderVehicle(state, derived) {
  const vehicle = state.vehicle;
  setPill(
    "vehicle-pill",
    vehicle.engineOn ? "Engine running" : "Engine off",
    vehicle.engineOn ? "good" : "",
  );
  setText("engine-state", vehicle.engineOn ? "Running" : "Off");
  setText("engine-temp", `${Math.round(vehicle.engineTempF)}°F`);
  setText("alternator-w", formatWatts(derived.alternatorW));
  setText("chassis-fuel", `${Math.round(vehicle.chassisFuelPct)}%`);
  setText("odometer", `${Math.round(vehicle.odometerMi).toLocaleString()} mi`);
  setText("vehicle-battery", `${vehicle.batteryV.toFixed(1)} V`);
  const startReason = engineStartReason(state);
  for (const button of document.querySelectorAll("[data-action=\"set-engine\"]")) {
    const wantsOn = button.dataset.engine === "true";
    button.disabled = wantsOn ? vehicle.engineOn || Boolean(startReason) : !vehicle.engineOn;
    button.title = wantsOn
      ? vehicle.engineOn
        ? "Engine is already running"
        : capitalize(startReason) || "Start the engine"
      : "Stop the engine";
  }
}
