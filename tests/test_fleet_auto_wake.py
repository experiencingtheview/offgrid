"""Automatic Wake-on-LAN from FleetProvider.chat with cooldown and bounds."""

import os
import unittest
from types import SimpleNamespace
from unittest import mock

from offgrid.models import Message
from offgrid.fleet import (
    DEFAULT_WAKE_COOLDOWN_SECONDS,
    DEFAULT_WAKE_WAIT_SECONDS,
    FleetError,
    FleetProvider,
    Peer,
)


class _LocalStub:
    model = "local-model"
    native_tools = None
    endpoint = "http://127.0.0.1:9/v1"

    def __init__(self):
        self.calls = []

    def models(self):
        return ["local-model"]

    def health(self):
        return True, "local ready"

    def chat(self, messages, **kwargs):
        self.calls.append((list(messages), kwargs))
        return SimpleNamespace(text="local reply")

    def _parse(self, envelope, **kwargs):
        return SimpleNamespace(text=envelope["choices"][0]["message"]["content"])


class _FakeFleet:
    def __init__(self, peers):
        self.peers = list(peers)
        self.available_calls = []
        self.wake_calls = []
        self.wake_error = None
        self.wake_result = None
        self.before_empty = True
        self.after_wake_answers = []
        self.after_wake_calls = 0

    def refresh(self):
        return False

    def available(self, limit=3, timeout=3, cooldown=False, **kwargs):
        self.available_calls.append(
            {"limit": limit, "timeout": timeout, "cooldown": cooldown}
        )
        if cooldown:
            return []
        if self.wake_calls:
            self.after_wake_calls += 1
            if isinstance(self.after_wake_answers, list):
                if self.after_wake_calls <= len(self.after_wake_answers):
                    return self.after_wake_answers[self.after_wake_calls - 1]
                return []
            if self.after_wake_answers:
                return list(self.peers)
        return []

    def wake_peer(self, name, **kwargs):
        self.wake_calls.append(name)
        if self.wake_error is not None:
            raise self.wake_error
        if self.wake_result is not None:
            return dict(self.wake_result)
        answer = list(self.peers) if self.after_wake_answers is True else []
        if answer:
            self.after_wake_answers = [answer]
        return {"ok": True, "name": name, "sent": 3, "mac": "aa:bb:cc:dd:ee:ff"}

    def mark_failed(self, peer, error):
        pass


class AutoWakeTests(unittest.TestCase):
    def setUp(self):
        self.peer = Peer(
            name="desk",
            url="http://192.168.1.20:8776",
            token="secret-token",
            mac="aa:bb:cc:dd:ee:ff",
        )
        self.local = _LocalStub()
        self.fleet = _FakeFleet([self.peer])
        self.config = SimpleNamespace(
            temperature=0.2,
            max_tokens=100,
            fleet_timeout=3.0,
            fleet=True,
        )
        self.provider = FleetProvider(self.local, self.fleet, self.config)
        self.env = mock.patch.dict(os.environ, {}, clear=False)
        self.env.start()
        for name in (
            "OFFGRID_FLEET_AUTO_WAKE",
            "OFFGRID_FLEET_WAKE_COOLDOWN_SECONDS",
            "OFFGRID_FLEET_WAKE_WAIT_SECONDS",
        ):
            os.environ.pop(name, None)
        self.addCleanup(self.env.stop)

    def _post_envelope(self):
        return {"choices": [{"message": {"content": "peer reply"}}]}

    def test_wakes_sleeping_peer_once_then_routes_to_it(self):
        self.fleet.after_wake_answers = [[self.peer]]
        with mock.patch("offgrid.fleet._post", return_value=self._post_envelope()) as post:
            with mock.patch("offgrid.fleet.time.sleep") as sleep:
                completion = self.provider.chat([Message("user", "hi")])

        self.assertEqual(completion.text, "peer reply")
        self.assertEqual(self.fleet.wake_calls, ["desk"])
        self.assertEqual(self.provider.wake_attempts, 1)
        self.assertEqual(self.provider.last_wake, "desk")
        self.assertEqual(self.provider.last_wake_error, "")
        self.assertEqual(self.provider.routes, {"desk": 1})
        self.assertEqual(self.local.calls, [])
        self.assertEqual(post.call_count, 1)
        self.assertEqual(post.call_args.kwargs["token"], "secret-token")
        # The first probe uses normal cooldown, the post-wake probe bypasses
        # the short failed-ping cooldown so the just-woken PC can answer.
        self.assertEqual(
            [call["cooldown"] for call in self.fleet.available_calls],
            [True, False],
        )
        sleep.assert_not_called()

    def test_peer_without_mac_is_not_woken(self):
        self.fleet.peers = [
            Peer(name="desk", url="http://192.168.1.20:8776", token="t")
        ]
        with mock.patch("offgrid.fleet.time.sleep") as sleep:
            completion = self.provider.chat([Message("user", "hi")])

        self.assertEqual(completion.text, "local reply")
        self.assertEqual(self.fleet.wake_calls, [])
        self.assertEqual(self.provider.wake_attempts, 0)
        self.assertEqual(self.provider.last_peer_failure, "desk")
        sleep.assert_not_called()

    def test_auto_wake_can_be_disabled(self):
        os.environ["OFFGRID_FLEET_AUTO_WAKE"] = "0"
        with mock.patch("offgrid.fleet.time.sleep") as sleep:
            completion = self.provider.chat([Message("user", "hi")])

        self.assertEqual(completion.text, "local reply")
        self.assertEqual(self.fleet.wake_calls, [])
        self.assertEqual(self.provider.wake_attempts, 0)
        sleep.assert_not_called()

    def test_cooldown_prevents_repeated_wake_attempts(self):
        os.environ["OFFGRID_FLEET_WAKE_WAIT_SECONDS"] = "0"
        with mock.patch("offgrid.fleet.time.time", side_effect=[1000.0, 1030.0, 1061.0]):
            with mock.patch("offgrid.fleet.time.sleep") as sleep:
                first = self.provider.chat([Message("user", "one")])
                second = self.provider.chat([Message("user", "two")])
                third = self.provider.chat([Message("user", "three")])

        self.assertEqual([first.text, second.text, third.text], ["local reply"] * 3)
        self.assertEqual(self.fleet.wake_calls, ["desk", "desk"])
        self.assertEqual(self.provider.wake_attempts, 2)
        sleep.assert_not_called()

    def test_wake_error_is_contained_and_falls_back_locally(self):
        self.fleet.wake_error = FleetError("network down")
        with mock.patch("offgrid.fleet.time.sleep") as sleep:
            completion = self.provider.chat([Message("user", "hi")])

        self.assertEqual(completion.text, "local reply")
        self.assertEqual(self.fleet.wake_calls, ["desk"])
        self.assertEqual(self.provider.wake_attempts, 1)
        self.assertIn("network down", self.provider.last_wake_error)
        self.assertEqual(self.provider.last_peer_failure, "desk")
        # A failed wake does not enter the wait loop.
        self.assertEqual(len(self.fleet.available_calls), 1)
        sleep.assert_not_called()

    def test_zero_wait_retries_once_without_sleeping(self):
        os.environ["OFFGRID_FLEET_WAKE_WAIT_SECONDS"] = "0"
        with mock.patch("offgrid.fleet.time.sleep") as sleep:
            completion = self.provider.chat([Message("user", "hi")])

        self.assertEqual(completion.text, "local reply")
        self.assertEqual(self.fleet.wake_calls, ["desk"])
        self.assertEqual(
            [call["cooldown"] for call in self.fleet.available_calls],
            [True, False],
        )
        sleep.assert_not_called()

    def test_failed_wake_result_does_not_wait(self):
        self.fleet.wake_result = {"ok": False, "error": "socket blocked"}
        os.environ["OFFGRID_FLEET_WAKE_WAIT_SECONDS"] = "5"
        with mock.patch("offgrid.fleet.time.sleep") as sleep:
            completion = self.provider.chat([Message("user", "hi")])

        self.assertEqual(completion.text, "local reply")
        self.assertIn("socket blocked", self.provider.last_wake_error)
        self.assertEqual(len(self.fleet.available_calls), 1)
        sleep.assert_not_called()

    def test_wait_polls_until_peer_answers(self):
        os.environ["OFFGRID_FLEET_WAKE_WAIT_SECONDS"] = "5"
        self.fleet.after_wake_answers = [[], [self.peer]]
        with mock.patch("offgrid.fleet._post", return_value=self._post_envelope()):
            with mock.patch("offgrid.fleet.time.sleep") as sleep:
                completion = self.provider.chat([Message("user", "hi")])

        self.assertEqual(completion.text, "peer reply")
        self.assertEqual(
            [call["cooldown"] for call in self.fleet.available_calls],
            [True, False, False],
        )
        self.assertGreaterEqual(sleep.call_count, 1)

    def test_invalid_env_values_use_safe_defaults_and_clamps(self):
        os.environ["OFFGRID_FLEET_AUTO_WAKE"] = "maybe"
        os.environ["OFFGRID_FLEET_WAKE_COOLDOWN_SECONDS"] = "not-a-number"
        os.environ["OFFGRID_FLEET_WAKE_WAIT_SECONDS"] = "999"
        enabled, cooldown, wait = FleetProvider._auto_wake_settings()
        self.assertTrue(enabled)
        self.assertEqual(cooldown, DEFAULT_WAKE_COOLDOWN_SECONDS)
        self.assertEqual(wait, 60.0)

        os.environ["OFFGRID_FLEET_WAKE_COOLDOWN_SECONDS"] = "-5"
        os.environ["OFFGRID_FLEET_WAKE_WAIT_SECONDS"] = "inf"
        enabled, cooldown, wait = FleetProvider._auto_wake_settings()
        self.assertTrue(enabled)
        self.assertEqual(cooldown, 0.0)
        self.assertEqual(wait, DEFAULT_WAKE_WAIT_SECONDS)

    def test_summary_does_not_leak_token_after_wake(self):
        self.fleet.after_wake_answers = [[self.peer]]
        with mock.patch("offgrid.fleet._post", return_value=self._post_envelope()):
            self.provider.chat([Message("user", "hi")])
        summary = self.provider.summary()
        self.assertIn("desk", summary)
        self.assertNotIn("secret-token", summary)
        self.assertNotIn("secret-token", self.provider.last_wake_error)


if __name__ == "__main__":
    unittest.main()
