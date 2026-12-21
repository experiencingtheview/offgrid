"""Tests for guided, reversible security actions."""

import hashlib
import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from offgrid import audit
from offgrid.embedded_runtime import EmbeddedRuntimeError
from offgrid.hub_access import HubAccessError, HubAccessStore
from offgrid.private import windows_acl_owner_only, windows_acl_snapshot
from offgrid.security_actions import (
    SecurityActions,
    SecurityActionsError,
)

SECRET = "supersecretvalue"


class FakeClock:
    def __init__(self, now=1_800_000_000.0):
        self.now = float(now)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += float(seconds)


class FakeModes:
    """In-memory POSIX-like mode table, safe on Windows."""

    def __init__(self, root):
        self.root = Path(root)
        self.modes = {}
        self.calls = []

    def set(self, relative, mode):
        self.modes[self.root / relative] = mode

    def reader(self, path):
        return self.modes[Path(path)]

    def writer(self, path, mode):
        self.calls.append((Path(path), mode))
        self.modes[Path(path)] = mode


WINDOWS_SID = "S-1-5-21-1-2-3-1001"
WINDOWS_OPEN_ACL = f"O:{WINDOWS_SID}D:(A;OICIID;FA;;;{WINDOWS_SID})(A;;FA;;;S-1-1-0)"
WINDOWS_PRIVATE_ACL = f"O:{WINDOWS_SID}D:(A;OICI;FA;;;{WINDOWS_SID})"


class FakeWindowsAcl:
    """In-memory Windows owner/DACL table, safe on every test platform."""

    def __init__(self, root):
        self.root = Path(root)
        self.status = {}
        self.snapshots = {}
        self.calls = []
        self.fail_tighten = set()
        self.fail_restore = set()

    def set(self, relative, owner_only, *, sddl=None):
        path = self.root / relative
        self.status[path] = owner_only
        if sddl is None:
            sddl = WINDOWS_PRIVATE_ACL if owner_only else WINDOWS_OPEN_ACL
        self.snapshots[path] = {
            "version": 1,
            "owner": WINDOWS_SID,
            "sddl": sddl,
        }

    def reader(self, path):
        path = Path(path)
        self.calls.append(("read", path))
        return self.status.get(path)

    def snapshot(self, path):
        path = Path(path)
        self.calls.append(("snapshot", path))
        value = self.snapshots.get(path)
        return dict(value) if value is not None else None

    def tighten(self, path):
        path = Path(path)
        self.calls.append(("tighten", path))
        if path in self.fail_tighten:
            return False
        self.status[path] = True
        self.snapshots[path] = {
            "version": 1,
            "owner": WINDOWS_SID,
            "sddl": WINDOWS_PRIVATE_ACL,
        }
        return True

    def restore(self, path, snapshot):
        path = Path(path)
        self.calls.append(("restore", path))
        if path in self.fail_restore:
            return False
        saved = dict(snapshot)
        self.snapshots[path] = saved
        self.status[path] = "S-1-1-0" not in str(saved.get("sddl") or "")
        return True


class FakeRuntime:
    def __init__(
        self,
        root,
        *,
        binary=True,
        model=True,
        fail_runtime=None,
        fail_model=None,
    ):
        self.root = Path(root)
        self.binary = self.root / "runtime" / "llama-server" if binary else None
        self.model = self.root / "models" / "tiny.gguf" if model else None
        self.fail_runtime = fail_runtime
        self.fail_model = fail_model
        self.calls = []

    def status(self):
        self.calls.append("status")
        return {
            "runtime_found": bool(self.binary),
            "model_found": bool(self.model),
            "model_key": "0.5b",
            "model": self.model.name if self.model else "tiny.gguf",
        }

    def _runtime_binary(self):
        self.calls.append("_runtime_binary")
        return self.binary

    def _verify_runtime(self, binary):
        self.calls.append("_verify_runtime")
        if self.fail_runtime:
            raise EmbeddedRuntimeError(self.fail_runtime)
        return {"verified": True, "files": 2}

    def _model_path(self, key):
        self.calls.append("_model_path")
        return self.model

    def _verify_model_file(self, path):
        self.calls.append("_verify_model_file")
        if self.fail_model:
            raise EmbeddedRuntimeError(self.fail_model)

    def _load_model_manifest(self):
        self.calls.append("_load_model_manifest")
        if not self.model:
            return {}
        return {self.model.name: {"sha256": "0" * 64, "size": 1}}

    def start(self):
        raise AssertionError("start must not be called by security actions")

    def provision(self, *args, **kwargs):
        raise AssertionError("provision must not be called by security actions")


class SecurityActionsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.clock = FakeClock()

    # -- helpers ---------------------------------------------------------
    def _add_device(self, store, label):
        meta = store.create_pairing_code(label)
        claimed = store.claim_pairing_code(meta["code"], label)
        return claimed["token"], claimed["device"]

    def _hub_bytes(self):
        return (self.root / ".offgrid" / "hub-access.json").read_bytes()

    def _snapshot_files(self, actions):
        if not actions.snapshots_dir.is_dir():
            return []
        return sorted(actions.snapshots_dir.glob("*.json"))

    def _symlink_or_skip(self, link, target, is_dir=False):
        try:
            os.symlink(str(target), str(link), target_is_directory=is_dir)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlinks are not available: {exc}")

    def _permission_fixture(self):
        for relative in (".offgrid/command-center", ".offgrid/studio-tls"):
            (self.root / relative).mkdir(parents=True, exist_ok=True)
        (self.root / ".offgrid/command-center/profile.json").write_text(
            '{"ok": true}\n', encoding="utf-8"
        )
        (self.root / ".offgrid/studio-tls/studio.key").write_text(
            "private key placeholder", encoding="utf-8"
        )
        modes = FakeModes(self.root)
        modes.set(".offgrid", 0o755)
        modes.set(".offgrid/command-center", 0o755)
        modes.set(".offgrid/studio-tls", 0o755)
        modes.set(".offgrid/command-center/profile.json", 0o644)
        modes.set(".offgrid/studio-tls/studio.key", 0o640)
        actions = SecurityActions(
            self.root,
            clock=self.clock,
            os_name="posix",
            mode_reader=modes.reader,
            mode_writer=modes.writer,
        )
        return actions, modes

    def _windows_permission_fixture(self):
        for relative in (".offgrid/command-center", ".offgrid/studio-tls"):
            (self.root / relative).mkdir(parents=True, exist_ok=True)
        (self.root / ".offgrid/command-center/profile.json").write_text(
            '{"ok": true}\n', encoding="utf-8"
        )
        (self.root / ".offgrid/studio-tls/studio.key").write_text(
            "private key placeholder", encoding="utf-8"
        )
        acl = FakeWindowsAcl(self.root)
        for relative in (
            ".offgrid",
            ".offgrid/command-center",
            ".offgrid/studio-tls",
            ".offgrid/command-center/profile.json",
            ".offgrid/studio-tls/studio.key",
        ):
            acl.set(relative, False)
        actions = SecurityActions(
            self.root,
            clock=self.clock,
            os_name="nt",
            windows_acl_reader=acl.reader,
            windows_acl_snapshotter=acl.snapshot,
            windows_acl_tightener=acl.tighten,
            windows_acl_restorer=acl.restore,
        )
        return actions, acl

    # -- preview ---------------------------------------------------------
    def test_preview_is_read_only_and_lists_guided_actions(self):
        for relative in (".offgrid/command-center", ".offgrid/studio-tls"):
            (self.root / relative).mkdir(parents=True, exist_ok=True)
        (self.root / ".offgrid/command-center/profile.json").write_text(
            '{"theme": "dark"}\n', encoding="utf-8"
        )
        (self.root / ".offgrid/studio-tls/studio.key").write_text(
            "private", encoding="utf-8"
        )
        hub_payload = {
            "version": 1,
            "codes": {},
            "devices": {
                "a" * 64: {
                    "id": "dev-one",
                    "label": "Kitchen tablet",
                    "created_at": self.clock.now - 100,
                    "last_seen_at": self.clock.now - 50,
                    "expires_at": self.clock.now + 3600,
                    "idle_seconds": 604800,
                }
            },
            "failures": {},
        }
        hub_path = self.root / ".offgrid/hub-access.json"
        hub_path.write_text(json.dumps(hub_payload), encoding="utf-8")
        modes = FakeModes(self.root)
        modes.set(".offgrid", 0o755)
        modes.set(".offgrid/command-center", 0o755)
        modes.set(".offgrid/studio-tls", 0o755)
        modes.set(".offgrid/command-center/profile.json", 0o644)
        modes.set(".offgrid/studio-tls/studio.key", 0o644)
        modes.set(".offgrid/hub-access.json", 0o644)
        before_modes = dict(modes.modes)
        before_hub = hub_path.read_bytes()
        actions = SecurityActions(
            self.root,
            clock=self.clock,
            os_name="posix",
            mode_reader=modes.reader,
            mode_writer=modes.writer,
            runtime_factory=lambda: (_ for _ in ()).throw(
                AssertionError("runtime must not be opened by preview")
            ),
        )
        with mock.patch(
            "offgrid.security_actions.HubAccessStore",
            side_effect=AssertionError("hub store must not be opened by preview"),
        ):
            preview = actions.preview()

        self.assertEqual(modes.calls, [])
        self.assertEqual(modes.modes, before_modes)
        self.assertEqual(hub_path.read_bytes(), before_hub)
        self.assertFalse(actions.audit_path.exists())
        self.assertFalse(actions.snapshots_dir.exists())
        self.assertEqual(preview["undos"], [])
        self.assertEqual(preview["audit"], [])

        by_id = {item["id"]: item for item in preview["actions"]}
        self.assertEqual(
            list(by_id),
            [
                "tighten_permissions",
                "revoke_paired_device",
                "redact_workspace_secrets",
                "rotate_hub_access_key",
                "rotate_studio_access_key",
                "verify_runtime",
                "firewall_guidance",
            ],
        )
        perms = by_id["tighten_permissions"]
        self.assertTrue(perms["available"])
        self.assertTrue(perms["apply_supported"])
        self.assertTrue(perms["changes"])
        self.assertTrue(all(change["path"] for change in perms["changes"]))
        self.assertTrue(all(change["to"] in ("0600", "0700") for change in perms["changes"]))
        hub = by_id["revoke_paired_device"]
        self.assertTrue(hub["available"])
        self.assertEqual([row["id"] for row in hub["targets"]], ["dev-one"])
        self.assertEqual(hub["targets"][0]["label"], "Kitchen tablet")
        self.assertEqual(hub["stale_ids"], [])
        self.assertNotIn("a" * 64, json.dumps(preview))
        rotate = by_id["rotate_hub_access_key"]
        self.assertTrue(rotate["apply_supported"])
        self.assertTrue(rotate["available"])
        self.assertEqual(rotate["device_count"], 1)
        self.assertEqual(rotate["pending_code_count"], 0)
        self.assertIn("1 paired device(s)", rotate["summary"])
        self.assertIn("local hub access", rotate["hint"])
        self.assertIn("does not change the Studio access key file", rotate["hint"])
        self.assertIn("termux_hub.sh --sign-out-all", rotate["hint"])
        studio_rotate = by_id["rotate_studio_access_key"]
        self.assertTrue(studio_rotate["apply_supported"])
        self.assertFalse(studio_rotate["available"])
        self.assertIn("No local Studio access key file", studio_rotate["reason"])
        self.assertEqual(studio_rotate["key_file"], ".offgrid/studio-key")
        self.assertTrue(studio_rotate["restart_required"])
        self.assertTrue(studio_rotate["sessions_invalidated"])
        self.assertTrue(studio_rotate["paired_devices_unchanged"])
        verify = by_id["verify_runtime"]
        self.assertTrue(verify["available"])
        self.assertTrue(verify["reads_only"])
        guidance = by_id["firewall_guidance"]
        self.assertFalse(guidance["apply_supported"])
        self.assertTrue(guidance["guidance_only"])
        self.assertGreaterEqual(len(guidance["steps"]), 4)
        self.assertTrue(all(isinstance(step, str) and step for step in guidance["steps"]))
        self.assertIn("do not", " ".join(guidance["steps"]).lower())

    # -- permissions -----------------------------------------------------
    def test_permissions_apply_undo_and_confirm(self):
        actions, modes = self._permission_fixture()
        before = dict(modes.modes)
        preview = actions.preview()
        perms = next(
            item for item in preview["actions"] if item["id"] == "tighten_permissions"
        )
        self.assertTrue(perms["available"])
        changed_paths = {row["path"] for row in perms["changes"]}
        self.assertIn(".offgrid/studio-tls/studio.key", changed_paths)
        self.assertIn(".offgrid/command-center/profile.json", changed_paths)

        with self.assertRaises(SecurityActionsError):
            actions.apply("tighten_permissions", confirm=False)
        with self.assertRaises(SecurityActionsError):
            actions.apply("tighten_permissions", confirm=1)
        self.assertEqual(modes.modes, before)
        self.assertFalse(actions.audit_path.exists())
        self.assertEqual(self._snapshot_files(actions), [])

        result = actions.apply("tighten_permissions", confirm=True)
        self.assertTrue(result["ok"])
        self.assertTrue(result["undoable"])
        undo_id = result["undo_id"]
        self.assertEqual(modes.modes[self.root / ".offgrid/command-center/profile.json"], 0o600)
        self.assertEqual(modes.modes[self.root / ".offgrid/studio-tls/studio.key"], 0o600)
        self.assertEqual(modes.modes[self.root / ".offgrid/command-center"], 0o700)
        self.assertEqual(modes.modes[self.root / ".offgrid/studio-tls"], 0o700)
        self.assertEqual(modes.modes[self.root / ".offgrid"], 0o700)
        self.assertTrue(actions.audit_path.exists())
        self.assertEqual(len(self._snapshot_files(actions)), 1)
        audit = actions.audit_log()
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0]["event"], "applied")
        self.assertEqual(audit[0]["action"], "tighten_permissions")
        self.assertTrue(audit[0]["ok"])
        self.assertEqual(audit[0]["undo_id"], undo_id)
        pending = actions.pending_undos()
        self.assertEqual([row["undo_id"] for row in pending], [undo_id])
        if os.name == "posix":
            info = actions.audit_path.stat()
            self.assertEqual(stat.S_IMODE(info.st_mode), 0o600)

        with self.assertRaises(SecurityActionsError):
            actions.undo(undo_id, confirm=False)
        self.assertEqual(modes.modes[self.root / ".offgrid/studio-tls/studio.key"], 0o600)

        undone = actions.undo(undo_id, confirm=True)
        self.assertTrue(undone["ok"])
        self.assertEqual(modes.modes, before)
        self.assertEqual(self._snapshot_files(actions), [])
        self.assertEqual(actions.pending_undos(), [])
        audit = actions.audit_log()
        self.assertEqual(len(audit), 2)
        self.assertEqual(audit[-1]["event"], "undone")
        self.assertEqual(audit[-1]["action"], "tighten_permissions")
        self.assertEqual(audit[-1]["undo_id"], undo_id)
        with self.assertRaises(SecurityActionsError):
            actions.undo(undo_id, confirm=True)

    @unittest.skipUnless(os.name == "posix", "real POSIX mode bits test")
    def test_posix_permissions_use_real_chmod_and_restore_previous_mode(self):
        state = self.root / ".offgrid/command-center"
        state.mkdir(parents=True)
        profile = state / "profile.json"
        profile.write_text('{"ok": true}\n', encoding="utf-8")
        os.chmod(self.root / ".offgrid", 0o755)
        os.chmod(state, 0o755)
        os.chmod(profile, 0o644)
        actions = SecurityActions(self.root, clock=self.clock)
        result = actions.apply("tighten_permissions", confirm=True)
        self.assertTrue(result["ok"])
        self.assertEqual(stat.S_IMODE(profile.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(state.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE((self.root / ".offgrid").stat().st_mode), 0o700)
        actions.undo(result["undo_id"], confirm=True)
        self.assertEqual(stat.S_IMODE(profile.stat().st_mode), 0o644)
        self.assertEqual(stat.S_IMODE(state.stat().st_mode), 0o755)
        self.assertEqual(stat.S_IMODE((self.root / ".offgrid").stat().st_mode), 0o755)

    def test_windows_permission_preview_is_read_only_and_lists_acl_changes(self):
        actions, acl = self._windows_permission_fixture()
        before_status = dict(acl.status)
        preview = actions.preview()
        perms = next(
            item for item in preview["actions"] if item["id"] == "tighten_permissions"
        )
        self.assertTrue(perms["apply_supported"])
        self.assertTrue(perms["available"])
        self.assertEqual(perms["blocked"], [])
        changed = {row["path"] for row in perms["changes"]}
        self.assertIn(".offgrid", changed)
        self.assertIn(".offgrid/command-center", changed)
        self.assertIn(".offgrid/command-center/profile.json", changed)
        self.assertIn(".offgrid/studio-tls/studio.key", changed)
        self.assertTrue(all(row["from"] == "shared access" for row in perms["changes"]))
        self.assertTrue(all(row["to"] == "owner only" for row in perms["changes"]))
        self.assertEqual(acl.status, before_status)
        self.assertEqual([call for call in acl.calls if call[0] != "read"], [])
        self.assertFalse(actions.snapshots_dir.exists())
        self.assertFalse(actions.audit_path.exists())

    def test_windows_permissions_apply_undo_with_fake_acl(self):
        actions, acl = self._windows_permission_fixture()
        before_status = dict(acl.status)
        before_snapshots = {path: dict(value) for path, value in acl.snapshots.items()}
        preview = actions.preview()
        perms = next(
            item for item in preview["actions"] if item["id"] == "tighten_permissions"
        )
        paths = [self.root / row["path"] for row in perms["changes"]]

        with self.assertRaises(SecurityActionsError):
            actions.apply("tighten_permissions", confirm=False)
        self.assertEqual(acl.status, before_status)
        self.assertEqual(self._snapshot_files(actions), [])
        self.assertFalse(actions.audit_path.exists())

        result = actions.apply("tighten_permissions", confirm=True)
        self.assertTrue(result["ok"])
        self.assertTrue(result["undoable"])
        self.assertTrue(result["changed"])
        self.assertEqual(
            {row["path"] for row in result["changed"]},
            {row["path"] for row in perms["changes"]},
        )
        self.assertTrue(all(row["to"] == "owner only" for row in result["changed"]))
        for path in paths:
            self.assertIs(acl.status[path], True)
        undo_id = result["undo_id"]
        snapshot_files = self._snapshot_files(actions)
        self.assertEqual(snapshot_files, [actions.snapshots_dir / f"{undo_id}.json"])
        snapshot_text = snapshot_files[0].read_text(encoding="utf-8")
        self.assertNotIn(WINDOWS_OPEN_ACL, snapshot_text)
        self.assertEqual(
            [row["action"] for row in actions.audit_log()], ["tighten_permissions"]
        )
        self.assertEqual(
            actions.audit_log()[0]["event"], "applied"
        )

        undone = actions.undo(undo_id, confirm=True)
        self.assertTrue(undone["ok"])
        self.assertEqual(undone["action"], "tighten_permissions")
        self.assertEqual(acl.status, before_status)
        self.assertEqual(acl.snapshots, before_snapshots)
        self.assertEqual(self._snapshot_files(actions), [])
        self.assertEqual(actions.pending_undos(), [])
        self.assertEqual(
            [row["event"] for row in actions.audit_log()], ["applied", "undone"]
        )

    def test_windows_permissions_partial_failure_restores_and_cleans_snapshot(self):
        actions, acl = self._windows_permission_fixture()
        before_status = dict(acl.status)
        before_snapshots = {path: dict(value) for path, value in acl.snapshots.items()}
        preview = actions.preview()
        perms = next(
            item for item in preview["actions"] if item["id"] == "tighten_permissions"
        )
        plan_paths = [self.root / row["path"] for row in perms["changes"]]
        self.assertGreaterEqual(len(plan_paths), 2)
        first, failing = plan_paths[0], plan_paths[1]
        acl.fail_tighten.add(failing)

        with self.assertRaises(SecurityActionsError) as caught:
            actions.apply("tighten_permissions", confirm=True)
        self.assertIn("Windows permission tightening failed", str(caught.exception))
        self.assertEqual(acl.status, before_status)
        self.assertEqual(acl.snapshots, before_snapshots)
        restore_calls = [path for name, path in acl.calls if name == "restore"]
        self.assertIn(first, restore_calls)
        self.assertEqual(self._snapshot_files(actions), [])
        self.assertFalse(actions.audit_path.exists())

    def test_windows_permissions_keep_snapshot_when_rollback_fails(self):
        actions, acl = self._windows_permission_fixture()
        preview = actions.preview()
        perms = next(
            item for item in preview["actions"] if item["id"] == "tighten_permissions"
        )
        plan_paths = [self.root / row["path"] for row in perms["changes"]]
        self.assertGreaterEqual(len(plan_paths), 2)
        acl.fail_tighten.add(plan_paths[1])
        acl.fail_restore.add(plan_paths[0])
        with self.assertRaises(SecurityActionsError) as caught:
            actions.apply("tighten_permissions", confirm=True)
        self.assertIn("could not restore every changed path", str(caught.exception))
        self.assertIn("undo snapshot", str(caught.exception))
        self.assertEqual(len(self._snapshot_files(actions)), 1)

    def test_windows_permissions_block_unreadable_acl_and_noop_when_tight(self):
        actions, acl = self._windows_permission_fixture()
        profile = self.root / ".offgrid/command-center/profile.json"
        acl.status[profile] = None
        preview = actions.preview()
        perms = next(
            item for item in preview["actions"] if item["id"] == "tighten_permissions"
        )
        self.assertFalse(perms["available"])
        self.assertIn(".offgrid/command-center/profile.json", perms["blocked"])
        self.assertIn("access control list cannot be read", perms["reason"])
        with self.assertRaises(SecurityActionsError) as caught:
            actions.apply("tighten_permissions", confirm=True)
        self.assertIn("cannot be read", str(caught.exception))
        self.assertEqual(self._snapshot_files(actions), [])
        self.assertFalse(actions.audit_path.exists())

        actions2, acl2 = self._windows_permission_fixture()
        for path in list(acl2.status):
            acl2.set(path.relative_to(self.root).as_posix(), True)
        preview2 = actions2.preview()
        perms2 = next(
            item for item in preview2["actions"] if item["id"] == "tighten_permissions"
        )
        self.assertFalse(perms2["available"])
        self.assertEqual(perms2["changes"], [])
        self.assertIn("already owner-only", perms2["reason"])
        with self.assertRaises(SecurityActionsError) as caught:
            actions2.apply("tighten_permissions", confirm=True)
        self.assertIn("no permission changes are needed", str(caught.exception))
        self.assertEqual(
            [call for call in acl2.calls if call[0] not in ("read",)], []
        )

    def test_windows_permissions_reject_tampered_acl_snapshot(self):
        actions, _acl = self._windows_permission_fixture()
        result = actions.apply("tighten_permissions", confirm=True)
        undo_id = result["undo_id"]
        snapshot_path = actions.snapshots_dir / f"{undo_id}.json"
        data = json.loads(snapshot_path.read_text(encoding="utf-8"))
        entries = [entry for entry in data["entries"] if entry["content_b64"]]
        self.assertTrue(entries)
        entries[0]["content_b64"] = "not-an-acl-blob"
        body = {key: value for key, value in data.items() if key != "digest"}
        data["digest"] = hashlib.sha256(
            json.dumps(
                body, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode("utf-8")
        ).hexdigest()
        snapshot_path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(SecurityActionsError) as caught:
            actions.undo(undo_id, confirm=True)
        self.assertIn("damaged access control list data", str(caught.exception))
        self.assertTrue(snapshot_path.exists())

    @unittest.skipUnless(os.name == "nt", "real Windows ACLs only")
    def test_windows_permissions_real_acl_apply_and_undo(self):
        state = self.root / ".offgrid"
        command = state / "command-center"
        command.mkdir(parents=True)
        profile = command / "profile.json"
        profile.write_text('{"ok": true}\n', encoding="utf-8")
        system_root = (
            os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows"
        )
        icacls = Path(system_root) / "System32" / "icacls.exe"
        for path, spec in (
            (state, "*S-1-1-0:(OI)(CI)F"),
            (command, "*S-1-1-0:(OI)(CI)F"),
            (profile, "*S-1-1-0:F"),
        ):
            subprocess.run(
                [str(icacls), str(path), "/grant", spec],
                check=True,
                capture_output=True,
                timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        self.assertIs(windows_acl_owner_only(state), False)
        self.assertIs(windows_acl_owner_only(profile), False)
        before_state = windows_acl_snapshot(state)
        before_profile = windows_acl_snapshot(profile)
        self.assertIsNotNone(before_state)
        self.assertIsNotNone(before_profile)

        actions = SecurityActions(self.root, clock=self.clock)
        preview = actions.preview()
        perms = next(
            item for item in preview["actions"] if item["id"] == "tighten_permissions"
        )
        self.assertTrue(perms["apply_supported"])
        self.assertTrue(perms["available"])
        changed = {row["path"] for row in perms["changes"]}
        self.assertIn(".offgrid", changed)
        self.assertIn(".offgrid/command-center/profile.json", changed)

        result = actions.apply("tighten_permissions", confirm=True)
        self.assertTrue(result["ok"])
        self.assertIs(windows_acl_owner_only(state), True)
        self.assertIs(windows_acl_owner_only(command), True)
        self.assertIs(windows_acl_owner_only(profile), True)

        undone = actions.undo(result["undo_id"], confirm=True)
        self.assertTrue(undone["ok"])
        self.assertIs(windows_acl_owner_only(state), False)
        self.assertIs(windows_acl_owner_only(profile), False)
        self.assertEqual(windows_acl_snapshot(state), before_state)
        self.assertEqual(windows_acl_snapshot(profile), before_profile)

    # -- hub revoke / undo -----------------------------------------------
    def test_revoke_one_device_and_undo_restores_hub_state(self):
        store = HubAccessStore(self.root, clock=self.clock)
        token, device = self._add_device(store, "Kitchen tablet")
        actions = SecurityActions(
            self.root,
            clock=self.clock,
            hub_store_factory=lambda root: HubAccessStore(root, clock=self.clock),
        )
        before_bytes = self._hub_bytes()
        preview = actions.preview()
        hub = next(
            item for item in preview["actions"] if item["id"] == "revoke_paired_device"
        )
        self.assertTrue(hub["available"])
        self.assertEqual([row["id"] for row in hub["targets"]], [device["id"]])
        self.assertEqual(self._hub_bytes(), before_bytes)

        with self.assertRaises(SecurityActionsError):
            actions.apply("revoke_paired_device", confirm=True)
        with self.assertRaises(SecurityActionsError):
            actions.apply(
                "revoke_paired_device",
                confirm=True,
                options={"device_id": device["id"], "all": True},
            )
        with self.assertRaises(SecurityActionsError):
            actions.apply(
                "revoke_paired_device",
                confirm=True,
                options={"device_id": "missing-device"},
            )
        self.assertEqual(self._hub_bytes(), before_bytes)
        self.assertEqual(self._snapshot_files(actions), [])
        self.assertFalse(actions.audit_path.exists())
        if os.name == "posix":
            (self.root / ".offgrid/hub-access.json").chmod(0o644)

        result = actions.apply(
            "revoke_paired_device",
            confirm=True,
            options={"device_id": device["id"]},
        )
        self.assertTrue(result["ok"])
        self.assertTrue(result["undoable"])
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["devices"][0]["id"], device["id"])
        undo_id = result["undo_id"]
        self.assertNotIn(token, json.dumps(result))
        self.assertNotIn(token, json.dumps(preview))
        self.assertEqual(self._snapshot_files(actions), [actions.snapshots_dir / f"{undo_id}.json"])
        if os.name == "posix":
            snapshot = self._snapshot_files(actions)[0]
            self.assertEqual(stat.S_IMODE(snapshot.stat().st_mode), 0o600)

        after_store = HubAccessStore(self.root, clock=self.clock)
        self.assertEqual(after_store.list_devices(), [])
        self.assertIsNone(after_store.validate_device_token(token, touch=False))
        pending = actions.pending_undos()
        self.assertEqual([row["undo_id"] for row in pending], [undo_id])

        undone = actions.undo(undo_id, confirm=True)
        if os.name == "posix":
            hub_path = self.root / ".offgrid/hub-access.json"
            self.assertEqual(stat.S_IMODE(hub_path.stat().st_mode), 0o644)
        self.assertTrue(undone["ok"])
        self.assertEqual(undone["restored"], [".offgrid/hub-access.json"])
        restored_store = HubAccessStore(self.root, clock=self.clock)
        restored = restored_store.list_devices()
        self.assertEqual([row["id"] for row in restored], [device["id"]])
        self.assertIsNotNone(restored_store.validate_device_token(token, touch=False))
        self.assertEqual(self._snapshot_files(actions), [])
        self.assertEqual(actions.pending_undos(), [])
        audit = actions.audit_log()
        self.assertEqual([row["event"] for row in audit], ["applied", "undone"])
        self.assertNotIn(token, actions.audit_path.read_text(encoding="utf-8"))

    def test_revoke_stale_and_all_devices(self):
        store = HubAccessStore(self.root, clock=self.clock)
        old_token, old_device = self._add_device(store, "Old phone")
        self.clock.advance(4 * 24 * 3600)
        new_token, new_device = self._add_device(store, "New tablet")
        actions = SecurityActions(
            self.root,
            clock=self.clock,
            hub_store_factory=lambda root: HubAccessStore(root, clock=self.clock),
        )
        preview = actions.preview()
        hub = next(
            item for item in preview["actions"] if item["id"] == "revoke_paired_device"
        )
        self.assertEqual(hub["stale_ids"], [old_device["id"]])
        stale_row = next(row for row in hub["targets"] if row["id"] == old_device["id"])
        fresh_row = next(row for row in hub["targets"] if row["id"] == new_device["id"])
        self.assertTrue(stale_row["stale"])
        self.assertFalse(fresh_row["stale"])

        result = actions.apply(
            "revoke_paired_device", confirm=True, options={"stale": True}
        )
        self.assertEqual(result["count"], 1)
        self.assertEqual([row["id"] for row in result["devices"]], [old_device["id"]])
        after = HubAccessStore(self.root, clock=self.clock)
        self.assertEqual([row["id"] for row in after.list_devices()], [new_device["id"]])
        self.assertIsNone(after.validate_device_token(old_token, touch=False))
        self.assertIsNotNone(after.validate_device_token(new_token, touch=False))
        actions.undo(result["undo_id"], confirm=True)
        restored = HubAccessStore(self.root, clock=self.clock)
        self.assertEqual(
            sorted(row["id"] for row in restored.list_devices()),
            sorted([old_device["id"], new_device["id"]]),
        )

        all_result = actions.apply(
            "revoke_paired_device", confirm=True, options={"all": True}
        )
        self.assertEqual(all_result["count"], 2)
        remaining = HubAccessStore(self.root, clock=self.clock)
        self.assertEqual(remaining.list_devices(), [])
        actions.undo(all_result["undo_id"], confirm=True)
        restored = HubAccessStore(self.root, clock=self.clock)
        self.assertEqual(len(restored.list_devices()), 2)

    def test_revoke_stale_with_no_stale_devices_leaves_state_and_cleans_snapshot(self):
        store = HubAccessStore(self.root, clock=self.clock)
        self._add_device(store, "Fresh tablet")
        actions = SecurityActions(
            self.root,
            clock=self.clock,
            hub_store_factory=lambda root: HubAccessStore(root, clock=self.clock),
        )
        before = self._hub_bytes()
        with self.assertRaises(SecurityActionsError):
            actions.apply("revoke_paired_device", confirm=True, options={"stale": True})
        self.assertEqual(self._hub_bytes(), before)
        self.assertEqual(self._snapshot_files(actions), [])
        self.assertFalse(actions.audit_path.exists())

    def test_rotate_hub_access_key_preview_apply_undo_and_noop(self):
        store = HubAccessStore(self.root, clock=self.clock)
        token, _device = self._add_device(store, "Kitchen tablet")
        code_meta = store.create_pairing_code("New phone")
        pending_code = code_meta["code"]
        actions = SecurityActions(
            self.root,
            clock=self.clock,
            hub_store_factory=lambda root: HubAccessStore(root, clock=self.clock),
        )
        before_bytes = self._hub_bytes()
        with mock.patch(
            "offgrid.security_actions.HubAccessStore",
            side_effect=AssertionError("preview must not open the hub store"),
        ):
            preview = actions.preview()
        rotate = next(
            item
            for item in preview["actions"]
            if item["id"] == "rotate_hub_access_key"
        )
        self.assertTrue(rotate["apply_supported"])
        self.assertTrue(rotate["available"])
        self.assertEqual(rotate["device_count"], 1)
        self.assertEqual(rotate["pending_code_count"], 1)
        self.assertIn("1 paired device(s) and 1 pending pairing code(s)", rotate["summary"])
        self.assertIn("local hub access store", rotate["hint"])
        self.assertIn("does not change the Studio access key file", rotate["hint"])
        self.assertIn("termux_hub.sh --sign-out-all", rotate["hint"])
        self.assertEqual(self._hub_bytes(), before_bytes)
        self.assertNotIn(token, json.dumps(preview))
        self.assertNotIn(pending_code, json.dumps(preview))

        with self.assertRaises(SecurityActionsError):
            actions.apply("rotate_hub_access_key", confirm=False)
        with self.assertRaises(SecurityActionsError):
            actions.apply("rotate_hub_access_key", confirm=1)
        self.assertEqual(self._hub_bytes(), before_bytes)
        self.assertEqual(self._snapshot_files(actions), [])
        self.assertFalse(actions.audit_path.exists())

        result = actions.apply("rotate_hub_access_key", confirm=True)
        self.assertTrue(result["ok"])
        self.assertTrue(result["undoable"])
        self.assertTrue(result["changed"])
        self.assertEqual(result["devices_revoked"], 1)
        self.assertEqual(result["codes_cleared"], 1)
        self.assertEqual(result["count"], 1)
        self.assertNotIn(token, json.dumps(result))
        self.assertNotIn(pending_code, json.dumps(result))
        after = HubAccessStore(self.root, clock=self.clock)
        self.assertEqual(after.list_devices(), [])
        self.assertIsNone(after.validate_device_token(token, touch=False))
        with self.assertRaises(HubAccessError):
            after.claim_pairing_code(pending_code, "New phone")
        undo_id = result["undo_id"]
        self.assertEqual(
            self._snapshot_files(actions),
            [actions.snapshots_dir / f"{undo_id}.json"],
        )
        pending = actions.pending_undos()
        self.assertEqual([row["action"] for row in pending], ["rotate_hub_access_key"])
        audit = actions.audit_log()
        self.assertEqual([row["event"] for row in audit], ["applied"])
        self.assertEqual(audit[0]["action"], "rotate_hub_access_key")
        audit_text = actions.audit_path.read_text(encoding="utf-8")
        self.assertNotIn(token, audit_text)
        self.assertNotIn(pending_code, audit_text)

        second = actions.apply("rotate_hub_access_key", confirm=True)
        self.assertTrue(second["ok"])
        self.assertFalse(second["changed"])
        self.assertFalse(second["undoable"])
        self.assertEqual(second["devices_revoked"], 0)
        self.assertEqual(second["codes_cleared"], 0)
        self.assertEqual(len(self._snapshot_files(actions)), 1)
        self.assertEqual(len(actions.audit_log()), 1)

        undone = actions.undo(undo_id, confirm=True)
        self.assertTrue(undone["ok"])
        self.assertEqual(undone["action"], "rotate_hub_access_key")
        self.assertEqual(undone["restored"], [".offgrid/hub-access.json"])
        restored = HubAccessStore(self.root, clock=self.clock)
        self.assertIsNotNone(restored.validate_device_token(token, touch=False))
        claimed = restored.claim_pairing_code(pending_code, "New phone")
        self.assertTrue(claimed["token"])
        self.assertEqual(self._snapshot_files(actions), [])
        self.assertEqual(
            [row["event"] for row in actions.audit_log()], ["applied", "undone"]
        )

    def test_rotate_hub_access_key_clears_pending_codes_without_devices(self):
        store = HubAccessStore(self.root, clock=self.clock)
        code_meta = store.create_pairing_code("New phone")
        pending_code = code_meta["code"]
        actions = SecurityActions(
            self.root,
            clock=self.clock,
            hub_store_factory=lambda root: HubAccessStore(root, clock=self.clock),
        )
        preview = actions.preview()
        rotate = next(
            item
            for item in preview["actions"]
            if item["id"] == "rotate_hub_access_key"
        )
        self.assertTrue(rotate["available"])
        self.assertEqual(rotate["device_count"], 0)
        self.assertEqual(rotate["pending_code_count"], 1)
        self.assertNotIn(pending_code, json.dumps(preview))

        result = actions.apply("rotate_hub_access_key", confirm=True)
        self.assertTrue(result["ok"])
        self.assertTrue(result["undoable"])
        self.assertTrue(result["changed"])
        self.assertEqual(result["devices_revoked"], 0)
        self.assertEqual(result["codes_cleared"], 1)
        self.assertEqual(result["count"], 0)
        after = HubAccessStore(self.root, clock=self.clock)
        with self.assertRaises(HubAccessError):
            after.claim_pairing_code(pending_code, "New phone")
        actions.undo(result["undo_id"], confirm=True)
        restored = HubAccessStore(self.root, clock=self.clock)
        claimed = restored.claim_pairing_code(pending_code, "New phone")
        self.assertTrue(claimed["token"])

    def test_rotate_hub_access_key_works_with_legacy_store_factory(self):
        store = HubAccessStore(self.root, clock=self.clock)
        self._add_device(store, "Kitchen tablet")
        store.create_pairing_code("New phone")
        calls = []

        class LegacyStore:
            def revoke_all_devices(self):
                calls.append("revoke_all_devices")
                return 1

            def clear_pairing_codes(self):
                calls.append("clear_pairing_codes")
                return 1

        actions = SecurityActions(
            self.root,
            clock=self.clock,
            hub_store_factory=lambda root: LegacyStore(),
        )
        result = actions.apply("rotate_hub_access_key", confirm=True)
        self.assertTrue(result["ok"])
        self.assertEqual(result["devices_revoked"], 1)
        self.assertEqual(result["codes_cleared"], 1)
        self.assertEqual(calls, ["revoke_all_devices", "clear_pairing_codes"])
        self.assertEqual(len(actions.pending_undos()), 1)

    def test_rotation_keeps_snapshot_when_store_fails_after_change(self):
        store = HubAccessStore(self.root, clock=self.clock)
        self._add_device(store, "Kitchen tablet")
        store.create_pairing_code("New phone")
        before_bytes = self._hub_bytes()

        class BrokenStore:
            def revoke_all_devices(self):
                return 1

            def clear_pairing_codes(self):
                raise HubAccessError("store failed", 500)

        actions = SecurityActions(
            self.root,
            clock=self.clock,
            hub_store_factory=lambda root: BrokenStore(),
        )
        with self.assertRaises(SecurityActionsError) as caught:
            actions.apply("rotate_hub_access_key", confirm=True)
        self.assertIn("undo snapshot", str(caught.exception))
        self.assertEqual(self._hub_bytes(), before_bytes)
        snapshots = self._snapshot_files(actions)
        self.assertEqual(len(snapshots), 1)
        undo_id = actions.pending_undos()[0]["undo_id"]
        undone = actions.undo(undo_id, confirm=True)
        self.assertTrue(undone["ok"])
        self.assertEqual(self._snapshot_files(actions), [])

    # -- local Studio access key file ------------------------------------
    def _studio_key_fixture(self, key="old-studio-key-value-123", mode=0o600):
        state = self.root / ".offgrid"
        state.mkdir(parents=True, exist_ok=True)
        path = state / "studio-key"
        path.write_text(key + "\n", encoding="utf-8")
        if os.name == "posix":
            os.chmod(path, mode)
        return path

    def test_rotate_studio_access_key_preview_apply_undo_and_no_secret_leak(self):
        old_key = "old-studio-key-value-123"
        new_key = "new-studio-key-value-456"
        key_path = self._studio_key_fixture(old_key)
        store = HubAccessStore(self.root, clock=self.clock)
        token, _device = self._add_device(store, "Kitchen tablet")
        actions = SecurityActions(
            self.root,
            clock=self.clock,
            hub_store_factory=lambda root: HubAccessStore(root, clock=self.clock),
        )
        before = key_path.read_bytes()
        with mock.patch(
            "offgrid.studio.generate_access_key", return_value=new_key
        ):
            preview = actions.preview()
            self.assertEqual(key_path.read_bytes(), before)
            self.assertFalse(actions.audit_path.exists())
            self.assertFalse(actions.snapshots_dir.exists())
            studio = next(
                item
                for item in preview["actions"]
                if item["id"] == "rotate_studio_access_key"
            )
            self.assertTrue(studio["apply_supported"])
            self.assertTrue(studio["available"])
            self.assertEqual(studio["key_file"], ".offgrid/studio-key")
            self.assertEqual(studio["scope"], "local Studio access key file")
            self.assertTrue(studio["restart_required"])
            self.assertTrue(studio["sessions_invalidated"])
            self.assertTrue(studio["paired_devices_unchanged"])
            self.assertIn("new random key", studio["summary"])
            self.assertIn("paired hub devices are not changed", studio["hint"])
            self.assertIn("undo snapshot", studio["hint"])
            self.assertIn("--access-key-file .offgrid/studio-key", studio["hint"])
            self.assertNotIn(old_key, json.dumps(preview))
            self.assertNotIn(new_key, json.dumps(preview))

            with self.assertRaises(SecurityActionsError):
                actions.apply("rotate_studio_access_key", confirm=False)
            with self.assertRaises(SecurityActionsError):
                actions.apply("rotate_studio_access_key", confirm=1)
            self.assertEqual(key_path.read_bytes(), before)
            self.assertEqual(self._snapshot_files(actions), [])
            self.assertFalse(actions.audit_path.exists())

            result = actions.apply("rotate_studio_access_key", confirm=True)
        self.assertTrue(result["ok"])
        self.assertTrue(result["undoable"])
        self.assertTrue(result["changed"])
        self.assertEqual(result["action"], "rotate_studio_access_key")
        self.assertEqual(result["key_file"], ".offgrid/studio-key")
        self.assertTrue(result["restart_required"])
        self.assertTrue(result["sessions_invalidated"])
        self.assertTrue(result["paired_devices_unchanged"])
        self.assertTrue(result["old_key_saved_for_undo"])
        self.assertNotEqual(key_path.read_bytes(), before)
        self.assertEqual(key_path.read_text(encoding="utf-8").strip(), new_key)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(key_path.stat().st_mode), 0o600)
        self.assertNotIn(old_key, json.dumps(result))
        self.assertNotIn(new_key, json.dumps(result))

        # Paired devices stay valid: rotating the Studio key does not revoke them.
        after_store = HubAccessStore(self.root, clock=self.clock)
        self.assertIsNotNone(after_store.validate_device_token(token, touch=False))

        undo_id = result["undo_id"]
        snapshot_files = self._snapshot_files(actions)
        self.assertEqual(
            snapshot_files,
            [actions.snapshots_dir / f"{undo_id}.json"],
        )
        snapshot_text = snapshot_files[0].read_text(encoding="utf-8")
        self.assertNotIn(old_key, snapshot_text)
        self.assertNotIn(new_key, snapshot_text)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(snapshot_files[0].stat().st_mode), 0o600)
        pending = actions.pending_undos()
        self.assertEqual(
            [row["action"] for row in pending], ["rotate_studio_access_key"]
        )
        audit = actions.audit_log()
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0]["action"], "rotate_studio_access_key")
        self.assertTrue(audit[0]["ok"])
        audit_text = actions.audit_path.read_text(encoding="utf-8")
        self.assertNotIn(old_key, audit_text)
        self.assertNotIn(new_key, audit_text)
        self.assertNotIn(old_key, json.dumps(audit))
        self.assertNotIn(new_key, json.dumps(audit))

        with self.assertRaises(SecurityActionsError):
            actions.undo(undo_id, confirm=False)
        self.assertEqual(key_path.read_text(encoding="utf-8").strip(), new_key)
        undone = actions.undo(undo_id, confirm=True)
        self.assertTrue(undone["ok"])
        self.assertEqual(undone["action"], "rotate_studio_access_key")
        self.assertEqual(undone["restored"], [".offgrid/studio-key"])
        self.assertEqual(key_path.read_bytes(), before)
        self.assertEqual(self._snapshot_files(actions), [])
        self.assertEqual(actions.pending_undos(), [])
        self.assertEqual(
            [row["event"] for row in actions.audit_log()], ["applied", "undone"]
        )
        self.assertNotIn(old_key, json.dumps(actions.audit_log()))

    @unittest.skipUnless(os.name == "posix", "real POSIX mode bits test")
    def test_rotate_studio_key_tightens_loose_mode_and_undo_restores_it(self):
        key_path = self._studio_key_fixture("old-key", mode=0o644)
        actions = SecurityActions(self.root, clock=self.clock)
        with mock.patch(
            "offgrid.studio.generate_access_key", return_value="new-key"
        ):
            result = actions.apply("rotate_studio_access_key", confirm=True)
        self.assertEqual(stat.S_IMODE(key_path.stat().st_mode), 0o600)
        actions.undo(result["undo_id"], confirm=True)
        self.assertEqual(stat.S_IMODE(key_path.stat().st_mode), 0o644)
        self.assertEqual(key_path.read_text(encoding="utf-8"), "old-key\n")

    def test_rotate_studio_key_missing_empty_and_unsafe_paths(self):
        actions = SecurityActions(self.root, clock=self.clock)
        preview = actions.preview()
        studio = next(
            item
            for item in preview["actions"]
            if item["id"] == "rotate_studio_access_key"
        )
        self.assertFalse(studio["available"])
        self.assertIn("No local Studio access key file", studio["reason"])
        with self.assertRaises(SecurityActionsError) as caught:
            actions.apply("rotate_studio_access_key", confirm=True)
        self.assertIn("no local studio access key file", str(caught.exception).lower())
        self.assertFalse(actions.state_dir.exists())

        state = self.root / ".offgrid"
        state.mkdir(parents=True)
        key_path = state / "studio-key"
        key_path.write_text("  \n\n", encoding="utf-8")
        preview = actions.preview()
        studio = next(
            item
            for item in preview["actions"]
            if item["id"] == "rotate_studio_access_key"
        )
        self.assertFalse(studio["available"])
        self.assertIn("empty", studio["reason"])
        with self.assertRaises(SecurityActionsError):
            actions.apply("rotate_studio_access_key", confirm=True)
        self.assertEqual(key_path.read_text(encoding="utf-8"), "  \n\n")
        self.assertFalse(actions.state_dir.exists())

        real_is_symlink = Path.is_symlink
        key_path.write_text("old-key\n", encoding="utf-8")

        def studio_link(path):
            return Path(path) == key_path or real_is_symlink(Path(path))

        with mock.patch(
            "offgrid.security_actions._is_symlink", side_effect=studio_link
        ):
            preview = actions.preview()
            studio = next(
                item
                for item in preview["actions"]
                if item["id"] == "rotate_studio_access_key"
            )
            self.assertFalse(studio["available"])
            self.assertIn("symbolic link", studio["reason"])
            with self.assertRaises(SecurityActionsError):
                actions.apply("rotate_studio_access_key", confirm=True)
        self.assertEqual(key_path.read_text(encoding="utf-8"), "old-key\n")
        self.assertEqual(self._snapshot_files(actions), [])
        self.assertFalse(actions.audit_path.exists())

    def test_rotate_studio_key_failure_before_change_cleans_snapshot(self):
        key_path = self._studio_key_fixture("old-key")
        actions = SecurityActions(self.root, clock=self.clock)

        def fail_clean(path):
            raise RuntimeError(f"simulated refusal token={SECRET}")

        with mock.patch(
            "offgrid.studio.rotate_access_key_file", side_effect=fail_clean
        ):
            with self.assertRaises(SecurityActionsError) as caught:
                actions.apply("rotate_studio_access_key", confirm=True)
        self.assertIn("previous key was kept", str(caught.exception))
        self.assertNotIn(SECRET, str(caught.exception))
        self.assertEqual(key_path.read_text(encoding="utf-8"), "old-key\n")
        self.assertEqual(self._snapshot_files(actions), [])
        self.assertFalse(actions.audit_path.exists())

    def test_rotate_studio_key_failure_after_change_keeps_snapshot_for_undo(self):
        key_path = self._studio_key_fixture("old-key")
        actions = SecurityActions(self.root, clock=self.clock)

        def fail_after_change(path):
            Path(path).write_text("changed-key\n", encoding="utf-8")
            raise RuntimeError("simulated failure after change")

        with mock.patch(
            "offgrid.studio.rotate_access_key_file",
            side_effect=fail_after_change,
        ):
            with self.assertRaises(SecurityActionsError) as caught:
                actions.apply("rotate_studio_access_key", confirm=True)
        self.assertIn("undo snapshot", str(caught.exception))
        self.assertEqual(len(self._snapshot_files(actions)), 1)
        pending = actions.pending_undos()
        self.assertEqual(
            [row["action"] for row in pending], ["rotate_studio_access_key"]
        )
        undone = actions.undo(pending[0]["undo_id"], confirm=True)
        self.assertTrue(undone["ok"])
        self.assertEqual(key_path.read_text(encoding="utf-8"), "old-key\n")
        self.assertEqual(self._snapshot_files(actions), [])

    def test_studio_key_snapshot_with_other_path_is_refused(self):
        key_path = self._studio_key_fixture("old-key")
        actions = SecurityActions(self.root, clock=self.clock)
        with mock.patch(
            "offgrid.studio.generate_access_key", return_value="new-key"
        ):
            result = actions.apply("rotate_studio_access_key", confirm=True)
        undo_id = result["undo_id"]
        snapshot_path = actions.snapshots_dir / f"{undo_id}.json"
        data = json.loads(snapshot_path.read_text(encoding="utf-8"))
        key_entry = next(
            entry
            for entry in data["entries"]
            if entry["path"] == ".offgrid/studio-key"
        )
        key_entry["path"] = ".offgrid/hub-access.json"
        body = {key: value for key, value in data.items() if key != "digest"}
        data["digest"] = hashlib.sha256(
            json.dumps(
                body, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode("utf-8")
        ).hexdigest()
        snapshot_path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(SecurityActionsError) as caught:
            actions.undo(undo_id, confirm=True)
        self.assertIn("outside the allowed private paths", str(caught.exception))
        self.assertEqual(key_path.read_text(encoding="utf-8"), "new-key\n")
        self.assertTrue(snapshot_path.exists())

    # -- tamper / path escape --------------------------------------------
    def test_tampered_snapshot_and_path_escape_are_refused(self):
        actions, modes = self._permission_fixture()
        result = actions.apply("tighten_permissions", confirm=True)
        undo_id = result["undo_id"]
        snapshot_path = actions.snapshots_dir / f"{undo_id}.json"
        original = snapshot_path.read_text(encoding="utf-8")
        tightened_modes = dict(modes.modes)

        data = json.loads(original)
        data["summary"] = "changed by hand"
        snapshot_path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(SecurityActionsError) as caught:
            actions.undo(undo_id, confirm=True)
        self.assertIn("integrity", str(caught.exception))
        self.assertEqual(modes.modes, tightened_modes)
        self.assertTrue(snapshot_path.exists())

        data = json.loads(original)
        data["entries"][0]["path"] = "../outside-workspace"
        body = {key: value for key, value in data.items() if key != "digest"}
        data["digest"] = hashlib.sha256(
            json.dumps(
                body, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode("utf-8")
        ).hexdigest()
        snapshot_path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(SecurityActionsError) as caught:
            actions.undo(undo_id, confirm=True)
        self.assertIn("outside the allowed private paths", str(caught.exception))
        self.assertEqual(modes.modes, tightened_modes)

        with self.assertRaises(SecurityActionsError):
            actions.undo("../outside-workspace", confirm=True)

    def test_hub_snapshot_with_tampered_content_is_refused(self):
        store = HubAccessStore(self.root, clock=self.clock)
        token, device = self._add_device(store, "Kitchen tablet")
        actions = SecurityActions(
            self.root,
            clock=self.clock,
            hub_store_factory=lambda root: HubAccessStore(root, clock=self.clock),
        )
        result = actions.apply(
            "revoke_paired_device", confirm=True, options={"device_id": device["id"]}
        )
        undo_id = result["undo_id"]
        snapshot_path = actions.snapshots_dir / f"{undo_id}.json"
        data = json.loads(snapshot_path.read_text(encoding="utf-8"))
        file_entry = next(
            entry for entry in data["entries"] if entry["path"] == ".offgrid/hub-access.json"
        )
        file_entry["content_b64"] = "not-valid-base64!!!"
        body = {key: value for key, value in data.items() if key != "digest"}
        data["digest"] = hashlib.sha256(
            json.dumps(
                body, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode("utf-8")
        ).hexdigest()
        snapshot_path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(SecurityActionsError) as caught:
            actions.undo(undo_id, confirm=True)
        self.assertIn("damaged", str(caught.exception))
        current = HubAccessStore(self.root, clock=self.clock)
        self.assertEqual(current.list_devices(), [])
        self.assertNotIn(token, json.dumps(actions.pending_undos()))

    # -- symlinks --------------------------------------------------------
    def test_mocked_symlinks_are_refused_on_any_platform(self):
        real_is_symlink = Path.is_symlink
        state_path = self.root / ".offgrid/command-center"
        (self.root / ".offgrid").mkdir()
        actions = SecurityActions(
            self.root,
            clock=self.clock,
            runtime=FakeRuntime(self.root),
        )

        def state_link(path):
            return Path(path) == state_path or real_is_symlink(Path(path))

        with mock.patch("offgrid.security_actions._is_symlink", side_effect=state_link):
            with self.assertRaises(SecurityActionsError):
                actions.preview()
            with self.assertRaises(SecurityActionsError):
                actions.apply("verify_runtime", confirm=True)
        self.assertFalse(state_path.exists())

        hub_path = self.root / ".offgrid/hub-access.json"
        hub_path.write_text(
            json.dumps({"version": 1, "codes": {}, "devices": {}, "failures": {}}),
            encoding="utf-8",
        )

        def hub_link(path):
            return Path(path) == hub_path or real_is_symlink(Path(path))

        with mock.patch("offgrid.security_actions._is_symlink", side_effect=hub_link):
            preview = actions.preview()
            by_id = {action["id"]: action for action in preview["actions"]}
            item = by_id["revoke_paired_device"]
            self.assertFalse(item["available"])
            self.assertIn("symbolic link", item["reason"])
            rotate = by_id["rotate_hub_access_key"]
            self.assertFalse(rotate["available"])
            self.assertIn("symbolic link", rotate["reason"])
            with self.assertRaises(SecurityActionsError):
                actions.apply(
                    "revoke_paired_device", confirm=True, options={"all": True}
                )
            with self.assertRaises(SecurityActionsError):
                actions.apply("rotate_hub_access_key", confirm=True)
        self.assertEqual(preview["audit"], [])
        self.assertEqual(preview["undos"], [])
        self.assertFalse(state_path.exists())

        state_path.mkdir()
        audit_path = state_path / "security-actions.jsonl"

        def audit_link(path):
            return Path(path) == audit_path or real_is_symlink(Path(path))

        with mock.patch("offgrid.security_actions._is_symlink", side_effect=audit_link):
            with self.assertRaises(SecurityActionsError):
                actions.preview()
            with self.assertRaises(SecurityActionsError):
                actions.apply("verify_runtime", confirm=True)
        self.assertFalse(audit_path.exists())

    def test_state_dir_symlink_is_refused(self):
        outside_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(outside_tmp.cleanup)
        outside = Path(outside_tmp.name) / "state"
        outside.mkdir()
        (self.root / ".offgrid").mkdir()
        self._symlink_or_skip(
            self.root / ".offgrid/command-center", outside, is_dir=True
        )
        actions = SecurityActions(self.root, clock=self.clock, os_name="posix")
        with self.assertRaises(SecurityActionsError):
            actions.preview()
        with self.assertRaises(SecurityActionsError):
            actions.apply("verify_runtime", confirm=True)
        self.assertEqual(list(outside.iterdir()), [])

    def test_private_file_symlink_blocks_permissions(self):
        for relative in (".offgrid/command-center", ".offgrid/studio-tls"):
            (self.root / relative).mkdir(parents=True, exist_ok=True)
        outside_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(outside_tmp.cleanup)
        outside = Path(outside_tmp.name) / "outside.txt"
        outside.write_text("keep me private", encoding="utf-8")
        profile = self.root / ".offgrid/command-center/profile.json"
        self._symlink_or_skip(profile, outside)
        modes = FakeModes(self.root)
        modes.set(".offgrid", 0o755)
        modes.set(".offgrid/command-center", 0o755)
        modes.set(".offgrid/studio-tls", 0o755)
        actions = SecurityActions(
            self.root,
            clock=self.clock,
            os_name="posix",
            mode_reader=modes.reader,
            mode_writer=modes.writer,
        )
        preview = actions.preview()
        perms = next(
            item for item in preview["actions"] if item["id"] == "tighten_permissions"
        )
        self.assertFalse(perms["available"])
        self.assertIn(".offgrid/command-center/profile.json", perms["blocked"])
        with self.assertRaises(SecurityActionsError):
            actions.apply("tighten_permissions", confirm=True)
        self.assertEqual(modes.calls, [])
        self.assertEqual(outside.read_text(encoding="utf-8"), "keep me private")
        self.assertEqual(self._snapshot_files(actions), [])

    def test_hub_state_symlink_is_refused(self):
        (self.root / ".offgrid").mkdir()
        outside_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(outside_tmp.cleanup)
        outside = Path(outside_tmp.name) / "hub-access.json"
        outside.write_text(
            json.dumps({"version": 1, "codes": {}, "devices": {}, "failures": {}}),
            encoding="utf-8",
        )
        hub = self.root / ".offgrid/hub-access.json"
        self._symlink_or_skip(hub, outside)
        actions = SecurityActions(self.root, clock=self.clock)
        preview = actions.preview()
        by_id = {action["id"]: action for action in preview["actions"]}
        item = by_id["revoke_paired_device"]
        self.assertFalse(item["available"])
        self.assertIn("symbolic link", item["reason"])
        rotate = by_id["rotate_hub_access_key"]
        self.assertFalse(rotate["available"])
        self.assertIn("symbolic link", rotate["reason"])
        with self.assertRaises(SecurityActionsError):
            actions.apply("revoke_paired_device", confirm=True, options={"all": True})
        with self.assertRaises(SecurityActionsError):
            actions.apply("rotate_hub_access_key", confirm=True)
        self.assertFalse((self.root / ".offgrid/command-center").exists())
        self.assertEqual(
            outside.read_text(encoding="utf-8"),
            json.dumps({"version": 1, "codes": {}, "devices": {}, "failures": {}}),
        )

    def test_audit_log_symlink_is_refused(self):
        state = self.root / ".offgrid/command-center"
        state.mkdir(parents=True)
        outside_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(outside_tmp.cleanup)
        outside = Path(outside_tmp.name) / "audit.jsonl"
        outside.write_text("keep", encoding="utf-8")
        self._symlink_or_skip(state / "security-actions.jsonl", outside)
        actions = SecurityActions(
            self.root, clock=self.clock, runtime=FakeRuntime(self.root)
        )
        with self.assertRaises(SecurityActionsError):
            actions.preview()
        with self.assertRaises(SecurityActionsError):
            actions.apply("verify_runtime", confirm=True)
        self.assertEqual(outside.read_text(encoding="utf-8"), "keep")

    # -- runtime verification --------------------------------------------
    def test_verify_runtime_is_read_only_and_records_audit(self):
        runtime = FakeRuntime(self.root)
        actions = SecurityActions(self.root, clock=self.clock, runtime=runtime)
        preview = actions.preview()
        verify = next(
            item for item in preview["actions"] if item["id"] == "verify_runtime"
        )
        self.assertTrue(verify["available"])
        self.assertTrue(verify["reads_only"])
        self.assertEqual(runtime.calls, [])
        self.assertFalse(actions.audit_path.exists())
        self.assertFalse(actions.snapshots_dir.exists())

        with self.assertRaises(SecurityActionsError):
            actions.apply("verify_runtime", confirm=False)
        self.assertEqual(runtime.calls, [])

        result = actions.apply("verify_runtime", confirm=True)
        self.assertTrue(result["ok"])
        self.assertFalse(result["undoable"])
        report = result["result"]
        self.assertEqual(report["status"], "passed")
        self.assertTrue(report["ok"])
        self.assertTrue(report["runtime"]["verified"])
        self.assertEqual(report["runtime"]["files"], 2)
        self.assertEqual(report["model"]["filename"], "tiny.gguf")
        self.assertTrue(report["model"]["verified"])
        self.assertEqual(runtime.calls, [
            "status",
            "_runtime_binary",
            "_verify_runtime",
            "_model_path",
            "_verify_model_file",
            "_load_model_manifest",
        ])
        self.assertFalse(actions.snapshots_dir.exists())
        audit = actions.audit_log()
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0]["event"], "verified")
        self.assertEqual(audit[0]["action"], "verify_runtime")
        self.assertTrue(audit[0]["ok"])
        self.assertNotIn("start", runtime.calls)
        self.assertNotIn("provision", runtime.calls)

    def test_verify_runtime_reports_missing_and_redacts_failures(self):
        missing = FakeRuntime(self.root, binary=False, model=False)
        actions = SecurityActions(self.root, clock=self.clock, runtime=missing)
        result = actions.apply("verify_runtime", confirm=True)
        self.assertFalse(result["ok"])
        self.assertEqual(result["result"]["status"], "missing")
        self.assertIn("missing embedded engine", result["detail"])
        self.assertIn("local model", result["detail"])
        self.assertEqual(missing.calls, ["status", "_runtime_binary", "_model_path"])

        broken = FakeRuntime(
            self.root,
            fail_runtime=f"runtime file changed token={SECRET}",
        )
        actions = SecurityActions(self.root, clock=self.clock, runtime=broken)
        result = actions.apply("verify_runtime", confirm=True)
        self.assertFalse(result["ok"])
        self.assertEqual(result["result"]["status"], "failed")
        self.assertNotIn(SECRET, json.dumps(result))
        audit = actions.audit_log()
        self.assertEqual(audit[-1]["event"], "verified")
        self.assertFalse(audit[-1]["ok"])
        self.assertNotIn(SECRET, json.dumps(audit))
        self.assertNotIn(SECRET, actions.audit_path.read_text(encoding="utf-8"))

    # -- audit redaction and bounds -------------------------------------
    def test_audit_redacts_device_label_secrets(self):
        store = HubAccessStore(self.root, clock=self.clock)
        token, device = self._add_device(store, f"Porch tablet token={SECRET}")
        actions = SecurityActions(
            self.root,
            clock=self.clock,
            hub_store_factory=lambda root: HubAccessStore(root, clock=self.clock),
        )
        preview = actions.preview()
        self.assertNotIn(SECRET, json.dumps(preview))
        hub = next(
            item for item in preview["actions"] if item["id"] == "revoke_paired_device"
        )
        self.assertNotIn(SECRET, hub["targets"][0]["label"])
        result = actions.apply(
            "revoke_paired_device",
            confirm=True,
            options={"device_id": device["id"]},
        )
        self.assertNotIn(SECRET, json.dumps(result))
        self.assertNotIn(token, json.dumps(result))
        audit = actions.audit_log()
        self.assertEqual(len(audit), 1)
        self.assertNotIn(SECRET, json.dumps(audit))
        self.assertNotIn(SECRET, actions.audit_path.read_text(encoding="utf-8"))

    def test_audit_log_is_bounded(self):
        runtime = FakeRuntime(self.root)
        actions = SecurityActions(self.root, clock=self.clock, runtime=runtime)
        with mock.patch("offgrid.security_actions.MAX_AUDIT_ENTRIES", 2):
            for _ in range(4):
                actions.apply("verify_runtime", confirm=True)
            entries = actions.audit_log(100)
        self.assertEqual(len(entries), 2)
        lines = [
            line
            for line in actions.audit_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self.assertEqual(len(lines), 2)
        self.assertLessEqual(len(entries), 2)

    def test_snapshots_are_bounded(self):
        actions = SecurityActions(
            self.root,
            clock=self.clock,
            hub_store_factory=lambda root: HubAccessStore(root, clock=self.clock),
        )
        with mock.patch("offgrid.security_actions.MAX_SNAPSHOTS", 2):
            for index in range(3):
                store = HubAccessStore(self.root, clock=self.clock)
                _, device = self._add_device(store, f"Tablet {index}")
                actions.apply(
                    "revoke_paired_device",
                    confirm=True,
                    options={"device_id": device["id"]},
                )
            files = self._snapshot_files(actions)
            pending = actions.pending_undos(10)
        self.assertLessEqual(len(files), 2)
        self.assertEqual(len(files), 2)
        self.assertEqual(len(pending), 2)

    # -- workspace secret redaction --------------------------------------
    def test_workspace_redaction_preview_apply_undo_and_confirm(self):
        notes = self.root / "notes.txt"
        original = (
            'title = "safe"\r\n'
            'api_key = "supersecretvalue123" and token = "anothersecret456"\r\n'
            'url = "https://user:pass1234@example.com/path"\r\n'
            'password = "short"\r\n'
        ).encode("utf-8")
        notes.write_bytes(original)
        actions = SecurityActions(
            self.root,
            clock=self.clock,
            runtime=FakeRuntime(self.root),
        )
        preview = actions.preview()
        redact = next(
            item
            for item in preview["actions"]
            if item["id"] == "redact_workspace_secrets"
        )
        self.assertTrue(redact["available"])
        self.assertTrue(redact["apply_supported"])
        self.assertEqual(redact["files"], ["notes.txt"])
        self.assertTrue(any("notes.txt" in step for step in redact["steps"]))
        preview_text = json.dumps(preview)
        self.assertNotIn("supersecretvalue123", preview_text)
        self.assertNotIn("anothersecret456", preview_text)
        self.assertNotIn("pass1234", preview_text)
        self.assertEqual(notes.read_bytes(), original)
        self.assertFalse(actions.audit_path.exists())

        with self.assertRaises(SecurityActionsError):
            actions.apply("redact_workspace_secrets", confirm=False)
        with self.assertRaises(SecurityActionsError):
            actions.apply("redact_workspace_secrets", confirm=1)
        self.assertEqual(notes.read_bytes(), original)

        result = actions.apply("redact_workspace_secrets", confirm=True)
        self.assertTrue(result["ok"])
        self.assertTrue(result["undoable"])
        self.assertEqual(result["action"], "redact_workspace_secrets")
        self.assertEqual(result["changed"], [{"path": "notes.txt", "redacted": 3}])
        changed = notes.read_bytes()
        self.assertIn(
            b'api_key = "REDACTED" and token = "REDACTED"', changed
        )
        self.assertIn(b'https://example.com/path', changed)
        self.assertNotIn(b"supersecretvalue123", changed)
        self.assertNotIn(b"anothersecret456", changed)
        self.assertNotIn(b"pass1234", changed)
        self.assertIn(b"\r\n", changed)
        secret_findings = [
            item
            for item in audit.review_workspace(self.root)
            if item.check == "secret"
        ]
        self.assertEqual(secret_findings, [])
        audit_rows = actions.audit_log()
        self.assertEqual(audit_rows[-1]["action"], "redact_workspace_secrets")
        self.assertTrue(audit_rows[-1]["ok"])
        self.assertNotIn("supersecretvalue123", json.dumps(audit_rows))
        pending = actions.pending_undos()
        self.assertEqual([row["action"] for row in pending], ["redact_workspace_secrets"])

        with self.assertRaises(SecurityActionsError):
            actions.undo(result["undo_id"], confirm=False)
        self.assertEqual(notes.read_bytes(), changed)
        undone = actions.undo(result["undo_id"], confirm=True)
        self.assertTrue(undone["ok"])
        self.assertEqual(undone["restored"], ["notes.txt"])
        self.assertEqual(notes.read_bytes(), original)
        self.assertEqual(actions.pending_undos(), [])

    def test_workspace_redaction_skips_private_keys_and_symlinks(self):
        (self.root / "key.txt").write_text(
            "-----BEGIN RSA PRIVATE KEY-----\nabcdef\n", encoding="utf-8"
        )
        outside_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(outside_tmp.cleanup)
        outside = Path(outside_tmp.name) / "outside.txt"
        outside.write_text('api_key = "supersecretvalue123"\n', encoding="utf-8")
        self._symlink_or_skip(self.root / "linked.txt", outside)
        actions = SecurityActions(self.root, clock=self.clock)
        preview = actions.preview()
        redact = next(
            item
            for item in preview["actions"]
            if item["id"] == "redact_workspace_secrets"
        )
        self.assertFalse(redact["available"])
        self.assertIn("manual review", redact["hint"] + redact["reason"])
        with self.assertRaises(SecurityActionsError):
            actions.apply("redact_workspace_secrets", confirm=True)
        self.assertEqual(
            outside.read_text(encoding="utf-8"),
            'api_key = "supersecretvalue123"\n',
        )
        self.assertFalse(actions.audit_path.exists())
        self.assertFalse(actions.snapshots_dir.exists())

    def test_workspace_redaction_keeps_snapshot_when_rollback_fails(self):
        first = self.root / "a.txt"
        second = self.root / "b.txt"
        original_first = 'api_key = "supersecretvalue123"\n'
        original_second = 'token = "anothersecret456"\n'
        first.write_text(original_first, encoding="utf-8")
        second.write_text(original_second, encoding="utf-8")
        actions = SecurityActions(self.root, clock=self.clock)
        calls = {"count": 0}

        def flaky_write(path, data, mode, label):
            calls["count"] += 1
            if calls["count"] == 1:
                Path(path).write_bytes(data)
                return
            raise OSError("simulated disk failure")

        with mock.patch.object(
            actions, "_write_workspace_bytes", side_effect=flaky_write
        ):
            with self.assertRaises(SecurityActionsError) as caught:
                actions.apply("redact_workspace_secrets", confirm=True)
        self.assertIn("undo snapshot", str(caught.exception).lower())
        self.assertIn("REDACTED", first.read_text(encoding="utf-8"))
        self.assertEqual(second.read_text(encoding="utf-8"), original_second)
        pending = actions.pending_undos()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["action"], "redact_workspace_secrets")
        undone = actions.undo(pending[0]["undo_id"], confirm=True)
        self.assertTrue(undone["ok"])
        self.assertEqual(first.read_text(encoding="utf-8"), original_first)
        self.assertEqual(second.read_text(encoding="utf-8"), original_second)

    def test_workspace_redaction_discard_undo_copy_without_restore(self):
        notes = self.root / "notes.txt"
        original = 'api_key = "supersecretvalue123"\n'
        notes.write_text(original, encoding="utf-8")
        actions = SecurityActions(self.root, clock=self.clock)
        result = actions.apply("redact_workspace_secrets", confirm=True)
        undo_id = result["undo_id"]
        changed = notes.read_text(encoding="utf-8")
        self.assertNotIn("supersecretvalue123", changed)
        snapshot = actions.snapshots_dir / f"{undo_id}.json"
        self.assertTrue(snapshot.is_file())

        with self.assertRaises(SecurityActionsError):
            actions.discard(undo_id, confirm=False)
        self.assertTrue(snapshot.is_file())
        with self.assertRaises(SecurityActionsError):
            actions.discard("../outside-workspace", confirm=True)
        discarded = actions.discard(undo_id, confirm=True)
        self.assertTrue(discarded["ok"])
        self.assertEqual(discarded["undo_id"], undo_id)
        self.assertEqual(discarded["action"], "redact_workspace_secrets")
        self.assertIn("not changed", discarded["detail"])
        self.assertFalse(snapshot.exists())
        self.assertEqual(notes.read_text(encoding="utf-8"), changed)
        self.assertEqual(actions.pending_undos(), [])
        audit_rows = actions.audit_log()
        self.assertEqual(audit_rows[-1]["event"], "discarded")
        self.assertEqual(audit_rows[-1]["action"], "redact_workspace_secrets")
        self.assertEqual(audit_rows[-1]["undo_id"], undo_id)
        self.assertNotIn("supersecretvalue123", json.dumps(audit_rows))
        with self.assertRaises(SecurityActionsError):
            actions.undo(undo_id, confirm=True)

    def test_discard_reports_audit_failure_after_removing_copy(self):
        notes = self.root / "notes.txt"
        notes.write_text('api_key = "supersecretvalue123"\n', encoding="utf-8")
        actions = SecurityActions(self.root, clock=self.clock)
        result = actions.apply("redact_workspace_secrets", confirm=True)
        undo_id = result["undo_id"]
        snapshot = actions.snapshots_dir / f"{undo_id}.json"
        with mock.patch.object(
            actions,
            "_append_audit",
            side_effect=SecurityActionsError("simulated audit failure"),
        ):
            with self.assertRaises(SecurityActionsError) as caught:
                actions.discard(undo_id, confirm=True)
        self.assertIn("discarded", str(caught.exception))
        self.assertIn("audit log", str(caught.exception))
        self.assertFalse(snapshot.exists())
        self.assertIn("REDACTED", notes.read_text(encoding="utf-8"))

    def test_preview_lists_more_than_ten_pending_undos(self):
        notes = self.root / "notes.txt"
        actions = SecurityActions(self.root, clock=self.clock)
        created = []
        for index in range(12):
            self.clock.advance(1)
            notes.write_text(
                f'api_key = "supersecretvalue{index:03d}"\n', encoding="utf-8"
            )
            result = actions.apply("redact_workspace_secrets", confirm=True)
            created.append(result["undo_id"])
        preview = actions.preview()
        self.assertEqual(len(preview["undos"]), 12)
        self.assertEqual(
            sorted(item["undo_id"] for item in preview["undos"]),
            sorted(created),
        )

    def test_damaged_undo_copy_can_be_discarded_by_id(self):
        notes = self.root / "notes.txt"
        notes.write_text('api_key = "supersecretvalue123"\n', encoding="utf-8")
        actions = SecurityActions(self.root, clock=self.clock)
        result = actions.apply("redact_workspace_secrets", confirm=True)
        undo_id = result["undo_id"]
        snapshot = actions.snapshots_dir / f"{undo_id}.json"
        snapshot.write_text("not json", encoding="utf-8")
        pending = actions.pending_undos()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["undo_id"], undo_id)
        self.assertEqual(pending[0]["action"], "damaged")
        self.assertTrue(pending[0]["damaged"])
        self.assertIn("Damaged undo copy", pending[0]["summary"])
        discarded = actions.discard(undo_id, confirm=True)
        self.assertTrue(discarded["ok"])
        self.assertEqual(discarded["undo_id"], undo_id)
        self.assertEqual(discarded["action"], "")
        self.assertFalse(snapshot.exists())
        self.assertEqual(actions.pending_undos(), [])
        self.assertIn("REDACTED", notes.read_text(encoding="utf-8"))
        audit_rows = actions.audit_log()
        self.assertEqual(audit_rows[-1]["event"], "discarded")
        self.assertEqual(audit_rows[-1]["undo_id"], undo_id)
        self.assertNotIn("supersecretvalue123", json.dumps(audit_rows))
        with self.assertRaises(SecurityActionsError):
            actions.discard(undo_id, confirm=True)

    # -- guidance and validation ----------------------------------------
    def test_guidance_and_rotation_actions_make_no_changes(self):
        actions = SecurityActions(
            self.root,
            clock=self.clock,
            runtime=FakeRuntime(self.root),
        )
        preview = actions.preview()
        by_id = {item["id"]: item for item in preview["actions"]}
        rotate = by_id["rotate_hub_access_key"]
        self.assertTrue(rotate["apply_supported"])
        self.assertFalse(rotate["available"])
        self.assertIn("No hub access state was found", rotate["reason"])
        self.assertEqual(rotate["summary"], "No hub access to rotate.")
        self.assertEqual(rotate["device_count"], 0)
        self.assertEqual(rotate["pending_code_count"], 0)
        self.assertIn("firewall", by_id["firewall_guidance"]["summary"].lower())
        self.assertFalse(by_id["firewall_guidance"]["apply_supported"])
        with self.assertRaises(SecurityActionsError) as caught:
            actions.apply("firewall_guidance", confirm=True)
        self.assertIn("text only", str(caught.exception))
        with self.assertRaises(SecurityActionsError):
            actions.apply("rotate_hub_access_key", confirm=False)
        noop = actions.apply("rotate_hub_access_key", confirm=True)
        self.assertTrue(noop["ok"])
        self.assertFalse(noop["changed"])
        self.assertFalse(noop["undoable"])
        self.assertEqual(noop["devices_revoked"], 0)
        self.assertEqual(noop["codes_cleared"], 0)
        self.assertIn("nothing was changed", noop["detail"])
        self.assertFalse(actions.state_dir.exists())
        self.assertFalse(actions.audit_path.exists())
        self.assertFalse(actions.snapshots_dir.exists())

    def test_invalid_actions_and_options_are_refused_without_changes(self):
        actions = SecurityActions(
            self.root,
            clock=self.clock,
            runtime=FakeRuntime(self.root),
        )
        with self.assertRaises(SecurityActionsError):
            actions.apply("not_an_action", confirm=True)
        with self.assertRaises(SecurityActionsError):
            actions.apply("not_an_action", confirm=False)
        with self.assertRaises(SecurityActionsError):
            actions.apply(
                "revoke_paired_device",
                confirm=True,
                options={"device_id": "abc", "stale": True},
            )
        with self.assertRaises(SecurityActionsError):
            actions.apply(
                "revoke_paired_device",
                confirm=True,
                options={"stale": "yes"},
            )
        with self.assertRaises(SecurityActionsError):
            actions.apply(
                "revoke_paired_device",
                confirm=True,
                options={"unexpected": True},
            )
        with self.assertRaises(SecurityActionsError):
            actions.apply("revoke_paired_device", confirm=True, options={})
        self.assertFalse(actions.state_dir.exists())
        self.assertFalse(actions.audit_path.exists())
        self.assertFalse(actions.snapshots_dir.exists())

    def test_corrupt_hub_state_is_reported_without_changes(self):
        (self.root / ".offgrid").mkdir()
        hub = self.root / ".offgrid/hub-access.json"
        hub.write_text("{not json", encoding="utf-8")
        before = hub.read_bytes()
        actions = SecurityActions(self.root, clock=self.clock)
        preview = actions.preview()
        by_id = {action["id"]: action for action in preview["actions"]}
        item = by_id["revoke_paired_device"]
        self.assertFalse(item["available"])
        self.assertIn("could not be read", item["reason"])
        rotate = by_id["rotate_hub_access_key"]
        self.assertTrue(rotate["apply_supported"])
        self.assertFalse(rotate["available"])
        self.assertIn("could not be read", rotate["reason"])
        with self.assertRaises(SecurityActionsError):
            actions.apply("revoke_paired_device", confirm=True, options={"all": True})
        with self.assertRaises(SecurityActionsError):
            actions.apply("rotate_hub_access_key", confirm=True)
        self.assertEqual(hub.read_bytes(), before)
        self.assertFalse(actions.state_dir.exists())
        self.assertFalse(actions.audit_path.exists())


if __name__ == "__main__":
    unittest.main()
