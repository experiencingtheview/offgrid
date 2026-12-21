"""Build a safe, local "What changed" page from the bundled CHANGELOG.md.

The module reads only a local changelog file.  It never uses the network, a
model, or the workspace state.  Output is deterministic and JSON-ready: plain
text and Markdown are bounded, control characters are removed, and a missing
or malformed changelog returns ``ok=False`` with a short error instead of
raising.

Source resolution follows the rest of OffGrid: an explicit root wins, then the
source checkout, package folder, installed ``share/offgrid`` assets, package
folder for wheel installs, and the folder beside a ``.pyz`` or command script.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import __version__, _bundle
from .path_safety import is_link_like

SCHEMA = "offgrid.whats-new/1"
CHANGELOG_NAME = "CHANGELOG.md"
DEFAULT_VERSIONS = 3
MAX_VERSIONS = 10
MAX_ENTRIES_PER_VERSION = 200
MAX_TOTAL_ENTRIES = 400
MAX_ENTRY_CHARS = 2400
MAX_ENTRY_MARKDOWN_CHARS = 3000
MAX_MARKDOWN_CHARS = 140000
MAX_TEXT_CHARS = 100000
MAX_CHANGELOG_BYTES = 2_000_000
MAX_VERSION_CHARS = 80
MAX_DATE_CHARS = 80
MAX_HEADING_CHARS = 200
MAX_GROUP_CHARS = 60
MAX_TITLE_CHARS = 180
MAX_PATH_CHARS = 1024
MAX_ERROR_CHARS = 500

_VERSION_HEADING_RE = re.compile(
    r"^##\s+\[?(?P<version>[^\]\s]+)\]?(?:\s+-\s+(?P<date>.+?))?\s*$"
)
_GROUP_HEADING_RE = re.compile(r"^###\s+(?P<name>.+?)(?:\s+#+)?\s*$")
_BULLET_RE = re.compile(r"^[-*+]\s+(?P<text>.*)$")
_FENCE_RE = re.compile(r"^[ \t]{0,3}(?P<fence>`{3,}|~{3,})(?P<info>.*)$")
_ANSI_RE = re.compile(
    r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\)|[@-_])"
)
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_HTML_TAG_RE = re.compile(
    r"</?(?:script|style|iframe|object|embed|svg|math|link|meta|form|input|"
    r"button|textarea|select|option|img|video|audio|source|canvas|template)"
    r"\b[^>]*>",
    re.IGNORECASE,
)
_BOLD_RE = re.compile(r"\*\*([^*]+?)\*\*")
_ITALIC_RE = re.compile(r"(?<![\w*])\*(?=\S)(.+?)(?<=\S)\*(?![\w*])")

_KNOWN_GROUPS = {
    "added": "Added",
    "changed": "Changed",
    "fixed": "Fixed",
}
_REASON_ORDER = ("versions", "entries", "entry_chars", "markdown", "text")


def _fence_step(
    line: str, fence: Optional[Tuple[str, int]]
) -> Optional[Tuple[str, int]]:
    """Track a Markdown code fence so headings inside code are ignored."""
    if fence is None:
        match = _FENCE_RE.match(line)
        if match:
            marker = match.group("fence")
            return marker[0], len(marker)
        return None
    marker, length = fence
    stripped = line.strip()
    if len(stripped) >= length and set(stripped) == {marker}:
        return None
    return fence


def _sanitize_markdown(value: Any) -> str:
    """Remove terminal escapes and control characters from Markdown."""
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n")
    text = _ANSI_RE.sub("", text)
    text = _CONTROL_RE.sub("", text)
    text = _COMMENT_RE.sub(" ", text)
    text = _HTML_TAG_RE.sub("", text)
    return text.replace("\t", "    ")


def _bound(text: str, limit: int) -> Tuple[str, bool]:
    """Return *text* at or below *limit* characters and whether it was cut."""
    if limit <= 0:
        return "", bool(text)
    if len(text) <= limit:
        return text, False
    if limit <= 3:
        return text[:limit], True
    cut = text[: limit - 3].rstrip()
    if not cut:
        cut = text[: limit - 3]
    return cut + "...", True


def _safe_single_line(value: Any, limit: int) -> str:
    """Clean a value to one bounded line without Markdown changes."""
    text = " ".join(_sanitize_markdown(value).split())
    text, _ = _bound(text, limit)
    return text


def _markdown_to_plain(value: Any) -> str:
    """Convert simple inline Markdown to plain text for terminal/UI text."""
    text = _sanitize_markdown(value)
    text = _COMMENT_RE.sub(" ", text)
    text = _HTML_TAG_RE.sub("", text)
    text = _IMAGE_RE.sub(r"\1", text)
    text = _LINK_RE.sub(r"\1", text)
    text = text.replace("`", "")
    text = _BOLD_RE.sub(r"\1", text)
    text = _ITALIC_RE.sub(r"\1", text)
    return " ".join(text.split())


def _plain_single_line(value: Any, limit: int) -> str:
    text, _ = _bound(_markdown_to_plain(value), limit)
    return text


def _clean_path(value: Any) -> str:
    return _safe_single_line(value, MAX_PATH_CHARS)


def _version_key(value: Any) -> str:
    text = _safe_single_line(value, MAX_VERSION_CHARS).casefold()
    if text.startswith("v") and len(text) > 1 and text[1].isdigit():
        text = text[1:]
    return text


def _limits(version_limit: int) -> Dict[str, int]:
    return {
        "versions": int(version_limit),
        "max_versions": MAX_VERSIONS,
        "entries_per_version": MAX_ENTRIES_PER_VERSION,
        "total_entries": MAX_TOTAL_ENTRIES,
        "entry_chars": MAX_ENTRY_CHARS,
        "entry_markdown_chars": MAX_ENTRY_MARKDOWN_CHARS,
        "markdown_chars": MAX_MARKDOWN_CHARS,
        "text_chars": MAX_TEXT_CHARS,
        "changelog_bytes": MAX_CHANGELOG_BYTES,
    }


def _failure(
    message: str,
    *,
    limits: Dict[str, int],
    source: str = "",
    requested: str = "",
    available_version_count: int = 0,
) -> Dict[str, Any]:
    error, _ = _bound(_safe_single_line(message, MAX_ERROR_CHARS), MAX_ERROR_CHARS)
    return {
        "ok": False,
        "schema": SCHEMA,
        "version": "",
        "requested_version": _safe_single_line(requested, MAX_VERSION_CHARS),
        "title": "What changed in OffGrid",
        "app_version": str(__version__),
        "source": source,
        "versions": [],
        "available_version_count": max(0, int(available_version_count)),
        "included_versions": 0,
        "omitted_versions": 0,
        "sections": [],
        "entries": [],
        "entry_count": 0,
        "counts": {},
        "markdown": "",
        "text": "",
        "truncated": False,
        "truncated_reasons": [],
        "limits": dict(limits),
        "error": error or "the changelog could not be read",
    }


def _candidate_changelogs() -> List[Path]:
    """List plausible CHANGELOG.md paths in a stable, deduplicated order."""
    roots: List[Path] = []
    for getter in (
        _bundle.source_root,
        _bundle.package_root,
        _bundle.installed_assets_root,
    ):
        try:
            found = getter()
        except Exception:  # noqa: BLE001 - keep looking for the local file
            found = None
        if found is not None:
            roots.append(Path(found))
    try:
        roots.append(Path(__file__).resolve().parent)
    except (OSError, RuntimeError, ValueError):
        pass
    try:
        argv0 = Path(sys.argv[0]).expanduser()
        if argv0.name:
            roots.append(argv0.resolve().parent)
    except (OSError, RuntimeError, ValueError):
        pass
    candidates: List[Path] = []
    seen = set()
    for root in roots:
        candidate = root / CHANGELOG_NAME
        key = os.path.normcase(os.path.abspath(str(candidate)))
        if key in seen:
            continue
        seen.add(key)
        candidates.append(candidate)
    return candidates


def _resolve_changelog(
    root: Optional[Any],
) -> Tuple[Optional[Path], str]:
    """Return the changelog path and a safe display string for that path."""
    if root is not None:
        try:
            base = Path(root).expanduser()
        except (TypeError, ValueError, OSError):
            return None, ""
        lower_name = base.name.casefold()
        if lower_name.endswith(".md"):
            candidate = base
        else:
            candidate = base / CHANGELOG_NAME
        display = _clean_path(candidate)
        try:
            if candidate.is_file():
                return candidate, display
        except OSError:
            pass
        return None, display
    for candidate in _candidate_changelogs():
        try:
            if candidate.is_file():
                return candidate, _clean_path(candidate)
        except OSError:
            continue
    return None, ""


def _split_version_sections(
    lines: Sequence[str],
) -> List[Dict[str, Any]]:
    """Split the changelog into version sections, ignoring code fences."""
    sections: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None
    fence: Optional[Tuple[str, int]] = None
    for line in lines:
        in_fence = fence is not None
        next_fence = _fence_step(line, fence)
        if not in_fence and line.startswith("## "):
            match = _VERSION_HEADING_RE.match(line)
            if match:
                cleaned = _sanitize_markdown(line)
                version = _safe_single_line(match.group("version"), MAX_VERSION_CHARS)
                date = _safe_single_line(match.group("date") or "", MAX_DATE_CHARS)
                heading = _safe_single_line(cleaned, MAX_HEADING_CHARS)
                current = {
                    "version": version,
                    "version_key": _version_key(version),
                    "date": date,
                    "heading": heading,
                    "lines": [cleaned],
                    "body": [],
                }
                sections.append(current)
                fence = next_fence
                continue
        if current is not None:
            cleaned = _sanitize_markdown(line)
            current["lines"].append(cleaned)
            current["body"].append(cleaned)
        fence = next_fence
    return sections


def _parse_entries(lines: Sequence[str]) -> List[Tuple[str, str]]:
    """Return ``(group, raw_markdown)`` entries from one version body."""
    entries: List[Tuple[str, str]] = []
    groups: Dict[str, str] = {}
    current_group = "General"
    current_lines: Optional[List[str]] = None
    fence: Optional[Tuple[str, int]] = None

    def group_for(raw: str) -> str:
        label = _plain_single_line(raw, MAX_GROUP_CHARS) or "General"
        key = label.casefold()
        label = _KNOWN_GROUPS.get(key, label)
        existing = groups.get(key)
        if existing is not None:
            return existing
        groups[key] = label
        return label

    def close_entry() -> None:
        nonlocal current_lines
        if current_lines is None:
            return
        raw = "\n".join(current_lines).strip()
        if raw:
            entries.append((current_group, raw))
        current_lines = None

    for line in lines:
        in_fence = fence is not None
        next_fence = _fence_step(line, fence)
        if not in_fence:
            if line.startswith("### "):
                close_entry()
                match = _GROUP_HEADING_RE.match(line)
                if match:
                    current_group = group_for(match.group("name"))
                fence = next_fence
                continue
            bullet = _BULLET_RE.match(line)
            if bullet:
                close_entry()
                current_lines = [bullet.group("text")]
                fence = next_fence
                continue
            if not line.strip():
                close_entry()
                fence = next_fence
                continue
            if current_lines is None:
                current_lines = [line.strip()]
            else:
                current_lines.append(line)
            fence = next_fence
            continue
        if current_lines is None:
            current_lines = [line]
        else:
            current_lines.append(line)
        fence = next_fence
    close_entry()
    return entries


def _bounded_entries(
    raw_entries: Sequence[Tuple[str, str]],
    per_section_limit: int,
    total_limit: int,
) -> Tuple[List[Dict[str, str]], int, List[str]]:
    """Make safe, bounded entry objects and report which limits were hit."""
    rows: List[Dict[str, str]] = []
    reasons: List[str] = []
    used = 0
    for index, (group, raw_markdown) in enumerate(raw_entries):
        if index >= per_section_limit or used >= total_limit:
            reasons.append("entries")
            break
        markdown, markdown_cut = _bound(
            raw_markdown, MAX_ENTRY_MARKDOWN_CHARS
        )
        text, text_cut = _bound(_markdown_to_plain(markdown), MAX_ENTRY_CHARS)
        if markdown_cut or text_cut:
            reasons.append("entry_chars")
        rows.append({"group": group, "text": text, "markdown": markdown})
        used += 1
    return rows, used, reasons


def recent_changes(
    root: Optional[Any] = None,
    *,
    version: Optional[str] = None,
    limit: int = DEFAULT_VERSIONS,
) -> Dict[str, Any]:
    """Return a bounded, JSON-ready summary of the local changelog.

    Args:
        root: Optional app directory, bundle directory, or direct path to a
            changelog file.  When omitted, OffGrid's standard asset and
            package roots are searched.
        version: Optional version label (for example ``"0.1.0"`` or
            ``"v0.1.0"``).  Without it, ``Unreleased`` (when present) and then
            the newest release sections are included, up to *limit* sections.
        limit: Maximum number of version sections when *version* is omitted.
            Must be a whole number from 1 to ``MAX_VERSIONS``.

    The result always contains the same keys.  Failures return ``ok=False``
    and a short ``error`` instead of raising.
    """
    if isinstance(limit, bool) or not isinstance(limit, int):
        return _failure(
            "limit must be a whole number between 1 and %d" % MAX_VERSIONS,
            limits=_limits(DEFAULT_VERSIONS),
        )
    if limit < 1 or limit > MAX_VERSIONS:
        return _failure(
            "limit must be between 1 and %d" % MAX_VERSIONS,
            limits=_limits(limit if 1 <= limit <= MAX_VERSIONS else DEFAULT_VERSIONS),
        )
    limits = _limits(limit)

    requested = ""
    requested_key = ""
    if version is not None:
        raw_version = str(version).strip()
        if not raw_version or len(raw_version) > MAX_VERSION_CHARS:
            return _failure(
                "version must be a non-empty label of at most %d characters"
                % MAX_VERSION_CHARS,
                limits=limits,
            )
        requested = _safe_single_line(raw_version, MAX_VERSION_CHARS)
        requested_key = _version_key(raw_version)
        if not requested or not requested_key:
            return _failure("version must be a non-empty label", limits=limits)

    source, source_text = _resolve_changelog(root)
    if source is None:
        if root is not None:
            message = "CHANGELOG.md was not found at " + (
                source_text or "the supplied root"
            )
        else:
            message = (
                "CHANGELOG.md was not found. Run OffGrid from a source checkout, "
                "a portable bundle, or an install with the CHANGELOG.md asset."
            )
        return _failure(
            message, limits=limits, source=source_text, requested=requested
        )

    try:
        if is_link_like(source):
            return _failure(
                "CHANGELOG.md must be a regular local file, not a link",
                limits=limits,
                source=source_text,
                requested=requested,
            )
        if not source.is_file():
            return _failure(
                "CHANGELOG.md is not a regular file",
                limits=limits,
                source=source_text,
                requested=requested,
            )
        size = source.stat().st_size
    except OSError as exc:
        return _failure(
            "could not read CHANGELOG.md: " + str(exc),
            limits=limits,
            source=source_text,
            requested=requested,
        )
    if size > MAX_CHANGELOG_BYTES:
        return _failure(
            "CHANGELOG.md is too large (%d bytes; limit is %d bytes)"
            % (size, MAX_CHANGELOG_BYTES),
            limits=limits,
            source=source_text,
            requested=requested,
        )
    try:
        raw_bytes = source.read_bytes()
    except OSError as exc:
        return _failure(
            "could not read CHANGELOG.md: " + str(exc),
            limits=limits,
            source=source_text,
            requested=requested,
        )
    if len(raw_bytes) > MAX_CHANGELOG_BYTES:
        return _failure(
            "CHANGELOG.md is too large; limit is %d bytes" % MAX_CHANGELOG_BYTES,
            limits=limits,
            source=source_text,
            requested=requested,
        )
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        return _failure(
            "CHANGELOG.md is not valid UTF-8 text",
            limits=limits,
            source=source_text,
            requested=requested,
        )
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    all_sections = _split_version_sections(text.split("\n"))
    available_count = len(all_sections)
    if not all_sections:
        return _failure(
            "CHANGELOG.md has no version sections",
            limits=limits,
            source=source_text,
            requested=requested,
        )

    if requested_key:
        chosen = next(
            (
                section
                for section in all_sections
                if section["version_key"] == requested_key
            ),
            None,
        )
        if chosen is None:
            return _failure(
                "CHANGELOG.md has no section for " + requested,
                limits=limits,
                source=source_text,
                requested=requested,
                available_version_count=available_count,
            )
        selected = [chosen]
        omitted_versions = 0
        canonical_requested = chosen["version"]
    else:
        selected = all_sections[:limit]
        omitted_versions = max(0, available_count - len(selected))
        canonical_requested = ""

    reasons = set()
    if omitted_versions:
        reasons.add("versions")

    sections: List[Dict[str, Any]] = []
    flat_entries: List[Dict[str, str]] = []
    counts: Dict[str, int] = {}
    markdown_parts: List[str] = []
    remaining_entries = MAX_TOTAL_ENTRIES
    for raw_section in selected:
        version_text = raw_section["version"]
        date_text = raw_section["date"]
        section_title = version_text + (" - " + date_text if date_text else "")
        section_title, _ = _bound(
            _safe_single_line(section_title, MAX_TITLE_CHARS), MAX_TITLE_CHARS
        )
        raw_entries = _parse_entries(raw_section["body"])
        entry_rows, used, entry_reasons = _bounded_entries(
            raw_entries,
            MAX_ENTRIES_PER_VERSION,
            remaining_entries,
        )
        remaining_entries = max(0, remaining_entries - used)
        reasons.update(entry_reasons)
        section_markdown_raw = "\n".join(raw_section["lines"]).strip()
        section_markdown, markdown_cut = _bound(
            section_markdown_raw, MAX_MARKDOWN_CHARS
        )
        if markdown_cut:
            reasons.add("markdown")
        markdown_parts.append(section_markdown)

        group_entries: Dict[str, List[str]] = {}
        group_order: List[str] = []
        for row in entry_rows:
            group = row["group"]
            if group not in group_entries:
                group_entries[group] = []
                group_order.append(group)
            group_entries[group].append(row["text"])
            counts[group] = counts.get(group, 0) + 1
            flat_entries.append(
                {
                    "version": version_text,
                    "group": group,
                    "text": row["text"],
                    "markdown": row["markdown"],
                }
            )
        group_rows = [
            {"name": name, "entries": group_entries[name]} for name in group_order
        ]
        sections.append(
            {
                "version": version_text,
                "title": section_title,
                "heading": raw_section["heading"],
                "date": date_text,
                "groups": group_rows,
                "entries": entry_rows,
                "entry_count": len(entry_rows),
                "available_entry_count": len(raw_entries),
                "truncated": bool(entry_reasons or markdown_cut),
                "markdown": section_markdown,
            }
        )

    if requested_key:
        title = "What changed in OffGrid: " + sections[0]["title"]
        version_field = sections[0]["version"]
        requested_field = canonical_requested
    else:
        title = "What changed in OffGrid"
        version_field = sections[0]["version"]
        requested_field = ""
    title, _ = _bound(_safe_single_line(title, MAX_TITLE_CHARS), MAX_TITLE_CHARS)

    markdown_raw = "\n\n".join(markdown_parts).strip()
    markdown_out, markdown_cut = _bound(markdown_raw, MAX_MARKDOWN_CHARS)
    if markdown_cut:
        reasons.add("markdown")

    text_lines: List[str] = [title, "App version: " + str(__version__), ""]
    for section in sections:
        text_lines.append(section["title"])
        if not section["groups"]:
            text_lines.append("(No entries.)")
        for group in section["groups"]:
            text_lines.append(group["name"] + ":")
            for entry_text in group["entries"]:
                text_lines.append("- " + entry_text)
        text_lines.append("")
    if omitted_versions:
        text_lines.append(
            "%d more version section(s) are not shown." % omitted_versions
        )
    if reasons:
        text_lines.append(
            "Some text was shortened or omitted. See CHANGELOG.md for the full text."
        )
    text_raw = "\n".join(text_lines).strip()
    text_out, text_cut = _bound(text_raw, MAX_TEXT_CHARS)
    if text_cut:
        reasons.add("text")

    ordered_reasons = [name for name in _REASON_ORDER if name in reasons]
    return {
        "ok": True,
        "schema": SCHEMA,
        "version": version_field,
        "requested_version": requested_field,
        "title": title,
        "app_version": str(__version__),
        "source": source_text,
        "versions": [section["version"] for section in sections],
        "available_version_count": available_count,
        "included_versions": len(sections),
        "omitted_versions": omitted_versions,
        "sections": sections,
        "entries": flat_entries,
        "entry_count": len(flat_entries),
        "counts": counts,
        "markdown": markdown_out,
        "text": text_out,
        "truncated": bool(ordered_reasons),
        "truncated_reasons": ordered_reasons,
        "limits": limits,
        "error": "",
    }


__all__ = [
    "CHANGELOG_NAME",
    "DEFAULT_VERSIONS",
    "MAX_CHANGELOG_BYTES",
    "MAX_ENTRIES_PER_VERSION",
    "MAX_ENTRY_CHARS",
    "MAX_MARKDOWN_CHARS",
    "MAX_TEXT_CHARS",
    "MAX_TOTAL_ENTRIES",
    "MAX_VERSIONS",
    "SCHEMA",
    "recent_changes",
]
