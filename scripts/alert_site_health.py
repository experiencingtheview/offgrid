#!/usr/bin/env python3
"""Run one post-deploy synthetic check for the portable download.

This is deliberately not an uptime monitor.  It makes one page request, one
stable GET and HEAD request, one provenance request, one checksum request, and
one artifact HEAD request from the machine that runs the deploy.  If the edge
omits Content-Length on that HEAD response, it makes one header-only GET
request to read the same size metadata.  It records a small metrics object and
exits non-zero when the page or stable redirect returns 503, or when the page
digest, stable target, checksum, artifact size or content type disagrees with
the live release provenance.

The page, checksum, redirect, and artifact size rules come from
``scripts.site_release_rules``.  The signed deployment checker uses the same
rules, so the two checks cannot drift.  The checker still downloads and hashes
the ZIP; this probe uses HEAD metadata only and does not use an ETag as a byte
proof.

The Worker also emits one JSON log line for these failures.  There is no
multi-region monitor, database, or external alert service.

Run after a production deploy:

    python3 scripts/alert_site_health.py --json
    python3 scripts/alert_site_health.py --require-validator --output build/site-health.json

Exit status is 0 only when no alert is raised.  With --require-validator, a
partial validator match is also an alert.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import site_provenance  # noqa: E402
from scripts.site_release_rules import (  # noqa: E402
    MIN_PAGE_DOWNLOADS,
    REDIRECT_CODE,
    ReleaseValidationError,
    artifact_content_type_match,
    artifact_size_match,
    manifest_digest,
    page_link_digests,
    parse_page_release,
    redirect_target,
    require_min_downloads,
    resolve_page_links,
    same_origin,
)

PRODUCTION_URL = "https://site-936361bbc8d4492da54f8727d27c6b06.freebuff.page"
MAX_VERSION_BYTES = 32 * 1024
MAX_PAGE_BYTES = 512 * 1024
MAX_MANIFEST_BYTES = 64 * 1024


class AlertCheckError(RuntimeError):
    """The synthetic probe could not complete."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Return redirect responses instead of following them."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


def _endpoint(base_url: str, path: str) -> str:
    parsed = urllib.parse.urlparse(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise AlertCheckError(f"not an http(s) deployment URL: {base_url!r}")
    return urllib.parse.urljoin(base_url.rstrip("/") + "/", path.lstrip("/"))


def _headers_of(response: Any) -> Dict[str, str]:
    return {
        str(name).lower(): str(value)
        for name, value in (response.headers or {}).items()
    }


def _fetch(
    url: str,
    *,
    accept: str,
    timeout: float,
    limit: int,
    method: str = "GET",
    read_body: bool = True,
) -> Tuple[int, Dict[str, str], bytes]:
    request = urllib.request.Request(
        url,
        method=method,
        headers={
            "accept": accept,
            "cache-control": "no-cache",
            "user-agent": "OffGridSiteAlert/1.0",
        },
    )
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=timeout) as response:
            status = int(getattr(response, "status", 0) or 0)
            headers = _headers_of(response)
            body = response.read(limit + 1) if read_body else b""
    except urllib.error.HTTPError as exc:
        status = int(exc.code or 0)
        headers = _headers_of(exc)
        body = exc.read(limit + 1) if read_body else b""
        exc.close()
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise AlertCheckError(f"could not fetch {url}: {exc}") from exc
    if read_body and len(body) > limit:
        if status >= 400:
            # Status and headers are enough for an error response; do not let
            # an oversized proxy error page hide a 503 metric.
            body = b""
        else:
            raise AlertCheckError(f"{url}: response exceeds {limit} bytes")
    return status, headers, body


def _json_body(body: bytes) -> Optional[Mapping[str, Any]]:
    try:
        value = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    return value if isinstance(value, Mapping) else None


def _redirect_state(
    url: str, status: int, headers: Mapping[str, str]
) -> Tuple[Optional[str], Optional[str]]:
    """Return a redirect's full target, or a rule error."""
    try:
        return redirect_target(url, status, headers), None
    except ReleaseValidationError as exc:
        return None, str(exc)


def check_site_health(base_url: str, *, timeout: float = 10.0) -> Dict[str, Any]:
    """Return a compact alert result for one deploy probe."""
    version_url = _endpoint(base_url, "version")
    page_url = _endpoint(base_url, "")
    stable_url = _endpoint(base_url, site_provenance.STABLE_ARTIFACT)
    manifest_url = _endpoint(base_url, "SHA256SUMS")

    version_status, _, version_body = _fetch(
        version_url,
        accept="application/json",
        timeout=timeout,
        limit=MAX_VERSION_BYTES,
    )
    version = _json_body(version_body) if version_status == 200 else None
    expected = version.get("artifact_sha256") if version else None
    expected_ok = (
        isinstance(expected, str)
        and bool(site_provenance.SHA256_RE.fullmatch(expected))
    )
    expected_size = version.get("artifact_size") if expected_ok and version else None
    expected_path = (
        f"/{site_provenance.artifact_name(expected)}" if expected_ok else ""
    )
    expected_url = _endpoint(base_url, expected_path.lstrip("/")) if expected_path else ""

    page_status, page_headers, page_body = _fetch(
        page_url,
        accept="text/html",
        timeout=timeout,
        limit=MAX_PAGE_BYTES,
    )
    page_digest: Optional[str] = None
    page_links: list[str] = []
    page_links_match: Optional[bool] = None
    page_error: Optional[str] = None
    if page_status == 200:
        try:
            page_digest, page_links = parse_page_release(
                page_body.decode("utf-8"),
                page_url,
            )
            require_min_downloads(page_url, page_links, MIN_PAGE_DOWNLOADS)
        except UnicodeDecodeError:
            page_error = f"{page_url}: page is not UTF-8"
        except ReleaseValidationError as exc:
            page_error = str(exc)

    stable_status, stable_headers, _ = _fetch(
        stable_url,
        accept="application/zip",
        timeout=timeout,
        limit=1024,
        read_body=False,
    )
    stable_location = stable_headers.get("location", "")
    stable_target, stable_error = _redirect_state(
        stable_url, stable_status, stable_headers
    )
    stable_path = (
        urllib.parse.urlsplit(stable_target).path if stable_target else None
    )
    stable_same_origin = (
        same_origin(stable_url, stable_target) if stable_target else False
    )

    stable_head_status, stable_head_headers, _ = _fetch(
        stable_url,
        accept="application/zip",
        timeout=timeout,
        limit=1024,
        method="HEAD",
        read_body=False,
    )
    stable_head_location = stable_head_headers.get("location", "")
    stable_head_target, stable_head_error = _redirect_state(
        stable_url, stable_head_status, stable_head_headers
    )
    stable_head_path = (
        urllib.parse.urlsplit(stable_head_target).path
        if stable_head_target
        else None
    )
    stable_head_same_origin = (
        same_origin(stable_url, stable_head_target) if stable_head_target else False
    )

    manifest_status, _, manifest_body = _fetch(
        manifest_url,
        accept="text/plain",
        timeout=timeout,
        limit=MAX_MANIFEST_BYTES,
    )
    manifest_sha: Optional[str] = None
    manifest_error: Optional[str] = None
    if manifest_status == 200:
        try:
            manifest_sha = manifest_digest(manifest_body, manifest_url)
        except ReleaseValidationError as exc:
            manifest_error = str(exc)

    artifact_status = 0
    artifact_headers: Dict[str, str] = {}
    if expected_path:
        artifact_url = _endpoint(base_url, expected_path.lstrip("/"))
        artifact_status, artifact_headers, _ = _fetch(
            artifact_url,
            accept="application/zip",
            timeout=timeout,
            limit=1024,
            method="HEAD",
            read_body=False,
        )
        if (
            artifact_status == 200
            and expected_ok
            and site_provenance.valid_artifact_size(expected_size)
            and not artifact_headers.get("content-length", "").strip()
        ):
            get_status, get_headers, _ = _fetch(
                artifact_url,
                accept="application/zip",
                timeout=timeout,
                limit=1024,
                read_body=False,
            )
            if get_status == 200:
                if get_headers.get("content-length", "").strip():
                    artifact_headers = get_headers
            else:
                artifact_status = get_status

    alerts = []

    def alert(kind: str, detail: str) -> None:
        alerts.append({"kind": kind, "severity": "critical", "detail": detail})

    if not expected_ok:
        alert(
            "version_unavailable",
            f"/version returned {version_status} or no artifact_sha256",
        )

    if page_status == 503:
        reason = page_headers.get("x-offgrid-reason", "unavailable")
        alert("page_503", f"page returned 503 (reason={reason})")
    elif page_status != 200:
        alert("page_unavailable", f"page returned {page_status}")
    elif page_error:
        page_links_match = False
        alert("validator_mismatch", page_error)

    if stable_status == 503:
        reason = stable_headers.get("x-offgrid-reason", "unavailable")
        alert("stable_503", f"stable redirect returned 503 (reason={reason})")
    elif stable_status != REDIRECT_CODE:
        alert("stable_unavailable", f"stable redirect returned {stable_status}")
    elif stable_error:
        alert("validator_mismatch", stable_error)

    if stable_head_status == 503:
        reason = stable_head_headers.get("x-offgrid-reason", "unavailable")
        alert(
            "stable_head_503",
            f"stable HEAD returned 503 (reason={reason})",
        )
    elif stable_head_status != REDIRECT_CODE:
        alert(
            "stable_head_unavailable",
            f"stable HEAD returned {stable_head_status}",
        )
    elif stable_head_error:
        alert("validator_mismatch", stable_head_error)

    if manifest_status != 200:
        alert("manifest_unavailable", f"SHA256SUMS returned {manifest_status}")
    elif manifest_error:
        alert("validator_mismatch", manifest_error)

    if (
        expected_ok
        and page_status == 200
        and page_error is None
        and page_digest != expected
    ):
        alert(
            "validator_mismatch",
            f"page digest {page_digest or 'missing'} does not match {expected}",
        )

    if page_status == 200 and page_digest is not None and page_error is None:
        if expected_ok:
            page_links_match = set(resolve_page_links(page_url, page_links)) == {
                expected_url
            }
            if not page_links_match:
                alert(
                    "validator_mismatch",
                    "page has a download link that does not match the release",
                )

    if (
        stable_status == REDIRECT_CODE
        and stable_error is None
        and expected_path
        and stable_target != expected_url
    ):
        alert(
            "validator_mismatch",
            f"stable target {stable_target or 'missing'} does not match {expected_url}",
        )

    if (
        stable_head_status == REDIRECT_CODE
        and stable_head_error is None
        and expected_path
        and stable_head_target != expected_url
    ):
        alert(
            "validator_mismatch",
            f"stable HEAD target {stable_head_target or 'missing'} does not match {expected_url}",
        )

    if (
        expected_ok
        and manifest_status == 200
        and manifest_error is None
        and manifest_sha != expected
    ):
        alert(
            "validator_mismatch",
            f"manifest digest {manifest_sha or 'missing'} does not match {expected}",
        )

    artifact_size_ok: Optional[bool] = None
    if expected_ok and not site_provenance.valid_artifact_size(expected_size):
        artifact_size_ok = False
        alert(
            "validator_mismatch",
            "/version artifact_size is missing or invalid",
        )
    artifact_content_type_ok: Optional[bool] = None
    artifact_content_type = artifact_headers.get("content-type", "")
    if artifact_status == 503:
        alert(
            "artifact_503",
            f"artifact request returned 503 (reason={artifact_headers.get('x-offgrid-reason', 'unavailable')})",
        )
    elif expected_path and artifact_status != 200:
        alert("artifact_unavailable", f"artifact request returned {artifact_status}")
    elif expected_path:
        artifact_content_type_ok = artifact_content_type_match(artifact_headers)
        if artifact_content_type_ok is False:
            alert(
                "validator_mismatch",
                f"artifact content-type {artifact_content_type} is not application/zip",
            )
        if expected_ok and site_provenance.valid_artifact_size(expected_size):
            artifact_size_ok = artifact_size_match(
                artifact_headers, expected_size
            )
            if artifact_size_ok is False:
                alert(
                    "validator_mismatch",
                    f"artifact size {artifact_headers.get('content-length', 'missing')} "
                    f"does not match {expected_size}",
                )

    validator_match: Optional[bool] = None
    if (
        expected_ok
        and page_status == 200
        and stable_status == REDIRECT_CODE
        and stable_head_status == REDIRECT_CODE
        and manifest_status == 200
        and artifact_status == 200
    ):
        checks = (
            page_digest == expected,
            page_links_match,
            stable_target == expected_url,
            stable_head_target == expected_url,
            manifest_sha == expected,
            artifact_size_ok,
            artifact_content_type_ok,
        )
        if any(check is False for check in checks):
            validator_match = False
        elif all(check is True for check in checks):
            validator_match = True
        else:
            # The edge can omit Content-Length or a media type.  Do not claim
            # a complete validator match when a published check was not made.
            validator_match = None

    metrics = {
        "checks": 5 + (1 if expected_path else 0),
        "failures": len(alerts),
        "page_status": page_status,
        "stable_status": stable_status,
        "stable_head_status": stable_head_status,
        "artifact_status": artifact_status,
        "page_503": int(page_status == 503),
        "stable_503": int(stable_status == 503),
        "stable_head_503": int(stable_head_status == 503),
        "artifact_503": int(artifact_status == 503),
        "artifact_size_match": artifact_size_ok,
        "artifact_content_type_match": artifact_content_type_ok,
        "page_links_match": page_links_match,
        "validator_match": validator_match,
        "validator_mismatch": int(
            any(item["kind"] == "validator_mismatch" for item in alerts)
        ),
    }

    return {
        "schema": "offgrid.site-health-alert/1",
        "ok": not alerts,
        "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "url": _endpoint(base_url, ""),
        "metrics": metrics,
        "alerts": alerts,
        "expected_artifact_sha256": expected if expected_ok else None,
        "page": {
            "status": page_status,
            "digest": page_digest,
            "links": page_link_digests(page_url, page_links),
            "links_match": page_links_match,
            "reason": page_headers.get("x-offgrid-reason"),
        },
        "stable": {
            "status": stable_status,
            "location": stable_location,
            "target": stable_target,
            "path": stable_path,
            "same_origin": stable_same_origin,
            "reason": stable_headers.get("x-offgrid-reason"),
            "head_status": stable_head_status,
            "head_location": stable_head_location,
            "head_target": stable_head_target,
            "head_path": stable_head_path,
            "head_same_origin": stable_head_same_origin,
            "head_reason": stable_head_headers.get("x-offgrid-reason"),
        },
        "manifest": {
            "status": manifest_status,
            "digest": manifest_sha,
        },
        "artifact": {
            "status": artifact_status,
            "size_match": artifact_size_ok,
            "content_type": artifact_content_type,
            "content_type_match": artifact_content_type_ok,
        },
    }


def _format_human(result: Mapping[str, Any]) -> str:
    metrics = result["metrics"]
    lines = [
        f"site health: {'OK' if result['ok'] else 'ALERT'}",
        (
            f"  page={metrics['page_status']} stable={metrics['stable_status']} "
            f"validator={metrics['validator_match']}"
        ),
        (
            f"  failures={metrics['failures']} page_503={metrics['page_503']} "
            f"stable_503={metrics['stable_503']} "
            f"validator_mismatch={metrics['validator_mismatch']}"
        ),
    ]
    for item in result["alerts"]:
        lines.append(f"  [{item['severity']}] {item['kind']}: {item['detail']}")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=PRODUCTION_URL, help="deployed site URL")
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--json", action="store_true", help="machine-readable result")
    parser.add_argument("--output", help="write the metrics JSON to this path")
    parser.add_argument(
        "--require-validator",
        action="store_true",
        help="fail unless validator_match is true",
    )
    args = parser.parse_args(argv)

    try:
        result = check_site_health(args.url, timeout=args.timeout)
    except AlertCheckError as exc:
        print(f"site alert failed: {exc}", file=sys.stderr)
        return 2

    if args.require_validator and result["metrics"]["validator_match"] is not True:
        result["ok"] = False
        result["alerts"].append(
            {
                "kind": "validator_incomplete",
                "severity": "critical",
                "detail": "validator_match is not true; a published validator check is incomplete",
            }
        )
        result["metrics"]["failures"] = len(result["alerts"])
        result["metrics"]["validator_incomplete"] = 1

    if args.output:
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(result, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(_format_human(result))
    if not result["ok"]:
        for item in result["alerts"]:
            print(f"ALERT {item['kind']}: {item['detail']}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
