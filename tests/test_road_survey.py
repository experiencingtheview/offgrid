"""Local-only road clearance checks: margins, uncertainty, stale input and storage."""

import json
import math
import os
import tempfile
import unittest
from pathlib import Path

from offgrid.road_survey import (
    DEFAULT_MAX_AGE_SECONDS,
    DEFAULT_SAFETY_MARGIN_M,
    DIRECTIONS,
    HONEST_NOTES,
    MAX_INPUT_BYTES,
    SurveyError,
    describe_survey,
    evaluate_survey,
    list_surveys,
    load_readings,
    load_survey,
    save_survey,
)

NOW = 1_800_000_000.0


def readings(**overrides):
    base = {
        "readings": {
            "left": {"clearance_m": 0.90, "uncertainty_m": 0.05},
            "right": {"clearance_m": 0.60, "uncertainty_m": 0.05},
            "top": {"clearance_m": 1.20, "uncertainty_m": 0.10},
        }
    }
    base.update(overrides)
    return base


class RoadSurveyEvaluationTests(unittest.TestCase):
    def test_clear_when_all_margins_are_non_negative(self):
        result = evaluate_survey(
            readings(
                vehicle={"width_m": 2.4, "height_m": 3.1},
                note="  cattle grid bridge  ",
            ),
            now=NOW,
        )
        self.assertEqual(result["version"], 1)
        self.assertEqual(result["verdict"], "clear")
        self.assertTrue(result["advisory"])
        self.assertTrue(result["local_only"])
        self.assertFalse(result["shared"])
        self.assertEqual(result["vehicle"], {"width_m": 2.4, "height_m": 3.1})
        self.assertEqual(result["note"], "cattle grid bridge")
        self.assertEqual(result["safety_margin_m"], DEFAULT_SAFETY_MARGIN_M)
        self.assertEqual(result["max_age_seconds"], DEFAULT_MAX_AGE_SECONDS)
        self.assertEqual(result["unknown_directions"], [])
        self.assertEqual(result["blocked_directions"], [])
        self.assertEqual(result["errors"], [])
        self.assertEqual(list(result["notes"]), list(HONEST_NOTES))

        left = result["directions"]["left"]
        self.assertEqual(left["status"], "clear")
        self.assertAlmostEqual(left["worst_case_m"], 0.85)
        self.assertAlmostEqual(left["margin_m"], 0.70)
        right = result["directions"]["right"]
        self.assertAlmostEqual(right["worst_case_m"], 0.55)
        self.assertAlmostEqual(right["margin_m"], 0.40)
        top = result["directions"]["top"]
        self.assertAlmostEqual(top["worst_case_m"], 1.10)
        self.assertAlmostEqual(top["margin_m"], 0.95)
        json.dumps(result, allow_nan=False)

    def test_uncertainty_lowers_margins_and_can_turn_clear_into_caution(self):
        clear = evaluate_survey(readings(), now=NOW)
        wider = readings()
        wider["readings"]["right"]["uncertainty_m"] = 0.48
        caution = evaluate_survey(wider, now=NOW)
        self.assertEqual(clear["directions"]["right"]["status"], "clear")
        self.assertGreater(
            clear["directions"]["right"]["margin_m"],
            caution["directions"]["right"]["margin_m"],
        )
        self.assertEqual(caution["verdict"], "caution")
        self.assertEqual(caution["directions"]["right"]["status"], "caution")
        self.assertAlmostEqual(caution["directions"]["right"]["worst_case_m"], 0.12)
        self.assertAlmostEqual(caution["directions"]["right"]["margin_m"], -0.03)
        self.assertGreater(caution["directions"]["right"]["worst_case_m"], 0)
        self.assertEqual(caution["directions"]["left"]["status"], "clear")
        self.assertEqual(caution["blocked_directions"], [])

    def test_explicit_safety_margin_can_make_a_clear_reading_caution(self):
        result = evaluate_survey(
            {**readings(), "safety_margin_m": 0.60}, now=NOW
        )
        self.assertEqual(result["verdict"], "caution")
        self.assertEqual(result["directions"]["right"]["status"], "caution")
        self.assertAlmostEqual(result["directions"]["right"]["margin_m"], -0.05)
        self.assertEqual(result["safety_margin_m"], 0.60)

    def test_blocked_when_any_worst_case_clearance_is_zero_or_negative(self):
        zero = readings()
        zero["readings"]["left"] = {"clearance_m": 0.10, "uncertainty_m": 0.10}
        result = evaluate_survey(zero, now=NOW)
        self.assertEqual(result["verdict"], "blocked")
        self.assertEqual(result["directions"]["left"]["status"], "blocked")
        self.assertAlmostEqual(result["directions"]["left"]["worst_case_m"], 0.0)
        self.assertLess(result["directions"]["left"]["margin_m"], 0)
        self.assertEqual(result["blocked_directions"], ["left"])
        self.assertIn("zero or negative", result["directions"]["left"]["reason"])

        negative = readings()
        negative["readings"]["top"] = {"clearance_m": 0.05, "uncertainty_m": 0.20}
        result = evaluate_survey(negative, now=NOW)
        self.assertEqual(result["verdict"], "blocked")
        self.assertEqual(result["directions"]["top"]["status"], "blocked")
        self.assertLess(result["directions"]["top"]["worst_case_m"], 0)
        self.assertEqual(result["blocked_directions"], ["top"])

    def test_unknown_for_missing_or_invalid_readings(self):
        missing = readings()
        del missing["readings"]["right"]
        result = evaluate_survey(missing, now=NOW)
        self.assertEqual(result["verdict"], "unknown")
        self.assertEqual(result["directions"]["right"]["status"], "unknown")
        self.assertIn("missing", result["directions"]["right"]["reason"])
        self.assertEqual(result["unknown_directions"], ["right"])

        for value in (None, [], "text", 12):
            with self.subTest(input=value):
                result = evaluate_survey(value, now=NOW)
                self.assertEqual(result["verdict"], "unknown")
                for direction in DIRECTIONS:
                    self.assertEqual(result["directions"][direction]["status"], "unknown")
                self.assertTrue(result["errors"])

        bad_fields = (
            ("left", {"uncertainty_m": 0.05}),
            ("left", {"clearance_m": 0.90}),
            ("left", {"clearance_m": True, "uncertainty_m": 0.05}),
            ("left", {"clearance_m": "0.90", "uncertainty_m": 0.05}),
            ("left", {"clearance_m": float("nan"), "uncertainty_m": 0.05}),
            ("left", {"clearance_m": float("inf"), "uncertainty_m": 0.05}),
            ("left", {"clearance_m": -0.1, "uncertainty_m": 0.05}),
            ("left", {"clearance_m": 1000.0, "uncertainty_m": 0.05}),
            ("left", {"clearance_m": 0.9, "uncertainty_m": -0.01}),
            ("left", {"clearance_m": 0.9, "uncertainty_m": True}),
            ("left", {"clearance_m": 0.9, "uncertainty_m": float("nan")}),
            ("left", {"clearance_m": 0.9, "uncertainty_m": 100.0}),
            ("left", "not an object"),
            ("left", None),
        )
        for direction, value in bad_fields:
            with self.subTest(direction=direction, value=value):
                data = readings()
                data["readings"][direction] = value
                result = evaluate_survey(data, now=NOW)
                self.assertEqual(result["verdict"], "unknown")
                self.assertEqual(result["directions"][direction]["status"], "unknown")
                self.assertEqual(result["directions"]["right"]["status"], "clear")

        invalid_configs = (
            {"safety_margin_m": -0.1},
            {"safety_margin_m": True},
            {"safety_margin_m": float("nan")},
            {"safety_margin_m": 100.0},
            {"max_age_seconds": 0},
            {"max_age_seconds": -5},
            {"max_age_seconds": float("inf")},
            {"max_age_seconds": True},
            {"captured": 0},
            {"captured": -1},
            {"captured": "yesterday"},
            {"captured": True},
            {"captured": float("nan")},
            {"readings": []},
            {"readings": "bad"},
        )
        for override in invalid_configs:
            with self.subTest(override=override):
                result = evaluate_survey(readings(**override), now=NOW)
                self.assertEqual(result["verdict"], "unknown")
                for direction in DIRECTIONS:
                    self.assertEqual(result["directions"][direction]["status"], "unknown")
                self.assertTrue(result["errors"])

    def test_stale_readings_become_unknown(self):
        fresh = evaluate_survey(
            readings(captured=NOW - 10, max_age_seconds=300), now=NOW
        )
        self.assertEqual(fresh["verdict"], "clear")
        self.assertFalse(fresh["stale"])
        self.assertAlmostEqual(fresh["age_seconds"], 10.0)

        boundary = evaluate_survey(
            readings(captured=NOW - 300, max_age_seconds=300), now=NOW
        )
        self.assertEqual(boundary["verdict"], "clear")

        stale = evaluate_survey(
            readings(captured=NOW - 301, max_age_seconds=300), now=NOW
        )
        self.assertEqual(stale["verdict"], "unknown")
        self.assertTrue(stale["stale"])
        for direction in DIRECTIONS:
            self.assertEqual(stale["directions"][direction]["status"], "unknown")
            self.assertIn("stale", stale["directions"][direction]["reason"])
        self.assertAlmostEqual(stale["directions"]["left"]["worst_case_m"], 0.85)

        default_stale = evaluate_survey(
            readings(captured=NOW - DEFAULT_MAX_AGE_SECONDS - 1), now=NOW
        )
        self.assertEqual(default_stale["verdict"], "unknown")
        self.assertTrue(default_stale["stale"])

        future = evaluate_survey(readings(captured=NOW + 3600), now=NOW)
        self.assertEqual(future["verdict"], "unknown")
        self.assertTrue(future["stale"])
        self.assertIn("future", future["directions"]["left"]["reason"])

    def test_blocked_is_not_reported_as_pass_when_another_direction_is_unknown(self):
        data = readings()
        data["readings"]["left"] = {"clearance_m": 0.05, "uncertainty_m": 0.10}
        data["readings"]["top"] = {"clearance_m": float("nan"), "uncertainty_m": 0.1}
        result = evaluate_survey(data, now=NOW)
        self.assertEqual(result["verdict"], "unknown")
        self.assertEqual(result["blocked_directions"], ["left"])
        self.assertIn("left", result["blocked_directions"])

    def test_surrogate_and_odd_text_fields_are_sanitized(self):
        data = readings(note="bad \ud800 note", vehicle={"width_m": True, "height_m": 3.1})
        data["readings"]["left"]["extra\ud800"] = "ignored"
        result = evaluate_survey(data, now=NOW)
        self.assertEqual(result["verdict"], "clear")
        self.assertNotIn("\ud800", result["note"])
        self.assertEqual(result["vehicle"], {"width_m": None, "height_m": 3.1})
        self.assertTrue(any("vehicle.width_m" in item for item in result["errors"]))
        json.dumps(result, allow_nan=False)
        text = "\n".join(describe_survey(result))
        self.assertNotIn("\ud800", text)

        surrogate_number = readings()
        surrogate_number["readings"]["left"]["clearance_m"] = "1.0\ud800"
        result = evaluate_survey(surrogate_number, now=NOW)
        self.assertEqual(result["verdict"], "unknown")
        self.assertEqual(result["directions"]["left"]["status"], "unknown")

    def test_vehicle_bad_metadata_does_not_change_clear_verdict(self):
        for vehicle in (None, "van", [], {"width_m": -1}, {"height_m": 1e9}):
            with self.subTest(vehicle=vehicle):
                data = readings(vehicle=vehicle)
                result = evaluate_survey(data, now=NOW)
                self.assertEqual(result["verdict"], "clear")
                self.assertEqual(result["vehicle"], {"width_m": None, "height_m": None})
                if vehicle is not None:
                    self.assertTrue(result["errors"])

    def test_describe_shows_uncertainty_margins_and_honest_limits(self):
        lines = describe_survey(evaluate_survey(readings(), now=NOW))
        joined = "\n".join(lines)
        self.assertIn("verdict: CLEAR", joined)
        self.assertIn("measured 0.90 m", joined)
        self.assertIn("uncertainty +/-0.05 m", joined)
        self.assertIn("worst case 0.85 m", joined)
        self.assertIn("margin +0.70 m", joined)
        self.assertIn("driver makes the final decision", joined.lower())
        self.assertIn("not a guarantee", joined.lower())
        self.assertIn("local only", joined.lower())
        self.assertNotIn("\ud800", "\n".join(describe_survey("not a report")))

    def test_describe_handles_malformed_report_without_crashing(self):
        for bad in (
            None,
            42,
            {},
            {"verdict": "weird"},
            {"verdict": "unknown", "directions": "bad"},
            {"verdict": "clear", "directions": {"left": {"status": "clear", "clearance_m": float("nan")}}},
        ):
            with self.subTest(bad=bad):
                lines = describe_survey(bad)
                self.assertTrue(lines)
                self.assertIsInstance(lines, list)


class RoadSurveyFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.directory = self.root / ".offgrid" / "road_survey"
        self.clear = evaluate_survey(readings(), now=NOW)

    def test_load_readings_parses_valid_json_and_rejects_bad_files(self):
        good = self.root / "readings.json"
        good.write_text(json.dumps(readings()), encoding="utf-8")
        data = load_readings(good)
        self.assertIsInstance(data, dict)
        self.assertIn("left", data["readings"])

        malformed = self.root / "broken.json"
        malformed.write_text("{not json", encoding="utf-8")
        with self.assertRaises(SurveyError):
            load_readings(malformed)

        array = self.root / "array.json"
        array.write_text("[1, 2, 3]", encoding="utf-8")
        with self.assertRaises(SurveyError):
            load_readings(array)

        with self.assertRaises(SurveyError):
            load_readings(self.root / "missing.json")
        with self.assertRaises(SurveyError):
            load_readings(self.root)

        invalid_utf8 = self.root / "binary.json"
        invalid_utf8.write_bytes(b"\xff\xfe{}")
        with self.assertRaises(SurveyError):
            load_readings(invalid_utf8)

        huge = self.root / "huge.json"
        huge.write_text("{" + " " * (MAX_INPUT_BYTES + 10) + "}", encoding="utf-8")
        with self.assertRaises(SurveyError):
            load_readings(huge)

    def test_load_readings_allows_escaped_surrogate_json_without_crashing(self):
        path = self.root / "surrogate.json"
        path.write_text(
            '{"readings": {"left": {"clearance_m": 0.9, "uncertainty_m": 0.05},'
            ' "right": {"clearance_m": 0.6, "uncertainty_m": 0.05},'
            ' "top": {"clearance_m": 1.2, "uncertainty_m": 0.1}},'
            ' "note": "bad \\ud800 note"}',
            encoding="utf-8",
        )
        result = evaluate_survey(load_readings(path), now=NOW)
        self.assertEqual(result["verdict"], "clear")
        self.assertNotIn("\ud800", result["note"])

    def test_save_survey_is_private_atomic_and_round_trips(self):
        path = save_survey(self.clear, self.directory, now=NOW)
        self.assertTrue(path.is_file())
        self.assertEqual(path.parent, self.directory)
        self.assertTrue(path.name.startswith("survey-"))
        self.assertTrue(path.name.endswith(".json"))
        if os.name == "posix":
            self.assertEqual(self.directory.stat().st_mode & 0o777, 0o700)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        loaded = load_survey(path)
        self.assertEqual(loaded["verdict"], "clear")
        self.assertTrue(loaded["local_only"])
        self.assertFalse(loaded["shared"])
        self.assertAlmostEqual(loaded["directions"]["left"]["margin_m"], 0.70)
        self.assertEqual(loaded["notes"], list(HONEST_NOTES))
        # No temporary files are left behind.
        self.assertEqual(
            [item.name for item in self.directory.iterdir() if item.name.startswith(".")],
            [],
        )

    def test_multiple_saves_have_distinct_names_and_listing_is_bounded(self):
        first = save_survey(self.clear, self.directory, now=NOW)
        second = save_survey(self.clear, self.directory, now=NOW + 1)
        self.assertNotEqual(first, second)
        listed = list_surveys(self.directory)
        self.assertEqual(len(listed), 2)
        self.assertEqual(listed[0]["name"], second.name)
        self.assertEqual(listed[0]["survey"]["verdict"], "clear")
        self.assertIn("path", listed[0])
        self.assertIn("modified", listed[0])
        self.assertEqual(len(list_surveys(self.directory, limit=1)), 1)
        self.assertEqual(len(list_surveys(self.directory, limit=True)), 2)
        self.assertEqual(len(list_surveys(self.directory, limit="bad")), 2)

        corrupt = self.directory / "survey-corrupt.json"
        corrupt.write_text("{broken", encoding="utf-8")
        self.assertEqual(len(list_surveys(self.directory)), 2)
        self.assertEqual(len(list_surveys(self.directory, limit=1000)), 2)

    def test_read_only_queries_never_create_directory_or_files(self):
        self.assertFalse(self.directory.exists())
        self.assertEqual(list_surveys(self.directory), [])
        self.assertFalse(self.directory.exists())
        self.assertFalse(self.directory.parent.exists())
        with self.assertRaises(SurveyError):
            load_survey(self.directory / "survey-missing.json")
        self.assertFalse(self.directory.exists())

    def test_save_refuses_symlinked_directory_and_non_directory(self):
        real = self.root / "real"
        real.mkdir()
        link = self.root / "link"
        link.symlink_to(real, target_is_directory=True)
        with self.assertRaises(SurveyError):
            save_survey(self.clear, link, now=NOW)
        self.assertEqual(list(real.iterdir()), [])

        plain_file = self.root / "not_a_dir"
        plain_file.write_text("x", encoding="utf-8")
        with self.assertRaises(SurveyError):
            save_survey(self.clear, plain_file, now=NOW)

        with self.assertRaises(SurveyError):
            list_surveys(link)

    def test_symlinked_survey_files_are_refused_on_load_and_skipped_in_listing(self):
        path = save_survey(self.clear, self.directory, now=NOW)
        link = self.directory / "survey-symlink.json"
        link.symlink_to(path)
        with self.assertRaises(SurveyError):
            load_survey(link)
        listed = list_surveys(self.directory)
        self.assertEqual([item["name"] for item in listed], [path.name])

        readings_link = self.root / "readings-link.json"
        readings_link.symlink_to(path)
        with self.assertRaises(SurveyError):
            load_readings(readings_link)

    def test_save_refuses_shared_or_nonlocal_or_malformed_reports(self):
        shared = dict(self.clear)
        shared["shared"] = True
        with self.assertRaises(SurveyError):
            save_survey(shared, self.directory, now=NOW)
        remote = dict(self.clear)
        remote["local_only"] = False
        with self.assertRaises(SurveyError):
            save_survey(remote, self.directory, now=NOW)
        bad_verdict = dict(self.clear)
        bad_verdict["verdict"] = "probably fine"
        with self.assertRaises(SurveyError):
            save_survey(bad_verdict, self.directory, now=NOW)
        with self.assertRaises(SurveyError):
            save_survey("not a report", self.directory, now=NOW)
        self.assertFalse(self.directory.exists())

    def test_save_sanitizes_surrogates_and_refuses_non_finite_payloads(self):
        dirty = json.loads(json.dumps(self.clear))
        dirty["note"] = "bad \ud800 note"
        path = save_survey(dirty, self.directory, now=NOW)
        raw = path.read_text(encoding="utf-8")
        self.assertIn("bad", raw)
        self.assertEqual(load_survey(path)["note"], "bad \ud800 note")

        non_finite = json.loads(json.dumps(self.clear))
        non_finite["directions"]["left"]["margin_m"] = float("nan")
        with self.assertRaises(SurveyError):
            save_survey(non_finite, self.directory, now=NOW)

    def test_no_network_or_hardware_calls_are_imported(self):
        source = Path("offgrid/road_survey.py").read_text(encoding="utf-8")
        for forbidden in ("import socket", "import urllib", "import http", "subprocess", "ctypes"):
            self.assertNotIn(forbidden, source)


class RoadSurveyCliTests(unittest.TestCase):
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
            code = main(
                [*argv, "--workspace", str(self.root), "--no-color"]
            )
        return code, out.getvalue(), err.getvalue()

    def write_readings(self, payload):
        path = self.root / "readings.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def test_survey_cli_evaluates_saves_privately_and_lists(self):
        clear = readings()
        path = self.write_readings(clear)
        code, out, err = self.run_cli(
            ["home", "survey", str(path), "--save", "--json"]
        )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["verdict"], "clear")
        self.assertTrue(payload["local_only"])
        self.assertFalse(payload["shared"])
        saved = Path(payload["saved_to"])
        self.assertTrue(saved.is_file())
        self.assertEqual(saved.parent, self.root / ".offgrid" / "road_survey")
        self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
        self.assertEqual(saved.parent.stat().st_mode & 0o777, 0o700)

        code, out, err = self.run_cli(["home", "survey", "list"])
        self.assertEqual(code, 0, err)
        self.assertIn("Saved local road surveys", out)
        self.assertIn("verdict=clear", out)
        self.assertIn("local only", out)

        code, out, err = self.run_cli(["home", "survey", "list", "--json"])
        self.assertEqual(code, 0, err)
        listed = json.loads(out)
        self.assertEqual(listed["count"], 1)
        self.assertTrue(listed["local_only"])

    def test_survey_cli_reports_bad_input_cleanly_and_does_not_save_by_default(self):
        payload = readings()
        payload["readings"]["right"] = {"clearance_m": 0.30, "uncertainty_m": 0.35}
        path = self.write_readings(payload)
        code, out, err = self.run_cli(["home", "survey", str(path)])
        self.assertEqual(code, 0, err)
        self.assertIn("BLOCKED", out)
        self.assertIn("not saved", out)
        self.assertFalse((self.root / ".offgrid" / "road_survey").exists())

        code, out, err = self.run_cli(["home", "survey"])
        self.assertEqual(code, 2)
        self.assertIn("usage: offgrid home survey", out + err)

        missing = self.root / "missing.json"
        code, out, err = self.run_cli(["home", "survey", str(missing)])
        self.assertEqual(code, 2)
        self.assertIn("road survey", (out + err).lower())

    def test_survey_list_without_storage_is_read_only(self):
        code, out, err = self.run_cli(["home", "survey", "list", "--json"])
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["surveys"], [])
        self.assertTrue(payload["local_only"])
        self.assertFalse((self.root / ".offgrid" / "road_survey").exists())

if __name__ == "__main__":
    unittest.main()
