"""Focused tests for resumable, checksum-verified setup downloads."""

import errno
import hashlib
import io
import os
import shutil
import subprocess
import tarfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from offgrid import runtime_identity
from offgrid.downloads import DownloadError, download
from offgrid.http_servers import OffGridHTTPServer


def _sha(data):
    return hashlib.sha256(data).hexdigest()


class _RangeHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        return

    def do_GET(self):  # noqa: N802 - http.server API
        server = self.server
        server.calls += 1
        server.requests.append(dict(self.headers))
        body = server.body
        if server.fail_status and server.calls == 1:
            self.send_response(server.fail_status)
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            return
        range_header = self.headers.get("Range")
        start = 0
        if range_header:
            start = int(range_header.split("=", 1)[1].split("-", 1)[0])
            if start >= len(body):
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{len(body)}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header(
                "Content-Range", f"bytes {start}-{len(body) - 1}/{len(body)}"
            )
        else:
            self.send_response(200)
        remaining = body[start:]
        self.send_header("Content-Length", str(len(remaining)))
        self.end_headers()

        if server.fail_first and server.calls == 1:
            # A truncated response: announce the whole body but send only part.
            self.wfile.write(remaining[: max(1, len(remaining) // 2)])
            self.wfile.flush()
            self.close_connection = True
            return
        if server.always_truncate:
            self.wfile.write(remaining[: max(1, len(remaining) // 2)])
            self.wfile.flush()
            self.close_connection = True
            return
        self.wfile.write(remaining)
        self.wfile.flush()


class _Server(OffGridHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class DownloadTests(unittest.TestCase):
    def _serve(self, body, **attributes):
        server = _Server(("127.0.0.1", 0), _RangeHandler)
        server.body = body
        server.calls = 0
        server.requests = []
        server.fail_first = attributes.get("fail_first", False)
        server.fail_status = attributes.get("fail_status", 0)
        server.always_truncate = attributes.get("always_truncate", False)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        # Cleanups run last-in, first-out: stop the server, close the socket,
        # then join the serving thread.
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server, f"http://127.0.0.1:{server.server_address[1]}/asset.bin"

    def test_truncated_first_response_resumes_and_is_atomic(self):
        body = b"offgrid-download-test-" * 4096
        server, url = self._serve(body, fail_first=True)
        with TemporaryDirectory() as tmp:
            destination = Path(tmp) / "asset.bin"
            result = download(
                url,
                destination,
                _sha(body),
                attempts=3,
                sleep=lambda _seconds: None,
            )
            self.assertEqual(result, destination)
            self.assertEqual(destination.read_bytes(), body)
            self.assertFalse((Path(tmp) / "asset.bin.part").exists())
        self.assertEqual(server.calls, 2)
        self.assertEqual(
            server.requests[1].get("Range"), f"bytes={len(body) // 2}-"
        )

    def test_preexisting_part_resumes_instead_of_restarting(self):
        body = b"partial-download" * 2000
        server, url = self._serve(body)
        with TemporaryDirectory() as tmp:
            destination = Path(tmp) / "asset.bin"
            part = Path(tmp) / "asset.bin.part"
            split = 7000
            part.write_bytes(body[:split])
            download(url, destination, _sha(body), attempts=1)
            self.assertEqual(destination.read_bytes(), body)
            self.assertFalse(part.exists())
        self.assertEqual(server.calls, 1)
        self.assertEqual(server.requests[0].get("Range"), f"bytes={split}-")

    def test_persistent_truncation_keeps_a_resumable_partial(self):
        body = b"persistent-truncation" * 5000
        server, url = self._serve(body, always_truncate=True)
        with TemporaryDirectory() as tmp:
            destination = Path(tmp) / "asset.bin"
            part = Path(tmp) / "asset.bin.part"
            with self.assertRaises(DownloadError) as caught:
                download(
                    url,
                    destination,
                    _sha(body),
                    attempts=2,
                    sleep=lambda _seconds: None,
                )
            self.assertIn("interrupted", str(caught.exception))
            self.assertIn("kept", str(caught.exception))
            self.assertFalse(destination.exists())
            self.assertTrue(part.is_file())
            self.assertGreater(part.stat().st_size, 0)
        self.assertEqual(server.calls, 2)

    def test_wrong_checksum_removes_the_damaged_partial(self):
        body = b"wrong" * 10000
        server, url = self._serve(body)
        with TemporaryDirectory() as tmp:
            destination = Path(tmp) / "asset.bin"
            part = Path(tmp) / "asset.bin.part"
            with self.assertRaises(DownloadError) as caught:
                download(
                    url,
                    destination,
                    _sha(b"expected"),
                    attempts=1,
                    sleep=lambda _seconds: None,
                )
            self.assertIn("SHA-256", str(caught.exception))
            self.assertFalse(destination.exists())
            self.assertFalse(part.exists())
        self.assertEqual(server.calls, 1)

    def test_complete_partial_with_a_416_is_verified_and_installed(self):
        body = b"already-complete" * 500
        server, url = self._serve(body)
        with TemporaryDirectory() as tmp:
            destination = Path(tmp) / "asset.bin"
            part = Path(tmp) / "asset.bin.part"
            part.write_bytes(body)
            download(url, destination, _sha(body), attempts=2)
            self.assertEqual(destination.read_bytes(), body)
            self.assertFalse(part.exists())
        self.assertEqual(server.calls, 1)

    def test_disk_full_is_clear_and_does_not_install(self):
        body = b"disk-full" * 1000
        server, url = self._serve(body)
        real_open = Path.open

        def no_space(path, *args, **kwargs):
            if path.name.endswith(".part"):
                raise OSError(errno.ENOSPC, "No space left on device")
            return real_open(path, *args, **kwargs)

        with TemporaryDirectory() as tmp:
            destination = Path(tmp) / "asset.bin"
            with patch.object(Path, "open", no_space):
                with self.assertRaises(DownloadError) as caught:
                    download(url, destination, _sha(body), attempts=1)
            self.assertIn("disk space", str(caught.exception))
            self.assertIn("partial", str(caught.exception))
            self.assertFalse(destination.exists())
        self.assertEqual(server.calls, 1)

    def test_existing_valid_destination_is_not_downloaded_again(self):
        body = b"already-there"
        server, url = self._serve(body)
        with TemporaryDirectory() as tmp:
            destination = Path(tmp) / "asset.bin"
            destination.write_bytes(body)
            download(url, destination, _sha(body), attempts=1)
            self.assertEqual(destination.read_bytes(), body)
        self.assertEqual(server.calls, 0)

    def test_transient_server_error_is_retried(self):
        body = b"retry-me" * 1000
        server, url = self._serve(body, fail_status=503)
        with TemporaryDirectory() as tmp:
            destination = Path(tmp) / "asset.bin"
            download(
                url,
                destination,
                _sha(body),
                attempts=3,
                sleep=lambda _seconds: None,
            )
            self.assertEqual(destination.read_bytes(), body)
        self.assertEqual(server.calls, 2)


class ShellBootstrapTests(unittest.TestCase):
    """Exercise the shell bootstrap itself, not just the shared downloader."""

    @unittest.skipUnless(os.name == "posix", "the shell bootstrap is POSIX-only")
    def test_bootstrap_resumes_a_truncated_runtime_archive(self):
        if not shutil.which("curl") or not shutil.which("sha256sum"):
            self.skipTest("curl and sha256sum are needed for the shell test")

        payload = b"#!/bin/sh\nexit 0\n"
        archive_bytes = io.BytesIO()
        with tarfile.open(fileobj=archive_bytes, mode="w:gz") as archive:
            info = tarfile.TarInfo("python/bin/python3")
            info.size = len(payload)
            info.mode = 0o755
            archive.addfile(info, io.BytesIO(payload))
        body = archive_bytes.getvalue()

        server, url = self._serve_runtime(body)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            launch = root / "launch"
            launch.mkdir()
            shutil.copy2(
                Path(__file__).resolve().parent.parent / "launch" / "bootstrap.sh",
                launch / "bootstrap.sh",
            )
            expected_tree = root / "expected-tree" / "python" / "bin"
            expected_tree.mkdir(parents=True)
            expected_python = expected_tree / "python3"
            expected_python.write_bytes(payload)
            expected_python.chmod(0o755)
            env = {
                **os.environ,
                "OFFGRID_RUNTIME_URL": url,
                "OFFGRID_RUNTIME_SHA256": hashlib.sha256(body).hexdigest(),
                "OFFGRID_RUNTIME_TREE_DIGEST": runtime_identity.tree_digest(
                    expected_tree.parent
                ).digest,
            }
            proc = subprocess.run(
                ["sh", str(launch / "bootstrap.sh")],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            runtime = root / "runtime" / "python" / "bin" / "python3"
            self.assertTrue(runtime.is_file())
            self.assertEqual(runtime.read_bytes(), payload)
            self.assertFalse((root / ".downloads" / "python-runtime.tar.gz").exists())
            self.assertFalse((root / ".downloads" / "python-runtime.tar.gz.part").exists())
        self.assertGreaterEqual(server.calls, 2)
        self.assertTrue(any(request.get("Range") for request in server.requests[1:]))

    def _serve_runtime(self, body):
        server = _Server(("127.0.0.1", 0), _RangeHandler)
        server.body = body
        server.calls = 0
        server.requests = []
        server.fail_first = True
        server.fail_status = 0
        server.always_truncate = False
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server, f"http://127.0.0.1:{server.server_address[1]}/runtime.tar.gz"


if __name__ == "__main__":
    unittest.main()
