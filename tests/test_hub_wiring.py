"""Wiring tests for the phone-hub scaling in the real Studio hub paths.

Covers upgrade state selecting the model (chat-only and full runner), tier
hand-up and hand-down on chat turns, context scaling in the full runner,
throttle caps and pauses in the full runner, the full runner's own queue
guard, and the server mapping those errors to 503 and 429.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from offgrid import model_upgrade as up
from offgrid import throttle as th
from offgrid import tiers
from offgrid.config import Config
from offgrid.fleet import Fleet, FleetProvider, FleetServer
from offgrid.model_names import load_registry
from offgrid.models import Completion, Message, Stats
from offgrid.orchestrator import RunResult, Team
from offgrid.providers import LocalProvider
from offgrid.studio import (
    StudioBusy,
    StudioChatRunner,
    StudioRunner,
    StudioServer,
    StudioThrottled,
    _TierRoutingProvider,
)
from offgrid.ui import UI
from offgrid.workspace import Workspace
from tests.fake_llm import serve, text
from tests.test_phone_scaling import RecordingProvider, cap, request, running_server


def quiet_throttle():
    return th.ThermalBatteryThrottle(enabled=False)


def wait_guard_idle(case, server):
    deadline = time.time() + 3.0
    while time.time() < deadline:
        if server.load_guard.backpressure()["level"] == "idle":
            return
        time.sleep(0.01)
    case.fail("the guard did not return to idle")


class _FakeTeam:
    """A Team stand-in that makes one provider chat call and records the input."""

    def __init__(self, provider, config):
        self.provider = provider
        self.cfg = config
        self.max_tokens_cap = None
        self.runs = []
        self.started = threading.Event()
        self.release = threading.Event()
        self.release.set()

    def run(self, task, verify_override="", context=""):
        self.runs.append(
            {
                "task": task,
                "context": context,
                "cap": self.max_tokens_cap,
                "verify": verify_override,
            }
        )
        self.started.set()
        if not self.release.wait(10.0):
            raise RuntimeError("test team timed out")
        reply = self.provider.chat(
            [Message("user", task)],
            max_tokens=self.max_tokens_cap,
        )
        return RunResult(task=task, summary=reply.text or "", stats=Stats())


class WiredUpgradeModelSelectionTests(unittest.TestCase):
    def _promote(self, root, new="2b", old="0.5b"):
        state = up.load_state(root)
        state["active"] = old
        up.save_state(root, state)
        up.stage(root, new, cap(ram=5.62, disk=32.0, android=True))
        state = up.load_state(root)
        state["pending"]["self_test"] = {"passed": True}
        up.save_state(root, state)
        return up.promote(root)

    def test_active_model_reads_the_upgrade_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertIsNone(up.active_model(root))
            self._promote(root)
            active = up.active_model(root)
            self.assertEqual(active["model_key"], "2b")
            self.assertEqual(active["model"], "Qwen3.5-2B-Q4_K_M.gguf")
            self.assertEqual(active["rollback_target"], "0.5b")
            self.assertEqual(active["source"], "upgrade-state")

            up.rollback(root)
            rolled = up.active_model(root)
            self.assertEqual(rolled["model_key"], "0.5b")
            self.assertEqual(
                rolled["model"], "Qwen2.5-Coder-0.5B-Instruct-Q4_K_M.gguf"
            )
            self.assertIsNone(rolled["rollback_target"])

    def test_chat_runner_switches_model_on_promote_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = Config(
                endpoint="http://127.0.0.1:9/v1",
                model="setup-default",
                workspace=str(root),
                color=False,
                verbose=0,
                command_policy="deny",
            )
            opened = []

            def fake_open(provider_config):
                provider = RecordingProvider()
                provider.config = provider_config
                opened.append((provider_config.model, provider_config.endpoint))
                return provider

            with mock.patch(
                "offgrid.studio.open_provider", side_effect=fake_open
            ):
                runner = StudioChatRunner(config, Workspace(str(root)))
                first = runner.run("hello")
                self.assertEqual(first["meta"]["model_selection"], None)
                self.assertEqual(runner.info()["model"], "setup-default")

                self._promote(root)
                second = runner.run("hello again")
                self.assertEqual(
                    second["meta"]["model_selection"]["model_key"], "2b"
                )
                self.assertEqual(
                    second["meta"]["model_selection"]["via"], "config-model"
                )
                info = runner.info()
                self.assertEqual(info["model"], "Qwen3.5-2B-Q4_K_M.gguf")
                self.assertEqual(info["active_model"]["model_key"], "2b")

                up.rollback(root)
                third = runner.run("after rollback")
                self.assertEqual(
                    third["meta"]["model_selection"]["model_key"], "0.5b"
                )
                self.assertEqual(
                    runner.info()["model"],
                    "Qwen2.5-Coder-0.5B-Instruct-Q4_K_M.gguf",
                )
                # The cached provider is reused when the model did not change.
                runner.run("still rolled back")

            self.assertEqual(
                [item[0] for item in opened],
                [
                    "setup-default",
                    "Qwen3.5-2B-Q4_K_M.gguf",
                    "Qwen2.5-Coder-0.5B-Instruct-Q4_K_M.gguf",
                ],
            )

    def test_full_runner_rebuilds_the_team_when_the_upgrade_model_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = Config(
                endpoint="http://127.0.0.1:9/v1",
                model="setup-default",
                workspace=str(root),
                color=False,
                verbose=0,
                command_policy="deny",
                scale=False,
            )
            built = []
            provider = RecordingProvider()
            provider.config = config

            def fake_build(team_config):
                team = _FakeTeam(provider, team_config)
                built.append(team_config)
                return team

            with mock.patch(
                "offgrid.studio._probe_hardware",
                return_value=cap(ram=5.62, android=True),
            ):
                runner = StudioRunner(
                    config, Workspace(str(root)), throttle=quiet_throttle()
                )
                with mock.patch.object(
                    runner, "_build_team", side_effect=fake_build
                ):
                    first = runner.run("hello")
                    self.assertIsNone(first["meta"]["model_selection"])
                    self.assertEqual(
                        [item.model for item in built], ["setup-default"]
                    )

                    self._promote(root)
                    second = runner.run("hello again")
                    self.assertEqual(
                        second["meta"]["model_selection"]["model_key"], "2b"
                    )
                    self.assertEqual(built[-1].model, "Qwen3.5-2B-Q4_K_M.gguf")

                    up.rollback(root)
                    third = runner.run("after rollback")
                    self.assertEqual(
                        third["meta"]["model_selection"]["model_key"], "0.5b"
                    )
                    self.assertEqual(
                        built[-1].model,
                        "Qwen2.5-Coder-0.5B-Instruct-Q4_K_M.gguf",
                    )
                    runner.run("same model again")
            self.assertEqual(len(built), 3)

    def test_named_model_matches_the_upgrade_model_by_served_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._promote(root)
            config = Config(
                endpoint="http://127.0.0.1:9/v1",
                model="setup-default",
                workspace=str(root),
                color=False,
                verbose=0,
                command_policy="deny",
                scale=False,
            )
            load_registry(config, root).add(
                "Pocket",
                "http://127.0.0.1:8080/v1",
                "Qwen3.5-2B-Q4_K_M.gguf",
            )
            built = []

            def fake_build(team_config):
                provider = RecordingProvider()
                team = _FakeTeam(provider, team_config)
                built.append(team_config)
                return team

            with mock.patch(
                "offgrid.studio._probe_hardware",
                return_value=cap(ram=5.62, android=True),
            ):
                runner = StudioRunner(
                    config, Workspace(str(root)), throttle=quiet_throttle()
                )
                with mock.patch.object(
                    runner, "_build_team", side_effect=fake_build
                ):
                    promoted = runner.run("hello")
                    self.assertEqual(
                        built[-1].endpoint, "http://127.0.0.1:8080/v1"
                    )
                    self.assertEqual(built[-1].model, "Qwen3.5-2B-Q4_K_M.gguf")
                    selection = promoted["meta"]["model_selection"]
                    self.assertEqual(selection["via"], "named-model")
                    self.assertEqual(selection["named_model"], "Pocket")

                    explicit = runner.run("hello", model="Pocket")
                    self.assertIsNone(explicit["meta"]["model_selection"])
                    self.assertEqual(
                        built[-1].model, "Qwen3.5-2B-Q4_K_M.gguf"
                    )


class WiredFullRunnerScalingTests(unittest.TestCase):
    def test_team_uses_the_cap_and_the_briefing_carries_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = Config(
                workspace=str(root),
                color=False,
                verbose=0,
                command_policy="deny",
                scale=False,
                max_tokens=2048,
            )
            provider = RecordingProvider()
            team = Team(provider, Workspace(str(root)), config, UI(config))
            spec = team.agent_for("coder")
            team.max_tokens_cap = 96
            team._chat(spec, [Message("user", "hello")])
            self.assertEqual(provider.calls[-1]["max_tokens"], 96)
            team.max_tokens_cap = None
            team._chat(spec, [Message("user", "hello")], max_tokens=500)
            self.assertEqual(provider.calls[-1]["max_tokens"], 500)
            brief = team.briefing(
                "fix the pump", conversation="User: the fuse is 10A"
            )
            self.assertIn("CONVERSATION CONTEXT", brief)
            self.assertIn("the fuse is 10A", brief)

    def test_full_runner_hands_up_hands_down_and_compacts_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "peer").mkdir()
            peer_model = serve([], default=text("answered by the peer"))
            self.addCleanup(peer_model.stop)
            peer_config = Config(
                endpoint=peer_model.url,
                model="peer-model",
                workspace=str(root / "peer"),
                color=False,
                verbose=0,
            )
            fleet_server = FleetServer(
                peer_config,
                LocalProvider(peer_config),
                token="shared",
                port=0,
                name="desk",
            )
            self.addCleanup(fleet_server.stop)
            peer_port = fleet_server.start(host="127.0.0.1")

            local_model = serve([], default=text("answered here"))
            self.addCleanup(local_model.stop)
            config = Config(
                endpoint=local_model.url,
                model="local-model",
                workspace=str(root),
                color=False,
                verbose=0,
                command_policy="deny",
                fleet=True,
                fleet_timeout=5,
                max_tokens=2048,
                scale=False,
            )
            fleet = Fleet(config).load()
            fleet.add("desk", f"http://127.0.0.1:{peer_port}", token="shared")
            teams = []

            def fake_build(team_config):
                local = LocalProvider(team_config)
                provider = FleetProvider(
                    local, Fleet(team_config).load(), team_config
                )
                team = _FakeTeam(provider, team_config)
                teams.append(team)
                return team

            with mock.patch(
                "offgrid.studio._probe_hardware",
                return_value=cap(ram=5.62, android=True),
            ):
                runner = StudioRunner(
                    config, Workspace(str(root)), throttle=quiet_throttle()
                )
                with mock.patch.object(
                    runner, "_build_team", side_effect=fake_build
                ):
                    up_result = runner.run("explain why this plan fails")
                    self.assertIn(
                        "answered by the peer", up_result["content"]
                    )
                    self.assertEqual(
                        up_result["meta"]["tier"]["active"], "desk"
                    )
                    self.assertEqual(up_result["meta"]["tier"]["attempts"], [])
                    self.assertEqual(
                        up_result["meta"]["tier"]["phone_keeps"],
                        ["alerts", "voice"],
                    )
                    self.assertEqual(local_model.requests, [])

                    local_result = runner.run("hello")
                    self.assertIn("answered here", local_result["content"])
                    self.assertEqual(len(local_model.requests), 1)
                    tier = local_result["meta"]["tier"]
                    self.assertEqual(tier["decision"]["route"], "local")
                    self.assertEqual(tier["active"], "local")
                    self.assertEqual(tier["attempts"], [])

                    fleet_server.stop()
                    down_result = runner.run("explain why this plan fails")
                    self.assertIn("answered here", down_result["content"])
                    self.assertEqual(len(local_model.requests), 2)
                    down = down_result["meta"]["tier"]
                    self.assertEqual(down["active"], "local")
                    self.assertEqual(down["attempts"][0]["layer"], "desk")
                    self.assertTrue(down["decision"]["handed_down"])
                    self.assertIn("handed down", down["decision"]["reason"])

                    filler = (
                        "beans rice jars dry storage pantry shelf label " * 12
                    )
                    prior = [
                        {
                            "role": "user",
                            "content": (
                                "The greenhouse water pump uses a 10A fuse near "
                                "the charge controller. " + "x" * 60
                            ),
                        }
                    ]
                    for index in range(11):
                        prior.append(
                            {
                                "role": "user" if index % 2 == 0 else "assistant",
                                "content": f"Filler {index}: " + filler,
                            }
                        )
                    compact = runner.run(
                        "Which fuse does the greenhouse water pump need?",
                        context_messages=prior,
                    )
                    captured = teams[-1].runs[-1]["context"]
                    self.assertIn("10A", captured)
                    stats = compact["context"]
                    self.assertTrue(stats["compact"])
                    self.assertEqual(stats["profile"], "phone")
                    self.assertLessEqual(stats["output_chars"], 5000)
                    self.assertLessEqual(len(captured), 5200)

    def test_full_runner_throttle_pauses_and_caps_replies(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            readings = {
                "battery": 80.0,
                "temperature": 30.0,
                "charging": False,
            }
            throttle = th.ThermalBatteryThrottle(
                enabled=True,
                battery_sampler=lambda: readings["battery"],
                thermal_sampler=lambda: readings["temperature"],
                charging_sampler=lambda: readings["charging"],
            )
            config = Config(
                endpoint="http://127.0.0.1:9/v1",
                model="local-model",
                workspace=str(root),
                color=False,
                verbose=0,
                command_policy="deny",
                max_tokens=2048,
                scale=False,
            )
            provider = RecordingProvider()
            teams = []

            def fake_build(team_config):
                team = _FakeTeam(provider, team_config)
                teams.append(team)
                return team

            with mock.patch(
                "offgrid.studio._probe_hardware",
                return_value=cap(ram=5.62, android=True),
            ):
                runner = StudioRunner(
                    config, Workspace(str(root)), throttle=throttle
                )
                with mock.patch.object(
                    runner, "_build_team", side_effect=fake_build
                ):
                    readings["battery"] = 10.0
                    with self.assertRaises(StudioThrottled) as caught:
                        runner.run("hello")
                    self.assertIn(
                        "Alerts and voice stay on", str(caught.exception)
                    )
                    self.assertEqual(
                        caught.exception.decision["level"], "pause"
                    )
                    self.assertEqual(teams, [])
                    self.assertEqual(
                        runner.load_guard.backpressure()["level"], "idle"
                    )

                    # Hysteresis: resume at 30%, then a 25% battery caps replies.
                    readings["battery"] = 30.0
                    ok = runner.run("hello")
                    self.assertEqual(provider.calls[-1]["max_tokens"], 2048)
                    self.assertIsNone(ok["meta"]["tier"])

                    readings["battery"] = 25.0
                    reduced = runner.run("hello")
                    self.assertEqual(provider.calls[-1]["max_tokens"], 96)
                    self.assertEqual(reduced["content"], "reply 2")

                    # A caller may ask for fewer tokens, never more than 96 now.
                    runner.run("hello", max_tokens=50)
                    self.assertEqual(provider.calls[-1]["max_tokens"], 50)
                    runner.run("hello", max_tokens=4000)
                    self.assertEqual(provider.calls[-1]["max_tokens"], 96)

                    # Battery and heat back to normal: the hub's own limit wins.
                    readings.update(battery=80.0, temperature=30.0)
                    runner.run("hello", max_tokens=4000)
                    self.assertEqual(provider.calls[-1]["max_tokens"], 2048)

    def test_full_runner_queue_full_and_timeout_raise_busy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = Config(
                endpoint="http://127.0.0.1:9/v1",
                model="local-model",
                workspace=str(root),
                color=False,
                verbose=0,
                command_policy="deny",
                scale=False,
            )
            release = threading.Event()
            started = threading.Event()
            provider = RecordingProvider()
            provider.release = release
            provider.started = started

            def fake_build(team_config):
                team = _FakeTeam(provider, team_config)
                team.release = release
                team.started = started
                return team

            with mock.patch.dict(
                os.environ,
                {
                    "OFFGRID_CHAT_QUEUE_LIMIT": "1",
                    "OFFGRID_CHAT_COOLDOWN_SECONDS": "0",
                    "OFFGRID_CHAT_HEAVY_SECONDS": "0",
                    "OFFGRID_CHAT_QUEUE_TIMEOUT": "1",
                },
                clear=False,
            ):
                runner = StudioRunner(
                    config, Workspace(str(root)), throttle=quiet_throttle()
                )
            runner.queue_timeout = 2.5

            def wait_for(predicate, message):
                deadline = time.time() + 8.0
                while time.time() < deadline:
                    if predicate():
                        return
                    time.sleep(0.01)
                self.fail(message)

            outcomes = {}

            def call(name, text):
                try:
                    outcomes[name] = ("ok", runner.run(text))
                except Exception as exc:  # noqa: BLE001 - captured for the test
                    outcomes[name] = ("error", exc)

            with mock.patch(
                "offgrid.studio._probe_hardware",
                return_value=cap(ram=5.62, android=True),
            ):
                with mock.patch.object(
                    runner, "_build_team", side_effect=fake_build
                ):
                    first = threading.Thread(
                        target=call, args=("first", "first"), daemon=True
                    )
                    first.start()
                    self.assertTrue(started.wait(8.0))
                    second = threading.Thread(
                        target=call, args=("second", "second"), daemon=True
                    )
                    second.start()
                    wait_for(
                        lambda: len(runner.load_guard.status()["queued"]) == 1,
                        "second run never reached the runner queue",
                    )
                    self.assertTrue(runner.busy())
                    with self.assertRaises(StudioBusy) as full:
                        runner.run("third")
                    self.assertIn("queue is full", str(full.exception))
                    self.assertEqual(
                        full.exception.backpressure["queue_limit"], 1
                    )
                    self.assertGreaterEqual(full.exception.retry_after, 1)

                    second.join(8.0)
                    self.assertFalse(second.is_alive())
                    kind, exc = outcomes["second"]
                    self.assertEqual(kind, "error")
                    self.assertIsInstance(exc, StudioBusy)
                    self.assertIn("Timed out", str(exc))
                    self.assertGreaterEqual(exc.retry_after, 10)

                    release.set()
                    first.join(8.0)
                    self.assertFalse(first.is_alive())
                    self.assertEqual(outcomes["first"][0], "ok")
                    self.assertEqual(
                        runner.load_guard.backpressure()["level"], "idle"
                    )
                    self.assertFalse(runner.busy())

    def test_queued_full_run_rechecks_throttle_when_it_gets_the_slot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            readings = {"battery": 80.0, "temperature": 30.0, "charging": False}
            throttle = th.ThermalBatteryThrottle(
                enabled=True,
                battery_sampler=lambda: readings["battery"],
                thermal_sampler=lambda: readings["temperature"],
                charging_sampler=lambda: readings["charging"],
            )
            config = Config(
                endpoint="http://127.0.0.1:9/v1",
                model="local-model",
                workspace=str(root),
                color=False,
                verbose=0,
                command_policy="deny",
                scale=False,
            )
            release = threading.Event()
            started = threading.Event()
            provider = RecordingProvider()
            teams = []

            def fake_build(team_config):
                team = _FakeTeam(provider, team_config)
                team.release = release
                team.started = started
                teams.append(team)
                return team

            with mock.patch(
                "offgrid.studio._probe_hardware",
                return_value=cap(ram=5.62, android=True),
            ):
                runner = StudioRunner(
                    config, Workspace(str(root)), throttle=throttle
                )
                runner.queue_timeout = 5.0
                outcomes = {}

                def call(name, text):
                    try:
                        outcomes[name] = ("ok", runner.run(text))
                    except Exception as exc:  # noqa: BLE001 - captured for test
                        outcomes[name] = ("error", exc)

                with mock.patch.object(
                    runner, "_build_team", side_effect=fake_build
                ):
                    first = threading.Thread(
                        target=call, args=("first", "first"), daemon=True
                    )
                    first.start()
                    self.assertTrue(started.wait(8.0))
                    second = threading.Thread(
                        target=call, args=("second", "second"), daemon=True
                    )
                    second.start()
                    deadline = time.time() + 8.0
                    while time.time() < deadline:
                        if runner.load_guard.status()["queued"]:
                            break
                        time.sleep(0.01)
                    else:
                        self.fail("second run never reached the runner queue")
                    # The phone gets hot/empty while the second run waits.
                    readings["battery"] = 10.0
                    release.set()
                    first.join(8.0)
                    second.join(8.0)
                    self.assertFalse(first.is_alive())
                    self.assertFalse(second.is_alive())
            self.assertEqual(outcomes["first"][0], "ok")
            kind, exc = outcomes["second"]
            self.assertEqual(kind, "error")
            self.assertIsInstance(exc, StudioThrottled)
            self.assertIn("Alerts and voice stay on", str(exc))
            self.assertEqual(len(teams[0].runs), 1)
            self.assertEqual(runner.load_guard.backpressure()["level"], "idle")

    def test_tier_wrapper_forwards_the_escalation_model_override(self):
        local = RecordingProvider()
        local.model = "small-model"
        fleet = SimpleNamespace(peers=[], local=local)
        stack = tiers.build_stack(cap(ram=5.62, android=True), [])
        wrapper = _TierRoutingProvider(
            fleet, fleet, stack, "hello", prefer=""
        )
        self.assertEqual(wrapper.model, "small-model")
        wrapper.model = "big-model"
        self.assertEqual(wrapper.model, "big-model")
        self.assertEqual(local.model, "big-model")


class WiredServerErrorMappingTests(unittest.TestCase):
    class _RaisingRunner:
        def __init__(self, root, error):
            self.workspace = SimpleNamespace(root=str(root))
            self.error = error
            self.calls = 0

        def run(self, task, **kwargs):
            self.calls += 1
            raise self.error

    def _assert_guard_idle(self, server):
        wait_guard_idle(self, server)

    def test_server_maps_runner_busy_to_429_and_throttled_to_503(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            busy = StudioBusy(
                "The Studio team is busy and its queue is full. Try again shortly.",
                retry_after=7,
                backpressure={
                    "level": "full",
                    "queue_depth": 1,
                    "queue_limit": 1,
                    "plain": ["The queue is full; try again in 7 seconds."],
                },
            )
            runner = self._RaisingRunner(root, busy)
            with running_server(runner, throttle=quiet_throttle()) as server:
                status, headers, body = request(
                    server.port,
                    "/v1/chat/completions",
                    "POST",
                    {"messages": [{"role": "user", "content": "hello"}]},
                )
                self.assertEqual(status, 429, body)
                self.assertEqual(headers.get("retry-after"), "7")
                payload = json.loads(body)
                self.assertEqual(payload["error"]["type"], "offgrid_error")
                self.assertEqual(payload["error"]["code"], 429)
                self.assertIn("queue is full", payload["error"]["message"])
                self.assertEqual(payload["backpressure"]["queue_limit"], 1)
                self._assert_guard_idle(server)

                status, _, body = request(
                    server.port,
                    "/v1/chat/completions",
                    "POST",
                    {
                        "stream": True,
                        "messages": [{"role": "user", "content": "hello"}],
                    },
                )
                self.assertEqual(status, 200, body)
                self.assertIn("OffGrid is busy", body.decode("utf-8"))
                self._assert_guard_idle(server)

            throttled = StudioThrottled(
                {
                    "level": "pause",
                    "plain": [
                        "Heavy model work is paused: the battery is low.",
                        "Alerts and voice stay on.",
                    ],
                    "retry_after_seconds": 45,
                }
            )
            runner = self._RaisingRunner(root, throttled)
            with running_server(runner, throttle=quiet_throttle()) as server:
                status, headers, body = request(
                    server.port,
                    "/v1/chat/completions",
                    "POST",
                    {"messages": [{"role": "user", "content": "hello"}]},
                )
                self.assertEqual(status, 503, body)
                self.assertEqual(headers.get("retry-after"), "45")
                self.assertEqual(headers.get("x-offgrid-throttle"), "pause")
                payload = json.loads(body)
                self.assertEqual(
                    payload["error"]["type"], "offgrid_throttled"
                )
                self.assertIn(
                    "Alerts and voice stay on", payload["error"]["message"]
                )
                self.assertEqual(payload["throttle"]["level"], "pause")
                self._assert_guard_idle(server)

                status, _, body = request(
                    server.port,
                    "/v1/chat/completions",
                    "POST",
                    {
                        "stream": True,
                        "messages": [{"role": "user", "content": "hello"}],
                    },
                )
                self.assertEqual(status, 200, body)
                stream_text = body.decode("utf-8")
                self.assertIn("OffGrid paused heavy work", stream_text)
                self.assertIn("Alerts and voice stay on", stream_text)
                self._assert_guard_idle(server)

    def test_server_and_runner_share_one_throttle_and_full_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = Config(
                endpoint="http://127.0.0.1:9/v1",
                model="local-model",
                workspace=str(root),
                color=False,
                verbose=0,
                command_policy="deny",
                scale=False,
            )
            chat = StudioChatRunner(config, Workspace(str(root)))
            with running_server(chat) as server:
                self.assertIs(server.throttle, chat.throttle)

            custom = quiet_throttle()
            with running_server(chat, throttle=custom) as server:
                self.assertIs(server.throttle, custom)
                self.assertIs(chat.throttle, custom)

            full = StudioRunner(config, Workspace(str(root)), throttle=custom)
            with running_server(full) as server:
                self.assertIs(server.throttle, custom)
                self.assertIs(full.throttle, custom)
                # One guard admits hub requests and direct runner calls, and
                # /v1/offgrid/guard reports that same queue.
                self.assertIs(server.load_guard, full.load_guard)

    def test_server_full_runner_context_meta_guard_and_streaming_meta(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = Config(
                endpoint="http://127.0.0.1:9/v1",
                model="local-model",
                workspace=str(root),
                color=False,
                verbose=0,
                command_policy="deny",
                max_tokens=2048,
                scale=False,
            )
            provider = RecordingProvider()
            teams = []

            def fake_build(team_config):
                team = _FakeTeam(provider, team_config)
                teams.append(team)
                return team

            with mock.patch(
                "offgrid.studio._probe_hardware",
                return_value=cap(ram=5.62, android=True),
            ):
                runner = StudioRunner(
                    config, Workspace(str(root)), throttle=quiet_throttle()
                )
                with mock.patch.object(
                    runner, "_build_team", side_effect=fake_build
                ):
                    with running_server(runner) as server:
                        self.assertIs(server.load_guard, runner.load_guard)
                        filler = (
                            "beans rice jars dry storage pantry shelf label " * 12
                        )
                        messages = [
                            {
                                "role": "user",
                                "content": (
                                    "The greenhouse water pump uses a 10A fuse "
                                    "near the charge controller. " + "x" * 60
                                ),
                            }
                        ]
                        for index in range(11):
                            messages.append(
                                {
                                    "role": (
                                        "user" if index % 2 == 0 else "assistant"
                                    ),
                                    "content": f"Filler {index}: " + filler,
                                }
                            )
                        messages.append(
                            {
                                "role": "user",
                                "content": (
                                    "Which fuse does the greenhouse water "
                                    "pump need?"
                                ),
                            }
                        )
                        status, _, body = request(
                            server.port,
                            "/v1/chat/completions",
                            "POST",
                            {"messages": messages},
                        )
                        self.assertEqual(status, 200, body)
                        payload = json.loads(body)
                        self.assertTrue(payload["context"]["compact"])
                        self.assertEqual(payload["context"]["profile"], "phone")
                        self.assertIn("10A", teams[-1].runs[-1]["context"])
                        self.assertIn("tier", payload["meta"])
                        self.assertIsNone(payload["meta"]["tier"])
                        self.assertIsNone(payload["meta"]["model_selection"])
                        wait_guard_idle(self, server)

                        status, _, body = request(
                            server.port,
                            "/v1/chat/completions",
                            "POST",
                            {
                                "stream": True,
                                "messages": [
                                    {"role": "user", "content": "hello"}
                                ],
                            },
                        )
                        self.assertEqual(status, 200, body)
                        chunks = [
                            json.loads(line[len("data: ") :])
                            for line in body.decode("utf-8").splitlines()
                            if line.startswith("data: ")
                            and line != "data: [DONE]"
                        ]
                        self.assertTrue(chunks)
                        self.assertIn("meta", chunks[-1])
                        self.assertIsNone(chunks[-1]["meta"]["tier"])
                        wait_guard_idle(self, server)

    def test_server_maps_full_runner_requeued_throttle_pause_to_503(self):
        class SequenceThrottle:
            def __init__(self, levels):
                self.levels = list(levels)
                self.calls = 0

            def check(self):
                level = self.levels[min(self.calls, len(self.levels) - 1)]
                self.calls += 1
                if level == "pause":
                    return {
                        "level": "pause",
                        "plain": [
                            "Heavy model work is paused: the battery is low.",
                            "Alerts and voice stay on.",
                        ],
                        "max_tokens": None,
                        "retry_after_seconds": 60,
                    }
                return {
                    "level": "ok",
                    "plain": [],
                    "max_tokens": None,
                    "retry_after_seconds": 0,
                }

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = Config(
                endpoint="http://127.0.0.1:9/v1",
                model="local-model",
                workspace=str(root),
                color=False,
                verbose=0,
                command_policy="deny",
                scale=False,
            )
            provider = RecordingProvider()

            def fake_build(team_config):
                return _FakeTeam(provider, team_config)

            # Server checks before the queue and after owning the slot; the
            # runner checks again and sees the pause.
            throttle = SequenceThrottle(["ok", "ok", "pause"])
            with mock.patch(
                "offgrid.studio._probe_hardware",
                return_value=cap(ram=5.62, android=True),
            ):
                runner = StudioRunner(
                    config, Workspace(str(root)), throttle=throttle
                )
                with mock.patch.object(
                    runner, "_build_team", side_effect=fake_build
                ):
                    with running_server(runner, throttle=throttle) as server:
                        status, headers, body = request(
                            server.port,
                            "/v1/chat/completions",
                            "POST",
                            {"messages": [{"role": "user", "content": "hello"}]},
                        )
                        self.assertEqual(status, 503, body)
                        self.assertEqual(headers.get("retry-after"), "60")
                        self.assertEqual(
                            headers.get("x-offgrid-throttle"), "pause"
                        )
                        payload = json.loads(body)
                        self.assertEqual(
                            payload["error"]["type"], "offgrid_throttled"
                        )
                        self.assertIn(
                            "Alerts and voice stay on",
                            payload["error"]["message"],
                        )
                        self.assertEqual(provider.calls, [])
                        wait_guard_idle(self, server)


class WiredRemoteAccessRoutesTests(unittest.TestCase):
    def test_hub_http_routes_show_remote_status_and_send_tiny_alert(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = Config(
                endpoint="http://127.0.0.1:9/v1",
                model="local-model",
                workspace=str(root),
                color=False,
                verbose=0,
                command_policy="deny",
                scale=False,
            )
            runner = StudioRunner(
                config, Workspace(str(root)), throttle=quiet_throttle()
            )
            with running_server(runner) as server:
                status, _, body = request(server.port, "/v1/offgrid/phone/remote")
                self.assertEqual(status, 200, body)
                snap = json.loads(body)
                self.assertFalse(snap["relay_configured"])
                self.assertIn("/phone/api/remote", snap["allowed_paths"])
                self.assertTrue(snap["video"]["explicit_only"])
                self.assertFalse(snap["alerts"]["video_in_alert_queue"])
                self.assertNotIn(b"hub_token", body)
                self.assertNotIn(b"client_token", body)
                status, _, body = request(
                    server.port,
                    "/v1/offgrid/phone/remote/alert",
                    "POST",
                    {"title": "Gate open", "text": "Since noon", "level": "warning"},
                )
                self.assertEqual(status, 200, body)
                result = json.loads(body)
                self.assertEqual(result["path"], "queued")
                self.assertTrue(result["queued"])
                self.assertGreater(result["bytes"], 0)
                status, _, body = request(server.port, "/v1/offgrid/phone/remote")
                self.assertEqual(json.loads(body)["alerts"]["pending_local"], 1)
                status, _, body = request(
                    server.port,
                    "/v1/offgrid/phone/remote/alert",
                    "POST",
                    {"title": "Bad level", "level": "emergency"},
                )
                self.assertEqual(status, 400, body)


if __name__ == "__main__":
    unittest.main()
