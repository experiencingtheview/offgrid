import { readFile } from "node:fs/promises";
import { loadWorker as loadWorkerWithPage } from "../scripts/site_worker_harness.mjs";

function check(condition, message) {
  if (!condition) {
    throw new Error(message);
  }
}

const pageHtml = await readFile(
  new URL("../index.html", import.meta.url),
  "utf8",
);
const RELEASE_DIGEST_TOKEN = "__OFFGRID_RELEASE_DIGEST__";
const RELEASE_DOWNLOAD_TOKEN = "__OFFGRID_RELEASE_DOWNLOAD__";

check(
  pageHtml.split(RELEASE_DIGEST_TOKEN).length === 2,
  "index.html has exactly one digest token",
);
check(
  pageHtml.split(RELEASE_DOWNLOAD_TOKEN).length === 4,
  "index.html has exactly three download tokens",
);

const loadWorker = (page = pageHtml) => loadWorkerWithPage(page);
const worker = await loadWorker();

async function sha256Hex(data) {
  const result = await globalThis.crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(result), (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
}

const artifactBytes = new Uint8Array([1, 2, 3]);
const secondBytes = new Uint8Array([4, 5, 6]);
const digest = await sha256Hex(artifactBytes);
const second = await sha256Hex(secondBytes);
const artifactName = `offgrid-portable-${digest}.zip`;
const secondName = `offgrid-portable-${second}.zip`;
const corruptBytes = new Uint8Array(artifactBytes);
corruptBytes[corruptBytes.length - 1] ^= 0xff;

const record = (overrides = {}) => ({
  schema: "offgrid.site-deployment/1",
  commit: "b".repeat(40),
  artifact_sha256: digest,
  artifact_size: artifactBytes.byteLength,
  deploy_id: "run-1",
  deployed_at: "2026-12-08T12:00:00Z",
  ...overrides,
});

function envFor(
  value,
  current = digest,
  currentName = artifactName,
  currentBytes = artifactBytes,
) {
  const stats = { bodyReads: 0, headBodyReads: 0 };
  return {
    stats,
    ASSETS: {
      fetch: async (request) => {
        const path = new URL(request.url).pathname;
        if (path === "/deployment.json") {
          return new Response(JSON.stringify(value));
        }
        if (path === "/SHA256SUMS") {
          return new Response(`${current}  offgrid-portable.zip\n`);
        }
        if (path === `/${currentName}`) {
          const headers = {
            etag: `"${current.slice(0, 32)}"`,
            "content-length": String(currentBytes.byteLength),
          };
          if (request.method === "HEAD") {
            // A HEAD response has no body in production.  Expose a counted
            // stream anyway so an accidental body read is visible.
            let sent = false;
            const body = new ReadableStream(
              {
                pull(controller) {
                  if (sent) {
                    controller.close();
                    return;
                  }
                  sent = true;
                  stats.headBodyReads += 1;
                  controller.enqueue(currentBytes);
                  controller.close();
                },
              },
              { highWaterMark: 0 },
            );
            return new Response(body, { headers });
          }
          stats.bodyReads += 1;
          return new Response(currentBytes, { headers });
        }
        if (path === "/") {
          return new Response(pageHtml);
        }
        return new Response("missing", { status: 404 });
      },
    },
  };
}

async function call(path, method = "GET", env = envFor(record())) {
  return worker.fetch(new Request(`https://site.test${path}`, { method }), env);
}

const cases = [
  ["valid record", record(), 200],
  ["malformed commit", record({ commit: "bad" }), 503],
  [
    "impossible calendar date",
    record({ deployed_at: "2026-99-99T99:99:99Z" }),
    503,
  ],
  [
    "nonexistent calendar day",
    record({ deployed_at: "2026-02-30T12:00:00Z" }),
    503,
  ],
  [
    "offset timestamp",
    record({ deployed_at: "2026-12-08T12:00:00+00:00" }),
    503,
  ],
  ["year zero", record({ deployed_at: "0000-01-01T00:00:00Z" }), 503],
  ["missing deploy id", record({ deploy_id: undefined }), 503],
  ["missing artifact size", record({ artifact_size: undefined }), 503],
  ["zero artifact size", record({ artifact_size: 0 }), 503],
  ["negative artifact size", record({ artifact_size: -1 }), 503],
  ["string artifact size", record({ artifact_size: "3" }), 503],
];
for (const [label, value, expected] of cases) {
  const response = await worker.fetch(
    new Request("https://site.test/version"),
    envFor(value),
  );
  if (response.status !== expected) {
    throw new Error(`${label}: expected ${expected}, got ${response.status}`);
  }
}

const version = await call("/version");
check(version.status === 200, "valid /version status");
check((await version.json()).commit === "b".repeat(40), "valid /version body");
check(
  version.headers.get("cache-control") === "no-store",
  "/version cache-control",
);
check(
  version.headers.get("cdn-cache-control") === "no-store",
  "/version cdn-cache-control",
);

const checksums = await call("/SHA256SUMS");
check(checksums.status === 200, "/SHA256SUMS status");
check((await checksums.text()).startsWith(digest), "/SHA256SUMS body");
check(
  checksums.headers.get("cache-control") === "no-store",
  "/SHA256SUMS cache",
);

const failingChecksums = envFor(record());
const failingChecksumsFetch = failingChecksums.ASSETS.fetch;
failingChecksums.ASSETS.fetch = async (request) => {
  if (new URL(request.url).pathname === "/SHA256SUMS") {
    throw new Error("checksum asset timed out");
  }
  return failingChecksumsFetch(request);
};
for (const method of ["GET", "HEAD"]) {
  const response = await call("/SHA256SUMS", method, failingChecksums);
  check(response.status === 503, `/SHA256SUMS fails closed for ${method}`);
  check(
    response.headers.get("cache-control") === "no-store",
    `/SHA256SUMS failure is uncached for ${method}`,
  );
}

const missingManifest = envFor(record());
const baseAssetFetch = missingManifest.ASSETS.fetch;
missingManifest.ASSETS.fetch = async (request) => {
  if (new URL(request.url).pathname === "/SHA256SUMS") {
    return new Response("missing", { status: 404 });
  }
  return baseAssetFetch(request);
};
const unavailablePage = await call("/", "GET", missingManifest);
check(unavailablePage.status === 503, "missing manifest fails the page closed");
const unavailableHead = await call("/", "HEAD", missingManifest);
check(unavailableHead.status === 503, "missing manifest fails HEAD / closed");
const unavailableStable = await call(
  "/offgrid-portable.zip",
  "GET",
  missingManifest,
);
check(unavailableStable.status === 503, "missing manifest fails stable closed");

const duplicateManifest = envFor(record());
const duplicateFetch = duplicateManifest.ASSETS.fetch;
duplicateManifest.ASSETS.fetch = async (request) => {
  if (new URL(request.url).pathname === "/SHA256SUMS") {
    return new Response(
      `${digest}  offgrid-portable.zip\n${digest}  offgrid-portable.zip\n`,
    );
  }
  return duplicateFetch(request);
};
const duplicatePage = await call("/", "GET", duplicateManifest);
check(duplicatePage.status === 503, "duplicate manifest fails the page closed");

for (const [label, manifest] of [
  ["trailing field", `${digest}  offgrid-portable.zip extra\n`],
  ["bad digest", `bad  offgrid-portable.zip\n`],
  [
    "bad plus valid",
    `bad  offgrid-portable.zip\n${digest}  offgrid-portable.zip\n`,
  ],
]) {
  const malformed = envFor(record());
  const malformedFetch = malformed.ASSETS.fetch;
  malformed.ASSETS.fetch = async (request) => {
    if (new URL(request.url).pathname === "/SHA256SUMS") {
      return new Response(manifest);
    }
    return malformedFetch(request);
  };
  const response = await call("/", "GET", malformed);
  check(response.status === 503, `${label} manifest fails the page closed`);
}

const missingAsset = envFor(record());
const missingAssetFetch = missingAsset.ASSETS.fetch;
missingAsset.ASSETS.fetch = async (request) => {
  if (new URL(request.url).pathname === `/${artifactName}`) {
    return new Response("missing", { status: 404 });
  }
  return missingAssetFetch(request);
};
const missingAssetPage = await call("/", "GET", missingAsset);
check(missingAssetPage.status === 503, "missing current asset fails the page closed");
const missingAssetRedirect = await call(
  "/offgrid-portable.zip",
  "GET",
  missingAsset,
);
check(
  missingAssetRedirect.status === 503,
  "missing current asset fails the stable redirect closed",
);
const missingAssetDownload = await call(
  `/${artifactName}`,
  "GET",
  missingAsset,
);
check(missingAssetDownload.status === 503, "missing current asset is not served");
const missingAssetHead = await call(
  `/${artifactName}`,
  "HEAD",
  missingAsset,
);
check(missingAssetHead.status === 503, "missing current asset HEAD fails closed");
check(
  missingAsset.stats.bodyReads === 0 && missingAsset.stats.headBodyReads === 0,
  "missing current asset HEAD does not read the ZIP",
);

const failingStatic = envFor(record());
const failingStaticFetch = failingStatic.ASSETS.fetch;
failingStatic.ASSETS.fetch = async (request) => {
  if (new URL(request.url).pathname === "/missing.js") {
    throw new Error("static asset timed out");
  }
  return failingStaticFetch(request);
};
const staticFailure = await call("/missing.js", "GET", failingStatic);
check(staticFailure.status === 503, "static asset failure fails closed");
check(
  (await staticFailure.text()) === "Asset unavailable\n",
  "static asset failure returns the fixed response",
);
check(staticFailure.headers.get("cache-control") === "no-store", "static failure cache");

const page = await call("/");
const pageText = await page.text();
const pageHeadEnv = envFor(record());
const pageHead = await call("/", "HEAD", pageHeadEnv);
check(pageHead.status === 200, "page HEAD status");
check(pageHead.body === null, "page HEAD body");
check(
  pageHead.headers.get("cache-control") === "no-store",
  "page HEAD cache-control",
);
check(
  pageHeadEnv.stats.bodyReads === 0 && pageHeadEnv.stats.headBodyReads === 0,
  "page HEAD reads no ZIP bytes",
);
const pageDigest = pageText.match(/data-release-digest>([0-9a-f]{64})</)?.[1];
check(pageDigest === digest, "page renders the current digest");
check(
  !pageText.includes(RELEASE_DIGEST_TOKEN) &&
    !pageText.includes(RELEASE_DOWNLOAD_TOKEN),
  "page renders no unreplaced release tokens",
);
const pageHrefs = [...pageText.matchAll(/<a\b[^>]*data-release-download[^>]*>/g)]
  .map((match) => match[0].match(/\bhref="([^"]+)"/)?.[1])
  .filter(Boolean);
check(pageHrefs.length === 3, "exactly three page CTAs are marked");
check(
  pageHrefs.every((href) => href === `/${artifactName}`),
  "all page CTAs are digest-bound",
);
check(page.headers.get("cache-control") === "no-store", "page cache-control");

const redirect = await call("/offgrid-portable.zip");
check(redirect.status === 307, "stable redirect status");
check(redirect.headers.get("location") === `/${artifactName}`, "stable redirect target");
check(redirect.headers.get("cache-control") === "no-store", "redirect cache");

const corruptPageEnv = envFor(record(), digest, artifactName, corruptBytes);
const corruptPage = await call("/", "GET", corruptPageEnv);
check(corruptPage.status === 503, "wrong artifact bytes fail page closed");
check(corruptPage.headers.get("cache-control") === "no-store", "corrupt page cache");
check(corruptPageEnv.stats.bodyReads === 1, "corrupt page reads the ZIP");
const corruptRedirect = await call(
  "/offgrid-portable.zip",
  "GET",
  corruptPageEnv,
);
check(
  corruptRedirect.status === 503,
  "wrong artifact bytes fail stable redirect closed",
);
check(
  corruptPageEnv.stats.bodyReads === 2,
  "corrupt stable redirect also hashes the ZIP",
);
for (const path of ["/", "/offgrid-portable.zip"]) {
  const response = await call(path, "HEAD", corruptPageEnv);
  check(
    response.status === (path === "/" ? 200 : 307),
    `HEAD ${path} checks availability only`,
  );
}
check(
  corruptPageEnv.stats.bodyReads === 2,
  "HEAD checks do not read the ZIP",
);

const metricLines = [];
const originalConsoleLog = console.log;
console.log = (line) => {
  try {
    const event = JSON.parse(line);
    if (event.metric === "offgrid.site_download") {
      metricLines.push(event);
    }
  } catch {
    // Keep unrelated Worker logging out of the assertion.
  }
};
let metricPage;
let metricStable;
try {
  metricPage = await call("/", "GET", corruptPageEnv);
  metricStable = await call("/offgrid-portable.zip", "GET", corruptPageEnv);
} finally {
  console.log = originalConsoleLog;
}
check(metricPage.status === 503, "metric page remains fail-closed");
check(metricStable.status === 503, "metric stable remains fail-closed");
check(
  metricPage.headers.get("x-offgrid-reason") === "validator_mismatch",
  "metric page carries the validator reason",
);
check(
  metricLines.some(
    (event) =>
      event.route === "page" &&
      event.status === 503 &&
      event.reason === "validator_mismatch",
  ),
  "page validator mismatch metric",
);
check(
  metricLines.some(
    (event) =>
      event.route === "stable" &&
      event.status === 503 &&
      event.reason === "validator_mismatch",
  ),
  "stable validator mismatch metric",
);

const artifact = await call(`/${artifactName}`);
check(artifact.status === 200, "artifact status");
check(
  artifact.headers.get("cache-control") === "public, max-age=300",
  "artifact cache",
);
check(artifact.headers.get("content-type") === "application/zip", "artifact type");
check((await artifact.arrayBuffer()).byteLength === 3, "artifact body");

const headEnv = envFor(record());
const artifactHead = await call(`/${artifactName}`, "HEAD", headEnv);
check(
  artifactHead.status === 200 && artifactHead.body === null,
  "artifact HEAD status",
);
check(
  artifactHead.headers.get("content-type") === "application/zip",
  "artifact HEAD type",
);
check(
  headEnv.stats.bodyReads === 0 && headEnv.stats.headBodyReads === 0,
  "artifact HEAD reads no ZIP bytes",
);

const corruptAsset = envFor(record(), digest, artifactName, corruptBytes);
const corruptHead = await call(`/${artifactName}`, "HEAD", corruptAsset);
check(
  corruptHead.status === 200 && corruptHead.body === null,
  "artifact HEAD reports availability, not unread bytes",
);
check(
  corruptAsset.stats.bodyReads === 0 && corruptAsset.stats.headBodyReads === 0,
  "corrupt artifact HEAD does not read the ZIP",
);
const corruptGet = await call(`/${artifactName}`, "GET", corruptAsset);
check(corruptGet.status === 503, "corrupt artifact GET fails closed");
check(
  (await corruptGet.text()) === "Portable download unavailable\n",
  "corrupt artifact GET returns the fixed unavailable response",
);
check(corruptAsset.stats.bodyReads === 1, "corrupt artifact GET hashes the ZIP");

const encodedArtifactPath = `/${artifactName.replace(/^o/, "%6f")}`;
const encodedSlashArtifactPath = `/%2f${artifactName}`;
const repeatedSlashArtifactPath = `//${artifactName}`;
const trailingSlashArtifactPath = `/${artifactName}/`;
for (const [label, path] of [
  ["encoded", encodedArtifactPath],
  ["encoded-slash", encodedSlashArtifactPath],
  ["repeated-slash", repeatedSlashArtifactPath],
  ["trailing-slash", trailingSlashArtifactPath],
]) {
  const response = await call(path, "GET", corruptAsset);
  check(response.status === 503, `${label} wrong artifact bytes fail closed`);
}

const post = await call("/version", "POST");
check(post.status === 405, "POST /version");

const afterDeploy = envFor(
  record({ artifact_sha256: second }),
  second,
  secondName,
  secondBytes,
);
const stale = await call(`/${artifactName}`, "GET", afterDeploy);
check(stale.status === 410, "stale digest-bound link fails closed");
check(stale.headers.get("cache-control") === "no-store", "stale link is uncached");
const current = await call(`/${secondName}`, "GET", afterDeploy);
check(current.status === 200, "current digest is servable");
const currentRedirect = await call("/offgrid-portable.zip", "GET", afterDeploy);
check(
  currentRedirect.headers.get("location") === `/${secondName}`,
  "stable redirect follows the new manifest",
);

const mismatchedVersion = envFor(
  record({ artifact_sha256: second }),
  digest,
  artifactName,
);
const mismatchedPage = await call("/", "GET", mismatchedVersion);
check(mismatchedPage.status === 503, "page/version mismatch fails the page closed");
const mismatchedStable = await call(
  "/offgrid-portable.zip",
  "GET",
  mismatchedVersion,
);
check(
  mismatchedStable.status === 503,
  "page/version mismatch fails the stable redirect closed",
);

const siteChecksums = await readFile(
  new URL("../public/SHA256SUMS", import.meta.url),
  "utf8",
);
const publishedDigest = /^([0-9a-f]{64})  offgrid-portable\.zip$/m.exec(
  siteChecksums,
)?.[1];
check(publishedDigest, "public/SHA256SUMS names the release ZIP");
const largeBytes = new Uint8Array(
  await readFile(
    new URL(`../public/offgrid-portable-${publishedDigest}.zip`, import.meta.url),
  ),
);
check(
  largeBytes.byteLength > 5 * 1024 * 1024,
  "the real release archive is over 5 MiB",
);
const largeDigest = await sha256Hex(largeBytes);
check(largeDigest === publishedDigest, "the real release archive matches its digest");
const largeName = `offgrid-portable-${largeDigest}.zip`;
const largeEnv = envFor(
  record({ artifact_sha256: largeDigest, artifact_size: largeBytes.byteLength }),
  largeDigest,
  largeName,
  largeBytes,
);
const largePage = await call("/", "GET", largeEnv);
check(largePage.status === 200, "real archive page status");
check(largeEnv.stats.bodyReads === 1, "real archive page hashes the ZIP");
const largeRedirect = await call("/offgrid-portable.zip", "GET", largeEnv);
check(largeRedirect.status === 307, "real archive redirect status");
check(largeEnv.stats.bodyReads === 2, "real archive redirect hashes the ZIP");
const largeHeadEnv = envFor(
  record({ artifact_sha256: largeDigest, artifact_size: largeBytes.byteLength }),
  largeDigest,
  largeName,
  largeBytes,
);
const largeHead = await call(`/${largeName}`, "HEAD", largeHeadEnv);
check(
  largeHead.status === 200 && largeHead.body === null,
  "real archive artifact HEAD status",
);
check(
  largeHeadEnv.stats.bodyReads === 0 &&
    largeHeadEnv.stats.headBodyReads === 0,
  "real archive artifact HEAD reads no bytes",
);

async function checkTokenFailure(worker, label) {
  for (const method of ["GET", "HEAD"]) {
    const response = await worker.fetch(
      new Request("https://site.test/", { method }),
      envFor(record()),
    );
    check(response.status === 503, `${label} fails closed for ${method}`);
  }
}

const missingDigestWorker = await loadWorker(
  pageHtml.replace(RELEASE_DIGEST_TOKEN, ""),
);
await checkTokenFailure(missingDigestWorker, "page without a digest token");

const duplicateDigestWorker = await loadWorker(
  pageHtml.replace(RELEASE_DIGEST_TOKEN, RELEASE_DIGEST_TOKEN.repeat(2)),
);
await checkTokenFailure(duplicateDigestWorker, "page with two digest tokens");

const missingDownloadWorker = await loadWorker(
  pageHtml.replace(RELEASE_DOWNLOAD_TOKEN, "/offgrid-portable.zip"),
);
await checkTokenFailure(
  missingDownloadWorker,
  "page with a missing download token",
);

const duplicateDownloadWorker = await loadWorker(
  pageHtml.replace(RELEASE_DOWNLOAD_TOKEN, RELEASE_DOWNLOAD_TOKEN.repeat(2)),
);
await checkTokenFailure(
  duplicateDownloadWorker,
  "page with a duplicated download token",
);

console.log("site worker runtime checks passed");
