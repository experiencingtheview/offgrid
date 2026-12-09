#!/usr/bin/env python3
"""Release rules shared by the signed checker and the post-deploy probe.

The page digest and download links, ``SHA256SUMS`` entry, stable redirect, and
artifact size have one owner and are used by both the signed checker and the
health probe.  Network requests stay in the callers: the checker downloads and
hashes the ZIP, while the health probe uses HEAD metadata only.
"""

from __future__ import annotations

import re
import urllib.parse
from html.parser import HTMLParser
from typing import Any, Dict, List, Mapping, Optional, Tuple

from scripts import site_provenance

REDIRECT_CODE = 307
MIN_PAGE_DOWNLOADS = 3
ARTIFACT_PATH_RE = re.compile(r"^/offgrid-portable(?:-[^/]+)?\.zip$")
SHA256_RE = site_provenance.SHA256_RE
STABLE_ARTIFACT = site_provenance.STABLE_ARTIFACT


class ReleaseValidationError(RuntimeError):
    """A release page, checksum, redirect, or artifact header is invalid."""


class _PageParser(HTMLParser):
    """Collect anchors and release digest text with HTML attribute parsing."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.anchors: List[Dict[str, str]] = []
        self.digests: List[str] = []
        self.duplicate_attributes: List[str] = []
        self._digest_parts: Optional[List[str]] = None

    def handle_starttag(
        self, tag: str, attrs: List[Tuple[str, Optional[str]]]
    ) -> None:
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


def parse_page_release(page: str, url: str) -> Tuple[str, List[str]]:
    """Return the page digest and marked download hrefs once.

    Duplicate attributes are rejected rather than resolved because browsers
    use the first value while a simple mapping would keep the last.
    """
    parser = _parse_page(page)
    if parser.duplicate_attributes:
        raise ReleaseValidationError(
            f"{url}: duplicate HTML attribute: {parser.duplicate_attributes[0]}"
        )
    if len(parser.digests) != 1:
        raise ReleaseValidationError(
            f"{url}: page must show exactly one release digest, "
            f"got {len(parser.digests)}"
        )
    digest = parser.digests[0].lower()
    if not SHA256_RE.fullmatch(digest):
        raise ReleaseValidationError(f"{url}: page release digest is not a SHA-256")
    marked: List[str] = []
    unmarked: List[str] = []
    for attrs in parser.anchors:
        href = attrs.get("href", "").strip()
        if "data-release-download" in attrs:
            if not href:
                raise ReleaseValidationError(
                    f"{url}: marked download link has no href"
                )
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
        raise ReleaseValidationError(
            f"{url}: page has an unmarked download link: {unmarked[0]}"
        )
    return digest, marked


def require_min_downloads(
    url: str, marked: List[str], minimum: int = MIN_PAGE_DOWNLOADS
) -> None:
    """Require the page to keep the expected number of marked downloads."""
    if len(marked) < minimum:
        raise ReleaseValidationError(
            f"{url}: expected at least {minimum} marked download "
            f"links, got {len(marked)}"
        )


def manifest_digest(body: bytes, url: str) -> str:
    """Return the single SHA-256 for the stable artifact in ``SHA256SUMS``."""
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ReleaseValidationError(f"{url}: checksum file is not UTF-8") from exc
    matches: List[str] = []
    for line in text.splitlines():
        parts = line.strip().split()
        if not parts:
            continue
        names = [
            part[1:] if part.startswith("*") else part
            for part in parts[1:]
        ]
        if STABLE_ARTIFACT not in names:
            continue
        if len(parts) != 2:
            raise ReleaseValidationError(
                f"{url}: malformed {STABLE_ARTIFACT} checksum entry"
            )
        matches.append(parts[0])
    if len(matches) != 1 or not SHA256_RE.fullmatch(matches[0]):
        raise ReleaseValidationError(
            f"{url}: checksum file must name exactly one SHA-256 for "
            f"{STABLE_ARTIFACT}"
        )
    return matches[0]


def redirect_target(
    url: str, status: int, headers: Mapping[str, str]
) -> str:
    """Return the 307 target for *url*, or raise a rule error."""
    if status != REDIRECT_CODE:
        raise ReleaseValidationError(
            f"{url}: expected a {REDIRECT_CODE} redirect to the digest-named "
            f"artifact, got HTTP {status}"
        )
    location = headers.get("location", "")
    if not location:
        raise ReleaseValidationError(f"{url}: redirect has no Location header")
    target = urllib.parse.urljoin(url, location)
    parsed = urllib.parse.urlparse(target)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ReleaseValidationError(
            f"{url}: redirects to an unusable URL: {location!r}"
        )
    return target


def same_origin(left: str, right: str) -> bool:
    """Return True when two URLs use the same scheme and host."""
    first = urllib.parse.urlparse(left)
    second = urllib.parse.urlparse(right)
    return (
        first.scheme == second.scheme
        and first.netloc == second.netloc
    )


def media_type(headers: Mapping[str, str]) -> str:
    """Return a lower-case HTTP media type without parameters."""
    value = headers.get("content-type", "").lower()
    return value.split(";", 1)[0].strip()


def require_zip_content_type(url: str, headers: Mapping[str, str]) -> None:
    """Require the artifact response to describe a ZIP file."""
    value = headers.get("content-type", "")
    kind = media_type(headers)
    if kind != "application/zip":
        raise ReleaseValidationError(
            f"{url}: expected application/zip, got {value or 'none'}"
        )


def artifact_content_type_match(headers: Mapping[str, str]) -> Optional[bool]:
    """Return whether the artifact media type is ZIP, or None when absent."""
    kind = media_type(headers)
    if not kind:
        return None
    return kind == "application/zip"


def artifact_size_match(
    headers: Mapping[str, str], expected: Any
) -> Optional[bool]:
    """Compare a HEAD Content-Length with the release size.

    None means the response did not publish a size, so the check is incomplete
    rather than a mismatch.  A present but malformed or non-positive size is a
    mismatch.
    """
    if not site_provenance.valid_artifact_size(expected):
        return False
    raw = headers.get("content-length", "").strip()
    if not raw:
        return None
    try:
        actual = int(raw)
    except ValueError:
        return False
    if not site_provenance.valid_artifact_size(actual):
        return False
    return actual == expected


def require_artifact_size(actual: int, expected: int, url: str) -> None:
    """Require the downloaded artifact byte count to equal the release size."""
    if actual != expected:
        raise ReleaseValidationError(
            f"{url}: artifact size {actual} does not match "
            f"the release size {expected}"
        )


def resolve_page_links(page_url: str, links: List[str]) -> List[str]:
    """Resolve marked page links to absolute URLs in page order."""
    return [urllib.parse.urljoin(page_url, href) for href in links]


def page_link_digests(page_url: str, links: List[str]) -> List[str]:
    """Return sorted content-addressed digests from marked page links."""
    digests = set()
    for href in links:
        name = urllib.parse.urlsplit(
            urllib.parse.urljoin(page_url, href)
        ).path.rsplit("/", 1)[-1]
        match = site_provenance.ARTIFACT_RE.fullmatch(name)
        if match:
            digests.add(match.group(1))
    return sorted(digests)
