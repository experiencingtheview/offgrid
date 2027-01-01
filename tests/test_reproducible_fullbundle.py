"""Tests for the pinned full-bundle fixture and reproducibility gate."""

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from offgrid import fullbundle

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "reproducible_fullbundle.py"
INPUTS = ROOT / "fullbundle-inputs.json"
FIXTURES = ROOT / "tests" / "fixtures" / "fullbundle"
TESTS_WORKFLOW = ROOT / ".github" / "workflows" / "tests.yml"


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "reproducible_fullbundle", SCRIPT
    )
    if spec is None or spec.loader is None:
        raise AssertionError(f"could not load {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class PinnedInputTests(unittest.TestCase):
    def test_manifest_pins_only_small_local_fixture_inputs(self):
        data = json.loads(INPUTS.read_text(encoding="utf-8"))
        self.assertEqual(data["schema"], "offgrid.fullbundle-inputs/1")
        self.assertNotIn("latest", INPUTS.read_text(encoding="utf-8").lower())
        total_size = 0
        for role in ("python", "llama"):
            for platform_name, entry in data[role].items():
                with self.subTest(role=role, platform=platform_name):
                    self.assertNotIn("url", entry)
                    path = ROOT / entry["path"]
                    self.assertTrue(path.is_file(), path)
                    self.assertEqual(entry["sha256"], fullbundle.sha256_file(path))
                    self.assertEqual(entry["size"], path.stat().st_size)
                    total_size += path.stat().st_size
        model = data["models"]["fixture"]
        model_path = ROOT / model["path"]
        self.assertEqual(model["sha256"], fullbundle.sha256_file(model_path))
        self.assertEqual(model["size"], model_path.stat().st_size)
        total_size += model_path.stat().st_size
        self.assertLess(total_size, 4096)

    def test_loader_resolves_fixture_paths_relative_to_the_manifest(self):
        manifest = fullbundle.load_input_manifest(INPUTS)
        entry = manifest["python"]["linux-x64"]
        self.assertEqual(entry["sha256"], fullbundle.sha256_file(entry["path"]))
        self.assertEqual(manifest["models"]["fixture"]["file"], "fixture.gguf")

    def test_a_latest_release_url_is_rejected(self):
        data = json.loads(INPUTS.read_text(encoding="utf-8"))
        entry = dict(data["python"]["linux-x64"])
        entry.pop("path")
        entry["url"] = (
            "https://github.com/astral-sh/python-build-standalone/releases/"
            "latest/download/python.tar.gz"
        )
        data["python"]["linux-x64"] = entry
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp) / "inputs.json"
            manifest.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(fullbundle.FullBundleError, "latest"):
                fullbundle.load_input_manifest(manifest)


class FixtureBuildTests(unittest.TestCase):
    def test_fixture_build_never_resolves_or_downloads_runtime_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "usb"
            output = StringIO()
            with patch.dict(
                os.environ, {"SOURCE_DATE_EPOCH": "1700000000"}, clear=False
            ), patch.object(
                fullbundle, "ensure_free_space"
            ), patch.object(
                fullbundle, "resolve_llama", side_effect=AssertionError("network")
            ), patch.object(
                fullbundle, "resolve_python", side_effect=AssertionError("network")
            ), patch.object(
                fullbundle, "resolve_model", side_effect=AssertionError("network")
            ), patch.object(
                fullbundle, "download", side_effect=AssertionError("network")
            ), patch.object(
                fullbundle,
                "_runtime_health_check",
                side_effect=AssertionError("pinned input health check ran"),
            ):
                with redirect_stdout(output), redirect_stderr(StringIO()):
                    code = fullbundle.main(
                        [
                            "--target",
                            str(target),
                            "--inputs",
                            str(INPUTS),
                            "--model",
                            "fixture",
                        ]
                    )
            self.assertEqual(code, 0, output.getvalue())
            self.assertTrue((target / "models" / "fixture.gguf").is_file())
            os_name, _ = fullbundle.platform_key()
            llama_binary = (
                "llama-server.exe" if os_name == "windows" else "llama-server"
            )
            python_binary = (
                "python.exe" if os_name == "windows" else "bin/python3"
            )
            self.assertTrue((target / "runtime" / "llama" / llama_binary).is_file())
            self.assertTrue(
                (target / "runtime" / "python" / python_binary).is_file()
            )
            manifest = json.loads(
                (target / "install-manifest.json").read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["artifact"]["created"], "2023-11-14T22:13:20Z")
            self.assertEqual(
                manifest["models"][0]["sha256"], _data_model_hash()
            )

    def test_url_pinned_python_still_runs_the_health_check(self):
        os_name, arch = fullbundle.platform_key()
        platform_name = f"{os_name}-{arch}"
        data = json.loads(INPUTS.read_text(encoding="utf-8"))
        for role in ("python", "llama"):
            for entry in data[role].values():
                if "path" in entry:
                    entry["path"] = str(ROOT / entry["path"])
        for entry in data["models"].values():
            if "path" in entry:
                entry["path"] = str(ROOT / entry["path"])
        python_entry = dict(data["python"][platform_name])
        python_entry.pop("path")
        python_entry["url"] = "https://example.invalid/" + python_entry["file"]
        data["python"][platform_name] = python_entry

        real_stage = fullbundle._stage_pinned_input

        def stage(entry, archive):
            if entry.get("path") is None:
                archive.parent.mkdir(parents=True, exist_ok=True)
                archive.write_bytes((FIXTURES / entry["file"]).read_bytes())
                return
            real_stage(entry, archive)

        health_calls = []

        def healthy(runtime_root):
            health_calls.append(runtime_root)
            return True

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            manifest_path = tmp_path / "inputs.json"
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            target = tmp_path / "usb"
            output = StringIO()
            with patch.dict(
                os.environ, {"SOURCE_DATE_EPOCH": "1700000000"}, clear=False
            ), patch.object(
                fullbundle, "ensure_free_space"
            ), patch.object(
                fullbundle, "resolve_llama", side_effect=AssertionError("network")
            ), patch.object(
                fullbundle, "resolve_python", side_effect=AssertionError("network")
            ), patch.object(
                fullbundle, "resolve_model", side_effect=AssertionError("network")
            ), patch.object(
                fullbundle, "download", side_effect=AssertionError("network")
            ), patch.object(
                fullbundle, "_stage_pinned_input", side_effect=stage
            ), patch.object(
                fullbundle, "_runtime_health_check", side_effect=healthy
            ):
                with redirect_stdout(output), redirect_stderr(StringIO()):
                    code = fullbundle.main(
                        [
                            "--target",
                            str(target),
                            "--inputs",
                            str(manifest_path),
                            "--model",
                            "fixture",
                        ]
                    )
        self.assertEqual(code, 0, output.getvalue())
        self.assertEqual(len(health_calls), 1)


def _data_model_hash():
    data = json.loads(INPUTS.read_text(encoding="utf-8"))
    return data["models"]["fixture"]["sha256"]


class GateTests(unittest.TestCase):
    def setUp(self):
        self.script = _load_script()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def _make_bundle(self, root, payload=b"same"):
        root.mkdir(parents=True, exist_ok=True)
        (root / "install-manifest.json").write_text(
            '{"fixture": "manifest"}\n', encoding="utf-8"
        )
        models = root / "models"
        models.mkdir()
        (models / "fixture.gguf").write_bytes(payload)
        llama = root / "runtime" / "llama"
        llama.mkdir(parents=True)
        (llama / "llama-server").write_bytes(b"llama")
        python = root / "runtime" / "python" / "bin"
        python.mkdir(parents=True)
        (python / "python3").write_bytes(b"python")
        return root

    def _builder(self, payloads=(b"same", b"same")):
        calls = []

        def build(repo, destination, epoch, workspace):
            calls.append((Path(destination), epoch, Path(workspace)))
            payload = payloads[len(calls) - 1]
            return self._make_bundle(Path(destination), payload)

        return build, calls

    def test_identical_fixture_bundles_pass(self):
        builder, calls = self._builder()
        with patch.object(self.script, "commit_epoch", return_value=1700000000):
            result = self.script.check_reproducible(
                ROOT,
                inputs=INPUTS,
                builder=builder,
                work_root=self.root,
            )
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(len(calls), 2)
        self.assertNotEqual(calls[0][2], calls[1][2])
        self.assertEqual(result.first_tree, result.second_tree)
        self.assertEqual(result.first_manifest, result.second_manifest)

    def test_a_different_bundle_tree_fails(self):
        builder, _ = self._builder((b"first", b"second"))
        with patch.object(self.script, "commit_epoch", return_value=1700000000):
            result = self.script.check_reproducible(
                ROOT,
                inputs=INPUTS,
                builder=builder,
                work_root=self.root,
            )
        self.assertFalse(result.ok)
        self.assertTrue(
            any("trees differ" in error for error in result.errors)
        )

    def test_a_missing_runtime_is_not_reported_as_complete(self):
        def incomplete(repo, destination, epoch, workspace):
            root = Path(destination)
            root.mkdir(parents=True)
            (root / "install-manifest.json").write_text("{}", encoding="utf-8")
            return root

        with patch.object(self.script, "commit_epoch", return_value=1700000000):
            result = self.script.check_reproducible(
                ROOT,
                inputs=INPUTS,
                builder=incomplete,
                work_root=self.root,
            )
        self.assertFalse(result.ok)
        self.assertTrue(
            any("missing a GGUF model" in error for error in result.errors)
        )
        self.assertTrue(
            any("missing the bundled Python" in error for error in result.errors)
        )

    def test_an_expected_bundle_mismatch_fails(self):
        expected = self.root / "expected"
        self._make_bundle(expected, b"published")
        builder, _ = self._builder()
        with patch.object(self.script, "commit_epoch", return_value=1700000000):
            result = self.script.check_reproducible(
                ROOT,
                inputs=INPUTS,
                builder=builder,
                expected_dir=expected,
                work_root=self.root,
            )
        self.assertFalse(result.ok)
        self.assertTrue(
            any("does not match the expected" in error for error in result.errors)
        )

    def test_a_matching_expected_bundle_passes(self):
        expected = self.root / "expected"
        self._make_bundle(expected)
        builder, _ = self._builder()
        with patch.object(self.script, "commit_epoch", return_value=1700000000):
            result = self.script.check_reproducible(
                ROOT,
                inputs=INPUTS,
                builder=builder,
                expected_dir=expected,
                work_root=self.root,
            )
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(result.first_tree, result.expected_tree)

    def test_the_install_state_is_ignored_by_the_tree_hash(self):
        first = self._make_bundle(self.root / "one")
        second = self._make_bundle(self.root / "two")
        (first / self.script.STATE_NAME).write_text(
            '{"destination": "one", "uuid": "a"}', encoding="utf-8"
        )
        (second / self.script.STATE_NAME).write_text(
            '{"destination": "two", "uuid": "b"}', encoding="utf-8"
        )
        self.assertEqual(
            self.script.tree_sha256(first),
            self.script.tree_sha256(second),
        )

    def test_the_actual_fixture_gate_builds_twice(self):
        result = self.script.check_reproducible(
            ROOT,
            inputs=INPUTS,
            work_root=self.root,
        )
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(result.first_tree, result.second_tree)
        self.assertEqual(result.first_manifest, result.second_manifest)

    def test_the_gate_refuses_a_remote_input_manifest(self):
        data = json.loads(INPUTS.read_text(encoding="utf-8"))
        entry = dict(data["python"]["linux-x64"])
        entry.pop("path")
        entry["url"] = "https://example.invalid/python.tar.gz"
        data["python"]["linux-x64"] = entry
        manifest = self.root / "remote-inputs.json"
        manifest.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(self.script.ReproError, "local fixture"):
            self.script.check_reproducible(ROOT, inputs=manifest)

    def test_mismatch_exits_nonzero(self):
        result = self.script.ReproResult(
            epoch=1700000000,
            first_tree="a",
            second_tree="b",
            first_manifest="c",
            second_manifest="d",
            expected_tree="",
            errors=("trees differ between isolated builds",),
        )
        with patch.object(self.script, "check_reproducible", return_value=result):
            output = StringIO()
            errors = StringIO()
            with redirect_stdout(output), redirect_stderr(errors):
                code = self.script.main(["--repo", ".", "--inputs", str(INPUTS)])
        self.assertEqual(code, 1)
        self.assertIn("reproducible: no", output.getvalue())
        self.assertIn("trees differ", errors.getvalue())


class WorkflowTests(unittest.TestCase):
    def test_the_package_job_runs_the_full_bundle_gate(self):
        workflow = TESTS_WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("scripts/reproducible_fullbundle.py --repo .", workflow)


if __name__ == "__main__":
    unittest.main()
