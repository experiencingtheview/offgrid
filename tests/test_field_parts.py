"""Tests for the Scavenger's parts library (workstream E, item 8)."""

from __future__ import annotations

import argparse
import base64
import contextlib
import io
import json
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from offgrid import field_parts
from offgrid.field_parts import CAUTION_TEXT, PartsError, PartsLibrary


PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 120


class PartsLibraryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / ".offgrid").mkdir()
        self.photo = self.root / "salvaged-fan.png"
        self.photo.write_bytes(PNG_BYTES)
        self.library = PartsLibrary(self.root)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_add_copies_photo_and_stores_specs_and_uses(self) -> None:
        entry = self.library.add(
            {
                "name": "Desk fan motor",
                "category": "motor",
                "condition": "spins by hand",
                "specs": ["voltage=12V DC", "shaft=4 mm"],
                "uses": ["small vent fan", "spare parts"],
                "source": "curb find on Oak Street",
                "notes": "cage is cracked",
                "photos": [str(self.photo)],
                "price": "should be ignored",
            }
        )
        self.assertEqual(entry["name"], "Desk fan motor")
        self.assertEqual(entry["specs"], {"voltage": "12V DC", "shaft": "4 mm"})
        self.assertEqual(entry["uses"], ["small vent fan", "spare parts"])
        self.assertEqual(len(entry["photos"]), 1)
        stored = self.root / ".offgrid/field/parts/photos" / entry["photos"][0]["file"]
        self.assertTrue(stored.is_file())
        self.assertEqual(stored.read_bytes(), PNG_BYTES)
        self.assertNotIn("price", entry)
        self.assertNotIn("price", entry["specs"])
        again = self.library.show(entry["id"])
        self.assertEqual(again["id"], entry["id"])
        self.assertEqual(again["photos"][0]["bytes"], len(PNG_BYTES))

    def test_photo_errors_are_clear(self) -> None:
        with self.assertRaises(PartsError) as ctx:
            self.library.add({"name": "Lamp", "photos": [str(self.root / "missing.jpg")]})
        self.assertIn("was not found", str(ctx.exception))
        bad = self.root / "notes.txt"
        bad.write_text("not a picture", encoding="utf-8")
        with self.assertRaises(PartsError) as ctx:
            self.library.add({"name": "Lamp", "photos": [str(bad)]})
        self.assertIn("JPG, PNG, GIF or WEBP", str(ctx.exception))
        self.assertEqual(self.library.list(), [])

    def test_hazardous_salvage_is_flagged_with_plain_handling(self) -> None:
        cases = {
            "Old microwave capacitor": "capacitor",
            "Laptop lithium battery pack": "lithium-battery",
            "Unknown unlabeled jug": "unknown-chemical",
            "Propane tank with valve": "fuel-gas",
            "Smoke detector from hallway": "smoke-detector",
        }
        for name, expected_id in cases.items():
            with self.subTest(name=name):
                entry = self.library.add({"name": name})
                self.assertTrue(entry["hazardous"])
                ids = [flag["id"] for flag in entry["hazards"]]
                self.assertIn(expected_id, ids)
                flag = next(item for item in entry["hazards"] if item["id"] == expected_id)
                self.assertEqual(flag["level"], "hazard")
                self.assertTrue(flag["handling"])
                self.assertTrue(flag["why"])
                self.assertEqual(entry["caution"], "")
        text = field_parts.format_entry(self.library.search("microwave")[0])
        self.assertTrue(text.startswith("HAZARDOUS:"))
        self.assertIn("What to do:", text)

    def test_user_hazard_flag_marks_entry_hazardous(self) -> None:
        entry = self.library.add({"name": "Mystery box", "hazards": ["smells like solvent"]})
        self.assertTrue(entry["hazardous"])
        labels = [flag["label"] for flag in entry["hazards"]]
        self.assertIn("You flagged this: smells like solvent", labels)
        # The automatic rules still add a caution because they did not classify it.
        self.assertEqual(entry["caution"], CAUTION_TEXT)

    def test_unclassified_item_is_not_silently_green(self) -> None:
        entry = self.library.add({"name": "Wooden stool", "category": "furniture"})
        self.assertFalse(entry["hazardous"])
        self.assertEqual(entry["caution"], CAUTION_TEXT)
        cautions = [flag for flag in entry["hazards"] if flag["level"] == "caution"]
        self.assertEqual(len(cautions), 1)
        self.assertEqual(cautions[0]["label"], CAUTION_TEXT)
        self.assertIn("CAUTION: " + CAUTION_TEXT, field_parts.format_entry(entry))

    def test_search_and_list_filters(self) -> None:
        fan = self.library.add(
            {"name": "Fan motor", "category": "motor", "uses": ["ventilation"], "specs": ["voltage=12V"]}
        )
        self.library.add({"name": "Old capacitor", "category": "electronics"})
        self.assertEqual([item["id"] for item in self.library.search("ventilation")], [fan["id"]])
        self.assertEqual([item["id"] for item in self.library.search("12V")], [fan["id"]])
        self.assertEqual(len(self.library.list(hazardous=True)), 1)
        self.assertEqual(len(self.library.list(hazardous=False)), 1)
        self.assertEqual([item["id"] for item in self.library.list(category="motor")], [fan["id"]])

    def test_remove_keeps_photo_files_and_needs_id(self) -> None:
        entry = self.library.add({"name": "Bicycle rack", "photos": [str(self.photo)]})
        photo_file = self.root / ".offgrid/field/parts/photos" / entry["photos"][0]["file"]
        result = self.library.remove(entry["id"])
        self.assertTrue(result["removed"])
        self.assertTrue(photo_file.is_file())
        self.assertTrue(self.photo.is_file())
        self.assertEqual(self.library.list(), [])
        with self.assertRaises(PartsError):
            self.library.remove(entry["id"])

    def test_export_is_explicit_and_never_touches_network(self) -> None:
        entry = self.library.add(
            {"name": "Garden hose reel", "uses": ["drip line"], "photos": [str(self.photo)]}
        )
        with self.assertRaises(PartsError):
            self.library.export_entry(entry["id"], "")
        out = self.root / "share.json"
        with mock.patch.object(socket, "socket", side_effect=AssertionError("network used")):
            result = self.library.export_entry(entry["id"], out, with_photos=True)
        self.assertTrue(result["ok"])
        self.assertIn("Nothing was sent anywhere", result["message"])
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(data["format"], "offgrid-part-share")
        self.assertEqual(data["entries"][0]["id"], entry["id"])
        self.assertEqual(data["photos"][0]["entry_id"], entry["id"])
        self.assertEqual(
            base64.b64decode(data["photos"][0]["content_base64"]), PNG_BYTES
        )

    def test_export_all_and_import_share(self) -> None:
        first = self.library.add({"name": "Wooden crate", "uses": ["shelving"]})
        self.library.add({"name": "Old capacitor"})
        out = self.root / "all-parts.json"
        result = self.library.export_all(out)
        self.assertEqual(result["entries"], 2)
        other_root = Path(self.temp.name) / "other"
        (other_root / ".offgrid").mkdir(parents=True)
        other = PartsLibrary(other_root)
        imported = other.import_share(out)
        self.assertEqual(imported["imported"], 2)
        names = sorted(item["name"] for item in other.list())
        self.assertEqual(names, ["Old capacitor", "Wooden crate"])
        ids = [item["id"] for item in other.list()]
        self.assertIn(first["id"], ids)
        self.assertIn("Nothing was sent anywhere", imported["message"])
        with self.assertRaises(PartsError):
            other.import_share(self.root / "missing.json")


class PartsCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / ".offgrid").mkdir()
        self.photo = self.root / "part.jpg"
        self.photo.write_bytes(b"\xff\xd8\xff" + b"0" * 50)
        self.parser = argparse.ArgumentParser()
        field_parts.add_arguments(self.parser)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _run(self, argv):
        args = self.parser.parse_args(argv)
        args.workspace = str(self.root)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = field_parts.handle_cli(args)
        return code, out.getvalue()

    def test_add_search_show_export_and_hazard_banner(self) -> None:
        code, text = self._run(
            [
                "add",
                "Old microwave capacitor",
                "--spec",
                "voltage=2000V",
                "--use",
                "parts donor",
                "--photo",
                str(self.photo),
            ]
        )
        self.assertEqual(code, 0)
        self.assertIn("Saved part.", text)
        self.assertTrue(text.splitlines()[1].startswith("HAZARDOUS:"))
        code, text = self._run(["list", "--hazardous"])
        self.assertEqual(code, 0)
        self.assertIn("Old microwave capacitor", text)
        self.assertIn("HAZARDOUS:", text)
        code, text = self._run(["search", "donor"])
        self.assertEqual(code, 0)
        self.assertIn("Old microwave capacitor", text)
        parts = PartsLibrary(self.root).list()
        ident = parts[0]["id"]
        code, text = self._run(["show", ident, "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(text)["id"], ident)
        out_file = self.root / "export.json"
        code, text = self._run(["export", ident, "--out", str(out_file)])
        self.assertEqual(code, 0)
        self.assertIn(f"Exported to {out_file}. Nothing was sent anywhere.", text)
        self.assertTrue(out_file.is_file())

    def test_remove_needs_yes_and_errors_exit_nonzero(self) -> None:
        self._run(["add", "Wooden stool"])
        ident = PartsLibrary(self.root).list()[0]["id"]
        code, text = self._run(["remove", ident])
        self.assertEqual(code, 2)
        self.assertIn("--yes", text)
        code, text = self._run(["remove", ident, "--yes"])
        self.assertEqual(code, 0)
        self.assertIn("Nothing was sent anywhere", text)
        code, text = self._run(["show", "missing-id"])
        self.assertEqual(code, 1)
        self.assertIn("no saved part", text)
        code, text = self._run(["export", ident, "--out", str(self.root / "x.json")])
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
