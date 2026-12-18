"""Tests for the parallel unittest shard runner."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "run_tests_parallel.py"


def _load_runner():
    spec = importlib.util.spec_from_file_location("run_tests_parallel", SCRIPT)
    if spec is None or spec.loader is None:
        raise AssertionError(f"could not load {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ParallelTestRunnerTests(unittest.TestCase):
    def setUp(self):
        self.runner = _load_runner()

    def test_partition_covers_every_module_exactly_once(self):
        modules = self.runner.test_modules(ROOT)
        self.assertGreater(len(modules), 10)
        for total in (1, 2, 3, 4, 7, 16):
            with self.subTest(total=total):
                buckets = self.runner.partition(ROOT, total)
                self.assertEqual(len(buckets), total)
                flattened = [name for bucket in buckets for name in bucket]
                self.assertEqual(sorted(flattened), sorted(modules))
                self.assertEqual(len(flattened), len(set(flattened)))

    def test_invalid_shard_is_rejected(self):
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            status = self.runner._run_shard(ROOT, 0, 2)
        self.assertEqual(status, 2)
        self.assertIn("between 1 and 2", errors.getvalue())

    def test_parallel_run_passes_and_fails_with_exit_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tests = root / "tests"
            tests.mkdir()
            (tests / "__init__.py").write_text("", encoding="utf-8")
            (tests / "test_pass.py").write_text(
                "import unittest\n"
                "class PassTests(unittest.TestCase):\n"
                "    def test_ok(self):\n"
                "        self.assertEqual(2 + 2, 4)\n",
                encoding="utf-8",
            )
            (tests / "test_fail.py").write_text(
                "import unittest\n"
                "class FailTests(unittest.TestCase):\n"
                "    def test_bad(self):\n"
                "        self.fail('expected failure')\n",
                encoding="utf-8",
            )
            output = io.StringIO()
            errors = io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(
                errors
            ):
                status = self.runner.main(["--repo", tmp, "--jobs", "2"])
            self.assertEqual(status, 1)
            self.assertIn("expected failure", output.getvalue())
            self.assertIn("test shards failed", errors.getvalue())

            (tests / "test_fail.py").unlink()
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                status = self.runner.main(["--repo", tmp, "--jobs", "2"])
            self.assertEqual(status, 0, output.getvalue())
            self.assertIn("passed", output.getvalue())


if __name__ == "__main__":
    unittest.main()
