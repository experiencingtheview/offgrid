import { execFile, spawn } from "node:child_process";
import { access, mkdtemp, readFile, rm } from "node:fs/promises";
import { constants } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// CI can start several browser test files at once. The old 45-second test cap,
// 8-second wait and 7-second exit wait were too tight on shared runners.
export const BROWSER_TEST_TIMEOUT_MS = 90000;
const BROWSER_EXIT_TIMEOUT_MS = 15000;
const WAIT_FOR_TIMEOUT_MS = 20000;

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export async function findBrowser() {
  const candidates = [process.env.RV_HUB_BROWSER];
  if (process.env.PROGRAMFILES) {
    candidates.push(
      join(process.env.PROGRAMFILES, "Microsoft/Edge/Application/msedge.exe"),
      join(process.env.PROGRAMFILES, "Google/Chrome/Application/chrome.exe"),
    );
  }
  if (process.env["PROGRAMFILES(X86)"]) {
    candidates.push(
      join(process.env["PROGRAMFILES(X86)"], "Microsoft/Edge/Application/msedge.exe"),
      join(process.env["PROGRAMFILES(X86)"], "Google/Chrome/Application/chrome.exe"),
    );
  }
  candidates.push(
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/usr/bin/microsoft-edge",
  );
  for (const candidate of candidates.filter(Boolean)) {
    try {
      await access(candidate, constants.F_OK);
      return candidate;
    } catch {
      // Try the next common browser path.
    }
  }
  return null;
}

function connectCdp(url) {
  return new Promise((resolve, reject) => {
    const socket = new WebSocket(url);
    const pending = new Map();
    const listeners = new Set();
    let nextId = 1;
    socket.onopen = () => {
      socket.onmessage = (event) => {
        const message = JSON.parse(String(event.data));
        if (message.id !== undefined) {
          const request = pending.get(message.id);
          if (!request) return;
          pending.delete(message.id);
          if (message.error) request.reject(new Error(message.error.message));
          else request.resolve(message.result);
          return;
        }
        for (const listener of listeners) {
          try {
            listener(message);
          } catch {
            // An event listener must not break the DevTools connection.
          }
        }
      };
      socket.onclose = () => {
        for (const request of pending.values()) {
          request.reject(new Error("browser DevTools connection closed"));
        }
        pending.clear();
        listeners.clear();
      };
      resolve({
        send(method, params = {}) {
          const id = nextId;
          nextId += 1;
          return new Promise((resolveRequest, rejectRequest) => {
            pending.set(id, { resolve: resolveRequest, reject: rejectRequest });
            socket.send(JSON.stringify({ id, method, params }));
          });
        },
        onEvent(listener) {
          listeners.add(listener);
          return () => listeners.delete(listener);
        },
        close() {
          listeners.clear();
          if (socket.readyState < 2) socket.close();
        },
      });
    };
    socket.onerror = () => reject(new Error("browser DevTools connection failed"));
  });
}

function waitForExit(child, timeoutMs) {
  if (child.exitCode !== null) return Promise.resolve(true);
  return Promise.race([
    new Promise((resolve) => child.once("exit", () => resolve(true))),
    delay(timeoutMs).then(() => false),
  ]);
}

async function killTree(child) {
  if (!child.pid) return;
  if (process.platform === "win32") {
    await new Promise((resolve) => {
      execFile(
        "taskkill",
        ["/PID", String(child.pid), "/T", "/F"],
        () => resolve(),
      );
    });
    return;
  }
  try {
    process.kill(-child.pid, "SIGKILL");
  } catch {
    child.kill("SIGKILL");
  }
}

async function stopBrowser(child, userDataDir, browserCdp) {
  if (browserCdp) {
    await Promise.race([
      browserCdp.send("Browser.close").catch(() => {}),
      delay(2000),
    ]);
    browserCdp.close();
  }
  let exited = await waitForExit(child, BROWSER_EXIT_TIMEOUT_MS);
  if (!exited) {
    await killTree(child);
    exited = await waitForExit(child, BROWSER_EXIT_TIMEOUT_MS);
  }
  const exitError = exited
    ? null
    : new Error("browser process did not exit");
  for (let attempt = 0; attempt < 50; attempt += 1) {
    try {
      await rm(userDataDir, { recursive: true, force: true });
      if (exitError) throw exitError;
      return;
    } catch (error) {
      if (error === exitError) throw error;
      await delay(200);
    }
  }
  if (exitError) throw exitError;
  throw new Error(`could not remove browser profile ${userDataDir}`);
}

export async function startBrowser(
  browserPath,
  { ignoreCertificateErrors = false, args = [] } = {},
) {
  const userDataDir = await mkdtemp(join(tmpdir(), "rv-hub-browser-"));
  const child = spawn(
    browserPath,
    [
      "--headless=new",
      "--disable-gpu",
      "--disable-dev-shm-usage",
      "--disable-extensions",
      "--no-first-run",
      "--no-default-browser-check",
      "--no-sandbox",
      "--disable-background-networking",
      "--disable-breakpad",
      "--disable-component-update",
      "--disable-crash-reporter",
      "--disable-sync",
      "--remote-debugging-port=0",
      ...(ignoreCertificateErrors ? ["--ignore-certificate-errors"] : []),
      ...args,
      `--user-data-dir=${userDataDir}`,
      "about:blank",
    ],
    { stdio: "ignore", detached: process.platform !== "win32" },
  );
  let browserCdp = null;
  let spawnError = null;
  child.once("error", (error) => {
    spawnError = error;
  });
  try {
    let port = null;
    for (let attempt = 0; attempt < 100 && !port; attempt += 1) {
      if (spawnError) throw spawnError;
      try {
        const activePort = await readFile(join(userDataDir, "DevToolsActivePort"), "utf8");
        port = Number(activePort.split("\n")[0]);
      } catch {
        // The browser is still starting.
      }
      if (!port) await delay(100);
    }
    if (!port) throw new Error("browser did not open a DevTools port");
    const version = await (await fetch(`http://127.0.0.1:${port}/json/version`)).json();
    if (!version?.webSocketDebuggerUrl) throw new Error("browser has no DevTools endpoint");
    browserCdp = await connectCdp(version.webSocketDebuggerUrl);
    const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    let target = targets.find((item) => item.type === "page");
    if (!target) {
      target = await (
        await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: "PUT" })
      ).json();
    }
    if (!target?.webSocketDebuggerUrl) throw new Error("browser has no page target");
    const cdp = await connectCdp(target.webSocketDebuggerUrl);
    await cdp.send("Page.enable");
    await cdp.send("Runtime.enable");
    return {
      cdp,
      close: async () => {
        cdp.close();
        await stopBrowser(child, userDataDir, browserCdp);
      },
    };
  } catch (error) {
    try {
      await stopBrowser(child, userDataDir, browserCdp);
    } catch (cleanupError) {
      error.cause = cleanupError;
    }
    throw error;
  }
}

export async function evaluate(cdp, expression) {
  const result = await cdp.send("Runtime.evaluate", {
    expression,
    awaitPromise: true,
    returnByValue: true,
  });
  if (result.exceptionDetails) {
    throw new Error(result.exceptionDetails.text || "browser evaluation failed");
  }
  return result.result.value;
}

export async function waitFor(description, predicate, timeoutMs = WAIT_FOR_TIMEOUT_MS) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      if (await predicate()) return;
    } catch {
      // The page may still be navigating.
    }
    await delay(50);
  }
  throw new Error(`timed out waiting for ${description}`);
}

export function handleNextDialog(cdp, { accept = true, timeoutMs = 5000 } = {}) {
  return new Promise((resolve, reject) => {
    let off = null;
    const timer = setTimeout(() => {
      off?.();
      reject(new Error("timed out waiting for a browser dialog"));
    }, timeoutMs);
    off = cdp.onEvent((event) => {
      if (event.method !== "Page.javascriptDialogOpening") return;
      clearTimeout(timer);
      off();
      cdp.send("Page.handleJavaScriptDialog", { accept }).then(
        () => resolve(event.params),
        reject,
      );
    });
  });
}
