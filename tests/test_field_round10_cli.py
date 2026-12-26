"""CLI wiring and smoke tests for the round-ten Tier 2 field commands."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from offgrid import cli, field_sources
from offgrid.field_convoy import Convoy

ROUND10_COMMANDS = (
    "mesh-internet",
    "garden",
    "swarm",
    "overwatch",
    "wifi-sensing",
)

ROUND10_MODULES = (
    "field_meshnet.py",
    "field_garden.py",
    "field_swarm.py",
    "field_overwatch.py",
    "field_wifisense.py",
)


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


class Round10CliRegistrationTests(unittest.TestCase):
    def test_commands_are_registered_and_have_help(self) -> None:
        parser = cli.build_parser()
        for name in ROUND10_COMMANDS:
            with self.subTest(name=name):
                self.assertIn(name, cli.COMMANDS)
                self.assertIn(f"offgrid {name}", cli.HELP)
                self.assertTrue(callable(cli.COMMANDS[name]))
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as ctx:
                        parser.parse_args([name, "--help"])
                    self.assertEqual(ctx.exception.code, 0)

    def test_round10_modules_have_no_network_imports(self) -> None:
        root = Path(__file__).resolve().parent.parent / "offgrid"
        banned = (
            "import urllib",
            "import requests",
            "import socket",
            "import http.client",
            "from urllib",
            "from http",
        )
        for filename in ROUND10_MODULES:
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
        self.assertEqual(len(field_sources.ROUND10_SOURCES), 12)


class Round10CliFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _ws(self, *argv):
        return _run([*argv, "--workspace", str(self.root)])

    def test_mesh_internet_keys_route_bundle_report_and_hidden_convoy_key(self) -> None:
        code, out, _ = self._ws(
            "mesh-internet", "configure", "Block mesh", "--mode", "store_and_forward", "--max-hops", "4", "--json"
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("mesh-internet", "key-create", "Sam", "--json")
        self.assertEqual(code, 0, out)
        key_data = json.loads(out)
        key_id = _find(key_data, "key_id")
        access_key = key_data.get("access_key") or _find(key_data, "access_key")
        self.assertTrue(key_id and access_key, out)
        state_text = (self.root / ".offgrid" / "field" / "meshnet.json").read_text(encoding="utf-8")
        self.assertNotIn(access_key, state_text)
        code, out, _ = self._ws(
            "mesh-internet", "peer-add", "--name", "Relay", "--role", "relay", "--key-id", key_id, "--consent", "--json"
        )
        self.assertEqual(code, 0, out)
        peer_id = _find(json.loads(out), "peer_id", "id")
        self.assertTrue(peer_id, out)
        code, out, _ = self._ws("mesh-internet", "route-add", "library", "--via", peer_id, "--hops", "2", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws(
            "mesh-internet", "bundle-publish", "Seed list", "--body", "Tomato and bean seeds at the hall.", "--peer", peer_id, "--json"
        )
        self.assertEqual(code, 0, out)
        bundle_id = _find(json.loads(out), "bundle_id", "id")
        self.assertTrue(bundle_id, out)
        code, out, _ = self._ws(
            "mesh-internet", "report-add", "--bundle", bundle_id, "--reporter", "Sam", "--reason", "spam", "--category", "spam", "--json"
        )
        self.assertEqual(code, 0, out)
        Convoy(self.root).create("Test convoy")
        code, out, _ = self._ws("mesh-internet", "status", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("[hidden]", out)
        code, out, _ = self._ws("mesh-internet", "safety", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("WPA3", out)

    def test_garden_forecast_harvest_and_preservation_gate(self) -> None:
        code, out, _ = self._ws(
            "garden", "add-planting", "Green beans", "--planted", "2026-05-01", "--days", "70", "--window-days", "7", "--json"
        )
        self.assertEqual(code, 0, out)
        planting_id = _find(json.loads(out), "planting_id", "id")
        self.assertTrue(planting_id, out)
        code, out, _ = self._ws("garden", "forecast", "--as-of", "2026-07-05", "--days-ahead", "30", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("Green beans", out)
        code, out, _ = self._ws("garden", "harvest-add", "--planting", planting_id, "--quantity", "5", "--unit", "lb", "--date", "2026-07-12", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("garden", "harvest-summary", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("lb", out)
        code, out, _ = self._ws(
            "garden",
            "preserve-plan",
            "--produce",
            "Green beans",
            "--method",
            "can",
            "--acidity",
            "low",
            "--equipment",
            "pressure_canner",
            "--tested-recipe",
            "--json",
        )
        self.assertEqual(code, 0, out)
        self.assertIn("10 minutes", out)
        code, out, _ = self._ws(
            "garden",
            "preserve-plan",
            "--produce",
            "Green beans",
            "--method",
            "can",
            "--acidity",
            "low",
            "--equipment",
            "boiling_water_canner",
            "--tested-recipe",
            "--json",
        )
        self.assertEqual(code, 1, out)
        self.assertIn("why", out)

    def test_swarm_mapping_sequential_and_coordinated(self) -> None:
        code, out, _ = self._ws("swarm", "map-create", "Oak Street", "--cols", "4", "--rows", "4", "--json")
        self.assertEqual(code, 0, out)
        map_id = _find(json.loads(out), "map_id", "id")
        self.assertTrue(map_id, out)
        code, out, _ = self._ws(
            "swarm", "cell-mark", map_id, "--row", "0", "--col", "1", "--cell-status", "hazard", "--label", "Downed wire", "--json"
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("swarm", "task-add", "--map", map_id, "--label", "Check porch", "--row", "1", "--col", "1", "--priority", "3", "--json")
        self.assertEqual(code, 0, out)
        task_a = _find(json.loads(out), "task_id", "id")
        code, out, _ = self._ws("swarm", "task-add", "--map", map_id, "--label", "Check shed", "--row", "2", "--col", "2", "--priority", "2", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("swarm", "unit-add", "Sam", "--role", "searcher", "--consent", "--json")
        self.assertEqual(code, 0, out)
        unit_a = _find(json.loads(out), "unit_id", "id")
        code, out, _ = self._ws("swarm", "unit-add", "Lee", "--role", "mapper", "--consent", "--json")
        self.assertEqual(code, 0, out)
        unit_b = _find(json.loads(out), "unit_id", "id")
        code, out, _ = self._ws("swarm", "plan-sequential", "--map", map_id, "--unit", unit_a, "--json")
        self.assertEqual(code, 0, out)
        self.assertIn(task_a, out)
        code, out, _ = self._ws("swarm", "plan-coordinated", "--map", map_id, "--units", f"{unit_a},{unit_b}", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("assignments", out)
        code, out, _ = self._ws("swarm", "safety", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("flood water", out.lower())

    def test_overwatch_beacon_check_and_drone_refusal(self) -> None:
        code, out, _ = self._ws(
            "overwatch",
            "person-add",
            "Pat",
            "--consent",
            "--interval",
            "60",
            "--grace",
            "15",
            "--contact",
            "Sam",
            "--last-known",
            "Kitchen",
            "--json",
        )
        self.assertEqual(code, 0, out)
        person_id = _find(json.loads(out), "person_id", "id")
        self.assertTrue(person_id, out)
        code, out, _ = self._ws(
            "overwatch", "beacon", person_id, "--location", "Kitchen table", "--at", "2026-12-22T09:00:00Z", "--json"
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("overwatch", "check", "--now", "2026-12-22T12:00:00Z", "--json")
        self.assertEqual(code, 1, out)
        self.assertIn("overdue", out.lower())
        self.assertIn('"messages_sent": 0', out)
        code, out, _ = self._ws("overwatch", "drone-note", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("400", out)
        code, out, _ = self._ws("overwatch", "drone-command", "fly over the yard", "--json")
        self.assertEqual(code, 1, out)
        self.assertIn("why", out)

    def test_wifi_sensing_calibration_feedback_and_medical_refusal(self) -> None:
        code, out, _ = self._ws(
            "wifi-sensing", "study-enable", "Living room", "--space", "Living room", "--consent", "--json"
        )
        self.assertEqual(code, 0, out)
        study_id = _find(json.loads(out), "study_id", "id")
        self.assertTrue(study_id, out)
        for index, label in enumerate(("empty", "walk", "fan"), 1):
            code, out, _ = self._ws(
                "wifi-sensing", "calibrate", "--study", study_id, "--label", label, "--baseline", str(index), "--variance", "0.2", "--samples", "5", "--json"
            )
            self.assertEqual(code, 0, out)
        code, out, _ = self._ws("wifi-sensing", "calibration-status", "--study", study_id, "--json")
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out).get("calibration_ready"))
        code, out, _ = self._ws(
            "wifi-sensing",
            "event-log",
            "--study",
            study_id,
            "--kind",
            "motion",
            "--observed",
            "0.8",
            "--threshold",
            "0.5",
            "--classification",
            "detected",
            "--json",
        )
        self.assertEqual(code, 0, out)
        event_data = json.loads(out)
        event_id = _find(event_data.get("event", {}), "event_id", "id") or _find(event_data, "event_id")
        self.assertFalse(event_data.get("verified"))
        self.assertIn("unverified", out.lower())
        code, out, _ = self._ws("wifi-sensing", "feedback", "--event", event_id, "--outcome", "false_alarm", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("wifi-sensing", "summary", "--study", study_id, "--json")
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertEqual(data.get("false_alarm_rate"), 1.0)
        self.assertFalse(data.get("medical_claims"))
        code, out, _ = self._ws("wifi-sensing", "event-log", "--study", study_id, "--kind", "fall", "--json")
        self.assertEqual(code, 1, out)
        self.assertIn("why", out)
        code, out, _ = self._ws("wifi-sensing", "research-note", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("no wi-fi radio", out.lower())


if __name__ == "__main__":
    unittest.main()
