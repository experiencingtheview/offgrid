"""Round 14: Solar Cooking Planner food-safety minimums."""

import unittest

from offgrid import round14_common
from offgrid import solar_cooking as sc


class SolarCookingTests(unittest.TestCase):
    def test_planning_math_is_explicit_and_conservative(self):
        est = sc.estimate_cook_minutes("poultry", "box", wind="low", load="medium", ambient_f=70)
        self.assertEqual(est["estimated_minutes"], 120.0)
        self.assertEqual(est["estimated_hours"], 2.0)
        self.assertEqual(est["target_f"], 165)
        self.assertEqual(est["target_c"], 73.9)
        heavy = sc.estimate_cook_minutes("beef_pork_fish", "panel", wind="high", load="large", ambient_f=40)
        self.assertEqual(heavy["estimated_minutes"], 302.4)
        self.assertEqual(heavy["target_f"], 145)
        self.assertEqual(heavy["rest_minutes"], 3)
        sun, usable = sc.roughly_usable_sun_hours(6)
        self.assertEqual((sun, usable), (6.0, 3.9))

    def test_thermometer_decides_doneness(self):
        low = sc.assess(food="poultry", cooker="box", sun_hours=6, measured_temp_f=160)
        self.assertEqual(low["verdict"], "NOT_DONE")
        self.assertIn("Do not eat", low["verdict_text"])
        self.assertIn("thermometer", low["next_step"].lower())
        ok = sc.assess(food="poultry", cooker="box", sun_hours=6, measured_temp_f=165)
        self.assertEqual(ok["verdict"], "SAFE_MINIMUM_REACHED")
        self.assertIn("165 F", ok["verdict_text"])
        beef = sc.assess(food="beef_pork_fish", cooker="box", sun_hours=6, measured_temp_f=150)
        self.assertEqual(beef["verdict"], "SAFE_MINIMUM_REACHED")
        self.assertIn("rest 3 minutes", beef["verdict_text"])

    def test_not_enough_sun_and_planner_verdict(self):
        bad = sc.assess(food="poultry", cooker="box", sun_hours=1)
        self.assertEqual(bad["verdict"], "NOT_ENOUGH_SUN_TODAY")
        self.assertFalse(bad["enough_sun"])
        self.assertIn("Do not start a perishable food", bad["verdict_text"])
        plan = sc.assess(food="leftovers", cooker="panel", sun_hours=6, ambient_f=60, wind="medium", load="small")
        self.assertEqual(plan["verdict"], "PLAN_OK_USE_THERMOMETER")
        self.assertTrue(plan["enough_sun"])
        self.assertIn("food thermometer", plan["verdict_text"])
        self.assertEqual(plan["target_f"], 165)
        card = plan["safety"]
        self.assertEqual(card["id"], "solar_cooking")
        self.assertTrue(card["stop_line"].startswith("STOP AND GET HELP"))
        self.assertTrue(any("fsis.usda.gov" in source["url"] for source in plan["sources"]))
        text = "\n".join(sc.format_plan(plan)).lower()
        self.assertIn("danger zone", text)
        self.assertIn("40 f to 140 f", text)

    def test_start_temp_and_cold_holding_notes(self):
        warm = sc.assess(food="leftovers", cooker="box", sun_hours=4, start_temp_f=80)
        self.assertTrue(any("danger zone" in note for note in warm["notes"]))
        not_cold = sc.assess(food="leftovers", cooker="box", sun_hours=4, keep_cold=False)
        self.assertTrue(any("not kept cold" in note.lower() for note in not_cold["notes"]))
        never_part = " ".join(warm["notes"]).lower()
        self.assertIn("never partly cook", never_part)
        notes = " ".join(sc.assess(food="poultry", cooker="box", sun_hours=4)["notes"]).lower()
        self.assertIn("throw it out", notes)
        self.assertIn("more than 2 hours", notes)

    def test_invalid_inputs_raise(self):
        for kwargs in (
            {"food": "cake", "cooker": "box", "sun_hours": 4},
            {"food": "poultry", "cooker": "microwave", "sun_hours": 4},
            {"food": "poultry", "cooker": "box", "sun_hours": -1},
            {"food": "poultry", "cooker": "box", "sun_hours": 4, "wind": "gale"},
            {"food": "poultry", "cooker": "box", "sun_hours": 4, "load": "huge"},
            {"food": "poultry", "cooker": "box", "sun_hours": 4, "ambient_f": 200},
        ):
            with self.assertRaises(round14_common.Round14Error):
                sc.assess(**kwargs)
        with self.assertRaises(round14_common.Round14Error):
            sc.assess(food="poultry", cooker="box", sun_hours=4, measured_temp_f="hot")


if __name__ == "__main__":
    unittest.main()
