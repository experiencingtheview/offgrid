"""Read-only Git view for the Command Center Coding section.

This module never changes a repository.  It runs only local read commands
(``status``, ``log``, ``diff``, ``rev-parse`` and ``ls-files``) with argv
lists and optional locks disabled.  Paths shown in reports are relative to the
workspace folder, and secret-like text in diffs and commit subjects is
redacted before it is returned.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .path_safety import is_link_like
from .security_center import redact_secrets

GIT_TIMEOUT_SECONDS = 5.0
MAX_STATUS_LINES = 200
MAX_DIFF_CHARS = 20_000
MAX_DIFF_STAT_CHARS = 4_000
MAX_COMMIT_SUBJECT = 200
MAX_PATH_CHARS = 500
MAX_UNTRACKED_BYTES = 256 * 1024
_NOT_REPO_MESSAGE = "This folder is not a Git repository."
_HEX_ESCAPES = {
    "a": b"\a",
    "b": b"\b",
    "f": b"\f",
    "n": b"\n",
    "r": b"\r",
    "t": b"\t",
    "v": b"\v",
    "\\": b"\\",
    '"': b'"',
}


class GitViewError(ValueError):
    """A Git view request had an invalid or unsafe path."""


def _git_env() -> Dict[str, str]:
    env = os.environ.copy()
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_PAGER"] = "cat"
    return env


def _run_git(
    root: Path, args: Sequence[str], *, timeout: float = GIT_TIMEOUT_SECONDS
) -> Tuple[int, str, str]:
    try:
        completed = subprocess.run(
            [
                "git",
                "--no-optional-locks",
                "-c",
                "core.fsmonitor=false",
                "-c",
                "core.untrackedCache=false",
                "-C",
                str(root),
                *[str(item) for item in args],
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=_git_env(),
            shell=False,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, "", str(exc)[:300]
    return (
        int(completed.returncode),
        str(completed.stdout or ""),
        str(completed.stderr or ""),
    )


def _safe_text(value: Any, limit: int) -> str:
    text = "".join(
        ch if (ord(ch) >= 32 or ch in "\n\t") else " " for ch in str(value or "")
    )
    return text[: max(0, int(limit))]


def _redact_block(value: Any, limit: int) -> Tuple[str, bool]:
    """Redact secrets line by line while keeping diff line breaks."""
    text = _safe_text(value, MAX_DIFF_CHARS * 4)
    lines = []
    used = 0
    truncated = False
    for raw_line in text.splitlines() or [""]:
        clean = redact_secrets(raw_line, 2_000)
        needed = len(clean) + (1 if lines else 0)
        if used + needed > limit:
            remaining = limit - used - (1 if lines else 0)
            if remaining > 0:
                lines.append(clean[:remaining])
            truncated = True
            break
        lines.append(clean)
        used += needed
    result = "\n".join(lines)
    if len(result) > limit:
        result = result[:limit]
        truncated = True
    if truncated:
        suffix = "\n[diff truncated]"
        if len(result) + len(suffix) > limit:
            result = result[: max(0, limit - len(suffix))]
        result += suffix
    return result, truncated


def _unquote_git_path(value: str) -> str:
    """Decode a Git C-style quoted path into readable text."""
    text = value.strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        text = text[1:-1]
    data = bytearray()
    index = 0
    while index < len(text):
        ch = text[index]
        if ch != "\\" or index + 1 >= len(text):
            data.extend(ch.encode("utf-8", errors="replace"))
            index += 1
            continue
        nxt = text[index + 1]
        if nxt in _HEX_ESCAPES:
            data.extend(_HEX_ESCAPES[nxt])
            index += 2
            continue
        if nxt in "01234567":
            digits = nxt
            index += 2
            while index < len(text) and len(digits) < 3 and text[index] in "01234567":
                digits += text[index]
                index += 1
            try:
                data.append(int(digits, 8) & 0xFF)
            except ValueError:
                data.extend(digits.encode("ascii", errors="ignore"))
            continue
        data.extend(nxt.encode("utf-8", errors="replace"))
        index += 2
    return data.decode("utf-8", errors="replace")


def _split_quoted_arrow(raw: str) -> Tuple[str, Optional[str]]:
    """Split a porcelain path into (new_path, old_path) for renames."""
    quote = False
    escaped = False
    for index, ch in enumerate(raw):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and quote:
            escaped = True
            continue
        if ch == '"':
            quote = not quote
            continue
        if not quote and raw.startswith(" -> ", index):
            old = raw[:index]
            new = raw[index + 4 :]
            return _unquote_git_path(new), _unquote_git_path(old)
    return _unquote_git_path(raw), None


def _parse_status_line(line: str) -> Optional[Dict[str, Any]]:
    if len(line) < 3 or line.startswith("##"):
        return None
    code = line[:2]
    raw_path = line[3:]
    if code == "??":
        return {
            "status": "??",
            "path": _unquote_git_path(raw_path),
            "staged": False,
            "untracked": True,
        }
    if code == "!!":
        return None
    path, old_path = _split_quoted_arrow(raw_path)
    if not path:
        return None
    item: Dict[str, Any] = {
        "status": code.strip() or code,
        "path": path,
        "staged": bool(code[0] not in (" ", "?")),
        "untracked": False,
    }
    if old_path:
        item["old_path"] = old_path
    return item


def _parse_branch_header(header: str) -> Optional[str]:
    if not header.startswith("## "):
        return None
    body = header[3:].strip()
    if body.startswith("HEAD (no branch)"):
        return None
    for separator in ("...", " "):
        if separator in body:
            name = body.split(separator, 1)[0].strip()
            if name and not name.startswith("HEAD"):
                return name
    return body if body and not body.startswith("No commits yet") else None


def _safe_relative_path(root: Path, raw: Any) -> Tuple[str, Path]:
    if not isinstance(raw, str):
        raise GitViewError("diff_path must be text")
    text = raw.strip()
    if not text:
        raise GitViewError("diff_path cannot be empty")
    if len(text) > MAX_PATH_CHARS:
        raise GitViewError("diff_path is too long")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise GitViewError("diff_path must not contain control characters")
    normalized = text.replace("\\", "/")
    if (
        normalized.startswith("/")
        or re.match(r"^[A-Za-z]:", normalized)
        or normalized.startswith("~")
    ):
        raise GitViewError("diff_path must be relative to the coding folder")
    parts = normalized.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise GitViewError("diff_path must stay inside the coding folder")
    relative = "/".join(parts)
    try:
        root_resolved = root.resolve()
        target = root / Path(*parts)
        resolved = target.resolve()
        resolved.relative_to(root_resolved)
    except (OSError, ValueError):
        raise GitViewError("diff_path must stay inside the coding folder") from None
    if is_link_like(target) or target.is_symlink():
        raise GitViewError("diff_path must not be a link or junction")
    if target.exists() and not target.is_file():
        raise GitViewError("diff_path must name a file")
    return relative, target


def _untracked_preview(target: Path, relative: str) -> Tuple[str, bool]:
    try:
        if not target.is_file() or is_link_like(target):
            return "", False
        size = target.stat().st_size
        if size > MAX_UNTRACKED_BYTES:
            return (
                f"Untracked file {relative} is too large to preview ({size} bytes).",
                False,
            )
        data = target.read_bytes()
    except OSError as exc:
        return f"Untracked file {relative} could not be read: {_safe_text(exc, 200)}", False
    if b"\x00" in data[:4096]:
        return f"Untracked file {relative} looks like binary data; no text preview.", False
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("utf-8", errors="replace")
    lines = text.splitlines()
    diff, truncated = _redact_block(
        "\n".join("+" + line for line in lines), MAX_DIFF_CHARS
    )
    if not diff:
        diff = f"Untracked empty file: {relative}"
    return diff, truncated


def _tracked_path(root: Path, relative: str) -> bool:
    code, _out, _err = _run_git(root, ["ls-files", "--error-unmatch", "--", relative])
    return code == 0


def build_git_view(
    root: Path, *, diff_path: Optional[str] = None, limit: int = 8
) -> Dict[str, Any]:
    """Return a bounded, redacted, read-only view of a Git work tree."""
    root_path = Path(root).expanduser()
    if is_link_like(root_path) or not root_path.is_dir():
        return {"ok": True, "is_repo": False, "message": _NOT_REPO_MESSAGE}
    try:
        root_resolved = root_path.resolve()
    except OSError:
        return {"ok": True, "is_repo": False, "message": _NOT_REPO_MESSAGE}

    try:
        count = int(limit)
    except (TypeError, ValueError):
        count = 8
    if isinstance(limit, bool):
        count = 8
    count = max(1, min(20, count))

    code, out, _err = _run_git(root_resolved, ["rev-parse", "--is-inside-work-tree"])
    if code != 0 or out.strip().lower() != "true":
        return {"ok": True, "is_repo": False, "message": _NOT_REPO_MESSAGE}

    code_branch, branch_out, _err = _run_git(root_resolved, ["branch", "--show-current"])
    branch = branch_out.strip() if code_branch == 0 else ""
    detached = False
    if not branch:
        sym_code, sym_out, _sym_err = _run_git(
            root_resolved, ["symbolic-ref", "--short", "HEAD"]
        )
        if sym_code == 0 and sym_out.strip():
            branch = sym_out.strip()
        else:
            head_code, head_out, _head_err = _run_git(
                root_resolved, ["rev-parse", "--verify", "HEAD"]
            )
            detached = head_code == 0 and bool(head_out.strip())

    status_code, status_out, _status_err = _run_git(
        root_resolved, ["status", "--porcelain=v1", "-b", "--", "."]
    )
    status_lines = status_out.splitlines()[:MAX_STATUS_LINES]
    changed: List[Dict[str, Any]] = []
    for line in status_lines:
        parsed = _parse_status_line(line)
        if parsed:
            changed.append(parsed)
    if not branch and status_lines:
        branch = _parse_branch_header(status_lines[0]) or ""
    if not branch and not detached:
        branch = "HEAD"

    log_code, log_out, _log_err = _run_git(
        root_resolved,
        [
            "log",
            "-n",
            str(count),
            "--pretty=format:%h%x09%ad%x09%s",
            "--date=short",
        ],
    )
    commits: List[Dict[str, str]] = []
    if log_code == 0:
        for line in log_out.splitlines()[:count]:
            parts = line.split("\t", 2)
            if len(parts) != 3:
                continue
            commits.append(
                {
                    "hash": _safe_text(parts[0], 40).strip(),
                    "date": _safe_text(parts[1], 40).strip(),
                    "subject": redact_secrets(parts[2], MAX_COMMIT_SUBJECT),
                }
            )

    has_head = _run_git(root_resolved, ["rev-parse", "--verify", "HEAD"])[0] == 0
    if has_head:
        stat_code, stat_out, _stat_err = _run_git(
            root_resolved, ["diff", "--no-ext-diff", "--no-textconv", "--stat", "HEAD", "--", "."]
        )
    else:
        stat_code, stat_out, _stat_err = _run_git(
            root_resolved, ["diff", "--no-ext-diff", "--no-textconv", "--stat", "--cached", "--", "."]
        )
    diff_stat, _stat_truncated = _redact_block(
        stat_out if stat_code == 0 else "", MAX_DIFF_STAT_CHARS
    )

    result: Dict[str, Any] = {
        "ok": True,
        "is_repo": True,
        "root": str(root_resolved),
        "branch": branch or "HEAD",
        "detached": detached,
        "clean": not changed,
        "status": changed,
        "status_lines": status_lines,
        "commits": commits,
        "diff_stat": diff_stat,
        "message": "",
    }

    if diff_path is not None:
        relative, target = _safe_relative_path(root_resolved, diff_path)
        matching = next(
            (
                item
                for item in changed
                if str(item.get("path") or "") == relative
                or str(item.get("old_path") or "") == relative
            ),
            None,
        )
        tracked = _tracked_path(root_resolved, relative)
        if matching is None and not tracked:
            raise GitViewError(
                "diff_path must be a changed or tracked file in this repository"
            )
        if matching is not None and matching.get("untracked"):
            preview, truncated = _untracked_preview(target, relative)
            result.update(
                {
                    "diff_path": relative,
                    "diff": preview,
                    "diff_truncated": truncated,
                    "diff_untracked": True,
                }
            )
            return result

        if has_head:
            diff_code, diff_out, diff_err = _run_git(
                root_resolved,
                ["diff", "--no-ext-diff", "--no-textconv", "--unified=3", "HEAD", "--", relative],
            )
        else:
            diff_code, diff_out, diff_err = _run_git(
                root_resolved,
                ["diff", "--no-ext-diff", "--no-textconv", "--unified=3", "--cached", "--", relative],
            )
        if diff_code != 0:
            result.update(
                {
                    "diff_path": relative,
                    "diff": "",
                    "diff_truncated": False,
                    "diff_error": redact_secrets(diff_err or "git diff failed", 300),
                }
            )
        else:
            diff_text, truncated = _redact_block(diff_out, MAX_DIFF_CHARS)
            if not diff_text and tracked:
                diff_text = "No text differences are shown for this file."
            result.update(
                {
                    "diff_path": relative,
                    "diff": diff_text,
                    "diff_truncated": truncated,
                }
            )
    return result
