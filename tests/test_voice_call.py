"""Opt-in local wake-word voice call: simulated audio, conversation and log."""

from __future__ import annotations

import contextlib
import io
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from offgrid.cli import build_parser, main, overrides_from
from offgrid.config import Config, load_config
from offgrid.home_cli import _home_menu
from offgrid.homestead import build_plan, save_plan
from offgrid.ui import UI
from offgrid.voice_call import (
    DEFAULT_WAKE_WORD,
    END_PHRASES,
    GREETING,
    HARDWARE_NOTE,
    HELP_REPLY,
    MAX_SCRIPT_UTTERANCES,
    SIMULATED_NOTE,
    TURN_LIMIT_REPLY,
    VOICE_CALL_NOTE,
    LocalMicrophoneBackend,
    SimulatedAudioBackend,
    Utterance,
    VoiceBackendError,
    VoiceCallError,
    VoiceCallLog,
    VoiceCallSession,
    VoiceOptInError,
    detect_wake_word,
    is_end_phrase,
    is_help_phrase,
    load_simulated_script,
    local_audio_status,
    normalise_wake_word,
    voice_call_status,
    voice_log_path,
)
from offgrid.workspace import Workspace
from tests.fake_llm import serve, text, tool, when


class Clock:
    def __init__(self, start=1_800_000_000.0):
        self.now = float(start)

    def __call__(self):
        return self.now


def run_cli(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class WakeWordTests(unittest.TestCase):
    def test_default_and_configurable_wake_words_match_whole_words(self):
        self.assertEqual(normalise_wake_word("  Hey,   OffGrid! "), "hey offgrid")
        matched, remainder = detect_wake_word(
            "Hey, OffGrid, check the fence", "hey offgrid"
        )
        self.assertTrue(matched)
        self.assertEqual(remainder, "check the fence")
        matched, remainder = detect_wake_word("please hey offgrid", "Hey OffGrid")
        self.assertTrue(matched)
        self.assertEqual(remainder, "")
        self.assertEqual(
            detect_wake_word("hey jarvis check power", "hey jarvis"),
            (True, "check power"),
        )
        self.assertEqual(
            detect_wake_word("hey offgrid check power", "hey jarvis"), (False, "")
        )
        self.assertEqual(
            detect_wake_word("they offgrid", "hey offgrid"), (False, "")
        )
        self.assertEqual(
            detect_wake_word("hey offgrids", "hey offgrid"), (False, "")
        )

    def test_invalid_wake_words_are_rejected(self):
        for bad in ("", "   ", "!!!", "x" * 90):
            with self.assertRaises(VoiceCallError):
                normalise_wake_word(bad)
        with self.assertRaises(VoiceCallError):
            detect_wake_word("hello", "")

    def test_end_and_help_phrases_ignore_case_and_punctuation(self):
        self.assertTrue(is_end_phrase("Goodbye!"))
        self.assertTrue(is_end_phrase("  hang up. "))
        self.assertFalse(is_end_phrase("stop the pump"))
        self.assertTrue(is_help_phrase("What can you do?"))
        self.assertFalse(is_help_phrase("help me build a shed"))
        self.assertIn("goodbye", END_PHRASES)


class SimulatedBackendTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_simulated_backend_is_deterministic_and_records_speech(self):
        clock = Clock()
        backend = SimulatedAudioBackend(
            ["hey offgrid", {"text": "create hello.py"}, "goodbye"], clock=clock
        )
        self.assertEqual(backend.status()["name"], "simulated")
        self.assertTrue(backend.status()["available"])
        self.assertFalse(backend.status()["hardware_validated"])
        self.assertEqual(backend.remaining, 3)
        first = backend.listen()
        self.assertIsInstance(first, Utterance)
        self.assertEqual((first.index, first.text), (0, "hey offgrid"))
        backend.speak("Hello there.")
        clock.now += 5
        self.assertEqual(backend.listen().text, "create hello.py")
        self.assertEqual(backend.listen().text, "goodbye")
        self.assertIsNone(backend.listen())
        self.assertEqual(backend.position, 3)
        self.assertEqual(backend.remaining, 0)
        self.assertEqual(
            backend.spoken,
            [
                {
                    "text": "Hello there.",
                    "at": 1_800_000_000.0,
                    "at_iso": backend.spoken[0]["at_iso"],
                }
            ],
        )
        fresh = SimulatedAudioBackend(["hey offgrid"], clock=Clock())
        self.assertEqual(fresh.listen().text, "hey offgrid")

    def test_simulated_backend_rejects_bad_scripts(self):
        with self.assertRaises(VoiceCallError):
            SimulatedAudioBackend("hey offgrid")
        with self.assertRaises(VoiceCallError):
            SimulatedAudioBackend([123])
        with self.assertRaises(VoiceCallError):
            SimulatedAudioBackend(["x"] * (MAX_SCRIPT_UTTERANCES + 1))

    def test_script_file_reads_lines_and_json_without_symlinks(self):
        lines = self.root / "script.txt"
        lines.write_text("hey offgrid\n\ncreate hello.py\ngoodbye\n", encoding="utf-8")
        self.assertEqual(
            load_simulated_script(lines),
            ["hey offgrid", "create hello.py", "goodbye"],
        )
        json_file = self.root / "script.json"
        json_file.write_text(
            json.dumps(["hey offgrid", {"text": "what can you do"}]),
            encoding="utf-8",
        )
        self.assertEqual(
            load_simulated_script(json_file),
            ["hey offgrid", "what can you do"],
        )
        wrapped = self.root / "wrapped.json"
        wrapped.write_text(
            json.dumps({"utterances": ["hey offgrid", "goodbye"]}),
            encoding="utf-8",
        )
        self.assertEqual(
            load_simulated_script(wrapped), ["hey offgrid", "goodbye"]
        )
        empty = self.root / "empty.txt"
        empty.write_text("\n\n", encoding="utf-8")
        with self.assertRaises(VoiceCallError):
            load_simulated_script(empty)
        with self.assertRaises(VoiceCallError):
            load_simulated_script(self.root / "missing.txt")
        link = self.root / "link.txt"
        try:
            link.symlink_to(lines)
        except (OSError, NotImplementedError):
            pass
        else:
            with self.assertRaises(VoiceCallError):
                load_simulated_script(link)

    def test_local_microphone_backend_is_honest_and_unavailable(self):
        status = local_audio_status(which=lambda name: "/bin/ffmpeg" if name == "ffmpeg" else None)
        self.assertFalse(status["available"])
        self.assertFalse(status["hardware_validated"])
        self.assertIn("ffmpeg", status["tools_found"])
        self.assertIn("real hardware", status["note"])
        backend = LocalMicrophoneBackend()
        self.assertFalse(backend.status()["available"])
        with self.assertRaises(VoiceBackendError) as caught:
            backend.listen()
        self.assertIn("hardware", str(caught.exception).lower())
        with self.assertRaises(VoiceBackendError):
            backend.speak("hello")
        self.assertIn("hardware", HARDWARE_NOTE.lower())

    def test_notes_state_local_opt_in_and_hardware_gap(self):
        self.assertIn("opt-in", VOICE_CALL_NOTE)
        self.assertIn("no cloud", SIMULATED_NOTE.lower())
        self.assertIn("not real audio capture", SIMULATED_NOTE)
        self.assertIn("not been validated", VOICE_CALL_NOTE)


class VoiceCallSessionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = Config(
            workspace=str(self.root),
            verbose=0,
            color=False,
            voice_call=True,
            wake_word="hey offgrid",
        )
        self.workspace = Workspace(self.root)

    def test_voice_mode_is_off_by_default_and_creates_no_log(self):
        config = Config(workspace=str(self.root), verbose=0, color=False)
        self.assertFalse(config.voice_call)
        self.assertEqual(config.wake_word, DEFAULT_WAKE_WORD)
        session = VoiceCallSession(
            config,
            self.workspace,
            SimulatedAudioBackend(["hey offgrid", "hello", "goodbye"]),
            lambda task: "done",
            clock=Clock(),
        )
        with self.assertRaises(VoiceOptInError) as caught:
            session.run()
        self.assertIn("voice mode is off", str(caught.exception))
        self.assertFalse((self.root / ".offgrid" / "voice").exists())

    def test_wake_conversation_task_exchange_and_private_log(self):
        seen = []

        def handler(task):
            seen.append(task)
            return {
                "reply": "Checked the fence line.",
                "changed": ["fence.txt"],
                "verify_ok": True,
            }

        clock = Clock()
        backend = SimulatedAudioBackend(
            [
                "chatter before the wake word",
                "Hey, OffGrid!",
                "check the fence",
                "goodbye",
            ],
            clock=clock,
        )
        log = VoiceCallLog(self.config)
        session = VoiceCallSession(
            self.config,
            self.workspace,
            backend,
            handler,
            clock=clock,
            log=log,
        )
        summary = session.run()

        self.assertEqual(seen, ["check the fence"])
        self.assertEqual(summary["backend"], "simulated")
        self.assertEqual(summary["wake_word"], "hey offgrid")
        self.assertEqual(summary["utterances_heard"], 4)
        self.assertEqual(summary["wake_ignored"], 1)
        self.assertEqual(summary["call_count"], 1)
        self.assertEqual(summary["exchange_count"], 1)
        self.assertEqual(summary["error_count"], 0)
        self.assertEqual(summary["stop_reason"], "script_end")
        self.assertFalse(summary["hardware_validated"])
        self.assertTrue(summary["log_written"])
        self.assertEqual(summary["log_path"], str(log.path))

        call = summary["calls"][0]
        self.assertEqual(call["end_reason"], "user_hangup")
        self.assertEqual(call["wake_utterance"], "Hey, OffGrid!")
        exchange = call["exchanges"][0]
        self.assertEqual(exchange["task"], "check the fence")
        self.assertEqual(exchange["reply"], "Checked the fence line.")
        self.assertEqual(exchange["kind"], "task")
        self.assertEqual(exchange["result"]["changed"], ["fence.txt"])
        self.assertTrue(exchange["result"]["verify_ok"])
        self.assertEqual(exchange["error"], "")
        spoken = [item["text"] for item in call["spoken"]]
        self.assertEqual(spoken[0], GREETING)
        self.assertIn("Checked the fence line.", spoken)
        self.assertIn("Call ended.", spoken)
        self.assertEqual(backend.spoken[0]["text"], GREETING)

        stored = log.read(limit=10)
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["wake_word"], "hey offgrid")
        self.assertEqual(stored[0]["backend"], "simulated")
        self.assertEqual(stored[0]["exchanges"][0]["task"], "check the fence")
        self.assertEqual(
            stored[0]["exchanges"][0]["result"]["changed"], ["fence.txt"]
        )
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(log.path.stat().st_mode), 0o600)
            self.assertEqual(
                stat.S_IMODE(log.path.parent.stat().st_mode), 0o700
            )
        self.assertEqual(log.count(), 1)

    def test_inline_wake_with_help_command_needs_no_task_handler(self):
        calls = []

        def handler(task):
            calls.append(task)
            return "should not run"

        clock = Clock()
        backend = SimulatedAudioBackend(
            ["hey offgrid what can you do?", "goodbye"], clock=clock
        )
        session = VoiceCallSession(
            self.config,
            self.workspace,
            backend,
            handler,
            clock=clock,
        )
        summary = session.run()
        self.assertEqual(calls, [])
        self.assertEqual(summary["call_count"], 1)
        call = summary["calls"][0]
        self.assertEqual(call["end_reason"], "user_hangup")
        self.assertEqual(call["turns"], 1)
        exchange = call["exchanges"][0]
        self.assertEqual(exchange["kind"], "command")
        self.assertEqual(exchange["task"], "what can you do?")
        self.assertEqual(exchange["reply"], HELP_REPLY)
        self.assertEqual(exchange["result"], {"command": "help"})

    def test_configurable_wake_word_controls_when_a_call_opens(self):
        seen = []
        config = Config(
            workspace=str(self.root),
            verbose=0,
            color=False,
            voice_call=True,
            wake_word="hey jarvis",
        )
        backend = SimulatedAudioBackend(
            [
                "hey offgrid should be ignored",
                "hey jarvis check the power",
                "that's all",
            ],
            clock=Clock(),
        )
        session = VoiceCallSession(
            config,
            self.workspace,
            backend,
            lambda task: seen.append(task) or "Power looks fine.",
            clock=Clock(),
        )
        summary = session.run()
        self.assertEqual(seen, ["check the power"])
        self.assertEqual(summary["wake_word"], "hey jarvis")
        self.assertEqual(summary["wake_ignored"], 1)
        self.assertEqual(summary["call_count"], 1)

    def test_max_turns_closes_call_and_records_both_exchanges(self):
        seen = []
        backend = SimulatedAudioBackend(
            ["hey offgrid", "first", "second", "third", "goodbye"], clock=Clock()
        )
        session = VoiceCallSession(
            self.config,
            self.workspace,
            backend,
            lambda task: seen.append(task) or f"did {task}",
            max_turns=2,
            clock=Clock(),
        )
        summary = session.run()
        self.assertEqual(seen, ["first", "second"])
        call = summary["calls"][0]
        self.assertEqual(call["end_reason"], "max_turns")
        self.assertEqual(call["turns"], 2)
        self.assertEqual([e["task"] for e in call["exchanges"]], ["first", "second"])
        spoken = [item["text"] for item in call["spoken"]]
        self.assertIn(TURN_LIMIT_REPLY, spoken)
        self.assertEqual(summary["wake_ignored"], 2)  # third + goodbye
        self.assertEqual(summary["exchange_count"], 2)

    def test_handler_errors_are_recorded_and_call_continues(self):
        def handler(task):
            if task == "bad":
                raise RuntimeError("model offline")
            return {"reply": "recovered"}

        backend = SimulatedAudioBackend(
            ["hey offgrid", "bad", "good", "goodbye"], clock=Clock()
        )
        session = VoiceCallSession(
            self.config, self.workspace, backend, handler, clock=Clock()
        )
        summary = session.run()
        self.assertEqual(summary["call_count"], 1)
        self.assertEqual(summary["exchange_count"], 2)
        self.assertEqual(summary["error_count"], 1)
        exchanges = summary["calls"][0]["exchanges"]
        self.assertEqual(exchanges[0]["error"], "model offline")
        self.assertIn("could not complete", exchanges[0]["reply"])
        self.assertEqual(exchanges[0]["result"]["error"], "model offline")
        self.assertEqual(exchanges[1]["reply"], "recovered")
        self.assertEqual(exchanges[1]["error"], "")
        stored = VoiceCallLog(self.config).read()
        self.assertEqual(stored[0]["exchanges"][0]["error"], "model offline")

    def test_script_end_mid_call_still_records_the_exchange(self):
        backend = SimulatedAudioBackend(["hey offgrid", "check water"], clock=Clock())
        session = VoiceCallSession(
            self.config,
            self.workspace,
            backend,
            lambda task: "Water is stored.",
            clock=Clock(),
        )
        summary = session.run()
        call = summary["calls"][0]
        self.assertEqual(call["end_reason"], "script_end")
        self.assertEqual(call["exchanges"][0]["task"], "check water")
        self.assertTrue(summary["log_written"])
        self.assertEqual(VoiceCallLog(self.config).count(), 1)

    def test_local_backend_returns_structured_backend_error(self):
        session = VoiceCallSession(
            self.config,
            self.workspace,
            LocalMicrophoneBackend(),
            lambda task: "unused",
            clock=Clock(),
        )
        summary = session.run()
        self.assertEqual(summary["stop_reason"], "backend_unavailable")
        self.assertIn("hardware", summary["backend_error"].lower())
        self.assertEqual(summary["call_count"], 0)
        self.assertFalse(summary["log_written"])
        self.assertFalse(voice_log_path(self.config).exists())

    def test_status_and_log_reads_never_create_files(self):
        status = voice_call_status(self.config)
        self.assertTrue(status["enabled"])
        self.assertEqual(status["wake_word"], "hey offgrid")
        self.assertTrue(status["backends"]["simulated"]["available"])
        self.assertFalse(status["backends"]["local_microphone"]["available"])
        self.assertFalse(status["hardware_validated"])
        self.assertEqual(status["recorded_calls"], 0)
        log = VoiceCallLog(self.config)
        self.assertEqual(log.read(), [])
        self.assertEqual(log.count(), 0)
        self.assertFalse((self.root / ".offgrid" / "voice").exists())


class VoiceCallCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_status_json_is_read_only_and_reports_hardware_gap(self):
        code, out, err = run_cli(
            [
                "voice",
                "status",
                "--json",
                "--workspace",
                str(self.root),
                "--no-color",
            ]
        )
        self.assertEqual(code, 0, err + out)
        payload = json.loads(out)
        self.assertEqual(payload["action"], "voice")
        self.assertEqual(payload["subaction"], "status")
        self.assertFalse(payload["enabled"])
        self.assertEqual(payload["wake_word"], "hey offgrid")
        self.assertTrue(payload["backends"]["simulated"]["available"])
        self.assertFalse(payload["backends"]["local_microphone"]["available"])
        self.assertFalse(payload["hardware_validated"])
        self.assertEqual(payload["recorded_calls"], 0)
        self.assertIn("hardware", payload["hardware_note"].lower())
        self.assertFalse((self.root / ".offgrid" / "voice").exists())

    def test_call_requires_explicit_opt_in(self):
        code, out, err = run_cli(
            [
                "voice",
                "call",
                "--utterance",
                "hey offgrid",
                "--workspace",
                str(self.root),
                "--no-color",
            ]
        )
        self.assertEqual(code, 2)
        self.assertIn("--enable-voice", out + err)
        self.assertIn("voice mode is off", out + err)
        self.assertFalse((self.root / ".offgrid" / "voice").exists())

    def test_simulated_cli_call_records_command_exchange(self):
        code, out, err = run_cli(
            [
                "voice",
                "call",
                "--enable-voice",
                "--backend",
                "simulated",
                "--utterance",
                "background talk",
                "--utterance",
                "Hey, OffGrid, what can you do?",
                "--utterance",
                "goodbye",
                "--json",
                "--workspace",
                str(self.root),
                "--no-color",
            ]
        )
        self.assertEqual(code, 0, err + out)
        payload = json.loads(out)
        self.assertEqual(payload["backend"], "simulated")
        self.assertEqual(payload["call_count"], 1)
        self.assertEqual(payload["exchange_count"], 1)
        self.assertEqual(payload["wake_ignored"], 1)
        self.assertFalse(payload["hardware_validated"])
        exchange = payload["calls"][0]["exchanges"][0]
        self.assertEqual(exchange["kind"], "command")
        self.assertEqual(exchange["task"], "what can you do?")
        self.assertEqual(exchange["reply"], HELP_REPLY)
        log = self.root / ".offgrid" / "voice" / "calls.jsonl"
        self.assertTrue(log.is_file())
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(log.stat().st_mode), 0o600)
        code, out, err = run_cli(
            [
                "voice",
                "log",
                "--json",
                "--workspace",
                str(self.root),
                "--no-color",
            ]
        )
        self.assertEqual(code, 0, err + out)
        data = json.loads(out)
        self.assertEqual(data["count"], 1)
        self.assertEqual(
            data["calls"][0]["exchanges"][0]["reply"], HELP_REPLY
        )
        code, out, err = run_cli(
            [
                "voice",
                "status",
                "--json",
                "--workspace",
                str(self.root),
                "--no-color",
            ]
        )
        self.assertEqual(code, 0, err + out)
        self.assertEqual(json.loads(out)["recorded_calls"], 1)

    def test_simulated_cli_call_writes_private_script_file_and_reads_it(self):
        script = self.root / "script.txt"
        script.write_text(
            "hey jarvis\nwhat can you do\nhang up\n", encoding="utf-8"
        )
        code, out, err = run_cli(
            [
                "voice",
                "call",
                "--enable-voice",
                "--wake-word",
                "hey jarvis",
                "--backend",
                "simulated",
                "--script",
                str(script),
                "--workspace",
                str(self.root),
                "--no-color",
            ]
        )
        self.assertEqual(code, 0, err + out)
        self.assertIn('wake word="hey jarvis"', out)
        self.assertIn("what can you do", out)
        self.assertIn("recorded:", out)
        self.assertIn(HELP_REPLY, out)

    def test_local_backend_cli_reports_hardware_limit_without_crashing(self):
        code, out, err = run_cli(
            [
                "voice",
                "call",
                "--enable-voice",
                "--backend",
                "local",
                "--json",
                "--workspace",
                str(self.root),
                "--no-color",
            ]
        )
        self.assertEqual(code, 1)
        payload = json.loads(out)
        self.assertEqual(payload["stop_reason"], "backend_unavailable")
        self.assertIn("hardware", payload["backend_error"].lower())
        self.assertFalse(payload["log_written"])
        self.assertFalse((self.root / ".offgrid" / "voice").exists())

    def test_config_env_and_cli_flags_carry_voice_opt_in_and_wake_word(self):
        args = build_parser().parse_args(
            ["voice", "call", "--enable-voice", "--wake-word", "hey jarvis"]
        )
        overrides = overrides_from(args)
        self.assertTrue(overrides["voice_call"])
        self.assertEqual(overrides["wake_word"], "hey jarvis")
        with mock.patch.dict(
            os.environ,
            {
                "OFFGRID_VOICE_CALL": "1",
                "OFFGRID_WAKE_WORD": "computer",
                "OFFGRID_VOICE_CALL_DIR": ".offgrid/myvoice",
            },
            clear=False,
        ):
            config = load_config(self.root)
        self.assertTrue(config.voice_call)
        self.assertEqual(config.wake_word, "computer")
        self.assertEqual(config.voice_call_dir, ".offgrid/myvoice")
        self.assertEqual(
            config.redacted_dict()["voice_call"], True
        )
        self.assertIn("voice-call=on", config.describe())

    def test_home_status_and_menu_show_voice_call_ready(self):
        save_plan(
            self.root / ".offgrid" / "home.json",
            build_plan("motorhome", name="Rig"),
        )
        code, out, err = run_cli(
            [
                "home",
                "status",
                "--json",
                "--workspace",
                str(self.root),
                "--no-color",
            ]
        )
        self.assertEqual(code, 0, err + out)
        data = json.loads(out)
        self.assertIn("voice_wake", data["ready_modules"])
        self.assertNotIn("voice_wake", data["wanted_planned_modules"])
        self.assertEqual(data["voice_call"]["wake_word"], "hey offgrid")
        self.assertFalse(data["voice_call"]["enabled"])
        self.assertFalse(data["voice_call"]["hardware_validated"])
        self.assertFalse((self.root / ".offgrid" / "voice").exists())

        config = Config(workspace=str(self.root), color=False, verbose=0)
        ui = UI(config)
        workspace = Workspace(self.root)
        answers = iter(["20", "0"])
        calls = []
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = _home_menu(
                config,
                ui,
                workspace,
                ask=lambda _prompt: next(answers),
                runner=lambda argv: calls.append(list(argv)) or 0,
                search=lambda _query: [],
            )
        self.assertEqual(code, 0)
        self.assertIn("20. Check the local wake-word voice call (opt-in)", output.getvalue())
        self.assertEqual(calls[0][:2], ["voice", "status"])


class VoiceCallEndToEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_simulated_wake_word_conversation_dictated_task_creates_file(self):
        plan = {
            "summary": "create hello.py",
            "steps": [
                {
                    "id": 1,
                    "title": "create hello.py",
                    "agent": "coder",
                    "task": "Create hello.py",
                    "files": ["hello.py"],
                    "depends_on": [],
                }
            ],
            "verify": "",
        }
        model = serve(
            [
                when("planner", text(json.dumps(plan))),
                when(
                    "coder",
                    tool("write_file", path="hello.py", content="print('hello')\n"),
                ),
                when("coder", tool("finish", summary="created hello.py")),
                when(
                    "reviewer",
                    text('{"verdict": "approve", "issues": [], "instructions": ""}'),
                ),
                when("lead", text("Created hello.py.")),
            ]
        )
        self.addCleanup(model.stop)
        script = self.root / "wake-script.txt"
        script.write_text(
            "hey offgrid\ncreate hello.py\ngoodbye\n", encoding="utf-8"
        )
        code, out, err = run_cli(
            [
                "voice",
                "call",
                "--enable-voice",
                "--wake-word",
                "hey offgrid",
                "--backend",
                "simulated",
                "--script",
                str(script),
                "--endpoint",
                model.url,
                "--model",
                "fake",
                "--effort",
                "fast",
                "--auto",
                "--json",
                "--workspace",
                str(self.root),
                "--no-color",
            ]
        )
        self.assertEqual(code, 0, err + out)
        payload = json.loads(out)
        self.assertEqual(payload["call_count"], 1)
        self.assertEqual(payload["exchange_count"], 1)
        self.assertEqual(payload["error_count"], 0)
        call = payload["calls"][0]
        self.assertEqual(call["end_reason"], "user_hangup")
        exchange = call["exchanges"][0]
        self.assertEqual(exchange["kind"], "task")
        self.assertEqual(exchange["task"], "create hello.py")
        self.assertIn("hello.py", exchange["reply"])
        self.assertEqual(exchange["result"]["changed"], ["hello.py"])
        self.assertEqual(exchange["error"], "")
        self.assertTrue((self.root / "hello.py").is_file())
        self.assertEqual(
            (self.root / "hello.py").read_text(encoding="utf-8").strip(),
            "print('hello')",
        )
        spoken = [item["text"] for item in call["spoken"]]
        self.assertEqual(spoken[0], GREETING)
        self.assertIn("Created hello.py.", spoken)
        self.assertIn("Call ended.", spoken)

        log = VoiceCallLog(Config(workspace=str(self.root)))
        stored = log.read()
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["exchanges"][0]["task"], "create hello.py")
        self.assertEqual(stored[0]["exchanges"][0]["reply"], "Created hello.py.")
        self.assertEqual(
            stored[0]["exchanges"][0]["result"]["changed"], ["hello.py"]
        )
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(log.path.stat().st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()
