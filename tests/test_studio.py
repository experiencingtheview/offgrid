import errno
import gzip
import hashlib
import http.client
import json
import os
import tempfile
import threading
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from offgrid.config import Config
from offgrid.guide import MAX_GUIDE_BYTES
from offgrid.fleet import Fleet, FleetServer
from offgrid.hardware import Capability
from offgrid.home import HomeSetupError
from offgrid.providers import LocalProvider
from offgrid.studio import (
    StudioChatRunner,
    StudioError,
    StudioRunner,
    StudioServer,
    StudioSessionStore,
    _StaticAssetCache,
    _peer_label,
)
from offgrid.workspace import Workspace
from tests.fake_llm import serve, text
from tests.http_wire import exchange, request_bytes

ROOT = Path(__file__).resolve().parent.parent


class FakeRunner:
    def __init__(self):
        self.tasks = []
        self.home_calls = []
        self.phone_calls = []
        self.training_calls = []
        self.phone_running = False
        self.config = types.SimpleNamespace(max_tokens=2048, temperature=0.2)

    def info(self):
        return {
            "app": "OffGrid Studio",
            "workspace": str(Path("/tmp/offgrid")),
            "endpoint": "http://127.0.0.1:8080/v1",
            "model": "fake",
            "agents": [
                {"key": "coder", "name": "coder", "title": "who writes", "custom": False},
                {"key": "security", "name": "security", "title": "who audits", "custom": True},
            ],
            "warnings": [],
        }

    def run(self, task):
        self.tasks.append(task)
        return {
            "content": "done: " + task,
            "usage": {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6},
            "meta": {"changed": []},
        }

    def busy(self):
        return False

    def home_status(self):
        return {
            "available": True,
            "connected": False,
            "policy": "read-only",
            "devices": [],
            "warnings": [],
            "token_present": False,
            "recipes": [
                {
                    "id": "freezer-too-warm",
                    "title": "Freezer too warm",
                    "available": False,
                    "enabled": False,
                    "reason": "Connect a freezer temperature sensor to use this recipe.",
                }
            ],
            "defaults": {"url": "http://homeassistant.local:8123", "name": "home"},
        }

    def home_scan(self, url, token):
        self.home_calls.append(("scan", url, token))
        return {
            "ok": True,
            "url": url,
            "entities": [
                {
                    "entity_id": "light.porch",
                    "name": "Porch light",
                    "group": "Lights & switches",
                    "kind": "light",
                    "state": "off",
                    "selected": True,
                    "writable": True,
                }
            ],
            "count": 1,
            "truncated": False,
        }

    def home_preview(self, url, token, name, entities, allow_control=False):
        self.home_calls.append(("preview", url, token, name, entities, allow_control))
        return {
            "ok": True,
            "dry_run": True,
            "device": name,
            "count": len(entities),
            "entities": [{"entity_id": entities[0], "access": "read-only"}],
            "policy": "read-only",
            "changes": ["Add one device.", "Nothing is saved or enabled until you confirm."],
            "writes": [".offgrid/devices.json"],
        }

    def home_undo(self):
        self.home_calls.append(("undo",))
        return {
            "ok": True,
            "device": "cabin",
            "message": "Undid the guided connection to cabin.",
            "status": self.home_status(),
        }

    def home_connect(self, url, token, name, entities, allow_control=False):
        self.home_calls.append(("connect", url, token, name, entities, allow_control))
        return {
            "ok": True,
            "device": name,
            "points": len(entities),
            "policy": "auto" if allow_control else "read-only",
            "policy_preserved": False,
            "message": "Connected.",
            "status": self.home_status(),
        }

    def home_recipe_enable(self, recipe_id, expected_home=None, expected_entity=None):
        self.home_calls.append(
            ("recipe", recipe_id, expected_home, expected_entity)
        )
        return {
            "ok": True,
            "already_enabled": False,
            "recipe": recipe_id,
            "message": 'Enabled "' + recipe_id + '" in Home Assistant.',
            "status": self.home_status(),
        }

    def home_recipe_remove(self, recipe_id, expected_home=None, expected_entity=None):
        self.home_calls.append(
            ("recipe-remove", recipe_id, expected_home, expected_entity)
        )
        return {
            "ok": True,
            "removed": True,
            "already_removed": False,
            "recipe": recipe_id,
            "message": 'Removed "' + recipe_id + '" from Home Assistant.',
            "status": self.home_status(),
        }

    def phone_status(self):
        return {
            "available": True,
            "running": self.phone_running,
            "address": "192.168.1.20" if self.phone_running else "",
            "port": 8790 if self.phone_running else 0,
            "url": "http://192.168.1.20:8790" if self.phone_running else "",
            "paired": 1 if self.phone_running else 0,
            "pairing": None,
            "expires_in": 0,
        }

    def phone_pair(self):
        self.phone_calls.append("pair")
        self.phone_running = True
        return {
            "url": "http://192.168.1.20:8790/phone/pair?code=one-time",
            "qr_svg": '<svg xmlns="http://www.w3.org/2000/svg"></svg>',
            "expires_at": 2000000000,
            "expires_in": 600,
            "address": "192.168.1.20",
            "port": 8790,
        }

    def phone_stop(self):
        self.phone_calls.append("stop")
        self.phone_running = False
        return {"ok": True, "running": False, "paired": 0}

    def phone_shutdown(self):
        self.phone_running = False

    def _training_payload(self, message=""):
        return {
            "available": True,
            "config": {
                "software_paths": ["."],
                "hardware": False,
                "run_tests": False,
            },
            "config_path": ".offgrid/training/config.json",
            "config_warnings": [],
            "last": None,
            "comparison": None,
            "healthy_baseline": None,
            "history": [],
            "pending": [],
            "memory": {"total": 0, "pending": 0},
            "running": False,
            "message": message,
        }

    def training_status(self):
        self.training_calls.append(("status",))
        return self._training_payload()

    def training_setup(self, body):
        self.training_calls.append(("setup", body))
        payload = self._training_payload("Training setup saved.")
        payload["config"].update(body if isinstance(body, dict) else {})
        return payload

    def training_run(self):
        self.training_calls.append(("run",))
        payload = self._training_payload("Training cycle finished.")
        payload["last"] = {
            "id": "run-1",
            "timestamp": 1,
            "healthy": True,
            "checks": [],
            "software": {"files": 1, "tests": None},
            "lessons": [],
        }
        payload["comparison"] = {
            "available": True,
            "previous_id": "run-0",
            "new_failures": [],
            "fixed_failures": [],
            "test_failures": {
                "previous": 0,
                "current": 0,
                "delta": 0,
                "new": 0,
                "fixed": 0,
            },
            "new_test_failures": [],
            "fixed_test_failures": [],
            "alerts": [],
            "test_duration": {
                "previous": 1.0,
                "current": 1.2,
                "delta": 0.2,
            },
            "files": {"previous": 0, "current": 1, "delta": 1},
            "lessons": {"previous": 0, "current": 0, "delta": 0},
            "syntax_errors": {
                "previous": 0,
                "current": 0,
                "delta": 0,
                "new": [],
                "fixed": [],
            },
        }
        payload["healthy_baseline"] = {
            "available": True,
            "previous_id": "healthy-0",
            "new_failures": [],
            "fixed_failures": [],
        }
        return payload

    def training_lessons(self, action, ids):
        self.training_calls.append(("lessons", action, ids))
        return self._training_payload("Accepted 1 training lesson.")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request(port, path, method="GET", payload=None, headers=None, body=None):
    data = body if body is not None else (
        json.dumps(payload).encode("utf-8") if payload is not None else None
    )
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=data,
        method=method,
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


class FakeAIProvider:
    def __init__(self):
        self.calls = []
        self.model = "fake-model"
        self.native_tools = True

    def health(self):
        return True, ""

    def chat(self, messages, tools=None, tool_names=(), temperature=None, max_tokens=None):
        from offgrid.models import Completion

        self.calls.append(
            {
                "messages": list(messages),
                "tools": tools,
                "tool_names": tool_names,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
        )
        return Completion(
            text=f"reply {len(self.calls)}",
            prompt_tokens=7,
            completion_tokens=3,
        )


class StudioSessionStoreTests(unittest.TestCase):
    def test_sessions_survive_a_restart_and_store_only_digests(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".offgrid" / "studio-sessions.json"
            now = [1000.0]
            first = StudioSessionStore(
                path=path,
                secret="test-key",
                idle_seconds=60,
                ttl_seconds=3600,
                clock=lambda: now[0],
            )
            token = first.create()
            self.assertTrue(path.is_file())
            text = path.read_text(encoding="utf-8")
            self.assertNotIn(token, text)
            self.assertIn(hashlib.sha256(token.encode("utf-8")).hexdigest(), text)
            if os.name == "posix":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)

            # Ten idle minutes pass while Studio is stopped.  A restart gives
            # the session a fresh idle window but keeps the absolute expiry.
            now[0] += 600
            second = StudioSessionStore(
                path=path,
                secret="test-key",
                idle_seconds=60,
                ttl_seconds=3600,
                clock=lambda: now[0],
            )
            self.assertTrue(second.validate(token))
            self.assertFalse(second.validate("not-a-session"))

            now[0] = 1000.0 + 3601
            third = StudioSessionStore(
                path=path,
                secret="test-key",
                idle_seconds=60,
                ttl_seconds=3600,
                clock=lambda: now[0],
            )
            self.assertFalse(third.validate(token))

    def test_a_forged_session_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".offgrid" / "studio-sessions.json"
            token = "chosen-token"
            path.parent.mkdir(parents=True)
            path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "sessions": {
                            hashlib.sha256(token.encode("utf-8")).hexdigest(): {
                                "created": 1000.0,
                                "expires": 2000.0,
                            }
                        },
                        "mac": "0" * 64,
                    }
                ),
                encoding="utf-8",
            )
            store = StudioSessionStore(
                path=path,
                secret="test-key",
                idle_seconds=60,
                ttl_seconds=3600,
                clock=lambda: 1000.0,
            )
            self.assertFalse(store.validate(token))

    def test_logout_is_not_undone_by_a_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".offgrid" / "studio-sessions.json"
            now = [1000.0]
            first = StudioSessionStore(
                path=path,
                secret="test-key",
                idle_seconds=60,
                ttl_seconds=3600,
                clock=lambda: now[0],
            )
            token = first.create()
            first.revoke(token)
            second = StudioSessionStore(
                path=path,
                secret="test-key",
                idle_seconds=60,
                ttl_seconds=3600,
                clock=lambda: now[0],
            )
            self.assertFalse(second.validate(token))


class StudioAccessKeyFileTests(unittest.TestCase):
    def _setup_key(self, root, key="old-access-key"):
        state = Path(root) / ".offgrid"
        state.mkdir(parents=True, exist_ok=True)
        path = state / "studio-key"
        path.write_text(key + "\n", encoding="utf-8")
        if os.name == "posix":
            os.chmod(path, 0o600)
        return state, path

    def test_rotate_access_key_file_clears_saved_sessions_and_hides_keys(self):
        from offgrid.studio import load_access_key_file, rotate_access_key_file

        with tempfile.TemporaryDirectory() as tmp:
            state, path = self._setup_key(tmp)
            session_file = state / "studio-sessions.json"
            store = StudioSessionStore(
                path=session_file,
                secret="old-access-key",
                idle_seconds=60,
                ttl_seconds=3600,
                clock=lambda: 1000.0,
            )
            token = store.create()
            self.assertTrue(session_file.is_file())
            result = rotate_access_key_file(path, session_file=session_file)
            new_key = load_access_key_file(path)
            self.assertTrue(result["ok"])
            self.assertTrue(result["changed"])
            self.assertTrue(result["restart_required"])
            self.assertNotEqual(new_key, "old-access-key")
            self.assertEqual(result["sessions_file"], str(session_file))
            self.assertTrue(result["sessions_found"])
            self.assertTrue(result["sessions_cleared"])
            self.assertEqual(result["warning"], "")
            self.assertFalse(session_file.exists())
            self.assertEqual(path.read_text(encoding="utf-8"), new_key + "\n")
            if os.name == "posix":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(state.stat().st_mode & 0o777, 0o700)
            dumped = json.dumps(result)
            self.assertNotIn("old-access-key", dumped)
            self.assertNotIn(new_key, dumped)
            self.assertNotIn(token, dumped)

    def test_key_change_invalidates_saved_sessions_when_left_in_place(self):
        from offgrid.studio import load_access_key_file, rotate_access_key_file

        with tempfile.TemporaryDirectory() as tmp:
            state, path = self._setup_key(tmp)
            session_file = state / "studio-sessions.json"
            now = [1000.0]
            old_store = StudioSessionStore(
                path=session_file,
                secret="old-access-key",
                idle_seconds=60,
                ttl_seconds=3600,
                clock=lambda: now[0],
            )
            token = old_store.create()
            result = rotate_access_key_file(path)
            self.assertTrue(result["ok"])
            self.assertFalse(result["sessions_found"])
            self.assertFalse(result["sessions_cleared"])
            self.assertTrue(session_file.is_file())
            new_key = load_access_key_file(path)
            new_store = StudioSessionStore(
                path=session_file,
                secret=new_key,
                idle_seconds=60,
                ttl_seconds=3600,
                clock=lambda: now[0],
            )
            self.assertFalse(new_store.validate(token))
            # The old key still matches the unchanged session file, so an undo
            # that restores the old key also restores owner-session access.
            old_again = StudioSessionStore(
                path=session_file,
                secret="old-access-key",
                idle_seconds=60,
                ttl_seconds=3600,
                clock=lambda: now[0],
            )
            self.assertTrue(old_again.validate(token))

    def test_rotate_access_key_file_warns_when_session_cleanup_fails(self):
        from offgrid.studio import load_access_key_file, rotate_access_key_file

        with tempfile.TemporaryDirectory() as tmp:
            state, path = self._setup_key(tmp)
            session_file = state / "studio-sessions.json"
            session_file.write_text("saved sessions\n", encoding="utf-8")
            with mock.patch.object(
                Path, "unlink", side_effect=OSError("saved sessions are in use")
            ):
                result = rotate_access_key_file(path, session_file=session_file)
            self.assertTrue(result["ok"])
            self.assertTrue(result["changed"])
            self.assertTrue(result["sessions_found"])
            self.assertFalse(result["sessions_cleared"])
            self.assertIn("could not be cleared", result["warning"])
            self.assertTrue(session_file.is_file())
            self.assertNotEqual(load_access_key_file(path), "old-access-key")

    def test_rotate_access_key_file_rejects_missing_empty_and_unsafe_inputs(self):
        from offgrid.path_safety import is_link_like
        from offgrid.studio import StudioError, rotate_access_key_file

        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / ".offgrid"
            state.mkdir()
            path = state / "studio-key"
            with self.assertRaises(StudioError) as caught:
                rotate_access_key_file(path)
            self.assertIn("not found", str(caught.exception))
            path.write_text("", encoding="utf-8")
            with self.assertRaises(StudioError) as caught:
                rotate_access_key_file(path)
            self.assertIn("empty", str(caught.exception))
            path.write_text("old-access-key\n", encoding="utf-8")
            with self.assertRaises(StudioError) as caught:
                rotate_access_key_file(state)
            self.assertIn("not a regular file", str(caught.exception))

            with mock.patch(
                "offgrid.studio.is_link_like",
                side_effect=lambda item: Path(item) == path
                or is_link_like(Path(item)),
            ):
                with self.assertRaises(StudioError) as caught:
                    rotate_access_key_file(path)
            self.assertIn("symlink", str(caught.exception))
            self.assertEqual(path.read_text(encoding="utf-8"), "old-access-key\n")

            session_file = state / "studio-sessions.json"
            with mock.patch(
                "offgrid.studio.is_link_like",
                side_effect=lambda item: Path(item) == session_file
                or is_link_like(Path(item)),
            ):
                with self.assertRaises(StudioError) as caught:
                    rotate_access_key_file(path, session_file=session_file)
            self.assertIn("symlink", str(caught.exception))
            self.assertEqual(path.read_text(encoding="utf-8"), "old-access-key\n")
            with self.assertRaises(StudioError) as caught:
                rotate_access_key_file(path, session_file=path)
            self.assertIn("must not be the access key file", str(caught.exception))
            self.assertEqual(path.read_text(encoding="utf-8"), "old-access-key\n")

    def test_rotate_access_key_file_restores_previous_key_on_failure(self):
        from offgrid.studio import StudioError, load_access_key_file, rotate_access_key_file

        with tempfile.TemporaryDirectory() as tmp:
            _state, path = self._setup_key(tmp)
            before = path.read_text(encoding="utf-8")
            with mock.patch(
                "offgrid.studio.generate_access_key", return_value="new-access-key"
            ), mock.patch(
                "offgrid.studio.load_access_key_file",
                side_effect=StudioError("verification failed"),
            ):
                with self.assertRaises(StudioError) as caught:
                    rotate_access_key_file(path)
            self.assertIn("previous key was kept", str(caught.exception))
            self.assertEqual(path.read_text(encoding="utf-8"), before)
            self.assertEqual(load_access_key_file(path), "old-access-key")
            if os.name == "posix":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_rotate_access_key_file_keeps_old_file_when_first_write_fails(self):
        from offgrid.private import write_private_text as real_write_private_text
        from offgrid.studio import StudioError, rotate_access_key_file

        with tempfile.TemporaryDirectory() as tmp:
            _state, path = self._setup_key(tmp)
            before = path.read_text(encoding="utf-8")
            calls = {"count": 0}

            def flaky_write(target, text):
                calls["count"] += 1
                if calls["count"] == 1:
                    raise OSError("simulated disk failure")
                return real_write_private_text(target, text)

            with mock.patch(
                "offgrid.studio.generate_access_key", return_value="new-access-key"
            ), mock.patch(
                "offgrid.studio.write_private_text", side_effect=flaky_write
            ):
                with self.assertRaises(StudioError) as caught:
                    rotate_access_key_file(path)
            self.assertIn("previous key was kept", str(caught.exception))
            self.assertEqual(calls["count"], 2)
            self.assertEqual(path.read_text(encoding="utf-8"), before)

    def test_rotate_access_key_file_refuses_a_repeated_key_value(self):
        from offgrid.studio import StudioError, rotate_access_key_file

        with tempfile.TemporaryDirectory() as tmp:
            _state, path = self._setup_key(tmp)
            before = path.read_text(encoding="utf-8")
            with mock.patch(
                "offgrid.studio.generate_access_key", return_value="old-access-key"
            ):
                with self.assertRaises(StudioError) as caught:
                    rotate_access_key_file(path)
            self.assertIn("could not generate", str(caught.exception))
            self.assertEqual(path.read_text(encoding="utf-8"), before)

    def test_write_access_key_file_is_atomic_private_and_validates_text(self):
        from offgrid.studio import StudioError, load_access_key_file, write_access_key_file

        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / ".offgrid"
            state.mkdir()
            path = state / "studio-key"
            with self.assertRaises(StudioError) as caught:
                write_access_key_file("", "key")
            self.assertIn("required", str(caught.exception))
            with self.assertRaises(StudioError) as caught:
                write_access_key_file(path, "  ")
            self.assertIn("empty", str(caught.exception))
            with self.assertRaises(StudioError) as caught:
                write_access_key_file(path, "first\nsecond")
            self.assertIn("one line", str(caught.exception))
            with self.assertRaises(StudioError) as caught:
                write_access_key_file(state, "key")
            self.assertIn("not a regular file", str(caught.exception))
            write_access_key_file(path, "  fresh-key  ")
            self.assertEqual(load_access_key_file(path), "fresh-key")
            self.assertEqual(path.read_text(encoding="utf-8"), "fresh-key\n")
            if os.name == "posix":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(state.stat().st_mode & 0o777, 0o700)


class StudioTrainingRunnerTests(unittest.TestCase):
    """The real runner behind the training panel, without an HTTP server."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "app.py").write_text("value = 1\n", encoding="utf-8")
        self.config = Config(
            workspace=str(self.root),
            memory=True,
            color=False,
            verbose=0,
            command_policy="deny",
        )
        self.runner = StudioRunner(self.config, Workspace(str(self.root)))

    def tearDown(self):
        self.tmp.cleanup()

    def test_setup_run_and_lesson_review(self):
        setup = self.runner.training_setup(
            {
                "software_paths": ["."],
                "hardware": False,
                "run_tests": False,
                "model_summary": False,
                "keep_reports": 2,
                "test_timeout": 5,
            }
        )
        self.assertTrue(setup["config_path"])
        self.assertFalse(setup["config"]["hardware"])
        self.assertEqual(setup["config"]["keep_reports"], 2)

        result = self.runner.training_run()
        self.assertTrue(result["last"]["healthy"], result["last"])
        self.assertEqual(len(result["history"]), 1)
        pending = result["pending"]
        self.assertTrue(pending)
        lesson_id = pending[0]["id"]

        reviewed = self.runner.training_lessons("accept", [lesson_id])
        self.assertTrue(reviewed["message"].startswith("Accepted"))
        self.assertFalse(
            any(item["id"] == lesson_id for item in reviewed["pending"])
        )

    def test_status_marks_missing_setup_without_a_red_error(self):
        status = self.runner.training_status()
        self.assertFalse(status["config_ready"])
        self.assertEqual(
            status["config_notice"], "Diagnostic training is not set up yet."
        )
        self.assertEqual(status["config_warnings"], [])

        setup = self.runner.training_setup(
            {
                "software_paths": ["."],
                "hardware": False,
                "run_tests": False,
                "model_summary": False,
            }
        )
        self.assertTrue(setup["config_ready"])
        self.assertEqual(setup["config_notice"], "")
        self.assertEqual(setup["config_warnings"], [])

    def test_a_broken_config_stays_a_warning(self):
        setup = self.runner.training_setup(
            {
                "software_paths": ["."],
                "hardware": False,
                "run_tests": False,
                "model_summary": False,
            }
        )
        Path(setup["config_path"]).write_text("{not json", encoding="utf-8")
        status = self.runner.training_status()
        self.assertTrue(status["config_ready"])
        self.assertEqual(status["config_notice"], "")
        self.assertTrue(
            any("could not read training config" in item for item in status["config_warnings"])
        )

    def test_run_reports_pruned_reports(self):
        self.runner.training_setup(
            {
                "software_paths": ["."],
                "hardware": False,
                "run_tests": False,
                "model_summary": False,
                "keep_reports": 1,
                "test_timeout": 5,
            }
        )
        first = self.runner.training_run()
        self.assertEqual(first["last"]["pruned_reports"], 0)
        second = self.runner.training_run()
        self.assertEqual(second["last"]["pruned_reports"], 1)
        self.assertIn("Removed 1 old report", second["message"])

    def test_training_run_does_not_collide_with_its_own_flock_on_macos(self):
        from offgrid import training as training_module

        self.runner.training_setup(
            {
                "software_paths": ["."],
                "hardware": False,
                "run_tests": False,
                "model_summary": False,
            }
        )
        fake = types.SimpleNamespace(
            LOCK_EX=2,
            LOCK_NB=4,
            LOCK_UN=8,
            flock=mock.Mock(),
            lockf=mock.Mock(side_effect=OSError(errno.EAGAIN, "lock busy")),
        )
        with mock.patch.object(
            training_module.sys, "platform", "darwin"
        ), mock.patch.object(training_module, "_fcntl", fake):
            result = self.runner.training_run()
        self.assertTrue(result["last"]["healthy"], result["last"])
        flock_ops = [call.args[1] for call in fake.flock.call_args_list]
        self.assertIn(fake.LOCK_EX | fake.LOCK_NB, flock_ops)
        self.assertIn(fake.LOCK_UN, flock_ops)
        fake.lockf.assert_not_called()

    def test_training_lock_is_isolated_per_workspace(self):
        from offgrid.training import TrainingLock, training_paths

        setup = {
            "software_paths": ["."],
            "hardware": False,
            "run_tests": False,
            "model_summary": False,
        }
        self.runner.training_setup(setup)
        with tempfile.TemporaryDirectory() as other_tmp:
            other_root = Path(other_tmp)
            (other_root / "app.py").write_text("value = 2\n", encoding="utf-8")
            other_config = Config(
                workspace=str(other_root),
                memory=True,
                color=False,
                verbose=0,
                command_policy="deny",
            )
            other_runner = StudioRunner(other_config, Workspace(str(other_root)))
            other_runner.training_setup(setup)
            first_lock = training_paths(self.root, self.config).lock
            second_lock = training_paths(other_root, other_config).lock
            self.assertNotEqual(first_lock, second_lock)
            holder = TrainingLock(first_lock)
            holder.acquire("first test workspace")
            try:
                result = other_runner.training_run()
            finally:
                holder.release()
            self.assertTrue(result["last"]["healthy"], result["last"])

    def test_setup_rejects_non_boolean_values_and_escaping_paths(self):
        with self.assertRaises(StudioError):
            self.runner.training_setup({"hardware": "false"})
        with self.assertRaises(StudioError):
            self.runner.training_setup({"software_paths": [".."]})
        with self.assertRaises(StudioError):
            self.runner.training_setup({"interval": float("inf")})


class StudioChatRunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config = Config(
            workspace=str(self.root),
            color=False,
            verbose=0,
            command_policy="deny",
        )
        self.provider = FakeAIProvider()
        patcher = mock.patch(
            "offgrid.studio.open_provider", return_value=self.provider
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.runner = StudioChatRunner(self.config, Workspace(str(self.root)))

    def tearDown(self):
        self.tmp.cleanup()

    def test_chat_uses_the_model_without_tools_and_keeps_history(self):
        first = self.runner.run("hello")
        self.assertEqual(first["content"], "reply 1")
        self.assertEqual(first["usage"]["total_tokens"], 10)
        self.assertEqual(first["meta"]["agents"][0]["tool_calls"], 0)
        call = self.provider.calls[0]
        self.assertIsNone(call["tools"])
        self.assertEqual(call["tool_names"], ())
        self.assertEqual(call["messages"][-1].role, "user")
        self.assertEqual(call["messages"][-1].content, "hello")
        self.assertTrue(call["messages"][0].content.startswith("You are OffGrid"))
        self.assertIn("witty", call["messages"][0].content)

        second = self.runner.run("again")
        self.assertEqual(second["content"], "reply 2")
        contents = [message.content for message in self.provider.calls[1]["messages"]]
        self.assertIn("hello", contents)
        self.assertIn("reply 1", contents)
        self.assertEqual(contents[-1], "again")

    def test_a_request_can_lower_the_reply_token_limit(self):
        self.runner.run("hello", max_tokens=5)
        self.assertEqual(self.provider.calls[0]["max_tokens"], 5)

    def test_a_request_cannot_raise_the_hub_token_limit(self):
        self.runner.run("hello", max_tokens=99999)
        self.assertEqual(
            self.provider.calls[0]["max_tokens"], self.config.max_tokens
        )

    def test_fleet_wraps_the_default_model(self):
        self.config.fleet = True
        phone = Capability(
            os_name="linux",
            machine="aarch64",
            cpu_count=8,
            ram_gb=5.62,
            disk_free_gb=32.0,
            android=True,
            tier="minimal",
        )
        peer_info = {
            "name": "desk",
            "url": "http://192.168.1.50:8776",
            "tier": "capable",
            "ram_gb": 16.0,
            "vram_gb": 0.0,
            "models": ["peer-model"],
            "last_error": "",
        }
        peer = types.SimpleNamespace(
            name="desk",
            url=peer_info["url"],
            last_error="",
            as_dict=lambda: dict(peer_info),
        )
        with mock.patch("offgrid.fleet.Fleet") as fleet_class, mock.patch(
            "offgrid.fleet.FleetProvider"
        ) as fleet_provider, mock.patch.object(
            self.runner, "_capability_for", return_value=phone
        ):
            registry = fleet_class.return_value.load.return_value
            registry.peers = [peer]
            fleet_provider.return_value.local = self.provider
            fleet_provider.return_value.chat_on_peer.return_value = mock.Mock(
                text="peer reply", prompt_tokens=2, completion_tokens=1
            )
            result = self.runner.run("explain why this plan fails")

        self.assertTrue(result["content"].startswith("peer reply"))
        self.assertIn("Computed on desk (LAN peer)", result["content"])
        local, fleet, config = fleet_provider.call_args.args
        self.assertIs(local, self.provider)
        self.assertIs(fleet, registry)
        self.assertIs(config, self.config)
        self.assertEqual(result["meta"]["tier"]["active"], "desk")
        self.assertEqual(result["meta"]["tier"]["phone_keeps"], ["alerts", "voice"])

    def test_fleet_is_reported_on_the_hub(self):
        self.config.fleet = True
        info = self.runner.info()
        self.assertTrue(any("Fleet is on" in item for item in info["warnings"]))
        self.assertTrue(
            any("no peer is registered" in item for item in info["warnings"])
        )

    def test_fleet_warning_names_the_registered_peer(self):
        self.config.fleet = True
        Fleet(self.config).add("desk", "http://127.0.0.1:9", token="shared")

        info = self.runner.info()

        self.assertTrue(
            any("tries desk first" in item for item in info["warnings"])
        )

    def test_the_hub_warning_uses_the_registry_the_provider_loaded(self):
        self.config.fleet = True
        self.runner._provider("", self.config)
        Fleet(self.config).add("new", "http://127.0.0.1:9", token="shared")

        info = self.runner.info()

        # A peer added after the provider loaded must show up live, without a
        # hub restart.
        self.assertTrue(any("new" in item for item in info["warnings"]))
        self.assertFalse(
            any("no peer is registered" in item for item in info["warnings"])
        )

    def test_fleet_warning_without_a_model_asks_for_a_peer(self):
        self.config.fleet = True
        self.config.model_deferred = True

        info = self.runner.info()

        warnings = " ".join(info["warnings"])
        self.assertIn("no phone model is configured", warnings)
        self.assertNotIn("The phone's model answers", warnings)

    def test_reply_labels_remove_markup(self):
        self.assertEqual(_peer_label("desk_*main`\nnow"), "desk main now")

    def test_a_named_model_stays_local_when_fleet_is_on(self):
        self.config.fleet = True
        provider = self.runner._provider("named", self.config)

        self.assertIs(provider, self.provider)
        self.assertFalse(hasattr(provider, "last_route"))

    def test_info_describes_one_ai_and_no_optional_panels(self):
        info = self.runner.info()
        self.assertEqual(info["mode"], "chat-only")
        self.assertEqual(len(info["agents"]), 1)
        self.assertEqual(info["agents"][0]["key"], "ai")
        self.assertEqual(info["agents"][0]["tools"], [])
        self.assertFalse(hasattr(self.runner, "home_status"))
        self.assertFalse(hasattr(self.runner, "training_status"))
        self.assertFalse(hasattr(self.runner, "phone_status"))
        self.assertTrue(any("Chat-only hub" in item for item in info["warnings"]))

    def test_server_marks_optional_panels_unavailable(self):
        server = StudioServer("127.0.0.1", 0, self.runner)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            status, _, _ = request(server.port, "/v1/offgrid/home")
            self.assertEqual(status, 503)
            status, _, _ = request(server.port, "/v1/offgrid/mechanic")
            self.assertEqual(status, 503)
            status, _, body = request(server.port, "/v1/offgrid/info")
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["mode"], "chat-only")
            status, _, body = request(server.port, "/v1/offgrid/fleet")
            self.assertEqual(status, 200)
            fleet = json.loads(body)
            self.assertFalse(fleet["enabled"])
            self.assertEqual(fleet["peers"], [])
            status, _, body = request(
                server.port,
                "/v1/chat/completions",
                "POST",
                {"messages": [{"role": "user", "content": "hello"}]},
            )
            self.assertEqual(status, 200)
            self.assertEqual(
                json.loads(body)["choices"][0]["message"]["content"],
                "reply 1",
            )
        finally:
            server.stop()
            thread.join(timeout=2)

    def test_server_applies_max_tokens_and_rejects_zero(self):
        server = StudioServer("127.0.0.1", 0, self.runner)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            status, _, _ = request(
                server.port,
                "/v1/chat/completions",
                "POST",
                {"messages": [{"role": "user", "content": "short"}], "max_tokens": 5},
            )
            self.assertEqual(status, 200)
            self.assertEqual(self.provider.calls[-1]["max_tokens"], 5)

            status, _, _ = request(
                server.port,
                "/v1/chat/completions",
                "POST",
                {
                    "messages": [{"role": "user", "content": "streamed"}],
                    "max_tokens": 6,
                    "stream": True,
                },
            )
            self.assertEqual(status, 200)
            self.assertEqual(self.provider.calls[-1]["max_tokens"], 6)

            status, _, _ = request(
                server.port,
                "/v1/chat/completions",
                "POST",
                {"messages": [{"role": "user", "content": "bad"}], "max_tokens": 0},
            )
            self.assertEqual(status, 400)
            self.assertEqual(len(self.provider.calls), 2)
        finally:
            server.stop()
            thread.join(timeout=2)

    def test_server_matches_the_page_token_limit_rules(self):
        server = StudioServer("127.0.0.1", 0, self.runner)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            # The bundled chat page sends -1 for "no limit". The hub limit
            # still applies.
            for stream in (False, True):
                status, _, _ = request(
                    server.port,
                    "/v1/chat/completions",
                    "POST",
                    {
                        "messages": [{"role": "user", "content": "hi"}],
                        "max_tokens": -1,
                        "stream": stream,
                    },
                )
                self.assertEqual(status, 200)
                self.assertEqual(
                    self.provider.calls[-1]["max_tokens"], self.config.max_tokens
                )

            status, _, _ = request(
                server.port,
                "/v1/chat/completions",
                "POST",
                {
                    "messages": [{"role": "user", "content": "alias"}],
                    "max_completion_tokens": 7,
                },
            )
            self.assertEqual(status, 200)
            self.assertEqual(self.provider.calls[-1]["max_tokens"], 7)

            status, _, _ = request(
                server.port,
                "/v1/chat/completions",
                "POST",
                {
                    "messages": [{"role": "user", "content": "whole float"}],
                    "max_tokens": 5.0,
                },
            )
            self.assertEqual(status, 200)
            self.assertEqual(self.provider.calls[-1]["max_tokens"], 5)

            calls = len(self.provider.calls)
            for bad in (0, -5, 5.9, "7", True, float("inf"), float("nan")):
                with self.subTest(bad=bad):
                    status, _, _ = request(
                        server.port,
                        "/v1/chat/completions",
                        "POST",
                        {
                            "messages": [{"role": "user", "content": "bad"}],
                            "max_tokens": bad,
                        },
                    )
                    self.assertEqual(status, 400)
            self.assertEqual(len(self.provider.calls), calls)

            status, _, _ = request(server.port, "/health", "GET")
            self.assertEqual(status, 200)
        finally:
            server.stop()
            thread.join(timeout=2)


class StudioChatFleetTests(unittest.TestCase):
    """The hub hands chat to a real fleet peer, and the reply says where it ran."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "peer").mkdir()

        self.peer_model = serve([], default=text("answered by the peer"))
        self.addCleanup(self.peer_model.stop)
        peer_config = Config(
            endpoint=self.peer_model.url,
            model="peer-model",
            workspace=str(self.root / "peer"),
            color=False,
            verbose=0,
        )
        self.server = FleetServer(
            peer_config,
            LocalProvider(peer_config),
            token="shared",
            port=0,
            name="desk",
        )
        self.addCleanup(self.server.stop)
        port = self.server.start(host="127.0.0.1")

        self.local_model = serve([], default=text("answered here"))
        self.addCleanup(self.local_model.stop)
        self.config = Config(
            endpoint=self.local_model.url,
            model="local-model",
            workspace=str(self.root),
            color=False,
            verbose=0,
            command_policy="deny",
            fleet=True,
            fleet_timeout=10,
        )
        fleet = Fleet(self.config).load()
        fleet.add("desk", f"http://127.0.0.1:{port}", token="shared")
        self.runner = StudioChatRunner(self.config, Workspace(str(self.root)))
        # A phone tier makes the registered desk the higher workhorse layer,
        # so hard questions hand up to it on any test machine.
        phone = Capability(
            os_name="linux",
            machine="aarch64",
            cpu_count=8,
            ram_gb=5.62,
            disk_free_gb=32.0,
            android=True,
            tier="minimal",
        )
        capability = mock.patch.object(
            self.runner, "_capability_for", return_value=phone
        )
        capability.start()
        self.addCleanup(capability.stop)
        self.hard = "explain why this plan fails"

    def test_a_peer_answers_and_the_reply_says_so(self):
        result = self.runner.run(self.hard)

        self.assertTrue(result["content"].startswith("answered by the peer"))
        self.assertIn("Computed on desk (LAN peer)", result["content"])
        self.assertEqual(self.local_model.requests, [])
        tier = result["meta"]["tier"]
        self.assertEqual(tier["decision"]["route"], "lan")
        self.assertEqual(tier["active"], "desk")
        self.assertEqual(tier["phone_keeps"], ["alerts", "voice"])

    def test_a_dead_peer_falls_back_and_the_reply_says_phone(self):
        self.server.stop()

        result = self.runner.run(self.hard)

        self.assertTrue(result["content"].startswith("answered here"))
        self.assertIn("Computed on this phone", result["content"])
        self.assertIn("desk did not answer", result["content"])
        tier = result["meta"]["tier"]
        self.assertEqual(tier["active"], "local")
        self.assertEqual(tier["attempts"][0]["layer"], "desk")
        self.assertIn("handed down", tier["decision"]["reason"])

    def test_hello_stays_local_even_when_a_peer_is_up(self):
        result = self.runner.run("hello")

        self.assertTrue(result["content"].startswith("answered here"))
        self.assertIn("Computed on this phone", result["content"])
        self.assertEqual(len(self.local_model.requests), 1)
        tier = result["meta"]["tier"]
        self.assertEqual(tier["decision"]["route"], "local")
        self.assertEqual(tier["active"], "local")
        self.assertEqual(tier["attempts"], [])

    def test_alerts_and_voice_stay_local_even_when_they_look_hard(self):
        result = self.runner.run("voice alert: explain why the plan changed")

        self.assertTrue(result["content"].startswith("answered here"))
        self.assertEqual(len(self.local_model.requests), 1)
        self.assertEqual(result["meta"]["tier"]["decision"]["route"], "local")

    def test_fleet_status_reports_awake_and_asleep_peers(self):
        fleet = Fleet(self.config).load()
        fleet.add("asleep", "http://127.0.0.1:9")

        status = self.runner.fleet_status()

        self.assertTrue(status["enabled"])
        peers = {peer["name"]: peer for peer in status["peers"]}
        self.assertTrue(peers["desk"]["awake"])
        self.assertTrue(peers["desk"]["reachable"])
        self.assertFalse(peers["asleep"]["awake"])
        self.assertFalse(peers["asleep"]["reachable"])
        self.assertTrue(status["any_awake"])

    def test_fleet_status_reports_a_reachable_peer_without_a_model(self):
        # A peer that answers but has no loaded model is reachable, not awake.
        # The LAN peers panel turns this pair into its "no model" state.
        self.server.provider.models = lambda: []

        status = self.runner.fleet_status()

        self.assertTrue(status["enabled"])
        peer = status["peers"][0]
        self.assertEqual(peer["name"], "desk")
        self.assertTrue(peer["reachable"])
        self.assertFalse(peer["awake"])
        self.assertEqual(peer["models"], [])
        self.assertFalse(status["any_awake"])

    def test_fleet_status_uses_the_registry_the_hub_will_use(self):
        self.runner._fleet_registry()
        later = Fleet(self.config).load()
        later.add("late", "http://127.0.0.1:9")

        status = self.runner.fleet_status()

        # The registry reloads on change, so a peer added by another process
        # appears in the hub panel without restarting Studio.
        self.assertEqual(
            sorted(peer["name"] for peer in status["peers"]), ["desk", "late"]
        )

    def test_the_hub_page_endpoint_reports_the_peer_state(self):
        server = StudioServer("127.0.0.1", 0, self.runner)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            status, _, body = request(server.port, "/v1/offgrid/fleet")
            self.assertEqual(status, 200)
            payload = json.loads(body)
            self.assertTrue(payload["enabled"])
            self.assertEqual(
                [peer["name"] for peer in payload["peers"]], ["desk"]
            )
            self.assertTrue(payload["peers"][0]["awake"])
        finally:
            server.stop()
            thread.join(timeout=2)


class StudioMechanicTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = Config(
            workspace=str(self.root),
            color=False,
            verbose=0,
            command_policy="deny",
        )
        self.runner = StudioRunner(self.config, Workspace(str(self.root)))
        self.server = StudioServer("127.0.0.1", 0, self.runner)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.port

    def tearDown(self):
        self.server.stop()
        self.thread.join(timeout=2)

    def test_add_diagnose_and_remove_equipment(self):
        status, _, body = request(self.port, "/v1/offgrid/mechanic")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["count"], 0)

        status, _, body = request(
            self.port,
            "/v1/offgrid/mechanic/add",
            "POST",
            {
                "name": "Work Truck",
                "kind": "vehicle",
                "make": "Ford",
                "model": "F-150",
                "vin": "1FTFW1E50MFA00001",
                "manual": "https://www.ford.com/support/owner-manuals",
            },
        )
        self.assertEqual(status, 200, body)
        saved = json.loads(body)["equipment"]
        self.assertEqual(saved["vin"], "1FTFW1E50MFA00001")

        status, _, body = request(self.port, "/v1/offgrid/mechanic")
        self.assertEqual(status, 200)
        snapshot = json.loads(body)
        self.assertEqual(snapshot["count"], 1)
        self.assertEqual(snapshot["equipment"][0]["last_checked"], "")
        self.assertTrue(snapshot["equipment"][0]["recheck"]["due"])

        status, _, body = request(
            self.port,
            "/v1/offgrid/mechanic/diagnose",
            "POST",
            {"id": saved["id"], "symptom": "will not start"},
        )
        self.assertEqual(status, 200, body)
        plan = json.loads(body)
        self.assertTrue(plan["safety"])
        self.assertTrue(plan["steps"])
        self.assertEqual(plan["equipment"]["id"], saved["id"])

        status, _, body = request(
            self.port,
            "/v1/offgrid/mechanic/remove",
            "POST",
            {"id": saved["id"]},
        )
        self.assertEqual(status, 200, body)
        status, _, body = request(self.port, "/v1/offgrid/mechanic")
        self.assertEqual(json.loads(body)["count"], 0)

    def test_bad_equipment_is_a_readable_400(self):
        status, _, body = request(
            self.port,
            "/v1/offgrid/mechanic/add",
            "POST",
            {"name": "Bad VIN", "kind": "vehicle", "vin": "VIN123"},
        )

        self.assertEqual(status, 400)
        self.assertIn("VIN", json.loads(body)["error"]["message"])

    def test_online_recall_requires_consent(self):
        status, _, body = request(
            self.port,
            "/v1/offgrid/mechanic/add",
            "POST",
            {
                "name": "Work Truck",
                "kind": "vehicle",
                "year": "2021",
                "make": "Ford",
                "model": "F-150",
            },
        )
        self.assertEqual(status, 200, body)
        ident = json.loads(body)["equipment"]["id"]

        status, _, body = request(
            self.port,
            "/v1/offgrid/mechanic/recalls",
            "POST",
            {"id": ident},
        )

        self.assertEqual(status, 400)
        self.assertIn("consent", json.loads(body)["error"]["message"].lower())

    def test_online_recall_returns_nhtsa_results_after_consent(self):
        status, _, body = request(
            self.port,
            "/v1/offgrid/mechanic/add",
            "POST",
            {
                "name": "Work Truck",
                "kind": "vehicle",
                "year": "2021",
                "make": "Ford",
                "model": "F-150",
            },
        )
        self.assertEqual(status, 200, body)
        ident = json.loads(body)["equipment"]["id"]
        payload = {
            "Count": 1,
            "results": [
                {
                    "NHTSACampaignNumber": "21V986000",
                    "Component": "POWER TRAIN:DRIVELINE:DRIVESHAFT",
                    "Summary": "The driveshaft may fracture.",
                    "parkIt": False,
                }
            ],
        }

        with mock.patch("offgrid.mechanic._fetch_json", return_value=payload):
            status, _, body = request(
                self.port,
                "/v1/offgrid/mechanic/recalls",
                "POST",
                {"id": ident, "consent": True},
            )

        self.assertEqual(status, 200, body)
        result = json.loads(body)
        self.assertTrue(result["online"])
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["results"][0]["id"], "21V986000")
        self.assertEqual(result["consent"]["fields"], ["Year", "Make", "Model"])
        self.assertTrue(result["last_checked"])
        self.assertEqual(result["equipment"]["last_checked"], result["last_checked"])
        self.assertFalse(result["equipment"]["recheck"]["due"])

        status, _, body = request(self.port, "/v1/offgrid/mechanic")
        self.assertEqual(status, 200, body)
        snapshot = json.loads(body)
        self.assertEqual(
            snapshot["equipment"][0]["last_checked"], result["last_checked"]
        )
        self.assertFalse(snapshot["equipment"][0]["recheck"]["due"])
        stored = (self.root / ".offgrid" / "mechanic.json").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("21V986000", stored)
        self.assertNotIn("urgent_warning", stored)
        self.assertNotIn("recall", stored)

    def test_online_recall_is_off_when_offline_mode_is_on(self):
        status, _, body = request(
            self.port,
            "/v1/offgrid/mechanic/add",
            "POST",
            {"name": "Camp Generator", "kind": "generator", "make": "Generac", "model": "GP6500"},
        )
        self.assertEqual(status, 200, body)
        ident = json.loads(body)["equipment"]["id"]
        self.config.offline = True

        status, _, body = request(self.port, "/v1/offgrid/mechanic")
        self.assertEqual(status, 200)
        self.assertFalse(json.loads(body)["online_allowed"])

        with mock.patch("offgrid.mechanic._fetch_json") as fetch:
            status, _, body = request(
                self.port,
                "/v1/offgrid/mechanic/recalls",
                "POST",
                {"id": ident, "consent": True},
            )

        self.assertEqual(status, 200, body)
        result = json.loads(body)
        self.assertFalse(result["online"])
        self.assertFalse(result["sent"])
        self.assertIn("no data was sent", result["message"].lower())
        fetch.assert_not_called()

        self.config.offline = False
        self.config.network = "deny"
        status, _, body = request(self.port, "/v1/offgrid/mechanic")
        self.assertEqual(status, 200)
        self.assertFalse(json.loads(body)["online_allowed"])

        with mock.patch("offgrid.mechanic._fetch_json") as fetch:
            status, _, body = request(
                self.port,
                "/v1/offgrid/mechanic/recalls",
                "POST",
                {"id": ident, "consent": True},
            )

        self.assertEqual(status, 200, body)
        result = json.loads(body)
        self.assertFalse(result["online"])
        self.assertFalse(result["sent"])
        self.assertIn("no data was sent", result["message"].lower())
        fetch.assert_not_called()

    def test_training_loads_cited_lessons_into_the_review_queue(self):
        status, _, body = request(
            self.port,
            "/v1/offgrid/mechanic/train",
            "POST",
            {"accept": False},
        )
        self.assertEqual(status, 200, body)
        result = json.loads(body)
        self.assertGreaterEqual(result["available"], 30)
        self.assertGreaterEqual(result["pending"], 30)
        self.assertFalse(result["accepted"])

        status, _, body = request(self.port, "/v1/offgrid/training")
        self.assertEqual(status, 200, body)
        training = json.loads(body)
        self.assertTrue(training["pending"])
        sources = {item["source"] for item in training["pending"]}
        self.assertTrue(any(source.startswith("training:mechanic:") for source in sources))
        for item in training["pending"]:
            self.assertTrue(item["url"].startswith("https://"), item)
            self.assertTrue(item["publisher"], item)
            self.assertTrue(item["title"], item)

    def test_training_rejects_a_pending_lesson(self):
        status, _, body = request(
            self.port,
            "/v1/offgrid/mechanic/train",
            "POST",
            {"accept": False},
        )
        self.assertEqual(status, 200, body)

        status, _, body = request(self.port, "/v1/offgrid/training")
        self.assertEqual(status, 200, body)
        pending = json.loads(body)["pending"]
        self.assertTrue(pending)
        lesson = pending[0]["id"]

        status, _, body = request(
            self.port,
            "/v1/offgrid/training/lessons",
            "POST",
            {"action": "reject", "ids": [lesson]},
        )
        self.assertEqual(status, 200, body)
        result = json.loads(body)
        self.assertEqual(result["message"], "Rejected 1 training lesson(s).")
        self.assertFalse(any(item["id"] == lesson for item in result["pending"]))

    def test_training_can_accept_all_lessons_explicitly(self):
        status, _, body = request(
            self.port,
            "/v1/offgrid/mechanic/train",
            "POST",
            {"accept": True},
        )
        self.assertEqual(status, 200, body)
        result = json.loads(body)
        self.assertTrue(result["accepted"])
        self.assertGreaterEqual(result["available"], 30)
        self.assertEqual(result["pending"], 0)

    def test_training_rejects_a_non_boolean_accept_flag(self):
        status, _, body = request(
            self.port,
            "/v1/offgrid/mechanic/train",
            "POST",
            {"accept": "yes"},
        )
        self.assertEqual(status, 400, body)
        self.assertIn("true or false", json.loads(body)["error"]["message"])


class StudioGuideTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = Config(
            workspace=str(self.root),
            color=False,
            verbose=0,
            command_policy="deny",
        )
        self.runner = StudioRunner(self.config, Workspace(str(self.root)))
        self.server = StudioServer("127.0.0.1", 0, self.runner)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.port

    def tearDown(self):
        self.server.stop()
        self.thread.join(timeout=2)

    def _transcript(self):
        path = self.root / "roof-vent-tutorial.txt"
        path.write_text(
            "Parts: vent fan, butyl tape\n"
            "Tools: drill, screwdriver\n"
            "1. Turn off the battery disconnect.\n"
            "2. Install the vent fan on the roof.\n"
            "Warning: use a stable ladder and a spotter.\n"
            "Connect the generator to the house panel without a transfer switch.\n",
            encoding="utf-8",
        )
        return path

    def _save_guide_progress(
        self, guide, session, revision, marks, base_marks, base_revision
    ):
        status, _, body = request(
            self.port,
            "/v1/offgrid/guides/progress",
            "POST",
            {
                "path": guide["relative_path"],
                "sha256": guide["sha256"],
                "generation": guide["generation"],
                "session": session,
                "revision": revision,
                "base_revision": base_revision,
                "base_marks": base_marks,
                "marks": marks,
            },
        )
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def test_builds_a_guide_from_a_saved_transcript_and_lists_it(self):
        self._transcript()
        status, _, body = request(self.port, "/v1/offgrid/guides")
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["guides"], [])

        status, _, body = request(
            self.port,
            "/v1/offgrid/guides",
            "POST",
            {"file": "roof-vent-tutorial.txt"},
        )
        self.assertEqual(status, 200, body)
        guide = json.loads(body)
        self.assertEqual(guide["title"], "Roof Vent Tutorial")
        self.assertEqual(guide["source"], "roof-vent-tutorial.txt")
        self.assertEqual(
            guide["relative_path"], ".offgrid/guides/roof-vent-tutorial.md"
        )
        self.assertIn("Install the vent fan on the roof.", guide["steps"])
        self.assertIn("vent fan", guide["parts"])
        self.assertTrue(guide["safety"])
        self.assertTrue(guide["unsafe"])
        self.assertIn("transfer switch", guide["unsafe"][0]["reasons"][0])
        saved = self.root / ".offgrid" / "guides" / "roof-vent-tutorial.md"
        self.assertTrue(saved.is_file())
        text = saved.read_text(encoding="utf-8")
        self.assertIn("# Build guide: Roof Vent Tutorial", text)
        self.assertIn("Install the vent fan on the roof.", text)
        self.assertEqual(guide["bytes"], saved.stat().st_size)
        self.assertTrue(guide["sha256"])
        self.assertTrue(guide["generation"])

        status, _, body = request(
            self.port,
            "/v1/offgrid/guides/content?path="
            + guide["relative_path"],
        )
        self.assertEqual(status, 200, body)
        opened = json.loads(body)
        self.assertEqual(opened["title"], "Roof Vent Tutorial")
        self.assertIn("# Build guide: Roof Vent Tutorial", opened["markdown"])
        self.assertEqual(opened["bytes"], guide["bytes"])
        self.assertEqual(opened["sha256"], guide["sha256"])
        self.assertEqual(opened["generation"], guide["generation"])
        for key in (
            "title",
            "source",
            "start_checks",
            "warnings",
            "parts",
            "tools",
            "steps",
            "unsafe",
        ):
            self.assertEqual(opened["guide"][key], guide[key])
        self.assertTrue(
            all(not values for values in opened["progress"]["marks"].values())
        )

        status, _, body = request(
            self.port,
            "/v1/offgrid/guides/content?path=roof-vent-tutorial.txt",
        )
        self.assertEqual(status, 400, body)
        self.assertIn("not a saved build guide", json.loads(body)["error"]["message"])

        status, _, body = request(self.port, "/v1/offgrid/guides")
        self.assertEqual(status, 200, body)
        listing = json.loads(body)
        self.assertEqual(len(listing["guides"]), 1)
        self.assertEqual(listing["guides"][0]["title"], "Roof Vent Tutorial")
        self.assertEqual(
            set(listing["guides"][0]), {"path", "title"}
        )

    def test_saves_guide_marks_beside_the_markdown_and_reloads_them(self):
        self._transcript()
        status, _, body = request(
            self.port,
            "/v1/offgrid/guides",
            "POST",
            {"file": "roof-vent-tutorial.txt"},
        )
        self.assertEqual(status, 200, body)
        guide = json.loads(body)

        status, _, body = request(
            self.port,
            "/v1/offgrid/guides/progress",
            "POST",
            {
                "path": guide["relative_path"],
                "sha256": guide["sha256"],
                "generation": guide["generation"],
                "session": "page-1",
                "revision": 1,
                "base_revision": 0,
                "base_marks": {},
                "marks": {"checks": [0], "steps": [1]},
            },
        )
        self.assertEqual(status, 200, body)
        saved = json.loads(body)
        self.assertEqual(saved["marks"]["checks"], [0])
        self.assertEqual(saved["marks"]["steps"], [1])
        self.assertEqual(saved["relative_path"], guide["relative_path"])
        self.assertTrue(saved["updated_at"].endswith("Z"))

        path = self.root / ".offgrid" / "guides" / "roof-vent-tutorial.progress.json"
        self.assertTrue(path.is_file())
        if os.name == "posix":
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        text = path.read_text(encoding="utf-8")
        self.assertNotIn("# Build guide", text)
        self.assertNotIn("Roof Vent Tutorial", text)
        self.assertLess(len(text), 4000)

        status, _, body = request(
            self.port,
            "/v1/offgrid/guides/content?path=" + guide["relative_path"],
        )
        self.assertEqual(status, 200, body)
        opened = json.loads(body)
        self.assertEqual(opened["progress"]["marks"], saved["marks"])
        self.assertEqual(opened["guide"]["steps"], guide["steps"])

        status, _, body = request(
            self.port,
            "/v1/offgrid/guides/progress",
            "POST",
            {
                "path": guide["relative_path"],
                "sha256": guide["sha256"],
                "generation": guide["generation"],
                "session": "page-1",
                "revision": 2,
                "base_revision": saved["revision"],
                "base_marks": saved["marks"],
                "marks": {},
            },
        )
        self.assertEqual(status, 200, body)
        cleared = json.loads(body)
        self.assertTrue(all(not values for values in cleared["marks"].values()))
        reopened = json.loads(
            request(
                self.port,
                "/v1/offgrid/guides/content?path=" + guide["relative_path"],
            )[2]
        )
        self.assertTrue(
            all(not values for values in reopened["progress"]["marks"].values())
        )

        status, _, body = request(
            self.port,
            "/v1/offgrid/guides",
            "POST",
            {"file": "roof-vent-tutorial.txt", "force": True},
        )
        self.assertEqual(status, 200, body)
        rebuilt = json.loads(body)
        self.assertTrue(rebuilt["generation"])
        self.assertNotEqual(rebuilt["generation"], guide["generation"])
        self.assertFalse(path.exists(), "a forced rebuild starts with no marks")
        status, _, body = request(
            self.port,
            "/v1/offgrid/guides/progress",
            "POST",
            {
                "path": guide["relative_path"],
                "sha256": guide["sha256"],
                "generation": guide["generation"],
                "session": "page-1",
                "revision": 3,
                "base_revision": 0,
                "base_marks": {},
                "marks": {"steps": [0]},
            },
        )
        self.assertEqual(status, 400, body)
        self.assertFalse(path.exists(), "an old save cannot restore marks")

    def test_an_older_guide_save_cannot_overwrite_a_newer_one(self):
        self._transcript()
        guide = json.loads(
            request(
                self.port,
                "/v1/offgrid/guides",
                "POST",
                {"file": "roof-vent-tutorial.txt"},
            )[2]
        )

        def save(session, revision, marks, base_marks=None, base_revision=0):
            status, _, body = request(
                self.port,
                "/v1/offgrid/guides/progress",
                "POST",
                {
                    "path": guide["relative_path"],
                    "sha256": guide["sha256"],
                    "generation": guide["generation"],
                    "session": session,
                    "revision": revision,
                    "base_revision": base_revision,
                    "base_marks": {} if base_marks is None else base_marks,
                    "marks": marks,
                },
            )
            self.assertEqual(status, 200, body)
            return json.loads(body)

        newest = save("page-1", 2, {"steps": [0, 1]})
        stale = save("page-1", 1, {"steps": [0]})
        self.assertEqual(stale["marks"]["steps"], [0, 1])
        opened = json.loads(
            request(
                self.port,
                "/v1/offgrid/guides/content?path=" + guide["relative_path"],
            )[2]
        )
        self.assertEqual(opened["progress"]["marks"]["steps"], [0, 1])

        other_page = save(
            "page-2",
            1,
            {"steps": [0]},
            base_marks=newest["marks"],
            base_revision=newest["revision"],
        )
        self.assertEqual(other_page["marks"]["steps"], [0])

    def test_concurrent_guide_tabs_merge_marks(self):
        self._transcript()
        guide = json.loads(
            request(
                self.port,
                "/v1/offgrid/guides",
                "POST",
                {"file": "roof-vent-tutorial.txt"},
            )[2]
        )

        first = self._save_guide_progress(guide, "tab-a", 1, {"steps": [0]}, {}, 0)
        self.assertEqual(first["marks"]["steps"], [0])
        self.assertFalse(first["merged"])

        second = self._save_guide_progress(guide, "tab-b", 1, {"steps": [1]}, {}, 0)
        self.assertEqual(
            second["marks"]["steps"],
            [0, 1],
            "a second tab keeps the first tab's mark",
        )
        self.assertTrue(second["merged"])

        third = self._save_guide_progress(
            guide, "tab-a", 2, {}, first["marks"], first["revision"]
        )
        self.assertEqual(
            third["marks"]["steps"],
            [1],
            "unchecking one item keeps another tab's new item",
        )
        self.assertTrue(third["merged"])

        opened = json.loads(
            request(
                self.port,
                "/v1/offgrid/guides/content?path=" + guide["relative_path"],
            )[2]
        )
        self.assertEqual(opened["progress"]["marks"]["steps"], [1])
        self.assertEqual(opened["progress"]["revision"], third["revision"])

    def test_guide_tabs_saving_together_keep_both_marks(self):
        self._transcript()
        guide = json.loads(
            request(
                self.port,
                "/v1/offgrid/guides",
                "POST",
                {"file": "roof-vent-tutorial.txt"},
            )[2]
        )
        barrier = threading.Barrier(2)

        def save_together(session, marks):
            barrier.wait(timeout=10)
            return self._save_guide_progress(guide, session, 1, marks, {}, 0)

        with ThreadPoolExecutor(max_workers=2) as pool:
            saved = [
                future.result(timeout=30)
                for future in (
                    pool.submit(save_together, "tab-a", {"steps": [0]}),
                    pool.submit(save_together, "tab-b", {"steps": [1]}),
                )
            ]

        by_revision = {item["revision"]: item for item in saved}
        self.assertEqual(
            set(by_revision),
            {1, 2},
            "the two saves must be serialized",
        )
        first, second = by_revision[1], by_revision[2]
        self.assertEqual(len(first["marks"]["steps"]), 1)
        self.assertIn(first["marks"]["steps"][0], (0, 1))
        self.assertEqual(
            second["marks"]["steps"],
            [0, 1],
            "the second save must merge the first tab's mark",
        )
        self.assertTrue(second["merged"])

        opened = json.loads(
            request(
                self.port,
                "/v1/offgrid/guides/content?path=" + guide["relative_path"],
            )[2]
        )
        self.assertEqual(
            opened["progress"]["marks"]["steps"],
            [0, 1],
            "neither tab's new mark is lost",
        )
        self.assertEqual(opened["progress"]["revision"], 2)

    def test_guide_marks_travel_to_a_fresh_workspace(self):
        self._transcript()
        guide = json.loads(
            request(
                self.port,
                "/v1/offgrid/guides",
                "POST",
                {"file": "roof-vent-tutorial.txt"},
            )[2]
        )
        status, _, body = request(
            self.port,
            "/v1/offgrid/guides/progress",
            "POST",
            {
                "path": guide["relative_path"],
                "sha256": guide["sha256"],
                "generation": guide["generation"],
                "session": "page-1",
                "revision": 1,
                "base_revision": 0,
                "base_marks": {},
                "marks": {"checks": [0], "steps": [1]},
            },
        )
        self.assertEqual(status, 200, body)

        guides = self.root / ".offgrid" / "guides"
        markdown = guides / "roof-vent-tutorial.md"
        sidecar = guides / "roof-vent-tutorial.progress.json"

        other = tempfile.TemporaryDirectory(prefix="offgrid-guide-device-")
        self.addCleanup(other.cleanup)
        other_root = Path(other.name)
        other_guides = other_root / ".offgrid" / "guides"
        other_guides.mkdir(parents=True)
        (other_guides / markdown.name).write_bytes(markdown.read_bytes())
        (other_guides / sidecar.name).write_bytes(sidecar.read_bytes())

        portable = other_guides / "portable.md"
        portable.write_bytes(
            b"\xef\xbb\xbf"
            + markdown.read_text(encoding="utf-8")
            .replace("\n", "\r\n")
            .encode("utf-8")
        )
        (other_guides / "portable.progress.json").write_bytes(
            sidecar.read_bytes()
        )

        config = Config(
            workspace=str(other_root),
            color=False,
            verbose=0,
            command_policy="deny",
        )
        device = StudioServer(
            "127.0.0.1", 0, StudioRunner(config, Workspace(str(other_root)))
        )
        thread = threading.Thread(target=device.serve_forever, daemon=True)
        thread.start()
        try:
            for name in (markdown.name, portable.name):
                status, _, body = request(
                    device.port,
                    "/v1/offgrid/guides/content?path=.offgrid/guides/" + name,
                )
                self.assertEqual(status, 200, body)
                opened = json.loads(body)
                self.assertEqual(opened["progress"]["marks"]["checks"], [0])
                self.assertEqual(opened["progress"]["marks"]["steps"], [1])
        finally:
            device.stop()
            thread.join(timeout=2)

    def test_guide_progress_rejects_stale_and_invalid_marks(self):
        self._transcript()
        guide = json.loads(
            request(
                self.port,
                "/v1/offgrid/guides",
                "POST",
                {"file": "roof-vent-tutorial.txt"},
            )[2]
        )
        progress_path = (
            self.root / ".offgrid" / "guides" / "roof-vent-tutorial.progress.json"
        )

        status, _, body = request(
            self.port,
            "/v1/offgrid/guides/progress",
            "POST",
            {
                "path": guide["relative_path"],
                "sha256": "0" * 64,
                "generation": guide["generation"],
                "session": "page-1",
                "revision": 1,
                "base_revision": 0,
                "base_marks": {},
                "marks": {"steps": [0]},
            },
        )
        self.assertEqual(status, 400, body)
        self.assertIn("guide changed", json.loads(body)["error"]["message"])

        status, _, body = request(
            self.port,
            "/v1/offgrid/guides/progress",
            "POST",
            {
                "path": guide["relative_path"],
                "sha256": guide["sha256"],
                "generation": "stale",
                "session": "page-1",
                "revision": 2,
                "base_revision": 0,
                "base_marks": {},
                "marks": {},
            },
        )
        self.assertEqual(status, 400, body)
        self.assertIn("guide changed", json.loads(body)["error"]["message"])

        for marks in (
            {"steps": [99]},
            {"unknown": []},
            {"steps": "0"},
        ):
            status, _, body = request(
                self.port,
                "/v1/offgrid/guides/progress",
                "POST",
                {
                    "path": guide["relative_path"],
                    "sha256": guide["sha256"],
                    "generation": guide["generation"],
                    "session": "page-1",
                    "revision": 3,
                    "base_revision": 0,
                    "base_marks": {},
                    "marks": marks,
                },
            )
            self.assertEqual(status, 400, body)
        self.assertFalse(progress_path.exists())

        status, _, body = request(
            self.port,
            "/v1/offgrid/guides/progress",
            "POST",
            {
                "path": "../outside.md",
                "sha256": guide["sha256"],
                "generation": guide["generation"],
                "session": "page-1",
                "revision": 4,
                "base_revision": 0,
                "base_marks": {},
                "marks": {},
            },
        )
        self.assertEqual(status, 400, body)
        self.assertFalse(progress_path.exists())

    def test_an_existing_guide_needs_force(self):
        self._transcript()
        first = request(
            self.port,
            "/v1/offgrid/guides",
            "POST",
            {"file": "roof-vent-tutorial.txt"},
        )
        self.assertEqual(first[0], 200, first[2])

        status, _, body = request(
            self.port,
            "/v1/offgrid/guides",
            "POST",
            {"file": "roof-vent-tutorial.txt"},
        )
        self.assertEqual(status, 400, body)
        message = json.loads(body)["error"]["message"]
        self.assertIn("already exists", message)
        self.assertIn("Replace a saved guide", message)

        status, _, body = request(
            self.port,
            "/v1/offgrid/guides",
            "POST",
            {"file": "roof-vent-tutorial.txt", "force": True},
        )
        self.assertEqual(status, 200, body)

    def test_opening_a_saved_guide_stays_inside_the_guides_directory(self):
        self._transcript()
        status, _, body = request(
            self.port,
            "/v1/offgrid/guides/content?path=../outside.md",
        )
        self.assertEqual(status, 400, body)

        outside_dir = tempfile.TemporaryDirectory(prefix="offgrid-guide-open-")
        self.addCleanup(outside_dir.cleanup)
        outside = Path(outside_dir.name) / "outside.md"
        outside.write_text("# Build guide: Outside\n", encoding="utf-8")
        status, _, body = request(
            self.port,
            "/v1/offgrid/guides/content?path="
            + urllib.parse.quote(outside.as_posix()),
        )
        self.assertEqual(status, 400, body)

    def test_opening_a_symlinked_guide_cannot_escape(self):
        if os.name != "posix":
            self.skipTest("symlink test needs POSIX")
        guides = self.root / ".offgrid" / "guides"
        guides.mkdir(parents=True)
        outside_dir = tempfile.TemporaryDirectory(prefix="offgrid-guide-link-")
        self.addCleanup(outside_dir.cleanup)
        outside = Path(outside_dir.name) / "outside.md"
        outside.write_text("# Build guide: Outside\n", encoding="utf-8")
        (guides / "link.md").symlink_to(outside)

        status, _, body = request(
            self.port,
            "/v1/offgrid/guides/content?path=.offgrid/guides/link.md",
        )
        self.assertEqual(status, 400, body)

    def test_opening_an_oversized_guide_is_refused(self):
        guides = self.root / ".offgrid" / "guides"
        guides.mkdir(parents=True)
        (guides / "huge.md").write_bytes(
            b"# Build guide: Huge\n" + b"x" * MAX_GUIDE_BYTES
        )

        status, _, body = request(
            self.port,
            "/v1/offgrid/guides/content?path=.offgrid/guides/huge.md",
        )
        self.assertEqual(status, 400, body)
        self.assertIn("too large", json.loads(body)["error"]["message"])

    def test_a_transcript_outside_the_workspace_is_rejected(self):
        outside_dir = tempfile.TemporaryDirectory(prefix="offgrid-guide-outside-")
        self.addCleanup(outside_dir.cleanup)
        outside = Path(outside_dir.name) / "outside-transcript.txt"
        outside.write_text("Install a vent fan.\n", encoding="utf-8")
        relative = os.path.relpath(outside, self.root).replace("\\", "/")

        status, _, body = request(
            self.port,
            "/v1/offgrid/guides",
            "POST",
            {"file": relative},
        )
        self.assertEqual(status, 400, body)
        self.assertIn("outside", json.loads(body)["error"]["message"].lower())


class StudioTests(unittest.TestCase):
    def setUp(self):
        self.runner = FakeRunner()
        self.server = StudioServer("127.0.0.1", 0, self.runner)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.port

    def tearDown(self):
        self.server.stop()
        self.thread.join(timeout=2)

    def test_index_is_branded_and_references_the_studio_assets(self):
        status, headers, body = request(self.port, "/")
        text = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        self.assertIn("<title>OffGrid Studio</title>", text)
        self.assertIn('id="offgrid-badge"', text)
        self.assertIn('aria-busy="true"', text)
        self.assertIn("offgrid-skeleton-line", text)
        self.assertIn('aria-live="polite"', text)
        self.assertIn('id="offgrid-training-toggle"', text)
        self.assertIn('id="offgrid-training"', text)
        self.assertIn('id="offgrid-training-form"', text)
        self.assertIn("Run one cycle", text)
        self.assertIn("Run the test command", text)
        self.assertIn('id="offgrid-home-toggle"', text)
        self.assertIn('id="offgrid-home"', text)
        self.assertIn('id="offgrid-home-preview"', text)
        self.assertIn('id="offgrid-home-undo"', text)
        self.assertIn('id="offgrid-home-recipe-list"', text)
        self.assertIn('id="offgrid-mechanic-toggle"', text)
        self.assertIn('id="offgrid-guides-toggle"', text)
        self.assertIn('id="offgrid-guides"', text)
        self.assertIn('id="offgrid-guides-form"', text)
        self.assertIn('id="offgrid-guides-file"', text)
        self.assertIn('id="offgrid-guides-force"', text)
        self.assertIn('id="offgrid-guides-result"', text)
        self.assertIn("Build checklist", text)
        self.assertIn("Every step is unverified", text)
        self.assertIn('id="offgrid-mechanic"', text)
        self.assertIn('id="offgrid-mechanic-list"', text)
        self.assertIn('id="offgrid-mechanic-train"', text)
        self.assertIn('id="offgrid-mechanic-train-status"', text)
        self.assertIn('id="offgrid-mechanic-form"', text)
        self.assertIn('id="offgrid-mechanic-name"', text)
        self.assertIn('id="offgrid-mechanic-vin"', text)
        self.assertIn('id="offgrid-mechanic-symptom"', text)
        self.assertIn('id="offgrid-mechanic-plan"', text)
        self.assertIn('id="offgrid-mechanic-recall"', text)
        self.assertIn('id="offgrid-mechanic-recall-consent"', text)
        self.assertIn('id="offgrid-mechanic-recall-agree"', text)
        self.assertIn('id="offgrid-mechanic-recall-send"', text)
        self.assertIn('id="offgrid-mechanic-recall-result"', text)
        self.assertIn("Check official recalls online", text)
        self.assertIn("Add equipment", text)
        self.assertIn("Build safe plan", text)
        self.assertIn('id="offgrid-logout"', text)
        self.assertIn('id="offgrid-peers"', text)
        self.assertIn('aria-label="LAN peers" hidden', text)
        self.assertIn('id="offgrid-peers-state"', text)
        self.assertIn('id="offgrid-peers-list"', text)
        self.assertLess(
            text.index('id="offgrid-summary"'), text.index('id="offgrid-peers"')
        )
        self.assertIn("What should happen?", text)
        self.assertIn("Preview changes", text)
        self.assertIn("Preview — nothing saved yet", text)
        self.assertIn('id="offgrid-phone-toggle"', text)
        self.assertIn('id="offgrid-phone"', text)
        self.assertIn("No account or cloud service", text)
        self.assertIn("Long-lived access token", text)
        self.assertIn("Read-only is the default", text)
        self.assertIn("./offgrid.min.css", text)
        self.assertIn("./offgrid.min.js", text)
        self.assertIn('src="./offgrid.min.js" defer fetchpriority="low"', text)
        self.assertEqual(text.count("./offgrid.min.js"), 1)
        self.assertIn("./offgrid-voice.css", text)
        self.assertIn('src="./offgrid-voice.js" defer', text)
        self.assertLess(text.index("offgrid.min.js"), text.index("</head>"))
        self.assertIn("./offgrid.svg", text)

    def test_voice_assets_are_served(self):
        status, headers, body = request(self.port, "/offgrid-voice.js")
        self.assertEqual(status, 200)
        script = body.decode("utf-8")
        self.assertIn("Hey OffGrid", script)
        self.assertIn("SpeechRecognition", script)
        status, headers, body = request(self.port, "/offgrid-voice.css")
        self.assertEqual(status, 200)
        self.assertIn("#offgrid-voice-toggle", body.decode("utf-8"))

    def test_loading_skeleton_styles_and_script_are_served(self):
        status, headers, body = request(self.port, "/offgrid.min.css")
        self.assertEqual(status, 200)
        self.assertIn("text/css", headers["Content-Type"])
        css = body.decode("utf-8")
        self.assertIn("offgrid-peers", css)
        css_source = (ROOT / "offgrid" / "web" / "offgrid.css").read_text(
            encoding="utf-8"
        )
        minified_css = (ROOT / "offgrid" / "web" / "offgrid.min.css").read_text(
            encoding="utf-8"
        )
        self.assertLess(len(minified_css), len(css_source))
        self.assertIn("offgrid-skeleton-shimmer", css)
        self.assertIn("prefers-reduced-motion", css)
        self.assertIn("offgrid-home-entities", css)
        self.assertIn("offgrid-home-preview", css)
        self.assertIn("offgrid-mechanic", css)
        self.assertIn("offgrid-mechanic-form", css)
        self.assertIn("offgrid-mechanic-item", css)
        self.assertIn("offgrid-mechanic-plan", css)
        self.assertIn("offgrid-mechanic-recall", css)
        self.assertIn("offgrid-mechanic-recall-consent", css)
        self.assertIn("offgrid-mechanic-recall-urgent", css)
        self.assertIn("offgrid-mechanic-recall-warning", css)
        self.assertIn("offgrid-mechanic-recall-more", css)
        self.assertIn("offgrid-mechanic-recall-notices", css)
        self.assertIn("offgrid-recipe", css)
        self.assertIn("offgrid-recipe-target", css)
        self.assertIn("offgrid-recipe-selection", css)
        self.assertIn("offgrid-recipe-entity", css)
        self.assertIn("offgrid-recipe-state", css)
        self.assertIn("offgrid-recipe-state-active", css)
        self.assertIn("offgrid-recipe-state-missing", css)
        self.assertIn("offgrid-recipe-state-unverified", css)
        self.assertIn("offgrid-recipe-remove", css)
        self.assertIn("offgrid-phone", css)
        self.assertIn("offgrid-guides", css)
        self.assertIn("offgrid-guides-form", css)
        self.assertIn("offgrid-guides-result", css)
        self.assertIn("offgrid-guides-open", css)
        self.assertIn("offgrid-guides-resume", css)
        self.assertIn("offgrid-guides-markdown", css)
        self.assertIn("offgrid-guides-unsafe", css)
        self.assertIn("offgrid-training", css)
        self.assertIn("offgrid-training-form", css)
        self.assertIn("offgrid-training-trend", css)
        self.assertIn("offgrid-training-lesson", css)

        status, _, body = request(self.port, "/offgrid.min.js")
        self.assertEqual(status, 200)
        script = body.decode("utf-8")
        self.assertIn('setAttribute("aria-busy"', script)
        self.assertIn('start a local model server to chat', script)
        self.assertIn("/v1/offgrid/home/scan", script)
        self.assertIn("/v1/offgrid/home/preview", script)
        self.assertIn("/v1/offgrid/home/undo", script)
        self.assertIn("/v1/offgrid/home/recipes/enable", script)
        self.assertIn("/v1/offgrid/home/recipes/remove", script)
        self.assertIn("data-recipe-remove", script)
        self.assertIn("Removing", script)
        self.assertIn("/v1/offgrid/session", script)
        self.assertIn("/v1/offgrid/logout", script)
        self.assertIn("window.confirm", script)
        self.assertIn("Log out of this browser", script)
        self.assertLess(
            script.index("window.confirm"), script.index("/v1/offgrid/logout")
        )
        self.assertIn("offgrid-logout", script)
        self.assertIn("Signing out", script)
        self.assertIn("Target home", script)
        self.assertIn("data-recipe-home", script)
        self.assertIn("data-recipe-entity", script)
        self.assertIn("data-recipe-home-select", script)
        self.assertIn("data-recipe-entity-select", script)
        self.assertIn("automation_state", script)
        self.assertIn("last_checked", script)
        self.assertIn("offgrid-recipe-state", script)
        self.assertIn("last checked ", script)
        self.assertIn("not checked yet", script)
        self.assertIn("Entity ID:", script)
        self.assertIn("Undo connection to", script)
        self.assertIn("/v1/offgrid/phone/pair", script)
        self.assertIn("long-lived access token", script.lower())
        self.assertIn("/v1/offgrid/training", script)
        self.assertIn("/v1/offgrid/training/setup", script)
        self.assertIn("/v1/offgrid/training/run", script)
        self.assertIn("/v1/offgrid/mechanic/recalls", script)
        self.assertIn("Online checks are off", script)
        self.assertIn("urgent_warning", script)
        self.assertIn("offgrid-mechanic-recall-warning", script)
        self.assertIn("all_campaigns", script)
        self.assertIn("All campaigns on NHTSA", script)
        self.assertIn("/v1/offgrid/training/lessons", script)
        self.assertIn("/v1/offgrid/guides", script)
        self.assertIn("/v1/offgrid/guides/content", script)
        self.assertIn("/v1/offgrid/guides/progress", script)
        self.assertIn("offgrid-guides-result", script)
        self.assertIn("offgrid-guides-markdown", script)
        self.assertIn("data-guide-open", script)
        self.assertIn("data-guide-group", script)
        self.assertIn("localStorage", script)
        self.assertIn("Resume last checklist", script)
        self.assertIn("Marks save in a small file beside the guide", script)
        self.assertIn("offgrid-guides-progress-error", script)
        self.assertIn("keepalive", script)
        self.assertIn("Marks are not saved", script)
        self.assertIn("Draft saved", script)
        self.assertIn("Do not follow these", script)
        self.assertIn("/v1/offgrid/mechanic", script)
        self.assertIn("/v1/offgrid/mechanic/add", script)
        self.assertIn("/v1/offgrid/mechanic/diagnose", script)
        self.assertIn("/v1/offgrid/mechanic/remove", script)
        self.assertIn("/v1/offgrid/mechanic/recalls", script)
        self.assertIn("offgrid-mechanic-plan", script)
        self.assertIn("offgrid-mechanic-recall-badge", script)
        self.assertIn("recall_banner", script)
        self.assertIn("Check official recalls online", script)
        self.assertIn("Show official recall links", script)
        self.assertIn("This one-time check sends", script)
        self.assertIn("History trends", script)
        self.assertIn("Pending lessons", script)
        self.assertIn("data-training-lesson", script)
        # Minified identifiers change with the build; check stable behavior.
        self.assertIn('mode==="chat-only"', script)
        self.assertIn("hub + AI", script)
        for marker in (
            '"no model"',
            "offgrid-peer-",
            "offgrid-peer-empty",
            "offgrid-peer-state",
        ):
            self.assertIn(marker, script)

        # The readable sources are kept next to the generated minified files.
        source = (ROOT / "offgrid" / "web" / "offgrid.js").read_text(encoding="utf-8")
        self.assertIn("setLoading(false)", source)
        self.assertIn("if (loadingState === loading) return", source)
        self.assertIn("if (lastPanelMarkup === markup) return", source)
        self.assertIn("element.textContent !== value", source)
        self.assertIn("pendingHome", source)
        self.assertIn("renderHomePreview", source)
        self.assertIn("renderHomeRecipes", source)
        self.assertIn("renderHomeRecipes([]);", source)
        self.assertIn("recipeAutomation", source)
        self.assertIn("automation_state", source)
        self.assertIn("last_checked", source)
        self.assertIn("last checked ", source)
        self.assertIn("not checked yet", source)
        self.assertIn("removeButton", source)
        self.assertIn("data-recipe-remove", source)
        self.assertIn("The recipe could not be removed.", source)
        self.assertIn("loadSession", source)
        self.assertIn("requireLogin", source)
        self.assertIn("loadTraining", source)
        self.assertIn("renderTrainingLast", source)
        self.assertIn("renderTrainingComparison", source)
        self.assertIn("payload.comparison", source)
        self.assertIn("Required failures ", source)
        self.assertIn("Optional warnings ", source)
        self.assertIn("new_warnings", source)
        self.assertIn("fixed_warnings", source)
        self.assertIn("offgrid-training-change-warning", source)
        self.assertIn("previous_ran", source)
        self.assertIn("current_ran", source)
        self.assertIn("healthy_baseline", source)
        self.assertIn("Since last healthy run", source)
        self.assertIn("test_failures", source)
        self.assertIn("new_test_failures", source)
        self.assertIn("Test failures ", source)
        self.assertIn("Local alert", source)
        self.assertIn("run did not report a duration", source)
        self.assertIn("current run did not report a duration", source)
        self.assertIn("renderTrainingTrends", source)
        self.assertIn("renderTrainingLessons", source)
        self.assertIn("urgent_warning", source)
        self.assertIn("offgrid-mechanic-recall-warning", source)
        self.assertIn("all_campaigns", source)
        self.assertIn("offgrid-mechanic-recall-more", source)
        self.assertIn("offgrid-mechanic-recall-notices", source)
        self.assertIn("offgrid-mechanic-recall-badge", source)
        self.assertIn("recall_banner", source)
        self.assertIn("This result is not saved", source)
        self.assertIn("item.url", source)
        self.assertIn("trainingState", source)
        self.assertIn("plan.manual_note", source)
        self.assertIn("payload.config_notice", source)
        self.assertIn("Pending lessons can still be reviewed here.", source)
        self.assertIn("Save the form above to run it.", source)
        self.assertIn("data-training-lesson", source)
        self.assertIn("updateRecipeSelection", source)
        self.assertIn("entity_id", source)
        self.assertIn('info.mode === "chat-only"', source)
        self.assertIn("setChatOnly", source)
        self.assertIn("button.hidden = chatOnly", source)
        self.assertIn("offgrid-peers", source)
        self.assertIn("/v1/offgrid/fleet", source)
        self.assertIn("No peer registered.", source)
        self.assertEqual(source.count("const setText ="), 1)
        self.assertEqual(source.count("const escape ="), 1)
        self.assertEqual(source.count("const requireLogin ="), 1)
        self.assertIn("const loadPeers = async () =>", source)
        self.assertIn("window.setInterval(loadPeers, 10000)", source)
        peers_start = source.index("/* LAN peer states")
        peers_end = source.find("/* Mechanic:", peers_start)
        peers_source = source[peers_start : peers_end if peers_end >= 0 else len(source)]
        self.assertNotIn("(() => {", peers_source)
        self.assertNotIn("createElement", peers_source)
        self.assertNotIn("const setText =", peers_source)
        self.assertNotIn("const escape =", peers_source)
        self.assertNotIn("const requireLogin =", peers_source)
        self.assertIn("requireLogin();", peers_source)
        self.assertNotIn("window.location.replace", peers_source)
        self.assertIn("offgrid-peers", script)
        self.assertIn("/v1/offgrid/fleet", script)
        self.assertIn("No peer registered.", script)
        self.assertIn("window.confirm", source)
        self.assertIn("Log out of this browser", source)
        self.assertLess(
            source.index("window.confirm"), source.index("/v1/offgrid/logout")
        )
        minified = (ROOT / "offgrid" / "web" / "offgrid.min.js").read_bytes()
        self.assertLess(len(minified), len((ROOT / "offgrid" / "web" / "offgrid.js").read_bytes()))

    def test_training_comparison_guard_skips_empty_baseline(self):
        source = (ROOT / "offgrid" / "web" / "offgrid.js").read_text(
            encoding="utf-8"
        )
        self.assertIn("const hasTrainingComparison = (value) =>", source)
        self.assertIn(
            'Boolean(value) && typeof value === "object"', source
        )
        self.assertIn("Object.keys(value).length > 0", source)
        guard = 'if (!hasTrainingComparison(comparison)) return "";'
        self.assertIn(guard, source)
        # An empty baseline must stop before the "no previous run" branch.
        self.assertLess(
            source.index(guard), source.index("if (!comparison.available)")
        )
        self.assertIn(
            'renderTrainingComparison(baseline, "Since last healthy run")',
            source,
        )
        minified = (ROOT / "offgrid" / "web" / "offgrid.min.js").read_text(
            encoding="utf-8"
        )
        self.assertRegex(
            minified, r"Object\.keys\([A-Za-z_$][\w$]*\)\.length>0"
        )

    def test_training_status_setup_run_and_lesson_endpoints(self):
        status, _, body = request(self.port, "/v1/offgrid/training")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertTrue(payload["available"])
        self.assertEqual(self.runner.training_calls[-1], ("status",))

        status, _, body = request(
            self.port,
            "/v1/offgrid/training/setup",
            "POST",
            {"software_paths": ["."], "hardware": False},
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["message"], "Training setup saved.")
        self.assertEqual(self.runner.training_calls[-1][0], "setup")

        status, _, body = request(
            self.port, "/v1/offgrid/training/run", "POST", {}
        )
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["last"]["healthy"])
        self.assertTrue(json.loads(body)["comparison"]["available"])
        self.assertTrue(json.loads(body)["healthy_baseline"]["available"])
        self.assertEqual(self.runner.training_calls[-1], ("run",))

        status, _, body = request(
            self.port,
            "/v1/offgrid/training/lessons",
            "POST",
            {"action": "accept", "ids": [3]},
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            self.runner.training_calls[-1], ("lessons", "accept", [3])
        )

    def test_home_status_and_scan_endpoints(self):
        status, _, body = request(self.port, "/v1/offgrid/home")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertTrue(payload["available"])
        self.assertFalse(payload["connected"])

        status, _, body = request(
            self.port,
            "/v1/offgrid/home/scan",
            "POST",
            {"url": "http://127.0.0.1:8123", "token": "private-token"},
        )
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertEqual(payload["entities"][0]["entity_id"], "light.porch")
        self.assertEqual(
            self.runner.home_calls[-1], ("scan", "http://127.0.0.1:8123", "private-token")
        )
        self.assertNotIn("private-token", body.decode("utf-8"))

    def test_phone_status_pairing_and_stop_endpoints(self):
        status, _, body = request(self.port, "/v1/offgrid/phone")
        self.assertEqual(status, 200)
        self.assertFalse(json.loads(body)["running"])

        status, _, body = request(
            self.port, "/v1/offgrid/phone/pair", "POST", {}
        )
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertIn("qr_svg", payload)
        self.assertIn("/phone/pair?code=one-time", payload["url"])
        self.assertEqual(self.runner.phone_calls, ["pair"])

        status, _, body = request(
            self.port, "/v1/offgrid/phone/stop", "POST", {}
        )
        self.assertEqual(status, 200)
        self.assertFalse(json.loads(body)["running"])
        self.assertEqual(self.runner.phone_calls, ["pair", "stop"])

    def test_phone_endpoints_need_the_studio_access_key(self):
        server = StudioServer("127.0.0.1", 0, self.runner, api_key="secret")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            status, _, _ = request(server.port, "/v1/offgrid/phone")
            self.assertEqual(status, 401)
            status, _, _ = request(
                server.port,
                "/v1/offgrid/phone/pair",
                "POST",
                {},
                {"Authorization": "Bearer secret"},
            )
            self.assertEqual(status, 200)
        finally:
            server.stop()
            thread.join(timeout=2)

    def test_home_connect_endpoint_and_readable_errors(self):
        status, _, body = request(
            self.port,
            "/v1/offgrid/home/connect",
            "POST",
            {
                "url": "http://127.0.0.1:8123",
                "token": "private-token",
                "name": "cabin",
                "entities": ["light.porch"],
                "allow_control": False,
            },
        )
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertEqual(payload["device"], "cabin")
        self.assertEqual(self.runner.home_calls[-1][0], "connect")

        status, _, body = request(
            self.port,
            "/v1/offgrid/home/preview",
            "POST",
            {
                "url": "http://127.0.0.1:8123",
                "token": "private-token",
                "name": "cabin",
                "entities": ["light.porch"],
                "allow_control": False,
            },
        )
        self.assertEqual(status, 200)
        preview = json.loads(body)
        self.assertTrue(preview["dry_run"])
        self.assertEqual(self.runner.home_calls[-1][0], "preview")
        self.assertNotIn("private-token", body.decode("utf-8"))

        status, _, body = request(
            self.port,
            "/v1/offgrid/home/undo",
            "POST",
            {},
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["device"], "cabin")
        self.assertEqual(self.runner.home_calls[-1], ("undo",))

        status, _, body = request(
            self.port,
            "/v1/offgrid/home/recipes/enable",
            "POST",
            {
                "id": "freezer-too-warm",
                "home": "cabin",
                "entity": "sensor.freezer_temperature",
            },
        )
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertEqual(payload["recipe"], "freezer-too-warm")
        self.assertEqual(
            self.runner.home_calls[-1],
            (
                "recipe",
                "freezer-too-warm",
                "cabin",
                "sensor.freezer_temperature",
            ),
        )
        self.assertNotIn("private-token", body.decode("utf-8"))

        status, _, body = request(
            self.port,
            "/v1/offgrid/home/recipes/remove",
            "POST",
            {
                "id": "freezer-too-warm",
                "home": "cabin",
                "entity": "sensor.freezer_temperature",
            },
        )
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertTrue(payload["removed"])
        self.assertEqual(
            self.runner.home_calls[-1],
            (
                "recipe-remove",
                "freezer-too-warm",
                "cabin",
                "sensor.freezer_temperature",
            ),
        )

        original = self.runner.home_scan

        def fail(url, token):
            raise HomeSetupError("Home Assistant rejected that access token.")

        self.runner.home_scan = fail
        try:
            status, _, body = request(
                self.port,
                "/v1/offgrid/home/scan",
                "POST",
                {"url": "http://127.0.0.1:8123", "token": "bad-token"},
            )
        finally:
            self.runner.home_scan = original
        self.assertEqual(status, 400)
        self.assertIn("rejected", json.loads(body)["error"]["message"])
        self.assertNotIn("bad-token", body.decode("utf-8"))

    def test_the_chat_bundle_and_favicon_are_served(self):
        status, headers, body = request(self.port, "/bundle.js")
        self.assertEqual(status, 200)
        self.assertIn("javascript", headers["Content-Type"])
        self.assertGreater(len(body), 1_000_000)
        script = body.decode("utf-8", errors="replace")
        self.assertIn("__offgridDebounceTimer", script)
        self.assertIn("setTimeout(run2,150)", script)
        self.assertIn("__offgrid_show_more__", script)
        self.assertIn("visibleCount=state$1(20)", script)
        self.assertIn("get$3(visibleCount)!==20", script)
        self.assertIn("older conversation", script)
        self.assertNotIn("pdf_worker_min", script)
        self.assertIn("pdf.worker.mjs", script)
        self.assertGreaterEqual(script.count('loading="lazy"'), 4)
        self.assertGreaterEqual(script.count('decoding="async"'), 5)
        self.assertIn('object-cover" loading="lazy" decoding="async"', script)
        self.assertIn(
            'max-h-[80vh] max-w-[80vw] rounded-lg object-contain shadow-lg" decoding="async"',
            script,
        )

        status, headers, body = request(self.port, "/pdf.worker.mjs")
        self.assertEqual(status, 200)
        self.assertIn("javascript", headers["Content-Type"])
        self.assertIn("no-cache", headers["Cache-Control"].lower())
        self.assertGreater(len(body), 1_000_000)
        self.assertIn(b"WorkerMessageHandler", body)
        self.assertIn(b"export{WorkerMessageHandler}", body)

        status, headers, _ = request(self.port, "/offgrid.svg")
        self.assertEqual(status, 200)
        self.assertIn("image/svg+xml", headers["Content-Type"])

    def test_app_manifest_and_icons_are_public_for_install(self):
        server = self.start_keyed()
        status, headers, body = request(server.port, "/offgrid.webmanifest")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/manifest+json")
        manifest = json.loads(body)
        self.assertEqual(manifest["display"], "standalone")
        png_sizes = {
            icon["sizes"]
            for icon in manifest["icons"]
            if icon["type"] == "image/png" and icon["purpose"] == "any"
        }
        self.assertEqual(png_sizes, {"192x192", "512x512"})
        for path, size in (("/icon-192.png", 192), ("/icon-512.png", 512)):
            status, headers, body = request(server.port, path)
            self.assertEqual(status, 200)
            self.assertIn("image/png", headers["Content-Type"])
            self.assertEqual(body[:8], b"\x89PNG\r\n\x1a\n")
            width = int.from_bytes(body[16:20], "big")
            height = int.from_bytes(body[20:24], "big")
            self.assertEqual((width, height), (size, size))
        # Private Studio files stay gated when a key is set.
        status, _, _ = request(server.port, "/bundle.js")
        self.assertEqual(status, 401)
        status, _, _ = request(server.port, "/index.html")
        self.assertEqual(status, 401)

    def test_studio_and_login_pages_link_install_assets(self):
        status, _, body = request(self.port, "/")
        self.assertEqual(status, 200)
        text = body.decode("utf-8")
        self.assertIn('rel="manifest"', text)
        self.assertIn('rel="apple-touch-icon"', text)
        self.assertIn("./icon-192.png", text)
        login = (ROOT / "offgrid" / "web" / "login.html").read_text(
            encoding="utf-8"
        )
        self.assertIn('rel="manifest"', login)
        self.assertIn("./offgrid.webmanifest", login)
        self.assertIn("./icon-192.png", login)

    def test_static_cache_reloads_when_the_file_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "asset.js"
            path.write_bytes(b"first")
            cache = _StaticAssetCache()
            first, first_etag = cache.get(path)
            self.assertEqual(first, b"first")
            self.assertIs(cache.get(path)[0], first)

            previous = path.stat()
            path.write_bytes(b"second")
            os.utime(
                path,
                ns=(previous.st_atime_ns, previous.st_mtime_ns + 1_000_000),
            )
            second, second_etag = cache.get(path)
            self.assertEqual(second, b"second")
            self.assertNotEqual(second_etag, first_etag)

    def test_static_assets_are_cached_and_revalidated(self):
        status, headers, body = request(self.port, "/bundle.js")
        self.assertEqual(status, 200)
        etag = headers.get("ETag")
        self.assertTrue(etag)
        self.assertGreater(len(body), 1_000_000)

        status, headers, body = request(
            self.port, "/bundle.js", headers={"If-None-Match": etag}
        )
        self.assertEqual(status, 304)
        self.assertEqual(body, b"")
        self.assertEqual(headers.get("ETag"), etag)

    def test_json_api_compresses_responses_and_accepts_gzip_requests(self):
        status, headers, body = request(
            self.port, "/v1/offgrid/info", headers={"Accept-Encoding": "gzip"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Content-Encoding"), "gzip")
        self.assertEqual(headers.get("Vary"), "Accept-Encoding")
        self.assertEqual(json.loads(gzip.decompress(body))["model"], "fake")

        status, headers, body = request(
            self.port, "/v1/offgrid/info", headers={"Accept-Encoding": "gzip;q=0"}
        )
        self.assertEqual(status, 200)
        self.assertIsNone(headers.get("Content-Encoding"))
        self.assertEqual(json.loads(body)["model"], "fake")

        payload = {
            "model": "offgrid",
            "messages": [{"role": "user", "content": "compressed request"}],
        }
        compressed = gzip.compress(json.dumps(payload).encode("utf-8"))
        status, headers, body = request(
            self.port,
            "/v1/chat/completions",
            "POST",
            body=compressed,
            headers={"Content-Encoding": "gzip", "Accept-Encoding": "identity"},
        )
        self.assertEqual(status, 200)
        self.assertNotEqual(headers.get("Content-Encoding"), "gzip")
        self.assertEqual(
            json.loads(body)["choices"][0]["message"]["content"],
            "done: compressed request",
        )

    def test_compressed_request_errors_are_readable(self):
        status, _, _ = request(
            self.port,
            "/v1/chat/completions",
            "POST",
            body=b"not gzip",
            headers={"Content-Encoding": "gzip"},
        )
        self.assertEqual(status, 400)

        status, _, _ = request(
            self.port,
            "/v1/chat/completions",
            "POST",
            body=b"{}",
            headers={"Content-Encoding": "br"},
        )
        self.assertEqual(status, 415)

        oversized = gzip.compress(
            json.dumps({"padding": "x" * 1_000_001}).encode("utf-8")
        )
        status, _, _ = request(
            self.port,
            "/v1/chat/completions",
            "POST",
            body=oversized,
            headers={"Content-Encoding": "gzip"},
        )
        self.assertEqual(status, 413)

    def test_models_props_and_info_describe_the_offgrid_team(self):
        status, _, body = request(self.port, "/v1/models")
        models = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual(models["data"][0]["id"], "offgrid")

        status, _, body = request(self.port, "/props")
        props = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual(props["total_slots"], 1)
        self.assertEqual(props["default_generation_settings"]["n_ctx"], 8192)

        status, _, body = request(self.port, "/v1/offgrid/info")
        info = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual(info["model"], "fake")
        self.assertEqual(info["agents"][1]["key"], "security")
        self.assertTrue(info["agents"][1]["custom"])

    def test_a_chat_message_runs_the_team_once(self):
        payload = {
            "model": "offgrid",
            "messages": [
                {"role": "system", "content": "be useful"},
                {"role": "user", "content": "fix the parser"},
            ],
        }
        status, _, body = request(self.port, "/v1/chat/completions", "POST", payload)
        answer = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual(answer["choices"][0]["message"]["content"], "done: fix the parser")
        self.assertEqual(answer["usage"]["total_tokens"], 6)
        self.assertEqual(self.runner.tasks, ["fix the parser"])

    def test_streaming_uses_sse_and_finishes_with_done(self):
        payload = {"messages": [{"role": "user", "content": "stream this"}], "stream": True}
        status, headers, body = request(self.port, "/v1/chat/completions", "POST", payload)
        text = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn("text/event-stream", headers["Content-Type"])
        self.assertIn("data: [DONE]", text)
        content = ""
        for line in text.splitlines():
            if line.startswith("data: ") and line != "data: [DONE]":
                chunk = json.loads(line[6:])
                content += chunk["choices"][0]["delta"].get("content", "")
        self.assertEqual(content, "done: stream this")
        self.assertEqual(self.runner.tasks, ["stream this"])

    def test_missing_user_message_and_bad_json_are_rejected(self):
        status, _, body = request(
            self.port, "/v1/chat/completions", "POST", {"messages": []}
        )
        self.assertEqual(status, 400)
        self.assertIn("user message", json.loads(body)["error"]["message"])

        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/v1/chat/completions",
            data=b"{not json",
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            urllib.request.urlopen(req, timeout=10)
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 400)
        else:
            self.fail("malformed JSON was accepted")

    def test_cross_origin_and_plain_text_posts_are_refused(self):
        payload = {"messages": [{"role": "user", "content": "run"}]}
        status, _, body = request(
            self.port,
            "/v1/chat/completions",
            "POST",
            payload,
            headers={"Origin": "http://evil.example"},
        )
        self.assertEqual(status, 403)
        self.assertIn("cross-origin", json.loads(body)["error"]["message"])

        status, _, body = request(
            self.port,
            "/v1/chat/completions",
            "POST",
            payload,
            headers={"Content-Type": "text/plain"},
        )
        self.assertEqual(status, 415)
        self.assertIn("application/json", json.loads(body)["error"]["message"])
        self.assertEqual(self.runner.tasks, [])

    def test_rejected_request_on_reused_connection_drains_body(self):
        payload = {"messages": [{"role": "user", "content": "hello"}]}
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.port, timeout=10
        )
        self.addCleanup(connection.close)
        connection.request(
            "POST",
            "/v1/chat/completions",
            body=json.dumps(payload),
            headers={"Content-Type": "application/json"},
        )
        first = connection.getresponse()
        first.read()
        self.assertEqual(first.status, 200)

        flag_states = []
        original_drain = self.server._drain_unread_body

        def spy(handler):
            flag_states.append(getattr(handler, "_offgrid_body_read", None))
            return original_drain(handler)

        self.addCleanup(
            setattr, self.server, "_drain_unread_body", original_drain
        )
        self.server._drain_unread_body = spy
        body = b'{"messages": [{"role": "user", "content": "run"}]}'
        connection.request(
            "POST",
            "/v1/chat/completions",
            body=body,
            headers={"Content-Type": "text/plain"},
        )
        second = connection.getresponse()
        response_body = second.read()
        self.assertEqual(second.status, 415)
        self.assertIn(
            "application/json", json.loads(response_body)["error"]["message"]
        )
        self.assertEqual(flag_states, [False])

    def test_cross_origin_get_is_refused(self):
        status, _, body = request(
            self.port,
            "/v1/offgrid/home",
            headers={"Origin": "http://evil.example"},
        )
        self.assertEqual(status, 403)
        self.assertIn("cross-origin", json.loads(body)["error"]["message"])

        status, _, _ = request(
            self.port,
            "/v1/offgrid/home",
            headers={"Origin": f"http://127.0.0.1:{self.port}"},
        )
        self.assertEqual(status, 200)

        status, _, _ = request(
            self.port,
            "/v1/offgrid/home",
            headers={"Origin": f"http://127.0.0.1:{self.port + 1}"},
        )
        self.assertEqual(status, 403)

    def test_path_traversal_is_refused(self):
        status, _, body = request(self.port, "/..%2Foffgrid%2Fconfig.py")
        self.assertEqual(status, 404)
        self.assertNotIn(b"PRINCIPAL", body)

    def test_malformed_absolute_url_path_is_a_clean_400_and_closes(self):
        for method in ("GET", "POST"):
            first = request_bytes(
                self.port,
                "http://[::1",
                method=method,
                body=b"{}" if method == "POST" else b"",
                headers={"Content-Type": "application/json"}
                if method == "POST"
                else None,
            )
            second = request_bytes(self.port, "/health")
            status, _, body, closed = exchange(self.port, first + second)
            self.assertEqual(status, 400, body)
            self.assertIn(b"invalid request path", body)
            self.assertTrue(closed, f"{method} connection stayed open")

    def test_security_headers_deny_framing_and_cross_origin_reads(self):
        status, headers, _ = request(self.port, "/")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(
            headers.get("Content-Security-Policy"),
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'",
        )
        self.assertEqual(headers.get("Cross-Origin-Resource-Policy"), "same-origin")

        status, headers, _ = request(self.port, "/v1/offgrid/home")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(
            headers.get("Content-Security-Policy"),
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'",
        )

        status, headers, _ = request(self.port, "/", headers={"If-None-Match": '"missing"'})
        self.assertEqual(status, 200)
        etag = headers.get("ETag")
        self.assertTrue(etag)
        status, headers, _ = request(self.port, "/", headers={"If-None-Match": etag})
        self.assertEqual(status, 304)
        self.assertEqual(headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(
            headers.get("Content-Security-Policy"),
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'",
        )

        status, headers, _ = request(self.port, "/", method="OPTIONS")
        self.assertEqual(status, 204)
        self.assertEqual(headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(
            headers.get("Content-Security-Policy"),
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'",
        )

    def test_unexpected_host_header_is_refused_before_the_runner(self):
        payload = {"id": "freezer-too-warm"}
        status, _, body = request(
            self.port,
            "/v1/offgrid/home/recipes/enable",
            "POST",
            payload,
            headers={"Host": "evil.example", "Origin": "http://evil.example"},
        )
        self.assertEqual(status, 403)
        self.assertIn("Host", json.loads(body)["error"]["message"])
        self.assertEqual(self.runner.home_calls, [])

        status, _, _ = request(
            self.port, "/v1/offgrid/home", headers={"Host": "evil.example"}
        )
        self.assertEqual(status, 403)

        status, _, _ = request(
            self.port,
            "/v1/offgrid/home",
            headers={"Host": "127.0.0.1@evil.example"},
        )
        self.assertEqual(status, 403)

        status, _, _ = request(
            self.port,
            "/v1/offgrid/home",
            headers={"Host": "127.0.0.1%00"},
        )
        self.assertEqual(status, 403)

    def test_remote_peer_without_key_cannot_spoof_a_loopback_host(self):
        server = StudioServer("0.0.0.0", 0)
        try:
            handler = types.SimpleNamespace(
                headers={"Host": f"127.0.0.1:{server.port}"},
                client_address=("192.168.1.50", 51234),
                close_connection=False,
            )
            # The Host check alone would accept this spoofed request.
            self.assertTrue(server._host_allowed(handler))
            sent = []
            server._send_error = lambda _handler, code, message: sent.append(
                (code, message)
            )
            self.assertFalse(server._require_host(handler))
            self.assertTrue(handler.close_connection)
            self.assertEqual(
                sent, [(403, "remote Studio access requires an access key")]
            )
        finally:
            server.httpd.server_close()

        keyed = StudioServer("0.0.0.0", 0, api_key="secret")
        try:
            self.assertTrue(keyed._require_host(handler))
        finally:
            keyed.httpd.server_close()

    def test_loopback_host_header_still_works(self):
        status, _, _ = request(
            self.port, "/health", headers={"Host": f"localhost:{self.port}"}
        )
        self.assertEqual(status, 200)

    def test_url_encodes_a_scoped_ipv6_zone_separator(self):
        server = StudioServer.__new__(StudioServer)
        server.host = "fe80::1%eth0"
        server.httpd = types.SimpleNamespace(
            server_address=("fe80::1%eth0", 8099)
        )
        self.assertEqual(server.url, "http://[fe80::1%25eth0]:8099/")
        host = urllib.parse.urlsplit(server.url).netloc
        self.assertEqual(
            StudioServer._host_name(host), "fe80::1%eth0"
        )

    def test_scoped_ipv6_host_matching_normalizes_only_ipv6_zones(self):
        self.assertEqual(
            StudioServer._host_name("[fe80::1%25eth0]:8099"), "fe80::1%eth0"
        )
        self.assertEqual(
            StudioServer._host_name("[fe80::1%eth0]:8099"), "fe80::1%eth0"
        )

        server = StudioServer.__new__(StudioServer)
        server.host = "fe80::1%eth0"
        server.api_key = ""
        for host in ("[fe80::1%25eth0]:8099", "[fe80::1%eth0]:8099"):
            handler = types.SimpleNamespace(headers={"Host": host})
            self.assertTrue(server._host_allowed(handler), host)

        wrong_zone = types.SimpleNamespace(
            headers={"Host": "[fe80::1%25eth1]:8099"}
        )
        self.assertFalse(server._host_allowed(wrong_zone))

        # A percent escape on an IPv4 literal is not an IPv6 zone and must not
        # be stripped into a loopback match.
        self.assertEqual(StudioServer._host_name("127.0.0.1%00"), "127.0.0.1%00")
        ipv4 = StudioServer.__new__(StudioServer)
        ipv4.host = "127.0.0.1"
        ipv4.api_key = ""
        for host in ("127.0.0.1%00", "127.0.0.1%25eth0"):
            handler = types.SimpleNamespace(headers={"Host": host})
            self.assertFalse(ipv4._host_allowed(handler), host)

    def test_scoped_ipv6_bind_zones_are_not_rfc6874_decoded(self):
        # A bind address uses % literally, so this is interface "25eth0",
        # not the RFC 6874 URI spelling of interface "eth0".
        server = StudioServer.__new__(StudioServer)
        server.host = "fe80::1%25eth0"
        server.api_key = ""
        for host in ("[fe80::1%25eth0]:8099", "[fe80::1%25]:8099"):
            handler = types.SimpleNamespace(headers={"Host": host})
            self.assertFalse(server._host_allowed(handler), host)
        handler = types.SimpleNamespace(
            headers={"Host": "[fe80::1%2525eth0]:8099"}
        )
        self.assertTrue(server._host_allowed(handler))

        numeric = StudioServer.__new__(StudioServer)
        numeric.host = "fe80::1%25"
        numeric.api_key = ""
        self.assertFalse(
            numeric._host_allowed(
                types.SimpleNamespace(headers={"Host": "[fe80::1%25]:8099"})
            )
        )
        self.assertTrue(
            numeric._host_allowed(
                types.SimpleNamespace(
                    headers={"Host": "[fe80::1%2525]:8099"}
                )
            )
        )
        self.assertEqual(StudioServer._host_name("[fe80::1%25]:8099"), "")

    def test_keyed_lan_access_accepts_a_hostname_for_the_bind_address(self):
        keyed = StudioServer.__new__(StudioServer)
        keyed.host = "192.168.1.20"
        keyed.api_key = "secret"
        handler = types.SimpleNamespace(
            headers={"Host": "studio.lan:8099"},
            client_address=("192.168.1.50", 51234),
        )
        self.assertTrue(keyed._host_allowed(handler))
        self.assertTrue(keyed._peer_allowed(handler))

        keyless = StudioServer.__new__(StudioServer)
        keyless.host = "192.168.1.20"
        keyless.api_key = ""
        self.assertFalse(keyless._host_allowed(handler))
        self.assertFalse(keyless._peer_allowed(handler))

    def test_login_redirect_helper_rejects_network_paths(self):
        self.assertEqual(StudioServer._safe_local_path("//evil.example"), "/")
        self.assertEqual(StudioServer._safe_local_path("https://evil.example"), "/")
        self.assertEqual(StudioServer._safe_local_path("/\\evil.example"), "/")
        self.assertEqual(StudioServer._safe_local_path("/c/abc"), "/c/abc")

    def test_unknown_api_is_json_404(self):
        status, _, body = request(self.port, "/v1/not-a-route")
        self.assertEqual(status, 404)
        self.assertIn("not found", json.loads(body)["error"]["message"])

    def start_keyed(self, runner=None, **options):
        server, thread = self.start_keyed_unmanaged(
            runner or FakeRunner(), api_key="secret", **options
        )

        def cleanup():
            server.stop()
            thread.join(timeout=2)

        self.addCleanup(cleanup)
        return server

    def start_keyed_unmanaged(
        self, runner, session_file=None, api_key="secret", **options
    ):
        server = StudioServer(
            "127.0.0.1",
            0,
            runner,
            api_key=api_key,
            session_file=session_file,
            **options,
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, thread

    def login_cookie(self, server, key="secret"):
        status, headers, body = request(
            server.port,
            "/v1/offgrid/session",
            "POST",
            {"key": key},
        )
        self.assertEqual(status, 200, body)
        set_cookie = headers.get("Set-Cookie", "")
        self.assertIn("HttpOnly", set_cookie)
        self.assertIn("SameSite=Lax", set_cookie)
        self.assertIn("Max-Age=", set_cookie)
        cookie = set_cookie.split(";", 1)[0]
        self.assertTrue(cookie.startswith("offgrid_studio="))
        self.assertNotIn("secret", cookie)
        return cookie

    def test_login_accepts_a_key_copied_with_a_trailing_newline(self):
        server = self.start_keyed()
        status, headers, body = request(
            server.port,
            "/v1/offgrid/session",
            "POST",
            {"key": " secret\n"},
        )
        self.assertEqual(status, 200, body)
        self.assertIn("offgrid_studio=", headers.get("Set-Cookie", ""))

    def test_keyed_studio_uses_a_login_page_session_and_logout(self):
        server = self.start_keyed()
        opener = urllib.request.build_opener(NoRedirect)
        try:
            opener.open(f"http://127.0.0.1:{server.port}/", timeout=10)
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 302)
            location = exc.headers.get("Location") or ""
            self.assertTrue(location.startswith("/login"))
            self.assertIsNone(exc.headers.get("Set-Cookie"))
            self.assertEqual(exc.headers.get("X-Frame-Options"), "DENY")
        else:
            self.fail("an unauthorised keyed Studio page was served")

        status, _, body = request(server.port, "/login")
        self.assertEqual(status, 200)
        page = body.decode("utf-8")
        self.assertIn("Access key", page)
        self.assertIn('type="password"', page)
        self.assertNotIn("secret", page)
        self.assertNotIn("?key=", page)

        status, headers, body = request(server.port, "/v1/offgrid/session")
        self.assertEqual(status, 200)
        self.assertIsNone(headers.get("Set-Cookie"))
        session = json.loads(body)
        self.assertTrue(session["required"])
        self.assertFalse(session["authenticated"])

        status, _, body = request(server.port, "/v1/models")
        self.assertEqual(status, 401)
        self.assertIn("access key", json.loads(body)["error"]["message"])

        status, headers, wrong_body = request(
            server.port,
            "/v1/offgrid/session",
            "POST",
            {"key": "wrong"},
        )
        self.assertEqual(status, 401)
        self.assertIsNone(headers.get("Set-Cookie"))
        self.assertNotIn("wrong", wrong_body.decode("utf-8"))

        cookie = self.login_cookie(server)

        status, _, body = request(
            server.port, "/v1/models", headers={"Cookie": cookie}
        )
        self.assertEqual(status, 200)
        self.assertIn("offgrid", body.decode("utf-8"))

        status, _, body = request(
            server.port, "/", headers={"Cookie": cookie}
        )
        self.assertEqual(status, 200)
        self.assertIn("offgrid-badge", body.decode("utf-8"))

        status, headers, body = request(
            server.port,
            "/v1/offgrid/session",
            headers={"Cookie": cookie},
        )
        self.assertEqual(status, 200)
        session = json.loads(body)
        self.assertTrue(session["authenticated"])
        self.assertGreater(session["expires_in"], 0)
        refreshed = headers.get("Set-Cookie", "")
        self.assertIn("offgrid_studio=", refreshed)
        self.assertIn(cookie.split("=", 1)[1], refreshed)
        self.assertGreater(
            int(refreshed.split("Max-Age=", 1)[1].split(";", 1)[0]), 0
        )

        status, _, _ = request(
            server.port,
            "/v1/models",
            headers={"Cookie": "offgrid_studio=secret"},
        )
        self.assertEqual(status, 401)

        status, headers, _ = request(
            server.port,
            "/v1/offgrid/logout",
            "POST",
            {},
            {"Cookie": cookie},
        )
        self.assertEqual(status, 200)
        set_cookie = headers.get("Set-Cookie", "")
        self.assertIn("Max-Age=0", set_cookie)
        self.assertIn("offgrid_studio=", set_cookie)

        status, _, _ = request(
            server.port, "/v1/models", headers={"Cookie": cookie}
        )
        self.assertEqual(status, 401)
        status, headers, body = request(
            server.port,
            "/v1/offgrid/session",
            headers={"Cookie": cookie},
        )
        self.assertEqual(status, 200)
        self.assertFalse(json.loads(body)["authenticated"])
        self.assertIsNone(headers.get("Set-Cookie"))

        connection = http.client.HTTPConnection(
            "127.0.0.1", server.port, timeout=10
        )
        try:
            connection.request(
                "GET",
                "//evil.example/?key=secret",
                headers={"Host": f"127.0.0.1:{server.port}"},
            )
            response = connection.getresponse()
            # The HTTP parser collapses the leading //; either a normal login
            # redirect or a refusal is safe, but never an open redirect.
            self.assertIn(response.status, (302, 401))
            location = response.getheader("Location") or ""
            self.assertNotIn("secret", location)
            if location:
                self.assertEqual(location, "/login")
            response.read()
        finally:
            connection.close()

    def test_login_redirects_an_already_signed_in_client_to_studio(self):
        server = self.start_keyed()
        cookie = self.login_cookie(server)
        opener = urllib.request.build_opener(NoRedirect)
        cases = (
            ("/login", "/"),
            ("/login?next=%2Fc%2Fabc", "/c/abc"),
            ("/login?next=%2F%2Fevil.example", "/"),
        )
        for path, expected in cases:
            req = urllib.request.Request(
                f"http://127.0.0.1:{server.port}{path}",
                headers={"Cookie": cookie},
            )
            try:
                opener.open(req, timeout=10)
            except urllib.error.HTTPError as exc:
                self.assertEqual(exc.code, 302, path)
                self.assertEqual(exc.headers.get("Location"), expected, path)
                self.assertEqual(exc.headers.get("Set-Cookie"), None, path)
            else:
                self.fail(f"a signed-in client saw the login form at {path}")

        status, _, body = request(server.port, "/login")
        self.assertEqual(status, 200)
        self.assertIn("Access key", body.decode("utf-8"))

        status, _, body = request(
            server.port,
            "/login",
            headers={"Cookie": "offgrid_studio=stale"},
        )
        self.assertEqual(status, 200)
        self.assertIn("Access key", body.decode("utf-8"))

    def test_url_access_keys_are_ignored_and_do_not_set_a_cookie(self):
        server = self.start_keyed()
        opener = urllib.request.build_opener(NoRedirect)
        try:
            opener.open(
                f"http://127.0.0.1:{server.port}/?key=secret", timeout=10
            )
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 302)
            self.assertEqual(exc.headers.get("Location"), "/login")
            self.assertIsNone(exc.headers.get("Set-Cookie"))
        else:
            self.fail("a URL access key was accepted")

    def test_loopback_without_an_access_key_still_runs_open(self):
        status, _, body = request(self.port, "/v1/offgrid/session")
        self.assertEqual(status, 200)
        session = json.loads(body)
        self.assertFalse(session["required"])
        self.assertTrue(session["authenticated"])
        status, _, body = request(self.port, "/")
        self.assertEqual(status, 200)
        self.assertIn("offgrid-badge", body.decode("utf-8"))

    def test_idle_session_expires_and_only_that_session_is_revoked(self):
        server = self.start_keyed(
            session_idle_seconds=60, session_ttl_seconds=3600
        )
        clock = {"now": 1000.0}
        server.sessions._clock = lambda: clock["now"]
        first = self.login_cookie(server)
        second = self.login_cookie(server)

        status, _, _ = request(
            server.port, "/v1/models", headers={"Cookie": first}
        )
        self.assertEqual(status, 200)
        status, _, _ = request(
            server.port,
            "/v1/offgrid/logout",
            "POST",
            {},
            {"Cookie": first},
        )
        self.assertEqual(status, 200)
        status, _, _ = request(
            server.port, "/v1/models", headers={"Cookie": first}
        )
        self.assertEqual(status, 401)
        status, _, _ = request(
            server.port, "/v1/models", headers={"Cookie": second}
        )
        self.assertEqual(status, 200)

        clock["now"] += 61
        status, _, body = request(
            server.port,
            "/v1/offgrid/session",
            headers={"Cookie": second},
        )
        self.assertEqual(status, 200)
        self.assertFalse(json.loads(body)["authenticated"])
        status, _, _ = request(
            server.port, "/v1/models", headers={"Cookie": second}
        )
        self.assertEqual(status, 401)

        fresh = self.login_cookie(server)
        status, _, _ = request(
            server.port, "/v1/models", headers={"Cookie": fresh}
        )
        self.assertEqual(status, 200)
        status, _, _ = request(
            server.port,
            "/v1/offgrid/logout",
            "POST",
            {},
            {"Cookie": fresh},
        )
        self.assertEqual(status, 200)
        status, _, _ = request(
            server.port, "/v1/models", headers={"Cookie": fresh}
        )
        self.assertEqual(status, 401)

    def test_absolute_session_lifetime_expires_even_when_active(self):
        server = self.start_keyed(
            session_idle_seconds=60, session_ttl_seconds=120
        )
        clock = {"now": 1000.0}
        server.sessions._clock = lambda: clock["now"]
        cookie = self.login_cookie(server)

        for _ in range(2):
            clock["now"] += 50
            status, _, _ = request(
                server.port, "/v1/models", headers={"Cookie": cookie}
            )
            self.assertEqual(status, 200)
        # The idle clock was refreshed, but the 120-second absolute limit
        # still ends the session.
        clock["now"] += 21
        status, _, _ = request(
            server.port, "/v1/models", headers={"Cookie": cookie}
        )
        self.assertEqual(status, 401)

    def test_background_info_polling_does_not_extend_an_idle_session(self):
        server = self.start_keyed(
            session_idle_seconds=60, session_ttl_seconds=3600
        )
        clock = {"now": 1000.0}
        server.sessions._clock = lambda: clock["now"]
        cookie = self.login_cookie(server)

        clock["now"] += 31
        status, _, _ = request(
            server.port, "/v1/offgrid/info", headers={"Cookie": cookie}
        )
        self.assertEqual(status, 200)
        clock["now"] += 31
        status, _, _ = request(
            server.port, "/v1/models", headers={"Cookie": cookie}
        )
        self.assertEqual(status, 401)

    def test_keyed_session_survives_a_hub_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            session_file = Path(tmp) / ".offgrid" / "studio-sessions.json"
            first, first_thread = self.start_keyed_unmanaged(
                FakeRunner(), session_file
            )
            try:
                cookie = self.login_cookie(first)
            finally:
                first.stop()
                first_thread.join(timeout=2)

            second, second_thread = self.start_keyed_unmanaged(
                FakeRunner(), session_file
            )
            try:
                status, _, body = request(
                    second.port, "/v1/models", headers={"Cookie": cookie}
                )
                self.assertEqual(status, 200, body)
                status, _, body = request(
                    second.port, "/", headers={"Cookie": cookie}
                )
                self.assertEqual(status, 200, body)
            finally:
                second.stop()
                second_thread.join(timeout=2)

    def test_keyed_logout_survives_a_hub_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            session_file = Path(tmp) / ".offgrid" / "studio-sessions.json"
            first, first_thread = self.start_keyed_unmanaged(
                FakeRunner(), session_file
            )
            try:
                cookie = self.login_cookie(first)
                status, _, body = request(
                    first.port,
                    "/v1/offgrid/logout",
                    "POST",
                    {},
                    {"Cookie": cookie},
                )
                self.assertEqual(status, 200, body)
            finally:
                first.stop()
                first_thread.join(timeout=2)

            second, second_thread = self.start_keyed_unmanaged(
                FakeRunner(), session_file
            )
            try:
                status, _, _ = request(
                    second.port, "/v1/models", headers={"Cookie": cookie}
                )
                self.assertEqual(status, 401)
            finally:
                second.stop()
                second_thread.join(timeout=2)

    def test_key_change_invalidates_a_saved_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            session_file = Path(tmp) / ".offgrid" / "studio-sessions.json"
            first, first_thread = self.start_keyed_unmanaged(
                FakeRunner(), session_file, api_key="old-key"
            )
            try:
                cookie = self.login_cookie(first, key="old-key")
            finally:
                first.stop()
                first_thread.join(timeout=2)

            second, second_thread = self.start_keyed_unmanaged(
                FakeRunner(), session_file, api_key="new-key"
            )
            try:
                status, _, _ = request(
                    second.port, "/v1/models", headers={"Cookie": cookie}
                )
                self.assertEqual(status, 401)
            finally:
                second.stop()
                second_thread.join(timeout=2)

    def test_forged_session_file_does_not_bypass_the_access_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            session_file = Path(tmp) / ".offgrid" / "studio-sessions.json"
            token = "chosen-token"
            session_file.parent.mkdir(parents=True)
            session_file.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "sessions": {
                            hashlib.sha256(token.encode("utf-8")).hexdigest(): {
                                "created": 1000.0,
                                "expires": 9999999999.0,
                            }
                        },
                        "mac": "0" * 64,
                    }
                ),
                encoding="utf-8",
            )
            server, thread = self.start_keyed_unmanaged(FakeRunner(), session_file)
            try:
                status, _, _ = request(
                    server.port,
                    "/v1/models",
                    headers={"Cookie": f"offgrid_studio={token}"},
                )
                self.assertEqual(status, 401)
            finally:
                server.stop()
                thread.join(timeout=2)

    def test_login_rate_limiting_blocks_retries_until_the_window_passes(self):
        server = self.start_keyed(
            login_max_attempts=2, login_window_seconds=60
        )
        clock = {"now": 1000.0}
        server.login_limiter._clock = lambda: clock["now"]
        for _ in range(2):
            status, _, _ = request(
                server.port,
                "/v1/offgrid/session",
                "POST",
                {"key": "wrong"},
            )
            self.assertEqual(status, 401)
        status, headers, body = request(
            server.port,
            "/v1/offgrid/session",
            "POST",
            {"key": "wrong"},
        )
        self.assertEqual(status, 429)
        self.assertGreater(int(headers.get("Retry-After", "0")), 0)
        self.assertIn("too many", body.decode("utf-8").lower())
        status, _, _ = request(
            server.port,
            "/v1/offgrid/session",
            "POST",
            {"key": "secret"},
        )
        self.assertEqual(status, 429)

        clock["now"] += 61
        status, headers, _ = request(
            server.port,
            "/v1/offgrid/session",
            "POST",
            {"key": "secret"},
        )
        self.assertEqual(status, 200)
        self.assertIn("offgrid_studio=", headers.get("Set-Cookie", ""))

    def test_private_access_key_files_are_read_and_permissions_are_checked(self):
        from offgrid.studio import StudioError, load_access_key_file

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "studio.key"
            path.write_text("private-key\n", encoding="utf-8")
            if os.name == "posix":
                os.chmod(path, 0o600)
            self.assertEqual(load_access_key_file(path), "private-key")

            if os.name == "posix":
                os.chmod(path, 0o644)
                with self.assertRaises(StudioError) as caught:
                    load_access_key_file(path)
                self.assertIn("not private", str(caught.exception))

                link = Path(directory) / "studio-link.key"
                link.symlink_to(path)
                with self.assertRaises(StudioError) as caught:
                    load_access_key_file(link)
                self.assertIn("symlink", str(caught.exception))

            if os.name == "posix":
                os.chmod(path, 0o600)
            path.write_text("", encoding="utf-8")
            with self.assertRaises(StudioError) as caught:
                load_access_key_file(path)
            self.assertIn("empty", str(caught.exception))

            with self.assertRaises(StudioError) as caught:
                load_access_key_file(Path(directory) / "missing.key")
            self.assertIn("not found", str(caught.exception))


class ReplyFormattingTests(unittest.TestCase):
    def test_reply_mentions_changed_files_and_verification(self):
        from offgrid.models import Stats
        from offgrid.orchestrator import AgentRun, RunResult
        from offgrid.studio import _reply

        result = RunResult(
            task="fix",
            summary="fixed it",
            changed=["app.py"],
            verify_command="python3 -m unittest",
            verify_ok=True,
            runs=[AgentRun(agent="coder", turns=2)],
            stats=Stats(prompt_tokens=10, completion_tokens=5),
        )
        reply = _reply(result)
        self.assertIn("fixed it", reply["content"])
        self.assertIn("app.py", reply["content"])
        self.assertIn("Verified", reply["content"])
        self.assertIn("coder (2 turns)", reply["content"])
        self.assertEqual(reply["usage"]["total_tokens"], 15)
