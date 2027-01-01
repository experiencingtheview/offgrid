import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

from offgrid.wall_lock import (
    CORRUPT_MESSAGE,
    WallLockError,
    WallLockStore,
    verify_access_key,
)


def _json_strings(node):
    """Yield keys and string values from parsed JSON; numbers are skipped."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield from _json_strings(value)
    elif isinstance(node, list):
        for item in node:
            yield from _json_strings(item)
    elif isinstance(node, str):
        yield node


class FakeClock:
    def __init__(self, now=1000.0):
        self.now = float(now)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += float(seconds)


def make_store(root, clock=None, **kwargs):
    kwargs.setdefault("iterations", 10_000)
    return WallLockStore(root, clock=clock, **kwargs)


class WallLockPinTests(unittest.TestCase):
    def test_set_change_and_clear_pin_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(Path(tmp))
            self.assertFalse(store.pin_is_set())
            self.assertFalse(store.is_locked())

            store.set_pin("4829")
            self.assertTrue(store.pin_is_set())
            self.assertTrue(store.verify_pin("4829"))
            self.assertFalse(store.verify_pin("4820"))

            with self.assertRaises(WallLockError) as caught:
                store.set_pin("7391")
            self.assertEqual(caught.exception.status, 403)

            with self.assertRaises(WallLockError) as caught:
                store.set_pin("7391", current_pin="0000")
            self.assertEqual(caught.exception.status, 403)

            store.set_pin("7391", current_pin="4829")
            self.assertFalse(store.verify_pin("4829"))
            self.assertTrue(store.verify_pin("7391"))

            with self.assertRaises(WallLockError) as caught:
                store.clear_pin("4829")
            self.assertEqual(caught.exception.status, 403)
            self.assertTrue(store.clear_pin("7391"))
            self.assertFalse(store.pin_is_set())
            self.assertFalse(store.is_locked())
            self.assertFalse(store.clear_pin("7391"))

    def test_invalid_pin_lengths_and_weak_pins(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(Path(tmp))
            for bad in ("123", "123456789", "12a4", " 1234", "١٢٣٤", "", None, 1234):
                with self.subTest(bad=bad):
                    with self.assertRaises(WallLockError) as caught:
                        store.set_pin(bad)
                    self.assertEqual(caught.exception.status, 400)
            for weak in ("0000", "7777", "1234", "4321", "0123", "9876"):
                with self.subTest(weak=weak):
                    with self.assertRaises(WallLockError) as caught:
                        store.set_pin(weak)
                    self.assertEqual(caught.exception.status, 400)

            wide = make_store(Path(tmp) / "wide", min_pin_length=4, max_pin_length=12)
            wide.set_pin("4829173056")
            self.assertTrue(wide.verify_pin("4829173056"))

            with self.assertRaises(WallLockError):
                make_store(Path(tmp) / "bad", min_pin_length=3)
            with self.assertRaises(WallLockError):
                make_store(Path(tmp) / "bad", min_pin_length=8, max_pin_length=4)
            with self.assertRaises(WallLockError):
                make_store(Path(tmp) / "bad", max_pin_length=13)

    def test_pin_hash_is_not_plaintext_and_state_is_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = make_store(root)
            pin = "864209"
            store.set_pin(pin)
            raw = store.path.read_text(encoding="utf-8")
            data = json.loads(raw)
            self.assertEqual(data["version"], 1)
            self.assertEqual(data["pin"]["algorithm"], "pbkdf2_sha256")
            self.assertEqual(data["pin"]["iterations"], 10_000)
            self.assertEqual(len(data["pin"]["salt"]), 32)
            self.assertEqual(len(data["pin"]["hash"]), 64)
            self.assertEqual(
                set(data["pin"]), {"algorithm", "iterations", "salt", "hash"}
            )
            self.assertNotIn("pin_value", data)
            # The state file holds live time floats and random hex. A raw
            # substring check can match the PIN digits by chance, so check
            # parsed strings and skip the salt/hash fields.
            secrets = {data["pin"]["salt"], data["pin"]["hash"]}
            rest = {key: value for key, value in data.items() if key != "pin"}
            self.assertFalse(any(pin in text for text in _json_strings(rest)))
            self.assertFalse(
                any(
                    pin in text
                    for text in _json_strings(data["pin"])
                    if text not in secrets
                )
            )
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(store.state_dir.stat().st_mode), 0o700)
                self.assertEqual(stat.S_IMODE(store.path.stat().st_mode), 0o600)

    def test_verify_throttle_backoff_persists_and_resets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clock = FakeClock()
            store = make_store(root, clock)
            store.set_pin("4829")

            for _ in range(4):
                self.assertFalse(store.verify_pin("0000"))
                self.assertEqual(store.retry_after(), 0.0)
            self.assertFalse(store.verify_pin("0000"))
            self.assertAlmostEqual(store.retry_after(), 30.0)

            # A correct PIN is also blocked during the backoff window.
            self.assertFalse(store.verify_pin("4829"))
            self.assertAlmostEqual(store.retry_after(), 30.0)

            # The lockout survives a new store instance.
            restarted = make_store(root, clock)
            self.assertAlmostEqual(restarted.retry_after(), 30.0)
            self.assertFalse(restarted.verify_pin("4829"))

            clock.advance(30)
            self.assertEqual(restarted.retry_after(), 0.0)
            self.assertFalse(restarted.verify_pin("0000"))
            self.assertAlmostEqual(restarted.retry_after(), 60.0)

            clock.advance(60)
            self.assertTrue(restarted.verify_pin("4829"))
            self.assertEqual(restarted.retry_after(), 0.0)
            # Success resets the failure streak.
            for _ in range(4):
                self.assertFalse(restarted.verify_pin("0000"))
            self.assertEqual(restarted.retry_after(), 0.0)

    def test_backoff_caps_at_fifteen_minutes(self):
        with tempfile.TemporaryDirectory() as tmp:
            clock = FakeClock()
            store = make_store(Path(tmp), clock, max_failures=1)
            store.set_pin("4829")
            expected = [30.0, 60.0, 120.0, 240.0, 480.0, 900.0, 900.0]
            for delay in expected:
                self.assertFalse(store.verify_pin("0000"))
                self.assertAlmostEqual(store.retry_after(), delay)
                clock.advance(delay)

    def test_clear_pin_force_resets_lockout_and_auto_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            clock = FakeClock()
            store = make_store(Path(tmp), clock)
            store.set_pin("4829")
            store.set_auto_lock(30)
            for _ in range(5):
                store.verify_pin("0000")
            self.assertGreater(store.retry_after(), 0)
            self.assertTrue(store.clear_pin(force=True))
            self.assertFalse(store.pin_is_set())
            self.assertFalse(store.is_locked())
            self.assertEqual(store.retry_after(), 0.0)
            self.assertEqual(store.status()["auto_lock_seconds"], 0)


class WallLockStateTests(unittest.TestCase):
    def test_lock_unlock_and_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = make_store(root)
            store.set_pin("4829")
            store.lock()
            self.assertTrue(store.is_locked())

            restarted = make_store(root)
            self.assertTrue(restarted.is_locked())
            self.assertFalse(restarted.unlock(pin="0000"))
            self.assertTrue(restarted.is_locked())
            self.assertTrue(restarted.unlock(pin="4829"))
            self.assertFalse(restarted.is_locked())
            self.assertFalse(make_store(root).is_locked())

    def test_access_key_unlock_helper_and_recovery_path(self):
        self.assertTrue(verify_access_key("secret-key", "secret-key"))
        self.assertFalse(verify_access_key("secret-key", "other-key"))
        self.assertFalse(verify_access_key("", "secret-key"))
        self.assertFalse(verify_access_key("secret-key", ""))
        self.assertFalse(verify_access_key(None, "secret-key"))
        self.assertTrue(WallLockStore.verify_access_key("ключ", "ключ"))

        with tempfile.TemporaryDirectory() as tmp:
            clock = FakeClock()
            store = make_store(Path(tmp), clock)
            store.set_pin("4829")
            store.lock()
            self.assertFalse(store.unlock(access_key="secret-key", supplied_key="wrong"))
            self.assertTrue(store.is_locked())
            self.assertTrue(store.unlock(access_key="secret-key", supplied_key="secret-key"))
            self.assertFalse(store.is_locked())

            # The owner access key still works while PIN attempts are throttled.
            store.lock()
            for _ in range(5):
                self.assertFalse(store.verify_pin("0000"))
            self.assertGreater(store.retry_after(), 0)
            self.assertFalse(store.unlock(pin="4829"))
            self.assertTrue(store.unlock(access_key="secret-key", supplied_key="secret-key"))
            self.assertEqual(store.retry_after(), 0.0)

    def test_lock_without_pin_uses_access_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(Path(tmp))
            store.lock()
            self.assertTrue(store.is_locked())
            self.assertFalse(store.unlock(access_key="secret-key", supplied_key="nope"))
            self.assertTrue(store.unlock(access_key="secret-key", supplied_key="secret-key"))
            self.assertFalse(store.is_locked())

    def test_auto_lock_idle_and_activity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clock = FakeClock()
            store = make_store(root, clock)
            store.set_pin("4829")
            for bad in (1, 14, 86401, -1, True, 15.5, "15"):
                with self.subTest(bad=bad):
                    with self.assertRaises(WallLockError):
                        store.set_auto_lock(bad)

            store.set_auto_lock(15)
            self.assertEqual(store.status()["auto_lock_seconds"], 15)
            clock.advance(14)
            self.assertFalse(store.auto_lock_if_idle())
            self.assertFalse(store.is_locked())
            store.note_activity()
            clock.advance(14)
            self.assertFalse(store.auto_lock_if_idle())
            clock.advance(1)
            self.assertTrue(store.auto_lock_if_idle())
            self.assertTrue(store.is_locked())
            self.assertTrue(make_store(root, clock).is_locked())

            # Activity while locked does not unlock the wall.
            store.note_activity()
            self.assertTrue(store.is_locked())

            store.unlock(pin="4829")
            store.set_auto_lock(0)
            clock.advance(100_000)
            self.assertFalse(store.auto_lock_if_idle())
            self.assertFalse(store.is_locked())

    def test_unlock_tokens_expire_idle_revoke_and_do_not_leak(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clock = FakeClock()
            store = make_store(root, clock, unlock_idle_seconds=10)
            store.set_pin("4829")
            store.lock()
            store.unlock(pin="4829")

            token = store.issue_unlock_token(ttl_seconds=60)
            raw = store.path.read_text(encoding="utf-8")
            self.assertNotIn(token, raw)
            self.assertNotIn(token, json.dumps(store.status()))
            self.assertTrue(store.validate_unlock_token(token))
            self.assertEqual(store.status()["unlock_token_count"], 1)

            clock.advance(9)
            self.assertTrue(store.validate_unlock_token(token))
            clock.advance(10)
            self.assertFalse(store.validate_unlock_token(token))
            self.assertEqual(store.status()["unlock_token_count"], 0)

            short = store.issue_unlock_token(ttl_seconds=5)
            clock.advance(5)
            self.assertFalse(store.validate_unlock_token(short))

            first = store.issue_unlock_token(ttl_seconds=60)
            second = store.issue_unlock_token(ttl_seconds=60)
            self.assertTrue(store.validate_unlock_token(first))
            store.revoke_unlock_tokens()
            self.assertFalse(store.validate_unlock_token(first))
            self.assertFalse(store.validate_unlock_token(second))

            token = store.issue_unlock_token(ttl_seconds=60)
            store.lock()
            self.assertFalse(store.validate_unlock_token(token))
            store.unlock(pin="4829")
            self.assertFalse(store.validate_unlock_token(token))

            for bad in (0, -1, True, "60", 10**9):
                with self.subTest(bad=bad):
                    with self.assertRaises(WallLockError):
                        store.issue_unlock_token(ttl_seconds=bad)

    def test_status_and_idle_view_have_no_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            clock = FakeClock()
            store = make_store(Path(tmp), clock)
            store.set_pin("4829")
            store.lock()
            status = store.status()
            self.assertEqual(
                set(status),
                {
                    "pin_set",
                    "locked",
                    "auto_lock_seconds",
                    "retry_after",
                    "corrupt",
                    "unlock_token_count",
                    "min_pin_length",
                    "max_pin_length",
                },
            )
            self.assertTrue(status["pin_set"])
            self.assertTrue(status["locked"])
            self.assertFalse(status["corrupt"])
            self.assertNotIn("4829", json.dumps(status))
            self.assertNotIn("salt", json.dumps(status))
            self.assertNotIn("hash", json.dumps(status))

            store.unlock(pin="4829")
            token = store.issue_unlock_token(ttl_seconds=60)
            self.assertNotIn(token, json.dumps(store.status()))

            title = "A very long chat title " + ("x" * 200) + "\nwith a newline"
            view = store.idle_view_status(latest_title=title, latest_at=clock.now - 60)
            self.assertEqual(set(view), {"locked", "has_recent_chat", "latest_title"})
            self.assertFalse(view["locked"])
            self.assertTrue(view["has_recent_chat"])
            self.assertLessEqual(len(view["latest_title"]), 80)
            self.assertNotIn("\n", view["latest_title"])
            self.assertNotIn("x" * 100, view["latest_title"])

            old = store.idle_view_status(latest_title="Old chat", latest_at=clock.now - 90_000)
            self.assertFalse(old["has_recent_chat"])
            self.assertEqual(old["latest_title"], "Old chat")
            empty = store.idle_view_status()
            self.assertFalse(empty["has_recent_chat"])
            self.assertEqual(empty["latest_title"], "")


class WallLockCorruptionTests(unittest.TestCase):
    def test_corrupt_state_fails_closed_and_can_recover(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / ".offgrid"
            state.mkdir(mode=0o700)
            path = state / "wall-lock.json"
            path.write_text("{not json", encoding="utf-8")

            store = make_store(root)
            status = store.status()
            self.assertTrue(status["corrupt"])
            self.assertTrue(status["locked"])
            self.assertFalse(status["pin_set"])
            self.assertEqual(status["error"], CORRUPT_MESSAGE)
            self.assertTrue(store.is_locked())
            self.assertFalse(store.verify_pin("4829"))
            with self.assertRaises(WallLockError) as caught:
                store.unlock(pin="4829")
            self.assertEqual(caught.exception.status, 409)
            with self.assertRaises(WallLockError):
                store.set_pin("4829")
            with self.assertRaises(WallLockError):
                store.lock()
            with self.assertRaises(WallLockError):
                store.clear_pin("4829")

            recovered = store.recover()
            self.assertFalse(recovered["corrupt"])
            self.assertFalse(recovered["locked"])
            self.assertFalse(recovered["pin_set"])
            self.assertTrue((state / "wall-lock.json.corrupt").is_file())
            self.assertEqual(
                (state / "wall-lock.json.corrupt").read_text(encoding="utf-8"),
                "{not json",
            )
            self.assertFalse(make_store(root).status()["corrupt"])

    def test_invalid_schema_is_corrupt_and_force_set_pin_stays_locked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / ".offgrid"
            state.mkdir(mode=0o700)
            (state / "wall-lock.json").write_text(
                json.dumps({"version": 1, "locked": False, "pin": {"algorithm": "bad"}}),
                encoding="utf-8",
            )
            store = make_store(root)
            self.assertTrue(store.status()["corrupt"])
            store.set_pin("4829", force=True)
            self.assertFalse(store.status()["corrupt"])
            self.assertTrue(store.is_locked())
            self.assertTrue(store.pin_is_set())
            self.assertTrue(store.unlock(pin="4829"))
            self.assertFalse(store.is_locked())

    def test_force_clear_recovers_corrupt_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / ".offgrid"
            state.mkdir(mode=0o700)
            (state / "wall-lock.json").write_text("[]", encoding="utf-8")
            store = make_store(root)
            self.assertTrue(store.status()["corrupt"])
            self.assertTrue(store.clear_pin(force=True))
            self.assertFalse(store.status()["corrupt"])
            self.assertFalse(store.is_locked())

    @unittest.skipUnless(os.name == "posix", "symlink and permission checks need POSIX")
    def test_symlink_state_file_and_directory_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / ".offgrid"
            state.mkdir(mode=0o700)
            victim = root / "victim.txt"
            victim.write_text("keep me\n", encoding="utf-8")
            (state / "wall-lock.json").symlink_to(victim)
            with self.assertRaises(WallLockError) as caught:
                make_store(root)
            self.assertIn("symlink", str(caught.exception))
            self.assertEqual(victim.read_text(encoding="utf-8"), "keep me\n")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside = root / "outside"
            outside.mkdir()
            (root / ".offgrid").symlink_to(outside)
            with self.assertRaises(WallLockError) as caught:
                make_store(root)
            self.assertIn("symlink", str(caught.exception))
            self.assertFalse((outside / "wall-lock.json").exists())

    @unittest.skipUnless(os.name == "posix", "permission checks need POSIX")
    def test_corrupt_quarantine_and_new_state_are_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / ".offgrid"
            state.mkdir(mode=0o700)
            path = state / "wall-lock.json"
            path.write_text("bad", encoding="utf-8")
            os.chmod(path, 0o644)
            store = make_store(root)
            store.recover()
            self.assertEqual(stat.S_IMODE(store.state_dir.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(store.path.stat().st_mode), 0o600)
            self.assertEqual(
                stat.S_IMODE((state / "wall-lock.json.corrupt").stat().st_mode),
                0o600,
            )


if __name__ == "__main__":
    unittest.main()
