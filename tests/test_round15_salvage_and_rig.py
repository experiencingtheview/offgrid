"""Tests for Salvage Scanner and Rig That Watches Itself (round 15)."""

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from offgrid import alert_routing, phone_hub, rig_watcher, salvage_scanner, scavenger_route


def ready_hub(root, now):
    phone_hub.configure(root, "Pixel 9a", docked=True, own_wifi_ssid="OffGrid-Camp", wifi_secured=True)
    phone_hub.record_model_test(
        root,
        "Pixel 9a",
        tests=list(phone_hub.REQUIRED_HUB_TESTS),
        passed=True,
        tested_on=now.date().isoformat(),
        now=now,
    )


class SalvageScannerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        self.today = self.now.date().isoformat()

    def tearDown(self):
        self.temp.cleanup()

    def test_gate_simulation_and_confidence_caps(self):
        with self.assertRaises(phone_hub.PhoneHubError):
            salvage_scanner.assess(self.root, "Copper pipe", "clean", "scrap", labels="metal_part")
        sim = salvage_scanner.assess(
            self.root, "Copper pipe", "clean", "scrap", labels="metal_part,battery", simulation=True, now=self.now
        )
        labels = {row["id"]: row for row in sim["assessment"]["labels"]}
        self.assertEqual(labels["metal_part"]["confidence"], 0.55)
        self.assertTrue(sim["assessment"]["simulated"])
        self.assertIn("not a measured", labels["metal_part"]["note"])
        unknown_sim = salvage_scanner.assess(
            self.root, "Mystery box", "dented", "parts", labels="unknown", simulation=True, now=self.now
        )
        self.assertEqual(unknown_sim["assessment"]["labels"][0]["confidence"], 0.3)
        ready_hub(self.root, self.now)
        real = salvage_scanner.assess(self.root, "Copper pipe", "clean", "scrap", labels="metal_part", now=self.now)
        self.assertFalse(real["assessment"]["simulated"])
        self.assertEqual(real["assessment"]["labels"][0]["confidence"], 0.85)
        self.assertLess(real["assessment"]["labels"][0]["confidence"], 1.0)
        self.assertTrue(real["confirmation_tests"])
        with self.assertRaises(ValueError):
            salvage_scanner.assess(self.root, "Copper pipe", "clean", "scrap", labels="face")

    def test_validation_for_labels_and_prices(self):
        with self.assertRaises(ValueError):
            salvage_scanner.assess(self.root, "Pipe", "clean", "scrap", labels="", simulation=True)
        with self.assertRaises(ValueError):
            salvage_scanner.assess(self.root, "Pipe", "clean", "burn", labels="metal_part", simulation=True)
        with self.assertRaises(ValueError):
            salvage_scanner.assess(self.root, "Pipe", "clean", "scrap", labels="made_up", simulation=True)
        with self.assertRaises(ValueError):
            salvage_scanner.add_price(self.root, "Copper pipe", 1, 2, "http://example.com/price", self.today)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            salvage_scanner.add_price(self.root, "Copper pipe", 3, 2, "https://example.com/price", self.today)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            salvage_scanner.add_price(self.root, "Copper pipe", 1, 2, "https://example.com/price", (self.now.date() + timedelta(days=1)).isoformat())  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            salvage_scanner.add_price(self.root, "Copper pipe", -1, 2, "https://example.com/price", self.today)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            salvage_scanner.add_price(self.root, "Copper pipe", "a", 2, "https://example.com/price", self.today)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            salvage_scanner.add_price(self.root, "Copper pipe", 1, 2, "https://example.com/price", self.today, currency="US")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            salvage_scanner.price_range(self.root, "Copper pipe", now=self.now)

    def test_sourced_dated_ranges_and_stale_handling(self):
        fresh = salvage_scanner.add_price(
            self.root, "Copper pipe", 1.5, 2.2, "https://example.com/recycler-prices", self.today,
            condition="clean", now=self.now,
        )
        self.assertFalse(fresh["stale"])
        old_day = (self.now.date() - timedelta(days=400)).isoformat()
        stale = salvage_scanner.add_price(
            self.root, "Copper pipe", 9.0, 12.0, "https://example.org/old-prices", old_day, now=self.now
        )
        self.assertTrue(stale["stale"])
        report = salvage_scanner.prices(self.root, "copper pipe", now=self.now)
        self.assertEqual(report["fresh_count"], 1)
        self.assertEqual(report["stale_count"], 1)
        current = salvage_scanner.price_range(self.root, "Copper pipe", now=self.now)
        self.assertEqual(current["low"], 1.5)
        self.assertEqual(current["high"], 2.2)
        self.assertEqual(current["currency"], "USD")
        self.assertEqual(current["stale_count"], 1)
        self.assertEqual(current["sources"][0]["url"], "https://example.com/recycler-prices")
        self.assertEqual(current["sources"][0]["checked_on"], self.today)
        self.assertIn("not an appraisal", current["note"])
        text = "\n".join(salvage_scanner.format_prices(report))
        self.assertIn("STALE", text)
        self.assertIn("https://example.org/old-prices", text)

        # A stale-only workspace refuses to give a range.
        with tempfile.TemporaryDirectory() as other:
            root2 = Path(other)
            salvage_scanner.add_price(root2, "Copper pipe", 1, 2, "https://example.com/old", old_day, now=self.now)
            with self.assertRaises(ValueError) as ctx:
                salvage_scanner.price_range(root2, "Copper pipe", now=self.now)
            self.assertIn("stale", str(ctx.exception).lower())

    def test_plan_integrates_passport_and_requires_prices_except_skip(self):
        with self.assertRaises(ValueError) as ctx:
            salvage_scanner.plan(self.root, "Aluminium sheet", "bent", "scrap", labels="metal_part", simulation=True, now=self.now)
        self.assertIn("no sourced price range", str(ctx.exception).lower())
        self.assertEqual(salvage_scanner.history(self.root)["count"], 1)  # assessment was saved before price lookup
        salvage_scanner.add_price(
            self.root, "Aluminium sheet", 0.8, 1.4, "https://example.com/metals", self.today, now=self.now
        )
        plan = salvage_scanner.plan(self.root, "Aluminium sheet", "bent", "scrap", labels="metal_part", simulation=True, now=self.now)
        self.assertEqual(plan["price_range"]["range_text"], "USD 0.8-1.4")
        self.assertEqual(plan["labels"][0]["confidence"], 0.55)
        passport = scavenger_route.passport(self.root)
        self.assertEqual(len(passport), 1)
        self.assertEqual(passport[0]["item"], "Aluminium sheet")
        self.assertEqual(passport[0]["source"], "salvage scanner")
        self.assertEqual(plan["passport_entry"]["id"], passport[0]["id"])
        self.assertIn("STOP AND GET HELP", plan["safety"]["stop_line"])
        # Skip does not need a price range.
        skipped = salvage_scanner.plan(self.root, "Wet cardboard", "soggy", "skip", labels="textile,metal_part", simulation=True, now=self.now)
        self.assertIsNone(skipped["price_range"])
        self.assertEqual(skipped["assessment"]["pass_decision"], "skip")
        self.assertEqual(salvage_scanner.history(self.root)["count"], 3)
        lines = "\n".join(salvage_scanner.format_assessment(plan))
        self.assertIn("Guided confirmation tests", lines)
        self.assertIn("Salvage passport updated", lines)
        self.assertIn("https://example.com/metals", lines)


class RigWatcherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.midday = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
        self.today = self.midday.date().isoformat()

    def tearDown(self):
        self.temp.cleanup()

    def base_config(self, **extra):
        return rig_watcher.configure(
            self.root,
            stage="observe",
            center_lat=40.0,
            center_lon=-105.0,
            radius_m=30,
            cameras="cam-front,cam-rear",
            **extra,
        )

    def add_law_and_consent(self, day=None):
        rig_watcher.law_check(
            self.root,
            "https://consumer.ftc.gov/articles/how-secure-your-home-security-cameras",
            day or self.today,
            confirmed=True,
            now=self.midday,
        )
        rig_watcher.consent(self.root, enabled=True, note="I agree to local camera alerts and light plans")

    def active(self, stage="alerts_light"):
        self.base_config()
        self.add_law_and_consent()
        rig_watcher.set_stage(self.root, stage)
        return rig_watcher.status(self.root, now=self.midday)

    def event(self, camera, kind="person", lat=40.0, lon=-105.0, offset=0, simulation=True):
        at = self.midday + timedelta(seconds=offset)
        return rig_watcher.record_event(
            self.root, camera, kind, at=at, lat=lat, lon=lon, simulation=simulation, now=at
        )

    def test_requires_two_cameras_geofence_consent_and_current_law(self):
        with self.assertRaises(ValueError):
            rig_watcher.configure(self.root, cameras="cam-front")
        with self.assertRaises(ValueError):
            rig_watcher.configure(self.root, stage="alerts_light", cameras="cam-front,cam-rear", center_lat=40, center_lon=-105)
        configured = self.base_config()
        self.assertEqual(configured["config"]["stage"], "observe")
        self.assertFalse(configured["status"]["enabled"])
        self.assertFalse(configured["status"]["law_check_current"])
        with self.assertRaises(ValueError):
            rig_watcher.law_check(self.root, "http://example.com/privacy", self.today, confirmed=True)
        with self.assertRaises(ValueError):
            rig_watcher.law_check(self.root, "https://example.com/privacy", self.today, confirmed=False)
        with self.assertRaises(ValueError):
            rig_watcher.law_check(self.root, "https://example.com/privacy", (self.midday.date() + timedelta(days=1)).isoformat(), confirmed=True, now=self.midday)
        old = rig_watcher.law_check(self.root, "https://example.com/privacy", (self.midday.date() - timedelta(days=181)).isoformat(), confirmed=True, now=self.midday)
        self.assertFalse(old["law_check"]["current"])
        # Active stage without a current law check is refused.
        rig_watcher.consent(self.root, enabled=True, note="Try active")
        with self.assertRaises(ValueError):
            rig_watcher.set_stage(self.root, "alerts_light")
        boundary = rig_watcher.law_check(self.root, "https://example.com/privacy", (self.midday.date() - timedelta(days=180)).isoformat(), confirmed=True, now=self.midday)
        self.assertTrue(boundary["law_check"]["current"])
        with self.assertRaises(ValueError):
            rig_watcher.consent(self.root, enabled=True, note="")
        # Revocation returns to observe and turns active stages off.
        rig_watcher.consent(self.root, enabled=True, note="Active okay")
        enabled = rig_watcher.set_stage(self.root, "alerts_light")
        self.assertTrue(enabled["status"]["enabled"])
        with self.assertRaises(ValueError):
            rig_watcher.set_stage(self.root, "light_track")  # no alerts_light history yet
        revoked = rig_watcher.consent(self.root, enabled=False, note="Stop watching")
        self.assertEqual(revoked["status"]["stage"], "observe")
        self.assertFalse(revoked["status"]["enabled"])
        self.assertTrue(revoked["status"]["revoked"])
        with self.assertRaises(ValueError):
            rig_watcher.set_stage(self.root, "alerts_light")

    def test_observe_only_and_camera_gate(self):
        self.base_config()
        with self.assertRaises(phone_hub.PhoneHubError):
            self.event("cam-front", simulation=False)
        observed = self.event("cam-front", simulation=True)
        self.assertEqual(observed["event"]["action"], "log_only")
        self.assertFalse(observed["alert_recorded"])
        self.assertEqual(observed["event"]["planned_actions"], [])
        self.assertTrue(observed["event"]["simulated"])
        self.assertFalse(rig_watcher.status(self.root, now=self.midday)["enabled"])
        with self.assertRaises(ValueError):
            self.event("unknown-cam")
        with self.assertRaises(ValueError):
            rig_watcher.record_event(self.root, "cam-front", "face", lat=40, lon=-105, simulation=True)
        with self.assertRaises(ValueError):
            rig_watcher.record_event(self.root, "cam-front", "license_plate", lat=40, lon=-105, simulation=True)

    def test_two_camera_confirmation_geofence_and_alert_light_plan(self):
        status = self.active("alerts_light")
        self.assertTrue(status["enabled"])
        self.assertFalse(status["hardware"]["connected"])
        self.assertEqual(status["privacy"]["faces"], "never")
        outside = self.event("cam-front", lat=40.001, lon=-105.0)
        self.assertEqual(outside["event"]["action"], "ignored_outside_geofence")
        self.assertFalse(outside["alert_recorded"])
        non_person = self.event("cam-front", kind="vehicle")
        self.assertEqual(non_person["event"]["action"], "logged")
        self.assertFalse(non_person["alert_recorded"])
        missing_pos = self.event("cam-front", lat=None, lon=None)
        self.assertEqual(missing_pos["event"]["action"], "needs_position")
        first = self.event("cam-front", offset=10)
        self.assertEqual(first["event"]["action"], "person_awaiting_second_camera")
        self.assertFalse(first["alert_recorded"])
        same_camera = self.event("cam-front", offset=11)
        self.assertEqual(same_camera["event"]["action"], "person_awaiting_second_camera")
        self.assertFalse(same_camera["alert_recorded"])
        confirmed = self.event("cam-rear", offset=12)
        self.assertEqual(confirmed["event"]["action"], "alert_light")
        self.assertTrue(confirmed["event"]["confirmed"])
        self.assertEqual(confirmed["event"]["confirmed_by"], ["cam-front", "cam-rear"])
        self.assertLessEqual(confirmed["event"]["confirmation_window_s"], 5.0)
        self.assertTrue(confirmed["alert_recorded"])
        self.assertFalse(confirmed["hardware_controlled"])
        plans = confirmed["event"]["planned_actions"]
        self.assertEqual({row["device"] for row in plans}, {"alert", "light"})
        light = next(row for row in plans if row["device"] == "light")
        self.assertEqual(light["action"], "turn_on")
        self.assertFalse(light["executed"])
        self.assertEqual(light["id"], "porch-light")
        self.assertFalse(any("track" in row["device"] for row in plans))
        state_file = self.root / ".offgrid" / "alerts" / "state.json"
        self.assertTrue(state_file.exists())
        data = json.loads(state_file.read_text(encoding="utf-8"))
        self.assertIn(confirmed["alert_id"], data["alerts"])
        formatted = "\n".join(rig_watcher.format_event(confirmed))
        self.assertIn("Two cameras confirmed", formatted)
        self.assertIn("not controlled", formatted.lower())
        self.assertIn("STOP AND GET HELP", "\n".join(rig_watcher.format_status(rig_watcher.status(self.root, now=self.midday))))

    def test_five_second_window_and_revocation(self):
        self.active("alerts_light")
        first = self.event("cam-front", offset=100)
        self.assertEqual(first["event"]["action"], "person_awaiting_second_camera")
        late = self.event("cam-rear", offset=106)
        self.assertEqual(late["event"]["action"], "person_awaiting_second_camera")
        self.assertFalse(late["alert_recorded"])
        now_confirm = self.event("cam-front", offset=106.5)
        self.assertEqual(now_confirm["event"]["action"], "alert_light")
        self.assertLessEqual(now_confirm["event"]["confirmation_window_s"], 5.0)
        # The pair is consumed; another single camera sighting must not alert again.
        repeat = self.event("cam-rear", offset=107)
        self.assertEqual(repeat["event"]["action"], "person_awaiting_second_camera")
        self.assertFalse(repeat["alert_recorded"])
        revoked = rig_watcher.consent(self.root, enabled=False, note="No more watching")
        self.assertEqual(revoked["status"]["stage"], "observe")
        after = self.event("cam-front", offset=200)
        self.assertEqual(after["event"]["action"], "log_only")
        pair = self.event("cam-rear", offset=201)
        self.assertEqual(pair["event"]["action"], "log_only")
        self.assertFalse(pair["alert_recorded"])

    def test_stage_three_light_track_after_history_and_stale_law_blocks(self):
        self.active("alerts_light")
        self.event("cam-front", offset=10)
        alert_event = self.event("cam-rear", offset=12)
        self.assertEqual(alert_event["event"]["action"], "alert_light")
        raised = rig_watcher.set_stage(self.root, "light_track", simulation=True)
        self.assertEqual(raised["status"]["stage"], "light_track")
        # Simulated history only enables a simulated stage; real tracking stays off.
        self.assertFalse(raised["status"]["enabled"])
        self.event("cam-front", offset=100)
        track_event = self.event("cam-rear", offset=101)
        self.assertEqual(track_event["event"]["action"], "alert_light_track")
        track_plan = next(row for row in track_event["event"]["planned_actions"] if row["device"] == "light_track")
        self.assertEqual(track_plan["outside_geofence"], "ignore")
        self.assertFalse(track_plan["executed"])
        # Stale law check turns active actions off and blocks them.
        rig_watcher.law_check(
            self.root,
            "https://consumer.ftc.gov/articles/how-secure-your-home-security-cameras",
            (self.midday.date() - timedelta(days=200)).isoformat(),
            confirmed=True,
            now=self.midday,
        )
        stale_status = rig_watcher.status(self.root, now=self.midday)
        self.assertFalse(stale_status["law_check_current"])
        self.assertFalse(stale_status["enabled"])
        blocked = self.event("cam-front", offset=200)
        self.assertEqual(blocked["event"]["action"], "blocked")
        self.assertFalse(blocked["alert_recorded"])
        text = "\n".join(rig_watcher.format_status(stale_status))
        self.assertIn("NOT CURRENT", text)
        self.assertIn("Privacy", text)

    def test_real_event_path_works_only_after_hub_ready(self):
        ready_hub(self.root, self.midday)
        self.base_config()
        real = self.event("cam-front", simulation=False)
        self.assertEqual(real["event"]["action"], "log_only")
        self.assertFalse(real["event"]["simulated"])

    def test_simulated_history_cannot_unlock_real_light_track(self):
        self.active("alerts_light")
        self.event("cam-front", offset=10)
        alert_event = self.event("cam-rear", offset=12)
        self.assertEqual(alert_event["event"]["action"], "alert_light")
        self.assertTrue(alert_event["event"]["simulated"])
        with self.assertRaises(ValueError) as ctx:
            rig_watcher.set_stage(self.root, "light_track")
        self.assertIn("simulated", str(ctx.exception).lower())
        simulated_stage = rig_watcher.set_stage(self.root, "light_track", simulation=True)
        self.assertFalse(simulated_stage["status"]["enabled"])
        # Even with hub mode ready, a real event cannot use stage three on simulated history.
        ready_hub(self.root, self.midday)
        real = self.event("cam-front", simulation=False, offset=50)
        self.assertEqual(real["event"]["action"], "blocked")
        self.assertIn("simulated history", real["event"]["reason"].lower())
        self.assertFalse(real["alert_recorded"])

    def test_changed_geofence_does_not_reuse_stale_awaiting_event(self):
        self.active("alerts_light")
        old = self.event("cam-front", lat=40.0, lon=-105.0, offset=10)
        self.assertEqual(old["event"]["action"], "person_awaiting_second_camera")
        changed = rig_watcher.configure(
            self.root,
            stage="alerts_light",
            center_lat=41.0,
            center_lon=-105.0,
            radius_m=10,
            cameras="cam-front,cam-rear",
            retention_days=30,
        )
        self.assertEqual(changed["config"]["geofence"]["center_lat"], 41.0)
        stale_rear = self.event("cam-rear", lat=41.0, lon=-105.0, offset=11)
        self.assertEqual(stale_rear["event"]["action"], "person_awaiting_second_camera")
        self.assertFalse(stale_rear["event"]["confirmed"])
        self.assertFalse(stale_rear["alert_recorded"])
        fresh = self.event("cam-front", lat=41.0, lon=-105.0, offset=11.5)
        self.assertEqual(fresh["event"]["action"], "alert_light")
        self.assertEqual(fresh["event"]["confirmed_by"], ["cam-rear", "cam-front"])
        self.assertEqual(fresh["event"]["matched_event_id"], stale_rear["event"]["id"])

    def test_retention_marks_old_events_expired(self):
        rig_watcher.configure(
            self.root,
            stage="observe",
            center_lat=40.0,
            center_lon=-105.0,
            radius_m=30,
            cameras="cam-front,cam-rear",
            retention_days=1,
        )
        event = self.event("cam-front", offset=0)
        self.assertEqual(event["event"]["action"], "log_only")
        fresh = rig_watcher.status(self.root, now=self.midday + timedelta(hours=12))
        self.assertEqual(fresh["events"]["expired"], 0)
        self.assertFalse(fresh["recent_events"][0]["expired"])
        later = rig_watcher.status(self.root, now=self.midday + timedelta(days=2))
        self.assertEqual(later["events"]["expired"], 1)
        self.assertTrue(later["recent_events"][0]["expired"])
        self.assertIn("expired by retention: 1", "\n".join(rig_watcher.format_status(later)))


if __name__ == "__main__":
    unittest.main()
