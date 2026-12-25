"""Tests for Gray Water Guardian (offgrid.field_graywater)."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from offgrid import field_graywater, field_sources
from offgrid.field_graywater import (
    GrayWaterError,
    GrayWaterGuardian,
    LOCAL_RULES_NOTE,
    PRIVACY_NOTE,
)


class Clock:
    def __init__(self, start: float = 1_800_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        self.now += 60.0
        return self.now


def _run(argv, root: Path):
    parser = argparse.ArgumentParser(prog="offgrid")
    sub = parser.add_subparsers(dest="command")
    command = sub.add_parser("graywater")
    field_graywater.add_arguments(command)
    args = parser.parse_args(["graywater"] + list(argv) + ["--workspace", str(root)])
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = field_graywater.handle_cli(args)
    return code, out.getvalue(), err.getvalue()


class GrayWaterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "ws"
        self.guardian = GrayWaterGuardian(self.root, clock=Clock())

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _assert_complete(self, safety):
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(safety.get(key), key)
        self.assertTrue(safety["sources"])
        for source in safety["sources"]:
            self.assertIn("https://", source["url"])

    def test_blocked_sources_have_refusals_and_complete_safety(self) -> None:
        for kind in ("kitchen_sink", "dishwasher", "toilet", "unknown"):
            with self.subTest(kind=kind):
                row = self.guardian.add_source(f"Bad {kind}", kind, daily_gallons=5)
                self.assertFalse(row["allowed_for_reuse"])
                self.assertIsNotNone(row["refusal"])
                self._assert_complete(row["refusal"])
                if kind == "toilet":
                    self.assertIn("blackwater", row["refusal"]["why"].lower())
                if kind in ("kitchen_sink", "dishwasher"):
                    self.assertIn("kitchen", row["refusal"]["why"].lower())

    def test_allowed_sources_cover_gray_water_kinds(self) -> None:
        for index, kind in enumerate(
            ("shower", "bathtub", "bathroom_sink", "laundry", "dehumidifier")
        ):
            row = self.guardian.add_source(f"Source {index}", kind, daily_gallons=2.5, note="upstairs")
            self.assertTrue(row["allowed_for_reuse"])
            self.assertIsNone(row["refusal"])
        sources = self.guardian.list_sources()
        self.assertEqual(len(sources), 5)
        self.assertEqual(self.guardian.show_source(sources[0]["id"])["name"], "Source 0")
        self.assertEqual(self.guardian.status()["potential_reuse_gallons_per_day"], 12.5)

    def test_subsurface_use_allowed_with_local_check_within_one_day(self) -> None:
        source = self.guardian.add_source("Shower", "shower", daily_gallons=8)
        use = self.guardian.add_use(
            source["id"],
            "subsurface_irrigation",
            days_stored=0.5,
            treatment="none",
            local_checked=True,
        )
        self.assertTrue(use["allowed"])
        self.assertIsNone(use["refusal"])
        self._assert_complete(use["safety"])
        self.assertTrue(any("24 hours" in step for step in use["plan"]))
        self.assertTrue(any("non-edible" in step for step in use["plan"]))

    def test_use_refused_without_local_check(self) -> None:
        source = self.guardian.add_source("Shower", "shower")
        use = self.guardian.add_use(source["id"], "subsurface_irrigation", local_checked=False)
        self.assertFalse(use["allowed"])
        self.assertEqual(use["refusal_reason"], "local_not_checked")
        self._assert_complete(use["refusal"])
        self.assertIn("local health department", use["refusal"]["safe_procedure"].lower())

    def test_use_refused_when_stored_longer_than_24_hours(self) -> None:
        source = self.guardian.add_source("Laundry", "laundry")
        use = self.guardian.add_use(
            source["id"],
            "subsurface_irrigation",
            days_stored=1.5,
            local_checked=True,
        )
        self.assertFalse(use["allowed"])
        self.assertEqual(use["refusal_reason"], "stored_too_long")
        self._assert_complete(use["refusal"])
        self.assertIn("24 hours", use["refusal"]["why"])

    def test_edible_garden_spray_drinking_and_toilet_flush_refused(self) -> None:
        source = self.guardian.add_source("Shower", "shower")
        cases = {
            "edible_garden": "human consumption",
            "above_ground_spray": "inhaled",
            "drinking": "never",
            "toilet_flush": "toilet",
            "unknown": "unknown",
        }
        for use_name, phrase in cases.items():
            with self.subTest(use=use_name):
                use = self.guardian.add_use(
                    source["id"],
                    use_name,
                    treatment="treated",
                    local_checked=True,
                )
                self.assertFalse(use["allowed"])
                self._assert_complete(use["refusal"])
                text = (use["refusal"]["why"] + " " + use["refusal"]["safe_procedure"]).lower()
                self.assertIn(phrase, text)

    def test_ornamental_needs_treatment_but_subsurface_does_not(self) -> None:
        source = self.guardian.add_source("Shower", "shower")
        untreated = self.guardian.add_use(
            source["id"],
            "ornamental_irrigation",
            treatment="none",
            local_checked=True,
        )
        self.assertFalse(untreated["allowed"])
        self.assertEqual(untreated["refusal_reason"], "treatment_for_ornamental")
        filtered = self.guardian.add_use(
            source["id"],
            "ornamental_irrigation",
            treatment="filtered",
            local_checked=True,
        )
        self.assertTrue(filtered["allowed"])

    def test_blocked_source_cannot_be_used_even_for_safe_use(self) -> None:
        source = self.guardian.add_source("Kitchen", "kitchen_sink")
        use = self.guardian.add_use(
            source["id"],
            "subsurface_irrigation",
            local_checked=True,
        )
        self.assertFalse(use["allowed"])
        self.assertEqual(use["refusal_reason"], "blocked_source")
        self._assert_complete(use["refusal"])

    def test_bad_input_refused(self) -> None:
        with self.assertRaises(GrayWaterError):
            self.guardian.add_source("", "shower")
        with self.assertRaises(GrayWaterError):
            self.guardian.add_source("X", "rain")
        with self.assertRaises(GrayWaterError):
            self.guardian.add_source("X", "shower", daily_gallons=-1)
        source = self.guardian.add_source("Shower", "shower")
        with self.assertRaises(GrayWaterError):
            self.guardian.add_use(source["id"], "magic")
        with self.assertRaises(GrayWaterError):
            self.guardian.add_use(source["id"], "subsurface_irrigation", days_stored=-1)
        with self.assertRaises(GrayWaterError):
            self.guardian.add_use(source["id"], "subsurface_irrigation", treatment="boiled")
        with self.assertRaises(GrayWaterError):
            self.guardian.add_use("missing", "subsurface_irrigation")
        with self.assertRaises(GrayWaterError):
            self.guardian.show_source("missing")
        with self.assertRaises(GrayWaterError):
            self.guardian.show_use("missing")

    def test_status_notes_safety_and_sources(self) -> None:
        source = self.guardian.add_source("Shower", "shower", daily_gallons=6)
        self.guardian.add_source("Kitchen", "kitchen_sink", daily_gallons=4)
        self.guardian.add_use(source["id"], "subsurface_irrigation", local_checked=True)
        self.guardian.add_use(source["id"], "drinking", local_checked=True)
        status = self.guardian.status()
        self.assertEqual(status["sources"], 2)
        self.assertEqual(status["blocked_sources"], 1)
        self.assertEqual(status["uses"], 2)
        self.assertEqual(status["refused_uses"], 1)
        self.assertEqual(status["potential_reuse_gallons_per_day"], 6.0)
        self._assert_complete(status["safety"])
        self.assertIn("local health department", status["local_rules_note"].lower())
        self.assertIn("permit", status["local_rules_note"].lower())
        self.assertIn("cloud", status["privacy_note"].lower())
        rules = self.guardian.rules()
        self.assertIn("permit", rules["permit_note"].lower())
        self._assert_complete(rules["safety"])
        self.assertEqual(len(self.guardian.sources()), 4)

    def test_persistence_across_instances(self) -> None:
        source = self.guardian.add_source("Shower", "shower", daily_gallons=7)
        self.guardian.add_use(source["id"], "subsurface_irrigation", local_checked=True)
        fresh = GrayWaterGuardian(self.root)
        self.assertEqual(len(fresh.list_sources()), 1)
        self.assertEqual(len(fresh.list_uses()), 1)
        self.assertEqual(fresh.list_sources()[0]["name"], "Shower")

    def test_cli_json_flow_and_exit_codes(self) -> None:
        code, out, _ = _run(
            ["source-add", "Shower", "--kind", "shower", "--gallons", "5", "--json"], self.root
        )
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        source_id = data["id"]
        self.assertTrue(data["allowed_for_reuse"])

        code, out, _ = _run(
            ["use-add", "--source", source_id, "--use", "edible_garden", "--json"], self.root
        )
        self.assertEqual(code, 1, out)
        data = json.loads(out)
        self.assertFalse(data["ok"])
        self.assertFalse(data["allowed"])

        code, out, _ = _run(
            [
                "use-add",
                "--source",
                source_id,
                "--use",
                "subsurface_irrigation",
                "--local-checked",
                "--json",
            ],
            self.root,
        )
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["allowed"])

        for argv in (
            ["source-list", "--json"],
            ["source-show", source_id, "--json"],
            ["use-list", "--json"],
            ["status", "--json"],
            ["rules", "--json"],
            ["safety", "--json"],
            ["sources", "--json"],
        ):
            with self.subTest(argv=argv):
                code, out, _ = _run(argv, self.root)
                self.assertEqual(code, 0, out)
                self.assertTrue(json.loads(out)["ok"])

        code, out, _ = _run(["source-add", "--json"], self.root)
        self.assertEqual(code, 2, out)
        self.assertFalse(json.loads(out)["ok"])
        code, out, _ = _run(["source-show", "missing", "--json"], self.root)
        self.assertEqual(code, 2, out)

    def test_locals_and_source_hosts(self) -> None:
        self.assertIn("local health department", LOCAL_RULES_NOTE.lower())
        self.assertIn("not a permit", LOCAL_RULES_NOTE.lower())
        self.assertIn("unencrypted", PRIVACY_NOTE.lower())
        for source in self.guardian.sources():
            row = field_sources.SOURCES[source["id"]]
            self.assertEqual(source["url"], row["url"])
            host = row["url"].split("/")[2].lower()
            self.assertTrue(
                any(host == allowed or host.endswith("." + allowed) for allowed in field_sources.OFFICIAL_HOSTS),
                host,
            )

    def test_no_network_imports(self) -> None:
        root = Path(__file__).resolve().parent.parent
        text = (root / "offgrid" / "field_graywater.py").read_text(encoding="utf-8")
        for needle in (
            "import urllib",
            "import requests",
            "import socket",
            "import http.client",
            "from urllib",
            "from http",
        ):
            self.assertNotIn(needle, text)


if __name__ == "__main__":
    unittest.main()
