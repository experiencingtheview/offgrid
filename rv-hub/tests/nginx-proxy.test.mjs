import assert from "node:assert/strict";
import { execFile, spawn } from "node:child_process";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { createServer as createHttpServer } from "node:http";
import { request as httpsRequest } from "node:https";
import { createServer as createNetServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { findBrowser, startBrowser } from "./browser-cdp.mjs";
import { unlockAndToggleShore } from "./proxy-browser-flow.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));
const README_PATH = join(HERE, "..", "README.md");
const SERVER_PATH = join(HERE, "..", "server.mjs");
const AUTH_TOKEN = "nginx-proxy-token";
const PUBLIC_HOST = "hub.example.test";
const PROXY_PORT = 8443;
const HUB_PORT = 8787;
const PUBLIC_ORIGIN = `https://${PUBLIC_HOST}:${PROXY_PORT}`;
const PUBLIC_HOST_HEADER = `${PUBLIC_HOST}:${PROXY_PORT}`;
const CERT_PATH = "/etc/ssl/certs/hub.example.test.pem";
const KEY_PATH = "/etc/ssl/private/hub.example.test.key";
const SPOOFED_CLIENT = "198.51.100.20";

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function run(command, args) {
  return new Promise((resolve, reject) => {
    execFile(command, args, { windowsHide: true }, (error, stdout, stderr) => {
      if (error) {
        error.stderr = stderr;
        reject(error);
      } else {
        resolve(stdout);
      }
    });
  });
}

async function canListen(port) {
  const server = createNetServer();
  try {
    await new Promise((resolve, reject) => {
      server.once("error", reject);
      server.listen(port, "127.0.0.1", () => {
        server.off("error", reject);
        resolve();
      });
    });
    return true;
  } catch {
    return false;
  } finally {
    if (server.listening) {
      await new Promise((resolve) => server.close(resolve));
    }
  }
}

async function findNginx() {
  const configured = process.env.RV_HUB_NGINX;
  if (configured) {
    try {
      await run(configured, ["-v"]);
      return configured;
    } catch {
      return null;
    }
  }
  for (const candidate of ["nginx", "/usr/sbin/nginx"]) {
    try {
      await run(candidate, ["-v"]);
      return candidate;
    } catch {
      // Try the next common nginx path.
    }
  }
  return null;
}

async function makeCertificate(dir) {
  const certPath = join(dir, "hub.example.test.pem");
  const keyPath = join(dir, "hub.example.test.key");
  await run("openssl", [
    "req",
    "-x509",
    "-newkey",
    "rsa:2048",
    "-sha256",
    "-nodes",
    "-days",
    "1",
    "-keyout",
    keyPath,
    "-out",
    certPath,
    "-subj",
    `/CN=${PUBLIC_HOST}`,
    "-addext",
    `subjectAltName=DNS:${PUBLIC_HOST},DNS:localhost,IP:127.0.0.1`,
  ]);
  return { certPath, keyPath };
}

async function documentedServerBlock() {
  const readme = (await readFile(README_PATH, "utf8")).replace(/\r\n/g, "\n");
  const match = readme.match(/```nginx\n(server \{[\s\S]*?\n\})\n```/);
  assert.ok(match, "README must contain an nginx server block");
  const block = match[1];
  assert.ok(block.includes(`ssl_certificate     ${CERT_PATH};`), "README cert path");
  assert.ok(
    block.includes(`ssl_certificate_key ${KEY_PATH};`),
    "README key path",
  );
  return block;
}

function nginxPath(path) {
  return path.replaceAll("\\", "/");
}

function nginxConfig(block, certificate) {
  const certPath = nginxPath(certificate.certPath);
  const keyPath = nginxPath(certificate.keyPath);
  const server = block.replace(CERT_PATH, certPath).replace(KEY_PATH, keyPath);
  const namedHostServer = `server {
    listen 127.0.0.1:${PROXY_PORT} ssl;
    server_name other.example.test;
    ssl_certificate ${certPath};
    ssl_certificate_key ${keyPath};
    return 418;
}`;
  return `daemon off;
worker_processes 1;
error_log logs/error.log info;
pid logs/nginx.pid;
events {
    worker_connections 64;
}
http {
    access_log logs/access.log;
${namedHostServer}
${server}
}
`;
}

function startNginx(binary, prefix, configPath) {
  const output = { text: "" };
  const child = spawn(
    binary,
    ["-p", `${nginxPath(prefix)}/`, "-c", nginxPath(configPath)],
    {
      cwd: prefix,
      stdio: ["ignore", "pipe", "pipe"],
      windowsHide: true,
      detached: process.platform !== "win32",
    },
  );
  child.stdout.on("data", (chunk) => {
    output.text += chunk.toString();
  });
  child.stderr.on("data", (chunk) => {
    output.text += chunk.toString();
  });
  child.once("error", (error) => {
    child.spawnError = error;
  });
  return { child, output };
}

async function waitForExit(child, timeoutMs) {
  if (child.exitCode !== null) return true;
  return Promise.race([
    new Promise((resolve) => child.once("exit", () => resolve(true))),
    delay(timeoutMs).then(() => false),
  ]);
}

async function stopProcess(child) {
  if (!child || child.exitCode !== null) return;
  if (!child.pid) return;
  if (process.platform === "win32") {
    await run("taskkill", ["/PID", String(child.pid), "/T", "/F"]).catch(() => {});
  } else {
    try {
      process.kill(-child.pid, "SIGTERM");
    } catch {
      child.kill("SIGTERM");
    }
  }
  if (await waitForExit(child, 3000)) return;
  if (process.platform === "win32") {
    await run("taskkill", ["/PID", String(child.pid), "/T", "/F"]).catch(() => {});
  } else {
    try {
      process.kill(-child.pid, "SIGKILL");
    } catch {
      child.kill("SIGKILL");
    }
  }
  if (!(await waitForExit(child, 1000))) {
    throw new Error(`process ${child.pid} did not exit`);
  }
}

function proxyRequest(
  { path, method = "GET", headers = {}, body = null } = {},
) {
  return new Promise((resolve, reject) => {
    const req = httpsRequest(
      {
        hostname: "127.0.0.1",
        port: PROXY_PORT,
        path,
        method,
        headers: {
          host: PUBLIC_HOST_HEADER,
          ...headers,
        },
        rejectUnauthorized: false,
        servername: PUBLIC_HOST,
      },
      (res) => {
        let responseBody = "";
        res.setEncoding("utf8");
        res.on("data", (chunk) => {
          responseBody += chunk;
        });
        res.on("end", () => resolve({ status: res.statusCode, body: responseBody }));
      },
    );
    req.on("error", reject);
    req.end(body);
  });
}

async function waitForNginx(output, child) {
  const deadline = Date.now() + 15000;
  while (Date.now() < deadline) {
    if (child.exitCode !== null) {
      throw new Error(`nginx exited before listening:\n${output.text}`);
    }
    if (child.spawnError) throw child.spawnError;
    try {
      const response = await proxyRequest({ path: "/" });
      if (response.status === 200) return;
    } catch {
      // The listener or upstream is still starting.
    }
    await delay(100);
  }
  throw new Error(`timed out waiting for nginx:\n${output.text}`);
}

async function waitForHub(child, output) {
  const deadline = Date.now() + 10000;
  while (Date.now() < deadline) {
    if (child.exitCode !== null) {
      throw new Error(`hub exited before listening:\n${output.text}`);
    }
    if (child.spawnError) throw child.spawnError;
    if (/RV Hub listening/.test(output.text)) return;
    await delay(50);
  }
  throw new Error(`timed out waiting for the hub:\n${output.text}`);
}

async function startEcho() {
  const server = createHttpServer((req, res) => {
    res.writeHead(200, { "content-type": "application/json" });
    res.end(
      JSON.stringify({
        method: req.method,
        url: req.url,
        httpVersion: req.httpVersion,
        headers: req.headers,
      }),
    );
  });
  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(HUB_PORT, "127.0.0.1", () => {
      server.off("error", reject);
      resolve();
    });
  });
  return server;
}

async function stopEcho(server) {
  if (!server) return;
  server.closeAllConnections?.();
  await new Promise((resolve) => server.close(resolve));
}

const browserPath = await findBrowser();
const nginxBinary = await findNginx();
const nginxRequired = Boolean(process.env.RV_HUB_NGINX);
const opensslAvailable = await run("openssl", ["version"]).then(
  () => true,
  () => false,
);
const ciRequired = process.env.CI === "true";
const skip = ciRequired
  ? false
  : !browserPath
    ? "no Edge or Chrome installation found"
    : !nginxBinary && !nginxRequired
      ? "nginx was not found; set RV_HUB_NGINX"
      : typeof WebSocket !== "function"
        ? "Node with built-in WebSocket support is required"
        : !opensslAvailable
          ? "openssl is required to create the local test certificate"
          : false;

test(
  "documented nginx server block proxies the browser unlock and shore action",
  { skip, timeout: 90000 },
  async () => {
    assert.ok(browserPath, "no supported browser was found");
    assert.equal(typeof WebSocket, "function", "Node WebSocket support is required");
    assert.ok(opensslAvailable, "openssl is required to create the test certificate");
    assert.ok(
      nginxBinary,
      `RV_HUB_NGINX is not a runnable nginx: ${process.env.RV_HUB_NGINX}`,
    );
    assert.equal(
      await canListen(PROXY_PORT),
      true,
      `port ${PROXY_PORT} must be free`,
    );
    assert.equal(
      await canListen(HUB_PORT),
      true,
      `port ${HUB_PORT} must be free`,
    );
    const dir = await mkdtemp(join(tmpdir(), "rv-hub-nginx-proxy-"));
    const prefix = join(dir, "nginx");
    const configPath = join(prefix, "nginx.conf");
    let echo = null;
    let hub = null;
    let nginx = null;
    let browser = null;
    let failure = null;
    try {
      await mkdir(join(prefix, "logs"), { recursive: true });
      await mkdir(join(prefix, "temp"), { recursive: true });
      for (const name of [
        "client_body_temp",
        "proxy_temp",
        "fastcgi_temp",
        "uwsgi_temp",
        "scgi_temp",
      ]) {
        await mkdir(join(prefix, "temp", name), { recursive: true });
      }
      const certificate = await makeCertificate(dir);
      const block = await documentedServerBlock();
      await writeFile(
        configPath,
        nginxConfig(block, certificate),
        "utf8",
      );

      echo = await startEcho();
      nginx = startNginx(nginxBinary, prefix, configPath);
      await waitForNginx(nginx.output, nginx.child);

      const forwarded = await proxyRequest({
        path: "/probe",
        headers: {
          "X-Forwarded-For": "203.0.113.9",
          "X-Forwarded-Proto": "http",
        },
      });
      assert.equal(forwarded.status, 200);
      const seen = JSON.parse(forwarded.body);
      assert.equal(seen.method, "GET");
      assert.equal(seen.url, "/probe");
      assert.equal(seen.httpVersion, "1.1", "nginx must use HTTP/1.1 upstream");
      assert.equal(
        seen.headers.host,
        PUBLIC_HOST_HEADER,
        "nginx must preserve the public Host and port",
      );
      assert.equal(
        seen.headers["x-forwarded-for"],
        "127.0.0.1",
        "nginx must overwrite X-Forwarded-For with the client address",
      );
      assert.equal(
        seen.headers["x-forwarded-proto"],
        "https",
        "nginx must forward the TLS scheme",
      );

      await stopEcho(echo);
      echo = null;

      const output = { text: "" };
      const env = {
        ...process.env,
        RV_HUB_HOST: "127.0.0.1",
        RV_HUB_PORT: String(HUB_PORT),
        RV_HUB_DATA: dir,
        RV_HUB_TOKEN: AUTH_TOKEN,
        RV_HUB_PUBLIC_ORIGIN: PUBLIC_ORIGIN,
        RV_HUB_TRUST_PROXY: "1",
      };
      delete env.RV_HUB_PIN;
      delete env.RV_HUB_ADAPTER_URL;
      delete env.RV_HUB_ADAPTER_MODULE;
      hub = spawn(process.execPath, [SERVER_PATH], {
        env,
        stdio: ["ignore", "pipe", "pipe"],
        windowsHide: true,
      });
      hub.stdout.on("data", (chunk) => {
        output.text += chunk.toString();
      });
      hub.stderr.on("data", (chunk) => {
        output.text += chunk.toString();
      });
      hub.once("error", (error) => {
        hub.spawnError = error;
      });
      await waitForHub(hub, output);

      browser = await startBrowser(browserPath, {
        ignoreCertificateErrors: true,
        args: [
          "--no-proxy-server",
          `--host-resolver-rules=MAP ${PUBLIC_HOST} 127.0.0.1`,
        ],
      });
      await unlockAndToggleShore(browser, {
        publicOrigin: PUBLIC_ORIGIN,
        publicHost: PUBLIC_HOST_HEADER,
        token: AUTH_TOKEN,
      });

      const state = await proxyRequest({
        path: "/api/state",
        headers: { "x-rv-hub-token": AUTH_TOKEN },
      });
      assert.equal(state.status, 200);
      assert.equal(JSON.parse(state.body).power.shoreConnected, true);

      const wrongOrigin = await proxyRequest({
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

      const namedHost = await proxyRequest({
        path: "/api/state",
        headers: {
          host: "other.example.test",
          "x-rv-hub-token": AUTH_TOKEN,
        },
      });
      assert.equal(
        namedHost.status,
        418,
        "the default test server must handle its own name",
      );

      for (let attempt = 0; attempt < 5; attempt += 1) {
        const denied = await proxyRequest({
          path: "/api/state",
          headers: {
            "x-forwarded-for": SPOOFED_CLIENT,
            "x-rv-hub-token": "wrong-token",
          },
        });
        assert.equal(denied.status, 401, `failed auth attempt ${attempt + 1}`);
      }
      const locked = await proxyRequest({
        path: "/api/state",
        headers: {
          "x-forwarded-for": "198.51.100.21",
          "x-rv-hub-token": "wrong-token",
        },
      });
      assert.equal(
        locked.status,
        429,
        "a spoofed X-Forwarded-For must not choose a new throttle bucket",
      );
      assert.match(output.text, /RV Hub listening/);

      console.log("nginx proxy headers:", {
        host: seen.headers.host,
        forwardedFor: seen.headers["x-forwarded-for"],
        forwardedProto: seen.headers["x-forwarded-proto"],
        httpVersion: seen.httpVersion,
      });
      console.log("nginx browser unlock and shore action passed");
    } catch (error) {
      failure = error;
      if (nginx?.output.text) {
        console.error(`nginx output:\n${nginx.output.text}`);
      }
      throw error;
    } finally {
      let cleanupError = null;
      try {
        if (browser) await browser.close();
      } catch (error) {
        cleanupError = error;
      }
      try {
        await stopEcho(echo);
      } catch (error) {
        cleanupError ??= error;
      }
      try {
        await stopProcess(hub);
      } catch (error) {
        cleanupError ??= error;
      }
      try {
        await stopProcess(nginx?.child);
      } catch (error) {
        cleanupError ??= error;
      }
      try {
        // Windows can hold a handle on the nginx temp files just after exit.
        await rm(dir, {
          recursive: true,
          force: true,
          maxRetries: 5,
          retryDelay: 200,
        });
      } catch (error) {
        cleanupError ??= error;
      }
      if (cleanupError) {
        if (!failure) throw cleanupError;
        console.error("nginx proxy cleanup failed:", cleanupError);
      }
    }
  },
);
