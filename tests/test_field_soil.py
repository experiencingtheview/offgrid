"""Tests for the Soil Doctor (offgrid.field_soil)."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from offgrid import field_sources
from offgrid.field_soil import (
    AMENDMENTS,
    SoilDoctor,
    SoilError,
    add_arguments,
    handle_cli,
)


def _run(argv):
    parser = argparse.ArgumentParser()
    add_arguments(parser)
    args = parser.parse_args(argv)
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = handle_cli(args)
    return code, out.getvalue(), err.getvalue()


class SoilDoctorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.doctor = SoilDoctor(self.root)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_ph_bands_follow_sourced_ideal_range(self) -> None:
        self.doctor.add_test(ph=5.5)
        low = self.doctor.interpret()
        self.assertEqual(low["ph_band"], "below_ideal")
        self.assertIn("6.0 to 6.5", low["ph_note"])
        self.doctor.add_test(ph=6.2)
        ideal = self.doctor.interpret()
        self.assertEqual(ideal["ph_band"], "ideal")
        self.doctor.add_test(ph=6.8)
        high = self.doctor.interpret()
        self.assertEqual(high["ph_band"], "above_ideal")
        self.assertIn("wood ash", high["ph_note"].lower())

    def test_interpret_without_test_is_plain_error(self) -> None:
        with self.assertRaises(SoilError):
            self.doctor.interpret()

    def test_lead_hazard_values(self) -> None:
        play = self.doctor.add_test(lead_ppm=400, use="play")
        result = self.doctor.interpret(play)
        self.assertIsNotNone(result["lead_warning"])
        self.assertEqual(result["alerts"][0]["level"], "critical")
        self.assertIn("EPA", result["alerts"][0]["title"])
        yard = self.doctor.add_test(lead_ppm=1200, use="yard")
        yard_result = self.doctor.interpret(yard)
        self.assertIsNotNone(yard_result["lead_warning"])
        low = self.doctor.add_test(lead_ppm=300, use="play")
        low_result = self.doctor.interpret(low)
        self.assertIsNone(low_result["lead_warning"])
        self.assertIn("not an all-clear", low_result["lead_note"])
        self.assertIn("lab test", low_result["lead_note"].lower())

    def test_lead_alert_has_complete_safety_fields(self) -> None:
        entry = self.doctor.add_test(lead_ppm=450, use="play")
        alert = self.doctor.interpret(entry)["lead_warning"]
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(alert[key], key)
        hosts = " ".join(row["url"] for row in alert["sources"])
        self.assertIn("epa.gov", hosts)

    def test_photo_copy_is_hashed_and_original_kept(self) -> None:
        source = self.root / "soil.jpg"
        data = b"fake soil photo bytes"
        source.write_bytes(data)
        record = self.doctor.add_photo(source, note="north bed")
        self.assertEqual(record["sha256"], hashlib.sha256(data).hexdigest())
        self.assertEqual(record["bytes"], len(data))
        self.assertFalse(record["analyzed"])
        self.assertEqual(source.read_bytes(), data)
        copy = self.root / record["path"]
        self.assertTrue(copy.is_file())
        self.assertEqual(copy.read_bytes(), data)

    def test_photo_rejects_missing_and_symlink(self) -> None:
        with self.assertRaises(SoilError):
            self.doctor.add_photo(self.root / "missing.jpg")
        real = self.root / "real.jpg"
        real.write_bytes(b"photo")
        link = self.root / "link.jpg"
        try:
            os.symlink(real, link)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")
        with self.assertRaises(SoilError):
            self.doctor.add_photo(link)

    def test_compost_guide_lists_avoid_items(self) -> None:
        guide = self.doctor.amendment_guide("compost")
        joined = " ".join(guide["avoid"]).lower()
        for word in ("meat", "pet waste", "charcoal", "pressure-treated", "plywood"):
            self.assertIn(word, joined)
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(guide[key], key)

    def test_wood_ash_is_blocked_above_ideal_ph(self) -> None:
        result = self.doctor.check_amendment("wood_ash", ph=7.0)
        self.assertFalse(result["allowed"])
        self.assertEqual(result["level"], "warning")
        self.assertTrue(result["warnings"])
        warning = result["warnings"][0]
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(warning[key], key)
        self.assertIn("protective glasses", result["safety"]["safe_procedure"].lower())
        below = self.doctor.check_amendment("wood ash", ph=5.5)
        self.assertFalse(below["allowed"])
        self.assertIn("soil test", below["note"].lower())
        self.assertIn("extension", below["warnings"][0]["title"].lower())
        unknown_ph = self.doctor.check_amendment("wood_ash")
        self.assertFalse(unknown_ph["allowed"])
        self.assertIn("soil test", unknown_ph["warnings"][0]["title"].lower())

    def test_manure_requires_gloves_and_handwash(self) -> None:
        result = self.doctor.check_amendment("manure", for_edible=True)
        self.assertFalse(result["allowed"])
        self.assertEqual(result["level"], "warning")
        text = (result["note"] + " " + result["safety"]["safe_procedure"]).lower()
        self.assertIn("gloves", text)
        self.assertIn("20 seconds", text)
        self.assertTrue(result["warnings"][0]["sources"])
        not_edible = self.doctor.check_amendment("manure", for_edible=False)
        self.assertTrue(not_edible["allowed"])

    def test_unknown_amendment_is_stopped(self) -> None:
        result = self.doctor.check_amendment("mystery floor dust")
        self.assertFalse(result["allowed"])
        self.assertEqual(result["level"], "critical")
        self.assertIn("Do not use", result["note"])
        warning = result["warnings"][0]
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(warning[key], key)

    def test_every_amendment_has_complete_safety_and_sources(self) -> None:
        for key, guide in AMENDMENTS.items():
            with self.subTest(amendment=key):
                for field in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
                    self.assertTrue(guide[field], field)
                self.assertTrue(guide["avoid"])
                for source in guide["sources"]:
                    host = source["url"].split("/")[2].lower()
                    self.assertTrue(
                        any(host == allowed or host.endswith("." + allowed) for allowed in field_sources.OFFICIAL_HOSTS),
                        source["url"],
                    )

    def test_all_sources_are_official(self) -> None:
        rows = self.doctor.sources()
        self.assertTrue(rows)
        for row in rows:
            host = row["url"].split("/")[2].lower()
            self.assertTrue(
                any(host == allowed or host.endswith("." + allowed) for allowed in field_sources.OFFICIAL_HOSTS),
                row["url"],
            )

    def test_invalid_values_are_rejected(self) -> None:
        with self.assertRaises(SoilError):
            self.doctor.add_test(ph=15)
        with self.assertRaises(SoilError):
            self.doctor.add_test(use="roof")
        with self.assertRaises(SoilError):
            self.doctor.add_test(lead_ppm=-1)
        with self.assertRaises(SoilError):
            self.doctor.check_amendment("compost", ph=20)

    def test_summary_and_persistence(self) -> None:
        self.doctor.add_test(ph=6.3, notes="raised bed")
        again = SoilDoctor(self.root)
        summary = again.summary()
        self.assertEqual(summary["tests"], 1)
        self.assertEqual(summary["latest_test"]["ph"], 6.3)
        self.assertIsNotNone(summary["interpretation"])

    def test_cli_flow_and_exit_codes(self) -> None:
        code, out, _ = _run(["test-add", "--ph", "6.2", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["ph"], 6.2)
        code, out, _ = _run(["interpret", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["ph_band"], "ideal")
        code, out, _ = _run(["test-list", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["count"], 1)
        code, out, _ = _run(
            ["amendment-check", "wood_ash", "--ph", "7.0", "--workspace", str(self.root), "--json"]
        )
        self.assertEqual(code, 1, out)
        self.assertFalse(json.loads(out)["allowed"])
        code, out, _ = _run(
            ["amendment-check", "mystery dust", "--workspace", str(self.root), "--json"]
        )
        self.assertEqual(code, 1, out)
        self.assertEqual(json.loads(out)["level"], "critical")
        code, out, _ = _run(["amendments", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        self.assertGreaterEqual(json.loads(out)["count"], 6)
        code, out, _ = _run(["show", "--workspace", str(self.root)])
        self.assertEqual(code, 0, out)
        self.assertIn("does not analyze", out.lower())
        photo = self.root / "bed.jpg"
        photo.write_bytes(b"photo")
        code, out, _ = _run(
            ["photo-add", "--photo", str(photo), "--workspace", str(self.root), "--json"]
        )
        self.assertEqual(code, 0, out)
        self.assertFalse(json.loads(out)["analyzed"])
        code, out, _ = _run(["interpret", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)

    def test_no_network_imports(self) -> None:
        source = (Path(__file__).resolve().parents[1] / "offgrid" / "field_soil.py").read_text(
            encoding="utf-8"
        )
        for needle in ("import urllib", "import requests", "import socket", "import http.client", "from urllib", "from http"):
            self.assertNotIn(needle, source)


if __name__ == "__main__":
    unittest.main()
