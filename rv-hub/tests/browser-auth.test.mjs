import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { createDemoAdapter } from "../js/adapter.js";
import { createHub } from "../server.mjs";
import {
  BROWSER_TEST_TIMEOUT_MS,
  evaluate,
  findBrowser,
  startBrowser,
  waitFor,
} from "./browser-cdp.mjs";

const AUTH_TOKEN = "browser-test-token";
const STORAGE_KEY = "rv-hub-state-v1";

function slowDemoAdapter(delayMs = 800) {
  const demo = createDemoAdapter();
  return {
    ...demo,
    async write(action, state) {
      await new Promise((resolve) => setTimeout(resolve, delayMs));
      await demo.write(action, state);
    },
  };
}

const browserPath = await findBrowser();
const skip = !browserPath
  ? "no Edge or Chrome installation found"
  : typeof WebSocket !== "function"
    ? "Node with built-in WebSocket support is required"
    : false;

test(
  "auth dialog rejects wrong credentials, unlocks, reports lockout and clears cached state",
  { skip, timeout: BROWSER_TEST_TIMEOUT_MS },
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
      await cdp.send("Page.addScriptToEvaluateOnNewDocument", {
        source: `
          (() => {
            const active = new Set();
            const set = window.setInterval;
            const clear = window.clearInterval;
            window.setInterval = (callback, delay) => {
              const id = set(callback, delay);
              active.add(id);
              return id;
            };
            window.clearInterval = (id) => {
              active.delete(id);
              return clear(id);
            };
            window.__rvHubIntervals = active;
          })();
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
      await waitFor("the server transport", async () =>
        (await text("#transport-status")) === "Hub server · local",
      );
      assert.equal(await evaluate(cdp, `sessionStorage.getItem("rv-hub-token")`), AUTH_TOKEN);
      await waitFor("polling after unlock", async () =>
        (await evaluate(cdp, "window.__rvHubIntervals?.size || 0")) > 0,
      );

      await evaluate(cdp, `document.querySelector("#lock-button").click(); true`);
      await waitFor("the auth dialog after Lock", open);
      assert.equal(await evaluate(cdp, `sessionStorage.getItem("rv-hub-token")`), null);
      assert.equal(await cachedState(), null, "Lock did not clear cached state");
      assert.equal(
        await evaluate(cdp, "window.__rvHubIntervals?.size || 0"),
        0,
        "Lock did not stop polling",
      );
      assert.match(await text("#transport-status"), /Hub locked/);

      await evaluate(
        cdp,
        `window.__rvHubBeforeReload = true; sessionStorage.removeItem("rv-hub-token"); location.reload(); true`,
      );
      // The old document keeps its dialog open until the reload commits. Wait
      // for the fresh document before checking the locked reload state.
      await waitFor("the reloaded page", async () =>
        evaluate(
          cdp,
          `window.__rvHubBeforeReload === undefined && document.readyState !== "loading"`,
        ),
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
      await waitFor("the unlock prompt", async () =>
        /Unlock the hub/.test(await text("#auth-error")),
      );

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
  { skip, timeout: BROWSER_TEST_TIMEOUT_MS },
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
      await waitFor("the server transport", async () =>
        (await text("#transport-status")) === "Hub server · local",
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

test(
  "the no-credential demo opens the dashboard and accepts an action",
  { skip, timeout: BROWSER_TEST_TIMEOUT_MS },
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

test(
  "Lock during a slow action keeps cached state cleared",
  { skip, timeout: BROWSER_TEST_TIMEOUT_MS },
  async () => {
    const dir = await mkdtemp(join(tmpdir(), "rv-hub-slow-lock-"));
    const hub = await createHub({
      dataDir: dir,
      tickMs: 0,
      authToken: AUTH_TOKEN,
      authPin: null,
      publicOrigin: null,
      trustProxy: false,
      adapter: slowDemoAdapter(),
    });
    let browser = null;
    try {
      await new Promise((resolve) => hub.server.listen(0, "127.0.0.1", resolve));
      const base = `http://127.0.0.1:${hub.server.address().port}`;
      browser = await startBrowser(browserPath);
      const { cdp } = browser;
      const open = () => evaluate(cdp, "Boolean(document.querySelector('#auth-dialog')?.open)");
      const cachedState = () => evaluate(cdp, `localStorage.getItem(${JSON.stringify(STORAGE_KEY)})`);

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
      await waitFor("cached server state", async () => (await cachedState()) !== null);

      await evaluate(cdp, `document.querySelector("#shore-toggle").click(); true`);
      await new Promise((resolve) => setTimeout(resolve, 120));
      await evaluate(cdp, `document.querySelector("#lock-button").click(); true`);
      await waitFor("the auth dialog after Lock", open);
      assert.equal(await evaluate(cdp, `sessionStorage.getItem("rv-hub-token")`), null);
      await new Promise((resolve) => setTimeout(resolve, 1200));
      assert.equal(await cachedState(), null, "slow action restored cached state after Lock");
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
  "idle auto-lock clears the credential, cached state and polling",
  { skip, timeout: BROWSER_TEST_TIMEOUT_MS },
  async () => {
    const dir = await mkdtemp(join(tmpdir(), "rv-hub-idle-"));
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
      await cdp.send("Page.addScriptToEvaluateOnNewDocument", {
        source: `window.__RV_HUB_IDLE_LOCK_MS__ = 1200;`,
      });
      await cdp.send("Page.addScriptToEvaluateOnNewDocument", {
        source: `
          (() => {
            const active = new Set();
            const set = window.setInterval;
            const clear = window.clearInterval;
            window.setInterval = (callback, delay) => {
              const id = set(callback, delay);
              active.add(id);
              return id;
            };
            window.clearInterval = (id) => {
              active.delete(id);
              return clear(id);
            };
            window.__rvHubIntervals = active;
          })();
        `,
      });
      const open = () => evaluate(cdp, "Boolean(document.querySelector('#auth-dialog')?.open)");
      const cachedState = () => evaluate(cdp, `localStorage.getItem(${JSON.stringify(STORAGE_KEY)})`);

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
      await waitFor("polling after unlock", async () =>
        (await evaluate(cdp, "window.__rvHubIntervals?.size || 0")) > 0,
      );
      await waitFor("the idle auth dialog", open);
      assert.equal(await evaluate(cdp, `sessionStorage.getItem("rv-hub-token")`), null);
      assert.equal(await cachedState(), null, "idle lock did not clear cached state");
      assert.equal(
        await evaluate(cdp, "window.__rvHubIntervals?.size || 0"),
        0,
        "idle lock did not stop polling",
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
