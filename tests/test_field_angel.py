"""Tests for Grandma's Guardian Angel."""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

from offgrid.field_angel import (
    AngelError,
    GuardianAngel,
    MIN_BASELINE_SAMPLES,
    PRIVACY_NOTE,
    add_arguments,
    handle_cli,
    is_private_zone,
    safety_block,
)


def _run(argv):
    parser = argparse.ArgumentParser(prog="offgrid angel")
    add_arguments(parser)
    args = parser.parse_args(list(argv))
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = handle_cli(args)
    return code, out.getvalue(), err.getvalue()


class FakeClock:
    def __init__(self, start: float = datetime(2026, 12, 21, 4, 0, 30, tzinfo=timezone.utc).timestamp()) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeSpeaker:
    def __init__(self, result=True) -> None:
        self.calls = []
        self.result = result

    def __call__(self, text):
        self.calls.append(text)
        if isinstance(self.result, bool):
            return self.result
        return self.result


class GuardianAngelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.clock = FakeClock()
        self.speaker = FakeSpeaker()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _angel(self, **kwargs):
        return GuardianAngel(
            self.root,
            clock=self.clock,
            speaker=kwargs.pop("speaker", self.speaker),
            contacts=kwargs.pop("contacts", ["Daughter: 555-0100", "Neighbor: 555-0101"]),
            **kwargs,
        )

    def _baseline(self, angel, signal, at="2026-12-21T02:00:00Z", active=True):
        for _ in range(MIN_BASELINE_SAMPLES):
            result = angel.observe(signal, active, routine=True, at=at)
        return result

    def test_setup_requires_consent_and_label(self) -> None:
        angel = self._angel()
        with self.assertRaises(AngelError):
            angel.setup("Grandma")
        with self.assertRaises(AngelError):
            angel.setup("", consent=True)
        status = angel.setup("Grandma", consent=True)
        self.assertTrue(status["configured"])
        self.assertTrue(status["enabled"])
        self.assertTrue(status["consent"])
        self.assertEqual(status["person_label"], "Grandma")
        self.assertIn("privacy_note", status)
        self.assertEqual(status["privacy_note"], PRIVACY_NOTE)

    def test_disable_revokes_and_ignores_signals(self) -> None:
        angel = self._angel()
        angel.setup("Grandma", consent=True)
        angel.add_signal("hall_motion", "motion", "hall")
        self._baseline(angel, "hall_motion")
        status = angel.disable()
        self.assertFalse(status["enabled"])
        self.assertFalse(status["consent"])
        result = angel.observe("hall_motion", True, routine=False, at="2026-12-21T04:00:00Z")
        self.assertFalse(result["processed"])
        self.assertFalse(result["anomaly"])
        self.assertIsNone(result["check"])
        with self.assertRaises(AngelError):
            angel.enable()
        self.assertTrue(angel.enable(consent=True)["enabled"])

    def test_baseline_learning_unknown_is_not_anomaly(self) -> None:
        angel = self._angel()
        angel.setup("Grandma", consent=True)
        angel.add_signal("hall_motion", "motion", "hall")
        early = angel.observe("hall_motion", True, routine=False, at="2026-12-21T04:00:00Z")
        self.assertFalse(early["anomaly"])
        self.assertEqual(early["baseline_status"], "learning")
        self.assertIn("learning", early["message"].lower())
        self._baseline(angel, "hall_motion")
        matching = angel.observe("hall_motion", True, routine=False, at="2026-12-21T02:30:00Z")
        self.assertFalse(matching["anomaly"])
        self.assertEqual(matching["baseline_status"], "expected_active")
        odd = angel.observe("hall_motion", True, routine=False, at="2026-12-21T04:00:00Z")
        self.assertTrue(odd["anomaly"])
        self.assertEqual(odd["agreement"], 1)
        self.assertIsNone(odd["check"])
        self.speaker.calls.clear()

    def test_single_signal_is_notice_only(self) -> None:
        angel = self._angel()
        angel.setup("Grandma", consent=True)
        angel.add_signal("hall_motion", "motion", "hall")
        self._baseline(angel, "hall_motion")
        result = angel.observe("hall_motion", True, routine=False, at="2026-12-21T04:00:00Z")
        self.assertEqual(result["level"], "notice")
        self.assertIsNone(result["check"])
        self.assertEqual(self.speaker.calls, [])
        self.assertEqual(angel.status()["pending_checks"], 0)
        self.assertIn("one signal", result["message"].lower())

    def test_two_signals_open_voice_check_and_speak_once(self) -> None:
        angel = self._angel()
        angel.setup("Grandma", consent=True, grace_seconds=45)
        angel.add_signal("hall_motion", "motion", "hall")
        angel.add_signal("kitchen_door", "door", "kitchen")
        self._baseline(angel, "hall_motion")
        self._baseline(angel, "kitchen_door")
        first = angel.observe("hall_motion", True, routine=False, at="2026-12-21T04:00:00Z")
        self.assertIsNone(first["check"])
        second = angel.observe("kitchen_door", True, routine=False, at="2026-12-21T04:00:20Z")
        self.assertEqual(second["level"], "warning")
        check = second["check"]
        self.assertIsNotNone(check)
        self.assertEqual(check["status"], "pending_voice_check")
        self.assertEqual(check["signals"], ["hall_motion", "kitchen_door"])
        self.assertTrue(check["spoken"])
        self.assertEqual(len(self.speaker.calls), 1)
        self.assertIn("Grandma", self.speaker.calls[0])
        self.assertIn("okay", self.speaker.calls[0].lower())
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(check["safety"].get(key), key)
        self.assertEqual(len(angel.checks()), 1)
        # A third signal does not open a second check while one is pending.
        angel.add_signal("bed_sound", "sound", "hall")
        self._baseline(angel, "bed_sound")
        third = angel.observe("bed_sound", True, routine=False, at="2026-12-21T04:00:30Z")
        self.assertEqual(third["check"]["id"], check["id"])
        self.assertEqual(len(self.speaker.calls), 1)

    def test_no_speaker_is_honest(self) -> None:
        angel = self._angel(speaker=None)
        angel.setup("Grandma", consent=True)
        angel.add_signal("hall_motion", "motion", "hall")
        angel.add_signal("kitchen_door", "door", "kitchen")
        self._baseline(angel, "hall_motion")
        self._baseline(angel, "kitchen_door")
        angel.observe("hall_motion", True, routine=False, at="2026-12-21T04:00:00Z")
        result = angel.observe("kitchen_door", True, routine=False, at="2026-12-21T04:00:10Z")
        check = result["check"]
        self.assertFalse(check["spoken"])
        self.assertIn("No local voice", check["voice_message"])

    def test_acknowledge_okay_before_due_prevents_escalation(self) -> None:
        angel = self._angel()
        angel.setup("Grandma", consent=True, grace_seconds=45)
        angel.add_signal("hall_motion", "motion", "hall")
        angel.add_signal("kitchen_door", "door", "kitchen")
        self._baseline(angel, "hall_motion")
        self._baseline(angel, "kitchen_door")
        angel.observe("hall_motion", True, routine=False, at="2026-12-21T04:00:00Z")
        check = angel.observe("kitchen_door", True, routine=False, at="2026-12-21T04:00:10Z")["check"]
        self.clock.advance(20)
        ack = angel.acknowledge(check["id"], okay=True, note="She answered and is fine.")
        self.assertEqual(ack["status"], "resolved_false_alarm")
        self.assertFalse(ack["escalated"])
        self.clock.advance(100)
        later = angel.run_checks()
        self.assertEqual(later["escalated"], [])
        self.assertEqual(later["pending"], 0)
        status = angel.status()
        self.assertEqual(status["checks"][0]["status"], "resolved_false_alarm")

    def test_run_checks_after_due_is_escalation_ready_honest(self) -> None:
        angel = self._angel()
        angel.setup("Grandma", consent=True, grace_seconds=30)
        angel.add_signal("hall_motion", "motion", "hall")
        angel.add_signal("kitchen_door", "door", "kitchen")
        self._baseline(angel, "hall_motion")
        self._baseline(angel, "kitchen_door")
        angel.observe("hall_motion", True, routine=False, at="2026-12-21T04:00:00Z")
        check = angel.observe("kitchen_door", True, routine=False, at="2026-12-21T04:00:10Z")["check"]
        early = angel.run_checks()
        self.assertEqual(early["escalated"], [])
        self.clock.advance(31)
        result = angel.run_checks()
        self.assertEqual(len(result["escalated"]), 1)
        record = result["escalated"][0]
        self.assertEqual(record["check_id"], check["id"])
        self.assertEqual(record["status"], "escalated")
        self.assertEqual(record["messages_sent"], 0)
        self.assertFalse(record["automatic_contact"])
        self.assertEqual(record["contacts"], ["Daughter: 555-0100", "Neighbor: 555-0101"])
        self.assertIn("OffGrid sent no messages", record["note"])
        self.assertIn("call", record["note"].lower())
        self.assertIn("emergency", record["stop_and_get_help"].lower())
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(record["safety"].get(key), key)
        # A second run does not escalate the same check again.
        again = angel.run_checks()
        self.assertEqual(again["escalated"], [])
        alerts = angel.alerts()
        self.assertTrue(any(row.get("type") == "escalation" for row in alerts))
        self.assertTrue(any(row.get("type") == "check" for row in alerts))

    def test_acknowledge_not_ok_escalates_immediately(self) -> None:
        angel = self._angel()
        angel.setup("Grandma", consent=True, grace_seconds=300)
        angel.add_signal("hall_motion", "motion", "hall")
        angel.add_signal("kitchen_door", "door", "kitchen")
        self._baseline(angel, "hall_motion")
        self._baseline(angel, "kitchen_door")
        angel.observe("hall_motion", True, routine=False, at="2026-12-21T04:00:00Z")
        check = angel.observe("kitchen_door", True, routine=False, at="2026-12-21T04:00:10Z")["check"]
        record = angel.acknowledge(check["id"], okay=False, note="She called and said she is not okay.")
        self.assertEqual(record["status"], "escalated")
        self.assertEqual(record["messages_sent"], 0)
        self.assertTrue(record["contacts"])
        self.assertIn("not okay", record["reason"].lower())
        self.assertEqual(angel.checks()[0]["status"], "escalated")
        # Acknowledge again does not send or double-escalate.
        again = angel.acknowledge(check["id"], okay=False)
        self.assertEqual(again["status"], "escalated")
        self.assertEqual(again["messages_sent"], 0)

    def test_private_space_cameras_are_refused(self) -> None:
        for zone in (
            "bathroom",
            "upstairs bedroom",
            "Master Suite",
            "toilet",
            "shower room",
            "dressing area",
            "restroom",
            "WC",
        ):
            self.assertTrue(is_private_zone(zone), zone)
            with self.assertRaises(AngelError, msg=zone):
                angel = self._angel()
                angel.setup("Grandma", consent=True)
                angel.add_signal("cam", "camera", zone)
        angel = self._angel()
        angel.setup("Grandma", consent=True)
        row = angel.add_signal("porch_cam", "camera", "front porch")
        self.assertTrue(row["camera_metadata_only"])
        hall = angel.add_signal("hall_sound", "sound", "hallway")
        self.assertFalse(hall["camera_metadata_only"])
        # Metadata-only camera still works as a normal signal and stores no media.
        self._baseline(angel, "porch_cam")
        result = angel.observe("porch_cam", True, routine=False, at="2026-12-21T04:00:00Z")
        self.assertTrue(result["anomaly"])
        self.assertNotIn("image", json.dumps(result).lower().replace("no images", ""))

    def test_persistence_and_sources(self) -> None:
        angel = self._angel()
        angel.setup("Grandma", consent=True, grace_seconds=60, min_signals=3)
        angel.add_signal("hall_motion", "motion", "hall")
        self._baseline(angel, "hall_motion")
        fresh = GuardianAngel(self.root)
        status = fresh.status()
        self.assertTrue(status["enabled"])
        self.assertEqual(status["person_label"], "Grandma")
        self.assertEqual(status["settings"]["grace_seconds"], 60)
        self.assertEqual(status["settings"]["min_signals"], 3)
        self.assertEqual(len(status["signals"]), 1)
        self.assertEqual(status["baseline_summary"][0]["samples"], MIN_BASELINE_SAMPLES)
        ids = {row["id"] for row in fresh.sources()}
        self.assertEqual(ids, {"cdc-older-adult-falls", "medlineplus-first-aid", "ready-plan", "cdc-co"})
        block = safety_block()
        self.assertEqual(set(block), {"id", "why", "recognize", "safe_procedure", "stop_and_get_help", "sources"})
        self.assertGreaterEqual(len(block["safe_procedure"]), 3)

    def test_three_signals_required_when_configured(self) -> None:
        angel = self._angel()
        angel.setup("Grandma", consent=True, min_signals=3)
        for name in ("s1", "s2", "s3"):
            angel.add_signal(name, "motion", "hall")
            self._baseline(angel, name)
        r1 = angel.observe("s1", True, routine=False, at="2026-12-21T04:00:00Z")
        r2 = angel.observe("s2", True, routine=False, at="2026-12-21T04:00:10Z")
        self.assertIsNone(r1["check"])
        self.assertIsNone(r2["check"])
        self.assertEqual(r2["agreement"], 2)
        r3 = angel.observe("s3", True, routine=False, at="2026-12-21T04:00:20Z")
        self.assertIsNotNone(r3["check"])
        self.assertEqual(r3["check"]["signals"], ["s1", "s2", "s3"])


class GuardianAngelCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _cli(self, *argv):
        argv = list(argv)
        if argv and argv[0] == "angel":
            argv = argv[1:]
        return _run([*argv, "--workspace", str(self.root)])

    def test_cli_json_flow(self) -> None:
        code, out, _ = self._cli("angel", "setup", "--person", "Grandma")
        self.assertEqual(code, 2, out)
        code, out, _ = self._cli("angel", "setup", "--person", "Grandma", "--consent", "--json")
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["enabled"])
        for name, kind, zone, at in (
            ("hall_motion", "motion", "hall", "2026-12-21T02:00:00Z"),
            ("kitchen_door", "door", "kitchen", "2026-12-21T02:00:00Z"),
        ):
            code, out, _ = self._cli("angel", "add-signal", "--signal", name, "--kind", kind, "--zone", zone, "--json")
            self.assertEqual(code, 0, out)
            for _ in range(5):
                code, out, _ = self._cli(
                    "angel", "observe", "--signal", name, "--active", "no", "--routine", "yes", "--at", at, "--json"
                )
                self.assertEqual(code, 0, out)
        code, out, _ = self._cli(
            "angel", "observe", "--signal", "hall_motion", "--active", "yes", "--routine", "no", "--at", "2026-12-21T04:00:00Z", "--json"
        )
        self.assertEqual(code, 0, out)
        self.assertIsNone(json.loads(out)["check"])
        code, out, _ = self._cli(
            "angel", "observe", "--signal", "kitchen_door", "--active", "yes", "--routine", "no", "--at", "2026-12-21T04:00:10Z", "--json"
        )
        self.assertEqual(code, 1, out)
        data = json.loads(out)
        check_id = data["check"]["id"]
        self.assertIn("No local voice", data["check"]["voice_message"])
        code, out, _ = self._cli("angel", "checks", "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["checks"][0]["id"], check_id)
        code, out, _ = self._cli("angel", "acknowledge", "--check-id", check_id, "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["status"], "resolved_false_alarm")
        code, out, _ = self._cli("angel", "alerts", "--json")
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["alerts"])
        code, out, _ = self._cli("angel", "safety", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("stop_and_get_help", json.loads(out))
        code, out, _ = self._cli("angel", "sources", "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(json.loads(out)["sources"]), 4)

    def test_cli_private_camera_refused(self) -> None:
        self._cli("angel", "setup", "--person", "Grandma", "--consent", "--json")
        code, out, _ = self._cli("angel", "add-signal", "--signal", "cam", "--kind", "camera", "--zone", "bathroom", "--json")
        self.assertEqual(code, 2, out)
        self.assertIn("private", out.lower())
        self.assertFalse((self.root / ".offgrid/field/angel.json").read_text(encoding="utf-8").count("bathroom"))
        code, out, _ = self._cli("angel", "add-signal", "--signal", "cam", "--kind", "camera", "--zone", "porch", "--json")
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["camera_metadata_only"])


class GuardianAngelNoNetworkTests(unittest.TestCase):
    def test_no_network_imports(self) -> None:
        source = (Path(__file__).resolve().parent.parent / "offgrid" / "field_angel.py").read_text(encoding="utf-8")
        for needle in ("import urllib", "import requests", "import socket", "import http.client", "from urllib", "from http"):
            self.assertNotIn(needle, source)


if __name__ == "__main__":
    unittest.main()
