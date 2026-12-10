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
  handleNextDialog,
  startBrowser,
  waitFor,
} from "./browser-cdp.mjs";

const CLEAR_MESSAGE = "Clear the event history? This cannot be undone.";
const browserPath = await findBrowser();
const skip = !browserPath
  ? "no Edge or Chrome installation found"
  : typeof WebSocket !== "function"
    ? "Node with built-in WebSocket support is required"
    : false;

test(
  "the Clear button asks before wiping the audit trail",
  { skip, timeout: BROWSER_TEST_TIMEOUT_MS },
  async () => {
    const dir = await mkdtemp(join(tmpdir(), "rv-hub-clear-"));
    const hub = await createHub({ dataDir: dir, tickMs: 0 });
    let browser = null;
    try {
      await new Promise((resolve) => hub.server.listen(0, "127.0.0.1", resolve));
      const base = `http://127.0.0.1:${hub.server.address().port}`;
      browser = await startBrowser(browserPath);
      const { cdp } = browser;
      const state = async () => (await fetch(`${base}/api/state`)).json();
      const text = (selector) =>
        evaluate(
          cdp,
          `document.querySelector(${JSON.stringify(selector)})?.textContent || ''`,
        );
      const clickClear = (accept) => {
        const dialog = handleNextDialog(cdp, { accept });
        return evaluate(
          cdp,
          `document.querySelector('[data-action="clear-events"]').click(); true`,
        ).then(() => dialog);
      };

      await cdp.send("Page.navigate", { url: base });
      await waitFor("the server transport", async () => {
        return (await text("#transport-status")) === "Hub server · local";
      });
      await waitFor("the starting audit event", async () => {
        return (await text("#event-list")).includes(
          "Hub started in simulated mode.",
        );
      });

      const canceled = await clickClear(false);
      assert.equal(canceled.type, "confirm");
      assert.equal(canceled.message, CLEAR_MESSAGE);
      await new Promise((resolve) => setTimeout(resolve, 300));
      const afterCancel = await state();
      assert.ok(
        afterCancel.events.some(
          (event) => event.message === "Hub started in simulated mode.",
        ),
        "canceling the dialog must keep the trail",
      );
      assert.equal(
        afterCancel.events.some(
          (event) => event.code === BLOCKED_CODES.eventsCleared,
        ),
        false,
      );

      const confirmed = await clickClear(true);
      assert.equal(confirmed.type, "confirm");
      assert.equal(confirmed.message, CLEAR_MESSAGE);
      await waitFor("the cleared trail", async () => {
        const current = await state();
        return (
          current.events.length === 1 &&
          current.events[0].code === BLOCKED_CODES.eventsCleared
        );
      });
      await waitFor("the clear record in the audit list", async () => {
        return (await text("#event-list")).includes("Event history cleared.");
      });
      const afterConfirm = await state();
      assert.equal(
        afterConfirm.events.some(
          (event) => event.message === "Hub started in simulated mode.",
        ),
        false,
      );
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
