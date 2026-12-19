"""Wake-on-LAN fields and peer wake calls in the fleet registry."""

import json
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from offgrid import wake_on_lan
from offgrid.config import Config
from offgrid.fleet import Fleet, FleetError, Peer


MAC = "aa:bb:cc:dd:ee:ff"


class FakeSocket:
    def __init__(self):
        self.timeout = None
        self.options = []
        self.sent = []
        self.closed = False

    def settimeout(self, value):
        self.timeout = value

    def setsockopt(self, *args):
        self.options.append(args)

    def sendto(self, data, address):
        self.sent.append((data, address))
        return len(data)

    def close(self):
        self.closed = True


class PeerMacTests(unittest.TestCase):
    def test_mac_is_normalized_and_round_trips(self):
        peer = Peer(
            name="desk",
            url="http://192.168.1.20:8776",
            token="secret",
            mac="AA-BB-CC-DD-EE-FF",
        )
        self.assertEqual(peer.mac, MAC)
        data = peer.as_dict()
        self.assertEqual(data["mac"], MAC)
        again = Peer.from_dict(data)
        self.assertEqual(again.mac, MAC)
        self.assertEqual(again.token, "secret")

    def test_missing_mac_in_old_registry_is_empty(self):
        peer = Peer.from_dict(
            {"name": "desk", "url": "http://192.168.1.20:8776", "token": "t"}
        )
        self.assertEqual(peer.mac, "")
        self.assertEqual(Peer.from_dict(peer.as_dict()).mac, "")

    def test_invalid_mac_is_rejected_with_fleet_error(self):
        for value in ("not-a-mac", "ff:ff:ff:ff:ff:ff", "01:00:5e:00:00:01", "00:00:00:00:00:00"):
            with self.subTest(value=value):
                with self.assertRaises(FleetError):
                    Peer(name="desk", url="http://192.168.1.20:8776", mac=value)
                with self.assertRaises(FleetError):
                    Peer.from_dict(
                        {
                            "name": "desk",
                            "url": "http://192.168.1.20:8776",
                            "mac": value,
                        }
                    )


class FleetWakeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config = Config(workspace=str(self.root), color=False, verbose=0)
        self.fleet = Fleet(self.config).load()

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_and_set_mac_persist(self):
        peer = self.fleet.add(
            "desk", "http://192.168.1.20:8776", token="shared", mac="AA:BB:CC:DD:EE:FF"
        )
        self.assertEqual(peer.mac, MAC)
        self.fleet.set_mac("DESK", "12-22-33-44-55-66")
        self.assertEqual(peer.mac, "12:22:33:44:55:66")

        saved = json.loads(self.fleet.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["peers"][0]["mac"], "12:22:33:44:55:66")
        again = Fleet(self.config).load()
        self.assertEqual(again.peers[0].mac, "12:22:33:44:55:66")
        self.assertEqual(again.peers[0].token, "shared")

    def test_set_mac_rejects_unknown_peer_and_bad_mac(self):
        self.fleet.add("desk", "http://192.168.1.20:8776")
        with self.assertRaises(FleetError):
            self.fleet.set_mac("ghost", MAC)
        with self.assertRaises(FleetError):
            self.fleet.set_mac("desk", "ff:ff:ff:ff:ff:ff")
        self.assertEqual(Fleet(self.config).load().peers[0].mac, "")

    def test_set_mac_refuses_ambiguous_case_insensitive_matches(self):
        self.fleet.register(Peer(name="desk", url="http://192.168.1.20:8776"))
        self.fleet.register(Peer(name="Desk", url="http://192.168.1.21:8776"))
        with self.assertRaises(FleetError):
            self.fleet.set_mac("dEsK", MAC)
        self.assertEqual(self.fleet.set_mac("Desk", MAC).name, "Desk")

    def test_wake_peer_sends_magic_packet_to_limited_broadcast(self):
        self.fleet.add(
            "desk", "http://192.168.1.20:8776", token="shared", mac=MAC
        )
        fake = FakeSocket()
        result = self.fleet.wake_peer(
            "DESK",
            repeats=2,
            interval=0,
            timeout=0.5,
            sock_factory=lambda *args: fake,
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["name"], "desk")
        self.assertEqual(result["mac"], MAC)
        self.assertEqual(result["target"], "255.255.255.255")
        self.assertEqual(result["port"], 9)
        self.assertEqual(result["sent"], 2)
        self.assertEqual(result["repeats"], 2)
        self.assertNotIn("shared", json.dumps(result))
        self.assertNotIn("token", result)
        self.assertEqual(len(fake.sent), 2)
        self.assertEqual(fake.sent[0][1], ("255.255.255.255", 9))
        self.assertEqual(fake.sent[0][0], wake_on_lan.magic_packet(MAC))
        self.assertEqual(len(fake.sent[0][0]), 102)
        self.assertIn((socket.SOL_SOCKET, socket.SO_BROADCAST, 1), fake.options)
        self.assertTrue(fake.closed)

    def test_wake_peer_uses_explicit_private_broadcast(self):
        self.fleet.add("desk", "http://192.168.1.20:8776", mac=MAC)
        fake = FakeSocket()
        result = self.fleet.wake_peer(
            "desk",
            broadcast="192.168.1.255",
            port=7,
            repeats=1,
            sock_factory=lambda *args: fake,
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["target"], "192.168.1.255")
        self.assertEqual(fake.sent[0][1], ("192.168.1.255", 7))

    def test_wake_peer_refuses_public_target_without_sending(self):
        self.fleet.add("desk", "http://192.168.1.20:8776", mac=MAC)
        fake = FakeSocket()
        with self.assertRaises(FleetError):
            self.fleet.wake_peer(
                "desk", broadcast="8.8.8.8", sock_factory=lambda *args: fake
            )
        self.assertEqual(fake.sent, [])

    def test_wake_peer_requires_known_peer_and_saved_mac(self):
        with self.assertRaises(FleetError):
            self.fleet.wake_peer("ghost")
        self.fleet.add("desk", "http://192.168.1.20:8776")
        with self.assertRaises(FleetError):
            self.fleet.wake_peer("desk")

    def test_wake_peer_reports_socket_failure_without_raising(self):
        self.fleet.add("desk", "http://192.168.1.20:8776", mac=MAC)

        class BrokenSocket(FakeSocket):
            def sendto(self, data, address):
                raise OSError("network is unreachable")

        broken = BrokenSocket()
        result = self.fleet.wake_peer(
            "desk", sock_factory=lambda *args: broken, repeats=1
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["sent"], 0)
        self.assertIn("send failed", result["error"])
        self.assertTrue(broken.closed)

    def test_wake_peer_wraps_wake_errors_as_fleet_error(self):
        self.fleet.add("desk", "http://192.168.1.20:8776", mac=MAC)
        with mock.patch.object(
            wake_on_lan, "wake", side_effect=wake_on_lan.WakeError("bad target")
        ):
            with self.assertRaises(FleetError):
                self.fleet.wake_peer("desk")

    def test_wake_peer_refreshes_registry_before_lookup(self):
        other = Fleet(self.config).load()
        other.add("laptop", "http://192.168.1.30:8776", mac=MAC)
        fake = FakeSocket()
        result = self.fleet.wake_peer(
            "laptop", repeats=1, interval=0, sock_factory=lambda *args: fake
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["name"], "laptop")


if __name__ == "__main__":
    unittest.main()
