"""Tests for state-sense watch rules: store, matching, alerts, incidents, routes."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List

from offgrid.drone_agent import DroneAgents, normalize_surroundings
from offgrid.drone_autopilot import DroneAutopilot
from offgrid.drone_center import DroneCenter
from offgrid.drone_watch import (
    DEFAULT_SEVERITY,
    DroneWatchError,
    DroneWatches,
    MAX_WATCHES,
    MAX_WATCH_ALERTS,
)
from offgrid.security_center import SecurityCenter
from tests.test_control_followups import FollowupCase, _get, _post

REPO_ROOT = Path(__file__).resolve().parents[1]
CENTER = {"lat": 40.0, "lon": -105.0}
FENCE = {"center": CENTER, "radius_m": 400.0}
NORTH = {"lat": 40.0005, "lon": -105.0}
NOW = 1_700_000_000.0


class FakeClock:
    def __init__(self, start: float = NOW) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> float:
        self.now += seconds
        return self.now


class WatchCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-watch-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "workspace"
        self.root.mkdir(parents=True, exist_ok=True)
        self.clock = FakeClock()
        self.center = DroneCenter(self.root, clock=self.clock)
        self.agents = DroneAgents(self.root, drones=self.center, clock=self.clock)
        self.security = SecurityCenter(self.root, clock=self.clock)
        self.watches = DroneWatches(
            self.root,
            drones=self.center,
            agents=self.agents,
            security=self.security,
            clock=self.clock,
        )
        self.counter = 0

    @property
    def state_file(self) -> Path:
        return self.root / ".offgrid" / "command-center" / "drone-watches.json"

    def add_drone(self, name: str = "Field rig", *, agent: bool = True) -> Dict[str, Any]:
        drone = self.center.add_drone(name=name, kind="simulator", geofence=FENCE)
        if agent:
            self.agents.save_agent(
                drone["id"], name="Huginn", role="Fence watch companion", style="calm"
            )
        return drone

    def add_sense(self, drone_id: str, kind: str, name: str) -> Dict[str, Any]:
        return self.agents.add_attachment(drone_id, kind=kind, name=name)

    def add_watch(self, drone_id: str, sense_id: str, **kwargs: Any) -> Dict[str, Any]:
        options: Dict[str, Any] = {
            "operator": "above",
            "value": 1,
            "action": "alert",
        }
        options.update(kwargs)
        return self.watches.add_watch(drone_id, sense_id=sense_id, **options)

    def plan(self, drone_id: str, waypoints: List[Dict[str, float]] | None = None) -> Dict[str, Any]:
        return self.center.plan_mission(
            drone_id=drone_id,
            waypoints=waypoints or [NORTH],
            altitude_m=30.0,
            speed_mps=5.0,
            purpose="inspection",
            payload="camera",
        )

    def event_kinds(self) -> List[str]:
        return [str(item.get("kind") or "") for item in self.security.events(50)]

    def log_kinds(self) -> List[str]:
        return [
            str(item.get("kind") or "")
            for item in self.center.mission_log(limit=50)
            if str(item.get("kind") or "").startswith("watch_")
        ]


# ---------------------------------------------------------------------------
# Rule store and validation
# ---------------------------------------------------------------------------


class WatchStoreTests(WatchCase):
    def test_add_list_persist_and_remove_rules(self) -> None:
        drone = self.add_drone()
        sonar = self.add_sense(drone["id"], "sonar", "Front sonar")
        watch = self.add_watch(
            drone["id"],
            sonar["id"],
            operator="below",
            value=1.5,
            field="front_m",
            action="incident",
            severity="high",
            name="Obstacle near",
            message="Keep clear of the nose",
            cooldown_s=30,
        )
        self.assertTrue(watch["id"].startswith("watch-"))
        self.assertEqual(watch["drone_id"], drone["id"])
        self.assertEqual(watch["sense_id"], sonar["id"])
        self.assertEqual(watch["sense_kind"], "sonar")
        self.assertEqual(watch["sense_name"], "Front sonar")
        self.assertEqual(watch["field"], "front")
        self.assertEqual(watch["operator"], "below")
        self.assertEqual(watch["value"], 1.5)
        self.assertEqual(watch["action"], "incident")
        self.assertEqual(watch["severity"], "high")
        self.assertEqual(watch["name"], "Obstacle near")
        self.assertEqual(watch["message"], "Keep clear of the nose")
        self.assertEqual(watch["cooldown_s"], 30.0)
        self.assertTrue(watch["enabled"])
        self.assertIsNone(watch["last_fired_at"])
        self.assertEqual(watch["fires"], 0)

        defaulted = self.add_watch(drone["id"], sonar["id"], value=25)
        self.assertEqual(defaulted["name"], "Front sonar above 25")
        self.assertEqual(defaulted["severity"], "medium")
        self.assertEqual(defaulted["cooldown_s"], 60.0)
        self.assertEqual(defaulted["value"], 25.0)
        self.assertEqual(defaulted["field"], "")
        incident = self.add_watch(
            drone["id"], sonar["id"], value=10, action="incident"
        )
        self.assertEqual(incident["severity"], DEFAULT_SEVERITY["incident"])
        self.assertEqual(incident["severity"], "high")

        watches = self.watches.watches(drone["id"])
        self.assertEqual([item["id"] for item in watches], [watch["id"], defaulted["id"], incident["id"]])
        self.assertTrue(self.state_file.is_file())
        self.assertNotIn("private", json.dumps(self.watches.catalog()).lower())

        reloaded = DroneWatches(
            self.root,
            drones=self.center,
            agents=self.agents,
            security=self.security,
            clock=self.clock,
        )
        self.assertEqual([item["id"] for item in reloaded.watches(drone["id"])], [watch["id"], defaulted["id"], incident["id"]])

        self.assertTrue(self.watches.remove_watch(drone["id"], watch["id"]))
        self.assertFalse(self.watches.remove_watch(drone["id"], watch["id"]))
        self.assertEqual(
            [item["id"] for item in self.watches.watches(drone["id"])],
            [defaulted["id"], incident["id"]],
        )
        with self.assertRaises(DroneWatchError) as caught:
            self.watches.remove_watch(drone["id"], "  ")
        self.assertIn("watch id is required", str(caught.exception))

    def test_rule_validation_refuses_bad_rules(self) -> None:
        drone = self.add_drone()
        camera = self.add_sense(drone["id"], "camera", "Nose camera")
        custom = self.add_sense(drone["id"], "custom", "Soil probe")
        sonar = self.add_sense(drone["id"], "sonar", "Front sonar")

        cases = (
            ("drone-missing", camera["id"], {}, "no saved drone"),
            (drone["id"], "", {}, "a saved sense id is required"),
            (drone["id"], None, {}, "a saved sense id is required"),
            (drone["id"], "sense-missing", {}, "no saved sense with that id"),
            (drone["id"], camera["id"], {"operator": "siren"}, "watch operator must be one of"),
            (drone["id"], camera["id"], {"operator": "above", "value": 2}, "above and below rules need"),
            (drone["id"], camera["id"], {"operator": "contains", "value": 5}, "watch value must be text"),
            (drone["id"], camera["id"], {"operator": "equals", "value": 5}, "watch value must be text"),
            (drone["id"], camera["id"], {"operator": "contains", "value": ""}, "watch value is required"),
            (drone["id"], sonar["id"], {"operator": "above", "value": "abc"}, "watch value must be a number"),
            (drone["id"], sonar["id"], {"operator": "above", "value": True}, "watch value must be a number"),
            (drone["id"], sonar["id"], {"operator": "above", "value": "nan"}, "finite"),
            (drone["id"], sonar["id"], {"operator": "above", "value": None}, "watch value must be a number"),
            (drone["id"], camera["id"], {"operator": "contains", "value": None}, "watch value is required"),
            (drone["id"], camera["id"], {"operator": "contains", "value": True}, "watch value is required"),
            (drone["id"], custom["id"], {"operator": "above", "value": 3, "field": "front"}, "watch field is only for sonar and lidar"),
            (drone["id"], sonar["id"], {"operator": "above", "value": 3, "field": "Bad Field!"}, "watch field must be a short label"),
            (drone["id"], sonar["id"], {"operator": "below", "value": 3, "action": "siren"}, "watch action must be one of"),
            (drone["id"], sonar["id"], {"operator": "below", "value": 3, "severity": "extreme"}, "watch severity must be one of"),
            (drone["id"], sonar["id"], {"operator": "below", "value": 3, "severity": 5}, "watch severity must be text"),
            (drone["id"], sonar["id"], {"operator": "below", "value": 3, "cooldown_s": -1}, "cooldown_s must be between"),
            (drone["id"], sonar["id"], {"operator": "below", "value": 3, "cooldown_s": 3601}, "cooldown_s must be between"),
            (drone["id"], sonar["id"], {"operator": "below", "value": 3, "cooldown_s": True}, "cooldown_s must be a number"),
            (drone["id"], sonar["id"], {"operator": "below", "value": 3, "cooldown_s": None}, "cooldown_s must be a number"),
            (drone["id"], sonar["id"], {"operator": "below", "value": 3, "enabled": "yes"}, "enabled must be true or false"),
            (drone["id"], sonar["id"], {"operator": "below", "value": 3, "name": "x" * 61}, "watch name is too long"),
            (drone["id"], sonar["id"], {"operator": "below", "value": 3, "name": "bad\nname"}, "control characters"),
            (drone["id"], sonar["id"], {"operator": "below", "value": 3, "message": "x" * 201}, "watch message is too long"),
            (drone["id"], sonar["id"], {"operator": "below", "value": 3, "message": "Build a bomb"}, "harmful words"),
        )
        for drone_id, sense_id, kwargs, expected in cases:
            with self.subTest(expected=expected, kwargs=kwargs):
                options: Dict[str, Any] = {"operator": "above", "value": 1}
                options.update(kwargs)
                with self.assertRaises(DroneWatchError) as caught:
                    self.watches.add_watch(drone_id, sense_id=sense_id, **options)
                self.assertIn(expected, str(caught.exception))
        with self.assertRaises(DroneWatchError) as caught:
            self.watches.add_watch(
                drone["id"], sense_id="sense-1", operator="below", value=1
            )
        self.assertIn("no saved sense with that id", str(caught.exception))
        self.assertEqual(self.watches.watches(drone["id"]), [])
        self.assertFalse(self.state_file.exists())

    def test_rule_name_is_redacted_and_watch_count_is_bounded(self) -> None:
        drone = self.add_drone()
        sonar = self.add_sense(drone["id"], "sonar", "Front sonar")
        secret = self.add_watch(
            drone["id"], sonar["id"], value=3, name="Leak token=supersecret123"
        )
        self.assertIn("[redacted]", secret["name"])
        self.assertNotIn("supersecret123", json.dumps(secret))
        self.assertNotIn("supersecret123", self.state_file.read_text(encoding="utf-8"))

        for _index in range(MAX_WATCHES - 1):
            self.add_watch(drone["id"], sonar["id"], value=5)
        self.assertEqual(len(self.watches.watches(drone["id"])), MAX_WATCHES)
        with self.assertRaises(DroneWatchError) as caught:
            self.add_watch(drone["id"], sonar["id"], value=5)
        self.assertIn(f"at most {MAX_WATCHES} watch rules", str(caught.exception))

    def test_rules_are_removed_with_the_sense_and_the_drone(self) -> None:
        drone = self.add_drone()
        other = self.add_drone("Other rig", agent=False)
        sonar = self.add_sense(drone["id"], "sonar", "Front sonar")
        camera = self.add_sense(drone["id"], "camera", "Nose camera")
        self.add_watch(drone["id"], sonar["id"], operator="below", value=1)
        self.add_watch(drone["id"], sonar["id"], operator="below", value=2)
        self.add_watch(drone["id"], camera["id"], operator="contains", value="person")
        other_camera = self.add_sense(other["id"], "camera", "Cam")
        self.add_watch(other["id"], other_camera["id"], operator="contains", value="person")

        self.assertEqual(self.watches.remove_for_sense(drone["id"], sonar["id"]), 2)
        remaining = self.watches.watches(drone["id"])
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0]["sense_id"], camera["id"])
        self.assertEqual(self.watches.remove_for_sense(drone["id"], sonar["id"]), 0)
        self.assertEqual(self.watches.remove_for_sense("drone-missing", sonar["id"]), 0)

        self.assertTrue(self.watches.remove_for_drone(drone["id"]))
        self.assertFalse(self.watches.remove_for_drone(drone["id"]))
        self.assertFalse(self.watches.remove_for_drone("drone-missing"))
        self.assertEqual(self.watches.watches(drone["id"]), [])
        self.assertEqual(len(self.watches.watches(other["id"])), 1)

    def test_corrupt_or_unexpected_state_is_handled(self) -> None:
        drone = self.add_drone()
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text("{not json", encoding="utf-8")
        self.assertEqual(self.watches.watches(drone["id"]), [])
        backup = self.state_file.with_name(self.state_file.name + ".corrupt")
        self.assertTrue(backup.is_file())
        self.assertFalse(self.state_file.exists())

        self.state_file.write_text(
            json.dumps({"version": 99, "drones": {}}), encoding="utf-8"
        )
        with self.assertRaises(DroneWatchError) as caught:
            self.watches.watches(drone["id"])
        self.assertIn("unexpected format or version", str(caught.exception))
        view = self.watches.views([drone])[drone["id"]]
        self.assertEqual(view, {"watches": [], "watch_alerts": []})

        broken = {
            "version": 1,
            "drones": {
                drone["id"]: {
                    "watches": [
                        {"id": "watch-bad", "operator": "siren", "action": "alert", "sense_id": "sense-1"},
                        {"id": "watch-bad2", "operator": "above", "action": "alert", "sense_id": "sense-1", "value": "hot"},
                        {"id": "nope", "operator": "above", "action": "alert", "sense_id": "sense-1", "value": 1},
                        {
                            "id": "watch-secret",
                            "operator": "contains",
                            "action": "alert",
                            "sense_id": "sense-1",
                            "value": "badge token=topsecret789",
                            "name": "n" * 500,
                            "message": "token=topsecret789",
                            "sense_kind": "camera\x00",
                            "sense_name": "token=topsecret789 " + "s" * 500,
                            "field": "F" * 500,
                            "last_detail": "token=topsecret789 " + "d" * 900,
                            "last_reading": "token=topsecret789 " + "r" * 900,
                            "last_event_id": "e" * 500,
                        },
                    ],
                    "alerts": [
                        "bad",
                        {
                            "id": "alert-1",
                            "title": "t" * 5000,
                            "detail": "token=topsecret456 " + "d" * 900,
                            "reading": "r" * 900,
                            "action": "siren",
                            "severity": "extreme",
                        },
                        {"id": "not-an-alert"},
                    ],
                }
            },
        }
        self.state_file.write_text(json.dumps(broken), encoding="utf-8")
        loaded_watches = self.watches.watches(drone["id"])
        self.assertEqual([item["id"] for item in loaded_watches], ["watch-secret"])
        loaded_watch = loaded_watches[0]
        self.assertNotIn("topsecret789", json.dumps(loaded_watch))
        self.assertEqual(len(loaded_watch["name"]), 60)
        self.assertLessEqual(len(loaded_watch["message"]), 200)
        self.assertLessEqual(len(loaded_watch["value"]), 100)
        self.assertEqual(loaded_watch["sense_kind"], "camera")
        self.assertLessEqual(len(loaded_watch["sense_name"]), 60)
        self.assertLessEqual(len(loaded_watch["field"]), 20)
        self.assertLessEqual(len(loaded_watch["last_detail"]), 240)
        self.assertLessEqual(len(loaded_watch["last_reading"]), 160)
        self.assertLessEqual(len(loaded_watch["last_event_id"]), 40)
        self.assertIn("[redacted]", loaded_watch["last_detail"])
        self.assertEqual(loaded_watch["fires"], 0)
        loaded_alerts = self.watches.alerts(drone["id"])
        self.assertEqual([item["id"] for item in loaded_alerts], ["alert-1"])
        loaded = loaded_alerts[0]
        self.assertEqual(loaded["action"], "alert")
        self.assertEqual(loaded["severity"], "medium")
        self.assertEqual(len(loaded["title"]), 120)
        self.assertLessEqual(len(loaded["detail"]), 240)
        self.assertLessEqual(len(loaded["reading"]), 160)
        self.assertNotIn("topsecret456", json.dumps(loaded))
        self.assertIn("[redacted]", loaded["detail"])


# ---------------------------------------------------------------------------
# Matching, alerts, and incidents
# ---------------------------------------------------------------------------


class WatchMatchTests(WatchCase):
    def test_sonar_rule_raises_alert_with_event_log_and_memory(self) -> None:
        drone = self.add_drone()
        sonar = self.add_sense(drone["id"], "sonar", "Front sonar")
        rule = self.add_watch(
            drone["id"],
            sonar["id"],
            operator="below",
            value=1.5,
            field="front",
            name="Obstacle close",
            message="Something is near the nose",
            cooldown_s=60,
        )
        self.assertEqual(rule["severity"], "medium")

        clear = self.watches.evaluate(drone["id"], {"sonar": {"front_m": 2.0}})
        self.assertTrue(clear["ok"])
        self.assertEqual((clear["evaluated"], clear["matched"], clear["skipped"]), (1, 0, 0))
        self.assertEqual(clear["fired"], [])
        self.assertEqual(self.security.events(20), [])
        self.assertEqual(self.log_kinds(), [])
        self.assertFalse(self.watches.watches(drone["id"])[0]["last_matched"])

        first = self.watches.evaluate(drone["id"], {"sonar": {"front_m": 0.8}})
        self.assertEqual((first["evaluated"], first["matched"]), (1, 1))
        self.assertEqual(len(first["fired"]), 1)
        alert = first["fired"][0]
        self.assertTrue(alert["id"].startswith("alert-"))
        self.assertEqual(alert["watch_id"], rule["id"])
        self.assertEqual(alert["action"], "alert")
        self.assertEqual(alert["severity"], "medium")
        self.assertEqual(alert["title"], "Field rig: Obstacle close")
        self.assertEqual(alert["reading"], "front 0.8 m")
        self.assertIn("Rule: Front sonar front below 1.5", alert["detail"])
        self.assertIn("Reading: front 0.8 m", alert["detail"])
        self.assertIn("Message: Something is near the nose", alert["detail"])
        self.assertIn("Agent: Huginn", alert["detail"])
        self.assertEqual(alert["agent"], "Huginn")
        self.assertEqual(alert["at"], NOW)
        self.assertEqual(alert["mission_id"], "")

        events = self.security.events(20)
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event["kind"], "alert")
        self.assertEqual(event["severity"], "medium")
        self.assertEqual(event["title"], "Field rig: Obstacle close")
        self.assertIn("Rule: Front sonar front below 1.5", event["detail"])
        self.assertEqual(event["id"], alert["event_id"])
        self.assertFalse(event["acknowledged"])

        log = [
            item
            for item in self.center.mission_log(limit=50)
            if item.get("kind") == "watch_alert"
        ]
        self.assertEqual([item["kind"] for item in log], ["watch_alert"])
        self.assertEqual(log[0]["drone_id"], drone["id"])
        self.assertEqual(log[0]["mode"], "watch")
        self.assertIs(log[0]["ok"], True)
        self.assertIn("Field rig: Obstacle close", log[0]["detail"])

        watches = self.watches.watches(drone["id"])
        stored = watches[0]
        self.assertTrue(stored["last_matched"])
        self.assertEqual(stored["fires"], 1)
        self.assertEqual(stored["last_fired_at"], NOW)
        self.assertEqual(stored["last_event_id"], event["id"])
        self.assertEqual(stored["last_reading"], "front 0.8 m")
        self.assertIn("Reading: front 0.8 m", stored["last_detail"])
        self.assertIn("Message: Something is near the nose", stored["last_detail"])

        memories = self.agents.memories(drone["id"])
        watch_notes = [item for item in memories if item["kind"] == "watch"]
        self.assertEqual(len(watch_notes), 1)
        self.assertIn("Watch alert: Field rig: Obstacle close", watch_notes[0]["text"])
        self.assertIn("front 0.8 m", watch_notes[0]["text"])

        self.clock.advance(10.0)
        suppressed = self.watches.evaluate(drone["id"], {"sonar": {"front_m": 0.8}})
        self.assertEqual(suppressed["matched"], 1)
        self.assertEqual(suppressed["suppressed"], 1)
        self.assertEqual(suppressed["fired"], [])
        self.assertEqual(len(self.security.events(20)), 1)
        self.assertEqual(self.watches.watches(drone["id"])[0]["fires"], 1)

        self.clock.advance(50.0)
        second = self.watches.evaluate(drone["id"], {"sonar": {"front_m": 0.8}})
        self.assertEqual(len(second["fired"]), 1)
        self.assertEqual(len(self.security.events(20)), 2)
        self.assertEqual(self.watches.watches(drone["id"])[0]["fires"], 2)
        self.assertEqual(len(self.watches.alerts(drone["id"])), 2)

        quiet = self.watches.evaluate(drone["id"], {"sonar": {"front_m": 3.0}})
        self.assertEqual(quiet["matched"], 0)
        self.assertFalse(self.watches.watches(drone["id"])[0]["last_matched"])

        self.clock.advance(61.0)
        third = self.watches.evaluate(drone["id"], {"sonar": {"front_m": 0.8}})
        self.assertEqual(len(third["fired"]), 1)
        self.assertEqual(self.watches.watches(drone["id"])[0]["fires"], 3)

    def test_clock_rollback_does_not_suppress_alerts(self) -> None:
        drone = self.add_drone()
        camera = self.add_sense(drone["id"], "camera", "Nose camera")
        self.add_watch(
            drone["id"], camera["id"], operator="contains", value="person", cooldown_s=60
        )
        first = self.watches.evaluate(drone["id"], {"camera": "One person at the gate"})
        self.assertEqual(len(first["fired"]), 1)
        self.clock.advance(-10.0)
        rolled = self.watches.evaluate(drone["id"], {"camera": "One person at the gate"})
        self.assertEqual(rolled["suppressed"], 0)
        self.assertEqual(len(rolled["fired"]), 1)
        self.assertEqual(self.watches.watches(drone["id"])[0]["fires"], 2)

    def test_long_readings_truncate_instead_of_failing(self) -> None:
        drone = self.add_drone()
        camera = self.add_sense(drone["id"], "camera", "Nose camera")
        sonar = self.add_sense(drone["id"], "sonar", "Front sonar")
        self.add_watch(
            drone["id"], sonar["id"], operator="below", value=1.0, field="front", cooldown_s=0
        )
        sonar_result = self.watches.evaluate(
            drone["id"], {"sonar": {"lines": ["x" * 190, "y" * 190], "front_m": 0.5}}
        )
        self.assertEqual(sonar_result["matched"], 1)
        alert = sonar_result["fired"][0]
        self.assertLessEqual(len(alert["reading"]), 160)
        self.assertLessEqual(len(alert["detail"]), 240)
        self.assertIn("Reading: " + alert["reading"], alert["detail"])
        self.assertEqual(self.event_kinds(), ["alert"])

        self.watches.remove_watch(drone["id"], self.watches.watches(drone["id"])[0]["id"])
        self.add_watch(drone["id"], camera["id"], operator="contains", value="person", cooldown_s=0)
        camera_result = self.watches.evaluate(
            drone["id"], {"camera": ["x" * 190, "one person here"]}
        )
        self.assertEqual(camera_result["matched"], 1)
        camera_alert = camera_result["fired"][0]
        self.assertEqual(camera_alert["reading"], "x" * 160)
        self.assertLessEqual(len(camera_alert["detail"]), 240)
        self.assertEqual(self.event_kinds(), ["alert", "alert"])
        stored = self.watches.watches(drone["id"])[0]
        self.assertLessEqual(len(stored["last_reading"]), 160)
        self.assertLessEqual(len(stored["last_detail"]), 240)

    def test_field_selection_and_text_operators(self) -> None:
        drone = self.add_drone()
        sonar = self.add_sense(drone["id"], "sonar", "Front sonar")
        lidar = self.add_sense(drone["id"], "lidar", "Top lidar")
        rear = self.add_watch(
            drone["id"], sonar["id"], operator="below", value=1.0, field="rear_m", cooldown_s=0
        )
        self.assertEqual(rear["field"], "rear")

        front_only = self.watches.evaluate(drone["id"], {"sonar": {"front_m": 0.4, "rear_m": 2.0}})
        self.assertEqual((front_only["matched"], front_only["skipped"]), (0, 0))
        rear_close = self.watches.evaluate(drone["id"], {"sonar": {"front_m": 0.4, "rear_m": 0.6}})
        self.assertEqual(rear_close["matched"], 1)
        self.assertEqual(rear_close["fired"][0]["reading"], "front 0.4 m; rear 0.6 m")

        left = self.add_watch(
            drone["id"], sonar["id"], operator="below", value=1.0, field="left", cooldown_s=0
        )
        missing_field = self.watches.evaluate(drone["id"], {"sonar": {"front_m": 0.4}})
        self.assertEqual(missing_field["evaluated"], 2)
        self.assertEqual(missing_field["skipped"], 2)
        self.assertEqual(missing_field["matched"], 0)
        self.assertEqual(missing_field["fired"], [])
        self.assertTrue(self.watches.remove_watch(drone["id"], left["id"]))

        nearest = self.add_watch(
            drone["id"], sonar["id"], operator="below", value=1.0, cooldown_s=0
        )
        self.watches.remove_watch(drone["id"], rear["id"])
        nearest_hit = self.watches.evaluate(drone["id"], {"sonar": {"front_m": 1.5, "rear_m": 0.7}})
        self.assertEqual(nearest_hit["matched"], 1)
        self.assertIn("front 1.5 m; rear 0.7 m", nearest_hit["fired"][0]["reading"])
        no_rear = self.watches.evaluate(drone["id"], {"sonar": {"front_m": 1.5}})
        self.assertEqual(no_rear["matched"], 0)

        contains = self.add_watch(
            drone["id"], lidar["id"], operator="contains", value="Clear", cooldown_s=0
        )
        self.watches.remove_watch(drone["id"], nearest["id"])
        text_clear = self.watches.evaluate(drone["id"], {"lidar": "Path clear ahead"})
        self.assertEqual(text_clear["matched"], 1)
        self.assertEqual(text_clear["fired"][0]["reading"], "Path clear ahead")
        self.assertEqual(
            self.watches.evaluate(drone["id"], {"lidar": {"nearest_m": 3.0}})["matched"], 0
        )
        self.assertTrue(self.watches.remove_watch(drone["id"], contains["id"]))

        front_text = self.add_watch(
            drone["id"], sonar["id"], operator="contains", value="front", cooldown_s=0
        )
        self.assertEqual(
            self.watches.evaluate(drone["id"], {"sonar": {"front_m": 2.0, "rear_m": 0.6}})["matched"],
            1,
        )
        self.assertTrue(self.watches.remove_watch(drone["id"], front_text["id"]))

        scoped = self.add_watch(
            drone["id"], sonar["id"], operator="contains", value="2 m", field="rear", cooldown_s=0
        )
        self.assertEqual(
            self.watches.evaluate(
                drone["id"], {"sonar": {"front_m": 2.0, "rear_m": 5.0}}
            )["matched"],
            0,
        )
        self.assertEqual(
            self.watches.evaluate(
                drone["id"], {"sonar": {"front_m": 5.0, "rear_m": 2.0}}
            )["matched"],
            1,
        )
        self.assertTrue(self.watches.remove_watch(drone["id"], scoped["id"]))

        equals = self.add_watch(
            drone["id"], lidar["id"], operator="equals", value="Clear ahead", cooldown_s=0
        )
        self.assertEqual(self.watches.evaluate(drone["id"], {"lidar": "Clear ahead"})["matched"], 1)
        self.assertEqual(self.watches.evaluate(drone["id"], {"lidar": "Path clear ahead"})["matched"], 0)
        self.assertEqual(self.watches.evaluate(drone["id"], {"lidar": {"nearest_m": 2.0}})["matched"], 0)
        self.assertTrue(self.watches.remove_watch(drone["id"], equals["id"]))

        numeric_equals = self.add_watch(
            drone["id"], lidar["id"], operator="equals", value="2.5", cooldown_s=0
        )
        self.assertEqual(numeric_equals["value"], 2.5)
        self.assertEqual(self.watches.evaluate(drone["id"], {"lidar": {"nearest_m": 2.5}})["matched"], 1)
        self.assertEqual(self.watches.evaluate(drone["id"], {"lidar": {"nearest_m": 3.0}})["matched"], 0)

    def test_custom_camera_and_wifi_rules(self) -> None:
        drone = self.add_drone()
        soil = self.add_sense(drone["id"], "custom", "Soil probe")
        gate = self.add_sense(drone["id"], "custom", "Gate contact")
        camera = self.add_sense(drone["id"], "camera", "Nose camera")
        wifi = self.add_sense(drone["id"], "wifi", "Wi-Fi scanner")

        dry = self.add_watch(drone["id"], soil["id"], operator="below", value=20, cooldown_s=0)
        hit = self.watches.evaluate(
            drone["id"], {"custom": {"name": "soil", "reading": "18% moisture"}}
        )
        self.assertEqual(hit["matched"], 1)
        self.assertEqual(hit["fired"][0]["reading"], "18% moisture")
        wet = self.watches.evaluate(
            drone["id"], {"custom": {"name": "soil", "reading": "42% moisture"}}
        )
        self.assertEqual(wet["matched"], 0)
        self.assertTrue(self.watches.remove_watch(drone["id"], dry["id"]))

        gate_open = self.add_watch(
            drone["id"], gate["id"], operator="equals", value="OPEN", cooldown_s=0
        )
        self.assertEqual(
            self.watches.evaluate(
                drone["id"], {"custom": [{"name": "Gate contact", "reading": "open"}]}
            )["matched"],
            1,
        )
        self.assertEqual(
            self.watches.evaluate(
                drone["id"], {"custom": [{"name": "Gate contact", "reading": "closed"}]}
            )["matched"],
            0,
        )
        self.assertTrue(self.watches.remove_watch(drone["id"], gate_open["id"]))

        closed = self.add_watch(
            drone["id"], gate["id"], operator="not_contains", value="closed", cooldown_s=0
        )
        self.assertEqual(
            self.watches.evaluate(
                drone["id"], {"custom": [{"name": "Gate contact", "reading": "open"}]}
            )["matched"],
            1,
        )
        self.assertEqual(
            self.watches.evaluate(
                drone["id"], {"custom": [{"name": "Gate contact", "reading": "CLOSED"}]}
            )["matched"],
            0,
        )
        self.assertTrue(self.watches.remove_watch(drone["id"], closed["id"]))

        tank = self.add_sense(drone["id"], "custom", "Tank level")
        empty = self.add_watch(drone["id"], tank["id"], operator="equals", value=0, cooldown_s=0)
        self.assertEqual(
            self.watches.evaluate(
                drone["id"], {"custom": [{"name": "Tank level", "reading": "0"}]}
            )["matched"],
            1,
        )
        self.assertEqual(
            self.watches.evaluate(
                drone["id"], {"custom": [{"name": "Tank level", "reading": "full"}]}
            )["matched"],
            0,
        )
        self.assertTrue(self.watches.remove_watch(drone["id"], empty["id"]))

        person = self.add_watch(
            drone["id"], camera["id"], operator="contains", value="person", cooldown_s=0
        )
        self.assertEqual(
            self.watches.evaluate(
                drone["id"], {"camera": ["One person at the north gate"]}
            )["matched"],
            1,
        )
        self.assertEqual(
            self.watches.evaluate(drone["id"], {"camera": ["Empty yard"]})["matched"], 0
        )
        self.assertTrue(self.watches.remove_watch(drone["id"], person["id"]))

        unknown = self.add_watch(
            drone["id"], wifi["id"], operator="not_contains", value="unknown", cooldown_s=0
        )
        self.assertEqual(
            self.watches.evaluate(
                drone["id"], {"wifi": "3 nearby networks, signal steady"}
            )["matched"],
            1,
        )
        self.assertEqual(
            self.watches.evaluate(
                drone["id"], {"wifi": "3 nearby networks, one Unknown device"}
            )["matched"],
            0,
        )
        self.assertTrue(self.watches.remove_watch(drone["id"], unknown["id"]))

    def test_incident_action_logs_an_incident_and_mission_context(self) -> None:
        drone = self.add_drone()
        camera = self.add_sense(drone["id"], "camera", "Nose camera")
        mission = self.plan(drone["id"])
        rule = self.add_watch(
            drone["id"],
            camera["id"],
            operator="contains",
            value="smoke",
            action="incident",
            name="Possible smoke",
            cooldown_s=0,
        )
        self.assertEqual(rule["severity"], "high")
        result = self.watches.evaluate(
            drone["id"],
            {"camera": "Smoke near the kitchen window"},
            mission_id=mission["id"],
        )
        alert = result["fired"][0]
        self.assertEqual(alert["action"], "incident")
        self.assertEqual(alert["severity"], "high")
        self.assertEqual(alert["mission_id"], mission["id"])
        self.assertIn("Mission: " + mission["id"], alert["detail"])
        events = self.security.events(20)
        self.assertEqual(events[-1]["kind"], "incident")
        self.assertEqual(events[-1]["severity"], "high")
        self.assertIn("Mission: " + mission["id"], events[-1]["detail"])
        self.assertEqual(self.log_kinds(), ["watch_incident"])
        self.assertEqual(self.center.get_mission(mission["id"])["status"], "planned")

        second = self.add_watch(
            drone["id"],
            camera["id"],
            operator="contains",
            value="fire",
            action="incident",
            severity="critical",
            cooldown_s=0,
        )
        self.watches.remove_watch(drone["id"], rule["id"])
        self.assertTrue(second)
        fired = self.watches.evaluate(drone["id"], {"camera": "Small fire by the shed"})
        self.assertEqual(fired["fired"][0]["severity"], "critical")
        self.assertEqual(self.security.events(20)[-1]["severity"], "critical")

        for bad_mission, expected in (
            ("mission-missing", "no saved mission"),
            ("", ""),
        ):
            if not bad_mission:
                continue
            with self.subTest(bad_mission=bad_mission):
                with self.assertRaises(DroneWatchError) as caught:
                    self.watches.evaluate(
                        drone["id"], {"camera": "x"}, mission_id=bad_mission
                    )
                self.assertIn(expected, str(caught.exception))
        other = self.add_drone("Other rig", agent=False)
        other_mission = self.plan(other["id"])
        with self.assertRaises(DroneWatchError) as caught:
            self.watches.evaluate(
                drone["id"], {"camera": "x"}, mission_id=other_mission["id"]
            )
        self.assertIn("belongs to a different drone", str(caught.exception))
        with self.assertRaises(DroneWatchError) as caught:
            self.watches.evaluate(drone["id"], {"camera": "x"}, mission_id=5)
        self.assertIn("mission_id must be text", str(caught.exception))

    def test_no_agent_still_alerts_without_a_memory_note(self) -> None:
        drone = self.add_drone(agent=False)
        camera = self.add_sense(drone["id"], "camera", "Nose camera")
        self.add_watch(drone["id"], camera["id"], operator="contains", value="person")
        result = self.watches.evaluate(
            drone["id"], {"camera": "One person at the gate"}
        )
        self.assertEqual(len(result["fired"]), 1)
        alert = result["fired"][0]
        self.assertEqual(alert["agent"], "")
        self.assertNotIn("Agent:", alert["detail"])
        self.assertEqual(self.agents.memories(drone["id"]), [])
        self.assertEqual(self.event_kinds(), ["alert"])
        self.assertEqual(self.log_kinds(), ["watch_alert"])

    def test_skipped_rules_disabled_rules_bad_input_and_snapshots(self) -> None:
        drone = self.add_drone()
        sonar = self.add_sense(drone["id"], "sonar", "Front sonar")
        rule = self.add_watch(drone["id"], sonar["id"], operator="below", value=1.0)
        other_input = self.watches.evaluate(drone["id"], {"camera": "Empty yard"})
        self.assertEqual((other_input["evaluated"], other_input["skipped"], other_input["matched"]), (1, 1, 0))
        self.assertEqual(other_input["fired"], [])
        self.assertTrue(self.watches.evaluate(drone["id"], None)["ok"])
        self.assertEqual(self.watches.evaluate(drone["id"], None)["evaluated"], 0)
        with self.assertRaises(DroneWatchError) as caught:
            self.watches.evaluate(drone["id"], {"bogus": 1})
        self.assertIn("unknown fields", str(caught.exception))
        with self.assertRaises(DroneWatchError) as caught:
            self.watches.evaluate("drone-missing", {"camera": "x"})
        self.assertIn("no saved drone", str(caught.exception))

        snapshot = normalize_surroundings({"sonar": {"front_m": 0.5}})
        assert snapshot is not None
        direct = self.watches.evaluate(drone["id"], snapshot)
        self.assertEqual(direct["matched"], 1)
        self.assertEqual(len(direct["fired"]), 1)

        self.agents.remove_attachment(drone["id"], sonar["id"])
        orphaned = self.watches.evaluate(drone["id"], {"sonar": {"front_m": 0.2}})
        self.assertEqual(orphaned["skipped"], 1)
        self.assertEqual(orphaned["matched"], 0)

        camera = self.add_sense(drone["id"], "camera", "Nose camera")
        self.watches.remove_watch(drone["id"], rule["id"])
        self.add_watch(
            drone["id"], camera["id"], operator="contains", value="person", enabled=False
        )
        disabled = self.watches.evaluate(drone["id"], {"camera": "One person"})
        self.assertEqual(disabled["evaluated"], 0)
        self.assertEqual(disabled["fired"], [])

    def test_redaction_bounds_and_alert_history(self) -> None:
        drone = self.add_drone()
        camera = self.add_sense(drone["id"], "camera", "Nose camera")
        self.add_watch(
            drone["id"],
            camera["id"],
            operator="contains",
            value="badge",
            name="Badge seen",
            message="Check token=supersecret123 at the gate",
            cooldown_s=0,
        )
        result = self.watches.evaluate(
            drone["id"],
            {"camera": "Visitor badge token=topsecret456 " + "x" * 150},
        )
        alert = result["fired"][0]
        for blob in (json.dumps(alert), json.dumps(self.security.events(20)), json.dumps(self.center.mission_log(limit=50)), json.dumps(self.agents.memories(drone["id"]))):
            self.assertNotIn("supersecret123", blob)
            self.assertNotIn("topsecret456", blob)
            self.assertIn("[redacted]", blob)
        self.assertLessEqual(len(alert["reading"]), 160)
        self.assertLessEqual(len(alert["detail"]), 240)
        self.assertLessEqual(len(self.security.events(20)[0]["detail"]), 600)
        self.assertNotIn("topsecret456", self.state_file.read_text(encoding="utf-8"))

        self.watches.remove_watch(drone["id"], self.watches.watches(drone["id"])[0]["id"])
        self.add_watch(
            drone["id"],
            camera["id"],
            operator="not_contains",
            value="zzz",
            cooldown_s=0,
        )
        for _index in range(MAX_WATCH_ALERTS + 4):
            self.clock.advance(1.0)
            self.watches.evaluate(drone["id"], {"camera": "Empty yard"})
        alerts = self.watches.alerts(drone["id"])
        self.assertEqual(len(alerts), MAX_WATCH_ALERTS)
        self.assertEqual(self.watches.watches(drone["id"])[0]["fires"], MAX_WATCH_ALERTS + 4)
        self.assertEqual(self.watches.alerts(drone["id"], limit=3), alerts[-3:])
        self.assertEqual(self.watches.alerts(drone["id"], limit=0), [])
        view = self.watches.views([drone])[drone["id"]]
        self.assertEqual(len(view["watch_alerts"]), MAX_WATCH_ALERTS)
        self.assertEqual(len(view["watches"]), 1)
        self.assertEqual(self.watches.views([drone, self.add_drone("Other rig", agent=False)])[self.center.list_drones()[-1]["id"]]["watches"], [])

    def test_views_and_catalog_and_snapshot_input(self) -> None:
        drone = self.add_drone()
        other = self.add_drone("Other rig", agent=False)
        sonar = self.add_sense(drone["id"], "sonar", "Front sonar")
        rule = self.add_watch(drone["id"], sonar["id"], operator="below", value=0.9)
        self.watches.evaluate(drone["id"], {"sonar": {"front_m": 0.4}})
        view = self.watches.views([drone, other])
        self.assertEqual(list(view[drone["id"]]["watches"][0])[:3], ["id", "drone_id", "name"])
        self.assertEqual(view[drone["id"]]["watches"][0]["id"], rule["id"])
        self.assertEqual(len(view[drone["id"]]["watch_alerts"]), 1)
        self.assertEqual(view[other["id"]], {"watches": [], "watch_alerts": []})
        catalog = self.watches.catalog()
        self.assertEqual(catalog["actions"], ["alert", "incident"])
        self.assertEqual(
            catalog["operators"], ["above", "below", "equals", "contains", "not_contains"]
        )
        self.assertEqual(catalog["max_watches"], MAX_WATCHES)
        self.assertEqual(catalog["max_alerts"], MAX_WATCH_ALERTS)
        self.assertEqual(catalog["default_cooldown_s"], 60.0)
        self.assertEqual(catalog["default_severity"], {"alert": "medium", "incident": "high"})


# ---------------------------------------------------------------------------
# Auto-fly integration
# ---------------------------------------------------------------------------


class WatchAutopilotTests(WatchCase):
    def setUp(self) -> None:
        super().setUp()
        self.drone = self.add_drone()
        self.sense = self.add_sense(self.drone["id"], "custom", "Heat")
        self.autopilot = DroneAutopilot(
            self.center,
            agents=self.agents,
            clock=self.clock,
            watches=self.watches,
        )

    def test_initial_surroundings_trigger_watch_alert_in_report(self) -> None:
        self.add_watch(
            self.drone["id"],
            self.sense["id"],
            operator="above",
            value=35,
            action="incident",
            name="Heat high",
            message="Check for fire",
        )
        mission = self.plan(self.drone["id"])
        result = self.autopilot.auto_fly_mission(
            mission["id"],
            surroundings={"custom": {"name": "Heat", "reading": "41 C"}},
        )
        self.assertTrue(result["ok"], result)
        report = result["report"]
        self.assertEqual(len(report["watch_alerts"]), 1)
        alert = report["watch_alerts"][0]
        self.assertEqual(alert["title"], "Field rig: Heat high")
        self.assertEqual(alert["action"], "incident")
        self.assertEqual(alert["reading"], "41 C")
        self.assertEqual(alert["mission_id"], mission["id"])
        self.assertEqual(alert["agent"], "Huginn")
        self.assertIn("Check for fire", alert["detail"])
        self.assertEqual(report["outcome"]["waypoints_reached"], 1)
        self.assertEqual(self.event_kinds(), ["incident"])
        self.assertEqual(self.log_kinds(), ["watch_incident"])
        self.assertEqual(self.watches.watches(self.drone["id"])[0]["fires"], 1)

        before = len(self.security.events(50))
        low = self.plan(self.drone["id"])
        quiet = self.autopilot.auto_fly_mission(
            low["id"], surroundings={"custom": {"name": "Heat", "reading": "20 C"}}
        )
        self.assertTrue(quiet["ok"], quiet)
        self.assertEqual(quiet["report"]["watch_alerts"], [])
        self.assertEqual(len(self.security.events(50)), before)

    def test_fresh_sense_readings_are_checked_during_flight(self) -> None:
        self.add_watch(
            self.drone["id"],
            self.sense["id"],
            operator="above",
            value=35,
            name="Heat high",
            cooldown_s=60,
        )
        mission = self.plan(self.drone["id"], waypoints=[NORTH, CENTER])
        readings = iter(
            [
                {"custom": {"name": "Heat", "reading": "20 C"}},
                {"custom": {"name": "Heat", "reading": "40 C"}},
                {"custom": {"name": "Heat", "reading": "41 C"}},
            ]
        )
        result = self.autopilot.auto_fly_mission(
            mission["id"], sense=lambda: next(readings)
        )
        self.assertTrue(result["ok"], result)
        report = result["report"]
        self.assertEqual(report["surroundings_source"], "sense")
        self.assertEqual(len(report["watch_alerts"]), 1)
        self.assertEqual(report["watch_alerts"][0]["reading"], "40 C")
        self.assertEqual(report["outcome"]["waypoints_reached"], 2)
        self.assertEqual(report["outcome"]["safety_stop"], None)
        stored = self.watches.watches(self.drone["id"])[0]
        self.assertEqual(stored["fires"], 1)
        self.assertEqual(stored["last_matched"], True)
        self.assertEqual(self.event_kinds(), ["alert"])

    def test_default_watches_store_is_used_when_not_injected(self) -> None:
        self.add_watch(
            self.drone["id"], self.sense["id"], operator="above", value=35, name="Heat high"
        )
        mission = self.plan(self.drone["id"])
        autopilot = DroneAutopilot(self.center, agents=self.agents, clock=self.clock)
        result = autopilot.auto_fly_mission(
            mission["id"], surroundings={"custom": {"name": "Heat", "reading": "41 C"}}
        )
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(result["report"]["watch_alerts"]), 1)
        self.assertEqual(self.event_kinds(), ["alert"])
        self.assertEqual(self.watches.watches(self.drone["id"])[0]["fires"], 1)

    def test_long_multi_line_reading_in_autofly_report_truncates(self) -> None:
        camera = self.add_sense(self.drone["id"], "camera", "Nose camera")
        self.add_watch(
            self.drone["id"], camera["id"], operator="contains", value="person", name="Person seen"
        )
        mission = self.plan(self.drone["id"])
        result = self.autopilot.auto_fly_mission(
            mission["id"], surroundings={"camera": ["x" * 190, "one person here"]}
        )
        self.assertTrue(result["ok"], result)
        alerts = result["report"]["watch_alerts"]
        self.assertEqual(len(alerts), 1)
        self.assertLessEqual(len(alerts[0]["reading"]), 160)
        self.assertLessEqual(len(alerts[0]["detail"]), 240)
        self.assertEqual(alerts[0]["title"], "Field rig: Person seen")
        self.assertEqual(self.event_kinds(), ["alert"])

    def test_watch_fault_does_not_stop_the_flight(self) -> None:
        class BrokenWatches:
            def evaluate(self, *args: Any, **kwargs: Any) -> Any:
                raise RuntimeError("store token=supersecret123 failed")

        mission = self.plan(self.drone["id"])
        autopilot = DroneAutopilot(
            self.center,
            agents=self.agents,
            clock=self.clock,
            watches=BrokenWatches(),
        )
        result = autopilot.auto_fly_mission(
            mission["id"], surroundings={"custom": {"name": "Heat", "reading": "41 C"}}
        )
        self.assertTrue(result["ok"], result)
        report = result["report"]
        self.assertEqual(report["watch_alerts"], [])
        self.assertEqual(report["outcome"]["waypoints_reached"], 1)
        self.assertTrue(
            any("State-sense watch rules could not run" in note for note in report["notes"])
        )
        self.assertNotIn("supersecret123", json.dumps(result))
        self.assertIn("[redacted]", json.dumps(report["notes"]))


# ---------------------------------------------------------------------------
# Control Center routes, UI, and docs
# ---------------------------------------------------------------------------


class WatchRouteCase(FollowupCase):
    def add_drone(self, name: str = "Raven scout", kind: str = "simulator") -> Dict[str, Any]:
        status, data = _post(
            self.app,
            "/api/drones/add",
            {"name": name, "kind": kind, "geofence": FENCE},
        )
        self.assertEqual(status, 200, data)
        return data["drone"]

    def add_sense(self, drone_id: str, kind: str, name: str) -> Dict[str, Any]:
        status, data = _post(
            self.app,
            "/api/drones/attachment/add",
            {"drone_id": drone_id, "kind": kind, "name": name},
        )
        self.assertEqual(status, 200, data)
        return data["attachment"]

    def plan_mission(self, drone_id: str) -> Dict[str, Any]:
        status, data = _post(
            self.app,
            "/api/drones/plan",
            {
                "drone_id": drone_id,
                "waypoints": [NORTH],
                "altitude_m": 30.0,
                "speed_mps": 5.0,
                "purpose": "inspection",
                "payload": "camera",
            },
        )
        self.assertEqual(status, 200, data)
        return data["mission"]


class WatchRouteTests(WatchRouteCase):
    def test_watch_routes_add_check_list_and_remove(self) -> None:
        drone = self.add_drone()
        status, data = _post(
            self.app,
            "/api/drones/agent",
            {"drone_id": drone["id"], "name": "Huginn", "style": "calm"},
        )
        self.assertEqual(status, 200, data)
        soil = self.add_sense(drone["id"], "custom", "Soil probe")
        camera = self.add_sense(drone["id"], "camera", "Nose camera")

        status, data = _get(self.app, "/api/drones")
        self.assertEqual(status, 200, data)
        listed = data["drones"][0]
        self.assertEqual(listed["watches"], [])
        self.assertEqual(listed["watch_alerts"], [])
        self.assertEqual(data["watch_catalog"]["actions"], ["alert", "incident"])
        self.assertEqual(data["watch_catalog"]["max_watches"], MAX_WATCHES)

        status, data = _post(
            self.app,
            "/api/drones/watch/add",
            {
                "drone_id": drone["id"],
                "sense_id": soil["id"],
                "operator": "below",
                "value": "20",
                "action": "alert",
                "name": "Soil dry",
                "message": "Water the beds",
                "cooldown_s": 0,
            },
        )
        self.assertEqual(status, 200, data)
        watch = data["watch"]
        self.assertTrue(watch["id"].startswith("watch-"))
        self.assertEqual(watch["operator"], "below")
        self.assertEqual(watch["value"], 20.0)
        self.assertEqual(watch["action"], "alert")
        self.assertEqual(watch["severity"], "medium")
        self.assertEqual(watch["name"], "Soil dry")
        self.assertEqual(watch["message"], "Water the beds")
        self.assertEqual(len(data["watches"]), 1)

        for body, expected in (
            ({"drone_id": drone["id"], "sense_id": soil["id"], "operator": "below", "value": 20, "extra": 1}, "unknown watch field"),
            ({"sense_id": soil["id"], "operator": "below", "value": 20}, "drone_id is required"),
            ({"drone_id": drone["id"], "operator": "below", "value": 20}, "a saved sense id is required"),
            ({"drone_id": drone["id"], "sense_id": "sense-missing", "operator": "below", "value": 20}, "no saved sense with that id"),
            ({"drone_id": drone["id"], "sense_id": soil["id"], "operator": "siren", "value": 20}, "watch operator must be one of"),
            ({"drone_id": drone["id"], "sense_id": camera["id"], "operator": "above", "value": 2}, "above and below rules need"),
            ({"drone_id": drone["id"], "sense_id": soil["id"], "operator": "above", "value": "hot"}, "watch value must be a number"),
            ({"drone_id": drone["id"], "sense_id": soil["id"], "operator": "below", "value": 20, "action": "siren"}, "watch action must be one of"),
            ({"drone_id": drone["id"], "sense_id": soil["id"], "operator": "below", "value": 20, "severity": "extreme"}, "watch severity must be one of"),
            ({"drone_id": "drone-missing", "sense_id": soil["id"], "operator": "below", "value": 20}, "no saved drone"),
        ):
            with self.subTest(expected=expected):
                status, error = _post(self.app, "/api/drones/watch/add", body)
                expected_status = (
                    404 if expected in ("no saved drone", "no saved sense with that id") else 400
                )
                self.assertEqual(status, expected_status, error)
                self.assertIn(expected, error["error"])
        status, error = _post(
            self.app,
            "/api/drones/watch/add",
            {"drone_id": drone["id"], "sense_id": "sense-missing", "operator": "below", "value": 20},
        )
        self.assertEqual(status, 404, error)

        status, data = _post(
            self.app,
            "/api/drones/watch/check",
            {
                "drone_id": drone["id"],
                "surroundings": {"custom": [{"name": "Soil probe", "reading": "15% moisture"}]},
            },
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertEqual((data["evaluated"], data["matched"], data["suppressed"], data["skipped"]), (1, 1, 0, 0))
        self.assertEqual(len(data["fired"]), 1)
        alert = data["fired"][0]
        self.assertEqual(alert["title"], "Raven scout: Soil dry")
        self.assertIn("Reading: 15% moisture", alert["detail"])
        self.assertIn("Agent: Huginn", alert["detail"])
        self.assertEqual(alert["action"], "alert")
        self.assertEqual(data["watches"][0]["fires"], 1)
        self.assertEqual(len(data["watch_alerts"]), 1)
        self.assertEqual(data["watch_alerts"][0]["id"], alert["id"])

        status, data = _post(
            self.app,
            "/api/drones/watch/check",
            {
                "drone_id": drone["id"],
                "surroundings": {"custom": [{"name": "Soil probe", "reading": "45% moisture"}]},
            },
        )
        self.assertEqual(status, 200, data)
        self.assertEqual((data["matched"], data["fired"]), (0, []))
        self.assertEqual(len(data["watch_alerts"]), 1)

        for body, expected in (
            ({"drone_id": drone["id"]}, "surroundings is required"),
            ({"drone_id": drone["id"], "surroundings": {"bogus": 1}}, "unknown fields"),
            ({"drone_id": drone["id"], "surroundings": {"camera": "x"}, "extra": 1}, "unknown watch field"),
            ({"drone_id": drone["id"], "surroundings": {"camera": "x"}, "mission_id": 5}, "mission_id must be text"),
        ):
            with self.subTest(expected=expected):
                status, error = _post(self.app, "/api/drones/watch/check", body)
                self.assertEqual(status, 400, error)
                self.assertIn(expected, error["error"])
        status, error = _post(
            self.app,
            "/api/drones/watch/check",
            {"drone_id": "drone-missing", "surroundings": {"camera": "x"}},
        )
        self.assertEqual(status, 404, error)

        status, security = _get(self.app, "/api/security")
        self.assertEqual(status, 200, security)
        self.assertIn(alert["event_id"], [item.get("id") for item in security["events"]])
        kinds = [item.get("kind") for item in security["events"] if item.get("id") == alert["event_id"]]
        self.assertEqual(kinds, ["alert"])

        status, data = _get(self.app, "/api/drones")
        listed = data["drones"][0]
        self.assertEqual(len(listed["watches"]), 1)
        self.assertEqual(len(listed["watch_alerts"]), 1)
        self.assertEqual(listed["watch_alerts"][0]["watch_name"], "Soil dry")

        for body, status_expected, expected in (
            ({"drone_id": drone["id"]}, 400, "watch_id is required"),
            ({"drone_id": drone["id"], "watch_id": "watch-missing"}, 404, "no saved watch rule"),
            ({"drone_id": drone["id"], "watch_id": watch["id"], "extra": 1}, 400, "unknown watch field"),
        ):
            with self.subTest(expected=expected):
                status, error = _post(self.app, "/api/drones/watch/remove", body)
                self.assertEqual(status, status_expected, error)
                self.assertIn(expected, error["error"])
        status, data = _post(
            self.app,
            "/api/drones/watch/remove",
            {"drone_id": drone["id"], "watch_id": watch["id"]},
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["removed"])
        self.assertEqual(data["watches"], [])

        status, data = _post(
            self.app,
            "/api/drones/watch/add",
            {"drone_id": drone["id"], "sense_id": soil["id"], "operator": "below", "value": 10},
        )
        self.assertEqual(status, 200, data)
        status, data = _post(
            self.app,
            "/api/drones/attachment/remove",
            {"drone_id": drone["id"], "attachment_id": soil["id"]},
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["removed_watches"], 1)
        status, data = _get(self.app, "/api/drones")
        self.assertEqual(data["drones"][0]["watches"], [])

        heat = self.add_sense(drone["id"], "custom", "Heat")
        status, data = _post(
            self.app,
            "/api/drones/watch/add",
            {"drone_id": drone["id"], "sense_id": heat["id"], "operator": "above", "value": 35},
        )
        self.assertEqual(status, 200, data)
        status, data = _post(self.app, "/api/drones/remove", {"id": drone["id"]})
        self.assertEqual(status, 200, data)
        state_path = self.root / ".offgrid" / "command-center" / "drone-watches.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertNotIn(drone["id"], state["drones"])

    def test_watch_rules_run_during_the_autopilot_fly_route(self) -> None:
        self.runtime.fail_start = True
        drone = self.add_drone()
        heat = self.add_sense(drone["id"], "custom", "Heat")
        status, data = _post(
            self.app,
            "/api/drones/watch/add",
            {
                "drone_id": drone["id"],
                "sense_id": heat["id"],
                "operator": "above",
                "value": "35",
                "action": "incident",
                "name": "Heat high",
                "message": "Check for fire",
                "cooldown_s": 0,
            },
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["watch"]["action"], "incident")
        self.assertEqual(data["watch"]["severity"], "high")
        mission = self.plan_mission(drone["id"])
        status, data = _post(
            self.app,
            "/api/drones/autopilot/fly",
            {
                "mission_id": mission["id"],
                "confirm": False,
                "surroundings": {"custom": {"name": "Heat", "reading": "41 C"}},
            },
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"], data)
        report = data["report"]
        self.assertEqual(len(report["watch_alerts"]), 1)
        alert = report["watch_alerts"][0]
        self.assertEqual(alert["action"], "incident")
        self.assertEqual(alert["title"], "Raven scout: Heat high")
        self.assertEqual(alert["mission_id"], mission["id"])

        status, security = _get(self.app, "/api/security")
        self.assertEqual(status, 200, security)
        event = next(item for item in security["events"] if item.get("id") == alert["event_id"])
        self.assertEqual(event["kind"], "incident")
        self.assertEqual(event["severity"], "high")
        self.assertIn("Check for fire", event["detail"])
        status, data = _get(self.app, "/api/drones")
        listed = data["drones"][0]
        self.assertEqual(len(listed["watch_alerts"]), 1)
        self.assertEqual(listed["watch_alerts"][0]["event_id"], alert["event_id"])
        self.assertEqual(listed["watches"][0]["fires"], 1)
        log_kinds = [item["kind"] for item in data["log"]]
        self.assertIn("watch_incident", log_kinds)

    def test_check_route_handles_long_multi_line_reading(self) -> None:
        drone = self.add_drone()
        camera = self.add_sense(drone["id"], "camera", "Nose camera")
        status, data = _post(
            self.app,
            "/api/drones/watch/add",
            {
                "drone_id": drone["id"],
                "sense_id": camera["id"],
                "operator": "contains",
                "value": "person",
                "cooldown_s": 0,
            },
        )
        self.assertEqual(status, 200, data)
        status, data = _post(
            self.app,
            "/api/drones/watch/check",
            {
                "drone_id": drone["id"],
                "surroundings": {"camera": ["x" * 190, "one person here"]},
            },
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["matched"], 1)
        self.assertEqual(len(data["fired"]), 1)
        alert = data["fired"][0]
        self.assertEqual(alert["title"], "Raven scout: Nose camera contains person")
        self.assertLessEqual(len(alert["reading"]), 160)
        self.assertLessEqual(len(alert["detail"]), 240)
        self.assertEqual(data["watch_alerts"][0]["id"], alert["id"])

    def test_watch_routes_are_local_and_not_locked(self) -> None:
        for path in (
            "/api/drones/watch/add",
            "/api/drones/watch/remove",
            "/api/drones/watch/check",
        ):
            with self.subTest(path=path):
                self.assertFalse(self.app._is_locked_route(path, "POST"))


class WatchWebDocsTests(unittest.TestCase):
    def test_watch_controls_scripts_docs_and_changelog_exist(self) -> None:
        index = (REPO_ROOT / "offgrid" / "web" / "control" / "index.html").read_text(
            encoding="utf-8"
        )
        script = (
            REPO_ROOT / "offgrid" / "web" / "control" / "control-drones.js"
        ).read_text(encoding="utf-8")
        doc = " ".join(
            (REPO_ROOT / "docs" / "CONTROL_CENTER.md").read_text(encoding="utf-8").split()
        )
        changelog = " ".join(
            (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8").split()
        )
        for marker in (
            "State-sense watch rules",
            'id="agent-watch-error"',
            'id="agent-watch-list"',
            'id="agent-watch-alerts"',
            'id="watch-form"',
            'id="watch-sense"',
            'id="watch-operator"',
            'id="watch-value"',
            'id="watch-field"',
            'id="watch-action"',
            'id="watch-severity"',
            'id="watch-name"',
            'id="watch-message"',
            'id="watch-cooldown"',
            "Add watch rule",
            "Recent watch alerts",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, index)
        for marker in (
            "/api/drones/watch/add",
            "/api/drones/watch/remove",
            "renderWatches",
            "renderWatchAlerts",
            "addWatch",
            "removeWatch",
            "watch-sense",
            "watch-form",
            "agent-watch-error",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, script)
        for phrase in (
            "State-sense watch rules",
            "drone-watches.json",
            "POST /api/drones/watch/check",
            "watch_alert",
            "watch_incident",
            "tests/test_drone_watches.py",
            "never flies, stops, or commands the drone",
            "records a match the same way a flight does",
        ):
            with self.subTest(doc_phrase=phrase):
                self.assertIn(phrase, doc)
        for phrase in (
            "state-sense watch rules",
            "follow-up 7",
            "offgrid/drone_watch.py",
            "POST /api/drones/watch/add",
            "tests/test_drone_watches.py",
            "drone-watches.json",
        ):
            with self.subTest(changelog_phrase=phrase):
                self.assertIn(phrase, changelog)


if __name__ == "__main__":
    unittest.main()
