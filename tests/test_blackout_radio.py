"""Blackout Radio Hour builds bounded, expiring mesh bulletins with safety lines."""

import tempfile
import unittest
from datetime import datetime, timezone

from offgrid import blackout_radio as br
from offgrid import round6_common

NOON = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


class BlackoutRadioTests(unittest.TestCase):
    def test_disabled_by_default_and_enable_needs_consent(self):
        with tempfile.TemporaryDirectory() as temp:
            status = br.status(temp, now=NOON)
            self.assertFalse(status["enabled"])
            with self.assertRaises(br.RadioError):
                br.enable(temp)
            with self.assertRaises(br.RadioError):
                br.build_bulletin(temp, now=NOON)
            enabled = br.enable(temp, consent=True, station_name="Ridge Radio", schedule="18:00,08:00", max_chars=240)
            self.assertEqual(enabled["schedule"], ["08:00", "18:00"])
            status = br.status(temp, now=NOON)
            self.assertEqual(status["station_name"], "Ridge Radio")
            self.assertEqual(status["next_bulletin"], "2026-01-01 18:00")
            fmt = "\n".join(br.format_status(status))
            self.assertIn("STOP AND GET HELP", fmt)
            self.assertIn("not an emergency dispatch", fmt.lower())

    def test_outage_mode_and_drill_force(self):
        with tempfile.TemporaryDirectory() as temp:
            br.enable(temp, consent=True)
            with self.assertRaises(br.RadioError):
                br.build_bulletin(temp, now=NOON)
            drill = br.build_bulletin(temp, now=NOON, force=True)
            self.assertTrue(drill["drill"])
            self.assertIn("DRILL BULLETIN", drill["mesh_payload"])
            self.assertIn("Emergencies: call local emergency services.", drill["mesh_payload"])
            br.set_outage(temp, True)
            live = br.build_bulletin(temp, now=NOON)
            self.assertTrue(live["outage"])
            self.assertIn("BLACKOUT BULLETIN", live["mesh_payload"])
            self.assertIn("MORALE:", live["mesh_payload"])
            self.assertLessEqual(live["character_count"], live["max_chars"])
            self.assertIn("OffGrid did not send this", " ".join(br.format_bulletin(live)))

    def test_items_include_sections_expire_and_are_bounded(self):
        with tempfile.TemporaryDirectory() as temp:
            br.enable(temp, consent=True, max_chars=320)
            br.set_outage(temp, True)
            br.add_item(temp, "roads", "Main street open one lane.", expires_at="2026-01-02T00:00:00Z", source="road crew", now=NOON)
            br.add_item(temp, "water", "Fill point at the school.", expires_at="2026-01-02T00:00:00Z", now=NOON)
            br.add_item(temp, "help_needed", "Old bridge closed; need sandbags.", expires_at="2026-01-02T00:00:00Z", now=NOON)
            br.add_item(temp, "morale", "Neighbors are sharing soup at the hall.", expires_at="2026-01-02T00:00:00Z", now=NOON)
            result = br.build_bulletin(temp, now=NOON)
            payload = result["mesh_payload"]
            self.assertIn("ROADS: Main street open one lane.", payload)
            self.assertIn("WATER: Fill point at the school.", payload)
            self.assertIn("HELP NEEDED: Old bridge closed; need sandbags.", payload)
            self.assertIn("MORALE: Neighbors are sharing soup at the hall.", payload)
            self.assertLessEqual(len(payload), 320)
            self.assertEqual(result["held_items"], 0)
            later = datetime(2026, 1, 3, 12, 0, tzinfo=timezone.utc)
            after = br.build_bulletin(temp, now=later)
            self.assertNotIn("Main street open", after["mesh_payload"])
            self.assertEqual(br.status(temp, now=later)["expired_count"], 4)
            self.assertEqual(br.status(temp, now=later)["active_count"], 0)
            br.add_item(temp, "roads", "word " * 30, expires_at="2026-01-04T00:00:00Z", now=later)
            tight = br.build_bulletin(temp, now=later)
            self.assertLessEqual(len(tight["mesh_payload"]), tight["max_chars"])
            self.assertGreaterEqual(tight["held_items"], 1)

    def test_media_fields_are_refused_and_disable_keeps_items(self):
        with tempfile.TemporaryDirectory() as temp:
            br.enable(temp, consent=True)
            with self.assertRaises(br.RadioError):
                br.add_item(temp, "weather", "not a section")
            with self.assertRaises(round6_common.Round6Error):
                br.add_item(temp, "roads", "x" * 161)
            br.add_item(temp, "roads", "Open")
            disabled = br.disable(temp)
            self.assertFalse(disabled["enabled"])
            with self.assertRaises(br.RadioError):
                br.build_bulletin(temp, now=NOON, force=True)
            self.assertEqual(br.status(temp, now=NOON)["active_count"], 1)  # not deleted
            with self.assertRaises(br.RadioError):
                br.enable(temp, consent=True, max_chars=50)
            with self.assertRaises(br.RadioError):
                br.enable(temp, consent=True, schedule="25:00")
            with self.assertRaises(br.RadioError):
                br.enable(temp, consent=True, schedule="not-a-time")
            self.assertTrue(br.set_outage(temp, True)["outage_mode"])


if __name__ == "__main__":
    unittest.main()
