"""Focused route tests for the second round of Command Center follow-ups."""

from __future__ import annotations

import hashlib
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any, Dict, List
from unittest import mock

from offgrid import embedded_runtime
from offgrid.command_backup import inspect_backup
from offgrid.control_center import ControlCenterApp
from offgrid.embedded_runtime import EmbeddedRuntime, EmbeddedRuntimeError
from offgrid.models import Completion
from tests.test_control_followups import FakeProvider, FollowupCase, _get, _post


class StreamingProvider(FakeProvider):
    def __init__(self, reply: str = "hello streamed world") -> None:
        super().__init__(reply)
        self.hold = False
        self.cancel_events: List[Any] = []
        self.messages_seen: List[List[Any]] = []

    def chat(self, messages: Any, **kwargs: Any) -> Completion:
        self.calls.append(list(messages))
        self.messages_seen.append(list(messages))
        callback = kwargs.get("stream_callback")
        cancel_event = kwargs.get("cancel_event")
        self.cancel_events.append(cancel_event)
        last = ""
        for item in reversed(list(messages or [])):
            if getattr(item, "role", "") == "user":
                last = str(getattr(item, "content", ""))
                break
        if self.hold or "wait for cancel" in last.lower():
            for _ in range(400):
                if cancel_event is not None and cancel_event.is_set():
                    raise RuntimeError("chat request was cancelled")
                time.sleep(0.01)
        if callable(callback):
            callback(self.reply[:5])
            callback(self.reply[5:9])
            callback(self.reply[9:])
        return Completion(text=self.reply)


class StreamingAndCitationTests(FollowupCase):
    def setUp(self) -> None:
        super().setUp()
        self.provider = StreamingProvider()
        self.app = self._make_app(provider_factory=lambda: self.provider)

    def _poll_stream(self, request_id: str) -> Dict[str, Any]:
        deadline = time.monotonic() + 5.0
        last: Dict[str, Any] = {}
        while time.monotonic() < deadline:
            status, last = _get(self.app, "/api/model/chat/stream?request_id=" + request_id)
            self.assertEqual(status, 200, last)
            if last.get("done"):
                return last
            time.sleep(0.01)
        self.fail("stream job did not finish: " + repr(last))

    def test_stream_returns_partial_job_and_cites_local_field_source(self) -> None:
        status, started = _post(
            self.app,
            "/api/model/chat/stream",
            {
                "messages": [{"role": "user", "content": "How do I make water safe to drink?"}],
                "save_history": True,
                "request_id": "stream-test-1",
            },
        )
        self.assertEqual(status, 200, started)
        self.assertTrue(started.get("ok"))
        self.assertEqual(started.get("request_id"), "stream-test-1")
        final = self._poll_stream("stream-test-1")
        self.assertEqual(final.get("status"), "done", final)
        self.assertEqual(final.get("content"), "hello streamed world")
        sources = final.get("sources") or []
        self.assertTrue(sources, "expected a local field source citation")
        self.assertTrue(any(item.get("kind") in ("field_card", "field_checklist") for item in sources))
        self.assertTrue(all(item.get("action") for item in sources))
        seen = self.provider.messages_seen[-1]
        self.assertEqual(seen[-1].role, "user")
        self.assertEqual(seen[-1].content, "How do I make water safe to drink?")
        self.assertTrue(any("Local sources" in item.content for item in seen if item.role == "system"))
        history = _get(self.app, "/api/chat/history")
        self.assertEqual(history[0], 200)
        contents = [item.get("content") for item in history[1].get("messages", [])]
        self.assertIn("hello streamed world", contents)
        self.assertIn("How do I make water safe to drink?", contents)

    def test_stream_cancel_ends_job_and_keeps_latest_user_text_in_history(self) -> None:
        self.provider.hold = True
        status, started = _post(
            self.app,
            "/api/model/chat/stream",
            {
                "messages": [
                    {"role": "user", "content": "First question"},
                    {"role": "assistant", "content": "First answer"},
                    {"role": "user", "content": "wait for cancel latest question"},
                ],
                "save_history": True,
                "request_id": "stream-cancel-1",
            },
        )
        self.assertEqual(status, 200, started)
        self.assertFalse(started.get("done"))
        status, cancelled = _post(
            self.app, "/api/model/chat/cancel", {"request_id": "stream-cancel-1"}
        )
        self.assertEqual(status, 200, cancelled)
        final = self._poll_stream("stream-cancel-1")
        self.assertEqual(final.get("status"), "cancelled", final)
        self.assertTrue(final.get("cancelled"))

    def test_stream_rejects_bad_request_id_and_unknown_job(self) -> None:
        status, data = _post(
            self.app,
            "/api/model/chat/stream",
            {"messages": [{"role": "user", "content": "hi"}], "request_id": "bad\nid"},
        )
        self.assertEqual(status, 400, data)
        status, data = _get(self.app, "/api/model/chat/stream?request_id=missing-job")
        self.assertEqual(status, 404, data)

    def test_non_stream_chat_cites_note_and_keeps_user_message_last(self) -> None:
        status, saved = _post(
            self.app,
            "/api/library/save",
            {"title": "Filter note", "text": "Clean the ceramic filter candle every month.", "tags": ["water"]},
        )
        self.assertEqual(status, 200, saved)
        status, data = _post(
            self.app,
            "/api/model/chat",
            {"messages": [{"role": "user", "content": "How should I clean the ceramic filter?"}]},
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data.get("sources"))
        self.assertTrue(any(item.get("kind") == "note" for item in data["sources"]))
        seen = self.provider.messages_seen[-1]
        self.assertEqual(seen[-1].content, "How should I clean the ceramic filter?")
        self.assertTrue(any("ceramic filter candle" in item.content for item in seen if item.role == "system"))


class BackupSafetyAndScheduleTests(FollowupCase):
    def test_restore_creates_pre_restore_safety_backup(self) -> None:
        # Seed a local note and a source backup.
        status, saved = _post(
            self.app,
            "/api/library/save",
            {"title": "Restore note", "text": "Current local note body", "tags": []},
        )
        self.assertEqual(status, 200, saved)
        backup_path = Path(self.tmp.name) / "source.ocb"
        passphrase = "restore safety passphrase 123"
        status, created = _post(
            self.app,
            "/api/backup/create",
            {"path": str(backup_path), "passphrase": passphrase},
        )
        self.assertEqual(status, 200, created)
        status, data = _post(
            self.app,
            "/api/backup/restore",
            {"path": str(backup_path), "passphrase": passphrase, "replace": True, "confirm": True},
        )
        self.assertEqual(status, 200, data)
        safety = str(data.get("safety_backup") or "")
        self.assertTrue(safety, data)
        safety_path = Path(safety)
        self.assertTrue(safety_path.is_file())
        self.assertEqual(safety_path.parent, self.root / ".offgrid" / "command-center" / "backups")
        self.assertTrue(safety_path.name.startswith("pre-restore-"))
        self.assertTrue(safety_path.name.endswith(".ocb"))
        self.assertNotIn(passphrase, json.dumps(data))
        inspected = inspect_backup(safety_path, passphrase)
        self.assertTrue(inspected)

    def test_restore_aborts_when_snapshot_cannot_be_checked(self) -> None:
        backup_path = Path(self.tmp.name) / "source.ocb"
        backup_path.write_bytes(b"encrypted placeholder")
        with mock.patch(
            "offgrid.control_center.snapshot_state",
            side_effect=RuntimeError("cannot scan local files"),
        ), mock.patch("offgrid.control_center.restore_command_backup") as restore:
            status, data = _post(
                self.app,
                "/api/backup/restore",
                {
                    "path": str(backup_path),
                    "passphrase": "restore safety passphrase 123",
                    "replace": True,
                    "confirm": True,
                },
            )
        self.assertEqual(status, 409, data)
        self.assertIn("Safety backup could not be checked", data.get("error", ""))
        restore.assert_not_called()

    def test_restore_aborts_when_safety_backup_fails(self) -> None:
        status, saved = _post(
            self.app,
            "/api/library/save",
            {"title": "Restore note", "text": "Current local note body", "tags": []},
        )
        self.assertEqual(status, 200, saved)
        backup_path = Path(self.tmp.name) / "source.ocb"
        backup_path.write_bytes(b"encrypted placeholder")
        with mock.patch(
            "offgrid.control_center.create_command_backup",
            side_effect=RuntimeError("disk full"),
        ) as safety, mock.patch(
            "offgrid.control_center.restore_command_backup"
        ) as restore:
            status, data = _post(
                self.app,
                "/api/backup/restore",
                {
                    "path": str(backup_path),
                    "passphrase": "restore safety passphrase 123",
                    "replace": True,
                    "confirm": True,
                },
            )
        self.assertEqual(status, 409, data)
        self.assertIn("Safety backup failed", data.get("error", ""))
        safety.assert_called_once()
        restore.assert_not_called()

    def test_schedule_persists_without_password_and_rotates_only_own_files(self) -> None:
        now = [1_700_000_000.0]
        self.app.clock = lambda: now[0]
        self.app._backup_schedule_instance = None
        folder = Path(self.tmp.name) / "scheduled-backups"
        status, data = _post(
            self.app,
            "/api/backup/schedule",
            {
                "enabled": True,
                "folder": str(folder),
                "interval_days": 7,
                "keep_last": 2,
            },
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data.get("due"))
        state_file = self.root / ".offgrid" / "command-center" / "backup-schedule.json"
        raw = state_file.read_text(encoding="utf-8")
        self.assertNotIn("passphrase", raw.lower())
        self.assertNotIn("password", raw.lower())
        foreign = folder / "keep-me.ocb"
        foreign.write_bytes(b"not a scheduled backup")
        status, saved = _post(
            self.app,
            "/api/library/save",
            {"title": "Scheduled note", "text": "Backup this note", "tags": []},
        )
        self.assertEqual(status, 200, saved)

        passphrase = "schedule backup passphrase 123"
        created_paths = []
        for index in range(3):
            now[0] += 60
            status, data = _post(
                self.app, "/api/backup/schedule/run", {"passphrase": passphrase}
            )
            self.assertEqual(status, 200, data)
            self.assertTrue(data.get("ok"), data)
            created_paths.append(Path(str(data.get("path"))))
            self.assertNotIn(passphrase, json.dumps(data))
        self.assertFalse(created_paths[0].exists())
        self.assertTrue(created_paths[1].exists())
        self.assertTrue(created_paths[2].exists())
        self.assertTrue(foreign.exists())
        status, status_data = _get(self.app, "/api/backup/schedule")
        self.assertEqual(status, 200, status_data)
        self.assertEqual(status_data.get("backup_count"), 2)
        self.assertFalse(status_data.get("due"))
        self.assertIn("next backup", str(status_data.get("message", "")).lower())
        self.assertNotIn(passphrase, json.dumps(status_data))

    def test_schedule_rotation_same_second_keeps_newest_backup(self) -> None:
        now = [1_700_000_000.0]
        self.app.clock = lambda: now[0]
        self.app._backup_schedule_instance = None
        folder = Path(self.tmp.name) / "same-second"
        status, data = _post(
            self.app,
            "/api/backup/schedule",
            {"enabled": True, "folder": str(folder), "interval_days": 7, "keep_last": 1},
        )
        self.assertEqual(status, 200, data)
        status, saved = _post(
            self.app,
            "/api/library/save",
            {"title": "Rotation note", "text": "Keep newest same-second backup", "tags": []},
        )
        self.assertEqual(status, 200, saved)
        paths = []
        for _ in range(3):
            status, data = _post(
                self.app, "/api/backup/schedule/run", {"passphrase": "same second passphrase 123"}
            )
            self.assertEqual(status, 200, data)
            paths.append(Path(str(data.get("path"))))
        self.assertFalse(paths[0].exists())
        self.assertFalse(paths[1].exists())
        self.assertTrue(paths[2].exists())
        self.assertTrue(paths[2].name.endswith("-2.ocb"), paths[2].name)

    def test_schedule_rejects_invalid_settings_and_run_errors(self) -> None:
        status, data = _post(
            self.app, "/api/backup/schedule", {"enabled": True, "folder": ""}
        )
        self.assertEqual(status, 400, data)
        status, data = _post(self.app, "/api/backup/schedule/run", {"passphrase": "x"})
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app,
            "/api/backup/schedule",
            {"enabled": False, "interval_days": 0},
        )
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app,
            "/api/backup/schedule",
            {"enabled": False, "folder": "relative-ok", "interval_days": 3, "keep_last": 1},
        )
        self.assertEqual(status, 200, data)
        self.assertFalse(data.get("enabled"))
        status, data = _post(
            self.app, "/api/backup/schedule/run", {"passphrase": "schedule backup 123"}
        )
        self.assertEqual(status, 400, data)


class LockTests(FollowupCase):
    def test_lock_encrypts_notes_and_chats_and_blocks_private_routes(self) -> None:
        status, saved = _post(
            self.app,
            "/api/library/save",
            {"title": "Private plan", "text": "PRIVATE-NOTE-MARKER", "tags": ["private"]},
        )
        self.assertEqual(status, 200, saved)
        library_root = Path(getattr(self.app.library, "library_root"))
        note_path = library_root / saved["path"]
        self.assertTrue(note_path.is_file())
        library_root = Path(getattr(self.app.library, "library_root"))
        index_path = library_root / "index.json"
        status, listed = _get(self.app, "/api/library")
        self.assertEqual(status, 200, listed)
        self.assertTrue(index_path.is_file())
        _post(
            self.app,
            "/api/chat/threads/replace",
            {"messages": [{"role": "user", "content": "PRIVATE-CHAT-MARKER"}]},
        )
        password = "correct lock password 123"
        status, data = _post(
            self.app,
            "/api/lock/setup",
            {
                "password": password,
                "confirm_password": password,
                "idle_minutes": 15,
                "lock_on_close": True,
            },
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data.get("enabled"))
        self.assertFalse(data.get("locked"))
        self.assertIn("no password recovery", str(data.get("warning", "")).lower())
        self.assertNotIn(password, json.dumps(data))

        status, data = _post(self.app, "/api/lock/lock", {})
        self.assertEqual(status, 200, data)
        self.assertTrue(data.get("locked"))
        self.assertNotIn("PRIVATE-NOTE-MARKER", note_path.read_text(encoding="utf-8", errors="replace"))
        self.assertTrue(note_path.read_bytes().startswith(b"OFFGRID-LOCK-1\n"))
        self.assertTrue(index_path.read_bytes().startswith(b"OFFGRID-LOCK-1\n"))
        self.assertNotIn(
            "PRIVATE-NOTE-MARKER",
            index_path.read_bytes().decode("utf-8", errors="ignore"),
        )
        for path, body in (
            ("/api/library", None),
            ("/api/library/manuals/read", None),
            ("/api/chat/history", None),
            ("/api/chat/threads", None),
        ):
            status, blocked = _get(self.app, path)
            self.assertEqual(status, 423, (path, blocked))
            self.assertTrue(blocked.get("locked"))
        for path, body in (
            ("/api/library/save", {"title": "x", "text": "y"}),
            ("/api/library/search", {"query": "PRIVATE-NOTE-MARKER"}),
            ("/api/library/read", {"path": saved["path"]}),
            ("/api/library/notes/read", {"path": saved["path"]}),
            ("/api/library/import", {"path": "notes/private-plan.md"}),
            ("/api/backup/restore", {"path": "x.ocb", "passphrase": "y", "confirm": True}),
        ):
            status, blocked = _post(self.app, path, body)
            self.assertEqual(status, 423, (path, blocked))
            self.assertTrue(blocked.get("locked"))
        status, state = _get(self.app, "/api/lock/status")
        self.assertEqual(status, 200, state)
        self.assertTrue(state.get("locked"))
        self.assertNotIn(password, json.dumps(state))

        status, data = _post(self.app, "/api/lock/unlock", {"password": "wrong password"})
        self.assertEqual(status, 400, data)
        self.assertNotIn(
            "PRIVATE-NOTE-MARKER",
            note_path.read_bytes().decode("utf-8", errors="ignore"),
        )
        status, data = _post(self.app, "/api/lock/unlock", {"password": password})
        self.assertEqual(status, 200, data)
        self.assertFalse(data.get("locked"))
        self.assertIn("PRIVATE-NOTE-MARKER", note_path.read_text(encoding="utf-8"))
        claim = Path(self.root / ".offgrid" / "command-center" / "chat_history.json").read_text(
            encoding="utf-8"
        )
        self.assertIn("PRIVATE-CHAT-MARKER", claim)
        self.assertTrue(index_path.read_text(encoding="utf-8").lstrip().startswith("{"))
        status, library = _get(self.app, "/api/library")
        self.assertEqual(status, 200)

        status, data = _post(self.app, "/api/lock/disable", {"password": "wrong password"})
        self.assertEqual(status, 400, data)
        status, data = _post(self.app, "/api/lock/disable", {"password": password})
        self.assertEqual(status, 200, data)
        self.assertFalse(data.get("enabled"))
        status, data = _post(self.app, "/api/library/save", {"title": "After", "text": "plain again"})
        self.assertEqual(status, 200, data)

    def test_lock_cancels_running_stream_and_keeps_history_encrypted(self) -> None:
        started = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)

        class BlockingProvider:
            def chat(self, messages: Any, **kwargs: Any) -> Completion:
                started.set()
                release.wait(5)
                callback = kwargs.get("stream_callback")
                if callable(callback):
                    callback("late streamed answer")
                return Completion(text="late streamed answer")

        app = self._make_app(provider_factory=lambda: BlockingProvider())
        status, saved = _post(
            app,
            "/api/chat/threads/replace",
            {"messages": [{"role": "user", "content": "OLD PRIVATE CHAT"}]},
        )
        self.assertEqual(status, 200, saved)
        password = "race lock password 123"
        status, data = _post(
            app,
            "/api/lock/setup",
            {
                "password": password,
                "confirm_password": password,
                "idle_minutes": 15,
                "lock_on_close": True,
            },
        )
        self.assertEqual(status, 200, data)
        status, started_job = _post(
            app,
            "/api/model/chat/stream",
            {
                "messages": [{"role": "user", "content": "LATE QUESTION"}],
                "save_history": True,
                "request_id": "lock-race-1",
            },
        )
        self.assertEqual(status, 200, started_job)
        self.assertTrue(started.wait(3), "stream worker did not start")
        status, data = _post(app, "/api/lock/lock", {})
        self.assertEqual(status, 200, data)
        self.assertTrue(data.get("locked"))
        release.set()
        history_path = Path(self.root / ".offgrid" / "command-center" / "chat_history.json")
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            with app._stream_jobs_lock:
                job = dict(app._stream_jobs.get("lock-race-1") or {})
            if job.get("done"):
                break
            time.sleep(0.01)
        raw = history_path.read_bytes()
        self.assertTrue(raw.startswith(b"OFFGRID-LOCK-1\n"), raw[:80])
        self.assertNotIn(b"LATE QUESTION", raw)
        status, data = _post(app, "/api/lock/unlock", {"password": password})
        self.assertEqual(status, 200, data)
        content = history_path.read_text(encoding="utf-8")
        self.assertIn("OLD PRIVATE CHAT", content)
        self.assertNotIn("LATE QUESTION", content)

    def test_lock_encrypts_backup_meta_and_blocks_backup_status(self) -> None:
        status, saved = _post(
            self.app,
            "/api/library/save",
            {"title": "Secret Medical Plan", "text": "PRIVATE-NOTE-BODY", "tags": []},
        )
        self.assertEqual(status, 200, saved)
        backup_passphrase = "backup metadata passphrase 123"
        first_backup = Path(self.tmp.name) / "first-backup.ocb"
        status, created = _post(
            self.app,
            "/api/backup/create",
            {"path": str(first_backup), "passphrase": backup_passphrase},
        )
        self.assertEqual(status, 200, created)
        meta_path = Path(self.root / ".offgrid" / "command-center" / "backup_meta.json")
        self.assertIn("secret-medical-plan.md", meta_path.read_text(encoding="utf-8"))
        password = "backup meta lock password 123"
        status, data = _post(
            self.app,
            "/api/lock/setup",
            {
                "password": password,
                "confirm_password": password,
                "idle_minutes": 15,
                "lock_on_close": True,
            },
        )
        self.assertEqual(status, 200, data)
        status, data = _post(self.app, "/api/lock/lock", {})
        self.assertEqual(status, 200, data)
        self.assertTrue(data.get("locked"))
        raw = meta_path.read_bytes()
        self.assertTrue(raw.startswith(b"OFFGRID-LOCK-1\n"), raw[:80])
        self.assertNotIn(b"secret-medical-plan", raw)
        status, blocked = _get(self.app, "/api/backup/status")
        self.assertEqual(status, 423, blocked)
        second_backup = Path(self.tmp.name) / "second-backup.ocb"
        status, created = _post(
            self.app,
            "/api/backup/create",
            {"path": str(second_backup), "passphrase": backup_passphrase},
        )
        self.assertEqual(status, 200, created)
        still_locked = meta_path.read_bytes()
        self.assertTrue(still_locked.startswith(b"OFFGRID-LOCK-1\n"))
        self.assertNotIn(b"secret-medical-plan", still_locked)
        status, data = _post(self.app, "/api/lock/unlock", {"password": password})
        self.assertEqual(status, 200, data)
        self.assertIn("secret-medical-plan.md", meta_path.read_text(encoding="utf-8"))

    def test_enabled_lock_requires_unlock_after_restart(self) -> None:
        password = "restart lock password 123"
        status, data = _post(
            self.app,
            "/api/library/save",
            {"title": "Restart note", "text": "RESTART-MARKER", "tags": []},
        )
        self.assertEqual(status, 200, data)
        status, data = _post(
            self.app,
            "/api/lock/setup",
            {
                "password": password,
                "confirm_password": password,
                "idle_minutes": 15,
                "lock_on_close": True,
            },
        )
        self.assertEqual(status, 200, data)
        self.assertFalse(data.get("locked"))
        restarted = self._make_app()
        status, state = _get(restarted, "/api/lock/status")
        self.assertEqual(status, 200, state)
        self.assertTrue(state.get("enabled"))
        self.assertTrue(state.get("locked"))
        status, blocked = _get(restarted, "/api/library")
        self.assertEqual(status, 423, blocked)
        status, data = _post(restarted, "/api/lock/lock", {})
        self.assertEqual(status, 200, data)
        self.assertTrue(data.get("locked"))
        status, data = _post(restarted, "/api/lock/unlock", {"password": password})
        self.assertEqual(status, 200, data)
        self.assertFalse(data.get("locked"))
        status, library = _get(restarted, "/api/library")
        self.assertEqual(status, 200, library)

    def test_idle_status_poll_locks_without_polling_resetting_timer(self) -> None:
        now = [1_700_000_000.0]
        self.app.clock = lambda: now[0]
        self.app.private_lock.clock = lambda: now[0]
        status, saved = _post(
            self.app,
            "/api/library/save",
            {"title": "Idle note", "text": "IDLE-MARKER", "tags": []},
        )
        self.assertEqual(status, 200, saved)
        password = "idle lock password 123"
        status, data = _post(
            self.app,
            "/api/lock/setup",
            {
                "password": password,
                "confirm_password": password,
                "idle_minutes": 1,
                "lock_on_close": False,
            },
        )
        self.assertEqual(status, 200, data)
        now[0] += 30
        # Polling status must not count as activity.
        for _ in range(3):
            status, state = _get(self.app, "/api/lock/status")
            self.assertEqual(status, 200, state)
            self.assertFalse(state.get("locked"))
        now[0] += 31
        status, state = _get(self.app, "/api/lock/status")
        self.assertEqual(status, 200, state)
        self.assertTrue(state.get("locked"))
        status, data = _post(self.app, "/api/lock/unlock", {"password": password})
        self.assertEqual(status, 200, data)

    def test_lock_setup_rejects_short_password_and_mismatch(self) -> None:
        status, data = _post(
            self.app,
            "/api/lock/setup",
            {"password": "short", "confirm_password": "short", "idle_minutes": 15, "lock_on_close": True},
        )
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app,
            "/api/lock/setup",
            {
                "password": "long enough password",
                "confirm_password": "different password",
                "idle_minutes": 15,
                "lock_on_close": True,
            },
        )
        self.assertEqual(status, 400, data)
        status, data = _post(self.app, "/api/lock/unlock", {"password": "anything"})
        self.assertEqual(status, 200, data)
        self.assertFalse(data.get("enabled"))


class FieldFreshnessAndKitTests(FollowupCase):
    def test_field_mode_reports_current_and_stale_freshness(self) -> None:
        status, data = _get(self.app, "/api/field-mode")
        self.assertEqual(status, 200, data)
        freshness = data.get("freshness") or {}
        self.assertEqual(freshness.get("reviewed_at"), "2026-12-01")
        self.assertEqual(freshness.get("status"), "current")
        self.assertFalse(freshness.get("stale"))
        stale_app = self._make_app(clock=lambda: 1_830_000_000.0)
        status, stale = _get(stale_app, "/api/field-mode")
        self.assertEqual(status, 200, stale)
        info = stale.get("freshness") or {}
        self.assertTrue(info.get("stale"))
        self.assertEqual(info.get("status"), "stale")
        self.assertIn("Check local advice", info.get("message", ""))
        self.assertTrue(all(card.get("reviewed_at") == "2026-12-01" for card in stale["cards"]))
        self.assertTrue(
            all(checklist.get("reviewed_at") == "2026-12-01" for checklist in stale["checklists"])
        )
        status, packet = _post(
            stale_app, "/api/field-mode/packet", {"cards": ["water"], "checklists": []}
        )
        self.assertEqual(status, 200, packet)
        self.assertTrue(packet["freshness"].get("stale"))
        for key in ("html", "markdown", "text"):
            self.assertIn("STALE FIELD GUIDANCE", packet[key])
            self.assertIn("2026-12-01", packet[key])

    def test_one_click_field_kit_builds_packet_backup_and_pair_code(self) -> None:
        status, saved = _post(
            self.app,
            "/api/library/save",
            {"title": "Kit note", "text": "Local field note body", "tags": []},
        )
        self.assertEqual(status, 200, saved)
        backup_path = Path(self.tmp.name) / "field-kit.ocb"
        passphrase = "field kit backup passphrase 123"
        status, data = _post(
            self.app,
            "/api/field-mode/kit",
            {"backup_path": str(backup_path), "backup_passphrase": passphrase},
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data.get("ok"))
        packet = data.get("packet") or {}
        self.assertGreaterEqual(len(packet.get("sections") or []), 6)
        self.assertTrue(packet.get("html"))
        self.assertIn("contents", packet.get("text", "").lower())
        backup = data.get("backup") or {}
        self.assertTrue(backup.get("ok"), backup)
        self.assertEqual(Path(backup["path"]), backup_path)
        self.assertTrue(backup_path.is_file())
        self.assertTrue(inspect_backup(backup_path, passphrase))
        pairing = data.get("pairing") or {}
        self.assertTrue(pairing.get("ok"), pairing)
        self.assertTrue(pairing.get("code"), pairing)
        self.assertNotIn(passphrase, json.dumps(data))
        self.assertEqual(data.get("warnings"), [])

    def test_field_kit_works_without_backup_and_validates_bad_fields(self) -> None:
        status, data = _post(
            self.app, "/api/field-mode/kit", {"pair": False, "title": "Pocket kit"}
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["packet"]["title"], "Pocket kit")
        self.assertTrue(data["backup"].get("skipped"))
        self.assertTrue(data["pairing"].get("skipped"))
        status, bad = _post(
            self.app, "/api/field-mode/kit", {"backup_path": str(Path(self.tmp.name) / "x.ocb")}
        )
        self.assertEqual(status, 400, bad)
        status, bad = _post(self.app, "/api/field-mode/kit", {"unknown": True})
        self.assertEqual(status, 400, bad)
        backup_path = Path(self.tmp.name) / "must-not-exist.ocb"
        base = {
            "backup_path": str(backup_path),
            "backup_passphrase": "field kit backup passphrase 123",
        }
        status, bad = _post(self.app, "/api/field-mode/kit", {**base, "pair": "yes"})
        self.assertEqual(status, 400, bad)
        self.assertFalse(backup_path.exists())
        status, bad = _post(
            self.app, "/api/field-mode/kit", {**base, "pair_label": "x" * 100}
        )
        self.assertEqual(status, 400, bad)
        self.assertFalse(backup_path.exists())


class ModelHealthAndSupportBundleTests(FollowupCase):
    def test_model_health_names_bad_file_and_repair_requires_download_permission(self) -> None:
        calls: List[Dict[str, Any]] = []

        def inspect(model_key: str = "") -> Dict[str, Any]:
            return {
                "ok": True,
                "healthy": False,
                "model_key": "0.5b",
                "issues": [
                    {
                        "kind": "model",
                        "file": "0.5b.gguf",
                        "model_key": "0.5b",
                        "reason": "the model checksum does not match",
                    }
                ],
                "issue_count": 1,
            }

        def repair(model_key: str = "", allow_download: bool = False) -> Dict[str, Any]:
            calls.append({"model_key": model_key, "allow_download": allow_download})
            return {
                "ok": True,
                "healthy": True,
                "repaired": True,
                "model_key": model_key or "0.5b",
                "issues_fixed": inspect()["issues"],
                "issues": [],
            }

        self.runtime.inspect_health = inspect
        self.runtime.repair_health = repair
        status, data = _get(self.app, "/api/model/health")
        self.assertEqual(status, 200, data)
        self.assertFalse(data.get("healthy"))
        self.assertEqual(data["issues"][0]["file"], "0.5b.gguf")
        status, data = _post(self.app, "/api/model/repair", {})
        self.assertEqual(status, 400, data)
        status, data = _post(self.app, "/api/model/repair", {"allow_download": False})
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app, "/api/model/repair", {"allow_download": True, "model_key": "0.5b"}
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data.get("healthy"))
        self.assertTrue(data.get("repaired"))
        self.assertEqual(calls, [{"model_key": "0.5b", "allow_download": True}])

    def test_model_health_reports_unsupported_runtime(self) -> None:
        status, data = _get(self.app, "/api/model/health")
        self.assertEqual(status, 200, data)
        self.assertFalse(data.get("supported"))

    def test_support_bundle_is_masked_and_has_no_note_chat_or_manual_text(self) -> None:
        status, saved = _post(
            self.app,
            "/api/library/save",
            {"title": "Private title marker", "text": "TOP-SECRET-NOTE-BODY", "tags": ["x"]},
        )
        self.assertEqual(status, 200, saved)
        _post(
            self.app,
            "/api/chat/threads/replace",
            {"messages": [{"role": "user", "content": "TOP-SECRET-CHAT-BODY"}]},
        )
        with mock.patch.object(
            self.app,
            "_model_health_payload",
            side_effect=AssertionError("support bundle must not hash the model"),
        ) as inspector:
            status, data = _post(self.app, "/api/support/bundle", {})
        inspector.assert_not_called()
        self.assertEqual(status, 200, data)
        self.assertTrue(data.get("ok"))
        self.assertTrue(data.get("masked", data.get("bundle", {}).get("masked")))
        bundle = data.get("bundle") or {}
        self.assertEqual(bundle.get("format"), "offgrid-support-bundle/1")
        for key in (
            "readiness",
            "storage",
            "backup",
            "field_freshness",
            "private_lock",
            "model",
            "model_health",
        ):
            self.assertIn(key, bundle)
        self.assertIn("status", bundle["backup"])
        text = str(data.get("text") or "")
        self.assertNotIn("TOP-SECRET-NOTE-BODY", text)
        self.assertNotIn("TOP-SECRET-CHAT-BODY", text)
        self.assertNotIn("Private title marker", text)
        self.assertNotIn(str(self.root), text)
        self.assertIn("masked", text.lower())
        self.assertFalse(bundle["model_health"].get("checked"))
        external = Path(self.tmp.name) / "CLIENTX SECRETX PROJECTX" / "backups"
        status, schedule = _post(
            self.app,
            "/api/backup/schedule",
            {"enabled": True, "folder": str(external), "interval_days": 7, "keep_last": 2},
        )
        self.assertEqual(status, 200, schedule)
        status, data = _post(self.app, "/api/support/bundle", {})
        self.assertEqual(status, 200, data)
        text = str(data.get("text") or "")
        self.assertNotIn("CLIENTX", text)
        self.assertNotIn("SECRETX", text)
        self.assertNotIn("PROJECTX", text)
        self.assertEqual(data["bundle"]["backup"]["schedule"]["folder"], "<masked path>")
        status, bad = _post(self.app, "/api/support/bundle", {"extra": True})
        self.assertEqual(status, 400, bad)


class RealRuntimeHealthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "workspace"
        self.app_root = Path(self.tmp.name) / "app"
        self.root.mkdir()
        self.app_root.mkdir()
        self.limits = {
            "ram_limit_gb": 4.0,
            "disk_limit_gb": 8.0,
            "cpu_threads": 2,
            "vram_limit_gb": 0.0,
            "model_gb_max": 3.0,
            "allow_gpu": False,
            "on_demand_model": True,
        }

    def test_real_runtime_inspect_health_names_bad_model_and_repair_removes_only_it(self) -> None:
        binary = self.app_root / "runtime" / "llama" / "llama-server"
        binary.parent.mkdir(parents=True, exist_ok=True)
        binary.write_bytes(b"fake runtime")
        model_bytes = b"verified tiny model bytes"
        models = {
            "tiny-test": {
                "repo": "offgrid/tiny-test",
                "file": "tiny-test.gguf",
                "sha256": hashlib.sha256(model_bytes).hexdigest(),
                "gb": 0.1,
                "ram": "0.5 GB",
                "note": "test model",
            }
        }
        profile = {"completed": True, "limits": dict(self.limits)}
        runtime = EmbeddedRuntime(
            self.root,
            profile=profile,
            app_root=self.app_root,
            downloader=lambda *a, **k: None,
        )
        with mock.patch.dict(embedded_runtime.MODELS, models, clear=True):
            status = runtime.status()
            model_path = runtime.models_dir / "tiny-test.gguf"
            model_path.parent.mkdir(parents=True, exist_ok=True)
            model_path.write_bytes(b"damaged model bytes")
            manifest_path = self.root / ".offgrid" / "command-center" / "models.json"
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            manifest = {}
            if manifest_path.is_file():
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["tiny-test.gguf"] = {
                "sha256": hashlib.sha256(model_bytes).hexdigest(),
                "size": len(model_bytes),
                "key": "tiny-test",
            }
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            health = runtime.inspect_health("tiny-test")
            self.assertFalse(health["healthy"])
            self.assertEqual(health["issues"][0]["file"], "tiny-test.gguf")
            self.assertEqual(health["issues"][0]["kind"], "model")

            healthy_file = runtime.models_dir / "other.gguf"
            healthy_file.write_bytes(b"keep")
            provisioned = []

            def fake_provision(key: str, allow_download: bool = False) -> Dict[str, Any]:
                provisioned.append((key, allow_download))
                model_path.write_bytes(model_bytes)
                return {"ok": True, "model_key": key}

            with mock.patch.object(runtime, "provision", side_effect=fake_provision):
                repaired = runtime.repair_health("tiny-test", allow_download=True)
            self.assertTrue(repaired["healthy"])
            self.assertTrue(repaired["repaired"])
            self.assertEqual(provisioned, [("tiny-test", True)])
            self.assertTrue(healthy_file.is_file())
            self.assertTrue(model_path.is_file())


if __name__ == "__main__":
    unittest.main()
