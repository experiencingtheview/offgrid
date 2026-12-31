import assert from "node:assert/strict";
import { readFile, readdir } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { SETTING_FIELDS } from "../js/state.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const root = join(HERE, "..");

async function readBrowserSource(entry, directory) {
  const paths = [join(root, entry)];
  for (const name of await readdir(join(root, directory))) {
    if (name.endsWith(".js")) paths.push(join(root, directory, name));
  }
  return (await Promise.all(paths.map((path) => readFile(path, "utf8")))).join("\n");
}

const appSource = () => readBrowserSource("js/app.js", "js/app");
const renderSource = () => readBrowserSource("js/render.js", "js/render");

test("the control surface has no duplicate IDs and its CSS selectors are clean", async () => {
  const html = await readFile(join(root, "index.html"), "utf8");
  const css = await readFile(join(root, "styles.css"), "utf8");
  const ids = [...html.matchAll(/\bid="([^"]+)"/g)].map((match) => match[1]);
  assert.equal(new Set(ids).size, ids.length, "duplicate HTML id");
  assert.match(css, /^\.alert-panel\s*\{/m, "alert panel styles are not applied");
  assert.doesNotMatch(css, /^\+/m, "literal plus prefix in CSS makes rules invalid");
  assert.doesNotMatch(css, /^\.alerts-panel\s*\{/m, "stale alert-panel selector");
  assert.match(css, /--input:/, "input background variable is undefined");
  assert.match(css, /--body:/, "body font variable is undefined");
});

test("every literal DOM lookup has a matching id", async () => {
  const html = await readFile(join(root, "index.html"), "utf8");
  const app = await appSource();
  const render = await renderSource();
  const ids = new Set([...html.matchAll(/\bid="([^"]+)"/g)].map((match) => match[1]));
  const references = [...`${app}\n${render}`.matchAll(/\$\("([^"]+)"\)/g)].map(
    (match) => match[1],
  );
  assert.ok(references.length > 10);
  for (const reference of new Set(references)) {
    assert.ok(ids.has(reference), `missing DOM id: ${reference}`);
  }
});

test("alerts keep open explainer rows and unchanged polls do not rebuild them", async () => {
  const html = await readFile(join(root, "index.html"), "utf8");
  const shell = await readFile(join(root, "js", "render", "shell.js"), "utf8");
  const plain = html.match(/<p id="plain-summary"[^>]*>/);
  assert.ok(plain, "plain summary is missing");
  assert.doesNotMatch(plain[0], /aria-live/);
  assert.match(shell, /openWhy/);
  assert.match(shell, /dataset\.alertKey/);
  assert.match(shell, /dataset\.renderSignature/);
  assert.match(shell, /summary\.textContent !==/);
});

test("the security panel is a real styled panel and controls have state labels", async () => {
  const html = await readFile(join(root, "index.html"), "utf8");
  assert.match(html, /id="security-panel"/);
  assert.match(html, /id="alert-panel"/);
  assert.match(html, /id="coach-panel"/);
  assert.match(html, /id="safety-panel"/);
  assert.match(html, /Safety sensors not connected/);
  assert.match(html, /data-security="disarmed"/);
  assert.match(html, /data-security="perimeter"/);
  assert.match(html, /data-security="night"/);
  assert.match(html, /data-action="check-in"/);
  assert.match(html, /data-action="dump-tank" data-tank="grey"/);
  assert.match(html, /data-action="dump-tank" data-tank="black"/);
});

test("new control panels are present and the auth dialog is usable", async () => {
  const html = await readFile(join(root, "index.html"), "utf8");
  for (const id of [
    "vehicle-panel",
    "vehicle-pill",
    "engine-state",
    "engine-temp",
    "water-valves",
    "water-shutoff-button",
    "security-zones",
    "storage-state",
    "message-text",
    "outbox-list",
    "auth-dialog",
    "auth-form",
    "auth-token",
    "lock-button",
    "sim-badge",
  ]) {
    assert.match(html, new RegExp(`id="${id}"`), `missing ${id}`);
  }
  assert.match(html, /id="inside-humidity"[^>]*title="[^"]*estimate/);
  assert.match(html, /id="outside-humidity"[^>]*title="[^"]*estimate/);
  assert.match(html, /data-climate-zone="cabin"/);
  assert.match(html, /data-climate-zone="bedroom"/);
  assert.match(html, /data-climate-zone="garage"/);
  assert.match(html, /id="climate-priority-hint"/);
  assert.match(html, /data-action="queue-message"/);
  assert.match(html, /data-action="set-parking-brake"/);
  assert.match(html, /data-action="set-engine"/);
  assert.match(html, /data-action="lock-hub"/);
  assert.match(html, /Access token or PIN/);
  assert.match(await appSource(), /memoryCredential/);
  assert.match(html, /Local outbox · never transmitted/);
});

test("the history panel and local chart assets are wired", async () => {
  const html = await readFile(join(root, "index.html"), "utf8");
  const render = await renderSource();
  const server = await readFile(join(root, "server.mjs"), "utf8");
  for (const id of [
    "history-panel",
    "history-title",
    "history-status",
    "history-charts",
  ]) {
    assert.match(html, new RegExp(`id="${id}"`), `missing ${id}`);
  }
  assert.match(html, /data-history-range="24h"/);
  assert.match(html, /data-history-range="7d"/);
  assert.match(render, /renderHistory/);
  assert.match(server, /\/api\/history/);
  assert.match(server, /js\/history\.js/);
  assert.match(server, /js\/render\/history\.js/);
});

test("the server serves the split model modules", async () => {
  const server = await readFile(join(root, "server.mjs"), "utf8");
  for (const file of [
    "core.js",
    "normalize.js",
    "alerts.js",
    "tick.js",
    "actions.js",
    "format.js",
  ]) {
    assert.match(server, new RegExp(`js/model/${file.replace(".", "\\.")}`));
  }
});

test("adapter health and hardware interlocks are wired through the UI and server", async () => {
  const html = await readFile(join(root, "index.html"), "utf8");
  const app = await appSource();
  const render = await renderSource();
  const telemetry = await readFile(join(root, "js", "telemetry.js"), "utf8");
  const server = await readFile(join(root, "server.mjs"), "utf8");
  const actions = await readFile(join(root, "js", "model", "actions.js"), "utf8");
  const alerts = await readFile(join(root, "js", "model", "alerts.js"), "utf8");
  const core = await readFile(join(root, "js", "model", "core.js"), "utf8");
  assert.match(app, /markTelemetryUnavailable/);
  assert.match(telemetry, /Telemetry status unavailable/);
  assert.match(telemetry, /available: false/);
  assert.match(telemetry, /TELEMETRY_GROUP_KEYS\.every/);
  assert.match(render, /TELEMETRY UNAVAILABLE/);
  assert.match(render, /Hub telemetry status is unavailable/);
  assert.match(render, /ADAPTER STALE/);
  assert.match(render, /ADAPTER PARTIAL/);
  assert.match(server, /ADAPTER_STALE_MS/);
  assert.match(server, /adapter telemetry is stale/);
  assert.match(server, /adapter telemetry is incomplete/);
  assert.match(core, /confirmationFor/);
  assert.match(core, /GENERATOR MODE/);
  assert.match(app, /confirmationFor/);
  assert.match(server, /confirmationFor/);
  assert.match(core, /retract the leveling jacks first/);
  assert.match(actions, /engineStartReason/);
  assert.match(render, /engineStartReason/);
  assert.match(actions, /generatorStartReason/);
  assert.match(render, /generatorStartReason/);
  assert.match(actions, /inverterStartReason/);
  assert.match(render, /inverterStartReason/);
  assert.match(app, /setClimatePriority/);
  assert.match(render, /zone-priority/);
  assert.match(render, /focusKey/);
  assert.match(actions, /Invalid action payload/);
  assert.match(alerts, /heatAvailable/);
  assert.match(html, /data-telemetry-group="power"/);
  assert.match(html, /id="telemetry-note"/);
});

test("numeric settings markup matches the shared bounds", async () => {
  const html = await readFile(join(root, "index.html"), "utf8");
  for (const field of SETTING_FIELDS) {
    const input = html.match(new RegExp(`<input[^>]*name="${field.key}"[^>]*>`))?.[0];
    assert.ok(input, `missing settings input: ${field.key}`);
    if (field.type === "boolean") {
      assert.match(input, /type="checkbox"/);
      continue;
    }
    assert.match(input, new RegExp(`min="${field.min}"`));
    assert.match(input, new RegExp(`max="${field.max}"`));
  }
});