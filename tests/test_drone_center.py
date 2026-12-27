"""Tests for the offline-safe local drone planning and simulator center."""

import json
import os
import stat
import tempfile
import unittest
from unittest import mock
import urllib.error
from pathlib import Path

from offgrid.drone_center import (
    BATTERY_BASE_PERCENT,
    BATTERY_PER_KM_PERCENT,
    BATTERY_PER_MINUTE_PERCENT,
    DroneCenter,
    DroneError,
    MAX_ALTITUDE_M,
    MAX_PLANNED_BATTERY_PERCENT,
    MIN_BATTERY_RESERVE_PERCENT,
    drone_person_rule,
    haversine_m,
    weather_multiplier,
)


class FakeClock:
    def __init__(self, now=1_800_000_000.0):
        self.now = float(now)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += float(seconds)


class FakeResponse:
    def __init__(self, status=200, body=b'{"ok": true}'):
        self.status = status
        self.body = body
        self.closed = False

    def read(self, _limit=-1):
        return self.body

    def close(self):
        self.closed = True


class FakeOpener:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.requests = []
        self.timeouts = []

    def open(self, request, timeout=None):
        self.requests.append(request)
        self.timeouts.append(timeout)
        if self.error is not None:
            raise self.error
        return self.response


class BaseDroneTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.clock = FakeClock()
        self.center = DroneCenter(self.root, clock=self.clock)
        self.drone = self.center.add_drone(
            "Survey Sim",
            kind="simulator",
            geofence={
                "center": {"lat": 40.0, "lon": -105.0},
                "radius_m": 500,
            },
        )
        self.corner = {"lat": 40.0, "lon": -105.0}

    def plan(self, **overrides):
        data = {
            "drone_id": self.drone["id"],
            "waypoints": [
                self.corner,
                {"lat": 40.0005, "lon": -105.0},
            ],
            "altitude_m": 30,
            "speed_mps": 5,
            "purpose": "inspection",
            "payload": "camera",
        }
        data.update(overrides)
        return self.center.plan_mission(**data)


class RegistryTests(BaseDroneTest):
    def test_add_list_get_update_remove_round_trip(self):
        saved = self.center.add_drone(
            "Camera Rig",
            kind="camera",
            endpoint="http://192.168.1.50:8080/",
            serial="SN-123",
            camera_url="https://192.168.1.51/live",
            notes="roof inspection",
        )
        self.assertEqual(saved["endpoint"], "http://192.168.1.50:8080")
        self.assertEqual(saved["camera_url"], "https://192.168.1.51/live")
        names = [item["name"] for item in self.center.list_drones()]
        self.assertEqual(sorted(names), ["Camera Rig", "Survey Sim"])

        updated = self.center.update_drone(
            saved["id"], name="Camera Rig 2", notes="updated", geofence=None
        )
        self.assertEqual(updated["name"], "Camera Rig 2")
        self.assertIsNone(updated["geofence"])
        self.assertEqual(self.center.get_drone(saved["id"])["notes"], "updated")

        self.assertTrue(self.center.remove_drone(saved["id"]))
        self.assertFalse(self.center.remove_drone(saved["id"]))
        with self.assertRaises(DroneError):
            self.center.get_drone(saved["id"])

    def test_private_persistence_and_clock(self):
        reloaded = DroneCenter(self.root, clock=self.clock)
        drone = reloaded.get_drone(self.drone["id"])
        self.assertEqual(drone["name"], "Survey Sim")
        self.assertEqual(drone["created_at"], self.clock.now)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(reloaded.state_dir.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(reloaded.state_file.stat().st_mode), 0o600)
            log = reloaded.state_dir / "drone-log.jsonl"
            self.assertEqual(stat.S_IMODE(log.stat().st_mode), 0o600)

    def test_rejects_duplicate_or_invalid_names_and_kinds(self):
        with self.assertRaises(DroneError):
            self.center.add_drone("survey sim")
        for bad in ("", "   ", "bad\nname", "x" * 81, 123):
            with self.subTest(bad=bad):
                with self.assertRaises(DroneError):
                    self.center.add_drone(bad)
        with self.assertRaises(DroneError):
            self.center.add_drone("Other", kind="missile")
        with self.assertRaises(DroneError):
            self.center.update_drone(self.drone["id"], color="red")

    def test_rejects_public_or_credentialed_endpoints(self):
        for value in (
            "http://example.com/drone",
            "http://8.8.8.8/",
            "http://169.254.169.254/latest",
            "ftp://192.168.1.5/",
            "http://user:pass@192.168.1.5/",
            "http://192.168.1.5/?token=secret",
            "http://192.168.1.5/#fragment",
        ):
            with self.subTest(value=value):
                with self.assertRaises(DroneError):
                    self.center.add_drone("Bad Endpoint", endpoint=value)
                with self.assertRaises(DroneError):
                    self.center.add_drone("Bad Camera", camera_url=value)

    def test_redacts_token_text_in_notes_and_log(self):
        drone = self.center.add_drone(
            "Notes Drone", notes="password: supersecret token=abc123"
        )
        stored = self.center.get_drone(drone["id"])
        self.assertNotIn("supersecret", stored["notes"])
        self.assertNotIn("abc123", stored["notes"])
        log_text = (self.center.state_dir / "drone-log.jsonl").read_text(encoding="utf-8")
        self.assertNotIn("supersecret", log_text)

    def test_corrupt_state_is_preserved_and_recovered(self):
        bad = self.center.state_file
        bad.write_text("{not json", encoding="utf-8")
        self.assertEqual(self.center.list_drones(), [])
        backup = bad.with_name(bad.name + ".corrupt")
        self.assertEqual(backup.read_text(encoding="utf-8"), "{not json")
        self.center.add_drone("Fresh Drone")
        self.assertEqual(len(self.center.list_drones()), 1)

    def test_wrong_version_is_refused(self):
        self.center.state_file.write_text(
            json.dumps({"version": 999, "drones": []}), encoding="utf-8"
        )
        with self.assertRaises(DroneError):
            self.center.list_drones()

    def test_symlink_state_is_refused(self):
        if os.name != "posix":
            self.skipTest("symlink creation is POSIX-only in this test")
        outside = self.root / "outside"
        outside.mkdir()
        link = self.root / ".offgrid" / "command-center" / "drones.json"
        if link.exists():
            link.unlink()
        try:
            link.symlink_to(outside / "state.json")
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlink not available: {exc}")
        with self.assertRaises(DroneError):
            self.center.list_drones()

    def test_geofence_validation(self):
        for fence in (
            "nope",
            {"center": {"lat": 91, "lon": 0}, "radius_m": 100},
            {"center": {"lat": 0, "lon": 181}, "radius_m": 100},
            {"center": {"lat": 0, "lon": 0}, "radius_m": 5},
            {"center": {"lat": 0, "lon": 0}, "radius_m": 9000},
            {"center": {"lat": 0, "lon": 0}, "radius_m": 100, "extra": 1},
            {"center": {"lat": 0, "lon": 0}, "radius_m": True},
        ):
            with self.subTest(fence=fence):
                with self.assertRaises(DroneError):
                    self.center.add_drone("Fence", geofence=fence)
        valid = self.center.add_drone(
            "Fence OK", geofence={"center": {"lat": 1, "lon": 2}, "radius_m": 20}
        )
        self.assertEqual(valid["geofence"]["radius_m"], 20.0)


class TelemetryAndLinkTests(BaseDroneTest):
    def test_simulator_telemetry_defaults_and_updates(self):
        telemetry = self.center.telemetry(self.drone["id"])
        self.assertEqual(telemetry["mode"], "simulator")
        self.assertTrue(telemetry["link_ok"])
        self.assertGreaterEqual(telemetry["battery_percent"], 50)
        updated = self.center.set_simulated_telemetry(
            self.drone["id"],
            battery_percent=33.3,
            gps_satellites=4,
            link_ok=False,
            home_set=False,
        )
        self.assertEqual(updated["battery_percent"], 33.3)
        self.assertEqual(updated["gps_satellites"], 4)
        self.assertFalse(updated["link_ok"])
        self.assertFalse(updated["home_set"])
        for bad in (
            {"battery_percent": 101},
            {"battery_percent": -1},
            {"gps_satellites": 99},
            {"link_ok": "yes"},
            {"secret": 1},
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(DroneError):
                    self.center.set_simulated_telemetry(self.drone["id"], **bad)

    def test_simulated_telemetry_is_refused_for_a_real_drone(self):
        real = self.center.add_drone("Real Rig", kind="quadcopter")
        with self.assertRaises(DroneError):
            self.center.set_simulated_telemetry(real["id"], battery_percent=90)
        telemetry = self.center.telemetry(real["id"])
        self.assertEqual(telemetry["mode"], "unavailable")
        self.assertIsNone(telemetry["battery_percent"])
        reloaded = DroneCenter(self.root, clock=self.clock)
        self.assertEqual(reloaded.telemetry(real["id"])["mode"], "unavailable")

    def test_check_link_is_opt_in_private_lan_and_no_redirect(self):
        self.assertFalse(self.center.check_link(self.drone["id"])["ok"])
        drone = self.center.add_drone(
            "Camera Rig", endpoint="http://192.168.1.50:8080"
        )
        opener = FakeOpener(response=FakeResponse(status=200))
        result = self.center.check_link(drone["id"], opener=opener, timeout=1.5)
        self.assertTrue(result["ok"])
        self.assertEqual(result["endpoint"], "http://192.168.1.50:8080")
        self.assertEqual(opener.requests[0].full_url, "http://192.168.1.50:8080/health")
        self.assertEqual(opener.requests[0].get_method(), "GET")
        self.assertEqual(opener.timeouts, [1.5])

    def test_check_link_default_uses_pinned_opener(self):
        drone = self.center.add_drone(
            "Camera Rig", endpoint="http://192.168.1.50:8080"
        )
        opener = FakeOpener(response=FakeResponse(status=200))
        with mock.patch(
            "offgrid.drone_center.pinned_http_opener", return_value=opener
        ) as pinned:
            result = self.center.check_link(drone["id"], timeout=1.5)
        self.assertTrue(result["ok"])
        self.assertTrue(pinned.called)
        self.assertEqual(pinned.call_args.args[0].host, "192.168.1.50")
        self.assertEqual(opener.requests[0].full_url, "http://192.168.1.50:8080/health")

    def test_check_link_errors_are_clear(self):
        drone = self.center.add_drone(
            "Camera Rig", endpoint="http://192.168.1.50:8080"
        )
        opener = FakeOpener(error=urllib.error.URLError("connection refused"))
        result = self.center.check_link(drone["id"], opener=opener)
        self.assertFalse(result["ok"])
        self.assertIn("did not answer", result["detail"])
        error = urllib.error.HTTPError(
            "http://192.168.1.50:8080/health", 503, "down", {}, None
        )
        result = self.center.check_link(drone["id"], opener=FakeOpener(error=error))
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], 503)
        with self.assertRaises(DroneError):
            self.center.check_link(drone["id"], opener=opener, timeout=20)


class PlanningTests(BaseDroneTest):
    def test_plan_mission_computes_distance_time_and_battery(self):
        mission = self.plan(
            waypoints=[
                {"lat": 40.0, "lon": -105.0},
                {"lat": 40.0, "lon": -104.999},
            ],
            altitude_m=45,
            speed_mps=5,
        )
        expected = haversine_m(40.0, -105.0, 40.0, -104.999)
        self.assertAlmostEqual(expected, 85.3, delta=1.0)
        self.assertEqual(mission["distance_m"], round(expected, 1))
        self.assertEqual(mission["altitude_m"], 45.0)
        self.assertEqual(mission["waypoint_count"], 2)
        expected_seconds = expected / 5 + 15
        self.assertAlmostEqual(mission["estimated_seconds"], round(expected_seconds, 1))
        expected_battery = 5 + 12 * (expected / 1000) + 1.5 * (expected_seconds / 60)
        self.assertAlmostEqual(
            mission["battery_estimate_percent"], round(expected_battery, 1)
        )
        self.assertEqual(mission["status"], "planned")
        self.assertEqual(mission["geofence"]["radius_m"], 500.0)
        self.assertTrue(any("local drone laws" in line for line in mission["safety"]))
        self.assertEqual(len(self.center.missions(self.drone["id"])), 1)

    def test_default_geofence_centers_on_first_waypoint_when_none_saved(self):
        drone = self.center.add_drone("Open Drone")
        mission = self.center.plan_mission(
            drone["id"],
            [{"lat": 12.0, "lon": 34.0}, {"lat": 12.001, "lon": 34.0}],
        )
        self.assertEqual(mission["geofence"]["center"], {"lat": 12.0, "lon": 34.0})
        self.assertEqual(mission["geofence"]["radius_m"], 1000.0)

    def test_outside_geofence_is_refused(self):
        with self.assertRaises(DroneError) as caught:
            self.plan(waypoints=[self.corner, {"lat": 40.01, "lon": -105.0}])
        self.assertIn("geofence", str(caught.exception))
        drone = self.center.add_drone("Strict Drone")
        with self.assertRaises(DroneError):
            self.center.plan_mission(
                drone["id"],
                [{"lat": 10.0, "lon": 10.0}],
                geofence={
                    "center": {"lat": 11.0, "lon": 10.0},
                    "radius_m": 100,
                },
            )

    def test_altitude_speed_waypoint_bounds(self):
        for kwargs in (
            {"altitude_m": 0},
            {"altitude_m": MAX_ALTITUDE_M + 1},
            {"altitude_m": "high"},
            {"speed_mps": 0.1},
            {"speed_mps": 30},
            {"waypoints": []},
            {"waypoints": [{"lat": 40.0, "lon": -105.0}] * 51},
            {"waypoints": [{"lat": 91.0, "lon": 0.0}]},
            {"waypoints": [[40.0, -105.0, 1]]},
            {"waypoints": [{"lat": 40.0, "lon": -105.0, "alt": 3}]},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(DroneError):
                    self.plan(**kwargs)
        mission = self.plan(waypoints=[[40.0, -105.0], [40.0001, -105.0]])
        self.assertEqual(mission["waypoints"][0], {"lat": 40.0, "lon": -105.0})

    def test_harmful_or_unknown_payload_and_purpose_are_refused(self):
        for purpose in (
            "weapon strike",
            "bomb delivery",
            "poison the crop",
            "explosive attack",
            "",
        ):
            with self.subTest(purpose=purpose):
                with self.assertRaises(DroneError):
                    self.plan(purpose=purpose)
        for payload in (
            "weapon",
            "explosive",
            "poison",
            "mystery box",
            "spray harmful chemical",
        ):
            with self.subTest(payload=payload):
                with self.assertRaises(DroneError):
                    self.plan(payload=payload)
        safe = self.plan(payload="mapping", purpose="farm drainage mapping")
        self.assertEqual(safe["payload"], "mapping")

    def test_too_long_or_high_battery_mission_is_refused(self):
        # About 5000 m along the equator: within distance limit but battery too high.
        start = {"lat": 0.0, "lon": 0.0}
        end = {"lat": 0.0, "lon": 0.0449}
        with self.assertRaises(DroneError) as caught:
            self.plan(
                waypoints=[start, end],
                geofence={
                    "center": {"lat": 0.0, "lon": 0.022},
                    "radius_m": 5000,
                },
                speed_mps=5,
            )
        self.assertIn("battery", str(caught.exception).lower())


class PreflightTests(BaseDroneTest):
    def setUp(self):
        super().setUp()
        self.mission = self.plan()

    def test_preflight_passes_with_good_telemetry(self):
        report = self.center.preflight(self.mission["id"])
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["mission_id"], self.mission["id"])
        ids = {item["id"] for item in report["checks"]}
        self.assertEqual(
            ids,
            {
                "drone",
                "payload",
                "battery",
                "link",
                "gps",
                "home",
                "geofence",
                "keep_out",
                "route_limits",
                "distance",
                "failsafe",
            },
        )
        self.assertTrue(all(item["ok"] for item in report["checks"]))

    def test_preflight_fails_low_battery(self):
        self.center.set_simulated_telemetry(self.drone["id"], battery_percent=10)
        report = self.center.preflight(self.mission)
        self.assertFalse(report["ok"])
        failed = {item["id"] for item in report["checks"] if not item["ok"]}
        self.assertIn("battery", failed)

    def test_preflight_fails_link_gps_and_home(self):
        self.center.set_simulated_telemetry(
            self.drone["id"], link_ok=False, gps_satellites=4, home_set=False
        )
        report = self.center.preflight(self.mission["id"])
        failed = {item["id"] for item in report["checks"] if not item["ok"]}
        self.assertTrue({"link", "gps", "home", "failsafe"}.issubset(failed))

    def test_preflight_rejects_imported_plan_outside_geofence(self):
        tampered = dict(self.mission)
        tampered["waypoints"] = [{"lat": 41.0, "lon": -105.0}]
        report = self.center.preflight(tampered)
        self.assertFalse(report["ok"])
        failed = {item["id"] for item in report["checks"] if not item["ok"]}
        self.assertIn("geofence", failed)

    def test_preflight_rejects_tampered_harmful_mission(self):
        tampered = dict(self.mission)
        tampered["payload"] = "bomb"
        report = self.center.preflight(tampered)
        self.assertFalse(report["ok"])
        failed = {item["id"] for item in report["checks"] if not item["ok"]}
        self.assertIn("payload", failed)

    def test_preflight_unknown_drone_or_bad_input(self):
        tampered = dict(self.mission)
        tampered["drone_id"] = "missing"
        report = self.center.preflight(tampered)
        self.assertFalse(report["ok"])
        with self.assertRaises(DroneError):
            self.center.preflight("no-such-mission")
        with self.assertRaises(DroneError):
            self.center.preflight(42)


class ExecutionTests(BaseDroneTest):
    def setUp(self):
        super().setUp()
        self.mission = self.plan()

    def test_default_execution_is_simulated_and_updates_only_local_state(self):
        before = self.center.telemetry(self.drone["id"])
        result = self.center.execute_mission(self.mission["id"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["mode"], "simulator")
        self.assertTrue(result["outcome"]["simulated"])
        self.assertEqual(result["outcome"]["waypoints_reached"], 2)
        self.assertEqual(result["outcome"]["returned_home"], True)
        after = self.center.telemetry(self.drone["id"])
        self.assertLess(after["battery_percent"], before["battery_percent"])
        self.assertGreater(after["distance_m"], 0)
        saved = self.center.missions(self.drone["id"])[0]
        self.assertEqual(saved["status"], "simulated")
        log = self.center.mission_log()
        self.assertEqual(log[0]["kind"], "execute_simulated")
        self.assertNotIn("http", json.dumps(result))

    def test_adapter_requires_explicit_confirm(self):
        calls = []

        def adapter(mission):
            calls.append(mission["id"])
            return {"accepted": True, "steps": 2}

        dry = self.center.execute_mission(
            self.mission["id"], confirm=False, adapter=adapter
        )
        self.assertTrue(dry["ok"])
        self.assertEqual(dry["mode"], "dry-run")
        self.assertEqual(calls, [])

        live = self.center.execute_mission(
            self.mission["id"], confirm=True, adapter=adapter
        )
        self.assertTrue(live["ok"])
        self.assertEqual(live["mode"], "adapter")
        self.assertEqual(calls, [self.mission["id"]])
        self.assertEqual(live["outcome"], {"accepted": True, "steps": 2})
        self.assertEqual(self.center.missions(self.drone["id"])[0]["status"], "executed")

    def test_preflight_failure_blocks_execution_and_adapter(self):
        self.center.set_simulated_telemetry(self.drone["id"], battery_percent=5)
        calls = []
        result = self.center.execute_mission(
            self.mission["id"],
            confirm=True,
            adapter=lambda mission: calls.append(mission),
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["mode"], "blocked")
        self.assertEqual(calls, [])
        self.assertEqual(self.center.mission_log()[0]["kind"], "execute_blocked")

    def test_adapter_failure_is_reported_and_logged(self):
        def adapter(mission):
            raise RuntimeError("radio not connected")

        with self.assertRaises(DroneError) as caught:
            self.center.execute_mission(
                self.mission["id"], confirm=True, adapter=adapter
            )
        self.assertIn("radio not connected", str(caught.exception))
        log = self.center.mission_log()
        self.assertEqual(log[0]["kind"], "execute_failed")
        self.assertFalse(log[0]["ok"])

    def test_execute_validates_arguments_and_log_limits(self):
        with self.assertRaises(DroneError):
            self.center.execute_mission(self.mission["id"], confirm="yes")
        with self.assertRaises(DroneError):
            self.center.execute_mission(self.mission["id"], adapter="not callable")
        with self.assertRaises(DroneError):
            self.center.execute_mission("missing")
        for _ in range(3):
            self.center.execute_mission(self.mission["id"])
        self.assertEqual(len(self.center.mission_log(limit=2)), 2)
        with self.assertRaises(DroneError):
            self.center.mission_log(limit=0)


class ResetTests(BaseDroneTest):
    def test_remove_drone_removes_its_missions(self):
        mission = self.plan()
        self.assertEqual(len(self.center.missions()), 1)
        self.assertTrue(self.center.remove_drone(self.drone["id"]))
        self.assertEqual(self.center.missions(), [])
        self.assertNotIn(mission["id"], json.dumps(self.center.missions()))

    def test_reset_requires_confirm_and_clears_all(self):
        self.plan()
        with self.assertRaises(DroneError):
            self.center.reset()
        with self.assertRaises(DroneError):
            self.center.reset(confirm="yes")
        counts = self.center.reset(confirm=True)
        self.assertTrue(counts["ok"])
        self.assertEqual(counts["deleted"]["drones"], 1)
        self.assertEqual(counts["deleted"]["missions"], 1)
        self.assertEqual(self.center.list_drones(), [])
        self.assertEqual(self.center.mission_log(), [])
        self.assertFalse(self.center.state_file.exists())

    def test_haversine_known_distance(self):
        # One degree of latitude is about 111.2 km.
        self.assertAlmostEqual(haversine_m(0.0, 0.0, 1.0, 0.0), 111195, delta=200)
        self.assertEqual(haversine_m(1.0, 2.0, 1.0, 2.0), 0.0)


class KeepOutZoneTests(BaseDroneTest):
    def test_keep_out_and_person_rule_round_trip(self):
        saved = self.center.add_drone(
            "Gate Watcher",
            keep_out=[
                {
                    "name": "Neighbour's house",
                    "lat": 40.001,
                    "lon": -105.001,
                    "radius_m": 40,
                }
            ],
            person_rule=True,
        )
        self.assertTrue(saved["person_rule"])
        self.assertTrue(drone_person_rule(saved))
        self.assertEqual(len(saved["keep_out"]), 1)
        zone = saved["keep_out"][0]
        self.assertTrue(zone["id"].startswith("zone-"))
        self.assertEqual(zone["name"], "Neighbour's house")
        self.assertEqual(zone["radius_m"], 40.0)
        default = self.center.get_drone(self.drone["id"])
        self.assertEqual(default["keep_out"], [])
        self.assertFalse(default["person_rule"])
        self.assertFalse(drone_person_rule(default))

        updated = self.center.update_drone(
            saved["id"],
            keep_out=[
                {
                    "id": zone["id"],
                    "name": "House",
                    "lat": 40.002,
                    "lon": -105.001,
                    "radius_m": 25,
                }
            ],
            person_rule=False,
        )
        self.assertEqual(updated["keep_out"][0]["id"], zone["id"])
        self.assertEqual(updated["keep_out"][0]["name"], "House")
        self.assertFalse(updated["person_rule"])
        cleared = self.center.update_drone(saved["id"], keep_out=[])
        self.assertEqual(cleared["keep_out"], [])
        with self.assertRaises(DroneError):
            self.center.update_drone(saved["id"], person_rule="yes")

    def test_keep_out_validation_and_name_cleaning(self):
        saved = self.center.add_drone(
            "Names",
            keep_out=[
                {
                    "name": "  Gate \t zone\x00  ",
                    "lat": 40.0,
                    "lon": -105.0,
                    "radius_m": 10,
                },
                {"lat": 40.0, "lon": -105.0, "radius_m": 10},
            ],
        )
        names = [item["name"] for item in saved["keep_out"]]
        self.assertEqual(names[0], "Gate zone")
        self.assertEqual(names[1], "Keep-out zone")
        ids = [item["id"] for item in saved["keep_out"]]
        self.assertEqual(len(set(ids)), 2)

        nine = [{"lat": 40.0, "lon": -105.0, "radius_m": 10}] * 9
        for keep_out in (
            "not a list",
            ["zone"],
            [{"lat": 40.0, "lon": -105.0, "radius_m": 1}],
            [{"lat": 40.0, "lon": -105.0, "radius_m": 600}],
            [{"lat": 95.0, "lon": -105.0, "radius_m": 10}],
            [{"lat": 40.0, "lon": 200.0, "radius_m": 10}],
            [{"lat": 40.0, "lon": -105.0, "radius_m": True}],
            [{"lat": 40.0, "lon": -105.0, "radius_m": "far"}],
            [{"lat": 40.0, "lon": -105.0, "radius_m": 10, "extra": 1}],
            [{"lat": 40.0, "lon": -105.0, "radius_m": 10, "name": 5}],
            nine,
        ):
            with self.subTest(keep_out=keep_out):
                with self.assertRaises(DroneError):
                    self.center.add_drone("Bad Zones", keep_out=keep_out)
                    self.center.update_drone(self.drone["id"], keep_out=keep_out)

    def test_old_records_load_with_keep_out_defaults(self):
        state = {
            "version": 1,
            "drones": [
                {
                    "id": "drone-old",
                    "name": "Old",
                    "kind": "simulator",
                    "endpoint": "",
                    "serial": "",
                    "camera_url": "",
                    "notes": "",
                    "geofence": None,
                    "capabilities": {"speaker": False, "microphone": False},
                    "created_at": 1.0,
                    "updated_at": 1.0,
                }
            ],
            "missions": [],
            "telemetry": {},
        }
        self.center.state_dir.mkdir(parents=True, exist_ok=True)
        self.center.state_file.write_text(json.dumps(state), encoding="utf-8")
        old = self.center.get_drone("drone-old")
        self.assertEqual(old["keep_out"], [])
        self.assertFalse(old["person_rule"])
        self.assertFalse(drone_person_rule(old))

    def test_route_through_keep_out_zone_is_refused(self):
        drone = self.center.add_drone(
            "Fenced",
            geofence={"center": {"lat": 40.0, "lon": -105.0}, "radius_m": 500},
            keep_out=[
                {
                    "name": "Neighbour's house",
                    "lat": 40.001,
                    "lon": -105.0,
                    "radius_m": 30,
                }
            ],
        )
        inside = self.center.add_drone(
            "Fenced Ten",
            geofence={"center": {"lat": 40.0, "lon": -105.0}, "radius_m": 500},
            keep_out=[
                {"name": "Pen", "lat": 40.001, "lon": -105.0, "radius_m": 10}
            ],
        )
        # The waypoint itself sits inside the zone.
        with self.assertRaises(DroneError):
            self.center.plan_mission(inside["id"], [{"lat": 40.001, "lon": -105.0}])
        # Both ends are outside the zone, but the leg passes through it.
        with self.assertRaises(DroneError) as caught:
            self.center.plan_mission(
                drone["id"],
                [
                    {"lat": 40.0, "lon": -105.0},
                    {"lat": 40.002, "lon": -105.0},
                ],
            )
        self.assertIn("keep-out zone", str(caught.exception))
        self.assertIn("Neighbour's house", str(caught.exception))
        self.assertEqual(self.center.missions(drone["id"]), [])
        # A route that stays clear of the zone is accepted.
        clear = self.center.plan_mission(
            drone["id"],
            [
                {"lat": 40.0, "lon": -105.0},
                {"lat": 40.002, "lon": -104.9985},
            ],
        )
        self.assertEqual(clear["status"], "planned")

    def test_preflight_blocks_route_through_new_keep_out_zone(self):
        mission = self.plan(
            waypoints=[
                {"lat": 40.0, "lon": -105.0},
                {"lat": 40.002, "lon": -105.0},
            ]
        )
        report = self.center.preflight(mission["id"])
        self.assertTrue(report["ok"], report)
        keep = next(item for item in report["checks"] if item["id"] == "keep_out")
        self.assertEqual(keep["label"], "Keep-out zones")
        self.assertTrue(keep["ok"])
        self.assertIn("No keep-out zones", keep["detail"])

        self.center.update_drone(
            self.drone["id"],
            keep_out=[{"name": "Road", "lat": 40.001, "lon": -105.0, "radius_m": 25}],
        )
        blocked = self.center.preflight(mission["id"])
        self.assertFalse(blocked["ok"])
        keep = next(item for item in blocked["checks"] if item["id"] == "keep_out")
        self.assertFalse(keep["ok"])
        self.assertIn("Road", keep["detail"])

        self.center.update_drone(
            self.drone["id"],
            keep_out=[{"name": "Far", "lat": 40.004, "lon": -104.997, "radius_m": 20}],
        )
        allowed = self.center.preflight(mission["id"])
        self.assertTrue(allowed["ok"], allowed)
        keep = next(item for item in allowed["checks"] if item["id"] == "keep_out")
        self.assertTrue(keep["ok"])
        self.assertIn("1 keep-out zone", keep["detail"])


class WeatherMarginTests(BaseDroneTest):
    def test_weather_multiplier_values(self):
        self.assertEqual(weather_multiplier(), 1.0)
        self.assertEqual(weather_multiplier(0.0, 15.0), 1.0)
        self.assertEqual(weather_multiplier(10.0, 15.0), 1.4)
        self.assertEqual(weather_multiplier(0.0, 0.0), 1.1)
        self.assertEqual(weather_multiplier(5.0, 5.0), 1.25)
        self.assertEqual(weather_multiplier(25.0, -30.0), 2.4)
        # Bad values are clamped or ignored instead of crashing a flight report.
        self.assertEqual(weather_multiplier("bad", None), 1.0)
        self.assertEqual(weather_multiplier(99.0, 99.0), 2.0)

    def test_wind_and_cold_raise_battery_estimate_only(self):
        base = self.plan()
        self.assertEqual(base["wind_mps"], 0.0)
        self.assertEqual(base["temp_c"], 15.0)
        self.assertEqual(base["battery_multiplier"], 1.0)
        base_energy = (
            BATTERY_BASE_PERCENT
            + BATTERY_PER_KM_PERCENT * (base["distance_m"] / 1000.0)
            + BATTERY_PER_MINUTE_PERCENT * (base["estimated_seconds"] / 60.0)
        )
        self.assertEqual(base["battery_estimate_percent"], round(base_energy, 1))

        windy = self.plan(wind_mps=10, temp_c=15)
        self.assertEqual(windy["wind_mps"], 10.0)
        self.assertEqual(windy["battery_multiplier"], 1.4)
        self.assertEqual(windy["estimated_seconds"], base["estimated_seconds"])
        self.assertEqual(
            windy["battery_estimate_percent"], round(base_energy * 1.4, 1)
        )
        cold = self.plan(wind_mps=0, temp_c=-10)
        self.assertEqual(cold["battery_multiplier"], 1.2)
        self.assertEqual(
            cold["battery_estimate_percent"], round(base_energy * 1.2, 1)
        )

    def test_weather_values_are_validated(self):
        for kwargs in (
            {"wind_mps": -1},
            {"wind_mps": 26},
            {"wind_mps": "strong"},
            {"wind_mps": True},
            {"temp_c": -31},
            {"temp_c": 51},
            {"temp_c": "cold"},
            {"temp_c": False},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(DroneError):
                    self.plan(**kwargs)

    def test_strong_wind_can_refuse_a_route_that_fits_in_calm_weather(self):
        waypoints = [
            {"lat": 40.0, "lon": -105.0},
            {"lat": 40.0333, "lon": -105.0},
        ]
        geofence = {"center": {"lat": 40.0, "lon": -105.0}, "radius_m": 5000}
        calm = self.plan(waypoints=waypoints, geofence=geofence)
        self.assertLessEqual(
            calm["battery_estimate_percent"], MAX_PLANNED_BATTERY_PERCENT
        )
        with self.assertRaises(DroneError) as caught:
            self.plan(waypoints=waypoints, geofence=geofence, wind_mps=25.0)
        self.assertIn("battery", str(caught.exception).lower())

    def test_preflight_battery_check_uses_weather_factor(self):
        calm = self.plan()
        windy = self.plan(wind_mps=10.0)
        self.assertGreater(
            windy["battery_estimate_percent"], calm["battery_estimate_percent"]
        )
        needed = windy["battery_estimate_percent"] + MIN_BATTERY_RESERVE_PERCENT
        self.center.set_simulated_telemetry(
            self.drone["id"], battery_percent=needed - 0.5
        )
        report = self.center.preflight(windy["id"])
        failed = {item["id"] for item in report["checks"] if not item["ok"]}
        self.assertIn("battery", failed)
        check = next(item for item in report["checks"] if item["id"] == "battery")
        self.assertIn("weather factor", check["detail"])
        self.center.set_simulated_telemetry(
            self.drone["id"], battery_percent=needed + 0.5
        )
        report = self.center.preflight(windy["id"])
        self.assertTrue(report["ok"], report)


if __name__ == "__main__":
    unittest.main()
