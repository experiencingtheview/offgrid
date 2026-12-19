import ipaddress
import socket
import unittest

from offgrid.wake_on_lan import (
    MAGIC_PACKET_SIZE,
    WakeError,
    broadcast_for,
    is_lan_target,
    magic_packet,
    normalize_mac,
    wake,
)

MAC = "aa:bb:cc:dd:ee:ff"
MAC_BYTES = bytes.fromhex("aabbccddeeff")


class FakeSocket:
    def __init__(self, *, send_errors=None, bind_error=None, create_error=None):
        self.send_errors = list(send_errors or [])
        self.bind_error = bind_error
        self.sent = []
        self.options = []
        self.bound = []
        self.timeouts = []
        self.closed = False
        self.create_error = create_error

    def settimeout(self, value):
        self.timeouts.append(value)

    def setsockopt(self, level, option, value):
        self.options.append((level, option, value))

    def bind(self, address):
        if self.bind_error is not None:
            raise self.bind_error
        self.bound.append(address)

    def sendto(self, packet, address):
        if self.send_errors:
            error = self.send_errors.pop(0)
            if error is not None:
                raise error
        self.sent.append((packet, address))
        return len(packet)

    def close(self):
        self.closed = True


class FakeFactory:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.sockets = []
        self.calls = []

    def __call__(self, family, kind):
        self.calls.append((family, kind))
        if self.kwargs.get("create_error") is not None:
            raise self.kwargs["create_error"]
        sock = FakeSocket(**self.kwargs)
        self.sockets.append(sock)
        return sock


class NormalizeMacTests(unittest.TestCase):
    def test_accepts_all_supported_spellings(self):
        for value in (
            "aa:bb:cc:dd:ee:ff",
            "AA:BB:CC:DD:EE:FF",
            "aa-bb-cc-dd-ee-ff",
            "aabb.ccdd.eeff",
            "aabbccddeeff",
            "  AABB.CCDD.EEFF  ",
        ):
            with self.subTest(value=value):
                self.assertEqual(normalize_mac(value), MAC)

    def test_accepts_unicast_locally_administered_mac(self):
        self.assertEqual(normalize_mac("02:00:00:00:00:01"), "02:00:00:00:00:01")

    def test_rejects_non_text(self):
        for value in (None, 123, b"aa:bb:cc:dd:ee:ff", ["aa:bb:cc:dd:ee:ff"]):
            with self.subTest(value=value):
                with self.assertRaises(WakeError):
                    normalize_mac(value)

    def test_rejects_non_ascii(self):
        with self.assertRaises(WakeError):
            normalize_mac("aa:bb:cc:dd:ee:ｆｆ")
        with self.assertRaises(WakeError):
            normalize_mac("ａａ:bb:cc:dd:ee:ff")

    def test_rejects_invalid_shape(self):
        for value in (
            "",
            "   ",
            "aa:bb:cc:dd:ee",
            "aa:bb:cc:dd:ee:ff:00",
            "aa:bb-cc:dd:ee:ff",
            "aa.bb.cc.dd.ee.ff",
            "aabbccddeefg",
            "aa:bb:cc:dd:ee:ff\n",
            "aa bb cc dd ee ff",
            "aa:bb:cc:dd:ee:ff extra",
        ):
            with self.subTest(value=value):
                with self.assertRaises(WakeError):
                    normalize_mac(value)

    def test_rejects_zero_broadcast_and_multicast(self):
        for value, message in (
            ("00:00:00:00:00:00", "all-zero"),
            ("ff:ff:ff:ff:ff:ff", "broadcast"),
            ("FF-FF-FF-FF-FF-FF", "broadcast"),
            ("ffff.ffff.ffff", "broadcast"),
            ("01:00:5e:00:00:01", "multicast"),
            ("33:33:00:00:00:01", "multicast"),
            ("030000000001", "multicast"),
        ):
            with self.subTest(value=value):
                with self.assertRaises(WakeError) as raised:
                    normalize_mac(value)
                self.assertIn(message, str(raised.exception).lower())


class MagicPacketTests(unittest.TestCase):
    def test_packet_is_six_ff_then_sixteen_mac_copies(self):
        packet = magic_packet(MAC)
        self.assertEqual(len(packet), MAGIC_PACKET_SIZE)
        self.assertEqual(len(packet), 102)
        self.assertEqual(packet[:6], b"\xff" * 6)
        for index in range(16):
            start = 6 + index * 6
            self.assertEqual(packet[start : start + 6], MAC_BYTES)

    def test_packet_accepts_other_mac_spellings(self):
        self.assertEqual(magic_packet("AABB.CCDD.EEFF"), magic_packet(MAC))

    def test_packet_rejects_bad_mac(self):
        with self.assertRaises(WakeError):
            magic_packet("ff:ff:ff:ff:ff:ff")


class LanTargetTests(unittest.TestCase):
    def test_accepts_private_loopback_link_local_and_limited_broadcast(self):
        for value in (
            "10.0.0.1",
            "10.255.255.255",
            "172.16.0.1",
            "172.31.255.255",
            "192.168.1.1",
            "192.168.1.255",
            "127.0.0.1",
            "127.255.255.255",
            "169.254.1.1",
            "169.254.255.255",
            "255.255.255.255",
            ipaddress.IPv4Address("192.168.1.20"),
            ipaddress.IPv4Interface("192.168.1.20/24"),
        ):
            with self.subTest(value=value):
                self.assertTrue(is_lan_target(value))

    def test_rejects_public_and_non_lan_ranges(self):
        for value in (
            "8.8.8.8",
            "1.1.1.1",
            "11.0.0.1",
            "172.15.255.255",
            "172.32.0.1",
            "192.169.0.1",
            "100.64.0.1",
            "192.0.2.1",
            "0.0.0.0",
            "224.0.0.1",
            "239.255.255.250",
            "240.0.0.1",
            "255.255.255.254",
        ):
            with self.subTest(value=value):
                self.assertFalse(is_lan_target(value))

    def test_rejects_metadata_addresses(self):
        for value in (
            "169.254.169.254",
            "169.254.170.2",
            "169.254.169.253",
            "100.100.100.200",
            "192.0.0.192",
        ):
            with self.subTest(value=value):
                self.assertFalse(is_lan_target(value))

    def test_rejects_names_ipv6_and_junk(self):
        for value in (
            "desk.local",
            "desktop",
            "localhost",
            "192.168.1.1:9",
            "192.168.1.1/24",
            "::1",
            "fe80::1",
            "http://192.168.1.1",
            "",
            "  ",
            None,
            123,
            b"192.168.1.1",
            "192.168.1.２",
        ):
            with self.subTest(value=value):
                self.assertFalse(is_lan_target(value))

    def test_whitespace_around_numeric_target_is_accepted(self):
        self.assertTrue(is_lan_target(" 192.168.1.20 "))


class BroadcastAddressTests(unittest.TestCase):
    def test_no_netmask_gives_limited_broadcast(self):
        self.assertEqual(broadcast_for("192.168.1.20"), "255.255.255.255")
        self.assertEqual(broadcast_for(ipaddress.IPv4Address("10.0.0.5")), "255.255.255.255")

    def test_prefix_as_int_or_digits_gives_subnet_broadcast(self):
        self.assertEqual(broadcast_for("192.168.1.20", 24), "192.168.1.255")
        self.assertEqual(broadcast_for("192.168.1.20", "24"), "192.168.1.255")
        self.assertEqual(broadcast_for("10.1.2.3", 8), "10.255.255.255")
        self.assertEqual(broadcast_for("172.16.5.4", 12), "172.31.255.255")
        self.assertEqual(broadcast_for("169.254.4.5", 16), "169.254.255.255")
        self.assertEqual(broadcast_for("127.0.0.1", 8), "127.255.255.255")

    def test_dotted_netmask_gives_subnet_broadcast(self):
        self.assertEqual(broadcast_for("192.168.1.20", "255.255.255.0"), "192.168.1.255")
        self.assertEqual(broadcast_for("10.0.0.5", "255.255.0.0"), "10.0.255.255")

    def test_embedded_prefix_or_interface_object(self):
        self.assertEqual(broadcast_for("192.168.1.20/24"), "192.168.1.255")
        self.assertEqual(broadcast_for("192.168.1.20/255.255.255.0"), "192.168.1.255")
        self.assertEqual(
            broadcast_for(ipaddress.IPv4Interface("192.168.1.20/24")), "192.168.1.255"
        )

    def test_rejects_public_or_metadata_base(self):
        for value, netmask in (
            ("8.8.8.8", 24),
            ("8.8.8.8", None),
            ("172.32.0.1", "255.255.255.0"),
            ("169.254.169.254", 16),
            ("100.100.100.200", 32),
            ("desk.local", 24),
            ("255.255.255.255", 24),
            ("", 24),
            (None, 24),
        ):
            with self.subTest(value=value, netmask=netmask):
                with self.assertRaises(WakeError):
                    broadcast_for(value, netmask)

    def test_rejects_public_derived_broadcast_or_invalid_masks(self):
        for value, netmask in (
            ("192.168.1.20", 7),
            ("172.16.1.20", 4),
            ("192.168.1.20", "255.0.0.0"),
            ("192.168.1.20", 33),
            ("192.168.1.20", -1),
            ("192.168.1.20", "255.255.0.255"),
            ("192.168.1.20", "not-a-mask"),
            ("192.168.1.20", True),
            ("192.168.1.20", 1.5),
        ):
            with self.subTest(value=value, netmask=netmask):
                with self.assertRaises(WakeError):
                    broadcast_for(value, netmask)

    def test_rejects_specifying_network_twice(self):
        with self.assertRaises(WakeError):
            broadcast_for("192.168.1.20/24", 24)
        with self.assertRaises(WakeError):
            broadcast_for(ipaddress.IPv4Interface("192.168.1.20/24"), 24)


class WakeTests(unittest.TestCase):
    def test_broadcast_wake_sends_magic_packet_repeatedly(self):
        factory = FakeFactory()
        sleeps = []
        result = wake(
            "AA-BB-CC-DD-EE-FF",
            broadcast="192.168.1.255",
            port=9,
            timeout=2.0,
            sock_factory=factory,
            repeats=3,
            interval=0.25,
            sleep=sleeps.append,
        )
        self.assertEqual(
            result,
            {
                "ok": True,
                "mac": MAC,
                "target": "192.168.1.255",
                "port": 9,
                "sent": 3,
                "repeats": 3,
            },
        )
        self.assertEqual(factory.calls, [(socket.AF_INET, socket.SOCK_DGRAM)])
        sock = factory.sockets[0]
        self.assertEqual(sock.timeouts, [2.0])
        self.assertIn((socket.SOL_SOCKET, socket.SO_BROADCAST, 1), sock.options)
        self.assertEqual(len(sock.sent), 3)
        for packet, address in sock.sent:
            self.assertEqual(packet, magic_packet(MAC))
            self.assertEqual(address, ("192.168.1.255", 9))
        self.assertEqual(sleeps, [0.25, 0.25])
        self.assertTrue(sock.closed)
        self.assertNotIn("error", result)

    def test_limited_broadcast_unicast_and_bind(self):
        factory = FakeFactory()
        result = wake(
            MAC,
            broadcast="255.255.255.255",
            port=7,
            bind_address="192.168.1.20",
            sock_factory=factory,
            repeats=2,
            interval=0,
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["sent"], 2)
        sock = factory.sockets[0]
        self.assertEqual(sock.bound, [("192.168.1.20", 0)])
        self.assertEqual(sock.sent[0][1], ("255.255.255.255", 7))

        unicast_factory = FakeFactory()
        unicast = wake(
            MAC,
            broadcast="192.168.1.50",
            sock_factory=unicast_factory,
            repeats=1,
            interval=0,
        )
        self.assertTrue(unicast["ok"])
        self.assertEqual(unicast_factory.sockets[0].sent[0][1], ("192.168.1.50", 9))

    def test_wildcard_bind_is_allowed(self):
        factory = FakeFactory()
        result = wake(
            MAC,
            bind_address="0.0.0.0",
            sock_factory=factory,
            repeats=1,
            interval=0,
        )
        self.assertTrue(result["ok"])
        self.assertEqual(factory.sockets[0].bound, [("0.0.0.0", 0)])

    def test_bad_arguments_raise_before_opening_socket(self):
        factory = FakeFactory()
        cases = (
            {"mac": "not-a-mac"},
            {"mac": "ff:ff:ff:ff:ff:ff"},
            {"mac": MAC, "broadcast": "8.8.8.8"},
            {"mac": MAC, "broadcast": "169.254.169.254"},
            {"mac": MAC, "broadcast": "desk.local"},
            {"mac": MAC, "broadcast": "desktop"},
            {"mac": MAC, "broadcast": "192.168.1.1:9"},
            {"mac": MAC, "port": 0},
            {"mac": MAC, "port": 65536},
            {"mac": MAC, "port": True},
            {"mac": MAC, "port": "9"},
            {"mac": MAC, "repeats": 0},
            {"mac": MAC, "repeats": 11},
            {"mac": MAC, "repeats": True},
            {"mac": MAC, "timeout": 0},
            {"mac": MAC, "timeout": -1},
            {"mac": MAC, "timeout": float("inf")},
            {"mac": MAC, "timeout": float("nan")},
            {"mac": MAC, "interval": -0.1},
            {"mac": MAC, "interval": float("inf")},
            {"mac": MAC, "bind_address": "8.8.8.8"},
            {"mac": MAC, "bind_address": "169.254.169.254"},
            {"mac": MAC, "bind_address": "desk.local"},
            {"mac": MAC, "bind_address": "::1"},
        )
        for overrides in cases:
            with self.subTest(overrides=overrides):
                kwargs = {
                    "mac": MAC,
                    "broadcast": "192.168.1.255",
                    "port": 9,
                    "bind_address": "",
                    "timeout": 1.0,
                    "sock_factory": factory,
                    "repeats": 1,
                    "interval": 0,
                }
                kwargs.update(overrides)
                with self.assertRaises(WakeError):
                    wake(**kwargs)
        self.assertEqual(factory.calls, [])

    def test_socket_creation_failure_returns_report(self):
        factory = FakeFactory(create_error=OSError(97, "Address family not supported"))
        result = wake(MAC, sock_factory=factory, repeats=2, interval=0)
        self.assertFalse(result["ok"])
        self.assertEqual(result["sent"], 0)
        self.assertEqual(result["repeats"], 2)
        self.assertIn("socket failed", result["error"])
        self.assertIn("Address family not supported", result["error"])

    def test_unreachable_network_on_first_send_returns_report(self):
        factory = FakeFactory(send_errors=[OSError(101, "Network is unreachable")])
        result = wake(MAC, sock_factory=factory, repeats=3, interval=0)
        self.assertFalse(result["ok"])
        self.assertEqual(result["sent"], 0)
        self.assertIn("send failed", result["error"])
        self.assertIn("Network is unreachable", result["error"])
        self.assertTrue(factory.sockets[0].closed)

    def test_send_failure_after_one_packet_reports_partial_count(self):
        factory = FakeFactory(
            send_errors=[None, OSError(113, "No route to host"), None]
        )
        result = wake(MAC, sock_factory=factory, repeats=3, interval=0)
        self.assertFalse(result["ok"])
        self.assertEqual(result["sent"], 1)
        self.assertEqual(result["repeats"], 3)
        self.assertIn("send failed", result["error"])
        self.assertEqual(len(factory.sockets[0].sent), 1)
        self.assertTrue(factory.sockets[0].closed)

    def test_bind_failure_returns_report_and_closes_socket(self):
        factory = FakeFactory(bind_error=OSError(99, "Cannot assign requested address"))
        result = wake(
            MAC,
            bind_address="192.168.1.20",
            sock_factory=factory,
            repeats=2,
            interval=0,
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["sent"], 0)
        self.assertIn("socket setup failed", result["error"])
        self.assertIn("Cannot assign requested address", result["error"])
        self.assertTrue(factory.sockets[0].closed)

    def test_settimeout_failure_returns_report(self):
        class TimeoutFailSocket(FakeSocket):
            def settimeout(self, value):
                raise OSError(22, "Invalid argument")

        class Factory:
            def __init__(self):
                self.sock = TimeoutFailSocket()

            def __call__(self, family, kind):
                return self.sock

        factory = Factory()
        result = wake(MAC, sock_factory=factory, repeats=1, interval=0)
        self.assertFalse(result["ok"])
        self.assertIn("socket setup failed", result["error"])
        self.assertTrue(factory.sock.closed)

    def test_no_real_socket_when_fake_is_used(self):
        # This confirms the injection point is the only network access path.
        calls = []

        class Sock(FakeSocket):
            def __init__(self, *args):
                super().__init__()
                calls.append(args)

        result = wake(MAC, sock_factory=Sock, repeats=1, interval=0)
        self.assertTrue(result["ok"])
        self.assertEqual(calls, [(socket.AF_INET, socket.SOCK_DGRAM)])
        self.assertEqual(result["sent"], 1)


if __name__ == "__main__":
    unittest.main()
