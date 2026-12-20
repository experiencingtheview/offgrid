import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from offgrid import hub_access
from offgrid.hub_access import (
    DEFAULT_PAIR_TTL_SECONDS,
    HubAccessError,
    HubAccessStore,
    MAX_DEVICES,
    MAX_PENDING_CODES,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "termux_pair.py"


class FakeClock:
    def __init__(self, now=1_700_000_000.0):
        self.now = float(now)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += float(seconds)


class HubAccessStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.clock = FakeClock()
        self.store = HubAccessStore(self.root, clock=self.clock)

    def tearDown(self):
        self.tmp.cleanup()

    def state_text(self):
        return (self.root / ".offgrid" / "hub-access.json").read_text(encoding="utf-8")

    def test_pairing_code_single_use_and_private_persistence(self):
        meta = self.store.create_pairing_code("Kitchen tablet", ttl_seconds=600)
        code = meta["code"]
        self.assertRegex(code, r"^[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}$")
        self.assertEqual(meta["label_hint"], "Kitchen tablet")
        self.assertEqual(meta["expires_in"], 600)
        self.assertEqual(meta["expires_at"], self.clock.now + 600)
        self.assertNotIn(code.replace("-", "").lower(), self.state_text().lower())
        self.assertNotIn(code, self.state_text())

        if os.name == "posix":
            state = self.root / ".offgrid" / "hub-access.json"
            self.assertEqual(stat.S_IMODE(state.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(state.parent.stat().st_mode), 0o700)

        # Typing is forgiving: lowercase, spaces and missing hyphens are accepted.
        typed = " " + code.replace("-", " ").lower() + " "
        claimed = self.store.claim_pairing_code(
            typed,
            "  Kitchen tablet  ",
            ttl_seconds=3600,
            idle_seconds=1800,
            caller="192.0.2.10",
        )
        token = claimed["token"]
        device = claimed["device"]
        self.assertEqual(device["label"], "Kitchen tablet")
        self.assertEqual(set(device), {"id", "label", "created_at", "last_seen_at", "expires_at"})
        self.assertEqual(claimed["expires_at"], self.clock.now + 3600)
        self.assertNotIn(token, self.state_text())
        self.assertNotIn(token, json.dumps(claimed["device"]))

        # The code is consumed once; a second claim gives the generic error.
        with self.assertRaises(HubAccessError):
            self.store.claim_pairing_code(code, "Second device")
        with self.assertRaises(HubAccessError):
            self.store.claim_pairing_code("ZZZZ-ZZZZ-ZZZZ", "Second device")

        valid = self.store.validate_device_token(token)
        self.assertIsNotNone(valid)
        self.assertEqual(valid["id"], device["id"])
        self.assertIsNone(self.store.validate_device_token("not-a-token"))
        self.assertIsNone(self.store.validate_device_token(""))

    def test_pairing_code_expires_and_is_pruned(self):
        soon = self.store.create_pairing_code(ttl_seconds=60)
        self.clock.advance(60)
        with self.assertRaises(HubAccessError) as caught:
            self.store.claim_pairing_code(soon["code"], "Tablet")
        self.assertEqual(caught.exception.status, 400)
        self.assertEqual(self.store.clear_pairing_codes(), 0)
        # A fresh code with the default lifetime works after the old one expired.
        fresh = self.store.create_pairing_code()
        self.assertEqual(fresh["expires_in"], DEFAULT_PAIR_TTL_SECONDS)
        claimed = self.store.claim_pairing_code(fresh["code"], "Tablet")
        self.assertTrue(self.store.validate_device_token(claimed["token"]))

    def test_revoke_all_access_persists_pruned_expired_failures(self):
        with self.assertRaises(HubAccessError):
            self.store.claim_pairing_code(
                "AAAA-AAAA-AAAA", "Tablet", caller="192.0.2.9"
            )
        before = json.loads(self.state_text())
        self.assertTrue(before.get("failures"))
        self.clock.advance(hub_access.FAILURE_WINDOW_SECONDS + 1)
        result = self.store.revoke_all_access()
        self.assertEqual(result, {"devices": 0, "codes": 0})
        after = json.loads(self.state_text())
        self.assertEqual(after.get("failures"), {})

    def test_pairing_code_lifetime_validation(self):
        for bad in (0, -1, float("inf"), float("nan"), "nope"):
            with self.assertRaises(HubAccessError):
                self.store.create_pairing_code(ttl_seconds=bad)
        with self.assertRaises(HubAccessError):
            self.store.create_pairing_code(ttl_seconds=24 * 3600 + 1)

    def test_wrong_claim_rate_limit_and_backoff_per_caller(self):
        code = self.store.create_pairing_code()["code"]
        caller = "192.0.2.5"
        for _ in range(hub_access.MAX_CLAIM_FAILURES):
            with self.assertRaises(HubAccessError) as caught:
                self.store.claim_pairing_code("AAAA-AAAA-AAAA", "Tablet", caller=caller)
            self.assertEqual(caught.exception.status, 400)
        # Code is still valid after wrong attempts, but the caller is blocked now.
        with self.assertRaises(HubAccessError) as blocked:
            self.store.claim_pairing_code(code, "Tablet", caller=caller)
        self.assertEqual(blocked.exception.status, 429)
        self.assertIn("try again", str(blocked.exception))
        # The failure state persists across a new store instance.
        restarted = HubAccessStore(self.root, clock=self.clock)
        with self.assertRaises(HubAccessError) as blocked_again:
            restarted.claim_pairing_code(code, "Tablet", caller=caller)
        self.assertEqual(blocked_again.exception.status, 429)
        # A different caller is not punished for this caller.
        other_code = restarted.create_pairing_code()["code"]
        other = restarted.claim_pairing_code(other_code, "Other", caller="192.0.2.6")
        self.assertTrue(restarted.validate_device_token(other["token"]))
        # After the first backoff the code can be claimed, and success resets failures.
        self.clock.advance(hub_access.BASE_BACKOFF_SECONDS)
        claimed = restarted.claim_pairing_code(code, "Tablet", caller=caller)
        self.assertTrue(restarted.validate_device_token(claimed["token"]))
        self.assertNotIn(caller, self.state_text())

    def test_repeated_failures_increase_backoff(self):
        code = self.store.create_pairing_code()["code"]
        caller = "198.51.100.4"
        for _ in range(hub_access.MAX_CLAIM_FAILURES):
            with self.assertRaises(HubAccessError):
                self.store.claim_pairing_code("AAAA-AAAA-AAAA", "Tablet", caller=caller)
        self.clock.advance(hub_access.BASE_BACKOFF_SECONDS)
        with self.assertRaises(HubAccessError) as caught:
            self.store.claim_pairing_code("AAAA-AAAA-AAAA", "Tablet", caller=caller)
        self.assertEqual(caught.exception.status, 400)
        with self.assertRaises(HubAccessError) as blocked:
            self.store.claim_pairing_code(code, "Tablet", caller=caller)
        self.assertEqual(blocked.exception.status, 429)
        # Second backoff is longer than the first.
        self.clock.advance(hub_access.BASE_BACKOFF_SECONDS)
        with self.assertRaises(HubAccessError) as still_blocked:
            self.store.claim_pairing_code(code, "Tablet", caller=caller)
        self.assertEqual(still_blocked.exception.status, 429)
        self.clock.advance(hub_access.BASE_BACKOFF_SECONDS)
        self.assertTrue(self.store.validate_device_token(
            self.store.claim_pairing_code(code, "Tablet", caller=caller)["token"]
        ))

    def test_device_label_rules_and_failed_claim_keeps_code(self):
        code = self.store.create_pairing_code("hint")["code"]
        # Empty label defaults to "Device".
        claimed = self.store.claim_pairing_code(code, "   ")
        self.assertEqual(claimed["device"]["label"], "Device")
        code2 = self.store.create_pairing_code()["code"]
        for bad in ("bad\nlabel", "bad\rlabel", "bad\x00label", "bad\x7flabel", "x" * 81):
            with self.assertRaises(HubAccessError):
                self.store.claim_pairing_code(code2, bad)
        # Bad labels did not consume the code or create a device.
        self.assertEqual(self.store.device_count(), 1)
        claimed2 = self.store.claim_pairing_code(code2, "  Living room  ")
        self.assertEqual(claimed2["device"]["label"], "Living room")
        self.assertEqual(self.store.device_count(), 2)
        with self.assertRaises(HubAccessError):
            self.store.create_pairing_code("bad\nhint")
        with self.assertRaises(HubAccessError):
            self.store.create_pairing_code("x" * 81)
        with self.assertRaises(HubAccessError):
            self.store.claim_pairing_code(claimed["device"]["id"], "Tablet", ttl_seconds=0)
        with self.assertRaises(HubAccessError):
            self.store.claim_pairing_code("AAAA-AAAA-AAAA", "Tablet", idle_seconds=-1)

    def test_max_pending_codes_and_clear(self):
        for index in range(MAX_PENDING_CODES):
            self.store.create_pairing_code(f"device {index}")
        with self.assertRaises(HubAccessError) as caught:
            self.store.create_pairing_code("too many")
        self.assertEqual(caught.exception.status, 429)
        self.assertEqual(self.store.clear_pairing_codes(), MAX_PENDING_CODES)
        self.assertEqual(self.store.clear_pairing_codes(), 0)
        self.store.create_pairing_code("after clear")

    def test_max_devices_requires_revoke(self):
        claims = []
        for index in range(MAX_DEVICES):
            code = self.store.create_pairing_code(f"device {index}")["code"]
            claims.append(self.store.claim_pairing_code(code, f"device {index}"))
        self.assertEqual(self.store.device_count(), MAX_DEVICES)
        extra = self.store.create_pairing_code("extra")["code"]
        with self.assertRaises(HubAccessError) as full:
            self.store.claim_pairing_code(extra, "extra")
        self.assertEqual(full.exception.status, 409)
        # The refusal did not consume the extra code.
        first = claims[0]
        self.assertTrue(self.store.revoke_device(first["device"]["id"]))
        self.assertFalse(self.store.validate_device_token(first["token"]))
        claimed = self.store.claim_pairing_code(extra, "extra")
        self.assertTrue(self.store.validate_device_token(claimed["token"]))
        self.assertEqual(self.store.device_count(), MAX_DEVICES)

    def test_validate_touch_idle_and_absolute_expiry(self):
        code = self.store.create_pairing_code()["code"]
        claimed = self.store.claim_pairing_code(
            code, "Tablet", ttl_seconds=100, idle_seconds=10
        )
        token = claimed["token"]
        first_seen = claimed["device"]["last_seen_at"]
        self.clock.advance(5)
        valid = self.store.validate_device_token(token, touch=True)
        self.assertIsNotNone(valid)
        self.assertEqual(valid["last_seen_at"], self.clock.now)
        self.assertGreater(valid["last_seen_at"], first_seen)
        # touch=False does not extend the idle window.
        self.clock.advance(6)
        self.assertIsNotNone(self.store.validate_device_token(token, touch=False))
        self.clock.advance(4)
        self.assertIsNone(self.store.validate_device_token(token))
        self.assertEqual(self.store.device_count(), 0)

        # Absolute expiry wins even with regular touches.
        code2 = self.store.create_pairing_code()["code"]
        claimed2 = self.store.claim_pairing_code(
            code2, "Phone", ttl_seconds=20, idle_seconds=100
        )
        token2 = claimed2["token"]
        for _ in range(3):
            self.clock.advance(5)
            self.assertIsNotNone(self.store.validate_device_token(token2))
        self.clock.advance(5)
        self.assertIsNone(self.store.validate_device_token(token2))

    def test_revoke_one_and_all_and_restart_persistence(self):
        one = self.store.claim_pairing_code(
            self.store.create_pairing_code()["code"], "Laptop"
        )
        self.clock.advance(1)
        two = self.store.claim_pairing_code(
            self.store.create_pairing_code()["code"], "Tablet"
        )
        self.clock.advance(1)
        three = self.store.claim_pairing_code(
            self.store.create_pairing_code()["code"], "Phone"
        )
        restarted = HubAccessStore(self.root, clock=self.clock)
        devices = restarted.list_devices()
        self.assertEqual([item["label"] for item in devices], ["Laptop", "Tablet", "Phone"])
        self.assertEqual(restarted.device_count(), 3)
        self.assertTrue(restarted.validate_device_token(one["token"]))
        self.assertTrue(restarted.revoke_device(two["device"]["id"]))
        self.assertFalse(restarted.revoke_device(two["device"]["id"]))
        self.assertFalse(restarted.revoke_device(""))
        self.assertIsNone(restarted.validate_device_token(two["token"]))
        self.assertTrue(restarted.validate_device_token(one["token"]))
        self.assertTrue(restarted.validate_device_token(three["token"]))
        self.assertEqual(restarted.revoke_all_devices(), 2)
        self.assertEqual(restarted.revoke_all_devices(), 0)
        self.assertEqual(restarted.device_count(), 0)
        self.assertEqual(restarted.list_devices(), [])
        again = HubAccessStore(self.root, clock=self.clock)
        self.assertEqual(again.device_count(), 0)
        self.assertIsNone(again.validate_device_token(one["token"]))

    def test_public_metadata_never_contains_digests_or_tokens(self):
        created = self.store.create_pairing_code("Laptop")
        claimed = self.store.claim_pairing_code(created["code"], "Laptop")
        token = claimed["token"]
        # The claim response returns the new token once by design.  Metadata
        # from create/list and the device object must not contain credentials.
        public_json = json.dumps([created, self.store.list_devices()], sort_keys=True)
        self.assertNotIn(token, public_json)
        self.assertNotIn(token, json.dumps(claimed["device"]))
        self.assertNotIn("code_digest", public_json)
        self.assertNotIn("token_digest", public_json)
        self.assertNotIn("hash", public_json.lower())
        self.assertNotIn(created["code"].replace("-", ""), public_json)
        state = json.loads(self.state_text())
        for item in state["codes"].values():
            self.assertNotIn("code", item)
        for item in state["devices"].values():
            self.assertNotIn("token", item)

    def test_corrupt_state_is_ignored_safely(self):
        state_dir = self.root / ".offgrid"
        state_dir.mkdir(mode=0o700)
        path = state_dir / "hub-access.json"
        path.write_text("{not valid json", encoding="utf-8")
        store = HubAccessStore(self.root, clock=self.clock)
        self.assertEqual(store.list_devices(), [])
        code = store.create_pairing_code()["code"]
        claimed = store.claim_pairing_code(code, "Tablet")
        self.assertTrue(store.validate_device_token(claimed["token"]))
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["version"], 1)
        # A different JSON shape also loads as empty, not as an error.
        path.write_text('{"version": 1, "codes": [], "devices": "bad"}', encoding="utf-8")
        self.assertEqual(HubAccessStore(self.root, clock=self.clock).list_devices(), [])

    @unittest.skipUnless(os.name == "posix", "POSIX symlink permissions")
    def test_symlink_state_is_rejected_without_following(self):
        outside = self.root / "outside.json"
        outside.write_text("do not touch", encoding="utf-8")
        state_dir = self.root / ".offgrid"
        state_dir.mkdir()
        try:
            (state_dir / "hub-access.json").symlink_to(outside)
        except OSError:
            self.skipTest("symlinks are not available on this filesystem")
        with self.assertRaises(HubAccessError):
            HubAccessStore(self.root, clock=self.clock)
        self.assertEqual(outside.read_text(encoding="utf-8"), "do not touch")
        # A symlinked state directory is rejected too.
        linked_root = self.root / "linked"
        linked_root.mkdir()
        try:
            (linked_root / ".offgrid").symlink_to(state_dir, target_is_directory=True)
        except OSError:
            self.skipTest("directory symlinks are not available")
        with self.assertRaises(HubAccessError):
            HubAccessStore(linked_root, clock=self.clock)
        self.assertEqual(outside.read_text(encoding="utf-8"), "do not touch")

    def test_writes_are_atomic_and_leave_no_temp_files(self):
        code = self.store.create_pairing_code()["code"]
        self.store.claim_pairing_code(code, "Tablet")
        leftovers = [p.name for p in (self.root / ".offgrid").iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])


class TermuxPairCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--root", str(self.root), *args],
            capture_output=True,
            text=True,
            timeout=20,
            cwd=str(REPO_ROOT),
        )

    def test_create_list_and_revoke_round_trip(self):
        created = self.run_cli("create", "--label", "Kitchen tablet", "--ttl", "120", "--json")
        self.assertEqual(created.returncode, 0, created.stderr)
        meta = json.loads(created.stdout)
        self.assertEqual(meta["label_hint"], "Kitchen tablet")
        self.assertEqual(meta["expires_in"], 120)
        self.assertNotIn("digest", created.stdout)
        code = meta["code"]

        store = HubAccessStore(self.root)
        claimed = store.claim_pairing_code(code, "Kitchen tablet")
        token = claimed["token"]
        device_id = claimed["device"]["id"]

        listed = self.run_cli("devices", "--json")
        self.assertEqual(listed.returncode, 0, listed.stderr)
        devices = json.loads(listed.stdout)["devices"]
        self.assertEqual(len(devices), 1)
        self.assertEqual(devices[0]["label"], "Kitchen tablet")
        self.assertNotIn(token, listed.stdout)
        self.assertNotIn("digest", listed.stdout)
        human = self.run_cli("devices")
        self.assertEqual(human.returncode, 0, human.stderr)
        self.assertIn("Kitchen tablet", human.stdout)
        self.assertNotIn(token, human.stdout)

        revoked = self.run_cli("revoke", device_id, "--json")
        self.assertEqual(revoked.returncode, 0, revoked.stderr)
        self.assertTrue(json.loads(revoked.stdout)["revoked"])
        self.assertEqual(store.device_count(), 0)
        missing = self.run_cli("revoke", device_id)
        self.assertEqual(missing.returncode, 1)
        self.assertIn("No paired device", missing.stderr)
        empty = self.run_cli("devices", "--json")
        self.assertEqual(json.loads(empty.stdout), {"devices": []})

    def test_create_human_and_qr_and_revoke_all(self):
        human = self.run_cli("create", "--ttl", "60")
        self.assertEqual(human.returncode, 0, human.stderr)
        self.assertRegex(human.stdout, r"Pairing code: [A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}")
        self.assertIn("Expires in:   60 seconds", human.stdout)
        self.assertIn("use this code once", human.stdout.lower())

        qr_path = self.root / "pair.svg"
        with_qr = self.run_cli("create", "--ttl", "60", "--qr", str(qr_path), "--json")
        self.assertEqual(with_qr.returncode, 0, with_qr.stderr)
        qr_meta = json.loads(with_qr.stdout)
        self.assertEqual(qr_meta["qr_file"], str(qr_path))
        self.assertTrue(qr_path.is_file())
        self.assertIn("<svg", qr_path.read_text(encoding="utf-8"))

        stdout_qr = self.run_cli("create", "--qr", "-")
        self.assertEqual(stdout_qr.returncode, 0, stdout_qr.stderr)
        self.assertIn("<svg", stdout_qr.stdout)
        self.assertNotIn("Pairing code:", stdout_qr.stdout)

        # Create two devices and revoke all with the CLI.
        store = HubAccessStore(self.root)
        store.clear_pairing_codes()
        for label in ("One", "Two"):
            code = store.create_pairing_code()["code"]
            store.claim_pairing_code(code, label)
        self.assertEqual(store.device_count(), 2)
        cleared = self.run_cli("clear-codes", "--json")
        self.assertEqual(cleared.returncode, 0, cleared.stderr)
        revoked = self.run_cli("revoke-all", "--json")
        self.assertEqual(revoked.returncode, 0, revoked.stderr)
        self.assertEqual(json.loads(revoked.stdout)["revoked"], 2)
        self.assertEqual(store.device_count(), 0)

    def test_bad_ttl_is_a_clean_error(self):
        result = self.run_cli("create", "--ttl", "-5")
        self.assertEqual(result.returncode, 2)
        self.assertIn("pairing failed", result.stderr)
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
