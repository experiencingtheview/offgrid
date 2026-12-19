import json
import os
import tempfile
import unittest
from pathlib import Path

from offgrid.guard_events import (
    EVENTS_FILE_NAME,
    GuardEventError,
    GuardEventStore,
    redact,
)
from offgrid.private import mode_of


class GuardEventStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.state = self.base / "state"
        self.now = [1000.0]
        self.store = GuardEventStore(self.state, clock=lambda: self.now[0])

    def test_empty_store_summary_and_last_line(self):
        self.assertIsNone(self.store.last_event())
        self.assertEqual(self.store.recent(), [])
        self.assertEqual(self.store.format_last_line(), "last event: none")
        summary = self.store.summary()
        self.assertFalse(summary["paused"])
        self.assertEqual(summary["count"], 0)
        for key in (
            "last_paused",
            "last_resumed",
            "last_unavailable",
            "last_event",
        ):
            self.assertIsNone(summary[key])
        self.assertFalse((self.state / EVENTS_FILE_NAME).exists())

    def test_record_recent_and_persistence_newest_first(self):
        self.store.record("paused", "battery 18% < 25%", source="hub")
        self.now[0] = 1010.0
        self.store.record("updated", "still paused")
        self.now[0] = 1020.0
        self.store.record("resumed", "battery 31% >= 30%")
        last = self.store.last_event()
        self.assertEqual(last["kind"], "resumed")
        self.assertEqual(last["reason"], "battery 31% >= 30%")
        self.assertEqual(last["at"], 1020.0)
        recent = self.store.recent()
        self.assertEqual([event["kind"] for event in recent], ["resumed", "updated", "paused"])
        self.assertEqual(
            [event["kind"] for event in self.store.recent(2)], ["resumed", "updated"]
        )
        self.assertEqual(self.store.recent(0), [])
        self.assertEqual(self.store.recent(-3), [])
        reloaded = GuardEventStore(self.state, clock=lambda: 2000.0)
        self.assertEqual(reloaded.last_event()["kind"], "resumed")
        self.assertEqual(len(reloaded.recent(10)), 3)
        self.assertEqual(reloaded.recent(10)[-1]["at"], 1000.0)

    def test_events_are_bounded_to_limit(self):
        store = GuardEventStore(self.state, clock=lambda: self.now[0], limit=3)
        for index in range(5):
            self.now[0] = 1000.0 + index
            store.record("updated", f"state {index}")
        events = store.recent(20)
        self.assertEqual(len(events), 3)
        self.assertEqual([event["reason"] for event in events], ["state 4", "state 3", "state 2"])
        raw = json.loads((self.state / EVENTS_FILE_NAME).read_text(encoding="utf-8"))
        self.assertEqual(raw["version"], 1)
        self.assertEqual(len(raw["events"]), 3)
        self.assertEqual(store.summary()["count"], 3)

    def test_sanitizes_control_characters_and_truncates(self):
        reason = "battery\n18%\t< 25%\x00" + "x" * 500
        event = self.store.record("paused", reason, "line one\r\nline two", source="s" * 200)
        self.assertEqual(len(event["reason"]), 240)
        self.assertTrue(event["reason"].endswith("..."))
        self.assertNotIn("\n", event["reason"])
        self.assertNotIn("\t", event["reason"])
        self.assertNotIn("\x00", event["reason"])
        self.assertIn("battery 18% < 25%", event["reason"])
        self.assertEqual(event["detail"], "line one line two")
        self.assertEqual(len(event["source"]), 60)
        line = self.store.format_last_line(now=1000.0)
        self.assertNotIn("\n", line)
        self.assertLessEqual(len(line), 400)
        self.assertIn("last event: paused (", line)

    def test_redacts_secrets_in_reason_detail_and_line(self):
        secrets_text = (
            "OFFGRID_STUDIO_KEY=super-secret-key "
            "access_key=another-secret token: tok123 "
            "Authorization: Bearer bearer-secret-123 "
            "http://user:pass@example.local/x?token=querysecret "
            "sk-abcdef1234567890 battery 18% < 25%"
        )
        event = self.store.record("paused", secrets_text, detail="password=hunter2")
        combined = json.dumps(event) + self.store.format_last_line()
        for secret in (
            "super-secret-key",
            "another-secret",
            "tok123",
            "bearer-secret-123",
            "pass@example",
            "querysecret",
            "sk-abcdef1234567890",
            "hunter2",
        ):
            self.assertNotIn(secret, combined)
        self.assertIn("[redacted]", event["reason"])
        self.assertIn("battery 18% < 25%", event["reason"])
        self.assertIn("password=[redacted]", event["detail"])
        # Harmless text is left alone.
        self.assertEqual(redact("battery 18% < 25%"), "battery 18% < 25%")

    def test_summary_pause_state_and_timestamps(self):
        self.now[0] = 100.0
        self.store.record("paused", "battery 18% < 20%")
        summary = self.store.summary()
        self.assertTrue(summary["paused"])
        self.assertEqual(summary["last_paused"], 100.0)
        self.assertIsNone(summary["last_resumed"])

        self.now[0] = 200.0
        self.store.record("unavailable", "battery reading unavailable")
        summary = self.store.summary()
        self.assertTrue(summary["paused"])
        self.assertEqual(summary["last_unavailable"], 200.0)

        self.now[0] = 300.0
        self.store.record("updated", "still paused")
        summary = self.store.summary()
        self.assertTrue(summary["paused"])
        self.assertEqual(summary["last_updated"], 300.0)

        self.now[0] = 400.0
        self.store.record("resumed", "battery 30% >= 30%")
        summary = self.store.summary()
        self.assertFalse(summary["paused"])
        self.assertEqual(summary["last_resumed"], 400.0)
        self.assertEqual(summary["last_paused"], 100.0)

        self.now[0] = 500.0
        self.store.record("paused", "too hot")
        self.assertTrue(self.store.summary()["paused"])
        self.now[0] = 600.0
        self.store.record("cleared", "user cleared the pause")
        summary = self.store.summary()
        self.assertFalse(summary["paused"])
        self.assertEqual(summary["last_cleared"], 600.0)

    def test_unavailable_alone_does_not_claim_paused(self):
        self.store.record("unavailable", "no sensor reading")
        summary = self.store.summary()
        self.assertFalse(summary["paused"])
        self.assertEqual(summary["last_unavailable"], 1000.0)

    def test_clear_removes_events_and_resets_summary(self):
        self.store.record("paused", "low battery")
        self.store.record("resumed", "charged")
        self.assertEqual(self.store.clear(), 2)
        self.assertEqual(self.store.clear(), 0)
        self.assertIsNone(self.store.last_event())
        self.assertEqual(self.store.recent(), [])
        summary = self.store.summary()
        self.assertFalse(summary["paused"])
        self.assertEqual(summary["count"], 0)
        self.assertEqual(self.store.format_last_line(), "last event: none")

    def test_format_last_line_relative_time_and_detail_fallback(self):
        self.now[0] = 100.0
        self.store.record("paused", "battery 18% < 25%")
        self.assertEqual(
            self.store.format_last_line(now=220.0),
            "last event: paused (battery 18% < 25%) 2m ago",
        )
        self.assertEqual(
            self.store.format_last_line(now=100.0),
            "last event: paused (battery 18% < 25%) just now",
        )
        self.assertEqual(
            self.store.format_last_line(now=130.0),
            "last event: paused (battery 18% < 25%) 30s ago",
        )
        self.assertEqual(
            self.store.format_last_line(now=100.0 + 7200),
            "last event: paused (battery 18% < 25%) 2h ago",
        )
        self.assertEqual(
            self.store.format_last_line(now=100.0 + 2 * 86400),
            "last event: paused (battery 18% < 25%) 2d ago",
        )
        self.now[0] = 200.0
        self.store.record("unavailable", detail="Termux API failed; sysfs fallback used")
        line = self.store.format_last_line(now=200.0)
        self.assertIn("unavailable (Termux API failed; sysfs fallback used)", line)
        # A clock that moved backwards never shows a negative age.
        self.assertIn("just now", self.store.format_last_line(now=10.0))

    def test_corrupt_and_legacy_files_are_tolerated(self):
        self.state.mkdir(parents=True)
        path = self.state / EVENTS_FILE_NAME
        path.write_text("{not json", encoding="utf-8")
        self.assertIsNone(self.store.last_event())
        self.assertEqual(self.store.recent(), [])
        self.assertEqual(self.store.summary()["count"], 0)
        # A new event replaces the corrupt content cleanly.
        self.store.record("paused", "battery 15%")
        self.assertEqual(self.store.last_event()["reason"], "battery 15%")

        # Legacy top-level list and malformed entries are filtered.
        path.write_text(
            json.dumps(
                [
                    {"kind": "paused", "reason": "ok", "at": 1},
                    {"kind": "not-a-kind", "at": 2},
                    {"kind": "resumed", "at": "bad"},
                    "nonsense",
                ]
            ),
            encoding="utf-8",
        )
        store = GuardEventStore(self.state)
        self.assertEqual(len(store.recent()), 1)
        self.assertEqual(store.last_event()["kind"], "paused")

        path.write_text(json.dumps({"events": "not-a-list"}), encoding="utf-8")
        self.assertEqual(self.store.recent(), [])

        path.write_text(json.dumps({"events": [{"kind": "paused", "at": float("nan")}]}), encoding="utf-8")
        self.assertEqual(self.store.recent(), [])

    def test_unknown_kind_is_rejected_without_writing(self):
        with self.assertRaises(GuardEventError):
            self.store.record("exploded", "bad kind")
        self.assertFalse((self.state / EVENTS_FILE_NAME).exists())
        with self.assertRaises(GuardEventError):
            self.store.record("", "empty kind")

    def test_private_permissions_and_existing_permissive_file_hardened(self):
        self.store.record("paused", "low battery")
        if os.name == "posix":
            self.assertEqual(mode_of(self.state), 0o700)
            self.assertEqual(mode_of(self.state / EVENTS_FILE_NAME), 0o600)
            os.chmod(self.state / EVENTS_FILE_NAME, 0o644)
            GuardEventStore(self.state).last_event()
            self.assertEqual(mode_of(self.state / EVENTS_FILE_NAME), 0o600)
        else:
            self.assertIsNone(mode_of(self.state))

    def test_symlinked_state_directory_is_refused(self):
        if not hasattr(os, "symlink"):
            self.skipTest("symlinks are not supported here")
        target = self.base / "real-state"
        target.mkdir()
        try:
            os.symlink(target, self.state, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"cannot create symlink: {exc}")
        store = GuardEventStore(self.state, clock=lambda: 1.0)
        with self.assertRaises(GuardEventError):
            store.record("paused", "low battery")
        self.assertFalse((target / EVENTS_FILE_NAME).exists())
        with self.assertRaises(GuardEventError):
            store.recent()

    def test_symlinked_events_file_is_replaced_not_followed(self):
        if not hasattr(os, "symlink"):
            self.skipTest("symlinks are not supported here")
        self.state.mkdir(parents=True)
        target = self.base / "outside.txt"
        target.write_text("do not touch\n", encoding="utf-8")
        link = self.state / EVENTS_FILE_NAME
        try:
            os.symlink(target, link)
        except OSError as exc:
            self.skipTest(f"cannot create symlink: {exc}")
        self.assertIsNone(self.store.last_event())
        self.store.record("paused", "low battery")
        self.assertEqual(target.read_text(encoding="utf-8"), "do not touch\n")
        self.assertFalse(link.is_symlink())
        self.assertEqual(self.store.last_event()["reason"], "low battery")

    def test_events_contain_no_token_fields(self):
        event = self.store.record("paused", "battery 15%", detail="guard test", source="hub")
        self.assertEqual(
            set(event), {"kind", "reason", "detail", "source", "at"}
        )
        raw = json.loads((self.state / EVENTS_FILE_NAME).read_text(encoding="utf-8"))
        self.assertEqual(set(raw), {"version", "events"})
        self.assertEqual(set(raw["events"][0]), {"kind", "reason", "detail", "source", "at"})

    def test_invalid_store_configuration(self):
        with self.assertRaises(GuardEventError):
            GuardEventStore(self.state, limit=0)
        with self.assertRaises(GuardEventError):
            GuardEventStore(self.state, limit=True)
        with self.assertRaises(GuardEventError):
            GuardEventStore(self.state, clock="not callable")


if __name__ == "__main__":
    unittest.main()
