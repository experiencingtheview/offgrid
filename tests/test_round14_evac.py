"""Round 14: Flood & Fire Evacuation Drills."""

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from offgrid import evac_drills as ed
from offgrid import round14_common


class EvacDrillsTests(unittest.TestCase):
    def test_templates_and_scripts_cover_fire_and_flood_with_safety(self):
        data = ed.templates()
        self.assertEqual(data["kinds"], ["fire", "flood"])
        fire = ed.script("fire")
        self.assertGreaterEqual(len(fire["steps"]), 5)
        self.assertEqual(fire["safety"]["id"], "fire_evacuation")
        flood = ed.script("flood")
        self.assertEqual(flood["safety"]["id"], "flood")
        flood_text = "\n".join(ed.format_script(flood)).lower()
        self.assertIn("do not walk, swim, or drive through flood water", flood_text)
        self.assertIn("nobody walks, swims, or drives through flood water", flood_text)
        self.assertIn("stop and get help", flood_text)
        fire_text = "\n".join(ed.format_script(fire)).lower()
        self.assertIn("never make real smoke or flame", fire_text)
        with self.assertRaises(round14_common.Round14Error):
            ed.script("tornado")

    def test_plan_requires_meeting_place(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            with self.assertRaises(round14_common.Round14Error):
                ed.plan(ws, "fire", meeting_place="")
            with self.assertRaises(round14_common.Round14Error):
                ed.plan(ws, "wind", meeting_place="Corner")
            result = ed.plan(ws, "fire", meeting_place="Mailbox at the lane", routes="Front door; back window")
            self.assertIn("Mailbox", result["message"])
            data = ed.status(ws)
            fire = [row for row in data["drills"] if row["kind"] == "fire"][0]
            self.assertTrue(fire["plan_saved"])
            self.assertEqual(fire["meeting_place"], "Mailbox at the lane")
            self.assertTrue(fire["due"])

    def test_drill_requires_all_steps_then_records_elapsed_and_due(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            ed.plan(ws, "fire", meeting_place="Mailbox")
            start = ed.start(ws, "fire", now=datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc))
            drill_id = start["drill"]["id"]
            with self.assertRaises(round14_common.Round14Error) as caught:
                ed.complete(ws, drill_id, now=datetime(2026, 12, 21, 10, 5, tzinfo=timezone.utc))
            self.assertIn("mark these steps first", str(caught.exception))
            for step in ed.TEMPLATES["fire"]["steps"]:
                ed.mark_step(ws, drill_id, step["id"])
            done = ed.complete(ws, drill_id, notes="All out in 3 min", now=datetime(2026, 12, 21, 10, 3, tzinfo=timezone.utc))
            self.assertTrue(done["all_steps_done"])
            self.assertEqual(done["drill"]["elapsed_minutes"], 3.0)
            self.assertEqual(done["drill"]["status"], "complete")
            data = ed.status(ws, now=datetime(2026, 12, 22, tzinfo=timezone.utc))
            fire = [row for row in data["drills"] if row["kind"] == "fire"][0]
            self.assertFalse(fire["due"])
            self.assertEqual(fire["next_due"], "2027-06-19T10:03:00Z")
            later = ed.status(ws, now=datetime(2027, 6, 20, tzinfo=timezone.utc))
            fire_later = [row for row in later["drills"] if row["kind"] == "fire"][0]
            self.assertTrue(fire_later["due"])
            flood = [row for row in later["drills"] if row["kind"] == "flood"][0]
            self.assertTrue(flood["due"])
            self.assertFalse(flood["plan_saved"])

    def test_manual_minutes_only_step_once_and_single_open_drill(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            start = ed.start(ws, "flood", now=datetime(2026, 12, 21, 8, 0, tzinfo=timezone.utc))
            drill_id = start["drill"]["id"]
            self.assertIn("missing_plan_warning", start)
            self.assertTrue(start["missing_plan_warning"])
            with self.assertRaises(round14_common.Round14Error):
                ed.start(ws, "fire", now=datetime(2026, 12, 21, 8, 5, tzinfo=timezone.utc))
            with self.assertRaises(round14_common.Round14Error):
                ed.mark_step(ws, drill_id, "nope")
            for step in ed.TEMPLATES["flood"]["steps"]:
                ed.mark_step(ws, drill_id, step["id"])
            done = ed.complete(ws, drill_id, minutes=7.5, now=datetime(2026, 12, 21, 8, 2, tzinfo=timezone.utc))
            self.assertEqual(done["drill"]["elapsed_minutes"], 7.5)
            with self.assertRaises(round14_common.Round14Error):
                ed.complete(ws, drill_id, now=datetime(2026, 12, 21, 8, 10, tzinfo=timezone.utc))
            text = "\n".join(ed.format_status(ed.status(ws)))
            self.assertIn("Flood & Fire Evacuation Drills", text)
            self.assertIn("practice this drill next", text)


if __name__ == "__main__":
    unittest.main()
