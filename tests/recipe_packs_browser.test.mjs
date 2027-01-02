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

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const WEB_ROOT = join(ROOT, "offgrid", "web");
const CONTENT_TYPES = {
  ".css": "text/css; charset=utf-8",
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".json": "application/json",
  ".svg": "image/svg+xml",
};

const PACK = {
  id: "freezer",
  title: "Freezer",
  subtitle: "Protect frozen food when power or weather turns",
  summary: "A warm-freezer alert with a 10-minute delay.",
  explanation:
    "Uses a freezer temperature sensor in degrees Fahrenheit. This pack is a guide and rehearsal.",
  prerequisites: [
    {
      id: "freezer-sensor",
      label: "Freezer temperature sensor",
      detail: "A temperature sensor in Home Assistant that reports degrees Fahrenheit.",
      required: true,
    },
  ],
  safe_defaults: [
    {
      id: "warm-alert",
      label: "Warm freezer warning",
      value: "Above 8°F (-13°C) for 10 minutes",
      why: "Leaves a margin below a normal freezer.",
    },
  ],
  recipes: [
    {
      id: "freezer-too-warm",
      fixed_recipe: "freezer-too-warm",
      title: "Freezer too warm",
      trigger: "Freezer temperature stays above 8°F (-13°C) for 10 minutes.",
      action: 'Show a notification: "Freezer too warm."',
      explanation: "This is the same outcome as the Home tab card.",
    },
  ],
  rehearsal: {
    title: "Warm freezer check",
    intro: "The example shows a warm freezer that has stayed above the limit.",
    inputs: [
      {
        key: "freezer_temp_f",
        label: "Freezer temperature",
        unit: "°F",
        kind: "number",
        default: 10,
        min: -40,
        max: 120,
        step: 1,
      },
      {
        key: "warm_minutes",
        label: "Minutes above 8°F",
        unit: "min",
        kind: "number",
        default: 12,
        min: 0,
        max: 720,
        step: 1,
      },
    ],
    outcomes: [],
  },
};

const HOME_STATUS = {
  available: true,
  connected: false,
  policy: "read-only",
  devices: [],
  warnings: [],
  token_present: false,
  recipes: [
    {
      id: "freezer-too-warm",
      title: "Freezer too warm",
      action: "Create an alert in Home Assistant",
      available: true,
      reason: "",
      preview: 'Create an alert in Home Assistant for "Freezer too warm" In "cabin".',
      home: "cabin",
      entity: "sensor.freezer_temperature",
      entity_id: "sensor.freezer_temperature",
      entity_name: "Freezer temperature",
      candidates: [],
      selection_required: false,
      automation_id: "offgrid_freezer_too_warm",
      enabled: false,
      automation_state: "missing",
      last_checked: null,
    },
  ],
  defaults: { url: "http://homeassistant.local:8123", name: "home" },
  undo: { available: false },
};

function sendJson(response, payload, status = 200) {
  response.writeHead(status, {
    "Content-Type": "application/json",
    "Cache-Control": "no-store",
  });
  response.end(JSON.stringify(payload));
}

async function readJson(request) {
  let data = "";
  for await (const chunk of request) data += chunk;
  return data ? JSON.parse(data) : {};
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

function rehearse(body) {
  const temp = Number(body?.inputs?.freezer_temp_f);
  const minutes = Number(body?.inputs?.warm_minutes);
  const triggered = temp > 8 && minutes >= 10;
  return {
    ok: true,
    pack: { id: "freezer", title: "Freezer", subtitle: PACK.subtitle },
    rehearsal: PACK.rehearsal.title,
    inputs: [
      {
        key: "freezer_temp_f",
        label: "Freezer temperature",
        value: temp,
        text: `${temp} °F`,
        note: "",
      },
      {
        key: "warm_minutes",
        label: "Minutes above 8°F",
        value: minutes,
        text: `${minutes} min`,
        note: "",
      },
    ],
    outcomes: [
      {
        recipe_id: "freezer-too-warm",
        title: "Freezer too warm",
        triggered,
        checks: [
          { check: "Freezer temperature is above 8°F", met: temp > 8 },
          { check: "Freezer stays warm for at least 10 minutes", met: minutes >= 10 },
        ],
        result: triggered
          ? 'Home Assistant would show a notification: "Freezer too warm."'
          : "No freezer notification would be shown.",
        explanation: "Both checks must pass.",
      },
    ],
    triggered: triggered ? 1 : 0,
    triggered_total: 1,
    writes: [],
    nothing_changes: true,
    note: "Rehearsal only. Nothing was sent to Home Assistant or any device, and nothing was saved.",
    privacy: "Recipe packs work offline.",
  };
}

async function startServer() {
  const rehearsals = [];
  const writes = [];
  const server = createServer(async (request, response) => {
    const url = new URL(request.url || "/", "http://127.0.0.1");
    try {
      if (url.pathname === "/v1/offgrid/info") {
        sendJson(response, {
          app: "OffGrid Studio",
          workspace: "/tmp/offgrid",
          endpoint: "http://127.0.0.1:8080/v1",
          model: "fake",
          agents: [
            { key: "coder", name: "coder", title: "writes", custom: false },
          ],
          warnings: [],
        });
        return;
      }
      if (url.pathname === "/v1/offgrid/session") {
        sendJson(response, { required: false, authenticated: false });
        return;
      }
      if (url.pathname === "/v1/offgrid/models") {
        sendJson(response, { models: [], warnings: [] });
        return;
      }
      if (url.pathname === "/v1/offgrid/home") {
        sendJson(response, HOME_STATUS);
        return;
      }
      if (
        (url.pathname === "/v1/offgrid/home/recipes/enable" ||
          url.pathname === "/v1/offgrid/home/recipes/remove") &&
        request.method === "POST"
      ) {
        const body = await readJson(request);
        writes.push({ path: url.pathname, body });
        sendJson(response, { ok: true });
        return;
      }
      if (url.pathname === "/v1/offgrid/home/packs" && request.method === "GET") {
        sendJson(response, {
          ok: true,
          version: 1,
          packs: [PACK],
          note: "Rehearsal only. Nothing was sent to Home Assistant or any device, and nothing was saved.",
          privacy: "Recipe packs work offline.",
        });
        return;
      }
      if (
        url.pathname === "/v1/offgrid/home/packs/rehearse" &&
        request.method === "POST"
      ) {
        const body = await readJson(request);
        rehearsals.push(body);
        sendJson(response, rehearse(body));
        return;
      }
      if (url.pathname.startsWith("/v1/")) {
        sendJson(response, { error: { message: "not found" } }, 404);
        return;
      }
      await serveStatic(url.pathname, response);
    } catch (error) {
      sendJson(response, { error: { message: String(error) } }, 500);
    }
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const port = server.address().port;
  return {
    url: `http://127.0.0.1:${port}/`,
    rehearsals,
    writes,
    close: () =>
      new Promise((resolve) => {
        server.closeAllConnections?.();
        server.close(resolve);
      }),
  };
}

const browserPath = await findBrowser();
const skip = browserPath
  ? typeof WebSocket !== "function"
    ? "Node with built-in WebSocket support is required"
    : false
  : "no Edge or Chrome installation found";

test(
  "Studio Home recipe packs open and rehearse in the browser",
  { skip, timeout: BROWSER_TEST_TIMEOUT_MS },
  async () => {
    const studio = await startServer();
    let browser = null;
    try {
      browser = await startBrowser(browserPath);
      const { cdp } = browser;
      await cdp.send("Page.navigate", { url: studio.url });
      await waitFor("the Studio page", () =>
        evaluate(
          cdp,
          'document.readyState === "complete" && Boolean(document.querySelector("#offgrid-home-toggle"))',
        ),
      );
      await waitFor("the Studio badge", () =>
        evaluate(
          cdp,
          'document.querySelector("#offgrid-status").textContent === "ready"',
        ),
      );
      // The first SvelteKit navigation ends with reset_focus(), which calls
      // document.body.focus(), and the chat input focuses itself on mount.
      // Wait for the chat screen and then for document.activeElement to stay
      // quiet for 300 ms, because focus can keep moving briefly after the
      // textarea first appears. This keeps startup focus changes from racing
      // the fixed-card focus checks below.
      await waitFor("the Studio chat focus to settle", () =>
        evaluate(
          cdp,
          `(async () => {
            const app = document.querySelector("#offgrid-badge")?.previousElementSibling;
            if (!app || !app.querySelector("textarea")) return false;
            let last = document.activeElement;
            let stableSince = performance.now();
            while (performance.now() - stableSince < 300) {
              await new Promise((resolve) => setTimeout(resolve, 50));
              if (document.activeElement !== last) {
                last = document.activeElement;
                stableSince = performance.now();
              }
            }
            return true;
          })()`,
        ),
      );
      await evaluate(
        cdp,
        'document.querySelector("#offgrid-home-toggle").click(); true',
      );
      await waitFor("the recipe pack list", () =>
        evaluate(
          cdp,
          'Boolean(document.querySelector("#offgrid-home-pack-list button[data-pack-open=\\"freezer\\"]"))',
        ),
      );
      const listText = await evaluate(
        cdp,
        'document.querySelector("#offgrid-home-pack-list").textContent',
      );
      assert.match(listText, /Freezer/);
      assert.match(listText, /Open pack/);
      await evaluate(
        cdp,
        'document.querySelector("#offgrid-home-pack-list button[data-pack-open=\\"freezer\\"]").click(); true',
      );
      await waitFor("the pack detail", () =>
        evaluate(
          cdp,
          '!document.querySelector("#offgrid-home-pack-detail").hidden && Boolean(document.querySelector("#offgrid-home-pack-detail button[data-pack-rehearse]"))',
        ),
      );
      const detailText = await evaluate(
        cdp,
        'document.querySelector("#offgrid-home-pack-detail").textContent',
      );
      for (const marker of [
        "Prerequisites",
        "Safe defaults",
        "Recipes",
        "Run rehearsal",
        "does not enable automations",
        "Show fixed Home card",
        "the pack never writes",
      ]) {
        assert.ok(detailText.includes(marker), `missing ${marker}`);
      }

      await waitFor("the fixed Home recipe card", () =>
        evaluate(
          cdp,
          'Boolean(document.querySelector("#offgrid-home-recipe-list .offgrid-recipe[data-recipe=\\"freezer-too-warm\\"] button[data-recipe-enable]"))',
        ),
      );
      await evaluate(
        cdp,
        'document.querySelector("#offgrid-home-pack-detail button[data-pack-fixed-card=\\"freezer-too-warm\\"]").click(); true',
      );
      await waitFor("the highlighted fixed Home card", () =>
        evaluate(
          cdp,
          'Boolean(document.querySelector("#offgrid-home-recipe-list .offgrid-recipe[data-recipe=\\"freezer-too-warm\\"].offgrid-recipe-target"))',
        ),
      );
      const fixedCard = await evaluate(
        cdp,
        `(() => {
          const card = document.querySelector('#offgrid-home-recipe-list .offgrid-recipe[data-recipe="freezer-too-warm"]');
          const active = document.activeElement;
          return {
            target: card.classList.contains('offgrid-recipe-target'),
            focused: Boolean(active && active.closest('.offgrid-recipe') === card),
            button: active ? active.textContent : '',
            status: document.querySelector('#offgrid-home-pack-status').textContent,
          };
        })()`,
      );
      assert.equal(fixedCard.target, true);
      assert.equal(fixedCard.focused, true);
      assert.match(fixedCard.button, /Enable in cabin/);
      assert.match(fixedCard.status, /fixed Home card is highlighted above/);
      assert.equal(studio.writes.length, 0);

      await evaluate(
        cdp,
        `(() => {
          const card = document.querySelector('#offgrid-home-recipe-list .offgrid-recipe[data-recipe="freezer-too-warm"]');
          card.querySelector('button[data-recipe-enable]').disabled = true;
          document.querySelector('#offgrid-home-pack-detail button[data-pack-fixed-card="freezer-too-warm"]').click();
          return true;
        })()`,
      );
      await waitFor("the disabled fixed Home card focus", () =>
        evaluate(
          cdp,
          'Boolean(document.querySelector("#offgrid-home-recipe-list .offgrid-recipe[data-recipe=\\"freezer-too-warm\\"]") && document.activeElement === document.querySelector("#offgrid-home-recipe-list .offgrid-recipe[data-recipe=\\"freezer-too-warm\\"]"))',
        ),
      );
      const disabledCard = await evaluate(
        cdp,
        `(() => {
          const card = document.querySelector('#offgrid-home-recipe-list .offgrid-recipe[data-recipe="freezer-too-warm"]');
          const status = document.querySelector('#offgrid-home-pack-status').textContent;
          return {
            focused: document.activeElement === card,
            target: card.classList.contains('offgrid-recipe-target'),
            disabled: card.querySelector('button[data-recipe-enable]').disabled,
            status,
          };
        })()`,
      );
      assert.equal(disabledCard.focused, true);
      assert.equal(disabledCard.target, true);
      assert.equal(disabledCard.disabled, true);
      assert.match(disabledCard.status, /button is disabled/);
      assert.equal(studio.writes.length, 0);

      await evaluate(
        cdp,
        `(() => {
          document.querySelector('#offgrid-home-recipe-list').innerHTML = '';
          document.querySelector('#offgrid-home-pack-detail button[data-pack-fixed-card="freezer-too-warm"]').click();
          return true;
        })()`,
      );
      await waitFor("the reloaded fixed Home card highlight", () =>
        evaluate(
          cdp,
          'Boolean(document.querySelector("#offgrid-home-recipe-list .offgrid-recipe[data-recipe=\\"freezer-too-warm\\"].offgrid-recipe-target"))',
        ),
      );
      const reloadedCard = await evaluate(
        cdp,
        `(() => {
          const card = document.querySelector('#offgrid-home-recipe-list .offgrid-recipe[data-recipe="freezer-too-warm"]');
          const active = document.activeElement;
          return {
            target: card.classList.contains('offgrid-recipe-target'),
            focused: Boolean(active && active.closest('.offgrid-recipe') === card),
            activeTag: active ? active.tagName : '',
            activeClass: active ? String(active.className) : '',
            activeText: active ? String(active.textContent || '').slice(0, 40) : '',
            buttonDisabled: Boolean(card.querySelector('button[data-recipe-enable]')?.disabled),
          };
        })()`,
      );
      assert.equal(reloadedCard.target, true, JSON.stringify(reloadedCard));
      assert.equal(reloadedCard.focused, true, JSON.stringify(reloadedCard));
      assert.equal(studio.writes.length, 0);

      await evaluate(
        cdp,
        `(() => {
          const input = document.querySelector('[data-pack-input="freezer_temp_f"]');
          input.value = "6";
          return true;
        })()`,
      );
      await evaluate(
        cdp,
        'document.querySelector("#offgrid-home-pack-detail button[data-pack-rehearse]").click(); true',
      );
      await waitFor("the first rehearsal result", () =>
        evaluate(
          cdp,
          'Boolean(document.querySelector("#offgrid-home-pack-detail [data-pack-result] .offgrid-pack-outcome"))',
        ),
      );
      const firstResult = await evaluate(
        cdp,
        'document.querySelector("#offgrid-home-pack-detail [data-pack-result]").textContent',
      );
      assert.match(firstResult, /Would not trigger/);
      assert.match(firstResult, /Freezer temperature: 6 °F/);
      assert.match(firstResult, /Nothing was sent to Home Assistant/);
      assert.equal(studio.rehearsals.length, 1);
      assert.equal(studio.rehearsals[0].id, "freezer");
      assert.equal(studio.rehearsals[0].inputs.freezer_temp_f, 6);
      assert.equal(studio.rehearsals[0].inputs.warm_minutes, 12);

      await evaluate(
        cdp,
        `(() => {
          const input = document.querySelector('[data-pack-input="freezer_temp_f"]');
          input.value = "10";
          return true;
        })()`,
      );
      await evaluate(
        cdp,
        'document.querySelector("#offgrid-home-pack-detail button[data-pack-rehearse]").click(); true',
      );
      await waitFor("the triggered rehearsal result", () =>
        evaluate(
          cdp,
          'document.querySelector("#offgrid-home-pack-detail [data-pack-result]").textContent.includes("Would trigger")',
        ),
      );
      const secondResult = await evaluate(
        cdp,
        'document.querySelector("#offgrid-home-pack-detail [data-pack-result]").textContent',
      );
      assert.match(secondResult, /Would trigger/);
      assert.match(secondResult, /Freezer temperature: 10 °F/);
      assert.equal(studio.rehearsals.length, 2);
      assert.equal(studio.rehearsals[1].inputs.freezer_temp_f, 10);

      await evaluate(
        cdp,
        'document.querySelector("#offgrid-home-pack-detail button[data-pack-close]").click(); true',
      );
      await waitFor("the closed pack detail", () =>
        evaluate(
          cdp,
          'document.querySelector("#offgrid-home-pack-detail").hidden === true',
        ),
      );
      assert.equal(
        await evaluate(
          cdp,
          'document.querySelector("#offgrid-home-pack-list button[data-pack-open=\\"freezer\\"]").textContent',
        ),
        "Open pack",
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
