"""The local training suite: setup, diagnostics, lessons, and history."""

import errno
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import offgrid.training as training_module
from offgrid.config import Config
from offgrid.models import Completion
from offgrid.training import (
    CONFIG_MAX_BYTES,
    HISTORY_MAX_BYTES,
    MAX_TEST_OUTPUT,
    REPORT_MAX_BYTES,
    SCAN_CACHE_FILE,
    TrainingBusy,
    TrainingConfig,
    TrainingError,
    TrainingLock,
    TrainingSuite,
    compare_training_reports,
    load_training_config,
    parse_test_failures,
    normalize_training_paths,
    save_training_config,
    training_lock_status,
    training_paths,
)
from offgrid.workspace import Workspace


class TrainingConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_setup_round_trips_and_normalizes(self):
        config = Config()
        paths = training_paths(self.root, config)
        saved = save_training_config(
            paths.config,
            TrainingConfig(
                software_paths=(".",),
                hardware=False,
                run_tests=True,
                test_command="python3 -m pytest -q",
                interval=2,
                max_files=20,
            ),
        )
        self.assertEqual(saved.interval, 2)
        self.assertEqual(saved.max_files, 100)
        loaded, warnings = load_training_config(paths.config)
        self.assertFalse(warnings)
        self.assertEqual(loaded.software_paths, (".",))
        self.assertFalse(loaded.hardware)
        self.assertTrue(loaded.run_tests)
        self.assertEqual(loaded.test_command, "python3 -m pytest -q")
        self.assertEqual(saved.keep_reports, 50)
        self.assertEqual(saved.test_timeout, 300)
        self.assertTrue(paths.config.is_file())

    def test_corrupt_config_is_reported_without_crashing(self):
        config = Config()
        paths = training_paths(self.root, config)
        paths.config.parent.mkdir(parents=True)
        paths.config.write_text("{not json", encoding="utf-8")
        loaded, warnings = load_training_config(paths.config)
        self.assertEqual(loaded.software_paths, (".",))
        self.assertTrue(warnings)

    def test_oversized_config_is_ignored_with_a_warning(self):
        paths = training_paths(self.root, Config())
        paths.config.parent.mkdir(parents=True)
        paths.config.write_bytes(b"{" + b" " * CONFIG_MAX_BYTES + b"}")
        loaded, warnings = load_training_config(paths.config)
        self.assertEqual(loaded, TrainingConfig())
        self.assertTrue(any("larger than" in warning for warning in warnings))

    def test_failed_config_replace_keeps_the_previous_setup(self):
        paths = training_paths(self.root, Config())
        save_training_config(
            paths.config,
            TrainingConfig(
                software_paths=(".",),
                hardware=False,
                run_tests=False,
                interval=2,
            ),
        )
        before = paths.config.read_bytes()
        with mock.patch(
            "offgrid.private.os.replace", side_effect=OSError("simulated disk failure")
        ):
            with self.assertRaises(OSError):
                save_training_config(
                    paths.config,
                    TrainingConfig(
                        software_paths=(".",),
                        hardware=False,
                        run_tests=False,
                        interval=3,
                    ),
                )
        self.assertEqual(paths.config.read_bytes(), before)
        self.assertEqual(
            list(paths.config.parent.glob(paths.config.name + ".*.tmp")), []
        )

    def test_failed_config_flush_keeps_the_previous_setup(self):
        paths = training_paths(self.root, Config())
        save_training_config(
            paths.config,
            TrainingConfig(
                software_paths=(".",),
                hardware=False,
                run_tests=False,
                interval=2,
            ),
        )
        before = paths.config.read_bytes()
        with mock.patch(
            "offgrid.private.os.fsync", side_effect=OSError("simulated disk full")
        ):
            with self.assertRaises(OSError):
                save_training_config(
                    paths.config,
                    TrainingConfig(
                        software_paths=(".",),
                        hardware=False,
                        run_tests=False,
                        interval=3,
                    ),
                )
        self.assertEqual(paths.config.read_bytes(), before)
        self.assertEqual(
            list(paths.config.parent.glob(paths.config.name + ".*.tmp")), []
        )

    def test_service_targets_cannot_escape_the_workspace(self):
        with self.assertRaises(TrainingError):
            normalize_training_paths(self.root, [".."])
        with self.assertRaises(TrainingError):
            normalize_training_paths(self.root, ["missing"])
        with self.assertRaises(TrainingError):
            normalize_training_paths(self.root, ["bad\x00path"])

    def test_invalid_numbers_fall_back(self):
        warnings = []
        loaded = TrainingConfig.from_dict(
            {
                "interval": float("nan"),
                "max_files": float("inf"),
                "keep_reports": float("inf"),
                "test_timeout": float("inf"),
                "version": float("inf"),
            },
            warnings,
        )
        self.assertEqual(loaded.interval, 3600.0)
        self.assertEqual(loaded.max_files, 4000)
        self.assertEqual(loaded.keep_reports, 50)
        self.assertEqual(loaded.test_timeout, 300)
        self.assertTrue(any("interval" in warning for warning in warnings))
        self.assertTrue(any("max_files" in warning for warning in warnings))

    def test_non_text_paths_and_commands_are_rejected_with_warnings(self):
        warnings = []
        loaded = TrainingConfig.from_dict(
            {
                "software_paths": [42, "tests", "bad\x00path"],
                "test_command": ["python3", "-m", "pytest"],
            },
            warnings,
        )
        self.assertEqual(loaded.software_paths, ("tests",))
        self.assertEqual(loaded.test_command, "")
        self.assertTrue(any("software_paths" in warning for warning in warnings))
        self.assertTrue(any("test_command" in warning for warning in warnings))
        self.assertTrue(any("NUL" in warning for warning in warnings))

    def test_nul_byte_test_command_is_discarded_with_a_warning(self):
        warnings = []
        loaded = TrainingConfig.from_dict(
            {"test_command": "python3 -m pytest\x00; echo unsafe"}, warnings
        )
        self.assertEqual(loaded.test_command, "")
        self.assertTrue(any("NUL" in warning for warning in warnings))

    def test_retention_and_timeout_are_normalized(self):
        loaded = TrainingConfig.from_dict(
            {"keep_reports": 0, "test_timeout": 99999}
        )
        self.assertEqual(loaded.keep_reports, 1)
        self.assertEqual(loaded.test_timeout, 3600)

    def test_invalid_retention_and_timeout_fall_back(self):
        warnings = []
        loaded = TrainingConfig.from_dict(
            {"keep_reports": "many", "test_timeout": "slow"}, warnings
        )
        self.assertEqual(loaded.keep_reports, 50)
        self.assertEqual(loaded.test_timeout, 300)
        self.assertTrue(any("keep_reports" in warning for warning in warnings))
        self.assertTrue(any("test_timeout" in warning for warning in warnings))

    def test_string_booleans_are_read_explicitly_with_warnings(self):
        warnings = []
        loaded = TrainingConfig.from_dict(
            {
                "run_tests": "false",
                "hardware": "no",
                "model_summary": "true",
                "accept_diagnostics": "off",
            },
            warnings,
        )
        self.assertFalse(loaded.run_tests)
        self.assertFalse(loaded.hardware)
        self.assertTrue(loaded.model_summary)
        self.assertFalse(loaded.accept_diagnostics)
        for key in ("run_tests", "hardware", "model_summary", "accept_diagnostics"):
            self.assertTrue(
                any(key in warning for warning in warnings), (key, warnings)
            )

    def test_unreadable_boolean_falls_back_to_its_default(self):
        warnings = []
        loaded = TrainingConfig.from_dict({"run_tests": "sometimes"}, warnings)
        self.assertFalse(loaded.run_tests)
        self.assertTrue(any("true or false" in warning for warning in warnings))

    def test_future_config_version_is_refused_with_defaults(self):
        warnings = []
        loaded = TrainingConfig.from_dict(
            {
                "version": 99,
                "run_tests": True,
                "test_command": "python3 -m pytest -q",
            },
            warnings,
        )
        self.assertEqual(loaded.version, 1)
        self.assertFalse(loaded.run_tests)
        self.assertEqual(loaded.software_paths, (".",))
        self.assertTrue(any("newer" in warning for warning in warnings))

    def test_nul_byte_paths_are_dropped_with_a_warning(self):
        warnings = []
        loaded = TrainingConfig.from_dict(
            {"software_paths": ["bad\x00path"]}, warnings
        )
        self.assertEqual(loaded.software_paths, (".",))
        self.assertTrue(any("NUL" in warning for warning in warnings))


class TrainingPathConfinementTests(unittest.TestCase):
    """Training state and reports must stay inside the workspace."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.root = self.base / "workspace"
        self.root.mkdir()
        self.outside = self.base / "outside"
        self.outside.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def symlink(self, link, target):
        try:
            link.symlink_to(target, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlinks unavailable: {exc}")

    def symlink_file(self, link, target):
        try:
            link.symlink_to(target, target_is_directory=False)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlinks unavailable: {exc}")

    def test_absolute_session_dir_is_rejected(self):
        for target in (str(self.outside), str(self.root / "state")):
            with self.assertRaises(TrainingError) as caught:
                training_paths(self.root, Config(session_dir=target))
            self.assertIn("relative", str(caught.exception))
        self.assertFalse((self.outside / "training").exists())

    def test_session_dir_cannot_escape_with_parent_segments(self):
        with self.assertRaises(TrainingError) as caught:
            training_paths(self.root, Config(session_dir="../outside"))
        self.assertIn("outside the workspace", str(caught.exception))
        self.assertFalse((self.outside / "training").exists())

    def test_nul_session_dir_is_rejected(self):
        with self.assertRaises(TrainingError) as caught:
            training_paths(self.root, Config(session_dir="bad\x00dir"))
        self.assertIn("NUL", str(caught.exception))

    def test_symlinked_session_dir_cannot_escape(self):
        self.symlink(self.root / ".offgrid", self.outside)
        with self.assertRaises(TrainingError) as caught:
            training_paths(self.root, Config())
        self.assertIn("outside the workspace", str(caught.exception))

    def test_symlinked_training_state_is_rejected(self):
        state = self.root / ".offgrid" / "training"
        state.parent.mkdir(parents=True)
        self.symlink(state, self.outside)
        with self.assertRaises(TrainingError) as caught:
            training_paths(self.root, Config())
        self.assertIn("symlink", str(caught.exception))
        with self.assertRaises(TrainingError):
            TrainingSuite(Workspace(str(self.root)), Config())
        self.assertFalse((self.outside / "config.json").exists())

    def test_symlinked_config_is_rejected(self):
        state = self.root / ".offgrid" / "training"
        state.mkdir(parents=True)
        target = self.outside / "config.json"
        target.write_text(json.dumps({"run_tests": True}), encoding="utf-8")
        self.symlink_file(state / "config.json", target)
        with self.assertRaises(TrainingError) as caught:
            training_paths(self.root, Config())
        self.assertIn("config", str(caught.exception))
        self.assertIn("symlink", str(caught.exception))
        self.assertEqual(target.read_text(encoding="utf-8"), '{"run_tests": true}')

    def test_symlinked_runs_directory_is_rejected(self):
        state = self.root / ".offgrid" / "training"
        state.mkdir(parents=True)
        self.symlink(state / "runs", self.outside)
        with self.assertRaises(TrainingError) as caught:
            training_paths(self.root, Config())
        self.assertIn("runs", str(caught.exception))
        self.assertIn("symlink", str(caught.exception))
        with self.assertRaises(TrainingError):
            TrainingSuite(Workspace(str(self.root)), Config())
        self.assertEqual(list(self.outside.iterdir()), [])

    def test_symlinked_history_is_rejected(self):
        state = self.root / ".offgrid" / "training"
        state.mkdir(parents=True)
        target = self.outside / "history.json"
        target.write_text("{}", encoding="utf-8")
        self.symlink_file(state / "history.json", target)
        with self.assertRaises(TrainingError) as caught:
            training_paths(self.root, Config())
        self.assertIn("history", str(caught.exception))
        self.assertIn("symlink", str(caught.exception))

    def test_non_directory_state_paths_are_rejected(self):
        state = self.root / ".offgrid" / "training"
        state.mkdir(parents=True)
        (state / "runs").write_text("not a directory", encoding="utf-8")
        with self.assertRaises(TrainingError) as caught:
            training_paths(self.root, Config())
        self.assertIn("not a directory", str(caught.exception))


class TrainingSuiteTests(unittest.TestCase):
    class FakeProvider:
        def __init__(self):
            self.model = "fake"
            self.endpoint = "http://127.0.0.1:9/v1"
            self.calls = []

        def health(self):
            return True, "ok, model 'fake'"

        def chat(self, messages, **kwargs):
            self.calls.append((messages, kwargs))
            return Completion(
                text=json.dumps(
                    {
                        "lessons": [
                            {
                                "text": "Training evidence says the local project is Python.",
                                "kind": "lesson",
                                "confidence": 0.6,
                            }
                        ]
                    }
                )
            )

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
        (self.root / "tests").mkdir()
        (self.root / "tests" / "test_app.py").write_text(
            "def test_add():\n    assert 1 + 1 == 2\n", encoding="utf-8"
        )
        (self.root / "pyproject.toml").write_text(
            "[project]\nname = \"demo\"\nversion = \"1.0\"\n", encoding="utf-8"
        )
        self.config = Config(
            memory=True, color=False, verbose=0, command_policy="auto"
        )
        self.training = TrainingConfig(
            software_paths=(".",),
            hardware=False,
            run_tests=False,
            model_summary=False,
        )

    def tearDown(self):
        self.tmp.cleanup()

    def suite(self, training=None, provider=None):
        return TrainingSuite(
            Workspace(str(self.root)),
            self.config,
            training=training or self.training,
            provider=provider,
        )

    @staticmethod
    def _python_command(code):
        executable = (
            f'"{sys.executable}"' if os.name == "nt" else shlex.quote(sys.executable)
        )
        return f'{executable} -c "{code}"'

    def test_diagnostics_inventory_and_report_are_written(self):
        report = self.suite().run_once(learn=False)
        self.assertTrue(report.healthy, report.as_dict())
        self.assertEqual(report.software.files, 3)
        self.assertIn("Python", report.software.languages)
        self.assertIn("pyproject.toml", report.software.manifests)
        self.assertIn("tests/test_app.py", report.software.targets[0].sample_files)
        self.assertEqual(report.lessons, [])
        saved = self.root / ".offgrid" / "training" / "runs" / (report.id + ".json")
        self.assertTrue(saved.is_file())
        payload = json.loads(saved.read_text())
        self.assertEqual(payload["id"], report.id)
        self.assertTrue(payload["healthy"])

    def test_scan_cache_reuses_unchanged_walk_and_compile(self):
        suite = self.suite()
        first = suite.run_once(learn=False)
        cache_path = suite.paths.state / SCAN_CACHE_FILE
        self.assertTrue(cache_path.is_file())
        cache = json.loads(cache_path.read_text(encoding="utf-8"))
        self.assertEqual(cache["version"], 2)
        self.assertLessEqual(len(cache["syntax"]), suite.training.max_files)

        with mock.patch(
            "offgrid.training.os.walk", side_effect=AssertionError("re-walked")
        ), mock.patch(
            "builtins.compile", side_effect=AssertionError("recompiled")
        ):
            second = suite.run_once(learn=False)
        self.assertEqual(second.software.files, first.software.files)
        self.assertEqual(
            second.software.syntax_scanned, first.software.syntax_scanned
        )

    def test_scan_cache_recompiles_changed_file_without_rewalking(self):
        suite = self.suite()
        suite.run_once(learn=False)
        (self.root / "app.py").write_text(
            "def add(a, b):\n    return a + b + 1\n", encoding="utf-8"
        )
        with mock.patch(
            "offgrid.training.os.walk", side_effect=AssertionError("re-walked")
        ), mock.patch("builtins.compile", wraps=compile) as compiler:
            report = suite.run_once(learn=False)
        self.assertEqual(compiler.call_count, 1)
        self.assertEqual(report.software.files, 3)

    def test_scan_cache_rewalks_when_a_file_is_added(self):
        suite = self.suite()
        suite.run_once(learn=False)
        (self.root / "new_module.py").write_text("value = 1\n", encoding="utf-8")
        with mock.patch(
            "offgrid.training.os.walk", wraps=os.walk
        ) as walker:
            report = suite.run_once(learn=False)
        self.assertGreaterEqual(walker.call_count, 1)
        self.assertEqual(report.software.files, 4)

    def test_scan_cache_rewalks_when_a_file_is_added_in_the_same_timestamp(self):
        suite = self.suite()
        suite.run_once(learn=False)
        before = self.root.stat()
        (self.root / "new_module.py").write_text("value = 1\n", encoding="utf-8")
        os.utime(self.root, ns=(before.st_atime_ns, before.st_mtime_ns))
        with mock.patch(
            "offgrid.training.os.walk", wraps=os.walk
        ) as walker:
            report = suite.run_once(learn=False)
        self.assertGreaterEqual(walker.call_count, 1)
        self.assertEqual(report.software.files, 4)

    def test_scan_cache_invalidates_on_config_change(self):
        suite = self.suite()
        suite.run_once(learn=False)
        changed = TrainingConfig(
            software_paths=(".",),
            hardware=False,
            run_tests=False,
            model_summary=False,
            max_files=101,
        )
        with mock.patch(
            "offgrid.training.os.walk", wraps=os.walk
        ) as walker, mock.patch("builtins.compile", wraps=compile) as compiler:
            report = self.suite(training=changed).run_once(learn=False)
        self.assertGreaterEqual(walker.call_count, 1)
        self.assertGreaterEqual(compiler.call_count, 1)
        self.assertEqual(report.software.files, 3)

    def test_scan_cache_preserves_limit_with_overlapping_targets(self):
        (self.root / "b.py").write_text("b = 1\n", encoding="utf-8")
        training = TrainingConfig(
            software_paths=("app.py", "."),
            hardware=False,
            run_tests=False,
            model_summary=False,
            max_files=2,
        )
        suite = self.suite(training=training)
        first = suite.run_once(learn=False)
        self.assertEqual(first.software.files, 2)
        self.assertEqual([target.files for target in first.software.targets], [1, 1])
        self.assertTrue(first.software.targets[1].truncated)

        with mock.patch(
            "offgrid.training.os.walk", side_effect=AssertionError("re-walked")
        ), mock.patch("builtins.compile", side_effect=AssertionError("recompiled")):
            second = suite.run_once(learn=False)
        self.assertEqual(second.software.files, 2)
        self.assertEqual(
            [target.files for target in second.software.targets], [1, 1]
        )
        self.assertTrue(second.software.targets[1].truncated)

    def test_scan_cache_is_bounded_by_max_files(self):
        for index in range(120):
            (self.root / f"generated_{index:03d}.py").write_text(
                f"value_{index} = {index}\n", encoding="utf-8"
            )
        training = TrainingConfig(
            software_paths=(".",),
            hardware=False,
            run_tests=False,
            model_summary=False,
            max_files=100,
        )
        suite = self.suite(training=training)
        report = suite.run_once(learn=False)
        self.assertEqual(report.software.files, 100)
        self.assertTrue(report.software.truncated)
        cache = json.loads(
            suite.paths.state.joinpath(SCAN_CACHE_FILE).read_text(
                encoding="utf-8"
            )
        )
        self.assertLessEqual(
            sum(len(item["files"]) for item in cache["targets"]), 100
        )
        self.assertLessEqual(len(cache["syntax"]), 100)

    def test_scan_cache_ignores_corrupt_data_and_rewrites_it(self):
        suite = self.suite()
        suite.run_once(learn=False)
        cache_path = suite.paths.state / SCAN_CACHE_FILE
        cache_path.write_text("{not json", encoding="utf-8")
        report = suite.run_once(learn=False)
        self.assertTrue(report.healthy, report.as_dict())
        cache = json.loads(cache_path.read_text(encoding="utf-8"))
        self.assertEqual(cache["version"], 2)
        self.assertTrue(cache["targets"])

    def test_syntax_error_is_a_required_diagnostic_and_lesson(self):
        (self.root / "broken.py").write_text("def broken(:\n    pass\n", encoding="utf-8")
        report = self.suite().run_once(learn=False)
        self.assertFalse(report.healthy)
        self.assertTrue(any(check.name == "python-syntax" and not check.ok for check in report.checks))

        report = self.suite().run_once(learn=True)
        self.assertTrue(any(item["kind"] == "warning" for item in report.lessons))
        memory = self.root / ".offgrid" / "memory.db"
        import sqlite3

        db = sqlite3.connect(str(memory))
        try:
            rows = db.execute(
                "SELECT status, text FROM memories WHERE text LIKE '%syntax%'"
            ).fetchall()
        finally:
            db.close()
        self.assertTrue(rows)
        self.assertTrue(all(row[0] == "pending" for row in rows))

    def test_accept_diagnostics_accepts_measured_lessons_only(self):
        training = TrainingConfig(
            software_paths=(".",),
            hardware=False,
            run_tests=False,
            model_summary=True,
            accept_diagnostics=True,
        )
        provider = self.FakeProvider()
        report = self.suite(training=training, provider=provider).run_once(
            learn=True, accept_diagnostics=True
        )
        statuses = {item["source"]: item["status"] for item in report.lessons}
        self.assertEqual(statuses["training:diagnostics"], "accepted")
        self.assertEqual(statuses["training:model"], "pending")

    def test_test_command_runs_and_records_evidence(self):
        command = self._python_command("print('training test')")
        training = TrainingConfig(
            software_paths=(".",),
            hardware=False,
            run_tests=True,
            test_command=command,
            model_summary=False,
        )
        report = self.suite(training=training).run_once(learn=True)
        self.assertIsNotNone(report.software.tests)
        self.assertTrue(report.software.tests.ran)
        self.assertTrue(report.software.tests.ok)
        self.assertTrue(any(item["verify_command"] == command for item in report.lessons))

    def test_failed_test_is_a_warning_and_unhealthy(self):
        command = self._python_command("raise SystemExit(7)")
        training = TrainingConfig(
            software_paths=(".",),
            hardware=False,
            run_tests=True,
            test_command=command,
            model_summary=False,
        )
        report = self.suite(training=training).run_once(learn=True)
        self.assertFalse(report.healthy)
        self.assertFalse(report.software.tests.ok)
        self.assertTrue(any(item["kind"] == "warning" for item in report.lessons))

    def test_parser_extracts_pytest_and_unittest_failures(self):
        failures = parse_test_failures(
            "FAILED tests/test_a.py::test_one - AssertionError: nope\n"
            "FAIL: test_two (pkg.test_mod.Case.test_two)\n"
            "ERROR tests/test_b.py::test_three - boom\n"
        )
        self.assertEqual(
            [(item["path"], item["case"], item["kind"]) for item in failures],
            [
                ("pkg.test_mod.Case.test_two", "test_two", "failure"),
                ("tests/test_a.py", "test_one", "failure"),
                ("tests/test_b.py", "test_three", "error"),
            ],
        )
        self.assertEqual(failures[1]["message"], "AssertionError: nope")
        self.assertEqual(parse_test_failures("no test output here"), [])

    def test_failed_test_cases_are_saved_and_compared(self):
        command = self._python_command(
            "print('FAILED tests/test_demo.py::test_nope - boom'); "
            "raise SystemExit(1)"
        )
        training = TrainingConfig(
            software_paths=(".",),
            hardware=False,
            run_tests=True,
            test_command=command,
            model_summary=False,
        )
        suite = self.suite(training=training)
        first = suite.run_once(learn=False)
        self.assertFalse(first.software.tests.ok)
        self.assertEqual(
            [(item["path"], item["case"]) for item in first.software.tests.failures],
            [("tests/test_demo.py", "test_nope")],
        )
        saved = json.loads(
            (suite.paths.runs / (first.id + ".json")).read_text(encoding="utf-8")
        )
        self.assertEqual(
            saved["software"]["tests"]["failures"][0]["case"], "test_nope"
        )

        second = suite.run_once(learn=False)
        comparison = second.comparison
        self.assertEqual(comparison["test_failures"]["previous"], 1)
        self.assertEqual(comparison["test_failures"]["current"], 1)
        self.assertEqual(comparison["new_test_failures"], [])
        self.assertEqual(comparison["fixed_test_failures"], [])

    def test_comparison_separates_new_and_fixed_test_cases(self):
        previous = {
            "id": "previous",
            "software": {
                "tests": {
                    "ran": True,
                    "ok": False,
                    "failures": [
                        {
                            "path": "tests/test_a.py",
                            "case": "test_old",
                            "kind": "failure",
                            "message": "old",
                        },
                        {
                            "path": "tests/test_a.py",
                            "case": "test_same",
                            "kind": "failure",
                            "message": "same",
                        },
                    ],
                }
            },
        }
        current = {
            "id": "current",
            "software": {
                "tests": {
                    "ran": True,
                    "ok": False,
                    "failures": [
                        {
                            "path": "tests/test_a.py",
                            "case": "test_new",
                            "kind": "failure",
                            "message": "new",
                        },
                        {
                            "path": "tests/test_a.py",
                            "case": "test_same",
                            "kind": "failure",
                            "message": "changed detail",
                        },
                    ],
                }
            },
        }
        comparison = compare_training_reports(previous, current)
        self.assertEqual(
            [item["case"] for item in comparison["new_test_failures"]],
            ["test_new"],
        )
        self.assertEqual(
            [item["case"] for item in comparison["fixed_test_failures"]],
            ["test_old"],
        )
        self.assertEqual(comparison["test_failures"]["previous"], 2)
        self.assertEqual(comparison["test_failures"]["current"], 2)
        self.assertEqual(comparison["test_failures"]["new"], 1)
        self.assertEqual(comparison["test_failures"]["fixed"], 1)

    def test_comparison_adds_local_alerts_for_new_failures_and_duration(self):
        previous = {
            "id": "previous",
            "checks": [],
            "software": {
                "files": 1,
                "tests": {"ran": True, "ok": True, "duration": 1.0},
            },
        }
        current = {
            "id": "current",
            "checks": [
                {
                    "category": "software",
                    "name": "python-syntax",
                    "ok": False,
                    "detail": "bad syntax",
                    "required": True,
                }
            ],
            "software": {
                "files": 1,
                "tests": {"ran": True, "ok": True, "duration": 2.0},
            },
        }
        comparison = compare_training_reports(previous, current)
        self.assertEqual(
            [item["kind"] for item in comparison["alerts"]],
            ["new_failure", "duration_regression"],
        )
        self.assertIn("New required failure", comparison["alerts"][0]["title"])
        self.assertIn("1.00s -> 2.00s", comparison["alerts"][1]["detail"])

        below_threshold = compare_training_reports(
            {
                "id": "previous",
                "software": {
                    "tests": {"ran": True, "ok": True, "duration": 10.0}
                },
            },
            {
                "id": "current",
                "software": {
                    "tests": {"ran": True, "ok": True, "duration": 11.0}
                },
            },
        )
        self.assertEqual(below_threshold["alerts"], [])

    def test_comparison_uses_the_last_healthy_baseline(self):
        suite = self.suite()
        first = suite.run_once(learn=False)
        self.assertTrue(first.healthy)

        (self.root / "broken.py").write_text("def broken(:\n    pass\n", encoding="utf-8")
        second = suite.run_once(learn=False)
        self.assertFalse(second.healthy)
        self.assertEqual(second.healthy_baseline, {})

        (self.root / "broken2.py").write_text("def broken2(:\n    pass\n", encoding="utf-8")
        third = suite.run_once(learn=False)
        self.assertFalse(third.healthy)
        self.assertTrue(third.healthy_baseline["available"])
        self.assertEqual(third.healthy_baseline["previous_id"], first.id)
        self.assertEqual(
            {item["name"] for item in third.healthy_baseline["new_failures"]},
            {"python-syntax"},
        )
        self.assertEqual(
            suite.status()["healthy_baseline"]["previous_id"], first.id
        )
        saved = json.loads(
            (suite.paths.runs / (third.id + ".json")).read_text(encoding="utf-8")
        )
        self.assertEqual(saved["healthy_baseline"]["previous_id"], first.id)

    def test_history_and_status_are_bounded(self):
        suite = self.suite()
        first = suite.run_once(learn=False)
        second = suite.run_once(learn=False)
        rows = suite.history(limit=1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], second.id)
        status = suite.status()
        self.assertEqual(status["last_report"]["id"], second.id)
        self.assertTrue(status["reports"])
        self.assertNotEqual(first.id, second.id)
        self.assertFalse(status["running"])
        self.assertFalse(status["lock"]["stale"])

    def test_cross_process_lock_refuses_concurrent_run_and_reports_owner(self):
        suite = self.suite()
        result = suite.paths.state / "child-result"
        lock = TrainingLock(suite.paths.lock)
        lock.acquire("parent run")
        process = None
        try:
            child_code = (
                "import sys\n"
                "from pathlib import Path\n"
                "from offgrid.training import TrainingBusy, TrainingLock\n"
                "output = Path(sys.argv[2])\n"
                "try:\n"
                "    TrainingLock(Path(sys.argv[1])).acquire('child run')\n"
                "except TrainingBusy as exc:\n"
                "    output.write_text('busy: ' + str(exc))\n"
                "else:\n"
                "    output.write_text('acquired')\n"
            )
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    child_code,
                    str(suite.paths.lock),
                    str(result),
                ],
                cwd=str(Path(__file__).resolve().parents[1]),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                errors="replace",
            )
            process.wait(timeout=10)
            output = result.read_text(encoding="utf-8") if result.is_file() else ""
            self.assertTrue(
                output.startswith("busy:"),
                "child did not refuse the held lock: "
                + (output or process.stderr.read().strip() if process.stderr else ""),
            )
            with self.assertRaises(TrainingBusy) as caught:
                suite.run_once(learn=False)
            self.assertIn("already running", str(caught.exception))
            self.assertIn(str(os.getpid()), str(caught.exception))
            status = suite.status()
            self.assertTrue(status["running"])
            self.assertFalse(status["lock"]["stale"])
            self.assertEqual(status["lock"]["owner"]["pid"], os.getpid())
        finally:
            if process is not None:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
                if process.stderr is not None:
                    process.stderr.close()
            lock.release()

    def test_stale_lock_is_reported_then_reclaimed(self):
        suite = self.suite()
        lock_path = suite.paths.lock
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_path.write_text(
            json.dumps(
                {
                    "pid": 99999999,
                    "started": time.time() - 7200,
                    "started_at": "old dead run",
                    "state": "running",
                    "action": "child run",
                }
            ),
            encoding="utf-8",
        )
        status = training_lock_status(lock_path)
        self.assertFalse(status["running"])
        self.assertTrue(status["stale"])
        self.assertEqual(status["owner"]["pid"], 99999999)

        report = suite.run_once(learn=False)
        self.assertTrue(report.healthy, report.as_dict())
        status = suite.status()
        self.assertFalse(status["running"])
        self.assertFalse(status["lock"]["stale"])

    def test_history_repair_waits_for_the_training_lock(self):
        suite = self.suite()
        report = suite.run_once(learn=False)
        suite.paths.history.write_text("{not json", encoding="utf-8")
        lock = TrainingLock(suite.paths.lock)
        lock.acquire("test holder")
        try:
            rows = suite.history(limit=5)
            self.assertEqual(rows[0]["id"], report.id)
            self.assertEqual(
                suite.paths.history.read_text(encoding="utf-8"), "{not json"
            )
        finally:
            lock.release()
        rows = suite.history(limit=5)
        self.assertEqual(rows[0]["id"], report.id)
        index = json.loads(suite.paths.history.read_text(encoding="utf-8"))
        self.assertEqual([row["id"] for row in index["reports"]], [report.id])

    def test_lock_family_platform_mapping(self):
        for name in (
            "darwin",
            "ios",
            "freebsd13",
            "openbsd",
            "netbsd",
            "dragonfly",
        ):
            self.assertTrue(training_module._lock_families_shared(name), name)
        for name in ("linux", "linux2", "win32", ""):
            self.assertFalse(training_module._lock_families_shared(name), name)

    def test_shared_flock_table_uses_one_lock_family_to_avoid_self_collision(self):
        # macOS and the BSDs keep flock and lockf in one per-file lock table.
        # Taking flock and then lockf in one process makes macOS reject the
        # second call with EAGAIN, which surfaced as a false TrainingBusy.
        fake = types.SimpleNamespace(
            LOCK_EX=2,
            LOCK_NB=4,
            LOCK_UN=8,
            flock=mock.Mock(),
            lockf=mock.Mock(side_effect=OSError(errno.EAGAIN, "lock busy")),
        )
        with mock.patch.object(
            training_module, "_lock_families_shared", return_value=True
        ), mock.patch.object(training_module, "_fcntl", fake):
            report = self.suite().run_once(learn=False)
        self.assertTrue(report.healthy, report.as_dict())
        fake.lockf.assert_not_called()
        flock_ops = [call.args[1] for call in fake.flock.call_args_list]
        self.assertIn(fake.LOCK_EX | fake.LOCK_NB, flock_ops)
        self.assertIn(fake.LOCK_UN, flock_ops)

    def test_separate_lock_families_layer_flock_and_lockf(self):
        fake = types.SimpleNamespace(
            LOCK_EX=2,
            LOCK_NB=4,
            LOCK_UN=8,
            flock=mock.Mock(),
            lockf=mock.Mock(),
        )
        with mock.patch.object(
            training_module, "_lock_families_shared", return_value=False
        ), mock.patch.object(training_module, "_fcntl", fake):
            lock = TrainingLock(self.suite().paths.lock)
            lock.acquire("test run")
            try:
                self.assertTrue(fake.flock.called)
                self.assertTrue(fake.lockf.called)
            finally:
                lock.release()
        flock_ops = [call.args[1] for call in fake.flock.call_args_list]
        lockf_ops = [call.args[1] for call in fake.lockf.call_args_list]
        self.assertIn(fake.LOCK_EX | fake.LOCK_NB, flock_ops)
        self.assertIn(fake.LOCK_UN, flock_ops)
        self.assertIn(fake.LOCK_EX | fake.LOCK_NB, lockf_ops)
        self.assertIn(fake.LOCK_UN, lockf_ops)

    def test_config_warnings_reach_the_report_and_status(self):
        paths = training_paths(self.root, self.config)
        paths.config.parent.mkdir(parents=True)
        paths.config.write_text("{not json", encoding="utf-8")
        # The CLI passes an explicit setup, which used to hide file warnings.
        suite = self.suite()
        report = suite.run_once(learn=False)
        warnings = [
            check for check in report.checks if check.name == "training-config-warning"
        ]
        self.assertTrue(warnings)
        self.assertFalse(warnings[0].ok)
        self.assertIn("could not read training config", warnings[0].detail)
        self.assertTrue(suite.status()["config_warnings"])
        self.assertEqual(report.config_warnings, suite.status()["config_warnings"])
        payload = report.as_dict()
        self.assertTrue(payload["config_warnings"])
        saved = json.loads(
            (suite.paths.runs / (report.id + ".json")).read_text(encoding="utf-8")
        )
        self.assertEqual(saved["config_warnings"], payload["config_warnings"])

    def test_nul_byte_path_is_reported_instead_of_crashing(self):
        training = TrainingConfig(
            software_paths=("bad\x00path",),
            hardware=False,
            run_tests=False,
            model_summary=False,
        )
        report = self.suite(training=training).run_once(learn=False)
        self.assertTrue(report.software.targets)
        self.assertIn("NUL", report.software.targets[0].error)
        self.assertTrue(
            any(
                check.name.startswith("software-target") and not check.ok
                for check in report.checks
            )
        )

    def test_failed_report_replace_keeps_the_existing_report_and_index(self):
        suite = self.suite()
        report = suite.run_once(learn=False)
        path = suite.paths.runs / (report.id + ".json")
        report_before = path.read_bytes()
        history_before = suite.paths.history.read_bytes()
        with mock.patch(
            "offgrid.private.os.replace", side_effect=OSError("simulated disk failure")
        ):
            with self.assertRaises(OSError):
                suite.save_report(report)
        self.assertEqual(path.read_bytes(), report_before)
        self.assertEqual(suite.paths.history.read_bytes(), history_before)
        self.assertEqual(list(path.parent.glob(path.name + ".*.tmp")), [])

    def test_failed_history_replace_keeps_the_previous_index(self):
        suite = self.suite()
        suite.run_once(learn=False)
        before = suite.paths.history.read_bytes()
        with mock.patch(
            "offgrid.private.os.replace", side_effect=OSError("simulated disk failure")
        ):
            with self.assertRaises(OSError):
                suite._write_history([{"id": "replacement"}])
        self.assertEqual(suite.paths.history.read_bytes(), before)
        self.assertEqual(
            list(suite.paths.history.parent.glob(suite.paths.history.name + ".*.tmp")),
            [],
        )

    def test_reports_are_pruned_and_history_uses_the_index(self):
        training = TrainingConfig(
            software_paths=(".",),
            hardware=False,
            run_tests=False,
            model_summary=False,
            keep_reports=2,
        )
        suite = self.suite(training=training)
        reports = [suite.run_once(learn=False) for _ in range(4)]
        ids = [report.id for report in reports]
        self.assertEqual(
            [report.pruned_reports for report in reports], [0, 0, 1, 1]
        )
        state = self.root / ".offgrid" / "training"
        files = {path.stem for path in (state / "runs").glob("*.json")}
        self.assertEqual(files, set(ids[-2:]))
        saved = json.loads(
            (state / "runs" / (reports[-1].id + ".json")).read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(saved["pruned_reports"], 1)
        rows = suite.history(limit=10)
        self.assertEqual([row["id"] for row in rows], list(reversed(ids[-2:])))
        index = json.loads((state / "history.json").read_text(encoding="utf-8"))
        self.assertEqual(
            [row["id"] for row in index["reports"]], list(reversed(ids[-2:]))
        )

    def test_history_reconciles_deleted_and_external_reports(self):
        suite = self.suite()
        removed = suite.run_once(learn=False)
        kept = suite.run_once(learn=False)
        (suite.paths.runs / (removed.id + ".json")).unlink()

        rows = suite.history(limit=10)
        self.assertEqual([row["id"] for row in rows], [kept.id])
        index = json.loads(suite.paths.history.read_text(encoding="utf-8"))
        self.assertEqual([row["id"] for row in index["reports"]], [kept.id])
        self.assertEqual(suite.status()["last_report"]["id"], kept.id)

        external = {
            "id": "external-run",
            "timestamp": float(kept.timestamp) + 3600,
            "healthy": True,
            "checks": [],
            "lessons": [],
            "software": {"files": 3, "tests": None},
        }
        (suite.paths.runs / "external-run.json").write_text(
            json.dumps(external), encoding="utf-8"
        )
        rows = suite.history(limit=10)
        self.assertEqual([row["id"] for row in rows], ["external-run", kept.id])
        self.assertEqual(suite.status()["last_report"]["id"], "external-run")
        index = json.loads(suite.paths.history.read_text(encoding="utf-8"))
        self.assertEqual(
            [row["id"] for row in index["reports"]],
            ["external-run", kept.id],
        )

    def test_history_tolerates_malformed_external_report_fields(self):
        suite = self.suite()
        suite.paths.runs.mkdir(parents=True)
        (suite.paths.runs / "bad-fields.json").write_text(
            json.dumps(
                {
                    "id": 123,
                    "timestamp": "not-a-number",
                    "healthy": True,
                    "checks": "not-a-list",
                    "lessons": 7,
                    "software": ["not", "a", "dict"],
                }
            ),
            encoding="utf-8",
        )
        rows = suite.history(limit=5)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["id"], "bad-fields")
        self.assertEqual(row["timestamp"], 0.0)
        self.assertEqual(row["lessons"], 0)
        self.assertEqual(row["software_files"], 0)
        self.assertIsNone(row["test_ok"])
        status = suite.status()
        self.assertEqual(status["last_report"]["id"], "bad-fields")
        self.assertEqual(status["last_report"]["failed"], [])

    def test_oversized_report_is_skipped_when_history_is_rebuilt(self):
        suite = self.suite()
        report = suite.run_once(learn=False)
        suite.paths.history.unlink()
        oversized = suite.paths.runs / "oversized-report.json"
        oversized.write_bytes(b"{" + b" " * REPORT_MAX_BYTES + b"}")
        rows = suite.history(limit=10)
        self.assertEqual([row["id"] for row in rows], [report.id])

    def test_oversized_external_report_is_skipped_during_history_reconcile(self):
        suite = self.suite()
        report = suite.run_once(learn=False)
        oversized = suite.paths.runs / "zz-oversized-report.json"
        oversized.write_bytes(b"{" + b" " * REPORT_MAX_BYTES + b"}")
        rows = suite.history(limit=10)
        self.assertEqual([row["id"] for row in rows], [report.id])
        index = json.loads(suite.paths.history.read_text(encoding="utf-8"))
        self.assertEqual([row["id"] for row in index["reports"]], [report.id])

    def test_last_report_refuses_an_oversized_report(self):
        suite = self.suite()
        report = suite.run_once(learn=False)
        oversized = suite.paths.runs / "zz-oversized-report.json"
        oversized.write_bytes(b"{" + b" " * REPORT_MAX_BYTES + b"}")
        index = json.loads(suite.paths.history.read_text(encoding="utf-8"))
        index["reports"].insert(
            0,
            {
                "id": "zz-oversized-report",
                "timestamp": report.timestamp + 1,
                "healthy": True,
                "failed": [],
                "lessons": 0,
                "software_files": 0,
                "test_ok": None,
            },
        )
        suite.paths.history.write_text(json.dumps(index), encoding="utf-8")
        self.assertIsNone(suite.last_report())

    def test_history_skips_symlinked_report_entries(self):
        suite = self.suite()
        suite.paths.runs.mkdir(parents=True)
        target = self.root / "external-report.json"
        target.write_text(
            json.dumps(
                {
                    "id": "linked",
                    "timestamp": time.time(),
                    "healthy": True,
                    "checks": [],
                    "lessons": [],
                    "software": {"files": 1, "tests": None},
                }
            ),
            encoding="utf-8",
        )
        link = suite.paths.runs / "linked.json"
        try:
            link.symlink_to(target, target_is_directory=False)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlinks unavailable: {exc}")
        self.assertEqual(suite.history(limit=5), [])
        self.assertIsNone(suite.status()["last_report"])

    def test_stale_index_row_cannot_hide_an_existing_report(self):
        suite = self.suite()
        report = suite.run_once(learn=False)
        ghost = {
            "id": "ghost-run",
            "timestamp": float(report.timestamp) + 9999,
            "healthy": True,
            "failed": [],
            "lessons": 0,
            "software_files": 0,
            "test_ok": None,
        }
        suite.paths.history.write_text(
            json.dumps({"version": 1, "reports": [ghost]}), encoding="utf-8"
        )
        self.assertEqual(suite.status()["last_report"]["id"], report.id)
        rows = suite.history(limit=5)
        self.assertEqual([row["id"] for row in rows], [report.id])
        index = json.loads(suite.paths.history.read_text(encoding="utf-8"))
        self.assertEqual([row["id"] for row in index["reports"]], [report.id])

    def test_history_rebuilds_a_missing_or_corrupt_index(self):
        suite = self.suite()
        report = suite.run_once(learn=False)
        suite.paths.history.unlink()
        rows = suite.history(limit=5)
        self.assertEqual(rows[0]["id"], report.id)
        suite.paths.history.write_text("{not json", encoding="utf-8")
        rows = suite.history(limit=5)
        self.assertEqual(rows[0]["id"], report.id)
        self.assertTrue(suite.paths.history.is_file())

    def test_oversized_history_index_is_ignored_and_rebuilt(self):
        suite = self.suite()
        report = suite.run_once(learn=False)
        stale_row = {
            "id": report.id,
            "timestamp": 9999999999.0,
            "healthy": False,
            "failed": [],
            "lessons": 0,
            "software_files": 0,
            "test_ok": None,
        }
        suite.paths.history.write_text(
            json.dumps(
                {
                    "version": 1,
                    "reports": [stale_row],
                    "padding": "x" * HISTORY_MAX_BYTES,
                }
            ),
            encoding="utf-8",
        )
        rows = suite.history(limit=5)
        self.assertEqual([row["id"] for row in rows], [report.id])
        self.assertAlmostEqual(rows[0]["timestamp"], report.timestamp)
        self.assertLessEqual(
            suite.paths.history.stat().st_size, HISTORY_MAX_BYTES
        )

    def test_comparison_separates_required_failures_from_optional_warnings(self):
        def check(name, ok, required=True, category="training"):
            return {
                "name": name,
                "category": category,
                "ok": ok,
                "required": required,
                "detail": name + " detail",
            }

        previous = {
            "id": "previous-run",
            "timestamp": 1.0,
            "checks": [
                check("required-a", False),
                check("warning-stays", False, required=False, category="hardware"),
                check("warning-fixed", False, required=False),
            ],
        }
        current = {
            "id": "current-run",
            "timestamp": 2.0,
            "checks": [
                check("required-a", False),
                check("required-b", False, category="software"),
                check("warning-stays", False, required=False, category="hardware"),
                check("warning-new", False, required=False),
            ],
        }

        comparison = compare_training_reports(previous, current)

        self.assertEqual(
            [item["name"] for item in comparison["new_failures"]],
            ["required-b"],
        )
        self.assertEqual(comparison["fixed_failures"], [])
        self.assertEqual(
            [item["name"] for item in comparison["new_warnings"]],
            ["warning-new"],
        )
        self.assertEqual(
            [item["name"] for item in comparison["fixed_warnings"]],
            ["warning-fixed"],
        )
        self.assertEqual(comparison["failures"], {
            "previous": 1,
            "current": 2,
            "delta": 1,
            "new": 1,
            "fixed": 0,
        })
        self.assertEqual(comparison["warnings"], {
            "previous": 2,
            "current": 2,
            "delta": 0,
            "new": 1,
            "fixed": 1,
        })
        self.assertTrue(
            all(item["required"] is True for item in comparison["new_failures"])
        )
        self.assertTrue(
            all(item["required"] is False for item in comparison["new_warnings"])
        )

    def test_comparison_keeps_same_named_optional_warnings_distinct(self):
        def warning(detail):
            return {
                "name": "training-config-warning",
                "category": "training",
                "ok": False,
                "required": False,
                "detail": detail,
            }

        previous = {
            "id": "previous-run",
            "checks": [warning("first warning"), warning("second warning")],
        }
        current = {
            "id": "current-run",
            "checks": [warning("second warning"), warning("third warning")],
        }

        comparison = compare_training_reports(previous, current)

        self.assertEqual(
            [item["detail"] for item in comparison["new_warnings"]],
            ["third warning"],
        )
        self.assertEqual(
            [item["detail"] for item in comparison["fixed_warnings"]],
            ["first warning"],
        )
        self.assertEqual(comparison["warnings"]["previous"], 2)
        self.assertEqual(comparison["warnings"]["current"], 2)
        self.assertEqual(comparison["warnings"]["new"], 1)
        self.assertEqual(comparison["warnings"]["fixed"], 1)

    def test_comparison_keeps_required_identity_stable_when_detail_changes(self):
        previous = {
            "id": "previous-run",
            "checks": [
                {
                    "name": "python-syntax",
                    "category": "software",
                    "ok": False,
                    "required": True,
                    "detail": "one syntax error",
                }
            ],
        }
        current = {
            "id": "current-run",
            "checks": [
                {
                    "name": "python-syntax",
                    "category": "software",
                    "ok": False,
                    "required": True,
                    "detail": "two syntax errors",
                }
            ],
        }

        comparison = compare_training_reports(previous, current)

        self.assertEqual(comparison["new_failures"], [])
        self.assertEqual(comparison["fixed_failures"], [])
        self.assertEqual(comparison["failures"]["delta"], 0)

    def test_comparison_distinguishes_unrun_tests_from_missing_duration(self):
        def report(ident, ran=True, duration=None):
            return {
                "id": ident,
                "software": {
                    "tests": {"ran": ran, "duration": duration}
                },
            }

        comparison = compare_training_reports(
            report("previous", ran=False, duration=0.0),
            report("current", ran=True, duration=1.25),
        )
        duration = comparison["test_duration"]
        self.assertFalse(duration["previous_ran"])
        self.assertTrue(duration["current_ran"])
        self.assertIsNone(duration["previous"])
        self.assertEqual(duration["current"], 1.25)
        self.assertIsNone(duration["delta"])

        comparison = compare_training_reports(
            report("previous", ran=True, duration=None),
            report("current", ran=True, duration=1.25),
        )
        duration = comparison["test_duration"]
        self.assertTrue(duration["previous_ran"])
        self.assertIsNone(duration["previous"])
        self.assertEqual(duration["current"], 1.25)

        comparison = compare_training_reports(
            report("previous", ran=True, duration=2.0),
            report("current", ran=True, duration=None),
        )
        duration = comparison["test_duration"]
        self.assertTrue(duration["current_ran"])
        self.assertEqual(duration["previous"], 2.0)
        self.assertIsNone(duration["current"])

        comparison = compare_training_reports(
            report("previous", ran=True, duration=2.0),
            report("current", ran=False, duration=0.0),
        )
        duration = comparison["test_duration"]
        self.assertFalse(duration["current_ran"])
        self.assertEqual(duration["previous"], 2.0)
        self.assertIsNone(duration["current"])

    def test_comparison_sorts_syntax_changes_by_location(self):
        previous = {
            "id": "previous-run",
            "software": {
                "syntax_errors": [
                    {"path": "z.py", "line": 2, "message": "old"},
                    {"path": "a.py", "line": 1, "message": "fixed"},
                ]
            },
        }
        current = {
            "id": "current-run",
            "software": {
                "syntax_errors": [
                    {"path": "b.py", "line": 3, "message": "new"},
                    {"path": "a.py", "line": 4, "message": "other"},
                ]
            },
        }

        comparison = compare_training_reports(previous, current)

        self.assertEqual(
            [item["path"] for item in comparison["syntax_errors"]["new"]],
            ["a.py", "b.py"],
        )
        self.assertEqual(
            [item["path"] for item in comparison["syntax_errors"]["fixed"]],
            ["a.py", "z.py"],
        )

    def test_second_run_compares_new_and_fixed_failures_syntax_and_files(self):
        suite = self.suite()
        first = suite.run_once(learn=False)
        self.assertFalse(first.comparison["available"])
        self.assertEqual(first.comparison["new_failures"], [])

        (self.root / "broken.py").write_text(
            "def broken(:\n    pass\n", encoding="utf-8"
        )
        second = suite.run_once(learn=False)
        comparison = second.comparison
        self.assertTrue(comparison["available"])
        self.assertEqual(comparison["previous_id"], first.id)
        self.assertEqual(comparison["failures"]["delta"], 1)
        self.assertEqual(
            [item["name"] for item in comparison["new_failures"]],
            ["python-syntax"],
        )
        self.assertEqual(
            [item["kind"] for item in comparison["alerts"]],
            ["new_failure"],
        )
        self.assertEqual(comparison["files"]["delta"], 1)
        self.assertEqual(comparison["syntax_errors"]["delta"], 1)
        self.assertEqual(
            comparison["syntax_errors"]["new"][0]["path"], "broken.py"
        )
        saved = json.loads(
            (suite.paths.runs / (second.id + ".json")).read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(
            saved["comparison"]["new_failures"][0]["name"],
            "python-syntax",
        )
        self.assertEqual(
            saved["comparison"]["alerts"][0]["kind"], "new_failure"
        )

        (self.root / "broken.py").write_text(
            "def fixed():\n    return 1\n", encoding="utf-8"
        )
        third = suite.run_once(learn=False)
        self.assertEqual(
            [item["name"] for item in third.comparison["fixed_failures"]],
            ["python-syntax"],
        )
        self.assertEqual(third.comparison["failures"]["delta"], -1)
        self.assertEqual(third.comparison["syntax_errors"]["delta"], -1)
        self.assertEqual(
            third.comparison["syntax_errors"]["fixed"][0]["path"],
            "broken.py",
        )

    def test_test_duration_is_saved_and_compared(self):
        command = self._python_command("import time; time.sleep(0.1)")
        training = TrainingConfig(
            software_paths=(".",),
            hardware=False,
            run_tests=True,
            test_command=command,
            model_summary=False,
        )
        suite = self.suite(training=training)
        first = suite.run_once(learn=False)
        self.assertTrue(first.software.tests.ok)
        self.assertGreater(first.software.tests.duration, 0.0)
        saved = json.loads(
            (suite.paths.runs / (first.id + ".json")).read_text(
                encoding="utf-8"
            )
        )
        self.assertGreater(saved["software"]["tests"]["duration"], 0.0)

        second = suite.run_once(learn=False)
        duration = second.comparison["test_duration"]
        self.assertIsNotNone(duration["previous"])
        self.assertIsNotNone(duration["current"])
        self.assertIsNotNone(duration["delta"])

    def test_test_output_is_capped_while_streaming(self):
        command = self._python_command("print('x' * 50000)")
        training = TrainingConfig(
            software_paths=(".",),
            hardware=False,
            run_tests=True,
            test_command=command,
            model_summary=False,
        )
        report = self.suite(training=training).run_once(learn=False)
        test = report.software.tests
        self.assertTrue(test.ran)
        self.assertTrue(test.ok)
        self.assertLessEqual(len(test.output), MAX_TEST_OUTPUT + 200)
        self.assertIn("characters trimmed", test.output)

    def test_test_timeout_is_configurable_and_streams_output(self):
        command = self._python_command(
            "import sys, time; print('started', flush=True); time.sleep(10)"
        )
        training = TrainingConfig(
            software_paths=(".",),
            hardware=False,
            run_tests=True,
            test_command=command,
            test_timeout=1,
            model_summary=False,
        )
        started = time.monotonic()
        report = self.suite(training=training).run_once(learn=False)
        elapsed = time.monotonic() - started
        test = report.software.tests
        self.assertTrue(test.ran)
        self.assertFalse(test.ok)
        self.assertEqual(test.exit_code, 124)
        self.assertIn("timed out after 1 second", test.reason)
        self.assertIn("started", test.output)
        self.assertGreaterEqual(test.duration, 1.0)
        self.assertLess(elapsed, 8)


class TrainingCommandPolicyTests(unittest.TestCase):
    """A saved training setup must never bypass the shell policy."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "app.py").write_text("value = 1\n", encoding="utf-8")
        self.marker = self.root / "ran.txt"
        self.command = TrainingSuiteTests._python_command(
            "import pathlib; pathlib.Path('ran.txt').write_text('ran')"
        )

    def tearDown(self):
        self.tmp.cleanup()

    def save(self, **overrides):
        config = Config(memory=False, color=False, verbose=0)
        paths = training_paths(self.root, config)
        values = {
            "software_paths": (".",),
            "hardware": False,
            "run_tests": True,
            "test_command": self.command,
            "model_summary": False,
        }
        values.update(overrides)
        save_training_config(paths.config, TrainingConfig(**values))
        return paths

    def run_saved(self, *, approve=None, **config_overrides):
        """Load the saved setup from disk, as a real training cycle does."""
        config = Config(memory=False, color=False, verbose=0, **config_overrides)
        suite = TrainingSuite(Workspace(str(self.root)), config, approve=approve)
        return suite.run_once(learn=False)

    def assert_blocked(self, report, needle):
        self.assertFalse(report.software.tests.ran)
        self.assertIn(needle, report.software.tests.reason)
        self.assertFalse(self.marker.exists())
        check = next(item for item in report.checks if item.name == "software-tests")
        self.assertFalse(check.ok)
        self.assertIn(needle, check.detail)

    def test_ask_policy_blocks_a_saved_command_without_a_terminal(self):
        self.save()
        report = self.run_saved(command_policy="ask")
        self.assert_blocked(report, "approval")

    def test_ask_policy_runs_after_approval(self):
        self.save()
        approved = []
        report = self.run_saved(
            command_policy="ask", approve=lambda command: approved.append(command) or True
        )
        self.assertEqual(len(approved), 1)
        self.assertTrue(report.software.tests.ran)
        self.assertTrue(report.software.tests.ok)
        self.assertTrue(self.marker.exists())

    def test_ask_policy_respects_a_declined_command(self):
        self.save()
        approved = []
        report = self.run_saved(
            command_policy="ask", approve=lambda command: approved.append(command) or False
        )
        self.assertEqual(len(approved), 1)
        self.assert_blocked(report, "declined")

    def test_deny_policy_blocks_a_saved_command(self):
        self.save()
        report = self.run_saved(command_policy="deny")
        self.assert_blocked(report, "disabled")

    def test_offline_refuses_a_network_command(self):
        self.save(test_command="curl https://example.com")
        report = self.run_saved(network="deny", command_policy="auto")
        self.assertFalse(report.software.tests.ran)
        self.assertIn("offline", report.software.tests.reason.lower())

    def test_forbidden_command_is_refused_even_in_auto_mode(self):
        self.save(test_command="shutdown -h now")
        report = self.run_saved(command_policy="auto")
        self.assertFalse(report.software.tests.ran)
        self.assertIn("never allowed", report.software.tests.reason)

    def test_destructive_command_needs_approval(self):
        self.save(test_command="rm -rf build")
        declined = self.run_saved(
            command_policy="auto", approve=lambda command: False
        )
        self.assertFalse(declined.software.tests.ran)
        self.assertIn("declined", declined.software.tests.reason)
        unattended = self.run_saved(command_policy="auto")
        self.assertFalse(unattended.software.tests.ran)
        self.assertIn("nobody is at the terminal", unattended.software.tests.reason)


if __name__ == "__main__":
    unittest.main()
