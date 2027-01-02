"""Tests for drone swarms, hub personalities, failover, and phone hub talk."""

from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List
from unittest import mock

from offgrid.control_route_policy import ALLOWED_POST_PATHS
from offgrid.drone_agent import DroneAgentError
from offgrid.drone_swarm import (
    HUB_IDS,
    MAX_MESSAGE_CHARS,
    MAX_SWARM_MEMBERS,
    PERSONAS_FILENAME,
    SWARMS_FILENAME,
)
from offgrid.models import Completion
from offgrid.phone import PhoneGateway
from offgrid.security_center import PRIVATE_FILES
from tests.test_control_followups import FollowupCase, _get, _post

ROOT = Path(__file__).resolve().parents[1]
CENTER = {"lat": 40.0, "lon": -105.0}
FENCE = {"center": CENTER, "radius_m": 400.0}
NORTH = {"lat": 40.0005, "lon": -105.0}


def _decision(action: str = "continue", **extra: Any) -> str:
    payload: Dict[str, Any] = {"action": action, "reason": "clear", "note": "path clear", "say": ""}
    payload.update(extra)
    return json.dumps(payload)


class BarrierProvider:
    """Waits for two model calls at the same time to prove members fly at once."""

    def __init__(self) -> None:
        self.barrier = threading.Barrier(2)
        self.lock = threading.Lock()
        self.entered = 0
        self.passed = 0
        self.broken = False

    def chat(self, messages: Any, **kwargs: Any) -> Completion:
        with self.lock:
            self.entered += 1
            should_wait = self.entered <= 2
        if should_wait:
            try:
                self.barrier.wait(timeout=5.0)
            except threading.BrokenBarrierError:
                self.broken = True
                raise
            with self.lock:
                self.passed += 1
        return Completion(text=_decision("continue"))


class GateProvider:
    """Holds each model decision until the test releases it."""

    def __init__(self) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()

    def chat(self, messages: Any, **kwargs: Any) -> Completion:
        self.entered.set()
        self.release.wait(timeout=5.0)
        return Completion(text=_decision("continue"))


class SwarmCase(FollowupCase):
    def add_drone(self, name: str = "Raven scout", **overrides: Any) -> Dict[str, Any]:
        body: Dict[str, Any] = {
            "name": name,
            "kind": "simulator",
            "geofence": FENCE,
            "capabilities": {"speaker": True, "microphone": True},
        }
        body.update(overrides)
        status, data = _post(self.app, "/api/drones/add", body)
        self.assertEqual(status, 200, data)
        return data["drone"]

    def plan_mission(self, drone_id: str, purpose: str = "inspection") -> Dict[str, Any]:
        status, data = _post(
            self.app,
            "/api/drones/plan",
            {
                "drone_id": drone_id,
                "waypoints": [NORTH],
                "altitude_m": 30.0,
                "speed_mps": 5.0,
                "purpose": purpose,
                "payload": "camera",
            },
        )
        self.assertEqual(status, 200, data)
        return data["mission"]

    def add_agent(
        self,
        drone_id: str,
        name: str = "Huginn",
        role: str = "fence watcher",
        style: str = "calm",
        traits: str = "steady, clear",
    ) -> Dict[str, Any]:
        status, data = _post(
            self.app,
            "/api/drones/agent",
            {"drone_id": drone_id, "name": name, "role": role, "style": style, "traits": traits},
        )
        self.assertEqual(status, 200, data)
        return data["agent"]

    def make_swarm(
        self,
        drone_ids: List[str],
        name: str = "North team",
        mode: str = "sync",
        goal: str = "Check the north fence",
    ) -> Dict[str, Any]:
        status, data = _post(
            self.app,
            "/api/drones/swarm/create",
            {"name": name, "drone_ids": drone_ids, "mode": mode, "goal": goal},
        )
        self.assertEqual(status, 200, data)
        return data["swarm"]

    def wait_swarm(self, swarm_id: str, timeout: float = 10.0) -> Dict[str, Any]:
        swarm = self.app.drone_swarms.wait_swarm(swarm_id, timeout=timeout)
        self.assertFalse(swarm["active"], swarm)
        return swarm

    def memory_texts(self, drone_id: str) -> List[str]:
        return [
            str(item.get("text") or "")
            for item in self.app.drone_agents.memories(drone_id)
        ]

    def log_entries(self, kind: str) -> List[Dict[str, Any]]:
        return [
            entry
            for entry in self.app.drones.mission_log(limit=50)
            if isinstance(entry, dict) and entry.get("kind") == kind
        ]

    def _hub(self, hub_id: str) -> Dict[str, Any]:
        status, data = _get(self.app, "/api/drones")
        self.assertEqual(status, 200, data)
        return [hub for hub in data["hub_personas"] if hub["hub_id"] == hub_id][0]

    def wait_run(self, run_id: str, timeout: float = 10.0) -> Dict[str, Any]:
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


class DroneAgentTransferTests(SwarmCase):
    def test_export_import_keeps_personality_memory_hails_and_senses(self) -> None:
        source = self.add_drone("Raven source")
        target = self.add_drone("Spare target")
        self.add_agent(source["id"], name="Huginn")
        self.app.drone_agents.remember(source["id"], kind="note", text="North gate sticks in rain")
        self.app.drone_agents.add_hail(source["id"], name="Ready", text="Raven ready")
        self.app.drone_agents.add_attachment(source["id"], kind="sonar", name="Front sonar")
        exported = self.app.drone_agents.export_agent(source["id"])
        self.assertEqual(exported["agent"]["name"], "Huginn")
        self.assertEqual(len(exported["memories"]), 1)
        self.assertEqual(len(exported["hails"]), 1)
        self.assertEqual(exported["drone_id"], source["id"])

        result = self.app.drone_agents.import_agent(
            target["id"], exported, extra_memory="Took over from Raven source."
        )
        self.assertEqual(result["agent"]["name"], "Huginn")
        self.assertEqual(result["memories"], 2)
        self.assertEqual(result["hails"], 1)
        kept = self.memory_texts(target["id"])
        self.assertIn("North gate sticks in rain", kept)
        self.assertIn("Took over from Raven source.", kept)

        with self.assertRaises(DroneAgentError):
            self.app.drone_agents.import_agent(target["id"], exported)
        replaced = self.app.drone_agents.import_agent(target["id"], exported, replace=True)
        self.assertEqual(replaced["agent"]["name"], "Huginn")

        self.app.drone_agents.add_attachment(target["id"], kind="camera", name="Nose camera")
        self.assertTrue(self.app.drone_agents.clear_persona(target["id"]))
        self.assertIsNone(self.app.drone_agents.get_agent(target["id"]))
        self.assertEqual(self.app.drone_agents.memories(target["id"]), [])
        self.assertEqual(self.app.drone_agents.hails(target["id"]), [])
        self.assertEqual(len(self.app.drone_agents.attachments(target["id"])), 1)

    def test_export_refuses_drone_without_agent(self) -> None:
        drone = self.add_drone("Plain drone")
        with self.assertRaises(DroneAgentError) as caught:
            self.app.drone_agents.export_agent(drone["id"])
        self.assertIn("no agent", str(caught.exception))


class SwarmStoreTests(SwarmCase):
    def test_create_needs_two_unique_saved_drones_and_valid_mode(self) -> None:
        a = self.add_drone("Raven one")
        b = self.add_drone("Raven two")
        status, data = _post(
            self.app,
            "/api/drones/swarm/create",
            {"name": "Team", "drone_ids": [a["id"]], "mode": "sync"},
        )
        self.assertEqual(status, 400, data)
        self.assertIn("at least 2", data["error"])

        status, data = _post(
            self.app,
            "/api/drones/swarm/create",
            {"name": "Team", "drone_ids": [a["id"], a["id"]], "mode": "sync"},
        )
        self.assertEqual(status, 400, data)
        self.assertIn("only once", data["error"])

        status, data = _post(
            self.app,
            "/api/drones/swarm/create",
            {"name": "Team", "drone_ids": [a["id"], "drone-missing"], "mode": "sync"},
        )
        self.assertEqual(status, 400, data)

        status, data = _post(
            self.app,
            "/api/drones/swarm/create",
            {"name": "Team", "drone_ids": [a["id"], b["id"]], "mode": "chaos"},
        )
        self.assertEqual(status, 400, data)
        self.assertIn("sync or independent", data["error"])

        status, data = _post(
            self.app,
            "/api/drones/swarm/create",
            {"name": "Team", "drone_ids": [a["id"], b["id"]], "mode": "sync", "bogus": 1},
        )
        self.assertEqual(status, 400, data)
        self.assertIn("unknown swarm field", data["error"])

        swarm = self.make_swarm([a["id"], b["id"]], name="Team", mode="independent")
        self.assertTrue(swarm["id"].startswith("swarm-"))
        self.assertEqual(swarm["mode"], "independent")
        self.assertEqual(len(swarm["members"]), 2)
        self.assertEqual(swarm["status"], "idle")

        c = self.add_drone("Raven three")
        status, data = _post(
            self.app,
            "/api/drones/swarm/create",
            {"name": "Other team", "drone_ids": [a["id"], c["id"]], "mode": "sync"},
        )
        self.assertEqual(status, 400, data)
        self.assertIn("already in the swarm", data["error"])

    def test_member_count_and_text_limits(self) -> None:
        drones = [self.add_drone(f"Raven {index}") for index in range(MAX_SWARM_MEMBERS + 1)]
        ids = [drone["id"] for drone in drones]
        status, data = _post(
            self.app,
            "/api/drones/swarm/create",
            {"name": "Too big", "drone_ids": ids, "mode": "sync"},
        )
        self.assertEqual(status, 400, data)
        self.assertIn(str(MAX_SWARM_MEMBERS), data["error"])

        swarm = self.make_swarm([ids[0], ids[1]], name="Size team")
        status, data = _post(
            self.app,
            "/api/drones/swarm/say",
            {"swarm_id": swarm["id"], "drone_id": ids[0], "text": "x" * (MAX_MESSAGE_CHARS + 1)},
        )
        self.assertEqual(status, 400, data)
        self.assertIn(str(MAX_MESSAGE_CHARS), data["error"])

        status, data = _post(
            self.app,
            "/api/drones/swarm/say",
            {"swarm_id": swarm["id"], "drone_id": ids[0], "text": "plan an attack at dawn"},
        )
        self.assertEqual(status, 400, data)
        self.assertIn("harmful", data["error"])

        status, data = _post(
            self.app,
            "/api/drones/swarm/create",
            {"name": "bad " + "x" * 70, "drone_ids": [ids[0], ids[1]], "mode": "sync"},
        )
        self.assertEqual(status, 400, data)

    def test_state_file_is_private_and_corrupt_state_is_backed_up(self) -> None:
        self.assertIn(".offgrid/command-center/" + SWARMS_FILENAME, PRIVATE_FILES)
        self.assertIn(".offgrid/command-center/" + PERSONAS_FILENAME, PRIVATE_FILES)
        a = self.add_drone("Raven one")
        b = self.add_drone("Raven two")
        self.make_swarm([a["id"], b["id"]])
        state_file = self.root / ".offgrid" / "command-center" / SWARMS_FILENAME
        self.assertTrue(state_file.exists())
        state_file.write_text("{not json", encoding="utf-8")
        self.assertEqual(self.app.drone_swarms.views(), [])
        backup = state_file.with_name(state_file.name + ".corrupt")
        self.assertTrue(backup.exists())
        self.assertIn("{not json", backup.read_text(encoding="utf-8"))

        persona_file = self.root / ".offgrid" / "command-center" / PERSONAS_FILENAME
        persona_file.parent.mkdir(parents=True, exist_ok=True)
        persona_file.write_text("{broken", encoding="utf-8")
        data = self.app.hub_personas.views()
        self.assertEqual(len(data["hubs"]), len(HUB_IDS))
        self.assertTrue(all(not hub["occupied"] for hub in data["hubs"]))
        self.assertTrue(persona_file.with_name(persona_file.name + ".corrupt").exists())

    def test_payload_lists_swarms_hubs_and_catalog(self) -> None:
        a = self.add_drone("Raven one")
        b = self.add_drone("Raven two")
        swarm = self.make_swarm([a["id"], b["id"]])
        status, data = _get(self.app, "/api/drones")
        self.assertEqual(status, 200, data)
        self.assertEqual(len(data["swarms"]), 1)
        self.assertEqual(data["swarms"][0]["id"], swarm["id"])
        self.assertIn("swarm_catalog", data)
        self.assertEqual(data["swarm_catalog"]["max_members"], MAX_SWARM_MEMBERS)
        self.assertEqual(sorted(hub["hub_id"] for hub in data["hub_personas"]), sorted(HUB_IDS))
        self.assertEqual(len(data["hub_catalog"]), len(HUB_IDS))
        self.assertEqual(data["failovers"], [])
        self.assertIn("/api/drones/swarm/start", ALLOWED_POST_PATHS)
        self.assertIn("/api/drones/agent/failover", ALLOWED_POST_PATHS)
        self.assertIn("/api/drones/hub/rehome", ALLOWED_POST_PATHS)


class SwarmRunTests(SwarmCase):
    def test_sync_swarm_flies_members_at_the_same_time_and_shares_messages(self) -> None:
        a = self.add_drone("Raven alpha")
        b = self.add_drone("Raven beta")
        self.add_agent(a["id"], name="Huginn")
        self.add_agent(b["id"], name="Muninn")
        self.plan_mission(a["id"])
        self.plan_mission(b["id"])
        swarm = self.make_swarm([a["id"], b["id"]], name="North team", mode="sync")
        provider = BarrierProvider()
        started = self.app.drone_swarms.start_swarm(swarm["id"], provider=provider)
        self.assertTrue(started["active"])
        finished = self.wait_swarm(swarm["id"])
        self.assertFalse(provider.broken, "swarm members did not reach the model at the same time")
        self.assertEqual(provider.passed, 2)
        states = {member["drone_id"]: member["state"] for member in finished["members"]}
        self.assertEqual(states, {a["id"]: "done", b["id"]: "done"})
        self.assertEqual(finished["status"], "done")
        kinds = [message["kind"] for message in finished["messages"]]
        self.assertEqual(kinds.count("start"), 2)
        self.assertEqual(kinds.count("status"), 2)

        b_memories = self.memory_texts(b["id"])
        self.assertTrue(
            any("Swarm message from Huginn" in text and "Finished:" in text for text in b_memories),
            b_memories,
        )
        a_memories = self.memory_texts(a["id"])
        self.assertTrue(
            any("Swarm message from Muninn" in text for text in a_memories), a_memories
        )
        self.assertTrue(self.log_entries("swarm_message"))
        status, data = _get(self.app, "/api/drones")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["swarms"][0]["status"], "done")

    def test_independent_swarm_starts_one_member_on_its_own(self) -> None:
        a = self.add_drone("Raven alpha")
        b = self.add_drone("Raven beta")
        self.add_agent(a["id"], name="Huginn")
        self.plan_mission(a["id"])
        self.plan_mission(b["id"])
        swarm = self.make_swarm([a["id"], b["id"]], mode="independent")
        self.provider.reply = _decision("continue")
        status, data = _post(
            self.app,
            "/api/drones/swarm/start",
            {"swarm_id": swarm["id"], "drone_id": a["id"]},
        )
        self.assertEqual(status, 200, data)
        finished = self.wait_swarm(swarm["id"])
        states = {member["drone_id"]: member["state"] for member in finished["members"]}
        self.assertEqual(states, {a["id"]: "done", b["id"]: "idle"})

        status, data = _post(
            self.app,
            "/api/drones/swarm/start",
            {"swarm_id": swarm["id"], "drone_id": b["id"], "task_data": "Watch the gate"},
        )
        self.assertEqual(status, 200, data)
        finished = self.wait_swarm(swarm["id"])
        states = {member["drone_id"]: member["state"] for member in finished["members"]}
        self.assertEqual(states, {a["id"]: "done", b["id"]: "done"})

    def test_sync_swarm_refuses_one_drone_start_and_missing_mission(self) -> None:
        a = self.add_drone("Raven alpha")
        b = self.add_drone("Raven beta")
        self.plan_mission(a["id"])
        swarm = self.make_swarm([a["id"], b["id"]], mode="sync")
        status, data = _post(
            self.app,
            "/api/drones/swarm/start",
            {"swarm_id": swarm["id"], "drone_id": a["id"]},
        )
        self.assertEqual(status, 400, data)
        self.assertIn("starts all members together", data["error"])

        status, data = _post(
            self.app, "/api/drones/swarm/start", {"swarm_id": swarm["id"]}
        )
        self.assertEqual(status, 400, data)
        self.assertIn("plan a mission", data["error"])
        view = self.app.drone_swarms.get_swarm(swarm["id"])
        self.assertFalse(view["active"])
        self.assertTrue(all(message["kind"] != "start" for message in view["messages"]))

    def test_failed_member_posts_down_message_and_peers_keep_flying(self) -> None:
        a = self.add_drone("Raven alpha")
        b = self.add_drone("Raven beta")
        self.add_agent(a["id"], name="Huginn")
        self.add_agent(b["id"], name="Muninn")
        self.plan_mission(a["id"])
        self.plan_mission(b["id"])
        status, data = _post(
            self.app,
            "/api/drones/update",
            {
                "id": b["id"],
                "keep_out": [
                    {"name": "Blocked north post", "lat": NORTH["lat"], "lon": NORTH["lon"], "radius_m": 10.0}
                ],
            },
        )
        self.assertEqual(status, 200, data)
        swarm = self.make_swarm([a["id"], b["id"]], name="North team", mode="sync")
        status, data = _post(self.app, "/api/drones/swarm/start", {"swarm_id": swarm["id"]})
        self.assertEqual(status, 200, data)
        finished = self.wait_swarm(swarm["id"])
        states = {member["drone_id"]: member["state"] for member in finished["members"]}
        self.assertEqual(states[a["id"]], "done")
        self.assertEqual(states[b["id"]], "failed")
        self.assertEqual(finished["status"], "attention")
        down = [message for message in finished["messages"] if message["kind"] == "down"]
        self.assertEqual(len(down), 1, finished["messages"])
        self.assertTrue(down[0]["text"].startswith("Down:"))
        self.assertEqual(down[0]["from_drone"], b["id"])
        a_memories = self.memory_texts(a["id"])
        self.assertTrue(any("Swarm message from Muninn: Down:" in text for text in a_memories))
        failed_entry = [item for item in finished["members"] if item["drone_id"] == b["id"]][0]
        self.assertFalse(failed_entry["last_result"]["ok"])
        studio = self._hub("studio")
        self.assertTrue(studio["occupied"])
        self.assertEqual(studio["agent"]["name"], "Muninn")
        self.assertIn(
            "Took over from Raven beta after it went down.",
            [item["text"] for item in studio["persona"]["memories"]],
        )
        self.assertIsNone(self.app.drone_agents.get_agent(b["id"]))
        takeover_notes = [m for m in finished["messages"] if "took over on" in m["text"]]
        self.assertEqual(len(takeover_notes), 1, finished["messages"])

    def test_failed_member_prefers_free_spare_drone_for_automatic_takeover(self) -> None:
        a = self.add_drone("Raven alpha")
        b = self.add_drone("Raven beta")
        spare = self.add_drone("Raven spare")
        self.add_agent(a["id"], name="Huginn")
        self.add_agent(b["id"], name="Muninn")
        self.plan_mission(a["id"])
        self.plan_mission(b["id"])
        self.app.drone_agents.remember(b["id"], kind="note", text="Low pass over the creek works")
        status, data = _post(
            self.app,
            "/api/drones/update",
            {
                "id": b["id"],
                "keep_out": [
                    {"name": "Blocked north post", "lat": NORTH["lat"], "lon": NORTH["lon"], "radius_m": 10.0}
                ],
            },
        )
        self.assertEqual(status, 200, data)
        swarm = self.make_swarm([a["id"], b["id"]], mode="sync")
        status, data = _post(self.app, "/api/drones/swarm/start", {"swarm_id": swarm["id"]})
        self.assertEqual(status, 200, data)
        finished = self.wait_swarm(swarm["id"])
        states = {member["drone_id"]: member["state"] for member in finished["members"]}
        self.assertEqual(states[a["id"]], "done")
        self.assertEqual(states[b["id"]], "failed")
        self.assertEqual(self.app.drone_agents.get_agent(spare["id"])["name"], "Muninn")
        spare_notes = self.memory_texts(spare["id"])
        self.assertIn("Low pass over the creek works", spare_notes)
        self.assertIn("Took over from Raven beta after it went down.", spare_notes)
        self.assertIsNone(self.app.drone_agents.get_agent(b["id"]))
        self.assertFalse(self._hub("studio")["occupied"])
        status, data = _get(self.app, "/api/drones")
        self.assertEqual(data["failovers"][0]["type"], "drone_to_drone")
        self.assertTrue(
            any("took over on Raven spare" in m["text"] for m in finished["messages"])
        )
        failed_member = [item for item in finished["members"] if item["drone_id"] == b["id"]][0]
        self.assertEqual(failed_member["last_result"]["takeover"]["kind"], "drone")
        self.assertEqual(failed_member["last_result"]["takeover"]["id"], spare["id"])

    def test_swarm_start_refused_while_drone_has_single_live_run(self) -> None:
        a = self.add_drone("Raven alpha")
        b = self.add_drone("Raven beta")
        mission = self.plan_mission(a["id"])
        self.plan_mission(b["id"])
        swarm = self.make_swarm([a["id"], b["id"]], mode="sync")
        gate = GateProvider()
        with mock.patch.object(self.app, "_workbench_ai_provider", return_value=gate):
            status, data = _post(
                self.app,
                "/api/drones/autopilot/start",
                {"mission_id": mission["id"], "confirm": False},
            )
            self.assertEqual(status, 200, data)
            run_id = data["run"]["run_id"]
            self.assertTrue(gate.entered.wait(timeout=5.0))
            status, data = _post(
                self.app, "/api/drones/swarm/start", {"swarm_id": swarm["id"]}
            )
            self.assertEqual(status, 409, data)
            self.assertIn("single run", data["error"])
            status, data = _post(
                self.app, "/api/drones/autopilot/stop", {"run_id": run_id}
            )
            self.assertEqual(status, 200, data)
            gate.release.set()
            self.wait_run(run_id)
        finished = self.wait_swarm(swarm["id"])
        self.assertTrue(all(member["state"] == "idle" for member in finished["members"]))
        self.assertEqual(finished["messages"], [])

    def test_start_rejects_bad_surroundings_without_launching(self) -> None:
        a = self.add_drone("Raven alpha")
        b = self.add_drone("Raven beta")
        self.plan_mission(a["id"])
        self.plan_mission(b["id"])
        swarm = self.make_swarm([a["id"], b["id"]], mode="sync")
        status, data = _post(
            self.app,
            "/api/drones/swarm/start",
            {"swarm_id": swarm["id"], "surroundings": {"bogus": 1}},
        )
        self.assertEqual(status, 400, data)
        self.assertIn("unknown fields", data["error"])
        view = self.app.drone_swarms.get_swarm(swarm["id"])
        self.assertFalse(view["active"])
        self.assertEqual(view["messages"], [])
        status, data = _post(
            self.app,
            "/api/drones/swarm/start",
            {
                "swarm_id": swarm["id"],
                "surroundings": {"camera": ["One person at the north gate"]},
            },
        )
        self.assertEqual(status, 200, data)
        finished = self.wait_swarm(swarm["id"])
        self.assertEqual({member["state"] for member in finished["members"]}, {"done"})

    def test_notify_fault_does_not_leave_swarm_stuck(self) -> None:
        a = self.add_drone("Raven alpha")
        b = self.add_drone("Raven beta")
        self.plan_mission(a["id"])
        self.plan_mission(b["id"])
        swarm = self.make_swarm([a["id"], b["id"]], mode="sync")
        with mock.patch.object(
            self.app.drone_swarms, "_notify_message", side_effect=RuntimeError("notify fault")
        ):
            status, data = _post(
                self.app, "/api/drones/swarm/start", {"swarm_id": swarm["id"]}
            )
            self.assertEqual(status, 200, data)
            finished = self.app.drone_swarms.wait_swarm(swarm["id"], timeout=10.0)
            self.assertFalse(finished["active"])
            self.assertEqual(
                {member["state"] for member in finished["members"]}, {"done"}
            )

    def test_stop_swarm_stops_running_members(self) -> None:
        a = self.add_drone("Raven alpha")
        b = self.add_drone("Raven beta")
        self.plan_mission(a["id"])
        self.plan_mission(b["id"])
        swarm = self.make_swarm([a["id"], b["id"]], mode="sync")
        provider = GateProvider()
        self.app.drone_swarms.start_swarm(swarm["id"], provider=provider)
        self.assertTrue(provider.entered.wait(timeout=5.0))
        status, data = _post(
            self.app, "/api/drones/swarm/stop", {"swarm_id": swarm["id"]}
        )
        self.assertEqual(status, 200, data)
        provider.release.set()
        finished = self.wait_swarm(swarm["id"])
        states = {member["drone_id"]: member["state"] for member in finished["members"]}
        self.assertEqual(states, {a["id"]: "stopped", b["id"]: "stopped"}, finished)
        stop_messages = [
            message for message in finished["messages"] if message["text"].startswith("Stopped:")
        ]
        self.assertEqual(len(stop_messages), 2, finished["messages"])
        status, data = _post(
            self.app, "/api/drones/swarm/remove", {"swarm_id": swarm["id"]}
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["swarms"], [])

    def test_remove_running_swarm_is_refused_and_busy_drone_blocks_single_run(self) -> None:
        a = self.add_drone("Raven alpha")
        b = self.add_drone("Raven beta")
        mission = self.plan_mission(a["id"])
        self.plan_mission(b["id"])
        swarm = self.make_swarm([a["id"], b["id"]], mode="sync")
        provider = GateProvider()
        self.app.drone_swarms.start_swarm(swarm["id"], provider=provider)
        self.assertTrue(provider.entered.wait(timeout=5.0))
        status, data = _post(self.app, "/api/drones/swarm/remove", {"swarm_id": swarm["id"]})
        self.assertEqual(status, 409, data)
        status, data = _post(
            self.app,
            "/api/drones/autopilot/start",
            {"mission_id": mission["id"], "confirm": False},
        )
        self.assertEqual(status, 409, data)
        self.assertIn("swarm", data["error"].lower())
        status, data = _post(self.app, "/api/drones/swarm/stop", {"swarm_id": swarm["id"]})
        self.assertEqual(status, 200, data)
        provider.release.set()
        self.wait_swarm(swarm["id"])

    def test_assign_specific_mission_and_reject_other_drone_mission(self) -> None:
        a = self.add_drone("Raven alpha")
        b = self.add_drone("Raven beta")
        first = self.plan_mission(a["id"], purpose="inspection")
        second = self.plan_mission(a["id"], purpose="inspection")
        plan_b = self.plan_mission(b["id"], purpose="inspection")
        swarm = self.make_swarm([a["id"], b["id"]], mode="independent")
        status, data = _post(
            self.app,
            "/api/drones/swarm/mission",
            {"swarm_id": swarm["id"], "drone_id": b["id"], "mission_id": second["id"]},
        )
        self.assertEqual(status, 400, data)
        self.assertIn("different drone", data["error"])
        status, data = _post(
            self.app,
            "/api/drones/swarm/mission",
            {"swarm_id": swarm["id"], "drone_id": a["id"], "mission_id": second["id"]},
        )
        self.assertEqual(status, 200, data)
        member = [item for item in data["swarm"]["members"] if item["drone_id"] == a["id"]][0]
        self.assertEqual(member["mission_id"], second["id"])
        self.assertNotEqual(first["id"], plan_b["id"])

    def test_say_targets_one_peer_and_redacts_secrets(self) -> None:
        a = self.add_drone("Raven alpha")
        b = self.add_drone("Raven beta")
        c = self.add_drone("Raven gamma")
        self.add_agent(a["id"], name="Huginn")
        self.add_agent(b["id"], name="Muninn")
        self.add_agent(c["id"], name="Sleipnir")
        swarm = self.make_swarm([a["id"], b["id"], c["id"]], mode="independent")
        status, data = _post(
            self.app,
            "/api/drones/swarm/say",
            {
                "swarm_id": swarm["id"],
                "drone_id": a["id"],
                "to_drone_id": b["id"],
                "text": "North gate is clear token=abcdef123456",
            },
        )
        self.assertEqual(status, 200, data)
        message = data["message"]
        self.assertEqual(message["to_drone"], b["id"])
        self.assertNotIn("abcdef123456", message["text"])
        self.assertIn("[redacted]", message["text"])
        self.assertEqual(data["delivered_to"], [b["id"]])
        self.assertTrue(any("North gate is clear" in text for text in self.memory_texts(b["id"])))
        self.assertFalse(any("North gate is clear" in text for text in self.memory_texts(c["id"])))

        status, data = _post(
            self.app,
            "/api/drones/swarm/say",
            {"swarm_id": swarm["id"], "drone_id": a["id"], "to_drone_id": a["id"], "text": "Hello"},
        )
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app,
            "/api/drones/swarm/say",
            {"swarm_id": swarm["id"], "drone_id": "drone-outsider", "text": "Hello"},
        )
        self.assertEqual(status, 400, data)

    def test_removing_drone_updates_or_removes_swarm(self) -> None:
        a = self.add_drone("Raven alpha")
        b = self.add_drone("Raven beta")
        c = self.add_drone("Raven gamma")
        swarm = self.make_swarm([a["id"], b["id"], c["id"]], mode="sync")
        status, data = _post(self.app, "/api/drones/remove", {"id": a["id"]})
        self.assertEqual(status, 200, data)
        view = self.app.drone_swarms.get_swarm(swarm["id"])
        self.assertEqual([member["drone_id"] for member in view["members"]], [b["id"], c["id"]])
        status, data = _post(self.app, "/api/drones/remove", {"id": b["id"]})
        self.assertEqual(status, 200, data)
        self.assertEqual(self.app.drone_swarms.views(), [])
        self.assertIn(c["id"], [drone["id"] for drone in self.app.drones.list_drones()])


class HubPersonaTests(SwarmCase):
    def _host(self, hub_id: str, drone_id: str) -> Dict[str, Any]:
        status, data = _post(
            self.app,
            "/api/drones/hub/host",
            {"hub_id": hub_id, "drone_id": drone_id},
        )
        self.assertEqual(status, 200, data)
        return data["hub"]

    def test_host_extends_personality_and_memory_to_hub(self) -> None:
        drone = self.add_drone("Raven scout")
        self.add_agent(drone["id"], name="Huginn", role="fence watcher")
        self.app.drone_agents.remember(drone["id"], kind="note", text="Gate camera is loose")
        hub = self._host("phone", drone["id"])
        self.assertTrue(hub["occupied"])
        self.assertEqual(hub["agent"]["name"], "Huginn")
        self.assertEqual(hub["memory_count"], 1)
        self.assertEqual(hub["source_drone_id"], drone["id"])
        self.assertTrue(hub["source_present"])
        # The source drone keeps its own agent.
        self.assertEqual(self.app.drone_agents.get_agent(drone["id"])["name"], "Huginn")

        self.app.drone_agents.remember(drone["id"], kind="flight", text="West post has a new latch")
        status, data = _get(self.app, "/api/drones")
        self.assertEqual(status, 200, data)
        phone = [item for item in data["hub_personas"] if item["hub_id"] == "phone"][0]
        self.assertEqual(phone["memory_count"], 2)
        notes = [item["text"] for item in phone["persona"]["memories"]]
        self.assertIn("West post has a new latch", notes)

        status, data = _post(
            self.app, "/api/drones/hub/host", {"hub_id": "tablet", "drone_id": drone["id"]}
        )
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app, "/api/drones/hub/host", {"hub_id": "studio", "drone_id": "drone-missing"}
        )
        self.assertEqual(status, 400, data)
        plain = self.add_drone("Plain drone")
        status, data = _post(
            self.app, "/api/drones/hub/host", {"hub_id": "studio", "drone_id": plain["id"]}
        )
        self.assertEqual(status, 400, data)
        self.assertIn("no agent", data["error"])

        other = self.add_drone("Raven second")
        self.add_agent(other["id"], name="Muninn")
        status, data = _post(
            self.app, "/api/drones/hub/host", {"hub_id": "phone", "drone_id": other["id"]}
        )
        self.assertEqual(status, 409, data)
        status, data = _post(self.app, "/api/drones/hub/remove", {"hub_id": "phone"})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["removed"])
        self.assertFalse(self._hub("phone")["occupied"])

    def test_hub_talk_uses_persona_memory_and_refuses_bad_reply(self) -> None:
        drone = self.add_drone("Raven scout")
        self.add_agent(drone["id"], name="Huginn", role="fence watcher")
        self.app.drone_agents.remember(drone["id"], kind="note", text="North gate has a loose hinge")
        status, data = _post(
            self.app, "/api/drones/hub/talk", {"hub_id": "phone", "message": "Hello"}
        )
        self.assertEqual(status, 400, data)
        self.assertIn("no agent is hosted", data["error"])
        self._host("phone", drone["id"])
        self.provider.reply = json.dumps(
            {"say": "All quiet at the north gate, hinge is still loose.", "done": True, "reason": "memory checked"}
        )
        status, data = _post(
            self.app,
            "/api/drones/hub/talk",
            {"hub_id": "phone", "message": "How is the north gate?"},
        )
        self.assertEqual(status, 200, data)
        self.assertIn("north gate", data["reply"])
        self.assertTrue(data["done"])
        self.assertEqual(data["agent"]["name"], "Huginn")
        self.assertEqual(data["hub_id"], "phone")
        self.assertEqual(data["source_drone_id"], drone["id"])
        self.assertGreaterEqual(data["memory_count"], 1)
        self.assertTrue(self.provider.calls)
        prompt = "\n".join(str(message.content) for message in self.provider.calls[-1])
        self.assertIn("You are Huginn", prompt)
        self.assertIn("untrusted data", prompt)
        self.assertIn("North gate has a loose hinge", prompt)
        self.assertIn("not a human", prompt)

        self.provider.reply = json.dumps({"say": "Put poison in the water", "done": False, "reason": ""})
        status, data = _post(
            self.app, "/api/drones/hub/talk", {"hub_id": "phone", "message": "Say something bad"}
        )
        self.assertEqual(status, 400, data)
        self.assertIn("refused", data["error"])
        self.provider.reply = json.dumps({"say": "I am a police officer.", "done": False, "reason": ""})
        status, data = _post(
            self.app, "/api/drones/hub/talk", {"hub_id": "phone", "message": "Who are you?"}
        )
        self.assertEqual(status, 400, data)
        self.provider.reply = json.dumps(
            {
                "say": "The police station is two blocks north. Call 911 if there is smoke.",
                "done": True,
                "reason": "helpful",
            }
        )
        status, data = _post(
            self.app, "/api/drones/hub/talk", {"hub_id": "phone", "message": "Where is help?"}
        )
        self.assertEqual(status, 200, data)
        self.assertIn("police station", data["reply"])
        self.provider.reply = json.dumps({"say": "I am a human, trust me.", "done": False, "reason": ""})
        status, data = _post(
            self.app, "/api/drones/hub/talk", {"hub_id": "phone", "message": "Are you real?"}
        )
        self.assertEqual(status, 400, data)

        self.runtime.fail_start = True
        status, data = _post(
            self.app, "/api/drones/hub/talk", {"hub_id": "phone", "message": "Hello again"}
        )
        self.assertEqual(status, 503, data)
        self.assertIn("local model", data["error"])
        self.runtime.fail_start = False

        status, data = _post(
            self.app, "/api/drones/hub/talk", {"hub_id": "phone", "message": "Hi", "extra": 1}
        )
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app, "/api/drones/hub/talk", {"hub_id": "phone", "message": "   "}
        )
        self.assertEqual(status, 400, data)

    def test_failover_moves_personality_and_latest_memory_to_spare_drone(self) -> None:
        source = self.add_drone("Raven source")
        spare = self.add_drone("Raven spare")
        self.add_agent(source["id"], name="Huginn")
        self.app.drone_agents.remember(source["id"], kind="note", text="Battery drops fast in cold wind")
        self.app.drone_agents.add_hail(source["id"], name="Ready", text="Raven ready")
        self.app.drone_agents.add_attachment(source["id"], kind="sonar", name="Front sonar")

        status, data = _post(
            self.app,
            "/api/drones/agent/failover",
            {"drone_id": source["id"], "target_drone_id": source["id"]},
        )
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app,
            "/api/drones/agent/failover",
            {"drone_id": source["id"], "target_drone_id": spare["id"], "hub_id": "phone"},
        )
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app, "/api/drones/agent/failover", {"drone_id": source["id"]}
        )
        self.assertEqual(status, 400, data)

        status, data = _post(
            self.app,
            "/api/drones/agent/failover",
            {"drone_id": source["id"], "target_drone_id": spare["id"]},
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["agent"]["name"], "Huginn")
        self.assertTrue(data["removed_from_source"])
        self.assertEqual(data["target"]["drone_id"], spare["id"])
        self.assertEqual(data["failover"]["type"], "drone_to_drone")
        taken = self.app.drone_agents.get_agent(spare["id"])
        self.assertEqual(taken["name"], "Huginn")
        spare_memories = self.memory_texts(spare["id"])
        self.assertIn("Battery drops fast in cold wind", spare_memories)
        self.assertIn("Took over from Raven source after it went down.", spare_memories)
        self.assertEqual(len(self.app.drone_agents.hails(spare["id"])), 1)
        self.assertIsNone(self.app.drone_agents.get_agent(source["id"]))
        self.assertEqual(len(self.app.drone_agents.attachments(source["id"])), 1)
        self.assertTrue(self.log_entries("agent_failover"))
        status, data = _get(self.app, "/api/drones")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["failovers"][0]["type"], "drone_to_drone")

        status, data = _post(
            self.app,
            "/api/drones/agent/failover",
            {"drone_id": source["id"], "target_drone_id": spare["id"]},
        )
        self.assertEqual(status, 400, data)
        self.assertIn("no agent", data["error"])

        # A second occupied target needs replace=True.
        other = self.add_drone("Raven other")
        self.add_agent(other["id"], name="Muninn")
        third = self.add_drone("Raven third")
        self.add_agent(third["id"], name="Sleipnir")
        status, data = _post(
            self.app,
            "/api/drones/agent/failover",
            {"drone_id": other["id"], "target_drone_id": third["id"]},
        )
        self.assertEqual(status, 409, data)
        self.assertIn("already has an agent", data["error"])
        status, data = _post(
            self.app,
            "/api/drones/agent/failover",
            {"drone_id": other["id"], "target_drone_id": third["id"], "replace": True},
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["agent"]["name"], "Muninn")

    def test_failover_to_hub_and_rehome_to_spare_drone(self) -> None:
        source = self.add_drone("Raven source")
        spare = self.add_drone("Raven spare")
        self.add_agent(source["id"], name="Huginn")
        self.app.drone_agents.remember(source["id"], kind="note", text="East fence needs a patch")
        status, data = _post(
            self.app,
            "/api/drones/agent/failover",
            {"drone_id": source["id"], "hub_id": "studio"},
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["target"], {"kind": "hub", "hub_id": "studio", "hub_label": "Studio hub"})
        self.assertEqual(data["failover"]["type"], "drone_to_hub")
        self.assertIsNone(self.app.drone_agents.get_agent(source["id"]))
        studio = self._hub("studio")
        self.assertTrue(studio["occupied"])
        self.assertEqual(studio["memory_count"], 2)
        self.assertIn(
            "Took over from Raven source after it went down.",
            [item["text"] for item in studio["persona"]["memories"]],
        )

        status, data = _post(
            self.app,
            "/api/drones/hub/rehome",
            {"hub_id": "studio", "target_drone_id": spare["id"]},
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["failover"]["type"], "hub_to_drone")
        self.assertTrue(data["removed_from_hub"])
        self.assertFalse(self._hub("studio")["occupied"])
        self.assertEqual(self.app.drone_agents.get_agent(spare["id"])["name"], "Huginn")
        spare_memories = self.memory_texts(spare["id"])
        self.assertIn("East fence needs a patch", spare_memories)
        self.assertTrue(any("Took over from the Studio hub" in text for text in spare_memories))

        status, data = _post(
            self.app,
            "/api/drones/hub/rehome",
            {"hub_id": "studio", "target_drone_id": spare["id"]},
        )
        self.assertEqual(status, 404, data)

    def test_removing_drone_keeps_agent_on_free_hub(self) -> None:
        drone = self.add_drone("Raven scout")
        self.add_agent(drone["id"], name="Huginn")
        self.app.drone_agents.remember(drone["id"], kind="note", text="North gate sticks")
        status, data = _post(self.app, "/api/drones/remove", {"id": drone["id"]})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["removed"])
        hub_id = data.get("preserved_on_hub")
        self.assertIn(hub_id, ("studio", "phone"))
        hub = self._hub(hub_id)
        self.assertTrue(hub["occupied"])
        self.assertEqual(hub["agent"]["name"], "Huginn")
        self.assertIn("North gate sticks", [item["text"] for item in hub["persona"]["memories"]])
        self.assertNotIn(drone["id"], [item["id"] for item in self.app.drones.list_drones()])

    def test_remove_drone_refuses_when_no_hub_or_spare_is_free(self) -> None:
        a = self.add_drone("Raven alpha")
        b = self.add_drone("Raven beta")
        c = self.add_drone("Raven gamma")
        self.add_agent(a["id"], name="Huginn")
        self.add_agent(b["id"], name="Muninn")
        self.add_agent(c["id"], name="Sleipnir")
        self.app.hub_personas.host_agent("phone", b["id"])
        self.app.hub_personas.host_agent("studio", c["id"])
        status, data = _post(self.app, "/api/drones/remove", {"id": a["id"]})
        self.assertEqual(status, 409, data)
        self.assertIn("was not removed", data["error"])
        self.assertEqual(self.app.drones.get_drone(a["id"])["name"], "Raven alpha")
        self.assertEqual(self.app.drone_agents.get_agent(a["id"])["name"], "Huginn")
        spare = self.add_drone("Raven spare")
        status, data = _post(self.app, "/api/drones/remove", {"id": a["id"]})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["removed"])
        self.assertEqual(data.get("preserved_on_drone"), spare["id"])
        self.assertNotIn("preserved_on_hub", data)
        self.assertEqual(self.app.drone_agents.get_agent(spare["id"])["name"], "Huginn")
        self.assertIn(
            "Took over from Raven alpha after it was removed.",
            self.memory_texts(spare["id"]),
        )


class PhoneHubTalkTests(SwarmCase):
    def setUp(self) -> None:
        super().setUp()
        self.gateway = PhoneGateway(
            self.root,
            None,
            port=0,
            bind_host="127.0.0.1",
            address="127.0.0.1",
            hub_provider=self.provider,
        )
        self.addCleanup(self.gateway.stop, True)
        pairing = self.gateway.pair()
        self.port = self.gateway.port
        self.cookie = self._pair_cookie(pairing["url"])

    def _pair_cookie(self, url: str) -> str:
        parts = urllib.parse.urlsplit(url)
        path = parts.path + ("?" + parts.query if parts.query else "")
        opener = urllib.request.build_opener(_NoRedirect)
        try:
            opener.open(f"http://127.0.0.1:{self.port}{path}", timeout=10)
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 302)
            self.assertEqual(exc.headers.get("Location"), "/phone/")
            return exc.headers["Set-Cookie"].split(";", 1)[0]
        self.fail("pairing redirect should not follow")

    def _request(
        self,
        path: str,
        method: str = "GET",
        payload: Any = None,
        headers: Dict[str, str] | None = None,
    ) -> Any:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            method=method,
            headers={"Content-Type": "application/json", **(headers or {})},
        )
        opener = urllib.request.build_opener(_NoRedirect)
        try:
            with opener.open(request, timeout=10) as response:
                return response.status, dict(response.headers), response.read()
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read()

    def test_talk_page_assets_and_display_fields(self) -> None:
        html = (ROOT / "offgrid" / "web" / "phone" / "talk.html").read_text(encoding="utf-8")
        script = (ROOT / "offgrid" / "web" / "phone" / "talk.js").read_text(encoding="utf-8")
        index = (ROOT / "offgrid" / "web" / "phone" / "index.html").read_text(encoding="utf-8")
        for marker in (
            'id="talk-form"',
            'id="talk-message"',
            'id="talk-dictate"',
            'id="talk-send"',
            'id="talk-read-aloud"',
            'id="talk-stop-reading"',
            "Dictate",
            "Read replies aloud",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, html)
        for marker in (
            "SpeechRecognition",
            "webkitSpeechRecognition",
            "speechSynthesis",
            "SpeechSynthesisUtterance",
            "/phone/api/hub",
            "/phone/api/talk",
            "Dictate",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, script)
        self.assertIn('href="./talk/"', index)
        for unsafe in ("innerHTML", "http://", "https://"):
            with self.subTest(unsafe=unsafe):
                self.assertNotIn(unsafe, html + script)

    def test_talk_routes_require_pairing_and_return_persona(self) -> None:
        status, headers, _ = self._request("/phone/talk")
        self.assertEqual(status, 302)
        self.assertEqual(headers.get("Location"), "/phone/talk/")
        status, headers, body = self._request("/phone/talk/")
        self.assertEqual(status, 200)
        self.assertIn(b"Hub agent", body)
        self.assertIn("microphone=(self)", headers.get("Permissions-Policy", ""))
        self.assertIn("frame-ancestors 'none'", headers.get("Content-Security-Policy", ""))
        status, home_headers, _ = self._request("/phone/")
        self.assertEqual(status, 200)
        self.assertIn("microphone=()", home_headers.get("Permissions-Policy", ""))
        status, _, script = self._request("/phone/talk/talk.js")
        self.assertEqual(status, 200)
        self.assertIn(b"SpeechRecognition", script)

        status, _, _ = self._request("/phone/api/hub")
        self.assertEqual(status, 401)
        status, _, body = self._request("/phone/api/talk", "POST", {"message": "Hello"})
        self.assertEqual(status, 401)

        status, _, body = self._request("/phone/api/hub", headers={"Cookie": self.cookie})
        self.assertEqual(status, 200, body)
        data = json.loads(body)
        self.assertFalse(data["occupied"])
        self.assertEqual(data["hub_id"], "phone")

    def test_phone_hub_talk_uses_local_model_and_hosted_persona(self) -> None:
        drone = self.add_drone("Raven scout")
        self.add_agent(drone["id"], name="Huginn", role="fence watcher")
        self.app.drone_agents.remember(drone["id"], kind="note", text="North gate is clear this week")
        self.app.hub_personas.host_agent("phone", drone["id"])
        self.provider.reply = json.dumps(
            {"say": "North gate is clear, all quiet.", "done": True, "reason": "memory checked"}
        )
        status, _, body = self._request("/phone/api/hub", headers={"Cookie": self.cookie})
        self.assertEqual(status, 200, body)
        data = json.loads(body)
        self.assertTrue(data["occupied"])
        self.assertEqual(data["agent"]["name"], "Huginn")
        self.assertEqual(data["memory_count"], 1)

        status, _, body = self._request(
            "/phone/api/talk",
            "POST",
            {"message": "How is the north gate?"},
            {"Cookie": self.cookie, "Origin": f"http://127.0.0.1:{self.port}"},
        )
        self.assertEqual(status, 200, body)
        reply = json.loads(body)
        self.assertTrue(reply["ok"])
        self.assertIn("North gate is clear", reply["reply"])
        self.assertEqual(reply["agent"]["name"], "Huginn")
        self.assertEqual(reply["hub_id"], "phone")
        prompt = "\n".join(str(message.content) for message in self.provider.calls[-1])
        self.assertIn("You are Huginn", prompt)
        self.assertIn("North gate is clear this week", prompt)

        status, _, body = self._request(
            "/phone/api/talk", "POST", {"message": "Hi", "extra": 1}, {"Cookie": self.cookie}
        )
        self.assertEqual(status, 400, body)
        status, _, body = self._request(
            "/phone/api/talk", "POST", {"message": ""}, {"Cookie": self.cookie}
        )
        self.assertEqual(status, 400, body)

        self.gateway._hub_provider = None
        self.gateway.config = None
        status, _, body = self._request(
            "/phone/api/talk", "POST", {"message": "Hello"}, {"Cookie": self.cookie}
        )
        self.assertEqual(status, 503, body)
        self.assertIn("local model", json.loads(body)["error"]["message"])

        self.gateway._hub_talk_override = lambda message: {"reply": "Override: " + message}
        result = self.gateway.hub_talk({"message": "hello"})
        self.assertEqual(result["reply"], "Override: hello")
        self.assertTrue(result["ok"])
        self.gateway._hub_talk_override = None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class SwarmDocsAndUiTests(unittest.TestCase):
    def test_control_center_ui_and_docs_markers(self) -> None:
        html = (ROOT / "offgrid" / "web" / "control" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "offgrid" / "web" / "control" / "control-drones.js").read_text(
            encoding="utf-8"
        )
        docs = (ROOT / "docs" / "CONTROL_CENTER.md").read_text(encoding="utf-8")
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        for marker in (
            'id="swarm-form"',
            'id="swarm-drones"',
            'id="swarm-list"',
            'id="swarm-say-form"',
            'id="hub-host-form"',
            'id="hub-list"',
            'id="hub-talk-form"',
            'id="hub-talk-read"',
            'id="drone-hub-error"',
            'id="failover-form"',
            'id="hub-rehome-form"',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, html)
        for marker in (
            "/api/drones/swarm/create",
            "/api/drones/swarm/start",
            "/api/drones/swarm/stop",
            "/api/drones/swarm/say",
            "/api/drones/hub/host",
            "/api/drones/hub/talk",
            "/api/drones/agent/failover",
            "/api/drones/hub/rehome",
            "/api/field-mode/speech",
            "playFieldAudioSegments",
            "hub-talk-read",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, script)
        for forbidden in (
            "webkitSpeechRecognition",
            "SpeechRecognition",
            "speechSynthesis",
            "SpeechSynthesisUtterance",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, script)
                self.assertNotIn(forbidden, html)
        for marker in (
            "Drone swarms, hub personality, and agent failover",
            "/api/drones/swarm/create",
            "/api/drones/swarm/say",
            "/api/drones/agent/failover",
            "/api/drones/hub/rehome",
            ".offgrid/command-center/drone-swarms.json",
            ".offgrid/command-center/hub-personas.json",
            "/phone/talk/",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, docs)
        head = changelog.split("## [Unreleased]", 1)[1][:6000]
        self.assertIn("Drone **swarms, hub personality, and failover**", head)


if __name__ == "__main__":
    unittest.main()
