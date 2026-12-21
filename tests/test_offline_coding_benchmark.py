import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.fake_llm import serve, text, tool, when

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "offline_coding_benchmark.py"

_SPEC = importlib.util.spec_from_file_location("offgrid_offline_benchmark", SCRIPT)
bench = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = bench
assert _SPEC.loader is not None
_SPEC.loader.exec_module(bench)

LOCAL_ENDPOINT = "http://127.0.0.1:1/v1"
UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

# Reference fixes live only in the tests. The task fixtures do not contain
# them, so a solver must make the change itself.
REFERENCE_FIXES = {
    "add_slugify": {
        "textutil.py": '''import re


def slugify(text):
    """Turn text into a lowercase slug with single hyphens."""
    text = str(text).lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-")
''',
    },
    "fix_failing_test": {
        "pricing.py": '''def final_price(price, discount_percent):
    """Return the price after a percentage discount (0 to 100)."""
    return round(price * (100 - discount_percent) / 100, 2)
''',
    },
    "fix_clamp_bug": {
        "limits.py": '''def clamp(value, low, high):
    """Return value limited to the range low..high, inclusive."""
    if low > high:
        raise ValueError("low must not be greater than high")
    return max(low, min(high, value))
''',
    },
    "parse_port": {
        "netutil.py": '''def parse_port(text):
    """Parse a TCP port number from text."""
    try:
        raw = str(text).strip()
        if not raw:
            return None
        value = int(raw)
    except (TypeError, ValueError):
        return None
    if 1 <= value <= 65535:
        return value
    return None
''',
    },
    "shout_flag": {
        "greet.py": '''import argparse


def build_parser():
    parser = argparse.ArgumentParser(description="Print a greeting.")
    parser.add_argument("--name", default="friend", help="name to greet")
    parser.add_argument("--shout", action="store_true", help="print uppercase")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    message = f"Hello, {args.name}."
    print(message.upper() if args.shout else message)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
    },
    "fix_cart_total": {
        "catalog.py": '''PRODUCTS = {"apple": 1.5, "bread": 3.0, "milk": 2.25}


def price_of(name, quantity):
    """Return the price for a product name and quantity."""
    if name not in PRODUCTS:
        raise ValueError(f"unknown product: {name}")
    if quantity < 0:
        raise ValueError("quantity must not be negative")
    return PRODUCTS[name] * quantity
''',
        "checkout.py": '''from catalog import price_of


def cart_total(items):
    """Return the rounded total for a list of (name, quantity) pairs."""
    total = 0.0
    for name, quantity in items:
        total += price_of(name, quantity)
    return round(total, 2)
''',
    },
    "fix_config_cli": {
        "configtool.py": '''import json
import sys


def parse_config(text):
    """Parse key=value lines into a validated config dict."""
    values = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ValueError("each line must be key=value")
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            raise ValueError("key must not be empty")
        values[key] = value
    name = values.get("name", "").strip()
    if not name:
        raise ValueError("name is required")
    raw_port = values.get("port", "")
    if not raw_port:
        raise ValueError("port is required")
    try:
        port = int(raw_port)
    except ValueError:
        raise ValueError("port must be an integer") from None
    if not (1 <= port <= 65535):
        raise ValueError("port must be between 1 and 65535")
    result = dict(values)
    result["name"] = name
    result["port"] = port
    return result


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
    try:
        values = parse_config(text)
    except ValueError as exc:
        print("error: " + str(exc), file=sys.stderr)
        return 2
    print(json.dumps(values, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
    },
}


def write_fix(workspace: Path, fix):
    for relative, content in fix.items():
        target = workspace.joinpath(*relative.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)


def apply_ref_solver(fixes):
    def solver(task, workspace):
        fix = fixes.get(task.name)
        if fix:
            write_fix(workspace, fix)
        return bench.SolverResult(returncode=0, stdout="", stderr="")

    return solver


def noop_solver(task, workspace):
    return bench.SolverResult(returncode=0, stdout="", stderr="")


def make_report(rows, *, total_seconds=None, schema=bench.SCHEMA, extra=None):
    tasks = []
    passed = 0
    duration_total = 0.0
    for row in rows:
        name = row[0]
        ok = bool(row[1])
        seconds = float(row[2]) if len(row) > 2 else 1.0
        tasks.append(
            {
                "name": name,
                "kind": "test",
                "passed": ok,
                "duration_seconds": seconds,
            }
        )
        if ok:
            passed += 1
        duration_total += seconds
    report = {
        "schema": schema,
        "generated_at": "2026-01-01T00:00:00Z",
        "endpoint": LOCAL_ENDPOINT,
        "model": "fake",
        "allow_remote": False,
        "timeout_seconds": 60.0,
        "tasks": tasks,
        "passed": passed,
        "total": len(tasks),
        "pass_rate": (passed / len(tasks)) if tasks else 0.0,
        "total_seconds": duration_total if total_seconds is None else total_seconds,
    }
    if schema is None:
        report.pop("schema")
    if extra:
        report.update(extra)
    return report


class EndpointTests(unittest.TestCase):
    def test_loopback_endpoints_are_allowed(self):
        for url in (
            "http://localhost:8080/v1",
            "https://localhost:8443/v1",
            "http://127.0.0.1:11434/v1",
            "http://127.0.0.2:8080/v1",
            "http://[::1]:8080/v1",
        ):
            with self.subTest(url=url):
                self.assertEqual(bench.validate_endpoint(url), url.rstrip("/"))

    def test_remote_endpoints_are_refused_by_default(self):
        for url in (
            "https://example.com/v1",
            "http://192.168.1.20:8080/v1",
            "http://localhost.evil.example/v1",
            "http://127.0.0.1@evil.example/v1",
        ):
            with self.subTest(url=url):
                with self.assertRaises(bench.BenchmarkError):
                    bench.validate_endpoint(url)
                with self.assertRaises(bench.BenchmarkError):
                    bench.validate_endpoint(url, allow_remote=False)

    def test_remote_endpoint_is_allowed_only_with_the_flag(self):
        self.assertEqual(
            bench.validate_endpoint("http://192.168.1.20:8080/v1/", allow_remote=True),
            "http://192.168.1.20:8080/v1",
        )

    def test_invalid_endpoints_are_refused(self):
        for url in (
            "",
            "   ",
            "ftp://127.0.0.1/v1",
            "127.0.0.1:8080",
            "http://user:pass@127.0.0.1:8080/v1",
            "http://127.0.0.1:8080/v1?x=1",
            "http://127.0.0.1:8080/v1#frag",
        ):
            with self.subTest(url=url):
                with self.assertRaises(bench.BenchmarkError):
                    bench.validate_endpoint(url)


class TaskFixtureTests(unittest.TestCase):
    def test_task_names_are_unique_and_reference_fixes_match(self):
        names = [task.name for task in bench.TASKS]
        self.assertEqual(len(names), 7)
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(set(REFERENCE_FIXES), set(names))
        kinds = {task.kind for task in bench.TASKS}
        self.assertGreaterEqual(len(kinds), 6)

    def test_new_tasks_cover_multiple_files_and_a_validated_cli(self):
        by_name = {task.name: task for task in bench.TASKS}
        cart = by_name["fix_cart_total"]
        self.assertEqual(set(cart.files), {"catalog.py", "checkout.py"})
        self.assertIn("import catalog", cart.check_script)
        self.assertIn("import checkout", cart.check_script)
        self.assertIn("ValueError", cart.check_script)
        cli = by_name["fix_config_cli"]
        self.assertEqual(set(cli.files), {"configtool.py"})
        self.assertIn("subprocess.run", cli.check_script)
        self.assertIn("returncode, 2", cli.check_script)
        self.assertIn("raise ValueError", cli.prompt)

    def test_every_task_fails_without_a_fix(self):
        for task in bench.TASKS:
            with self.subTest(task=task.name):
                report = bench.run_benchmark(
                    [task],
                    endpoint=LOCAL_ENDPOINT,
                    solver=noop_solver,
                    check_timeout=15.0,
                )
                self.assertEqual(report["passed"], 0, report)
                self.assertEqual(report["total"], 1)
                self.assertEqual(report["pass_rate"], 0.0)
                row = report["tasks"][0]
                self.assertFalse(row["passed"])
                self.assertTrue(row["check_output"], row)
                self.assertEqual(row["changed_files"], [])

    def test_every_task_passes_with_its_reference_fix(self):
        for task in bench.TASKS:
            with self.subTest(task=task.name):
                report = bench.run_benchmark(
                    [task],
                    endpoint=LOCAL_ENDPOINT,
                    solver=apply_ref_solver(
                        {task.name: REFERENCE_FIXES[task.name]}
                    ),
                    check_timeout=15.0,
                )
                self.assertEqual(report["passed"], 1, report)
                self.assertEqual(report["pass_rate"], 1.0)
                row = report["tasks"][0]
                self.assertTrue(row["passed"], row)
                self.assertTrue(row["changed_files"], row)


class ScoringTests(unittest.TestCase):
    def test_mixed_results_and_task_order(self):
        tasks = bench.select_tasks(["add_slugify", "parse_port"])
        report = bench.run_benchmark(
            tasks,
            endpoint=LOCAL_ENDPOINT,
            solver=apply_ref_solver(
                {"add_slugify": REFERENCE_FIXES["add_slugify"]}
            ),
            check_timeout=15.0,
        )
        self.assertEqual(
            [row["name"] for row in report["tasks"]],
            ["add_slugify", "parse_port"],
        )
        self.assertEqual(report["passed"], 1)
        self.assertEqual(report["total"], 2)
        self.assertEqual(report["pass_rate"], 0.5)
        self.assertTrue(report["tasks"][0]["passed"])
        self.assertIn("textutil.py", report["tasks"][0]["changed_files"])
        self.assertFalse(report["tasks"][1]["passed"])
        text = bench.render_text(report)
        self.assertIn("PASS", text)
        self.assertIn("FAIL", text)
        self.assertIn("pass rate: 1/2 (50%)", text)

    def test_timed_out_solver_counts_as_failure_even_if_files_pass(self):
        def timed_out_solver(task, workspace):
            write_fix(workspace, REFERENCE_FIXES[task.name])
            return bench.SolverResult(
                returncode=-9,
                timed_out=True,
                stdout="",
                stderr="model stopped",
            )

        report = bench.run_benchmark(
            [bench.TASKS[0]],
            endpoint=LOCAL_ENDPOINT,
            solver=timed_out_solver,
            timeout_seconds=1.0,
            check_timeout=15.0,
        )
        row = report["tasks"][0]
        self.assertEqual(report["passed"], 0)
        self.assertFalse(row["passed"])
        self.assertTrue(row["solver_timed_out"])
        self.assertIn("timed out", row["solver_error"])
        self.assertIn("slugify checks passed", row["check_output"])

    def test_solver_exception_is_reported_as_a_failure(self):
        def broken_solver(task, workspace):
            raise RuntimeError("broken stub")

        report = bench.run_benchmark(
            [bench.TASKS[0]],
            endpoint=LOCAL_ENDPOINT,
            solver=broken_solver,
            check_timeout=15.0,
        )
        row = report["tasks"][0]
        self.assertEqual(report["passed"], 0)
        self.assertFalse(row["passed"])
        self.assertIn("solver failed: RuntimeError", row["solver_error"])

    def test_select_tasks_rejects_unknown_or_empty_selection(self):
        with self.assertRaises(bench.BenchmarkError):
            bench.select_tasks(["not-a-task"])
        with self.assertRaises(bench.BenchmarkError):
            bench.select_tasks([])
        self.assertEqual(
            [task.name for task in bench.select_tasks(None)],
            [task.name for task in bench.TASKS],
        )


class BaselineTests(unittest.TestCase):
    def test_report_has_schema_and_utc_timestamp(self):
        report = bench.run_benchmark(
            [bench.TASKS[0]],
            endpoint=LOCAL_ENDPOINT,
            solver=noop_solver,
            check_timeout=15.0,
        )
        self.assertEqual(report["schema"], bench.SCHEMA)
        self.assertRegex(report["generated_at"], UTC_RE)
        self.assertNotIn("comparison", report)

    def test_save_and_load_baseline_round_trip_and_atomic_write(self):
        report = make_report(
            [("add_slugify", True, 1.25), ("parse_port", False, 2.5)],
            extra={"comparison": {"stub": True}},
        )
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "baseline.json"
            saved = bench.save_baseline(target, report)
            self.assertEqual(saved, target)
            self.assertEqual([path.name for path in Path(tmp).iterdir()], ["baseline.json"])
            loaded = bench.load_baseline(target)
            self.assertEqual(loaded["schema"], bench.SCHEMA)
            self.assertEqual(loaded["tasks"][0]["name"], "add_slugify")
            self.assertNotIn("comparison", loaded)
            self.assertEqual(loaded["passed"], 1)
            self.assertEqual(loaded["total"], 2)
            raw = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(raw["schema"], bench.SCHEMA)
            self.assertEqual(raw["tasks"][1]["duration_seconds"], 2.5)

    def test_save_baseline_rejects_bad_paths_and_cleans_up_on_replace_failure(self):
        report = make_report([("add_slugify", True, 1.0)])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaisesRegex(bench.BenchmarkError, "directory"):
                bench.save_baseline(root, report)
            missing = root / "missing-folder" / "baseline.json"
            with self.assertRaisesRegex(bench.BenchmarkError, "folder was not found"):
                bench.save_baseline(missing, report)
            target = root / "baseline.json"
            with mock.patch.object(bench.os, "replace", side_effect=OSError("disk full")):
                with self.assertRaisesRegex(bench.BenchmarkError, "could not save baseline"):
                    bench.save_baseline(target, report)
            self.assertEqual(list(root.iterdir()), [])
            self.assertFalse(target.exists())

    def test_load_baseline_rejects_malformed_unsupported_and_large_files(self):
        cases = [
            ("not json", "not valid JSON"),
            ("[]", "must be a JSON object"),
            (json.dumps({"schema": "unknown/1", "tasks": []}), "unsupported schema"),
            (json.dumps({"tasks": "nope"}), "no tasks list"),
            (json.dumps({"tasks": []}), "has no tasks"),
            (
                json.dumps(
                    {
                        "tasks": [
                            {"name": "a", "passed": True, "duration_seconds": 1},
                            {"name": "a", "passed": False, "duration_seconds": 1},
                        ]
                    }
                ),
                "more than once",
            ),
            (
                json.dumps(
                    {"tasks": [{"name": "a", "passed": "yes", "duration_seconds": 1}]}
                ),
                "non-boolean",
            ),
            (
                json.dumps(
                    {"tasks": [{"name": "a", "passed": True, "duration_seconds": -1}]}
                ),
                "must not be negative",
            ),
            (
                '{"tasks": [{"name": "a", "passed": true, "duration_seconds": NaN}]}',
                "not valid JSON",
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaisesRegex(bench.BenchmarkError, "was not found"):
                bench.load_baseline(root / "missing.json")
            for index, (content, needle) in enumerate(cases):
                path = root / f"bad-{index}.json"
                path.write_text(content, encoding="utf-8")
                with self.subTest(case=index):
                    with self.assertRaisesRegex(bench.BenchmarkError, needle):
                        bench.load_baseline(path)
            large = root / "large.json"
            large.write_bytes(b" " * (bench.MAX_BASELINE_BYTES + 1))
            with self.assertRaisesRegex(bench.BenchmarkError, "too large"):
                bench.load_baseline(large)

    def test_compare_reports_handles_every_status_and_legacy_baselines(self):
        baseline = make_report(
            [
                ("add_slugify", True, 1.0),
                ("parse_port", False, 2.0),
                ("shout_flag", True, 3.0),
                ("fix_failing_test", True, 1.5),
            ],
            total_seconds=10.0,
            schema=None,
        )
        current = make_report(
            [
                ("add_slugify", True, 0.5),
                ("parse_port", True, 1.0),
                ("fix_cart_total", False, 4.0),
                ("fix_failing_test", False, 2.5),
            ],
            total_seconds=8.0,
        )
        comparison = bench.compare_reports(
            current, baseline, baseline_label="old.json"
        )
        self.assertEqual(comparison["schema"], bench.COMPARISON_SCHEMA)
        self.assertEqual(comparison["baseline"], "old.json")
        self.assertEqual(comparison["baseline_schema"], "legacy")
        self.assertEqual(comparison["same"], ["add_slugify"])
        self.assertEqual(comparison["improved"], ["parse_port"])
        self.assertEqual(comparison["regressed"], ["fix_failing_test"])
        self.assertEqual(comparison["new"], ["fix_cart_total"])
        self.assertEqual(comparison["missing"], ["shout_flag"])
        self.assertEqual(comparison["missing_passed"], ["shout_flag"])
        self.assertEqual(comparison["pass_rate_delta"], -0.25)
        self.assertEqual(comparison["current_pass_rate"], 0.5)
        self.assertEqual(comparison["baseline_pass_rate"], 0.75)
        self.assertEqual(comparison["total_seconds_delta"], -2.0)
        self.assertEqual(comparison["counts"]["regressed"], 1)
        rows = {row["name"]: row for row in comparison["tasks"]}
        self.assertEqual(rows["parse_port"]["status"], "improved")
        self.assertEqual(rows["parse_port"]["duration_delta_seconds"], -1.0)
        self.assertEqual(rows["shout_flag"]["status"], "missing")
        self.assertIsNone(rows["shout_flag"]["current_passed"])
        self.assertIsNone(rows["shout_flag"]["duration_delta_seconds"])
        self.assertEqual(rows["fix_cart_total"]["status"], "new")
        self.assertIsNone(rows["fix_cart_total"]["baseline_passed"])
        self.assertIsNone(rows["fix_cart_total"]["duration_delta_seconds"])

    def test_run_benchmark_includes_comparison_and_text_renders_changes(self):
        baseline = make_report([("add_slugify", False, 1.0)])
        report = bench.run_benchmark(
            bench.select_tasks(["add_slugify"]),
            endpoint=LOCAL_ENDPOINT,
            solver=apply_ref_solver(
                {"add_slugify": REFERENCE_FIXES["add_slugify"]}
            ),
            check_timeout=15.0,
            baseline=baseline,
            baseline_label="before.json",
        )
        self.assertIn("comparison", report)
        self.assertEqual(report["comparison"]["improved"], ["add_slugify"])
        self.assertEqual(report["comparison"]["regressed"], [])
        rendered = bench.render_text(report)
        self.assertIn("comparison with before.json", rendered)
        self.assertIn("improved: add_slugify", rendered)
        self.assertIn("add_slugify: FAIL -> PASS (improved)", rendered)
        self.assertIn("percentage points", rendered)

    def test_compare_rejects_invalid_current_report(self):
        baseline = make_report([("add_slugify", True, 1.0)])
        with self.assertRaisesRegex(bench.BenchmarkError, "current report"):
            bench.compare_reports({"tasks": "bad"}, baseline)


class ProcessAndCommandTests(unittest.TestCase):
    def test_solver_command_is_noninteractive_and_local(self):
        task = bench.TASKS[0]
        workspace = Path("some-workspace")
        command = bench.build_solver_command(
            task,
            workspace,
            endpoint="http://127.0.0.1:8080/v1",
            model="qwen2.5-coder-7b",
        )
        self.assertEqual(command[:4], [sys.executable, "-m", "offgrid", "run"])
        self.assertEqual(command[command.index("--workspace") + 1], str(workspace))
        self.assertEqual(
            command[command.index("--endpoint") + 1], "http://127.0.0.1:8080/v1"
        )
        self.assertEqual(command[command.index("--model") + 1], "qwen2.5-coder-7b")
        for flag in (
            "--json",
            "--auto",
            "--offline",
            "--no-color",
            "--no-memory",
            "--no-council-auto",
        ):
            self.assertIn(flag, command)
        self.assertNotIn("--allow-remote", command)
        self.assertEqual(command[-1], task.prompt)

        minimal = bench.build_solver_command(
            task, workspace, endpoint="http://127.0.0.1:8080/v1"
        )
        self.assertNotIn("--model", minimal)
        self.assertNotIn("--allow-remote", minimal)

        remote = bench.build_solver_command(
            task,
            workspace,
            endpoint="http://192.168.1.20:8080/v1",
            allow_remote=True,
        )
        self.assertIn("--allow-remote", remote)

    def test_process_timeout_is_marked_and_stopped(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = bench.run_process(
                [sys.executable, "-c", "import time; time.sleep(30)"],
                cwd=Path(tmp),
                env=dict(os.environ),
                timeout=0.3,
            )
        self.assertTrue(result.timed_out)
        self.assertIsNotNone(result.returncode)

    def test_process_that_cannot_start_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = bench.run_process(
                ["definitely-not-a-real-program-offgrid-bench"],
                cwd=Path(tmp),
                env=dict(os.environ),
                timeout=1.0,
            )
        self.assertFalse(result.timed_out)
        self.assertEqual(result.returncode, -1)
        self.assertIn("could not start", result.stderr)


class CleanupTests(unittest.TestCase):
    def test_temporary_workspaces_are_removed_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = bench.run_benchmark(
                [bench.TASKS[0]],
                endpoint=LOCAL_ENDPOINT,
                solver=noop_solver,
                check_timeout=15.0,
                work_root=Path(tmp),
            )
            self.assertEqual(list(Path(tmp).iterdir()), [])
        self.assertNotIn("kept_root", report)
        self.assertNotIn("workspace", report["tasks"][0])

    def test_keep_leaves_the_workspace_for_inspection(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = bench.run_benchmark(
                [bench.TASKS[0]],
                endpoint=LOCAL_ENDPOINT,
                solver=noop_solver,
                check_timeout=15.0,
                work_root=Path(tmp),
                keep=True,
            )
            root = Path(report["kept_root"])
            self.addCleanup(shutil.rmtree, str(root), True)
            self.assertTrue(root.is_dir())
            workspace = Path(report["tasks"][0]["workspace"])
            self.assertTrue((workspace / "textutil.py").is_file())
            self.assertTrue(any(root.iterdir()))


class CommandLineTests(unittest.TestCase):
    def test_list_and_help_work_without_a_model(self):
        listed = subprocess.run(
            [sys.executable, str(SCRIPT), "--list"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        self.assertEqual(listed.returncode, 0, listed.stderr)
        for task in bench.TASKS:
            self.assertIn(task.name, listed.stdout)
        helped = subprocess.run(
            [sys.executable, str(SCRIPT), "--help"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        self.assertEqual(helped.returncode, 0, helped.stderr)
        for text in (
            "--endpoint",
            "--allow-remote",
            "--tasks",
            "--list",
            "--json",
            "--save-baseline",
            "--compare",
            "--baseline",
            "--fail-on-regression",
        ):
            self.assertIn(text, helped.stdout)

    def test_main_refuses_remote_and_missing_endpoints(self):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = bench.main(["--endpoint", "https://example.com/v1"])
        self.assertEqual(code, 2)
        self.assertIn("--allow-remote", err.getvalue())
        self.assertEqual(out.getvalue(), "")

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = bench.main(["--list"])
        self.assertEqual(code, 0)

    def test_main_reports_missing_endpoint_and_bad_values(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = bench.main([])
        self.assertEqual(code, 2)
        self.assertIn("--endpoint", err.getvalue())

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = bench.main(
                ["--endpoint", LOCAL_ENDPOINT, "--tasks", "not-a-task"]
            )
        self.assertEqual(code, 2)
        self.assertIn("unknown task", err.getvalue())

        for bad in ("0", "-5", "nan", "inf"):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = bench.main(["--endpoint", LOCAL_ENDPOINT, "--timeout", bad])
            self.assertEqual(code, 2, bad)


class BaselineCommandLineTests(unittest.TestCase):
    def _run_main(self, argv, fixes):
        solver = apply_ref_solver(fixes or {})
        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.object(bench, "make_offgrid_solver", return_value=solver):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = bench.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_save_compare_missing_improved_regressed_and_fail_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            baseline = root / "baseline.json"
            code, out, err = self._run_main(
                [
                    "--endpoint",
                    LOCAL_ENDPOINT,
                    "--tasks",
                    "add_slugify,parse_port",
                    "--save-baseline",
                    str(baseline),
                    "--json",
                ],
                {
                    "add_slugify": REFERENCE_FIXES["add_slugify"],
                    "parse_port": REFERENCE_FIXES["parse_port"],
                },
            )
            self.assertEqual(code, 0, err)
            self.assertEqual(err, "")
            report = json.loads(out)
            self.assertEqual(report["schema"], bench.SCHEMA)
            self.assertRegex(report["generated_at"], UTC_RE)
            self.assertNotIn("comparison", report)
            saved = json.loads(baseline.read_text(encoding="utf-8"))
            self.assertEqual(saved["schema"], bench.SCHEMA)
            self.assertEqual([path.name for path in root.iterdir()], ["baseline.json"])

            # All selected tasks pass, but two baseline-passed tasks are not run.
            code, out, err = self._run_main(
                [
                    "--endpoint",
                    LOCAL_ENDPOINT,
                    "--tasks",
                    "fix_cart_total",
                    "--compare",
                    str(baseline),
                    "--json",
                ],
                {"fix_cart_total": REFERENCE_FIXES["fix_cart_total"]},
            )
            self.assertEqual(code, 0, err)
            report = json.loads(out)
            comparison = report["comparison"]
            self.assertEqual(comparison["new"], ["fix_cart_total"])
            self.assertEqual(
                comparison["missing_passed"], ["add_slugify", "parse_port"]
            )
            self.assertEqual(comparison["regressed"], [])
            self.assertEqual(comparison["baseline"], str(baseline))

            code, out, err = self._run_main(
                [
                    "--endpoint",
                    LOCAL_ENDPOINT,
                    "--tasks",
                    "fix_cart_total",
                    "--compare",
                    str(baseline),
                    "--fail-on-regression",
                ],
                {"fix_cart_total": REFERENCE_FIXES["fix_cart_total"]},
            )
            self.assertEqual(code, 1, err)
            self.assertIn("comparison with " + str(baseline), out)
            self.assertIn("missing passed (coverage loss)", out)

            # A baseline-passed task now failing is a regression.
            code, out, err = self._run_main(
                [
                    "--endpoint",
                    LOCAL_ENDPOINT,
                    "--tasks",
                    "add_slugify",
                    "--compare",
                    str(baseline),
                    "--json",
                ],
                {},
            )
            self.assertEqual(code, 1, err)
            comparison = json.loads(out)["comparison"]
            self.assertEqual(comparison["regressed"], ["add_slugify"])

            # A baseline-failed task now passing is an improvement, exit 0.
            failing_baseline = root / "failing-baseline.json"
            code, _out, err = self._run_main(
                [
                    "--endpoint",
                    LOCAL_ENDPOINT,
                    "--tasks",
                    "add_slugify,parse_port",
                    "--save-baseline",
                    str(failing_baseline),
                ],
                {"add_slugify": REFERENCE_FIXES["add_slugify"]},
            )
            self.assertEqual(code, 1, err)
            self.assertTrue(failing_baseline.is_file())
            code, out, err = self._run_main(
                [
                    "--endpoint",
                    LOCAL_ENDPOINT,
                    "--tasks",
                    "add_slugify,parse_port",
                    "--baseline",
                    str(failing_baseline),
                    "--fail-on-regression",
                ],
                {
                    "add_slugify": REFERENCE_FIXES["add_slugify"],
                    "parse_port": REFERENCE_FIXES["parse_port"],
                },
            )
            self.assertEqual(code, 0, err)
            self.assertIn("improved: parse_port", out)
            self.assertIn("regressed: (none)", out)

            # Text mode reports where the baseline was saved.
            note_baseline = root / "note-baseline.json"
            code, out, err = self._run_main(
                [
                    "--endpoint",
                    LOCAL_ENDPOINT,
                    "--tasks",
                    "add_slugify",
                    "--save-baseline",
                    str(note_baseline),
                ],
                {"add_slugify": REFERENCE_FIXES["add_slugify"]},
            )
            self.assertEqual(code, 0, err)
            self.assertIn("baseline saved: " + str(note_baseline), out)

    def test_baseline_option_errors_exit_two_without_running_tasks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad_json = root / "bad.json"
            bad_json.write_text("{not json", encoding="utf-8")
            cases = [
                (
                    ["--endpoint", LOCAL_ENDPOINT, "--compare", str(root / "missing.json")],
                    "was not found",
                ),
                (
                    ["--endpoint", LOCAL_ENDPOINT, "--compare", str(bad_json)],
                    "not valid JSON",
                ),
                (
                    ["--endpoint", LOCAL_ENDPOINT, "--fail-on-regression"],
                    "requires --compare",
                ),
                (
                    [
                        "--endpoint",
                        LOCAL_ENDPOINT,
                        "--tasks",
                        "add_slugify",
                        "--save-baseline",
                        str(root),
                    ],
                    "directory",
                ),
            ]
            for argv, needle in cases:
                with self.subTest(argv=argv):
                    solver = mock.Mock(side_effect=AssertionError("solver must not run"))
                    out = io.StringIO()
                    err = io.StringIO()
                    with mock.patch.object(
                        bench, "make_offgrid_solver", return_value=solver
                    ):
                        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                            code = bench.main(argv)
                    self.assertEqual(code, 2)
                    self.assertEqual(out.getvalue(), "")
                    self.assertIn("benchmark error:", err.getvalue())
                    self.assertIn(needle, err.getvalue())
                    self.assertNotIn("Traceback", err.getvalue())

    def test_save_failure_after_run_exits_two_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "baseline.json"
            solver = apply_ref_solver(
                {"add_slugify": REFERENCE_FIXES["add_slugify"]}
            )
            out = io.StringIO()
            err = io.StringIO()
            with mock.patch.object(
                bench, "make_offgrid_solver", return_value=solver
            ), mock.patch.object(
                bench, "save_baseline", side_effect=bench.BenchmarkError("disk full")
            ):
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = bench.main(
                        [
                            "--endpoint",
                            LOCAL_ENDPOINT,
                            "--tasks",
                            "add_slugify",
                            "--save-baseline",
                            str(target),
                            "--json",
                        ]
                    )
            self.assertEqual(code, 2)
            self.assertEqual(out.getvalue(), "")
            self.assertIn("benchmark error: disk full", err.getvalue())
            self.assertFalse(target.exists())


class HistoryTests(unittest.TestCase):
    def test_default_path_private_entry_omits_private_fields_and_sanitizes_endpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "offgrid").mkdir()
            (root / "offgrid" / "__init__.py").write_text(
                '__version__ = "0.1.0"\n', encoding="utf-8"
            )
            with mock.patch.object(bench, "REPO_ROOT", root):
                path = bench.default_history_path()
                self.assertEqual(
                    path,
                    root / ".offgrid" / "benchmarks" / "coding-history.json",
                )
                report = make_report(
                    [("add_slugify", True, 1.0), ("parse_port", False, 2.0)]
                )
                report["endpoint"] = (
                    "http://user:secret@127.0.0.1:8080/v1?token=abc#frag"
                )
                report["model"] = "fake-model"
                report["tasks"][0]["changed_files"] = ["textutil.py"]
                report["tasks"][0]["check_output"] = "secret check output"
                report["tasks"][0]["solver_error"] = "secret solver error"
                report["tasks"][1]["changed_files"] = [
                    "netutil.py",
                    "textutil.py",
                ]
                entry = bench.append_history(
                    path, report, create_parents=True
                )
                self.assertTrue(path.is_file())
                if os.name != "nt":
                    self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
                    self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(entry["endpoint"], "http://127.0.0.1:8080/v1")
                self.assertEqual(entry["model"], "fake-model")
                self.assertEqual(entry["app_version"], "0.1.0")
                self.assertEqual(entry["passed"], 1)
                self.assertEqual(entry["total"], 2)
                self.assertEqual(entry["pass_rate"], 0.5)
                self.assertEqual(
                    entry["changed_files"], ["netutil.py", "textutil.py"]
                )
                self.assertEqual(
                    entry["tasks"][1]["changed_files"],
                    ["netutil.py", "textutil.py"],
                )
                self.assertIsNone(entry["previous"])
                self.assertIsNone(entry["baseline"])
                raw = path.read_text(encoding="utf-8")
                for forbidden in (
                    "secret",
                    "token",
                    "check_output",
                    "solver_error",
                    "workspace",
                    "Hello World",
                ):
                    self.assertNotIn(forbidden, raw)
                loaded = bench.load_history(path)
                self.assertEqual(loaded["schema"], bench.HISTORY_SCHEMA)
                self.assertEqual(len(loaded["runs"]), 1)

    def test_endpoint_label_removes_credentials_query_fragment_and_ports(self):
        self.assertEqual(
            bench.history_endpoint_label(
                "http://user:pass@localhost:8080/v1/?x=1#fragment"
            ),
            "http://localhost:8080/v1",
        )
        self.assertEqual(
            bench.history_endpoint_label("http://[::1]:8080/v1/"),
            "http://[::1]:8080/v1",
        )
        self.assertEqual(
            bench.history_endpoint_label("https://example.test/v1?token=shh"),
            "https://example.test/v1",
        )

    def test_append_history_is_bounded_and_tracks_previous_baseline_and_trend(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.json"
            baseline = make_report([("add_slugify", True, 1.0)])
            timestamps = [
                "2026-01-01T00:00:01Z",
                "2026-01-01T00:00:02Z",
                "2026-01-01T00:00:03Z",
            ]
            reports = []
            for index, (passed_count, duration, stamp) in enumerate(
                zip((0, 1, 2), (10.0, 7.0, 5.0), timestamps)
            ):
                report = make_report(
                    [
                        ("add_slugify", passed_count >= 1, 0.5),
                        ("parse_port", passed_count >= 2, 0.25),
                    ],
                    total_seconds=duration,
                )
                report["generated_at"] = stamp
                report["tasks"][0]["changed_files"] = ["textutil.py"]
                report["tasks"][1]["changed_files"] = [
                    "netutil.py",
                    "textutil.py",
                ]
                if index == 0:
                    report["comparison"] = bench.compare_reports(
                        report,
                        baseline,
                        baseline_label="/tmp/private/before.json",
                    )
                reports.append(report)
            with mock.patch.object(bench, "MAX_HISTORY_RUNS", 2):
                first = bench.append_history(path, reports[0])
                second = bench.append_history(path, reports[1])
                third = bench.append_history(path, reports[2])
            self.assertIsNone(first["previous"])
            self.assertEqual(first["baseline"]["baseline"], "before.json")
            self.assertEqual(first["baseline"]["pass_rate_delta"], -1.0)
            self.assertEqual(first["baseline"]["status"], "regressed")
            self.assertEqual(second["previous"]["pass_rate_delta"], 0.5)
            self.assertEqual(second["previous"]["status"], "improved")
            self.assertIsNone(second["baseline"])
            self.assertEqual(third["previous"]["pass_rate_delta"], 0.5)
            self.assertEqual(third["previous"]["total_seconds_delta"], -2.0)
            self.assertEqual(third["previous"]["status"], "improved")
            document = bench.load_history(path)
            self.assertEqual(len(document["runs"]), 2)
            self.assertEqual(
                [run["generated_at"] for run in document["runs"]],
                timestamps[1:],
            )
            self.assertNotIn("private", path.read_text(encoding="utf-8"))

            summary = bench.summarize_history(document, limit=2, path=path)
            self.assertEqual(summary["run_count"], 2)
            self.assertEqual(summary["shown"], 2)
            self.assertEqual(summary["runs"][0]["generated_at"], timestamps[2])
            self.assertEqual(summary["runs"][1]["generated_at"], timestamps[1])
            trend = summary["trend"]
            self.assertEqual(trend["runs"], 2)
            self.assertEqual(trend["pass_rate_delta"], 0.5)
            self.assertEqual(trend["total_seconds_delta"], -2.0)
            self.assertEqual(trend["status"], "improved")
            rendered = bench.render_history_text(summary)
            self.assertIn("OffGrid coding benchmark history", rendered)
            self.assertIn("runs: 2 (showing 2)", rendered)
            self.assertIn("+50 percentage points", rendered)
            self.assertIn("-2.0s", rendered)
            self.assertIn("previous run", rendered)
            self.assertIn("changed: netutil.py, textutil.py", rendered)
            self.assertNotIn("check_output", rendered)

    def test_load_history_rejects_corrupt_old_unsupported_and_large_files(self):
        valid_entry = bench.build_history_entry(
            make_report([("add_slugify", True, 1.0)])
        )
        valid_doc = {
            "schema": bench.HISTORY_SCHEMA,
            "updated_at": valid_entry["generated_at"],
            "runs": [valid_entry],
        }

        def with_entry(**changes):
            entry = dict(valid_entry)
            entry.update(changes)
            document = dict(valid_doc)
            document["runs"] = [entry]
            return json.dumps(document)

        bad_task = dict(valid_entry["tasks"][0])
        bad_task["passed"] = "yes"
        cases = [
            ("not json", "not valid JSON"),
            ("[]", "must be a JSON object"),
            (
                json.dumps({"schema": "offgrid.coding-benchmark-history/0", "runs": []}),
                "unsupported schema",
            ),
            (json.dumps({"runs": []}), "unsupported schema"),
            (json.dumps({"schema": bench.HISTORY_SCHEMA}), "no runs list"),
            (with_entry(generated_at="not-a-time"), "generated_at"),
            (with_entry(pass_rate=1.5), "pass_rate"),
            (with_entry(total_seconds=-1), "must not be negative"),
            (
                json.dumps(
                    {
                        "schema": bench.HISTORY_SCHEMA,
                        "updated_at": valid_entry["generated_at"],
                        "runs": [valid_entry, "not-an-entry"],
                    }
                ),
                "must be an object",
            ),
            (
                json.dumps(
                    {
                        "schema": bench.HISTORY_SCHEMA,
                        "runs": [
                            dict(valid_entry, tasks=[bad_task])
                        ],
                    }
                ),
                "non-boolean",
            ),
            (
                json.dumps(
                    {
                        "schema": bench.HISTORY_SCHEMA,
                        "runs": [valid_entry] * (bench.MAX_HISTORY_RUNS + 1),
                    }
                ),
                "too many runs",
            ),
            (
                json.dumps(
                    {
                        "schema": bench.HISTORY_SCHEMA,
                        "updated_at": "bad",
                        "runs": [valid_entry],
                    }
                ),
                "updated_at",
            ),
            (
                json.dumps(valid_doc).replace(
                    '"pass_rate": 1.0', '"pass_rate": NaN', 1
                ),
                "not valid JSON",
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = root / "missing.json"
            with self.assertRaisesRegex(bench.BenchmarkError, "was not found"):
                bench.load_history(missing)
            self.assertEqual(bench.load_history(missing, missing_ok=True)["runs"], [])
            for index, (content, needle) in enumerate(cases):
                path = root / f"bad-{index}.json"
                path.write_text(content, encoding="utf-8")
                with self.subTest(case=index):
                    with self.assertRaisesRegex(bench.BenchmarkError, needle):
                        bench.load_history(path)
            large = root / "large.json"
            large.write_bytes(b" " * (bench.MAX_HISTORY_BYTES + 1))
            with self.assertRaisesRegex(bench.BenchmarkError, "too large"):
                bench.load_history(large)

    def test_save_history_is_atomic_and_cleans_up_on_replace_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "history.json"
            report = make_report([("add_slugify", True, 1.0)])
            with mock.patch.object(
                bench.os, "replace", side_effect=OSError("disk full")
            ):
                with self.assertRaisesRegex(
                    bench.BenchmarkError, "could not save history"
                ):
                    bench.append_history(path, report)
            self.assertEqual(list(root.iterdir()), [])
            self.assertFalse(path.exists())

    def test_history_destination_and_limit_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaisesRegex(bench.BenchmarkError, "directory"):
                bench.validate_history_destination(root)
            with self.assertRaisesRegex(bench.BenchmarkError, "folder was not found"):
                bench.validate_history_destination(root / "missing" / "history.json")
            link = root / "history-link.json"
            try:
                link.symlink_to(root / "target.json")
            except (OSError, NotImplementedError):
                link = None
            if link is not None:
                with self.assertRaisesRegex(bench.BenchmarkError, "link or junction"):
                    bench.validate_history_destination(link)
            empty = bench.load_history(root / "missing.json", missing_ok=True)
            for bad in (0, -1, True, "3", bench.MAX_HISTORY_RUNS + 1):
                with self.subTest(limit=bad):
                    with self.assertRaisesRegex(bench.BenchmarkError, "history limit"):
                        bench.summarize_history(empty, limit=bad)
            with mock.patch.object(bench, "REPO_ROOT", root):
                default = bench.default_history_path()
                bench.validate_history_destination(default, create_parents=True)
                self.assertTrue(default.parent.is_dir())


class HistoryCommandLineTests(unittest.TestCase):
    def _run_main(self, argv, fixes=None):
        solver = apply_ref_solver(fixes or {})
        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.object(bench, "make_offgrid_solver", return_value=solver):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = bench.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_run_saves_history_and_history_view_reports_trend(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            history = root / "history.json"
            code, out, err = self._run_main(
                [
                    "--endpoint",
                    LOCAL_ENDPOINT,
                    "--tasks",
                    "add_slugify",
                    "--history-file",
                    str(history),
                    "--json",
                ]
            )
            self.assertEqual(code, 1, err)
            self.assertEqual(err, "")
            self.assertEqual(json.loads(out)["passed"], 0)
            self.assertTrue(history.is_file())

            code, out, err = self._run_main(
                [
                    "--endpoint",
                    LOCAL_ENDPOINT,
                    "--tasks",
                    "add_slugify",
                    "--history-file",
                    str(history),
                    "--json",
                ],
                {"add_slugify": REFERENCE_FIXES["add_slugify"]},
            )
            self.assertEqual(code, 0, err)
            self.assertEqual(err, "")
            self.assertEqual(json.loads(out)["passed"], 1)
            document = bench.load_history(history)
            self.assertEqual(len(document["runs"]), 2)
            self.assertIsNone(document["runs"][0]["previous"])
            previous = document["runs"][1]["previous"]
            self.assertEqual(previous["pass_rate_delta"], 1.0)
            self.assertEqual(previous["status"], "improved")

            code, out, err = self._run_main(
                ["--history", "--history-file", str(history), "--json"]
            )
            self.assertEqual(code, 0, err)
            self.assertEqual(err, "")
            summary = json.loads(out)
            self.assertEqual(summary["run_count"], 2)
            self.assertEqual(summary["shown"], 2)
            self.assertEqual(summary["path"], str(history))
            self.assertEqual(
                summary["runs"][0]["generated_at"],
                document["runs"][1]["generated_at"],
            )
            self.assertEqual(summary["runs"][0]["passed"], 1)
            trend = summary["trend"]
            self.assertEqual(trend["runs"], 2)
            self.assertEqual(trend["pass_rate_delta"], 1.0)
            self.assertEqual(trend["status"], "improved")

            code, out, err = self._run_main(
                [
                    "--history",
                    "--history-file",
                    str(history),
                    "--history-limit",
                    "1",
                ]
            )
            self.assertEqual(code, 0, err)
            self.assertIn("OffGrid coding benchmark history", out)
            self.assertIn("runs: 2 (showing 1)", out)
            self.assertIn("1/1 (100%)", out)
            self.assertNotIn("trend over", out)

            code, out, err = self._run_main(
                [
                    "--endpoint",
                    LOCAL_ENDPOINT,
                    "--tasks",
                    "add_slugify",
                    "--history-file",
                    str(history),
                    "--no-save-history",
                ],
                {"add_slugify": REFERENCE_FIXES["add_slugify"]},
            )
            self.assertEqual(code, 0, err)
            self.assertIn("pass rate: 1/1", out)
            self.assertNotIn("history saved:", out)
            self.assertEqual(len(bench.load_history(history)["runs"]), 2)

    def test_default_history_saves_under_offgrid_and_no_save_skips(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(bench, "REPO_ROOT", root):
                code, out, err = self._run_main(
                    [
                        "--endpoint",
                        LOCAL_ENDPOINT,
                        "--tasks",
                        "add_slugify",
                        "--json",
                    ],
                    {"add_slugify": REFERENCE_FIXES["add_slugify"]},
                )
                self.assertEqual(code, 0, err)
                self.assertEqual(err, "")
                self.assertEqual(json.loads(out)["passed"], 1)
                default = root / ".offgrid" / "benchmarks" / "coding-history.json"
                self.assertTrue(default.is_file())
                self.assertEqual(len(bench.load_history(default)["runs"]), 1)
                other = root / "other.json"
                code, out, err = self._run_main(
                    [
                        "--endpoint",
                        LOCAL_ENDPOINT,
                        "--tasks",
                        "add_slugify",
                        "--history-file",
                        str(other),
                        "--no-save-history",
                        "--json",
                    ],
                    {"add_slugify": REFERENCE_FIXES["add_slugify"]},
                )
                self.assertEqual(code, 0, err)
                self.assertFalse(other.exists())
                self.assertEqual(len(bench.load_history(default)["runs"]), 1)

    def test_corrupt_or_bad_history_warns_without_breaking_the_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            history = root / "history.json"
            history.write_text("not json", encoding="utf-8")
            code, out, err = self._run_main(
                [
                    "--endpoint",
                    LOCAL_ENDPOINT,
                    "--tasks",
                    "add_slugify",
                    "--history-file",
                    str(history),
                    "--json",
                ],
                {"add_slugify": REFERENCE_FIXES["add_slugify"]},
            )
            self.assertEqual(code, 0, err)
            self.assertIn("benchmark warning: history will not be saved", err)
            self.assertIn("not valid JSON", err)
            self.assertEqual(json.loads(out)["passed"], 1)
            self.assertEqual(history.read_text(encoding="utf-8"), "not json")

            code, out, err = self._run_main(
                ["--history", "--history-file", str(history)], {}
            )
            self.assertEqual(code, 2)
            self.assertEqual(out, "")
            self.assertIn("benchmark error: history is not valid JSON", err)
            self.assertNotIn("Traceback", err)

            directory = root / "directory"
            directory.mkdir()
            code, out, err = self._run_main(
                [
                    "--endpoint",
                    LOCAL_ENDPOINT,
                    "--tasks",
                    "add_slugify",
                    "--history-file",
                    str(directory),
                    "--json",
                ],
                {"add_slugify": REFERENCE_FIXES["add_slugify"]},
            )
            self.assertEqual(code, 0, err)
            self.assertIn("benchmark warning: history will not be saved", err)
            self.assertIn("directory", err)
            self.assertEqual(json.loads(out)["passed"], 1)

    def test_history_view_missing_files_and_bad_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = root / "missing.json"
            code, out, err = self._run_main(
                ["--history", "--history-file", str(missing)], {}
            )
            self.assertEqual(code, 2)
            self.assertEqual(out, "")
            self.assertIn("history file was not found", err)
            with mock.patch.object(bench, "REPO_ROOT", root):
                code, out, err = self._run_main(["--history"], {})
                self.assertEqual(code, 0, err)
                self.assertIn("No benchmark history recorded yet.", out)
                code, out, err = self._run_main(["--history", "--json"], {})
                self.assertEqual(code, 0, err)
                summary = json.loads(out)
                self.assertEqual(summary["run_count"], 0)
                self.assertEqual(summary["runs"], [])
                self.assertIsNone(summary["trend"])
            for bad in ("0", "-1", str(bench.MAX_HISTORY_RUNS + 1)):
                with self.subTest(limit=bad):
                    code, out, err = self._run_main(
                        ["--history", "--history-limit", bad], {}
                    )
                    self.assertEqual(code, 2)
                    self.assertEqual(out, "")
                    self.assertIn("--history-limit", err)

    def test_help_lists_history_options(self):
        helped = bench.build_parser().format_help()
        for flag in (
            "--history-file",
            "--history",
            "--history-limit",
            "--save-history",
            "--no-save-history",
        ):
            self.assertIn(flag, helped)


class RealSolverFlowTests(unittest.TestCase):
    def test_real_solver_command_passes_one_task_with_fake_server(self):
        plan = {
            "summary": "implement slugify",
            "steps": [
                {
                    "id": 1,
                    "title": "implement slugify",
                    "agent": "coder",
                    "task": "Implement slugify in textutil.py",
                    "files": ["textutil.py"],
                    "depends_on": [],
                }
            ],
            "verify": "",
        }
        solution = REFERENCE_FIXES["add_slugify"]["textutil.py"]
        model = serve(
            [
                when("planner", text(json.dumps(plan))),
                when("coder", tool("write_file", path="textutil.py", content=solution)),
                when("coder", tool("finish", summary="implemented slugify")),
                when(
                    "reviewer",
                    text('{"verdict": "approve", "issues": [], "instructions": ""}'),
                ),
                when("lead", text("Implemented slugify.")),
            ]
        )
        self.addCleanup(model.stop)
        task = bench.select_tasks(["add_slugify"])[0]
        report = bench.run_benchmark(
            [task],
            endpoint=model.url,
            model="fake",
            timeout_seconds=120.0,
            check_timeout=30.0,
        )
        self.assertEqual(report["passed"], 1, report)
        self.assertEqual(report["total"], 1)
        self.assertIn("textutil.py", report["tasks"][0]["changed_files"])


if __name__ == "__main__":
    unittest.main()
