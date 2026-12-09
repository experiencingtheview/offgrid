import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { createHub } from "../server.mjs";
import { evaluate, findBrowser, startBrowser, waitFor } from "./browser-cdp.mjs";

const AUTH_TOKEN = "browser-test-token";
const STORAGE_KEY = "rv-hub-state-v1";

const browserPath = await findBrowser();
const skip = !browserPath
  ? "no Edge or Chrome installation found"
  : typeof WebSocket !== "function"
    ? "Node with built-in WebSocket support is required"
    : false;

test(
  "auth dialog rejects wrong credentials, unlocks, reports lockout and clears cached state",
  { skip, timeout: 45000 },
  async () => {
    const dir = await mkdtemp(join(tmpdir(), "rv-hub-auth-"));
    const hub = await createHub({
      dataDir: dir,
      tickMs: 0,
      authToken: AUTH_TOKEN,
      authPin: null,
      publicOrigin: null,
      trustProxy: false,
      authMaxFailures: 2,
      authFailureWindowMs: 10000,
      authLockoutMs: 30000,
    });
    let browser = null;
    try {
      await new Promise((resolve) => hub.server.listen(0, "127.0.0.1", resolve));
      const base = `http://127.0.0.1:${hub.server.address().port}`;
      browser = await startBrowser(browserPath);
      const { cdp } = browser;
      await cdp.send("Page.addScriptToEvaluateOnNewDocument", {
        source: `
          try {
            if (!sessionStorage.getItem("rv-hub-browser-seeded")) {
              localStorage.setItem(${JSON.stringify(STORAGE_KEY)}, JSON.stringify({ seeded: true }));
              sessionStorage.setItem("rv-hub-browser-seeded", "1");
            }
          } catch {}
        `,
      });
      const open = () => evaluate(cdp, "Boolean(document.querySelector('#auth-dialog')?.open)");
      const text = (selector) =>
        evaluate(cdp, `document.querySelector(${JSON.stringify(selector)})?.textContent || ''`);
      const cachedState = () => evaluate(cdp, `localStorage.getItem(${JSON.stringify(STORAGE_KEY)})`);
      const submit = (value) =>
        evaluate(
          cdp,
          `(() => {
            const input = document.querySelector("#auth-token");
            input.value = ${JSON.stringify(value)};
            document.querySelector("#auth-form").requestSubmit();
            return true;
          })()`,
        );

      await cdp.send("Page.navigate", { url: base });
      await waitFor("the auth dialog", open);
      assert.equal(
        await evaluate(cdp, `sessionStorage.getItem("rv-hub-browser-seeded")`),
        "1",
        "the cached-state seed did not run",
      );
      assert.equal(await cachedState(), null, "cached state was not cleared while locked");

      await submit("wrong-token");
      await waitFor("the wrong-credential message", async () =>
        /not accepted/i.test(await text("#auth-error")),
      );
      assert.equal(await cachedState(), null, "cached state was not cleared after a failed unlock");

      await submit(AUTH_TOKEN);
      await waitFor("the unlocked dashboard", async () => !(await open()));
      await waitFor("cached server state", async () => (await cachedState()) !== null);
      assert.equal(await text("#transport-status"), "Hub server · local");
      assert.equal(await evaluate(cdp, `sessionStorage.getItem("rv-hub-token")`), AUTH_TOKEN);

      await evaluate(
        cdp,
        `sessionStorage.removeItem("rv-hub-token"); location.reload(); true`,
      );
      await waitFor("the auth dialog after reload", open);
      assert.equal(
        await cachedState(),
        null,
        "cached state was not cleared by the locked reload",
      );

      await evaluate(cdp, `document.querySelector('[data-action="close-auth"]').click(); true`);
      await waitFor("the auth dialog to close", async () => !(await open()));
      await evaluate(cdp, `document.querySelector("#shore-toggle").click(); true`);
      await waitFor("the auth dialog to reopen on a control", open);
      assert.match(await text("#auth-error"), /Unlock the hub/);

      for (let attempt = 0; attempt < 3; attempt += 1) {
        await submit("wrong-token");
        if (attempt < 2) {
          await waitFor("a rejected credential", async () =>
            /not accepted/i.test(await text("#auth-error")),
          );
        }
      }
      await waitFor("the lockout message", async () =>
        /Too many failed attempts\. Wait \d+s and try again\./i.test(
          await text("#auth-error"),
        ),
      );
      assert.match(await text("#transport-status"), /too many attempts/i);
      assert.equal(await open(), true);
      assert.equal(await cachedState(), null, "cached state was not cleared during lockout");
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

test(
  "a PIN unlocks the browser auth dialog",
  { skip, timeout: 45000 },
  async () => {
    const dir = await mkdtemp(join(tmpdir(), "rv-hub-pin-"));
    const hub = await createHub({
      dataDir: dir,
      tickMs: 0,
      authToken: null,
      authPin: "482913",
      publicOrigin: null,
      trustProxy: false,
    });
    let browser = null;
    try {
      await new Promise((resolve) => hub.server.listen(0, "127.0.0.1", resolve));
      const base = `http://127.0.0.1:${hub.server.address().port}`;
      browser = await startBrowser(browserPath);
      const { cdp } = browser;
      const open = () => evaluate(cdp, "Boolean(document.querySelector('#auth-dialog')?.open)");
      const text = (selector) =>
        evaluate(cdp, `document.querySelector(${JSON.stringify(selector)})?.textContent || ''`);

      await cdp.send("Page.navigate", { url: base });
      await waitFor("the PIN auth dialog", open);
      await evaluate(
        cdp,
        `(() => {
          const input = document.querySelector("#auth-token");
          input.value = "482913";
          document.querySelector("#auth-form").requestSubmit();
          return true;
        })()`,
      );
      await waitFor("the PIN-unlocked dashboard", async () => !(await open()));
      assert.equal(await text("#transport-status"), "Hub server · local");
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

test(
  "the no-credential demo opens the dashboard and accepts an action",
  { skip, timeout: 45000 },
  async () => {
    const dir = await mkdtemp(join(tmpdir(), "rv-hub-demo-"));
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
      const text = (selector) =>
        evaluate(cdp, `document.querySelector(${JSON.stringify(selector)})?.textContent || ''`);

      await cdp.send("Page.navigate", { url: base });
      await waitFor("the no-credential dashboard", async () => {
        return (await text("#transport-status")) === "Hub server · local";
      });
      assert.equal(
        await evaluate(cdp, "Boolean(document.querySelector('#auth-dialog')?.open)"),
        false,
      );
      await evaluate(cdp, `document.querySelector("#shore-toggle").click(); true`);
      await waitFor("the no-credential shore action", async () => {
        return (await text("#shore-state")) === "Connected";
      });
      const state = await fetch(`${base}/api/state`);
      assert.equal(state.status, 200);
      assert.equal((await state.json()).power.shoreConnected, true);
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
