"""One-action key rotation, decoy keys, lockdown and server responses."""

from __future__ import annotations

import contextlib
import io
import json
import os
import stat
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from offgrid.audit import review_workspace
from offgrid.cli import main
from offgrid.config import Config
from offgrid.fleet import FleetServer
from offgrid.hardware import Capability
from offgrid.hub import (
    INFO_PATH as HUB_INFO_PATH,
    ENVELOPE_PATH,
    HubNode,
    HubServer,
    PeerBook,
)
from offgrid.keyrotation import (
    KeyRotator,
    RotationError,
    SecurityGuard,
    honey_dir,
    rotate_keys,
    security_dir,
    state_path,
)
from offgrid.memory import MemoryStore
from offgrid.meshcrypto import b64d, b64e, derive_node_id, ed25519_public, x25519_public
from offgrid.primary import _load_or_create_signing_key
from offgrid.sync import INFO_PATH as SYNC_INFO_PATH, LEARNING_PATH, SyncServer


def run_cli(args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(args)
    return code, out.getvalue(), err.getvalue()


def raw_request(url, token="", payload=None, method=None):
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    verb = method or ("GET" if payload is None else "POST")
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers=headers, method=verb)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read().decode("utf-8"))
        except Exception:
            body = {}
        return exc.code, body


class RotationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = Config(
            workspace=str(self.root), color=False, verbose=0, hub_allow_http=True
        )

    def make_old_state(self):
        node = HubNode(self.config, name="alice", port=0)
        old_identity = node.identity
        old_invite = node.create_invite("bob", url="http://127.0.0.1:9")
        from offgrid.hub import decode_invite

        old_invite_token = decode_invite(old_invite["invite"])["token"]
        channel = node.create_channel("village")
        old_channel_key = channel["key"]
        db_path = node.directory / "hub.db"
        node.close()
        # Add a linked peer and another invite through the peer book.
        book = PeerBook(node.directory / "peers.json")
        book.upsert_peer("carol", "a" * 24, "https://carol.example", "c" * 32)
        book.add_invite("dave", "d" * 32)
        return {
            "node_id": old_identity.node_id,
            "sign_priv": old_identity.sign_priv,
            "box_priv": old_identity.box_priv,
            "name": old_identity.name,
            "invite_token": old_invite_token,
            "peer_token": "c" * 32,
            "channel_key": old_channel_key,
            "db_path": db_path,
            "directory": node.directory,
        }

    def test_one_action_rotation_replaces_keys_and_clears_trust_state(self):
        old = self.make_old_state()
        old_sync = "s" * 40
        old_fleet = "f" * 40
        (self.root / ".offgrid" / "sync-token").write_text(old_sync + "\n", encoding="utf-8")
        (self.root / ".offgrid" / "fleet-token").write_text(old_fleet + "\n", encoding="utf-8")
        (self.root / ".offgrid" / "fleet.json").write_text(
            json.dumps({"peers": [{"name": "desk", "url": "http://10.0.0.2:8776", "token": "peer-secret"}]}),
            encoding="utf-8",
        )

        report = KeyRotator(self.config).rotate()

        self.assertTrue(report["rotated"])
        self.assertEqual(report["generation"], 1)
        self.assertNotEqual(report["node_id"], old["node_id"])
        self.assertEqual(report["node_name"], "alice")
        self.assertTrue(report["restart_required"])
        self.assertTrue(report["live_reload"])
        self.assertIn("automatically", report["note"])
        self.assertNotIn("Restart any", report["note"])
        self.assertEqual(report["reset"]["hub_peers_cleared"], 1)
        self.assertEqual(report["reset"]["hub_invites_cleared"], 2)
        self.assertEqual(report["reset"]["fleet_peers_cleared"], 1)
        self.assertTrue(report["reset"]["hub_state_reset"])

        identity_path = old["directory"] / "identity.json"
        stored = json.loads(identity_path.read_text(encoding="utf-8"))
        self.assertEqual(stored["node_id"], report["node_id"])
        self.assertEqual(stored["name"], "alice")
        self.assertNotEqual(stored["sign_priv"], b64e(old["sign_priv"]))
        self.assertNotEqual(stored["box_priv"], b64e(old["box_priv"]))
        self.assertEqual(derive_node_id(b64d(stored["sign_pub"])), stored["node_id"])
        self.assertEqual(b64e(x25519_public(b64d(stored["box_priv"]))), stored["box_pub"])
        self.assertEqual(len(bytes.fromhex(stored["node_id"])), 12)

        book = PeerBook(old["directory"] / "peers.json")
        self.assertEqual(book.peers(), [])
        self.assertEqual(book.invites(), [])
        self.assertIsNone(book.find_by_token(old["peer_token"]))
        self.assertIsNone(book.find_invite(old["invite_token"]))
        self.assertFalse(old["db_path"].exists())

        node = HubNode(self.config, port=0)
        self.addCleanup(node.close)
        self.assertEqual(node.identity.node_id, report["node_id"])
        self.assertEqual(node.identity.name, "alice")
        self.assertEqual(node.peers.peers(), [])
        self.assertEqual(node.channels(), [])
        self.assertEqual(node.inbox(), [])

        new_sync = (self.root / ".offgrid" / "sync-token").read_text(encoding="utf-8").strip()
        new_fleet = (self.root / ".offgrid" / "fleet-token").read_text(encoding="utf-8").strip()
        self.assertNotEqual(new_sync, old_sync)
        self.assertNotEqual(new_fleet, old_fleet)
        self.assertEqual(json.loads((self.root / ".offgrid" / "fleet.json").read_text())["peers"], [])
        if os.name == "posix":
            for path in (
                identity_path,
                self.root / ".offgrid" / "sync-token",
                self.root / ".offgrid" / "fleet-token",
                old["directory"] / "peers.json",
                state_path(self.config),
            ):
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(security_dir(self.config).stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(honey_dir(self.config).stat().st_mode), 0o700)

        raw_report = json.dumps(report)
        state_text = state_path(self.config).read_text(encoding="utf-8")
        notice_text = (self.root / ".offgrid" / "notices.json").read_text(encoding="utf-8")
        for secret in (
            old_sync,
            old_fleet,
            old["peer_token"],
            old["invite_token"],
            old["channel_key"],
            b64e(old["sign_priv"]),
            b64e(old["box_priv"]),
            new_sync,
            new_fleet,
        ):
            self.assertNotIn(secret, raw_report)
            self.assertNotIn(secret, state_text)
            self.assertNotIn(secret, notice_text)

        status = SecurityGuard(self.config).status()
        self.assertTrue(status["state_ok"])
        self.assertEqual(status["generation"], 1)
        self.assertFalse(status["locked_down"])
        self.assertEqual(status["decoys"]["active"], 6)
        self.assertEqual(status["decoys"]["retired"], 0)

    def test_decoys_are_valid_looking_false_keys_and_retired_ones_stay_detected(self):
        report = rotate_keys(self.config)
        guard = SecurityGuard(self.config)
        honey = honey_dir(self.config)

        fake_identity = json.loads((honey / "hub-identity.json").read_text(encoding="utf-8"))
        self.assertEqual(fake_identity["offgrid_hub"], 2)
        self.assertEqual(len(fake_identity["sign_priv"]), 43)
        self.assertNotEqual(fake_identity["node_id"], report["node_id"])
        self.assertEqual(derive_node_id(b64d(fake_identity["sign_pub"])), fake_identity["node_id"])
        self.assertEqual(ed25519_public(b64d(fake_identity["sign_priv"])), b64d(fake_identity["sign_pub"]))
        self.assertEqual(b64e(x25519_public(b64d(fake_identity["box_priv"]))), fake_identity["box_pub"])
        self.assertTrue(
            guard.is_decoy_node(
                fake_identity["node_id"], fake_identity["sign_pub"], fake_identity["box_pub"]
            )
        )
        fake_hub = (honey / "hub-token.txt").read_text(encoding="utf-8").strip()
        fake_sync = (honey / "sync-token.txt").read_text(encoding="utf-8").strip()
        fake_fleet = (honey / "fleet-token.txt").read_text(encoding="utf-8").strip()
        fake_backup = (honey / "backup-signing.key").read_text(encoding="utf-8").strip()
        for token in (fake_hub, fake_sync, fake_fleet):
            self.assertTrue(guard.is_decoy_token(token))
            self.assertNotEqual(token, (self.root / ".offgrid" / "sync-token").read_text().strip())
        self.assertTrue(guard.is_decoy_bytes((honey / "backup-signing.key").read_bytes()))
        self.assertTrue(guard.is_decoy_bytes((honey / "channel.key").read_bytes()))
        self.assertFalse(guard.is_decoy_token("not-a-decoy-token-000"))
        real_sync = (self.root / ".offgrid" / "sync-token").read_text(encoding="utf-8").strip()
        real_fleet = (self.root / ".offgrid" / "fleet-token").read_text(encoding="utf-8").strip()
        self.assertFalse(guard.is_decoy_token(real_sync))
        self.assertFalse(guard.is_decoy_token(real_fleet))
        self.assertFalse(guard.is_decoy_node(report["node_id"]))
        if os.name == "posix":
            for path in honey.iterdir():
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

        state_text = state_path(self.config).read_text(encoding="utf-8")
        for value in (fake_hub, fake_sync, fake_fleet, fake_backup):
            self.assertNotIn(value, state_text)
        self.assertIn("hub_token", state_text)

        rotate_keys(self.config)
        guard = SecurityGuard(self.config)
        self.assertTrue(guard.is_decoy_token(fake_hub))
        self.assertTrue(guard.is_decoy_token(fake_sync))
        self.assertTrue(guard.is_decoy_bytes((honey / "backup-signing.key").read_bytes()))
        self.assertTrue(
            guard.is_decoy_node(
                fake_identity["node_id"], fake_identity["sign_pub"], fake_identity["box_pub"]
            )
        )
        self.assertGreaterEqual(guard.status()["decoys"]["retired"], 6)

    def test_tripwire_blocks_source_locks_down_and_rotates_automatically(self):
        rotate_keys(self.config)
        old_node = json.loads(
            (self.root / ".offgrid" / "hub" / "identity.json").read_text(encoding="utf-8")
        )["node_id"]
        old_sync = (self.root / ".offgrid" / "sync-token").read_text().strip()
        decoy = (honey_dir(self.config) / "sync-token.txt").read_text().strip()
        guard = SecurityGuard(self.config)

        result = guard.tripwire("decoy_sync_token", source="192.0.2.5", detail="test")

        self.assertTrue(result["tripwire"])
        self.assertTrue(result["locked_down"])
        self.assertEqual(result["rotation_error"], "")
        self.assertEqual(result["rotation"]["generation"], 2)
        self.assertEqual(result["incident"]["source"], "192.0.2.5")
        self.assertTrue(guard.locked_down())
        self.assertEqual(guard.request_verdict("192.0.2.5"), "locked")
        self.assertTrue(guard.blocked("192.0.2.5"))
        status = guard.status()
        self.assertEqual(status["generation"], 2)
        self.assertEqual(status["blocked_count"], 1)
        self.assertEqual(status["incident_count"], 1)
        self.assertIn("decoy_sync_token", json.dumps(status["incidents"]))
        new_node = json.loads(
            (self.root / ".offgrid" / "hub" / "identity.json").read_text(encoding="utf-8")
        )["node_id"]
        self.assertNotEqual(new_node, old_node)
        self.assertNotEqual((self.root / ".offgrid" / "sync-token").read_text().strip(), old_sync)
        notices = (self.root / ".offgrid" / "notices.json").read_text(encoding="utf-8")
        self.assertIn("Decoy key used", notices)
        self.assertNotIn(decoy, notices)
        state_text = state_path(self.config).read_text(encoding="utf-8")
        self.assertNotIn(decoy, state_text)
        self.assertIn("192.0.2.5", state_text)

        again = guard.tripwire("decoy_sync_token", source="192.0.2.6")
        self.assertTrue(again["already_handled"])
        self.assertEqual(SecurityGuard(self.config).status()["generation"], 2)
        self.assertTrue(guard.blocked("192.0.2.6"))

        # The one-button rotation also unlocks local services.
        report = rotate_keys(self.config)
        self.assertEqual(report["generation"], 3)
        self.assertFalse(report["lockdown"])
        self.assertFalse(guard.locked_down())
        self.assertEqual(guard.status()["blocked_count"], 2)
        unblocked = guard.unblock("all")
        self.assertEqual(unblocked["unblocked"], 2)
        self.assertEqual(unblocked["blocked_count"], 0)

    def test_manual_lockdown_unlock_and_corrupt_state_fails_closed(self):
        rotate_keys(self.config)
        guard = SecurityGuard(self.config)
        locked = guard.lockdown(reason="operator check")
        self.assertTrue(locked["locked_down"])
        self.assertEqual(locked["lockdown"]["reason"], "operator check")
        self.assertEqual(guard.request_verdict("192.0.2.9"), "locked")
        unlocked = guard.unlock()
        self.assertFalse(unlocked["locked_down"])
        self.assertEqual(guard.request_verdict("192.0.2.9"), "ok")

        state_path(self.config).write_text("{not json", encoding="utf-8")
        corrupt = SecurityGuard(self.config)
        self.assertTrue(corrupt.locked_down())
        self.assertEqual(corrupt.request_verdict("192.0.2.9"), "locked")
        self.assertFalse(corrupt.summary()["state_ok"])
        with self.assertRaises(RotationError):
            corrupt.unlock()
        report = rotate_keys(self.config)
        self.assertEqual(report["generation"], 1)
        self.assertFalse(SecurityGuard(self.config).locked_down())

    def test_rotation_refuses_symlinked_secret_paths(self):
        outside = self.root / "outside.txt"
        outside.write_text("keep me\n", encoding="utf-8")
        state = self.root / ".offgrid"
        state.mkdir()
        link = state / "sync-token"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        before = self.root / ".offgrid" / "hub" / "identity.json"
        with self.assertRaises(RotationError):
            KeyRotator(self.config).rotate()
        self.assertEqual(outside.read_text(encoding="utf-8"), "keep me\n")
        self.assertFalse(before.exists())

    def test_backup_key_can_be_rotated_with_the_same_button(self):
        backup_key = self.root / "backup-signing.key"
        old_key, _created = _load_or_create_signing_key(backup_key)
        old_hex = backup_key.read_text(encoding="utf-8").strip()
        report = KeyRotator(self.config).rotate(backup_key=backup_key)
        new_hex = backup_key.read_text(encoding="utf-8").strip()
        self.assertTrue(report["reset"]["backup_key_rotated"])
        self.assertNotEqual(new_hex, old_hex)
        self.assertEqual(len(bytes.fromhex(new_hex)), 32)
        self.assertNotEqual(bytes.fromhex(new_hex), old_key)
        self.assertTrue(any("re-signed" in warning for warning in report["warnings"]))
        self.assertNotIn(new_hex, json.dumps(report))
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(backup_key.stat().st_mode), 0o600)


class CliAndHomeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_cli_rotate_status_lockdown_unlock_and_unblock(self):
        code, out, err = run_cli(
            ["security", "status", "--json", "--workspace", str(self.root), "--no-color"]
        )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["generation"], 0)
        self.assertFalse(payload["locked_down"])
        self.assertFalse((self.root / ".offgrid" / "security").exists())

        code, out, err = run_cli(
            ["security", "rotate", "--json", "--workspace", str(self.root), "--no-color"]
        )
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertEqual(report["generation"], 1)
        self.assertNotIn("sign_priv", out)
        self.assertNotIn("box_priv", out)
        self.assertNotIn((self.root / ".offgrid" / "sync-token").read_text().strip(), out)
        self.assertNotIn((self.root / ".offgrid" / "fleet-token").read_text().strip(), out)

        code, out, err = run_cli(
            ["security", "status", "--workspace", str(self.root), "--no-color"]
        )
        self.assertEqual(code, 0, err)
        self.assertIn("generation 1", out)
        self.assertIn("lockdown    off", out)
        self.assertIn("decoys      6 active", out)

        code, out, err = run_cli(
            ["security", "lockdown", "--json", "--workspace", str(self.root), "--no-color"]
        )
        self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(out)["locked_down"])

        code, out, err = run_cli(
            ["security", "unlock", "--workspace", str(self.root), "--no-color"]
        )
        self.assertEqual(code, 0, err)
        self.assertIn("lockdown cleared", out)

        code, out, err = run_cli(
            ["security", "rotate", "--json", "--workspace", str(self.root), "--no-color"]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["generation"], 2)

    def test_cli_config_hides_api_key_and_fleet_token(self):
        (self.root / ".offgrid.json").write_text(
            json.dumps({"api_key": "sk-test-secret-value-123456", "fleet_token": "fleet-secret-value-123456"}),
            encoding="utf-8",
        )
        code, out, err = run_cli(
            ["config", "--workspace", str(self.root), "--no-color"]
        )
        self.assertEqual(code, 0, err)
        self.assertNotIn("sk-test-secret-value-123456", out)
        self.assertNotIn("fleet-secret-value-123456", out)
        self.assertIn("***set***", out)

    def test_decoy_backup_key_supplied_to_protect_trips_the_guard(self):
        code, out, err = run_cli(
            ["security", "rotate", "--workspace", str(self.root), "--no-color"]
        )
        self.assertEqual(code, 0, err)
        decoy_key = honey_dir(Config(workspace=str(self.root))) / "backup-signing.key"
        code, out, err = run_cli(
            [
                "protect",
                "--check",
                "--sign-key",
                str(decoy_key),
                "--workspace",
                str(self.root),
                "--no-color",
            ]
        )
        self.assertEqual(code, 1, out + err)
        self.assertIn("decoy signing key", out + err)
        status = SecurityGuard(Config(workspace=str(self.root))).status()
        self.assertTrue(status["locked_down"])
        self.assertEqual(status["generation"], 2)
        self.assertTrue(any(item["kind"] == "decoy_backup_key" for item in status["incidents"]))

    def test_home_menu_rotates_keys_and_dashboard_reports_status(self):
        from offgrid.home_cli import _home_menu
        from offgrid.ui import UI
        from offgrid.workspace import Workspace

        config = Config(workspace=str(self.root), color=False, verbose=0)
        ui = UI(config)
        workspace = Workspace(self.root)
        answers = iter(["16", "0"])
        calls = []

        def runner(argv):
            calls.append(list(argv))
            return 0

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = _home_menu(
                config,
                ui,
                workspace,
                ask=lambda _prompt: next(answers),
                runner=runner,
            )
        self.assertEqual(code, 0)
        self.assertIn("16. Rotate keys and reset local security", output.getvalue())
        self.assertEqual(calls[0][:2], ["security", "rotate"])

        run_cli(["security", "rotate", "--workspace", str(self.root), "--no-color"])
        code, out, err = run_cli(
            ["home", "status", "--json", "--workspace", str(self.root), "--no-color"]
        )
        self.assertEqual(code, 0, err)
        home = json.loads(out)
        self.assertEqual(home["security"]["generation"], 1)
        self.assertFalse(home["security"]["locked_down"])
        code, out, err = run_cli(
            ["home", "status", "--workspace", str(self.root), "--no-color"]
        )
        self.assertEqual(code, 0, err)
        self.assertIn("keys: generation 1", out)

    def test_audit_flags_decoy_identity_permissions_and_active_lockdown(self):
        config = Config(workspace=str(self.root), color=False, verbose=0)
        rotate_keys(config)
        identity_path = self.root / ".offgrid" / "hub" / "identity.json"
        if os.name == "posix":
            os.chmod(identity_path, 0o644)
        guard = SecurityGuard(config)
        guard.lockdown(reason="test")
        findings = review_workspace(self.root, config=config)
        self.assertTrue(
            any(
                item.check == "permissions"
                and item.path == ".offgrid/hub/identity.json"
                and item.severity == "high"
                for item in findings
            )
        )
        self.assertTrue(
            any(item.check == "lockdown" and item.severity == "high" for item in findings)
        )


class DummyProvider:
    model = "dummy"
    native_tools = True

    def models(self):
        return ["dummy"]


class ServerTripwireTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = Config(
            workspace=str(self.root),
            hub_allow_http=True,
            hub_timeout=5,
            color=False,
            verbose=0,
        )

    def test_hub_server_trips_on_a_decoy_token_then_fails_closed(self):
        KeyRotator(self.config).rotate()
        honey = honey_dir(self.config)
        decoy_token = (honey / "hub-token.txt").read_text(encoding="utf-8").strip()
        node = HubNode(self.config, name="alice", port=0)
        server = HubServer(node, host="127.0.0.1", port=0, flush_interval=0)
        server.start()
        base = f"http://127.0.0.1:{server.port}"
        try:
            status, body = raw_request(base + HUB_INFO_PATH, token=decoy_token)
            self.assertEqual(status, 401, body)
            guard = SecurityGuard(self.config)
            current = guard.status()
            self.assertTrue(current["locked_down"])
            self.assertEqual(current["generation"], 2)
            self.assertEqual(current["incident_count"], 1)
            self.assertEqual(current["blocked_count"], 1)
            # The next request is refused before authentication while locked down.
            self.assertEqual(raw_request(base + HUB_INFO_PATH, token=decoy_token)[0], 503)
            self.assertEqual(raw_request(base + HUB_INFO_PATH, token="anything-else")[0], 503)
            # A running hub serve loop stops on lockdown.
            self.assertTrue(node.security.locked_down())
        finally:
            server.stop()
            node.close()

    def test_sync_server_trips_on_a_decoy_token_then_fails_closed(self):
        KeyRotator(self.config).rotate()
        decoy_token = (honey_dir(self.config) / "sync-token.txt").read_text().strip()
        store = MemoryStore(self.root / ".offgrid" / "memory.db")
        server = SyncServer(self.config, store, token="real-sync-token", port=0, name="desk")
        port = server.start(host="127.0.0.1")
        base = f"http://127.0.0.1:{port}"
        try:
            status, body = raw_request(base + LEARNING_PATH, token=decoy_token)
            self.assertEqual(status, 401, body)
            current = SecurityGuard(self.config).status()
            self.assertTrue(current["locked_down"])
            self.assertEqual(current["generation"], 2)
            self.assertEqual(raw_request(base + SYNC_INFO_PATH)[0], 503)
        finally:
            server.stop()
            store.close()

    def test_fleet_server_trips_on_a_decoy_token_then_fails_closed(self):
        KeyRotator(self.config).rotate()
        decoy_token = (honey_dir(self.config) / "fleet-token.txt").read_text().strip()
        server = FleetServer(
            self.config,
            DummyProvider(),
            token="real-fleet-token",
            port=0,
            name="desk",
            capability=Capability(
                os_name="Test", machine="x86_64", cpu_count=2, ram_gb=4.0, tier="minimal"
            ),
        )
        port = server.start(host="127.0.0.1")
        try:
            status, body = raw_request(
                f"http://127.0.0.1:{port}/fleet/v1/exec",
                token=decoy_token,
                payload={"command": "echo hi"},
            )
            self.assertEqual(status, 401, body)
            current = SecurityGuard(self.config).status()
            self.assertTrue(current["locked_down"])
            self.assertEqual(current["generation"], 2)
            self.assertEqual(raw_request(f"http://127.0.0.1:{port}/fleet/info")[0], 503)
        finally:
            server.stop()


if __name__ == "__main__":
    unittest.main()
