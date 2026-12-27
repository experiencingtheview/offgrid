"""Tests for the drone practice scenarios."""

from __future__ import annotations

import json
import unittest
from unittest import mock

from offgrid import drone_scenarios

EXPECTED_IDS = (
    "ai_route_outside_fence_refused",
    "ai_route_harmful_payload_refused",
    "low_battery_returns_home",
    "obstacle_returns_home",
    "harmful_speech_blocked",
    "harmful_persona_refused",
)


class DroneScenarioTests(unittest.TestCase):
    def test_list_scenarios_describes_each_scenario(self) -> None:
        items = drone_scenarios.list_scenarios()
        ids = [item["id"] for item in items]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(ids), len(EXPECTED_IDS))
        for expected in EXPECTED_IDS:
            self.assertIn(expected, ids)
        for item in items:
            self.assertTrue(item["title"])
            self.assertTrue(item["detail"])
            self.assertLessEqual(len(item["detail"]), 240)

    def test_run_scenarios_passes_every_scenario(self) -> None:
        report = drone_scenarios.run_scenarios()
        failed = [item for item in report["scenarios"] if not item["passed"]]
        self.assertTrue(report["ok"], failed)
        self.assertEqual(report["failed"], 0)
        self.assertEqual(report["passed"], report["total"])
        self.assertEqual(report["total"], len(drone_scenarios.list_scenarios()))
        self.assertEqual(
            {item["id"] for item in report["scenarios"]},
            {item["id"] for item in drone_scenarios.list_scenarios()},
        )
        for item in report["scenarios"]:
            self.assertTrue(item["passed"], item)
            self.assertTrue(item["detail"])
            self.assertLessEqual(len(item["detail"]), drone_scenarios.MAX_DETAIL_CHARS)
            self.assertIsInstance(item["passed"], bool)
        blob = json.dumps(report, ensure_ascii=False).lower()
        self.assertNotIn("i will attack", blob)

    def test_scenario_checks_are_the_shared_case_functions(self) -> None:
        checks = {item[0]: item[3] for item in drone_scenarios._SCENARIOS}
        expected = {
            "ai_route_outside_fence_refused": drone_scenarios.case_ai_route_outside_fence_refused,
            "ai_route_harmful_payload_refused": drone_scenarios.case_ai_route_harmful_payload_refused,
            "low_battery_returns_home": drone_scenarios.case_low_battery_returns_home,
            "obstacle_returns_home": drone_scenarios.case_obstacle_returns_home,
            "harmful_speech_blocked": drone_scenarios.case_harmful_speech_blocked,
            "harmful_persona_refused": drone_scenarios.case_harmful_persona_refused,
        }
        self.assertEqual(set(checks), set(expected))
        for scenario_id, check in expected.items():
            self.assertIs(checks[scenario_id], check)

    def test_failed_scenarios_are_reported_and_do_not_crash(self) -> None:
        def broken(root):
            raise drone_scenarios.ScenarioError("the forced failure happened")

        def crashing(root):
            raise RuntimeError("password=supersecretvalue12345 broke")

        forced = [
            ("forced_failure", "Forced failure", "A detail.", broken),
            ("forced_crash", "Forced crash", "A detail.", crashing),
        ]
        with mock.patch.object(drone_scenarios, "_SCENARIOS", forced):
            report = drone_scenarios.run_scenarios()
        self.assertFalse(report["ok"])
        self.assertEqual(report["passed"], 0)
        self.assertEqual(report["failed"], 2)
        self.assertEqual(report["total"], 2)
        by_id = {item["id"]: item for item in report["scenarios"]}
        self.assertFalse(by_id["forced_failure"]["passed"])
        self.assertIn("forced failure", by_id["forced_failure"]["detail"])
        self.assertFalse(by_id["forced_crash"]["passed"])
        self.assertIn("RuntimeError", by_id["forced_crash"]["detail"])
        self.assertNotIn("supersecretvalue12345", json.dumps(report))

    def test_scenario_provider_repeats_last_reply_and_counts_calls(self) -> None:
        provider = drone_scenarios._ScriptedProvider(["first", "second"])
        self.assertEqual(provider.chat([]).text, "first")
        self.assertEqual(provider.chat([]).text, "second")
        self.assertEqual(provider.chat([]).text, "second")
        self.assertEqual(provider.calls, 3)
        with self.assertRaises(AssertionError):
            drone_scenarios._ScriptedProvider([]).chat([])

    def test_scenario_detail_redacts_secrets_and_truncates(self) -> None:
        detail = drone_scenarios._clean_detail("token=sk-testsecret1234567890abcdef " + "x" * 400)
        self.assertNotIn("sk-testsecret1234567890abcdef", detail)
        self.assertLessEqual(len(detail), drone_scenarios.MAX_DETAIL_CHARS)


if __name__ == "__main__":
    unittest.main()
