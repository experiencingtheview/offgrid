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
  "the history panel loads 24-hour and 7-day charts",
  { skip, timeout: BROWSER_TEST_TIMEOUT_MS },
  async () => {
    const dir = await mkdtemp(join(tmpdir(), "rv-hub-history-"));
    const hub = await createHub({ dataDir: dir, tickMs: 0 });
    let browser = null;
    try {
      await new Promise((resolve) => hub.server.listen(0, "127.0.0.1", resolve));
      const base = `http://127.0.0.1:${hub.server.address().port}`;
      browser = await startBrowser(browserPath);
      const { cdp } = browser;
      await cdp.send("Emulation.setDeviceMetricsOverride", {
        width: 390,
        height: 844,
        deviceScaleFactor: 1,
        mobile: true,
      });
      await cdp.send("Page.navigate", { url: base });
      await waitFor("the history charts", () =>
        evaluate(
          cdp,
          'document.querySelectorAll("#history-charts figure").length === 4',
        ),
      );

      const day = await evaluate(
        cdp,
        `(() => {
          const charts = document.querySelector("#history-charts");
          return {
            charts: charts.querySelectorAll("figure").length,
            svgs: charts.querySelectorAll("svg").length,
            marks: charts.querySelectorAll("path, circle").length,
            status: document.querySelector("#history-status").textContent,
            range: document.querySelector("#history-panel").dataset.range,
            active: document
              .querySelector('[data-history-range="24h"]')
              .getAttribute("aria-pressed"),
            overflow: charts.scrollWidth - charts.clientWidth,
          };
        })()`,
      );
      assert.equal(day.charts, 4);
      assert.equal(day.svgs, 4);
      assert.ok(day.marks >= 4, "each chart has a line or a point");
      assert.match(day.status, /Last 24 hours/);
      assert.equal(day.range, "24h");
      assert.equal(day.active, "true");
      assert.ok(day.overflow <= 1, "the charts do not overflow sideways");

      await evaluate(
        cdp,
        'document.querySelector(\'[data-history-range="7d"]\').click(); true',
      );
      await waitFor("the 7-day history", () =>
        evaluate(
          cdp,
          `(() => {
            const panel = document.querySelector("#history-panel");
            const status = document.querySelector("#history-status");
            return (
              panel.dataset.range === "7d" &&
              /Last 7 days/.test(status.textContent)
            );
          })()`,
        ),
      );

      const week = await evaluate(
        cdp,
        `(() => {
          const charts = document.querySelector("#history-charts");
          return {
            charts: charts.querySelectorAll("figure").length,
            marks: charts.querySelectorAll("path, circle").length,
            status: document.querySelector("#history-status").textContent,
            active24: document
              .querySelector('[data-history-range="24h"]')
              .getAttribute("aria-pressed"),
            active7: document
              .querySelector('[data-history-range="7d"]')
              .getAttribute("aria-pressed"),
            overflow: charts.scrollWidth - charts.clientWidth,
          };
        })()`,
      );
      assert.equal(week.charts, 4);
      assert.ok(week.marks >= 4);
      assert.match(week.status, /Last 7 days/);
      assert.equal(week.active24, "false");
      assert.equal(week.active7, "true");
      assert.ok(week.overflow <= 1);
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
