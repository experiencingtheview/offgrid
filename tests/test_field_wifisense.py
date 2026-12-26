"""Tests for the Wi-Fi sensing research-track notebook."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from offgrid import field_wifisense
from offgrid.field_sources import OFFICIAL_HOSTS
from offgrid.field_wifisense import (
    LIMITS,
    MEDICAL_REFUSAL,
    PRIVACY_NOTE,
    WifiSenseError,
    WifiSenseLab,
    WifiSenseRefused,
)


class FakeClock:
    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self.value = start

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = field_wifisense.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def _assert_safety(test: unittest.TestCase, block) -> None:
    for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
        test.assertTrue(block.get(key), key)
    test.assertTrue(block["sources"])
    for source in block["sources"]:
        test.assertTrue(source["url"].startswith("https://"))
        host = source["url"].split("/")[2].lower()
        test.assertTrue(
            any(host == allowed or host.endswith("." + allowed) for allowed in OFFICIAL_HOSTS),
            source["url"],
        )


class WifiSenseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.clock = FakeClock()
        self.lab = WifiSenseLab(self.root, clock=self.clock)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _study(self, name="Living room", **kwargs):
        return self.lab.study_enable(name, consent=True, **kwargs)["study"]

    def _calibrate_three(self, study_id):
        for label in ("empty_room", "fan_on", "known_walk"):
            self.lab.calibrate(study_id, label, baseline=1.0, variance=0.5, samples=10)

    def test_study_enable_requires_explicit_consent(self) -> None:
        with self.assertRaises(WifiSenseRefused) as ctx:
            self.lab.study_enable("Room", consent=False)
        self.assertIsNotNone(ctx.exception.safety)
        _assert_safety(self, ctx.exception.safety)
        self.assertEqual(self.lab.study_list(), [])
        study = self._study()
        self.assertTrue(study["consent"])
        self.assertTrue(study["enabled"])
        self.assertEqual(len(self.lab.study_list()), 1)
        self.assertIn("consent", study.get("note", "") + PRIVACY_NOTE.lower())

    def test_disable_blocks_work_and_reconsent_requires_consent(self) -> None:
        study = self._study()
        sid = study["id"]
        self.lab.calibrate(sid, "empty_room")
        self.lab.study_disable(sid, reason="guest asked")
        self.assertFalse(self.lab.study_show(sid)["enabled"])
        with self.assertRaises(WifiSenseRefused):
            self.lab.calibrate(sid, "fan_on")
        with self.assertRaises(WifiSenseRefused):
            self.lab.log_event(sid)
        with self.assertRaises(WifiSenseRefused):
            self.lab.study_reconsent(sid, consent=False)
        again = self.lab.study_reconsent(sid, consent=True)
        self.assertTrue(again["study"]["enabled"])
        self.assertEqual(self.lab.calibration_status(sid)["calibration_count"], 1)

    def test_calibration_counts_labels_and_readiness(self) -> None:
        sid = self._study()["id"]
        first = self.lab.calibrate(sid, "empty_room", baseline=1.0, variance=0.2, samples=5)
        self.assertFalse(first["calibration_ready"])
        self.assertEqual(first["calibration_count"], 1)
        self.assertEqual(first["calibrations_by_label"], {"empty_room": 1})
        self.assertIn("not proof", first["ready_note"].lower())
        self.lab.calibrate(sid, "fan_on", baseline=2.0, variance=0.3, samples=5)
        third = self.lab.calibrate(sid, "empty_room", baseline=1.1, variance=0.2, samples=5)
        self.assertTrue(third["calibration_ready"])
        status = self.lab.calibration_status(sid)
        self.assertEqual(status["calibration_count"], 3)
        self.assertEqual(status["labels"], {"empty_room": 2, "fan_on": 1})
        self.assertTrue(status["calibration_ready"])

    def test_invalid_calibration_and_event_values_raise(self) -> None:
        sid = self._study()["id"]
        with self.assertRaises(WifiSenseError):
            self.lab.calibrate(sid, "")
        with self.assertRaises(WifiSenseError):
            self.lab.calibrate(sid, "empty", baseline=-1)
        with self.assertRaises(WifiSenseError):
            self.lab.calibrate(sid, "empty", samples=0)
        with self.assertRaises(WifiSenseError):
            self.lab.log_event(sid, kind="temperature")
        with self.assertRaises(WifiSenseError):
            self.lab.log_event(sid, classification="confirmed")
        with self.assertRaises(WifiSenseError):
            self.lab.log_event(sid, observed=10001)

    def test_event_before_calibration_is_unverified_and_flagged(self) -> None:
        sid = self._study()["id"]
        result = self.lab.log_event(sid, kind="motion", observed=4.0, threshold=2.0)
        self.assertFalse(result["calibration_ready"])
        self.assertFalse(result["verified"])
        self.assertFalse(result["event"]["verified"])
        self.assertEqual(result["event"]["outcome"], "unreviewed")
        self.assertIn("unverified", result["message"].lower())
        self.assertIn("false alarms", result["message"].lower())
        self.assertIn("not proof", result["note"].lower())
        self.assertIsNotNone(result["alert"])
        self.assertEqual(result["alert"]["level"], "notice")
        self.assertFalse(result["alert"].get("medical_claim", False))
        _assert_safety(self, result["alert"])

    def test_event_after_calibration_remains_unverified_no_auto_alert(self) -> None:
        sid = self._study()["id"]
        self._calibrate_three(sid)
        result = self.lab.log_event(sid, kind="presence", observed=5.0, threshold=3.0)
        self.assertTrue(result["calibration_ready"])
        self.assertFalse(result["verified"])
        self.assertIn("unverified", result["message"].lower())
        self.assertIn("not verified", result["event"]["claim"].lower())
        self.assertEqual(result["alert"]["type"], "unverified_detection")
        self.assertIn("no automatic alert", result["alert"]["safe_procedure"].lower())
        _assert_safety(self, result["alert"])
        quiet = self.lab.log_event(sid, kind="motion", classification="not_detected")
        self.assertIsNone(quiet["alert"])

    def test_medical_claims_and_kinds_are_refused_and_not_stored(self) -> None:
        sid = self._study()["id"]
        for kind in ("fall", "breathing", "heart_rate", "sleep", "seizure", "diagnosis", "medical"):
            with self.subTest(kind=kind):
                with self.assertRaises(WifiSenseRefused) as ctx:
                    self.lab.log_event(sid, kind=kind)
                _assert_safety(self, ctx.exception.safety)
                self.assertIn("does not detect falls", str(ctx.exception).lower())
        with self.assertRaises(WifiSenseRefused) as ctx:
            self.lab.log_event(sid, kind="motion", note="breathing monitor in the bedroom")
        _assert_safety(self, ctx.exception.safety)
        with self.assertRaises(WifiSenseRefused):
            self.lab.calibrate(sid, "fall_test")
        self.assertEqual(self.lab.list_events(sid), [])
        self.assertEqual(self.lab.calibration_status(sid)["calibration_count"], 0)
        self.assertFalse(self.lab.summary(sid)["medical_claims"])

    def test_feedback_false_alarm_rate_math_excludes_unsure(self) -> None:
        sid = self._study()["id"]
        events = [self.lab.log_event(sid)["event"]["id"] for _ in range(4)]
        empty = self.lab.summary(sid)
        self.assertIsNone(empty["false_alarm_rate"])
        self.assertEqual(empty["decided"], 0)
        self.lab.feedback(events[0], "real")
        self.lab.feedback(events[1], "real")
        self.lab.feedback(events[2], "real")
        fourth = self.lab.feedback(events[3], "false_alarm", note="fan moved")
        self.assertEqual(fourth["event"]["outcome"], "false_alarm")
        self.assertEqual(fourth["feedback"]["outcome"], "false_alarm")
        summary = fourth["summary"]
        self.assertEqual(summary["real"], 3)
        self.assertEqual(summary["false_alarm"], 1)
        self.assertEqual(summary["unsure"], 0)
        self.assertEqual(summary["decided"], 4)
        self.assertEqual(summary["false_alarm_rate"], 0.25)
        self.assertFalse(summary["verified"])
        self.assertFalse(summary["medical_claims"])
        self.assertIn("owner feedback only", summary["note"].lower())
        fifth = self.lab.log_event(sid)["event"]["id"]
        unsure = self.lab.feedback(fifth, "unsure", note="could not tell")
        self.assertEqual(unsure["summary"]["unsure"], 1)
        self.assertEqual(unsure["summary"]["decided"], 4)
        self.assertEqual(unsure["summary"]["false_alarm_rate"], 0.25)
        with self.assertRaises(WifiSenseError):
            self.lab.feedback(events[0], "maybe")

    def test_claims_check_flags_medical_and_allows_research_note(self) -> None:
        refused = self.lab.claims_check("This detects a fall and monitors breathing.")
        self.assertTrue(refused["medical_claim"])
        self.assertFalse(refused["allowed"])
        self.assertIn("fall", refused["matched_terms"])
        self.assertIn("breathing", refused["matched_terms"])
        self.assertIn("does not detect falls", refused["honest_note"].lower())
        allowed = self.lab.claims_check("The fan changed the room signal pattern.")
        self.assertFalse(allowed["medical_claim"])
        self.assertTrue(allowed["allowed"])
        self.assertEqual(allowed["matched_terms"], [])
        self.assertIn("research note only", allowed["honest_note"].lower())
        for ordinary in ("rainfall sensor", "leaves falling", "healthy plants", "hearth motion"):
            with self.subTest(text=ordinary):
                checked = self.lab.claims_check(ordinary)
                self.assertFalse(checked["medical_claim"])
                self.assertTrue(checked["allowed"])
                self.assertEqual(checked["matched_terms"], [])

    def test_research_note_states_no_radio_and_no_medical_claims(self) -> None:
        note = self.lab.research_note()
        self.assertFalse(note["supported_hardware"])
        self.assertIn("no wi-fi radio or csi access", note["status"].lower())
        self.assertTrue(note["no_medical_claims"])
        self.assertIn("does not detect falls", note["medical_refusal"].lower())
        self.assertIn("research", note["nist_note"].lower())
        self.assertIn("802.11bf", note["nist_note"])
        self.assertIn("fcc", note["rf_note"].lower())
        self.assertIn("unencrypted", note["privacy_note"].lower())
        _assert_safety(self, note["safety"])
        ids = {row["id"] for row in note["sources"]}
        self.assertEqual(ids, {"nist-wifi-sensing", "fcc-rf-safety", "cdc-older-adult-falls", "medlineplus-first-aid", "ready-plan"})

    def test_safety_limits_privacy_and_sources(self) -> None:
        block = self.lab.safety()
        _assert_safety(self, block)
        self.assertIn("medical device", block["why"].lower())
        self.assertIn("call local emergency services", block["stop_and_get_help"].lower())
        self.assertIn("falls", MEDICAL_REFUSAL.lower())
        self.assertIn("unencrypted", PRIVACY_NOTE.lower())
        self.assertIn("does not access wi-fi radios", LIMITS.lower())
        self.assertIn("does not detect falls", LIMITS.lower())
        self.assertEqual(len(self.lab.sources()), 5)

    def test_claims_check_catches_common_medical_phrases(self) -> None:
        for phrase in (
            "blood pressure monitoring",
            "falling detection",
            "healthcare monitoring",
            "oxygen saturation",
            "heartbeat tracking",
        ):
            with self.subTest(phrase=phrase):
                result = self.lab.claims_check(phrase)
                self.assertTrue(result["medical_claim"])
                self.assertFalse(result["allowed"])
        self.assertTrue(self.lab.claims_check("rainfall sensor notes")["allowed"])

    def test_persistence_across_instances(self) -> None:
        sid = self._study()["id"]
        self._calibrate_three(sid)
        event = self.lab.log_event(sid)["event"]
        self.lab.feedback(event["id"], "real")
        again = WifiSenseLab(self.root, clock=self.clock)
        self.assertEqual(again.study_show(sid)["calibration_count"], 3)
        self.assertEqual(len(again.list_events(sid)), 1)
        self.assertEqual(again.show_event(event["id"])["outcome"], "real")
        self.assertEqual(again.summary(sid)["real"], 1)

    def test_status_counts(self) -> None:
        sid = self._study()["id"]
        self.lab.calibrate(sid, "empty_room")
        event = self.lab.log_event(sid)["event"]
        self.lab.feedback(event["id"], "real")
        data = self.lab.status()
        self.assertEqual(data["studies"], 1)
        self.assertEqual(data["enabled_studies"], 1)
        self.assertEqual(data["calibrations"], 1)
        self.assertEqual(data["events"], 1)
        self.assertEqual(data["feedback"], 1)
        self.assertFalse(data["supported_hardware"])
        self.assertFalse(data["medical_claims"])

    def test_cli_json_flow_and_medical_refusal_exit(self) -> None:
        code, out, _ = _run(
            ["study-enable", "Living room", "--space", "living room", "--consent", "--workspace", str(self.root), "--json"]
        )
        self.assertEqual(code, 0, out)
        sid = json.loads(out)["id"]
        for label in ("empty_room", "fan_on", "known_walk"):
            code, out, _ = _run(
                ["calibrate", sid, "--label", label, "--baseline", "1.5", "--variance", "0.2", "--samples", "5", "--workspace", str(self.root), "--json"]
            )
            self.assertEqual(code, 0, out)
        status = json.loads(_run(["calibration-status", sid, "--workspace", str(self.root), "--json"])[1])
        self.assertTrue(status["calibration_ready"])
        code, out, _ = _run(
            ["event-log", "--study", sid, "--kind", "motion", "--observed", "3", "--threshold", "2", "--workspace", str(self.root), "--json"]
        )
        self.assertEqual(code, 0, out)
        event = json.loads(out)
        self.assertFalse(event["verified"])
        self.assertEqual(event["event"]["outcome"], "unreviewed")
        eid = event["event"]["id"]
        code, out, _ = _run(
            ["feedback", eid, "--outcome", "false_alarm", "--note", "fan", "--workspace", str(self.root), "--json"]
        )
        self.assertEqual(code, 0, out)
        summary = json.loads(_run(["summary", "--study", sid, "--workspace", str(self.root), "--json"])[1])
        self.assertEqual(summary["false_alarm"], 1)
        self.assertEqual(summary["false_alarm_rate"], 1.0)
        code, out, _ = _run(
            ["event-log", "--study", sid, "--kind", "fall", "--workspace", str(self.root), "--json"]
        )
        self.assertEqual(code, 1, out)
        refused = json.loads(out)
        self.assertTrue(refused["refused"])
        self.assertIn("medical_refusal", refused)
        self.assertFalse(refused["medical_claims"])
        _assert_safety(self, refused["safety"])
        code, out, _ = _run(["event-log", "--study", sid, "--kind", "motion", "--note", "breathing monitor", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 1, out)
        code, out, _ = _run(["claims-check", "fall detection", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["medical_claim"])
        code, out, _ = _run(["research-note", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        self.assertFalse(json.loads(out)["supported_hardware"])
        code, out, _ = _run(["study-enable", "No consent", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 1, out)
        code, out, _ = _run(["study-enable", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 2, out)
        events = json.loads(_run(["event-list", "--study", sid, "--workspace", str(self.root), "--json"])[1])["events"]
        self.assertEqual(len(events), 1)

    def test_cli_plain_and_disable_flow(self) -> None:
        code, out, _ = _run(["study-enable", "Hall", "--consent", "--workspace", str(self.root)])
        self.assertEqual(code, 0, out)
        self.assertIn("Study enabled", out)
        fresh = WifiSenseLab(self.root, clock=self.clock)
        sid = fresh.study_list()[0]["id"]
        fresh.study_disable(sid)
        code, out, _ = _run(["study-reconsent", sid, "--workspace", str(self.root)])
        self.assertEqual(code, 1, out)
        self.assertIn("consent", out.lower())
        code, out, _ = _run(["event-show", "--workspace", str(self.root)])
        self.assertEqual(code, 2, out)
        self.assertIn("event id", out.lower())
        code, out, _ = _run(["summary", "--workspace", str(self.root)])
        self.assertEqual(code, 0, out)
        self.assertIn("false-alarm rate", out.lower())

    def test_no_network_or_radio_imports(self) -> None:
        text = (Path(__file__).resolve().parent.parent / "offgrid" / "field_wifisense.py").read_text(encoding="utf-8")
        for needle in ("import socket", "import urllib", "import requests", "import http", "from http", "from urllib"):
            self.assertNotIn(needle, text)
        self.assertNotIn("subprocess", text)
        self.assertNotIn("iw ", text)
        self.assertNotIn("iwlist", text)


if __name__ == "__main__":
    unittest.main()
