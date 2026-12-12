#!/usr/bin/env node
// Run the portable-download CPU benchmark against the digest-named release ZIP.
//
// public/SHA256SUMS names the release bytes. This helper passes that ZIP to
// the benchmark with --archive, writes the JSON result, prints the archive size
// and measured CPU, and exits with the benchmark status.

import { spawnSync } from "node:child_process";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const BENCHMARK = path.join(ROOT, "scripts", "benchmark_site_download.mjs");
const ARTIFACT_NAME = "offgrid-portable.zip";
const DEFAULT_OUTPUT = "build/portable-download-benchmark.json";
const DEFAULT_SAMPLES = 15;
const DEFAULT_CPU_BUDGET_MS = 10;
const DEFAULT_SAFETY_MARGIN_MS = 2;

function usage() {
  return `usage: node scripts/benchmark_release_download.mjs [options]

Options:
  --output PATH        write the benchmark JSON here (default: ${DEFAULT_OUTPUT})
  --samples N          request samples to take (default: ${DEFAULT_SAMPLES})
  --cpu-budget-ms N    Workers CPU budget (default: ${DEFAULT_CPU_BUDGET_MS})
  --safety-margin-ms N reserve that must remain unused (default: ${DEFAULT_SAFETY_MARGIN_MS})
  --help               show this help

The helper reads public/SHA256SUMS, passes the named ZIP to
benchmark_site_download.mjs with --archive, and exits with that result.`;
}

function parsePositiveInteger(value, name) {
  const number = Number(value);
  if (!Number.isInteger(number) || number <= 0) {
    throw new Error(`${name} must be a positive integer, got ${JSON.stringify(value)}`);
  }
  return number;
}

function parseNumber(value, name, { allowZero = false } = {}) {
  const number = Number(value);
  if (
    !Number.isFinite(number) ||
    number < 0 ||
    (!allowZero && number === 0)
  ) {
    throw new Error(`${name} must be a positive number, got ${JSON.stringify(value)}`);
  }
  return number;
}

function parseArgs(argv) {
  const options = {
    output: DEFAULT_OUTPUT,
    samples: DEFAULT_SAMPLES,
    cpuBudgetMs: DEFAULT_CPU_BUDGET_MS,
    safetyMarginMs: DEFAULT_SAFETY_MARGIN_MS,
  };
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    const next = () => {
      index += 1;
      if (index >= argv.length) {
        throw new Error(`${arg} requires a value`);
      }
      return argv[index];
    };
    switch (arg) {
      case "--output":
        options.output = next();
        break;
      case "--samples":
        options.samples = parsePositiveInteger(next(), arg);
        break;
      case "--cpu-budget-ms":
        options.cpuBudgetMs = parseNumber(next(), arg);
        break;
      case "--safety-margin-ms":
        options.safetyMarginMs = parseNumber(next(), arg, { allowZero: true });
        break;
      case "--help":
        console.log(usage());
        process.exit(0);
        break;
      default:
        throw new Error(`unknown argument: ${arg}`);
    }
  }
  if (options.safetyMarginMs >= options.cpuBudgetMs) {
    throw new Error("the safety margin must be smaller than the CPU budget");
  }
  return options;
}

async function publishedDigest() {
  const contents = await readFile(
    path.join(ROOT, "public", "SHA256SUMS"),
    "utf8",
  );
  const entries = contents
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => line.split(/\s+/));
  const matches = entries.filter(
    (parts) => parts.length === 2 && parts[1] === ARTIFACT_NAME,
  );
  if (matches.length !== 1) {
    throw new Error("public/SHA256SUMS must name exactly one offgrid-portable.zip");
  }
  const digest = matches[0][0];
  if (!/^[0-9a-f]{64}$/.test(digest)) {
    throw new Error("public/SHA256SUMS has an invalid SHA-256");
  }
  return digest;
}

async function main() {
  const options = parseArgs(process.argv.slice(2));
  const digest = await publishedDigest();
  const archive = path.join(
    ROOT,
    "public",
    `offgrid-portable-${digest}.zip`,
  );
  const output = path.resolve(process.cwd(), options.output);
  await mkdir(path.dirname(output), { recursive: true });

  const completed = spawnSync(
    process.execPath,
    [
      BENCHMARK,
      "--archive",
      archive,
      "--cpu-budget-ms",
      String(options.cpuBudgetMs),
      "--safety-margin-ms",
      String(options.safetyMarginMs),
      "--samples",
      String(options.samples),
      "--json",
    ],
    { cwd: ROOT, encoding: "utf8" },
  );

  const stdout = completed.stdout || "";
  await writeFile(output, stdout, "utf8");
  if (completed.stderr) {
    process.stderr.write(completed.stderr);
  }
  if (completed.error) {
    throw completed.error;
  }

  let result;
  try {
    result = JSON.parse(stdout);
  } catch (error) {
    throw new Error(`benchmark did not write valid JSON: ${error.message}`);
  }
  if (result.archive_sha256 !== digest) {
    throw new Error("benchmark result does not name the published digest");
  }

  console.log(`archive: ${archive}`);
  console.log(`archive_bytes: ${result.archive_bytes}`);
  console.log(`measured_cpu_ms: ${result.measured_cpu_ms}`);
  console.log(`result: ${result.ok ? "PASS" : "FAIL"}`);
  console.log(`evidence: ${output}`);
  process.exitCode = completed.status === 0 ? 0 : 1;
}

main().catch((error) => {
  console.error(`release benchmark failed: ${error.message}`);
  process.exitCode = 1;
});
