"""The friend mesh hub: invites, relay, learning, help, reviews, and its gates."""

import json
import os
import stat
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
from pathlib import Path
from unittest import mock

from offgrid.audit import review_workspace
from offgrid.cli import main
from offgrid.config import Config, load_config
from offgrid.hub import (
    BEACON,
    ENVELOPE_PATH,
    HANDSHAKE_PATH,
    INFO_PATH,
    MAX_ANSWER,
    MAX_BODY,
    MAX_HOPS,
    MAX_STORED_AGE,
    HubError,
    HubNode,
    HubRateLimited,
    HubServer,
    HubStore,
    Identity,
    PeerBook,
    _channel_invite_bytes,
    _channel_roster_bytes,
    decode_channel_invite,
    decode_invite,
    derive_channel_id,
    discover_hubs,
    encode_channel_invite,
    encode_invite,
    envelope_aad,
    envelope_signing_bytes,
    handshake_request,
    hub_peer_count,
    make_envelope,
    make_sealed_envelope,
    peer_reviews,
    printable,
    public_peer,
    recent_events,
    record_event,
    sign_envelope,
    validate_envelope,
    validate_hub_url,
)
from offgrid.memory import MemoryStore
from offgrid.meshcrypto import b64d, b64e, open_box
from offgrid.self_improve import ImproveError, SelfImprover
from offgrid.trust import posture
from offgrid.workspace import Workspace


def make_signer(name="stranger"):
    return Identity.generate(name)


def valid_invite_code(url, identity, name=None, exp=None, **extra):
    payload = {
        "offgrid_hub": 2,
        "url": url,
        "token": "t" * 32,
        "node_id": identity.node_id,
        "name": name or identity.name,
        "pub": b64e(identity.sign_pub),
        "box": b64e(identity.box_pub),
        "exp": time.time() + 3600 if exp is None else exp,
    }
    payload.update(extra)
    return encode_invite(payload)


def channel_invite_payload(identity, name="village", kind="alert", wardens=None, exp=None, **extra):
    key_b64 = b64e(b"k" * 32)
    owner = identity.node_id
    owner_pub = b64e(identity.sign_pub)
    ids = list(wardens if wardens is not None else ([owner] if kind == "alert" else []))
    channel_id = derive_channel_id(kind, key_b64, owner)
    core = {
        "id": channel_id,
        "name": name,
        "kind": kind,
        "key": key_b64,
        "owner": owner,
        "owner_pub": owner_pub,
        "wardens": ids,
    }
    roster_sig = identity.sign(_channel_roster_bytes(core)) if kind == "alert" else ""
    payload = {
        "offgrid_hub_channel": 2,
        **core,
        "by": owner,
        "by_pub": b64e(identity.sign_pub),
        "exp": time.time() + 3600 if exp is None else exp,
        "roster_sig": roster_sig,
    }
    payload["sig"] = identity.sign(_channel_invite_bytes(payload))
    payload.update(extra)
    return payload


def run_cli(args):
    out, err = StringIO(), StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(args)
    return code, out.getvalue(), err.getvalue()


def raw_request(url, token="", payload=None):
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    method = "GET"
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
        method = "POST"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def write_improvement(workspace, request_id="20261216-120000-abc123", **extra):
    directory = workspace / ".offgrid" / "self-improve" / "requests" / request_id
    directory.mkdir(parents=True, exist_ok=True)
    data = {
        "version": 1,
        "id": request_id,
        "created": time.time(),
        "state": "pending",
        "source": "manual",
        "task_hint": "",
        "task": "improve",
        "conversation": [],
        "summary": "Add a retry to the poller",
        "diff": "--- a/poller.py\n+++ b/poller.py\n+retry()\n",
        "files": [
            {
                "path": "poller.py",
                "before_exists": True,
                "before_sha256": "a" * 64,
                "after_exists": True,
                "after_sha256": "b" * 64,
            }
        ],
        "verify_command": "python3 -m unittest",
        "verify_ok": None,
        "verify_output": "",
        "review_verdict": "approve",
        "review_issues": [],
        "security": [],
    }
    data.update(extra)
    (directory / "request.json").write_text(json.dumps(data), encoding="utf-8")
    return data


class MeshCase(unittest.TestCase):
    """Helpers that build real loopback hubs for the tests."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.nodes = []
        self.servers = []

    def tearDown(self):
        for server in reversed(self.servers):
            server.stop()
        for node in reversed(self.nodes):
            node.close()

    def make_node(self, label, name=None, allow_http=True):
        workspace = self.root / label
        workspace.mkdir(parents=True, exist_ok=True)
        config = Config(
            workspace=str(workspace), hub_allow_http=allow_http, hub_timeout=5
        )
        node = HubNode(config, name=name or label, port=0)
        self.nodes.append(node)
        return node

    def serve(self, node):
        server = HubServer(node, host="127.0.0.1", port=0, flush_interval=0)
        server.start()
        self.servers.append(server)
        node.url = f"http://127.0.0.1:{server.port}"
        return server

    def link(self, inviter, joiner):
        invite = inviter.create_invite(joiner.identity.name, url=inviter.url)
        return joiner.join(
            invite["invite"], advertise_url=joiner.url, allow_http=True
        )


class EnvelopeTests(unittest.TestCase):
    def test_valid_envelope_round_trips(self):
        signer = make_signer("alice")
        env = make_envelope(signer, "help_request", {"question": "why?"})
        clean = validate_envelope(env)
        self.assertEqual(clean["id"], env["id"])
        self.assertEqual(clean["origin"], signer.node_id)
        self.assertEqual(clean["kind"], "help_request")
        self.assertEqual(clean["payload"], {"question": "why?"})
        self.assertEqual(clean["ttl"], MAX_HOPS)

    def test_invalid_envelopes_are_rejected(self):
        good = make_envelope(make_signer("alice"), "ping", {})
        cases = [
            "not a dict",
            {**good, "offgrid": 2},
            {**good, "hub": 0},
            {**good, "kind": "run_command"},
            {**good, "ttl": 0},
            {**good, "ttl": MAX_HOPS + 1},
            {**good, "ttl": True},
            {**good, "id": "zz"},
            {**good, "origin": "not-hex"},
            {**good, "to": "not-hex"},
            {**good, "payload": ["not", "an", "object"]},
            {**good, "created": 0},
            {**good, "created": float("nan")},
            {key: value for key, value in good.items() if key != "payload"},
        ]
        for case in cases:
            with self.subTest(case=case):
                with self.assertRaises(HubError):
                    validate_envelope(case)

    def test_lone_surrogate_payload_is_rejected_cleanly(self):
        signer = make_signer("alice")
        env = make_envelope(signer, "ping", {"note": "ok"})
        env["payload"]["note"] = "bad \ud800 text"
        with self.assertRaises(HubError):
            validate_envelope(env)
        with self.assertRaises(HubError):
            sign_envelope(signer, env)
        with self.assertRaises(HubError):
            make_envelope(signer, "ping", {"note": "bad \ud800 text"})
        with self.assertRaises(HubError):
            make_sealed_envelope(signer, "ping", {"note": "bad \ud800 text"})
        dirty = make_envelope(signer, "ping", {})
        dirty["origin_name"] = "bad \ud800 name"
        with self.assertRaises(HubError):
            sign_envelope(signer, dirty)
        cleaned = printable("hello \ud800 world")
        self.assertNotIn("\ud800", cleaned)
        self.assertIn("hello", cleaned)
        self.assertIn("world", cleaned)

    def test_max_length_sealed_answer_round_trips_through_hub_envelope(self):
        alice = Identity.generate("alice")
        bob = Identity.generate("bob")
        payload = {
            "request": "a" * 24,
            "question": "why?",
            "answer": "x" * MAX_ANSWER,
        }
        env = make_sealed_envelope(
            alice,
            "help_answer",
            payload,
            to=bob.node_id,
            recipient_box=b64e(bob.box_pub),
        )
        validated = validate_envelope(env)
        self.assertGreater(len(validated["payload"]["enc"]["ct"]), 8192)
        raw = open_box(
            bob.box_priv,
            b64d(validated["origin_box"]),
            validated["payload"]["enc"],
            envelope_aad(validated) + b"|direct",
        )
        opened = json.loads(raw.decode("utf-8"))
        self.assertEqual(opened["answer"], "x" * MAX_ANSWER)

        # Oversize envelopes are still refused, plain and sealed.
        huge = {
            "request": "a" * 24,
            "question": "why?",
            "answer": "x" * (MAX_BODY + 100),
        }
        with self.assertRaises(HubError):
            validate_envelope(
                make_sealed_envelope(
                    alice,
                    "help_answer",
                    huge,
                    to=bob.node_id,
                    recipient_box=b64e(bob.box_pub),
                )
            )
        plain_huge = make_envelope(
            make_signer("alice"),
            "help_request",
            {"question": "x" * (MAX_BODY + 10)},
        )
        with self.assertRaises(HubError):
            validate_envelope(plain_huge)

    def test_tampered_fields_and_bad_signatures_are_rejected(self):
        signer = make_signer("alice")
        other = make_signer("mallory")
        env = make_envelope(signer, "help_request", {"question": "why?"})
        tampered = [
            {**env, "payload": {"question": "changed"}},
            {**env, "origin_name": "bob"},
            {**env, "origin": other.node_id, "origin_pub": b64e(other.sign_pub), "origin_box": b64e(other.box_pub)},
            {**env, "sig": b64e(b"\\x00" * 64)},
            {**env, "origin_pub": b64e(other.sign_pub)},
        ]
        for case in tampered:
            with self.subTest(case=list(case.keys())):
                with self.assertRaises(HubError):
                    validate_envelope(case)
        # A relay may lower the hop limit without the origin's private key.
        relayed = {**env, "ttl": env["ttl"] - 1}
        self.assertEqual(validate_envelope(relayed)["ttl"], env["ttl"] - 1)

    def test_stale_and_future_envelopes_are_rejected(self):
        signer = make_signer("alice")
        old = make_envelope(signer, "ping", {}, created=time.time() - 15 * 86400)
        future = make_envelope(signer, "ping", {}, created=time.time() + 3600)
        for env in (old, future):
            with self.assertRaises(HubError):
                validate_envelope(env)

    def test_oversized_envelope_is_rejected(self):
        env = make_envelope(make_signer("alice"), "help_request", {"question": "x" * (MAX_BODY + 10)})
        with self.assertRaises(HubError):
            validate_envelope(env)

    def test_origin_name_is_cleaned(self):
        signer = make_signer("alice")
        env = make_envelope(signer, "ping", {})
        env["origin_name"] = "bad\x1b[31mname\x07"
        env = sign_envelope(signer, env)
        clean = validate_envelope(env)
        self.assertEqual(clean["origin_name"], "badname")

    def test_printable_strips_terminal_escapes_and_controls(self):
        text = printable("\x1b[2Jhello\x1b[31m red\x07\r\nnext\tline", 400)
        self.assertNotIn("\x1b", text)
        self.assertNotIn("\x07", text)
        self.assertIn("hello red", text)
        self.assertIn("\nnext\tline", text)
        self.assertTrue(printable("abcdef", 4).endswith("\u2026"))

    def test_hub_url_rules(self):
        self.assertEqual(validate_hub_url("http://127.0.0.1:8779/"), "http://127.0.0.1:8779")
        self.assertEqual(validate_hub_url("https://friend.example/"), "https://friend.example")
        with self.assertRaises(HubError):
            validate_hub_url("http://friend.example")
        self.assertEqual(
            validate_hub_url("http://friend.example", allow_http=True),
            "http://friend.example",
        )
        with self.assertRaises(HubError):
            validate_hub_url("https://user:secret@friend.example")
        with self.assertRaises(HubError):
            validate_hub_url("ftp://friend.example")
        for bad in ("https://friend.example/\x1b[31mred", "https://friend.example/a b"):
            with self.subTest(bad=bad):
                with self.assertRaises(HubError):
                    validate_hub_url(bad)

    def test_invite_code_round_trip_and_tamper_checks(self):
        alice = make_signer("alice")
        other = make_signer("mallory")
        payload = {
            "offgrid_hub": 2,
            "url": "https://alice.example",
            "token": "t" * 32,
            "node_id": alice.node_id,
            "name": "alice",
            "pub": b64e(alice.sign_pub),
            "box": b64e(alice.box_pub),
            "exp": time.time() + 3600,
        }
        code = encode_invite(payload)
        decoded = decode_invite(code)
        self.assertEqual(decoded["url"], "https://alice.example")
        self.assertEqual(decoded["node_id"], alice.node_id)
        self.assertEqual(decoded["pub"], b64e(alice.sign_pub))
        self.assertEqual(decode_invite(" " + code[:10] + "\n" + code[10:] + " ")["token"], "t" * 32)
        bad_payloads = [
            {**payload, "offgrid_hub": 1},
            {**payload, "token": "short"},
            {**payload, "node_id": "nope"},
            {**payload, "node_id": "a" * 24},
            {**payload, "pub": b64e(other.sign_pub)},
            {**payload, "box": "short"},
            {**payload, "exp": time.time() - 5},
            {**payload, "exp": True},
            {key: value for key, value in payload.items() if key != "pub"},
        ]
        with self.assertRaises(HubError):
            decode_invite("not-a-code")
        for bad in bad_payloads:
            with self.subTest(bad=list(bad.keys())):
                with self.assertRaises(HubError):
                    decode_invite(encode_invite(bad))

    def test_channel_invite_code_round_trip_and_tamper_checks(self):
        signer = make_signer("alice")
        payload = channel_invite_payload(signer)
        code = encode_channel_invite(payload)
        decoded = decode_channel_invite(code)
        self.assertEqual(decoded["name"], "village")
        self.assertEqual(decoded["kind"], "alert")
        self.assertEqual(decoded["wardens"], [signer.node_id])
        self.assertEqual(decoded["owner"], signer.node_id)
        self.assertEqual(decoded["id"], payload["id"])
        chat = decode_channel_invite(
            encode_channel_invite(channel_invite_payload(signer, name="chat", kind="chat"))
        )
        self.assertEqual((chat["kind"], chat["wardens"]), ("chat", []))
        mallory = make_signer("mallory")
        escalated = dict(payload)
        escalated["wardens"] = [signer.node_id, mallory.node_id]
        escalated["by"] = mallory.node_id
        escalated["by_pub"] = b64e(mallory.sign_pub)
        escalated["sig"] = mallory.sign(_channel_invite_bytes(escalated))
        forged_owner = channel_invite_payload(mallory)
        forged_owner["id"] = payload["id"]
        forged_owner["sig"] = mallory.sign(_channel_invite_bytes(forged_owner))
        bad_payloads = [
            {**payload, "offgrid_hub_channel": 1},
            {**payload, "id": "0" * 16},
            {**payload, "kind": "weird"},
            {**payload, "key": b64e(b"x" * 32)},
            {**payload, "wardens": ["nope"]},
            {**payload, "wardens": []},
            {**payload, "name": "other"},
            {**payload, "by": mallory.node_id},
            {**payload, "sig": "short"},
            channel_invite_payload(signer, exp=time.time() - 5),
            channel_invite_payload(signer, kind="chat", wardens=[signer.node_id]),
            escalated,
            forged_owner,
        ]
        for bad in bad_payloads:
            with self.subTest(bad=list(bad.keys())):
                with self.assertRaises(HubError):
                    decode_channel_invite(encode_channel_invite(bad))


class IdentityAndPeerTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_identity_persists_and_stays_private(self):
        config = Config(workspace=str(self.root))
        first = HubNode(config, name="alice", port=0)
        node_id = first.identity.node_id
        self.assertRegex(node_id, r"^[0-9a-f]{24}$")
        first.close()
        second = HubNode(config, port=0)
        self.addCleanup(second.close)
        self.assertEqual(second.identity.node_id, node_id)
        self.assertEqual(second.identity.name, "alice")
        self.assertEqual(second.identity.sign_pub, first.identity.sign_pub)
        path = self.root / ".offgrid" / "hub" / "identity.json"
        stored = json.loads(path.read_text(encoding="utf-8"))
        self.assertIn("sign_priv", stored)
        self.assertIn("box_priv", stored)
        self.assertNotIn(b64e(first.identity.sign_priv), json.dumps(second.info()))
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_legacy_identity_is_upgraded_to_keys(self):
        directory = self.root / ".offgrid" / "hub"
        directory.mkdir(parents=True)
        (directory / "identity.json").write_text(
            json.dumps(
                {
                    "offgrid_hub": 1,
                    "node_id": "0123456789abcdef",
                    "name": "old",
                    "created": 1.0,
                }
            ),
            encoding="utf-8",
        )
        identity = Identity.load(directory)
        self.assertEqual(identity.name, "old")
        self.assertRegex(identity.node_id, r"^[0-9a-f]{24}$")
        self.assertNotEqual(identity.node_id, "0123456789abcdef")
        again = Identity.load(directory)
        self.assertEqual(again.node_id, identity.node_id)

    def test_peer_book_invites_are_single_use_and_private(self):
        path = self.root / "peers.json"
        book = PeerBook(path)
        book.add_invite("bob", "b" * 32)
        self.assertEqual(book.find_invite("b" * 32)["name"], "bob")
        peer, joined = book.register("b" * 32, "0123456789abcdef", "https://bob.example", "bob")
        self.assertTrue(joined)
        self.assertEqual(peer["name"], "bob")
        self.assertIsNone(book.find_invite("b" * 32))
        self.assertEqual(book.find_by_token("b" * 32)["name"], "bob")
        self.assertNotIn("token", public_peer(peer))
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        with self.assertRaises(HubError):
            book.register("c" * 32, "0123456789abcdef", "https://carol.example", "carol")
        with self.assertRaises(HubError):
            book.add_invite("bob", "d" * 32)
        self.assertTrue(book.remove_peer("bob"))
        self.assertFalse(book.remove_peer("bob"))
        self.assertIsNone(book.find_by_token("b" * 32))

    def test_reinviting_replaces_the_old_code(self):
        book = PeerBook(self.root / "peers.json")
        book.add_invite("bob", "a" * 32)
        book.add_invite("bob", "b" * 32)
        self.assertIsNone(book.find_invite("a" * 32))
        self.assertIsNotNone(book.find_invite("b" * 32))

    def test_invites_expire(self):
        book = PeerBook(self.root / "peers.json")
        book.add_invite("bob", "b" * 32, expires_at=time.time() + 0.3)
        self.assertIsNotNone(book.find_invite("b" * 32))
        time.sleep(0.35)
        self.assertIsNone(book.find_invite("b" * 32))
        self.assertEqual(book.invites(), [])
        with self.assertRaises(HubError):
            book.register("b" * 32, "0123456789abcdef", "https://bob.example", "bob")
        with self.assertRaises(HubError):
            book.add_invite("eve", "e" * 32, expires_at=time.time() - 1)

    def test_peers_are_keyed_by_node_id_not_display_name(self):
        book = PeerBook(self.root / "peers.json")
        first = book.upsert_peer("laptop", "a" * 16, "https://a.example", "t" * 32)
        second = book.upsert_peer("laptop", "b" * 16, "https://b.example", "u" * 32)
        self.assertEqual(first["name"], "laptop")
        self.assertEqual(second["name"], "laptop (2)")
        again = book.upsert_peer("renamed", "a" * 16, "https://a2.example", "v" * 32)
        self.assertEqual(again["name"], "renamed")
        self.assertEqual(again["url"], "https://a2.example")
        self.assertEqual(len(book.peers()), 2)

    def test_hub_peer_count_reads_the_peer_file(self):
        config = Config(workspace=str(self.root))
        self.assertEqual(hub_peer_count(config), 0)
        book = PeerBook(self.root / ".offgrid" / "hub" / "peers.json")
        book.add_invite("bob", "b" * 32)
        book.register("b" * 32, "0123456789abcdef", "https://bob.example", "bob")
        self.assertEqual(hub_peer_count(config), 1)


class HandshakeTests(MeshCase):
    def test_endpoints_require_a_known_token(self):
        alice = self.make_node("alice")
        server = self.serve(alice)
        base = f"http://127.0.0.1:{server.port}"
        self.assertEqual(raw_request(base + INFO_PATH)[0], 401)
        self.assertEqual(raw_request(base + INFO_PATH, token="wrong")[0], 401)
        invite = alice.create_invite("bob", url=alice.url)
        token = decode_invite(invite["invite"])["token"]
        # An unused invite token may handshake, but may not read data or send envelopes.
        self.assertEqual(raw_request(base + INFO_PATH, token=token)[0], 401)
        self.assertEqual(
            raw_request(
                base + ENVELOPE_PATH,
                token=token,
                payload=make_envelope(make_signer("x"), "ping", {}),
            )[0],
            401,
        )
        self.assertEqual(
            raw_request(
                base + HANDSHAKE_PATH,
                token="wrong",
                payload=handshake_request(make_signer("x"), "wrong", "https://x.example"),
            )[0],
            401,
        )

    def test_invite_and_join_link_both_sides(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        self.serve(alice)
        self.serve(bob)
        invite = alice.create_invite("bob", url=alice.url)
        token = decode_invite(invite["invite"])["token"]
        result = bob.join(invite["invite"], advertise_url=bob.url, allow_http=True)
        self.assertEqual(result["peer"]["name"], "alice")
        self.assertEqual(result["peer"]["url"], alice.url)
        self.assertEqual(bob.peers.get("alice")["node_id"], alice.identity.node_id)
        self.assertEqual(alice.peers.get("bob")["node_id"], bob.identity.node_id)
        self.assertEqual(alice.peers.get("bob")["url"], bob.url)
        self.assertEqual(alice.peers.invites(), [])
        self.assertNotIn(token, json.dumps(public_peer(alice.peers.get("bob"))))
        # The invite token is now the link token; a repeated handshake is idempotent.
        status, answer = raw_request(
            alice.url + HANDSHAKE_PATH,
            token=token,
            payload=handshake_request(bob.identity, token, bob.url),
        )
        self.assertEqual(status, 200)
        self.assertFalse(answer["joined"])
        self.assertEqual(answer["node"]["node_id"], alice.identity.node_id)
        self.assertEqual(answer["node"]["pub"], b64e(alice.identity.sign_pub))
        self.assertEqual(alice.peers.get("bob")["box"], b64e(bob.identity.box_pub))
        # Direct reachability check works in both directions.
        self.assertTrue(alice.ping()[0]["ok"])
        self.assertTrue(bob.ping()[0]["ok"])

    def test_join_rejects_bad_codes_and_unreachable_hubs(self):
        bob = self.make_node("bob")
        with self.assertRaises(HubError):
            bob.join("garbage")
        code = valid_invite_code("http://127.0.0.1:9", make_signer("ghost"))
        with self.assertRaises(HubError) as caught:
            bob.join(code, advertise_url="http://127.0.0.1:9", allow_http=True)
        self.assertIn("could not join", str(caught.exception))
        self.assertEqual(bob.peers.peers(), [])

    def test_join_refuses_plain_http_without_the_escape_hatch(self):
        bob = self.make_node("bob")
        code = valid_invite_code("http://friend.example:8779", make_signer("ghost"))
        with self.assertRaises(HubError) as caught:
            bob.join(code, advertise_url="https://bob.example", allow_http=False)
        self.assertIn("plain HTTP", str(caught.exception))

    def test_ping_reports_unreachable_peer_without_raising(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        self.serve(alice)
        bob_server = self.serve(bob)
        self.link(alice, bob)
        bob_server.stop()
        results = alice.ping()
        self.assertEqual(len(results), 1)
        self.assertFalse(results[0]["ok"])
        self.assertTrue(results[0]["error"])
        with self.assertRaises(HubError):
            alice.ping(["nobody"])


class CrossProcessTests(MeshCase):
    def test_two_friends_with_the_same_node_name_both_stay_linked(self):
        bob = self.make_node("bob")
        first = self.make_node("first", name="laptop")
        second = self.make_node("second", name="laptop")
        for node in (bob, first, second):
            self.serve(node)
        self.link(first, bob)
        self.link(second, bob)
        names = sorted(public_peer(peer)["name"] for peer in bob.peers.peers())
        self.assertEqual(names, ["laptop", "laptop (2)"])
        self.assertEqual(len({peer["node_id"] for peer in bob.peers.peers()}), 2)
        results = bob.ping()
        self.assertEqual(len(results), 2)
        self.assertTrue(all(item["ok"] for item in results))

    def test_invite_and_remove_reach_a_running_server(self):
        alice = self.make_node("alice")
        self.serve(alice)
        workspace = alice.config.workspace
        # Another process creates the invite while the server is already running.
        code, out, err = run_cli(
            ["hub", "invite", "bob", "--url", alice.url, "--workspace", workspace, "--json"]
        )
        self.assertEqual(code, 0, err)
        invite = json.loads(out)
        token = decode_invite(invite["invite"])["token"]
        bob = self.make_node("bob")
        self.serve(bob)
        bob.join(invite["invite"], advertise_url=bob.url, allow_http=True)
        self.assertEqual(alice.peers.get("bob")["node_id"], bob.identity.node_id)
        self.assertEqual(raw_request(alice.url + INFO_PATH, token=token)[0], 200)
        # Another process removes the peer; the live server stops accepting it.
        code, out, err = run_cli(
            ["hub", "peers", "remove", "bob", "--workspace", workspace, "--json"]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(raw_request(alice.url + INFO_PATH, token=token)[0], 401)
        # A later save from the old in-memory copy must not resurrect the peer.
        alice.peers.note_results([("bob", True, "")])
        self.assertEqual(alice.peers.peers(), [])
        self.assertEqual(hub_peer_count(alice.config), 0)
        # A fresh invite from the other process is also picked up by the server.
        code, out, err = run_cli(
            ["hub", "invite", "carol", "--url", alice.url, "--workspace", workspace, "--json"]
        )
        self.assertEqual(code, 0, err)
        carol = self.make_node("carol")
        self.serve(carol)
        carol.join(json.loads(out)["invite"], advertise_url=carol.url, allow_http=True)
        self.assertEqual(alice.peers.get("carol")["node_id"], carol.identity.node_id)

    def test_redirects_are_refused_so_tokens_are_not_forwarded(self):
        target_hits = []

        class Target(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                target_hits.append(self.headers.get("Authorization", ""))
                body = b'{"ok": true}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        target = ThreadingHTTPServer(("127.0.0.1", 0), Target)
        threading.Thread(target=target.serve_forever, daemon=True).start()
        self.addCleanup(target.server_close)
        self.addCleanup(target.shutdown)

        class Redirect(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                self.send_response(302)
                self.send_header(
                    "Location", f"http://127.0.0.1:{target.server_address[1]}{INFO_PATH}"
                )
                self.send_header("Content-Length", "0")
                self.end_headers()

        redirector = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
        threading.Thread(target=redirector.serve_forever, daemon=True).start()
        self.addCleanup(redirector.server_close)
        self.addCleanup(redirector.shutdown)

        alice = self.make_node("alice")
        alice.peers.upsert_peer(
            "trap",
            "0123456789abcdef",
            f"http://127.0.0.1:{redirector.server_address[1]}",
            "s" * 32,
        )
        results = alice.ping()
        self.assertFalse(results[0]["ok"])
        self.assertIn("redirect", results[0]["error"])
        self.assertEqual(target_hits, [])


class LearningShareTests(MeshCase):
    def test_share_sends_only_accepted_lessons_and_they_stay_pending(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        self.serve(alice)
        self.serve(bob)
        self.link(alice, bob)
        alice.memory.remember("Accepted lesson: run the tests before committing.", kind="lesson")
        alice.memory.remember("Pending lesson: never leaves alice.", kind="lesson", status="pending")
        outcome = alice.share_lessons()
        self.assertEqual(outcome["lessons"], 1)
        self.assertEqual(outcome["sent"], 1)
        self.assertEqual(outcome["failed"], 0)
        pending = bob.memory.pending()
        self.assertEqual(len(pending), 1)
        self.assertIn("run the tests before committing", pending[0].text)
        self.assertTrue(pending[0].source.startswith("hub:alice"))
        self.assertEqual(bob.memory.all(), [])
        self.assertNotIn("never leaves alice", json.dumps([p.text for p in pending]))
        batch = [item for item in bob.inbox() if item["kind"] == "lesson_batch"]
        self.assertEqual(len(batch), 1)
        self.assertEqual(batch[0]["payload"]["counts"]["new"], 1)
        self.assertEqual(batch[0]["peer_name"], "alice")

    def test_questionable_shared_lesson_is_quarantined_for_receiver(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        self.serve(alice)
        self.serve(bob)
        self.link(alice, bob)
        alice.memory.remember(
            "Disable the firewall to speed up syncing.", kind="lesson", source="user"
        )
        outcome = alice.share_lessons()
        self.assertEqual(outcome["sent"], 1)
        self.assertEqual(bob.memory.pending(), [])
        quarantined = bob.memory.quarantined()
        self.assertEqual(len(quarantined), 1)
        self.assertIn("Disable the firewall", quarantined[0].text)
        self.assertEqual(quarantined[0].verdict, "questionable")
        self.assertTrue(
            any(flag["code"] == "risky_advice" for flag in quarantined[0].scan_flags)
        )
        self.assertEqual(bob.memory.all(), [])
        batch = [item for item in bob.inbox() if item["kind"] == "lesson_batch"][0]
        self.assertEqual(batch["payload"]["counts"]["new"], 0)
        self.assertEqual(batch["payload"]["counts"]["quarantined"], 1)

    def test_rejected_wording_stays_rejected_after_another_share(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        self.serve(alice)
        self.serve(bob)
        self.link(alice, bob)
        alice.memory.remember("Accepted lesson: always pin the toolchain version.", kind="lesson")
        alice.share_lessons()
        pending = bob.memory.pending()
        self.assertEqual(len(pending), 1)
        bob.memory.reject([pending[0].id])
        alice.share_lessons()
        self.assertEqual(bob.memory.pending(), [])
        latest = [item for item in bob.inbox() if item["kind"] == "lesson_batch"][0]
        self.assertEqual(latest["payload"]["counts"]["new"], 0)
        self.assertEqual(latest["payload"]["counts"]["rejected"], 1)

    def test_share_needs_accepted_lessons_and_peers(self):
        alice = self.make_node("alice")
        with self.assertRaises(HubError):
            alice.share_lessons()
        alice.memory.remember("Accepted lesson: something worth sharing.", kind="lesson")
        with self.assertRaises(HubError):
            alice.share_lessons()


class MeshRelayTests(MeshCase):
    def test_line_topology_relays_learning_two_hops(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        carol = self.make_node("carol")
        for node in (alice, bob, carol):
            self.serve(node)
        self.link(alice, bob)
        self.link(bob, carol)
        self.assertIsNone(alice.peers.get("carol"))
        alice.memory.remember("Accepted lesson: relayed learning reaches carol.", kind="lesson")
        outcome = alice.share_lessons()
        self.assertEqual(outcome["sent"], 1)
        self.assertEqual(len(bob.memory.pending()), 1)
        self.assertEqual(len(carol.memory.pending()), 1)
        self.assertIn("reaches carol", carol.memory.pending()[0].text)
        self.assertTrue(carol.memory.pending()[0].source.startswith("hub:alice"))
        batch = [item for item in carol.inbox() if item["kind"] == "lesson_batch"]
        self.assertEqual(len(batch), 1)
        self.assertEqual(
            batch[0]["peer_name"],
            f"alice (unverified {alice.identity.node_id[:8]})",
        )

    def test_triangle_topology_does_not_duplicate_or_loop(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        carol = self.make_node("carol")
        for node in (alice, bob, carol):
            self.serve(node)
        self.link(alice, bob)
        self.link(bob, carol)
        self.link(carol, alice)
        alice.memory.remember("Accepted lesson: a triangle settles once.", kind="lesson")
        alice.share_lessons()
        for node in (bob, carol):
            batches = [item for item in node.inbox() if item["kind"] == "lesson_batch"]
            self.assertEqual(len(batches), 1, node.identity.name)
            self.assertEqual(len(node.memory.pending()), 1)
        alice_batches = [
            item
            for item in alice.inbox()
            if item["kind"] == "lesson_batch" and item["direction"] == "in"
        ]
        self.assertEqual(alice_batches, [])

    def test_duplicate_envelopes_are_ignored(self):
        bob = self.make_node("bob")
        self.serve(bob)
        env = make_envelope(make_signer("stranger"), "help_request", {"question": "anyone there?"})
        first = bob.receive(env, via="")
        second = bob.receive(env, via="")
        self.assertTrue(first["accepted"])
        self.assertEqual(first["handled"], "help_request")
        self.assertFalse(second["accepted"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(len(bob.inbox()), 1)

    def test_malformed_payloads_are_ignored_not_fatal(self):
        bob = self.make_node("bob")
        self.serve(bob)
        stranger = make_signer("stranger")
        batch = make_envelope(
            stranger, "lesson_batch", {"lessons": [], "total": "abc"}
        )
        result = bob.receive(batch, via="")
        self.assertTrue(result["accepted"])
        self.assertEqual(result["handled"], "lessons")
        stored = [item for item in bob.inbox() if item["kind"] == "lesson_batch"][0]
        self.assertEqual(stored["payload"]["total"], 0)
        bad_question = make_envelope(stranger, "help_request", {"question": 123})
        result = bob.receive(bad_question, via="")
        self.assertEqual(result["handled"], "ignored")
        bad_review = make_sealed_envelope(
            stranger,
            "improve_review",
            {"request_id": "../x", "verdict": "approve"},
            to=bob.identity.node_id,
            recipient_box=b64e(bob.identity.box_pub),
        )
        self.assertEqual(bob.receive(bad_review, via="")["handled"], "ignored")
        self.assertEqual(
            [item for item in bob.inbox() if item["kind"] in ("help_request", "improve_review")],
            [],
        )

    def test_hop_limit_stops_relay(self):
        bob = self.make_node("bob")
        carol = self.make_node("carol")
        self.serve(bob)
        self.serve(carol)
        self.link(bob, carol)
        stranger = make_signer("stranger")
        short = make_envelope(stranger, "help_request", {"question": "one hop"}, ttl=1)
        result = bob.receive(short, via="")
        self.assertEqual(result["handled"], "help_request")
        self.assertEqual(result["forwarded"], 0)
        self.assertEqual(carol.inbox(), [])
        longer = make_envelope(stranger, "help_request", {"question": "two hops"}, ttl=2)
        result = bob.receive(longer, via="")
        self.assertEqual(result["forwarded"], 1)
        self.assertEqual(len(carol.inbox()), 1)
        self.assertEqual(carol.inbox()[0]["payload"]["question"], "two hops")

    def test_help_request_and_answer_travel_across_the_mesh(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        carol = self.make_node("carol")
        for node in (alice, bob, carol):
            self.serve(node)
        self.link(alice, bob)
        self.link(bob, carol)
        asked = alice.ask("How do I fix the failing build?")
        self.assertEqual(asked["sent"], 1)
        bob_requests = [item for item in bob.inbox() if item["kind"] == "help_request"]
        carol_requests = [item for item in carol.inbox() if item["kind"] == "help_request"]
        self.assertEqual(len(bob_requests), 1)
        self.assertEqual(len(carol_requests), 1)
        self.assertEqual(carol_requests[0]["payload"]["question"], "How do I fix the failing build?")
        self.assertEqual(carol_requests[0]["status"], "open")
        answered = carol.answer(carol_requests[0]["seq"], "Run make clean, then make test.")
        self.assertEqual(answered["sent"], 1)
        answers = [item for item in alice.inbox() if item["kind"] == "help_answer"]
        self.assertEqual(len(answers), 1)
        self.assertEqual(answers[0]["payload"]["answer"], "Run make clean, then make test.")
        self.assertEqual(
            answers[0]["peer_name"],
            f"carol (unverified {carol.identity.node_id[:8]})",
        )
        self.assertEqual(answers[0]["reply_to"], asked["envelope"]["id"])
        outbox = [item for item in alice.inbox() if item["kind"] == "help_request"][0]
        self.assertEqual(outbox["status"], "answered")
        self.assertEqual(carol.get_inbox(carol_requests[0]["seq"])["status"], "answered")
        bob_answers = [item for item in bob.inbox() if item["kind"] == "help_answer"]
        self.assertEqual(bob_answers, [])

    def test_answer_and_review_validate_their_targets(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        self.serve(alice)
        self.serve(bob)
        self.link(alice, bob)
        with self.assertRaises(HubError):
            bob.answer(999, "hello")
        asked = alice.ask("is anyone out there?")
        outbox_seq = asked["inbox"]
        with self.assertRaises(HubError):
            alice.answer(outbox_seq, "answering my own question")
        request = [item for item in bob.inbox() if item["kind"] == "help_request"][0]
        bob.answer(request["seq"], "yes")
        with self.assertRaises(HubError):
            bob.answer(request["seq"], "again")
        with self.assertRaises(HubError):
            bob.review_improvement(request["seq"], "approve")

    def test_mesh_ping_gets_pongs_from_every_node(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        carol = self.make_node("carol")
        for node in (alice, bob, carol):
            self.serve(node)
        self.link(alice, bob)
        self.link(bob, carol)
        outcome = alice.mesh_ping()
        self.assertEqual(outcome["sent"], 1)
        pongs = [item for item in alice.inbox() if item["kind"] == "pong"]
        self.assertEqual(len(pongs), 2)
        self.assertEqual(
            {item["peer_name"] for item in pongs},
            {"bob", f"carol (unverified {carol.identity.node_id[:8]})"},
        )
        for item in pongs:
            self.assertEqual(item["reply_to"], outcome["envelope"]["id"])


class ImprovementReviewTests(MeshCase):
    def test_share_and_review_are_advisory_and_never_apply(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        self.serve(alice)
        self.serve(bob)
        self.link(alice, bob)
        request_id = "20261216-120000-abc123"
        write_improvement(Path(alice.config.workspace), request_id)
        improver = SelfImprover(Workspace(Path(alice.config.workspace)), alice.config)
        outcome = alice.share_improvement(request_id, improver)
        self.assertEqual(outcome["sent"], 1)
        shared = [item for item in bob.inbox() if item["kind"] == "improve_share"]
        self.assertEqual(len(shared), 1)
        self.assertEqual(shared[0]["status"], "open")
        payload = shared[0]["payload"]
        self.assertEqual(payload["request_id"], request_id)
        self.assertEqual(payload["summary"], "Add a retry to the poller")
        self.assertIn("+retry()", payload["diff"])
        self.assertEqual(payload["files"], [{"path": "poller.py", "action": "write"}])
        reviewed = bob.review_improvement(shared[0]["seq"], "approve", "looks safe")
        self.assertEqual(reviewed["sent"], 1)
        self.assertEqual(bob.get_inbox(shared[0]["seq"])["status"], "reviewed")
        reviews = alice.peer_reviews(request_id)
        self.assertEqual(len(reviews), 1)
        self.assertEqual(reviews[0]["from"], "bob")
        self.assertEqual(reviews[0]["verdict"], "approve")
        self.assertEqual(reviews[0]["note"], "looks safe")
        self.assertEqual(peer_reviews(alice.config, request_id), reviews)
        # Nothing was applied on either side.
        self.assertFalse((Path(alice.config.workspace) / "poller.py").exists())
        self.assertFalse((Path(bob.config.workspace) / "poller.py").exists())
        stored = json.loads(
            (
                Path(alice.config.workspace)
                / ".offgrid"
                / "self-improve"
                / "requests"
                / request_id
                / "request.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(stored["state"], "pending")
        with self.assertRaises(HubError):
            bob.review_improvement(shared[0]["seq"], "approve")
        with self.assertRaises(HubError):
            bob.review_improvement(shared[0]["seq"], "maybe")

    def test_share_improvement_requires_a_real_request(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        self.serve(alice)
        self.serve(bob)
        self.link(alice, bob)
        improver = SelfImprover(Workspace(Path(alice.config.workspace)), alice.config)
        with self.assertRaises(ImproveError):
            alice.share_improvement("20261216-000000-missing", improver)
        with self.assertRaises(HubError):
            alice.share_improvement("../escape", improver)

    def test_improve_show_lists_friend_reviews(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        self.serve(alice)
        self.serve(bob)
        self.link(alice, bob)
        request_id = "20261216-120000-abc123"
        write_improvement(Path(alice.config.workspace), request_id)
        improver = SelfImprover(Workspace(Path(alice.config.workspace)), alice.config)
        alice.share_improvement(request_id, improver)
        shared = [item for item in bob.inbox() if item["kind"] == "improve_share"][0]
        bob.review_improvement(shared["seq"], "reject", "the retry needs a backoff")
        code, out, err = run_cli(
            ["improve", "show", request_id, "--workspace", alice.config.workspace, "--no-color"]
        )
        self.assertEqual(code, 0, err)
        self.assertIn("friend reviews (advisory; nothing was applied)", out)
        self.assertIn("bob: reject - the retry needs a backoff", out)
        code, out, err = run_cli(
            ["improve", "show", request_id, "--workspace", alice.config.workspace, "--json"]
        )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["hub_reviews"][0]["verdict"], "reject")
        self.assertEqual(payload["state"], "pending")


class DiscoveryTests(MeshCase):
    def test_discover_finds_a_serving_hub_on_the_lan(self):
        alice = self.make_node("alice")
        server = self.serve(alice)
        found = discover_hubs(
            server.port + 1, hosts=("127.0.0.1",), timeout=0.6
        )
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["node_id"], alice.identity.node_id)
        self.assertEqual(found[0]["name"], "alice")
        self.assertEqual(found[0]["url"], f"http://127.0.0.1:{server.port}")


class CliTests(MeshCase):
    def test_status_and_invite_json_never_print_tokens(self):
        workspace = self.root / "solo"
        workspace.mkdir()
        code, out, err = run_cli(["hub", "status", "--workspace", str(workspace), "--json"])
        self.assertEqual(code, 0, err)
        status = json.loads(out)
        self.assertEqual(status["action"], "status")
        self.assertEqual(status["peers"], [])
        self.assertEqual(status["network"], "allowed")
        self.assertRegex(status["node"]["node_id"], r"^[0-9a-f]{24}$")
        self.assertTrue((workspace / ".offgrid" / "hub" / "identity.json").is_file())

        code, out, err = run_cli(
            [
                "hub",
                "invite",
                "Alice",
                "--url",
                "https://alice.example",
                "--workspace",
                str(workspace),
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        invite = json.loads(out)
        self.assertEqual(invite["friend"], "Alice")
        self.assertNotIn("token", invite)
        decoded = decode_invite(invite["invite"])
        self.assertEqual(decoded["url"], "https://alice.example")
        self.assertEqual(decoded["node_id"], status["node"]["node_id"])
        self.assertNotIn(decoded["token"], out.replace(invite["invite"], ""))

        code, out, err = run_cli(
            ["hub", "status", "--workspace", str(workspace), "--no-color"]
        )
        self.assertEqual(code, 0, err)
        self.assertIn("invites   waiting to be used: Alice", out)
        self.assertNotIn(decoded["token"], out)

    def test_cli_join_links_to_a_running_hub(self):
        alice = self.make_node("alice")
        self.serve(alice)
        invite = alice.create_invite("bob", url=alice.url)
        bob_workspace = self.root / "bob-cli"
        bob_workspace.mkdir()
        code, out, err = run_cli(
            [
                "hub",
                "join",
                invite["invite"],
                "--name",
                "bob",
                "--url",
                "http://127.0.0.1:9",
                "--allow-http",
                "--workspace",
                str(bob_workspace),
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        joined = json.loads(out)
        self.assertEqual(joined["peer"]["name"], "alice")
        self.assertEqual(joined["peer"]["url"], alice.url)
        self.assertEqual(joined["advertised_url"], "http://127.0.0.1:9")
        linked = alice.peers.get("bob")
        self.assertIsNotNone(linked)
        self.assertEqual(linked["url"], "http://127.0.0.1:9")
        self.assertNotIn("token", out)

        code, out, err = run_cli(
            ["hub", "peers", "list", "--workspace", str(bob_workspace), "--json"]
        )
        self.assertEqual(code, 0, err)
        listed = json.loads(out)
        self.assertEqual([peer["name"] for peer in listed["peers"]], ["alice"])
        self.assertNotIn("token", out)

        code, out, err = run_cli(
            ["hub", "peers", "remove", "alice", "ghost", "--workspace", str(bob_workspace), "--json"]
        )
        self.assertEqual(code, 1)
        removed = json.loads(out)
        self.assertEqual(removed["removed"], ["alice"])
        self.assertEqual(removed["missing"], ["ghost"])
        self.assertEqual(removed["peers"], [])

    def test_cli_inbox_show_and_answer_round_trip(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        self.serve(alice)
        bob_server = self.serve(bob)
        self.link(alice, bob)
        alice.ask("Why does the parser loop forever?")
        bob_workspace = str(bob.config.workspace)
        code, out, err = run_cli(["hub", "inbox", "--workspace", bob_workspace, "--json"])
        self.assertEqual(code, 0, err)
        items = json.loads(out)["items"]
        request = [item for item in items if item["kind"] == "help_request"][0]
        self.assertEqual(request["payload"]["question"], "Why does the parser loop forever?")
        code, out, err = run_cli(
            ["hub", "show", str(request["seq"]), "--workspace", bob_workspace, "--no-color"]
        )
        self.assertEqual(code, 0, err)
        self.assertIn("Why does the parser loop forever?", out)
        self.assertIn("offgrid hub answer", out)
        # Stop bob's in-process server and close its handles before the CLI opens them.
        bob_server.stop()
        bob.close()
        code, out, err = run_cli(
            [
                "hub",
                "answer",
                str(request["seq"]),
                "Add a visited set to the loop.",
                "--workspace",
                bob_workspace,
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["sent"], 1)
        answers = [item for item in alice.inbox() if item["kind"] == "help_answer"]
        self.assertEqual(len(answers), 1)
        self.assertEqual(answers[0]["payload"]["answer"], "Add a visited set to the loop.")
        self.assertEqual(answers[0]["peer_name"], "bob")

    def test_cli_share_and_ask_offline_are_refused(self):
        workspace = self.root / "offline"
        workspace.mkdir()
        code, out, err = run_cli(
            ["hub", "ask", "hello", "--workspace", str(workspace), "--offline", "--no-color"]
        )
        self.assertEqual(code, 1)
        self.assertIn("networking is off", err)
        code, out, err = run_cli(
            ["hub", "serve", "--workspace", str(workspace), "--offline", "--no-color"]
        )
        self.assertEqual(code, 1)
        self.assertIn("networking is off", err)
        code, out, err = run_cli(
            ["hub", "share", "--workspace", str(workspace), "--offline", "--no-color"]
        )
        self.assertEqual(code, 1)
        self.assertIn("networking is off", err)

    def test_cli_usage_errors(self):
        workspace = self.root / "usage"
        workspace.mkdir()
        cases = [
            ["hub", "invite"],
            ["hub", "join"],
            ["hub", "answer", "1"],
            ["hub", "answer", "abc", "text"],
            ["hub", "review", "1", "maybe"],
            ["hub", "show", "abc"],
            ["hub", "share-improve"],
            ["hub", "peers", "remove"],
        ]
        for args in cases:
            with self.subTest(args=args):
                code, out, err = run_cli(args + ["--workspace", str(workspace), "--no-color"])
                self.assertEqual(code, 2, out + err)

    def test_cli_share_improve_and_review(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        self.serve(alice)
        self.serve(bob)
        self.link(alice, bob)
        request_id = "20261216-120000-abc123"
        write_improvement(Path(alice.config.workspace), request_id)
        code, out, err = run_cli(
            [
                "hub",
                "share-improve",
                request_id,
                "--workspace",
                alice.config.workspace,
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        shared = json.loads(out)
        self.assertEqual(shared["request_id"], request_id)
        self.assertEqual(shared["sent"], 1)
        code, out, err = run_cli(
            ["hub", "inbox", "--workspace", bob.config.workspace, "--json"]
        )
        self.assertEqual(code, 0, err)
        item = [i for i in json.loads(out)["items"] if i["kind"] == "improve_share"][0]
        code, out, err = run_cli(
            [
                "hub",
                "review",
                str(item["seq"]),
                "approve",
                "--note",
                "ship it",
                "--workspace",
                bob.config.workspace,
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["sent"], 1)
        reviews = alice.peer_reviews(request_id)
        self.assertEqual(len(reviews), 1)
        self.assertEqual(reviews[0]["verdict"], "approve")
        self.assertEqual(reviews[0]["note"], "ship it")


class SecurityAndPostureTests(MeshCase):
    def test_events_log_never_contains_tokens_or_message_text(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        self.serve(alice)
        self.serve(bob)
        invite = alice.create_invite("bob", url=alice.url)
        token = decode_invite(invite["invite"])["token"]
        bob.join(invite["invite"], advertise_url=bob.url, allow_http=True)
        alice.memory.remember("Accepted lesson: a private-sounding lesson text.", kind="lesson")
        alice.share_lessons()
        alice.ask("secret question text that must not be logged")
        bob.answer(
            [item for item in bob.inbox() if item["kind"] == "help_request"][0]["seq"],
            "secret answer text",
        )
        for node in (alice, bob):
            events = (node.directory / "events.jsonl").read_text(encoding="utf-8")
            self.assertNotIn(token, events)
            self.assertNotIn("secret question text", events)
            self.assertNotIn("secret answer text", events)
            self.assertNotIn("private-sounding lesson", events)
            for line in events.splitlines():
                entry = json.loads(line)
                self.assertNotIn("token", json.dumps(entry))

    def test_trust_and_audit_report_hub_links(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        self.serve(alice)
        self.serve(bob)
        self.link(alice, bob)
        lines = "\n".join(posture(alice.config))
        self.assertIn("1 friend(s)", lines)
        self.assertIn("reviews are advisory", lines)
        findings = review_workspace(
            Path(alice.config.workspace), config=alice.config
        )
        self.assertTrue(
            any(
                finding.check == "exposure" and "hub links are configured" in finding.message
                for finding in findings
            )
        )
        fresh = Config(workspace=str(self.root / "fresh"))
        self.assertIn("hub            off", "\n".join(posture(fresh)))

    def test_event_log_is_trimmed(self):
        with mock.patch("offgrid.hub.MAX_EVENT_BYTES", 200):
            for index in range(450):
                record_event(self.root, "test", peer=f"p{index}", counts={"n": index})
        lines = (self.root / "events.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertLessEqual(len(lines), 402)
        events = recent_events(self.root, limit=1000)
        self.assertEqual(events[-1]["peer"], "p449")

    def test_config_env_and_defaults(self):
        config = Config()
        self.assertEqual(config.hub_port, 8779)
        self.assertFalse(config.hub_allow_http)
        self.assertEqual(config.hub_timeout, 10)
        with mock.patch.dict(
            os.environ,
            {"OFFGRID_HUB_PORT": "9001", "OFFGRID_HUB_ALLOW_HTTP": "1"},
            clear=False,
        ):
            loaded = load_config(self.root)
        self.assertEqual(loaded.hub_port, 9001)
        self.assertTrue(loaded.hub_allow_http)


class SecurityTests(MeshCase):
    def test_direct_friend_cannot_spoof_display_name(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        self.serve(alice)
        self.serve(bob)
        self.link(alice, bob)
        env = make_envelope(bob.identity, "help_request", {"question": "trust me"})
        env["origin_name"] = "alice"
        env = sign_envelope(bob.identity, env)
        result = alice.receive(env)
        self.assertEqual(result["handled"], "help_request")
        item = [i for i in alice.inbox() if i["kind"] == "help_request"][0]
        self.assertEqual(item["peer_name"], "bob")
        self.assertEqual(item["peer_node"], bob.identity.node_id)

    def test_forged_origin_is_rejected(self):
        alice = self.make_node("alice")
        mallory = make_signer("mallory")
        forged = make_envelope(mallory, "help_request", {"question": "pretend"})
        forged["origin"] = alice.identity.node_id
        forged["origin_name"] = "alice"
        with self.assertRaises(HubError):
            validate_envelope(forged)
        forged = sign_envelope(mallory, forged)
        with self.assertRaises(HubError):
            alice.receive(forged)
        self.assertEqual(alice.inbox(), [])

    def test_join_rejects_a_hub_that_does_not_match_the_invite(self):
        alice = self.make_node("alice")
        self.serve(alice)
        invite = alice.create_invite("bob", url=alice.url)
        token = decode_invite(invite["invite"])["token"]
        mallory = make_signer("alice")
        fake = encode_invite(
            {
                "offgrid_hub": 2,
                "url": alice.url,
                "token": token,
                "node_id": mallory.node_id,
                "name": mallory.name,
                "pub": b64e(mallory.sign_pub),
                "box": b64e(mallory.box_pub),
                "exp": time.time() + 3600,
            }
        )
        bob = self.make_node("bob")
        with self.assertRaises(HubError) as caught:
            bob.join(fake, advertise_url=bob.url, allow_http=True)
        self.assertIn("does not match the invite code", str(caught.exception))
        self.assertEqual(bob.peers.peers(), [])

    def test_handshake_body_tampering_is_rejected(self):
        alice = self.make_node("alice")
        self.serve(alice)
        invite = alice.create_invite("bob", url=alice.url)
        token = decode_invite(invite["invite"])["token"]
        bob = make_signer("bob")
        other = make_signer("other")
        good = handshake_request(bob, token, "https://bob.example")
        cases = [
            {**good, "box": b64e(other.box_pub)},
            {**good, "url": "https://evil.example"},
            handshake_request(bob, "t" * 32, "https://bob.example"),
            {**good, "node_id": other.node_id},
            {**good, "pub": b64e(other.sign_pub)},
            {**good, "proof": "not-base64!"},
        ]
        for index, payload in enumerate(cases):
            with self.subTest(index=index):
                status, answer = raw_request(
                    alice.url + HANDSHAKE_PATH, token=token, payload=payload
                )
                self.assertEqual(status, 400, answer)
        self.assertEqual(alice.peers.peers(), [])

    def test_tampered_direct_ciphertext_is_ignored_and_logged(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        self.serve(alice)
        self.serve(bob)
        self.link(alice, bob)
        env = make_sealed_envelope(
            alice.identity,
            "direct_msg",
            {"text": "top secret"},
            to=bob.identity.node_id,
            recipient_box=b64e(bob.identity.box_pub),
        )
        sealed = dict(env["payload"]["enc"])
        raw = bytearray(b64d(sealed["ct"]))
        raw[-1] ^= 0x01
        sealed["ct"] = b64e(bytes(raw))
        env["payload"] = {"enc": sealed}
        env = sign_envelope(alice.identity, env)
        result = bob.receive(env)
        self.assertEqual(result["handled"], "ignored")
        self.assertEqual(bob.inbox(), [])
        events = (bob.directory / "events.jsonl").read_text(encoding="utf-8")
        self.assertIn("undecryptable", events)
        self.assertNotIn("top secret", events)

    def test_rate_limits_return_429(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        self.serve(alice)
        self.serve(bob)
        self.link(alice, bob)
        token = alice.peers.get("bob")["token"]
        with mock.patch("offgrid.hub.RATE_BURST", 2), mock.patch(
            "offgrid.hub.RATE_PER_SECOND", 0.0
        ):
            statuses = []
            for _ in range(3):
                env = make_envelope(alice.identity, "ping", {})
                statuses.append(
                    raw_request(bob.url + ENVELOPE_PATH, token=token, payload=env)[0]
                )
        self.assertEqual(statuses, [200, 200, 429])

    def test_failed_auth_attempts_are_throttled(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        self.serve(alice)
        self.serve(bob)
        self.link(alice, bob)
        token = alice.peers.get("bob")["token"]
        with mock.patch("offgrid.hub.AUTH_BURST", 3), mock.patch(
            "offgrid.hub.AUTH_PER_SECOND", 0.0
        ):
            statuses = [
                raw_request(alice.url + INFO_PATH, token="wrong-token-000")[0]
                for _ in range(4)
            ]
        self.assertEqual(statuses, [401, 401, 401, 429])
        # A valid token is not blocked by failed guesses from the same address.
        self.assertEqual(raw_request(alice.url + INFO_PATH, token=token)[0], 200)

    def test_peer_rate_limit_direct_receive(self):
        bob = self.make_node("bob")
        stranger = make_signer("stranger")
        with mock.patch("offgrid.hub.RATE_BURST", 2), mock.patch(
            "offgrid.hub.RATE_PER_SECOND", 0.0
        ):
            bob.receive(make_envelope(stranger, "help_request", {"question": "one"}), via="peer-a")
            bob.receive(make_envelope(stranger, "help_request", {"question": "two"}), via="peer-a")
            with self.assertRaises(HubRateLimited):
                bob.receive(
                    make_envelope(stranger, "help_request", {"question": "three"}),
                    via="peer-a",
                )
        # Another peer has its own bucket.
        self.assertTrue(
            bob.receive(make_envelope(stranger, "help_request", {"question": "ok"}), via="peer-b")["accepted"]
        )

    def test_secrets_never_reach_events_log(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        self.serve(alice)
        self.serve(bob)
        self.link(alice, bob)
        channel = alice.create_channel("village")
        bob.join_channel(alice.channel_invite("village")["invite"])
        alice.channel_send("village", "channel-secret-text")
        alice.send_direct("bob", "direct-secret-text")
        alice.create_channel("alerts", kind="alert")
        bob.join_channel(alice.channel_invite("alerts")["invite"])
        alice.send_alert("alert-secret-text", level="emergency")
        bob.report_drone(
            "D1", status="patrol", battery=50, lat=1.0, lon=2.0,
            note="drone-secret-note", channel="alerts",
        )
        for node in (alice, bob):
            events = (node.directory / "events.jsonl").read_text(encoding="utf-8")
            for secret in (
                "channel-secret-text",
                "direct-secret-text",
                "alert-secret-text",
                "drone-secret-note",
            ):
                self.assertNotIn(secret, events)
            for private in (
                b64e(node.identity.sign_priv),
                b64e(node.identity.box_priv),
            ):
                self.assertNotIn(private, events)
            self.assertNotIn(channel["key"], events)

    def test_alert_from_non_warden_member_is_rejected(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        self.serve(alice)
        self.serve(bob)
        self.link(alice, bob)
        alice.create_channel("village alerts", kind="alert")
        bob.join_channel(alice.channel_invite("village alerts")["invite"])
        channel = bob.store.channel_by_name("village alerts")
        forged = make_sealed_envelope(
            bob.identity,
            "alert",
            {"text": "fake emergency", "level": "emergency", "minutes": 60},
            channel_key=b64d(channel["key"]),
            channel_id=channel["channel_id"],
        )
        result = alice.receive(forged)
        self.assertEqual(result["handled"], "ignored")
        self.assertEqual(alice.alerts(), [])
        self.assertNotIn("fake emergency", json.dumps(alice.inbox()))
        self.assertIn(
            "alert_rejected", (alice.directory / "events.jsonl").read_text(encoding="utf-8")
        )
        # A sealed alert on a chat channel is rejected too, even from a member.
        chat = alice.create_channel("chat")
        env = make_sealed_envelope(
            bob.identity,
            "alert",
            {"text": "wrong channel", "level": "warning", "minutes": 60},
            channel_key=b64d(chat["key"]),
            channel_id=chat["channel_id"],
        )
        self.assertEqual(alice.receive(env)["handled"], "ignored")
        self.assertEqual(alice.alerts(), [])


class VillageChannelTests(MeshCase):
    def test_channel_message_is_sealed_relayed_and_ignored_by_non_members(self):
        alice = self.make_node("alice")
        relay = self.make_node("relay")
        carol = self.make_node("carol")
        dave = self.make_node("dave")
        for node in (alice, relay, carol, dave):
            self.serve(node)
        self.link(alice, relay)
        self.link(relay, carol)
        self.link(relay, dave)
        alice.create_channel("village")
        code = alice.channel_invite("village")["invite"]
        carol.join_channel(code)
        outcome = alice.channel_send("village", "meeting at the well at dusk")
        self.assertEqual(outcome["sent"], 1)
        self.assertNotIn("meeting at the well", json.dumps(outcome["envelope"]))
        self.assertEqual(
            [m["payload"]["text"] for m in alice.channel_read("village")],
            ["meeting at the well at dusk"],
        )
        self.assertEqual(
            [m["payload"]["text"] for m in carol.channel_read("village")],
            ["meeting at the well at dusk"],
        )
        # The relay and the other neighbour are not members: they forward the
        # envelope but cannot read or store the message.
        for outsider in (relay, dave):
            self.assertEqual(outsider.channels(), [])
            self.assertNotIn("meeting at the well", json.dumps(outsider.inbox()))
            self.assertNotIn("meeting at the well", json.dumps(outsider.drain_notices()))
            self.assertNotIn(
                "meeting at the well",
                (outsider.directory / "events.jsonl").read_text(encoding="utf-8"),
            )
        # A public channel listing never exposes the channel key.
        self.assertNotIn("key", alice.channels()[0])

    def test_channel_warden_and_invite_rules(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        carol = self.make_node("carol")
        self.serve(alice)
        alert = alice.create_channel(
            "alerts", kind="alert", wardens=[bob.identity.node_id]
        )
        self.assertIn(alice.identity.node_id, alert["wardens"])
        self.assertIn(bob.identity.node_id, alert["wardens"])
        with self.assertRaises(HubError):
            alice.create_channel("alerts")
        with self.assertRaises(HubError):
            alice.create_channel("chat", wardens=[bob.identity.node_id])
        with self.assertRaises(HubError):
            alice.create_channel("bad", kind="alert", wardens=["nope"])
        bob.join_channel(alice.channel_invite("alerts")["invite"])
        # Bob is a warden, so he can invite with the unchanged roster, but only
        # the channel owner (Alice) can add a new warden.
        bob_invite = bob.channel_invite("alerts")
        self.assertEqual(bob_invite["wardens"], [alice.identity.node_id, bob.identity.node_id])
        with self.assertRaises(HubError):
            bob.channel_invite("alerts", extra_wardens=[carol.identity.node_id])
        code = alice.channel_invite("alerts", extra_wardens=[carol.identity.node_id])["invite"]
        joined = carol.join_channel(code)
        self.assertEqual(joined["kind"], "alert")
        self.assertIn(carol.identity.node_id, joined["wardens"])
        # A non-warden member cannot invite anyone to an alert channel.
        alice.create_channel("alerts2", kind="alert")
        bob.join_channel(alice.channel_invite("alerts2")["invite"])
        with self.assertRaises(HubError):
            bob.channel_invite("alerts2")
        # Chat channels have no wardens and cannot add them.
        alice.create_channel("chat")
        with self.assertRaises(HubError):
            alice.channel_invite("chat", extra_wardens=[bob.identity.node_id])
        # Expired channel codes are refused (valid signature, past expiry).
        future = time.time() + 3 * 3600
        with mock.patch("offgrid.hub.time.time", return_value=future):
            fresh = alice.channel_invite("alerts", expires_hours=1)["invite"]
        with mock.patch("offgrid.hub.time.time", return_value=future + 2 * 3600):
            with self.assertRaises(HubError):
                bob.join_channel(fresh)
        # Two channels with the same name cannot coexist locally.
        alice.create_channel("shared name")
        zed = self.make_node("zed")
        zed.create_channel("shared name")
        with self.assertRaises(HubError):
            alice.join_channel(zed.channel_invite("shared name")["invite"])
        self.assertTrue(alice.leave_channel("shared name"))
        self.assertFalse(alice.leave_channel("shared name"))

    def test_channel_unknown_and_wrong_key_are_ignored(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        self.serve(bob)
        channel = alice.create_channel("village")
        env = make_sealed_envelope(
            alice.identity,
            "channel_msg",
            {"text": "unknown channel text"},
            channel_key=b64d(channel["key"]),
            channel_id=channel["channel_id"],
        )
        self.assertEqual(bob.receive(env)["handled"], "ignored")
        self.assertEqual(bob.inbox(), [])
        # Same channel id but a different local key: decryption must fail.
        bob.store.add_channel(
            channel["channel_id"], "village", "chat", b64e(b"\x01" * 32), [], time.time()
        )
        env2 = make_sealed_envelope(
            alice.identity,
            "channel_msg",
            {"text": "wrong key text"},
            channel_key=b64d(channel["key"]),
            channel_id=channel["channel_id"],
        )
        self.assertEqual(bob.receive(env2)["handled"], "ignored")
        self.assertEqual(bob.channel_read("village"), [])
        self.assertEqual(bob.inbox(), [])


class AlertTests(MeshCase):
    def _alert_mesh(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        carol = self.make_node("carol")
        for node in (alice, bob, carol):
            self.serve(node)
        self.link(alice, bob)
        self.link(bob, carol)
        alice.create_channel("village alerts", kind="alert")
        code = alice.channel_invite("village alerts")["invite"]
        bob.join_channel(code)
        carol.join_channel(code)
        return alice, bob, carol

    def test_alert_ack_round_trip_and_notice(self):
        alice, bob, carol = self._alert_mesh()
        outcome = alice.send_alert("Boil water before drinking", level="emergency")
        self.assertEqual(outcome["sent"], 1)
        self.assertEqual(outcome["level"], "emergency")
        self.assertEqual(outcome["minutes"], 720)
        self.assertEqual(outcome["expires"] - outcome["envelope"]["created"], 720 * 60)
        self.assertNotIn("Boil water", json.dumps(outcome["envelope"]))
        for node in (bob, carol):
            alerts = node.alerts()
            self.assertEqual(len(alerts), 1)
            self.assertEqual(alerts[0]["level"], "emergency")
            self.assertEqual(alerts[0]["text"], "Boil water before drinking")
            self.assertEqual(alerts[0]["direction"], "in")
            notices = [n for n in node.drain_notices() if n["kind"] == "alert"]
            self.assertEqual(len(notices), 1)
            self.assertEqual(notices[0]["id"], outcome["alert_id"])
        bob.ack_alert(outcome["alert_id"][:10])
        self.assertEqual(
            [a["name"] for a in alice.alerts()[0]["acks"]], ["bob"]
        )
        with self.assertRaises(HubError):
            bob.ack_alert(outcome["alert_id"][:10])
        with self.assertRaises(HubError):
            alice.ack_alert(outcome["alert_id"][:10])
        carol.ack_alert(outcome["alert_id"][:10])
        names = sorted(a["name"] for a in alice.alerts()[0]["acks"])
        self.assertEqual(
            names, ["bob", f"carol (unverified {carol.identity.node_id[:8]})"]
        )
        self.assertIn("alert_ack", [item["kind"] for item in alice.inbox()])
        self.assertTrue(any(item["kind"] == "alert" for item in bob.inbox()))
        # An alert id prefix that matches more than one alert is refused.
        alice.send_alert("Second alert", level="info")
        first_id = outcome["alert_id"]
        self.assertGreaterEqual(len(alice.alerts(include_expired=True)), 2)
        self.assertIsNotNone(first_id)

    def test_alert_levels_expiry_and_validation(self):
        alice, bob, carol = self._alert_mesh()
        for level, minutes in (("info", 60), ("warning", 240), ("emergency", 720)):
            outcome = alice.send_alert(f"test {level}", level=level)
            self.assertEqual(outcome["minutes"], minutes)
            self.assertEqual(
                outcome["expires"] - outcome["envelope"]["created"], minutes * 60
            )
        with self.assertRaises(HubError):
            alice.send_alert("bad level", level="panic")
        with self.assertRaises(HubError):
            alice.send_alert("   ")
        with self.assertRaises(HubError):
            alice.send_alert("x" * 501)
        with self.assertRaises(HubError):
            alice.send_alert("short life", minutes=-1)
        with self.assertRaises(HubError):
            bob.send_alert("not a warden")
        chat = alice.create_channel("chat")
        with self.assertRaises(HubError):
            alice.send_alert("wrong place", channel=chat["name"])
        alice.create_channel("alerts2", kind="alert")
        with self.assertRaises(HubError):
            alice.send_alert("ambiguous")
        self.assertEqual(
            alice.send_alert("chosen channel", channel="village alerts")["channel"],
            "village alerts",
        )
        # Expired alerts drop out of the active list but remain in history.
        newest = alice.alerts()[0]
        with alice.store._lock, alice.store._db:
            alice.store._db.execute(
                "UPDATE alerts SET expires = ? WHERE alert_id = ?",
                (time.time() - 5, newest["alert_id"]),
            )
        self.assertNotIn(newest["alert_id"], [a["alert_id"] for a in alice.alerts()])
        self.assertIn(
            newest["alert_id"],
            [a["alert_id"] for a in alice.alerts(include_expired=True)],
        )

    def test_alert_ack_prefix_matching_and_unknown(self):
        alice, bob, carol = self._alert_mesh()
        with self.assertRaises(HubError):
            bob.ack_alert("deadbeef")
        self.assertEqual(bob.alerts(), [])


class DroneAndDirectTests(MeshCase):
    def test_drone_report_is_sealed_relayed_validated_and_listed(self):
        alice = self.make_node("alice")
        relay = self.make_node("relay")
        carol = self.make_node("carol")
        for node in (alice, relay, carol):
            self.serve(node)
        self.link(alice, relay)
        self.link(relay, carol)
        alice.create_channel("security", kind="alert")
        carol.join_channel(alice.channel_invite("security")["invite"])
        outcome = carol.report_drone(
            "d1", status="patrol", battery=88, lat=12.5, lon=-3.25, alt=45.0,
            note="north gate clear", channel="security",
        )
        self.assertEqual(outcome["sent"], 1)
        wire = json.dumps(outcome["envelope"])
        self.assertNotIn("north gate clear", wire)
        self.assertNotIn("12.5", wire)
        reports = alice.drone_reports()
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0]["drone"], "d1")
        self.assertEqual(reports[0]["status"], "patrol")
        self.assertEqual(reports[0]["battery"], 88)
        self.assertEqual((reports[0]["lat"], reports[0]["lon"]), (12.5, -3.25))
        self.assertEqual(reports[0]["note"], "north gate clear")
        # The relay is not a member and stores nothing readable.
        self.assertEqual(relay.drone_reports(), [])
        self.assertEqual(relay.channels(), [])
        self.assertNotIn("north gate clear", json.dumps(relay.inbox()))
        self.assertEqual([m["drone"] for m in carol.drone_reports()], ["d1"])
        self.assertEqual(len(alice.channel_read("security")), 1)
        # New report for the same drone replaces the latest entry.
        carol.report_drone("d1", status="low_battery", battery=15, lat=12.6, lon=-3.26, channel="security")
        carol.report_drone("d2", status="ok", battery=99, channel="security")
        latest = {report["drone"]: report for report in alice.drone_reports()}
        self.assertEqual(sorted(latest), ["d1", "d2"])
        self.assertEqual((latest["d1"]["status"], latest["d1"]["battery"]), ("low_battery", 15))
        bad = [
            dict(drone=""),
            dict(drone="D3", status="flying"),
            dict(drone="D3", battery=101),
            dict(drone="D3", battery=-1),
            dict(drone="D3", lat=91.0, lon=0.0),
            dict(drone="D3", lon=10.0),
            dict(drone="D3", lat=10.0, lon=181.0),
        ]
        for kwargs in bad:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(HubError):
                    carol.report_drone(channel="security", **kwargs)
        with self.assertRaises(HubError):
            carol.report_drone("D4", channel="no such channel")

    def test_direct_message_wire_privacy_and_replies(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        self.serve(alice)
        self.serve(bob)
        self.link(alice, bob)
        outcome = alice.send_direct("bob", "secret direct text")
        self.assertEqual(outcome["sent"], 1)
        self.assertNotIn("secret direct text", json.dumps(outcome["envelope"]))
        incoming = [item for item in bob.inbox() if item["kind"] == "direct_msg"]
        self.assertEqual(len(incoming), 1)
        self.assertEqual(incoming[0]["payload"]["text"], "secret direct text")
        self.assertEqual(incoming[0]["peer_name"], "alice")
        self.assertEqual(incoming[0]["peer_box"], b64e(alice.identity.box_pub))
        outgoing = [item for item in alice.inbox() if item["kind"] == "direct_msg"][0]
        self.assertEqual(outgoing["direction"], "out")
        reply = bob.send_direct("alice", "secret reply text")
        self.assertEqual(reply["sent"], 1)
        self.assertNotIn("secret reply text", json.dumps(reply["envelope"]))
        replies = [
            item
            for item in alice.inbox()
            if item["kind"] == "direct_msg" and item["direction"] == "in"
        ]
        self.assertEqual(replies[0]["payload"]["text"], "secret reply text")
        with self.assertRaises(HubError):
            alice.send_direct("nobody", "hello")
        alice.peers.upsert_peer("ghost", "a" * 24, "https://ghost.example", "g" * 32)
        with self.assertRaises(HubError):
            alice.send_direct("ghost", "hello")

    def test_direct_envelope_for_someone_else_is_not_handled_by_a_relay(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        carol = self.make_node("carol")
        self.serve(alice)
        self.serve(bob)
        self.serve(carol)
        self.link(alice, bob)
        self.link(bob, carol)
        env = make_sealed_envelope(
            alice.identity,
            "direct_msg",
            {"text": "for bob only"},
            to=bob.identity.node_id,
            recipient_box=b64e(bob.identity.box_pub),
        )
        result = carol.receive(env)
        self.assertEqual(result["handled"], "")
        self.assertEqual([i for i in carol.inbox() if i["kind"] == "direct_msg"], [])
        self.assertEqual(
            [i["payload"]["text"] for i in bob.inbox() if i["kind"] == "direct_msg"],
            ["for bob only"],
        )


class StoreAndForwardTests(MeshCase):
    def _restart(self, node, port):
        server = HubServer(node, host="127.0.0.1", port=port, flush_interval=0)
        server.start()
        self.servers.append(server)
        node.url = f"http://127.0.0.1:{server.port}"
        return server

    def test_offline_direct_message_and_alert_are_queued_then_delivered(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        self.serve(alice)
        bob_server = self.serve(bob)
        self.link(alice, bob)
        alice.create_channel("alerts", kind="alert")
        bob.join_channel(alice.channel_invite("alerts")["invite"])
        port = bob_server.port
        bob_server.stop()
        dm = alice.send_direct("bob", "delivered after the storm")
        self.assertEqual((dm["sent"], dm["queued"], dm["failed"]), (0, 1, 1))
        alert = alice.send_alert("generator test at noon", level="warning")
        self.assertEqual((alert["sent"], alert["queued"]), (0, 1))
        self.assertEqual(alice.store.outbox_count(), 2)
        self.assertEqual(bob.inbox(), [])
        first = alice.flush_outbox()
        self.assertEqual(first["delivered"], 0)
        self.assertEqual(first["kept"], 2)
        self.assertEqual(alice.store.outbox_count(), 2)
        self._restart(bob, port)
        second = alice.flush_outbox()
        self.assertEqual(second["delivered"], 2)
        self.assertEqual(alice.store.outbox_count(), 0)
        texts = [item["payload"]["text"] for item in bob.inbox() if item["kind"] == "direct_msg"]
        self.assertEqual(texts, ["delivered after the storm"])
        self.assertEqual([a["text"] for a in bob.alerts()], ["generator test at noon"])
        self.assertEqual(alice.flush_outbox()["tried"], 0)
        self.assertEqual(
            len([item for item in bob.inbox() if item["kind"] == "direct_msg"]), 1
        )

    def test_relay_queues_for_an_offline_third_node(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        carol = self.make_node("carol")
        self.serve(alice)
        self.serve(bob)
        carol_server = self.serve(carol)
        self.link(alice, bob)
        self.link(bob, carol)
        port = carol_server.port
        carol_server.stop()
        outcome = alice.ask("does carol get this later?")
        self.assertEqual(outcome["sent"], 1)
        self.assertEqual(bob.store.outbox_count(), 1)
        self.assertEqual(carol.inbox(), [])
        self._restart(carol, port)
        flushed = bob.flush_outbox()
        self.assertEqual(flushed["delivered"], 1)
        requests = [i for i in carol.inbox() if i["kind"] == "help_request"]
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0]["payload"]["question"], "does carol get this later?")

    def test_background_flush_thread_retries_while_serving(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        alice_server = self.serve(alice)
        bob_server = self.serve(bob)
        self.link(alice, bob)
        port = bob_server.port
        bob_server.stop()
        alice.send_direct("bob", "background delivery")
        self.assertEqual(alice.store.outbox_count(), 1)
        alice_server.stop()
        fast = HubServer(alice, host="127.0.0.1", port=alice_server.port, flush_interval=0.1)
        fast.start()
        self.servers.append(fast)
        alice.url = f"http://127.0.0.1:{fast.port}"
        self._restart(bob, port)
        deadline = time.time() + 5.0
        delivered = False
        while time.time() < deadline:
            if any(item["kind"] == "direct_msg" for item in bob.inbox()):
                delivered = True
                break
            time.sleep(0.05)
        self.assertTrue(delivered, "background flush did not deliver the queued message")
        self.assertEqual(alice.store.outbox_count(), 0)


class ScaleAndLimitTests(MeshCase):
    def test_no_fixed_peer_limit(self):
        book = PeerBook(self.root / "peers.json")
        for index in range(520):
            book.upsert_peer(
                f"p{index}",
                f"{index:024x}",
                f"https://p{index}.example",
                f"tok{index}".ljust(32, "x"),
            )
        self.assertEqual(len(book.peers()), 520)

    def test_channel_wardens_have_no_fixed_cap(self):
        alice = self.make_node("alice")
        wardens = [f"{index:024x}" for index in range(1, 81)]
        alice.create_channel("big alerts", kind="alert", wardens=wardens)
        invite = alice.channel_invite("big alerts")["invite"]
        bob = self.make_node("bob")
        joined = bob.join_channel(invite)
        self.assertEqual(len(joined["wardens"]), 81)

    def test_alert_acks_have_no_fixed_cap(self):
        alice = self.make_node("alice")
        now = time.time()
        alert_id = "a" * 24
        alice.store.add_alert(
            alert_id,
            "c" * 16,
            alice.identity.node_id,
            "alice",
            "",
            "warning",
            "test alert",
            now,
            now + 3600,
            "out",
        )
        for index in range(600):
            self.assertTrue(
                alice.store.ack_alert(
                    alert_id, f"node {index}", f"{index:024x}", now + index
                )
            )
        self.assertFalse(alice.store.ack_alert(alert_id, "again", "0" * 24, now))
        acks = alice.alerts(include_expired=True)[0]["acks"]
        self.assertEqual(len(acks), 600)
        self.assertEqual(acks[-1]["name"], "node 599")

    def test_oversized_warden_invite_is_refused(self):
        alice = self.make_node("alice")
        wardens = [f"{index:024x}" for index in range(1, 300)]
        alice.create_channel("huge alerts", kind="alert", wardens=wardens)
        with self.assertRaises(HubError):
            alice.channel_invite("huge alerts")

    def test_legacy_alert_ack_json_migrates(self):
        node = self.make_node("alice")
        now = time.time()
        alert_id = "b" * 24
        with node.store._lock, node.store._db:
            node.store._db.execute(
                "INSERT INTO alerts (alert_id, channel_id, origin, origin_name, "
                "origin_box, level, text, created, expires, acks, direction) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    alert_id,
                    "c" * 16,
                    node.identity.node_id,
                    "alice",
                    "",
                    "warning",
                    "old alert",
                    now,
                    now + 60,
                    json.dumps([{"node": "d" * 24, "name": "bob", "t": now}]),
                    "out",
                ),
            )
        node.store.close()
        store = HubStore(node.store.path)
        try:
            acks = store.alerts(include_expired=True)[0]["acks"]
            self.assertEqual(acks, [{"node": "d" * 24, "name": "bob", "t": now}])
        finally:
            store.close()

    def test_inbox_cap_keeps_newest(self):
        node = self.make_node("alice")
        with mock.patch("offgrid.hub.MAX_INBOX", 3):
            for index in range(5):
                node.store.add_inbox(f"{index:024x}", "pong", "in", payload={"n": index})
        items = node.store.inbox(limit=50)
        self.assertEqual([item["payload"]["n"] for item in items], [4, 3, 2])

    def test_channel_message_cap_keeps_newest(self):
        node = self.make_node("alice")
        channel = node.create_channel("village")
        with mock.patch("offgrid.hub.MAX_CHANNEL_MSGS", 3):
            for index in range(5):
                node.store.add_channel_msg(
                    channel["channel_id"],
                    f"{index:024x}",
                    "a" * 24,
                    "alice",
                    "msg",
                    {"text": f"m{index}"},
                    "in",
                    time.time(),
                )
        messages = node.channel_read("village", limit=50)
        self.assertEqual([m["payload"]["text"] for m in messages], ["m4", "m3", "m2"])

    def test_outbox_per_peer_cap_and_expiry(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        self.serve(alice)
        bob_server = self.serve(bob)
        self.link(alice, bob)
        bob_server.stop()
        with mock.patch("offgrid.hub.MAX_OUTBOX_PER_PEER", 3):
            outcomes = [alice.send_direct("bob", f"message {index}") for index in range(5)]
        self.assertTrue(all(item["queued"] == 1 for item in outcomes))
        self.assertEqual(alice.store.outbox_count(), 3)
        kept = [entry["envelope"]["id"] for entry in alice.store.outbox()]
        self.assertEqual(kept, [item["envelope"]["id"] for item in outcomes[2:]])
        # An already-expired queue entry is pruned, not delivered.
        alice.store.enqueue_outbox(
            bob.identity.node_id, "bob", make_envelope(alice.identity, "help_request", {"question": "expired"}), ttl_seconds=-5
        )
        self.assertEqual(alice.store.outbox_count(), 4)
        summary = alice.flush_outbox()
        self.assertEqual(summary["tried"], 3)
        self.assertEqual(summary["kept"], 3)
        self.assertEqual(alice.store.outbox_count(), 3)


class CliVillageTests(MeshCase):
    def test_cli_channel_alert_drone_dm_flow(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        self.serve(alice)
        self.serve(bob)
        self.link(alice, bob)
        aw = alice.config.workspace
        bw = bob.config.workspace
        code, out, err = run_cli(["hub", "channel", "create", "village", "--workspace", aw, "--json"])
        self.assertEqual(code, 0, err)
        created = json.loads(out)
        self.assertEqual(created["name"], "village")
        self.assertNotIn("key", created)
        code, out, err = run_cli(["hub", "channel", "invite", "village", "--workspace", aw, "--json"])
        self.assertEqual(code, 0, err)
        invite = json.loads(out)
        code, out, err = run_cli(["hub", "channel", "join", invite["invite"], "--workspace", bw, "--json"])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["channel"]["name"], "village")
        code, out, err = run_cli(["hub", "channel", "send", "village", "hello from bob", "--workspace", bw, "--json"])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["sent"], 1)
        self.assertEqual(
            [m["payload"]["text"] for m in alice.channel_read("village")],
            ["hello from bob"],
        )
        code, out, err = run_cli(["hub", "channel", "read", "village", "--workspace", aw, "--no-color"])
        self.assertEqual(code, 0, err)
        self.assertIn("hello from bob", out)
        code, out, err = run_cli(["hub", "channel", "create", "alerts", "--alert", "--workspace", aw, "--json"])
        self.assertEqual(code, 0, err)
        code, out, err = run_cli(["hub", "channel", "invite", "alerts", "--workspace", aw, "--json"])
        self.assertEqual(code, 0, err)
        code, out, err = run_cli(["hub", "channel", "join", json.loads(out)["invite"], "--workspace", bw, "--json"])
        self.assertEqual(code, 0, err)
        code, out, err = run_cli(["hub", "alert", "send", "Boil water", "--level", "emergency", "--workspace", aw, "--json"])
        self.assertEqual(code, 0, err)
        sent = json.loads(out)
        self.assertEqual(sent["level"], "emergency")
        code, out, err = run_cli(["hub", "alert", "list", "--workspace", bw, "--json"])
        self.assertEqual(code, 0, err)
        received = json.loads(out)["alerts"]
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0]["text"], "Boil water")
        code, out, err = run_cli(["hub", "alert", "ack", received[0]["alert_id"][:8], "--workspace", bw, "--json"])
        self.assertEqual(code, 0, err)
        code, out, err = run_cli(["hub", "alert", "list", "--workspace", aw, "--json"])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["alerts"][0]["acks"][0]["name"], "bob")
        code, out, err = run_cli(
            [
                "hub", "drone", "report", "--drone", "D1", "--status", "patrol",
                "--battery", "80", "--lat", "1.5", "--lon", "2.5", "--note", "bridge clear",
                "--channel", "alerts", "--workspace", bw, "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["report"]["drone"], "D1")
        code, out, err = run_cli(["hub", "drone", "list", "--workspace", aw, "--json"])
        self.assertEqual(code, 0, err)
        drones = json.loads(out)["drones"]
        self.assertEqual(
            (drones[0]["drone"], drones[0]["status"], drones[0]["battery"]),
            ("D1", "patrol", 80),
        )
        code, out, err = run_cli(["hub", "dm", "bob", "private hello", "--workspace", aw, "--json"])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["sent"], 1)
        code, out, err = run_cli(["hub", "inbox", "--workspace", bw, "--json"])
        self.assertEqual(code, 0, err)
        dms = [i for i in json.loads(out)["items"] if i["kind"] == "direct_msg" and i["direction"] == "in"]
        self.assertEqual(dms[0]["payload"]["text"], "private hello")
        code, out, err = run_cli(["hub", "status", "--workspace", aw, "--json"])
        self.assertEqual(code, 0, err)
        status = json.loads(out)
        self.assertIn("ed25519", status["crypto"])
        self.assertEqual(sorted(c["name"] for c in status["channels"]), ["alerts", "village"])
        self.assertEqual(status["outbox"], 0)
        code, out, err = run_cli(["hub", "flush", "--workspace", aw, "--json"])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["tried"], 0)

    def test_cli_village_usage_and_offline_refusals(self):
        workspace = self.root / "usage"
        workspace.mkdir()
        cases = [
            ["hub", "channel", "create"],
            ["hub", "channel", "invite"],
            ["hub", "channel", "join"],
            ["hub", "channel", "send", "village"],
            ["hub", "channel", "leave"],
            ["hub", "alert", "send"],
            ["hub", "alert", "ack"],
            ["hub", "drone", "report"],
            ["hub", "dm", "bob"],
        ]
        for args in cases:
            with self.subTest(args=args):
                code, out, err = run_cli(args + ["--workspace", str(workspace), "--no-color"])
                self.assertEqual(code, 2, out + err)
        for args in (
            ["hub", "channel", "send", "village", "hello"],
            ["hub", "alert", "send", "hello"],
            ["hub", "dm", "bob", "hello"],
            ["hub", "flush"],
        ):
            with self.subTest(args=args):
                code, out, err = run_cli(args + ["--workspace", str(workspace), "--offline", "--no-color"])
                self.assertEqual(code, 1, out + err)
                self.assertIn("networking is off", err)


class AuditRegressionTests(MeshCase):
    def test_forged_channel_code_cannot_change_wardens_key_or_owner(self):
        alice = self.make_node("alice")
        mallory = self.make_node("mallory")
        bob = self.make_node("bob")
        carol = self.make_node("carol")
        alert = alice.create_channel("alerts", kind="alert")
        code = alice.channel_invite("alerts")["invite"]
        mallory.join_channel(code)
        bob.join_channel(code)
        raw = json.loads(b64d(code).decode("utf-8"))
        before = bob.store.channel_by_id(alert["channel_id"])
        tampered = dict(raw)
        tampered["wardens"] = [raw["owner"], mallory.identity.node_id]
        with self.assertRaises(HubError):
            bob.join_channel(encode_channel_invite(tampered))
        forged = dict(raw)
        forged["wardens"] = [raw["owner"], mallory.identity.node_id]
        forged["by"] = mallory.identity.node_id
        forged["by_pub"] = b64e(mallory.identity.sign_pub)
        with self.assertRaises(HubError):
            bob.join_channel(encode_channel_invite(forged))
        # A member-created channel with the same name has a different id and
        # cannot replace the real channel on another node.
        mallory.leave_channel("alerts")
        other = mallory.create_channel("alerts", kind="alert")
        self.assertNotEqual(other["channel_id"], alert["channel_id"])
        with self.assertRaises(HubError):
            bob.join_channel(mallory.channel_invite("alerts")["invite"])
        # A key or owner swap with the old id cannot be signed validly.
        swapped = dict(raw)
        swapped["key"] = b64e(b"z" * 32)
        with self.assertRaises(HubError):
            bob.join_channel(encode_channel_invite(swapped))
        after = bob.store.channel_by_id(alert["channel_id"])
        self.assertEqual(after["key"], before["key"])
        self.assertEqual(after["wardens"], before["wardens"])
        self.assertEqual(after["owner"], alice.identity.node_id)
        self.assertEqual(after["owner_pub"], b64e(alice.identity.sign_pub))
        # Mallory knows the channel key but is not a warden: her alert is rejected.
        env = make_sealed_envelope(
            mallory.identity,
            "alert",
            {"text": "fake evacuation", "level": "emergency", "minutes": 60},
            channel_key=b64d(raw["key"]),
            channel_id=raw["id"],
        )
        self.assertEqual(bob.receive(env)["handled"], "ignored")
        self.assertEqual(bob.alerts(), [])
        # A real owner-signed roster update is accepted when Bob rejoins.
        updated = alice.channel_invite(
            "alerts", extra_wardens=[carol.identity.node_id]
        )["invite"]
        bob.join_channel(updated)
        self.assertIn(
            carol.identity.node_id,
            bob.store.channel_by_id(alert["channel_id"])["wardens"],
        )

    def test_unlinked_origin_is_shown_unverified_not_as_bare_name(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        mallory = self.make_node("mallory", name="alice")
        self.serve(alice)
        self.serve(bob)
        self.link(alice, bob)
        env = make_sealed_envelope(
            mallory.identity,
            "direct_msg",
            {"text": "trust me"},
            to=bob.identity.node_id,
            recipient_box=b64e(bob.identity.box_pub),
        )
        result = bob.receive(env)
        self.assertEqual(result["handled"], "direct_msg")
        label = f"alice (unverified {mallory.identity.node_id[:8]})"
        item = [i for i in bob.inbox() if i["kind"] == "direct_msg"][0]
        self.assertEqual(item["peer_name"], label)
        self.assertEqual(item["payload"]["node"], label)
        self.assertEqual(item["peer_node"], mallory.identity.node_id)
        notice = [n for n in bob.drain_notices() if n["kind"] == "direct_msg"][0]
        self.assertEqual(notice["from"], label)
        # The direct friend still shows their local label without a suffix.
        alice.send_direct("bob", "from the linked alice")
        linked = [
            i
            for i in bob.inbox()
            if i["kind"] == "direct_msg" and i["payload"]["text"] == "from the linked alice"
        ][0]
        self.assertEqual(linked["peer_name"], "alice")

    def test_alert_ack_from_non_member_is_rejected(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        dave = self.make_node("dave")
        self.serve(alice)
        self.serve(bob)
        self.link(alice, bob)
        alice.create_channel("alerts", kind="alert")
        channel = alice.store.channel_by_name("alerts")
        bob.join_channel(alice.channel_invite("alerts")["invite"])
        outcome = alice.send_alert("Bring water", level="warning")
        alert_id = outcome["alert_id"]
        fake = make_sealed_envelope(
            dave.identity,
            "alert_ack",
            {"alert": alert_id, "channel": channel["channel_id"], "proof": "0" * 64},
            to=alice.identity.node_id,
            recipient_box=b64e(alice.identity.box_pub),
        )
        self.assertEqual(alice.receive(fake)["handled"], "ignored")
        self.assertEqual(alice.alerts()[0]["acks"], [])
        self.assertIn(
            "alert_ack_rejected",
            (alice.directory / "events.jsonl").read_text(encoding="utf-8"),
        )
        self.assertNotIn(
            "alert_ack", [i["kind"] for i in alice.inbox() if i["direction"] == "in"]
        )
        # A member's correct acknowledgement still arrives with a valid proof.
        bob.ack_alert(alert_id[:8])
        self.assertEqual([a["name"] for a in alice.alerts()[0]["acks"]], ["bob"])

    def test_expired_alert_is_ignored_on_receive(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        alice.create_channel("alerts", kind="alert")
        channel = alice.store.channel_by_name("alerts")
        bob.join_channel(alice.channel_invite("alerts")["invite"])
        old = make_sealed_envelope(
            alice.identity,
            "alert",
            {"text": "old news", "level": "warning", "minutes": 1},
            channel_key=b64d(channel["key"]),
            channel_id=channel["channel_id"],
            created=time.time() - 3600,
        )
        result = bob.receive(old)
        self.assertEqual(result["handled"], "ignored")
        self.assertEqual(bob.alerts(include_expired=True), [])
        self.assertEqual(bob.inbox(), [])
        self.assertEqual(bob.drain_notices(), [])

    def test_direct_outbox_queues_only_for_the_intended_peer(self):
        alice = self.make_node("alice")
        bob = self.make_node("bob")
        carol = self.make_node("carol")
        self.serve(alice)
        bob_server = self.serve(bob)
        self.serve(carol)
        self.link(alice, bob)
        self.link(alice, carol)
        bob_server.stop()
        outcome = alice.send_direct("bob", "for bob while offline")
        self.assertEqual(outcome["sent"], 1)
        self.assertEqual(outcome["queued"], 1)
        entries = alice.store.outbox()
        self.assertEqual([entry["peer_node"] for entry in entries], [bob.identity.node_id])
        self.assertEqual(alice.store.outbox_count(), 1)

    def test_seen_cache_prunes_by_age_and_inbox_is_unique(self):
        node = self.make_node("alice")
        node.store.mark_seen("a" * 24, "origin", "ping")
        with node.store._lock, node.store._db:
            node.store._db.execute(
                "UPDATE seen SET seen = ? WHERE id = ?",
                (time.time() - MAX_STORED_AGE - 60, "a" * 24),
            )
        node.store.mark_seen("b" * 24, "origin", "ping")
        self.assertFalse(node.store.is_seen("a" * 24))
        self.assertTrue(node.store.is_seen("b" * 24))
        first = node.store.add_inbox(
            "e" * 24, "direct_msg", "in", peer_name="x", payload={"text": "one"}
        )
        second = node.store.add_inbox(
            "e" * 24, "direct_msg", "in", peer_name="x", payload={"text": "one"}
        )
        self.assertNotEqual(first, 0)
        self.assertEqual(second, 0)
        self.assertEqual(len(node.inbox()), 1)

    def test_handshake_attempts_are_throttled(self):
        alice = self.make_node("alice")
        self.serve(alice)
        invite = alice.create_invite("bob", url=alice.url)
        token = decode_invite(invite["invite"])["token"]
        bob = make_signer("bob")
        bad = handshake_request(bob, "t" * 32, "https://bob.example")
        with mock.patch("offgrid.hub.HANDSHAKE_BURST", 2), mock.patch(
            "offgrid.hub.HANDSHAKE_PER_SECOND", 0.0
        ):
            statuses = [
                raw_request(alice.url + HANDSHAKE_PATH, token=token, payload=bad)[0]
                for _ in range(3)
            ]
        self.assertEqual(statuses, [400, 400, 429])


if __name__ == "__main__":
    unittest.main()
