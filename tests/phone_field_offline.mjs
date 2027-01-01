/* Checks that the phone Field page keeps and shows an offline copy. */
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  FIELD_ASSET_VERSION_TOKEN,
  FIELD_CACHE_NAME_TOKEN,
  TEST_FIELD_ASSET_VERSION,
  createPhoneFieldPage,
  wait,
} from "./phone_field_helpers.mjs";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const source = fs.readFileSync(
  path.join(root, "offgrid", "web", "phone", "field.js"),
  "utf8"
);
assert.ok(
  source.includes(FIELD_ASSET_VERSION_TOKEN),
  "field.js should get its version from the phone server placeholder"
);
assert.ok(!source.includes("2026-"), "field.js should not hard-code a version");
assert.ok(
  fs.readFileSync(path.join(root, "offgrid", "web", "phone", "service-worker.js"), "utf8")
    .includes(FIELD_CACHE_NAME_TOKEN),
  "service-worker.js should get its cache name from the phone server placeholder"
);

const nowSeconds = () => Math.floor(Date.now() / 1000);
let payload = {
  ok: true,
  app: "OffGrid Field",
  cards: [
    { id: "first_aid", title: "First aid", intro: "Call for help.", text: "FIRST AID\nCall first." },
    { id: "water", title: "Water", intro: "Boil water.", text: "WATER\nBoil for 1 minute." },
  ],
  checklists: [
    { id: "before_work", title: "Before field work", summary: "Check first.", text: "BEFORE\n1. Tell someone." },
  ],
  disclaimer: "General guidance only.",
  updated_at: nowSeconds(),
  asset_version: TEST_FIELD_ASSET_VERSION,
};

let mode = "online";
const fetchImpl = async () => {
  if (mode === "offline") throw new Error("offline");
  if (mode === "server_error") {
    return {
      status: 503,
      ok: false,
      json: async () => ({ error: { message: "The local hub is busy." } }),
    };
  }
  if (mode === "unauthorized") {
    return {
      status: 401,
      ok: false,
      json: async () => ({ error: { message: "pair again" } }),
    };
  }
  if (mode === "empty") {
    return {
      status: 200,
      ok: true,
      json: async () => ({
        ok: true,
        cards: [],
        checklists: [],
        disclaimer: "General guidance only.",
        updated_at: nowSeconds(),
      }),
    };
  }
  return { status: 200, ok: true, json: async () => JSON.parse(JSON.stringify(payload)) };
};

const storage = new Map();
const boot = () =>
  createPhoneFieldPage({ source, storage, fetchImpl, version: TEST_FIELD_ASSET_VERSION });
const bootWithStorage = async (modeName = "offline") => {
  mode = modeName;
  const page = boot();
  await page.ready();
  return page;
};

let page = boot();
await page.ready();
assert.equal(page.buttonCount(), 3, "online load should show two cards and one checklist");
assert.ok(storage.has("offgrid-field-offline-v1"), "online load should save the offline copy");
assert.match(page.byId("field-pair-status").textContent, /Pairing test passed/);

mode = "offline";
page.byId("field-refresh").dispatch("click");
await page.ready();

assert.equal(page.byId("field-error").hidden, true, "offline copy should not show a load error");
assert.match(page.byId("field-notice").textContent, /Offline copy loaded/);
assert.match(page.byId("field-notice").textContent, /Last saved/);
assert.equal(page.byId("field-connection").textContent, "Offline copy");
assert.equal(page.byId("field-pair-status").textContent, "", "offline copy must not claim a pairing test passed");
assert.equal(page.buttonCount(), 3, "offline copy should show the saved cards and checklist");

// A hub error still shows the offline copy, and keeps the server message visible.
mode = "server_error";
page.byId("field-refresh").dispatch("click");
await page.ready();

assert.match(page.byId("field-notice").textContent, /Offline copy loaded/);
assert.match(page.byId("field-notice").textContent, /reported: The local hub is busy\./);
assert.equal(page.byId("field-error").hidden, false);
assert.match(page.byId("field-error").textContent, /busy/);
assert.equal(page.buttonCount(), 3, "offline copy should stay visible after a hub error");

// A successful pairing test after an offline copy refreshes the live label and cards.
mode = "online";
page.byId("field-test").dispatch("click");
for (let index = 0; index < 8; index += 1) await wait();
assert.equal(page.byId("field-connection").textContent, "Local emergency help");
assert.match(page.byId("field-pair-status").textContent, /Pairing test passed/);
assert.match(page.byId("field-notice").textContent, /stays on this local network/);
assert.equal(page.byId("field-error").hidden, true);

// Close and reopen in a fresh page with the same saved browser storage.
mode = "offline";
const reopened = await bootWithStorage("offline");
assert.equal(reopened.byId("field-connection").textContent, "Offline copy");
assert.match(reopened.byId("field-notice").textContent, /Offline copy loaded/);
assert.match(reopened.byId("field-notice").textContent, /Last saved/);
assert.equal(reopened.byId("field-error").hidden, true);
assert.equal(reopened.byId("field-pair-status").textContent, "");
assert.equal(reopened.buttonCount(), 3, "a closed and reopened page should load the saved cards");

// An old saved copy warns clearly but still shows the cards.
const cached = JSON.parse(storage.get("offgrid-field-offline-v1"));
cached.saved_at = nowSeconds() - 2 * 24 * 60 * 60;
storage.set("offgrid-field-offline-v1", JSON.stringify(cached));
const oldPage = await bootWithStorage("offline");
assert.equal(oldPage.byId("field-connection").textContent, "Old offline copy");
assert.match(oldPage.byId("field-notice").textContent, /Old offline copy loaded/);
assert.match(oldPage.byId("field-notice").textContent, /Last saved/);
assert.match(oldPage.byId("field-notice").textContent, /may be out of date/);
assert.equal(oldPage.byId("field-error").hidden, true);
assert.equal(oldPage.buttonCount(), 3, "an old offline copy should still show the saved cards");

// A missing or damaged saved time is treated honestly as an old copy.
cached.saved_at = 0;
storage.set("offgrid-field-offline-v1", JSON.stringify(cached));
const unknownTimePage = await bootWithStorage("offline");
assert.equal(unknownTimePage.byId("field-connection").textContent, "Old offline copy");
assert.match(unknownTimePage.byId("field-notice").textContent, /earlier session/);
assert.match(unknownTimePage.byId("field-notice").textContent, /may be out of date/);

// Refresh with a revoked pairing clears the cache and the shown cards.
mode = "online";
page.byId("field-refresh").dispatch("click");
await page.ready();
assert.ok(storage.has("offgrid-field-offline-v1"));
assert.equal(page.byId("field-error").hidden, true);
assert.equal(page.list.hidden, false);

// An ok reply with no cards must not replace the last good offline copy.
const savedBefore = storage.get("offgrid-field-offline-v1");
mode = "empty";
page.byId("field-refresh").dispatch("click");
await page.ready();
assert.equal(storage.get("offgrid-field-offline-v1"), savedBefore);

mode = "unauthorized";
page.byId("field-refresh").dispatch("click");
await page.ready();

assert.equal(storage.has("offgrid-field-offline-v1"), false, "revoked pairing should clear the offline copy");
assert.match(page.byId("field-error").textContent, /not paired/i);
assert.equal(page.buttonCount(), 0, "revoked pairing should clear the shown cards");
assert.equal(page.list.hidden, true);

// Test pairing with a revoked pairing also clears the cache and the shown cards.
mode = "online";
page.byId("field-refresh").dispatch("click");
await page.ready();
assert.ok(storage.has("offgrid-field-offline-v1"));

mode = "unauthorized";
page.byId("field-test").dispatch("click");
await page.ready();
assert.equal(storage.has("offgrid-field-offline-v1"), false);
assert.equal(page.buttonCount(), 0);
assert.equal(page.list.hidden, true);

// A damaged cached copy falls back to the normal offline error, without throwing.
mode = "online";
page.byId("field-refresh").dispatch("click");
await page.ready();
assert.ok(storage.has("offgrid-field-offline-v1"));
storage.set("offgrid-field-offline-v1", "{bad json");
mode = "offline";
page.byId("field-refresh").dispatch("click");
await page.ready();
assert.match(page.byId("field-error").textContent, /did not answer/);
assert.equal(page.byId("field-connection").textContent, "Offline");

// A saved Spanish copy restores its language, labels, phrasebook and offline notice.
const spanishUi = {
  connection: "Ayuda de emergencia local",
  connection_offline_copy: "Copia sin conexión",
  connection_old_offline_copy: "Copia sin conexión antigua",
  offline_copy_loaded: "Copia sin conexión cargada. Guardada por última vez: {when}.",
  offline_old_copy_loaded: "Copia sin conexión antigua cargada. Guardada por última vez: {when}.",
  offline_earlier_session: "una sesión anterior",
  offline_hub_reported: "El centro local informó: {reason}.",
  offline_may_be_out_of_date: "Esta copia puede estar desactualizada.",
  offline_connect_refresh: "Conéctese al centro local y actualice para obtener la guía más reciente.",
  group_cards: "Tarjetas de emergencia",
  group_checklists: "Listas de campo",
  group_phrasebook: "Frases de emergencia",
  kind_phrase: "Frase de emergencia",
  kind_card: "Tarjeta de emergencia",
  kind_checklist: "Lista de campo",
  phrase_english: "Inglés",
  phrase_spanish: "Español",
  phrase_say: "Dígalo (guía aproximada)",
  phrase_note: "El libro de frases es una ayuda para comunicarse, no es consejo médico ni legal. Use el número de emergencia local.",
  default_heading: "Guía de campo de OffGrid",
  speech_ready: "Leer en voz alta usa la voz integrada de este navegador.",
  speech_missing: "Este navegador no tiene voz integrada. El texto completo está arriba.",
  disclaimer: "Solo orientación general; no es consejo médico ni profesional.",
  updated: "Actualizado {time}",
};
const spanishPayload = {
  ok: true,
  app: "OffGrid Field",
  cards: [
    { id: "first_aid", title: "Primeros auxilios", intro: "Llame primero.", text: "PRIMEROS AUXILIOS\nLLAME PRIMERO." },
  ],
  checklists: [
    { id: "before_work", title: "Antes del trabajo de campo", summary: "Revise primero.", text: "ANTES\n1. Avise a alguien." },
  ],
  phrasebook: {
    locale: "es",
    phrases: [
      { id: "help", es: "¡Ayuda!", en: "Help!", say: "AH-yoo-dah", category: "emergency", category_label: "Emergencia" },
    ],
  },
  disclaimer: "Solo orientación general; no es consejo médico ni profesional.",
  updated_at: nowSeconds(),
  locale: "es",
  ui: spanishUi,
  asset_version: TEST_FIELD_ASSET_VERSION,
};
const spanishStorage = new Map();
let spanishMode = "online";
const spanishFetch = async () => {
  if (spanishMode === "offline") throw new Error("offline");
  return { status: 200, ok: true, json: async () => JSON.parse(JSON.stringify(spanishPayload)) };
};
const spanishPage = createPhoneFieldPage({
  source,
  storage: spanishStorage,
  fetchImpl: spanishFetch,
  version: TEST_FIELD_ASSET_VERSION,
});
await spanishPage.ready();
assert.equal(spanishPage.document.documentElement.lang, "es");
const onlinePhrase = spanishPage.list.children.find(
  (child) => child.tagName === "BUTTON" && child.dataset.kind === "phrase"
);
assert.ok(onlinePhrase, "the Spanish phrasebook should be listed online");
spanishMode = "offline";
spanishPage.byId("field-refresh").dispatch("click");
await spanishPage.ready();
assert.equal(spanishPage.document.documentElement.lang, "es", "offline copy should keep the saved language");
assert.equal(spanishPage.byId("field-connection").textContent, "Copia sin conexión");
assert.match(spanishPage.byId("field-notice").textContent, /Copia sin conexión cargada/);
assert.equal(spanishPage.byId("field-pair-status").textContent, "");
assert.equal(spanishPage.buttonCount(), 3, "offline copy should show the saved card, checklist and phrasebook");
const offlinePhrase = spanishPage.list.children.find(
  (child) => child.tagName === "BUTTON" && child.dataset.kind === "phrase"
);
assert.ok(offlinePhrase, "the saved phrasebook should stay after an offline reload");
offlinePhrase.dispatch("click");
assert.equal(spanishPage.byId("field-heading").textContent, "¡Ayuda!");
assert.equal(spanishPage.byId("field-kind").textContent, "Frase de emergencia");
assert.match(spanishPage.byId("field-text").textContent, /Español: ¡Ayuda!/);

console.log("PHONE_FIELD_OFFLINE_OK");
