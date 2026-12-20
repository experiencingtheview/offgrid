"""Tests for guided, reversible security actions."""

import hashlib
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from offgrid import audit
from offgrid.embedded_runtime import EmbeddedRuntimeError
from offgrid.hub_access import HubAccessStore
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
        self.assertFalse(by_id["rotate_hub_access_key"]["apply_supported"])
        self.assertFalse(by_id["rotate_hub_access_key"]["available"])
        self.assertIn("termux_hub.sh --sign-out-all", by_id["rotate_hub_access_key"]["hint"])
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

    def test_windows_permission_action_reports_unsupported_without_changes(self):
        (self.root / ".offgrid/command-center").mkdir(parents=True)
        profile = self.root / ".offgrid/command-center/profile.json"
        profile.write_text('{"ok": true}\n', encoding="utf-8")
        actions = SecurityActions(self.root, clock=self.clock, os_name="nt")
        preview = actions.preview()
        perms = next(
            item for item in preview["actions"] if item["id"] == "tighten_permissions"
        )
        self.assertFalse(perms["available"])
        self.assertFalse(perms["apply_supported"])
        self.assertIn("Windows", perms["reason"])
        self.assertIn("mode bits", perms["reason"])
        self.assertEqual(perms["changes"], [])
        with self.assertRaises(SecurityActionsError) as caught:
            actions.apply("tighten_permissions", confirm=True)
        self.assertIn("not supported", str(caught.exception))
        self.assertFalse(actions.snapshots_dir.exists())
        self.assertFalse(actions.audit_path.exists())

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
            item = next(
                action
                for action in preview["actions"]
                if action["id"] == "revoke_paired_device"
            )
            self.assertFalse(item["available"])
            self.assertIn("symbolic link", item["reason"])
            with self.assertRaises(SecurityActionsError):
                actions.apply(
                    "revoke_paired_device", confirm=True, options={"all": True}
                )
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
        item = next(
            action
            for action in preview["actions"]
            if action["id"] == "revoke_paired_device"
        )
        self.assertFalse(item["available"])
        self.assertIn("symbolic link", item["reason"])
        with self.assertRaises(SecurityActionsError):
            actions.apply("revoke_paired_device", confirm=True, options={"all": True})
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
        self.assertIn("termux_hub.sh --sign-out-all", by_id["rotate_hub_access_key"]["hint"])
        self.assertIn("firewall", by_id["firewall_guidance"]["summary"].lower())
        self.assertFalse(by_id["firewall_guidance"]["apply_supported"])
        with self.assertRaises(SecurityActionsError) as caught:
            actions.apply("firewall_guidance", confirm=True)
        self.assertIn("text only", str(caught.exception))
        with self.assertRaises(SecurityActionsError) as caught:
            actions.apply("rotate_hub_access_key", confirm=True)
        self.assertIn("termux_hub.sh --sign-out-all", str(caught.exception))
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
        item = next(
            action
            for action in preview["actions"]
            if action["id"] == "revoke_paired_device"
        )
        self.assertFalse(item["available"])
        self.assertIn("could not be read", item["reason"])
        with self.assertRaises(SecurityActionsError):
            actions.apply("revoke_paired_device", confirm=True, options={"all": True})
        self.assertEqual(hub.read_bytes(), before)
        self.assertFalse(actions.state_dir.exists())
        self.assertFalse(actions.audit_path.exists())


if __name__ == "__main__":
    unittest.main()
