"""Tests for the round-eleven Tier 2 continuations."""

from __future__ import annotations

import argparse
import io
import json
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

from offgrid import cli
from offgrid.field_garden import GardenError, GardenPlanner
from offgrid.field_meshnet import MeshNet, MeshNetError, MeshNetRefused
from offgrid.field_overwatch import Overwatch, OverwatchError, OverwatchRefused
from offgrid.field_swarm import SwarmError, SwarmPlanner
from offgrid.field_wifisense import (
    DEFAULT_DRIFT_TOLERANCE,
    WifiSenseError,
    WifiSenseLab,
    WifiSenseRefused,
    format_report,
)


class FakeClock:
    def __init__(self, start: float = 1_800_000_000.0) -> None:
        self.value = start

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


def _iso_at(clock: FakeClock) -> str:
    return datetime.fromtimestamp(clock.value, tz=timezone.utc).isoformat(timespec="seconds")


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def _find(value, *keys):
    """Find the first string value under any of the given keys, recursively."""
    if isinstance(value, dict):
        for key in keys:
            item = value.get(key)
            if isinstance(item, str) and item:
                return item
            if isinstance(item, dict):
                found = _find(item, *keys)
                if found:
                    return found
        for item in value.values():
            found = _find(item, *keys)
            if found:
                return found
    elif isinstance(value, list):
        for item in value:
            found = _find(item, *keys)
            if found:
                return found
    return ""


def _safety_complete(test: unittest.TestCase, block: dict) -> None:
    for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
        test.assertTrue(block.get(key), key)
    test.assertTrue(block["sources"])
    for source in block["sources"]:
        test.assertTrue(source["url"].startswith("https://"))


class Round11RegistrationTests(unittest.TestCase):
    def test_new_actions_are_in_help_and_parser(self) -> None:
        parser = cli.build_parser()
        expectations = {
            "mesh-internet": ("receipt-add", "failover"),
            "garden": ("succession-plan",),
            "swarm": ("brief",),
            "overwatch": ("review", "drill"),
            "wifi-sensing": ("drift-check", "report"),
        }
        for command, actions in expectations.items():
            with self.subTest(command=command):
                self.assertIn(command, cli.COMMANDS)
                for action in actions:
                    self.assertIn(action, cli.HELP)
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as ctx:
                        parser.parse_args([command, "--help"])
                    self.assertEqual(ctx.exception.code, 0)

    def test_readme_help_and_parser_action_lists_match(self) -> None:
        parser = cli.build_parser()
        sub = next(
            action for action in parser._actions if isinstance(action, argparse._SubParsersAction)
        )
        readme = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
        for command in ("mesh-internet", "garden", "swarm", "overwatch", "wifi-sensing"):
            with self.subTest(command=command):
                choices = None
                for action in sub.choices[command]._actions:
                    if action.dest == "action" and getattr(action, "choices", None):
                        choices = list(action.choices)
                self.assertIsNotNone(choices)
                help_match = re.search(rf"offgrid {re.escape(command)} \[([^\]]+)\]", cli.HELP)
                readme_match = re.search(rf"offgrid {re.escape(command)} \[([^\]]+)\]", readme)
                self.assertIsNotNone(help_match, command)
                self.assertIsNotNone(readme_match, command)
                self.assertEqual(help_match.group(1).split("|"), choices)
                self.assertEqual(readme_match.group(1).split("|"), choices)

    def test_modules_have_no_network_imports(self) -> None:
        root = Path(__file__).resolve().parent.parent / "offgrid"
        banned = (
            "import urllib",
            "import requests",
            "import socket",
            "import http.client",
            "from urllib",
            "from http",
        )
        for filename in (
            "field_meshnet.py",
            "field_garden.py",
            "field_swarm.py",
            "field_overwatch.py",
            "field_wifisense.py",
        ):
            text = (root / filename).read_text(encoding="utf-8")
            for needle in banned:
                with self.subTest(module=filename, needle=needle):
                    self.assertNotIn(needle, text)


class MeshRound11Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.clock = FakeClock()
        self.net = MeshNet(self.root, clock=self.clock)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _peer(self, name: str, role: str = "reader") -> dict:
        return self.net.add_peer(name, role=role, consent=True)["peer"]

    def _setup(self):
        sender = self._peer("Sam")
        relay = self._peer("Relay", "relay")
        library = self._peer("Library", "source")
        route = self.net.add_route("Library", via_peer=relay["id"], hops=2)["route"]
        bundle = self.net.publish_bundle(
            "Seed list", "Tomato seeds at the hall", from_peer=sender["id"], to_peer="Library"
        )["bundle"]
        return sender, relay, library, route, bundle

    def test_receipts_and_failover_report(self) -> None:
        sender, relay, library, route, bundle = self._setup()
        receipt = self.net.add_receipt(
            bundle["id"], library["id"], status="delivered", note="handed over"
        )
        self.assertEqual(receipt["delivery_status"], "delivered")
        self.assertEqual(receipt["receipt"]["via_peer"], library["id"])
        self.assertIn("Owner-entered receipt only", receipt["note"])
        shown = self.net.show_bundle(bundle["id"])
        self.assertEqual(len(shown["receipts"]), 1)
        status = self.net.status()
        self.assertEqual(status["counts"]["receipts"], 1)
        self.assertEqual(status["counts"]["delivered_bundles"], 1)
        self.assertEqual(status["counts"]["failed_bundles"], 0)
        report = self.net.failover_report("Library")
        self.assertEqual(report["summary"]["active_routes"], 1)
        self.assertEqual(report["summary"]["stuck_bundles"], 0)

        second = self.net.publish_bundle(
            "Tools list", "Wrench and saw at the hall", from_peer=sender["id"], to_peer="Library"
        )["bundle"]
        failed = self.net.add_receipt(second["id"], relay["id"], status="failed")
        self.assertEqual(failed["delivery_status"], "failed")
        self.net.disable_route(route["id"])
        report = self.net.failover_report()
        self.assertEqual(report["summary"]["active_routes"], 0)
        self.assertEqual(report["summary"]["inactive_routes"], 1)
        self.assertEqual(report["summary"]["active_peers"], 3)
        self.assertEqual([row["id"] for row in report["stuck_bundles"]], [second["id"]])
        self.assertIn("disabled", report["inactive_routes"][0]["reason_if_inactive"])
        text = self.net.format_failover(report)
        self.assertIn("Mesh route failover report", text)
        self.assertIn("Tools list", text)
        self.assertNotIn("Seed list", text)
        self.assertEqual(self.net.failover_report("Other")["stuck_bundles"], [])
        self.net.disable_route(route["id"], disabled=False)
        self.assertEqual(self.net.failover_report()["summary"]["stuck_bundles"], 0)

    def test_receipt_validation_and_safety_refusals(self) -> None:
        sender, relay, library, route, bundle = self._setup()
        with self.assertRaises(MeshNetError):
            self.net.add_receipt(bundle["id"], library["id"], status="lost")
        with self.assertRaises(MeshNetError):
            self.net.add_receipt("missing", library["id"])
        with self.assertRaises(MeshNetError):
            self.net.add_receipt(bundle["id"], "missing")
        local = self.net.publish_bundle("Local note", "Stay local", from_peer=sender["id"])["bundle"]
        with self.assertRaises(MeshNetError):
            self.net.add_receipt(local["id"], library["id"])
        self.net.block_peer(library["id"])
        with self.assertRaises(MeshNetRefused) as ctx:
            self.net.add_receipt(bundle["id"], library["id"], status="delivered")
        _safety_complete(self, ctx.exception.safety)
        failed = self.net.add_receipt(bundle["id"], relay["id"], status="failed")
        self.assertEqual(failed["delivery_status"], "failed")
        self.net.quarantine_bundle(bundle["id"], reason="suspect")
        before = len(self.net.show_bundle(bundle["id"])["receipts"])
        with self.assertRaises(MeshNetRefused) as ctx:
            self.net.add_receipt(bundle["id"], relay["id"], status="failed")
        _safety_complete(self, ctx.exception.safety)
        self.assertEqual(len(self.net.show_bundle(bundle["id"])["receipts"]), before)

    def test_receipt_cap_keeps_existing_records(self) -> None:
        sender, relay, library, route, bundle = self._setup()
        for _ in range(50):
            self.net.add_receipt(bundle["id"], relay["id"], status="failed")
        with self.assertRaises(MeshNetError):
            self.net.add_receipt(bundle["id"], relay["id"], status="failed")
        self.assertEqual(len(self.net.show_bundle(bundle["id"])["receipts"]), 50)

    def test_cli_receipt_and_failover(self) -> None:
        def ws(*argv):
            return _run([*argv, "--workspace", str(self.root)])

        code, out, _ = ws("mesh-internet", "peer-add", "--name", "Sam", "--role", "reader", "--consent", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = ws("mesh-internet", "peer-add", "--name", "Relay", "--role", "relay", "--consent", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = ws("mesh-internet", "peer-add", "--name", "Library", "--role", "source", "--consent", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = ws("mesh-internet", "route-add", "Library", "--via", "Relay", "--json")
        self.assertEqual(code, 0, out)
        route_id = json.loads(out)["route"]["id"]
        code, out, _ = ws(
            "mesh-internet", "bundle-publish", "Seed list", "--body", "Seeds at the hall.",
            "--peer", "Sam", "--to", "Library", "--json"
        )
        self.assertEqual(code, 0, out)
        bundle_id = json.loads(out)["bundle"]["id"]
        code, out, _ = ws(
            "mesh-internet", "receipt-add", "--bundle", bundle_id, "--peer", "Library",
            "--status", "delivered", "--json"
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["delivery_status"], "delivered")
        code, out, _ = ws("mesh-internet", "failover", "--json")
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertEqual(data["summary"]["active_routes"], 1)
        self.assertEqual(data["summary"]["stuck_bundles"], 0)
        code, out, _ = ws("mesh-internet", "route-disable", route_id)
        self.assertEqual(code, 0, out)
        code, out, _ = ws("mesh-internet", "failover", "Library")
        self.assertEqual(code, 0, out)
        self.assertIn("Mesh route failover report", out)
        self.assertIn("Stop and get help:", out)
        self.assertIn("Source:", out)
        code, out, _ = ws(
            "mesh-internet", "receipt-add", "--bundle", bundle_id, "--peer", "Library",
            "--status", "failed"
        )
        self.assertEqual(code, 0, out)
        self.assertIn("Recognize:", out)
        self.assertIn("Stop and get help:", out)
        code, out, _ = ws(
            "mesh-internet", "receipt-add", "--bundle", bundle_id, "--peer", "Library",
            "--status", "lost", "--json"
        )
        self.assertEqual(code, 2, out)


class GardenRound11Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.clock = FakeClock()
        self.planner = GardenPlanner(self.root, clock=self.clock)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_succession_plan_math_overlap_and_no_state(self) -> None:
        plan = self.planner.succession_plan(
            "Green beans",
            "2026-05-15",
            days_to_maturity=60,
            interval_days=14,
            rounds=3,
            window_days=7,
            bed="East bed",
            as_of="2026-07-01",
            note="second sowing",
        )
        self.assertTrue(plan["ok"])
        self.assertEqual(plan["owner_note"], "second sowing")
        self.assertEqual(len(plan["rounds"]), 3)
        self.assertEqual(plan["rounds"][0]["planted_date"], "2026-05-15")
        self.assertEqual(plan["rounds"][0]["earliest"], "2026-07-14")
        self.assertEqual(plan["rounds"][0]["latest"], "2026-07-21")
        self.assertEqual(plan["rounds"][0]["status"], "soon")
        self.assertEqual(plan["rounds"][1]["status"], "soon")
        self.assertEqual(plan["rounds"][2]["status"], "scheduled")
        self.assertFalse(plan["has_overlap"])
        self.assertEqual(plan["rounds"][0]["overlap_with_previous_days"], 0)
        _safety_complete(self, plan["safety"])
        self.assertIn("Succession plan for Green beans", self.planner.format_succession(plan))
        self.assertEqual(self.planner.status()["plantings"], 0)

        tight = self.planner.succession_plan(
            "Radish", "2026-05-15", days_to_maturity=60, interval_days=5, rounds=2,
            window_days=7, as_of="2026-07-01",
        )
        self.assertTrue(tight["has_overlap"])
        self.assertEqual(tight["rounds"][1]["overlap_with_previous_days"], 3)

        due = self.planner.succession_plan(
            "Radish", "2026-05-15", days_to_maturity=60, interval_days=5, rounds=1,
            window_days=7, as_of="2026-07-16",
        )
        self.assertEqual(due["rounds"][0]["status"], "due_now")
        passed = self.planner.succession_plan(
            "Radish", "2026-05-15", days_to_maturity=60, interval_days=5, rounds=1,
            window_days=7, as_of="2026-07-25",
        )
        self.assertEqual(passed["rounds"][0]["status"], "window_passed")

    def test_succession_plan_validation(self) -> None:
        with self.assertRaises(GardenError):
            self.planner.succession_plan("Beans", "not-a-date", days_to_maturity=60)
        with self.assertRaises(GardenError):
            self.planner.succession_plan("Beans", "2026-05-01", days_to_maturity=0)
        with self.assertRaises(GardenError):
            self.planner.succession_plan("Beans", "2026-05-01", days_to_maturity=60, interval_days=0)
        with self.assertRaises(GardenError):
            self.planner.succession_plan("Beans", "2026-05-01", days_to_maturity=60, interval_days=366)
        with self.assertRaises(GardenError):
            self.planner.succession_plan("Beans", "2026-05-01", days_to_maturity=60, rounds=0)
        with self.assertRaises(GardenError):
            self.planner.succession_plan("Beans", "2026-05-01", days_to_maturity=60, rounds=25)
        with self.assertRaises(GardenError):
            self.planner.succession_plan("Beans", "2026-05-01", days_to_maturity=60, window_days=61)
        with self.assertRaises(GardenError):
            self.planner.succession_plan("", "2026-05-01", days_to_maturity=60)
        with self.assertRaises(GardenError):
            self.planner.succession_plan("Beans", "9999-12-31", days_to_maturity=10)

    def test_cli_succession_plan(self) -> None:
        code, out, _ = _run(
            [
                "garden", "succession-plan", "Green beans", "--start", "2026-05-15",
                "--days", "60", "--interval-days", "5", "--rounds", "2",
                "--as-of", "2026-07-01", "--json", "--workspace", str(self.root),
            ]
        )
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertEqual(len(data["rounds"]), 2)
        self.assertTrue(data["has_overlap"])
        self.assertEqual(data["rounds"][0]["planted_date"], "2026-05-15")
        code, out, _ = _run(
            [
                "garden", "succession-plan", "Green beans", "--start", "2026-05-15",
                "--days", "60", "--workspace", str(self.root),
            ]
        )
        self.assertEqual(code, 0, out)
        self.assertIn("Succession plan", out)
        self.assertIn("Safe procedure:", out)
        self.assertIn("Stop and get help:", out)
        code, out, _ = _run(
            ["garden", "succession-plan", "Green beans", "--workspace", str(self.root), "--json"]
        )
        self.assertEqual(code, 2, out)


class SwarmRound11Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.clock = FakeClock()
        self.planner = SwarmPlanner(self.root, clock=self.clock)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_brief_lists_tasks_hazards_units_and_changes_nothing(self) -> None:
        map_row = self.planner.map_create("Oak Street", cols=4, rows=4)
        map_id = map_row["id"]
        first = self.planner.task_add(map_id, "Check porch", row=1, col=1, priority=3)
        second = self.planner.task_add(map_id, "Check gate", row=0, col=2, priority=1)
        self.planner.task_add(map_id, "Check shed", row=2, col=1, priority=2)
        self.planner.cell_mark(map_id, 0, 2, "hazard", label="Downed wire")
        self.planner.cell_mark(map_id, 2, 2, "needs_help", label="Person", note="Call for help")
        self.planner.cell_mark(map_id, 3, 3, "blocked", label="Flood water")
        self.planner.marker_add(map_id, 1, 1, "Aid station", kind="note")
        sam = self.planner.unit_add("Sam", role="searcher", consent=True)
        pat = self.planner.unit_add("Pat", role="helper", consent=True)
        self.planner.unit_revoke(pat["id"])
        plan = self.planner.plan_sequential(map_id, unit_id=sam["id"])
        self.assertTrue(plan["assigned"])
        before = self.planner.status()
        brief = self.planner.brief(map_id)
        self.assertEqual(self.planner.status(), before)
        self.assertEqual(brief["map_id"], map_id)
        self.assertEqual([row["id"] for row in brief["active_tasks"]], [first["id"]])
        self.assertEqual(brief["active_tasks"][0]["assigned_unit_name"], "Sam")
        self.assertEqual(brief["open_hazard_task_ids"], [second["id"]])
        open_labels = [row["label"] for row in brief["open_tasks"]]
        self.assertEqual(open_labels, ["Check shed", "Check gate"])
        self.assertEqual(len(brief["hazard_cells"]), 2)
        self.assertEqual(len(brief["needs_help_cells"]), 1)
        self.assertEqual([row["name"] for row in brief["consenting_units"]], ["Sam"])
        self.assertEqual(len(brief["markers"]), 1)
        text = self.planner.format_brief(brief)
        self.assertIn("Swarm brief: Oak Street", text)
        self.assertIn("HAZARD CELL", text)
        self.assertIn("Needs help cells", text)
        self.assertIn("Aid station", text)
        _safety_complete(self, brief["safety"])

    def test_brief_validation_and_plain_output(self) -> None:
        with self.assertRaises(SwarmError):
            self.planner.brief("missing")
        map_row = self.planner.map_create("Empty map", cols=2, rows=2)
        text = self.planner.format_brief(self.planner.brief(map_row["id"]))
        self.assertIn("None", text)

    def test_cli_brief(self) -> None:
        def ws(*argv):
            return _run([*argv, "--workspace", str(self.root)])

        code, out, _ = ws("swarm", "map-create", "Oak Street", "--cols", "4", "--rows", "4", "--json")
        self.assertEqual(code, 0, out)
        map_id = json.loads(out)["id"]
        code, out, _ = ws("swarm", "unit-add", "Sam", "--role", "searcher", "--consent", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = ws("swarm", "task-add", "--map", map_id, "--label", "Check gate", "--row", "0", "--col", "2", "--priority", "2", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = ws("swarm", "cell-mark", map_id, "--row", "0", "--col", "2", "--cell-status", "hazard", "--label", "Wire", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = ws("swarm", "brief", map_id, "--json")
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertEqual(len(data["hazard_cells"]), 1)
        self.assertEqual(len(data["open_tasks"]), 1)
        self.assertTrue(data["open_tasks"][0]["hazard_cell"])
        code, out, _ = ws("swarm", "brief", map_id)
        self.assertEqual(code, 0, out)
        self.assertIn("Swarm brief: Oak Street", out)
        self.assertIn("Stop and get help:", out)
        self.assertIn("Source:", out)
        code, out, _ = ws("swarm", "brief", "missing", "--json")
        self.assertEqual(code, 2, out)


class OverwatchRound11Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.clock = FakeClock()
        self.overwatch = Overwatch(self.root, clock=self.clock)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _person(self, name: str = "Maya") -> dict:
        person = self.overwatch.person_add(
            name,
            consent=True,
            interval_minutes=60,
            grace_minutes=15,
            contact_label="Sam",
            last_known="Kitchen",
        )["person"]
        self.overwatch.contact_set(person["id"], contact_label="Sam", meeting_place="Front porch")
        return self.overwatch.person_show(person["id"])

    def test_review_gaps_status_and_stopped_profile(self) -> None:
        person = self._person()
        initial = self.overwatch.review()
        self.assertEqual(initial["checked"], 1)
        self.assertEqual(initial["people"][0]["status"], "no_beacon")
        self.assertEqual(initial["people"][0]["gaps"], ["no_beacon_yet"])
        self.assertFalse(initial["people"][0]["ready"])
        self.assertTrue(initial["people"][0]["contact_ready"])
        self.overwatch.beacon(person["id"])
        ready = self.overwatch.review(person["id"])
        self.assertEqual(ready["people"][0]["status"], "ok")
        self.assertEqual(ready["people"][0]["gaps"], [])
        self.assertTrue(ready["people"][0]["ready"])
        self.assertEqual(ready["messages_sent"], 0)
        self.clock.advance(70 * 60)
        watch = self.overwatch.review()
        self.assertEqual(watch["people"][0]["status"], "inactivity_watch")
        self.assertIn("check_in_late", watch["people"][0]["gaps"])
        self.assertEqual(len(watch["alerts"]), 1)
        self.assertEqual(watch["alerts"][0]["level"], "warning")
        self.clock.advance(10 * 60)
        overdue = self.overwatch.review()
        self.assertEqual(overdue["people"][0]["status"], "overdue")
        self.assertEqual(overdue["alerts"][0]["level"], "critical")
        self.assertIn("call local emergency services", overdue["alerts"][0]["stop_and_get_help"].lower())
        missing = self.overwatch.person_add("Pat", consent=True)["person"]
        self.overwatch.person_revoke(missing["id"])
        all_rows = self.overwatch.review()
        self.assertEqual(all_rows["checked"], 1)
        self.assertEqual(all_rows["reviewed"], 2)
        stopped = next(row for row in all_rows["people"] if row["person_id"] == missing["id"])
        self.assertEqual(stopped["status"], "stopped")
        self.assertIn("consent_revoked", stopped["gaps"])
        self.assertFalse(stopped["ready"])
        text = self.overwatch.format_review(ready)
        self.assertIn("Overwatch plan review", text)
        self.assertIn("Contact: Sam", text)

    def test_drill_simulates_without_state_change(self) -> None:
        person = self._person()
        self.overwatch.beacon(person["id"], location="Kitchen table")
        state_file = self.root / ".offgrid" / "field" / "overwatch.json"
        before_text = state_file.read_text(encoding="utf-8")
        before_person = self.overwatch.person_show(person["id"])
        self.clock.advance(5 * 60)
        ok = self.overwatch.drill(person["id"])
        self.assertTrue(ok["ok"])
        self.assertTrue(ok["drill"])
        self.assertFalse(ok["state_changed"])
        self.assertEqual(ok["messages_sent"], 0)
        self.assertEqual(ok["status"], "ok")
        self.assertFalse(ok["would_alert"])
        self.assertIsNone(ok["simulated_alert"])
        self.clock.advance(75 * 60)
        late = self.overwatch.drill(person["id"])
        self.assertEqual(late["status"], "overdue")
        self.assertTrue(late["would_alert"])
        self.assertEqual(late["simulated_alert"]["level"], "critical")
        _safety_complete(self, late["safety"])
        self.assertEqual(state_file.read_text(encoding="utf-8"), before_text)
        self.assertEqual(self.overwatch.person_show(person["id"]), before_person)
        self.assertIn("DRILL ONLY", self.overwatch.format_drill(late))
        with self.assertRaises(OverwatchError):
            self.overwatch.drill("missing")
        with self.assertRaises(OverwatchError):
            self.overwatch.drill(person["id"], now="not-a-time")
        self.overwatch.person_revoke(person["id"])
        with self.assertRaises(OverwatchRefused) as ctx:
            self.overwatch.drill(person["id"])
        _safety_complete(self, ctx.exception.safety)

    def test_cli_review_and_drill(self) -> None:
        def ws(*argv):
            return _run([*argv, "--workspace", str(self.root)])

        code, out, _ = ws(
            "overwatch", "person-add", "Pat", "--consent", "--interval", "60", "--grace", "15",
            "--contact", "Sam", "--last-known", "Kitchen", "--json"
        )
        self.assertEqual(code, 0, out)
        person_id = _find(json.loads(out), "person_id", "id")
        code, out, _ = ws(
            "overwatch", "contact-set", person_id, "--contact", "Sam", "--meeting-place", "Porch", "--json"
        )
        self.assertEqual(code, 0, out)
        code, out, _ = ws(
            "overwatch", "beacon", person_id, "--location", "Kitchen table",
            "--at", "2026-07-01T10:00:00Z", "--json"
        )
        self.assertEqual(code, 0, out)
        code, out, _ = ws("overwatch", "review", "--json")
        self.assertEqual(code, 1, out)
        data = json.loads(out)
        self.assertEqual(data["checked"], 1)
        self.assertEqual(data["messages_sent"], 0)
        self.assertTrue(data["alerts"])
        code, out, _ = ws("overwatch", "review")
        self.assertEqual(code, 1, out)
        self.assertIn("Overwatch plan review", out)
        self.assertIn("Stop and get help:", out)
        self.assertIn("Source:", out)
        code, out, _ = ws("overwatch", "drill", person_id, "--now", "2026-07-01T10:10:00Z", "--json")
        self.assertEqual(code, 0, out)
        drill = json.loads(out)
        self.assertTrue(drill["drill"])
        self.assertEqual(drill["status"], "ok")
        code, out, _ = ws("overwatch", "drill", person_id, "--now", "2026-07-01T12:00:00Z", "--json")
        self.assertEqual(code, 0, out)
        late = json.loads(out)
        self.assertTrue(late["would_alert"])
        self.assertFalse(late["state_changed"])
        code, out, _ = ws("overwatch", "drill", person_id, "--now", "2026-07-01T12:00:00Z")
        self.assertEqual(code, 0, out)
        self.assertIn("DRILL ONLY", out)
        self.assertIn("Stop and get help:", out)
        code, out, _ = ws("overwatch", "drill", person_id, "--now", "not-a-time", "--json")
        self.assertEqual(code, 2, out)


class WifiSenseRound11Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.clock = FakeClock()
        self.lab = WifiSenseLab(self.root, clock=self.clock)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _study(self) -> dict:
        return self.lab.study_enable("Living room", space="Living room", consent=True)["study"]

    def test_drift_check_tolerance_and_honesty(self) -> None:
        study = self._study()
        sid = study["id"]
        one = self.lab.calibration_drift(sid)
        self.assertFalse(one["sufficient"])
        self.assertEqual(one["drift_status"], "not_enough_runs")
        self.assertTrue(one["unverified"])
        self.assertFalse(one["medical_claims"])
        self.assertEqual(one["tolerance"], DEFAULT_DRIFT_TOLERANCE)
        self.lab.calibrate(sid, "empty_room", baseline=1.0, variance=0.2)
        self.lab.calibrate(sid, "fan_on", baseline=1.4, variance=0.3)
        drift = self.lab.calibration_drift(sid)
        self.assertTrue(drift["sufficient"])
        self.assertEqual(drift["baseline_spread"], 0.4)
        self.assertEqual(drift["variance_spread"], 0.1)
        self.assertTrue(drift["drift_suspected"])
        self.assertTrue(drift["baseline_drift"])
        self.assertEqual(drift["drift_status"], "drift_cue")
        self.assertEqual(drift["latest"]["label"], "fan_on")
        self.assertIn("not prove or disprove", drift["note"])
        relaxed = self.lab.calibration_drift(sid, tolerance=0.5)
        self.assertFalse(relaxed["drift_suspected"])
        self.assertEqual(relaxed["drift_status"], "within_owner_tolerance")
        zero = self.lab.calibration_drift(sid, tolerance=0.0)
        self.assertTrue(zero["drift_suspected"])
        with self.assertRaises(WifiSenseError):
            self.lab.calibration_drift(sid, tolerance=-0.1)
        with self.assertRaises(WifiSenseError):
            self.lab.calibration_drift("missing")
        with self.assertRaises(WifiSenseRefused) as ctx:
            self.lab.study_enable("Fall monitor study", consent=True)
        _safety_complete(self, ctx.exception.safety)
        self.assertEqual(len(self.lab.study_list()), 1)

    def test_report_combines_feedback_and_drift(self) -> None:
        study = self._study()
        sid = study["id"]
        self.lab.calibrate(sid, "empty_room", baseline=1.0, variance=0.2)
        self.lab.calibrate(sid, "empty_room", baseline=1.1, variance=0.2)
        self.lab.calibrate(sid, "fan_on", baseline=1.2, variance=0.25)
        first = self.lab.log_event(sid, kind="motion", observed=0.8, threshold=0.5)["event"]
        second = self.lab.log_event(sid, kind="presence", observed=0.4, threshold=0.5)["event"]
        third = self.lab.log_event(sid, kind="unknown", observed=0.6, threshold=0.5)["event"]
        self.lab.feedback(first["id"], "real")
        self.lab.feedback(second["id"], "false_alarm")
        self.lab.feedback(third["id"], "unsure")
        report = self.lab.report(sid)
        self.assertEqual(report["calibration_count"], 3)
        self.assertTrue(report["calibration_ready"])
        self.assertEqual(report["events"], 3)
        self.assertEqual(report["real"], 1)
        self.assertEqual(report["false_alarm"], 1)
        self.assertEqual(report["unsure"], 1)
        self.assertEqual(report["decided"], 2)
        self.assertEqual(report["false_alarm_rate"], 0.5)
        self.assertFalse(report["verified"])
        self.assertFalse(report["medical_claims"])
        self.assertEqual(report["drift"]["drift_status"], "within_owner_tolerance")
        self.assertIn("no radio or CSI", report["claim"])
        self.assertIn("owner feedback only", report["false_alarm_note"].lower())
        _safety_complete(self, report["safety"])
        self.assertIn("False-alarm rate (owner feedback only)", format_report(report))
        self.lab.study_disable(sid, reason="done")
        disabled = self.lab.report(sid)
        self.assertFalse(disabled["enabled"])
        self.assertFalse(disabled["consent"])
        self.assertEqual(disabled["events"], 3)

    def test_cli_drift_and_report(self) -> None:
        def ws(*argv):
            return _run([*argv, "--workspace", str(self.root)])

        code, out, _ = ws("wifi-sensing", "study-enable", "Living room", "--space", "Living room", "--consent", "--json")
        self.assertEqual(code, 0, out)
        study_id = _find(json.loads(out), "study_id", "id")
        for index, label in enumerate(("empty_room", "empty_room", "fan_on")):
            code, out, _ = ws(
                "wifi-sensing", "calibrate", "--study", study_id, "--label", label,
                "--baseline", str(1.0 + index * 0.05), "--variance", "0.2", "--samples", "5", "--json"
            )
            self.assertEqual(code, 0, out)
        code, out, _ = ws(
            "wifi-sensing", "event-log", "--study", study_id, "--kind", "motion",
            "--observed", "0.8", "--threshold", "0.5", "--json"
        )
        self.assertEqual(code, 0, out)
        event_id = json.loads(out)["event"]["id"]
        code, out, _ = ws("wifi-sensing", "feedback", "--event", event_id, "--outcome", "false_alarm", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = ws("wifi-sensing", "drift-check", "--study", study_id, "--tolerance", "0.25", "--json")
        self.assertEqual(code, 0, out)
        drift = json.loads(out)
        self.assertEqual(drift["drift_status"], "within_owner_tolerance")
        self.assertTrue(drift["unverified"])
        code, out, _ = ws("wifi-sensing", "drift-check", "--study", study_id, "--tolerance", "0.01", "--json")
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["drift_suspected"])
        code, out, _ = ws("wifi-sensing", "drift-check", "--study", study_id)
        self.assertEqual(code, 0, out)
        self.assertIn("Calibration drift check", out)
        self.assertIn("Stop and get help:", out)
        self.assertIn("Source:", out)
        code, out, _ = ws("wifi-sensing", "report", "--study", study_id, "--json")
        self.assertEqual(code, 0, out)
        report = json.loads(out)
        self.assertEqual(report["false_alarm_rate"], 1.0)
        self.assertFalse(report["verified"])
        self.assertFalse(report["medical_claims"])
        code, out, _ = ws("wifi-sensing", "report", "--study", study_id)
        self.assertEqual(code, 0, out)
        self.assertIn("Wi-Fi sensing research report", out)
        self.assertIn("owner feedback only", out.lower())
        self.assertIn("Stop and get help:", out)
        self.assertIn("Source:", out)
        code, out, _ = ws("wifi-sensing", "drift-check", "--json")
        self.assertEqual(code, 2, out)


if __name__ == "__main__":
    unittest.main()
