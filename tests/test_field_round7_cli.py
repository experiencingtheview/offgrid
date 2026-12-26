"""CLI wiring and smoke tests for the round-seven field commands."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from offgrid import cli, field_sources

ROUND7_COMMANDS = (
    "sky",
    "soil",
    "sound",
    "water",
    "survival",
    "market",
    "interchange",
    "quiet",
    "first-aid",
    "sleep",
)

ROUND7_MODULES = (
    "field_sky.py",
    "field_soil.py",
    "field_sound.py",
    "field_water.py",
    "field_survival.py",
    "field_market.py",
    "field_interchange.py",
    "field_quiet.py",
    "field_first_aid.py",
    "field_sleep.py",
)


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def _ident(data):
    if isinstance(data, dict):
        for key in ("id",):
            if data.get(key):
                return data[key]
        for key in ("item", "part", "clip", "test", "dream"):
            value = data.get(key)
            if isinstance(value, dict) and value.get("id"):
                return value["id"]
    return ""


class Round7CliRegistrationTests(unittest.TestCase):
    def test_commands_are_registered_and_have_help(self) -> None:
        parser = cli.build_parser()
        for name in ROUND7_COMMANDS:
            with self.subTest(name=name):
                self.assertIn(name, cli.COMMANDS)
                self.assertIn(f"offgrid {name}", cli.HELP)
                self.assertTrue(callable(cli.COMMANDS[name]))
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as ctx:
                        parser.parse_args([name, "--help"])
                    self.assertEqual(ctx.exception.code, 0)

    def test_round7_modules_have_no_network_imports(self) -> None:
        root = Path(__file__).resolve().parent.parent / "offgrid"
        banned = (
            "import urllib",
            "import requests",
            "import socket",
            "import http.client",
            "from urllib",
            "from http",
        )
        for filename in ROUND7_MODULES:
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


class Round7CliFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _ws(self, *argv):
        return _run([*argv, "--workspace", str(self.root)])

    def test_sky_stars_and_iss_message(self) -> None:
        code, out, _ = self._ws(
            "sky", "stars", "--lat", "40", "--lon", "-105", "--at", "2026-12-21T03:00:00Z", "--json"
        )
        self.assertEqual(code, 0, out)
        self.assertTrue(out.strip())
        code, out, _ = self._ws("sky", "iss", "--lat", "40", "--lon", "-105", "--json")
        self.assertIn(code, (0, 2), out)
        low = out.lower()
        self.assertIn("tle", low)

    def test_soil_test_and_amendment_check(self) -> None:
        code, out, _ = self._ws("soil", "test-add", "--ph", "6.2", "--use", "garden", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("soil", "interpret", "--json")
        self.assertIn(code, (0, 1), out)
        self.assertIn("ph", out.lower())
        code, out, _ = self._ws("soil", "amendment-check", "wood_ash", "--ph", "7.2", "--json")
        self.assertEqual(code, 1, out)
        self.assertIn("wood", out.lower())

    def test_sound_import_and_search(self) -> None:
        clip = self.root / "creek.wav"
        clip.write_bytes(b"RIFF" + b"\x00" * 120)
        code, out, _ = self._ws("sound", "enable", "--consent", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws(
            "sound", "import", "--file", str(clip), "--title", "Creek", "--place", "east wash", "--json"
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("sound", "search", "creek", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("Creek", out)

    def test_water_source_and_treatment(self) -> None:
        code, out, _ = self._ws(
            "water", "add-source", "Roof rain", "--kind", "rain", "--tested", "untested", "--json"
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("water", "treatment", "--json")
        self.assertEqual(code, 0, out)
        low = out.lower()
        self.assertIn("boil", low)
        self.assertIn("1 minute", low)
        code, out, _ = self._ws("water", "plan", "--json")
        self.assertIn(code, (0, 1), out)

    def test_survival_heat_index(self) -> None:
        code, out, _ = self._ws("survival", "heat", "--temp-f", "96", "--humidity", "65", "--json")
        self.assertEqual(code, 1, out)
        data = json.loads(out)
        low = out.lower()
        self.assertIn("heat", low)
        self.assertTrue(data.get("alerts"))

    def test_market_item_label_and_sale(self) -> None:
        code, out, _ = self._ws(
            "market",
            "item-add",
            "Tomatoes",
            "--quantity",
            "10",
            "--unit",
            "lb",
            "--price",
            "3.50",
            "--currency",
            "USD",
            "--json",
        )
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        ident = _ident(data) or data.get("item_id")
        self.assertTrue(ident, out)
        target = self.root / "labels.txt"
        code, out, _ = self._ws(
            "market", "labels", "--out", str(target), "--format", "text", "--seller", "Sam", "--json"
        )
        self.assertEqual(code, 0, out)
        self.assertTrue(target.is_file())
        self.assertIn("Tomatoes", target.read_text(encoding="utf-8"))
        self.assertIn("3.50", target.read_text(encoding="utf-8"))
        code, out, _ = self._ws("market", "sale", ident, "--amount", "2", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("market", "summary", "--json")
        self.assertEqual(code, 0, out)

    def test_interchange_brake_warning(self) -> None:
        code, out, _ = self._ws(
            "interchange",
            "add",
            "--part",
            "Front brake pads",
            "--oem",
            "BP-1",
            "--donor",
            "2010 Civic",
            "--fits",
            "2010 Civic",
            "--json",
        )
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        ident = _ident(data) or data.get("part_id")
        self.assertTrue(ident, out)
        code, out, _ = self._ws("interchange", "fit", ident, "--target", "2010 Civic", "--json")
        self.assertEqual(code, 0, out)
        low = out.lower()
        self.assertIn("inspection", low)

    def test_quiet_consent_and_critical_pass(self) -> None:
        code, out, _ = self._ws("quiet", "enable", "--consent", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("quiet", "schedule", "--start", "22:00", "--end", "06:00", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws(
            "quiet", "check", "--level", "critical", "--title", "CO alarm", "--json"
        )
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertTrue(data.get("allowed"))
        self.assertIn("alarm", out.lower())

    def test_first_aid_start_next_stop(self) -> None:
        code, out, _ = self._ws("first-aid", "list", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("bleeding", out)
        code, out, _ = self._ws("first-aid", "start", "bleeding", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("emergency", out.lower())
        code, out, _ = self._ws("first-aid", "next", "--json")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("first-aid", "stop", "--json")
        self.assertEqual(code, 0, out)

    def test_sleep_dream_and_coach(self) -> None:
        code, out, _ = self._ws(
            "sleep", "dream-add", "--title", "River", "--text", "I dreamed of a river.", "--json"
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("sleep", "dream-search", "RIVER", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("River", out)
        code, out, _ = self._ws(
            "sleep", "sleep-add", "--date", "2026-12-20", "--hours", "5.5", "--json"
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("sleep", "coach", "--json")
        self.assertEqual(code, 1, out)
        low = out.lower()
        self.assertIn("doctor", low)
        self.assertIn("why", low)


if __name__ == "__main__":
    unittest.main()
