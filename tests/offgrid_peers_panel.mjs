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

const makeElement = (fields = {}) => {
  const attributes = new Set();
  const listeners = new Map();
  const element = {
    hidden: false,
    textContent: "",
    innerHTML: "",
    className: "",
    value: "",
    checked: false,
    disabled: false,
    dataset: {},
    classList: { toggle: noop },
    addEventListener(type, callback) {
      listeners.set(type, callback);
    },
    trigger(type) {
      const callback = listeners.get(type);
      if (callback) {
        return callback({ target: element, preventDefault: noop });
      }
    },
    setAttribute(name) {
      attributes.add(name);
      if (name === "hidden") element.hidden = true;
    },
    removeAttribute(name) {
      attributes.delete(name);
      if (name === "hidden") element.hidden = false;
    },
    hasAttribute(name) {
      return attributes.has(name);
    },
    focus: noop,
    ...fields,
  };
  return element;
};

async function runPanel(source, response, nextResponse = response) {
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
    if (url === "/v1/offgrid/fleet") {
      fleetFetches += 1;
      return fleetFetches === 1 ? response : nextResponse;
    }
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

async function runRecall(source, recallPayload = null) {
  const panel = makeElement({ hidden: true });
  panel.setAttribute("hidden", "");
  const toggle = makeElement();
  const target = makeElement({ value: "eq-1" });
  const recallButton = makeElement();
  const consent = makeElement({ hidden: true });
  consent.setAttribute("hidden", "");
  const agree = makeElement();
  const send = makeElement();
  const resultBox = makeElement({ hidden: true });
  resultBox.setAttribute("hidden", "");
  const elements = new Map([
    ["offgrid-badge", makeElement()],
    ["offgrid-team", makeElement()],
    ["offgrid-team-toggle", makeElement()],
    ["offgrid-mechanic", panel],
    ["offgrid-mechanic-toggle", toggle],
    ["offgrid-mechanic-target", target],
    ["offgrid-mechanic-recall", recallButton],
    ["offgrid-mechanic-recall-consent", consent],
    ["offgrid-mechanic-recall-agree", agree],
    ["offgrid-mechanic-recall-send", send],
    ["offgrid-mechanic-recall-result", resultBox],
  ]);
  const element = (id) => {
    if (!elements.has(id)) elements.set(id, makeElement());
    return elements.get(id);
  };
  const snapshot = {
    online_allowed: true,
    equipment: [
      {
        id: "eq-1",
        name: "Work Truck",
        kind: "vehicle",
        recall: {
          ready: true,
          agency: "NHTSA",
          fields: ["Year", "Make", "Model"],
          summary: "2021 Ford F-150",
          links: [],
        },
      },
    ],
  };
  const recall = recallPayload || {
    agency: "NHTSA",
    online: true,
    sent: true,
    checked_at: "2026-12-12T00:00:00+00:00",
    message: "NHTSA returned 12 recall campaign(s). Showing the first 10.",
    urgent_warning: {
      count: 2,
      park_it: 1,
      park_outside: 1,
      message:
        "NHTSA marked 2 recall campaigns urgent. " +
        "1 campaign says do not drive this vehicle. " +
        "1 campaign says park this vehicle outside.",
      url: "https://www.nhtsa.gov/recalls",
    },
    all_campaigns: {
      label: "All campaigns on NHTSA",
      url: "https://www.nhtsa.gov/recalls",
    },
    results: Array.from({ length: 10 }, (_, index) => ({
      id: `0${index}V000000`,
      title: "Routine recall",
      agency: "NHTSA",
    })),
    query: {
      summary: "2021 Ford F-150",
      url: "https://api.nhtsa.gov/recalls/recallsByVehicle",
    },
    links: [],
    notice: "This check uses public recall data.",
  };
  const fetch = async (url) => {
    if (url === "/v1/offgrid/mechanic") return ok(snapshot);
    if (url === "/v1/offgrid/mechanic/recalls") return ok(recall);
    return ok({ equipment: [], peers: [], enabled: false });
  };
  const document = {
    title: "",
    getElementById: element,
    querySelector: () => null,
  };
  const window = {
    location: { pathname: "/", replace: noop },
    setInterval: () => 0,
    clearInterval: noop,
  };
  vm.runInNewContext(source, { document, window, fetch, console });
  await settle();
  await settle();
  toggle.trigger("click");
  await settle();
  await settle();
  assert.match(target.innerHTML, /value="eq-1"/);
  agree.checked = true;
  await send.trigger("click");
  await settle();
  return { resultBox, recallButton, list: element("offgrid-mechanic-list") };
}

async function checkRecallWarning(source) {
  const { resultBox, list } = await runRecall(source);
  assert.match(list.innerHTML, /offgrid-mechanic-recall-badge is-danger/);
  assert.match(list.innerHTML, /Urgent recall/);
  assert.equal(resultBox.hidden, false, "the recall result is visible");
  const html = resultBox.innerHTML;
  assert.match(html, /role="alert"/);
  assert.match(html, /offgrid-mechanic-recall-warning/);
  assert.match(html, /2 recall campaigns urgent/);
  assert.match(html, /do not drive this vehicle/);
  assert.match(html, /park this vehicle outside/);
  assert.match(html, /https:\/\/www\.nhtsa\.gov\/recalls/);
  assert.match(html, /Official NHTSA page/);
  assert.match(
    html,
    /<a href="https:\/\/www\.nhtsa\.gov\/recalls"[^>]*>All campaigns on NHTSA<\/a>/,
  );
  assert.ok(
    html.indexOf("offgrid-mechanic-recall-warning") <
      html.indexOf("offgrid-mechanic-recall-results"),
    "the urgent warning is before the result list",
  );
  assert.ok(
    html.indexOf("offgrid-mechanic-recall-more") <
      html.indexOf("offgrid-mechanic-recall-results"),
    "the all-campaigns link is before the result list",
  );
}

async function checkCpscGroupedRecall(source) {
  const { resultBox } = await runRecall(source, {
    agency: "CPSC",
    online: true,
    sent: true,
    checked_at: "2026-12-12T00:00:00+00:00",
    message:
      "CPSC returned 3 recall notices for 2 products matching this make and model.",
    count: 2,
    notice_count: 3,
    results: [
      {
        agency: "CPSC",
        id: "26407",
        title: "Generac Power Systems Recalls Portable Generators",
        date: "2026-04-16",
        url: "https://www.cpsc.gov/Recalls/2026/Generac",
        notices: [
          {
            id: "26407",
            date: "2026-04-16",
            title: "Generac Power Systems Recalls Portable Generators",
            url: "https://www.cpsc.gov/Recalls/2026/Generac",
          },
        ],
      },
      {
        agency: "CPSC",
        id: "23040",
        title: "CPSC Reannounces Recall of Generac Portable Generators",
        date: "2022-11-10",
        url: "https://www.cpsc.gov/Recalls/2023/Generac",
        notices: [
          {
            id: "23040",
            date: "2022-11-10",
            title: "CPSC Reannounces Recall of Generac Portable Generators",
            url: "https://www.cpsc.gov/Recalls/2023/Generac",
          },
          {
            id: "21173",
            date: "2021-07-29",
            title: "Generac Recalls Portable Generators",
            url: "https://www.cpsc.gov/Recalls/2021/Generac",
          },
        ],
      },
    ],
    query: {
      summary: "Generac GP6500",
      url: "https://www.saferproducts.gov/RestWebServices/Recall?format=json&RecallDescription=GP6500",
    },
    links: [],
    notice: "This check uses public recall data.",
  });
  assert.equal(resultBox.hidden, false, "the CPSC result is visible");
  const html = resultBox.innerHTML;
  assert.match(html, /offgrid-mechanic-recall-notices/);
  assert.match(html, /Earlier official notices:/);
  assert.doesNotMatch(html, /All official notices:/);
  assert.equal(html.match(/23040/g).length, 1);
  assert.equal(html.match(/21173/g).length, 1);
  assert.equal(
    html.match(/https:\/\/www\.cpsc\.gov\/Recalls\/2023\/Generac/g).length,
    1,
  );
  assert.equal(
    html.match(/https:\/\/www\.cpsc\.gov\/Recalls\/2021\/Generac/g).length,
    1,
  );
  assert.ok(
    html.indexOf("26407") < html.indexOf("23040"),
    "the newest product is first",
  );
  assert.ok(
    html.indexOf("23040") < html.indexOf("21173"),
    "the newest notice in a product group is first",
  );
}

async function checkRecallBadges(source) {
  const clean = await runRecall(source, {
    agency: "NHTSA",
    online: true,
    sent: true,
    checked_at: "2026-12-12T00:00:00+00:00",
    last_checked: "2026-12-12",
    equipment: { id: "eq-1", name: "Work Truck", last_checked: "2026-12-12" },
    message: "NHTSA returned no recall campaigns.",
    count: 0,
    results: [],
    links: [],
    notice: "This check uses public recall data.",
  });
  assert.match(clean.list.innerHTML, /offgrid-mechanic-recall-badge is-ok/);
  assert.match(clean.list.innerHTML, /No recalls/);

  const failed = await runRecall(source, {
    agency: "NHTSA",
    online: false,
    sent: true,
    checked_at: "",
    equipment: { id: "eq-1", name: "Work Truck" },
    message: "The official recall service did not answer.",
    count: 0,
    results: [],
    links: [],
    notice: "This check uses public recall data.",
  });
  assert.match(failed.list.innerHTML, /offgrid-mechanic-recall-badge is-warn/);
  assert.match(failed.list.innerHTML, /Check failed/);
}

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

  const failedRefresh = await runPanel(
    source,
    ok({ enabled: true, peers: [] }),
    { status: 500, ok: false },
  );
  failedRefresh.tick();
  await settle();
  assert.equal(failedRefresh.fleetFetches(), 2);
  assert.equal(failedRefresh.panel.hidden, false);
  assert.equal(failedRefresh.state.textContent, "unavailable");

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
    await checkRecallWarning(source);
    await checkCpscGroupedRecall(source);
    await checkRecallBadges(source);
  } catch (error) {
    error.message = `${file}: ${error.message}`;
    throw error;
  }
}

console.log("peer and recall panel states passed");
