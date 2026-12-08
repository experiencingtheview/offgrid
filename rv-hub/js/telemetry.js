import { TELEMETRY_GROUP_KEYS } from "./model/core.js";

export function demoTelemetry() {
  return {
    available: true,
    simulated: true,
    adapter: "demo",
    lastReadAt: null,
    error: null,
    stale: false,
    groups: [],
    complete: true,
  };
}

export function unavailableTelemetry() {
  return {
    ...demoTelemetry(),
    available: false,
    simulated: false,
    adapter: "unknown",
    error: "Telemetry status unavailable",
    stale: true,
    complete: false,
  };
}

export function normalizeTelemetry(value) {
  const source =
    value && typeof value === "object" && !Array.isArray(value) ? value : null;
  if (
    !source ||
    typeof source.simulated !== "boolean" ||
    typeof source.adapter !== "string" ||
    source.adapter.length === 0 ||
    (source.lastReadAt !== null && typeof source.lastReadAt !== "string") ||
    (source.error !== null && typeof source.error !== "string") ||
    typeof source.stale !== "boolean" ||
    !Array.isArray(source.groups) ||
    !source.groups.every((group) => typeof group === "string") ||
    typeof source.complete !== "boolean"
  ) {
    return null;
  }
  return {
    available: true,
    simulated: source.simulated,
    adapter: source.adapter,
    lastReadAt: source.lastReadAt,
    error: source.error,
    stale: source.stale,
    groups: source.groups,
    complete:
      source.complete &&
      (source.simulated ||
        TELEMETRY_GROUP_KEYS.every((group) => source.groups.includes(group))),
  };
}
