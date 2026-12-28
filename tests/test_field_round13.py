"""Tests for the Round 13 field tools."""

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
    field_barterreserve,
    field_coopbrain,
    field_kitchenscheduler,
    field_lightning,
    field_lumbergrader,
    field_mindcheck,
    field_r13common,
    field_sharpening,
    field_sources,
    field_watershed,
    field_welcomewagon,
    field_wellguardian,
)

COMMANDS = (
    "well-guardian",
    "kitchen-scheduler",
    "lightning",
    "lumber-grader",
    "mind-check",
    "coop-brain",
    "watershed",
    "sharpening",
    "barter-reserve",
    "welcome-wagon",
)

MODULES = (
    ("field_wellguardian.py", field_wellguardian),
    ("field_kitchenscheduler.py", field_kitchenscheduler),
    ("field_lightning.py", field_lightning),
    ("field_lumbergrader.py", field_lumbergrader),
    ("field_mindcheck.py", field_mindcheck),
    ("field_coopbrain.py", field_coopbrain),
    ("field_watershed.py", field_watershed),
    ("field_sharpening.py", field_sharpening),
    ("field_barterreserve.py", field_barterreserve),
    ("field_welcomewagon.py", field_welcomewagon),
)

SAFETY_MODULES = tuple(module for _filename, module in MODULES)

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


def _state_path(root, module):
    return Path(root) / ".offgrid" / "field" / module.STATE_FILENAME


class Round13RegistrationTests(unittest.TestCase):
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
        for filename in [name for name, _module in MODULES] + ["field_r13common.py"]:
            text = (root / filename).read_text(encoding="utf-8")
            for needle in BANNED_IMPORTS:
                with self.subTest(module=filename, needle=needle):
                    self.assertNotIn(needle, text)

    def test_new_sources_are_official_and_https(self) -> None:
        self.assertGreaterEqual(len(field_sources.ROUND13_SOURCES), 17)
        for source_id, row in field_sources.ROUND13_SOURCES.items():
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
        for module in SAFETY_MODULES:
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
        for command, (filename, module) in zip(COMMANDS, MODULES):
            with self.subTest(command=command, filename=filename):
                with tempfile.TemporaryDirectory() as td:
                    root = Path(td)
                    state = _state_path(root, module)
                    state.parent.mkdir(parents=True, exist_ok=True)
                    broken = "{not valid json"
                    state.write_text(broken, encoding="utf-8")
                    code, data = _ws(root, command, "status")
                    self.assertEqual(code, 2, data)
                    self.assertFalse(data["ok"])
                    self.assertIn("could not be read", data["error"])
                    self.assertEqual(state.read_text(encoding="utf-8"), broken)

    def test_malformed_inner_state_preserved_for_all_commands(self) -> None:
        seeds = (
            ("well-guardian", "wells", ("well-add", "W", "--consent", "--consent-by", "Sam")),
            ("kitchen-scheduler", "cooks", ("cook-add", "C", "--consent", "--consent-by", "C")),
            ("lightning", "observations", ("observe", "--heard", "yes", "--at", "2026-12-20T10:00:00Z")),
            ("lumber-grader", "pieces", ("piece-add", "P", "--length-ft", "4", "--thickness-in", "1", "--width-in", "4")),
            ("mind-check", "checkins", ("checkin-add", "--mood", "3", "--energy", "3", "--consent", "--consent-by", "Sam", "--at", "2026-12-20T10:00:00Z")),
            ("coop-brain", "groups", ("group-add", "Hens", "--species", "chicken", "--count", "2")),
            ("watershed", "sites", ("site-add", "S", "--consent", "--consent-by", "Sam")),
            ("sharpening", "tools", ("tool-add", "Knife", "--kind", "knife")),
            ("barter-reserve", "plans", ("plan-set", "--coverage", "none", "--consent", "--consent-by", "Sam")),
            ("welcome-wagon", "newcomers", ("newcomer-add", "P", "--consent", "--consent-by", "P")),
        )
        for command, key, seed in seeds:
            with self.subTest(command=command, key=key):
                with tempfile.TemporaryDirectory() as td:
                    root = Path(td)
                    code, data = _ws(root, command, *seed)
                    self.assertEqual(code, 0, data)
                    module = next(mod for name, mod in MODULES if name == f"field_{command.replace('-', '')}.py")
                    state = _state_path(root, module)
                    raw = json.loads(state.read_text(encoding="utf-8"))
                    raw[key] = list(raw[key]) + ["not-an-object"]
                    malformed = json.dumps(raw, ensure_ascii=False)
                    state.write_text(malformed, encoding="utf-8")
                    code, data = _ws(root, command, "status")
                    self.assertEqual(code, 2, data)
                    self.assertFalse(data["ok"])
                    self.assertIn(f"malformed {key} list", data["error"])
                    self.assertEqual(state.read_text(encoding="utf-8"), malformed)
                    del raw[key]
                    missing = json.dumps(raw, ensure_ascii=False)
                    state.write_text(missing, encoding="utf-8")
                    code, data = _ws(root, command, "status")
                    self.assertEqual(code, 2, data)
                    self.assertIn(f"malformed {key} list", data["error"])
                    self.assertEqual(state.read_text(encoding="utf-8"), missing)

    def test_malformed_barter_consent_record_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws(
                root, "barter-reserve", "plan-set", "--coverage", "none",
                "--consent", "--consent-by", "Sam",
            )
            self.assertEqual(code, 0, data)
            state = _state_path(root, field_barterreserve)
            raw = json.loads(state.read_text(encoding="utf-8"))
            raw["consent"] = "not-an-object"
            malformed = json.dumps(raw, ensure_ascii=False)
            state.write_text(malformed, encoding="utf-8")
            code, data = _ws(root, "barter-reserve", "status")
            self.assertEqual(code, 2, data)
            self.assertIn("malformed consent record", data["error"])
            self.assertEqual(state.read_text(encoding="utf-8"), malformed)

    def test_wrong_version_state_preserved_for_all_commands(self) -> None:
        for command, (_filename, module) in zip(COMMANDS, MODULES):
            with self.subTest(command=command):
                with tempfile.TemporaryDirectory() as td:
                    root = Path(td)
                    state = _state_path(root, module)
                    state.parent.mkdir(parents=True, exist_ok=True)
                    original = json.dumps({"version": 999, "unexpected": True})
                    state.write_text(original, encoding="utf-8")
                    code, data = _ws(root, command, "status")
                    self.assertEqual(code, 2, data)
                    self.assertFalse(data["ok"])
                    self.assertIn("unsupported version", data["error"])
                    self.assertEqual(state.read_text(encoding="utf-8"), original)

    def test_shared_helper_rejects_money_and_locations(self) -> None:
        with self.assertRaises(ValueError):
            field_r13common.reject_money_text("$500", "note", ValueError)
        with self.assertRaises(ValueError):
            field_r13common.reject_money_text("20 dollars", "note", ValueError)
        for text in (
            "123 Main Street",
            "40.1, -105.2",
            "hiding place under the stairs",
            "under the mattress",
            "80302",
        ):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    field_r13common.reject_location_text(text, "note", ValueError)
        self.assertEqual(
            field_r13common.reject_money_and_location("5 lb of rice", "note", ValueError),
            "5 lb of rice",
        )
        for money in ("500 in cash", "€500", "five hundred dollars", "500 CAD"):
            with self.subTest(money=money):
                with self.assertRaises(ValueError):
                    field_r13common.reject_money_text(money, "note", ValueError)
        for phrase in ("under the bed", "in the closet", "buried in the yard"):
            with self.subTest(phrase=phrase):
                with self.assertRaises(ValueError):
                    field_r13common.reject_location_text(phrase, "note", ValueError)
        self.assertEqual(
            field_r13common.reject_money_and_location("10000 gallons", "note", ValueError),
            "10000 gallons",
        )
        with self.assertRaises(ValueError):
            field_r13common.parse_day("2026-12-20junk", "on", ValueError)
        with self.assertRaises(ValueError):
            field_r13common.parse_clock_time("10:00junk", "start", ValueError)
        with self.assertRaises(ValueError):
            field_r13common.clean("x" * 11, 10)
        self.assertEqual(field_r13common.clean("  a   b  ", 10), "a b")


class WellGuardianTests(unittest.TestCase):
    def test_consent_revoke_checks_tests_and_alerts(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws(root, "well-guardian", "well-add", "North well")
            self.assertEqual(code, 1)
            self.assertTrue(data["refused"])
            code, data = _ws(
                root, "well-guardian", "well-add", "North well", "--consent", "--consent-by", "Sam"
            )
            self.assertEqual(code, 0, data)
            well_id = data["well"]["id"]
            code, data = _ws(
                root, "well-guardian", "check-add", well_id, "--kind", "power", "--status", "problem",
                "--at", "2026-12-20T10:00:00Z", "--note", "wet conduit",
            )
            self.assertEqual(code, 0, data)
            self.assertTrue(data["stop_line"])
            check_id = data["check"]["id"]
            code, data = _ws(
                root, "well-guardian", "test-add", well_id, "--on", "2026-12-01", "--result", "fail",
                "--lab", "State lab",
            )
            self.assertEqual(code, 0, data)
            self.assertTrue(data["stop_line"])
            test_id = data["test"]["id"]
            code, data = _ws(
                root, "well-guardian", "test-add", well_id, "--on", "2026-12-02", "--result", "pass",
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "well-guardian", "status")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["open_alert_count"], 2)
            self.assertFalse(data["hardware_control"])
            self.assertFalse(data["water_test_performed"])
            self.assertTrue(any("problem" in str(row.get("text", "")) for row in data["alerts"]))
            code, data = _ws(root, "well-guardian", "well-revoke", well_id)
            self.assertEqual(code, 0, data)
            self.assertTrue(data["well"]["content_hidden"])
            self.assertEqual(data["hidden_checks"], 1)
            self.assertEqual(data["hidden_tests"], 2)
            code, data = _ws(root, "well-guardian", "status")
            self.assertEqual(data["well_count"], 0)
            self.assertEqual(data["open_alert_count"], 0)
            code, data = _ws(root, "well-guardian", "check-list")
            self.assertEqual(data["checks"], [])
            code, data = _ws(root, "well-guardian", "check-list", "--all")
            self.assertTrue(data["checks"][0]["content_hidden"])
            code, data = _ws(root, "well-guardian", "test-list", "--all")
            self.assertTrue(data["tests"][0]["content_hidden"])
            code, data = _ws(
                root, "well-guardian", "well-reconsent", well_id, "--consent", "--consent-by", "Sam"
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "well-guardian", "status")
            self.assertEqual(data["open_alert_count"], 2)
            code, data = _ws(root, "well-guardian", "check-add", well_id, "--at", "2030-01-01T10:00:00Z")
            self.assertEqual(code, 2)
            code, data = _ws(root, "well-guardian", "ack", check_id)
            self.assertEqual(code, 2)
            self.assertIn("note is required", data["error"])
            code, data = _ws(root, "well-guardian", "ack", check_id, "--note", "called well pro")
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "well-guardian", "status")
            self.assertEqual(data["open_alert_count"], 1)
            code, data = _ws(root, "well-guardian", "ack", test_id, "--note", "retest ordered")
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "well-guardian", "status")
            self.assertEqual(data["open_alert_count"], 0)
            self.assertIn("qualified electrician", data["safety"]["safe_procedure"])

    def test_cap_refusal_keeps_existing_wells(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with mock.patch.object(field_wellguardian, "MAX_WELLS", 1):
                code, _data = _ws(
                    root, "well-guardian", "well-add", "One", "--consent", "--consent-by", "Sam"
                )
                self.assertEqual(code, 0)
                code, data = _ws(
                    root, "well-guardian", "well-add", "Two", "--consent", "--consent-by", "Sam"
                )
                self.assertEqual(code, 1)
                self.assertTrue(data["refused"])
                code, data = _ws(root, "well-guardian", "well-list")
                self.assertEqual(len(data["wells"]), 1)


class KitchenSchedulerTests(unittest.TestCase):
    def test_consent_slots_overlap_safety_gate_and_revoke(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws(root, "kitchen-scheduler", "cook-add", "Maya")
            self.assertEqual(code, 1)
            self.assertTrue(data["refused"])
            code, data = _ws(
                root, "kitchen-scheduler", "cook-add", "Maya", "--role", "lead", "--consent", "--consent-by", "Maya"
            )
            self.assertEqual(code, 0, data)
            cook_id = data["cook"]["id"]
            code, data = _ws(
                root, "kitchen-scheduler", "slot-add", cook_id, "--on", "2027-06-01",
                "--start", "10:00", "--end", "12:00", "--meal", "Soup", "--headcount", "20",
            )
            self.assertEqual(code, 0, data)
            first = data["slot"]["id"]
            code, data = _ws(
                root, "kitchen-scheduler", "slot-add", cook_id, "--on", "2027-06-01",
                "--start", "11:00", "--end", "13:00", "--meal", "Bread",
            )
            self.assertEqual(code, 1)
            self.assertTrue(data["refused"])
            code, data = _ws(
                root, "kitchen-scheduler", "slot-add", cook_id, "--on", "2027-06-01",
                "--start", "12:00", "--end", "13:00", "--meal", "Bread",
            )
            self.assertEqual(code, 0, data)
            second = data["slot"]["id"]
            code, data = _ws(root, "kitchen-scheduler", "slot-done", first)
            self.assertEqual(code, 1)
            self.assertTrue(data["refused"])
            code, data = _ws(
                root, "kitchen-scheduler", "prep-add", first, "--service", "hot", "--illness", "no",
                "--handwash", "yes", "--separate", "yes", "--cleaning", "yes", "--hot-hold-f", "150",
            )
            self.assertEqual(code, 0, data)
            self.assertTrue(data["check"]["safe_to_serve"])
            self.assertEqual(data["check"]["status"], "safe")
            code, data = _ws(
                root, "kitchen-scheduler", "prep-add", second, "--service", "cold", "--illness", "yes",
                "--handwash", "no", "--separate", "no", "--cleaning", "no",
            )
            self.assertEqual(code, 0, data)
            self.assertFalse(data["check"]["safe_to_serve"])
            self.assertEqual(data["check"]["status"], "unsafe")
            self.assertTrue(data["stop_line"])
            code, data = _ws(root, "kitchen-scheduler", "slot-done", second)
            self.assertEqual(code, 1)
            self.assertTrue(data["refused"])
            code, data = _ws(
                root, "kitchen-scheduler", "prep-add", second, "--service", "both", "--illness", "no",
                "--handwash", "yes", "--separate", "yes", "--cleaning", "yes",
                "--hot-hold-f", "140", "--cold-hold-f", "40",
            )
            self.assertEqual(code, 0, data)
            self.assertTrue(data["check"]["safe_to_serve"])
            code, data = _ws(root, "kitchen-scheduler", "slot-done", second)
            self.assertEqual(code, 0, data)
            self.assertEqual(data["slot"]["status"], "done")
            code, data = _ws(
                root, "kitchen-scheduler", "prep-add", second, "--service", "hot", "--illness", "no",
                "--handwash", "yes", "--separate", "yes", "--cleaning", "yes", "--hot-hold-f", "150",
            )
            self.assertEqual(code, 1)
            self.assertTrue(data["refused"])
            code, data = _ws(
                root, "kitchen-scheduler", "slot-add", cook_id, "--on", "2027-06-03",
                "--start", "10:00", "--end", "12:00", "--meal", "Stew",
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "kitchen-scheduler", "cook-revoke", cook_id)
            self.assertEqual(code, 0, data)
            self.assertEqual(data["hidden_slots"], 3)
            code, data = _ws(root, "kitchen-scheduler", "slot-list")
            self.assertEqual(data["slots"], [])
            code, data = _ws(root, "kitchen-scheduler", "slot-list", "--all")
            self.assertTrue(all(row["content_hidden"] for row in data["slots"]))
            code, data = _ws(root, "kitchen-scheduler", "prep-list", "--all")
            self.assertTrue(all(row["content_hidden"] for row in data["checks"]))
            code, data = _ws(root, "kitchen-scheduler", "status")
            self.assertEqual(data["cook_count"], 0)
            self.assertEqual(data["hidden_slot_count"], 3)
            code, data = _ws(
                root, "kitchen-scheduler", "cook-add", "Alex", "--consent", "--consent-by", "Alex"
            )
            self.assertEqual(code, 0, data)
            alex = data["cook"]["id"]
            code, data = _ws(
                root, "kitchen-scheduler", "slot-add", alex, "--on", "2027-06-03",
                "--start", "10:00", "--end", "11:00", "--meal", "Bread",
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(
                root, "kitchen-scheduler", "cook-reconsent", cook_id, "--consent", "--consent-by", "Maya"
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "kitchen-scheduler", "slot-list")
            self.assertEqual(len(data["slots"]), 4)
            code, data = _ws(root, "kitchen-scheduler", "status")
            self.assertEqual(len(data["overlap_warnings"]), 1)

    def test_cap_refusal_keeps_existing_slots(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with mock.patch.object(field_kitchenscheduler, "MAX_SLOTS", 1):
                code, data = _ws(
                    root, "kitchen-scheduler", "cook-add", "Maya", "--consent", "--consent-by", "Maya"
                )
                self.assertEqual(code, 0, data)
                cook_id = data["cook"]["id"]
                code, data = _ws(
                    root, "kitchen-scheduler", "slot-add", cook_id, "--on", "2027-06-01",
                    "--start", "10:00", "--end", "11:00",
                )
                self.assertEqual(code, 0, data)
                code, data = _ws(
                    root, "kitchen-scheduler", "slot-add", cook_id, "--on", "2027-06-01",
                    "--start", "12:00", "--end", "13:00",
                )
                self.assertEqual(code, 1)
                self.assertTrue(data["refused"])
                code, data = _ws(root, "kitchen-scheduler", "slot-list")
                self.assertEqual(len(data["slots"]), 1)


class LightningTests(unittest.TestCase):
    def test_countdown_no_all_clear_plan_consent_and_location_refusal(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws(root, "lightning", "status")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["state"], "no_observations")
            self.assertFalse(data["official_all_clear"])
            code, data = _ws(root, "lightning", "plan-set", "--shelter", "Downstairs hallway")
            self.assertEqual(code, 1)
            self.assertTrue(data["refused"])
            code, data = _ws(
                root, "lightning", "plan-set", "--shelter", "Downstairs hallway",
                "--alternate", "Neighbor porch", "--consent", "--consent-by", "Sam",
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(
                root, "lightning", "plan-set", "--shelter", "Basement stairwell",
                "--consent", "--consent-by", "Sam",
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "lightning", "plan-list")
            self.assertEqual(len(data["plans"]), 1)
            self.assertEqual(data["plans"][0]["shelter"], "Basement stairwell")
            code, data = _ws(root, "lightning", "plan-list", "--all")
            self.assertEqual(len(data["plans"]), 2)
            self.assertTrue(data["plans"][0]["content_hidden"])
            code, data = _ws(
                root, "lightning", "observe", "--heard", "yes", "--seen", "no",
                "--at", "2026-12-20T10:00:00Z",
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "lightning", "status", "--at", "2026-12-20T10:10:00Z")
            self.assertEqual(data["state"], "shelter")
            self.assertEqual(data["minutes_remaining"], 20)
            self.assertTrue(data["go_indoors_now"])
            self.assertFalse(data["official_all_clear"])
            code, data = _ws(root, "lightning", "status", "--at", "2026-12-20T10:30:00Z")
            self.assertEqual(data["state"], "clear_after_wait")
            self.assertTrue(data["wait_complete"])
            self.assertTrue(data["clear_after_last_thunder"])
            self.assertFalse(data["official_all_clear"])
            code, data = _ws(
                root, "lightning", "observe", "--heard", "no", "--seen", "yes",
                "--at", "2026-12-20T10:35:00Z",
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "lightning", "status", "--at", "2026-12-20T10:20:00Z")
            self.assertEqual(data["state"], "shelter")
            self.assertEqual(data["minutes_remaining"], 10)
            code, data = _ws(root, "lightning", "status", "--at", "2026-12-20T10:40:00Z")
            self.assertEqual(data["state"], "shelter")
            self.assertEqual(data["minutes_remaining"], 25)
            code, data = _ws(root, "lightning", "plan-revoke")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["plan"]["content_hidden"])
            code, data = _ws(root, "lightning", "status")
            self.assertFalse(data["plan_visible"])
            code, data = _ws(root, "lightning", "plan-list")
            self.assertEqual(data["plans"], [])
            code, data = _ws(
                root, "lightning", "plan-reconsent", "--consent", "--consent-by", "Sam"
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "lightning", "plan-list")
            self.assertEqual(len(data["plans"]), 1)
            self.assertEqual(data["plans"][0]["superseded_at"], "")
            code, data = _ws(root, "lightning", "status")
            self.assertTrue(data["plan_visible"])
            code, data = _ws(
                root, "lightning", "plan-set", "--shelter", "123 Main Street",
                "--consent", "--consent-by", "Sam",
            )
            self.assertEqual(code, 2)
            self.assertIn("address", data["error"].lower())
            code, data = _ws(root, "lightning", "safety")
            self.assertEqual(code, 0, data)
            self.assertIn("30 minutes", data["safe_procedure"])

    def test_cap_refusal_keeps_existing_observations(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with mock.patch.object(field_lightning, "MAX_OBSERVATIONS", 1):
                code, _data = _ws(
                    root, "lightning", "observe", "--heard", "yes", "--at", "2026-12-20T10:00:00Z"
                )
                self.assertEqual(code, 0)
                code, data = _ws(
                    root, "lightning", "observe", "--heard", "yes", "--at", "2026-12-20T10:05:00Z"
                )
                self.assertEqual(code, 1)
                self.assertTrue(data["refused"])
                code, data = _ws(root, "lightning", "observe-list")
                self.assertEqual(len(data["observations"]), 1)


class LumberGraderTests(unittest.TestCase):
    def test_screening_never_approves_structural_use(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws(
                root, "lumber-grader", "piece-add", "Old joist", "--length-ft", "8",
                "--thickness-in", "2", "--width-in", "8", "--context", "structural",
            )
            self.assertEqual(code, 0, data)
            self.assertFalse(data["grade_stamp"])
            self.assertFalse(data["structural_use_approved"])
            piece = data["piece"]["id"]
            code, data = _ws(root, "lumber-grader", "screen", piece)
            self.assertEqual(data["screening"], "not_assessed")
            self.assertFalse(data["structural_use_approved"])
            code, data = _ws(
                root, "lumber-grader", "defect-add", piece, "--kind", "nail_holes", "--severity", "low"
            )
            self.assertEqual(code, 0, data)
            self.assertFalse(data["stop_line"])
            code, data = _ws(root, "lumber-grader", "screen", piece)
            self.assertEqual(data["screening"], "needs_qualified_grader")
            self.assertIn("nonstructural_or_workshop_use_only_until_regraded", data["accepted_for"])
            self.assertFalse(data["structural_use_approved"])
            self.assertFalse(data["grade_stamp"])
            code, data = _ws(
                root, "lumber-grader", "piece-add", "Fence board", "--length-ft", "6",
                "--thickness-in", "1", "--width-in", "6", "--context", "nonstructural",
            )
            self.assertEqual(code, 0, data)
            fence = data["piece"]["id"]
            code, data = _ws(
                root, "lumber-grader", "defect-add", fence, "--kind", "crack", "--severity", "low"
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "lumber-grader", "screen", fence)
            self.assertEqual(data["screening"], "nonstructural_use_only")
            self.assertEqual(data["accepted_for"], ["nonstructural_use_only"])
            code, data = _ws(
                root, "lumber-grader", "piece-add", "Painted panel", "--length-ft", "4",
                "--thickness-in", "1", "--width-in", "4", "--context", "nonstructural",
            )
            self.assertEqual(code, 0, data)
            panel = data["piece"]["id"]
            code, data = _ws(
                root, "lumber-grader", "defect-add", panel, "--kind", "paint", "--severity", "low"
            )
            self.assertEqual(code, 0, data)
            self.assertTrue(data["stop_line"])
            code, data = _ws(root, "lumber-grader", "screen", panel)
            self.assertEqual(data["screening"], "rejected_stop")
            code, data = _ws(
                root, "lumber-grader", "piece-add", "Moldy board", "--length-ft", "4",
                "--thickness-in", "1", "--width-in", "4", "--context", "nonstructural",
            )
            self.assertEqual(code, 0, data)
            moldy = data["piece"]["id"]
            code, data = _ws(
                root, "lumber-grader", "defect-add", moldy, "--kind", "mold", "--severity", "low"
            )
            self.assertEqual(code, 0, data)
            self.assertTrue(data["stop_line"])
            code, data = _ws(root, "lumber-grader", "screen", moldy)
            self.assertEqual(data["screening"], "rejected_stop")
            code, data = _ws(
                root, "lumber-grader", "piece-add", "Fire-damaged board", "--length-ft", "4",
                "--thickness-in", "1", "--width-in", "4", "--context", "nonstructural",
            )
            self.assertEqual(code, 0, data)
            burned = data["piece"]["id"]
            code, data = _ws(
                root, "lumber-grader", "defect-add", burned, "--kind", "fire", "--severity", "low"
            )
            self.assertEqual(code, 0, data)
            self.assertTrue(data["stop_line"])
            code, data = _ws(root, "lumber-grader", "screen", burned)
            self.assertEqual(data["screening"], "rejected_stop")
            code, data = _ws(
                root, "lumber-grader", "defect-add", fence, "--kind", "split", "--severity", "high"
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "lumber-grader", "screen", fence)
            self.assertEqual(data["screening"], "rejected_stop")
            code, data = _ws(root, "lumber-grader", "status")
            self.assertEqual(data["piece_count"], 5)
            self.assertFalse(data["grade_stamp"])
            self.assertFalse(data["structural_use_approved"])
            self.assertIn("regraded", data["safety"]["why"])

    def test_cap_refusal_keeps_existing_pieces(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with mock.patch.object(field_lumbergrader, "MAX_PIECES", 1):
                code, _data = _ws(
                    root, "lumber-grader", "piece-add", "One", "--length-ft", "4",
                    "--thickness-in", "1", "--width-in", "4",
                )
                self.assertEqual(code, 0)
                code, data = _ws(
                    root, "lumber-grader", "piece-add", "Two", "--length-ft", "4",
                    "--thickness-in", "1", "--width-in", "4",
                )
                self.assertEqual(code, 1)
                self.assertTrue(data["refused"])
                code, data = _ws(root, "lumber-grader", "piece-list")
                self.assertEqual(len(data["pieces"]), 1)


class MindCheckTests(unittest.TestCase):
    def test_consent_crisis_resources_no_diagnosis_and_revoke(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws(root, "mind-check", "checkin-add", "--mood", "3", "--energy", "3")
            self.assertEqual(code, 1)
            self.assertTrue(data["refused"])
            code, data = _ws(
                root, "mind-check", "checkin-add", "--mood", "2", "--energy", "2", "--stress", "5",
                "--sleep-hours", "5", "--note", "tired and worried", "--consent", "--consent-by", "Sam",
                "--at", "2026-12-20T10:00:00Z",
            )
            self.assertEqual(code, 0, data)
            self.assertFalse(data["urgent"])
            self.assertTrue(data["not_a_diagnosis"])
            self.assertFalse(data["diagnosis_claimed"])
            self.assertEqual(data["crisis_resources"]["us_call_or_text"], "988")
            first = data["checkin"]["id"]
            code, data = _ws(
                root, "mind-check", "checkin-add", "--mood", "1", "--energy", "1", "--danger-now", "yes",
                "--consent", "--consent-by", "Sam", "--at", "2026-12-20T11:00:00Z",
            )
            self.assertEqual(code, 0, data)
            self.assertTrue(data["urgent"])
            self.assertIn("988", data["message"])
            code, data = _ws(root, "mind-check", "summary")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["checkin_count"], 2)
            self.assertTrue(data["support_prompt"])
            self.assertFalse(data["diagnosis_claimed"])
            self.assertIn("not a diagnosis", data["limits"].lower())
            code, data = _ws(root, "mind-check", "checkin-show", first)
            self.assertEqual(code, 0, data)
            self.assertEqual(data["checkin"]["note"], "tired and worried")
            code, data = _ws(root, "mind-check", "checkin-revoke", first)
            self.assertEqual(code, 0, data)
            self.assertTrue(data["checkin"]["content_hidden"])
            code, data = _ws(root, "mind-check", "checkin-list")
            self.assertEqual(len(data["checkins"]), 1)
            code, data = _ws(root, "mind-check", "checkin-list", "--all")
            self.assertEqual(len(data["checkins"]), 2)
            hidden = [row for row in data["checkins"] if row.get("content_hidden")]
            self.assertEqual(len(hidden), 1)
            self.assertNotIn("at", hidden[0])
            code, data = _ws(root, "mind-check", "checkin-show", first)
            self.assertEqual(code, 1)
            self.assertTrue(data["refused"])
            code, data = _ws(
                root, "mind-check", "checkin-reconsent", first, "--consent", "--consent-by", "Sam"
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "mind-check", "checkin-list")
            self.assertEqual(len(data["checkins"]), 2)
            code, data = _ws(
                root, "mind-check", "checkin-add", "--mood", "6", "--energy", "3",
                "--consent", "--consent-by", "Sam",
            )
            self.assertEqual(code, 2)
            code, data = _ws(root, "mind-check", "safety")
            self.assertEqual(code, 0, data)
            self.assertIn("988", data["stop_and_get_help"])
            self.assertIn("cannot diagnose", data["why"].lower())

    def test_cap_refusal_keeps_existing_checkins(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with mock.patch.object(field_mindcheck, "MAX_CHECKINS", 1):
                code, _data = _ws(
                    root, "mind-check", "checkin-add", "--mood", "3", "--energy", "3",
                    "--consent", "--consent-by", "Sam", "--at", "2026-12-20T10:00:00Z",
                )
                self.assertEqual(code, 0)
                code, data = _ws(
                    root, "mind-check", "checkin-add", "--mood", "3", "--energy", "3",
                    "--consent", "--consent-by", "Sam", "--at", "2026-12-20T10:05:00Z",
                )
                self.assertEqual(code, 1)
                self.assertTrue(data["refused"])
                code, data = _ws(root, "mind-check", "checkin-list")
                self.assertEqual(len(data["checkins"]), 1)

    def test_overlong_note_refused_without_truncation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws(
                root, "mind-check", "checkin-add", "--mood", "3", "--energy", "3",
                "--note", "x" * 401, "--consent", "--consent-by", "Sam",
                "--at", "2026-12-20T10:00:00Z",
            )
            self.assertEqual(code, 2, data)
            self.assertIn("too long", data["error"].lower())
            code, data = _ws(root, "mind-check", "checkin-list")
            self.assertEqual(data["checkins"], [])

    def test_state_file_never_logs_note_to_action_log(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, _data = _ws(
                root, "mind-check", "checkin-add", "--mood", "2", "--energy", "2",
                "--note", "private sentence", "--consent", "--consent-by", "Sam",
                "--at", "2026-12-20T10:00:00Z",
            )
            self.assertEqual(code, 0)
            log_text = (root / ".offgrid" / "field" / "actions.json").read_text(encoding="utf-8")
            self.assertNotIn("private sentence", log_text)


class CoopBrainTests(unittest.TestCase):
    def test_animal_health_stop_line_production_and_archive(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws(
                root, "coop-brain", "group-add", "Hens", "--species", "chicken", "--count", "6"
            )
            self.assertEqual(code, 0, data)
            hens = data["group"]["id"]
            code, data = _ws(
                root, "coop-brain", "group-add", "Does", "--species", "goat", "--count", "2"
            )
            self.assertEqual(code, 0, data)
            goats = data["group"]["id"]
            code, data = _ws(
                root, "coop-brain", "production-add", hens, "--kind", "milk", "--amount", "2"
            )
            self.assertEqual(code, 2)
            code, data = _ws(
                root, "coop-brain", "production-add", hens, "--kind", "eggs", "--amount", "5",
                "--on", "2026-12-20",
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(
                root, "coop-brain", "production-add", goats, "--kind", "milk", "--amount", "1.5",
                "--unit", "liters", "--on", "2026-12-20",
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(
                root, "coop-brain", "check-add", hens, "--kind", "health", "--status", "watch",
                "--signs", "coughing, not eating", "--at", "2026-12-20T10:00:00Z",
            )
            self.assertEqual(code, 0, data)
            self.assertTrue(data["vet_stop_line"])
            self.assertTrue(data["stop_line"])
            health_id = data["check"]["id"]
            code, data = _ws(
                root, "coop-brain", "check-add", hens, "--kind", "water", "--status", "problem",
                "--at", "2026-12-20T10:05:00Z",
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "coop-brain", "status")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["open_alert_count"], 2)
            self.assertEqual(data["vet_stop_line_count"], 1)
            totals = {(row["group_name"], row["kind"]): row["amount"] for row in data["production_totals"]}
            self.assertEqual(totals[("Hens", "eggs")], 5.0)
            self.assertEqual(totals[("Does", "milk")], 1.5)
            self.assertIn("does not", data["limits"].lower())
            code, data = _ws(root, "coop-brain", "ack", health_id, "--note", "vet called")
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "coop-brain", "status")
            self.assertEqual(data["open_alert_count"], 1)
            code, data = _ws(root, "coop-brain", "group-archive", hens)
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "coop-brain", "group-list")
            self.assertEqual(len(data["groups"]), 1)
            code, data = _ws(root, "coop-brain", "group-list", "--all")
            self.assertEqual(len(data["groups"]), 2)
            code, data = _ws(root, "coop-brain", "status")
            self.assertEqual(data["group_count"], 1)
            self.assertEqual(data["archived_group_count"], 1)
            self.assertEqual(data["open_alert_count"], 0)
            code, data = _ws(root, "coop-brain", "group-restore", hens)
            self.assertEqual(code, 0, data)

    def test_cap_refusal_keeps_existing_groups(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with mock.patch.object(field_coopbrain, "MAX_GROUPS", 1):
                code, _data = _ws(
                    root, "coop-brain", "group-add", "Hens", "--species", "chicken", "--count", "2"
                )
                self.assertEqual(code, 0)
                code, data = _ws(
                    root, "coop-brain", "group-add", "Does", "--species", "goat", "--count", "2"
                )
                self.assertEqual(code, 1)
                self.assertTrue(data["refused"])
                code, data = _ws(root, "coop-brain", "group-list")
                self.assertEqual(len(data["groups"]), 1)


class WatershedTests(unittest.TestCase):
    def test_consent_map_guide_privacy_and_revoke(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws(root, "watershed", "site-add", "South field")
            self.assertEqual(code, 1)
            self.assertTrue(data["refused"])
            code, data = _ws(
                root, "watershed", "site-add", "South field", "--consent", "--consent-by", "Sam"
            )
            self.assertEqual(code, 0, data)
            site = data["site"]["id"]
            code, data = _ws(
                root, "watershed", "site-add", "123 Main Street", "--consent", "--consent-by", "Sam"
            )
            self.assertEqual(code, 2)
            code, data = _ws(
                root, "watershed", "feature-add", site, "--kind", "stream", "--direction", "downstream",
                "--status", "foam", "--on", "2026-12-20", "--note", "white foam near culvert",
            )
            self.assertEqual(code, 0, data)
            self.assertTrue(data["warning"])
            code, data = _ws(
                root, "watershed", "feature-add", site, "--kind", "well", "--direction", "upstream",
                "--status", "clear", "--on", "2026-12-20",
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "watershed", "map", site)
            self.assertEqual(code, 0, data)
            self.assertEqual(data["feature_count"], 2)
            self.assertIn("DOWNSTREAM:", data["map_text"])
            self.assertIn("UPSTREAM:", data["map_text"])
            self.assertTrue(data["not_a_survey"])
            self.assertTrue(data["no_gps"])
            code, data = _ws(root, "watershed", "guide")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["steps"])
            self.assertFalse(data["network_used"])
            self.assertTrue(any("EPA" in row["publisher"] for row in data["lookup_targets"]))
            code, data = _ws(root, "watershed", "site-revoke", site)
            self.assertEqual(code, 0, data)
            self.assertEqual(data["hidden_features"], 2)
            code, data = _ws(root, "watershed", "feature-list")
            self.assertEqual(data["features"], [])
            code, data = _ws(root, "watershed", "feature-list", "--all")
            self.assertTrue(all(row["content_hidden"] for row in data["features"]))
            code, data = _ws(root, "watershed", "map", site)
            self.assertEqual(code, 1)
            self.assertTrue(data["refused"])
            code, data = _ws(
                root, "watershed", "site-reconsent", site, "--consent", "--consent-by", "Sam"
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "watershed", "status")
            self.assertEqual(data["site_count"], 1)
            self.assertEqual(data["feature_count"], 2)
            self.assertTrue(data["no_gps"])

    def test_cap_refusal_keeps_existing_sites(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with mock.patch.object(field_watershed, "MAX_SITES", 1):
                code, _data = _ws(
                    root, "watershed", "site-add", "One", "--consent", "--consent-by", "Sam"
                )
                self.assertEqual(code, 0)
                code, data = _ws(
                    root, "watershed", "site-add", "Two", "--consent", "--consent-by", "Sam"
                )
                self.assertEqual(code, 1)
                self.assertTrue(data["refused"])
                code, data = _ws(root, "watershed", "site-list")
                self.assertEqual(len(data["sites"]), 1)


class SharpeningTests(unittest.TestCase):
    def test_hand_guide_stop_cards_and_grinder_gate(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws(root, "sharpening", "coach", "axe")
            self.assertEqual(code, 0, data)
            self.assertFalse(data["stop_card"])
            self.assertEqual(len(data["steps"]), 7)
            self.assertFalse(data["angles_or_grit"])
            code, data = _ws(root, "sharpening", "coach", "grinder")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["stop_card"])
            self.assertEqual(data["steps"], [])
            self.assertFalse(data["powered_steps"])
            code, data = _ws(root, "sharpening", "coach", "mower_blade")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["stop_card"])
            code, data = _ws(root, "sharpening", "tool-add", "Kitchen knife", "--kind", "knife")
            self.assertEqual(code, 0, data)
            knife = data["tool"]["id"]
            code, data = _ws(root, "sharpening", "tool-add", "Bench grinder", "--kind", "other")
            self.assertEqual(code, 0, data)
            grinder = data["tool"]["id"]
            code, data = _ws(
                root, "sharpening", "session-add", knife, "--method", "whetstone", "--outcome", "better",
                "--at", "2026-12-20T10:00:00Z",
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(
                root, "sharpening", "session-add", grinder, "--method", "grinder", "--outcome", "unknown"
            )
            self.assertEqual(code, 1)
            self.assertTrue(data["refused"])
            code, data = _ws(
                root, "sharpening", "session-add", grinder, "--method", "grinder", "--outcome", "unknown",
                "--guard", "missing", "--eye-protection", "yes", "--wheel-inspected", "yes",
            )
            self.assertEqual(code, 1)
            code, data = _ws(
                root, "sharpening", "session-add", grinder, "--method", "grinder", "--outcome", "unknown",
                "--guard", "fitted", "--eye-protection", "no", "--wheel-inspected", "yes",
            )
            self.assertEqual(code, 1)
            code, data = _ws(root, "sharpening", "session-list")
            self.assertEqual(len(data["sessions"]), 1)
            code, data = _ws(
                root, "sharpening", "session-add", grinder, "--method", "grinder", "--outcome", "better",
                "--guard", "fitted", "--eye-protection", "yes", "--wheel-inspected", "yes",
                "--at", "2026-12-20T10:05:00Z",
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "sharpening", "status")
            self.assertEqual(data["grinder_session_count"], 1)
            self.assertFalse(data["powered_sharpening_instructions"])
            self.assertIn("stop card", data["limits"].lower())

    def test_cap_refusal_keeps_existing_tools(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with mock.patch.object(field_sharpening, "MAX_TOOLS", 1):
                code, _data = _ws(root, "sharpening", "tool-add", "One")
                self.assertEqual(code, 0)
                code, data = _ws(root, "sharpening", "tool-add", "Two")
                self.assertEqual(code, 1)
                self.assertTrue(data["refused"])
                code, data = _ws(root, "sharpening", "tool-list")
                self.assertEqual(len(data["tools"]), 1)


class BarterReserveTests(unittest.TestCase):
    def test_consent_privacy_refusals_and_revoke(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws(root, "barter-reserve", "plan-set", "--coverage", "3-to-7-days")
            self.assertEqual(code, 1)
            self.assertTrue(data["refused"])
            code, data = _ws(
                root, "barter-reserve", "plan-set", "--coverage", "3-to-7-days",
                "--consent", "--consent-by", "Sam",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["plan"]["cash_coverage"], "3-to-7-days")
            self.assertFalse(data["exact_cash_amounts_stored"])
            self.assertFalse(data["prices_recorded"])
            self.assertFalse(data["locations_stored"])
            for bad in (
                "$500", "123 Main Street", "under the mattress", "40.1, -105.2",
                "500 in cash", "€500", "five hundred dollars", "under the bed",
                "in the closet", "buried in the yard", "500",
            ):
                with self.subTest(bad=bad):
                    code, data = _ws(
                        root, "barter-reserve", "plan-set", "--coverage", "1-to-4-weeks",
                        "--note", bad, "--consent", "--consent-by", "Sam",
                    )
                    self.assertEqual(code, 2, data)
                    self.assertIn("must not", data["error"])
            code, data = _ws(root, "barter-reserve", "status")
            self.assertEqual(data["plan_count"], 1)
            code, data = _ws(
                root, "barter-reserve", "item-add", "Rice", "--category", "food",
                "--quantity", "5", "--unit", "lb",
            )
            self.assertEqual(code, 0, data)
            for bad_unit in ("USD", "US dollars", "USD $", "CAD"):
                with self.subTest(bad_unit=bad_unit):
                    code, data = _ws(
                        root, "barter-reserve", "item-add", "Bad unit", "--quantity", "2",
                        "--unit", bad_unit,
                    )
                    self.assertEqual(code, 2, data)
            code, data = _ws(
                root, "barter-reserve", "item-add", "Water", "--category", "water",
                "--quantity", "10", "--unit", "liters", "--note", "under the mattress",
            )
            self.assertEqual(code, 2)
            code, data = _ws(
                root, "barter-reserve", "item-add", "Fuel", "--category", "fuel",
                "--quantity", "2", "--unit", "cans", "--note", "20 dollars",
            )
            self.assertEqual(code, 2)
            code, data = _ws(root, "barter-reserve", "skill-add", "Bike repair")
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "barter-reserve", "plan")
            self.assertEqual(code, 0, data)
            self.assertFalse(data["content_hidden"])
            self.assertEqual(data["item_count"], 1)
            self.assertEqual(data["skill_count"], 1)
            self.assertFalse(data["locations_stored"])
            self.assertFalse(data["prices_recorded"])
            code, data = _ws(root, "barter-reserve", "plan-revoke")
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "barter-reserve", "item-list")
            self.assertEqual(data["items"], [])
            code, data = _ws(root, "barter-reserve", "item-list", "--all")
            self.assertTrue(data["items"][0]["content_hidden"])
            code, data = _ws(root, "barter-reserve", "skill-list")
            self.assertEqual(data["skills"], [])
            code, data = _ws(root, "barter-reserve", "plan")
            self.assertTrue(data["content_hidden"])
            self.assertEqual(data["hidden_item_count"], 1)
            code, data = _ws(
                root, "barter-reserve", "item-add", "Beans", "--category", "food", "--quantity", "2"
            )
            self.assertEqual(code, 1)
            self.assertTrue(data["refused"])
            code, data = _ws(
                root, "barter-reserve", "plan-reconsent", "--consent", "--consent-by", "Sam"
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "barter-reserve", "plan")
            self.assertEqual(data["item_count"], 1)
            code, data = _ws(
                root, "barter-reserve", "plan-set", "--coverage", "over-3-months",
                "--consent", "--consent-by", "Sam",
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "barter-reserve", "status")
            self.assertEqual(data["plan_count"], 2)
            self.assertEqual(data["plan"]["cash_coverage"], "over-3-months")

    def test_cap_refusal_keeps_existing_items(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with mock.patch.object(field_barterreserve, "MAX_ITEMS", 1):
                code, _data = _ws(
                    root, "barter-reserve", "plan-set", "--coverage", "none",
                    "--consent", "--consent-by", "Sam",
                )
                self.assertEqual(code, 0)
                code, _data = _ws(root, "barter-reserve", "item-add", "Rice", "--category", "food")
                self.assertEqual(code, 0)
                code, data = _ws(root, "barter-reserve", "item-add", "Beans", "--category", "food")
                self.assertEqual(code, 1)
                self.assertTrue(data["refused"])
                code, data = _ws(root, "barter-reserve", "item-list")
                self.assertEqual(len(data["items"]), 1)


class WelcomeWagonTests(unittest.TestCase):
    def test_consent_privacy_visits_checklist_and_revoke(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws(root, "welcome-wagon", "newcomer-add", "Pat")
            self.assertEqual(code, 1)
            self.assertTrue(data["refused"])
            code, data = _ws(
                root, "welcome-wagon", "newcomer-add", "Pat", "--contact-preference",
                "through neighbor Sam", "--consent", "--consent-by", "Pat",
            )
            self.assertEqual(code, 0, data)
            newcomer = data["newcomer"]["id"]
            code, data = _ws(
                root, "welcome-wagon", "newcomer-add", "123 Main Street",
                "--consent", "--consent-by", "Pat",
            )
            self.assertEqual(code, 2)
            code, data = _ws(
                root, "welcome-wagon", "visit-add", newcomer, "--kind", "welcome", "--on", "2027-01-05"
            )
            self.assertEqual(code, 0, data)
            first = data["visit"]["id"]
            code, data = _ws(
                root, "welcome-wagon", "visit-add", newcomer, "--kind", "followup", "--on", "2027-01-12"
            )
            self.assertEqual(code, 0, data)
            second = data["visit"]["id"]
            code, data = _ws(
                root, "welcome-wagon", "visit-done", first, "--outcome", "needs-followup",
                "--note", "wants water info",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["visit"]["status"], "done")
            code, data = _ws(
                root, "welcome-wagon", "visit-done", second, "--outcome", "declined",
                "--note", "asked not to return",
            )
            self.assertEqual(code, 0, data)
            self.assertIn("Respect the no", data["message"])
            code, data = _ws(root, "welcome-wagon", "visit-list")
            self.assertEqual(len(data["visits"]), 2)
            self.assertTrue(any(row["outcome"] == "needs-followup" for row in data["visits"]))
            code, data = _ws(root, "welcome-wagon", "welcome")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["steps"])
            self.assertTrue(data["no_money"])
            self.assertTrue(data["no_publishing"])
            self.assertTrue(data["no_messaging"])
            self.assertTrue(data["no_location_storage"])
            code, data = _ws(root, "welcome-wagon", "status")
            self.assertEqual(data["newcomer_count"], 1)
            self.assertEqual(data["visit_count"], 2)
            self.assertEqual(data["needs_followup_count"], 1)
            code, data = _ws(root, "welcome-wagon", "newcomer-revoke", newcomer)
            self.assertEqual(code, 0, data)
            self.assertEqual(data["hidden_visits"], 2)
            code, data = _ws(root, "welcome-wagon", "visit-list")
            self.assertEqual(data["visits"], [])
            code, data = _ws(root, "welcome-wagon", "visit-list", "--all")
            self.assertTrue(all(row["content_hidden"] for row in data["visits"]))
            code, data = _ws(
                root, "welcome-wagon", "visit-add", newcomer, "--kind", "checkin"
            )
            self.assertEqual(code, 1)
            self.assertTrue(data["refused"])
            code, data = _ws(
                root, "welcome-wagon", "newcomer-reconsent", newcomer, "--consent", "--consent-by", "Pat"
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "welcome-wagon", "visit-list")
            self.assertEqual(len(data["visits"]), 2)

    def test_cap_refusal_keeps_existing_newcomers(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with mock.patch.object(field_welcomewagon, "MAX_NEWCOMERS", 1):
                code, _data = _ws(
                    root, "welcome-wagon", "newcomer-add", "One", "--consent", "--consent-by", "One"
                )
                self.assertEqual(code, 0)
                code, data = _ws(
                    root, "welcome-wagon", "newcomer-add", "Two", "--consent", "--consent-by", "Two"
                )
                self.assertEqual(code, 1)
                self.assertTrue(data["refused"])
                code, data = _ws(root, "welcome-wagon", "newcomer-list")
                self.assertEqual(len(data["newcomers"]), 1)


if __name__ == "__main__":
    unittest.main()
