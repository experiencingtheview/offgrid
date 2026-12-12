import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import vm from "node:vm";

const source = await readFile(
  new URL("../offgrid/web/offgrid.js", import.meta.url),
  "utf8",
);

const makeElement = () => ({
  hidden: false,
  textContent: "",
  innerHTML: "",
  className: "",
  value: "",
  checked: false,
  disabled: false,
  dataset: {},
  style: {},
  children: [],
  parentElement: null,
  classList: { toggle() {}, add() {}, remove() {}, contains: () => false },
  addEventListener() {},
  removeEventListener() {},
  setAttribute() {},
  removeAttribute() {},
  getAttribute: () => null,
  hasAttribute: () => false,
  querySelector: () => null,
  querySelectorAll: () => [],
  appendChild() {},
  append() {},
  remove() {},
  focus() {},
  click() {},
  closest: () => null,
  matches: () => false,
});

async function runPanel(response) {
  const elements = {};
  const element = (id) => (elements[id] ||= makeElement());
  const panel = element("offgrid-peers");
  panel.hidden = true;
  const state = element("offgrid-peers-state");
  state.textContent = "checking";
  const list = element("offgrid-peers-list");
  let intervalMs = 0;
  let intervalCallback = null;
  let requestedUrl = "";
  let fleetFetches = 0;
  let replaced = "";
  const document = {
    title: "",
    body: makeElement(),
    getElementById: element,
    createElement: makeElement,
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener() {},
  };
  const window = {
    location: {
      pathname: "/",
      replace(url) {
        replaced = url;
      },
    },
    setInterval(callback, milliseconds) {
      assert.equal(typeof callback, "function");
      intervalCallback = callback;
      intervalMs = milliseconds;
    },
    clearInterval() {},
    addEventListener() {},
    removeEventListener() {},
  };
  const fetch = async (url) => {
    requestedUrl = url;
    if (url === "/v1/offgrid/fleet") fleetFetches += 1;
    return response;
  };
  vm.runInNewContext(source, { document, window, fetch, console });
  await new Promise((resolve) => setTimeout(resolve, 10));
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
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

const noModel = await runPanel(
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

const empty = await runPanel(ok({ enabled: true, peers: [] }));
assert.equal(empty.panel.hidden, false);
assert.equal(empty.state.textContent, "0 awake");
assert.equal(
  empty.list.innerHTML,
  '<li class="offgrid-peer offgrid-peer-empty">No peer registered.</li>',
);

const mixed = await runPanel(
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
  ok({ enabled: true, peers: [{ name: "<b>x</b>", awake: true, reachable: true }] }),
);
assert.match(escaped.list.innerHTML, /&lt;b&gt;x&lt;\/b&gt;/);
assert.doesNotMatch(escaped.list.innerHTML, /<b>x<\/b>/);

const disabled = await runPanel(ok({ enabled: false, peers: [] }));
assert.equal(disabled.panel.hidden, true);
assert.equal(disabled.fleetFetches(), 1);
disabled.tick();
await settle();
assert.equal(disabled.fleetFetches(), 1, "enabled:false stops the poll");

const unsupported = await runPanel({ status: 503, ok: false });
assert.equal(unsupported.panel.hidden, true, "a 503 keeps the panel hidden");
assert.equal(unsupported.fleetFetches(), 1);
unsupported.tick();
await settle();
assert.equal(unsupported.fleetFetches(), 1, "a 503 stops the poll");

const signedOut = await runPanel({ status: 401, ok: false });
assert.equal(signedOut.replaced(), "/login?next=%2F");

console.log("peer panel states passed");
