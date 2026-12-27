"""Two hubs pair by a short code on the local network with TLS and limited sharing."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from offgrid import hub_sync
from offgrid.http_servers import OffGridHTTPServer


class HubSyncTests(unittest.TestCase):
    def test_pair_fetch_status_and_plain_shared_list(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            hub_a = root / "hub-a"
            hub_b = root / "hub-b"
            hub_a.mkdir()
            hub_b.mkdir()
            state_dir = hub_a / "rv-hub" / "data"
            state_dir.mkdir(parents=True)
            (state_dir / "state.json").write_text(
                '{"simulated": false, "power": {"batteryPct": 72, "solarW": 90}, '
                '"water": {"freshPct": 61, "greyPct": 20, "blackPct": 12}, '
                '"notes": "private note", "settings": {"secret": "do not share"}, '
                '"alerts": [{"key": "fresh-low", "severity": "warning", "title": "Fresh water low", "detail": "10% remaining."}]}'
            )
            handle = hub_sync.start_sync_server(hub_a, bind_host="127.0.0.1", port=0)
            try:
                peer = hub_sync.join_hub(hub_b, handle["url"], handle["code"], name="Guest hub")
                self.assertTrue(peer["token_set"])
                self.assertEqual(peer["name"], "OffGrid RV Hub")
                self.assertNotIn("token", peer)
                peers = hub_sync.list_peers(hub_b)
                self.assertEqual(len(peers), 1)
                self.assertNotIn("token", peers[0])
                fetched = hub_sync.fetch_peer_status(hub_b, peer["peer_id"])
                snapshot = fetched["snapshot"]
                self.assertEqual(snapshot["power"]["batteryPct"], 72)
                self.assertEqual(snapshot["alerts"][0]["title"], "Fresh water low")
                self.assertNotIn("notes", snapshot)
                self.assertNotIn("settings", snapshot)
                self.assertNotIn("do not share", str(snapshot))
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

    def test_wrong_code_and_non_local_url_are_refused(self):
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
                with self.assertRaises(hub_sync.SyncError) as caught:
                    hub_sync.join_hub(hub_b, handle["url"].replace("https://", "http://"), handle["code"])
                self.assertIn("https", str(caught.exception))
                with self.assertRaises(hub_sync.SyncError):
                    hub_sync.join_hub(hub_b, "https://example.com:8792", handle["code"])
            finally:
                hub_sync.stop_sync_server(handle)

    def test_info_code_is_short_and_certificate_bound(self):
        with tempfile.TemporaryDirectory() as temp:
            info = hub_sync.pairing_info(temp, address="127.0.0.1")
            self.assertRegex(info["code"], r"^[0-9A-F]{4}-[0-9A-F]{4}$")
            self.assertEqual(len(info["cert_sha256"]), 64)
            self.assertIn("https://127.0.0.1", info["url"])
            self.assertIn("same local network", info["note"])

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
            self.assertEqual(empty["alerts"], [])
            simulated = hub_sync.shared_snapshot(
                temp,
                state={"simulated": True, "alerts": [{"key": "battery-low", "severity": "warning", "title": "Battery low"}]},
            )
            self.assertTrue(simulated["simulated"])
            self.assertTrue(simulated["alerts"][0]["simulated"])


if __name__ == "__main__":
    unittest.main()
