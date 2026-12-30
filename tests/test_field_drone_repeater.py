"""Tests for the drone repeater deployment simulation."""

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

from offgrid import cli, field_dronerepeater, field_sources

COMMANDS = ("drone-repeater",)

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


def _state_path(root):
    return Path(root) / ".offgrid" / "field" / field_dronerepeater.STATE_FILENAME


def _seed_plan(root, *extra):
    code, data = _ws(root, "drone-repeater", "plan-set", "North ridge", *extra)
    if code != 0:
        raise AssertionError(f"plan-set failed: {data}")
    return data["plan"]


def _seed_deploy(root, *extra):
    _seed_plan(root)
    code, data = _ws(root, "drone-repeater", "simulate", *extra)
    if code != 0:
        raise AssertionError(f"simulate failed: {data}")
    return data["run"]


def _event_names(run):
    return [row["event"] for row in run["events"]]


class RegistrationTests(unittest.TestCase):
    def test_command_registered_and_has_help(self) -> None:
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
            action
            for action in parser._actions
            if isinstance(action, argparse._SubParsersAction)
        )
        docs = (
            Path(__file__).resolve().parent.parent / "docs" / "FIELD_TOOLS.md"
        ).read_text(encoding="utf-8")
        for command in COMMANDS:
            with self.subTest(command=command):
                choices = None
                for action in sub.choices[command]._actions:
                    if action.dest == "action" and getattr(action, "choices", None):
                        choices = list(action.choices)
                self.assertIsNotNone(choices)
                help_match = re.search(
                    rf"offgrid {re.escape(command)} \[([^\]]+)\]", cli.HELP
                )
                docs_match = re.search(
                    rf"offgrid {re.escape(command)} \[([^\]]+)\]", docs
                )
                self.assertIsNotNone(help_match, command)
                self.assertIsNotNone(docs_match, command)
                self.assertEqual(help_match.group(1).split("|"), choices)
                self.assertEqual(docs_match.group(1).split("|"), choices)

    def test_module_has_no_network_imports(self) -> None:
        root = Path(__file__).resolve().parent.parent / "offgrid"
        text = (root / "field_dronerepeater.py").read_text(encoding="utf-8")
        for needle in BANNED_IMPORTS:
            with self.subTest(needle=needle):
                self.assertNotIn(needle, text)

    def test_safety_sources_are_official_and_block_is_complete(self) -> None:
        block = field_dronerepeater.SAFETY
        for key in (
            "hazard",
            "why",
            "recognize",
            "safe_procedure",
            "stop_and_get_help",
            "sources",
        ):
            self.assertTrue(block.get(key), key)
        self.assertEqual(
            [row["id"] for row in block["sources"]],
            list(field_dronerepeater.SOURCE_IDS),
        )
        for source_id in field_dronerepeater.SOURCE_IDS:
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

    def test_status_safety_and_sources_are_honest(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["ok"])
            self.assertTrue(data["simulation_only"])
            self.assertFalse(data["real_drone_flown"])
            self.assertFalse(data["drone_owned"])
            self.assertFalse(data["hardware_control"])
            self.assertFalse(data["network_used"])
            self.assertFalse(data["real_radio_used"])
            self.assertFalse(data["gps_only_navigation_allowed"])
            self.assertIn("does not own, fly", data["limits"])
            self.assertIn("Meshtastic", data["limits"])
            self.assertIn("MeshCore", data["limits"])
            self.assertTrue(data["safety"]["stop_and_get_help"])
            self.assertIn("simulation only", data["safety"]["why"].lower())
            code, data = _ws(root, "drone-repeater", "safety")
            self.assertEqual(code, 0, data)
            self.assertIn("TRUST", data["safe_procedure"])
            self.assertIn("Part 107", data["safe_procedure"])
            self.assertTrue(data["sources"])
            code, data = _ws(root, "drone-repeater", "sources")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["sources"])
            for row in data["sources"]:
                self.assertTrue(row["url"].startswith("https://"))

    def test_corrupt_and_wrong_version_state_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state = _state_path(root)
            state.parent.mkdir(parents=True, exist_ok=True)
            broken = "{not valid json"
            state.write_text(broken, encoding="utf-8")
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(code, 2, data)
            self.assertFalse(data["ok"])
            self.assertIn("could not be read", data["error"])
            self.assertEqual(state.read_text(encoding="utf-8"), broken)
            code, data = _ws(root, "drone-repeater", "plan-set", "North ridge")
            self.assertEqual(code, 2, data)
            self.assertEqual(state.read_text(encoding="utf-8"), broken)
            original = json.dumps({"version": 999, "unexpected": True})
            state.write_text(original, encoding="utf-8")
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(code, 2, data)
            self.assertIn("unsupported version", data["error"])
            self.assertEqual(state.read_text(encoding="utf-8"), original)

    def test_malformed_inner_state_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root)
            code, data = _ws(root, "drone-repeater", "simulate")
            self.assertEqual(code, 0, data)
            deploy_id = data["run"]["id"]
            code, data = _ws(root, "drone-repeater", "checkin", "--run", deploy_id)
            self.assertEqual(code, 0, data)
            state = _state_path(root)
            raw = json.loads(state.read_text(encoding="utf-8"))
            for key in ("plans", "runs", "checkins"):
                with self.subTest(key=key):
                    broken = dict(raw)
                    broken[key] = list(raw[key]) + ["not-an-object"]
                    malformed = json.dumps(broken, ensure_ascii=False)
                    state.write_text(malformed, encoding="utf-8")
                    code, data = _ws(root, "drone-repeater", "status")
                    self.assertEqual(code, 2, data)
                    self.assertIn(f"malformed {key} list", data["error"])
                    self.assertEqual(state.read_text(encoding="utf-8"), malformed)
                    missing = dict(raw)
                    del missing[key]
                    written = json.dumps(missing, ensure_ascii=False)
                    state.write_text(written, encoding="utf-8")
                    code, data = _ws(root, "drone-repeater", "status")
                    self.assertEqual(code, 2, data)
                    self.assertIn(f"malformed {key} list", data["error"])
                    self.assertEqual(state.read_text(encoding="utf-8"), written)


class PlanTests(unittest.TestCase):
    def test_default_plan_requires_non_gps_fallbacks_and_supersedes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            plan = _seed_plan(root)
            self.assertTrue(plan["active"])
            self.assertEqual(plan["site_label"], "North ridge")
            self.assertEqual(plan["structure"], "tree")
            self.assertEqual(plan["radio"], "meshtastic")
            self.assertEqual(plan["mount_height_m"], 12.0)
            self.assertEqual(plan["distance_m"], 300.0)
            self.assertEqual(plan["cruise_alt_m"], 35.0)
            self.assertEqual(plan["release_alt_m"], 16.0)
            self.assertEqual(plan["wind_limit_mps"], 8.0)
            self.assertEqual(plan["gust_limit_mps"], 11.0)
            self.assertEqual(plan["reserve_pct"], 20.0)
            self.assertEqual(plan["low_battery_pct"], 28.0)
            self.assertEqual(plan["failsafe"], "return")
            self.assertEqual(
                plan["nav_fallbacks"], ["optical-flow", "landmark", "mesh"]
            )
            self.assertTrue(plan["gps_primary"])
            self.assertFalse(plan["gps_only_navigation"])
            self.assertTrue(plan["simulation_only"])
            code, data = _ws(root, "drone-repeater", "plan-list")
            self.assertEqual(code, 0, data)
            self.assertEqual(len(data["plans"]), 1)
            self.assertFalse(data["plans"][0]["content_hidden"])
            code, data = _ws(
                root,
                "drone-repeater",
                "plan-set",
                "South mast",
                "--structure",
                "mast",
                "--mount-height-m",
                "20",
                "--cruise-alt-m",
                "40",
                "--radio",
                "meshcore",
                "--release-alt-m",
                "24",
                "--nav-fallbacks",
                "landmark,mesh",
            )
            self.assertEqual(code, 0, data)
            second = data["plan"]
            self.assertEqual(second["structure"], "mast")
            self.assertEqual(second["radio"], "meshcore")
            self.assertEqual(second["release_alt_m"], 24.0)
            self.assertEqual(second["nav_fallbacks"], ["landmark", "mesh"])
            code, data = _ws(root, "drone-repeater", "plan-list")
            self.assertEqual([row["id"] for row in data["plans"]], [second["id"]])
            code, data = _ws(root, "drone-repeater", "plan-list", "--all")
            self.assertEqual(len(data["plans"]), 2)
            hidden = [row for row in data["plans"] if row.get("content_hidden")]
            self.assertEqual(len(hidden), 1)
            self.assertEqual(hidden[0]["id"], plan["id"])
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(data["plan"]["id"], second["id"])
            self.assertEqual(data["hidden_plan_count"], 1)

    def test_gps_only_and_bad_fallbacks_are_refused_without_change(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for value in ("", " ", ","):
                with self.subTest(value=value):
                    code, data = _ws(
                        root,
                        "drone-repeater",
                        "plan-set",
                        "North ridge",
                        "--nav-fallbacks",
                        value,
                    )
                    self.assertEqual(code, 1, data)
                    self.assertTrue(data["refused"])
                    self.assertIn("GPS must not be the only navigation", data["error"])
            code, data = _ws(
                root, "drone-repeater", "plan-set", "North ridge", "--nav-fallbacks", "gps"
            )
            self.assertEqual(code, 2, data)
            self.assertIn("gps cannot be a fallback", data["error"])
            code, data = _ws(
                root,
                "drone-repeater",
                "plan-set",
                "North ridge",
                "--nav-fallbacks",
                "radar",
            )
            self.assertEqual(code, 2, data)
            self.assertIn("must be one of", data["error"])
            self.assertFalse(_state_path(root).exists())
            _seed_plan(root)
            before = _state_path(root).read_text(encoding="utf-8")
            code, data = _ws(
                root, "drone-repeater", "plan-set", "Other", "--nav-fallbacks", ""
            )
            self.assertEqual(code, 1, data)
            code, data = _ws(root, "drone-repeater", "plan-set", "Other", "--nav-fallbacks", "gps")
            self.assertEqual(code, 2, data)
            self.assertEqual(_state_path(root).read_text(encoding="utf-8"), before)

    def test_altitude_limit_text_and_privacy_validation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cases = (
                (("--mount-height-m", "12", "--release-alt-m", "13"), "at least 2 m above"),
                (("--release-alt-m", "40"), "must not be above the cruise altitude"),
                (("--wind-limit-mps", "8", "--gust-limit-mps", "8"), "must be greater"),
                (("--reserve-pct", "40", "--low-battery-pct", "35"), "must be above the"),
                (("--distance-m", "5"), "between 20 and 5000"),
                (("--mount-height-m", "100", "--cruise-alt-m", "120"), "between 2 and 60"),
                (("--structure", "rock"), "structure must be one of"),
                (("--radio", "wifi"), "radio must be one of"),
                (("--failsafe", "hover"), "failsafe must be one of"),
                (("--note", "x" * 401), "too long"),
            )
            for extra, phrase in cases:
                with self.subTest(extra=extra[:2]):
                    code, data = _ws(
                        root, "drone-repeater", "plan-set", "North ridge", *extra
                    )
                    self.assertEqual(code, 2, data)
                    self.assertIn(phrase, data["error"])
                    self.assertFalse(_state_path(root).exists())
            for label in ("123 Main Street", "40.1, -105.2", "80302", "sam@example.com"):
                with self.subTest(label=label):
                    code, data = _ws(root, "drone-repeater", "plan-set", label)
                    self.assertEqual(code, 2, data)
                    self.assertFalse(_state_path(root).exists())

    def test_plan_warns_when_fallbacks_cannot_cover_cruise(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws(
                root,
                "drone-repeater",
                "plan-set",
                "Low site",
                "--nav-fallbacks",
                "optical-flow",
            )
            self.assertEqual(code, 0, data)
            self.assertTrue(data["warnings"])
            self.assertIn("optical-flow", data["warnings"][0])
            code, data = _ws(
                root,
                "drone-repeater",
                "plan-set",
                "Mesh site",
                "--landmarks",
                "0",
                "--nav-fallbacks",
                "optical-flow,landmark,mesh",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["warnings"], [])
            code, data = _ws(
                root,
                "drone-repeater",
                "plan-set",
                "Far mesh site",
                "--distance-m",
                "1200",
                "--landmarks",
                "0",
                "--nav-fallbacks",
                "optical-flow,mesh",
            )
            self.assertEqual(code, 0, data)
            self.assertTrue(data["warnings"])
            self.assertIn("1000 m", data["warnings"][0])

    def test_plan_cap_refusal_keeps_existing_plans(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with mock.patch.object(field_dronerepeater, "MAX_PLANS", 1):
                _seed_plan(root)
                code, data = _ws(
                    root, "drone-repeater", "plan-set", "Second ridge"
                )
                self.assertEqual(code, 1, data)
                self.assertTrue(data["refused"])
                self.assertIn("plan history is full", data["error"])
                code, data = _ws(root, "drone-repeater", "plan-list", "--all")
                self.assertEqual(len(data["plans"]), 1)
                self.assertEqual(data["plans"][0]["site_label"], "North ridge")


class DeploySimulationTests(unittest.TestCase):
    def test_nominal_deploy_checkin_retrieve_flow(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root)
            code, data = _ws(root, "drone-repeater", "simulate")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["ok"])
            self.assertEqual(data["outcome"], "deployed")
            self.assertTrue(data["flight_go"])
            self.assertTrue(data["released"])
            self.assertEqual(data["node_status"], "deployed")
            self.assertTrue(data["simulation_only"])
            self.assertFalse(data["real_drone_flown"])
            self.assertFalse(data["gps_only_navigation"])
            run = data["run"]
            self.assertEqual(run["kind"], "deploy")
            self.assertTrue(run["simulated"])
            self.assertFalse(run["real_drone_flown"])
            self.assertFalse(run["real_radio_used"])
            self.assertEqual(run["released"], True)
            self.assertFalse(run["picked_up"])
            self.assertLess(run["battery_end_pct"], 80.0)
            self.assertGreaterEqual(run["battery_end_pct"], 20.0)
            self.assertGreater(run["duration_s"], 0.0)
            self.assertEqual(
                _event_names(run),
                [
                    "took_off",
                    "outbound_cruise",
                    "at_site",
                    "released",
                    "climb_out",
                    "return_cruise",
                    "landed",
                ],
            )
            self.assertTrue(all(row["mode"] == "gps" for row in run["nav_log"]))
            deploy_id = run["id"]
            code, data = _ws(root, "drone-repeater", "runs")
            self.assertEqual(code, 0, data)
            self.assertEqual(len(data["runs"]), 1)
            self.assertEqual(data["runs"][0]["id"], deploy_id)
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["pending_node_count"], 1)
            self.assertEqual(data["pending_nodes"][0]["run_id"], deploy_id)
            self.assertEqual(data["pending_nodes"][0]["node_status"], "deployed")
            self.assertFalse(data["gps_only_navigation_allowed"])
            code, data = _ws(
                root,
                "drone-repeater",
                "checkin",
                "--heard",
                "yes",
                "--hops",
                "2",
                "--note",
                "heard on the ridge relay",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["node_status"], "checked_in")
            self.assertTrue(data["checkin"]["heard"])
            self.assertEqual(data["checkin"]["hops"], 2)
            self.assertEqual(data["checkin"]["radio"], "meshtastic")
            self.assertTrue(data["checkin"]["simulated"])
            self.assertFalse(data["checkin"]["real_radio_used"])
            self.assertEqual(data["run"]["id"], deploy_id)
            self.assertEqual(data["run"]["node_status"], "checked_in")
            code, data = _ws(root, "drone-repeater", "checkin", "--heard", "no")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["node_status"], "checkin_missed")
            self.assertIn("does not prove", data["message"])
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(data["checkin_count"], 2)
            self.assertEqual(data["latest_checkin"]["node_status"], "checkin_missed")
            self.assertEqual(data["pending_nodes"][0]["node_status"], "checkin_missed")
            code, data = _ws(root, "drone-repeater", "retrieve")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "retrieved")
            self.assertTrue(data["flight_go"])
            self.assertTrue(data["picked_up"])
            self.assertTrue(data["node_returned"])
            self.assertEqual(data["node_status"], "retrieved")
            self.assertTrue(any("not heard" in row for row in data["warnings"]))
            run = data["run"]
            self.assertEqual(run["kind"], "retrieval")
            self.assertEqual(run["deploy_run_id"], deploy_id)
            self.assertTrue(run["node_returned"])
            self.assertEqual(run["node_status"], "returned")
            self.assertEqual(
                _event_names(run),
                [
                    "took_off",
                    "outbound_cruise",
                    "at_site",
                    "picked_up",
                    "climb_out",
                    "return_cruise",
                    "landed",
                ],
            )
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(data["run_count"], 2)
            self.assertEqual(data["pending_node_count"], 0)
            code, data = _ws(root, "drone-repeater", "retrieve")
            self.assertEqual(code, 1, data)
            self.assertTrue(data["refused"])
            code, data = _ws(
                root, "drone-repeater", "checkin", "--run", deploy_id
            )
            self.assertEqual(code, 1, data)
            self.assertTrue(data["refused"])
            self.assertIn("already retrieved", data["error"])

    def test_retrieval_warns_when_no_checkin_was_recorded(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_deploy(root)
            code, data = _ws(root, "drone-repeater", "retrieve")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "retrieved")
            self.assertTrue(data["node_returned"])
            self.assertTrue(data["warnings"])
            self.assertIn("no check-in", data["warnings"][0])

    def test_checkin_refusals_warning_and_limits(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws(root, "drone-repeater", "checkin")
            self.assertEqual(code, 1, data)
            self.assertTrue(data["refused"])
            self.assertIn("no deployed node", data["error"])
            _seed_plan(root, "--mesh-relays", "0")
            code, data = _ws(root, "drone-repeater", "simulate")
            self.assertEqual(code, 0, data)
            deploy_id = data["run"]["id"]
            code, data = _ws(root, "drone-repeater", "checkin", "--hops", "2")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["warnings"])
            self.assertIn("unverified", data["warnings"][0])
            code, data = _ws(root, "drone-repeater", "checkin", "--hops", "1")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["warnings"], [])
            code, data = _ws(
                root, "drone-repeater", "checkin", "--run", deploy_id, "--hops", "9"
            )
            self.assertEqual(code, 2, data)
            self.assertIn("between 1 and 8", data["error"])
            code, data = _ws(
                root, "drone-repeater", "checkin", "--run", deploy_id, "--heard", "maybe"
            )
            self.assertEqual(code, 2, data)
            self.assertIn("yes or no", data["error"])
            code, data = _ws(
                root,
                "drone-repeater",
                "checkin",
                "--run",
                deploy_id,
                "--note",
                "x" * 301,
            )
            self.assertEqual(code, 2, data)
            self.assertIn("too long", data["error"])
            code, data = _ws(
                root, "drone-repeater", "checkin", "--run", "run-missing"
            )
            self.assertEqual(code, 2, data)
            self.assertIn("not found", data["error"])
            code, data = _ws(
                root, "drone-repeater", "checkin", "--run", deploy_id, "--heard", "yes"
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["node_status"], "checked_in")

    def test_plain_text_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, out, _err = _run(
                ["drone-repeater", "status", "--workspace", str(root)]
            )
            self.assertEqual(code, 0)
            self.assertIn("Active plan: none", out)
            _seed_plan(root)
            code, out, _err = _run(
                ["drone-repeater", "simulate", "--workspace", str(root)]
            )
            self.assertEqual(code, 0)
            self.assertIn("outcome=deployed", out)
            self.assertIn("t=", out)
            self.assertIn("No real drone or radio was used", out)
            code, out, _err = _run(
                ["drone-repeater", "status", "--workspace", str(root)]
            )
            self.assertEqual(code, 0)
            self.assertIn("Non-GPS fallbacks", out)
            self.assertIn("Pending simulated nodes: 1", out)
            code, out, _err = _run(
                ["drone-repeater", "checkin", "--workspace", str(root)]
            )
            self.assertEqual(code, 0)
            self.assertIn("Simulated check-in", out)
            code, out, _err = _run(
                ["drone-repeater", "retrieve", "--workspace", str(root)]
            )
            self.assertEqual(code, 0)
            self.assertIn("outcome=retrieved", out)
            code, out, _err = _run(["drone-repeater", "runs", "--workspace", str(root)])
            self.assertEqual(code, 0)
            self.assertIn("deploy", out)
            code, out, _err = _run(["drone-repeater", "plan-list", "--workspace", str(root)])
            self.assertEqual(code, 0)
            self.assertIn("North ridge", out)
            code, out, _err = _run(["drone-repeater", "safety", "--workspace", str(root)])
            self.assertEqual(code, 0)
            self.assertIn("Stop and get help", out)


class WindBatteryTests(unittest.TestCase):
    def test_wind_and_gust_no_go_at_and_above_limits(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root)
            for extra in (
                ("--wind-mps", "9"),
                ("--wind-mps", "3", "--gust-mps", "12"),
            ):
                with self.subTest(extra=extra):
                    code, data = _ws(root, "drone-repeater", "simulate", *extra)
                    self.assertEqual(code, 0, data)
                    self.assertEqual(data["outcome"], "no_go_wind")
                    self.assertFalse(data["flight_go"])
                    self.assertFalse(data["released"])
                    self.assertEqual(data["node_status"], "not_deployed")
                    run = data["run"]
                    self.assertEqual(run["battery_end_pct"], 80.0)
                    self.assertEqual(run["duration_s"], 0.0)
                    self.assertEqual(_event_names(run), ["no_go_wind"])
                    self.assertIn("did not take off", run["events"][0]["detail"])
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(data["pending_node_count"], 0)
            code, data = _ws(root, "drone-repeater", "checkin")
            self.assertEqual(code, 1, data)
            code, data = _ws(
                root,
                "drone-repeater",
                "simulate",
                "--wind-mps",
                "8",
                "--gust-mps",
                "11",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "deployed")
            self.assertTrue(data["flight_go"])

    def test_battery_no_go_and_threshold_boundary(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root)
            for battery in ("28", "33", "40.5", "0"):
                with self.subTest(battery=battery):
                    code, data = _ws(
                        root,
                        "drone-repeater",
                        "simulate",
                        "--battery-pct",
                        battery,
                    )
                    self.assertEqual(code, 0, data)
                    self.assertEqual(data["outcome"], "no_go_battery")
                    self.assertFalse(data["flight_go"])
                    self.assertFalse(data["released"])
                    self.assertEqual(_event_names(data["run"]), ["no_go_battery"])
            code, data = _ws(
                root, "drone-repeater", "simulate", "--battery-pct", "41"
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "deployed")
            self.assertGreaterEqual(data["run"]["battery_end_pct"], 28.0)
            self.assertLess(data["run"]["battery_end_pct"], 29.0)

    def test_gust_fault_at_site_aborts_release_and_returns(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root)
            code, data = _ws(
                root,
                "drone-repeater",
                "simulate",
                "--fault",
                "gust",
                "--fault-phase",
                "site",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "failsafe_returned")
            self.assertTrue(data["flight_go"])
            self.assertFalse(data["released"])
            self.assertEqual(data["node_status"], "not_deployed")
            events = _event_names(data["run"])
            self.assertIn("gust_limit", events)
            self.assertIn("failsafe_return", events)
            self.assertIn("landed_home", events)
            self.assertEqual(data["run"]["landed_at"], "launch")
            self.assertTrue(data["run"]["drone_home"])
            self.assertEqual(data["run"]["gps_ok"], True)
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(data["pending_node_count"], 0)


class FailsafeTests(unittest.TestCase):
    def test_link_loss_outbound_returns_without_release(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root)
            code, data = _ws(
                root,
                "drone-repeater",
                "simulate",
                "--fault",
                "link-loss",
                "--fault-phase",
                "outbound",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "failsafe_returned")
            self.assertTrue(data["flight_go"])
            self.assertFalse(data["released"])
            self.assertEqual(data["node_status"], "not_deployed")
            run = data["run"]
            self.assertEqual(
                _event_names(run),
                [
                    "took_off",
                    "link_lost",
                    "link_timeout",
                    "failsafe_return",
                    "landed_home",
                ],
            )
            self.assertEqual(run["landed_at"], "launch")
            self.assertTrue(run["drone_home"])
            self.assertLess(run["battery_end_pct"], 80.0)
            self.assertGreaterEqual(run["battery_end_pct"], 20.0)
            code, data = _ws(root, "drone-repeater", "checkin")
            self.assertEqual(code, 1, data)

    def test_link_loss_after_release_keeps_node_deployed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root)
            code, data = _ws(
                root,
                "drone-repeater",
                "simulate",
                "--fault",
                "link-loss",
                "--fault-phase",
                "return",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "failsafe_returned")
            self.assertTrue(data["released"])
            self.assertEqual(data["node_status"], "deployed")
            self.assertIn("released", _event_names(data["run"]))
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(data["pending_node_count"], 1)
            code, data = _ws(root, "drone-repeater", "checkin")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["node_status"], "checked_in")

    def test_link_loss_land_failsafe_lands_at_site(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root, "--failsafe", "land")
            code, data = _ws(
                root,
                "drone-repeater",
                "simulate",
                "--fault",
                "link-loss",
                "--fault-phase",
                "site",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "failsafe_landed")
            self.assertFalse(data["released"])
            self.assertEqual(data["node_status"], "not_deployed")
            run = data["run"]
            self.assertEqual(run["landed_at"], "site")
            self.assertFalse(run["drone_home"])
            self.assertIn("failsafe_land", _event_names(run))
            self.assertEqual(data["warnings"], [])
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(data["pending_node_count"], 0)

    def test_low_battery_site_returns_when_reserve_allows(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root)
            code, data = _ws(
                root,
                "drone-repeater",
                "simulate",
                "--fault",
                "low-battery",
                "--fault-phase",
                "site",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "failsafe_returned")
            self.assertFalse(data["released"])
            run = data["run"]
            self.assertIn("low_battery", _event_names(run))
            self.assertIn("failsafe_return", _event_names(run))
            self.assertGreaterEqual(run["battery_end_pct"], 20.0)
            self.assertLessEqual(run["battery_end_pct"], 28.0)
            self.assertEqual(run["landed_at"], "launch")

    def test_low_battery_far_site_auto_lands_instead_of_breaching_reserve(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root, "--distance-m", "900")
            code, data = _ws(
                root,
                "drone-repeater",
                "simulate",
                "--fault",
                "low-battery",
                "--fault-phase",
                "site",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "failsafe_landed")
            self.assertFalse(data["released"])
            run = data["run"]
            self.assertEqual(run["landed_at"], "site")
            self.assertFalse(run["drone_home"])
            self.assertGreaterEqual(run["battery_end_pct"], 20.0)
            land_events = [row for row in run["events"] if row["event"] == "failsafe_land"]
            self.assertTrue(land_events)
            self.assertIn("below the 20.0% reserve", land_events[0]["detail"])
            self.assertIn("auto-lands", land_events[0]["detail"])
            self.assertIn("failsafe_landed", _event_names(run))

    def test_low_battery_land_failsafe(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root, "--failsafe", "land")
            code, data = _ws(
                root,
                "drone-repeater",
                "simulate",
                "--fault",
                "low-battery",
                "--fault-phase",
                "site",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "failsafe_landed")
            self.assertFalse(data["released"])
            self.assertEqual(data["run"]["landed_at"], "site")
            self.assertFalse(data["run"]["drone_home"])

    def test_retrieval_failsafes_keep_or_return_the_node_honestly(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            deploy = _seed_deploy(root)
            deploy_id = deploy["id"]
            code, data = _ws(
                root,
                "drone-repeater",
                "retrieve",
                "--run",
                deploy_id,
                "--fault",
                "link-loss",
                "--fault-phase",
                "outbound",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "failsafe_returned")
            self.assertFalse(data["picked_up"])
            self.assertFalse(data["node_returned"])
            self.assertEqual(data["node_status"], "deployed")
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(data["pending_node_count"], 1)
            code, data = _ws(
                root,
                "drone-repeater",
                "retrieve",
                "--run",
                deploy_id,
                "--fault",
                "link-loss",
                "--fault-phase",
                "return",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "failsafe_returned")
            self.assertTrue(data["picked_up"])
            self.assertTrue(data["node_returned"])
            self.assertEqual(data["node_status"], "retrieved")
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(data["pending_node_count"], 0)

    def test_retrieval_low_battery_returns_or_marks_node_with_landed_drone(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            deploy_id = _seed_deploy(root)["id"]
            code, data = _ws(
                root,
                "drone-repeater",
                "retrieve",
                "--run",
                deploy_id,
                "--fault",
                "low-battery",
                "--fault-phase",
                "return",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "failsafe_returned")
            self.assertTrue(data["picked_up"])
            self.assertTrue(data["node_returned"])
            self.assertEqual(data["node_status"], "retrieved")
            root2 = Path(td) / "far"
            root2.mkdir()
            _seed_plan(root2, "--distance-m", "900")
            code, data = _ws(root2, "drone-repeater", "simulate")
            self.assertEqual(code, 0, data)
            deploy2 = data["run"]["id"]
            code, data = _ws(
                root2,
                "drone-repeater",
                "retrieve",
                "--run",
                deploy2,
                "--fault",
                "low-battery",
                "--fault-phase",
                "return",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "failsafe_landed")
            self.assertTrue(data["picked_up"])
            self.assertFalse(data["node_returned"])
            self.assertEqual(data["node_status"], "with_landed_drone")
            code, data = _ws(root2, "drone-repeater", "status")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["pending_node_count"], 0)
            self.assertEqual(data["landed_drone_node_count"], 1)
            code, data = _ws(root2, "drone-repeater", "retrieve", "--run", deploy2)
            self.assertEqual(code, 1, data)
            self.assertIn("landed away", data["error"])
            code, data = _ws(root2, "drone-repeater", "checkin", "--run", deploy2)
            self.assertEqual(code, 1, data)
            self.assertIn("landed away", data["error"])

    def test_retrieval_no_go_wind_keeps_node_in_field(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            deploy_id = _seed_deploy(root)["id"]
            code, data = _ws(
                root,
                "drone-repeater",
                "retrieve",
                "--run",
                deploy_id,
                "--wind-mps",
                "9",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "no_go_wind")
            self.assertFalse(data["flight_go"])
            self.assertFalse(data["node_returned"])
            self.assertEqual(data["node_status"], "deployed")
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(data["pending_node_count"], 1)


class NavigationFallbackTests(unittest.TestCase):
    def test_gps_loss_uses_landmark_when_optical_flow_is_out_of_range(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root)
            code, data = _ws(
                root,
                "drone-repeater",
                "simulate",
                "--fault",
                "gps-loss",
                "--fault-phase",
                "outbound",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "deployed")
            self.assertTrue(data["released"])
            run = data["run"]
            self.assertFalse(run["gps_ok"])
            self.assertIn("gps_lost", _event_names(run))
            self.assertNotIn("no_fallback_navigation", _event_names(run))
            self.assertEqual(
                [row["mode"] for row in run["nav_log"]],
                ["landmark", "landmark", "landmark"],
            )
            self.assertTrue(all(row["gps_ok"] is False for row in run["nav_log"]))

    def test_gps_loss_uses_optical_flow_when_low_and_calm(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(
                root,
                "--mount-height-m",
                "8",
                "--cruise-alt-m",
                "14",
                "--release-alt-m",
                "12",
            )
            code, data = _ws(
                root,
                "drone-repeater",
                "simulate",
                "--fault",
                "gps-loss",
                "--fault-phase",
                "outbound",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "deployed")
            self.assertEqual(
                [row["mode"] for row in data["run"]["nav_log"]],
                ["optical-flow", "optical-flow", "optical-flow"],
            )

    def test_optical_flow_wind_limit_auto_lands_when_it_is_the_only_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(
                root,
                "--mount-height-m",
                "8",
                "--cruise-alt-m",
                "14",
                "--release-alt-m",
                "12",
                "--nav-fallbacks",
                "optical-flow",
            )
            code, data = _ws(
                root,
                "drone-repeater",
                "simulate",
                "--wind-mps",
                "7",
                "--fault",
                "gps-loss",
                "--fault-phase",
                "outbound",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "failsafe_landed")
            self.assertFalse(data["released"])
            self.assertEqual(data["run"]["landed_at"], "launch")
            self.assertTrue(data["run"]["drone_home"])
            self.assertEqual(data["run"]["nav_log"][0]["mode"], "none")
            events = _event_names(data["run"])
            self.assertIn("gps_lost", events)
            self.assertIn("no_fallback_navigation", events)
            self.assertIn("failsafe_landed", events)

    def test_gps_loss_uses_mesh_when_no_landmarks_are_known(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root, "--landmarks", "0")
            code, data = _ws(
                root,
                "drone-repeater",
                "simulate",
                "--fault",
                "gps-loss",
                "--fault-phase",
                "outbound",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "deployed")
            self.assertEqual(
                [row["mode"] for row in data["run"]["nav_log"]],
                ["mesh", "mesh", "mesh"],
            )

    def test_gps_loss_without_any_fallback_lands_and_keeps_release_state(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(
                root,
                "--landmarks",
                "0",
                "--mesh-relays",
                "0",
                "--nav-fallbacks",
                "optical-flow,landmark,mesh",
            )
            code, data = _ws(
                root,
                "drone-repeater",
                "simulate",
                "--fault",
                "gps-loss",
                "--fault-phase",
                "outbound",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "failsafe_landed")
            self.assertFalse(data["released"])
            self.assertEqual(data["node_status"], "not_deployed")
            self.assertEqual(data["run"]["landed_at"], "launch")
            self.assertIn("no_fallback_navigation", _event_names(data["run"]))
            code, data = _ws(
                root,
                "drone-repeater",
                "simulate",
                "--fault",
                "gps-loss",
                "--fault-phase",
                "return",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "failsafe_landed")
            self.assertTrue(data["released"])
            self.assertEqual(data["node_status"], "deployed")
            self.assertEqual(data["run"]["landed_at"], "site")
            self.assertFalse(data["run"]["drone_home"])
            self.assertTrue(
                any("remains in the field" in row for row in data["warnings"])
            )
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(data["pending_node_count"], 1)

    def test_mesh_fallback_range_limit_is_simulated(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws(
                root,
                "drone-repeater",
                "plan-set",
                "Far mesh site",
                "--distance-m",
                "1200",
                "--landmarks",
                "0",
                "--nav-fallbacks",
                "mesh",
            )
            self.assertEqual(code, 0, data)
            self.assertTrue(data["warnings"])
            code, data = _ws(
                root,
                "drone-repeater",
                "simulate",
                "--fault",
                "gps-loss",
                "--fault-phase",
                "outbound",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "failsafe_landed")
            self.assertEqual(data["run"]["nav_log"][0]["mode"], "none")

    def test_gps_loss_retrieval_with_landmark_retrieves_and_without_lands(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            deploy_id = _seed_deploy(root)["id"]
            code, data = _ws(
                root,
                "drone-repeater",
                "retrieve",
                "--run",
                deploy_id,
                "--fault",
                "gps-loss",
                "--fault-phase",
                "return",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "retrieved")
            self.assertTrue(data["node_returned"])
            self.assertEqual(data["node_status"], "retrieved")
            run = data["run"]
            self.assertEqual(run["nav_log"][-1]["phase"], "return")
            self.assertEqual(run["nav_log"][-1]["mode"], "landmark")
            self.assertFalse(run["gps_ok"])

            root2 = Path(td) / "second"
            root2.mkdir()
            code, data = _ws(
                root2,
                "drone-repeater",
                "plan-set",
                "No fallback",
                "--landmarks",
                "0",
                "--mesh-relays",
                "0",
                "--nav-fallbacks",
                "optical-flow",
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(root2, "drone-repeater", "simulate")
            self.assertEqual(code, 0, data)
            deploy2 = data["run"]["id"]
            code, data = _ws(
                root2,
                "drone-repeater",
                "retrieve",
                "--run",
                deploy2,
                "--fault",
                "gps-loss",
                "--fault-phase",
                "return",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "failsafe_landed")
            self.assertTrue(data["picked_up"])
            self.assertFalse(data["node_returned"])
            self.assertEqual(data["node_status"], "with_landed_drone")
            self.assertTrue(
                any("landed drone away from launch" in row for row in data["warnings"])
            )
            code, data = _ws(root2, "drone-repeater", "status")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["pending_node_count"], 0)
            self.assertEqual(data["landed_drone_node_count"], 1)
            code, data = _ws(root2, "drone-repeater", "retrieve", "--run", deploy2)
            self.assertEqual(code, 1, data)
            self.assertTrue(data["refused"])
            self.assertIn("landed away", data["error"])
            code, data = _ws(root2, "drone-repeater", "checkin", "--run", deploy2)
            self.assertEqual(code, 1, data)
            self.assertTrue(data["refused"])
            self.assertIn("landed away", data["error"])


class CapsAndPrivacyTests(unittest.TestCase):
    def test_plan_snapshot_is_used_for_retrieval_after_replan(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            deploy = _seed_deploy(root)
            code, data = _ws(
                root,
                "drone-repeater",
                "plan-set",
                "New ridge",
                "--mount-height-m",
                "8",
                "--distance-m",
                "800",
                "--cruise-alt-m",
                "14",
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(
                root, "drone-repeater", "retrieve", "--run", deploy["id"]
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "retrieved")
            self.assertEqual(data["run"]["plan"]["site_label"], "North ridge")
            self.assertEqual(data["run"]["plan"]["distance_m"], 300.0)
            self.assertEqual(data["run"]["plan"]["release_alt_m"], 16.0)

    def test_multi_node_targeting_and_run_type_refusals(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            first = _seed_deploy(root)
            code, data = _ws(root, "drone-repeater", "simulate")
            self.assertEqual(code, 0, data)
            second = data["run"]
            code, data = _ws(root, "drone-repeater", "checkin")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["run"]["id"], second["id"])
            code, data = _ws(
                root, "drone-repeater", "retrieve", "--run", first["id"]
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["node_status"], "retrieved")
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(data["pending_node_count"], 1)
            self.assertEqual(data["pending_nodes"][0]["run_id"], second["id"])
            retrieval_id = data["latest_run"]["id"]
            code, data = _ws(
                root, "drone-repeater", "retrieve", "--run", retrieval_id
            )
            self.assertEqual(code, 1, data)
            self.assertIn("deployment run id", data["error"])
            code, data = _ws(
                root, "drone-repeater", "checkin", "--run", retrieval_id
            )
            self.assertEqual(code, 1, data)
            self.assertIn("deployment run", data["error"])
            code, data = _ws(
                root,
                "drone-repeater",
                "simulate",
                "--fault",
                "link-loss",
                "--fault-phase",
                "outbound",
            )
            self.assertEqual(code, 0, data)
            not_released = data["run"]["id"]
            code, data = _ws(
                root, "drone-repeater", "checkin", "--run", not_released
            )
            self.assertEqual(code, 1, data)
            self.assertIn("did not release", data["error"])
            code, data = _ws(
                root, "drone-repeater", "retrieve", "--run", not_released
            )
            self.assertEqual(code, 1, data)
            self.assertIn("did not release", data["error"])

    def test_malformed_plan_snapshot_is_refused_plainly(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_deploy(root)
            state = _state_path(root)
            raw = json.loads(state.read_text(encoding="utf-8"))
            raw["runs"][0]["plan"]["mesh_relays"] = "many"
            malformed = json.dumps(raw, ensure_ascii=False)
            state.write_text(malformed, encoding="utf-8")
            code, data = _ws(root, "drone-repeater", "checkin")
            self.assertEqual(code, 2, data)
            self.assertIn("malformed plan snapshot", data["error"])
            self.assertEqual(state.read_text(encoding="utf-8"), malformed)
            raw["runs"][0]["plan"]["mesh_relays"] = 2
            raw["runs"][0]["plan"]["cruise_alt_m"] = "high"
            malformed = json.dumps(raw, ensure_ascii=False)
            state.write_text(malformed, encoding="utf-8")
            code, data = _ws(root, "drone-repeater", "retrieve")
            self.assertEqual(code, 2, data)
            self.assertIn("malformed plan snapshot", data["error"])
            self.assertEqual(state.read_text(encoding="utf-8"), malformed)
            raw["runs"][0]["plan"] = "not-an-object"
            malformed = json.dumps(raw, ensure_ascii=False)
            state.write_text(malformed, encoding="utf-8")
            code, data = _ws(root, "drone-repeater", "retrieve")
            self.assertEqual(code, 2, data)
            self.assertIn("no plan snapshot", data["error"])
            self.assertEqual(state.read_text(encoding="utf-8"), malformed)
            code, data = _ws(root, "drone-repeater", "checkin")
            self.assertEqual(code, 2, data)
            self.assertIn("malformed plan snapshot", data["error"])
            self.assertEqual(state.read_text(encoding="utf-8"), malformed)

    def test_run_cap_refusal_keeps_existing_runs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root)
            with mock.patch.object(field_dronerepeater, "MAX_RUNS", 1):
                code, data = _ws(root, "drone-repeater", "simulate")
                self.assertEqual(code, 0, data)
                code, data = _ws(root, "drone-repeater", "simulate")
                self.assertEqual(code, 1, data)
                self.assertTrue(data["refused"])
                self.assertIn("run history is full", data["error"])
                code, data = _ws(root, "drone-repeater", "runs")
                self.assertEqual(len(data["runs"]), 1)

    def test_checkin_cap_refusal_keeps_existing_checkins(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_deploy(root)
            with mock.patch.object(field_dronerepeater, "MAX_CHECKINS", 1):
                code, data = _ws(root, "drone-repeater", "checkin")
                self.assertEqual(code, 0, data)
                code, data = _ws(root, "drone-repeater", "checkin", "--heard", "no")
                self.assertEqual(code, 1, data)
                self.assertTrue(data["refused"])
                self.assertIn("check-in history is full", data["error"])
                code, data = _ws(root, "drone-repeater", "status")
                self.assertEqual(data["checkin_count"], 1)
                self.assertEqual(data["latest_checkin"]["node_status"], "checked_in")

    def test_flight_input_and_run_id_validation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root)
            cases = (
                (("--fault", "crash"), "fault must be one of"),
                (("--fault-phase", "landing"), "fault phase must be one of"),
                (("--wind-mps", "3", "--gust-mps", "2"), "at least the sustained wind"),
                (("--wind-mps", "31"), "between 0 and 30"),
                (("--battery-pct", "101"), "between 0 and 100"),
                (("--battery-pct", "nan"), "finite number"),
            )
            for extra, phrase in cases:
                with self.subTest(extra=extra):
                    code, data = _ws(root, "drone-repeater", "simulate", *extra)
                    self.assertEqual(code, 2, data)
                    self.assertIn(phrase, data["error"])
            code, data = _ws(root, "drone-repeater", "runs", "--limit", "0")
            self.assertEqual(code, 2, data)
            self.assertIn("between 1 and 200", data["error"])
            code, data = _ws(root, "drone-repeater", "retrieve", "--run", "run-missing")
            self.assertEqual(code, 2, data)
            self.assertIn("not found", data["error"])
            code, data = _ws(root, "drone-repeater", "retrieve")
            self.assertEqual(code, 1, data)
            self.assertTrue(data["refused"])
            self.assertIn("no deployed", data["error"])

    def test_action_log_keeps_site_label_and_notes_private(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root, "--note", "quiet spot by the fence")
            code, data = _ws(root, "drone-repeater", "simulate")
            self.assertEqual(code, 0, data)
            deploy_id = data["run"]["id"]
            code, data = _ws(
                root,
                "drone-repeater",
                "checkin",
                "--run",
                deploy_id,
                "--note",
                "heard clear on handset",
            )
            self.assertEqual(code, 0, data)
            log_text = (
                root / ".offgrid" / "field" / "actions.json"
            ).read_text(encoding="utf-8")
            self.assertIn("Drone repeater plan saved", log_text)
            self.assertIn("Drone repeater deployment simulated", log_text)
            self.assertIn("Node check-in simulated", log_text)
            for secret in ("North ridge", "quiet spot", "heard clear"):
                with self.subTest(secret=secret):
                    self.assertNotIn(secret, log_text)


if __name__ == "__main__":
    unittest.main()
