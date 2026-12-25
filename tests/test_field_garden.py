"""Tests for the Garden That Feeds You field tool."""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

from offgrid import field_garden
from offgrid.field_garden import (
    LIMITS,
    PRIVACY_NOTE,
    GardenError,
    GardenPlanner,
    GardenRefused,
)


class FakeClock:
    def __init__(self, iso: str = "2026-07-01T12:00:00+00:00") -> None:
        self.value = datetime.fromisoformat(iso).timestamp()

    def __call__(self) -> float:
        return self.value


def _safety_complete(test: unittest.TestCase, block: dict) -> None:
    for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
        test.assertTrue(block.get(key), key)
    test.assertTrue(block["sources"])
    for source in block["sources"]:
        test.assertTrue(source["url"].startswith("https://"))


class GardenTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.planner = GardenPlanner(self.root, clock=FakeClock())

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_planting_add_list_show_and_validation(self) -> None:
        result = self.planner.add_planting(
            "Tomato", "2026-05-01", 60, window_days=10, variety="Slicer", bed="Bed 1"
        )
        planting = result["planting"]
        self.assertEqual(planting["name"], "Tomato")
        self.assertEqual(planting["days_to_maturity"], 60)
        self.assertEqual(len(self.planner.list_plantings()), 1)
        self.assertEqual(self.planner.show_planting(planting["id"])["variety"], "Slicer")
        self.assertEqual(self.planner.show_planting("tomato")["id"], planting["id"])
        with self.assertRaises(GardenError):
            self.planner.add_planting("", "2026-05-01", 60)
        with self.assertRaises(GardenError):
            self.planner.add_planting("Bean", "05/01/2026", 60)
        with self.assertRaises(GardenError):
            self.planner.add_planting("Bean", "2026-05-01", 0)
        with self.assertRaises(GardenError):
            self.planner.add_planting("Bean", "2026-05-01", 60, window_days=61)

    def test_forecast_due_soon_overdue_math(self) -> None:
        due = self.planner.add_planting("Lettuce", "2026-05-20", 40, window_days=7)["planting"]
        soon = self.planner.add_planting("Squash", "2026-05-01", 70, window_days=5)["planting"]
        late = self.planner.add_planting("Corn", "2026-05-01", 50, window_days=5)["planting"]
        later = self.planner.add_planting("Pumpkin", "2026-06-25", 100, window_days=10)["planting"]
        result = self.planner.forecast(as_of="2026-07-01", days_ahead=30)
        by_name = {row["name"]: row for row in result["upcoming"]}
        self.assertEqual(by_name["Lettuce"]["status"], "due_now")
        self.assertEqual(by_name["Squash"]["status"], "soon")
        self.assertEqual(by_name["Squash"]["days_until"], 9)
        self.assertNotIn("Corn", by_name)
        self.assertNotIn("Pumpkin", by_name)
        self.assertEqual(result["overdue"][0]["name"], "Corn")
        self.assertEqual(result["overdue"][0]["status"], "overdue")
        self.assertEqual(result["total_plantings"], 4)
        self.assertEqual(due["days_to_maturity"], 40)
        self.assertEqual(soon["days_to_maturity"], 70)
        self.assertEqual(late["days_to_maturity"], 50)
        self.assertEqual(later["days_to_maturity"], 100)
        _safety_complete(self, result["safety"])

    def test_forecast_excludes_later_and_works_with_clock_today(self) -> None:
        self.planner.add_planting("Pumpkin", "2026-06-25", 100, window_days=10)
        result = self.planner.forecast()
        self.assertEqual(result["as_of"], "2026-07-01")
        self.assertEqual(result["upcoming"], [])
        self.assertEqual(result["overdue"], [])

    def test_harvested_planting_is_not_reported_overdue(self) -> None:
        planting = self.planner.add_planting("Tomato", "2026-05-01", 60)["planting"]
        self.planner.log_harvest(planting["id"], 2.0, unit="lb", date="2026-07-02")
        result = self.planner.forecast(as_of="2026-12-01")
        self.assertEqual(result["overdue"], [])
        self.assertEqual([row["name"] for row in result["harvested"]], ["Tomato"])
        self.assertEqual(result["harvested"][0]["status"], "harvested")

    def test_planting_cap_refuses_instead_of_dropping_oldest(self) -> None:
        for index in range(field_garden.MAX_PLANTINGS):
            self.planner.add_planting(f"Crop {index:03d}", "2026-05-01", 60)
        with self.assertRaises(GardenError):
            self.planner.add_planting("One too many", "2026-05-01", 60)
        rows = self.planner.list_plantings()
        self.assertEqual(len(rows), field_garden.MAX_PLANTINGS)
        self.assertEqual(rows[0]["name"], "Crop 000")
        self.assertEqual(rows[-1]["name"], f"Crop {field_garden.MAX_PLANTINGS - 1:03d}")

    def test_harvest_log_and_summary_no_prices(self) -> None:
        planting = self.planner.add_planting("Tomato", "2026-05-01", 60)["planting"]
        self.planner.log_harvest(planting["id"], 2.5, unit="lb", date="2026-07-02", note="first pick")
        self.planner.log_harvest("Tomato", 1.5, unit="lb", date="2026-07-03")
        self.planner.log_harvest(planting["id"], 3, unit="count")
        self.assertEqual(len(self.planner.list_harvests()), 3)
        summary = self.planner.harvest_summary()
        self.assertEqual(summary["harvest_count"], 3)
        self.assertEqual(summary["by_unit"]["lb"], 4.0)
        self.assertEqual(summary["by_unit"]["count"], 3.0)
        self.assertIn("no prices", summary["note"].lower())
        self.assertNotIn("price", json.dumps(summary["by_planting"]).lower())
        with self.assertRaises(GardenError):
            self.planner.log_harvest(planting["id"], 0)
        with self.assertRaises(GardenError):
            self.planner.log_harvest("missing", 1)

    def test_low_acid_pressure_can_allowed_with_warnings(self) -> None:
        result = self.planner.plan_preservation(
            "Green beans", "can", acidity="low", tested_recipe=True, equipment="pressure_canner"
        )
        plan = result["plan"]
        self.assertTrue(plan["allowed"])
        self.assertIsNone(plan["refusal"])
        self.assertTrue(plan["warnings"])
        _safety_complete(self, plan["warnings"][0])
        joined = " ".join(plan["steps"]).lower()
        self.assertIn("10 minutes", joined)
        self.assertIn("1,000", joined)
        self.assertIn("pressure canner", joined)
        self.assertIn("botulism", plan["warnings"][0]["why"].lower())
        self.assertIn("never taste", plan["warnings"][0]["stop_and_get_help"].lower())

    def test_low_acid_unsafe_equipment_refused(self) -> None:
        for equipment in ("boiling_water_canner", "water_bath", "electric_multicooker"):
            with self.subTest(equipment=equipment):
                before = len(self.planner.list_plans())
                with self.assertRaises(GardenRefused) as ctx:
                    self.planner.plan_preservation(
                        "Green beans", "can", acidity="low", tested_recipe=True, equipment=equipment
                    )
                refused = ctx.exception
                _safety_complete(self, refused.block)
                self.assertIn("botulism", refused.block["why"].lower())
                self.assertIn("pressure", refused.block["safe_procedure"].lower())
                stored = self.planner.show_plan(refused.plan["id"])
                self.assertFalse(stored["allowed"])
                self.assertEqual(len(self.planner.list_plans()), before + 1)

    def test_low_acid_untested_or_missing_pressure_refused(self) -> None:
        with self.assertRaises(GardenRefused) as ctx:
            self.planner.plan_preservation(
                "Corn", "can", acidity="low", tested_recipe=False, equipment="pressure_canner"
            )
        _safety_complete(self, ctx.exception.block)
        self.assertIn("tested", ctx.exception.block["why"].lower())
        with self.assertRaises(GardenRefused) as ctx:
            self.planner.plan_preservation(
                "Corn", "can", acidity="low", tested_recipe=True, equipment=""
            )
        _safety_complete(self, ctx.exception.block)
        self.assertIn("pressure", ctx.exception.block["safe_procedure"].lower())

    def test_unknown_acidity_refused(self) -> None:
        with self.assertRaises(GardenRefused) as ctx:
            self.planner.plan_preservation(
                "Mystery relish", "can", acidity="unknown", tested_recipe=True, equipment="pressure_canner"
            )
        _safety_complete(self, ctx.exception.block)
        self.assertIn("acidity", ctx.exception.block["why"].lower())

    def test_high_acid_water_bath_allowed_and_multicooker_refused(self) -> None:
        plan = self.planner.plan_preservation(
            "Peaches", "can", acidity="high", tested_recipe=True, equipment="water_bath"
        )["plan"]
        self.assertTrue(plan["allowed"])
        _safety_complete(self, plan["warnings"][0])
        with self.assertRaises(GardenRefused) as ctx:
            self.planner.plan_preservation(
                "Peaches", "can", acidity="high", tested_recipe=True, equipment="electric_multicooker"
            )
        _safety_complete(self, ctx.exception.block)
        self.assertIn("multi-cooker", ctx.exception.block["why"].lower())
        with self.assertRaises(GardenRefused) as ctx:
            self.planner.plan_preservation(
                "Peaches", "can", acidity="high", tested_recipe=False, equipment="water_bath"
            )
        _safety_complete(self, ctx.exception.block)

    def test_freeze_allowed_with_food_safety_warnings(self) -> None:
        plan = self.planner.plan_preservation("Berries", "freeze", tested_recipe=False)["plan"]
        self.assertTrue(plan["allowed"])
        warning = plan["warnings"][0]
        _safety_complete(self, warning)
        joined = (warning["why"] + warning["safe_procedure"]).lower()
        self.assertIn("0 f", joined)
        self.assertIn("40 f", joined)
        self.assertIn("2 hours", joined)
        self.assertIn("48 hours", joined)

    def test_dry_root_cellar_and_ferment_need_tested_recipe(self) -> None:
        for method in ("dry", "root_cellar", "ferment"):
            with self.subTest(method=method):
                with self.assertRaises(GardenRefused) as ctx:
                    self.planner.plan_preservation("Carrots", method, tested_recipe=False)
                _safety_complete(self, ctx.exception.block)
                plan = self.planner.plan_preservation("Carrots", method, tested_recipe=True)["plan"]
                self.assertTrue(plan["allowed"])
                self.assertTrue(plan["steps"])
                _safety_complete(self, plan["warnings"][0])

    def test_unknown_method_refused_and_bad_input(self) -> None:
        with self.assertRaises(GardenRefused) as ctx:
            self.planner.plan_preservation("Berries", "other")
        _safety_complete(self, ctx.exception.block)
        self.assertIn("unsupported", ctx.exception.block["hazard"].lower())
        with self.assertRaises(GardenError):
            self.planner.plan_preservation("Berries", "smoke")
        with self.assertRaises(GardenError):
            self.planner.plan_preservation("", "freeze")
        with self.assertRaises(GardenError):
            self.planner.plan_preservation("Berries", "can", acidity="medium")

    def test_safety_sources_and_limits(self) -> None:
        block = self.planner.safety()
        _safety_complete(self, block)
        self.assertIn("never taste", block["stop_and_get_help"].lower())
        self.assertIn("emergency services", block["stop_and_get_help"].lower())
        self.assertIn("10 minutes", block["safe_procedure"])
        self.assertIn("1,000", block["safe_procedure"])
        self.assertIn("40 F", block["safe_procedure"])
        self.assertIn("no soil", LIMITS.lower())
        self.assertIn("local", PRIVACY_NOTE.lower())
        rows = self.planner.sources()
        self.assertTrue(rows)
        for row in rows:
            self.assertTrue(row["url"].startswith("https://"))
        self.assertTrue(any(row["id"] == "cdc-botulism-home-canning" for row in rows))

    def test_persistence_across_instances(self) -> None:
        self.planner.add_planting("Tomato", "2026-05-01", 60)
        self.planner.plan_preservation("Peaches", "freeze")
        other = GardenPlanner(self.root, clock=FakeClock())
        self.assertEqual(len(other.list_plantings()), 1)
        self.assertEqual(len(other.list_plans()), 1)
        self.assertEqual(other.status()["privacy_note"], PRIVACY_NOTE)

    def test_equipment_negation_and_extra_canners(self) -> None:
        with self.assertRaises(GardenRefused):
            self.planner.plan_preservation(
                "Green beans", "can", acidity="low", tested_recipe=True,
                equipment="no pressure canner",
            )
        allowed = self.planner.plan_preservation(
            "Green beans", "can", acidity="low", tested_recipe=True,
            equipment="pressure canner and water bath canner",
        )["plan"]
        self.assertTrue(allowed["allowed"])
        allowed_again = self.planner.plan_preservation(
            "Peaches", "can", acidity="high", tested_recipe=True,
            equipment="no electric multicooker, water bath canner",
        )["plan"]
        self.assertTrue(allowed_again["allowed"])

    def test_no_network_imports(self) -> None:
        text = Path(__file__).resolve().parent.parent.joinpath("offgrid", "field_garden.py").read_text(encoding="utf-8")
        for needle in ("import urllib", "import requests", "import socket", "import http.client", "from urllib", "from http"):
            self.assertNotIn(needle, text)


class GardenCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _run(self, argv):
        parser = argparse.ArgumentParser(prog="offgrid garden", add_help=False)
        field_garden.add_arguments(parser)
        args = parser.parse_args([*argv[1:], "--workspace", str(self.root)])
        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = field_garden.handle_cli(args)
        return code, out.getvalue(), err.getvalue()

    def test_cli_json_planting_forecast_and_preservation(self) -> None:
        code, out, _ = self._run(
            ["garden", "add-planting", "Tomato", "--planted", "2026-05-01", "--days", "60", "--window-days", "5", "--json"]
        )
        self.assertEqual(code, 0, out)
        planting_id = json.loads(out)["planting"]["id"]
        code, out, _ = self._run(["garden", "forecast", "--as-of", "2026-07-01", "--json"])
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertTrue(data["upcoming"])
        self.assertEqual(data["upcoming"][0]["planting_id"], planting_id)
        code, out, _ = self._run(
            [
                "garden",
                "preserve-plan",
                "--produce",
                "Green beans",
                "--method",
                "can",
                "--acidity",
                "low",
                "--equipment",
                "boiling_water_canner",
                "--tested-recipe",
                "--json",
            ]
        )
        self.assertEqual(code, 1, out)
        refused = json.loads(out)
        self.assertFalse(refused["allowed"])
        _safety_complete(self, refused["refusal"])
        code, out, _ = self._run(
            [
                "garden",
                "preserve-plan",
                "--produce",
                "Green beans",
                "--method",
                "can",
                "--acidity",
                "low",
                "--equipment",
                "pressure_canner",
                "--tested-recipe",
                "--json",
            ]
        )
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["plan"]["allowed"])
        code, out, _ = self._run(["garden", "harvest-add", "--planting", planting_id, "--quantity", "4", "--unit", "lb", "--json"])
        self.assertEqual(code, 0, out)
        code, out, _ = self._run(["garden", "harvest-summary", "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["by_unit"]["lb"], 4.0)
        code, out, _ = self._run(["garden", "status", "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["plantings"], 1)
        code, out, _ = self._run(["garden", "sources", "--json"])
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["sources"])
        code, out, _ = self._run(["garden", "preserve-plan", "--produce", "X", "--method", "can", "--acidity", "bogus", "--json"])
        self.assertEqual(code, 2, out)


if __name__ == "__main__":
    unittest.main()
