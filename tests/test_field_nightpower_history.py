"""Tests for night-power plan history and current-plan comparison."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from offgrid import cli, field_nightpower
from offgrid.field_nightpower import NightPowerPlanner


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class NightPowerHistoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.now = [1_800_000_000.0]

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _clock(self) -> float:
        return self.now[0]

    def _planner(self) -> NightPowerPlanner:
        return NightPowerPlanner(self.root, clock=self._clock)

    def _seed(self, planner: NightPowerPlanner, *, budget: float = 500) -> dict:
        medical = planner.add_load("Medical device", watts="100", priority="critical", hours="8")["load"]
        fridge = planner.add_load("Fridge", watts="300", priority="comfort", hours="8")["load"]
        heater = planner.add_load("Space heater", watts="200", priority="deferrable", hours="4")["load"]
        planner.enable_mode(start="22:00", end="06:00", budget_watts=budget, consent=True)
        return {"medical": medical, "fridge": fridge, "heater": heater}

    def test_plan_saves_snapshot_and_history_shows_current_fit(self) -> None:
        planner = self._planner()
        loads = self._seed(planner)
        self.now[0] += 60
        plan1 = planner.plan(at="23:00")
        self.assertTrue(plan1["history_saved"])
        self.assertEqual(plan1["history_count"], 1)
        self.assertEqual(plan1["history_cap"], field_nightpower.MAX_PLAN_HISTORY)
        self.assertTrue(plan1["in_night_window"])
        self.assertTrue(plan1["fits"])
        self.assertFalse(plan1["hardware_control"])
        self.assertEqual(
            [row["name"] for row in plan1["selected"]], ["Medical device", "Fridge"]
        )
        self.assertEqual([row["name"] for row in plan1["deferred"]], ["Space heater"])

        history = planner.history(at="23:00")
        self.assertTrue(history["ok"])
        self.assertEqual(history["history_count"], 1)
        self.assertEqual(len(history["history"]), 1)
        self.assertTrue(history["latest_matches_current"])
        self.assertFalse(history["current_changed"])
        self.assertEqual(history["changes"], [])
        self.assertEqual(history["current_fits"], True)
        self.assertFalse(history["hardware_control"])
        self.assertIn("no circuit", history["note"].lower())
        snapshot = history["history"][0]
        self.assertEqual(snapshot["at_minutes"], 23 * 60)
        self.assertTrue(snapshot["mode_enabled"])
        self.assertEqual(snapshot["budget_watts"], 500.0)
        self.assertEqual(snapshot["selected_watts"], 400.0)
        self.assertEqual(snapshot["critical_watts"], 100.0)
        self.assertEqual(snapshot["estimated_energy_wh"], 3200.0)
        self.assertEqual(
            [row["id"] for row in snapshot["selected"]],
            [loads["medical"]["id"], loads["fridge"]["id"]],
        )
        self.assertEqual(snapshot["deferred"][0]["id"], loads["heater"]["id"])
        self.assertEqual(snapshot["loads_signature"][1]["id"], loads["fridge"]["id"])
        self.assertEqual(snapshot["loads_signature"][1]["watts"], 300.0)

        # A second plan after a budget change records a new snapshot, newest first.
        self.now[0] += 60
        planner.enable_mode(start="22:00", end="06:00", budget_watts=350, consent=True)
        plan2 = planner.plan(at="23:00")
        self.assertTrue(plan2["history_saved"])
        self.assertEqual(plan2["history_count"], 2)
        self.assertEqual(plan2["selected_watts"], 300.0)
        self.assertEqual([row["name"] for row in plan2["selected"]], ["Medical device", "Space heater"])
        self.assertEqual([row["name"] for row in plan2["deferred"]], ["Fridge"])
        self.assertTrue(plan2["fits"])
        history = planner.history(at="23:00")
        self.assertEqual(history["history_count"], 2)
        self.assertEqual(history["history"][0]["budget_watts"], 350.0)
        self.assertEqual(history["history"][1]["budget_watts"], 500.0)
        self.assertEqual(history["history"][0]["selected_watts"], 300.0)
        self.assertEqual(history["history"][1]["selected_watts"], 400.0)
        self.assertTrue(history["latest_matches_current"])
        self.assertEqual(history["current_compare_at"], "23:00")
        self.assertEqual(history["current_selected_watts"], 300.0)

        # Disabling a load changes the current plan and is shown as a mismatch.
        planner.disable_load(loads["fridge"]["id"])
        history = planner.history(at="23:00")
        self.assertFalse(history["latest_matches_current"])
        self.assertTrue(history["current_changed"])
        self.assertIn("loads", history["changes"])
        self.assertEqual(history["history"][0]["deferred"][0]["name"], "Fridge")
        self.assertEqual(
            [row["name"] for row in history["current_selected"]],
            ["Medical device", "Space heater"],
        )

    def test_history_detects_watts_change_and_persists_across_instances(self) -> None:
        planner = self._planner()
        loads = self._seed(planner)
        self.now[0] += 60
        planner.plan(at="23:00")
        self.assertTrue(planner.history(at="23:00")["latest_matches_current"])

        state_path = self.root / ".offgrid" / "field" / "nightpower.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        for row in state["loads"]:
            if row["id"] == loads["fridge"]["id"]:
                row["watts"] = 250.0
        state_path.write_text(json.dumps(state), encoding="utf-8")

        persisted = self._planner()
        history = persisted.history(at="23:00")
        self.assertEqual(history["history_count"], 1)
        self.assertFalse(history["latest_matches_current"])
        self.assertIn("loads", history["changes"])
        self.assertEqual(history["current_selected_watts"], 350.0)
        self.assertEqual(history["history"][0]["selected_watts"], 400.0)
        self.assertEqual(persisted.status()["history_count"], 1)

        self.now[0] += 60
        plan = persisted.plan(at="23:00")
        self.assertTrue(plan["history_saved"])
        history = persisted.history(at="23:00")
        self.assertEqual(history["history_count"], 2)
        self.assertEqual(history["history"][0]["selected_watts"], 350.0)
        self.assertTrue(history["latest_matches_current"])

    def test_over_budget_plan_false_and_mode_off_not_applicable(self) -> None:
        planner = self._planner()
        planner.add_load("Oxygen concentrator", watts="600", priority="critical", hours="8")
        planner.enable_mode(start="22:00", end="06:00", budget_watts=500, consent=True)
        plan = planner.plan(at="23:00")
        self.assertFalse(plan["fits"])
        self.assertIn("exceed the night budget", plan["fits_note"])
        self.assertEqual(plan["selected_watts"], 600.0)
        self.assertTrue(any("Critical loads" in item for item in plan["warnings"]))
        history = planner.history(at="23:00")
        self.assertFalse(history["current_fits"])
        self.assertFalse(history["history"][0]["fits"])
        self.assertIn("exceed the night budget", history["history"][0]["fits_note"])

        planner.disable_mode()
        history = planner.history(at="23:00")
        self.assertIsNone(history["current_fits"])
        self.assertIn("Night mode is off", history["current_fits_note"])
        self.assertIn("night window or mode", history["changes"])
        self.assertTrue(history["current_changed"])
        # The old snapshot keeps what was true when it was saved.
        self.assertFalse(history["history"][0]["fits"])

    def test_cap_skips_saving_without_deleting_or_trimming(self) -> None:
        planner = self._planner()
        self._seed(planner)
        with mock.patch.object(field_nightpower, "MAX_PLAN_HISTORY", 2):
            self.now[0] += 60
            first = planner.plan(at="23:00")
            self.now[0] += 60
            second = planner.plan(at="12:00")
            self.assertTrue(first["history_saved"])
            self.assertTrue(second["history_saved"])
            before = json.loads(
                (self.root / ".offgrid" / "field" / "nightpower.json").read_text(encoding="utf-8")
            )["history"]
            self.assertEqual(len(before), 2)
            self.assertEqual(before[0]["in_night_window"], True)
            self.assertEqual(before[1]["in_night_window"], False)

            self.now[0] += 60
            third = planner.plan(at="23:00")
            self.assertFalse(third["history_saved"])
            self.assertEqual(third["history_count"], 2)
            self.assertEqual(third["history_cap"], 2)
            self.assertIn("Plan history is full", " ".join(third["warnings"]))
            self.assertIn("no saved plans were deleted", " ".join(third["warnings"]))
            self.assertIn("nothing in history was deleted", third["history_note"].lower())
            self.assertTrue(third["ok"])
            self.assertEqual(third["selected_watts"], 400.0)
            after = json.loads(
                (self.root / ".offgrid" / "field" / "nightpower.json").read_text(encoding="utf-8")
            )["history"]
            self.assertEqual(after, before)
            history = planner.history(at="12:00")
            self.assertEqual(history["history_count"], 2)
            self.assertEqual(history["max_history"], 2)
            self.assertEqual(history["history"][0]["at_minutes"], 12 * 60)

    def test_cli_plan_history_json_and_text(self) -> None:
        ws = str(self.root)
        code, out, _ = _run(
            [
                "night-power", "load-add", "Medical device", "--watts", "100",
                "--priority", "critical", "--workspace", ws, "--json",
            ]
        )
        self.assertEqual(code, 0, out)
        code, out, _ = _run(
            [
                "night-power", "load-add", "Fridge", "--watts", "300",
                "--priority", "comfort", "--workspace", ws, "--json",
            ]
        )
        self.assertEqual(code, 0, out)
        code, out, _ = _run(
            [
                "night-power", "mode-enable", "--start", "22:00", "--end", "06:00",
                "--budget-watts", "500", "--consent", "--workspace", ws, "--json",
            ]
        )
        self.assertEqual(code, 0, out)
        code, out, _ = _run(
            ["night-power", "plan", "--at", "23:00", "--workspace", ws, "--json"]
        )
        self.assertEqual(code, 0, out)
        plan = json.loads(out)
        self.assertTrue(plan["history_saved"])
        self.assertEqual(plan["history_count"], 1)

        code, out, _ = _run(
            ["night-power", "history", "--at", "23:00", "--workspace", ws, "--json"]
        )
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertTrue(data["ok"])
        self.assertEqual(data["history_count"], 1)
        self.assertTrue(data["latest_matches_current"])
        self.assertEqual(data["current_compare_at"], "23:00")
        self.assertEqual(data["history"][0]["selected_watts"], 400.0)
        self.assertEqual(data["safety"]["stop_and_get_help"], field_nightpower.SAFETY["stop_and_get_help"])

        code, out, _ = _run(["night-power", "history", "--at", "23:00", "--workspace", ws])
        self.assertEqual(code, 0, out)
        self.assertIn("saved plan history", out.lower())
        self.assertIn("Current plan at 23:00", out)
        self.assertIn("Saved plans: 1 of", out)
        self.assertIn("Latest saved plan matches", out)
        self.assertIn("Medical device", out)
        self.assertIn("no circuit", out.lower())
        self.assertIn("does not control", out.lower())

        code, out, _ = _run(["night-power", "status", "--workspace", ws, "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["history_count"], 1)

    def test_current_time_outside_saved_window_is_reported_honestly(self) -> None:
        planner = self._planner()
        self._seed(planner)
        planner.plan(at="23:00")
        history = planner.history(at="12:00")
        self.assertEqual(history["current_compare_at"], "12:00")
        self.assertFalse(history["current_in_night_window"])
        self.assertFalse(history["latest_matches_current"])
        self.assertTrue(history["current_changed"])
        self.assertIn("night window at current time", history["changes"])
        self.assertEqual(history["current_selected_watts"], 100.0)
        self.assertEqual([row["name"] for row in history["current_selected"]], ["Medical device"])
        self.assertTrue(any("outside the night window" in item for item in history["current_warnings"]))
        text = planner.format_history(history)
        self.assertIn("Current plan at 12:00", text)
        self.assertIn("In night window at 12:00: no", text)
        self.assertIn("night window at current time", text)
        # At the saved plan's own time in the window it still matches.
        same = planner.history(at="23:00")
        self.assertTrue(same["latest_matches_current"])
        self.assertEqual(same["current_selected_watts"], 400.0)
        self.assertEqual(same["changes"], [])
        # With no --at, history uses the real local time, not the saved time.
        default = planner.history()
        self.assertRegex(default["current_compare_at"], r"^\d{2}:\d{2}$")
        self.assertEqual(default["current_at_minutes"], field_nightpower._minutes(default["current_compare_at"]))

    def test_empty_history_text(self) -> None:
        planner = self._planner()
        data = planner.history()
        self.assertTrue(data["ok"])
        self.assertEqual(data["history_count"], 0)
        self.assertFalse(data["latest_matches_current"])
        self.assertFalse(data["current_changed"])
        text = planner.format_history(data)
        self.assertIn("No night power plans are saved yet", text)
        self.assertIn("no active budget check", text.lower())


if __name__ == "__main__":
    unittest.main()
