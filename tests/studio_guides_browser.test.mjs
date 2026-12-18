import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { createServer } from "node:http";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { extname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import {
  BROWSER_TEST_TIMEOUT_MS,
  evaluate,
  findBrowser,
  startBrowser,
  waitFor,
} from "../rv-hub/tests/browser-cdp.mjs";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const WEB_ROOT = fileURLToPath(new URL("../offgrid/web/", import.meta.url));
const PYTHON =
  process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
const CONTENT_TYPES = {
  ".css": "text/css; charset=utf-8",
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".json": "application/json",
  ".svg": "image/svg+xml",
};

const MARKDOWN = `# Build guide: Roof Vent Tutorial

Source: roof-vent-tutorial.txt
Status: draft — not a safety certification.

## Safety checks

- [ ] Wear eye protection before battery work.
- [ ] Use a stable ladder and a spotter.

## Warnings found

- [ ] Use a stable ladder and a spotter.

## Parts and materials

- [ ] vent fan
- [ ] butyl tape

## Tools

- [ ] drill
- [ ] screwdriver

## Steps

1. [ ] Turn off the battery disconnect.
2. [ ] Install the vent fan on the roof.
`;
const digest = (value) => createHash("sha256").update(value).digest("hex");
const CLI_PATH = ".offgrid/guides/cli-guide.md";
const BROKEN_PATH = ".offgrid/guides/broken-guide.md";
const LONG_PATH =
  ".offgrid/guides/roofventfaninstallwithbutyltapeanddicorlapsealantonafiberglassroofrev2finalapprovedversion.md";
const LONG_TITLE =
  "Roof Vent Fan Install with Butyl Tape and Dicor Lap Sealant on a Fiberglass Roof";
const CLI_MARKDOWN = `# Build guide: CLI Solar Guide

Source: cli-transcript.txt
Status: draft — not a safety certification.

## Steps

1. [ ] Mount the solar panel.
`;
const CLI_BYTES = Buffer.byteLength(CLI_MARKDOWN);
const CLI_HASH = digest(CLI_MARKDOWN);
const emptyMarks = () => ({
  checks: [],
  warnings: [],
  parts: [],
  tools: [],
  steps: [],
});
const CLI_GUIDE = {
  title: "CLI Solar Guide",
  generation: "gen-cli",
  source: "cli-transcript.txt",
  relative_path: CLI_PATH,
  steps: ["Mount the solar panel."],
  start_checks: [],
  warnings: [],
  parts: [],
  tools: [],
  unsafe: [],
  bytes: CLI_BYTES,
  sha256: CLI_HASH,
};
const GUIDE = {
  title: "Roof Vent Tutorial",
  source: "roof-vent-tutorial.txt",
  relative_path: ".offgrid/guides/roof-vent-tutorial.md",
  steps: [
    "Turn off the battery disconnect.",
    "Install the vent fan on the roof.",
  ],
  parts: ["vent fan", "butyl tape"],
  tools: ["drill", "screwdriver"],
  warnings: ["Use a stable ladder and a spotter."],
  unsafe: [
    {
      text: "Connect the generator to the house panel without a transfer switch.",
      reasons: [
        "Connecting a generator or inverter to a panel without a transfer switch can backfeed the grid.",
      ],
    },
  ],
  start_checks: [
    "Wear eye protection before battery work.",
    "Use a stable ladder and a spotter.",
  ],
  bytes: Buffer.byteLength(MARKDOWN),
  sha256: digest(MARKDOWN),
};

function sendJson(response, payload, status = 200) {
  response.writeHead(status, {
    "Cache-Control": "no-store",
    "Content-Type": "application/json",
  });
  response.end(JSON.stringify(payload));
}

async function readJson(request) {
  let data = "";
  for await (const chunk of request) data += chunk;
  return data ? JSON.parse(data) : {};
}

async function serveStatic(pathname, response) {
  const relative = pathname === "/" ? "index.html" : pathname.replace(/^\/+/, "");
  const file = join(WEB_ROOT, relative);
  if (!file.startsWith(WEB_ROOT)) {
    response.writeHead(404);
    response.end("not found");
    return;
  }
  try {
    const data = await readFile(file);
    response.writeHead(200, {
      "Content-Type": CONTENT_TYPES[extname(file)] || "application/octet-stream",
    });
    response.end(data);
  } catch {
    response.writeHead(404);
    response.end("not found");
  }
}

async function startStudioServer() {
  let built = false;
  const requests = [];
  const progress = new Map();
  const progressUpdated = new Map();
  const progressRevision = new Map();
  const progressSession = new Map();
  const progressPageRevision = new Map();
  let progressDelayMs = 0;
  let progressFailures = 0;
  let guideGeneration = "gen-main";
  const marksFor = (path) => progress.get(path) || emptyMarks();
  const revisionFor = (path) => progressRevision.get(path) || 0;
  const mergeMarks = (current, base, incoming) => {
    const merged = emptyMarks();
    for (const group of Object.keys(merged)) {
      const currentValues = new Set(current[group] || []);
      const baseValues = new Set(base[group] || []);
      const incomingValues = new Set(incoming[group] || []);
      for (const value of baseValues) {
        if (!incomingValues.has(value)) currentValues.delete(value);
      }
      for (const value of incomingValues) {
        if (!baseValues.has(value)) currentValues.add(value);
      }
      merged[group] = [...currentValues].sort((left, right) => left - right);
    }
    return merged;
  };
  const saveMarks = (path, marks, revision) => {
    progress.set(path, marks || emptyMarks());
    progressUpdated.set(path, new Date().toISOString());
    progressRevision.set(path, revision);
    return progress.get(path);
  };
  const server = createServer(async (request, response) => {
    const url = new URL(request.url || "/", "http://127.0.0.1");
    try {
      if (url.pathname === "/v1/offgrid/guides" && request.method === "GET") {
        const guides = built
          ? [
              { path: GUIDE.relative_path, title: GUIDE.title },
              { path: CLI_PATH, title: "CLI Solar Guide" },
              { path: BROKEN_PATH, title: "Broken Guide" },
              { path: LONG_PATH, title: LONG_TITLE },
            ]
          : [];
        sendJson(response, { guides });
        return;
      }
      if (url.pathname === "/v1/offgrid/guides" && request.method === "POST") {
        const body = await readJson(request);
        const record = { path: url.pathname, body, startedAt: Date.now() };
        requests.push(record);
        if (built && body.force !== true) {
          record.status = 400;
          sendJson(
            response,
            {
              error: {
                message:
                  "guide already exists: .offgrid/guides/roof-vent-tutorial.md (tick Replace a saved guide to replace it)",
              },
            },
            400,
          );
          return;
        }
        record.status = 200;
        built = true;
        if (body.force === true) guideGeneration = "gen-" + Date.now();
        progress.delete(GUIDE.relative_path);
        progressUpdated.delete(GUIDE.relative_path);
        progressRevision.delete(GUIDE.relative_path);
        progressSession.delete(GUIDE.relative_path);
        progressPageRevision.delete(GUIDE.relative_path);
        sendJson(response, { ...GUIDE, generation: guideGeneration });
        return;
      }
      if (
        url.pathname === "/v1/offgrid/guides/progress" &&
        request.method === "POST"
      ) {
        const body = await readJson(request);
        const record = { path: url.pathname, body, startedAt: Date.now() };
        requests.push(record);
        if (progressDelayMs) {
          await new Promise((resolve) => setTimeout(resolve, progressDelayMs));
        }
        record.completedAt = Date.now();
        if (progressFailures > 0) {
          progressFailures -= 1;
          record.status = 500;
          sendJson(
            response,
            { error: { message: "progress save failed" } },
            500,
          );
          return;
        }
        const expected =
          body.path === GUIDE.relative_path
            ? GUIDE.sha256
            : body.path === CLI_PATH
              ? CLI_HASH
              : null;
        const expectedGeneration =
          body.path === GUIDE.relative_path
            ? guideGeneration
            : body.path === CLI_PATH
              ? CLI_GUIDE.generation
              : null;
        if (
          !expected ||
          body.sha256 !== expected ||
          body.generation !== expectedGeneration
        ) {
          sendJson(
            response,
            { error: { message: "the guide changed; reopen it before saving marks" } },
            400,
          );
          return;
        }
        const pageSession = progressSession.get(body.path) || "";
        const pageRevision = progressPageRevision.get(body.path) || 0;
        if (
          body.session &&
          body.session === pageSession &&
          Number(body.revision) <= pageRevision
        ) {
          record.status = 200;
          sendJson(response, {
            relative_path: body.path,
            marks: marksFor(body.path),
            revision: revisionFor(body.path),
            merged: false,
            updated_at: progressUpdated.get(body.path) || "",
          });
          return;
        }
        const currentRevision = revisionFor(body.path);
        const baseRevision = Number(body.base_revision) || 0;
        const baseMarks =
          body.base_marks && typeof body.base_marks === "object"
            ? body.base_marks
            : emptyMarks();
        const nextMarks =
          currentRevision > baseRevision
            ? mergeMarks(marksFor(body.path), baseMarks, body.marks)
            : body.marks;
        const marks = saveMarks(body.path, nextMarks, currentRevision + 1);
        progressSession.set(body.path, body.session || "");
        progressPageRevision.set(body.path, Number(body.revision) || 0);
        record.status = 200;
        sendJson(response, {
          relative_path: body.path,
          marks,
          revision: revisionFor(body.path),
          merged: currentRevision > baseRevision,
          updated_at: progressUpdated.get(body.path),
        });
        return;
      }
      if (
        url.pathname === "/v1/offgrid/guides/content" &&
        request.method === "GET"
      ) {
        requests.push({
          path: url.pathname,
          query: url.searchParams.get("path"),
        });
        const path = url.searchParams.get("path");
        if (path === BROKEN_PATH) {
          sendJson(
            response,
            { error: { message: "could not open saved guide: file is missing" } },
            400,
          );
          return;
        }
        if (path === CLI_PATH) {
          sendJson(response, {
            path: CLI_PATH,
            title: "CLI Solar Guide",
            markdown: CLI_MARKDOWN,
            bytes: CLI_BYTES,
            sha256: CLI_HASH,
            generation: CLI_GUIDE.generation,
            guide: CLI_GUIDE,
            progress: {
              marks: marksFor(CLI_PATH),
              revision: revisionFor(CLI_PATH),
              updated_at: progressUpdated.get(CLI_PATH) || "",
            },
          });
          return;
        }
        if (path !== GUIDE.relative_path) {
          sendJson(
            response,
            { error: { message: "that file is not a saved build guide" } },
            400,
          );
          return;
        }
        sendJson(response, {
          path: GUIDE.relative_path,
          title: GUIDE.title,
          markdown: MARKDOWN,
          bytes: GUIDE.bytes,
                      sha256: GUIDE.sha256,
            generation: guideGeneration,
            guide: { ...GUIDE, generation: guideGeneration },
            progress: {
            marks: marksFor(GUIDE.relative_path),
            revision: revisionFor(GUIDE.relative_path),
            updated_at: progressUpdated.get(GUIDE.relative_path) || "",
          },
        });
        return;
      }
      if (url.pathname === "/v1/offgrid/info") {
        sendJson(response, {
          app: "OffGrid Studio",
          workspace: "/tmp/offgrid",
          endpoint: "",
          model: "fake",
          agents: [],
          warnings: [],
          mode: "studio",
        });
        return;
      }
      if (url.pathname === "/v1/offgrid/session") {
        sendJson(response, { required: false, authenticated: true });
        return;
      }
      if (url.pathname === "/v1/offgrid/fleet") {
        sendJson(response, { enabled: false, peers: [] });
        return;
      }
      if (url.pathname.startsWith("/v1/")) {
        sendJson(response, {});
        return;
      }
      await serveStatic(url.pathname, response);
    } catch (error) {
      response.writeHead(500, { "Content-Type": "text/plain" });
      response.end(String(error));
    }
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  return {
    url: `http://127.0.0.1:${server.address().port}`,
    requests,
    progress,
    seedProgress(path, marks) {
      progress.set(path, marks || emptyMarks());
      progressUpdated.set(path, new Date().toISOString());
      progressRevision.set(path, revisionFor(path) + 1);
    },
    setProgressDelay(value) {
      progressDelayMs = value;
    },
    failNextProgress() {
      progressFailures += 1;
    },
    close() {
      return new Promise((resolve) => server.close(resolve));
    },
  };
}

async function startLiveStudioServer() {
  const root = await mkdtemp(join(tmpdir(), "offgrid-studio-live-"));
  const child = spawn(
    PYTHON,
    [join(ROOT, "tests", "studio_guides_live_server.py"), root],
    {
      cwd: ROOT,
      env: { ...process.env, PYTHONPATH: ROOT },
      stdio: ["pipe", "pipe", "pipe"],
      windowsHide: true,
    },
  );
  child.stdin.on("error", () => {});
  child.stdout.setEncoding("utf8");
  child.stderr.setEncoding("utf8");
  let stdout = "";
  let stderr = "";
  child.stderr.on("data", (chunk) => {
    stderr += chunk;
  });
  let ready;
  try {
    ready = await new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        reject(new Error(`Studio server did not start: ${stderr.trim()}`));
      }, 30000);
      const finish = (error, value) => {
        clearTimeout(timer);
        child.stdout.off("data", onData);
        child.off("exit", onExit);
        child.off("error", onError);
        if (error) reject(error);
        else resolve(value);
      };
      const onData = (chunk) => {
        stdout += chunk;
        const match = stdout.match(/^READY (.+)$/m);
        if (!match) return;
        try {
          finish(null, JSON.parse(match[1]));
        } catch (error) {
          finish(error);
        }
      };
      const onExit = (code) => {
        finish(new Error(`Studio server exited ${code}: ${stderr.trim()}`));
      };
      const onError = (error) => finish(error);
      child.stdout.on("data", onData);
      child.once("exit", onExit);
      child.once("error", onError);
    });
  } catch (error) {
    child.kill();
    await rm(root, { recursive: true, force: true });
    throw error;
  }
  return {
    url: ready.url,
    root,
    stderr: () => stderr.trim(),
    close: async () => {
      try {
        child.stdin.end();
      } catch {
        // The server has already stopped.
      }
      if (child.exitCode === null) {
        await Promise.race([
          new Promise((resolve) => child.once("exit", resolve)),
          new Promise((resolve) => setTimeout(resolve, 5000)),
        ]);
      }
      if (child.exitCode === null) child.kill();
      await rm(root, { recursive: true, force: true });
    },
  };
}

const browserPath = await findBrowser();
const browserMissing = !browserPath;
const webSocketMissing = typeof WebSocket !== "function";
if (process.env.CI && (browserMissing || webSocketMissing)) {
  throw new Error(
    "CI needs Chrome or Edge and Node with built-in WebSocket support"
  );
}
const skip = browserMissing
  ? "no Edge or Chrome installation found"
  : webSocketMissing
    ? "Node with built-in WebSocket support is required"
    : false;

const browserActions = (cdp) => ({
  click: (selector) =>
    evaluate(
      cdp,
      `document.querySelector(${JSON.stringify(selector)}).click(); true`,
    ),
  isVisible: (selector) =>
    evaluate(
      cdp,
      `(() => {
        const element = document.querySelector(${JSON.stringify(selector)});
        return Boolean(element && !element.hidden);
      })()`,
    ),
  text: (selector) =>
    evaluate(
      cdp,
      `document.querySelector(${JSON.stringify(selector)}).textContent`,
    ),
  setInput: (selector, value) =>
    evaluate(
      cdp,
      `(() => {
        const input = document.querySelector(${JSON.stringify(selector)});
        input.value = ${JSON.stringify(value)};
        input.dispatchEvent(new Event("input", { bubbles: true }));
        return true;
      })()`,
    ),
});

test(
  "Studio Guides saves marks when browser storage is off",
  { skip, timeout: BROWSER_TEST_TIMEOUT_MS },
  async () => {
    const studio = await startStudioServer();
    let browser = null;
    try {
      browser = await startBrowser(browserPath);
      const { cdp } = browser;
      const { click, isVisible, setInput } = browserActions(cdp);
      await cdp.send("Page.addScriptToEvaluateOnNewDocument", {
        source: `
          Object.defineProperty(Storage.prototype, "setItem", {
            value: function () { throw new Error("storage blocked"); },
            configurable: true,
          });
        `,
      });
      await cdp.send("Page.navigate", { url: studio.url });
      // offgrid.min.js is deferred, so wait for its click handlers first.
      await waitFor("the Studio page", () =>
        evaluate(
          cdp,
          'document.readyState === "complete" && Boolean(document.querySelector("#offgrid-guides-toggle"))',
        ),
      );
      await click("#offgrid-guides-toggle");
      await waitFor("the Guides form", () => isVisible("#offgrid-guides-form"));
      await setInput("#offgrid-guides-file", "roof-vent-tutorial.txt");
      await click("#offgrid-guides-build");
      await waitFor("the guide result", () => isVisible("#offgrid-guides-result"));
      const note = await evaluate(
        cdp,
        'document.querySelector(".offgrid-guides-storage-note").textContent',
      );
      assert.match(note, /Marks save in a small file beside the guide/);
      const boxes = await evaluate(
        cdp,
        `(() => {
          const all = [
            ...document.querySelectorAll(
              '#offgrid-guides-result input[data-guide-group]'
            ),
          ];
          return { count: all.length, disabled: all.every((box) => box.disabled) };
        })()`,
      );
      assert.ok(boxes.count > 0);
      assert.equal(boxes.disabled, false);
      const marked = await evaluate(
        cdp,
        `(() => {
          const box = document.querySelector(
            '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="0"]'
          );
          box.click();
          return box.checked;
        })()`,
      );
      assert.equal(marked, true);
      await waitFor("the saved mark without browser storage", () =>
        studio.requests.some(
          (item) =>
            item.path === "/v1/offgrid/guides/progress" &&
            item.body &&
            Array.isArray(item.body.marks.steps) &&
            item.body.marks.steps.includes(0),
        ),
      );
    } finally {
      try {
        if (browser) await browser.close();
      } finally {
        await studio.close();
      }
    }
  },
);

test(
  "Studio Guides merges marks saved by another tab",
  { skip, timeout: BROWSER_TEST_TIMEOUT_MS },
  async () => {
    const studio = await startStudioServer();
    let browser = null;
    try {
      browser = await startBrowser(browserPath);
      const { cdp } = browser;
      const { click, isVisible, setInput } = browserActions(cdp);

      await cdp.send("Page.navigate", { url: studio.url });
      // offgrid.min.js is deferred, so wait for its click handlers first.
      await waitFor("the Studio page", () =>
        evaluate(
          cdp,
          'document.readyState === "complete" && Boolean(document.querySelector("#offgrid-guides-toggle"))',
        ),
      );
      await click("#offgrid-guides-toggle");
      await waitFor("the Guides form", () => isVisible("#offgrid-guides-form"));
      await setInput("#offgrid-guides-file", "roof-vent-tutorial.txt");
      await click("#offgrid-guides-build");
      await waitFor("the built checklist", () => isVisible("#offgrid-guides-result"));

      studio.seedProgress(GUIDE.relative_path, { steps: [1] });
      await evaluate(
        cdp,
        `document.querySelector(
          '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="0"]'
        ).click(); true`,
      );
      await waitFor("the save to carry the empty base", () =>
        studio.requests.some(
          (item) =>
            item.path === "/v1/offgrid/guides/progress" &&
            item.body &&
            item.body.base_revision === 0 &&
            item.body.base_marks &&
            Array.isArray(item.body.base_marks.steps) &&
            item.body.base_marks.steps.length === 0 &&
            Array.isArray(item.body.marks.steps) &&
            item.body.marks.steps.includes(0),
        ),
      );
      await waitFor("the merged mark from the other tab", () =>
        evaluate(
          cdp,
          `document.querySelector(
            '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="1"]'
          ).checked`,
        ),
      );
      const note = await evaluate(
        cdp,
        'document.querySelector(".offgrid-guides-storage-note").textContent',
      );
      assert.match(note, /another tab were merged/);
    } finally {
      try {
        if (browser) await browser.close();
      } finally {
        await studio.close();
      }
    }
  },
);

test(
  "Studio Guides keeps a fast uncheck after a delayed save",
  { skip, timeout: BROWSER_TEST_TIMEOUT_MS },
  async () => {
    const studio = await startStudioServer();
    let browser = null;
    try {
      browser = await startBrowser(browserPath);
      const { cdp } = browser;
      const { click, isVisible, setInput } = browserActions(cdp);

      await cdp.send("Page.navigate", { url: studio.url });
      // offgrid.min.js is deferred, so wait for its click handlers first.
      await waitFor("the Studio page", () =>
        evaluate(
          cdp,
          'document.readyState === "complete" && Boolean(document.querySelector("#offgrid-guides-toggle"))',
        ),
      );
      await click("#offgrid-guides-toggle");
      await waitFor("the Guides form", () => isVisible("#offgrid-guides-form"));
      await setInput("#offgrid-guides-file", "roof-vent-tutorial.txt");
      await click("#offgrid-guides-build");
      await waitFor("the built checklist", () => isVisible("#offgrid-guides-result"));
      await waitFor("the build button to become ready", () =>
        evaluate(cdp, '!document.querySelector("#offgrid-guides-build").disabled'),
      );

      studio.seedProgress(GUIDE.relative_path, { steps: [1] });
      studio.setProgressDelay(2000);
      assert.equal(
        await evaluate(
          cdp,
          `(() => {
            const box = document.querySelector(
              '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="0"]'
            );
            box.click();
            return box.checked;
          })()`,
        ),
        true,
      );
      await waitFor("the first delayed progress request", () =>
        studio.requests.some(
          (item) =>
            item.path === "/v1/offgrid/guides/progress" &&
            item.body &&
            Array.isArray(item.body.marks.steps) &&
            item.body.marks.steps.includes(0),
        ),
      );
      const firstProgress = studio.requests.find(
        (item) =>
          item.path === "/v1/offgrid/guides/progress" &&
          item.body &&
          Array.isArray(item.body.marks.steps) &&
          item.body.marks.steps.includes(0),
      );
      assert.equal(
        firstProgress.completedAt,
        undefined,
        "the first save is still in flight",
      );

      assert.equal(
        await evaluate(
          cdp,
          `(() => {
            const box = document.querySelector(
              '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="0"]'
            );
            box.click();
            return box.checked;
          })()`,
        ),
        false,
      );

      await waitFor("the uncheck save after the first response", () =>
        studio.requests.some(
          (item) =>
            item.path === "/v1/offgrid/guides/progress" &&
            item.body &&
            Number(item.body.base_revision) >= 1 &&
            Array.isArray(item.body.base_marks.steps) &&
            item.body.base_marks.steps.includes(0) &&
            item.body.base_marks.steps.includes(1) &&
            Array.isArray(item.body.marks.steps) &&
            item.body.marks.steps.length === 1 &&
            item.body.marks.steps[0] === 1,
        ),
      );
      await waitFor("the final unchecked local mark", () => {
        const saved = studio.progress.get(GUIDE.relative_path);
        return Boolean(
          saved &&
            Array.isArray(saved.steps) &&
            saved.steps.length === 1 &&
            saved.steps[0] === 1
        );
      });
      await waitFor("the merged remote mark in the browser", () =>
        evaluate(
          cdp,
          `document.querySelector(
            '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="1"]'
          ).checked`,
        ),
      );
      const finalBoxes = await evaluate(
        cdp,
        `(() => ({
          local: document.querySelector(
            '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="0"]'
          ).checked,
          remote: document.querySelector(
            '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="1"]'
          ).checked,
        }))()`,
      );
      assert.equal(finalBoxes.local, false, "the quick uncheck stays unchecked");
      assert.equal(finalBoxes.remote, true, "the other tab's mark stays checked");
      const progressRequests = studio.requests.filter(
        (item) =>
          item.path === "/v1/offgrid/guides/progress" && item.body,
      );
      const secondProgress = progressRequests.find(
        (item) => Number(item.body.base_revision) >= 1,
      );
      assert.ok(secondProgress, "the second save uses the updated baseline");
      assert.ok(
        secondProgress.startedAt >= firstProgress.completedAt,
        "the second save starts after the first response",
      );
      assert.deepEqual(secondProgress.body.base_marks.steps, [0, 1]);
      assert.deepEqual(secondProgress.body.marks.steps, [1]);
    } finally {
      try {
        if (browser) await browser.close();
      } finally {
        await studio.close();
      }
    }
  },
);

test(
  "Studio Guides flushes the latest marks on page hide",
  { skip, timeout: BROWSER_TEST_TIMEOUT_MS },
  async () => {
    const studio = await startStudioServer();
    let browser = null;
    try {
      browser = await startBrowser(browserPath);
      const { cdp } = browser;
      const { click, isVisible, setInput } = browserActions(cdp);

      await cdp.send("Page.navigate", { url: studio.url });
      // offgrid.min.js is deferred, so wait for its click handlers first.
      await waitFor("the Studio page", () =>
        evaluate(
          cdp,
          'document.readyState === "complete" && Boolean(document.querySelector("#offgrid-guides-toggle"))',
        ),
      );
      await click("#offgrid-guides-toggle");
      await waitFor("the Guides form", () => isVisible("#offgrid-guides-form"));
      await setInput("#offgrid-guides-file", "roof-vent-tutorial.txt");
      await click("#offgrid-guides-build");
      await waitFor("the built checklist", () => isVisible("#offgrid-guides-result"));
      await waitFor("the build button to become ready", () =>
        evaluate(cdp, '!document.querySelector("#offgrid-guides-build").disabled'),
      );

      studio.setProgressDelay(400);
      await evaluate(
        cdp,
        `document.querySelector(
          '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="0"]'
        ).click(); true`,
      );
      await waitFor("the first delayed save", () =>
        studio.requests.some(
          (item) =>
            item.path === "/v1/offgrid/guides/progress" &&
            item.body &&
            Array.isArray(item.body.marks.steps) &&
            item.body.marks.steps.includes(0),
        ),
      );
      await evaluate(
        cdp,
        `document.querySelector(
          '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="1"]'
        ).click(); true`,
      );

      await evaluate(cdp, 'window.dispatchEvent(new Event("pagehide")); true');
      await waitFor("the latest marks to flush on page hide", () =>
        studio.requests.some(
          (item) =>
            item.path === "/v1/offgrid/guides/progress" &&
            item.body &&
            Array.isArray(item.body.marks.steps) &&
            item.body.marks.steps.includes(0) &&
            item.body.marks.steps.includes(1),
        ),
      );
      await waitFor("the final flushed marks", () => {
        const saved = studio.progress.get(GUIDE.relative_path);
        return Boolean(
          saved &&
            Array.isArray(saved.steps) &&
            saved.steps.includes(0) &&
            saved.steps.includes(1)
        );
      });
    } finally {
      try {
        if (browser) await browser.close();
      } finally {
        await studio.close();
      }
    }
  },
);

test(
  "Studio Guides keeps a fast uncheck when the page hides",
  { skip, timeout: BROWSER_TEST_TIMEOUT_MS },
  async () => {
    const studio = await startStudioServer();
    let browser = null;
    try {
      browser = await startBrowser(browserPath);
      const { cdp } = browser;
      const { click, isVisible, setInput } = browserActions(cdp);

      await cdp.send("Page.navigate", { url: studio.url });
      // offgrid.min.js is deferred, so wait for its click handlers first.
      await waitFor("the Studio page", () =>
        evaluate(
          cdp,
          'document.readyState === "complete" && Boolean(document.querySelector("#offgrid-guides-toggle"))',
        ),
      );
      await click("#offgrid-guides-toggle");
      await waitFor("the Guides form", () => isVisible("#offgrid-guides-form"));
      await setInput("#offgrid-guides-file", "roof-vent-tutorial.txt");
      await click("#offgrid-guides-build");
      await waitFor("the built checklist", () => isVisible("#offgrid-guides-result"));
      await waitFor("the build button to become ready", () =>
        evaluate(cdp, '!document.querySelector("#offgrid-guides-build").disabled'),
      );

      studio.setProgressDelay(2000);
      assert.equal(
        await evaluate(
          cdp,
          `(() => {
            const box = document.querySelector(
              '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="0"]'
            );
            box.click();
            return box.checked;
          })()`,
        ),
        true,
      );
      await waitFor("the first delayed progress request", () =>
        studio.requests.some(
          (item) =>
            item.path === "/v1/offgrid/guides/progress" &&
            item.body &&
            Array.isArray(item.body.marks.steps) &&
            item.body.marks.steps.includes(0),
        ),
      );
      const firstProgress = studio.requests.find(
        (item) =>
          item.path === "/v1/offgrid/guides/progress" &&
          item.body &&
          Array.isArray(item.body.marks.steps) &&
          item.body.marks.steps.includes(0),
      );
      assert.equal(
        firstProgress.completedAt,
        undefined,
        "the first save is still in flight",
      );
      assert.equal(
        await evaluate(
          cdp,
          `(() => {
            const box = document.querySelector(
              '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="0"]'
            );
            box.click();
            return box.checked;
          })()`,
        ),
        false,
      );
      await evaluate(cdp, 'window.dispatchEvent(new Event("pagehide")); true');
      await waitFor("the quick-uncheck flush", () =>
        studio.requests.some(
          (item) =>
            item.path === "/v1/offgrid/guides/progress" &&
            item.body &&
            Number(item.body.revision) >= 2 &&
            Array.isArray(item.body.base_marks.steps) &&
            item.body.base_marks.steps.includes(0) &&
            Array.isArray(item.body.marks.steps) &&
            item.body.marks.steps.length === 0,
        ),
      );
      const flushProgress = studio.requests.find(
        (item) =>
          item.path === "/v1/offgrid/guides/progress" &&
          item.body &&
          Number(item.body.revision) >= 2 &&
          Array.isArray(item.body.base_marks.steps) &&
          item.body.base_marks.steps.includes(0) &&
          Array.isArray(item.body.marks.steps) &&
          item.body.marks.steps.length === 0,
      );
      await waitFor("the first save response", () =>
        Boolean(firstProgress.completedAt),
      );
      assert.ok(
        flushProgress.startedAt < firstProgress.completedAt,
        "the flush starts while the first save is in flight",
      );
      await waitFor("the final unchecked marks after page hide", () => {
        const saved = studio.progress.get(GUIDE.relative_path);
        return Boolean(
          saved &&
            Array.isArray(saved.steps) &&
            saved.steps.length === 0
        );
      });
      assert.equal(
        await evaluate(
          cdp,
          `document.querySelector(
            '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="0"]'
          ).checked`,
        ),
        false,
      );
    } finally {
      try {
        if (browser) await browser.close();
      } finally {
        await studio.close();
      }
    }
  },
);

test(
  "Studio Guides sends a newer save after a failed save",
  { skip, timeout: BROWSER_TEST_TIMEOUT_MS },
  async () => {
    const studio = await startStudioServer();
    let browser = null;
    try {
      browser = await startBrowser(browserPath);
      const { cdp } = browser;
      const { click, isVisible, setInput } = browserActions(cdp);

      await cdp.send("Page.navigate", { url: studio.url });
      // offgrid.min.js is deferred, so wait for its click handlers first.
      await waitFor("the Studio page", () =>
        evaluate(
          cdp,
          'document.readyState === "complete" && Boolean(document.querySelector("#offgrid-guides-toggle"))',
        ),
      );
      await click("#offgrid-guides-toggle");
      await waitFor("the Guides form", () => isVisible("#offgrid-guides-form"));
      await setInput("#offgrid-guides-file", "roof-vent-tutorial.txt");
      await click("#offgrid-guides-build");
      await waitFor("the built checklist", () => isVisible("#offgrid-guides-result"));
      await waitFor("the build button to become ready", () =>
        evaluate(cdp, '!document.querySelector("#offgrid-guides-build").disabled'),
      );

      studio.setProgressDelay(1500);
      studio.failNextProgress();
      assert.equal(
        await evaluate(
          cdp,
          `(() => {
            const box = document.querySelector(
              '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="0"]'
            );
            box.click();
            return box.checked;
          })()`,
        ),
        true,
      );
      await waitFor("the first delayed progress request", () =>
        studio.requests.some(
          (item) =>
            item.path === "/v1/offgrid/guides/progress" &&
            item.body &&
            Array.isArray(item.body.marks.steps) &&
            item.body.marks.steps.includes(0),
        ),
      );
      const firstProgress = studio.requests.find(
        (item) =>
          item.path === "/v1/offgrid/guides/progress" &&
          item.body &&
          Array.isArray(item.body.marks.steps) &&
          item.body.marks.steps.includes(0),
      );
      assert.equal(
        firstProgress.completedAt,
        undefined,
        "the first save is still in flight",
      );
      assert.equal(
        await evaluate(
          cdp,
          `(() => {
            const box = document.querySelector(
              '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="1"]'
            );
            box.click();
            return box.checked;
          })()`,
        ),
        true,
      );
      await waitFor("the newer save after the failure", () =>
        studio.requests.some(
          (item) =>
            item.path === "/v1/offgrid/guides/progress" &&
            item.body &&
            Number(item.body.revision) === 2 &&
            Array.isArray(item.body.marks.steps) &&
            item.body.marks.steps.includes(1),
        ),
      );
      await waitFor("the newer marks to save", () => {
        const saved = studio.progress.get(GUIDE.relative_path);
        return Boolean(
          saved &&
            Array.isArray(saved.steps) &&
            saved.steps.includes(0) &&
            saved.steps.includes(1)
        );
      });
      assert.equal(firstProgress.status, 500);
      await waitFor("the newer marks in the browser", () =>
        evaluate(
          cdp,
          `document.querySelector(
            '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="1"]'
          ).checked`,
        ),
      );
    } finally {
      try {
        if (browser) await browser.close();
      } finally {
        await studio.close();
      }
    }
  },
);

test(
  "Studio Guides waits for a pending mark save before a rebuild",
  { skip, timeout: BROWSER_TEST_TIMEOUT_MS },
  async () => {
    const studio = await startStudioServer();
    let browser = null;
    try {
      browser = await startBrowser(browserPath);
      const { cdp } = browser;
      const { click, isVisible, setInput } = browserActions(cdp);

      await cdp.send("Page.navigate", { url: studio.url });
      // offgrid.min.js is deferred, so wait for its click handlers first.
      await waitFor("the Studio page", () =>
        evaluate(
          cdp,
          'document.readyState === "complete" && Boolean(document.querySelector("#offgrid-guides-toggle"))',
        ),
      );
      await click("#offgrid-guides-toggle");
      await waitFor("the Guides form", () => isVisible("#offgrid-guides-form"));
      await setInput("#offgrid-guides-file", "roof-vent-tutorial.txt");
      await click("#offgrid-guides-build");
      await waitFor("the built checklist", () => isVisible("#offgrid-guides-result"));
      await waitFor("the build button to become ready", () =>
        evaluate(cdp, '!document.querySelector("#offgrid-guides-build").disabled'),
      );

      studio.setProgressDelay(400);
      await evaluate(
        cdp,
        `(() => {
          const box = document.querySelector(
            '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="0"]'
          );
          box.click();
          return box.checked;
        })()`,
      );
      await waitFor("the delayed progress request", () =>
        studio.requests.some(
          (item) =>
            item.path === "/v1/offgrid/guides/progress" &&
            item.body &&
            Array.isArray(item.body.marks.steps) &&
            item.body.marks.steps.includes(0),
        ),
      );
      const progressRequest = studio.requests.find(
        (item) =>
          item.path === "/v1/offgrid/guides/progress" &&
          item.body &&
          Array.isArray(item.body.marks.steps) &&
          item.body.marks.steps.includes(0),
      );

      await click("#offgrid-guides-force");
      await click("#offgrid-guides-build");
      await waitFor("the forced rebuild request", () =>
        studio.requests.some(
          (item) =>
            item.path === "/v1/offgrid/guides" &&
            item.body &&
            item.body.force === true,
        ),
      );
      const rebuild = studio.requests.find(
        (item) =>
          item.path === "/v1/offgrid/guides" &&
          item.body &&
          item.body.force === true,
      );
      assert.ok(
        rebuild.startedAt >= progressRequest.completedAt,
        "the rebuild waited for the pending mark save",
      );
      await waitFor("the rebuilt checklist", () =>
        isVisible("#offgrid-guides-result"),
      );
      await new Promise((resolve) => setTimeout(resolve, 100));
      assert.equal(
        studio.progress.has(GUIDE.relative_path),
        false,
        "the rebuild clears marks after the pending save finishes",
      );
      assert.equal(
        await evaluate(
          cdp,
          `document.querySelector(
            '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="0"]'
          ).checked`,
        ),
        false,
        "the rebuilt checklist starts unchecked",
      );
    } finally {
      try {
        if (browser) await browser.close();
      } finally {
        await studio.close();
      }
    }
  },
);

test(
  "Studio Guides renders safety and unsafe sections and refuses a no-force rebuild",
  { skip, timeout: BROWSER_TEST_TIMEOUT_MS },
  async () => {
    const studio = await startStudioServer();
    let browser = null;
    try {
      browser = await startBrowser(browserPath);
      const { cdp } = browser;
      const { click, isVisible, text, setInput } = browserActions(cdp);

      await cdp.send("Page.navigate", { url: studio.url });
      // offgrid.min.js is deferred, so wait for its click handlers first.
      await waitFor("the Studio page", () =>
        evaluate(
          cdp,
          'document.readyState === "complete" && Boolean(document.querySelector("#offgrid-guides-toggle"))',
        ),
      );
      await click("#offgrid-guides-toggle");
      await waitFor("the Guides form", () => isVisible("#offgrid-guides-form"));
      await setInput("#offgrid-guides-file", "roof-vent-tutorial.txt");
      await click("#offgrid-guides-build");
      await waitFor("the built checklist", () => isVisible("#offgrid-guides-result"));

      const rendered = await evaluate(
        cdp,
        `(() => {
          const texts = (selector) => [
            ...document.querySelectorAll(selector),
          ].map((element) => element.textContent.trim());
          return {
            headings: texts("#offgrid-guides-result h4"),
            safety: texts(".offgrid-guides-checks li"),
            warnings: texts(".offgrid-guides-warnings li"),
            unsafe: texts(".offgrid-guides-unsafe-list li strong"),
            reasons: texts(".offgrid-guides-unsafe-list li span"),
            safetyBoxes: document.querySelectorAll(
              ".offgrid-guides-checks input[type=checkbox]"
            ).length,
            unsafeBoxes: document.querySelectorAll(
              ".offgrid-guides-unsafe-list input[type=checkbox]"
            ).length,
          };
        })()`,
      );
      assert.ok(rendered.headings.includes("Safety checks"));
      assert.ok(rendered.headings.includes("Warnings found"));
      assert.ok(rendered.headings.includes("Do not follow these"));
      assert.deepEqual(rendered.safety, GUIDE.start_checks);
      assert.deepEqual(rendered.warnings, GUIDE.warnings);
      assert.deepEqual(rendered.unsafe, [
        "Connect the generator to the house panel without a transfer switch.",
      ]);
      assert.match(rendered.reasons[0], /backfeed the grid/);
      assert.equal(rendered.safetyBoxes, GUIDE.start_checks.length);
      assert.equal(rendered.unsafeBoxes, 0);

      await waitFor("the build button to become ready", () =>
        evaluate(cdp, '!document.querySelector("#offgrid-guides-build").disabled'),
      );
      await click("#offgrid-guides-build");
      await waitFor("the no-force rebuild error", () =>
        isVisible("#offgrid-guides-error"),
      );
      assert.match(await text("#offgrid-guides-error"), /already exists/);
      assert.equal(
        await isVisible("#offgrid-guides-result"),
        false,
        "a refused rebuild clears the old checklist",
      );
      const posts = studio.requests.filter(
        (item) => item.path === "/v1/offgrid/guides" && item.body,
      );
      assert.equal(posts.length, 2);
      assert.equal(posts[1].body.force, false);
      assert.deepEqual(
        posts.map((item) => item.status),
        [200, 400],
        "the no-force rebuild is refused by the API",
      );
    } finally {
      try {
        if (browser) await browser.close();
      } finally {
        await studio.close();
      }
    }
  },
);

test(
  "Studio Guides builds, keeps marks across reload, and reopens a saved draft",
  { skip, timeout: BROWSER_TEST_TIMEOUT_MS },
  async () => {
    const studio = await startStudioServer();
    let browser = null;
    try {
      browser = await startBrowser(browserPath);
      const { cdp } = browser;
      const { click, isVisible, text, setInput } = browserActions(cdp);

      await cdp.send("Emulation.setDeviceMetricsOverride", {
        width: 390,
        height: 844,
        deviceScaleFactor: 1,
        mobile: true,
      });
      await cdp.send("Page.navigate", { url: studio.url });
      // offgrid.min.js is deferred, so wait for its click handlers first.
      await waitFor("the Studio page", () =>
        evaluate(
          cdp,
          'document.readyState === "complete" && Boolean(document.querySelector("#offgrid-guides-toggle"))',
        ),
      );
      await click("#offgrid-guides-toggle");
      await waitFor("the Guides form", () => isVisible("#offgrid-guides-form"));
      const styles = await evaluate(
        cdp,
        `(() => {
          const style = (selector) =>
            getComputedStyle(document.querySelector(selector));
          const panel = style("#offgrid-guides");
          const form = style("#offgrid-guides-form");
          const input = style("#offgrid-guides-file");
          const button = style("#offgrid-guides-build");
          const error = style("#offgrid-guides-error");
          return {
            overflow: panel.overflowY,
            paddingRight: panel.paddingRight,
            formDisplay: form.display,
            formGap: form.gap,
            inputPadding: input.padding,
            inputBorder: input.borderTopColor,
            buttonBackground: button.backgroundColor,
            buttonSize: button.fontSize,
            errorColor: error.color,
          };
        })()`,
      );
      assert.deepEqual(styles, {
        overflow: "auto",
        paddingRight: "2px",
        formDisplay: "grid",
        formGap: "6px",
        inputPadding: "5px 7px",
        inputBorder: "rgb(63, 63, 70)",
        buttonBackground: "rgb(39, 39, 42)",
        buttonSize: "11px",
        errorColor: "rgb(252, 165, 165)",
      });
      await setInput("#offgrid-guides-file", "roof-vent-tutorial.txt");
      await click("#offgrid-guides-build");
      await waitFor("the built checklist", () => isVisible("#offgrid-guides-result"));
      assert.match(await text("#offgrid-guides-result"), /Roof Vent Tutorial/);
      assert.match(await text("#offgrid-guides-result"), /Install the vent fan/);
      const stepList = await evaluate(
        cdp,
        `(() => {
          const style = getComputedStyle(
            document.querySelector("#offgrid-guides .offgrid-guides-steps")
          );
          return {
            listStyleType: style.listStyleType,
            listStylePosition: style.listStylePosition,
            paddingLeft: style.paddingLeft,
          };
        })()`,
      );
      assert.deepEqual(stepList, {
        listStyleType: "decimal",
        listStylePosition: "outside",
        paddingLeft: "22px",
      });
      await waitFor("the saved draft button", () =>
        evaluate(cdp, 'Boolean(document.querySelector("[data-guide-open]"))'),
      );
      assert.match(
        await text("#offgrid-guides-saved"),
        /Choose a draft to open it/,
      );
      const savedStyles = await evaluate(
        cdp,
        `(() => {
          const style = (selector) =>
            getComputedStyle(document.querySelector(selector));
          const resume = style(".offgrid-guides-resume");
          const open = style(".offgrid-guides-open");
          return {
            resumeBackground: resume.backgroundColor,
            resumeBorder: resume.borderTopColor,
            resumeSize: resume.fontSize,
            openBackground: open.backgroundColor,
            openBorder: open.borderTopColor,
            openDisplay: open.display,
            openPadding: open.padding,
          };
        })()`,
      );
      assert.deepEqual(savedStyles, {
        resumeBackground: "rgb(31, 33, 39)",
        resumeBorder: "rgb(82, 82, 91)",
        resumeSize: "10px",
        openBackground: "rgb(24, 24, 27)",
        openBorder: "rgb(63, 63, 70)",
        openDisplay: "flex",
        openPadding: "4px 6px",
      });

      const longRow = await evaluate(
        cdp,
        `(() => {
          const panel = document.querySelector("#offgrid-guides");
          const saved = document.querySelector("#offgrid-guides-saved");
          const button = document.querySelector(
            '[data-guide-open=${JSON.stringify(LONG_PATH)}]'
          );
          const title = button.querySelector("strong");
          const path = button.querySelector("span");
          const panelRect = panel.getBoundingClientRect();
          const buttonRect = button.getBoundingClientRect();
          const titleRect = title.getBoundingClientRect();
          const pathRect = path.getBoundingClientRect();
          const inside = (rect) =>
            rect.left >= buttonRect.left &&
            rect.right <= buttonRect.right &&
            rect.top >= buttonRect.top &&
            rect.bottom <= buttonRect.bottom;
          return {
            title: title.textContent,
            path: path.textContent,
            panelRight: panelRect.right,
            viewportWidth: document.documentElement.clientWidth,
            buttonLeft: buttonRect.left,
            buttonRight: buttonRect.right,
            buttonWidth: buttonRect.width,
            savedScrollWidth: saved.scrollWidth,
            savedClientWidth: saved.clientWidth,
            titleScrollWidth: title.scrollWidth,
            titleClientWidth: title.clientWidth,
            pathScrollWidth: path.scrollWidth,
            pathClientWidth: path.clientWidth,
            titleInside: inside(titleRect),
            pathInside: inside(pathRect),
          };
        })()`,
      );
      assert.equal(longRow.title, LONG_TITLE, "the long title renders in full");
      assert.equal(longRow.path, LONG_PATH, "the long path renders in full");
      assert.ok(longRow.buttonWidth > 0, "the long saved row has a width");
      assert.ok(
        longRow.buttonLeft >= 0 && longRow.buttonRight <= longRow.panelRight,
        "the long saved row stays inside the panel",
      );
      assert.ok(
        longRow.buttonRight <= longRow.viewportWidth,
        "the long saved row stays inside the 390 px viewport",
      );
      assert.ok(
        longRow.savedScrollWidth <= longRow.savedClientWidth + 1,
        "the long saved row does not overflow sideways",
      );
      assert.ok(
        longRow.titleScrollWidth <= longRow.titleClientWidth + 1,
        "the long title wraps instead of clipping",
      );
      assert.ok(
        longRow.pathScrollWidth <= longRow.pathClientWidth + 1,
        "the long path wraps instead of clipping",
      );
      assert.equal(longRow.titleInside, true, "the long title stays in the row");
      assert.equal(longRow.pathInside, true, "the long path stays in the row");

      const marked = await evaluate(
        cdp,
        `(() => {
          const box = document.querySelector(
            '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="0"]'
          );
          box.click();
          return box.checked;
        })()`,
      );
      assert.equal(marked, true);
      assert.match(
        await text("#offgrid-guides-result"),
        /Marks save in a small file beside the guide/,
      );
      await waitFor("the step mark saved to the hub", () =>
        studio.requests.some(
          (item) =>
            item.path === "/v1/offgrid/guides/progress" &&
            item.body &&
            item.body.path === GUIDE.relative_path &&
            Array.isArray(item.body.marks.steps) &&
            item.body.marks.steps.includes(0),
        ),
      );
      await evaluate(cdp, "window.localStorage.clear(); true");

      await click("#offgrid-guides-toggle");
      await click("#offgrid-guides-toggle");
      await waitFor("the reopened Guides panel", () =>
        isVisible("#offgrid-guides-form"),
      );
      assert.equal(
        await evaluate(
          cdp,
          `document.querySelector(
            '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="0"]'
          ).checked`,
        ),
        true,
        "the step mark survives closing and reopening the panel",
      );

      await cdp.send("Page.navigate", { url: studio.url });
      await waitFor("the reloaded Studio page", () =>
        evaluate(
          cdp,
          'document.readyState === "complete" && Boolean(document.querySelector("#offgrid-guides-toggle"))',
        ),
      );
      await click("#offgrid-guides-toggle");
      await waitFor("the reloaded saved draft", () =>
        evaluate(
          cdp,
          `Boolean(document.querySelector(
            '[data-guide-open="${GUIDE.relative_path}"]'
          ))`,
        ),
      );
      assert.match(await text("#offgrid-guides-saved"), /Roof Vent Tutorial/);
      await click(`[data-guide-open="${GUIDE.relative_path}"]`);
      await waitFor("the reopened checklist", () =>
        isVisible("#offgrid-guides-result"),
      );
      assert.match(await text("#offgrid-guides-result"), /Roof Vent Tutorial/);
      await waitFor("the reopened checklist in view", () =>
        evaluate(
          cdp,
          `(() => {
            const panel = document.querySelector("#offgrid-guides");
            const result = document.querySelector("#offgrid-guides-result");
            const panelRect = panel.getBoundingClientRect();
            const resultRect = result.getBoundingClientRect();
            return (
              panel.scrollTop > 0 &&
              resultRect.bottom > panelRect.top &&
              resultRect.top < panelRect.bottom
            );
          })()`,
        ),
      );
      assert.equal(
        await evaluate(
          cdp,
          `document.querySelector(
            '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="0"]'
          ).checked`,
        ),
        true,
        "the step mark survives a reload and reopen",
      );

      await click(`[data-guide-open="${CLI_PATH}"]`);
      await waitFor("the portable CLI checklist", () =>
        evaluate(
          cdp,
          `Boolean(document.querySelector(
            '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="0"]'
          ))`,
        ),
      );
      assert.match(await text("#offgrid-guides-result"), /CLI Solar Guide/);
      assert.equal(
        await evaluate(
          cdp,
          `document.querySelectorAll(
            '#offgrid-guides-result input[type="checkbox"]'
          ).length`,
        ),
        1,
        "a saved Markdown guide opens as an interactive checklist",
      );
      const cliMarked = await evaluate(
        cdp,
        `(() => {
          const box = document.querySelector(
            '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="0"]'
          );
          box.click();
          return box.checked;
        })()`,
      );
      assert.equal(cliMarked, true);
      await waitFor("the CLI mark saved beside the guide", () =>
        studio.requests.some(
          (item) =>
            item.path === "/v1/offgrid/guides/progress" &&
            item.body &&
            item.body.path === CLI_PATH &&
            Array.isArray(item.body.marks.steps) &&
            item.body.marks.steps.includes(0),
        ),
      );
      assert.ok(
        studio.requests.some(
          (item) =>
            item.path === "/v1/offgrid/guides/content" &&
            item.query === GUIDE.relative_path,
        ),
        "the saved draft was opened through the content endpoint",
      );

      await click(`[data-guide-open="${BROKEN_PATH}"]`);
      await waitFor("the open error", () => isVisible("#offgrid-guides-error"));
      assert.match(await text("#offgrid-guides-error"), /could not open/);
      assert.equal(
        await isVisible("#offgrid-guides-result"),
        false,
        "a failed open clears the old content",
      );

      await click("#offgrid-guides-toggle");
      await click("#offgrid-guides-toggle");
      await waitFor("the cleared open error", () =>
        evaluate(cdp, 'document.querySelector("#offgrid-guides-error").hidden'),
      );

      await setInput("#offgrid-guides-file", "roof-vent-tutorial.txt");
      await click("#offgrid-guides-build");
      await waitFor("the force error", () => isVisible("#offgrid-guides-error"));
      assert.match(await text("#offgrid-guides-error"), /already exists/);
      assert.equal(
        await isVisible("#offgrid-guides-result"),
        false,
        "a failed build clears the old checklist",
      );
    } finally {
      try {
        if (browser) await browser.close();
      } finally {
        await studio.close();
      }
    }
  },
);

test(
  "Studio Guides real server keeps a mark after browser storage is cleared",
  { skip, timeout: BROWSER_TEST_TIMEOUT_MS },
  async () => {
    const studio = await startLiveStudioServer();
    let browser = null;
    try {
      browser = await startBrowser(browserPath);
      const { cdp } = browser;
      const { click, isVisible, text, setInput } = browserActions(cdp);

      await cdp.send("Page.navigate", { url: studio.url });
      await waitFor("the real Studio page", () =>
        evaluate(
          cdp,
          'document.readyState === "complete" && Boolean(document.querySelector("#offgrid-guides-toggle"))',
        ),
      );
      await click("#offgrid-guides-toggle");
      await waitFor("the real Guides form", () =>
        isVisible("#offgrid-guides-form"),
      );
      const listResponse = await fetch(
        new URL("/v1/offgrid/guides", studio.url),
        { signal: AbortSignal.timeout(10000) },
      );
      assert.equal(
        listResponse.status,
        200,
        `the live server guide list failed: ${studio.stderr()}`,
      );
      await setInput("#offgrid-guides-file", "roof-vent-tutorial.txt");
      await click("#offgrid-guides-build");
      try {
        await waitFor(
          "the real built checklist",
          () => isVisible("#offgrid-guides-result"),
          60000,
        );
      } catch (error) {
        const message = await evaluate(
          cdp,
          'document.querySelector("#offgrid-guides-error").textContent',
        );
        throw new Error(
          `${error.message}: ${message} server=${studio.stderr()}`,
        );
      }
      assert.match(await text("#offgrid-guides-result"), /Roof Vent Tutorial/);

      const marked = await evaluate(
        cdp,
        `(() => {
          const box = document.querySelector(
            '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="0"]'
          );
          box.click();
          return box.checked;
        })()`,
      );
      assert.equal(marked, true);

      const sidecarPath = join(
        studio.root,
        ".offgrid",
        "guides",
        "roof-vent-tutorial.progress.json",
      );
      let sidecar = null;
      await waitFor("the real progress sidecar", async () => {
        try {
          sidecar = JSON.parse(await readFile(sidecarPath, "utf8"));
        } catch {
          return false;
        }
        return Boolean(
          sidecar &&
            Array.isArray(sidecar.marks && sidecar.marks.steps) &&
            sidecar.marks.steps.includes(0)
        );
      });

      const contentResponse = await fetch(
        new URL(
          "/v1/offgrid/guides/content?path=" +
            encodeURIComponent(GUIDE.relative_path),
          studio.url,
        ),
      );
      assert.equal(contentResponse.status, 200);
      const opened = await contentResponse.json();
      assert.match(sidecar.sha256, /^[0-9a-f]{64}$/);
      assert.equal(
        sidecar.sha256,
        opened.sha256,
        "the sidecar stores the guide fingerprint",
      );
      assert.equal(opened.progress.marks.steps.includes(0), true);

      await evaluate(
        cdp,
        "localStorage.clear(); sessionStorage.clear(); true",
      );
      // Browser storage may keep the last-opened guide path. The marks are not
      // stored there: the sidecar above is the source, and the reload below
      // must bring the mark back after storage is cleared.
      const cached = await evaluate(
        cdp,
        "JSON.stringify({ local: { ...localStorage }, session: { ...sessionStorage } })",
      );
      assert.doesNotMatch(
        cached,
        /"(?:steps|checks|warnings|parts|tools)"\s*:\s*\[[^\]]*\b0\b/,
        "guide marks are not cached in browser storage",
      );
      await cdp.send("Page.navigate", {
        url: studio.url + "?after-storage-clear=1",
      });
      await waitFor("the reloaded real Studio page", () =>
        evaluate(
          cdp,
          `location.search === "?after-storage-clear=1" &&
            document.readyState === "complete" &&
            Boolean(document.querySelector("#offgrid-guides-toggle"))`,
        ),
      );
      await click("#offgrid-guides-toggle");
      try {
        await waitFor("the saved guide after storage clear", () =>
          evaluate(
            cdp,
            `Boolean(document.querySelector(
              '[data-guide-open="${GUIDE.relative_path}"]'
            ))`,
          ),
        );
      } catch (error) {
        const state = await evaluate(
          cdp,
          `({
            status: document.querySelector("#offgrid-guides-status").textContent,
            saved: document.querySelector("#offgrid-guides-saved").textContent,
            error: document.querySelector("#offgrid-guides-error").textContent,
            url: location.href,
            storage: localStorage.length + sessionStorage.length,
          })`,
        );
        throw new Error(`${error.message}: ${JSON.stringify(state)}`);
      }
      await click(`[data-guide-open="${GUIDE.relative_path}"]`);
      await waitFor("the reopened real checklist", () =>
        isVisible("#offgrid-guides-result"),
      );
      assert.match(await text("#offgrid-guides-result"), /Roof Vent Tutorial/);
      assert.equal(
        await evaluate(
          cdp,
          `document.querySelector(
            '#offgrid-guides-result input[data-guide-group="steps"][data-guide-index="0"]'
          ).checked`,
        ),
        true,
        "the sidecar mark returns after browser storage is cleared",
      );

      const afterReload = JSON.parse(await readFile(sidecarPath, "utf8"));
      assert.equal(afterReload.marks.steps.includes(0), true);
      assert.equal(afterReload.sha256, sidecar.sha256);
    } finally {
      try {
        if (browser) await browser.close();
      } finally {
        await studio.close();
      }
    }
  },
);
