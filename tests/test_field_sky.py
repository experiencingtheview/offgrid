"""Tests for the offline night sky guide (offgrid.field_sky)."""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from offgrid import field_sky, field_sources
from offgrid.field_sky import SkyError

WHEN = "2026-12-21T03:00:00Z"

SYNTHETIC_TLE = """ISS (ZARYA)
1 25544U 98067A   26355.50000000  .00016717  00000-0  10270-3 0  9000
2 25544  51.6400 208.9163 0006317  80.0000  30.0000 15.4950 00000"""


def _parser():
    parser = argparse.ArgumentParser(prog="offgrid sky")
    field_sky.add_arguments(parser)
    return parser


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = field_sky.handle_cli(_parser().parse_args(list(argv)))
    return code, out.getvalue(), err.getvalue()


class SkyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_configure_validation_and_reload(self) -> None:
        with self.assertRaises(SkyError):
            field_sky.configure(self.root, lat=91, lon=0)
        with self.assertRaises(SkyError):
            field_sky.configure(self.root, lat=0, lon=-181)
        config = field_sky.configure(self.root, lat=40.0, lon=-105.0, notes="high desert camp")
        self.assertEqual(config["lat"], 40.0)
        self.assertEqual(config["lon"], -105.0)
        loaded = field_sky.load_config(self.root)
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded["notes"], "high desert camp")
        self.assertTrue((self.root / ".offgrid" / "field" / "sky.json").is_file())

    def test_catalog_has_bright_stars_and_unique_names(self) -> None:
        self.assertGreaterEqual(len(field_sky.STARS), 25)
        names = [row["name"] for row in field_sky.STARS]
        self.assertEqual(len(names), len(set(names)))
        for required in ("Sirius", "Vega", "Polaris", "Betelgeuse", "Rigel", "Arcturus"):
            self.assertIn(required, names)
        for row in field_sky.STARS:
            self.assertGreaterEqual(row["ra_hours"], 0.0)
            self.assertLess(row["ra_hours"], 24.0)
            self.assertGreaterEqual(row["dec_deg"], -90.0)
            self.assertLessEqual(row["dec_deg"], 90.0)
            self.assertTrue(row["constellation"])

    def test_alt_az_ranges_and_polaris(self) -> None:
        pos = field_sky.alt_az(6.7525, -16.7161, 40.0, -105.0, WHEN)
        self.assertGreaterEqual(pos["altitude_deg"], -90.0)
        self.assertLessEqual(pos["altitude_deg"], 90.0)
        self.assertGreaterEqual(pos["azimuth_deg"], 0.0)
        self.assertLess(pos["azimuth_deg"], 360.0)
        polaris = field_sky.star_info("Polaris", 40.0, -105.0, WHEN)
        # Polaris sits close to the celestial pole, so its altitude is close
        # to the observer's northern latitude.
        self.assertAlmostEqual(polaris["altitude_deg"], 40.0, delta=2.0)
        self.assertEqual(polaris["direction"], field_sky.direction(polaris["azimuth_deg"]))
        self.assertTrue(polaris["note"].lower().startswith("approximate"))

    def test_visible_stars_sorted_and_filtered(self) -> None:
        rows = field_sky.visible_stars(40.0, -105.0, WHEN, min_alt_deg=10.0)
        self.assertTrue(rows)
        altitudes = [row["altitude_deg"] for row in rows]
        self.assertEqual(altitudes, sorted(altitudes, reverse=True))
        for row in rows:
            self.assertGreaterEqual(row["altitude_deg"], 10.0)
            self.assertIn(row["direction"], ("N", "NE", "E", "SE", "S", "SW", "W", "NW"))
        high = field_sky.visible_stars(40.0, -105.0, WHEN, min_alt_deg=80.0)
        for row in high:
            self.assertGreaterEqual(row["altitude_deg"], 80.0)

    def test_unknown_star_is_plain_error(self) -> None:
        with self.assertRaises(SkyError):
            field_sky.star_info("Not A Star", 40.0, -105.0, WHEN)

    def test_planet_positions_are_in_range_and_deterministic(self) -> None:
        first = field_sky.planet_positions(WHEN)
        second = field_sky.planet_positions(WHEN)
        self.assertEqual(first, second)
        names = [row["name"] for row in first]
        self.assertEqual(names, ["Mercury", "Venus", "Mars", "Jupiter", "Saturn"])
        for row in first:
            self.assertGreaterEqual(row["ra_hours"], 0.0)
            self.assertLess(row["ra_hours"], 24.0)
            self.assertGreaterEqual(row["dec_deg"], -90.0)
            self.assertLessEqual(row["dec_deg"], 90.0)
            self.assertGreater(row["distance_au"], 0.0)
            self.assertLess(row["distance_au"], 35.0)
            self.assertIn("not for navigation", row["note"].lower())
        visible = field_sky.visible_planets(40.0, -105.0, WHEN, min_alt_deg=10.0)
        for row in visible:
            self.assertGreaterEqual(row["altitude_deg"], 10.0)
            self.assertIn(row["direction"], ("N", "NE", "E", "SE", "S", "SW", "W", "NW"))

    def test_tle_parse_valid_and_invalid(self) -> None:
        parsed = field_sky.parse_tle(SYNTHETIC_TLE)
        self.assertEqual(parsed["satnum"], "25544")
        self.assertAlmostEqual(parsed["inclination_deg"], 51.64, places=2)
        self.assertAlmostEqual(parsed["mean_motion_rev_day"], 15.495, places=3)
        for bad in (
            "",
            "only one line",
            "ISS\nnot line one\nnot line two",
            "ISS\n1 25544U 98067A   bad-epoch .00016717  00000-0  10270-3 0  9000\n2 25544  51.6400 208.9163 0006317  80.0  30.0 15.4950 00000",
            "ISS\n1 25544U 98067A   26355.50000000  .00016717  00000-0  10270-3 0  9000\n2 25544 999.0 208.9163 0006317  80.0  30.0 15.4950 00000",
        ):
            with self.subTest(bad=bad[:30]):
                with self.assertRaises(SkyError):
                    field_sky.parse_tle(bad)

    def test_iss_without_tle_is_honest(self) -> None:
        result = field_sky.iss_passes(40.0, -105.0, WHEN, None)
        self.assertFalse(result["ok"])
        self.assertEqual(result["passes"], [])
        self.assertIn("never downloads", result["message"])
        self.assertIn("local TLE", result["message"])

    def test_iss_with_synthetic_tle_finds_approximate_passes(self) -> None:
        result = field_sky.iss_passes(40.0, -105.0, "2026-12-21T00:00:00Z", SYNTHETIC_TLE, hours=48)
        self.assertTrue(result["ok"])
        self.assertTrue(result["approximate"])
        self.assertIn("never downloads", result["note"].lower())
        self.assertTrue(result["passes"])
        for row in result["passes"]:
            self.assertGreaterEqual(row["max_elevation_deg"], 10.0)
            self.assertLessEqual(row["max_elevation_deg"], 90.0)
            self.assertIn("start", row)
            self.assertIn("peak", row)
            self.assertIn("end", row)
            self.assertIn(row["peak_direction"], ("N", "NE", "E", "SE", "S", "SW", "W", "NW"))

    def test_safety_is_complete_and_sourced(self) -> None:
        safety = field_sky.safety_viewing()
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(safety[key], key)
        self.assertIn("solar filter", safety["title"].lower())
        self.assertIn("sun", safety["why"].lower())
        cold = field_sky.cold_night_note()
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(cold[key], key)
        rows = field_sky.sources()
        self.assertTrue(rows)
        for row in rows:
            host = row["url"].split("/")[2].lower()
            self.assertTrue(
                any(host == allowed or host.endswith("." + allowed) for allowed in field_sources.OFFICIAL_HOSTS),
                host,
            )

    def test_cli_json_flow(self) -> None:
        code, out, err = _run(
            ["stars", "--lat", "40", "--lon", "-105", "--at", WHEN, "--min-alt", "20", "--json", "--workspace", str(self.root)]
        )
        self.assertEqual(code, 0, err + out)
        data = json.loads(out)
        self.assertTrue(data["stars"])
        self.assertIn("not for navigation", data["note"].lower())
        code, out, err = _run(["planets", "--lat", "40", "--lon", "-105", "--at", WHEN, "--min-alt", "-90", "--json", "--workspace", str(self.root)])
        self.assertEqual(code, 0, err + out)
        self.assertEqual(len(json.loads(out)["planets"]), 5)
        tle_path = self.root / "iss.tle"
        tle_path.write_text(SYNTHETIC_TLE, encoding="utf-8")
        code, out, err = _run(
            ["iss", "--lat", "40", "--lon", "-105", "--at", "2026-12-21T00:00:00Z", "--tle", str(tle_path), "--hours", "48", "--json", "--workspace", str(self.root)]
        )
        self.assertEqual(code, 0, err + out)
        self.assertTrue(json.loads(out)["passes"])
        code, out, err = _run(["setup", "--lat", "40", "--lon", "-105", "--note", "camp", "--json", "--workspace", str(self.root)])
        self.assertEqual(code, 0, err + out)
        code, out, err = _run(["safety", "--json", "--workspace", str(self.root)])
        self.assertEqual(code, 0, err + out)
        self.assertIn("solar filter", json.loads(out)["viewing"]["title"].lower())
        code, out, _ = _run(["catalog", "--json", "--workspace", str(self.root)])
        self.assertEqual(code, 0)
        self.assertGreaterEqual(json.loads(out)["count"], 25)

    def test_cli_missing_location_is_plain(self) -> None:
        code, out, _ = _run(["stars", "--workspace", str(self.root)])
        self.assertEqual(code, 2)
        self.assertIn("--lat", out)
        self.assertNotIn("Traceback", out)

    def test_no_network_imports(self) -> None:
        source = (Path(__file__).resolve().parent.parent / "offgrid" / "field_sky.py").read_text(encoding="utf-8")
        for needle in ("import urllib", "import requests", "import socket", "import http.client", "from urllib", "from http"):
            self.assertNotIn(needle, source)


if __name__ == "__main__":
    unittest.main()
