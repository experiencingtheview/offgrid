import page from "./index.html";
import ciBadge from "./ci-badge/worker.js";

const STABLE_DOWNLOAD = "/offgrid-portable.zip";
const DOWNLOAD_NAME = "offgrid-portable.zip";
const ARTIFACT_RE = /^\/offgrid-portable-([0-9a-f]{64})\.zip$/;
const DIGEST_ASSET = "/SHA256SUMS";
const VERSION_ASSET = "/deployment.json";
const DEPLOYMENT_SCHEMA = "offgrid.site-deployment/1";
const VERSION_FIELDS = ["commit", "artifact_sha256", "deploy_id", "deployed_at"];
const COMMIT_RE = /^[0-9a-f]{40}(?:[0-9a-f]{24})?$/;
const SHA256_RE = /^[0-9a-f]{64}$/;
const DEPLOY_ID_RE = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/;
const DEPLOYED_AT_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/;
const RELEASE_DIGEST_TOKEN = "__OFFGRID_RELEASE_DIGEST__";
const RELEASE_DOWNLOAD_TOKEN = "__OFFGRID_RELEASE_DOWNLOAD__";
const ASSET_TIMEOUT_MS = 3000;
const ASSET_CACHE_SECONDS = 300;
// A content-addressed file may be cached briefly.  A one-year immutable
// header is deliberately not used: the release ZIP is small, its name changes
// every release, and a bad upload should not be sticky for a year.
const ARTIFACT_CACHE_SECONDS = ASSET_CACHE_SECONDS;
const PAGE_DOWNLOAD_COUNT = 3;

const VERSION_HEADERS = {
  "content-type": "application/json; charset=utf-8",
  "cache-control": "no-store",
  "cdn-cache-control": "no-store",
  "x-content-type-options": "nosniff",
  "referrer-policy": "strict-origin-when-cross-origin",
};

// The page substitutes the artifact digest and every download href from the
// same release.  The page, manifest and provenance record are uncached so a
// deploy cannot leave an old digest beside a new link.  The stable download
// name is a separate compatibility redirect; static assets keep their edge
// cache.
const HTML_HEADERS = {
  "content-type": "text/html; charset=utf-8",
  "cache-control": "no-store",
  "cdn-cache-control": "no-store",
  "content-security-policy":
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'",
  "referrer-policy": "strict-origin-when-cross-origin",
  "x-content-type-options": "nosniff",
  "permissions-policy": "camera=(), microphone=(), geolocation=()",
  "strict-transport-security": "max-age=31536000",
};

function textResponse(body, status, headers = {}) {
  return new Response(body, {
    status,
    headers: {
      "content-type": "text/plain; charset=utf-8",
      "cache-control": "no-store",
      "cdn-cache-control": "no-store",
      "x-content-type-options": "nosniff",
      ...headers,
    },
  });
}

function methodNotAllowed() {
  return textResponse("Method not allowed\n", 405, { allow: "GET, HEAD" });
}

function downloadUnavailable(reason = "unavailable") {
  return textResponse("Portable download unavailable\n", 503, {
    "x-offgrid-reason": reason,
  });
}

// Lean production signal: one JSON log line only when the page or stable
// entry point fails.  There is no metrics service or per-request counter;
// Cloudflare's request logs are the metric stream.
function siteUnavailable(route, reason) {
  console.log(
    JSON.stringify({
      metric: "offgrid.site_download",
      route,
      status: 503,
      reason,
    })
  );
  return downloadUnavailable(reason);
}

function notFound() {
  return textResponse("Not found\n", 404);
}

function releaseChanged() {
  return textResponse("Release changed; refresh the page\n", 410);
}

function artifactName(digest) {
  return `offgrid-portable-${digest}.zip`;
}

// Static assets decode and normalize the request path before matching a file.
// Route on the same canonical form so an encoded or repeated-slash spelling
// cannot fall through to the asset handler without the ZIP byte check.
function canonicalPath(pathname) {
  try {
    const decoded = decodeURIComponent(pathname)
      .replace(/\\/g, "/")
      .replace(/\/{2,}/g, "/")
      .replace(/\/+$/, "");
    return new URL(decoded || "/", "https://assets.invalid").pathname;
  } catch {
    return null;
  }
}

async function sha256Hex(data) {
  const result = await globalThis.crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(result), (byte) =>
    byte.toString(16).padStart(2, "0")
  ).join("");
}

function canonicalTimestamp(value) {
  if (!DEPLOYED_AT_RE.test(value)) {
    return false;
  }
  const year = Number(value.slice(0, 4));
  const parsed = Date.parse(value);
  return (
    year >= 1 &&
    Number.isFinite(parsed) &&
    new Date(parsed).toISOString().slice(0, 19) + "Z" === value
  );
}

// The checksum manifest is the release's own record of the portable artifact.
// The page and stable redirect resolve the manifest and deployment provenance
// on every request, require both to name the same digest, and confirm the
// current ZIP exists.  An unreadable, ambiguous or inconsistent release fails
// closed instead of advertising a download the release record cannot
// substantiate.  The page's digest-bound links, not this redirect alone, keep a
// page and its click on one release.
async function publishedArtifact(env, url, failure) {
  const reject = (reason) => {
    failure.reason = reason;
    return null;
  };
  try {
    const response = await env.ASSETS.fetch(
      new Request(new URL(DIGEST_ASSET, url).toString(), {
        headers: { accept: "text/plain" },
        signal: AbortSignal.timeout(ASSET_TIMEOUT_MS),
      })
    );
    if (!response.ok) {
      return reject("manifest_unavailable");
    }
    let found = null;
    for (const line of (await response.text()).split("\n")) {
      const parts = line.trim().split(/\s+/).filter(Boolean);
      const names = parts.slice(1).map((part) => part.replace(/^\*/, ""));
      if (!names.includes(DOWNLOAD_NAME)) {
        continue;
      }
      if (parts.length !== 2 || !/^[0-9a-f]{64}$/.test(parts[0])) {
        // A stable entry with extra fields or a bad digest is malformed.
        return reject("manifest_invalid");
      }
      // A manifest that names the stable file more than once is ambiguous:
      // the page and the checker could resolve different releases.
      if (found) {
        return reject("manifest_invalid");
      }
      found = { name: artifactName(parts[0]), digest: parts[0] };
    }
    if (!found) {
      return reject("manifest_invalid");
    }
    // The page and redirect use SHA256SUMS as their release record, while
    // /version uses deployment.json.  A partial deploy must not serve one
    // release's page or redirect beside another release's provenance.
    const deployment = await deploymentVersion(env, url);
    if (!deployment || deployment.artifact_sha256 !== found.digest) {
      return reject("provenance_mismatch");
    }
    // Do not advertise a digest whose current file is absent.  A HEAD keeps
    // this cheap and fails closed before a visitor sees a dead download.  The
    // ZIP route verifies the live bytes before sending them.
    const asset = await env.ASSETS.fetch(
      new Request(new URL(`/${found.name}`, url).toString(), {
        method: "HEAD",
        headers: { accept: "application/zip" },
        signal: AbortSignal.timeout(ASSET_TIMEOUT_MS),
      })
    );
    if (!asset.ok) {
      return reject("artifact_missing");
    }
    return { ...found, asset };
  } catch {
    // A download that cannot be described must not be served unverified.
  }
  return reject("asset_error");
}

// GET proves the bytes before a page or redirect advertises them.  A HEAD has
// no body to hash, so it checks availability only; the ZIP GET remains the
// integrity gate.
async function verifiedRelease(request, env, url, failure) {
  const artifact = await publishedArtifact(env, url, failure);
  if (!artifact) {
    return null;
  }
  if (
    request.method !== "HEAD" &&
    !(await artifactBytesMatch(env, url, artifact))
  ) {
    failure.reason = "validator_mismatch";
    return null;
  }
  return artifact;
}

async function readArtifact(env, url, path) {
  try {
    const response = await env.ASSETS.fetch(
      new Request(new URL(path, url).toString(), {
        headers: { accept: "application/zip" },
        signal: AbortSignal.timeout(ASSET_TIMEOUT_MS),
      })
    );
    if (!response.ok) {
      return null;
    }
    return { response, body: await response.arrayBuffer() };
  } catch {
    return null;
  }
}

async function artifactBytesMatch(env, url, artifact) {
  const read = await readArtifact(env, url, `/${artifact.name}`);
  return Boolean(read) && (await sha256Hex(read.body)) === artifact.digest;
}

// Serve the current, content-addressed artifact.  GET hashes the live bytes
// before streaming them: a correctly named asset can still be partial or
// corrupt.  HEAD returns availability headers only and never reads the ZIP.
async function serveArtifact(request, env, url, path, artifact) {
  try {
    let asset = artifact.asset;
    let body = null;
    if (request.method !== "HEAD") {
      const read = await readArtifact(env, url, path);
      if (!read) {
        return downloadUnavailable();
      }
      asset = read.response;
      body = read.body;
      if ((await sha256Hex(body)) !== artifact.digest) {
        return downloadUnavailable();
      }
    }
    if (!asset.ok) {
      return downloadUnavailable();
    }
    const headers = new Headers(asset.headers);
    headers.set("content-type", "application/zip");
    // The URL is content-addressed; this keeps the name a person's download
    // folder sees stable and matching SHA256SUMS.
    headers.set("content-disposition", `attachment; filename="${DOWNLOAD_NAME}"`);
    headers.set("cache-control", `public, max-age=${ARTIFACT_CACHE_SECONDS}`);
    headers.set("cdn-cache-control", `public, max-age=${ARTIFACT_CACHE_SECONDS}`);
    headers.set("x-content-type-options", "nosniff");
    headers.set("referrer-policy", "strict-origin-when-cross-origin");
    if (request.method === "HEAD") {
      // HEAD checks availability only; do not read the ZIP to return headers.
      return new Response(null, {
        status: asset.status,
        statusText: asset.statusText,
        headers,
      });
    }
    return new Response(body, {
      status: asset.status,
      statusText: asset.statusText,
      headers,
    });
  } catch {
    // An unreadable or unverifiable download must not be served.
    return downloadUnavailable();
  }
}

// The provenance file is generated during release staging.  It is read from
// the same assets the rest of the site serves, so /version cannot describe a
// different deployment than the one that owns these files.  A missing or
// malformed record fails closed instead of inventing deployment metadata.
async function deploymentVersion(env, url) {
  try {
    const response = await env.ASSETS.fetch(
      new Request(new URL(VERSION_ASSET, url).toString(), {
        headers: { accept: "application/json" },
        signal: AbortSignal.timeout(ASSET_TIMEOUT_MS),
      })
    );
    if (!response.ok) {
      return null;
    }
    const data = await response.json();
    if (!data || data.schema !== DEPLOYMENT_SCHEMA) {
      return null;
    }
    for (const field of VERSION_FIELDS) {
      if (typeof data[field] !== "string" || !data[field]) {
        return null;
      }
    }
    if (
      !COMMIT_RE.test(data.commit) ||
      !SHA256_RE.test(data.artifact_sha256) ||
      !DEPLOY_ID_RE.test(data.deploy_id) ||
      !canonicalTimestamp(data.deployed_at) ||
      !Number.isSafeInteger(data.artifact_size) ||
      data.artifact_size <= 0
    ) {
      return null;
    }
    return data;
  } catch {
    return null;
  }
}

// Replace a release token only when it appears exactly as many times as the
// page contract requires.  Counting first makes a missing or duplicated token
// fail closed instead of serving a partially rewritten page.
function replaceReleaseToken(html, token, value, expectedCount) {
  const parts = html.split(token);
  if (parts.length !== expectedCount + 1) {
    return null;
  }
  return parts.join(value);
}

// Render the digest and every download link from one manifest read.  The
// placeholder tokens are part of index.html, so a page that lost or duplicated
// one fails closed instead of serving a partly bound page.
function withRelease(html, artifact) {
  if (
    !artifact ||
    typeof artifact.digest !== "string" ||
    !SHA256_RE.test(artifact.digest) ||
    artifact.name !== artifactName(artifact.digest)
  ) {
    return null;
  }
  let output = replaceReleaseToken(
    html,
    RELEASE_DIGEST_TOKEN,
    artifact.digest,
    1
  );
  if (output === null) {
    return null;
  }
  output = replaceReleaseToken(
    output,
    RELEASE_DOWNLOAD_TOKEN,
    `/${artifact.name}`,
    PAGE_DOWNLOAD_COUNT
  );
  return output;
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const path = canonicalPath(url.pathname);
    if (path === null) {
      return notFound();
    }

    if (path === "/badge.svg" || path === "/status.json" || path === "/status") {
      return ciBadge.fetch(request, env);
    }

    if (path === "/version") {
      if (request.method !== "GET" && request.method !== "HEAD") {
        return methodNotAllowed();
      }
      const deployment = await deploymentVersion(env, url);
      if (!deployment) {
        return new Response(
          JSON.stringify({ error: "deployment provenance unavailable" }),
          { status: 503, headers: VERSION_HEADERS }
        );
      }
      return new Response(
        request.method === "HEAD" ? null : JSON.stringify(deployment),
        { headers: VERSION_HEADERS }
      );
    }

    if (path === DIGEST_ASSET) {
      if (request.method !== "GET" && request.method !== "HEAD") {
        return methodNotAllowed();
      }
      try {
        const asset = await env.ASSETS.fetch(
          new Request(new URL(DIGEST_ASSET, url).toString(), {
            headers: { accept: "text/plain" },
            signal: AbortSignal.timeout(ASSET_TIMEOUT_MS),
          })
        );
        if (!asset.ok) {
          return downloadUnavailable();
        }
        const headers = new Headers(asset.headers);
        headers.set("content-type", "text/plain; charset=utf-8");
        // This file decides both the page digest and the stable redirect.
        headers.set("cache-control", "no-store");
        headers.set("cdn-cache-control", "no-store");
        headers.set("x-content-type-options", "nosniff");
        return new Response(request.method === "HEAD" ? null : asset.body, {
          status: asset.status,
          statusText: asset.statusText,
          headers,
        });
      } catch {
        return downloadUnavailable();
      }
    }

    if (path === STABLE_DOWNLOAD) {
      if (request.method !== "GET" && request.method !== "HEAD") {
        return methodNotAllowed();
      }
      const failure = {};
      const artifact = await verifiedRelease(request, env, url, failure);
      if (!artifact) {
        return siteUnavailable("stable", failure.reason || "release_unavailable");
      }
      // Never cache the redirect: the next deployment publishes a new digest,
      // and the stable name has to resolve to it immediately.
      return new Response(null, {
        status: 307,
        headers: {
          location: `/${artifact.name}`,
          "cache-control": "no-store",
          "cdn-cache-control": "no-store",
          "x-content-type-options": "nosniff",
        },
      });
    }

    if (ARTIFACT_RE.test(path)) {
      if (request.method !== "GET" && request.method !== "HEAD") {
        return methodNotAllowed();
      }
      // GET hashes the body in serveArtifact.  HEAD checks availability only.
      const failure = {};
      const artifact = await publishedArtifact(env, url, failure);
      if (!artifact) {
        // The requested lean metric covers the page and stable entry points.
        // The artifact URL still fails closed and reports its reason.
        return downloadUnavailable(failure.reason || "release_unavailable");
      }
      // Only the manifest's current digest is servable.  A page from before a
      // deploy carries the old digest and must fail closed, not receive bytes
      // from a different release under its old URL.
      if (path !== `/${artifact.name}`) {
        return releaseChanged();
      }
      return serveArtifact(request, env, url, path, artifact);
    }

    if (path === "/" || path === "/index.html") {
      if (request.method !== "GET" && request.method !== "HEAD") {
        return methodNotAllowed();
      }
      // Read the manifest on every render, including HEAD, so a missing or
      // ambiguous artifact cannot answer 200 with a page that has dead links.
      // A HEAD uses release metadata; GET can hash the ZIP body.
      const failure = {};
      const artifact = await verifiedRelease(request, env, url, failure);
      if (!artifact) {
        return siteUnavailable("page", failure.reason || "release_unavailable");
      }
      // A cached page would keep showing the previous deployment's digest and
      // digest-bound links.  The route owns the fail-closed decision; the
      // renderer only runs once a verified artifact exists.  HEAD runs the same
      // validation so its status matches GET for a malformed page.
      const rendered = withRelease(page, artifact);
      if (!rendered) {
        return siteUnavailable("page", "page_invalid");
      }
      if (request.method === "HEAD") {
        return new Response(null, { headers: HTML_HEADERS });
      }
      return new Response(rendered, { headers: HTML_HEADERS });
    }

    if (request.method !== "GET" && request.method !== "HEAD") {
      return methodNotAllowed();
    }

    let asset;
    try {
      asset = await env.ASSETS.fetch(
        new Request(request, { signal: AbortSignal.timeout(ASSET_TIMEOUT_MS) })
      );
    } catch {
      return textResponse("Asset unavailable\n", 503);
    }
    const headers = new Headers(asset.headers);
    headers.set("cache-control", "public, max-age=300");
    headers.set("cdn-cache-control", `public, max-age=${ASSET_CACHE_SECONDS}`);
    headers.set("x-content-type-options", "nosniff");
    headers.set("referrer-policy", "strict-origin-when-cross-origin");
    return new Response(asset.body, {
      status: asset.status,
      statusText: asset.statusText,
      headers,
    });
  },
};
