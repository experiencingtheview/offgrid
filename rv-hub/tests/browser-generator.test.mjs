import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { createHub } from "../server.mjs";
import {
  BROWSER_TEST_TIMEOUT_MS,
  evaluate,
  findBrowser,
  handleNextDialog,
  startBrowser,
  waitFor,
} from "./browser-cdp.mjs";

const AUTH_TOKEN = "browser-generator-token";
const CONFIRM_MESSAGE =
  "Start or stop the generator? This is a simulated control.";

async function clickGenerator(cdp, accept = true) {
  const dialog = handleNextDialog(cdp, { accept });
  await evaluate(cdp, `document.querySelector("#generator-toggle").click(); true`);
  return dialog;
}

const browserPath = await findBrowser();
const skip = !browserPath
  ? "no Edge or Chrome installation found"
  : typeof WebSocket !== "function"
    ? "Node with built-in WebSocket support is required"
    : false;

test(
  "the generator confirmation toggles the auto-mode API through the browser",
  { skip, timeout: BROWSER_TEST_TIMEOUT_MS },
  async () => {
    const dir = await mkdtemp(join(tmpdir(), "rv-hub-generator-"));
    const hub = await createHub({
      dataDir: dir,
      tickMs: 0,
      authToken: AUTH_TOKEN,
      authPin: null,
      publicOrigin: null,
      trustProxy: false,
    });
    let browser = null;
    try {
      await new Promise((resolve) => hub.server.listen(0, "127.0.0.1", resolve));
      const base = `http://127.0.0.1:${hub.server.address().port}`;
      browser = await startBrowser(browserPath);
      const { cdp } = browser;
      const open = () =>
        evaluate(cdp, "Boolean(document.querySelector('#auth-dialog')?.open)");
      const text = (selector) =>
        evaluate(
          cdp,
          `document.querySelector(${JSON.stringify(selector)})?.textContent || ''`,
        );
      const state = async () => {
        const response = await fetch(`${base}/api/state`, {
          headers: { "x-rv-hub-token": AUTH_TOKEN },
        });
        assert.equal(response.status, 200);
        return response.json();
      };
      const autoSelected = () =>
        evaluate(
          cdp,
          `document.querySelector('[data-mode="auto"]')?.getAttribute("aria-pressed")`,
        );

      await cdp.send("Page.navigate", { url: base });
      await waitFor("the auth dialog", open);
      await evaluate(
        cdp,
        `(() => {
          const input = document.querySelector("#auth-token");
          input.value = ${JSON.stringify(AUTH_TOKEN)};
          document.querySelector("#auth-form").requestSubmit();
          return true;
        })()`,
      );
      await waitFor("the unlocked dashboard", async () => !(await open()));
      await waitFor("the server transport", async () => {
        return (await text("#transport-status")) === "Hub server · local";
      });

      assert.equal((await state()).mode, "auto");
      assert.equal(await autoSelected(), "true");
      assert.equal(
        await text("#mode-note"),
        "Auto selects available sources and protects the battery.",
      );
      assert.equal(
        await evaluate(cdp, "document.querySelector('#generator-toggle').disabled"),
        false,
        "the generator control must be enabled in auto mode",
      );

      const first = await clickGenerator(cdp);
      assert.equal(first.type, "confirm");
      assert.equal(first.message, CONFIRM_MESSAGE);
      await waitFor("the running generator", async () => {
        return (await text("#generator-state")) === "Running";
      });
      const running = await state();
      assert.equal(running.mode, "auto");
      assert.equal(running.power.generatorOn, true);

      const canceled = await clickGenerator(cdp, false);
      assert.equal(canceled.type, "confirm");
      assert.equal(canceled.message, CONFIRM_MESSAGE);
      assert.equal((await state()).power.generatorOn, true);
      assert.equal(await autoSelected(), "true");
      assert.equal(await text("#generator-state"), "Running");

      const second = await clickGenerator(cdp);
      assert.equal(second.type, "confirm");
      assert.equal(second.message, CONFIRM_MESSAGE);
      await waitFor("the stopped generator", async () => {
        return (await text("#generator-state")) !== "Running";
      });
      const stopped = await state();
      assert.equal(stopped.mode, "auto");
      assert.equal(stopped.power.generatorOn, false);
      await waitFor("the stopped generator fuel text", async () => {
        return (
          (await text("#generator-state")) ===
          `${Math.round(stopped.power.fuelPct)}% fuel`
        );
      });
      assert.equal(await autoSelected(), "true");
    } finally {
      try {
        if (browser) await browser.close();
      } finally {
        await hub.close();
        await rm(dir, { recursive: true, force: true });
      }
    }
  },
);
