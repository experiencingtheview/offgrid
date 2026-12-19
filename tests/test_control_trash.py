"""Tests for the Command Center local trash store."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from offgrid.control_trash import (
    MAX_ITEMS,
    MAX_PAYLOAD_BYTES,
    ControlTrash,
    TrashError,
)


class ControlTrashTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-trash-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "workspace"
        self.root.mkdir(parents=True, exist_ok=True)
        self.trash = ControlTrash(self.root, clock=lambda: 1_700_000_000.0)

    def test_add_list_get_and_payload_is_private_in_list(self) -> None:
        summary = self.trash.add(
            "note",
            "Water notes",
            {"path": "notes/water.md", "text": "secret body"},
            original_path="notes/water.md",
            detail="Saved note",
        )
        self.assertTrue(summary["id"].startswith("trash-"))
        self.assertEqual(summary["kind"], "note")
        self.assertEqual(summary["title"], "Water notes")
        self.assertEqual(summary["original_path"], "notes/water.md")
        self.assertEqual(summary["detail"], "Saved note")
        self.assertEqual(summary["deleted_at"], "2023-11-14T22:13:20Z")
        self.assertNotIn("payload", summary)

        listed = self.trash.list()
        self.assertEqual(len(listed), 1)
        self.assertNotIn("payload", listed[0])
        self.assertNotIn("text", listed[0])
        self.assertEqual(self.trash.count(), 1)

        full = self.trash.get(summary["id"])
        self.assertIsNotNone(full)
        assert full is not None
        self.assertEqual(full["payload"]["text"], "secret body")
        self.assertEqual(full["id"], summary["id"])
        # Callers cannot mutate stored data through a returned copy.
        full["payload"]["text"] = "changed"
        again = self.trash.get(summary["id"])
        assert again is not None
        self.assertEqual(again["payload"]["text"], "secret body")

        stored = json.loads(
            (self.root / ".offgrid" / "command-center" / "trash.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(stored["version"], 1)
        self.assertEqual(stored["items"][0]["payload"]["text"], "secret body")

    def test_newest_first_and_cap_evicts_oldest(self) -> None:
        ids = []
        for index in range(MAX_ITEMS + 3):
            entry = self.trash.add(
                "chat", f"Chat {index}", {"index": index}, detail="thread"
            )
            ids.append(entry["id"])
        listed = self.trash.list()
        self.assertEqual(len(listed), MAX_ITEMS)
        self.assertEqual(listed[0]["title"], f"Chat {MAX_ITEMS + 2}")
        self.assertIsNone(self.trash.get(ids[0]))
        self.assertIsNotNone(self.trash.get(ids[-1]))

    def test_get_pop_remove_and_clear(self) -> None:
        one = self.trash.add("manual", "Manual", {"title": "Manual"})
        two = self.trash.add("note", "Note", {"title": "Note"})
        self.assertIsNone(self.trash.get("trash-missing"))
        self.assertEqual(self.trash.get(""), None)

        popped = self.trash.pop(one["id"])
        self.assertEqual(popped["id"], one["id"])
        self.assertEqual(popped["payload"]["title"], "Manual")
        self.assertIsNone(self.trash.get(one["id"]))

        removed = self.trash.remove(two["id"])
        self.assertEqual(removed["id"], two["id"])
        self.assertEqual(self.trash.count(), 0)
        self.assertEqual(self.trash.clear(), 0)

        self.trash.add("note", "A", {"n": 1})
        self.trash.add("note", "B", {"n": 2})
        self.assertEqual(self.trash.clear(), 2)
        self.assertEqual(self.trash.list(), [])
        with self.assertRaisesRegex(TrashError, "not found"):
            self.trash.pop("trash-missing")
        with self.assertRaisesRegex(TrashError, "not found"):
            self.trash.remove("trash-missing")
        with self.assertRaises(TrashError):
            self.trash.pop("")

    def test_kind_text_and_payload_validation(self) -> None:
        with self.assertRaises(TrashError):
            self.trash.add("coding", "File", {"path": "a.py"})
        with self.assertRaises(TrashError):
            self.trash.add("note", "Bad\x00title", {"x": 1})
        with self.assertRaises(TrashError):
            self.trash.add("note", "Bad", ["not", "a", "mapping"])  # type: ignore[arg-type]
        with self.assertRaises(TrashError):
            self.trash.add("note", "Bad", {"value": object()})
        with self.assertRaises(TrashError):
            self.trash.add("note", "Bad", {"value": float("nan")})
        with self.assertRaises(TrashError):
            self.trash.add("note", "Too big", {"blob": "x" * (MAX_PAYLOAD_BYTES + 1)})
        with self.assertRaises(TrashError):
            self.trash.add("note", "Bad path", {"x": 1}, original_path="bad\x7fpath")
        self.assertEqual(self.trash.count(), 0)

        long_title = "T" * 300
        long_path = "p" * 700
        long_detail = "d" * 500
        summary = self.trash.add(
            "  Note ",
            long_title,
            {"ok": True},
            original_path=long_path,
            detail=long_detail,
        )
        self.assertEqual(summary["kind"], "note")
        self.assertEqual(len(summary["title"]), 160)
        self.assertEqual(len(summary["original_path"]), 500)
        self.assertEqual(len(summary["detail"]), 300)
        fallback = self.trash.add("chat", "   ", {"messages": []})
        self.assertEqual(fallback["title"], "Deleted item")

    def test_corrupt_file_is_treated_as_empty_until_next_add(self) -> None:
        path = self.root / ".offgrid" / "command-center" / "trash.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        for bad in ("{not json", json.dumps({"wrong": "shape"}), json.dumps([1, 2])):
            path.write_text(bad, encoding="utf-8")
            self.assertEqual(self.trash.list(), [])
            self.assertEqual(self.trash.count(), 0)
            self.assertIsNone(self.trash.get("trash-x"))
            # Reading does not rewrite the damaged file.
            self.assertEqual(path.read_text(encoding="utf-8"), bad)
        added = self.trash.add("note", "New", {"text": "ok"})
        stored = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(stored["items"][0]["id"], added["id"])

    def test_wrong_shape_entries_are_skipped(self) -> None:
        path = self.root / ".offgrid" / "command-center" / "trash.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "version": 1,
                    "items": [
                        {"id": "trash-bad", "kind": "other", "payload": {}},
                        {
                            "id": "trash-good",
                            "kind": "note",
                            "title": "Good",
                            "payload": {"x": 1},
                        },
                    ],
                }
            ),
            encoding="utf-8",
        )
        listed = self.trash.list()
        self.assertEqual([item["id"] for item in listed], ["trash-good"])
        self.assertIsNone(self.trash.get("trash-bad"))

    def test_links_are_refused_on_write(self) -> None:
        state = self.root / ".offgrid" / "command-center"
        state.mkdir(parents=True, exist_ok=True)
        target = Path(self.tmp.name) / "outside.json"
        target.write_text("[]", encoding="utf-8")
        link = state / "trash.json"
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available for this user")
        self.assertEqual(self.trash.list(), [])
        self.assertIsNone(self.trash.get("trash-x"))
        with self.assertRaises(TrashError):
            self.trash.add("note", "Blocked", {"x": 1})
        with self.assertRaises(TrashError):
            self.trash.clear()
        self.assertEqual(target.read_text(encoding="utf-8"), "[]")

    def test_trash_folder_as_file_is_refused(self) -> None:
        (self.root / ".offgrid").mkdir(parents=True, exist_ok=True)
        (self.root / ".offgrid" / "command-center").write_text(
            "not a folder", encoding="utf-8"
        )
        self.assertEqual(self.trash.list(), [])
        with self.assertRaises(TrashError):
            self.trash.add("note", "Blocked", {"x": 1})


if __name__ == "__main__":
    unittest.main()
