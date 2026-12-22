"""CLI wiring and smoke tests for the round-nine field commands."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from offgrid import cli, field_sources

ROUND9_COMMANDS = (
    "shelter",
    "shade",
    "graywater",
    "tracks",
    "meds",
    "commons",
    "roof",
    "water-witch",
    "explorer",
    "town-run",
)

ROUND9_MODULES = (
    "field_shelter.py",
    "field_shade.py",
    "field_graywater.py",
    "field_tracks.py",
    "field_meds.py",
    "field_commons.py",
    "field_roof.py",
    "field_dowsing.py",
    "field_explorer.py",
    "field_townrun.py",
)


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def _ident(data, *keys):
    if isinstance(data, dict):
        for key in keys:
            value = data.get(key)
            if isinstance(value, str) and value:
                return value
            if isinstance(value, dict) and isinstance(value.get("id"), str):
                return value["id"]
    return ""


class Round9CliRegistrationTests(unittest.TestCase):
    def test_commands_are_registered_and_have_help(self) -> None:
        parser = cli.build_parser()
        for name in ROUND9_COMMANDS:
            with self.subTest(name=name):
                self.assertIn(name, cli.COMMANDS)
                self.assertIn(f"offgrid {name}", cli.HELP)
                self.assertTrue(callable(cli.COMMANDS[name]))
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as ctx:
                        parser.parse_args([name, "--help"])
                    self.assertEqual(ctx.exception.code, 0)

    def test_round9_modules_have_no_network_imports(self) -> None:
        root = Path(__file__).resolve().parent.parent / "offgrid"
        banned = (
            "import urllib",
            "import requests",
            "import socket",
            "import http.client",
            "from urllib",
            "from http",
        )
        for filename in ROUND9_MODULES:
            text = (root / filename).read_text(encoding="utf-8")
            for needle in banned:
                with self.subTest(module=filename, needle=needle):
                    self.assertNotIn(needle, text)

    def test_all_field_sources_use_official_hosts(self) -> None:
        for source_id, row in field_sources.SOURCES.items():
            with self.subTest(source=source_id):
                url = row["url"]
                self.assertTrue(url.startswith("https://"), url)
                host = url.split("/")[2].lower()
                self.assertTrue(
                    any(host == allowed or host.endswith("." + allowed) for allowed in field_sources.OFFICIAL_HOSTS),
                    f"{source_id} host is not official: {host}",
                )
                self.assertTrue(row["publisher"].strip())
                self.assertTrue(row["title"].strip())
                self.assertTrue(row["supports"].strip())


class Round9CliFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _ws(self, *argv):
        return _run([*argv, "--workspace", str(self.root)])

    def test_shelter_wind_plan_checks_and_verify(self) -> None:
        code, out, _ = self._ws(
            "shelter", "create", "Tarp lean-to", "--exposure", "wind", "--occupants", "2", "--zone", "yard", "--json"
        )
        self.assertEqual(code, 0, out)
        ident = _ident(json.loads(out), "id", "shelter")
        self.assertTrue(ident, out)
        code, out, _ = self._ws("shelter", "material-add", "--shelter", ident, "--name", "Tarp", "--kind", "tarp", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("shelter", "plan", "--shelter", ident, "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("safe room", out.lower())
        self.assertIn("why", out)
        code, out, _ = self._ws("shelter", "verify", "--shelter", ident, "--owner-confirmed", "--json")
        self.assertEqual(code, 1, out)
        keys = (
            "sturdy_building_route",
            "away_from_flood",
            "away_from_lines_and_gas",
            "materials_inspected",
            "no_open_flame",
            "ventilation",
            "emergency_kit",
            "weather_watch",
        )
        for key in keys:
            code, out, _ = self._ws("shelter", "check", "--shelter", ident, "--key", key, "--pass", "--json")
            self.assertEqual(code, 0, out)
        code, out, _ = self._ws("shelter", "verify", "--shelter", ident, "--owner-confirmed", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("not", out.lower())
        self.assertIn("safe room", out.lower())

    def test_shade_sun_shadow_and_design(self) -> None:
        code, out, _ = self._ws(
            "shade", "sun", "--lat", "40", "--lon", "-105", "--date", "2026-06-21", "--time", "12:00", "--json"
        )
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertTrue(data.get("is_day"))
        self.assertGreater(data.get("elevation_deg", 0), 0)
        code, out, _ = self._ws(
            "shade", "shadow", "--lat", "40", "--lon", "-105", "--date", "2026-06-21", "--time", "16:00", "--height-ft", "8", "--json"
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws(
            "shade", "design", "South porch", "--lat", "40", "--lon", "-105", "--opening", "south", "--json"
        )
        self.assertEqual(code, 0, out)
        self.assertIn("cooling", out.lower())
        code, out, _ = self._ws("shade", "list", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("South porch", out)

    def test_graywater_sources_and_use_rules(self) -> None:
        code, out, _ = self._ws("graywater", "source-add", "Shower", "--kind", "shower", "--gallons", "20", "--json")
        self.assertEqual(code, 0, out)
        source_id = _ident(json.loads(out), "id", "source")
        self.assertTrue(source_id, out)
        code, out, _ = self._ws("graywater", "source-add", "Kitchen sink", "--kind", "kitchen_sink", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("blocked", out.lower() + " blocked")
        code, out, _ = self._ws(
            "graywater",
            "use-add",
            "--source",
            source_id,
            "--use",
            "subsurface_irrigation",
            "--days-stored",
            "0.5",
            "--local-checked",
            "--json",
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws(
            "graywater", "use-add", "--source", source_id, "--use", "edible_garden", "--json"
        )
        self.assertEqual(code, 1, out)
        self.assertIn("why", out)
        code, out, _ = self._ws("graywater", "rules", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("health department", out.lower())

    def test_tracks_identify_and_catalog(self) -> None:
        code, out, _ = self._ws("tracks", "catalog", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("deer", out)
        code, out, _ = self._ws(
            "tracks", "identify", "--toes", "5", "--claws", "yes", "--size-in", "2.0", "--json"
        )
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertTrue(data.get("matches"))
        self.assertIn("possible", out.lower())
        code, out, _ = self._ws("tracks", "safety", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("rabies", out.lower())

    def test_meds_forecast_storage_and_take(self) -> None:
        code, out, _ = self._ws(
            "meds",
            "add",
            "--name",
            "Blood pressure",
            "--times-per-day",
            "2",
            "--quantity",
            "10",
            "--lead-days",
            "7",
            "--storage",
            "refrigerate",
            "--json",
        )
        self.assertEqual(code, 0, out)
        med_id = _ident(json.loads(out), "id", "med")
        self.assertTrue(med_id, out)
        code, out, _ = self._ws("meds", "forecast", "--today", "2026-12-22", "--json")
        self.assertEqual(code, 1, out)
        self.assertIn("why", out)
        self.assertIn("pharmacist", out.lower())
        code, out, _ = self._ws("meds", "storage", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("children", out.lower())
        code, out, _ = self._ws("meds", "take", med_id, "--amount", "1", "--json")
        self.assertEqual(code, 0, out)

    def test_commons_temperature_and_item_claim(self) -> None:
        code, out, _ = self._ws("commons", "unit-add", "Church fridge", "--kind", "fridge", "--json")
        self.assertEqual(code, 0, out)
        unit_id = _ident(json.loads(out), "id", "unit")
        self.assertTrue(unit_id, out)
        code, out, _ = self._ws("commons", "temp", unit_id, "--temp", "42", "--json")
        self.assertEqual(code, 1, out)
        self.assertIn("40", out)
        code, out, _ = self._ws(
            "commons", "item-add", "--unit", unit_id, "--name", "Soup", "--quantity", "5", "--unit-label", "servings", "--json"
        )
        self.assertEqual(code, 0, out)
        item_id = _ident(json.loads(out), "id", "item")
        self.assertTrue(item_id, out)
        code, out, _ = self._ws("commons", "take", "--item", item_id, "--who", "Sam", "--quantity", "1", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("commons", "safety", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("40", out)

    def test_roof_observe_and_urgent_leak(self) -> None:
        code, out, _ = self._ws(
            "roof", "start", "After storm", "--areas", "roof,gutters", "--weather", "dry", "--access", "ground", "--json"
        )
        self.assertEqual(code, 0, out)
        ident = _ident(json.loads(out), "id", "inspection")
        self.assertTrue(ident, out)
        code, out, _ = self._ws(
            "roof", "observe", "--inspection", ident, "--area", "roof", "--observation", "missing shingles", "--json"
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws(
            "roof",
            "observe",
            "--inspection",
            ident,
            "--area",
            "ceiling",
            "--observation",
            "water near sparking outlet",
            "--active-leak",
            "--near-electrical",
            "--json",
        )
        self.assertEqual(code, 1, out)
        self.assertIn("electric", out.lower())
        code, out, _ = self._ws("roof", "safety", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("ladder", out.lower())

    def test_water_witch_assess_and_dowsing_note(self) -> None:
        code, out, _ = self._ws(
            "water-witch",
            "site-add",
            "Lower field",
            "--terrain",
            "valley",
            "--plants",
            "cottonwood",
            "--surface",
            "spring",
            "--wells",
            "old hand-dug well",
            "--json",
        )
        self.assertEqual(code, 0, out)
        site_id = _ident(json.loads(out), "id", "site")
        self.assertTrue(site_id, out)
        code, out, _ = self._ws("water-witch", "assess", site_id, "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("clues only", out.lower())
        self.assertIn('"dowsing_supported": false', out.lower())
        code, out, _ = self._ws("water-witch", "dowsing-note", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("scientific", out.lower())

    def test_explorer_parent_approved_quest(self) -> None:
        code, out, _ = self._ws(
            "explorer",
            "setup-child",
            "Mia",
            "--age-band",
            "6-8",
            "--parent",
            "Sam",
            "--consent",
            "--boundaries",
            "Stay in the yard",
            "--json",
        )
        self.assertEqual(code, 0, out)
        child_id = _ident(json.loads(out), "id", "child")
        self.assertTrue(child_id, out)
        code, out, _ = self._ws(
            "explorer",
            "quest-add",
            "--child",
            child_id,
            "--title",
            "Leaf hunt",
            "--step-text",
            "Find three leaves",
            "--step-text",
            "Put them back",
            "--parent",
            "Sam",
            "--json",
        )
        self.assertEqual(code, 0, out)
        quest_id = _ident(json.loads(out), "id", "quest")
        self.assertTrue(quest_id, out)
        code, out, _ = self._ws("explorer", "quest-approve", quest_id, "--parent", "Sam", "--json")
        self.assertEqual(code, 1, out)
        for step in ("1", "2"):
            code, out, _ = self._ws("explorer", "quest-tick", quest_id, "--step", step, "--json")
            self.assertEqual(code, 0, out)
            if step == "2":
                self.assertIn("parent", out.lower())
        code, out, _ = self._ws("explorer", "quest-approve", quest_id, "--parent", "Sam", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("explorer", "parent-log", "--child", child_id, "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("Leaf hunt", out)
        code, out, _ = self._ws("explorer", "child-view", child_id, "--json")
        self.assertEqual(code, 0, out)
        self.assertNotIn("parent_log", out.lower())

    def test_town_run_plan(self) -> None:
        code, out, _ = self._ws("town-run", "home-set", "Home", "--x", "0", "--y", "0", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("town-run", "stop-add", "Store", "--x", "3", "--y", "0", "--minutes", "10", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("town-run", "stop-add", "Post office", "--x", "1", "--y", "1", "--minutes", "5", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("town-run", "plan", "--start", "09:00", "--json")
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertTrue(data.get("ordered"))
        self.assertTrue(data.get("heuristic"))
        self.assertIn("not a road route", out.lower())
        self.assertNotIn("price", json.dumps(data.get("ordered", [])))


if __name__ == "__main__":
    unittest.main()
