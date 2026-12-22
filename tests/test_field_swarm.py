"""Tests for Swarm local search mapping and assignment planning."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from offgrid import field_swarm
from offgrid.field_swarm import (
    LIMITS,
    PRIVACY_NOTE,
    SwarmError,
    SwarmPlanner,
    SwarmRefused,
)


class FakeClock:
    def __init__(self, value: float = 1_800_000_000.0) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


def _safety_complete(test: unittest.TestCase, block: dict) -> None:
    for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
        test.assertTrue(block.get(key), key)
    test.assertTrue(block["sources"])
    for source in block["sources"]:
        test.assertTrue(source["url"].startswith("https://"))
        test.assertTrue(source["publisher"])
        test.assertTrue(source["supports"])


class SwarmTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.clock = FakeClock()
        self.planner = SwarmPlanner(self.root, clock=self.clock)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _map(self, name="Oak Street", cols=4, rows=4):
        return self.planner.map_create(name, cols=cols, rows=rows, cell_size=10.0)

    def _unit(self, name="Sam", role="searcher"):
        return self.planner.unit_add(name, role=role, consent=True)

    def _task(self, map_id, label="Check shed", row=0, col=0, priority=1, role=""):
        return self.planner.task_add(map_id, label, row=row, col=col, priority=priority, role=role)

    # -- MAPPING FIRST ------------------------------------------------------
    def test_mapping_create_list_show_and_counts(self) -> None:
        created = self._map("Oak Street", cols=4, rows=3)
        self.assertEqual(created["name"], "Oak Street")
        self.assertEqual(created["cols"], 4)
        self.assertEqual(created["rows"], 3)
        self.assertEqual(len(created["grid"]), 3)
        self.assertEqual(len(created["grid"][0]), 4)
        self.assertEqual(created["counts"]["unknown"], 12)
        self.assertEqual(len(self.planner.map_list()), 1)
        shown = self.planner.map_show("Oak Street")
        self.assertEqual(shown["id"], created["id"])
        self.assertEqual(shown["grid"][0][0], "unknown")
        self.assertIn("Oak Street", self.planner.format_map(shown))
        with self.assertRaises(SwarmError):
            self._map("Oak Street")

    def test_cell_mark_and_marker_add_validation(self) -> None:
        map_row = self._map(cols=3, rows=3)
        map_id = map_row["id"]
        result = self.planner.cell_mark(map_id, 1, 2, "hazard", label="Wash", note="fast water")
        self.assertEqual(result["cell"]["status"], "hazard")
        self.assertEqual(result["counts"]["hazard"], 1)
        marker = self.planner.marker_add(map_id, 1, 2, "Fast water", kind="hazard", note="do not enter")
        self.assertEqual(marker["marker"]["kind"], "hazard")
        shown = self.planner.map_show(map_id)
        self.assertEqual(shown["grid"][1][2], "hazard")
        self.assertEqual(len(shown["markers"]), 1)
        with self.assertRaises(SwarmError):
            self.planner.cell_mark(map_id, 3, 0, "safe")
        with self.assertRaises(SwarmError):
            self.planner.cell_mark(map_id, 0, 0, "mystery")
        with self.assertRaises(SwarmError):
            self.planner.marker_add(map_id, 0, 0, "x", kind="mystery")
        with self.assertRaises(SwarmError):
            self.planner.marker_add(map_id, 0, 0, "")

    def test_hazard_or_blocked_cell_refuses_task(self) -> None:
        map_id = self._map()["id"]
        self.planner.cell_mark(map_id, 0, 1, "hazard", label="Downed line")
        with self.assertRaises(SwarmRefused) as ctx:
            self._task(map_id, "Enter flooded shed", row=0, col=1)
        self.assertIn("hazard", str(ctx.exception).lower())
        self.planner.cell_mark(map_id, 0, 2, "blocked")
        with self.assertRaises(SwarmRefused):
            self._task(map_id, "Blocked path", row=0, col=2)
        block = self.planner.safety()
        _safety_complete(self, block)
        self.assertIn("flood", block["safe_procedure"].lower())
        self.assertIn("emergency services", block["stop_and_get_help"].lower())

    # -- units and consent --------------------------------------------------
    def test_unit_consent_required_and_revoke_returns_task_to_open(self) -> None:
        map_id = self._map()["id"]
        with self.assertRaises(SwarmRefused):
            self.planner.unit_add("Una", consent=False)
        unit = self._unit("Sam")
        self.assertTrue(unit["consent"])
        task = self._task(map_id, "Check gate")
        planned = self.planner.plan_sequential(map_id, unit_id=unit["id"])
        self.assertTrue(planned["assigned"])
        revoked = self.planner.unit_revoke(unit["id"], reason="left the team")
        self.assertFalse(revoked["unit"]["consent"])
        self.assertTrue(revoked["unit"]["revoked"])
        self.assertEqual(revoked["released_tasks"], [task["id"]])
        self.assertEqual(self.planner.task_show(task["id"])["status"], "open")
        self.assertEqual(self.planner.task_show(task["id"])["assigned_unit"], "")
        with self.assertRaises(SwarmRefused):
            self.planner.plan_sequential(map_id, unit_id=unit["id"])

    def test_unit_reconsent_requires_consent_again(self) -> None:
        unit = self._unit("Sam")
        self.planner.unit_revoke(unit["id"])
        with self.assertRaises(SwarmRefused):
            self.planner.unit_reconsent(unit["id"], consent=False)
        restored = self.planner.unit_reconsent(unit["id"], consent=True)
        self.assertTrue(restored["unit"]["consent"])
        self.assertFalse(restored["unit"]["revoked"])
        self.assertEqual(len(self.planner.unit_list()), 1)

    def test_units_use_no_live_location_fields(self) -> None:
        unit = self._unit("Sam")
        fields = set(unit)
        for forbidden in ("lat", "lon", "latitude", "longitude", "gps", "live_location"):
            self.assertNotIn(forbidden, fields)
        self.assertIn("local", PRIVACY_NOTE.lower())

    # -- sequential ---------------------------------------------------------
    def test_sequential_assigns_one_task_and_second_call_waits(self) -> None:
        map_id = self._map()["id"]
        unit = self._unit("Sam")
        first = self._task(map_id, "Low", row=2, col=0, priority=1)
        self._task(map_id, "High", row=0, col=0, priority=5)
        planned = self.planner.plan_sequential(map_id, unit_id=unit["id"])
        self.assertTrue(planned["assigned"])
        self.assertEqual(planned["task"]["label"], "High")
        self.assertEqual(planned["task"]["status"], "in_progress")
        second = self.planner.plan_sequential(map_id, unit_id=unit["id"])
        self.assertFalse(second["assigned"])
        self.assertEqual(second["active_task_id"], planned["active_task_id"])
        self.assertIn("finish", second["message"].lower())
        # Low stays open until the active task completes.
        self.assertEqual(self.planner.task_show(first["id"])["status"], "open")

    def test_sequential_complete_marks_cell_searched(self) -> None:
        map_id = self._map()["id"]
        unit = self._unit("Sam")
        task = self._task(map_id, "Check porch", row=1, col=1)
        planned = self.planner.plan_sequential(map_id, unit_id=unit["id"])
        self.assertEqual(planned["active_task_id"], task["id"])
        done = self.planner.task_complete(task["id"], unit["id"], outcome="done", note="clear")
        self.assertTrue(done["ok"])
        self.assertEqual(done["task"]["status"], "done")
        self.assertEqual(self.planner.map_show(map_id)["grid"][1][1], "searched")
        # A second call can now assign the next open task.
        next_task = self._task(map_id, "Check back", row=2, col=2)
        planned2 = self.planner.plan_sequential(map_id, unit_id=unit["id"])
        self.assertEqual(planned2["active_task_id"], next_task["id"])

    def test_task_release_returns_to_open(self) -> None:
        map_id = self._map()["id"]
        unit = self._unit("Sam")
        task = self._task(map_id, "Check gate")
        self.planner.plan_sequential(map_id, unit_id=unit["id"])
        released = self.planner.task_release(task["id"], unit_ref=unit["id"])
        self.assertEqual(released["task"]["status"], "open")
        with self.assertRaises(SwarmRefused):
            self.planner.task_release(task["id"], unit_ref=unit["id"])

    # -- coordinated --------------------------------------------------------
    def test_coordinated_assigns_unique_tasks_and_cells_to_multiple_units(self) -> None:
        map_id = self._map()["id"]
        sam = self._unit("Sam")
        alex = self._unit("Alex")
        t1 = self._task(map_id, "Cell A", row=0, col=0, priority=5)
        t2 = self._task(map_id, "Cell B", row=0, col=1, priority=4)
        t3 = self._task(map_id, "Cell C", row=1, col=0, priority=3)
        plan = self.planner.plan_coordinated(map_id, unit_ids=[sam["id"], alex["id"]])
        assigned_tasks = [row["task_id"] for row in plan["assignments"]]
        self.assertEqual(len(assigned_tasks), 2)
        self.assertEqual(len(set(assigned_tasks)), 2)
        self.assertEqual(len({row["unit_id"] for row in plan["assignments"]}), 2)
        cells = [(row["row"], row["col"]) for row in plan["assignments"]]
        self.assertEqual(len(set(cells)), 2)
        self.assertIn(t1["id"], assigned_tasks)
        self.assertIn(t2["id"], assigned_tasks)
        self.assertEqual(plan["unassigned_tasks"], [t3["id"]])
        self.assertTrue(any(row["type"] == "limited_units" for row in plan["conflicts"]))
        self.assertTrue(plan["note"])
        self.assertIn("no live tracking", plan["note"].lower())
        self.assertEqual(self.planner.task_show(t1["id"])["status"], "in_progress")
        self.assertEqual(self.planner.task_show(t3["id"])["status"], "open")

    def test_coordinated_skips_cell_already_in_progress(self) -> None:
        map_id = self._map()["id"]
        sam = self._unit("Sam")
        alex = self._unit("Alex")
        first = self._task(map_id, "Front door", row=1, col=1, priority=5)
        second = self._task(map_id, "Back door", row=1, col=1, priority=3)
        self.planner.plan_sequential(map_id, unit_id=sam["id"])
        plan = self.planner.plan_coordinated(map_id, unit_ids=[alex["id"]])
        self.assertEqual(plan["assignments"], [])
        self.assertTrue(any(row["type"] == "same_cell" for row in plan["conflicts"]))
        self.assertEqual(self.planner.task_show(first["id"])["assigned_unit"], sam["id"])
        self.assertEqual(self.planner.task_show(second["id"])["status"], "open")

    def test_coordinated_never_assigns_two_units_same_cell(self) -> None:
        map_id = self._map()["id"]
        sam = self._unit("Sam")
        alex = self._unit("Alex")
        self._task(map_id, "Front door", row=1, col=1, priority=5)
        self._task(map_id, "Back door", row=1, col=1, priority=4)
        self._task(map_id, "Side gate", row=2, col=2, priority=3)
        plan = self.planner.plan_coordinated(map_id, unit_ids=[sam["id"], alex["id"]])
        cells = [(row["row"], row["col"]) for row in plan["assignments"]]
        self.assertEqual(len(cells), len(set(cells)))
        self.assertEqual(len(plan["assignments"]), 2)
        self.assertTrue(any(row["type"] == "same_cell" for row in plan["conflicts"]))

    def test_coordinated_skips_busy_units_and_hazard_cells(self) -> None:
        map_id = self._map()["id"]
        sam = self._unit("Sam")
        alex = self._unit("Alex")
        self.planner.cell_mark(map_id, 0, 0, "hazard", label="Wash")
        # Give Sam an active sequential task first so Sam is busy, then add a
        # safe open task for Alex.
        self._task(map_id, "Check shed", row=2, col=2, priority=5)
        self.planner.plan_sequential(map_id, unit_id=sam["id"])
        safe_task = self._task(map_id, "Check fence", row=1, col=0, priority=2)
        self.planner.cell_mark(map_id, 1, 0, "safe")
        plan = self.planner.plan_coordinated(map_id, unit_ids=[sam["id"], alex["id"]])
        self.assertEqual([row["unit_id"] for row in plan["assignments"]], [alex["id"]])
        self.assertEqual(plan["assignments"][0]["task_id"], safe_task["id"])
        self.assertTrue(any(row["type"] == "unit_busy" for row in plan["conflicts"]))
        self.assertTrue(plan["assignments"])
        self.assertNotIn((0, 0), [(row["row"], row["col"]) for row in plan["assignments"]])

    def test_coordinated_hazard_open_task_is_not_assigned(self) -> None:
        map_id = self._map()["id"]
        unit = self._unit("Sam")
        task = self._task(map_id, "Check wall", row=0, col=0)
        self.planner.cell_mark(map_id, 0, 0, "hazard", label="Live wire")
        plan = self.planner.plan_coordinated(map_id, unit_ids=[unit["id"]])
        self.assertEqual(plan["assignments"], [])
        self.assertEqual(plan["unassigned_tasks"], [])
        self.assertTrue(any(row["type"] == "hazard_cell" for row in plan["conflicts"]))
        self.assertEqual(self.planner.task_show(task["id"])["status"], "open")

    def test_coordinated_role_matching_and_no_eligible_units(self) -> None:
        map_id = self._map()["id"]
        with self.assertRaises(SwarmRefused):
            self.planner.plan_coordinated(map_id)
        mapper = self._unit("Maple", role="mapper")
        searcher = self._unit("Sam", role="searcher")
        self._task(map_id, "Map alley", row=0, col=0, role="mapper")
        self._task(map_id, "Check porch", row=1, col=0, role="searcher")
        plan = self.planner.plan_coordinated(map_id, unit_ids=[searcher["id"], mapper["id"]])
        by_unit = {row["unit_id"]: row["label"] for row in plan["assignments"]}
        self.assertEqual(by_unit.get(mapper["id"]), "Map alley")
        self.assertEqual(by_unit.get(searcher["id"]), "Check porch")

    # -- needs_help and other outcomes -------------------------------------
    def test_needs_help_alert_marks_cell_and_is_complete(self) -> None:
        map_id = self._map()["id"]
        unit = self._unit("Sam")
        task = self._task(map_id, "Check trail", row=1, col=1)
        self.planner.plan_sequential(map_id, unit_id=unit["id"])
        result = self.planner.task_complete(task["id"], unit["id"], outcome="needs_help", note="someone down")
        self.assertFalse(result["ok"])
        self.assertEqual(result["task"]["status"], "needs_help")
        self.assertEqual(self.planner.map_show(map_id)["grid"][1][1], "needs_help")
        _safety_complete(self, result["alert"])
        self.assertIn("emergency services", result["alert"]["stop_and_get_help"].lower())
        self.assertIn("keep other units out", result["alert"]["safe_procedure"].lower())
        self.assertIn("dispatcher", result["alert"]["safe_procedure"].lower())
        self.assertIn("emergency services", result["message"].lower())

    def test_blocked_outcome_does_not_mark_searched(self) -> None:
        map_id = self._map()["id"]
        unit = self._unit("Sam")
        task = self._task(map_id, "Check alley", row=0, col=0)
        self.planner.plan_sequential(map_id, unit_id=unit["id"])
        result = self.planner.task_complete(task["id"], unit["id"], outcome="blocked", note="gate locked")
        self.assertTrue(result["ok"])
        self.assertEqual(result["task"]["status"], "blocked")
        self.assertEqual(self.planner.map_show(map_id)["grid"][0][0], "unknown")
        with self.assertRaises(SwarmRefused):
            self.planner.task_complete(task["id"], unit["id"], outcome="done")

    def test_complete_refuses_wrong_unit_and_revoked_unit(self) -> None:
        map_id = self._map()["id"]
        sam = self._unit("Sam")
        alex = self._unit("Alex")
        task = self._task(map_id, "Check gate")
        self.planner.plan_sequential(map_id, unit_id=sam["id"])
        with self.assertRaises(SwarmRefused):
            self.planner.task_complete(task["id"], alex["id"], outcome="done")
        self.planner.unit_revoke(sam["id"])
        with self.assertRaises(SwarmRefused):
            self.planner.task_complete(task["id"], sam["id"], outcome="done")

    # -- policy, persistence and CLI ---------------------------------------
    def test_safety_sources_limits_and_status(self) -> None:
        _safety_complete(self, self.planner.safety())
        rows = self.planner.sources()
        self.assertEqual(len(rows), 10)
        self.assertTrue(all(row["url"].startswith("https://") for row in rows))
        self.assertIn("does not control drones", LIMITS.lower())
        self.assertNotIn("drone_control", [name for name in dir(self.planner)])
        self.assertFalse(hasattr(self.planner, "send_drone"))
        self.assertFalse(hasattr(self.planner, "track_live"))
        status = self.planner.status()
        self.assertEqual(status["maps"], 0)
        self.assertIn("task_counts", status)
        self.assertIn("privacy_note", status)

    def test_state_persists_across_instances(self) -> None:
        map_id = self._map()["id"]
        unit = self._unit("Sam")
        task = self._task(map_id, "Check shed")
        self.planner.cell_mark(map_id, 0, 0, "safe", label="checked")
        other = SwarmPlanner(self.root, clock=self.clock)
        self.assertEqual(other.map_show(map_id)["counts"]["safe"], 1)
        self.assertEqual(other.unit_show(unit["id"])["name"], "Sam")
        self.assertEqual(other.task_show(task["id"])["label"], "Check shed")
        self.assertTrue((self.root / ".offgrid" / "field" / "swarm.json").is_file())

    def test_fractional_whole_numbers_are_refused(self) -> None:
        with self.assertRaises(SwarmError):
            self.planner.map_create("Oak", cols=2.5)

    def test_module_has_no_network_imports(self) -> None:
        text = (Path(__file__).resolve().parent.parent / "offgrid" / "field_swarm.py").read_text(encoding="utf-8")
        for needle in ("import socket", "import urllib", "import requests", "from urllib", "import http.client"):
            self.assertNotIn(needle, text)

    def test_cli_json_flow(self) -> None:
        # Use the module parser to test real flags.
        parser = field_swarm.argparse.ArgumentParser(prog="offgrid swarm")
        field_swarm.add_arguments(parser)

        def call(*argv):
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                args = parser.parse_args([*argv, "--workspace", str(self.root)])
                code = field_swarm.handle_cli(args)
            return code, out.getvalue()

        code, out = call("map-create", "Oak Street", "--cols", "3", "--rows", "3", "--json")
        self.assertEqual(code, 0, out)
        map_id = json.loads(out)["id"]
        code, out = call("cell-mark", map_id, "--row", "0", "--col", "1", "--cell-status", "safe", "--json")
        self.assertEqual(code, 0, out)
        code, out = call("unit-add", "Sam", "--role", "searcher", "--consent", "--json")
        self.assertEqual(code, 0, out)
        unit_id = json.loads(out)["id"]
        code, out = call("task-add", map_id, "--label", "Check shed", "--row", "0", "--col", "0", "--json")
        self.assertEqual(code, 0, out)
        task_id = json.loads(out)["task"]["id"] if "task" in json.loads(out) else json.loads(out)["id"]
        code, out = call("plan-sequential", map_id, "--unit", unit_id, "--json")
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["assigned"])
        code, out = call("task-complete", task_id, "--unit", unit_id, "--outcome", "done", "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["task"]["status"], "done")
        code, out = call("unit-revoke", unit_id, "--reason", "leaving", "--json")
        self.assertEqual(code, 0, out)
        code, out = call("plan-coordinated", map_id, "--json")
        self.assertEqual(code, 1, out)
        self.assertIn("consent", out.lower())
        code, out = call("unit-add", "Alex", "--consent", "--json")
        self.assertEqual(code, 0, out)
        code, out = call("status", "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["maps"], 1)

