"""Follow-up tests for model download space checks, resume and progress speeds."""

from __future__ import annotations

import hashlib
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from unittest import mock

from offgrid import embedded_runtime
from offgrid.downloads import download
from offgrid.embedded_runtime import EmbeddedRuntime, EmbeddedRuntimeError
from offgrid.http_servers import OffGridHTTPServer


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class _RangeIgnoringHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        return

    def do_GET(self):  # noqa: N802 - http.server API
        server = self.server
        server.requests.append(dict(self.headers))
        body = server.body
        # Deliberately ignore Range and always send the whole body with 200.
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()


class _Server(OffGridHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class DownloadFollowupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "workspace"
        self.app = Path(self.tmp.name) / "app"
        self.root.mkdir()
        self.app.mkdir()
        self.model_bytes = b"verified tiny model bytes" * 64
        self.models = {
            "tiny-test": {
                "repo": "offgrid/tiny-test",
                "file": "tiny-test.gguf",
                "sha256": _sha(self.model_bytes),
                "gb": 0.1,
                "ram": "0.5 GB",
                "note": "test model",
            }
        }

    def profile(self) -> dict:
        return {
            "completed": True,
            "limits": {
                "ram_limit_gb": 4.0,
                "disk_limit_gb": 8.0,
                "cpu_threads": 2,
                "vram_limit_gb": 0.0,
                "model_gb_max": 3.0,
                "allow_gpu": False,
                "on_demand_model": True,
            },
        }

    def make_runtime_file(self) -> Path:
        binary = self.app / "runtime" / "llama" / "llama-server"
        binary.parent.mkdir(parents=True, exist_ok=True)
        binary.write_bytes(b"fake runtime")
        if os.name == "posix":
            binary.chmod(0o755)
        return binary

    def make_runtime(self, downloader, *, free_gb=1.0, clock=None) -> EmbeddedRuntime:
        self.make_runtime_file()
        kwargs = {
            "profile": self.profile(),
            "app_root": self.app,
            "downloader": downloader,
            "disk_free_sampler": lambda: free_gb,
        }
        if clock is not None:
            kwargs["clock"] = clock
        return EmbeddedRuntime(self.root, **kwargs)

    @staticmethod
    def wait_for(predicate, timeout: float = 5.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.01)
        raise AssertionError("timed out waiting for job state")

    def test_status_shows_free_space_before_and_expected_after(self) -> None:
        runtime = self.make_runtime(lambda *a, **k: None, free_gb=1.0)
        with mock.patch.dict(embedded_runtime.MODELS, self.models, clear=True):
            status = runtime.status()
            job_status = runtime.provision_status()
        plan = status["provision_disk"]
        self.assertEqual(plan["model_key"], "tiny-test")
        self.assertEqual(plan["needed_gb"], 0.1)
        self.assertEqual(plan["reserve_gb"], embedded_runtime.DISK_RESERVE_GB)
        self.assertEqual(plan["free_before_gb"], 1.0)
        self.assertEqual(plan["free_after_gb"], 0.9)
        self.assertTrue(plan["enough_space"])
        self.assertFalse(plan["resume"])
        self.assertEqual(plan["resumed_bytes"], 0)
        self.assertEqual(job_status["provision_disk"]["free_before_gb"], 1.0)
        self.assertEqual(job_status["provision_disk"]["free_after_gb"], 0.9)

    def test_status_includes_runtime_space_when_runtime_is_missing(self) -> None:
        runtime = EmbeddedRuntime(
            self.root,
            profile=self.profile(),
            app_root=self.app,
            downloader=lambda *a, **k: None,
            disk_free_sampler=lambda: 1.0,
        )
        with mock.patch.dict(embedded_runtime.MODELS, self.models, clear=True):
            plan = runtime.status()["provision_disk"]
        self.assertTrue(plan["runtime_needs_install"])
        self.assertEqual(plan["runtime_gb"], embedded_runtime.RUNTIME_ARCHIVE_ESTIMATE_GB)
        # The runtime archive may already exist from another test or the real
        # machine, so only check the lower-level runtime contribution.
        self.assertGreaterEqual(
            plan["needed_gb"], round(plan["model_download_gb"], 3)
        )
        self.assertLessEqual(
            plan["total_needed_gb"], round(0.1 + embedded_runtime.RUNTIME_ARCHIVE_ESTIMATE_GB + embedded_runtime.DISK_RESERVE_GB, 3)
        )

    def test_partial_file_reduces_needed_space_and_marks_resume(self) -> None:
        runtime = self.make_runtime(lambda *a, **k: None, free_gb=0.2598)
        data = self.models["tiny-test"]
        data["gb"] = 0.01
        models_dir = self.app / "models"
        models_dir.mkdir(parents=True, exist_ok=True)
        part = models_dir / "tiny-test.gguf.part"
        part.write_bytes(b"p" * (1024 * 1024))
        with mock.patch.dict(embedded_runtime.MODELS, self.models, clear=True):
            plan = runtime.status()["provision_disk"]
        self.assertTrue(plan["resume"])
        self.assertEqual(plan["model_partial_bytes"], 1024 * 1024)
        self.assertEqual(plan["resumed_bytes"], 1024 * 1024)
        self.assertLess(plan["model_download_gb"], plan["model_gb"])
        self.assertEqual(plan["model_download_gb"], 0.009)
        # Without subtracting the partial file, 0.01 GB + 0.25 GB would not fit.
        self.assertTrue(plan["enough_space"])
        self.assertEqual(plan["free_after_gb"], round(0.2598 - 0.00907, 3))

    def test_start_provision_refuses_low_disk_before_starting_thread(self) -> None:
        calls = []
        runtime = self.make_runtime(
            lambda *a, **k: calls.append(a), free_gb=0.1
        )
        with mock.patch.dict(embedded_runtime.MODELS, self.models, clear=True):
            with self.assertRaises(EmbeddedRuntimeError) as caught:
                runtime.start_provision("tiny-test", allow_download=True)
        message = str(caught.exception).lower()
        self.assertIn("free disk space", message)
        self.assertIn("0.35", message)
        self.assertIn("0.1 gb is free", message)
        self.assertEqual(calls, [])
        self.assertFalse(runtime.provision_status()["active"])
        self.assertIsNone(runtime.provision_status()["job"])
        self.assertFalse((self.app / "models" / "tiny-test.gguf").exists())

    def test_sync_provision_refuses_low_disk_with_injected_sampler(self) -> None:
        calls = []
        runtime = self.make_runtime(
            lambda *a, **k: calls.append(a), free_gb=0.2
        )
        with mock.patch.dict(embedded_runtime.MODELS, self.models, clear=True):
            with self.assertRaises(EmbeddedRuntimeError) as caught:
                runtime.provision("tiny-test", allow_download=True)
        self.assertIn("free disk space", str(caught.exception).lower())
        self.assertEqual(calls, [])
        self.assertFalse((self.app / "models").exists())

    def test_start_provision_resumes_partial_and_reports_speed_and_eta(self) -> None:
        split = len(self.model_bytes) // 2
        mid = split + (len(self.model_bytes) - split) // 2
        models_dir = self.app / "models"
        models_dir.mkdir(parents=True, exist_ok=True)
        part = models_dir / "tiny-test.gguf.part"
        part.write_bytes(self.model_bytes[:split])
        mid_seen = threading.Event()
        release = threading.Event()
        clock = {"now": 100.0}

        def downloader(url, dest, sha, progress=None):
            part_path = dest.with_name(dest.name + ".part")
            existing = part_path.read_bytes()
            self.assertEqual(existing, self.model_bytes[:split])
            with part_path.open("ab") as handle:
                handle.write(self.model_bytes[split:mid])
            clock["now"] = 102.0
            if callable(progress):
                progress(mid, len(self.model_bytes))
            mid_seen.set()
            release.wait(5)
            with part_path.open("ab") as handle:
                handle.write(self.model_bytes[mid:])
            os.replace(part_path, dest)
            clock["now"] = 104.0
            if callable(progress):
                progress(len(self.model_bytes), len(self.model_bytes))

        runtime = self.make_runtime(
            downloader, free_gb=1.0, clock=lambda: clock["now"]
        )
        with mock.patch.dict(embedded_runtime.MODELS, self.models, clear=True):
            started = runtime.start_provision("tiny-test", allow_download=True)
            job = started["job"]
            self.assertTrue(job["resuming"])
            self.assertEqual(job["resumed_bytes"], split)
            self.assertEqual(job["free_disk_before_gb"], 1.0)
            self.assertRegex(str(job["free_disk_after_gb"]), r"^0\.9")

            self.assertTrue(mid_seen.wait(3))
            live = runtime.provision_status()
            self.assertTrue(live["active"])
            job = live["job"]
            self.assertEqual(job["phase"], "downloading")
            self.assertEqual(job["resuming"], True)
            self.assertEqual(job["resumed_bytes"], split)
            self.assertEqual(job["received_bytes"], mid)
            self.assertEqual(job["total_bytes"], len(self.model_bytes))
            self.assertIsNotNone(job["percent"])
            self.assertGreater(job["speed_bps"], 0)
            self.assertAlmostEqual(
                job["speed_bps"], (mid - split) / 2.0, delta=0.2
            )
            self.assertGreater(job["eta_seconds"], 0)
            self.assertAlmostEqual(
                job["eta_seconds"],
                (len(self.model_bytes) - mid) / job["speed_bps"],
                delta=0.2,
            )

            release.set()
            self.wait_for(lambda: not runtime.provision_status()["active"])
            done = runtime.provision_status()["job"]
            self.assertEqual(done["state"], "success", done)
            self.assertTrue((self.app / "models" / "tiny-test.gguf").is_file())
            self.assertFalse(part.exists())
            self.assertEqual(
                (self.app / "models" / "tiny-test.gguf").read_bytes(),
                self.model_bytes,
            )

    def test_progress_clears_resume_when_server_restarts_from_zero(self) -> None:
        split = 100
        models_dir = self.app / "models"
        models_dir.mkdir(parents=True, exist_ok=True)
        part = models_dir / "tiny-test.gguf.part"
        part.write_bytes(self.model_bytes[:split])
        mid_seen = threading.Event()
        release = threading.Event()
        clock = {"now": 50.0}

        def downloader(url, dest, sha, progress=None):
            part_path = dest.with_name(dest.name + ".part")
            # Server ignored Range: the downloader removed the partial file
            # and restarts the whole body from byte zero.
            part_path.unlink()
            if callable(progress):
                progress(0, len(self.model_bytes))
            with part_path.open("wb") as handle:
                handle.write(self.model_bytes[:split])
            clock["now"] = 52.0
            if callable(progress):
                progress(split, len(self.model_bytes))
            mid_seen.set()
            release.wait(5)
            with part_path.open("wb") as handle:
                handle.write(self.model_bytes)
            os.replace(part_path, dest)
            clock["now"] = 54.0
            if callable(progress):
                progress(len(self.model_bytes), len(self.model_bytes))

        runtime = self.make_runtime(
            downloader, free_gb=1.0, clock=lambda: clock["now"]
        )
        with mock.patch.dict(embedded_runtime.MODELS, self.models, clear=True):
            runtime.start_provision("tiny-test", allow_download=True)
            self.assertTrue(mid_seen.wait(3))
            job = runtime.provision_status()["job"]
            self.assertFalse(job["resuming"])
            self.assertEqual(job["resumed_bytes"], 0)
            self.assertEqual(job["received_bytes"], split)
            self.assertGreater(job["speed_bps"], 0)
            release.set()
            self.wait_for(lambda: not runtime.provision_status()["active"])
            self.assertEqual(runtime.provision_status()["job"]["state"], "success")
            self.assertTrue((self.app / "models" / "tiny-test.gguf").is_file())

    def test_downloads_restarts_safely_when_server_ignores_range(self) -> None:
        body = b"range-fallback-test-" * 512
        server = _Server(("127.0.0.1", 0), _RangeIgnoringHandler)
        server.body = body
        server.requests = []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_address[1]}/asset.bin"
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "asset.bin"
            part = Path(tmp) / "asset.bin.part"
            part.write_bytes(body[: len(body) // 3])
            download(url, destination, _sha(body), attempts=1)
            self.assertEqual(destination.read_bytes(), body)
            self.assertFalse(part.exists())
        self.assertEqual(len(server.requests), 1)
        self.assertIn("Range", server.requests[0])


if __name__ == "__main__":
    unittest.main()
