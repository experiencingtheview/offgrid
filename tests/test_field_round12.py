"""Tests for the round-twelve Tier 2 continuations and review fixes."""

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
from offgrid.field_meshnet import MeshNet, MeshNetError
from offgrid.field_overwatch import Overwatch
from offgrid.field_swarm import SwarmError, SwarmPlanner
from offgrid.field_wifisense import WifiSenseLab, WifiSenseRefused, format_needs_review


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


class Round12RegistrationTests(unittest.TestCase):
    def test_new_actions_are_in_help_and_parser(self) -> None:
        parser = cli.build_parser()
        expectations = {
            "mesh-internet": ("quota-report",),
            "garden": ("succession-apply",),
            "swarm": ("unit-brief",),
            "overwatch": ("beacon-history",),
            "wifi-sensing": ("needs-review",),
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
            "field_sources.py",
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


class MeshRound12Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.clock = FakeClock()
        self.net = MeshNet(self.root, clock=self.clock)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_quota_report_counts_window_and_limit(self) -> None:
        sam = self.net.add_peer("Sam", role="reader", consent=True)["peer"]
        self.net.add_peer("Relay", role="relay", consent=True)
        self.net.publish_bundle("One", "First local note", from_peer=sam["id"])
        self.net.publish_bundle("Two", "Second local note", from_peer=sam["id"])
        report = self.net.quota_report("Sam")
        self.assertEqual(report["count"], 1)
        row = report["peers"][0]
        self.assertEqual(row["recent_bundles"], 2)
        self.assertEqual(row["max_bundles"], 10)
        self.assertEqual(row["remaining"], 8)
        self.assertTrue(row["active"])
        self.assertFalse(row["at_limit"])
        self.net.set_quota(sam["id"], max_bundles=2, window_hours=24)
        capped = self.net.quota_report(sam["id"])
        self.assertTrue(capped["peers"][0]["at_limit"])
        self.assertEqual(capped["peers"][0]["remaining"], 0)
        self.assertEqual(capped["summary"]["at_limit"], 1)
        all_rows = self.net.quota_report()
        self.assertEqual(all_rows["summary"]["peers"], 2)
        self.assertEqual(all_rows["summary"]["active_peers"], 2)
        _safety_complete(self, all_rows["safety"])
        text = self.net.format_quota_report(capped)
        self.assertIn("Mesh peer quota report", text)
        self.assertIn("AT LIMIT", text)
        self.assertIn("Stop and get help:", text)
        with self.assertRaises(MeshNetError):
            self.net.quota_report("missing")

    def test_failover_all_and_broadcast_are_not_filters(self) -> None:
        sam = self.net.add_peer("Sam", role="reader", consent=True)["peer"]
        relay = self.net.add_peer("Relay", role="relay", consent=True)["peer"]
        self.net.add_peer("Library", role="source", consent=True)
        route = self.net.add_route("Library", via_peer=relay["id"], hops=2)["route"]
        bundle = self.net.publish_bundle(
            "Seed list", "Tomato seeds at the hall", from_peer=sam["id"], to_peer="Library"
        )["bundle"]
        self.net.disable_route(route["id"])
        for destination in ("all", "broadcast"):
            with self.subTest(destination=destination):
                report = self.net.failover_report(destination)
                self.assertEqual(report["summary"]["inactive_routes"], 1)
                self.assertEqual(report["summary"]["stuck_bundles"], 1)
                self.assertEqual(report["stuck_bundles"][0]["id"], bundle["id"])
        self.assertEqual(self.net.failover_report("Other")["summary"]["stuck_bundles"], 0)

    def test_cli_quota_report(self) -> None:
        def ws(*argv):
            return _run([*argv, "--workspace", str(self.root)])

        code, out, _ = ws("mesh-internet", "peer-add", "--name", "Sam", "--role", "reader", "--consent", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = ws("mesh-internet", "bundle-publish", "Local note", "--body", "Stay local", "--peer", "Sam", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = ws("mesh-internet", "quota-report", "--json")
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertEqual(data["summary"]["peers"], 1)
        self.assertEqual(data["peers"][0]["recent_bundles"], 1)
        code, out, _ = ws("mesh-internet", "quota-report", "Sam")
        self.assertEqual(code, 0, out)
        self.assertIn("Mesh peer quota report", out)
        self.assertIn("Stop and get help:", out)
        self.assertIn("Source:", out)
        code, out, _ = ws("mesh-internet", "quota-report", "missing", "--json")
        self.assertEqual(code, 2, out)


class GardenRound12Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.clock = FakeClock()
        self.planner = GardenPlanner(self.root, clock=self.clock)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_apply_succession_saves_rounds_and_forecast_sees_them(self) -> None:
        data = self.planner.apply_succession(
            "Green beans",
            "2026-05-15",
            days_to_maturity=60,
            interval_days=14,
            rounds=3,
            window_days=7,
            variety="Provider",
            bed="East bed",
            note="second sowing",
        )
        self.assertEqual(data["count"], 3)
        self.assertEqual([row["planted_date"] for row in data["created"]], ["2026-05-15", "2026-05-29", "2026-06-12"])
        self.assertEqual(len({row["id"] for row in data["created"]}), 3)
        self.assertEqual(self.planner.status()["plantings"], 3)
        forecast = self.planner.forecast(as_of="2026-07-01", days_ahead=30)
        self.assertEqual(forecast["total_plantings"], 3)
        self.assertEqual(len(forecast["upcoming"]), 2)
        _safety_complete(self, data["safety"])

    def test_succession_apply_refuses_at_limit_without_changes(self) -> None:
        state_dir = self.root / ".offgrid" / "field"
        state_dir.mkdir(parents=True, exist_ok=True)
        state_file = state_dir / "garden.json"
        rows = [
            {
                "id": f"p{index}",
                "name": "Beans",
                "planted_date": "2026-05-01",
                "days_to_maturity": 60,
                "window_days": 7,
            }
            for index in range(299)
        ]
        state_file.write_text(
            json.dumps({"version": 1, "plantings": rows, "harvests": [], "plans": []}),
            encoding="utf-8",
        )
        before = state_file.read_text(encoding="utf-8")
        with self.assertRaises(GardenError):
            self.planner.apply_succession(
                "Green beans", "2026-05-15", days_to_maturity=60, interval_days=14, rounds=2
            )
        self.assertEqual(state_file.read_text(encoding="utf-8"), before)
        self.assertEqual(len(self.planner.list_plantings()), 299)

    def test_succession_plain_shows_variety_bed_and_note(self) -> None:
        plan = self.planner.succession_plan(
            "Green beans", "2026-05-15", days_to_maturity=60, rounds=1,
            variety="Provider", bed="East bed", as_of="2026-07-01", note="second sowing",
        )
        text = self.planner.format_succession(plan)
        self.assertIn("Variety: Provider", text)
        self.assertIn("Bed: East bed", text)
        self.assertIn("Note: second sowing", text)

    def test_cli_succession_apply(self) -> None:
        code, out, _ = _run(
            [
                "garden", "succession-apply", "Green beans", "--start", "2026-05-15",
                "--days", "60", "--interval-days", "14", "--rounds", "2",
                "--json", "--workspace", str(self.root),
            ]
        )
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertEqual(data["count"], 2)
        self.assertEqual(len(data["created"]), 2)
        code, out, _ = _run(
            [
                "garden", "succession-apply", "Radish", "--start", "2026-05-15",
                "--days", "30", "--rounds", "1", "--workspace", str(self.root),
            ]
        )
        self.assertEqual(code, 0, out)
        self.assertIn("Succession applied for Radish", out)
        self.assertIn("Safe procedure:", out)
        self.assertIn("Stop and get help:", out)
        self.assertIn("Source:", out)
        code, out, _ = _run(["garden", "succession-apply", "Radish", "--json", "--workspace", str(self.root)])
        self.assertEqual(code, 2, out)


class SwarmRound12Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.clock = FakeClock()
        self.planner = SwarmPlanner(self.root, clock=self.clock)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_unit_brief_tasks_hazards_and_revoked_unit(self) -> None:
        map_row = self.planner.map_create("Oak Street", cols=4, rows=4)
        map_id = map_row["id"]
        task = self.planner.task_add(map_id, "Check porch", row=1, col=1, priority=3, note="knock first")
        self.planner.cell_mark(map_id, 0, 2, "hazard", label="Downed wire")
        sam = self.planner.unit_add("Sam", role="searcher", consent=True)
        self.planner.plan_sequential(map_id, unit_id=sam["id"])
        before = self.planner.status()
        brief = self.planner.unit_brief(sam["id"])
        self.assertEqual(self.planner.status(), before)
        self.assertTrue(brief["unit"]["active"])
        self.assertEqual(brief["task_count"], 1)
        self.assertEqual(brief["active_tasks"][0]["id"], task["id"])
        self.assertEqual(brief["active_tasks"][0]["map_name"], "Oak Street")
        self.assertEqual(len(brief["hazard_cells"]), 1)
        self.assertEqual(brief["hazard_cells"][0]["label"], "Downed wire")
        self.assertEqual(brief["messages_sent"], 0)
        _safety_complete(self, brief["safety"])
        text = self.planner.format_unit_brief(brief)
        self.assertIn("Swarm unit brief: Sam", text)
        self.assertIn("Check porch", text)
        self.assertIn("Downed wire", text)
        self.assertIn("Stop and get help:", text)
        self.planner.unit_revoke(sam["id"])
        stopped = self.planner.unit_brief(sam["id"])
        self.assertFalse(stopped["unit"]["active"])
        self.assertEqual(stopped["task_count"], 0)
        with self.assertRaises(SwarmError):
            self.planner.unit_brief("missing")

    def test_cli_unit_brief(self) -> None:
        def ws(*argv):
            return _run([*argv, "--workspace", str(self.root)])

        code, out, _ = ws("swarm", "map-create", "Oak Street", "--cols", "4", "--rows", "4", "--json")
        self.assertEqual(code, 0, out)
        map_id = json.loads(out)["id"]
        code, out, _ = ws("swarm", "unit-add", "Sam", "--role", "searcher", "--consent", "--json")
        self.assertEqual(code, 0, out)
        unit_id = _find(json.loads(out), "unit_id", "id")
        code, out, _ = ws("swarm", "task-add", "--map", map_id, "--label", "Check gate", "--row", "1", "--col", "1", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = ws("swarm", "plan-sequential", "--map", map_id, "--unit", unit_id, "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = ws("swarm", "unit-brief", unit_id, "--json")
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertEqual(data["task_count"], 1)
        code, out, _ = ws("swarm", "unit-brief", unit_id)
        self.assertEqual(code, 0, out)
        self.assertIn("Swarm unit brief: Sam", out)
        self.assertIn("Stop and get help:", out)
        self.assertIn("Source:", out)
        code, out, _ = ws("swarm", "unit-brief", "missing", "--json")
        self.assertEqual(code, 2, out)


class OverwatchRound12Tests(unittest.TestCase):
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
        return person

    def test_beacon_history_gaps_and_plain_format(self) -> None:
        person = self._person()
        empty = self.overwatch.beacon_history(person["id"])
        self.assertEqual(empty["count"], 0)
        self.overwatch.beacon(person["id"], at="2026-07-01T10:00:00Z", location="Kitchen")
        self.overwatch.beacon(person["id"], at="2026-07-01T11:30:00Z", location="Porch", note="moved")
        self.overwatch.beacon(person["id"], at="2026-07-01T12:00:00Z")
        history = self.overwatch.beacon_history(person["id"])
        self.assertEqual(history["count"], 3)
        self.assertIsNone(history["beacons"][0]["gap_minutes"])
        self.assertEqual(history["beacons"][1]["gap_minutes"], 90.0)
        self.assertTrue(history["beacons"][1]["late_gap"])
        self.assertEqual(history["beacons"][2]["gap_minutes"], 30.0)
        self.assertFalse(history["beacons"][2]["late_gap"])
        self.assertEqual(history["late_gaps"], 1)
        self.assertEqual(history["messages_sent"], 0)
        _safety_complete(self, history["safety"])
        self.overwatch.beacon(person["id"], at="2026-07-01T09:00:00Z")
        sorted_history = self.overwatch.beacon_history(person["id"])
        self.assertTrue(sorted_history["beacons"][0]["at"].startswith("2026-07-01T09:00"))
        self.assertEqual(sorted_history["beacons"][2]["gap_minutes"], 90.0)
        self.assertTrue(sorted_history["beacons"][2]["late_gap"])
        self.assertEqual(sorted_history["late_gaps"], 1)
        text = self.overwatch.format_history(history)
        self.assertIn("Beacon history for Maya", text)
        self.assertIn("LATE", text)
        self.assertIn("Stop and get help:", text)

    def test_review_and_drill_plain_safety_not_duplicated(self) -> None:
        person = self._person()
        self.overwatch.beacon(person["id"])
        self.clock.advance(75 * 60)
        review = self.overwatch.review(person["id"])
        self.assertEqual(len(review["alerts"]), 1)
        self.assertEqual(review["alerts"][0]["name"], "Maya")
        text = self.overwatch.format_review(review)
        self.assertEqual(text.count("Safe procedure:"), 1)
        self.assertEqual(text.count(review["alerts"][0]["safe_procedure"]), 1)
        drill = self.overwatch.drill(person["id"], now=_iso_at(self.clock))
        drill_text = self.overwatch.format_drill(drill)
        self.assertEqual(drill_text.count("Safe procedure:"), 1)
        self.assertEqual(drill_text.count(drill["simulated_alert"]["safe_procedure"]), 1)

    def test_cli_review_exit_code_and_beacon_history(self) -> None:
        def ws(*argv):
            return _run([*argv, "--workspace", str(self.root)])

        code, out, _ = ws(
            "overwatch", "person-add", "Pat", "--consent", "--interval", "60", "--grace", "15",
            "--contact", "Sam", "--last-known", "Kitchen", "--json"
        )
        self.assertEqual(code, 0, out)
        person_id = _find(json.loads(out), "person_id", "id")
        code, out, _ = ws("overwatch", "beacon", person_id, "--at", "2020-01-01T00:00:00Z", "--location", "Kitchen", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = ws("overwatch", "beacon", person_id, "--at", "2020-01-01T02:00:00Z", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = ws("overwatch", "beacon-history", person_id, "--json")
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertEqual(data["count"], 2)
        self.assertEqual(data["late_gaps"], 1)
        code, out, _ = ws("overwatch", "beacon-history", person_id)
        self.assertEqual(code, 0, out)
        self.assertIn("Beacon history for Pat", out)
        self.assertIn("LATE", out)
        self.assertIn("Stop and get help:", out)
        code, out, _ = ws("overwatch", "review", "--json")
        self.assertEqual(code, 1, out)
        self.assertFalse(json.loads(out)["ok"])
        code, out, _ = ws("overwatch", "beacon-history", "--json")
        self.assertEqual(code, 2, out)


class WifiSenseRound12Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.clock = FakeClock()
        self.lab = WifiSenseLab(self.root, clock=self.clock)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_needs_review_and_feedback_note_screening(self) -> None:
        study = self.lab.study_enable("Living room", space="Living room", consent=True)["study"]
        sid = study["id"]
        first = self.lab.log_event(sid, kind="motion", observed=0.8, threshold=0.5)["event"]
        second = self.lab.log_event(sid, kind="presence", observed=0.4, threshold=0.5)["event"]
        queue = self.lab.needs_review(sid)
        self.assertEqual(queue["unreviewed"], 2)
        self.assertFalse(queue["verified"])
        self.assertFalse(queue["medical_claims"])
        _safety_complete(self, queue["safety"])
        self.lab.feedback(first["id"], "real")
        after = self.lab.needs_review(sid)
        self.assertEqual(after["unreviewed"], 1)
        self.assertEqual(after["events"][0]["id"], second["id"])
        all_studies = self.lab.needs_review()
        self.assertEqual(all_studies["unreviewed"], 1)
        self.assertEqual(all_studies["study_id"], "")
        with self.assertRaises(WifiSenseRefused) as ctx:
            self.lab.feedback(second["id"], "real", note="fall detector worked")
        _safety_complete(self, ctx.exception.safety)
        self.assertEqual(self.lab.needs_review(sid)["unreviewed"], 1)
        self.assertEqual(self.lab.show_event(second["id"])["outcome"], "unreviewed")
        text = format_needs_review(after)
        self.assertIn("needing owner feedback", text)
        self.assertIn("Verified: no", text)
        self.assertIn("Stop and get help:", text)

    def test_cli_needs_review_and_feedback_refusal(self) -> None:
        def ws(*argv):
            return _run([*argv, "--workspace", str(self.root)])

        code, out, _ = ws("wifi-sensing", "study-enable", "Living room", "--space", "Living room", "--consent", "--json")
        self.assertEqual(code, 0, out)
        study_id = _find(json.loads(out), "study_id", "id")
        code, out, _ = ws(
            "wifi-sensing", "event-log", "--study", study_id, "--kind", "motion",
            "--observed", "0.8", "--threshold", "0.5", "--json"
        )
        self.assertEqual(code, 0, out)
        event_id = json.loads(out)["event"]["id"]
        code, out, _ = ws("wifi-sensing", "needs-review", "--study", study_id, "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["unreviewed"], 1)
        code, out, _ = ws("wifi-sensing", "needs-review", "--study", study_id)
        self.assertEqual(code, 0, out)
        self.assertIn("needing owner feedback", out)
        self.assertIn("Stop and get help:", out)
        self.assertIn("Source:", out)
        code, out, _ = ws(
            "wifi-sensing", "feedback", "--event", event_id, "--outcome", "real",
            "--note", "fall detector worked", "--json"
        )
        self.assertEqual(code, 1, out)
        data = json.loads(out)
        self.assertTrue(data["refused"])
        self.assertEqual(data["medical_claims"], False)
        code, out, _ = ws("wifi-sensing", "needs-review", "--study", study_id, "--json")
        self.assertEqual(json.loads(out)["unreviewed"], 1)


if __name__ == "__main__":
    unittest.main()
