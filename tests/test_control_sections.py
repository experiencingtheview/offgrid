"""Tests for the command-center section wrappers."""

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from offgrid.config import Config
from offgrid.control_sections import (
    CodingError,
    ControlCoding,
    ControlHub,
    ControlLibrary,
    HubSectionError,
    LibraryError,
)
from offgrid.fleet import Fleet, FleetError
from offgrid.guard_events import GuardEventStore
from offgrid.hub_access import HubAccessStore
from offgrid.wall_lock import WallLockStore

REPO_ROOT = Path(__file__).resolve().parents[1]


class TempRoot(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-section-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)


class LibrarySectionTests(TempRoot):
    def test_empty_overview_lists_collections_without_creating_files(self):
        section = ControlLibrary(self.root, Config(workspace=str(self.root)))
        overview = section.overview()
        self.assertEqual(overview["stats"]["files"], 0)
        self.assertEqual(overview["downloaded"], [])
        self.assertEqual(overview["root"], str(self.root / "offgrid-library"))
        ids = {entry["id"] for entry in overview["entries"]}
        self.assertIn("water", ids)
        self.assertIn("python", ids)
        self.assertFalse((self.root / "offgrid-library").exists())
        self.assertEqual(section.search("water"), [])
        self.assertEqual(section.list_downloaded(), [])

    def test_save_search_read_note_and_overview(self):
        section = ControlLibrary(self.root, Config(workspace=str(self.root)))
        saved = section.save_text("Water Safety Notes", "Boil water for one minute.\nFilter first.")
        self.assertTrue(saved["ok"])
        self.assertEqual(saved["path"], "notes/water-safety-notes.md")
        self.assertEqual(saved["title"], "Water Safety Notes")
        note = self.root / "offgrid-library" / saved["path"]
        self.assertTrue(note.is_file())
        self.assertIn("Boil water", note.read_text(encoding="utf-8"))
        hits = section.search("water safety")
        self.assertTrue(hits)
        self.assertTrue(any("water-safety-notes" in hit for hit in hits))
        text = section.read(saved["path"])
        self.assertIn("Boil water for one minute.", text)
        self.assertTrue(text.splitlines()[0].startswith("1| "))
        overview = section.overview()
        self.assertEqual(overview["stats"]["files"], 1)
        paths = [item["path"] for item in overview["downloaded"]]
        self.assertIn("notes/water-safety-notes.md", paths)
        self.assertTrue(any(item["title"] == "Water Safety Notes" for item in section.list_downloaded()))
        with self.assertRaises(LibraryError):
            section.save_text("Water Safety Notes", "Different text")

    def test_save_note_refuses_overwrite_unless_asked(self):
        section = ControlLibrary(self.root)
        section.save_text("My Note", "first")
        with self.assertRaises(LibraryError) as caught:
            section.save_text("My Note", "second")
        self.assertIn("already exists", str(caught.exception))
        replaced = section.save_text("My Note", "second", overwrite=True)
        self.assertTrue(replaced["ok"])
        self.assertIn("second", section.read("notes/my-note.md"))
        self.assertNotIn("first", section.read("notes/my-note.md"))

    def test_save_note_validates_title_text_and_size(self):
        section = ControlLibrary(self.root)
        for title, text in (
            ("", "hello"),
            ("   ", "hello"),
            ("Note", 42),
            ("Note", "x" * 500_001),
        ):
            with self.subTest(title=title):
                with self.assertRaises(LibraryError):
                    section.save_text(title, text)
        odd = section.save_text("  My / Odd Title!  ", "ok")
        self.assertEqual(odd["path"], "notes/my-odd-title.md")

    def test_read_rejects_traversal_and_missing_files(self):
        section = ControlLibrary(self.root)
        section.save_text("Inside", "hello")
        outside = self.root / "outside.txt"
        outside.write_text("secret", encoding="utf-8")
        for path in ("../outside.txt", "..\\outside.txt", "/etc/passwd", ""):
            with self.subTest(path=path):
                with self.assertRaises(LibraryError):
                    section.read(path)
        with self.assertRaises(LibraryError):
            section.read("notes/missing.md")
        (self.root / "offgrid-library" / "archive.zim").write_bytes(b"ZIM")
        with self.assertRaises(LibraryError):
            section.read("archive.zim")

    def test_search_limit_window_and_empty_queries(self):
        section = ControlLibrary(self.root)
        section.save_text("Water", "water water water")
        section.save_text("Food", "food storage")
        self.assertEqual(section.search("   "), [])
        self.assertLessEqual(len(section.search("water", limit=1)), 1)
        text = section.read("notes/water.md", offset=2, limit=1)
        self.assertEqual(len(text.splitlines()), 1)
        self.assertTrue(text.startswith("2| "))


class CodingSectionTests(TempRoot):
    def setUp(self):
        super().setUp()
        (self.root / "README.md").write_text("# Demo\n", encoding="utf-8")

    def test_overview_lists_files_and_templates(self):
        section = ControlCoding(self.root)
        overview = section.overview()
        self.assertEqual(overview["root"], str(self.root.resolve()))
        self.assertIn("README.md", overview["files"])
        self.assertEqual(overview["templates"], ["blank", "python", "web"])
        self.assertIn("README.md", overview["tree"])
        self.assertEqual(overview["projects"], [])
        self.assertEqual(overview["recent_runs"], [])

    def test_create_projects_with_templates(self):
        section = ControlCoding(self.root)
        python_project = section.create_project("solar-monitor", "python")
        self.assertTrue(python_project["ok"])
        self.assertEqual(python_project["path"], "projects/solar-monitor")
        base = self.root / "projects" / "solar-monitor"
        self.assertIn("projects/solar-monitor/main.py", python_project["files"])
        self.assertTrue((base / "main.py").is_file())
        self.assertIn("solar-monitor", (base / "main.py").read_text(encoding="utf-8"))
        self.assertTrue((base / "README.md").is_file())
        self.assertTrue((base / "test_main.py").is_file())
        web = section.create_project("trail-map", "web")
        self.assertTrue((self.root / "projects" / "trail-map" / "index.html").is_file())
        self.assertTrue((self.root / "projects" / "trail-map" / "style.css").is_file())
        blank = section.create_project("notes_2026", "blank")
        self.assertEqual(blank["files"], ["projects/notes_2026/README.md"])
        self.assertEqual(section.overview()["projects"], ["notes_2026", "solar-monitor", "trail-map"])

    def test_create_project_rejects_bad_names_duplicates_and_templates(self):
        section = ControlCoding(self.root)
        section.create_project("good-name", "blank")
        for name in ("", "  ", "../evil", "a/b", ".hidden", "bad name", "x" * 41, "a\\b"):
            with self.subTest(name=name):
                with self.assertRaises(CodingError):
                    section.create_project(name)
        with self.assertRaises(CodingError) as duplicate:
            section.create_project("good-name", "blank")
        self.assertIn("already exists", str(duplicate.exception))
        with self.assertRaises(CodingError):
            section.create_project("fresh", "unknown")
        self.assertFalse((self.root / "evil").exists())

    def test_read_file_returns_text_and_rejects_secret_or_unsafe_paths(self):
        (self.root / "app.py").write_text("print('hello')\n", encoding="utf-8")
        (self.root / "data.bin").write_bytes(b"\x00\x01\x02")
        (self.root / ".env").write_text("API_KEY=real-secret", encoding="utf-8")
        (self.root / "id_rsa").write_text("private", encoding="utf-8")
        (self.root / "server.key").write_text("private", encoding="utf-8")
        (self.root / ".git").mkdir()
        (self.root / ".git" / "config").write_text("[core]", encoding="utf-8")
        section = ControlCoding(self.root)
        opened = section.read_file("app.py")
        self.assertEqual(opened["content"], "print('hello')\n")
        self.assertEqual(opened["path"], "app.py")
        self.assertEqual(opened["size"], (self.root / "app.py").stat().st_size)
        for path in (
            "",
            "../outside.txt",
            "/etc/passwd",
            ".env",
            "id_rsa",
            "server.key",
            ".git/config",
            "data.bin",
            "missing.py",
        ):
            with self.subTest(path=path):
                with self.assertRaises(CodingError):
                    section.read_file(path)
        with self.assertRaises(CodingError):
            section.read_file("app.py", max_bytes=2)

    def test_read_file_rejects_secret_in_nested_folder(self):
        nested = self.root / "projects" / "app"
        nested.mkdir(parents=True)
        (nested / "secrets.json").write_text("{}", encoding="utf-8")
        (nested / "notes.md").write_text("ok", encoding="utf-8")
        section = ControlCoding(self.root)
        self.assertEqual(section.read_file("projects/app/notes.md")["content"], "ok")
        with self.assertRaises(CodingError):
            section.read_file("projects/app/secrets.json")

    def test_write_file_requires_confirmation_and_stays_inside_workspace(self):
        section = ControlCoding(self.root)
        with self.assertRaises(CodingError) as caught:
            section.write_file("src/app.py", "print(1)\n")
        self.assertIn("confirm", str(caught.exception))
        self.assertFalse((self.root / "src" / "app.py").exists())
        written = section.write_file("src/app.py", "print(1)\n", confirm=True)
        self.assertTrue(written["ok"])
        self.assertEqual(written["path"], "src/app.py")
        self.assertEqual(written["bytes"], 9)
        self.assertEqual((self.root / "src" / "app.py").read_text(encoding="utf-8"), "print(1)\n")
        updated = section.write_file("src/app.py", "print(2)\n", confirm=True)
        self.assertTrue(updated["ok"])
        self.assertEqual(section.read_file("src/app.py")["content"], "print(2)\n")
        for path in (
            "",
            "../outside.py",
            "/tmp/outside.py",
            ".env",
            "id_ed25519",
            ".git/hooks/pre-commit",
            "keys/private.pem",
        ):
            with self.subTest(path=path):
                with self.assertRaises(CodingError):
                    section.write_file(path, "x", confirm=True)
        with self.assertRaises(CodingError):
            section.write_file("big.txt", "x" * 2_000_001, confirm=True)
        with self.assertRaises(CodingError):
            section.write_file("src", "not a file", confirm=True)

    @unittest.skipUnless(os.name == "posix", "symlink creation needs POSIX")
    def test_coding_rejects_symlink_escape(self):
        outside = tempfile.TemporaryDirectory(prefix="offgrid-outside-")
        self.addCleanup(outside.cleanup)
        outside_path = Path(outside.name)
        (outside_path / "secret.txt").write_text("do not read", encoding="utf-8")
        try:
            (self.root / "link").symlink_to(outside_path, target_is_directory=True)
        except OSError:
            self.skipTest("symlinks are not available")
        section = ControlCoding(self.root)
        with self.assertRaises(CodingError):
            section.read_file("link/secret.txt")
        with self.assertRaises(CodingError):
            section.write_file("link/new.txt", "x", confirm=True)
        self.assertFalse((outside_path / "new.txt").exists())

    def test_listing_and_overview_hide_secret_names_and_links(self):
        (self.root / "main.py").write_text("print('ok')\n", encoding="utf-8")
        (self.root / "credentials.json").write_text("{\"key\": \"SECRET_VALUE\"}", encoding="utf-8")
        (self.root / ".env").write_text("TOKEN=SECRET_VALUE", encoding="utf-8")
        projects = self.root / "projects"
        (projects / "good").mkdir(parents=True)
        (projects / "secret-notes").mkdir()
        (projects / ".hidden").mkdir()
        section = ControlCoding(self.root)
        overview = section.overview()
        self.assertEqual(set(section.list_files()), {"README.md", "main.py"})
        self.assertEqual(set(overview["files"]), {"README.md", "main.py"})
        self.assertIn("main.py", overview["tree"])
        self.assertNotIn("credentials", overview["tree"])
        self.assertEqual(overview["projects"], ["good"])
        self.assertNotIn("SECRET_VALUE", json.dumps(overview))

    def test_secret_files_do_not_consume_the_listing_limit(self):
        (self.root / "main.py").write_text("print('ok')\n", encoding="utf-8")
        for index in range(60):
            (self.root / f"credentials-{index:02d}.json").write_text("{}", encoding="utf-8")
        section = ControlCoding(self.root)
        listed = section.list_files(limit=20)
        self.assertIn("main.py", listed)
        self.assertLessEqual(len(listed), 20)
        self.assertFalse(any("credentials" in name for name in listed))

    def test_run_task_uses_injected_runner_and_sanitizes_meta(self):
        class Runner:
            def __init__(self):
                self.tasks = []

            def run(self, task):
                self.tasks.append(task)
                return {
                    "content": "Updated app.py",
                    "changed_files": ["app.py", "README.md"],
                    "verify": {"command": "python3 -m unittest", "ok": True},
                    "usage": {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6},
                    "agents": [{"agent": "coder", "turns": 2}],
                    "token": "peer-secret-token",
                }

        runner = Runner()
        section = ControlCoding(self.root)
        result = section.run_task("add a greeting", runner=runner)
        self.assertEqual(runner.tasks, ["add a greeting"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["content"], "Updated app.py")
        self.assertEqual(result["task"], "add a greeting")
        self.assertEqual(result["meta"]["changed"], ["app.py", "README.md"])
        self.assertEqual(result["meta"]["verify"]["ok"], True)
        self.assertEqual(result["meta"]["usage"]["total_tokens"], 6)
        self.assertNotIn("peer-secret-token", json.dumps(result))

    def test_run_task_accepts_run_result_like_object_and_factory(self):
        class Result:
            def as_dict(self):
                return {"summary": "Created a project", "changed_files": ["main.py"]}

        class Runner:
            def run(self, task):
                return Result()

        section = ControlCoding(self.root, runner_factory=Runner)
        result = section.run_task("make a starter", use_ai=True)
        self.assertEqual(result["content"], "Created a project")
        self.assertEqual(result["meta"]["changed"], ["main.py"])
        self.assertTrue(result["use_ai"])

    def test_run_task_requires_runner_text_and_wraps_errors(self):
        section = ControlCoding(self.root)
        for task in ("", "   ", None, 7):
            with self.subTest(task=task):
                with self.assertRaises(CodingError):
                    section.run_task(task, runner=mock.Mock())
        with self.assertRaises(CodingError) as missing:
            section.run_task("fix a bug")
        self.assertIn("local model", str(missing.exception))
        with self.assertRaises(CodingError):
            section.run_task("fix a bug", runner=object())

        class Broken:
            def run(self, task):
                raise RuntimeError("model offline")

        with self.assertRaises(CodingError) as broken:
            section.run_task("fix a bug", runner=Broken())
        self.assertIn("model offline", str(broken.exception))
        factory = mock.Mock(side_effect=RuntimeError("no team"))
        with self.assertRaises(CodingError):
            ControlCoding(self.root, runner_factory=factory).run_task("x")

    def test_overview_reads_recent_runs_without_secrets(self):
        session_dir = self.root / ".offgrid"
        session_dir.mkdir()
        (session_dir / "20260101-000000.jsonl").write_text(
            json.dumps(
                {
                    "t": 1.0,
                    "kind": "run",
                    "data": {
                        "task": "fix token=supersecret bug",
                        "summary": "done",
                        "changed_files": ["main.py"],
                    },
                }
            )
            + "\n",
            encoding="utf-8",
        )
        overview = ControlCoding(self.root).overview()
        self.assertEqual(len(overview["recent_runs"]), 1)
        self.assertEqual(overview["recent_runs"][0]["changed"], ["main.py"])
        self.assertNotIn("supersecret", json.dumps(overview))


class HubSectionTests(TempRoot):
    def setUp(self):
        super().setUp()
        self.config = Config(workspace=str(self.root), fleet=True)
        self.config.fleet_file = ".offgrid/fleet.json"
        self.hub = ControlHub(self.root, self.config)

    def test_empty_overview_is_safe_and_token_free(self):
        overview = self.hub.overview()
        self.assertEqual(overview["workspace"], str(self.root))
        self.assertEqual(overview["devices"], [])
        self.assertTrue(overview["fleet"]["enabled"])
        self.assertEqual(overview["fleet"]["peers"], [])
        self.assertIn("last_line", overview["guard"])
        self.assertEqual(overview["wall"]["available"], True)
        self.assertFalse(overview["wall"]["pin_set"])
        self.assertTrue(overview["backup_available"])
        self.assertIn("pairing", overview["features"])
        self.assertEqual(overview["studio_url"], "")

    def test_pair_create_list_revoke_and_no_tokens_leak(self):
        created = self.hub.create_pair_code("Kitchen tablet")
        self.assertIn("code", created)
        self.assertEqual(created["label_hint"], "Kitchen tablet")
        self.assertRegex(created["code"], r"^[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}$")
        self.assertEqual(self.hub.list_devices(), [])
        store = HubAccessStore(self.root)
        claimed = store.claim_pairing_code(created["code"], "Kitchen tablet", caller="test")
        token = claimed["token"]
        devices = self.hub.list_devices()
        self.assertEqual(len(devices), 1)
        device = devices[0]
        self.assertEqual(device["label"], "Kitchen tablet")
        self.assertEqual(
            set(device),
            {"id", "label", "created_at", "last_seen_at", "expires_at"},
        )
        overview = self.hub.overview()
        self.assertEqual(len(overview["devices"]), 1)
        dumped = json.dumps(overview)
        self.assertNotIn(token, dumped)
        state = (self.root / ".offgrid" / "hub-access.json").read_text(encoding="utf-8")
        self.assertNotIn(token, state)
        self.assertTrue(self.hub.revoke_device(device["id"]))
        self.assertFalse(self.hub.revoke_device(device["id"]))
        self.assertEqual(self.hub.list_devices(), [])
        self.assertFalse(store.validate_device_token(token))
        self.assertFalse(HubAccessStore(self.root).validate_device_token(token))

    def test_revoke_all_and_invalid_inputs(self):
        first = HubAccessStore(self.root).claim_pairing_code(
            self.hub.create_pair_code()["code"], "Tablet One", caller="a"
        )
        second = HubAccessStore(self.root).claim_pairing_code(
            self.hub.create_pair_code()["code"], "Tablet Two", caller="b"
        )
        self.assertEqual(len(self.hub.list_devices()), 2)
        self.assertFalse(self.hub.revoke_device(""))
        self.assertEqual(self.hub.revoke_all(), 2)
        self.assertEqual(self.hub.list_devices(), [])
        for token in (first["token"], second["token"]):
            self.assertFalse(HubAccessStore(self.root).validate_device_token(token))
        with self.assertRaises(HubSectionError):
            self.hub.create_pair_code(123)

    def test_fleet_overview_lists_token_free_peer_and_wakes(self):
        fleet = Fleet(self.config).load()
        peer = fleet.add(
            "desk",
            "http://192.168.1.50:8776",
            token="fleet-secret-token",
            mac="aa:bb:cc:dd:ee:ff",
        )
        overview = self.hub.overview()
        self.assertEqual(len(overview["fleet"]["peers"]), 1)
        row = overview["fleet"]["peers"][0]
        self.assertEqual(row["name"], "desk")
        self.assertEqual(row["mac"], "aa:bb:cc:dd:ee:ff")
        self.assertEqual(row["url"], "http://192.168.1.50:8776")
        self.assertNotIn("fleet-secret-token", json.dumps(overview))
        fake_result = {
            "name": "desk",
            "ok": True,
            "mac": "aa:bb:cc:dd:ee:ff",
            "target": "255.255.255.255",
            "port": 9,
            "sent": 3,
            "repeats": 3,
            "token": "must-not-pass",
        }
        with mock.patch.object(Fleet, "wake_peer", return_value=fake_result):
            result = self.hub.wake_peer("desk")
        self.assertTrue(result["ok"])
        self.assertEqual(result["sent"], 3)
        self.assertNotIn("token", result)
        self.assertNotIn("must-not-pass", json.dumps(result))
        with mock.patch.object(Fleet, "wake_peer", side_effect=FleetError("no MAC saved")):
            with self.assertRaises(HubSectionError) as caught:
                self.hub.wake_peer("desk")
        self.assertEqual(caught.exception.status, 400)
        with self.assertRaises(HubSectionError):
            self.hub.wake_peer("")

    def test_guard_events_and_wall_status_in_overview(self):
        guard = GuardEventStore(self.root / ".offgrid")
        guard.record("paused", "battery 18% < 25%", "hub paused")
        wall = WallLockStore(self.root)
        wall.set_pin("2486")
        wall.lock()
        overview = self.hub.overview()
        self.assertEqual(overview["guard"]["last_event"]["kind"], "paused")
        self.assertIn("paused", overview["guard"]["last_line"])
        self.assertIn("battery 18%", overview["guard"]["last_line"])
        self.assertTrue(overview["guard"]["summary"]["paused"])
        self.assertEqual(len(overview["guard"]["recent"]), 1)
        self.assertTrue(overview["wall"]["pin_set"])
        self.assertTrue(overview["wall"]["locked"])
        self.assertNotIn("2486", json.dumps(overview))
        self.assertNotIn("pbkdf2", json.dumps(overview).lower())

    def test_guard_state_dir_env_override_and_bad_state_does_not_crash(self):
        state_dir = self.root / "hub-state"
        state_dir.mkdir()
        GuardEventStore(state_dir).record("unavailable", "no battery reading")
        with mock.patch.dict(
            os.environ, {"OFFGRID_HUB_STATE_DIR": str(state_dir)}, clear=False
        ):
            hub = ControlHub(self.root, self.config)
            overview = hub.overview()
        self.assertEqual(overview["guard"]["last_event"]["kind"], "unavailable")
        # A symlinked or corrupt optional file yields a readable field, not an exception.
        bad_root = self.root / "bad"
        (bad_root / ".offgrid").mkdir(parents=True)
        (bad_root / ".offgrid" / "fleet.json").write_text("{not json", encoding="utf-8")
        bad = ControlHub(bad_root, Config(workspace=str(bad_root), fleet=True))
        bad_overview = bad.overview()
        self.assertEqual(bad_overview["fleet"]["peers"], [])

    @unittest.skipUnless(os.name == "posix", "POSIX permissions only")
    def test_hub_state_files_remain_private(self):
        self.hub.create_pair_code("Tablet")
        path = self.root / ".offgrid" / "hub-access.json"
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)


if __name__ == "__main__":
    unittest.main()
