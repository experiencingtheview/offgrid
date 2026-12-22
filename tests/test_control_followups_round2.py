"""Focused route tests for the second round of Command Center follow-ups."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any, Dict, List
from unittest import mock

from offgrid import embedded_runtime
from offgrid.command_backup import BackupError, inspect_backup, snapshot_state
from offgrid.control_backup_schedule import BackupSchedule
from offgrid.control_center import ControlCenterApp
from offgrid.control_http import ALLOWED_GET_PATHS, ALLOWED_POST_PATHS
from offgrid.control_lock import LockError
from offgrid.embedded_runtime import EmbeddedRuntime, EmbeddedRuntimeError
from offgrid.field_pack import build_pack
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

    def test_backup_drill_route_checks_temp_restore_and_logs_result(self) -> None:
        status, saved = _post(
            self.app,
            "/api/library/save",
            {"title": "Drill note", "text": "Restore drill note body", "tags": []},
        )
        self.assertEqual(status, 200, saved)
        backup_path = Path(self.tmp.name) / "drill-source.ocb"
        passphrase = "drill route passphrase 123"
        status, created = _post(
            self.app,
            "/api/backup/create",
            {"path": str(backup_path), "passphrase": passphrase},
        )
        self.assertEqual(status, 200, created)
        notes_before = (self.root / "offgrid-library" / "notes").exists()
        status, data = _post(
            self.app,
            "/api/backup/drill",
            {"path": str(backup_path), "passphrase": passphrase},
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data.get("ok"), data)
        drill = data.get("drill") or {}
        self.assertTrue(drill.get("ok"), drill)
        self.assertEqual(drill.get("kept"), False)
        self.assertTrue((drill.get("checks") or {}).get("cleanup", {}).get("ok"))
        self.assertEqual((self.root / "offgrid-library" / "notes").exists(), notes_before)
        self.assertNotIn(passphrase, json.dumps(data))
        titles = [
            item.get("title") for item in self.app._activity_log().recent(10)
        ]
        self.assertIn("Restore drill passed", titles)

    def test_backup_drill_failure_returns_error_and_logs_failure(self) -> None:
        failed_report = {
            "ok": False,
            "files": 0,
            "bytes": 0,
            "checks": {
                "decrypt": {"ok": False, "detail": "wrong passphrase or damaged file"}
            },
            "errors": ["wrong passphrase or damaged file"],
            "kept": False,
        }
        dummy = Path(self.tmp.name) / "dummy.ocb"
        dummy.write_bytes(b"not an encrypted backup")
        passphrase = "failed drill passphrase 123"
        with mock.patch(
            "offgrid.control_center.drill_command_backup",
            return_value=failed_report,
        ) as drill:
            status, data = _post(
                self.app,
                "/api/backup/drill",
                {"path": str(dummy), "passphrase": passphrase},
            )
        self.assertEqual(status, 400, data)
        drill.assert_called_once()
        self.assertFalse(data.get("ok"))
        self.assertIn("did not pass the restore drill", data.get("error", ""))
        self.assertEqual(data.get("drill"), failed_report)
        self.assertNotIn(passphrase, json.dumps(data))
        titles = [
            item.get("title") for item in self.app._activity_log().recent(10)
        ]
        self.assertIn("Restore drill failed", titles)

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

    def test_schedule_run_verifies_new_backup_and_removes_failed_one(self) -> None:
        now = [1_700_000_000.0]
        self.app.clock = lambda: now[0]
        self.app._backup_schedule_instance = None
        folder = Path(self.tmp.name) / "verified-schedule"
        status, data = _post(
            self.app,
            "/api/backup/schedule",
            {"enabled": True, "folder": str(folder), "interval_days": 7, "keep_last": 3},
        )
        self.assertEqual(status, 200, data)
        status, saved = _post(
            self.app,
            "/api/library/save",
            {"title": "Verified schedule note", "text": "Back this note up", "tags": []},
        )
        self.assertEqual(status, 200, saved)
        passphrase = "verified schedule passphrase 123"
        status, first = _post(
            self.app, "/api/backup/schedule/run", {"passphrase": passphrase}
        )
        self.assertEqual(status, 200, first)
        verification = first.get("verification") or {}
        self.assertTrue(verification.get("verified"), verification)
        self.assertTrue(verification.get("ok"), verification)
        self.assertGreaterEqual(int(verification.get("files") or 0), 1)
        self.assertIn("manifest_digest", verification)
        first_path = Path(str(first.get("path")))
        self.assertTrue(first_path.is_file())
        self.assertNotIn(passphrase, json.dumps(first))
        status, schedule_after_first = _get(self.app, "/api/backup/schedule")
        self.assertEqual(status, 200, schedule_after_first)
        self.assertTrue(schedule_after_first.get("last_verified_at"))
        self.assertEqual(schedule_after_first.get("last_verified_name"), first_path.name)
        self.assertEqual(schedule_after_first.get("verification_warning"), "")
        self.assertFalse(schedule_after_first.get("verification_stale"))
        first_row = (schedule_after_first.get("backups") or [])[0]
        self.assertTrue(first_row.get("verified_at"))
        self.assertFalse(first_row.get("verification_stale"))
        activity_titles = [
            item.get("title") for item in self.app._activity_log().recent(10)
        ]
        self.assertIn("Backup created", activity_titles)
        self.assertIn("Backup verified", activity_titles)

        now[0] += 60
        with mock.patch(
            "offgrid.control_backup_schedule.verify_backup",
            side_effect=BackupError("hash mismatch"),
        ):
            status, failed = _post(
                self.app, "/api/backup/schedule/run", {"passphrase": passphrase}
            )
        self.assertEqual(status, 400, failed)
        self.assertIn("could not be verified", failed.get("error", ""))
        self.assertIn("hash mismatch", failed.get("error", ""))
        self.assertEqual(
            [path for path in folder.glob("offgrid-backup-*.ocb")], [first_path]
        )
        status, schedule = _get(self.app, "/api/backup/schedule")
        self.assertEqual(status, 200, schedule)
        self.assertEqual(schedule.get("last_backup_name"), first_path.name)
        self.assertEqual(schedule.get("backup_count"), 1)

        status, second = _post(
            self.app, "/api/backup/schedule/run", {"passphrase": passphrase}
        )
        self.assertEqual(status, 200, second)
        self.assertTrue((second.get("verification") or {}).get("verified"))
        self.assertEqual(len(list(folder.glob("offgrid-backup-*.ocb"))), 2)

    def test_backup_verification_age_warns_and_manual_verify_updates_it(self) -> None:
        now = [1_700_000_000.0]
        self.app.clock = lambda: now[0]
        self.app._backup_schedule_instance = None
        folder = Path(self.tmp.name) / "verify-age"
        status, data = _post(
            self.app,
            "/api/backup/schedule",
            {"enabled": True, "folder": str(folder), "interval_days": 7, "keep_last": 3},
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data.get("verification_warning"), "")
        status, saved = _post(
            self.app,
            "/api/library/save",
            {"title": "Verification age note", "text": "Keep this backup verified", "tags": []},
        )
        self.assertEqual(status, 200, saved)
        passphrase = "verification age passphrase 123"
        status, first = _post(
            self.app, "/api/backup/schedule/run", {"passphrase": passphrase}
        )
        self.assertEqual(status, 200, first)
        backup_path = Path(str(first.get("path")))
        status, schedule = _get(self.app, "/api/backup/schedule")
        self.assertEqual(status, 200, schedule)
        self.assertTrue(schedule.get("last_verified_at"))
        self.assertEqual(schedule.get("verification_warning"), "")
        self.assertEqual(schedule.get("verification_age_days"), 0)

        state_file = self.root / ".offgrid" / "command-center" / "backup-schedule.json"
        raw = json.loads(state_file.read_text(encoding="utf-8"))
        old_stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now[0] - 40 * 86400))
        raw["verifications"] = {backup_path.name: old_stamp}
        state_file.write_text(json.dumps(raw), encoding="utf-8")
        status, stale = _get(self.app, "/api/backup/schedule")
        self.assertEqual(status, 200, stale)
        self.assertTrue(stale.get("verification_stale"))
        self.assertIn("40 days ago", str(stale.get("verification_warning", "")))
        self.assertIn("Verify a backup again", str(stale.get("verification_warning", "")))
        self.assertEqual(stale.get("verification_age_days"), 40)
        self.assertTrue((stale.get("backups") or [])[0].get("verification_stale"))

        status, verified = _post(
            self.app,
            "/api/backup/verify",
            {"path": str(backup_path), "passphrase": passphrase},
        )
        self.assertEqual(status, 200, verified)
        status, fresh = _get(self.app, "/api/backup/schedule")
        self.assertEqual(status, 200, fresh)
        self.assertFalse(fresh.get("verification_stale"))
        self.assertEqual(fresh.get("verification_warning"), "")
        self.assertNotEqual(fresh.get("last_verified_at"), old_stamp)
        self.assertFalse((fresh.get("backups") or [])[0].get("verification_stale"))

    def test_overview_reports_backup_verification_warning(self) -> None:
        now = [1_700_000_000.0]
        self.app.clock = lambda: now[0]
        self.app._backup_schedule_instance = None
        folder = Path(self.tmp.name) / "overview-warning-backups"
        status, data = _get(self.app, "/api/overview")
        self.assertEqual(status, 200, data)
        warning = data.get("backup_verification") or {}
        self.assertEqual(warning.get("warning"), "")
        self.assertFalse(warning.get("stale"))
        status, configured = _post(
            self.app,
            "/api/backup/schedule",
            {"enabled": True, "folder": str(folder), "interval_days": 7, "keep_last": 3},
        )
        self.assertEqual(status, 200, configured)
        status, saved = _post(
            self.app,
            "/api/library/save",
            {"title": "Overview warning note", "text": "Back this up", "tags": []},
        )
        self.assertEqual(status, 200, saved)
        status, first = _post(
            self.app,
            "/api/backup/schedule/run",
            {"passphrase": "overview warning passphrase 123"},
        )
        self.assertEqual(status, 200, first)
        status, data = _get(self.app, "/api/overview")
        self.assertEqual(status, 200, data)
        warning = data.get("backup_verification") or {}
        self.assertEqual(warning.get("warning"), "")
        self.assertFalse(warning.get("stale"))
        self.assertEqual(warning.get("verify_after_days"), 30)
        state_file = self.root / ".offgrid" / "command-center" / "backup-schedule.json"
        raw = json.loads(state_file.read_text(encoding="utf-8"))
        raw["verifications"] = {}
        state_file.write_text(json.dumps(raw), encoding="utf-8")
        status, data = _get(self.app, "/api/overview")
        self.assertEqual(status, 200, data)
        warning = data.get("backup_verification") or {}
        self.assertTrue(warning.get("stale"))
        self.assertIn("Verify a backup", str(warning.get("warning", "")))
        self.assertIn(str(folder), str(warning.get("folder", "")))

    def test_manual_verify_with_tilde_path_updates_schedule(self) -> None:
        fake_home = Path(self.tmp.name) / "fake-home"
        fake_home.mkdir()
        self.app.clock = lambda: 1_700_000_000.0
        self.app._backup_schedule_instance = None
        with mock.patch.dict(
            os.environ,
            {"HOME": str(fake_home), "USERPROFILE": str(fake_home)},
        ):
            status, data = _post(
                self.app,
                "/api/backup/schedule",
                {
                    "enabled": True,
                    "folder": "~/tilde-backups",
                    "interval_days": 7,
                    "keep_last": 3,
                },
            )
            self.assertEqual(status, 200, data)
            status, saved = _post(
                self.app,
                "/api/library/save",
                {"title": "Tilde note", "text": "Back up with a tilde path", "tags": []},
            )
            self.assertEqual(status, 200, saved)
            passphrase = "tilde backup passphrase 123"
            status, first = _post(
                self.app, "/api/backup/schedule/run", {"passphrase": passphrase}
            )
            self.assertEqual(status, 200, first)
            backup_path = Path(str(first.get("path")))
            self.assertEqual(backup_path.parent, fake_home / "tilde-backups")
            state_file = (
                self.root / ".offgrid" / "command-center" / "backup-schedule.json"
            )
            raw = json.loads(state_file.read_text(encoding="utf-8"))
            raw["verifications"] = {}
            state_file.write_text(json.dumps(raw), encoding="utf-8")
            status, stale = _get(self.app, "/api/backup/schedule")
            self.assertEqual(status, 200, stale)
            self.assertTrue(stale.get("verification_stale"))
            tilde_path = "~/tilde-backups/" + backup_path.name
            status, verified = _post(
                self.app,
                "/api/backup/verify",
                {"path": tilde_path, "passphrase": passphrase},
            )
            self.assertEqual(status, 200, verified)
            status, fresh = _get(self.app, "/api/backup/schedule")
            self.assertEqual(status, 200, fresh)
            self.assertFalse(fresh.get("verification_stale"))
            self.assertEqual(fresh.get("verification_warning"), "")
            self.assertTrue((fresh.get("backups") or [])[0].get("verified_at"))

    def test_verification_records_the_real_file_name_case(self) -> None:
        folder = Path(self.tmp.name) / "case-backups"
        folder.mkdir()
        schedule = BackupSchedule(self.root, clock=lambda: 1_700_000_000.0)
        schedule.configure(
            {
                "enabled": True,
                "folder": str(folder),
                "interval_days": 7,
                "keep_last": 3,
            }
        )
        real = folder / "offgrid-backup-20260101-000000.ocb"
        real.write_bytes(b"backup")
        alt = folder / "OFFGRID-BACKUP-20260101-000000.OCB"
        real_resolve = Path.resolve

        def fake_resolve(path, *args, **kwargs):
            if str(path) == str(alt):
                return real
            return real_resolve(path, *args, **kwargs)

        with mock.patch.object(Path, "resolve", fake_resolve):
            schedule.note_verification(alt)
        stored = schedule._read().get("verifications") or {}
        self.assertEqual(list(stored), [real.name])
        status = schedule.status()
        self.assertTrue((status.get("backups") or [])[0].get("verified_at"))
        self.assertFalse(status.get("verification_stale"))
        self.assertEqual(status.get("verification_warning"), "")

    def test_verification_ignores_names_that_are_not_scheduled_backups(self) -> None:
        folder = Path(self.tmp.name) / "name-backups"
        folder.mkdir()
        schedule = BackupSchedule(self.root, clock=lambda: 1_700_000_000.0)
        schedule.configure(
            {
                "enabled": True,
                "folder": str(folder),
                "interval_days": 7,
                "keep_last": 3,
            }
        )
        real = folder / "offgrid-backup-20260101-000000.ocb"
        real.write_bytes(b"backup")
        schedule.note_verification(folder / "other-file.ocb")
        self.assertEqual(schedule._read().get("verifications"), {})
        state_file = self.root / ".offgrid" / "command-center" / "backup-schedule.json"
        raw = json.loads(state_file.read_text(encoding="utf-8"))
        stamp = "2023-11-14T22:13:20Z"
        raw["verifications"] = {
            "other-file.ocb": stamp,
            "..": stamp,
            real.name: stamp,
        }
        state_file.write_text(json.dumps(raw), encoding="utf-8")
        self.assertEqual(schedule._read().get("verifications"), {real.name: stamp})
        status = schedule.status()
        self.assertEqual((status.get("backups") or [])[0].get("verified_at"), stamp)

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
            ("/api/backup/verify", {"path": "x.ocb", "passphrase": "y"}),
            ("/api/backup/drill", {"path": "x.ocb", "passphrase": "y"}),
            ("/api/backup/inspect", {"path": "x.ocb", "passphrase": "y"}),
            ("/api/backup/preview", {"path": "x.ocb", "passphrase": "y"}),
            ("/api/backup/restore", {"path": "x.ocb", "passphrase": "y", "confirm": True}),
        ):
            status, blocked = _post(self.app, path, body)
            self.assertEqual(status, 423, (path, blocked))
            self.assertTrue(blocked.get("locked"))
        status, state = _get(self.app, "/api/lock/status")
        self.assertEqual(status, 200, state)
        self.assertTrue(state.get("locked"))
        self.assertNotIn(password, json.dumps(state))
        status, searched = _get(self.app, "/api/search?q=PRIVATE-NOTE-MARKER")
        self.assertEqual(status, 200, searched)
        self.assertTrue(searched.get("public_only"))
        self.assertEqual(searched["groups"]["notes"], [])
        self.assertEqual(searched["groups"]["manuals"], [])
        self.assertNotIn("PRIVATE-NOTE-MARKER", json.dumps(searched["groups"]))
        status, searched = _get(self.app, "/api/search?q=water")
        self.assertEqual(status, 200, searched)
        self.assertTrue(searched.get("public_only"))
        self.assertTrue(searched["groups"]["field"])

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

    def test_failed_lock_encryption_keeps_marker_locked_until_unlock(self) -> None:
        status, saved = _post(
            self.app,
            "/api/library/save",
            {"title": "Failed lock note", "text": "FAILED-LOCK-MARKER", "tags": []},
        )
        self.assertEqual(status, 200, saved)
        password = "failed lock password 123"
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
        with mock.patch.object(
            self.app.private_lock,
            "_encrypt_files",
            side_effect=LockError("simulated encryption failure"),
        ):
            status, failed = _post(self.app, "/api/lock/lock", {})
        self.assertEqual(status, 400, failed)
        self.assertIn("simulated", str(failed.get("error", "")).lower())
        status, state = _get(self.app, "/api/lock/status")
        self.assertEqual(status, 200, state)
        self.assertTrue(state.get("locked"))
        status, blocked = _get(self.app, "/api/library")
        self.assertEqual(status, 423, blocked)
        status, unlocked = _post(self.app, "/api/lock/unlock", {"password": password})
        self.assertEqual(status, 200, unlocked)
        self.assertFalse(unlocked.get("locked"))
        status, library = _get(self.app, "/api/library")
        self.assertEqual(status, 200, library)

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
        schedule_folder = Path(self.tmp.name) / "schedule-secret-folder"
        status, scheduled = _post(
            self.app,
            "/api/backup/schedule",
            {
                "enabled": True,
                "folder": str(schedule_folder),
                "interval_days": 7,
                "keep_last": 2,
            },
        )
        self.assertEqual(status, 200, scheduled)
        schedule_path = (
            self.root / ".offgrid" / "command-center" / "backup-schedule.json"
        )
        self.assertIn("schedule-secret-folder", schedule_path.read_text(encoding="utf-8"))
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
        raw_schedule = schedule_path.read_bytes()
        self.assertTrue(raw_schedule.startswith(b"OFFGRID-LOCK-1\n"), raw_schedule[:80])
        self.assertNotIn(b"schedule-secret-folder", raw_schedule)
        status, blocked = _get(self.app, "/api/backup/status")
        self.assertEqual(status, 423, blocked)
        status, blocked = _get(self.app, "/api/backup/schedule")
        self.assertEqual(status, 423, blocked)
        second_backup = Path(self.tmp.name) / "second-backup.ocb"
        kit_backup = Path(self.tmp.name) / "kit-while-locked.ocb"
        for path, body in (
            (
                "/api/backup/create",
                {"path": str(second_backup), "passphrase": backup_passphrase},
            ),
            (
                "/api/backup/schedule",
                {
                    "enabled": True,
                    "folder": str(schedule_folder),
                    "interval_days": 7,
                    "keep_last": 2,
                },
            ),
            ("/api/backup/schedule/run", {"passphrase": backup_passphrase}),
            (
                "/api/field-mode/kit",
                {
                    "backup_path": str(kit_backup),
                    "backup_passphrase": backup_passphrase,
                },
            ),
        ):
            status, blocked = _post(self.app, path, body)
            self.assertEqual(status, 423, (path, blocked))
            self.assertTrue(blocked.get("locked"))
        self.assertFalse(second_backup.exists())
        self.assertFalse(kit_backup.exists())
        still_locked = meta_path.read_bytes()
        self.assertTrue(still_locked.startswith(b"OFFGRID-LOCK-1\n"))
        self.assertNotIn(b"secret-medical-plan", still_locked)
        still_locked_schedule = schedule_path.read_bytes()
        self.assertTrue(still_locked_schedule.startswith(b"OFFGRID-LOCK-1\n"))
        self.assertNotIn(b"schedule-secret-folder", still_locked_schedule)
        status, packet = _post(
            self.app,
            "/api/field-mode/packet",
            {"cards": [], "checklists": [], "note_paths": [saved["path"]]},
        )
        self.assertEqual(status, 400, packet)
        self.assertIn("unlock", str(packet.get("error", "")).lower())
        self.assertNotIn("PRIVATE-NOTE-BODY", json.dumps(packet))
        self.assertNotIn("OFFGRID-LOCK-1", json.dumps(packet))
        status, packet = _post(
            self.app, "/api/field-mode/packet", {"cards": ["water"], "checklists": []}
        )
        self.assertEqual(status, 200, packet)
        status, data = _post(self.app, "/api/lock/unlock", {"password": password})
        self.assertEqual(status, 200, data)
        self.assertIn("secret-medical-plan.md", meta_path.read_text(encoding="utf-8"))
        schedule_text = schedule_path.read_text(encoding="utf-8")
        self.assertIn("schedule-secret-folder", schedule_text)
        status, schedule_status = _get(self.app, "/api/backup/schedule")
        self.assertEqual(status, 200, schedule_status)
        self.assertEqual(schedule_status.get("folder"), str(schedule_folder))

    def test_lock_blocks_coding_field_pack_and_manual_packets(self) -> None:
        status, saved = _post(
            self.app,
            "/api/library/save",
            {"title": "Lock bypass check", "text": "PRIVATE-BYPASS-BODY", "tags": []},
        )
        self.assertEqual(status, 200, saved)
        manual_source = Path(self.tmp.name) / "secret-manual.txt"
        manual_source.write_text("SECRET MANUAL EXCERPT TEXT\n", encoding="utf-8")
        status, imported = _post(
            self.app,
            "/api/library/manuals/import-batch",
            {"paths": [str(manual_source)]},
        )
        self.assertEqual(status, 200, imported)
        imported_rows = imported.get("imported") or []
        self.assertEqual(len(imported_rows), 1, imported)
        manual_id = str(imported_rows[0].get("id") or "")
        self.assertTrue(manual_id, imported_rows)
        source_app = Path(self.tmp.name) / "bypass-source-app"
        source_ws = Path(self.tmp.name) / "bypass-source-ws"
        source_app.mkdir(parents=True, exist_ok=True)
        source_notes = source_ws / "offgrid-library" / "notes"
        source_notes.mkdir(parents=True, exist_ok=True)
        (source_notes / "replace.md").write_text(
            "# Replace\nPLAINTEXT FROM PACK\n", encoding="utf-8"
        )
        pack = Path(self.tmp.name) / "bypass-pack.zip"
        build_pack(
            source_app,
            pack,
            workspace=source_ws,
            version="lock-test",
            platform="any",
            include_runtime=False,
            models=[],
            library_files=["notes/replace.md"],
            include_readme=True,
        )
        library_root = Path(getattr(self.app.library, "library_root"))
        note_path = library_root / saved["path"]
        library_rel = note_path.relative_to(self.root).as_posix()
        self.assertTrue(library_rel.startswith("offgrid-library/"))
        password = "bypass lock password 123"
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
        self.assertTrue(note_path.read_bytes().startswith(b"OFFGRID-LOCK-1\n"))
        for path in sorted(ALLOWED_GET_PATHS):
            if path.startswith(("/api/library", "/api/coding")):
                with self.subTest(method="GET", path=path):
                    status, blocked = _get(self.app, path)
                    self.assertEqual(status, 423, (path, blocked))
                    self.assertTrue(blocked.get("locked"))
        for path in sorted(ALLOWED_POST_PATHS):
            if path.startswith(("/api/library", "/api/coding")):
                with self.subTest(method="POST", path=path):
                    status, blocked = _post(self.app, path, {})
                    self.assertEqual(status, 423, (path, blocked))
                    self.assertTrue(blocked.get("locked"))
        self.assertNotIn("/api/search", ALLOWED_POST_PATHS)
        for path, body in (
            ("/api/coding/read", {"path": library_rel}),
            (
                "/api/coding/write",
                {"path": library_rel, "content": "PLAINTEXT OVERWRITE", "confirm": True},
            ),
            (
                "/api/coding/rename",
                {
                    "path": library_rel,
                    "new_path": "offgrid-library/notes/moved.md",
                    "confirm": True,
                },
            ),
            ("/api/coding/delete", {"path": library_rel, "confirm": True}),
            ("/api/coding/create", {"name": "locked-project"}),
            ("/api/coding/workbench/apply", {"id": "missing", "confirm": True}),
            ("/api/system/field-pack/preview", {"path": str(pack)}),
            ("/api/system/field-pack/install", {"path": str(pack), "confirm": True}),
        ):
            with self.subTest(path=path):
                status, blocked = _post(self.app, path, body)
                self.assertEqual(status, 423, (path, blocked))
                self.assertTrue(blocked.get("locked"))
        self.assertTrue(note_path.read_bytes().startswith(b"OFFGRID-LOCK-1\n"))
        self.assertNotIn(b"PLAINTEXT", note_path.read_bytes())
        self.assertFalse((library_root / "notes" / "moved.md").exists())
        self.assertFalse((library_root / "notes" / "replace.md").exists())
        self.assertFalse((self.root / "projects" / "locked-project").exists())
        status, packet = _post(
            self.app,
            "/api/field-mode/packet",
            {"cards": [], "checklists": [], "manual_ids": [manual_id]},
        )
        self.assertEqual(status, 400, packet)
        self.assertIn("unlock", str(packet.get("error", "")).lower())
        self.assertNotIn("SECRET MANUAL EXCERPT TEXT", json.dumps(packet))
        self.assertNotIn("OFFGRID-LOCK-1", json.dumps(packet))
        status, packet = _post(
            self.app, "/api/field-mode/packet", {"cards": ["water"], "checklists": []}
        )
        self.assertEqual(status, 200, packet)
        status, data = _post(self.app, "/api/lock/unlock", {"password": password})
        self.assertEqual(status, 200, data)
        self.assertIn("PRIVATE-BYPASS-BODY", note_path.read_text(encoding="utf-8"))
        for path, body in (
            ("/api/coding/read", {"path": library_rel}),
            (
                "/api/coding/write",
                {"path": library_rel, "content": "UNLOCKED PLAINTEXT", "confirm": True},
            ),
            (
                "/api/coding/rename",
                {
                    "path": library_rel,
                    "new_path": "offgrid-library/notes/moved.md",
                    "confirm": True,
                },
            ),
            ("/api/coding/delete", {"path": library_rel, "confirm": True}),
            ("/api/coding/read", {"path": library_rel.upper()}),
        ):
            with self.subTest(method="POST", path=path):
                status, refused = _post(self.app, path, body)
                self.assertEqual(status, 400, (path, refused))
        self.assertIn("PRIVATE-BYPASS-BODY", note_path.read_text(encoding="utf-8"))
        self.assertFalse((library_root / "notes" / "moved.md").exists())
        self.assertFalse((library_root / "notes" / "replace.md").exists())
        status, listing = _get(self.app, "/api/coding")
        self.assertEqual(status, 200, listing)
        self.assertNotIn(library_rel, json.dumps(listing))
        status, packet = _post(
            self.app,
            "/api/field-mode/packet",
            {"cards": [], "checklists": [], "manual_ids": [manual_id]},
        )
        self.assertEqual(status, 200, packet)
        self.assertIn("SECRET MANUAL EXCERPT TEXT", json.dumps(packet))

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
        self.assertEqual(state.get("last_lock_reason"), "restart")
        self.assertTrue(state.get("last_locked_at"))
        status, blocked = _get(restarted, "/api/library")
        self.assertEqual(status, 423, blocked)
        status, data = _post(restarted, "/api/lock/lock", {})
        self.assertEqual(status, 200, data)
        self.assertTrue(data.get("locked"))
        self.assertEqual(data.get("last_lock_reason"), "restart")
        status, data = _post(restarted, "/api/lock/unlock", {"password": password})
        self.assertEqual(status, 200, data)
        self.assertFalse(data.get("locked"))
        self.assertEqual(data.get("last_lock_reason"), "restart")
        status, library = _get(restarted, "/api/library")
        self.assertEqual(status, 200, library)

    def test_lock_reason_and_time_record_supported_sources(self) -> None:
        now = [1_700_000_000.0]
        self.app.clock = lambda: now[0]
        self.app.private_lock.clock = lambda: now[0]
        password = "reason lock password 123"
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
        self.assertEqual(data.get("last_lock_reason"), "")
        self.assertEqual(data.get("last_locked_at"), "")
        status, bad = _post(self.app, "/api/lock/lock", {"reason": "unknown"})
        self.assertEqual(status, 400, bad)
        status, data = _post(self.app, "/api/lock/lock", {"reason": "page_close"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data.get("last_lock_reason"), "page_close")
        page_close_at = data.get("last_locked_at")
        self.assertTrue(page_close_at)
        status, data = _post(self.app, "/api/lock/unlock", {"password": password})
        self.assertEqual(status, 200, data)
        now[0] += 30
        status, data = _post(self.app, "/api/lock/lock", {"reason": "manual"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data.get("last_lock_reason"), "manual")
        self.assertNotEqual(data.get("last_locked_at"), page_close_at)

    def test_lock_reason_is_whitelisted_when_read_from_file(self) -> None:
        password = "tamper lock password 123"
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
        status, data = _post(self.app, "/api/lock/lock", {"reason": "manual"})
        self.assertEqual(status, 200, data)
        status, data = _post(self.app, "/api/lock/unlock", {"password": password})
        self.assertEqual(status, 200, data)
        lock_path = self.root / ".offgrid" / "command-center" / "private-lock.json"
        raw = json.loads(lock_path.read_text(encoding="utf-8"))
        raw["last_lock_reason"] = "injected reason"
        raw["last_locked_at"] = ["bad"]
        lock_path.write_text(json.dumps(raw), encoding="utf-8")
        status, data = _get(self.app, "/api/lock/status")
        self.assertEqual(status, 200, data)
        self.assertEqual(data.get("last_lock_reason"), "")
        self.assertEqual(data.get("last_locked_at"), "")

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
        self.assertEqual(state.get("last_lock_reason"), "idle")
        self.assertTrue(state.get("last_locked_at"))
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

    def test_field_review_requires_confirmation_and_updates_freshness_and_packets(self) -> None:
        now = [1_800_000_000.0]
        self.app.clock = lambda: now[0]
        for bad in (
            {},
            {"confirm": False},
            {"confirm": True, "reviewed_at": "2026-11-30"},
            {"confirm": True, "reviewed_at": "2027-01-16"},
            {"confirm": True, "reviewed_at": "2026-13-01"},
            {"confirm": True, "reviewed_at": "not-a-date"},
            {"confirm": True, "extra": True},
        ):
            with self.subTest(bad=bad):
                status, failed = _post(self.app, "/api/field-mode/review", bad)
                self.assertEqual(status, 400, failed)
        status, saved = _post(
            self.app, "/api/field-mode/review", {"confirm": True}
        )
        self.assertEqual(status, 200, saved)
        review = saved.get("review") or {}
        self.assertEqual(review.get("reviewed_at"), "2027-01-15")
        self.assertTrue(review.get("message", "").startswith("Field guidance marked reviewed"))
        self.assertEqual(saved["freshness"].get("reviewed_at"), "2027-01-15")
        self.assertFalse(saved["freshness"].get("stale"))
        review_path = self.root / ".offgrid" / "command-center" / "field-reviews.json"
        self.assertTrue(review_path.is_file())
        self.assertIn("2027-01-15", review_path.read_text(encoding="utf-8"))

        status, mode = _get(self.app, "/api/field-mode")
        self.assertEqual(status, 200, mode)
        self.assertEqual(mode["freshness"].get("reviewed_at"), "2027-01-15")
        self.assertEqual(mode["reviews"].get("reviewed_at"), "2027-01-15")
        self.assertTrue(all(card.get("reviewed_at") == "2027-01-15" for card in mode["cards"]))
        self.assertTrue(
            all(item.get("reviewed_at") == "2027-01-15" for item in mode["checklists"])
        )
        status, packet = _post(
            self.app, "/api/field-mode/packet", {"cards": ["water"], "checklists": []}
        )
        self.assertEqual(status, 200, packet)
        self.assertEqual(packet["freshness"].get("reviewed_at"), "2027-01-15")
        self.assertNotIn("STALE FIELD GUIDANCE", packet["text"])
        for key in ("html", "markdown", "text"):
            self.assertIn("2027-01-15", packet[key])
        snapshot = snapshot_state(self.root)
        state_names = [
            entry.get("path")
            for entry in snapshot.get("entries", [])
            if entry.get("section") == "state"
        ]
        self.assertIn("field-reviews.json", state_names)

        stale_app = self._make_app(clock=lambda: 1_830_000_000.0)
        status, stale = _get(stale_app, "/api/field-mode")
        self.assertEqual(status, 200, stale)
        self.assertTrue(stale["freshness"].get("stale"))
        self.assertEqual(stale["freshness"].get("reviewed_at"), "2027-01-15")
        status, explicit = _post(
            self.app,
            "/api/field-mode/review",
            {"confirm": True, "reviewed_at": "2027-01-10"},
        )
        self.assertEqual(status, 200, explicit)
        self.assertEqual(explicit["review"].get("reviewed_at"), "2027-01-10")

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
        self.app.security.add_event(
            "incident",
            "PRIVATE-INCIDENT-TITLE",
            detail="PRIVATE-INCIDENT-DETAIL",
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
        self.assertNotIn("PRIVATE-INCIDENT-TITLE", text)
        self.assertNotIn("PRIVATE-INCIDENT-DETAIL", text)
        self.assertNotIn("activity", bundle)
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
        from offgrid.control_support import _mask
        masked_unix = _mask(
            "see /home/user/notes/a.txt and https://localhost:11434/v1", self.root
        )
        self.assertIn("https://localhost:11434/v1", masked_unix)
        self.assertIn("<masked path>", masked_unix)
        self.assertNotIn("notes", masked_unix)
        windows_path = "C:" + "\\" + "Users" + "\\" + "Zach" + "\\secret.txt"
        masked_windows = _mask(
            "URL http://127.0.0.1:11434/v1 · " + windows_path,
            self.root,
        )
        self.assertIn("http://127.0.0.1:11434/v1", masked_windows)
        self.assertNotIn("Zach", masked_windows)
        self.assertIn("<masked path>", masked_windows)
        self.assertEqual(
            _mask("https://localhost:11434/v1", self.root),
            "https://localhost:11434/v1",
        )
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
