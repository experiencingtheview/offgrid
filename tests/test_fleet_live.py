"""Live fleet registry reload, moved peers, and FleetProvider refresh."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from offgrid import fleet_check
from offgrid.config import Config
from offgrid.fleet import Fleet, FleetError, FleetProvider, Peer
from offgrid.models import Message


class _LocalStub:
    model = "local-model"
    native_tools = None
    endpoint = "http://127.0.0.1:9/v1"

    def models(self):
        return ["local-model"]

    def health(self):
        return True, "local model ready"

    def chat(self, messages, **kwargs):
        return SimpleNamespace(text="local reply")

    def _parse(self, envelope, **kwargs):
        content = envelope["choices"][0]["message"]["content"]
        return SimpleNamespace(text=content)


class FleetRefreshTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config = Config(workspace=str(self.root), color=False, verbose=0)
        self.fleet = Fleet(self.config).load()
        self.fleet.add("desk", "http://192.168.1.20:8776", token="shared")

    def tearDown(self):
        self.tmp.cleanup()

    def test_refresh_picks_up_a_peer_added_by_another_process(self):
        other = Fleet(self.config).load()
        other.add("laptop", "http://192.168.1.30:8776", token="shared")

        self.assertTrue(self.fleet.refresh())
        self.assertEqual(
            sorted(peer.name for peer in self.fleet.peers), ["desk", "laptop"]
        )
        self.assertFalse(self.fleet.refresh())

    def test_refresh_picks_up_removed_and_changed_peers(self):
        other = Fleet(self.config).load()
        other.remove("desk")
        other.add("newdesk", "http://192.168.1.44:8776", token="shared")
        self.assertTrue(self.fleet.refresh())
        self.assertEqual([peer.name for peer in self.fleet.peers], ["newdesk"])
        self.assertEqual(self.fleet.peers[0].url, "http://192.168.1.44:8776")

    def test_refresh_removes_all_peers_when_registry_is_deleted(self):
        self.fleet.path.unlink()
        self.assertTrue(self.fleet.refresh())
        self.assertEqual(self.fleet.peers, [])
        self.assertTrue(self.fleet.refresh() is False)

    def test_refresh_ignores_a_corrupt_registry_and_keeps_last_good_list(self):
        other = Fleet(self.config).load()
        other.add("laptop", "http://192.168.1.30:8776", token="shared")
        self.fleet.path.write_text("{not json", encoding="utf-8")

        self.assertFalse(self.fleet.refresh())
        self.assertEqual([peer.name for peer in self.fleet.peers], ["desk"])

    def test_refresh_preserves_runtime_state_for_unchanged_peers(self):
        desk = self.fleet.peers[0]
        desk.last_seen = 111.0
        desk.latency_ms = 4.2
        desk.last_error = "model busy"
        desk.models = ("qwen",)
        self.fleet._retry_after[desk.url] = time.time() + 60

        other = Fleet(self.config).load()
        other.add("laptop", "http://192.168.1.30:8776", token="shared")
        self.assertTrue(self.fleet.refresh())

        kept = next(peer for peer in self.fleet.peers if peer.name == "desk")
        self.assertEqual(kept.last_seen, 111.0)
        self.assertEqual(kept.latency_ms, 4.2)
        self.assertEqual(kept.last_error, "model busy")
        self.assertEqual(kept.models, ("qwen",))
        self.assertIn(kept.url, self.fleet._retry_after)
        laptop = next(peer for peer in self.fleet.peers if peer.name == "laptop")
        self.assertEqual(laptop.last_seen, 0.0)

    def test_changed_token_or_url_resets_runtime_state(self):
        desk = self.fleet.peers[0]
        desk.last_seen = 111.0
        desk.latency_ms = 4.2
        desk.last_error = "old error"
        self.fleet._retry_after[desk.url] = time.time() + 60

        other = Fleet(self.config).load()
        other.register(
            Peer(name="desk", url="http://192.168.1.20:8776", token="new-token")
        )
        self.assertTrue(self.fleet.refresh())

        changed = self.fleet.peers[0]
        self.assertEqual(changed.token, "new-token")
        self.assertEqual(changed.last_seen, 0.0)
        self.assertEqual(changed.last_error, "")
        self.assertNotIn(changed.url, self.fleet._retry_after)

    def test_force_reload_reads_same_content_again(self):
        self.assertFalse(self.fleet.refresh())
        self.assertTrue(self.fleet.refresh(force=True))

    def test_refresh_picks_up_same_size_rewrite(self):
        raw = self.fleet.path.read_text(encoding="utf-8")
        # Same byte length, different URL address and token.
        changed = raw.replace("192.168.1.20", "192.168.1.99").replace(
            "shared", "other1"
        )
        self.fleet.path.write_text(changed, encoding="utf-8")
        self.assertTrue(self.fleet.refresh())
        self.assertEqual(self.fleet.peers[0].url, "http://192.168.1.99:8776")
        self.assertEqual(self.fleet.peers[0].token, "other1")


class FastWatcherMovedPeerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config = Config(workspace=str(self.root), color=False, verbose=0)
        self.fleet = Fleet(self.config).load()
        self.fleet.add("desk", "http://192.168.1.20:8776", token="shared")
        data = json.loads(self.fleet.path.read_text(encoding="utf-8"))
        data["peers"][0]["last_seen"] = time.time()
        self.fleet.path.write_text(json.dumps(data), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_fast_watcher_finds_moved_peer_and_updates_registry(self):
        entry = {
            "offgrid": 1,
            "name": "desk",
            "host": "192.168.1.55",
            "port": 9000,
            "models": ["qwen"],
        }

        def awake(peer, opener, timeout):
            return peer["url"] == "http://192.168.1.55:9000"

        with (
            mock.patch(
                "offgrid.fleet_check._discover_replies", return_value=[entry]
            ) as discover,
            mock.patch("offgrid.fleet_check._peer_awake", side_effect=awake),
        ):
            self.assertTrue(fleet_check.any_peer_awake(self.root, timeout=0.2))
        discover.assert_called_once()
        reloaded = Fleet(self.config).load()
        self.assertEqual(reloaded.peers[0].url, "http://192.168.1.55:9000")
        self.assertEqual(reloaded.peers[0].token, "shared")

    def test_fast_watcher_does_not_discover_for_a_never_seen_peer(self):
        data = json.loads(self.fleet.path.read_text(encoding="utf-8"))
        data["peers"][0]["last_seen"] = 0
        self.fleet.path.write_text(json.dumps(data), encoding="utf-8")
        with (
            mock.patch("offgrid.fleet_check._peer_awake", return_value=False),
            mock.patch("offgrid.fleet_check._discover_replies") as discover,
        ):
            self.assertFalse(
                fleet_check.any_peer_awake(self.root, timeout=0.1)
            )
        discover.assert_not_called()


class FleetProviderLiveReloadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config = Config(
            workspace=str(self.root),
            color=False,
            verbose=0,
            fleet=True,
            fleet_timeout=2,
        )
        self.fleet = Fleet(self.config).load()
        self.provider = FleetProvider(_LocalStub(), self.fleet, self.config)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_peer_added_live_is_used_without_restarting_the_provider(self):
        other = Fleet(self.config).load()
        other.add("desk", "http://192.168.1.20:8776", token="shared")
        info = {"offgrid": 1, "tier": "capable", "models": ["qwen"]}
        reply = {"choices": [{"message": {"content": "peer reply"}}]}
        with (
            mock.patch("offgrid.fleet._get", return_value=info),
            mock.patch("offgrid.fleet._post", return_value=reply),
        ):
            result = self.provider.chat([Message("user", "hello")])

        self.assertEqual(result.text, "peer reply")
        self.assertEqual(self.provider.routes, {"desk": 1})
        self.assertEqual([peer.name for peer in self.fleet.peers], ["desk"])

    def test_a_peer_removed_live_is_not_contacted(self):
        other = Fleet(self.config).load()
        other.add("desk", "http://192.168.1.20:8776", token="shared")
        self.provider._refresh_fleet()
        self.assertEqual([peer.name for peer in self.fleet.peers], ["desk"])
        other.remove("desk")
        with mock.patch("offgrid.fleet._get") as get:
            result = self.provider.chat([Message("user", "hello")])

        self.assertEqual(result.text, "local reply")
        self.assertEqual(self.fleet.peers, [])
        get.assert_not_called()

    def test_health_refreshes_before_checking_peers(self):
        local = _LocalStub()
        local.health = lambda: (False, "local model is off")
        provider = FleetProvider(local, self.fleet, self.config)
        other = Fleet(self.config).load()
        other.add("desk", "http://192.168.1.20:8776", token="shared")
        with mock.patch(
            "offgrid.fleet._get",
            return_value={"offgrid": 1, "models": ["qwen"]},
        ):
            ok, message = provider.health()
        self.assertTrue(ok)
        self.assertIn("desk", message)


class FindMovedPeerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config = Config(
            workspace=str(self.root), color=False, verbose=0, fleet_port=8776
        )
        self.fleet = Fleet(self.config).load()
        self.fleet.add("desk", "http://192.168.1.20:8776", token="shared")
        self.entry = {
            "offgrid": 1,
            "name": "desk",
            "host": "192.168.1.55",
            "port": 9000,
            "tier": "workstation",
            "models": ["qwen"],
        }

    def tearDown(self):
        self.tmp.cleanup()

    def test_find_moved_updates_url_and_saves_without_changing_token(self):
        with mock.patch.object(Fleet, "discover", return_value=[dict(self.entry)]):
            moved = self.fleet.find_moved("DESK", timeout=0.2)

        self.assertIsNotNone(moved)
        self.assertEqual(moved.name, "desk")
        self.assertEqual(moved.url, "http://192.168.1.55:9000")
        self.assertEqual(moved.token, "shared")
        self.assertEqual(moved.tier, "workstation")
        reloaded = Fleet(self.config).load()
        self.assertEqual(reloaded.peers[0].url, "http://192.168.1.55:9000")

    def test_find_moved_matches_a_unique_name_suffix(self):
        other = Fleet(self.config).load()
        other.add("desk-2", "http://192.168.1.20:8776", token="shared")
        with mock.patch.object(Fleet, "discover", return_value=[dict(self.entry)]):
            moved = other.find_moved("desk-2")

        self.assertIsNotNone(moved)
        self.assertEqual(moved.url, "http://192.168.1.55:9000")

    def test_ambiguous_discovery_does_not_move_a_peer(self):
        second = dict(self.entry, host="192.168.1.77", name="desk-3")
        first = dict(self.entry, name="desk-2")
        with mock.patch.object(Fleet, "discover", return_value=[first, second]):
            moved = self.fleet.find_moved("desk")

        self.assertIsNone(moved)
        self.assertEqual(self.fleet.peers[0].url, "http://192.168.1.20:8776")

    def test_public_discovery_address_is_refused(self):
        public = dict(self.entry, host="8.8.8.8")
        with mock.patch.object(Fleet, "discover", return_value=[public]):
            moved = self.fleet.find_moved("desk")

        self.assertIsNone(moved)
        self.assertEqual(self.fleet.peers[0].url, "http://192.168.1.20:8776")

    def test_discovery_timeout_is_bounded(self):
        with mock.patch.object(Fleet, "discover", return_value=[]) as discover:
            self.assertIsNone(self.fleet.find_moved("desk", timeout=99))

        discover.assert_called_once()
        self.assertLessEqual(discover.call_args.kwargs["timeout"], 5.0)
        self.assertGreater(discover.call_args.kwargs["timeout"], 0)

    def test_ping_retries_a_previously_seen_moved_peer(self):
        peer = self.fleet.peers[0]
        peer.last_seen = time.time()
        calls = []

        def fake_get(url, token="", timeout=5):
            calls.append(url)
            if len(calls) == 1:
                raise FleetError("unreachable (timed out)")
            return {"offgrid": 1, "tier": "capable", "models": ["qwen"]}

        with (
            mock.patch("offgrid.fleet._get", side_effect=fake_get),
            mock.patch.object(Fleet, "discover", return_value=[dict(self.entry)]),
        ):
            ok = self.fleet.ping(peer, timeout=0.2)

        self.assertTrue(ok)
        self.assertEqual(
            calls,
            [
                "http://192.168.1.20:8776/fleet/info",
                "http://192.168.1.55:9000/fleet/info",
            ],
        )
        self.assertEqual(peer.url, "http://192.168.1.55:9000")
        self.assertEqual(peer.last_error, "")

    def test_ping_does_not_discover_for_a_never_seen_peer_by_default(self):
        with (
            mock.patch("offgrid.fleet._get", side_effect=FleetError("refused")),
            mock.patch.object(Fleet, "discover") as discover,
        ):
            ok = self.fleet.ping(self.fleet.peers[0], timeout=0.2)

        self.assertFalse(ok)
        discover.assert_not_called()

    def test_ping_rediscovers_on_first_failure_when_explicitly_enabled(self):
        calls = []

        def fake_get(url, token="", timeout=5):
            calls.append(url)
            if len(calls) == 1:
                raise FleetError("unreachable (timed out)")
            return {"offgrid": 1, "models": ["qwen"]}

        with (
            mock.patch("offgrid.fleet._get", side_effect=fake_get),
            mock.patch.object(Fleet, "discover", return_value=[dict(self.entry)]),
        ):
            ok = self.fleet.ping(self.fleet.peers[0], timeout=0.2, rediscover=True)

        self.assertTrue(ok)
        self.assertEqual(len(calls), 2)

    def test_ping_can_disable_rediscovery(self):
        peer = self.fleet.peers[0]
        peer.last_seen = time.time()
        with (
            mock.patch("offgrid.fleet._get", side_effect=FleetError("timed out")),
            mock.patch.object(Fleet, "discover") as discover,
        ):
            ok = self.fleet.ping(peer, timeout=0.2, rediscover=False)

        self.assertFalse(ok)
        discover.assert_not_called()


if __name__ == "__main__":
    unittest.main()
