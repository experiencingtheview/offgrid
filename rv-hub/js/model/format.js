import { round } from "./core.js";

export function formatWatts(value) {
  if (!Number.isFinite(value)) return "--";
  const sign = value < 0 ? "-" : "";
  const watts = Math.abs(value);
  return watts >= 1000
    ? `${sign}${round(watts / 1000, 1).toFixed(1)} kW`
    : `${sign}${round(watts)} W`;
}

export function formatRuntime(hours) {
  if (!Number.isFinite(hours) || hours <= 0) return "--";
  if (hours > 99) return "> 99 h";
  return `${round(hours, 1).toFixed(1)} h`;
}

export function formatGallons(gallons) {
  return `${round(gallons, 1).toFixed(1)} gal`;
}

export function loadShedReason(state) {
  return state.power.batteryPct <= 20
    ? "to protect the battery"
    : "to keep the load within the available supply";
}
