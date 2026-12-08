#!/usr/bin/env python3
"""Compare the production site's deployment provenance with a release bundle.

The staged bundle contains the portable ZIP, its detached Ed25519 release
manifest and signature, ``SHA256SUMS``, and the deployment record under the
bundle's assets directory (``public/deployment.json`` in the normal layout).
Before contacting production this checker runs the same bundle verifier as
release staging: it verifies the manifest and signature against the public key
pinned in ``offgrid/release_keys.py``, verifies the ZIP's bytes and install
manifest against that signed record, checks ``SHA256SUMS``, and requires the
verified deployment record's artifact digest to equal the signed manifest
digest.  A bundle that is internally consistent but was not signed by the
release key therefore cannot pass.

It then fetches the uncached ``/version`` record, compares every provenance
field with the staged bundle, fetches the uncached page and ``SHA256SUMS``,
requires the page's digest and every marked download link to name the signed
artifact, requires the stable download link to redirect to that same file,
checks that file's bounded cache headers, and hashes the live bytes against the
signed digest.  No key is fetched and nothing from the ZIP is executed.

Run this after deploying a staged bundle:

    python3 scripts/check_site_deployment.py \
        --url https://site-936361bbc8d4492da54f8727d27c6b06.freebuff.page \
        --bundle build/site-release

Exit status is 0 only when the signed release, the provenance record, and the
live artifact all agree.  The checker is read-only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import site_provenance, stage_site_release  # noqa: E402

PRODUCTION_URL = "https://site-936361bbc8d4492da54f8727d27c6b06.freebuff.page"
DEFAULT_BUNDLE = "build/site-release"
ARTIFACT_NAME = site_provenance.STABLE_ARTIFACT
ARTIFACT_CACHE_SECONDS = 300
REDIRECT_CODE = 307
MAX_VERSION_BYTES = 32 * 1024
MAX_PAGE_BYTES = 512 * 1024
MAX_MANIFEST_BYTES = 64 * 1024
MAX_ARTIFACT_BYTES = 20 * 1024 * 1024
CHUNK_BYTES = 1024 * 1024
CACHE_DIRECTIVE_RE = re.compile(r"^(max-age|s-maxage)\s*=\s*(\d+)$")
ARTIFACT_PATH_RE = re.compile(r"^/offgrid-portable(?:-[^/]+)?\.zip$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
MIN_PAGE_DOWNLOADS = 3


class DeploymentCheckError(RuntimeError):
    """The release, production state, or served bytes are inconsistent."""


class _PageParser(HTMLParser):
    """Collect anchors and release digest text with HTML attribute parsing."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.anchors: List[Dict[str, str]] = []
        self.digests: List[str] = []
        self.duplicate_attributes: List[str] = []
        self._digest_parts: Optional[List[str]] = None

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        values: Dict[str, str] = {}
        for name, value in attrs:
            key = name.lower()
            if key in values:
                self.duplicate_attributes.append(key)
            values[key] = value or ""
        if tag.lower() == "a":
            self.anchors.append(values)
        if tag.lower() == "code" and "data-release-digest" in values:
            self._digest_parts = []

    def handle_data(self, data: str) -> None:
        if self._digest_parts is not None:
            self._digest_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "code" and self._digest_parts is not None:
            self.digests.append("".join(self._digest_parts).strip())
            self._digest_parts = None


def _parse_page(page: str) -> _PageParser:
    parser = _PageParser()
    parser.feed(page)
    parser.close()
    return parser


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Return redirect responses instead of following them."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


def _endpoint(base_url: str, path: str) -> str:
    parsed = urllib.parse.urlparse(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise DeploymentCheckError(f"not an http(s) deployment URL: {base_url!r}")
    return urllib.parse.urljoin(base_url.rstrip("/") + "/", path.lstrip("/"))


def _headers_of(message: Any) -> Dict[str, str]:
    return {
        str(name).lower(): str(value)
        for name, value in (message.headers or {}).items()
    }


def _request(url: str, accept: str) -> urllib.request.Request:
    return urllib.request.Request(
        url,
        headers={
            "accept": accept,
            "cache-control": "no-cache",
            "user-agent": "OffGridDeploymentCheck/1.0",
        },
    )


def _open(url: str, *, accept: str, timeout: float) -> Any:
    request = _request(url, accept)
    try:
        return urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        raise DeploymentCheckError(f"{url}: HTTP {exc.code}") from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise DeploymentCheckError(f"could not fetch {url}: {exc}") from exc


def _fetch_bytes(
    url: str,
    *,
    accept: str,
    timeout: float,
    limit: int,
) -> Tuple[bytes, Dict[str, str]]:
    with _open(url, accept=accept, timeout=timeout) as response:
        headers = _headers_of(response)
        data = response.read(limit + 1)
    if len(data) > limit:
        raise DeploymentCheckError(f"{url}: response exceeds {limit} bytes")
    return data, headers


def _redirect_target(url: str, timeout: float) -> Tuple[str, Dict[str, str]]:
    """Return the redirect target for *url* without following it."""
    request = _request(url, "application/zip")
    opener = urllib.request.build_opener(_NoRedirect)
    status = 0
    location = ""
    headers: Dict[str, str] = {}
    try:
        with opener.open(request, timeout=timeout) as response:
            status = int(getattr(response, "status", 0) or 0)
            headers = _headers_of(response)
            location = headers.get("location", "")
    except urllib.error.HTTPError as exc:
        status = int(exc.code or 0)
        headers = _headers_of(exc)
        location = headers.get("location", "")
        exc.close()
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise DeploymentCheckError(f"could not fetch {url}: {exc}") from exc
    if status != REDIRECT_CODE:
        raise DeploymentCheckError(
            f"{url}: expected a {REDIRECT_CODE} redirect to the digest-named "
            f"artifact, got HTTP {status}"
        )
    if not location:
        raise DeploymentCheckError(f"{url}: redirect has no Location header")
    target = urllib.parse.urljoin(url, location)
    parsed = urllib.parse.urlparse(target)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise DeploymentCheckError(
            f"{url}: redirects to an unusable URL: {location!r}"
        )
    return target, headers


def _artifact_digest(url: str, timeout: float) -> Tuple[str, Dict[str, str]]:
    digest = hashlib.sha256()
    total = 0
    with _open(url, accept="application/zip", timeout=timeout) as response:
        headers = _headers_of(response)
        content_type = headers.get("content-type", "").lower()
        if not content_type.startswith("application/zip"):
            raise DeploymentCheckError(
                f"{url}: expected application/zip, got {content_type or 'none'}"
            )
        for chunk in iter(lambda: response.read(CHUNK_BYTES), b""):
            total += len(chunk)
            if total > MAX_ARTIFACT_BYTES:
                raise DeploymentCheckError(
                    f"{url}: artifact exceeds {MAX_ARTIFACT_BYTES} bytes"
                )
            digest.update(chunk)
    if total == 0:
        raise DeploymentCheckError(f"{url}: artifact is empty")
    return digest.hexdigest(), headers


def _cache_directives(value: str) -> frozenset[str]:
    """Split cache-control into exact directives; do not substring-match."""
    return frozenset(
        part.strip() for part in value.lower().split(",") if part.strip()
    )


def _require_no_store(
    url: str, headers: Mapping[str, str], label: str
) -> None:
    for header in ("cache-control", "cdn-cache-control"):
        if "no-store" not in _cache_directives(headers.get(header, "")):
            raise DeploymentCheckError(
                f"{url}: {label} must send no-store in {header}"
            )


def _require_bounded_artifact_cache(
    url: str, headers: Mapping[str, str]
) -> None:
    """Require no-store or an explicit cache bounded by max-age/s-maxage."""
    for header in ("cache-control", "cdn-cache-control"):
        value = headers.get(header, "").lower()
        directives = _cache_directives(value)
        if "immutable" in directives:
            raise DeploymentCheckError(
                f"{url}: {header} must not mark the artifact immutable, "
                f"got {value or 'none'}"
            )
        if "no-store" in directives:
            continue
        ages: List[int] = []
        for directive in directives:
            match = CACHE_DIRECTIVE_RE.fullmatch(directive)
            if match:
                ages.append(int(match.group(2)))
        if not ages or any(age > ARTIFACT_CACHE_SECONDS for age in ages):
            raise DeploymentCheckError(
                f"{url}: {header} must be no-store or cache all max-age and "
                f"s-maxage values for at most {ARTIFACT_CACHE_SECONDS} "
                f"seconds, got {value or 'none'}"
            )


def _page_release(page: str, url: str) -> Tuple[str, List[str]]:
    """Validate and return the page digest and marked download hrefs once.

    The parser is deliberately shared by both checks: parsing twice could let
    the digest and links be read from different interpretations of the page.
    Duplicate attributes are rejected rather than resolved because browsers
    use the first value while a simple mapping would keep the last.
    """
    parser = _parse_page(page)
    if parser.duplicate_attributes:
        raise DeploymentCheckError(
            f"{url}: duplicate HTML attribute: {parser.duplicate_attributes[0]}"
        )
    if len(parser.digests) != 1:
        raise DeploymentCheckError(
            f"{url}: page must show exactly one release digest, "
            f"got {len(parser.digests)}"
        )
    digest = parser.digests[0].lower()
    if not SHA256_RE.fullmatch(digest):
        raise DeploymentCheckError(f"{url}: page release digest is not a SHA-256")
    marked: List[str] = []
    unmarked: List[str] = []
    for attrs in parser.anchors:
        href = attrs.get("href", "").strip()
        if "data-release-download" in attrs:
            if not href:
                raise DeploymentCheckError(f"{url}: marked download link has no href")
            marked.append(href)
            continue
        path = (
            urllib.parse.urlsplit(urllib.parse.urljoin(url, href)).path
            if href
            else ""
        )
        if "download" in attrs or ARTIFACT_PATH_RE.fullmatch(path):
            unmarked.append(href or "link without href")
    if unmarked:
        raise DeploymentCheckError(
            f"{url}: page has an unmarked download link: {unmarked[0]}"
        )
    return digest, marked


def _manifest_digest(body: bytes, url: str) -> str:
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise DeploymentCheckError(f"{url}: checksum file is not UTF-8") from exc
    matches: List[str] = []
    for line in text.splitlines():
        parts = line.strip().split()
        if not parts:
            continue
        names = [
            part[1:] if part.startswith("*") else part
            for part in parts[1:]
        ]
        if ARTIFACT_NAME not in names:
            continue
        if len(parts) != 2:
            raise DeploymentCheckError(
                f"{url}: malformed {ARTIFACT_NAME} checksum entry"
            )
        matches.append(parts[0])
    if len(matches) != 1 or not SHA256_RE.fullmatch(matches[0]):
        raise DeploymentCheckError(
            f"{url}: checksum file must name exactly one SHA-256 for {ARTIFACT_NAME}"
        )
    return matches[0]


def verify_bundle_release(
    bundle: Path,
    *,
    public_keys: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Verify a staged bundle exactly as release staging would.

    ``stage_site_release.verify_bundle`` owns bundle validity: the signed
    manifest and ZIP bytes, ``SHA256SUMS``, the deploy files and the upload
    limits.  It also returns the deployment record it checked inside the
    bundle's ``assetsDirectory``, and that exact record is used here.

    The key comes from ``offgrid/release_keys.py`` unless *public_keys* is
    supplied for a focused test.  No key is fetched from the network.
    """
    try:
        report, deployment = stage_site_release.verify_bundle(
            Path(bundle), public_keys=public_keys
        )
    except stage_site_release.SiteBundleError as exc:
        raise DeploymentCheckError(f"bundle verification failed: {exc}") from exc
    return {"deployment": deployment, "release": report.as_dict()}


def check_deployment(
    base_url: str,
    expected: Mapping[str, Any],
    *,
    timeout: float = 20.0,
) -> Dict[str, Any]:
    """Verify the signed bundle, page, checksums, redirect, cache and bytes."""
    try:
        want = site_provenance.validate(expected)
    except site_provenance.ProvenanceError as exc:
        raise DeploymentCheckError(f"invalid expected provenance: {exc}") from exc

    version_url = _endpoint(base_url, "version")
    payload, headers = _fetch_bytes(
        version_url,
        accept="application/json",
        timeout=timeout,
        limit=MAX_VERSION_BYTES,
    )
    content_type = headers.get("content-type", "").lower()
    if "application/json" not in content_type:
        raise DeploymentCheckError(
            f"{version_url}: expected application/json, got {content_type or 'none'}"
        )
    _require_no_store(version_url, headers, "/version")
    try:
        live_data = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise DeploymentCheckError(f"{version_url}: invalid JSON: {exc}") from exc
    try:
        live = site_provenance.validate(live_data)
        site_provenance.compare(want, live)
    except site_provenance.ProvenanceError as exc:
        raise DeploymentCheckError(str(exc)) from exc

    expected_name = site_provenance.artifact_name(want["artifact_sha256"])
    expected_url = _endpoint(base_url, expected_name)

    page_url = _endpoint(base_url, "")
    page_payload, page_headers = _fetch_bytes(
        page_url,
        accept="text/html",
        timeout=timeout,
        limit=MAX_PAGE_BYTES,
    )
    page_type = page_headers.get("content-type", "").lower()
    if "text/html" not in page_type:
        raise DeploymentCheckError(
            f"{page_url}: expected text/html, got {page_type or 'none'}"
        )
    _require_no_store(page_url, page_headers, "the release page")
    try:
        page = page_payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise DeploymentCheckError(f"{page_url}: page is not UTF-8") from exc
    page_digest, marked = _page_release(page, page_url)
    if page_digest != want["artifact_sha256"]:
        raise DeploymentCheckError(
            f"{page_url}: page digest {page_digest} does not match "
            f"{want['artifact_sha256']}"
        )
    if len(marked) < MIN_PAGE_DOWNLOADS:
        raise DeploymentCheckError(
            f"{page_url}: expected at least {MIN_PAGE_DOWNLOADS} marked download "
            f"links, got {len(marked)}"
        )
    for href in marked:
        target = urllib.parse.urljoin(page_url, href)
        if target != expected_url:
            raise DeploymentCheckError(
                f"{page_url}: download link {href} resolves to {target}, "
                f"expected {expected_url}"
            )

    manifest_url = _endpoint(base_url, "SHA256SUMS")
    manifest_payload, manifest_headers = _fetch_bytes(
        manifest_url,
        accept="text/plain",
        timeout=timeout,
        limit=MAX_MANIFEST_BYTES,
    )
    manifest_type = manifest_headers.get("content-type", "").lower()
    if "text/plain" not in manifest_type:
        raise DeploymentCheckError(
            f"{manifest_url}: expected text/plain, got {manifest_type or 'none'}"
        )
    _require_no_store(manifest_url, manifest_headers, "SHA256SUMS")
    manifest_digest = _manifest_digest(manifest_payload, manifest_url)
    if manifest_digest != want["artifact_sha256"]:
        raise DeploymentCheckError(
            f"{manifest_url}: digest {manifest_digest} does not match "
            f"{want['artifact_sha256']}"
        )

    stable_url = _endpoint(base_url, ARTIFACT_NAME)
    target, redirect_headers = _redirect_target(stable_url, timeout)
    _require_no_store(stable_url, redirect_headers, "the stable download redirect")
    if target != expected_url:
        raise DeploymentCheckError(
            f"{stable_url}: redirects to {target}, expected {expected_url}"
        )
    digest, artifact_headers = _artifact_digest(target, timeout)
    _require_bounded_artifact_cache(target, artifact_headers)
    if digest != want["artifact_sha256"]:
        raise DeploymentCheckError(
            f"{target}: artifact SHA-256 {digest} does not match "
            f"{want['artifact_sha256']}"
        )

    return {
        "ok": True,
        "url": version_url,
        "version": live,
        "page_url": page_url,
        "page_downloads": len(marked),
        "artifact_url": target,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=PRODUCTION_URL, help="production site URL")
    parser.add_argument(
        "--bundle",
        default=DEFAULT_BUNDLE,
        help="staged site bundle containing the signed release and deployment.json",
    )
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--json", action="store_true", help="machine-readable result")
    args = parser.parse_args(argv)

    try:
        verified = verify_bundle_release(Path(args.bundle))
        result = check_deployment(
            args.url, verified["deployment"], timeout=args.timeout
        )
        result["release"] = verified["release"]
        result["release_verified"] = True
    except (
        DeploymentCheckError,
        site_provenance.ProvenanceError,
        OSError,
        ValueError,
    ) as exc:
        print(f"deployment check failed: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        version = result["version"]
        signed = result["release"]
        print(f"verified signed release {signed['tag']} (key {signed['key_id']})")
        print(f"verified production deployment at {result['url']}")
        print(f"  commit:          {version['commit']}")
        print(f"  artifact sha256: {version['artifact_sha256']}")
        print(f"  deploy id:       {version['deploy_id']}")
        print(f"  deployed at:     {version['deployed_at']}")
        print(
            f"  signed artifact: {signed['artifact']} "
            f"({signed['artifact_size']} bytes)"
        )
        print(
            f"  page:            {result['page_url']} "
            f"({result['page_downloads']} digest-bound downloads)"
        )
        print(f"  artifact:        {result['artifact_url']} (short cache)")
        print("  production ZIP digest matched")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
