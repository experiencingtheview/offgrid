"""Failure paths for the portable reproducibility gate."""

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "reproducible_portable.py"
TESTS_WORKFLOW = ROOT / ".github" / "workflows" / "tests.yml"


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "reproducible_portable", SCRIPT
    )
    if spec is None or spec.loader is None:
        raise AssertionError(f"could not load {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class CommitEpochTests(unittest.TestCase):
    def setUp(self):
        self.script = _load_script()

    def test_the_epoch_comes_from_the_commit_timestamp(self):
        completed = subprocess.CompletedProcess(
            [], 0, stdout="1700000000\n", stderr=""
        )
        with patch.object(
            self.script.subprocess, "run", return_value=completed
        ) as run:
            self.assertEqual(
                self.script.commit_epoch(Path("/repo"), "v0.1.0"),
                1700000000,
            )
        self.assertEqual(
            run.call_args.args[0],
            [
                "git",
                "-C",
                str(Path("/repo").resolve()),
                "show",
                "-s",
                "--format=%ct",
                "v0.1.0",
            ],
        )

    def test_a_git_failure_is_not_treated_as_an_epoch(self):
        completed = subprocess.CompletedProcess(
            [], 128, stdout="", stderr="not a git repository"
        )
        with patch.object(self.script.subprocess, "run", return_value=completed):
            with self.assertRaisesRegex(
                self.script.ReproError, "could not read commit timestamp"
            ):
                self.script.commit_epoch(Path("/repo"))

    def test_non_numeric_git_output_is_rejected(self):
        completed = subprocess.CompletedProcess(
            [], 0, stdout="not-a-timestamp\n", stderr=""
        )
        with patch.object(self.script.subprocess, "run", return_value=completed):
            with self.assertRaisesRegex(
                self.script.ReproError, "invalid commit timestamp"
            ):
                self.script.commit_epoch(Path("/repo"))

    def test_print_epoch_is_shell_environment_ready(self):
        with patch.object(self.script, "commit_epoch", return_value=1700000000):
            output = StringIO()
            with redirect_stdout(output):
                code = self.script.main(["--print-epoch", "--repo", "."])
        self.assertEqual(code, 0)
        self.assertEqual(output.getvalue(), "SOURCE_DATE_EPOCH=1700000000\n")


class CiWorkflowTests(unittest.TestCase):
    def test_the_package_job_runs_the_double_build_gate(self):
        workflow = TESTS_WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("scripts/reproducible_portable.py --repo .", workflow)


class ReproducibilityCheckTests(unittest.TestCase):
    def setUp(self):
        self.script = _load_script()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def _builder(self, calls, *, zip_payloads=None, pyz_payloads=None):
        zip_payloads = zip_payloads or [b"zip", b"zip"]
        pyz_payloads = pyz_payloads or [b"pyz", b"pyz"]

        def build(repo, destination, epoch, workspace):
            index = len(calls)
            calls.append((destination, epoch, workspace))
            destination.write_bytes(zip_payloads[index])
            pyz = destination.with_suffix(".pyz")
            pyz.write_bytes(pyz_payloads[index])
            return destination, pyz

        return build

    def _check(self, builder, **kwargs):
        with patch.object(self.script, "commit_epoch", return_value=1700000000):
            return self.script.check_reproducible(
                ROOT,
                builder=builder,
                **kwargs,
            )

    def test_two_identical_builds_pass(self):
        calls = []
        result = self._check(self._builder(calls))
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(result.epoch, 1700000000)
        self.assertEqual(len(calls), 2)
        self.assertEqual({call[1] for call in calls}, {1700000000})
        self.assertNotEqual(calls[0][2], calls[1][2])
        self.assertEqual(
            result.artifacts["zip"].first,
            result.artifacts["zip"].second,
        )
        self.assertEqual(
            result.artifacts["pyz"].first,
            result.artifacts["pyz"].second,
        )

    def test_different_zip_builds_fail(self):
        calls = []
        result = self._check(
            self._builder(calls, zip_payloads=[b"first", b"second"])
        )
        self.assertFalse(result.ok)
        self.assertTrue(
            any("zip differs between isolated builds" in error for error in result.errors)
        )

    def test_different_pyz_builds_fail(self):
        calls = []
        result = self._check(
            self._builder(calls, pyz_payloads=[b"first", b"second"])
        )
        self.assertFalse(result.ok)
        self.assertTrue(
            any("pyz differs between isolated builds" in error for error in result.errors)
        )

    def test_a_release_artifact_mismatch_fails(self):
        expected_zip = self.root / "release.zip"
        expected_pyz = expected_zip.with_suffix(".pyz")
        expected_zip.write_bytes(b"published zip")
        expected_pyz.write_bytes(b"published pyz")
        calls = []
        result = self._check(
            self._builder(calls),
            expected_zip=expected_zip,
            expected_pyz=expected_pyz,
        )
        self.assertFalse(result.ok)
        self.assertTrue(
            any("zip does not match the expected" in error for error in result.errors)
        )
        self.assertTrue(
            any("pyz does not match the expected" in error for error in result.errors)
        )

    def test_a_matching_release_artifact_passes(self):
        expected_zip = self.root / "release.zip"
        expected_pyz = expected_zip.with_suffix(".pyz")
        expected_zip.write_bytes(b"zip")
        expected_pyz.write_bytes(b"pyz")
        calls = []
        result = self._check(
            self._builder(calls),
            expected_zip=expected_zip,
        )
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(result.artifacts["zip"].expected, result.artifacts["zip"].first)
        self.assertEqual(result.artifacts["pyz"].expected, result.artifacts["pyz"].first)

    def test_a_build_failure_is_not_reported_as_reproducible(self):
        def failing_build(repo, destination, epoch, workspace):
            raise self.script.ReproError("build exploded")

        with self.assertRaisesRegex(self.script.ReproError, "build exploded"):
            self._check(failing_build)

    def test_mismatch_exits_nonzero(self):
        result = self.script.ReproResult(
            epoch=1700000000,
            artifacts={
                "zip": self.script.ArtifactHashes("zip", "a", "b"),
                "pyz": self.script.ArtifactHashes("pyz", "c", "c"),
            },
            errors=("zip differs between isolated builds",),
        )
        with patch.object(self.script, "check_reproducible", return_value=result):
            output = StringIO()
            errors = StringIO()
            with redirect_stdout(output), redirect_stderr(errors):
                code = self.script.main(["--repo", "."])
        self.assertEqual(code, 1)
        self.assertIn("reproducible: no", output.getvalue())
        self.assertIn("zip differs", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
