"""Round 14: Heritage Seed Story Keeper."""

import tempfile
import unittest
from pathlib import Path

from offgrid import seed_stories as ss


class SeedStoriesTests(unittest.TestCase):
    def test_add_seed_story_note_and_detail(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            result = ss.add_seed(
                ws, "Cherokee Purple", "Tomato", source="Friend", year=1998,
                origin="East Tennessee", keeper="Aunt May", traits="Dusky fruit",
                story="She carried these seeds in a jar from the old garden.",
            )
            self.assertEqual(result["seed"]["id"], "cherokee-purple")
            self.assertEqual(result["seed"]["year"], 1998)
            self.assertEqual(len(result["seed"]["story_ids"]), 1)
            ss.add_story(ws, "cherokee-purple", "The drought year", "Only one plant survived, and she saved its seed.", told_by="Aunt May", on="2026-08-01")
            ss.add_note(ws, "cherokee-purple", 2026, "Six plants, heavy fruit set.", outcome="Saved seed from two fruit")
            detail = ss.seed_detail(ws, "cherokee-purple")
            self.assertEqual(len(detail["stories"]), 2)
            self.assertEqual(detail["stories"][1]["told_by"], "Aunt May")
            self.assertEqual(detail["notes"][0]["year"], 2026)
            self.assertFalse(detail["shared"])
            text = "\n".join(ss.format_detail(detail))
            self.assertIn("Cherokee Purple", text)
            self.assertIn("The drought year", text)
            self.assertIn("never share treated seed", text)

    def test_duplicate_names_get_distinct_ids_and_list(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            first = ss.add_seed(ws, "Glass Gem", "Corn")
            second = ss.add_seed(ws, "Glass Gem", "Corn")
            self.assertEqual(first["seed"]["id"], "glass-gem")
            self.assertEqual(second["seed"]["id"], "glass-gem-2")
            rows = ss.list_seeds(ws)
            self.assertEqual(len(rows), 2)
            self.assertIn("Saved seeds: 2", "\n".join(ss.format_list(rows)))

    def test_card_and_export_are_local_new_files_only(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp) / "ws"
            ws.mkdir()
            ss.add_seed(ws, "Turkey Red", "Wheat", source="Seed swap", year=1890, story="A family grew it for four generations.", keeper="Eli")
            card = ss.card_text(ws, "turkey-red")
            self.assertIn("HERITAGE SEED CARD", card["text"])
            self.assertIn("four generations", card["text"])
            self.assertIn("Sharing note:", card["note"])
            out = Path(temp) / "cards.md"
            result = ss.export_cards(ws, out)
            self.assertEqual(result["seeds"], 1)
            content = out.read_text(encoding="utf-8")
            self.assertIn("# Heritage Seed Story Cards", content)
            self.assertIn("Turkey Red", content)
            with self.assertRaises(ss.SeedError):
                ss.export_cards(ws, out)

    def test_validation_and_unknown_ids(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            with self.assertRaises(ss.SeedError):
                ss.add_seed(ws, "", "Tomato")
            with self.assertRaises(ss.SeedError):
                ss.add_seed(ws, "Test", "")
            with self.assertRaises(ss.SeedError):
                ss.add_seed(ws, "Test", "Bean", year=1200)
            ss.add_seed(ws, "Test", "Bean")
            with self.assertRaises(ss.SeedError):
                ss.add_story(ws, "missing", "Title", "Body")
            with self.assertRaises(ss.SeedError):
                ss.add_story(ws, "test", "Title", "   ")
            with self.assertRaises(ss.SeedError):
                ss.add_note(ws, "test", 2026, "")
            with self.assertRaises(ss.SeedError):
                ss.card_text(ws, "nope")


if __name__ == "__main__":
    unittest.main()
