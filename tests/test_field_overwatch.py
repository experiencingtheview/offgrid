"""Tests for Guardian Overwatch MVP (local beacons and inactivity checks)."""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from offgrid import field_sources
from offgrid.field_overwatch import (
    DRONE_NOTE,
    DRONE_SOURCES,
    LIMITS,
    PRIVACY_NOTE,
    Overwatch,
    OverwatchError,
    OverwatchRefused,
    add_arguments,
    handle_cli,
)


class FakeClock:
    def __init__(self, start: float = 1_800_000_000.0) -> None:
        self.seconds = float(start)

    def __call__(self) -> float:
        return self.seconds

    def advance(self, *, minutes: float = 0.0, seconds: float = 0.0) -> None:
        self.seconds += minutes * 60.0 + seconds


def _safety_complete(test: unittest.TestCase, block) -> None:
    for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
        test.assertTrue(block.get(key), key)
    test.assertTrue(block["sources"])
    for source in block["sources"]:
        test.assertIn(source["id"], field_sources.SOURCES)
        test.assertTrue(source["url"].startswith("https://"))


class OverwatchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.clock = FakeClock()
        self.overwatch = Overwatch(self.root, clock=self.clock)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _person(self, **kwargs):
        return self.overwatch.person_add("Maya", consent=True, **kwargs)

    # -- consent and people ----------------------------------------------
    def test_consent_is_required_and_refusal_has_safety(self) -> None:
        with self.assertRaises(OverwatchRefused) as ctx:
            self.overwatch.person_add("Maya")
        self.assertIn("consent", str(ctx.exception).lower())
        self.assertTrue(ctx.exception.safety)
        _safety_complete(self, ctx.exception.safety)
        self.assertEqual(self.overwatch.person_list(), [])

    def test_person_add_validation_and_persistence(self) -> None:
        with self.assertRaises(OverwatchError):
            self.overwatch.person_add("", consent=True)
        with self.assertRaises(OverwatchError):
            self.overwatch.person_add("Maya", consent=True, interval_minutes=4)
        with self.assertRaises(OverwatchError):
            self.overwatch.person_add("Maya", consent=True, grace_minutes=241)
        person = self.overwatch.person_add(
            "Maya",
            consent=True,
            interval_minutes=45,
            grace_minutes=10,
            contact_label="Sam",
            last_known="North field",
            note="lone worker",
        )
        ident = person["person"]["id"]
        self.assertTrue(person["person"]["consent"])
        self.assertTrue(person["person"]["active"])
        self.assertEqual(person["messages_sent"], 0)
        _safety_complete(self, person["safety"])
        again = Overwatch(self.root, clock=self.clock)
        self.assertEqual(again.person_show(ident)["name"], "Maya")
        self.assertEqual(again.person_list()[0]["interval_minutes"], 45)

    def test_revoke_stops_monitoring_and_reconsent_needs_consent(self) -> None:
        ident = self._person()["person"]["id"]
        self.overwatch.beacon(ident, location="Home")
        revoked = self.overwatch.person_revoke(ident, reason="trip ended")
        self.assertFalse(revoked["person"]["consent"])
        self.assertFalse(revoked["person"]["active"])
        self.assertEqual(revoked["messages_sent"], 0)
        self.clock.advance(minutes=500)
        result = self.overwatch.check()
        self.assertEqual(result["checked"], 0)
        self.assertEqual(result["alerts"], [])
        self.assertEqual(len(self.overwatch.person_list()), 1)
        with self.assertRaises(OverwatchRefused) as ctx:
            self.overwatch.person_reconsent(ident)
        _safety_complete(self, ctx.exception.safety)
        restored = self.overwatch.person_reconsent(ident, consent=True)
        self.assertTrue(restored["person"]["active"])
        self.assertTrue(restored["person"]["consent"])
        self.assertEqual(self.overwatch.person_show(ident)["name"], "Maya")

    # -- beacon and last-known -------------------------------------------
    def test_beacon_updates_last_known_history_and_sends_nothing(self) -> None:
        ident = self._person()["person"]["id"]
        result = self.overwatch.beacon(ident, location="South gate", note="all fine")
        self.assertTrue(result["ok"])
        self.assertEqual(result["last_known"], "South gate")
        self.assertEqual(result["messages_sent"], 0)
        self.assertIn("No one was contacted", result["message"])
        person = self.overwatch.person_show(ident)
        self.assertEqual(person["last_beacon_at"], result["last_beacon_at"])
        self.assertEqual(len(person["history"]), 1)
        second = self.overwatch.beacon(ident, at=result["last_beacon_at"])
        self.assertEqual(second["last_known"], "South gate")
        self.assertEqual(len(self.overwatch.person_show(ident)["history"]), 2)
        with self.assertRaises(OverwatchError):
            self.overwatch.beacon(ident, at="not-a-time")

    def test_beacon_refused_when_revoked_or_unknown(self) -> None:
        ident = self._person()["person"]["id"]
        self.overwatch.person_revoke(ident)
        with self.assertRaises(OverwatchRefused) as ctx:
            self.overwatch.beacon(ident)
        _safety_complete(self, ctx.exception.safety)
        with self.assertRaises(OverwatchError):
            self.overwatch.beacon("missing")

    def test_last_known_has_age_and_no_gps_note(self) -> None:
        ident = self._person(last_known="Barn")["person"]["id"]
        self.clock.advance(minutes=20)
        result = self.overwatch.last_known(ident)
        self.assertEqual(result["last_known"], "Barn")
        self.assertTrue(result["has_location"])
        self.assertEqual(result["age_minutes"], 20.0)
        self.assertIn("does not use gps", result["note"].lower())
        self.assertEqual(result["last_known_at"], result["last_known_at"])

    # -- inactivity check -------------------------------------------------
    def test_check_ok_watch_and_overdue_statuses(self) -> None:
        ident = self._person(interval_minutes=60, grace_minutes=15)["person"]["id"]
        self.overwatch.beacon(ident)
        self.clock.advance(minutes=30)
        ok = self.overwatch.check()
        self.assertEqual(ok["checked"], 1)
        self.assertEqual(ok["alerts"], [])
        self.assertEqual(ok["people"][0]["status"], "ok")
        self.assertEqual(ok["people"][0]["elapsed_minutes"], 30.0)
        self.assertEqual(ok["messages_sent"], 0)

        self.clock.advance(minutes=35)
        watch = self.overwatch.check()
        self.assertEqual(watch["people"][0]["status"], "inactivity_watch")
        self.assertEqual(len(watch["alerts"]), 1)
        alert = watch["alerts"][0]
        self.assertEqual(alert["level"], "warning")
        self.assertEqual(alert["type"], "check_in_inactivity_watch")
        self.assertEqual(alert["person_id"], ident)
        _safety_complete(self, alert)
        self.assertIn("sent no automatic message", alert["safe_procedure"].lower())
        self.assertEqual(watch["messages_sent"], 0)

        self.clock.advance(minutes=15)
        overdue = self.overwatch.check()
        self.assertEqual(overdue["people"][0]["status"], "overdue")
        alert = overdue["alerts"][0]
        self.assertEqual(alert["level"], "critical")
        self.assertEqual(alert["type"], "check_in_overdue")
        _safety_complete(self, alert)
        self.assertIn("call local emergency services", alert["stop_and_get_help"].lower())
        self.assertEqual(overdue["messages_sent"], 0)

    def test_no_beacon_starts_as_no_beacon_then_escalates(self) -> None:
        ident = self._person(interval_minutes=30, grace_minutes=5)["person"]["id"]
        self.clock.advance(minutes=10)
        first = self.overwatch.check()
        self.assertEqual(first["people"][0]["status"], "no_beacon")
        self.assertEqual(first["alerts"], [])
        self.clock.advance(minutes=25)
        watch = self.overwatch.check()
        self.assertEqual(watch["people"][0]["status"], "inactivity_watch")
        self.clock.advance(minutes=10)
        overdue = self.overwatch.check()
        self.assertEqual(overdue["people"][0]["status"], "overdue")
        self.assertEqual(overdue["messages_sent"], 0)

    def test_explicit_now_controls_check_time(self) -> None:
        ident = self._person(interval_minutes=10, grace_minutes=0)["person"]["id"]
        self.overwatch.beacon(ident, at="2026-12-22T09:00:00Z")
        result = self.overwatch.check(now="2026-12-22T09:15:00Z")
        self.assertEqual(result["people"][0]["elapsed_minutes"], 15.0)
        self.assertEqual(result["people"][0]["status"], "overdue")
        with self.assertRaises(OverwatchError):
            self.overwatch.check(now="bad")

    # -- contact plan -----------------------------------------------------
    def test_contact_set_and_plan_send_no_messages(self) -> None:
        ident = self._person()["person"]["id"]
        saved = self.overwatch.contact_set(
            ident, contact_label="Sam next door", meeting_place="Front porch", note="knock first"
        )
        self.assertEqual(saved["contact_label"], "Sam next door")
        self.assertEqual(saved["messages_sent"], 0)
        plan = self.overwatch.contact_plan(ident)
        self.assertEqual(plan["messages_sent"], 0)
        joined = " ".join(plan["steps"]).lower()
        self.assertIn("sam next door", joined)
        self.assertIn("front porch", joined)
        self.assertIn("local emergency services", joined)
        self.assertIn("no messages", joined)
        _safety_complete(self, plan["safety"])

    # -- drone later legal ------------------------------------------------
    def test_drone_note_is_unsupported_with_faa_legal_notes(self) -> None:
        note = self.overwatch.drone_note()
        self.assertFalse(note["supported"])
        self.assertIn("not implemented", note["status"].lower())
        joined = " ".join(note["legal_notes"]).lower()
        for needle in ("250 grams", "0.55", "trust", "visual line of sight", "400 feet", "part 107", "waiver", "privacy", "remote id"):
            self.assertIn(needle, joined)
        self.assertEqual({s["id"] for s in note["sources"]}, set(DRONE_SOURCES))
        _safety_complete(self, note["safety"])
        self.assertIn("local emergency services", note["safety"]["stop_and_get_help"].lower())

    def test_drone_command_is_always_refused(self) -> None:
        with self.assertRaises(OverwatchRefused) as ctx:
            self.overwatch.drone_command("fly to the north field")
        self.assertIn("does not control drones", str(ctx.exception).lower())
        _safety_complete(self, ctx.exception.safety)
        self.assertIn("never fly near emergency aircraft", ctx.exception.safety["stop_and_get_help"].lower())
        self.assertEqual(self.overwatch.person_list(), [])

    # -- integration and safety ------------------------------------------
    def test_radio_status_without_pairing(self) -> None:
        radio = self.overwatch.radio_status()
        self.assertFalse(radio["paired"])
        self.assertIn("stay local", radio["note"].lower())

    def test_radio_status_with_convoy_hides_channel_key(self) -> None:
        from offgrid.field_convoy import Convoy

        convoy = Convoy(self.root, clock=self.clock)
        convoy.create("Camp Convoy", "Maya rig")
        pairing = convoy.radio_pairing()["convoy"]
        raw_channel = pairing["channel"]
        raw_key = pairing["key"]
        radio = self.overwatch.radio_status()
        self.assertTrue(radio["paired"])
        self.assertEqual(radio["channel"], "[hidden]")
        payload = json.dumps(radio)
        self.assertNotIn(raw_channel, payload)
        self.assertNotIn(raw_key, payload)
        self.assertNotIn(raw_key, json.dumps(self.overwatch.status()))
        self.assertNotIn(raw_channel, json.dumps(self.overwatch.status()))

    def test_safety_block_is_complete_with_official_sources(self) -> None:
        block = self.overwatch.safety()
        _safety_complete(self, block)
        self.assertIn("not a medical alert device", LIMITS.lower())
        self.assertIn("never calls", LIMITS.lower())
        self.assertIn("unencrypted", PRIVACY_NOTE.lower())
        self.assertIn("drone", DRONE_NOTE.lower())
        self.assertIn("not proof", block["why"].lower())
        self.assertIn("call local emergency services", block["stop_and_get_help"].lower())
        self.assertIn("poison help", block["stop_and_get_help"].lower())

    def test_status_counts_and_no_messages(self) -> None:
        first = self._person()["person"]["id"]
        second = self._person()["person"]["id"]
        self.overwatch.beacon(first, location="Home")
        self.overwatch.person_revoke(second)
        status = self.overwatch.status()
        self.assertEqual(status["people"], 2)
        self.assertEqual(status["active"], 1)
        self.assertEqual(status["revoked"], 1)
        self.assertEqual(status["beacons_recorded"], 1)
        self.assertEqual(status["messages_sent"], 0)
        self.assertFalse(status["drone"]["supported"])
        self.assertFalse(status["radio"]["paired"])
        _safety_complete(self, status["safety"])

    def test_duplicate_person_names_need_an_id(self) -> None:
        first = self._person()["person"]["id"]
        self._person()
        with self.assertRaises(OverwatchError):
            self.overwatch.person_show("Maya")
        self.assertEqual(self.overwatch.person_show(first)["id"], first)

    def test_module_has_no_network_imports(self) -> None:
        text = (Path(__file__).resolve().parent.parent / "offgrid" / "field_overwatch.py").read_text(encoding="utf-8")
        for needle in ("import socket", "import urllib", "import requests", "from urllib", "from http", "import http.client"):
            self.assertNotIn(needle, text)


class OverwatchCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.parser = argparse.ArgumentParser(prog="offgrid overwatch")
        add_arguments(self.parser)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _run(self, argv):
        args = self.parser.parse_args([*argv, "--workspace", str(self.root)])
        out = io.StringIO()
        with redirect_stdout(out):
            code = handle_cli(args)
        return code, out.getvalue()

    def test_cli_person_beacon_check_and_refusal_codes(self) -> None:
        code, out = self._run(["person-add", "Maya", "--consent", "--interval", "60", "--grace", "15", "--json"])
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        ident = data["person"]["id"]
        self.assertTrue(ident)

        code, out = self._run(["beacon", "--person", ident, "--location", "Home", "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["last_known"], "Home")

        code, out = self._run(["check", "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["people"][0]["status"], "ok")

        code, out = self._run(["contact-set", "--person", ident, "--contact", "Sam", "--meeting-place", "Porch", "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["contact_label"], "Sam")

        code, out = self._run(["last-known", ident, "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["last_known"], "Home")

        code, out = self._run(["contact-plan", ident, "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["messages_sent"], 0)

        code, out = self._run(["drone-note", "--json"])
        self.assertEqual(code, 0, out)
        self.assertFalse(json.loads(out)["supported"])

        code, out = self._run(["drone-command", "--command", "fly over the field", "--json"])
        self.assertEqual(code, 1, out)
        refusal = json.loads(out)
        self.assertFalse(refusal["ok"])
        self.assertIn("safety", refusal)
        _safety_complete(self, refusal["safety"])

        code, out = self._run(["person-revoke", ident, "--json"])
        self.assertEqual(code, 0, out)
        self.assertFalse(json.loads(out)["person"]["active"])

        code, out = self._run(["beacon", "--person", ident, "--json"])
        self.assertEqual(code, 1, out)
        self.assertIn("safety", json.loads(out))

    def test_cli_consent_refusal_and_bad_input(self) -> None:
        code, out = self._run(["person-add", "Maya", "--json"])
        self.assertEqual(code, 1, out)
        data = json.loads(out)
        self.assertFalse(data["ok"])
        _safety_complete(self, data["safety"])

        code, out = self._run(["person-add", "Maya", "--consent", "--interval", "2", "--json"])
        self.assertEqual(code, 2, out)
        self.assertIn("error", json.loads(out))

        code, out = self._run(["last-known", "missing", "--json"])
        self.assertEqual(code, 2, out)

    def test_cli_check_exits_one_on_overdue(self) -> None:
        code, out = self._run(["person-add", "Maya", "--consent", "--interval", "5", "--grace", "0", "--json"])
        self.assertEqual(code, 0, out)
        ident = json.loads(out)["person"]["id"]
        code, out = self._run(["beacon", "--person", ident, "--at", "2026-12-22T09:00:00Z", "--json"])
        self.assertEqual(code, 0, out)
        code, out = self._run(["check", "--now", "2026-12-22T09:10:00Z", "--json"])
        self.assertEqual(code, 1, out)
        data = json.loads(out)
        self.assertEqual(data["people"][0]["status"], "overdue")
        self.assertEqual(data["messages_sent"], 0)
        _safety_complete(self, data["alerts"][0])

    def test_cli_safety_sources_and_status(self) -> None:
        code, out = self._run(["safety", "--json"])
        self.assertEqual(code, 0, out)
        _safety_complete(self, json.loads(out))
        code, out = self._run(["sources", "--json"])
        self.assertEqual(code, 0, out)
        self.assertGreaterEqual(len(json.loads(out)["sources"]), 7)
        code, out = self._run(["status", "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["messages_sent"], 0)


if __name__ == "__main__":
    unittest.main()
