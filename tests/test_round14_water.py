"""Round 14: Water Rights & Rules Explainer checking current law."""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from offgrid import water_rules as wr


NOW = datetime(2026, 12, 21)


class WaterRulesTests(unittest.TestCase):
    def test_all_topics_explain_questions_and_checking_current_law(self):
        rows = wr.topics()
        self.assertEqual(len(rows), 5)
        self.assertEqual({row["id"] for row in rows}, {"rainwater_harvesting", "well_and_groundwater", "surface_water", "greywater", "storage_tanks"})
        for row in rows:
            report = wr.explain(row["id"])
            self.assertTrue(report["not_legal_advice"])
            self.assertIn("not legal advice", report["disclaimer"].lower())
            self.assertTrue(report["plain"])
            self.assertTrue(report["what_varies"])
            self.assertGreaterEqual(len(report["questions_to_ask"]), 3)
            self.assertTrue(report["do_not_assume"])
            steps = " ".join(report["check_current_law_steps"]).lower()
            self.assertIn("current", steps)
            self.assertIn("date you checked", steps)
            card = report["safety"]
            self.assertEqual(card["id"], "water_rules")
            self.assertTrue(card["stop_line"].startswith("STOP AND GET HELP"))
            text = "\n".join(wr.format_explain(report))
            self.assertIn("How to check current law:", text)
            self.assertIn("STOP AND GET HELP", text)
        with self.assertRaises(ValueError):
            wr.explain("ocean")

    def test_plan_and_record_check_require_confirmation_and_official_https(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            args = dict(source="County water desk", url="https://example.gov/water", checked_on="2026-12-01", notes="Checked current rules by phone and page", now=NOW)
            with self.assertRaises(ValueError):
                wr.record_check(ws, confirmed_current=True, **args)
            with self.assertRaises(ValueError):
                wr.plan(ws, "", "rainwater_harvesting")
            with self.assertRaises(ValueError):
                wr.plan(ws, "Example County", "ocean")
            planned = wr.plan(ws, "Example County", "rainwater_harvesting", use="Garden and toilet")
            self.assertIn("now check the current official rules", planned["message"].lower())
            with self.assertRaises(ValueError):
                wr.record_check(ws, **args)
            for change in (
                {"url": "http://example.gov/water"},
                {"url": "https://example.gov/a b"},
                {"checked_on": "2026-12-22"},
                {"notes": "  "},
                {"source": ""},
                {"topic": "ocean"},
            ):
                kwargs = dict(args, confirmed_current=True, **change)
                with self.assertRaises(ValueError):
                    wr.record_check(ws, **kwargs)
            saved = wr.record_check(ws, confirmed_current=True, topic="rainwater_harvesting", **args)
            self.assertEqual(saved["check"]["topic"], "rainwater_harvesting")
            self.assertTrue(saved["check"]["confirmed_current"])

    def test_status_ready_then_stale_and_stop_wording(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            empty = wr.status(ws, now=NOW)
            self.assertFalse(empty["ready_for_next_step"])
            self.assertIn("STOP AND CHECK CURRENT LAW", empty["verdict"])
            wr.plan(ws, "Example County", "well_and_groundwater", use="Household")
            wr.record_check(ws, "County water desk", "https://example.gov/water", "2026-12-01", notes="Permit rules checked", confirmed_current=True, now=NOW)
            ready = wr.status(ws, now=NOW)
            self.assertTrue(ready["ready_for_next_step"])
            self.assertEqual(ready["age_days"], 20)
            self.assertIn("not legal advice", ready["verdict"].lower())
            text = "\n".join(wr.format_status(ready))
            self.assertIn("Example County", text)
            self.assertIn("STOP AND GET HELP", text)
            self.assertIn("usgs.gov", text)
            stale = wr.status(ws, now=datetime(2027, 7, 1))
            self.assertFalse(stale["ready_for_next_step"])
            self.assertFalse(stale["check_current"])
            self.assertTrue(any("days old" in issue for issue in stale["issues"]))


if __name__ == "__main__":
    unittest.main()
