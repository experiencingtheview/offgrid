"""Alert routing never silently suppresses a critical alert."""

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from offgrid import alert_routing as ar

NIGHT = datetime(2026, 1, 1, 23, 30, tzinfo=timezone.utc)
DAY = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


class RoutingTests(unittest.TestCase):
    def _config(self, workspace):
        ar.add_recipient(workspace, "Alex", ["in_app", "meshtastic"], min_severity="warning")
        ar.add_recipient(workspace, "Sam", ["in_app", "local_network"], min_severity="info")
        return ar.configure_quiet_hours(workspace, start="22:00", end="07:00", enabled=True)

    def test_defaults_are_in_app_only_and_critical_rule_is_plain(self):
        with tempfile.TemporaryDirectory() as temp:
            config = ar.load_config(temp)
            self.assertEqual(config["recipients"][0]["channels"], ["in_app"])
            self.assertTrue(config["quiet_hours_never_block_critical"])
            text = "\n".join(ar.describe_routes(config))
            self.assertIn("Who gets which alert", text)
            self.assertIn("Critical alerts: ALWAYS", text)
            self.assertIn("never suppress", text)
            self.assertIn("emergency services", text)

    def test_critical_during_quiet_hours_wakes_every_configured_channel(self):
        with tempfile.TemporaryDirectory() as temp:
            config = self._config(temp)
            plan = ar.route_alert(
                {"key": "smoke-alarm", "severity": "critical", "title": "Smoke alarm active"},
                config,
                now=NIGHT,
            )
            self.assertTrue(plan["quiet_hours_active"])
            self.assertTrue(plan["critical_never_suppressed"])
            channels = {(item["recipient"], item["channel"]) for item in plan["deliveries"]}
            self.assertIn(("Alex", "meshtastic"), channels)
            self.assertIn(("Sam", "local_network"), channels)
            self.assertIn(("Alex", "in_app"), channels)
            self.assertEqual(plan["suppressed"], [])
            self.assertEqual(sorted(plan["woken_recipients"]), ["Alex", "Sam"])

    def test_non_critical_during_quiet_hours_is_held_back_except_in_app_record(self):
        with tempfile.TemporaryDirectory() as temp:
            config = self._config(temp)
            plan = ar.route_alert(
                {"key": "fresh-low", "severity": "warning", "title": "Fresh water low"},
                config,
                now=NIGHT,
            )
            delivered = {(item["recipient"], item["channel"]) for item in plan["deliveries"]}
            held = {(item["recipient"], item["channel"]) for item in plan["suppressed"]}
            self.assertIn(("Alex", "in_app"), delivered)
            self.assertIn(("Sam", "in_app"), delivered)
            self.assertNotIn(("Alex", "meshtastic"), delivered)
            self.assertIn(("Alex", "meshtastic"), held)
            self.assertEqual(plan["woken_recipients"], [])
            text = "\n".join(ar.format_plan(plan))
            self.assertIn("Quiet hours are active", text)
            self.assertIn("Never suppressed" if False else "Critical alerts are never suppressed", text)

    def test_daytime_non_critical_reaches_configured_channels(self):
        with tempfile.TemporaryDirectory() as temp:
            config = self._config(temp)
            plan = ar.route_alert(
                {"key": "fresh-low", "severity": "warning", "title": "Fresh water low"},
                config,
                now=DAY,
            )
            self.assertIn("Alex", plan["woken_recipients"])
            self.assertIn("Sam", plan["woken_recipients"])
            # Default household recipient (in-app) plus Alex and Sam on both channels.
            self.assertEqual(len(plan["deliveries"]), 5)

    def test_record_ack_escalation_and_plain_summary(self):
        with tempfile.TemporaryDirectory() as temp:
            self._config(temp)
            recorded = ar.record_alert(
                temp, {"key": "battery-critical", "severity": "critical", "title": "Battery critically low"}, now=NIGHT
            )
            self.assertIn("id", recorded)
            self.assertEqual(recorded["escalation_minutes"], 5)
            later = datetime(2026, 1, 1, 23, 40, tzinfo=timezone.utc)
            due = ar.escalation_status(temp, now=later)
            self.assertEqual(len(due), 1)
            self.assertEqual(due[0]["severity"], "critical")
            acked = ar.acknowledge_alert(temp, recorded["id"], "Alex")
            self.assertTrue(acked["acknowledged"])
            self.assertEqual(ar.escalation_status(temp, now=later), [])
            with self.assertRaises(ar.AlertRoutingError):
                ar.acknowledge_alert(temp, "missing-id", "Alex")

    def test_bad_config_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(ar.AlertRoutingError):
                ar.add_recipient(temp, "../bad", ["in_app"])
            with self.assertRaises(ar.AlertRoutingError):
                ar.add_recipient(temp, "Alex", ["telepathy"])
            with self.assertRaises(ar.AlertRoutingError):
                ar.configure_quiet_hours(temp, start="25:00", end="07:00")
            with self.assertRaises(ar.AlertRoutingError):
                ar.save_config(temp, {"recipients": []})


if __name__ == "__main__":
    unittest.main()
