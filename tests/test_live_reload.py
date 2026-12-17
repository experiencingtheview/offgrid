"""Running servers load rotated keys without a restart."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from offgrid.config import Config
from offgrid.fleet import FleetServer
from offgrid.hardware import Capability
from offgrid.hub import (
    INFO_PATH as HUB_INFO_PATH,
    HubNode,
    HubServer,
    decode_invite,
)
from offgrid.keyrotation import KeyRotator, SecurityGuard, state_path
from offgrid.memory import MemoryStore
from offgrid.sync import INFO_PATH as SYNC_INFO_PATH, LEARNING_PATH, SyncServer


def request_json(url, token="", payload=None, method=None):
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
            raw = response.read()
            try:
                return response.status, json.loads(raw.decode("utf-8"))
            except ValueError:
                return response.status, {}
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw.decode("utf-8"))
        except ValueError:
            return exc.code, {}


class DummyProvider:
    model = "dummy"
    native_tools = True

    def models(self):
        return ["dummy"]


class LiveReloadBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = Config(
            workspace=str(self.root),
            color=False,
            verbose=0,
            hub_allow_http=True,
            hub_timeout=5,
        )
        patcher = mock.patch.dict(
            os.environ, {"OFFGRID_SYNC_TOKEN": "", "OFFGRID_FLEET_TOKEN": ""}
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def write_token(self, name, token):
        path = self.root / ".offgrid" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(token + "\n", encoding="utf-8")
        return path


class SyncLiveReloadTests(LiveReloadBase):
    def test_running_sync_server_switches_token_after_rotation(self):
        old_token = "old-sync-token-value-0001"
        path = self.write_token("sync-token", old_token)
        store = MemoryStore(self.root / ".offgrid" / "memory.db")
        self.addCleanup(store.close)
        server = SyncServer(self.config, store, token=old_token, port=0, name="desk")
        port = server.start(host="127.0.0.1")
        self.addCleanup(server.stop)
        base = f"http://127.0.0.1:{port}"

        self.assertEqual(request_json(base + LEARNING_PATH, token=old_token)[0], 200)

        report = KeyRotator(self.config).rotate()
        new_token = path.read_text(encoding="utf-8").strip()
        self.assertNotEqual(new_token, old_token)
        self.assertNotIn(new_token, json.dumps(report))

        status, _ = request_json(base + LEARNING_PATH, token=old_token)
        self.assertEqual(status, 401)
        self.assertEqual(server.token, new_token)
        self.assertEqual(request_json(base + LEARNING_PATH, token=new_token)[0], 200)

    def test_env_override_warns_and_keeps_working_instead_of_file_token(self):
        old_token = "old-sync-token-value-0002"
        path = self.write_token("sync-token", old_token)
        store = MemoryStore(self.root / ".offgrid" / "memory.db")
        self.addCleanup(store.close)
        server = SyncServer(self.config, store, token=old_token, port=0, name="desk")
        port = server.start(host="127.0.0.1")
        self.addCleanup(server.stop)
        base = f"http://127.0.0.1:{port}"

        with mock.patch.dict(os.environ, {"OFFGRID_SYNC_TOKEN": "override-sync-token"}):
            report = KeyRotator(self.config).rotate()
            self.assertTrue(
                any("OFFGRID_SYNC_TOKEN" in str(item) for item in report["warnings"]),
                report["warnings"],
            )
            file_token = path.read_text(encoding="utf-8").strip()
            self.assertNotEqual(file_token, "override-sync-token")
            # The old explicit token stops working; the warned override wins.
            self.assertEqual(request_json(base + LEARNING_PATH, token=old_token)[0], 401)
            self.assertEqual(server.token, "override-sync-token")
            self.assertEqual(
                request_json(base + LEARNING_PATH, token="override-sync-token")[0], 200
            )
            self.assertEqual(request_json(base + LEARNING_PATH, token=file_token)[0], 401)

    def test_missing_rotated_token_fails_closed_instead_of_accepting_old(self):
        old_token = "old-sync-token-value-0003"
        path = self.write_token("sync-token", old_token)
        store = MemoryStore(self.root / ".offgrid" / "memory.db")
        self.addCleanup(store.close)
        server = SyncServer(self.config, store, token=old_token, port=0, name="desk")
        port = server.start(host="127.0.0.1")
        self.addCleanup(server.stop)
        base = f"http://127.0.0.1:{port}"

        KeyRotator(self.config).rotate()
        path.unlink()
        self.assertEqual(request_json(base + LEARNING_PATH, token=old_token)[0], 503)
        self.assertEqual(request_json(base + SYNC_INFO_PATH)[0], 503)

        # A token file that appears later recovers without a restart.
        new_token = "replacement-sync-token-0003"
        path.write_text(new_token + "\n", encoding="utf-8")
        self.assertEqual(request_json(base + LEARNING_PATH, token=new_token)[0], 200)


class FleetLiveReloadTests(LiveReloadBase):
    def make_server(self, token):
        capability = Capability(
            os_name="Test", machine="x86_64", cpu_count=2, ram_gb=4.0, tier="minimal"
        )
        return FleetServer(
            self.config,
            DummyProvider(),
            token=token,
            port=0,
            name="desk",
            capability=capability,
            allow_exec=True,
        )

    def test_running_fleet_server_switches_token_after_rotation(self):
        old_token = "old-fleet-token-value-0001"
        path = self.write_token("fleet-token", old_token)
        server = self.make_server(old_token)
        port = server.start(host="127.0.0.1")
        self.addCleanup(server.stop)
        base = f"http://127.0.0.1:{port}"

        status, body = request_json(
            base + "/fleet/v1/exec", token=old_token, payload={"command": "echo before"}
        )
        self.assertEqual(status, 200, body)

        report = KeyRotator(self.config).rotate()
        new_token = path.read_text(encoding="utf-8").strip()
        self.assertNotEqual(new_token, old_token)
        self.assertNotIn(new_token, json.dumps(report))

        status, body = request_json(
            base + "/fleet/v1/exec", token=old_token, payload={"command": "echo nope"}
        )
        self.assertEqual(status, 401, body)
        self.assertEqual(server.token, new_token)
        status, body = request_json(
            base + "/fleet/v1/exec", token=new_token, payload={"command": "echo after"}
        )
        self.assertEqual(status, 200, body)
        self.assertIn("after", str(body.get("output", "")))
        self.assertEqual(server.executed, 2)

    def test_config_token_override_warns_and_wins_after_rotation(self):
        old_token = "old-fleet-token-value-0002"
        path = self.write_token("fleet-token", old_token)
        self.config.fleet_token = "override-fleet-token"
        server = self.make_server(old_token)
        port = server.start(host="127.0.0.1")
        self.addCleanup(server.stop)
        base = f"http://127.0.0.1:{port}"

        report = KeyRotator(self.config).rotate()
        self.assertTrue(
            any("fleet_token" in str(item) for item in report["warnings"]),
            report["warnings"],
        )
        file_token = path.read_text(encoding="utf-8").strip()
        self.assertNotEqual(file_token, "override-fleet-token")
        self.assertEqual(
            request_json(
                base + "/fleet/v1/exec", token=old_token, payload={"command": "echo old"}
            )[0],
            401,
        )
        self.assertEqual(server.token, "override-fleet-token")
        self.assertEqual(
            request_json(
                base + "/fleet/v1/exec",
                token="override-fleet-token",
                payload={"command": "echo override"},
            )[0],
            200,
        )
        self.assertEqual(
            request_json(
                base + "/fleet/v1/exec",
                token=file_token,
                payload={"command": "echo file"},
            )[0],
            401,
        )


class HubLiveReloadTests(LiveReloadBase):
    def test_running_hub_server_swaps_identity_and_revokes_old_peer_token(self):
        node = HubNode(self.config, name="alice", port=0)
        self.addCleanup(node.close)
        old_node_id = node.identity.node_id
        old_token = "o" * 32
        node.peers.upsert_peer("oldpeer", "a" * 24, "https://oldpeer.example", old_token)
        server = HubServer(node, host="127.0.0.1", port=0, flush_interval=0)
        port = server.start()
        self.addCleanup(server.stop)
        base = f"http://127.0.0.1:{port}"

        status, body = request_json(base + HUB_INFO_PATH, token=old_token)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["node_id"], old_node_id)

        report = KeyRotator(self.config).rotate()

        # The old peer token is refused and the handler swaps in a fresh node.
        status, body = request_json(base + HUB_INFO_PATH, token=old_token)
        self.assertEqual(status, 401, body)
        self.assertIsNot(server.node, node)
        new_node_id = server.node.identity.node_id
        self.assertNotEqual(new_node_id, old_node_id)
        self.assertEqual(new_node_id, report["node_id"])
        self.assertEqual(server.node.peers.peers(), [])
        self.assertEqual(server.node.channels(), [])

        # A fresh invite joins the reloaded server without a restart.
        invite = server.node.create_invite("bob", url=base)
        invite_token = decode_invite(invite["invite"])["token"]
        bob_root = self.root / "bob"
        bob_root.mkdir()
        bob_config = Config(
            workspace=str(bob_root),
            color=False,
            verbose=0,
            hub_allow_http=True,
            hub_timeout=5,
        )
        bob = HubNode(bob_config, name="bob", port=0)
        self.addCleanup(bob.close)
        bob.join(invite["invite"], advertise_url="http://127.0.0.1:9", allow_http=True)

        status, body = request_json(base + HUB_INFO_PATH, token=invite_token)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["node_id"], report["node_id"])
        self.assertTrue(any(peer["name"] == "bob" for peer in body["peers"]))
        self.assertEqual(request_json(base + HUB_INFO_PATH, token=old_token)[0], 401)

    def test_unreadable_state_fails_closed(self):
        KeyRotator(self.config).rotate()
        node = HubNode(self.config, name="alice", port=0)
        self.addCleanup(node.close)
        server = HubServer(node, host="127.0.0.1", port=0, flush_interval=0)
        port = server.start()
        self.addCleanup(server.stop)
        base = f"http://127.0.0.1:{port}"

        state_path(self.config).write_text("{broken", encoding="utf-8")
        self.assertEqual(request_json(base + HUB_INFO_PATH, token="anything")[0], 503)


class UnreadableStateTests(LiveReloadBase):
    def test_sync_and_fleet_servers_fail_closed_when_state_is_unreadable(self):
        KeyRotator(self.config).rotate()
        store = MemoryStore(self.root / ".offgrid" / "memory.db")
        self.addCleanup(store.close)
        sync_server = SyncServer(self.config, store, token="t" * 24, port=0, name="desk")
        sync_port = sync_server.start(host="127.0.0.1")
        self.addCleanup(sync_server.stop)
        capability = Capability(
            os_name="Test", machine="x86_64", cpu_count=2, ram_gb=4.0, tier="minimal"
        )
        fleet_server = FleetServer(
            self.config,
            DummyProvider(),
            token="t" * 24,
            port=0,
            name="desk",
            capability=capability,
        )
        fleet_port = fleet_server.start(host="127.0.0.1")
        self.addCleanup(fleet_server.stop)

        state_path(self.config).write_text("{broken", encoding="utf-8")
        self.assertEqual(
            request_json(f"http://127.0.0.1:{sync_port}" + LEARNING_PATH, token="t" * 24)[0],
            503,
        )
        self.assertEqual(
            request_json(f"http://127.0.0.1:{fleet_port}/fleet/info")[0], 503
        )
        self.assertIsNone(SecurityGuard(self.config).generation())


if __name__ == "__main__":
    unittest.main()
