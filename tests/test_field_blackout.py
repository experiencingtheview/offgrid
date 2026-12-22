"""Tests for Blackout Town Square: consent, blackout button, drills and board."""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from offgrid import field_blackout
from offgrid.field_blackout import (
    SAFETY,
    STATUS_NOTE,
    BlackoutError,
    BlackoutRefused,
    TownSquare,
)
from offgrid.field_convoy import Convoy, LocalRadioTransport
from offgrid.field_telepathy import STALE_AFTER_SECONDS, TelepathyError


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


def _run(argv):
    parser = argparse.ArgumentParser(prog="offgrid blackout")
    field_blackout.add_arguments(parser)
    argv = list(argv)
    if argv and argv[0] == "blackout":
        argv = argv[1:]
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = field_blackout.handle_cli(parser.parse_args(argv))
    return code, out.getvalue(), err.getvalue()


class BlackoutTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.radio = self.base / "radio.jsonl"
        self.clock = Clock()
        self.a = self.base / "a"
        self.b = self.base / "b"
        for path in (self.a, self.b):
            path.mkdir()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _convoy(self, root: Path) -> Convoy:
        return Convoy(root, radio_path=self.radio, clock=self.clock)

    def _pair(self):
        created = self._convoy(self.a).create("Neighborhood", "House A")
        self.assertTrue(created["in_convoy"])
        invite = self._convoy(self.a).invite_code()
        joined = self._convoy(self.b).join(invite, consent=True, label="House B")
        self.assertTrue(joined["in_convoy"])
        return (
            TownSquare(self.a, radio_path=self.radio, clock=self.clock),
            TownSquare(self.b, radio_path=self.radio, clock=self.clock),
        )

    def test_share_needs_consent_pairing_and_is_revocable(self) -> None:
        square = TownSquare(self.a, radio_path=self.radio, clock=self.clock)
        with self.assertRaises(BlackoutRefused):
            square.share(True)
        self.assertFalse(square.shares()["town"])
        self.assertTrue(square.share(True, consent=True)["town_sharing"])
        self.assertFalse(square.share(False)["town_sharing"])
        self.assertFalse(square.shares()["town"])
        with self.assertRaises(BlackoutRefused):
            square.press(text="Power is out")
        status = square.status()
        self.assertFalse(status["paired"])
        self.assertFalse(status["active_blackout"])
        self.assertIn("convoy create", status["message"])

    def test_press_requires_consent_sharing_and_records_own_blackout(self) -> None:
        a, _b = self._pair()
        with self.assertRaises(BlackoutRefused):
            a.press(text="Power is out")
        a.share(True, consent=True)
        result = a.press(text="Power is out on Oak St", need="ice", offer="hot coffee")
        self.assertTrue(result["active_blackout"])
        self.assertTrue(a.is_blackout())
        self.assertTrue(result["sent"])
        self.assertTrue(result["post"]["message_id"])
        self.assertEqual(result["post"]["need"], "ice")
        self.assertEqual(result["post"]["offer"], "hot coffee")
        self.assertIn("call local emergency services", result["status_note"].lower())
        self.assertTrue(a.board())
        self.assertEqual(a.board()[0]["event"], "blackout")
        self.assertTrue(a.board()[0]["this_rig"])
        self.assertEqual(a.board()[0]["last_heard_display"], "this rig")

    def test_neighbor_board_has_honest_last_heard_and_is_unverified(self) -> None:
        a, b = self._pair()
        a.share(True, consent=True)
        b.share(True, consent=True)
        a.press(text="Power out", need="water")
        received = b.receive()
        self.assertTrue(received["ok"])
        self.assertEqual(received["town_accepted"], 1)
        rows = b.board()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["event"], "blackout")
        self.assertEqual(row["text"], "Power out")
        self.assertEqual(row["need"], "water")
        self.assertEqual(row["origin_label"], "House A")
        self.assertFalse(row["this_rig"])
        self.assertFalse(row["verified_by_offgrid"])
        self.assertIn("Neighbor report", row["note"])
        self.assertEqual(row["freshness"], "fresh")
        self.assertEqual(row["last_heard_display"], "just now")
        self.clock.advance(STALE_AFTER_SECONDS + 120)
        again = b.receive()
        self.assertEqual(again["town_accepted"], 0)
        stale = b.board()[0]
        self.assertEqual(stale["freshness"], "stale")
        self.assertIn("may be old", stale["last_heard_display"])
        self.assertIn("7 min ago", stale["last_heard_display"])
        peers = b.peers()
        self.assertEqual(len(peers), 1)
        self.assertEqual(peers[0]["freshness"], "stale")
        self.assertIn("not live location", field_blackout.LAST_HEARD_NOTE)

    def test_store_and_forward_offline_press_queues_then_flush_delivers(self) -> None:
        a, b = self._pair()
        toggle = ToggleTransport(LocalRadioTransport(self.radio))
        offline_square = TownSquare(self.a, transport=toggle, clock=self.clock)
        offline_square.share(True, consent=True)
        toggle.online = False
        result = offline_square.press(text="Trees down, power out")
        self.assertTrue(result["queued"])
        self.assertFalse(result["sent"])
        self.assertIn("store-and-forward", result["message"])
        self.assertTrue(offline_square.is_blackout())
        self.assertEqual(offline_square.outbox()[0]["kind"], "town")
        toggle.online = True
        flushed = offline_square.flush()
        self.assertTrue(flushed["ok"])
        received = b.receive()
        self.assertEqual(received["town_accepted"], 1)
        self.assertIn("Trees down", b.board()[0]["text"])
        self.assertEqual(offline_square.outbox(), [])
        own_rows = offline_square.board()
        self.assertTrue(own_rows[0]["sent"])
        self.assertFalse(own_rows[0]["queued"])

    def test_board_merges_own_and_neighbor_without_duplicates(self) -> None:
        a, b = self._pair()
        a.share(True, consent=True)
        b.share(True, consent=True)
        a.press(text="A is dark")
        b.post("offer", text="B has a generator and coffee")
        a.receive()
        b.receive()
        rows_a = a.board()
        rows_b = b.board()
        self.assertEqual(len(rows_a), 2)
        self.assertEqual(len(rows_b), 2)
        ids_a = [row["message_id"] for row in rows_a]
        self.assertEqual(len(ids_a), len(set(ids_a)))
        self.assertTrue(any(row["this_rig"] for row in rows_a))
        self.assertTrue(any(not row["this_rig"] for row in rows_a))
        origin_labels = {row["origin_label"] for row in rows_a}
        self.assertEqual(origin_labels, {"House A", "House B"})

    def test_drills_are_tagged_and_real_posts_refused_during_drill(self) -> None:
        a, b = self._pair()
        a.share(True, consent=True)
        b.share(True, consent=True)
        with self.assertRaises(BlackoutRefused):
            a.post("status", text="not a drill", drill=True)
        started = a.drill_start("Fall storm drill", scenario="Power out for 4 hours")
        self.assertTrue(started["drill_active"])
        self.assertIn("drill", started["message"].lower())
        with self.assertRaises(BlackoutRefused):
            a.drill_start("Second")
        with self.assertRaises(BlackoutRefused):
            a.press(text="Real blackout during drill")
        for event in ("need", "offer", "help"):
            with self.assertRaises(BlackoutRefused):
                a.post(event, need="water", text="real")
        a.post("need", text="Practice need: water", drill=True)
        a.post("status", text="Practice check-in", drill=True)
        self.assertEqual(b.receive()["town_accepted"], 2)
        self.assertEqual(a.board(), [])
        drill_rows = a.board(include_drill=True)
        self.assertEqual(len(drill_rows), 2)
        self.assertTrue(all(row["drill"] for row in drill_rows))
        # A real status post is allowed while a drill runs, but is not drill-tagged.
        a.post("status", text="Power is on here")
        self.assertEqual(len(a.board()), 1)
        self.assertFalse(a.board()[0]["drill"])
        ended = a.drill_end()
        self.assertFalse(ended["drill_active"])
        self.assertEqual(ended["drill"]["posts_count"], 2)
        self.assertEqual(ended["history_count"], 1)
        with self.assertRaises(BlackoutRefused):
            a.drill_end()
        # History is kept across restarts and real blackout is allowed again.
        reopened = TownSquare(self.a, radio_path=self.radio, clock=self.clock)
        self.assertEqual(len(reopened.drill_status()["history"]), 1)
        result = reopened.press(text="Real blackout now")
        self.assertTrue(result["active_blackout"])

    def test_resolve_marks_inactive_and_neighbor_sees_resolved(self) -> None:
        a, b = self._pair()
        a.share(True, consent=True)
        a.press(text="Power out")
        b.receive()
        resolved = a.resolve(note="Power is back")
        self.assertFalse(resolved["active_blackout"])
        self.assertFalse(a.is_blackout())
        self.assertTrue(resolved["sent"])
        b.receive()
        events = [row["event"] for row in b.board()]
        self.assertIn("resolved", events)
        # Resolving again is harmless and does not send a new post.
        again = a.resolve()
        self.assertFalse(again["active_blackout"])
        self.assertIn("No blackout is active", again["message"])

    def test_resolve_with_sharing_off_stays_local(self) -> None:
        a, _b = self._pair()
        a.share(True, consent=True)
        a.press(text="Power out")
        a.share(False)
        resolved = a.resolve()
        self.assertFalse(resolved["active_blackout"])
        self.assertFalse(resolved["sent"])
        self.assertIn("Town sharing is off", resolved["message"])

    def test_safety_block_has_all_fields_and_official_sources(self) -> None:
        square = TownSquare(self.a, radio_path=self.radio, clock=self.clock)
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(square.safety().get(key), key)
        source_ids = {item["id"] for item in square.safety()["sources"]}
        self.assertEqual(
            source_ids,
            {
                "ready-power-outages",
                "redcross-generator-safety",
                "cdc-co",
                "cpsc-generator",
                "cdc-water-safe",
                "cdc-water-advisory",
                "nws-cold",
                "nws-heat",
                "ready-plan",
            },
        )
        for item in square.safety()["sources"]:
            self.assertTrue(item["url"].startswith("https://"))
            self.assertTrue(item["publisher"])
            self.assertTrue(item["supports"])
        procedure = SAFETY["safe_procedure"].lower()
        self.assertIn("20 feet", procedure)
        self.assertIn("wall outlet", procedure)
        self.assertIn("40 f", procedure)
        self.assertIn("floodwater", procedure)
        self.assertIn("downed", procedure)
        self.assertIn("emergency services", SAFETY["stop_and_get_help"].lower())
        status = square.status()
        self.assertEqual(status["status_note"], STATUS_NOTE)
        self.assertEqual(len(status["sources"]), 9)

    def test_cli_json_flow_share_press_board_receive(self) -> None:
        created = self._convoy(self.a).create("Neighborhood", "House A")
        self.assertTrue(created["in_convoy"])
        invite = self._convoy(self.a).invite_code()
        self._convoy(self.b).join(invite, consent=True, label="House B")
        ws = str(self.a)
        code, out, _ = _run(["blackout", "share", "--on", "--workspace", ws, "--json"])
        self.assertEqual(code, 1, out)
        self.assertIn("consent", out.lower())
        code, out, _ = _run(["blackout", "share", "--on", "--consent", "--workspace", ws, "--json"])
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["town_sharing"])
        code, out, _ = _run(
            ["blackout", "press", "--text", "Power out", "--need", "water", "--workspace", ws, "--json"]
        )
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertTrue(data["active_blackout"])
        self.assertTrue(data["sent"])
        code, out, _ = _run(["blackout", "board", "--workspace", ws, "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["posts"][0]["event"], "blackout")
        code, out, _ = _run(["blackout", "board", "--workspace", ws])
        self.assertEqual(code, 0, out)
        self.assertIn("Blackout report", out)
        self.assertIn("This rig", out)
        self.assertIn("Blackout report", out)
        # A second paired workspace can receive on its own local radio file.
        # Cross-rig delivery over one shared radio file is covered above.
        ws_b = str(self.b)
        code, out, _ = _run(["blackout", "receive", "--workspace", ws_b, "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["town_accepted"], 0)
        code, out, _ = _run(["blackout", "board", "--workspace", ws_b, "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["posts"], [])
        code, out, _ = _run(["blackout", "peers", "--workspace", ws_b, "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["peers"], [])
        # Drill commands through the CLI.
        code, out, _ = _run(["blackout", "drill-start", "CLI drill", "--workspace", ws, "--json"])
        self.assertEqual(code, 0, out)
        code, out, _ = _run(["blackout", "press", "--text", "Real", "--workspace", ws, "--json"])
        self.assertEqual(code, 1, out)
        self.assertIn("drill", out.lower())
        code, out, _ = _run(
            ["blackout", "post", "--event", "need", "--text", "Practice", "--drill", "--workspace", ws, "--json"]
        )
        self.assertEqual(code, 0, out)
        code, out, _ = _run(["blackout", "drill-end", "--workspace", ws, "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["history_count"], 1)
        code, out, _ = _run(["blackout", "safety", "--workspace", ws, "--json"])
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["sources"])
        code, out, _ = _run(["blackout", "sources", "--workspace", ws, "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(len(json.loads(out)["sources"]), 9)
        code, out, _ = _run(["blackout", "status", "--workspace", ws])
        self.assertEqual(code, 0, out)
        self.assertIn("Town square", out)

    def test_module_has_no_network_imports(self) -> None:
        source = Path(field_blackout.__file__).read_text(encoding="utf-8")
        for needle in (
            "import urllib",
            "import requests",
            "import socket",
            "import http.client",
            "from urllib",
            "from http",
        ):
            self.assertNotIn(needle, source)


if __name__ == "__main__":
    unittest.main()
