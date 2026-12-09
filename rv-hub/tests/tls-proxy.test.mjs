import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import test from "node:test";
import { findBrowser, startBrowser } from "./browser-cdp.mjs";
import { withHub } from "./hub-harness.mjs";
import { unlockAndToggleShore } from "./proxy-browser-flow.mjs";
import { withTlsProxy } from "./tls-proxy-fixture.mjs";

const AUTH_TOKEN = "tls-proxy-token";
const PUBLIC_HOST = "hub.example.test";
const LOCKOUT_IP = "198.51.100.20";
const OTHER_CLIENT_IP = "198.51.100.21";

const opensslAvailable = await new Promise((resolve) => {
  execFile("openssl", ["version"], { windowsHide: true }, (error) =>
    resolve(!error),
  );
});
const browserPath = await findBrowser();
const browserSkip = !browserPath
  ? "no Edge or Chrome installation found"
  : typeof WebSocket !== "function"
    ? "Node with built-in WebSocket support is required"
    : !opensslAvailable
      ? "openssl is required to create the local test certificate"
      : false;
const proxySkip = !opensslAvailable
  ? "openssl is required to create the local test certificate"
  : false;

function withProxyHub(proxy, run) {
  return withHub(
    {
      authToken: AUTH_TOKEN,
      publicOrigin: proxy.publicOrigin,
      trustProxy: true,
    },
    async ({ port }) => {
      proxy.setTarget(port);
      await run();
    },
  );
}

test(
  "TLS reverse proxy accepts a browser unlock and shore action",
  { skip: browserSkip, timeout: 60000 },
  async () => {
    await withTlsProxy(async (proxy) => {
      await withProxyHub(proxy, async () => {
        let browser = null;
        try {
          browser = await startBrowser(browserPath, {
            ignoreCertificateErrors: true,
            args: [
              "--no-proxy-server",
              `--host-resolver-rules=MAP ${PUBLIC_HOST} 127.0.0.1`,
            ],
          });
          await unlockAndToggleShore(browser, {
            publicOrigin: proxy.publicOrigin,
            publicHost: proxy.publicHost,
            token: AUTH_TOKEN,
          });

          const state = await proxy.request({
            path: "/api/state",
            headers: { "x-rv-hub-token": AUTH_TOKEN },
          });
          assert.equal(state.status, 200);
          assert.equal(JSON.parse(state.body).power.shoreConnected, true);
        } finally {
          if (browser) await browser.close();
        }
      });
    });
  },
);

test(
  "TLS reverse proxy keeps the public origin and separate client buckets",
  { skip: proxySkip, timeout: 30000 },
  async () => {
    await withTlsProxy(async (proxy) => {
      await withProxyHub(proxy, async () => {
        const wrongOrigin = await proxy.request({
          path: "/api/action",
          method: "POST",
          headers: {
            origin: "https://evil.example.test",
            "content-type": "application/json",
            "x-rv-hub-token": AUTH_TOKEN,
          },
          body: JSON.stringify({ type: "toggleShore" }),
        });
        assert.equal(wrongOrigin.status, 403);

        const wrongHost = await proxy.request({
          path: "/api/state",
          headers: {
            host: "other.example.test",
            "x-rv-hub-token": AUTH_TOKEN,
          },
        });
        assert.equal(wrongHost.status, 403);

        for (let attempt = 0; attempt < 5; attempt += 1) {
          const denied = await proxy.request({
            path: "/api/state",
            headers: { "x-rv-hub-token": "wrong-token" },
            forwardedFor: LOCKOUT_IP,
          });
          assert.equal(denied.status, 401, `failed auth attempt ${attempt + 1}`);
        }
        const locked = await proxy.request({
          path: "/api/state",
          headers: { "x-rv-hub-token": "wrong-token" },
          forwardedFor: LOCKOUT_IP,
        });
        assert.equal(locked.status, 429);
        const otherClient = await proxy.request({
          path: "/api/state",
          headers: { "x-rv-hub-token": AUTH_TOKEN },
          forwardedFor: OTHER_CLIENT_IP,
        });
        assert.equal(
          otherClient.status,
          200,
          "trusted proxy must keep separate client buckets",
        );
      });
    });
  },
);
