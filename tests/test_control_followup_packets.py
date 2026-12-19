"""Focused tests for field packet preview contents and print page breaks."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict

from offgrid.control_packets import (
    MAX_CARDS,
    MAX_CHECKLISTS,
    MAX_CONTENTS,
    MAX_MANUALS,
    MAX_NOTES,
    SECTION_LABELS,
    build_field_packet,
)
from offgrid.field_mode import emergency_cards, field_checklists


class FakeLibrary:
    def __init__(self) -> None:
        self.notes: Dict[str, Dict[str, Any]] = {}
        self.manuals: Dict[str, Dict[str, Any]] = {}

    def read_note(self, path: str) -> Dict[str, Any]:
        if path not in self.notes:
            raise ValueError(f"no such note: {path}")
        return dict(self.notes[path])

    def read_manual(self, ident: str, offset: int = 1, limit: int = 200) -> Dict[str, Any]:
        if ident not in self.manuals:
            raise ValueError(f"no manual found with id {ident!r}")
        return dict(self.manuals[ident])


class FakeApp:
    def __init__(self, root: Path, library: FakeLibrary) -> None:
        self.root = root
        self.library = library


class FieldPacketPreviewTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-packet-preview-")
        self.addCleanup(self.tmp.cleanup)
        self.library = FakeLibrary()
        self.app = FakeApp(Path(self.tmp.name), self.library)

    def test_contents_lists_every_section_with_kind_label_and_title(self) -> None:
        packet = build_field_packet(
            self.app,
            {"cards": ["water"], "checklists": ["power"]},
            clock=lambda: 1_700_000_000,
        )
        contents = packet["contents"]
        self.assertEqual(contents["total"], 2)
        self.assertEqual(
            [(item["kind"], item["label"]) for item in contents["items"]],
            [
                ("card", SECTION_LABELS["card"]),
                ("checklist", SECTION_LABELS["checklist"]),
            ],
        )
        self.assertEqual(
            [item["title"] for item in contents["items"]],
            [section["title"] for section in packet["sections"]],
        )
        for item in contents["items"]:
            self.assertEqual(set(item), {"kind", "label", "title"})

    def test_contents_are_bounded(self) -> None:
        self.assertEqual(
            MAX_CONTENTS, MAX_CARDS + MAX_CHECKLISTS + MAX_NOTES + MAX_MANUALS
        )
        packet = build_field_packet(self.app, {})
        self.assertLessEqual(len(packet["contents"]["items"]), MAX_CONTENTS)
        self.assertEqual(packet["contents"]["total"], len(packet["sections"]))
        self.assertEqual(
            len(packet["contents"]["items"]),
            len(emergency_cards()) + len(field_checklists()),
        )

    def test_packet_html_markdown_and_text_include_contents(self) -> None:
        self.library.notes["notes/water.md"] = {
            "path": "notes/water.md",
            "title": "Water plan",
            "text": "Step one",
        }
        self.library.manuals["m1"] = {
            "id": "m1",
            "title": "Pump guide",
            "text": "Prime the pump",
        }
        packet = build_field_packet(
            self.app,
            {
                "cards": ["water"],
                "checklists": [],
                "note_paths": ["notes/water.md"],
                "manual_ids": ["m1"],
            },
        )
        page = packet["html"]
        self.assertIn('<nav class="contents" aria-label="Contents">', page)
        self.assertIn('<h2 class="contents-heading">Contents</h2>', page)
        self.assertIn('<p class="contents-total">3 sections</p>', page)
        self.assertIn('<ol class="contents-list">', page)
        self.assertIn('href="#item-1"', page)
        self.assertIn('id="item-1"', page)
        self.assertIn('id="item-3"', page)
        self.assertIn("Water plan", page)
        self.assertIn("Pump guide", page)
        for label in ("Emergency card", "Saved note", "Manual excerpt"):
            self.assertIn(f'<span class="contents-kind">{label}</span>', page)

        markdown = packet["markdown"]
        self.assertIn("## Contents", markdown)
        contents_part = markdown.split("## Contents", 1)[1].split("## Emergency card", 1)[0]
        self.assertIn("1. Emergency card:", contents_part)
        self.assertIn("2. Saved note: Water plan", contents_part)
        self.assertIn("3. Manual excerpt: Pump guide", contents_part)

        text = packet["text"]
        self.assertIn("CONTENTS\n--------", text)
        self.assertIn("1. Emergency card:", text)
        self.assertIn("2. Saved note: Water plan", text)
        self.assertIn("3. Manual excerpt: Pump guide", text)

    def test_print_css_starts_each_section_on_a_new_page(self) -> None:
        page = build_field_packet(self.app, {"cards": ["water"], "checklists": []})["html"]
        self.assertIn("@media print", page)
        self.assertIn("break-before: page", page)
        self.assertIn("page-break-before: always", page)
        self.assertIn(".contents-list", page)
        self.assertIn(".contents-heading", page)

    def test_contents_titles_are_escaped_and_redacted(self) -> None:
        self.library.notes["notes/x.md"] = {
            "path": "notes/x.md",
            "title": "<script>alert(1)</script> token=supersecret",
            "text": "Safe body",
        }
        packet = build_field_packet(
            self.app,
            {"cards": [], "checklists": [], "note_paths": ["notes/x.md"]},
        )
        item = packet["contents"]["items"][0]
        self.assertEqual(item["title"], packet["sections"][0]["title"])
        self.assertNotIn("supersecret", item["title"])
        page = packet["html"]
        self.assertNotIn("<script>", page)
        self.assertNotIn("supersecret", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn('href="#item-1"', page)
        self.assertIn('<span class="contents-title">&lt;script&gt;', page)


if __name__ == "__main__":
    unittest.main()
