"""Unit tests for saved field packet preset validation and storage."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from offgrid.control_lock import PROTECTED_STATE_FILES, workspace_is_locked
from offgrid.control_packet_presets import (
    MAX_PRESETS,
    FieldPacketPresetStore,
    PacketPresetError,
)
from offgrid.control_packets import PacketError, normalize_packet_selection


class PacketPresetStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "workspace"
        self.root.mkdir(parents=True)
        now = [1_800_000_000.0]
        self.now = now
        self.store = FieldPacketPresetStore(self.root, clock=lambda: now[0])

    def test_presets_file_is_protected_state(self) -> None:
        self.assertIn("field-packet-presets.json", PROTECTED_STATE_FILES)

    def test_normalize_packet_selection_validates_and_defaults(self) -> None:
        selection = normalize_packet_selection({"cards": ["water"], "checklists": []})
        self.assertEqual(selection["cards"], ["water"])
        self.assertEqual(selection["checklists"], [])
        self.assertEqual(selection["manual_lines"], 25)
        self.assertEqual(selection["title"], "")
        self.assertEqual(normalize_packet_selection({"cards": ["water"], "title": "  "})["title"], "")
        for bad in (
            "not-an-object",
            {"cards": "water"},
            {"cards": ["water"], "manual_lines": 0},
            {"cards": ["water"], "manual_lines": True},
            {"cards": ["water"], "manual_lines": 81},
            {"cards": ["water"], "extra": True},
            {"cards": [], "checklists": []},
            {"cards": ["water"], "title": 12},
            {"cards": ["water"], "title": "X" * 101},
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(PacketError):
                    normalize_packet_selection(bad)

    def test_store_save_update_delete_and_limit(self) -> None:
        saved = self.store.save(
            {
                "name": "Winter kit",
                "cards": ["water"],
                "checklists": [],
                "note_paths": ["notes/water.md"],
                "manual_ids": [],
                "manual_lines": 10,
            }
        )
        self.assertTrue(saved["id"])
        self.assertTrue(saved["private_items"])
        self.assertEqual(saved["created_at"], "2027-01-15T08:00:00Z")
        self.assertEqual(saved["manual_lines"], 10)
        self.assertEqual(len(self.store.list()), 1)

        self.now[0] += 60
        updated = self.store.save(
            {
                "id": saved["id"],
                "name": "Winter kit",
                "cards": ["water", "fire"],
                "checklists": [],
                "note_paths": [],
                "manual_ids": [],
                "manual_lines": 15,
            }
        )
        self.assertEqual(updated["id"], saved["id"])
        self.assertEqual(updated["cards"], ["water", "fire"])
        self.assertFalse(updated["private_items"])
        self.assertNotEqual(updated["updated_at"], updated["created_at"])
        self.assertEqual(len(self.store.list()), 1)

        with self.assertRaises(PacketPresetError):
            self.store.save(
                {
                    "name": "winter kit",
                    "cards": ["water"],
                    "checklists": [],
                    "note_paths": [],
                    "manual_ids": [],
                }
            )
        with self.assertRaises(PacketPresetError):
            self.store.save(
                {
                    "id": "fp-missing",
                    "name": "Missing",
                    "cards": ["water"],
                    "checklists": [],
                    "note_paths": [],
                    "manual_ids": [],
                }
            )
        with self.assertRaises(PacketPresetError):
            self.store.delete({"id": saved["id"]})
        deleted = self.store.delete({"id": saved["id"], "confirm": True})
        self.assertEqual(deleted["id"], saved["id"])
        self.assertEqual(self.store.list(), [])

        for index in range(MAX_PRESETS):
            self.store.save(
                {
                    "name": f"Preset {index}",
                    "cards": ["water"],
                    "checklists": [],
                    "note_paths": [],
                    "manual_ids": [],
                }
            )
        with self.assertRaises(PacketPresetError) as ctx:
            self.store.save(
                {
                    "name": "One too many",
                    "cards": ["water"],
                    "checklists": [],
                    "note_paths": [],
                    "manual_ids": [],
                }
            )
        self.assertIn("limit", str(ctx.exception).lower())

    def test_store_ignores_corrupt_file_and_redacts_names(self) -> None:
        path = self.root / ".offgrid" / "command-center" / "field-packet-presets.json"
        path.parent.mkdir(parents=True)
        path.write_text("{broken json", encoding="utf-8")
        self.assertEqual(self.store.list(), [])
        saved = self.store.save(
            {
                "name": "Kit token=abc123456789",
                "cards": ["water"],
                "checklists": [],
                "note_paths": [],
                "manual_ids": [],
            }
        )
        self.assertNotIn("abc123456789", saved["name"])
        raw = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(raw["version"], 1)
        self.assertEqual(len(raw["presets"]), 1)

    def test_workspace_is_locked_is_read_only(self) -> None:
        lock_path = self.root / ".offgrid" / "command-center" / "private-lock.json"
        self.assertFalse(workspace_is_locked(self.root))
        self.assertFalse(lock_path.exists())
        lock_path.parent.mkdir(parents=True)
        lock_path.write_text(
            json.dumps({"enabled": True, "locked": False}), encoding="utf-8"
        )
        self.assertFalse(workspace_is_locked(self.root))
        lock_path.write_text(
            json.dumps({"enabled": True, "locked": True}), encoding="utf-8"
        )
        self.assertTrue(workspace_is_locked(self.root))
        lock_path.write_text(
            json.dumps({"enabled": False, "locked": True}), encoding="utf-8"
        )
        self.assertTrue(workspace_is_locked(self.root))
        lock_path.write_text(
            json.dumps({"enabled": False, "locked": False}), encoding="utf-8"
        )
        self.assertFalse(workspace_is_locked(self.root))
        lock_path.write_text(
            json.dumps({"enabled": True}), encoding="utf-8"
        )
        self.assertTrue(workspace_is_locked(self.root))
        lock_path.write_text("{broken json", encoding="utf-8")
        self.assertTrue(workspace_is_locked(self.root))
        lock_path.write_text("[]", encoding="utf-8")
        self.assertTrue(workspace_is_locked(self.root))
        lock_path.unlink()
        lock_path.mkdir()
        self.assertTrue(workspace_is_locked(self.root))


if __name__ == "__main__":
    unittest.main()
