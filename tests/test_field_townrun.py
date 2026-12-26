"""Tests for the Town Run Optimizer local errand planner."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from offgrid import field_sources
from offgrid.field_townrun import (
    DEFAULT_MINUTES_PER_UNIT,
    DISTANCE_NOTE,
    LIMITS,
    PLAN_NOTE,
    SOURCE_IDS,
    TownRunError,
    TownRunPlanner,
    add_arguments,
    handle_cli,
    safety_block,
)


def _run(argv, root):
    parser = argparse.ArgumentParser(prog="offgrid town-run")
    add_arguments(parser)
    args = parser.parse_args(list(argv) + ["--workspace", str(root)])
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
        code = handle_cli(args)
    return code, out.getvalue(), err.getvalue()


class TownRunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.planner = TownRunPlanner(self.root)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _stop(self, name, **kwargs):
        return self.planner.add_stop(name, **kwargs)

    # -- home and stops ---------------------------------------------------
    def test_set_home_and_stop_management(self) -> None:
        home = self.planner.set_home("Cabin", x=1, y=2, note="gate")
        self.assertTrue(home["set"])
        self.assertEqual(home["x"], 1.0)
        self.assertEqual(home["y"], 2.0)
        self.assertTrue(self.planner.status()["configured"])

        stop = self._stop(
            "Hardware",
            x=3,
            y=4,
            side="east",
            priority=4,
            minutes=15,
            window_open="09:00",
            window_close="12:00",
            note="nails",
        )
        self.assertTrue(stop["id"])
        self.assertEqual(stop["priority"], 4)
        self.assertEqual(stop["window_open"], "09:00")
        self.assertFalse(stop["done"])
        self.assertEqual(len(self.planner.list_stops()), 1)
        self.assertEqual(self.planner.show_stop(stop["id"])["name"], "Hardware")
        self.assertEqual(self.planner.show_stop("hardware")["id"], stop["id"])

        reopened = self.planner.mark_done(stop["id"], done=True)
        self.assertTrue(reopened["done"])
        self.assertFalse(self.planner.mark_done(stop["id"], done=False)["done"])

        fresh = TownRunPlanner(self.root)
        self.assertEqual(fresh.status()["home"]["name"], "Cabin")
        self.assertEqual(fresh.list_stops()[0]["name"], "Hardware")
        self.assertTrue(fresh.status()["configured"])

    def test_stop_validation(self) -> None:
        with self.assertRaises(TownRunError):
            self._stop("   ")
        with self.assertRaises(TownRunError):
            self._stop("Bad", x=1)
        with self.assertRaises(TownRunError):
            self._stop("Bad", y=2)
        with self.assertRaises(TownRunError):
            self._stop("Bad", x=float("nan"), y=0)
        with self.assertRaises(TownRunError):
            self._stop("Bad", priority=0)
        with self.assertRaises(TownRunError):
            self._stop("Bad", priority=6)
        with self.assertRaises(TownRunError):
            self._stop("Bad", minutes=0)
        with self.assertRaises(TownRunError):
            self._stop("Bad", minutes=300)
        with self.assertRaises(TownRunError):
            self._stop("Bad", window_open="09:00")
        with self.assertRaises(TownRunError):
            self._stop("Bad", window_open="25:00", window_close="26:00")
        with self.assertRaises(TownRunError):
            self._stop("Bad", window_open="12:00", window_close="09:00")
        with self.assertRaises(TownRunError):
            self._stop("Bad", window_open="09:00", window_close="09:00")
        with self.assertRaises(TownRunError):
            self.planner.show_stop("missing")
        with self.assertRaises(TownRunError):
            self.planner.set_home("Home", x=2000, y=0)

    # -- plan order and math ---------------------------------------------
    def test_nearest_neighbor_order_and_math(self) -> None:
        self.planner.set_home("Home", x=0, y=0)
        self._stop("A", x=1, y=0)
        self._stop("B", x=3, y=0)
        self._stop("C", x=3, y=4)
        self._stop("D", x=0, y=4)
        plan = self.planner.plan(start_time="09:00")
        names = [item["name"] for item in plan["ordered"]]
        self.assertEqual(names, ["A", "B", "C", "D"])
        distances = [item["distance_from_previous"] for item in plan["ordered"]]
        self.assertEqual(distances, [1.0, 2.0, 4.0, 3.0])
        self.assertEqual(plan["total_distance_units"], 10.0)
        # 10 grid units * 2 min/unit + 4 stops * 10 min = 60 min.
        self.assertEqual(plan["total_minutes"], 60.0)
        self.assertEqual(plan["finished_at"], "10:00")
        self.assertEqual(plan["ordered"][0]["arrival"], "09:02")
        self.assertEqual(plan["ordered"][0]["departure"], "09:12")
        self.assertTrue(plan["heuristic"])
        self.assertIn("not a road route", plan["note"].lower())
        self.assertEqual(plan["distance_note"], DISTANCE_NOTE)
        self.assertEqual(plan["limits"], LIMITS)
        self.assertEqual(plan["start_location"], "Home")
        self.assertEqual(self.planner.status()["last_plan"]["ordered"], [item["stop_id"] for item in plan["ordered"]])

    def test_minutes_per_unit_changes_time_estimate(self) -> None:
        self.planner.set_home("Home", x=0, y=0)
        self._stop("Far", x=2, y=0, minutes=5)
        fast = self.planner.plan(minutes_per_unit=1.0)
        slow = self.planner.plan(minutes_per_unit=4.0)
        self.assertEqual(fast["total_minutes"], 7.0)
        self.assertEqual(slow["total_minutes"], 13.0)
        self.assertEqual(fast["ordered"][0]["arrival"], "09:02")
        self.assertEqual(slow["ordered"][0]["arrival"], "09:08")
        with self.assertRaises(TownRunError):
            self.planner.plan(minutes_per_unit=0)
        with self.assertRaises(TownRunError):
            self.planner.plan(minutes_per_unit=100)

    def test_priority_breaks_close_choices(self) -> None:
        self.planner.set_home("Home", x=0, y=0)
        self._stop("Low", x=2.0, y=0, priority=1)
        self._stop("High", x=2.2, y=0, priority=5)
        plan = self.planner.plan()
        self.assertEqual([item["name"] for item in plan["ordered"]], ["High", "Low"])

    def test_windows_are_respected_and_closed_windows_unscheduled(self) -> None:
        self.planner.set_home("Home", x=0, y=0)
        self._stop("Far", x=10, y=0, window_open="09:00", window_close="09:10")
        self._stop("Close", x=1.5, y=0, window_open="09:00", window_close="09:30")
        self._stop("Any", x=1.0, y=0)
        plan = self.planner.plan(start_time="09:00")
        names = [item["name"] for item in plan["ordered"]]
        self.assertEqual(names[0], "Close")
        reasons = {row["name"]: row["reason"] for row in plan["unscheduled"]}
        self.assertIn("Far", reasons)
        self.assertIn("time window", reasons["Far"].lower())

    def test_window_must_cover_service_end_not_only_start(self) -> None:
        self.planner.set_home("Home", x=0, y=0)
        self._stop("Window too short", x=1.0, y=0, minutes=30, window_open="09:00", window_close="09:10")
        plan = self.planner.plan(start_time="09:00")
        self.assertEqual(plan["ordered"], [])
        self.assertEqual(plan["unscheduled"][0]["name"], "Window too short")
        self.assertIn("time window", plan["unscheduled"][0]["reason"].lower())

    def test_open_later_stop_is_delayed_when_another_stop_is_possible(self) -> None:
        self.planner.set_home("Home", x=0, y=0)
        self._stop("Late", x=0.5, y=0, window_open="11:00", window_close="12:00")
        self._stop("Early", x=1.0, y=0)
        plan = self.planner.plan(start_time="09:00")
        self.assertEqual([item["name"] for item in plan["ordered"]], ["Early", "Late"])
        late = plan["ordered"][1]
        self.assertGreater(late["wait_minutes"], 60)
        self.assertEqual(late["arrival"], "09:13")
        self.assertEqual(late["wait_minutes"], 107.0)
        self.assertEqual(late["departure"], "11:10")
        self.assertEqual(plan["total_minutes"], 130.0)

    def test_no_windows_option_ignores_time_windows(self) -> None:
        self.planner.set_home("Home", x=0, y=0)
        self._stop("Far", x=10, y=0, window_open="09:00", window_close="09:10")
        plan = self.planner.plan(start_time="09:00", respect_windows=False)
        self.assertEqual([item["name"] for item in plan["ordered"]], ["Far"])
        self.assertEqual(plan["unscheduled"], [])

    def test_max_minutes_limits_plan(self) -> None:
        self.planner.set_home("Home", x=0, y=0)
        self._stop("A", x=1, y=0, minutes=5)
        self._stop("B", x=2, y=0, minutes=5)
        self._stop("C", x=3, y=0, minutes=5)
        plan = self.planner.plan(start_time="09:00", max_minutes=10)
        self.assertEqual([item["name"] for item in plan["ordered"]], ["A"])
        self.assertLessEqual(plan["total_minutes"], 10)
        self.assertEqual(len(plan["unscheduled"]), 2)
        for row in plan["unscheduled"]:
            self.assertIn("maximum minutes", row["reason"].lower())
        with self.assertRaises(TownRunError):
            self.planner.plan(max_minutes=0)
        with self.assertRaises(TownRunError):
            self.planner.plan(max_minutes=2000)
        with self.assertRaises(TownRunError):
            self.planner.plan(start_time="9:00")

    def test_done_stops_are_left_out_of_next_plan(self) -> None:
        self.planner.set_home("Home", x=0, y=0)
        first = self._stop("A", x=1, y=0)
        self._stop("B", x=2, y=0)
        plan = self.planner.plan()
        self.assertEqual([item["name"] for item in plan["ordered"]], ["A", "B"])
        self.planner.mark_done(first["id"], done=True)
        plan = self.planner.plan()
        self.assertEqual([item["name"] for item in plan["ordered"]], ["B"])
        self.planner.mark_done(first["id"], done=False)
        plan = self.planner.plan()
        self.assertEqual([item["name"] for item in plan["ordered"]], ["A", "B"])
        self.assertEqual(self.planner.status()["undone"], 2)

    def test_stop_without_position_has_no_travel_estimate(self) -> None:
        self.planner.set_home("Home", x=0, y=0)
        self._stop("NoPos", priority=3)
        self._stop("Here", x=1, y=0)
        plan = self.planner.plan()
        self.assertEqual([item["name"] for item in plan["ordered"]], ["Here", "NoPos"])
        no_pos = plan["ordered"][1]
        self.assertIsNone(no_pos["distance_from_previous"])
        self.assertFalse(no_pos["distance_known"])
        self.assertEqual(no_pos["travel_minutes"], 0.0)
        self.assertIn("No position entered", no_pos["note"])
        self.assertEqual(plan["total_distance_units"], 1.0)
        self.assertIn("not road miles", plan["distance_note"].lower())

    def test_empty_plan_is_honest(self) -> None:
        plan = self.planner.plan()
        self.assertEqual(plan["ordered"], [])
        self.assertEqual(plan["unscheduled"], [])
        self.assertEqual(plan["total_minutes"], 0.0)
        self.assertEqual(plan["total_distance_units"], 0.0)
        self.assertEqual(plan["finished_at"], "09:00")

    # -- safety, limits and no prices ------------------------------------
    def test_safety_block_and_sources_are_complete(self) -> None:
        safety = safety_block()
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(safety.get(key), key)
        self.assertIn("flood", safety["stop_and_get_help"].lower())
        self.assertIn("flood", safety["why"].lower())
        source_ids = [row["id"] for row in safety["sources"]]
        self.assertEqual(source_ids, list(SOURCE_IDS))
        for row in safety["sources"]:
            self.assertTrue(row["url"].startswith("https://"))
            host = row["url"].split("/")[2].lower()
            self.assertTrue(
                any(host == allowed or host.endswith("." + allowed) for allowed in field_sources.OFFICIAL_HOSTS),
                host,
            )
            self.assertTrue(row["publisher"].strip())
            self.assertTrue(row["supports"].strip())
        self.assertIn("ready-plan", source_ids)
        self.assertEqual([row["id"] for row in self.planner.sources()], list(SOURCE_IDS))

    def test_limits_and_plan_notes_are_honest(self) -> None:
        low = LIMITS.lower()
        for phrase in ("no maps", "nearest-neighbor heuristic", "not a guaranteed", "obey traffic laws", "no prices"):
            self.assertIn(phrase, low)
        self.assertIn("not a road route", PLAN_NOTE.lower())
        plan = self.planner.plan()

        def _keys(value):
            if isinstance(value, dict):
                for key, child in value.items():
                    yield str(key).lower()
                    yield from _keys(child)
            elif isinstance(value, list):
                for child in value:
                    yield from _keys(child)

        keys = list(_keys(plan)) + list(_keys(self.planner.status()))
        for word in ("price", "cost", "checkout"):
            self.assertFalse([key for key in keys if word in key], word)
        without_limits = {key: value for key, value in plan.items() if key != "limits"}
        self.assertNotIn("$", json.dumps(without_limits))
        self.assertEqual(DEFAULT_MINUTES_PER_UNIT, 2.0)

    # -- CLI --------------------------------------------------------------
    def test_cli_json_flow(self) -> None:
        code, out, _ = _run(["home-set", "--home", "Home", "--x", "0", "--y", "0", "--json"], self.root)
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["ok"])
        code, out, _ = _run(
            ["stop-add", "Hardware", "--x", "1", "--y", "0", "--priority", "3", "--json"], self.root
        )
        self.assertEqual(code, 0, out)
        stop = json.loads(out)["stop"]
        self.assertTrue(stop["id"])
        code, out, _ = _run(["stop-list", "--json"], self.root)
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["count"], 1)
        code, out, _ = _run(["stop-show", "Hardware", "--json"], self.root)
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["name"], "Hardware")
        code, out, _ = _run(["plan", "--start", "09:00", "--json"], self.root)
        self.assertEqual(code, 0, out)
        plan = json.loads(out)
        self.assertTrue(plan["ok"])
        self.assertEqual(plan["ordered"][0]["name"], "Hardware")
        self.assertTrue(plan["heuristic"])
        self.assertEqual(plan["ordered"][0]["arrival"], "09:02")
        code, out, _ = _run(["stop-done", "Hardware", "--json"], self.root)
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["done"])
        code, out, _ = _run(["stop-done", "Hardware", "--undone", "--json"], self.root)
        self.assertEqual(code, 0, out)
        self.assertFalse(json.loads(out)["done"])
        code, out, _ = _run(["status", "--json"], self.root)
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["stops"], 1)
        code, out, _ = _run(["safety", "--json"], self.root)
        self.assertEqual(code, 0, out)
        self.assertIn("stop_and_get_help", out)
        code, out, _ = _run(["sources", "--json"], self.root)
        self.assertEqual(code, 0, out)
        self.assertEqual(len(json.loads(out)["sources"]), len(SOURCE_IDS))

    def test_cli_plain_and_bad_input(self) -> None:
        code, out, _ = _run(["home-set", "--home", "Home"], self.root)
        self.assertEqual(code, 0, out)
        code, out, _ = _run(["stop-add", "A", "--x", "1", "--y", "0"], self.root)
        self.assertEqual(code, 0, out)
        code, out, _ = _run(["plan", "--start", "09:00"], self.root)
        self.assertEqual(code, 0, out)
        self.assertIn("Town run plan", out)
        self.assertIn("Heuristic nearest-neighbor", out)
        self.assertIn("Stop and get help", out)
        code, out, _ = _run(["stop-list"], self.root)
        self.assertEqual(code, 0, out)
        self.assertIn("A", out)
        code, out, _ = _run(["stop-add", "Bad", "--x", "1"], self.root)
        self.assertEqual(code, 2, out)
        self.assertIn("give both x and y", out.lower())
        code, out, _ = _run(["stop-show", "missing"], self.root)
        self.assertEqual(code, 2, out)
        code, out, _ = _run(["plan", "--start", "9:00"], self.root)
        self.assertEqual(code, 2, out)
        code, out, _ = _run(["stop-done", "A", "--done", "--undone"], self.root)
        self.assertEqual(code, 2, out)
        code, out, _ = _run(["safety"], self.root)
        self.assertEqual(code, 0, out)
        self.assertIn("Stop and get help", out)
        code, out, _ = _run(["sources"], self.root)
        self.assertEqual(code, 0, out)
        self.assertIn("weather.gov/safety/flood", out)

    def test_no_network_imports(self) -> None:
        root = Path(__file__).resolve().parent.parent
        text = (root / "offgrid" / "field_townrun.py").read_text(encoding="utf-8")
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
