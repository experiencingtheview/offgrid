"""Local greenhouse sensor checks: fail-safe advice, no automatic control."""

import inspect
import json
import math
import tempfile
import unittest
from pathlib import Path

from offgrid import greenhouse
from offgrid.greenhouse import (
    DEFAULT_MAX_AGE_SECONDS,
    FAIL_SAFE_INSTRUCTION,
    GreenhouseError,
    GreenhouseLimits,
    MAX_AGE_SECONDS_LIMIT,
    MAX_READINGS_BYTES,
    describe_report,
    evaluate_greenhouse,
    load_readings,
)

NOW = 10_000.0


def good_readings(now=NOW):
    return {
        "temperature_c": {"value": 22.0, "at": now},
        "humidity_pct": {"value": 55.0, "at": now},
        "soil_moisture_pct": {"value": 40.0, "at": now},
    }


class GreenhouseLimitsTests(unittest.TestCase):
    def test_default_limits_are_conservative_starting_advice(self):
        limits = GreenhouseLimits()
        self.assertEqual(limits.temperature_min_c, 5.0)
        self.assertEqual(limits.temperature_max_c, 35.0)
        self.assertEqual(limits.humidity_min_pct, 30.0)
        self.assertEqual(limits.humidity_max_pct, 80.0)
        self.assertEqual(limits.soil_moisture_min_pct, 25.0)
        self.assertIsNone(limits.water_min_pct)
        self.assertEqual(limits.as_dict()["water_min_pct"], None)
        self.assertEqual(GreenhouseLimits.from_dict({}), limits)
        self.assertEqual(GreenhouseLimits.from_dict(None), limits)

    def test_partial_custom_limits_merge_with_defaults(self):
        limits = GreenhouseLimits.from_dict({"temperature_min_c": 10})
        self.assertEqual(limits.temperature_min_c, 10.0)
        self.assertEqual(limits.temperature_max_c, 35.0)
        self.assertEqual(limits.soil_moisture_min_pct, 25.0)

    def test_invalid_limits_are_rejected_cleanly(self):
        bad = [
            {"temperature_min_c": True},
            {"temperature_max_c": "hot"},
            {"temperature_min_c": float("nan")},
            {"temperature_max_c": float("inf")},
            {"temperature_min_c": -41},
            {"temperature_max_c": 71},
            {"temperature_min_c": 20, "temperature_max_c": 20},
            {"temperature_min_c": 30, "temperature_max_c": 10},
            {"humidity_min_pct": -1},
            {"humidity_max_pct": 101},
            {"humidity_min_pct": 80, "humidity_max_pct": 80},
            {"humidity_min_pct": 90, "humidity_max_pct": 20},
            {"soil_moisture_min_pct": -0.1},
            {"soil_moisture_min_pct": 100.1},
            {"soil_moisture_min_pct": False},
            {"water_min_pct": 101},
            {"water_min_pct": -1},
            {"water_min_pct": float("nan")},
            {"water_min_pct": True},
            {"unknown_field": 1},
            ["temperature_min_c", 5],
            "not-a-mapping",
        ]
        for data in bad:
            with self.subTest(data=data):
                with self.assertRaises(GreenhouseError):
                    GreenhouseLimits.from_dict(data)
        with self.assertRaises(GreenhouseError):
            GreenhouseLimits(temperature_min_c=40, temperature_max_c=30)
        with self.assertRaises(GreenhouseError):
            GreenhouseLimits(soil_moisture_min_pct=float("inf"))

    def test_unknown_limit_names_with_surrogates_fail_safely(self):
        with self.assertRaises(GreenhouseError) as caught:
            GreenhouseLimits.from_dict({"\ud800": 1})
        str(caught.exception).encode("utf-8")
        self.assertIn("unknown limit", str(caught.exception))


class GreenhouseEvaluationTests(unittest.TestCase):
    def test_normal_readings_are_ok_and_report_is_advice_only(self):
        report = evaluate_greenhouse(good_readings(), now=NOW)
        self.assertEqual(report["status"], "ok")
        self.assertFalse(report["fail_safe"])
        self.assertTrue(report["local_only"])
        self.assertFalse(report["actuation_allowed"])
        self.assertFalse(report["automatic_control"])
        self.assertEqual(report["actions"], [])
        self.assertEqual(report["created"], NOW)
        self.assertEqual(report["max_age_seconds"], DEFAULT_MAX_AGE_SECONDS)
        for name in ("temperature_c", "humidity_pct", "soil_moisture_pct"):
            sensor = report["sensors"][name]
            self.assertEqual(sensor["status"], "ok")
            self.assertTrue(sensor["critical"])
            self.assertIsNotNone(sensor["value"])
            self.assertEqual(sensor["age_seconds"], 0.0)
        water = report["sensors"]["water_level_pct"]
        self.assertEqual(water["status"], "missing")
        self.assertFalse(water["critical"])
        self.assertIn("optional water sensor is not configured", water["advice"])
        # Only fixed, plain fields; the report is UTF-8 safe JSON.
        json.dumps(report).encode("utf-8")

    def test_low_and_high_temperature_advice(self):
        readings = good_readings()
        readings["temperature_c"] = {"value": 2.0, "at": NOW}
        report = evaluate_greenhouse(readings, now=NOW)
        self.assertEqual(report["status"], "needs_attention")
        self.assertFalse(report["fail_safe"])
        self.assertEqual(report["sensors"]["temperature_c"]["status"], "low")
        self.assertIn("heat", report["actions"])
        self.assertIn("below the configured minimum", report["sensors"]["temperature_c"]["advice"])

        readings["temperature_c"] = {"value": 41.0, "at": NOW}
        report = evaluate_greenhouse(readings, now=NOW)
        self.assertEqual(report["sensors"]["temperature_c"]["status"], "high")
        self.assertIn("ventilate", report["actions"])
        self.assertFalse(report["fail_safe"])

    def test_humidity_soil_and_reservoir_advice(self):
        readings = good_readings()
        readings["humidity_pct"] = {"value": 90.0, "at": NOW}
        report = evaluate_greenhouse(readings, now=NOW)
        self.assertEqual(report["sensors"]["humidity_pct"]["status"], "high")
        self.assertIn("ventilate", report["actions"])

        readings = good_readings()
        readings["humidity_pct"] = {"value": 10.0, "at": NOW}
        report = evaluate_greenhouse(readings, now=NOW)
        self.assertEqual(report["sensors"]["humidity_pct"]["status"], "low")
        self.assertIn("humidify", report["actions"])

        readings = good_readings()
        readings["soil_moisture_pct"] = {"value": 10.0, "at": NOW}
        report = evaluate_greenhouse(readings, now=NOW)
        self.assertEqual(report["sensors"]["soil_moisture_pct"]["status"], "low")
        self.assertIn("water", report["actions"])

        readings = good_readings()
        readings["water_level_pct"] = {"value": 5.0, "at": NOW}
        limits = {"water_min_pct": 20.0}
        report = evaluate_greenhouse(readings, limits=limits, now=NOW)
        self.assertEqual(report["sensors"]["water_level_pct"]["status"], "low")
        self.assertTrue(report["sensors"]["water_level_pct"]["critical"])
        self.assertIn("refill_reservoir", report["actions"])
        self.assertFalse(report["fail_safe"])
        self.assertEqual(report["status"], "needs_attention")

        readings["water_level_pct"] = {"value": 50.0, "at": NOW}
        report = evaluate_greenhouse(readings, limits=limits, now=NOW)
        self.assertEqual(report["sensors"]["water_level_pct"]["status"], "ok")
        self.assertEqual(report["status"], "ok")

    def test_scalar_readings_and_objects_without_timestamps_are_accepted(self):
        report = evaluate_greenhouse(
            {"temperature_c": 20, "humidity_pct": 50, "soil_moisture_pct": 35},
            now=NOW,
        )
        self.assertEqual(report["status"], "ok")
        sensor = report["sensors"]["temperature_c"]
        self.assertIsNone(sensor["at"])
        self.assertIsNone(sensor["age_seconds"])
        self.assertEqual(sensor["value"], 20.0)

    def test_missing_stale_or_invalid_critical_readings_fail_safe(self):
        cases = [
            ("temperature missing", {}, "temperature_c", "missing"),
            (
                "humidity stale",
                {
                    "temperature_c": {"value": 20, "at": NOW},
                    "humidity_pct": {"value": 50, "at": NOW - 901},
                    "soil_moisture_pct": {"value": 40, "at": NOW},
                },
                "humidity_pct",
                "stale",
            ),
            (
                "soil string",
                {
                    "temperature_c": {"value": 20, "at": NOW},
                    "humidity_pct": {"value": 50, "at": NOW},
                    "soil_moisture_pct": "wet",
                },
                "soil_moisture_pct",
                "invalid",
            ),
            (
                "temperature nan",
                {
                    "temperature_c": float("nan"),
                    "humidity_pct": 50,
                    "soil_moisture_pct": 40,
                },
                "temperature_c",
                "invalid",
            ),
            (
                "humidity bool",
                {"temperature_c": 20, "humidity_pct": True, "soil_moisture_pct": 40},
                "humidity_pct",
                "invalid",
            ),
            (
                "soil out of range",
                {"temperature_c": 20, "humidity_pct": 50, "soil_moisture_pct": 101},
                "soil_moisture_pct",
                "invalid",
            ),
        ]
        for label, readings, sensor_name, expected in cases:
            with self.subTest(label=label):
                report = evaluate_greenhouse(readings, now=NOW)
                self.assertTrue(report["fail_safe"])
                self.assertEqual(report["status"], "fail_safe")
                self.assertFalse(report["actuation_allowed"])
                self.assertFalse(report["automatic_control"])
                self.assertEqual(report["sensors"][sensor_name]["status"], expected)
                self.assertTrue(report["sensors"][sensor_name]["critical"])
                self.assertIn("inspect_sensor", report["actions"])
                self.assertIn("hold", report["actions"])
                self.assertIn(FAIL_SAFE_INSTRUCTION, " ".join(report["instructions"]))
                self.assertIn(FAIL_SAFE_INSTRUCTION, report["sensors"][sensor_name]["advice"])

    def test_missing_water_sensor_is_fail_safe_only_when_configured(self):
        report = evaluate_greenhouse(good_readings(), now=NOW)
        self.assertFalse(report["fail_safe"])
        self.assertFalse(report["sensors"]["water_level_pct"]["critical"])

        report = evaluate_greenhouse(
            good_readings(), limits={"water_min_pct": 15.0}, now=NOW
        )
        self.assertTrue(report["fail_safe"])
        self.assertEqual(report["status"], "fail_safe")
        self.assertEqual(report["sensors"]["water_level_pct"]["status"], "missing")
        self.assertTrue(report["sensors"]["water_level_pct"]["critical"])
        self.assertIn(FAIL_SAFE_INSTRUCTION, " ".join(report["instructions"]))
        self.assertIn("inspect_sensor", report["actions"])
        self.assertIn("hold", report["actions"])

    def test_optional_water_problem_is_not_critical_without_a_limit(self):
        readings = good_readings()
        readings["water_level_pct"] = {"value": 10.0, "at": NOW - 5000}
        report = evaluate_greenhouse(readings, now=NOW)
        self.assertEqual(report["sensors"]["water_level_pct"]["status"], "stale")
        self.assertFalse(report["sensors"]["water_level_pct"]["critical"])
        self.assertFalse(report["fail_safe"])
        self.assertEqual(report["status"], "needs_attention")
        self.assertIn("inspect_sensor", report["actions"])

        readings["water_level_pct"] = "bad"
        report = evaluate_greenhouse(readings, now=NOW)
        self.assertEqual(report["sensors"]["water_level_pct"]["status"], "invalid")
        self.assertFalse(report["fail_safe"])

    def test_reading_age_boundaries_and_future_timestamps(self):
        readings = good_readings()
        readings["temperature_c"] = {"value": 20.0, "at": NOW - 900.0}
        report = evaluate_greenhouse(readings, now=NOW)
        self.assertEqual(report["sensors"]["temperature_c"]["status"], "ok")
        self.assertEqual(report["sensors"]["temperature_c"]["age_seconds"], 900.0)

        readings["temperature_c"] = {"value": 20.0, "at": NOW - 900.5}
        report = evaluate_greenhouse(readings, now=NOW)
        self.assertEqual(report["sensors"]["temperature_c"]["status"], "stale")
        self.assertTrue(report["fail_safe"])

        readings["temperature_c"] = {"value": 20.0, "at": NOW + 299.0}
        report = evaluate_greenhouse(readings, now=NOW)
        self.assertEqual(report["sensors"]["temperature_c"]["status"], "ok")
        self.assertEqual(report["sensors"]["temperature_c"]["age_seconds"], 0.0)

        readings["temperature_c"] = {"value": 20.0, "at": NOW + 301.0}
        report = evaluate_greenhouse(readings, now=NOW)
        self.assertEqual(report["sensors"]["temperature_c"]["status"], "invalid")
        self.assertTrue(report["fail_safe"])

    def test_invalid_reading_shapes_and_timestamps_do_not_crash(self):
        bad_values = [
            None,
            [],
            {},
            {"value": "22"},
            {"value": True},
            {"value": 22, "at": True},
            {"value": 22, "at": "yesterday"},
            {"value": 22, "at": -5},
            {"value": 22, "at": float("nan")},
            {"value": 22, "at": float("inf")},
            {"value": 1000},
            -200,
        ]
        for raw in bad_values:
            with self.subTest(raw=raw):
                readings = good_readings()
                readings["temperature_c"] = raw
                report = evaluate_greenhouse(readings, now=NOW)
                self.assertEqual(report["sensors"]["temperature_c"]["status"], "invalid")
                self.assertTrue(report["fail_safe"])
                self.assertFalse(report["actuation_allowed"])
                json.dumps(report).encode("utf-8")
        with self.assertRaises(GreenhouseError):
            evaluate_greenhouse([], now=NOW)
        with self.assertRaises(GreenhouseError):
            evaluate_greenhouse(None, now=NOW)
        with self.assertRaises(GreenhouseError):
            evaluate_greenhouse("readings", now=NOW)

    def test_custom_max_age_and_limit_validation(self):
        readings = good_readings()
        readings["temperature_c"] = {"value": 20.0, "at": NOW - 61}
        self.assertEqual(
            evaluate_greenhouse(readings, max_age_seconds=60, now=NOW)["sensors"][
                "temperature_c"
            ]["status"],
            "stale",
        )
        self.assertEqual(
            evaluate_greenhouse(readings, max_age_seconds=120, now=NOW)["sensors"][
                "temperature_c"
            ]["status"],
            "ok",
        )
        for bad in (0, -1, True, "900", float("nan"), float("inf"), MAX_AGE_SECONDS_LIMIT + 1):
            with self.subTest(bad=bad):
                with self.assertRaises(GreenhouseError):
                    evaluate_greenhouse(good_readings(), max_age_seconds=bad, now=NOW)

    def test_now_and_limits_inputs_are_validated(self):
        for bad_now in (0, -1, True, "1000", float("nan"), float("inf")):
            with self.subTest(bad_now=bad_now):
                with self.assertRaises(GreenhouseError):
                    evaluate_greenhouse(good_readings(), now=bad_now)
        with self.assertRaises(GreenhouseError):
            evaluate_greenhouse(good_readings(), limits=["not", "limits"], now=NOW)
        with self.assertRaises(GreenhouseError):
            evaluate_greenhouse(good_readings(), limits={"temperature_min_c": 99}, now=NOW)

    def test_deterministic_with_explicit_now(self):
        first = evaluate_greenhouse(good_readings(), now=NOW)
        second = evaluate_greenhouse(good_readings(), now=NOW)
        self.assertEqual(first, second)
        self.assertEqual(first["created"], NOW)

    def test_lone_surrogate_reading_is_invalid_not_a_crash(self):
        readings = good_readings()
        readings["temperature_c"] = "22 \ud800 C"
        report = evaluate_greenhouse(readings, now=NOW)
        self.assertEqual(report["sensors"]["temperature_c"]["status"], "invalid")
        self.assertTrue(report["fail_safe"])
        json.dumps(report).encode("utf-8")
        lines = describe_report(report)
        "\n".join(lines).encode("utf-8")
        self.assertIn(FAIL_SAFE_INSTRUCTION, "\n".join(lines))

    def test_module_has_no_network_shell_or_hardware_control_imports(self):
        source = inspect.getsource(greenhouse)
        for forbidden in (
            "import urllib",
            "from urllib",
            "import socket",
            "from socket",
            "import subprocess",
            "from subprocess",
            "import http",
            "from http",
            "os.system",
            "import serial",
            "import requests",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, source)
        self.assertIn("does not control hardware", greenhouse.LOCAL_NOTE)
        self.assertIn("no remote", greenhouse.LOCAL_NOTE.replace("and has ", ""))
        report = evaluate_greenhouse(good_readings(), now=NOW)
        self.assertTrue(report["local_only"])
        self.assertFalse(report["actuation_allowed"])
        self.assertFalse(report["automatic_control"])


class GreenhouseLoadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_load_readings_accepts_scalar_and_object_readings(self):
        path = self.root / "readings.json"
        path.write_text(
            json.dumps(
                {
                    "temperature_c": 21.5,
                    "humidity_pct": {"value": 55, "at": NOW},
                    "soil_moisture_pct": {"value": 40},
                }
            ),
            encoding="utf-8",
        )
        data = load_readings(path)
        self.assertEqual(data["temperature_c"], 21.5)
        report = evaluate_greenhouse(data, now=NOW)
        self.assertEqual(report["status"], "ok")

    def test_load_readings_rejects_bad_files_cleanly(self):
        missing = self.root / "missing.json"
        with self.assertRaises(GreenhouseError):
            load_readings(missing)

        broken = self.root / "broken.json"
        broken.write_text("{not json", encoding="utf-8")
        with self.assertRaises(GreenhouseError):
            load_readings(broken)

        not_object = self.root / "list.json"
        not_object.write_text("[1, 2, 3]", encoding="utf-8")
        with self.assertRaises(GreenhouseError):
            load_readings(not_object)

        bad_utf8 = self.root / "bad-utf8.json"
        bad_utf8.write_bytes(b"\xff\xfe{}")
        with self.assertRaises(GreenhouseError):
            load_readings(bad_utf8)

        huge = self.root / "huge.json"
        huge.write_bytes(b" " * (MAX_READINGS_BYTES + 1))
        with self.assertRaises(GreenhouseError) as caught:
            load_readings(huge)
        self.assertIn("too large", str(caught.exception))

        with self.assertRaises(GreenhouseError):
            load_readings(None)

    def test_load_readings_handles_json_surrogate_escape_cleanly(self):
        path = self.root / "surrogate.json"
        path.write_text(
            '{"temperature_c": "\\ud800", "humidity_pct": 50, "soil_moisture_pct": 40}',
            encoding="utf-8",
        )
        data = load_readings(path)
        report = evaluate_greenhouse(data, now=NOW)
        self.assertEqual(report["sensors"]["temperature_c"]["status"], "invalid")
        self.assertTrue(report["fail_safe"])
        describe_report(report)


class GreenhouseReportTextTests(unittest.TestCase):
    def test_describe_report_plain_lines_for_ok_and_fail_safe(self):
        ok_report = evaluate_greenhouse(good_readings(), now=NOW)
        text = "\n".join(describe_report(ok_report))
        self.assertIn("Greenhouse sensor check", text)
        self.assertIn("status: ok", text)
        self.assertIn("temperature_c: 22 C [ok]", text)
        self.assertIn("actions: none", text)
        self.assertIn("does not control hardware", text)
        self.assertNotIn(FAIL_SAFE_INSTRUCTION, text)

        bad_report = evaluate_greenhouse({"temperature_c": 20}, now=NOW)
        text = "\n".join(describe_report(bad_report))
        self.assertIn("status: fail_safe", text)
        self.assertIn("FAIL-SAFE: " + FAIL_SAFE_INSTRUCTION, text)
        self.assertIn("actions: inspect_sensor, hold", text)
        self.assertIn("humidity_pct: no value [missing]", text)

    def test_describe_report_survives_partial_or_bad_input(self):
        lines = describe_report(None)
        self.assertTrue(lines)
        lines = describe_report({"status": "ok", "sensors": {"temperature_c": {"value": "bad"}}, "actions": [1, None]})
        joined = "\n".join(lines)
        self.assertIn("no value", joined)
        joined.encode("utf-8")


class GreenhouseCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, argv):
        import contextlib
        import io
        from offgrid.cli import main

        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([*argv, "--workspace", str(self.root), "--no-color"])
        return code, out.getvalue(), err.getvalue()

    def test_greenhouse_cli_gives_local_advice_and_never_actuates(self):
        path = self.root / "readings.json"
        path.write_text(
            json.dumps(
                {
                    "temperature_c": 22.0,
                    "humidity_pct": 55.0,
                    "soil_moisture_pct": 40.0,
                }
            ),
            encoding="utf-8",
        )
        code, out, err = self.run_cli(["home", "greenhouse", str(path), "--json"])
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertEqual(report["status"], "ok")
        self.assertTrue(report["local_only"])
        self.assertFalse(report["actuation_allowed"])
        self.assertFalse(report["automatic_control"])

        code, out, err = self.run_cli(["home", "greenhouse", str(path)])
        self.assertEqual(code, 0, err)
        self.assertIn("Greenhouse sensor check", out)
        self.assertIn("never switches hardware", out)

    def test_greenhouse_cli_applies_local_limits_and_fails_safe(self):
        path = self.root / "readings.json"
        path.write_text(
            json.dumps(
                {
                    "temperature_c": 2.0,
                    "humidity_pct": 55.0,
                    "soil_moisture_pct": 40.0,
                }
            ),
            encoding="utf-8",
        )
        limits = self.root / "limits.json"
        limits.write_text(
            json.dumps({"temperature_min_c": 10.0, "temperature_max_c": 30.0}),
            encoding="utf-8",
        )
        code, out, err = self.run_cli(
            [
                "home",
                "greenhouse",
                str(path),
                "--limits",
                str(limits),
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertEqual(report["limits"]["temperature_min_c"], 10.0)
        self.assertEqual(report["sensors"]["temperature_c"]["status"], "low")
        self.assertIn("heat", report["actions"])

        stale = self.root / "stale.json"
        stale.write_text(
            json.dumps(
                {
                    "temperature_c": {"value": 22.0, "at": 1.0},
                    "humidity_pct": {"value": 55.0, "at": 1.0},
                    "soil_moisture_pct": {"value": 40.0, "at": 1.0},
                }
            ),
            encoding="utf-8",
        )
        code, out, err = self.run_cli(["home", "greenhouse", str(stale), "--json"])
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertEqual(report["status"], "fail_safe")
        self.assertTrue(report["fail_safe"])
        self.assertFalse(report["actuation_allowed"])
        self.assertIn(FAIL_SAFE_INSTRUCTION, json.dumps(report))

    def test_greenhouse_cli_rejects_bad_limits_and_usage(self):
        path = self.root / "readings.json"
        path.write_text(
            json.dumps(
                {
                    "temperature_c": 22.0,
                    "humidity_pct": 55.0,
                    "soil_moisture_pct": 40.0,
                }
            ),
            encoding="utf-8",
        )
        limits = self.root / "limits.json"
        limits.write_text(json.dumps({"temperature_min_c": 80.0}), encoding="utf-8")
        code, out, err = self.run_cli(
            ["home", "greenhouse", str(path), "--limits", str(limits)]
        )
        self.assertEqual(code, 2)

        code, out, err = self.run_cli(["home", "greenhouse"])
        self.assertEqual(code, 2)
        self.assertIn("usage: offgrid home greenhouse", out + err)

        code, out, err = self.run_cli(["home", "greenhouse", str(self.root / "nope.json")])
        self.assertEqual(code, 2)
        self.assertIn("greenhouse", (out + err).lower())

if __name__ == "__main__":
    unittest.main()
