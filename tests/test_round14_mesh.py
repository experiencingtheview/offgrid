"""Round 14: Community Mesh Health Map (blurred, opt-in)."""

import json
import tempfile
import unittest
from pathlib import Path

from offgrid import mesh_health_map as mh


class MeshHealthMapTests(unittest.TestCase):
    def test_requires_explicit_consent_and_valid_grid(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            self.assertFalse(mh.status(ws)["enabled"])
            with self.assertRaises(mh.HealthMapError):
                mh.enable(ws)
            with self.assertRaises(mh.HealthMapError):
                mh.enable(ws, consent=True, grid_degrees=0.01)
            with self.assertRaises(mh.HealthMapError):
                mh.record_node(ws, lat=46.0, lon=-122.0)
            result = mh.enable(ws, consent=True, grid_degrees=1.0)
            self.assertTrue(result["blurred"])
            with self.assertRaises(mh.HealthMapError):
                mh.record_node(ws, lat=91, lon=0)

    def test_records_are_blurred_and_raw_coordinates_never_saved(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            mh.enable(ws, consent=True, grid_degrees=1.0)
            first = mh.record_node(ws, lat=46.123456, lon=-122.987654, signal="good", battery_pct=87, recency="under_1h")
            second = mh.record_node(ws, lat=46.234567, lon=-122.876543, signal="weak", battery_pct=12)
            self.assertEqual(first["cell"], second["cell"])
            self.assertEqual(first["battery_bucket"], "80-100")
            self.assertEqual(second["battery_bucket"], "0-19")
            self.assertFalse(first["contains_exact_locations"])
            raw = (ws / ".offgrid" / "round14" / "mesh_health_map.json").read_text(encoding="utf-8")
            self.assertNotIn("46.123456", raw)
            self.assertNotIn("-122.987654", raw)
            self.assertNotIn("46.23", raw)
            bulletin = mh.bulletin(ws)
            self.assertTrue(bulletin["blurred"])
            self.assertFalse(bulletin["contains_exact_locations"])
            self.assertEqual(bulletin["node_count"], 2)
            self.assertEqual(bulletin["cell_count"], 1)
            cell = bulletin["cells"][0]
            self.assertEqual(cell["nodes"], 2)
            self.assertEqual((cell["good"], cell["ok"], cell["weak"]), (1, 0, 1))
            self.assertEqual(cell["recency"]["under_1h"], 1)
            self.assertEqual(cell["battery"]["0-19"], 1)
            self.assertNotIn("node_id", json.dumps(bulletin))
            text = "\n".join(mh.format_bulletin(bulletin))
            self.assertIn("Blurred: yes", text)
            self.assertIn("Exact locations: no", text)

    def test_receive_accepts_blurred_and_refuses_exact_or_extra_fields(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            mh.enable(ws, consent=True, grid_degrees=1.0)
            mh.record_node(ws, lat=46.1, lon=-122.9, signal="ok")
            payload = mh.bulletin(ws)
            result = mh.receive_bulletin(ws, json.dumps(payload))
            self.assertEqual(result["cells_received"], 1)
            self.assertEqual(mh.status(ws)["received_reports"], 1)
            bad = dict(payload, blurred=False)
            with self.assertRaises(mh.HealthMapError):
                mh.receive_bulletin(ws, bad)
            bad = dict(payload, contains_exact_locations=True)
            with self.assertRaises(mh.HealthMapError):
                mh.receive_bulletin(ws, bad)
            bad = dict(payload, grid_degrees=0.5)
            with self.assertRaises(mh.HealthMapError):
                mh.receive_bulletin(ws, bad)
            bad = json.loads(json.dumps(payload))
            bad["cells"][0]["node_id"] = "abc"
            with self.assertRaises(mh.HealthMapError):
                mh.receive_bulletin(ws, bad)
            bad = json.loads(json.dumps(payload))
            bad["cells"][0]["cell"] = "46.1,-122.9"
            with self.assertRaises(mh.HealthMapError):
                mh.receive_bulletin(ws, bad)
            bad = json.loads(json.dumps(payload))
            bad["cells"][0]["good"] = 9
            with self.assertRaises(mh.HealthMapError):
                mh.receive_bulletin(ws, bad)
            with self.assertRaises(mh.HealthMapError):
                mh.receive_bulletin(ws, "not json")

    def test_offline_map_is_new_file_only_and_disable_blocks_sharing(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp) / "ws"
            ws.mkdir()
            mh.enable(ws, consent=True, grid_degrees=1.0)
            mh.record_node(ws, lat=46.123456, lon=-122.987654, signal="good")
            out = Path(temp) / "map.html"
            result = mh.export_map(ws, out)
            self.assertTrue(result["blurred"])
            page = out.read_text(encoding="utf-8")
            self.assertIn("Blurred Mesh Health Map", page)
            self.assertIn("no exact coordinates", page)
            self.assertNotIn("46.123456", page)
            self.assertNotIn("<script", page.lower())
            with self.assertRaises(mh.HealthMapError):
                mh.export_map(ws, out)
            mh.disable(ws)
            self.assertFalse(mh.status(ws)["enabled"])
            with self.assertRaises(mh.HealthMapError):
                mh.bulletin(ws)
            with self.assertRaises(mh.HealthMapError):
                mh.record_node(ws, lat=46.0, lon=-122.0)
            with self.assertRaises(mh.HealthMapError):
                mh.receive_bulletin(ws, {"schema": "offgrid.mesh-health-map/1", "blurred": True, "contains_exact_locations": False, "grid_degrees": 1.0, "cells": []})

    def test_grid_change_clears_old_cells(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            mh.enable(ws, consent=True, grid_degrees=1.0)
            mh.record_node(ws, lat=46.1, lon=-122.9)
            self.assertEqual(mh.status(ws)["cell_count"], 1)
            result = mh.enable(ws, consent=True, grid_degrees=2.0)
            self.assertIn("cleared", result["message"])
            self.assertEqual(mh.status(ws)["cell_count"], 0)


if __name__ == "__main__":
    unittest.main()
