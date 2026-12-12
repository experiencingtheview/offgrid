import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import vm from "node:vm";

const sources = await Promise.all(
  ["offgrid.js", "offgrid.min.js"].map(async (file) => [
    file,
    await readFile(new URL(`../offgrid/web/${file}`, import.meta.url), "utf8"),
  ]),
);

const noop = () => {};
const settle = () => new Promise((resolve) => setImmediate(resolve));

const makeElement = (fields = {}) => ({
  hidden: false,
  textContent: "",
  innerHTML: "",
  className: "",
  value: "",
  classList: { toggle: noop },
  addEventListener: noop,
  setAttribute: noop,
  removeAttribute: noop,
  ...fields,
});

async function runPanel(source, response) {
  const panel = makeElement({ hidden: true });
  const state = makeElement({ textContent: "checking" });
  const list = makeElement();
  const elements = new Map([
    ["offgrid-peers", panel],
    ["offgrid-peers-state", state],
    ["offgrid-peers-list", list],
  ]);
  const element = (id) => {
    if (!elements.has(id)) elements.set(id, makeElement());
    return elements.get(id);
  };
  let intervalMs = 0;
  let intervalCallback = noop;
  let requestedUrl = "";
  let fleetFetches = 0;
  let replaced = "";
  const document = {
    title: "",
    getElementById: element,
    querySelector: () => null,
  };
  const window = {
    location: {
      pathname: "/",
      replace(url) {
        replaced = url;
      },
    },
    setInterval(callback, milliseconds) {
      intervalCallback = callback;
      intervalMs = milliseconds;
    },
    clearInterval: noop,
  };
  const fetch = async (url) => {
    requestedUrl = url;
    if (url === "/v1/offgrid/fleet") fleetFetches += 1;
    return response;
  };
  vm.runInNewContext(source, { document, window, fetch, console });
  await settle();
  return {
    panel,
    state,
    list,
    intervalMs,
    requestedUrl,
    tick: () => intervalCallback(),
    fleetFetches: () => fleetFetches,
    replaced: () => replaced,
  };
}

const ok = (payload) => ({ status: 200, ok: true, json: async () => payload });

async function checkPeerStates(source) {
  const noModel = await runPanel(
    source,
    ok({ enabled: true, peers: [{ name: "desk", awake: false, reachable: true }] }),
  );
  assert.equal(noModel.panel.hidden, false, "the panel is visible");
  assert.equal(noModel.state.textContent, "0 awake · 1 no model");
  assert.equal(noModel.requestedUrl, "/v1/offgrid/fleet");
  assert.equal(noModel.intervalMs, 10000);
  assert.match(noModel.list.innerHTML, /offgrid-peer-warning/);
  assert.match(noModel.list.innerHTML, />desk</);
  assert.match(
    noModel.list.innerHTML,
    /<span class="offgrid-peer-state">no model<\/span>/,
  );

  const empty = await runPanel(source, ok({ enabled: true, peers: [] }));
  assert.equal(empty.panel.hidden, false);
  assert.equal(empty.state.textContent, "0 awake");
  assert.equal(
    empty.list.innerHTML,
    '<li class="offgrid-peer offgrid-peer-empty">No peer registered.</li>',
  );
  assert.equal(empty.fleetFetches(), 1);
  empty.tick();
  await settle();
  assert.equal(empty.fleetFetches(), 2, "an enabled panel polls again");

  const mixed = await runPanel(
    source,
    ok({
      enabled: true,
      peers: [
        { name: "desk", awake: true, reachable: true },
        { name: "laptop", awake: false, reachable: false },
      ],
    }),
  );
  assert.equal(mixed.panel.hidden, false);
  assert.equal(mixed.state.textContent, "1 awake · 1 asleep");
  assert.match(mixed.list.innerHTML, /offgrid-peer-awake/);
  assert.match(mixed.list.innerHTML, /offgrid-peer-asleep/);

  const escaped = await runPanel(
    source,
    ok({ enabled: true, peers: [{ name: "<b>x</b>", awake: true, reachable: true }] }),
  );
  assert.match(escaped.list.innerHTML, /&lt;b&gt;x&lt;\/b&gt;/);
  assert.doesNotMatch(escaped.list.innerHTML, /<b>x<\/b>/);

  const disabled = await runPanel(source, ok({ enabled: false, peers: [] }));
  assert.equal(disabled.panel.hidden, true);
  assert.equal(disabled.fleetFetches(), 1);
  disabled.tick();
  await settle();
  assert.equal(disabled.fleetFetches(), 1, "enabled:false stops the poll");

  const unsupported = await runPanel(source, { status: 503, ok: false });
  assert.equal(unsupported.panel.hidden, true, "a 503 keeps the panel hidden");
  assert.equal(unsupported.fleetFetches(), 1);
  unsupported.tick();
  await settle();
  assert.equal(unsupported.fleetFetches(), 1, "a 503 stops the poll");

  const signedOut = await runPanel(source, { status: 401, ok: false });
  assert.equal(signedOut.replaced(), "/login?next=%2F");
}

for (const [file, source] of sources) {
  try {
    await checkPeerStates(source);
  } catch (error) {
    error.message = `${file}: ${error.message}`;
    throw error;
  }
}

console.log("peer panel states passed");
