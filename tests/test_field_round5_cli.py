"""CLI wiring and smoke tests for the round-five field commands."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from offgrid import cli, field_sources

ROUND5_COMMANDS = (
    "translator",
    "tools",
    "weather",
    "greenhouse",
    "medical",
    "livestock",
    "seeds",
    "workshop",
    "camp",
    "story",
)

ROUND5_MODULES = (
    "field_translator.py",
    "field_tool_ledger.py",
    "field_weather.py",
    "field_greenhouse.py",
    "field_medical.py",
    "field_livestock.py",
    "field_seed.py",
    "field_workshop.py",
    "field_camp.py",
    "field_story.py",
)


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class Round5CliRegistrationTests(unittest.TestCase):
    def test_commands_are_registered_and_have_help(self) -> None:
        parser = cli.build_parser()
        for name in ROUND5_COMMANDS:
            with self.subTest(name=name):
                self.assertIn(name, cli.COMMANDS)
                self.assertIn(f"offgrid {name}", cli.HELP)
                self.assertTrue(callable(cli.COMMANDS[name]))
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as ctx:
                        parser.parse_args([name, "--help"])
                    self.assertEqual(ctx.exception.code, 0)

    def test_round5_modules_have_no_network_imports(self) -> None:
        root = Path(__file__).resolve().parent.parent / "offgrid"
        banned = ("import urllib", "import requests", "import socket", "import http.client", "from urllib", "from http")
        for filename in ROUND5_MODULES:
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


class Round5CliFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _ws(self, *argv, env=None):
        old = {}
        if env:
            for key, value in env.items():
                old[key] = os.environ.get(key)
                os.environ[key] = value
        try:
            return _run([*argv, "--workspace", str(self.root)])
        finally:
            for key, value in old.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def test_translator_list_and_show(self) -> None:
        code, out, _ = self._ws("translator", "list", "--category", "emergency", "--lang", "es", "--json")
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertTrue(data)

    def test_tools_ledger_flow(self) -> None:
        code, out, _ = self._ws("tools", "add", "Torque wrench", "--json")
        self.assertEqual(code, 0, out)
        added = json.loads(out)
        ident = added.get("id") or added.get("tool", {}).get("id")
        self.assertTrue(ident)
        code, out, _ = self._ws("tools", "lend", ident, "--to", "Ana", "--due", "2020-01-01", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("tools", "overdue", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("Torque wrench", out)
        code, out, _ = self._ws("tools", "list", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("Torque wrench", out)

    def test_weather_record_and_alerts(self) -> None:
        code, out, _ = self._ws(
            "weather", "setup", "--note", "arroyo behind camp", "--wind-warn-mph", "25", "--json"
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("weather", "record", "--temp-c", "4", "--rain-mm", "3", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("weather", "alerts", "--json")
        self.assertIn(code, (0, 1), out)
        low = out.lower()
        self.assertIn("frost", low)
        self.assertIn("arroyo", low)

    def test_greenhouse_reading_and_evaluate(self) -> None:
        code, out, _ = self._ws(
            "greenhouse",
            "setup",
            "--zone",
            "north",
            "--vent-open-c",
            "28",
            "--fan-on-c",
            "30",
            "--water-below-pct",
            "25",
            "--json",
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws(
            "greenhouse", "reading", "--zone", "north", "--temp-c", "31", "--moisture-pct", "20", "--json"
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("greenhouse", "evaluate", "--zone", "north", "--json")
        self.assertIn(code, (0, 1), out)
        data = json.loads(out)
        self.assertEqual(data["zone"], "north")
        self.assertTrue(data["actions"])

    def test_medical_vault_flow_and_share_confirm(self) -> None:
        env = {"OG_TEST_MED_PASS": "correct-horse-battery-staple"}
        base = ["--passphrase-env", "OG_TEST_MED_PASS", "--json"]
        code, out, _ = self._ws("medical", "init", "--consent", *base, env=env)
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws(
            "medical",
            "add",
            "--section",
            "medications",
            "--name",
            "Aspirin",
            "--dose",
            "81 mg",
            *base,
            env=env,
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("medical", "status", "--json")
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["exists"])
        code, out, _ = self._ws(
            "medical", "share", "--sections", "medications", "--owner-name", "Sam", *base, env=env
        )
        self.assertEqual(code, 1, out)
        code, out, _ = self._ws(
            "medical",
            "share",
            "--sections",
            "medications",
            "--owner-name",
            "Sam",
            "--confirm",
            *base,
            env=env,
        )
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertIn("Aspirin", data["payload"])
        self.assertTrue(data["svg"].lstrip().startswith("<svg"))

    def test_livestock_fence_breach(self) -> None:
        code, out, _ = self._ws("livestock", "setup", "north", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("livestock", "fence", "north", "--status", "breach", "--json")
        self.assertIn(code, (0, 1), out)
        code, out, _ = self._ws("livestock", "check", "--json")
        self.assertEqual(code, 1, out)
        low = out.lower()
        self.assertIn("breach", low)
        self.assertIn("why", low)

    def test_seed_ledger_flow(self) -> None:
        code, out, _ = self._ws(
            "seeds", "planting-add", "Tomato", "--variety", "Roma", "--sow-date", "2026-04-01", "--json"
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("seeds", "summary", "--json")
        self.assertEqual(code, 0, out)
        self.assertGreaterEqual(json.loads(out).get("plantings", 0), 1)

    def test_workshop_warns_and_prints_safe_path(self) -> None:
        code, out, _ = self._ws(
            "workshop",
            "check",
            "--tool",
            "Table saw",
            "--rotating-tool",
            "on",
            "--eye-protection",
            "no",
            "--guard",
            "fitted",
            "--solvent",
            "none",
            "--json",
        )
        self.assertEqual(code, 1, out)
        data = json.loads(out)
        self.assertFalse(data["safe_to_start"])
        warning = data["warnings"][0]
        self.assertEqual(warning["id"], "eye-protection")
        for key in ("why", "recognize", "safe_setup", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(warning[key], key)
        code, out, _ = self._ws("workshop", "setup")
        self.assertEqual(code, 0, out)
        self.assertIn("OSHA", out)

    def test_camp_plan_flow(self) -> None:
        code, out, _ = self._ws("camp", "create", "Base camp", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws(
            "camp",
            "add-rig",
            "Rig A",
            "--water-l",
            "50",
            "--people",
            "2",
            "--days",
            "2",
            "--power-wh",
            "1000",
            "--fuel-l",
            "20",
            "--json",
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("camp", "plan", "--json")
        self.assertIn(code, (0, 1), out)
        plan = json.loads(out)
        self.assertIn("resources", plan)
        self.assertIn("water", plan["resources"])

    def test_story_add_search_and_backup(self) -> None:
        code, out, _ = self._ws(
            "story",
            "add",
            "--title",
            "First winter",
            "--speaker",
            "Grandpa",
            "--text",
            "We melted snow for water.",
            "--tag",
            "water",
            "--json",
        )
        self.assertEqual(code, 0, out)
        added = json.loads(out)
        ident = added.get("id") or added.get("story", {}).get("id")
        code, out, _ = self._ws("story", "search", "SNOW", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("First winter", out)
        target = self.root / "stories-backup.json"
        code, out, _ = self._ws("story", "backup", "--out", str(target), "--json")
        self.assertEqual(code, 0, out)
        self.assertTrue(target.is_file())
        code, out, _ = self._ws("story", "verify", "--file", str(target), "--json")
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["ok"])
        code, out, _ = self._ws("story", "show", ident, "--json")
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
