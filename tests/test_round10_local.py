"""Tests for Memory Lane, Solar Array Builder, and OffGrid Census."""

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from offgrid import memory_lane, offgrid_census, solar_array_builder


class MemoryLaneTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_places_stories_and_private_export(self):
        place = memory_lane.add_place(self.root, "Old porch", description="Where we shelled peas", lat=40.123456, lon=-105.654321)["place"]
        self.assertEqual(place["id"], "place-1")
        self.assertTrue(place["has_coordinates"])
        with self.assertRaises(ValueError):
            memory_lane.add_place(self.root, "old porch")
        with self.assertRaises(ValueError):
            memory_lane.add_place(self.root, "Half pin", lat=40.0)
        with self.assertRaises(ValueError):
            memory_lane.add_place(self.root, "Bad pin", lat=99.0, lon=0.0)
        story = memory_lane.add_story(self.root, "Old porch", "The blue bowl", "We used the blue bowl every summer.", told_by="Grandma", year=1978)["story"]
        self.assertEqual(story["id"], "story-1")
        self.assertEqual(story["place_id"], "place-1")
        with self.assertRaises(ValueError):
            memory_lane.add_story(self.root, "Nowhere", "Title", "Body text here")
        with self.assertRaises(ValueError):
            memory_lane.add_story(self.root, "place-1", "Title", "")
        shown = memory_lane.show_place(self.root, "Old porch")
        self.assertEqual(shown["count"], 1)
        self.assertEqual(memory_lane.list_places(self.root)["count"], 1)

        out = self.root / "book.md"
        result = memory_lane.export_stories(self.root, out)
        self.assertFalse(result["coordinates_included"])
        text = out.read_text(encoding="utf-8")
        self.assertIn("The blue bowl", text)
        self.assertIn("Grandma", text)
        self.assertNotIn("40.123456", text)
        self.assertNotIn("Coordinates:", text)
        self.assertIn("did not upload or publish", text)
        with self.assertRaises(ValueError):
            memory_lane.export_stories(self.root, out)

        out2 = self.root / "book-with-pins.md"
        memory_lane.export_stories(self.root, out2, include_coordinates=True)
        text2 = out2.read_text(encoding="utf-8")
        self.assertIn("40.123456", text2)
        self.assertIn("Coordinates:", text2)

    def test_export_requires_path(self):
        with self.assertRaises(ValueError):
            memory_lane.export_stories(self.root, "")
        status = memory_lane.status(self.root)
        self.assertFalse(status["configured"])
        self.assertIn("private", status["note"].lower())


class SolarArrayBuilderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_requires_project_and_valid_panel(self):
        with self.assertRaises(ValueError):
            solar_array_builder.build(self.root)
        with self.assertRaises(ValueError):
            solar_array_builder.new_array(self.root, "Camp", max_controller_voc=5)
        solar_array_builder.new_array(self.root, "Camp", max_controller_voc=100)
        with self.assertRaises(ValueError):
            solar_array_builder.add_panel(self.root, "Bad", watts=100, vmp=18, imp=5, voc=15)
        solar_array_builder.new_array(self.root, "No panels", max_controller_voc=100)
        with self.assertRaises(ValueError):
            solar_array_builder.build(self.root)
        self.assertEqual(solar_array_builder.list_arrays(self.root)["count"], 2)

    def test_mismatched_panels_are_separate_with_cold_voc(self):
        solar_array_builder.new_array(self.root, "Camp", max_controller_voc=100)
        solar_array_builder.add_panel(self.root, "Old 100A", watts=100, vmp=18, imp=5.5, voc=22)
        solar_array_builder.add_panel(self.root, "Old 100B", watts=100, vmp=18.3, imp=5.4, voc=22.2)
        solar_array_builder.add_panel(self.root, "Big 200", watts=200, vmp=30, imp=6.7, voc=40)
        result = solar_array_builder.build(self.root)
        design = result["design"]
        self.assertEqual(design["group_count"], 2)
        self.assertTrue(design["qualified_installer_required"])
        self.assertFalse(design["hardware_controlled"])
        first = next(g for g in design["groups"] if g["panel_count"] == 2)
        second = next(g for g in design["groups"] if g["panel_count"] == 1)
        self.assertEqual(first["panel_count"], 2)
        self.assertEqual(first["cold_voc_estimate"], round(22.2 * 1.25, 2))
        self.assertEqual(first["series_count"], 2)  # min(floor(100 / 27.75)=3, panel count 2)
        self.assertEqual(first["parallel_strings"], 1)
        self.assertEqual(first["estimated_watts"], 200.0)
        self.assertEqual(len(first["strings"]), 1)
        self.assertEqual(len(first["strings"][0]["panel_ids"]), 2)
        self.assertEqual(second["panel_count"], 1)
        self.assertEqual(second["estimated_watts"], 200.0)
        self.assertEqual(design["total_usable_watts"], 400.0)
        self.assertTrue(any("kept separate" in warning for warning in result["warnings"]))
        self.assertIn("STOP AND GET HELP", " ".join(solar_array_builder.format_design(result)))

    def test_tolerance_parallel_strings_leftovers_and_small_controller(self):
        # Vmp and Imp within 5 percent join the same group.
        solar_array_builder.new_array(self.root, "Tolerance", max_controller_voc=30, max_controller_amps=20)
        solar_array_builder.add_panel(self.root, "A", watts=100, vmp=18, imp=5.5, voc=22, isc=6.0)
        solar_array_builder.add_panel(self.root, "B", watts=100, vmp=18.8, imp=5.7, voc=22, isc=6.0)
        design = solar_array_builder.build(self.root)["design"]
        self.assertEqual(design["group_count"], 1)
        group = design["groups"][0]
        self.assertEqual(group["cold_voc_estimate"], 27.5)
        self.assertEqual(group["max_series_for_controller"], 1)
        self.assertEqual(group["cold_isc_estimate"], 7.5)
        self.assertEqual(group["max_parallel_for_controller"], 2)
        self.assertEqual(group["parallel_strings"], 2)
        self.assertEqual(group["estimated_watts"], 200.0)
        self.assertEqual(group["unused_panel_ids"], [])
        self.assertEqual(group["status"], "ready")

        # Three panels with 2 max in series: one full string of 2, one left unused.
        solar_array_builder.new_array(self.root, "Leftover", max_controller_voc=60)
        for name in ("A", "B", "C"):
            solar_array_builder.add_panel(self.root, name, watts=100, vmp=18, imp=5.5, voc=22)
        leftover = solar_array_builder.build(self.root)["design"]["groups"][0]
        self.assertEqual(leftover["series_count"], 2)
        self.assertEqual(leftover["parallel_strings"], 1)
        self.assertEqual(len(leftover["unused_panel_ids"]), 1)
        self.assertEqual(leftover["estimated_watts"], 200.0)

        # Cold Voc above the controller limit leaves the group unused.
        solar_array_builder.new_array(self.root, "Too small", max_controller_voc=20)
        solar_array_builder.add_panel(self.root, "A", watts=100, vmp=18, imp=5.5, voc=22)
        small = solar_array_builder.build(self.root)
        group = small["design"]["groups"][0]
        self.assertEqual(group["status"], "controller_too_small")
        self.assertEqual(group["unused_panel_ids"], ["panel-1"])
        self.assertEqual(small["design"]["total_usable_watts"], 0.0)
        self.assertTrue(any("Do not connect" in warning for warning in small["warnings"]))
        show = solar_array_builder.show_array(self.root)
        self.assertTrue(show["built"])

    def test_pairwise_tolerance_and_order_independent_grouping(self):
        # 17.6 vs 18.5 is 5.11 percent, so all three must not land in one group.
        solar_array_builder.new_array(self.root, "Pairwise", max_controller_voc=100)
        for name, vmp in (("A", 17.6), ("C", 18.5), ("B", 19.4)):
            solar_array_builder.add_panel(self.root, name, watts=100, vmp=vmp, imp=5.5, voc=22)
        first = solar_array_builder.build(self.root)["design"]
        sets_first = sorted(sorted(group["panel_names"]) for group in first["groups"])
        self.assertEqual(sets_first, [["A"], ["B", "C"]])
        for group in first["groups"]:
            for i in range(len(group["panel_names"])):
                for j in range(i + 1, len(group["panel_names"])):
                    a = next(p for p in solar_array_builder.show_array(self.root)["array"]["panels"] if p["name"] == group["panel_names"][i])
                    b = next(p for p in solar_array_builder.show_array(self.root)["array"]["panels"] if p["name"] == group["panel_names"][j])
                    self.assertLessEqual(abs(a["vmp"] - b["vmp"]) / a["vmp"], 0.05)
                    self.assertLessEqual(abs(a["imp"] - b["imp"]) / a["imp"], 0.05)
        # Different add order gives the same group sets.
        solar_array_builder.new_array(self.root, "Pairwise order", max_controller_voc=100)
        for name, vmp in (("B", 19.4), ("A", 17.6), ("C", 18.5)):
            solar_array_builder.add_panel(self.root, name, watts=100, vmp=vmp, imp=5.5, voc=22)
        second = solar_array_builder.build(self.root)["design"]
        self.assertEqual(sorted(sorted(group["panel_names"]) for group in second["groups"]), [["A"], ["B", "C"]])

    def test_controller_current_limits_parallel_strings(self):
        # Known current limit of 10 A with cold Isc 7.5 A allows one string only.
        solar_array_builder.new_array(self.root, "Current", max_controller_voc=30, max_controller_amps=10)
        for name in ("A", "B", "C"):
            solar_array_builder.add_panel(self.root, name, watts=100, vmp=18, imp=5.5, voc=22, isc=6.0)
        design = solar_array_builder.build(self.root)["design"]
        group = design["groups"][0]
        self.assertEqual(group["series_count"], 1)
        self.assertEqual(group["max_parallel_for_controller"], 1)
        self.assertEqual(group["parallel_strings"], 1)
        self.assertEqual(group["estimated_watts"], 100.0)
        self.assertEqual(len(group["unused_panel_ids"]), 2)
        self.assertTrue(any("current limit" in warning for warning in design["warnings"]))

        # Current limit below one string's cold Isc: do not connect the group.
        solar_array_builder.new_array(self.root, "Tiny current", max_controller_voc=30, max_controller_amps=5)
        solar_array_builder.add_panel(self.root, "A", watts=100, vmp=18, imp=5.5, voc=22, isc=6.0)
        small = solar_array_builder.build(self.root)
        tiny = small["design"]["groups"][0]
        self.assertEqual(tiny["status"], "controller_current_too_small")
        self.assertEqual(tiny["parallel_strings"], 0)
        self.assertEqual(tiny["unused_panel_ids"], ["panel-1"])
        self.assertEqual(small["design"]["total_usable_watts"], 0.0)
        self.assertTrue(any("Do not connect" in warning for warning in small["warnings"]))

        # With no current limit, parallel strings are not used.
        solar_array_builder.new_array(self.root, "Unknown current", max_controller_voc=30)
        for name in ("A", "B"):
            solar_array_builder.add_panel(self.root, name, watts=100, vmp=18, imp=5.5, voc=22, isc=6.0)
        unknown = solar_array_builder.build(self.root)["design"]["groups"][0]
        self.assertEqual(unknown["parallel_strings"], 1)
        self.assertEqual(unknown["status"], "current_limit_unknown")
        self.assertEqual(len(unknown["unused_panel_ids"]), 1)

        # With a current limit but missing Isc, parallel strings are not used.
        solar_array_builder.new_array(self.root, "Missing isc", max_controller_voc=30, max_controller_amps=20)
        for name in ("A", "B"):
            solar_array_builder.add_panel(self.root, name, watts=100, vmp=18, imp=5.5, voc=22)
        missing = solar_array_builder.build(self.root)["design"]["groups"][0]
        self.assertEqual(missing["parallel_strings"], 1)
        self.assertEqual(missing["status"], "isc_unknown")


class CensusTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.now = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)

    def tearDown(self):
        self.temp.cleanup()

    def test_consent_and_validation(self):
        with self.assertRaises(ValueError):
            offgrid_census.submit(self.root, household="2", setting="home", power="solar", water="well", connection="offline")
        with self.assertRaises(ValueError):
            offgrid_census.enable(self.root)
        enabled = offgrid_census.enable(self.root, consent=True, now=self.now)
        self.assertTrue(enabled["consent"]["granted"])
        self.assertIn("nothing is sent", enabled["message"].lower())
        report = offgrid_census.report(self.root)
        self.assertEqual(report["responses"], 0)
        self.assertEqual(report["counts"], {})
        with self.assertRaises(ValueError):
            offgrid_census.submit(self.root, household="2", setting="home", power="coal", water="well", connection="offline")
        with self.assertRaises(ValueError):
            offgrid_census.submit(self.root, household="2 people", setting="home", power="solar", water="well", connection="offline")

    def test_submit_revoke_reactivate_and_export(self):
        offgrid_census.enable(self.root, consent=True, now=self.now)
        saved = offgrid_census.submit(self.root, household="3-4", setting="vehicle", power="solar", water="stored", connection="sometimes", now=self.now)["response"]
        self.assertTrue(saved["anonymous"])
        self.assertNotIn("name", saved)
        report = offgrid_census.report(self.root)
        self.assertEqual(report["responses"], 1)
        self.assertEqual(report["counts"]["household"]["3-4"], 1)
        self.assertEqual(report["counts"]["setting"]["vehicle"], 1)
        self.assertNotIn("location", json.dumps(report).lower())
        with self.assertRaises(ValueError):
            offgrid_census.submit(self.root, household="1", setting="home", power="none", water="none", connection="offline")
        revoked = offgrid_census.revoke(self.root, now=self.now)
        self.assertFalse(revoked["consent"]["granted"])
        self.assertTrue(revoked["status"]["withdrawn"])
        after = offgrid_census.report(self.root)
        self.assertEqual(after["responses"], 0)
        self.assertEqual(after["withdrawn_responses"], 1)
        self.assertEqual(after["counts"], {})
        again = offgrid_census.enable(self.root, consent=True, now=self.now)
        # Enabling again keeps the old response withdrawn until new choices are submitted.
        self.assertTrue(again["response"]["withdrawn"])
        self.assertEqual(offgrid_census.report(self.root)["responses"], 0)
        changed = offgrid_census.submit(self.root, household="1", setting="home", power="none", water="none", connection="offline", now=self.now)
        self.assertEqual(changed["response"]["id"], "response-2")
        self.assertIn("replacing the withdrawn response", changed["message"])
        new_report = offgrid_census.report(self.root)
        self.assertEqual(new_report["responses"], 1)
        self.assertEqual(new_report["withdrawn_responses"], 0)
        self.assertEqual(new_report["counts"]["household"]["1"], 1)
        self.assertEqual(new_report["counts"]["household"]["3-4"], 0)
        status = offgrid_census.status(self.root)
        self.assertFalse(status["online"])
        lines = " ".join(offgrid_census.format_status(status))
        self.assertIn("GRANTED", lines)
        self.assertIn("never", lines.lower())

    def test_export_is_local_new_file_and_no_overwrite(self):
        offgrid_census.enable(self.root, consent=True, now=self.now)
        offgrid_census.submit(self.root, household="2", setting="home", power="solar", water="well", connection="offline", now=self.now)
        out = self.root / "summary.md"
        result = offgrid_census.export_report(self.root, out)
        text = out.read_text(encoding="utf-8")
        self.assertIn("OffGrid did not upload", text)
        self.assertIn("solar", text)
        self.assertNotIn("response-1", text)
        self.assertEqual(result["report"]["responses"], 1)
        with self.assertRaises(ValueError):
            offgrid_census.export_report(self.root, out)
        with self.assertRaises(ValueError):
            offgrid_census.export_report(self.root, "")


if __name__ == "__main__":
    unittest.main()
