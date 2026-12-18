import assert from "node:assert/strict";
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import {
  BROWSER_TEST_TIMEOUT_MS,
  evaluate,
  findBrowser,
  startBrowser,
  waitFor,
} from "../rv-hub/tests/browser-cdp.mjs";

const WEB_ROOT = fileURLToPath(new URL("../offgrid/web/", import.meta.url));
const CONTENT_TYPES = {
  ".css": "text/css; charset=utf-8",
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".json": "application/json",
  ".svg": "image/svg+xml",
  ".webmanifest": "application/manifest+json",
};

const snapshot = {
  online_allowed: true,
  equipment: [
    {
      id: "eq-1",
      name: "Work Truck",
      kind: "vehicle",
      year: "2021",
      make: "Ford",
      model: "F-150",
      last_checked: "2026-09-01",
      recheck: {
        due: true,
        last_checked: "2026-09-01",
        next: "2026-11-30",
        note:
          "Last checked: 2026-09-01. Recheck due; nothing is sent without your consent.",
      },
      recall: {
        ready: true,
        agency: "NHTSA",
        fields: ["Year", "Make", "Model"],
        summary: "2021 Ford F-150",
        links: [{ label: "NHTSA safety recalls", url: "https://www.nhtsa.gov/recalls" }],
      },
    },
    {
      id: "eq-2",
      name: "Backup Truck",
      kind: "vehicle",
      year: "2019",
      make: "Ford",
      model: "F-250",
      last_checked: "2026-12-01",
      recheck: {
        due: false,
        last_checked: "2026-12-01",
        next: "2027-03-01",
        note: "Last checked: 2026-12-01. Next recheck after 2027-03-01.",
      },
      recall: {
        ready: true,
        agency: "NHTSA",
        fields: ["Year", "Make", "Model"],
        summary: "2019 Ford F-250",
        links: [{ label: "NHTSA safety recalls", url: "https://www.nhtsa.gov/recalls" }],
      },
    },
  ],
};

const CHECKED_ON = "2026-12-12";

function recallEquipment(body) {
  return {
    id: body.id,
    name: body.id === "eq-2" ? "Backup Truck" : "Work Truck",
    last_checked: CHECKED_ON,
    recheck: {
      due: false,
      last_checked: CHECKED_ON,
      next: "2027-03-12",
      note: "Last checked: 2026-12-12. Next recheck after 2027-03-12.",
    },
  };
}

function recallResult(body) {
  if (body.id === "eq-2") {
    const result = cpscRecallResult();
    result.last_checked = CHECKED_ON;
    result.equipment = recallEquipment(body);
    return result;
  }
  return {
    agency: "NHTSA",
    online: true,
    sent: true,
    checked_at: "2026-12-12T00:00:00+00:00",
    last_checked: CHECKED_ON,
    equipment: recallEquipment(body),
    message: "NHTSA returned 1 recall campaign(s).",
    urgent_warning: null,
    all_campaigns: null,
    count: 1,
    results: [
      {
        agency: "NHTSA",
        id: "21V986000",
        title: "POWER TRAIN",
        component: "POWER TRAIN",
        date: "2021-12-16",
        summary: "The driveshaft may fracture.",
        consequence: "A loss of drive power can increase the risk of a crash.",
        remedy: "Dealers will inspect and repair the driveshaft.",
        url: "https://www.nhtsa.gov/recalls?nhtsaId=21V986000",
        urgent: false,
        urgent_note: "",
      },
    ],
    query: {
      summary: "2021 Ford F-150",
      url: "https://api.nhtsa.gov/recalls/recallsByVehicle",
    },
    links: [],
    notice: "This check uses public recall data.",
  };
}

function urgentNhtsaRecallResult(body) {
  return {
    agency: "NHTSA",
    online: true,
    sent: true,
    checked_at: "2026-12-12T00:00:00+00:00",
    last_checked: CHECKED_ON,
    equipment: recallEquipment(body),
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
    count: 12,
    results: Array.from({ length: 10 }, (_, index) => ({
      agency: "NHTSA",
      id: "21V9860" + String(index).padStart(2, "0"),
      title: "POWER TRAIN",
      component: "POWER TRAIN",
      date: "2021-12-16",
      summary: "The driveshaft may fracture.",
      consequence: "A loss of drive power can increase the risk of a crash.",
      remedy: "Dealers will inspect and repair the driveshaft.",
      url:
        "https://www.nhtsa.gov/recalls?nhtsaId=21V9860" +
        String(index).padStart(2, "0"),
      urgent: index === 0,
      urgent_note: index === 0 ? "NHTSA says: do not drive this vehicle." : "",
    })),
    query: {
      summary: "2021 Ford F-150",
      url: "https://api.nhtsa.gov/recalls/recallsByVehicle",
    },
    links: [],
    notice: "This check uses public recall data.",
  };
}

function cpscRecallResult() {
  return {
    agency: "CPSC",
    online: true,
    sent: true,
    checked_at: "2026-12-12T00:00:00+00:00",
    message:
      "CPSC returned 4 recall notices for 2 products matching this make and model.",
    urgent_warning: {
      count: 2,
      message:
        "CPSC marked 2 recall notices urgent. " +
        "Official text says stop using this product. " +
        "Official text warns of burns.",
      url: "https://www.cpsc.gov/Recalls",
      label: "Official CPSC page",
    },
    count: 2,
    notice_count: 4,
    results: [
      {
        agency: "CPSC",
        id: "26407",
        title: "Generac Power Systems Recalls Portable Generators",
        component: "",
        date: "2026-04-16",
        summary: "The recalled generators include GP6500.",
        consequence: "The generators can overheat.",
        remedy: "Contact Generac for a free repair.",
        url: "https://www.cpsc.gov/Recalls/2026/Generac",
        urgent: false,
        urgent_note: "",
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
        component: "",
        date: "2022-11-10",
        summary: "The recalled generators include GP6500.",
        consequence: "The generators can overheat.",
        remedy: "Contact Generac for a free repair.",
        url: "https://www.cpsc.gov/Recalls/2023/Generac",
        urgent: false,
        urgent_note: "",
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
          {
            id: "19001",
            date: "2019-03-01",
            title: "Generac Recalls Portable Generators",
            url: "https://www.cpsc.gov/Recalls/2019/Generac",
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
  };
}

async function readJson(request) {
  let data = "";
  for await (const chunk of request) data += chunk;
  return data ? JSON.parse(data) : {};
}

function sendJson(response, payload) {
  response.writeHead(200, {
    "Cache-Control": "no-store",
    "Content-Type": "application/json",
  });
  response.end(JSON.stringify(payload));
}

async function serveStatic(pathname, response) {
  const relative = pathname === "/" ? "index.html" : pathname.replace(/^\/+/, "");
  const file = join(WEB_ROOT, relative);
  if (!file.startsWith(WEB_ROOT)) {
    response.writeHead(404);
    response.end("not found");
    return;
  }
  try {
    const data = await readFile(file);
    response.writeHead(200, {
      "Content-Type": CONTENT_TYPES[extname(file)] || "application/octet-stream",
    });
    response.end(data);
  } catch {
    response.writeHead(404);
    response.end("not found");
  }
}

async function startStudioServer() {
  const requests = [];
  let nhtsaChecks = 0;
  let releaseFirst;
  const firstGate = new Promise((resolve) => {
    releaseFirst = resolve;
  });
  const server = createServer(async (request, response) => {
    const url = new URL(request.url || "/", "http://127.0.0.1");
    try {
      if (url.pathname === "/v1/offgrid/mechanic" && request.method === "GET") {
        sendJson(response, snapshot);
        return;
      }
      if (
        url.pathname === "/v1/offgrid/mechanic/diagnose" &&
        request.method === "POST"
      ) {
        const body = await readJson(request);
        sendJson(response, {
          equipment: {
            id: body.id,
            name: body.id === "eq-2" ? "Backup Truck" : "Work Truck",
            kind: "vehicle",
          },
          symptom: body.symptom || "general inspection",
          stop: ["Stop if you smell fuel."],
          safety: ["Work in a ventilated area."],
          tools: ["Flashlight"],
          steps: [{ title: "Inspect", detail: "Look for damage." }],
          manual: "",
          manual_note: "",
          recall_banner: {
            status: "not_checked",
            tone: "info",
            title: "Recall check: not run",
            note: "No recall result is stored. Run a check with your consent to see the official result.",
          },
          references: [],
          disclaimer: "This is a safe first plan, not the full service manual.",
        });
        return;
      }
      if (
        url.pathname === "/v1/offgrid/mechanic/recalls" &&
        request.method === "POST"
      ) {
        const body = await readJson(request);
        requests.push(body);
        if (body.id === "eq-1") nhtsaChecks += 1;
        const result =
          body.id === "eq-1" && nhtsaChecks >= 3
            ? urgentNhtsaRecallResult(body)
            : recallResult(body);
        if (requests.length === 1) await firstGate;
        sendJson(response, result);
        return;
      }
      if (url.pathname === "/v1/offgrid/info") {
        sendJson(response, {
          app: "OffGrid Studio",
          workspace: "/tmp/offgrid",
          endpoint: "",
          model: "fake",
          agents: [],
          warnings: [],
        });
        return;
      }
      if (url.pathname === "/v1/offgrid/session") {
        sendJson(response, { required: false, authenticated: true });
        return;
      }
      if (url.pathname === "/v1/offgrid/models") {
        sendJson(response, { models: [] });
        return;
      }
      if (url.pathname === "/v1/offgrid/home") {
        sendJson(response, {
          available: false,
          connected: false,
          devices: [],
          recipes: [],
          warnings: [],
          policy: "read-only",
          defaults: {},
        });
        return;
      }
      if (url.pathname === "/v1/offgrid/phone") {
        sendJson(response, { available: false, running: false, paired: 0 });
        return;
      }
      if (url.pathname === "/v1/offgrid/fleet") {
        sendJson(response, { enabled: false, peers: [] });
        return;
      }
      if (url.pathname.startsWith("/v1/")) {
        sendJson(response, {});
        return;
      }
      await serveStatic(url.pathname, response);
    } catch (error) {
      response.writeHead(500, { "Content-Type": "text/plain" });
      response.end(String(error));
    }
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  return {
    url: `http://127.0.0.1:${server.address().port}`,
    requests,
    reset() {
      requests.length = 0;
    },
    releaseFirst,
    close() {
      releaseFirst();
      return new Promise((resolve) => server.close(resolve));
    },
  };
}

const browserPath = await findBrowser();
const browserMissing = !browserPath;
const webSocketMissing = typeof WebSocket !== "function";
if (process.env.CI && (browserMissing || webSocketMissing)) {
  throw new Error(
    "CI needs Chrome or Edge and Node with built-in WebSocket support"
  );
}
const skip = browserMissing
  ? "no Edge or Chrome installation found"
  : webSocketMissing
    ? "Node with built-in WebSocket support is required"
    : false;

test(
  "Studio recall flow covers Cancel, switch, double-click, NHTSA warnings and CPSC groups",
  { skip, timeout: BROWSER_TEST_TIMEOUT_MS },
  async () => {
    const studio = await startStudioServer();
    let browser = null;
    try {
      browser = await startBrowser(browserPath);
      const { cdp } = browser;
      const isVisible = (selector) =>
        evaluate(
          cdp,
          `(() => {
            const element = document.querySelector(${JSON.stringify(selector)});
            return Boolean(element && !element.hidden);
          })()`,
        );
      const click = (selector) =>
        evaluate(
          cdp,
          `document.querySelector(${JSON.stringify(selector)}).click(); true`,
        );
      const setTarget = (ident) =>
        evaluate(
          cdp,
          `(() => {
            const element = document.querySelector("#offgrid-mechanic-target");
            element.value = ${JSON.stringify(ident)};
            element.dispatchEvent(new Event("change", { bubbles: true }));
            return element.value;
          })()`,
        );
      const checkAgree = () =>
        evaluate(
          cdp,
          `(() => {
            const element = document.querySelector("#offgrid-mechanic-recall-agree");
            element.checked = true;
            element.dispatchEvent(new Event("change", { bubbles: true }));
            return element.checked;
          })()`,
        );
      const openConsent = async () => {
        await click("#offgrid-mechanic-recall");
        await waitFor("the recall consent panel", () =>
          isVisible("#offgrid-mechanic-recall-consent"),
        );
      };
      const sendCheck = async () => {
        await checkAgree();
        await waitFor("the enabled send button", () =>
          evaluate(
            cdp,
            `!document.querySelector("#offgrid-mechanic-recall-send").disabled`,
          ),
        );
        await click("#offgrid-mechanic-recall-send");
      };
      const resultText = () =>
        evaluate(
          cdp,
          `document.querySelector("#offgrid-mechanic-recall-result").textContent`,
        );
      const recheckText = (id) =>
        evaluate(
          cdp,
          `document.querySelector('[data-mechanic-id="${id}"] .offgrid-mechanic-recheck').textContent`,
        );
      const badgeText = (id) =>
        evaluate(
          cdp,
          `(() => {
            const badge = document.querySelector('[data-mechanic-id="${id}"] .offgrid-mechanic-recall-badge');
            return badge ? badge.textContent : "";
          })()`,
        );
      const mechanicStatusText = () =>
        evaluate(
          cdp,
          `document.querySelector("#offgrid-mechanic-status").textContent`,
        );
      const resultGroups = () =>
        evaluate(
          cdp,
          `(() => {
            const root = document.querySelector("#offgrid-mechanic-recall-result");
            const rows = [...root.querySelectorAll(".offgrid-mechanic-recall-results > li")];
            return rows.map((row) => ({
              text: row.textContent,
              id: (row.querySelector(":scope > strong") || {}).textContent || "",
              links: [...row.querySelectorAll("a")].map((link) => link.href),
              notices: [
                ...row.querySelectorAll(".offgrid-mechanic-recall-notices li"),
              ].map((item) => ({
                text: item.textContent,
                links: [...item.querySelectorAll("a")].map((link) => link.href),
              })),
            }));
          })()`,
        );
      const installProbe = () =>
        evaluate(
          cdp,
          `(() => {
            if (window.__recallProbeInstalled) return true;
            window.__recallProbeInstalled = true;
            window.__recallFetches = 0;
            window.__recallJsonReads = 0;
            const originalFetch = window.fetch;
            window.fetch = async (...args) => {
              const url = String(args[0]);
              const isRecall = url.includes("/v1/offgrid/mechanic/recalls");
              if (isRecall) window.__recallFetches += 1;
              const response = await originalFetch(...args);
              if (isRecall) {
                const originalJson = response.json.bind(response);
                response.json = async () => {
                  const data = await originalJson();
                  window.__recallJsonReads += 1;
                  return data;
                };
              }
              return response;
            };
            return true;
          })()`,
        );
      const resetProbe = () =>
        evaluate(
          cdp,
          `(() => {
            window.__recallFetches = 0;
            window.__recallJsonReads = 0;
            return true;
          })()`,
        );
      const probe = () =>
        evaluate(
          cdp,
          `({
            fetches: window.__recallFetches,
            jsonReads: window.__recallJsonReads,
          })`,
        );

      await cdp.send("Page.navigate", { url: studio.url });
      // offgrid.min.js is deferred, so the toggle exists before its click
      // handler is attached.  Wait for load before clicking it.
      await waitFor(
        "the Studio page",
        () =>
          evaluate(
            cdp,
            `document.readyState === "complete" && Boolean(document.querySelector("#offgrid-mechanic-toggle"))`,
          ),
        45000,
      );
      await click("#offgrid-mechanic-toggle");
      await waitFor(
        "the equipment list",
        () =>
          evaluate(
            cdp,
            `document.querySelectorAll("#offgrid-mechanic-target option").length === 2`,
          ),
        45000,
      );
      assert.match(await mechanicStatusText(), /1 recheck due/);
      assert.match(await recheckText("eq-1"), /Recheck due/);
      assert.match(await recheckText("eq-2"), /Next recheck after 2027-03-01/);
      await click("#offgrid-mechanic-diagnose");
      await waitFor("the first diagnosis plan", () =>
        isVisible("#offgrid-mechanic-plan"),
      );
      const initialBanner = await evaluate(
        cdp,
        `document.querySelector("#offgrid-mechanic-plan .offgrid-mechanic-recall-banner").textContent`,
      );
      assert.match(initialBanner, /Recall check: not run/);
      assert.match(initialBanner, /No recall result is stored/);
      await installProbe();

      await resetProbe();
      await openConsent();
      await click("#offgrid-mechanic-recall-cancel");
      await waitFor("the consent panel to close", async () => {
        return !(await isVisible("#offgrid-mechanic-recall-consent"));
      });
      assert.equal(await isVisible("#offgrid-mechanic-recall-result"), false);
      assert.equal(studio.requests.length, 0, "Cancel sends no request");
      assert.equal((await probe()).fetches, 0, "Cancel sends no fetch");

      studio.reset();
      await resetProbe();
      await setTarget("eq-1");
      await openConsent();
      await sendCheck();
      await waitFor("the first recall request", () => studio.requests.length === 1);
      assert.equal(studio.requests[0].id, "eq-1");
      assert.equal(
        await evaluate(
          cdp,
          `document.querySelector("#offgrid-mechanic-recall-cancel").disabled`,
        ),
        true,
        "Cancel is disabled while a check runs",
      );
      assert.equal(
        await evaluate(
          cdp,
          `document.querySelector("#offgrid-mechanic-recall-send").disabled`,
        ),
        true,
        "Send is disabled while a check runs",
      );
      await setTarget("eq-2");
      studio.releaseFirst();
      await waitFor("the stale response to be read", async () => {
        return (await probe()).jsonReads === 1;
      });
      assert.equal(
        await isVisible("#offgrid-mechanic-recall-result"),
        false,
        "a stale response stays hidden after the item switch",
      );
      assert.match(
        await recheckText("eq-1"),
        /Last checked: 2026-12-12/,
        "a completed check updates the saved item even when its result is stale",
      );
      assert.match(
        await badgeText("eq-1"),
        /1 recall/,
        "a completed check adds a list badge",
      );
      assert.equal(
        await evaluate(
          cdp,
          `Boolean(document.querySelector('[data-mechanic-id="eq-2"] .offgrid-mechanic-recall-badge'))`,
        ),
        false,
        "a badge appears only after a check for that item",
      );
      assert.doesNotMatch(await mechanicStatusText(), /recheck due/);

      await openConsent();
      await sendCheck();
      await waitFor("the second recall request", () => studio.requests.length === 2);
      assert.equal(studio.requests[1].id, "eq-2");
      await waitFor("the second result", () =>
        isVisible("#offgrid-mechanic-recall-result"),
      );
      assert.match(
        await resultText(),
        /Generac Power Systems Recalls Portable Generators/,
      );
      assert.match(
        await recheckText("eq-2"),
        /Last checked: 2026-12-12/,
      );
      assert.match(
        await recheckText("eq-2"),
        /Next recheck after 2027-03-12/,
      );
      const warningText = await evaluate(
        cdp,
        `document.querySelector(".offgrid-mechanic-recall-warning").textContent`,
      );
      assert.match(warningText, /CPSC marked 2 recall notices urgent/);
      assert.match(warningText, /Official CPSC page/);
      const warningHtml = await evaluate(
        cdp,
        `document.querySelector(".offgrid-mechanic-recall-warning").innerHTML`,
      );
      assert.match(warningHtml, /https:\/\/www\.cpsc\.gov\/Recalls/);
      const warningFirst = await evaluate(
        cdp,
        `(() => {
          const warning = document.querySelector(".offgrid-mechanic-recall-warning");
          const results = document.querySelector(".offgrid-mechanic-recall-results");
          return Boolean(
            warning &&
              results &&
              warning.compareDocumentPosition(results) &
                Node.DOCUMENT_POSITION_FOLLOWING
          );
        })()`,
      );
      assert.equal(warningFirst, true, "the CPSC warning is before the results");
      const groups = await resultGroups();
      assert.deepEqual(
        groups.map((group) => group.id),
        ["26407", "23040"],
        "product groups are newest first",
      );
      assert.equal(groups[0].notices.length, 0);
      assert.equal(groups[1].notices.length, 2);
      assert.match(groups[1].text, /Earlier official notices:/);
      assert.doesNotMatch(groups[1].text, /All official notices:/);
      assert.match(groups[1].notices[0].text, /21173/);
      assert.match(groups[1].notices[1].text, /19001/);
      assert.ok(
        groups[1].notices[0].links.includes(
          "https://www.cpsc.gov/Recalls/2021/Generac",
        ),
        "the 2021 notice links to its official page",
      );
      assert.ok(
        groups[1].notices[1].links.includes(
          "https://www.cpsc.gov/Recalls/2019/Generac",
        ),
        "the 2019 notice links to its official page",
      );
      assert.ok(
        groups[1].text.indexOf("23040") < groups[1].text.indexOf("21173"),
        "the newest notice is before the 2021 notice",
      );
      assert.ok(
        groups[1].text.indexOf("21173") < groups[1].text.indexOf("19001"),
        "the 2021 notice is before the 2019 notice",
      );
      const officialLinks = groups.flatMap((group) => group.links);
      for (const url of [
        "https://www.cpsc.gov/Recalls/2026/Generac",
        "https://www.cpsc.gov/Recalls/2023/Generac",
        "https://www.cpsc.gov/Recalls/2021/Generac",
        "https://www.cpsc.gov/Recalls/2019/Generac",
      ]) {
        assert.ok(officialLinks.includes(url), `missing official link ${url}`);
      }
      assert.equal(
        officialLinks.filter(
          (url) => url === "https://www.cpsc.gov/Recalls/2019/Generac",
        ).length,
        1,
      );
      assert.equal(
        officialLinks.filter(
          (url) => url === "https://www.cpsc.gov/Recalls/2023/Generac",
        ).length,
        1,
        "the newest notice link appears once",
      );
      assert.equal((await probe()).fetches, 2);

      studio.reset();
      await resetProbe();
      await openConsent();
      await checkAgree();
      await waitFor("the enabled send button", () =>
        evaluate(
          cdp,
          `!document.querySelector("#offgrid-mechanic-recall-send").disabled`,
        ),
      );
      await evaluate(
        cdp,
        `(() => {
          const button = document.querySelector("#offgrid-mechanic-recall-send");
          button.click();
          button.dispatchEvent(new MouseEvent("click", { bubbles: true }));
          return true;
        })()`,
      );
      await waitFor("one recall fetch", async () => {
        return (await probe()).fetches === 1;
      });
      await waitFor("the double-click result", () =>
        isVisible("#offgrid-mechanic-recall-result"),
      );
      assert.equal(
        (await probe()).fetches,
        1,
        "a double-click sends only one request",
      );
      assert.equal(studio.requests.length, 1);
      assert.match(
        await resultText(),
        /Generac Power Systems Recalls Portable Generators/,
      );

      studio.reset();
      await resetProbe();
      await setTarget("eq-1");
      await openConsent();
      await sendCheck();
      await waitFor("the visible NHTSA result", () =>
        isVisible("#offgrid-mechanic-recall-result"),
      );
      assert.match(await resultText(), /21V986000/);
      assert.match(await resultText(), /POWER TRAIN/);
      assert.match(await recheckText("eq-1"), /Next recheck after 2027-03-12/);
      assert.doesNotMatch(await mechanicStatusText(), /recheck due/);
      assert.match(await badgeText("eq-1"), /1 recall/);
      await click("#offgrid-mechanic-diagnose");
      await waitFor("the diagnosis plan", () =>
        isVisible("#offgrid-mechanic-plan"),
      );
      const planBanner = await evaluate(
        cdp,
        `document.querySelector("#offgrid-mechanic-plan .offgrid-mechanic-recall-banner").textContent`,
      );
      assert.match(planBanner, /1 recall found/);
      assert.match(planBanner, /not saved/);

      await openConsent();
      await sendCheck();
      await waitFor("the follow-up recall request", () =>
        studio.requests.length === 2,
      );
      await waitFor("the follow-up result", () =>
        isVisible("#offgrid-mechanic-recall-result"),
      );
      assert.match(await resultText(), /NHTSA says: do not drive this vehicle/);
      const nhtsaWarningText = await evaluate(
        cdp,
        `document.querySelector(".offgrid-mechanic-recall-warning").textContent`,
      );
      assert.match(nhtsaWarningText, /NHTSA marked 2 recall campaigns urgent/);
      assert.match(nhtsaWarningText, /do not drive this vehicle/);
      assert.match(nhtsaWarningText, /park this vehicle outside/);
      assert.match(nhtsaWarningText, /Official NHTSA page/);
      const nhtsaWarningHtml = await evaluate(
        cdp,
        `document.querySelector(".offgrid-mechanic-recall-warning").innerHTML`,
      );
      assert.match(nhtsaWarningHtml, /https:\/\/www\.nhtsa\.gov\/recalls/);
      assert.doesNotMatch(nhtsaWarningHtml, /nhtsaId=/);
      const nhtsaAllCampaigns = await evaluate(
        cdp,
        `(() => {
          const link = document.querySelector(".offgrid-mechanic-recall-more a");
          return link ? { text: link.textContent, href: link.href } : null;
        })()`,
      );
      assert.deepEqual(
        nhtsaAllCampaigns,
        {
          text: "All campaigns on NHTSA",
          href: "https://www.nhtsa.gov/recalls",
        },
        "the NHTSA all-campaigns link is present",
      );
      const nhtsaBeforeResults = await evaluate(
        cdp,
        `(() => {
          const more = document.querySelector(".offgrid-mechanic-recall-more");
          const results = document.querySelector(".offgrid-mechanic-recall-results");
          return Boolean(
            more &&
              results &&
              more.compareDocumentPosition(results) &
                Node.DOCUMENT_POSITION_FOLLOWING
          );
        })()`,
      );
      assert.equal(
        nhtsaBeforeResults,
        true,
        "the NHTSA all-campaigns link is before the results",
      );
      assert.match(await badgeText("eq-1"), /Urgent recall/);
      const updatedBanner = await evaluate(
        cdp,
        `document.querySelector("#offgrid-mechanic-plan .offgrid-mechanic-recall-banner").textContent`,
      );
      assert.match(updatedBanner, /Urgent recall warning/);
      assert.match(updatedBanner, /not saved/);

      await cdp.send("Page.navigate", { url: studio.url });
      await waitFor(
        "the reloaded Studio page",
        () =>
          evaluate(
            cdp,
            `document.readyState === "complete" && Boolean(document.querySelector("#offgrid-mechanic-toggle"))`,
          ),
        45000,
      );
      await click("#offgrid-mechanic-toggle");
      await waitFor(
        "the reloaded equipment list",
        () =>
          evaluate(
            cdp,
            `document.querySelectorAll("#offgrid-mechanic-target option").length === 2`,
          ),
        45000,
      );
      assert.equal(
        await evaluate(
          cdp,
          `Boolean(document.querySelector(".offgrid-mechanic-recall-badge"))`,
        ),
        false,
        "recall badges are not saved",
      );
    } finally {
      try {
        if (browser) await browser.close();
      } finally {
        await studio.close();
      }
    }
  },
);
