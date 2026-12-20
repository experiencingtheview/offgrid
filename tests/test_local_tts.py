"""Tests for checked local reply speech on Termux and Studio."""

import base64
import hashlib
import io
import os
import stat
import sys
import tarfile
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

from offgrid import local_tts

REPO_ROOT = Path(__file__).resolve().parents[1]
SETUP = REPO_ROOT / "scripts" / "termux_voice_setup.sh"


def wav_bytes(samples=None, rate=16000):
    samples = samples or [0.0, 0.25, -0.25, 0.0]
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(rate)
        target.writeframes(b"".join(int(value * 32767).to_bytes(2, "little", signed=True) for value in samples))
    return buffer.getvalue()


def quiet_env():
    values = dict(os.environ)
    for name in ("OFFGRID_TTS_COMMAND", "OFFGRID_TTS_ENGINE", "OFFGRID_TTS_MODEL_DIR"):
        values.pop(name, None)
    return mock.patch.dict(os.environ, values, clear=True)


class LocalTTSEngineTests(unittest.TestCase):
    def test_mock_mode_returns_valid_wav_and_writes_atomically(self):
        with tempfile.TemporaryDirectory() as tmp, quiet_env():
            target = Path(tmp) / "reply.wav"
            data = local_tts.synthesize_wav("**Hello** from the phone", out_path=target, mock=True)
            self.assertTrue(data.startswith(b"RIFF"))
            self.assertEqual(target.read_bytes(), data)
            self.assertEqual(sorted(path.name for path in Path(tmp).iterdir()), ["reply.wav"])
            with wave.open(io.BytesIO(data), "rb") as source:
                self.assertEqual(source.getnchannels(), 1)
                self.assertEqual(source.getsampwidth(), 2)
                self.assertGreater(source.getnframes(), 0)
            self.assertEqual(
                local_tts.tts_health(mock=True),
                {
                    "ok": True,
                    "backend": "mock",
                    "detail": "returns a fixed test tone; no model is loaded",
                },
            )

    def test_command_engine_gets_cleaned_text_on_stdin_not_in_argv(self):
        with tempfile.TemporaryDirectory() as tmp, quiet_env():
            root = Path(tmp)
            script = root / "speak.py"
            marker = "secret-marker-text"
            script.write_text(
                "import sys, wave, io\n"
                "if any(%r in part.lower() for part in sys.argv):\n"
                "    raise SystemExit('text leaked into argv')\n"
                "text = sys.stdin.read()\n"
                "if %r not in text.lower():\n"
                "    raise SystemExit('missing stdin text')\n"
                "if 'do not read' in text.lower():\n"
                "    raise SystemExit('code block reached engine')\n"
                "with wave.open(sys.argv[1], 'wb') as out:\n"
                "    out.setnchannels(1); out.setsampwidth(2); out.setframerate(16000)\n"
                "    out.writeframes(b'\\x01\\x00' * 16)\n" % (marker, marker),
                encoding="utf-8",
            )
            template = '"%s" "%s" {out}' % (
                Path(sys.executable).as_posix(),
                script.as_posix(),
            )
            status = local_tts.tts_health(command=template, which=lambda name: sys.executable)
            self.assertTrue(status["ok"], status)
            self.assertEqual(status["backend"], "command")
            raw = (
                "## Result\n"
                "- **%s** is ready.\n\n"
                "```python\nprint('do not read this')\n```\n"
            ) % marker
            data = local_tts.synthesize_wav(raw, command=template, out_path=root / "out.wav")
            self.assertTrue(data.startswith(b"RIFF"))
            self.assertEqual((root / "out.wav").read_bytes(), data)

    def test_command_engine_can_write_wav_to_stdout(self):
        with tempfile.TemporaryDirectory() as tmp, quiet_env():
            script = Path(tmp) / "stdout_speak.py"
            data = wav_bytes()
            script.write_text(
                "import sys, base64\n"
                "sys.stdin.read()\n"
                "sys.stdout.buffer.write(base64.b64decode(%r))\n" % (base64.b64encode(data).decode("ascii")),
                encoding="utf-8",
            )
            template = '"%s" "%s"' % (
                Path(sys.executable).as_posix(),
                script.as_posix(),
            )
            result = local_tts.synthesize_wav("hello", command=template)
            self.assertEqual(result, data)

    def test_command_text_placeholder_is_refused_and_missing_engine_is_honest(self):
        with tempfile.TemporaryDirectory() as tmp, quiet_env():
            bad_health = local_tts.tts_health(
                command="say {text}", which=lambda name: "/bin/echo"
            )
            self.assertFalse(bad_health["ok"])
            self.assertIn("{text}", bad_health["detail"])
            with self.assertRaises(local_tts.LocalTTSError) as error:
                local_tts.synthesize_wav("hello", command="say {text}")
            self.assertEqual(error.exception.status, 400)
            status = local_tts.tts_health(tmp)
            self.assertFalse(status["ok"])
            self.assertEqual(status["backend"], "unconfigured")
            self.assertIn("termux_voice_setup.sh --tts-model", status["detail"])
            with self.assertRaises(local_tts.LocalTTSError) as error:
                local_tts.synthesize_wav("hello", model_dir=tmp)
            self.assertEqual(error.exception.status, 503)
            missing = local_tts.tts_health(command="missing-speech-bin", which=lambda name: None)
            self.assertFalse(missing["ok"])
            self.assertIn("missing-speech-bin", missing["detail"])

    def test_command_failure_and_invalid_wav_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp, quiet_env():
            script = Path(tmp) / "bad.py"
            script.write_text(
                "import sys\n"
                "if sys.argv[1] == 'fail':\n"
                "    sys.stderr.write('engine exploded\\n'); raise SystemExit(3)\n"
                "sys.stdin.read(); sys.stdout.write('not wav')\n",
                encoding="utf-8",
            )
            base = '"%s" "%s" ' % (Path(sys.executable).as_posix(), script.as_posix())
            with self.assertRaises(local_tts.LocalTTSError) as error:
                local_tts.synthesize_wav("hello", command=base + "fail")
            self.assertEqual(error.exception.status, 503)
            self.assertIn("engine exploded", str(error.exception))
            with self.assertRaises(local_tts.LocalTTSError) as error:
                local_tts.synthesize_wav("hello", command=base + "bad")
            self.assertIn("valid WAV", str(error.exception))

    def test_text_cleanup_and_length_limits(self):
        with tempfile.TemporaryDirectory() as tmp, quiet_env():
            script = Path(tmp) / "capture.py"
            captured = Path(tmp) / "stdin.txt"
            script.write_text(
                "import sys\n"
                "open(%r, 'w', encoding='utf-8').write(sys.stdin.read())\n"
                "sys.stdout.buffer.write(%r)\n"
                % (captured.as_posix(), wav_bytes()),
                encoding="utf-8",
            )
            template = '"%s" "%s"' % (Path(sys.executable).as_posix(), script.as_posix())
            local_tts.synthesize_wav("## Title\n\nUse **bold** and `code`.", command=template)
            spoken = captured.read_text(encoding="utf-8")
            self.assertIn("Title", spoken)
            self.assertNotIn("**", spoken)
            self.assertNotIn("`", spoken)
            with self.assertRaises(local_tts.LocalTTSError) as error:
                local_tts.synthesize_wav("x" * (local_tts.MAX_TTS_INPUT_CHARS + 1), command=template)
            self.assertEqual(error.exception.status, 400)
            with self.assertRaises(local_tts.LocalTTSError) as error:
                local_tts.synthesize_wav("   \n\t ", command=template)
            self.assertEqual(error.exception.status, 400)
            # Code-only replies keep the spoken note instead of leaking code.
            code_only = local_tts.synthesize_wav("```\nonly code\n```", command=template)
            self.assertTrue(code_only.startswith(b"RIFF"))
            with self.assertRaises(local_tts.LocalTTSError) as error:
                local_tts.synthesize_wav(123, command=template)
            self.assertEqual(error.exception.status, 400)

    def test_sherpa_engine_loads_lazily_and_makes_wav(self):
        with tempfile.TemporaryDirectory() as tmp, quiet_env():
            root = Path(tmp)
            model_dir = root / "tts"
            model_dir.mkdir()
            (model_dir / "en_US-amy-low.onnx").write_bytes(b"onnx")
            (model_dir / "tokens.txt").write_text("t 1\n", encoding="utf-8")
            (model_dir / "lexicon-en-us.txt").write_text("hello h ɛ l oʊ\n", encoding="utf-8")
            (root / "sherpa_onnx.py").write_text(
                "class OfflineTtsVitsModelConfig:\n"
                "    def __init__(self, **kwargs): self.kwargs = kwargs\n"
                "class OfflineTtsModelConfig:\n"
                "    def __init__(self, **kwargs): self.kwargs = kwargs\n"
                "class OfflineTtsConfig:\n"
                "    def __init__(self, **kwargs): self.kwargs = kwargs\n"
                "    def validate(self): return True\n"
                "class _Audio:\n"
                "    sample_rate = 22050\n"
                "    samples = [0.0, 0.5, -0.5, 0.25]\n"
                "class OfflineTts:\n"
                "    def __init__(self, config): self.config = config\n"
                "    def generate(self, text, sid=0, speed=1.0):\n"
                "        self.text = text\n"
                "        return _Audio()\n",
                encoding="utf-8",
            )
            local_tts._sherpa_cache.clear()
            sys.path.insert(0, str(root))
            try:
                status = local_tts.tts_health(model_dir)
                self.assertTrue(status["ok"], status)
                self.assertEqual(status["backend"], "sherpa-onnx")
                data = local_tts.synthesize_wav("hello", model_dir=model_dir)
            finally:
                sys.path.remove(str(root))
                sys.modules.pop("sherpa_onnx", None)
                local_tts._sherpa_cache.clear()
            with wave.open(io.BytesIO(data), "rb") as source:
                self.assertEqual(source.getframerate(), 22050)
                self.assertEqual(source.getnframes(), 4)
            self.assertTrue(data.startswith(b"RIFF"))


class LocalTTSDownloadTests(unittest.TestCase):
    def test_sha256_pin_must_be_valid_and_must_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            payload = Path(tmp) / "model.bin"
            payload.write_bytes(b"speech model bytes")
            digest = hashlib.sha256(payload.read_bytes()).hexdigest()
            self.assertEqual(local_tts.verify_sha256(payload, digest), digest)
            self.assertEqual(local_tts.verify_sha256(payload, "sha256:" + digest.upper()), digest)
            with self.assertRaises(local_tts.LocalTTSError) as error:
                local_tts.verify_sha256(payload, "0" * 64)
            self.assertIn("checksum mismatch", str(error.exception))
            with self.assertRaises(local_tts.LocalTTSError) as error:
                local_tts.verify_sha256(payload, "")
            self.assertEqual(error.exception.status, 400)
            with self.assertRaises(local_tts.LocalTTSError) as error:
                local_tts.verify_sha256(payload, "not-a-sha256")
            self.assertEqual(error.exception.status, 400)

    def test_download_verified_accepts_match_and_refuses_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = b"fake model archive contents"
            digest = hashlib.sha256(payload).hexdigest()

            def fake_fetch(url, destination, limit):
                destination.write_bytes(payload)

            target = root / "downloaded.bin"
            local_tts.download_verified("https://example.test/model", target, digest, fetch=fake_fetch)
            self.assertEqual(target.read_bytes(), payload)
            self.assertEqual([path.name for path in root.iterdir()], ["downloaded.bin"])

            rejected = root / "rejected.bin"
            with self.assertRaises(local_tts.LocalTTSError) as error:
                local_tts.download_verified(
                    "https://example.test/model", rejected, "f" * 64, fetch=fake_fetch
                )
            self.assertIn("checksum mismatch", str(error.exception))
            self.assertFalse(rejected.exists())
            self.assertEqual([path.name for path in root.iterdir()], ["downloaded.bin"])

            with self.assertRaises(local_tts.LocalTTSError) as error:
                local_tts.download_verified(
                    "https://example.test/model", root / "unpinned.bin", ""
                )
            self.assertEqual(error.exception.status, 400)

    def test_safe_extract_refuses_links_and_path_escapes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            safe = root / "safe.tar.bz2"
            with tarfile.open(safe, "w:bz2") as archive:
                info = tarfile.TarInfo("pkg/hello.txt")
                data = b"hello"
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
            dest = root / "out"
            local_tts.safe_extract_archive(safe, dest)
            self.assertEqual((dest / "pkg" / "hello.txt").read_bytes(), data)

            bad = root / "bad.tar.bz2"
            with tarfile.open(bad, "w:bz2") as archive:
                info = tarfile.TarInfo("../escape.txt")
                info.size = 1
                archive.addfile(info, io.BytesIO(b"x"))
            with self.assertRaises(local_tts.LocalTTSError):
                local_tts.safe_extract_archive(bad, root / "bad-out")
            self.assertFalse((root / "escape.txt").exists())

            link = root / "link.tar.bz2"
            with tarfile.open(link, "w:bz2") as archive:
                info = tarfile.TarInfo("pkg/link")
                info.type = tarfile.SYMTYPE
                info.linkname = "/etc/passwd"
                archive.addfile(info)
            with self.assertRaises(local_tts.LocalTTSError):
                local_tts.safe_extract_archive(link, root / "link-out")

    def test_install_model_verifies_archive_and_lexicon_and_copies_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "model.tar.bz2"
            with tarfile.open(archive, "w:bz2") as bundle:
                for name, data in (
                    ("voice/en_US-test.onnx", b"model"),
                    ("voice/tokens.txt", b"tokens"),
                    ("voice/espeak-ng-data/en_dict", b"dict"),
                ):
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    bundle.addfile(info, io.BytesIO(data))
            lexicon = root / "lexicon-en-us.txt"
            lexicon.write_text("hello h ɛ l oʊ\n", encoding="utf-8")
            archive_sha = hashlib.sha256(archive.read_bytes()).hexdigest()
            lexicon_sha = hashlib.sha256(lexicon.read_bytes()).hexdigest()
            model = local_tts.TTSModel(
                id="test-voice",
                archive_url="https://example.test/model.tar.bz2",
                archive_sha256=archive_sha,
                archive_size=archive.stat().st_size,
                lexicon_url="https://example.test/lexicon.txt",
                lexicon_sha256=lexicon_sha,
                lexicon_size=lexicon.stat().st_size,
                model_file="en_US-test.onnx",
                tokens_file="tokens.txt",
                lexicon_file="lexicon-en-us.txt",
            )
            dest = root / "installed"
            with mock.patch.dict(local_tts.TTS_MODELS, {"test-voice": model}):
                with mock.patch.object(local_tts, "tts_health", return_value={"ok": True}):
                    result = local_tts.install_model(
                        "test-voice",
                        dest,
                        archive_path=archive,
                        lexicon_path=lexicon,
                    )
                self.assertTrue(result["installed"])
                self.assertTrue(result["ok"])
                for name in ("en_US-test.onnx", "tokens.txt", "lexicon-en-us.txt"):
                    self.assertTrue((dest / name).is_file(), name)
                self.assertTrue((dest / "espeak-ng-data" / "en_dict").is_file())
                self.assertIn('"archive_sha256"', (dest / "model.json").read_text(encoding="utf-8"))
                wrong = root / "wrong.txt"
                wrong.write_bytes(b"tampered")
                with self.assertRaises(local_tts.LocalTTSError):
                    local_tts.install_model(
                        "test-voice",
                        root / "rejected",
                        archive_path=archive,
                        lexicon_path=wrong,
                    )
                self.assertFalse((root / "rejected" / "en_US-test.onnx").exists())

    @unittest.skipUnless(os.name == "posix", "POSIX mode bits only")
    def test_install_model_keeps_existing_parent_mode_outside_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "model.tar.bz2"
            with tarfile.open(archive, "w:bz2") as bundle:
                for name, data in (
                    ("voice/en_US-test.onnx", b"model"),
                    ("voice/tokens.txt", b"tokens"),
                ):
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    bundle.addfile(info, io.BytesIO(data))
            lexicon = root / "lexicon-en-us.txt"
            lexicon.write_text("hello h e l o\n", encoding="utf-8")
            model = local_tts.TTSModel(
                id="test-parent",
                archive_url="https://example.test/model.tar.bz2",
                archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
                archive_size=archive.stat().st_size,
                lexicon_url="https://example.test/lexicon.txt",
                lexicon_sha256=hashlib.sha256(lexicon.read_bytes()).hexdigest(),
                lexicon_size=lexicon.stat().st_size,
                model_file="en_US-test.onnx",
                tokens_file="tokens.txt",
                lexicon_file="lexicon-en-us.txt",
            )
            parent = root / "models"
            parent.mkdir()
            parent.chmod(0o755)
            dest = parent / "tts"
            with mock.patch.dict(local_tts.TTS_MODELS, {"test-parent": model}):
                with mock.patch.object(local_tts, "tts_health", return_value={"ok": True}):
                    result = local_tts.install_model(
                        "test-parent",
                        dest,
                        archive_path=archive,
                        lexicon_path=lexicon,
                    )
            self.assertTrue(result["installed"])
            self.assertEqual(stat.S_IMODE(parent.stat().st_mode), 0o755)
            self.assertEqual(stat.S_IMODE(dest.stat().st_mode), 0o700)

    def test_catalog_and_setup_script_share_the_pinned_model_constants(self):
        model = local_tts.catalog()
        self.assertEqual(len(model.archive_sha256), 64)
        self.assertEqual(len(model.lexicon_sha256), 64)
        script = SETUP.read_text(encoding="utf-8")
        for expected in (
            model.archive_url.rsplit("/", 1)[-1],
            model.archive_sha256,
            model.lexicon_sha256,
            "lexicon-en-us.txt",
            "--tts-model",
            "sha256",
            "tarfile.open",
            "tokens.txt",
        ):
            self.assertIn(expected, script)


if __name__ == "__main__":
    unittest.main()
