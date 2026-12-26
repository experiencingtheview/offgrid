"""Tests for Pocket Apprentice and Salvage Scanner (round 15)."""

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from offgrid import phone_hub, pocket_apprentice, salvage_scanner, scavenger_route

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


class ApprenticeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        self.photo = self.root / "repair.png"
        self.photo.write_bytes(PNG_BYTES)

    def tearDown(self):
        self.temp.cleanup()

    def test_real_camera_blocked_until_hub_tested(self):
        with self.assertRaises(phone_hub.PhoneHubError):
            pocket_apprentice.start(self.root, "damaged_cord")
        sim = pocket_apprentice.start(self.root, "damaged_cord", machine="Drill", simulation=True, now=self.now)
        self.assertEqual(sim["decision"], "DO_NOT_USE")
        self.assertTrue(sim["session"]["simulated"])
        self.assertIn("STOP AND GET HELP", sim["stop_line"])

    def test_safety_gate_and_photo_label_limits(self):
        pocket_apprentice.start(self.root, "damaged_cord", machine="Drill", simulation=True, now=self.now)
        with self.assertRaises(ValueError):
            pocket_apprentice.analyze_image(self.root, self.photo, labels="damaged_cord")
        pocket_apprentice.acknowledge_safety(self.root, note="I will not plug it in", now=self.now)
        with self.assertRaises(ValueError) as ctx:
            pocket_apprentice.analyze_image(self.root, self.photo, labels="face")
        self.assertIn("refused", str(ctx.exception).lower())
        with self.assertRaises(ValueError):
            pocket_apprentice.analyze_image(self.root, self.photo, labels="not_a_label")
        bad = self.root / "notes.txt"
        bad.write_text("not an image", encoding="utf-8")
        with self.assertRaises(ValueError):
            pocket_apprentice.analyze_image(self.root, bad, labels="damaged_cord")
        result = pocket_apprentice.analyze_image(self.root, self.photo, labels="damaged_cord,loose_part")
        self.assertEqual(result["labels"], ["damaged_cord", "loose_part"])

    def test_photo_metadata_only_and_refused_labels(self):
        pocket_apprentice.start(self.root, "damaged_cord", machine="Drill", simulation=True, now=self.now)
        pocket_apprentice.acknowledge_safety(self.root, now=self.now)
        with self.assertRaises(ValueError):
            pocket_apprentice.analyze_image(self.root, self.photo, labels="damaged_cord,bogus")
        photo = pocket_apprentice.analyze_image(self.root, self.photo, labels="damaged_cord,loose_part")
        self.assertEqual(photo["format"], "png")
        self.assertEqual(len(photo["sha256"]), 64)
        self.assertLessEqual(photo["confidence_ceiling"], 0.55)
        self.assertIn("does not store or upload", photo["note"])
        raw_state = (self.root / ".offgrid" / "round15" / "pocket_apprentice.json").read_text(encoding="utf-8")
        self.assertNotIn("iVBOR", raw_state)
        self.assertIn(photo["sha256"], raw_state)
        self.assertNotIn("not_a_label", raw_state)

    def test_guided_checks_confirmation_and_confidence_cap(self):
        pocket_apprentice.start(self.root, "damaged_cord", machine="Drill", simulation=True, now=self.now)
        pocket_apprentice.acknowledge_safety(self.root, now=self.now)
        pocket_apprentice.analyze_image(self.root, self.photo, labels="damaged_cord")
        with self.assertRaises(ValueError):
            pocket_apprentice.confirm(self.root, "damaged_cord")
        with self.assertRaises(ValueError):
            pocket_apprentice.record_check(self.root, "loose_part", "yes")
        first = pocket_apprentice.record_check(self.root, "damaged_cord", "yes", note="Saw exposed wire", now=self.now)
        self.assertFalse(first["finding"]["confirmed"])
        self.assertLessEqual(first["finding"]["confidence"], 0.55)
        self.assertEqual(first["finding"]["confidence"], 0.4)
        no = pocket_apprentice.record_check(self.root, "damaged_cord", "no", now=self.now)
        self.assertEqual(no["finding"]["stability"], 0)
        self.assertEqual(no["finding"]["confidence"], 0.0)
        again = pocket_apprentice.record_check(self.root, "damaged_cord", "yes", now=self.now)
        second = pocket_apprentice.record_check(self.root, "damaged_cord", "yes", now=self.now)
        third = pocket_apprentice.record_check(self.root, "damaged_cord", "yes", now=self.now)
        self.assertEqual(again["finding"]["confidence"], 0.4)
        self.assertEqual(second["finding"]["confidence"], 0.5)
        self.assertEqual(third["finding"]["confidence"], 0.55)
        self.assertLess(again["finding"]["confidence"], second["finding"]["confidence"])
        self.assertLessEqual(second["finding"]["confidence"], third["finding"]["confidence"])
        self.assertFalse(second["finding"]["confirmed"])
        self.assertLessEqual(third["finding"]["confidence"], 0.55)
        self.assertFalse(third["finding"]["confirmed"])
        with self.assertRaises(ValueError) as ctx:
            pocket_apprentice.confirm(self.root, "damaged_cord")
        self.assertIn("not confirmed", str(ctx.exception).lower())

    def test_real_hub_path_confirms_and_never_claims_certainty(self):
        phone_hub.configure(self.root, "Pixel 9a", docked=True, own_wifi_ssid="OffGrid-Camp", wifi_secured=True)
        phone_hub.record_model_test(
            self.root,
            "Pixel 9a",
            tests=list(phone_hub.REQUIRED_HUB_TESTS),
            passed=True,
            tested_on=self.now.date().isoformat(),
            now=self.now,
        )
        started = pocket_apprentice.start(self.root, "damaged_cord", machine="Drill", now=self.now)
        self.assertFalse(started["session"]["simulated"])
        pocket_apprentice.acknowledge_safety(self.root, now=self.now)
        pocket_apprentice.analyze_image(self.root, self.photo, labels="damaged_cord")
        one = pocket_apprentice.record_check(self.root, "damaged_cord", "yes", now=self.now)
        self.assertEqual(one["finding"]["confirmed"], False)
        self.assertEqual(one["finding"]["confidence"], 0.5)
        two = pocket_apprentice.record_check(self.root, "damaged_cord", "yes", now=self.now)
        self.assertTrue(two["finding"]["confirmed"])
        self.assertEqual(two["finding"]["confidence"], 0.75)
        self.assertGreater(two["finding"]["confidence"], one["finding"]["confidence"])
        self.assertEqual(two["confidence_ceiling"], 0.85)
        self.assertLess(two["finding"]["confidence"], 1.0)
        result = pocket_apprentice.confirm(self.root, "damaged_cord", now=self.now)
        confirmation = result["confirmation"]
        self.assertTrue(confirmation["confirmed"])
        self.assertLessEqual(confirmation["confidence"], 0.85)
        self.assertEqual(confirmation["confidence_percent"], 75)
        self.assertTrue(confirmation["safe_steps"])
        self.assertIn("STOP AND GET HELP", confirmation["stop_line"])
        self.assertIn("not a certified diagnosis", confirmation["note"])
        self.assertEqual(confirmation["decision_plain"].split()[0:3], ["DO", "NOT", "USE"])
        status = pocket_apprentice.status(self.root)
        self.assertTrue(status["session"]["closed"])
        self.assertEqual(status["summary"]["confirmed"], ["damaged_cord"])

    def test_refused_biometric_labels_and_empty_label_ceiling(self):
        pocket_apprentice.start(self.root, "strange_noise", machine="Pump", simulation=True, now=self.now)
        pocket_apprentice.acknowledge_safety(self.root, now=self.now)
        for bad_label in ("face", "license plate", "audio"):
            with self.assertRaises(ValueError):
                pocket_apprentice.analyze_image(self.root, self.photo, labels=bad_label)
        result = pocket_apprentice.analyze_image(self.root, self.photo, labels="")
        self.assertEqual(result["confidence_ceiling"], 0.5)
        self.assertEqual(result["labels"], [])
        with self.assertRaises(ValueError):
            pocket_apprentice.analyze_image(self.root, self.root / "missing.png", labels="loose_part")


if __name__ == "__main__":
    unittest.main()
