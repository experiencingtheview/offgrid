"""Integration tests for the shared Command Center follow-up routes."""

from __future__ import annotations

import copy
import json
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any, Dict, List

from offgrid.control_center import ControlCenterApp
from offgrid.embedded_runtime import EmbeddedRuntimeError
from offgrid.models import Completion


class FakeProvider:
    def __init__(self) -> None:
        self.calls: List[Any] = []

    def chat(self, messages: Any, **kwargs: Any) -> Completion:
        self.calls.append(list(messages))
        return Completion(text="local test reply")


class FakeRuntime:
    def __init__(self) -> None:
        self.data: Dict[str, Any] = {
            "state": "stopped",
            "runtime_found": True,
            "model_found": True,
            "model_key": "0.5b",
            "model": "0.5b.gguf",
            "models": [{"key": "0.5b", "label": "Small", "provisioned": True}],
            "message": "ready",
        }
        self.provider = FakeProvider()

    def status(self) -> Dict[str, Any]:
        return copy.deepcopy(self.data)

    def ensure_running(self) -> Dict[str, Any]:
        self.data["state"] = "running"
        return self.status()

    def start(self, wait_seconds: float = 1.0) -> Dict[str, Any]:
        return self.ensure_running()

    def stop(self) -> Dict[str, Any]:
        self.data["state"] = "stopped"
        return self.status()


class IntegrationFollowupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-integration-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "workspace"
        self.root.mkdir(parents=True, exist_ok=True)
        self.runtime = FakeRuntime()
        self.provider = FakeProvider()
        self.app = ControlCenterApp(
            self.root,
            runtime=self.runtime,
            provider_factory=lambda: self.provider,
            power_sampler=lambda: {
                "battery_percent": 80,
                "temperature_c": 30,
                "charging": False,
            },
            clock=lambda: 1_700_000_000.0,
        )

    def test_status_readiness_privacy_and_git_routes(self) -> None:
        status, readiness = self.app.handle_get("/api/system/readiness")
        self.assertEqual(status, 200, readiness)
        self.assertTrue(readiness["ok"])
        self.assertIn("checks", readiness)
        self.assertIn(readiness["status"], ("ready", "attention", "blocked"))

        status, privacy = self.app.handle_get("/api/privacy")
        self.assertEqual(status, 200, privacy)
        self.assertTrue(privacy["ok"])
        self.assertIsInstance(privacy["areas"], list)
        self.assertIn("privacy", privacy)

        status, git_view = self.app.handle_get("/api/coding/git")
        self.assertEqual(status, 200, git_view)
        self.assertTrue(git_view["ok"])
        self.assertIn("is_repo", git_view)

        status, provision = self.app.handle_get("/api/model/provision/status")
        self.assertEqual(status, 200, provision)
        self.assertFalse(provision["active"])
        self.assertIn("runtime", provision)

        status, trash = self.app.handle_get("/api/trash")
        self.assertEqual(status, 200, trash)
        self.assertEqual(trash["count"], 0)

    def test_note_conflict_and_trash_restore(self) -> None:
        status, saved = self.app.handle_post(
            "/api/library/save",
            {"title": "Water note", "text": "Boil water first.\n", "tags": ["water"]},
        )
        self.assertEqual(status, 200, saved)
        path = saved["path"]

        status, read = self.app.handle_post("/api/library/notes/read", {"path": path})
        self.assertEqual(status, 200, read)
        version = read["note"].get("version")
        self.assertTrue(version)

        status, conflict = self.app.handle_post(
            "/api/library/notes/update",
            {
                "path": path,
                "title": "Water note",
                "text": "Changed elsewhere.\n",
                "tags": ["water"],
                "expected_version": "stale-version",
            },
        )
        self.assertEqual(status, 409, conflict)
        self.assertFalse(conflict["ok"])

        status, updated = self.app.handle_post(
            "/api/library/notes/update",
            {
                "path": path,
                "title": "Water note edited",
                "text": "Boil water for one minute.\n",
                "tags": ["water"],
                "expected_version": version,
            },
        )
        self.assertEqual(status, 200, updated)
        self.assertTrue(updated["ok"])
        new_version = updated.get("version") or (updated.get("note") or {}).get("version")
        self.assertTrue(new_version)
        self.assertNotEqual(new_version, version)
        updated_path = updated.get("path") or (updated.get("note") or {}).get("path") or path
        self.assertNotEqual(updated_path, path)

        status, deleted = self.app.handle_post(
            "/api/library/notes/delete", {"path": updated_path, "confirm": True}
        )
        self.assertEqual(status, 200, deleted)
        self.assertIn("trash", deleted)

        status, trash = self.app.handle_get("/api/trash")
        note_items = [item for item in trash["items"] if item["kind"] == "note"]
        self.assertEqual(len(note_items), 1)

        status, restored = self.app.handle_post(
            "/api/trash/restore", {"id": note_items[0]["id"]}
        )
        self.assertEqual(status, 200, restored)
        self.assertEqual(restored["kind"], "note")
        status, listing = self.app.handle_get("/api/library")
        restored_note = next(item for item in listing["notes"] if item["path"] == updated_path)
        self.assertEqual(restored_note["title"], "Water note edited")

        status, cleared = self.app.handle_post("/api/trash/clear", {"confirm": True})
        self.assertEqual(status, 200, cleared)
        self.assertEqual(cleared["count"], 0)

    def test_chat_replace_cancels_late_reply_save(self) -> None:
        started = threading.Event()
        release = threading.Event()

        def slow_chat(*args: Any, **kwargs: Any) -> Completion:
            started.set()
            release.wait(5)
            return Completion(text="late reply that was stopped")

        self.provider.chat = slow_chat  # type: ignore[method-assign]
        result: Dict[str, Any] = {}

        def run_chat() -> None:
            result["response"] = self.app.handle_post(
                "/api/model/chat",
                {
                    "messages": [{"role": "user", "content": "Stopped question"}],
                    "save_history": True,
                },
            )

        worker = threading.Thread(target=run_chat)
        worker.start()
        try:
            self.assertTrue(started.wait(5))
            status, replaced = self.app.handle_post(
                "/api/chat/threads/replace",
                {"messages": [{"role": "user", "content": "Stopped question"}]},
            )
            self.assertEqual(status, 200, replaced)
        finally:
            release.set()
            worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result["response"][0], 200)
        status, history = self.app.handle_get("/api/chat/history")
        self.assertEqual(status, 200, history)
        contents = [item["content"] for item in history["messages"]]
        self.assertEqual(contents, ["Stopped question"])

    def test_chat_replace_memory_and_thread_trash_restore(self) -> None:
        status, replaced = self.app.handle_post(
            "/api/chat/threads/replace",
            {
                "messages": [
                    {"role": "user", "content": "First question"},
                    {"role": "assistant", "content": "First reply"},
                ]
            },
        )
        self.assertEqual(status, 200, replaced)
        self.assertEqual(replaced["memory"]["messages"], 2)
        self.assertEqual(replaced["memory"]["max_messages"], 20)
        active_id = replaced["active_id"]
        thread = next(item for item in replaced["threads"] if item["id"] == active_id)
        self.assertTrue(thread["title"])

        status, chat = self.app.handle_post(
            "/api/model/chat",
            {"messages": [{"role": "user", "content": "Second question"}], "save_history": True},
        )
        self.assertEqual(status, 200, chat)
        self.assertIn("memory", chat)
        self.assertEqual(chat["memory"]["messages"], 4)

        status, deleted = self.app.handle_post(
            "/api/chat/threads/delete", {"id": active_id}
        )
        self.assertEqual(status, 200, deleted)
        self.assertIn("trash", deleted)
        self.assertNotIn(active_id, [item["id"] for item in deleted["threads"]])

        status, trash = self.app.handle_get("/api/trash")
        chat_items = [item for item in trash["items"] if item["kind"] == "chat"]
        self.assertEqual(len(chat_items), 1)
        status, restored = self.app.handle_post(
            "/api/trash/restore", {"id": chat_items[0]["id"]}
        )
        self.assertEqual(status, 200, restored)
        self.assertEqual(restored["kind"], "chat")
        status, history = self.app.handle_get("/api/chat/threads")
        self.assertEqual(status, 200, history)
        restored_thread = next(item for item in history["threads"] if item["id"] == active_id)
        self.assertEqual(restored_thread["message_count"], 4)

    def test_backup_status_change_tracking_and_verify(self) -> None:
        status, initial = self.app.handle_post(
            "/api/library/save",
            {"title": "Before backup", "text": "Existing local note.\n"},
        )
        self.assertEqual(status, 200, initial)
        backup_path = str(self.root / "backup-test.ogc")
        status, created = self.app.handle_post(
            "/api/backup/create",
            {"path": backup_path, "passphrase": "correct horse battery", "overwrite": True},
        )
        self.assertEqual(status, 200, created)
        self.assertIn("snapshot", created)
        self.assertGreater(created["snapshot"]["files"], 0)
        self.assertTrue(created["snapshot"]["digest"])

        status, report = self.app.handle_get("/api/backup/status")
        self.assertEqual(status, 200, report)
        self.assertEqual(report["status"], "current")
        self.assertFalse(report["changed"])

        # Write a new note after the backup; status must report the change.
        status, saved = self.app.handle_post(
            "/api/library/save",
            {"title": "After backup", "text": "New local note.\n"},
        )
        self.assertEqual(status, 200, saved)
        status, report = self.app.handle_get("/api/backup/status")
        self.assertEqual(status, 200, report)
        self.assertEqual(report["status"], "changed")
        self.assertTrue(report["changed"])
        added = [item if isinstance(item, str) else item.get("path") for item in report["diff"]["added"]]
        self.assertTrue(any("after-backup" in str(name) or "after_backup" in str(name) for name in added), added)

        status, verified = self.app.handle_post(
            "/api/backup/verify",
            {"path": backup_path, "passphrase": "correct horse battery"},
        )
        self.assertEqual(status, 200, verified)
        self.assertTrue(verified["verification"]["verified"])
        self.assertGreater(verified["verification"]["files"], 0)

        status, wrong = self.app.handle_post(
            "/api/backup/verify",
            {"path": backup_path, "passphrase": "wrong password value"},
        )
        self.assertEqual(status, 400, wrong)

    def test_backup_status_keeps_changed_when_list_is_truncated(self) -> None:
        from unittest import mock

        entry = {"section": "library", "path": "notes/first.md", "size": 1, "sha256": "a" * 64}
        previous = {
            "ok": True,
            "digest": "1" * 64,
            "files": 1001,
            "bytes": 1001,
            "entries": [entry],
            "truncated": True,
        }
        current = {
            "ok": True,
            "digest": "2" * 64,
            "files": 1001,
            "bytes": 1001,
            "entries": [entry],
            "truncated": True,
        }
        self.app._record_backup_meta(self.root / "old-backup.ogcb", previous)
        with mock.patch.object(self.app, "_backup_snapshot", return_value=current):
            status, report = self.app.handle_get("/api/backup/status")
        self.assertEqual(status, 200, report)
        self.assertEqual(report["status"], "changed")
        self.assertTrue(report["changed"])
        self.assertTrue(report["diff"].get("truncated"))
        self.assertFalse(report["diff"].get("known"))

    def test_backup_status_marks_legacy_meta_unknown(self) -> None:
        self.app._record_backup_meta(self.root / "old-backup.ogcb", None)
        status, report = self.app.handle_get("/api/backup/status")
        self.assertEqual(status, 200, report)
        self.assertEqual(report["status"], "unknown")
        self.assertFalse(report["changed"])

    def test_backup_status_survives_corrupt_snapshot_counts(self) -> None:
        meta_path = self.app._backup_meta_path()
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        meta_path.write_text(
            json.dumps(
                {
                    "last_backup_at": "2026-01-01T00:00:00Z",
                    "last_backup_name": "old.ogcb",
                    "snapshot": {"entries": [], "files": "bad", "bytes": {}},
                }
            ),
            encoding="utf-8",
        )
        status, report = self.app.handle_get("/api/backup/status")
        self.assertEqual(status, 200, report)
        self.assertTrue(report["ok"])
        self.assertEqual(report["last_backup_at"], "2026-01-01T00:00:00Z")
        self.assertIn(report["status"], ("changed", "current"))

    def test_field_packet_route_and_validation(self) -> None:
        status, packet = self.app.handle_post(
            "/api/field-mode/packet",
            {"title": "Kit packet", "cards": ["water"], "manual_lines": 10},
        )
        self.assertEqual(status, 200, packet)
        self.assertTrue(packet["ok"])
        self.assertEqual(packet["title"], "Kit packet")
        self.assertGreaterEqual(packet["counts"]["cards"], 1)
        self.assertIn("<html", packet["html"].lower())
        self.assertIn("Kit packet", packet["markdown"])

        status, bad = self.app.handle_post(
            "/api/field-mode/packet", {"cards": [], "manual_lines": 0}
        )
        self.assertEqual(status, 400, bad)
        self.assertFalse(bad["ok"])

    def test_manual_remove_creates_restorable_snapshot(self) -> None:
        source = Path(self.tmp.name) / "guide.txt"
        source.write_text("Check the oil level.\nReplace the filter every season.\n", encoding="utf-8")
        status, imported = self.app.handle_post(
            "/api/library/import", {"path": str(source), "title": "Engine guide"}
        )
        self.assertEqual(status, 200, imported)
        manual_id = imported["manual"]["id"]
        status, removed = self.app.handle_post(
            "/api/library/manuals/remove", {"id": manual_id}
        )
        self.assertEqual(status, 200, removed)
        self.assertIn("trash", removed)
        status, trash = self.app.handle_get("/api/trash")
        items = [item for item in trash["items"] if item["kind"] == "manual"]
        self.assertEqual(len(items), 1)
        status, restored = self.app.handle_post(
            "/api/trash/restore", {"id": items[0]["id"]}
        )
        self.assertEqual(status, 200, restored)
        self.assertEqual(restored["kind"], "manual")
        status, library = self.app.handle_get("/api/library")
        titles = [item.get("title") for item in library.get("manuals") or []]
        self.assertIn("Engine guide", titles)


if __name__ == "__main__":
    unittest.main()
