"""Health dashboard checks every area, uses GREEN/YELLOW/RED, and gives plain next steps."""

import json
import tempfile
import unittest
from pathlib import Path

from offgrid import health_dashboard as hd, meshtastic
from offgrid.config import Config

REAL_OK_STATE = {
    "simulated": False,
    "alerts": [],
    "safety": {"connected": {"smoke": True, "co": True, "propaneLeak": True, "waterLeak": True}},
    "power": {"batteryPct": 80, "solarW": 120, "batteryTempF": 75},
}


class PowerCheckTests(unittest.TestCase):
    def test_battery_green_yellow_red_and_hot(self):
        green = hd._power_check(REAL_OK_STATE)
        self.assertEqual(green["status"], "green")
        yellow = hd._power_check({"power": {"batteryPct": 15, "solarW": 0}})
        self.assertEqual(yellow["status"], "yellow")
        self.assertTrue(yellow["next_step"])
        red = hd._power_check({"power": {"batteryPct": 5, "solarW": 0}})
        self.assertEqual(red["status"], "red")
        self.assertIn("Shed loads", red["next_step"])
        hot = hd._power_check({"power": {"batteryPct": 80, "batteryTempF": 125}})
        self.assertEqual(hot["status"], "red")
        self.assertIn("qualified person", hot["next_step"])

    def test_missing_battery_is_yellow_not_green(self):
        item = hd._power_check({"power": {}})
        self.assertEqual(item["status"], "yellow")


class HubSensorTests(unittest.TestCase):
    def test_critical_alert_is_red_with_safety_next_step(self):
        state = dict(REAL_OK_STATE)
        state["alerts"] = [{"key": "smoke-alarm", "severity": "critical", "title": "Smoke alarm active"}]
        report = hd.build_health_report(
            Config(), ".", hub_url="http://127.0.0.1:8787", hub_reader=lambda url, token="": state
        )
        by_id = {item["id"]: item for item in report["checks"]}
        self.assertEqual(by_id["sensors"]["status"], "red")
        self.assertIn("emergency services", by_id["sensors"]["next_step"])
        self.assertEqual(report["overall"], "red")
        self.assertIn("Something needs action now", report["headline"])

    def test_simulated_hub_is_yellow_and_not_treated_as_real(self):
        state = {"simulated": True, "alerts": [], "safety": {"connected": {}}, "power": {"batteryPct": 80}}
        report = hd.build_health_report(
            Config(), ".", hub_url="http://127.0.0.1:8787", hub_reader=lambda url, token="": state
        )
        by_id = {item["id"]: item for item in report["checks"]}
        self.assertEqual(by_id["hub"]["status"], "yellow")
        self.assertEqual(by_id["sensors"]["status"], "yellow")
        self.assertIn("SIMULATED", by_id["sensors"]["detail"])

    def test_hub_not_checked_is_yellow_with_next_step(self):
        report = hd.build_health_report(Config(), ".", hub_url="")
        by_id = {item["id"]: item for item in report["checks"]}
        self.assertEqual(by_id["hub"]["status"], "yellow")
        self.assertIn("--hub-url", by_id["hub"]["next_step"])
        self.assertEqual(by_id["sensors"]["status"], "yellow")
        self.assertNotIn("Everything is OK", report["headline"])

    def test_hub_unreachable_is_red(self):
        def fail(url, token=""):
            raise meshtastic.MeshtasticError("connection refused")

        report = hd.build_health_report(
            Config(), ".", hub_url="http://127.0.0.1:8787", hub_reader=fail
        )
        by_id = {item["id"]: item for item in report["checks"]}
        self.assertEqual(by_id["hub"]["status"], "red")
        self.assertEqual(by_id["sensors"]["status"], "red")


class ReportShapeTests(unittest.TestCase):
    def test_report_has_seven_areas_plain_words_and_format(self):
        with tempfile.TemporaryDirectory() as temp:
            report = hd.build_health_report(
                Config(),
                temp,
                hub_url="http://127.0.0.1:8787",
                hub_reader=lambda url, token="": REAL_OK_STATE,
            )
            ids = [item["id"] for item in report["checks"]]
            self.assertEqual(
                ids,
                ["hub", "sensors", "battery_solar", "mesh_link", "storage", "last_backup", "last_update"],
            )
            for item in report["checks"]:
                self.assertIn(item["status"], ("green", "yellow", "red"))
                self.assertIn(item["status_word"], ("GREEN", "YELLOW", "RED"))
                self.assertTrue(item["detail"])
                if item["status"] != "green":
                    self.assertTrue(item["next_step"])
            for term in (
                "hub",
                "sensors",
                "mesh link",
                "storage",
                "backup",
                "update",
                "simulated",
            ):
                self.assertIn(term, report["definitions"])
            self.assertIn("read-only", report["note"])
            text = "\n".join(hd.format_health_report(report))
            self.assertIn("OffGrid health check:", text)
            self.assertIn("Plain words:", text)
            self.assertIn("Next step:", text)


class MeshAndUpdateCheckTests(unittest.TestCase):
    def test_mesh_check_green_with_private_channel_and_local_gateway(self):
        with tempfile.TemporaryDirectory() as temp:
            yellow = hd._mesh_check(temp)
            self.assertEqual(yellow["status"], "yellow")
            self.assertIn("setup-channel", yellow["next_step"])
            meshtastic.save_channel(temp, "alerts", "00112233445566778899aabbccddeeff")
            gateway = "http://127.0.0.1:8788/send"
            green = hd._mesh_check(temp, gateway)
            self.assertEqual(green["status"], "green")
            self.assertNotIn("00112233", json.dumps(green))
            bad = hd._mesh_check(temp, "http://203.0.113.9/send")
            self.assertEqual(bad["status"], "yellow")

    def test_update_check_reads_saved_state(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / ".offgrid" / "update-manager"
            root.mkdir(parents=True)
            state = root / "state.json"
            none = hd._update_check(temp)
            self.assertEqual(none["status"], "yellow")
            state.write_text(json.dumps({"last_check_at": "2026-01-01T00:00:00Z", "current_version": "0.1.0", "last_result": {"status": "current", "current_version": "0.1.0"}}))
            current = hd._update_check(temp)
            self.assertEqual(current["status"], "green")
            self.assertIn("You are current", current["detail"])
            state.write_text(json.dumps({"last_check_at": "2026-01-01T00:00:00Z", "current_version": "0.1.0", "last_result": {"status": "update_available", "latest_version": "9.9.9", "size_human": "12.0 MB"}}))
            available = hd._update_check(temp)
            self.assertEqual(available["status"], "yellow")
            self.assertIn("9.9.9", available["detail"])
            state.write_text(json.dumps({"last_check_at": "2026-01-01T00:00:00Z", "current_version": "0.1.0", "last_result": {"status": "offline", "detail": "no network"}}))
            offline = hd._update_check(temp)
            self.assertEqual(offline["status"], "yellow")
            self.assertIn("offline", offline["detail"].lower())


if __name__ == "__main__":
    unittest.main()
