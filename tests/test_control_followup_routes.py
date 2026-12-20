"""Route manifest, lock policy, locked search and preset API tests."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from offgrid.control_http import ALLOWED_GET_PATHS, ALLOWED_POST_PATHS
from tests.test_control_followups import FollowupCase, _get, _post


class RouteManifestTests(FollowupCase):
    def test_post_allowlist_matches_handlers_exactly(self) -> None:
        handlers = set(self.app._post_handlers())
        self.assertEqual(handlers - set(ALLOWED_POST_PATHS), set())
        self.assertEqual(set(ALLOWED_POST_PATHS) - handlers, set())
        self.assertNotIn("/api/search", ALLOWED_POST_PATHS)
        self.assertEqual(set(self.app._LOCKED_GET_PATHS) - set(ALLOWED_GET_PATHS), set())
        self.assertEqual(set(self.app._LOCKED_POST_PATHS) - set(ALLOWED_POST_PATHS), set())

    def test_route_policy_is_shared_and_post_handlers_are_cached(self) -> None:
        from offgrid import control_route_policy

        self.assertIs(self.app._post_handlers(), self.app._post_handlers())
        self.assertIs(ALLOWED_GET_PATHS, control_route_policy.ALLOWED_GET_PATHS)
        self.assertIs(ALLOWED_POST_PATHS, control_route_policy.ALLOWED_POST_PATHS)
        self.assertIs(self.app._LOCKED_GET_PATHS, control_route_policy.LOCKED_GET_PATHS)
        self.assertIs(self.app._LOCKED_POST_PATHS, control_route_policy.LOCKED_POST_PATHS)
        self.assertIs(
            self.app._LOCKED_ROUTE_PREFIXES,
            control_route_policy.LOCKED_ROUTE_PREFIXES,
        )

    def test_every_allowed_get_route_has_a_handler(self) -> None:
        for path in sorted(ALLOWED_GET_PATHS):
            with self.subTest(path=path):
                status, data = _get(self.app, path)
                self.assertNotEqual(status, 404, (path, data))
                self.assertNotEqual(status, 500, (path, data))

    def test_lock_policy_covers_backup_private_and_preset_routes(self) -> None:
        locked_prefixes = tuple(self.app._LOCKED_ROUTE_PREFIXES)
        for route in sorted(ALLOWED_GET_PATHS | ALLOWED_POST_PATHS):
            method = "GET" if route in ALLOWED_GET_PATHS else "POST"
            if any(route == prefix or route.startswith(prefix + "/") for prefix in locked_prefixes):
                with self.subTest(method=method, route=route):
                    self.assertTrue(self.app._is_locked_route(route, method))
        for route in sorted(self.app._LOCKED_GET_PATHS | self.app._LOCKED_POST_PATHS):
            with self.subTest(duplicate=route):
                self.assertFalse(
                    any(
                        route == prefix or route.startswith(prefix + "/")
                        for prefix in locked_prefixes
                    ),
                    f"{route} is already locked by a prefix",
                )
        for route in sorted(ALLOWED_POST_PATHS):
            if route.startswith("/api/backup/"):
                with self.subTest(route=route):
                    self.assertTrue(self.app._is_locked_route(route, "POST"))
        for route in ("/api/backup/status", "/api/backup/schedule"):
            self.assertTrue(self.app._is_locked_route(route, "GET"))
        for route in (
            "/api/chat/history",
            "/api/chat/threads",
            "/api/trash",
            "/api/trash/preview",
            "/api/learning/export",
            "/api/model/chat/stream",
        ):
            self.assertTrue(self.app._is_locked_route(route, "GET"))
        self.assertFalse(self.app._is_locked_route("/api/search", "GET"))
        self.assertFalse(self.app._is_locked_route("/api/search", "POST"))
        self.assertTrue(self.app._is_locked_route("/api/field-mode/presets", "GET"))
        self.assertTrue(self.app._is_locked_route("/api/field-mode/presets/save", "POST"))
        self.assertTrue(self.app._is_locked_route("/api/field-mode/presets/delete", "POST"))


class SecurityAutofixRouteTests(FollowupCase):
    def test_autofix_requires_confirmation_and_records_ai_report(self) -> None:
        status, data = _post(self.app, "/api/security/autofix", {})
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app, "/api/security/autofix", {"confirm": True, "extra": 1}
        )
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app, "/api/security/autofix", {"confirm": "yes"}
        )
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app, "/api/security/autofix", {"confirm": True, "actions": "bad"}
        )
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app,
            "/api/security/autofix",
            {"confirm": True, "actions": ["run_shell"]},
        )
        self.assertEqual(status, 400, data)

        # A plain-text secret in the workspace gives the review a real issue.
        (self.root / "notes.txt").write_text(
            'api_key = "testsecret123"\n', encoding="utf-8"
        )
        self.provider.reply = json.dumps(
            {
                "summary": "The workspace has an exposed key.",
                "actions": [],
                "manual_steps": ["Remove the exposed test key from notes.txt."],
            }
        )
        status, security_payload = _get(self.app, "/api/security")
        self.assertEqual(status, 200, security_payload)
        self.assertTrue(security_payload["has_issues"])
        self.assertIsInstance(security_payload["autofix_actions"], list)
        status, data = _post(
            self.app,
            "/api/security/autofix",
            {"confirm": True, "actions": ["tighten_permissions"]},
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data.get("ok"))
        self.assertTrue(data["ai_used"])
        self.assertEqual(data["summary"], "The workspace has an exposed key.")
        self.assertIn(data["status"], ("manual", "partial"))
        self.assertTrue(data["remaining_issues"])
        self.assertTrue(data["stored"])
        self.assertTrue(
            any("Remove the exposed test key" in step for step in data["manual_steps"])
        )
        self.assertNotIn("testsecret123", json.dumps(data))
        self.assertGreaterEqual(len(self.provider.calls), 1)

        status, payload = _get(self.app, "/api/security")
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["autofix"]["id"], data["id"])
        self.assertEqual(payload["autofix"]["status"], data["status"])
        report_path = self.root / ".offgrid/command-center/security-autofix.json"
        self.assertTrue(report_path.is_file())
        saved = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertNotIn("testsecret123", json.dumps(saved))

    def test_autofix_redacts_confirmed_workspace_secret(self) -> None:
        notes = self.root / "notes.txt"
        notes.write_text('api_key = "testsecret123"\n', encoding="utf-8")
        status, payload = _get(self.app, "/api/security")
        self.assertEqual(status, 200, payload)
        action_ids = [item["id"] for item in payload["autofix_actions"]]
        self.assertIn("redact_workspace_secrets", action_ids)
        self.provider.reply = json.dumps(
            {
                "summary": "Redact the exposed workspace key.",
                "actions": ["redact_workspace_secrets"],
                "manual_steps": ["Rotate the key and update the app config."],
            }
        )
        status, data = _post(
            self.app,
            "/api/security/autofix",
            {"confirm": True, "actions": ["redact_workspace_secrets"]},
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["steps"][0]["action"], "redact_workspace_secrets")
        self.assertTrue(data["steps"][0]["ok"])
        self.assertIn(data["status"], ("fixed", "partial"))
        text = notes.read_text(encoding="utf-8")
        self.assertNotIn("testsecret123", text)
        self.assertIn("REDACTED", text)
        self.assertTrue(data["undo_ids"])
        self.assertNotIn("testsecret123", json.dumps(data))
        status, payload = _get(self.app, "/api/security")
        self.assertEqual(status, 200, payload)
        texts = [item.get("detail", "") for item in payload["review"]["checks"]]
        self.assertFalse(any("secret or posture finding" in item for item in texts))
        report_path = self.root / ".offgrid/command-center/security-autofix.json"
        self.assertNotIn("testsecret123", report_path.read_text(encoding="utf-8"))

    def test_autofix_route_is_not_locked_and_handles_no_model(self) -> None:
        self.assertFalse(self.app._is_locked_route("/api/security/autofix", "POST"))
        self.runtime.fail_start = True
        (self.root / "notes.txt").write_text(
            'api_key = "testsecret123"\n', encoding="utf-8"
        )
        status, data = _post(self.app, "/api/security/autofix", {"confirm": True})
        self.assertEqual(status, 200, data)
        self.assertFalse(data["ai_used"])
        self.assertTrue(data["ai_note"])
        self.assertIn(data["status"], ("fixed", "manual", "partial"))
        self.assertIn("REDACTED", (self.root / "notes.txt").read_text(encoding="utf-8"))


class PresetApiTests(FollowupCase):
    def test_presets_save_list_update_delete_and_validate(self) -> None:
        status, data = _get(self.app, "/api/field-mode/presets")
        self.assertEqual(status, 200, data)
        self.assertEqual(data.get("presets"), [])

        body = {
            "name": "Winter kit",
            "title": "Winter packet",
            "cards": ["water"],
            "checklists": ["before_work"],
            "note_paths": [],
            "manual_ids": [],
            "manual_lines": 12,
        }
        status, saved = _post(self.app, "/api/field-mode/presets/save", body)
        self.assertEqual(status, 200, saved)
        preset = saved["preset"]
        self.assertTrue(preset["id"])
        self.assertEqual(preset["name"], "Winter kit")
        self.assertEqual(preset["cards"], ["water"])
        self.assertEqual(preset["manual_lines"], 12)
        self.assertFalse(preset["private_items"])
        preset_path = self.root / ".offgrid" / "command-center" / "field-packet-presets.json"
        self.assertTrue(preset_path.is_file())

        status, duplicate = _post(
            self.app, "/api/field-mode/presets/save", {**body, "name": "winter kit"}
        )
        self.assertEqual(status, 400, duplicate)
        self.assertIn("already exists", str(duplicate.get("error", "")).lower())

        status, updated = _post(
            self.app,
            "/api/field-mode/presets/save",
            {**body, "id": preset["id"], "name": "Winter kit", "title": "Updated title", "cards": ["fire"]},
        )
        self.assertEqual(status, 200, updated)
        self.assertEqual(updated["preset"]["title"], "Updated title")
        self.assertEqual(updated["preset"]["cards"], ["fire"])
        self.assertEqual(updated["count"], 1)

        status, bad = _post(
            self.app,
            "/api/field-mode/presets/save",
            {**body, "name": "Empty", "cards": [], "checklists": []},
        )
        self.assertEqual(status, 400, bad)
        status, bad = _post(
            self.app, "/api/field-mode/presets/save", {**body, "name": "Bad", "extra": True}
        )
        self.assertEqual(status, 400, bad)
        status, bad = _post(
            self.app, "/api/field-mode/presets/save", {**body, "name": "Bad", "manual_lines": 0}
        )
        self.assertEqual(status, 400, bad)
        for bad_selection in (
            {"cards": ["missing_card"], "checklists": []},
            {"cards": [], "checklists": ["missing_checklist"]},
            {"cards": ["water"], "checklists": [], "note_paths": ["../outside.md"]},
            {"cards": ["water"], "checklists": [], "manual_ids": ["missing-manual"]},
            {"cards": ["water"], "checklists": [], "title": "X" * 101},
        ):
            with self.subTest(bad_selection=bad_selection):
                status, bad = _post(
                    self.app,
                    "/api/field-mode/presets/save",
                    {"name": "Bad selection", **bad_selection},
                )
                self.assertEqual(status, 400, bad)
                self.assertNotIn("already exists", str(bad.get("error", "")).lower())

        status, denied = _post(
            self.app, "/api/field-mode/presets/delete", {"id": preset["id"]}
        )
        self.assertEqual(status, 400, denied)
        status, deleted = _post(
            self.app,
            "/api/field-mode/presets/delete",
            {"id": preset["id"], "confirm": True},
        )
        self.assertEqual(status, 200, deleted)
        self.assertEqual(deleted["presets"], [])
        status, missing = _post(
            self.app,
            "/api/field-mode/presets/save",
            {**body, "id": "fp-missing", "name": "Winter kit"},
        )
        self.assertEqual(status, 400, missing)
        self.assertFalse(preset_path.read_text(encoding="utf-8").find("Winter kit") >= 0)

    def test_presets_are_locked_encrypted_and_search_stays_public_only(self) -> None:
        status, note = _post(
            self.app,
            "/api/library/save",
            {"title": "PRIVATE PRESET NOTE", "text": "PRIVATE-PRESET-BODY", "tags": []},
        )
        self.assertEqual(status, 200, note)
        manual_source = Path(self.tmp.name) / "preset-manual.txt"
        manual_source.write_text("Preset manual excerpt text.\n", encoding="utf-8")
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
        status, saved = _post(
            self.app,
            "/api/field-mode/presets/save",
            {
                "name": "Private preset",
                "cards": ["water"],
                "checklists": [],
                "note_paths": [note["path"]],
                "manual_ids": [manual_id],
                "manual_lines": 20,
            },
        )
        self.assertEqual(status, 200, saved)
        self.assertTrue(saved["preset"]["private_items"])
        preset_path = self.root / ".offgrid" / "command-center" / "field-packet-presets.json"
        before = preset_path.read_text(encoding="utf-8")
        self.assertIn(note["path"], before)
        self.assertIn(manual_id, before)

        password = "preset lock password 123"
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
        raw = preset_path.read_bytes()
        self.assertTrue(raw.startswith(b"OFFGRID-LOCK-1\n"))
        self.assertNotIn(note["path"].encode("utf-8"), raw)
        self.assertNotIn(manual_id.encode("utf-8"), raw)

        status, blocked = _get(self.app, "/api/field-mode/presets")
        self.assertEqual(status, 423, blocked)
        self.assertTrue(blocked.get("locked"))
        for path, body in (
            (
                "/api/field-mode/presets/save",
                {"name": "New", "cards": ["water"], "checklists": []},
            ),
            (
                "/api/field-mode/presets/delete",
                {"id": saved["preset"]["id"], "confirm": True},
            ),
        ):
            status, blocked = _post(self.app, path, body)
            self.assertEqual(status, 423, (path, blocked))
            self.assertTrue(blocked.get("locked"))

        status, found = _get(self.app, "/api/search?q=PRIVATE%20PRESET%20NOTE")
        self.assertEqual(status, 200, found)
        self.assertTrue(found.get("public_only"))
        self.assertEqual(found["groups"]["notes"], [])
        self.assertEqual(found["groups"]["manuals"], [])
        self.assertNotIn("PRIVATE PRESET NOTE", json.dumps(found["groups"]))
        self.assertNotIn("PRIVATE-PRESET-BODY", json.dumps(found))
        status, public = _get(self.app, "/api/search?q=water")
        self.assertEqual(status, 200, public)
        self.assertTrue(public.get("public_only"))
        self.assertTrue(public.get("notice"))
        self.assertTrue(public["groups"]["field"])
        self.assertEqual(public["groups"]["notes"], [])
        self.assertEqual(public["groups"]["manuals"], [])

        status, data = _post(self.app, "/api/lock/unlock", {"password": password})
        self.assertEqual(status, 200, data)
        status, listed = _get(self.app, "/api/field-mode/presets")
        self.assertEqual(status, 200, listed)
        self.assertEqual(listed["presets"][0]["name"], "Private preset")
        self.assertEqual(listed["presets"][0]["note_paths"], [note["path"]])
        status, found_after = _get(self.app, "/api/search?q=PRIVATE%20PRESET%20NOTE")
        self.assertEqual(status, 200, found_after)
        self.assertFalse(found_after.get("public_only"))
        self.assertTrue(found_after["groups"]["notes"])

    def test_malformed_lock_file_blocks_private_packet_items(self) -> None:
        status, note = _post(
            self.app,
            "/api/library/save",
            {"title": "Private packet note", "text": "PRIVATE PACKET BODY", "tags": []},
        )
        self.assertEqual(status, 200, note)
        lock_path = self.root / ".offgrid" / "command-center" / "private-lock.json"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_path.write_text(
            json.dumps(
                {
                    "version": 1,
                    "enabled": True,
                    "locked": True,
                    "salt": "",
                    "verifier": "",
                    "iterations": "bad",
                    "idle_minutes": 15,
                    "lock_on_close": True,
                }
            ),
            encoding="utf-8",
        )
        status, lock_data = _get(self.app, "/api/lock/status")
        self.assertEqual(status, 200, lock_data)
        self.assertTrue(lock_data.get("locked"))
        packet_body = {
            "cards": [],
            "checklists": [],
            "note_paths": [note["path"]],
            "manual_ids": [],
        }
        status, blocked = _post(self.app, "/api/field-mode/packet", packet_body)
        self.assertEqual(status, 400, blocked)
        self.assertIn("unlock private notes", str(blocked.get("error", "")).lower())
        self.assertNotIn("PRIVATE PACKET BODY", json.dumps(blocked))
        for malformed in ("{broken json", "[]", json.dumps({"enabled": "yes", "locked": False})):
            lock_path.write_text(malformed, encoding="utf-8")
            status, lock_data = _get(self.app, "/api/lock/status")
            self.assertEqual(status, 200, lock_data)
            self.assertTrue(lock_data.get("locked"), (malformed, lock_data))
            status, blocked = _post(self.app, "/api/field-mode/packet", packet_body)
            self.assertEqual(status, 400, blocked)
            self.assertIn("unlock private notes", str(blocked.get("error", "")).lower())
            self.assertNotIn("PRIVATE PACKET BODY", json.dumps(blocked))

        original_lock = self.app.private_lock

        class BrokenLock:
            def is_locked(self) -> bool:
                raise ValueError("lock check failed")

        self.app.private_lock = BrokenLock()  # type: ignore[assignment]
        try:
            status, broken = _post(self.app, "/api/field-mode/packet", packet_body)
        finally:
            self.app.private_lock = original_lock
        self.assertEqual(status, 400, broken)
        self.assertIn("could not be checked", str(broken.get("error", "")).lower())
        self.assertNotIn("PRIVATE PACKET BODY", json.dumps(broken))

    def test_presets_file_must_not_be_a_directory(self) -> None:
        preset_path = self.root / ".offgrid" / "command-center" / "field-packet-presets.json"
        preset_path.mkdir(parents=True, exist_ok=True)
        status, data = _post(
            self.app,
            "/api/field-mode/presets/save",
            {"name": "Bad path", "cards": ["water"], "checklists": []},
        )
        self.assertEqual(status, 400, data)


if __name__ == "__main__":
    unittest.main()
