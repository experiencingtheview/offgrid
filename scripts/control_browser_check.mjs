#!/usr/bin/env node
/**
 * Real-browser smoke check for the OffGrid Command Center.
 *
 * Uses only Node built-ins and an installed Chromium browser (Edge or Chrome).
 * It starts a temporary loopback Command Center through the Python fixture,
 * drives a headless browser through the Chrome DevTools Protocol, checks the
 * main sections, onboarding, search, a narrow phone viewport, accessible
 * control names, and Field large-text layout, and prints
 * CONTROL_BROWSER_CHECK_OK on success.  No third-party packages are needed.
 */

import { execFile, spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const SCRIPT_DIR = dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = resolve(SCRIPT_DIR, "..");
const FIXTURE = join(SCRIPT_DIR, "control_browser_fixture.py");

const sleep = (ms) => new Promise((resolveSleep) => setTimeout(resolveSleep, ms));

const runCommand = (command, args, timeout = 30000) =>
  new Promise((resolveCommand, rejectCommand) => {
    execFile(
      command,
      args,
      { cwd: REPO_ROOT, timeout, windowsHide: true },
      (error, stdout, stderr) => {
        if (error) {
          rejectCommand(
            new Error(
              String(stderr || stdout || error.message || error).trim().slice(-1200)
            )
          );
          return;
        }
        resolveCommand({ stdout: String(stdout || ""), stderr: String(stderr || "") });
      }
    );
  });

function fail(message, code = 1) {
  console.error("CONTROL_BROWSER_CHECK_FAIL: " + message);
  process.exit(code);
}

function parseArgs(argv) {
  const out = { browser: "", headed: false, timeoutMs: 45000 };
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
    } else if (arg === "--help" || arg === "-h") {
      console.log(
        "Usage: node scripts/control_browser_check.mjs [--browser PATH] [--headed] [--timeout MS]"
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

function waitForLine(stream, timeoutMs) {
  return new Promise((resolveLine, rejectLine) => {
    let buffer = "";
    const timer = setTimeout(() => {
      rejectLine(new Error("timed out waiting for the fixture port"));
    }, timeoutMs);
    const onData = (chunk) => {
      buffer += chunk.toString("utf8");
      const newline = buffer.indexOf("\n");
      if (newline === -1) return;
      clearTimeout(timer);
      stream.off("data", onData);
      resolveLine(buffer.slice(0, newline).trim());
    };
    stream.on("data", onData);
    stream.once("error", (error) => {
      clearTimeout(timer);
      rejectLine(error);
    });
  });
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
        // Browsers request /favicon.ico even when the page sets no icon.  A
        // missing favicon is not a page failure, but report every other URL.
        // The note conflict flow intentionally receives HTTP 409 and handles
        // it in the page, so its network log line is expected.
        const expectedConflict = /\/api\/library\/notes\/update/.test(url) && /\b409\b/.test(String(entry.text || ""));
        if (!/\/favicon\.ico(?:[?#]|$)/.test(url) && !expectedConflict) {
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
    "new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(resolve, 50))))"
  );
}

async function pressKey(cdp, keyName) {
  const keys = {
    Tab: { key: "Tab", code: "Tab", virtualKeyCode: 9, text: null },
    Enter: { key: "Enter", code: "Enter", virtualKeyCode: 13, text: "\r" },
    Space: { key: " ", code: "Space", virtualKeyCode: 32, text: " " },
  };
  const info = keys[keyName];
  if (!info) throw new Error("unsupported key for the browser check: " + keyName);
  const down = {
    type: info.text === null ? "rawKeyDown" : "keyDown",
    key: info.key,
    code: info.code,
    windowsVirtualKeyCode: info.virtualKeyCode,
    nativeVirtualKeyCode: info.virtualKeyCode,
  };
  if (info.text !== null) down.text = info.text;
  await cdp.send("Input.dispatchKeyEvent", down);
  await cdp.send("Input.dispatchKeyEvent", {
    type: "keyUp",
    key: info.key,
    code: info.code,
    windowsVirtualKeyCode: info.virtualKeyCode,
    nativeVirtualKeyCode: info.virtualKeyCode,
  });
}

async function collectContrastIssues(cdp, context, roots = [".sidebar", ".topbar", "[data-view-panel]:not([hidden])"]) {
  const result = await evaluate(
    cdp,
    `(() => {
      const parseColor = (text) => {
        const value = String(text || "").trim().toLowerCase();
        if (!value || value === "transparent") return { r: 0, g: 0, b: 0, a: 0 };
        const match = value.match(/^rgba?\\(([^)]+)\\)$/);
        if (!match) return null;
        const parts = match[1].split(/[\\s,\\/]+/).filter(Boolean);
        if (parts.length < 3) return null;
        const r = parseFloat(parts[0]);
        const g = parseFloat(parts[1]);
        const b = parseFloat(parts[2]);
        let a = 1;
        if (parts.length > 3) {
          const raw = String(parts[3]);
          a = raw.endsWith("%") ? parseFloat(raw) / 100 : parseFloat(raw);
        }
        if (![r, g, b, a].every(Number.isFinite)) return null;
        return { r: Math.min(255, Math.max(0, r)), g: Math.min(255, Math.max(0, g)), b: Math.min(255, Math.max(0, b)), a };
      };
      const linear = (channel) => {
        const value = channel / 255;
        return value <= 0.04045 ? value / 12.92 : Math.pow((value + 0.055) / 1.055, 2.4);
      };
      const luminance = (color) => 0.2126 * linear(color.r) + 0.7152 * linear(color.g) + 0.0722 * linear(color.b);
      const contrast = (first, second) => {
        const one = luminance(first);
        const two = luminance(second);
        return (Math.max(one, two) + 0.05) / (Math.min(one, two) + 0.05);
      };
      const backgroundFor = (element) => {
        let node = element;
        while (node && node.nodeType === 1) {
          const style = window.getComputedStyle(node);
          if (style.backgroundImage && style.backgroundImage !== "none") return null;
          if (style.opacity !== "" && parseFloat(style.opacity) < 0.999) return null;
          const background = parseColor(style.backgroundColor);
          if (!background) return null;
          if (background.a >= 0.999) return background;
          if (background.a > 0.001) return null;
          node = node.parentElement;
        }
        return { r: 255, g: 255, b: 255, a: 1 };
      };
      const roots = ${JSON.stringify(roots)};
      const seen = new Set();
      const issues = [];
      let checked = 0;
      outer:
      for (const selector of roots) {
        const root = document.querySelector(selector);
        if (!root) continue;
        const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
        let node = walker.nextNode();
        while (node) {
          const text = String(node.nodeValue || "").replace(/\\s+/g, " ").trim();
          const element = node.parentElement;
          node = walker.nextNode();
          if (!text || !element || seen.has(element)) continue;
          const tag = element.tagName;
          if (["SCRIPT", "STYLE", "NOSCRIPT", "OPTION", "SVG", "PATH"].includes(tag)) continue;
          if (element.closest("[hidden], .sr-only, [aria-hidden='true']")) continue;
          if (element.closest("button:disabled, input:disabled, select:disabled, textarea:disabled, [aria-disabled='true']")) continue;
          const style = window.getComputedStyle(element);
          const rect = element.getBoundingClientRect();
          if (rect.width < 2 || rect.height < 2) continue;
          if (style.display === "none" || style.visibility === "hidden" || parseFloat(style.opacity || "1") <= 0.01) continue;
          const foreground = parseColor(style.color);
          if (!foreground || foreground.a < 0.999) continue;
          const background = backgroundFor(element);
          if (!background) continue;
          seen.add(element);
          checked += 1;
          const fontSize = parseFloat(style.fontSize) || 14;
          const fontWeight = parseFloat(style.fontWeight) || 400;
          const large = fontSize >= 24 || (fontSize >= 18.66 && fontWeight >= 700);
          const required = large ? 3 : 4.5;
          const actual = contrast(foreground, background);
          if (actual + 0.01 < required) {
            const label = tag.toLowerCase() + (element.id ? "#" + element.id : "") + (element.className && typeof element.className === "string" ? "." + element.className.trim().split(/\\s+/).slice(0, 2).join(".") : "");
            issues.push({
              context: ${JSON.stringify(context)},
              element: label,
              text: text.slice(0, 48),
              foreground: style.color,
              background: "rgb(" + Math.round(background.r) + ", " + Math.round(background.g) + ", " + Math.round(background.b) + ")",
              ratio: Math.round(actual * 100) / 100,
              required
            });
            if (issues.length >= 20) break outer;
          }
          if (checked >= 350) break outer;
        }
      }
      return { checked, issues };
    })()`
  );
  return {
    checked: Number((result && result.checked) || 0),
    issues: Array.isArray(result && result.issues) ? result.issues : [],
    context,
  };
}

function onboardingScript() {
  return `(async () => {
    const current = await fetch('/api/onboarding', { credentials: 'same-origin' });
    const data = await current.json();
    if (data.first_run === false) return { skipped: true };
    const measured = data.measured && typeof data.measured === 'object' ? data.measured : {};
    const numberOr = (value, fallback) => {
      const n = Number(value);
      return Number.isFinite(n) && n > 0 ? n : fallback;
    };
    const ram = numberOr(measured.ram_gb, 0.5);
    const disk = numberOr(measured.disk_free_gb, 0.5);
    const ramLimit = Math.max(0.1, Math.min(0.5, ram * 0.5));
    const diskLimit = Math.max(0.1, Math.min(0.5, disk * 0.5));
    const modelLimit = Math.max(0.01, Math.min(0.1, diskLimit));
    const preferences = {
      goals: ['coding', 'homesteading'],
      topics: [],
      custom_topics: [],
      order_mode: 'recommended',
      experience: 'some',
      session_minutes: 15,
      style: 'hands-on',
      local_context: 'browser smoke check'
    };
    const payload = {
      limits: {
        ram_limit_gb: ramLimit,
        disk_limit_gb: diskLimit,
        cpu_threads: Math.max(1, Math.min(1, Math.floor(numberOr(measured.cpu_count, 1)))),
        vram_limit_gb: 0,
        allow_gpu: false,
        model_gb_max: modelLimit,
        on_demand_model: true
      },
      preferences,
      learning: { ...preferences },
      confirm: true
    };
    const response = await fetch('/api/onboarding', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    let result = {};
    try { result = await response.json(); } catch (ignored) {}
    return { skipped: false, status: response.status, ok: result.ok === true, error: result.error || '' };
  })()`;
}

// Interactive roles whose controls need an accessible name.  Chromium's
// accessibility tree supplies the computed name from text, labels, ARIA
// attributes, titles, and alt text, and marks hidden controls as ignored.
const INTERACTIVE_AX_ROLES = new Set([
  "button",
  "checkbox",
  "combobox",
  "link",
  "listbox",
  "menuitem",
  "menuitemcheckbox",
  "menuitemradio",
  "popupbutton",
  "radio",
  "searchbox",
  "slider",
  "spinbutton",
  "switch",
  "tab",
  "textbox",
  "togglebutton",
  "treeitem",
]);

async function describeAxNode(cdp, backendNodeId, role) {
  const fallback = {
    tag: String(role || "control").toLowerCase(),
    id: "",
    classes: "",
    type: "",
    hint: "",
    role: String(role || ""),
  };
  if (!backendNodeId) return fallback;
  try {
    const described = await cdp.send("DOM.describeNode", { backendNodeId });
    const node = (described && described.node) || {};
    const tag = String(node.nodeName || role || "control").toLowerCase();
    const attributes = {};
    const raw = Array.isArray(node.attributes) ? node.attributes : [];
    for (let index = 0; index + 1 < raw.length; index += 2) {
      attributes[String(raw[index]).toLowerCase()] = String(raw[index + 1] ?? "");
    }
    const classes = String(attributes.class || "")
      .trim()
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .join(".");
    let hint = String(
      attributes["aria-label"] || attributes.placeholder || attributes.title || attributes.value || ""
    )
      .replace(/\s+/g, " ")
      .trim()
      .slice(0, 40);
    if (!hint) {
      try {
        const html = await cdp.send("DOM.getOuterHTML", { backendNodeId });
        hint = String((html && html.outerHTML) || "")
          .replace(/<[^>]*>/g, " ")
          .replace(/\s+/g, " ")
          .trim()
          .slice(0, 40);
      } catch {
        /* the hint is optional */
      }
    }
    return {
      tag,
      id: attributes.id || "",
      classes,
      type: attributes.type || "",
      hint,
      role: String(role || ""),
    };
  } catch {
    return fallback;
  }
}

async function collectAccessibilityIssues(cdp) {
  const tree = await cdp.send("Accessibility.getFullAXTree");
  const nodes = Array.isArray(tree && tree.nodes) ? tree.nodes : [];
  const issues = [];
  const seen = new Set();
  for (const node of nodes) {
    if (!node || node.ignored === true) continue;
    const role = String((node.role && node.role.value) || "").trim().toLowerCase();
    if (!INTERACTIVE_AX_ROLES.has(role)) continue;
    const name = String((node.name && node.name.value) || "").trim();
    if (name) continue;
    const details = await describeAxNode(cdp, node.backendDOMNodeId, role);
    const key = [details.tag, details.id, details.classes, details.type, details.hint].join("|");
    if (seen.has(key)) continue;
    seen.add(key);
    issues.push(details);
    if (issues.length >= 20) break;
  }
  return issues;
}

async function runCheck(cdp, appUrl, timeoutMs, workspaceRoot) {
  await cdp.send("Page.enable");
  await cdp.send("Runtime.enable");
  await cdp.send("Log.enable");
  await cdp.send("Network.enable");
  await cdp.send("DOM.enable");
  await cdp.send("Accessibility.enable");
  await cdp.send("Page.navigate", { url: appUrl });
  await waitFor(
    cdp,
    "document.readyState === 'complete' && !!document.getElementById('app-shell')",
    "the Command Center page to load",
    timeoutMs
  );
  const title = await evaluate(cdp, "document.title");
  if (title !== "OffGrid Command Center") {
    throw new Error("unexpected page title: " + String(title));
  }

  const onboarding = await evaluate(cdp, onboardingScript());
  if (!onboarding || onboarding.skipped !== true) {
    if (!onboarding || onboarding.ok !== true) {
      throw new Error("onboarding setup failed: " + JSON.stringify(onboarding || {}));
    }
    await cdp.send("Page.reload", { ignoreCache: true });
    await waitFor(
      cdp,
      "document.readyState === 'complete' && !!document.getElementById('app-shell')",
      "the Command Center page to reload after setup",
      timeoutMs
    );
  }
  await waitFor(
    cdp,
    "Boolean(document.getElementById('onboarding-overlay') && document.getElementById('onboarding-overlay').hidden)",
    "the onboarding overlay to close",
    timeoutMs
  );
  await waitFor(
    cdp,
    "Boolean(document.getElementById('model-pill') && !/checking/i.test(document.getElementById('model-pill').textContent || ''))",
    "the model status to load",
    timeoutMs
  );
  await cdp.send("Emulation.setDeviceMetricsOverride", {
    width: 1280,
    height: 900,
    deviceScaleFactor: 1,
    mobile: false,
  });

  const accessibilityIssues = [];
  const seenAccessibility = new Set();
  const recordAccessibility = async (context) => {
    await settlePage(cdp);
    const issues = await collectAccessibilityIssues(cdp);
    for (const issue of issues) {
      const key = [context, issue.tag, issue.id, issue.classes, issue.type, issue.hint].join("|");
      if (seenAccessibility.has(key)) continue;
      seenAccessibility.add(key);
      accessibilityIssues.push({ ...issue, context });
    }
  };
  const contrastIssues = [];
  const seenContrast = new Set();
  let contrastChecked = 0;
  const recordContrast = async (context) => {
    await settlePage(cdp);
    const result = await collectContrastIssues(cdp, context);
    contrastChecked += result.checked;
    for (const issue of result.issues) {
      const key = [issue.context, issue.element, issue.text, issue.foreground, issue.background, issue.ratio].join("|");
      if (seenContrast.has(key)) continue;
      seenContrast.add(key);
      contrastIssues.push(issue);
    }
  };
  const checkNoHorizontalOverflow = async (label) => {
    const overflow = await evaluate(
      cdp,
      "(() => { const doc = document.documentElement; const body = document.body; return { width: window.innerWidth, scrollWidth: Math.max(doc ? doc.scrollWidth : 0, body ? body.scrollWidth : 0) }; })()"
    );
    if (!overflow || Number(overflow.scrollWidth) > Number(overflow.width) + 2) {
      throw new Error("horizontal overflow on " + label + ": " + JSON.stringify(overflow || {}));
    }
  };
  const assertVisibleInViewport = async (selectors, label) => {
    const missing = await evaluate(
      cdp,
      `(() => {
        const missing = [];
        for (const selector of ${JSON.stringify(selectors)}) {
          const el = document.querySelector(selector);
          if (!el) { missing.push(selector + " (missing)"); continue; }
          const rect = el.getBoundingClientRect();
          const style = window.getComputedStyle(el);
          const visible = rect.width > 0 && rect.height > 0 && style.display !== "none" && style.visibility !== "hidden" && !el.closest("[hidden]");
          const inside = rect.left >= -2 && rect.right <= window.innerWidth + 2;
          if (!visible || !inside || Boolean(el.disabled)) {
            missing.push(selector + " (" + Math.round(rect.left) + ".." + Math.round(rect.right) + " of " + window.innerWidth + (el.disabled ? ", disabled" : "") + ")");
          }
        }
        return missing;
      })()`
    );
    if (Array.isArray(missing) && missing.length) {
      throw new Error("key controls are not usable on " + label + ": " + missing.join(", "));
    }
  };

  const views = ["home", "control", "learn", "field", "hub", "security", "library", "coding", "system"];
  for (const view of views) {
    if (view === "system") {
      // Clear endpoint status text so the wait below can only resolve after
      // the System view loads fresh model endpoint settings.
      await evaluate(
        cdp,
        "(() => { for (const id of ['local-endpoint-status', 'peer-status']) { const node = document.getElementById(id); if (node) node.textContent = ''; } return true; })()"
      );
    }
    const clicked = await evaluate(
      cdp,
      `(() => {
        const button = document.querySelector('.nav-button[data-view="${view}"]');
        if (!button) return false;
        button.click();
        return true;
      })()`
    );
    if (!clicked) throw new Error("navigation button missing for " + view);
    await waitFor(
      cdp,
      `window.location.hash === '#${view}' && Boolean(document.querySelector('[data-view-panel="${view}"]') && !document.querySelector('[data-view-panel="${view}"]').hidden)`,
      "the " + view + " view to open",
      timeoutMs
    );
    if (view === "learn") {
      await waitFor(
        cdp,
        "document.querySelectorAll('#language-pack-list .language-pack-row').length === 18 && document.querySelectorAll('#language-select option').length === 0 && !!document.getElementById('language-empty') && !document.getElementById('language-empty').hidden",
        "the Language lab overview and language pack list to load on the Learn view",
        timeoutMs
      );
      const scoutIdle = await evaluate(
        cdp,
        `(async () => {
          const waitUntil = async (test, label) => {
            const deadline = Date.now() + 20000;
            while (Date.now() < deadline) {
              if (test()) return true;
              await new Promise((resolve) => setTimeout(resolve, 100));
            }
            return label;
          };
          const image = document.getElementById('language-scout');
          if (!image) return { ok: false, step: 'missing node' };
          const loaded = await waitUntil(() => image.complete && image.naturalWidth > 0 && image.getAttribute('src') === './assets/characters/scout/scout-master-fixed-eyes.webp', 'scout idle image');
          if (loaded !== true) {
            const fallback = await waitUntil(() => image.complete && image.naturalWidth > 0 && image.getAttribute('src') === './assets/characters/scout/scout-teacher.webp', 'scout idle image fallback');
            if (fallback === true) return { ok: true, src: image.getAttribute('src'), width: image.naturalWidth, height: image.naturalHeight, mood: image.dataset.mood || '' };
          }
          if (loaded !== true) return { ok: false, step: 'idle load', detail: loaded, src: image.getAttribute('src') };
          return { ok: true, src: image.getAttribute('src'), width: image.naturalWidth, height: image.naturalHeight, mood: image.dataset.mood || '' };
        })()`
      );
      if (!scoutIdle || scoutIdle.ok !== true || scoutIdle.width < 64 || scoutIdle.height < 64) {
        throw new Error("the Language lab Scout image did not load: " + JSON.stringify(scoutIdle || {}));
      }
      const packPicker = await evaluate(
        cdp,
        `(async () => {
          const list = document.getElementById('language-pack-list');
          const select = document.getElementById('language-select');
          if (!list || !select) return { ok: false, step: 'missing nodes' };
          const waitUntil = async (test, label) => {
            const deadline = Date.now() + 20000;
            while (Date.now() < deadline) {
              if (test()) return true;
              await new Promise((resolve) => setTimeout(resolve, 100));
            }
            return label;
          };
          const findRow = (prefix) => Array.from(list.querySelectorAll('.language-pack-row')).find((row) => {
            const strong = row.querySelector('strong');
            return strong && new RegExp('^' + prefix).test(strong.textContent || '');
          });
          const frRow = findRow('French');
          if (!frRow) return { ok: false, step: 'pack rows' };
          const detail = String((frRow.querySelector('.item-detail') || {}).textContent || '');
          const sizeOk = /about \\d+ (KB|MB)|\\d+ bytes/.test(detail);
          const tierOk = detail.includes('Tier 1 only');
          const codes = Array.from(list.querySelectorAll('button[data-pack-code]')).map((button) => button.getAttribute('data-pack-code') || '');
          if (codes.length !== 18) return { ok: false, step: 'pack codes', count: codes.length };
          const response = await fetch('/api/language-packs', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
            body: JSON.stringify({ selected: codes })
          });
          if (!response.ok) return { ok: false, step: 'install all', status: response.status };
          const refresh = document.getElementById('language-refresh');
          if (!refresh) return { ok: false, step: 'refresh missing' };
          refresh.click();
          const installed = await waitUntil(() => select.options.length === 18 && list.querySelectorAll('.language-pack-row').length === 18 && findRow('French') && findRow('French').querySelector('button[data-pack-action="remove"]'), 'install refresh');
          if (installed !== true) return { ok: false, step: 'install wait', detail: installed };
          const frRemove = findRow('French').querySelector('button[data-pack-action="remove"]');
          if (!frRemove) return { ok: false, step: 'remove button missing' };
          frRemove.click();
          const removed = await waitUntil(() => select.options.length === 17 && findRow('French') && findRow('French').querySelector('button[data-pack-action="add"]'), 'remove refresh');
          if (removed !== true) return { ok: false, step: 'remove wait', detail: removed };
          const frAdd = findRow('French').querySelector('button[data-pack-action="add"]');
          if (!frAdd) return { ok: false, step: 'add button missing' };
          frAdd.click();
          const restored = await waitUntil(() => select.options.length === 18 && findRow('French') && findRow('French').querySelector('button[data-pack-action="remove"]'), 'restore refresh');
          if (restored !== true) return { ok: false, step: 'restore wait', detail: restored };
          const lifeReady = await waitUntil(() => {
            const life = document.getElementById('language-start-life');
            const scenarioCounts = document.getElementById('language-scenario-counts');
            return Boolean(life && !life.disabled && scenarioCounts && scenarioCounts.textContent && document.querySelectorAll('#language-scenarios .language-scenario-card').length >= 1 && document.querySelectorAll('#language-tiers .language-tier-row').length === 4 && document.querySelectorAll('#language-honesty-flags .language-honesty-flag').length === 3 && document.getElementById('language-base') && document.getElementById('language-base').options.length === 18);
          }, 'life first and scenario sections');
          if (lifeReady !== true) return { ok: false, step: 'life first wait', detail: lifeReady };
          return { ok: true, sizeOk, tierOk, rows: list.querySelectorAll('.language-pack-row').length, options: select.options.length };
        })()`
      );
      if (!packPicker || packPicker.ok !== true || packPicker.sizeOk !== true || packPicker.tierOk !== true) {
        throw new Error("the Language lab language pack picker failed: " + JSON.stringify(packPicker || {}));
      }
      await waitFor(
        cdp,
        "document.querySelectorAll('#language-groups > *').length === 4 && document.querySelectorAll('#language-mastery > *').length === 33 && document.querySelectorAll('#language-select option').length === 18",
        "the Language lab overview to load on the Learn view",
        timeoutMs
      );
      const languageSwitch = await evaluate(
        cdp,
        `(async () => {
          const select = document.getElementById('language-select');
          const mastery = document.getElementById('language-mastery');
          const groups = document.getElementById('language-groups');
          if (!select || !mastery || !groups) return { ok: false, step: 'missing nodes' };
          const waitUntil = async (test, label) => {
            const deadline = Date.now() + 20000;
            while (Date.now() < deadline) {
              if (test()) return true;
              await new Promise((resolve) => setTimeout(resolve, 100));
            }
            return label;
          };
          const rowDir = () => {
            const strong = mastery.querySelector(':scope > * strong');
            return strong ? { dir: strong.getAttribute('dir') || '', lang: strong.getAttribute('lang') || '' } : { dir: '', lang: '' };
          };
          select.value = 'ar';
          select.dispatchEvent(new Event('change', { bubbles: true }));
          const arabic = await waitUntil(() => mastery.children.length === 12 && groups.children.length === 4 && rowDir().dir === 'rtl' && rowDir().lang === 'ar', 'arabic load');
          if (arabic !== true) return { ok: false, step: 'arabic', detail: arabic };
          const arabicInfo = { rows: mastery.children.length, option: select.value, ...rowDir() };
          select.value = 'ur';
          select.dispatchEvent(new Event('change', { bubbles: true }));
          const urdu = await waitUntil(() => select.value === 'ur' && mastery.children.length === 12 && groups.children.length === 4 && rowDir().dir === 'rtl' && rowDir().lang === 'ur', 'urdu load');
          if (urdu !== true) return { ok: false, step: 'urdu', detail: urdu };
          const urduInfo = { rows: mastery.children.length, option: select.value, ...rowDir() };
          select.value = 'es';
          select.dispatchEvent(new Event('change', { bubbles: true }));
          const spanish = await waitUntil(() => select.value === 'es' && mastery.children.length === 33 && rowDir().dir === 'ltr' && rowDir().lang === 'es', 'spanish return');
          if (spanish !== true) return { ok: false, step: 'spanish', detail: spanish };
          return { ok: true, arabicInfo, urduInfo, spanishRows: mastery.children.length };
        })()`
      );
      if (!languageSwitch || languageSwitch.ok !== true) {
        throw new Error("the Language lab course switch failed: " + JSON.stringify(languageSwitch || {}));
      }
      if (
        languageSwitch.arabicInfo.dir !== "rtl" || languageSwitch.arabicInfo.lang !== "ar" ||
        languageSwitch.urduInfo.dir !== "rtl" || languageSwitch.urduInfo.lang !== "ur"
      ) {
        throw new Error("the Language lab RTL attributes are wrong: " + JSON.stringify(languageSwitch));
      }
      const arabicLesson = await evaluate(
        cdp,
        `(async () => {
          const select = document.getElementById('language-select');
          const mastery = document.getElementById('language-mastery');
          const waitUntil = async (test, label) => {
            const deadline = Date.now() + 20000;
            while (Date.now() < deadline) {
              if (test()) return true;
              await new Promise((resolve) => setTimeout(resolve, 100));
            }
            return label;
          };
          const attrs = (id) => {
            const node = document.getElementById(id);
            return { dir: node ? (node.getAttribute('dir') || '') : '', lang: node ? (node.getAttribute('lang') || '') : '' };
          };
          select.value = 'ar';
          select.dispatchEvent(new Event('change', { bubbles: true }));
          const loaded = await waitUntil(() => {
            const strong = mastery.querySelector(':scope > * strong');
            return select.value === 'ar' && mastery.children.length === 12 && strong && strong.getAttribute('dir') === 'rtl' && strong.getAttribute('lang') === 'ar';
          }, 'arabic reload');
          if (loaded !== true) return { ok: false, step: 'select', detail: loaded };
          const start = document.getElementById('language-start-daily');
          if (!start || start.disabled) return { ok: false, step: 'start button' };
          start.click();
          const started = await waitUntil(() => {
            const panel = document.getElementById('language-lesson');
            const source = attrs('language-source');
            const reveal = attrs('language-reveal-text');
            const input = attrs('language-write-input');
            const options = document.querySelectorAll('#language-options .language-option');
            const scout = document.getElementById('language-scout');
            return Boolean(panel && !panel.hidden && source.dir === 'rtl' && source.lang === 'ar' && reveal.dir === 'rtl' && reveal.lang === 'ar' && input.dir === 'rtl' && input.lang === 'ar' && options.length >= 2 && scout && scout.getAttribute('src') === './assets/characters/scout/scout-teacher.webp' && scout.dataset.mood === 'teaching' && scout.complete && scout.naturalWidth > 0);
          }, 'arabic lesson');
          if (started !== true) return { ok: false, step: 'lesson', detail: started };
          const options = Array.from(document.querySelectorAll('#language-options .language-option'));
          const scout = document.getElementById('language-scout');
          return {
            ok: true,
            source: attrs('language-source'),
            reveal: attrs('language-reveal-text'),
            input: attrs('language-write-input'),
            prompt: attrs('language-prompt'),
            optionDirs: options.map((button) => (button.getAttribute('dir') || '') + '/' + (button.getAttribute('lang') || '')),
            scout: { src: scout.getAttribute('src'), mood: scout.dataset.mood || '', width: scout.naturalWidth, height: scout.naturalHeight },
          };
        })()`
      );
      if (!arabicLesson || arabicLesson.ok !== true) {
        throw new Error("the Arabic lesson drill did not render: " + JSON.stringify(arabicLesson || {}));
      }
      if (
        arabicLesson.source.dir !== "rtl" || arabicLesson.reveal.dir !== "rtl" || arabicLesson.input.dir !== "rtl" ||
        arabicLesson.prompt.dir === "rtl" || arabicLesson.optionDirs.some((item) => item === "rtl/ar")
      ) {
        throw new Error("the Arabic lesson drill attributes are wrong: " + JSON.stringify(arabicLesson));
      }
      if (
        !arabicLesson.scout ||
        arabicLesson.scout.src !== "./assets/characters/scout/scout-teacher.webp" ||
        arabicLesson.scout.mood !== "teaching" ||
        arabicLesson.scout.width < 64 ||
        arabicLesson.scout.height < 64
      ) {
        throw new Error("the Language lab Scout lesson image is wrong: " + JSON.stringify(arabicLesson.scout || {}));
      }
      await cdp.send("Page.reload", { ignoreCache: true });
      await waitFor(
        cdp,
        "document.readyState === 'complete' && !!document.getElementById('app-shell') && !!document.getElementById('language-select') && document.getElementById('language-select').value === 'ar' && document.getElementById('language-select').options.length === 18 && document.querySelectorAll('#language-mastery > *').length === 12 && !!document.getElementById('language-lesson') && !document.getElementById('language-lesson').hidden && document.getElementById('language-source').getAttribute('dir') === 'rtl' && document.getElementById('language-source').getAttribute('lang') === 'ar' && !!document.getElementById('language-scout') && document.getElementById('language-scout').getAttribute('src') === './assets/characters/scout/scout-teacher.webp' && document.getElementById('language-scout').complete && document.getElementById('language-scout').naturalWidth > 0",
        "the Language lab to resume the Arabic course after reload",
        timeoutMs
      );
      const returnedToSpanish = await evaluate(
        cdp,
        `(() => {
          const select = document.getElementById('language-select');
          if (!select) return false;
          select.value = 'es';
          select.dispatchEvent(new Event('change', { bubbles: true }));
          return true;
        })()`
      );
      if (!returnedToSpanish) throw new Error("the Language lab selector was missing after reload");
      await waitFor(
        cdp,
        "document.getElementById('language-select').value === 'es' && document.querySelectorAll('#language-mastery > *').length === 33 && !!document.getElementById('language-scout') && document.getElementById('language-scout').getAttribute('src') === './assets/characters/scout/scout-master-fixed-eyes.webp' && document.getElementById('language-scout').complete && document.getElementById('language-scout').naturalWidth > 0",
        "the Language lab to return to Spanish after reload",
        timeoutMs
      );
      const scoutStates = await evaluate(
        cdp,
        `(async () => {
          const waitUntil = async (test, label, ms) => {
            const deadline = Date.now() + (ms || 20000);
            while (Date.now() < deadline) {
              if (test()) return true;
              await new Promise((resolve) => setTimeout(resolve, 100));
            }
            return label;
          };
          const image = () => document.getElementById('language-scout');
          const imageOk = (mood, name) => {
            const img = image();
            return Boolean(img && img.getAttribute('src') === './assets/characters/scout/' + name && img.dataset.mood === mood && img.complete && img.naturalWidth > 0);
          };
          const setInput = (value) => {
            const input = document.getElementById('language-write-input');
            if (!input) return false;
            input.value = value;
            input.dispatchEvent(new Event('input', { bubbles: true }));
            return true;
          };
          const waitReady = () => waitUntil(() => {
            const lesson = typeof state !== 'undefined' ? state.languageLesson : null;
            const step = lesson && Array.isArray(lesson.steps) ? lesson.steps[Number(state.languageStep || 0)] : null;
            const panel = document.getElementById('language-lesson');
            const feedback = document.getElementById('language-feedback');
            const next = document.getElementById('language-next');
            return Boolean(step && panel && !panel.hidden && feedback && feedback.hidden && next && next.hidden && imageOk('teaching', 'scout-teacher.webp'));
          }, 'next step ready');
          const start = document.getElementById('language-start-daily');
          if (!start || start.disabled) return { ok: false, step: 'start missing' };
          start.click();
          const started = await waitReady();
          if (started !== true) return { ok: false, step: 'start', detail: started };
          const observed = [];
          let wrongSeen = false;
          let correctSeen = false;
          let completeSeen = false;
          for (let guard = 0; guard < 10 && !completeSeen; guard += 1) {
            const step = state.languageLesson.steps[Number(state.languageStep || 0)];
            const skill = String(step.skill || 'reading').toLowerCase();
            const answer = String(step.answer || '');
            const pickOption = (wanted) => {
              const buttons = Array.from(document.querySelectorAll('#language-options .language-option'));
              const button = buttons.find((item) => (wanted ? (item.textContent || '').trim() === answer.trim() : (item.textContent || '').trim() !== answer.trim()));
              if (!button) return false;
              button.click();
              return true;
            };
            if (!wrongSeen) {
              let sent = false;
              if (skill === 'writing') {
                sent = setInput('zzzz-not-the-answer') && Boolean(document.getElementById('language-write-submit'));
                if (sent) document.getElementById('language-write-submit').click();
              } else if (skill === 'speaking') {
                const button = document.getElementById('language-try-again');
                sent = Boolean(button);
                if (button) button.click();
              } else {
                sent = pickOption(false);
              }
              if (!sent) return { ok: false, step: 'wrong submit', skill };
              const wrongReady = await waitUntil(() => {
                const feedback = document.getElementById('language-feedback');
                return Boolean(feedback && !feedback.hidden && feedback.classList.contains('bad') && imageOk('wrong', 'scout-expr-confused.webp'));
              }, 'wrong feedback');
              if (wrongReady !== true) return { ok: false, step: 'wrong state', detail: wrongReady, skill };
              wrongSeen = true;
              observed.push('wrong');
            }
            let sentCorrect = false;
            if (skill === 'writing') {
              sentCorrect = setInput(answer) && Boolean(document.getElementById('language-write-submit'));
              if (sentCorrect) document.getElementById('language-write-submit').click();
            } else if (skill === 'speaking') {
              const button = document.getElementById('language-said');
              sentCorrect = Boolean(button);
              if (button) button.click();
            } else {
              sentCorrect = pickOption(true);
            }
            if (!sentCorrect) return { ok: false, step: 'correct submit', skill };
            const correctReady = await waitUntil(() => {
              const feedback = document.getElementById('language-feedback');
              const next = document.getElementById('language-next');
              return Boolean(feedback && !feedback.hidden && feedback.classList.contains('good') && next && !next.hidden && (imageOk('correct', 'scout-thumbs-up.webp') || imageOk('complete', 'scout-expr-celebrating.webp')));
            }, 'correct feedback');
            if (correctReady !== true) return { ok: false, step: 'correct state', detail: correctReady, skill };
            const next = document.getElementById('language-next');
            if (next.dataset.completed === '1') {
              if (!imageOk('complete', 'scout-expr-celebrating.webp')) return { ok: false, step: 'complete image', mood: image().dataset.mood, src: image().getAttribute('src') };
              next.click();
              const finished = await waitUntil(() => {
                const feedback = document.getElementById('language-feedback');
                return Boolean(feedback && !feedback.hidden && feedback.classList.contains('good') && /Lesson complete/i.test(feedback.textContent || '') && imageOk('complete', 'scout-expr-celebrating.webp'));
              }, 'lesson complete');
              if (finished !== true) return { ok: false, step: 'finish', detail: finished };
              completeSeen = true;
              observed.push('complete');
            } else {
              if (!imageOk('correct', 'scout-thumbs-up.webp')) return { ok: false, step: 'correct image', mood: image().dataset.mood, src: image().getAttribute('src') };
              correctSeen = true;
              observed.push('correct');
              next.click();
              const nextReady = await waitReady();
              if (nextReady !== true) return { ok: false, step: 'next step', detail: nextReady };
            }
          }
          return { ok: Boolean(wrongSeen && correctSeen && completeSeen), wrong: wrongSeen, correct: correctSeen, complete: completeSeen, observed };
        })()`
      );
      if (!scoutStates || scoutStates.ok !== true) {
        throw new Error("the Language lab Scout answer states failed: " + JSON.stringify(scoutStates || {}));
      }
      const lifeAndScenario = await evaluate(
        cdp,
        `(async () => {
          const waitUntil = async (test, label, ms) => {
            const deadline = Date.now() + (ms || 20000);
            while (Date.now() < deadline) {
              if (test()) return true;
              await new Promise((resolve) => setTimeout(resolve, 100));
            }
            return label;
          };
          const scout = () => document.getElementById('language-scout');
          const life = document.getElementById('language-start-life');
          if (!life || life.disabled) return { ok: false, step: 'life button' };
          life.click();
          const lifeOk = await waitUntil(() => {
            const lesson = typeof state !== 'undefined' ? state.languageLesson : null;
            const info = typeof state !== 'undefined' ? state.language : null;
            const steps = lesson && Array.isArray(lesson.steps) ? lesson.steps : [];
            const lifeIds = info && info.life_first && Array.isArray(info.life_first.phrase_ids) ? info.life_first.phrase_ids : [];
            return Boolean(lesson && lesson.mode === 'life_first' && steps.length >= 1 && lifeIds.length && lifeIds.slice(0, 12).includes(steps[0].phrase_id) && scout() && scout().getAttribute('src') === './assets/characters/scout/scout-teacher.webp' && scout().dataset.mood === 'teaching');
          }, 'life first lesson');
          if (lifeOk !== true) return { ok: false, step: 'life lesson', detail: lifeOk };
          const play = document.querySelector('#language-scenarios .language-scenario-play');
          if (!play) return { ok: false, step: 'scenario button' };
          play.click();
          const scenarioOk = await waitUntil(() => {
            const lesson = typeof state !== 'undefined' ? state.languageLesson : null;
            const source = document.getElementById('language-source');
            const options = Array.from(document.querySelectorAll('#language-options .language-option'));
            return Boolean(lesson && lesson.mode === 'scenario' && lesson.scenario && lesson.steps && lesson.steps.length >= 1 && source && source.getAttribute('dir') === 'ltr' && source.getAttribute('lang') === 'en' && options.length >= 2 && options.every((button) => button.getAttribute('dir') === 'ltr' && button.getAttribute('lang') === 'es') && scout() && scout().getAttribute('src') === './assets/characters/scout/scout-costume-mechanic.webp' && scout().dataset.mood === 'teaching' && scout().complete && scout().naturalWidth > 0);
          }, 'scenario role-play');
          if (scenarioOk !== true) return { ok: false, step: 'scenario lesson', detail: scenarioOk };
          const step = state.languageLesson.steps[0];
          const answer = String(step.answer || '');
          const button = Array.from(document.querySelectorAll('#language-options .language-option')).find((item) => (item.textContent || '').trim() === answer.trim());
          if (!button) return { ok: false, step: 'scenario option' };
          button.click();
          const answered = await waitUntil(() => {
            const feedback = document.getElementById('language-feedback');
            return Boolean(feedback && !feedback.hidden && feedback.classList.contains('good') && scout() && scout().getAttribute('src') === './assets/characters/scout/scout-costume-mechanic.webp' && scout().dataset.costume === 'scout-costume-mechanic.webp');
          }, 'scenario answer');
          if (answered !== true) return { ok: false, step: 'scenario answer wait', detail: answered };
          return { ok: true, lifeMode: 'life_first', scenarioMode: 'scenario', costume: scout().dataset.costume || '' };
        })()`
      );
      if (!lifeAndScenario || lifeAndScenario.ok !== true) {
        throw new Error("the Language lab Life First and scenario wiring failed: " + JSON.stringify(lifeAndScenario || {}));
      }
      const refocused = await evaluate(
        cdp,
        `(() => {
          const select = document.getElementById('language-select');
          if (!select || typeof select.focus !== 'function') return false;
          select.focus();
          return document.activeElement === select;
        })()`
      );
      if (!refocused) throw new Error("the Language lab selector could not take focus after reload");
    }
    await recordAccessibility("view " + view);
    const focusAfterView = await evaluate(
      cdp,
      `(() => {
        const active = document.activeElement;
        const panel = document.querySelector('[data-view-panel="${view}"]');
        const ok = Boolean(active && active !== document.body && active !== document.documentElement && panel && !panel.hidden && (active.id === "view-title" || panel.contains(active) || active.closest(".topbar") || active.closest(".sidebar")));
        return { ok, id: active ? active.id : "", tag: active ? active.tagName : "" };
      })()`
    );
    if (!focusAfterView || focusAfterView.ok !== true) {
      throw new Error("focus was lost after opening the " + view + " view: " + JSON.stringify(focusAfterView || {}));
    }
    await recordContrast("view " + view);
  }
  await waitFor(
    cdp,
    "Boolean(document.getElementById('model-state-line') && !/checking/i.test(document.getElementById('model-state-line').textContent || '') && document.getElementById('model-housekeeping'))",
    "the System model panel to load",
    timeoutMs
  );
  await waitFor(
    cdp,
    "Boolean(document.getElementById('model-disk-line') && (document.getElementById('model-disk-line').textContent || '').trim().length > 0)",
    "the model disk space plan line",
    timeoutMs
  );
  // The System view refreshes the saved model endpoint settings. The status
  // text was cleared before the view opened, so this wait resolves only after
  // that refresh. Do not click the loopback endpoint Check button sooner.
  await waitFor(
    cdp,
    "Boolean((document.getElementById('local-endpoint-status').textContent || '').includes('Chat uses the embedded model or an enabled local-network machine.') && (document.getElementById('peer-status').textContent || '').includes('Mode: embedded'))",
    "the saved model endpoint settings to load",
    timeoutMs
  );

  const chatControls = await evaluate(
    cdp,
    "['home-chat-stop','home-chat-retry','home-chat-edit-last','chat-memory-progress','chat-memory-label','chat-route-note'].every((id) => Boolean(document.getElementById(id)))"
  );
  if (!chatControls) throw new Error("Chat follow-up controls are missing");

  // Loopback local-model endpoint card: check, save, route labels, setup copy and disable.
  const modelServer = createServer((request, response) => {
    if (request.method === "GET" && request.url === "/v1/models") {
      response.writeHead(200, { "Content-Type": "application/json" });
      response.end(JSON.stringify({
        object: "list",
        data: [{ id: "muse-glimmer-1.5:latest" }, { id: "other-model" }],
      }));
      return;
    }
    response.writeHead(404);
    response.end();
  });
  await new Promise((resolveListen) => modelServer.listen(0, "127.0.0.1", resolveListen));
  const loopbackEndpointUrl = `http://127.0.0.1:${modelServer.address().port}/v1`;
  try {
    const openedEndpointCard = await evaluate(
      cdp,
      `(() => {
        const card = document.getElementById('local-endpoint-card');
        const enabled = document.getElementById('local-endpoint-enabled');
        const url = document.getElementById('local-endpoint-url');
        const model = document.getElementById('local-endpoint-model');
        const check = document.getElementById('local-endpoint-check');
        if (!card || !enabled || !url || !model || !check) return false;
        card.open = true;
        enabled.checked = true;
        enabled.dispatchEvent(new Event('change', { bubbles: true }));
        url.value = ${JSON.stringify(loopbackEndpointUrl)};
        url.dispatchEvent(new Event('input', { bubbles: true }));
        model.value = 'muse-glimmer-1.5';
        model.dispatchEvent(new Event('input', { bubbles: true }));
        check.click();
        return true;
      })()`
    );
    if (!openedEndpointCard) throw new Error("the loopback endpoint card controls are missing");
    await waitFor(
      cdp,
      "Boolean((document.getElementById('local-endpoint-check-note').textContent || '').includes('lists muse-glimmer-1.5') && (document.getElementById('local-endpoint-check-note').textContent || '').includes('Model listed: muse-glimmer-1.5') && (document.getElementById('local-endpoint-check-note').textContent || '').includes('Last checked:') && !document.getElementById('local-endpoint-use').hidden && !document.getElementById('local-endpoint-models-toggle').hidden)",
      "the loopback endpoint check result and actions",
      timeoutMs
    );
    // A missing model name shows close matches and hides Use this endpoint.
    await evaluate(
      cdp,
      `(() => {
        const model = document.getElementById('local-endpoint-model');
        model.value = 'muse-glimmer-1.6';
        model.dispatchEvent(new Event('input', { bubbles: true }));
        document.getElementById('local-endpoint-check').click();
        return true;
      })()`
    );
    await waitFor(
      cdp,
      "Boolean((document.getElementById('local-endpoint-check-note').textContent || '').includes('does not list muse-glimmer-1.6') && (document.getElementById('local-endpoint-check-note').textContent || '').includes('Close matches: muse-glimmer-1.5:latest') && document.getElementById('local-endpoint-use').hidden === true)",
      "the loopback endpoint close matches",
      timeoutMs
    );
    // Check again with the listed model, show models, pick one, then check again.
    await evaluate(
      cdp,
      `(() => {
        document.getElementById('local-endpoint-model').value = 'muse-glimmer-1.5';
        document.getElementById('local-endpoint-check').click();
        return true;
      })()`
    );
    await waitFor(
      cdp,
      "Boolean((document.getElementById('local-endpoint-check-note').textContent || '').includes('Model listed: muse-glimmer-1.5') && document.getElementById('local-endpoint-use').hidden === false && document.getElementById('local-endpoint-models-toggle').hidden === false)",
      "the refreshed loopback endpoint check result",
      timeoutMs
    );
    await evaluate(
      cdp,
      "(() => { document.getElementById('local-endpoint-models-toggle').click(); return true; })()"
    );
    await waitFor(
      cdp,
      "Boolean(!document.getElementById('local-endpoint-models').hidden && (document.getElementById('local-endpoint-models').textContent || '').includes('muse-glimmer-1.5:latest'))",
      "the loopback endpoint model list",
      timeoutMs
    );
    const pickedModel = await evaluate(
      cdp,
      `(() => {
        const buttons = Array.from(document.querySelectorAll('#local-endpoint-models button'));
        const button = buttons.find((item) => (item.textContent || '').trim() === 'muse-glimmer-1.5:latest');
        if (!button) return false;
        button.click();
        return true;
      })()`
    );
    if (!pickedModel) throw new Error("the listed model button is missing");
    await waitFor(
      cdp,
      "Boolean(document.getElementById('local-endpoint-model').value === 'muse-glimmer-1.5:latest' && (document.getElementById('local-endpoint-check-note').textContent || '').includes('Selected model name: muse-glimmer-1.5:latest') && document.getElementById('local-endpoint-use').hidden === true)",
      "the picked loopback model name",
      timeoutMs
    );
    await evaluate(
      cdp,
      `(() => {
        const model = document.getElementById('local-endpoint-model');
        model.value = 'muse-glimmer-1.5';
        model.dispatchEvent(new Event('input', { bubbles: true }));
        document.getElementById('local-endpoint-check').click();
        return true;
      })()`
    );
    await waitFor(
      cdp,
      "Boolean((document.getElementById('local-endpoint-check-note').textContent || '').includes('Model listed: muse-glimmer-1.5') && document.getElementById('local-endpoint-use').hidden === false)",
      "the final loopback endpoint check result",
      timeoutMs
    );
    // Use this endpoint fills the checked URL/model and turns on the checkbox.
    await evaluate(
      cdp,
      `(() => {
        const enabled = document.getElementById('local-endpoint-enabled');
        enabled.checked = false;
        enabled.dispatchEvent(new Event('change', { bubbles: true }));
        document.getElementById('local-endpoint-use').click();
        return true;
      })()`
    );
    await waitFor(
      cdp,
      "Boolean(document.getElementById('local-endpoint-enabled').checked === true && document.getElementById('local-endpoint-url').value === " + JSON.stringify(loopbackEndpointUrl) + " && document.getElementById('local-endpoint-model').value === 'muse-glimmer-1.5' && (document.getElementById('local-endpoint-status').textContent || '').includes('Endpoint selected. Save loopback endpoint settings to turn it on.') && (document.getElementById('local-endpoint-check-note').textContent || '').includes('Last checked:'))",
      "the Use this endpoint confirmation",
      timeoutMs
    );
    await evaluate(
      cdp,
      "(() => { const form = document.getElementById('local-endpoint-form'); const button = form && form.querySelector('button[type=submit]'); if (!button) return false; button.click(); return true; })()"
    );
    await waitFor(
      cdp,
      "Boolean(document.getElementById('local-endpoint-card').open && (document.getElementById('local-endpoint-status').textContent || '').includes('Active route: loopback endpoint') && (document.getElementById('chat-route-note').textContent || '').includes('Loopback endpoint: muse-glimmer-1.5 (external; not covered by embedded guard or proof)') && (document.getElementById('model-pill').textContent || '').includes('Model: loopback endpoint') && (document.getElementById('local-endpoint-check-note').textContent || '').includes('Last checked:'))",
      "the saved loopback endpoint route labels",
      timeoutMs
    );
    // The Control page status card shows the same active chat route.
    await evaluate(
      cdp,
      `(() => {
        const button = document.querySelector('.nav-button[data-view="control"]');
        if (!button) return false;
        button.click();
        return true;
      })()`
    );
    await waitFor(
      cdp,
      "Boolean(window.location.hash === '#control' && !document.querySelector('[data-view-panel=\"control\"]').hidden && (document.getElementById('control-route-value').textContent || '').includes('Loopback endpoint (external)') && (document.getElementById('control-route-note').textContent || '').includes('muse-glimmer-1.5') && (document.getElementById('control-route-note').textContent || '').includes('not covered by embedded guard or proof'))",
      "the Control page chat route card",
      timeoutMs
    );
    await evaluate(
      cdp,
      `(() => {
        const button = document.querySelector('.nav-button[data-view="system"]');
        if (!button) return false;
        button.click();
        return true;
      })()`
    );
    await waitFor(
      cdp,
      "Boolean(window.location.hash === '#system' && !document.querySelector('[data-view-panel=\"system\"]').hidden && document.getElementById('local-endpoint-card').open && (document.getElementById('local-endpoint-check-note').textContent || '').includes('Last checked:'))",
      "the System view with the remembered loopback check",
      timeoutMs
    );
    const setupText = await evaluate(cdp, "[document.getElementById('local-endpoint-setup-unix').textContent, document.getElementById('local-endpoint-setup-windows').textContent, document.getElementById('local-endpoint-setup-pull').textContent].join(' ')");
    for (const marker of ["OLLAMA_HOST=127.0.0.1:11434 ollama serve", 'ollama pull muse-glimmer-1.5', '$env:OLLAMA_HOST="127.0.0.1:11434"; ollama serve']) {
      if (!String(setupText || "").includes(marker)) throw new Error("the Ollama setup steps are missing: " + marker);
    }
    await evaluate(
      cdp,
      `(() => {
        window.__copiedSetups = [];
        try {
          Object.defineProperty(navigator, 'clipboard', {
            configurable: true,
            value: { writeText: async (text) => { window.__copiedSetups.push(String(text || '')); } },
          });
        } catch (error) {}
        document.getElementById('local-endpoint-copy-unix').click();
        document.getElementById('local-endpoint-copy-windows').click();
        document.getElementById('local-endpoint-copy-pull').click();
        return true;
      })()`
    );
    await waitFor(
      cdp,
      "Boolean((document.getElementById('local-endpoint-copy-note').textContent || '').includes('Pull command copied.') && Array.isArray(window.__copiedSetups) && window.__copiedSetups.length === 3 && window.__copiedSetups[0].includes('OLLAMA_HOST=127.0.0.1:11434 ollama serve') && window.__copiedSetups[1].includes('$env:OLLAMA_HOST=\"127.0.0.1:11434\"; ollama serve') && window.__copiedSetups[2].includes('ollama pull muse-glimmer-1.5'))",
      "the copied Ollama setup commands",
      timeoutMs
    );
    await evaluate(
      cdp,
      "(() => { const enabled = document.getElementById('local-endpoint-enabled'); enabled.checked = false; enabled.dispatchEvent(new Event('change', { bubbles: true })); const form = document.getElementById('local-endpoint-form'); const button = form && form.querySelector('button[type=submit]'); if (!button) return false; button.click(); return true; })()"
    );
    await waitFor(
      cdp,
      "Boolean(/Off/i.test(document.getElementById('local-endpoint-status').textContent || '') && /Model route: embedded local model/i.test(document.getElementById('chat-route-note').textContent || '') && !/loopback endpoint/i.test(document.getElementById('model-pill').textContent || '') && /Embedded local model/.test(document.getElementById('control-route-value').textContent || '') && /Loaded on demand/.test(document.getElementById('control-route-note').textContent || ''))",
      "the disabled loopback endpoint route labels",
      timeoutMs
    );
  } finally {
    await new Promise((resolveClose) => modelServer.close(resolveClose));
  }

  await evaluate(
    cdp,
    "(() => { const button = document.getElementById('system-readiness-run'); if (button) button.click(); return Boolean(button); })()"
  );
  await waitFor(
    cdp,
    "document.querySelectorAll('#system-readiness-list .list-item').length > 0",
    "the readiness self-check results",
    timeoutMs
  );
  await evaluate(
    cdp,
    "(() => { const button = document.getElementById('privacy-refresh'); if (button) button.click(); return Boolean(button); })()"
  );
  await waitFor(
    cdp,
    "document.querySelectorAll('#privacy-areas .list-item').length > 0",
    "the local storage report",
    timeoutMs
  );

  const mixedMarker = join(workspaceRoot, ".offgrid", "command-center", "field-mode-browser.json");
  mkdirSync(dirname(mixedMarker), { recursive: true });
  writeFileSync(mixedMarker, JSON.stringify({ marker: "browser mixed restore check" }));
  const backupPath = String(workspaceRoot || ".").replace(/\\/g, "/") + "/browser-backup.ogcb";
  let backupCreated = false;
  try {
    backupCreated = await evaluate(
      cdp,
      `(async () => {
        const response = await fetch('/api/backup/create', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ path: ${JSON.stringify(backupPath)}, passphrase: 'browser check passphrase 123', overwrite: true })
        });
        const data = await response.json();
        return response.ok && data.ok === true;
      })()`
    );
  } finally {
    rmSync(mixedMarker, { force: true });
  }
  if (!backupCreated) throw new Error("browser backup verify setup failed");
  await evaluate(
    cdp,
    `(() => {
      document.getElementById('backup-path').value = ${JSON.stringify(backupPath)};
      document.getElementById('backup-passphrase').value = 'browser check passphrase 123';
      document.getElementById('backup-verify').click();
      return true;
    })()`
  );
  await waitFor(
    cdp,
    "Boolean(document.getElementById('backup-result') && !document.getElementById('backup-result').hidden && /backup verified/i.test(document.getElementById('backup-result').textContent || ''))",
    "the backup verification result",
    timeoutMs
  );

  // Model health panel names a file and enables repair only after it finds an issue.
  await evaluate(
    cdp,
    "(() => { const button = document.getElementById('model-health-check'); if (button) button.click(); return Boolean(button); })()"
  );
  await waitFor(
    cdp,
    "Boolean((document.querySelectorAll('#model-health-result .list-item').length > 0 && !document.getElementById('model-health-repair').disabled) || /healthy/i.test(document.getElementById('model-health-note').textContent || ''))",
    "the model health result",
    timeoutMs
  );

  // Backup reminder saves with a restore drill, runs, drills and lists one scheduled backup.
  const scheduledFolder = String(workspaceRoot || ".").replace(/\\/g, "/") + "/browser-scheduled";
  await evaluate(
    cdp,
    `(() => {
      document.getElementById('backup-schedule-enabled').checked = true;
      document.getElementById('backup-schedule-folder').value = ${JSON.stringify(scheduledFolder)};
      document.getElementById('backup-schedule-interval').value = '7';
      document.getElementById('backup-schedule-keep').value = '2';
      document.getElementById('backup-schedule-drill').checked = true;
      document.getElementById('backup-schedule-save').click();
      return true;
    })()`
  );
  await waitFor(
    cdp,
    "Boolean(/Backup reminder saved/i.test(document.getElementById('backup-schedule-note').textContent || '') && document.getElementById('backup-schedule-drill').checked === true)",
    "the backup reminder save with restore drill",
    timeoutMs
  );
  await evaluate(
    cdp,
    `(() => {
      document.getElementById('backup-schedule-passphrase').value = 'browser check passphrase 123';
      document.getElementById('backup-schedule-run').click();
      return true;
    })()`
  );
  await waitFor(
    cdp,
    "Boolean(/Backup created and verified/i.test(document.getElementById('backup-schedule-note').textContent || '') && /Checked \\d+ file/i.test(document.getElementById('backup-schedule-note').textContent || '') && /Restore drill passed/i.test(document.getElementById('backup-schedule-note').textContent || '') && /Last restore drill: passed/i.test(document.getElementById('backup-schedule-line').textContent || '') && document.querySelectorAll('#backup-schedule-list .list-item').length > 0)",
    "the scheduled backup and restore drill result",
    timeoutMs
  );

  // Field pack preview shows the signature trust fields for a real local pack.
  const browserPython = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
  const packScript = [
    "import sys",
    "from pathlib import Path",
    "from offgrid.field_pack import build_pack",
    "root = Path(sys.argv[1])",
    "src = root / 'pack-src'",
    "src.mkdir(exist_ok=True)",
    "ws = root / 'pack-ws'",
    "lib = ws / 'offgrid-library' / 'notes'",
    "lib.mkdir(parents=True, exist_ok=True)",
    "(lib / 'note.md').write_text('# Note\\nlocal text\\n', encoding='utf-8')",
    "build_pack(src, root / 'browser-field-pack.zip', workspace=ws, version='browser-check', platform='any', include_runtime=False, models=[], library_files=['notes/note.md'], include_readme=True)",
  ].join("\n");
  await runCommand(browserPython, ["-c", packScript, String(workspaceRoot)], 60000);
  const browserPackPath = join(workspaceRoot, "browser-field-pack.zip");
  await evaluate(
    cdp,
    `(() => {
      const form = document.getElementById('field-pack-form');
      const panel = form && form.closest('details');
      if (panel) panel.open = true;
      document.getElementById('field-pack-path').value = ${JSON.stringify(browserPackPath)};
      document.getElementById('field-pack-preview-btn').click();
      return true;
    })()`
  );
  await waitFor(
    cdp,
    "Boolean((document.getElementById('field-pack-preview-result').textContent || '').includes('Pack verified') && (document.getElementById('field-pack-preview-result').textContent || '').includes('Signature: unsigned'))",
    "the field pack trust display",
    timeoutMs
  );

  // What changed reads the local changelog through the page button.
  await evaluate(
    cdp,
    "(() => { const button = document.getElementById('whats-new-run'); if (!button) return false; button.click(); return true; })()"
  );
  await waitFor(
    cdp,
    "Boolean(document.getElementById('whats-new-output') && !document.getElementById('whats-new-output').hidden && (document.getElementById('whats-new-output').textContent || '').trim().length > 20 && /Loaded from local CHANGELOG.md/i.test(document.getElementById('whats-new-note').textContent || ''))",
    "the What changed view",
    timeoutMs
  );

  // Masked support bundle export works through the page button.
  await evaluate(
    cdp,
    "(() => { const button = document.getElementById('system-support-bundle'); if (button) button.click(); return Boolean(button); })()"
  );
  await waitFor(
    cdp,
    "Boolean(/Masked support bundle exported/i.test(document.getElementById('system-support-bundle-note').textContent || ''))",
    "the masked support bundle export",
    timeoutMs
  );

  await evaluate(
    cdp,
    `(() => {
      const button = document.querySelector('.nav-button[data-view="coding"]');
      if (button) button.click();
      return Boolean(button);
    })()`
  );
  await waitFor(
    cdp,
    "window.location.hash === '#coding' && Boolean(document.querySelector('[data-view-panel=\"coding\"]') && !document.querySelector('[data-view-panel=\"coding\"]').hidden)",
    "the Coding view to open for the Git check",
    timeoutMs
  );
  await waitFor(
    cdp,
    "Boolean(document.getElementById('coding-git-note') && (document.getElementById('coding-git-note').textContent || '').trim().length > 0 && !/could not/i.test(document.getElementById('coding-git-note').textContent || ''))",
    "the read-only Git view",
    timeoutMs
  );

  await evaluate(
    cdp,
    `(() => {
      const button = document.querySelector('.nav-button[data-view="library"]');
      if (button) button.click();
      return Boolean(button);
    })()`
  );
  await waitFor(
    cdp,
    "window.location.hash === '#library' && Boolean(document.querySelector('[data-view-panel=\"library\"]') && !document.querySelector('[data-view-panel=\"library\"]').hidden)",
    "the Library view to open for the conflict check",
    timeoutMs
  );
  const savedForConflict = await evaluate(
    cdp,
    `(async () => {
      const response = await fetch('/api/library/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: 'Browser conflict note', text: 'Original browser text.\\n', overwrite: true })
      });
      const data = await response.json();
      window.__offgridCheckNote = data;
      return response.ok && data.ok === true && Boolean(data.path);
    })()`
  );
  if (!savedForConflict) throw new Error("browser conflict setup note was not saved");
  await evaluate(
    cdp,
    "(() => { const button = document.getElementById('library-refresh'); if (button) button.click(); return Boolean(button); })()"
  );
  await waitFor(
    cdp,
    "(document.getElementById('library-notes').textContent || '').includes('Browser conflict note')",
    "the conflict setup note to appear in Library",
    timeoutMs
  );
  const clickedEdit = await evaluate(
    cdp,
    `(() => {
      const rows = Array.from(document.querySelectorAll('#library-notes .list-item'));
      const row = rows.find((item) => (item.textContent || '').includes('Browser conflict note'));
      const button = row ? Array.from(row.querySelectorAll('button')).find((item) => (item.textContent || '').trim() === 'Edit') : null;
      if (button) button.click();
      return Boolean(button);
    })()`
  );
  if (!clickedEdit) throw new Error("conflict setup note Edit button is missing");
  await waitFor(
    cdp,
    "Boolean(document.getElementById('library-note-text') && String(document.getElementById('library-note-text').value || '').includes('Original browser text') && document.getElementById('library-note-cancel') && !document.getElementById('library-note-cancel').hidden)",
    "the note editor to load the setup note",
    timeoutMs
  );
  const mutatedElsewhere = await evaluate(
    cdp,
    `(async () => {
      const note = window.__offgridCheckNote || {};
      const readResponse = await fetch('/api/library/notes/read', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: note.path })
      });
      const read = await readResponse.json();
      const version = (read.note && read.note.version) || read.version || '';
      const response = await fetch('/api/library/notes/update', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: note.path, title: 'Browser conflict note', text: 'Server side edit.\\n', expected_version: version })
      });
      const data = await response.json();
      return response.ok && data.ok === true;
    })()`
  );
  if (!mutatedElsewhere) throw new Error("browser conflict setup update failed");
  await evaluate(
    cdp,
    `(() => {
      document.getElementById('library-note-title').value = 'Browser conflict edit';
      const form = document.getElementById('library-note-form');
      if (typeof form.requestSubmit === 'function') form.requestSubmit();
      else form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
      return true;
    })()`
  );
  await waitFor(
    cdp,
    "Boolean(document.getElementById('library-note-conflict') && !document.getElementById('library-note-conflict').hidden && /changed since/i.test(document.getElementById('library-note-conflict').textContent || ''))",
    "the note conflict warning",
    timeoutMs
  );
  await evaluate(
    cdp,
    "(() => { const button = document.getElementById('library-note-cancel'); if (button) button.click(); return true; })()"
  );

  await evaluate(
    cdp,
    `(() => {
      const button = document.querySelector('.nav-button[data-view="field"]');
      if (button) button.click();
      return Boolean(button);
    })()`
  );
  await waitFor(
    cdp,
    "window.location.hash === '#field' && Boolean(document.querySelector('[data-view-panel=\"field\"]') && !document.querySelector('[data-view-panel=\"field\"]').hidden)",
    "the Field view to open for the packet check",
    timeoutMs
  );
  await evaluate(
    cdp,
    "(() => { const button = document.getElementById('field-packet-build'); if (button) button.click(); return Boolean(button); })()"
  );
  await waitFor(
    cdp,
    "Boolean(document.getElementById('field-packet-note') && /Packet ready/i.test(document.getElementById('field-packet-note').textContent || '') && document.getElementById('field-packet-print') && document.getElementById('field-packet-print').disabled === false && document.getElementById('field-packet-download') && document.getElementById('field-packet-download').disabled === false && document.getElementById('field-packet-download-markdown') && document.getElementById('field-packet-download-markdown').disabled === false && document.getElementById('field-packet-download-text') && document.getElementById('field-packet-download-text').disabled === false)",
    "the printable field packet",
    timeoutMs
  );
  await waitFor(
    cdp,
    "Boolean(document.getElementById('field-packet-preview') && !document.getElementById('field-packet-preview').hidden && (document.getElementById('field-packet-preview').textContent || '').includes('Contents') && document.querySelectorAll('#field-packet-preview .contents-list .contents-item').length > 0)",
    "the field packet preview contents",
    timeoutMs
  );
  const packetPrintArea = await evaluate(
    cdp,
    "(document.getElementById('field-print-area').textContent || '')"
  );
  if (!String(packetPrintArea).includes("Contents")) {
    throw new Error("field packet print area is missing the contents list");
  }
  await evaluate(
    cdp,
    "(() => { const panel = document.getElementById('field-packet-panel'); if (!panel) return false; panel.open = true; panel.dispatchEvent(new Event('toggle')); return true; })()"
  );
  await waitFor(
    cdp,
    "Boolean(document.getElementById('field-preset-note') && /No saved presets yet/i.test(document.getElementById('field-preset-note').textContent || '') && document.getElementById('field-preset-delete').disabled === true)",
    "the saved field packet presets",
    timeoutMs
  );
  await recordAccessibility("field packet panel");
  await evaluate(
    cdp,
    "(() => { const input = document.getElementById('field-preset-name'); const button = document.getElementById('field-preset-save'); if (!input || !button) return false; input.value = 'Browser preset'; button.click(); return true; })()"
  );
  await waitFor(
    cdp,
    "Boolean(/Preset saved: Browser preset/i.test(document.getElementById('field-preset-note').textContent || '') && document.getElementById('field-preset-select').value !== '' && /Preset items:.*cards.*checklists.*notes.*manuals/i.test(document.getElementById('field-preset-summary').textContent || '') && /All items are available/i.test(document.getElementById('field-preset-summary').textContent || ''))",
    "the saved field packet preset",
    timeoutMs
  );
  await evaluate(
    cdp,
    "(() => { document.querySelectorAll('#field-packet-options input[type=\"checkbox\"]').forEach((input) => { input.checked = false; }); document.getElementById('field-packet-title').value = 'Changed title'; return true; })()"
  );
  await evaluate(
    cdp,
    "(() => { const button = document.getElementById('field-preset-use'); if (!button) return false; button.click(); return true; })()"
  );
  await waitFor(
    cdp,
    "Boolean(/Preset loaded: Browser preset/i.test(document.getElementById('field-preset-note').textContent || '') && /Packet ready/i.test(document.getElementById('field-packet-note').textContent || '') && document.getElementById('field-packet-title').value === '' && Array.from(document.querySelectorAll('#field-packet-options input[type=\"checkbox\"]')).length > 0 && Array.from(document.querySelectorAll('#field-packet-options input[type=\"checkbox\"]')).every((input) => input.checked) && document.getElementById('field-packet-download-markdown').disabled === false && document.getElementById('field-packet-download-text').disabled === false)",
    "the loaded field packet preset",
    timeoutMs
  );
  await recordAccessibility("field packet options");
  await evaluate(
    cdp,
    "(() => { window.confirm = () => true; const button = document.getElementById('field-preset-delete'); if (!button) return false; button.click(); return true; })()"
  );
  await waitFor(
    cdp,
    "Boolean(/Preset deleted: Browser preset/i.test(document.getElementById('field-preset-note').textContent || '') && document.getElementById('field-preset-select').value === '' && /Choose a saved preset/i.test(document.getElementById('field-preset-summary').textContent || ''))",
    "the deleted field packet preset",
    timeoutMs
  );
  const freshnessLine = await evaluate(
    cdp,
    "(document.getElementById('field-freshness') ? document.getElementById('field-freshness').textContent : '')"
  );
  if (!/2026-12-01|reviewed/i.test(String(freshnessLine || ""))) {
    throw new Error("field guidance freshness line is missing the reviewed date");
  }
  // Mark the field guidance reviewed after confirmation; the server picks today.
  await evaluate(
    cdp,
    "(() => { window.confirm = () => true; const panel = document.getElementById('field-review-panel'); if (panel) panel.open = true; const button = document.getElementById('field-review-save'); if (button) button.click(); return Boolean(button); })()"
  );
  await waitFor(
    cdp,
    "Boolean(/Field guidance marked reviewed on\\s+\\d{4}-\\d{2}-\\d{2}/i.test(document.getElementById('field-review-note').textContent || '') && /last reviewed on/i.test(document.getElementById('field-freshness').textContent || ''))",
    "the confirmed field guidance review date",
    timeoutMs
  );
  await recordAccessibility("field review panel");
  await evaluate(
    cdp,
    "(() => { const button = document.getElementById('field-kit-build'); if (button) button.click(); return Boolean(button); })()"
  );
  await waitFor(
    cdp,
    "Boolean(/Field kit ready/i.test(document.getElementById('field-kit-note').textContent || '') && (document.getElementById('field-kit-result').textContent || '').includes('Packet:') && document.getElementById('field-packet-print').disabled === false)",
    "the one-click field kit result",
    timeoutMs
  );
  const kitText = await evaluate(
    cdp,
    "(document.getElementById('field-kit-result').textContent || '')"
  );
  if (!/Backup: skipped/i.test(String(kitText)) || !/Phone pairing/i.test(String(kitText))) {
    throw new Error("field kit result is missing backup or pairing status");
  }

  const openView = async (view, description) => {
    await evaluate(
      cdp,
      `(() => {
        const button = document.querySelector('.nav-button[data-view="${view}"]');
        if (button) button.click();
        return Boolean(button);
      })()`
    );
    await waitFor(
      cdp,
      `window.location.hash === '#${view}' && Boolean(document.querySelector('[data-view-panel="${view}"]') && !document.querySelector('[data-view-panel="${view}"]').hidden)`,
      description || "the " + view + " view to open",
      timeoutMs
    );
  };

  // Large-text mode: use the real Field checkbox, then check content grows
  // and key actions stay inside the viewport at desktop width.
  await openView("field", "the Field view to open for the large-text check");
  const cardShown = await evaluate(
    cdp,
    `(() => {
      const button = document.querySelector('#field-cards .field-card-button');
      if (button) button.click();
      return Boolean(button);
    })()`
  );
  if (!cardShown) throw new Error("the Field view has no emergency card button");
  await waitFor(
    cdp,
    "Boolean(document.getElementById('field-card-detail') && !document.getElementById('field-card-detail').hidden && (document.getElementById('field-card-text').textContent || '').trim().length > 0)",
    "the Field card detail",
    timeoutMs
  );
  const largeTextTurnOn = await evaluate(
    cdp,
    `(() => {
      const box = document.getElementById('field-large-text');
      const view = document.getElementById('view-field');
      const text = document.getElementById('field-card-text');
      if (!box || !view) return { ok: false, reason: 'missing controls' };
      const before = text ? parseFloat(window.getComputedStyle(text).fontSize || '0') : 0;
      if (!box.checked) box.click();
      const after = text ? parseFloat(window.getComputedStyle(text).fontSize || '0') : 0;
      return {
        ok: true,
        checked: box.checked,
        applied: view.classList.contains('field-large-text'),
        before,
        after
      };
    })()`
  );
  if (!largeTextTurnOn || largeTextTurnOn.ok !== true || largeTextTurnOn.checked !== true || !largeTextTurnOn.applied) {
    throw new Error("the Field large-text checkbox did not turn on large text: " + JSON.stringify(largeTextTurnOn || {}));
  }
  if (!(Number(largeTextTurnOn.after) > Number(largeTextTurnOn.before))) {
    throw new Error("the Field large-text mode did not enlarge the card text: " + JSON.stringify(largeTextTurnOn));
  }
  await waitFor(
    cdp,
    "Boolean(document.getElementById('field-large-text').checked && document.getElementById('view-field').classList.contains('field-large-text') && /Large text is on/i.test(document.getElementById('field-speech-note').textContent || ''))",
    "the Field large-text note",
    timeoutMs
  );
  await checkNoHorizontalOverflow("Field with large text at desktop width");
  await assertVisibleInViewport(
    ["#field-large-text", "#field-print", "#field-refresh", "#field-cards .field-card-button"],
    "Field with large text at desktop width"
  );
  await recordAccessibility("field with large text");

  // Security AI fix: a workspace secret finding shows the button and the
  // fixture local model returns a bounded manual plan.
  const securityNotePath = join(workspaceRoot, "browser-security-note.txt");
  writeFileSync(securityNotePath, 'api_key = "browserchecksecret123"\n', "utf8");
  const studioKeyPath = join(workspaceRoot, ".offgrid", "studio-key");
  const oldStudioKey = "browser-check-studio-old-key-0123456789abcdef";
  mkdirSync(dirname(studioKeyPath), { recursive: true });
  writeFileSync(studioKeyPath, oldStudioKey + "\n", { encoding: "utf8", mode: 0o600 });
  await openView("security", "the Security view to open for the AI fix check");
  await evaluate(
    cdp,
    "(() => { document.getElementById('security-refresh').click(); return true; })()"
  );
  await waitFor(
    cdp,
    "Boolean(Array.from(document.querySelectorAll('#security-actions button')).some((item) => (item.textContent || '').trim() === 'Redact secrets'))",
    "the workspace secret redaction action",
    timeoutMs
  );
  // Rotate the local Studio access key with the explicit guided button.
  await waitFor(
    cdp,
    "Boolean(Array.from(document.querySelectorAll('#security-actions button')).some((item) => (item.textContent || '').trim() === 'Rotate Studio key'))",
    "the Studio key rotation action",
    timeoutMs
  );
  await evaluate(
    cdp,
    "(() => { window.confirm = () => true; const button = Array.from(document.querySelectorAll('#security-actions button')).find((item) => (item.textContent || '').trim() === 'Rotate Studio key'); if (button) button.click(); return Boolean(button); })()"
  );
  await waitFor(
    cdp,
    "Boolean(/rotate_studio_access_key/i.test(document.getElementById('security-undos').textContent || ''))",
    "the Studio key rotation undo entry",
    timeoutMs
  );
  const rotatedStudioKey = readFileSync(studioKeyPath, "utf8").trim();
  if (!rotatedStudioKey || rotatedStudioKey === oldStudioKey) {
    throw new Error("the Studio key rotation button did not replace the local Studio access key");
  }
  await waitFor(
    cdp,
    "Boolean(document.getElementById('security-ai-fix') && !document.getElementById('security-ai-fix').hidden && !document.getElementById('security-ai-fix').disabled && !document.getElementById('security-ai-fix-box').hidden)",
    "the Start AI fix button when issues exist",
    timeoutMs
  );
  await evaluate(
    cdp,
    "(() => { window.confirm = () => true; document.getElementById('security-ai-fix').click(); return true; })()"
  );
  await waitFor(
    cdp,
    "Boolean(/Local AI security fix/i.test(document.getElementById('security-ai-fix-result').textContent || '') && /Browser fixture reviewed/.test(document.getElementById('security-ai-fix-result').textContent || '') && /Review the remaining local warnings/.test(document.getElementById('security-ai-fix-result').textContent || '') && /Local AI used/.test(document.getElementById('security-ai-fix-result').textContent || ''))",
    "the AI security fix result",
    timeoutMs
  );
  await waitFor(
    cdp,
    "Boolean(/Last run:|No open security issues/.test(document.getElementById('security-ai-fix-note').textContent || ''))",
    "the saved AI security fix note",
    timeoutMs
  );
  await waitFor(
    cdp,
    "Boolean(document.getElementById('security-ai-fix-history-wrap') && !document.getElementById('security-ai-fix-history-wrap').hidden && /Local AI security fix/i.test(document.getElementById('security-ai-fix-history').textContent || ''))",
    "the saved AI security fix history",
    timeoutMs
  );
  await recordAccessibility("security AI fix history");
  await waitFor(
    cdp,
    "Boolean(document.getElementById('security-undos') && /Discard copy/.test(document.getElementById('security-undos').textContent || ''))",
    "the undo copy discard button",
    timeoutMs
  );
  await recordAccessibility("security undo copy");
  let undoDiscardButtons = Number(
    await evaluate(
      cdp,
      "Array.from(document.querySelectorAll('#security-undos button')).filter((item) => /Discard copy/.test(item.textContent || '')).length"
    )
  );
  if (undoDiscardButtons < 1) throw new Error("the undo copy discard button is missing");
  for (let remaining = undoDiscardButtons; remaining > 0; remaining -= 1) {
    const clickedDiscard = await evaluate(
      cdp,
      "(() => { window.confirm = () => true; const box = document.getElementById('security-undos'); const button = Array.from(box.querySelectorAll('button')).find((item) => /Discard copy/.test(item.textContent || '')); if (button) button.click(); return Boolean(button); })()"
    );
    if (!clickedDiscard) throw new Error("the undo copy discard button is missing");
    await waitFor(
      cdp,
      `Array.from(document.querySelectorAll('#security-undos button')).filter((item) => /Discard copy/.test(item.textContent || '')).length < ${remaining}`,
      "the discarded undo copy",
      timeoutMs
    );
  }
  await waitFor(
    cdp,
    "Boolean(/No security actions can be undone/.test(document.getElementById('security-undos').textContent || ''))",
    "the discarded undo copy",
    timeoutMs
  );
  const noteAfterDiscard = readFileSync(securityNotePath, "utf8");
  if (noteAfterDiscard.includes("browserchecksecret123") || !noteAfterDiscard.includes("REDACTED")) {
    fail("discarding the undo copy changed the redacted workspace file");
  }
  const undoDir = join(workspaceRoot, ".offgrid", "command-center", "security-undos");
  const leftover = existsSync(undoDir)
    ? readdirSync(undoDir).filter((name) => name.endsWith(".json"))
    : [];
  if (leftover.length) {
    fail("discarding the undo copy left a snapshot file on disk");
  }
  const clearedHistory = await evaluate(
    cdp,
    "(() => { window.confirm = () => true; const button = document.getElementById('security-ai-fix-history-clear'); if (!button) return false; button.click(); return true; })()"
  );
  if (!clearedHistory) throw new Error("the Clear history button is missing");
  await waitFor(
    cdp,
    "Boolean(document.getElementById('security-ai-fix-history-wrap') && document.getElementById('security-ai-fix-history-wrap').hidden && /Local AI security fix/i.test(document.getElementById('security-ai-fix-result').textContent || ''))",
    "the cleared AI security fix history",
    timeoutMs
  );
  rmSync(securityNotePath, { force: true });

  // Overview backup warning opens the schedule settings, and a row Verify
  // action updates the schedule verification state.
  const scheduleStatePath = join(
    workspaceRoot,
    ".offgrid",
    "command-center",
    "backup-schedule.json"
  );
  const scheduleState = JSON.parse(readFileSync(scheduleStatePath, "utf8"));
  scheduleState.verifications = {};
  writeFileSync(scheduleStatePath, JSON.stringify(scheduleState), "utf8");
  await openView("control", "the Control overview for the backup warning");
  await waitFor(
    cdp,
    "Boolean(window.location.hash === '#control' && document.getElementById('overview-backup-warning') && !document.getElementById('overview-backup-warning').hidden && /Verify a backup/i.test(document.getElementById('overview-backup-warning-text').textContent || ''))",
    "the overview backup verification warning",
    timeoutMs
  );
  const openedBackupSettings = await evaluate(
    cdp,
    "(() => { const button = document.getElementById('overview-backup-open'); if (!button) return false; button.click(); return true; })()"
  );
  if (!openedBackupSettings) throw new Error("the overview backup settings button is missing");
  await waitFor(
    cdp,
    "(() => { const panel = document.getElementById('backup-schedule-panel'); if (window.location.hash !== '#system' || !panel || !panel.open) return false; let node = panel.parentElement; while (node) { if (String(node.tagName || '').toUpperCase() === 'DETAILS' && !node.open) return false; node = node.parentElement; } return panel.getBoundingClientRect().height > 0 && document.querySelectorAll('#backup-schedule-list .list-item').length > 0; })()",
    "the backup schedule panel to open from the overview warning",
    timeoutMs
  );
  await recordAccessibility("backup schedule panel");
  await waitFor(
    cdp,
    "Boolean(Array.from(document.querySelectorAll('#backup-schedule-list button')).some((button) => (button.textContent || '').trim() === 'Verify'))",
    "the scheduled backup row Verify button",
    timeoutMs
  );
  await evaluate(
    cdp,
    "(() => { document.getElementById('backup-passphrase').value = 'stale manual value'; document.getElementById('backup-schedule-passphrase').value = 'browser check passphrase 123'; const button = Array.from(document.querySelectorAll('#backup-schedule-list button')).find((item) => (item.textContent || '').trim() === 'Verify'); if (!button) return false; button.click(); return true; })()"
  );
  await waitFor(
    cdp,
    "Boolean(/Backup verified/i.test(document.getElementById('backup-result').textContent || '') && !/Verify a backup again/i.test(document.getElementById('backup-schedule-line').textContent || '') && /Verified/i.test(document.getElementById('backup-schedule-list').textContent || '') && document.getElementById('backup-passphrase').value === '')",
    "the scheduled backup row verification",
    timeoutMs
  );
  const manualAfterRowVerify = await evaluate(
    cdp,
    "document.getElementById('backup-passphrase').value || ''"
  );
  if (String(manualAfterRowVerify || "") !== "") {
    throw new Error("the scheduled backup row verification left the manual password field filled");
  }
  const verifiedState = JSON.parse(readFileSync(scheduleStatePath, "utf8"));
  if (!Object.keys(verifiedState.verifications || {}).length) {
    throw new Error("the scheduled backup row verification did not update the schedule");
  }
  await openView("control", "the Control overview after row verification");
  await waitFor(
    cdp,
    "Boolean(window.location.hash === '#control' && document.getElementById('overview-backup-warning') && document.getElementById('overview-backup-warning').hidden)",
    "the overview warning to clear after verification",
    timeoutMs
  );

  // Mixed backup preview warning.
  await openView("system", "the System view to open for backup preview");
  await evaluate(
    cdp,
    `(() => {
      document.getElementById('backup-path').value = ${JSON.stringify(backupPath)};
      document.getElementById('backup-passphrase').value = 'browser check passphrase 123';
      document.getElementById('backup-preview').click();
      return true;
    })()`
  );
  await waitFor(
    cdp,
    "Boolean(document.getElementById('backup-note') && /mixed restore/i.test(document.getElementById('backup-note').textContent || ''))",
    "the mixed backup restore warning",
    timeoutMs
  );
  await waitFor(
    cdp,
    "Boolean(document.getElementById('backup-result') && /mixed restore warning/i.test(document.getElementById('backup-result').textContent || ''))",
    "the mixed restore preview result",
    timeoutMs
  );

  // Privacy cleanup (expired trash) stays local and reports what it removed.
  await evaluate(
    cdp,
    "(() => { window.confirm = () => true; const button = document.getElementById('privacy-cleanup-trash'); if (button) button.click(); return Boolean(button); })()"
  );
  await waitFor(
    cdp,
    "Boolean(document.getElementById('privacy-cleanup-note') && /expired trash item/i.test(document.getElementById('privacy-cleanup-note').textContent || ''))",
    "the privacy cleanup result",
    timeoutMs
  );

  // Chat: normal reply, Stop cancels the model request, memory meter updates.
  await openView("home", "the Chat view to open for chat checks");
  await evaluate(
    cdp,
    `(() => {
      const input = document.getElementById('home-chat-input');
      const form = document.getElementById('home-chat-form');
      input.value = 'How do I make water safe to drink?';
      if (typeof form.requestSubmit === 'function') form.requestSubmit();
      else form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
      return true;
    })()`
  );
  await waitFor(
    cdp,
    "Boolean((document.getElementById('chat-messages').textContent || '').includes('Browser fixture reply') && document.getElementById('home-chat-stop').hidden)",
    "the local fixture chat reply",
    timeoutMs
  );
  await waitFor(
    cdp,
    "Boolean(/of 20 messages/.test(document.getElementById('chat-memory-label').textContent || ''))",
    "the chat memory meter to update",
    timeoutMs
  );
  await waitFor(
    cdp,
    "document.querySelectorAll('#chat-messages .chat-sources .source-link').length > 0",
    "local chat source links",
    timeoutMs
  );
  await recordAccessibility("chat messages");
  const savedAnswer = await evaluate(
    cdp,
    `(() => {
      const nodes = Array.from(document.querySelectorAll('#chat-messages button'));
      const button = nodes.find((item) => (item.textContent || '').includes('Save answer as note'));
      if (button) button.click();
      return Boolean(button);
    })()`
  );
  if (!savedAnswer) throw new Error("the Save answer as note button is missing");
  await waitFor(
    cdp,
    "Boolean(/Answer saved as note/i.test(document.getElementById('home-chat-note').textContent || ''))",
    "the saved chat answer note",
    timeoutMs
  );
  await evaluate(
    cdp,
    `(() => {
      const input = document.getElementById('home-chat-input');
      const form = document.getElementById('home-chat-form');
      input.value = 'Cancel this reply please';
      if (typeof form.requestSubmit === 'function') form.requestSubmit();
      else form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
      return true;
    })()`
  );
  await waitFor(
    cdp,
    "Boolean(!document.getElementById('home-chat-stop').hidden)",
    "the chat Stop button during a reply",
    timeoutMs
  );
  await evaluate(
    cdp,
    "(() => { document.getElementById('home-chat-stop').click(); return true; })()"
  );
  await waitFor(
    cdp,
    "Boolean(/stopped|cancelled/i.test(document.getElementById('home-chat-note').textContent || '') && document.getElementById('home-chat-stop').hidden && document.getElementById('home-chat-send').disabled === false)",
    "the cancelled chat reply state",
    timeoutMs
  );

  // Library: disk-backed draft, note-edit undo, delete Undo toast, trash preview/expiry.
  await openView("library", "the Library view to open for note checks");
  const draftSaved = await evaluate(
    cdp,
    `(async () => {
      const title = document.getElementById('library-note-title');
      const text = document.getElementById('library-note-text');
      title.value = 'Browser draft note';
      text.value = 'Unsaved browser draft text';
      text.dispatchEvent(new Event('input', { bubbles: true }));
      for (let index = 0; index < 60; index += 1) {
        if ((document.getElementById('library-note-draft-note').textContent || '').includes('Draft saved on disk')) break;
        await new Promise((resolveWait) => setTimeout(resolveWait, 100));
      }
      const response = await fetch('/api/library/notes/drafts');
      const data = await response.json();
      const drafts = Array.isArray(data.drafts) ? data.drafts : [];
      const found = drafts.find((item) => item && item.key === 'new');
      return Boolean(found && (document.getElementById('library-note-draft-note').textContent || '').includes('Draft saved on disk'));
    })()`
  );
  if (!draftSaved) throw new Error("the note draft was not saved on disk");
  await evaluate(
    cdp,
    "(() => { const button = document.getElementById('library-note-discard-draft'); if (button) button.click(); return Boolean(button); })()"
  );
  await waitFor(
    cdp,
    "Boolean((document.getElementById('library-note-draft-note').textContent || '').includes('Draft discarded'))",
    "the draft discard note",
    timeoutMs
  );
  const undoSetup = await evaluate(
    cdp,
    `(async () => {
      const response = await fetch('/api/library/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: 'Browser undo note', text: 'First browser version.\\n', overwrite: true })
      });
      const data = await response.json();
      window.__offgridUndoNote = data;
      document.getElementById('library-refresh').click();
      return response.ok && data.ok === true && Boolean(data.path);
    })()`
  );
  if (!undoSetup) throw new Error("undo setup note was not saved");
  await waitFor(
    cdp,
    "(document.getElementById('library-notes').textContent || '').includes('Browser undo note')",
    "the undo setup note in Library",
    timeoutMs
  );
  await recordAccessibility("library notes");
  await evaluate(
    cdp,
    `(() => {
      const rows = Array.from(document.querySelectorAll('#library-notes .list-item'));
      const row = rows.find((item) => (item.textContent || '').includes('Browser undo note'));
      const button = row ? Array.from(row.querySelectorAll('button')).find((item) => (item.textContent || '').trim() === 'Edit') : null;
      if (button) button.click();
      return Boolean(button);
    })()`
  );
  await waitFor(
    cdp,
    "Boolean(String(document.getElementById('library-note-text').value || '').includes('First browser version'))",
    "the undo setup note editor",
    timeoutMs
  );
  await evaluate(
    cdp,
    `(() => {
      document.getElementById('library-note-text').value = 'Second browser version.\\n';
      const form = document.getElementById('library-note-form');
      if (typeof form.requestSubmit === 'function') form.requestSubmit();
      else form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
      return true;
    })()`
  );
  await waitFor(
    cdp,
    "Boolean(document.getElementById('library-note-undo') && !document.getElementById('library-note-undo').hidden)",
    "the note Undo last edit button",
    timeoutMs
  );
  await evaluate(
    cdp,
    "(() => { document.getElementById('library-note-undo').click(); return true; })()"
  );
  await waitFor(
    cdp,
    "Boolean((document.getElementById('library-note-note').textContent || '').includes('Undid the last edit'))",
    "the note undo result",
    timeoutMs
  );
  const undoneText = await evaluate(
    cdp,
    `(async () => {
      const note = window.__offgridUndoNote || {};
      const response = await fetch('/api/library/notes/read', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: note.path })
      });
      const data = await response.json();
      return String((data.note && data.note.text) || data.text || '');
    })()`
  );
  if (!String(undoneText).includes("First browser version")) {
    throw new Error("note edit undo did not restore the earlier text");
  }
  const deleteForToast = await evaluate(
    cdp,
    `(async () => {
      const rows = Array.from(document.querySelectorAll('#library-notes .list-item'));
      const row = rows.find((item) => (item.textContent || '').includes('Browser undo note'));
      const button = row ? Array.from(row.querySelectorAll('button')).find((item) => (item.textContent || '').trim() === 'Delete') : null;
      if (button) button.click();
      for (let index = 0; index < 60; index += 1) {
        const toast = document.getElementById('toast');
        const action = toast ? toast.querySelector('.toast-action') : null;
        if (toast && !toast.hidden && action && (action.textContent || '').trim() === 'Undo' && (toast.textContent || '').includes('moved to the trash')) return true;
        await new Promise((resolveWait) => setTimeout(resolveWait, 100));
      }
      return false;
    })()`
  );
  if (!deleteForToast) throw new Error("the delete Undo toast did not appear");
  await evaluate(
    cdp,
    "(() => { const button = document.querySelector('#toast .toast-action'); if (button) button.click(); return Boolean(button); })()"
  );
  await waitFor(
    cdp,
    "(document.getElementById('library-notes').textContent || '').includes('Browser undo note')",
    "the note restored from the Undo toast",
    timeoutMs
  );
  const deletedAgain = await evaluate(
    cdp,
    `(async () => {
      const rows = Array.from(document.querySelectorAll('#library-notes .list-item'));
      const row = rows.find((item) => (item.textContent || '').includes('Browser undo note'));
      const button = row ? Array.from(row.querySelectorAll('button')).find((item) => (item.textContent || '').trim() === 'Delete') : null;
      if (button) button.click();
      for (let index = 0; index < 60; index += 1) {
        const toast = document.getElementById('toast');
        if (toast && !toast.hidden && (toast.textContent || '').includes('moved to the trash')) break;
        await new Promise((resolveWait) => setTimeout(resolveWait, 100));
      }
      document.getElementById('trash-refresh').click();
      for (let index = 0; index < 60; index += 1) {
        const box = document.getElementById('trash-list');
        if (box && (box.textContent || '').includes('Browser undo note') && (box.textContent || '').includes('expires')) break;
        await new Promise((resolveWait) => setTimeout(resolveWait, 100));
      }
      const trashRows = Array.from(document.querySelectorAll('#trash-list .list-item'));
      const trashRow = trashRows.find((item) => (item.textContent || '').includes('Browser undo note'));
      const previewButton = trashRow ? Array.from(trashRow.querySelectorAll('button')).find((item) => (item.textContent || '').trim() === 'Preview') : null;
      if (!trashRow || !previewButton || !(trashRow.textContent || '').includes('expires')) return false;
      previewButton.click();
      for (let index = 0; index < 60; index += 1) {
        const preview = document.getElementById('trash-preview');
        if (preview && !preview.hidden && (preview.textContent || '').includes('First browser version')) return true;
        await new Promise((resolveWait) => setTimeout(resolveWait, 100));
      }
      return false;
    })()`
  );
  if (!deletedAgain) throw new Error("the trash expiry or preview did not appear");
  await evaluate(
    cdp,
    `(() => {
      const trashRows = Array.from(document.querySelectorAll('#trash-list .list-item'));
      const trashRow = trashRows.find((item) => (item.textContent || '').includes('Browser undo note'));
      const restoreButton = trashRow ? Array.from(trashRow.querySelectorAll('button')).find((item) => (item.textContent || '').trim() === 'Restore') : null;
      if (restoreButton) restoreButton.click();
      return Boolean(restoreButton);
    })()`
  );
  await waitFor(
    cdp,
    "!document.getElementById('trash-list').textContent || !(document.getElementById('trash-list').textContent || '').includes('Browser undo note')",
    "the trashed note to restore",
    timeoutMs
  );

  const searchOpened = await evaluate(
    cdp,
    `(() => {
      const input = document.getElementById('global-search-input');
      const form = document.getElementById('global-search-form');
      if (!input || !form) return false;
      input.value = 'water';
      input.dispatchEvent(new Event('input', { bubbles: true }));
      if (typeof form.requestSubmit === 'function') form.requestSubmit();
      else form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
      return true;
    })()`
  );
  if (!searchOpened) throw new Error("global search form is missing");
  await waitFor(
    cdp,
    `(() => {
      const box = document.getElementById('global-search-results');
      return Boolean(box && !box.hidden && (box.textContent || '').trim().length > 0);
    })()`,
    "global search results",
    timeoutMs
  );
  const searchError = await evaluate(
    cdp,
    `(() => {
      const box = document.getElementById('global-search-results');
      return box ? /could not|failed|unavailable/i.test(box.textContent || '') : true;
    })()`
  );
  if (searchError) throw new Error("global search showed an error");
  await evaluate(
    cdp,
    `(() => { const button = document.getElementById('global-search-close'); if (button) button.click(); return true; })()`
  );

  await cdp.send("Emulation.setDeviceMetricsOverride", {
    width: 390,
    height: 844,
    deviceScaleFactor: 1,
    mobile: true,
  });
  try {
    for (const view of ["home", "control", "learn", "field", "hub", "security", "library", "coding", "system"]) {
      await openView(view, "the narrow " + view + " view to open");
      await sleep(250);
      await checkNoHorizontalOverflow(view + " at 390px");
      await recordAccessibility("narrow " + view);
      if (view === "field") {
        const largeStillOn = await evaluate(
          cdp,
          "Boolean(document.getElementById('field-large-text') && document.getElementById('field-large-text').checked && document.getElementById('view-field').classList.contains('field-large-text'))"
        );
        if (!largeStillOn) throw new Error("Field large-text mode was lost at phone width");
        await assertVisibleInViewport(
          ["#field-large-text", "#field-print", "#field-refresh", "#field-cards .field-card-button"],
          "Field with large text at 390px"
        );
      }
    }
  } finally {
    await cdp.send("Emulation.clearDeviceMetricsOverride");
  }
  await openView("field", "the Field view to turn off large text");
  await evaluate(
    cdp,
    "(() => { const box = document.getElementById('field-large-text'); if (box && box.checked) box.click(); return Boolean(box); })()"
  );
  await waitFor(
    cdp,
    "Boolean(document.getElementById('field-large-text') && !document.getElementById('field-large-text').checked && !document.getElementById('view-field').classList.contains('field-large-text') && /Large text is off/i.test(document.getElementById('field-speech-note').textContent || ''))",
    "the Field large-text mode to turn off",
    timeoutMs
  );

  // Private lock setup, lock, unlock, and turn off.
  await evaluate(
    cdp,
    `(() => {
      const line = document.getElementById('backup-schedule-line');
      if (line) line.textContent = '';
      const button = document.querySelector('.nav-button[data-view="system"]');
      if (button) button.click();
      return Boolean(button);
    })()`
  );
  await waitFor(
    cdp,
    "window.location.hash === '#system' && Boolean(document.querySelector('[data-view-panel=\"system\"]') && !document.querySelector('[data-view-panel=\"system\"]').hidden)",
    "the System view for the private lock check",
    timeoutMs
  );
  await waitFor(
    cdp,
    "Boolean((document.getElementById('lock-status').textContent || '').trim().length > 0) && (document.getElementById('backup-schedule-line').textContent || '').trim().length > 0",
    "the private lock status and System data",
    timeoutMs
  );
  await evaluate(
    cdp,
    `(() => {
      window.confirm = () => true;
      document.getElementById('lock-password').value = 'browser lock passphrase 123';
      document.getElementById('lock-confirm').value = 'browser lock passphrase 123';
      document.getElementById('lock-idle').value = '15';
      document.getElementById('lock-on-close').checked = true;
      document.getElementById('lock-enable').click();
      return true;
    })()`
  );
  await waitFor(
    cdp,
    "Boolean(/Private lock is set/i.test(document.getElementById('lock-status').textContent || ''))",
    "the private lock setup",
    timeoutMs
  );
  await evaluate(
    cdp,
    "(() => { document.getElementById('lock-now').click(); return true; })()"
  );
  await waitFor(
    cdp,
    "Boolean(!document.getElementById('lock-overlay').hidden && /locked/i.test(document.getElementById('lock-status').textContent || '') && /\(manual lock\)/i.test(document.getElementById('lock-overlay-meta').textContent || '') && /\(manual lock\)/i.test(document.getElementById('lock-history').textContent || ''))",
    "the lock overlay after locking",
    timeoutMs
  );
  const lockDialogFocus = await evaluate(
    cdp,
    "(() => { const overlay = document.getElementById('lock-overlay'); const dialog = overlay ? overlay.querySelector('[role=\"dialog\"]') : null; const active = document.activeElement; return { inOverlay: Boolean(overlay && active && overlay.contains(active)), role: dialog ? dialog.getAttribute('role') : '', modal: dialog ? dialog.getAttribute('aria-modal') : '', activeId: active ? active.id : '' }; })()"
  );
  if (!lockDialogFocus || lockDialogFocus.inOverlay !== true || lockDialogFocus.role !== "dialog" || lockDialogFocus.modal !== "true") {
    throw new Error("the private lock dialog did not move focus inside: " + JSON.stringify(lockDialogFocus || {}));
  }
  await evaluate(
    cdp,
    `(() => {
      document.getElementById('lock-unlock-password').value = 'browser lock passphrase 123';
      const form = document.getElementById('lock-unlock-form');
      if (typeof form.requestSubmit === 'function') form.requestSubmit();
      else form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
      return true;
    })()`
  );
  await waitFor(
    cdp,
    "Boolean(document.getElementById('lock-overlay').hidden && /Private lock is on/i.test(document.getElementById('lock-status').textContent || '') && /\(manual lock\)/i.test(document.getElementById('lock-history').textContent || ''))",
    "the private lock unlock",
    timeoutMs
  );
  const lockDialogClosed = await evaluate(
    cdp,
    "(() => { const overlay = document.getElementById('lock-overlay'); return { hidden: Boolean(overlay && overlay.hidden), focusInside: Boolean(overlay && document.activeElement && overlay.contains(document.activeElement)) }; })()"
  );
  if (!lockDialogClosed || lockDialogClosed.hidden !== true || lockDialogClosed.focusInside !== false) {
    throw new Error("focus stayed inside the closed private lock dialog: " + JSON.stringify(lockDialogClosed || {}));
  }
  await evaluate(
    cdp,
    `(() => {
      document.getElementById('lock-current').value = 'browser lock passphrase 123';
      document.getElementById('lock-disable').click();
      return true;
    })()`
  );
  await waitFor(
    cdp,
    "Boolean(/lock is off/i.test(document.getElementById('lock-status').textContent || ''))",
    "the private lock disable",
    timeoutMs
  );

  // Keyboard-only use, reduced motion, and 200% zoom layout.
  const checkKeyboardAccess = async () => {
    const positiveTabindex = await evaluate(
      cdp,
      "(() => { const bad = []; for (const element of document.querySelectorAll('[tabindex]')) { const value = Number(element.getAttribute('tabindex')); if (Number.isFinite(value) && value > 0) bad.push(element.tagName.toLowerCase() + (element.id ? '#' + element.id : '') + '=' + value); } return bad; })()"
    );
    if (Array.isArray(positiveTabindex) && positiveTabindex.length) {
      throw new Error("positive tabindex traps focus order: " + positiveTabindex.join(", "));
    }
    await openView("home", "the Chat view to open for keyboard checks");
    await evaluate(
      cdp,
      "(() => { window.scrollTo(0, 0); if (document.activeElement && typeof document.activeElement.blur === 'function') document.activeElement.blur(); return true; })()"
    );
    const reached = new Set();
    const focusFailures = [];
    const failedLabels = new Set();
    for (let step = 0; step < 90; step += 1) {
      await pressKey(cdp, "Tab");
      const focused = await evaluate(
        cdp,
        `(() => {
          const element = document.activeElement;
          if (!element || element === document.body || element === document.documentElement) return null;
          const style = window.getComputedStyle(element);
          const rect = element.getBoundingClientRect();
          const tag = String(element.tagName || "").toLowerCase();
          const inputType = String(element.type || "").toLowerCase();
          const classes = typeof element.className === "string" ? element.className.trim().split(/\\s+/).filter(Boolean).slice(0, 2).join(".") : "";
          const outlineVisible = style.outlineStyle !== "none" && parseFloat(style.outlineWidth || "0") >= 1;
          const shadowVisible = Boolean(style.boxShadow && style.boxShadow !== "none");
          const textLike = tag === "textarea" || tag === "select" || (tag === "input" && !["checkbox", "radio", "range", "color", "file", "button", "submit", "reset"].includes(inputType));
          const borderVisible = textLike && style.borderColor === "rgb(132, 182, 230)";
          const visible = rect.width > 0 && rect.height > 0 && rect.right > 0 && rect.left < window.innerWidth && rect.bottom > 0 && rect.top < window.innerHeight && style.visibility !== "hidden" && parseFloat(style.opacity || "1") > 0.01 && !element.closest("[hidden]");
          return {
            tag,
            id: element.id || "",
            classes,
            label: tag + (element.id ? "#" + element.id : "") + (classes ? "." + classes : ""),
            text: String(element.textContent || element.getAttribute("aria-label") || "").replace(/\\s+/g, " ").trim().slice(0, 40),
            view: element.dataset ? String(element.dataset.view || "") : "",
            inPanel: Boolean(element.closest("[data-view-panel]:not([hidden])")),
            indicator: outlineVisible || shadowVisible || borderVisible,
            visible,
            outline: style.outlineStyle + " " + style.outlineWidth,
            border: style.borderColor,
            rect: Math.round(rect.left) + ".." + Math.round(rect.right)
          };
        })()`
      );
      if (!focused) continue;
      if (focused.classes.split(".").includes("skip-link")) reached.add("skip-link");
      if (focused.classes.split(".").includes("nav-button")) reached.add("nav-button");
      if (focused.id === "global-search-input") reached.add("global-search-input");
      if (focused.id === "refresh-view") reached.add("refresh-view");
      if (focused.id === "home-chat-input") reached.add("home-chat-input");
      if (focused.inPanel) reached.add("main-control");
      if (!failedLabels.has(focused.label)) {
        if (!focused.visible) {
          failedLabels.add(focused.label);
          focusFailures.push("hidden or offscreen focus on " + focused.label + " (" + focused.rect + ")");
        } else if (!focused.indicator) {
          failedLabels.add(focused.label);
          focusFailures.push("no visible focus indicator on " + focused.label + " (outline " + focused.outline + ", border " + focused.border + ")");
        }
      }
      if (["skip-link", "nav-button", "global-search-input", "refresh-view", "home-chat-input"].every((item) => reached.has(item))) break;
    }
    const missing = ["skip-link", "nav-button", "global-search-input", "refresh-view", "home-chat-input"].filter((item) => !reached.has(item));
    if (missing.length) {
      throw new Error("keyboard Tab order did not reach: " + missing.join(", ") + " (reached " + Array.from(reached).join(", ") + ")");
    }
    if (focusFailures.length) {
      throw new Error("keyboard focus check failed: " + focusFailures.slice(0, 4).join("; "));
    }

    const focusViewButton = async (view) => {
      const ok = await evaluate(
        cdp,
        `(() => { const button = document.querySelector('.nav-button[data-view="${view}"]'); if (!button) return false; button.focus(); return document.activeElement === button; })()`
      );
      if (!ok) throw new Error("could not focus the " + view + " nav button for keyboard activation");
    };
    const activeAfterSwitch = async () =>
      evaluate(
        cdp,
        "(() => { const active = document.activeElement; const rect = active ? active.getBoundingClientRect() : null; return { ok: Boolean(active && active !== document.body && active !== document.documentElement && rect && rect.width > 0 && rect.height > 0 && window.getComputedStyle(active).visibility !== 'hidden'), id: active ? active.id : '', tag: active ? active.tagName : '' }; })()"
      );
    await focusViewButton("control");
    await pressKey(cdp, "Enter");
    await waitFor(
      cdp,
      "window.location.hash === '#control' && Boolean(document.querySelector('[data-view-panel=\"control\"]') && !document.querySelector('[data-view-panel=\"control\"]').hidden)",
      "the Control view to open from the Enter key",
      timeoutMs
    );
    const afterEnter = await activeAfterSwitch();
    if (!afterEnter || afterEnter.ok !== true) {
      throw new Error("focus was lost after Enter opened Control: " + JSON.stringify(afterEnter || {}));
    }
    await focusViewButton("home");
    await pressKey(cdp, "Space");
    await waitFor(
      cdp,
      "window.location.hash === '#home' && Boolean(document.querySelector('[data-view-panel=\"home\"]') && !document.querySelector('[data-view-panel=\"home\"]').hidden)",
      "the Chat view to open from the Space key",
      timeoutMs
    );
    const afterSpace = await activeAfterSwitch();
    if (!afterSpace || afterSpace.ok !== true) {
      throw new Error("focus was lost after Space opened Chat: " + JSON.stringify(afterSpace || {}));
    }

    await openView("field", "the Field view to open for keyboard checkbox checks");
    await waitFor(
      cdp,
      "Boolean(document.getElementById('field-large-text') && !document.getElementById('field-large-text').closest('[hidden]') && document.getElementById('view-field') && !document.getElementById('view-field').hidden)",
      "the Field large-text checkbox",
      timeoutMs
    );
    const checkboxFocus = await evaluate(
      cdp,
      `(() => {
        const box = document.getElementById('field-large-text');
        if (!box) return { ok: false };
        if (box.checked) box.click();
        box.focus();
        const style = window.getComputedStyle(box);
        const outlineVisible = style.outlineStyle !== "none" && parseFloat(style.outlineWidth || "0") >= 1;
        const shadowVisible = Boolean(style.boxShadow && style.boxShadow !== "none");
        return { ok: document.activeElement === box, checked: box.checked, indicator: outlineVisible || shadowVisible, focusVisible: box.matches(":focus-visible"), outline: style.outlineStyle + " " + style.outlineWidth, shadow: style.boxShadow };
      })()`
    );
    if (!checkboxFocus || checkboxFocus.ok !== true) {
      throw new Error("could not focus the Field large-text checkbox: " + JSON.stringify(checkboxFocus || {}));
    }
    if (checkboxFocus.indicator !== true) {
      throw new Error("the Field large-text checkbox has no visible focus indicator: " + JSON.stringify(checkboxFocus));
    }
    await pressKey(cdp, "Space");
    await waitFor(
      cdp,
      "Boolean(document.getElementById('field-large-text').checked && document.getElementById('view-field').classList.contains('field-large-text'))",
      "the Space key to turn on Field large text",
      timeoutMs
    );
    await pressKey(cdp, "Space");
    await waitFor(
      cdp,
      "Boolean(!document.getElementById('field-large-text').checked && !document.getElementById('view-field').classList.contains('field-large-text'))",
      "the Space key to turn off Field large text",
      timeoutMs
    );
  };

  const checkReducedMotion = async () => {
    await cdp.send("Emulation.setEmulatedMedia", {
      features: [{ name: "prefers-reduced-motion", value: "reduce" }],
    });
    try {
      await settlePage(cdp);
      const matches = await evaluate(cdp, "window.matchMedia('(prefers-reduced-motion: reduce)').matches");
      if (matches !== true) throw new Error("reduced-motion emulation did not apply");
      const motionProbe = await evaluate(
        cdp,
        `(() => {
          const probe = document.createElement("div");
          probe.id = "__offgrid_motion_probe__";
          probe.style.cssText = "position:fixed;left:0;top:0;width:10px;height:10px;transition:opacity 5s linear !important;";
          document.body.appendChild(probe);
          const style = window.getComputedStyle(probe);
          const duration = parseFloat(String(style.transitionDuration || "0s").split(",")[0]) || 0;
          probe.remove();
          return { duration, detected: duration > 0.01 };
        })()`
      );
      if (!motionProbe || motionProbe.detected !== true) {
        throw new Error("the reduced-motion detector probe did not detect injected long motion: " + JSON.stringify(motionProbe || {}));
      }
      const motion = await evaluate(
        cdp,
        `(() => {
          const bad = [];
          let examined = 0;
          const durations = (value) => String(value || "0s").split(",").map((part) => parseFloat(part) || 0);
          const elements = Array.from(document.querySelectorAll("body *")).slice(0, 2500);
          for (const element of elements) {
            examined += 1;
            const style = window.getComputedStyle(element);
            const rect = element.getBoundingClientRect();
            if (rect.width <= 0 || rect.height <= 0 || style.display === "none" || style.visibility === "hidden") continue;
            const transitionOn = style.transitionProperty && style.transitionProperty !== "none" && durations(style.transitionDuration).some((value) => value > 0.01);
            const animationOn = style.animationName && style.animationName !== "none" && durations(style.animationDuration).some((value) => value > 0.01);
            if (transitionOn || animationOn) {
              const label = element.tagName.toLowerCase() + (element.id ? "#" + element.id : "") + (typeof element.className === "string" && element.className ? "." + element.className.trim().split(/\\s+/).slice(0, 2).join(".") : "");
              bad.push(label + (transitionOn ? " transition " + style.transitionDuration : " animation " + style.animationDuration));
              if (bad.length >= 12) break;
            }
          }
          const running = typeof document.getAnimations === "function" ? document.getAnimations().filter((item) => item.playState === "running" && item.effect && Number(item.effect.getTiming().duration || 0) > 20).length : 0;
          return { bad, running, examined };
        })()`
      );
      if (!motion || Number(motion.examined) < 1) {
        throw new Error("the reduced-motion check did not inspect any elements");
      }
      if (motion && Array.isArray(motion.bad) && motion.bad.length) {
        throw new Error("long motion remains under prefers-reduced-motion: " + motion.bad.join("; "));
      }
      if (motion && Number(motion.running) > 0) {
        throw new Error("long animations are still running under prefers-reduced-motion: " + motion.running);
      }
      await openView("control", "the Control view under reduced motion");
      await openView("home", "the Chat view under reduced motion");
    } finally {
      await cdp.send("Emulation.setEmulatedMedia", { features: [] });
    }
    const off = await evaluate(cdp, "window.matchMedia('(prefers-reduced-motion: reduce)').matches");
    if (off === true) throw new Error("reduced-motion emulation was not cleared");
  };

  const checkZoomedLayout = async () => {
    await cdp.send("Emulation.setDeviceMetricsOverride", {
      width: 640,
      height: 450,
      deviceScaleFactor: 1,
      mobile: false,
    });
    try {
      const zoomedWidth = await evaluate(cdp, "window.innerWidth");
      if (!(Number(zoomedWidth) >= 630 && Number(zoomedWidth) <= 650)) {
        throw new Error("the 200% zoom viewport override did not apply: " + JSON.stringify({ width: zoomedWidth }));
      }
      for (const view of ["home", "control", "learn", "field", "hub", "security", "library", "coding", "system"]) {
        await openView(view, "the " + view + " view at 200% zoom");
        await settlePage(cdp);
        await checkNoHorizontalOverflow(view + " at 200% zoom");
        await assertVisibleInViewport(
          ["#menu-toggle", "#global-search-input", "#refresh-view", "#view-title"],
          "200% zoom"
        );
      }
    } finally {
      await cdp.send("Emulation.clearDeviceMetricsOverride");
    }
  };

  // Stage 3 web surface: opening system web, in-place node details, Full
  // Dashboard, separate warmth readings, Scout guide, and arm state sync.
  const checkSystemWeb = async () => {
    await cdp.send("Emulation.setDeviceMetricsOverride", {
      width: 1280,
      height: 900,
      deviceScaleFactor: 1,
      mobile: false,
    });
    await openView("control", "the Control view for the system web check");
    await waitFor(
      cdp,
      "Boolean(document.querySelectorAll('#system-web-stage .web-node').length === 5 && document.querySelector('[data-view-panel=\"control\"]').firstElementChild && document.querySelector('[data-view-panel=\"control\"]').firstElementChild.id === 'system-web-card')",
      "the system web to be the first Control card",
      timeoutMs
    );
    const dock = await evaluate(
      cdp,
      `(() => {
        const guide = document.getElementById('scout-guide');
        const image = document.getElementById('scout-guide-image');
        const line = document.getElementById('scout-guide-line');
        const style = image ? window.getComputedStyle(image) : null;
        return {
          visible: Boolean(guide && guide.getBoundingClientRect().width > 20),
          src: image ? String(image.getAttribute('src') || '') : '',
          line: line ? String(line.textContent || '').trim() : '',
          animation: style ? String(style.animationName || '') : '',
        };
      })()`
    );
    if (!dock || !dock.visible || !String(dock.src || "").startsWith("./assets/characters/scout/scout-") || !String(dock.src || "").endsWith(".webp") || !dock.line || !dock.animation || dock.animation === "none") {
      throw new Error("the Scout guide dock is missing or not animated: " + JSON.stringify(dock || {}));
    }
    await evaluate(cdp, "document.querySelector('#system-web-stage .web-node[data-system=\"power\"]').click(); true");
    await waitFor(
      cdp,
      "Boolean(!document.getElementById('system-node-detail').hidden && /Power/.test((document.getElementById('system-node-detail').querySelector('h3') || {}).textContent || '') && document.querySelector('#system-web-stage .web-node[data-system=\"power\"]').getAttribute('aria-expanded') === 'true')",
      "the Power node details to expand in place",
      timeoutMs
    );
    await evaluate(cdp, "document.getElementById('web-mode-dashboard').click(); true");
    await waitFor(
      cdp,
      "Boolean(!document.getElementById('system-full-dashboard').hidden && document.querySelectorAll('#system-full-dashboard .dashboard-panel').length === 5 && document.querySelectorAll('#system-full-dashboard .chart-card').length === 4)",
      "the Full Dashboard with five system panels and four charts",
      timeoutMs
    );
    await settlePage(cdp);
    await checkNoHorizontalOverflow("the Full Dashboard");
    const dashboard = await evaluate(
      cdp,
      `(() => {
        const panels = Array.from(document.querySelectorAll('#system-full-dashboard .dashboard-panel')).map((node) => node.getAttribute('data-system'));
        const charts = Array.from(document.querySelectorAll('#system-full-dashboard .chart-card')).map((node) => node.getAttribute('data-chart'));
        const readings = Array.from(document.querySelectorAll('#system-full-dashboard .reading-tile')).map((node) => node.getAttribute('data-reading'));
        const chartScouts = document.querySelectorAll('#system-full-dashboard .chart-empty img').length;
        return {
          panels,
          charts,
          readings,
          chartScouts,
          mergedKey: readings.some((id) => /score|combined|warmth/i.test(String(id || ''))),
        };
      })()`
    );
    if (!dashboard || !Array.isArray(dashboard.panels) || dashboard.panels.join(",") !== "power,water,warmth,security,learning") {
      throw new Error("the Full Dashboard panels are incomplete: " + JSON.stringify(dashboard || {}));
    }
    if (!Array.isArray(dashboard.charts) || dashboard.charts.join(",") !== "power,battery,water,temperature") {
      throw new Error("the Full Dashboard charts are incomplete: " + JSON.stringify(dashboard || {}));
    }
    if (!Array.isArray(dashboard.readings) || !dashboard.readings.includes("indoor_temp") || !dashboard.readings.includes("propane") || dashboard.mergedKey) {
      throw new Error("temperature and propane are not separate readings: " + JSON.stringify(dashboard || {}));
    }
    if (Number(dashboard.chartScouts) !== 4) {
      throw new Error("empty chart states are missing Scout: " + JSON.stringify(dashboard || {}));
    }
    await evaluate(cdp, "window.scrollTo(0, 0); document.getElementById('overview-arm').click(); true");
    await waitFor(
      cdp,
      "Boolean(/House: Armed/.test(document.getElementById('house-armed-pill').textContent || '') && Array.from(document.querySelectorAll('[data-armed-state]')).every((node) => /Armed/.test(node.textContent || '')))",
      "Arm house to update web and dashboard state",
      timeoutMs
    );
    await evaluate(cdp, "document.getElementById('overview-disarm').click(); true");
    await waitFor(
      cdp,
      "Boolean(/House: Disarmed/.test(document.getElementById('house-armed-pill').textContent || '') && Array.from(document.querySelectorAll('[data-armed-state]')).every((node) => /Disarmed/.test(node.textContent || '')))",
      "Disarm house to restore the shared state",
      timeoutMs
    );
    await evaluate(cdp, "document.getElementById('web-mode-web').click(); true");
  };

  await cdp.send("Emulation.setDeviceMetricsOverride", {
    width: 1280,
    height: 900,
    deviceScaleFactor: 1,
    mobile: false,
  });
  try {
    await checkKeyboardAccess();
    await checkReducedMotion();
    await checkZoomedLayout();
    await checkSystemWeb();
  } finally {
    await cdp.send("Emulation.clearDeviceMetricsOverride");
  }

  // Prove the contrast scan still detects low-contrast text before trusting a clean run.
  const contrastProbeSetup = await evaluate(
    cdp,
    `(() => {
      const holder = document.createElement('div');
      holder.id = '__offgrid_contrast_probe__';
      holder.textContent = 'Contrast probe text';
      holder.style.cssText = 'position:fixed;left:0;top:0;z-index:9999;padding:4px;color:#8a8a8a !important;background-color:#949494 !important;';
      document.body.appendChild(holder);
      return true;
    })()`
  );
  let contrastProbeIssues = [];
  try {
    const probeResult = await collectContrastIssues(cdp, "contrast probe", ["#__offgrid_contrast_probe__"]);
    contrastProbeIssues = probeResult.issues || [];
  } finally {
    await evaluate(
      cdp,
      "(() => { const probe = document.getElementById('__offgrid_contrast_probe__'); if (probe) probe.remove(); return true; })()"
    );
  }
  if (
    contrastProbeSetup !== true ||
    !contrastProbeIssues.some((item) => item && String(item.element || "").includes("__offgrid_contrast_probe__"))
  ) {
    throw new Error("the contrast check probe did not detect low-contrast text: " + JSON.stringify(contrastProbeIssues));
  }
  if (contrastChecked === 0) {
    throw new Error("the text contrast check scanned no visible text");
  }

  // Prove the audit still detects missing names before trusting a clean run.
  await evaluate(
    cdp,
    `(() => {
      const holder = document.createElement('div');
      holder.id = '__offgrid_a11y_probe__';
      holder.style.cssText = 'position:fixed;left:0;top:0;width:120px;height:44px;z-index:9999';
      const button = document.createElement('button');
      button.id = '__offgrid_a11y_probe_button__';
      button.type = 'button';
      const input = document.createElement('input');
      input.id = '__offgrid_a11y_probe_input__';
      input.type = 'text';
      holder.appendChild(button);
      holder.appendChild(input);
      const select = document.createElement('select');
      select.id = '__offgrid_a11y_probe_select__';
      select.appendChild(document.createElement('option'));
      holder.appendChild(select);
      const textarea = document.createElement('textarea');
      textarea.id = '__offgrid_a11y_probe_textarea__';
      holder.appendChild(textarea);
      const linkButton = document.createElement('a');
      linkButton.id = '__offgrid_a11y_probe_link_button__';
      linkButton.setAttribute('role', 'button');
      linkButton.href = '#';
      holder.appendChild(linkButton);
      const checkbox = document.createElement('input');
      checkbox.id = '__offgrid_a11y_probe_checkbox__';
      checkbox.type = 'checkbox';
      holder.appendChild(checkbox);
      const radio = document.createElement('input');
      radio.id = '__offgrid_a11y_probe_radio__';
      radio.type = 'radio';
      holder.appendChild(radio);
      const tab = document.createElement('div');
      tab.id = '__offgrid_a11y_probe_tab__';
      tab.setAttribute('role', 'tab');
      tab.tabIndex = 0;
      holder.appendChild(tab);
      document.body.appendChild(holder);
      return true;
    })()`
  );
  const probeExpected = [
    "__offgrid_a11y_probe_button__",
    "__offgrid_a11y_probe_input__",
    "__offgrid_a11y_probe_select__",
    "__offgrid_a11y_probe_textarea__",
    "__offgrid_a11y_probe_link_button__",
    "__offgrid_a11y_probe_checkbox__",
    "__offgrid_a11y_probe_radio__",
    "__offgrid_a11y_probe_tab__",
  ];
  let probeIssues = [];
  try {
    const probeStarted = Date.now();
    while (Date.now() - probeStarted < 2500) {
      await settlePage(cdp);
      probeIssues = await collectAccessibilityIssues(cdp);
      const found = new Set((probeIssues || []).map((item) => item && item.id));
      if (probeExpected.every((id) => found.has(id))) break;
    }
  } finally {
    await evaluate(
      cdp,
      "(() => { const holder = document.getElementById('__offgrid_a11y_probe__'); if (holder) holder.remove(); return true; })()"
    );
  }
  const probeIds = new Set((Array.isArray(probeIssues) ? probeIssues : []).map((item) => item && item.id));
  const missingProbe = probeExpected.filter((id) => !probeIds.has(id));
  if (missingProbe.length) {
    throw new Error("the accessibility audit probe did not detect unlabeled controls: " + missingProbe.join(", ") + " — " + JSON.stringify(probeIssues));
  }
  if (contrastIssues.length) {
    const sample = contrastIssues.slice(0, 8).map((item) => {
      return item.context + ": " + item.element + ' "' + item.text + '" ratio ' + item.ratio + " < " + item.required + " (" + item.foreground + " on " + item.background + ")";
    });
    throw new Error("text contrast below WCAG AA (" + contrastIssues.length + "): " + sample.join("; "));
  }
  if (accessibilityIssues.length) {
    const sample = accessibilityIssues.slice(0, 8).map((item) => {
      const element =
        item.tag +
        (item.id ? "#" + item.id : "") +
        (item.classes ? "." + item.classes : "") +
        (item.type ? "[type=" + item.type + "]" : "");
      return item.context + ": " + element + (item.hint ? ' ("' + item.hint + '")' : "");
    });
    throw new Error(
      "visible controls without an accessible name (" + accessibilityIssues.length + "): " + sample.join("; ")
    );
  }
  await evaluate(
    cdp,
    `(async () => {
      const response = await fetch('/api/language-choice', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify({ language: 'es' }),
      });
      if (!response.ok) throw new Error('language choice POST failed: ' + response.status);
      window.location.href = '/';
      return true;
    })()`
  );
  await waitFor(
    cdp,
    "Boolean(window.OffGridI18n && window.OffGridI18n.lang() === 'es' && document.documentElement.lang === 'es' && /Espa\u00f1ol/.test(document.body.textContent || '') && document.querySelector('.sidebar'))",
    "Command Center to follow the setup Spanish language choice",
    15000
  ).catch(async (error) => {
    const state = await evaluate(
      cdp,
      "({ href: location.href, lang: window.OffGridI18n ? window.OffGridI18n.lang() : '', htmlLang: document.documentElement.lang, title: document.title })"
    ).catch(() => null);
    throw new Error(String(error.message || error) + " state=" + JSON.stringify(state));
  });
  if (cdp.pageErrors.length) {
    throw new Error("page errors: " + cdp.pageErrors.join(" | "));
  }
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  if (typeof WebSocket !== "function" || typeof fetch !== "function") {
    fail("Node 22 or newer is required for the built-in WebSocket client.", 2);
  }
  const browserPath = findBrowser(args.browser);
  if (!browserPath) {
    fail(
      "no Chromium browser was found. Install Edge or Chrome, or set OFFGRID_BROWSER or --browser.",
      2
    );
  }
  const python = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
  const profileDir = mkdtempSync(join(tmpdir(), "offgrid-browser-profile-"));
  const workspaceDir = mkdtempSync(join(tmpdir(), "offgrid-browser-workspace-"));
  let fixture = null;
  let browser = null;
  let cdp = null;
  let browserLog = "";
  try {
    fixture = spawn(python, ["-u", FIXTURE, workspaceDir], {
      cwd: REPO_ROOT,
      stdio: ["pipe", "pipe", "pipe"],
      windowsHide: true,
    });
    let fixtureErrors = "";
    fixture.stderr.on("data", (chunk) => {
      fixtureErrors += chunk.toString("utf8");
      if (fixtureErrors.length > 4000) fixtureErrors = fixtureErrors.slice(-4000);
    });
    let fixtureExited = false;
    fixture.once("exit", (code) => {
      fixtureExited = true;
      if (code !== null && code !== 0 && !fixtureErrors.trim()) {
        fixtureErrors = "fixture exited with code " + code;
      }
    });
    const portLine = await Promise.race([
      waitForLine(fixture.stdout, 30000),
      new Promise((_, reject) => {
        const timer = setInterval(() => {
          if (fixtureExited) {
            clearInterval(timer);
            reject(new Error("fixture stopped before printing its port: " + fixtureErrors.trim()));
          }
        }, 100);
        setTimeout(() => clearInterval(timer), 31000);
      }),
    ]);
    let info;
    try {
      info = JSON.parse(portLine);
    } catch {
      throw new Error("fixture printed an invalid port line: " + portLine.slice(0, 200));
    }
    if (!info || !Number.isInteger(info.port) || info.port <= 0) {
      throw new Error("fixture did not report a valid port");
    }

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
    const appUrl = `http://127.0.0.1:${info.port}/`;
    await runCheck(cdp, appUrl, args.timeoutMs, info.root);
    console.log("CONTROL_BROWSER_CHECK_OK");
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
      if (fixture) {
        if (fixture.stdin) fixture.stdin.end();
        if (fixture.exitCode === null) fixture.kill();
      }
    } catch {
      /* ignore */
    }
    await sleep(150);
    for (const folder of [profileDir, workspaceDir]) {
      try {
        rmSync(folder, { recursive: true, force: true, maxRetries: 8, retryDelay: 150 });
      } catch {
        /* a still-closing browser can hold a file on Windows; best effort */
      }
    }
  }
}

main().catch((error) => {
  fail(String((error && error.message) || error), 1);
});
