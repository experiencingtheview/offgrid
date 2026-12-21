"""Tests for the convoy camp planner (offgrid.field_camp)."""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from offgrid import field_camp
from offgrid.field_camp import CampError, CampPlanner
from offgrid.field_sources import OFFICIAL_HOSTS


def _assert_safety(case, item) -> None:
    for key in ("why", "recognize", "safe_procedure", "stop_and_get_help"):
        case.assertTrue(str(item.get(key) or "").strip(), f"missing {key} on {item.get('id')}")
    sources = item.get("sources") or []
    case.assertTrue(sources, f"missing sources on {item.get('id')}")
    for row in sources:
        case.assertTrue(row.get("publisher"))
        case.assertTrue(row.get("title"))
        case.assertTrue(row.get("supports"))
        case.assertTrue(_official(row.get("url", "")), row.get("url"))


def _official(url: str) -> bool:
    if not url.startswith("https://"):
        return False
    host = url.split("://", 1)[1].split("/", 1)[0].lower()
    return any(host == allowed or host.endswith("." + allowed) for allowed in OFFICIAL_HOSTS)


class CampResourceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.planner = CampPlanner(self.root)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_create_and_status_validation(self) -> None:
        with self.assertRaises(CampError):
            self.planner.create("   ")
        status = self.planner.create("Desert camp")
        self.assertTrue(status["exists"])
        self.assertEqual(status["name"], "Desert camp")
        self.assertEqual(status["rig_count"], 0)
        planner2 = CampPlanner(self.root)
        self.assertEqual(planner2.create("Renamed camp")["name"], "Renamed camp")
        with self.assertRaises(CampError):
            CampPlanner(self.root / "empty").add_rig("Rig A")

    def test_shared_resources_use_ready_gov_water_estimate(self) -> None:
        self.planner.create("Desert camp")
        self.planner.add_rig(
            "Rig A",
            water_l=30.0,
            power_wh=1000.0,
            fuel_l=20.0,
            people=2,
            days=3,
            power_use_per_day=100.0,
            fuel_use_per_day=2.0,
        )
        plan = self.planner.plan()
        water = plan["resources"]["water"]
        expected_need = 2 * 3 * field_camp.LITERS_PER_GALLON
        self.assertAlmostEqual(water["need"], round(expected_need, 2), places=2)
        self.assertAlmostEqual(water["spare"], round(30.0 - expected_need, 2), places=2)
        self.assertEqual(water["reserve"], 0.0)
        self.assertTrue(water["ok"])
        self.assertEqual(water["shortfall"], 0.0)
        power = plan["resources"]["power"]
        self.assertEqual(power["need"], 300.0)
        self.assertEqual(power["spare"], 700.0)
        fuel = plan["resources"]["fuel"]
        self.assertEqual(fuel["need"], 6.0)
        self.assertEqual(fuel["spare"], 14.0)
        self.assertFalse(plan["layout_warnings"])

    def test_user_water_use_overrides_estimate_and_shortfall_warns(self) -> None:
        self.planner.create("Desert camp")
        self.planner.add_rig(
            "Rig A",
            water_l=10.0,
            days=2,
            water_use_l_per_day=8.0,
        )
        plan = self.planner.plan()
        expected = plan["resources"]["water"]
        self.assertEqual(expected["need"], 16.0)
        self.assertEqual(expected["spare"], -6.0)
        self.assertEqual(expected["shortfall"], 6.0)
        self.assertFalse(expected["ok"])
        warning = [w for w in plan["layout_warnings"] if w["id"] == "resource-water"][0]
        self.assertEqual(warning["level"], "warning")
        _assert_safety(self, warning)
        source_urls = " ".join(row["url"] for row in warning["sources"])
        self.assertIn("ready.gov", source_urls)
        self.assertIn("cdc.gov", source_urls)

    def test_reserve_is_user_set_only(self) -> None:
        self.planner.create("Desert camp")
        self.planner.add_rig("Rig A", water_l=30.0, people=2, days=3)
        default = self.planner.plan()
        self.assertEqual(default["resources"]["reserve_pct"], 0.0)
        self.assertEqual(default["resources"]["water"]["reserve"], 0.0)
        self.planner.set_reserve(50)
        plan = self.planner.plan()
        water = plan["resources"]["water"]
        self.assertEqual(plan["resources"]["reserve_pct"], 50.0)
        self.assertEqual(water["reserve"], 15.0)
        self.assertFalse(water["ok"])
        self.assertGreater(water["shortfall"], 0.0)
        self.assertTrue(any(w["id"] == "resource-water" for w in plan["layout_warnings"]))
        with self.assertRaises(CampError):
            self.planner.set_reserve(101)

class CampLayoutTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.planner = CampPlanner(self.root)
        self.planner.create("Desert camp")
        self.planner.add_rig("Rig A", water_l=100.0, people=1, days=1)
        self.planner.add_rig("Rig B", water_l=100.0, people=1, days=1)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_generator_indoors_is_critical_with_co_sources(self) -> None:
        self.planner.set_spot("Rig A", "generator", outdoors=False, distance_ft=30)
        warnings = self.planner.plan()["layout_warnings"]
        warning = [w for w in warnings if w["id"].startswith("generator-outdoors")][0]
        self.assertEqual(warning["level"], "critical")
        self.assertIn("carbon monoxide", warning["why"].lower())
        _assert_safety(self, warning)
        urls = " ".join(row["url"] for row in warning["sources"])
        self.assertIn("cdc.gov", urls)
        self.assertIn("cpsc.gov", urls)

    def test_generator_too_close_is_critical(self) -> None:
        self.planner.set_spot("Rig A", "generator", outdoors=True, distance_ft=10)
        warnings = self.planner.plan()["layout_warnings"]
        warning = [w for w in warnings if w["id"].startswith("generator-close")][0]
        self.assertEqual(warning["level"], "critical")
        self.assertIn("20 ft", warning["safe_procedure"])
        _assert_safety(self, warning)

    def test_generator_distance_unknown_warns(self) -> None:
        self.planner.set_spot("Rig A", "generator", outdoors=True)
        warnings = self.planner.plan()["layout_warnings"]
        warning = [w for w in warnings if w["id"].startswith("generator-distance")][0]
        self.assertEqual(warning["level"], "warning")
        _assert_safety(self, warning)

    def test_generator_outdoors_at_20_ft_with_separate_sleeping_spot_is_ok(self) -> None:
        self.planner.set_spot("Rig A", "generator", outdoors=True, distance_ft=20)
        self.planner.set_spot("Rig B", "tent")
        warnings = self.planner.plan()["layout_warnings"]
        self.assertFalse(warnings)

    def test_generator_in_quiet_zone_gives_notice(self) -> None:
        self.planner.set_spot("Rig A", "quiet", outdoors=True, distance_ft=25)
        warnings = self.planner.plan()["layout_warnings"]
        notice = [w for w in warnings if w["id"].startswith("quiet-generator")][0]
        self.assertEqual(notice["level"], "notice")
        _assert_safety(self, notice)
        self.assertFalse([w for w in warnings if w["id"].startswith("generator-close")])

    def test_flood_prone_spot_warns_with_nws_sources(self) -> None:
        self.planner.set_spot("Rig B", "tent", flood_prone=True)
        warnings = self.planner.plan()["layout_warnings"]
        warning = [w for w in warnings if w["id"].startswith("flood-")][0]
        self.assertEqual(warning["level"], "warning")
        self.assertIn("arroyo", warning["why"].lower())
        _assert_safety(self, warning)
        urls = " ".join(row["url"] for row in warning["sources"])
        self.assertIn("weather.gov", urls)

    def test_quiet_hours_validate_and_cross_midnight(self) -> None:
        with self.assertRaises(CampError):
            self.planner.set_quiet("25:00", "06:00")
        with self.assertRaises(CampError):
            self.planner.set_quiet("22:00", "22:00")
        quiet = self.planner.set_quiet("22:00", "06:00")
        self.assertEqual(quiet["start"], "22:00")
        self.assertEqual(quiet["end"], "06:00")
        plan = self.planner.plan()
        self.assertTrue(plan["quiet_hours"]["set"])
        self.assertEqual(plan["quiet_hours"]["start"], "22:00")
        self.assertFalse(plan["quiet_hours"]["set"] is False)

    def test_quiet_hours_unset_is_plain(self) -> None:
        plan = self.planner.plan()
        self.assertFalse(plan["quiet_hours"]["set"])
        self.assertIn("No quiet hours set", plan["quiet_hours"]["note"])

    def test_perimeter_flood_warning_and_general_note_have_safety_fields(self) -> None:
        self.planner.add_perimeter("dry wash east", hazard="flood", note="low ground")
        self.planner.add_perimeter("north gate", hazard="general", note="mark with flag")
        plan = self.planner.plan()
        flood = plan["perimeter"][0]
        self.assertEqual(flood["level"], "warning")
        _assert_safety(self, flood)
        urls = " ".join(row["url"] for row in flood["sources"])
        self.assertIn("weather.gov", urls)
        self.assertIn("arroyo", flood["why"].lower())
        general = plan["perimeter"][1]
        self.assertEqual(general["level"], "notice")
        _assert_safety(self, general)

    def test_all_plan_sources_are_official(self) -> None:
        plan = self.planner.plan()
        self.assertTrue(plan["sources"])
        for row in plan["sources"]:
            self.assertTrue(_official(row["url"]), row["url"])
        self.assertTrue(plan["estimates_note"])
        self.assertIn("Ready.gov", plan["estimates_note"])


class CampCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        parser = argparse.ArgumentParser()
        self.subparsers = parser.add_subparsers(dest="command")
        camp = self.subparsers.add_parser("camp")
        field_camp.add_arguments(camp)
        self.parser = parser

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _run(self, argv):
        args = self.parser.parse_args(list(argv))
        out = io.StringIO()
        with redirect_stdout(out):
            code = field_camp.handle_cli(args)
        return code, out.getvalue()

    def test_cli_flow_returns_warning_exit_and_json(self) -> None:
        base = ["--workspace", str(self.root)]
        code, out = self._run(["camp", "create", "Desert camp"] + base)
        self.assertEqual(code, 0, out)
        code, out = self._run(
            [
                "camp",
                "add-rig",
                "Rig A",
                "--water-l",
                "20",
                "--power-wh",
                "500",
                "--fuel-l",
                "10",
                "--people",
                "2",
                "--days",
                "2",
                "--power-use-per-day",
                "100",
                "--fuel-use-per-day",
                "1",
            ]
            + base
        )
        self.assertEqual(code, 0, out)
        code, out = self._run(["camp", "quiet", "--start", "22:00", "--end", "06:00"] + base)
        self.assertEqual(code, 0, out)
        code, out = self._run(
            [
                "camp",
                "set-spot",
                "Rig A",
                "--zone",
                "generator",
                "--outdoors",
                "no",
                "--distance-ft",
                "30",
            ]
            + base
        )
        self.assertEqual(code, 0, out)
        code, out = self._run(["camp", "perimeter-add", "dry wash", "--hazard", "flood"] + base)
        self.assertEqual(code, 0, out)
        code, out = self._run(["camp", "plan", "--json"] + base)
        self.assertEqual(code, 1, out)
        plan = json.loads(out)
        self.assertTrue(plan["layout_warnings"])
        self.assertEqual(plan["quiet_hours"]["start"], "22:00")
        self.assertEqual(plan["perimeter"][0]["hazard"], "flood")
        self.assertIn("carbon monoxide", json.dumps(plan).lower())

    def test_cli_safe_plan_returns_zero_and_plain_text(self) -> None:
        base = ["--workspace", str(self.root)]
        self._run(["camp", "create", "Quiet camp"] + base)
        self._run(
            [
                "camp",
                "add-rig",
                "Rig A",
                "--water-l",
                "100",
                "--people",
                "1",
                "--days",
                "1",
            ]
            + base
        )
        self._run(
            [
                "camp",
                "set-spot",
                "Rig A",
                "--zone",
                "generator",
                "--outdoors",
                "yes",
                "--distance-ft",
                "25",
            ]
            + base
        )
        code, out = self._run(["camp", "plan"] + base)
        self.assertEqual(code, 0, out)
        self.assertIn("Shared supplies:", out)
        self.assertIn("Warnings: none", out)
        code, out = self._run(["camp", "sources", "--json"] + base)
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out))

    def test_cli_missing_camp_returns_plain_error(self) -> None:
        code, out = self._run(["camp", "plan", "--workspace", str(self.root)])
        self.assertEqual(code, 2)
        self.assertIn("Create one first", out)


if __name__ == "__main__":
    unittest.main()
