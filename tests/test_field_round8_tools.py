"""Tests for the ten Round 8 household and community field tools."""

from __future__ import annotations

import argparse
import io
import json
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from offgrid import (
    cli,
    field_batterycommons,
    field_bulletin,
    field_compost,
    field_fenceline,
    field_herbgarden,
    field_loadsecure,
    field_penpal,
    field_r8common,
    field_r13common,
    field_rainbarrels,
    field_skilltree,
    field_smokeguardian,
    field_sources,
)

COMMANDS = (
    "compost-brain",
    "rain-barrels",
    "fence-line",
    "herb-garden",
    "load-secure",
    "bulletin",
    "battery-commons",
    "smoke-guardian",
    "skill-tree",
    "pen-pal",
)

TOOLS = {
    "compost-brain": {
        "module": field_compost,
        "file": "field_compost.py",
        "key": "piles",
        "list": "pile-list",
        "secret": "Backlog",
        "seed": ("pile-add", "--name", "Backlog", "--note", "grass clippings", "--consent", "--consent-by", "Sam"),
        "second": ("pile-add", "--name", "Second pile", "--note", "dry leaves"),
        "cap": "MAX_PILES",
        "long": ("pile-add", "--name", "Long pile", "--note", "{long}", "--consent", "--consent-by", "Sam"),
    },
    "rain-barrels": {
        "module": field_rainbarrels,
        "file": "field_rainbarrels.py",
        "key": "barrels",
        "list": "barrel-list",
        "secret": "North Barrel",
        "seed": ("barrel-add", "--name", "North Barrel", "--capacity-gal", "55", "--use", "garden", "--note", "screened", "--consent", "--consent-by", "Sam"),
        "second": ("barrel-add", "--name", "South barrel", "--capacity-gal", "50", "--use", "garden"),
        "cap": "MAX_BARRELS",
        "long": ("barrel-add", "--name", "Long barrel", "--capacity-gal", "55", "--use", "garden", "--note", "{long}", "--consent", "--consent-by", "Sam"),
    },
    "fence-line": {
        "module": field_fenceline,
        "file": "field_fenceline.py",
        "key": "lines",
        "list": "line-list",
        "secret": "North Pasture",
        "seed": ("line-add", "--name", "North Pasture", "--kind", "wire", "--note", "four posts", "--consent", "--consent-by", "Sam"),
        "second": ("line-add", "--name", "South pasture", "--kind", "wood"),
        "cap": "MAX_LINES",
        "long": ("line-add", "--name", "Long fence", "--note", "{long}", "--consent", "--consent-by", "Sam"),
    },
    "herb-garden": {
        "module": field_herbgarden,
        "file": "field_herbgarden.py",
        "key": "beds",
        "list": "bed-list",
        "secret": "Kitchen Bed",
        "seed": ("bed-add", "--name", "Kitchen Bed", "--sun", "full", "--soil", "moist", "--note", "near path", "--consent", "--consent-by", "Sam"),
        "second": ("bed-add", "--name", "Shade bed", "--sun", "shade", "--soil", "moist"),
        "cap": "MAX_BEDS",
        "long": ("bed-add", "--name", "Long bed", "--note", "{long}", "--consent", "--consent-by", "Sam"),
    },
    "load-secure": {
        "module": field_loadsecure,
        "file": "field_loadsecure.py",
        "key": "loads",
        "list": "load-list",
        "secret": "Lumber Load",
        "seed": ("load-add", "--name", "Lumber Load", "--kind", "lumber", "--weight-lb", "800", "--tiedowns", "2", "--wll-lb", "500", "--edge-protection", "yes", "--damaged", "no", "--note", "flatbed", "--consent", "--consent-by", "Sam"),
        "second": ("load-add", "--name", "Box load", "--kind", "boxes", "--weight-lb", "100", "--tiedowns", "1"),
        "cap": "MAX_LOADS",
        "long": ("load-add", "--name", "Long load", "--kind", "boxes", "--weight-lb", "100", "--tiedowns", "1", "--note", "{long}", "--consent", "--consent-by", "Sam"),
    },
    "bulletin": {
        "module": field_bulletin,
        "file": "field_bulletin.py",
        "key": "bulletins",
        "list": "bulletin-list",
        "secret": "Tool Library Open",
        "seed": ("bulletin-add", "Tool Library Open", "--body", "Bring hand tools to the hall on Saturday morning.", "--author", "Hall group", "--kind", "notice", "--consent", "--consent-by", "Sam"),
        "second": ("bulletin-add", "Second Notice", "--body", "Another general community notice."),
        "cap": "MAX_BULLETINS",
        "long": ("bulletin-add", "Long notice", "--body", "{long}", "--consent", "--consent-by", "Sam"),
    },
    "battery-commons": {
        "module": field_batterycommons,
        "file": "field_batterycommons.py",
        "key": "batteries",
        "list": "battery-list",
        "secret": "18V Pack",
        "seed": ("battery-add", "--name", "18V Pack", "--chemistry", "li-ion", "--voltage-v", "18", "--condition", "good", "--note", "yellow case", "--consent", "--consent-by", "Sam"),
        "second": ("battery-add", "--name", "12V pack", "--chemistry", "li-ion", "--voltage-v", "12"),
        "cap": "MAX_BATTERIES",
        "long": ("battery-add", "--name", "Long pack", "--note", "{long}", "--consent", "--consent-by", "Sam"),
    },
    "smoke-guardian": {
        "module": field_smokeguardian,
        "file": "field_smokeguardian.py",
        "key": "plans",
        "list": "plan-list",
        "secret": "Bedroom Clean Room",
        "seed": ("plan-set", "--household", "adult with asthma", "--clean-room", "Bedroom Clean Room", "--filter", "yes", "--evacuation-plan", "Go to the community center", "--note", "check filters", "--consent", "--consent-by", "Sam"),
        "second": ("plan-set", "--household", "two adults", "--clean-room", "Front room", "--filter", "yes"),
        "cap": "MAX_PLANS",
        "long": ("plan-set", "--household", "adult", "--note", "{long}", "--consent", "--consent-by", "Sam"),
    },
    "skill-tree": {
        "module": field_skilltree,
        "file": "field_skilltree.py",
        "key": "nodes",
        "list": "node-list",
        "secret": "Garden Basics",
        "seed": ("node-add", "--name", "Garden Basics", "--category", "food", "--status", "practiced", "--note", "learned from neighbor", "--consent", "--consent-by", "Sam"),
        "second": ("node-add", "--name", "Seed saving", "--category", "food", "--status", "planned"),
        "cap": "MAX_NODES",
        "long": ("node-add", "--name", "Long skill", "--note", "{long}", "--consent", "--consent-by", "Sam"),
    },
    "pen-pal": {
        "module": field_penpal,
        "file": "field_penpal.py",
        "key": "pals",
        "list": "pal-list",
        "secret": "Pen Pal Sam",
        "seed": ("pal-add", "--name", "Pen Pal Sam", "--interests", "gardening, books", "--contact-preference", "community board", "--note", "likes letters", "--consent", "--consent-by", "Sam"),
        "second": ("pal-add", "--name", "Pen Pal Alex", "--interests", "music"),
        "cap": "MAX_PALS",
        "long": ("pal-add", "--name", "Long pal", "--note", "{long}", "--consent", "--consent-by", "Sam"),
    },
}

BANNED_IMPORTS = (
    "import urllib",
    "import requests",
    "import socket",
    "import http.client",
    "import ftplib",
    "import smtplib",
    "import imaplib",
    "from urllib",
    "from http",
    "from requests",
    "from socket",
)


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def _ws(root, *argv):
    code, out, err = _run([*argv, "--workspace", str(root), "--json"])
    try:
        data = json.loads(out) if out.strip() else {}
    except ValueError as exc:
        raise AssertionError(f"not JSON for {argv}: {out!r} {err!r}") from exc
    return code, data


def _state_path(root, tool):
    return Path(root) / ".offgrid" / "field" / tool["module"].STATE_FILENAME


def _seeded(root, command):
    tool = TOOLS[command]
    code, data = _ws(root, command, *tool["seed"])
    if code != 0:
        raise AssertionError((command, data))
    return data


class Round8RegistrationTests(unittest.TestCase):
    def test_commands_registered_and_have_help(self) -> None:
        parser = cli.build_parser()
        for name in COMMANDS:
            with self.subTest(name=name):
                self.assertIn(name, cli.COMMANDS)
                self.assertIn(f"offgrid {name}", cli.HELP)
                self.assertTrue(callable(cli.COMMANDS[name]))
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as ctx:
                        parser.parse_args([name, "--help"])
                    self.assertEqual(ctx.exception.code, 0)

    def test_action_lists_match_help_and_docs(self) -> None:
        parser = cli.build_parser()
        sub = next(
            action for action in parser._actions if isinstance(action, argparse._SubParsersAction)
        )
        docs = (Path(__file__).resolve().parent.parent / "docs" / "FIELD_TOOLS.md").read_text(encoding="utf-8")
        for command in COMMANDS:
            with self.subTest(command=command):
                choices = None
                for action in sub.choices[command]._actions:
                    if action.dest == "action" and getattr(action, "choices", None):
                        choices = list(action.choices)
                self.assertIsNotNone(choices)
                help_match = re.search(rf"offgrid {re.escape(command)} \[([^\]]+)\]", cli.HELP)
                docs_match = re.search(rf"offgrid {re.escape(command)} \[([^\]]+)\]", docs)
                self.assertIsNotNone(help_match, command)
                self.assertIsNotNone(docs_match, command)
                self.assertEqual(help_match.group(1).split("|"), choices)
                self.assertEqual(docs_match.group(1).split("|"), choices)

    def test_modules_have_no_network_imports(self) -> None:
        root = Path(__file__).resolve().parent.parent / "offgrid"
        for filename in [tool["file"] for tool in TOOLS.values()] + ["field_r8common.py", "field_r13common.py"]:
            text = (root / filename).read_text(encoding="utf-8")
            for needle in BANNED_IMPORTS:
                with self.subTest(module=filename, needle=needle):
                    self.assertNotIn(needle, text)

    def test_new_sources_are_official_and_https(self) -> None:
        self.assertGreaterEqual(len(field_sources.ROUND8_LOCAL_SOURCES), 13)
        for source_id, row in field_sources.ROUND8_LOCAL_SOURCES.items():
            with self.subTest(source=source_id):
                for key in ("publisher", "title", "url", "supports"):
                    self.assertTrue(str(row.get(key, "")).strip(), key)
                self.assertTrue(row["url"].startswith("https://"), row["url"])
                host = row["url"].split("/")[2].lower()
                self.assertTrue(
                    any(
                        host == allowed or host.endswith("." + allowed)
                        for allowed in field_sources.OFFICIAL_HOSTS
                    ),
                    f"{source_id} host is not official: {host}",
                )

    def test_all_safety_sources_are_official_and_blocks_are_complete(self) -> None:
        for tool in TOOLS.values():
            module = tool["module"]
            with self.subTest(module=module.__name__):
                block = module.SAFETY
                for key in ("hazard", "why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
                    self.assertTrue(block.get(key), key)
                self.assertEqual([row["id"] for row in block["sources"]], list(module.SOURCE_IDS))
                for source_id in module.SOURCE_IDS:
                    self.assertIn(source_id, field_sources.SOURCES)
                for row in block["sources"]:
                    self.assertTrue(row["url"].startswith("https://"), row["url"])
                    host = row["url"].split("/")[2].lower()
                    self.assertTrue(
                        any(
                            host == allowed or host.endswith("." + allowed)
                            for allowed in field_sources.OFFICIAL_HOSTS
                        ),
                        f"{row['id']} host is not official: {host}",
                    )
                    for key in ("publisher", "title", "supports"):
                        self.assertTrue(row[key].strip(), key)

    def test_status_safety_and_sources_work_for_all_commands(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for command in COMMANDS:
                with self.subTest(command=command):
                    code, data = _ws(root, command, "status")
                    self.assertEqual(code, 0, data)
                    self.assertTrue(data["ok"])
                    self.assertTrue(data["safety"]["stop_and_get_help"])
                    code, data = _ws(root, command, "safety")
                    self.assertEqual(code, 0, data)
                    self.assertTrue(data["stop_and_get_help"])
                    self.assertTrue(data["sources"])
                    code, data = _ws(root, command, "sources")
                    self.assertEqual(code, 0, data)
                    self.assertTrue(data["sources"])
                    for row in data["sources"]:
                        self.assertTrue(row["url"].startswith("https://"))

    def test_corrupt_state_preserved_for_all_commands(self) -> None:
        for command in COMMANDS:
            tool = TOOLS[command]
            with self.subTest(command=command):
                with tempfile.TemporaryDirectory() as td:
                    root = Path(td)
                    state = _state_path(root, tool)
                    state.parent.mkdir(parents=True, exist_ok=True)
                    broken = "{not valid json"
                    state.write_text(broken, encoding="utf-8")
                    code, data = _ws(root, command, "status")
                    self.assertEqual(code, 2, data)
                    self.assertFalse(data["ok"])
                    self.assertIn("could not be read", data["error"])
                    self.assertEqual(state.read_text(encoding="utf-8"), broken)

    def test_wrong_version_state_preserved_for_all_commands(self) -> None:
        for command in COMMANDS:
            tool = TOOLS[command]
            with self.subTest(command=command):
                with tempfile.TemporaryDirectory() as td:
                    root = Path(td)
                    _seeded(root, command)
                    state = _state_path(root, tool)
                    raw = json.loads(state.read_text(encoding="utf-8"))
                    raw["version"] = 999
                    broken = json.dumps(raw, ensure_ascii=False)
                    state.write_text(broken, encoding="utf-8")
                    code, data = _ws(root, command, "status")
                    self.assertEqual(code, 2, data)
                    self.assertFalse(data["ok"])
                    self.assertIn("unsupported version", data["error"])
                    self.assertEqual(state.read_text(encoding="utf-8"), broken)

    def test_malformed_inner_state_preserved_for_all_commands(self) -> None:
        for command in COMMANDS:
            tool = TOOLS[command]
            with self.subTest(command=command):
                with tempfile.TemporaryDirectory() as td:
                    root = Path(td)
                    _seeded(root, command)
                    state = _state_path(root, tool)
                    raw = json.loads(state.read_text(encoding="utf-8"))
                    raw[tool["key"]] = list(raw[tool["key"]]) + ["not-an-object"]
                    malformed = json.dumps(raw, ensure_ascii=False)
                    state.write_text(malformed, encoding="utf-8")
                    code, data = _ws(root, command, "status")
                    self.assertEqual(code, 2, data)
                    self.assertFalse(data["ok"])
                    self.assertIn(f"malformed {tool['key']} list", data["error"])
                    self.assertEqual(state.read_text(encoding="utf-8"), malformed)

    def test_malformed_consent_record_preserved(self) -> None:
        for command in COMMANDS:
            tool = TOOLS[command]
            with self.subTest(command=command):
                with tempfile.TemporaryDirectory() as td:
                    root = Path(td)
                    _seeded(root, command)
                    state = _state_path(root, tool)
                    raw = json.loads(state.read_text(encoding="utf-8"))
                    raw["consent"] = "not-a-record"
                    malformed = json.dumps(raw, ensure_ascii=False)
                    state.write_text(malformed, encoding="utf-8")
                    code, data = _ws(root, command, "status")
                    self.assertEqual(code, 2, data)
                    self.assertFalse(data["ok"])
                    self.assertIn("malformed consent record", data["error"])
                    self.assertEqual(state.read_text(encoding="utf-8"), malformed)

    def test_consent_required_revoke_hidden_markers_and_reconsent(self) -> None:
        for command in COMMANDS:
            tool = TOOLS[command]
            with self.subTest(command=command):
                with tempfile.TemporaryDirectory() as td:
                    root = Path(td)
                    without_consent = [arg for arg in tool["seed"] if arg not in ("--consent", "--consent-by", "Sam")]
                    code, data = _ws(root, command, *without_consent)
                    self.assertEqual(code, 1, data)
                    self.assertTrue(data["refused"])
                    self.assertFalse(_state_path(root, tool).exists())

                    _seeded(root, command)
                    secret = tool["secret"]
                    code, data = _ws(root, command, "revoke")
                    self.assertEqual(code, 0, data)
                    self.assertTrue(data["ok"])
                    code, data = _ws(root, command, "status")
                    self.assertEqual(code, 0, data)
                    self.assertTrue(data["content_hidden"])
                    self.assertNotIn(secret, json.dumps(data, ensure_ascii=False))

                    code, data = _ws(root, command, tool["list"])
                    self.assertEqual(code, 0, data)
                    rows = data[tool["key"]]
                    self.assertEqual(rows, [])
                    code, data = _ws(root, command, tool["list"], "--all")
                    self.assertEqual(code, 0, data)
                    rows = data[tool["key"]]
                    self.assertTrue(rows)
                    self.assertTrue(all(row.get("content_hidden") is True for row in rows))
                    self.assertNotIn(secret, json.dumps(data, ensure_ascii=False))
                    self.assertTrue(all(set(row) == {"id", "content_hidden"} for row in rows), rows)

                    code, data = _ws(root, command, "reconsent")
                    self.assertEqual(code, 1, data)
                    self.assertTrue(data["refused"])
                    code, data = _ws(root, command, "reconsent", "--consent", "--consent-by", "Sam")
                    self.assertEqual(code, 0, data)
                    code, data = _ws(root, command, tool["list"])
                    self.assertEqual(code, 0, data)
                    self.assertTrue(data[tool["key"]])
                    self.assertIn(secret, json.dumps(data, ensure_ascii=False))

    def test_overlong_text_refused_without_truncation(self) -> None:
        long_text = "x" * 5000
        for command in COMMANDS:
            tool = TOOLS[command]
            with self.subTest(command=command):
                with tempfile.TemporaryDirectory() as td:
                    root = Path(td)
                    args = tuple(long_text if part == "{long}" else part for part in tool["long"])
                    code, data = _ws(root, command, *args)
                    self.assertEqual(code, 2, data)
                    self.assertFalse(data["ok"])
                    self.assertIn("too long", data["error"])
                    self.assertFalse(_state_path(root, tool).exists())

    def test_cap_refusal_keeps_existing_records(self) -> None:
        for command in COMMANDS:
            tool = TOOLS[command]
            with self.subTest(command=command):
                with tempfile.TemporaryDirectory() as td:
                    root = Path(td)
                    with mock.patch.object(tool["module"], tool["cap"], 1):
                        _seeded(root, command)
                        code, data = _ws(root, command, *tool["second"])
                        self.assertEqual(code, 1, data)
                        self.assertTrue(data["refused"])
                        self.assertIn("full", data["error"])
                        code, data = _ws(root, command, tool["list"])
                        self.assertEqual(code, 0, data)
                        self.assertEqual(len(data[tool["key"]]), 1)

    def test_contact_detail_helper_refuses_private_contacts(self) -> None:
        self.assertEqual(field_r8common.reject_contact_text("general hall notice", "body", ValueError), "general hall notice")
        for plain in (
            "1234567890 gallons",
            "lot code 5551234567 raised today",
            "count 1 2 3 4 5 6 7 8 9 0 will not match",
            "order 12345678901 shipped",
            "meet on 2027-01-10",
            "part 1234-5678",
        ):
            with self.subTest(plain=plain):
                self.assertEqual(
                    field_r8common.reject_contact_text(plain, "body", ValueError), plain
                )
        for bad in (
            "call 555-123-4567",
            "call (555) 123-4567",
            "call (555)123-4567",
            "call 555.123.4567",
            "call 555 123 4567",
            "call 1-555-123-4567",
            "call +1 555 123 4567",
            "call +15551234567",
            "call +44 20 7946 0958",
            "call 44 20 7946 0958",
            "call 0044 20 7946 0958",
            "mail helper@example.com",
            "see https://example.test/page",
            "visit 12 Main Street",
            "ZIP 12345",
            "meet at 40.7128, -74.0060",
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    field_r8common.reject_contact_text(bad, "body", ValueError)
        with self.assertRaises(ValueError):
            field_r8common.reject_contact_text("x" * 401, "body", ValueError)
        self.assertEqual(
            field_r13common.reject_location_text("x" * 450, "body", ValueError, limit=500),
            "x" * 450,
        )


class DomainTests(unittest.TestCase):
    def test_compost_observations_coach_guide_and_revoke(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws(root, "compost-brain", "pile-add", "--name", "Leaf Bin Alpha", "--kind", "hot", "--note", "leaves", "--consent", "--consent-by", "Sam")
            self.assertEqual(code, 0, data)
            pile_id = data["pile"]["id"]
            code, data = _ws(root, "compost-brain", "obs-add", "--pile", pile_id, "--greens", "5", "--browns", "1", "--moisture-pct", "80", "--temp-c", "40", "--turned", "yes")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["not_recipe"])
            alerts = json.dumps(data["alerts"]).lower()
            self.assertIn("wet", alerts)
            self.assertIn("brown", alerts)
            code, data = _ws(root, "compost-brain", "coach")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["pile_count"], 1)
            self.assertEqual(data["observation_count"], 1)
            self.assertFalse(data["content_hidden"])
            code, data = _ws(root, "compost-brain", "guide")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["greens"])
            self.assertTrue(data["browns"])
            self.assertTrue(data["avoid"])
            code, data = _ws(root, "compost-brain", "revoke")
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "compost-brain", "pile-add", "--name", "New pile", "--note", "leaves")
            self.assertEqual(code, 1, data)
            code, data = _ws(root, "compost-brain", "coach")
            self.assertTrue(data["content_hidden"])
            self.assertNotIn("Leaf Bin Alpha", json.dumps(data, ensure_ascii=False))

    def test_rain_barrel_nonpotable_alerts_location_refusal_and_network(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws(root, "rain-barrels", "barrel-add", "--name", "12 Main Street", "--capacity-gal", "55", "--consent", "--consent-by", "Sam")
            self.assertEqual(code, 2, data)
            code, data = _ws(root, "rain-barrels", "barrel-add", "--name", "North Barrel", "--capacity-gal", "55", "--use", "garden", "--note", "screened", "--consent", "--consent-by", "Sam")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["not_for_drinking"])
            barrel_id = data["barrel"]["id"]
            code, data = _ws(root, "rain-barrels", "reading-add", "--barrel", barrel_id, "--level-pct", "60", "--screened", "no", "--mosquito", "yes", "--overflow", "yes", "--note", "after storm")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["not_for_drinking"])
            alerts = json.dumps(data["alerts"]).lower()
            self.assertIn("screen", alerts)
            self.assertIn("mosquito", alerts)
            self.assertIn("overflow", alerts)
            code, data = _ws(root, "rain-barrels", "network")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["not_for_drinking"])
            self.assertEqual(data["barrel_count"], 1)
            self.assertEqual(data["total_capacity_gal"], 55.0)
            self.assertEqual(data["estimated_available_gal"], 33.0)
            code, data = _ws(root, "rain-barrels", "guide")
            self.assertEqual(code, 0, data)
            self.assertIn("not", json.dumps(data).lower())
            code, data = _ws(root, "rain-barrels", "revoke")
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "rain-barrels", "network")
            self.assertTrue(data["content_hidden"])
            self.assertNotIn("North Barrel", json.dumps(data, ensure_ascii=False))
            self.assertFalse(data["not_for_drinking"] is False)

    def test_fence_downed_wire_stop_lightning_guide_and_watch_upgrade(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws(root, "fence-line", "line-add", "--name", "North Pasture", "--kind", "electric", "--note", "four posts", "--consent", "--consent-by", "Sam")
            self.assertEqual(code, 0, data)
            line_id = data["line"]["id"]
            code, data = _ws(root, "fence-line", "inspection-add", "--line", line_id, "--status", "pass", "--issues", "downed-wire", "--note", "wire on ground")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["stop_line"])
            self.assertTrue(data["alerts"])
            self.assertEqual(data["inspection"]["status"], "fault")
            code, data = _ws(root, "fence-line", "status")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["fault_count"], 1)
            code, data = _ws(root, "fence-line", "inspection-add", "--line", line_id, "--status", "pass", "--issues", "loose-wire")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["inspection"]["status"], "watch")
            code, data = _ws(root, "fence-line", "status")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["fault_count"], 0)
            self.assertEqual(data["watch_count"], 1)
            code, data = _ws(root, "fence-line", "guide")
            self.assertEqual(code, 0, data)
            guide = json.dumps(data).lower()
            self.assertIn("lightning", guide)
            self.assertIn("downed", guide)
            code, data = _ws(root, "fence-line", "inspection-add", "--line", line_id, "--issues", "not-a-real-issue")
            self.assertEqual(code, 2, data)

    def test_herb_plan_has_no_medical_advice_and_requires_consent(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws(root, "herb-garden", "bed-add", "--name", "Kitchen Bed", "--consent", "--consent-by", "Sam")
            self.assertEqual(code, 0, data)
            bed_id = data["bed"]["id"]
            code, data = _ws(root, "herb-garden", "plant-add", "--bed", bed_id, "--name", "Mint", "--purpose", "tea", "--days-to-harvest", "60", "--note", "container")
            self.assertEqual(code, 0, data)
            self.assertFalse(data["medical_advice"])
            self.assertFalse(data["dosage_guidance"])
            self.assertTrue(data["stop_line"])
            code, data = _ws(root, "herb-garden", "plant-add", "--bed", bed_id, "--name", "Mint", "--purpose", "cure")
            self.assertEqual(code, 2, data)
            code, data = _ws(root, "herb-garden", "plan")
            self.assertEqual(code, 0, data)
            self.assertFalse(data["medical_advice"])
            self.assertFalse(data["dosage_guidance"])
            self.assertEqual(data["bed_count"], 1)
            self.assertEqual(data["plant_count"], 1)
            self.assertTrue(data["stop_line"])
            self.assertNotIn("Backyard", json.dumps(data))
            code, data = _ws(root, "herb-garden", "guide")
            self.assertEqual(code, 0, data)
            self.assertIn("poison", json.dumps(data).lower())
            code, data = _ws(root, "herb-garden", "revoke")
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "herb-garden", "bed-add", "--name", "New bed")
            self.assertEqual(code, 1, data)

    def test_load_securing_warnings_and_no_legal_approval(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws(root, "load-secure", "load-add", "--name", "Lumber Load", "--kind", "lumber", "--weight-lb", "800", "--tiedowns", "2", "--wll-lb", "500", "--edge-protection", "no", "--damaged", "no", "--consent", "--consent-by", "Sam")
            self.assertEqual(code, 0, data)
            self.assertFalse(data["approved"])
            self.assertFalse(data["legal_compliance_certified"])
            self.assertTrue(data["stop_line"])
            self.assertIn("edge protection", json.dumps(data["alerts"]).lower())
            code, data = _ws(root, "load-secure", "load-add", "--name", "Safe numbers", "--kind", "boxes", "--weight-lb", "800", "--tiedowns", "2", "--wll-lb", "500", "--edge-protection", "yes", "--damaged", "no")
            self.assertEqual(code, 0, data)
            self.assertFalse(data["approved"])
            self.assertFalse(data["legal_compliance_certified"])
            self.assertTrue(data["alerts"])
            code, data = _ws(root, "load-secure", "load-add", "--name", "Too light", "--kind", "boxes", "--weight-lb", "2000", "--tiedowns", "1", "--wll-lb", "500", "--edge-protection", "yes", "--damaged", "no")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["stop_line"])
            self.assertIn("working load limit", json.dumps(data["alerts"]).lower())
            code, data = _ws(root, "load-secure", "load-add", "--name", "Damaged tiedown", "--kind", "boxes", "--weight-lb", "100", "--tiedowns", "1", "--damaged", "yes")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["stop_line"])
            self.assertIn("damaged", json.dumps(data["alerts"]).lower())
            code, data = _ws(root, "load-secure", "status")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["load_count"], 4)
            code, data = _ws(root, "load-secure", "guide")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["steps"])
            code, data = _ws(root, "load-secure", "revoke")
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "load-secure", "load-add", "--name", "Refused load", "--kind", "boxes", "--weight-lb", "100", "--tiedowns", "1")
            self.assertEqual(code, 1, data)

    def test_bulletin_privacy_print_export_withdraw_and_revoke(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for bad in ("call 555-123-4567", "mail helper@example.com", "12 Main Street"):
                with self.subTest(bad=bad):
                    code, data = _ws(root, "bulletin", "bulletin-add", "Notice", "--body", bad, "--consent", "--consent-by", "Sam")
                    self.assertEqual(code, 2, data)
            title = "Tool Library Open"
            body = "Bring <script>alert(1)</script> & hand tools on Saturday."
            code, data = _ws(root, "bulletin", "bulletin-add", title, "--body", body, "--author", "Hall <Group>", "--kind", "notice", "--event-on", "2027-01-10", "--consent", "--consent-by", "Sam")
            self.assertEqual(code, 0, data)
            bulletin_id = data["bulletin"]["id"]
            out_text = root / "board.txt"
            out_html = root / "board.html"
            code, data = _ws(root, "bulletin", "export", "--out", str(out_text))
            self.assertEqual(code, 0, data)
            self.assertFalse(data["uploaded"])
            text = out_text.read_text(encoding="utf-8")
            self.assertIn(title, text)
            self.assertIn("Bring <script>alert(1)</script> & hand tools", text)
            self.assertIn("Limits:", text)
            code, data = _ws(root, "bulletin", "export", "--out", str(out_html), "--format", "html")
            self.assertEqual(code, 0, data)
            html = out_html.read_text(encoding="utf-8")
            lowered = html.lower()
            self.assertNotIn("<script", lowered)
            self.assertNotIn("<form", lowered)
            self.assertNotIn("<a ", lowered)
            self.assertNotIn("http://", lowered)
            self.assertNotIn("https://", lowered)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt; &amp; hand tools", html)
            self.assertIn("Hall &lt;Group&gt;", html)
            self.assertIn("@media print", html)
            keep = root / "keep.txt"
            keep.write_text("KEEP", encoding="utf-8")
            code, data = _ws(root, "bulletin", "export", "--out", str(keep))
            self.assertEqual(code, 1, data)
            self.assertEqual(keep.read_text(encoding="utf-8"), "KEEP")
            code, data = _ws(root, "bulletin", "export", "--out", str(root / "bad.txt"), "--format", "pdf")
            self.assertEqual(code, 2, data)
            code, data = _ws(root, "bulletin", "bulletin-withdraw", "--bulletin", bulletin_id)
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "bulletin", "bulletin-withdraw", "--bulletin", bulletin_id)
            self.assertEqual(code, 1, data)
            code, data = _ws(root, "bulletin", "bulletin-list")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["bulletins"], [])
            code, data = _ws(root, "bulletin", "bulletin-list", "--all")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["bulletins"][0]["content_hidden"])
            self.assertEqual(set(data["bulletins"][0]), {"id", "content_hidden"})
            self.assertNotIn(title, json.dumps(data, ensure_ascii=False))
            code, out, err = _run(["bulletin", "bulletin-list", "--all", "--workspace", str(root)])
            self.assertEqual(code, 0, err)
            self.assertIn("hidden (withdrawn or consent revoked)", out)
            self.assertNotIn("hidden (consent revoked)", out)
            self.assertNotIn(title, out)
            after_text = root / "board-after.txt"
            code, data = _ws(root, "bulletin", "export", "--out", str(after_text))
            self.assertEqual(code, 0, data)
            text = after_text.read_text(encoding="utf-8")
            self.assertNotIn(title, text)
            self.assertNotIn("hand tools on Saturday", text)
            code, data = _ws(root, "bulletin", "export", "--out", str(root / "one.txt"), "--bulletin", bulletin_id)
            self.assertIn(code, (1, 2), data)
            code, data = _ws(root, "bulletin", "revoke")
            self.assertEqual(code, 0, data)
            refused_path = root / "revoked.txt"
            code, data = _ws(root, "bulletin", "export", "--out", str(refused_path))
            self.assertEqual(code, 1, data)
            self.assertFalse(refused_path.exists())
            code, data = _ws(root, "bulletin", "reconsent", "--consent", "--consent-by", "Sam")
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "bulletin", "bulletin-add", "Second Notice", "--body", "Another general community notice.")
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "bulletin", "export", "--out", str(root / "second.txt"))
            self.assertEqual(code, 0, data)
            self.assertIn("Second Notice", (root / "second.txt").read_text(encoding="utf-8"))

    def test_battery_commons_damaged_pack_loans_and_return(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws(root, "battery-commons", "battery-add", "--name", "Damaged Pack", "--condition", "damaged", "--consent", "--consent-by", "Sam")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["stop_line"])
            self.assertFalse(data["safe_to_loan"])
            damaged_id = data["battery"]["id"]
            code, data = _ws(root, "battery-commons", "loan-add", "--battery", damaged_id, "--borrower", "Alex")
            self.assertEqual(code, 1, data)
            code, data = _ws(root, "battery-commons", "battery-add", "--name", "18V Pack", "--chemistry", "li-ion", "--voltage-v", "18", "--condition", "good", "--note", "yellow case")
            self.assertEqual(code, 0, data)
            battery_id = data["battery"]["id"]
            code, data = _ws(root, "battery-commons", "loan-add", "--battery", battery_id, "--borrower", "Alex", "--due-on", "2027-01-05", "--note", "garden work")
            self.assertEqual(code, 0, data)
            loan_id = data["loan"]["id"]
            code, data = _ws(root, "battery-commons", "loan-add", "--battery", battery_id, "--borrower", "Pat")
            self.assertEqual(code, 1, data)
            code, data = _ws(root, "battery-commons", "loan-list", "--open")
            self.assertEqual(code, 0, data)
            self.assertEqual(len(data["loans"]), 1)
            code, data = _ws(root, "battery-commons", "loan-return", "--loan", loan_id, "--condition", "damaged", "--note", "case cracked")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["stop_line"])
            self.assertEqual(data["battery"]["condition"], "damaged")
            code, data = _ws(root, "battery-commons", "loan-return", "--loan", loan_id, "--condition", "good")
            self.assertEqual(code, 1, data)
            code, data = _ws(root, "battery-commons", "status")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["damaged_count"], 2)
            self.assertEqual(data["open_loan_count"], 0)
            code, data = _ws(root, "battery-commons", "guide")
            self.assertEqual(code, 0, data)
            guide = json.dumps(data).lower()
            self.assertIn("charger", guide)
            self.assertIn("fire", guide)
            code, data = _ws(root, "battery-commons", "revoke")
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "battery-commons", "status")
            self.assertTrue(data["content_hidden"])
            self.assertNotIn("18V Pack", json.dumps(data, ensure_ascii=False))

    def test_smoke_guardian_aqi_advice_plan_and_revoke(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws(root, "smoke-guardian", "plan-set", "--household", "adult with asthma", "--clean-room", "Bedroom Clean Room", "--filter", "yes", "--evacuation-plan", "Go to the community center", "--consent", "--consent-by", "Sam")
            self.assertEqual(code, 0, data)
            self.assertIn("Bedroom Clean Room", data["plan"]["clean_room"])
            code, data = _ws(root, "smoke-guardian", "observation-add", "--aqi", "25", "--smoke", "none", "--symptoms", "none")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["aqi_band"], "Good")
            self.assertFalse(data["live_data"])
            self.assertFalse(data["medical_diagnosis"])
            code, data = _ws(root, "smoke-guardian", "observation-add", "--aqi", "180", "--smoke", "heavy", "--symptoms", "breathing-trouble", "--note", "hazy sky")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["aqi_band"], "Unhealthy")
            self.assertTrue(data["stop_line"])
            self.assertTrue(data["alerts"])
            self.assertFalse(data["live_data"])
            code, data = _ws(root, "smoke-guardian", "advice")
            self.assertEqual(code, 0, data)
            self.assertFalse(data["content_hidden"])
            self.assertTrue(data["steps"])
            self.assertFalse(data["live_data"])
            self.assertFalse(data["medical_diagnosis"])
            self.assertIn("Bedroom Clean Room", json.dumps(data, ensure_ascii=False))
            code, data = _ws(root, "smoke-guardian", "status")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["observation_count"], 2)
            code, data = _ws(root, "smoke-guardian", "revoke")
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "smoke-guardian", "advice")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["content_hidden"])
            self.assertNotIn("Bedroom Clean Room", json.dumps(data, ensure_ascii=False))
            self.assertNotIn("community center", json.dumps(data, ensure_ascii=False))
            code, data = _ws(root, "smoke-guardian", "observation-add", "--aqi", "80")
            self.assertEqual(code, 1, data)
            code, data = _ws(root, "smoke-guardian", "reconsent", "--consent", "--consent-by", "Sam")
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "smoke-guardian", "advice")
            self.assertFalse(data["content_hidden"])

    def test_skill_tree_cycles_tree_next_and_revoke(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws(root, "skill-tree", "node-add", "--name", "Alpha Skill", "--category", "food", "--status", "practiced", "--note", "from neighbor", "--consent", "--consent-by", "Sam")
            self.assertEqual(code, 0, data)
            basics_id = data["node"]["id"]
            code, data = _ws(root, "skill-tree", "node-add", "--name", "Seed Saving", "--category", "food", "--status", "planned", "--prereq", basics_id)
            self.assertEqual(code, 0, data)
            seed_id = data["node"]["id"]
            code, data = _ws(root, "skill-tree", "node-add", "--name", "Tool Care", "--category", "practical", "--status", "planned")
            self.assertEqual(code, 0, data)
            tool_id = data["node"]["id"]
            code, data = _ws(root, "skill-tree", "tree")
            self.assertEqual(code, 0, data)
            self.assertFalse(data["certified"])
            self.assertIn("Alpha Skill", data["text"])
            self.assertIn("Seed Saving", data["text"])
            self.assertTrue(data["text"].splitlines()[0].startswith("- "))
            code, data = _ws(root, "skill-tree", "next")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["not_certified"])
            unlocked = [row["name"] for row in data["unlocked"]]
            self.assertIn("Tool Care", unlocked)
            code, data = _ws(root, "skill-tree", "node-add", "--name", "Advanced Pruning", "--category", "food", "--status", "planned")
            self.assertEqual(code, 0, data)
            prune_id = data["node"]["id"]
            code, data = _ws(root, "skill-tree", "link-add", "--child", prune_id, "--requires", seed_id)
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "skill-tree", "link-add", "--child", basics_id, "--requires", prune_id)
            self.assertEqual(code, 2, data)
            self.assertIn("cycle", data["error"].lower())
            code, data = _ws(root, "skill-tree", "next")
            self.assertEqual(code, 0, data)
            blocked = [row["node"]["name"] for row in data["blocked"]]
            self.assertIn("Advanced Pruning", blocked)
            code, data = _ws(root, "skill-tree", "tree")
            self.assertIn("Advanced Pruning", data["text"])
            tree_state = _state_path(root, TOOLS["skill-tree"])
            raw = json.loads(tree_state.read_text(encoding="utf-8"))
            raw["links"] = list(raw["links"]) + [
                {"id": "link-saved-cycle", "child_id": seed_id, "requires_id": prune_id, "created_at": "2027-01-01T00:00:00Z"}
            ]
            tree_state.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
            code, data = _ws(root, "skill-tree", "tree")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["cycle_detected"])
            self.assertIn("(cycle stopped)", data["text"])
            code, data = _ws(root, "skill-tree", "revoke")
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "skill-tree", "tree")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["content_hidden"])
            self.assertNotIn("Alpha Skill", json.dumps(data, ensure_ascii=False))
            code, data = _ws(root, "skill-tree", "node-list", "--all")
            self.assertTrue(all(row.get("content_hidden") is True for row in data["nodes"]))
            code, data = _ws(root, "skill-tree", "reconsent", "--consent", "--consent-by", "Sam")
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "skill-tree", "tree")
            self.assertIn("Alpha Skill", data["text"])
            self.assertTrue(tool_id)

    def test_pen_pal_privacy_letters_export_and_revoke(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for bad in ("12 Main Street", "call 555-123-4567", "mail pal@example.com", "see https://example.test"):
                with self.subTest(bad=bad):
                    code, data = _ws(root, "pen-pal", "pal-add", "--name", bad, "--consent", "--consent-by", "Sam")
                    self.assertEqual(code, 2, data)
            code, data = _ws(root, "pen-pal", "pal-add", "--name", "Pen Pal Sam", "--interests", "gardening, books", "--contact-preference", "community board", "--note", "likes letters", "--consent", "--consent-by", "Sam")
            self.assertEqual(code, 0, data)
            pal_id = data["pal"]["id"]
            code, data = _ws(root, "pen-pal", "letter-add", "--pal", pal_id, "--direction", "draft", "--body", "x" * 3500, "--on", "2027-01-03")
            self.assertEqual(code, 2, data)
            self.assertIn("too long", data["error"])
            body = "Hello <script>alert(1)</script> from the valley & garden."
            code, data = _ws(root, "pen-pal", "letter-add", "--pal", pal_id, "--direction", "draft", "--body", body, "--on", "2027-01-03", "--note", "first draft")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["no_sending"])
            self.assertTrue(data["no_contact_details_stored"])
            letter_id = data["letter"]["id"]
            code, data = _ws(root, "pen-pal", "letter-list")
            self.assertEqual(code, 0, data)
            self.assertEqual(len(data["letters"]), 1)
            self.assertNotIn(body, json.dumps(data, ensure_ascii=False))
            code, data = _ws(root, "pen-pal", "letter-show", "--letter", letter_id)
            self.assertEqual(code, 0, data)
            self.assertFalse(data["content_hidden"])
            self.assertEqual(data["letter"]["body"], body)
            out_text = root / "letters.txt"
            out_html = root / "letters.html"
            code, data = _ws(root, "pen-pal", "export", "--out", str(out_text))
            self.assertEqual(code, 0, data)
            self.assertFalse(data["uploaded"])
            self.assertIn("Hello <script>alert(1)</script> from the valley & garden.", out_text.read_text(encoding="utf-8"))
            code, data = _ws(root, "pen-pal", "export", "--out", str(out_html), "--format", "html")
            self.assertEqual(code, 0, data)
            html = out_html.read_text(encoding="utf-8")
            lowered = html.lower()
            self.assertNotIn("<script", lowered)
            self.assertNotIn("<form", lowered)
            self.assertNotIn("<a ", lowered)
            self.assertNotIn("http://", lowered)
            self.assertNotIn("https://", lowered)
            self.assertIn("Hello &lt;script&gt;alert(1)&lt;/script&gt; from the valley &amp; garden.", html)
            self.assertIn("@media print", html)
            keep = root / "keep.html"
            keep.write_text("KEEP", encoding="utf-8")
            code, data = _ws(root, "pen-pal", "export", "--out", str(keep), "--format", "html")
            self.assertEqual(code, 1, data)
            self.assertEqual(keep.read_text(encoding="utf-8"), "KEEP")
            code, data = _ws(root, "pen-pal", "guide")
            self.assertEqual(code, 0, data)
            self.assertIn("money", json.dumps(data).lower())
            code, data = _ws(root, "pen-pal", "revoke")
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "pen-pal", "letter-list")
            self.assertEqual(data["letters"], [])
            code, data = _ws(root, "pen-pal", "letter-list", "--all")
            self.assertTrue(all(row.get("content_hidden") is True for row in data["letters"]))
            code, data = _ws(root, "pen-pal", "letter-show", "--letter", letter_id)
            self.assertEqual(code, 0, data)
            self.assertTrue(data["content_hidden"])
            self.assertNotIn(body, json.dumps(data, ensure_ascii=False))
            refused_path = root / "revoked.html"
            code, data = _ws(root, "pen-pal", "export", "--out", str(refused_path), "--format", "html")
            self.assertEqual(code, 1, data)
            self.assertFalse(refused_path.exists())
            code, data = _ws(root, "pen-pal", "reconsent", "--consent", "--consent-by", "Sam")
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "pen-pal", "export", "--out", str(root / "again.txt"))
            self.assertEqual(code, 0, data)
            self.assertIn("Hello", (root / "again.txt").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
