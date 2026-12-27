"""Tests for drone agents, senses, surroundings, suggestions, and build guides."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict

from offgrid.drone_agent import (
    AGENT_STYLES,
    ATTACHMENT_GUIDES,
    ATTACHMENT_KINDS,
    MAX_ATTACHMENTS,
    DroneAgentError,
    DroneAgents,
    MIN_OBSTACLE_CLEARANCE_M,
    normalize_surroundings,
    suggest_attachments,
    surroundings_summary,
)
from offgrid.drone_center import DroneCenter
from tests.test_control_followups import FollowupCase, _get, _post

REPO_ROOT = Path(__file__).resolve().parents[1]
CENTER = {"lat": 40.0, "lon": -105.0}
FENCE = {"center": CENTER, "radius_m": 400.0}
NOW = 1_700_000_000.0


class AgentStoreCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-agent-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "workspace"
        self.root.mkdir(parents=True, exist_ok=True)
        self.center = DroneCenter(self.root, clock=lambda: NOW)
        self.agents = DroneAgents(self.root, drones=self.center, clock=lambda: NOW)
        self.drone = self.center.add_drone(
            "Huginn scout", kind="simulator", geofence=FENCE
        )
        self.drone_id = self.drone["id"]

    @property
    def state_file(self) -> Path:
        return self.root / ".offgrid" / "command-center" / "drone-agents.json"

    def drone_record(self) -> Dict[str, Any]:
        return self.center.get_drone(self.drone_id)


class AgentProfileTests(AgentStoreCase):
    def test_agent_profile_is_cleaned_saved_loaded_and_persisted(self) -> None:
        agent = self.agents.save_agent(
            self.drone_id,
            name="  Huginn  ",
            role=" Fence   watch companion ",
            style="CURIOUS",
            traits=["calm", "Calm", " observant ", ""],
        )
        self.assertEqual(agent["name"], "Huginn")
        self.assertEqual(agent["role"], "Fence watch companion")
        self.assertEqual(agent["style"], "curious")
        self.assertEqual(agent["traits"], ["calm", "observant"])
        self.assertEqual(agent["created_at"], NOW)
        self.assertEqual(agent["updated_at"], NOW)
        self.assertEqual(self.agents.get_agent(self.drone_id), agent)

        fresh = DroneAgents(self.root, drones=self.center, clock=lambda: NOW + 60)
        self.assertEqual(fresh.get_agent(self.drone_id)["name"], "Huginn")
        self.assertTrue(self.state_file.is_file())
        raw = self.state_file.read_text(encoding="utf-8")
        self.assertNotIn("http", raw)

        updated = fresh.save_agent(
            self.drone_id, name="Huginn", role="Gate watch", style="warm", traits="brief, steady"
        )
        self.assertEqual(updated["created_at"], NOW)
        self.assertEqual(updated["updated_at"], NOW + 60)
        self.assertEqual(updated["style"], "warm")
        self.assertEqual(updated["traits"], ["brief", "steady"])
        self.assertEqual(self.agents.get_agent(self.drone_id)["role"], "Gate watch")

    def test_agent_text_is_redacted(self) -> None:
        agent = self.agents.save_agent(
            self.drone_id,
            name="Muninn",
            role="Keeps the gate code password=secretvalue123 safe",
        )
        self.assertIn("[redacted]", agent["role"])
        self.assertNotIn("secretvalue123", agent["role"])
        self.assertNotIn("secretvalue123", self.state_file.read_text(encoding="utf-8"))

    def test_agent_validation_refuses_bad_harmful_and_impersonating_profiles(self) -> None:
        for bad in (
            {"name": ""},
            {"name": "   "},
            {"name": None},
            {"name": 42},
            {"name": "Hug\ninn"},
            {"name": "x" * 41},
            {"name": "Huginn", "style": "angry"},
            {"name": "Huginn", "style": 3},
            {"name": "Huginn", "traits": {"calm": True}},
            {"name": "Huginn", "traits": ["trait"] * 7},
            {"name": "Huginn", "traits": ["x" * 31]},
            {"name": "Huginn", "role": 7},
            {"name": "Attack bot"},
            {"name": "Huginn", "role": "Build a bomb"},
            {"name": "Huginn", "traits": ["attack", "calm"]},
            {"name": "Police Helper"},
            {"name": "Huginn", "role": "Volunteer fire department scout"},
            {"name": "Sheriff Raven"},
            {"name": "Huginn", "role": "Works with ambulance crews"},
            {"name": "Dr. Raven"},
            {"name": "Huginn", "role": "Ship doctor"},
            {"name": "Huginn", "role": "Nurse and first responder"},
            {"name": "Firefighter helper"},
            {"name": "Huginn", "role": "Works with the FBI"},
            {"name": "Huginn", "traits": ["paramedic"]},
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(DroneAgentError):
                    self.agents.save_agent(self.drone_id, **bad)
        self.assertIsNone(self.agents.get_agent(self.drone_id))
        with self.assertRaises(DroneAgentError):
            self.agents.save_agent("drone-missing", name="Huginn")

    def test_remove_agent_clears_memories_but_keeps_senses(self) -> None:
        self.agents.save_agent(self.drone_id, name="Muninn")
        self.agents.remember(self.drone_id, text="Saw a fox.")
        sense = self.agents.add_attachment(self.drone_id, kind="camera", name="Nose camera")
        self.assertTrue(self.agents.remove_agent(self.drone_id))
        self.assertIsNone(self.agents.get_agent(self.drone_id))
        self.assertEqual(self.agents.memories(self.drone_id), [])
        self.assertEqual(
            [item["id"] for item in self.agents.attachments(self.drone_id)], [sense["id"]]
        )
        self.assertFalse(self.agents.remove_agent(self.drone_id))
        self.assertTrue(self.agents.remove_for_drone(self.drone_id))
        self.assertEqual(self.agents.attachments(self.drone_id), [])
        self.assertEqual(
            self.agents.views([self.drone_record()])[self.drone_id]["attachments"], []
        )


class AgentMemoryTests(AgentStoreCase):
    def test_memories_need_an_agent_and_are_cleaned_redacted_and_bounded(self) -> None:
        with self.assertRaises(DroneAgentError):
            self.agents.remember(self.drone_id, text="No agent yet.")
        self.assertEqual(self.agents.note_flight(self.drone_id, goal="g", outcome="o"), 0)
        self.assertEqual(self.agents.memories(self.drone_id), [])
        self.agents.save_agent(self.drone_id, name="Muninn")

        self.assertTrue(self.agents.remember(self.drone_id, text="  First   note  "))
        self.assertFalse(self.agents.remember(self.drone_id, text="   "))
        self.assertTrue(
            self.agents.remember(self.drone_id, text="Gate code password=secretvalue123")
        )
        self.assertTrue(self.agents.remember(self.drone_id, text="x" * 400))
        entries = self.agents.memories(self.drone_id)
        self.assertEqual(len(entries), 3)
        self.assertEqual(entries[0]["text"], "First note")
        self.assertEqual(entries[0]["kind"], "note")
        self.assertEqual(entries[0]["at"], NOW)
        self.assertIn("[redacted]", entries[1]["text"])
        self.assertNotIn("secretvalue123", json.dumps(entries))
        self.assertEqual(len(entries[2]["text"]), 260)
        self.assertNotIn("secretvalue123", self.state_file.read_text(encoding="utf-8"))
        with self.assertRaises(DroneAgentError):
            self.agents.remember("drone-missing", text="Hello")

        self.agents.forget_memories(self.drone_id)
        for index in range(1, 26):
            self.agents.remember(self.drone_id, text=f"note-{index}")
        entries = self.agents.memories(self.drone_id)
        self.assertEqual(len(entries), 20)
        self.assertEqual(entries[0]["text"], "note-6")
        self.assertEqual(entries[-1]["text"], "note-25")
        self.assertEqual(
            self.agents.memory_lines(self.drone_id, limit=2), ["note-24", "note-25"]
        )
        small = self.agents.memory_lines(self.drone_id, max_chars=20)
        self.assertLessEqual(sum(len(item) for item in small), 20)
        self.assertLessEqual(len(small), 4)

    def test_note_flight_saves_a_flight_note_and_a_saw_note(self) -> None:
        self.agents.save_agent(self.drone_id, name="Muninn")
        saved = self.agents.note_flight(
            self.drone_id,
            goal="Garden watch",
            outcome="finished the route and returned home",
            findings=["gate open", "dog seen", "third finding"],
            surroundings_summary="Camera: dog at the gate",
        )
        self.assertEqual(saved, 2)
        entries = self.agents.memories(self.drone_id)
        self.assertEqual([item["kind"] for item in entries], ["flight", "seen"])
        self.assertEqual(
            entries[0]["text"],
            "Flight: Garden watch -> finished the route and returned home; found: gate open | dog seen",
        )
        self.assertEqual(entries[1]["text"], "Saw: Camera: dog at the gate")

        saved = self.agents.note_flight(self.drone_id, goal="No senses", outcome="done")
        self.assertEqual(saved, 1)
        self.assertEqual(len(self.agents.memories(self.drone_id)), 3)

        saved = self.agents.note_flight(
            self.drone_id,
            goal="Secret password=secretvalue123",
            outcome="done",
            surroundings_summary="x" * 400,
        )
        self.assertEqual(saved, 2)
        entries = self.agents.memories(self.drone_id)
        self.assertNotIn("secretvalue123", entries[-2]["text"])
        self.assertTrue(entries[-1]["text"].startswith("Saw: "))
        self.assertLessEqual(len(entries[-1]["text"]), 260)
        self.assertEqual(self.agents.forget_memories(self.drone_id), 5)
        self.assertEqual(self.agents.forget_memories(self.drone_id), 0)
        self.assertEqual(self.agents.memories(self.drone_id), [])
        with self.assertRaises(DroneAgentError):
            self.agents.forget_memories("drone-missing")


class AttachmentTests(AgentStoreCase):
    def test_attachments_are_added_listed_and_limited(self) -> None:
        first = self.agents.add_attachment(self.drone_id, kind="camera")
        self.assertEqual(first["kind"], "camera")
        self.assertEqual(first["name"], "Camera sense")
        self.assertTrue(first["id"].startswith("sense-"))
        self.assertEqual(first["created_at"], NOW)

        second = self.agents.add_attachment(
            self.drone_id, kind=" Sonar ", name=" Front sonar ", notes=" Under the nose "
        )
        self.assertEqual(second["kind"], "sonar")
        self.assertEqual(second["name"], "Front sonar")
        self.assertEqual(second["notes"], "Under the nose")

        with self.assertRaises(DroneAgentError):
            self.agents.add_attachment(self.drone_id, kind="sonar", name="front sonar")
        third = self.agents.add_attachment(self.drone_id, kind="sonar", name="Rear sonar")
        self.assertNotEqual(third["id"], second["id"])
        self.assertEqual(len(self.agents.attachments(self.drone_id)), 3)

        for bad in (
            {"kind": "laser"},
            {"kind": ""},
            {"kind": 5},
            {"kind": "custom", "name": "x" * 61},
            {"kind": "custom", "notes": "y" * 201},
            {"kind": "custom", "name": "Attack sensor"},
            {"kind": "custom", "notes": "poison spray"},
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(DroneAgentError):
                    self.agents.add_attachment(self.drone_id, **bad)
        with self.assertRaises(DroneAgentError):
            self.agents.add_attachment("drone-missing", kind="camera")

        for index in range(5):
            self.agents.add_attachment(
                self.drone_id, kind="custom", name=f"Probe {index}"
            )
        self.assertEqual(len(self.agents.attachments(self.drone_id)), MAX_ATTACHMENTS)
        with self.assertRaises(DroneAgentError) as caught:
            self.agents.add_attachment(self.drone_id, kind="custom", name="Probe extra")
        self.assertIn("at most 8 senses", str(caught.exception))

    def test_attachments_are_removed_by_id(self) -> None:
        first = self.agents.add_attachment(self.drone_id, kind="lidar", name="Top lidar")
        second = self.agents.add_attachment(self.drone_id, kind="wifi", name="Passive Wi-Fi")
        self.assertTrue(self.agents.remove_attachment(self.drone_id, first["id"]))
        self.assertEqual(
            [item["id"] for item in self.agents.attachments(self.drone_id)], [second["id"]]
        )
        self.assertFalse(self.agents.remove_attachment(self.drone_id, first["id"]))
        self.assertFalse(self.agents.remove_attachment(self.drone_id, "sense-missing"))
        with self.assertRaises(DroneAgentError):
            self.agents.remove_attachment(self.drone_id, "")
        with self.assertRaises(DroneAgentError):
            self.agents.remove_attachment(self.drone_id, 42)


class SuggestionTests(AgentStoreCase):
    def test_suggestions_cover_missing_senses(self) -> None:
        drone = self.drone_record()
        ids = [item["id"] for item in suggest_attachments(drone, [])]
        self.assertEqual(ids, ["camera", "wifi", "sonar", "lidar", "custom"])
        for item in suggest_attachments(drone, []):
            self.assertTrue(item["name"])
            self.assertTrue(item["reason"])

        camera_only = [{"kind": "camera", "name": "Nose camera"}]
        ids = [item["id"] for item in suggest_attachments(drone, camera_only)]
        self.assertEqual(ids, ["wifi", "sonar", "lidar", "custom"])
        sonar_only = [{"kind": "sonar", "name": "Front sonar"}]
        ids = [item["id"] for item in suggest_attachments(drone, sonar_only)]
        self.assertEqual(ids, ["camera", "wifi", "lidar", "custom"])
        lidar_only = [{"kind": "lidar", "name": "Top lidar"}]
        ids = [item["id"] for item in suggest_attachments(drone, lidar_only)]
        self.assertEqual(ids, ["camera", "wifi", "sonar", "custom"])
        four = camera_only + [{"kind": "wifi"}, {"kind": "sonar"}, {"kind": "lidar"}]
        ids = [item["id"] for item in suggest_attachments(drone, four)]
        self.assertEqual(ids, ["custom"])
        self.assertEqual(suggest_attachments(drone, four + [{"kind": "custom"}]), [])
        ids = [item["id"] for item in suggest_attachments(drone, [{"kind": "custom"}])]
        self.assertEqual(ids, ["camera", "wifi", "sonar", "lidar"])

        with_url = self.center.add_drone(
            "Gate cam", kind="quadcopter", camera_url="http://192.168.1.50/live"
        )
        record = self.center.get_drone(with_url["id"])
        first = suggest_attachments(record, [])[0]
        self.assertEqual(first["id"], "camera")
        self.assertIn("camera URL", first["reason"])
        simpler = self.center.add_drone("Field cam", kind="camera")
        ids = [item["id"] for item in suggest_attachments(self.center.get_drone(simpler["id"]), [])]
        self.assertEqual(ids, ["camera", "sonar", "lidar", "custom"])

    def test_views_merge_agent_memories_senses_and_suggestions(self) -> None:
        self.agents.save_agent(self.drone_id, name="Huginn")
        self.agents.remember(self.drone_id, text="Saw a fox.")
        self.agents.add_attachment(self.drone_id, kind="camera", name="Nose camera")
        view = self.agents.views([self.drone_record()])[self.drone_id]
        self.assertEqual(view["agent"]["name"], "Huginn")
        self.assertEqual(view["agent_memory_count"], 1)
        self.assertEqual([item["kind"] for item in view["attachments"]], ["camera"])
        self.assertEqual(
            [item["id"] for item in view["attachment_suggestions"]],
            ["wifi", "sonar", "lidar", "custom"],
        )
        other = self.center.add_drone("Other scout", kind="simulator", geofence=FENCE)
        views = self.agents.views(
            [self.drone_record(), self.center.get_drone(other["id"]), {"id": ""}, {}]
        )
        self.assertEqual(set(views), {self.drone_id, other["id"]})
        self.assertIsNone(views[other["id"]]["agent"])
        self.assertEqual(views[other["id"]]["agent_memory_count"], 0)
        self.assertEqual(len(views[other["id"]]["attachment_suggestions"]), 5)


class MemoryJournalTests(AgentStoreCase):
    def test_memory_entries_have_ids_review_flags_and_can_be_edited_pinned_deleted(self) -> None:
        self.agents.save_agent(self.drone_id, name="Muninn")
        self.assertTrue(self.agents.remember(self.drone_id, text="Saw a fox."))
        entries = self.agents.memories(self.drone_id)
        self.assertEqual(len(entries), 1)
        note = entries[0]
        self.assertTrue(note["id"].startswith("mem-"))
        self.assertTrue(note["reviewed"])
        self.assertFalse(note["pinned"])
        self.assertEqual(note["kind"], "note")

        self.assertEqual(
            self.agents.note_flight(
                self.drone_id,
                goal="Garden watch",
                outcome="finished",
                findings=["gate open"],
                surroundings_summary="Camera: dog at the gate",
            ),
            2,
        )
        entries = self.agents.memories(self.drone_id)
        self.assertEqual(len(entries), 3)
        self.assertFalse(entries[1]["reviewed"])
        self.assertFalse(entries[2]["reviewed"])
        self.assertNotEqual(entries[0]["id"], entries[1]["id"])

        updated = self.agents.update_memory(
            self.drone_id,
            entries[1]["id"],
            text="Flight: Garden watch -> gate open",
            pinned=True,
            reviewed=True,
        )
        self.assertEqual(updated["text"], "Flight: Garden watch -> gate open")
        self.assertTrue(updated["pinned"])
        self.assertTrue(updated["reviewed"])
        fresh = DroneAgents(self.root, drones=self.center, clock=lambda: NOW + 60)
        saved = fresh.memories(self.drone_id)
        self.assertEqual(saved[1]["text"], "Flight: Garden watch -> gate open")
        self.assertTrue(saved[1]["pinned"])

        with self.assertRaises(DroneAgentError):
            self.agents.update_memory(self.drone_id, "mem-missing", text="Hello")
        with self.assertRaises(DroneAgentError):
            self.agents.update_memory(self.drone_id, entries[1]["id"], text="   ")
        with self.assertRaises(DroneAgentError):
            self.agents.update_memory(self.drone_id, entries[1]["id"], pinned="yes")
        with self.assertRaises(DroneAgentError):
            self.agents.update_memory(self.drone_id, "", pinned=True)

        self.assertEqual(self.agents.review_memories(self.drone_id), 1)
        self.assertEqual(self.agents.review_memories(self.drone_id), 0)
        self.assertTrue(
            all(item["reviewed"] for item in self.agents.memories(self.drone_id))
        )

        entries = self.agents.memories(self.drone_id)
        self.assertTrue(self.agents.delete_memory(self.drone_id, entries[2]["id"]))
        self.assertFalse(self.agents.delete_memory(self.drone_id, entries[2]["id"]))
        self.assertEqual(len(self.agents.memories(self.drone_id)), 2)
        with self.assertRaises(DroneAgentError):
            self.agents.delete_memory("drone-missing", entries[0]["id"])

    def test_review_memories_accepts_a_list_of_ids(self) -> None:
        self.agents.save_agent(self.drone_id, name="Muninn")
        self.agents.note_flight(
            self.drone_id, goal="g", outcome="o", surroundings_summary="Camera: gate"
        )
        entries = self.agents.memories(self.drone_id)
        self.assertEqual(self.agents.review_memories(self.drone_id, [entries[0]["id"]]), 1)
        self.assertEqual(
            [item["reviewed"] for item in self.agents.memories(self.drone_id)], [True, False]
        )
        self.assertEqual(self.agents.review_memories(self.drone_id, []), 0)
        with self.assertRaises(DroneAgentError):
            self.agents.review_memories(self.drone_id, "mem-x")

    def test_legacy_memories_gain_stable_ids_and_reviewed_flag_on_load(self) -> None:
        self.agents.save_agent(self.drone_id, name="Muninn")
        legacy = {
            "version": 1,
            "agents": {
                self.drone_id: {
                    "drone_id": self.drone_id,
                    "agent": {"name": "Muninn", "role": "", "style": "calm", "traits": []},
                    "attachments": [],
                    "memories": [
                        {"at": NOW, "kind": "flight", "text": "Flight: old run"},
                        {"at": NOW + 1, "kind": "seen", "text": "Saw: old gate"},
                        {"at": NOW + 2, "kind": "flight", "text": "Flight: old run"},
                    ],
                }
            },
        }
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(json.dumps(legacy), encoding="utf-8")
        first = DroneAgents(self.root, drones=self.center)
        entries = first.memories(self.drone_id)
        self.assertEqual(len(entries), 3)
        self.assertEqual(len({item["id"] for item in entries}), 3)
        for item in entries:
            self.assertTrue(item["id"].startswith("mem-"))
            self.assertTrue(item["reviewed"])
            self.assertFalse(item["pinned"])
        second = DroneAgents(self.root, drones=self.center)
        self.assertEqual(
            [item["id"] for item in second.memories(self.drone_id)],
            [item["id"] for item in entries],
        )
        self.assertEqual(second.hails(self.drone_id), [])

    def test_cap_keeps_pinned_and_reviewed_notes_and_prompts_put_pinned_first(self) -> None:
        self.agents.save_agent(self.drone_id, name="Muninn")
        for index in range(1, 21):
            self.assertTrue(self.agents.remember(self.drone_id, text=f"note-{index}"))
        entries = self.agents.memories(self.drone_id)
        self.assertTrue(
            self.agents.update_memory(self.drone_id, entries[0]["id"], pinned=True)
        )
        self.assertTrue(self.agents.remember(self.drone_id, text="note-21"))
        texts = [item["text"] for item in self.agents.memories(self.drone_id)]
        self.assertEqual(len(texts), 20)
        self.assertIn("note-1", texts)
        self.assertIn("note-21", texts)
        self.assertNotIn("note-2", texts)
        lines = self.agents.memory_lines(self.drone_id)
        self.assertEqual(lines[0], "note-1")
        self.assertLessEqual(len(lines), 4)
        self.assertEqual(lines[-1], "note-21")

        # Unreviewed flight notes drop before reviewed notes when the list is full.
        self.agents.forget_memories(self.drone_id)
        for index in range(1, 6):
            self.agents.remember(self.drone_id, text=f"kept-{index}")
        self.assertEqual(
            self.agents.note_flight(
                self.drone_id, goal="g", outcome="o", surroundings_summary="Camera: gate"
            ),
            2,
        )
        for index in range(6, 21):
            self.agents.remember(self.drone_id, text=f"kept-{index}")
        entries = self.agents.memories(self.drone_id)
        self.assertEqual(len(entries), 20)
        self.assertTrue(all(item["reviewed"] for item in entries))
        self.assertTrue(
            all(not item["text"].startswith(("Flight:", "Saw:")) for item in entries)
        )

    def test_view_includes_memories_review_count_and_hails(self) -> None:
        self.agents.save_agent(self.drone_id, name="Muninn")
        self.agents.remember(self.drone_id, text="Saw a fox.")
        self.agents.note_flight(
            self.drone_id, goal="g", outcome="o", surroundings_summary="Camera: gate"
        )
        hail = self.agents.add_hail(self.drone_id, name="Gate", text="Please close the gate.")
        other = self.center.add_drone("Second scout", kind="simulator", geofence=FENCE)
        views = self.agents.views([self.drone_record(), other])
        view = views[self.drone_id]
        self.assertEqual(view["agent_memory_count"], 3)
        self.assertEqual(view["unreviewed_memories"], 2)
        self.assertEqual(len(view["memories"]), 3)
        self.assertEqual(view["hails"], [hail])
        self.assertEqual(views[other["id"]]["memories"], [])
        self.assertEqual(views[other["id"]]["hails"], [])
        self.assertEqual(views[other["id"]]["unreviewed_memories"], 0)


class HailTests(AgentStoreCase):
    def test_hails_are_cleaned_redacted_bounded_and_persisted(self) -> None:
        hail = self.agents.add_hail(
            self.drone_id, name="  Gate   notice ", text="  Please close the gate.  "
        )
        self.assertTrue(hail["id"].startswith("hail-"))
        self.assertEqual(hail["name"], "Gate notice")
        self.assertEqual(hail["text"], "Please close the gate.")
        self.assertEqual(hail["created_at"], NOW)
        self.assertEqual(self.agents.hails(self.drone_id), [hail])
        self.agents.add_hail(self.drone_id, text="Hail with default name.")
        self.assertEqual(self.agents.hails(self.drone_id)[1]["name"], "Hail")
        secret = self.agents.add_hail(
            self.drone_id, name="Secret", text="Gate code password=secretvalue123"
        )
        self.assertIn("[redacted]", secret["text"])
        self.assertNotIn("secretvalue123", self.state_file.read_text(encoding="utf-8"))
        long_text = self.agents.add_hail(self.drone_id, name="Long", text="x" * 400)
        self.assertEqual(len(long_text["text"]), 240)
        fresh = DroneAgents(self.root, drones=self.center, clock=lambda: NOW + 60)
        self.assertEqual(len(fresh.hails(self.drone_id)), 4)
        self.assertEqual(fresh.hails(self.drone_id)[0]["text"], "Please close the gate.")

        for bad in (
            {"text": ""},
            {"text": "   "},
            {"text": 5},
            {"text": "Attack the gate"},
            {"text": "Please stay back.", "name": "Attack drone"},
            {"text": "Please stay back.", "name": "y" * 41},
            {"text": "Please stay back.", "name": "bad\nname"},
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(DroneAgentError):
                    self.agents.add_hail(self.drone_id, **bad)
        with self.assertRaises(DroneAgentError):
            self.agents.add_hail("drone-missing", text="Please stay back.")

    def test_hails_are_limited_removable_and_kept_when_the_agent_is_removed(self) -> None:
        for index in range(8):
            self.agents.add_hail(self.drone_id, name=f"Hail {index}", text=f"Line {index}.")
        with self.assertRaises(DroneAgentError):
            self.agents.add_hail(self.drone_id, text="One too many.")
        hails = self.agents.hails(self.drone_id)
        self.assertTrue(self.agents.remove_hail(self.drone_id, hails[0]["id"]))
        self.assertFalse(self.agents.remove_hail(self.drone_id, hails[0]["id"]))
        with self.assertRaises(DroneAgentError):
            self.agents.remove_hail(self.drone_id, "")
        self.agents.save_agent(self.drone_id, name="Huginn")
        self.assertTrue(self.agents.remove_agent(self.drone_id))
        self.assertEqual(len(self.agents.hails(self.drone_id)), 7)
        self.assertTrue(self.agents.remove_for_drone(self.drone_id))
        self.assertEqual(self.agents.hails(self.drone_id), [])


class GuideTests(unittest.TestCase):
    def test_catalog_guides_are_complete_offline_and_safe(self) -> None:
        catalog = DroneAgents.catalog()
        self.assertEqual(catalog["styles"], list(AGENT_STYLES))
        self.assertEqual(catalog["kinds"], list(ATTACHMENT_KINDS))
        self.assertEqual(catalog["min_obstacle_clearance_m"], 1.0)
        self.assertEqual(MIN_OBSTACLE_CLEARANCE_M, 1.0)
        presets = catalog["presets"]
        self.assertEqual(len(presets), 5)
        self.assertEqual(catalog["max_hails"], 8)
        for preset in presets:
            self.assertEqual(preset["kind"], "custom")
            self.assertTrue(preset["name"])
            self.assertTrue(preset["hint"])
        self.assertNotIn("http", json.dumps(presets))
        guides = catalog["guides"]
        self.assertEqual(len(guides), 5)
        self.assertEqual([guide["id"] for guide in guides], list(ATTACHMENT_KINDS))
        self.assertEqual([guide["kind"] for guide in guides], list(ATTACHMENT_KINDS))
        self.assertEqual(len(ATTACHMENT_GUIDES), 5)
        for guide in guides:
            with self.subTest(guide=guide["id"]):
                for key in ("summary", "best_for", "difficulty", "limits", "privacy", "offgrid"):
                    self.assertIsInstance(guide[key], str)
                    self.assertTrue(guide[key].strip())
                for key in ("parts", "tools", "steps", "install", "safety"):
                    self.assertIsInstance(guide[key], list)
                    self.assertGreaterEqual(len(guide[key]), 2)
                    for line in guide[key]:
                        self.assertIsInstance(line, str)
                        self.assertTrue(line.strip())
                text = json.dumps(guide)
                self.assertNotIn("http://", text)
                self.assertNotIn("https://", text)
                self.assertIn("OffGrid", text)
                self.assertTrue(guide["limits"])
                self.assertTrue(guide["privacy"])
                self.assertTrue(guide["offgrid"])
        wifi = next(guide for guide in guides if guide["id"] == "wifi")
        wifi_text = json.dumps(wifi).lower()
        self.assertIn("passive", wifi_text)
        self.assertIn("deauth", wifi_text)


class SurroundingsTests(unittest.TestCase):
    def test_none_and_empty_or_malformed_surroundings_are_handled(self) -> None:
        self.assertIsNone(normalize_surroundings(None))
        self.assertEqual(surroundings_summary(None), "")
        self.assertEqual(surroundings_summary("Camera: gate"), "")
        for bad, marker in (
            ("camera: person", "must be an object"),
            (["camera"], "must be an object"),
            ({}, "no readings"),
            ({"camera": ""}, "no readings"),
            ({"weapons": "x"}, "unknown fields: weapons"),
            ({"camera": "One person", "microphone": "loud"}, "unknown fields: microphone"),
            ({"camera": ["line"] * 5}, "too many lines"),
            ({"camera": "x" * 201}, "too long"),
            ({"camera": [5]}, "must be text"),
            ({"camera": {"summary": "ok", "other": "x"}}, "unknown fields"),
            ({"camera": {"summary": 5}}, "must be text"),
            ({"sonar": {}}, "has no readings"),
            ({"sonar": {"front_m": -1}}, "between 0 and 1000 metres"),
            ({"sonar": {"front_m": 1000.5}}, "between 0 and 1000 metres"),
            ({"sonar": {"front_m": True}}, "must be a number of metres"),
            ({"sonar": {"front_m": "far"}}, "must be a number of metres"),
            ({"sonar": {"front_m": float("nan")}}, "finite"),
            ({"sonar": {"fr$ont": 1}}, "invalid field"),
            ({"lidar": "x" * 201}, "too long"),
            ({"lidar": False}, "must be a number, text, or an object"),
            ({"custom": 5}, "must be an object, text, or a list of readings"),
            ({"custom": [{"name": "probe"}]}, "needs a reading"),
            ({"custom": [{"reading": "22", "bad": 1}]}, "unknown fields"),
            ({"custom": [{"name": 5, "reading": "22"}]}, "name must be text"),
            ({"custom": [{"name": "p", "reading": float("inf")}]}, "finite"),
            ({"custom": [{"name": "p", "distance_m": -1}]}, "between 0 and 1000 metres"),
            ({"custom": [{"name": "probe", "reading": "1"}] * 5}, "too many sensors"),
            ({"notes": ["x"] * 5}, "too many lines"),
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(DroneAgentError) as caught:
                    normalize_surroundings(bad)
                self.assertIn(marker, str(caught.exception))

    def test_text_readings_are_cleaned_redacted_and_summarized(self) -> None:
        snapshot = normalize_surroundings(
            {
                "camera": "  One\x00 person at the gate  ",
                "wifi": ["3 nearby networks", "signal steady"],
                "notes": "Password is password=secretvalue123",
            }
        )
        assert snapshot is not None
        self.assertEqual(snapshot["camera"], ["One person at the gate"])
        self.assertEqual(snapshot["wifi"], ["3 nearby networks", "signal steady"])
        self.assertNotIn("secretvalue123", json.dumps(snapshot))
        self.assertIn("[redacted]", snapshot["notes"][0])
        self.assertFalse(snapshot["simulated"])
        self.assertIsNone(snapshot["nearest_m"])
        summary = snapshot["summary"]
        self.assertEqual(summary, surroundings_summary(snapshot))
        self.assertIn("Camera: One person at the gate", summary)
        self.assertIn("Wi-Fi: 3 nearby networks; signal steady", summary)
        self.assertTrue(summary.endswith("Notes: Password is [redacted]"))

        simulated = normalize_surroundings(
            {"camera": {"summary": "Dog by the shed", "lines": ["Gate closed"], "notes": "Dry"}},
            simulated=True,
        )
        assert simulated is not None
        self.assertEqual(simulated["camera"], ["Dog by the shed", "Gate closed", "Dry"])
        self.assertTrue(simulated["simulated"])
        self.assertEqual(
            simulated["summary"], "Camera: Dog by the shed; Gate closed; Dry"
        )

    def test_distance_and_custom_readings_set_the_nearest_clearance(self) -> None:
        snapshot = normalize_surroundings(
            {
                "sonar": {"front_m": 2.5, "left": 10},
                "lidar": {"summary": "view clear", "nearest_m": 4},
                "custom": [
                    {"name": "Soil probe", "reading": "22% moisture", "distance_m": 0.8},
                    {"name": "Light", "reading": True},
                    {"name": "Temperature", "reading": 21.5},
                    {"name": "Rain", "reading": "dry"},
                ],
            }
        )
        assert snapshot is not None
        self.assertEqual(snapshot["sonar"]["distances"], {"front": 2.5, "left": 10.0})
        self.assertEqual(snapshot["lidar"]["lines"], ["view clear"])
        self.assertEqual(snapshot["lidar"]["distances"], {"nearest": 4.0})
        self.assertEqual(snapshot["nearest_m"], 0.8)
        self.assertEqual(snapshot["custom"][0]["distance_m"], 0.8)
        self.assertEqual(snapshot["custom"][1]["reading"], "yes")
        self.assertEqual(snapshot["custom"][2]["reading"], "21.5")
        summary = snapshot["summary"]
        self.assertIn("Sonar: front 2.5 m, left 10 m", summary)
        self.assertIn("Lidar: view clear, nearest 4 m", summary)
        self.assertIn("Custom Soil probe: 22% moisture", summary)
        self.assertIn("Custom Light: yes", summary)
        self.assertIn("Custom Rain: dry", summary)

        zero = normalize_surroundings({"sonar": 0})
        assert zero is not None
        self.assertEqual(zero["nearest_m"], 0.0)
        self.assertEqual(zero["summary"], "Sonar: nearest 0 m")
        text_only = normalize_surroundings({"custom": "bright"})
        assert text_only is not None
        self.assertEqual(text_only["custom"][0]["name"], "custom")
        self.assertEqual(text_only["custom"][0]["reading"], "bright")
        self.assertIsNone(text_only["nearest_m"])
        boundary = normalize_surroundings({"lidar": {"nearest_m": 1000}})
        assert boundary is not None
        self.assertEqual(boundary["nearest_m"], 1000.0)

    def test_plain_text_distances_feed_the_nearest_clearance(self) -> None:
        for value, expected in (
            ({"sonar": "front 0.4 m"}, 0.4),
            ({"sonar": {"summary": "front 40 cm"}}, 0.4),
            ({"lidar": ["clear", "left 350 mm"]}, 0.35),
            ({"sonar": "front 2.5m, back 3 m"}, 2.5),
            ({"lidar": "clear, wind 12 m/s"}, None),
            ({"sonar": "clear, 5 minutes ago"}, None),
            ({"sonar": "front -1 m"}, None),
            ({"sonar": "front 2000 m"}, None),
        ):
            with self.subTest(value=value):
                snapshot = normalize_surroundings(value)
                assert snapshot is not None
                self.assertEqual(snapshot["nearest_m"], expected)
        custom = normalize_surroundings(
            {"custom": [{"name": "probe", "reading": "0.5 m away"}]}
        )
        assert custom is not None
        self.assertEqual(custom["nearest_m"], 0.5)
        self.assertEqual(custom["custom"][0]["distance_m"], 0.5)
        self.assertEqual(custom["summary"], "Custom probe: 0.5 m away")
        stop_text = normalize_surroundings({"custom": "soil probe: 40 cm below"})
        assert stop_text is not None
        self.assertEqual(stop_text["nearest_m"], 0.4)

    def test_summary_is_bounded(self) -> None:
        snapshot = normalize_surroundings(
            {
                "camera": [("cam " + "c" * 190) + str(index) for index in range(4)],
                "wifi": [("wifi " + "w" * 190) + str(index) for index in range(4)],
                "notes": ["note " + "n" * 190],
            }
        )
        assert snapshot is not None
        summary = snapshot["summary"]
        self.assertLessEqual(len(summary), 900)
        self.assertTrue(summary.endswith("…"))


class AgentRouteTests(FollowupCase):
    def _add_drone(self, name: str = "Scout", **extra: Any) -> Dict[str, Any]:
        body = {"name": name, "kind": "simulator", "geofence": FENCE}
        body.update(extra)
        status, data = _post(self.app, "/api/drones/add", body)
        self.assertEqual(status, 200, data)
        return data["drone"]

    def test_agent_sense_and_memory_routes_work_without_a_model(self) -> None:
        self.runtime.fail_start = True
        drone = self._add_drone()
        drone_id = drone["id"]

        status, data = _get(self.app, "/api/drones")
        self.assertEqual(status, 200, data)
        listed = data["drones"][0]
        self.assertIsNone(listed["agent"])
        self.assertEqual(listed["agent_memory_count"], 0)
        self.assertEqual(listed["attachments"], [])
        self.assertEqual(len(listed["attachment_suggestions"]), 5)
        catalog = data["agent_catalog"]
        self.assertEqual(len(catalog["guides"]), 5)
        self.assertEqual(catalog["styles"], list(AGENT_STYLES))
        self.assertEqual(catalog["kinds"], list(ATTACHMENT_KINDS))
        self.assertNotIn("http", json.dumps(catalog))

        status, data = _post(
            self.app,
            "/api/drones/agent",
            {
                "drone_id": drone_id,
                "name": "  Huginn ",
                "role": "Fence watch companion",
                "style": "curious",
                "traits": "calm, observant",
            },
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["agent"]["name"], "Huginn")
        self.assertEqual(data["agent"]["style"], "curious")
        self.assertEqual(data["agent"]["traits"], ["calm", "observant"])

        status, data = _post(
            self.app, "/api/drones/agent", {"drone_id": drone_id, "name": "Police bot"}
        )
        self.assertEqual(status, 400, data)
        self.assertIn("emergency services", data["error"])
        status, data = _post(
            self.app,
            "/api/drones/agent",
            {"drone_id": drone_id, "name": "Huginn", "admin": True},
        )
        self.assertEqual(status, 400, data)
        self.assertIn("unknown agent field", data["error"])
        status, data = _post(
            self.app, "/api/drones/agent", {"drone_id": "drone-missing", "name": "Huginn"}
        )
        self.assertEqual(status, 404, data)
        status, data = _post(
            self.app, "/api/drones/agent", {"name": "Huginn"}
        )
        self.assertEqual(status, 400, data)

        status, data = _post(
            self.app,
            "/api/drones/attachment/add",
            {"drone_id": drone_id, "kind": "sonar", "name": "Front sonar", "notes": "Under the nose"},
        )
        self.assertEqual(status, 200, data)
        sonar = data["attachment"]
        self.assertEqual(sonar["kind"], "sonar")
        self.assertEqual(len(data["attachments"]), 1)
        status, data = _post(
            self.app,
            "/api/drones/attachment/add",
            {"drone_id": drone_id, "kind": "camera", "name": "Nose camera"},
        )
        self.assertEqual(status, 200, data)
        camera = data["attachment"]
        status, data = _post(
            self.app,
            "/api/drones/attachment/add",
            {"drone_id": drone_id, "kind": "laser", "name": "Laser"},
        )
        self.assertEqual(status, 400, data)
        self.assertIn("sense kind", data["error"])
        status, data = _post(
            self.app,
            "/api/drones/attachment/add",
            {"drone_id": drone_id, "kind": "wifi", "extra": 1},
        )
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app,
            "/api/drones/attachment/add",
            {"drone_id": "drone-missing", "kind": "wifi"},
        )
        self.assertEqual(status, 404, data)

        status, data = _get(self.app, "/api/drones")
        listed = data["drones"][0]
        self.assertEqual(listed["agent"]["name"], "Huginn")
        self.assertEqual([item["kind"] for item in listed["attachments"]], ["sonar", "camera"])
        suggestion_ids = [item["id"] for item in listed["attachment_suggestions"]]
        self.assertEqual(suggestion_ids, ["wifi", "lidar", "custom"])

        self.assertTrue(
            self.app.drone_agents.remember(drone_id, text="Saw a fox near the gate.")
        )
        status, data = _get(self.app, "/api/drones")
        self.assertEqual(data["drones"][0]["agent_memory_count"], 1)
        status, data = _post(self.app, "/api/drones/agent/forget", {"drone_id": drone_id})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["cleared"], 1)
        status, data = _post(self.app, "/api/drones/agent/forget", {"drone_id": drone_id})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["cleared"], 0)
        status, data = _post(
            self.app, "/api/drones/agent/forget", {"drone_id": drone_id, "all": True}
        )
        self.assertEqual(status, 400, data)

        status, data = _post(
            self.app,
            "/api/drones/attachment/remove",
            {"drone_id": drone_id, "attachment_id": sonar["id"]},
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["removed"])
        self.assertEqual([item["id"] for item in data["attachments"]], [camera["id"]])
        status, data = _post(
            self.app,
            "/api/drones/attachment/remove",
            {"drone_id": drone_id, "attachment_id": sonar["id"]},
        )
        self.assertEqual(status, 404, data)
        status, data = _post(
            self.app,
            "/api/drones/attachment/remove",
            {"drone_id": drone_id},
        )
        self.assertEqual(status, 400, data)

        status, data = _post(self.app, "/api/drones/agent/remove", {"drone_id": drone_id})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["removed"])
        status, data = _post(self.app, "/api/drones/agent/remove", {"drone_id": drone_id})
        self.assertEqual(status, 404, data)
        status, data = _post(
            self.app, "/api/drones/agent/remove", {"drone_id": drone_id, "x": 1}
        )
        self.assertEqual(status, 400, data)

        status, data = _get(self.app, "/api/drones")
        listed = data["drones"][0]
        self.assertIsNone(listed["agent"])
        self.assertEqual(listed["agent_memory_count"], 0)
        self.assertEqual([item["id"] for item in listed["attachments"]], [camera["id"]])

        status, data = _post(self.app, "/api/drones/remove", {"id": drone_id})
        self.assertEqual(status, 200, data)
        state_path = self.root / ".offgrid" / "command-center" / "drone-agents.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertNotIn(drone_id, state["agents"])

    def test_corrupt_or_unexpected_agent_state_keeps_drones_payload_usable(self) -> None:
        drone = self._add_drone()
        self.runtime.fail_start = True
        state_path = self.root / ".offgrid" / "command-center" / "drone-agents.json"
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text("{not json", encoding="utf-8")
        status, data = _get(self.app, "/api/drones")
        self.assertEqual(status, 200, data)
        self.assertIsNone(data["drones"][0]["agent"])
        self.assertEqual(len(data["drones"][0]["attachment_suggestions"]), 5)
        self.assertTrue(state_path.with_name(state_path.name + ".corrupt").is_file())

        state_path.write_text(json.dumps({"version": 99, "agents": {}}), encoding="utf-8")
        status, data = _get(self.app, "/api/drones")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["drones"][0]["id"], drone["id"])
        self.assertIsNone(data["drones"][0]["agent"])

    def test_agent_and_autofly_routes_are_local_and_not_locked(self) -> None:
        for path in (
            "/api/drones/autopilot/plan",
            "/api/drones/autopilot/fly",
            "/api/drones/agent",
            "/api/drones/agent/remove",
            "/api/drones/agent/forget",
            "/api/drones/attachment/add",
            "/api/drones/attachment/remove",
        ):
            with self.subTest(path=path):
                self.assertFalse(self.app._is_locked_route(path, "POST"))


class AgentWebDocsTests(unittest.TestCase):
    def test_agent_controls_scripts_docs_and_changelog_exist(self) -> None:
        index = (REPO_ROOT / "offgrid" / "web" / "control" / "index.html").read_text(
            encoding="utf-8"
        )
        script = (
            REPO_ROOT / "offgrid" / "web" / "control" / "control-security.js"
        ).read_text(encoding="utf-8")
        doc = " ".join(
            (REPO_ROOT / "docs" / "CONTROL_CENTER.md").read_text(encoding="utf-8").split()
        )
        changelog = " ".join(
            (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8").split()
        )
        for marker in (
            'id="drone-agent-panel"',
            'id="agent-drone"',
            'id="agent-form"',
            'id="agent-name"',
            'id="agent-style"',
            'id="agent-role"',
            'id="agent-traits"',
            'id="agent-remove"',
            'id="agent-forget"',
            'id="agent-error"',
            'id="agent-note"',
            'id="agent-attachments"',
            'id="attachment-form"',
            'id="attachment-kind"',
            'id="attachment-name"',
            'id="attachment-notes"',
            'id="attachment-error"',
            'id="agent-suggestions"',
            'id="agent-guides"',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, index)
        for marker in (
            "/api/drones/agent",
            "/api/drones/agent/remove",
            "/api/drones/agent/forget",
            "/api/drones/attachment/add",
            "/api/drones/attachment/remove",
            "syncAgentSelection",
            "fillAgentForm",
            "renderAgentPanel",
            "renderAgentGuides",
            "openAgentGuide",
            "saveAgent",
            "removeAgent",
            "forgetAgentMemories",
            "addAttachment",
            "removeAttachment",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, script)
        for phrase in (
            "Agent personality and memory (Odin's ravens)",
            "Senses and surroundings awareness",
            "drone-agents.json",
            "Up to eight senses",
            "build and install guide",
            "obstacle_close",
            "passive ESP32 Wi-Fi scanner",
            "Forget memories",
            "Remove agent",
            "tests/test_drone_agent.py",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, doc)
        for phrase in (
            "agents and senses",
            "Odin's ravens",
            "drone-agents.json",
            "obstacle_close",
            "Wi-Fi sensing is passive only",
            "build and install guides",
            "tests/test_drone_agent.py",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, changelog)


if __name__ == "__main__":
    unittest.main()
