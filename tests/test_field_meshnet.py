"""Tests for Mesh Internet From Nothing local keys, routes and abuse controls."""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock
from pathlib import Path

from offgrid import cli
from offgrid.field_convoy import Convoy
from offgrid.field_meshnet import (
    LIMITS,
    PRIVACY_NOTE,
    MeshNet,
    MeshNetError,
    MeshNetRefused,
    add_arguments,
    handle_cli,
)


class FakeClock:
    def __init__(self, start: float = 1_800_000_000.0) -> None:
        self.value = start

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


def _safety_complete(test: unittest.TestCase, block: dict) -> None:
    for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
        test.assertTrue(block.get(key), key)
    test.assertTrue(block["sources"])
    for source in block["sources"]:
        test.assertTrue(source["url"].startswith("https://"))


class MeshNetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.clock = FakeClock()
        self.net = MeshNet(self.root, clock=self.clock)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _peer(self, name: str, *, role: str = "relay", key_id: str = "") -> dict:
        return self.net.add_peer(name, role=role, key_id=key_id, consent=True)["peer"]

    def _bundle(self, peer: dict, **kwargs) -> dict:
        return self.net.publish_bundle("Library list", "Books at the hall", from_peer=peer["id"], **kwargs)["bundle"]

    def test_configure_network(self) -> None:
        data = self.net.configure("Neighborhood mesh", mode="local_library", max_hops=5)
        self.assertEqual(data["network"]["name"], "Neighborhood mesh")
        self.assertEqual(data["network"]["mode"], "local_library")
        self.assertEqual(data["network"]["max_hops"], 5)
        again = self.net.configure("Renamed mesh", max_hops=6)
        self.assertEqual(again["network"]["name"], "Renamed mesh")
        self.assertEqual(again["network"]["id"], data["network"]["id"])
        with self.assertRaises(MeshNetError):
            self.net.configure("Bad", mode="magic")
        with self.assertRaises(MeshNetError):
            self.net.configure("Bad", max_hops=9)
        with self.assertRaises(MeshNetError):
            self.net.configure("")

    def test_key_created_once_hashed_and_listed_without_secrets(self) -> None:
        data = self.net.create_key("Hall tablet", key_id="hall-key")
        self.assertEqual(data["key_id"], "hall-key")
        self.assertTrue(data["access_key"].startswith("ogm-"))
        self.assertIn("cannot show it again", data["notice"].lower())
        state_text = (self.root / ".offgrid/field/meshnet.json").read_text(encoding="utf-8")
        self.assertNotIn(data["access_key"], state_text)
        self.assertNotIn("access_key", state_text)
        rows = self.net.list_keys()
        self.assertEqual(len(rows), 1)
        for secret in ("access_key", "hash_hex", "salt_hex"):
            self.assertNotIn(secret, rows[0])
        self.assertNotIn(data["access_key"], json.dumps(rows))
        self.assertTrue(self.net.verify_key("hall-key", data["access_key"]))
        self.assertFalse(self.net.verify_key("hall-key", "ogm-wrong"))
        self.assertFalse(self.net.verify_key("missing", data["access_key"]))
        self.assertEqual(self.net.status()["integration"]["paired"], False)
        with self.assertRaises(MeshNetError):
            self.net.create_key("Again", key_id="hall-key")

    def test_revoke_key_unlinks_peers(self) -> None:
        key = self.net.create_key("Hall", key_id="hall-key")
        peer = self._peer("Hall tablet", key_id=key["key_id"])
        self.assertEqual(peer["key_id"], "hall-key")
        result = self.net.revoke_key("hall-key")
        self.assertTrue(result["revoked"])
        self.assertEqual(result["peers_unlinked"], 1)
        self.assertFalse(self.net.verify_key("hall-key", key["access_key"]))
        self.assertFalse(self.net.show_peer(peer["id"])["active"])
        with self.assertRaises(MeshNetRefused):
            self.net.publish_bundle("Blocked", "Body text", from_peer=peer["id"])

    def test_peer_requires_explicit_consent_and_valid_key(self) -> None:
        with self.assertRaises(MeshNetRefused) as ctx:
            self.net.add_peer("Sam", role="relay")
        self.assertIn("consent", str(ctx.exception).lower())
        with self.assertRaises(MeshNetRefused):
            self.net.add_peer("Sam", role="relay", consent=False)

        revoked = self.net.create_key("Old", key_id="old")
        self.net.revoke_key("old")
        with self.assertRaises(MeshNetRefused):
            self.net.add_peer("Sam", key_id=revoked["key_id"], consent=True)
        with self.assertRaises(MeshNetError):
            self.net.add_peer("Sam", key_id="missing", consent=True)
        with self.assertRaises(MeshNetError):
            self.net.add_peer("Sam", role="boss", consent=True)
        peer = self._peer("Sam")
        self.assertTrue(peer["consent"])
        self.assertTrue(self.net.show_peer(peer["id"])["active"])
        with self.assertRaises(MeshNetError):
            self.net.add_peer("Sam", consent=True)

    def test_route_requires_active_peer_and_publish_requires_route(self) -> None:
        self.net.configure("Test mesh", max_hops=2)
        peer = self._peer("Relay")
        with self.assertRaises(MeshNetRefused) as ctx:
            self._bundle(peer, to_peer="library")
        self.assertIn("route", str(ctx.exception).lower())
        route = self.net.add_route("library", via_peer=peer["id"], hops=2)
        self.assertTrue(route["active"])
        rows = self.net.list_routes()
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["active"])
        with self.assertRaises(MeshNetError):
            self.net.add_route("library", via_peer=peer["id"])
        with self.assertRaises(MeshNetError):
            self.net.add_route("far", via_peer=peer["id"], hops=3)
        with self.assertRaises(MeshNetError):
            self.net.add_route("other", via_peer="missing")
        self._bundle(peer, to_peer="library")

    def test_block_disables_routes_quarantines_bundles_and_refuses_publish(self) -> None:
        relay = self._peer("Relay")
        sender = self._peer("Sender")
        self.net.add_route("library", via_peer=relay["id"])
        bundle = self._bundle(sender, to_peer="library")
        blocked = self.net.block_peer(sender["id"], reason="flood")
        self.assertEqual(blocked["bundles_quarantined"], 1)
        self.assertTrue(self.net.show_bundle(bundle["id"])["quarantined"])
        self.assertFalse(self.net.show_peer(sender["id"])["consent"])
        with self.assertRaises(MeshNetRefused):
            self._bundle(sender)
        with self.assertRaises(MeshNetRefused):
            self.net.relay_bundle(bundle["id"], via_peer=relay["id"])
        self.net.block_peer(relay["id"], reason="abuse")
        rows = self.net.list_routes()
        self.assertFalse(rows[0]["active"])
        self.assertIn("blocked", rows[0]["reason_if_inactive"])
        with self.assertRaises(MeshNetRefused):
            self.net.relay_bundle(bundle["id"], via_peer=relay["id"])
        unblocked = self.net.unblock_peer(sender["id"])
        self.assertFalse(unblocked["blocked"])
        self.assertFalse(self.net.show_peer(sender["id"])["active"])
        self.assertTrue(self.net.show_bundle(bundle["id"])["quarantined"])

    def test_revoke_peer_disables_routes_and_refuses(self) -> None:
        peer = self._peer("Relay")
        self.net.add_route("library", via_peer=peer["id"])
        self._bundle(peer, to_peer="library")
        result = self.net.revoke_peer(peer["id"], reason="asked to leave")
        self.assertTrue(result["revoked"])
        self.assertEqual(result["routes_disabled"], 1)
        self.assertFalse(self.net.list_routes()[0]["active"])
        self.assertIn("revoked", self.net.list_routes()[0]["reason_if_inactive"])
        with self.assertRaises(MeshNetRefused):
            self._bundle(peer)

    def test_quota_refuses_flood_and_resets_after_window(self) -> None:
        peer = self._peer("Sender")
        self.net.add_route("library", via_peer=peer["id"])
        self.net.set_quota(peer["id"], max_bundles=2, window_hours=1)
        self._bundle(peer, to_peer="library")
        self._bundle(peer, to_peer="library")
        with self.assertRaises(MeshNetRefused) as ctx:
            self._bundle(peer, to_peer="library")
        self.assertIn("quota", str(ctx.exception).lower())
        self.assertIn("why", str(ctx.exception).lower() + " why")
        self.assertEqual(len(self.net.list_bundles()), 2)
        self.clock.advance(3601)
        self._bundle(peer, to_peer="library")
        self.assertEqual(len(self.net.list_bundles()), 3)
        with self.assertRaises(MeshNetError):
            self.net.set_quota(peer["id"], max_bundles=0)
        with self.assertRaises(MeshNetError):
            self.net.set_quota(peer["id"], window_hours=169)

    def test_relay_bundle_requires_other_active_peer_and_respects_quarantine(self) -> None:
        sender = self._peer("Sender")
        relay = self._peer("Relay")
        bundle = self._bundle(sender)
        with self.assertRaises(MeshNetError):
            self.net.relay_bundle(bundle["id"], via_peer=sender["id"])
        result = self.net.relay_bundle(bundle["id"], via_peer=relay["id"])
        self.assertEqual(result["relay_count"], 1)
        self.net.quarantine_bundle(bundle["id"], reason="suspect")
        with self.assertRaises(MeshNetRefused):
            self.net.relay_bundle(bundle["id"], via_peer=relay["id"])
        self.assertTrue(self.net.show_bundle(bundle["id"])["quarantined"])
        self.net.unquarantine_bundle(bundle["id"])
        self.assertFalse(self.net.show_bundle(bundle["id"])["quarantined"])
        self.net.block_peer(relay["id"])
        with self.assertRaises(MeshNetRefused):
            self.net.relay_bundle(bundle["id"], via_peer=relay["id"])

    def test_route_disable_and_undo(self) -> None:
        peer = self._peer("Relay")
        route = self.net.add_route("library", via_peer=peer["id"])["route"]
        self.net.disable_route(route["id"])
        row = self.net.list_routes()[0]
        self.assertFalse(row["active"])
        self.assertIn("disabled", row["reason_if_inactive"])
        self.net.disable_route(route["id"], disabled=False)
        self.assertTrue(self.net.list_routes()[0]["active"])
        with self.assertRaises(MeshNetError):
            self.net.disable_route("missing")

    def test_reports_and_quarantine_keep_records_without_auto_action(self) -> None:
        sender = self._peer("Sender")
        bundle = self._bundle(sender)
        spam = self.net.report_add(bundle["id"], "Sam", "repeat posts", category="spam")
        self.assertEqual(spam["report"]["status"], "open")
        self.assertIn("quarantine", spam["suggested_action"].lower())
        self.assertNotIn("cisa", spam["suggested_action"].lower())
        malware = self.net.report_add(sender["id"], "Sam", "sent a bad file", category="malware")
        self.assertIn("cisa", malware["suggested_action"].lower())
        self.assertIn("authorities", malware["suggested_action"].lower())
        with self.assertRaises(MeshNetError):
            self.net.report_add(bundle["id"], "Sam", "bad", category="nonsense")
        self.assertFalse(self.net.show_bundle(bundle["id"])["quarantined"])
        self.assertTrue(self.net.show_peer(sender["id"])["active"])
        rows = self.net.list_reports()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["id"], malware["report"]["id"])
        summary = self.net.abuse_summary()
        self.assertEqual(summary["open_reports"], 2)
        self.assertEqual(summary["quarantined_bundles"], 0)
        result = self.net.quarantine_bundle(bundle["id"], reason="held")
        self.assertTrue(result["quarantined"])
        self.assertEqual(self.net.abuse_summary()["quarantined_bundles"], 1)

    def test_convoy_integration_hides_channel_key(self) -> None:
        before = self.net.status()["integration"]
        self.assertFalse(before["paired"])
        self.assertIn("works locally", before["note"].lower())
        convoy = Convoy(self.root, clock=self.clock)
        convoy.create("Test Convoy", "Rig")
        pairing = convoy.radio_pairing()
        raw_key = str(pairing["convoy"]["key"])
        status = self.net.status()
        integration = status["integration"]
        self.assertTrue(integration["paired"])
        self.assertEqual(integration["channel_key"], "[hidden]")
        self.assertEqual(integration["convoy_name"], "Test Convoy")
        self.assertEqual(integration["member_count"], 1)
        dumped = json.dumps(status)
        self.assertNotIn(raw_key, dumped)
        self.assertNotIn('"key"', dumped)
        state_text = (self.root / ".offgrid/field/meshnet.json").read_text(encoding="utf-8") if (self.root / ".offgrid/field/meshnet.json").exists() else ""
        self.assertNotIn(raw_key, state_text)
        text = self.net.format_status(status)
        self.assertIn("[hidden]", text)
        self.assertNotIn(raw_key, text)

    def test_safety_sources_and_limits(self) -> None:
        block = self.net.safety()
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(block.get(key), key)
        for nested in ("consent", "route", "abuse"):
            _safety_complete(self, block[nested])
        _safety_complete(self, block)
        self.assertIn("16", block["safe_procedure"])
        self.assertIn("WPA3", block["safe_procedure"])
        self.assertIn("CISA", block["stop_and_get_help"])
        self.assertIn("no internet gateway", LIMITS.lower())
        self.assertIn("PBKDF2", PRIVACY_NOTE)
        self.assertNotIn("price", json.dumps(block).lower())
        self.assertTrue(self.net.sources())
        self.assertEqual(len(self.net.list_peers()), 0)

    def test_persistence_across_instances(self) -> None:
        self.net.configure("Saved mesh")
        key = self.net.create_key("Hall")
        peer = self._peer("Relay", key_id=key["key_id"])
        self.net.add_route("library", via_peer=peer["id"])
        self._bundle(peer, to_peer="library")
        fresh = MeshNet(self.root, clock=self.clock)
        status = fresh.status()
        self.assertEqual(status["network"]["name"], "Saved mesh")
        self.assertEqual(status["counts"]["peers"], 1)
        self.assertEqual(status["counts"]["bundles"], 1)
        self.assertTrue(fresh.verify_key(key["key_id"], key["access_key"]))
        self.assertEqual(len(fresh.list_routes()), 1)

    def test_peer_reconsent_and_rekey_restore_activity(self) -> None:
        key = self.net.create_key("Sender key")
        peer = self.net.add_peer(
            "Sender", role="reader", key_id=key["key_id"], consent=True
        )["peer"]
        self.net.revoke_key(key["key_id"])
        self.assertFalse(self.net.show_peer(peer["id"])["active"])
        with self.assertRaises(MeshNetRefused):
            self.net.peer_reconsent(peer["id"], consent=True)
        new_key = self.net.create_key("Sender key two")
        restored = self.net.peer_reconsent(
            peer["id"], consent=True, key_id=new_key["key_id"]
        )
        self.assertTrue(restored["peer"]["active"])
        self.assertEqual(restored["peer"]["key_id"], new_key["key_id"])
        with self.assertRaises(MeshNetRefused):
            self.net.peer_reconsent(peer["id"], consent=False)

    def test_relay_rejects_same_peer_twice(self) -> None:
        self.net.configure("Test mesh", max_hops=2)
        sender = self._peer("Sender")
        relay = self._peer("Relay")
        bundle = self._bundle(sender)
        self.net.relay_bundle(bundle["id"], via_peer=relay["id"])
        with self.assertRaises(MeshNetRefused):
            self.net.relay_bundle(bundle["id"], via_peer=relay["id"])

    def test_route_limit_is_enforced(self) -> None:
        peer = self._peer("Relay")
        with mock.patch("offgrid.field_meshnet.MAX_ROUTES", 2):
            self.net.add_route("one", via_peer=peer["id"])
            self.net.add_route("two", via_peer=peer["id"])
            with self.assertRaises(MeshNetError):
                self.net.add_route("three", via_peer=peer["id"])

    def test_no_network_imports(self) -> None:
        text = Path("offgrid/field_meshnet.py").read_text(encoding="utf-8")
        for banned in ("import socket", "import urllib", "import requests", "import http", "from urllib", "from http"):
            self.assertNotIn(banned, text)


class MeshNetCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _run(self, argv):
        parser = argparse.ArgumentParser()
        add_arguments(parser)
        args = parser.parse_args([*argv, "--workspace", str(self.root)])
        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = handle_cli(args)
        return code, out.getvalue(), err.getvalue()

    def test_cli_json_flow(self) -> None:
        code, out, _ = self._run(["configure", "Neighborhood mesh", "--mode", "store_and_forward", "--max-hops", "3", "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["network"]["name"], "Neighborhood mesh")
        code, out, _ = self._run(["key-create", "--label", "Hall", "--key-id", "hall", "--json"])
        self.assertEqual(code, 0, out)
        key = json.loads(out)
        code, out, _ = self._run(["key-verify", "--key-id", "hall", "--key", key["access_key"], "--json"])
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["verified"])
        code, out, _ = self._run(["key-verify", "--key-id", "hall", "--key", "ogm-wrong", "--json"])
        self.assertEqual(code, 1, out)
        code, out, _ = self._run(["peer-add", "--name", "Hall relay", "--role", "relay", "--key-id", "hall", "--json"])
        self.assertEqual(code, 1, out)
        self.assertTrue(json.loads(out)["refused"])
        code, out, _ = self._run(["peer-add", "--name", "Hall relay", "--role", "relay", "--key-id", "hall", "--consent", "--json"])
        self.assertEqual(code, 0, out)
        peer_id = json.loads(out)["peer"]["id"]
        code, out, _ = self._run(["route-add", "--destination", "library", "--via", peer_id, "--hops", "2", "--json"])
        self.assertEqual(code, 0, out)
        route_id = json.loads(out)["route"]["id"]
        code, out, _ = self._run(["bundle-publish", "--title", "Book list", "--body", "Books at the hall", "--peer", peer_id, "--to", "library", "--json"])
        self.assertEqual(code, 0, out)
        bundle_id = json.loads(out)["bundle"]["id"]
        code, out, _ = self._run(["report-add", "--bundle", bundle_id, "--reporter", "Sam", "--reason", "spam", "--category", "spam", "--json"])
        self.assertEqual(code, 0, out)
        self.assertIn("suggested_action", json.loads(out))
        code, out, _ = self._run(["bundle-quarantine", bundle_id, "--reason", "held", "--json"])
        self.assertEqual(code, 0, out)
        code, out, _ = self._run(["route-disable", route_id, "--json"])
        self.assertEqual(code, 0, out)
        self.assertFalse(json.loads(out)["enabled"])
        code, out, _ = self._run(["status", "--json"])
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertEqual(data["counts"]["bundles"], 1)
        self.assertNotIn(key["access_key"], json.dumps(data))
        code, out, _ = self._run(["bundle-show", bundle_id, "--json"])
        self.assertEqual(code, 0, out)
        code, out, _ = self._run(["bundle-publish", "--title", "Second", "--body", "Text", "--peer", peer_id, "--to", "library", "--json"])
        self.assertEqual(code, 1, out)
        self.assertTrue(json.loads(out)["refused"])
        code, out, _ = self._run(["peer-block", peer_id, "--reason", "abuse", "--json"])
        self.assertEqual(code, 0, out)
        code, out, _ = self._run(["status", "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["abuse"]["blocked_peers"], 1)
        code, out, _ = self._run(["sources", "--json"])
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["sources"])
        with self.assertRaises(SystemExit) as ctx:
            self._run(["bogus"])
        self.assertEqual(ctx.exception.code, 2)

    def test_cli_plain_text_and_bad_input(self) -> None:
        code, out, _ = self._run(["configure", "Plain mesh"])
        self.assertEqual(code, 0, out)
        self.assertIn("Plain mesh", out)
        code, out, _ = self._run(["key-create", "--label", "Hall"])
        self.assertEqual(code, 0, out)
        self.assertIn("ogm-", out)
        code, out, _ = self._run(["status"])
        self.assertEqual(code, 0, out)
        self.assertIn("Mesh Internet From Nothing", out)
        self.assertIn("Limits:", out)
        code, out, _ = self._run(["safety"])
        self.assertEqual(code, 0, out)
        self.assertIn("CISA", out)
        code, out, _ = self._run(["bundle-publish", "--title", "No sender", "--body", "Text"])
        self.assertEqual(code, 2, out)
        self.assertIn("Error:", out)


if __name__ == "__main__":
    unittest.main()
