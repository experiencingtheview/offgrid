import { readFile } from "node:fs/promises";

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

async function loadWorker(page = pageHtml) {
  let source = await readFile(
    new URL("../site-worker.js", import.meta.url),
    "utf8",
  );
  source = source.replace(/\r\n?/g, "\n");
  source = source.replace(
    'import page from "./index.html";\nimport ciBadge from "./ci-badge/worker.js";\n',
    `const page = ${JSON.stringify(page)};\n` +
      'const ciBadge = { fetch: () => new Response("badge") };\n',
  );
  source = source.replace("export default {", "const worker = {");
  source += "\nexport default worker;\n";
  const moduleUrl =
    "data:text/javascript;base64," + Buffer.from(source).toString("base64");
  return (await import(moduleUrl)).default;
}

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
const record = (overrides = {}) => ({
  schema: "offgrid.site-deployment/1",
  commit: "b".repeat(40),
  artifact_sha256: digest,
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
  return {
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
          return new Response(currentBytes);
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
  ["impossible calendar date", record({ deployed_at: "2026-99-99T99:99:99Z" }), 503],
  ["nonexistent calendar day", record({ deployed_at: "2026-02-30T12:00:00Z" }), 503],
  ["offset timestamp", record({ deployed_at: "2026-12-08T12:00:00+00:00" }), 503],
  ["year zero", record({ deployed_at: "0000-01-01T00:00:00Z" }), 503],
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
check(version.headers.get("cache-control") === "no-store", "/version cache-control");
check(
  version.headers.get("cdn-cache-control") === "no-store",
  "/version cdn-cache-control",
);

const checksums = await call("/SHA256SUMS");
check(checksums.status === 200, "/SHA256SUMS status");
check((await checksums.text()).startsWith(digest), "/SHA256SUMS body");
check(checksums.headers.get("cache-control") === "no-store", "/SHA256SUMS cache");

// A hung or throwing asset must not turn the direct checksum route into an
// unhandled failure.  The page and redirect already fail closed through the
// same timed asset read.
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
const pageHead = await call("/", "HEAD");
check(pageHead.status === 200, "page HEAD status");
check(pageHead.body === null, "page HEAD body");
check(
  pageHead.headers.get("cache-control") === "no-store",
  "page HEAD cache-control",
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

const artifact = await call(`/${artifactName}`);
check(artifact.status === 200, "artifact status");
check(
  artifact.headers.get("cache-control") === "public, max-age=300",
  "artifact cache",
);
check(artifact.headers.get("content-type") === "application/zip", "artifact type");
check((await artifact.arrayBuffer()).byteLength === 3, "artifact body");

const head = await call(`/${artifactName}`, "HEAD");
check(head.status === 200 && head.body === null, "artifact HEAD");

// A correctly named asset can still contain the wrong bytes.  Keep the same
// length and corrupt the last byte so this proves the Worker hashes the whole
// body, not just a prefix or metadata.
const corruptBytes = new Uint8Array(artifactBytes);
corruptBytes[corruptBytes.length - 1] ^= 0xff;
const corruptAsset = envFor(record(), digest, artifactName, corruptBytes);
for (const method of ["GET", "HEAD"]) {
  const corrupt = await call(`/${artifactName}`, method, corruptAsset);
  check(corrupt.status === 503, `wrong artifact bytes fail closed for ${method}`);
  check(
    corrupt.headers.get("cache-control") === "no-store",
    `wrong artifact bytes are uncached for ${method}`,
  );
}
const corruptGet = await call(`/${artifactName}`, "GET", corruptAsset);
check(
  (await corruptGet.text()) === "Portable download unavailable\n",
  "wrong artifact bytes return the fixed unavailable response",
);

// Encoded and repeated-slash spellings must not fall through to the asset
// handler without the same byte check.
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
  for (const method of ["GET", "HEAD"]) {
    const corrupt = await call(path, method, corruptAsset);
    check(
      corrupt.status === 503,
      `${label} wrong artifact bytes fail closed for ${method}`,
    );
  }
}

const post = await call("/version", "POST");
check(post.status === 405, "POST /version");

// A page from before a deploy still carries the old digest.  Its click must
// fail closed rather than receive the new release's bytes.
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

// A page must not advertise one release while /version describes another.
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

// The renderer must reject missing or duplicated release tokens for both GET
// and HEAD instead of serving a partially rewritten page.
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
