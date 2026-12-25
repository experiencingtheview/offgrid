"""Tests for the independent, on-demand embedded model runtime."""

import hashlib
import io
import json
import os
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from offgrid import embedded_runtime
from offgrid.embedded_runtime import EmbeddedRuntime, EmbeddedRuntimeError


def _sha(data):
    return hashlib.sha256(data).hexdigest()


class FakeProcess:
    def __init__(self, argv, **kwargs):
        self.argv = list(argv)
        self.kwargs = kwargs
        self.returncode = None
        self.terminated = False
        self.killed = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = 1

    def wait(self, timeout=None):
        return self.returncode

    def kill(self):
        self.killed = True
        self.returncode = -9


class ExitingProcess(FakeProcess):
    def poll(self):
        return 2


class EmbeddedRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "workspace"
        self.app = Path(self.tmp.name) / "app"
        self.root.mkdir()
        self.app.mkdir()
        self.limits = {
            "ram_limit_gb": 4.0,
            "disk_limit_gb": 8.0,
            "cpu_threads": 2,
            "vram_limit_gb": 0.0,
            "model_gb_max": 3.0,
            "allow_gpu": False,
            "on_demand_model": True,
        }

    def profile(self, **overrides):
        limits = dict(self.limits)
        limits.update(overrides)
        return {"completed": True, "limits": limits}

    def make_runtime(self):
        binary = self.app / "runtime" / "llama" / "llama-server"
        binary.parent.mkdir(parents=True, exist_ok=True)
        binary.write_bytes(b"fake runtime")
        if os.name == "posix":
            binary.chmod(0o755)
        return binary

    def make_model(self, filename="Qwen2.5-Coder-0.5B-Instruct-Q4_K_M.gguf", data=b"gguf"):
        path = self.app / "models" / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        manifest_path = self.root / ".offgrid" / "command-center" / "models.json"
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest = {}
        if manifest_path.is_file():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest[filename] = {
            "sha256": _sha(data),
            "size": len(data),
            "key": "",
        }
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        return path

    def runtime(self, **kwargs):
        kwargs.setdefault("profile", self.profile())
        kwargs.setdefault("app_root", self.app)
        return EmbeddedRuntime(self.root, **kwargs)

    def runtime_archive_bytes(self, *, extra=None):
        buffer = io.BytesIO()
        binary_name = "llama-server.exe" if os.name == "nt" else "llama-server"
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr(f"llama-b9000/{binary_name}", b"fake runtime binary")
            archive.writestr("llama-b9000/ggml.dll", b"ggml library")
            archive.writestr("llama-b9000/llama-common.dll", b"common library")
            archive.writestr("llama-b9000/libggml.so", b"shared library")
            archive.writestr("llama-b9000/LICENSE", b"MIT")
            if extra:
                for name, data in extra:
                    archive.writestr(name, data)
        return buffer.getvalue()

    def tiny_catalog(self, model_bytes):
        return {
            "tiny-test": {
                "repo": "offgrid/tiny-test",
                "file": "tiny-test.gguf",
                "sha256": _sha(model_bytes),
                "gb": 0.1,
                "ram": "0.5 GB",
                "note": "test model",
            }
        }

    def provision_archive_runtime(self, *, extra=None, profile=None):
        model_bytes = b"verified model"
        archive_bytes = self.runtime_archive_bytes(extra=extra)
        downloads = []

        def downloader(url, dest, sha, progress=None):
            downloads.append(dest.name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(model_bytes if dest.name == "tiny-test.gguf" else archive_bytes)

        runtime = self.runtime(profile=profile or self.profile(), downloader=downloader)
        with mock.patch.dict(
            embedded_runtime.MODELS, self.tiny_catalog(model_bytes), clear=True
        ):
            with mock.patch.object(
                runtime,
                "_runtime_asset",
                return_value=(
                    "https://example.invalid/llama.zip",
                    "llama.zip",
                    _sha(archive_bytes),
                ),
            ):
                runtime.provision("tiny-test", allow_download=True)
        return runtime, model_bytes, archive_bytes, downloads

    def test_status_is_read_only_without_runtime_or_model(self):
        downloads = []
        starts = []
        probes = []

        runtime = self.runtime(
            downloader=lambda *a, **k: downloads.append(a),
            process_factory=lambda *a, **k: starts.append(a),
            probe=lambda endpoint: probes.append(endpoint) or True,
        )
        before = sorted(p.relative_to(self.root) for p in self.root.rglob("*"))
        status = runtime.status()

        self.assertEqual(status["state"], "not_provisioned")
        self.assertFalse(status["runtime_found"])
        self.assertFalse(status["model_found"])
        self.assertTrue(status["needs_provision"])
        self.assertTrue(status["on_demand"])
        self.assertEqual(status["endpoint"], "")
        self.assertEqual(downloads, [])
        self.assertEqual(starts, [])
        self.assertEqual(probes, [])
        self.assertEqual(
            sorted(p.relative_to(self.root) for p in self.root.rglob("*")), before
        )
        keys = [item["key"] for item in status["models"]]
        self.assertIn("0.5b", keys)
        self.assertNotIn("ollama", json.dumps(status).lower())
        # The log path holds the random temp folder name, whose digits can
        # contain "11434" by chance. The data fields must not name the port.
        without_log = {key: value for key, value in status.items() if key != "log"}
        self.assertNotIn("11434", json.dumps(without_log))

    def test_status_hides_unrelated_profile_preferences(self):
        profile = self.profile()
        profile["preferences"] = {"goals": ["offgrid"], "api_key": "SECRET-VALUE"}
        runtime = self.runtime(profile=profile)
        text = json.dumps(runtime.status())
        self.assertNotIn("SECRET-VALUE", text)
        self.assertEqual(runtime.status()["limits"]["cpu_threads"], 2)

    def test_limits_are_read_from_profile_file_when_no_profile_passed(self):
        folder = self.root / ".offgrid" / "command-center"
        folder.mkdir(parents=True)
        (folder / "profile.json").write_text(
            json.dumps(self.profile(cpu_threads=3, ram_limit_gb=5)), encoding="utf-8"
        )
        runtime = EmbeddedRuntime(self.root, app_root=self.app)
        status = runtime.status()
        self.assertEqual(status["limits"]["cpu_threads"], 3)
        self.assertEqual(status["limits"]["ram_limit_gb"], 5.0)

    def test_start_refuses_missing_runtime_or_model_without_downloading(self):
        runtime = self.runtime()
        with self.assertRaises(EmbeddedRuntimeError) as caught:
            runtime.start(wait_seconds=0.05)
        self.assertIn("provision", str(caught.exception).lower())
        self.assertEqual(runtime.status()["state"], "not_provisioned")

        self.make_runtime()
        with self.assertRaises(EmbeddedRuntimeError):
            runtime.start(wait_seconds=0.05)
        self.assertEqual(runtime.status()["state"], "not_provisioned")

        self.make_model()
        self.proc = FakeProcess(["llama-server"])
        runtime = self.runtime(
            process_factory=lambda argv, **kw: self._make_proc(argv, **kw),
            probe=lambda endpoint: True,
        )
        self.calls = []
        # Nothing should start during status.
        self.assertEqual(runtime.status()["state"], "stopped")
        self.assertIsNone(runtime._child)

    def _make_proc(self, argv, **kwargs):
        self.calls.append(FakeProcess(argv, **kwargs))
        return self.calls[-1]

    def test_start_runs_loopback_with_profile_threads_and_reuses_it(self):
        self.make_runtime()
        model = self.make_model()
        processes = []
        probes = []

        def factory(argv, **kwargs):
            process = FakeProcess(argv, **kwargs)
            processes.append(process)
            return process

        def probe(endpoint):
            probes.append(endpoint)
            return True

        runtime = self.runtime(process_factory=factory, probe=probe, port_finder=lambda ports: 18089)
        status = runtime.start(wait_seconds=1)
        self.assertEqual(status["state"], "running")
        self.assertTrue(status["endpoint"].startswith("https://") is False)
        self.assertEqual(status["endpoint"], "http://127.0.0.1:18089/v1")
        self.assertTrue(status["owned"])
        self.assertEqual(len(processes), 1)
        argv = processes[0].argv
        self.assertEqual(argv[0], str(self.app / "runtime" / "llama" / "llama-server"))
        self.assertIn("--host", argv)
        self.assertEqual(argv[argv.index("--host") + 1], "127.0.0.1")
        self.assertEqual(argv[argv.index("--port") + 1], "18089")
        self.assertEqual(argv[argv.index("--threads") + 1], "2")
        self.assertEqual(argv[argv.index("-c") + 1], str(embedded_runtime.DEFAULT_CONTEXT))
        self.assertEqual(argv[argv.index("-m") + 1], str(model))
        self.assertIn("--jinja", argv)
        self.assertNotIn("-ngl", argv)
        self.assertFalse(any("ollama" in part.lower() for part in argv))

        probes.clear()
        again = runtime.start(wait_seconds=1)
        self.assertEqual(again["state"], "running")
        self.assertEqual(len(processes), 1)
        self.assertTrue(probes)
        self.assertTrue(runtime.stop()["state"] == "stopped")
        self.assertTrue(processes[0].terminated)
        self.assertEqual(runtime._child, None)

    def test_cpu_only_pinned_runtime_never_passes_gpu_flags(self):
        self.make_runtime()
        self.make_model()
        seen = []
        profile = self.profile(allow_gpu=True, vram_limit_gb=4.0)
        processes = []

        def factory(argv, **kwargs):
            seen.append(list(argv))
            processes.append(FakeProcess(argv, **kwargs))
            return processes[-1]

        runtime = self.runtime(
            profile=profile,
            process_factory=factory,
            probe=lambda endpoint: True,
            port_finder=lambda ports: 18090,
        )
        self.addCleanup(runtime.stop)
        status = runtime.start(wait_seconds=1)
        self.assertNotIn("-ngl", seen[0])
        self.assertFalse(status["gpu_supported"])
        self.assertFalse(status["gpu_enabled"])
        self.assertIn("CPU-only", status["gpu_note"])
        self.assertFalse(status["effective_limits"]["gpu_enabled"])

    def test_start_enforces_limits_before_spawning(self):
        self.make_runtime()
        self.make_model()
        calls = []
        runtime = self.runtime(
            profile=self.profile(ram_limit_gb=0.5),
            process_factory=lambda *a, **k: calls.append(a),
            probe=lambda endpoint: True,
        )
        with self.assertRaises(EmbeddedRuntimeError) as caught:
            runtime.start(wait_seconds=0.05)
        self.assertIn("RAM limit", str(caught.exception))
        self.assertEqual(calls, [])

    def test_profile_check_fit_object_is_used(self):
        self.make_runtime()
        self.make_model()
        seen = {}

        class Profile:
            def limits(self):
                return {"cpu_threads": 2, "model_gb_max": 3.0}

            def check_fit(self, ram, disk, required_vram_gb=0, model_gb=None):
                seen["args"] = (ram, disk, required_vram_gb, model_gb)
                return {"ok": False, "reasons": ["graphics limit reached"]}

        runtime = self.runtime(profile=Profile(), probe=lambda endpoint: True)
        with self.assertRaises(EmbeddedRuntimeError) as caught:
            runtime.start(wait_seconds=0.05)
        self.assertIn("graphics limit reached", str(caught.exception))
        self.assertIn("args", seen)
        self.assertEqual(seen["args"][0], 2.0)

    def test_failed_health_check_kills_child_and_reports_error(self):
        self.make_runtime()
        self.make_model()
        processes = []

        def factory(argv, **kwargs):
            process = FakeProcess(argv, **kwargs)
            processes.append(process)
            return process

        runtime = self.runtime(
            process_factory=factory,
            probe=lambda endpoint: False,
            port_finder=lambda ports: 18091,
        )
        with self.assertRaises(EmbeddedRuntimeError) as caught:
            runtime.start(wait_seconds=0.05)
        self.assertIn("did not answer", str(caught.exception))
        self.assertEqual(len(processes), 1)
        self.assertTrue(processes[0].terminated)
        self.assertEqual(runtime.status()["state"], "error")
        self.assertTrue(runtime._child is None)
        self.assertEqual(runtime.stop()["state"], "stopped")

    def test_child_exit_before_ready_is_reported(self):
        self.make_runtime()
        self.make_model()
        runtime = self.runtime(
            process_factory=lambda argv, **kw: ExitingProcess(argv, **kw),
            probe=lambda endpoint: False,
        )
        with self.assertRaises(EmbeddedRuntimeError) as caught:
            runtime.start(wait_seconds=0.05)
        self.assertIn("exited", str(caught.exception))
        self.assertEqual(runtime.status()["state"], "error")

    def test_provision_requires_explicit_permission(self):
        self.make_runtime()
        downloads = []
        runtime = self.runtime(downloader=lambda *a, **k: downloads.append(a))
        with self.assertRaises(EmbeddedRuntimeError) as caught:
            runtime.provision("0.5b")
        self.assertIn("explicit permission", str(caught.exception))
        with self.assertRaises(EmbeddedRuntimeError):
            runtime.provision("0.5b", allow_download=False)
        self.assertEqual(downloads, [])
        self.assertFalse((self.app / "models").exists())

    def test_provision_downloads_verifies_and_reports_model(self):
        self.make_runtime()
        bytes_model = b"tiny verified model bytes"
        bytes_runtime = b"tiny runtime archive"
        fake_models = dict(embedded_runtime.MODELS)
        fake_models["tiny-test"] = {
            "repo": "offgrid/tiny-test",
            "file": "tiny-test.gguf",
            "sha256": _sha(bytes_model),
            "gb": 0.1,
            "ram": "0.5 GB",
            "note": "test model",
        }
        downloads = []

        def downloader(url, dest, sha, progress=None):
            downloads.append((url, dest.name, sha, progress))
            data = bytes_model if dest.name == "tiny-test.gguf" else bytes_runtime
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)

        runtime = self.runtime(downloader=downloader)
        with mock.patch.dict(embedded_runtime.MODELS, fake_models, clear=True):
            with mock.patch.object(
                runtime,
                "_runtime_asset",
                return_value=(
                    "https://example.invalid/llama.tar.gz",
                    "llama.tar.gz",
                    _sha(bytes_runtime),
                ),
            ):
                status = runtime.provision("tiny-test", allow_download=True)
                self.assertEqual(len(downloads), 1)
                self.assertTrue(downloads[0][0].startswith("https://huggingface.co/"))
                self.assertTrue(downloads[0][1] == "tiny-test.gguf")
                self.assertEqual(status["state"], "stopped")
                self.assertTrue(status["model_found"])
                self.assertTrue(status["runtime_found"])
                self.assertEqual(status["model_key"], "tiny-test")
                self.assertEqual(
                    (self.app / "models" / "tiny-test.gguf").read_bytes(), bytes_model
                )

                # A second provision reuses the verified file without downloading.
                status = runtime.provision("tiny-test", allow_download=True)
                self.assertEqual(len(downloads), 1)
                self.assertEqual(status["model_key"], "tiny-test")

    def test_provision_refuses_linked_app_root(self):
        self.make_runtime()
        linked = Path(self.tmp.name) / "linked-app"
        try:
            linked.symlink_to(self.app, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")
        calls = []
        runtime = EmbeddedRuntime(
            self.root,
            profile=self.profile(),
            app_root=linked,
            downloader=lambda *a, **k: calls.append(a),
        )
        with self.assertRaises(EmbeddedRuntimeError) as caught:
            runtime.provision("0.5b", allow_download=True)
        self.assertIn("link or junction", str(caught.exception))
        self.assertEqual(calls, [])

    def test_provision_rejects_bad_model_checksum_and_removes_file(self):
        self.make_runtime()
        bytes_model = b"expected model"
        fake_models = dict(embedded_runtime.MODELS)
        fake_models["bad-test"] = {
            "repo": "offgrid/bad-test",
            "file": "bad-test.gguf",
            "sha256": _sha(bytes_model),
            "gb": 0.1,
            "ram": "0.5 GB",
        }

        def downloader(url, dest, sha, progress=None):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"tampered bytes")

        runtime = self.runtime(downloader=downloader)
        with mock.patch.dict(embedded_runtime.MODELS, fake_models, clear=True):
            with self.assertRaises(EmbeddedRuntimeError) as caught:
                runtime.provision("bad-test", allow_download=True)
            self.assertIn("SHA-256", str(caught.exception))
            self.assertFalse((self.app / "models" / "bad-test.gguf").exists())

    def test_provision_refuses_model_above_limits_before_downloading(self):
        self.make_runtime()
        downloads = []
        runtime = self.runtime(
            profile=self.profile(model_gb_max=0.5, ram_limit_gb=1.0),
            downloader=lambda *a, **k: downloads.append(a),
        )
        with self.assertRaises(EmbeddedRuntimeError) as caught:
            runtime.provision("3b", allow_download=True)
        message = str(caught.exception).lower()
        self.assertIn("does not fit", message)
        self.assertEqual(downloads, [])

    def test_provision_downloads_runtime_and_extracts_binary(self):
        bytes_model = b"model data"
        runtime_archive = b"runtime archive"
        fake_models = dict(embedded_runtime.MODELS)
        fake_models["tiny-test"] = {
            "repo": "offgrid/tiny-test",
            "file": "tiny-test.gguf",
            "sha256": _sha(bytes_model),
            "gb": 0.1,
            "ram": "0.5 GB",
        }
        downloads = []
        extracted = []

        def downloader(url, dest, sha, progress=None):
            downloads.append(dest.name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(bytes_model if dest.name == "tiny-test.gguf" else runtime_archive)

        def extractor(archive, destination):
            extracted.append((archive.name, destination))
            destination.mkdir(parents=True, exist_ok=True)
            binary = destination / "llama-server"
            binary.write_bytes(b"runtime")
            if os.name == "posix":
                binary.chmod(0o755)

        runtime = self.runtime(downloader=downloader, extractor=extractor)
        with mock.patch.dict(embedded_runtime.MODELS, fake_models, clear=True):
            with mock.patch.object(
                runtime,
                "_runtime_asset",
                return_value=(
                    "https://example.invalid/llama.tar.gz",
                    "llama.tar.gz",
                    _sha(runtime_archive),
                ),
            ):
                status = runtime.provision("tiny-test", allow_download=True)
        self.assertEqual(len(downloads), 2)
        self.assertEqual(len(extracted), 1)
        self.assertTrue(status["runtime_found"])
        self.assertFalse((self.app / ".downloads" / "llama.tar.gz").exists())

    def test_custom_gguf_model_file_is_detected_and_started(self):
        self.make_runtime()
        custom = self.make_model("custom.gguf", b"custom model file")
        seen = []
        processes = []

        def factory(argv, **kwargs):
            seen.append(list(argv))
            processes.append(FakeProcess(argv, **kwargs))
            return processes[-1]

        runtime = self.runtime(
            process_factory=factory,
            probe=lambda endpoint: True,
            port_finder=lambda ports: 18092,
        )
        self.addCleanup(runtime.stop)
        status = runtime.status()
        self.assertTrue(status["model_found"])
        self.assertEqual(status["model"], "custom.gguf")
        self.assertEqual(status["state"], "stopped")
        started = runtime.start(wait_seconds=1)
        self.assertEqual(started["state"], "running")
        self.assertIn(str(custom), seen[0])
        self.assertEqual(started["model_key"], "")

    def test_chat_starts_runtime_lazily_and_delegates_to_provider(self):
        self.make_runtime()
        self.make_model()
        calls = []

        class FakeProvider:
            def __init__(self, config):
                calls.append(("provider", config.endpoint))
                self.config = config

            def chat(self, messages, **kwargs):
                calls.append(("chat", list(messages), kwargs))
                return {"content": "ok"}

        processes = []
        runtime = self.runtime(
            process_factory=lambda argv, **kw: processes.append(FakeProcess(argv, **kw))
            or processes[-1],
            probe=lambda endpoint: True,
            port_finder=lambda ports: 18093,
            provider_factory=lambda config: FakeProvider(config),
        )
        self.assertEqual(processes, [])
        reply = runtime.chat(["hello"], temperature=0.1)
        self.assertEqual(reply, {"content": "ok"})
        self.assertEqual(len(processes), 1)
        self.assertEqual(calls[0][0], "provider")
        self.assertEqual(calls[0][1], "http://127.0.0.1:18093/v1")
        self.assertEqual(calls[1][0], "chat")
        self.assertEqual(calls[1][1], ["hello"])
        self.assertEqual(calls[1][2]["temperature"], 0.1)

        # A second chat reuses the running server.
        runtime.chat(["again"])
        self.assertEqual(len(processes), 1)
        runtime.stop()

    def test_provider_uses_local_provider_and_loopback_endpoint(self):
        self.make_runtime()
        self.make_model()
        processes = []

        def factory(argv, **kwargs):
            processes.append(FakeProcess(argv, **kwargs))
            return processes[-1]

        runtime = self.runtime(
            process_factory=factory,
            probe=lambda endpoint: True,
            port_finder=lambda ports: 18094,
        )
        self.addCleanup(runtime.stop)
        runtime.start(wait_seconds=1)
        provider = runtime.provider()
        self.assertEqual(provider.endpoint, "http://127.0.0.1:18094/v1")
        self.assertEqual(provider.config.model, "")
        self.assertFalse(provider.config.fleet)
        runtime.stop()

    def test_provision_installs_complete_runtime_tree_with_libraries_and_starts(self):
        runtime, model_bytes, archive_bytes, downloads = self.provision_archive_runtime()
        runtime_dir = self.app / "runtime" / "llama"
        binary_name = "llama-server.exe" if os.name == "nt" else "llama-server"
        binary = runtime_dir / "llama-b9000" / binary_name
        self.assertTrue(binary.is_file())
        self.assertTrue((runtime_dir / "llama-b9000" / "ggml.dll").is_file())
        self.assertTrue((runtime_dir / "llama-b9000" / "llama-common.dll").is_file())
        self.assertTrue((runtime_dir / "llama-b9000" / "libggml.so").is_file())
        self.assertTrue((runtime_dir / "llama-b9000" / "LICENSE").is_file())
        self.assertEqual(
            (runtime_dir / "llama-b9000" / "ggml.dll").read_bytes(), b"ggml library"
        )
        manifest = json.loads(
            (runtime_dir / ".offgrid-runtime.json").read_text(encoding="utf-8")
        )
        self.assertEqual(manifest["schema"], 1)
        self.assertEqual(manifest["archive_sha256"], _sha(archive_bytes))
        self.assertEqual(manifest["binary"], f"llama-b9000/{binary_name}")
        self.assertEqual(manifest["binary_sha256"], _sha(b"fake runtime binary"))
        files = manifest["files"]
        self.assertEqual(files["llama-b9000/ggml.dll"], _sha(b"ggml library"))
        self.assertEqual(files["llama-b9000/libggml.so"], _sha(b"shared library"))
        self.assertEqual(files["llama-b9000/LICENSE"], _sha(b"MIT"))
        self.assertEqual(len(downloads), 2)
        self.assertFalse((self.app / ".downloads" / "llama.zip").exists())

        processes = []

        def factory(argv, **kwargs):
            processes.append(FakeProcess(argv, **kwargs))
            return processes[-1]

        runtime.process_factory = factory
        runtime.probe = lambda endpoint: True
        runtime.port_finder = lambda ports: 18110
        self.addCleanup(runtime.stop)
        started = runtime.start(wait_seconds=1)
        self.assertEqual(started["state"], "running")
        self.assertEqual(started["runtime_integrity"], "recorded")
        self.assertEqual(processes[0].argv[0], str(binary))
        self.assertEqual(started["model_key"], "")
        self.assertEqual(
            (self.app / "models" / "tiny-test.gguf").read_bytes(), model_bytes
        )

    def test_tampered_runtime_library_is_refused_at_start(self):
        runtime, _, _, _ = self.provision_archive_runtime()
        runtime_dir = self.app / "runtime" / "llama"
        library = runtime_dir / "llama-b9000" / "ggml.dll"
        # Same size, different contents, so a size-only check would miss it.
        library.write_bytes(b"evil library")
        calls = []
        runtime.process_factory = lambda argv, **kw: calls.append(argv)
        runtime.probe = lambda endpoint: True
        with self.assertRaises(EmbeddedRuntimeError) as caught:
            runtime.start(wait_seconds=0.05)
        self.assertIn("ggml.dll", str(caught.exception))
        self.assertIn("changed or is incomplete", str(caught.exception))
        self.assertEqual(calls, [])
        self.assertEqual(runtime.status()["state"], "error")

    def test_missing_runtime_library_is_refused_at_start(self):
        runtime, _, _, _ = self.provision_archive_runtime()
        library = self.app / "runtime" / "llama" / "llama-b9000" / "llama-common.dll"
        library.unlink()
        calls = []
        runtime.process_factory = lambda argv, **kw: calls.append(argv)
        runtime.probe = lambda endpoint: True
        status = runtime.status()
        self.assertEqual(status["runtime_integrity"], "incomplete")
        self.assertEqual(status["state"], "error")
        self.assertIn("llama-common.dll", status["message"])
        with self.assertRaises(EmbeddedRuntimeError) as caught:
            runtime.start(wait_seconds=0.05)
        self.assertIn("llama-common.dll", str(caught.exception))
        self.assertEqual(calls, [])

    def test_runtime_archive_with_traversal_entry_is_rejected(self):
        model_bytes = b"verified model"
        archive_bytes = self.runtime_archive_bytes(
            extra=[("../escape.txt", b"escaped")]
        )
        downloads = []

        def downloader(url, dest, sha, progress=None):
            downloads.append(dest.name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(
                model_bytes if dest.name == "tiny-test.gguf" else archive_bytes
            )

        bad_runtime = self.runtime(downloader=downloader)
        with mock.patch.dict(
            embedded_runtime.MODELS, self.tiny_catalog(model_bytes), clear=True
        ):
            with mock.patch.object(
                bad_runtime,
                "_runtime_asset",
                return_value=(
                    "https://example.invalid/llama.zip",
                    "llama.zip",
                    _sha(archive_bytes),
                ),
            ):
                with self.assertRaises(EmbeddedRuntimeError) as caught:
                    bad_runtime.provision("tiny-test", allow_download=True)
        self.assertIn("refused", str(caught.exception).lower())
        self.assertFalse((self.app / "escape.txt").exists())
        self.assertFalse((self.app / "runtime" / "llama").exists())
        self.assertFalse((self.app / "runtime" / "llama.provision").exists())

    def test_runtime_archive_with_script_or_installer_is_rejected(self):
        model_bytes = b"verified model"
        archive_bytes = self.runtime_archive_bytes(
            extra=[("llama-b9000/install.bat", b"@echo bad")]
        )
        downloads = []

        def downloader(url, dest, sha, progress=None):
            downloads.append(dest.name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(
                model_bytes if dest.name == "tiny-test.gguf" else archive_bytes
            )

        runtime = self.runtime(downloader=downloader)
        with mock.patch.dict(
            embedded_runtime.MODELS, self.tiny_catalog(model_bytes), clear=True
        ):
            with mock.patch.object(
                runtime,
                "_runtime_asset",
                return_value=(
                    "https://example.invalid/llama.zip",
                    "llama.zip",
                    _sha(archive_bytes),
                ),
            ):
                with self.assertRaises(EmbeddedRuntimeError) as caught:
                    runtime.provision("tiny-test", allow_download=True)
        self.assertIn("installer", str(caught.exception).lower())
        self.assertFalse((self.app / "runtime" / "llama").exists())

    def test_provision_refuses_when_free_disk_is_too_low_before_download(self):
        downloads = []
        model_bytes = b"verified model"
        runtime = self.runtime(downloader=lambda *a, **k: downloads.append(a))
        tiny_free = SimpleNamespace(
            total=10 * 1024 ** 3,
            used=10 * 1024 ** 3,
            free=int(0.1 * 1024 ** 3),
        )
        with mock.patch.dict(
            embedded_runtime.MODELS, self.tiny_catalog(model_bytes), clear=True
        ):
            with mock.patch.object(
                embedded_runtime.shutil, "disk_usage", return_value=tiny_free
            ):
                with self.assertRaises(EmbeddedRuntimeError) as caught:
                    runtime.provision("tiny-test", allow_download=True)
        self.assertIn("free disk space", str(caught.exception).lower())
        self.assertEqual(downloads, [])
        self.assertFalse((self.app / "models").exists())
        self.assertFalse((self.app / "runtime" / "llama").exists())

    def test_provision_accounts_for_runtime_space_in_disk_limit(self):
        downloads = []
        model_bytes = b"verified model"
        runtime = self.runtime(
            profile=self.profile(disk_limit_gb=0.55, model_gb_max=0.5),
            downloader=lambda *a, **k: downloads.append(a),
        )
        with mock.patch.dict(
            embedded_runtime.MODELS, self.tiny_catalog(model_bytes), clear=True
        ):
            with self.assertRaises(EmbeddedRuntimeError) as caught:
                runtime.provision("tiny-test", allow_download=True)
        message = str(caught.exception).lower()
        self.assertIn("does not fit", message)
        self.assertIn("disk", message)
        self.assertEqual(downloads, [])

    def test_tampered_model_file_is_refused_at_start_using_recorded_checksum(self):
        runtime, model_bytes, _, _ = self.provision_archive_runtime()
        model_path = self.app / "models" / "tiny-test.gguf"
        model_path.write_bytes(b"tampered model")
        manifest_path = self.root / ".offgrid" / "command-center" / "models.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["tiny-test.gguf"]["sha256"], _sha(model_bytes))
        self.assertEqual(manifest["tiny-test.gguf"]["size"], len(model_bytes))
        calls = []
        runtime.process_factory = lambda argv, **kw: calls.append(argv)
        runtime.probe = lambda endpoint: True
        with self.assertRaises(EmbeddedRuntimeError) as caught:
            runtime.start(wait_seconds=0.05)
        message = str(caught.exception).lower()
        self.assertIn("sha-256", message)
        self.assertIn("model", message)
        self.assertEqual(calls, [])

    def test_threads_are_clamped_to_measured_cpu_count(self):
        self.make_runtime()
        self.make_model()
        profile = self.profile(cpu_threads=8)
        profile["measured"] = {"cpu_count": 1}
        seen = []
        processes = []

        def factory(argv, **kwargs):
            seen.append(list(argv))
            processes.append(FakeProcess(argv, **kwargs))
            return processes[-1]

        runtime = self.runtime(
            profile=profile,
            process_factory=factory,
            probe=lambda endpoint: True,
            port_finder=lambda ports: 18111,
        )
        self.addCleanup(runtime.stop)
        status = runtime.start(wait_seconds=1)
        self.assertEqual(seen[0][seen[0].index("--threads") + 1], "1")
        self.assertEqual(status["effective_limits"]["cpu_threads"], 1)

    def test_provision_starts_immediately_only_when_on_demand_is_off(self):
        model_bytes = b"verified model"
        archive_bytes = self.runtime_archive_bytes()
        processes = []

        def downloader(url, dest, sha, progress=None):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(
                model_bytes if dest.name == "tiny-test.gguf" else archive_bytes
            )

        def factory(argv, **kwargs):
            processes.append(FakeProcess(argv, **kwargs))
            return processes[-1]

        runtime = self.runtime(
            profile=self.profile(on_demand_model=False),
            downloader=downloader,
            process_factory=factory,
            probe=lambda endpoint: True,
            port_finder=lambda ports: 18112,
        )
        self.addCleanup(runtime.stop)
        with mock.patch.dict(
            embedded_runtime.MODELS, self.tiny_catalog(model_bytes), clear=True
        ):
            with mock.patch.object(
                runtime,
                "_runtime_asset",
                return_value=(
                    "https://example.invalid/llama.zip",
                    "llama.zip",
                    _sha(archive_bytes),
                ),
            ):
                status = runtime.provision("tiny-test", allow_download=True)
        self.assertEqual(status["state"], "running")
        self.assertEqual(len(processes), 1)
        self.assertFalse(status["on_demand"])


if __name__ == "__main__":
    unittest.main()
