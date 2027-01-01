#!/usr/bin/env node
/**
 * Real-browser smoke check for the OffGrid Companion encrypted link card.
 *
 * Uses only Node built-ins and an installed Chromium browser (Edge or Chrome).
 * It starts a temporary loopback hub and sealed relay through the Python
 * fixture, opens the real Companion page in a mobile-width browser with an
 * Android user agent, pairs the link by URL code and by pasted code, sends an
 * alert through Leaving mode and the relay, opens the sealed relay inbox, and
 * checks that the alert is acknowledged and survives a reload.  Prints
 * COMPANION_BROWSER_CHECK_OK on success.
 */

import { execFile, spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const SCRIPT_DIR = dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = resolve(SCRIPT_DIR, "..");
const FIXTURE = join(SCRIPT_DIR, "companion_browser_fixture.py");

const sleep = (ms) => new Promise((resolveSleep) => setTimeout(resolveSleep, ms));

function fail(message, code = 1) {
  console.error("COMPANION_BROWSER_CHECK_FAIL: " + message);
  process.exit(code);
}

function parseArgs(argv) {
  const out = { browser: "", headed: false, timeoutMs: 45000, screenshots: "" };
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === "--browser") {
      out.browser = String(argv[index + 1] || "");
      index += 1;
    } else if (arg.startsWith("--browser=")) {
      out.browser = arg.slice("--browser=".length);
    } else if (arg === "--headed") {
      out.headed = true;
    } else if (arg === "--timeout") {
      out.timeoutMs = Math.max(5000, Number(argv[index + 1]) || out.timeoutMs);
      index += 1;
    } else if (arg === "--screenshots") {
      out.screenshots = String(argv[index + 1] || "");
      index += 1;
    } else if (arg.startsWith("--screenshots=")) {
      out.screenshots = arg.slice("--screenshots=".length);
    } else if (arg === "--help" || arg === "-h") {
      console.log(
        "Usage: node scripts/companion_browser_check.mjs [--browser PATH] [--headed] [--timeout MS] [--screenshots DIR]"
      );
      process.exit(0);
    } else {
      fail("unknown option: " + arg, 2);
    }
  }
  return out;
}

function findBrowser(explicit) {
  const candidates = [];
  if (explicit) candidates.push(explicit);
  if (process.env.OFFGRID_BROWSER) candidates.push(process.env.OFFGRID_BROWSER);
  if (process.platform === "win32") {
    const roots = [
      process.env["PROGRAMFILES(X86)"],
      process.env.PROGRAMFILES,
      process.env.LOCALAPPDATA,
    ].filter(Boolean);
    for (const root of roots) {
      candidates.push(join(root, "Microsoft", "Edge", "Application", "msedge.exe"));
      candidates.push(join(root, "Google", "Chrome", "Application", "chrome.exe"));
      candidates.push(join(root, "Chromium", "Application", "chrome.exe"));
    }
  } else if (process.platform === "darwin") {
    candidates.push("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge");
    candidates.push("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome");
    candidates.push("/Applications/Chromium.app/Contents/MacOS/Chromium");
  } else {
    candidates.push(
      "/usr/bin/google-chrome",
      "/usr/bin/google-chrome-stable",
      "/usr/bin/chromium",
      "/usr/bin/chromium-browser",
      "/usr/bin/microsoft-edge",
      "/usr/bin/microsoft-edge-stable"
    );
  }
  for (const candidate of candidates) {
    if (!candidate) continue;
    if (existsSync(candidate)) return candidate;
  }
  return "";
}

async function waitForDevtoolsPort(profileDir, timeoutMs) {
  const file = join(profileDir, "DevToolsActivePort");
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    try {
      const text = readFileSync(file, "utf8").trim();
      const first = text.split(/\r?\n/)[0];
      const port = Number(first);
      if (Number.isInteger(port) && port > 0) return port;
    } catch {
      /* the browser writes this file shortly after launch */
    }
    await sleep(100);
  }
  throw new Error("the browser did not open a DevTools port");
}

class CdpClient {
  constructor(url) {
    this.url = url;
    this.ws = null;
    this.nextId = 1;
    this.pending = new Map();
    this.pageErrors = [];
  }

  async connect(timeoutMs) {
    await new Promise((resolveConnect, rejectConnect) => {
      const ws = new WebSocket(this.url);
      this.ws = ws;
      const timer = setTimeout(() => {
        rejectConnect(new Error("timed out connecting to the browser DevTools socket"));
      }, timeoutMs);
      ws.addEventListener("open", () => {
        clearTimeout(timer);
        resolveConnect();
      });
      ws.addEventListener("error", () => {
        clearTimeout(timer);
        rejectConnect(new Error("browser DevTools socket connection failed"));
      });
      ws.addEventListener("message", (event) => this.onMessage(event.data));
      ws.addEventListener("close", () => {
        for (const item of this.pending.values()) {
          clearTimeout(item.timer);
          item.reject(new Error("browser DevTools socket closed"));
        }
        this.pending.clear();
      });
    });
  }

  onMessage(raw) {
    let message;
    try {
      const text = typeof raw === "string" ? raw : Buffer.from(raw).toString("utf8");
      message = JSON.parse(text);
    } catch {
      return;
    }
    if (message.id) {
      const item = this.pending.get(message.id);
      if (!item) return;
      this.pending.delete(message.id);
      clearTimeout(item.timer);
      if (message.error) {
        item.reject(new Error(message.error.message || "CDP command failed"));
      } else {
        item.resolve(message.result || {});
      }
      return;
    }
    if (message.method === "Runtime.exceptionThrown") {
      const details = (message.params && message.params.exceptionDetails) || {};
      const description =
        (details.exception && (details.exception.description || details.exception.value)) ||
        details.text ||
        "uncaught page exception";
      this.pageErrors.push(String(description).slice(0, 500));
    } else if (message.method === "Log.entryAdded") {
      const entry = (message.params && message.params.entry) || {};
      const url = String(entry.url || "");
      if (entry.level === "error") {
        if (!/\/favicon\.ico(?:[?#]|$)/.test(url)) {
          const text = String(entry.text || "browser log error");
          this.pageErrors.push((url ? text + " [" + url + "]" : text).slice(0, 500));
        }
      }
    } else if (message.method === "Runtime.consoleAPICalled") {
      const params = message.params || {};
      if (params.type === "error") {
        const text = (params.args || [])
          .map((item) => item.value || item.description || "")
          .join(" ")
          .trim();
        if (text) this.pageErrors.push(text.slice(0, 500));
      }
    }
  }

  send(method, params = {}, timeoutMs = 15000) {
    return new Promise((resolveSend, rejectSend) => {
      if (!this.ws || this.ws.readyState !== 1) {
        rejectSend(new Error("browser DevTools socket is not open"));
        return;
      }
      const id = this.nextId;
      this.nextId += 1;
      const timer = setTimeout(() => {
        this.pending.delete(id);
        rejectSend(new Error("timed out during " + method));
      }, timeoutMs);
      this.pending.set(id, {
        resolve: resolveSend,
        reject: rejectSend,
        timer,
      });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  close() {
    try {
      if (this.ws) this.ws.close();
    } catch {
      /* ignore */
    }
    this.ws = null;
  }
}

async function evaluate(cdp, expression, awaitPromise = true) {
  const result = await cdp.send("Runtime.evaluate", {
    expression,
    awaitPromise,
    returnByValue: true,
  });
  if (result.exceptionDetails) {
    const details = result.exceptionDetails;
    const description =
      (details.exception && (details.exception.description || details.exception.value)) ||
      details.text ||
      "page evaluation failed";
    throw new Error(String(description).slice(0, 500));
  }
  return result.result ? result.result.value : undefined;
}

async function waitFor(cdp, expression, description, timeoutMs = 15000, intervalMs = 100) {
  const started = Date.now();
  let lastError = null;
  while (Date.now() - started < timeoutMs) {
    try {
      const ok = await evaluate(cdp, expression);
      if (ok) return;
      lastError = null;
    } catch (error) {
      lastError = error;
    }
    await sleep(intervalMs);
  }
  throw new Error(
    "timed out waiting for " +
      description +
      (lastError ? " (" + String(lastError.message || lastError) + ")" : "")
  );
}

async function settlePage(cdp) {
  await evaluate(
    cdp,
    "new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(resolve, 80))))"
  );
}

class FixtureClient {
  constructor(child) {
    this.child = child;
    this.pending = new Map();
    this.nextId = 1;
    this.buffer = "";
    this.stderr = "";
    this.ready = new Promise((resolveReady, rejectReady) => {
      this.resolveReady = resolveReady;
      this.rejectReady = rejectReady;
    });
    child.stdout.on("data", (chunk) => this.onData(chunk));
    child.stderr.on("data", (chunk) => {
      this.stderr += chunk.toString("utf8");
      if (this.stderr.length > 4000) this.stderr = this.stderr.slice(-4000);
    });
    child.once("exit", (code) => {
      if (this.readySettled) return;
      this.readySettled = true;
      this.rejectReady(new Error("fixture stopped before ready: " + this.stderr.trim().slice(-600)));
    });
  }

  onData(chunk) {
    this.buffer += chunk.toString("utf8");
    for (;;) {
      const index = this.buffer.indexOf("\n");
      if (index === -1) break;
      const line = this.buffer.slice(0, index).trim();
      this.buffer = this.buffer.slice(index + 1);
      if (!line) continue;
      let message;
      try {
        message = JSON.parse(line);
      } catch {
        continue;
      }
      if (message && message.ready && !this.readySettled) {
        this.readySettled = true;
        this.resolveReady(message);
        continue;
      }
      if (message && message.id !== undefined && this.pending.has(message.id)) {
        const item = this.pending.get(message.id);
        this.pending.delete(message.id);
        clearTimeout(item.timer);
        if (message.ok) item.resolve(message);
        else item.reject(new Error(message.error || "fixture command failed"));
      }
    }
  }

  send(command, timeoutMs = 15000) {
    return new Promise((resolveSend, rejectSend) => {
      const id = this.nextId;
      this.nextId += 1;
      const timer = setTimeout(() => {
        this.pending.delete(id);
        rejectSend(new Error("timed out waiting for fixture command " + command.cmd));
      }, timeoutMs);
      this.pending.set(id, { resolve: resolveSend, reject: rejectSend, timer });
      this.child.stdin.write(JSON.stringify({ id, ...command }) + "\n");
    });
  }

  close() {
    try {
      this.child.stdin.end();
    } catch {
      /* ignore */
    }
    try {
      if (this.child.exitCode === null) this.child.kill();
    } catch {
      /* ignore */
    }
  }
}

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

async function screenshot(cdp, directory, name) {
  if (!directory) return;
  await settlePage(cdp);
  const shot = await cdp.send("Page.captureScreenshot", { format: "png" });
  writeFileSync(join(directory, name), Buffer.from(shot.data, "base64"));
}

async function runCheck(cdp, fixture, info, timeoutMs, screenshotDir) {
  await cdp.send("Page.enable");
  await cdp.send("Runtime.enable");
  await cdp.send("Log.enable");
  await cdp.send("Network.enable");
  await cdp.send("Emulation.setDeviceMetricsOverride", {
    width: 390,
    height: 844,
    deviceScaleFactor: 2,
    mobile: true,
  });
  await cdp.send("Emulation.setTouchEmulationEnabled", { enabled: true });
  await cdp.send("Emulation.setUserAgentOverride", {
    userAgent:
      "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
    platform: "Linux armv8l",
  });

  const checkLayout = async (label) => {
    const result = await evaluate(
      cdp,
      `(() => {
        const selectors = [
          '[aria-labelledby="companion-link-title"]',
          '#companion-link-form',
          '#companion-link-code',
          '#companion-link-form button[type="submit"]',
          '#companion-link-home',
          '#companion-link-away',
          '#companion-link-push',
          '#companion-link-inbox-refresh'
        ];
        const emptyAllowed = ['#companion-link-inbox-note', '#companion-link-inbox'];
        const missing = [];
        for (const selector of selectors) {
          const el = document.querySelector(selector);
          if (!el) { missing.push(selector + ' (missing)'); continue; }
          const rect = el.getBoundingClientRect();
          const style = window.getComputedStyle(el);
          const visible = rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden' && !el.closest('[hidden]');
          const inside = rect.left >= -2 && rect.right <= window.innerWidth + 2;
          if (!visible || !inside) {
            missing.push(selector + ' (' + Math.round(rect.left) + '..' + Math.round(rect.right) + ' of ' + window.innerWidth + ')');
          }
        }
        for (const selector of emptyAllowed) {
          const el = document.querySelector(selector);
          if (!el) { missing.push(selector + ' (missing)'); continue; }
          const rect = el.getBoundingClientRect();
          const inside = rect.left >= -2 && rect.right <= window.innerWidth + 2;
          const shown = window.getComputedStyle(el).display !== 'none' && !el.closest('[hidden]');
          if (!inside || !shown) {
            missing.push(selector + ' (' + Math.round(rect.left) + '..' + Math.round(rect.right) + ' of ' + window.innerWidth + ')');
          }
        }
        const unnamed = [];
        for (const selector of ['#companion-link-code', '#companion-link-form button[type="submit"]', '#companion-link-home', '#companion-link-away', '#companion-link-push', '#companion-link-inbox-refresh']) {
          const el = document.querySelector(selector);
          if (!el) continue;
          const label = (el.getAttribute('aria-label') || el.textContent || '').trim();
          const labelled = el.id && document.querySelector('label[for="' + el.id + '"]');
          if (!label && !labelled) unnamed.push(selector);
        }
        const width = Math.max(document.documentElement.scrollWidth, document.body.scrollWidth);
        return { missing, unnamed, width, viewport: window.innerWidth };
      })()`
    );
    assert(result && result.missing.length === 0, label + " link controls are not usable: " + JSON.stringify(result.missing));
    assert(result.unnamed.length === 0, label + " link controls have no accessible name: " + JSON.stringify(result.unnamed));
    assert(result.width <= result.viewport + 2, label + " page has horizontal overflow: " + JSON.stringify(result));
  };

  // 1. Companion QR pairing opens the companion page with a session cookie.
  await cdp.send("Page.navigate", { url: info.pair_url });
  await waitFor(
    cdp,
    "document.readyState === 'complete' && location.pathname === '/phone/companion/' && document.getElementById('companion-link-status') && document.getElementById('companion-link-status').textContent.length > 0",
    "the paired companion page to load",
    timeoutMs
  );
  const title = await evaluate(cdp, "document.title");
  assert(title === "OffGrid Companion", "unexpected page title: " + String(title));
  await waitFor(
    cdp,
    "document.getElementById('companion-mode-title').textContent === 'Home' && !document.getElementById('companion-note').textContent.includes('could not load')",
    "the companion snapshot to render",
    timeoutMs
  );
  const initial = await evaluate(
    cdp,
    `(() => ({
      status: document.getElementById('companion-link-status').textContent,
      heading: document.querySelector('[aria-labelledby="companion-link-title"] h2').textContent,
      submit: document.querySelector('#companion-link-form button[type="submit"]').textContent,
      inboxRefresh: document.getElementById('companion-link-inbox-refresh').textContent,
      queue: document.getElementById('companion-link-queue').textContent,
      inboxCount: document.getElementById('companion-link-inbox').children.length,
      note: document.getElementById('companion-note').textContent,
      offline: document.getElementById('companion-offline').hidden === false
    }))()`
  );
  assert(initial.heading === "Encrypted phone link", "link card heading is missing");
  assert(initial.status.includes("No encrypted link pairing yet"), "unpaired link status is wrong: " + initial.status);
  assert(initial.submit === "Pair this phone", "pairing button label is wrong: " + initial.submit);
  assert(initial.inboxRefresh === "Check relay inbox", "inbox button label is wrong: " + initial.inboxRefresh);
  assert(initial.inboxCount === 0, "inbox should start empty");
  assert(initial.offline === false, "page should not show the offline banner");
  assert(initial.note.includes("Paired"), "companion pairing note is missing: " + initial.note);
  await evaluate(cdp, "document.querySelector('[aria-labelledby=\"companion-link-title\"]').scrollIntoView({ block: 'start' })");
  await checkLayout("before linking");
  await screenshot(cdp, screenshotDir, "companion-link-unpaired.png");

  const readLink = async () =>
    evaluate(
      cdp,
      "(() => { try { return JSON.parse(localStorage.getItem('offgrid-companion-link-v1') || 'null'); } catch { return null; } })()"
    );

  // 2. Opening the link QR URL (with the companion cookie) pairs the phone.
  const first = await fixture.send({ cmd: "link_pairing" });
  assert(String(first.qr_text).startsWith("offgrid-link:"), "hub link code does not start with offgrid-link:");
  assert(String(first.url).includes("/phone/companion/?link="), "hub link URL does not open the companion page");
  await cdp.send("Page.navigate", { url: first.url });
  await waitFor(
    cdp,
    "document.readyState === 'complete' && document.getElementById('companion-link-status') && document.getElementById('companion-link-status').textContent.includes('Linked to Personal phone')",
    "the link QR URL to pair the phone",
    timeoutMs
  );
  const afterQr = await evaluate(
    cdp,
    `(() => ({
      status: document.getElementById('companion-link-status').textContent,
      note: document.getElementById('companion-note').textContent,
      queue: document.getElementById('companion-link-queue').textContent,
      search: location.search,
      href: location.href
    }))()`
  );
  assert(afterQr.status.includes("Linked to Personal phone"), "link status after QR pairing is wrong: " + afterQr.status);
  assert(afterQr.note.includes("Encrypted phone link paired"), "pairing confirmation note is missing: " + afterQr.note);
  assert(afterQr.queue.includes("This phone holds the link keys"), "link queue hint is missing: " + afterQr.queue);
  assert(!afterQr.search.includes("link="), "link code stayed in the page address: " + afterQr.href);
  const qrRecord = await readLink();
  assert(qrRecord && String(qrRecord.mailbox).startsWith("mb-"), "stored link record has no mailbox");
  assert(String(qrRecord.pull_key).length >= 20, "stored link record has no pull key");
  assert(String(qrRecord.shared_key).length >= 40, "stored link record has no shared key");
  assert(qrRecord.relay === info.relay_url, "stored relay URL is wrong: " + qrRecord.relay);
  await checkLayout("after QR link pairing");
  await screenshot(cdp, screenshotDir, "companion-link-paired.png");

  // 3. Pasting a fresh offgrid-link code in the form also pairs.
  const second = await fixture.send({ cmd: "link_pairing" });
  await evaluate(cdp, "(() => { const el = document.getElementById('companion-link-code'); el.focus(); el.value = ''; return document.activeElement === el; })()");
  await cdp.send("Input.insertText", { text: second.qr_text });
  const typed = await evaluate(cdp, "document.getElementById('companion-link-code').value");
  assert(typed === second.qr_text, "pasted link code did not reach the input");
  await evaluate(cdp, "document.querySelector('#companion-link-form button[type=\"submit\"]').click(); true");
  await waitFor(
    cdp,
    `(() => {
      if (document.getElementById('companion-link-code').value !== '') return false;
      if (!document.getElementById('companion-note').textContent.includes('Encrypted phone link paired')) return false;
      const raw = localStorage.getItem('offgrid-companion-link-v1');
      if (!raw) return false;
      try {
        const record = JSON.parse(raw);
        return record.mailbox && record.mailbox !== ${JSON.stringify(qrRecord.mailbox)};
      } catch { return false; }
    })()`,
    "the pasted link code to pair a new link",
    timeoutMs
  );
  const afterPaste = await evaluate(
    cdp,
    `(() => ({
      input: document.getElementById('companion-link-code').value,
      status: document.getElementById('companion-link-status').textContent,
      note: document.getElementById('companion-note').textContent
    }))()`
  );
  const pastedRecord = await readLink();
  assert(afterPaste.input === "", "link code input was not cleared after pairing");
  assert(afterPaste.status.includes("Linked to Personal phone"), "link status after paste pairing is wrong: " + afterPaste.status);
  assert(afterPaste.note.includes("Encrypted phone link paired"), "paste pairing note is missing: " + afterPaste.note);
  assert(pastedRecord.mailbox !== qrRecord.mailbox, "paste pairing did not replace the link keys");
  await screenshot(cdp, screenshotDir, "companion-link-pasted.png");

  // 4. Add an alert, switch to Leaving, push the sealed alert to the relay.
  const alert = await fixture.send({
    cmd: "add_alert",
    level: "warning",
    title: "Porch sensor hot",
    body: "Porch temperature is 98 F.",
  });
  const alertId = alert.alert.id;
  await evaluate(cdp, "document.getElementById('companion-mode-leaving').click(); true");
  await waitFor(
    cdp,
    "document.getElementById('companion-mode-title').textContent === 'Leaving' && document.getElementById('companion-link-queue').textContent.includes('Sealed packets waiting on the hub: 1')",
    "Leaving mode to queue the sealed alert",
    timeoutMs
  );
  const leaving = await evaluate(
    cdp,
    `(() => ({
      alertRows: document.getElementById('companion-alerts').textContent,
      queue: document.getElementById('companion-link-queue').textContent,
      note: document.getElementById('companion-note').textContent
    }))()`
  );
  assert(leaving.alertRows.includes("Porch sensor hot"), "the new alert is not shown on the companion page");
  assert((await fixture.send({ cmd: "snapshot" })).snapshot.alerts.some((item) => item.id === alertId), "the hub snapshot does not hold the alert");

  await evaluate(cdp, "document.getElementById('companion-link-push').click(); true");
  await waitFor(
    cdp,
    "document.getElementById('companion-link-queue').textContent.includes('Sealed packets waiting on the hub: 0')",
    "the hub to push the sealed alert to the relay",
    timeoutMs
  );
  let stats = (await fixture.send({ cmd: "relay_stats" })).stats;
  assert(stats.envelopes === 1, "relay should hold one sealed envelope after push, got " + JSON.stringify(stats));

  // 5. Check relay inbox pulls, decrypts, renders and acknowledges the alert.
  await evaluate(cdp, "document.getElementById('companion-link-inbox-refresh').click(); true");
  try {
    await waitFor(
      cdp,
      "document.getElementById('companion-link-inbox-note').textContent.includes('Opened 1 sealed packet') && document.getElementById('companion-link-inbox').children.length === 1",
      "the phone to open the sealed alert from the relay inbox",
      timeoutMs
    );
  } catch (error) {
    const debug = await evaluate(
      cdp,
      `(() => ({
        note: document.getElementById('companion-link-inbox-note').textContent,
        noteHidden: document.getElementById('companion-link-inbox-note').hidden,
        rows: document.getElementById('companion-link-inbox').children.length,
        relay: (JSON.parse(localStorage.getItem('offgrid-companion-link-v1') || '{}') || {}).relay || '',
        errorNote: document.getElementById('companion-note').textContent
      }))()`
    );
    throw new Error(
      String((error && error.message) || error) +
        " | page=" + JSON.stringify(debug) +
        " | pageErrors=" + JSON.stringify(cdp.pageErrors)
    );
  }
  const inbox = await evaluate(
    cdp,
    `(() => {
      const item = document.querySelector('#companion-link-inbox li');
      return {
        note: document.getElementById('companion-link-inbox-note').textContent,
        rows: document.getElementById('companion-link-inbox').children.length,
        text: item ? item.textContent : '',
        stored: localStorage.getItem('offgrid-companion-inbox-v1') || ''
      };
    })()`
  );
  assert(inbox.note.includes("Opened 1 sealed packet"), "inbox note is wrong: " + inbox.note);
  assert(inbox.text.includes("Porch sensor hot"), "opened inbox item has no alert title: " + inbox.text);
  assert(inbox.text.includes("Porch temperature is 98 F."), "opened inbox item has no alert body: " + inbox.text);
  assert(inbox.text.includes("WARNING"), "opened inbox item has no level label: " + inbox.text);
  assert(inbox.stored.includes("Porch sensor hot"), "opened alert was not saved on the phone");
  stats = (await fixture.send({ cmd: "relay_stats" })).stats;
  assert(stats.envelopes === 0, "relay should drop the acknowledged envelope, got " + JSON.stringify(stats));
  await evaluate(cdp, "document.getElementById('companion-link-inbox').scrollIntoView({ block: 'center' })");
  await checkLayout("after opening the inbox");
  await screenshot(cdp, screenshotDir, "companion-link-inbox.png");

  // 6. A second inbox check is empty, and the opened alert survives a reload.
  await evaluate(cdp, "document.getElementById('companion-link-inbox-refresh').click(); true");
  await waitFor(
    cdp,
    "document.getElementById('companion-link-inbox-note').textContent.includes('No sealed packets are waiting on the relay') && document.getElementById('companion-link-inbox').children.length === 1",
    "a second inbox check to report no waiting packets",
    timeoutMs
  );
  await cdp.send("Page.reload", { ignoreCache: true });
  await waitFor(
    cdp,
    "document.readyState === 'complete' && document.getElementById('companion-link-status') && document.getElementById('companion-link-status').textContent.includes('Linked to Personal phone') && document.getElementById('companion-link-inbox').children.length === 1",
    "the saved link and opened alert to survive a reload",
    timeoutMs
  );
  const reloaded = await evaluate(
    cdp,
    `(() => ({
      status: document.getElementById('companion-link-status').textContent,
      note: document.getElementById('companion-link-inbox-note').textContent,
      text: document.getElementById('companion-link-inbox').textContent,
      mode: document.getElementById('companion-mode-title').textContent,
      search: location.search
    }))()`
  );
  assert(reloaded.text.includes("Porch sensor hot"), "opened alert is missing after reload: " + reloaded.text);
  assert(!reloaded.search.includes("link="), "link code returned to the address after reload");
  stats = (await fixture.send({ cmd: "snapshot" })).snapshot;
  assert(stats.link.paired === true, "hub link snapshot should stay paired");
  assert(stats.mode === "leaving", "hub mode should stay Leaving");
  assert(reloaded.note === "", "inbox note should reset on reload, got: " + reloaded.note);

  await checkLayout("after reload");
  await settlePage(cdp);
  if (cdp.pageErrors.length) {
    throw new Error("browser reported page errors: " + cdp.pageErrors.join(" | "));
  }
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  if (typeof WebSocket !== "function" || typeof fetch !== "function") {
    fail("Node 22 or newer is required for the built-in WebSocket client.", 2);
  }
  const browserPath = findBrowser(args.browser);
  if (!browserPath) {
    fail("no Chromium browser was found. Install Edge or Chrome, or set OFFGRID_BROWSER or --browser.", 2);
  }
  const python = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
  const profileDir = mkdtempSync(join(tmpdir(), "offgrid-companion-browser-profile-"));
  const screenshotDir = args.screenshots ? resolve(args.screenshots) : "";
  if (screenshotDir) mkdirSync(screenshotDir, { recursive: true });
  let fixture = null;
  let browser = null;
  let cdp = null;
  let browserLog = "";
  try {
    const child = spawn(python, ["-u", FIXTURE], {
      cwd: REPO_ROOT,
      stdio: ["pipe", "pipe", "pipe"],
      windowsHide: true,
    });
    fixture = new FixtureClient(child);
    const info = await Promise.race([
      fixture.ready,
      new Promise((_, reject) => setTimeout(() => reject(new Error("fixture did not become ready in time")), 30000)),
    ]);

    const browserArgs = [
      "--no-first-run",
      "--no-default-browser-check",
      "--disable-extensions",
      "--disable-background-networking",
      "--disable-sync",
      "--disable-gpu",
      "--remote-debugging-port=0",
      `--user-data-dir=${profileDir}`,
      "about:blank",
    ];
    if (!args.headed) browserArgs.unshift("--headless=new");
    browser = spawn(browserPath, browserArgs, {
      stdio: ["ignore", "pipe", "pipe"],
      windowsHide: true,
    });
    browser.stderr.on("data", (chunk) => {
      browserLog += chunk.toString("utf8");
      if (browserLog.length > 4000) browserLog = browserLog.slice(-4000);
    });
    browser.once("error", (error) => {
      browserLog += "\n" + String(error.message || error);
    });

    const devtoolsPort = await waitForDevtoolsPort(profileDir, args.timeoutMs);
    const started = Date.now();
    let target = null;
    while (Date.now() - started < args.timeoutMs) {
      try {
        const response = await fetch(`http://127.0.0.1:${devtoolsPort}/json/list`);
        const targets = await response.json();
        target = (Array.isArray(targets) ? targets : []).find(
          (item) => item && item.type === "page" && item.webSocketDebuggerUrl
        );
        if (target) break;
      } catch {
        /* DevTools HTTP endpoint may not be ready yet */
      }
      await sleep(100);
    }
    if (!target) throw new Error("the browser did not expose a page target");

    cdp = new CdpClient(target.webSocketDebuggerUrl);
    await cdp.connect(args.timeoutMs);
    await runCheck(cdp, fixture, info, args.timeoutMs, screenshotDir);
    console.log("COMPANION_BROWSER_CHECK_OK");
  } catch (error) {
    const detail = String((error && error.message) || error);
    const extra = browserLog.trim() ? "\nBrowser output:\n" + browserLog.trim().slice(-1200) : "";
    fail(detail + extra, 1);
  } finally {
    try {
      if (cdp) cdp.close();
    } catch {
      /* ignore */
    }
    try {
      if (browser && browser.exitCode === null) browser.kill();
    } catch {
      /* ignore */
    }
    try {
      if (fixture) fixture.close();
    } catch {
      /* ignore */
    }
    await sleep(200);
    try {
      rmSync(profileDir, { recursive: true, force: true, maxRetries: 8, retryDelay: 150 });
    } catch {
      /* a still-closing browser can hold a file on Windows; best effort */
    }
  }
}

main().catch((error) => {
  fail(String((error && error.message) || error), 1);
});
