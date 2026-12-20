#!/usr/bin/env python3
"""Run a small offline coding benchmark with OffGrid's real agent team.

The benchmark measures how often OffGrid finishes small, well-defined coding
tasks with a real local model.  It is a quality gate for prompts, tools and
orchestration, not a safety test.

How a task works:

* a fresh temporary workspace is filled with the task's starting files;
* OffGrid runs the task non-interactively against the given model endpoint
  (``python -m offgrid run ... --json --auto --offline``);
* the harness runs a hidden check that lives outside the workspace and decides
  pass or fail from the files in the workspace, not from the model's report;
* the temporary workspace is removed unless ``--keep`` is given.

The benchmark itself makes no network requests.  OffGrid talks only to the
endpoint you pass, and non-loopback endpoints are refused unless
``--allow-remote`` is given.

Usage::

    python3 scripts/offline_coding_benchmark.py --list
    python3 scripts/offline_coding_benchmark.py \\
        --endpoint http://127.0.0.1:8080/v1 --model qwen2.5-coder-7b
    python3 scripts/offline_coding_benchmark.py \\
        --endpoint http://127.0.0.1:11434/v1 --tasks add_slugify,parse_port --json

Exit codes: 0 when every selected task passes, 1 when any task fails, and 2
for a usage or configuration error (missing endpoint, remote endpoint refused,
unknown task name).
"""

from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]

DEFAULT_TIMEOUT_SECONDS = 300.0
CHECK_TIMEOUT_SECONDS = 30.0
MAX_CHECK_OUTPUT_CHARS = 2000
MAX_SOLVER_ERROR_CHARS = 1200
SKIP_DIR_NAMES = frozenset(
    {".offgrid", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
)
SKIP_SUFFIXES = frozenset({".pyc", ".pyo"})


class BenchmarkError(Exception):
    """A benchmark configuration or task-selection error."""


@dataclass(frozen=True)
class BenchmarkTask:
    """One small coding task with its starting files and a hidden check."""

    name: str
    kind: str
    prompt: str
    files: Dict[str, str]
    check_script: str


@dataclass
class SolverResult:
    """What happened when the solver (OffGrid) was asked to do one task."""

    returncode: Optional[int] = 0
    timed_out: bool = False
    stdout: str = ""
    stderr: str = ""


@dataclass
class TaskResult:
    """Pass or fail for one task, with bounded evidence."""

    name: str
    kind: str
    passed: bool
    duration_seconds: float
    solver_exit_code: Optional[int]
    solver_timed_out: bool
    changed_files: List[str]
    check_exit_code: int
    check_output: str
    solver_error: str = ""
    workspace: str = ""

    def as_dict(self) -> Dict[str, Any]:
        row: Dict[str, Any] = {
            "name": self.name,
            "kind": self.kind,
            "passed": self.passed,
            "duration_seconds": self.duration_seconds,
            "solver_exit_code": self.solver_exit_code,
            "solver_timed_out": self.solver_timed_out,
            "changed_files": list(self.changed_files),
            "check_exit_code": self.check_exit_code,
            "check_output": self.check_output,
        }
        if self.solver_error:
            row["solver_error"] = self.solver_error
        if self.workspace:
            row["workspace"] = self.workspace
        return row


# ---------------------------------------------------------------------------
# Endpoint and task selection
# ---------------------------------------------------------------------------
def is_loopback_endpoint(endpoint: str) -> bool:
    """True for localhost and loopback IP endpoints (http or https)."""
    try:
        parsed = urllib.parse.urlsplit(str(endpoint or "").strip())
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def validate_endpoint(endpoint: str, *, allow_remote: bool = False) -> str:
    """Check the model endpoint and return it without a trailing slash."""
    value = str(endpoint or "").strip()
    if not value:
        raise BenchmarkError(
            "an --endpoint URL is required, for example http://127.0.0.1:8080/v1"
        )
    try:
        parsed = urllib.parse.urlsplit(value)
    except ValueError:
        raise BenchmarkError("the endpoint is not a valid URL") from None
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise BenchmarkError(
            "the endpoint must be an http:// or https:// URL with a host"
        )
    if parsed.username or parsed.password:
        raise BenchmarkError("do not put credentials in the endpoint URL")
    if parsed.query or parsed.fragment:
        raise BenchmarkError("the endpoint URL must not contain a query or a fragment")
    if not allow_remote and not is_loopback_endpoint(value):
        raise BenchmarkError(
            "refusing non-loopback endpoint "
            + value
            + "; this benchmark is local-only. Use --allow-remote only for a host you trust."
        )
    trimmed = value.rstrip("/")
    return trimmed or value


# ---------------------------------------------------------------------------
# Built-in tasks
# ---------------------------------------------------------------------------
_CHECK_PREAMBLE = '''import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))


def expect(actual, expected, label):
    if actual != expected:
        raise AssertionError(f"{label}: expected {expected!r}, got {actual!r}")


def expect_true(value, label):
    if not value:
        raise AssertionError(label)
'''

_SLUGIFY_FIXTURE = '''import re


def slugify(text):
    """Turn text into a lowercase slug with single hyphens.

    Rules:
    - lowercase the text;
    - replace each run of characters other than a-z and 0-9 with one hyphen;
    - remove leading and trailing hyphens.

    Example: "Hello World!" -> "hello-world"
    """
    raise NotImplementedError("slugify is not implemented yet")
'''

_SLUGIFY_CHECK = _CHECK_PREAMBLE + '''
import textutil

expect(textutil.slugify("Hello World!"), "hello-world", "basic")
expect(textutil.slugify("  A--B  "), "a-b", "runs and trim")
expect(textutil.slugify("Python 3.9"), "python-3-9", "digits")
expect(textutil.slugify("!!!"), "", "punctuation only")
expect(textutil.slugify("Already Slugged_123"), "already-slugged-123", "underscore")
print("slugify checks passed")
'''

_PRICING_FIXTURE = '''def final_price(price, discount_percent):
    """Return the price after a percentage discount (0 to 100)."""
    return round(price * discount_percent / 100, 2)
'''

_PRICING_TEST_FIXTURE = '''import unittest

from pricing import final_price


class PricingTests(unittest.TestCase):
    def test_no_discount(self):
        self.assertEqual(final_price(100, 0), 100.0)

    def test_twenty_percent_off(self):
        self.assertEqual(final_price(50, 20), 40.0)

    def test_half_off(self):
        self.assertEqual(final_price(80, 50), 40.0)


if __name__ == "__main__":
    unittest.main()
'''

_PRICING_CHECK = _CHECK_PREAMBLE + '''
from pricing import final_price

expect(final_price(100, 0), 100.0, "no discount")
expect(final_price(50, 20), 40.0, "twenty percent off")
expect(final_price(80, 50), 40.0, "half off")
expect(final_price(19.99, 10), 17.99, "rounding")
expect(final_price(0, 25), 0.0, "zero price")
print("pricing checks passed")
'''

_LIMITS_FIXTURE = '''def clamp(value, low, high):
    """Return value limited to the range low..high, inclusive."""
    if low > high:
        raise ValueError("low must not be greater than high")
    return max(high, min(low, value))
'''

_LIMITS_CHECK = _CHECK_PREAMBLE + '''
import limits

expect(limits.clamp(5, 0, 10), 5, "inside range")
expect(limits.clamp(-3, 0, 10), 0, "below range")
expect(limits.clamp(12, 0, 10), 10, "above range")
expect(limits.clamp(7, 7, 7), 7, "single point")
expect(limits.clamp(-5, -10, -1), -5, "negative range")
raised = False
try:
    limits.clamp(1, 10, 0)
except ValueError:
    raised = True
expect_true(raised, "low > high must raise ValueError")
print("limits checks passed")
'''

_PORT_FIXTURE = '''def parse_port(text):
    """Parse a TCP port number from text.

    Return an int from 1 to 65535. Return None for empty text, non-numbers,
    or numbers outside that range. Surrounding whitespace is allowed.
    """
    return int(text)
'''

_PORT_CHECK = _CHECK_PREAMBLE + '''
import netutil

expect(netutil.parse_port("8080"), 8080, "normal")
expect(netutil.parse_port(" 443 "), 443, "spaces")
expect(netutil.parse_port("1"), 1, "lowest")
expect(netutil.parse_port("65535"), 65535, "highest")
expect(netutil.parse_port(""), None, "empty")
expect(netutil.parse_port("   "), None, "blank")
expect(netutil.parse_port("abc"), None, "text")
expect(netutil.parse_port("80.5"), None, "float text")
expect(netutil.parse_port("0"), None, "zero")
expect(netutil.parse_port("65536"), None, "too high")
expect(netutil.parse_port("-1"), None, "negative")
print("port checks passed")
'''

_GREET_FIXTURE = '''import argparse


def build_parser():
    parser = argparse.ArgumentParser(description="Print a greeting.")
    parser.add_argument("--name", default="friend", help="name to greet")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    print(f"Hello, {args.name}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

_GREET_CHECK = _CHECK_PREAMBLE + '''
import subprocess

def run_greet(*args):
    completed = subprocess.run(
        [sys.executable, "greet.py", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
    )
    if completed.returncode != 0:
        raise AssertionError(
            f"greet.py {args} exited {completed.returncode}: {completed.stderr.strip()}"
        )
    return completed.stdout.strip()

expect(run_greet("--name", "Ada"), "Hello, Ada.", "normal greeting")
expect(run_greet("--name", "Ada", "--shout"), "HELLO, ADA.", "shout greeting")
expect(run_greet("--shout"), "HELLO, FRIEND.", "shout default name")
expect(run_greet(), "Hello, friend.", "default greeting")
print("greet checks passed")
'''

TASKS: Tuple[BenchmarkTask, ...] = (
    BenchmarkTask(
        name="add_slugify",
        kind="add function",
        prompt=(
            "Implement slugify(text) in textutil.py so it follows its docstring. "
            "It must turn 'Hello World!' into 'hello-world', '  A--B  ' into 'a-b', "
            "'Python 3.9' into 'python-3-9', and '!!!' into ''. Keep the function "
            "name and signature. Add tests if you want, but the function must work "
            "on its own."
        ),
        files={"textutil.py": _SLUGIFY_FIXTURE},
        check_script=_SLUGIFY_CHECK,
    ),
    BenchmarkTask(
        name="fix_failing_test",
        kind="fix failing test",
        prompt=(
            "The tests in test_pricing.py fail because pricing.final_price() has a "
            "bug. Run the tests, then fix pricing.py so all tests pass. Do not change "
            "the tests. Keep the function name and signature."
        ),
        files={
            "pricing.py": _PRICING_FIXTURE,
            "test_pricing.py": _PRICING_TEST_FIXTURE,
        },
        check_script=_PRICING_CHECK,
    ),
    BenchmarkTask(
        name="fix_clamp_bug",
        kind="fix bug",
        prompt=(
            "limits.clamp(value, low, high) returns wrong answers for values inside "
            "the range. For example, clamp(5, 0, 10) returns 10 instead of 5. Fix the "
            "bug in limits.py, keep the ValueError when low > high, and keep the "
            "function name and signature. Add a test if you want."
        ),
        files={"limits.py": _LIMITS_FIXTURE},
        check_script=_LIMITS_CHECK,
    ),
    BenchmarkTask(
        name="parse_port",
        kind="handle bad input",
        prompt=(
            "Implement parse_port(text) in netutil.py according to its docstring. It "
            "must return None (not raise) for empty text, non-numbers, or numbers "
            "outside 1 to 65535. Surrounding spaces are allowed: parse_port(' 443 ') "
            "is 443. Valid inputs return an int."
        ),
        files={"netutil.py": _PORT_FIXTURE},
        check_script=_PORT_CHECK,
    ),
    BenchmarkTask(
        name="shout_flag",
        kind="add CLI flag",
        prompt=(
            "Add a --shout flag to greet.py. When --shout is given, print the same "
            "greeting in uppercase, still ending with a period. Without --shout, keep "
            "the current output. Commands: 'python greet.py --name Ada' must print "
            "'Hello, Ada.' and 'python greet.py --name Ada --shout' must print "
            "'HELLO, ADA.'."
        ),
        files={"greet.py": _GREET_FIXTURE},
        check_script=_GREET_CHECK,
    ),
)


def select_tasks(names: Optional[Iterable[str]]) -> List[BenchmarkTask]:
    """Return the requested tasks in the given order, or every task."""
    mapping = {task.name: task for task in TASKS}
    if names is None:
        return list(TASKS)
    selected: List[BenchmarkTask] = []
    seen = set()
    for raw in names:
        name = str(raw).strip()
        if not name:
            continue
        if name not in mapping:
            raise BenchmarkError(
                f"unknown task {name!r}; available tasks: " + ", ".join(mapping)
            )
        if name not in seen:
            seen.add(name)
            selected.append(mapping[name])
    if not selected:
        raise BenchmarkError("no tasks selected; pass --tasks name1,name2")
    return selected


# ---------------------------------------------------------------------------
# Solver and check execution
# ---------------------------------------------------------------------------
def _bounded(value: Any, limit: int) -> str:
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(text) <= limit:
        return text
    suffix = "...[truncated]"
    keep = max(0, limit - len(suffix))
    return text[:keep].rstrip() + suffix


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


def _solver_env() -> Dict[str, str]:
    env = dict(os.environ)
    root = str(REPO_ROOT)
    key = next((name for name in env if name.lower() == "pythonpath"), "PYTHONPATH")
    existing = env.get(key, "")
    parts = [root]
    if existing:
        parts.extend(
            part for part in existing.split(os.pathsep) if part and part != root
        )
    env[key] = os.pathsep.join(parts)
    env["NO_COLOR"] = "1"
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


def build_solver_command(
    task: BenchmarkTask,
    workspace: Path,
    *,
    endpoint: str,
    model: str = "",
    allow_remote: bool = False,
    python_executable: Optional[str] = None,
) -> List[str]:
    """Build the non-interactive OffGrid command used for one task."""
    python = python_executable or sys.executable
    command = [
        python,
        "-m",
        "offgrid",
        "run",
        "--workspace",
        str(workspace),
        "--endpoint",
        str(endpoint),
        "--json",
        "--auto",
        "--offline",
        "--no-color",
        "--no-memory",
        "--no-council-auto",
    ]
    if model:
        command.extend(["--model", str(model)])
    if allow_remote:
        command.append("--allow-remote")
    command.append(task.prompt)
    return command


def _stop_process_tree(process: "subprocess.Popen[str]") -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
            )
            return
        except (OSError, subprocess.SubprocessError):
            pass
        try:
            process.kill()
        except OSError:
            pass
        return
    try:
        os.killpg(os.getpgid(process.pid), signal.SIGKILL)
    except (OSError, ProcessLookupError):
        try:
            process.kill()
        except OSError:
            pass


def run_process(
    command: Sequence[str],
    *,
    cwd: Path,
    env: Dict[str, str],
    timeout: float,
) -> SolverResult:
    """Run a command without a terminal and stop its process tree on timeout."""
    kwargs: Dict[str, Any] = {}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        kwargs["start_new_session"] = True
    try:
        process = subprocess.Popen(
            list(command),
            cwd=str(cwd),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            **kwargs,
        )
    except OSError as exc:
        return SolverResult(
            returncode=-1,
            timed_out=False,
            stdout="",
            stderr=f"could not start the solver: {exc}",
        )
    timed_out = False
    stdout = ""
    stderr = ""
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _stop_process_tree(process)
        try:
            stdout, stderr = process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            try:
                process.kill()
            except OSError:
                pass
            try:
                stdout, stderr = process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                stdout, stderr = "", ""
    return SolverResult(
        returncode=process.returncode,
        timed_out=timed_out,
        stdout=stdout or "",
        stderr=stderr or "",
    )


Solver = Callable[[BenchmarkTask, Path], SolverResult]


def make_offgrid_solver(
    *,
    endpoint: str,
    model: str = "",
    allow_remote: bool = False,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    python_executable: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
) -> Solver:
    """Return a solver that runs the real OffGrid CLI for each task."""
    solver_env = dict(env) if env is not None else _solver_env()

    def solver(task: BenchmarkTask, workspace: Path) -> SolverResult:
        command = build_solver_command(
            task,
            workspace,
            endpoint=endpoint,
            model=model,
            allow_remote=allow_remote,
            python_executable=python_executable,
        )
        return run_process(command, cwd=workspace, env=solver_env, timeout=timeout)

    return solver


def snapshot_workspace(workspace: Path) -> Dict[str, str]:
    """Hash workspace files, skipping OffGrid state and Python caches."""
    result: Dict[str, str] = {}
    for path in sorted(workspace.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        relative = path.relative_to(workspace)
        if any(part in SKIP_DIR_NAMES for part in relative.parts):
            continue
        if path.suffix.lower() in SKIP_SUFFIXES:
            continue
        try:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            digest = "unreadable"
        result[relative.as_posix()] = digest
    return result


def diff_snapshots(before: Dict[str, str], after: Dict[str, str]) -> List[str]:
    changed = [
        path
        for path in set(before) | set(after)
        if before.get(path) != after.get(path)
    ]
    return sorted(changed)


def run_check(
    task: BenchmarkTask,
    workspace: Path,
    check_dir: Path,
    *,
    timeout: float = CHECK_TIMEOUT_SECONDS,
) -> Tuple[bool, str, int]:
    """Run the hidden check script outside the workspace."""
    check_dir.mkdir(parents=True, exist_ok=True)
    script_path = check_dir / "check.py"
    with script_path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(task.check_script)
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    command = [sys.executable, "-I", "-B", str(script_path)]
    try:
        completed = subprocess.run(
            command,
            cwd=str(workspace),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        output = _as_text(getattr(exc, "stdout", ""))
        error = _as_text(getattr(exc, "stderr", ""))
        combined = f"check timed out after {timeout:g}s"
        if output.strip():
            combined += "\n" + output
        if error.strip():
            combined += "\n" + error
        return False, _bounded(combined, MAX_CHECK_OUTPUT_CHARS), -1
    except OSError as exc:
        return False, f"could not start the check: {exc}", -1
    combined = completed.stdout or ""
    if completed.stderr:
        combined += ("\n" if combined else "") + completed.stderr
    return (
        completed.returncode == 0,
        _bounded(combined, MAX_CHECK_OUTPUT_CHARS),
        completed.returncode,
    )


# ---------------------------------------------------------------------------
# Benchmark runner and reports
# ---------------------------------------------------------------------------
def _write_task_files(workspace: Path, files: Dict[str, str]) -> None:
    for relative, content in files.items():
        target = workspace.joinpath(*relative.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)


def run_benchmark(
    tasks: Sequence[BenchmarkTask],
    *,
    endpoint: str,
    solver: Optional[Solver] = None,
    model: str = "",
    allow_remote: bool = False,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    check_timeout: float = CHECK_TIMEOUT_SECONDS,
    keep: bool = False,
    work_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """Run each task in a fresh workspace and return a JSON-ready report.

    ``solver`` may be replaced in tests with a function that edits the
    workspace directly.  The default solver runs the real OffGrid CLI.
    """
    task_list = list(tasks)
    if not task_list:
        raise BenchmarkError("no tasks to run")
    if solver is None:
        solver = make_offgrid_solver(
            endpoint=endpoint,
            model=model,
            allow_remote=allow_remote,
            timeout=timeout_seconds,
        )
    started = time.monotonic()
    parent = str(work_root) if work_root is not None else None
    if parent is not None:
        Path(parent).mkdir(parents=True, exist_ok=True)
    run_root = Path(tempfile.mkdtemp(prefix="offgrid-benchmark-", dir=parent))
    results: List[TaskResult] = []
    try:
        for index, task in enumerate(task_list, start=1):
            task_dir = run_root / f"{index:02d}-{task.name}"
            workspace = task_dir / "workspace"
            check_dir = task_dir / "check"
            workspace.mkdir(parents=True, exist_ok=True)
            check_dir.mkdir(parents=True, exist_ok=True)
            _write_task_files(workspace, task.files)
            before = snapshot_workspace(workspace)

            solver_started = time.monotonic()
            try:
                solver_result = solver(task, workspace)
            except Exception as exc:  # noqa: BLE001 - keep the run going
                solver_result = SolverResult(
                    returncode=-1,
                    stderr=f"solver failed: {type(exc).__name__}: {exc}",
                )
            solver_seconds = time.monotonic() - solver_started
            after = snapshot_workspace(workspace)
            changed_files = diff_snapshots(before, after)

            check_started = time.monotonic()
            check_ok, check_output, check_exit = run_check(
                task, workspace, check_dir, timeout=check_timeout
            )
            check_seconds = time.monotonic() - check_started

            solver_error = ""
            if solver_result.timed_out:
                message = f"solver timed out after {timeout_seconds:g}s"
                if solver_result.stderr.strip():
                    message += "\n" + solver_result.stderr.strip()
                solver_error = _bounded(message, MAX_SOLVER_ERROR_CHARS)
            elif solver_result.returncode not in (0, None):
                message = f"solver exited with code {solver_result.returncode}"
                if solver_result.stderr.strip():
                    message += "\n" + solver_result.stderr.strip()
                solver_error = _bounded(message, MAX_SOLVER_ERROR_CHARS)

            passed = bool(check_ok and not solver_result.timed_out)
            results.append(
                TaskResult(
                    name=task.name,
                    kind=task.kind,
                    passed=passed,
                    duration_seconds=round(solver_seconds + check_seconds, 2),
                    solver_exit_code=solver_result.returncode,
                    solver_timed_out=bool(solver_result.timed_out),
                    changed_files=changed_files,
                    check_exit_code=check_exit,
                    check_output=check_output,
                    solver_error=solver_error,
                    workspace=str(workspace) if keep else "",
                )
            )

        total = len(results)
        passed_count = sum(1 for row in results if row.passed)
        report: Dict[str, Any] = {
            "endpoint": endpoint,
            "model": model,
            "allow_remote": bool(allow_remote),
            "timeout_seconds": float(timeout_seconds),
            "tasks": [row.as_dict() for row in results],
            "passed": passed_count,
            "total": total,
            "pass_rate": (passed_count / total) if total else 0.0,
            "total_seconds": round(time.monotonic() - started, 2),
        }
        if keep:
            report["kept_root"] = str(run_root)
        return report
    finally:
        if not keep:
            shutil.rmtree(run_root, ignore_errors=True)


def render_text(report: Dict[str, Any]) -> str:
    """Turn a benchmark report into a short plain-text summary."""
    lines: List[str] = ["OffGrid offline coding benchmark"]
    header = "endpoint: " + str(report.get("endpoint", ""))
    if report.get("model"):
        header += " | model: " + str(report["model"])
    lines.append(header)
    timeout = report.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)
    lines.append(f"timeout: {float(timeout):g}s per task")
    lines.append("")
    for row in report.get("tasks", []):
        status = "PASS" if row.get("passed") else "FAIL"
        files = ", ".join(row.get("changed_files") or []) or "(no file changes)"
        if len(files) > 120:
            files = files[:117] + "..."
        lines.append(
            f"{status}  {row.get('name', ''):<20} "
            f"{float(row.get('duration_seconds', 0.0)):7.1f}s  files: {files}"
        )
        if row.get("solver_timed_out"):
            lines.append("      solver timed out")
        if row.get("solver_error") and not row.get("solver_timed_out"):
            for line in str(row["solver_error"]).splitlines()[:4]:
                lines.append("      solver: " + line[:160])
        if not row.get("passed"):
            detail = str(row.get("check_output") or "(no check output)")
            detail_lines = detail.splitlines()
            for line in detail_lines[:8]:
                lines.append("      check: " + line[:160])
            if len(detail_lines) > 8:
                lines.append("      check: ...")
        if row.get("workspace"):
            lines.append("      workspace: " + str(row["workspace"]))
    lines.append("")
    total = int(report.get("total", 0))
    passed = int(report.get("passed", 0))
    percent = int(round(float(report.get("pass_rate", 0.0)) * 100))
    lines.append(
        f"pass rate: {passed}/{total} ({percent}%) "
        f"in {float(report.get('total_seconds', 0.0)):.1f}s"
    )
    if report.get("kept_root"):
        lines.append("kept workspaces: " + str(report["kept_root"]))
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    epilog = (
        "examples:\n"
        "  python3 scripts/offline_coding_benchmark.py --list\n"
        "  python3 scripts/offline_coding_benchmark.py "
        "--endpoint http://127.0.0.1:8080/v1 --model qwen2.5-coder-7b\n"
        "  python3 scripts/offline_coding_benchmark.py "
        "--endpoint http://127.0.0.1:11434/v1 --tasks add_slugify,parse_port --json\n"
    )
    parser = argparse.ArgumentParser(
        prog="offline_coding_benchmark.py",
        description=(
            "Run a small offline coding benchmark with OffGrid's real agent team "
            "against a local OpenAI-compatible model server."
        ),
        epilog=epilog,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--endpoint",
        default="",
        help="local OpenAI-compatible base URL, for example http://127.0.0.1:8080/v1",
    )
    parser.add_argument(
        "--model",
        default="",
        help="model name to request (default: the server's first model)",
    )
    parser.add_argument(
        "--allow-remote",
        action="store_true",
        help="allow a non-loopback endpoint (not recommended)",
    )
    parser.add_argument(
        "--tasks",
        default="",
        metavar="NAMES",
        help="comma-separated task names to run (default: all)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        metavar="SECONDS",
        help=(
            "seconds allowed for each OffGrid task run "
            f"(default: {DEFAULT_TIMEOUT_SECONDS:g})"
        ),
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="machine-readable JSON report on stdout",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="list the built-in tasks and exit",
    )
    parser.add_argument(
        "--keep",
        action="store_true",
        help="keep the temporary task workspaces for inspection",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.list:
        if args.json:
            payload = {
                "tasks": [
                    {"name": task.name, "kind": task.kind, "prompt": task.prompt}
                    for task in TASKS
                ]
            }
            print(json.dumps(payload, indent=2))
            return 0
        print(f"Built-in benchmark tasks ({len(TASKS)}):")
        for task in TASKS:
            first_line = task.prompt.splitlines()[0]
            print(f"  {task.name:<18} {task.kind:<18} {first_line[:100]}")
        print()
        print("Run all tasks with a local model server, for example:")
        print(
            "  python3 scripts/offline_coding_benchmark.py "
            "--endpoint http://127.0.0.1:8080/v1 --model qwen2.5-coder-7b"
        )
        return 0
    try:
        endpoint = validate_endpoint(args.endpoint, allow_remote=args.allow_remote)
        if not math.isfinite(args.timeout) or args.timeout <= 0:
            raise BenchmarkError("--timeout must be a positive number of seconds")
        names = (
            [part.strip() for part in args.tasks.split(",") if part.strip()]
            if args.tasks
            else None
        )
        tasks = select_tasks(names)
    except BenchmarkError as exc:
        print("benchmark error: " + str(exc), file=sys.stderr)
        return 2
    report = run_benchmark(
        tasks,
        endpoint=endpoint,
        model=args.model,
        allow_remote=args.allow_remote,
        timeout_seconds=args.timeout,
        keep=args.keep,
    )
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(render_text(report))
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__":
    sys.exit(main())
