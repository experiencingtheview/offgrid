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
  "an empty draft is refused and logged from the UI",
  { skip, timeout: BROWSER_TEST_TIMEOUT_MS },
  async () => {
    const dir = await mkdtemp(join(tmpdir(), "rv-hub-draft-"));
    const hub = await createHub({ dataDir: dir, tickMs: 0 });
    let browser = null;
    try {
      await new Promise((resolve) => hub.server.listen(0, "127.0.0.1", resolve));
      const base = `http://127.0.0.1:${hub.server.address().port}`;
      browser = await startBrowser(browserPath);
      const { cdp } = browser;

      await cdp.send("Page.navigate", { url: base });
      await waitFor("the demo dashboard", async () => {
        return (
          (await evaluate(
            cdp,
            `document.querySelector("#transport-status")?.textContent || ""`,
          )) === "Hub server · local"
        );
      });

      await evaluate(
        cdp,
        `document.querySelector('[data-action="queue-message"]').click(); true`,
      );
      await waitFor("the empty-draft audit event", async () => {
        const state = await (await fetch(`${base}/api/state`)).json();
        return state.events.some((event) => event.code === "draft-blocked");
      });
      await waitFor("the empty-draft event in the audit list", async () => {
        return evaluate(
          cdp,
          `document.querySelector("#event-list")?.textContent.includes("Draft not saved: message is empty.") || false`,
        );
      });

      const state = await (await fetch(`${base}/api/state`)).json();
      assert.equal(state.comms.outbox.length, 0);
      assert.equal(
        await evaluate(
          cdp,
          `document.querySelector("#message-text") === document.activeElement`,
        ),
        true,
        "the empty draft did not keep focus in the text field",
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
