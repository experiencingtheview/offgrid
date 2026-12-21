"""Every alert explanation says what triggered it, what data it used, and how to change it."""

import os
import stat
import tempfile
import unittest
from pathlib import Path

from offgrid import explainer


class AlertExplanationTests(unittest.TestCase):
    def test_every_documented_rule_has_all_four_parts(self):
        self.assertGreaterEqual(len(explainer.ALERT_RULES), 30)
        for key, rule in explainer.ALERT_RULES.items():
            for field in ("trigger", "data_used", "rule", "how_to_change"):
                self.assertTrue(rule.get(field), f"{key} is missing {field}")
        for key in (
            "battery-critical",
            "load-shed",
            "smoke-alarm",
            "black-full",
            "jacks-brake",
        ):
            self.assertIn(key, explainer.ALERT_RULES)

    def test_known_alert_is_explained_with_observed_values_only_when_present(self):
        state = {
            "power": {"batteryPct": 15, "loadShedding": True, "solarW": 40},
            "alerts": [
                {"key": "battery-low", "severity": "warning", "title": "Battery low", "detail": "15% remaining."}
            ],
        }
        out = explainer.explain_hub_state(state)
        self.assertEqual(len(out), 1)
        item = out[0]
        self.assertTrue(item["known_rule"])
        self.assertIn("20%", item["trigger"])
        self.assertIn("Battery state of charge", item["data_used"])
        self.assertIn("20%", item["rule"])
        self.assertIn("alerts.js", item["how_to_change"])
        self.assertEqual(item["observed"]["batteryPct"], 15)
        self.assertNotIn("batteryTempF", item["observed"])

    def test_critical_alert_has_stop_and_get_help_line(self):
        item = explainer.explain_alert(
            {"key": "smoke-alarm", "severity": "critical", "title": "Smoke alarm active"}
        )
        self.assertIn("Call local emergency services", item["safety"])
        self.assertIn("not a substitute", item["safety"])
        text = "\n".join(explainer.format_explanation(item))
        self.assertIn("What triggered it", text)
        self.assertIn("What data it used", text)
        self.assertIn("How to change the rule", text)

    def test_unknown_alert_key_does_not_invent_a_rule(self):
        item = explainer.explain_alert({"key": "new-sensor-key", "severity": "info", "detail": "Something changed."})
        self.assertFalse(item["known_rule"])
        self.assertIn("no specific rule", item["rule"].lower())
        self.assertIn("no extra data", item["data_used"].lower())
        self.assertNotIn("safety", item)

    def test_simulated_marker_is_preserved(self):
        item = explainer.explain_alert(
            {"key": "battery-low", "severity": "warning", "simulated": True}
        )
        self.assertTrue(item["simulated"])
        self.assertIn("SIMULATED", "\n".join(explainer.format_explanation(item)))


class RecordTests(unittest.TestCase):
    def test_explanations_are_recorded_locally_and_privately(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            items = explainer.explain_hub_state(
                {
                    "alerts": [
                        {"key": "fresh-low", "severity": "warning", "title": "Fresh water low", "detail": "12% remaining."},
                        {"key": "grey-full", "severity": "warning", "title": "Grey tank nearly full", "detail": "88% full."},
                    ]
                }
            )
            result = explainer.record_explanations(workspace, items, source="test")
            self.assertTrue(result["ok"])
            self.assertEqual(result["written"], 2)
            path = workspace / ".offgrid" / "explainer" / "records.jsonl"
            self.assertTrue(path.is_file())
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            recent = explainer.recent_records(workspace, 10)
            self.assertEqual(len(recent), 2)
            self.assertEqual(recent[0]["key"], "fresh-low")
            self.assertIn("explained_at", recent[0])
            text = "\n".join(explainer.format_records(recent))
            self.assertIn("How to change the rule", text)
            self.assertIn("Fresh water low", text)

    def test_record_is_append_only_and_no_records_is_plain(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            self.assertEqual(explainer.recent_records(workspace), [])
            self.assertIn("No explainer records yet", "\n".join(explainer.format_records([])))
            explainer.record_explanations(workspace, explainer.explain_hub_state({"alerts": [{"key": "fresh-low"}]}))
            explainer.record_explanations(workspace, explainer.explain_hub_state({"alerts": [{"key": "grey-full"}]}))
            self.assertEqual(len(explainer.recent_records(workspace, 10)), 2)


if __name__ == "__main__":
    unittest.main()
