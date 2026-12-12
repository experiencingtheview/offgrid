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

function recallResult(body) {
  if (body.id === "eq-2") {
    return cpscRecallResult();
  }
  return {
    agency: "NHTSA",
    online: true,
    sent: true,
    checked_at: "2026-12-12T00:00:00+00:00",
    message: "NHTSA returned 1 recall campaign(s).",
    urgent_warning: null,
    all_campaigns: null,
    count: 1,
    results: [
      {
        agency: "NHTSA",
        id: "21V986000",
        title: "Recall for " + body.id,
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

function cpscRecallResult() {
  return {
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
        url.pathname === "/v1/offgrid/mechanic/recalls" &&
        request.method === "POST"
      ) {
        const body = await readJson(request);
        requests.push(body);
        if (requests.length === 1) await firstGate;
        sendJson(response, recallResult(body));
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
  "Studio recall flow covers Cancel, item switch, double-click and CPSC groups",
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
      await waitFor(
        "the Studio page",
        () =>
          evaluate(
            cdp,
            `Boolean(document.querySelector("#offgrid-mechanic-toggle"))`,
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
      assert.match(await resultText(), /Recall for eq-1/);
    } finally {
      try {
        if (browser) await browser.close();
      } finally {
        await studio.close();
      }
    }
  },
);
