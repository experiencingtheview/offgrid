"""Tests for Convoy Telepathy: mesh store-and-forward and honest last-heard."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import argparse

from offgrid import field_telepathy
from offgrid.field_convoy import Convoy, LocalRadioTransport
from offgrid.field_telepathy import (
    COVERAGE_NOTE,
    LAST_HEARD_NOTE,
    MAX_HOPS,
    STALE_AFTER_SECONDS,
    Telepathy,
    TelepathyError,
)


class Clock:
    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class ToggleTransport:
    def __init__(self, inner: LocalRadioTransport) -> None:
        self.inner = inner
        self.online = True

    def send(self, envelope) -> None:
        if not self.online:
            raise OSError("radio off")
        self.inner.send(envelope)

    def receive(self):
        return self.inner.receive()


class StaticTransport:
    def __init__(self, envelopes) -> None:
        self.envelopes = list(envelopes)
        self.sent = []

    def send(self, envelope) -> None:
        self.sent.append(dict(envelope))

    def receive(self):
        return [dict(item) for item in self.envelopes]


def _run(argv):
    parser = argparse.ArgumentParser(prog="offgrid telepathy")
    field_telepathy.add_arguments(parser)
    argv = list(argv)
    if argv and argv[0] == "telepathy":
        argv = argv[1:]
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = field_telepathy.handle_cli(parser.parse_args(argv))
    return code, out.getvalue(), err.getvalue()


class TelepathyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.radio = self.base / "radio.jsonl"
        self.clock = Clock()
        self.a = self.base / "a"
        self.b = self.base / "b"
        self.c = self.base / "c"
        for path in (self.a, self.b, self.c):
            path.mkdir()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _convoy(self, root: Path) -> Convoy:
        return Convoy(root, radio_path=self.radio, clock=self.clock)

    def _pair(self, *roots: Path) -> list:
        owner = roots[0]
        created = self._convoy(owner).create("Alpha", "Rig A")
        self.assertTrue(created["in_convoy"])
        invite = self._convoy(owner).invite_code()
        for index, root in enumerate(roots[1:], start=2):
            joined = self._convoy(root).join(invite, consent=True, label=f"Rig {index}")
            self.assertTrue(joined["in_convoy"])
        return [Telepathy(root, radio_path=self.radio, clock=self.clock) for root in roots]

    def test_pairing_required_and_status_is_honest(self) -> None:
        telepathy = Telepathy(self.a, radio_path=self.radio, clock=self.clock)
        status = telepathy.status()
        self.assertFalse(status["paired"])
        self.assertIn("convoy create", status["message"])
        self.assertEqual(status["peers"], [])
        with self.assertRaises(TelepathyError):
            telepathy.send_status("hello")
        with self.assertRaises(TelepathyError):
            telepathy.receive()
        self.assertEqual(telepathy.sources(), [])
        self.assertEqual(
            telepathy.shares(),
            {"position": False, "status": False, "pin": False, "town": False, "road": False},
        )

    def test_share_needs_consent_and_is_revocable(self) -> None:
        a, _b = self._pair(self.a, self.b)
        with self.assertRaises(TelepathyError):
            a.share("position", True)
        result = a.share("position", True, consent=True)
        self.assertTrue(result["shares"]["position"])
        self.assertTrue(a.shares()["position"])
        a.share("position", False)
        self.assertFalse(a.shares()["position"])
        with self.assertRaises(TelepathyError):
            a.send_position(40.0, -105.0)
        with self.assertRaises(TelepathyError):
            a.share("cameras", True, consent=True)

    def test_road_kind_and_share_off_drops_queued_outbox(self) -> None:
        self._pair(self.a, self.b)
        transport = ToggleTransport(LocalRadioTransport(self.radio))
        tele = Telepathy(self.a, transport=transport, clock=self.clock)
        with self.assertRaises(TelepathyError):
            tele.share("road", True)
        tele.share("road", True, consent=True)
        tele.share("status", True, consent=True)
        transport.online = False
        queued_road = tele.send_raw(
            "road",
            {
                "location": "Creek crossing",
                "condition": "flooded",
                "confidence": "high",
                "observed_at": "2023-11-14T22:00:00Z",
                "notes": "",
            },
        )
        self.assertTrue(queued_road["queued"])
        queued_status = tele.send_status("still here")
        self.assertTrue(queued_status["queued"])
        self.assertEqual(sorted(row["kind"] for row in tele.outbox()), ["road", "status"])
        transport.online = True
        flushed = tele.flush("road")
        self.assertEqual(flushed["sent_outbox"], 1)
        self.assertEqual(flushed["failed_outbox"], 0)
        self.assertEqual([row["kind"] for row in tele.outbox()], ["status"])
        dropped = tele.share("status", False)
        self.assertEqual(dropped["dropped_queued"], 1)
        self.assertEqual(tele.outbox(), [])
        with self.assertRaises(TelepathyError):
            tele.flush("cameras")

    def test_two_rigs_exchange_position_status_and_pin(self) -> None:
        a, b = self._pair(self.a, self.b)
        for rig in (a, b):
            for kind in ("position", "status", "pin", "town"):
                rig.share(kind, True, consent=True)
        sent = a.send_position(40.123456, -105.654321, label="north gate")
        self.assertTrue(sent["sent"])
        self.assertTrue(a.send_status("all okay", state="ok")["sent"])
        self.assertTrue(a.send_pin("spring", 40.2, -105.1, note="slow flow")["sent"])

        received = b.receive()
        self.assertTrue(received["ok"])
        self.assertEqual(len(received["accepted"]), 3)
        self.assertGreaterEqual(received["relayed"], 1)

        peers = b.peers()
        self.assertEqual(len(peers), 1)
        peer = peers[0]
        self.assertEqual(peer["label"], "Rig A")
        self.assertEqual(peer["freshness"], "fresh")
        self.assertEqual(peer["last_heard_display"], "just now")
        self.assertEqual(peer["position"]["lat"], 40.12346)
        self.assertEqual(peer["position"]["lon"], -105.65432)
        self.assertIn("not live tracking", peer["position"]["note"])
        self.assertEqual(peer["status"]["text"], "all okay")

        pins = b.pins()
        self.assertEqual(len(pins), 1)
        self.assertEqual(pins[0]["name"], "spring")
        self.assertFalse(pins[0]["verified_by_offgrid"])
        self.assertIn("did not verify", pins[0]["pin_note"])
        self.assertEqual(pins[0]["origin_label"], "Rig A")

        status = b.status()
        self.assertTrue(status["paired"])
        self.assertNotIn("key", json.dumps(status))
        state_text = (self.b / ".offgrid" / "field" / "telepathy.json").read_text(encoding="utf-8")
        self.assertNotIn("key", state_text)

    def test_last_heard_goes_stale_and_never_predicts_position(self) -> None:
        a, b = self._pair(self.a, self.b)
        for rig in (a, b):
            rig.share("position", True, consent=True)
        a.send_position(10.0, 20.0, label="camp")
        b.receive()
        before = b.peers()[0]
        self.clock.advance(STALE_AFTER_SECONDS + 1)
        after = b.peers()[0]
        self.assertEqual(after["freshness"], "stale")
        self.assertIn("- may be old", after["last_heard_display"])
        self.assertGreater(after["last_heard_age_seconds"], STALE_AFTER_SECONDS)
        self.assertEqual(after["position"]["lat"], before["position"]["lat"])
        self.assertEqual(after["position"]["lon"], before["position"]["lon"])

        # A peer record without a heard time must show unknown, not a guess.
        state_path = self.b / ".offgrid" / "field" / "telepathy.json"
        raw = json.loads(state_path.read_text(encoding="utf-8"))
        raw["peers"]["ghost"] = {"label": "Ghost", "last_heard_at": "", "last_heard_seq": 0}
        state_path.write_text(json.dumps(raw), encoding="utf-8")
        peers = {row["id"]: row for row in b.peers()}
        self.assertEqual(peers["ghost"]["freshness"], "unknown")
        self.assertEqual(peers["ghost"]["last_heard_display"], "unknown")
        self.assertIsNone(peers["ghost"]["position"])
        self.assertIn("not live location", LAST_HEARD_NOTE)

    def test_offline_queue_then_flush_delivers(self) -> None:
        a, b = self._pair(self.a, self.b)
        for rig in (a, b):
            rig.share("status", True, consent=True)
        toggle = ToggleTransport(LocalRadioTransport(self.radio))
        b = Telepathy(self.b, transport=toggle, clock=self.clock)
        toggle.online = False
        queued = b.send_status("need water", state="need-help")
        self.assertFalse(queued["ok"])
        self.assertTrue(queued["queued"])
        self.assertIn("store-and-forward", queued["message"])
        self.assertEqual(len(b.outbox()), 1)
        self.assertTrue(a.receive()["ok"])
        self.assertEqual(a.peers(), [])
        toggle.online = True
        flushed = b.flush()
        self.assertEqual(flushed["sent_outbox"], 1)
        self.assertEqual(flushed["outbox_remaining"], 0)
        result = a.receive()
        self.assertEqual(len(result["accepted"]), 1)
        self.assertEqual(a.peers()[0]["status"]["state"], "need-help")
        self.assertEqual(a.peers()[0]["status"]["text"], "need water")

    def test_store_and_forward_relay_dedupes(self) -> None:
        a, b, c = self._pair(self.a, self.b, self.c)
        for rig in (a, b, c):
            rig.share("status", True, consent=True)
        a.send_status("relay test", state="ok")
        b_result = b.receive()
        self.assertEqual(len(b_result["accepted"]), 1)
        self.assertGreaterEqual(b_result["relayed"], 1)
        c_result = c.receive()
        self.assertEqual(len(c_result["accepted"]), 1)
        self.assertGreaterEqual(c_result["duplicates"], 1)
        self.assertEqual(len([p for p in c.packets(kind="status") if p["fields"]["text"] == "relay test"]), 1)
        self.assertEqual(c.peers()[0]["status"]["text"], "relay test")
        # Every relay copy keeps the same message id and origin.
        packet = [p for p in c.packets(kind="status") if p["fields"]["text"] == "relay test"][0]
        self.assertEqual(packet["origin_label"], "Rig A")
        self.assertEqual(packet["hops"], 0)
        # A relay queued at the hop limit is not sent again.
        state_path = self.c / ".offgrid" / "field" / "telepathy.json"
        raw = json.loads(state_path.read_text(encoding="utf-8"))
        raw["relay_queue"] = [
            {
                "message_id": "hoplimit",
                "kind": "status",
                "fields": {"state": "ok", "text": "too far"},
                "drill": False,
                "created_at": "2026-01-01T00:00:00Z",
                "origin_id": "someone",
                "origin_label": "Someone",
                "hops": MAX_HOPS,
            }
        ]
        state_path.write_text(json.dumps(raw), encoding="utf-8")
        before = len(self.radio.read_text(encoding="utf-8").splitlines())
        result = c.flush()
        after = len(self.radio.read_text(encoding="utf-8").splitlines())
        self.assertEqual(result["sent_relay"], 0)
        self.assertEqual(before, after)

    def test_tampered_envelope_is_rejected(self) -> None:
        a, b = self._pair(self.a, self.b)
        a.share("status", True, consent=True)
        a.send_status("genuine", state="ok")
        lines = [json.loads(line) for line in self.radio.read_text(encoding="utf-8").splitlines() if line.strip()]
        tampered = dict(lines[0])
        tampered["ct"] = ("0" if tampered["ct"][0] != "0" else "1") + tampered["ct"][1:]
        static = StaticTransport([tampered])
        receiver = Telepathy(self.b, transport=static, clock=self.clock)
        result = receiver.receive()
        self.assertEqual(result["accepted"], [])
        self.assertGreaterEqual(result["rejected"]["bad_mac"], 1)
        self.assertEqual(receiver.peers(), [])

    def test_cli_json_flow_and_refusal_codes(self) -> None:
        self._pair(self.a)
        code, out, _ = _run(
            ["telepathy", "share", "--kind", "status", "--on", "--consent", "--json", "--workspace", str(self.a)]
        )
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["shares"]["status"])
        code, out, _ = _run(
            ["telepathy", "send-status", "--text", "all okay", "--state", "ok", "--json", "--workspace", str(self.a)]
        )
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["sent"])
        code, out, _ = _run(["telepathy", "status", "--json", "--workspace", str(self.a)])
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertTrue(data["paired"])
        self.assertEqual(data["outbox_count"], 0)
        code, out, _ = _run(["telepathy", "sources", "--json", "--workspace", str(self.a)])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["sources"], [])
        code, out, _ = _run(
            ["telepathy", "send-status", "--text", "hello", "--json", "--workspace", str(self.b)]
        )
        self.assertEqual(code, 1, out)
        code, out, _ = _run(
            ["telepathy", "share", "--kind", "position", "--on", "--json", "--workspace", str(self.a)]
        )
        self.assertEqual(code, 1, out)

    def test_no_network_imports(self) -> None:
        source = (Path(__file__).resolve().parent.parent / "offgrid" / "field_telepathy.py").read_text(encoding="utf-8")
        for needle in ("import urllib", "import requests", "import socket", "import http.client", "from urllib", "from http"):
            self.assertNotIn(needle, source)
        self.assertIn("Coverage depends on radios in range.", source)


if __name__ == "__main__":
    unittest.main()
