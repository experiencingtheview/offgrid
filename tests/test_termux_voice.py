"""Tests for the loopback local voice bridge and its Studio wiring."""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BRIDGE = REPO_ROOT / "scripts" / "termux_voice.py"
SETUP = REPO_ROOT / "scripts" / "termux_voice_setup.sh"


class VoiceBridgeTests(unittest.TestCase):
    def start_bridge(self, *args, env=None):
        process = subprocess.Popen(
            [sys.executable, str(BRIDGE), "--port", "0", *args],
            cwd=REPO_ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(self.stop_bridge, process)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            line = process.stdout.readline()
            if not line:
                break
            match = re.search(r"http://127\.0\.0\.1:(\d+)", line)
            if match:
                return process, int(match.group(1))
        stderr = ""
        if process.poll() is None:
            process.terminate()
        try:
            _, stderr = process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
        self.fail("the bridge did not start: " + stderr)

    def stop_bridge(self, process):
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        for stream in (process.stdout, process.stderr):
            if stream and not stream.closed:
                stream.close()

    def request(self, port, path, data=None, headers=None, method=None):
        url = "http://127.0.0.1:%d%s" % (port, path)
        request = urllib.request.Request(
            url,
            data=data,
            method=method or ("GET" if data is None else "POST"),
        )
        if data is not None:
            request.add_header("Content-Type", "audio/wav")
        for name, value in (headers or {}).items():
            request.add_header(name, value)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            try:
                return error.code, json.loads(error.read().decode("utf-8"))
            finally:
                error.close()

    def run_bridge(self, *args):
        return subprocess.run(
            [sys.executable, str(BRIDGE), *args],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_mock_health_and_transcript(self):
        _, port = self.start_bridge("--mock")

        status, payload = self.request(port, "/health")
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["backend"], "mock")
        self.assertTrue(payload["wake"]["ok"])
        self.assertEqual(payload["wake"]["backend"], "mock")

        status, payload = self.request(port, "/transcribe", b"RIFF-not-checked-in-mock")
        self.assertEqual(status, 200)
        self.assertEqual(payload["text"], "what is two plus two")
        self.assertEqual(payload["backend"], "mock")

    def test_mock_wake_session_detects_and_ends(self):
        _, port = self.start_bridge("--mock")
        status, payload = self.request(port, "/wake/start", b"")
        self.assertEqual(status, 200)
        self.assertEqual(payload["backend"], "mock")
        session = payload["id"]
        self.assertTrue(session)

        status, payload = self.request(
            port,
            "/wake/chunk",
            b"\x00\x00" * 1600,
            {
                "Content-Type": "application/octet-stream",
                "X-Offgrid-Wake": session,
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(payload["keyword"], "hey offgrid")
        self.assertEqual(payload["backend"], "mock")

        status, _ = self.request(
            port,
            "/wake/chunk",
            b"\x00\x00" * 1600,
            {
                "Content-Type": "application/octet-stream",
                "X-Offgrid-Wake": session,
            },
        )
        self.assertEqual(status, 404)

        status, payload = self.request(
            port, "/wake/end", b"", {"X-Offgrid-Wake": session}
        )
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])

    def test_wake_session_header_is_required(self):
        _, port = self.start_bridge("--mock")
        status, payload = self.request(port, "/wake/chunk", b"\x00\x00")
        self.assertEqual(status, 400)
        self.assertIn("session", payload["error"])
        status, payload = self.request(port, "/wake/end", b"")
        self.assertEqual(status, 400)
        self.assertIn("session", payload["error"])

    def test_real_wake_path_uses_the_keyword_spotter_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "model"
            wake = Path(tmp) / "wake"
            model.mkdir()
            wake.mkdir()
            for name in ("tokens.txt", "encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx"):
                (model / name).write_bytes(b"")
            for name in ("tokens.txt", "encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx"):
                (wake / name).write_bytes(b"")
            (wake / "keywords.txt").write_text("▁HE Y ▁OF F G RI D\n", encoding="utf-8")
            (Path(tmp) / "sherpa_onnx.py").write_text(
                """class Stream:
    def __init__(self):
        self.result = ""
        self.samples = 0

    def accept_waveform(self, sample_rate, samples):
        if sample_rate != 16000 or not samples:
            raise AssertionError("expected 16 kHz samples")
        self.samples += len(samples)


class KeywordSpotter:
    def __init__(self, **kwargs):
        if not kwargs.get("keywords_file"):
            raise AssertionError("missing keywords_file")
        self.kwargs = kwargs

    def create_stream(self):
        return Stream()

    def is_ready(self, stream):
        return True

    def decode_stream(self, stream):
        stream.result = "hey offgrid"

    def get_result(self, stream):
        return stream.result

    def reset_stream(self, stream):
        stream.result = ""


class OfflineRecognizer:
    @classmethod
    def from_transducer(cls, **kwargs):
        return cls()

    def create_stream(self):
        return Stream()

    def decode_stream(self, stream):
        stream.result = "fake transcript"
""",
                encoding="utf-8",
            )
            env = dict(os.environ)
            env["PYTHONPATH"] = tmp + (
                os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
            )
            _, port = self.start_bridge(
                "--model-dir", str(model), "--wake-model-dir", str(wake), env=env
            )
            status, payload = self.request(port, "/health")
            self.assertEqual(status, 200)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["wake"]["backend"], "sherpa-onnx")

            status, payload = self.request(port, "/wake/start", b"")
            self.assertEqual(status, 200)
            self.assertEqual(payload["backend"], "sherpa-onnx")
            session = payload["id"]
            status, payload = self.request(
                port,
                "/wake/chunk",
                b"\x00\x00",
                {
                    "Content-Type": "application/octet-stream",
                    "X-Offgrid-Wake": session,
                },
            )
            self.assertEqual(status, 200)
            self.assertEqual(payload["keyword"], "hey offgrid")

    def test_missing_model_is_reported_and_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, port = self.start_bridge("--model-dir", tmp, "--wake-model-dir", tmp)

            status, payload = self.request(port, "/health")
            self.assertEqual(status, 200)
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["backend"], "unconfigured")
            self.assertFalse(payload["wake"]["ok"])
            self.assertEqual(payload["wake"]["backend"], "unconfigured")

            status, payload = self.request(port, "/transcribe", b"RIFF")
            self.assertEqual(status, 503)
            self.assertFalse(payload["ok"])

            status, payload = self.request(port, "/wake/start", b"")
            self.assertEqual(status, 503)
            self.assertFalse(payload["ok"])

    def test_wake_check_cli_in_mock_and_real_mode(self):
        result = self.run_bridge("--check-wake", "--mock")
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["backend"], "mock")

        with tempfile.TemporaryDirectory() as tmp:
            result = self.run_bridge("--check-wake", "--wake-model-dir", tmp)
            self.assertEqual(result.returncode, 1)
            payload = json.loads(result.stdout)
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["backend"], "unconfigured")

    def test_write_wake_keywords_from_tokens(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "model"
            model.mkdir()
            (model / "tokens.txt").write_text(
                "\n".join(
                    [
                        "▁HE 1",
                        "Y 2",
                        "▁OF 3",
                        "F 4",
                        "G 5",
                        "RI 6",
                        "D 7",
                        "▁S 8",
                        "I 9",
                        "▁S I RI 10",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            output = Path(tmp) / "keywords.txt"
            result = self.run_bridge(
                "--write-wake-keywords",
                "hey offgrid",
                "--wake-model-dir",
                str(model),
                "--wake-keywords",
                str(output),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(output.read_text(encoding="utf-8").strip(), "▁HE Y ▁OF F G RI D")

    def test_write_wake_keywords_rejects_unknown_piece(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "model"
            model.mkdir()
            (model / "tokens.txt").write_text("▁HE 1\nY 2\n", encoding="utf-8")
            result = self.run_bridge(
                "--write-wake-keywords",
                "hey computer",
                "--wake-model-dir",
                str(model),
                "--wake-keywords",
                str(Path(tmp) / "keywords.txt"),
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("cannot build", result.stderr)

    def test_setup_downloads_the_small_english_wake_model(self):
        script = SETUP.read_text(encoding="utf-8")
        for expected in (
            "sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01",
            "f170013b4716e41b62b9bfd809687c207cef798ef9bc6534d524e17af9b6561a",
            "--wake-model",
            "keywords.txt",
            "hey offgrid",
            "tarfile.open",
            "extractall",
            "sha256",
            "termux_voice_env.sh",
        ):
            self.assertIn(expected, script)


class VoiceLoaderTests(unittest.TestCase):
    @unittest.skipUnless(os.name != "nt", "needs a POSIX shell")
    def test_voice_helper_exports_the_private_sherpa_library_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            library = root / "site-packages"
            (library / "sherpa_onnx" / "lib").mkdir(parents=True)
            fake_python = root / "python"
            fake_python.write_text(
                '#!/bin/sh\n'
                'if [ "$1" = "-c" ]; then\n'
                '  printf "%s\\n" "$FAKE_PURELIB"\n'
                '  exit 0\n'
                'fi\n'
                'printf "%s\\n" "${LD_LIBRARY_PATH:-}"\n',
                encoding="utf-8",
            )
            fake_python.chmod(0o755)
            env = os.environ.copy()
            env.update(
                OFFGRID_VOICE_PYTHON=str(fake_python),
                FAKE_PURELIB=str(library),
                LD_LIBRARY_PATH="",
            )
            result = subprocess.run(
                ["sh", str(REPO_ROOT / "scripts" / "termux_voice.sh"), "--check"],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                result.stdout.strip(), str(library / "sherpa_onnx" / "lib")
            )


class VoiceBrowserTests(unittest.TestCase):
    def test_browser_has_a_local_talk_path(self):
        script = (REPO_ROOT / "offgrid" / "web" / "offgrid-voice.js").read_text(
            encoding="utf-8"
        )
        for expected in (
            "offgrid-voice-local",
            "LOCAL_STT_URL",
            "MediaRecorder",
            "getUserMedia",
            "audio/wav",
            "termux_voice.sh",
            "canLocalTalk",
            "localSession",
            "Local talk ready",
        ):
            self.assertIn(expected, script)

    def test_browser_has_a_local_wake_path_and_chrome_fallback(self):
        script = (REPO_ROOT / "offgrid" / "web" / "offgrid-voice.js").read_text(
            encoding="utf-8"
        )
        for expected in (
            "offgrid-voice-wake",
            "Local wake",
            "LOCAL_WAKE_START",
            "LOCAL_WAKE_CHUNK",
            "LOCAL_WAKE_END",
            "X-Offgrid-Wake",
            "application/octet-stream",
            "createScriptProcessor",
            "downsampleWake",
            "startLocalWake",
            "stopLocalWake",
            "!health.ok",
            "!active && !wakeActive",
            "Chrome speech stays the fallback",
            "SpeechRecognition",
            "Start listening",
        ):
            self.assertIn(expected, script)

    def test_wake_detection_starts_local_talk(self):
        script = (REPO_ROOT / "offgrid" / "web" / "offgrid-voice.js").read_text(
            encoding="utf-8"
        )
        self.assertIn("Wake word heard:", script)
        self.assertIn("startLocalTalk();", script)
        self.assertIn("stopLocalWake(true);", script)


if __name__ == "__main__":
    unittest.main()
