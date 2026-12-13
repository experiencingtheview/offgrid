// Read-only hub configuration check. It does not open a port, scan the
// network, read telemetry, or change settings. Run it from rv-hub/:
//   node security-check.mjs
//   node security-check.mjs --json
//
// This is a short first-pass check, not a security certification.

import { stat } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import {
  isAllowedBindHost,
  normalizeAuthCredential,
  parsePublicOrigin,
} from "./js/config-policy.js";

const HERE = dirname(fileURLToPath(import.meta.url));

const SEVERITY_ORDER = { critical: 0, high: 1, warning: 2, info: 3 };
const WEAK_SEQUENCES = [
  "01234567890123456789",
  "12345678901234567890",
  "abcdefghijklmnopqrstuvwxyz",
  "qwertyuiop",
  "asdfghjkl",
];

function finding(list, severity, code, message, fix) {
  list.push({ severity, code, message, fix });
}

function isLoopback(host) {
  return isAllowedBindHost(String(host || "").replace(/^\[|\]$/g, ""));
}

function looksWeak(secret) {
  const value = String(secret || "");
  const lower = value.toLowerCase();
  return (
    value.length > 0 &&
    (/^(.{1,2})\1+$/.test(value) ||
      WEAK_SEQUENCES.some(
        (sequence) => value.length >= 4 && sequence.includes(lower),
      ) ||
      ["password", "letmein", "changeme", "qwerty", "admin"].some((word) =>
        lower.includes(word),
      ))
  );
}

async function checkPrivateFile(list, path, label) {
  if (process.platform === "win32") return;
  try {
    const info = await stat(path);
    if ((info.mode & 0o077) !== 0) {
      finding(
        list,
        "warning",
        `${label}-permissions`,
        `${path} is readable by other local users.`,
        `Run: chmod 600 ${path}`,
      );
    }
  } catch (error) {
    if (error.code !== "ENOENT") {
      finding(
        list,
        "info",
        `${label}-unreadable`,
        `Could not check ${path}: ${error.message}`,
      );
    }
  }
}

export async function auditConfig(
  env = process.env,
  { dataDir = null, checkFiles = true } = {},
) {
  const findings = [];
  const checks = [];
  const rawToken = env.RV_HUB_TOKEN;
  const rawPin = env.RV_HUB_PIN;
  const rawOrigin = env.RV_HUB_PUBLIC_ORIGIN;
  const host = String(env.RV_HUB_HOST || "127.0.0.1");
  const adapterUrl = String(env.RV_HUB_ADAPTER_URL ?? "").trim();
  let credential = null;

  try {
    credential = normalizeAuthCredential({
      authToken: rawToken === undefined ? null : rawToken,
      authPin: rawPin === undefined ? null : rawPin,
    });
  } catch (error) {
    const message = String(error.message || error);
    const both = message.includes("configure only one");
    finding(
      findings,
      both ? "critical" : "high",
      both ? "auth-both" : "auth-invalid",
      `The hub refuses this access configuration: ${message}.`,
      "Set exactly one long RV_HUB_TOKEN, or one 4-12 digit PIN.",
    );
  }

  if (credential !== null) {
    checks.push("one access credential");
    const isToken = rawToken !== undefined && String(credential) === String(rawToken);
    if (isToken && credential.length < 24) {
      finding(
        findings,
        "warning",
        "auth-short-token",
        `The token is short (${credential.length} characters).`,
        "Use at least 24 random characters.",
      );
    }
    if (!isToken && credential.length < 6) {
      finding(
        findings,
        "warning",
        "auth-short-pin",
        "A 4-5 digit PIN is easy to guess.",
        "Use 6 or more digits, or a long token.",
      );
    }
    if (looksWeak(credential)) {
      finding(
        findings,
        "warning",
        "auth-weak",
        "The access credential is easy to guess (a repeated character, sequence or common word).",
        "Use a long random token from a password manager or a strong random PIN.",
      );
    }
  } else if (rawToken === undefined && rawPin === undefined) {
    finding(
      findings,
      "warning",
      "auth-none",
      "No token or PIN is set. Any local process that reaches the port can send commands.",
      "Set a long, random RV_HUB_TOKEN before you expose the hub beyond this computer.",
    );
  }

  if (isAllowedBindHost(host)) {
    checks.push("loopback bind");
  } else {
    finding(
      findings,
      "critical",
      "bind-non-loopback",
      `RV_HUB_HOST is ${host}, which is not an allowed loopback name. The demo has no TLS.`,
      "Bind to 127.0.0.1 and put a TLS reverse proxy in front before LAN use.",
    );
  }

  let allowedOrigin = null;
  try {
    allowedOrigin = parsePublicOrigin(rawOrigin === undefined ? null : rawOrigin);
  } catch (error) {
    finding(
      findings,
      "high",
      "public-origin-invalid",
      `The hub refuses RV_HUB_PUBLIC_ORIGIN: ${error.message}.`,
      "Use one exact origin such as https://hub.example.com:8443, with no path.",
    );
  }
  if (allowedOrigin) {
    if (credential === null) {
      finding(
        findings,
        "critical",
        "public-no-auth",
        "A public origin is set with no valid token or PIN.",
        "Set a credential before publishing the origin.",
      );
    }
    if (allowedOrigin.protocol !== "https:") {
      finding(
        findings,
        "high",
        "public-origin-http",
        "The public origin is not HTTPS. Access credentials and commands would travel in clear text.",
        "Terminate TLS at a reviewed reverse proxy and use an https:// origin.",
      );
    } else {
      checks.push("HTTPS public origin");
    }
  }

  if (adapterUrl) {
    try {
      const parsed = new URL(adapterUrl);
      if (!["http:", "https:"].includes(parsed.protocol)) {
        finding(
          findings,
          "high",
          "adapter-url-scheme",
          `The adapter URL uses ${parsed.protocol}, not HTTP or HTTPS.`,
          "Point RV_HUB_ADAPTER_URL at the local controller's HTTP(S) endpoint.",
        );
      } else if (parsed.protocol === "http:" && !isLoopback(parsed.hostname)) {
        finding(
          findings,
          "high",
          "adapter-http",
          "The adapter URL is plain HTTP on a non-loopback host. Telemetry and commands are not encrypted.",
          "Use HTTPS, or keep the adapter on loopback or a trusted local link.",
        );
      } else {
        checks.push("adapter transport");
      }
    } catch {
      finding(
        findings,
        "high",
        "adapter-url-invalid",
        `RV_HUB_ADAPTER_URL is not a valid URL: ${adapterUrl}`,
        "Check the URL, including http:// or https://.",
      );
    }
  }

  if (env.RV_HUB_TRUST_PROXY === "1") {
    finding(
      findings,
      "info",
      "trust-proxy",
      "RV_HUB_TRUST_PROXY is on. The hub believes the first X-Forwarded-For value.",
      "Enable this only when a trusted reverse proxy overwrites that header.",
    );
  }

  if (checkFiles) {
    const directory =
      dataDir || (env.RV_HUB_DATA ? resolve(env.RV_HUB_DATA) : resolve(HERE, "data"));
    await checkPrivateFile(findings, resolve(directory, "state.json"), "state");
    await checkPrivateFile(findings, resolve(directory, "history.json"), "history");
  }

  findings.sort(
    (left, right) => SEVERITY_ORDER[left.severity] - SEVERITY_ORDER[right.severity],
  );
  const summary = { critical: 0, high: 0, warning: 0, info: 0 };
  for (const item of findings) summary[item.severity] += 1;
  return { findings, summary, checks, platform: process.platform };
}

function printReport(report) {
  console.log("RV Hub security check (read-only)");
  console.log("  This checks configuration and local file permissions only.");
  console.log("  It does not test the network, a reverse proxy, or the adapter.");
  console.log("");
  if (report.checks.length) {
    console.log("  good: " + report.checks.join(", "));
  }
  if (!report.findings.length) {
    console.log("  no findings");
  } else {
    for (const item of report.findings) {
      console.log(`  ${item.severity.toUpperCase()}  ${item.code}`);
      console.log(`    ${item.message}`);
      console.log(`    fix: ${item.fix}`);
    }
  }
  const { critical, high, warning, info } = report.summary;
  console.log("");
  console.log(
    `  ${critical} critical, ${high} high, ${warning} warning, ${info} info`,
  );
  if (critical || high) {
    console.log("  Fix the critical and high items before you expose the hub.");
  }
}

async function main() {
  const report = await auditConfig();
  if (process.argv.includes("--json")) {
    console.log(JSON.stringify(report, null, 2));
  } else {
    printReport(report);
  }
  process.exitCode = report.summary.critical || report.summary.high ? 2 : 0;
}

if (
  process.argv[1] &&
  import.meta.url === pathToFileURL(resolve(process.argv[1])).href
) {
  await main();
}
