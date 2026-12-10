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

const browserPath = await findBrowser();
const skip = !browserPath
  ? "no Edge or Chrome installation found"
  : typeof WebSocket !== "function"
    ? "Node with built-in WebSocket support is required"
    : false;

async function postAction(base, action) {
  const response = await fetch(`${base}/api/action`, {
    method: "POST",
    headers: { "content-type": "application/json", origin: base },
    body: JSON.stringify(action),
  });
  assert.equal(response.status, 200, await response.text());
}

test(
      "water controls show the correct blocked and enabled state from the API and the shutoff button",
  { skip, timeout: BROWSER_TEST_TIMEOUT_MS },
  async () => {
    const dir = await mkdtemp(join(tmpdir(), "rv-hub-water-controls-"));
    const hub = await createHub({
      dataDir: dir,
      tickMs: 0,
      authToken: null,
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
      const snapshot = () =>
        evaluate(
          cdp,
          `(() => {
            const read = (element) => ({ disabled: element.disabled, title: element.title });
            return {
              heater: read(document.querySelector("#heater-toggle")),
              pump: read(document.querySelector("#pump-toggle")),
              valves: [...document.querySelectorAll(
                "#water-valves [data-action=\\"set-water-valve\\"]"
              )].map(read),
              dumps: [...document.querySelectorAll('[data-action="dump-tank"]')].map(
                (element) => ({ tank: element.dataset.tank, ...read(element) }),
              ),
            };
          })()`,
        );

      await cdp.send("Page.navigate", { url: base });
      await waitFor("the demo dashboard", async () => {
        return (
          await evaluate(
            cdp,
            `document.querySelector("#transport-status")?.textContent || ""`,
          )
        ) === "Hub server · local";
      });

      const enabled = {
        heater: { disabled: false, title: "Toggle the water heater" },
        pump: { disabled: false, title: "Toggle the water pump" },
        valves: Array.from({ length: 4 }, () => ({ disabled: false, title: "" })),
        dumps: [
          { tank: "grey", disabled: false, title: "" },
          { tank: "black", disabled: false, title: "" },
        ],
      };
      assert.deepEqual(await snapshot(), enabled);

      await postAction(base, {
        type: "setWaterShutoff",
        on: true,
        confirmation: "SHUT WATER",
      });
      const blocked = {
        heater: { disabled: true, title: "Restore the water shutoff first" },
        pump: {
          disabled: true,
          title: "Water pump blocked: Emergency water shutoff is active",
        },
        valves: Array.from({ length: 4 }, () => ({
          disabled: true,
          title: "Restore the emergency water shutoff first",
        })),
        dumps: [
          { tank: "grey", disabled: true, title: "Grey valve is closed" },
          { tank: "black", disabled: true, title: "Black valve is closed" },
        ],
      };
      await waitFor("the blocked water controls", async () => {
        return JSON.stringify(await snapshot()) === JSON.stringify(blocked);
      });
      assert.deepEqual(await snapshot(), blocked);

      await postAction(base, { type: "reset", confirmation: "RESET" });
      await waitFor("the enabled water controls after reset", async () => {
        return JSON.stringify(await snapshot()) === JSON.stringify(enabled);
      });
      assert.deepEqual(await snapshot(), enabled);

      // Click the live control so the UI confirmation path reaches the same state.
      const dialog = handleNextDialog(cdp);
      await evaluate(
        cdp,
        `document.querySelector("#water-shutoff-button").click(); true`,
      );
      const confirmation = await dialog;
      assert.equal(confirmation.type, "confirm");
      assert.equal(
        confirmation.message,
        "Close the water pump and every tank valve?",
      );
      await waitFor(
        "the blocked water controls after the shutoff click",
        async () => {
          return JSON.stringify(await snapshot()) === JSON.stringify(blocked);
        },
      );
      assert.deepEqual(await snapshot(), blocked);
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
