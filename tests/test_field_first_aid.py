"""Tests for the hands-free first aid voice coach (field_first_aid)."""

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

from offgrid import field_first_aid, field_log, field_sources
from offgrid.field_first_aid import (
    DISCLAIMER,
    SCENARIO_IDS,
    FirstAidCoach,
    FirstAidError,
    get_scenario,
    scenarios,
)


class FirstAidScenarioTests(unittest.TestCase):
    def test_fixed_scenarios_exist(self) -> None:
        for name in (
            "bleeding",
            "choking",
            "cpr",
            "poisoning",
            "seizure",
            "hypothermia",
            "frostbite",
        ):
            self.assertIn(name, SCENARIO_IDS)
            data = get_scenario(name)
            self.assertEqual(data["id"], name)
        self.assertEqual(len(SCENARIO_IDS), len(set(SCENARIO_IDS)))
        self.assertGreaterEqual(len(SCENARIO_IDS), 7)
        listed = {row["id"] for row in scenarios()}
        self.assertEqual(listed, set(SCENARIO_IDS))

    def test_unknown_scenario_is_plain_error(self) -> None:
        with self.assertRaises(FirstAidError) as ctx:
            get_scenario("diagnose-me")
        self.assertIn("unknown first aid scenario", str(ctx.exception).lower())

    def test_every_scenario_is_complete_and_sourced(self) -> None:
        for name in SCENARIO_IDS:
            with self.subTest(scenario=name):
                data = get_scenario(name)
                self.assertTrue(data["title"])
                self.assertTrue(data["recognize"])
                self.assertTrue(data["steps"])
                self.assertTrue(data["call_first"])
                self.assertIn("call local emergency services first", data["call_first"].lower())
                self.assertTrue(data["stop_and_get_help"])
                self.assertTrue(data["sources"])
                self.assertTrue(data["disclaimer"])
                self.assertIn("not a substitute", data["disclaimer"].lower())
                self.assertIn("never diagnoses", data["disclaimer"].lower())
                for step in data["steps"]:
                    self.assertTrue(step["text"])
                    self.assertTrue(step["source_ids"], step["text"])
                    self.assertTrue(step["sources"], step["text"])
                    for row in step["sources"]:
                        self.assertIn(row["id"], field_first_aid.SOURCE_IDS)
                        host = row["url"].split("/")[2].lower()
                        self.assertTrue(
                            any(host == allowed or host.endswith("." + allowed) for allowed in field_sources.OFFICIAL_HOSTS),
                            row["url"],
                        )
                        self.assertTrue(row["publisher"].strip())
                        self.assertTrue(row["title"].strip())
                        self.assertTrue(row["supports"].strip())
                # No drug doses in the voice steps.
                joined = " ".join(step["text"] for step in data["steps"]).lower()
                self.assertIsNone(re.search(r"\b\d+\s*(mg|ml|milligrams?|milliliters?)\b", joined))

    def test_call_first_is_always_present_and_says_call_services(self) -> None:
        for name in SCENARIO_IDS:
            data = get_scenario(name)
            self.assertIn(
                "call local emergency services first",
                data["call_first"].lower(),
                name,
            )
            self.assertTrue(data["steps"][0]["text"].strip(), name)

    def test_all_sources_resolve(self) -> None:
        rows = field_first_aid.all_sources()
        self.assertTrue(rows)
        self.assertEqual(len({row["id"] for row in rows}), len(field_first_aid.SOURCE_IDS))


class FirstAidCoachTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_step_navigation_with_fake_speaker(self) -> None:
        spoken = []

        def fake_speaker(text):
            spoken.append(text)
            return True, "spoken"

        coach = FirstAidCoach(self.root, speaker=fake_speaker)
        start = coach.start("cpr")
        self.assertEqual(start["step_index"], 0)
        self.assertTrue(start["spoken"])
        self.assertIn("Call 911", start["text"])
        second = coach.next()
        self.assertEqual(second["step_index"], 1)
        third = coach.next()
        self.assertEqual(third["step_index"], 2)
        back = coach.previous()
        self.assertEqual(back["step_index"], 1)
        again = coach.repeat()
        self.assertEqual(again["step_index"], 1)
        self.assertTrue(again["repeated"])
        self.assertEqual(len(spoken), 5)
        self.assertIn("Call 911", spoken[0])
        # At the end it stays on the last step.
        coach.start("bleeding", speak=False)
        for _ in range(20):
            last = coach.next(speak=False)
        self.assertTrue(last["at_end"])
        self.assertEqual(last["step_index"], last["total_steps"] - 1)

    def test_session_persists_across_instances(self) -> None:
        coach = FirstAidCoach(self.root, speaker=lambda text: (True, "ok"))
        coach.start("seizure")
        coach.next()
        status = FirstAidCoach(self.root).status()
        self.assertTrue(status["active"])
        self.assertEqual(status["scenario_id"], "seizure")
        self.assertEqual(status["step_index"], 1)
        self.assertEqual(status["step_number"], 2)
        resumed = FirstAidCoach(self.root, speaker=lambda text: (True, "ok"))
        repeated = resumed.repeat(speak=False)
        self.assertEqual(repeated["step_index"], 1)
        self.assertIn("Remove anything near them", repeated["text"])

    def test_stop_clears_session(self) -> None:
        coach = FirstAidCoach(self.root, speaker=lambda text: (True, "ok"))
        coach.start("bleeding", speak=False)
        stopped = coach.stop()
        self.assertFalse(stopped["active"])
        with self.assertRaises(FirstAidError):
            coach.next(speak=False)
        self.assertFalse(coach.status()["active"])

    def test_no_engine_is_honest_but_text_still_returns(self) -> None:
        coach = FirstAidCoach(
            self.root,
            speaker=lambda text: (False, "No local voice engine is installed."),
        )
        result = coach.start("frostbite")
        self.assertFalse(result["spoken"])
        self.assertIn("No local voice engine", result["speaker_message"])
        self.assertIn("Get indoors", result["text"])
        self.assertTrue(result["call_first"])

    def test_default_speaker_failure_is_plain(self) -> None:
        with mock.patch.object(
            FirstAidCoach,
            "_default_speak",
            return_value=(False, "No local voice engine is installed."),
        ):
            coach = FirstAidCoach(self.root)
            result = coach.start("choking")
        self.assertFalse(result["spoken"])
        self.assertIn("No local voice engine", result["speaker_message"])
        self.assertTrue(result["text"])

    def test_listener_navigation_and_emergency(self) -> None:
        spoken = []

        coach = FirstAidCoach(
            self.root,
            speaker=lambda text: (spoken.append(text) or (True, "spoken")),
            listener=lambda seconds=None: (True, "next", ""),
        )
        coach.start("bleeding", speak=False)
        moved = coach.listen_once(3.0)
        self.assertTrue(moved["ok"])
        self.assertEqual(moved["command"], "next")
        self.assertEqual(moved["step_index"], 1)
        self.assertIn("Rinse", moved["text"])
        # previous/back
        coach.listener = lambda: (True, "go back", "")
        back = coach.listen_once(3.0)
        self.assertEqual(back["command"], "previous")
        self.assertEqual(back["step_index"], 0)
        # repeat
        coach.listener = lambda: (True, "say again", "")
        again = coach.listen_once(3.0)
        self.assertEqual(again["command"], "repeat")
        self.assertEqual(again["step_index"], 0)
        # emergency
        coach.listener = lambda seconds=8.0: (True, "call 911", "")
        emergency = coach.listen_once(3.0)
        self.assertTrue(emergency["ok"])
        self.assertEqual(emergency["command"], "emergency")
        self.assertIn("Call local emergency services first", emergency["text"])
        # unknown phrase
        coach.listener = lambda seconds=8.0: (True, "banana", "")
        unknown = coach.listen_once(3.0)
        self.assertFalse(unknown["ok"])
        self.assertIn("did not understand", unknown["message"].lower())
        # stop
        coach.listener = lambda seconds=8.0: (True, "stop", "")
        stopped = coach.listen_once(3.0)
        self.assertTrue(stopped["ok"])
        self.assertEqual(stopped["command"], "stop")
        self.assertFalse(coach.status()["active"])
        self.assertTrue(spoken)

    def test_listener_without_engine_is_honest(self) -> None:
        with mock.patch.object(
            FirstAidCoach,
            "_default_listen",
            return_value=(False, "", "no offline microphone recognizer found"),
        ):
            coach = FirstAidCoach(self.root)
            result = coach.listen_once(1.0)
        self.assertFalse(result["ok"])
        self.assertIn("no offline microphone recognizer", result["message"])

    def test_no_network_imports(self) -> None:
        source = Path(field_first_aid.__file__).read_text(encoding="utf-8")
        for needle in ("import requests", "import urllib", "import socket", "import http.client", "from urllib"):
            self.assertNotIn(needle, source)

    def test_action_is_logged_without_sensitive_claim(self) -> None:
        coach = FirstAidCoach(self.root, speaker=lambda text: (True, "ok"))
        coach.start("cpr", speak=False)
        entries = field_log.recent(self.root, 10)
        self.assertTrue(any("Started first aid steps" in entry["title"] for entry in entries))


class FirstAidCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.parser = argparse.ArgumentParser()
        field_first_aid.add_arguments(self.parser)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _run(self, argv):
        args = self.parser.parse_args(list(argv) + ["--workspace", str(self.root)])
        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = field_first_aid.handle_cli(args)
        return code, out.getvalue(), err.getvalue()

    def test_cli_list_and_sources(self) -> None:
        code, out, _ = self._run(["list", "--json"])
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertGreaterEqual(len(data["scenarios"]), 7)
        self.assertIn("not a substitute", data["disclaimer"].lower())
        code, out, _ = self._run(["sources"])
        self.assertEqual(code, 0, out)
        self.assertIn("https://", out)
        self.assertIn("MedlinePlus", out)

    def test_cli_start_next_stop(self) -> None:
        with mock.patch.object(
            FirstAidCoach,
            "_default_speak",
            return_value=(False, "No local voice engine is installed."),
        ):
            code, out, _ = self._run(["start", "cpr", "--json"])
            self.assertEqual(code, 0, out)
            data = json.loads(out)
            self.assertEqual(data["step_index"], 0)
            self.assertFalse(data["spoken"])
            self.assertIn("Call 911", data["text"])
            code, out, _ = self._run(["next", "--json"])
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["step_index"], 1)
            code, out, _ = self._run(["status", "--json"])
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["step_index"], 1)
            code, out, _ = self._run(["stop"])
            self.assertEqual(code, 0, out)
            self.assertIn("Stopped", out)

    def test_cli_unknown_scenario_fails_plainly(self) -> None:
        with mock.patch.object(
            FirstAidCoach,
            "_default_speak",
            return_value=(False, "No local voice engine is installed."),
        ):
            code, out, _ = self._run(["start", "not-real"])
        self.assertEqual(code, 1)
        self.assertIn("unknown first aid scenario", out.lower())
        self.assertNotIn("Traceback", out)

    def test_disclaimer_constant(self) -> None:
        self.assertIn("call local emergency services first", DISCLAIMER.lower())
        self.assertIn("not a substitute", DISCLAIMER.lower())


if __name__ == "__main__":
    unittest.main()
