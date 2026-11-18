"""Tests for the pinned, deterministically repacked wheel path."""

import importlib.util
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "reproducible_wheel.py"
REQUIREMENTS = ROOT / "requirements" / "build.txt"
TESTS_WORKFLOW = ROOT / ".github" / "workflows" / "tests.yml"


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "reproducible_wheel", SCRIPT
    )
    if spec is None or spec.loader is None:
        raise AssertionError(f"could not load {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _make_wheel(path, payload=b"same", record=b"offgrid/__init__.py,,\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        entries = [
            (
                "offgrid-0.1.0.dist-info/RECORD",
                record,
                (2024, 3, 4, 5, 6, 7),
                0o100664,
            ),
            ("offgrid/__init__.py", payload, (2024, 3, 4, 5, 6, 8), 0o100600),
            (
                "offgrid-0.1.0.dist-info/METADATA",
                b"Metadata-Version: 2.1\nName: offgrid\n",
                (2024, 3, 4, 5, 6, 9),
                0o100644,
            ),
        ]
        for name, data, date_time, mode in entries:
            info = zipfile.ZipInfo(name, date_time=date_time)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = mode << 16
            archive.writestr(info, data)
    return path


class PinnedToolTests(unittest.TestCase):
    def setUp(self):
        self.script = _load_script()

    def test_build_tools_are_exactly_pinned(self):
        pins = self.script.load_pinned_tools(ROOT)
        self.assertEqual(
            pins,
            {
                "build": "1.4.4",
                "setuptools": "80.9.0",
                "wheel": "0.48.0",
            },
        )
        self.assertEqual(REQUIREMENTS.read_text(encoding="utf-8").strip().splitlines()[-3:], [
            "build==1.4.4",
            "setuptools==80.9.0",
            "wheel==0.48.0",
        ])

    def test_a_range_is_not_a_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "requirements").mkdir()
            (repo / "requirements" / "build.txt").write_text(
                "build>=1.4\n", encoding="utf-8"
            )
            with self.assertRaisesRegex(self.script.ReproError, "exactly =="):
                self.script.load_pinned_tools(repo)


class RepackTests(unittest.TestCase):
    def setUp(self):
        self.script = _load_script()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def test_repacking_is_byte_identical_and_canonical(self):
        source = _make_wheel(self.root / "source.whl")
        first = self.script.repack_wheel(source, self.root / "first.whl")
        second = self.script.repack_wheel(source, self.root / "second.whl")
        self.assertEqual(first.read_bytes(), second.read_bytes())

        with zipfile.ZipFile(first) as archive:
            infos = archive.infolist()
            names = [info.filename for info in infos]
            self.assertEqual(
                names,
                [
                    "offgrid-0.1.0.dist-info/METADATA",
                    "offgrid/__init__.py",
                    "offgrid-0.1.0.dist-info/RECORD",
                ],
            )
            for info in infos:
                self.assertEqual(info.date_time, (1980, 1, 1, 0, 0, 0))
                self.assertEqual(info.compress_type, zipfile.ZIP_STORED)
                self.assertEqual(
                    (info.external_attr >> 16) & 0o777, 0o644
                )
            self.assertEqual(
                archive.read("offgrid/__init__.py"), b"same"
            )
            self.assertEqual(
                archive.read("offgrid-0.1.0.dist-info/RECORD"),
                b"offgrid/__init__.py,,\n",
            )

    def test_unsafe_members_are_rejected(self):
        source = self.root / "unsafe.whl"
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr("../escape.txt", b"no")
        with self.assertRaisesRegex(self.script.ReproError, "unsafe wheel member"):
            self.script.repack_wheel(source, self.root / "out.whl")


class GateTests(unittest.TestCase):
    def setUp(self):
        self.script = _load_script()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def _builder(self, payloads=(b"same", b"same")):
        calls = []

        def build(repo, destination, epoch, workspace):
            calls.append((Path(destination), epoch, Path(workspace)))
            destination = Path(destination)
            destination.mkdir(parents=True, exist_ok=True)
            raw = _make_wheel(
                destination / "raw.whl",
                payload=payloads[len(calls) - 1],
            )
            return self.script.repack_wheel(
                raw, destination / "offgrid-0.1.0-py3-none-any.whl"
            )

        return build, calls

    def test_two_identical_builds_pass_and_write_the_artifact(self):
        builder, calls = self._builder()
        outdir = self.root / "out"
        with patch.object(self.script, "commit_epoch", return_value=1700000000):
            result = self.script.check_reproducible(
                ROOT,
                builder=builder,
                output_dir=outdir,
                work_root=self.root,
            )
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(len(calls), 2)
        self.assertEqual(result.wheel_name, "offgrid-0.1.0-py3-none-any.whl")
        self.assertEqual(result.first, result.second)
        self.assertTrue((outdir / result.wheel_name).is_file())
        canonical = self.script.repack_wheel(
            _make_wheel(self.root / "copy.whl"),
            self.root / "canonical.whl",
        )
        self.assertEqual(
            (outdir / result.wheel_name).read_bytes(),
            canonical.read_bytes(),
        )

    def test_different_wheel_bytes_fail(self):
        builder, _ = self._builder((b"first", b"second"))
        with patch.object(self.script, "commit_epoch", return_value=1700000000):
            result = self.script.check_reproducible(
                ROOT,
                builder=builder,
                work_root=self.root,
            )
        self.assertFalse(result.ok)
        self.assertTrue(
            any("wheel bytes differ" in error for error in result.errors)
        )

    def test_expected_wheel_mismatch_fails(self):
        expected = self.script.repack_wheel(
            _make_wheel(self.root / "expected-raw.whl", payload=b"published"),
            self.root / "expected.whl",
        )
        builder, _ = self._builder()
        with patch.object(self.script, "commit_epoch", return_value=1700000000):
            result = self.script.check_reproducible(
                ROOT,
                builder=builder,
                expected_wheel=expected,
                work_root=self.root,
            )
        self.assertFalse(result.ok)
        self.assertTrue(
            any("does not match the expected" in error for error in result.errors)
        )

    def test_a_matching_expected_wheel_passes(self):
        expected = self.script.repack_wheel(
            _make_wheel(self.root / "expected-raw.whl"),
            self.root / "expected.whl",
        )
        builder, _ = self._builder()
        with patch.object(self.script, "commit_epoch", return_value=1700000000):
            result = self.script.check_reproducible(
                ROOT,
                builder=builder,
                expected_wheel=expected,
                work_root=self.root,
            )
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(result.first, result.expected)

    def test_mismatch_exits_nonzero(self):
        result = self.script.ReproResult(
            epoch=1700000000,
            wheel_name="offgrid-0.1.0-py3-none-any.whl",
            first="a",
            second="b",
            errors=("wheel bytes differ",),
        )
        with patch.object(self.script, "check_tool_versions", return_value={}), patch.object(
            self.script, "check_reproducible", return_value=result
        ):
            output = StringIO()
            errors = StringIO()
            with redirect_stdout(output), redirect_stderr(errors):
                code = self.script.main(["--repo", ".", "--outdir", str(self.root)])
        self.assertEqual(code, 1)
        self.assertIn("reproducible: no", output.getvalue())
        self.assertIn("wheel bytes differ", errors.getvalue())

    def test_install_requires_an_output_directory(self):
        with patch.object(self.script, "commit_epoch", return_value=1700000000):
            errors = StringIO()
            with redirect_stderr(errors):
                code = self.script.main(["--repo", ".", "--install"])
        self.assertEqual(code, 1)
        self.assertIn("--install requires --outdir", errors.getvalue())


class WorkflowTests(unittest.TestCase):
    def test_the_package_job_uses_pinned_tools_and_the_wheel_gate(self):
        workflow = TESTS_WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("python -m pip install -r requirements/build.txt", workflow)
        self.assertIn(
            "scripts/reproducible_wheel.py --repo . --outdir /tmp/offgrid-dist --install",
            workflow,
        )


if __name__ == "__main__":
    unittest.main()
