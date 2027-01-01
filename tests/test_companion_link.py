"""Companion link tests: pairing, tunnel, sealed relay, reconnect and audit."""

from __future__ import annotations

import base64
import hashlib
import json
import socket
import tempfile
import unittest
from pathlib import Path

from offgrid.companion_link import (
    CompanionLink,
    CompanionLinkError,
    MAX_ACK_BYTES,
    MAX_ALERT_BYTES,
    MAX_MESSAGE_BYTES,
    MAX_REPORT_BYTES,
    PAIR_PREFIX,
    PAIR_TTL,
    PERSONAL_PHONE_POLICY,
    PERSISTENT_KEEPALIVE,
    TUNNEL_SUBNET,
    _chacha20_block,
    _chacha20_xor,
    b64d,
    b64e,
    derive_shared_key,
    generate_keypair,
    open_sealed,
    parse_pairing_qr,
    refuses_personal_phone_action,
    seal,
    x25519,
    x25519_public,
)
from offgrid.companion_relay import (
    MAX_ENVELOPE_BYTES,
    RelayClient,
    RelayClientError,
    RelayServer,
    validate_relay_url,
)

ROOT = Path(__file__).resolve().parents[1]
PHONE_DIR = ROOT / "offgrid" / "web" / "phone"


def _free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class CryptoTests(unittest.TestCase):
    def test_phone_js_crypto_matches_python_vectors(self) -> None:
        import shutil
        import subprocess

        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        result = subprocess.run(
            [node, str(ROOT / "tests" / "companion_link_crypto.mjs")],
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        self.assertIn("COMPANION_LINK_CRYPTO_OK", result.stdout)

    def test_x25519_matches_rfc7748_vectors(self) -> None:
        vectors = (
            (
                "a546e36bf0527c9d3b16154b82465edd62144c0ac1fc5a18506a2244ba449ac4",
                "e6db6867583030db3594c1a424b15f7c726624ec26b3353b10a903a6d0ab1c4c",
                "c3da55379de9c6908e94ea4df28d084f32eccf03491c71f754b4075577a28552",
            ),
            (
                "4b66e9d4d1b4673c5ad22691957d6af5c11b6421e0ea01d42ca4169e7918ba0d",
                "e5210f12786811d3f4b7959d0538ae2c31dbe7106fc03c3efc4cd549c715a493",
                "95cbde9476e8907d7aade45cb4b873f88b595a68799fa152e6f8f7647aac7957",
            ),
        )
        for scalar, u_coordinate, expected in vectors:
            with self.subTest(scalar=scalar[:8]):
                result = x25519(bytes.fromhex(scalar), bytes.fromhex(u_coordinate))
                self.assertEqual(result.hex(), expected)

    def test_x25519_base_point_and_shared_secret(self) -> None:
        alice = bytes.fromhex(
            "77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a"
        )
        bob = bytes.fromhex(
            "5dab087e624a8a4b79e17f8b83800ee66f3bb1292618b6fd1c2f8b27ff88e0eb"
        )
        self.assertEqual(
            x25519_public(alice).hex(),
            "8520f0098930a754748b7ddcb43ef75a0dbf3a0d26381af4eba4a98eaa9b4e6a",
        )
        self.assertEqual(
            x25519_public(bob).hex(),
            "de9edb7d7b7dc1b4d35b61c2ece435373f8343c85b78674dadfc7e146f882b4f",
        )
        shared = bytes.fromhex(
            "4a5d9d5ba4ce2de1728e3bf480350f25e07e21c947d19e3376f09b3c1e161742"
        )
        self.assertEqual(x25519(alice, x25519_public(bob)), shared)
        self.assertEqual(x25519(bob, x25519_public(alice)), shared)
        private_key, public_key = generate_keypair()
        self.assertEqual(len(private_key), 32)
        self.assertEqual(len(public_key), 32)

    def test_chacha20_matches_rfc8439_block_vector(self) -> None:
        key = bytes(range(32))
        nonce = bytes.fromhex("000000090000004a00000000")
        block = _chacha20_block(key, 1, nonce)
        self.assertEqual(
            block.hex(),
            "10f1e7e4d13b5915500fdd1fa32071c4c7d1f4c733c068030422aa9ac3d46c4e"
            "d2826446079faa0914c2d705d98b02a2b5129cd1de164eb9cbd083e8a2503c4e",
        )

    def test_chacha20_matches_rfc8439_encryption_vector(self) -> None:
        key = bytes(range(32))
        nonce = bytes.fromhex("000000000000004a00000000")
        plaintext = (
            b"Ladies and Gentlemen of the class of '99: If I could offer you "
            b"only one tip for the future, sunscreen would be it."
        )
        expected = bytes.fromhex(
            "6e2e359a2568f98041ba0728dd0d6981e97e7aec1d4360c20a27afccfd9fae0b"
            "f91b65c5524733ab8f593dabcd62b3571639d624e65152ab8f530c359f0861d8"
            "07ca0dbf500d6a6156a38e088a22b65e52bc514d16ccf806818ce91ab7793736"
            "5af90bbf74a35be6b40b8eedf2785e42874d"
        )
        self.assertEqual(_chacha20_xor(key, nonce, plaintext), expected)

    def test_seal_round_trip_and_tamper_detection(self) -> None:
        shared_key = derive_shared_key(bytes(range(32)), "pair-1")
        self.assertEqual(len(shared_key), 32)
        aad = b"offgrid-relay:mailbox-1"
        plaintext = b'{"kind":"alert","title":"Porch hot"}'
        token = seal(shared_key, plaintext, aad)
        self.assertEqual(len(token), 48 + len(plaintext))
        self.assertEqual(open_sealed(shared_key, token, aad), plaintext)
        self.assertNotEqual(seal(shared_key, plaintext, aad), token)
        other_key = derive_shared_key(bytes(range(1, 33)), "pair-1")
        with self.assertRaises(CompanionLinkError):
            open_sealed(other_key, token, aad)
        with self.assertRaises(CompanionLinkError):
            open_sealed(shared_key, token, b"offgrid-relay:other")
        changed = bytearray(token)
        changed[-1] ^= 0x01
        with self.assertRaises(CompanionLinkError):
            open_sealed(shared_key, bytes(changed), aad)
        with self.assertRaises(CompanionLinkError):
            open_sealed(shared_key, token[:20], aad)


class TunnelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.link = CompanionLink(self.root, clock=lambda: 1_800_000_000.0)

    def test_tunnel_is_cgnat_safe_outbound_only_and_split_tunnel(self) -> None:
        result = self.link.configure_tunnel(
            "relay.example.net:51820", lan_cidrs=["192.168.1.0/24"]
        )
        tunnel = result["tunnel"]
        self.assertTrue(tunnel["configured"])
        self.assertTrue(tunnel["cgnat_safe"])
        self.assertTrue(tunnel["outbound_only"])
        self.assertFalse(tunnel["port_forwarding_required"])
        self.assertTrue(tunnel["split_tunnel"])
        self.assertEqual(tunnel["persistent_keepalive"], PERSISTENT_KEEPALIVE)
        self.assertEqual(tunnel["relay_endpoint"], "relay.example.net:51820")
        self.assertEqual(
            tunnel["phone_allowed_ips"], [TUNNEL_SUBNET, "192.168.1.0/24"]
        )
        self.assertEqual(tunnel["hub_allowed_ips"], ["10.77.0.3/32"])
        self.assertTrue(result["phone_qr_svg"].startswith("<svg"))

        configs = self.link.tunnel_configs()
        hub, phone, relay = configs["hub"], configs["phone"], configs["relay"]
        self.assertNotIn("ListenPort", hub)
        for text in (hub, phone, relay):
            self.assertNotIn("0.0.0.0/0", text)
            self.assertNotIn("::/0", text)
        self.assertIn("PersistentKeepalive = 25", hub)
        self.assertIn("PersistentKeepalive = 25", phone)
        self.assertIn("Endpoint = relay.example.net:51820", hub)
        self.assertIn("Endpoint = relay.example.net:51820", phone)
        self.assertIn("AllowedIPs = 10.77.0.3/32", hub)
        self.assertIn("AllowedIPs = 10.77.0.0/24, 192.168.1.0/24", phone)
        self.assertIn("ListenPort = 51820", relay)
        self.assertIn("AllowedIPs = 10.77.0.2/32", relay)
        self.assertIn("AllowedIPs = 10.77.0.3/32", relay)
        for name in ("hub", "phone", "relay"):
            self.assertTrue(
                (self.root / ".offgrid" / "companion-link" / f"{name}.conf").is_file()
            )

        snapshot_text = json.dumps(self.link.snapshot())
        keys_raw = (
            self.root / ".offgrid" / "companion-link" / "keys.json"
        ).read_text(encoding="utf-8")
        keys = json.loads(keys_raw)
        for private_name, own_config in (
            ("hub_private", "hub"),
            ("phone_private", "phone"),
            ("relay_private", "relay"),
        ):
            private_value = keys["tunnel"][private_name]
            self.assertNotIn(private_value, snapshot_text)
            for name, text in configs.items():
                if name != own_config:
                    self.assertNotIn(private_value, text)
        # The hub and relay keys complete a real X25519 handshake both ways.
        private = {key: b64d(value) for key, value in keys["tunnel"].items()}
        hub_shared = x25519(private["hub_private"], x25519_public(private["relay_private"]))
        relay_shared = x25519(private["relay_private"], x25519_public(private["hub_private"]))
        self.assertEqual(hub_shared, relay_shared)

    def test_tunnel_refuses_whole_internet_public_and_local_routes(self) -> None:
        for bad in (
            ["0.0.0.0/0"],
            ["8.8.8.0/24"],
            ["127.0.0.0/8"],
            ["169.254.0.0/16"],
            ["10.77.0.0/24"],
            ["fd00::/8"],
            [],
            "192.168.1.0/24",
            ["192.168.1.0/24"] * 9,
            ["not-a-subnet"],
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(CompanionLinkError):
                    self.link.configure_tunnel(
                        "relay.example.net:51820", lan_cidrs=bad
                    )
        self.assertFalse(self.link.snapshot()["tunnel"]["configured"])

    def test_relay_endpoint_needs_public_host_unless_test_flag(self) -> None:
        for relay in (
            "192.168.1.50:51820",
            "10.0.0.5:51820",
            "172.16.4.4:51820",
            "127.0.0.1:51820",
            "localhost:51820",
            "relay.local:51820",
            "relay:51820",
        ):
            with self.subTest(relay=relay):
                with self.assertRaises(CompanionLinkError):
                    self.link.configure_tunnel(relay)
        result = self.link.configure_tunnel("127.0.0.1:51820", allow_private=True)
        self.assertTrue(result["tunnel"]["configured"])
        self.assertIn("Endpoint = 127.0.0.1:51820", self.link.tunnel_configs()["hub"])
        for bad in (
            "",
            "relay.example.net",
            "relay.example.net:0",
            "relay.example.net:70000",
            "relay.example.net:abc",
            "https://relay.example.net:51820",
            "user@relay.example.net:51820",
            "relay.example.net:51820/path",
            "bad host.example.net:51820",
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(CompanionLinkError):
                    self.link.configure_tunnel(bad)

    def test_tunnel_configs_require_setup(self) -> None:
        with self.assertRaises(CompanionLinkError):
            self.link.tunnel_configs()

    def test_tampered_state_with_unsafe_routes_is_dropped(self) -> None:
        import json

        self.link.configure_tunnel(
            "relay.example.net:51820", lan_cidrs=["192.168.1.0/24"]
        )
        state_path = self.root / ".offgrid" / "companion-link.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["tunnel"]["lan_cidrs"] = [
            "127.0.0.0/8",
            "10.77.0.0/24",
            "169.254.0.0/16",
        ]
        state_path.write_text(json.dumps(state), encoding="utf-8")
        snapshot = self.link.snapshot()
        self.assertFalse(snapshot["tunnel"]["configured"])
        self.assertEqual(snapshot["tunnel"]["lan_cidrs"], [])
        with self.assertRaises(CompanionLinkError):
            self.link.tunnel_configs()

        self.link.configure_tunnel(
            "relay.example.net:51820", lan_cidrs=["192.168.1.0/24"]
        )
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["tunnel"]["relay_port"] = 51999
        state_path.write_text(json.dumps(state), encoding="utf-8")
        self.assertFalse(self.link.snapshot()["tunnel"]["configured"])
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["tunnel"]["configured"] = True
        state["tunnel"]["relay_endpoint"] = "relay.example.net:51999"
        state["tunnel"]["relay_port"] = 51999
        state["tunnel"]["lan_cidrs"] = ["192.168.1.0/24"]
        state_path.write_text(json.dumps(state), encoding="utf-8")
        self.assertTrue(self.link.snapshot()["tunnel"]["configured"])


class PairingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.now = 1_800_000_000.0
        self.link = CompanionLink(self.root, clock=lambda: self.now)

    def _pair(self, **kwargs):
        pairing = self.link.create_pairing(**kwargs)
        payload = parse_pairing_qr(pairing["qr_text"])
        phone_private, phone_public = generate_keypair()
        claim = self.link.claim_pairing(
            payload["code"], b64e(phone_public), "Zach personal phone"
        )
        phone_key = derive_shared_key(
            x25519(phone_private, b64d(claim["hub_public_key"])),
            payload["pair_id"],
        )
        return pairing, payload, phone_private, phone_public, claim, phone_key

    def test_pairing_qr_claim_derives_same_key_and_hides_secrets(self) -> None:
        pairing = self.link.create_pairing()
        self.assertTrue(pairing["qr_text"].startswith(PAIR_PREFIX))
        self.assertTrue(pairing["qr_svg"].startswith("<svg"))
        self.assertLessEqual(pairing["expires_in"], PAIR_TTL)
        self.assertGreater(pairing["expires_in"], 0)
        payload = parse_pairing_qr(pairing["qr_text"])
        self.assertEqual(payload["code"], pairing["code"])
        self.assertEqual(payload["hub"], pairing["hub_public_key"])
        self.assertEqual(payload["pair_id"], pairing["pair_id"])

        phone_private, phone_public = generate_keypair()
        claim = self.link.claim_pairing(
            payload["code"], b64e(phone_public), "Zach personal phone"
        )
        self.assertTrue(claim["ok"])
        self.assertEqual(claim["label"], "Zach personal phone")
        self.assertNotIn("shared_key", claim)
        self.assertNotIn("push_key", claim)
        self.assertEqual(claim["hub_public_key"], pairing["hub_public_key"])
        hub_public = b64d(claim["hub_public_key"])
        phone_key = derive_shared_key(
            x25519(phone_private, hub_public), payload["pair_id"]
        )

        self.assertTrue(self.link.snapshot()["paired"])
        queued = self.link.queue_alert(
            {
                "id": "alert-1",
                "level": "warning",
                "title": "Porch sensor hot",
                "body": "No reading came back.",
                "created_at": "2026-01-01T00:00:00Z",
            }
        )
        self.assertFalse(queued["duplicate"])
        box = json.loads(
            (self.root / ".offgrid" / "companion-relay-outbox.json").read_text(
                encoding="utf-8"
            )
        )
        row = box["rows"][-1]
        opened = open_sealed(
            phone_key,
            b64d(row["data"]),
            b"offgrid-relay:" + claim["mailbox"].encode("utf-8"),
        )
        payload_data = json.loads(opened.decode("utf-8"))
        self.assertEqual(payload_data["kind"], "alert")
        self.assertEqual(payload_data["title"], "Porch sensor hot")
        self.assertEqual(payload_data["body"], "No reading came back.")

        snapshot_text = json.dumps(self.link.snapshot())
        keys = json.loads(
            (self.root / ".offgrid" / "companion-link" / "keys.json").read_text(
                encoding="utf-8"
            )
        )
        for secret in (
            claim["pull_key"],
            keys["pairing"]["push_key"],
            keys["pairing"]["shared_key"],
            keys["pairing"]["pull_key"],
        ):
            self.assertNotIn(secret, snapshot_text)
        state_text = (self.root / ".offgrid" / "companion-link.json").read_text(
            encoding="utf-8"
        )
        self.assertNotIn(pairing["code"], state_text)
        self.assertNotIn(claim["pull_key"], state_text)
        self.assertNotIn(pairing["code"], json.dumps(keys))

    def test_pairing_code_is_single_use_and_expires(self) -> None:
        pairing = self.link.create_pairing()
        _, phone_public = generate_keypair()
        self.link.claim_pairing(pairing["code"], b64e(phone_public))
        with self.assertRaises(CompanionLinkError) as caught:
            self.link.claim_pairing(pairing["code"], b64e(phone_public))
        self.assertIn("already used", str(caught.exception))

        second = self.link.create_pairing()
        self.now += PAIR_TTL + 5
        with self.assertRaises(CompanionLinkError) as caught:
            self.link.claim_pairing(second["code"], b64e(phone_public))
        self.assertIn("expired", str(caught.exception))

    def test_wrong_code_does_not_pair_and_keeps_code_valid(self) -> None:
        pairing = self.link.create_pairing()
        _, phone_public = generate_keypair()
        with self.assertRaises(CompanionLinkError) as caught:
            self.link.claim_pairing("not-the-code", b64e(phone_public))
        self.assertIn("not valid", str(caught.exception))
        self.assertFalse(self.link.snapshot()["paired"])
        self.link.claim_pairing(pairing["code"], b64e(phone_public))
        self.assertTrue(self.link.snapshot()["paired"])

    def test_pairing_rejects_bad_keys_and_damaged_qr(self) -> None:
        pairing = self.link.create_pairing()
        with self.assertRaises(CompanionLinkError):
            self.link.claim_pairing(pairing["code"], b64e(b"short"))
        with self.assertRaises(CompanionLinkError):
            self.link.claim_pairing(pairing["code"], b64e(b"\x00" * 32))
        for bad in ("not-a-code", PAIR_PREFIX + "!!!", PAIR_PREFIX + b64e(b"{}")):
            with self.subTest(bad=bad):
                with self.assertRaises(CompanionLinkError):
                    parse_pairing_qr(bad)
        with self.assertRaises(CompanionLinkError):
            self.link.queue_alert({"id": "alert-1", "title": "No pairing yet"})
        with self.assertRaises(CompanionLinkError):
            self.link.claim_pairing("", b64e(generate_keypair()[1]))


class RelayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "hub"
        self.root.mkdir(parents=True, exist_ok=True)
        self.store_path = Path(self.temp.name) / "relay-store.json"
        self.server = RelayServer(host="127.0.0.1", port=0, path=self.store_path)
        self.server.start()
        self.addCleanup(self.server.stop)
        self.endpoint = self.server.url_base
        self.now = 1_800_000_000.0
        self.link = CompanionLink(self.root, clock=lambda: self.now)

    def _paired(self, *, relay_url: bool = True):
        self.link.configure_tunnel("127.0.0.1:51820", allow_private=True)
        if relay_url:
            self.link.set_relay_url(self.endpoint)
        pairing = self.link.create_pairing()
        phone_private, phone_public = generate_keypair()
        claim = self.link.claim_pairing(
            pairing["code"], b64e(phone_public), "Zach personal phone"
        )
        phone_key = derive_shared_key(
            x25519(phone_private, b64d(claim["hub_public_key"])),
            pairing["pair_id"],
        )
        return claim, phone_key

    @staticmethod
    def _keys(root: Path):
        return json.loads(
            (root / ".offgrid" / "companion-link" / "keys.json").read_text(
                encoding="utf-8"
            )
        )

    def test_sealed_alert_round_trip_and_relay_sees_ciphertext_only(self) -> None:
        claim, phone_key = self._paired()
        queued = self.link.queue_alert(
            {
                "id": "alert-leak",
                "level": "critical",
                "title": "Water leak under sink",
                "body": "Sensor reports water on the floor.",
            }
        )
        self.assertEqual(queued["kind"], "alert")
        self.assertLessEqual(queued["bytes"], MAX_ALERT_BYTES)
        push = self.link.push_outbox()
        self.assertEqual(push["status"], "pushed")
        self.assertEqual(push["pushed"], 1)
        self.assertEqual(push["queued"], 0)
        self.assertIn("not confirmed", push["message"])

        store_text = self.store_path.read_text(encoding="utf-8")
        self.assertNotIn("Water leak", store_text)
        self.assertNotIn("Sensor reports", store_text)
        self.assertNotIn(claim["pull_key"], store_text)
        self.assertIn(claim["mailbox"], store_text)

        client = RelayClient(self.endpoint)
        with self.assertRaises(RelayClientError) as caught:
            client.pull(claim["mailbox"], "wrong-pull-key-1234567890")
        self.assertEqual(caught.exception.status, 403)
        pulled = client.pull(claim["mailbox"], claim["pull_key"])
        self.assertEqual(len(pulled["envelopes"]), 1)
        envelope = pulled["envelopes"][0]
        opened = open_sealed(
            phone_key,
            b64d(envelope["data"]),
            b"offgrid-relay:" + claim["mailbox"].encode("utf-8"),
        )
        payload = json.loads(opened.decode("utf-8"))
        self.assertEqual(payload["kind"], "alert")
        self.assertEqual(payload["title"], "Water leak under sink")
        self.assertEqual(payload["level"], "critical")
        with self.assertRaises(CompanionLinkError):
            open_sealed(
                phone_key,
                b64d(envelope["data"]),
                b"offgrid-relay:wrong-mailbox",
            )
        acked = client.ack(claim["mailbox"], claim["pull_key"], [envelope["id"]])
        self.assertEqual(acked["removed"], 1)
        self.assertEqual(
            client.pull(claim["mailbox"], claim["pull_key"])["envelopes"], []
        )

    def test_relay_requires_matching_keys_and_only_opaque_envelopes(self) -> None:
        claim, _ = self._paired()
        self.link.queue_message("Dinner is ready")
        keys = self._keys(self.root)
        row = json.loads(
            (self.root / ".offgrid" / "companion-relay-outbox.json").read_text(
                encoding="utf-8"
            )
        )["rows"][0]
        client = RelayClient(self.endpoint)
        pull_verifier = hashlib.sha256(claim["pull_key"].encode("utf-8")).hexdigest()
        with self.assertRaises(RelayClientError) as caught:
            client.push(
                claim["mailbox"],
                "wrong-push-key-1234567890",
                pull_verifier,
                [{"id": row["id"], "data": row["data"]}],
            )
        self.assertEqual(caught.exception.status, 403)
        with self.assertRaises(RelayClientError) as caught:
            client.push(
                claim["mailbox"],
                keys["pairing"]["push_key"],
                pull_verifier,
                [{"id": row["id"], "data": row["data"], "title": "plaintext"}],
            )
        self.assertEqual(caught.exception.status, 400)
        big = base64.b64encode(b"x" * (MAX_ENVELOPE_BYTES + 1)).decode("ascii")
        with self.assertRaises(RelayClientError) as caught:
            client.push(
                claim["mailbox"],
                keys["pairing"]["push_key"],
                pull_verifier,
                [{"id": "pkt-0123456789abcdef", "data": big}],
            )
        self.assertEqual(caught.exception.status, 413)
        accepted = client.push(
            claim["mailbox"],
            keys["pairing"]["push_key"],
            pull_verifier,
            [{"id": row["id"], "data": row["data"]}],
        )
        self.assertEqual(accepted["accepted"], 1)

    def test_relay_url_must_be_https_except_loopback(self) -> None:
        self.assertEqual(
            validate_relay_url("relay.example.net"), "https://relay.example.net"
        )
        self.assertEqual(
            validate_relay_url("https://relay.example.net/offgrid/"),
            "https://relay.example.net/offgrid",
        )
        self.assertTrue(
            validate_relay_url(self.endpoint).startswith("http://127.0.0.1:")
        )
        for bad in (
            "http://relay.example.net",
            "ftp://relay.example.net",
            "https://user:pass@relay.example.net",
            "https://relay.example.net/?x=1",
            "https://relay.example.net/#frag",
            "not a url",
            "",
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(RelayClientError):
                    validate_relay_url(bad)
        with self.assertRaises(CompanionLinkError):
            self.link.set_relay_url("http://relay.example.net")

    def test_push_outbox_reports_offline_and_keeps_queue_until_retry(self) -> None:
        claim, phone_key = self._paired(relay_url=False)
        dead_port = _free_port()
        self.link.set_relay_url(f"http://127.0.0.1:{dead_port}")
        queued = self.link.queue_alert(
            {"id": "alert-off", "level": "critical", "title": "Freezer warm", "body": ""}
        )
        offline = self.link.push_outbox()
        self.assertEqual(offline["status"], "offline")
        self.assertEqual(offline["pushed"], 0)
        self.assertEqual(offline["queued"], 1)
        self.assertIn("stay in the local queue", offline["message"])
        self.assertEqual(
            self.link.snapshot()["relay"]["queued"], 1
        )
        self.assertTrue(self.link.snapshot()["relay"]["last_error"])

        self.link.set_relay_url(self.endpoint)
        retried = self.link.push_outbox()
        self.assertEqual(retried["status"], "pushed")
        self.assertEqual(retried["pushed"], 1)
        self.assertEqual(retried["queued"], 0)
        pulled = RelayClient(self.endpoint).pull(claim["mailbox"], claim["pull_key"])
        self.assertEqual(len(pulled["envelopes"]), 1)
        opened = open_sealed(
            phone_key,
            b64d(pulled["envelopes"][0]["data"]),
            b"offgrid-relay:" + claim["mailbox"].encode("utf-8"),
        )
        self.assertEqual(json.loads(opened.decode("utf-8"))["id"], "alert-off")
        packet = json.loads(opened.decode("utf-8"))
        self.assertEqual(packet["id"], "alert-off")
        self.assertEqual(packet["title"], "Freezer warm")
        self.assertEqual(queued["kind"], "alert")
        self.assertEqual(self.link.push_outbox()["status"], "idle")

    def test_relay_allows_cors_preflight_for_phone_fetch(self) -> None:
        import urllib.error
        import urllib.request

        request = urllib.request.Request(
            self.endpoint + "/v1/relay/pull",
            method="OPTIONS",
            headers={
                "Origin": "http://192.168.1.50:8790",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "x-offgrid-mailbox, x-offgrid-pull",
            },
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            self.assertEqual(response.status, 204)
            self.assertEqual(response.headers.get("Access-Control-Allow-Origin"), "*")
            allowed = response.headers.get("Access-Control-Allow-Headers", "")
            for name in ("X-OffGrid-Mailbox", "X-OffGrid-Pull", "X-OffGrid-Push"):
                self.assertIn(name, allowed)
            self.assertIn(
                "POST", response.headers.get("Access-Control-Allow-Methods", "")
            )
        # Normal responses also carry the CORS header so a browser can read them.
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(
                urllib.request.Request(
                    self.endpoint + "/v1/relay/pull",
                    headers={
                        "X-OffGrid-Mailbox": "missing",
                        "X-OffGrid-Pull": "missing",
                    },
                ),
                timeout=10,
            )
        self.assertEqual(caught.exception.code, 403)
        self.assertEqual(
            caught.exception.headers.get("Access-Control-Allow-Origin"), "*"
        )
        caught.exception.close()

    def test_unpaired_and_unconfigured_push_are_honest(self) -> None:
        result = self.link.push_outbox()
        self.assertEqual(result["status"], "not_paired")
        self.assertEqual(result["pushed"], 0)
        claim, _ = self._paired(relay_url=False)
        result = self.link.push_outbox()
        self.assertEqual(result["status"], "not_configured")
        self.assertEqual(result["pushed"], 0)
        self.assertIn("No alert relay is set", result["message"])
        self.link.queue_alert({"id": "a1", "level": "warning", "title": "Test"})
        self.assertEqual(self.link.outbox()["queued"], 1)

    def test_message_report_summary_and_video_policy(self) -> None:
        claim, phone_key = self._paired()
        message = self.link.queue_message("x" * 300)
        self.assertLessEqual(message["bytes"], MAX_MESSAGE_BYTES)
        report = self.link.queue_report_summary(
            {"date": "2026-01-01", "summary": "S" * 500}
        )
        self.assertLessEqual(report["bytes"], MAX_REPORT_BYTES)
        duplicate = self.link.queue_report_summary(
            {"date": "2026-01-01", "summary": "S" * 500}
        )
        self.assertTrue(duplicate["duplicate"])
        self.assertEqual(self.link.outbox()["queued"], 2)
        with self.assertRaises(CompanionLinkError) as caught:
            self.link.queue_video("front door camera")
        self.assertIn("Video stays on demand", str(caught.exception))
        self.assertEqual(self.link.outbox()["queued"], 2)
        pushed = self.link.push_outbox()
        self.assertEqual(pushed["pushed"], 2)
        pulled = RelayClient(self.endpoint).pull(claim["mailbox"], claim["pull_key"])
        kinds = set()
        for envelope in pulled["envelopes"]:
            opened = open_sealed(
                phone_key,
                b64d(envelope["data"]),
                b"offgrid-relay:" + claim["mailbox"].encode("utf-8"),
            )
            packet = json.loads(opened.decode("utf-8"))
            kinds.add(packet["kind"])
        self.assertEqual(kinds, {"message", "report_summary"})


class LinkStateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.link = CompanionLink(self.root, clock=lambda: 1_000.0)

    def _probe(self, lan: bool, relay: bool, at: float):
        return self.link.update_reachability(lan_up=lan, relay_up=relay, now=at)

    def test_home_wifi_is_preferred_over_relay(self) -> None:
        result = self._probe(True, True, 1_000.0)
        state = result["link"]
        self.assertEqual(state["path"], "lan")
        self.assertTrue(state["local_only"])
        self.assertFalse(state["relay_used"])
        self.assertTrue(state["lan_available"])
        self.assertTrue(state["wan_available"])
        self.assertFalse(state["reconnecting"])
        self.assertEqual(state["next_retry_in"], 0)
        self.assertIn("stays on the LAN", result["message"])

        result = self._probe(False, True, 1_010.0)
        self.assertEqual(result["link"]["path"], "relay")
        self.assertTrue(result["link"]["relay_used"])
        self.assertFalse(result["link"]["local_only"])

        result = self._probe(True, True, 1_020.0)
        self.assertEqual(result["link"]["path"], "lan")
        self.assertEqual(
            [entry["path"] for entry in result["link"].get("history", [])][-3:],
            ["lan", "relay", "lan"],
        )

    def test_wan_drop_keeps_local_fallback_on_home_wifi(self) -> None:
        self._probe(False, True, 1_000.0)
        self.assertEqual(self.link.snapshot()["path"], "relay")
        result = self._probe(True, False, 1_010.0)
        state = result["link"]
        self.assertEqual(state["path"], "lan")
        self.assertTrue(state["lan_available"])
        self.assertFalse(state["wan_available"])
        self.assertTrue(state["local_only"])
        self.assertFalse(state["reconnecting"])
        self.assertEqual(state["next_retry_in"], 0)
        self.assertIn("WAN is down", result["message"])
        self.assertIn("local network", result["message"])
        self.assertTrue(state["wan"]["local_traffic_never_leaves_lan"])

        # When the WAN returns the phone stays on the LAN path.
        result = self._probe(True, True, 1_020.0)
        self.assertEqual(result["link"]["path"], "lan")
        self.assertEqual(result["link"]["reconnect_attempt"], 0)

    def test_tunnel_reconnect_uses_bounded_backoff_and_recovers(self) -> None:
        self._probe(False, True, 1_000.0)
        result = self._probe(False, False, 1_010.0)
        state = result["link"]
        self.assertEqual(state["path"], "offline")
        self.assertTrue(state["reconnecting"])
        self.assertEqual(state["reconnect_attempt"], 1)
        self.assertEqual(state["next_retry_in"], 1)

        # A probe before the retry is due leaves the schedule alone.
        state = self._probe(False, False, 1_010.5)["link"]
        self.assertEqual(state["reconnect_attempt"], 1)
        self.assertEqual(state["next_retry_in"], 1)

        state = self._probe(False, False, 1_011.0)["link"]
        self.assertEqual(state["reconnect_attempt"], 2)
        self.assertEqual(state["next_retry_in"], 2)

        state = self._probe(False, False, 1_013.0)["link"]
        self.assertEqual(state["reconnect_attempt"], 3)
        self.assertEqual(state["next_retry_in"], 4)

        at = 1_013.0
        for _ in range(10):
            at += 60.0
            state = self._probe(False, False, at)["link"]
        self.assertEqual(state["next_retry_in"], 60)
        self.assertGreaterEqual(state["reconnect_attempt"], 10)

        result = self._probe(False, True, at + 30.0)
        state = result["link"]
        self.assertEqual(state["path"], "relay")
        self.assertFalse(state["reconnecting"])
        self.assertEqual(state["reconnect_attempt"], 0)
        self.assertEqual(state["next_retry_in"], 0)
        self.assertIn("tunnel is back", result["message"].lower())

        # A later drop starts again at attempt 1.
        state = self._probe(False, False, at + 40.0)["link"]
        self.assertEqual(state["path"], "offline")
        self.assertEqual(state["reconnect_attempt"], 1)
        self.assertEqual(state["next_retry_in"], 1)

    def test_reconnect_returns_to_lan_when_phone_comes_home(self) -> None:
        self._probe(False, True, 1_000.0)
        self._probe(False, False, 1_010.0)
        result = self._probe(True, False, 1_011.0)
        state = result["link"]
        self.assertEqual(state["path"], "lan")
        self.assertEqual(state["reconnect_attempt"], 0)
        self.assertIn("back on the home Wi-Fi", result["message"])
        self.assertTrue(state["local_only"])

    def test_reachability_requires_real_booleans(self) -> None:
        for lan, relay in ((1, True), (True, "yes"), (None, False)):
            with self.subTest(lan=lan, relay=relay):
                with self.assertRaises(CompanionLinkError):
                    self.link.update_reachability(lan_up=lan, relay_up=relay)


class PacketAuditTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.link = CompanionLink(self.root, clock=lambda: 1_800_000_000.0)

    def test_packet_size_audit_passes_with_tiny_budgets(self) -> None:
        audit = self.link.audit_packet_sizes()
        self.assertTrue(audit["ok"], audit)
        rows = {row["kind"]: row for row in audit["rows"]}
        expected_limits = {
            "alert": MAX_ALERT_BYTES,
            "message": MAX_MESSAGE_BYTES,
            "report_summary": MAX_REPORT_BYTES,
            "ack": MAX_ACK_BYTES,
        }
        for kind, limit in expected_limits.items():
            row = rows[kind]
            self.assertTrue(row["relayed"])
            self.assertTrue(row["ok"])
            self.assertEqual(row["limit"], limit)
            self.assertLessEqual(limit, 1024)
            self.assertGreater(row["bytes"], 0)
            self.assertLessEqual(row["bytes"], limit)
        self.assertLessEqual(rows["alert"]["bytes"], 1024)
        self.assertFalse(rows["video"]["relayed"])
        self.assertTrue(rows["video"]["on_demand"])
        self.assertEqual(rows["video"]["bytes"], 0)
        self.assertFalse(rows["local_action"]["relayed"])
        self.assertEqual(rows["local_action"]["bytes"], 0)
        self.assertTrue(audit["local_traffic_stays_on_lan"])
        daily = audit["daily_estimate"]
        self.assertGreater(daily["bytes_per_day"], 0)
        self.assertLess(daily["bytes_per_day"], 25 * 1024)
        self.assertLessEqual(
            audit["max_relayed_bytes"], max(expected_limits.values())
        )

    def test_metered_wan_mode_policy(self) -> None:
        result = self.link.set_wan_mode("metered")
        self.assertEqual(result["mode"], "metered")
        wan = self.link.snapshot()["wan"]
        self.assertEqual(wan["mode"], "metered")
        self.assertIn("Mini", wan["label"])
        self.assertTrue(wan["alerts_tiny"])
        self.assertTrue(wan["video_on_demand"])
        self.assertFalse(wan["video_relayed"])
        self.assertTrue(wan["local_traffic_never_leaves_lan"])
        self.assertLessEqual(wan["alert_packet_limit"], 1024)
        with self.assertRaises(CompanionLinkError):
            self.link.set_wan_mode("free")
        unlimited = self.link.set_wan_mode("unlimited")
        self.assertIn("Residential", unlimited["label"])

    def test_max_length_alert_fits_budget_and_opens(self) -> None:
        self.link.configure_tunnel("127.0.0.1:51820", allow_private=True)
        pairing = self.link.create_pairing()
        phone_private, phone_public = generate_keypair()
        claim = self.link.claim_pairing(pairing["code"], b64e(phone_public))
        phone_key = derive_shared_key(
            x25519(phone_private, b64d(claim["hub_public_key"])),
            pairing["pair_id"],
        )
        title = "T" * 140
        body = "B" * 400
        queued = self.link.queue_alert(
            {"id": "alert-max", "level": "critical", "title": title, "body": body}
        )
        self.assertLessEqual(queued["bytes"], MAX_ALERT_BYTES)
        box = json.loads(
            (self.root / ".offgrid" / "companion-relay-outbox.json").read_text(
                encoding="utf-8"
            )
        )
        opened = open_sealed(
            phone_key,
            b64d(box["rows"][-1]["data"]),
            b"offgrid-relay:" + claim["mailbox"].encode("utf-8"),
        )
        packet = json.loads(opened.decode("utf-8"))
        self.assertEqual(packet["title"], title)
        self.assertEqual(packet["body"], body)

    def test_long_multibyte_alert_is_trimmed_to_budget(self) -> None:
        self.link.configure_tunnel("127.0.0.1:51820", allow_private=True)
        pairing = self.link.create_pairing()
        _, phone_public = generate_keypair()
        self.link.claim_pairing(pairing["code"], b64e(phone_public))
        queued = self.link.queue_alert(
            {
                "id": "alert-emoji",
                "level": "warning",
                "title": "\u2600" * 140,
                "body": "\u26a0" * 400,
            }
        )
        self.assertLessEqual(queued["bytes"], MAX_ALERT_BYTES)


class PersonalPhoneTests(unittest.TestCase):
    def test_snapshot_says_personal_phone_is_never_locked(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        link = CompanionLink(Path(temp.name))
        phone = link.snapshot()["personal_phone"]
        self.assertFalse(phone["kiosk_locked"])
        self.assertFalse(phone["lock_or_kiosk_supported"])
        self.assertEqual(phone["policy"], PERSONAL_PHONE_POLICY)
        self.assertIn("never locks", phone["policy"])
        self.assertIn("kiosk", phone["policy"])

    def test_companion_assets_do_not_request_kiosk_or_fullscreen(self) -> None:
        js = (PHONE_DIR / "companion.js").read_text(encoding="utf-8")
        link_js = (PHONE_DIR / "companion-link.js").read_text(encoding="utf-8")
        html = (PHONE_DIR / "companion.html").read_text(encoding="utf-8")
        manifest = json.loads(
            (PHONE_DIR / "companion-manifest.webmanifest").read_text(
                encoding="utf-8"
            )
        )
        for name, text in (
            ("companion.js", js),
            ("companion-link.js", link_js),
            ("companion.html", html),
        ):
            for forbidden in (
                "requestFullscreen",
                "exitFullscreen",
                "wakeLock",
                "wall_lock",
                "wall-lock",
                "kiosk",
                "screen.orientation.lock",
                "navigator.keyboard.lock",
            ):
                with self.subTest(name=name, forbidden=forbidden):
                    self.assertNotIn(forbidden, text)
        self.assertEqual(manifest["display"], "standalone")
        self.assertNotEqual(manifest["display"], "fullscreen")

    def test_refuses_personal_phone_lock_actions(self) -> None:
        for action in (
            "kiosk",
            "wall_lock",
            "wall-lock",
            "fullscreen",
            "lock_screen",
            "pin_lock",
            "KIOSK",
        ):
            with self.subTest(action=action):
                self.assertTrue(refuses_personal_phone_action(action))
        self.assertFalse(refuses_personal_phone_action("ack"))
        self.assertFalse(refuses_personal_phone_action("mode"))


class PhoneCompanionLinkTests(unittest.TestCase):
    def test_leaving_snapshot_queues_old_alerts_once_after_push(self) -> None:
        from offgrid.phone_companion import PhoneCompanion

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        server = RelayServer(host="127.0.0.1", port=0)
        server.start()
        self.addCleanup(server.stop)
        link = CompanionLink(root, clock=lambda: 1_800_000_000.0)
        link.configure_tunnel("127.0.0.1:51820", allow_private=True)
        link.set_relay_url(server.url_base)
        pairing = link.create_pairing()
        _phone_private, phone_public = generate_keypair()
        claim = link.claim_pairing(pairing["code"], b64e(phone_public))
        companion = PhoneCompanion(
            root, link=link, clock=lambda: 1_800_000_000.0
        )

        companion.add_alert("warning", "Old alert", "Before leaving")
        companion.set_mode("leaving")
        snap = companion.snapshot()
        self.assertEqual(snap["link"]["relay"]["queued"], 1)
        self.assertEqual(link.outbox()["queued"], 1)

        pushed = companion.push_relay()
        self.assertEqual(pushed["status"], "pushed")
        self.assertEqual(pushed["pushed"], 1)
        self.assertEqual(pushed["queued"], 0)

        # The sent marker stops the next snapshot from re-queueing the alert.
        again = companion.snapshot()
        self.assertEqual(again["link"]["relay"]["queued"], 0)
        self.assertEqual(link.outbox()["queued"], 0)
        second = companion.push_relay()
        self.assertEqual(second["pushed"], 0)
        self.assertEqual(second["status"], "idle")

        pulled = RelayClient(server.url_base).pull(claim["mailbox"], claim["pull_key"])
        self.assertEqual(len(pulled["envelopes"]), 1)

        # A new alert after leaving still goes out once.
        companion.add_alert("critical", "New alert", "After leaving")
        self.assertEqual(link.outbox()["queued"], 1)
        third = companion.push_relay()
        self.assertEqual(third["pushed"], 1)
        pulled = RelayClient(server.url_base).pull(claim["mailbox"], claim["pull_key"])
        self.assertEqual(len(pulled["envelopes"]), 2)

    def test_leaving_mode_queues_unacked_alerts_for_encrypted_link(self) -> None:
        from offgrid.phone_companion import PhoneCompanion

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        link = CompanionLink(root, clock=lambda: 1_800_000_000.0)
        link.configure_tunnel("127.0.0.1:51820", allow_private=True)
        pairing = link.create_pairing()
        _phone_private, phone_public = generate_keypair()
        link.claim_pairing(pairing["code"], b64e(phone_public))
        companion = PhoneCompanion(root, link=link)
        self.assertTrue(companion.snapshot()["link"]["paired"])

        companion.set_mode("home")
        companion.add_alert("warning", "Late alert", "Keep this local")
        self.assertEqual(link.outbox()["queued"], 0)

        result = companion.set_mode("leaving")
        self.assertIn("encrypted phone link", result["message"])
        queued = companion.queue_link_alerts()
        self.assertEqual(queued["queued"], 1)
        self.assertEqual(link.outbox()["queued"], 1)

        alert = companion.add_alert("critical", "New leak", "Water on floor")
        self.assertEqual(link.outbox()["queued"], 2)
        again = companion.queue_link_alerts()
        self.assertEqual(again["queued"], 0)
        companion.ack(alert["id"])
        self.assertEqual(link.outbox()["queued"], 2)

        fused = companion.snapshot()
        self.assertTrue(fused["link"]["paired"])
        self.assertGreaterEqual(fused["link"]["relay"]["queued"], 2)

    def test_home_mode_never_queues_relay_packets(self) -> None:
        from offgrid.phone_companion import PhoneCompanion

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        link = CompanionLink(root, clock=lambda: 1_800_000_000.0)
        link.configure_tunnel("127.0.0.1:51820", allow_private=True)
        pairing = link.create_pairing()
        _phone_private, phone_public = generate_keypair()
        link.claim_pairing(pairing["code"], b64e(phone_public))
        companion = PhoneCompanion(root, link=link)
        companion.add_alert("critical", "Home only alert", "Stays local")
        result = companion.queue_link_alerts()
        self.assertEqual(result["status"], "home")
        self.assertEqual(result["queued"], 0)
        self.assertEqual(link.outbox()["queued"], 0)


if __name__ == "__main__":
    unittest.main()
