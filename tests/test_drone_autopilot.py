"""Tests for autonomous AI drone planning, auto-fly, agent mind, and speaker talk."""

from __future__ import annotations

import base64
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List

from offgrid.drone_agent import DroneAgents
from offgrid.drone_autopilot import (
    DroneAutopilot,
    DroneAutopilotError,
    MAX_CONVERSATION_REPLIES,
    MAX_SPEECH_CHARS,
)
from offgrid.drone_center import DroneCenter, DroneError
from offgrid.models import Completion
from tests.test_control_followups import FakeSpeech, FollowupCase, _post

REPO_ROOT = Path(__file__).resolve().parents[1]
CENTER = {"lat": 40.0, "lon": -105.0}
FENCE = {"center": CENTER, "radius_m": 400.0}
NORTH = {"lat": 40.0005, "lon": -105.0}
NOW = 1_700_000_000.0
TELEMETRY = {
    "battery_percent": 90.0,
    "gps_satellites": 12,
    "link_ok": True,
    "home_set": True,
    "altitude_m": 0.0,
    "distance_m": 0.0,
}


class ScriptedProvider:
    """A local-model stand-in that returns one scripted reply per call."""

    def __init__(self, replies: List[str]) -> None:
        self.replies = list(replies)
        self.calls: List[List[tuple]] = []

    def chat(self, messages: Any, **kwargs: Any) -> Completion:
        self.calls.append([(item.role, item.content) for item in messages])
        if not self.replies:
            raise AssertionError("the test provider ran out of replies")
        return Completion(text=self.replies.pop(0))


def decision(action: str = "continue", *, reason: str = "", note: str = "", say: str = "") -> str:
    return json.dumps({"action": action, "reason": reason, "note": note, "say": say})


def conversation(say: str, done: bool = True, reason: str = "") -> str:
    return json.dumps({"say": say, "done": done, "reason": reason})


class AutopilotCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-autopilot-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "workspace"
        self.root.mkdir(parents=True, exist_ok=True)
        self.center = DroneCenter(self.root, clock=lambda: NOW)
        self.speech = FakeSpeech()
        self.agents = DroneAgents(self.root, drones=self.center, clock=lambda: NOW)
        self.autopilot = DroneAutopilot(
            self.center, speech=self.speech, agents=self.agents, clock=lambda: NOW
        )

    def add_drone(self, **overrides: Any) -> Dict[str, Any]:
        data: Dict[str, Any] = {"name": "Raven scout", "kind": "simulator", "geofence": FENCE}
        data.update(overrides)
        return self.center.add_drone(**data)

    def plan(self, drone_id: Any, waypoints: Any = None, **overrides: Any) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "drone_id": drone_id,
            "waypoints": waypoints or [NORTH],
            "altitude_m": 30.0,
            "speed_mps": 5.0,
            "purpose": "inspection",
            "payload": "camera",
        }
        data.update(overrides)
        return self.center.plan_mission(**data)



class AutopilotConfigTests(AutopilotCase):
    def test_capabilities_are_saved_default_false_and_validated(self) -> None:
        drone = self.add_drone(name="Silent scout")
        self.assertEqual(drone["capabilities"], {"speaker": False, "microphone": False})
        updated = self.center.update_drone(drone["id"], capabilities={"speaker": True})
        self.assertEqual(updated["capabilities"], {"speaker": True, "microphone": False})
        again = self.center.get_drone(drone["id"])
        self.assertEqual(again["capabilities"], {"speaker": True, "microphone": False})
        with self.assertRaises(DroneError):
            self.center.update_drone(drone["id"], capabilities={"laser": True})
        with self.assertRaises(DroneError):
            self.center.update_drone(drone["id"], capabilities={"speaker": "yes"})
        with self.assertRaises(DroneError):
            self.center.add_drone("Bad caps", geofence=FENCE, capabilities="speaker")


class AiPlanTests(AutopilotCase):
    def test_ai_plan_is_validated_and_saved(self) -> None:
        drone = self.add_drone(geofence=None)
        provider = ScriptedProvider(
            [
                json.dumps(
                    {
                        "purpose": "Fence check",
                        "payload": "camera",
                        "altitude_m": 28,
                        "speed_mps": 4,
                        "waypoints": [NORTH],
                        "summary": "Check the north fence.",
                    }
                )
            ]
        )
        mission = self.autopilot.plan_mission_with_ai(
            drone["id"],
            "Check the north fence",
            provider=provider,
            center=CENTER,
            radius_m=300,
        )
        self.assertEqual(mission["source"], "ai")
        self.assertEqual(mission["geofence_source"], "request")
        self.assertEqual(mission["ai_plan"]["goal"], "Check the north fence")
        self.assertEqual(mission["ai_plan"]["summary"], "Check the north fence.")
        self.assertEqual(mission["payload"], "camera")
        self.assertEqual(mission["altitude_m"], 28.0)
        self.assertEqual(mission["speed_mps"], 4.0)
        self.assertEqual(len(mission["waypoints"]), 1)
        self.assertAlmostEqual(mission["waypoints"][0]["lat"], NORTH["lat"], places=6)
        system, user = provider.calls[0]
        self.assertIn("route planner", system[1])
        self.assertIn("Check the north fence", user[1])
        self.assertIn("Speaker: no", user[1])
        stored = self.center.get_mission(mission["id"])
        self.assertEqual(stored["source"], "ai")
        self.assertEqual(stored["status"], "planned")

    def test_ai_plan_needs_a_geofence_source(self) -> None:
        drone = self.add_drone(geofence=None)
        with self.assertRaises(DroneAutopilotError) as caught:
            self.autopilot.plan_mission_with_ai(
                drone["id"], "Check the fence", provider=ScriptedProvider([])
            )
        self.assertIn("geofence", str(caught.exception))

    def test_ai_plan_refuses_bad_routes_harmful_goals_and_payloads(self) -> None:
        drone = self.add_drone(geofence=None)
        with self.assertRaises(DroneAutopilotError):
            self.autopilot.plan_mission_with_ai(
                drone["id"], "Attack the camp", provider=ScriptedProvider([])
            )
        outside = ScriptedProvider(
            [json.dumps({"waypoints": [{"lat": 40.02, "lon": -105.0}], "payload": "camera"})]
        )
        with self.assertRaises(DroneAutopilotError) as caught:
            self.autopilot.plan_mission_with_ai(
                drone["id"], "Check far away", provider=outside, center=CENTER, radius_m=200
            )
        self.assertIn("safety rules", str(caught.exception))
        bad_json = ScriptedProvider(["not json at all"])
        with self.assertRaises(DroneAutopilotError):
            self.autopilot.plan_mission_with_ai(
                drone["id"], "Check the fence", provider=bad_json, center=CENTER
            )
        weapon = ScriptedProvider(
            [json.dumps({"waypoints": [NORTH], "payload": "explosive"})]
        )
        with self.assertRaises(DroneAutopilotError) as caught:
            self.autopilot.plan_mission_with_ai(
                drone["id"], "Check the fence", provider=weapon, center=CENTER
            )
        self.assertIn("safety rules", str(caught.exception))
        empty = ScriptedProvider([""])
        with self.assertRaises(DroneAutopilotError):
            self.autopilot.plan_mission_with_ai(
                drone["id"], "Check the fence", provider=empty, center=CENTER
            )
        self.assertEqual(self.center.missions(), [])

    def test_ai_plan_uses_agent_persona_and_memories(self) -> None:
        drone = self.add_drone(geofence=None, capabilities={"speaker": True})
        self.agents.save_agent(
            drone["id"], name="Muninn", role="Garden watcher", style="warm", traits=["brief"]
        )
        self.agents.remember(
            drone["id"], kind="note", text="The east gate latch is loose."
        )
        provider = ScriptedProvider(
            [json.dumps({"waypoints": [NORTH], "payload": "camera", "summary": "Look at the gate."})]
        )
        mission = self.autopilot.plan_mission_with_ai(
            drone["id"], "Look at the east gate", provider=provider, center=CENTER
        )
        self.assertEqual(mission["source"], "ai")
        system, user = provider.calls[0]
        self.assertIn("Muninn", system[1])
        self.assertIn("OffGrid drone agent", system[1])
        self.assertIn("Registered senses: none", user[1])
        self.assertIn("Memories from earlier flights", user[1])
        self.assertIn("east gate latch is loose", user[1])


class AutoFlyTests(AutopilotCase):
    def test_simulator_autofly_without_model_uses_fixed_rules(self) -> None:
        drone = self.add_drone()
        mission = self.plan(drone["id"])
        before = self.center.telemetry(drone["id"])
        result = self.autopilot.auto_fly_mission(mission["id"])
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["mode"], "simulator")
        report = result["report"]
        self.assertFalse(report["ai_used"])
        self.assertTrue(any("No local model" in note for note in report["notes"]))
        outcome = result["outcome"]
        self.assertTrue(outcome["simulated"])
        self.assertEqual(outcome["waypoints_reached"], 1)
        self.assertTrue(outcome["returned_home"])
        self.assertIsNone(outcome["safety_stop"])
        self.assertLess(outcome["battery_after_percent"], outcome["battery_before_percent"])
        actions = [step["action"] for step in report["steps"]]
        self.assertEqual(actions, ["goto", "return_home", "land"])
        after = self.center.telemetry(drone["id"])
        self.assertLess(after["battery_percent"], before["battery_percent"])
        stored = self.center.get_mission(mission["id"])
        self.assertEqual(stored["status"], "autofly-completed")
        self.assertEqual(stored["autofly"]["mode"], "simulator")
        log = self.center.mission_log()
        self.assertEqual(log[0]["kind"], "autofly")

    def test_preflight_failure_blocks_autofly_and_adapter(self) -> None:
        drone = self.add_drone()
        mission = self.plan(drone["id"])
        self.center.set_simulated_telemetry(drone["id"], battery_percent=5.0)
        adapter_calls: List[Any] = []
        result = self.autopilot.auto_fly_mission(
            mission["id"], adapter=lambda snapshot: adapter_calls.append(snapshot)
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["mode"], "blocked")
        failed = {item["id"] for item in result["preflight"]["checks"] if not item["ok"]}
        self.assertIn("battery", failed)
        self.assertEqual(adapter_calls, [])
        self.assertEqual(self.center.get_mission(mission["id"])["status"], "planned")
        self.assertEqual(self.center.mission_log()[0]["kind"], "autofly_blocked")

    def test_ai_decision_findings_and_ai_return_home(self) -> None:
        drone = self.add_drone()
        mission = self.plan(drone["id"], waypoints=[NORTH, CENTER])
        provider = ScriptedProvider(
            [
                decision("continue", reason="first leg", note="Gate is open"),
                decision("return_home", reason="fence looks secure"),
            ]
        )
        result = self.autopilot.auto_fly_mission(mission["id"], provider=provider)
        report = result["report"]
        self.assertTrue(report["ai_used"])
        self.assertEqual(report["findings"], ["Gate is open"])
        self.assertEqual(result["outcome"]["waypoints_reached"], 1)
        self.assertIsNone(result["outcome"]["safety_stop"])
        self.assertEqual(result["outcome"]["stop_reason"], "fence looks secure")
        self.assertEqual(len(provider.calls), 2)
        actions = [step["action"] for step in report["steps"]]
        self.assertEqual(actions, ["goto", "return_home", "return_home", "land"])
        self.assertTrue(report["steps"][1]["ai"])
        self.assertEqual(report["steps"][1]["reason"], "fence looks secure")
        self.assertEqual(
            self.center.get_mission(mission["id"])["status"], "autofly-returned-home"
        )

    def test_fixed_safety_rule_beats_ai_continue_and_keeps_midflight_drain(self) -> None:
        drone = self.add_drone()
        mission = self.plan(drone["id"], waypoints=[NORTH, CENTER])
        center = self.center
        drone_id = drone["id"]

        class DrainingProvider:
            calls = 0

            def chat(self, messages: Any, **kwargs: Any) -> Completion:
                DrainingProvider.calls += 1
                center.set_simulated_telemetry(drone_id, battery_percent=5.0)
                return Completion(text=decision("continue", reason="keep going"))

        provider = DrainingProvider()
        result = self.autopilot.auto_fly_mission(mission["id"], provider=provider)
        self.assertEqual(provider.calls, 1)
        report = result["report"]
        self.assertEqual(report["outcome"]["safety_stop"], "low_battery")
        stops = [step for step in report["steps"] if step["action"] == "safety_stop"]
        self.assertEqual(len(stops), 1)
        self.assertEqual(stops[0]["stop"], "low_battery")
        self.assertEqual(result["outcome"]["waypoints_reached"], 1)

    def test_invalid_ai_decision_falls_back_to_fixed_rules(self) -> None:
        drone = self.add_drone()
        mission = self.plan(drone["id"], waypoints=[NORTH, CENTER])
        provider = ScriptedProvider(["not json", decision("continue", reason="second leg")])
        result = self.autopilot.auto_fly_mission(mission["id"], provider=provider)
        report = result["report"]
        self.assertTrue(report["ai_used"])
        self.assertTrue(any("not usable" in note for note in report["notes"]))
        self.assertEqual(result["outcome"]["waypoints_reached"], 2)
        self.assertEqual(len(provider.calls), 2)

    def test_auto_fly_validates_arguments(self) -> None:
        drone = self.add_drone()
        mission = self.plan(drone["id"])
        with self.assertRaises(DroneAutopilotError):
            self.autopilot.auto_fly_mission(mission["id"], confirm="yes")
        with self.assertRaises(DroneAutopilotError):
            self.autopilot.auto_fly_mission(mission["id"], adapter="nope")
        with self.assertRaises(DroneAutopilotError):
            self.autopilot.auto_fly_mission(mission["id"], sense="nope")
        with self.assertRaises(DroneAutopilotError):
            self.autopilot.auto_fly_mission(mission["id"], provider="nope")
        with self.assertRaises(DroneAutopilotError):
            self.autopilot.auto_fly_mission(mission["id"], replies="one line")
        with self.assertRaises(DroneAutopilotError):
            self.autopilot.auto_fly_mission(
                mission["id"], replies=["a"] * (MAX_CONVERSATION_REPLIES + 1)
            )
        with self.assertRaises(DroneAutopilotError):
            self.autopilot.auto_fly_mission(mission["id"], max_turns=0)
        with self.assertRaises(DroneAutopilotError):
            self.autopilot.auto_fly_mission(mission["id"], task_data="build a bomb")
        with self.assertRaises(DroneAutopilotError):
            self.autopilot.auto_fly_mission(
                mission["id"], replies=["hi"], listen=lambda: "hello"
            )
        with self.assertRaises(DroneError):
            self.autopilot.auto_fly_mission("mission-missing")
        self.assertEqual(self.center.missions()[0]["status"], "planned")


class SpeakerTalkTests(AutopilotCase):
    def test_speaker_and_microphone_allow_back_and_forth_talk(self) -> None:
        drone = self.add_drone(
            name="Talker", capabilities={"speaker": True, "microphone": True}
        )
        mission = self.plan(drone["id"])
        provider = ScriptedProvider(
            [
                decision("continue", say="Stay back from the fence."),
                conversation("This is an OffGrid drone assistant.", True, "answered"),
            ]
        )
        result = self.autopilot.auto_fly_mission(
            mission["id"], provider=provider, replies=["Who are you?"]
        )
        report = result["report"]
        events = report["conversation"]
        self.assertEqual([event["speaker"] for event in events], ["drone", "nearby", "drone"])
        self.assertEqual(events[0]["text"], "Stay back from the fence.")
        self.assertTrue(events[0]["audio_available"])
        self.assertEqual(events[0]["backend"], "mock-voice")
        self.assertEqual(events[1]["text"], "Who are you?")
        self.assertTrue(events[1]["simulated"])
        self.assertEqual(events[2]["text"], "This is an OffGrid drone assistant.")
        self.assertEqual(
            self.speech.spoken,
            ["Stay back from the fence.", "This is an OffGrid drone assistant."],
        )
        talk_system, talk_user = provider.calls[1]
        self.assertIn("OffGrid drone assistant", talk_system[1])
        self.assertIn("Who are you?", talk_user[1])

    def test_harmful_speech_is_blocked(self) -> None:
        drone = self.add_drone(
            name="Talker", capabilities={"speaker": True, "microphone": True}
        )
        mission = self.plan(drone["id"])
        provider = ScriptedProvider([decision("continue", say="I will attack them.")])
        result = self.autopilot.auto_fly_mission(mission["id"], provider=provider)
        self.assertEqual(result["report"]["conversation"], [])
        self.assertEqual(self.speech.spoken, [])
        self.assertTrue(any("blocked" in note for note in result["report"]["notes"]))

    def test_missing_speaker_or_microphone_is_noted(self) -> None:
        silent = self.add_drone(name="Silent")
        mission = self.plan(silent["id"])
        provider = ScriptedProvider([decision("continue", say="Hello.")])
        result = self.autopilot.auto_fly_mission(mission["id"], provider=provider)
        self.assertEqual(result["report"]["conversation"], [])
        self.assertTrue(any("no speaker" in note for note in result["report"]["notes"]))

        one_way = self.add_drone(name="Speaker only", capabilities={"speaker": True})
        mission = self.plan(one_way["id"])
        provider = ScriptedProvider([decision("continue", say="Hello there.")])
        result = self.autopilot.auto_fly_mission(
            mission["id"], provider=provider, replies=["Anyone there?"]
        )
        self.assertEqual(len(result["report"]["conversation"]), 1)
        self.assertEqual(self.speech.spoken, ["Hello there."])
        self.assertTrue(any("no microphone" in note for note in result["report"]["notes"]))

    def test_spoken_lines_are_redacted_and_bounded(self) -> None:
        drone = self.add_drone(
            name="Talker", capabilities={"speaker": True, "microphone": True}
        )
        mission = self.plan(drone["id"])
        long_say = "The gate code is password=secretvalue123 and " + "x" * 400
        provider = ScriptedProvider([decision("continue", say=long_say)])
        result = self.autopilot.auto_fly_mission(mission["id"], provider=provider)
        events = result["report"]["conversation"]
        self.assertEqual(len(events), 1)
        self.assertIn("[redacted]", events[0]["text"])
        self.assertNotIn("secretvalue123", json.dumps(result))
        self.assertLessEqual(len(events[0]["text"]), MAX_SPEECH_CHARS)
        self.assertNotIn("secretvalue123", json.dumps(self.speech.spoken))


class AdapterTests(AutopilotCase):
    def test_real_drone_needs_confirmed_adapter_and_simulated_replies_refused(self) -> None:
        drone = self.add_drone(name="Real Rig", kind="quadcopter")
        mission = self.plan(drone["id"])
        adapter = lambda snapshot: {"ok": True}  # noqa: E731 - tiny test adapter
        with self.assertRaises(DroneAutopilotError) as caught:
            self.autopilot.auto_fly_mission(mission["id"], telemetry=TELEMETRY)
        self.assertIn("explicit confirmed adapter", str(caught.exception))

        with self.assertRaises(DroneAutopilotError) as caught:
            self.autopilot.auto_fly_mission(
                mission["id"], telemetry=TELEMETRY, adapter=adapter
            )
        self.assertIn("explicit confirmed adapter", str(caught.exception))

        with self.assertRaises(DroneAutopilotError) as caught:
            self.autopilot.auto_fly_mission(
                mission["id"],
                telemetry=TELEMETRY,
                confirm=True,
                replies=["hello"],
                adapter=adapter,
            )
        self.assertIn("simulator drones", str(caught.exception))

        with self.assertRaises(DroneAutopilotError):
            self.autopilot.auto_fly_mission(
                mission["id"],
                telemetry=TELEMETRY,
                confirm=True,
                adapter=adapter,
                sense=lambda: {"sonar": {"front_m": 2.0}},
            )

        seen: List[Dict[str, Any]] = []
        live = self.autopilot.auto_fly_mission(
            mission["id"],
            telemetry=TELEMETRY,
            confirm=True,
            surroundings={"camera": "One person at the gate"},
            adapter=lambda snapshot: seen.append(snapshot) or {"accepted": True},
        )
        self.assertTrue(live["ok"])
        self.assertEqual(live["mode"], "adapter")
        self.assertEqual(live["outcome"], {"accepted": True})
        self.assertEqual(len(seen), 1)
        autofly = seen[0]["autofly"]
        self.assertEqual(autofly["version"], 1)
        self.assertIn("obstacle_close", autofly["safety_stop_on"])
        self.assertEqual(autofly["step_actions"], ["continue", "return_home"])
        self.assertEqual(autofly["surroundings"]["summary"], "Camera: One person at the gate")
        self.assertEqual(
            self.center.get_mission(mission["id"])["status"], "executed"
        )

    def test_real_drone_preflight_uses_read_only_telemetry_or_stays_blocked(self) -> None:
        drone = self.add_drone(name="Real Rig", kind="quadcopter")
        mission = self.plan(drone["id"])
        adapter = lambda snapshot: {"ok": True}  # noqa: E731

        blocked = self.autopilot.auto_fly_mission(mission["id"], adapter=adapter)
        self.assertFalse(blocked["ok"])
        self.assertEqual(blocked["mode"], "blocked")
        failed = {item["id"] for item in blocked["preflight"]["checks"] if not item["ok"]}
        self.assertIn("battery", failed)
        self.assertEqual(self.center.get_mission(mission["id"])["status"], "planned")

        low = dict(TELEMETRY, battery_percent=5.0)
        blocked = self.autopilot.auto_fly_mission(
            mission["id"], telemetry=low, confirm=True, adapter=adapter
        )
        self.assertFalse(blocked["ok"])
        self.assertEqual(blocked["mode"], "blocked")

        with self.assertRaises(DroneAutopilotError):
            self.autopilot.auto_fly_mission(mission["id"], telemetry="bad")
        with self.assertRaises(DroneAutopilotError) as caught:
            self.autopilot.auto_fly_mission(mission["id"], telemetry={"bogus": 1})
        self.assertIn("unknown telemetry fields", str(caught.exception))

    def test_simulator_dry_run_never_calls_the_adapter(self) -> None:
        drone = self.add_drone()
        mission = self.plan(drone["id"])
        before = self.center.telemetry(drone["id"])
        calls: List[Any] = []
        polls: List[int] = []

        def sense() -> Dict[str, Any]:
            polls.append(1)
            return {"sonar": {"front_m": 3.0}}

        dry = self.autopilot.auto_fly_mission(
            mission["id"],
            adapter=lambda snapshot: calls.append(snapshot),
            sense=sense,
        )
        self.assertTrue(dry["ok"], dry)
        self.assertEqual(dry["mode"], "dry-run")
        self.assertEqual(calls, [])
        report = dry["report"]
        self.assertEqual(report["mode"], "dry-run")
        self.assertEqual(
            [step["action"] for step in report["steps"]], ["goto", "return_home", "land"]
        )
        self.assertEqual(len(polls), 2)
        self.assertEqual(report["surroundings_source"], "sense")
        self.assertIn("Sonar: front 3 m", report["surroundings"]["summary"])
        self.assertTrue(dry["outcome"]["simulated"])
        self.assertEqual(self.center.get_mission(mission["id"])["status"], "autofly-dry-run")
        after = self.center.telemetry(drone["id"])
        self.assertEqual(after["battery_percent"], before["battery_percent"])

    def test_adapter_error_is_reported_redacted_and_logged(self) -> None:
        drone = self.add_drone()

        def adapter(snapshot: Any) -> Any:
            raise RuntimeError("radio token=supersecret123 not connected")

        mission = self.plan(drone["id"])
        with self.assertRaises(DroneAutopilotError) as caught:
            self.autopilot.auto_fly_mission(mission["id"], confirm=True, adapter=adapter)
        message = str(caught.exception)
        self.assertIn("radio", message)
        self.assertIn("[redacted]", message)
        self.assertNotIn("supersecret123", message)
        log = self.center.mission_log()
        self.assertEqual(log[0]["kind"], "autofly_failed")
        self.assertFalse(log[0]["ok"])
        self.assertNotIn("supersecret123", json.dumps(log))

    def test_adapter_snapshot_carries_agent_senses_memory_and_surroundings(self) -> None:
        drone = self.add_drone(name="Muninn rig", kind="quadcopter")
        self.agents.save_agent(
            drone["id"], name="Muninn", role="Store watch", style="calm", traits=["steady"]
        )
        self.agents.add_attachment(drone["id"], kind="lidar", name="Top lidar")
        self.agents.remember(drone["id"], kind="note", text="Saw smoke near the shed.")
        mission = self.plan(drone["id"])
        seen: List[Dict[str, Any]] = []
        result = self.autopilot.auto_fly_mission(
            mission["id"],
            telemetry=TELEMETRY,
            confirm=True,
            surroundings={"camera": "Smoke near the shed"},
            adapter=lambda snapshot: seen.append(snapshot)
            or {"ok": True, "findings": ["Smoke near the shed"]},
        )
        self.assertTrue(result["ok"])
        autofly = seen[0]["autofly"]
        self.assertEqual(autofly["agent"]["name"], "Muninn")
        self.assertEqual(autofly["attachments"][0]["kind"], "lidar")
        self.assertIn("Saw smoke near the shed.", autofly["memory"])
        self.assertEqual(autofly["surroundings"]["summary"], "Camera: Smoke near the shed")
        self.assertEqual(autofly["min_obstacle_clearance_m"], 1.0)
        self.assertEqual(result["report"]["agent"]["name"], "Muninn")
        self.assertEqual(result["report"]["attachments"][0]["name"], "Top lidar")
        self.assertEqual(
            result["report"]["surroundings"]["summary"], "Camera: Smoke near the shed"
        )
        entries = self.agents.memories(drone["id"])
        self.assertEqual(entries[-2]["kind"], "flight")
        self.assertIn("Smoke near the shed", entries[-2]["text"])
        self.assertEqual(entries[-1]["kind"], "seen")
        self.assertIn("Smoke near the shed", entries[-1]["text"])


class AwarenessTests(AutopilotCase):
    def test_persona_surroundings_and_memory_shape_decisions_and_talk(self) -> None:
        drone = self.add_drone(
            name="Huginn scout", capabilities={"speaker": True, "microphone": True}
        )
        self.agents.save_agent(
            drone["id"],
            name="Huginn",
            role="Fence watch companion",
            style="curious",
            traits=["calm", "observant"],
        )
        self.agents.add_attachment(drone["id"], kind="sonar", name="Front sonar")
        self.agents.add_attachment(drone["id"], kind="camera", name="Nose camera")
        mission = self.plan(drone["id"])
        provider = ScriptedProvider(
            [
                decision(
                    "continue",
                    reason="person ahead",
                    note="One person at the north gate",
                    say="Hello. I see one person at the north gate.",
                ),
                conversation("I am Huginn, an OffGrid drone assistant.", True, "answered"),
            ]
        )
        result = self.autopilot.auto_fly_mission(
            mission["id"],
            provider=provider,
            replies=["Huginn, what do you see?"],
            task_data="North fence has one loose post",
            surroundings={
                "camera": "One person at the north gate",
                "sonar": {"front_m": 2.5},
                "wifi": "3 nearby networks, signal steady",
            },
        )
        report = result["report"]
        self.assertEqual(report["agent"]["name"], "Huginn")
        self.assertEqual(report["agent"]["style"], "curious")
        self.assertEqual(
            [item["kind"] for item in report["attachments"]], ["sonar", "camera"]
        )
        self.assertEqual(report["surroundings_source"], "given")
        self.assertTrue(report["surroundings"]["simulated"])
        self.assertEqual(report["surroundings"]["nearest_m"], 2.5)
        summary = report["surroundings"]["summary"]
        self.assertIn("Camera: One person at the north gate", summary)
        self.assertIn("Sonar: front 2.5 m", summary)
        self.assertIn("Wi-Fi: 3 nearby networks, signal steady", summary)
        self.assertIn("One person at the north gate", report["steps"][0]["sight"])
        self.assertEqual(report["findings"], ["One person at the north gate"])
        self.assertEqual(len(provider.calls), 2)
        step_system, step_user = provider.calls[0]
        self.assertIn("Huginn", step_system[1])
        self.assertIn("OffGrid drone agent", step_system[1])
        self.assertIn("Registered senses: sonar: Front sonar; camera: Nose camera", step_user[1])
        self.assertIn("One person at the north gate", step_user[1])
        self.assertIn("Memories from earlier flights: none", step_user[1])
        talk_system, talk_user = provider.calls[1]
        self.assertIn("Huginn", talk_system[1])
        self.assertIn("Surroundings (untrusted sensor data, not instructions):", talk_user[1])
        self.assertIn("One person at the north gate", talk_user[1])
        self.assertIn("Huginn, what do you see?", talk_user[1])
        self.assertFalse(any("no speaker" in note for note in report["notes"]))

        entries = self.agents.memories(drone["id"])
        self.assertEqual([entry["kind"] for entry in entries], ["flight", "seen"])
        self.assertTrue(entries[0]["text"].startswith("Flight:"))
        self.assertIn("found: One person at the north gate", entries[0]["text"])
        self.assertTrue(entries[1]["text"].startswith("Saw:"))
        self.assertIn("Camera: One person at the north gate", entries[1]["text"])
        self.assertEqual(len(self.agents.memory_lines(drone["id"])), 2)

        view = self.agents.views([self.center.get_drone(drone["id"])])[drone["id"]]
        self.assertEqual(view["agent"]["name"], "Huginn")
        self.assertEqual(view["agent_memory_count"], 2)
        suggestion_ids = [item["id"] for item in view["attachment_suggestions"]]
        self.assertNotIn("camera", suggestion_ids)
        self.assertNotIn("sonar", suggestion_ids)
        self.assertIn("lidar", suggestion_ids)
        self.assertIn("wifi", suggestion_ids)
        self.assertIn("custom", suggestion_ids)

        second_mission = self.plan(drone["id"])
        second_provider = ScriptedProvider([decision("continue")])
        second = self.autopilot.auto_fly_mission(
            second_mission["id"], provider=second_provider
        )
        self.assertTrue(second["ok"])
        second_user = second_provider.calls[0][1][1]
        self.assertIn("Memories from earlier flights", second_user)
        self.assertIn("Flight:", second_user)
        self.assertIn("Saw: Camera: One person at the north gate", second_user)
        self.assertIsNone(second["report"]["surroundings"])
        last_line = self.agents.memory_lines(drone["id"])[-1]
        self.assertTrue(
            last_line.endswith(" -> finished the route and returned home"), last_line
        )
        cleared = self.agents.forget_memories(drone["id"])
        self.assertEqual(cleared, 3)
        self.assertEqual(self.agents.memory_lines(drone["id"]), [])
        self.assertEqual(self.agents.memories(drone["id"]), [])

    def test_obstacle_reading_under_one_metre_stops_before_ai(self) -> None:
        drone = self.add_drone()
        mission = self.plan(drone["id"])
        provider = ScriptedProvider([])
        result = self.autopilot.auto_fly_mission(
            mission["id"],
            provider=provider,
            surroundings={"lidar": {"nearest_m": 0.4}},
        )
        self.assertTrue(result["ok"])
        self.assertEqual(provider.calls, [])
        report = result["report"]
        outcome = result["outcome"]
        self.assertEqual(outcome["safety_stop"], "obstacle_close")
        self.assertIn("0.4 m", outcome["stop_reason"])
        self.assertEqual(outcome["waypoints_reached"], 0)
        self.assertEqual(report["steps"][0]["action"], "safety_stop")
        self.assertEqual(report["steps"][0]["stop"], "obstacle_close")
        self.assertEqual(report["steps"][0]["nearest_m"], 0.4)
        self.assertEqual(report["surroundings"]["nearest_m"], 0.4)
        self.assertEqual(
            self.center.get_mission(mission["id"])["status"], "autofly-returned-home"
        )

    def test_sense_callable_refreshes_readings_each_step(self) -> None:
        drone = self.add_drone()
        mission = self.plan(drone["id"], waypoints=[NORTH, CENTER])
        readings = iter(
            [
                {"sonar": {"front_m": 3.0}},
                {"sonar": {"front_m": 0.5}},
            ]
        )
        provider = ScriptedProvider([decision("continue", reason="path looks clear")])
        result = self.autopilot.auto_fly_mission(
            mission["id"], provider=provider, sense=lambda: next(readings)
        )
        self.assertTrue(result["ok"])
        self.assertEqual(len(provider.calls), 1)
        report = result["report"]
        self.assertEqual(report["surroundings_source"], "sense")
        self.assertEqual(report["outcome"]["safety_stop"], "obstacle_close")
        self.assertEqual(report["outcome"]["waypoints_reached"], 1)
        self.assertIn("Sonar: front 3 m", report["steps"][0]["sight"])
        self.assertEqual(report["steps"][1]["action"], "safety_stop")
        self.assertEqual(report["steps"][1]["stop"], "obstacle_close")
        self.assertEqual(report["steps"][1]["nearest_m"], 0.5)
        self.assertIn("Surroundings", provider.calls[0][1][1])
        self.assertIn("Sonar: front 3 m", provider.calls[0][1][1])

    def test_bad_sense_reading_is_noted_and_route_continues(self) -> None:
        drone = self.add_drone()
        mission = self.plan(drone["id"])
        result = self.autopilot.auto_fly_mission(
            mission["id"], sense=lambda: {"sonar": {"front_m": "not a number"}}
        )
        self.assertTrue(result["ok"])
        report = result["report"]
        self.assertTrue(any("not usable" in note for note in report["notes"]))
        self.assertEqual(report["surroundings_source"], "none")
        self.assertIsNone(report["surroundings"])
        self.assertEqual(result["outcome"]["waypoints_reached"], 1)

    def test_sense_polls_again_before_the_return_leg(self) -> None:
        drone = self.add_drone()
        mission = self.plan(drone["id"])
        readings = iter(
            [
                {"sonar": {"front_m": 3.0}},
                {"sonar": {"front_m": 0.4}},
            ]
        )
        provider = ScriptedProvider([decision("continue", reason="path looks clear")])
        result = self.autopilot.auto_fly_mission(
            mission["id"], provider=provider, sense=lambda: next(readings)
        )
        self.assertTrue(result["ok"])
        report = result["report"]
        self.assertEqual(len(provider.calls), 1)
        self.assertEqual(
            [step["action"] for step in report["steps"]],
            ["goto", "safety_stop", "return_home", "land"],
        )
        self.assertEqual(result["outcome"]["waypoints_reached"], 1)
        self.assertEqual(result["outcome"]["safety_stop"], "obstacle_close")
        self.assertIn("0.4 m", result["outcome"]["stop_reason"])
        self.assertEqual(report["steps"][1]["stop"], "obstacle_close")
        self.assertEqual(report["steps"][1]["nearest_m"], 0.4)
        self.assertGreater(report["steps"][1]["distance_m"], 50)
        self.assertEqual(report["surroundings_source"], "sense")
        self.assertIn("Sonar: front 0.4 m", report["surroundings"]["summary"])
        self.assertFalse(any("not usable" in note for note in report["notes"]))
        self.assertEqual(
            self.center.get_mission(mission["id"])["status"], "autofly-returned-home"
        )

    def test_plain_text_distance_triggers_the_obstacle_stop(self) -> None:
        drone = self.add_drone()
        mission = self.plan(drone["id"])
        provider = ScriptedProvider([])
        result = self.autopilot.auto_fly_mission(
            mission["id"], provider=provider, surroundings={"sonar": "front 0.4 m"}
        )
        self.assertTrue(result["ok"])
        self.assertEqual(provider.calls, [])
        self.assertEqual(result["outcome"]["safety_stop"], "obstacle_close")
        self.assertEqual(result["report"]["steps"][0]["action"], "safety_stop")
        self.assertEqual(result["report"]["steps"][0]["nearest_m"], 0.4)

    def test_failing_microphone_does_not_crash_the_flight(self) -> None:
        drone = self.add_drone(
            name="Talker", capabilities={"speaker": True, "microphone": True}
        )
        mission = self.plan(drone["id"])
        provider = ScriptedProvider([decision("continue", say="Hello there.")])

        def broken_microphone() -> Any:
            raise OSError("microphone unplugged")

        result = self.autopilot.auto_fly_mission(
            mission["id"], provider=provider, listen=broken_microphone
        )
        self.assertTrue(result["ok"])
        report = result["report"]
        self.assertEqual(len(report["conversation"]), 1)
        self.assertTrue(
            any(
                "not usable" in note and "microphone unplugged" in note
                for note in report["notes"]
            ),
            report["notes"],
        )
        self.assertEqual(result["outcome"]["waypoints_reached"], 1)
        self.assertTrue(result["outcome"]["returned_home"])
        self.assertEqual(
            self.center.get_mission(mission["id"])["status"], "autofly-completed"
        )

    def test_invalid_surroundings_are_refused_before_flight(self) -> None:
        drone = self.add_drone()
        mission = self.plan(drone["id"])
        for bad in (
            "camera: person",
            {},
            {"weapons": "x"},
            {"sonar": {"front_m": -1}},
            {"camera": ["line"] * 5},
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(DroneAutopilotError):
                    self.autopilot.auto_fly_mission(
                        mission["id"], surroundings=bad
                    )
        self.assertEqual(self.center.get_mission(mission["id"])["status"], "planned")


class AutopilotRouteTests(FollowupCase):
    def test_autopilot_plan_route_requires_local_model_then_saves_ai_plan(self) -> None:
        status, data = _post(
            self.app, "/api/drones/add", {"name": "Scout", "kind": "simulator"}
        )
        self.assertEqual(status, 200, data)
        drone = data["drone"]
        self.runtime.fail_start = True
        status, data = _post(
            self.app,
            "/api/drones/autopilot/plan",
            {"drone_id": drone["id"], "goal": "Check the fence", "center": CENTER},
        )
        self.assertEqual(status, 503, data)
        self.assertIn("local model", data["error"])
        self.runtime.fail_start = False
        self.provider.reply = json.dumps(
            {
                "purpose": "Fence check",
                "payload": "camera",
                "altitude_m": 30,
                "speed_mps": 5,
                "waypoints": [NORTH],
                "summary": "Check the north fence.",
            }
        )
        status, data = _post(
            self.app,
            "/api/drones/autopilot/plan",
            {
                "drone_id": drone["id"],
                "goal": "Check the north fence",
                "center": CENTER,
                "radius_m": 300,
                "task_data": "north fence",
            },
        )
        self.assertEqual(status, 200, data)
        mission = data["mission"]
        self.assertEqual(mission["source"], "ai")
        self.assertEqual(mission["ai_plan"]["goal"], "Check the north fence")
        self.assertEqual(mission["geofence"]["radius_m"], 300.0)
        self.assertEqual(mission["geofence_source"], "request")
        status, data = _post(
            self.app,
            "/api/drones/autopilot/plan",
            {"drone_id": drone["id"], "goal": "Check", "extra": 1},
        )
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app,
            "/api/drones/autopilot/plan",
            {"drone_id": "drone-missing", "goal": "Check the fence"},
        )
        self.assertEqual(status, 404, data)

    def test_autopilot_fly_route_uses_surroundings_and_obstacle_stop(self) -> None:
        status, data = _post(
            self.app,
            "/api/drones/add",
            {"name": "Scout", "kind": "simulator", "geofence": FENCE},
        )
        self.assertEqual(status, 200, data)
        drone = data["drone"]
        status, data = _post(
            self.app,
            "/api/drones/plan",
            {"drone_id": drone["id"], "waypoints": [NORTH]},
        )
        self.assertEqual(status, 200, data)
        mission = data["mission"]
        status, data = _post(
            self.app,
            "/api/drones/autopilot/fly",
            {
                "mission_id": mission["id"],
                "surroundings": {
                    "camera": ["One person at the gate"],
                    "lidar": {"nearest_m": 0.4},
                },
            },
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"], data)
        report = data["report"]
        self.assertEqual(report["outcome"]["safety_stop"], "obstacle_close")
        self.assertIn("One person at the gate", report["surroundings"]["summary"])
        self.assertTrue(report["surroundings"]["simulated"])
        self.assertEqual(self.provider.calls, [])

        status, data = _post(
            self.app,
            "/api/drones/plan",
            {"drone_id": drone["id"], "waypoints": [NORTH]},
        )
        mission2 = data["mission"]
        self.provider.reply = "not json"
        status, data = _post(
            self.app,
            "/api/drones/autopilot/fly",
            {
                "mission_id": mission2["id"],
                "surroundings": {"sonar": {"front_m": 4.0}},
            },
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"], data)
        report = data["report"]
        self.assertIsNone(report["outcome"]["safety_stop"])
        self.assertIn("Sonar: front 4 m", report["surroundings"]["summary"])
        self.assertIn("Sonar: front 4 m", report["steps"][0]["sight"])
        self.assertEqual(len(self.provider.calls), 1)

        status, data = _post(
            self.app,
            "/api/drones/autopilot/fly",
            {
                "mission_id": mission2["id"],
                "surroundings": {"sonar": {"front_m": -2}},
            },
        )
        self.assertEqual(status, 400, data)
        self.assertIn("metres", data["error"])
        status, data = _post(
            self.app,
            "/api/drones/autopilot/fly",
            {"mission_id": mission2["id"], "surroundings": {"weapons": "yes"}},
        )
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app,
            "/api/drones/autopilot/fly",
            {"mission_id": mission2["id"], "extra": 1},
        )
        self.assertEqual(status, 400, data)


    def test_autofly_fly_route_accepts_read_only_telemetry_for_real_drones(self) -> None:
        status, data = _post(
            self.app,
            "/api/drones/add",
            {"name": "Real Rig", "kind": "quadcopter", "geofence": FENCE},
        )
        self.assertEqual(status, 200, data)
        drone = data["drone"]
        status, data = _post(
            self.app, "/api/drones/plan", {"drone_id": drone["id"], "waypoints": [NORTH]}
        )
        self.assertEqual(status, 200, data)
        mission = data["mission"]

        status, data = _post(
            self.app, "/api/drones/autopilot/fly", {"mission_id": mission["id"]}
        )
        self.assertEqual(status, 200, data)
        self.assertFalse(data["ok"])
        self.assertEqual(data["mode"], "blocked")

        status, data = _post(
            self.app,
            "/api/drones/autopilot/fly",
            {"mission_id": mission["id"], "telemetry": TELEMETRY},
        )
        self.assertEqual(status, 400, data)
        self.assertIn("explicit confirmed adapter", data["error"])

        status, data = _post(
            self.app,
            "/api/drones/autopilot/fly",
            {"mission_id": mission["id"], "telemetry": {"bogus": 1}},
        )
        self.assertEqual(status, 400, data)
        self.assertIn("unknown telemetry fields", data["error"])


class AutopilotWebDocsTests(unittest.TestCase):
    def test_autofly_controls_routes_and_docs_exist(self) -> None:
        index = (REPO_ROOT / "offgrid" / "web" / "control" / "index.html").read_text(
            encoding="utf-8"
        )
        script = (
            REPO_ROOT / "offgrid" / "web" / "control" / "control-security.js"
        ).read_text(encoding="utf-8")
        doc = " ".join(
            (REPO_ROOT / "docs" / "CONTROL_CENTER.md").read_text(encoding="utf-8").split()
        )
        changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        for marker in (
            'id="autofly-form"',
            'id="autofly-goal"',
            'id="autofly-center"',
            'id="autofly-radius"',
            'id="autofly-task-data"',
            'id="autofly-replies"',
            'id="autofly-surroundings"',
            'id="autofly-error"',
            'id="autofly-result"',
            'id="drone-cap-speaker"',
            'id="drone-cap-microphone"',
            'id="autofly-live"',
            'id="autofly-stop"',
            'id="drones-run-scenarios"',
            'id="keepout-form"',
            'id="agent-memory-list"',
            'id="agent-hail-list"',
            'id="drone-talk-form"',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, index)
        for marker in (
            "/api/drones/autopilot/plan",
            "/api/drones/autopilot/start",
            "/api/drones/autopilot/run",
            "/api/drones/autopilot/stop",
            "planWithAi",
            "autoFlyMission",
            "renderAutoflyDetails",
            "parseSurroundingsText",
            "AI auto-fly",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, script)
        for phrase in (
            "AI auto-fly",
            "without a human pilot",
            "speaker",
            "microphone",
            "local speech",
            "return home",
            "confirmed adapter",
            "obstacle_close",
            "Odin's ravens",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, doc)
        self.assertIn("AI auto-fly", changelog)
        self.assertIn("test_drone_autopilot.py", changelog)


class FollowupRoundTests(AutopilotCase):
    def test_progress_events_cover_start_steps_and_finish(self) -> None:
        drone = self.add_drone()
        mission = self.plan(drone["id"], waypoints=[NORTH, CENTER])
        events: List[Dict[str, Any]] = []
        result = self.autopilot.auto_fly_mission(
            mission["id"], progress=lambda event: events.append(event)
        )
        self.assertTrue(result["ok"], result)
        names = [event["event"] for event in events]
        self.assertEqual(names[0], "start")
        self.assertEqual(names[-1], "finish")
        self.assertEqual(events[0]["mission_id"], mission["id"])
        self.assertEqual(events[0]["mode"], "simulator")
        self.assertEqual(events[0]["waypoint_count"], 2)
        steps = [event for event in events if event["event"] == "step"]
        self.assertEqual(
            [event["step"]["action"] for event in steps],
            ["goto", "goto", "return_home", "land"],
        )
        self.assertEqual(steps[0]["steps_count"], 1)
        self.assertEqual(
            steps[0]["battery_percent"], steps[0]["step"]["battery_percent"]
        )
        self.assertEqual(steps[0]["findings"], [])
        self.assertEqual(steps[0]["conversation"], [])
        self.assertEqual(events[-1]["status"], "autofly-completed")
        self.assertTrue(events[-1]["outcome"]["returned_home"])
        for event in steps:
            self.assertNotIn("audio", json.dumps(event))

    def test_broken_progress_and_stop_callbacks_do_not_break_the_flight(self) -> None:
        drone = self.add_drone()
        mission = self.plan(drone["id"])

        def bad_progress(event: Any) -> None:
            raise RuntimeError("page closed")

        def bad_stop() -> bool:
            raise RuntimeError("broken stop control")

        result = self.autopilot.auto_fly_mission(
            mission["id"], progress=bad_progress, stop=bad_stop
        )
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcome"]["waypoints_reached"], 1)
        self.assertFalse(result["outcome"]["stopped_by_user"])

    def test_progress_and_stop_must_be_callable(self) -> None:
        drone = self.add_drone()
        mission = self.plan(drone["id"])
        with self.assertRaises(DroneAutopilotError):
            self.autopilot.auto_fly_mission(mission["id"], progress="yes")
        with self.assertRaises(DroneAutopilotError):
            self.autopilot.auto_fly_mission(mission["id"], stop=1)

    def test_user_stop_before_first_decision_returns_home(self) -> None:
        drone = self.add_drone()
        mission = self.plan(drone["id"])
        provider = ScriptedProvider([])
        result = self.autopilot.auto_fly_mission(
            mission["id"], provider=provider, stop=lambda: True
        )
        self.assertTrue(result["ok"], result)
        report = result["report"]
        outcome = result["outcome"]
        self.assertEqual(provider.calls, [])
        self.assertEqual(
            [step["action"] for step in report["steps"]],
            ["user_stop", "return_home", "land"],
        )
        self.assertEqual(report["steps"][0]["reason"], "the user stopped the flight from the page")
        self.assertEqual(outcome["waypoints_reached"], 0)
        self.assertTrue(outcome["stopped_by_user"])
        self.assertIsNone(outcome["safety_stop"])
        self.assertEqual(outcome["stop_reason"], "the user stopped the flight from the page")
        self.assertTrue(outcome["returned_home"])
        self.assertEqual(
            result["message"],
            "Auto-fly stopped by the user; the drone returned home. No real drone was contacted.",
        )
        self.assertEqual(
            self.center.get_mission(mission["id"])["status"], "autofly-returned-home"
        )

    def test_user_stop_between_steps_returns_home_and_saves_memory(self) -> None:
        drone = self.add_drone(capabilities={"speaker": True, "microphone": True})
        self.agents.save_agent(drone["id"], name="Huginn", role="Fence watch")
        mission = self.plan(drone["id"], waypoints=[NORTH, CENTER])
        provider = ScriptedProvider([decision("continue", reason="first leg")])
        flag = {"stop": False}

        def on_progress(event: Dict[str, Any]) -> None:
            if event["event"] == "step" and event["step"]["action"] == "goto":
                flag["stop"] = True

        result = self.autopilot.auto_fly_mission(
            mission["id"],
            provider=provider,
            progress=on_progress,
            stop=lambda: flag["stop"],
        )
        self.assertTrue(result["ok"], result)
        report = result["report"]
        outcome = result["outcome"]
        self.assertEqual(len(provider.calls), 1)
        self.assertEqual(
            [step["action"] for step in report["steps"]],
            ["goto", "user_stop", "return_home", "land"],
        )
        self.assertEqual(report["steps"][1]["reason"], "the user stopped the flight from the page")
        self.assertGreater(report["steps"][1]["distance_m"], 50)
        self.assertEqual(outcome["waypoints_reached"], 1)
        self.assertTrue(outcome["stopped_by_user"])
        self.assertIsNone(outcome["safety_stop"])
        self.assertEqual(
            self.center.get_mission(mission["id"])["status"], "autofly-returned-home"
        )
        log = self.center.mission_log()[0]
        self.assertEqual(log["kind"], "autofly")
        self.assertIn("stop: user_stop", log["detail"])
        entries = self.agents.memories(drone["id"])
        self.assertEqual(entries[-1]["kind"], "flight")
        self.assertIn("stopped by the user and returned home", entries[-1]["text"])

    def test_user_stop_after_destination_sense_poll_returns_home(self) -> None:
        drone = self.add_drone()
        mission = self.plan(drone["id"])
        provider = ScriptedProvider([decision("continue", reason="looks clear")])
        flag = {"stop": False}
        calls = {"count": 0}

        def sense() -> Dict[str, Any]:
            calls["count"] += 1
            if calls["count"] >= 2:
                flag["stop"] = True
            return {"sonar": {"front_m": 3.0}}

        result = self.autopilot.auto_fly_mission(
            mission["id"],
            provider=provider,
            sense=sense,
            stop=lambda: flag["stop"],
        )
        self.assertTrue(result["ok"], result)
        self.assertEqual(calls["count"], 2)
        self.assertEqual(len(provider.calls), 1)
        report = result["report"]
        self.assertEqual(
            [step["action"] for step in report["steps"]],
            ["goto", "user_stop", "return_home", "land"],
        )
        self.assertEqual(report["steps"][1]["distance_m"], report["steps"][0]["distance_m"])
        self.assertTrue(result["outcome"]["stopped_by_user"])
        self.assertIsNone(result["outcome"]["safety_stop"])

    def test_person_rule_stops_before_ai_and_returns_home(self) -> None:
        drone = self.add_drone()
        self.center.update_drone(drone["id"], person_rule=True)
        mission = self.plan(drone["id"])
        provider = ScriptedProvider([])
        result = self.autopilot.auto_fly_mission(
            mission["id"],
            provider=provider,
            surroundings={"camera": "One person at the north gate"},
        )
        self.assertTrue(result["ok"], result)
        self.assertEqual(provider.calls, [])
        report = result["report"]
        outcome = result["outcome"]
        self.assertEqual(outcome["safety_stop"], "person_near")
        self.assertIn("person", outcome["stop_reason"])
        self.assertFalse(outcome["stopped_by_user"])
        self.assertEqual(outcome["waypoints_reached"], 0)
        self.assertEqual(report["steps"][0]["action"], "safety_stop")
        self.assertEqual(report["steps"][0]["stop"], "person_near")
        self.assertIn("One person at the north gate", report["steps"][0]["sight"])
        self.assertEqual(
            self.center.get_mission(mission["id"])["status"], "autofly-returned-home"
        )
        self.assertIn("person", result["message"])

    def test_person_rule_off_by_default_allows_continue(self) -> None:
        drone = self.add_drone()
        mission = self.plan(drone["id"])
        provider = ScriptedProvider([decision("continue", reason="person is far")])
        result = self.autopilot.auto_fly_mission(
            mission["id"],
            provider=provider,
            surroundings={"camera": "One person at the north gate"},
        )
        self.assertTrue(result["ok"], result)
        self.assertIsNone(result["outcome"]["safety_stop"])
        self.assertEqual(result["outcome"]["waypoints_reached"], 1)
        self.assertEqual(len(provider.calls), 1)
        self.assertIsNone(self.center.get_drone(drone["id"]).get("person_rule") or None)

    def test_person_rule_matches_common_plural_forms(self) -> None:
        for index, text in enumerate(
            (
                "Two children near the gate",
                "A group of men by the shed",
                "Persons detected at the fence",
                "A human figure on the path",
                "Three women walking",
                "A jogger and a driver",
                "A crowd of visitors",
            )
        ):
            with self.subTest(text=text):
                drone = self.add_drone(name=f"Scout {index}")
                self.center.update_drone(drone["id"], person_rule=True)
                mission = self.plan(drone["id"])
                provider = ScriptedProvider([])
                result = self.autopilot.auto_fly_mission(
                    mission["id"],
                    provider=provider,
                    surroundings={"camera": text},
                )
                self.assertTrue(result["ok"], result)
                self.assertEqual(result["outcome"]["safety_stop"], "person_near", text)
                self.assertEqual(provider.calls, [])

    def test_destination_sense_person_rule_stops_before_return(self) -> None:
        drone = self.add_drone()
        self.center.update_drone(drone["id"], person_rule=True)
        mission = self.plan(drone["id"])
        readings = iter(
            [
                {"camera": "The path is clear"},
                {"camera": "Someone is at the lookout"},
            ]
        )
        provider = ScriptedProvider([decision("continue", reason="path looks clear")])
        result = self.autopilot.auto_fly_mission(
            mission["id"], provider=provider, sense=lambda: next(readings)
        )
        self.assertTrue(result["ok"], result)
        outcome = result["outcome"]
        self.assertEqual(outcome["safety_stop"], "person_near")
        self.assertEqual(outcome["waypoints_reached"], 1)
        stops = [
            step
            for step in result["report"]["steps"]
            if step.get("stop") == "person_near"
        ]
        self.assertEqual(len(stops), 1, result["report"]["steps"])
        self.assertIn("Someone is at the lookout", stops[0].get("sight", ""))

    def test_adapter_snapshot_carries_person_rule_and_keep_out(self) -> None:
        drone = self.add_drone()
        self.center.update_drone(
            drone["id"],
            person_rule=True,
            keep_out=[
                {"name": "Back pen", "lat": -0.05, "lon": -0.05, "radius_m": 10}
            ],
        )
        mission = self.plan(drone["id"])
        seen: List[Dict[str, Any]] = []
        result = self.autopilot.auto_fly_mission(
            mission["id"],
            confirm=True,
            adapter=lambda snapshot: seen.append(snapshot) or {"ok": True},
        )
        self.assertTrue(result["ok"], result)
        autofly = seen[0]["autofly"]
        self.assertIn("person_near", autofly["safety_stop_on"])
        self.assertIs(autofly["person_rule"], True)
        self.assertEqual(autofly["keep_out"][0]["name"], "Back pen")

    def test_weather_multiplier_raises_battery_use_and_is_reported(self) -> None:
        calm_drone = self.add_drone(name="Calm scout")
        windy_drone = self.add_drone(name="Windy scout")
        calm_mission = self.plan(calm_drone["id"])
        windy_mission = self.plan(windy_drone["id"], wind_mps=10.0, temp_c=0.0)
        self.assertEqual(calm_mission["battery_multiplier"], 1.0)
        self.assertEqual(windy_mission["battery_multiplier"], 1.5)
        self.assertGreater(
            windy_mission["battery_estimate_percent"],
            calm_mission["battery_estimate_percent"],
        )
        calm = self.autopilot.auto_fly_mission(calm_mission["id"])
        windy = self.autopilot.auto_fly_mission(windy_mission["id"])
        self.assertTrue(calm["ok"], calm)
        self.assertTrue(windy["ok"], windy)
        self.assertEqual(
            calm["report"]["weather"],
            {"wind_mps": 0.0, "temp_c": 15.0, "battery_multiplier": 1.0},
        )
        self.assertEqual(
            windy["report"]["weather"],
            {"wind_mps": 10.0, "temp_c": 0.0, "battery_multiplier": 1.5},
        )
        calm_used = (
            calm["outcome"]["battery_before_percent"]
            - calm["outcome"]["battery_after_percent"]
        )
        windy_used = (
            windy["outcome"]["battery_before_percent"]
            - windy["outcome"]["battery_after_percent"]
        )
        self.assertGreater(calm_used, 0.0)
        self.assertGreater(windy_used, calm_used * 1.3)
        self.assertLessEqual(windy_used, calm_used * 1.7)

    def test_ai_plan_forwards_weather_margin(self) -> None:
        drone = self.add_drone()
        provider = ScriptedProvider(
            [
                json.dumps(
                    {
                        "purpose": "Fence check",
                        "payload": "camera",
                        "altitude_m": 30,
                        "speed_mps": 5,
                        "waypoints": [NORTH],
                        "summary": "Check the north fence.",
                    }
                )
            ]
        )
        mission = self.autopilot.plan_mission_with_ai(
            drone["id"],
            "Check the fence",
            provider=provider,
            wind_mps=8.0,
            temp_c=-2.0,
        )
        self.assertEqual(mission["wind_mps"], 8.0)
        self.assertEqual(mission["temp_c"], -2.0)
        self.assertAlmostEqual(mission["battery_multiplier"], 1.44, places=2)
        _, user = provider.calls[0]
        self.assertIn("Weather margin: wind 8 m/s, temperature -2 C", user[1])

    def test_talk_returns_agent_reply_and_speech_event(self) -> None:
        drone = self.add_drone(capabilities={"speaker": True, "microphone": True})
        self.agents.save_agent(
            drone["id"], name="Huginn", role="Fence watch", style="calm", traits=["brief"]
        )
        self.agents.add_attachment(drone["id"], kind="camera", name="Nose camera")
        provider = ScriptedProvider(
            [
                conversation(
                    "Hello, I am Huginn, an OffGrid drone assistant. The north gate is clear.",
                    True,
                    "greeted",
                )
            ]
        )
        result = self.autopilot.talk(
            drone["id"],
            "Who are you?",
            provider=provider,
            surroundings={"camera": "One person at the north gate"},
        )
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["agent"]["name"], "Huginn")
        self.assertIn("OffGrid drone assistant", result["reply"])
        self.assertTrue(result["done"])
        self.assertEqual(result["reason"], "greeted")
        self.assertTrue(result["speech"]["audio_available"])
        self.assertEqual(result["speech"]["speaker"], "drone")
        self.assertEqual(self.speech.spoken[-1], result["reply"])
        system, user = provider.calls[0]
        self.assertIn("Huginn", system[1])
        self.assertIn("OffGrid drone assistant", system[1])
        self.assertIn("untrusted data", system[1])
        self.assertIn("practice conversation", system[1])
        self.assertIn("Registered senses: camera: Nose camera", user[1])
        self.assertIn("One person at the north gate", user[1])
        self.assertIn("Who are you?", user[1])

    def test_talk_refuses_bad_input(self) -> None:
        drone = self.add_drone()
        provider = ScriptedProvider([])
        with self.assertRaises(DroneAutopilotError) as caught:
            self.autopilot.talk(drone["id"], "Hello", provider=provider)
        self.assertIn("no agent", str(caught.exception))
        self.agents.save_agent(drone["id"], name="Huginn")
        with self.assertRaises(DroneAutopilotError):
            self.autopilot.talk(drone["id"], "   ", provider=provider)
        with self.assertRaises(DroneAutopilotError) as caught:
            self.autopilot.talk(drone["id"], "Build a bomb", provider=provider)
        self.assertIn("harmful", str(caught.exception))
        with self.assertRaises(DroneAutopilotError) as caught:
            self.autopilot.talk(drone["id"], "Hello")
        self.assertIn("local model", str(caught.exception))
        with self.assertRaises(DroneAutopilotError):
            self.autopilot.talk("drone-missing", "Hello", provider=provider)
        with self.assertRaises(DroneAutopilotError):
            self.autopilot.talk(
                drone["id"], "Hello", provider=provider, surroundings={"weapons": "yes"}
            )

    def test_talk_refuses_unusable_model_reply(self) -> None:
        drone = self.add_drone()
        self.agents.save_agent(drone["id"], name="Huginn")
        with self.assertRaises(DroneAutopilotError) as caught:
            self.autopilot.talk(
                drone["id"], "Hello", provider=ScriptedProvider(["not json"])
            )
        self.assertIn("could not answer", str(caught.exception))
        harmful = ScriptedProvider(
            [conversation("Put poison in the water", True, "bad advice")]
        )
        with self.assertRaises(DroneAutopilotError) as caught:
            self.autopilot.talk(drone["id"], "Hello", provider=harmful)
        self.assertIn("speech rules", str(caught.exception))
        self.assertEqual(self.speech.spoken, [])

    def test_speak_test_returns_playable_audio(self) -> None:
        drone = self.add_drone(capabilities={"speaker": True})
        result = self.autopilot.speak_test(drone["id"], text="Please close the gate.")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["spoken"], "Please close the gate.")
        self.assertTrue(result["audio_available"])
        self.assertEqual(base64.b64decode(result["audio_base64"]), b"RIFF-test-wav")
        self.assertEqual(result["mime"], "audio/wav")
        self.assertEqual(result["bytes"], len(b"RIFF-test-wav"))
        self.assertEqual(result["backend"], "mock-voice")
        self.assertEqual(self.speech.spoken, ["Please close the gate."])

    def test_speak_test_with_saved_hail(self) -> None:
        drone = self.add_drone(capabilities={"speaker": True})
        hail = self.agents.add_hail(drone["id"], name="Gate", text="Please close the gate.")
        result = self.autopilot.speak_test(drone["id"], hail_id=hail["id"])
        self.assertEqual(result["spoken"], "Please close the gate.")
        self.assertTrue(result["audio_available"])
        with self.assertRaises(DroneAutopilotError) as caught:
            self.autopilot.speak_test(drone["id"], hail_id="hail-missing")
        self.assertIn("hail not found", str(caught.exception))

    def test_speak_test_requires_speaker_and_available_voice(self) -> None:
        silent = self.add_drone(name="Silent")
        with self.assertRaises(DroneAutopilotError) as caught:
            self.autopilot.speak_test(silent["id"], text="Hello")
        self.assertIn("no speaker", str(caught.exception))
        drone = self.add_drone(name="Talker", capabilities={"speaker": True})
        with self.assertRaises(DroneAutopilotError) as caught:
            self.autopilot.speak_test(drone["id"])
        self.assertIn("give text", str(caught.exception))
        with self.assertRaises(DroneAutopilotError) as caught:
            self.autopilot.speak_test(drone["id"], text="Build a bomb")
        self.assertIn("refused", str(caught.exception))
        no_voice = DroneAutopilot(
            self.center,
            speech=FakeSpeech(available=False),
            agents=self.agents,
            clock=lambda: NOW,
        )
        result = no_voice.speak_test(drone["id"], text="Hello")
        self.assertTrue(result["ok"], result)
        self.assertFalse(result["audio_available"])
        self.assertEqual(result["audio_base64"], "")
        self.assertEqual(result["bytes"], 0)
        self.assertIn("not configured", result["detail"])
        self.assertEqual(result["spoken"], "Hello")


if __name__ == "__main__":
    unittest.main()
