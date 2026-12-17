"""Local LAN pairing: one-time codes, alerts, dictation and shared footage."""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import sqlite3
import stat
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from offgrid import pairing as pairing_module
from offgrid.config import Config
from offgrid.evidence import EvidenceLedger, ledger_db_path
from offgrid.keyrotation import KeyRotator, SecurityGuard, honey_dir
from offgrid.notices import NoticeBoard, notices_path
from offgrid.pairing import (
    ALERTS_NOTE,
    PAIRING_NOTE,
    PAGE_CSP,
    PAGE_HTML,
    PairingError,
    PairingServer,
    PairingService,
    PairingStateError,
    is_private_source,
    pairing_dir,
    reset_pairing,
    state_path,
)


class FakeClock:
    def __init__(self, start=1_800_000_000.0):
        self.now = float(start)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += float(seconds)


def header(headers, name):
    wanted = name.lower()
    for key, value in (headers or {}).items():
        if str(key).lower() == wanted:
            return value
    return ""


def http_json(url, token="", payload=None, method=None):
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
            return (
                response.status,
                json.loads(response.read().decode("utf-8")),
                dict(response.headers),
            )
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            body = {}
        return exc.code, body, dict(exc.headers)


def http_raw(url, token=""):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, response.read(), dict(response.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), dict(exc.headers)


def raw_http(port, method, path, body=None, headers=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        data = response.read()
        return response.status, data, dict(response.getheaders())
    finally:
        connection.close()


class IsPrivateSourceTests(unittest.TestCase):
    def test_private_lan_addresses_are_accepted(self):
        for address in (
            "10.0.0.1",
            "10.255.255.254",
            "172.16.0.1",
            "172.31.255.254",
            "192.168.0.10",
            "192.168.255.254",
            "127.0.0.1",
            "169.254.10.20",
            "::1",
            "fd12:3456::1",
            "fe80::1",
            "::ffff:192.168.1.7",
            "[::1]",
            "fe80::1%eth0",
        ):
            self.assertTrue(is_private_source(address), address)

    def test_public_unspecified_multicast_and_junk_are_refused(self):
        for address in (
            "8.8.8.8",
            "1.1.1.1",
            "172.32.0.1",
            "192.169.0.1",
            "0.0.0.0",
            "224.0.0.1",
            "255.255.255.255",
            "2001:4860:4860::8888",
            "ff02::1",
            "::",
            "::ffff:8.8.8.8",
            "not-an-ip",
            "192.168.1.256",
            "",
            None,
        ):
            self.assertFalse(is_private_source(address), address)


class PairingTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.clock = FakeClock()
        self.config = Config(workspace=str(self.root), color=False, verbose=0)
        self.service = PairingService(self.config, clock=self.clock)
        self.evidence_dir = self.root / ".offgrid" / "evidence"

    def pair_device(self, name="phone"):
        code = self.service.create_code(name)
        return self.service.claim(code["code"], device_name=name)

    def seed_ledger(
        self,
        share_opt_in=True,
        text="Motion at the gate",
        clip_bytes=b"gate-clip-bytes" * 50,
    ):
        ledger = EvidenceLedger(self.evidence_dir, clock=self.clock)
        try:
            media = []
            if clip_bytes is not None:
                source = self.root / "incoming" / "gate.mp4"
                source.parent.mkdir(parents=True, exist_ok=True)
                source.write_bytes(clip_bytes)
                media = [source]
            return ledger.record_incident(
                "camera",
                "motion",
                "warning",
                text,
                media=media,
                share_opt_in=share_opt_in,
            )
        finally:
            ledger.close()

    def configure_ledger(self, **kwargs):
        ledger = EvidenceLedger(self.evidence_dir, clock=self.clock)
        try:
            return ledger.configure(**kwargs)
        finally:
            ledger.close()

    def start_server(self, share_footage=False):
        server = PairingServer(
            self.service, host="127.0.0.1", port=0, share_footage=share_footage
        )
        port = server.start()
        self.addCleanup(server.stop)
        return server, f"http://127.0.0.1:{port}"


class CodeAndStateTests(PairingTestCase):
    def test_code_claim_is_single_use_and_stores_only_digests(self):
        code = self.service.create_code("Ana phone", ttl=300)
        self.assertEqual(code["name"], "Ana phone")
        self.assertEqual(code["expires"], self.clock.now + 300)
        self.assertTrue(code["expires_iso"].endswith("Z"))
        self.assertEqual(self.service.status()["pending_codes"], 1)
        self.assertEqual(self.service.devices(), [])

        path = state_path(self.config)
        self.assertEqual(path, self.root / ".offgrid" / "pairing" / "state.json")
        self.assertTrue(path.is_file())
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        text = path.read_text(encoding="utf-8")
        normalised = code["code"].replace("-", "")
        self.assertNotIn(code["code"], text)
        self.assertNotIn(normalised, text)
        digest = hashlib.sha256(normalised.encode("utf-8")).hexdigest()
        self.assertIn(digest, text)

        # The code is case-insensitive and tolerates dashes/spaces.
        claimed = self.service.claim(
            " " + code["code"].replace("-", "").lower() + " ", device_name=""
        )
        self.assertEqual(claimed["name"], "Ana phone")
        self.assertTrue(claimed["device_id"].startswith("dev-"))
        self.assertGreaterEqual(len(claimed["token"]), 32)
        self.assertEqual(claimed["note"], claimed["note"].strip())
        text = path.read_text(encoding="utf-8")
        self.assertNotIn(claimed["token"], text)
        self.assertIn(
            hashlib.sha256(claimed["token"].encode("utf-8")).hexdigest(), text
        )

        devices = self.service.devices()
        self.assertEqual(len(devices), 1)
        self.assertEqual(devices[0]["id"], claimed["device_id"])
        for secret_key in ("token", "token_digest", "digest", "code"):
            self.assertNotIn(secret_key, devices[0])
        status = self.service.status()
        self.assertEqual(status["devices"], 1)
        self.assertEqual(status["pending_codes"], 0)
        self.assertNotIn(claimed["token"], json.dumps(status))

        # Single use: the same code cannot be claimed again.
        with self.assertRaises(PairingError):
            self.service.claim(code["code"], device_name="second")

        # A blank code label falls back to the device name given at claim time.
        code2 = self.service.create_code("")
        self.assertEqual(code2["name"], "")
        claimed2 = self.service.claim(code2["code"], device_name="Kitchen tablet")
        self.assertEqual(claimed2["name"], "Kitchen tablet")

    def test_expired_and_wrong_codes_are_refused(self):
        code = self.service.create_code("phone", ttl=60)
        self.clock.advance(61)
        with self.assertRaises(PairingError) as caught:
            self.service.claim(code["code"], device_name="phone")
        self.assertIn("unknown or expired", str(caught.exception))
        self.assertEqual(self.service.status()["pending_codes"], 0)

        fresh = self.service.create_code("phone", ttl=120)
        with self.assertRaises(PairingError):
            self.service.claim("WRONG-CODE", device_name="phone")
        # A wrong attempt does not consume the fresh code.
        self.assertEqual(self.service.status()["pending_codes"], 1)
        claimed = self.service.claim(fresh["code"], device_name="phone")
        self.assertEqual(claimed["name"], "phone")

    def test_ttl_validation_and_bounds(self):
        for bad in (0, -5, 3601, "nope", "inf"):
            with self.assertRaises(PairingError):
                self.service.create_code("x", ttl=bad)
        longest = self.service.create_code("long", ttl=3600)
        self.assertEqual(longest["ttl"], 3600)

        self.service.reset()
        with mock.patch.object(pairing_module, "MAX_CODES", 2):
            self.service.create_code("one")
            self.service.create_code("two")
            with self.assertRaises(PairingError) as caught:
                self.service.create_code("three")
            self.assertIn("too many pending pairing codes", str(caught.exception))

        self.service.reset()
        first = self.service.create_code("first")
        self.service.claim(first["code"], device_name="first")
        with mock.patch.object(pairing_module, "MAX_DEVICES", 1):
            code = self.service.create_code("second")
            with self.assertRaises(PairingError) as caught:
                self.service.claim(code["code"], device_name="second")
            self.assertIn("full", str(caught.exception))
        # The refused claim did not consume the code.
        self.assertEqual(self.service.status()["pending_codes"], 1)

    def test_state_permissions_corrupt_and_symlink_fail_closed(self):
        self.service.create_code("phone")
        path = state_path(self.config)
        self.assertEqual(pairing_dir(self.config), path.parent)
        self.assertTrue(path.is_file())
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

        path.write_text("{not json", encoding="utf-8")
        for call in (
            lambda: self.service.devices(),
            lambda: self.service.status(),
            lambda: self.service.authenticate("anything"),
            lambda: reset_pairing(self.config),
        ):
            with self.assertRaises(PairingStateError):
                call()

        path.write_text("[]", encoding="utf-8")
        with self.assertRaises(PairingStateError):
            self.service.devices()

        path.write_text(json.dumps({"version": 99, "devices": []}), encoding="utf-8")
        with self.assertRaises(PairingStateError):
            self.service.devices()

        path.write_text(
            json.dumps({"version": 1, "devices": {}, "codes": [], "dictation": []}),
            encoding="utf-8",
        )
        with self.assertRaises(PairingStateError):
            self.service.devices()

        if os.name == "posix":
            outside = self.root / "outside-state.json"
            outside.write_text(json.dumps({"version": 1}), encoding="utf-8")
            path.unlink()
            try:
                os.symlink(outside, path)
            except OSError:
                self.skipTest("symlinks are not available here")
            with self.assertRaises(PairingStateError):
                self.service.devices()
            with self.assertRaises(PairingStateError):
                self.service.create_code("x")

    def test_read_only_calls_do_not_create_pairing_state(self):
        self.assertEqual(self.service.devices(), [])
        self.assertEqual(self.service.dictation(), [])
        self.assertIsNone(self.service.authenticate("token"))
        self.assertEqual(self.service.status()["devices"], 0)
        self.assertFalse((self.root / ".offgrid" / "pairing").exists())

    def test_revoke_and_reset_invalidate_tokens_but_keep_dictation(self):
        first = self.pair_device("first")
        second = self.pair_device("second")
        self.service.add_dictation(
            first["device_id"], "keep this note", device_name="first"
        )
        self.assertIsNotNone(self.service.authenticate(first["token"]))
        self.assertTrue(self.service.revoke(first["device_id"]))
        self.assertFalse(self.service.revoke(first["device_id"]))
        self.assertFalse(self.service.revoke(""))
        self.assertIsNone(self.service.authenticate(first["token"]))
        self.assertIsNotNone(self.service.authenticate(second["token"]))

        self.service.create_code("pending")
        removed = reset_pairing(self.config)
        self.assertEqual(removed, 2)  # one device and one pending code
        self.assertIsNone(self.service.authenticate(second["token"]))
        self.assertEqual(self.service.devices(), [])
        status = self.service.status()
        self.assertEqual(status["devices"], 0)
        self.assertEqual(status["pending_codes"], 0)
        self.assertEqual(status["dictation"], 1)
        self.assertEqual(self.service.dictation()[0]["text"], "keep this note")
        self.assertEqual(self.service.reset(), 0)

        fresh = self.root / "fresh"
        fresh_config = Config(workspace=str(fresh), color=False, verbose=0)
        self.assertEqual(reset_pairing(fresh_config), 0)
        self.assertFalse((fresh / ".offgrid").exists())

    def test_authenticate_updates_last_seen_without_leaking_secrets(self):
        claimed = self.pair_device("phone")
        self.clock.advance(120)
        device = self.service.authenticate(claimed["token"])
        self.assertIsNotNone(device)
        self.assertEqual(device["last_seen"], self.clock.now)
        self.assertNotIn("token", device)
        self.assertNotIn("token_digest", device)
        self.assertEqual(self.service.authenticate("wrong-token"), None)
        self.assertEqual(self.service.authenticate(""), None)
        self.assertEqual(self.service.authenticate(None), None)


class AlertsAndDictationTests(PairingTestCase):
    def test_dictation_roundtrip_cleaning_bounds_and_clear(self):
        device = self.pair_device("phone")
        first = self.service.add_dictation(
            device["device_id"],
            "  check the\n\nnorth gate  ",
            device_name="phone",
        )
        self.assertTrue(first["id"].startswith("t-"))
        self.assertEqual(first["device"], "phone")
        listed = self.service.dictation()
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["text"], "check the\nnorth gate")
        self.assertEqual(listed[0]["device_id"], device["device_id"])

        self.clock.advance(5)
        second = self.service.add_dictation(
            device["device_id"], "second note", device_name="phone"
        )
        listed = self.service.dictation()
        self.assertEqual([item["id"] for item in listed], [second["id"], first["id"]])
        self.assertEqual(self.service.dictation(limit=1)[0]["id"], second["id"])
        self.assertEqual(self.service.dictation(limit=-1)[0]["id"], second["id"])

        with self.assertRaises(PairingError):
            self.service.add_dictation(device["device_id"], "   \n  ")
        with self.assertRaises(PairingError):
            self.service.add_dictation(device["device_id"], "x" * 4001)
        with self.assertRaises(PairingError):
            self.service.add_dictation(device["device_id"], 123)
        self.assertEqual(len(self.service.dictation()), 2)

        with mock.patch.object(pairing_module, "MAX_DICTATION", 2):
            self.service.add_dictation(device["device_id"], "third note")
            self.assertEqual(
                [item["text"] for item in self.service.dictation()],
                ["third note", "second note"],
            )

        self.assertEqual(self.service.clear_dictation(), 2)
        self.assertEqual(self.service.dictation(), [])
        self.assertEqual(self.service.clear_dictation(), 0)

    def test_alerts_snapshot_without_ledger_creates_no_files(self):
        payload = self.service.alerts()
        self.assertEqual(payload["notices"], [])
        self.assertEqual(payload["security_incidents"], [])
        self.assertEqual(payload["evidence_incidents"], [])
        self.assertEqual(payload["unread_notices"], 0)
        self.assertEqual(payload["generated"], self.clock.now)
        self.assertEqual(payload["note"], ALERTS_NOTE)
        self.assertFalse(payload["security"]["locked_down"])
        self.assertTrue(payload["security"]["state_ok"])
        self.assertFalse(self.evidence_dir.exists())
        self.assertFalse((self.root / ".offgrid").exists())

    def test_alerts_include_notices_security_and_evidence_summaries(self):
        board = NoticeBoard(notices_path(self.root, self.config), clock=self.clock)
        board.add("security", "gate", "Gate open", "The gate was open", source="test")
        incident = self.seed_ledger(share_opt_in=False, text="Person at the gate")
        payload = self.service.alerts(limit=10)
        self.assertEqual(payload["unread_notices"], 1)
        self.assertEqual(payload["notices"][0]["title"], "Gate open")
        self.assertEqual(payload["counts"]["notices"], 1)
        self.assertEqual(len(payload["evidence_incidents"]), 1)
        summary = payload["evidence_incidents"][0]
        self.assertEqual(summary["id"], incident["id"])
        self.assertEqual(summary["kind"], "motion")
        self.assertEqual(summary["text"], "Person at the gate")
        self.assertFalse(summary["share_opt_in"])
        self.assertNotIn("clips", summary)
        self.assertNotIn("metadata", summary)
        self.assertNotIn(str(self.root), json.dumps(payload))
        self.assertEqual(payload["counts"]["evidence_incidents"], 1)

        # A security incident snapshot (without automatic rotation).
        SecurityGuard(self.config).tripwire(
            "decoy_test", source="203.0.113.9", auto_rotate=False
        )
        payload = self.service.alerts(limit=10)
        self.assertTrue(payload["security"]["locked_down"])
        self.assertFalse(payload["security"]["state_ok"] is False)
        self.assertEqual(len(payload["security_incidents"]), 1)
        security_incident = payload["security_incidents"][0]
        self.assertEqual(security_incident["kind"], "decoy_test")
        self.assertEqual(security_incident["action"], "lockdown")
        self.assertEqual(security_incident["source"], "203.0.113.9")

        limited = self.service.alerts(limit=1)
        self.assertLessEqual(len(limited["notices"]), 1)
        self.assertLessEqual(len(limited["security_incidents"]), 1)
        self.assertEqual(self.service.alerts(limit="bad")["generated"], self.clock.now)


class FootageServiceTests(PairingTestCase):
    def test_footage_requires_ledger_and_incident_opt_in(self):
        self.assertFalse(self.service.footage_shared())
        self.assertEqual(self.service.shared_incidents(), [])
        with self.assertRaises(PairingError):
            self.service.read_shared_clip(1, 1)
        self.assertFalse(self.evidence_dir.exists())

        incident = self.seed_ledger(share_opt_in=True)
        # Ledger system sharing is still off by default.
        self.assertFalse(self.service.footage_shared())
        self.assertEqual(self.service.shared_incidents(), [])
        with self.assertRaises(PairingError):
            self.service.read_shared_clip(incident["id"], incident["clips"][0]["id"])

        self.configure_ledger(sharing_enabled=True)
        self.assertTrue(self.service.footage_shared())
        self.seed_ledger(share_opt_in=False, text="Not for sharing")
        shared = self.service.shared_incidents()
        self.assertEqual(len(shared), 1)
        self.assertEqual(shared[0]["id"], incident["id"])
        self.assertTrue(shared[0]["share_opt_in"])
        clip_meta = shared[0]["clips"][0]
        for hidden in ("path", "stored_path"):
            self.assertNotIn(hidden, clip_meta)
        dump = json.dumps(shared)
        self.assertNotIn(str(self.root), dump)
        self.assertNotIn("stored_path", dump)
        self.assertTrue(shared[0]["downloadable"])

    def test_read_shared_clip_refuses_unshared_unknown_pruned_and_escaped(self):
        incident = self.seed_ledger(share_opt_in=True, clip_bytes=b"ABC-clip-data")
        unshared = self.seed_ledger(
            share_opt_in=False, text="Private", clip_bytes=b"NO"
        )
        self.configure_ledger(sharing_enabled=True)
        clip_id = incident["clips"][0]["id"]
        data, name = self.service.read_shared_clip(incident["id"], clip_id)
        self.assertEqual(data, b"ABC-clip-data")
        self.assertEqual(
            name, f"incident-{incident['id']:06d}-clip-{clip_id:06d}-gate.mp4"
        )
        self.assertNotIn("/", name)

        with self.assertRaises(PairingError):
            self.service.read_shared_clip(unshared["id"], unshared["clips"][0]["id"])
        for bad in ((0, 1), (999, 1), ("x", "y"), (True, 1), (1, 999)):
            with self.assertRaises(PairingError):
                self.service.resolve_shared_clip(*bad)

        # Tampering with the stored path in the ledger cannot escape the media dir.
        outside = self.root / "outside.txt"
        outside.write_bytes(b"secret")
        db = sqlite3.connect(str(ledger_db_path(self.evidence_dir)))
        try:
            db.execute(
                "UPDATE media SET stored_path = ? WHERE id = ?",
                ("../../outside.txt", clip_id),
            )
            db.commit()
        finally:
            db.close()
        with self.assertRaises(PairingError):
            self.service.read_shared_clip(incident["id"], clip_id)
        self.configure_ledger(
            max_bytes=1, prune_now=True
        )  # prune the unshared clip
        with self.assertRaises(PairingError):
            self.service.resolve_shared_clip(incident["id"], clip_id)

    def test_pruned_and_symlinked_clip_files_are_refused(self):
        incident = self.seed_ledger(share_opt_in=True, clip_bytes=b"0123456789")
        clip_id = incident["clips"][0]["id"]
        self.configure_ledger(sharing_enabled=True)
        self.configure_ledger(max_bytes=1, prune_now=True)
        shared = self.service.shared_incidents()
        self.assertEqual(len(shared), 1)
        self.assertTrue(shared[0]["clips"][0]["pruned"])
        self.assertFalse(shared[0]["downloadable"])
        with self.assertRaises(PairingError):
            self.service.read_shared_clip(incident["id"], clip_id)

        if os.name != "posix":
            self.skipTest("symlinks are not available here")
        self.configure_ledger(max_bytes=1024 * 1024, prune_now=False)
        second = self.seed_ledger(share_opt_in=True, clip_bytes=b"fresh-clip")
        clip2 = second["clips"][0]["id"]
        media_dir = self.evidence_dir / "media"
        stored_files = [path for path in media_dir.iterdir() if path.is_file()]
        self.assertTrue(stored_files)
        target = stored_files[-1]
        moved = self.root / "moved-clip.bin"
        target.rename(moved)
        try:
            os.symlink(moved, target)
        except OSError:
            self.skipTest("symlinks are not available here")
        with self.assertRaises(PairingError):
            self.service.read_shared_clip(second["id"], clip2)


class PairingServerTests(PairingTestCase):
    def test_server_info_and_self_contained_page(self):
        server, base = self.start_server()
        status, info, headers = http_json(base + "/pair/info")
        self.assertEqual(status, 200)
        self.assertEqual(info["offgrid"], 1)
        self.assertEqual(info["pairing"], 1)
        self.assertTrue(info["name"])
        self.assertEqual(info["port"], server.port)
        self.assertFalse(info["footage_sharing"])
        self.assertEqual(info["devices"], 0)
        self.assertIn("not encrypted", info["note"])
        self.assertEqual(header(headers, "x-content-type-options"), "nosniff")
        self.assertEqual(header(headers, "cache-control"), "no-store")
        self.assertFalse((self.root / ".offgrid").exists())

        status, raw, headers = http_raw(base + "/")
        self.assertEqual(status, 200)
        page = raw.decode("utf-8")
        self.assertEqual(page, PAGE_HTML)
        self.assertTrue(header(headers, "content-type").startswith("text/html"))
        self.assertEqual(header(headers, "content-security-policy"), PAGE_CSP)
        self.assertEqual(header(headers, "x-frame-options"), "DENY")
        self.assertEqual(header(headers, "referrer-policy"), "no-referrer")
        self.assertEqual(header(headers, "x-content-type-options"), "nosniff")
        self.assertEqual(header(headers, "cache-control"), "no-store")
        lowered = page.lower()
        self.assertIn("<!doctype html>", lowered)
        self.assertIn('<html lang="en">', lowered)
        self.assertIn('name="viewport"', lowered)
        self.assertEqual(lowered.count("<h1>"), 1)
        self.assertGreaterEqual(lowered.count("<h2 "), 5)
        self.assertIn('<label for="pair-code">', lowered)
        self.assertIn('<label for="pair-name">', lowered)
        self.assertIn('<label for="dictation-text">', lowered)
        self.assertIn('role="status"', lowered)
        self.assertIn('aria-live="polite"', lowered)
        self.assertIn("not encrypted", lowered)
        self.assertIn("not run as a command", lowered)
        self.assertIn("no remote shell", lowered)
        self.assertIn("localstorage", lowered)
        self.assertIn("/pair/claim", page)
        self.assertIn("/pair/alerts", page)
        self.assertIn("/pair/dictation", page)
        self.assertIn("/pair/footage", page)
        self.assertNotIn("<script src", lowered)
        self.assertNotIn("<link", lowered)
        self.assertNotIn("http://", lowered)
        self.assertNotIn("https://", lowered)
        self.assertNotIn("src=", lowered)
        self.assertNotIn("innerhtml", lowered)

        status, body, headers = http_json(base + "/missing")
        self.assertEqual(status, 404)
        self.assertIn("not found", body["error"])

    def test_claim_alerts_dictation_flow_and_body_errors(self):
        board = NoticeBoard(notices_path(self.root, self.config), clock=self.clock)
        board.add("security", "gate", "Gate open", "The gate was open", source="test")
        incident = self.seed_ledger(share_opt_in=False, clip_bytes=b"clip")
        server, base = self.start_server()

        code = self.service.create_code("phone")
        status, body, _ = http_json(
            base + "/pair/claim", payload={"code": "WRONG", "name": "Pixel"}
        )
        self.assertEqual(status, 401)
        self.assertIn("unknown or expired", body["error"])

        status, claimed, _ = http_json(
            base + "/pair/claim",
            payload={"code": code["code"], "name": "Pixel"},
        )
        self.assertEqual(status, 200)
        self.assertTrue(claimed["ok"])
        token = claimed["token"]
        self.assertEqual(claimed["name"], "Pixel")
        self.assertTrue(claimed["device_id"].startswith("dev-"))

        status, body, _ = http_json(base + "/pair/alerts")
        self.assertEqual(status, 401)
        status, body, _ = http_json(base + "/pair/alerts", token="wrong-token")
        self.assertEqual(status, 401)
        status, alerts, headers = http_json(base + "/pair/alerts?limit=10", token=token)
        self.assertEqual(status, 200)
        self.assertEqual(alerts["notices"][0]["title"], "Gate open")
        self.assertEqual(alerts["unread_notices"], 1)
        self.assertEqual(alerts["evidence_incidents"][0]["id"], incident["id"])
        self.assertNotIn("clips", alerts["evidence_incidents"][0])
        self.assertFalse(alerts["security"]["locked_down"])
        self.assertEqual(alerts["counts"]["notices"], 1)
        self.assertEqual(header(headers, "cache-control"), "no-store")
        status, limited, _ = http_json(base + "/pair/alerts?limit=1", token=token)
        self.assertEqual(status, 200)
        self.assertLessEqual(len(limited["notices"]), 1)
        status, bad_limit, _ = http_json(base + "/pair/alerts?limit=nope", token=token)
        self.assertEqual(status, 200)

        status, posted, _ = http_json(
            base + "/pair/dictation",
            token=token,
            payload={"text": "Check the north tank\nbefore dark"},
        )
        self.assertEqual(status, 200)
        self.assertTrue(posted["ok"])
        items = self.service.dictation()
        self.assertEqual(items[0]["id"], posted["id"])
        self.assertEqual(items[0]["text"], "Check the north tank\nbefore dark")
        self.assertEqual(items[0]["device"], "Pixel")
        self.assertEqual(items[0]["device_id"], claimed["device_id"])

        status, bad, _ = http_json(
            base + "/pair/dictation", token=token, payload={"text": "   "}
        )
        self.assertEqual(status, 400)
        status, bad, _ = http_json(
            base + "/pair/dictation", token=token, payload={"text": "x" * 4001}
        )
        self.assertEqual(status, 400)
        status, bad, _ = http_json(
            base + "/pair/dictation", token=token, payload={"text": 42}
        )
        self.assertEqual(status, 400)
        status, bad, _ = http_json(
            base + "/pair/dictation", payload={"text": "no token"}
        )
        self.assertEqual(status, 401)

        # Footage is off unless the server and ledger both allow it.
        status, info, _ = http_json(base + "/pair/info")
        self.assertFalse(info["footage_sharing"])
        status, body, _ = http_json(base + "/pair/footage", token=token)
        self.assertEqual(status, 403)
        status, body, _ = http_json(base + "/pair/footage")
        self.assertEqual(status, 401)

        # Body validation: bad JSON, non-object JSON, large body, chunked.
        status, raw, _ = raw_http(
            server.port,
            "POST",
            "/pair/claim",
            body=b"{bad",
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(status, 400, raw)
        status, raw, _ = raw_http(
            server.port,
            "POST",
            "/pair/claim",
            body=b"[1, 2]",
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(status, 400, raw)
        status, raw, _ = raw_http(
            server.port, "POST", "/pair/claim", body=b"", headers={}
        )
        self.assertEqual(status, 400, raw)
        connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
        try:
            connection.putrequest("POST", "/pair/claim")
            connection.putheader("Host", "127.0.0.1")
            connection.putheader("Transfer-Encoding", "chunked")
            connection.putheader("Content-Type", "application/json")
            connection.endheaders()
            response = connection.getresponse()
            self.assertEqual(response.status, 400)
            response.read()
        finally:
            connection.close()
        with mock.patch.object(pairing_module, "MAX_BODY", 16):
            status, body, _ = http_json(
                base + "/pair/claim", payload={"code": "A" * 100, "name": ""}
            )
            self.assertEqual(status, 413)
        status, body, _ = http_json(
            base + "/pair/alerts", token=token, payload={"x": 1}
        )
        self.assertEqual(status, 404)

    def test_server_rate_limits_are_per_source(self):
        server, base = self.start_server()
        server._auth_limiter = pairing_module._TokenBucket(3, 0.0)
        statuses = [
            http_json(base + "/pair/alerts", token="wrong")[0] for _ in range(4)
        ]
        self.assertEqual(statuses[:3], [401, 401, 401])
        self.assertEqual(statuses[3], 429)
        # Even a valid token waits while the source is limited.
        device = self.pair_device("phone")
        self.assertEqual(http_json(base + "/pair/alerts", token=device["token"])[0], 429)

        server._claim_limiter = pairing_module._TokenBucket(2, 0.0)
        self.assertEqual(
            http_json(base + "/pair/claim", payload={"code": "nope", "name": ""})[0],
            401,
        )
        self.assertEqual(
            http_json(base + "/pair/claim", payload={"code": "nope", "name": ""})[0],
            401,
        )
        self.assertEqual(
            http_json(base + "/pair/claim", payload={"code": "nope", "name": ""})[0],
            429,
        )

    def test_server_lockdown_and_corrupt_state_fail_closed(self):
        service = self.service
        code = service.create_code("phone")
        claimed = service.claim(code["code"], device_name="phone")
        server, base = self.start_server()

        guard = SecurityGuard(self.config)
        guard.lockdown("test lockdown")
        for method, path, payload, token in (
            ("GET", "/pair/info", None, ""),
            ("GET", "/", None, ""),
            ("POST", "/pair/claim", {"code": "x", "name": ""}, ""),
            ("GET", "/pair/alerts", None, claimed["token"]),
        ):
            if method == "GET":
                status, _body, _headers = http_raw(
                    base + path, token=token
                ) if path != "/" else http_raw(base + path)
            else:
                status, _body, _headers = http_json(base + path, payload=payload)
            self.assertEqual(status, 503, path)
        guard.unlock()
        self.assertEqual(http_json(base + "/pair/info")[0], 200)

        state = state_path(self.config)
        state.write_text("{broken", encoding="utf-8")
        self.assertEqual(http_json(base + "/pair/info")[0], 503)
        self.assertEqual(
            http_json(base + "/pair/claim", payload={"code": "x", "name": ""})[0],
            503,
        )
        self.assertEqual(
            http_json(base + "/pair/alerts", token=claimed["token"])[0], 503
        )

        # A corrupt security state fails closed too.
        state.write_text(json.dumps({"version": 1}), encoding="utf-8")
        security_state = self.root / ".offgrid" / "security" / "state.json"
        security_state.parent.mkdir(parents=True, exist_ok=True)
        security_state.write_text("{broken", encoding="utf-8")
        self.assertEqual(http_json(base + "/pair/info")[0], 503)

    def test_server_decoy_token_trips_the_guard(self):
        KeyRotator(self.config).rotate()
        decoy = (honey_dir(self.config) / "hub-token.txt").read_text(
            encoding="utf-8"
        ).strip()
        self.assertTrue(decoy)
        server, base = self.start_server()
        status, body, _ = http_json(base + "/pair/alerts", token=decoy)
        self.assertEqual(status, 401)
        self.assertTrue(SecurityGuard(self.config).locked_down())
        self.assertEqual(http_json(base + "/pair/info")[0], 503)

    def test_server_footage_gates_lists_and_streams_shared_clips(self):
        shared_incident = self.seed_ledger(
            share_opt_in=True, clip_bytes=b"GATE-CLIP-BYTES" * 100
        )
        unshared = self.seed_ledger(
            share_opt_in=False, text="Private clip", clip_bytes=b"PRIVATE"
        )
        claimed = self.pair_device("tablet")
        token = claimed["token"]
        clip_id = shared_incident["clips"][0]["id"]
        clip_bytes = b"GATE-CLIP-BYTES" * 100

        # Server flag on, but ledger system sharing still off.
        server_on, base_on = self.start_server(share_footage=True)
        status, body, _ = http_json(base_on + "/pair/footage", token=token)
        self.assertEqual(status, 403)
        status, body, _ = http_json(
            base_on + f"/pair/footage/{shared_incident['id']}/{clip_id}", token=token
        )
        self.assertEqual(status, 403)
        self.assertFalse(http_json(base_on + "/pair/info")[1]["footage_sharing"])

        # Server flag off, ledger sharing on.
        self.configure_ledger(sharing_enabled=True)
        server_off, base_off = self.start_server(share_footage=False)
        status, body, _ = http_json(base_off + "/pair/footage", token=token)
        self.assertEqual(status, 403)
        self.assertFalse(http_json(base_off + "/pair/info")[1]["footage_sharing"])

        # Both gates on.
        self.assertTrue(http_json(base_on + "/pair/info")[1]["footage_sharing"])
        status, body, _ = http_json(base_on + "/pair/footage")
        self.assertEqual(status, 401)
        status, listing, _ = http_json(base_on + "/pair/footage", token=token)
        self.assertEqual(status, 200)
        self.assertEqual(listing["count"], 1)
        self.assertEqual(len(listing["incidents"]), 1)
        listed = listing["incidents"][0]
        self.assertEqual(listed["id"], shared_incident["id"])
        self.assertEqual(listed["clips"][0]["id"], clip_id)
        for hidden in ("path", "stored_path"):
            self.assertNotIn(hidden, listed["clips"][0])
        dump = json.dumps(listing)
        self.assertNotIn(str(self.root), dump)
        self.assertNotIn("stored_path", dump)
        self.assertNotIn(str(unshared["id"]), json.dumps([item["id"] for item in listing["incidents"]]))

        status, raw, headers = http_raw(
            base_on + f"/pair/footage/{shared_incident['id']}/{clip_id}", token=token
        )
        self.assertEqual(status, 200)
        self.assertEqual(raw, clip_bytes)
        self.assertEqual(header(headers, "content-type"), "application/octet-stream")
        self.assertEqual(header(headers, "content-length"), str(len(clip_bytes)))
        disposition = header(headers, "content-disposition")
        self.assertIn("attachment; filename=", disposition)
        self.assertIn(f"incident-{shared_incident['id']:06d}", disposition)
        self.assertIn("gate.mp4", disposition)
        self.assertEqual(header(headers, "x-content-type-options"), "nosniff")
        self.assertEqual(header(headers, "cache-control"), "no-store")

        # No token means no clip; unshared, unknown and malformed ids are 404.
        self.assertEqual(
            http_raw(
                base_on + f"/pair/footage/{shared_incident['id']}/{clip_id}"
            )[0],
            401,
        )
        for path in (
            f"/pair/footage/{unshared['id']}/1",
            "/pair/footage/999/1",
            f"/pair/footage/{shared_incident['id']}/abc",
            f"/pair/footage/{shared_incident['id']}/{clip_id}/extra",
            "/pair/footage/..%2f..%2foutside/1",
        ):
            status, body, _ = http_raw(base_on + path, token=token)
            self.assertEqual(status, 404, path)

        # Pruned clips disappear from downloads and are marked pruned.
        self.configure_ledger(max_bytes=1, prune_now=True)
        status, listing, _ = http_json(base_on + "/pair/footage", token=token)
        self.assertEqual(status, 200)
        self.assertEqual(listing["incidents"][0]["clips"][0]["pruned"], True)
        self.assertFalse(listing["incidents"][0]["downloadable"])
        status, body, _ = http_raw(
            base_on + f"/pair/footage/{shared_incident['id']}/{clip_id}", token=token
        )
        self.assertEqual(status, 404)

        # Turning ledger sharing back off closes the endpoint again.
        self.configure_ledger(sharing_enabled=False, prune_now=False)
        status, body, _ = http_json(base_on + "/pair/footage", token=token)
        self.assertEqual(status, 403)
        self.assertFalse(http_json(base_on + "/pair/info")[1]["footage_sharing"])


if __name__ == "__main__":
    unittest.main()
