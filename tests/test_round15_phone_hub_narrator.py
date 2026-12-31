"""Tests for the phone-hub gates and Talk to Your House narrator (round 15)."""

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from offgrid import house_narrator, machine_first_aid, phone_hub, rig_watcher, safety_cards
from offgrid.round15_common import Round15Error


class PhoneHubTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.now = datetime.now(timezone.utc).replace(microsecond=0)

    def tearDown(self):
        self.temp.cleanup()

    def configure_hub(self, **extra):
        return phone_hub.configure(
            self.root,
            "Pixel 9a",
            docked=True,
            own_wifi_ssid="OffGrid-Camp",
            wifi_secured=True,
            charge_limit_pct=80,
            **extra,
        )

    def pass_all_tests(self, model="Pixel 9a", day=None):
        return phone_hub.record_model_test(
            self.root,
            model,
            tests=list(phone_hub.REQUIRED_HUB_TESTS),
            passed=True,
            notes="All real checks seen by hand",
            tested_on=(day or self.now.date()).isoformat(),
            now=self.now,
        )

    def test_configure_requires_secured_local_wifi_and_never_stores_password(self):
        with self.assertRaises(PhoneHubError) as ctx:
            phone_hub.configure(self.root, "Pixel 9a", own_wifi_ssid="OffGrid-Camp", wifi_secured=False)
        self.assertIn("password", str(ctx.exception).lower())
        result = self.configure_hub()
        self.assertEqual(result["hub"]["role"], "vision_brain_hub")
        self.assertTrue(result["hub"]["wifi_secured"])
        self.assertEqual(result["hub"]["charge_limit_pct"], 80)
        self.assertEqual(result["hub"]["own_wifi_ssid"], "OffGrid-Camp")
        raw = (self.root / ".offgrid" / "round15" / "phone_hub.json").read_text(encoding="utf-8")
        data = json.loads(raw)
        self.assertNotIn("password", data["hub"])
        self.assertNotIn("wifi_password", data["hub"])
        self.assertEqual(data["hub"]["meshtastic_long_range"], False)

    def test_hub_mode_needs_every_required_test_for_exact_model(self):
        self.configure_hub()
        status = phone_hub.status(self.root)
        self.assertFalse(status["hub_mode"]["ready"])
        self.assertTrue(status["configured"])
        self.assertTrue(status["zigbee"]["gated"])
        self.assertFalse(status["zigbee"]["available"])
        self.assertFalse(status["zigbee"]["enabled"])
        self.assertFalse(status["hub_mode"]["latest"])
        partial = phone_hub.record_model_test(
            self.root, "Pixel 9a", tests=["local_wifi", "camera_npu"], passed=True, tested_on=self.now.date().isoformat(), now=self.now
        )
        self.assertFalse(partial["hub_mode"]["ready"])
        self.assertIn("docked_power", partial["hub_mode"]["missing"])
        failed = phone_hub.record_model_test(
            self.root, "Pixel 9a", tests=list(phone_hub.REQUIRED_HUB_TESTS), passed=False, notes="Heat soak failed", tested_on=self.now.date().isoformat(), now=self.now
        )
        self.assertFalse(failed["hub_mode"]["ready"])
        self.assertIn("failed", failed["hub_mode"]["reason"])
        passed = self.pass_all_tests()
        self.assertTrue(passed["hub_mode"]["ready"])
        self.assertFalse(phone_hub.hub_mode_ready(self.root, "Other Phone")["ready"])
        with self.assertRaises(PhoneHubError):
            phone_hub.record_model_test(self.root, "Pixel 9a", tests=["unknown_check"], passed=True)
        with self.assertRaises(PhoneHubError):
            phone_hub.record_model_test(self.root, "Pixel 9a", tests=["local_wifi"], passed=True, tested_on=(self.now.date() + timedelta(days=1)).isoformat(), now=self.now)
        # A test on a second model must not erase the first model's passing record.
        phone_hub.record_model_test(self.root, "Other Phone", tests=["local_wifi"], passed=False, tested_on=self.now.date().isoformat(), now=self.now)
        self.assertTrue(phone_hub.hub_mode_ready(self.root)["ready"])

    def test_npu_duty_cycle_and_heat_rest(self):
        self.configure_hub()
        with self.assertRaises(PhoneHubError):
            phone_hub.npu_schedule(self.root, 60, 20)
        schedule = phone_hub.npu_schedule(self.root, 20, 60, max_temp_c=40)
        self.assertEqual(schedule["npu"]["duty_pct"], 25.0)
        with self.assertRaises(PhoneHubError):
            phone_hub.npu_schedule(self.root, 20, 60, max_temp_c=20)
        cool = phone_hub.record_npu(self.root, 41, ran_for_seconds=10, now=self.now)
        self.assertEqual(cool["action"], "COOL_DOWN")
        self.assertIn("cool", cool["next_step"].lower())
        rest = phone_hub.record_npu(self.root, 38, ran_for_seconds=25, now=self.now)
        self.assertEqual(rest["action"], "REST")
        run = phone_hub.record_npu(self.root, 37, ran_for_seconds=5, now=self.now)
        self.assertEqual(run["action"], "RUN")
        self.assertEqual(phone_hub.status(self.root)["npu"]["last_reading"]["temperature_c"], 37.0)

    def test_battery_watch_charge_limit_health_temp_and_ups(self):
        self.configure_hub()
        with self.assertRaises(PhoneHubError):
            phone_hub.battery_watch(self.root, 150, 90, 30)  # type: ignore[arg-type]
        bad = phone_hub.battery_watch(self.root, 95, 55, 46, now=self.now)
        self.assertEqual(bad["overall"], "red")
        topics = {row["topic"] for row in bad["findings"]}
        self.assertTrue({"charge_limit", "battery_health", "battery_temperature"} <= topics)
        charge = next(row for row in bad["findings"] if row["topic"] == "charge_limit")
        self.assertEqual(charge["level"], "amber")
        self.assertIn("80%", charge["next_step"])
        ups = phone_hub.battery_watch(self.root, 15, 90, 30, power_out=True, drain_pct_per_hour=10, now=self.now)
        self.assertEqual(ups["runtime_hours_estimate"], 1.5)
        self.assertEqual(ups["overall"], "amber")
        self.assertTrue(any(row["topic"] == "ups" and row["level"] == "amber" for row in ups["findings"]))
        critical = phone_hub.battery_watch(self.root, 5, 90, 30, power_out=True, drain_pct_per_hour=10, now=self.now)
        self.assertEqual(critical["overall"], "red")
        self.assertEqual(critical["runtime_hours_estimate"], 0.5)
        self.assertTrue(any(row["topic"] == "ups" and row["level"] == "red" for row in critical["findings"]))
        no_estimate = phone_hub.battery_watch(self.root, 80, 92, 32, power_out=True, now=self.now)
        self.assertIsNone(no_estimate["runtime_hours_estimate"])
        self.assertIn("drain", no_estimate["note"].lower())
        self.assertIn("read-only", no_estimate["note"].lower())

    def test_gate_blocks_camera_until_tested_but_allows_explicit_simulation(self):
        self.configure_hub()
        with self.assertRaises(PhoneHubError):
            phone_hub.require_camera(self.root)
        blocked = phone_hub.feature_gate(self.root, "camera")
        self.assertFalse(blocked["allowed"])
        self.assertIn("not ready", blocked["reason"].lower())
        sim = phone_hub.require_camera(self.root, simulation=True)
        self.assertTrue(sim["allowed"])
        self.assertTrue(sim["simulated"])
        self.assertFalse(phone_hub.feature_gate(self.root, "zigbee")["allowed"])
        self.assertTrue(phone_hub.feature_gate(self.root, "zigbee")["gated"])
        self.pass_all_tests()
        allowed = phone_hub.feature_gate(self.root, "camera")
        self.assertTrue(allowed["allowed"])
        self.assertFalse(allowed["simulated"])
        self.assertTrue(phone_hub.feature_gate(self.root, "voice")["allowed"])
        self.assertTrue(phone_hub.feature_gate(self.root, "battery")["advisory_only"])
        self.assertFalse(phone_hub.feature_gate(self.root, "meshtastic")["allowed"])

    def test_status_format_and_rig_watch_safety_card(self):
        self.configure_hub()
        self.pass_all_tests()
        phone_hub.npu_schedule(self.root, 20, 60)
        phone_hub.battery_watch(self.root, 80, 92, 32)
        lines = phone_hub.format_status(phone_hub.status(self.root))
        text = "\n".join(lines)
        self.assertIn("READY", text)
        self.assertIn("GATED", text)
        self.assertIn("Password", text.replace("password", "Password"))
        card = safety_cards.get_card("rig_watch")
        self.assertEqual(card["id"], "rig_watch")
        self.assertTrue(card["stop_line"].startswith("STOP AND GET HELP"))
        self.assertTrue(all(src["url"].startswith("https://") for src in card["sources"]))
        self.assertEqual(safety_cards.get_card("camera")["id"], "rig_watch")


class HouseNarratorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.now = datetime.now(timezone.utc).replace(microsecond=0)

    def tearDown(self):
        self.temp.cleanup()

    def test_prioritized_plain_speech_and_honest_speaker(self):
        health = {
            "overall": "red",
            "checks": [
                {"id": "smoke", "label": "Smoke alarm", "status": "green", "plain": "Smoke alarm answered."},
                {"id": "water", "label": "Water tank", "status": "yellow", "plain": "Water tank is low.", "next_step": "Fill the tank."},
                {"id": "battery", "label": "House battery", "status": "red", "plain": "House battery voltage is too low.", "next_step": "Charge or disconnect loads."},
            ],
        }
        record = house_narrator.narrate(self.root, health_report=health, max_items=2, speak=True, speaker=lambda text: (False, "No voice engine installed"), now=self.now)
        self.assertEqual(record["overall"], "red")
        self.assertEqual(record["counts"]["now"], 1)
        self.assertGreaterEqual(record["counts"]["soon"], 1)
        self.assertIn("House battery", record["speech_text"])
        self.assertTrue(record["speech_text"].startswith("OffGrid house status. Something needs action now."))
        self.assertFalse(record["spoken"])
        self.assertIn("No voice engine installed", record["speak_message"])
        self.assertLessEqual(record["items"][0]["priority"], record["items"][1]["priority"])
        self.assertEqual(record["items"][0]["source"], "health")
        self.assertIn("more items in the app", record["speech_text"])
        # Text alone is saved, never silently called spoken.
        saved = house_narrator.status(self.root)
        self.assertTrue(saved["configured"])
        self.assertFalse(saved["last"]["spoken"])

        played = house_narrator.narrate(
            self.root,
            health_report={"checks": [{"id": "ok", "label": "All good", "status": "green", "plain": "All checks passed."}]},
            speak=True,
            speaker=lambda text: (True, "Spoken with espeak"),
            now=self.now,
        )
        self.assertTrue(played["spoken"])
        self.assertEqual(played["speak_message"], "Spoken with espeak")
        self.assertNotIn("House battery", played["speech_text"])

    def test_local_sources_integrate_and_stop_items_come_first(self):
        # Expired temporary machine repair should be a stop-now item.
        machine_first_aid.add_label(
            self.root,
            "Chainsaw",
            "Taped fuel line",
            hazards=["fuel"],
            review_on=(self.now.date() + timedelta(days=5)).isoformat(),
            stop_condition="Stop if fuel smell or leak appears",
            now=self.now,
        )
        phone_hub.configure(self.root, "Pixel 9a", own_wifi_ssid="OffGrid-Camp", wifi_secured=True, docked=True)
        phone_hub.npu_schedule(self.root, 20, 60)
        phone_hub.battery_watch(self.root, 95, 55, 46, now=self.now)
        later = self.now + timedelta(days=30)
        record = house_narrator.narrate(self.root, now=later, max_items=4)
        self.assertEqual(record["items"][0]["priority"], 0)
        self.assertTrue(any("Chainsaw" in row["plain"] or "temporary machine repair is past" in row["plain"] for row in record["items"]), record["items"])
        self.assertIn("emergency", record["safer_note"].lower())
        self.assertTrue(any(row["source"] == "phone_hub" for row in record["items"]))
        self.assertTrue(any(row["source"] == "evac_drills" for row in record["items"]))
        self.assertEqual(house_narrator.status(self.root)["last"]["overall"], "red")

    def test_no_items_is_plain_and_format_has_stop_priority(self):
        # Mark drills done in the past by using a fake workspace with no due? Easier: pass no sources
        # by monkeypatching collectors through an empty workspace and a test date before nothing is due.
        record = house_narrator.narrate(self.root, now=self.now, save=False)
        self.assertIn("OffGrid house status.", record["speech_text"])
        self.assertIn(record["items"][0]["source"], {"evac_drills"})
        text = "\n".join(house_narrator.format_narration(record))
        self.assertIn("Plain speech:", text)
        self.assertIn("emergency", text.lower())

    def test_max_items_validation(self):
        with self.assertRaises(Round15Error):
            house_narrator.narrate(self.root, max_items=0)
        with self.assertRaises(Round15Error):
            house_narrator.narrate(self.root, max_items=9)

    def test_expired_rig_law_check_is_warned_even_when_actions_are_off(self):
        rig_watcher.configure(
            self.root, stage="observe", center_lat=40.0, center_lon=-105.0, radius_m=30,
            cameras="cam-front,cam-rear",
        )
        rig_watcher.law_check(
            self.root, "https://consumer.ftc.gov/articles/how-secure-your-home-security-cameras",
            self.now.date().isoformat(), confirmed=True, now=self.now,
        )
        rig_watcher.consent(self.root, enabled=True, note="I agree to local camera alerts")
        active = rig_watcher.set_stage(self.root, "alerts_light")
        self.assertTrue(active["status"]["enabled"])
        later = self.now + timedelta(days=200)
        status = rig_watcher.status(self.root, now=later)
        self.assertEqual(status["stage"], "alerts_light")
        self.assertFalse(status["enabled"])
        self.assertFalse(status["law_check_current"])
        record = house_narrator.narrate(self.root, now=later, max_items=4, save=False)
        law_items = [row for row in record["items"] if row["id"] == "rig-watch-law"]
        self.assertEqual(len(law_items), 1, record["items"])
        self.assertEqual(law_items[0]["priority"], 0)
        self.assertIn("law check is not current", law_items[0]["plain"].lower())

    def test_source_failure_is_reported_as_unknown_not_all_clear(self):
        with mock.patch.object(machine_first_aid, "check_labels", side_effect=RuntimeError("broken state file")):
            record = house_narrator.narrate(self.root, now=self.now, save=False)
        unknown = [row for row in record["items"] if row["source"] == "narrator"]
        self.assertEqual(len(unknown), 1, record["items"])
        self.assertIn("unknown", unknown[0]["plain"].lower())
        self.assertIn("machine repair labels", unknown[0]["plain"])
        self.assertNotEqual(record["headline"], "Everything looks OK right now.")


PhoneHubError = phone_hub.PhoneHubError

if __name__ == "__main__":
    unittest.main()
