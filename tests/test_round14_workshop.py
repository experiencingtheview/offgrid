"""Round 14: Workshop Project Planner salvage-first materials."""

import tempfile
import unittest
from pathlib import Path

from offgrid import workshop_planner as wp


class WorkshopPlannerTests(unittest.TestCase):
    def test_new_part_needs_a_reason_and_salvage_is_default(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            project_id = wp.create_project(ws, "Garden shelf", goal="Keep pots off the floor")["project"]["id"]
            default = wp.add_material(ws, project_id, "Shelf board", quantity=2, source="scavenged")["material"]
            self.assertEqual(default["source"], "scavenged")
            with self.assertRaises(wp.WorkshopError) as caught:
                wp.add_material(ws, project_id, "Bracket", source="new")
            self.assertIn("salvage first", str(caught.exception).lower())
            with self.assertRaises(wp.WorkshopError):
                wp.add_material(ws, project_id, "Bolt", quantity=0)
            with self.assertRaises(wp.WorkshopError):
                wp.add_material(ws, project_id, "Bolt", source="magic")
            with_reason = wp.add_material(ws, project_id, "Bracket", quantity=2, source="new", why_new="No safe salvaged bracket fits the load.")["material"]
            self.assertEqual(with_reason["why_new"], "No safe salvaged bracket fits the load.")

    def test_plan_orders_salvage_first_and_marks_have_and_steps(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            project_id = wp.create_project(ws, "Workbench", goal="Repair bench", safety_card="machinery")["project"]["id"]
            new = wp.add_material(ws, project_id, "Vise bolt", source="new", why_new="Old thread is stripped.")["material"]
            reused = wp.add_material(ws, project_id, "Old bench top", source="reused")["material"]
            scrap = wp.add_material(ws, project_id, "Steel offcut", source="scrap")["material"]
            salvaged = wp.add_material(ws, project_id, "Lamp bracket", source="scavenged")["material"]
            step = wp.add_step(ws, project_id, "Check the bench top for rot", safety_card="salvage")["step"]
            wp.mark_material(ws, project_id, salvaged["id"], have=True)
            wp.complete_step(ws, project_id, step["id"], done=True)
            plan = wp.plan(ws, project_id)
            self.assertEqual([row["id"] for row in plan["materials_ordered"]], [salvaged["id"], scrap["id"], reused["id"], new["id"]])
            self.assertEqual(plan["counts"], {"scavenged": 1, "scrap": 1, "reused": 1, "new": 1})
            self.assertEqual(len(plan["new_parts"]), 1)
            self.assertTrue(plan["materials_ordered"][0]["have"])
            self.assertTrue(plan["steps"][0]["done"])
            card_ids = {card["id"] for card in plan["safety"]}
            self.assertIn("salvage", card_ids)
            self.assertIn("machinery", card_ids)
            text = "\n".join(wp.format_plan(plan))
            self.assertIn("[HAVE]", text)
            self.assertIn("Why new: Old thread is stripped.", text)
            self.assertIn("STOP AND GET HELP", text)
            self.assertNotIn("$", text)
            self.assertIn("No prices are used", plan["note"])

    def test_status_and_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            empty = wp.status(ws)
            self.assertEqual(empty["count"], 0)
            self.assertIn("None yet", "\n".join(wp.format_status(empty)))
            with self.assertRaises(wp.WorkshopError):
                wp.create_project(ws, "")
            with self.assertRaises(wp.WorkshopError):
                wp.create_project(ws, "Bad card", safety_card="not-a-card")
            project_id = wp.create_project(ws, "Shelf")["project"]["id"]
            with self.assertRaises(wp.WorkshopError):
                wp.add_material(ws, "missing", "Board")
            with self.assertRaises(wp.WorkshopError):
                wp.add_step(ws, project_id, "Bad step", safety_card="not-a-card")
            with self.assertRaises(wp.WorkshopError):
                wp.mark_material(ws, project_id, "mat-99")
            with self.assertRaises(wp.WorkshopError):
                wp.complete_step(ws, project_id, "step-99")
            status = wp.status(ws)
            self.assertEqual(status["count"], 1)
            self.assertIn("Shelf", "\n".join(wp.format_status(status)))


if __name__ == "__main__":
    unittest.main()
