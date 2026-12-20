import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.fake_llm import serve, text, tool, when

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "offline_coding_benchmark.py"

_SPEC = importlib.util.spec_from_file_location("offgrid_offline_benchmark", SCRIPT)
bench = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = bench
assert _SPEC.loader is not None
_SPEC.loader.exec_module(bench)

LOCAL_ENDPOINT = "http://127.0.0.1:1/v1"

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
        self.assertGreaterEqual(len(names), 5)
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(set(REFERENCE_FIXES), set(names))
        kinds = {task.kind for task in bench.TASKS}
        self.assertGreaterEqual(len(kinds), 5)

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
        for text in ("--endpoint", "--allow-remote", "--tasks", "--list", "--json"):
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
