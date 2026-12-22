"""Tests for Water Witching Honest Edition (offgrid.field_dowsing)."""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from offgrid import field_dowsing, field_sources
from offgrid.field_dowsing import (
    DowsingError,
    HONEST_NOTE,
    LIMITS,
    WaterClues,
    add_arguments,
    handle_cli,
)


class Clock:
    def __init__(self, start: float = 1_800_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        self.now += 60.0
        return self.now


def _run(argv):
    parser = argparse.ArgumentParser(prog="offgrid water-witch")
    add_arguments(parser)
    args = parser.parse_args(list(argv))
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = handle_cli(args)
    return code, out.getvalue(), err.getvalue()


class WaterCluesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.clues = WaterClues(self.root, clock=Clock())

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_add_list_show_persist(self) -> None:
        site = self.clues.add_site(
            "Lower wash",
            terrain="broad valley floor",
            slope="gentle",
            water_loving_plants="cottonwoods along the wash",
            surface_water="seep",
            existing_wells="neighbor well depth 40 feet",
            note="south pasture",
        )
        self.assertTrue(site["id"])
        self.assertEqual(site["surface_water"], "seep")
        self.assertEqual(self.clues.list_sites()[0]["id"], site["id"])
        self.assertEqual(self.clues.show_site(site["id"])["name"], "Lower wash")
        self.assertEqual(self.clues.show_site("lower wash")["id"], site["id"])
        fresh = WaterClues(self.root)
        self.assertEqual(fresh.list_sites()[0]["name"], "Lower wash")
        self.assertEqual(fresh.show_site(site["id"])["existing_wells"], "neighbor well depth 40 feet")

    def test_empty_name_refused_and_unknown_site_refused(self) -> None:
        with self.assertRaises(DowsingError):
            self.clues.add_site("   ")
        with self.assertRaises(DowsingError):
            self.clues.assess("missing")
        with self.assertRaises(DowsingError):
            self.clues.add_site("Bad surface", surface_water="river")

    def test_real_clues_assessed_as_clues_only(self) -> None:
        site = self.clues.add_site(
            "Valley spring",
            terrain="valley bottom under low hills",
            slope="flat",
            water_loving_plants="willow and cottonwood",
            surface_water="spring",
            existing_wells="two old well records",
        )
        result = self.clues.assess(site["id"])
        present = {row["clue"] for row in result["clues"] if row["present"]}
        self.assertIn("valley or low ground", present)
        self.assertIn("water-loving plants", present)
        self.assertIn("surface water: spring", present)
        self.assertIn("existing well records", present)
        self.assertEqual(result["score"], len(present))
        self.assertEqual(result["certainty"], "clues only - not a drilling recommendation")
        self.assertFalse(result["dowsing_supported"])
        self.assertIn("not a probability", result["recommendation"].lower())
        self.assertIn("hydrologist", result["recommendation"].lower())
        self.assertIn("no guarantee", result["honest_note"].lower())
        for row in result["clues"]:
            self.assertIn(row["source_id"], ("usgs-water-dowsing", "usgs-locate-groundwater"))
        safety = result["safety"]
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(safety.get(key), key)
        self.assertIn("Do not drink untreated groundwater", safety["stop_and_get_help"])
        self.assertTrue(safety["sources"])

    def test_hill_no_clues_gives_low_score_and_honest_message(self) -> None:
        site = self.clues.add_site("Dry ridge", terrain="rocky hill", slope="steep ridge", surface_water="none")
        result = self.clues.assess(site["id"])
        self.assertEqual(result["score"], 0)
        self.assertEqual(result["certainty"], "clues only - not a drilling recommendation")
        self.assertIn("no real landscape clue", result["recommendation"].lower())
        self.assertFalse(result["dowsing_supported"])
        self.assertTrue(any("hill or ridge" == row["clue"] and not row["present"] for row in result["clues"]))

    def test_dowsing_note_is_honest_and_unsupported(self) -> None:
        note = self.clues.dowsing_note()
        self.assertFalse(note["supported"])
        low = (note["honest_note"] + " " + note["title"] + " " + note["offgrid_action"]).lower()
        self.assertIn("no proven scientific basis", low)
        self.assertIn("no guarantee", low)
        self.assertIn("does not use dowsing", low)
        self.assertIn("usgs", (note["honest_note"] + " " + note["real_method"]).lower())
        self.assertEqual({row["id"] for row in note["sources"]}, {"usgs-water-dowsing", "usgs-locate-groundwater"})

    def test_honest_note_and_limits_mention_no_scientific_basis_and_water_guarantee(self) -> None:
        self.assertIn("scientific examination", HONEST_NOTE.lower())
        self.assertIn("no guarantee of water", HONEST_NOTE.lower())
        self.assertIn("usgs", HONEST_NOTE.lower())
        self.assertIn("cannot locate water", LIMITS.lower())
        self.assertIn("never drink untreated groundwater", LIMITS.lower())

    def test_safety_has_water_treatment_and_official_sources(self) -> None:
        safety = self.clues.safety()
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(safety.get(key), key)
        procedure = safety["safe_procedure"].lower()
        self.assertIn("rolling boil for 1 minute", procedure)
        self.assertIn("3 minutes above 6,500 feet", procedure)
        self.assertIn("do not drink untreated groundwater", safety["stop_and_get_help"].lower())
        ids = {source["id"] for source in safety["sources"]}
        self.assertEqual(
            ids,
            {"usgs-water-dowsing", "usgs-locate-groundwater", "cdc-water-safe", "cdc-water-treatment", "ready-water"},
        )
        for source in safety["sources"]:
            self.assertTrue(source["url"].startswith("https://"))
            host = source["url"].split("/")[2].lower()
            self.assertTrue(
                any(host == allowed or host.endswith("." + allowed) for allowed in field_sources.OFFICIAL_HOSTS),
                host,
            )

    def test_status_and_sources(self) -> None:
        self.clues.add_site("One", terrain="valley")
        data = self.clues.status()
        self.assertEqual(data["sites"], 1)
        self.assertFalse(data["dowsing_supported"])
        self.assertEqual(data["site_names"], ["One"])
        self.assertEqual(len(self.clues.sources()), 5)

    def test_cli_json_flow(self) -> None:
        code, out, _ = _run(
            [
                "site-add",
                "Creek flat",
                "--terrain",
                "valley",
                "--plants",
                "willow",
                "--surface",
                "seep",
                "--wells",
                "old hand-dug well",
                "--workspace",
                str(self.root),
                "--json",
            ]
        )
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertTrue(data["ok"])
        ident = data["site"]["id"]
        code, out, _ = _run(["site-list", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["count"], 1)
        code, out, _ = _run(["assess", ident, "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertFalse(data["dowsing_supported"])
        self.assertGreaterEqual(data["score"], 3)
        self.assertIn("clues only", data["certainty"])
        code, out, _ = _run(["dowsing-note", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertFalse(data["supported"])
        self.assertIn("no proven scientific basis", data["title"].lower())
        code, out, _ = _run(["safety", "--workspace", str(self.root)])
        self.assertEqual(code, 0, out)
        self.assertIn("rolling boil", out.lower())
        self.assertIn("Do not drink untreated groundwater", out)

    def test_cli_bad_input_exit_two(self) -> None:
        code, out, _ = _run(["site-add", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 2, out)
        self.assertFalse(json.loads(out)["ok"])
        code, out, _ = _run(["assess", "missing", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 2, out)
        code, out, _ = _run(["sources", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(len(json.loads(out)["sources"]), 5)

    def test_no_network_imports_or_water_locator_claims(self) -> None:
        path = Path(field_dowsing.__file__)
        text = path.read_text(encoding="utf-8")
        for needle in (
            "import urllib",
            "import requests",
            "import socket",
            "import http.client",
            "from urllib",
            "from http",
        ):
            self.assertNotIn(needle, text)
        self.assertFalse(hasattr(self.clues, "find_water"))
        self.assertFalse(hasattr(self.clues, "dowse"))
        self.assertFalse(hasattr(self.clues, "dowsing_score"))


if __name__ == "__main__":
    unittest.main()
