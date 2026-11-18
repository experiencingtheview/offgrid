"""Tests for the pinned Python runtime digest release gate."""

import importlib.util
import os
import re
import shutil
import sys
import tarfile
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from offgrid import fullbundle, python_tree_digests, runtime_identity
from offgrid.downloads import sha256_file

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "reproducible_python_tree_digests.py"
TABLE = ROOT / "launch" / "python-tree-digests.txt"
RELEASE_WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "reproducible_python_tree_digests", SCRIPT
    )
    if spec is None or spec.loader is None:
        raise AssertionError(f"could not load {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _make_archive(path: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "python"
        binary = source / "bin" / "python3"
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"#!/bin/sh\nexit 0\n")
        binary.chmod(0o755)
        (source / "lib").mkdir()
        (source / "lib" / "os.py").write_text("value = 1\n", encoding="utf-8")
        with tarfile.open(path, "w:gz") as archive:
            archive.add(source, arcname="python")


def _archive_digest(path: Path, temp_root: Path) -> str:
    runtime = temp_root / "python"
    fullbundle.extract(path, temp_root)
    return runtime_identity.tree_digest(runtime).digest


class PinTests(unittest.TestCase):
    def setUp(self):
        self.script = _load_script()

    def test_every_pinned_archive_is_in_the_shipped_table(self):
        pins = self.script.read_pins(ROOT)
        shipped = self.script.parse_table(TABLE.read_text(encoding="utf-8"))
        self.assertEqual(tuple(pins), self.script.PLATFORM_ORDER)
        self.assertEqual(set(pins), set(shipped))
        for pin in pins.values():
            self.assertRegex(pin.sha256, r"^[0-9a-f]{64}$")
            self.assertRegex(
                pin.url,
                r"^https://github\.com/astral-sh/python-build-standalone/"
                r"releases/download/[0-9]+/cpython-[^/]+-install_only\.tar\.gz$",
            )

    def test_different_release_pins_are_rejected(self):
        shell = (ROOT / "launch" / "bootstrap.sh").read_text(encoding="utf-8")
        powershell = (ROOT / "launch" / "bootstrap.ps1").read_text(encoding="utf-8")
        release = re.search(r"releases/download/([0-9]+)/", powershell)
        self.assertIsNotNone(release)
        changed = powershell.replace(release.group(1), "99999999")
        self.assertNotEqual(changed, powershell)
        with self.assertRaisesRegex(self.script.ReproError, "different Python releases"):
            self.script.pins_from_sources(shell, changed)


class TableTests(unittest.TestCase):
    def setUp(self):
        self.script = _load_script()

    def test_stale_and_incomplete_entries_are_reported(self):
        expected = {key: "a" * 64 for key in self.script.PLATFORM_ORDER}
        shipped = dict(expected)
        shipped["linux-x64"] = "b" * 64
        del shipped["windows-arm64"]
        errors = self.script.compare_table(expected, shipped)
        self.assertTrue(any("stale linux-x64" in error for error in errors))
        self.assertTrue(any("missing entries: windows-arm64" in error for error in errors))

    def test_extra_and_malformed_entries_are_rejected(self):
        expected = {key: "a" * 64 for key in self.script.PLATFORM_ORDER}
        shipped = dict(expected)
        shipped["freebsd-x64"] = "b" * 64
        errors = self.script.compare_table(expected, shipped)
        self.assertTrue(any("unexpected entries: freebsd-x64" in error for error in errors))
        with self.assertRaisesRegex(self.script.ReproError, "malformed"):
            self.script.parse_table("linux-x64 not-a-digest extra\n")
        with self.assertRaisesRegex(self.script.ReproError, "duplicate"):
            self.script.parse_table("linux-x64 " + "a" * 64 + "\n" + "linux-x64 " + "b" * 64 + "\n")

    def test_render_keeps_the_header_and_platform_order(self):
        digests = {key: "a" * 64 for key in self.script.PLATFORM_ORDER}
        rendered = self.script.render_table(
            digests, "# a custom header\n\nlinux-x64 " + "b" * 64 + "\n"
        )
        self.assertIn("# a custom header", rendered)
        self.assertEqual(
            [line.split()[0] for line in rendered.splitlines() if line and not line.startswith("#")],
            list(self.script.PLATFORM_ORDER),
        )


@unittest.skipUnless(
    os.name == "posix",
    "the pinned digest gate preserves POSIX tar executable bits",
)
class ComputationTests(unittest.TestCase):
    def setUp(self):
        self.script = _load_script()
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        self.archive = self.root / "python.tar.gz"
        _make_archive(self.archive)
        self.digest = _archive_digest(self.archive, self.root / "expected")

    def _pins(self):
        return {
            key: self.script.PinnedArchive(key, f"https://example.invalid/{key}", "a" * 64)
            for key in self.script.PLATFORM_ORDER
        }

    def _local_pins(self):
        digest = sha256_file(self.archive)
        return {
            key: self.script.PinnedArchive(
                key, f"https://example.invalid/{key}", digest
            )
            for key in self.script.PLATFORM_ORDER
        }

    def test_offline_mode_uses_only_local_archives(self):
        cache = self.root / "offline-cache"
        cache.mkdir()
        for key in self.script.PLATFORM_ORDER:
            shutil.copy2(self.archive, cache / f"{key}.tar.gz")
        digests = self.script.compute_digests(
            self._local_pins(), archive_dir=cache, offline=True
        )
        self.assertTrue(all(value == self.digest for value in digests.values()))
        (cache / "linux-x64.tar.gz").unlink()
        with self.assertRaisesRegex(self.script.ReproError, "missing local archive"):
            self.script.compute_digests(
                self._local_pins(), archive_dir=cache, offline=True
            )

    def test_computes_every_platform_from_the_pinned_archive(self):
        cache = self.root / "cache"
        cache.mkdir()

        def fetch(url, destination, **kwargs):
            shutil.copy2(self.archive, destination)
            return destination

        digests = self.script.compute_digests(
            self._pins(), archive_dir=cache, downloader=fetch
        )
        self.assertEqual(set(digests), set(self.script.PLATFORM_ORDER))
        self.assertTrue(all(value == self.digest for value in digests.values()))

    def test_main_fails_for_a_stale_table(self):
        expected = {key: "a" * 64 for key in self.script.PLATFORM_ORDER}
        table = self.root / "python-tree-digests.txt"
        table.write_text(
            "\n".join(
                f"{key} {'b' * 64 if key == 'linux-x64' else value}"
                for key, value in expected.items()
            )
            + "\n",
            encoding="utf-8",
        )
        errors = StringIO()
        with patch.object(
            python_tree_digests, "read_pins", return_value={}
        ), patch.object(
            python_tree_digests, "compute_digests", return_value=expected
        ), redirect_stderr(errors):
            code = self.script.main(
                ["--repo", str(ROOT), "--table", str(table)]
            )
        self.assertEqual(code, 1)
        self.assertIn("stale linux-x64", errors.getvalue())


class ReleaseWorkflowTests(unittest.TestCase):
    def test_the_release_runs_the_digest_gate_before_publishing(self):
        workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")
        command = "scripts/reproducible_python_tree_digests.py --repo ."
        self.assertIn(command, workflow)
        self.assertLess(workflow.index(command), workflow.index("offgrid.cli distribute"))


if __name__ == "__main__":
    unittest.main()
