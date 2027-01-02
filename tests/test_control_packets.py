"""Tests for printable Command Center field packets."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List

from offgrid.control_packets import PacketError, build_field_packet
from offgrid.field_mode import emergency_cards, field_checklists


class FakeLibrary:
    def __init__(self) -> None:
        self.notes: Dict[str, Dict[str, Any]] = {}
        self.manuals: Dict[str, Dict[str, Any]] = {}
        self.manual_calls: List[Dict[str, Any]] = []

    def read_note(self, path: str) -> Dict[str, Any]:
        if path not in self.notes:
            raise ValueError(f"no such note: {path}")
        return dict(self.notes[path])

    def read_manual(self, ident: str, offset: int = 1, limit: int = 200) -> Dict[str, Any]:
        self.manual_calls.append({"id": ident, "offset": offset, "limit": limit})
        if ident not in self.manuals:
            raise ValueError(f"no manual found with id {ident!r}")
        item = dict(self.manuals[ident])
        item["offset"] = offset
        item["limit"] = limit
        return item


class FakeApp:
    def __init__(self, root: Path, library: FakeLibrary) -> None:
        self.root = root
        self.library = library


class FieldPacketTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-packets-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.library = FakeLibrary()
        self.app = FakeApp(self.root, self.library)

    def test_default_packet_includes_all_cards_and_checklists(self) -> None:
        packet = build_field_packet(self.app, {}, clock=lambda: 1_700_000_000)
        self.assertTrue(packet["ok"])
        self.assertEqual(
            packet["counts"],
            {"cards": len(emergency_cards()), "checklists": len(field_checklists()), "notes": 0, "manuals": 0, "sections": len(emergency_cards()) + len(field_checklists())},
        )
        self.assertEqual(packet["generated_at"], "2023-11-14T22:13:20Z")
        self.assertIn("OffGrid field packet", packet["title"])
        kinds = [section["kind"] for section in packet["sections"]]
        self.assertEqual(kinds.count("card"), len(emergency_cards()))
        self.assertEqual(kinds.count("checklist"), len(field_checklists()))
        self.assertIn("FIRST AID", packet["text"])
        self.assertIn("Part 107 quick list", packet["text"])
        self.assertIn("Water", packet["markdown"])
        self.assertIn("<!doctype html>", packet["html"])
        self.assertIn("@media print", packet["html"])

    def test_default_packet_includes_round_eleven_safety_sheets(self) -> None:
        packet = build_field_packet(self.app, {}, clock=lambda: 1_700_000_000)
        checklist_ids = [section["id"] for section in packet["sections"] if section["kind"] == "checklist"]
        for checklist_id in (
            "cistern_disinfection",
            "battery_fire",
            "road_stop_lines",
            "night_power",
        ):
            with self.subTest(checklist_id=checklist_id):
                self.assertIn(checklist_id, checklist_ids)
        self.assertIn("Disinfect a cistern safely", packet["text"])
        self.assertIn("Never enter flood water", packet["text"])
        self.assertIn("Never silence smoke, carbon monoxide or medical alarms", packet["text"])
        selected = build_field_packet(
            self.app,
            {
                "cards": [],
                "checklists": [
                    "cistern_disinfection",
                    "battery_fire",
                    "road_stop_lines",
                    "night_power",
                ],
            },
        )
        self.assertEqual(selected["counts"]["checklists"], 4)
        self.assertEqual(selected["counts"]["cards"], 0)
        self.assertIn("Stop conditions:", selected["text"])

    def test_selected_cards_and_checklists_only(self) -> None:
        packet = build_field_packet(
            self.app,
            {"cards": ["water"], "checklists": ["power"], "title": "Boil and power"},
        )
        self.assertEqual(packet["title"], "Boil and power")
        self.assertEqual([s["id"] for s in packet["sections"]], ["water", "power"])
        self.assertEqual([s["kind"] for s in packet["sections"]], ["card", "checklist"])
        self.assertNotIn("FIRST AID", packet["text"])
        self.assertNotIn("Before work", packet["markdown"])

    def test_explicit_empty_lists_remove_defaults_and_need_another_section(self) -> None:
        with self.assertRaisesRegex(PacketError, "at least one"):
            build_field_packet(self.app, {"cards": [], "checklists": []})

    def test_notes_and_manual_excerpt_are_included_in_order(self) -> None:
        self.library.notes["notes/water.md"] = {
            "path": "notes/water.md",
            "title": "Water plan",
            "text": "Step one\nStep two",
        }
        self.library.manuals["manual-1"] = {
            "id": "manual-1",
            "title": "Pump guide",
            "text": "1| Check the seal\n2| Prime the pump",
            "total_lines": 40,
        }
        packet = build_field_packet(
            self.app,
            {
                "cards": ["water"],
                "checklists": [],
                "note_paths": ["notes/water.md"],
                "manual_ids": ["manual-1"],
                "manual_lines": 5,
            },
        )
        self.assertEqual(
            [s["kind"] for s in packet["sections"]], ["card", "note", "manual"]
        )
        self.assertEqual(packet["counts"]["notes"], 1)
        self.assertEqual(packet["counts"]["manuals"], 1)
        self.assertEqual(packet["counts"]["sections"], 3)
        self.assertEqual(self.library.manual_calls, [{"id": "manual-1", "offset": 1, "limit": 5}])
        self.assertIn("Step one", packet["markdown"])
        self.assertIn("first 5 of 40 lines", packet["html"])

    def test_repeated_selection_is_deduplicated(self) -> None:
        packet = build_field_packet(
            self.app, {"cards": ["water", "water"], "checklists": []}, clock=lambda: 0
        )
        self.assertEqual(packet["counts"]["cards"], 1)
        self.assertEqual(len(packet["sections"]), 1)

    def test_html_escapes_note_and_title_content_and_has_no_scripts(self) -> None:
        self.library.notes["notes/x.md"] = {
            "path": "notes/x.md",
            "title": "<script>alert(1)</script>",
            "text": "Use <img src=x onerror=alert(1)> & stay <b>calm</b>",
        }
        packet = build_field_packet(
            self.app,
            {
                "cards": [],
                "checklists": [],
                "note_paths": ["notes/x.md"],
                "title": "Plan <unsafe>",
            },
        )
        page = packet["html"]
        self.assertNotIn("<script>", page)
        self.assertNotIn("<img", page)
        self.assertNotIn("<unsafe>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", page)
        self.assertIn("&lt;unsafe&gt;", page)
        self.assertNotIn("http://", page)
        self.assertNotIn("https://", page)
        self.assertEqual(page.lower().count("<script"), 0)

    def test_secrets_are_redacted_in_notes_and_manuals(self) -> None:
        self.library.notes["notes/secret.md"] = {
            "path": "notes/secret.md",
            "title": "Keys",
            "text": "api_key=supersecretvalue\nkeep this line",
        }
        self.library.manuals["m1"] = {
            "id": "m1",
            "title": "Guide",
            "text": "password=hunter2secret\nnormal text",
        }
        packet = build_field_packet(
            self.app,
            {"cards": [], "checklists": [], "note_paths": ["notes/secret.md"], "manual_ids": ["m1"]},
        )
        joined = packet["text"] + packet["markdown"] + packet["html"]
        self.assertNotIn("supersecretvalue", joined)
        self.assertNotIn("hunter2secret", joined)
        self.assertIn("[redacted]", packet["text"])
        self.assertIn("keep this line", packet["text"])

    def test_manual_and_note_text_is_capped(self) -> None:
        self.library.notes["notes/long.md"] = {
            "path": "notes/long.md",
            "title": "Long",
            "text": "a" * 20_000,
        }
        packet = build_field_packet(
            self.app, {"cards": [], "checklists": [], "note_paths": ["notes/long.md"]}
        )
        self.assertLessEqual(len(packet["sections"][0]["text"]), 12_000)
        self.assertLessEqual(len(packet["text"]), 20_000)

    def test_missing_note_or_manual_is_a_clear_error(self) -> None:
        with self.assertRaisesRegex(PacketError, "no such note"):
            build_field_packet(self.app, {"cards": [], "checklists": [], "note_paths": ["notes/missing.md"]})
        with self.assertRaisesRegex(PacketError, "no such manual"):
            build_field_packet(self.app, {"cards": [], "checklists": [], "manual_ids": ["missing"]})

    def test_unknown_card_or_checklist_id_is_rejected(self) -> None:
        with self.assertRaises(PacketError):
            build_field_packet(self.app, {"cards": ["unknown"], "checklists": []})
        with self.assertRaises(PacketError):
            build_field_packet(self.app, {"cards": [], "checklists": ["unknown"]})

    def test_unknown_keys_and_bad_types_are_rejected(self) -> None:
        bad_bodies: List[Dict[str, Any]] = [
            {"cards": ["water"], "extra": True},
            {"cards": "water"},
            {"checklists": [1]},
            {"note_paths": ["a", ""]},
            {"manual_ids": "m1"},
            {"manual_lines": 0},
            {"manual_lines": 81},
            {"manual_lines": True},
            {"manual_lines": "5"},
            {"title": 5},
            {"title": "   "},
            {"title": "x" * 101},
            {"cards": None},
        ]
        for body in bad_bodies:
            with self.subTest(body=body):
                with self.assertRaises(PacketError):
                    build_field_packet(self.app, body)
        with self.assertRaises(PacketError):
            build_field_packet(self.app, {"cards": ["water"] * 21, "checklists": []})  # type: ignore[list-item]
        with self.assertRaises(PacketError):
            build_field_packet(self.app, [])  # type: ignore[arg-type]

    def test_selection_caps(self) -> None:
        with self.assertRaisesRegex(PacketError, "maximum 10"):
            build_field_packet(
                self.app,
                {"cards": [], "checklists": [], "note_paths": [f"notes/{i}.md" for i in range(11)]},
            )
        with self.assertRaisesRegex(PacketError, "maximum 3"):
            build_field_packet(
                self.app,
                {"cards": [], "checklists": [], "manual_ids": ["a", "b", "c", "d"]},
            )

    def test_title_limit(self) -> None:
        packet = build_field_packet(
            self.app, {"cards": ["water"], "checklists": [], "title": "T" * 100}
        )
        self.assertEqual(packet["title"], "T" * 100)
        with self.assertRaisesRegex(PacketError, "title is too long"):
            build_field_packet(
                self.app, {"cards": ["water"], "checklists": [], "title": "T" * 101}
            )


if __name__ == "__main__":
    unittest.main()
