"""Tests for the Community Fridge/Freezer Commons (offgrid.field_commons)."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from offgrid import field_commons
from offgrid.field_commons import FoodCommons, CommonsError, CommonsRefused


def _run(argv):
    parser = argparse.ArgumentParser(prog="offgrid commons")
    field_commons.add_arguments(parser)
    args = parser.parse_args(list(argv))
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = field_commons.handle_cli(args)
    return code, out.getvalue(), err.getvalue()


class CommonsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "ws"
        self.root.mkdir()
        self.now = [1_800_000_000.0]
        self.clock = lambda: self.now[0]
        self.commons = FoodCommons(self.root, clock=self.clock)
        self.fridge = self.commons.add_unit("Hall fridge", "fridge", location="kitchen")
        self.freezer = self.commons.add_unit("Chest freezer", "freezer")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _assert_block_complete(self, block, source_ids=()):
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(block.get(key), key)
        self.assertTrue(block["sources"])
        for source in block["sources"]:
            self.assertIn("https://", source["url"])
        found = {source["id"] for source in block["sources"]}
        for source_id in source_ids:
            self.assertIn(source_id, found)

    def test_add_units_and_invalid_kind(self) -> None:
        units = self.commons.list_units()
        self.assertEqual([unit["name"] for unit in units], ["Hall fridge", "Chest freezer"])
        self.assertEqual(self.commons.show_unit(self.fridge["id"])["kind"], "fridge")
        self.assertEqual(self.commons.show_unit("Hall fridge")["id"], self.fridge["id"])
        with self.assertRaises(CommonsError):
            self.commons.add_unit("Bad", "oven")
        with self.assertRaises(CommonsError):
            self.commons.add_unit("", "fridge")

    def test_fridge_safe_and_warning_temperature(self) -> None:
        safe = self.commons.log_temp(self.fridge["id"], 38.0, at="2026-01-01T08:00:00Z")
        self.assertEqual(safe["status"], "safe")
        self.assertEqual(safe["alerts"], [])
        self.assertEqual(safe["unit"]["last_temp_f"], 38.0)
        warm = self.commons.log_temp(
            self.fridge["id"], 42.0, at="2026-01-01T09:00:00Z", door_open_minutes=30
        )
        self.assertEqual(warm["status"], "warning")
        self.assertEqual(len(warm["alerts"]), 1)
        alert = warm["alerts"][0]
        self.assertEqual(alert["level"], "warning")
        self.assertEqual(alert["safe_limit_f"], 40.0)
        self._assert_block_complete(alert, ("fsis-food-safety", "ready-power-outages"))
        self.assertIn("40 F", alert["why"])
        self.assertIn("2 hours", alert["why"])
        self.assertTrue(warm["unit"]["last_temp_at"])

    def test_fridge_warning_becomes_critical_after_door_open_two_hours(self) -> None:
        result = self.commons.log_temp(
            self.fridge["id"], 45.0, at="2026-01-01T09:00:00Z", door_open_minutes=150
        )
        self.assertEqual(result["status"], "critical")
        self.assertEqual(result["alerts"][0]["level"], "critical")
        self._assert_block_complete(result["alerts"][0], ("fsis-food-safety",))

    def test_freezer_warning_and_pantry_not_applicable(self) -> None:
        cold = self.commons.log_temp(self.freezer["id"], -5.0, at="2026-01-01T08:00:00Z")
        self.assertEqual(cold["status"], "safe")
        warm = self.commons.log_temp(self.freezer["id"], 5.0, at="2026-01-01T09:00:00Z")
        self.assertEqual(warm["status"], "warning")
        self.assertEqual(warm["alerts"][0]["safe_limit_f"], 0.0)
        self._assert_block_complete(warm["alerts"][0], ("fsis-food-safety",))
        pantry = self.commons.add_unit("Dry shelf", "pantry")
        result = self.commons.log_temp(pantry["id"], 70.0)
        self.assertEqual(result["status"], "not_applicable")
        self.assertEqual(result["alerts"], [])

    def test_invalid_temperature_refused(self) -> None:
        for value in ("hot", float("nan"), 200, -100, True):
            with self.subTest(value=value):
                with self.assertRaises(CommonsError):
                    self.commons.log_temp(self.fridge["id"], value)
        with self.assertRaises(CommonsError):
            self.commons.log_temp("missing", 38.0)

    def test_fridge_power_out_five_hours_exceeds_safe_window(self) -> None:
        self.commons.log_power_out(self.fridge["id"], at="2026-01-01T00:00:00Z")
        result = self.commons.log_power_back(self.fridge["id"], at="2026-01-01T05:00:00Z")
        self.assertAlmostEqual(result["hours"], 5.0)
        self.assertEqual(result["safe_window_hours"], 4.0)
        self.assertFalse(result["within_window"])
        alert = result["alert"]
        self.assertIsNotNone(alert)
        self.assertEqual(alert["level"], "critical")
        self.assertIn("4 hour", alert["message"])
        self._assert_block_complete(alert, ("fsis-food-safety", "ready-power-outages"))
        self.assertEqual(result["unit"]["power_out_since"], "")

    def test_freezer_full_and_half_windows(self) -> None:
        full_back = self.commons.log_power_back(self.freezer["id"], hours=30, full=True)
        self.assertEqual(full_back["safe_window_hours"], 48.0)
        self.assertTrue(full_back["within_window"])
        self.assertIsNone(full_back["alert"])
        half_back = self.commons.log_power_back(self.freezer["id"], hours=30, full=False)
        self.assertEqual(half_back["safe_window_hours"], 24.0)
        self.assertFalse(half_back["within_window"])
        self.assertIsNotNone(half_back["alert"])
        self.assertIn("24 hour", half_back["alert"]["message"])
        self._assert_block_complete(half_back["alert"], ("fsis-food-safety",))

    def test_power_back_uses_clock_when_no_hours_or_at(self) -> None:
        self.commons.log_power_out(self.fridge["id"], at="2026-01-01T00:00:00Z")
        self.now[0] = 1_767_244_200.0  # 2026-01-01T05:10:00Z
        result = self.commons.log_power_back(self.fridge["id"])
        self.assertGreater(result["hours"], 4.0)
        self.assertFalse(result["within_window"])

    def test_power_back_needs_start_or_hours(self) -> None:
        with self.assertRaises(CommonsError):
            self.commons.log_power_back(self.fridge["id"])
        with self.assertRaises(CommonsError):
            self.commons.log_power_out(self.fridge["id"], at="2026-01-01T00:00:00Z")
            self.commons.log_power_out(self.fridge["id"], at="2026-01-01T01:00:00Z")

    def test_add_item_take_reduces_and_keeps_claim_history(self) -> None:
        item = self.commons.add_item(
            self.fridge["id"],
            "Milk",
            4,
            unit_label="liters",
            owner="Sam",
            use_by="2026-01-05",
            note="unopened",
        )
        self.assertEqual(item["quantity"], 4.0)
        self.assertNotIn("price", json.dumps(item).lower())
        result = self.commons.take_item(item["id"], "Alex", 1.5, note="for coffee")
        self.assertEqual(result["item"]["quantity"], 2.5)
        self.assertEqual(result["claim"]["who"], "Alex")
        self.assertEqual(result["claim"]["quantity"], 1.5)
        self.assertNotIn("price", json.dumps(result).lower())
        self.assertEqual(self.commons.show_item(item["id"])["quantity"], 2.5)
        with self.assertRaises(CommonsRefused):
            self.commons.take_item(item["id"], "Jo", 10)
        self.assertEqual(self.commons.show_item(item["id"])["quantity"], 2.5)
        with self.assertRaises(CommonsError):
            self.commons.take_item(item["id"], "", 1)
        listed = self.commons.list_items(self.fridge["id"])
        self.assertEqual(len(listed), 1)
        status = self.commons.status()
        self.assertEqual(status["claims"], 1)
        self.assertEqual(status["items_available"], 1)

    def test_food_safety_claims_and_sources(self) -> None:
        block = self.commons.safety()
        self._assert_block_complete(block, ("fsis-food-safety", "ready-power-outages"))
        combined = " ".join(
            str(block[key]) for key in ("why", "recognize", "safe_procedure", "stop_and_get_help")
        )
        for needle in ("40 F", "0 F", "4 hours", "48 hours", "24 hours", "2 hours", "throw it out"):
            self.assertIn(needle, combined)
        self.assertIn("Food Safety", block["sources"][0]["publisher"])
        self.assertIn("does not inspect food", field_commons.LIMITS.lower())
        self.assertIn("not", field_commons.FOOD_SAFETY_NOTE.lower())

    def test_persistence_across_instances(self) -> None:
        item = self.commons.add_item(self.fridge["id"], "Soup", 3)
        self.commons.take_item(item["id"], "Alex", 1)
        fresh = FoodCommons(self.root, clock=self.clock)
        self.assertEqual(len(fresh.list_units()), 2)
        self.assertEqual(fresh.show_item(item["id"])["quantity"], 2.0)
        self.assertEqual(fresh.status()["claims"], 1)

    def test_cli_json_flow(self) -> None:
        code, out, _ = _run(["unit-add", "--name", "Hall fridge", "--kind", "fridge", "--json", "--workspace", str(self.root)])
        self.assertEqual(code, 0, out)
        unit = json.loads(out)
        unit_id = unit["id"]
        code, out, _ = _run(
            ["item-add", "--unit", unit_id, "--name", "Milk", "--quantity", "4", "--json", "--workspace", str(self.root)]
        )
        self.assertEqual(code, 0, out)
        item_id = json.loads(out)["id"]
        code, out, _ = _run(["temp", "--unit", unit_id, "--temp", "42", "--json", "--workspace", str(self.root)])
        self.assertEqual(code, 1, out)
        data = json.loads(out)
        self.assertFalse(data["ok"])
        self.assertTrue(data["alerts"])
        code, out, _ = _run(
            ["power-out", "--unit", unit_id, "--at", "2026-01-01T00:00:00Z", "--json", "--workspace", str(self.root)]
        )
        self.assertEqual(code, 0, out)
        code, out, _ = _run(
            ["power-back", "--unit", unit_id, "--at", "2026-01-01T05:00:00Z", "--json", "--workspace", str(self.root)]
        )
        self.assertEqual(code, 1, out)
        self.assertFalse(json.loads(out)["within_window"])
        code, out, _ = _run(
            ["take", item_id, "--who", "Alex", "--quantity", "1", "--json", "--workspace", str(self.root)]
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["item"]["quantity"], 3.0)
        code, out, _ = _run(["item-show", item_id, "--json", "--workspace", str(self.root)])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["quantity"], 3.0)
        code, out, _ = _run(["status", "--json", "--workspace", str(self.root)])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["claims"], 1)
        code, out, _ = _run(["take", item_id, "--who", "Jo", "--quantity", "99", "--json", "--workspace", str(self.root)])
        self.assertEqual(code, 2, out)
        code, out, _ = _run(["safety", "--json", "--workspace", str(self.root)])
        self.assertEqual(code, 0, out)
        self.assertIn("throw it out", out.lower())

    def test_no_network_imports(self) -> None:
        root = Path(__file__).resolve().parent.parent
        text = (root / "offgrid" / "field_commons.py").read_text(encoding="utf-8")
        for needle in (
            "import urllib",
            "import requests",
            "import socket",
            "import http.client",
            "from urllib",
            "from http",
        ):
            self.assertNotIn(needle, text)


if __name__ == "__main__":
    unittest.main()
