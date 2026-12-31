"""Two hubs pair by a random code, local approval, TLS pinning, and limited sharing."""

import http.client
import json
import ssl
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from offgrid import hub_sync
from offgrid.http_servers import OffGridHTTPServer


def pair_hub(server_ws, client_ws, url, code):
    """Run join_hub while the serving hub operator approves the pending request."""
    result = {}
    pending = {}

    def worker():
        try:
            result["peer"] = hub_sync.join_hub(
                client_ws,
                url,
                code,
                name="Guest hub",
                on_pending=lambda row: pending.update(row),
                wait_seconds=10,
            )
        except BaseException as exc:  # noqa: BLE001 - test thread reports failures
            result["error"] = exc

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    deadline = time.time() + 8
    requests = []
    while time.time() < deadline:
        requests = hub_sync.list_pairing_requests(server_ws)
        if requests:
            break
        time.sleep(0.02)
    if not requests:
        thread.join(2)
        if "error" in result:
            raise result["error"]
        raise AssertionError("pairing request never appeared for local approval")
    hub_sync.approve_pairing(server_ws, requests[0]["request_id"])
    thread.join(10)
    if thread.is_alive():
        raise AssertionError("join_hub did not finish after approval")
    if "error" in result:
        raise result["error"]
    return result["peer"], requests[0], pending


class HubSyncTests(unittest.TestCase):
    def _state(self, hub_a):
        state_dir = hub_a / "rv-hub" / "data"
        state_dir.mkdir(parents=True, exist_ok=True)
        (state_dir / "state.json").write_text(
            '{"simulated": false, "power": {"batteryPct": 72, "solarW": 90}, '
            '"water": {"freshPct": 61, "greyPct": 20, "blackPct": 12}, '
            '"notes": "private note", "settings": {"secret": "do not share"}, '
            '"alerts": [{"key": "fresh-low", "severity": "warning", "title": "Fresh water low", "detail": "10% remaining."}]}'
        )

    def test_pair_requires_approval_then_fetch_status_without_local_path(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            hub_a = root / "hub-a"
            hub_b = root / "hub-b"
            hub_a.mkdir()
            hub_b.mkdir()
            self._state(hub_a)
            handle = hub_sync.start_sync_server(hub_a, bind_host="127.0.0.1", port=0)
            try:
                peer, request, pending = pair_hub(hub_a, hub_b, handle["url"], handle["code"])
                self.assertTrue(peer["token_set"])
                self.assertEqual(peer["name"], "OffGrid RV Hub")
                self.assertNotIn("token", peer)
                self.assertEqual(pending.get("request_id"), request["request_id"])
                # The request waits for a local person before a token exists.
                self.assertEqual(hub_sync.list_pairing_requests(hub_a), [])
                peers = hub_sync.list_peers(hub_b)
                self.assertEqual(len(peers), 1)
                self.assertNotIn("token", peers[0])
                fetched = hub_sync.fetch_peer_status(hub_b, peer["peer_id"])
                snapshot = fetched["snapshot"]
                self.assertEqual(snapshot["power"]["batteryPct"], 72)
                self.assertEqual(snapshot["alerts"][0]["title"], "Fresh water low")
                self.assertEqual(snapshot["source"], "local_file")
                encoded = json.dumps(snapshot)
                self.assertNotIn(str(root), encoded)
                self.assertNotIn("state.json", encoded)
                self.assertNotIn("notes", snapshot)
                self.assertNotIn("settings", snapshot)
                self.assertNotIn("do not share", encoded)
                self.assertIn("Notes, chats, guides, and learning progress", " ".join(snapshot["not_shared"]))
                combined = hub_sync.combined_status(hub_b)
                self.assertEqual(len(combined["peers"]), 2)
                self.assertTrue(all(row["ok"] for row in combined["peers"]))
                self.assertEqual(combined["alert_count"], 1)
                self.assertIn("local network only", combined["network"])
                text = "\n".join(hub_sync.format_status(combined))
                self.assertIn("What is NOT shared", text)
                self.assertIn("internet is down", text)
                self.assertIn("Shared alerts:", text)
            finally:
                hub_sync.stop_sync_server(handle)

    def test_waiting_request_times_out_without_approval(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            hub_a = root / "a"
            hub_b = root / "b"
            hub_a.mkdir()
            hub_b.mkdir()
            handle = hub_sync.start_sync_server(hub_a, bind_host="127.0.0.1", port=0)
            try:
                with self.assertRaises(hub_sync.SyncError) as caught:
                    hub_sync.join_hub(hub_b, handle["url"], handle["code"], wait_seconds=1.1)
                self.assertIn("not approved", str(caught.exception))
                self.assertEqual(hub_sync.list_peers(hub_b), [])
                requests = hub_sync.list_pairing_requests(hub_a)
                self.assertEqual(len(requests), 1)
                denied = hub_sync.approve_pairing(hub_a, requests[0]["request_id"], approve=False)
                self.assertFalse(denied["approved"])
                self.assertEqual(hub_sync.list_pairing_requests(hub_a), [])
            finally:
                hub_sync.stop_sync_server(handle)

    def test_wrong_code_and_repeated_guesses_are_rate_limited(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            hub_a = root / "a"
            hub_b = root / "b"
            hub_a.mkdir()
            hub_b.mkdir()
            handle = hub_sync.start_sync_server(hub_a, bind_host="127.0.0.1", port=0)
            try:
                with self.assertRaises(hub_sync.SyncError) as caught:
                    hub_sync.join_hub(hub_b, handle["url"], "0000-0000")
                self.assertIn("does not match", str(caught.exception))
                self.assertEqual(hub_sync.list_peers(hub_b), [])
                self.assertEqual(hub_sync.list_pairing_requests(hub_a), [])
                with self.assertRaises(hub_sync.SyncError) as caught:
                    hub_sync.join_hub(hub_b, handle["url"].replace("https://", "http://"), handle["code"])
                self.assertIn("https", str(caught.exception))
                with self.assertRaises(hub_sync.SyncError):
                    hub_sync.join_hub(hub_b, "https://example.com:8792", handle["code"])
                locked = False
                for _ in range(6):
                    try:
                        hub_sync.join_hub(hub_b, handle["url"], "1111-1111", wait_seconds=1)
                    except hub_sync.SyncError as exc:
                        if "too many" in str(exc).lower() or "locked" in str(exc).lower():
                            locked = True
                            break
                self.assertTrue(locked, "pairing guesses should hit a rate limit")
                self.assertEqual(hub_sync.list_pairing_requests(hub_a), [])
            finally:
                hub_sync.stop_sync_server(handle)

    def test_pairing_code_is_random_not_certificate_bound_and_can_rotate(self):
        with tempfile.TemporaryDirectory() as temp:
            info = hub_sync.pairing_info(temp, address="127.0.0.1")
            self.assertRegex(info["code"], r"^[0-9A-F]{4}-[0-9A-F]{4}$")
            self.assertEqual(len(info["cert_sha256"]), 64)
            self.assertNotEqual(info["code"].replace("-", ""), info["cert_sha256"][:8].upper())
            self.assertIn("https://127.0.0.1", info["url"])
            self.assertIn("same local network", info["note"])
            self.assertIn("not derived", info["note"])
            self.assertEqual(info["code"], hub_sync.pairing_info(temp, address="127.0.0.1")["code"])
            rotated = hub_sync.rotate_pairing_code(temp)
            self.assertNotEqual(rotated["code"], info["code"])

    def test_empty_pairing_token_never_authenticates(self):
        with tempfile.TemporaryDirectory() as temp:
            hub_a = Path(temp) / "hub-a"
            hub_a.mkdir()
            self._state(hub_a)
            handle = hub_sync.start_sync_server(hub_a, bind_host="127.0.0.1", port=0)
            try:
                peers = hub_sync._load_peers(hub_a)
                peers["peers"]["ghost"] = {
                    "hub_id": "ghost",
                    "name": "Ghost",
                    "url": "https://127.0.0.1:1",
                    "token": "",
                    "cert_sha256": "",
                }
                hub_sync._save_peers(hub_a, peers)
                for header in ("Bearer ", "Bearer", "Bearer not-a-real-token", "Bearer \u00e9", "Basic abc"):
                    conn = http.client.HTTPSConnection(
                        "127.0.0.1", handle["port"], timeout=5,
                        context=ssl._create_unverified_context(),
                    )
                    try:
                        conn.request("GET", "/hub-sync/status", headers={"authorization": header})
                        response = conn.getresponse()
                        response.read()
                        self.assertEqual(response.status, 401, header)
                    finally:
                        conn.close()
            finally:
                hub_sync.stop_sync_server(handle)

    def test_corrupt_peer_file_is_a_plain_error_over_https(self):
        with tempfile.TemporaryDirectory() as temp:
            hub_a = Path(temp) / "hub-a"
            hub_a.mkdir()
            handle = hub_sync.start_sync_server(hub_a, bind_host="127.0.0.1", port=0)
            try:
                sync = hub_a / ".offgrid" / "hub-sync"
                peers_file = sync / "peers.json"
                peers_file.write_text("{broken", encoding="utf-8")
                conn = http.client.HTTPSConnection(
                    "127.0.0.1", handle["port"], timeout=5,
                    context=ssl._create_unverified_context(),
                )
                try:
                    conn.request("GET", "/hub-sync/status", headers={"authorization": "Bearer any-token"})
                    response = conn.getresponse()
                    body = json.loads(response.read())
                    self.assertEqual(response.status, 500)
                    self.assertIn("left unchanged", body["error"])
                finally:
                    conn.close()
                self.assertEqual(peers_file.read_text(encoding="utf-8"), "{broken")
            finally:
                hub_sync.stop_sync_server(handle)

    def test_state_lock_allows_nested_calls_and_blocks_other_threads(self):
        with tempfile.TemporaryDirectory() as temp:
            done = threading.Event()
            result = {}
            with hub_sync._locked_state(temp):
                info = hub_sync.pairing_info(temp, address="127.0.0.1")
                self.assertRegex(info["code"], r"^[0-9A-F]{4}-[0-9A-F]{4}$")

                def worker():
                    try:
                        result["rotated"] = hub_sync.rotate_pairing_code(temp)
                    finally:
                        done.set()

                thread = threading.Thread(target=worker, daemon=True)
                thread.start()
                self.assertFalse(done.wait(0.2), "state lock must block another thread")
            self.assertTrue(done.wait(5))
            thread.join(5)
            self.assertRegex(result["rotated"]["code"], r"^[0-9A-F]{4}-[0-9A-F]{4}$")

    def test_unpair_and_revoke_stop_the_old_token(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            hub_a = root / "a"
            hub_b = root / "b"
            hub_a.mkdir()
            hub_b.mkdir()
            handle = hub_sync.start_sync_server(hub_a, bind_host="127.0.0.1", port=0)
            try:
                peer, _request, _pending = pair_hub(hub_a, hub_b, handle["url"], handle["code"])
                result = hub_sync.unpair_hub(hub_b, peer["peer_id"])
                self.assertTrue(result["remote_revoked"])
                self.assertEqual(hub_sync.list_peers(hub_b), [])
                self.assertEqual(hub_sync.list_peers(hub_a), [])
                peer2, _request2, _pending2 = pair_hub(hub_a, hub_b, handle["url"], handle["code"])
                self.assertTrue(hub_sync.fetch_peer_status(hub_b, peer2["peer_id"])["ok"])
                serving_peers = hub_sync.list_peers(hub_a)
                self.assertEqual(len(serving_peers), 1)
                revoked = hub_sync.revoke_peer(hub_a, serving_peers[0]["peer_id"])
                self.assertTrue(revoked["revoked"])
                self.assertEqual(hub_sync.list_peers(hub_a), [])
                with self.assertRaises(hub_sync.SyncError) as caught:
                    hub_sync.fetch_peer_status(hub_b, peer2["peer_id"])
                self.assertIn("no longer accepts", str(caught.exception))
            finally:
                hub_sync.stop_sync_server(handle)

    def test_sync_server_binds_without_reverse_dns_lookup(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch("socket.getfqdn", side_effect=AssertionError("reverse DNS lookup")):
                handle = hub_sync.start_sync_server(temp, bind_host="127.0.0.1", port=0)
            try:
                self.assertIsInstance(handle["server"], OffGridHTTPServer)
            finally:
                hub_sync.stop_sync_server(handle)

    def test_snapshot_marks_simulated_and_no_state(self):
        with tempfile.TemporaryDirectory() as temp:
            empty = hub_sync.shared_snapshot(temp)
            self.assertFalse(empty["state_available"])
            self.assertEqual(empty["source"], "unavailable")
            self.assertEqual(empty["alerts"], [])
            simulated = hub_sync.shared_snapshot(
                temp,
                state={"simulated": True, "alerts": [{"key": "battery-low", "severity": "warning", "title": "Battery low"}]},
            )
            self.assertTrue(simulated["simulated"])
            self.assertTrue(simulated["alerts"][0]["simulated"])

    def test_invalid_peer_port_and_corrupt_state_are_plain_errors(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(hub_sync.SyncError) as caught:
                hub_sync.join_hub(temp, "https://127.0.0.1:notaport", "ABCD-EF12")
            self.assertIn("invalid port", str(caught.exception))
        with tempfile.TemporaryDirectory() as temp:
            sync = Path(temp) / ".offgrid" / "hub-sync"
            sync.mkdir(parents=True)
            (sync / "peers.json").write_text("{broken", encoding="utf-8")
            with self.assertRaises(hub_sync.SyncError) as caught:
                hub_sync.list_peers(temp)
            self.assertIn("left unchanged", str(caught.exception))
            self.assertEqual((sync / "peers.json").read_text(encoding="utf-8"), "{broken")


if __name__ == "__main__":
    unittest.main()
