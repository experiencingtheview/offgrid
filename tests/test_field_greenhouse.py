"""Tests for Greenhouse Autopilot Lite (offgrid.field_greenhouse).

All readings use manual values or the built-in device simulator.  No real
greenhouse hardware, vent, fan, valve or heater is tested or claimed.
"""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any, List
from urllib.parse import urlparse

from offgrid import field_greenhouse, field_log
from offgrid.field_greenhouse import Greenhouse, GreenhouseError
from offgrid.field_sources import OFFICIAL_HOSTS


def _write_devices(
    root: Path,
    *,
    temp: Any = 22.0,
    moisture: Any = 40.0,
    include: tuple = ("temp", "moisture"),
    policy: str = "auto",
) -> None:
    directory = root / ".offgrid"
    directory.mkdir(parents=True, exist_ok=True)
    values = {}
    points = {}
    if "temp" in include:
        values["temp"] = temp
        points["temp"] = {"kind": "sensor", "unit": "C"}
    if "moisture" in include:
        values["moisture"] = moisture
        points["moisture"] = {"kind": "sensor", "unit": "%"}
    payload = {
        "policy": policy,
        "devices": [
            {
                "name": "greenhouse",
                "adapter": "simulator",
                "values": values,
                "points": points,
            }
        ],
    }
    (directory / "devices.json").write_text(json.dumps(payload), encoding="utf-8")


def _manager(root: Path) -> Any:
    from types import SimpleNamespace

    from offgrid.devices import DeviceManager

    return DeviceManager(
        root,
        SimpleNamespace(
            devices_file=".offgrid/devices.json",
            device_policy="",
            device_timeout=2,
            allow_dangerous_devices=False,
            devices_audit=".offgrid/devices-audit.jsonl",
        ),
    )


def _assert_safety(test: unittest.TestCase, item: dict) -> None:
    for field in ("why", "recognize", "safe_procedure", "stop_and_get_help"):
        test.assertTrue(str(item.get(field) or "").strip(), f"missing {field}: {item}")
    sources = item.get("sources") or []
    test.assertTrue(sources, f"missing sources: {item}")
    for source in sources:
        for field in ("publisher", "title", "url", "supports"):
            test.assertTrue(str(source.get(field) or "").strip(), source)
        host = urlparse(source["url"]).hostname or ""
        test.assertTrue(
            any(host == allowed or host.endswith("." + allowed) for allowed in OFFICIAL_HOSTS),
            f"not an official host: {host}",
        )


class GreenhouseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        _write_devices(self.root)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _setup(self, **kwargs):
        params = dict(
            zone="north bed",
            device="greenhouse",
            temperature_point="temp",
            moisture_point="moisture",
            vent_open_c=28.0,
            fan_on_c=30.0,
            water_below_pct=35.0,
        )
        params.update(kwargs)
        return Greenhouse(self.root).setup_zone(params.pop("zone"), **params)

    # -- setup and defaults -------------------------------------------------
    def test_setup_validation_and_defaults(self) -> None:
        gh = Greenhouse(self.root)
        with self.assertRaises(GreenhouseError):
            gh.setup_zone("north", temperature_point="temp", device="")
        with self.assertRaises(GreenhouseError):
            gh.setup_zone(
                "north",
                frost_warning_c=2.0,
                frost_critical_c=5.0,
            )
        with self.assertRaises(GreenhouseError):
            gh.setup_zone("..", device="greenhouse")
        entry = gh.setup_zone("north", device="", frost_warning_c=5.0, frost_critical_c=2.0)
        self.assertEqual(entry["zone"], "north")
        # No automatic thresholds are shipped: they stay unset until given.
        self.assertIsNone(entry["vent_open_c"])
        self.assertIsNone(entry["fan_on_c"])
        self.assertIsNone(entry["water_below_pct"])
        self.assertEqual(entry["frost_warning_c"], 5.0)
        self.assertEqual(entry["frost_critical_c"], 2.0)
        status = gh.status()
        self.assertFalse(status["autopilot"])
        self.assertFalse(status["override"])
        self.assertIn("no automatic", status["threshold_note"].lower())
        self.assertEqual(status["zones"]["north"]["vent_open_c"], None)
        # Manual-only zone does not need a device.
        self.assertIn("manual entries", status["hardware_note"])

    # -- no readings --------------------------------------------------------
    def test_no_readings_is_unknown_not_all_clear(self) -> None:
        self._setup()
        result = Greenhouse(self.root).evaluate("north-bed")
        self.assertEqual(result["alert_level"], "notice")
        self.assertFalse(result["all_clear"])
        self.assertFalse(result["readings_known"])
        titles = [alert["title"] for alert in result["alerts"]]
        self.assertIn("No readings are saved for this zone yet", titles)
        for alert in result["alerts"]:
            self.assertIn(alert["level"], ("notice",))
            _assert_safety(self, alert)
        actions = {action["id"]: action for action in result["actions"]}
        self.assertEqual(set(actions), {"vent_open", "fan_on", "water_on"})
        for action in actions.values():
            self.assertFalse(action["wanted"])
            self.assertFalse(action["allowed"])
            self.assertTrue(action["reason"])

    def test_unset_thresholds_block_actions_with_reason(self) -> None:
        gh = Greenhouse(self.root)
        gh.setup_zone("north", device="greenhouse", temperature_point="temp", moisture_point="moisture")
        gh.set_reading("north", temp_c=35.0, moisture_pct=10.0)
        gh.set_autopilot(True)
        seen: List[Any] = []
        gh.actuator = lambda *args: seen.append(args)
        result = gh.evaluate("north")
        actions = {action["id"]: action for action in result["actions"]}
        for action in actions.values():
            self.assertFalse(action["wanted"])
            self.assertFalse(action["allowed"])
            self.assertIn("No ", action["reason"])
            self.assertIn("threshold is set", action["reason"])
        self.assertEqual(seen, [])
        self.assertEqual(result["alert_level"], "none")

    # -- threshold decisions and autopilot ---------------------------------
    def test_thresholds_drive_actions_and_autopilot_is_off_by_default(self) -> None:
        self._setup()
        gh = Greenhouse(self.root)
        gh.set_reading("north-bed", temp_c=29.0, moisture_pct=30.0)
        calls: List[Any] = []

        def actuator(zone: str, action_id: str, value: bool) -> str:
            calls.append((zone, action_id, value))
            return "moved"

        gh.actuator = actuator
        result = gh.evaluate("north-bed")
        actions = {action["id"]: action for action in result["actions"]}
        self.assertTrue(actions["vent_open"]["wanted"])
        self.assertFalse(actions["vent_open"]["allowed"])
        self.assertIn("Autopilot is off", actions["vent_open"]["reason"])
        self.assertFalse(actions["fan_on"]["wanted"])
        self.assertFalse(actions["fan_on"]["allowed"])
        self.assertTrue(actions["water_on"]["wanted"])
        self.assertFalse(actions["water_on"]["allowed"])
        self.assertIn("Autopilot is off", actions["water_on"]["reason"])
        _assert_safety(self, actions["vent_open"])
        _assert_safety(self, actions["water_on"])
        self.assertEqual(calls, [])

        gh.set_autopilot(True)
        allowed = gh.evaluate("north-bed")
        actions = {action["id"]: action for action in allowed["actions"]}
        self.assertTrue(actions["vent_open"]["allowed"])
        self.assertTrue(actions["vent_open"]["actuated"])
        self.assertEqual(actions["vent_open"]["actuator_message"], "moved")
        self.assertTrue(actions["water_on"]["allowed"])
        self.assertTrue(actions["water_on"]["actuated"])
        self.assertFalse(actions["fan_on"]["wanted"])
        self.assertEqual(
            calls,
            [("north-bed", "vent_open", True), ("north-bed", "water_on", True)],
        )
        titles = [entry["title"] for entry in field_log.recent(self.root, 20)]
        self.assertIn("Vent open for zone north-bed", titles)
        self.assertIn("Water on for zone north-bed", titles)

    def test_fan_turns_on_at_its_threshold(self) -> None:
        self._setup(fan_on_c=30.0)
        gh = Greenhouse(self.root)
        gh.set_reading("north-bed", temp_c=31.0, moisture_pct=60.0)
        gh.set_autopilot(True)
        result = gh.evaluate("north-bed")
        actions = {action["id"]: action for action in result["actions"]}
        self.assertTrue(actions["vent_open"]["wanted"])
        self.assertTrue(actions["fan_on"]["wanted"])
        self.assertTrue(actions["fan_on"]["allowed"])

    def test_manual_override_pauses_actions(self) -> None:
        self._setup()
        gh = Greenhouse(self.root)
        gh.set_reading("north-bed", temp_c=29.0, moisture_pct=30.0)
        gh.set_autopilot(True)
        gh.set_override(True)
        calls: List[Any] = []
        gh.actuator = lambda *args: calls.append(args)
        result = gh.evaluate("north-bed")
        actions = {action["id"]: action for action in result["actions"]}
        self.assertTrue(actions["vent_open"]["wanted"])
        self.assertFalse(actions["vent_open"]["allowed"])
        self.assertIn("override", actions["vent_open"]["reason"].lower())
        self.assertFalse(actions["water_on"]["allowed"])
        self.assertEqual(calls, [])
        gh.set_override(False)
        self.assertTrue(Greenhouse(self.root).status()["autopilot"])

    def test_actuator_failure_is_reported_and_logged(self) -> None:
        self._setup()
        gh = Greenhouse(self.root)
        gh.set_reading("north-bed", temp_c=29.0, moisture_pct=60.0)
        gh.set_autopilot(True)

        def broken(*_args: Any) -> Any:
            raise RuntimeError("vent motor stuck")

        gh.actuator = broken
        result = gh.evaluate("north-bed")
        vent = {action["id"]: action for action in result["actions"]}["vent_open"]
        self.assertTrue(vent["wanted"])
        self.assertFalse(vent["allowed"])
        self.assertFalse(vent["actuated"])
        self.assertIn("vent motor stuck", vent["reason"])
        self.assertIn("by hand", vent["reason"])
        titles = [entry["title"] for entry in field_log.recent(self.root, 20)]
        self.assertIn("Automatic vent open failed in zone north-bed", titles)

    # -- frost alarm --------------------------------------------------------
    def test_frost_warning_and_danger_block_water_and_vent(self) -> None:
        self._setup()
        gh = Greenhouse(self.root)
        gh.set_autopilot(True)
        calls: List[Any] = []
        gh.actuator = lambda *args: calls.append(args)
        gh.set_reading("north-bed", temp_c=4.0, moisture_pct=20.0)
        warning = gh.evaluate("north-bed")
        self.assertEqual(warning["alert_level"], "warning")
        self.assertEqual([a["id"] for a in warning["alerts"]], ["frost-warning"])
        _assert_safety(self, warning["alerts"][0])
        actions = {action["id"]: action for action in warning["actions"]}
        self.assertTrue(actions["water_on"]["wanted"])
        self.assertFalse(actions["water_on"]["allowed"])
        self.assertIn("frost alarm", actions["water_on"]["reason"].lower())
        self.assertFalse(actions["vent_open"]["wanted"])
        self.assertEqual(calls, [])
        gh.set_reading("north-bed", temp_c=1.0, moisture_pct=20.0)
        critical = gh.evaluate("north-bed")
        self.assertEqual(critical["alert_level"], "critical")
        self.assertEqual([a["id"] for a in critical["alerts"]], ["frost-danger"])
        _assert_safety(self, critical["alerts"][0])
        source_ids = {s["id"] for s in critical["alerts"][0]["sources"]}
        self.assertIn("nws-cold", source_ids)
        self.assertIn("uf-ifas-greenhouse-heating", source_ids)
        self.assertEqual(calls, [])
        titles = [entry["title"] for entry in field_log.recent(self.root, 20)]
        self.assertIn("Frost warning", titles)
        self.assertIn("Frost danger", titles)
        # Readings recover: level returns to none and recovery is logged.
        gh.set_reading("north-bed", temp_c=20.0, moisture_pct=50.0)
        recovered = gh.evaluate("north-bed")
        self.assertEqual(recovered["alert_level"], "none")
        titles = [entry["title"] for entry in field_log.recent(self.root, 30)]
        self.assertIn("Greenhouse condition improved in zone north-bed", titles)

    def test_frost_thresholds_can_be_changed_but_must_be_ordered(self) -> None:
        self._setup(frost_warning_c=8.0, frost_critical_c=3.0)
        gh = Greenhouse(self.root)
        gh.set_reading("north-bed", temp_c=7.0, moisture_pct=50.0)
        self.assertEqual(gh.evaluate("north-bed")["alert_level"], "warning")
        gh.set_reading("north-bed", temp_c=3.0, moisture_pct=50.0)
        self.assertEqual(gh.evaluate("north-bed")["alert_level"], "critical")
        with self.assertRaises(GreenhouseError):
            gh.setup_zone("north-bed", frost_warning_c=3.0, frost_critical_c=3.0)

    # -- readings and simulator --------------------------------------------
    def test_reading_validation_and_unknown_sensor(self) -> None:
        self._setup()
        gh = Greenhouse(self.root)
        with self.assertRaises(GreenhouseError):
            gh.set_reading("north-bed")
        with self.assertRaises(GreenhouseError):
            gh.set_reading("north-bed", temp_c=200.0)
        with self.assertRaises(GreenhouseError):
            gh.set_reading("missing-zone", temp_c=20.0)
        data = gh.set_reading("north-bed", moisture_pct=25.0)
        self.assertIsNone(data["reading"]["temp_c"])
        self.assertEqual(data["reading"]["moisture_pct"], 25.0)
        result = gh.evaluate("north-bed")
        self.assertEqual(result["alert_level"], "notice")
        self.assertEqual([a["id"] for a in result["alerts"]], ["temperature-unknown"])
        _assert_safety(self, result["alerts"][0])

    def test_sample_from_simulator_and_missing_point(self) -> None:
        gh = Greenhouse(self.root)
        gh.setup_zone(
            "east",
            device="greenhouse",
            temperature_point="temp",
            moisture_point="moisture",
            vent_open_c=25.0,
        )
        data = gh.sample("east", manager=_manager(self.root))
        self.assertEqual(data["reading"]["temp_c"], 22.0)
        self.assertEqual(data["reading"]["moisture_pct"], 40.0)
        self.assertEqual(data["reading"]["source"], "device")
        self.assertEqual(data["unknown"], [])
        result = gh.evaluate("east")
        self.assertEqual(result["alert_level"], "none")
        self.assertTrue(result["all_clear"])
        # A zone whose moisture point does not exist is unknown, not all clear.
        gh.setup_zone("west", device="greenhouse", temperature_point="temp", moisture_point="ghost")
        west = gh.sample("west", manager=_manager(self.root))
        self.assertEqual(west["reading"]["temp_c"], 22.0)
        self.assertIsNone(west["reading"]["moisture_pct"])
        self.assertTrue(west["unknown"])
        west_result = gh.evaluate("west")
        self.assertEqual(west_result["alert_level"], "notice")
        self.assertFalse(west_result["all_clear"])
        self.assertEqual([a["id"] for a in west_result["alerts"]], ["moisture-unknown"])
        # Sampling a zone with no points is a plain error, not a pass.
        gh.setup_zone("manual")
        with self.assertRaises(GreenhouseError):
            gh.sample("manual", manager=_manager(self.root))

    # -- crop calendar ------------------------------------------------------
    def test_crop_calendar_uses_only_user_days(self) -> None:
        gh = Greenhouse(self.root)
        with self.assertRaises(GreenhouseError):
            gh.add_crop("Tomato", "2027-13-40")
        with self.assertRaises(GreenhouseError):
            gh.add_crop("Tomato", "2027-03-15", days_to_harvest=0)
        with self.assertRaises(GreenhouseError):
            gh.add_crop("", "2027-03-15")
        first = gh.add_crop("Tomato", "2027-03-15", days_to_harvest=75, notes="from seed packet")
        second = gh.add_crop("Lettuce", "2027-04-01", notes="no days entered")
        with self.assertRaises(GreenhouseError):
            gh.add_crop("Tomato", "2027-03-15")
        self.assertEqual(first["days_to_harvest"], 75)
        self.assertIsNone(second["days_to_harvest"])
        rows = gh.calendar(today="2027-03-01")
        self.assertEqual([row["name"] for row in rows], ["Tomato", "Lettuce"])
        self.assertEqual(rows[0]["status"], "upcoming")
        self.assertEqual(rows[0]["harvest_estimate"], "2027-05-29")
        self.assertEqual(rows[0]["harvest_date_from"], "your days-to-harvest value")
        self.assertEqual(rows[1]["harvest_estimate"], "")
        self.assertEqual(rows[1]["harvest_date_from"], "not set")
        # No invented harvest date for the crop with no entered days.
        self.assertIsNone(rows[1]["days_until_harvest"])
        growing = gh.calendar(today="2027-04-10")
        self.assertEqual(growing[0]["status"], "growing")
        due = gh.calendar(today="2027-06-01")
        self.assertEqual(due[0]["status"], "harvest_due")
        done = gh.done_crop("Tomato")
        self.assertEqual(len(done), 1)
        self.assertEqual([row["name"] for row in gh.calendar(today="2027-04-10")], ["Lettuce"])
        with self.assertRaises(GreenhouseError):
            gh.done_crop("Tomato")

    def test_persisted_state_reloads(self) -> None:
        self._setup()
        gh = Greenhouse(self.root)
        gh.set_reading("north-bed", temp_c=29.0, moisture_pct=30.0)
        gh.set_autopilot(True)
        gh.add_crop("Basil", "2027-05-01")
        fresh = Greenhouse(self.root)
        status = fresh.status()
        self.assertTrue(status["autopilot"])
        self.assertEqual(status["zones"]["north-bed"]["reading"]["temp_c"], 29.0)
        self.assertEqual(status["crops_active"], 1)

    # -- safety notes and sources ------------------------------------------
    def test_safety_notes_and_sources_are_complete(self) -> None:
        heater = field_greenhouse.heater_safety_note()
        _assert_safety(self, heater)
        self.assertIn("carbon monoxide", heater["why"].lower())
        self.assertIn("never use an unvented", heater["title"].lower())
        pesticide = field_greenhouse.pesticide_safety_note()
        _assert_safety(self, pesticide)
        self.assertIn("label", pesticide["safe_procedure"].lower())
        for item in Greenhouse(self.root).sources():
            host = urlparse(item["url"]).hostname or ""
            self.assertTrue(
                any(host == allowed or host.endswith("." + allowed) for allowed in OFFICIAL_HOSTS)
            )
        result = Greenhouse(self.root).status()
        self.assertTrue(result["sources"])
        self.assertIn("heater_safety", result)

    def test_module_keeps_speech_and_network_out(self) -> None:
        source = (Path(__file__).resolve().parents[1] / "offgrid" / "field_greenhouse.py").read_text(
            encoding="utf-8"
        )
        for needle in ("import socket", "import urllib", "import requests", "http.client", "urllib.request"):
            self.assertNotIn(needle, source)


class GreenhouseCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        _write_devices(self.root)
        self.parser = argparse.ArgumentParser(prog="offgrid greenhouse")
        field_greenhouse.add_arguments(self.parser)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _run(self, argv: List[str]):
        args = self.parser.parse_args(argv + ["--workspace", str(self.root)])
        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = field_greenhouse.handle_cli(args)
        return code, out.getvalue(), err.getvalue()

    def test_cli_setup_reading_evaluate_and_json(self) -> None:
        code, out, _ = self._run(
            [
                "setup",
                "--zone",
                "north bed",
                "--device",
                "greenhouse",
                "--temperature-point",
                "temp",
                "--moisture-point",
                "moisture",
                "--vent-open-c",
                "28",
                "--water-below-pct",
                "35",
                "--json",
            ]
        )
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertEqual(data["zone"], "north-bed")
        self.assertEqual(data["vent_open_c"], 28.0)
        # evaluate with no reading is a notice, never a pass.
        code, out, _ = self._run(["evaluate", "--zone", "north-bed", "--json"])
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertFalse(data["all_clear"])
        self.assertEqual(data["alert_level"], "notice")
        code, out, _ = self._run(
            ["reading", "--zone", "north-bed", "--temp-c", "29", "--moisture-pct", "30", "--json"]
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._run(["evaluate", "--zone", "north-bed"])
        self.assertEqual(code, 0, out)
        self.assertIn("Autopilot is off", out)
        self.assertIn("Why:", out)
        self.assertIn("Stop and get help:", out)
        code, out, _ = self._run(["autopilot", "on", "--json"])
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["autopilot"])
        code, out, _ = self._run(["sample", "--zone", "north-bed", "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["reading"]["temp_c"], 22.0)

    def test_cli_frost_returns_one_and_prints_safe_path(self) -> None:
        self._run(["setup", "--zone", "north", "--water-below-pct", "40"])
        self._run(["reading", "--zone", "north", "--temp-c", "1", "--moisture-pct", "20"])
        code, out, _ = self._run(["evaluate", "--zone", "north"])
        self.assertEqual(code, 1, out)
        self.assertIn("FROST DANGER", out.upper())
        self.assertIn("Why:", out)
        self.assertIn("How to recognize it:", out)
        self.assertIn("Safe procedure:", out)
        self.assertIn("Stop and get help:", out)
        self.assertIn("nws", out.lower())

    def test_cli_crops_status_sources_and_errors(self) -> None:
        code, out, _ = self._run(
            [
                "crop-add",
                "Tomato",
                "--sow-date",
                "2027-03-15",
                "--days-to-harvest",
                "75",
                "--note",
                "seed packet",
                "--json",
            ]
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["days_to_harvest"], 75)
        code, out, _ = self._run(["crop-list", "--json"])
        self.assertEqual(code, 0, out)
        rows = json.loads(out)["crops"]
        self.assertEqual(rows[0]["harvest_estimate"], "2027-05-29")
        code, out, _ = self._run(["crop-done", "Tomato"])
        self.assertEqual(code, 0, out)
        code, out, _ = self._run(["status"])
        self.assertEqual(code, 0, out)
        self.assertIn("Autopilot", out)
        code, out, _ = self._run(["sources", "--json"])
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["sources"])
        code, out, _ = self._run(["setup", "--zone", "x", "--frost-warning-c", "1", "--frost-critical-c", "2"])
        self.assertEqual(code, 2, out)
        self.assertIn("Greenhouse could not finish", out)
        code, out, _ = self._run(["setup", "--zone", ""])
        self.assertEqual(code, 2, out)


if __name__ == "__main__":
    unittest.main()
