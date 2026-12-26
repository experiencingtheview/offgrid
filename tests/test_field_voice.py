"""Tests for offline voice control (five local commands, opt-in only)."""

from __future__ import annotations

import argparse
import ast
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from offgrid import field_log
from offgrid.field_voice import (
    COMMANDS,
    VoiceControl,
    route_command,
    strip_wake_word,
    wake_word_detected,
)


class FakeReading:
    def __init__(self, text: str) -> None:
        self._text = text

    def text(self) -> str:
        return self._text


class FakeResult:
    def __init__(self, ok: bool, confirmed: bool = True, detail: str = "") -> None:
        self.ok = ok
        self.confirmed = confirmed
        self.detail = detail


class FakeDevices:
    """Small stand-in for DeviceManager with the same public methods."""

    def __init__(self, points, *, policy: str = "auto") -> None:
        self.points = points
        self.policy = policy
        self.values = {
            (pair[0], pair[1]): ("on" if "light" in pair[1] else "open")
            for pair in points
        }
        self.calls = []

    def list_data(self):
        devices = {}
        for device, point, kind, writable in self.points:
            devices.setdefault(device, []).append(
                {"name": point, "kind": kind, "writable": writable}
            )
        return {
            "policy": self.policy,
            "devices": [
                {"name": name, "points": rows} for name, rows in devices.items()
            ],
        }

    def read(self, device, point):
        return [FakeReading(self.values.get((device, point), "unknown"))]

    def set(self, device, point, value, *, source="agent", confirm=None):
        self.calls.append((device, point, value, source))
        if self.policy == "read-only":
            return FakeResult(False, False, "writes are disabled by the device registry policy")
        self.values[(device, point)] = str(value)
        return FakeResult(True, True)


class VoiceControlTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.spoken = []

        def speaker(text):
            self.spoken.append(text)
            return True, ""

        self.speaker = speaker

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _control(self, **kwargs):
        kwargs.setdefault("speaker", self.speaker)
        return VoiceControl(self.root, workspace=self.root, **kwargs)

    # -- opt-in gate ------------------------------------------------------
    def test_voice_is_off_by_default_and_refuses_use(self):
        calls = []
        control = self._control(listener=lambda seconds: calls.append(seconds) or (True, "hey offgrid status", ""))
        data = control.status_data()
        self.assertFalse(data["enabled"])
        self.assertIn("[not listening]", data["indicator"])
        self.assertEqual(len(data["commands"]), 5)
        self.assertEqual(
            sorted(item["name"] for item in data["commands"]),
            ["alert me", "lights", "quiet", "status", "water"],
        )
        for action in ("listen_once",):
            result = getattr(control, action)()
            self.assertFalse(result["ok"])
            self.assertIn("offgrid voice enable", result["reply"])
        self.assertEqual(calls, [])
        result = control.handle_command("hey offgrid status")
        self.assertFalse(result["ok"])
        self.assertIn("offgrid voice enable", result["reply"])
        said = control.say("hello")
        self.assertFalse(said["ok"])
        self.assertIn("offgrid voice enable", said["text"])
        self.assertEqual(self.spoken, [])

    def test_enable_persists_and_disable_turns_it_off(self):
        control = self._control()
        control.enable()
        again = self._control()
        self.assertTrue(again.enabled)
        saved = json.loads((self.root / ".offgrid/field/voice.json").read_text(encoding="utf-8"))
        self.assertTrue(saved["enabled"])
        again.disable()
        third = self._control()
        self.assertFalse(third.enabled)
        self.assertFalse(third.quiet)

    # -- wake word --------------------------------------------------------
    def test_wake_word_detection_and_strip(self):
        self.assertTrue(wake_word_detected("Hey, OffGrid! Status.", "hey offgrid"))
        self.assertFalse(wake_word_detected("status", "hey offgrid"))
        self.assertFalse(wake_word_detected("hey offgridx status", "hey offgrid"))
        self.assertEqual(strip_wake_word("Hey offgrid lights on", "hey offgrid"), "lights on")

    def test_command_needs_wake_word_and_custom_wake_word_works(self):
        control = self._control()
        control.enable()
        result = control.handle_command("status")
        self.assertFalse(result["ok"])
        self.assertIn("wake word", result["reply"].lower())
        control.set_wake_word("hey lantern")
        self.assertTrue(control.handle_command("hey lantern status")["ok"])
        self.assertFalse(control.handle_command("hey offgrid status")["ok"])

    # -- five commands ----------------------------------------------------
    def test_status_command_uses_real_health_or_says_unknown(self):
        report = {"score": 82, "top_fixes": ["Charge the battery"], "provisional": True}
        control = self._control(health=lambda workspace: report)
        control.enable()
        result = control.handle_command("hey offgrid status")
        self.assertTrue(result["ok"])
        self.assertEqual(result["command"], "status")
        self.assertIn("82 out of 100", result["reply"])
        self.assertIn("Charge the battery", result["reply"])
        self.assertIn("unknown", result["reply"])

        def broken(workspace):
            raise RuntimeError("no health tool")

        broken_control = self._control(health=broken)
        broken_control.enable()
        reply = broken_control.handle_command("hey offgrid status")["reply"]
        self.assertIn("not available", reply)
        self.assertNotIn("100", reply)

    def test_lights_on_off_and_status_use_device_manager(self):
        devices = FakeDevices([("cabin", "porch_light", "light", True)])
        control = self._control(devices=devices)
        control.enable()
        result = control.handle_command("hey offgrid lights off")
        self.assertTrue(result["ok"])
        self.assertEqual(result["command"], "lights")
        self.assertEqual(devices.calls[-1], ("cabin", "porch_light", "off", "voice"))
        self.assertIn("turned the lights off", result["reply"].lower())
        status = control.handle_command("hey offgrid lights")
        self.assertTrue(status["ok"])
        self.assertIn("porch_light is off", status["reply"])
        on = control.handle_command("hey offgrid lights on")
        self.assertTrue(on["ok"])
        self.assertEqual(devices.values[("cabin", "porch_light")], "on")
        entries = field_log.recent(self.root, 10)
        self.assertTrue(any(entry["source"] == "voice" and entry["category"] == "action" for entry in entries))

    def test_lights_respect_read_only_policy_and_report_plainly(self):
        devices = FakeDevices([("cabin", "porch_light", "light", True)], policy="read-only")
        control = self._control(devices=devices)
        control.enable()
        result = control.handle_command("hey offgrid lights on")
        self.assertFalse(result["ok"])
        self.assertIn("could not turn the lights on", result["reply"])
        self.assertIn("policy", result["reply"])
        self.assertEqual(devices.values[("cabin", "porch_light")], "on")

    def test_no_lights_or_valve_configured_says_so(self):
        control = self._control(devices=FakeDevices([]))
        control.enable()
        lights = control.handle_command("hey offgrid lights on")
        self.assertIn("No lights are set up", lights["reply"])
        water = control.handle_command("hey offgrid water off")
        self.assertIn("No water valve is set up", water["reply"])
        self.assertFalse(water["ok"])

    def test_water_off_closes_valve_and_reports_guardian_status(self):
        devices = FakeDevices([("cabin", "water_valve", "switch", True)])
        control = self._control(devices=devices)
        control.enable()
        result = control.handle_command("hey offgrid water off")
        self.assertTrue(result["ok"])
        self.assertEqual(result["command"], "water")
        self.assertEqual(devices.calls[-1], ("cabin", "water_valve", "off", "voice"))
        self.assertIn("closed the water valve", result["reply"].lower())

        # No guardian state yet: plain "not set up".
        status = control.handle_command("hey offgrid water")
        self.assertTrue(status["ok"])
        self.assertIn("not set up", status["reply"])

        state_path = self.root / ".offgrid/field/guardian-state.json"
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(
            json.dumps({"valve_state": "closed", "level": "ok", "override": False}),
            encoding="utf-8",
        )
        status = control.handle_command("hey offgrid water status")
        self.assertIn("closed", status["reply"])
        self.assertIn("ok", status["reply"])

    def test_voice_never_opens_water(self):
        self.assertEqual(route_command("water on"), ("", ""))
        self.assertEqual(route_command("open water"), ("", ""))
        self.assertEqual(route_command("open the water valve"), ("", ""))
        self.assertEqual(route_command("water off"), ("water_off", ""))
        devices = FakeDevices([("cabin", "water_valve", "switch", True)])
        control = self._control(devices=devices)
        control.enable()
        result = control.handle_command("hey offgrid open the water valve")
        self.assertFalse(result["ok"])
        self.assertEqual(devices.calls, [])
        self.assertIn("five commands", result["reply"])
        self.assertEqual(devices.values[("cabin", "water_valve")], "open")

    def test_alert_me_writes_field_log_alert(self):
        control = self._control()
        control.enable()
        result = control.handle_command("hey offgrid alert me")
        self.assertTrue(result["ok"])
        self.assertEqual(result["command"], "alert me")
        entries = field_log.recent(self.root, 10)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["category"], "alert")
        self.assertEqual(entries[0]["source"], "voice")
        self.assertEqual(entries[0]["title"], "You asked to be alerted")

    def test_quiet_suppresses_speaker_and_unquiet_restores_it(self):
        control = self._control()
        control.enable()
        result = control.handle_command("hey offgrid quiet")
        self.assertTrue(result["ok"])
        self.assertTrue(control.quiet)
        self.assertFalse(result["spoken"])
        self.assertEqual(self.spoken, [])
        # While quiet, normal commands still run but are not spoken.
        status = control.handle_command("hey offgrid status")
        self.assertTrue(status["ok"])
        self.assertFalse(status["spoken"])
        self.assertEqual(self.spoken, [])
        back = control.handle_command("hey offgrid voice on")
        self.assertTrue(back["ok"])
        self.assertFalse(control.quiet)
        self.assertTrue(back["spoken"])
        self.assertEqual(len(self.spoken), 1)

    def test_unknown_phrase_lists_the_five_commands(self):
        control = self._control()
        control.enable()
        result = control.handle_command("hey offgrid make me a sandwich")
        self.assertFalse(result["ok"])
        for name in ("status", "lights", "water", "alert me", "quiet"):
            self.assertIn(name, result["reply"])
        self.assertEqual(self.spoken, [result["reply"]])

    def test_speaker_failure_still_shows_text(self):
        def broken_speaker(text):
            return False, "The local speaker is missing"

        control = VoiceControl(self.root, workspace=self.root, speaker=broken_speaker)
        control.enable()
        result = control.handle_command("hey offgrid status")
        self.assertTrue(result["ok"])
        self.assertFalse(result["spoken"])
        self.assertIn("missing", result["speaker_message"])
        self.assertTrue(result["reply"])

    # -- listener and indicator -------------------------------------------
    def test_indicator_is_on_only_during_listen(self):
        seen = []
        indicator = []
        state = {}

        def listener(seconds):
            seen.append(ctrl.listening)
            return True, "hey offgrid status", ""

        def on_indicator(on):
            indicator.append(on)
            state["callback"] = on

        ctrl = self._control(listener=listener, indicator=on_indicator)
        ctrl.enable()
        self.assertFalse(ctrl.listening)
        result = ctrl.listen_once(seconds=3)
        self.assertTrue(result["ok"])
        self.assertEqual(seen, [True])
        self.assertEqual(indicator, [True, False])
        self.assertFalse(ctrl.listening)
        self.assertFalse(state["callback"])

    def test_listen_failure_and_silence_are_plain(self):
        ctrl = self._control(listener=lambda seconds: (False, "", "microphone is busy"))
        ctrl.enable()
        result = ctrl.listen_once()
        self.assertFalse(result["ok"])
        self.assertEqual(result["reply"], "microphone is busy")
        self.assertFalse(ctrl.listening)

        quiet_ctrl = self._control(listener=lambda seconds: (True, "", ""))
        quiet_ctrl.enable()
        empty = quiet_ctrl.listen_once()
        self.assertFalse(empty["ok"])
        self.assertIn("did not hear", empty["reply"])

    def test_listen_rejects_missing_wake_word(self):
        ctrl = self._control(listener=lambda seconds: (True, "lights on", ""))
        ctrl.enable()
        result = ctrl.listen_once()
        self.assertFalse(result["ok"])
        self.assertIn("wake word", result["reply"].lower())

    # -- CLI --------------------------------------------------------------
    def _parser(self):
        # cli.py adds --workspace through its shared add_common helper.
        parser = argparse.ArgumentParser(prog="offgrid voice")
        parser.add_argument("--workspace", default=".")
        from offgrid.field_voice import add_arguments

        add_arguments(parser)
        return parser

    def test_cli_enable_status_and_command(self):
        from offgrid.field_voice import handle_cli

        parser = self._parser()
        args = parser.parse_args(["status", "--workspace", str(self.root), "--json"])
        out = io.StringIO()
        with redirect_stdout(out):
            code = handle_cli(args)
        self.assertEqual(code, 0)
        self.assertFalse(json.loads(out.getvalue())["enabled"])

        args = parser.parse_args(["enable", "--workspace", str(self.root)])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(handle_cli(args), 0)
        self.assertTrue(self._control().enabled)

        # 'command' without the wake word exits 1 and says why.
        args = parser.parse_args(
            ["command", "status", "--workspace", str(self.root), "--json"]
        )
        out = io.StringIO()
        with redirect_stdout(out):
            code = handle_cli(args)
        self.assertEqual(code, 1)
        self.assertIn("wake word", json.loads(out.getvalue())["reply"].lower())

        args = parser.parse_args(
            ["command", "hey", "offgrid", "lights", "--workspace", str(self.root), "--json"]
        )
        out = io.StringIO()
        with redirect_stdout(out):
            code = handle_cli(args)
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out.getvalue())["ok"])

    def test_cli_listen_prints_visible_indicator(self):
        from offgrid import field_voice

        parser = self._parser()
        ctrl = self._control()
        ctrl.enable()
        args = parser.parse_args(["listen", "--workspace", str(self.root), "--seconds", "2"])
        original = field_voice.VoiceControl
        printed = []

        class FakeControl(original):
            def __init__(self, root, **kwargs):
                super().__init__(root, **kwargs)
                self.listener = lambda seconds: (True, "hey offgrid quiet", "")

        field_voice.VoiceControl = FakeControl
        try:
            out = io.StringIO()
            with redirect_stdout(out):
                code = field_voice.handle_cli(args)
        finally:
            field_voice.VoiceControl = original
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("[listening]", text)
        self.assertIn("[not listening]", text)
        self.assertIn("Quiet mode is on", text)

    def test_cli_say_and_disable(self):
        from offgrid.field_voice import handle_cli

        parser = self._parser()
        with redirect_stdout(io.StringIO()):
            handle_cli(parser.parse_args(["enable", "--workspace", str(self.root)]))
        ctrl = self._control()
        ctrl.enable()
        args = parser.parse_args(["say", "hello", "--workspace", str(self.root), "--json"])
        out = io.StringIO()
        with redirect_stdout(out):
            code = handle_cli(args)
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out.getvalue())["ok"])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(
                handle_cli(parser.parse_args(["disable", "--workspace", str(self.root)])), 0
            )
        self.assertFalse(self._control().enabled)

    # -- offline guarantee -------------------------------------------------
    def test_module_imports_no_network_library_and_has_no_cloud_voice(self):
        source = Path(__file__).resolve().parents[1] / "offgrid" / "field_voice.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        for banned in ("urllib", "requests", "http", "socket", "ssl", "websocket", "webbrowser"):
            self.assertNotIn(banned, imported)
        # No cloud provider names or URLs are referenced.
        lowered = source.read_text(encoding="utf-8").lower()
        for banned in ("https://", "http://", "openai", "elevenlabs", "google speech", "azure"):
            self.assertNotIn(banned, lowered)
        # Confirm only the five documented commands exist.
        self.assertEqual(
            [item["name"] for item in COMMANDS],
            ["status", "lights", "water", "alert me", "quiet"],
        )


if __name__ == "__main__":
    unittest.main()
