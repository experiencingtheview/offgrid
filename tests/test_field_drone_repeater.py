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


def _ws_raw(root, *argv):
    code, out, err = _run([*argv, "--workspace", str(root), "--json"])
    try:
        data = json.loads(out) if out.strip() else {}
    except ValueError as exc:
        raise AssertionError(f"not JSON for {argv}: {out!r} {err!r}") from exc
    return code, data


PREFLIGHT_FLAGS = [
    "--check-plan-limits", "yes",
    "--check-wind-gust", "yes",
    "--check-airspace", "yes",
    "--check-people-drop-zone", "yes",
    "--check-payload-mount", "yes",
    "--check-battery", "yes",
    "--check-failsafe", "yes",
]


def _confirm(root, kind="deploy", run_id=""):
    argv = ["drone-repeater", "launch-confirm", "--for", kind, *PREFLIGHT_FLAGS]
    if run_id:
        argv += ["--run", str(run_id)]
    code, data = _ws_raw(root, *argv)
    if code != 0:
        raise AssertionError(f"launch-confirm failed: {data}")
    return data


def _ws(root, *argv):
    """Run one command; prepare the human launch gate for flight commands."""
    if len(argv) >= 2 and argv[0] == "drone-repeater" and argv[1] in (
        "simulate",
        "retrieve",
    ):
        run_id = ""
        for index, item in enumerate(argv):
            if item == "--run" and index + 1 < len(argv):
                run_id = str(argv[index + 1])
            elif str(item).startswith("--run="):
                run_id = str(item).split("=", 1)[1]
        _confirm(root, "retrieve" if argv[1] == "retrieve" else "deploy", run_id)
    return _ws_raw(root, *argv)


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
            self.assertEqual(plan["geofence_m"], 400.0)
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
            self.assertTrue(any("site survey" in row for row in data["warnings"]))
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
            _confirm(root, "deploy")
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
            _confirm(root, "retrieve")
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
            self.assertTrue(
                any("retrieval marker" in row for row in data["warnings"])
            )
            self.assertEqual(data["retrieval_marker"]["kind"], "drone_and_node")
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(data["pending_node_count"], 0)
            self.assertEqual(data["open_marker_count"], 1)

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
            code, data = _ws_raw(root, "drone-repeater", "retrieve")
            self.assertEqual(code, 2, data)
            self.assertIn("malformed plan snapshot", data["error"])
            self.assertEqual(state.read_text(encoding="utf-8"), malformed)
            raw["runs"][0]["plan"] = "not-an-object"
            malformed = json.dumps(raw, ensure_ascii=False)
            state.write_text(malformed, encoding="utf-8")
            code, data = _ws_raw(root, "drone-repeater", "retrieve")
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


class LaunchGateTests(unittest.TestCase):
    def test_simulate_and_retrieve_refuse_without_human_confirmation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root)
            code, data = _ws_raw(root, "drone-repeater", "simulate")
            self.assertEqual(code, 1, data)
            self.assertTrue(data["refused"])
            self.assertIn("human launch confirmation is required", data["error"])
            self.assertIn("--for deploy", data["error"])
            raw = json.loads(_state_path(root).read_text(encoding="utf-8"))
            self.assertEqual(raw["runs"], [])
            code, data = _ws(root, "drone-repeater", "simulate")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "deployed")
            code, data = _ws_raw(root, "drone-repeater", "retrieve")
            self.assertEqual(code, 1, data)
            self.assertTrue(data["refused"])
            self.assertIn("human launch confirmation is required", data["error"])
            self.assertIn("--for retrieve", data["error"])
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(data["run_count"], 1)
            self.assertEqual(data["pending_node_count"], 1)

    def test_launch_confirm_needs_yes_and_active_plan_and_is_single_use(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws_raw(
                root, "drone-repeater", "launch-confirm", *PREFLIGHT_FLAGS
            )
            self.assertEqual(code, 1, data)
            self.assertTrue(data["refused"])
            self.assertIn("no active drone repeater plan", data["error"])
            _seed_plan(root)
            for extra in ((), ("--confirmed", "no"), ("--confirmed", "maybe")):
                with self.subTest(extra=extra):
                    code, data = _ws_raw(
                        root, "drone-repeater", "launch-confirm", *extra
                    )
                    self.assertEqual(code, 1, data)
                    self.assertTrue(data["refused"])
                    self.assertIn("must confirm", data["error"])
            code, data = _ws_raw(
                root,
                "drone-repeater",
                "launch-confirm",
                "--for",
                "sideways",
                *PREFLIGHT_FLAGS,
            )
            self.assertEqual(code, 2, data)
            self.assertIn("launch confirmation kind must be one of", data["error"])
            code, data = _ws(root, "drone-repeater", "status")
            self.assertFalse(data["launch_confirmation_ready"])
            self.assertEqual(
                data["launch_confirmations_ready"],
                {"deploy": False, "retrieve": False},
            )
            self.assertTrue(data["human_launch_confirmation_required"])
            self.assertFalse(data["autonomous_flight"])
            self.assertFalse(data["autonomous_pursuit"])
            _confirm(root, "retrieve")
            code, data = _ws_raw(root, "drone-repeater", "simulate")
            self.assertEqual(code, 1, data)
            self.assertIn("--for deploy", data["error"])
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(
                data["launch_confirmations_ready"],
                {"deploy": False, "retrieve": True},
            )
            _confirm(root, "deploy")
            code, data = _ws_raw(root, "drone-repeater", "simulate")
            self.assertEqual(code, 0, data)
            confirmation = data["launch_confirmation"]
            self.assertTrue(confirmation["human_confirmed"])
            self.assertEqual(confirmation["kind"], "deploy")
            self.assertTrue(confirmation["confirmed_at"])
            self.assertEqual(
                data["run"]["launch_confirmation"]["id"], confirmation["id"]
            )
            self.assertTrue(data["human_launch_confirmed"])
            self.assertFalse(data["autonomous_flight"])
            self.assertFalse(data["autonomous_pursuit"])
            code, data = _ws_raw(root, "drone-repeater", "simulate")
            self.assertEqual(code, 1, data)
            self.assertIn("human launch confirmation is required", data["error"])
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(data["run_count"], 1)
            self.assertFalse(data["launch_confirmation_ready"])
            log_text = (
                root / ".offgrid" / "field" / "actions.json"
            ).read_text(encoding="utf-8")
            self.assertIn("Human confirmed simulated drone launch", log_text)
            self.assertNotIn("North ridge", log_text)

    def test_retrieve_confirmation_binds_to_deployment_plan_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root)
            code, data = _ws(root, "drone-repeater", "simulate")
            self.assertEqual(code, 0, data)
            deploy_id = data["run"]["id"]
            old_plan_id = data["run"]["plan_id"]
            code, data = _ws(root, "drone-repeater", "plan-set", "New site")
            self.assertEqual(code, 0, data)
            new_plan_id = data["plan"]["id"]
            self.assertNotEqual(new_plan_id, old_plan_id)
            code, data = _ws(
                root,
                "drone-repeater",
                "launch-confirm",
                "--for",
                "retrieve",
                *PREFLIGHT_FLAGS,
            )
            self.assertEqual(code, 0, data)
            confirmation = data["launch_confirmation"]
            self.assertEqual(confirmation["plan_id"], old_plan_id)
            self.assertEqual(confirmation["target_run_id"], deploy_id)
            self.assertEqual(confirmation["active_plan_id"], new_plan_id)
            code, data = _ws_raw(
                root, "drone-repeater", "retrieve", "--run", deploy_id
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "retrieved")
            run = data["run"]
            self.assertEqual(run["plan"]["id"], old_plan_id)
            self.assertEqual(run["site_label"], "North ridge")
            self.assertEqual(run["launch_confirmation"]["plan_id"], old_plan_id)
            self.assertEqual(run["launch_confirmation"]["target_run_id"], deploy_id)

            root2 = Path(td) / "mismatch"
            root2.mkdir()
            _seed_plan(root2)
            code, data = _ws(root2, "drone-repeater", "simulate")
            self.assertEqual(code, 0, data)
            deploy2 = data["run"]["id"]
            code, data = _ws(root2, "drone-repeater", "plan-set", "New site")
            self.assertEqual(code, 0, data)
            code, data = _ws(
                root2,
                "drone-repeater",
                "launch-confirm",
                "--for",
                "retrieve",
                *PREFLIGHT_FLAGS,
            )
            self.assertEqual(code, 0, data)
            state = _state_path(root2)
            raw = json.loads(state.read_text(encoding="utf-8"))
            raw["launch_gate"]["retrieve"]["plan_id"] = "plan-wrong"
            tampered = json.dumps(raw, ensure_ascii=False)
            state.write_text(tampered, encoding="utf-8")
            code, data = _ws_raw(
                root2, "drone-repeater", "retrieve", "--run", deploy2
            )
            self.assertEqual(code, 1, data)
            self.assertTrue(data["refused"])
            self.assertIn("different retrieval plan", data["error"])
            self.assertEqual(state.read_text(encoding="utf-8"), tampered)

    def test_plan_change_clears_ready_confirmation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root)
            _confirm(root, "deploy")
            code, data = _ws(root, "drone-repeater", "status")
            self.assertTrue(data["launch_confirmation_ready"])
            code, data = _ws(root, "drone-repeater", "plan-set", "New ridge")
            self.assertEqual(code, 0, data)
            new_plan = data["plan"]
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(
                data["launch_confirmations_ready"],
                {"deploy": False, "retrieve": False},
            )
            code, data = _ws_raw(root, "drone-repeater", "simulate")
            self.assertEqual(code, 1, data)
            self.assertIn("human launch confirmation is required", data["error"])
            code, data = _ws(root, "drone-repeater", "simulate")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["run"]["plan_id"], new_plan["id"])


class GeofenceTests(unittest.TestCase):
    def test_geofence_plan_default_custom_and_refusals(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            plan = _seed_plan(root)
            self.assertEqual(plan["geofence_m"], 400.0)
            code, data = _ws(
                root, "drone-repeater", "plan-set", "Fence site", "--geofence-m", "500"
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["plan"]["geofence_m"], 500.0)
            for value, phrase in (
                ("320", "must be at least 325 m"),
                ("6001", "between 1 and 6000"),
                ("0", "between 1 and 6000"),
                ("low", "must be a number"),
            ):
                with self.subTest(value=value):
                    code, data = _ws(
                        root,
                        "drone-repeater",
                        "plan-set",
                        "Fence site",
                        "--geofence-m",
                        value,
                    )
                    self.assertEqual(code, 2, data)
                    self.assertIn(phrase, data["error"])
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(data["plan"]["geofence_m"], 500.0)
            self.assertNotEqual(data["plan"]["site_label"], "Fence site")
            self.assertTrue(data["plan"]["site_label_redacted"])
            self.assertNotIn("Fence site", json.dumps(data["plan"]))
            self.assertEqual(data["hidden_plan_count"], 1)
            self.assertEqual(data["plan_count"], 2)

    def test_geofence_fault_outbound_returns_home(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root)
            code, data = _ws(
                root,
                "drone-repeater",
                "simulate",
                "--fault",
                "geofence",
                "--fault-phase",
                "outbound",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "failsafe_returned")
            self.assertFalse(data["released"])
            self.assertEqual(data["node_status"], "not_deployed")
            self.assertIsNone(data["retrieval_marker"])
            run = data["run"]
            self.assertEqual(
                _event_names(run),
                [
                    "took_off",
                    "geofence_breach",
                    "failsafe_return",
                    "landed_home",
                ],
            )
            self.assertTrue(run["geofence_excursion_attempted"])
            self.assertTrue(run["geofence_enforced"])
            self.assertTrue(run["within_geofence"])
            self.assertTrue(run["site_inside_geofence"])
            self.assertEqual(run["geofence_m"], 400.0)
            self.assertEqual(run["landed_at"], "launch")
            self.assertTrue(run["drone_home"])
            decision = run["failsafe_decision"]
            self.assertEqual(decision["action"], "return_to_home")
            self.assertEqual(decision["trigger"], "geofence boundary reached")
            self.assertTrue(decision["inside_geofence"])
            self.assertEqual(data["failsafe_decision"]["action"], "return_to_home")
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(data["open_marker_count"], 0)
            self.assertEqual(data["pending_node_count"], 0)

    def test_geofence_fault_at_site_lands_and_marks_the_simulated_drone(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root, "--failsafe", "land")
            code, data = _ws(
                root,
                "drone-repeater",
                "simulate",
                "--fault",
                "geofence",
                "--fault-phase",
                "site",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "failsafe_landed")
            self.assertFalse(data["released"])
            self.assertTrue(data["flight_go"])
            self.assertEqual(data["node_status"], "not_deployed")
            run = data["run"]
            self.assertEqual(run["landed_at"], "site")
            self.assertFalse(run["drone_home"])
            self.assertTrue(run["geofence_enforced"])
            self.assertTrue(run["within_geofence"])
            self.assertIn("geofence_breach", _event_names(run))
            self.assertIn("failsafe_land", _event_names(run))
            self.assertIn("retrieval_marker", _event_names(run))
            decision = run["failsafe_decision"]
            self.assertEqual(decision["action"], "land_in_place")
            self.assertEqual(decision["why"], "the plan failsafe action is land")
            self.assertEqual(decision["position"], "site")
            marker = data["retrieval_marker"]
            self.assertEqual(marker["kind"], "drone_and_node")
            self.assertEqual(marker["status"], "open")
            self.assertEqual(marker["landed_at"], "site")
            self.assertEqual(marker["node_status"], "not_deployed")
            self.assertEqual(marker["run_id"], run["id"])
            self.assertEqual(run["marker_id"], marker["id"])
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(data["open_marker_count"], 1)
            self.assertEqual(data["pending_node_count"], 0)
            self.assertEqual(data["markers"][0]["id"], marker["id"])

    def test_geofence_fault_after_release_keeps_node_deployed_and_marks_drone(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root, "--failsafe", "land")
            code, data = _ws(
                root,
                "drone-repeater",
                "simulate",
                "--fault",
                "geofence",
                "--fault-phase",
                "return",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "failsafe_landed")
            self.assertTrue(data["released"])
            self.assertEqual(data["node_status"], "deployed")
            self.assertEqual(data["run"]["landed_at"], "site")
            marker = data["retrieval_marker"]
            self.assertEqual(marker["kind"], "drone")
            self.assertEqual(marker["node_status"], "deployed")
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(data["pending_node_count"], 1)
            self.assertEqual(data["open_marker_count"], 1)
            self.assertEqual(data["landed_drone_node_count"], 0)
            code, data = _ws(root, "drone-repeater", "checkin")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["node_status"], "checked_in")

    def test_old_plan_snapshot_without_geofence_uses_default_on_retrieval(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_deploy(root)
            state = _state_path(root)
            raw = json.loads(state.read_text(encoding="utf-8"))
            del raw["runs"][0]["plan"]["geofence_m"]
            state.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
            code, data = _ws(root, "drone-repeater", "retrieve")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "retrieved")
            self.assertEqual(data["run"]["geofence_m"], 400.0)
            self.assertTrue(data["run"]["site_inside_geofence"])


class FailsafeDecisionTests(unittest.TestCase):
    def test_return_vs_land_decision_fields_and_reserve_rules(self) -> None:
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
            self.assertIsNone(data["retrieval_marker"])
            decision = data["run"]["failsafe_decision"]
            self.assertEqual(decision["action"], "return_to_home")
            self.assertEqual(decision["trigger"], "low battery")
            self.assertIn("at or above the 20.0% reserve", decision["why"])
            self.assertEqual(decision["reserve_pct"], 20.0)
            self.assertGreaterEqual(decision["return_landing_battery_pct"], 20.0)
            self.assertTrue(decision["inside_geofence"])
            self.assertEqual(data["run"]["landed_at"], "launch")

            root2 = Path(td) / "far"
            root2.mkdir()
            _seed_plan(root2, "--distance-m", "900")
            code, data = _ws(
                root2,
                "drone-repeater",
                "simulate",
                "--fault",
                "low-battery",
                "--fault-phase",
                "site",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "failsafe_landed")
            decision = data["run"]["failsafe_decision"]
            self.assertEqual(decision["action"], "land_in_place")
            self.assertIn("below the 20.0% reserve", decision["why"])
            self.assertLess(decision["return_landing_battery_pct"], 20.0)
            self.assertEqual(data["run"]["landed_at"], "site")
            self.assertFalse(data["run"]["drone_home"])
            marker = data["retrieval_marker"]
            self.assertEqual(marker["kind"], "drone_and_node")
            self.assertEqual(marker["node_status"], "not_deployed")
            self.assertTrue(
                any("retrieval marker" in row for row in data["warnings"])
            )
            code, data = _ws(root2, "drone-repeater", "status")
            self.assertEqual(data["open_marker_count"], 1)
            self.assertEqual(data["pending_node_count"], 0)

            root3 = Path(td) / "land"
            root3.mkdir()
            _seed_plan(root3, "--failsafe", "land")
            code, data = _ws(
                root3,
                "drone-repeater",
                "simulate",
                "--fault",
                "link-loss",
                "--fault-phase",
                "outbound",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "failsafe_landed")
            decision = data["run"]["failsafe_decision"]
            self.assertEqual(decision["action"], "land_in_place")
            self.assertEqual(decision["why"], "the plan failsafe action is land")
            self.assertEqual(data["run"]["landed_at"], "launch")
            self.assertIsNone(data["retrieval_marker"])
            self.assertEqual(data["warnings"], [])
            code, data = _ws(root3, "drone-repeater", "status")
            self.assertEqual(data["open_marker_count"], 0)

    def test_retrieval_markers_and_resolve_flow(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root, "--distance-m", "900")
            code, data = _ws(root, "drone-repeater", "simulate")
            self.assertEqual(code, 0, data)
            deploy_id = data["run"]["id"]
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
            self.assertEqual(data["outcome"], "failsafe_landed")
            self.assertTrue(data["picked_up"])
            self.assertFalse(data["node_returned"])
            self.assertEqual(data["node_status"], "with_landed_drone")
            marker = data["retrieval_marker"]
            self.assertEqual(marker["kind"], "drone_and_node")
            self.assertEqual(marker["node_status"], "with_landed_drone")
            self.assertEqual(marker["deploy_run_id"], deploy_id)
            self.assertEqual(data["run"]["marker_id"], marker["id"])
            marker_id = marker["id"]
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(data["open_marker_count"], 1)
            self.assertEqual(data["pending_node_count"], 0)
            self.assertEqual(data["landed_drone_node_count"], 1)
            self.assertEqual(data["markers"][0]["id"], marker_id)
            code, data = _ws(root, "drone-repeater", "markers")
            self.assertEqual(code, 0, data)
            self.assertEqual([row["id"] for row in data["markers"]], [marker_id])
            code, data = _ws(root, "drone-repeater", "markers", "--all")
            self.assertEqual(len(data["markers"]), 1)
            code, data = _ws(
                root, "drone-repeater", "marker-resolve", "--marker", marker_id
            )
            self.assertEqual(code, 1, data)
            self.assertTrue(data["refused"])
            self.assertIn("must confirm the recovery", data["error"])
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(data["open_marker_count"], 1)
            code, data = _ws(
                root,
                "drone-repeater",
                "marker-resolve",
                "--marker",
                marker_id,
                "--confirmed",
                "yes",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["marker"]["status"], "resolved")
            self.assertTrue(data["marker"]["resolved_at"])
            self.assertEqual(data["open_marker_count"], 0)
            code, data = _ws(root, "drone-repeater", "markers")
            self.assertEqual(data["markers"], [])
            code, data = _ws(root, "drone-repeater", "markers", "--all")
            self.assertEqual(data["markers"][0]["status"], "resolved")
            code, data = _ws(
                root,
                "drone-repeater",
                "marker-resolve",
                "--marker",
                marker_id,
                "--confirmed",
                "yes",
            )
            self.assertEqual(code, 1, data)
            self.assertIn("already resolved", data["error"])
            code, data = _ws(
                root, "drone-repeater", "marker-resolve", "--confirmed", "yes"
            )
            self.assertEqual(code, 2, data)
            self.assertIn("marker id is required", data["error"])
            code, data = _ws(
                root,
                "drone-repeater",
                "marker-resolve",
                "--marker",
                "marker-missing",
                "--confirmed",
                "yes",
            )
            self.assertEqual(code, 2, data)
            self.assertIn("not found", data["error"])
            log_text = (
                root / ".offgrid" / "field" / "actions.json"
            ).read_text(encoding="utf-8")
            self.assertIn("Drone retrieval marker resolved", log_text)
            self.assertNotIn("North ridge", log_text)

    def test_retrieval_marker_cap_refusal_uses_confirmation_and_keeps_state(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root, "--distance-m", "900")
            with mock.patch.object(field_dronerepeater, "MAX_MARKERS", 1):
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
                self.assertIsNotNone(data["retrieval_marker"])
                code, data = _ws(
                    root,
                    "drone-repeater",
                    "simulate",
                    "--fault",
                    "low-battery",
                    "--fault-phase",
                    "site",
                )
                self.assertEqual(code, 1, data)
                self.assertTrue(data["refused"])
                self.assertIn("marker history is full", data["error"])
                self.assertIn("confirmation was used", data["error"])
                code, data = _ws(root, "drone-repeater", "status")
                self.assertEqual(data["run_count"], 1)
                self.assertEqual(data["open_marker_count"], 1)
                self.assertFalse(data["launch_confirmation_ready"])
                code, data = _ws_raw(root, "drone-repeater", "simulate")
                self.assertEqual(code, 1, data)
                self.assertTrue(data["refused"])
                self.assertIn("human launch confirmation is required", data["error"])

    def test_markers_and_launch_gate_state_are_strict_but_legacy_state_loads(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_deploy(root)
            state = _state_path(root)
            original = json.loads(state.read_text(encoding="utf-8"))
            for key, value, phrase in (
                ("markers", "bad", "malformed markers list"),
                ("launch_gate", "bad", "malformed launch_gate object"),
                ("launch_gate", {"deploy": "bad"}, "malformed launch_gate object"),
            ):
                with self.subTest(key=key, value=value):
                    raw = json.loads(json.dumps(original))
                    raw[key] = value
                    broken = json.dumps(raw, ensure_ascii=False)
                    state.write_text(broken, encoding="utf-8")
                    code, data = _ws(root, "drone-repeater", "status")
                    self.assertEqual(code, 2, data)
                    self.assertIn(phrase, data["error"])
                    self.assertEqual(state.read_text(encoding="utf-8"), broken)
            raw = json.loads(json.dumps(original))
            del raw["markers"]
            del raw["launch_gate"]
            legacy = json.dumps(raw, ensure_ascii=False)
            state.write_text(legacy, encoding="utf-8")
            code, data = _ws(root, "drone-repeater", "status")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["open_marker_count"], 0)
            self.assertFalse(data["launch_confirmation_ready"])
            self.assertEqual(
                data["launch_confirmations_ready"],
                {"deploy": False, "retrieve": False},
            )
            self.assertEqual(state.read_text(encoding="utf-8"), legacy)


class Part107Tests(unittest.TestCase):
    def _part_107(self, root, *extra):
        return _ws(root, "drone-repeater", "part-107", *extra)

    def test_business_sub_250g_still_needs_part_107_registration_and_certificate(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = self._part_107(
                root,
                "--purpose",
                "business",
                "--weight-g",
                "249",
                "--altitude-ft",
                "200",
                "--controlled-airspace",
                "no",
                "--visual-line-of-sight",
                "yes",
                "--over-people",
                "no",
                "--night",
                "no",
                "--payload-drop",
                "yes",
                "--pilot-certificate",
                "yes",
                "--registered",
                "yes",
                "--trust-test",
                "no",
            )
            self.assertEqual(code, 0, data)
            self.assertTrue(data["part_107_required"])
            self.assertTrue(data["sub_250g"])
            self.assertEqual(data["all_up_weight_g"], 249.0)
            self.assertTrue(data["registration_required"])
            self.assertTrue(data["remote_pilot_certificate_required"])
            self.assertTrue(data["remote_id_required"])
            self.assertFalse(data["trust_required"])
            self.assertFalse(data["recreational_exception"])
            self.assertFalse(data["airspace_authorization_required"])
            self.assertEqual(data["waivers_required"], [])
            self.assertEqual(data["blockers"], [])
            self.assertEqual(data["missing_or_unconfirmed"], [])
            self.assertTrue(
                any("does not avoid Part 107" in row for row in data["warnings"])
            )
            self.assertTrue(
                any("even one under 250 g" in row for row in data["requirements"])
            )
            self.assertTrue(any("107.23" in row for row in data["requirements"]))
            self.assertIn("even when the drone weighs under 250 g", data["message"])
            self.assertEqual(len(data["steps"]), 8)
            self.assertTrue(data["not_legal_advice"])
            self.assertFalse(data["flight_approval"])
            self.assertTrue(data["simulation_only"])
            self.assertTrue(data["human_launch_confirmation_required"])
            self.assertFalse(data["autonomous_flight"])
            self.assertFalse(data["autonomous_pursuit"])
            self.assertEqual(
                [row["id"] for row in data["sources"]],
                list(field_dronerepeater.PART_107_SOURCE_IDS),
            )
            for row in data["sources"]:
                host = row["url"].split("/")[2].lower()
                self.assertTrue(
                    any(
                        host == allowed or host.endswith("." + allowed)
                        for allowed in field_sources.OFFICIAL_HOSTS
                    ),
                    f"{row['id']} host is not official: {host}",
                )
            self.assertFalse(_state_path(root).exists())

    def test_missing_credentials_unknowns_and_heavy_weight_are_flagged(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = self._part_107(
                root, "--purpose", "business", "--weight-g", "249"
            )
            self.assertEqual(code, 0, data)
            missing = " ".join(data["missing_or_unconfirmed"])
            self.assertIn("Remote pilot certificate", missing)
            self.assertIn("FAA registration and marking", missing)
            self.assertIn("Airspace class is not confirmed", missing)
            self.assertIn("Visual line of sight is not confirmed", missing)
            self.assertIn("over people is not confirmed", missing)
            self.assertIn("at night is not confirmed", missing)
            warnings = " ".join(data["warnings"])
            self.assertIn("not legal advice", warnings)
            self.assertIn("Airspace class is not confirmed", warnings)
            self.assertIn("Confirm visual line of sight", warnings)
            self.assertEqual(data["blockers"], [])
            code, data = self._part_107(
                root,
                "--purpose",
                "business",
                "--weight-g",
                "30000",
                "--altitude-ft",
                "100",
                "--controlled-airspace",
                "no",
                "--visual-line-of-sight",
                "yes",
                "--over-people",
                "no",
                "--night",
                "no",
                "--payload-drop",
                "no",
                "--pilot-certificate",
                "yes",
                "--registered",
                "yes",
            )
            self.assertEqual(code, 0, data)
            self.assertFalse(data["small_uas_under_55_lb"])
            self.assertTrue(data["blockers"])
            self.assertIn("55 lb", data["blockers"][0])
            self.assertFalse(data["sub_250g"])

    def test_recreational_threshold_pure_recreation_and_unsure(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            base = (
                "--purpose",
                "recreational",
                "--altitude-ft",
                "200",
                "--controlled-airspace",
                "no",
                "--visual-line-of-sight",
                "yes",
                "--over-people",
                "no",
                "--night",
                "no",
                "--payload-drop",
                "no",
                "--trust-test",
                "yes",
            )
            code, data = self._part_107(root, *base, "--weight-g", "249")
            self.assertEqual(code, 0, data)
            self.assertFalse(data["part_107_required"])
            self.assertTrue(data["sub_250g"])
            self.assertFalse(data["registration_required"])
            self.assertFalse(data["remote_pilot_certificate_required"])
            self.assertTrue(data["trust_required"])
            self.assertFalse(data["remote_id_required"])
            self.assertTrue(data["recreational_exception"])
            self.assertEqual(data["missing_or_unconfirmed"], [])
            warnings = " ".join(data["warnings"])
            self.assertIn("purely for fun", warnings)
            self.assertTrue(
                any("TRUST" in row for row in data["requirements"])
            )
            code, data = self._part_107(
                root, *base, "--weight-g", "250", "--registered", "yes"
            )
            self.assertEqual(code, 0, data)
            self.assertTrue(data["registration_required"])
            self.assertTrue(data["remote_id_required"])
            self.assertEqual(data["missing_or_unconfirmed"], [])
            self.assertIn("250 g or more", data["steps"][2]["detail"])
            code, data = self._part_107(root, *base)
            self.assertEqual(code, 0, data)
            self.assertIsNone(data["all_up_weight_g"])
            self.assertIsNone(data["registration_required"])
            self.assertIsNone(data["remote_id_required"])
            self.assertIn(
                "All-up weight is not known",
                " ".join(data["missing_or_unconfirmed"]),
            )
            self.assertTrue(
                any("All-up weight is unknown" in row for row in data["warnings"])
            )
            code, data = self._part_107(
                root,
                "--purpose",
                "unsure",
                "--weight-g",
                "249",
                "--altitude-ft",
                "200",
                "--controlled-airspace",
                "no",
                "--visual-line-of-sight",
                "yes",
                "--over-people",
                "no",
                "--night",
                "no",
                "--payload-drop",
                "no",
                "--pilot-certificate",
                "yes",
                "--registered",
                "yes",
            )
            self.assertEqual(code, 0, data)
            self.assertTrue(data["part_107_required"])
            self.assertTrue(data["registration_required"])
            self.assertTrue(
                any("When unsure" in row for row in data["warnings"])
            )
            self.assertIn("When unsure, follow Part 107", data["message"])

    def test_waivers_airspace_night_drop_and_recreational_limits(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = self._part_107(
                root,
                "--purpose",
                "business",
                "--weight-g",
                "500",
                "--altitude-ft",
                "450",
                "--controlled-airspace",
                "yes",
                "--visual-line-of-sight",
                "no",
                "--over-people",
                "yes",
                "--night",
                "yes",
                "--payload-drop",
                "yes",
                "--pilot-certificate",
                "yes",
                "--registered",
                "yes",
            )
            self.assertEqual(code, 0, data)
            waivers = " ".join(data["waivers_required"])
            self.assertIn("Beyond visual line of sight", waivers)
            self.assertIn("Operations over people", waivers)
            self.assertIn("above 400 ft", waivers)
            self.assertTrue(data["airspace_authorization_required"])
            missing = " ".join(data["missing_or_unconfirmed"])
            self.assertIn("FAA airspace authorization is needed", missing)
            self.assertIn("BVLOS waiver", missing)
            self.assertIn("Operations-over-people", missing)
            self.assertIn("above 400 ft AGL", missing)
            warnings = " ".join(data["warnings"])
            self.assertIn("Night operations", warnings)
            self.assertIn("107.23(b)", warnings)
            self.assertIn("hazardous material", warnings)
            self.assertIn("Controlled airspace", warnings)
            self.assertIn("above 400 ft above ground level", warnings)
            requirements = " ".join(data["requirements"])
            self.assertIn("100 mph", requirements)
            self.assertIn("3 statute miles", requirements)
            self.assertIn("Class B, C, D", requirements)
            self.assertIn("Category 1 to 4", waivers)
            self.assertIn("structure exception", waivers)
            code, data = self._part_107(
                root,
                "--purpose",
                "recreational",
                "--weight-g",
                "200",
                "--altitude-ft",
                "450",
                "--controlled-airspace",
                "no",
                "--visual-line-of-sight",
                "no",
                "--over-people",
                "yes",
                "--night",
                "no",
                "--payload-drop",
                "no",
                "--trust-test",
                "yes",
            )
            self.assertEqual(code, 0, data)
            self.assertFalse(data["part_107_required"])
            self.assertEqual(data["waivers_required"], [])
            warnings = " ".join(data["warnings"])
            self.assertIn("recreational exception requires", warnings)
            self.assertIn("must not fly over people", warnings)
            self.assertIn("400 ft above ground level", warnings)

    def test_part_107_validation_and_plain_text(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for extra, phrase in (
                (("--purpose", "fun"), "purpose must be one of"),
                (("--weight-g", "0"), "between 1 and 50000"),
                (("--weight-g", "nan"), "finite number"),
                (("--altitude-ft", "5001"), "between 0 and 5000"),
                (("--controlled-airspace", "maybe"), "controlled airspace must be one of"),
                (("--over-people", "sometimes"), "over people must be one of"),
                (("--payload-drop", "maybe"), "payload drop must be one of"),
            ):
                with self.subTest(extra=extra):
                    code, data = self._part_107(root, *extra)
                    self.assertEqual(code, 2, data)
                    self.assertIn(phrase, data["error"])
            self.assertFalse(_state_path(root).exists())
            code, out, _err = _run(
                [
                    "drone-repeater",
                    "part-107",
                    "--purpose",
                    "business",
                    "--weight-g",
                    "249",
                    "--altitude-ft",
                    "200",
                    "--controlled-airspace",
                    "no",
                    "--visual-line-of-sight",
                    "no",
                    "--over-people",
                    "yes",
                    "--night",
                    "no",
                    "--payload-drop",
                    "yes",
                    "--pilot-certificate",
                    "yes",
                    "--registered",
                    "yes",
                    "--workspace",
                    str(root),
                ]
            )
            self.assertEqual(code, 0)
            self.assertIn("Part 107 applies", out)
            self.assertIn("REQUIREMENT: ", out)
            self.assertIn("Do not exceed 100 mph", out)
            self.assertIn("WAIVER: Beyond visual line of sight", out)
            self.assertIn("WAIVER: Operations over people", out)
            self.assertIn("Step 1:", out)
            self.assertIn("does not avoid Part 107", out)
            self.assertIn("SOURCE: ", out)
            self.assertIn("ecfr.gov", out)
            self.assertIn("not legal advice", out)
            self.assertFalse(_state_path(root).exists())

    def test_part_107_sources_and_safety_text_cover_sub_250g_business(self) -> None:
        for source_id in ("faa-part-107", "faa-register-drone", "ecfr-part-107-23"):
            with self.subTest(source_id=source_id):
                self.assertIn(source_id, field_sources.SOURCES)
                self.assertIn(source_id, field_dronerepeater.SOURCE_IDS)
                row = field_sources.SOURCES[source_id]
                host = row["url"].split("/")[2].lower()
                self.assertTrue(
                    any(
                        host == allowed or host.endswith("." + allowed)
                        for allowed in field_sources.OFFICIAL_HOSTS
                    ),
                    f"{source_id} host is not official: {host}",
                )
        self.assertIn("0.55 pounds (250 grams) or less", field_sources.SOURCES["faa-register-drone"]["supports"])
        self.assertIn("Part 107", field_sources.SOURCES["faa-register-drone"]["supports"])
        self.assertIn("undue hazard", field_sources.SOURCES["ecfr-part-107-23"]["supports"])
        procedure = field_dronerepeater.SAFETY["safe_procedure"]
        self.assertIn("even one under 250 grams", procedure)
        self.assertIn("even with a drone under 250 grams", procedure)
        self.assertIn("part-107 action", procedure)
        self.assertIn("human launch confirmation before a simulated flight can launch or move", field_dronerepeater.LIMITS)
        self.assertIn("no autonomous pursuit", field_dronerepeater.LIMITS)


class FollowUpTests(unittest.TestCase):
    def test_preflight_named_checks_are_required_and_stored_in_runs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root)
            code, data = _ws_raw(
                root, "drone-repeater", "launch-confirm", "--for", "deploy", "--confirmed", "yes"
            )
            self.assertEqual(code, 1, data)
            self.assertTrue(data["refused"])
            self.assertIn("must confirm each named preflight check", data["error"])
            code, data = _ws_raw(
                root,
                "drone-repeater",
                "launch-confirm",
                "--for",
                "deploy",
                "--check-plan-limits",
                "yes",
                "--check-airspace",
                "no",
            )
            self.assertEqual(code, 1, data)
            self.assertIn("airspace", data["error"])
            self.assertIn("measured wind and gust", data["error"])
            confirmation = _confirm(root, "deploy")["launch_confirmation"]
            self.assertTrue(all(confirmation["checked_items"].values()))
            self.assertEqual(len(confirmation["checked_items"]), 7)
            self.assertTrue(confirmation["expires_at"])
            code, data = _ws_raw(root, "drone-repeater", "simulate")
            self.assertEqual(code, 0, data)
            run = data["run"]
            self.assertEqual(run["preflight_checks"], confirmation["checked_items"])
            self.assertEqual(
                run["launch_confirmation"]["checked_items"],
                confirmation["checked_items"],
            )

    def test_confirmation_expires_and_weather_change_makes_it_stale(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root)
            _confirm(root, "deploy")
            state = _state_path(root)
            raw = json.loads(state.read_text(encoding="utf-8"))
            raw["launch_gate"]["deploy"]["confirmed_at"] = "2020-01-01T00:00:00Z"
            state.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
            code, data = _ws_raw(root, "drone-repeater", "simulate")
            self.assertEqual(code, 1, data)
            self.assertTrue(data["refused"])
            self.assertIn("expired", data["error"])
            code, data = _ws(root, "drone-repeater", "status")
            self.assertFalse(data["launch_confirmation_ready"])
            _confirm(root, "deploy")
            code, data = _ws(root, "drone-repeater", "weather", "--wind-mps", "4", "--gust-mps", "7")
            self.assertEqual(code, 0, data)
            code, data = _ws(root, "drone-repeater", "status")
            self.assertFalse(data["launch_confirmation_ready"])
            code, data = _ws_raw(root, "drone-repeater", "simulate")
            self.assertEqual(code, 1, data)
            self.assertIn("new weather or wind data", data["error"])
            raw = json.loads(state.read_text(encoding="utf-8"))
            self.assertIsNone(raw["launch_gate"]["deploy"])
            _confirm(root, "deploy")
            code, data = _ws_raw(root, "drone-repeater", "simulate")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["run"]["wind_mps"], 4.0)
            self.assertEqual(data["run"]["gust_mps"], 7.0)

    def test_wind_direction_and_return_leg_headwind_change_return_energy(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root)
            _confirm(root, "deploy")
            code, tail = _ws(
                root,
                "drone-repeater",
                "simulate",
                "--wind-mps",
                "5",
                "--wind-direction",
                "tailwind",
            )
            self.assertEqual(code, 0, tail)
            run = tail["run"]
            self.assertEqual(run["return_headwind_mps"], 5.0)
            self.assertEqual(run["outbound_headwind_mps"], -5.0)
            tail_return_energy = run["energy_range"]["expected"]["return_energy_pct"]
            _confirm(root, "deploy")
            code, head = _ws(
                root,
                "drone-repeater",
                "simulate",
                "--wind-mps",
                "5",
                "--wind-direction",
                "headwind",
            )
            self.assertEqual(code, 0, head)
            run = head["run"]
            self.assertEqual(run["return_headwind_mps"], -5.0)
            head_return_energy = run["energy_range"]["expected"]["return_energy_pct"]
            self.assertGreater(tail_return_energy, head_return_energy)
            _confirm(root, "deploy")
            code, data = _ws(
                root,
                "drone-repeater",
                "simulate",
                "--outbound-wind-mps",
                "1",
                "--return-wind-mps",
                "7",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["run"]["outbound_headwind_mps"], 1.0)
            self.assertEqual(data["run"]["return_headwind_mps"], 7.0)

    def test_worst_case_energy_range_refuses_takeoff_below_reserve(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(
                root,
                "--wind-uncertainty-mps",
                "8",
                "--hover-uncertainty-s",
                "30",
                "--battery-uncertainty-pct",
                "40",
            )
            code, data = _ws(root, "drone-repeater", "simulate", "--battery-pct", "75")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "no_go_worst_case")
            self.assertFalse(data["flight_go"])
            run = data["run"]
            energy = run["energy_range"]
            self.assertIn("best", energy)
            self.assertIn("expected", energy)
            self.assertIn("worst", energy)
            self.assertLess(
                energy["best"]["mission_energy_pct"],
                energy["worst"]["mission_energy_pct"],
            )
            self.assertTrue(energy["worst_case_below_reserve"])
            self.assertTrue(any("worst-case return" in row for row in data["warnings"]))
            self.assertIn("energy_range", data["run"])

    def test_drop_zone_warning_and_release_refusal(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root)
            code, data = _ws(root, "drone-repeater", "simulate")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "deployed")
            self.assertTrue(any("no drop zone" in row for row in data["warnings"]))
            code, data = _ws(
                root,
                "drone-repeater",
                "drop-zone",
                "--canopy-height-m",
                "12",
                "--clear-radius-m",
                "5",
                "--people-below",
                "yes",
                "--animals-below",
                "no",
                "--power-lines",
                "yes",
                "--roads",
                "no",
                "--water",
                "no",
                "--landowner-permission",
                "no",
            )
            self.assertEqual(code, 0, data)
            self.assertFalse(data["clear"])
            self.assertTrue(data["warnings"])
            _confirm(root, "deploy")
            code, data = _ws_raw(root, "drone-repeater", "simulate")
            self.assertEqual(code, 1, data)
            self.assertTrue(data["refused"])
            self.assertIn("drop zone", data["error"])
            code, data = _ws(
                root,
                "drone-repeater",
                "drop-zone",
                "--canopy-height-m",
                "12",
                "--clear-radius-m",
                "15",
                "--people-below",
                "no",
                "--animals-below",
                "no",
                "--power-lines",
                "no",
                "--roads",
                "no",
                "--water",
                "no",
                "--landowner-permission",
                "yes",
            )
            self.assertEqual(code, 0, data)
            self.assertTrue(data["clear"])
            code, data = _ws(root, "drone-repeater", "simulate")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outcome"], "deployed")
            self.assertTrue(data["run"]["drop_zone_id"].startswith("dz-"))

    def test_limits_is_read_only_and_uses_no_confirmation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            plan = _seed_plan(root)
            state = _state_path(root)
            before = state.read_bytes()
            code, data = _ws_raw(root, "drone-repeater", "limits")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["read_only"])
            self.assertFalse(data["writes_state"])
            self.assertFalse(data["confirmation_required"])
            self.assertFalse(data["confirmation_used"])
            self.assertFalse(data["runs_written"])
            self.assertLessEqual(data["highest_wind_mps"], plan["wind_limit_mps"])
            self.assertIsNotNone(data["lowest_battery_pct"])
            self.assertGreater(data["lowest_battery_pct"], plan["low_battery_pct"])
            self.assertGreater(data["longest_hover_s"], 0)
            self.assertEqual(state.read_bytes(), before)
            raw = json.loads(state.read_text(encoding="utf-8"))
            self.assertEqual(raw["runs"], [])

    def test_site_survey_hashes_photos_and_plan_warns_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = Path(td) / "tree.jpg"
            original = b"\xff\xd8fake-survey-photo"
            source.write_bytes(original)
            code, data = _ws_raw(root, "drone-repeater", "site-survey", "North ridge")
            self.assertEqual(code, 2, data)
            code, data = _ws(
                root,
                "drone-repeater",
                "site-survey",
                "North ridge",
                "--structure-health",
                "good",
                "--access",
                "gate track",
                "--owner-permission",
                "yes",
                "--hazards",
                "none near drop",
                "--photo",
                str(source),
            )
            self.assertEqual(code, 0, data)
            survey = data["survey"]
            self.assertEqual(len(survey["photos"]), 1)
            photo = survey["photos"][0]
            import hashlib

            self.assertEqual(photo["sha256"], hashlib.sha256(original).hexdigest())
            copied = root / photo["path"]
            self.assertTrue(copied.is_file())
            self.assertEqual(copied.read_bytes(), original)
            self.assertEqual(source.read_bytes(), original)
            code, data = _ws(root, "drone-repeater", "plan-set", "North ridge")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["plan"]["survey_id"], survey["id"])
            self.assertFalse(any("site survey" in row for row in data["warnings"]))

            root2 = Path(td) / "nosurvey"
            code, data = _ws(root2, "drone-repeater", "plan-set", "No survey ridge")
            self.assertEqual(code, 0, data)
            self.assertTrue(any("site survey" in row for row in data["warnings"]))

    def test_rough_mesh_range_estimate_is_labelled_and_read_only(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, data = _ws_raw(
                root,
                "drone-repeater",
                "range",
                "--mount-height-m",
                "20",
                "--antenna-height-m",
                "1",
                "--radio-preset",
                "long-slow",
                "--terrain-penalty-pct",
                "30",
            )
            self.assertEqual(code, 0, data)
            self.assertTrue(data["rough_estimate"])
            self.assertFalse(data["coverage_promise"])
            self.assertTrue(data["read_only"])
            self.assertIn("rough estimate only", data["estimate_label"])
            self.assertIn("not a coverage promise", data["warning"])
            self.assertGreater(data["range_m"], 0)
            self.assertEqual(data["antenna_agl_m"], 21.0)
            self.assertFalse(_state_path(root).exists())
            code, hilly = _ws(
                root,
                "drone-repeater",
                "range",
                "--mount-height-m",
                "20",
                "--radio-preset",
                "long-slow",
                "--terrain-penalty-pct",
                "70",
            )
            self.assertEqual(code, 0, hilly)
            self.assertLess(hilly["range_m"], data["range_m"])

    def test_privacy_redaction_and_confirmed_archive_or_clear(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_deploy(root)
            state = _state_path(root)
            raw = json.loads(state.read_text(encoding="utf-8"))
            raw["runs"][0]["created_at"] = "2020-01-01T00:00:00Z"
            state.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
            before = state.read_bytes()
            code, data = _ws(root, "drone-repeater", "privacy", "--older-than-days", "30")
            self.assertEqual(code, 0, data)
            self.assertFalse(data["encrypted"])
            self.assertTrue(data["read_only"])
            self.assertEqual(data["retention"]["old_run_count"], 1)
            self.assertTrue(data["warnings"])
            self.assertEqual(state.read_bytes(), before)
            self.assertNotIn("North ridge", json.dumps(data["runs_summary"]))
            code, data = _ws(root, "drone-repeater", "runs")
            self.assertNotIn("North ridge", json.dumps(data["runs"]))
            self.assertTrue(data["runs"][0]["site_label_redacted"])
            code, data = _ws(
                root, "drone-repeater", "archive", "--mode", "archive", "--older-than-days", "30"
            )
            self.assertEqual(code, 1, data)
            self.assertIn("must confirm", data["error"])
            self.assertEqual(state.read_bytes(), before)
            code, data = _ws(
                root,
                "drone-repeater",
                "archive",
                "--mode",
                "archive",
                "--older-than-days",
                "30",
                "--confirmed",
                "yes",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["archived_count"], 1)
            self.assertEqual(data["remaining_run_count"], 0)
            archive = root / ".offgrid" / "field" / field_dronerepeater.ARCHIVE_FILENAME
            self.assertTrue(archive.is_file())
            self.assertNotIn("North ridge", archive.read_text(encoding="utf-8"))
            raw = json.loads(state.read_text(encoding="utf-8"))
            self.assertEqual(raw["runs"], [])
            _seed_plan(root, "--distance-m", "250")
            code, data = _ws(root, "drone-repeater", "simulate")
            self.assertEqual(code, 0, data)
            raw = json.loads(state.read_text(encoding="utf-8"))
            raw["runs"][0]["created_at"] = "2020-01-01T00:00:00Z"
            state.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
            code, data = _ws(
                root,
                "drone-repeater",
                "archive",
                "--mode",
                "clear",
                "--older-than-days",
                "30",
                "--confirmed",
                "yes",
            )
            self.assertEqual(code, 0, data)
            self.assertEqual(data["cleared_count"], 1)
            self.assertEqual(data["remaining_run_count"], 0)

    def test_privacy_warns_for_readable_state_file_and_quiet_for_private(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root)
            with mock.patch.object(field_dronerepeater, "mode_of", return_value=0o644):
                code, data = _ws(root, "drone-repeater", "privacy")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["readable_by_other_local_accounts"])
            self.assertTrue(
                any("readable by other local accounts" in row for row in data["warnings"])
            )
            with mock.patch.object(field_dronerepeater, "mode_of", return_value=0o600):
                code, data = _ws(root, "drone-repeater", "privacy")
            self.assertEqual(code, 0, data)
            self.assertFalse(data["readable_by_other_local_accounts"])
            self.assertFalse(
                any("readable by other local accounts" in row for row in data["warnings"])
            )

    def test_cold_weather_battery_penalty_is_labelled_and_reduces_battery(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_plan(root)
            code, normal = _ws(root, "drone-repeater", "simulate")
            self.assertEqual(code, 0, normal)
            _confirm(root, "deploy")
            code, cold = _ws(
                root,
                "drone-repeater",
                "simulate",
                "--air-temp-c",
                "-10",
            )
            self.assertEqual(code, 0, cold)
            run = cold["run"]
            self.assertTrue(run["cold_weather"]["applied"])
            self.assertEqual(run["cold_weather"]["battery_penalty_pct"], 10.0)
            self.assertTrue(any("conservative" in row for row in cold["warnings"]))
            self.assertLess(run["battery_end_pct"], normal["run"]["battery_end_pct"])
            code, data = _ws(
                root,
                "drone-repeater",
                "weather",
                "--wind-mps",
                "3",
                "--air-temp-c",
                "-5",
            )
            self.assertEqual(code, 0, data)
            _confirm(root, "deploy")
            code, data = _ws(root, "drone-repeater", "simulate")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["run"]["cold_weather"]["applied"])
            self.assertEqual(data["run"]["cold_weather"]["air_temp_c"], -5.0)


if __name__ == "__main__":
    unittest.main()
