import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { auditConfig } from "../security-check.mjs";

const SCRIPT = fileURLToPath(new URL("../security-check.mjs", import.meta.url));

const base = {
  RV_HUB_HOST: "127.0.0.1",
  RV_HUB_TOKEN: "Q7m2Vn8pL4xR9tY6cK3sW1dF",
};

test("a loopback hub with one long credential has no high findings", async () => {
  const report = await auditConfig(base, { checkFiles: false });
  assert.equal(report.summary.critical, 0);
  assert.equal(report.summary.high, 0);
  assert.ok(report.checks.includes("loopback bind"));
  assert.ok(report.checks.includes("one access credential"));
});

test("no credential is a warning", async () => {
  const report = await auditConfig(
    { RV_HUB_HOST: "127.0.0.1" },
    { checkFiles: false },
  );
  assert.equal(report.summary.critical, 0);
  assert.equal(report.summary.warning, 1);
  assert.equal(report.findings[0].code, "auth-none");
});

test("token and PIN together is critical", async () => {
  const report = await auditConfig(
    { ...base, RV_HUB_PIN: "123456" },
    { checkFiles: false },
  );
  assert.equal(report.summary.critical, 1);
  assert.equal(report.findings[0].code, "auth-both");
});

test("invalid startup configurations are not called clean", async () => {
  const emptyToken = await auditConfig(
    { RV_HUB_HOST: "127.0.0.1", RV_HUB_TOKEN: "", RV_HUB_PIN: "123456" },
    { checkFiles: false },
  );
  assert.ok(emptyToken.findings.some((item) => item.code === "auth-both"));
  assert.equal(emptyToken.summary.critical, 1);

  const originPath = await auditConfig(
    { ...base, RV_HUB_PUBLIC_ORIGIN: "https://hub.test/path" },
    { checkFiles: false },
  );
  assert.ok(
    originPath.findings.some((item) => item.code === "public-origin-invalid"),
  );
  assert.equal(originPath.summary.high, 1);

  const upperHost = await auditConfig(
    { ...base, RV_HUB_HOST: "LOCALHOST" },
    { checkFiles: false },
  );
  assert.ok(
    upperHost.findings.some((item) => item.code === "bind-non-loopback"),
  );
  assert.equal(upperHost.summary.critical, 1);
});

test("repeated and sequential credentials are warnings", async () => {
  const weakToken = await auditConfig(
    { RV_HUB_HOST: "127.0.0.1", RV_HUB_TOKEN: "a".repeat(32) },
    { checkFiles: false },
  );
  assert.ok(weakToken.findings.some((item) => item.code === "auth-weak"));

  const weakPin = await auditConfig(
    { RV_HUB_HOST: "127.0.0.1", RV_HUB_PIN: "123456" },
    { checkFiles: false },
  );
  assert.ok(weakPin.findings.some((item) => item.code === "auth-weak"));
});

test("a short token and a short PIN are warnings", async () => {
  const shortToken = await auditConfig(
    { RV_HUB_HOST: "127.0.0.1", RV_HUB_TOKEN: "short" },
    { checkFiles: false },
  );
  assert.ok(shortToken.findings.some((item) => item.code === "auth-short-token"));

  const shortPin = await auditConfig(
    { RV_HUB_HOST: "127.0.0.1", RV_HUB_PIN: "1234" },
    { checkFiles: false },
  );
  assert.ok(shortPin.findings.some((item) => item.code === "auth-short-pin"));
});

test("a public origin without auth is critical and plain HTTP is high", async () => {
  const noAuth = await auditConfig(
    {
      RV_HUB_HOST: "127.0.0.1",
      RV_HUB_PUBLIC_ORIGIN: "http://hub.example.com",
    },
    { checkFiles: false },
  );
  const codes = noAuth.findings.map((item) => item.code);
  assert.ok(codes.includes("public-no-auth"));
  assert.ok(codes.includes("public-origin-http"));
  assert.equal(noAuth.summary.critical, 1);
  assert.equal(noAuth.summary.high, 1);
});

test("non-loopback bind and remote plain-HTTP adapter are refused by policy", async () => {
  const report = await auditConfig(
    {
      ...base,
      RV_HUB_HOST: "0.0.0.0",
      RV_HUB_ADAPTER_URL: "http://192.168.1.20/telemetry",
    },
    { checkFiles: false },
  );
  const codes = report.findings.map((item) => item.code);
  assert.ok(codes.includes("bind-non-loopback"));
  assert.ok(codes.includes("adapter-http"));
  assert.equal(report.summary.critical, 1);
  assert.equal(report.summary.high, 1);
});

test("a malformed public origin is rejected", async () => {
  const report = await auditConfig(
    { ...base, RV_HUB_PUBLIC_ORIGIN: "not a url" },
    { checkFiles: false },
  );
  assert.ok(
    report.findings.some((item) => item.code === "public-origin-invalid"),
  );
});

test("the command-line check exits 2 on critical findings", () => {
  const result = spawnSync(process.execPath, [SCRIPT, "--json"], {
    encoding: "utf8",
    env: (() => {
      const env = { ...process.env };
      delete env.RV_HUB_TOKEN;
      delete env.RV_HUB_PIN;
      env.RV_HUB_HOST = "0.0.0.0";
      env.RV_HUB_PUBLIC_ORIGIN = "http://hub.test";
      return env;
    })(),
  });
  assert.equal(result.status, 2, result.stderr);
  const report = JSON.parse(result.stdout);
  assert.ok(report.summary.critical >= 1);
  assert.ok(report.summary.high >= 1);
});
