"""A small, safe coding workbench for the OffGrid Command Center.

The workbench lets the local model propose a complete replacement for one
workspace text file.  A proposal is only a preview: it is stored privately
under ``.offgrid/command-center/coding-workbench.json`` and never written to
the workspace until the user explicitly confirms the apply action.

Safety rules:

* paths must stay inside the workspace and must not be hidden, secret-like,
  binary, symlinked, or in ignored folders such as ``.offgrid``;
* the model returns JSON and never runs code; malformed replies get one repair
  attempt and then a clear error;
* applying checks that the file did not change since the proposal was made,
  writes the file atomically, and keeps a bounded undo stack;
* checks only run a fixed policy: ``python -m unittest`` or ``python -m
  pytest`` on a validated workspace path.  No shell string or model-provided
  command is accepted;
* hint-only mode asks for advice and never writes files or workbench state.

The module is pure standard library and works on Windows, macOS and Linux.
"""

from __future__ import annotations

import difflib
import hashlib
import inspect
import json
import math
import os
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from .library_paths import is_library_path, library_prefix_parts
from .models import Completion, Message
from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file, write_private_text
from .security_center import redact_secrets
from .workspace import Workspace, WorkspaceError

STATE_DIRECTORY = ".offgrid/command-center"
STATE_FILENAME = "coding-workbench.json"
SCHEMA_VERSION = 1

MAX_TASK_CHARS = 4000
MAX_CONTENT_BYTES = 512 * 1024
MAX_DIFF_CHARS = 40_000
MAX_PENDING = 8
MAX_UNDO = 10
MAX_HISTORY = 40
MAX_PATH_CHARS = 240
MAX_SUMMARY_CHARS = 240
MAX_MODEL_REPLY_CHARS = 400_000
MAX_REPAIR_SNIPPET = 2000
MAX_PROMPT_FILES = 60
_WINDOWS_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{index}" for index in range(1, 10)}
    | {f"LPT{index}" for index in range(1, 10)}
)

CHECK_MODES = ("unittest", "pytest")
DEFAULT_CHECK_MODE = "unittest"
CHECK_TIMEOUT_DEFAULT = 30.0
CHECK_TIMEOUT_MIN = 1.0
CHECK_TIMEOUT_MAX = 120.0
CHECK_OUTPUT_LIMIT = 32_000
CHECK_POLICY = (
    "Tests run only as: python -m unittest discover on a workspace path, "
    "or python -m pytest -q on a workspace path. No shell commands or "
    "model-provided commands are accepted."
)

# Folders that never belong in the small workbench editing surface.
_IGNORED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".offgrid",
        "node_modules",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".venv",
        "venv",
        "env",
        "dist",
        "build",
        "target",
        ".next",
        ".nuxt",
        ".cache",
        ".idea",
        ".vscode",
        "vendor",
        "Pods",
        "runtime",
        "models",
        "offgrid-library",
        "downloads",
    }
)

_SECRET_NAMES = frozenset(
    {
        "credentials",
        "credentials.json",
        "secrets",
        "secrets.json",
        ".netrc",
        ".npmrc",
        ".pypirc",
        ".htpasswd",
        "id_rsa",
        "id_rsa.pub",
        "id_dsa",
        "id_dsa.pub",
        "id_ecdsa",
        "id_ecdsa.pub",
        "id_ed25519",
        "id_ed25519.pub",
        ".git-credentials",
    }
)
_SECRET_SUFFIXES = (
    ".key",
    ".pem",
    ".p12",
    ".pfx",
    ".jks",
    ".keystore",
    ".kdbx",
    ".der",
    ".crt",
    ".cer",
)

# Binary and archive suffixes.  Text checks also inspect file bytes.
_BINARY_SUFFIXES = (
    ".pyc",
    ".pyo",
    ".so",
    ".dylib",
    ".dll",
    ".exe",
    ".bin",
    ".gguf",
    ".safetensors",
    ".zip",
    ".tar",
    ".gz",
    ".tgz",
    ".bz2",
    ".xz",
    ".7z",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".pdf",
    ".mp4",
    ".mov",
    ".mp3",
    ".wav",
    ".woff",
    ".woff2",
    ".ttf",
    ".otf",
    ".class",
    ".jar",
    ".sqlite",
    ".db",
)

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_PATH_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


class CodingWorkbenchError(Exception):
    """A workbench request was refused or failed with a useful message."""


class _ProposalRefused(CodingWorkbenchError):
    """A model proposal broke a safety rule; do not ask the model to retry it."""


def _clean_task(value: Any) -> str:
    if not isinstance(value, str):
        raise CodingWorkbenchError("a coding task is required")
    text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise CodingWorkbenchError("a coding task is required")
    if _CONTROL_RE.search(text.replace("\n", "").replace("\t", "")):
        raise CodingWorkbenchError("the task must not contain control characters")
    if len(text) > MAX_TASK_CHARS:
        raise CodingWorkbenchError(
            f"the task is too long (maximum {MAX_TASK_CHARS} characters)"
        )
    return text


def _clean_summary(value: Any, default: str) -> str:
    text = _CONTROL_RE.sub(" ", str(value or "")).strip()
    text = re.sub(r"\s+", " ", text)
    if not text:
        text = default
    if len(text) > MAX_SUMMARY_CHARS:
        text = text[: MAX_SUMMARY_CHARS - 1].rstrip() + "…"
    return text


def _normalise_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _is_secret_name(name: str) -> bool:
    lowered = name.strip().lower()
    if not lowered:
        return True
    if lowered in _SECRET_NAMES:
        return True
    if lowered == ".env" or lowered.startswith(".env."):
        return True
    if lowered.startswith(("id_rsa", "id_dsa", "id_ecdsa", "id_ed25519")):
        return True
    if any(lowered.endswith(suffix) for suffix in _SECRET_SUFFIXES):
        return True
    if "secret" in lowered or "credential" in lowered:
        return True
    return False


def _is_binary_name(name: str) -> bool:
    return name.strip().lower().endswith(_BINARY_SUFFIXES)


def _extract_reply_text(result: Any) -> str:
    if isinstance(result, Completion):
        return str(result.text or "")
    if isinstance(result, str):
        return result
    if isinstance(result, dict):
        choices = result.get("choices")
        if isinstance(choices, list) and choices:
            first = choices[0] if isinstance(choices[0], dict) else {}
            message = first.get("message") if isinstance(first, dict) else None
            if isinstance(message, dict) and isinstance(message.get("content"), str):
                return message["content"]
            if isinstance(first.get("text"), str):
                return first["text"]
        for key in ("content", "text", "reply"):
            value = result.get(key)
            if isinstance(value, str):
                return value
    for attr in ("text", "content"):
        value = getattr(result, attr, None)
        if isinstance(value, str):
            return value
    return ""


def _call_provider(provider: Any, messages: Sequence[Message], **kwargs: Any) -> Any:
    chat = getattr(provider, "chat", None)
    if callable(chat):
        try:
            parameters = list(inspect.signature(chat).parameters.values())
        except (TypeError, ValueError):
            parameters = []
        accepts_kwargs = any(
            parameter.kind == inspect.Parameter.VAR_KEYWORD
            or parameter.name in kwargs
            for parameter in parameters
        ) or not parameters
        if accepts_kwargs:
            return chat(messages, **kwargs)
        return chat(messages)
    if callable(provider):
        return provider(messages)
    raise CodingWorkbenchError("the local model provider cannot answer chat")


def _run_bounded_process(
    argv: Sequence[str], cwd: str, timeout: float
) -> Tuple[int, str, bool]:
    """Run a checked test command while keeping only bounded output in memory."""
    process = subprocess.Popen(
        list(argv),
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        shell=False,
    )
    chunks: List[bytes] = []
    captured = 0
    limit = CHECK_OUTPUT_LIMIT + 1

    def drain() -> None:
        nonlocal captured
        stream = process.stdout
        if stream is None:
            return
        try:
            while True:
                chunk = stream.read(8192)
                if not chunk:
                    break
                if captured < limit:
                    keep = chunk[: limit - captured]
                    chunks.append(keep)
                    captured += len(keep)
        except Exception:
            pass
        finally:
            try:
                stream.close()
            except Exception:
                pass

    reader = threading.Thread(target=drain, daemon=True)
    reader.start()
    timed_out = False
    try:
        returncode = int(process.wait(timeout=timeout))
    except subprocess.TimeoutExpired:
        timed_out = True
        returncode = 124
        try:
            process.kill()
        except Exception:
            pass
        try:
            process.wait(timeout=5)
        except Exception:
            pass
    reader.join(timeout=2)
    raw = b"".join(chunks)
    return returncode, raw.decode("utf-8", errors="replace"), timed_out


def _coerce_result(raw: Any) -> Tuple[int, str, bool]:
    """Normalise an injected test-runner result to (code, output, timed_out)."""
    if isinstance(raw, bool):
        raise CodingWorkbenchError("test runner returned an invalid result")
    if isinstance(raw, int):
        return raw, "", False
    if isinstance(raw, tuple) and len(raw) == 2:
        code, output = raw
        if isinstance(code, int) and not isinstance(code, bool):
            return code, str(output or ""), False
    if isinstance(raw, dict):
        code = raw.get("returncode", raw.get("rc", raw.get("exit_code", 1)))
        if isinstance(code, bool) or not isinstance(code, int):
            raise CodingWorkbenchError("test runner returned an invalid exit code")
        output = raw.get("output")
        if output is None:
            stdout = raw.get("stdout", "")
            stderr = raw.get("stderr", "")
            if isinstance(stdout, bytes):
                stdout = stdout.decode("utf-8", errors="replace")
            if isinstance(stderr, bytes):
                stderr = stderr.decode("utf-8", errors="replace")
            output = str(stdout or "") + (
                ("\n" if stdout else "") + str(stderr) if stderr else ""
            )
        return code, str(output or ""), bool(raw.get("timed_out", False))
    if hasattr(raw, "returncode"):
        code = getattr(raw, "returncode")
        if isinstance(code, bool) or not isinstance(code, int):
            raise CodingWorkbenchError("test runner returned an invalid exit code")
        output = getattr(raw, "output", None)
        if output is None:
            stdout = getattr(raw, "stdout", "") or ""
            stderr = getattr(raw, "stderr", "") or ""
            if isinstance(stdout, bytes):
                stdout = stdout.decode("utf-8", errors="replace")
            if isinstance(stderr, bytes):
                stderr = stderr.decode("utf-8", errors="replace")
            output = str(stdout) + (("\n" if stdout else "") + str(stderr) if stderr else "")
        return code, str(output or ""), bool(getattr(raw, "timed_out", False))
    raise CodingWorkbenchError("test runner returned an unsupported result")


class CodingWorkbench:
    """Preview, apply, reject, undo and test one-file local code changes."""

    def __init__(
        self,
        root: Path,
        provider: Any = None,
        *,
        check_runner: Optional[Callable[[List[str], str, float], Any]] = None,
        clock: Optional[Callable[[], float]] = None,
        library_dir: str = "offgrid-library",
    ) -> None:
        self.root = Path(root).expanduser().resolve()
        self.workspace = Workspace(str(self.root))
        self.provider = provider
        self.check_runner = check_runner
        self.clock = clock or time.time
        self._library_prefix = library_prefix_parts(library_dir)
        self.state_dir = self.root / STATE_DIRECTORY
        self.state_path = self.state_dir / STATE_FILENAME
        self._lock = threading.RLock()

    # ------------------------------------------------------------------
    # private state
    # ------------------------------------------------------------------
    def _now(self) -> float:
        try:
            return float(self.clock())
        except Exception:
            return time.time()

    def _check_state_paths(self) -> None:
        for path in (self.root / ".offgrid", self.state_dir, self.state_path):
            try:
                if is_link_like(path):
                    raise CodingWorkbenchError(
                        "the workbench state path is a symbolic link or junction; remove it first"
                    )
            except OSError:
                raise CodingWorkbenchError("the workbench state path cannot be checked") from None
        if self.state_path.is_dir():
            raise CodingWorkbenchError("the workbench state path is a folder, not a file")

    def _empty_state(self) -> Dict[str, Any]:
        return {
            "version": SCHEMA_VERSION,
            "updated_at": self._now(),
            "pending": [],
            "undo": [],
            "history": [],
        }

    def _backup_corrupt_state(self) -> None:
        """Preserve a damaged state file as .corrupt before starting fresh."""
        target = self.state_path.with_name(self.state_path.name + ".corrupt")
        try:
            if is_link_like(target) or target.is_dir():
                return
            data = self.state_path.read_bytes()
            if not target.exists():
                write_private_text(target, data.decode("utf-8", errors="replace"))
        except OSError:
            pass

    def _load_state(self) -> Dict[str, Any]:
        self._check_state_paths()
        if not self.state_path.exists():
            return self._empty_state()
        try:
            raw_text = self.state_path.read_text(encoding="utf-8")
            raw = json.loads(raw_text)
        except (OSError, ValueError, UnicodeError):
            self._backup_corrupt_state()
            return self._empty_state()
        if not isinstance(raw, dict):
            self._backup_corrupt_state()
            return self._empty_state()
        state = self._empty_state()
        pending = raw.get("pending")
        if isinstance(pending, list):
            clean_pending: List[Dict[str, Any]] = []
            for item in pending[-MAX_PENDING:]:
                if not isinstance(item, dict):
                    continue
                if not all(isinstance(item.get(key), str) for key in ("id", "path", "after")):
                    continue
                clean_pending.append(dict(item))
            state["pending"] = clean_pending
        undo = raw.get("undo")
        if isinstance(undo, list):
            clean_undo: List[Dict[str, Any]] = []
            for item in undo[-MAX_UNDO:]:
                if not isinstance(item, dict):
                    continue
                if not isinstance(item.get("path"), str) or not isinstance(item.get("after"), str):
                    continue
                before = item.get("before")
                if before is not None and not isinstance(before, str):
                    continue
                clean_undo.append(dict(item))
            state["undo"] = clean_undo
        history = raw.get("history")
        if isinstance(history, list):
            state["history"] = [
                dict(item)
                for item in history[-MAX_HISTORY:]
                if isinstance(item, dict) and isinstance(item.get("action"), str)
            ]
        return state

    def _save_state(self, state: Dict[str, Any]) -> None:
        self._check_state_paths()
        ensure_private_dir(self.state_dir)
        payload = {
            "version": SCHEMA_VERSION,
            "updated_at": self._now(),
            "pending": list(state.get("pending") or [])[-MAX_PENDING:],
            "undo": list(state.get("undo") or [])[-MAX_UNDO:],
            "history": list(state.get("history") or [])[-MAX_HISTORY:],
        }
        write_private_text(
            self.state_path,
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n",
        )
        harden_file(self.state_path)

    def _record_history(
        self,
        state: Dict[str, Any],
        action: str,
        *,
        path: str = "",
        summary: str = "",
        proposal_id: str = "",
    ) -> None:
        state.setdefault("history", []).append(
            {
                "at": self._now(),
                "action": action,
                "path": path,
                "summary": _clean_summary(summary, ""),
                "proposal_id": proposal_id,
            }
        )
        state["history"] = state["history"][-MAX_HISTORY:]

    # ------------------------------------------------------------------
    # path and text validation
    # ------------------------------------------------------------------
    def _relative_path(self, raw: Any) -> str:
        if not isinstance(raw, str) or not raw.strip():
            raise CodingWorkbenchError("a file path is required")
        text = raw.strip().replace("\\", "/")
        while text.startswith("./"):
            text = text[2:]
        if len(text) > MAX_PATH_CHARS:
            raise CodingWorkbenchError("the file path is too long")
        if _PATH_CONTROL_RE.search(text):
            raise CodingWorkbenchError("use a simple relative path inside the coding workspace")
        if text.startswith("/") or ":" in text:
            raise CodingWorkbenchError("use a relative path inside the coding workspace")
        parts = text.split("/")
        if not parts or any(part in ("", ".", "..") for part in parts):
            raise CodingWorkbenchError("use a relative path inside the coding workspace")
        for part in parts:
            if part.endswith(".") or part.endswith(" "):
                raise CodingWorkbenchError("use a simple relative path without trailing dots or spaces")
            if part.split(".", 1)[0].upper() in _WINDOWS_RESERVED_NAMES:
                raise CodingWorkbenchError(f"reserved system name is not available: {part}")
            if part.startswith("."):
                raise CodingWorkbenchError(f"hidden or system path is not available: {part}")
            if part.lower() in _IGNORED_DIRS:
                raise CodingWorkbenchError(f"system or ignored folder is not available: {part}")
            if _is_secret_name(part):
                raise CodingWorkbenchError(f"secret-like file is not available: {part}")
            if _is_binary_name(part):
                raise CodingWorkbenchError(f"binary file is not available: {part}")
        if is_library_path(parts, self._library_prefix):
            raise CodingWorkbenchError(
                "the library folder is not available in the coding workbench"
            )
        current = self.root
        for part in parts:
            current = current / part
            try:
                if is_link_like(current):
                    raise CodingWorkbenchError(
                        "symbolic links and junctions are not available in the coding workbench"
                    )
            except OSError:
                raise CodingWorkbenchError("the file path cannot be checked") from None
        candidate = self.root.joinpath(*parts)
        try:
            resolved = candidate.resolve()
            resolved.relative_to(self.root)
        except (OSError, ValueError):
            raise CodingWorkbenchError("path is outside the coding workspace") from None
        if resolved == self.root:
            raise CodingWorkbenchError("the workspace root is not a file")
        return "/".join(parts)

    def _target_path(self, rel: str) -> Path:
        path = self.root.joinpath(*rel.split("/"))
        parent = path.parent
        current = self.root
        try:
            relative_parent = parent.relative_to(self.root)
        except ValueError:
            raise CodingWorkbenchError("path is outside the coding workspace") from None
        for part in relative_parent.parts:
            current = current / part
            if is_link_like(current):
                raise CodingWorkbenchError("symbolic links and junctions are not available in the coding workbench")
        return path

    def _read_existing(self, rel: str) -> Optional[str]:
        path = self._target_path(rel)
        if is_link_like(path):
            raise CodingWorkbenchError("symbolic links and junctions are not available in the coding workbench")
        if path.is_dir():
            raise CodingWorkbenchError(f"{rel} is a folder, not a file")
        if not path.exists():
            return None
        try:
            size = path.stat().st_size
        except OSError as exc:
            raise CodingWorkbenchError(f"could not read {rel}: {exc}") from None
        if size > MAX_CONTENT_BYTES:
            raise CodingWorkbenchError(
                f"{rel} is too large for the coding workbench ({size} bytes; limit {MAX_CONTENT_BYTES})"
            )
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise CodingWorkbenchError(f"could not read {rel}: {exc}") from None
        if b"\x00" in data[:4096]:
            raise CodingWorkbenchError(f"{rel} is a binary file and cannot be edited as text")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise CodingWorkbenchError(
                f"{rel} is not UTF-8 text and cannot be edited safely"
            ) from None
        return _normalise_newlines(text)

    def _clean_proposed_content(self, value: Any) -> str:
        if not isinstance(value, str):
            raise CodingWorkbenchError("the model proposal needs text content")
        if "\x00" in value:
            raise CodingWorkbenchError("the model proposal contains a NUL byte")
        text = _normalise_newlines(value)
        try:
            encoded = text.encode("utf-8")
        except UnicodeEncodeError:
            raise CodingWorkbenchError("the model proposal is not valid UTF-8 text") from None
        if len(encoded) > MAX_CONTENT_BYTES:
            raise CodingWorkbenchError(
                f"the model proposal is too large ({len(encoded)} bytes; limit {MAX_CONTENT_BYTES})"
            )
        return text

    def _allowed_files(self) -> List[str]:
        files: List[str] = []
        try:
            for path in self.workspace.iter_files(".", limit=500):
                try:
                    rel = path.relative_to(self.root).as_posix()
                except ValueError:
                    continue
                try:
                    checked = self._relative_path(rel)
                except CodingWorkbenchError:
                    continue
                if checked not in files:
                    files.append(checked)
                if len(files) >= MAX_PROMPT_FILES:
                    break
        except (OSError, WorkspaceError):
            return []
        return files

    # ------------------------------------------------------------------
    # provider calls and parsing
    # ------------------------------------------------------------------
    def _provider(self, override: Any = None) -> Any:
        active = override if override is not None else self.provider
        if active is None:
            raise CodingWorkbenchError(
                "The coding workbench needs a running local model. "
                "Start the embedded model first."
            )
        return active

    def _ask(self, provider: Any, messages: List[Message], **kwargs: Any) -> str:
        try:
            result = _call_provider(provider, messages, **kwargs)
        except CodingWorkbenchError:
            raise
        except Exception as exc:  # noqa: BLE001 - surface a simple, safe message
            raise CodingWorkbenchError(
                "the local model request failed: " + redact_secrets(str(exc), 240)
            ) from None
        text = _extract_reply_text(result).strip()
        if len(text) > MAX_MODEL_REPLY_CHARS:
            raise CodingWorkbenchError("the local model reply is too large")
        return text

    def _proposal_messages(
        self,
        task: str,
        rel: str,
        before: Optional[str],
        allowed: Sequence[str],
    ) -> List[Message]:
        schema = (
            'Return only one JSON object with exactly these fields:\n'
            '{"path": "relative/path.py", "content": "the complete new file text", '
            '"summary": "one short sentence"}\n'
            "Use a valid JSON string for content, with newlines escaped as \\n. "
            "Do not use markdown fences or add text outside the JSON object."
        )
        system = (
            "You are the OffGrid local coding helper. Propose one safe, small change "
            "to one text file in the user's workspace. Give the complete new file "
            "content, not a patch. Do not run commands, do not claim files were "
            "changed, and do not invent test results.\n" + schema
        )
        details: List[str] = [f"Task: {task}", f"Target file: {rel}"]
        if before is None:
            details.append("The target file does not exist yet. Create it.")
        else:
            details.append("Current file content:\n<<<BEGIN FILE\n" + before + "\nEND FILE>>>")
        if allowed:
            listing = ", ".join(allowed[:MAX_PROMPT_FILES])
            details.append("Allowed workspace files (for context): " + listing)
        user = "\n\n".join(details)
        return [Message(role="system", content=system), Message(role="user", content=user)]

    def _find_json_object(self, text: str) -> Optional[Dict[str, Any]]:
        raw = text.strip()
        if not raw:
            return None
        candidates: List[str] = [raw]
        fenced = re.findall(r"```(?:json)?\s*([\s\S]*?)```", raw, flags=re.IGNORECASE)
        candidates[:0] = [block.strip() for block in fenced if block.strip()]
        decoder = json.JSONDecoder()
        seen = set()
        for candidate in candidates:
            if candidate in seen:
                continue
            seen.add(candidate)
            try:
                direct = json.loads(candidate)
            except (TypeError, ValueError):
                direct = None
            if isinstance(direct, str):
                try:
                    direct = json.loads(direct)
                except (TypeError, ValueError):
                    direct = None
            if isinstance(direct, dict):
                return direct
            for index, ch in enumerate(candidate):
                if ch != "{":
                    continue
                try:
                    obj, _end = decoder.raw_decode(candidate[index:])
                except (TypeError, ValueError):
                    continue
                if isinstance(obj, dict):
                    return obj
        return None

    def _normalise_proposal(
        self,
        raw_reply: str,
        *,
        target_rel: Optional[str],
    ) -> Dict[str, Any]:
        obj = self._find_json_object(raw_reply)
        if obj is None:
            raise CodingWorkbenchError("the local model did not return valid JSON")
        # Accept a nested {"file": {...}} or {"change": {...}} shape too.
        for wrapper in ("change", "proposal", "file"):
            nested = obj.get(wrapper)
            direct_keys = (
                "path",
                "file",
                "filename",
                "file_path",
                "target",
                "target_file",
                "content",
                "new_content",
                "new_text",
                "text",
                "code",
                "after",
            )
            other_direct = any(
                key in obj for key in direct_keys if key != wrapper
            )
            if isinstance(nested, dict) and not other_direct:
                merged = dict(nested)
                for key, value in obj.items():
                    if key not in merged and key != wrapper:
                        merged[key] = value
                obj = merged
                break

        raw_path = None
        for key in ("path", "file", "filename", "file_path", "target", "target_file"):
            value = obj.get(key)
            if isinstance(value, str) and value.strip():
                raw_path = value
                break

        content = None
        for key in ("content", "new_content", "new_text", "text", "code", "after"):
            if key in obj:
                content = obj.get(key)
                break
        if content is None:
            raise CodingWorkbenchError(
                "the local model proposal is missing content; ask for a complete file"
            )
        if not isinstance(content, str):
            raise CodingWorkbenchError("the local model proposal content must be text")

        try:
            if target_rel is not None:
                rel = target_rel
                if raw_path is not None:
                    proposed_rel = self._relative_path(raw_path)
                    if proposed_rel != rel:
                        raise _ProposalRefused(
                            "the local model proposed a different file than the chosen target"
                        )
            else:
                if raw_path is None:
                    raise CodingWorkbenchError(
                        "the local model proposal is missing a file path"
                    )
                rel = self._relative_path(raw_path)
        except _ProposalRefused:
            raise
        except CodingWorkbenchError as exc:
            raise _ProposalRefused(
                f"the local model proposed an unsafe path: {exc}"
            ) from None

        summary_raw = None
        for key in ("summary", "explanation", "message", "description"):
            if isinstance(obj.get(key), str) and obj.get(key).strip():
                summary_raw = obj.get(key)
                break
        try:
            clean_content = self._clean_proposed_content(content)
        except CodingWorkbenchError as exc:
            raise _ProposalRefused(str(exc)) from None
        return {
            "path": rel,
            "content": clean_content,
            "summary": _clean_summary(summary_raw, f"Proposed change to {rel}"),
        }

    def _make_diff(self, rel: str, before: Optional[str], after: str) -> str:
        diff = difflib.unified_diff(
            (before or "").splitlines(),
            after.splitlines(),
            fromfile="/dev/null" if before is None else f"a/{rel}",
            tofile=f"b/{rel}",
            lineterm="",
            n=3,
        )
        text = "\n".join(diff)
        if len(text) > MAX_DIFF_CHARS:
            text = text[:MAX_DIFF_CHARS] + f"\n... diff trimmed at {MAX_DIFF_CHARS} chars ..."
        return text

    # ------------------------------------------------------------------
    # public proposal actions
    # ------------------------------------------------------------------
    def propose(
        self,
        task: str,
        target: Optional[str] = None,
        *,
        provider: Any = None,
        confirm: bool = False,
    ) -> Dict[str, Any]:
        """Ask the model for one file change and save a preview. Never writes files."""
        clean_task = _clean_task(task)
        target_rel = self._relative_path(target) if target is not None else None
        before = self._read_existing(target_rel) if target_rel is not None else None
        active = self._provider(provider)
        allowed = self._allowed_files()

        if target_rel is not None:
            messages = self._proposal_messages(clean_task, target_rel, before, allowed)
        else:
            system = (
                "You are the OffGrid local coding helper. Choose one text file in the "
                "user's workspace and propose a small safe change. Return only one JSON "
                'object: {"path": "relative/path.py", "content": "complete new file text", '
                '"summary": "one short sentence"}. Do not run commands or use markdown fences.'
            )
            user = (
                f"Task: {clean_task}\n\n"
                + "Allowed workspace files: "
                + (", ".join(allowed) if allowed else "(no existing files; name a new text file)")
                + "\nPick one file path, or a new text file path, inside the workspace."
            )
            messages = [Message(role="system", content=system), Message(role="user", content=user)]

        reply = self._ask(active, messages, max_tokens=1200)
        try:
            parsed = self._normalise_proposal(reply, target_rel=target_rel)
        except _ProposalRefused:
            raise
        except CodingWorkbenchError as first_error:
            if not reply:
                reason = "empty reply"
            else:
                reason = str(first_error)
            snippet = reply[:MAX_REPAIR_SNIPPET] if reply else "(empty)"
            repair_messages = messages + [
                Message(role="assistant", content=snippet),
                Message(
                    role="user",
                    content=(
                        "That reply was not valid for the workbench: "
                        + reason
                        + ". Return only the JSON object with path, content and summary. "
                        "Use valid JSON and no markdown fences."
                    ),
                ),
            ]
            repaired = self._ask(active, repair_messages, max_tokens=1200)
            if not repaired:
                raise CodingWorkbenchError(
                    "the local model did not return a valid JSON change: empty reply"
                ) from None
            try:
                parsed = self._normalise_proposal(repaired, target_rel=target_rel)
            except _ProposalRefused:
                raise
            except CodingWorkbenchError as repaired_error:
                raise CodingWorkbenchError(
                    f"the local model did not return a valid JSON change: {repaired_error}"
                ) from None

        rel = parsed["path"]
        after = parsed["content"]
        # The base for apply is the file state before generation began.  If the
        # file changed while the model was answering, refuse instead of making
        # a preview that silently includes someone else's newer edit.
        preview_before = self._read_existing(rel)
        if target_rel is not None:
            if preview_before != before:
                raise CodingWorkbenchError(
                    "the file changed while the proposal was made; try again"
                )
            base_content = before
        else:
            base_content = preview_before
        base_sha = _sha256_text(base_content) if base_content is not None else None
        if preview_before is not None and preview_before == after:
            raise CodingWorkbenchError("the proposed change is identical to the current file")
        diff = self._make_diff(rel, preview_before, after)
        proposal_id = uuid.uuid4().hex[:12]
        proposal = {
            "id": proposal_id,
            "created_at": self._now(),
            "task": clean_task,
            "path": rel,
            "summary": parsed["summary"],
            "base_sha256": base_sha,
            "after_sha256": _sha256_text(after),
            "is_new": preview_before is None,
            "bytes": len(after.encode("utf-8")),
            "diff": diff,
            "after": after,
        }
        with self._lock:
            state = self._load_state()
            existing_ids = {item.get("id") for item in state["pending"]}
            while proposal_id in existing_ids:
                proposal_id = uuid.uuid4().hex[:12]
            proposal["id"] = proposal_id
            state["pending"].append(proposal)
            state["pending"] = state["pending"][-MAX_PENDING:]
            self._save_state(state)
        return self._public_proposal(proposal, include_content=True)

    def _public_proposal(
        self, proposal: Dict[str, Any], *, include_content: bool = False
    ) -> Dict[str, Any]:
        out = {
            "id": proposal.get("id", ""),
            "created_at": proposal.get("created_at", 0.0),
            "task": proposal.get("task", ""),
            "path": proposal.get("path", ""),
            "summary": proposal.get("summary", ""),
            "is_new": bool(proposal.get("is_new", proposal.get("base_sha256") is None)),
            "bytes": int(proposal.get("bytes") or 0),
            "diff": proposal.get("diff", ""),
        }
        if include_content:
            out["content"] = proposal.get("after", proposal.get("content", ""))
            out["applied"] = False
        return out

    def pending(self) -> List[Dict[str, Any]]:
        with self._lock:
            state = self._load_state()
        return [
            self._public_proposal(item)
            for item in state["pending"]
            if isinstance(item, dict)
        ]

    def get_proposal(self, proposal_id: str) -> Optional[Dict[str, Any]]:
        if not isinstance(proposal_id, str) or not proposal_id.strip():
            return None
        with self._lock:
            state = self._load_state()
        for item in state["pending"]:
            if item.get("id") == proposal_id.strip():
                return self._public_proposal(item, include_content=True)
        return None

    def reject(self, proposal_id: str) -> Dict[str, Any]:
        if not isinstance(proposal_id, str) or not proposal_id.strip():
            raise CodingWorkbenchError("a proposal id is required")
        pid = proposal_id.strip()
        with self._lock:
            state = self._load_state()
            target = next((item for item in state["pending"] if item.get("id") == pid), None)
            if target is None:
                raise CodingWorkbenchError(f"no pending proposal with id {pid}")
            state["pending"] = [item for item in state["pending"] if item.get("id") != pid]
            self._record_history(
                state,
                "reject",
                path=str(target.get("path") or ""),
                summary=str(target.get("summary") or ""),
                proposal_id=pid,
            )
            self._save_state(state)
        return {
            "ok": True,
            "rejected": pid,
            "path": target.get("path", ""),
            "changes_made": False,
        }

    def _atomic_write_text(self, rel: str, content: str) -> None:
        target = self._target_path(rel)
        if is_link_like(target):
            raise CodingWorkbenchError("symbolic links and junctions are not available in the coding workbench")
        if target.is_dir():
            raise CodingWorkbenchError(f"{rel} is a folder, not a file")
        parent = target.parent
        try:
            parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise CodingWorkbenchError(f"could not create the folder for {rel}: {exc}") from None
        # Re-check parents after mkdir in case a path part changed.
        self._target_path(rel)
        previous_mode: Optional[int] = None
        if target.exists():
            try:
                previous_mode = stat.S_IMODE(target.stat().st_mode)
            except OSError:
                previous_mode = None
        encoded = content.encode("utf-8")
        try:
            descriptor, temporary_name = tempfile.mkstemp(
                prefix=target.name + ".", suffix=".tmp", dir=str(parent)
            )
            temporary = Path(temporary_name)
            try:
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(encoded)
                    handle.flush()
                    os.fsync(handle.fileno())
                if os.name == "posix" and previous_mode is not None:
                    try:
                        os.chmod(temporary, previous_mode)
                    except OSError:
                        pass
                os.replace(temporary, target)
                if os.name == "posix" and previous_mode is not None:
                    try:
                        os.chmod(target, previous_mode)
                    except OSError:
                        pass
                else:
                    harden_file(target)
            except BaseException:
                try:
                    temporary.unlink()
                except OSError:
                    pass
                raise
        except CodingWorkbenchError:
            raise
        except OSError as exc:
            raise CodingWorkbenchError(f"{rel} could not be written: {exc}") from None

    def apply(self, proposal_id: str, *, confirm: bool = False) -> Dict[str, Any]:
        """Write one pending proposal after explicit confirmation and record undo."""
        if confirm is not True:
            raise CodingWorkbenchError("confirm=true is required before applying a change")
        if not isinstance(proposal_id, str) or not proposal_id.strip():
            raise CodingWorkbenchError("a proposal id is required")
        pid = proposal_id.strip()
        with self._lock:
            state = self._load_state()
            proposal = next((item for item in state["pending"] if item.get("id") == pid), None)
            if proposal is None:
                raise CodingWorkbenchError(f"no pending proposal with id {pid}")
            rel = self._relative_path(proposal.get("path"))
            proposed_content = self._clean_proposed_content(proposal.get("after"))
            current = self._read_existing(rel)
            expected_base = proposal.get("base_sha256")
            actual_base = _sha256_text(current) if current is not None else None
            if expected_base != actual_base:
                if current is None:
                    reason = "the file was removed or no longer matches the preview"
                elif expected_base is None:
                    reason = "the file was created after the preview"
                else:
                    reason = "the file changed after the preview"
                raise CodingWorkbenchError(
                    f"{reason}; make a new proposal before applying"
                )
            undo_entry = {
                "id": uuid.uuid4().hex[:12],
                "applied_at": self._now(),
                "proposal_id": pid,
                "path": rel,
                "summary": str(proposal.get("summary") or ""),
                "before": current,
                "after": proposed_content,
                "after_sha256": _sha256_text(proposed_content),
            }
            self._atomic_write_text(rel, proposed_content)
            new_pending = [item for item in state["pending"] if item.get("id") != pid]
            new_undo = (list(state.get("undo") or []) + [undo_entry])[-MAX_UNDO:]
            old_pending = state["pending"]
            old_undo = state.get("undo") or []
            old_history = list(state.get("history") or [])
            state["pending"] = new_pending
            state["undo"] = new_undo
            self._record_history(
                state,
                "apply",
                path=rel,
                summary=str(proposal.get("summary") or ""),
                proposal_id=pid,
            )
            try:
                self._save_state(state)
            except BaseException:
                # The state did not save; put the previous file back so the
                # workspace and journal do not disagree.
                try:
                    if current is None:
                        target = self._target_path(rel)
                        if target.is_file():
                            target.unlink()
                    else:
                        self._atomic_write_text(rel, current)
                except Exception:
                    pass
                state["pending"] = old_pending
                state["undo"] = old_undo
                state["history"] = old_history
                raise
        return {
            "ok": True,
            "applied": pid,
            "path": rel,
            "summary": proposal.get("summary", ""),
            "bytes": len(proposed_content.encode("utf-8")),
            "undo_id": undo_entry["id"],
            "undo_depth": len(new_undo),
            "changes_made": True,
        }

    def undo_history(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self._lock:
            state = self._load_state()
        items = list(state.get("undo") or [])
        try:
            count = max(1, min(int(limit), MAX_UNDO))
        except (TypeError, ValueError):
            count = 20
        return [
            {
                "id": item.get("id", ""),
                "path": item.get("path", ""),
                "summary": item.get("summary", ""),
                "applied_at": item.get("applied_at", 0.0),
                "proposal_id": item.get("proposal_id", ""),
            }
            for item in items[-count:]
        ]

    def undo(self, *, confirm: bool = False) -> Dict[str, Any]:
        """Restore the previous content of the most recent applied change."""
        if confirm is not True:
            raise CodingWorkbenchError("confirm=true is required before an undo")
        with self._lock:
            state = self._load_state()
            undo_stack = list(state.get("undo") or [])
            if not undo_stack:
                raise CodingWorkbenchError("there is no applied change to undo")
            entry = undo_stack[-1]
            rel = self._relative_path(entry.get("path"))
            after = self._clean_proposed_content(entry.get("after"))
            before = entry.get("before")
            if before is not None:
                before = self._clean_proposed_content(before)
            current = self._read_existing(rel)
            if current is None:
                raise CodingWorkbenchError(
                    "the changed file is missing; undo would overwrite unknown state"
                )
            if _sha256_text(current) != _sha256_text(after):
                raise CodingWorkbenchError(
                    "the file changed after the workbench edit; refusing to overwrite it"
                )
            target = self._target_path(rel)
            if before is None:
                try:
                    target.unlink()
                except OSError as exc:
                    raise CodingWorkbenchError(f"{rel} could not be removed: {exc}") from None
            else:
                self._atomic_write_text(rel, before)
            new_undo = undo_stack[:-1]
            state["undo"] = new_undo
            self._record_history(
                state,
                "undo",
                path=rel,
                summary=str(entry.get("summary") or ""),
                proposal_id=str(entry.get("proposal_id") or ""),
            )
            try:
                self._save_state(state)
            except BaseException:
                # Put the applied content back if the journal cannot be saved.
                try:
                    if before is None:
                        self._atomic_write_text(rel, after)
                    else:
                        self._atomic_write_text(rel, after)
                except Exception:
                    pass
                state["undo"] = undo_stack
                raise
        return {
            "ok": True,
            "undone": entry.get("id", ""),
            "path": rel,
            "restored_existing": before is not None,
            "removed_new_file": before is None,
            "undo_depth": len(new_undo),
            "changes_made": True,
        }

    def history(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self._lock:
            state = self._load_state()
        items = list(state.get("history") or [])
        try:
            count = max(1, min(int(limit), MAX_HISTORY))
        except (TypeError, ValueError):
            count = 20
        return [dict(item) for item in items[-count:]]

    # ------------------------------------------------------------------
    # hint-only mode
    # ------------------------------------------------------------------
    def hint_only(self, task: str, *, provider: Any = None) -> Dict[str, Any]:
        """Give guidance from the model without proposing or writing any change."""
        clean_task = _clean_task(task)
        active = self._provider(provider)
        messages = [
            Message(
                role="system",
                content=(
                    "You are the OffGrid local coding helper in hint-only mode. "
                    "Give short, practical hints and questions that help the user solve "
                    "the task. Do not return a full solution, do not return JSON file "
                    "content, do not run commands, and do not claim files were changed."
                ),
            ),
            Message(role="user", content=clean_task),
        ]
        text = self._ask(active, messages, max_tokens=700)
        if not text:
            raise CodingWorkbenchError("the local model returned no hints; try again")
        return {
            "mode": "hint",
            "task": clean_task,
            "guidance": text,
            "content": text,
            "changed_files": [],
            "edited": False,
            "changes_made": False,
        }

    # ------------------------------------------------------------------
    # safe test checks
    # ------------------------------------------------------------------
    def _check_target(self, target: Any) -> Tuple[str, Path]:
        if target is None or target == "." or target == "":
            return ".", self.root
        if not isinstance(target, str):
            raise CodingWorkbenchError("a test target path must be text")
        raw = target.strip()
        if raw.endswith("/") and raw not in ("/",):
            raw = raw.rstrip("/")
        rel = self._relative_path(raw)
        path = self._target_path(rel)
        if is_link_like(path):
            raise CodingWorkbenchError("symbolic links and junctions are not available for test checks")
        if not path.exists():
            raise CodingWorkbenchError(f"test target does not exist: {rel}")
        if not (path.is_dir() or path.is_file()):
            raise CodingWorkbenchError(f"test target is not a file or folder: {rel}")
        return rel, path

    def _clamp_timeout(self, timeout: Any) -> float:
        if timeout is None:
            return CHECK_TIMEOUT_DEFAULT
        if isinstance(timeout, bool):
            raise CodingWorkbenchError("timeout must be a number of seconds")
        try:
            value = float(timeout)
        except (TypeError, ValueError):
            raise CodingWorkbenchError("timeout must be a number of seconds") from None
        if not math.isfinite(value):
            raise CodingWorkbenchError("timeout must be a finite number of seconds")
        return max(CHECK_TIMEOUT_MIN, min(CHECK_TIMEOUT_MAX, value))

    def _check_command(self, mode: str, target_rel: str, target_path: Path) -> List[str]:
        if mode not in CHECK_MODES:
            raise CodingWorkbenchError(
                "test mode must be one of: " + ", ".join(CHECK_MODES)
            )
        if mode == "pytest":
            return [sys.executable, "-m", "pytest", "-q", "--", str(target_path)]
        # unittest: use discovery so both folders and test files work without
        # turning a relative path into an import name by hand.
        if target_rel == ".":
            return [
                sys.executable,
                "-m",
                "unittest",
                "discover",
                "-s",
                str(self.root),
                "-t",
                str(self.root),
            ]
        if target_path.is_dir():
            return [
                sys.executable,
                "-m",
                "unittest",
                "discover",
                "-s",
                str(target_path),
                "-t",
                str(target_path),
            ]
        return [
            sys.executable,
            "-m",
            "unittest",
            "discover",
            "-s",
            str(target_path.parent),
            "-p",
            target_path.name,
        ]

    def _truncate_output(self, output: str) -> Tuple[str, bool]:
        text = str(output or "")
        if len(text) > CHECK_OUTPUT_LIMIT:
            marker = f"\n... output trimmed at {CHECK_OUTPUT_LIMIT} chars ..."
            keep = max(0, CHECK_OUTPUT_LIMIT - len(marker))
            return text[:keep] + marker, True
        return text, False

    def run_check(
        self,
        target: Optional[str] = ".",
        mode: str = DEFAULT_CHECK_MODE,
        timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Run only python -m unittest or python -m pytest on a workspace path."""
        if not isinstance(mode, str) or mode not in CHECK_MODES:
            raise CodingWorkbenchError(
                "test mode must be one of: " + ", ".join(CHECK_MODES)
            )
        rel, path = self._check_target(target)
        seconds = self._clamp_timeout(timeout)
        argv = self._check_command(mode, rel, path)
        started = time.monotonic()
        timed_out = False
        output = ""
        returncode = 1
        try:
            if self.check_runner is not None:
                raw = self.check_runner(argv, str(self.root), seconds)
                returncode, output, runner_timed_out = _coerce_result(raw)
                timed_out = bool(runner_timed_out)
            else:
                returncode, output, timed_out = _run_bounded_process(
                    argv, str(self.root), seconds
                )
                if timed_out:
                    output = (
                        output
                        + ("\n" if output else "")
                        + f"test check timed out after {seconds:g} seconds"
                    )
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            returncode = 124
            partial = exc.stdout or exc.stderr or ""
            if isinstance(partial, bytes):
                partial = partial.decode("utf-8", errors="replace")
            output = str(partial) + ("\n" if partial else "") + f"test check timed out after {seconds:g} seconds"
        except CodingWorkbenchError:
            raise
        except Exception as exc:  # noqa: BLE001 - report runner failure safely
            raise CodingWorkbenchError(f"the test check could not run: {exc}") from None
        elapsed = max(0.0, time.monotonic() - started)
        bounded, truncated = self._truncate_output(output)
        result = {
            "ok": returncode == 0 and not timed_out,
            "mode": mode,
            "target": rel,
            "command": argv,
            "policy": CHECK_POLICY,
            "returncode": returncode,
            "timed_out": timed_out,
            "truncated": truncated,
            "output": bounded,
            "duration_seconds": round(elapsed, 3),
            "timeout_seconds": seconds,
        }
        return result

    # ------------------------------------------------------------------
    # compact overview for the page
    # ------------------------------------------------------------------
    def overview(self) -> Dict[str, Any]:
        with self._lock:
            state = self._load_state()
        return {
            "pending": [self._public_proposal(item) for item in state["pending"]],
            "pending_count": len(state["pending"]),
            "undo": self.undo_history(),
            "undo_count": len(state["undo"]),
            "history": self.history(limit=10),
            "check_modes": list(CHECK_MODES),
            "check_policy": CHECK_POLICY,
            "hint_only_available": True,
        }
