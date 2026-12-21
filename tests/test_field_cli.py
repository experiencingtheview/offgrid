"""CLI wiring and plain-language smoke tests for the round-two field commands."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from offgrid import cli

FIELD_COMMANDS = (
    "update",
    "health",
    "digest",
    "guardian",
    "power",
    "voice",
    "convoy",
    "parts",
    "repair",
)


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class FieldCliRegistrationTests(unittest.TestCase):
    def test_commands_are_registered_and_have_help(self) -> None:
        parser = cli.build_parser()
        for name in FIELD_COMMANDS:
            with self.subTest(name=name):
                self.assertIn(name, cli.COMMANDS)
                self.assertIn(f"offgrid {name}", cli.HELP)
                self.assertTrue(callable(cli.COMMANDS[name]))
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as ctx:
                        parser.parse_args([name, "--help"])
                    self.assertEqual(ctx.exception.code, 0)

    def test_power_keeps_its_own_model_and_workspace_flags(self) -> None:
        args = cli.build_parser().parse_args(
            ["power", "add", "Garage gen", "--model", "GP6500", "--workspace", "/tmp/ws"]
        )
        self.assertEqual(args.model, "GP6500")
        self.assertEqual(args.workspace, "/tmp/ws")


class FieldCliFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_health_digest_flow(self) -> None:
        code, out, _ = _run(["health", "check", "--workspace", str(self.root), "--json"])
        report = json.loads(out)
        self.assertIn(code, (0, 1))
        self.assertTrue(report["provisional"])
        self.assertIn("score", report)
        code, out, _ = _run(
            ["health", "record-tests", "--workspace", str(self.root), "--passed", "5", "--failed", "0"]
        )
        self.assertEqual(code, 0)
        self.assertIn("5 passed", out)
        code, out, _ = _run(
            ["digest", "record", "--workspace", str(self.root), "--title", "Test note", "--category", "decision"]
        )
        self.assertEqual(code, 0)
        code, out, _ = _run(["digest", "show", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["counts"]["decision"], 1)

    def test_guardian_with_simulator(self) -> None:
        devices = self.root / ".offgrid" / "devices.json"
        devices.parent.mkdir(parents=True)
        devices.write_text(
            json.dumps(
                {
                    "policy": "auto",
                    "devices": [
                        {
                            "name": "cabin",
                            "adapter": "simulator",
                            "values": {"temp": 3.0, "leak": True, "valve": True},
                            "points": {
                                "temp": {"kind": "sensor", "unit": "C"},
                                "leak": {"kind": "binary_sensor"},
                                "valve": {"kind": "switch", "writable": True},
                            },
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        code, out, _ = _run(
            [
                "guardian",
                "setup",
                "--workspace",
                str(self.root),
                "--device",
                "cabin",
                "--temperature-point",
                "temp",
                "--leak-point",
                "leak",
                "--valve-point",
                "valve",
                "--confirm-readings",
                "1",
            ]
        )
        self.assertEqual(code, 0, out)
        code, out, _ = _run(["guardian", "run", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 1)  # critical leak
        result = json.loads(out)
        self.assertEqual(result["level"], "critical")
        self.assertEqual(result["valve_action"], "closed")
        code, out, _ = _run(["guardian", "override", "on", "--workspace", str(self.root)])
        self.assertEqual(code, 0)
        self.assertIn("Manual override is on", out)
        code, out, _ = _run(["guardian", "thresholds", "--workspace", str(self.root)])
        self.assertEqual(code, 0)
        self.assertIn("FEMA", out)

    def test_power_autostart_is_closed_by_default(self) -> None:
        code, out, _ = _run(
            ["power", "add", "Garage gen", "--workspace", str(self.root), "--make", "Generac"]
        )
        self.assertEqual(code, 0, out)
        code, out, _ = _run(
            ["power", "autostart", "garage-gen", "--reason", "battery low", "--workspace", str(self.root), "--json"]
        )
        self.assertIn(code, (0, 1))
        data = json.loads(out)
        self.assertFalse(data.get("allowed", False))

    def test_voice_is_opt_in_and_routes_command(self) -> None:
        code, out, _ = _run(["voice", "status", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertFalse(data.get("enabled"))
        code, out, _ = _run(
            ["voice", "command", "hey offgrid alert me", "--workspace", str(self.root)]
        )
        self.assertEqual(code, 1)
        self.assertIn("enable", out.lower())
        code, out, _ = _run(["voice", "enable", "--workspace", str(self.root)])
        self.assertEqual(code, 0)
        code, out, _ = _run(
            ["voice", "command", "hey offgrid alert me", "--workspace", str(self.root), "--json"]
        )
        self.assertEqual(code, 0, out)

    def test_convoy_shares_nothing_by_default(self) -> None:
        code, out, _ = _run(
            [
                "convoy",
                "create",
                "Trail run",
                "--member",
                "Rig A",
                "--workspace",
                str(self.root),
                "--json",
            ]
        )
        self.assertEqual(code, 0, out)
        code, out, _ = _run(["convoy", "status", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertIn("coverage", json.dumps(data).lower())
        self.assertFalse(data.get("share_alerts", False))
        self.assertFalse(data.get("share_location", False))

    def test_parts_add_export_and_hazard_banner(self) -> None:
        code, out, _ = _run(
            [
                "parts",
                "add",
                "Old microwave capacitor",
                "--category",
                "electronics",
                "--workspace",
                str(self.root),
            ]
        )
        self.assertEqual(code, 0, out)
        self.assertIn("HAZARDOUS", out.upper())
        code, out, _ = _run(["parts", "list", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0)
        entries = json.loads(out)
        if isinstance(entries, dict):
            entries = entries.get("entries") or entries.get("parts") or []
        self.assertEqual(len(entries), 1)
        ident = entries[0]["id"]
        target = self.root / "share.json"
        code, out, _ = _run(
            ["parts", "export", ident, "--out", str(target), "--workspace", str(self.root)]
        )
        self.assertEqual(code, 0, out)
        self.assertTrue(target.is_file())

    def test_repair_stops_on_safety_critical_description(self) -> None:
        code, out, _ = _run(
            [
                "repair",
                "start",
                "--item",
                "propane heater",
                "--symptom",
                "smell gas near the stove",
                "--workspace",
                str(self.root),
                "--json",
            ]
        )
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertTrue(data.get("stop") or data.get("kind") == "stop" or "STOP" in json.dumps(data))
        text = json.dumps(data).lower()
        self.assertNotIn('"steps": [\n    "', text)

    def test_update_check_missing_pack_is_plain(self) -> None:
        code, out, _ = _run(["update", "check", str(self.root / "missing.zip")])
        self.assertEqual(code, 1)
        self.assertTrue(out.strip())
        self.assertNotIn("Traceback", out)


if __name__ == "__main__":
    unittest.main()
