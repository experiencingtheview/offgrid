import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { createHub } from "../server.mjs";
import { BLOCKED_CODES } from "../js/state.js";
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
  "a stale command from the UI is refused and audited once",
  { skip, timeout: BROWSER_TEST_TIMEOUT_MS },
  async () => {
    const dir = await mkdtemp(join(tmpdir(), "rv-hub-stale-ui-"));
    const hub = await createHub({
      dataDir: dir,
      tickMs: 100,
      adapter: {
        name: "stale-ui",
        async read() {
          return {};
        },
        async write() {},
      },
    });
    let browser = null;
    try {
      await new Promise((resolve) => hub.server.listen(0, "127.0.0.1", resolve));
      const base = `http://127.0.0.1:${hub.server.address().port}`;
      browser = await startBrowser(browserPath);
      const { cdp } = browser;
      const state = async () => (await fetch(`${base}/api/state`)).json();
      const staleCount = async () =>
        (await state()).events.filter(
          (event) => event.code === BLOCKED_CODES.telemetryStale,
        ).length;
      const text = (selector) =>
        evaluate(
          cdp,
          `document.querySelector(${JSON.stringify(selector)})?.textContent || ''`,
        );

      await cdp.send("Page.navigate", { url: base });
      await waitFor("the stale adapter dashboard", async () => {
        return (await text("body")).includes("ADAPTER STALE");
      });

      const before = await state();
      await evaluate(
        cdp,
        `document.querySelector('[data-action="toggle-shore"]').click(); true`,
      );
      await waitFor("the stale refusal event", async () => {
        return (await staleCount()) === 1;
      });
      await waitFor("the refusal in the status bar", async () => {
        return (await text("#transport-status")).includes(
          "adapter telemetry is stale",
        );
      });
      await new Promise((resolve) => setTimeout(resolve, 300));
      assert.equal(
        await staleCount(),
        1,
        "one stale click must add exactly one audit event",
      );
      const after = await state();
      assert.equal(after.power.shoreConnected, before.power.shoreConnected);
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
