from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from scripts import termux_battery

DEFAULT_POLICY = ("1", "20", "30", "80", "45", "40", "60")


def policy():
    return termux_battery.BatteryPolicy.parse(*DEFAULT_POLICY)


def reading(
    percentage=50,
    temperature=32.0,
    status="DISCHARGING",
    plugged="UNPLUGGED",
    health="GOOD",
    temperature_invalid=False,
):
    return termux_battery.BatteryReading(
        percentage=percentage,
        status=status,
        plugged=plugged,
        temperature=temperature,
        health=health,
        temperature_invalid=temperature_invalid,
    )


def sample(
    *,
    raw='{"percentage": 50}',
    source="termux-battery-status",
    **kwargs,
):
    return termux_battery.BatterySample(
        source=source,
        raw=raw,
        reading=reading(**kwargs),
    )


_DEFAULT_SAMPLE = object()


class PolicyTests(unittest.TestCase):
    def test_defaults_parse_to_one_policy(self):
        parsed = policy()
        self.assertEqual(parsed.guard, 1)
        self.assertEqual(parsed.minimum, 20)
        self.assertEqual(parsed.resume, 30)
        self.assertEqual(parsed.maximum, 80)
        self.assertEqual(parsed.max_temp, 45.0)
        self.assertEqual(parsed.resume_temp, 40.0)
        self.assertEqual(parsed.interval, 60)
        self.assertTrue(parsed.enabled)

    def test_invalid_settings_report_one_specific_message(self):
        cases = [
            (("2", "20", "30", "80", "45", "40", "60"),
             "OFFGRID_HUB_BATTERY_GUARD must be 0 or 1."),
            (("+1", "20", "30", "80", "45", "40", "60"),
             "OFFGRID_HUB_BATTERY_GUARD must be 0 or 1."),
            (("1", "many", "30", "80", "45", "40", "60"),
             termux_battery.WHOLE_NUMBERS),
            (("1", "20", "30", "80", "45", "40", "60s"),
             termux_battery.WHOLE_NUMBERS),
            (("1", "0" * 10000, "30", "80", "45", "40", "60"),
             termux_battery.WHOLE_NUMBERS),
            (("1", "0", "30", "80", "45", "40", "60"),
             "OFFGRID_HUB_BATTERY_MIN must be between 1 and 99."),
            (("1", "20", "20", "80", "45", "40", "60"),
             "OFFGRID_HUB_BATTERY_RESUME must be greater than the minimum "
             "and at most 100."),
            (("1", "20", "30", "25", "45", "40", "60"),
             "OFFGRID_HUB_BATTERY_MAX must be 0 or between the resume "
             "level and 100."),
            (("1", "20", "30", "80", "45", "40", "0"),
             "OFFGRID_HUB_BATTERY_INTERVAL must be at least 1 second."),
            (("1", "20", "30", "80", "45C", "40", "60"),
             "OFFGRID_HUB_MAX_TEMP_C must be a number."),
            (("1", "20", "30", "80", "45", "40C", "60"),
             "OFFGRID_HUB_RESUME_TEMP_C must be a number."),
            (("1", "20", "30", "80", "45.5.5", "40", "60"),
             termux_battery.TEMPERATURE_RANGE),
            (("1", "20", "30", "80", "45", "45", "60"),
             termux_battery.TEMPERATURE_RANGE),
        ]
        for arguments, message in cases:
            with self.subTest(arguments=arguments):
                with self.assertRaises(termux_battery.PolicyError) as caught:
                    termux_battery.BatteryPolicy.parse(*arguments)
                self.assertEqual(str(caught.exception), message)

    def test_disabled_guard_skips_the_temperature_relation(self):
        parsed = termux_battery.BatteryPolicy.parse(
            "0", "20", "30", "80", "45.5.5", "40", "60"
        )
        self.assertFalse(parsed.enabled)
        self.assertIsNone(parsed.max_temp)

    def test_disabled_guard_still_rejects_bad_whole_numbers(self):
        with self.assertRaises(termux_battery.PolicyError):
            termux_battery.BatteryPolicy.parse(
                "0", "many", "30", "80", "45", "40", "60"
            )

    def test_zero_maximum_disables_the_charge_notice(self):
        parsed = termux_battery.BatteryPolicy.parse(
            "1", "20", "30", "0", "45", "40", "60"
        )
        self.assertEqual(parsed.maximum, 0)


class TermuxStatusParserTests(unittest.TestCase):
    def test_reads_valid_json_and_rounds_fields(self):
        parsed = termux_battery.parse_termux_status(
            json.dumps(
                {
                    "percentage": 15.6,
                    "status": "discharging",
                    "plugged": "unplugged",
                    "temperature": 31.04,
                    "health": "good",
                }
            )
        )
        self.assertEqual(
            parsed,
            termux_battery.BatteryReading(
                percentage=16,
                status="DISCHARGING",
                plugged="UNPLUGGED",
                temperature=31.0,
                health="GOOD",
            ),
        )

    def test_missing_colour_fields_become_unknown(self):
        parsed = termux_battery.parse_termux_status('{"percentage": 50}')
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.status, "UNKNOWN")
        self.assertEqual(parsed.plugged, "UNKNOWN")
        self.assertEqual(parsed.health, "UNKNOWN")
        self.assertIsNone(parsed.temperature)
        self.assertFalse(parsed.temperature_invalid)

    def test_rejects_invalid_json_shapes_and_percentages(self):
        for payload in (
            "",
            "not json",
            "[]",
            '{"percentage": 101}',
            '{"percentage": -1}',
            '{"percentage": "unknown"}',
            '{"percentage": null}',
            '{"percentage": 1' + "0" * 10000 + '}',
        ):
            with self.subTest(payload=payload):
                self.assertIsNone(termux_battery.parse_termux_status(payload))

    def test_marks_present_but_unusable_temperatures_without_losing_battery_data(
        self,
    ):
        for value in (
            float("nan"),
            float("inf"),
            float("-inf"),
            "bad",
            -1,
            101,
            None,
        ):
            with self.subTest(value=value):
                parsed = termux_battery.parse_termux_status(
                    json.dumps(
                        {
                            "percentage": 10,
                            "status": "DISCHARGING",
                            "plugged": "UNPLUGGED",
                            "temperature": value,
                            "health": "GOOD",
                        }
                    )
                )
                self.assertIsNotNone(parsed)
                self.assertEqual(parsed.percentage, 10)
                self.assertIsNone(parsed.temperature)
                self.assertTrue(parsed.temperature_invalid)


class TermuxCommandTests(unittest.TestCase):
    def test_reads_the_termux_api_command(self):
        payload = (
            '{"percentage": 42, "status": "DISCHARGING", '
            '"plugged": "UNPLUGGED", "temperature": 31.5, '
            '"health": "GOOD"}'
        )
        with patch.object(
            termux_battery.shutil,
            "which",
            return_value="/fake/termux-battery-status",
        ), patch.object(termux_battery.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess(
                ["termux-battery-status"], 0, payload, ""
            )
            parsed = termux_battery.from_termux()
        self.assertEqual(parsed.percentage, 42)
        self.assertEqual(parsed.temperature, 31.5)
        self.assertEqual(
            run.call_args.args[0], ["/fake/termux-battery-status"]
        )
        self.assertEqual(run.call_args.kwargs["timeout"], 5)

    def test_sample_keeps_the_raw_termux_api_json(self):
        payload = '{"percentage": 42, "status": "DISCHARGING"}'
        with patch.object(
            termux_battery.shutil,
            "which",
            return_value="/fake/termux-battery-status",
        ), patch.object(termux_battery.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess(
                ["termux-battery-status"], 0, payload + "\n", ""
            )
            sample = termux_battery.sample_termux()
        self.assertIsNotNone(sample)
        assert sample is not None
        self.assertEqual(sample.source, "termux-battery-status")
        self.assertEqual(sample.raw, payload)
        self.assertEqual(sample.reading.percentage, 42)

    def test_sysfs_is_only_used_when_termux_api_is_unavailable(self):
        preferred = sample(percentage=42)
        with patch.object(
            termux_battery, "sample_termux", return_value=preferred
        ), patch.object(termux_battery, "sample_sysfs") as sysfs:
            self.assertIs(termux_battery.read_battery(), preferred.reading)
        sysfs.assert_not_called()

        fallback = sample(percentage=55)
        with patch.object(
            termux_battery, "sample_termux", return_value=None
        ), patch.object(
            termux_battery, "sample_sysfs", return_value=fallback
        ):
            self.assertIs(termux_battery.read_battery(), fallback.reading)

    def test_missing_or_failing_termux_command_falls_back(self):
        with patch.object(termux_battery.shutil, "which", return_value=None):
            self.assertIsNone(termux_battery.from_termux())

        with patch.object(
            termux_battery.shutil, "which", return_value="/fake/tool"
        ), patch.object(termux_battery.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess(
                ["termux-battery-status"], 1, "", "failed"
            )
            self.assertIsNone(termux_battery.from_termux())

        with patch.object(
            termux_battery.shutil, "which", return_value="/fake/tool"
        ), patch.object(termux_battery.subprocess, "run") as run:
            run.side_effect = subprocess.TimeoutExpired("termux-battery-status", 5)
            self.assertIsNone(termux_battery.from_termux())

        with patch.object(
            termux_battery.shutil, "which", return_value="/fake/tool"
        ), patch.object(termux_battery.subprocess, "run") as run:
            run.side_effect = UnicodeDecodeError("utf-8", b"bad", 0, 1, "bad")
            self.assertIsNone(termux_battery.from_termux())


class SysfsBatteryTests(unittest.TestCase):
    def test_reads_capacity_and_normalizes_vendor_temperature_scales(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            battery = root / "battery"
            battery.mkdir()
            (battery / "type").write_text("Battery\n", encoding="utf-8")
            (battery / "present").write_text("1\n", encoding="utf-8")
            (battery / "capacity").write_text("45\n", encoding="utf-8")
            (battery / "status").write_text("Charging\n", encoding="utf-8")
            (battery / "health").write_text("Good\n", encoding="utf-8")
            for raw, expected in (
                ("120", 12.0),
                ("150", 15.0),
                ("190", 19.0),
                ("200", 20.0),
                ("320", 32.0),
                ("3200", 32.0),
                ("32000", 32.0),
            ):
                (battery / "temp").write_text(raw + "\n", encoding="utf-8")
                parsed = termux_battery.from_sysfs(root)
                self.assertIsNotNone(parsed)
                self.assertEqual(parsed.percentage, 45)
                self.assertEqual(parsed.status, "CHARGING")
                self.assertEqual(parsed.plugged, "PLUGGED")
                self.assertEqual(parsed.temperature, expected)
                self.assertEqual(parsed.health, "GOOD")

    def test_sample_reports_source_and_raw_sysfs_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            battery = root / "battery"
            battery.mkdir()
            (battery / "type").write_text("Battery\n", encoding="utf-8")
            (battery / "present").write_text("1\n", encoding="utf-8")
            (battery / "capacity").write_text("15\n", encoding="utf-8")
            (battery / "status").write_text("Discharging\n", encoding="utf-8")
            (battery / "health").write_text("Good\n", encoding="utf-8")
            (battery / "temp").write_text("320\n", encoding="utf-8")
            got = termux_battery.sample_sysfs(root)
        self.assertIsNotNone(got)
        assert got is not None
        self.assertEqual(got.source, str(battery))
        self.assertEqual(
            got.raw,
            "capacity=15 status=Discharging temp=320 health=Good",
        )
        self.assertEqual(got.reading.percentage, 15)
        self.assertEqual(got.reading.temperature, 32.0)

    def test_sample_marks_a_missing_temperature_file_in_raw_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            battery = root / "battery"
            battery.mkdir()
            (battery / "type").write_text("Battery\n", encoding="utf-8")
            (battery / "capacity").write_text("55\n", encoding="utf-8")
            got = termux_battery.sample_sysfs(root)
        self.assertIsNotNone(got)
        assert got is not None
        self.assertEqual(got.source, str(battery))
        self.assertIn("temp=<missing>", got.raw)
        self.assertIsNone(got.reading.temperature)
        self.assertFalse(got.reading.temperature_invalid)

    def test_ambiguous_overheat_temperature_is_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            battery = root / "battery"
            battery.mkdir()
            (battery / "type").write_text("Battery\n", encoding="utf-8")
            (battery / "capacity").write_text("50\n", encoding="utf-8")
            (battery / "status").write_text("Discharging\n", encoding="utf-8")
            (battery / "health").write_text("Good\n", encoding="utf-8")
            for raw in ("101", "1010", "10100", "101000"):
                (battery / "temp").write_text(raw + "\n", encoding="utf-8")
                parsed = termux_battery.from_sysfs(root)
                self.assertIsNotNone(parsed)
                self.assertEqual(parsed.percentage, 50)
                self.assertIsNone(parsed.temperature, raw)
                self.assertTrue(parsed.temperature_invalid, raw)

    def test_skips_absent_batteries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            absent = root / "a-absent"
            absent.mkdir()
            (absent / "type").write_text("Battery\n", encoding="utf-8")
            (absent / "present").write_text("0\n", encoding="utf-8")
            valid = root / "b-valid"
            valid.mkdir()
            (valid / "type").write_text("Battery\n", encoding="utf-8")
            (valid / "capacity").write_text("55\n", encoding="utf-8")
            parsed = termux_battery.from_sysfs(root)
            self.assertIsNotNone(parsed)
            self.assertEqual(parsed.percentage, 55)
            self.assertIsNone(parsed.temperature)
            self.assertEqual(parsed.plugged, "UNPLUGGED")

    def test_unusable_temperature_keeps_the_low_battery_reading(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            battery = root / "battery"
            battery.mkdir()
            (battery / "type").write_text("Battery\n", encoding="utf-8")
            (battery / "capacity").write_text("10\n", encoding="utf-8")
            (battery / "status").write_text("Discharging\n", encoding="utf-8")
            (battery / "health").write_text("Good\n", encoding="utf-8")
            for raw in ("-1", "nan", ""):
                (battery / "temp").write_text(raw + "\n", encoding="utf-8")
                parsed = termux_battery.from_sysfs(root)
                self.assertIsNotNone(parsed)
                self.assertEqual(parsed.percentage, 10)
                self.assertIsNone(parsed.temperature)
                self.assertTrue(parsed.temperature_invalid)

    def test_missing_power_supply_directory_is_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(
                termux_battery.from_sysfs(Path(tmp) / "missing")
            )


class GuardDecisionTests(unittest.TestCase):
    def test_low_battery_pauses_with_the_resume_level(self):
        decision = termux_battery.evaluate(reading(percentage=15), policy(), False)
        self.assertFalse(decision.safe)
        self.assertIn("at or below 20%", decision.reason)
        self.assertIn("waiting for 30%", decision.reason)

    def test_default_thresholds_are_inclusive_at_the_pause_edges(self):
        at_minimum = termux_battery.evaluate(
            reading(percentage=20), policy(), False
        )
        self.assertFalse(at_minimum.safe)
        above_minimum = termux_battery.evaluate(
            reading(percentage=21), policy(), False
        )
        self.assertTrue(above_minimum.safe)
        at_max_temp = termux_battery.evaluate(
            reading(temperature=45.0), policy(), False
        )
        self.assertFalse(at_max_temp.safe)
        below_max_temp = termux_battery.evaluate(
            reading(temperature=44.9), policy(), False
        )
        self.assertTrue(below_max_temp.safe)

    def test_resume_thresholds_are_inclusive_where_documented(self):
        at_resume = termux_battery.evaluate(reading(percentage=30), policy(), True)
        self.assertTrue(at_resume.safe)
        below_resume = termux_battery.evaluate(
            reading(percentage=29), policy(), True
        )
        self.assertFalse(below_resume.safe)
        cool = termux_battery.evaluate(
            reading(percentage=35, temperature=40.0), policy(), True
        )
        self.assertTrue(cool.safe)
        warm = termux_battery.evaluate(
            reading(percentage=35, temperature=40.1), policy(), True
        )
        self.assertFalse(warm.safe)

    def test_invalid_temperature_state_forces_a_pause_without_losing_battery(self):
        decision = termux_battery.evaluate(
            reading(
                percentage=10,
                temperature=None,
                temperature_invalid=True,
            ),
            policy(),
            False,
        )
        self.assertFalse(decision.safe)
        self.assertEqual(
            decision.reason, "battery temperature reading is invalid"
        )

    def test_non_finite_temperature_cannot_be_healthy_at_the_policy_layer(self):
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                decision = termux_battery.evaluate(
                    reading(percentage=85, temperature=value, status="CHARGING"),
                    policy(),
                    False,
                )
                self.assertFalse(decision.safe)
                self.assertEqual(
                    decision.reason,
                    "battery temperature reading is invalid",
                )
                self.assertIn("unplug near 80%", decision.notice)

    def test_out_of_range_temperature_cannot_be_healthy_at_the_policy_layer(self):
        for value in (-1.0, 101.0, 10**10000):
            with self.subTest(value=value):
                decision = termux_battery.evaluate(
                    reading(percentage=85, temperature=value, status="CHARGING"),
                    policy(),
                    False,
                )
                self.assertFalse(decision.safe)
                self.assertEqual(
                    decision.reason,
                    "battery temperature reading is invalid",
                )
                self.assertIn("unplug near 80%", decision.notice)

    def test_invalid_percentage_cannot_be_healthy_at_the_policy_layer(self):
        for value in (float("nan"), float("inf"), -1, 101, 10**10000):
            with self.subTest(value=value):
                decision = termux_battery.evaluate(
                    reading(percentage=value), policy(), False
                )
                self.assertFalse(decision.safe)
                self.assertEqual(
                    decision.reason,
                    "battery percentage reading is invalid",
                )

    def test_temperature_takes_priority_over_low_battery(self):
        decision = termux_battery.evaluate(
            reading(percentage=10, temperature=46.0), policy(), False
        )
        self.assertFalse(decision.safe)
        self.assertIn("at or above 45 C", decision.reason)

    def test_unhealthy_battery_health_values_pause(self):
        for health in ("OVERHEAT", "COLD", "DEAD", "OVER_VOLTAGE"):
            with self.subTest(health=health):
                decision = termux_battery.evaluate(
                    reading(temperature=None, health=health), policy(), False
                )
                self.assertFalse(decision.safe)
                self.assertEqual(
                    decision.reason,
                    "battery health reports " + health.lower(),
                )

    def test_paused_hub_waits_for_battery_and_temperature_hysteresis(self):
        low = termux_battery.evaluate(reading(percentage=25), policy(), True)
        self.assertFalse(low.safe)
        self.assertIn("waiting for battery to reach 30%", low.reason)

        warm = termux_battery.evaluate(
            reading(percentage=35, temperature=42.0), policy(), True
        )
        self.assertFalse(warm.safe)
        self.assertIn("fall below 40 C", warm.reason)

        cool = termux_battery.evaluate(
            reading(percentage=35, temperature=40.0), policy(), True
        )
        self.assertTrue(cool.safe)

    def test_unpaused_hub_can_run_below_resume_until_minimum(self):
        decision = termux_battery.evaluate(reading(percentage=25), policy(), False)
        self.assertTrue(decision.safe)

    def test_charge_notice_appears_at_the_maximum_while_charging(self):
        decision = termux_battery.evaluate(
            reading(percentage=80, status="CHARGING", plugged="PLUGGED_AC"),
            policy(),
            False,
        )
        self.assertTrue(decision.safe)
        self.assertIn("unplug near 80%", decision.notice)
        below = termux_battery.evaluate(
            reading(percentage=79, status="CHARGING", plugged="PLUGGED_AC"),
            policy(),
            False,
        )
        self.assertEqual(below.notice, "")

    def test_charge_notice_survives_a_temperature_pause(self):
        decision = termux_battery.evaluate(
            reading(percentage=85, temperature=46.0, status="CHARGING"),
            policy(),
            False,
        )
        self.assertFalse(decision.safe)
        self.assertIn("at or above 45 C", decision.reason)
        self.assertIn("unplug near 80%", decision.notice)

    def test_full_status_counts_as_charging_even_without_plugged(self):
        decision = termux_battery.evaluate(
            reading(percentage=85, status="FULL", plugged="UNKNOWN"),
            policy(),
            False,
        )
        self.assertIn("unplug near 80%", decision.notice)

    def test_zero_maximum_suppresses_the_charge_notice(self):
        parsed = termux_battery.BatteryPolicy.parse(
            "1", "20", "30", "0", "45", "40", "60"
        )
        decision = termux_battery.evaluate(
            reading(percentage=95, status="CHARGING", plugged="PLUGGED_AC"),
            parsed,
            False,
        )
        self.assertTrue(decision.safe)
        self.assertEqual(decision.notice, "")


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.temp_home = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_home.cleanup)
        self.home = Path(self.temp_home.name)

    def run_probe(
        self,
        arguments=(),
        *,
        sample=_DEFAULT_SAMPLE,
        env=None,
        real=False,
    ):
        environment = {"HOME": str(self.home)}
        if env:
            environment.update(env)
        out = StringIO()
        err = StringIO()
        with patch.dict(os.environ, environment, clear=True):
            with redirect_stdout(out), redirect_stderr(err):
                if real:
                    code = termux_battery.main(["probe", *arguments])
                else:
                    with patch.object(
                        termux_battery, "sample_battery", return_value=sample
                    ):
                        code = termux_battery.main(["probe", *arguments])
        return code, out.getvalue(), err.getvalue()

    def test_probe_prints_the_raw_source_and_pause_decision(self):
        raw = (
            '{"percentage": 15, "status": "DISCHARGING", '
            '"plugged": "UNPLUGGED", "temperature": 32.0, "health": "GOOD"}'
        )
        code, out, err = self.run_probe(sample=sample(raw=raw, percentage=15))
        self.assertEqual(code, 10)
        self.assertEqual(err, "")
        self.assertIn("source: termux-battery-status", out)
        self.assertIn("raw: " + raw, out)
        self.assertIn("percentage: 15%", out)
        self.assertIn("temperature: 32.0 C", out)
        self.assertIn("charging state: DISCHARGING, plugged UNPLUGGED", out)
        self.assertIn("health: GOOD", out)
        self.assertIn("guard decision: WOULD PAUSE", out)
        self.assertIn(
            "reason: battery 15% is at or below 20%; waiting for 30%", out
        )

    def test_probe_allows_a_safe_reading_and_shows_the_policy(self):
        code, out, err = self.run_probe(sample=sample(percentage=50))
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("guard decision: ALLOW", out)
        self.assertIn("paused: no", out)
        self.assertIn(
            "policy: pause at <= 20%; resume at >= 30%; "
            "temperature pause >= 45 C; temperature resume <= 40 C; "
            "unplug notice >= 80% while charging",
            out,
        )

    def test_probe_keeps_battery_data_when_temperature_is_invalid(self):
        code, out, _ = self.run_probe(
            sample=sample(
                percentage=85,
                temperature=None,
                temperature_invalid=True,
                status="CHARGING",
                plugged="PLUGGED_AC",
            )
        )
        self.assertEqual(code, 10)
        self.assertIn("percentage: 85%", out)
        self.assertIn("temperature: invalid", out)
        self.assertIn("charging state: CHARGING, plugged PLUGGED_AC", out)
        self.assertIn("guard decision: WOULD PAUSE", out)
        self.assertIn("reason: battery temperature reading is invalid", out)
        self.assertIn("unplug near 80%", out)

    def test_probe_reports_absent_temperature_as_not_exposed(self):
        code, out, _ = self.run_probe(
            sample=sample(percentage=50, temperature=None)
        )
        self.assertEqual(code, 0)
        self.assertIn("temperature: not exposed", out)
        self.assertIn("guard decision: ALLOW", out)

    def test_probe_reports_unreadable_battery_without_pretending_it_is_safe(
        self,
    ):
        code, out, err = self.run_probe(sample=None)
        self.assertEqual(code, 12)
        self.assertEqual(err, "")
        self.assertIn("source: unavailable", out)
        self.assertIn("raw: none", out)
        self.assertIn("percentage: unavailable", out)
        self.assertIn("temperature: unavailable", out)
        self.assertIn("charging state: unavailable", out)
        self.assertIn("guard decision: UNAVAILABLE", out)
        self.assertIn(termux_battery.NO_BATTERY_REASON, out)

    def test_probe_keeps_raw_fields_when_the_policy_is_bad(self):
        code, out, _ = self.run_probe(
            sample=sample(percentage=50),
            env={"OFFGRID_HUB_MAX_TEMP_C": "45C"},
        )
        self.assertEqual(code, 12)
        self.assertIn("percentage: 50%", out)
        self.assertIn("source: termux-battery-status", out)
        self.assertIn(
            "policy: invalid (OFFGRID_HUB_MAX_TEMP_C must be a number.)", out
        )
        self.assertIn("guard decision: UNAVAILABLE (bad battery policy)", out)

    def test_probe_reports_a_disabled_guard_without_a_pause(self):
        code, out, _ = self.run_probe(
            sample=sample(percentage=15),
            env={"OFFGRID_HUB_BATTERY_GUARD": "0"},
        )
        self.assertEqual(code, 0)
        self.assertIn("policy: disabled (OFFGRID_HUB_BATTERY_GUARD=0)", out)
        self.assertIn("guard decision: ALLOW (guard disabled)", out)
        self.assertNotIn("WOULD PAUSE", out)

    def test_probe_uses_the_same_environment_thresholds_as_the_hub(self):
        code, out, _ = self.run_probe(
            sample=sample(percentage=15),
            env={"OFFGRID_HUB_BATTERY_MIN": "10"},
        )
        self.assertEqual(code, 0)
        self.assertIn("pause at <= 10%", out)
        self.assertIn("guard decision: ALLOW", out)

    def test_probe_paused_flag_shows_resume_hysteresis(self):
        code, out, _ = self.run_probe(
            arguments=["--paused"], sample=sample(percentage=25)
        )
        self.assertEqual(code, 10)
        self.assertIn("paused: yes (--paused)", out)
        self.assertIn("guard decision: WOULD PAUSE", out)
        self.assertIn("reason: waiting for battery to reach 30% (now 25%)", out)

    def test_probe_reads_the_pause_marker_without_changing_it(self):
        state = self.home / ".offgrid" / "termux-hub"
        state.mkdir(parents=True)
        marker = state / "battery-pause"
        original = "battery 15% is at or below 20%; waiting for 30%\n"
        marker.write_text(original, encoding="utf-8")
        before = sorted(path.name for path in state.iterdir())
        code, out, _ = self.run_probe(sample=sample(percentage=25))
        self.assertEqual(code, 10)
        self.assertIn(
            "paused: yes (hub pause marker: "
            "battery 15% is at or below 20%; waiting for 30%)",
            out,
        )
        self.assertIn("guard decision: WOULD PAUSE", out)
        self.assertIn("reason: waiting for battery to reach 30% (now 25%)", out)
        self.assertEqual(marker.read_text(encoding="utf-8"), original)
        self.assertEqual(sorted(path.name for path in state.iterdir()), before)

    def test_probe_reads_sysfs_and_creates_no_state(self):
        supply = self.home / "power_supply"
        battery = supply / "battery"
        battery.mkdir(parents=True)
        (battery / "type").write_text("Battery\n", encoding="utf-8")
        (battery / "capacity").write_text("15\n", encoding="utf-8")
        (battery / "status").write_text("Discharging\n", encoding="utf-8")
        (battery / "health").write_text("Good\n", encoding="utf-8")
        (battery / "temp").write_text("320\n", encoding="utf-8")
        code, out, err = self.run_probe(
            env={
                "PATH": "",
                "OFFGRID_POWER_SUPPLY_PATH": str(supply),
            },
            real=True,
        )
        self.assertEqual(code, 10)
        self.assertEqual(err, "")
        self.assertIn("source: " + str(battery), out)
        self.assertIn(
            "raw: capacity=15 status=Discharging temp=320 health=Good", out
        )
        self.assertIn("note: termux-battery-status was not used", out)
        self.assertIn("percentage: 15%", out)
        self.assertIn("temperature: 32.0 C", out)
        self.assertIn("charging state: DISCHARGING, plugged UNPLUGGED", out)
        self.assertIn("guard decision: WOULD PAUSE", out)
        self.assertFalse((self.home / ".offgrid").exists())

    def test_probe_defaults_match_the_hub_shell_defaults(self):
        hub = (
            Path(__file__).resolve().parents[1]
            / "scripts"
            / "termux_hub.sh"
        ).read_text(encoding="utf-8")
        pairs = (
            ("BATTERY_GUARD", "OFFGRID_HUB_BATTERY_GUARD"),
            ("BATTERY_MIN", "OFFGRID_HUB_BATTERY_MIN"),
            ("BATTERY_RESUME", "OFFGRID_HUB_BATTERY_RESUME"),
            ("BATTERY_MAX", "OFFGRID_HUB_BATTERY_MAX"),
            ("BATTERY_MAX_TEMP", "OFFGRID_HUB_MAX_TEMP_C"),
            ("BATTERY_RESUME_TEMP", "OFFGRID_HUB_RESUME_TEMP_C"),
            ("BATTERY_INTERVAL", "OFFGRID_HUB_BATTERY_INTERVAL"),
        )
        shell_defaults = {}
        for shell_name, env_name in pairs:
            pattern = (
                r'^'
                + re.escape(shell_name)
                + r'="\$\{'
                + re.escape(env_name)
                + r':-([^}]*)\}"$'
            )
            match = re.search(pattern, hub, re.MULTILINE)
            self.assertIsNotNone(match, shell_name)
            assert match is not None
            shell_defaults[env_name] = match.group(1)
        self.assertEqual(dict(termux_battery.POLICY_ENV_DEFAULTS), shell_defaults)
        policy = termux_battery.policy_from_env({})
        self.assertEqual(
            (
                policy.guard,
                policy.minimum,
                policy.resume,
                policy.maximum,
                policy.max_temp,
                policy.resume_temp,
                policy.interval,
            ),
            (1, 20, 30, 80, 45.0, 40.0, 60),
        )

    def test_probe_finds_a_relative_hub_state_dir(self):
        repo = self.home / "repo"
        (repo / "scripts").mkdir(parents=True)
        state = repo / "state"
        state.mkdir()
        (state / "battery-pause").write_text(
            "paused relative\n", encoding="utf-8"
        )
        with patch.dict(
            os.environ, {"OFFGRID_HUB_STATE_DIR": "state"}, clear=True
        ), patch.object(
            termux_battery,
            "__file__",
            str(repo / "scripts" / "termux_battery.py"),
        ):
            self.assertEqual(termux_battery.pause_marker(), "paused relative")

    @unittest.skipUnless(
        os.name == "posix", "fake Termux:API helper uses a shell script"
    )
    def test_probe_runs_a_real_termux_api_helper_and_falls_back_on_failure(
        self,
    ):
        bin_dir = self.home / "bin"
        bin_dir.mkdir()
        helper = bin_dir / "termux-battery-status"
        helper.write_text(
            "#!/bin/sh\n"
            "printf '%s\\n' '{\"percentage\": 85, \"status\": \"CHARGING\", "
            "\"plugged\": \"PLUGGED_AC\", \"temperature\": 32.0, "
            "\"health\": \"GOOD\"}'\n",
            encoding="utf-8",
        )
        helper.chmod(0o755)
        code, out, err = self.run_probe(
            env={
                "PATH": str(bin_dir),
                "OFFGRID_POWER_SUPPLY_PATH": str(self.home / "missing"),
            },
            real=True,
        )
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("source: termux-battery-status", out)
        self.assertIn('raw: {"percentage": 85,', out)
        self.assertIn("percentage: 85%", out)
        self.assertIn("charging state: CHARGING, plugged PLUGGED_AC", out)
        self.assertIn(
            "notice: battery is 85% while charging; unplug near 80%", out
        )
        self.assertIn("guard decision: ALLOW", out)

        helper.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        supply = self.home / "power_supply"
        battery = supply / "battery"
        battery.mkdir(parents=True)
        (battery / "type").write_text("Battery\n", encoding="utf-8")
        (battery / "capacity").write_text("15\n", encoding="utf-8")
        (battery / "status").write_text("Discharging\n", encoding="utf-8")
        (battery / "health").write_text("Good\n", encoding="utf-8")
        (battery / "temp").write_text("320\n", encoding="utf-8")
        code, out, err = self.run_probe(
            env={
                "PATH": str(bin_dir),
                "OFFGRID_POWER_SUPPLY_PATH": str(supply),
            },
            real=True,
        )
        self.assertEqual(code, 10)
        self.assertEqual(err, "")
        self.assertIn("source: " + str(battery), out)
        self.assertIn("note: termux-battery-status was not used", out)
        self.assertIn("guard decision: WOULD PAUSE", out)


class CommandTests(unittest.TestCase):
    def run_command(self, arguments):
        out = StringIO()
        err = StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = termux_battery.main(arguments)
        return code, out.getvalue(), err.getvalue()

    def test_validate_succeeds_silently(self):
        code, out, err = self.run_command(["validate", *DEFAULT_POLICY])
        self.assertEqual(code, 0)
        self.assertEqual(out, "")
        self.assertEqual(err, "")

    def test_validate_reports_one_policy_error(self):
        code, out, err = self.run_command(
            ["validate", "1", "20", "30", "80", "45.5.5", "40", "60"]
        )
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertEqual(err.strip(), termux_battery.TEMPERATURE_RANGE)

    def test_check_prints_one_snapshot_and_pause_exit(self):
        with patch.object(termux_battery, "read_battery", return_value=reading(15)):
            code, out, _ = self.run_command(["check", "0", *DEFAULT_POLICY])
        self.assertEqual(code, 10)
        fields = out.strip().split("|")
        self.assertEqual(len(fields), 7)
        self.assertEqual(fields[0], "15")
        self.assertEqual(fields[1], "DISCHARGING")
        self.assertEqual(fields[3], "32.0")
        self.assertIn("at or below 20%", fields[5])

    def test_check_pauses_on_an_invalid_temperature_with_battery_data_kept(self):
        invalid = reading(
            percentage=10,
            temperature=None,
            temperature_invalid=True,
        )
        with patch.object(
            termux_battery, "read_battery", return_value=invalid
        ):
            code, out, _ = self.run_command(["check", "0", *DEFAULT_POLICY])
        self.assertEqual(code, 10)
        fields = out.strip().split("|")
        self.assertEqual(fields[0], "10")
        self.assertEqual(fields[3], "")
        self.assertEqual(
            fields[5], "battery temperature reading is invalid"
        )

    def test_check_allows_a_healthy_hub(self):
        with patch.object(termux_battery, "read_battery", return_value=reading(50)):
            code, out, _ = self.run_command(["check", "0", *DEFAULT_POLICY])
        self.assertEqual(code, 0)
        self.assertEqual(out.strip().split("|")[0], "50")

    def test_check_reports_missing_battery_without_pretending_it_is_healthy(self):
        with patch.object(termux_battery, "read_battery", return_value=None):
            code, out, _ = self.run_command(["check", "0", *DEFAULT_POLICY])
        self.assertEqual(code, 12)
        fields = out.strip().split("|")
        self.assertEqual(fields[1], "unavailable")
        self.assertEqual(fields[5], termux_battery.NO_BATTERY_REASON)

    def test_check_reports_disabled_guard(self):
        code, out, _ = self.run_command(
            ["check", "0", "0", "20", "30", "80", "45", "40", "60"]
        )
        self.assertEqual(code, 12)
        self.assertIn(termux_battery.DISABLED_REASON, out)

    def test_check_maps_bad_policy_to_an_unavailable_snapshot(self):
        code, out, _ = self.run_command(
            ["check", "0", "1", "bad", "30", "80", "45", "40", "60"]
        )
        self.assertEqual(code, 12)
        self.assertIn(termux_battery.BAD_POLICY_REASON, out)


class DefaultsTests(unittest.TestCase):
    def test_defaults_json_exposes_every_policy_default_and_state_rule(self):
        out = StringIO()
        with redirect_stdout(out):
            code = termux_battery.main(["defaults", "--json"])
        self.assertEqual(code, 0)
        data = json.loads(out.getvalue())
        self.assertEqual(
            data["schema"], termux_battery.DEFAULTS_SCHEMA
        )
        self.assertEqual(
            data["policy_env_defaults"],
            dict(termux_battery.POLICY_ENV_DEFAULTS),
        )
        self.assertEqual(
            data["policy_env_order"],
            [name for name, _ in termux_battery.POLICY_ENV_DEFAULTS],
        )
        self.assertEqual(set(data["policy_env_defaults"]), {
            "OFFGRID_HUB_BATTERY_GUARD",
            "OFFGRID_HUB_BATTERY_MIN",
            "OFFGRID_HUB_BATTERY_RESUME",
            "OFFGRID_HUB_BATTERY_MAX",
            "OFFGRID_HUB_MAX_TEMP_C",
            "OFFGRID_HUB_RESUME_TEMP_C",
            "OFFGRID_HUB_BATTERY_INTERVAL",
        })
        self.assertTrue(data["guard_rules"])
        self.assertTrue(any("OVERHEAT" in rule for rule in data["guard_rules"]))
        rules = data["state_rules"]
        self.assertEqual(rules["state_dir"]["env"], "OFFGRID_HUB_STATE_DIR")
        self.assertEqual(
            rules["state_dir"]["default"], "$HOME/.offgrid/termux-hub"
        )
        self.assertEqual(rules["state_dir"]["mode"], "0700")
        self.assertEqual(rules["state_dir"]["symlink"], "refuse")
        files = rules["files"]
        self.assertEqual(
            files["studio_key"]["env"], "OFFGRID_HUB_KEY_FILE"
        )
        self.assertEqual(
            files["studio_key"]["default"], "<state_dir>/studio-key"
        )
        self.assertEqual(files["studio_key"]["mode"], "0600")
        self.assertEqual(
            files["pause_marker"]["default"],
            "<state_dir>/battery-pause",
        )
        self.assertEqual(files["pause_marker"]["symlink"], "read_as_absent")
        self.assertEqual(rules["boot_hook"]["mode"], "0700")
        self.assertEqual(rules["watchpet_job_id"], "8099")
        self.assertEqual(rules["watchpet_period_ms"], "900000")
        # No private state or token values belong in a defaults report.
        self.assertNotIn("token\"", out.getvalue().lower())

    def test_defaults_human_output_lists_values_and_files(self):
        out = StringIO()
        with redirect_stdout(out):
            code = termux_battery.main(["defaults"])
        self.assertEqual(code, 0)
        text = out.getvalue()
        for name, default in termux_battery.POLICY_ENV_DEFAULTS:
            self.assertIn(f"{name}={default}", text)
        self.assertIn("battery-pause", text)
        self.assertIn("studio-key", text)
        self.assertIn("watchpet-job.sh", text)

    def test_defaults_effective_values_follow_environment(self):
        with patch.dict(
            os.environ, {"OFFGRID_HUB_BATTERY_MIN": "15"}, clear=True
        ):
            payload = termux_battery.defaults_payload()
        self.assertEqual(payload["policy_env_defaults"]["OFFGRID_HUB_BATTERY_MIN"], "20")
        self.assertEqual(payload["policy_env_effective"]["OFFGRID_HUB_BATTERY_MIN"], "15")

    def test_shared_state_rules_match_the_hub_watchpet_and_docs(self):
        root = Path(__file__).resolve().parents[1]
        hub = (root / "scripts" / "termux_hub.sh").read_text(encoding="utf-8")
        watchpet = (root / "scripts" / "termux_watchpet.sh").read_text(
            encoding="utf-8"
        )
        docs = (root / "docs" / "TERMUX_HUB.md").read_text(encoding="utf-8")
        files = termux_battery.STATE_RULES["files"]
        shell_variables = {
            "studio_key": ("KEY_FILE", "OFFGRID_HUB_KEY_FILE"),
            "session_file": ("SESSION_FILE", None),
            "pause_marker": ("PAUSE_FILE", None),
            "stopped_marker": ("STOPPED_FILE", None),
            "wakelock_marker": ("WAKELOCK_FILE", None),
            "hub_mode": ("MODE_FILE", None),
            "fleet_mode": ("FLEET_MODE_FILE", None),
        }
        for key, (variable, env_name) in shell_variables.items():
            self.assertIn(key, files)
            name = files[key]["default"].rsplit("/", 1)[1]
            if env_name:
                expected = f'{variable}="${{{env_name}:-$STATE_DIR/{name}}}"'
            else:
                expected = f'{variable}="$STATE_DIR/{name}"'
            self.assertIn(expected, hub)
        self.assertIn(
            'STATE_DIR="${OFFGRID_HUB_STATE_DIR:-$HOME/.offgrid/termux-hub}"',
            hub,
        )
        self.assertIn(
            'STATE_DIR="${OFFGRID_HUB_STATE_DIR:-$HOME/.offgrid/termux-hub}"',
            watchpet,
        )
        for key, variable in (
            ("watchpet_job", "JOB_FILE"),
            ("watchpet_wrapper", "WRAPPER"),
            ("watchpet_last", "RESULT_FILE"),
        ):
            name = files[key]["default"].rsplit("/", 1)[1]
            self.assertIn(f'{variable}="$STATE_DIR/{name}"', watchpet)
        self.assertIn("watchpet_job_id", termux_battery.STATE_RULES)
        self.assertIn("JOB_ID=\"${OFFGRID_WATCHDOG_JOB_ID:-8099}\"", watchpet)
        self.assertIn("PERIOD_MS=900000", watchpet)
        self.assertIn(
            "~/.termux/boot/offgrid-hub",
            termux_battery.STATE_RULES["boot_hook"]["path"].replace(
                "$HOME", "~"
            ),
        )
        self.assertIn("chmod 700 ~/.termux/boot/offgrid-hub", docs)


class SubprocessCliTests(unittest.TestCase):
    SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "termux_battery.py"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name) / "home"
        self.home.mkdir()
        self.supply = Path(self.temp.name) / "power_supply"

    def make_battery(self, capacity="15", status="Discharging", temp="320"):
        battery = self.supply / "battery"
        battery.mkdir(parents=True, exist_ok=True)
        (battery / "type").write_text("Battery\n", encoding="utf-8")
        (battery / "present").write_text("1\n", encoding="utf-8")
        (battery / "capacity").write_text(capacity + "\n", encoding="utf-8")
        (battery / "status").write_text(status + "\n", encoding="utf-8")
        (battery / "health").write_text("Good\n", encoding="utf-8")
        (battery / "temp").write_text(temp + "\n", encoding="utf-8")
        return battery

    def run_cli(self, arguments, extra_env=None):
        env = os.environ.copy()
        env.update(
            {
                "HOME": str(self.home),
                "PATH": "",
                "OFFGRID_POWER_SUPPLY_PATH": str(self.supply),
                "PYTHONDONTWRITEBYTECODE": "1",
            }
        )
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [sys.executable, str(self.SCRIPT), *arguments],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )

    def test_real_helper_cli_probe_json_and_snapshot_show_api_fallback(self):
        battery = self.make_battery(capacity="15")
        probe = self.run_cli(["probe", "--json"])
        self.assertEqual(probe.returncode, 10, probe.stderr)
        self.assertEqual(probe.stderr, "")
        report = json.loads(probe.stdout)
        self.assertEqual(report["source"], str(battery))
        self.assertEqual(report["percentage"], 15)
        self.assertEqual(report["guard_decision"], "WOULD PAUSE")
        self.assertTrue(report["termux_api_fallback"])
        self.assertIn("not installed", report["fallback_reason"])
        self.assertEqual(report["exit_code"], 10)
        self.assertIn("battery 15% is at or below 20%", report["reason"])

        text_probe = self.run_cli(["probe"])
        self.assertEqual(text_probe.returncode, 10, text_probe.stderr)
        self.assertIn(
            "termux-api fallback: termux-battery-status is not installed",
            text_probe.stdout,
        )
        self.assertIn("note: termux-battery-status was not used", text_probe.stdout)

        check = self.run_cli(
            ["check", "0", "1", "20", "30", "80", "45", "40", "60"]
        )
        self.assertEqual(check.returncode, 10, check.stderr)
        fields = check.stdout.strip().split("|")
        self.assertEqual(len(fields), 7)
        self.assertEqual(fields[0], "15")
        self.assertIn("termux-api fallback:", check.stderr)
        self.assertFalse((self.home / ".offgrid").exists())

    def test_real_helper_cli_exit_codes_for_allow_disabled_invalid_and_validate(self):
        self.make_battery(capacity="50")
        allow = self.run_cli(["probe", "--json"])
        self.assertEqual(allow.returncode, 0, allow.stderr)
        self.assertEqual(json.loads(allow.stdout)["guard_decision"], "ALLOW")
        check = self.run_cli(
            ["check", "1", "1", "20", "30", "80", "45", "40", "60"]
        )
        self.assertEqual(check.returncode, 0, check.stderr)
        self.assertEqual(check.stdout.strip().split("|")[0], "50")

        disabled = self.run_cli(
            ["probe", "--json"],
            {"OFFGRID_HUB_BATTERY_GUARD": "0"},
        )
        self.assertEqual(disabled.returncode, 0, disabled.stderr)
        payload = json.loads(disabled.stdout)
        self.assertFalse(payload["policy"]["enabled"])
        self.assertEqual(payload["guard_decision"], "ALLOW")
        check_disabled = self.run_cli(
            ["check", "0", "0", "20", "30", "80", "45", "40", "60"]
        )
        self.assertEqual(check_disabled.returncode, 12, check_disabled.stderr)
        self.assertIn(termux_battery.DISABLED_REASON, check_disabled.stdout)

        bad_policy = self.run_cli(
            ["probe", "--json"], {"OFFGRID_HUB_MAX_TEMP_C": "45C"}
        )
        self.assertEqual(bad_policy.returncode, 12, bad_policy.stderr)
        invalid = json.loads(bad_policy.stdout)
        self.assertFalse(invalid["policy"]["valid"])
        self.assertIn("OFFGRID_HUB_MAX_TEMP_C", invalid["policy"]["error"])
        self.assertEqual(invalid["guard_decision"], "UNAVAILABLE")

        validate = self.run_cli(
            ["validate", "1", "20", "30", "80", "45.5.5", "40", "60"]
        )
        self.assertEqual(validate.returncode, 2)
        self.assertEqual(validate.stdout, "")
        self.assertEqual(validate.stderr.strip(), termux_battery.TEMPERATURE_RANGE)

        missing = self.run_cli(
            ["probe", "--json"],
            {"OFFGRID_POWER_SUPPLY_PATH": str(self.supply / "missing")},
        )
        self.assertEqual(missing.returncode, 12, missing.stderr)
        unavailable = json.loads(missing.stdout)
        self.assertEqual(unavailable["source"], "unavailable")
        self.assertEqual(unavailable["guard_decision"], "UNAVAILABLE")
        self.assertIn("not installed", unavailable["fallback_reason"])

    def test_real_helper_cli_defaults_json_is_machine_readable(self):
        proc = self.run_cli(["defaults", "--json"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["schema"], termux_battery.DEFAULTS_SCHEMA)
        self.assertEqual(
            payload["policy_env_defaults"],
            dict(termux_battery.POLICY_ENV_DEFAULTS),
        )

    @unittest.skipUnless(
        os.name == "posix", "fake Termux:API helper uses a shell script"
    )
    def test_real_helper_cli_uses_fake_api_helper_and_reports_its_failure(self):
        bin_dir = Path(self.temp.name) / "bin"
        bin_dir.mkdir()
        helper = bin_dir / "termux-battery-status"
        helper.write_text(
            "#!/bin/sh\necho 'api bridge failed' >&2\nexit 1\n",
            encoding="utf-8",
        )
        helper.chmod(0o755)
        battery = self.make_battery(capacity="15")
        failed = self.run_cli(
            ["probe", "--json"], {"PATH": str(bin_dir)}
        )
        self.assertEqual(failed.returncode, 10, failed.stderr)
        report = json.loads(failed.stdout)
        self.assertEqual(report["source"], str(battery))
        self.assertTrue(report["termux_api_fallback"])
        self.assertIn("exit status 1", report["fallback_reason"])
        self.assertIn("api bridge failed", report["fallback_reason"])

        failed_text = self.run_cli(["probe"], {"PATH": str(bin_dir)})
        self.assertEqual(failed_text.returncode, 10, failed_text.stderr)
        self.assertIn("termux-api fallback:", failed_text.stdout)
        self.assertIn("exit status 1", failed_text.stdout)

        helper.write_text(
            "#!/bin/sh\nprintf '%s\\n' '{\"percentage\": 50, \"status\": \"DISCHARGING\", "
            "\"plugged\": \"UNPLUGGED\", \"temperature\": 32.0, "
            "\"health\": \"GOOD\"}'\n",
            encoding="utf-8",
        )
        helper.chmod(0o755)
        works = self.run_cli(["probe", "--json"], {"PATH": str(bin_dir)})
        self.assertEqual(works.returncode, 0, works.stderr)
        good = json.loads(works.stdout)
        self.assertEqual(good["source"], "termux-battery-status")
        self.assertFalse(good["termux_api_fallback"])
        self.assertEqual(good["percentage"], 50)
        check = self.run_cli(
            ["check", "0", "1", "20", "30", "80", "45", "40", "60"],
            {"PATH": str(bin_dir)},
        )
        self.assertEqual(check.returncode, 0, check.stderr)
        self.assertEqual(check.stdout.strip().split("|")[0], "50")
        self.assertEqual(check.stderr, "")


if __name__ == "__main__":
    unittest.main()
