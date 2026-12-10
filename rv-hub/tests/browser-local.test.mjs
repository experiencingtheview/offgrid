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
  startBrowser,
  waitFor,
} from "./browser-cdp.mjs";

const browserPath = await findBrowser();
const skip = !browserPath
  ? "no Edge or Chrome installation found"
  : typeof WebSocket !== "function"
    ? "Node with built-in WebSocket support is required"
    : false;

test(
  "the offline local demo still applies commands",
  { skip, timeout: BROWSER_TEST_TIMEOUT_MS },
  async () => {
    const dir = await mkdtemp(join(tmpdir(), "rv-hub-local-"));
    const hub = await createHub({ dataDir: dir, tickMs: 0 });
    let browser = null;
    try {
      await new Promise((resolve) => hub.server.listen(0, "127.0.0.1", resolve));
      const base = `http://127.0.0.1:${hub.server.address().port}`;
      browser = await startBrowser(browserPath);
      const { cdp } = browser;
      const text = (selector) =>
        evaluate(
          cdp,
          `document.querySelector(${JSON.stringify(selector)})?.textContent || ''`,
        );

      await cdp.send("Page.navigate", { url: base });
      await waitFor("the server dashboard", async () => {
        return (await text("#transport-status")) === "Hub server · local";
      });
      assert.equal(await text("#shore-state"), "Off");

      await hub.close();
      await waitFor("the offline local demo", async () => {
        return (await text("#transport-status")).includes("local demo");
      });

      await evaluate(
        cdp,
        `document.querySelector("#shore-toggle").click(); true`,
      );
      await waitFor("the local shore action", async () => {
        return (await text("#shore-state")) === "Connected";
      });
      await waitFor("the local audit event", async () => {
        return (await text("#event-list")).includes("Shore power connected.");
      });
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
