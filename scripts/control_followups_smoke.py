#!/usr/bin/env python3
"""Offline smoke check for the Command Center follow-up APIs.

Starts a temporary loopback Command Center with a throwaway workspace, then
exercises the local HTTP endpoints. It needs no model, network, or third-party
package. Prints CONTROL_FOLLOWUPS_SMOKE_OK on success.
"""

from __future__ import annotations

import http.client
import json
import math
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import quote

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from offgrid.control_center import ControlCenterApp, make_server  # noqa: E402


class SmokeError(RuntimeError):
    """A smoke step failed."""


class SmokeClient:
    def __init__(self, server: Any) -> None:
        self.server = server

    def raw(
        self,
        method: str,
        path: str,
        body: Optional[Dict[str, Any]] = None,
        timeout: float = 30.0,
    ) -> Tuple[int, Any]:
        connection = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=timeout)
        headers: Dict[str, str] = {}
        payload: Optional[bytes] = None
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            connection.request(method, path, body=payload, headers=headers)
            response = connection.getresponse()
            data = response.read()
            status = response.status
        finally:
            connection.close()
        parsed: Any = None
        if data:
            try:
                parsed = json.loads(data.decode("utf-8"))
            except ValueError:
                parsed = {"raw": data[:300].decode("utf-8", errors="replace")}
        return status, parsed

    def call(
        self,
        method: str,
        path: str,
        body: Optional[Dict[str, Any]] = None,
        *,
        require_ok: bool = True,
    ) -> Dict[str, Any]:
        status, data = self.raw(method, path, body)
        if status != 200 or not isinstance(data, dict):
            raise SmokeError(f"{method} {path} returned HTTP {status}: {data!r}")
        if require_ok and data.get("ok") is not True:
            raise SmokeError(f"{method} {path} was not ok: {data!r}")
        return data

    def get(self, path: str, *, require_ok: bool = True) -> Dict[str, Any]:
        return self.call("GET", path, require_ok=require_ok)

    def post(
        self,
        path: str,
        body: Optional[Dict[str, Any]] = None,
        *,
        require_ok: bool = True,
    ) -> Dict[str, Any]:
        return self.call("POST", path, body or {}, require_ok=require_ok)


def expect(condition: Any, message: str) -> None:
    if not condition:
        raise SmokeError(message)


def onboarding_payload(client: SmokeClient) -> Dict[str, Any]:
    data = client.get("/api/onboarding")
    measured = data.get("measured") if isinstance(data.get("measured"), dict) else {}
    ram = float(measured.get("ram_gb") or 0.5)
    disk = float(measured.get("disk_free_gb") or 0.5)
    ram_limit = max(0.1, min(0.5, ram * 0.5))
    disk_limit = max(0.1, min(0.5, disk * 0.5))
    model_limit = max(0.01, min(0.1, disk_limit))
    if not all(math.isfinite(value) for value in (ram_limit, disk_limit, model_limit)):
        raise SmokeError("measured system limits were not finite numbers")
    preferences = {
        "goals": ["coding", "homesteading"],
        "topics": [],
        "custom_topics": [],
        "order_mode": "recommended",
        "experience": "some",
        "session_minutes": 15,
        "style": "hands-on",
        "local_context": "offline smoke test workshop",
    }
    return {
        "limits": {
            "ram_limit_gb": ram_limit,
            "disk_limit_gb": disk_limit,
            "cpu_threads": 1,
            "vram_limit_gb": 0,
            "allow_gpu": False,
            "model_gb_max": model_limit,
            "on_demand_model": True,
        },
        "preferences": preferences,
        "learning": dict(preferences),
        "confirm": True,
    }


def run_smoke(client: SmokeClient, root: Path) -> None:
    health = client.get("/health")
    expect(health.get("status") == "ok", "health check did not return status ok")
    overview = client.get("/api/overview")
    expect(isinstance(overview.get("sections"), dict), "overview has no sections")

    client.post("/api/onboarding", onboarding_payload(client))
    overview = client.get("/api/overview")
    expect(overview.get("first_run") is False, "onboarding did not finish first-run state")

    # Chat threads: create, rename, select, read, and delete.
    threads = client.get("/api/chat/threads")
    expect(isinstance(threads.get("threads"), list), "chat threads list is missing")
    created = client.post("/api/chat/threads/new", {})
    thread = created.get("thread") if isinstance(created.get("thread"), dict) else {}
    thread_id = str(thread.get("id") or created.get("active_id") or "")
    expect(thread_id, "new chat thread did not return an id")
    renamed = client.post(
        "/api/chat/threads/rename", {"id": thread_id, "title": "Smoke chat"}
    )
    titles = [str(item.get("title") or "") for item in renamed.get("threads", []) if isinstance(item, dict)]
    expect("Smoke chat" in titles, "chat thread rename did not persist")
    client.post("/api/chat/threads/select", {"id": thread_id})
    replaced = client.post(
        "/api/chat/threads/replace",
        {
            "messages": [
                {"role": "user", "content": "Smoke question"},
                {"role": "assistant", "content": "Smoke reply"},
            ]
        },
    )
    memory = replaced.get("memory") if isinstance(replaced.get("memory"), dict) else {}
    expect(memory.get("messages") == 2, "chat replace did not report memory use")
    expect(memory.get("max_messages", 0) >= 20, "chat memory meter limits are missing")
    history = client.get("/api/chat/history")
    expect(isinstance(history.get("messages"), list), "chat history has no messages list")
    expect(isinstance(history.get("memory"), dict), "chat history has no memory meter")
    expect(str(history.get("thread_id") or "") == thread_id, "active chat thread did not change")
    deleted = client.post("/api/chat/threads/delete", {"id": thread_id})
    expect(isinstance(deleted.get("threads"), list), "deleted chat thread response is invalid")
    expect(isinstance(deleted.get("trash"), dict), "deleted chat did not return a trash entry")
    trash = client.get("/api/trash")
    chat_trash = [item for item in trash.get("items", []) if isinstance(item, dict) and item.get("kind") == "chat"]
    expect(len(chat_trash) >= 1, "deleted chat is missing from the trash")
    restored_chat = client.post("/api/trash/restore", {"id": chat_trash[0]["id"]})
    expect(restored_chat.get("kind") == "chat", "chat restore failed")
    threads = client.get("/api/chat/threads")
    expect(any(str(item.get("id")) == thread_id for item in threads.get("threads", []) if isinstance(item, dict)), "restored chat thread is missing")

    # Global local search.
    search = client.get("/api/search?q=" + quote("water"))
    groups = search.get("groups") if isinstance(search.get("groups"), dict) else {}
    for group in ("topics", "lessons", "manuals", "notes", "field"):
        expect(isinstance(groups.get(group), list), f"search group {group} is missing")

    # Learning: progress/review metadata, filtered practice, and custom topics.
    learning = client.get("/api/learning")
    expect(isinstance(learning.get("topic_progress"), list), "learning topic_progress is missing")
    expect(isinstance(learning.get("review_planner"), dict), "learning review_planner is missing")
    topics = learning.get("topics") if isinstance(learning.get("topics"), list) else []
    templates = learning.get("game_templates") if isinstance(learning.get("game_templates"), list) else []
    practice_body: Dict[str, Any] = {"limit": 2}
    for topic in topics:
        if isinstance(topic, dict) and str(topic.get("id") or ""):
            practice_body["topic_id"] = str(topic["id"])
            break
    for template in templates:
        if isinstance(template, dict) and str(template.get("id") or ""):
            practice_body["game_type"] = str(template["id"])
            break
    practice = client.post("/api/learning/practice", practice_body)
    expect(isinstance(practice.get("lesson"), dict) or practice.get("lesson_id"), "practice did not return a session")

    added = client.post("/api/learning/topics", {"title": "Smoke beekeeping"})
    topic = added.get("topic") if isinstance(added.get("topic"), dict) else {}
    custom_id = str(topic.get("id") or "")
    expect(custom_id, "custom topic did not return an id")
    updated = client.post(
        "/api/learning/topic/update",
        {"topic_id": custom_id, "title": "Smoke beekeeping updated", "description": "smoke"},
    )
    updated_topic = updated.get("topic") if isinstance(updated.get("topic"), dict) else {}
    expect("updated" in str(updated_topic.get("title") or "").lower(), "custom topic update failed")
    client.post("/api/learning/topic/archive", {"topic_id": custom_id, "archived": True})
    client.post("/api/learning/topic/delete", {"topic_id": custom_id})

    # Library: notes manager and batch manual import with one bad path.
    saved = client.post(
        "/api/library/save",
        {
            "title": "Smoke water note",
            "text": "Boil water before drinking.",
            "overwrite": True,
            "tags": ["smoke", "field"],
        },
    )
    note_path = str(saved.get("path") or "")
    expect(note_path.startswith("notes/"), "saved note path is missing")
    library = client.get("/api/library")
    notes = library.get("notes") if isinstance(library.get("notes"), list) else []
    expect(any(isinstance(note, dict) and note.get("path") == note_path for note in notes), "saved note is not listed")
    read_note = client.post("/api/library/notes/read", {"path": note_path})
    note_version = str((read_note.get("note") or {}).get("version") or read_note.get("version") or "")
    expect(bool(note_version), "note read did not return a version")
    stale_status, stale_data = client.raw(
        "POST",
        "/api/library/notes/update",
        {"path": note_path, "title": "Smoke water note", "text": "Stale edit.", "tags": ["smoke"], "expected_version": "stale"},
    )
    expect(stale_status == 409, f"stale note update should return 409, got {stale_status}: {stale_data!r}")
    updated_note = client.post(
        "/api/library/notes/update",
        {"path": note_path, "title": "Smoke water note", "text": "Filter and boil water.", "tags": ["smoke"], "expected_version": note_version},
    )
    note = updated_note.get("note") if isinstance(updated_note.get("note"), dict) else {}
    updated_path = str(note.get("path") or note_path)
    expect("Filter and boil water." in str(note.get("text") or note.get("preview") or ""), "note update failed")
    expect(updated_note.get("undo_available") is True, "note update did not offer one-step undo")
    undone = client.post(
        "/api/library/notes/undo",
        {"path": updated_path, "expected_version": str(updated_note.get("version") or "")},
    )
    undone_note = undone.get("note") if isinstance(undone.get("note"), dict) else {}
    expect("Boil water before drinking." in str(undone_note.get("text") or ""), "note undo did not restore the previous text")
    draft = client.post(
        "/api/library/notes/drafts",
        {"key": "new", "title": "Smoke draft", "text": "Unsaved smoke draft", "tags": ["smoke"]},
    )
    expect(draft.get("key") == "new", "note draft save did not return its key")
    drafts = client.get("/api/library/notes/drafts")
    expect(any(isinstance(item, dict) and item.get("key") == "new" for item in drafts.get("drafts", [])), "note draft is missing from the list")
    fetched_draft = client.get("/api/library/notes/drafts?key=" + quote("new"))
    expect(isinstance(fetched_draft.get("draft"), dict), "note draft fetch returned nothing")
    client.post("/api/library/notes/drafts/delete", {"key": "new"})
    drafts = client.get("/api/library/notes/drafts")
    expect(not any(isinstance(item, dict) and item.get("key") == "new" for item in drafts.get("drafts", [])), "deleted note draft is still listed")
    deleted_note = client.post("/api/library/notes/delete", {"path": updated_path, "confirm": True})
    expect(isinstance(deleted_note.get("trash"), dict), "deleted note did not return a trash entry")
    trash = client.get("/api/trash")
    expect(trash.get("retention_days") == 30, "trash retention days is missing")
    note_trash = [item for item in trash.get("items", []) if isinstance(item, dict) and item.get("kind") == "note"]
    expect(len(note_trash) >= 1, "deleted note is missing from the trash")
    expect(bool(note_trash[0].get("expires_at")), "deleted note has no expiry time")
    preview = client.get("/api/trash/preview?id=" + quote(str(note_trash[0]["id"])))
    preview_item = preview.get("item") if isinstance(preview.get("item"), dict) else {}
    expect(isinstance(preview_item.get("preview"), dict) and bool(preview_item.get("preview", {}).get("text")), "trash preview has no text")
    restored_note = client.post("/api/trash/restore", {"id": note_trash[0]["id"]})
    expect(restored_note.get("kind") == "note", "note restore failed")
    library = client.get("/api/library")
    expect(any(isinstance(note, dict) and note.get("path") == updated_path for note in library.get("notes", [])), "restored note is missing")

    sample = root / "smoke-manual.txt"
    sample.write_text("Water filter notes for the smoke check.\n", encoding="utf-8")
    missing = root / "missing-manual.txt"
    expected_status, batch_data = client.raw(
        "POST", "/api/library/manuals/import-batch", {"paths": [str(sample), str(missing)]}
    )
    expect(expected_status == 200 and isinstance(batch_data, dict), "manual batch endpoint failed")
    expect(isinstance(batch_data.get("imported"), list), "manual batch has no imported list")
    expect(isinstance(batch_data.get("errors"), list), "manual batch has no errors list")
    expect(len(batch_data.get("imported", [])) >= 1, "manual batch imported no valid file")
    expect(len(batch_data.get("errors", [])) >= 1, "manual batch did not report the missing file")
    imported = batch_data.get("imported", [{}])[0]
    manual_id = ""
    if isinstance(imported, dict):
        manual = imported.get("manual") if isinstance(imported.get("manual"), dict) else {}
        manual_id = str(
            imported.get("id")
            or imported.get("manual_id")
            or manual.get("id")
            or manual.get("manual_id")
            or ""
        )
    if manual_id:
        removed_manual = client.post("/api/library/manuals/remove", {"id": manual_id})
        expect(isinstance(removed_manual.get("trash"), dict), "removed manual did not return a trash entry")

    # Coding file tree actions with confirmations.
    client.post(
        "/api/coding/write",
        {"path": "smoke/notes.txt", "content": "hello smoke\n", "confirm": True},
    )
    read_back = client.post("/api/coding/read", {"path": "smoke/notes.txt"})
    expect("hello smoke" in str(read_back.get("content") or ""), "coding file read failed")
    client.post(
        "/api/coding/rename",
        {"path": "smoke/notes.txt", "new_path": "smoke/renamed.txt", "confirm": True},
    )
    renamed_read = client.post("/api/coding/read", {"path": "smoke/renamed.txt"})
    expect("hello smoke" in str(renamed_read.get("content") or ""), "coding file rename failed")
    client.post("/api/coding/delete", {"path": "smoke/renamed.txt", "confirm": True})

    # System housekeeping metadata.
    system = client.get("/api/system")
    housekeeping = system.get("housekeeping") if isinstance(system.get("housekeeping"), dict) else {}
    expect(isinstance(housekeeping.get("models"), list), "system housekeeping models are missing")
    expect("last_backup_at" in housekeeping, "system housekeeping last_backup_at is missing")
    expect("last_backup_name" in housekeeping, "system housekeeping last_backup_name is missing")

    # Readiness self-check, storage dashboard, model job status, and Git view.
    readiness = client.get("/api/system/readiness")
    expect(readiness.get("status") in ("ready", "attention", "blocked"), "readiness status is invalid")
    expect(isinstance(readiness.get("checks"), list) and len(readiness.get("checks", [])) > 0, "readiness checks are missing")
    privacy = client.get("/api/privacy")
    expect(isinstance(privacy.get("areas"), list), "privacy dashboard areas are missing")
    expect(isinstance(privacy.get("privacy"), list), "privacy notes are missing")
    expect(isinstance(privacy.get("report_text"), str) and bool(privacy.get("report_text")), "privacy copy report text is missing")
    cleanup = client.post("/api/privacy/cleanup", {"action": "old_trash", "confirm": True})
    expect(isinstance(cleanup.get("old_trash"), dict), "privacy cleanup did not report expired trash")
    cancel_idle = client.post("/api/model/chat/cancel", {"request_id": "smoke-cancel-not-active"})
    expect(cancel_idle.get("ok") is True and cancel_idle.get("active") is False, "chat cancel should be a safe no-op when idle")
    provision = client.get("/api/model/provision/status")
    expect(provision.get("active") is False, "provision job status is not idle")
    git_view = client.get("/api/coding/git")
    expect("is_repo" in git_view, "coding git view is missing is_repo")

    # Printable field packet from local cards.
    packet = client.post(
        "/api/field-mode/packet",
        {"title": "Smoke field packet", "cards": ["water"], "manual_lines": 10},
    )
    expect("<html" in str(packet.get("html") or "").lower(), "field packet HTML is missing")
    expect("Smoke field packet" in str(packet.get("markdown") or ""), "field packet markdown title is missing")

    preset = client.post(
        "/api/field-mode/presets/save",
        {
            "name": "Smoke preset",
            "cards": ["water"],
            "checklists": [],
            "manual_lines": 10,
        },
    )
    preset_id = str((preset.get("preset") or {}).get("id") or "")
    expect(bool(preset_id), "field packet preset save did not return an id")
    preset_path = root / ".offgrid" / "command-center" / "field-packet-presets.json"
    expect(preset_path.is_file(), "field packet preset file was not written")
    preset_list = client.get("/api/field-mode/presets")
    expect(
        any(str(row.get("id") or "") == preset_id for row in preset_list.get("presets") or [] if isinstance(row, dict)),
        "saved field packet preset is not listed",
    )

    # Backup change tracking and full verification.
    backup_path = str(root / "smoke-backup.ogcb")
    created_backup = client.post(
        "/api/backup/create",
        {"path": backup_path, "passphrase": "smoke test passphrase 123", "overwrite": True},
    )
    expect(isinstance(created_backup.get("snapshot"), dict), "backup create did not store a snapshot")
    backup_status = client.get("/api/backup/status")
    expect(backup_status.get("status") == "current", f"backup status should be current: {backup_status!r}")
    client.post(
        "/api/library/save",
        {"title": "Smoke note after backup", "text": "New work after the backup.", "overwrite": True},
    )
    changed_status = client.get("/api/backup/status")
    expect(changed_status.get("status") == "changed" and changed_status.get("changed") is True, "backup change tracking missed a new note")
    verified = client.post(
        "/api/backup/verify",
        {"path": backup_path, "passphrase": "smoke test passphrase 123"},
    )
    verification = verified.get("verification") if isinstance(verified.get("verification"), dict) else {}
    expect(verification.get("verified") is True, "backup verify did not confirm the file")

    # Second-round follow-ups: health, freshness, field kit, schedule, bundle and lock.
    health_info = client.get("/api/model/health")
    expect(isinstance(health_info.get("issues"), list), "model health did not return issues")
    expect("healthy" in health_info, "model health did not report healthy")
    field_info = client.get("/api/field-mode")
    freshness = field_info.get("freshness") if isinstance(field_info.get("freshness"), dict) else {}
    expect(bool(freshness.get("reviewed_at")), "field freshness reviewed date is missing")
    expect(freshness.get("status") in ("current", "due_soon", "stale"), "field freshness status is invalid")
    kit = client.post("/api/field-mode/kit", {"pair": False, "title": "Smoke field kit"})
    kit_packet = kit.get("packet") if isinstance(kit.get("packet"), dict) else {}
    expect(len(kit_packet.get("sections") or []) >= 6, "field kit packet is missing sections")
    expect(bool(kit_packet.get("html")), "field kit packet HTML is missing")
    expect(bool(kit_packet.get("markdown")) and bool(kit_packet.get("text")), "field kit packet downloads are missing")

    schedule_folder = str(root / "smoke-scheduled")
    schedule = client.post(
        "/api/backup/schedule",
        {
            "enabled": True,
            "folder": schedule_folder,
            "interval_days": 7,
            "keep_last": 2,
        },
    )
    expect(schedule.get("enabled") is True and schedule.get("due") is True, "backup schedule is not due")
    scheduled_run = client.post(
        "/api/backup/schedule/run", {"passphrase": "smoke test passphrase 123"}
    )
    scheduled_path = Path(str(scheduled_run.get("path") or ""))
    expect(scheduled_path.is_file(), "scheduled backup file was not created")
    scheduled_verification = scheduled_run.get("verification") if isinstance(scheduled_run.get("verification"), dict) else {}
    expect(scheduled_verification.get("verified") is True, "scheduled backup was not verified")
    expect(int(scheduled_verification.get("files") or 0) >= 1, "scheduled backup verification found no files")
    schedule_after = client.get("/api/backup/schedule")
    expect(schedule_after.get("backup_count") == 1, "scheduled backup is not listed")

    bundle = client.post("/api/support/bundle", {})
    expect(bundle.get("masked") is True, "support bundle is not marked masked")
    bundle_text = str(bundle.get("text") or "")
    expect("smoke test passphrase 123" not in bundle_text, "support bundle leaked a passphrase")
    expect("Smoke water note" not in bundle_text, "support bundle leaked note text")

    lock_password = "smoke lock passphrase 123"
    lock_setup = client.post(
        "/api/lock/setup",
        {
            "password": lock_password,
            "confirm_password": lock_password,
            "idle_minutes": 15,
            "lock_on_close": True,
        },
    )
    expect(lock_setup.get("enabled") is True and lock_setup.get("locked") is False, "lock setup failed")
    lock_state = client.post("/api/lock/lock", {})
    expect(lock_state.get("locked") is True, "lock action did not lock private files")
    expect(lock_state.get("last_lock_reason") == "manual" and bool(lock_state.get("last_locked_at")), "lock action did not record time and reason")
    blocked_status, blocked_body = client.raw("GET", "/api/library")
    expect(blocked_status == 423 and isinstance(blocked_body, dict) and blocked_body.get("locked") is True, "locked library route was not blocked")
    preset_blocked_status, preset_blocked_body = client.raw("GET", "/api/field-mode/presets")
    expect(preset_blocked_status == 423 and isinstance(preset_blocked_body, dict) and preset_blocked_body.get("locked") is True, "locked preset route was not blocked")
    backup_blocked_status, backup_blocked_body = client.raw(
        "POST",
        "/api/backup/verify",
        {"path": backup_path, "passphrase": "smoke test passphrase 123"},
    )
    expect(backup_blocked_status == 423 and isinstance(backup_blocked_body, dict) and backup_blocked_body.get("locked") is True, "locked backup verify route was not blocked")
    expect(preset_path.read_bytes().startswith(b"OFFGRID-LOCK-1\n"), "locked preset file was not encrypted")
    locked_search = client.get("/api/search?q=water")
    locked_groups = locked_search.get("groups") if isinstance(locked_search.get("groups"), dict) else {}
    expect(locked_search.get("public_only") is True, "locked search was not marked public-only")
    expect(locked_groups.get("notes") == [] and locked_groups.get("manuals") == [], "locked search returned private groups")
    expect(len(locked_groups.get("field") or []) > 0, "locked search hid public field cards")
    status_while_locked = client.get("/api/lock/status")
    expect(status_while_locked.get("locked") is True, "lock status did not report locked")
    unlocked = client.post("/api/lock/unlock", {"password": lock_password})
    expect(unlocked.get("locked") is False, "lock unlock failed")
    unlocked_presets = client.get("/api/field-mode/presets")
    expect(
        any(str(row.get("id") or "") == preset_id for row in unlocked_presets.get("presets") or [] if isinstance(row, dict)),
        "saved preset was not restored after unlock",
    )
    deleted_preset = client.post(
        "/api/field-mode/presets/delete", {"id": preset_id, "confirm": True}
    )
    expect(deleted_preset.get("count") == 0, "saved preset delete failed")
    disabled_lock = client.post("/api/lock/disable", {"password": lock_password})
    expect(disabled_lock.get("enabled") is False, "lock disable failed")

    # Empty the local trash after the restore checks.
    cleared = client.post("/api/trash/clear", {"confirm": True})
    expect(cleared.get("count") == 0, "trash clear did not empty the trash")

    # Restore creates one encrypted safety backup before replacing local files.
    restored = client.post(
        "/api/backup/restore",
        {
            "path": backup_path,
            "passphrase": "smoke test passphrase 123",
            "replace": True,
            "confirm": True,
        },
    )
    safety = Path(str(restored.get("safety_backup") or ""))
    expect(safety.is_file() and safety.name.startswith("pre-restore-"), "restore did not create a safety backup")


def main() -> int:
    try:
        with tempfile.TemporaryDirectory(prefix="offgrid-control-smoke-") as tmp:
            root = Path(tmp)
            app = ControlCenterApp(root)
            server = make_server(root, host="127.0.0.1", port=0, app=app)
            thread = threading.Thread(
                target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
            )
            thread.start()
            try:
                run_smoke(SmokeClient(server), root)
            finally:
                try:
                    server.shutdown()
                finally:
                    server.server_close()
                    thread.join(timeout=3)
    except Exception as exc:  # noqa: BLE001 - smoke script reports one clear failure
        print(f"CONTROL_FOLLOWUPS_SMOKE_FAIL: {exc}", file=sys.stderr)
        return 1
    print("CONTROL_FOLLOWUPS_SMOKE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
