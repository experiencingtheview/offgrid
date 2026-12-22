"""CLI wiring and smoke tests for the round-eight phone-hub field commands."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from offgrid import cli, field_sources
from offgrid.field_convoy import Convoy

ROUND8_COMMANDS = ("angel", "land-time", "telepathy", "blackout", "house-heal")

ROUND8_MODULES = (
    "field_angel.py",
    "field_landtime.py",
    "field_telepathy.py",
    "field_blackout.py",
    "field_househeal.py",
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


class Round8CliRegistrationTests(unittest.TestCase):
    def test_commands_are_registered_and_have_help(self) -> None:
        parser = cli.build_parser()
        for name in ROUND8_COMMANDS:
            with self.subTest(name=name):
                self.assertIn(name, cli.COMMANDS)
                self.assertIn(f"offgrid {name}", cli.HELP)
                self.assertTrue(callable(cli.COMMANDS[name]))
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as ctx:
                        parser.parse_args([name, "--help"])
                    self.assertEqual(ctx.exception.code, 0)

    def test_round8_modules_have_no_network_imports(self) -> None:
        root = Path(__file__).resolve().parent.parent / "offgrid"
        banned = (
            "import urllib",
            "import requests",
            "import socket",
            "import http.client",
            "from urllib",
            "from http",
        )
        for filename in ROUND8_MODULES:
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


class Round8CliFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _ws(self, *argv):
        return _run([*argv, "--workspace", str(self.root)])

    def test_angel_baseline_two_signals_and_private_camera_refusal(self) -> None:
        code, out, _ = self._ws(
            "angel",
            "setup",
            "--person",
            "Grandma",
            "--consent",
            "--contacts",
            "Jane 555-0100, Sam 555-0101",
            "--json",
        )
        self.assertEqual(code, 0, out)
        self.assertIn("Jane 555-0100", out)
        code, out, _ = self._ws(
            "angel", "add-signal", "--signal", "hall_motion", "--kind", "motion", "--zone", "hall", "--json"
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws(
            "angel", "add-signal", "--signal", "front_door", "--kind", "door", "--zone", "hall", "--json"
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws(
            "angel", "add-signal", "--signal", "bath_cam", "--kind", "camera", "--zone", "bathroom", "--json"
        )
        self.assertNotEqual(code, 0, out)
        self.assertIn("private", out.lower())
        for _ in range(5):
            for signal in ("hall_motion", "front_door"):
                code, out, _ = self._ws(
                    "angel",
                    "observe",
                    "--signal",
                    signal,
                    "--active",
                    "yes",
                    "--routine",
                    "yes",
                    "--at",
                    "2026-12-20T10:00:00Z",
                    "--json",
                )
                self.assertEqual(code, 0, out)
        code, out, _ = self._ws(
            "angel",
            "observe",
            "--signal",
            "hall_motion",
            "--active",
            "yes",
            "--routine",
            "no",
            "--at",
            "2026-12-21T02:05:00Z",
            "--json",
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws(
            "angel",
            "observe",
            "--signal",
            "front_door",
            "--active",
            "yes",
            "--routine",
            "no",
            "--at",
            "2026-12-21T02:05:30Z",
            "--json",
        )
        self.assertEqual(code, 1, out)
        data = json.loads(out)
        self.assertTrue(data.get("check"))
        code, out, _ = self._ws("angel", "check", "--at", "2026-12-21T02:10:00Z", "--json")
        self.assertEqual(code, 1, out)
        data = json.loads(out)
        escalated = data.get("escalated") or []
        self.assertTrue(escalated, out)
        self.assertEqual(escalated[0].get("messages_sent"), 0)
        self.assertIn("Jane 555-0100", out)
        self.assertIn("call", out.lower())

    def test_land_time_capture_search_voice_and_cycle(self) -> None:
        code, out, _ = self._ws("land-time", "enable", "--consent", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws(
            "land-time", "capture", "Dawn rain", "--place", "east field", "--tag", "rain", "--routine", "yes", "--json"
        )
        self.assertEqual(code, 0, out)
        ident = _ident(json.loads(out), "id", "event")
        self.assertTrue(ident, out)
        code, out, _ = self._ws("land-time", "list", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("Dawn rain", out)
        code, out, _ = self._ws("land-time", "search", "rain", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("Dawn rain", out)
        code, out, _ = self._ws("land-time", "voice-search", "--heard", "east field", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("Dawn rain", out)
        code, out, _ = self._ws("land-time", "cycle", "--keep", "10", "--json")
        self.assertEqual(code, 0, out)

    def test_telepathy_and_blackout_cli_flow(self) -> None:
        Convoy(self.root).create("Oak Street", "Rig A")
        code, out, _ = self._ws("telepathy", "share", "position", "--on", "--consent", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("telepathy", "position", "--lat", "40.0", "--lon", "-105.0", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("telepathy", "share", "pin", "--on", "--consent", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws(
            "telepathy", "send-pin", "Water point", "--lat", "40.01", "--lon", "-105.01", "--json"
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("telepathy", "status", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("last_heard", out.lower())

        code, out, _ = self._ws("blackout", "share", "--on", "--consent", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("blackout", "press", "--text", "Power out on Oak Street", "--need", "water", "--json")
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out).get("active_blackout"))
        code, out, _ = self._ws("blackout", "drill-start", "Fall drill", "--scenario", "two hour outage", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("blackout", "post", "--event", "status", "--text", "drill check", "--drill", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("blackout", "drill-end", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("blackout", "resolve", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("blackout", "board", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("Power out on Oak Street", out)
        code, out, _ = self._ws("blackout", "safety", "--json")
        self.assertEqual(code, 0, out)
        for field in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertIn(field, out)

    def test_house_heal_power_swap_and_gas_stop(self) -> None:
        before = self.root / "before.jpg"
        after = self.root / "after.jpg"
        before.write_bytes(b"\xff\xd8before-photo")
        after.write_bytes(b"\xff\xd8after-photo")
        code, out, _ = self._ws("house-heal", "detect", "Power is out", "--zone", "kitchen", "--json")
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        ident = _ident(data, "id", "incident_id") or data["incident"]["id"]
        code, out, _ = self._ws(
            "house-heal", "reroute", "--incident", ident, "--option", "generator", "--json"
        )
        self.assertEqual(code, 0, out)
        self.assertIn("20", out)
        code, out, _ = self._ws("house-heal", "guide", "--incident", ident, "--json")
        self.assertEqual(code, 0, out)
        for step in json.loads(out)["steps"]:
            code, out, _ = self._ws("house-heal", "step-done", "--incident", ident, "--step", str(step["number"]), "--json")
            self.assertEqual(code, 0, out)
        code, out, _ = self._ws(
            "house-heal",
            "swap-add",
            "--incident",
            ident,
            "--name",
            "Battery module",
            "--before",
            str(before),
            "--after",
            str(after),
            "--confirm",
            "--json",
        )
        self.assertEqual(code, 0, out)
        swap_id = _ident(json.loads(out), "id", "swap")
        self.assertTrue(swap_id, out)
        self.assertEqual(before.read_bytes()[:2], b"\xff\xd8")
        code, out, _ = self._ws(
            "house-heal",
            "verify",
            "--incident",
            ident,
            "--checks-confirmed",
            "--swap-id",
            swap_id,
            "--json",
        )
        self.assertEqual(code, 0, out)
        self.assertIn("not a safety certification", out.lower())

        code, out, _ = self._ws("house-heal", "detect", "Gas smell near stove", "--json")
        self.assertEqual(code, 1, out)
        data = json.loads(out)
        self.assertEqual(data["status"], "stop_and_get_help")
        for field in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertIn(field, out)
        gas_id = _ident(data, "id", "incident_id") or data["incident"]["id"]
        code, out, _ = self._ws("house-heal", "guide", "--incident", gas_id, "--json")
        for step in json.loads(out)["steps"]:
            code, out, _ = self._ws("house-heal", "step-done", "--incident", gas_id, "--step", str(step["number"]), "--json")
            self.assertEqual(code, 0, out)
        code, out, _ = self._ws(
            "house-heal", "verify", "--incident", gas_id, "--checks-confirmed", "--json"
        )
        self.assertEqual(code, 1, out)
        self.assertIn("signoff", out.lower())

    def test_shared_radio_cli_between_two_rigs(self) -> None:
        shared = self.root / "shared-radio.jsonl"
        rig_a = self.root / "rig-a"
        rig_b = self.root / "rig-b"
        rig_a.mkdir()
        rig_b.mkdir()
        convoy_a = Convoy(rig_a, radio_path=shared)
        convoy_a.create("Oak Street", "Rig A")
        Convoy(rig_b, radio_path=shared).join(
            convoy_a.invite_code(), consent=True, label="Rig B"
        )
        for argv in (
            ("telepathy", "share", "position", "--on", "--consent"),
            ("telepathy", "position", "--lat", "40.0", "--lon", "-105.0"),
            ("blackout", "share", "--on", "--consent"),
            ("blackout", "press", "--text", "Oak Street is dark"),
        ):
            code, out, _ = _run([*argv, "--workspace", str(rig_a), "--radio", str(shared), "--json"])
            self.assertEqual(code, 0, out)
        code, out, _ = _run(
            ["telepathy", "receive", "--workspace", str(rig_b), "--radio", str(shared), "--json"]
        )
        self.assertEqual(code, 0, out)
        self.assertGreaterEqual(len(json.loads(out).get("accepted") or []), 1)
        code, out, _ = _run(
            ["telepathy", "peers", "--workspace", str(rig_b), "--radio", str(shared), "--json"]
        )
        self.assertEqual(code, 0, out)
        self.assertIn("Rig A", out)
        code, out, _ = _run(
            ["blackout", "board", "--workspace", str(rig_b), "--radio", str(shared), "--json"]
        )
        self.assertEqual(code, 0, out)
        self.assertIn("Oak Street is dark", out)


if __name__ == "__main__":
    unittest.main()
