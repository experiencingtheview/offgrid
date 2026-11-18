"""Offline voice input/output: discovery, cleanup, safe execution and config."""

import subprocess
import sys
import tempfile
import time
import unittest
import wave
from pathlib import Path
from unittest import mock

from offgrid.cli import build_parser, overrides_from
from offgrid.config import Config
from offgrid.ui import UI
from offgrid.voice import (
    NO_ENGINE_MESSAGE,
    NO_INPUT_MESSAGE,
    NO_MODEL_MESSAGE,
    VoiceEngine,
    VoiceInputEngine,
    VoiceRecorder,
    _record_audio,
    clean_for_speech,
    find_engine,
    find_input_engine,
    find_recorder,
    listen,
    model_engine_compatible,
    recognizer_for_model,
    speak,
    stt_model_setup_message,
)


def find_with(mapping):
    return lambda name: mapping.get(name)


class EngineDiscoveryTests(unittest.TestCase):
    def test_macos_uses_say_and_passes_a_voice_without_a_shell(self):
        engine = find_engine("Darwin", find_with({"say": "/usr/bin/say"}))

        self.assertIsNotNone(engine)
        self.assertEqual(engine.command(), ["/usr/bin/say"])
        self.assertEqual(engine.command("Samantha"), ["/usr/bin/say", "-v", "Samantha"])

    def test_linux_prefers_espeak_ng(self):
        engine = find_engine(
            "Linux",
            find_with({"espeak": "/usr/bin/espeak", "espeak-ng": "/usr/bin/espeak-ng"}),
        )

        self.assertEqual(engine.name, "espeak-ng")
        self.assertEqual(engine.command("en-us"), ["/usr/bin/espeak-ng", "-v", "en-us", "--stdin"])

    def test_linux_falls_back_to_espeak_then_festival(self):
        espeak = find_engine("Linux", find_with({"espeak": "/usr/bin/espeak"}))
        festival = find_engine("Linux", find_with({"festival": "/usr/bin/festival"}))

        self.assertEqual(espeak.command(), ["/usr/bin/espeak", "--stdin"])
        self.assertEqual(festival.command("ignored"), ["/usr/bin/festival", "--tts"])

    def test_windows_uses_sapi_and_an_environment_voice(self):
        engine = find_engine("Windows", find_with({"powershell": "C:/Windows/powershell.exe"}))

        self.assertEqual(engine.name, "Windows SAPI")
        self.assertEqual(engine.voice_env, "OFFGRID_SPEAK_VOICE")
        command = engine.command("Microsoft David Desktop")
        self.assertIn("System.Speech", " ".join(command))
        self.assertNotIn("Microsoft David Desktop", command)

    def test_no_engine_is_reported_clearly(self):
        self.assertIsNone(find_engine("Linux", find_with({})))
        self.assertIn("espeak-ng", NO_ENGINE_MESSAGE)


class SpeechCleanupTests(unittest.TestCase):
    def test_markdown_becomes_prose_and_code_is_skipped(self):
        raw = (
            "\x1b[31m## Result\x1b[0m\n\n"
            "- **Done** with [the guide](https://example.test/guide).\n\n"
            "```python\nprint('do not read this')\n```\n\n"
            "Run `pytest` next."
        )

        spoken = clean_for_speech(raw)

        self.assertIn("Result", spoken)
        self.assertIn("Done with the guide", spoken)
        self.assertIn("Code block omitted.", spoken)
        self.assertIn("Run pytest next.", spoken)
        self.assertNotIn("do not read this", spoken)
        self.assertNotIn("`", spoken)
        self.assertNotIn("\x1b", spoken)

    def test_long_reports_end_with_a_spoken_note(self):
        spoken = clean_for_speech("word " * 2000, max_chars=200)

        self.assertLess(len(spoken), 260)
        self.assertTrue(spoken.endswith("The rest was not read aloud."))


class SpeakTests(unittest.TestCase):
    def test_speak_pipes_clean_text_over_stdin(self):
        engine = VoiceEngine("test voice", "/bin/voice", (), ("-v",))
        calls = []

        def runner(command, **kwargs):
            calls.append((command, kwargs))
            return subprocess.CompletedProcess(command, 0, "", "")

        ok, message = speak(
            "## Done\n\n```\ncode\n```\n\nAll tests pass.",
            "Test Voice",
            engine=engine,
            runner=runner,
        )

        self.assertTrue(ok, message)
        command, kwargs = calls[0]
        self.assertEqual(command, ["/bin/voice", "-v", "Test Voice"])
        self.assertEqual(kwargs["input"], "Done\n\nCode block omitted.\n\nAll tests pass.")
        self.assertFalse(kwargs["shell"])
        self.assertEqual(kwargs["stderr"], subprocess.PIPE)

    def test_speak_uses_the_environment_for_a_windows_voice(self):
        engine = VoiceEngine(
            "Windows SAPI",
            "powershell",
            ("-NoProfile", "-Command", "script"),
            voice_env="OFFGRID_SPEAK_VOICE",
        )
        seen = {}

        def runner(command, **kwargs):
            seen.update(kwargs)
            return subprocess.CompletedProcess(command, 0, "", "")

        ok, _ = speak("Hello", "Microsoft Zira", engine=engine, runner=runner)

        self.assertTrue(ok)
        self.assertEqual(seen["env"]["OFFGRID_SPEAK_VOICE"], "Microsoft Zira")

    def test_speak_returns_the_engine_error(self):
        engine = VoiceEngine("test voice", "/bin/voice")

        def runner(command, **kwargs):
            return subprocess.CompletedProcess(command, 1, "", "voice not installed")

        ok, message = speak("Hello", engine=engine, runner=runner)

        self.assertFalse(ok)
        self.assertIn("voice not installed", message)

    def test_missing_engine_does_not_raise(self):
        ok, message = speak("Hello", system="Linux", which=find_with({}))

        self.assertFalse(ok)
        self.assertIn("no offline speech engine", message)


class VoiceInputTests(unittest.TestCase):
    def test_custom_command_returns_its_transcript(self):
        seen = []

        def runner(command, **kwargs):
            seen.append((command, kwargs))
            return subprocess.CompletedProcess(command, 0, "hello there\n", "")

        engine = VoiceInputEngine("custom", "command", command="/bin/stt --quiet")
        ok, text, message = listen(engine=engine, runner=runner)

        self.assertTrue(ok, message)
        self.assertEqual(text, "hello there")
        self.assertEqual(seen[0][0], ["/bin/stt", "--quiet"])
        self.assertFalse(seen[0][1]["shell"])

    def test_blank_audio_markers_are_not_sent_as_a_message(self):
        def runner(command, **kwargs):
            return subprocess.CompletedProcess(command, 0, "[BLANK_AUDIO]\n", "")

        engine = VoiceInputEngine("custom", "command", command="/bin/stt")
        ok, text, message = listen(engine=engine, runner=runner)

        self.assertTrue(ok, message)
        self.assertEqual(text, "")

    def test_custom_command_with_audio_placeholder_records_first(self):
        def runner(command, **kwargs):
            if command[0] == "/bin/rec":
                Path(command[1]).write_bytes(b"x" * 128)
                return subprocess.CompletedProcess(command, 0, "", "")
            return subprocess.CompletedProcess(command, 0, "from audio", "")

        engine = VoiceInputEngine(
            "custom", "command", command="/bin/stt --audio {audio}"
        )
        recorder = VoiceRecorder("fake recorder", "/bin/rec", ("{path}",))
        with mock.patch("offgrid.voice.find_recorder", return_value=recorder):
            ok, text, message = listen(
                engine=engine, runner=runner, seconds=2
            )

        self.assertTrue(ok, message)
        self.assertEqual(text, "from audio")

    def test_custom_command_without_a_recorder_fails_clearly(self):
        engine = VoiceInputEngine(
            "custom", "command", command="/bin/stt --audio {audio}"
        )
        with mock.patch("offgrid.voice.find_recorder", return_value=None):
            ok, text, message = listen(engine=engine, runner=lambda *a, **k: None)

        self.assertFalse(ok)
        self.assertEqual(text, "")
        self.assertIn("no local recorder", message)

    def test_windows_native_recognition_uses_sapi_and_a_timeout(self):
        engine = find_input_engine(
            "Windows", find_with({"powershell": "C:/Windows/powershell.exe"})
        )
        seen = {}

        def runner(command, **kwargs):
            seen.update(kwargs)
            seen["command"] = command
            return subprocess.CompletedProcess(command, 0, "open the door", "")

        ok, text, message = listen(engine=engine, seconds=7, runner=runner)

        self.assertTrue(ok, message)
        self.assertEqual(text, "open the door")
        self.assertIn("System.Speech", " ".join(seen["command"]))
        self.assertEqual(seen["env"]["OFFGRID_LISTEN_SECONDS"], "7")

    def test_whisper_uses_a_local_recording_and_model(self):
        def runner(command, **kwargs):
            if command[0] == "/bin/rec":
                Path(command[1]).write_bytes(b"x" * 128)
                return subprocess.CompletedProcess(command, 0, "", "")
            output_dir = Path(command[command.index("--output_dir") + 1])
            (output_dir / "speech.txt").write_text("hello from whisper", encoding="utf-8")
            return subprocess.CompletedProcess(command, 0, "", "")

        engine = VoiceInputEngine("Whisper", "whisper", "/bin/whisper")
        recorder = VoiceRecorder("fake recorder", "/bin/rec", ("{path}",))
        with mock.patch("offgrid.voice.find_recorder", return_value=recorder):
            ok, text, message = listen(
                engine=engine,
                model="tiny",
                language="en",
                runner=runner,
            )

        self.assertTrue(ok, message)
        self.assertEqual(text, "hello from whisper")

    def test_model_extension_selects_the_matching_local_engine(self):
        available = find_with(
            {"whisper": "/bin/whisper", "whisper-cli": "/bin/whisper-cli"}
        )

        self.assertEqual(
            find_input_engine("Linux", available, model="/models/base.pt").kind,
            "whisper",
        )
        self.assertEqual(
            find_input_engine("Linux", available, model="/models/base.bin").kind,
            "whisper_cpp",
        )

    def test_model_extension_requires_the_matching_recognizer(self):
        whisper_only = find_with({"whisper": "/bin/whisper"})
        cpp_only = find_with({"whisper-cli": "/bin/whisper-cli"})

        self.assertIsNone(
            find_input_engine("Linux", whisper_only, model="/models/base.bin")
        )
        self.assertIsNone(
            find_input_engine("Linux", whisper_only, model="/models/base.gguf")
        )
        self.assertIsNone(
            find_input_engine("Linux", cpp_only, model="/models/base.pt")
        )
        self.assertEqual(
            find_input_engine("Linux", whisper_only, model="/models/base.pt").kind,
            "whisper",
        )
        self.assertEqual(
            find_input_engine("Linux", cpp_only, model="/models/base.gguf").kind,
            "whisper_cpp",
        )

    def test_model_mismatch_explains_the_matching_setup(self):
        self.assertEqual(recognizer_for_model("/models/base.pt"), "whisper")
        self.assertEqual(recognizer_for_model("/models/base.bin"), "whisper_cpp")
        self.assertEqual(recognizer_for_model("/models/base.gguf"), "whisper_cpp")
        self.assertEqual(recognizer_for_model("tiny"), "")
        self.assertTrue(model_engine_compatible("tiny", "whisper"))
        self.assertFalse(model_engine_compatible("base.pt", "whisper_cpp"))

        whisper_message = stt_model_setup_message("base.pt", "whisper_cpp")
        self.assertIn("OpenAI Whisper", whisper_message)
        self.assertIn(".pt", whisper_message)
        self.assertIn("openai-whisper", whisper_message)
        self.assertIn("whisper.cpp", whisper_message)

        cpp_message = stt_model_setup_message("base.bin")
        self.assertIn("whisper.cpp", cpp_message)
        self.assertIn(".bin", cpp_message)
        self.assertIn("openai-whisper", cpp_message)

    def test_listen_refuses_a_mismatched_model_before_starting_an_engine(self):
        cases = (
            (
                VoiceInputEngine("OpenAI Whisper", "whisper", "/bin/whisper"),
                "/models/base.bin",
                "whisper.cpp",
            ),
            (
                VoiceInputEngine("whisper.cpp", "whisper_cpp", "/bin/whisper-cli"),
                "/models/base.pt",
                "OpenAI Whisper",
            ),
        )
        for engine, model, expected in cases:
            calls = []
            ok, text, message = listen(
                engine=engine,
                model=model,
                runner=lambda *args, **kwargs: calls.append((args, kwargs)),
            )
            self.assertFalse(ok)
            self.assertEqual(text, "")
            self.assertIn(expected, message)
            self.assertEqual(calls, [])

    def test_listen_reports_setup_when_only_the_wrong_engine_is_installed(self):
        ok, text, message = listen(
            model="/models/base.gguf",
            system="Linux",
            which=find_with({"whisper": "/bin/whisper"}),
        )

        self.assertFalse(ok)
        self.assertEqual(text, "")
        self.assertIn("whisper.cpp", message)
        self.assertIn("base.gguf", message)

    def test_no_input_engine_is_reported_clearly(self):
        ok, text, message = listen(system="Linux", which=find_with({}))

        self.assertFalse(ok)
        self.assertEqual(text, "")
        self.assertEqual(message, NO_INPUT_MESSAGE)

    def test_whisper_requires_a_local_model_before_recording(self):
        engine = VoiceInputEngine("Whisper", "whisper", "/bin/whisper")

        ok, text, message = listen(engine=engine, runner=lambda *a, **k: None)

        self.assertFalse(ok)
        self.assertEqual(text, "")
        self.assertEqual(message, NO_MODEL_MESSAGE)

    def test_recorder_discovery_prefers_arecord_then_ffmpeg(self):
        linux = find_recorder(
            "Linux",
            find_with({"arecord": "/usr/bin/arecord", "ffmpeg": "/usr/bin/ffmpeg"}),
        )
        fallback = find_recorder("Linux", find_with({"ffmpeg": "/usr/bin/ffmpeg"}))

        self.assertEqual(linux.name, "arecord")
        self.assertIn("-d", linux.command(Path("out.wav"), 5))
        self.assertEqual(fallback.name, "ffmpeg")
        self.assertIn("alsa", fallback.command(Path("out.wav"), 5))


class RecordingTests(unittest.TestCase):
    def _fake_recorder(self, root: Path, tail_sleep: float = 5.0):
        script = root / "fake-recorder.py"
        script.write_text(
            "import struct, sys, time, wave\n"
            "path = sys.argv[1]\n"
            "with wave.open(path, 'wb') as out:\n"
            "    out.setnchannels(1)\n"
            "    out.setsampwidth(2)\n"
            "    out.setframerate(16000)\n"
            "    chunks = [\n"
            "        b'\\x00\\x00' * 3200,\n"
            "        struct.pack('<h', 12000) * 3200,\n"
            "        b'\\x00\\x00' * 19200,\n"
            "    ]\n"
            "    for chunk in chunks:\n"
            "        out.writeframes(chunk)\n"
            "        out._file.flush()\n"
            "        time.sleep(0.1)\n"
            "time.sleep(" + repr(float(tail_sleep)) + ")\n",
            encoding="utf-8",
        )
        return VoiceRecorder(
            "fake recorder", sys.executable, (str(script), "{path}")
        )

    def test_recording_stops_after_the_speaker_pauses(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            audio = root / "turn.wav"
            recorder = self._fake_recorder(root)
            started = time.monotonic()
            ok, message = _record_audio(recorder, audio, 8, subprocess.run)
            elapsed = time.monotonic() - started

            self.assertTrue(ok, message)
            self.assertGreater(audio.stat().st_size, 44)
            with wave.open(str(audio), "rb") as recorded:
                self.assertGreater(recorded.getnframes(), 0)
            self.assertLess(elapsed, 4.0)

    def test_recording_keeps_the_listen_seconds_maximum(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            audio = root / "turn.wav"
            script = root / "silent-recorder.py"
            script.write_text(
                "import sys, time, wave\n"
                "path = sys.argv[1]\n"
                "with wave.open(path, 'wb') as out:\n"
                "    out.setnchannels(1)\n"
                "    out.setsampwidth(2)\n"
                "    out.setframerate(16000)\n"
                "    out.writeframes(b'\\x00\\x00' * 16000)\n"
                "    out._file.flush()\n"
                "time.sleep(5)\n",
                encoding="utf-8",
            )
            recorder = VoiceRecorder(
                "silent recorder", sys.executable, (str(script), "{path}")
            )
            started = time.monotonic()
            ok, message = _record_audio(recorder, audio, 1, subprocess.run)
            elapsed = time.monotonic() - started

            self.assertTrue(ok, message)
            self.assertGreaterEqual(elapsed, 0.8)
            self.assertLess(elapsed, 4.0)


class VoiceConfigTests(unittest.TestCase):
    def test_voice_flags_reach_the_config(self):
        args = build_parser().parse_args(["chat", "--speak", "--voice", "Samantha"])
        overrides = overrides_from(args)

        self.assertTrue(overrides["speak"])
        self.assertEqual(overrides["voice"], "Samantha")

    def test_voice_chat_flags_enable_both_directions(self):
        args = build_parser().parse_args(
            [
                "chat",
                "--voice-chat",
                "--stt-command",
                "/bin/stt --local",
                "--stt-model",
                "tiny",
                "--stt-language",
                "en",
                "--listen-seconds",
                "5",
            ]
        )
        overrides = overrides_from(args)

        self.assertTrue(overrides["speak"])
        self.assertTrue(overrides["listen"])
        self.assertEqual(overrides["stt_command"], "/bin/stt --local")
        self.assertEqual(overrides["stt_model"], "tiny")
        self.assertEqual(overrides["stt_language"], "en")
        self.assertEqual(overrides["listen_seconds"], 5.0)

    def test_ui_listens_with_the_configured_local_engine(self):
        config = Config(
            listen=True,
            stt_command="/bin/stt",
            stt_model="tiny",
            stt_language="en",
            listen_seconds=4.0,
            color=False,
        )
        with mock.patch(
            "offgrid.ui.listen_text", return_value=(True, "hello", "")
        ) as listen_text:
            result = UI(config).listen()

        self.assertEqual(result, (True, "hello", ""))
        listen_text.assert_called_once_with(
            4.0, command="/bin/stt", model="tiny", language="en"
        )

    def test_ui_speaks_only_when_enabled(self):
        with mock.patch("offgrid.ui.speak_text", return_value=(True, "")) as speak_text:
            UI(Config(speak=True, color=False, verbose=0)).speak("Finished.")
            UI(Config(speak=False, color=False, verbose=0)).speak("Finished.")

        speak_text.assert_called_once_with("Finished.", "")

    def test_ui_reports_an_unavailable_engine_only_once(self):
        with mock.patch("offgrid.ui.speak_text", return_value=(False, NO_ENGINE_MESSAGE)):
            ui = UI(Config(speak=True, color=False, verbose=2))
            with mock.patch("builtins.print") as output:
                ui.speak("One.")
                ui.speak("Two.")

        lines = [" ".join(str(part) for part in call.args) for call in output.call_args_list]
        self.assertEqual(sum(NO_ENGINE_MESSAGE in line for line in lines), 1)


if __name__ == "__main__":
    unittest.main()
