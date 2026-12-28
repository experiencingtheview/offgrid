"""Tests for tier stacking (phone stays ears and mouth; hard work goes up the LAN)."""

import unittest
from types import SimpleNamespace

from offgrid import tiers
from offgrid.hardware import Capability


def cap(ram=5.62, android=True, machine="aarch64", vram=0.0, disk=24.0):
    return Capability(
        os_name="linux",
        machine=machine,
        cpu_count=8,
        ram_gb=ram,
        disk_free_gb=disk,
        vram_gb=vram,
        android=android,
        tier="minimal" if android else "capable",
    )


def peer(name="laptop", ram=16.0, vram=0.0, tier="capable", last_error="", models=("qwen-7b",)):
    return SimpleNamespace(
        as_dict=lambda: {
            "name": name,
            "url": "http://192.168.1.50:8776",
            "ram_gb": ram,
            "vram_gb": vram,
            "tier": tier,
            "models": list(models),
            "last_error": last_error,
        }
    )


class TierStackTests(unittest.TestCase):
    def test_phone_plus_laptop_adds_a_layer_and_keeps_the_phone(self):
        stack = tiers.build_stack(cap(), [peer()])
        self.assertTrue(stack["stacked"])
        self.assertEqual(stack["local_tier"], "phone")
        self.assertEqual(stack["layers"][0]["device"], "phone")
        self.assertIn("ears and mouth", stack["layers"][0]["role"])
        self.assertEqual(stack["layers"][1]["label"], "laptop")
        self.assertEqual(stack["layers"][1]["tier"], "workhorse")
        self.assertFalse(stack["cloud"])
        self.assertFalse(stack["account"])
        self.assertFalse(stack["telemetry"])
        text = " ".join(stack["plain"])
        self.assertIn("never replaces", text)
        self.assertIn("local network", text)

    def test_phone_alone_says_how_to_add_a_layer(self):
        stack = tiers.build_stack(cap(), [])
        self.assertFalse(stack["stacked"])
        self.assertEqual(len(stack["layers"]), 1)
        self.assertIn("offgrid fleet add", " ".join(stack["plain"]))

    def test_peer_ram_and_tier_map_to_layers(self):
        stack = tiers.build_stack(
            cap(),
            [
                peer("pi", ram=8.0, tier="modest"),
                peer("bigbox", ram=32.0, tier="workstation"),
            ],
        )
        by_name = {layer["label"]: layer for layer in stack["layers"][1:]}
        self.assertEqual(by_name["pi"]["tier"], "small_computer")
        self.assertEqual(by_name["bigbox"]["tier"], "high_kit")
        # Layers stay sorted small to large.
        self.assertEqual([layer["label"] for layer in stack["layers"][1:]], ["pi", "bigbox"])

    def test_simple_alert_stays_on_the_phone(self):
        stack = tiers.build_stack(cap(), [peer()])
        decision = tiers.route("status alert: gate is open", stack)
        self.assertEqual(decision["route"], "local")
        self.assertEqual(decision["tier"], "phone")
        self.assertFalse(decision["cloud"])

    def test_hard_question_hands_up_to_the_lan(self):
        stack = tiers.build_stack(cap(), [peer()])
        decision = tiers.route("plan a multi-file refactor of the login flow", stack)
        self.assertEqual(decision["route"], "lan")
        self.assertEqual(decision["target"], "laptop")
        self.assertEqual(decision["tier"], "workhorse")
        self.assertIn("local network", decision["reason"])
        self.assertFalse(decision["cloud"])

    def test_long_question_hands_up(self):
        stack = tiers.build_stack(cap(), [peer()])
        decision = tiers.route("word " * 30, stack)
        self.assertEqual(decision["route"], "lan")

    def test_offline_peer_is_not_used(self):
        stack = tiers.build_stack(cap(), [peer(last_error="timeout")])
        decision = tiers.route("plan a refactor", stack)
        self.assertEqual(decision["route"], "local")
        self.assertIn("no higher layer is online", decision["reason"])

    def test_hard_question_with_no_peer_stays_here_and_never_goes_to_cloud(self):
        stack = tiers.build_stack(cap(), [])
        decision = tiers.route("plan a refactor", stack)
        self.assertEqual(decision["route"], "local")
        self.assertFalse(decision["cloud"])

    def test_route_goes_to_the_next_layer_above_the_phone(self):
        big = peer("bigbox", ram=32.0, tier="workstation")
        small = peer("pi", ram=8.0, tier="modest")
        stack = tiers.build_stack(cap(), [big, small])
        decision = tiers.route("review this design", stack)
        self.assertEqual(decision["target"], "pi")
        self.assertEqual(decision["tier"], "small_computer")

    def test_route_lines_are_plain(self):
        stack = tiers.build_stack(cap(), [peer()])
        lines = tiers.route_lines(tiers.route("plan a design", stack))
        self.assertIn("local network", lines[0])
        self.assertIn("No cloud", lines[-1])


if __name__ == "__main__":
    unittest.main()
