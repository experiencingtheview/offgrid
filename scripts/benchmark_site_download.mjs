#!/usr/bin/env node
// Benchmark the portable ZIP's SHA-256 download route without a network.
//
// The route is the real `site-worker.js` GET handler.  The only mocked pieces
// are the static-asset binding and the request URL, so the measured work is
// the route's manifest/provenance reads, ZIP read and SHA-256 verification.
//
// The default CPU budget is the Workers Free limit (10 ms per invocation).
// Two milliseconds are reserved as a safety margin, so the worst batch
// average at or above 8 ms fails: 7.85 ms is inside the hard budget but has
// lost the reserve.
//
// Usage:
//   node scripts/benchmark_site_download.mjs
//   node scripts/benchmark_site_download.mjs --json
//   node scripts/benchmark_site_download.mjs --archive public/offgrid-portable-<digest>.zip
//
// By default the archive is a deterministic 5,410,130-byte fixture, so the
// command works in a clean checkout.  `--archive` must name the release ZIP
// recorded by public/SHA256SUMS.  The archive size and digest are recorded in
// every result.

import { readFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import { loadWorker } from "./site_worker_harness.mjs";
import { fileURLToPath } from "node:url";
import path from "node:path";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const DEFAULT_CPU_BUDGET_MS = 10;
const DEFAULT_SAFETY_MARGIN_MS = 2;
const DEFAULT_SAMPLES = 7;
const DEFAULT_BATCH = 1;
const DEFAULT_ARCHIVE_BYTES = 5_410_130;
const WARMUP_SAMPLES = 2;
const ARTIFACT_NAME = "offgrid-portable.zip";
const DIGEST_ASSET = "/SHA256SUMS";
const DEPLOYMENT_ASSET = "/deployment.json";

function usage() {
  return `usage: node scripts/benchmark_site_download.mjs [options]

Options:
  --archive PATH          release ZIP to hash; must match public/SHA256SUMS
  --cpu-budget-ms N       Workers CPU budget in milliseconds (default: ${DEFAULT_CPU_BUDGET_MS})
  --safety-margin-ms N    reserve that must remain unused (default: ${DEFAULT_SAFETY_MARGIN_MS})
  --samples N             samples to take (default: ${DEFAULT_SAMPLES})
  --batch N               requests per sample; the maximum average is the gate (default: ${DEFAULT_BATCH})
  --json                  print the machine-readable result
  --help                  show this help

Exit status is 0 only when the upper-bound CPU is strictly below
cpu-budget-ms - safety-margin-ms.`;
}

function fail(message) {
  throw new Error(message);
}

function parseNumber(value, name, { allowZero = false } = {}) {
  const number = Number(value);
  if (
    !Number.isFinite(number) ||
    number < 0 ||
    (!allowZero && number === 0)
  ) {
    fail(`${name} must be a positive number, got ${JSON.stringify(value)}`);
  }
  return number;
}

function parseArgs(argv) {
  const options = {
    archive: "",
    cpuBudgetMs: DEFAULT_CPU_BUDGET_MS,
    safetyMarginMs: DEFAULT_SAFETY_MARGIN_MS,
    samples: DEFAULT_SAMPLES,
    batch: DEFAULT_BATCH,
    json: false,
  };
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    const next = () => {
      index += 1;
      if (index >= argv.length) {
        fail(`${arg} requires a value`);
      }
      return argv[index];
    };
    switch (arg) {
      case "--archive":
        options.archive = next();
        break;
      case "--cpu-budget-ms":
        options.cpuBudgetMs = parseNumber(next(), arg);
        break;
      case "--safety-margin-ms":
        options.safetyMarginMs = parseNumber(next(), arg, {
          allowZero: true,
        });
        break;
      case "--samples":
        options.samples = parseNumber(next(), arg);
        if (!Number.isInteger(options.samples)) {
          fail(`${arg} must be an integer`);
        }
        break;
      case "--batch":
        options.batch = parseNumber(next(), arg);
        if (!Number.isInteger(options.batch)) {
          fail(`${arg} must be an integer`);
        }
        break;
      case "--json":
        options.json = true;
        break;
      case "--help":
        console.log(usage());
        process.exit(0);
        break;
      default:
        fail(`unknown argument: ${arg}`);
    }
  }
  if (options.safetyMarginMs >= options.cpuBudgetMs) {
    fail("the safety margin must be smaller than the CPU budget");
  }
  return options;
}

async function publishedDigest() {
  const checksums = await readFile(
    path.join(ROOT, "public", "SHA256SUMS"),
    "utf8",
  );
  const entries = checksums
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => line.split(/\s+/));
  const matches = entries.filter(
    (parts) => parts.length === 2 && parts[1] === ARTIFACT_NAME,
  );
  if (matches.length !== 1) {
    fail("public/SHA256SUMS must name exactly one offgrid-portable.zip");
  }
  const digest = matches[0][0];
  if (!/^[0-9a-f]{64}$/.test(digest)) {
    fail("public/SHA256SUMS has an invalid SHA-256");
  }
  return digest;
}

async function loadArchive(archivePath) {
  if (archivePath) {
    const resolved = path.resolve(archivePath);
    const bytes = new Uint8Array(await readFile(resolved));
    const digest = createHash("sha256").update(bytes).digest("hex");
    const expected = await publishedDigest();
    if (digest !== expected) {
      fail(`${resolved} does not match public/SHA256SUMS`);
    }
    return { bytes, digest, source: resolved };
  }

  // A deterministic fixture keeps the benchmark runnable in a clean checkout
  // and keeps the archive size stable.  The pattern is not all zeros so the
  // hash is representative of a normal archive.
  const bytes = new Uint8Array(DEFAULT_ARCHIVE_BYTES);
  for (let index = 0; index < bytes.length; index += 1) {
    bytes[index] = (index * 31 + 17) & 0xff;
  }
  const digest = createHash("sha256").update(bytes).digest("hex");
  return {
    bytes,
    digest,
    source: `synthetic ${DEFAULT_ARCHIVE_BYTES}-byte fixture`,
  };
}

function deploymentRecord(digest, bytes) {
  return {
    schema: "offgrid.site-deployment/1",
    commit: "a".repeat(40),
    artifact_sha256: digest,
    artifact_size: bytes.byteLength,
    artifact_etag: digest.slice(0, 32),
    deploy_id: "benchmark",
    deployed_at: "2026-12-08T00:00:00Z",
  };
}

function makeEnv(record, digest, bytes, pageHtml) {
  const artifactName = `offgrid-portable-${digest}.zip`;
  const artifactPath = `/${artifactName}`;
  return {
    ASSETS: {
      async fetch(request) {
        const pathname = new URL(request.url).pathname;
        if (pathname === DEPLOYMENT_ASSET) {
          return new Response(JSON.stringify(record));
        }
        if (pathname === DIGEST_ASSET) {
          return new Response(`${digest}  ${ARTIFACT_NAME}\n`);
        }
        if (pathname === artifactPath) {
          const headers = {
            "content-length": String(bytes.byteLength),
            etag: `"${digest.slice(0, 32)}"`,
            "content-type": "application/zip",
          };
          return new Response(request.method === "HEAD" ? null : bytes, {
            headers,
          });
        }
        if (pathname === "/") {
          return new Response(pageHtml);
        }
        return new Response("missing", { status: 404 });
      },
    },
  };
}

function median(values) {
  const ordered = [...values].sort((left, right) => left - right);
  const middle = Math.floor(ordered.length / 2);
  return ordered.length % 2 === 0
    ? (ordered[middle - 1] + ordered[middle]) / 2
    : ordered[middle];
}

function cpuMilliseconds(start) {
  const usage = process.cpuUsage(start);
  return (usage.user + usage.system) / 1000;
}

function formatMs(value) {
  return Number(value).toFixed(value < 1 ? 3 : 2);
}

async function measure(worker, env, artifactName) {
  const response = await worker.fetch(
    new Request(`https://benchmark.invalid/${artifactName}`, {
      method: "GET",
      headers: { accept: "application/zip" },
    }),
    env,
  );
  if (response.status !== 200) {
    fail(`benchmark request returned HTTP ${response.status}`);
  }
  const contentLength = response.headers.get("content-length");
  if (Number(contentLength) !== env.expectedBytes) {
    fail(
      `benchmark response advertises ${contentLength} bytes, ` +
        `expected ${env.expectedBytes}`,
    );
  }
  // The route has already hashed the body before constructing this response.
  // Cancel the stream instead of copying 5 MB into the benchmark process; the
  // copy would add GC noise that is not part of the Worker's CPU charge.
  await response.body?.cancel();
}

async function run(options) {
  const pageHtml = await readFile(path.join(ROOT, "index.html"), "utf8");
  const worker = await loadWorker(pageHtml);
  const archive = await loadArchive(options.archive);
  const record = deploymentRecord(archive.digest, archive.bytes);
  const env = makeEnv(record, archive.digest, archive.bytes, pageHtml);
  env.expectedBytes = archive.bytes.byteLength;
  const artifactName = `offgrid-portable-${archive.digest}.zip`;
  const maxCpuMs = options.cpuBudgetMs - options.safetyMarginMs;

  for (let index = 0; index < WARMUP_SAMPLES; index += 1) {
    await measure(worker, env, artifactName);
  }

  const samples = [];
  for (let index = 0; index < options.samples; index += 1) {
    const started = process.cpuUsage();
    const wallStarted = performance.now();
    for (let request = 0; request < options.batch; request += 1) {
      await measure(worker, env, artifactName);
    }
    samples.push({
      cpuMs: cpuMilliseconds(started) / options.batch,
      wallMs: (performance.now() - wallStarted) / options.batch,
    });
  }

  const cpuSamples = samples.map((sample) => sample.cpuMs);
  const wallSamples = samples.map((sample) => sample.wallMs);
  // A Workers CPU limit applies to each invocation.  Use the worst batch
  // average as the gate so a fast median cannot hide a request that lost the
  // reserve; batching also averages OS timer granularity and GC spikes.
  const measuredCpuMs = Math.max(...cpuSamples);
  const medianCpuMs = median(cpuSamples);
  const measuredWallMs = median(wallSamples);
  const ok = measuredCpuMs < maxCpuMs;
  return {
    ok,
    route: `GET /offgrid-portable-<sha256>.zip`,
    archive_source: archive.source,
    archive_bytes: archive.bytes.byteLength,
    archive_sha256: archive.digest,
    measured_cpu_ms: measuredCpuMs,
    median_cpu_ms: medianCpuMs,
    measured_wall_ms: measuredWallMs,
    cpu_budget_ms: options.cpuBudgetMs,
    safety_margin_ms: options.safetyMarginMs,
    max_cpu_ms: maxCpuMs,
    headroom_ms: maxCpuMs - measuredCpuMs,
    samples: options.samples,
    batch_size: options.batch,
    warmup_samples: WARMUP_SAMPLES,
    samples_cpu_ms: cpuSamples,
    samples_wall_ms: wallSamples,
    message: ok
      ? "CPU safety margin retained"
      : `CPU safety margin lost: upper bound ${formatMs(measuredCpuMs)} ms ` +
        `is not below ${formatMs(maxCpuMs)} ms ` +
        `(${formatMs(options.cpuBudgetMs)} ms budget - ` +
        `${formatMs(options.safetyMarginMs)} ms reserve)`,
  };
}

function printHuman(result) {
  console.log(`route:   ${result.route}`);
  console.log(`archive: ${result.archive_bytes} bytes (${result.archive_source})`);
  console.log(
    `CPU:     upper bound ${formatMs(result.measured_cpu_ms)} ms ` +
      `(median ${formatMs(result.median_cpu_ms)}; ` +
      `min ${formatMs(Math.min(...result.samples_cpu_ms))}, ` +
      `max ${formatMs(Math.max(...result.samples_cpu_ms))}; ` +
      `${result.samples} samples x ${result.batch_size} requests)`,
  );
  console.log(
    `budget:  ${formatMs(result.cpu_budget_ms)} ms - ` +
      `${formatMs(result.safety_margin_ms)} ms reserve = ` +
      `${formatMs(result.max_cpu_ms)} ms ceiling`,
  );
  console.log(`result:  ${result.ok ? "PASS" : "FAIL"}`);
  console.log(`         ${result.message}`);
}

async function main() {
  const options = parseArgs(process.argv.slice(2));
  const result = await run(options);
  if (options.json) {
    console.log(JSON.stringify(result, null, 2));
  } else {
    printHuman(result);
  }
  if (!result.ok) {
    process.exitCode = 1;
  }
}

main().catch((error) => {
  console.error(`benchmark failed: ${error.message}`);
  process.exitCode = 1;
});
