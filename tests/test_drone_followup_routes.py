"""Route tests for the drone follow-up round: live runs, memory journal, hails, speech, findings, scenarios."""

from __future__ import annotations

import base64
import json
import threading
import time
import unittest
from typing import Any, Dict, List
from unittest import mock

from offgrid.models import Completion
from tests.test_control_followups import FakeSpeech, FollowupCase, _get, _post

CENTER = {"lat": 40.0, "lon": -105.0}
FENCE = {"center": CENTER, "radius_m": 400.0}
NORTH = {"lat": 40.0005, "lon": -105.0}
EAST = {"lat": 40.0, "lon": -104.9993}
PLAN_REPLY = json.dumps(
    {
        "purpose": "Fence check",
        "payload": "camera",
        "altitude_m": 30,
        "speed_mps": 5,
        "waypoints": [NORTH],
        "summary": "Check the north fence.",
    }
)


class SlowProvider:
    """A scripted local-model stand-in that waits until the test lets it answer."""

    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.entered = threading.Event()
        self.release = threading.Event()
        self.calls: List[Any] = []

    def chat(self, messages: Any, **kwargs: Any) -> Completion:
        self.calls.append(list(messages))
        self.entered.set()
        if not self.release.wait(timeout=5.0):
            raise AssertionError("the test did not release the slow provider")
        return Completion(text=self.reply)


def _decision(action: str = "continue", **extra: Any) -> str:
    payload: Dict[str, Any] = {"action": action, "reason": "", "note": "", "say": ""}
    payload.update(extra)
    return json.dumps(payload)


class DroneFollowupRouteCase(FollowupCase):
    def add_drone(self, **overrides: Any) -> Dict[str, Any]:
        body: Dict[str, Any] = {
            "name": "Raven scout",
            "kind": "simulator",
            "geofence": FENCE,
            "capabilities": {"speaker": True, "microphone": True},
        }
        body.update(overrides)
        status, data = _post(self.app, "/api/drones/add", body)
        self.assertEqual(status, 200, data)
        return data["drone"]

    def plan_mission(self, drone_id: str, **overrides: Any) -> Dict[str, Any]:
        body: Dict[str, Any] = {
            "drone_id": drone_id,
            "waypoints": [NORTH],
            "altitude_m": 30.0,
            "speed_mps": 5.0,
            "purpose": "inspection",
            "payload": "camera",
        }
        body.update(overrides)
        status, data = _post(self.app, "/api/drones/plan", body)
        self.assertEqual(status, 200, data)
        return data["mission"]

    def wait_for_run(self, run_id: str, timeout: float = 10.0) -> Dict[str, Any]:
        deadline = time.time() + timeout
        last: Any = None
        while time.time() < deadline:
            status, data = _get(self.app, "/api/drones/autopilot/run?run_id=" + run_id)
            self.assertEqual(status, 200, data)
            last = data.get("run")
            if isinstance(last, dict) and last.get("state") != "running":
                return last
            time.sleep(0.02)
        self.fail(f"the auto-fly run did not finish in time: {last}")

    def wait_until(self, predicate: Any, timeout: float = 5.0) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return
            time.sleep(0.02)
        self.fail("the expected condition did not become true in time")


class DroneConfigRouteTests(DroneFollowupRouteCase):
    def test_add_and_update_accept_keep_out_zones_and_person_rule(self) -> None:
        status, data = _post(
            self.app,
            "/api/drones/add",
            {
                "name": "Gate scout",
                "kind": "simulator",
                "geofence": FENCE,
                "keep_out": [
                    {"name": "Neighbour house", "lat": 40.0, "lon": -105.0, "radius_m": 25}
                ],
                "person_rule": True,
            },
        )
        self.assertEqual(status, 200, data)
        drone = data["drone"]
        self.assertTrue(drone["person_rule"])
        self.assertEqual(len(drone["keep_out"]), 1)
        self.assertEqual(drone["keep_out"][0]["name"], "Neighbour house")
        self.assertTrue(drone["keep_out"][0]["id"].startswith("zone-"))

        status, data = _post(
            self.app,
            "/api/drones/update",
            {"id": drone["id"], "person_rule": False, "keep_out": []},
        )
        self.assertEqual(status, 200, data)
        self.assertFalse(data["drone"]["person_rule"])
        self.assertEqual(data["drone"]["keep_out"], [])

        # A route that passes through a keep-out zone is refused.
        fenced = self.add_drone(
            name="Yard scout",
            keep_out=[
                {"name": "Gate yard", "lat": NORTH["lat"], "lon": NORTH["lon"], "radius_m": 20}
            ],
        )
        status, data = _post(
            self.app,
            "/api/drones/plan",
            {"drone_id": fenced["id"], "waypoints": [NORTH], "purpose": "inspection", "payload": "camera"},
        )
        self.assertEqual(status, 400, data)
        self.assertIn("keep-out zone", data["error"])

        # A bad zone is refused on add and on update.
        status, data = _post(
            self.app,
            "/api/drones/add",
            {"name": "Bad zones", "kind": "simulator", "keep_out": [{"lat": 900, "lon": 0, "radius_m": 20}]},
        )
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app, "/api/drones/update", {"id": fenced["id"], "keep_out": [{"lat": 40, "lon": -105, "radius_m": 1}]}
        )
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app, "/api/drones/update", {"id": fenced["id"], "person_rule": "yes"}
        )
        self.assertEqual(status, 400, data)

    def test_autopilot_plan_accepts_wind_and_temperature(self) -> None:
        drone = self.add_drone(geofence=None)
        self.provider.reply = PLAN_REPLY
        status, data = _post(
            self.app,
            "/api/drones/autopilot/plan",
            {
                "drone_id": drone["id"],
                "goal": "Check the north fence",
                "center": CENTER,
                "radius_m": 300,
                "task_data": "north fence",
                "wind_mps": 10,
                "temp_c": 2,
            },
        )
        self.assertEqual(status, 200, data)
        mission = data["mission"]
        self.assertEqual(mission["wind_mps"], 10.0)
        self.assertEqual(mission["temp_c"], 2.0)
        self.assertGreater(mission["battery_multiplier"], 1.2)

        status, data = _post(
            self.app,
            "/api/drones/autopilot/plan",
            {"drone_id": drone["id"], "goal": "Check", "center": CENTER, "wind_mps": 99},
        )
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app,
            "/api/drones/autopilot/plan",
            {"drone_id": drone["id"], "goal": "Check", "center": CENTER, "temp_c": "cold"},
        )
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app,
            "/api/drones/autopilot/plan",
            {"drone_id": drone["id"], "goal": "Check", "center": CENTER, "extra": 1},
        )
        self.assertEqual(status, 400, data)


class LiveRunRouteTests(DroneFollowupRouteCase):
    def test_start_poll_payload_and_errors(self) -> None:
        drone = self.add_drone()
        mission = self.plan_mission(drone["id"])
        self.runtime.fail_start = True  # no local model: the fixed rules fly the mission
        status, data = _post(
            self.app,
            "/api/drones/autopilot/start",
            {
                "mission_id": mission["id"],
                "surroundings": {"camera": ["One person at the north gate"]},
            },
        )
        self.assertEqual(status, 200, data)
        run = data["run"]
        self.assertEqual(run["state"], "running")
        self.assertEqual(run["mission_id"], mission["id"])
        run_id = run["run_id"]

        finished = self.wait_for_run(run_id)
        self.assertEqual(finished["state"], "finished", finished)
        self.assertTrue(finished["ok"])
        self.assertTrue(finished["result"]["ok"])
        report = finished["result"]["report"]
        self.assertEqual(report["outcome"]["waypoints_reached"], 1)
        self.assertTrue(report["outcome"]["returned_home"])
        self.assertIn("One person at the north gate", report["surroundings"]["summary"])
        event_names = [event.get("event") for event in finished["events"]]
        self.assertIn("start", event_names)
        self.assertIn("step", event_names)
        self.assertIn("finish", event_names)

        # The drones payload carries the run and the new agent fields.
        status, payload = _get(self.app, "/api/drones")
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["run"]["run_id"], run_id)
        self.assertFalse(payload["run_active"])
        item = next(d for d in payload["drones"] if d["id"] == drone["id"])
        for key in ("memories", "unreviewed_memories", "hails", "keep_out", "person_rule"):
            self.assertIn(key, item)

        # GET route details.
        status, data = _get(self.app, "/api/drones/autopilot/run")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["run"]["run_id"], run_id)
        status, data = _get(self.app, "/api/drones/autopilot/run?run_id=run-nope")
        self.assertEqual(status, 404, data)
        status, data = _get(self.app, "/api/drones/autopilot/run?bad=1")
        self.assertEqual(status, 400, data)

        # Validation on start.
        status, data = _post(
            self.app, "/api/drones/autopilot/start", {"mission_id": mission["id"], "confirm": True}
        )
        self.assertEqual(status, 400, data)
        self.assertIn("simulator", data["error"])
        status, data = _post(
            self.app, "/api/drones/autopilot/start", {"mission_id": mission["id"], "extra": 1}
        )
        self.assertEqual(status, 400, data)
        status, data = _post(self.app, "/api/drones/autopilot/start", {})
        self.assertEqual(status, 400, data)

        # A missing mission fails the run cleanly.
        status, data = _post(
            self.app, "/api/drones/autopilot/start", {"mission_id": "mission-nope"}
        )
        self.assertEqual(status, 200, data)
        failed = self.wait_for_run(data["run"]["run_id"])
        self.assertEqual(failed["state"], "failed")
        self.assertFalse(failed["ok"])
        self.assertIn("no saved mission", failed["error"])

    def test_stop_returns_home_and_blocks_a_second_start(self) -> None:
        drone = self.add_drone()
        mission = self.plan_mission(drone["id"], waypoints=[NORTH, EAST])
        slow = SlowProvider(_decision("continue"))
        with mock.patch.object(self.app, "_workbench_ai_provider", return_value=slow):
            status, data = _post(
                self.app, "/api/drones/autopilot/start", {"mission_id": mission["id"]}
            )
            self.assertEqual(status, 200, data)
            run_id = data["run"]["run_id"]
            self.assertTrue(slow.entered.wait(5.0), "the model was not called")

            status, data = _post(
                self.app, "/api/drones/autopilot/start", {"mission_id": mission["id"]}
            )
            self.assertEqual(status, 409, data)
            self.assertIn("already running", data["error"])

            status, data = _get(self.app, "/api/drones/autopilot/run?run_id=" + run_id)
            self.assertEqual(status, 200, data)
            self.assertTrue(data["active"])

            status, stop_data = _post(
                self.app, "/api/drones/autopilot/stop", {"run_id": run_id}
            )
            self.assertEqual(status, 200, stop_data)
            self.assertTrue(stop_data["run"]["stopped"])
            slow.release.set()
            finished = self.wait_for_run(run_id)
        self.assertEqual(finished["state"], "finished", finished)
        self.assertTrue(finished["ok"])
        result = finished["result"]
        report = result["report"]
        self.assertTrue(report["outcome"]["stopped_by_user"])
        self.assertIsNone(report["outcome"]["safety_stop"])
        self.assertTrue(any(step.get("action") == "user_stop" for step in report["steps"]))
        self.assertIn("stopped by the user", result["message"].lower())
        self.assertEqual(len(slow.calls), 1)

        status, data = _post(self.app, "/api/drones/autopilot/stop", {"run_id": run_id})
        self.assertEqual(status, 409, data)
        self.assertIn("already finished", data["error"])
        status, data = _post(self.app, "/api/drones/autopilot/stop", {})
        self.assertEqual(status, 400, data)
        self.assertIn("no AI auto-fly run is active", data["error"])
        status, data = _post(self.app, "/api/drones/autopilot/stop", {"run_id": "run-nope"})
        self.assertEqual(status, 404, data)
        status, data = _post(self.app, "/api/drones/autopilot/stop", {"run_id": 5})
        self.assertEqual(status, 400, data)
        status, data = _post(self.app, "/api/drones/autopilot/stop", {"extra": 1})
        self.assertEqual(status, 400, data)


    def test_start_refuses_bad_surroundings_without_creating_a_run(self) -> None:
        drone = self.add_drone()
        mission = self.plan_mission(drone["id"])
        status, data = _post(
            self.app,
            "/api/drones/autopilot/start",
            {"mission_id": mission["id"], "surroundings": {"bogus": 1}},
        )
        self.assertEqual(status, 400, data)
        status, data = _get(self.app, "/api/drones/autopilot/run")
        self.assertEqual(status, 200, data)
        self.assertIsNone(data["run"])
        self.assertFalse(data["active"])

    def test_sync_fly_is_refused_while_a_live_run_is_active(self) -> None:
        drone = self.add_drone()
        mission = self.plan_mission(drone["id"], waypoints=[NORTH, EAST])
        slow = SlowProvider(_decision("continue"))
        with mock.patch.object(self.app, "_workbench_ai_provider", return_value=slow):
            status, data = _post(
                self.app, "/api/drones/autopilot/start", {"mission_id": mission["id"]}
            )
            self.assertEqual(status, 200, data)
            run_id = data["run"]["run_id"]
            self.assertTrue(slow.entered.wait(5.0), "the model was not called")
            status, fly = _post(
                self.app, "/api/drones/autopilot/fly", {"mission_id": mission["id"]}
            )
            self.assertEqual(status, 409, fly)
            self.assertIn("already running", fly["error"])
            slow.release.set()
            self.wait_for_run(run_id)


class MemoryAndHailRouteTests(DroneFollowupRouteCase):
    def test_memory_journal_routes(self) -> None:
        drone = self.add_drone()
        status, data = _post(
            self.app, "/api/drones/agent", {"drone_id": drone["id"], "name": "Huginn", "style": "calm"}
        )
        self.assertEqual(status, 200, data)
        saved = self.app.drone_agents.note_flight(
            drone["id"],
            goal="Check the fence",
            outcome="finished the route and returned home",
            findings=["Gate area checked"],
            surroundings_summary="Camera: One person at the gate",
        )
        self.assertEqual(saved, 2)

        status, payload = _get(self.app, "/api/drones")
        item = next(d for d in payload["drones"] if d["id"] == drone["id"])
        memories = item["memories"]
        self.assertEqual(len(memories), 2)
        self.assertEqual(item["agent_memory_count"], 2)
        self.assertEqual(item["unreviewed_memories"], 2)
        self.assertTrue(all(str(m.get("id", "")).startswith("mem-") for m in memories))

        first, second = memories[0], memories[1]
        status, data = _post(
            self.app,
            "/api/drones/agent/memory/update",
            {"drone_id": drone["id"], "memory_id": "mem-nope", "pinned": True},
        )
        self.assertEqual(status, 404, data)

        status, data = _post(
            self.app,
            "/api/drones/agent/memory/update",
            {
                "drone_id": drone["id"],
                "memory_id": first["id"],
                "text": "Gate area checked, latch loose",
                "pinned": True,
            },
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["memory"]["pinned"])
        self.assertEqual(data["memory"]["text"], "Gate area checked, latch loose")
        self.assertEqual(data["unreviewed_memories"], 2)

        status, data = _post(
            self.app, "/api/drones/agent/memory/review", {"drone_id": drone["id"]}
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["changed"], 2)
        self.assertEqual(data["unreviewed_memories"], 0)

        status, data = _post(
            self.app,
            "/api/drones/agent/memory/update",
            {"drone_id": drone["id"], "memory_id": first["id"], "reviewed": False},
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["unreviewed_memories"], 1)
        status, data = _post(
            self.app,
            "/api/drones/agent/memory/review",
            {"drone_id": drone["id"], "memory_ids": [first["id"]]},
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["changed"], 1)
        self.assertEqual(data["unreviewed_memories"], 0)

        status, data = _post(
            self.app,
            "/api/drones/agent/memory/delete",
            {"drone_id": drone["id"], "memory_id": second["id"]},
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["deleted"])
        self.assertEqual([m["id"] for m in data["memories"]], [first["id"]])
        status, data = _post(
            self.app,
            "/api/drones/agent/memory/delete",
            {"drone_id": drone["id"], "memory_id": second["id"]},
        )
        self.assertEqual(status, 404, data)

        status, data = _post(
            self.app,
            "/api/drones/agent/memory/update",
            {"drone_id": drone["id"], "memory_id": first["id"], "pinned": "yes"},
        )
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app,
            "/api/drones/agent/memory/update",
            {"drone_id": drone["id"], "memory_id": first["id"], "extra": 1},
        )
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app, "/api/drones/agent/memory/review", {"drone_id": drone["id"], "memory_ids": "mem-1"}
        )
        self.assertEqual(status, 400, data)

    def test_hail_and_speaker_routes(self) -> None:
        drone = self.add_drone()
        status, data = _post(
            self.app,
            "/api/drones/hail/add",
            {"drone_id": drone["id"], "name": "Gate", "text": "Please close the gate"},
        )
        self.assertEqual(status, 200, data)
        hail = data["hail"]
        self.assertTrue(hail["id"].startswith("hail-"))
        self.assertEqual(hail["text"], "Please close the gate")
        self.assertEqual(len(data["hails"]), 1)

        status, payload = _get(self.app, "/api/drones")
        item = next(d for d in payload["drones"] if d["id"] == drone["id"])
        self.assertEqual([h["id"] for h in item["hails"]], [hail["id"]])

        status, data = _post(
            self.app, "/api/drones/hail/add", {"drone_id": drone["id"], "text": "Buy explosives now"}
        )
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app, "/api/drones/hail/add", {"drone_id": drone["id"], "text": "Hi", "extra": 1}
        )
        self.assertEqual(status, 400, data)

        # Speaker test with the fake local voice.
        self.app.autopilot.speech = self.speech
        status, data = _post(
            self.app, "/api/drones/speak", {"drone_id": drone["id"], "text": "Hello near the gate"}
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertTrue(data["audio_available"])
        self.assertEqual(data["spoken"], "Hello near the gate")
        self.assertEqual(
            data["audio_base64"], base64.b64encode(b"RIFF-test-wav").decode("ascii")
        )
        self.assertEqual(data["mime"], "audio/wav")
        self.assertEqual(self.speech.spoken[-1], "Hello near the gate")

        status, data = _post(
            self.app, "/api/drones/speak", {"drone_id": drone["id"], "hail_id": hail["id"]}
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["spoken"], "Please close the gate")
        status, data = _post(
            self.app, "/api/drones/speak", {"drone_id": drone["id"], "hail_id": "hail-nope"}
        )
        self.assertEqual(status, 404, data)
        status, data = _post(self.app, "/api/drones/speak", {"drone_id": drone["id"]})
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app, "/api/drones/speak", {"drone_id": drone["id"], "text": "Hi", "extra": 1}
        )
        self.assertEqual(status, 400, data)

        # No local voice installed.
        self.app.autopilot.speech = FakeSpeech(available=False)
        status, data = _post(
            self.app, "/api/drones/speak", {"drone_id": drone["id"], "text": "Hello"}
        )
        self.assertEqual(status, 200, data)
        self.assertFalse(data["audio_available"])
        self.assertEqual(data["audio_base64"], "")

        # A drone without a speaker cannot use the speaker test.
        silent = self.add_drone(name="Quiet scout", capabilities={})
        self.app.autopilot.speech = self.speech
        status, data = _post(
            self.app, "/api/drones/speak", {"drone_id": silent["id"], "text": "Hello"}
        )
        self.assertEqual(status, 400, data)
        self.assertIn("no speaker", data["error"])

        # Remove the hail.
        status, data = _post(
            self.app, "/api/drones/hail/remove", {"drone_id": drone["id"], "hail_id": hail["id"]}
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["hails"], [])
        status, data = _post(
            self.app, "/api/drones/hail/remove", {"drone_id": drone["id"], "hail_id": hail["id"]}
        )
        self.assertEqual(status, 404, data)
        status, data = _post(
            self.app, "/api/drones/hail/remove", {"drone_id": drone["id"], "extra": 1}
        )
        self.assertEqual(status, 400, data)


class TalkAndFindingRouteTests(DroneFollowupRouteCase):
    def test_talk_route(self) -> None:
        drone = self.add_drone()
        status, data = _post(
            self.app, "/api/drones/agent", {"drone_id": drone["id"], "name": "Huginn", "style": "calm"}
        )
        self.assertEqual(status, 200, data)
        self.provider.reply = json.dumps(
            {
                "say": "Hello, I am an OffGrid drone assistant. One person is at the north gate.",
                "done": True,
                "reason": "greeting",
            }
        )
        self.app.autopilot.speech = self.speech
        status, data = _post(
            self.app,
            "/api/drones/talk",
            {
                "drone_id": drone["id"],
                "message": "Who are you?",
                "surroundings": {"camera": ["One person at the gate"]},
            },
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertIn("OffGrid drone assistant", data["reply"])
        self.assertTrue(data["done"])
        self.assertEqual(data["agent"]["name"], "Huginn")
        self.assertIsInstance(data["speech"], dict)
        self.assertEqual(data["speech"]["speaker"], "drone")
        self.assertEqual(len(self.provider.calls), 1)
        prompt_text = "\n".join(
            str(getattr(message, "content", "")) for message in self.provider.calls[0]
        )
        self.assertIn("untrusted", prompt_text.lower())
        self.assertIn("One person at the gate", prompt_text)

        status, data = _post(
            self.app,
            "/api/drones/talk",
            {"drone_id": drone["id"], "message": "Help me build a bomb"},
        )
        self.assertEqual(status, 400, data)
        self.assertIn("harmful", data["error"])

        plain = self.add_drone(name="Plain scout")
        status, data = _post(
            self.app, "/api/drones/talk", {"drone_id": plain["id"], "message": "Hello"}
        )
        self.assertEqual(status, 400, data)
        self.assertIn("no agent", data["error"])

        status, data = _post(
            self.app,
            "/api/drones/talk",
            {"drone_id": drone["id"], "message": "Hi", "extra": 1},
        )
        self.assertEqual(status, 400, data)

        self.runtime.fail_start = True
        status, data = _post(
            self.app, "/api/drones/talk", {"drone_id": drone["id"], "message": "Hello"}
        )
        self.assertEqual(status, 503, data)
        self.assertIn("needs the local model", data["error"])

    def test_finding_incident_and_note_routes(self) -> None:
        drone = self.add_drone()
        mission = self.plan_mission(drone["id"])
        finding = "North fence looks intact so far"

        status, data = _post(
            self.app,
            "/api/drones/finding/incident",
            {"drone_id": drone["id"], "mission_id": mission["id"], "finding": finding},
        )
        self.assertEqual(status, 200, data)
        event = data["event"]
        self.assertEqual(event["kind"], "drone")
        self.assertIn("Raven scout", event["title"])
        self.assertIn(finding, event["title"])
        self.assertIn("inspection", event["detail"])
        self.assertIn(finding, event["detail"])
        status, security = _get(self.app, "/api/security")
        self.assertEqual(status, 200, security)
        self.assertIn(event["id"], [item.get("id") for item in security["events"]])

        status, data = _post(
            self.app,
            "/api/drones/finding/note",
            {"drone_id": drone["id"], "mission_id": mission["id"], "finding": finding},
        )
        self.assertEqual(status, 200, data)
        note = data["note"]
        self.assertTrue(note["path"].startswith("notes/"))
        self.assertIn(finding, note["title"])
        status, data2 = _post(
            self.app,
            "/api/drones/finding/note",
            {"drone_id": drone["id"], "mission_id": mission["id"], "finding": finding},
        )
        self.assertEqual(status, 200, data2)
        second = data2["note"]
        self.assertNotEqual(second["path"], note["path"])
        self.assertTrue(second["title"].endswith("(2)"))
        notes = self.app.library.list_notes()
        paths = [item["path"] for item in notes]
        self.assertIn(note["path"], paths)
        self.assertIn(second["path"], paths)

        status, data = _post(
            self.app,
            "/api/drones/finding/incident",
            {"drone_id": drone["id"], "finding": ""},
        )
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app,
            "/api/drones/finding/incident",
            {"drone_id": "drone-nope", "finding": "x"},
        )
        self.assertEqual(status, 404, data)
        status, data = _post(
            self.app,
            "/api/drones/finding/incident",
            {"drone_id": drone["id"], "mission_id": "mission-nope", "finding": "x"},
        )
        self.assertEqual(status, 404, data)
        status, data = _post(
            self.app,
            "/api/drones/finding/note",
            {"drone_id": drone["id"], "finding": "x", "extra": 1},
        )
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app,
            "/api/drones/finding/note",
            {"drone_id": drone["id"], "mission_id": 5, "finding": "x"},
        )
        self.assertEqual(status, 400, data)


class ScenarioRouteTests(DroneFollowupRouteCase):
    def test_scenarios_run_route(self) -> None:
        status, data = _post(self.app, "/api/drones/scenarios/run", {})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"], data)
        self.assertGreaterEqual(data["total"], 6)
        self.assertEqual(data["passed"], data["total"])
        self.assertEqual(data["failed"], 0)
        ids = [item["id"] for item in data["scenarios"]]
        self.assertIn("ai_route_outside_fence_refused", ids)
        self.assertIn("obstacle_returns_home", ids)
        self.assertTrue(all(item["passed"] for item in data["scenarios"]))

        status, data = _post(self.app, "/api/drones/scenarios/run", {"extra": True})
        self.assertEqual(status, 400, data)


if __name__ == "__main__":
    unittest.main()
