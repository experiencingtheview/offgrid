"""Tests for the generator and fuel tracker (offgrid.field_power)."""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from offgrid import field_log
from offgrid.field_power import (
    PowerError,
    PowerTracker,
    evaluate_autostart,
    fuel_trend,
    handle_cli,
    maintenance_status,
)


class PowerBase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.tracker = PowerTracker(self.root)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _configure_safe(self, ident: str) -> None:
        self.tracker.configure(
            ident,
            autostart_enabled=True,
            co_location="outdoors",
            distance_ft=20,
            fault="",
        )
        self.tracker.record_fuel(ident, 60)

    def _log(self) -> list:
        return field_log.recent(self.root, 200)


class AddAndDefaultsTests(PowerBase):
    def test_new_generator_has_autostart_off_and_unknown_location(self) -> None:
        item = self.tracker.add("Camp Gen", make="Honda", model="EU2200i")
        self.assertFalse(item["autostart_enabled"])
        self.assertEqual(item["co_location"], "unknown")
        self.assertIsNone(item["distance_ft"])
        self.assertEqual(item["runtime_hours"], 0)
        self.assertEqual(item["fuel_percent"], None)
        self.assertIn("Not enough fuel readings", item["fuel_trend"]["message"])
        state = json.loads(
            (self.root / ".offgrid/field/generator.json").read_text(encoding="utf-8")
        )
        self.assertEqual(state["generators"][0]["autostart_enabled"], False)

    def test_duplicate_names_get_unique_ids(self) -> None:
        first = self.tracker.add("Backup")
        second = self.tracker.add("Backup")
        self.assertEqual(first["id"], "backup")
        self.assertEqual(second["id"], "backup-2")
        self.assertEqual(len(self.tracker.list()), 2)

    def test_bad_input_is_refused(self) -> None:
        with self.assertRaises(PowerError):
            self.tracker.add("")
        with self.assertRaises(PowerError):
            self.tracker.add("Gen", service_interval_hours=0)
        with self.assertRaises(PowerError):
            self.tracker.status("missing")
        item = self.tracker.add("Gen")
        with self.assertRaises(PowerError):
            self.tracker.configure(item["id"], co_location="roof")
        with self.assertRaises(PowerError):
            self.tracker.configure(item["id"])
        with self.assertRaises(PowerError):
            self.tracker.log_run(item["id"], 0)
        with self.assertRaises(PowerError):
            self.tracker.record_fuel(item["id"], 101)


class RuntimeAndFuelTests(PowerBase):
    def test_log_run_hours_accumulate_and_are_logged(self) -> None:
        item = self.tracker.add("Gen")
        after = self.tracker.log_run(item["id"], 2.5, note="evening run")
        self.assertEqual(after["runtime_hours"], 2.5)
        after = self.tracker.log_run(item["id"], "1.25")
        self.assertEqual(after["runtime_hours"], 3.75)
        entries = [e for e in self._log() if e["source"] == "power"]
        self.assertTrue(any("2.5" in e["detail"] for e in entries))

    def test_fuel_trend_uses_recorded_readings(self) -> None:
        item = self.tracker.add("Gen")
        self.tracker.record_fuel(item["id"], 90)
        self.tracker.log_run(item["id"], 4)
        after = self.tracker.record_fuel(item["id"], 70)
        trend = after["fuel_trend"]
        self.assertTrue(trend["available"])
        self.assertAlmostEqual(trend["percent_per_hour"], 5.0, places=3)
        # 70% - 25% reserve = 45% left; at 5%/h that is 9 hours.
        self.assertAlmostEqual(trend["hours_to_reserve"], 9.0, places=2)
        self.assertIn("5.00%", trend["message"])

    def test_trend_without_enough_readings_is_honest(self) -> None:
        item = self.tracker.add("Gen")
        snapshot = self.tracker.record_fuel(item["id"], 80)
        self.assertFalse(snapshot["fuel_trend"]["available"])
        self.assertIsNone(snapshot["fuel_trend"]["percent_per_hour"])
        self.assertIsNone(snapshot["fuel_trend"]["hours_to_reserve"])
        self.assertIn("Not enough fuel readings", snapshot["fuel_trend"]["message"])
        # Two readings at the same runtime hours are not a trend either.
        snapshot = self.tracker.record_fuel(item["id"], 75)
        self.assertFalse(snapshot["fuel_trend"]["available"])
        self.assertIsNone(snapshot["fuel_trend"]["percent_per_hour"])

    def test_refuel_starts_a_new_trend_span(self) -> None:
        item = self.tracker.add("Gen")
        self.tracker.record_fuel(item["id"], 80)
        self.tracker.log_run(item["id"], 4)
        self.tracker.record_fuel(item["id"], 60)  # 5%/h on the old tank
        self.tracker.record_fuel(item["id"], 100)  # refuel
        self.tracker.log_run(item["id"], 2)
        after = self.tracker.record_fuel(item["id"], 96)
        self.assertTrue(after["fuel_trend"]["available"])
        self.assertAlmostEqual(after["fuel_trend"]["percent_per_hour"], 2.0, places=3)

    def test_trend_helper_handles_bad_rows_and_no_drop(self) -> None:
        self.assertFalse(fuel_trend([])["available"])
        self.assertFalse(fuel_trend("nonsense")["available"])
        flat = fuel_trend(
            [
                {"hours": 1, "percent": 80},
                {"hours": 3, "percent": 80},
            ]
        )
        self.assertTrue(flat["available"])
        self.assertEqual(flat["percent_per_hour"], 0.0)
        self.assertIsNone(flat["hours_to_reserve"])


class MaintenanceTests(PowerBase):
    def test_due_soon_and_overdue_reminders(self) -> None:
        ok = maintenance_status(10, 0, 100)
        self.assertEqual(ok["status"], "ok")
        due = maintenance_status(90, 0, 100)
        self.assertEqual(due["status"], "due-soon")
        overdue = maintenance_status(100, 0, 100)
        self.assertEqual(overdue["status"], "overdue")
        self.assertIn("overdue", overdue["message"].lower())

        item = self.tracker.add("Gen", service_interval_hours=10)
        after = self.tracker.log_run(item["id"], 9.5)
        self.assertEqual(after["maintenance"]["status"], "due-soon")
        self.assertEqual(len(after["reminders"]), 1)
        after = self.tracker.log_run(item["id"], 1)
        self.assertEqual(after["maintenance"]["status"], "overdue")
        alerts = [e for e in self._log() if e["category"] == "alert"]
        self.assertTrue(any("Maintenance reminder" in e["title"] for e in alerts))

    def test_service_resets_reminder(self) -> None:
        item = self.tracker.add("Gen", service_interval_hours=10)
        self.tracker.log_run(item["id"], 12)
        serviced = self.tracker.mark_service(item["id"], note="oil and filter")
        self.assertEqual(serviced["maintenance"]["status"], "ok")
        self.assertEqual(serviced["maintenance"]["used_hours"], 0.0)
        self.assertEqual(serviced["reminders"], [])
        self.assertEqual(serviced["runtime_hours"], 12.0)


class AutostartInterlockTests(PowerBase):
    def test_blocked_when_autostart_is_off_by_default(self) -> None:
        item = self.tracker.add("Gen")
        self.tracker.configure(item["id"], co_location="outdoors", distance_ft=25)
        self.tracker.record_fuel(item["id"], 80)
        called = []
        result = self.tracker.request_autostart(
            item["id"], reason="battery low", start=lambda: called.append(1)
        )
        self.assertFalse(result["allowed"])
        self.assertFalse(result["started"])
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(called, [])
        blocked = {c["id"] for c in result["checks"] if not c["ok"]}
        self.assertEqual(blocked, {"autostart_enabled"})
        self.assertTrue(
            any("Automatic start is off" in reason for reason in result["reasons"])
        )

    def test_blocked_for_each_indoor_or_unknown_location(self) -> None:
        item = self.tracker.add("Gen")
        self._configure_safe(item["id"])
        for location in ("garage", "indoors", "enclosed", "unknown"):
            with self.subTest(location=location):
                self.tracker.configure(item["id"], co_location=location)
                called = []
                result = self.tracker.request_autostart(
                    item["id"], reason="test", start=lambda: called.append(1)
                )
                self.assertFalse(result["allowed"], location)
                self.assertEqual(called, [], location)
                self.assertTrue(
                    any("carbon monoxide" in reason.lower() for reason in result["reasons"]),
                    result["reasons"],
                )
                blocked = {c["id"] for c in result["checks"] if not c["ok"]}
                self.assertIn("carbon_monoxide_location", blocked)

    def test_blocked_when_distance_missing_or_too_small(self) -> None:
        item = self.tracker.add("Gen")
        self._configure_safe(item["id"])
        self.tracker.configure(item["id"], distance_ft="unknown")
        result = self.tracker.request_autostart(item["id"], reason="test")
        self.assertFalse(result["allowed"])
        self.assertTrue(any("unknown" in reason.lower() for reason in result["reasons"]))
        self.tracker.configure(item["id"], distance_ft=19.9)
        result = self.tracker.request_autostart(item["id"], reason="test")
        self.assertFalse(result["allowed"])
        self.assertTrue(any("20 feet" in reason for reason in result["reasons"]))

    def test_blocked_when_fuel_unknown_or_below_reserve(self) -> None:
        item = self.tracker.add("Gen")
        self.tracker.configure(
            item["id"],
            autostart_enabled=True,
            co_location="outdoors",
            distance_ft=25,
        )
        result = self.tracker.request_autostart(item["id"], reason="test")
        self.assertFalse(result["allowed"])
        self.assertTrue(any("fuel level is unknown" in reason.lower() for reason in result["reasons"]))
        result = self.tracker.request_autostart(
            item["id"], reason="test", fuel_percent=24.9
        )
        self.assertFalse(result["allowed"])
        self.assertTrue(any("below the 25% reserve" in reason for reason in result["reasons"]))

    def test_blocked_by_fault_manual_stop_and_overdue_maintenance(self) -> None:
        item = self.tracker.add("Gen", service_interval_hours=10)
        self._configure_safe(item["id"])
        self.tracker.configure(item["id"], fault="oil pressure light")
        result = self.tracker.request_autostart(item["id"], reason="test")
        self.assertFalse(result["allowed"])
        self.assertTrue(any("fault" in reason.lower() for reason in result["reasons"]))
        self.tracker.configure(item["id"], fault="")
        self.assertTrue(self.tracker.request_autostart(item["id"], reason="test")["allowed"])

        self.tracker.manual_stop(item["id"], reason="maintenance by hand")
        result = self.tracker.request_autostart(item["id"], reason="test")
        self.assertFalse(result["allowed"])
        self.assertEqual(
            {c["id"] for c in result["checks"] if not c["ok"]}, {"manual_stop"}
        )
        self.tracker.clear_overrides(item["id"], reason="ready")
        self.assertTrue(self.tracker.request_autostart(item["id"], reason="test")["allowed"])

        self.tracker.log_run(item["id"], 11)
        result = self.tracker.request_autostart(item["id"], reason="test")
        self.assertFalse(result["allowed"])
        self.assertEqual(
            {c["id"] for c in result["checks"] if not c["ok"]}, {"maintenance"}
        )

    def test_allowed_when_all_interlocks_pass_and_calls_callback(self) -> None:
        item = self.tracker.add("Gen")
        self._configure_safe(item["id"])
        called = []
        result = self.tracker.request_autostart(
            item["id"], reason="battery reached 40%", start=lambda: called.append("start")
        )
        self.assertTrue(result["allowed"])
        self.assertTrue(result["started"])
        self.assertEqual(result["status"], "started")
        self.assertEqual(called, ["start"])
        self.assertEqual(
            result["message"],
            "All safety checks passed and the start control was called.",
        )
        entries = self._log()
        matches = [e for e in entries if "started automatically" in e["title"]]
        self.assertEqual(len(matches), 1)
        self.assertIn("battery reached 40%", matches[0]["detail"])
        self.assertEqual(matches[0]["category"], "action")

    def test_allowed_without_callback_says_nothing_started(self) -> None:
        item = self.tracker.add("Gen")
        self._configure_safe(item["id"])
        result = self.tracker.request_autostart(item["id"], reason="needed")
        self.assertTrue(result["allowed"])
        self.assertFalse(result["started"])
        self.assertEqual(result["status"], "ready")
        self.assertIn("nothing was started", result["message"])
        entry = self._log()[0]
        self.assertEqual(entry["category"], "decision")
        self.assertIn("nothing started", entry["title"].lower())

    def test_start_callback_failure_is_reported_and_logged(self) -> None:
        item = self.tracker.add("Gen")
        self._configure_safe(item["id"])

        def broken():
            raise RuntimeError("relay stuck")

        result = self.tracker.request_autostart(
            item["id"], reason="needed", start=broken
        )
        self.assertTrue(result["allowed"])
        self.assertFalse(result["started"])
        self.assertEqual(result["status"], "start-failed")
        self.assertIn("relay stuck", result["message"])
        self.assertEqual(self._log()[0]["category"], "alert")

    def test_every_decision_is_written_to_the_action_record(self) -> None:
        item = self.tracker.add("Gen")
        before = len(self._log())
        self.tracker.request_autostart(item["id"], reason="blocked once")
        self._configure_safe(item["id"])
        self.tracker.request_autostart(item["id"], reason="allowed once")
        after = self._log()
        self.assertGreaterEqual(len(after), before + 3)
        # configure logged the "turned on" decision, and each request logged one.
        titles = [e["title"] for e in after]
        self.assertTrue(any("turned on" in title for title in titles))
        self.assertTrue(any("blocked" in title for title in titles))
        self.assertTrue(any("allowed" in title for title in titles))
        for entry in after:
            self.assertEqual(entry["source"], "power")
            self.assertTrue(entry["review"]["status"] == "unreviewed")


class ManualOverrideTests(PowerBase):
    def test_manual_stop_logs_reason_and_blocks_autostart(self) -> None:
        item = self.tracker.add("Gen")
        self._configure_safe(item["id"])
        result = self.tracker.manual_stop(item["id"], reason="storm passed")
        self.assertTrue(result["recorded"])
        self.assertFalse(result["stopped"])
        self.assertTrue(result["manual_stop"])
        self.assertIn("nothing was switched off", result["message"])
        snapshot = self.tracker.status(item["id"])
        self.assertTrue(snapshot["manual_stop"])
        self.assertEqual(snapshot["manual_stop_reason"], "storm passed")
        entry = self._log()[0]
        self.assertEqual(entry["title"], "Manual stop: Gen")
        self.assertIn("storm passed", entry["detail"])
        check = self.tracker.request_autostart(item["id"], reason="auto")
        self.assertFalse(check["allowed"])

    def test_manual_stop_calls_stop_control_when_given(self) -> None:
        item = self.tracker.add("Gen")
        called = []
        result = self.tracker.manual_stop(
            item["id"], reason="stop now", stop=lambda: called.append(1)
        )
        self.assertTrue(result["stopped"])
        self.assertEqual(called, [1])

    def test_manual_start_logs_and_warns_but_never_claims_hardware(self) -> None:
        item = self.tracker.add("Gen")
        result = self.tracker.manual_start(item["id"], reason="power cut")
        self.assertTrue(result["recorded"])
        self.assertFalse(result["started"])
        self.assertIn("nothing was started", result["message"])
        self.assertTrue(result["warnings"])
        entry = self._log()[0]
        self.assertIn("power cut", entry["detail"])
        called = []
        result = self.tracker.manual_start(
            item["id"], reason="power cut", start=lambda: called.append(1)
        )
        self.assertTrue(result["started"])
        self.assertEqual(called, [1])

    def test_configure_manual_stop_on_and_off(self) -> None:
        item = self.tracker.add("Gen")
        snapshot = self.tracker.configure(item["id"], manual_stop=True)
        self.assertTrue(snapshot["manual_stop"])
        snapshot = self.tracker.configure(item["id"], manual_stop=False)
        self.assertFalse(snapshot["manual_stop"])


class CliTests(PowerBase):
    def _run(self, argv: list) -> tuple:
        parser = argparse.ArgumentParser(prog="power")
        from offgrid.field_power import add_arguments

        add_arguments(parser)
        args = parser.parse_args(argv + ["--workspace", str(self.root)])
        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = handle_cli(args)
        return code, out.getvalue(), err.getvalue()

    def test_cli_add_config_autostart_flow(self) -> None:
        code, out, _ = self._run(["add", "Cabin Gen", "--make", "Generac", "--json"])
        self.assertEqual(code, 0)
        added = json.loads(out)
        self.assertFalse(added["autostart_enabled"])
        code, out, _ = self._run(
            [
                "config",
                "cabin-gen",
                "--co-location",
                "outdoors",
                "--distance-ft",
                "30",
                "--fuel-percent",
                "70",
                "--autostart",
                "on",
            ]
        )
        self.assertEqual(code, 0)
        self.assertIn("Automatic start is on", out)
        code, out, _ = self._run(["autostart", "cabin-gen", "--reason", "battery low"])
        self.assertEqual(code, 0)
        self.assertIn("nothing was started", out)
        code, out, _ = self._run(["status", "cabin-gen", "--json"])
        self.assertEqual(code, 0)
        status = json.loads(out)
        self.assertEqual(status["fuel_percent"], 70)
        self.assertTrue(status["autostart_enabled"])

    def test_cli_blocked_autostart_exits_one(self) -> None:
        self._run(["add", "Indoor Gen"])
        code, out, _ = self._run(["autostart", "indoor-gen", "--reason", "test"])
        self.assertEqual(code, 1)
        self.assertIn("blocked", out.lower())
        self.assertIn("carbon monoxide", out.lower())

    def test_cli_log_and_service(self) -> None:
        self._run(["add", "Gen", "--service-interval-hours", "10"])
        code, out, _ = self._run(
            ["log", "gen", "--run-hours", "5", "--fuel-percent", "80"]
        )
        self.assertEqual(code, 0)
        self.assertIn("runtime hours: 5", out)
        code, out, _ = self._run(["log", "gen", "--run-hours", "5", "--fuel-percent", "75"])
        self.assertEqual(code, 0)
        self.assertIn("Service is overdue", out)
        code, out, _ = self._run(["service", "gen", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["maintenance"]["status"], "ok")
        code, out, err = self._run(["status", "missing"])
        self.assertEqual(code, 1)
        self.assertIn("no generator", err)

    def test_cli_manual_stop_and_clear_override(self) -> None:
        self._run(["add", "Gen"])
        code, out, _ = self._run(["manual-stop", "gen", "--reason", "wind"])
        self.assertEqual(code, 0)
        self.assertIn("automatic start is now blocked", out)
        code, out, _ = self._run(["clear-override", "gen", "--reason", "fixed"])
        self.assertEqual(code, 0)
        self.assertIn("Manual stop is cleared", out)


class EvaluateHelperTests(unittest.TestCase):
    def test_evaluate_reports_each_check(self) -> None:
        safe = {
            "autostart_enabled": True,
            "manual_stop": False,
            "fault": "",
            "co_location": "outdoors",
            "distance_ft": 20,
            "fuel_percent": 25,
            "runtime_hours": 0,
            "last_service_hours": 0,
            "service_interval_hours": 100,
        }
        result = evaluate_autostart(safe)
        self.assertTrue(result["allowed"])
        self.assertEqual(result["reasons"], [])
        ids = {item["id"] for item in result["checks"]}
        self.assertEqual(
            ids,
            {
                "autostart_enabled",
                "manual_stop",
                "fault",
                "carbon_monoxide_location",
                "carbon_monoxide_distance",
                "fuel",
                "maintenance",
            },
        )
        self.assertFalse(evaluate_autostart(dict(safe, fuel_percent=None))["allowed"])


if __name__ == "__main__":
    unittest.main()
