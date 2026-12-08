from __future__ import annotations

import json
import subprocess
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

    def test_sysfs_is_only_used_when_termux_api_is_unavailable(self):
        preferred = reading(percentage=42)
        with patch.object(
            termux_battery, "from_termux", return_value=preferred
        ), patch.object(termux_battery, "from_sysfs") as sysfs:
            self.assertIs(termux_battery.read_battery(), preferred)
        sysfs.assert_not_called()

        fallback = reading(percentage=55)
        with patch.object(
            termux_battery, "from_termux", return_value=None
        ), patch.object(
            termux_battery, "from_sysfs", return_value=fallback
        ):
            self.assertIs(termux_battery.read_battery(), fallback)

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


if __name__ == "__main__":
    unittest.main()
