"""Local change notices: private, bounded, deduplicated, and easy to read."""

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

from offgrid.notices import (
    DEFAULT_DEDUPE_SECONDS,
    MAX_DETAIL,
    MAX_TITLE,
    NoticeBoard,
    NoticeError,
    notices_path,
)


class NoticeBoardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / ".offgrid" / "notices.json"
        self.now = [1000.0]
        self.board = NoticeBoard(self.path, clock=lambda: self.now[0])

    def test_add_list_unread_and_ack_round_trip(self):
        # Read-only calls on a fresh workspace create nothing.
        self.assertEqual(self.board.list(), [])
        self.assertEqual(self.board.unread_count(), 0)
        self.assertIsNone(self.board.ack("n-missing"))
        self.assertEqual(self.board.ack_all(), 0)
        self.assertFalse(self.path.parent.exists())

        notice, created = self.board.add(
            "health",
            "health:model",
            "Maintenance needs attention",
            "model check failed",
            source="maintenance",
        )
        self.assertTrue(created)
        self.assertEqual(notice["kind"], "health")
        self.assertEqual(notice["key"], "health:model")
        self.assertEqual(notice["title"], "Maintenance needs attention")
        self.assertEqual(notice["detail"], "model check failed")
        self.assertEqual(notice["source"], "maintenance")
        self.assertFalse(notice["read"])
        self.assertFalse(notice["acked"])
        self.assertIsNone(notice["read_at"])
        self.assertEqual(notice["created"], 1000.0)
        self.assertTrue(notice["created_iso"].endswith("Z"))
        self.assertTrue(self.path.is_file())
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(self.path.parent.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        stored = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(stored["version"], 1)
        self.assertEqual(len(stored["notices"]), 1)

        self.assertEqual(self.board.unread_count(), 1)
        unread = self.board.list()
        self.assertEqual([item["id"] for item in unread], [notice["id"]])

        self.now[0] = 2000.0
        second, created = self.board.add(
            "housekeeping", "housekeeping:1", "Cleaned state", "pruned old request"
        )
        self.assertTrue(created)
        # Newest first.
        self.assertEqual(
            [item["id"] for item in self.board.list()], [second["id"], notice["id"]]
        )
        self.assertEqual(self.board.unread_count(), 2)

        acked = self.board.ack(notice["id"])
        self.assertIsNotNone(acked)
        self.assertTrue(acked["read"])
        self.assertTrue(acked["acked"])
        self.assertEqual(acked["read_at"], 2000.0)
        self.assertEqual(self.board.unread_count(), 1)
        self.assertEqual([item["id"] for item in self.board.list()], [second["id"]])
        self.assertEqual(len(self.board.list(include_read=True)), 2)
        # Acking an already-read notice keeps it read and does not fail.
        again = self.board.ack(notice["id"])
        self.assertTrue(again["read"])
        # Unknown id does not change anything.
        self.assertIsNone(self.board.ack("nope"))
        self.assertEqual(self.board.unread_count(), 1)

        self.assertEqual(self.board.ack_all(), 1)
        self.assertEqual(self.board.unread_count(), 0)
        self.assertEqual(self.board.ack_all(), 0)
        self.assertEqual(len(self.board.list(include_read=True)), 2)
        self.assertEqual(self.board.list(), [])

    def test_duplicate_add_is_suppressed_no_spam(self):
        first, created = self.board.add("health", "health:down", "Down", "same detail")
        self.assertTrue(created)
        second, created = self.board.add("health", "health:down", "Down", "same detail")
        self.assertFalse(created)
        self.assertEqual(second["id"], first["id"])
        self.assertEqual(self.board.unread_count(), 1)
        self.assertEqual(len(self.board.list(include_read=True)), 1)

        # A different key makes a new notice.
        other, created = self.board.add("health", "health:other", "Other", "")
        self.assertTrue(created)
        self.assertNotEqual(other["id"], first["id"])
        self.assertEqual(self.board.unread_count(), 2)

        # Dedupe still applies while the notice is unread, even long after.
        self.now[0] = 1000.0 + DEFAULT_DEDUPE_SECONDS + 50000
        third, created = self.board.add("health", "health:down", "Down", "same detail")
        self.assertFalse(created)
        self.assertEqual(third["id"], first["id"])

        # After ack, same key is still suppressed inside the window...
        self.now[0] = first["created"] + 1800.0
        self.board.ack(first["id"])
        fourth, created = self.board.add(
            "health", "health:down", "Down changed", "new detail"
        )
        self.assertFalse(created)
        self.assertEqual(fourth["id"], first["id"])
        # ...and creates a fresh notice after the window.
        self.now[0] = first["created"] + DEFAULT_DEDUPE_SECONDS + 1
        fifth, created = self.board.add("health", "health:down", "Down again", "new")
        self.assertTrue(created)
        self.assertNotEqual(fifth["id"], first["id"])
        self.assertEqual(self.board.unread_count(), 2)
        # The fresh unread notice now absorbs duplicates even far in the future.
        self.now[0] = 50000.0
        sixth, created = self.board.add("health", "health:down", "Down again", "new")
        self.assertFalse(created)
        self.assertEqual(sixth["id"], fifth["id"])
        self.assertEqual(self.board.unread_count(), 2)

        # dedupe_seconds=0 only suppresses while unread.
        zero, _ = self.board.add("x", "zero", "Zero", dedupe_seconds=0)
        duplicate, created = self.board.add("x", "zero", "Zero", dedupe_seconds=0)
        self.assertFalse(created)
        self.assertEqual(duplicate["id"], zero["id"])
        self.board.ack(zero["id"])
        fresh, created = self.board.add("x", "zero", "Zero", dedupe_seconds=0)
        self.assertTrue(created)
        self.assertNotEqual(fresh["id"], zero["id"])

    def test_bounds_drop_oldest_read_first(self):
        board = NoticeBoard(self.path, max_notices=3, clock=lambda: self.now[0])
        ids = []
        for index in range(3):
            self.now[0] = 1000.0 + index
            item, created = board.add("k", f"key:{index}", f"Title {index}")
            self.assertTrue(created)
            ids.append(item["id"])
        board.ack(ids[0])
        self.now[0] = 1010.0
        newest, _ = board.add("k", "key:new", "New title")
        remaining = [item["id"] for item in board.list(include_read=True)]
        self.assertEqual(len(remaining), 3)
        self.assertNotIn(ids[0], remaining)
        self.assertIn(newest["id"], remaining)
        self.assertIn(ids[1], remaining)
        self.assertIn(ids[2], remaining)

        # With no read notices the oldest unread notice is dropped.
        board.ack_all()
        more_ids = []
        for index in range(3):
            self.now[0] = 1020.0 + index
            item, _ = board.add("k", f"more:{index}", f"More {index}")
            more_ids.append(item["id"])
        remaining = [item["id"] for item in board.list(include_read=True)]
        self.assertEqual(len(remaining), 3)
        self.assertNotIn(newest["id"], remaining)
        self.assertEqual(set(remaining), set(more_ids))
        self.assertLessEqual(len(json.loads(self.path.read_text())["notices"]), 3)

    def test_read_only_and_corrupt_file_are_safe(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{broken json", encoding="utf-8")
        self.assertEqual(self.board.list(), [])
        self.assertEqual(self.board.unread_count(), 0)
        self.assertIsNone(self.board.ack("anything"))
        self.assertEqual(self.board.ack_all(), 0)
        # Corrupt file was not overwritten by read calls.
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{broken json")
        # Adding recovers by writing a fresh valid file.
        notice, created = self.board.add("kind", "key", "Title")
        self.assertTrue(created)
        self.assertEqual(self.board.list()[0]["id"], notice["id"])

        # Invalid entries and non-dict payloads are skipped without a crash.
        self.path.write_text(
            json.dumps(
                {
                    "version": 1,
                    "notices": [
                        "not a dict",
                        {"id": "", "kind": "x", "title": "no id"},
                        {"id": "ok", "kind": "x", "title": "Valid", "created": 5},
                    ],
                }
            ),
            encoding="utf-8",
        )
        items = self.board.list(include_read=True)
        self.assertEqual([item["id"] for item in items], ["ok"])
        self.path.write_text(json.dumps(["not", "a", "dict"]), encoding="utf-8")
        self.assertEqual(self.board.list(include_read=True), [])

    def test_surrogates_and_long_text_are_cleaned(self):
        title = "bad \ud800 title" + "x" * 500
        detail = "line one \ud800\nline two \x00 control"
        notice, created = self.board.add(
            "kind\ud800", "key\ud800", title, detail, source="src\ud800"
        )
        self.assertTrue(created)
        self.assertNotIn("\ud800", notice["title"])
        self.assertNotIn("\ud800", notice["detail"])
        self.assertNotIn("\ud800", notice["kind"])
        self.assertNotIn("\ud800", notice["source"])
        self.assertLessEqual(len(notice["title"]), MAX_TITLE)
        self.assertLessEqual(len(notice["detail"]), MAX_DETAIL)
        self.assertIn("line one", notice["detail"])
        self.assertIn("line two", notice["detail"])
        raw = self.path.read_text(encoding="utf-8")
        raw.encode("utf-8")
        loaded = self.board.list(include_read=True)
        self.assertEqual(len(loaded), 1)
        self.assertNotIn("\ud800", loaded[0]["title"])
        # Non-finite / bad timestamps and missing keys are handled.
        self.path.write_text(
            json.dumps(
                {
                    "notices": [
                        {
                            "id": "n1",
                            "kind": "health",
                            "title": "Good",
                            "created": float("inf"),
                            "key": "k",
                        }
                    ]
                }
            ).replace("Infinity", "1e999"),
            encoding="utf-8",
        )
        items = self.board.list(include_read=True)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["created"], 0.0)

    def test_oversize_or_non_dict_key_never_raises(self):
        notice, created = self.board.add("", "", "")
        self.assertTrue(created)
        self.assertEqual(notice["kind"], "notice")
        self.assertEqual(notice["title"], "(notice)")
        self.assertTrue(notice["key"])
        self.board.ack_all()

    @unittest.skipUnless(os.name == "posix", "symlink behavior is POSIX-specific")
    def test_symlink_notices_file_is_not_followed_or_written(self):
        self.path.parent.mkdir(parents=True)
        target = self.root / "target.json"
        target.write_text(json.dumps({"notices": []}), encoding="utf-8")
        self.path.symlink_to(target)
        self.assertEqual(self.board.list(include_read=True), [])
        self.assertEqual(self.board.unread_count(), 0)
        self.assertIsNone(self.board.ack("id"))
        self.assertEqual(self.board.ack_all(), 0)
        with self.assertRaises(NoticeError):
            self.board.add("health", "key", "Title")
        self.assertEqual(target.read_text(encoding="utf-8"), json.dumps({"notices": []}))

    def test_notices_path_uses_session_dir(self):
        class FakeConfig:
            session_dir = ".custom"

        self.assertEqual(
            notices_path(self.root, FakeConfig()),
            self.root / ".custom" / "notices.json",
        )
        self.assertEqual(
            notices_path(self.root),
            self.root / ".offgrid" / "notices.json",
        )
        self.assertEqual(
            notices_path(self.root, None, "state"),
            self.root / "state" / "notices.json",
        )


if __name__ == "__main__":
    unittest.main()
