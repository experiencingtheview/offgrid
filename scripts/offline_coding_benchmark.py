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
import datetime
import hashlib
import ipaddress
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]

DEFAULT_TIMEOUT_SECONDS = 300.0
CHECK_TIMEOUT_SECONDS = 30.0
MAX_CHECK_OUTPUT_CHARS = 2000
MAX_SOLVER_ERROR_CHARS = 1200
SKIP_DIR_NAMES = frozenset(
    {".offgrid", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
)
SKIP_SUFFIXES = frozenset({".pyc", ".pyo"})
SCHEMA = "offgrid.coding-benchmark/1"
COMPARISON_SCHEMA = "offgrid.coding-benchmark-comparison/1"
HISTORY_SCHEMA = "offgrid.coding-benchmark-history/1"
DEFAULT_HISTORY_PATH = Path(".offgrid") / "benchmarks" / "coding-history.json"
MAX_BASELINE_BYTES = 4 * 1024 * 1024
MAX_BASELINE_TASKS = 1000
BASELINE_NAME_LIMIT = 200
MAX_HISTORY_BYTES = 4 * 1024 * 1024
MAX_HISTORY_RUNS = 100
MAX_HISTORY_TASKS = 500
MAX_HISTORY_CHANGED_FILES = 200
HISTORY_LIMIT_DEFAULT = 20
HISTORY_TIMESTAMP_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$"
)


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

_CART_CATALOG_FIXTURE = '''PRODUCTS = {"apple": 1.5, "bread": 3.0, "milk": 2.25}


def price_of(name, quantity):
    """Return the price for a product name and quantity."""
    return PRODUCTS.get(name, 0.0) * quantity
'''

_CART_CHECKOUT_FIXTURE = '''from catalog import price_of


def cart_total(items):
    """Return the rounded total for a list of (name, quantity) pairs."""
    total = 0.0
    for name, quantity in items:
        total += price_of(name, quantity)
    return int(total)
'''

_CART_CHECK = _CHECK_PREAMBLE + '''
import catalog
import checkout

expect(catalog.price_of("bread", 2), 6.0, "catalog price")
expect(checkout.cart_total([("apple", 2), ("milk", 1)]), 5.25, "mixed cart")
expect(checkout.cart_total([("bread", 3)]), 9.0, "bread cart")
expect(checkout.cart_total([]), 0.0, "empty cart")
for items in ([("unknown", 1)], [("apple", -1)]):
    raised = False
    try:
        checkout.cart_total(items)
    except ValueError:
        raised = True
    expect_true(raised, "invalid cart must raise ValueError: " + repr(items))
print("cart checks passed")
'''

_CONFIG_FIXTURE = '''import json
import sys


def parse_config(text):
    """Parse key=value lines into a dict of strings."""
    values = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip()
    return values


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: configtool.py FILE", file=sys.stderr)
        return 2
    try:
        with open(args[0], "r", encoding="utf-8") as handle:
            text = handle.read()
    except OSError as exc:
        print("error: " + str(exc), file=sys.stderr)
        return 2
    values = parse_config(text)
    print(json.dumps(values, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

_CONFIG_CHECK = _CHECK_PREAMBLE + r'''
import json
import subprocess
import tempfile

import configtool

expect(
    configtool.parse_config("name = demo\nport = 8080\n"),
    {"name": "demo", "port": 8080},
    "valid config",
)
expect(
    configtool.parse_config("# note\n\nname=Demo\nport= 443\n"),
    {"name": "Demo", "port": 443},
    "comments and spaces",
)
bad_configs = [
    "name = demo\n",
    "port = 8080\n",
    "name = \nport = 8080\n",
    "name = demo\nport = 0\n",
    "name = demo\nport = 65536\n",
    "name = demo\nport = abc\n",
    "name = demo\nport = 80.5\n",
    "name = demo\nbroken line\nport = 80\n",
]
for bad in bad_configs:
    raised = False
    try:
        configtool.parse_config(bad)
    except ValueError:
        raised = True
    expect_true(raised, "bad config must raise ValueError: " + repr(bad))


def run_cli(*args):
    return subprocess.run(
        [sys.executable, "configtool.py", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
    )


with tempfile.TemporaryDirectory() as tmp:
    from pathlib import Path

    good = Path(tmp) / "good.conf"
    good.write_text("name = demo\nport = 8080\n", encoding="utf-8")
    done = run_cli(str(good))
    expect(done.returncode, 0, "valid exit code")
    expect(json.loads(done.stdout), {"name": "demo", "port": 8080}, "valid stdout")
    expect(done.stderr, "", "valid stderr")
    bad = Path(tmp) / "bad.conf"
    bad.write_text("name = demo\nport = 70000\n", encoding="utf-8")
    done = run_cli(str(bad))
    expect(done.returncode, 2, "invalid exit code")
    expect(done.stdout, "", "invalid stdout")
    expect_true(bool(done.stderr.strip()), "invalid stderr")
    done = run_cli(str(Path(tmp) / "missing.conf"))
    expect(done.returncode, 2, "missing file exit code")
    expect(done.stdout, "", "missing file stdout")
    expect_true(bool(done.stderr.strip()), "missing file stderr")
    done = run_cli()
    expect(done.returncode, 2, "usage exit code")
    expect_true(bool(done.stderr.strip()), "usage stderr")
print("config checks passed")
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
    BenchmarkTask(
        name="fix_cart_total",
        kind="multi-file bug",
        prompt=(
            "checkout.py imports catalog.py. cart_total(items) must return the "
            "rounded total for (name, quantity) pairs. It must raise ValueError "
            "for an unknown product name or a negative quantity, and must keep "
            "two decimal places (for example cart_total([('apple', 2), ('milk', 1)]) "
            "is 5.25). Currently unknown products cost zero and totals are "
            "truncated. Fix catalog.py and checkout.py as needed. Keep the "
            "module, function names and signatures."
        ),
        files={
            "catalog.py": _CART_CATALOG_FIXTURE,
            "checkout.py": _CART_CHECKOUT_FIXTURE,
        },
        check_script=_CART_CHECK,
    ),
    BenchmarkTask(
        name="fix_config_cli",
        kind="CLI validation",
        prompt=(
            "Fix configtool.py. parse_config(text) must parse key=value lines "
            "(blank lines and # comments are ignored), require a non-empty name "
            "and an integer port from 1 to 65535, and return a dict with name as "
            "text and port as an int. Invalid config lines must raise ValueError. "
            "The command 'python configtool.py FILE' must print the sorted JSON "
            "object and exit 0 when valid, or print an error to stderr and exit 2 "
            "when invalid, missing, or given the wrong number of arguments. Keep "
            "the function names and signatures."
        ),
        files={"configtool.py": _CONFIG_FIXTURE},
        check_script=_CONFIG_CHECK,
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


def _utc_timestamp() -> str:
    """Return the current UTC time in the project's RFC 3339 style."""
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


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
    baseline: Optional[Mapping[str, Any]] = None,
    baseline_label: str = "",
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
            "schema": SCHEMA,
            "generated_at": _utc_timestamp(),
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
        if baseline is not None:
            report["comparison"] = compare_reports(
                report, baseline, baseline_label=baseline_label
            )
        return report
    finally:
        if not keep:
            shutil.rmtree(run_root, ignore_errors=True)


def _finite_number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BenchmarkError(label + " must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise BenchmarkError(label + " must be finite")
    return number


def _report_task_map(
    report: Any, *, label: str = "report"
) -> Tuple[Dict[str, Dict[str, Any]], List[str]]:
    """Validate a report or baseline and return its task rows in order."""
    if not isinstance(report, Mapping):
        raise BenchmarkError(label + " must be a JSON object")
    schema = report.get("schema")
    if schema is not None:
        if not isinstance(schema, str) or schema != SCHEMA:
            raise BenchmarkError(
                label
                + " has an unsupported schema; expected "
                + SCHEMA
                + ", got "
                + repr(schema)[:80]
            )
    tasks = report.get("tasks")
    if not isinstance(tasks, list):
        raise BenchmarkError(label + " has no tasks list")
    if not tasks:
        raise BenchmarkError(label + " has no tasks")
    if len(tasks) > MAX_BASELINE_TASKS:
        raise BenchmarkError(
            label + f" has too many tasks (maximum {MAX_BASELINE_TASKS})"
        )
    rows: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    for index, row in enumerate(tasks, start=1):
        if not isinstance(row, Mapping):
            raise BenchmarkError(f"{label} task {index} must be an object")
        raw_name = row.get("name")
        if not isinstance(raw_name, str):
            raise BenchmarkError(f"{label} task {index} has an invalid name")
        name = raw_name.strip()
        if (
            not name
            or len(name) > BASELINE_NAME_LIMIT
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in name)
        ):
            raise BenchmarkError(f"{label} task {index} has an invalid name")
        if name in rows:
            raise BenchmarkError(f"{label} lists task {name!r} more than once")
        passed = row.get("passed")
        if not isinstance(passed, bool):
            raise BenchmarkError(
                f"{label} task {name!r} has a non-boolean passed value"
            )
        duration = _finite_number(
            row.get("duration_seconds", 0.0),
            f"{label} task {name!r} duration_seconds",
        )
        if duration < 0:
            raise BenchmarkError(
                f"{label} task {name!r} duration_seconds must not be negative"
            )
        raw_kind = row.get("kind", "")
        kind = raw_kind[:80] if isinstance(raw_kind, str) else ""
        rows[name] = {
            "name": name,
            "kind": kind,
            "passed": passed,
            "duration_seconds": duration,
        }
        order.append(name)
    return rows, order


def _report_summary(
    report: Mapping[str, Any],
    label: str,
    rows: Mapping[str, Dict[str, Any]],
) -> Tuple[float, float]:
    pass_rate = sum(1 for row in rows.values() if row["passed"]) / len(rows)
    total_seconds = sum(float(row["duration_seconds"]) for row in rows.values())
    if report.get("total_seconds") is not None:
        total_seconds = _finite_number(
            report.get("total_seconds"), label + " total_seconds"
        )
        if total_seconds < 0:
            raise BenchmarkError(label + " total_seconds must not be negative")
    return pass_rate, total_seconds


def load_baseline(path: Any) -> Dict[str, Any]:
    """Read and validate a saved benchmark baseline report."""
    raw_path = str(path or "").strip()
    if not raw_path:
        raise BenchmarkError("a baseline file path is required")
    target = Path(raw_path).expanduser()
    try:
        if not target.exists():
            raise BenchmarkError(f"baseline file was not found: {target}")
        if target.is_dir():
            raise BenchmarkError(f"baseline path is a directory: {target}")
        if not target.is_file():
            raise BenchmarkError(f"baseline path is not a regular file: {target}")
        if target.stat().st_size > MAX_BASELINE_BYTES:
            raise BenchmarkError(
                f"baseline file is too large (maximum {MAX_BASELINE_BYTES // (1024 * 1024)} MiB)"
            )
        text = target.read_text(encoding="utf-8")
    except BenchmarkError:
        raise
    except (OSError, UnicodeError) as exc:
        raise BenchmarkError(f"could not read baseline {target}: {exc}") from None

    def _reject_constant(value: str) -> Any:
        raise ValueError("non-finite number: " + value)

    try:
        report = json.loads(text, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        raise BenchmarkError(f"baseline is not valid JSON: {target}") from None
    rows, _order = _report_task_map(report, label="baseline")
    _report_summary(report, "baseline", rows)
    return report


def validate_baseline_destination(path: Any) -> Path:
    """Check that a baseline output path can be a regular JSON file."""
    raw_path = str(path or "").strip()
    if not raw_path:
        raise BenchmarkError("a baseline file path is required")
    target = Path(raw_path).expanduser()
    try:
        if target.is_symlink():
            raise BenchmarkError(
                f"baseline path must not be a symbolic link: {target}"
            )
        if target.exists() and target.is_dir():
            raise BenchmarkError(f"baseline path is a directory: {target}")
        parent = target.parent
        if not parent.exists():
            raise BenchmarkError(f"baseline folder was not found: {parent}")
        if not parent.is_dir():
            raise BenchmarkError(f"baseline parent is not a folder: {parent}")
    except BenchmarkError:
        raise
    except OSError as exc:
        raise BenchmarkError(
            f"could not inspect baseline path {target}: {exc}"
        ) from None
    return target


def save_baseline(path: Any, report: Mapping[str, Any]) -> Path:
    """Write a report as a baseline JSON file with one atomic replace."""
    target = validate_baseline_destination(path)
    if not isinstance(report, Mapping):
        raise BenchmarkError("benchmark report must be an object")
    payload = {
        key: value for key, value in dict(report).items() if key != "comparison"
    }
    try:
        data = (
            json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise BenchmarkError(
            f"baseline report is not valid JSON: {exc}"
        ) from None
    temporary: Optional[Path] = None
    try:
        descriptor, name = tempfile.mkstemp(
            prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
        )
        temporary = Path(name)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(str(temporary), str(target))
        temporary = None
    except OSError as exc:
        raise BenchmarkError(f"could not save baseline {target}: {exc}") from None
    finally:
        if temporary is not None:
            try:
                temporary.unlink()
            except OSError:
                pass
    return target


def compare_reports(
    current: Mapping[str, Any],
    baseline: Mapping[str, Any],
    *,
    baseline_label: str = "",
) -> Dict[str, Any]:
    """Compare a current benchmark report with a saved baseline report."""
    current_rows, current_order = _report_task_map(
        current, label="current report"
    )
    baseline_rows, baseline_order = _report_task_map(baseline, label="baseline")
    current_rate, current_seconds = _report_summary(
        current, "current report", current_rows
    )
    baseline_rate, baseline_seconds = _report_summary(
        baseline, "baseline", baseline_rows
    )
    improved: List[str] = []
    regressed: List[str] = []
    same: List[str] = []
    new: List[str] = []
    missing: List[str] = []
    missing_passed: List[str] = []
    rows_out: List[Dict[str, Any]] = []

    for name in current_order:
        row = current_rows[name]
        old = baseline_rows.get(name)
        if old is None:
            new.append(name)
            rows_out.append(
                {
                    "name": name,
                    "kind": row["kind"],
                    "status": "new",
                    "baseline_passed": None,
                    "current_passed": row["passed"],
                    "baseline_duration_seconds": None,
                    "current_duration_seconds": round(row["duration_seconds"], 2),
                    "duration_delta_seconds": None,
                }
            )
            continue
        if row["passed"] and not old["passed"]:
            status = "improved"
            improved.append(name)
        elif old["passed"] and not row["passed"]:
            status = "regressed"
            regressed.append(name)
        else:
            status = "same"
            same.append(name)
        rows_out.append(
            {
                "name": name,
                "kind": row["kind"] or old["kind"],
                "status": status,
                "baseline_passed": old["passed"],
                "current_passed": row["passed"],
                "baseline_duration_seconds": round(old["duration_seconds"], 2),
                "current_duration_seconds": round(row["duration_seconds"], 2),
                "duration_delta_seconds": round(
                    row["duration_seconds"] - old["duration_seconds"], 2
                ),
            }
        )

    for name in baseline_order:
        if name in current_rows:
            continue
        old = baseline_rows[name]
        missing.append(name)
        if old["passed"]:
            missing_passed.append(name)
        rows_out.append(
            {
                "name": name,
                "kind": old["kind"],
                "status": "missing",
                "baseline_passed": old["passed"],
                "current_passed": None,
                "baseline_duration_seconds": round(old["duration_seconds"], 2),
                "current_duration_seconds": None,
                "duration_delta_seconds": None,
            }
        )

    counts = {
        "improved": len(improved),
        "regressed": len(regressed),
        "same": len(same),
        "new": len(new),
        "missing": len(missing),
        "missing_passed": len(missing_passed),
    }
    baseline_schema = baseline.get("schema") if isinstance(baseline, Mapping) else None
    return {
        "schema": COMPARISON_SCHEMA,
        "baseline": _bounded(baseline_label, 300) if baseline_label else "",
        "baseline_schema": baseline_schema if isinstance(baseline_schema, str) else "legacy",
        "current_pass_rate": round(current_rate, 4),
        "baseline_pass_rate": round(baseline_rate, 4),
        "pass_rate_delta": round(current_rate - baseline_rate, 4),
        "current_total_seconds": round(current_seconds, 2),
        "baseline_total_seconds": round(baseline_seconds, 2),
        "total_seconds_delta": round(current_seconds - baseline_seconds, 2),
        "improved": improved,
        "regressed": regressed,
        "new": new,
        "missing": missing,
        "missing_passed": missing_passed,
        "same": same,
        "counts": counts,
        "tasks": rows_out,
    }


def _render_comparison(comparison: Mapping[str, Any]) -> List[str]:
    label = str(comparison.get("baseline") or "")
    lines: List[str] = ["", "comparison" + (" with " + label if label else "")]
    current_rate = float(comparison.get("current_pass_rate", 0.0))
    baseline_rate = float(comparison.get("baseline_pass_rate", 0.0))
    delta_rate = float(comparison.get("pass_rate_delta", 0.0))
    lines.append(
        f"  pass rate: {baseline_rate * 100:.0f}% -> {current_rate * 100:.0f}% "
        f"({delta_rate * 100:+.0f} percentage points)"
    )
    lines.append(
        f"  total seconds: {float(comparison.get('baseline_total_seconds', 0.0)):.1f}s -> "
        f"{float(comparison.get('current_total_seconds', 0.0)):.1f}s "
        f"({float(comparison.get('total_seconds_delta', 0.0)):+.1f}s)"
    )
    for key, label in (
        ("improved", "improved"),
        ("regressed", "regressed"),
        ("new", "new"),
        ("missing", "missing"),
    ):
        names = [str(name) for name in (comparison.get(key) or [])]
        if names:
            shown = ", ".join(names[:20])
            if len(names) > 20:
                shown += f" ... (+{len(names) - 20} more)"
            lines.append(f"  {label}: {shown}")
        elif key in ("improved", "regressed"):
            lines.append(f"  {label}: (none)")
    missing_passed = [str(name) for name in (comparison.get("missing_passed") or [])]
    if missing_passed:
        shown = ", ".join(missing_passed[:20])
        if len(missing_passed) > 20:
            shown += f" ... (+{len(missing_passed) - 20} more)"
        lines.append("  missing passed (coverage loss): " + shown)
    changed = [
        row
        for row in (comparison.get("tasks") or [])
        if isinstance(row, Mapping) and row.get("status") != "same"
    ]
    for row in changed[:20]:
        old = row.get("baseline_passed")
        new = row.get("current_passed")
        old_text = "-" if old is None else ("PASS" if old else "FAIL")
        new_text = "-" if new is None else ("PASS" if new else "FAIL")
        lines.append(
            f"  {row.get('name', '')}: {old_text} -> {new_text} ({row.get('status', '')})"
        )
    if len(changed) > 20:
        lines.append(f"  ... {len(changed) - 20} more changed task(s)")
    return lines


def _history_text(value: Any, limit: int) -> str:
    text = "".join(
        " " if ord(ch) < 32 or ord(ch) == 127 else ch for ch in str(value or "")
    )
    return _bounded(text, limit)


def _offgrid_version() -> str:
    try:
        text = (REPO_ROOT / "offgrid" / "__init__.py").read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return ""
    match = re.search(
        r"^__version__\s*=\s*['\"]([^'\"]+)['\"]", text, re.MULTILINE
    )
    return _history_text(match.group(1), 80) if match else ""


def history_endpoint_label(endpoint: Any) -> str:
    """Return an endpoint label with credentials, query and fragment removed."""
    raw = _history_text(endpoint, 500)
    try:
        parsed = urllib.parse.urlsplit(raw)
        host = parsed.hostname or ""
        port = parsed.port
    except ValueError:
        parsed = None
        host = ""
        port = None
    if parsed is not None and parsed.scheme and host:
        netloc = host
        if ":" in host and not host.startswith("["):
            netloc = "[" + host + "]"
        if port is not None:
            netloc += f":{port}"
        path = parsed.path.rstrip("/")
        return _history_text(f"{parsed.scheme}://{netloc}{path}", 300)
    return _history_text(raw.split("@")[-1].split("?")[0].split("#")[0], 300)


def _history_baseline_label(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    name = text.replace("\\", "/").rsplit("/", 1)[-1]
    if not name or name in (".", ".."):
        name = text
    return _history_text(name, 200)


def _history_name_list(values: Any, *, max_items: int = 50) -> List[str]:
    if not isinstance(values, (list, tuple)):
        return []
    names: List[str] = []
    for item in values:
        if len(names) >= max_items:
            break
        if not isinstance(item, str):
            continue
        name = _history_text(item, BASELINE_NAME_LIMIT)
        if name and name not in names:
            names.append(name)
    return names


def _finite_or(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    number = float(value)
    return number if math.isfinite(number) else default


def _compact_history_comparison(
    comparison: Any, *, baseline_label_override: str = ""
) -> Optional[Dict[str, Any]]:
    if not isinstance(comparison, Mapping):
        return None
    regressed = _history_name_list(comparison.get("regressed"))
    missing_passed = _history_name_list(comparison.get("missing_passed"))
    delta_rate = round(_finite_or(comparison.get("pass_rate_delta")), 4)
    if regressed or missing_passed:
        status = "regressed"
    elif delta_rate > 0:
        status = "improved"
    elif delta_rate < 0:
        status = "regressed"
    else:
        status = "same"
    label = (
        _history_text(baseline_label_override, 200)
        if baseline_label_override
        else _history_baseline_label(comparison.get("baseline"))
    )
    return {
        "baseline": label,
        "baseline_schema": _history_text(comparison.get("baseline_schema"), 40),
        "current_pass_rate": round(_finite_or(comparison.get("current_pass_rate")), 4),
        "baseline_pass_rate": round(_finite_or(comparison.get("baseline_pass_rate")), 4),
        "pass_rate_delta": delta_rate,
        "current_total_seconds": round(
            _finite_or(comparison.get("current_total_seconds")), 2
        ),
        "baseline_total_seconds": round(
            _finite_or(comparison.get("baseline_total_seconds")), 2
        ),
        "total_seconds_delta": round(
            _finite_or(comparison.get("total_seconds_delta")), 2
        ),
        "status": status,
        "improved": _history_name_list(comparison.get("improved")),
        "regressed": regressed,
        "new": _history_name_list(comparison.get("new")),
        "missing": _history_name_list(comparison.get("missing")),
        "missing_passed": missing_passed,
    }


def _history_file_list(values: Any, *, max_items: int = 50) -> List[str]:
    if not isinstance(values, (list, tuple)):
        return []
    files: List[str] = []
    for item in values:
        if len(files) >= max_items:
            break
        if not isinstance(item, str):
            continue
        name = _history_text(item, 300)
        if name and name not in files:
            files.append(name)
    return files


def _report_for_history_comparison(entry: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "schema": SCHEMA,
        "generated_at": entry.get("generated_at"),
        "tasks": [
            {
                "name": task.get("name"),
                "kind": task.get("kind", ""),
                "passed": task.get("passed"),
                "duration_seconds": task.get("duration_seconds", 0.0),
            }
            for task in entry.get("tasks", [])
            if isinstance(task, Mapping)
        ],
        "passed": entry.get("passed"),
        "total": entry.get("total"),
        "pass_rate": entry.get("pass_rate"),
        "total_seconds": entry.get("total_seconds"),
    }


def build_history_entry(
    report: Mapping[str, Any], *, previous: Optional[Mapping[str, Any]] = None
) -> Dict[str, Any]:
    """Make one bounded history entry from a benchmark report.

    Prompts, check output, solver errors and workspace paths are omitted.
    """
    rows, order = _report_task_map(report, label="current report")
    rate, total_seconds = _report_summary(report, "current report", rows)
    raw_tasks = report.get("tasks") if isinstance(report, Mapping) else []
    raw_by_name: Dict[str, Mapping[str, Any]] = {}
    if isinstance(raw_tasks, list):
        for item in raw_tasks:
            if isinstance(item, Mapping) and isinstance(item.get("name"), str):
                raw_by_name.setdefault(item["name"].strip(), item)
    tasks_out: List[Dict[str, Any]] = []
    aggregate_files: List[str] = []
    for name in order:
        row = rows[name]
        raw = raw_by_name.get(name, {})
        changed = _history_file_list(raw.get("changed_files") if isinstance(raw, Mapping) else None)
        for path in changed:
            if path not in aggregate_files:
                aggregate_files.append(path)
        tasks_out.append(
            {
                "name": name,
                "kind": row["kind"],
                "passed": bool(row["passed"]),
                "duration_seconds": round(float(row["duration_seconds"]), 2),
                "changed_files": changed,
            }
        )
    generated_at = str(report.get("generated_at") or "").strip()
    if not HISTORY_TIMESTAMP_RE.fullmatch(generated_at):
        generated_at = _utc_timestamp()
    passed_count = sum(1 for row in tasks_out if row["passed"])
    normalized_current = {
        "schema": SCHEMA,
        "generated_at": generated_at,
        "tasks": [
            {
                "name": row["name"],
                "kind": row["kind"],
                "passed": row["passed"],
                "duration_seconds": row["duration_seconds"],
            }
            for row in tasks_out
        ],
        "passed": passed_count,
        "total": len(tasks_out),
        "pass_rate": rate,
        "total_seconds": total_seconds,
    }
    previous_comparison: Optional[Dict[str, Any]] = None
    if previous is not None:
        _validate_history_entry(previous, 0)
        previous_report = _report_for_history_comparison(previous)
        previous_label = str(previous.get("generated_at") or "")
        comparison = compare_reports(
            normalized_current, previous_report, baseline_label=previous_label
        )
        previous_comparison = _compact_history_comparison(
            comparison, baseline_label_override=previous_label
        )
    baseline_comparison = _compact_history_comparison(report.get("comparison"))
    return {
        "generated_at": generated_at,
        "app_version": _offgrid_version(),
        "python": _history_text(sys.version.split()[0], 40),
        "platform": _history_text(sys.platform, 40),
        "model": _history_text(report.get("model"), 200),
        "endpoint": history_endpoint_label(report.get("endpoint")),
        "passed": passed_count,
        "total": len(tasks_out),
        "pass_rate": round(rate, 4),
        "total_seconds": round(total_seconds, 2),
        "changed_files": sorted(aggregate_files)[:MAX_HISTORY_CHANGED_FILES],
        "tasks": tasks_out,
        "previous": previous_comparison,
        "baseline": baseline_comparison,
    }


def default_history_path() -> Path:
    """Return the default private local benchmark history file."""
    return REPO_ROOT / DEFAULT_HISTORY_PATH


def _is_link_path(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        checker = getattr(path, "is_junction", None)
        return bool(checker()) if callable(checker) else False
    except OSError:
        return False


def _same_path(first: Path, second: Path) -> bool:
    return os.path.normcase(os.path.abspath(str(first))) == os.path.normcase(
        os.path.abspath(str(second))
    )


def _ensure_default_history_parent() -> Path:
    base = REPO_ROOT / ".offgrid"
    parent = base / "benchmarks"
    for folder in (base, parent):
        if _is_link_path(folder):
            raise BenchmarkError(
                f"history folder must not be a link or junction: {folder}"
            )
        if folder.exists() and not folder.is_dir():
            raise BenchmarkError(f"history folder is not a directory: {folder}")
    try:
        base.mkdir(mode=0o700, parents=True, exist_ok=True)
        parent.mkdir(mode=0o700, exist_ok=True)
        os.chmod(str(parent), 0o700)
    except OSError as exc:
        raise BenchmarkError(
            f"could not create the history folder {parent}: {exc}"
        ) from None
    return parent


def validate_history_destination(path: Any, *, create_parents: bool = False) -> Path:
    """Check that a history output path is a safe regular JSON file."""
    raw_path = str(path or "").strip()
    if not raw_path:
        raise BenchmarkError("a history file path is required")
    target = Path(raw_path).expanduser()
    try:
        if _is_link_path(target):
            raise BenchmarkError(
                f"history path must not be a link or junction: {target}"
            )
        if target.exists() and target.is_dir():
            raise BenchmarkError(f"history path is a directory: {target}")
        parent = target.parent
        if create_parents and _same_path(parent, default_history_path().parent):
            _ensure_default_history_parent()
        if _is_link_path(parent):
            raise BenchmarkError(
                f"history folder must not be a link or junction: {parent}"
            )
        if not parent.exists():
            raise BenchmarkError(f"history folder was not found: {parent}")
        if not parent.is_dir():
            raise BenchmarkError(f"history parent is not a folder: {parent}")
    except BenchmarkError:
        raise
    except OSError as exc:
        raise BenchmarkError(
            f"could not inspect history path {target}: {exc}"
        ) from None
    return target


def _validate_history_changed_files(values: Any, label: str) -> None:
    if not isinstance(values, list):
        raise BenchmarkError(label + " must be a list")
    if len(values) > MAX_HISTORY_CHANGED_FILES:
        raise BenchmarkError(
            label
            + f" has too many changed files (maximum {MAX_HISTORY_CHANGED_FILES})"
        )
    for item in values:
        if not isinstance(item, str) or not item:
            raise BenchmarkError(label + " has an invalid file name")
        if len(item) > 300 or any(ord(ch) < 32 or ord(ch) == 127 for ch in item):
            raise BenchmarkError(label + " has an invalid file name")


def _validate_history_entry(entry: Any, index: int) -> None:
    label = f"history run {index}"
    if not isinstance(entry, Mapping):
        raise BenchmarkError(label + " must be an object")
    generated_at = entry.get("generated_at")
    if (
        not isinstance(generated_at, str)
        or len(generated_at) > 64
        or not HISTORY_TIMESTAMP_RE.fullmatch(generated_at)
    ):
        raise BenchmarkError(label + " has an invalid generated_at timestamp")
    for key, limit in (
        ("app_version", 80),
        ("python", 200),
        ("platform", 200),
        ("model", 200),
        ("endpoint", 300),
    ):
        value = entry.get(key, "")
        if not isinstance(value, str) or len(value) > limit:
            raise BenchmarkError(label + " has an invalid " + key)
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
            raise BenchmarkError(label + " has an invalid " + key)
    passed = entry.get("passed")
    total = entry.get("total")
    if isinstance(passed, bool) or not isinstance(passed, int) or passed < 0:
        raise BenchmarkError(label + " has an invalid passed count")
    if isinstance(total, bool) or not isinstance(total, int):
        raise BenchmarkError(label + " has an invalid total count")
    if total <= 0 or total > MAX_HISTORY_TASKS:
        raise BenchmarkError(
            label + f" total must be between 1 and {MAX_HISTORY_TASKS}"
        )
    if passed > total:
        raise BenchmarkError(label + " passed count is larger than total")
    rate = _finite_number(entry.get("pass_rate"), label + " pass_rate")
    if rate < 0 or rate > 1:
        raise BenchmarkError(label + " pass_rate must be between 0 and 1")
    seconds = _finite_number(entry.get("total_seconds"), label + " total_seconds")
    if seconds < 0:
        raise BenchmarkError(label + " total_seconds must not be negative")
    _validate_history_changed_files(entry.get("changed_files"), label + " changed_files")
    tasks = entry.get("tasks")
    if not isinstance(tasks, list):
        raise BenchmarkError(label + " has no tasks list")
    if len(tasks) != total:
        raise BenchmarkError(label + " tasks list does not match total")
    names = set()
    for task_index, task in enumerate(tasks, start=1):
        task_label = f"{label} task {task_index}"
        if not isinstance(task, Mapping):
            raise BenchmarkError(task_label + " must be an object")
        name = task.get("name")
        if (
            not isinstance(name, str)
            or not name.strip()
            or len(name) > BASELINE_NAME_LIMIT
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in name)
        ):
            raise BenchmarkError(task_label + " has an invalid name")
        if name in names:
            raise BenchmarkError(label + " lists task " + repr(name) + " more than once")
        names.add(name)
        kind = task.get("kind", "")
        if not isinstance(kind, str) or len(kind) > 80:
            raise BenchmarkError(task_label + " has an invalid kind")
        if not isinstance(task.get("passed"), bool):
            raise BenchmarkError(task_label + " has a non-boolean passed value")
        duration = _finite_number(
            task.get("duration_seconds", 0.0), task_label + " duration_seconds"
        )
        if duration < 0:
            raise BenchmarkError(task_label + " duration_seconds must not be negative")
        _validate_history_changed_files(
            task.get("changed_files"), task_label + " changed_files"
        )
    for key in ("previous", "baseline"):
        comparison = entry.get(key)
        if comparison is not None and not isinstance(comparison, Mapping):
            raise BenchmarkError(label + " has an invalid " + key + " comparison")


def _validate_history_document(document: Any) -> Dict[str, Any]:
    if not isinstance(document, Mapping):
        raise BenchmarkError("history must be a JSON object")
    schema = document.get("schema")
    if not isinstance(schema, str) or schema != HISTORY_SCHEMA:
        raise BenchmarkError(
            "history has an unsupported schema; expected "
            + HISTORY_SCHEMA
            + ", got "
            + repr(schema)[:80]
        )
    updated_at = document.get("updated_at", "")
    if not isinstance(updated_at, str) or len(updated_at) > 64:
        raise BenchmarkError("history has an invalid updated_at timestamp")
    if updated_at and not HISTORY_TIMESTAMP_RE.fullmatch(updated_at):
        raise BenchmarkError("history has an invalid updated_at timestamp")
    runs = document.get("runs")
    if not isinstance(runs, list):
        raise BenchmarkError("history has no runs list")
    if len(runs) > MAX_HISTORY_RUNS:
        raise BenchmarkError(
            f"history has too many runs (maximum {MAX_HISTORY_RUNS})"
        )
    for index, entry in enumerate(runs, start=1):
        _validate_history_entry(entry, index)
    return dict(document)


def load_history(path: Any, *, missing_ok: bool = False) -> Dict[str, Any]:
    """Read and validate the local benchmark history file."""
    raw_path = str(path or "").strip()
    if not raw_path:
        raise BenchmarkError("a history file path is required")
    target = Path(raw_path).expanduser()
    try:
        if _is_link_path(target):
            raise BenchmarkError(
                f"history path must not be a link or junction: {target}"
            )
        if _is_link_path(target.parent) or (
            _same_path(target, default_history_path())
            and _is_link_path(REPO_ROOT / ".offgrid")
        ):
            raise BenchmarkError(
                f"history folder must not be a link or junction: {target.parent}"
            )
        if not target.exists():
            if missing_ok:
                return {"schema": HISTORY_SCHEMA, "updated_at": "", "runs": []}
            raise BenchmarkError(f"history file was not found: {target}")
        if target.is_dir():
            raise BenchmarkError(f"history path is a directory: {target}")
        if not target.is_file():
            raise BenchmarkError(f"history path is not a regular file: {target}")
        if target.stat().st_size > MAX_HISTORY_BYTES:
            raise BenchmarkError(
                "history file is too large (maximum "
                f"{MAX_HISTORY_BYTES // (1024 * 1024)} MiB)"
            )
        text = target.read_text(encoding="utf-8")
    except BenchmarkError:
        raise
    except (OSError, UnicodeError) as exc:
        raise BenchmarkError(f"could not read history {target}: {exc}") from None

    def _reject_constant(value: str) -> Any:
        raise ValueError("non-finite number: " + value)

    try:
        parsed = json.loads(text, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        raise BenchmarkError(f"history is not valid JSON: {target}") from None
    return _validate_history_document(parsed)


def save_history(
    path: Any, history: Mapping[str, Any], *, create_parents: bool = False
) -> Path:
    """Write a history document with one atomic replace."""
    target = validate_history_destination(path, create_parents=create_parents)
    if not isinstance(history, Mapping):
        raise BenchmarkError("history must be an object")
    document = _validate_history_document(history)
    try:
        data = (
            json.dumps(document, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise BenchmarkError(f"history is not valid JSON: {exc}") from None
    temporary: Optional[Path] = None
    try:
        descriptor, name = tempfile.mkstemp(
            prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
        )
        temporary = Path(name)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(str(temporary), 0o600)
        except OSError:
            pass
        os.replace(str(temporary), str(target))
        temporary = None
        try:
            os.chmod(str(target), 0o600)
        except OSError:
            pass
    except OSError as exc:
        raise BenchmarkError(f"could not save history {target}: {exc}") from None
    finally:
        if temporary is not None:
            try:
                temporary.unlink()
            except OSError:
                pass
    return target


def append_history(
    path: Any, report: Mapping[str, Any], *, create_parents: bool = False
) -> Dict[str, Any]:
    """Append one benchmark report to the bounded history and return its entry."""
    target = validate_history_destination(path, create_parents=create_parents)
    history = load_history(target, missing_ok=True)
    runs = list(history.get("runs") or [])
    previous = runs[-1] if runs else None
    entry = build_history_entry(report, previous=previous)
    runs.append(entry)
    if len(runs) > MAX_HISTORY_RUNS:
        runs = runs[-MAX_HISTORY_RUNS:]
    document = {
        "schema": HISTORY_SCHEMA,
        "updated_at": entry["generated_at"],
        "runs": runs,
    }
    save_history(target, document, create_parents=create_parents)
    return entry


def summarize_history(
    history: Mapping[str, Any],
    *,
    limit: int = HISTORY_LIMIT_DEFAULT,
    path: Any = "",
) -> Dict[str, Any]:
    """Return recent runs and a simple pass-rate/duration trend."""
    if (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or limit < 1
        or limit > MAX_HISTORY_RUNS
    ):
        raise BenchmarkError(
            f"history limit must be a whole number between 1 and {MAX_HISTORY_RUNS}"
        )
    document = _validate_history_document(history)
    all_runs = list(document.get("runs") or [])
    selected = all_runs[-limit:]
    shown = list(reversed(selected))
    trend: Optional[Dict[str, Any]] = None
    if len(selected) >= 2:
        first = selected[0]
        latest = selected[-1]
        delta_rate = round(
            float(latest["pass_rate"]) - float(first["pass_rate"]), 4
        )
        delta_seconds = round(
            float(latest["total_seconds"]) - float(first["total_seconds"]), 2
        )
        if delta_rate > 0:
            status = "improved"
        elif delta_rate < 0:
            status = "regressed"
        elif delta_seconds < 0:
            status = "faster"
        elif delta_seconds > 0:
            status = "slower"
        else:
            status = "same"
        trend = {
            "runs": len(selected),
            "first_generated_at": first["generated_at"],
            "latest_generated_at": latest["generated_at"],
            "first_pass_rate": round(float(first["pass_rate"]), 4),
            "latest_pass_rate": round(float(latest["pass_rate"]), 4),
            "pass_rate_delta": delta_rate,
            "first_total_seconds": round(float(first["total_seconds"]), 2),
            "latest_total_seconds": round(float(latest["total_seconds"]), 2),
            "total_seconds_delta": delta_seconds,
            "status": status,
        }
    return {
        "ok": True,
        "schema": HISTORY_SCHEMA,
        "path": str(path) if path else "",
        "run_count": len(all_runs),
        "shown": len(shown),
        "runs": shown,
        "trend": trend,
    }


def _render_history_comparison_lines(
    label: str, comparison: Mapping[str, Any]
) -> List[str]:
    delta_rate = _finite_or(comparison.get("pass_rate_delta"))
    delta_seconds = _finite_or(comparison.get("total_seconds_delta"))
    status = _history_text(comparison.get("status"), 40)
    line = (
        f"  {label}: pass rate {delta_rate * 100:+.0f} percentage points, "
        f"duration {delta_seconds:+.1f}s"
    )
    if status:
        line += f" ({status})"
    lines = [line]
    for key, title in (
        ("improved", "improved"),
        ("regressed", "regressed"),
        ("missing_passed", "missing passed"),
    ):
        names = _history_name_list(comparison.get(key), max_items=10)
        if names:
            lines.append("    " + title + ": " + ", ".join(names))
    return lines


def render_history_text(summary: Mapping[str, Any]) -> str:
    """Render recent history and trend as short plain text."""
    lines: List[str] = ["OffGrid coding benchmark history"]
    path = _history_text(summary.get("path"), 1000)
    if path:
        lines.append("file: " + path)
    runs = [run for run in (summary.get("runs") or []) if isinstance(run, Mapping)]
    if not runs:
        lines.append("No benchmark history recorded yet.")
        return "\n".join(lines)
    total_runs = int(summary.get("run_count") or len(runs))
    lines.append(f"runs: {total_runs} (showing {len(runs)})")
    lines.append("")
    for run in runs:
        passed = int(run.get("passed") or 0)
        total = int(run.get("total") or 0)
        percent = int(round(float(run.get("pass_rate") or 0.0) * 100))
        seconds = float(run.get("total_seconds") or 0.0)
        generated = _history_text(run.get("generated_at"), 64)
        lines.append(f"{generated}  {passed}/{total} ({percent}%)  {seconds:.1f}s")
        model = _history_text(run.get("model"), 200) or "(server default)"
        endpoint = _history_text(run.get("endpoint"), 300)
        app_version = _history_text(run.get("app_version"), 80) or "unknown"
        lines.append(
            f"  model: {model}  endpoint: {endpoint}  app: {app_version}"
        )
        changed = _history_name_list(run.get("changed_files"), max_items=50)
        if changed:
            shown_files = ", ".join(changed[:8])
            if len(changed) > 8:
                shown_files += f" ... (+{len(changed) - 8} more)"
            lines.append("  changed: " + shown_files)
        else:
            lines.append("  changed: (none)")
        previous = run.get("previous")
        if isinstance(previous, Mapping):
            lines.extend(
                _render_history_comparison_lines("previous run", previous)
            )
        baseline = run.get("baseline")
        if isinstance(baseline, Mapping):
            label = _history_text(baseline.get("baseline"), 200)
            title = "baseline" + (" " + label if label else "")
            lines.extend(_render_history_comparison_lines(title, baseline))
    trend = summary.get("trend")
    if isinstance(trend, Mapping):
        delta_rate = _finite_or(trend.get("pass_rate_delta"))
        delta_seconds = _finite_or(trend.get("total_seconds_delta"))
        status = _history_text(trend.get("status"), 40)
        lines.append("")
        line = (
            f"trend over {int(trend.get('runs') or 0)} run(s): pass rate "
            f"{delta_rate * 100:+.0f} percentage points, duration "
            f"{delta_seconds:+.1f}s"
        )
        if status:
            line += f" ({status})"
        lines.append(line)
    return "\n".join(lines)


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
    comparison = report.get("comparison")
    if isinstance(comparison, Mapping):
        lines.extend(_render_comparison(comparison))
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
        "  python3 scripts/offline_coding_benchmark.py --endpoint http://127.0.0.1:8080/v1 "
        "--save-baseline baseline.json\n"
        "  python3 scripts/offline_coding_benchmark.py --endpoint http://127.0.0.1:8080/v1 "
        "--compare baseline.json --fail-on-regression\n"
        "  python3 scripts/offline_coding_benchmark.py --history\n"
        "  python3 scripts/offline_coding_benchmark.py --history --json\n"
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
    parser.add_argument(
        "--save-baseline",
        default="",
        metavar="PATH",
        help="write this run report as a baseline JSON file",
    )
    parser.add_argument(
        "--compare",
        "--baseline",
        dest="compare",
        default="",
        metavar="PATH",
        help="compare this run with a saved baseline report",
    )
    parser.add_argument(
        "--fail-on-regression",
        action="store_true",
        help=(
            "with --compare, exit 1 when a baseline-passed task now fails or is missing"
        ),
    )
    parser.add_argument(
        "--history-file",
        default="",
        metavar="PATH",
        help=(
            "benchmark history JSON file "
            f"(default: {DEFAULT_HISTORY_PATH.as_posix()})"
        ),
    )
    parser.add_argument(
        "--history",
        action="store_true",
        help="show recent saved benchmark runs and their trend, then exit",
    )
    parser.add_argument(
        "--history-limit",
        type=int,
        default=HISTORY_LIMIT_DEFAULT,
        metavar="N",
        help=(
            "number of recent runs to show with --history "
            f"(default: {HISTORY_LIMIT_DEFAULT})"
        ),
    )
    history_group = parser.add_mutually_exclusive_group()
    history_group.add_argument(
        "--save-history",
        dest="save_history",
        action="store_true",
        help="append this run to the local history (default)",
    )
    history_group.add_argument(
        "--no-save-history",
        dest="save_history",
        action="store_false",
        help="do not change the local history for this run",
    )
    parser.set_defaults(save_history=True)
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
    if args.history:
        try:
            if (
                isinstance(args.history_limit, bool)
                or not isinstance(args.history_limit, int)
                or args.history_limit < 1
                or args.history_limit > MAX_HISTORY_RUNS
            ):
                raise BenchmarkError(
                    f"--history-limit must be a whole number between 1 and {MAX_HISTORY_RUNS}"
                )
            explicit_history = bool(str(args.history_file or "").strip())
            history_path = (
                Path(args.history_file).expanduser()
                if explicit_history
                else default_history_path()
            )
            history = load_history(history_path, missing_ok=not explicit_history)
            summary = summarize_history(
                history, limit=args.history_limit, path=history_path
            )
            if args.json:
                print(json.dumps(summary, indent=2))
            else:
                print(render_history_text(summary))
            return 0
        except BenchmarkError as exc:
            print("benchmark error: " + str(exc), file=sys.stderr)
            return 2
    try:
        endpoint = validate_endpoint(args.endpoint, allow_remote=args.allow_remote)
        if not math.isfinite(args.timeout) or args.timeout <= 0:
            raise BenchmarkError("--timeout must be a positive number of seconds")
        if (
            isinstance(args.history_limit, bool)
            or not isinstance(args.history_limit, int)
            or args.history_limit < 1
            or args.history_limit > MAX_HISTORY_RUNS
        ):
            raise BenchmarkError(
                f"--history-limit must be a whole number between 1 and {MAX_HISTORY_RUNS}"
            )
        names = (
            [part.strip() for part in args.tasks.split(",") if part.strip()]
            if args.tasks
            else None
        )
        tasks = select_tasks(names)
        baseline: Optional[Dict[str, Any]] = None
        if args.compare:
            baseline = load_baseline(args.compare)
        if args.fail_on_regression and not args.compare:
            raise BenchmarkError("--fail-on-regression requires --compare PATH")
        if args.save_baseline:
            validate_baseline_destination(args.save_baseline)
    except BenchmarkError as exc:
        print("benchmark error: " + str(exc), file=sys.stderr)
        return 2
    history_is_default = not bool(str(args.history_file or "").strip())
    history_path = (
        Path(args.history_file).expanduser()
        if not history_is_default
        else default_history_path()
    )
    history_save_enabled = bool(getattr(args, "save_history", True))
    history_blocked = False
    if history_save_enabled:
        try:
            validate_history_destination(
                history_path, create_parents=history_is_default
            )
            load_history(history_path, missing_ok=True)
        except BenchmarkError as exc:
            history_blocked = True
            print(
                "benchmark warning: history will not be saved: " + str(exc),
                file=sys.stderr,
            )
    report = run_benchmark(
        tasks,
        endpoint=endpoint,
        model=args.model,
        allow_remote=args.allow_remote,
        timeout_seconds=args.timeout,
        keep=args.keep,
        baseline=baseline,
        baseline_label=args.compare if baseline is not None else "",
    )
    saved: Optional[Path] = None
    if args.save_baseline:
        try:
            saved = save_baseline(args.save_baseline, report)
        except BenchmarkError as exc:
            print("benchmark error: " + str(exc), file=sys.stderr)
            return 2
    history_saved: Optional[Path] = None
    if history_save_enabled and not history_blocked:
        try:
            append_history(
                history_path, report, create_parents=history_is_default
            )
            history_saved = history_path
        except BenchmarkError as exc:
            print(
                "benchmark warning: history was not saved: " + str(exc),
                file=sys.stderr,
            )
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(render_text(report))
        if saved is not None:
            print("baseline saved: " + str(saved))
        if history_saved is not None:
            print("history saved: " + str(history_saved))
    code = 0 if report["passed"] == report["total"] else 1
    if args.fail_on_regression:
        comparison = report.get("comparison") or {}
        if comparison.get("regressed") or comparison.get("missing_passed"):
            code = 1
    return code


if __name__ == "__main__":
    sys.exit(main())
