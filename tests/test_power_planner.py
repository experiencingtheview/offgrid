"""Power budget planner shows assumptions, uses labels for defaults, and is conservative."""

import unittest

from offgrid import power_planner as pp


class LoadParseTests(unittest.TestCase):
    def test_parse_load_defaults_to_normal_priority(self):
        load = pp.parse_load("fridge:60:8")
        self.assertEqual(load["name"], "fridge")
        self.assertEqual(load["watts"], 60.0)
        self.assertEqual(load["hours"], 8.0)
        self.assertEqual(load["priority"], 2)
        self.assertEqual(load["wh_day"], 480.0)

    def test_parse_load_rejects_bad_values(self):
        for bad in ("", "fridge", "fridge:x:8", "fridge:60:-1", "fridge:60:24.5", "fridge:60:8:9"):
            with self.assertRaises(pp.PowerPlanError):
                pp.parse_load(bad)


class PlanTests(unittest.TestCase):
    def test_defaults_are_labelled_as_defaults_not_specs(self):
        plan = pp.plan_power(
            panels_w=200,
            panel_count=2,
            loads=[pp.parse_load("fridge:60:8")],
        )
        text = "\n".join(plan["assumptions"])
        self.assertIn("labelled default", text)
        self.assertEqual(plan["sun_hours"], pp.DEFAULT_SUN_HOURS)
        self.assertEqual(plan["system_loss_pct"], pp.DEFAULT_SYSTEM_LOSS_PCT)
        self.assertEqual(plan["dod_pct"], pp.DEFAULT_DOD_PCT)
        self.assertNotIn("battery runtime:", "")
        # No battery entered: no invented runtime.
        self.assertIsNone(plan["runtime_battery_only_hours"])
        self.assertIn("not estimated", plan["runtime_plain"])

    def test_user_entries_drive_math(self):
        plan = pp.plan_power(
            panels_w=200,
            panel_count=1,
            sun_hours=4,
            battery_wh=1000,
            dod_pct=50,
            system_loss_pct=10,
            loads=[pp.parse_load("fridge:60:8")],
        )
        # 200 W * 4 h * 0.9 = 720 Wh generated; loads = 480 Wh.
        self.assertAlmostEqual(plan["generation_wh_day"], 720.0)
        self.assertAlmostEqual(plan["load_wh_day"], 480.0)
        self.assertAlmostEqual(plan["daily_balance_wh"], 240.0)
        self.assertAlmostEqual(plan["usable_battery_wh"], 500.0)
        self.assertIsNotNone(plan["runtime_battery_only_hours"])
        self.assertTrue(all("entered by you" in a for a in plan["assumptions"] if "Sun" in a or "System" in a or "depth" in a))

    def test_ah_and_volts_become_watt_hours(self):
        plan = pp.plan_power(
            battery_ah=100,
            battery_v=12,
            loads=[pp.parse_load("lights:10:4")],
        )
        self.assertEqual(plan["battery_wh"], 1200.0)
        self.assertAlmostEqual(plan["usable_battery_wh"], 600.0)

    def test_shortfall_sheds_lowest_priority_biggest_first_and_never_essential(self):
        plan = pp.plan_power(
            panels_w=0,
            loads=[
                pp.parse_load("medical:20:24:1"),
                pp.parse_load("fridge:60:8:2"),
                pp.parse_load("lights:10:4:3"),
                pp.parse_load("tv:100:5:3"),
            ],
        )
        self.assertLess(plan["daily_balance_wh"], 0)
        self.assertEqual(plan["shed_needed"][0], "tv")
        self.assertIn("lights", plan["shed_needed"])
        self.assertNotIn("medical", plan["shed_needed"])
        self.assertEqual(plan["kept_essential"], ["medical"])
        self.assertTrue(any("medical" in warning for warning in plan["warnings"]))

    def test_surplus_needs_no_shedding(self):
        plan = pp.plan_power(
            panels_w=400,
            sun_hours=5,
            loads=[pp.parse_load("lights:10:4:3")],
        )
        self.assertEqual(plan["shed_needed"], [])
        self.assertEqual(plan["shortfall_wh_day"], 0.0)

    def test_requires_at_least_one_load_and_valid_numbers(self):
        with self.assertRaises(pp.PowerPlanError):
            pp.plan_power(panels_w=100, loads=[])
        with self.assertRaises(pp.PowerPlanError):
            pp.plan_power(panels_w=-5, loads=[pp.parse_load("lights:10:4")])
        with self.assertRaises(pp.PowerPlanError):
            pp.plan_power(panels_w=100, panel_count=0, loads=[pp.parse_load("lights:10:4")])
        with self.assertRaises(pp.PowerPlanError):
            pp.plan_power(panels_w=100, dod_pct=0, loads=[pp.parse_load("lights:10:4")])

    def test_plain_output_includes_assumptions_shed_order_and_safety(self):
        plan = pp.plan_power(
            panels_w=100,
            loads=[pp.parse_load("fridge:60:8:2"), pp.parse_load("lights:10:4:3")],
        )
        text = "\n".join(pp.format_plan(plan))
        self.assertIn("Assumptions:", text)
        self.assertIn("What to shed first:", text)
        self.assertIn("Safety:", text)
        self.assertIn("labelled default", text)
        self.assertIn("stop", text.lower())


if __name__ == "__main__":
    unittest.main()
