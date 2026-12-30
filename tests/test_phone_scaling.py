"""Phone-hub scaling tests.

Covers measured auto-pick guardrails and the 1.5B/2B/3B rungs, hand-up and
hand-down tiers, summarize+retrieve context scaling, burst backpressure,
plain-language thermal/battery throttling and staged upgrade rollback.
All measurements are simulated; no real model or phone is required.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from offgrid import cli
from offgrid import context_scale as cs
from offgrid import load_guard as lg
from offgrid import model_picker as mp
from offgrid import model_upgrade as up
from offgrid import tiers
from offgrid import throttle as th
from offgrid.config import Config
from offgrid.hardware import Capability
from offgrid.memory import MemoryStore
from offgrid.models import Completion
from offgrid.studio import StudioChatRunner, StudioServer
from offgrid.workspace import Workspace


def cap(
    *,
    ram=5.62,
    disk=32.0,
    vram=0.0,
    machine="aarch64",
    android=True,
    cpu_count=8,
    tier="minimal",
):
    return Capability(
        os_name="linux",
        machine=machine,
        cpu_count=cpu_count,
        ram_gb=ram,
        disk_free_gb=disk,
        vram_gb=vram,
        android=android,
        tier=tier,
    )


def peer(name, *, kind="", tier="capable", ram=16.0, vram=0.0, **extra):
    data = {
        "name": name,
        "url": "http://192.168.1.50:8776",
        "ram_gb": ram,
        "vram_gb": vram,
        "tier": tier,
        "models": ["qwen-test"],
        "last_error": "",
    }
    if kind:
        data["kind"] = kind
    data.update(extra)
    return data


def request(port, path, method="GET", payload=None, headers=None, timeout=20):
    url = f"http://127.0.0.1:{port}{path}"
    data = None
    fields = dict(headers or {})
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        fields.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=fields, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return (
                response.status,
                {key.lower(): value for key, value in response.headers.items()},
                response.read(),
            )
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read()
        finally:
            exc.close()
        return exc.code, {key.lower(): value for key, value in exc.headers.items()}, body


class RecordingProvider:
    def __init__(self):
        self.calls = []
        self.model = "fake-model"
        self.native_tools = False
        self.started = threading.Event()
        self.release = threading.Event()
        self.release.set()

    def health(self):
        return True, ""

    def chat(self, messages, tools=None, tool_names=(), temperature=None, max_tokens=None):
        self.started.set()
        if not self.release.wait(10.0):
            raise RuntimeError("test provider timed out")
        self.calls.append(
            {
                "messages": list(messages),
                "tools": tools,
                "tool_names": tool_names,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
        )
        return Completion(text=f"reply {len(self.calls)}", prompt_tokens=7, completion_tokens=3)


@contextlib.contextmanager
def running_server(runner, **options):
    server = StudioServer("127.0.0.1", 0, runner, **options)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.stop()
        thread.join(timeout=3)


class PickerGuardrailTests(unittest.TestCase):
    def test_measured_5_62_gb_phone_picks_2b_with_guardrails_recorded(self):
        picked = mp.pick(
            5.62, disk_free_gb=20.0, android=True, tokens_per_sec=3.27, temperature_c=33.2
        )
        self.assertEqual(picked["model_key"], "2b")
        self.assertTrue(picked["guardrails_checked"])
        self.assertEqual(picked["measurements"]["tokens_per_sec"], 3.27)
        self.assertEqual(picked["measurements"]["temperature_c"], 33.2)
        self.assertEqual(picked["guardrail"]["min_tokens_per_sec"], 1.0)
        self.assertEqual(picked["guardrail"]["max_temperature_c"], 40.0)
        text = " ".join(picked["plain"])
        self.assertIn("Speed guardrail", text)
        self.assertIn("3.27", text)
        self.assertIn("Heat guardrail", text)

    def test_slow_or_hot_phone_steps_down_to_1_5b(self):
        slow = mp.pick(
            5.62, disk_free_gb=20.0, android=True, tokens_per_sec=0.8, temperature_c=33.0
        )
        self.assertEqual(slow["model_key"], "1.5b")
        self.assertTrue(slow["guardrails_checked"])
        row = next(r for r in slow["too_big"] if r["model_key"] == "2b")
        self.assertIn("tokens/sec", row["reason"])
        self.assertIn("1.5B", " ".join(slow["plain"]))

        hot = mp.pick(
            5.62, disk_free_gb=20.0, android=True, tokens_per_sec=3.2, temperature_c=41.0
        )
        self.assertEqual(hot["model_key"], "1.5b")
        row = next(r for r in hot["too_big"] if r["model_key"] == "2b")
        self.assertIn("heat guardrail", row["reason"])

    def test_very_hot_phone_steps_down_to_0_5b_then_no_fit(self):
        hot = mp.pick(
            5.62, disk_free_gb=20.0, android=True, tokens_per_sec=3.2, temperature_c=43.0
        )
        self.assertEqual(hot["model_key"], "0.5b")
        keys = {r["model_key"]: r["reason"] for r in hot["too_big"]}
        self.assertIn("heat guardrail", keys["2b"])
        self.assertIn("heat guardrail", keys["1.5b"])

        too_hot = mp.pick(
            5.62, disk_free_gb=20.0, android=True, tokens_per_sec=3.2, temperature_c=46.0
        )
        self.assertFalse(too_hot["fits"])
        self.assertIsNone(too_hot["model_key"])
        self.assertIn("thin client", too_hot["why"])
        self.assertTrue(too_hot["guardrails_checked"])

    def test_4_gb_phone_picks_1_5b_and_3_gb_phone_stays_on_0_5b(self):
        four = mp.pick(
            4.0, disk_free_gb=20.0, android=True, tokens_per_sec=3.0, temperature_c=30.0
        )
        self.assertEqual(four["model_key"], "1.5b")
        self.assertFalse(four["bundled"])
        self.assertEqual(four["file_gb"], 1.0)
        self.assertTrue(any("by hand" in line for line in four["plain"]))

        three = mp.pick(
            3.0, disk_free_gb=20.0, android=True, tokens_per_sec=3.0, temperature_c=30.0
        )
        self.assertEqual(three["model_key"], "0.5b")

    def test_3b_is_blocked_on_phones_even_with_big_ram_and_good_measurements(self):
        picked = mp.pick(
            8.0, disk_free_gb=64.0, android=True, tokens_per_sec=6.0, temperature_c=30.0
        )
        self.assertEqual(picked["model_key"], "2b")
        row = next(r for r in picked["too_big"] if r["model_key"] == "3b")
        self.assertIn("blocked on phones", row["reason"])
        check = mp.fits_properly(
            "3b", cap(ram=8.0, disk=64.0, android=True), tokens_per_sec=6.0, temperature_c=30.0
        )
        self.assertFalse(check["fits"])
        self.assertTrue(any("phone" in reason.lower() for reason in check["reasons"]))

    def test_small_computer_picks_3b_and_steps_down_when_slow_but_never_to_phone_only_1_5b(self):
        small_cap = cap(ram=8.0, disk=32.0, android=False, tier="capable", machine="aarch64")
        good = mp.pick_for_capability(small_cap, tokens_per_sec=4.0, temperature_c=33.0)
        self.assertEqual(good["device_tier"], "small_computer")
        self.assertEqual(good["model_key"], "3b")

        slow = mp.pick_for_capability(small_cap, tokens_per_sec=0.9, temperature_c=33.0)
        self.assertEqual(slow["model_key"], "0.5b")
        keys = [row["model_key"] for row in slow["too_big"]]
        self.assertIn("3b", keys)
        self.assertNotIn("1.5b", keys)

    def test_invalid_measurements_are_rejected_not_guessed(self):
        for bad in (float("nan"), float("inf"), -1.0, "fast", True):
            with self.subTest(value=bad):
                with self.assertRaises(mp.PickerError):
                    mp.pick(
                        5.62,
                        disk_free_gb=20.0,
                        android=True,
                        tokens_per_sec=bad,
                        temperature_c=30.0,
                    )
        for bad in (float("nan"), 200.0, -80.0, "warm", False):
            with self.subTest(temperature=bad):
                with self.assertRaises(mp.PickerError):
                    mp.pick(
                        5.62,
                        disk_free_gb=20.0,
                        android=True,
                        tokens_per_sec=3.0,
                        temperature_c=bad,
                    )

    def test_models_and_hardware_cli_accept_measured_guardrails(self):
        capability = cap(ram=5.62, android=True)
        with tempfile.TemporaryDirectory() as tmp:
            out = io.StringIO()
            with mock.patch("offgrid.hardware.probe", return_value=capability):
                with contextlib.redirect_stdout(out):
                    code = cli.main(
                        [
                            "models",
                            "pick",
                            "--tokens-per-sec",
                            "0.8",
                            "--temperature-c",
                            "33",
                            "--json",
                            "--workspace",
                            tmp,
                        ]
                    )
            self.assertEqual(code, 0)
            payload = json.loads(out.getvalue())
            self.assertEqual(payload["model_key"], "1.5b")
            self.assertTrue(payload["guardrails_checked"])

            out = io.StringIO()
            with mock.patch("offgrid.cli.probe", return_value=capability):
                with contextlib.redirect_stdout(out):
                    code = cli.main(
                        [
                            "hardware",
                            "--json",
                            "--no-scale",
                            "--tokens-per-sec",
                            "3.2",
                            "--temperature-c",
                            "41",
                            "--workspace",
                            tmp,
                        ]
                    )
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out.getvalue())["pick"]["model_key"], "1.5b")

            err = io.StringIO()
            with mock.patch("offgrid.hardware.probe", return_value=capability):
                with contextlib.redirect_stderr(err):
                    code = cli.main(
                        [
                            "models",
                            "pick",
                            "--tokens-per-sec",
                            "nan",
                            "--workspace",
                            tmp,
                        ]
                    )
            self.assertEqual(code, 2)
            self.assertIn("finite", err.getvalue())


class TierHandUpHandDownTests(unittest.TestCase):
    def _four_kinds(self):
        return tiers.build_stack(
            cap(),
            [
                peer("scrap1", kind="scrap_cluster", tier="modest", ram=8.0),
                peer("pi1", kind="pi", tier="modest", ram=8.0),
                peer("mini1", kind="mini_pc", tier="capable", ram=16.0),
                peer("rack1", kind="server", tier="workstation", ram=32.0),
            ],
        )

    def test_hand_up_names_scrap_cluster_pi_mini_pc_and_server(self):
        stack = self._four_kinds()
        kinds = {layer["label"]: layer["kind"] for layer in stack["layers"][1:]}
        self.assertEqual(kinds["scrap1"], "scrap_cluster")
        self.assertEqual(kinds["pi1"], "pi")
        self.assertEqual(kinds["mini1"], "mini_pc")
        self.assertEqual(kinds["rack1"], "server")
        self.assertEqual(stack["phone_keeps"], ["alerts", "voice"])
        for prefer, expected in (
            ("scrap_cluster", "scrap1"),
            ("pi", "pi1"),
            ("mini_pc", "mini1"),
            ("server", "rack1"),
        ):
            with self.subTest(prefer=prefer):
                decision = tiers.route("plan a multi-file refactor", stack, prefer=prefer)
                self.assertEqual(decision["route"], "lan")
                self.assertEqual(decision["target"], expected)
                self.assertEqual(decision["kind"], prefer)
                self.assertTrue(decision["handed_up"])
                self.assertEqual(decision["phone_keeps"], ["alerts", "voice"])
                self.assertFalse(decision["cloud"])
                lines = tiers.route_lines(decision)
                self.assertIn("Hand up to", lines[0])
                self.assertTrue(any("phone keeps alerts and voice" in line for line in lines))
                self.assertTrue(any("No cloud" in line for line in lines))

    def test_hand_up_uses_next_online_layer_and_skips_bad_peers(self):
        # Pi online, mini-PC is overloaded, server too hot -> Pi takes it.
        stack = tiers.build_stack(
            cap(),
            [
                peer("pi1", kind="pi", tier="modest", ram=8.0),
                peer("mini1", kind="mini_pc", tier="capable", queue_depth=3, queue_limit=2),
                peer("rack1", kind="server", tier="workstation", ram=32.0, temperature_c=45.0),
            ],
        )
        decision = tiers.route("plan a multi-file refactor", stack)
        self.assertEqual(decision["route"], "lan")
        self.assertEqual(decision["target"], "pi1")
        self.assertEqual(decision["tier"], "small_computer")
        by_name = {layer["label"]: layer for layer in stack["layers"][1:]}
        self.assertFalse(by_name["mini1"]["online"])
        self.assertIn("queue is full", by_name["mini1"]["unavailable_reason"])
        self.assertFalse(by_name["rack1"]["online"])
        self.assertIn("too hot", by_name["rack1"]["unavailable_reason"])

        # Pi low on battery (not charging) is skipped for the online mini-PC.
        stack = tiers.build_stack(
            cap(),
            [
                peer("pi1", kind="pi", tier="modest", ram=8.0, battery_percent=12.0, charging=False),
                peer("mini1", kind="mini_pc", tier="capable", ram=16.0),
            ],
        )
        decision = tiers.route("plan a multi-file refactor", stack)
        self.assertEqual(decision["target"], "mini1")
        lines = " ".join(tiers.route_lines(decision))
        self.assertIn("phone keeps alerts and voice", lines.lower())

    def test_overloaded_or_hot_peers_are_skipped_but_charging_low_battery_peer_is_allowed(self):
        stack = tiers.build_stack(
            cap(),
            [
                peer("pi1", kind="pi", tier="modest", ram=8.0, battery_percent=12.0, charging=True),
                peer("mini1", kind="mini_pc", tier="capable", ram=16.0, busy=True),
                peer("rack1", kind="server", tier="workstation", ram=32.0, status="offline"),
            ],
        )
        decision = tiers.route("plan a read-only refactor", stack)
        self.assertEqual(decision["target"], "pi1")
        by_name = {layer["label"]: layer for layer in stack["layers"][1:]}
        self.assertIn("busy", by_name["mini1"]["unavailable_reason"])
        self.assertFalse(by_name["rack1"]["online"])

    def test_hand_down_moves_server_to_mini_pc_to_pi_to_phone(self):
        stack = self._four_kinds()
        mini = tiers.hand_down(
            "plan a multi-file refactor", stack, failed="rack1", reason="timed out"
        )
        self.assertEqual(mini["route"], "lan")
        self.assertEqual(mini["target"], "mini1")
        self.assertEqual(mini["kind"], "mini_pc")
        self.assertTrue(mini["handed_down"])
        self.assertEqual(mini["handed_down_from"], "rack1")
        self.assertIn("timed out", mini["reason"])
        self.assertFalse(mini["cloud"])

        pi = tiers.hand_down(
            "plan a multi-file refactor", stack, failed="mini1", reason="overloaded"
        )
        self.assertEqual(pi["route"], "lan")
        self.assertEqual(pi["target"], "pi1")
        self.assertEqual(pi["kind"], "pi")
        self.assertTrue(pi["handed_down"])
        self.assertEqual(pi["handed_down_from"], "mini1")

        local = tiers.hand_down(
            "plan a multi-file refactor", stack, failed="pi1", reason="offline"
        )
        self.assertEqual(local["route"], "local")
        self.assertEqual(local["tier"], "phone")
        self.assertEqual(local["kind"], "phone")
        self.assertTrue(local["handed_down"])
        self.assertEqual(local["handed_down_from"], "pi1")
        self.assertEqual(local["phone_keeps"], ["alerts", "voice"])
        lines = tiers.route_lines(local)
        self.assertIn("Hand down", lines[0])
        self.assertIn("local device", lines[0])
        self.assertTrue(any("phone keeps alerts and voice" in line for line in lines))

    def test_malformed_peer_numbers_are_ignored_instead_of_crashing(self):
        stack = tiers.build_stack(
            cap(),
            [
                peer(
                    "pi1",
                    kind="pi",
                    tier="modest",
                    ram="not-a-number",
                    queue_depth=float("nan"),
                ),
                peer(
                    "mini1",
                    kind="mini_pc",
                    tier="capable",
                    ram=16.0,
                    queue_depth=float("inf"),
                    temperature_c=float("nan"),
                ),
            ],
        )
        by_name = {layer["label"]: layer for layer in stack["layers"][1:]}
        self.assertEqual(by_name["pi1"]["queue_depth"], 0)
        self.assertEqual(by_name["pi1"]["ram_gb"], 0.0)
        self.assertTrue(by_name["pi1"]["online"])
        self.assertEqual(by_name["mini1"]["queue_depth"], 0)
        self.assertIsNone(by_name["mini1"]["temperature_c"])
        decision = tiers.route("plan a refactor", stack)
        self.assertEqual(decision["route"], "lan")
        self.assertEqual(decision["target"], "pi1")
        self.assertEqual(decision["kind"], "pi")

    def test_hand_down_skips_offline_lower_peers_and_unknown_layer_is_rejected(self):
        stack = tiers.build_stack(
            cap(),
            [
                peer("pi1", kind="pi", tier="modest", ram=8.0, last_error="unreachable"),
                peer("mini1", kind="mini_pc", tier="capable", ram=16.0),
                peer("rack1", kind="server", tier="workstation", ram=32.0),
            ],
        )
        # mini1 is the next lower online layer; offline pi1 is not chosen.
        decision = tiers.hand_down("plan a refactor", stack, failed="rack1", reason="failed")
        self.assertEqual(decision["target"], "mini1")
        self.assertEqual(decision["kind"], "mini_pc")

        stack = tiers.build_stack(
            cap(), [peer("pi1", kind="pi", tier="modest", last_error="unreachable")]
        )
        local = tiers.hand_down("plan a refactor", stack, failed="pi1", reason="failed")
        self.assertEqual(local["route"], "local")

        with self.assertRaises(tiers.TierError):
            tiers.hand_down("plan a refactor", stack, failed="ghost")
        with self.assertRaises(tiers.TierError):
            tiers.route("plan a refactor", stack, prefer="toaster")

    def test_alerts_and_voice_never_hand_up_or_down_and_route_lines_stay_plain(self):
        stack = self._four_kinds()
        for text in (
            "alert: gate is open",
            "voice command: listen for the next question",
            "read aloud the plan for the refactor",
            "wake word status please",
            # Long voice phrases stay pinned too; length never moves voice
            # or alerts to a LAN layer.
            "read aloud " + " ".join(["refactor"] * 30),
            "listen to this plan " + " ".join(["migrate"] * 28),
        ):
            with self.subTest(text=text):
                up_decision = tiers.route(text, stack, prefer="server")
                self.assertEqual(up_decision["route"], "local")
                self.assertEqual(up_decision["tier"], "phone")
                self.assertFalse(up_decision["handed_up"])
                self.assertEqual(up_decision["phone_keeps"], ["alerts", "voice"])
                self.assertIn("alerts and voice", up_decision["reason"].lower())

                down = tiers.hand_down(text, stack, failed="rack1", reason="hot")
                self.assertEqual(down["route"], "local")
                self.assertFalse(down["handed_down"])
                self.assertEqual(down["phone_keeps"], ["alerts", "voice"])

    def test_tiers_cli_json_hand_up_and_hand_down(self):
        stack_peers = [peer("pi1", kind="pi", tier="modest", ram=8.0)]
        fleet = SimpleNamespace(peers=stack_peers)
        capability = cap()
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("offgrid.hardware.probe", return_value=capability), mock.patch(
                "offgrid.fleet.Fleet.load", return_value=fleet
            ):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = cli.main(
                        [
                            "tiers",
                            "route",
                            "plan a refactor",
                            "--to",
                            "pi",
                            "--json",
                            "--workspace",
                            tmp,
                        ]
                    )
                self.assertEqual(code, 0)
                payload = json.loads(out.getvalue())
                self.assertEqual(payload["target"], "pi1")
                self.assertEqual(payload["kind"], "pi")
                self.assertTrue(payload["handed_up"])

                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = cli.main(
                        [
                            "tiers",
                            "route",
                            "plan a refactor",
                            "--hand-down-from",
                            "pi1",
                            "--reason",
                            "busy",
                            "--json",
                            "--workspace",
                            tmp,
                        ]
                    )
                self.assertEqual(code, 0)
                payload = json.loads(out.getvalue())
                self.assertEqual(payload["route"], "local")
                self.assertTrue(payload["handed_down"])
                self.assertEqual(payload["handed_down_from"], "pi1")


class ContextScalingTests(unittest.TestCase):
    def _long_history(self):
        history = [
            {
                "role": "user",
                "content": "My greenhouse water pump runs on a 12V solar battery and the fuse is 10A.",
            },
            {
                "role": "assistant",
                "content": "Keep the 10A fuse between the panel and the charge controller. Check the pump label.",
            },
        ]
        for i in range(36):
            history.append(
                {
                    "role": "user",
                    "content": f"Filler question {i}: cooking beans and storing rice in dry jars takes time.",
                }
            )
            history.append(
                {
                    "role": "assistant",
                    "content": f"Filler answer {i}: rinse the jars, dry the lids and keep the pantry dark.",
                }
            )
        history.append({"role": "user", "content": "The pantry shelf is now labelled."})
        history.append({"role": "assistant", "content": "Good. Labels help everyone find the jars."})
        return history

    def test_profiles_scale_by_device_and_explicit_budget_caps_them(self):
        phone_low = cs.profile_for(android=True, ram_gb=3.0)
        phone = cs.profile_for(android=True, ram_gb=5.62)
        small = cs.profile_for(android=False, ram_gb=8.0)
        workhorse = cs.profile_for(android=False, ram_gb=16.0)
        workstation = cs.profile_for(android=False, ram_gb=32.0)
        self.assertEqual(
            [p.name for p in (phone_low, phone, small, workhorse, workstation)],
            ["phone_low", "phone", "small", "workhorse", "workstation"],
        )
        budgets = [p.max_chars for p in (phone_low, phone, small, workhorse, workstation)]
        self.assertEqual(budgets, sorted(budgets))
        self.assertEqual(len(set(budgets)), 5)

        capped = cs.profile_for(android=True, ram_gb=5.62, context_chars=2048)
        self.assertEqual(capped.name, "custom")
        self.assertEqual(capped.max_chars, 2048)
        self.assertLessEqual(capped.max_chars, phone.max_chars)
        self.assertIn("2048", capped.as_dict()["note"])

    def test_short_history_is_kept_without_summary(self):
        history = [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi, how can I help?"},
        ]
        plan = cs.plan_context(history, "tell me a joke", profile=cs.PROFILES["phone"])
        self.assertFalse(plan["stats"]["compact"])
        self.assertEqual(plan["stats"]["summary_source"], "none")
        self.assertEqual(plan["stats"]["kept_messages"], 2)
        self.assertEqual(
            plan["stats"]["output_chars"],
            len("hello") + len("hi, how can I help?") + 2 + len("tell me a joke"),
        )
        self.assertTrue(plan["stats"]["within_budget"])
        self.assertEqual([m["content"] for m in plan["messages"]], ["hello", "hi, how can I help?"])

    def test_long_phone_context_summarizes_old_turns_and_retrieves_the_relevant_fuse_line(self):
        history = self._long_history()
        query = "What fuse did we choose for the greenhouse water pump?"
        plan = cs.plan_context(history, query, profile=cs.PROFILES["phone"])
        stats = plan["stats"]
        self.assertTrue(stats["compact"])
        self.assertEqual(stats["profile"], "phone")
        self.assertEqual(stats["summary_source"], "deterministic")
        self.assertGreater(stats["summary_chars"], 0)
        self.assertGreater(stats["summarized_messages"], 0)
        self.assertGreaterEqual(stats["retrieved_messages"], 1)
        self.assertLessEqual(stats["output_chars"], stats["budget_chars"])
        self.assertTrue(stats["within_budget"])
        self.assertGreater(stats["original_chars"], stats["budget_chars"])
        self.assertLess(stats["kept_messages"], stats["input_messages"])
        joined = "\n".join(m["content"] for m in plan["messages"])
        self.assertIn("Earlier conversation summary", joined)
        self.assertIn("Relevant earlier lines from this chat", joined)
        self.assertIn("greenhouse water pump", joined)
        self.assertIn("10A", joined)
        self.assertIn("Labels help", plan["messages"][-1]["content"])
        self.assertIn("labelled", plan["messages"][-2]["content"])
        self.assertNotIn(query, " ".join(m["content"] for m in plan["messages"]))
        self.assertLess(stats["output_chars"], stats["original_chars"])

    def test_summarizer_callback_is_used_and_failure_falls_back_locally(self):
        history = self._long_history()
        query = "What fuse did we choose for the greenhouse water pump?"
        calls = []

        def summarizer(older, limit):
            calls.append((list(older), limit))
            return "Model summary: the pump uses a 10A fuse."

        plan = cs.plan_context(
            history, query, profile=cs.PROFILES["phone"], summarizer=summarizer
        )
        self.assertEqual(len(calls), 1)
        self.assertGreater(len(calls[0][0]), 0)
        self.assertEqual(plan["stats"]["summary_source"], "model")
        self.assertIn("Model summary: the pump uses a 10A fuse.", plan["summary"])

        def broken(older, limit):
            raise RuntimeError("summarizer offline")

        fallback = cs.plan_context(
            history, query, profile=cs.PROFILES["phone"], summarizer=broken
        )
        self.assertEqual(fallback["stats"]["summary_source"], "deterministic")
        self.assertTrue(
            any("summarizer failed: RuntimeError" in item for item in fallback["stats"]["errors"])
        )
        self.assertIn("Earlier conversation summary", fallback["summary"])

    def test_retrieves_only_relevant_saved_memory_notes(self):
        notes = [
            "The greenhouse water pump fuse is 10A.",
            "The kitchen rice is stored in blue jars.",
            "Battery charging stops at 90 percent for the gate sensor.",
        ]
        plan = cs.plan_context(
            [{"role": "user", "content": "hello"}],
            "Which fuse does the greenhouse pump need?",
            profile=cs.PROFILES["small"],
            memory_notes=notes,
        )
        self.assertEqual(plan["stats"]["retrieved_notes"], 1)
        self.assertEqual(plan["stats"]["memory_available"], 1)
        self.assertEqual(len(plan["memory"]), 1)
        self.assertIn("greenhouse water pump fuse is 10A", plan["memory"][0])
        self.assertNotIn("blue jars", "\n".join(m["content"] for m in plan["messages"]))
        self.assertTrue(plan["stats"]["within_budget"])

    def test_tiny_budget_stays_within_limit_with_long_history_and_notes(self):
        profile = cs.profile_for(android=True, context_chars=400)
        plan = cs.plan_context(
            self._long_history(),
            "Which fuse does the greenhouse water pump need?",
            profile=profile,
            memory_notes=["The greenhouse water pump fuse is 10A."],
        )
        self.assertEqual(plan["stats"]["budget_chars"], 400)
        self.assertLessEqual(plan["stats"]["output_chars"], 400)
        self.assertTrue(plan["stats"]["within_budget"])

    def test_studio_chat_runner_compacts_long_chat_and_recalls_local_memory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = MemoryStore(root / ".offgrid" / "memory.db")
            store.remember("The greenhouse water pump uses a 10A fuse.", kind="fact")
            store.close()
            config = Config(
                workspace=str(root),
                color=False,
                verbose=0,
                command_policy="deny",
                context_chars=900,
                max_agent_history=40,
                memory=True,
            )
            provider = RecordingProvider()
            runner = None
            try:
                with mock.patch("offgrid.studio.open_provider", return_value=provider):
                    runner = StudioChatRunner(config, Workspace(str(root)))
                    self.assertEqual(runner.context_profile.name, "custom")
                    self.assertEqual(runner.context_profile.max_chars, 900)
                    runner.run(
                        "My greenhouse water pump runs on a 12V solar battery. "
                        "The fuse is 10A and sits near the charge controller."
                    )
                    for i in range(10):
                        runner.run(
                            f"Filler {i}: "
                            + "beans rice jars dry storage pantry shelf label " * 7
                        )
                    result = runner.run("What fuse did we choose for the greenhouse water pump?")
                last_call = provider.calls[-1]
                joined = "\n".join(message.content for message in last_call["messages"])
                self.assertIn("Earlier conversation summary", joined)
                self.assertIn("Saved notes that may help", joined)
                self.assertIn("10A fuse", joined)
                self.assertEqual(last_call["messages"][-1].content, "What fuse did we choose for the greenhouse water pump?")
                self.assertTrue(last_call["messages"][0].content.startswith("You are OffGrid"))
                stats = result["context"]
                self.assertTrue(stats["compact"])
                self.assertEqual(stats["summary_source"], "deterministic")
                self.assertGreaterEqual(stats["retrieved_notes"], 1)
                self.assertLessEqual(stats["output_chars"], 900)
                context_chars = sum(
                    len(message.content) for message in last_call["messages"][1:]
                )
                self.assertLessEqual(context_chars, 900)
            finally:
                if runner is not None:
                    runner.close()
                    self.assertIsNone(runner._memory_store)


class BurstBackpressureTests(unittest.TestCase):
    def test_guard_reports_idle_busy_full_and_retry_after(self):
        clock = [100.0]
        guard = lg.ChatLoadGuard(
            max_queue=2,
            cooldown_seconds=0.0,
            heavy_seconds=60.0,
            clock=lambda: clock[0],
            default_service_seconds=4.0,
        )
        idle = guard.backpressure()
        self.assertEqual(idle["level"], "idle")
        self.assertTrue(idle["accepting"])
        self.assertEqual(idle["retry_after_seconds"], 0)
        self.assertIn("idle", idle["plain"].lower())

        guard.enqueue("a")
        guard.wait("a", timeout=0)
        busy = guard.backpressure()
        self.assertEqual(busy["level"], "busy")
        self.assertTrue(busy["accepting"])
        self.assertEqual(busy["queue_depth"], 0)
        self.assertEqual(busy["active"], 1)
        self.assertEqual(busy["retry_after_seconds"], 4)
        self.assertIn("1 chat running", busy["plain"])
        self.assertIn("4 seconds", busy["plain"])

        # A 12 second job makes the next estimate 12 seconds per job.
        clock[0] = 112.0
        guard.finish("a")
        guard.enqueue("b")
        guard.wait("b", timeout=0)
        guard.enqueue("c")
        guard.enqueue("d")
        full = guard.backpressure()
        self.assertEqual(full["level"], "full")
        self.assertFalse(full["accepting"])
        self.assertEqual(full["queue_depth"], 2)
        self.assertEqual(full["queue_limit"], 2)
        self.assertEqual(full["retry_after_seconds"], 36)  # (1 active + 2 waiting) * 12
        self.assertIn("queue is full", full["plain"])
        self.assertIn("36 seconds", full["plain"])
        with self.assertRaises(lg.QueueFullError) as caught:
            guard.enqueue("e")
        self.assertEqual(caught.exception.retry_after, 36)
        self.assertEqual(guard.status()["queued"], ["c", "d"])
        # Existing status() keys stay unchanged.
        self.assertEqual(
            set(guard.status()),
            {"active", "queued", "queue_limit", "cooldown_remaining", "active_seconds", "cancelled"},
        )

        # One waiting request leaves; the estimate is now (1 active + 1 waiting) * 12.
        guard.cancel("c")
        after_cancel = guard.backpressure()
        self.assertEqual(after_cancel["level"], "busy")
        self.assertTrue(after_cancel["accepting"])
        self.assertEqual(after_cancel["queue_depth"], 1)
        self.assertEqual(after_cancel["retry_after_seconds"], 24)
        guard.finish("b")
        guard.cancel("d")
        self.assertEqual(guard.backpressure()["level"], "idle")

    def test_cooling_level_after_a_heavy_job_has_its_own_retry_after(self):
        clock = [100.0]
        guard = lg.ChatLoadGuard(
            max_queue=2,
            cooldown_seconds=5.0,
            heavy_seconds=20.0,
            clock=lambda: clock[0],
            default_service_seconds=3.0,
        )
        guard.enqueue("heavy")
        guard.wait("heavy", timeout=0)
        clock[0] = 125.0
        guard.finish("heavy")
        cooling = guard.backpressure()
        self.assertEqual(cooling["level"], "cooling")
        # A cooling guard still lets a request wait in the queue; it is not
        # refused unless the queue is full.  The estimate says how long.
        self.assertTrue(cooling["accepting"])
        self.assertEqual(cooling["cooldown_remaining"], 5)
        self.assertEqual(cooling["retry_after_seconds"], 5)
        self.assertIn("cooling", cooling["plain"].lower())
        waiting = guard.enqueue("next")
        self.assertEqual(waiting["position"], 1)
        self.assertEqual(guard.backpressure()["level"], "cooling")
        guard.cancel(waiting)
        clock[0] = 131.0
        self.assertEqual(guard.backpressure()["level"], "idle")

    def test_studio_429_carries_dynamic_retry_after_and_full_backpressure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runner = SimpleNamespace(workspace=SimpleNamespace(root=str(root)))
            with mock.patch.dict(
                os.environ,
                {
                    "OFFGRID_CHAT_QUEUE_LIMIT": "1",
                    "OFFGRID_CHAT_COOLDOWN_SECONDS": "0",
                    "OFFGRID_CHAT_HEAVY_SECONDS": "0",
                },
                clear=False,
            ):
                server = StudioServer(
                    "127.0.0.1",
                    0,
                    runner,
                    throttle=th.ThermalBatteryThrottle(enabled=False),
                )
            # One active request and one waiting slot, so the third is refused.
            server.load_guard.enqueue("active")
            server.load_guard.wait("active", timeout=0)
            server.load_guard.enqueue("waiting")
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                status, headers, body = request(
                    server.port,
                    "/v1/chat/completions",
                    "POST",
                    {"messages": [{"role": "user", "content": "hello"}]},
                )
                self.assertEqual(status, 429, body)
                payload = json.loads(body)
                self.assertIn("queue is full", payload["error"]["message"])
                self.assertEqual(payload["backpressure"]["level"], "full")
                self.assertEqual(payload["backpressure"]["queue_limit"], 1)
                self.assertGreaterEqual(int(headers.get("retry-after", "0")), 1)
                self.assertEqual(int(headers["retry-after"]), payload["backpressure"]["retry_after_seconds"])
                status, _, guard_body = request(server.port, "/v1/offgrid/guard")
                self.assertEqual(status, 200)
                guard = json.loads(guard_body)
                self.assertEqual(guard["backpressure"]["level"], "full")
                self.assertEqual(guard["backpressure"]["queue_depth"], 1)
            finally:
                server.stop()
                thread.join(timeout=3)
                server.load_guard.cancel("waiting")
                server.load_guard.finish("active")


class ThermalBatteryThrottleTests(unittest.TestCase):
    def test_levels_and_plain_language(self):
        normal = th.evaluate(80.0, 30.0, base_max_tokens=512)
        self.assertEqual(normal["level"], "ok")
        self.assertFalse(normal["throttled"])
        self.assertEqual(normal["max_tokens"], 512)
        self.assertIn("normal range", normal["plain"][0])

        low = th.evaluate(25.0, 30.0, base_max_tokens=512)
        self.assertEqual(low["level"], "reduce")
        self.assertTrue(low["throttled"])
        self.assertEqual(low["max_tokens"], 96)
        text = " ".join(low["plain"])
        self.assertIn("capped at 96 tokens", text)
        self.assertIn("Alerts and voice stay on", text)
        self.assertIn("Battery is 25%", text)

        shorter = th.evaluate(25.0, 30.0, base_max_tokens=50)
        self.assertEqual(shorter["max_tokens"], 50)

        warm = th.evaluate(80.0, 36.0)
        self.assertEqual(warm["level"], "reduce")
        self.assertEqual(warm["max_tokens"], 96)
        self.assertIn("warm", " ".join(warm["plain"]).lower())
        self.assertIn("35 C", " ".join(warm["plain"]))

        empty = th.evaluate(15.0, 30.0)
        self.assertTrue(empty["pause"])
        self.assertEqual(empty["level"], "pause")
        self.assertEqual(empty["action"], "pause")
        self.assertEqual(empty["max_tokens"], 0)
        self.assertEqual(empty["retry_after_seconds"], 60)
        text = " ".join(empty["plain"])
        self.assertIn("paused", text)
        self.assertIn("save power", text)
        self.assertIn("Alerts and voice stay on", text)
        self.assertIn("30%", text)

        hot = th.evaluate(80.0, 40.0)
        self.assertEqual(hot["level"], "pause")
        text = " ".join(hot["plain"])
        self.assertIn("reduce heat", text)
        self.assertIn("40 C", text)
        self.assertIn("Alerts and voice stay on", text)

        charging = th.evaluate(15.0, 30.0, charging=True)
        self.assertEqual(charging["level"], "ok")
        self.assertEqual(charging["max_tokens"], None)
        self.assertIn("charging", " ".join(charging["plain"]))

        # Missing readings never cause a pause and are stated plainly.
        missing = th.evaluate(None, None)
        self.assertEqual(missing["level"], "ok")
        self.assertIn("not reported", " ".join(missing["plain"]))
        no_battery = th.evaluate(None, 30.0)
        self.assertIn("Battery was not reported", " ".join(no_battery["plain"]))
        no_heat = th.evaluate(80.0, None)
        self.assertIn("Temperature was not reported", " ".join(no_heat["plain"]))

    def test_hysteresis_holds_pause_then_resumes(self):
        held_battery = th.evaluate(
            25.0, 30.0, previously_paused=True, pause_causes=["battery"]
        )
        self.assertEqual(held_battery["level"], "pause")
        self.assertEqual(held_battery["action"], "hold_pause")
        resumed = th.evaluate(
            30.0, 30.0, previously_paused=True, pause_causes=["battery"]
        )
        self.assertEqual(resumed["level"], "ok")
        self.assertEqual(resumed["action"], "resume")
        self.assertIn("Full replies are on again", " ".join(resumed["plain"]))

        held_hot = th.evaluate(
            80.0, 37.0, previously_paused=True, pause_causes=["temperature"]
        )
        self.assertEqual(held_hot["level"], "pause")
        cooled = th.evaluate(
            80.0, 35.0, previously_paused=True, pause_causes=["temperature"]
        )
        self.assertEqual(cooled["level"], "ok")
        self.assertEqual(cooled["action"], "resume")

    def test_invalid_throttle_inputs_are_rejected(self):
        for kwargs in (
            {"battery_percent": 101.0},
            {"battery_percent": -1.0},
            {"battery_percent": True},
            {"battery_percent": "full"},
            {"temperature_c": 150.0},
            {"temperature_c": float("nan")},
            {"temperature_c": "warm"},
            {"charging": "yes"},
            {"previously_paused": 1},
            {"reduced_max_tokens": 0},
            {"reduced_max_tokens": 2.5},
            {"base_max_tokens": 0},
            {"base_max_tokens": False},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(th.ThrottleError):
                    th.evaluate(**kwargs)

    def test_stateful_throttle_keeps_hysteresis_and_survives_bad_samplers(self):
        readings = {"battery": 15.0, "temperature": 30.0, "charging": False}
        throttle = th.ThermalBatteryThrottle(
            enabled=True,
            battery_sampler=lambda: readings["battery"],
            thermal_sampler=lambda: readings["temperature"],
            charging_sampler=lambda: readings["charging"],
            clock=lambda: 1234.5,
        )
        first = throttle.check()
        self.assertEqual(first["level"], "pause")
        self.assertEqual(first["checked_at"], 1234.5)
        readings.update(battery=25.0)
        # Hysteresis keeps the pause until battery reaches 30%.
        self.assertEqual(throttle.check()["level"], "pause")
        readings.update(battery=30.0)
        resumed = throttle.check()
        self.assertEqual(resumed["level"], "ok")
        self.assertEqual(resumed["action"], "resume")
        readings.update(battery=60.0, temperature=36.0)
        self.assertEqual(throttle.check()["level"], "reduce")

        # A raising sampler is treated as a missing reading, never a crash.
        def broken():
            raise OSError("sensor gone")

        missing = th.ThermalBatteryThrottle(
            enabled=True,
            battery_sampler=broken,
            thermal_sampler=broken,
            charging_sampler=broken,
        )
        decision = missing.check()
        self.assertEqual(decision["level"], "ok")
        self.assertFalse(decision["measured"]["battery_percent"])
        self.assertFalse(decision["measured"]["temperature_c"])
        self.assertTrue(decision["sampler_errors"])

    def test_disabled_and_forced_on_modes(self):
        off = th.ThermalBatteryThrottle(enabled=False).check()
        self.assertEqual(off["level"], "ok")
        self.assertFalse(off["enabled"])
        self.assertIn("off", " ".join(off["plain"]).lower())
        with mock.patch.dict(os.environ, {"OFFGRID_THROTTLE": "1"}, clear=False):
            self.assertTrue(th.auto_enabled())
        with mock.patch.dict(os.environ, {"OFFGRID_THROTTLE": "0"}, clear=False):
            self.assertFalse(th.auto_enabled())

    def test_studio_pause_reduce_and_guard_plain_language(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            readings = {"battery": 15.0, "temperature": 30.0, "charging": False}
            throttle = th.ThermalBatteryThrottle(
                enabled=True,
                battery_sampler=lambda: readings["battery"],
                thermal_sampler=lambda: readings["temperature"],
                charging_sampler=lambda: readings["charging"],
            )
            config = Config(
                workspace=str(root),
                color=False,
                verbose=0,
                command_policy="deny",
                max_tokens=2048,
            )
            provider = RecordingProvider()
            with mock.patch.dict(os.environ, {"ANDROID_ROOT": "/system"}, clear=False):
                runner = StudioChatRunner(config, Workspace(str(root)))
            with mock.patch("offgrid.studio.open_provider", return_value=provider):
                with running_server(runner, throttle=throttle) as server:
                    status, headers, body = request(
                        server.port,
                        "/v1/chat/completions",
                        "POST",
                        {"messages": [{"role": "user", "content": "hello"}]},
                    )
                    self.assertEqual(status, 503, body)
                    payload = json.loads(body)
                    self.assertEqual(payload["error"]["type"], "offgrid_throttled")
                    self.assertIn("paused", payload["error"]["message"])
                    self.assertIn("Alerts and voice stay on", payload["error"]["message"])
                    self.assertEqual(headers.get("x-offgrid-throttle"), "pause")
                    self.assertEqual(headers.get("retry-after"), "60")
                    self.assertEqual(payload["throttle"]["level"], "pause")
                    self.assertEqual(provider.calls, [])

                    status, _, guard_body = request(server.port, "/v1/offgrid/guard")
                    self.assertEqual(status, 200)
                    guard = json.loads(guard_body)
                    self.assertEqual(guard["throttle"]["level"], "pause")
                    self.assertTrue(any("paused" in line for line in guard["throttle"]["plain"]))
                    self.assertIn("backpressure", guard)
                    self.assertEqual(guard["context"]["name"], "phone")

                    # Hysteresis keeps the pause until battery reaches 30%.
                    readings.update(battery=25.0)
                    status, _, body = request(
                        server.port,
                        "/v1/chat/completions",
                        "POST",
                        {"messages": [{"role": "user", "content": "still paused"}]},
                    )
                    self.assertEqual(status, 503, body)
                    self.assertEqual(provider.calls, [])

                    readings.update(battery=30.0)
                    status, headers, body = request(
                        server.port,
                        "/v1/chat/completions",
                        "POST",
                        {"messages": [{"role": "user", "content": "hello again"}]},
                    )
                    self.assertEqual(status, 200, body)
                    self.assertEqual(headers.get("x-offgrid-throttle"), "ok")
                    self.assertEqual(provider.calls[-1]["max_tokens"], 2048)
                    self.assertEqual(json.loads(body)["context"]["profile"], "phone")

                    readings.update(battery=25.0)
                    status, headers, body = request(
                        server.port,
                        "/v1/chat/completions",
                        "POST",
                        {"messages": [{"role": "user", "content": "and again"}]},
                    )
                    self.assertEqual(status, 200, body)
                    self.assertEqual(headers.get("x-offgrid-throttle"), "reduce")
                    self.assertEqual(provider.calls[-1]["max_tokens"], 96)

                    readings.update(battery=80.0, temperature=36.0)
                    status, headers, body = request(
                        server.port,
                        "/v1/chat/completions",
                        "POST",
                        {
                            "stream": True,
                            "messages": [{"role": "user", "content": "stream this"}],
                        },
                    )
                    self.assertEqual(status, 200, body)
                    self.assertEqual(headers.get("x-offgrid-throttle"), "reduce")
                    self.assertEqual(provider.calls[-1]["max_tokens"], 96)

    def test_queued_chat_rechecks_throttle_when_it_owns_the_slot(self):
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
                workspace=str(root),
                color=False,
                verbose=0,
                command_policy="deny",
                max_tokens=2048,
            )
            provider = RecordingProvider()
            runner = StudioChatRunner(config, Workspace(str(root)))
            results = []
            results_lock = threading.Lock()

            def send(text):
                outcome = request(
                    server.port,
                    "/v1/chat/completions",
                    "POST",
                    {"messages": [{"role": "user", "content": text}]},
                )
                with results_lock:
                    results.append((text, outcome))

            def wait_for(predicate, message):
                deadline = time.time() + 5.0
                while time.time() < deadline:
                    if predicate():
                        return
                    time.sleep(0.01)
                self.fail(message)

            with mock.patch("offgrid.studio.open_provider", return_value=provider):
                with mock.patch.dict(
                    os.environ,
                    {
                        "OFFGRID_CHAT_COOLDOWN_SECONDS": "0",
                        "OFFGRID_CHAT_HEAVY_SECONDS": "0",
                    },
                    clear=False,
                ):
                    with running_server(runner, throttle=throttle) as server:
                        # Scenario 1: two requests are admitted at 80% battery;
                        # battery drops to 10% while the second waits.  The
                        # queued request must be refused, not run.
                        provider.release.clear()
                        provider.started.clear()
                        first = threading.Thread(target=send, args=("first",), daemon=True)
                        first.start()
                        self.assertTrue(provider.started.wait(5.0))
                        second = threading.Thread(target=send, args=("second",), daemon=True)
                        second.start()
                        wait_for(
                            lambda: len(server.load_guard.status()["queued"]) == 1,
                            "second request never reached the waiting queue",
                        )
                        readings["battery"] = 10.0
                        provider.release.set()
                        first.join(6.0)
                        second.join(6.0)
                        self.assertFalse(first.is_alive())
                        self.assertFalse(second.is_alive())
                        self.assertEqual(len(provider.calls), 1)
                        by_text = {text: result for text, result in results}
                        self.assertEqual(by_text["first"][0], 200)
                        status, headers, body = by_text["second"]
                        self.assertEqual(status, 503, body)
                        payload = json.loads(body)
                        self.assertEqual(payload["error"]["type"], "offgrid_throttled")
                        self.assertIn("paused", payload["error"]["message"])
                        self.assertIn(
                            "Alerts and voice stay on", payload["error"]["message"]
                        )
                        self.assertEqual(headers.get("x-offgrid-throttle"), "pause")
                        self.assertEqual(headers.get("retry-after"), "60")
                        self.assertEqual(
                            server.load_guard.backpressure()["level"], "idle"
                        )

                        # Scenario 2: a request admitted at 80% battery runs at
                        # 25%; it gets the reduced cap, not the original budget.
                        results.clear()
                        readings.update(battery=80.0, temperature=30.0)
                        provider.started.clear()
                        provider.release.clear()
                        third = threading.Thread(target=send, args=("third",), daemon=True)
                        third.start()
                        self.assertTrue(provider.started.wait(5.0))
                        fourth = threading.Thread(target=send, args=("fourth",), daemon=True)
                        fourth.start()
                        wait_for(
                            lambda: len(server.load_guard.status()["queued"]) == 1,
                            "fourth request never reached the waiting queue",
                        )
                        readings["battery"] = 25.0
                        provider.release.set()
                        third.join(6.0)
                        fourth.join(6.0)
                        self.assertFalse(third.is_alive())
                        self.assertFalse(fourth.is_alive())
                        by_text = {text: result for text, result in results}
                        self.assertEqual(by_text["third"][0], 200)
                        status, headers, body = by_text["fourth"]
                        self.assertEqual(status, 200, body)
                        self.assertEqual(headers.get("x-offgrid-throttle"), "reduce")
                        self.assertEqual(len(provider.calls), 3)
                        self.assertEqual(provider.calls[-1]["max_tokens"], 96)


class UpgradeSelfTestRollbackTests(unittest.TestCase):
    def _phone(self):
        return cap(ram=5.62, disk=32.0, android=True)

    def _small_phone(self):
        return cap(ram=4.0, disk=32.0, android=True)

    def _activate_old(self, root, key="0.5b"):
        state = up.load_state(root)
        state["active"] = key
        up.save_state(root, state)

    def test_staged_1_5b_self_test_passes_then_promotes_and_rolls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._activate_old(root, "0.5b")
            offered = up.offer(root, self._small_phone())
            self.assertTrue(offered["available"])
            self.assertEqual(offered["model_key"], "1.5b")
            staged = up.stage(root, "1.5b", self._small_phone())
            self.assertEqual(staged["active"], "0.5b")
            text = " ".join(staged["plain"])
            self.assertIn("by hand", text)
            self.assertNotIn("Download  into", text)

            calls = []

            def probe(key, active):
                calls.append((key, active))
                return {
                    "loaded": True,
                    "tokens_per_sec": 2.8,
                    "load_seconds": 8.0,
                    "ram_peak_gb": 1.8,
                    "ram_total_gb": 4.0,
                    "temperature_c": 34.0,
                    "tasks_passed": 2,
                    "tasks_total": 2,
                }

            result = up.run_self_test(root, probe, phone=True)
            self.assertTrue(result["passed"], result)
            self.assertEqual(calls, [("1.5b", "0.5b")])
            self.assertEqual(result["active"], "0.5b")
            self.assertFalse(result["fallback"]["used"])
            self.assertIn("passed every self-test check", " ".join(result["plain"]))
            self.assertIn("still the default", " ".join(result["plain"]))

            # Promotion is still an explicit separate step.
            with self.assertRaises(up.UpgradeError):
                up.rollback(root)
            promoted = up.promote(root)
            self.assertEqual(promoted["active"], "1.5b")
            self.assertEqual(promoted["rollback_target"], "0.5b")
            rolled = up.rollback(root)
            self.assertEqual(rolled["active"], "0.5b")
            self.assertEqual(rolled["rolled_back_from"], "1.5b")
            state = up.load_state(root)
            self.assertEqual(state["active"], "0.5b")
            self.assertIn("1.5b", state["installed"])

    def test_1_5b_staged_self_test_uses_the_same_rung_guardrails_as_the_picker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._activate_old(root, "0.5b")
            up.stage(root, "1.5b", self._small_phone())
            measurements = {
                "loaded": True,
                "tokens_per_sec": 0.75,
                "load_seconds": 8.0,
                "ram_peak_gb": 1.8,
                "ram_total_gb": 4.0,
                "temperature_c": 41.0,
                "tasks_passed": 2,
                "tasks_total": 2,
            }
            picked = mp.pick(
                4.0,
                disk_free_gb=32.0,
                android=True,
                tokens_per_sec=0.75,
                temperature_c=41.0,
            )
            self.assertEqual(picked["model_key"], "1.5b")
            result = up.run_self_test(root, measurements, phone=True)
            self.assertTrue(result["passed"], result)
            self.assertEqual(result["limits"]["min_tokens_per_sec"], 0.7)
            self.assertEqual(result["limits"]["max_temp_c"], 42.0)

            # The tested 2B keeps its stricter 1.0 tokens/sec / 40 C limits.
            two_b = up.evaluate_self_test(
                dict(measurements, ram_total_gb=5.62), model_key="2b"
            )
            self.assertFalse(two_b["passed"])
            self.assertIn("speed", two_b["failed"])
            self.assertIn("temperature", two_b["failed"])

    def test_probe_crash_keeps_old_default_blocks_candidate_and_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._activate_old(root, "0.5b")
            up.stage(root, "2b", self._phone())

            def crashing_probe(key, active):
                raise RuntimeError("llama-server did not start")

            result = up.run_self_test(root, crashing_probe, phone=True)
            self.assertFalse(result["passed"])
            self.assertIn("load", result["failed"])
            self.assertIn("RuntimeError", result["probe_error"])
            self.assertEqual(result["active"], "0.5b")
            self.assertTrue(result["reverted"])
            self.assertTrue(result["fallback"]["used"])
            self.assertTrue(result["fallback"]["blocked"])
            self.assertIn("old model (0.5b) stays active", result["fallback"]["plain"])
            text = " ".join(result["plain"])
            self.assertIn("failed the self-test", text)
            self.assertIn("stays the default", text)
            self.assertIn("offgrid upgrade retry 2b", text)

            state = up.load_state(root)
            self.assertEqual(state["active"], "0.5b")
            self.assertIn("2b", state["blocked"])
            with self.assertRaises(up.UpgradeError):
                up.promote(root)
            offered = up.offer(root, self._phone())
            self.assertTrue(offered["available"])
            self.assertEqual(offered["model_key"], "1.5b")

            up.retry(root, "2b")
            self.assertEqual(up.offer(root, self._phone())["model_key"], "2b")

    def test_probe_returning_non_mapping_fails_safely_and_keeps_old_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._activate_old(root, "0.5b")
            up.stage(root, "2b", self._phone())
            result = up.run_self_test(root, lambda key, active: "not a mapping", phone=True)
            self.assertFalse(result["passed"])
            self.assertEqual(result["active"], "0.5b")
            self.assertTrue(result["fallback"]["used"])
            self.assertIn("did not return a measurements mapping", result["probe_error"])
            self.assertIn("2b", up.load_state(root)["blocked"])

    def test_slow_or_hot_probe_blocks_2b_and_offer_uses_1_5b_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._activate_old(root, "2b")
            up.stage(root, "3b", cap(ram=8.0, disk=64.0, android=False, tier="capable"))
            probe = {
                "loaded": True,
                "tokens_per_sec": 4.0,
                "load_seconds": 9.0,
                "ram_peak_gb": 3.2,
                "ram_total_gb": 8.0,
                "temperature_c": 41.0,
                "tasks_passed": 2,
                "tasks_total": 2,
            }
            hot = up.run_self_test(root, probe)
            self.assertFalse(hot["passed"])
            self.assertIn("temperature", " ".join(hot["failed"]))
            self.assertEqual(hot["active"], "2b")
            self.assertIn("3b", up.load_state(root)["blocked"])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._activate_old(root, "0.5b")
            up.stage(root, "2b", self._phone())
            slow = {
                "loaded": True,
                "tokens_per_sec": 0.6,
                "load_seconds": 9.0,
                "ram_peak_gb": 2.4,
                "ram_total_gb": 5.62,
                "temperature_c": 33.0,
                "tasks_passed": 2,
                "tasks_total": 2,
            }
            result = up.run_self_test(root, slow, phone=True)
            self.assertFalse(result["passed"])
            self.assertTrue(result["fallback"]["used"])
            self.assertEqual(up.load_state(root)["active"], "0.5b")
            offered = up.offer(root, self._phone())
            self.assertEqual(offered["model_key"], "1.5b")


if __name__ == "__main__":
    unittest.main()
