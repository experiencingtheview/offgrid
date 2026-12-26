"""Tests for convoy mode: consent, private channel and revocation."""

from __future__ import annotations

import argparse
import io
import json
import secrets
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from offgrid import field_convoy
from offgrid.field_convoy import (
    COVERAGE_NOTE,
    Convoy,
    ConvoyError,
    LocalRadioTransport,
)
from offgrid.field_log import recent
from offgrid.private_state import read_private_json


def _cli(argv, root):
    parser = argparse.ArgumentParser(prog="offgrid")
    sub = parser.add_subparsers(dest="command")
    convoy = sub.add_parser("convoy")
    field_convoy.add_arguments(convoy)
    convoy.add_argument("--workspace", default=str(root))
    args = parser.parse_args(["convoy"] + list(argv))
    out = io.StringIO()
    with redirect_stdout(out):
        code = field_convoy.handle_cli(args)
    return code, out.getvalue()


class ConvoyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.radio = self.base / "radio.jsonl"
        self.rig_a = self.base / "rig-a"
        self.rig_b = self.base / "rig-b"
        self.rig_a.mkdir()
        self.rig_b.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def _convoy(self, root):
        return Convoy(root, radio_path=self.radio)

    def _pair(self):
        a = self._convoy(self.rig_a)
        b = self._convoy(self.rig_b)
        a.create("Camp Convoy", "Rig A")
        invite = a.invite_code()
        b.join(invite, consent=True, label="Rig B")
        return a, b, invite

    def _key(self, root):
        raw = read_private_json(root, root / ".offgrid" / "field" / "convoy.json")
        return raw["convoy"]["key"]

    def test_create_shares_nothing_and_broadcasts_nothing(self):
        a = self._convoy(self.rig_a)
        status = a.create("Camp Convoy", "Rig A")
        self.assertTrue(status["in_convoy"])
        self.assertFalse(status["share_alerts"])
        self.assertFalse(status["share_location"])
        self.assertFalse(self.radio.exists())
        # Nothing went to the radio, and the record only holds the local decision.
        entries = recent(self.rig_a)
        self.assertEqual([entry["category"] for entry in entries], ["decision"])
        self.assertIn("No alerts or location are shared", entries[0]["detail"])

    def test_invite_code_is_explicit_and_hides_key_from_preview(self):
        a = self._convoy(self.rig_a)
        a.create("Camp Convoy", "Rig A")
        code = a.invite_code()
        self.assertTrue(code.startswith("ogc1."))
        preview = field_convoy.preview_invite(code)
        self.assertEqual(preview["channel"], a.status()["convoy"]["channel"])
        self.assertNotIn("key", preview)
        key_hex = self._key(self.rig_a)
        self.assertNotIn(key_hex, json.dumps(preview))
        self.assertNotIn(key_hex, json.dumps(recent(self.rig_a)))

    def test_join_without_consent_is_refused(self):
        a = self._convoy(self.rig_a)
        a.create("Camp Convoy", "Rig A")
        b = self._convoy(self.rig_b)
        with self.assertRaises(ConvoyError) as ctx:
            b.join(a.invite_code())
        self.assertIn("--consent", str(ctx.exception))
        self.assertFalse(b.status()["in_convoy"])
        self.assertFalse((self.rig_b / ".offgrid" / "field" / "convoy.json").exists())

    def test_join_shares_nothing_until_switches_are_on(self):
        a, b, _invite = self._pair()
        status = b.status()
        self.assertTrue(status["in_convoy"])
        self.assertFalse(status["share_alerts"])
        self.assertFalse(status["share_location"])
        with self.assertRaises(ConvoyError) as ctx:
            b.send_alert("water at the pump")
        self.assertIn("Alerts sharing is off", str(ctx.exception))
        with self.assertRaises(ConvoyError) as ctx:
            b.share_location(10.0, 20.0)
        self.assertIn("Location sharing is off", str(ctx.exception))
        self.assertFalse(self.radio.exists())

    def test_two_rigs_exchange_alert_and_location_after_opt_in(self):
        a, b, _invite = self._pair()
        for rig in (a, b):
            rig.set_share("alerts", True)
            rig.set_share("location", True)
        b.send_alert("Water tank is low")
        result = a.receive()
        self.assertEqual(len(result["accepted"]), 1)
        entry = result["accepted"][0]
        self.assertEqual(entry["kind"], "alert")
        self.assertEqual(entry["text"], "Water tank is low")
        self.assertEqual(entry["from_label"], "Rig B")
        a.share_location(44.5, -110.25)
        result = b.receive()
        kinds = {(item["kind"], item.get("lat"), item.get("lon")) for item in result["accepted"]}
        self.assertIn(("location", 44.5, -110.25), kinds)
        # The inbox keeps the received alert too.
        inbox = a.status()["inbox"]
        self.assertEqual(inbox[0]["text"], "Water tank is low")

    def test_location_range_is_checked(self):
        a, b, _invite = self._pair()
        b.set_share("location", True)
        for lat, lon in ((91, 0), (-91, 0), (0, 181), (0, -181), ("x", 0)):
            with self.subTest(lat=lat, lon=lon):
                with self.assertRaises(ConvoyError):
                    b.share_location(lat, lon)

    def test_tampered_ciphertext_is_rejected(self):
        a, b, _invite = self._pair()
        a.set_share("alerts", True)
        b.set_share("alerts", True)
        b.send_alert("hello")
        lines = self.radio.read_text(encoding="utf-8").splitlines()
        envelope = json.loads(lines[0])
        cipher = envelope["ct"]
        envelope["ct"] = ("00" if cipher[:2] != "00" else "ff") + cipher[2:]
        self.radio.write_text(json.dumps(envelope) + "\n", encoding="utf-8")
        result = a.receive()
        self.assertEqual(result["accepted"], [])
        self.assertEqual(result["rejected"]["bad_mac"], 1)

    def test_wrong_key_and_unknown_convoy_are_rejected(self):
        a, b, _invite = self._pair()
        a.set_share("alerts", True)
        b.set_share("alerts", True)
        convoy_b = b._load()["convoy"]
        forged = b._seal(
            dict(convoy_b, key=secrets.token_bytes(32).hex()),
            b._load()["member_id"],
            "alert",
            {"kind": "alert", "text": "forged", "at": "2026-01-01T00:00:00Z"},
        )
        other = b._seal(
            dict(convoy_b, id="another-convoy", key=a._load()["convoy"]["key"]),
            b._load()["member_id"],
            "alert",
            {"kind": "alert", "text": "other", "at": "2026-01-01T00:00:00Z"},
        )
        LocalRadioTransport(self.radio).send(forged)
        LocalRadioTransport(self.radio).send(other)
        result = a.receive()
        self.assertEqual(result["accepted"], [])
        self.assertEqual(result["rejected"]["bad_mac"], 1)
        self.assertEqual(result["rejected"]["wrong_convoy"], 1)

    def test_replay_is_rejected(self):
        a, b, _invite = self._pair()
        a.set_share("alerts", True)
        b.set_share("alerts", True)
        b.send_alert("once")
        first = a.receive()
        self.assertEqual(len(first["accepted"]), 1)
        line = self.radio.read_text(encoding="utf-8").strip()
        with self.radio.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
        second = a.receive()
        self.assertEqual(second["accepted"], [])
        self.assertGreaterEqual(second["rejected"]["replay"], 1)

    def test_revoke_alerts_stops_sending_and_location_revoke_works(self):
        a, b, _invite = self._pair()
        b.set_share("alerts", True)
        b.set_share("location", True)
        status = b.revoke("alerts")
        self.assertFalse(status["share_alerts"])
        self.assertTrue(status["share_location"])
        with self.assertRaises(ConvoyError):
            b.send_alert("no longer allowed")
        status = b.revoke("location")
        self.assertFalse(status["share_location"])
        status = a.set_share("alerts", True)
        self.assertTrue(status["share_alerts"])
        status = a.revoke("all")
        self.assertFalse(status["share_alerts"])
        self.assertFalse(status["share_location"])
        self.assertEqual(status["inbox"], [])

    def test_revoke_member_rotates_key_and_old_invite_fails(self):
        a, b, old_invite = self._pair()
        old_key = self._key(self.rig_a)
        a.set_share("alerts", True)
        b.set_share("alerts", True)
        b.send_alert("hello before removal")
        a.receive()
        members = a.status()["members"]
        member_b = [m["id"] for m in members if not m["this_rig"]][0]
        status = a.revoke("member", member_b)
        new_key = self._key(self.rig_a)
        self.assertNotEqual(old_key, new_key)
        self.assertEqual(len(status["members"]), 1)
        new_invite = a.invite_code()
        self.assertNotEqual(old_invite, new_invite)
        # The removed rig left and tries to use the old code again on the same rig.
        b.leave(confirm=True)
        with self.assertRaises(ConvoyError) as ctx:
            b.join(old_invite, consent=True)
        self.assertIn("replaced", str(ctx.exception))
        b.join(new_invite, consent=True, label="Rig B")
        b.set_share("alerts", True)
        b.send_alert("after rotation")
        result = a.receive()
        self.assertEqual(len(result["accepted"]), 1)
        # A message sealed with the old key no longer verifies.
        old_convoy = dict(a._load()["convoy"], key=old_key)
        stale = a._seal(
            old_convoy,
            "deadbeef",
            "alert",
            {"kind": "alert", "text": "old key", "at": "2026-01-01T00:00:00Z"},
        )
        LocalRadioTransport(self.radio).send(stale)
        again = a.receive()
        self.assertEqual(again["accepted"], [])
        self.assertGreaterEqual(again["rejected"]["bad_mac"], 1)

    def test_leave_clears_pairing_and_key(self):
        a, _b, _invite = self._pair()
        key_hex = self._key(self.rig_a)
        with self.assertRaises(ConvoyError):
            a.leave()
        result = a.leave(confirm=True)
        self.assertFalse(result["ok"] is False)
        self.assertFalse(a.status()["in_convoy"])
        raw = (self.rig_a / ".offgrid" / "field" / "convoy.json").read_text(encoding="utf-8")
        self.assertNotIn(key_hex, raw)
        with self.assertRaises(ConvoyError):
            a.send_alert("nothing to send to")

    def test_key_and_invite_never_reach_the_action_record(self):
        a, b, invite = self._pair()
        key_a = self._key(self.rig_a)
        key_b = self._key(self.rig_b)
        b.set_share("alerts", True)
        b.send_alert("hello convoy")
        a.receive()
        a.revoke("member", [m["id"] for m in a.status()["members"] if not m["this_rig"]][0])
        for root in (self.rig_a, self.rig_b):
            log_text = (root / ".offgrid" / "field" / "actions.json").read_text(encoding="utf-8")
            self.assertNotIn(key_a, log_text)
            self.assertNotIn(key_b, log_text)
            self.assertNotIn(invite, log_text)
            self.assertNotIn("ogc1.", log_text)

    def test_coverage_note_is_always_shown(self):
        a = self._convoy(self.rig_a)
        self.assertIn(COVERAGE_NOTE, a.status()["coverage_note"])
        data = a.create("Camp Convoy", "Rig A")
        self.assertIn(COVERAGE_NOTE, data["coverage_note"])
        a.set_share("alerts", True)
        sent = a.send_alert("test")
        self.assertIn("does not promise coverage", sent["coverage_note"])
        self.assertIn("does not promise coverage", field_convoy.__doc__)

    def test_cli_flow_plain_language(self):
        code, out = _cli(["create", "Camp", "Convoy", "--member", "Rig A"], self.rig_a)
        self.assertEqual(code, 0)
        self.assertIn("Share alerts: off", out)
        self.assertIn("does not promise coverage", out)
        code, out = _cli(["invite"], self.rig_a)
        self.assertEqual(code, 0)
        self.assertIn("ogc1.", out)
        self.assertIn("only to people you trust", out)
        invite = [line.strip() for line in out.splitlines() if line.startswith("ogc1.")][0]
        code, out = _cli(["join", invite], self.rig_b)
        self.assertEqual(code, 1)
        self.assertIn("--consent", out)
        code, out = _cli(["join", invite, "--consent", "--name", "Rig B"], self.rig_b)
        self.assertEqual(code, 0)
        self.assertIn("Share location: off", out)
        code, out = _cli(["share", "alerts", "on"], self.rig_b)
        self.assertEqual(code, 0)
        code, out = _cli(["send", "Water", "low", "--radio", str(self.radio)], self.rig_b)
        self.assertEqual(code, 0)
        code, out = _cli(["inbox", "--radio", str(self.radio)], self.rig_a)
        self.assertEqual(code, 0)
        self.assertIn("New convoy messages: 1", out)
        code, out = _cli(["leave"], self.rig_b)
        self.assertEqual(code, 1)
        code, out = _cli(["leave", "--yes"], self.rig_b)
        self.assertEqual(code, 0)
        self.assertIn("left the convoy", out)


if __name__ == "__main__":
    unittest.main()
