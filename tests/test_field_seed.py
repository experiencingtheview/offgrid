"""Tests for the seed and harvest ledger (offgrid.field_seed)."""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from offgrid import field_seed
from offgrid.field_seed import SeedError, SeedLedger


def _args(argv):
    parser = argparse.ArgumentParser()
    field_seed.add_arguments(parser)
    return parser.parse_args(argv)


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = field_seed.handle_cli(_args(argv))
    return code, out.getvalue(), err.getvalue()


class SeedCalculationTests(unittest.TestCase):
    def test_germination_percent_math(self):
        self.assertEqual(field_seed.germination_percent(10, 10), 100.0)
        self.assertEqual(field_seed.germination_percent(10, 7), 70.0)
        self.assertEqual(field_seed.germination_percent(3, 1), 33.3)
        self.assertEqual(field_seed.germination_percent(7, 0), 0.0)

    def test_invalid_counts_are_rejected(self):
        for tested, germinated in ((0, 0), (-1, 0), (10, 11), (10, -1), (1001, 5)):
            with self.subTest(tested=tested, germinated=germinated):
                with self.assertRaises(SeedError):
                    field_seed.germination_percent(tested, germinated)
        with self.assertRaises(SeedError):
            field_seed.germination_percent(True, 1)
        with self.assertRaises(SeedError):
            field_seed.germination_percent(10, 2.5)

    def test_interpretation_bands_and_source_note(self):
        cases = (
            (95.0, "high"),
            (90.0, "high"),
            (80.0, "fair"),
            (70.0, "fair"),
            (65.0, "borderline"),
            (60.0, "borderline"),
            (40.0, "low"),
            (0.0, "low"),
        )
        for percent, band in cases:
            with self.subTest(percent=percent):
                result = field_seed.germination_interpretation(percent)
                self.assertEqual(result["band"], band)
                self.assertEqual(result["percent"], percent)
                self.assertIn("University of Illinois Extension", result["source_note"])
                self.assertIn("not an OffGrid guarantee", result["source_note"])
                self.assertTrue(result["advice"])
                urls = " ".join(item["url"] for item in result["sources"])
                self.assertIn("extension.illinois.edu", urls)
                self.assertIn("usda.gov", urls)
        self.assertIn("sow a little heavier", field_seed.germination_interpretation(80)["advice"])
        self.assertIn("best to buy new", field_seed.germination_interpretation(40)["advice"])
        with self.assertRaises(SeedError):
            field_seed.germination_interpretation(101)
        with self.assertRaises(SeedError):
            field_seed.germination_interpretation("abc")


class SeedLedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.ledger = SeedLedger(self.root, clock=lambda: 1_800_000_000.0)

    def tearDown(self):
        self.temp.cleanup()

    def test_plantings_add_list_and_validation(self):
        row = self.ledger.add_planting(
            "Tomato",
            variety="Roma",
            location="Bed 1",
            sow_date="2027-03-15",
            count=12,
            notes="from saved seed",
        )
        self.assertTrue(row["id"].startswith("planting-"))
        self.assertEqual(row["sow_date"], "2027-03-15")
        rows = self.ledger.list_plantings()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["crop"], "Tomato")
        with self.assertRaises(SeedError):
            self.ledger.add_planting("")
        with self.assertRaises(SeedError):
            self.ledger.add_planting("Bean", sow_date="03/15/2027")
        with self.assertRaises(SeedError):
            self.ledger.add_planting("Bean", count=0)
        with self.assertRaises(SeedError):
            self.ledger.add_planting("Bean", count=True)

    def test_germination_is_recorded_with_interpretation(self):
        planting = self.ledger.add_planting("Bean", variety="Provider")
        result = self.ledger.record_germination(planting["id"], 10, 8, notes="paper towel")
        self.assertEqual(result["percent"], 80.0)
        self.assertEqual(result["band"], "fair")
        self.assertIn("sow a little heavier", result["advice"])
        self.assertTrue(result["sources"])
        self.assertTrue(result["tested_at"])
        # The saved state keeps the test.
        reloaded = SeedLedger(self.root)
        summary = reloaded.summary()
        self.assertEqual(summary["germination_tests"], 1)
        self.assertEqual(summary["yields"]["count"], 0)

    def test_germination_by_unique_crop_name(self):
        self.ledger.add_planting("Pea")
        result = self.ledger.record_germination("pea", 5, 5)
        self.assertEqual(result["percent"], 100.0)
        self.assertEqual(result["band"], "high")

    def test_ambiguous_crop_name_needs_id(self):
        first = self.ledger.add_planting("Lettuce", location="A")
        self.ledger.add_planting("Lettuce", location="B")
        with self.assertRaises(SeedError):
            self.ledger.record_germination("Lettuce", 10, 8)
        result = self.ledger.record_germination(first["id"], 10, 8)
        self.assertEqual(result["crop"], "Lettuce")

    def test_yields_add_and_sum_by_unit(self):
        tomato = self.ledger.add_planting("Tomato")
        bean = self.ledger.add_planting("Bean")
        self.ledger.add_yield(tomato["id"], 2.5, "kg", date="2027-07-01")
        self.ledger.add_yield("tomato", 1.5, "kg", date="2027-07-08")
        self.ledger.add_yield(bean["id"], 3, "lb")
        summary = self.ledger.yield_summary()
        self.assertEqual(summary["by_unit"]["kg"], 4.0)
        self.assertEqual(summary["by_unit"]["lb"], 3.0)
        self.assertEqual(summary["count"], 3)
        self.assertEqual(len(self.ledger.yields(tomato["id"])), 2)
        with self.assertRaises(SeedError):
            self.ledger.add_yield(tomato["id"], 0, "kg")
        with self.assertRaises(SeedError):
            self.ledger.add_yield(tomato["id"], 1, "")
        with self.assertRaises(SeedError):
            self.ledger.add_yield("missing", 1, "kg")

    def test_seed_lots_and_viability(self):
        lot = self.ledger.add_seed_lot(
            "Pepper", variety="Jalapeno", source="saved", saved_date="2026-09-01"
        )
        self.assertEqual(lot["source"], "saved")
        self.assertEqual(len(self.ledger.list_seed_lots()), 1)
        result = self.ledger.test_viability(lot["id"], 10, 4, notes="old packet")
        self.assertEqual(result["percent"], 40.0)
        self.assertEqual(result["band"], "low")
        self.assertIn("best to buy new", result["advice"])
        self.assertEqual(SeedLedger(self.root).summary()["viability_tests"], 1)
        with self.assertRaises(SeedError):
            self.ledger.test_viability("missing-lot", 10, 5)

    def test_swap_add_and_complete(self):
        lot = self.ledger.add_seed_lot("Squash", variety="Butternut")
        swap = self.ledger.add_swap(
            lot["id"], "Neighbor Ana", wanted="Tomato seed", notes="drop at gate"
        )
        self.assertEqual(swap["status"], "open")
        self.assertIn("Squash", swap["offered"])
        done = self.ledger.complete_swap(swap["id"], note="traded on Saturday")
        self.assertEqual(done["status"], "completed")
        self.assertTrue(done["completed_at"])
        self.assertIn("traded on Saturday", done["notes"])
        summary = self.ledger.summary()
        self.assertEqual(summary["swaps_open"], 0)
        self.assertEqual(summary["swaps_completed"], 1)
        with self.assertRaises(SeedError):
            self.ledger.add_swap(lot["id"], "")
        with self.assertRaises(SeedError):
            self.ledger.add_swap(lot["id"], "Ana", status="published")
        with self.assertRaises(SeedError):
            self.ledger.complete_swap("swap-missing")

    def test_summary_and_persistence(self):
        planting = self.ledger.add_planting("Carrot", sow_date="2027-04-01")
        self.ledger.record_germination(planting["id"], 10, 9)
        self.ledger.add_yield(planting["id"], 1.25, "kg", date="2027-08-01")
        self.ledger.add_seed_lot("Carrot", saved_date="2027-08-02")
        summary = self.ledger.summary()
        self.assertEqual(summary["plantings"], 1)
        self.assertEqual(summary["germination_tests"], 1)
        self.assertEqual(summary["seed_lots"], 1)
        self.assertEqual(summary["yields"]["by_unit"]["kg"], 1.25)
        self.assertIn("general guidance", summary["note"])
        urls = " ".join(item["url"] for item in summary["sources"])
        self.assertIn("extension.illinois.edu", urls)
        # A second instance reads the same local state.
        again = SeedLedger(self.root)
        self.assertEqual(again.summary()["plantings"], 1)
        self.assertEqual(len(again.list_plantings()), 1)

    def test_no_network_imports_in_module(self):
        source = Path(field_seed.__file__).read_text(encoding="utf-8")
        for needle in ("import urllib", "import requests", "import socket", "http.client"):
            with self.subTest(needle=needle):
                self.assertNotIn(needle, source)


class SeedCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_planting_germination_yield_and_summary_json(self):
        code, out, _ = _run(
            [
                "planting-add",
                "--crop",
                "Tomato",
                "--variety",
                "Roma",
                "--sow-date",
                "2027-03-15",
                "--count",
                "10",
                "--workspace",
                str(self.root),
                "--json",
            ]
        )
        self.assertEqual(code, 0, out)
        planting = json.loads(out)
        self.assertEqual(planting["crop"], "Tomato")

        code, out, _ = _run(
            [
                "germination",
                planting["id"],
                "--tested",
                "10",
                "--germinated",
                "8",
                "--workspace",
                str(self.root),
                "--json",
            ]
        )
        self.assertEqual(code, 0, out)
        germ = json.loads(out)
        self.assertEqual(germ["percent"], 80.0)
        self.assertEqual(germ["band"], "fair")

        code, out, _ = _run(
            [
                "yield-add",
                planting["id"],
                "--amount",
                "2.5",
                "--unit",
                "kg",
                "--date",
                "2027-07-01",
                "--workspace",
                str(self.root),
                "--json",
            ]
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["amount"], 2.5)

        code, out, _ = _run(
            ["summary", "--workspace", str(self.root), "--json"]
        )
        self.assertEqual(code, 0, out)
        summary = json.loads(out)
        self.assertEqual(summary["plantings"], 1)
        self.assertEqual(summary["germination_tests"], 1)
        self.assertEqual(summary["yields"]["by_unit"]["kg"], 2.5)

    def test_lot_viability_swap_and_sources(self):
        code, out, _ = _run(
            [
                "lot-add",
                "--crop",
                "Pepper",
                "--variety",
                "Jalapeno",
                "--saved-date",
                "2026-09-01",
                "--workspace",
                str(self.root),
                "--json",
            ]
        )
        self.assertEqual(code, 0, out)
        lot = json.loads(out)
        code, out, _ = _run(
            [
                "viability",
                lot["id"],
                "--tested",
                "10",
                "--germinated",
                "9",
                "--workspace",
                str(self.root),
                "--json",
            ]
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["band"], "high")

        code, out, _ = _run(
            [
                "swap-add",
                lot["id"],
                "--with",
                "Neighbor Ana",
                "--wanted",
                "Tomato seed",
                "--workspace",
                str(self.root),
                "--json",
            ]
        )
        self.assertEqual(code, 0, out)
        swap = json.loads(out)
        code, out, _ = _run(
            ["swap-done", swap["id"], "--notes", "done", "--workspace", str(self.root), "--json"]
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["status"], "completed")

        code, out, _ = _run(["sources", "--workspace", str(self.root)])
        self.assertEqual(code, 0, out)
        self.assertIn("University of Illinois Extension", out)
        self.assertIn("extension.illinois.edu", out)
        code, out, _ = _run(
            ["planting-add", "--crop", "Bean", "--sow-date", "bad", "--workspace", str(self.root)]
        )
        self.assertEqual(code, 2)
        self.assertIn("YYYY-MM-DD", out)

    def test_missing_counts_and_plain_output(self):
        code, out, _ = _run(["planting-add", "--crop", "Bean", "--workspace", str(self.root)])
        self.assertEqual(code, 0, out)
        self.assertIn("Planting saved", out)
        code, out, _ = _run(
            ["germination", "Bean", "--workspace", str(self.root)]
        )
        self.assertEqual(code, 2)
        self.assertIn("--tested", out)
        with self.assertRaises(SystemExit) as ctx:
            _run(["--help"])
        self.assertEqual(ctx.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
