"""Regression tests for one-owner road reports and stopped road relaying."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from offgrid import field_roadreport, field_telepathy
from offgrid.field_convoy import Convoy, LocalRadioTransport
from offgrid.field_roadreport import RoadReporter, RoadReportRefused
from offgrid.field_telepathy import MAX_PACKETS, Telepathy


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


def _pair_rigs(*roots: Path, radio: Path, clock=None) -> None:
    owner = Convoy(roots[0], radio_path=radio, clock=clock)
    created = owner.create("Road convoy", "Rig A")
    if not created.get("in_convoy"):
        raise AssertionError("convoy create failed")
    invite = owner.invite_code()
    for index, root in enumerate(roots[1:], start=2):
        joined = Convoy(root, radio_path=radio, clock=clock).join(
            invite, consent=True, label=f"Rig {index}"
        )
        if not joined.get("in_convoy"):
            raise AssertionError("convoy join failed")


def _radio_lines(radio: Path) -> int:
    if not radio.is_file():
        return 0
    return len([line for line in radio.read_text(encoding="utf-8").splitlines() if line.strip()])


def _telepathy_state(root: Path) -> dict:
    return json.loads((root / ".offgrid" / "field" / "telepathy.json").read_text(encoding="utf-8"))


def _write_telepathy_state(root: Path, state: dict) -> None:
    path = root / ".offgrid" / "field" / "telepathy.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state), encoding="utf-8")


def _road_packet(message_id: str, location: str = "Old road") -> dict:
    return {
        "message_id": message_id,
        "kind": "road",
        "origin_id": "old-peer",
        "origin_label": "Old peer",
        "sent_at": "2026-01-01T00:00:00Z",
        "received_at": "2026-01-01T00:00:00Z",
        "hops": 0,
        "drill": False,
        "fields": {
            "location": location,
            "condition": "wet",
            "confidence": "low",
            "observed_at": "2026-01-01T00:00:00Z",
            "notes": "",
        },
    }


class RoadSharedStateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.a = self.root / "a"
        self.b = self.root / "b"
        self.c = self.root / "c"
        for path in (self.a, self.b, self.c):
            path.mkdir()
        self.radio = self.root / "radio.jsonl"
        self.clock = Clock()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_legacy_telepathy_state_with_road_share_on_keeps_relaying(self) -> None:
        _pair_rigs(self.a, self.b, radio=self.radio, clock=self.clock)
        _write_telepathy_state(
            self.b,
            {
                "version": 1,
                "shares": {"road": True, "status": True},
                "packets": [],
                "seen_ids": [],
            },
        )
        status = Telepathy(self.b, radio_path=self.radio, clock=self.clock).status()
        self.assertTrue(status["relay"]["road"])
        self.assertTrue(status["relay"]["status"])
        self.assertIn("Relaying peer road reports: on", Telepathy.format_status(status))

    def test_received_reports_live_only_in_telepathy(self) -> None:
        _pair_rigs(self.a, self.b, radio=self.radio, clock=self.clock)
        sender = RoadReporter(self.a, radio_path=self.radio, clock=self.clock)
        sender.share(True, consent=True)
        sent = sender.report("Creek crossing", "flooded", observed_at="2026-01-01T00:00:00Z")
        self.assertTrue(sent["sent"])
        receiver = RoadReporter(self.b, radio_path=self.radio, clock=self.clock)
        result = receiver.receive()
        self.assertEqual(result["added"], 1)
        # Received report text lives in telepathy.json, not in a second list.
        tele_state = _telepathy_state(self.b)
        self.assertEqual([row["kind"] for row in tele_state["packets"]], ["road"])
        self.assertEqual(tele_state["packets"][0]["fields"]["location"], "Creek crossing")
        road_state_path = self.b / ".offgrid" / "field" / "roadreport.json"
        if road_state_path.exists():
            road_state = json.loads(road_state_path.read_text(encoding="utf-8"))
            self.assertNotIn("reports", road_state)
            self.assertNotIn("seen_ids", road_state)
        # Telepathy owns dedupe: a second receive adds nothing.
        again = receiver.receive()
        self.assertEqual(again["added"], 0)
        self.assertEqual(len(receiver.board()), 1)
        self.assertEqual(receiver.status()["report_count"], 1)

    def test_flush_uses_exact_telepathy_ids_and_never_claims_lost_rows_sent(self) -> None:
        _pair_rigs(self.a, self.b, radio=self.radio, clock=self.clock)
        transport = ToggleTransport(LocalRadioTransport(self.radio))
        reporter = RoadReporter(
            self.a,
            radio_path=self.radio,
            clock=self.clock,
            transport=transport,
        )
        reporter.share(True, consent=True)
        transport.online = False
        queued = reporter.report("Queued road", "debris", observed_at="2026-01-01T00:00:00Z")
        self.assertTrue(queued["queued"])
        queued_id = queued["report"]["message_id"]
        self.assertTrue(queued_id)
        # A failed flush keeps the report queued, not sent.
        failed = reporter.flush()
        self.assertEqual(failed["sent"], 0)
        self.assertEqual(failed["failed"], 1)
        row = next(row for row in reporter.board() if row["id"] == queued_id)
        self.assertFalse(row["sent"])
        self.assertTrue(row["queued"])
        # A real flush reports the exact sent id and marks only that report.
        transport.online = True
        flushed = reporter.flush()
        self.assertEqual(flushed["sent"], 1)
        self.assertEqual(flushed["failed"], 0)
        row = next(row for row in reporter.board() if row["id"] == queued_id)
        self.assertTrue(row["sent"])
        self.assertFalse(row["queued"])

        # A row removed behind road-report's back is dropped, never sent.
        transport.online = False
        lost = reporter.report("Lost road", "ice", observed_at="2026-01-01T00:00:00Z")
        lost_id = lost["report"]["message_id"]
        self.assertTrue(lost["queued"])
        reporter.telepathy.share("road", False)
        reporter.telepathy.share("road", True, consent=True)
        transport.online = True
        outcome = reporter.flush()
        self.assertEqual(outcome["sent"], 0)
        self.assertEqual(outcome["dropped"], 1)
        row = next(row for row in reporter.board() if row["id"] == lost_id)
        self.assertFalse(row["sent"])
        self.assertFalse(row["queued"])

    def test_telepathy_flush_returns_sent_and_failed_ids(self) -> None:
        _pair_rigs(self.a, self.b, radio=self.radio, clock=self.clock)
        transport = ToggleTransport(LocalRadioTransport(self.radio))
        tele = Telepathy(self.a, radio_path=self.radio, clock=self.clock, transport=transport)
        tele.share("road", True, consent=True)
        fields = {
            "location": "Creek crossing",
            "condition": "flooded",
            "confidence": "high",
            "observed_at": "2026-01-01T00:00:00Z",
            "notes": "",
        }
        transport.online = False
        first = tele.send_raw("road", fields)
        second = tele.send_raw("road", fields)
        # An offline flush reports both ids failed and keeps both rows.
        failed = tele.flush("road")
        self.assertEqual(failed["sent_outbox_ids"], [])
        self.assertEqual(failed["failed_outbox_ids"], [first["message_id"], second["message_id"]])
        self.assertEqual(
            [row["message_id"] for row in tele.outbox()],
            [first["message_id"], second["message_id"]],
        )
        transport.online = True
        outcome = tele.flush("road")
        self.assertEqual(outcome["sent_outbox_ids"], [first["message_id"], second["message_id"]])
        self.assertEqual(outcome["failed_outbox_ids"], [])
        self.assertEqual(tele.outbox(), [])

    def test_receive_cap_is_refused_without_trimming(self) -> None:
        _pair_rigs(self.a, self.b, radio=self.radio, clock=self.clock)
        _write_telepathy_state(
            self.b,
            {
                "version": 1,
                "packets": [_road_packet("old-1")],
                "seen_ids": ["old-1"],
            },
        )
        sender = RoadReporter(self.a, radio_path=self.radio, clock=self.clock)
        sender.share(True, consent=True)
        first = sender.report("First new road", "dry", observed_at="2026-01-01T00:00:00Z")
        second = sender.report("Second new road", "wet", observed_at="2026-01-01T00:00:00Z")
        first_id = first["report"]["message_id"]
        second_id = second["report"]["message_id"]
        receiver = RoadReporter(self.b, radio_path=self.radio, clock=self.clock)
        with mock.patch.object(field_roadreport, "MAX_REPORTS", 2):
            result = receiver.receive()
            self.assertEqual(result["added"], 1)
            self.assertEqual(result["overflow"], 1)
            ids = {row["id"] for row in receiver.board()}
            self.assertEqual(ids, {"old-1", first_id})
            self.assertNotIn(second_id, ids)
            # At the cap, receive refuses and leaves the two stored rows alone.
            third = sender.report("Third new road", "closed", observed_at="2026-01-01T00:00:00Z")
            third_id = third["report"]["message_id"]
            with self.assertRaises(RoadReportRefused) as caught:
                receiver.receive()
            self.assertIn("no reports were deleted", str(caught.exception).lower())
            saved_ids = {row["message_id"] for row in _telepathy_state(self.b)["packets"]}
            self.assertEqual(saved_ids, {"old-1", first_id})
            self.assertNotIn(third_id, saved_ids)
        self.assertEqual(field_roadreport.MAX_REPORTS, MAX_PACKETS)

    def test_mixed_kind_packet_cap_keeps_other_kind_packets(self) -> None:
        _pair_rigs(self.a, self.b, radio=self.radio, clock=self.clock)
        status_packet = _road_packet("keep-status")
        status_packet["kind"] = "status"
        status_packet["fields"] = {"state": "ok", "text": "still here"}
        _write_telepathy_state(
            self.b,
            {"version": 1, "packets": [status_packet], "seen_ids": ["keep-status"]},
        )
        sender = RoadReporter(self.a, radio_path=self.radio, clock=self.clock)
        sender.share(True, consent=True)
        first = sender.report("First new road", "dry", observed_at="2026-01-01T00:00:00Z")
        second = sender.report("Second new road", "wet", observed_at="2026-01-01T00:00:00Z")
        receiver = RoadReporter(self.b, radio_path=self.radio, clock=self.clock)
        with mock.patch.object(field_roadreport, "MAX_REPORTS", 2), mock.patch.object(
            field_telepathy, "MAX_PACKETS", 2
        ):
            result = receiver.receive()
            self.assertEqual(result["added"], 1)
            self.assertEqual(result["overflow"], 1)
        packets = _telepathy_state(self.b)["packets"]
        self.assertEqual(
            [row["message_id"] for row in packets if row["kind"] == "status"],
            ["keep-status"],
        )
        self.assertEqual(
            [row["message_id"] for row in packets if row["kind"] == "road"],
            [first["report"]["message_id"]],
        )
        self.assertNotIn(second["report"]["message_id"], {row["message_id"] for row in packets})

    def test_outbox_cap_refuses_new_report_without_trimming(self) -> None:
        _pair_rigs(self.a, self.b, radio=self.radio, clock=self.clock)
        transport = ToggleTransport(LocalRadioTransport(self.radio))
        reporter = RoadReporter(
            self.a, radio_path=self.radio, clock=self.clock, transport=transport
        )
        reporter.share(True, consent=True)
        transport.online = False
        with mock.patch.object(field_telepathy, "MAX_OUTBOX", 1):
            first = reporter.report("First road", "dry", observed_at="2026-01-01T00:00:00Z")
            self.assertTrue(first["queued"])
            first_id = first["report"]["message_id"]
            with self.assertRaises(RoadReportRefused) as caught:
                reporter.report("Second road", "wet", observed_at="2026-01-01T00:00:00Z")
            self.assertIn("outbox is full", str(caught.exception).lower())
            self.assertEqual(
                [row["message_id"] for row in reporter.telepathy.outbox()], [first_id]
            )
            self.assertEqual(
                [row["message_id"] for row in reporter.board()], [first_id]
            )

    def test_legacy_saved_reports_load_without_loss(self) -> None:
        state_dir = self.b / ".offgrid" / "field"
        state_dir.mkdir(parents=True, exist_ok=True)
        legacy = {
            "version": 1,
            "share_consent_at": "",
            "stale_minutes": 120,
            "own_reports": [],
            "reports": [
                {
                    "id": "legacy-1",
                    "message_id": "legacy-1",
                    "location": "Legacy road",
                    "condition": "snow",
                    "confidence": "low",
                    "observed_at": "2026-01-01T00:00:00Z",
                    "sent_at": "2026-01-01T00:00:00Z",
                    "received_at": "2026-01-01T00:00:00Z",
                    "notes": "",
                    "sender": "Neighbor",
                    "origin": "received",
                }
            ],
            "seen_ids": ["legacy-1"],
        }
        (state_dir / "roadreport.json").write_text(json.dumps(legacy), encoding="utf-8")
        reporter = RoadReporter(self.b, radio_path=self.radio, clock=self.clock)
        board = reporter.board()
        self.assertEqual(len(board), 1)
        self.assertEqual(board[0]["location"], "Legacy road")
        reporter.set_stale_minutes(60)
        saved = json.loads((state_dir / "roadreport.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["version"], field_roadreport.SCHEMA_VERSION)
        self.assertEqual(saved["legacy_reports"][0]["location"], "Legacy road")
        self.assertNotIn("reports", saved)
        self.assertEqual(reporter.board()[0]["id"], "legacy-1")

    def test_road_sharing_off_stops_peer_relay_and_clears_relay_rows(self) -> None:
        _pair_rigs(self.a, self.b, self.c, radio=self.radio, clock=self.clock)
        a = RoadReporter(self.a, radio_path=self.radio, clock=self.clock)
        a.share(True, consent=True)
        a.report("First road", "flooded", observed_at="2026-01-01T00:00:00Z")
        before = _radio_lines(self.radio)
        b = RoadReporter(self.b, radio_path=self.radio, clock=self.clock)
        received = b.receive()
        self.assertEqual(received["added"], 1)
        self.assertEqual(received["relayed"], 0)
        self.assertEqual(_radio_lines(self.radio), before)
        self.assertFalse(b.status()["relaying"])
        self.assertIn("Relaying peer road reports: off", b.format_status(b.status()))
        self.assertIn("road sharing is off", b.format_status(b.status()))

        # With sharing on but the radio offline, a peer road report queues a
        # relay row.  Another kind's relay row is kept when road sharing stops.
        toggle = ToggleTransport(LocalRadioTransport(self.radio))
        b = RoadReporter(self.b, radio_path=self.radio, clock=self.clock, transport=toggle)
        enabled = b.share(True, consent=True)
        self.assertTrue(enabled["relaying"])
        a.report("Second road", "ice", observed_at="2026-01-01T00:00:00Z")
        toggle.online = False
        queued = b.receive()
        self.assertEqual(queued["added"], 1)
        self.assertEqual(queued["queued"], 1)
        state = _telepathy_state(self.b)
        state["relay_queue"].append(
            {
                "message_id": "status-relay",
                "kind": "status",
                "fields": {"state": "ok", "text": "keep relaying"},
                "drill": False,
                "created_at": "2026-01-01T00:00:00Z",
                "origin_id": "peer",
                "origin_label": "Peer",
                "hops": 1,
            }
        )
        _write_telepathy_state(self.b, state)
        off = b.share(False)
        self.assertFalse(off["sharing"])
        self.assertFalse(off["relaying"])
        self.assertEqual(off["cleared_relay"], 1)
        state = _telepathy_state(self.b)
        self.assertEqual([row["kind"] for row in state["relay_queue"]], ["status"])
        status = b.status()
        self.assertFalse(status["relaying"])
        tele_status = Telepathy(self.b, radio_path=self.radio, clock=self.clock).status()
        self.assertFalse(tele_status["relay"]["road"])
        self.assertTrue(tele_status["relay"]["status"])
        self.assertIn(
            "Relaying peer road reports: off while road sharing is off",
            Telepathy.format_status(tele_status),
        )


if __name__ == "__main__":
    unittest.main()
