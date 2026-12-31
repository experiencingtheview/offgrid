"""Regression tests for round sixteen review fixes."""

import contextlib
import io
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from offgrid import cli, family_plan, pantry_rotation, wood_heat

NOW = datetime(2026, 12, 23, 12, 0, 0)


class Round16CliMixedArgumentTests(unittest.TestCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue() + err.getvalue()

    def test_flags_can_replace_only_the_first_ordered_positional(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = str(Path(temp).resolve())
            code, out = self.run_cli("shutoff-map", "record", "--system", "water", "Basement", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("shutoff-map", "label", "--name", "Kitchen outlets", "Breaker 4", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("shutoff-map", "status", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            report = json.loads(out)
            self.assertEqual(report["locations"][0]["system"], "water")
            self.assertEqual(report["locations"][0]["location"], "Basement")
            self.assertEqual(report["labels"][0]["name"], "Kitchen outlets")
            self.assertEqual(report["labels"][0]["location"], "Breaker 4")

            code, out = self.run_cli("family-plan", "start", "Home", "--consent", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("family-plan", "member", "--name", "Sam", "555-0101", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("family-plan", "contact", "--name", "Pat", "555-0199", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("family-plan", "show", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            plan = json.loads(out)
            self.assertEqual(plan["members"][0]["name"], "Sam")
            self.assertEqual(plan["members"][0]["contact"], "555-0101")
            self.assertEqual(plan["out_of_area"], {"name": "Pat", "contact": "555-0199"})

            code, out = self.run_cli(
                "wood-heat", "sweep", "--date", "2026-12-20", "Ridge Chimney Co", "--workspace", ws
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("wood-heat", "status", "--json", "--as-of", "2026-12-23", "--workspace", ws)
            self.assertEqual(code, 0, out)
            sweep = json.loads(out)["sweep"]
            self.assertEqual(sweep["last_swept_on"], "2026-12-20")
            self.assertEqual(sweep["swept_by"], "Ridge Chimney Co")

    def test_flags_can_supply_the_second_ordered_positional(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = str(Path(temp).resolve())
            code, out = self.run_cli(
                "shutoff-map", "record", "water", "--location", "Basement", "--workspace", ws
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("shutoff-map", "status", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            location = json.loads(out)["locations"][0]
            self.assertEqual(location["system"], "water")
            self.assertEqual(location["location"], "Basement")

            code, out = self.run_cli(
                "wood-heat", "sweep", "2026-12-20", "--by", "Ridge Chimney Co", "--workspace", ws
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli(
                "wood-heat", "status", "--json", "--as-of", "2026-12-23", "--workspace", ws
            )
            self.assertEqual(code, 0, out)
            sweep = json.loads(out)["sweep"]
            self.assertEqual(sweep["last_swept_on"], "2026-12-20")
            self.assertEqual(sweep["swept_by"], "Ridge Chimney Co")

    def test_double_dash_keeps_dash_leading_and_literal_positionals(self):
        parser = cli.build_parser()
        parsed = parser.parse_args(
            ["shutoff-map", "record", "--system", "water", "--", "-Basement"]
        )
        self.assertEqual(parsed.action, "record")
        self.assertEqual(parsed.system, "water")
        self.assertEqual(parsed.args, ["-Basement"])

        parsed = parser.parse_args(
            ["shutoff-map", "record", "--system", "water", "--", "--", "-x"]
        )
        self.assertEqual(parsed.args, ["--", "-x"])

        parsed = parser.parse_args(["shutoff-map", "record", "--", "--"])
        self.assertEqual(parsed.action, "record")
        self.assertEqual(parsed.args, ["--"])

        parsed = parser.parse_args(["shutoff-map", "record", "--json", "--"])
        self.assertTrue(parsed.json)
        self.assertEqual(parsed.args, [])

        parsed = parser.parse_args(["run", "--json", "--", "-x"])
        self.assertEqual(parsed.task, ["-x"])
        self.assertTrue(parsed.json)

    def test_double_dash_still_rejects_unrecognized_or_missing_option_values(self):
        parser = cli.build_parser()
        for argv in (
            ["shutoff-map", "record", "--bogus", "--", "Basement"],
            ["shutoff-map", "record", "--notes", "--", "Basement"],
        ):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    parser.parse_args(argv)
            self.assertEqual(caught.exception.code, 2)

    def test_compat_parser_path_keeps_double_dash_values(self):
        parser = cli.build_parser()
        with patch.object(cli, "_STOCK_ARGPARSE_ACCEPTS_MIXED", False):
            parsed = parser.parse_args(
                ["shutoff-map", "record", "--system", "water", "--", "--", "-x"]
            )
            self.assertEqual(parsed.system, "water")
            self.assertEqual(parsed.args, ["--", "-x"])

            parsed = parser.parse_args(["shutoff-map", "record", "--json", "--"])
            self.assertTrue(parsed.json)
            self.assertEqual(parsed.args, [])

            parsed = parser.parse_args(["run", "--json", "--", "-x"])
            self.assertEqual(parsed.task, ["-x"])

            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    parser.parse_args(
                        ["shutoff-map", "record", "--bogus", "--", "Basement"]
                    )


class FamilyPlanMalformedMemberTests(unittest.TestCase):
    def _state_file(self, ws):
        return ws / ".offgrid" / "round16" / "family_plan.json"

    def _append_bad_member(self, ws):
        path = self._state_file(ws)
        state = json.loads(path.read_text(encoding="utf-8"))
        state["members"].append("not-a-member-record")
        path.write_text(json.dumps(state), encoding="utf-8")
        return path

    def _finish_plan(self, ws, members):
        family_plan.start(ws, "Hillside household", consent=True, now=NOW)
        for name, contact in members:
            family_plan.add_member(ws, name, contact, now=NOW)
        family_plan.set_out_of_area(ws, "Pat", "555-0199", now=NOW)
        family_plan.set_meeting_places(
            ws, near_home="Oak Street library", outside_neighborhood="County fairgrounds", now=NOW
        )
        family_plan.set_checkin(ws, "Text Pat after school or work.", now=NOW)

    def test_malformed_member_is_not_counted_and_never_crashes_plan_output(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            self._finish_plan(ws, [("Sam", "555-0101")])
            path = self._append_bad_member(ws)
            before = path.read_text(encoding="utf-8")
            report = family_plan.status(ws, now=NOW)
            self.assertEqual(report["readiness"], "not_ready")
            self.assertEqual(report["member_count"], 1)
            self.assertTrue(any("two household members" in step for step in report["missing_steps"]))
            plan = family_plan.current(ws)
            shown = "\n".join(family_plan.format_plan(plan))
            self.assertIn("Sam", shown)
            self.assertNotIn("not-a-member-record", shown)
            with self.assertRaises(family_plan.FamilyPlanError):
                family_plan.build_card(ws, now=NOW)
            self.assertEqual(path.read_text(encoding="utf-8"), before)

        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            self._finish_plan(ws, [("Sam", "555-0101"), ("Alex", "555-0102")])
            path = self._append_bad_member(ws)
            report = family_plan.status(ws, now=NOW)
            self.assertEqual(report["readiness"], "ready")
            self.assertEqual(report["member_count"], 2)
            plan = family_plan.current(ws)
            shown = "\n".join(family_plan.format_plan(plan))
            self.assertIn("Sam", shown)
            self.assertIn("Alex", shown)
            card = family_plan.build_card(ws, now=NOW)
            self.assertIn("Sam", card["markdown"])
            self.assertIn("Alex", card["markdown"])
            self.assertTrue(path.is_file())


class WoodHeatStoredMoistureTests(unittest.TestCase):
    def test_out_of_range_or_non_finite_stored_moisture_is_not_ready(self):
        for bad_value in (-5, 0, 101, "nan", "inf", True):
            with self.subTest(bad_value=bad_value), tempfile.TemporaryDirectory() as temp:
                ws = Path(temp)
                wood_heat.setup(
                    ws,
                    appliance="wood_stove",
                    chimney="masonry",
                    clearances_confirmed=True,
                    co_alarm=True,
                    smoke_alarm=True,
                    now=NOW,
                )
                wood_heat.sweep(ws, "2026-12-20", "Ridge Chimney Co", now=NOW)
                wood_heat.wood(ws, moisture=16, seasoned_months=9, measured_on="2026-12-20", now=NOW)
                path = ws / ".offgrid" / "round16" / "wood_heat.json"
                state = json.loads(path.read_text(encoding="utf-8"))
                state["wood"]["moisture_pct"] = bad_value
                path.write_text(json.dumps(state), encoding="utf-8")
                before = path.read_text(encoding="utf-8")
                report = wood_heat.status(ws, now=NOW)
                self.assertEqual(report["verdict"], "NOT_READY")
                self.assertTrue(any("moisture is not valid" in item for item in report["stop_reasons"]))
                rendered = "\n".join(wood_heat.format_status(report))
                self.assertIn("invalid recorded value", rendered)
                self.assertEqual(path.read_text(encoding="utf-8"), before)


class PantryRotationMalformedQuantityTests(unittest.TestCase):
    def test_bad_stored_quantity_or_target_is_reported_without_crashing(self):
        for field in ("quantity", "target"):
            with self.subTest(field=field), tempfile.TemporaryDirectory() as temp:
                ws = Path(temp)
                pantry_rotation.set_household(ws, 1, now=NOW)
                pantry_rotation.add_item(
                    ws, "Stored water", category="water", quantity=14, unit="gallons", best_by="2028-06-01", now=NOW
                )
                food = pantry_rotation.add_item(
                    ws,
                    "Canned beans",
                    category="canned",
                    quantity=12,
                    unit="cans",
                    best_by="2028-06-01",
                    target=12,
                    now=NOW,
                )
                self.assertEqual(pantry_rotation.status(ws, now=NOW)["verdict"], "READY")
                path = ws / ".offgrid" / "round16" / "pantry_rotation.json"
                state = json.loads(path.read_text(encoding="utf-8"))
                state["items"][1][field] = "bad"
                path.write_text(json.dumps(state), encoding="utf-8")
                report = pantry_rotation.status(ws, now=NOW)
                self.assertEqual(report["verdict"], "NOT_READY")
                self.assertEqual(len(report["invalid_items"]), 1)
                self.assertEqual(report["invalid_items"][0]["id"], food["item"]["id"])
                self.assertEqual(report["invalid_items"][0]["field"], field)
                self.assertTrue(any(field in item and "not valid" in item for item in report["stop_reasons"]))
                lines = "\n".join(pantry_rotation.format_status(report))
                self.assertIn("Stop and fix:", lines)
                saved = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(len(saved["items"]), 2)
                self.assertEqual(saved["items"][1][field], "bad")


if __name__ == "__main__":
    unittest.main()
