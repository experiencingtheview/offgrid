"""Tests for background model provisioning jobs in the embedded runtime."""

from __future__ import annotations

import hashlib
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from offgrid import embedded_runtime
from offgrid.embedded_runtime import EmbeddedRuntime, EmbeddedRuntimeError


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class ModelJobTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "workspace"
        self.app = Path(self.tmp.name) / "app"
        self.root.mkdir()
        self.app.mkdir()
        self.model_bytes = b"verified tiny model bytes"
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

    def make_runtime(self, downloader) -> EmbeddedRuntime:
        self.make_runtime_file()
        return EmbeddedRuntime(
            self.root,
            profile=self.profile(),
            app_root=self.app,
            downloader=downloader,
        )

    @staticmethod
    def wait_for(predicate, timeout: float = 30.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.01)
        raise AssertionError("timed out waiting for job state")

    def progress_downloader(self, data: bytes, *, release: threading.Event | None = None):
        downloads = []

        def downloader(url, dest, sha, progress=None):
            downloads.append(dest.name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            total = len(data)
            if release is not None:
                dest.write_bytes(data[: max(1, total // 2)])
                if callable(progress):
                    progress(len(data[: max(1, total // 2)]), total)
                release.wait(5)
                with dest.open("wb") as handle:
                    handle.write(data)
                if callable(progress):
                    progress(total, total)
                return
            with dest.open("wb") as handle:
                midpoint = max(1, total // 2)
                handle.write(data[:midpoint])
                if callable(progress):
                    progress(midpoint, total)
                handle.write(data[midpoint:])
                if callable(progress):
                    progress(total, total)

        return downloader, downloads

    def test_background_provision_reports_progress_and_succeeds(self) -> None:
        release = threading.Event()
        downloader, downloads = self.progress_downloader(self.model_bytes, release=release)
        runtime = self.make_runtime(downloader)
        with mock.patch.dict(embedded_runtime.MODELS, self.models, clear=True):
            started = runtime.start_provision("tiny-test")
            self.assertTrue(started["ok"])
            self.assertTrue(started["active"])
            self.assertEqual(started["job"]["model_key"], "tiny-test")

            self.wait_for(
                lambda: (runtime.provision_status()["job"] or {}).get("received_bytes", 0)
                > 0
            )
            live = runtime.provision_status()
            self.assertTrue(live["active"])
            job = live["job"]
            self.assertEqual(job["phase"], "downloading")
            self.assertEqual(job["total_bytes"], len(self.model_bytes))
            self.assertEqual(
                job["percent"],
                int(round(job["received_bytes"] * 100.0 / len(self.model_bytes))),
            )
            self.assertGreater(job["percent"], 0)
            self.assertLess(job["percent"], 100)
            self.assertTrue(job["started_at"])
            self.assertTrue(job["updated_at"])
            self.assertEqual(job["finished_at"], "")

            # status() must not block while the job holds the runtime lock.
            before = time.monotonic()
            status = runtime.status()
            elapsed = time.monotonic() - before
            self.assertLess(elapsed, 0.8)
            self.assertEqual((status.get("provision") or {}).get("phase"), "downloading")

            release.set()
            self.wait_for(lambda: not runtime.provision_status()["active"])
            done = runtime.provision_status()["job"]
            self.assertEqual(done["state"], "success")
            self.assertEqual(done["phase"], "done")
            self.assertEqual(done["percent"], 100)
            self.assertEqual(done["error"], "")
            self.assertTrue(done["finished_at"])
            self.assertEqual(done["result"]["model_key"], "tiny-test")
            self.assertTrue(done["result"]["model_found"])
            self.assertEqual(downloads, ["tiny-test.gguf"])
            self.assertTrue((self.app / "models" / "tiny-test.gguf").is_file())

            status = runtime.status()
            self.assertEqual(status["state"], "stopped")
            self.assertTrue(status["model_found"])
            self.assertEqual(status["model_key"], "tiny-test")
            self.assertEqual(status["provision"]["state"], "success")
            self.assertEqual(status["provision_job"]["state"], "success")

    def test_background_provision_failure_is_reported(self) -> None:
        def bad_downloader(url, dest, sha, progress=None):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"tampered model")
            if callable(progress):
                progress(14, 14)

        runtime = self.make_runtime(bad_downloader)
        with mock.patch.dict(embedded_runtime.MODELS, self.models, clear=True):
            runtime.start_provision("tiny-test")
            self.wait_for(lambda: not runtime.provision_status()["active"])
            job = runtime.provision_status()["job"]
            self.assertEqual(job["state"], "failed")
            self.assertTrue(job["active"] is False)
            self.assertFalse((self.app / "models" / "tiny-test.gguf").exists())
            self.assertIn("SHA-256", job["error"])
            self.assertTrue(job["finished_at"])
            self.assertEqual(runtime.status()["provision"]["state"], "failed")

    def test_start_provision_refuses_missing_permission_and_unknown_model(self) -> None:
        runtime = self.make_runtime(lambda *a, **k: None)
        with self.assertRaises(EmbeddedRuntimeError) as caught:
            runtime.start_provision("0.5b", allow_download=False)
        self.assertIn("explicit permission", str(caught.exception))
        with mock.patch.dict(embedded_runtime.MODELS, self.models, clear=True):
            with self.assertRaises(EmbeddedRuntimeError) as caught:
                runtime.start_provision("tiny-test", allow_download=False)
            self.assertIn("explicit permission", str(caught.exception))
        with self.assertRaises(EmbeddedRuntimeError) as caught:
            runtime.start_provision("no-such-model")
        self.assertIn("unknown local model", str(caught.exception))
        self.assertFalse(runtime.provision_status()["active"])
        self.assertIsNone(runtime.provision_status()["job"])

    def test_start_provision_refuses_second_active_job(self) -> None:
        release = threading.Event()
        downloader, _downloads = self.progress_downloader(self.model_bytes, release=release)
        runtime = self.make_runtime(downloader)
        with mock.patch.dict(embedded_runtime.MODELS, self.models, clear=True):
            runtime.start_provision("tiny-test")
            self.wait_for(lambda: runtime.provision_status()["active"])
            with self.assertRaises(EmbeddedRuntimeError) as caught:
                runtime.start_provision("tiny-test")
            self.assertIn("already running", str(caught.exception))
            release.set()
            self.wait_for(lambda: not runtime.provision_status()["active"])
            self.assertEqual(runtime.provision_status()["job"]["state"], "success")

    def test_cancel_provision_stops_partial_download(self) -> None:
        progress_seen = threading.Event()
        release = threading.Event()

        def slow_downloader(url, dest, sha, progress=None):
            part = dest.with_name(dest.name + ".part")
            part.parent.mkdir(parents=True, exist_ok=True)
            total = 4096
            with part.open("wb") as handle:
                for index in range(4096):
                    if release.is_set():
                        return
                    handle.write(b"x")
                    if callable(progress):
                        progress(index + 1, total)
                    if index == 8:
                        progress_seen.set()
                    time.sleep(0.002)

        runtime = self.make_runtime(slow_downloader)
        with mock.patch.dict(embedded_runtime.MODELS, self.models, clear=True):
            runtime.start_provision("tiny-test")
            self.assertTrue(progress_seen.wait(3))
            cancelled = runtime.cancel_provision()
            self.assertTrue(cancelled["active"])
            self.assertTrue(cancelled["cancelling"])
            self.wait_for(lambda: not runtime.provision_status()["active"])
            job = runtime.provision_status()["job"]
            self.assertEqual(job["state"], "cancelled")
            self.assertEqual(job["error"], "download cancelled")
            self.assertFalse(job["active"])
            self.assertTrue(job["finished_at"])
            self.assertTrue(
                (self.app / "models" / "tiny-test.gguf.part").is_file(),
                "the partial download should remain available to resume",
            )
            self.assertFalse((self.app / "models" / "tiny-test.gguf").exists())
            again = runtime.cancel_provision()
            self.assertFalse(again["active"])
            self.assertFalse(again["cancelling"])

    def test_cleanup_removes_only_partial_and_staging_artifacts(self) -> None:
        runtime = self.make_runtime(lambda *a, **k: None)
        models_dir = self.app / "models"
        private_models = self.root / ".offgrid" / "command-center" / "models"
        downloads_dir = self.app / ".downloads"
        models_dir.mkdir(parents=True, exist_ok=True)
        private_models.mkdir(parents=True, exist_ok=True)
        downloads_dir.mkdir(parents=True, exist_ok=True)
        part_files = [
            models_dir / "tiny-test.gguf.part",
            private_models / "other.gguf.part",
            downloads_dir / "llama.zip.part",
        ]
        for path in part_files:
            path.write_bytes(b"partial data")
        complete_model = models_dir / "keep.gguf"
        complete_model.write_bytes(b"complete model")
        complete_archive = downloads_dir / "llama.zip"
        complete_archive.write_bytes(b"complete archive")
        unrelated = models_dir / "notes.txt"
        unrelated.write_text("keep me", encoding="utf-8")
        runtime_parent = runtime.runtime_dir.parent
        staging = runtime_parent / "llama.provision"
        old = runtime_parent / "llama.old"
        staging.mkdir(parents=True, exist_ok=True)
        old.mkdir(parents=True, exist_ok=True)
        (staging / "file.bin").write_bytes(b"staged")
        (old / "file.bin").write_bytes(b"old")

        result = runtime.cleanup_partial_downloads()
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["removed_files"]), 5)
        self.assertGreater(result["freed_bytes"], 0)
        self.assertEqual(result["skipped"], [])
        for path in part_files:
            self.assertFalse(path.exists(), path)
        self.assertFalse(staging.exists())
        self.assertFalse(old.exists())
        self.assertTrue(complete_model.is_file())
        self.assertTrue(complete_archive.is_file())
        self.assertTrue(unrelated.is_file())

    def test_cleanup_refused_while_job_is_active(self) -> None:
        release = threading.Event()
        downloader, _downloads = self.progress_downloader(self.model_bytes, release=release)
        runtime = self.make_runtime(downloader)
        with mock.patch.dict(embedded_runtime.MODELS, self.models, clear=True):
            runtime.start_provision("tiny-test")
            self.wait_for(lambda: runtime.provision_status()["active"])
            with self.assertRaises(EmbeddedRuntimeError) as caught:
                runtime.cleanup_partial_downloads()
            self.assertIn("running", str(caught.exception))
            release.set()
            self.wait_for(lambda: not runtime.provision_status()["active"])

    def test_synchronous_provision_still_works_and_reports_progress(self) -> None:
        downloader, downloads = self.progress_downloader(self.model_bytes)
        runtime = self.make_runtime(downloader)
        seen = []
        with mock.patch.dict(embedded_runtime.MODELS, self.models, clear=True):
            status = runtime.provision(
                "tiny-test", allow_download=True, progress=lambda done, total: seen.append((done, total))
            )
            self.assertEqual(downloads, ["tiny-test.gguf"])
            self.assertEqual(seen[-1], (len(self.model_bytes), len(self.model_bytes)))
            self.assertTrue(status["model_found"])
            self.assertEqual(status["model_key"], "tiny-test")
            self.assertIsNone(status["provision"])


if __name__ == "__main__":
    unittest.main()
