"""Tests for Child Explorer Mode (offgrid.field_explorer)."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from offgrid import field_explorer, field_sources
from offgrid.field_explorer import (
    ChildExplorer,
    DEFAULT_QUESTS,
    ExplorerError,
    ExplorerRefused,
    LIMITS,
    PRIVACY_NOTE,
)


class FakeClock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        self.now += 30.0
        return self.now


def _run(argv, root):
    parser = argparse.ArgumentParser(prog="offgrid explorer")
    field_explorer.add_arguments(parser)
    args = parser.parse_args(list(argv) + ["--workspace", str(root)])
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = field_explorer.handle_cli(args)
    return code, out.getvalue(), err.getvalue()


class ExplorerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.explorer = ChildExplorer(self.root, clock=FakeClock())

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _child(self, **kwargs):
        return self.explorer.setup_child("Maya", consent=True, parent_label="Sam", **kwargs)

    def test_setup_requires_consent_and_valid_age_band(self) -> None:
        with self.assertRaises(ExplorerRefused):
            self.explorer.setup_child("Maya")
        with self.assertRaises(ExplorerError):
            self.explorer.setup_child("Maya", consent=True, age_band="teen")
        child = self._child(age_band="9-12", boundaries="Back yard only", emergency_contact="Sam 555-0100",
                            meeting_place="Front porch")
        self.assertTrue(child["active"])
        self.assertEqual(child["age_band"], "9-12")
        self.assertEqual(child["boundaries"], "Back yard only")
        self.assertEqual(child["emergency_contact"], "Sam 555-0100")
        self.assertEqual(child["meeting_place"], "Front porch")
        for forbidden in ("location", "latitude", "longitude", "gps", "device_id"):
            self.assertNotIn(forbidden, child)

    def test_disable_revokes_and_blocks_new_quests_until_reenabled(self) -> None:
        child = self._child()
        quest = self.explorer.start_default_quest(child["id"], "leaves")
        data = self.explorer.disable_child(child["id"])
        self.assertFalse(data["child"]["active"])
        self.assertEqual(data["paused_quests"], 1)
        self.assertEqual(self.explorer.show_quest(quest["id"])["status"], "paused_by_parent")
        with self.assertRaises(ExplorerRefused):
            self.explorer.start_default_quest(child["id"], "sounds")
        with self.assertRaises(ExplorerRefused):
            self.explorer.enable_child(child["id"])
        enabled = self.explorer.enable_child(child["id"], consent=True)
        self.assertTrue(enabled["active"])
        self.assertEqual(len(self.explorer.list_children()), 1)

    def test_default_quest_tick_all_then_parent_approve(self) -> None:
        child = self._child()
        quest = self.explorer.start_default_quest(child["id"], "sounds")
        self.assertEqual(quest["status"], "open")
        self.assertEqual(quest["source"], "default")
        self.assertFalse(quest["parent_approved"])
        steps = len(quest["steps"])
        for number in range(1, steps + 1):
            current = self.explorer.tick_quest(quest["id"], number)
        self.assertEqual(current["status"], "waiting_for_parent")
        self.assertFalse(current["parent_approved"])
        with self.assertRaises(ExplorerRefused):
            self.explorer.parent_approve(quest["id"], parent_label="")
        approved = self.explorer.parent_approve(quest["id"], parent_label="Sam", note="Great listening")
        self.assertEqual(approved["status"], "approved")
        self.assertTrue(approved["parent_approved"])
        self.assertEqual(approved["approved_by"], "Sam")

    def test_incomplete_quest_cannot_be_approved_and_duplicate_tick_refused(self) -> None:
        child = self._child()
        quest = self.explorer.start_default_quest(child["id"], "leaves")
        with self.assertRaises(ExplorerRefused):
            self.explorer.parent_approve(quest["id"], parent_label="Sam")
        self.explorer.tick_quest(quest["id"], 1)
        with self.assertRaises(ExplorerRefused):
            self.explorer.tick_quest(quest["id"], 1)
        with self.assertRaises(ExplorerError):
            self.explorer.tick_quest(quest["id"], 99)

    def test_parent_quest_custom_steps_and_log(self) -> None:
        child = self._child()
        quest = self.explorer.add_quest(
            child["id"], "Watch the bird feeder", steps=["Sit quietly", "Count birds you see"],
            parent_label="Sam", safety_note="Stay inside the screen.",
        )
        self.assertEqual(quest["source"], "parent")
        self.assertEqual(quest["steps"], ["Sit quietly", "Count birds you see"])
        self.explorer.tick_quest(quest["id"], 1)
        self.explorer.tick_quest(quest["id"], 2)
        self.explorer.parent_approve(quest["id"], parent_label="Sam")
        note = self.explorer.parent_note(child["id"], "Remember sunscreen next time.", parent_label="Sam")
        self.assertEqual(note["who"], "Sam")
        with self.assertRaises(ExplorerRefused):
            self.explorer.parent_note(child["id"], "No label")
        log = self.explorer.parent_log(child_id=child["id"])
        actions = [row["action"] for row in log]
        for expected in ("quest_created", "quest_tick", "quest_approved", "parent_note", "child_setup"):
            self.assertIn(expected, actions)
        self.assertEqual(log[0]["action"], "parent_note")
        self.assertTrue(log[0]["who"])

    def test_child_view_excludes_parent_log_and_other_children(self) -> None:
        first = self._child()
        second = self.explorer.setup_child("Leo", consent=True, parent_label="Sam")
        quest = self.explorer.start_default_quest(first["id"], "colors")
        self.explorer.parent_note(first["id"], "Private parent note", parent_label="Sam")
        view = self.explorer.child_view(first["id"])
        text = json.dumps(view)
        self.assertNotIn("Private parent note", text)
        self.assertNotIn("parent_log", text)
        self.assertNotIn("Leo", text)
        self.assertEqual([row["id"] for row in view["quests"]], [quest["id"]])
        self.assertIn("Stay with your adult", view["safety_note"])

    def test_default_quests_are_short_local_activity_prompts(self) -> None:
        self.assertGreaterEqual(len(DEFAULT_QUESTS), 6)
        for quest in DEFAULT_QUESTS:
            self.assertTrue(quest["title"])
            self.assertTrue(1 <= len(quest["steps"]) <= 10)
            self.assertTrue(quest["safety_note"])
            self.assertNotIn("http", json.dumps(quest).lower())

    def test_safety_sources_and_notes(self) -> None:
        safety = self.explorer.safety()
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(safety.get(key), key)
        self.assertIn("emergency", safety["stop_and_get_help"].lower())
        self.assertIn("Poison Help", safety["stop_and_get_help"])
        ids = {row["id"] for row in safety["sources"]}
        for expected in (
            "ready-kids", "ready-kids-plan", "medlineplus-first-aid", "nws-heat", "nws-cold",
            "cdc-water-safe", "poisonhelp", "ready-plan",
        ):
            self.assertIn(expected, ids)
        for row in safety["sources"]:
            host = row["url"].split("/")[2].lower()
            self.assertTrue(
                any(host == allowed or host.endswith("." + allowed) for allowed in field_sources.OFFICIAL_HOSTS),
                host,
            )
        self.assertIn("not a secure login", LIMITS)
        self.assertIn("never uploaded", PRIVACY_NOTE.lower())

    def test_persistence_across_instances(self) -> None:
        child = self._child()
        quest = self.explorer.start_default_quest(child["id"], "clouds")
        self.explorer.tick_quest(quest["id"], 1)
        fresh = ChildExplorer(self.root)
        self.assertEqual(fresh.show_child(child["id"])["name"], "Maya")
        self.assertEqual(fresh.show_quest(quest["id"])["completed_steps"], [1])
        self.assertTrue(fresh.parent_log())

    def test_cli_json_flow(self) -> None:
        code, out, _ = _run(["setup-child", "--name", "Maya", "--parent", "Sam", "--consent", "--json"], self.root)
        self.assertEqual(code, 0, out)
        child_id = json.loads(out)["id"]
        code, out, _ = _run(["quest-start", "--child", child_id, "--quest", "leaves", "--json"], self.root)
        self.assertEqual(code, 0, out)
        quest = json.loads(out)
        for number in range(1, len(quest["steps"]) + 1):
            code, out, _ = _run(["quest-tick", "--quest", quest["id"], "--step", str(number), "--json"], self.root)
            self.assertEqual(code, 0, out)
        code, out, _ = _run(["quest-approve", "--quest", quest["id"], "--parent", "Sam", "--json"], self.root)
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["parent_approved"])
        code, out, _ = _run(["quest-approve", "--quest", quest["id"], "--json"], self.root)
        self.assertEqual(code, 1, out)  # missing parent label? quest already approved -> refusal
        code, out, _ = _run(["parent-log", "--child", child_id, "--json"], self.root)
        self.assertEqual(code, 0, out)
        self.assertIn("quest_approved", out)
        code, out, _ = _run(["child-view", child_id, "--json"], self.root)
        self.assertEqual(code, 0, out)
        self.assertNotIn("parent_log", out)

    def test_cli_refusals(self) -> None:
        code, out, _ = _run(["setup-child", "--name", "Maya", "--json"], self.root)
        self.assertEqual(code, 1, out)
        self.assertFalse(json.loads(out)["ok"])
        code, out, _ = _run(["setup-child", "--name", "Maya", "--age-band", "bad", "--consent", "--json"], self.root)
        self.assertEqual(code, 2, out)
        code, out, _ = _run(["quest-tick", "--quest", "missing", "--step", "1", "--json"], self.root)
        self.assertEqual(code, 2, out)

    def test_no_network_imports(self) -> None:
        text = (Path(__file__).resolve().parent.parent / "offgrid" / "field_explorer.py").read_text(encoding="utf-8")
        for needle in (
            "import urllib", "import requests", "import socket", "import http.client",
            "from urllib", "from http",
        ):
            self.assertNotIn(needle, text)


if __name__ == "__main__":
    unittest.main()
