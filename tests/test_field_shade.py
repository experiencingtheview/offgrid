"""Tests for the Shade & Shelter Designer (offgrid.field_shade)."""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from offgrid import field_shade
from offgrid.field_shade import ShadeDesigner, ShadeError


def _run(argv, root):
    parser = argparse.ArgumentParser(prog="offgrid shade")
    field_shade.add_arguments(parser)
    args = parser.parse_args(list(argv) + ["--workspace", str(root)])
    out = io.StringIO()
    with redirect_stdout(out):
        code = field_shade.handle_cli(args)
    return code, out.getvalue()


class ShadeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.shade = ShadeDesigner(self.root)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_equator_equinox_noon_is_near_zenith(self) -> None:
        data = self.shade.sun_position(0.0, 0.0, "2026-03-20", "12:00")
        self.assertTrue(data["is_day"])
        self.assertGreater(data["elevation_deg"], 87.0)
        self.assertIn("not navigation", data["note"].lower())

    def test_summer_noon_higher_than_winter_at_latitude_40(self) -> None:
        summer = self.shade.sun_position(40.0, -105.0, "2026-06-21", "12:00", utc_offset_hours=-6)
        winter = self.shade.sun_position(40.0, -105.0, "2026-12-21", "12:00", utc_offset_hours=-7)
        self.assertGreater(summer["elevation_deg"], winter["elevation_deg"])
        self.assertGreater(summer["elevation_deg"], 60.0)
        self.assertLess(winter["elevation_deg"], 40.0)

    def test_morning_sun_east_and_afternoon_sun_west(self) -> None:
        morning = self.shade.sun_position(40.0, -105.0, "2026-06-21", "08:00", utc_offset_hours=-6)
        afternoon = self.shade.sun_position(40.0, -105.0, "2026-06-21", "16:00", utc_offset_hours=-6)
        self.assertLess(morning["azimuth_deg"], 180.0)
        self.assertGreater(afternoon["azimuth_deg"], 180.0)

    def test_night_has_no_sun_shadow(self) -> None:
        sun = self.shade.sun_position(40.0, -105.0, "2026-06-21", "02:00", utc_offset_hours=-6)
        self.assertFalse(sun["is_day"])
        shadow = self.shade.shadow(40.0, -105.0, "2026-06-21", "02:00", utc_offset_hours=-6)
        self.assertEqual(shadow["shadow_length_ft"], 0.0)
        self.assertIsNone(shadow["shadow_direction_deg"])
        self.assertFalse(shadow["is_day"])

    def test_shadow_grows_at_low_sun(self) -> None:
        noon = self.shade.shadow(40.0, -105.0, "2026-06-21", "12:00", utc_offset_hours=-6)
        evening = self.shade.shadow(40.0, -105.0, "2026-06-21", "18:30", utc_offset_hours=-6)
        self.assertTrue(noon["is_day"])
        self.assertTrue(evening["is_day"])
        self.assertGreater(evening["shadow_length_ft"], noon["shadow_length_ft"])
        self.assertIsNotNone(noon["shadow_direction_deg"])

    def test_design_stores_summer_winter_and_cooling_tips(self) -> None:
        record = self.shade.design(
            "West porch shade", lat=40.0, lon=-105.0, opening="west", overhang_ft=3.0, utc_offset_hours=-7
        )
        self.assertEqual(record["name"], "West porch shade")
        self.assertGreater(record["summer"]["noon_elevation_deg"], record["winter"]["noon_elevation_deg"])
        self.assertTrue(record["cooling_tips"])
        self.assertTrue(any("generator" in tip.lower() for tip in record["cooling_tips"]))
        self.assertEqual(len(self.shade.list_designs()), 1)
        self.assertEqual(self.shade.show_design(record["id"])["name"], "West porch shade")
        self.assertEqual(self.shade.show_design("west porch shade")["id"], record["id"])

    def test_design_uses_local_solar_noon_not_clock_noon(self) -> None:
        record = self.shade.design(
            "Mountain noon", lat=40.0, lon=-105.0, opening="south", utc_offset_hours=0
        )
        self.assertEqual(record["solar_noon_local"], "19:00")
        self.assertGreater(record["summer"]["noon_elevation_deg"], 60.0)
        self.assertGreater(record["winter"]["noon_elevation_deg"], 0.0)
        self.assertGreater(
            record["summer"]["noon_elevation_deg"], record["winter"]["noon_elevation_deg"]
        )

    def test_safety_block_complete_with_official_sources(self) -> None:
        block = self.shade.safety()
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(block.get(key), key)
        self.assertIn("parked car", block["stop_and_get_help"].lower())
        self.assertTrue(block["sources"])
        for source in block["sources"]:
            self.assertTrue(source["url"].startswith("https://"))

    def test_invalid_inputs_refused(self) -> None:
        with self.assertRaises(ShadeError):
            self.shade.sun_position(91.0, 0.0, "2026-06-21", "12:00")
        with self.assertRaises(ShadeError):
            self.shade.sun_position(0.0, 181.0, "2026-06-21", "12:00")
        with self.assertRaises(ShadeError):
            self.shade.sun_position(0.0, 0.0, "21-06-2026", "12:00")
        with self.assertRaises(ShadeError):
            self.shade.sun_position(0.0, 0.0, "2026-06-21", "25:00")
        with self.assertRaises(ShadeError):
            self.shade.shadow(0.0, 0.0, "2026-06-21", "12:00", object_height_ft=0.0)
        with self.assertRaises(ShadeError):
            self.shade.design("Bad", lat=0.0, lon=0.0, opening="up")
        with self.assertRaises(ShadeError):
            self.shade.show_design("missing")

    def test_persistence_across_instances(self) -> None:
        record = self.shade.design("North window", lat=45.0, lon=-110.0, opening="north")
        fresh = ShadeDesigner(self.root)
        self.assertEqual(fresh.show_design(record["id"])["name"], "North window")

    def test_cli_json_flow(self) -> None:
        code, out = _run(["sun", "--lat", "40", "--lon", "-105", "--date", "2026-06-21", "--time", "12:00", "--json"], self.root)
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertIn("elevation_deg", data)
        code, out = _run(["shadow", "--lat", "40", "--lon", "-105", "--date", "2026-06-21", "--height-ft", "10", "--json"], self.root)
        self.assertEqual(code, 0, out)
        self.assertIn("shadow_length_ft", json.loads(out))
        code, out = _run(["design", "Porch", "--lat", "40", "--lon", "-105", "--opening", "south", "--json"], self.root)
        self.assertEqual(code, 0, out)
        ident = json.loads(out)["id"]
        code, out = _run(["list", "--json"], self.root)
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["count"], 1)
        code, out = _run(["show", ident, "--json"], self.root)
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["name"], "Porch")
        code, out = _run(["safety", "--json"], self.root)
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["sources"])
        code, out = _run(["sun", "--lat", "999", "--lon", "0", "--json"], self.root)
        self.assertEqual(code, 2, out)

    def test_no_network_imports(self) -> None:
        text = (Path(__file__).resolve().parent.parent / "offgrid" / "field_shade.py").read_text(encoding="utf-8")
        for needle in ("import urllib", "import requests", "import socket", "import http.client", "from urllib", "from http"):
            self.assertNotIn(needle, text)


if __name__ == "__main__":
    unittest.main()
