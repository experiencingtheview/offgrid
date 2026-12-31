import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import {
  STORAGE_KEY,
  applyPreferences,
  normalizePreferences,
  readPreferences,
  savePreferences,
} from "../js/accessibility.js";

function fakeDoc() {
  const elements = new Map();
  for (const id of ["large-text-toggle", "high-contrast-toggle"]) {
    const attrs = new Map();
    elements.set(id, {
      attrs,
      textContent: "",
      setAttribute(name, value) {
        attrs.set(name, value);
      },
      getAttribute(name) {
        return attrs.get(name);
      },
    });
  }
  return {
    documentElement: { dataset: {} },
    getElementById(id) {
      return elements.get(id) || null;
    },
    elements,
  };
}

test("display preferences normalize and save in this browser only", () => {
  assert.deepEqual(normalizePreferences(null), { largeText: false, highContrast: false });
  const store = new Map();
  const storage = {
    getItem: (key) => store.get(key) ?? null,
    setItem: (key, value) => store.set(key, value),
  };
  savePreferences({ largeText: true, highContrast: false }, storage);
  assert.equal(store.has(STORAGE_KEY), true);
  assert.deepEqual(readPreferences(storage), { largeText: true, highContrast: false });
});

test("applying preferences sets document flags and pressed button states", () => {
  const doc = fakeDoc();
  applyPreferences({ largeText: true, highContrast: true }, doc);
  assert.equal(doc.documentElement.dataset.largeText, "true");
  assert.equal(doc.documentElement.dataset.highContrast, "true");
  assert.equal(doc.getElementById("large-text-toggle").getAttribute("aria-pressed"), "true");
  assert.match(doc.getElementById("high-contrast-toggle").textContent, /High contrast: on/);
  applyPreferences({ largeText: false, highContrast: false }, doc);
  assert.equal(doc.documentElement.dataset.largeText, "false");
  assert.equal(doc.getElementById("large-text-toggle").getAttribute("aria-pressed"), "false");
});

test("page includes accessibility controls, plain summary, and script", async () => {
  const html = await readFile(new URL("../index.html", import.meta.url), "utf8");
  for (const marker of [
    'id="large-text-toggle"',
    'id="high-contrast-toggle"',
    'id="plain-summary"',
    'aria-label="Toggle large text mode"',
    'aria-label="Toggle high contrast mode"',
    "js/accessibility.js",
  ]) {
    assert.ok(html.includes(marker), `missing ${marker}`);
  }
  const css = await readFile(new URL("../styles.css", import.meta.url), "utf8");
  assert.match(css, /\[data-large-text="true"\]/);
  assert.match(css, /\[data-high-contrast="true"\]/);
  assert.match(css, /:focus-visible/);
});

test("plain status summary is rendered from live state", async () => {
  const shell = await readFile(new URL("../js/render/shell.js", import.meta.url), "utf8");
  assert.match(shell, /renderPlainSummary/);
  assert.match(shell, /Plain status:/);
  assert.match(shell, /SIMULATED data/);
});
