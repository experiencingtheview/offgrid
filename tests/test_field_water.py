"""Tests for the emergency water finder (offgrid.field_water)."""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from offgrid import field_sources
from offgrid.field_water import (
    STATE_NOTE,
    WaterError,
    WaterFinder,
    add_arguments,
    guidance,
    handle_cli,
    treatment,
)

SAFETY_KEYS = ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources")


def _run_cli(argv):
    parser = argparse.ArgumentParser(prog="offgrid water")
    add_arguments(parser)
    args = parser.parse_args(argv)
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = handle_cli(args)
    return code, out.getvalue(), err.getvalue()


def _assert_official_sources(test, sources):
    test.assertTrue(sources)
    for source in sources:
        test.assertTrue(source["url"].startswith("https://"), source)
        host = source["url"].split("/")[2].lower()
        test.assertTrue(
            any(host == h or host.endswith("." + h) for h in field_sources.OFFICIAL_HOSTS),
            source["url"],
        )
        test.assertTrue(source["publisher"])
        test.assertTrue(source["title"])
        test.assertTrue(source["supports"])


class WaterSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_add_list_find_and_persist(self) -> None:
        finder = WaterFinder(self.root)
        row = finder.add_source(
            "North creek",
            kind="surface",
            location="behind camp",
            reliability="fair",
            tested="untested",
            notes="flows after rain",
        )
        self.assertEqual(row["name"], "North creek")
        self.assertEqual(row["kind"], "surface")
        self.assertEqual(finder.find_source(row["id"])["name"], "North creek")
        self.assertEqual(finder.find_source("north creek")["id"], row["id"])
        reloaded = WaterFinder(self.root)
        self.assertEqual(len(reloaded.list_sources()), 1)
        self.assertEqual(reloaded.list_sources()[0]["notes"], "flows after rain")
        self.assertIn("does not locate water", STATE_NOTE)

    def test_bad_input_is_plain(self) -> None:
        finder = WaterFinder(self.root)
        with self.assertRaises(WaterError):
            finder.add_source("")
        with self.assertRaises(WaterError):
            finder.add_source("x", kind="magic")
        with self.assertRaises(WaterError):
            finder.add_source("x", reliability="great")
        with self.assertRaises(WaterError):
            finder.add_source("x", tested="maybe")
        with self.assertRaises(WaterError):
            finder.find_source("missing")

    def test_tested_surface_source_has_no_untested_warning(self) -> None:
        finder = WaterFinder(self.root)
        finder.add_source("Tested well", kind="well", tested="tested", reliability="good")
        result = finder.plan()
        self.assertEqual(result["alerts"], [])
        self.assertEqual(result["level"], "none")

    def test_untested_surface_source_warns_with_full_safety(self) -> None:
        finder = WaterFinder(self.root)
        finder.add_source("Creek", kind="surface", tested="untested")
        result = finder.plan()
        self.assertEqual(result["level"], "warning")
        self.assertTrue(result["alerts"])
        block = result["alerts"][0]
        self.assertEqual(block["id"].split("-")[0], "untested")
        for key in SAFETY_KEYS:
            self.assertTrue(block[key], key)
        self.assertIn("rolling boil for 1 minute", " ".join(block["safe_procedure"]))
        self.assertIn("3 minutes", " ".join(block["safe_procedure"]))
        _assert_official_sources(self, block["sources"])
        joined = " ".join(block["safe_procedure"]).lower()
        self.assertIn("6,500", joined)
        self.assertIn("clean cloth", joined)

    def test_unknown_or_untested_well_rain_spring_warns(self) -> None:
        finder = WaterFinder(self.root)
        for index, kind in enumerate(("well", "rain", "spring", "other")):
            finder.add_source(f"source {index}", kind=kind, tested="unknown")
        result = finder.plan()
        self.assertEqual(len(result["alerts"]), 4)
        for block in result["alerts"]:
            self.assertIn("Treat", block["title"])
            for key in SAFETY_KEYS:
                self.assertTrue(block[key], key)

    def test_chemical_note_says_boiling_does_not_fix_it(self) -> None:
        finder = WaterFinder(self.root)
        finder.add_source(
            "Spring by road",
            kind="spring",
            tested="tested",
            notes="fuel spill nearby last year",
        )
        result = finder.plan()
        self.assertEqual(result["level"], "critical")
        block = [b for b in result["alerts"] if b["id"].startswith("contamination")][0]
        self.assertIn("boiling will not", block["why"].lower())
        self.assertIn("do not collect", " ".join(block["safe_procedure"]).lower())
        self.assertTrue(block["stop_and_get_help"])
        ids = {s["id"] for s in block["sources"]}
        self.assertIn("cdc-water-boil-limit", ids)
        _assert_official_sources(self, block["sources"])

    def test_do_not_drink_advisory_requires_bottled_water(self) -> None:
        finder = WaterFinder(self.root)
        finder.add_source(
            "Tap", kind="tap", tested="untested", notes="do not drink advisory active"
        )
        result = finder.plan()
        block = [b for b in result["alerts"] if b["id"] == "do-not-drink-advisory"][0]
        self.assertEqual(block["level"], "critical")
        joined = " ".join(block["safe_procedure"]).lower()
        self.assertIn("commercially bottled water", joined)
        ids = {s["id"] for s in block["sources"]}
        self.assertIn("cdc-water-advisory", ids)

    def test_boil_water_advisory_and_tap_notice(self) -> None:
        finder = WaterFinder(self.root)
        finder.add_source(
            "Town tap", kind="tap", tested="untested", notes="boil water advisory"
        )
        finder.add_source("Camp tap", kind="tap", tested="unknown")
        result = finder.plan()
        boil = [b for b in result["alerts"] if b["id"] == "boil-water-advisory"]
        self.assertEqual(len(boil), 1)
        self.assertIn("1 minute", " ".join(boil[0]["safe_procedure"]))
        tap = [b for b in result["alerts"] if b["id"].startswith("tap-advisory")]
        self.assertEqual(len(tap), 1)
        self.assertIn("boil-water", tap[0]["why"].lower())
        _assert_official_sources(self, tap[0]["sources"])

    def test_flood_note_warns_never_enter_floodwater(self) -> None:
        finder = WaterFinder(self.root)
        finder.add_source(
            "Wash", kind="surface", tested="untested", notes="floodwater crossing"
        )
        result = finder.plan()
        block = [b for b in result["alerts"] if b["id"].startswith("contamination")][0]
        text = " ".join([block["why"], " ".join(block["recognize"]), " ".join(block["safe_procedure"]), block["stop_and_get_help"]]).lower()
        self.assertIn("floodwater", text)
        self.assertIn("do not walk or drive", text)
        ids = {s["id"] for s in block["sources"]}
        self.assertIn("nws-flood", ids)

    def test_bad_reliability_warns(self) -> None:
        finder = WaterFinder(self.root)
        finder.add_source("Old tank", kind="other", tested="tested", reliability="bad")
        result = finder.plan()
        self.assertEqual(result["level"], "warning")
        self.assertIn("bad", result["alerts"][0]["title"].lower())

    def test_plan_without_sources_is_honest(self) -> None:
        finder = WaterFinder(self.root)
        result = finder.plan()
        self.assertEqual(result["level"], "none")
        self.assertEqual(result["sources"], [])
        self.assertIn("does not locate water", result["note"])


class WaterTreatmentTests(unittest.TestCase):
    def test_boiling_steps_and_elevation_and_cloudy_filter(self) -> None:
        data = treatment()
        boiling = [m for m in data["methods"] if m["id"] == "boiling"][0]
        steps = " ".join(boiling["steps"])
        self.assertIn("full rolling boil for 1 minute", steps)
        self.assertIn("6,500 feet", steps)
        self.assertIn("3 minutes", steps)
        self.assertIn("cloudy", steps.lower())
        self.assertIn("clean cloth", steps)
        self.assertIn("paper towel", steps)
        self.assertIn("coffee filter", steps)
        self.assertIn("will NOT make water with harmful chemicals", boiling["limits"])
        _assert_official_sources(self, boiling["sources"])

    def test_filter_then_disinfect_limits_and_no_doses(self) -> None:
        data = treatment()
        method = [m for m in data["methods"] if m["id"] == "filter_then_disinfect"][0]
        limits = method["limits"]
        self.assertIn("Cryptosporidium", limits)
        self.assertIn("Giardia", limits)
        self.assertIn("product label", limits)
        self.assertIn("does not give bleach or iodine doses", limits)
        self.assertIn("does not give bleach or iodine doses", data["note"])
        steps = " ".join(method["steps"]).lower()
        self.assertIn("filter", steps)
        self.assertIn("disinfect", steps)

    def test_storage_warns_against_toxic_chemical_containers(self) -> None:
        data = treatment()
        storage = [m for m in data["methods"] if m["id"] == "storage"][0]
        steps = " ".join(storage["steps"]).lower()
        self.assertIn("do not use containers that previously held toxic chemicals", steps)
        self.assertIn("bleach", steps)
        self.assertIn("pesticides", steps)
        self.assertIn("petroleum", steps)
        _assert_official_sources(self, storage["sources"])

    def test_planning_estimate_is_sourced(self) -> None:
        data = treatment()
        self.assertIn("one gallon", data["planning"].lower())
        ids = {s["id"] for s in data["sources"]}
        self.assertIn("ready-water", ids)


class WaterGuidanceTests(unittest.TestCase):
    def test_guidance_says_no_map_and_warns_floodwater(self) -> None:
        data = guidance()
        self.assertIn("does not locate water", data["summary"])
        self.assertIn("water map", data["summary"])
        self.assertTrue(data["options"])
        self.assertTrue(data["avoid"])
        flood = [w for w in data["warnings"] if w["id"] == "floodwater"][0]
        self.assertEqual(flood["level"], "critical")
        for key in SAFETY_KEYS:
            self.assertTrue(flood[key], key)
        self.assertIn("never safe to walk or drive", flood["why"].lower())
        ids = {s["id"] for s in flood["sources"]}
        self.assertIn("nws-flood", ids)
        _assert_official_sources(self, flood["sources"])
        chem = [w for w in data["warnings"] if w["id"] == "chemical-contamination"][0]
        self.assertIn("does not remove harmful chemicals", chem["why"].lower())
        self.assertIn("does not give bleach or iodine doses", data["note"])

    def test_all_sources_used_are_official(self) -> None:
        for item in guidance()["options"]:
            _assert_official_sources(
                self, field_sources.source_records(item["source_ids"])
            )
        _assert_official_sources(self, WaterFinder(".").sources())


class WaterCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_cli_add_list_plan_treatment_guidance_citations(self) -> None:
        code, out, _ = _run_cli(
            [
                "add-source",
                "Creek",
                "--kind",
                "surface",
                "--tested",
                "untested",
                "--workspace",
                str(self.root),
                "--json",
            ]
        )
        self.assertEqual(code, 0, out)
        added = json.loads(out)
        self.assertEqual(added["name"], "Creek")

        code, out, _ = _run_cli(
            ["list", "--workspace", str(self.root), "--json"]
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["count"], 1)

        code, out, _ = _run_cli(
            ["plan", "--workspace", str(self.root), "--json"]
        )
        self.assertEqual(code, 1, out)
        plan = json.loads(out)
        self.assertEqual(plan["level"], "warning")
        self.assertTrue(plan["alerts"])
        self.assertIn("treatment", plan)
        self.assertIn("guidance", plan)

        code, out, _ = _run_cli(
            ["treatment", "--workspace", str(self.root), "--json"]
        )
        self.assertEqual(code, 0, out)
        self.assertIn("boiling", [m["id"] for m in json.loads(out)["methods"]])

        code, out, _ = _run_cli(
            ["guidance", "--workspace", str(self.root), "--json"]
        )
        self.assertEqual(code, 0, out)
        self.assertIn("does not locate water", json.loads(out)["summary"])

        code, out, _ = _run_cli(
            ["citations", "--workspace", str(self.root), "--json"]
        )
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out))

    def test_cli_plain_text_plan_and_bad_input(self) -> None:
        code, out, _ = _run_cli(
            [
                "add-source",
                "Creek",
                "--kind",
                "surface",
                "--tested",
                "untested",
                "--workspace",
                str(self.root),
            ]
        )
        self.assertEqual(code, 0, out)
        code, out, _ = _run_cli(["plan", "--workspace", str(self.root)])
        self.assertEqual(code, 1, out)
        self.assertIn("Why:", out)
        self.assertIn("Recognize:", out)
        self.assertIn("Safe procedure:", out)
        self.assertIn("Get help:", out)
        self.assertIn("https://", out)

        code, out, _ = _run_cli(
            ["add-source", "Bad", "--kind", "nope", "--workspace", str(self.root)]
        )
        self.assertEqual(code, 2, out)
        self.assertNotIn("Traceback", out)

    def test_module_has_no_network_imports(self) -> None:
        source = (
            Path(__file__).resolve().parents[1] / "offgrid" / "field_water.py"
        ).read_text(encoding="utf-8")
        for needle in (
            "import urllib",
            "import requests",
            "import socket",
            "import http.client",
            "from urllib",
            "from socket",
        ):
            self.assertNotIn(needle, source)


if __name__ == "__main__":
    unittest.main()
