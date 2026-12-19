"""Tests for the local reply-speech endpoint and voice helper setup."""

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
import wave
import io
from pathlib import Path

from offgrid import local_tts

REPO_ROOT = Path(__file__).resolve().parents[1]
BRIDGE = REPO_ROOT / "scripts" / "termux_voice.py"
VOICE_SH = REPO_ROOT / "scripts" / "termux_voice.sh"
SETUP = REPO_ROOT / "scripts" / "termux_voice_setup.sh"
VOICE_JS = REPO_ROOT / "offgrid" / "web" / "offgrid-voice.js"


def wav_is_valid(data):
    try:
        with wave.open(io.BytesIO(data), "rb") as source:
            return (
                source.getnchannels() == 1
                and source.getsampwidth() == 2
                and source.getframerate() > 0
                and source.getnframes() > 0
            )
    except (EOFError, wave.Error, ValueError):
        return False


class TTSBridgeTests(unittest.TestCase):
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

    def request(self, port, path, body=None, content_type="application/json", headers=None):
        data = None
        if body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            "http://127.0.0.1:%d%s" % (port, path),
            data=data,
            method="GET" if data is None else "POST",
        )
        if data is not None:
            request.add_header("Content-Type", content_type)
        for key, value in (headers or {}).items():
            request.add_header(key, value)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, response.headers, response.read()
        except urllib.error.HTTPError as error:
            try:
                return error.code, error.headers, error.read()
            finally:
                error.close()

    def json_request(self, port, path, body=None):
        status, headers, raw = self.request(port, path, body)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            payload = {}
        return status, payload, headers, raw

    def run_bridge(self, *args):
        return subprocess.run(
            [sys.executable, str(BRIDGE), *args],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_mock_health_lists_tts_and_tts_returns_wav(self):
        _, port = self.start_bridge("--mock")

        status, payload, _, _ = self.json_request(port, "/health")
        self.assertEqual(status, 200)
        self.assertTrue(payload["tts"]["ok"])
        self.assertEqual(payload["tts"]["backend"], "mock")

        status, payload, _, _ = self.json_request(port, "/")
        self.assertEqual(status, 200)
        self.assertIn("/tts", payload["endpoints"])

        status, headers, raw = self.request(port, "/tts", {"text": "**Hello** from Studio"})
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Content-Type"), "audio/wav")
        self.assertEqual(headers.get("Cache-Control"), "no-store")
        self.assertGreater(len(raw), 44)
        self.assertTrue(wav_is_valid(raw))

    def test_origins_are_limited_to_local_studio(self):
        _, port = self.start_bridge("--mock")
        status, headers, _ = self.request(
            port, "/health", headers={"Origin": "http://evil.example"}
        )
        self.assertEqual(status, 403)
        self.assertIsNone(headers.get("Access-Control-Allow-Origin"))
        status, headers, _ = self.request(
            port,
            "/tts",
            {"text": "blocked"},
            headers={"Origin": "http://evil.example"},
        )
        self.assertEqual(status, 403)
        origin = "http://127.0.0.1:8788"
        status, headers, _ = self.request(port, "/health", headers={"Origin": origin})
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Access-Control-Allow-Origin"), origin)
        self.assertEqual(headers.get("Vary"), "Origin")
        status, headers, _ = self.request(
            port, "/health", headers={"Origin": "http://localhost:8788"}
        )
        self.assertEqual(status, 200)
        self.assertNotEqual(headers.get("Access-Control-Allow-Origin"), "*")

    def test_tts_rejects_bad_json_missing_text_and_oversized_text(self):
        _, port = self.start_bridge("--mock")

        status, payload, _, _ = self.json_request(port, "/tts", b"not json")
        self.assertEqual(status, 400)
        self.assertIn("error", payload)

        status, payload, _, _ = self.json_request(port, "/tts", {"voice": "amy"})
        self.assertEqual(status, 400)
        self.assertIn("text", payload["error"])

        status, payload, _, _ = self.json_request(port, "/tts", {"text": 123})
        self.assertEqual(status, 400)

        status, payload, _, _ = self.json_request(
            port, "/tts", {"text": "x" * (local_tts.MAX_TTS_INPUT_CHARS + 1)}
        )
        self.assertEqual(status, 400)
        self.assertIn("too long", payload["error"])

        status, payload, _, _ = self.json_request(port, "/tts", {"text": "   \n\t "})
        self.assertEqual(status, 400)

    def test_tts_rejects_oversized_body(self):
        _, port = self.start_bridge("--mock")
        huge = b'{"text":"' + b"a" * (64 * 1024) + b'"}'
        status, payload, _, _ = self.json_request(port, "/tts", huge)
        self.assertEqual(status, 413)

    def test_command_engine_works_without_speech_to_text_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "speak.py"
            script.write_text(
                "import sys, wave\n"
                "sys.stdin.read()\n"
                "with wave.open(sys.argv[1], 'wb') as out:\n"
                "    out.setnchannels(1); out.setsampwidth(2); out.setframerate(16000)\n"
                "    out.writeframes(b'\\x01\\x00' * 16)\n",
                encoding="utf-8",
            )
            template = '"%s" "%s" {out}' % (
                Path(sys.executable).as_posix(),
                script.as_posix(),
            )
            _, port = self.start_bridge(
                "--model-dir", tmp,
                "--wake-model-dir", tmp,
                "--tts-model-dir", tmp,
                "--tts-command", template,
            )
            status, payload, _, _ = self.json_request(port, "/health")
            self.assertEqual(status, 200)
            self.assertFalse(payload["ok"])  # STT model is still missing
            self.assertTrue(payload["tts"]["ok"])
            self.assertEqual(payload["tts"]["backend"], "command")

            status, headers, raw = self.request(port, "/tts", {"text": "Hello local phone"})
            self.assertEqual(status, 200)
            self.assertEqual(headers.get("Content-Type"), "audio/wav")
            self.assertTrue(wav_is_valid(raw))

    def test_missing_tts_model_is_reported_and_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, port = self.start_bridge(
                "--model-dir", tmp,
                "--wake-model-dir", tmp,
                "--tts-model-dir", tmp,
            )
            status, payload, _, _ = self.json_request(port, "/health")
            self.assertEqual(status, 200)
            self.assertFalse(payload["tts"]["ok"])
            self.assertEqual(payload["tts"]["backend"], "unconfigured")

            status, payload, _, _ = self.json_request(port, "/tts", {"text": "hello"})
            self.assertEqual(status, 503)
            self.assertIn("tts", payload)
            self.assertIn("termux_voice_setup.sh --tts-model", payload["detail"])

    def test_check_tts_cli_mock_missing_and_command(self):
        result = self.run_bridge("--check-tts", "--mock")
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["backend"], "mock")

        with tempfile.TemporaryDirectory() as tmp:
            result = self.run_bridge("--check-tts", "--tts-model-dir", tmp)
            self.assertEqual(result.returncode, 1)
            payload = json.loads(result.stdout)
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["backend"], "unconfigured")


class TTSBrowserAndSetupTests(unittest.TestCase):
    def test_setup_has_pinned_tts_model_download_and_safe_extract(self):
        script = SETUP.read_text(encoding="utf-8")
        for expected in (
            "--tts-model",
            "OFFGRID_TTS_MODEL_DIR",
            "vits-piper-en_US-amy-low-int8.tar.bz2",
            "93070ac9fadf512e56c46bdd0c5d2ce96b424fdc4e683d560167410bd2c4df7d",
            "lexicon-en-us.txt",
            "8b67ae549a465eee78f92ecb74644ad90c3c58ce65f19c68baf85878a10ef73a",
            "checksum mismatch",
            "tarfile.open",
            "tokens.txt",
            "termux_voice.sh\" --check-tts",
        ):
            self.assertIn(expected, script)
        if os.name == "posix":
            result = subprocess.run(
                ["sh", "-n", str(SETUP)], capture_output=True, text=True, timeout=20
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            result = subprocess.run(
                ["sh", "-n", str(VOICE_SH)], capture_output=True, text=True, timeout=20
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_voice_launcher_supports_background_stop_and_status(self):
        script = VOICE_SH.read_text(encoding="utf-8")
        for expected in (
            "--background",
            "--stop",
            "--status",
            "--check",
            "helper.pid",
            "helper.log",
            "chmod 600",
        ):
            self.assertIn(expected, script)

    def test_browser_prefers_local_tts_and_falls_back_to_browser_speech(self):
        script = VOICE_JS.read_text(encoding="utf-8")
        for expected in (
            "LOCAL_TTS_URL",
            "/tts",
            "LOCAL_TTS_HEALTH",
            "speakLocalReply",
            "speakBrowserReply",
            "refreshLocalTts",
            "new Audio",
            "Using browser speech instead",
            "Browser speech stays the fallback",
            "stopLocalAudio",
            'JSON.stringify({ text: readable })',
            "speechSynthesis",
        ):
            self.assertIn(expected, script)


if __name__ == "__main__":
    unittest.main()
