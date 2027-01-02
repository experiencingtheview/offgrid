"""Tests for the local read-only Field Alerts view."""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from offgrid import (
    field_alerts,
    field_batterywatch,
    field_dronerepeater,
    field_iceload,
    field_roadreport,
)
from offgrid.field_alerts import FieldAlerts
from offgrid.field_convoy import Convoy
from offgrid.field_p5common import stamp


class Clock:
    def __init__(self, start: float = 1_796_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


def _pair_rigs(*roots: Path, radio: Path, clock=None) -> None:
    owner = Convoy(roots[0], radio_path=radio, clock=clock)
    created = owner.create("Alert convoy", "Rig A")
    if not created.get("in_convoy"):
        raise AssertionError("convoy create failed")
    invite = owner.invite_code()
    for index, root in enumerate(roots[1:], start=2):
        joined = Convoy(root, radio_path=radio, clock=clock).join(
            invite, consent=True, label=f"Rig {index}"
        )
        if not joined.get("in_convoy"):
            raise AssertionError("convoy join failed")


def _run_cli(argv):
    parser = argparse.ArgumentParser(prog="offgrid field-alerts")
    field_alerts.add_arguments(parser)
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = field_alerts.handle_cli(parser.parse_args(argv))
    return code, out.getvalue(), err.getvalue()


class FieldAlertsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.ws = self.root / "b"
        self.ws.mkdir()
        self.radio = self.root / "radio.jsonl"
        self.clock = Clock()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _seed_all(self) -> tuple:
        ice = field_iceload.IceLoadMonitor(self.ws, clock=self.clock)
        site = ice.add_site("Barn roof", limit_psf=10)["site"]
        ice.add_reading(site["id"], 5)

        battery = field_batterywatch.BatteryFireWatch(self.ws, clock=self.clock)
        pack = battery.add_pack("Cabin pack", limit_c=40)["pack"]
        battery.add_reading(pack["id"], 55, event="smoke")

        sender_root = self.root / "a"
        sender_root.mkdir()
        _pair_rigs(sender_root, self.ws, radio=self.radio, clock=self.clock)
        sender = field_roadreport.RoadReporter(
            sender_root, radio_path=self.radio, clock=self.clock
        )
        sender.share(True, consent=True)
        sender.report(
            "Creek crossing",
            "flooded",
            confidence="high",
            observed_at="2020-01-01T00:00:00Z",
        )
        receiver = field_roadreport.RoadReporter(
            self.ws, radio_path=self.radio, clock=self.clock
        )
        self.assertEqual(receiver.receive()["added"], 1)

        # B shares road reports and the radio link fails, so its new send is
        # queued with an error in Telepathy's outbox.
        receiver.share(True, consent=True)
        self.radio.unlink()
        self.radio.mkdir()
        queued = receiver.report(
            "Washout road", "washout", observed_at=stamp()
        )
        self.assertTrue(queued["queued"])
        return ice, site, battery, pack

    def test_status_aggregates_open_alerts_and_writes_nothing(self) -> None:
        ice, site, battery, pack = self._seed_all()
        state_dir = self.ws / ".offgrid" / "field"
        before = {
            path.name: path.read_bytes()
            for path in sorted(state_dir.glob("*.json"))
        }
        data = FieldAlerts(self.ws, radio_path=self.radio, clock=self.clock).status()
        after = {
            path.name: path.read_bytes()
            for path in sorted(state_dir.glob("*.json"))
        }
        self.assertEqual(before, after, "field alerts must be read-only")
        self.assertTrue(data["ok"])
        self.assertTrue(data["read_only"])
        self.assertFalse(data["hardware_control"])
        self.assertTrue(data["no_cloud"])
        self.assertEqual(data["total_count"], 4)
        self.assertEqual(data["critical_count"], 2)
        self.assertEqual(data["warning_count"], 2)
        self.assertEqual(
            data["by_source"],
            {"ice-load": 1, "battery-watch": 1, "road-report": 2, "drone-repeater": 0},
        )
        self.assertTrue(data["road_sharing"])
        self.assertEqual(data["errors"], [])
        sources = [row["source"] for row in data["alerts"]]
        self.assertEqual(sources.count("ice-load"), 1)
        self.assertEqual(sources.count("battery-watch"), 1)
        self.assertEqual(sources.count("road-report"), 2)
        road_alerts = [row for row in data["alerts"] if row["source"] == "road-report"]
        types = {row["alert_type"] for row in road_alerts}
        self.assertEqual(types, {"stale_report", "road_send_failed"})
        failed = next(row for row in road_alerts if row["alert_type"] == "road_send_failed")
        self.assertTrue(failed["queued"])
        self.assertTrue(failed["failed"])
        self.assertTrue(failed["error"])
        self.assertEqual(failed["location"], "Washout road")
        stale = next(row for row in road_alerts if row["alert_type"] == "stale_report")
        self.assertEqual(stale["location"], "Creek crossing")
        stop_line = " ".join(
            str(row.get("stop_and_get_help") or "") for row in data["alerts"]
        ).lower()
        self.assertIn("call local emergency services", stop_line)
        self.assertIn("not a sensor", data["limits"].lower())
        text = FieldAlerts(self.ws, radio_path=self.radio, clock=self.clock).format_status(data)
        self.assertIn("Field Alerts", text)
        self.assertIn("CRITICAL", text)
        self.assertIn("Washout road", text)
        self.assertIn("Road sharing: on", text)
        self.assertIn("Read-only: yes. Hardware control: no.", text)

        # Acknowledging the ice and battery alerts removes them from the view
        # without this view touching their records.
        ice.acknowledge(site["id"])
        battery.acknowledge(pack["id"])
        acked = FieldAlerts(self.ws, radio_path=self.radio, clock=self.clock).status()
        self.assertEqual(
            acked["by_source"],
            {"ice-load": 0, "battery-watch": 0, "road-report": 2, "drone-repeater": 0},
        )
        self.assertEqual(acked["critical_count"], 0)
        self.assertEqual(acked["total_count"], 2)

    def test_cli_json_safety_sources_and_text(self) -> None:
        self._seed_all()
        code, out, err = _run_cli(
            ["status", "--json", "--workspace", str(self.ws), "--radio-path", str(self.radio)]
        )
        self.assertEqual(code, 0, out + err)
        data = json.loads(out)
        self.assertTrue(data["read_only"])
        self.assertEqual(data["total_count"], 4)
        self.assertTrue(data["sources"])
        code, out, err = _run_cli(["status", "--workspace", str(self.ws)])
        self.assertEqual(code, 0, out + err)
        self.assertIn("Field Alerts (local read-only view)", out)
        self.assertIn("Creek crossing", out)
        code, out, err = _run_cli(["safety", "--json"])
        self.assertEqual(code, 0, out + err)
        safety = json.loads(out)
        self.assertIn("stop_and_get_help", safety)
        self.assertIn("field_alerts_review", safety["hazard"])
        code, out, err = _run_cli(["sources", "--json"])
        self.assertEqual(code, 0, out + err)
        self.assertTrue(json.loads(out)["sources"])

    def test_missing_or_empty_state_still_works(self) -> None:
        data = FieldAlerts(self.ws, clock=self.clock).status()
        self.assertTrue(data["ok"])
        self.assertEqual(data["total_count"], 0)
        self.assertEqual(data["alerts"], [])
        self.assertEqual(data["errors"], [])
        self.assertFalse(data["road_sharing"])
        text = FieldAlerts(self.ws, clock=self.clock).format_status(data)
        self.assertIn("No open field alerts", text)
        missing = self.root / "missing-workspace"
        code, out, err = _run_cli(["status", "--json", "--workspace", str(missing)])
        self.assertEqual(code, 0, out + err)
        self.assertEqual(json.loads(out)["total_count"], 0)
        self.assertFalse(missing.exists(), "read-only view must not create a workspace")


    def test_drone_alerts_show_markers_landed_away_and_stale_checkins(self) -> None:
        sim = field_dronerepeater.DroneRepeaterSimulator(self.ws, clock=self.clock)
        checks = {
            key: "yes"
            for key, _dest, _label in field_dronerepeater.PREFLIGHT_CHECKS
        }
        sim.plan_set("North ridge")
        sim.launch_confirm(flight_kind="deploy", checks=checks)
        sim.simulate()
        self.clock.now += 25 * 3600
        state_dir = self.ws / ".offgrid" / "field"
        before = {
            path.name: path.read_bytes()
            for path in sorted(state_dir.glob("*.json"))
        }
        data = FieldAlerts(self.ws, clock=self.clock).status()
        after = {
            path.name: path.read_bytes()
            for path in sorted(state_dir.glob("*.json"))
        }
        self.assertEqual(before, after, "drone alerts must be read-only")
        self.assertTrue(data["read_only"])
        drone_alerts = [
            row for row in data["alerts"] if row["source"] == "drone-repeater"
        ]
        overdue = next(
            row for row in drone_alerts if row["alert_type"] == "checkin_overdue"
        )
        self.assertTrue(overdue["stale"])
        self.assertTrue(overdue["last_heard_stale"])
        self.assertGreaterEqual(overdue["last_heard_age_seconds"], 25 * 3600)
        self.assertIn("ago", overdue["last_heard_display"])
        self.assertIn("stale", overdue["last_heard_display"])
        self.assertNotIn("North ridge", json.dumps(drone_alerts))
        sim.checkin(heard="no")
        FieldAlerts(self.ws, clock=self.clock).status()
        data = FieldAlerts(self.ws, clock=self.clock).status()
        drone_alerts = [
            row for row in data["alerts"] if row["source"] == "drone-repeater"
        ]
        missed = next(
            row for row in drone_alerts if row["alert_type"] == "checkin_missed"
        )
        self.assertIn("last_heard_at", missed)
        self.assertTrue(missed["stale"])
        self.assertGreaterEqual(missed["last_heard_age_seconds"], 25 * 3600)
        self.assertIn("ago", missed["last_heard_display"])
        sim.plan_set("Far ridge", distance_m=900)
        sim.launch_confirm(flight_kind="deploy", checks=checks)
        landed = sim.simulate(fault="low-battery", fault_phase="site")
        marker_id = landed["retrieval_marker"]["id"]
        data = FieldAlerts(self.ws, clock=self.clock).status()
        drone_alerts = [
            row for row in data["alerts"] if row["source"] == "drone-repeater"
        ]
        types = {row["alert_type"] for row in drone_alerts}
        self.assertIn("open_retrieval_marker", types)
        self.assertIn("drone_landed_away", types)
        self.assertGreater(data["by_source"]["drone-repeater"], 0)
        self.assertEqual(data["errors"], [])
        text = FieldAlerts(self.ws, clock=self.clock).format_status(data)
        self.assertIn("drone-repeater", text)
        status_after_missed = sim.status()
        pending = status_after_missed["pending_nodes"][0]
        self.assertGreaterEqual(pending["last_heard_age_seconds"], 25 * 3600)
        self.assertTrue(pending["stale"])
        sim.resolve_marker(marker_id, confirmed="yes")
        resolved = FieldAlerts(self.ws, clock=self.clock).status()
        resolved_types = {
            row["alert_type"]
            for row in resolved["alerts"]
            if row["source"] == "drone-repeater"
            and row.get("run_id") == landed["run"]["id"]
        }
        self.assertNotIn("open_retrieval_marker", resolved_types)
        self.assertNotIn("drone_landed_away", resolved_types)


if __name__ == "__main__":
    unittest.main()
