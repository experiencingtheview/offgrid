"""Scavenger's Route Planner: legal confirmation, seasonal fit, fuel estimate, offline map."""

import tempfile
import unittest
from datetime import date
from pathlib import Path

from offgrid import scavenger_route as sr


class ScavengerRouteTests(unittest.TestCase):
    def _source(self, workspace, name, **kwargs):
        defaults = dict(
            kind="transfer_station",
            town="Springfield",
            legal_basis="public_reuse_area",
            rules="Check in at the office; take only from the marked reuse pad.",
            rules_checked=True,
        )
        defaults.update(kwargs)
        return sr.add_source(workspace, name, **defaults)

    def test_templates_cover_all_source_kinds(self):
        kinds = {item["kind"] for item in sr.templates()}
        self.assertEqual(kinds, set(sr.KINDS))
        self.assertIn("nonprofit_reuse_store", kinds)

    def test_source_needs_rules_confirmation_and_valid_legal_basis(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(sr.Round6Error):
                self._source(temp, "Reuse area", rules_checked=False)
            with self.assertRaises(sr.Round6Error):
                self._source(temp, "Reuse area", legal_basis="trespass_is_fine")
            with self.assertRaises(sr.Round6Error):
                self._source(temp, "Bad lat", lat=10, lon=None)
            saved = self._source(temp, "Reuse area", finds=["pallets", "lumber"], season_months=[4, 5, 6])
            self.assertEqual(saved["rules_checked"], True)
            self.assertEqual(saved["finds"], ["pallets", "lumber"])
            self.assertEqual(len(sr.list_sources(temp)), 1)
            empty = Path(temp) / "empty"
            empty.mkdir()
            with self.assertRaises(sr.Round6Error):
                sr.plan_route(empty)

    def test_route_orders_nearest_stops_and_estimates_fuel_without_prices(self):
        with tempfile.TemporaryDirectory() as temp:
            self._source(temp, "Option A", town="North", lat=46.0, lon=-122.0)
            self._source(temp, "Option B", town="South", lat=47.0, lon=-122.0)
            self._source(temp, "Option C", town="Middle", lat=46.2, lon=-121.8)
            plan = sr.plan_route(temp, start="46.0,-122.0", month=5, round_trip=True, fuel_efficiency=20)
            names = [stop["name"] for stop in plan["stops"]]
            self.assertEqual(names, ["Option A", "Option C", "Option B"])
            self.assertTrue(plan["distance_known"])
            self.assertGreater(plan["distance_km_total"], plan["distance_km_one_way"])
            self.assertEqual(plan["fuel_estimate"]["unit"], "gal")
            self.assertGreater(plan["fuel_estimate"]["amount"], 0)
            text = "\n".join(sr.format_route(plan))
            self.assertIn("no fuel price used", text.lower())
            self.assertIn("STOP AND GET HELP", text)
            self.assertIn("straight-line estimates", text)

    def test_season_warning_and_no_coordinates_warning(self):
        with tempfile.TemporaryDirectory() as temp:
            self._source(temp, "Summer only", season_months=[6, 7, 8])
            plan = sr.plan_route(temp, month=1)
            self.assertFalse(plan["distance_known"])
            self.assertIsNone(plan["distance_km_one_way"])
            self.assertTrue(any("Out of season" in item for item in plan["warnings"]))
            self.assertFalse(plan["stops"][0]["season_ok"])
            with self.assertRaises(sr.Round6Error):
                sr.plan_route(temp, fuel_efficiency=20)
            with self.assertRaises(sr.Round6Error):
                sr.plan_route(temp, start="46.0,-122.0", fuel_efficiency=20)

    def test_offline_map_is_schematic_html_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as temp:
            self._source(temp, "First stop", lat=46.0, lon=-122.0)
            self._source(temp, "Second stop", lat=46.2, lon=-121.8)
            plan = sr.plan_route(temp, start="46.0,-122.0", month=5)
            target = Path(temp) / "sketch.html"
            result = sr.export_route_map(temp, plan, target)
            self.assertTrue(target.is_file())
            page = target.read_text(encoding="utf-8")
            self.assertIn("<svg", page)
            self.assertIn("First stop", page)
            self.assertIn("Not for navigation", page)
            self.assertIn("STOP AND GET HELP", page)
            self.assertNotIn("http://", page)
            self.assertNotIn("https://", page)
            with self.assertRaises(sr.Round6Error):
                sr.export_route_map(temp, plan, target)
            no_coords = Path(temp) / "nowhere.html"
            with self.assertRaises(sr.Round6Error):
                self._source(temp, "No point")
                sr.export_route_map(temp, sr.plan_route(temp, month=5), no_coords)

    def test_passport_records_first_finds(self):
        with tempfile.TemporaryDirectory() as temp:
            entry = sr.add_passport_entry(temp, source="Reuse area", item="Ladder", condition="one rung loose", safety_note="Checked for bends.", found_on="2026-02-03")
            self.assertEqual(entry["found_on"], "2026-02-03")
            rows = sr.passport(temp)
            self.assertEqual(len(rows), 1)
            self.assertIn("Ladder", "\n".join(sr.format_passport(rows)))
            with self.assertRaises(sr.Round6Error):
                sr.add_passport_entry(temp, source="", item="x")
            self.assertIn("empty", "\n".join(sr.format_passport([])).lower())


if __name__ == "__main__":
    unittest.main()
