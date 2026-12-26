"""Tests for the salvage vehicle parts cross-reference ledger."""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from offgrid import field_interchange, field_log
from offgrid.field_interchange import InterchangeError, InterchangeLedger

REPO_ROOT = Path(__file__).resolve().parent.parent


def _parse(argv):
    parser = argparse.ArgumentParser()
    field_interchange.add_arguments(parser)
    return parser.parse_args(argv)


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = field_interchange.handle_cli(_parse(argv))
    return code, out.getvalue(), err.getvalue()


class InterchangeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.ledger = InterchangeLedger(self.root)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_add_list_show_and_persist(self) -> None:
        record = self.ledger.add_part(
            "Alternator",
            oem_number="12345-ABC",
            donor_vehicle="2004 Honda Civic",
            fits=["2001-2005 Honda Civic 1.7L"],
            category="charging",
            condition="used, spins freely",
            source_note="pull-a-part yard",
            verified=True,
            notes="owner checked part number",
        )
        self.assertEqual(record["compatibility"], "owner_recorded_verified")
        self.assertFalse(record["safety_critical"])
        self.assertIsNone(record["warning"])
        self.assertIn("OffGrid has not verified", record["compatibility_note"])
        rows = self.ledger.list_parts()
        self.assertEqual(len(rows), 1)
        again = InterchangeLedger(self.root).show_part(record["id"])
        self.assertEqual(again["part_name"], "Alternator")
        self.assertEqual(again["fits"], ["2001-2005 Honda Civic 1.7L"])
        self.assertNotIn("price", record)
        self.assertNotIn("price", again)

    def test_validation(self) -> None:
        with self.assertRaises(InterchangeError):
            self.ledger.add_part("   ")
        with self.assertRaises(InterchangeError):
            self.ledger.show_part("missing")
        with self.assertRaises(InterchangeError):
            self.ledger.check_fit("missing", "2004 Honda Civic")
        record = self.ledger.add_part("Mirror", fits=["2004 Honda Civic"])
        with self.assertRaises(InterchangeError):
            self.ledger.check_fit(record["id"], "")
        with self.assertRaises(InterchangeError):
            self.ledger.add_part("Mirror", fits=42)

    def test_search_by_part_name_and_fits_vehicle(self) -> None:
        self.ledger.add_part("Alternator", fits=["2001-2005 Honda Civic"])
        self.ledger.add_part("Tail light", fits=["2010 Toyota Corolla"])
        by_part = self.ledger.search("altern")
        self.assertEqual([r["part_name"] for r in by_part], ["Alternator"])
        self.assertFalse(by_part[0]["verified"])
        self.assertEqual(by_part[0]["compatibility"], "owner_recorded_unverified")
        by_vehicle = self.ledger.search("", fits_vehicle="Corolla")
        self.assertEqual([r["part_name"] for r in by_vehicle], ["Tail light"])
        by_name = self.ledger.search("", part_name="tail")
        self.assertEqual(len(by_name), 1)

    def test_check_fit_only_reports_owner_records(self) -> None:
        record = self.ledger.add_part(
            "Alternator",
            fits=["2004 Honda Civic"],
            verified=False,
        )
        recorded = self.ledger.check_fit(record["id"], "2004 Honda Civic")
        self.assertEqual(recorded["status"], "owner_recorded")
        self.assertFalse(recorded["verified"])
        self.assertIsNone(recorded["safety"])
        not_recorded = self.ledger.check_fit(record["id"], "2015 Ford F-150")
        self.assertEqual(not_recorded["status"], "not_recorded")
        self.assertIn("does not know whether it fits", not_recorded["compatibility_note"])

    def test_safety_critical_detection_by_category_and_keywords(self) -> None:
        for category, name in (
            ("brakes", "Front pads"),
            ("", "Front brake caliper"),
            ("steering", "Rack"),
            ("", "Tie rod end"),
            ("suspension", "Strut"),
            ("airbags", "Passenger module"),
            ("", "Seatbelt pretensioner"),
            ("", "Fuel pump"),
            ("wheels_tires", "Alloy wheel"),
            ("", "Front tire"),
            ("structure", "Frame rail"),
        ):
            with self.subTest(category=category, name=name):
                self.assertTrue(
                    field_interchange.detect_safety_critical(category, name, ""),
                    (category, name),
                )
        self.assertFalse(field_interchange.detect_safety_critical("", "Cup holder", ""))
        self.assertFalse(field_interchange.detect_safety_critical("", "Floor mat", ""))

    def test_safety_critical_part_has_complete_safety_block(self) -> None:
        record = self.ledger.add_part(
            "Front brake caliper",
            fits=["2004 Honda Civic"],
            verified=True,
        )
        self.assertTrue(record["safety_critical"])
        sheet = record["safety"]
        self.assertIsNotNone(sheet)
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(sheet[key], key)
        hosts = " ".join(s["url"] for s in sheet["sources"])
        self.assertIn("bar.ca.gov", hosts)
        check = self.ledger.check_fit(record["id"], "2004 Honda Civic")
        self.assertEqual(check["status"], "owner_recorded")
        self.assertTrue(check["verified"])
        self.assertIsNotNone(check["safety"])
        self.assertTrue(check["sources"])
        self.assertIn("qualified", check["safety"]["stop_and_get_help"].lower())
        titles = [entry["title"] for entry in field_log.recent(self.root, 20)]
        self.assertIn("Safety-critical salvage part recorded", titles)

    def test_airbag_safety_cites_restraint_sources_and_oem_warning(self) -> None:
        record = self.ledger.add_part("Airbag module", category="airbags")
        sheet = record["safety"]
        self.assertIsNotNone(sheet)
        hosts = " ".join(s["url"] for s in sheet["sources"])
        self.assertIn("nhtsa.gov", hosts)
        self.assertIn("phmsa.dot.gov", hosts)
        self.assertIn("OEM", sheet["safe_procedure"])
        self.assertIn("authorized", sheet["safe_procedure"].lower())
        self.assertIn("Stop", sheet["stop_and_get_help"])
        by_category = self.ledger.safety_sheet("airbags")
        self.assertEqual(by_category["kind"], "restraint")
        by_id = self.ledger.safety_sheet(record["id"])
        self.assertEqual(by_id["kind"], "restraint")
        general = self.ledger.safety_sheet("suspension")
        self.assertEqual(general["kind"], "general")
        self.assertTrue(general["sources"])
        self.assertIn("bar.ca.gov", general["sources"][0]["url"])

    def test_sources_are_official(self) -> None:
        rows = self.ledger.sources()
        self.assertGreaterEqual(len(rows), 3)
        for row in rows:
            self.assertTrue(row["url"].startswith("https://"))
            self.assertTrue(row["publisher"])
            self.assertTrue(row["title"])
            self.assertTrue(row["supports"])

    def test_summary(self) -> None:
        self.ledger.add_part("Front brake pads", category="brakes", verified=False)
        self.ledger.add_part("Alternator", verified=True)
        summary = self.ledger.summary()
        self.assertEqual(summary["count"], 2)
        self.assertEqual(summary["safety_critical"], 1)
        self.assertEqual(summary["verified"], 1)
        self.assertEqual(summary["unverified"], 1)
        self.assertIn("does not verify fitment", summary["note"])

    def test_cli_json_flow(self) -> None:
        code, out, _ = _run(
            [
                "add",
                "--part",
                "Front brake caliper",
                "--oem",
                "45018-S5A-A00",
                "--fits",
                "2004 Honda Civic",
                "--category",
                "brakes",
                "--workspace",
                str(self.root),
                "--json",
            ]
        )
        self.assertEqual(code, 0, out)
        added = json.loads(out)
        self.assertTrue(added["safety_critical"])
        ident = added["id"]
        code, out, _ = _run(["list", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["count"], 1)
        code, out, _ = _run(
            ["fit", ident, "--target", "2004 Honda Civic", "--workspace", str(self.root), "--json"]
        )
        self.assertEqual(code, 0, out)
        result = json.loads(out)
        self.assertEqual(result["status"], "owner_recorded")
        self.assertIsNotNone(result["safety"])
        code, out, _ = _run(["safety", "airbags", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["kind"], "restraint")
        code, out, _ = _run(["summary", "--workspace", str(self.root)])
        self.assertEqual(code, 0, out)
        self.assertIn("safety-critical", out)
        code, out, _ = _run(["sources", "--workspace", str(self.root)])
        self.assertEqual(code, 0, out)
        self.assertIn("NHTSA", out)
        code, out, _ = _run(["show", "missing", "--workspace", str(self.root)])
        self.assertEqual(code, 2)
        self.assertIn("Interchange could not finish", out)

    def test_search_cli_plain_and_json(self) -> None:
        self.ledger.add_part("Airbag module", fits=["2004 Honda Civic"], category="airbags")
        code, out, _ = _run(
            ["search", "airbag", "--workspace", str(self.root), "--json"]
        )
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["matches"][0]["compatibility"], "owner_recorded_unverified")
        self.assertTrue(data["matches"][0]["safety_critical"])
        self.assertIsNotNone(data["matches"][0]["safety"])
        code, out, _ = _run(["search", "nothing", "--workspace", str(self.root)])
        self.assertEqual(code, 0, out)
        self.assertIn("No salvage parts", out)

    def test_no_network_imports(self) -> None:
        text = (REPO_ROOT / "offgrid" / "field_interchange.py").read_text(encoding="utf-8")
        for banned in (
            "import urllib",
            "import requests",
            "import socket",
            "import http.client",
            "from urllib",
            "from http",
        ):
            self.assertNotIn(banned, text)


if __name__ == "__main__":
    unittest.main()
