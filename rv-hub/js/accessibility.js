// Large-text and high-contrast display preferences. Saved in this browser only.
export const STORAGE_KEY = "offgrid.rvhub.display";

export function normalizePreferences(raw) {
  const value = raw && typeof raw === "object" ? raw : {};
  return {
    largeText: value.largeText === true,
    highContrast: value.highContrast === true,
  };
}

export function readPreferences(storage = globalThis.localStorage) {
  try {
    return normalizePreferences(JSON.parse(storage?.getItem(STORAGE_KEY) || "{}"));
  } catch {
    return normalizePreferences({});
  }
}

export function savePreferences(preferences, storage = globalThis.localStorage) {
  const clean = normalizePreferences(preferences);
  try {
    storage?.setItem(STORAGE_KEY, JSON.stringify(clean));
  } catch {
    // Private mode can deny storage; the choice still applies for this page.
  }
  return clean;
}

export function applyPreferences(preferences, doc = globalThis.document) {
  const clean = normalizePreferences(preferences);
  const root = doc?.documentElement;
  if (root) {
    root.dataset.largeText = clean.largeText ? "true" : "false";
    root.dataset.highContrast = clean.highContrast ? "true" : "false";
  }
  for (const [id, key] of [
    ["large-text-toggle", "largeText"],
    ["high-contrast-toggle", "highContrast"],
  ]) {
    const button = doc?.getElementById(id);
    if (!button) continue;
    button.setAttribute("aria-pressed", clean[key] ? "true" : "false");
    button.textContent = key === "largeText"
      ? (clean.largeText ? "Large text: on" : "Large text")
      : (clean.highContrast ? "High contrast: on" : "High contrast");
  }
  return clean;
}

function init() {
  if (typeof document === "undefined") return;
  const preferences = applyPreferences(readPreferences());
  for (const [id, key] of [
    ["large-text-toggle", "largeText"],
    ["high-contrast-toggle", "highContrast"],
  ]) {
    const button = document.getElementById(id);
    if (!button) continue;
    button.addEventListener("click", () => {
      const next = { ...preferences, [key]: !preferences[key] };
      Object.assign(preferences, savePreferences(next));
      applyPreferences(preferences);
    });
  }
}

if (typeof document !== "undefined") init();
