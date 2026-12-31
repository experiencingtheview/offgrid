"""Tests for Unboxing guided discovery and QR pairing (round 15)."""

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from offgrid import phone_hub, unboxing


class UnboxingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.now = datetime.now(timezone.utc).replace(microsecond=0)

    def tearDown(self):
        self.temp.cleanup()

    def ready_hub(self):
        phone_hub.configure(self.root, "Pixel 9a", docked=True, own_wifi_ssid="OffGrid-Camp", wifi_secured=True, charge_limit_pct=80)
        phone_hub.npu_schedule(self.root, 20, 60)
        phone_hub.battery_watch(self.root, 80, 92, 32, now=self.now)
        phone_hub.record_model_test(
            self.root,
            "Pixel 9a",
            tests=list(phone_hub.REQUIRED_HUB_TESTS),
            passed=True,
            notes="Real tests checked",
            tested_on=self.now.date().isoformat(),
            now=self.now,
        )

    def test_plan_is_ten_minutes_and_zigbee_is_gated(self):
        plan = unboxing.plan()
        self.assertEqual(plan["duration_seconds"], 600)
        self.assertEqual(plan["duration_minutes"], 10)
        self.assertEqual(len(plan["steps"]), 10)
        self.assertEqual(sum(step["seconds"] for step in plan["steps"]), 600)
        self.assertEqual(plan["steps"][0]["id"], "box_check")
        self.assertEqual(plan["steps"][-1]["id"], "zigbee_gated_next")
        self.assertTrue(plan["zigbee_gated"])

    def test_order_elapsed_and_step_gates(self):
        started = unboxing.start(self.root, owner_name="Zach", now=self.now)
        self.assertEqual(started["session"]["id"], "unbox-1")
        with self.assertRaises(ValueError):
            unboxing.start(self.root, now=self.now)
        mid = unboxing.status(self.root, now=self.now + timedelta(seconds=90))
        self.assertEqual(mid["elapsed_seconds"], 90)
        self.assertEqual(mid["remaining_seconds"], 510)
        self.assertEqual(mid["current_step"]["id"], "box_check")
        with self.assertRaises(ValueError):
            unboxing.complete_step(self.root, "local_wifi", now=self.now)
        unboxing.complete_step(self.root, "box_check", note="All parts present", now=self.now)
        unboxing.complete_step(self.root, "power_on", now=self.now)
        with self.assertRaises(ValueError):
            unboxing.complete_step(self.root, "local_wifi", now=self.now)  # hub not configured
        with self.assertRaises(ValueError):
            unboxing.complete_step(self.root, "qr_pair", now=self.now)
        self.ready_hub()
        done = unboxing.complete_step(self.root, "local_wifi", now=self.now + timedelta(seconds=180))
        self.assertIn("local_wifi", done["message"])
        with self.assertRaises(ValueError):
            unboxing.complete_step(self.root, "local_wifi", now=self.now)
        with self.assertRaises(ValueError):
            unboxing.complete_step(self.root, "qr_pair", now=self.now)  # no QR yet
        with self.assertRaises(ValueError):
            unboxing.complete_step(self.root, "voice_intro", now=self.now)  # no intro yet
        with self.assertRaises(ValueError):
            unboxing.complete_step(self.root, "hub_model_test", now=self.now + timedelta(seconds=200))  # earlier steps missing
        qr_file = self.root / "pair.svg"
        qr = unboxing.qr(self.root, base_url="http://192.168.1.50:8099/", output=qr_file)
        self.assertTrue(qr["svg"].startswith("<svg"))
        self.assertTrue(qr_file.exists())
        self.assertEqual(qr_file.read_text(encoding="utf-8"), qr["svg"])
        self.assertIn("Phone pairing QR code", qr_file.read_text(encoding="utf-8"))
        unboxing.complete_step(self.root, "qr_pair", now=self.now + timedelta(seconds=240))
        intro = unboxing.voice_intro(self.root, speak=True, speaker=lambda text: (True, "played"), now=self.now)
        self.assertTrue(intro["spoken"])
        self.assertIn("ten-minute", intro["script"])
        self.assertIn("Zigbee", intro["script"])
        unboxing.complete_step(self.root, "voice_intro", now=self.now + timedelta(seconds=300))
        unboxing.complete_step(self.root, "npu_heat", now=self.now + timedelta(seconds=330))
        unboxing.complete_step(self.root, "battery_ups", now=self.now + timedelta(seconds=360))

        # Remove hub test record by starting a fresh workspace check: not needed, but verify failed test still warns.
        phone_hub.record_model_test(
            self.root, "Pixel 9a", tests=["local_wifi"], passed=True, tested_on=self.now.date().isoformat(), now=self.now
        )  # latest is incomplete: step still completes with a warning, hub mode remains blocked.
        gated = unboxing.complete_step(self.root, "hub_model_test", now=self.now + timedelta(seconds=420))
        self.assertFalse(gated["hub_mode"]["ready"])
        self.assertTrue(any("still blocked" in warning for warning in gated["warnings"]))
        unboxing.complete_step(self.root, "meshtastic_long_range", now=self.now + timedelta(seconds=450))
        final = unboxing.complete_step(self.root, "zigbee_gated_next", now=self.now + timedelta(seconds=480))
        self.assertTrue(final["completed"])
        self.assertEqual(final["next_step"], None)
        self.assertTrue(final["zigbee"]["gated"])
        self.assertTrue(any("Zigbee" in warning for warning in final["warnings"]))
        end = unboxing.status(self.root, now=self.now + timedelta(seconds=700))
        self.assertTrue(end["completed"])
        self.assertEqual(end["done_steps"], 10)
        self.assertEqual(end["over_seconds"], 100)
        self.assertEqual(end["remaining_seconds"], 0)
        formatted = "\n".join(unboxing.format_status(end))
        self.assertIn("100 s", formatted)
        # A completed guide allows a new one.
        again = unboxing.start(self.root, now=self.now + timedelta(seconds=800))
        self.assertEqual(again["session"]["id"], "unbox-2")

    def test_qr_refuses_public_links_and_overwrites(self):
        unboxing.start(self.root, now=self.now)
        with self.assertRaises(ValueError) as ctx:
            unboxing.qr(self.root, pair_url="https://example.com/pair?code=abc")
        self.assertIn("local address", str(ctx.exception).lower())
        with self.assertRaises(ValueError):
            unboxing.qr(self.root, pair_url="http://8.8.8.8:8099/")
        with self.assertRaises(ValueError):
            unboxing.qr(self.root, pair_url="ftp://192.168.1.5/pair")
        existing = self.root / "already.svg"
        existing.write_text("keep me", encoding="utf-8")
        with self.assertRaises(ValueError):
            unboxing.qr(self.root, base_url="http://192.168.1.50:8099/", output=existing)
        self.assertEqual(existing.read_text(encoding="utf-8"), "keep me")
        local = unboxing.qr(self.root, base_url="http://192.168.1.50:8099/", output=self.root / "pair2.svg")
        self.assertTrue(local["local_only"])
        self.assertNotIn("pair_url", (self.root / ".offgrid" / "round15" / "unboxing.json").read_text(encoding="utf-8"))

    def test_voice_intro_reports_no_engine_honestly(self):
        result = unboxing.voice_intro(self.root, speak=True, speaker=lambda text: (False, "No local engine"), now=self.now)
        self.assertFalse(result["spoken"])
        self.assertEqual(result["speak_message"], "No local engine")
        self.assertIn("plain text", result["message"].lower())
        self.assertIn("Welcome to OffGrid", result["script"])

    def test_voice_intro_failed_speaker_does_not_crash(self):
        def broken(text):
            raise RuntimeError("audio device missing")
        result = unboxing.voice_intro(self.root, speak=True, speaker=broken, now=self.now)
        self.assertFalse(result["spoken"])
        self.assertIn("could not run", result["speak_message"])


if __name__ == "__main__":
    unittest.main()
