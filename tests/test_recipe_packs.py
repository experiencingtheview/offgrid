"""Tests for the offline Tier 3 off-grid recipe packs and their rehearsal."""

import contextlib
import io
import json
import unittest
from pathlib import Path

from offgrid import cli, recipe_packs
from offgrid.home import HOME_RECIPES
from offgrid.studio import StudioRunner

ROOT = Path(__file__).resolve().parent.parent
PACK_IDS = {"cabin", "solar", "well", "freezer", "generator", "leak", "away"}
NUMERIC_OPS = {"above", "below", "at_least", "at_most"}
BOOL_OPS = {"is_true", "is_false"}


def _run_cli(*args):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(args))
    return code, out.getvalue(), err.getvalue()


class RecipePackCatalogTests(unittest.TestCase):
    def test_the_catalog_covers_the_seven_tier_three_domains(self):
        catalog = recipe_packs.catalog()
        self.assertTrue(catalog["ok"])
        self.assertEqual(catalog["version"], recipe_packs.SCHEMA_VERSION)
        self.assertEqual({pack["id"] for pack in catalog["packs"]}, PACK_IDS)
        titles = {pack["id"]: pack["title"] for pack in catalog["packs"]}
        self.assertEqual(titles["cabin"], "Cabin")
        self.assertEqual(titles["solar"], "Solar")
        self.assertEqual(titles["well"], "Well and water tank")
        self.assertEqual(titles["freezer"], "Freezer")
        self.assertEqual(titles["generator"], "Generator")
        self.assertEqual(titles["leak"], "Leak detection")
        self.assertEqual(titles["away"], "Away mode")
        self.assertIn("Nothing was sent to Home Assistant", catalog["note"])

    def test_every_pack_has_prerequisites_safe_defaults_explanations_and_rehearsal(self):
        recipe_ids = []
        for pack in recipe_packs.PACKS:
            with self.subTest(pack=pack["id"]):
                self.assertTrue(pack["subtitle"])
                self.assertGreater(len(pack["summary"]), 20)
                self.assertGreater(len(pack["explanation"]), 80)
                prereqs = pack["prerequisites"]
                self.assertGreaterEqual(len(prereqs), 2)
                self.assertTrue(any(item["required"] for item in prereqs))
                for item in prereqs:
                    self.assertTrue(item["label"])
                    self.assertTrue(item["detail"])
                    self.assertIsInstance(item["required"], bool)
                defaults = pack["safe_defaults"]
                self.assertGreaterEqual(len(defaults), 2)
                for item in defaults:
                    self.assertTrue(item["label"])
                    self.assertTrue(item["value"])
                    self.assertTrue(item["why"])
                recipes = pack["recipes"]
                self.assertGreaterEqual(len(recipes), 1)
                for recipe in recipes:
                    recipe_ids.append(recipe["id"])
                    self.assertTrue(recipe["title"])
                    self.assertTrue(recipe["trigger"])
                    self.assertTrue(recipe["action"])
                    self.assertTrue(recipe["explanation"])
                rehearsal = pack["rehearsal"]
                self.assertTrue(rehearsal["title"])
                self.assertTrue(rehearsal["intro"])
                input_specs = {spec["key"]: spec for spec in rehearsal["inputs"]}
                self.assertEqual(len(input_specs), len(rehearsal["inputs"]))
                for spec in rehearsal["inputs"]:
                    self.assertTrue(spec["label"])
                    self.assertIn(spec["kind"], ("number", "bool"))
                    if spec["kind"] == "bool":
                        self.assertIsInstance(spec["default"], bool)
                    else:
                        self.assertIsInstance(spec["default"], (int, float))
                        self.assertFalse(isinstance(spec["default"], bool))
                        self.assertLess(spec["min"], spec["max"])
                        self.assertGreaterEqual(spec["default"], spec["min"])
                        self.assertLessEqual(spec["default"], spec["max"])
                        self.assertLessEqual(spec["default"], 100)
                        self.assertGreaterEqual(spec["default"], -60)
                outcome_ids = [item["recipe_id"] for item in rehearsal["outcomes"]]
                self.assertEqual(set(outcome_ids), {item["id"] for item in recipes})
                for outcome in rehearsal["outcomes"]:
                    self.assertTrue(outcome["when_true"])
                    self.assertTrue(outcome["when_false"])
                    self.assertTrue(outcome["explanation"])
                    self.assertTrue(outcome["condition"])
                    for condition in outcome["condition"]:
                        self.assertIn(condition["input"], input_specs)
                        spec = input_specs[condition["input"]]
                        self.assertTrue(condition["check"])
                        if condition["op"] in NUMERIC_OPS:
                            self.assertEqual(spec["kind"], "number")
                            self.assertIn(condition["op"], ("above", "below", "at_least", "at_most"))
                            self.assertGreaterEqual(condition["value"], spec["min"])
                            self.assertLessEqual(condition["value"], spec["max"])
                        else:
                            self.assertIn(condition["op"], BOOL_OPS)
                            self.assertEqual(spec["kind"], "bool")
        self.assertEqual(len(recipe_ids), len(set(recipe_ids)))

    def test_only_exact_matches_link_to_existing_fixed_home_cards(self):
        links = {}
        for pack in recipe_packs.PACKS:
            for recipe in pack["recipes"]:
                if "fixed_recipe" in recipe:
                    links[(pack["id"], recipe["id"])] = recipe["fixed_recipe"]
        self.assertEqual(
            links,
            {
                ("freezer", "freezer-too-warm"): "freezer-too-warm",
                ("leak", "leak-sensor-wet"): "leak-sensor-wet",
            },
        )
        fixed_ids = {recipe["id"] for recipe in HOME_RECIPES}
        for value in links.values():
            self.assertIn(value, fixed_ids)
        catalog = recipe_packs.catalog()
        catalog_links = {}
        for pack in catalog["packs"]:
            for recipe in pack["recipes"]:
                if "fixed_recipe" in recipe:
                    catalog_links[(pack["id"], recipe["id"])] = recipe["fixed_recipe"]
        self.assertEqual(catalog_links, links)
        away = recipe_packs.get_pack("away")
        self.assertTrue(all("fixed_recipe" not in r for r in away["recipes"]))
        self.assertIn("not a substitute for the Away gate", away["explanation"])

    def test_the_catalog_is_read_only_to_callers(self):
        first = recipe_packs.catalog()
        first["packs"][0]["title"] = "Mutated"
        first["packs"][0]["recipes"][0]["action"] = "Changed"
        again = recipe_packs.catalog()
        self.assertEqual(again["packs"][0]["title"], "Cabin")
        self.assertNotEqual(again["packs"][0]["recipes"][0]["action"], "Changed")
        pack = recipe_packs.get_pack("cabin")
        pack["prerequisites"].clear()
        self.assertTrue(recipe_packs.get_pack("cabin")["prerequisites"])

    def test_the_module_has_no_network_or_write_imports(self):
        source = (ROOT / "offgrid" / "recipe_packs.py").read_text(encoding="utf-8")
        self.assertNotIn("blueprint", source.lower())
        self.assertIn("raise offline minutes to 10 or more", source)
        self.assertIn("raise the freezer temperature above 8°F", source)
        for banned in (
            "urllib.request",
            "http.client",
            "socket.socket",
            "subprocess",
            "requests",
            "open(",
            "write_text",
            "mkdir",
        ):
            self.assertNotIn(banned, source)
        self.assertIn("never contacts Home", recipe_packs.PRIVACY_NOTE)
        self.assertIn("Nothing was sent to Home Assistant", recipe_packs.REHEARSAL_NOTE)


class RecipePackRehearsalTests(unittest.TestCase):
    def _outcomes(self, result):
        return {item["recipe_id"]: item for item in result["outcomes"]}

    def test_rehearsal_returns_no_writes_and_explains_every_check(self):
        result = recipe_packs.rehearse_pack("cabin", {})
        self.assertTrue(result["ok"])
        self.assertEqual(result["pack"]["id"], "cabin")
        self.assertEqual(result["writes"], [])
        self.assertTrue(result["nothing_changes"])
        self.assertIn("Nothing was sent to Home Assistant", result["note"])
        self.assertEqual(len(result["inputs"]), 3)
        for outcome in result["outcomes"]:
            self.assertTrue(outcome["checks"])
            for check in outcome["checks"]:
                self.assertTrue(check["check"])
                self.assertIsInstance(check["met"], bool)
            self.assertTrue(outcome["result"])
            self.assertTrue(outcome["explanation"])
        self.assertEqual(
            result["triggered"],
            sum(1 for item in result["outcomes"] if item["triggered"]),
        )

    def test_default_and_boundary_rehearsals_for_each_pack(self):
        cabin = self._outcomes(recipe_packs.rehearse_pack("cabin", {}))
        self.assertTrue(cabin["cabin-cold"]["triggered"])
        self.assertFalse(cabin["cabin-door"]["triggered"])
        warm = self._outcomes(
            recipe_packs.rehearse_pack(
                "cabin", {"temperature_f": 40, "cold_minutes": 15}
            )
        )
        self.assertFalse(warm["cabin-cold"]["triggered"])
        door = self._outcomes(
            recipe_packs.rehearse_pack("cabin", {"door_open_minutes": 10})
        )
        self.assertTrue(door["cabin-door"]["triggered"])

        solar = self._outcomes(recipe_packs.rehearse_pack("solar", {}))
        self.assertTrue(solar["solar-battery-low"]["triggered"])
        self.assertFalse(solar["solar-battery-critical"]["triggered"])
        critical = self._outcomes(
            recipe_packs.rehearse_pack(
                "solar",
                {
                    "battery_percent": 15,
                    "low_minutes": 12,
                    "critical_minutes": 5,
                },
            )
        )
        self.assertTrue(critical["solar-battery-low"]["triggered"])
        self.assertTrue(critical["solar-battery-critical"]["triggered"])
        high = self._outcomes(
            recipe_packs.rehearse_pack("solar", {"battery_percent": 41})
        )
        self.assertFalse(high["solar-battery-low"]["triggered"])
        only_level = self._outcomes(
            recipe_packs.rehearse_pack("solar", {"battery_percent": 15})
        )
        self.assertTrue(only_level["solar-battery-low"]["triggered"])
        self.assertTrue(only_level["solar-battery-critical"]["triggered"])

        well = self._outcomes(recipe_packs.rehearse_pack("well", {}))
        self.assertTrue(well["well-tank-low"]["triggered"])
        full = self._outcomes(
            recipe_packs.rehearse_pack("well", {"level_percent": 26})
        )
        self.assertFalse(full["well-tank-low"]["triggered"])

        freezer = self._outcomes(recipe_packs.rehearse_pack("freezer", {}))
        self.assertTrue(freezer["freezer-too-warm"]["triggered"])
        safe = self._outcomes(
            recipe_packs.rehearse_pack(
                "freezer", {"freezer_temp_f": 6, "warm_minutes": 12}
            )
        )
        self.assertFalse(safe["freezer-too-warm"]["triggered"])
        short = self._outcomes(
            recipe_packs.rehearse_pack(
                "freezer", {"freezer_temp_f": 10, "warm_minutes": 9}
            )
        )
        self.assertFalse(short["freezer-too-warm"]["triggered"])

        generator = self._outcomes(recipe_packs.rehearse_pack("generator", {}))
        self.assertTrue(generator["generator-fuel-low"]["triggered"])
        self.assertFalse(generator["generator-fuel-critical"]["triggered"])
        low = self._outcomes(
            recipe_packs.rehearse_pack(
                "generator",
                {
                    "fuel_percent": 8,
                    "low_minutes": 12,
                    "critical_minutes": 5,
                },
            )
        )
        self.assertTrue(low["generator-fuel-low"]["triggered"])
        self.assertTrue(low["generator-fuel-critical"]["triggered"])
        only_fuel = self._outcomes(
            recipe_packs.rehearse_pack("generator", {"fuel_percent": 8})
        )
        self.assertTrue(only_fuel["generator-fuel-low"]["triggered"])
        self.assertTrue(only_fuel["generator-fuel-critical"]["triggered"])

        leak = self._outcomes(recipe_packs.rehearse_pack("leak", {}))
        self.assertTrue(leak["leak-sensor-wet"]["triggered"])
        self.assertFalse(leak["leak-sensor-offline"]["triggered"])
        dry = self._outcomes(
            recipe_packs.rehearse_pack("leak", {"leak_wet": False})
        )
        self.assertFalse(dry["leak-sensor-wet"]["triggered"])
        offline = self._outcomes(
            recipe_packs.rehearse_pack(
                "leak",
                {
                    "leak_wet": False,
                    "sensor_online": False,
                    "offline_minutes": 10,
                },
            )
        )
        self.assertTrue(offline["leak-sensor-offline"]["triggered"])
        brief = self._outcomes(
            recipe_packs.rehearse_pack(
                "leak",
                {"leak_wet": False, "sensor_online": False, "offline_minutes": 9},
            )
        )
        self.assertFalse(brief["leak-sensor-offline"]["triggered"])

        away = self._outcomes(recipe_packs.rehearse_pack("away", {}))
        self.assertFalse(away["away-leak-alert"]["triggered"])
        self.assertFalse(away["away-freezer-alert"]["triggered"])
        self.assertTrue(away["away-sunset-light"]["triggered"])
        home = self._outcomes(
            recipe_packs.rehearse_pack("away", {"away": False})
        )
        self.assertFalse(home["away-sunset-light"]["triggered"])
        away_leak = self._outcomes(
            recipe_packs.rehearse_pack("away", {"leak_wet": True})
        )
        self.assertTrue(away_leak["away-leak-alert"]["triggered"])
        away_freezer = self._outcomes(
            recipe_packs.rehearse_pack(
                "away",
                {"freezer_temp_f": 10, "warm_minutes": 10},
            )
        )
        self.assertTrue(away_freezer["away-freezer-alert"]["triggered"])

    def test_rehearsal_accepts_string_numbers_and_bool_words(self):
        result = recipe_packs.rehearse_pack(
            "solar",
            {
                "battery_percent": "15",
                "low_minutes": "12",
                "critical_minutes": "5",
            },
        )
        outcomes = self._outcomes(result)
        self.assertTrue(outcomes["solar-battery-critical"]["triggered"])
        leak = recipe_packs.rehearse_pack(
            "leak",
            {"leak_wet": "no", "sensor_online": "off", "offline_minutes": "12"},
        )
        outcomes = self._outcomes(leak)
        self.assertFalse(outcomes["leak-sensor-wet"]["triggered"])
        self.assertTrue(outcomes["leak-sensor-offline"]["triggered"])

    def test_invalid_pack_inputs_are_refused_plainly(self):
        with self.assertRaises(recipe_packs.RecipePackError) as caught:
            recipe_packs.get_pack("attic")
        self.assertIn("unknown recipe pack", str(caught.exception))
        self.assertIn("cabin", str(caught.exception))
        with self.assertRaises(recipe_packs.RecipePackError) as caught:
            recipe_packs.rehearse_pack("cabin", ["temperature_f", 34])
        self.assertIn("object", str(caught.exception))
        with self.assertRaises(recipe_packs.RecipePackError) as caught:
            recipe_packs.rehearse_pack("cabin", {"attic": 1})
        self.assertIn("unknown rehearsal input", str(caught.exception))
        with self.assertRaises(recipe_packs.RecipePackError) as caught:
            recipe_packs.rehearse_pack("cabin", {"temperature_f": "warm"})
        self.assertIn("Indoor temperature must be a number", str(caught.exception))
        with self.assertRaises(recipe_packs.RecipePackError) as caught:
            recipe_packs.rehearse_pack("cabin", {"temperature_f": True})
        self.assertIn("must be a number", str(caught.exception))
        with self.assertRaises(recipe_packs.RecipePackError) as caught:
            recipe_packs.rehearse_pack("solar", {"battery_percent": 101})
        self.assertIn("Battery level must be between 0 and 100 %", str(caught.exception))
        with self.assertRaises(recipe_packs.RecipePackError) as caught:
            recipe_packs.rehearse_pack("leak", {"leak_wet": "maybe"})
        self.assertIn("must be true or false", str(caught.exception))
        with self.assertRaises(recipe_packs.RecipePackError) as caught:
            recipe_packs.rehearse_pack("cabin", {"temperature_f": float("nan")})
        self.assertIn("finite", str(caught.exception))
        too_many = {f"extra{i}": i for i in range(recipe_packs.MAX_INPUT_KEYS + 1)}
        with self.assertRaises(recipe_packs.RecipePackError) as caught:
            recipe_packs.rehearse_pack("cabin", too_many)
        self.assertIn("at most", str(caught.exception))


class RecipePackCliTests(unittest.TestCase):
    def test_list_and_show_commands(self):
        code, out, err = _run_cli("recipe-pack", "list")
        self.assertEqual(code, 0, err)
        for pack_id in PACK_IDS:
            self.assertIn(pack_id, out)
        self.assertIn("Nothing was sent to Home Assistant", out)
        code, out, err = _run_cli("recipe-pack", "list", "--json")
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual({row["id"] for row in payload["packs"]}, PACK_IDS)

        code, out, err = _run_cli("recipe-pack", "show", "cabin")
        self.assertEqual(code, 0, err)
        self.assertIn("Prerequisites:", out)
        self.assertIn("Safe defaults:", out)
        self.assertIn("Recipes:", out)
        self.assertIn("Rehearsal", out)
        self.assertIn("[required]", out)
        self.assertIn("[optional]", out)
        self.assertNotIn("Fixed Home card:", out)
        code, out, err = _run_cli("recipe-pack", "show", "freezer")
        self.assertEqual(code, 0, err)
        self.assertIn("Fixed Home card: freezer-too-warm", out)
        self.assertIn("never writes", out)
        code, out, err = _run_cli("recipe-pack", "show", "leak")
        self.assertEqual(code, 0, err)
        self.assertIn("Fixed Home card: leak-sensor-wet", out)
        code, out, err = _run_cli("recipe-pack", "show", "cabin", "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["id"], "cabin")

        code, out, err = _run_cli("recipe-pack", "show", "attic")
        self.assertEqual(code, 2)
        self.assertIn("unknown recipe pack", out)

    def test_rehearse_command_and_input_errors(self):
        code, out, err = _run_cli("recipe-pack", "rehearse", "freezer")
        self.assertEqual(code, 0, err)
        self.assertIn("WOULD TRIGGER", out)
        self.assertIn("Nothing was sent to Home Assistant", out)
        code, out, err = _run_cli(
            "recipe-pack",
            "rehearse",
            "freezer",
            "--input",
            "freezer_temp_f=6",
            "--input",
            "warm_minutes=12",
        )
        self.assertEqual(code, 0, err)
        self.assertIn("WOULD NOT TRIGGER", out)
        code, out, err = _run_cli(
            "recipe-pack",
            "rehearse",
            "solar",
            "--input",
            "battery_percent=15",
            "--input",
            "low_minutes=12",
            "--input",
            "critical_minutes=6",
            "--json",
        )
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual(result["triggered"], 2)
        self.assertEqual(result["writes"], [])

        code, out, err = _run_cli(
            "recipe-pack", "rehearse", "freezer", "--input", "bad"
        )
        self.assertEqual(code, 2)
        self.assertIn("KEY=VALUE", out)
        code, out, err = _run_cli(
            "recipe-pack", "rehearse", "cabin", "--input", "attic=1"
        )
        self.assertEqual(code, 2)
        self.assertIn("unknown rehearsal input", out)
        code, out, err = _run_cli(
            "recipe-pack", "rehearse", "solar", "--input", "battery_percent=101"
        )
        self.assertEqual(code, 2)
        self.assertIn("between 0 and 100", out)
        code, out, err = _run_cli("recipe-pack", "show")
        self.assertEqual(code, 2)
        self.assertIn("show needs a pack id", out)
        code, out, err = _run_cli("recipe-pack", "rehearse")
        self.assertEqual(code, 2)
        self.assertIn("rehearse needs a pack id", out)
        code, out, err = _run_cli(
            "recipe-pack", "rehearse", "cabin", "--input", "attic=1", "--json"
        )
        self.assertEqual(code, 2)
        self.assertFalse(json.loads(out)["ok"])

    def test_help_lists_the_recipe_pack_command(self):
        code, out, err = _run_cli()
        self.assertEqual(code, 0)
        self.assertIn("offgrid recipe-pack", out)


class RecipePackStudioTests(unittest.TestCase):
    def test_runner_exposes_catalog_and_rehearsal(self):
        catalog = StudioRunner.home_recipe_packs(None)
        self.assertEqual({item["id"] for item in catalog["packs"]}, PACK_IDS)
        result = StudioRunner.home_recipe_pack_rehearse(
            None, "leak", {"leak_wet": True}
        )
        self.assertEqual(result["triggered"], 1)
        self.assertEqual(result["writes"], [])
        with self.assertRaises(recipe_packs.RecipePackError):
            StudioRunner.home_recipe_pack_rehearse(None, "missing", {})

    def test_home_panel_and_assets_wire_the_pack_ui(self):
        index = (ROOT / "offgrid" / "web" / "index.html").read_text(encoding="utf-8")
        for marker in (
            'id="offgrid-home-packs"',
            'id="offgrid-home-pack-list"',
            'id="offgrid-home-pack-detail"',
            'id="offgrid-home-pack-status"',
            "Off-grid recipe packs",
            "rehearsed offline",
            "Packs are guides and rehearsals; they do not enable automations",
            "A rehearsal never changes Home Assistant.",
            "Show fixed Home card",
            "enabling or removing still happens only on the card",
        ):
            self.assertIn(marker, index)

        source = (ROOT / "offgrid" / "web" / "offgrid.js").read_text(
            encoding="utf-8"
        )
        for marker in (
            "loadHomePacks",
            "renderHomePackList",
            "renderPackDetail",
            "renderPackRehearsal",
            "rehearseActivePack",
            "/v1/offgrid/home/packs",
            "/v1/offgrid/home/packs/rehearse",
            "data-pack-open",
            "data-pack-rehearse",
            "data-pack-close",
            "does not enable automations",
            "openHomePack",
            "fixed_recipe",
            "data-pack-fixed-card",
            "showFixedHomeCard",
            "offgrid-recipe-target",
            "Use its Enable or Remove button",
            "the pack never writes",
        ):
            self.assertIn(marker, source)
        minimized = (ROOT / "offgrid" / "web" / "offgrid.min.js").read_text(
            encoding="utf-8"
        )
        self.assertLess(len(minimized), len(source))
        for marker in (
            "/v1/offgrid/home/packs",
            "/v1/offgrid/home/packs/rehearse",
            "data-pack-open",
            "data-pack-rehearse",
            "data-pack-fixed-card",
            "fixed_recipe",
            "offgrid-recipe-target",
        ):
            self.assertIn(marker, minimized)

        css = (ROOT / "offgrid" / "web" / "offgrid.css").read_text(encoding="utf-8")
        minimized_css = (ROOT / "offgrid" / "web" / "offgrid.min.css").read_text(
            encoding="utf-8"
        )
        self.assertLess(len(minimized_css), len(css))
        for marker in (
            "offgrid-home-packs",
            "offgrid-pack-detail",
            "offgrid-pack-outcome",
            "offgrid-pack-triggered",
            "offgrid-recipe-target",
            "offgrid-pack-fixed",
        ):
            self.assertIn(marker, css)
            self.assertIn(marker, minimized_css)


if __name__ == "__main__":
    unittest.main()
