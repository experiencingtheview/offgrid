"""Regression tests for the PR #30 merge-readiness audit fixes."""

import contextlib
import hashlib
import io
import json
import os
import stat
import tempfile
import threading
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from unittest.mock import patch

from offgrid import (
    alert_routing,
    blackout_radio,
    cli,
    data_export,
    demo_mode,
    doctor_bag,
    downloads,
    dust_storm_guardian,
    elder_fall_watch,
    first_run,
    fit_check,
    fuel_prophet,
    legacy_mode,
    maintenance_reminders,
    mesh_health_map,
    neighborhood_watch,
    pest_id_response,
    rainwater_quality,
    river_watch,
    round6_common,
    round10_common,
    round12_common,
    round14_common,
    round15_common,
    round16_common,
    safety_cards,
    seed_vault,
    solar_panel_doctor,
    unboxing,
    update_manager,
    vehicle_escape_coach,
    water_harvest,
    water_rules,
    wood_heat,
)
from offgrid.config import Config
from offgrid.http_servers import OffGridHTTPServer

NOW = datetime(2026, 6, 15, 12, 0, tzinfo=timezone.utc)
NIGHT = datetime(2026, 1, 1, 23, 30, tzinfo=timezone.utc)


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue() + err.getvalue()


class AlertRoutingAuditTests(unittest.TestCase):
    def _config(self, workspace):
        alert_routing.add_recipient(workspace, "Alex", ["in_app", "meshtastic"], min_severity="warning")
        alert_routing.add_recipient(workspace, "Sam", ["in_app", "local_network"], min_severity="info")
        return alert_routing.configure_quiet_hours(workspace, start="22:00", end="07:00", enabled=True)

    def test_warning_safety_alerts_pass_quiet_hours_and_new_keys_are_safety(self):
        with tempfile.TemporaryDirectory() as temp:
            config = self._config(temp)
            for key in (
                "water-leak",
                "co-alarm",
                "load-shed",
                "river_watch_flood",
                "dust_storm",
                "elder_fall_watch",
            ):
                plan = alert_routing.route_alert(
                    {"key": key, "severity": "warning", "title": key}, config, now=NIGHT
                )
                delivered = {(row["recipient"], row["channel"]) for row in plan["deliveries"]}
                self.assertIn(("Alex", "meshtastic"), delivered, key)
                self.assertIn(("Sam", "local_network"), delivered, key)
                self.assertEqual(plan["suppressed"], [], key)
                self.assertTrue(plan["alert"]["safety"], key)
                self.assertTrue(plan["safety_never_suppressed"], key)
                self.assertTrue(plan["plan_only"])
            unknown = alert_routing.route_alert(
                {"key": "fresh-low", "severity": "warning", "title": "Fresh water low"}, config, now=NIGHT
            )
            self.assertEqual(unknown["woken_recipients"], [])
            self.assertTrue(unknown["suppressed"])

    def test_plan_text_is_honest_and_same_second_ids_are_unique(self):
        with tempfile.TemporaryDirectory() as temp:
            config = self._config(temp)
            plan = alert_routing.route_alert(
                {"key": "water-leak", "severity": "warning", "title": "Water leak"}, config, now=NIGHT
            )
            text = "\n".join(alert_routing.format_plan(plan))
            self.assertIn("not sent by OffGrid", text)
            self.assertIn("PLAN ONLY", "\n".join(alert_routing.describe_routes(config)))
            first = alert_routing.record_alert(temp, {"key": "water-leak", "severity": "warning"}, now=NIGHT)
            second = alert_routing.record_alert(temp, {"key": "water-leak", "severity": "warning"}, now=NIGHT)
            self.assertNotEqual(first["id"], second["id"])

    def test_corrupt_alert_state_is_preserved(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / ".offgrid" / "alerts" / "state.json"
            path.parent.mkdir(parents=True)
            path.write_text("{broken", encoding="utf-8")
            with self.assertRaises(alert_routing.AlertRoutingError) as caught:
                alert_routing.record_alert(temp, {"key": "water-leak", "severity": "warning"}, now=NIGHT)
            self.assertIn("left unchanged", str(caught.exception))
            self.assertEqual(path.read_text(encoding="utf-8"), "{broken")


class CoreMathAndStateTests(unittest.TestCase):
    def test_water_harvest_uses_monthly_days(self):
        report = water_harvest.plan_harvest(
            roof_length=10, roof_width=10, roof_unit="m",
            rainfall=100, rainfall_unit="mm", rain_events=1,
            runoff_coefficient=1.0, filter_efficiency=1.0, first_flush_mm=0,
            daily_use=100, volume_unit="L",
        )
        month = report["monthly"][0]
        self.assertEqual(month["use_estimate"], 3100.0)
        self.assertEqual(month["harvest_minus_use"], 6900.0)
        self.assertEqual(report["monthly"][1]["use_estimate"], 2800.0)

    def test_fit_check_android_is_always_broke_boy(self):
        for ram in (12.0, 16.0, 24.0, 32.0, 64.0):
            raw = {
                "os": "Android", "machine": "aarch64", "cpu_count": 8,
                "ram_gb": ram, "vram_gb": 0.0, "accelerators": [], "android": True,
            }
            report = fit_check.build_report(raw)
            self.assertEqual(report["tier"]["key"], "broke_boy", ram)
            self.assertIn("Android", report["tier"]["reason"])

    def test_mesh_health_grid_change_after_disable_and_edges(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            mesh_health_map.enable(ws, consent=True, grid_degrees=1.0)
            mesh_health_map.record_node(ws, lat=46.1, lon=-122.9)
            mesh_health_map.disable(ws)
            result = mesh_health_map.enable(ws, consent=True, grid_degrees=5.0)
            self.assertIn("cleared", result["message"])
            self.assertEqual(mesh_health_map.status(ws)["cell_count"], 0)
            mesh_health_map.record_node(ws, lat=46.1, lon=-122.9)
            self.assertEqual(mesh_health_map.bulletin(ws)["cell_count"], 1)

            mesh_health_map.disable(ws)
            mesh_health_map.enable(ws, consent=True, grid_degrees=1.0)
            edge = mesh_health_map.record_node(ws, lat=90, lon=180)
            bulletin = mesh_health_map.bulletin(ws)
            self.assertEqual(edge["cell"], f"{bulletin['cells'][0]['cell']}")
            self.assertLessEqual(bulletin["cells"][0]["center_lat"], 90.0)
            self.assertLessEqual(bulletin["cells"][0]["center_lon"], 180.0)

            mesh_health_map.disable(ws)
            mesh_health_map.enable(ws, consent=True, grid_degrees=2.5)
            mesh_health_map.record_node(ws, lat=89.9, lon=179.9)
            self.assertEqual(mesh_health_map.bulletin(ws)["cell_count"], 1)

    def test_seed_vault_keeps_newest_test(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            seed_vault.add_lot(ws, "Beans", "beans", quantity=10, unit="packets")
            now = datetime(2026, 5, 1, tzinfo=timezone.utc)
            seed_vault.record_test(ws, "lot-1", germinated=9, tested=10, tested_on="2026-04-01", now=now)
            seed_vault.record_test(ws, "lot-1", germinated=1, tested=10, tested_on="2026-03-01", now=now)
            row = seed_vault.list_lots(ws, now=now)["lots"][0]
            self.assertEqual(row["germination_pct"], 90.0)
            self.assertEqual(row["status"], "ok")

    def test_wood_heat_keeps_newest_sweep(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            wood_heat.setup(
                ws, appliance="wood_stove", chimney="masonry", clearances_confirmed=True,
                co_alarm=True, smoke_alarm=True, now=NOW,
            )
            wood_heat.sweep(ws, "2026-06-01", "Sweep Co", now=NOW)
            older = wood_heat.sweep(ws, "2025-01-01", "Old Sweep", now=NOW)
            self.assertIn("newer sweep", older["message"])
            status = wood_heat.status(ws, now=NOW)
            self.assertEqual(status["sweep"]["last_swept_on"], "2026-06-01")

    def test_water_rules_ignores_check_for_other_topic(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            water_rules.plan(ws, "Example County", "rainwater_harvesting")
            now = datetime(2026, 6, 15, tzinfo=timezone.utc)
            water_rules.record_check(
                ws, "Water desk", "https://example.gov/water", "2026-06-01",
                notes="Checked well rules", topic="well_and_groundwater",
                confirmed_current=True, now=now,
            )
            wrong = water_rules.status(ws, now=now)
            self.assertFalse(wrong["ready_for_next_step"])
            self.assertIsNone(wrong["latest_check"])
            water_rules.record_check(
                ws, "Water desk", "https://example.gov/rain", "2026-06-01",
                notes="Checked rain rules", confirmed_current=True, now=now,
            )
            good = water_rules.status(ws, now=now)
            self.assertTrue(good["ready_for_next_step"])
            self.assertEqual(good["latest_check"]["topic"], "rainwater_harvesting")

    def test_neighborhood_watch_does_not_share_raw_names_or_camera_keys(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            neighborhood_watch.enable(ws, "North Ridge", consent=True)
            neighborhood_watch.ingest_alerts(
                ws,
                [
                    {"key": "Alice front door", "severity": "warning", "at": "2026-01-01T10:00:00Z"},
                    {"key": "bob-camera", "severity": "critical", "at": "2026-01-01T11:00:00Z"},
                    {"key": "motion", "severity": "info", "at": "2026-01-01T12:00:00Z"},
                ],
                now=datetime(2026, 1, 1, 13, tzinfo=timezone.utc),
            )
            bulletin = neighborhood_watch.build_bulletin(ws, now=datetime(2026, 1, 1, 14, tzinfo=timezone.utc))
            keys = {row["key"] for row in bulletin["patterns"]}
            self.assertIn("other-alert", keys)
            self.assertIn("motion", keys)
            raw = (ws / ".offgrid" / "round6" / "neighborhood_watch.json").read_text(encoding="utf-8")
            self.assertNotIn("alice", raw.lower())
            self.assertNotIn("front door", raw.lower())
            self.assertNotIn("camera", raw.lower())

    def test_unboxing_qr_write_failure_does_not_mark_step_ready(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            unboxing.start(ws, now=NOW)
            existing = ws / "existing.svg"
            existing.write_text("keep", encoding="utf-8")
            with self.assertRaises(ValueError):
                unboxing.qr(ws, base_url="http://192.168.1.50:8099/", output=existing, now=NOW)
            session = unboxing._state(ws)["session"]
            self.assertFalse(session["qr_generated"])
            self.assertEqual(existing.read_text(encoding="utf-8"), "keep")


class FuelProphetTests(unittest.TestCase):
    def test_refill_resets_burn_baseline(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            fuel_prophet.add_tank(ws, "Propane", fuel_type="propane", capacity=20, unit="lb", reserve_level=0)
            base = datetime(2026, 1, 1, tzinfo=timezone.utc)
            for day, level in enumerate([20, 18, 16, 14, 12, 10, 8]):
                fuel_prophet.record_reading(ws, "propane", level, at=(base + timedelta(days=day)).isoformat(), now=base)
            refill = fuel_prophet.record_reading(ws, "propane", 10, at=(base + timedelta(days=7)).isoformat(), now=base)
            self.assertTrue(refill["refill_detected"])
            fuel_prophet.record_reading(ws, "propane", 9, at=(base + timedelta(days=8)).isoformat(), now=base)
            tank = fuel_prophet.estimate(ws, "propane", now=base + timedelta(days=9))["tanks"][0]
            self.assertEqual(tank["intervals_used"], 1)
            self.assertAlmostEqual(tank["daily_burn"], 1.0, places=2)


class HistoryAndStateSafetyTests(unittest.TestCase):
    def test_blackout_radio_keeps_more_than_old_cap_and_unique_ids(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            blackout_radio.enable(ws, station_name="Ridge", consent=True)
            blackout_radio.add_item(ws, "roads", "Road 0", now=NOW)
            data = blackout_radio._load(ws)
            template = data["items"][0]
            data["items"] = [{**template, "id": f"item-{i}", "text": f"Road {i}"} for i in range(1, 105)]
            blackout_radio._save(ws, data)
            blackout_radio.add_item(ws, "roads", "Road 105", now=NOW)
            data = blackout_radio._load(ws)
            self.assertEqual(len(data["items"]), 105)
            ids = {item["id"] for item in data["items"]}
            self.assertEqual(len(ids), 105)

    def test_pest_response_keeps_more_than_old_cap(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            pest_id_response.identify(ws, ["wings", "bites"], where="yard", now=NOW)
            state = pest_id_response._state(ws)
            template = state["identifications"][0]
            state["identifications"] = [{**template, "id": f"pest-id-{i}"} for i in range(1, 55)]
            pest_id_response.common.save_state(ws, pest_id_response.FILENAME, state)
            pest_id_response.identify(ws, ["wings", "bites"], where="yard", now=NOW)
            self.assertEqual(len(pest_id_response._state(ws)["identifications"]), 55)

    def test_maintenance_history_not_truncated(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            maintenance_reminders.mark_done(ws, "battery-check", now=NOW)
            state = maintenance_reminders._load(ws)
            row = state["tasks"]["battery-check"]["history"][0]
            state["tasks"]["battery-check"]["history"] = [{**row} for _ in range(104)]
            maintenance_reminders._save(ws, state)
            maintenance_reminders.mark_done(ws, "battery-check", now=NOW)
            self.assertEqual(len(maintenance_reminders._load(ws)["tasks"]["battery-check"]["history"]), 105)

    def test_rainwater_assessments_not_truncated_and_solar_history_not_truncated(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            rainwater_quality.assess(ws, roof_material="metal", lab_verified=False, now=NOW)
            state = rainwater_quality._state(ws)
            template = state["assessments"][0]
            state["assessments"] = [{**template, "id": f"assessment-{i}"} for i in range(1, 205)]
            state["next_assessment"] = 205
            rainwater_quality.common.save_state(ws, rainwater_quality.FILENAME, state)
            rainwater_quality.assess(ws, roof_material="metal", lab_verified=False, now=NOW)
            self.assertEqual(len(rainwater_quality._state(ws)["assessments"]), 205)
            solar_panel_doctor.check(
                ws, rated_watts=200, measured_volts=18, measured_amps=9, sun="full",
                safety_ack=True, now=NOW,
            )
            state = solar_panel_doctor._state(ws)
            template = state["history"][0]
            state["history"] = [{**template, "id": f"check-{i}"} for i in range(1, 55)]
            state["next_id"] = 55
            solar_panel_doctor.common.save_state(ws, solar_panel_doctor.FILENAME, state)
            solar_panel_doctor.check(
                ws, rated_watts=200, measured_volts=18, measured_amps=9, sun="full",
                safety_ack=True, now=NOW,
            )
            self.assertEqual(len(solar_panel_doctor._state(ws)["history"]), 55)

    def test_vehicle_plans_and_neighborhood_buckets_not_truncated(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            vehicle_escape_coach.plan(ws, "flat_tire", safety_ack=True, now=NOW)
            state = vehicle_escape_coach._state(ws)
            template = state["plans"][0]
            state["plans"] = [{**template, "id": f"plan-{i}"} for i in range(1, 105)]
            state["next_plan"] = 105
            vehicle_escape_coach.common.save_state(ws, vehicle_escape_coach.FILENAME, state)
            vehicle_escape_coach.plan(ws, "flat_tire", safety_ack=True, now=NOW)
            self.assertEqual(len(vehicle_escape_coach._state(ws)["plans"]), 105)
            neighborhood_watch.enable(ws, "Area", consent=True)
            state = neighborhood_watch._load(ws)
            for i in range(405):
                bucket = f"2025-01-01T00:{i // 60:02d}:{i % 60:02d}Z"
                state["buckets"][f"{bucket}|motion|info"] = {
                    "bucket": bucket, "count": 1, "key": "motion", "severity": "info",
                }
            neighborhood_watch._save(ws, state)
            neighborhood_watch.ingest_alerts(
                ws, [{"key": "motion", "severity": "info", "at": NOW.isoformat()}], now=NOW
            )
            self.assertGreater(len(neighborhood_watch._load(ws)["buckets"]), 405)

    def test_guardian_history_not_truncated(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            other = datetime(2026, 1, 1, tzinfo=timezone.utc)
            base = datetime(2026, 2, 1, tzinfo=timezone.utc)
            river_watch.configure(ws, "Creek", "Mark", bankfull_cm=80, danger_cm=120)
            dust_storm_guardian.configure(ws, "Home")
            elder_fall_watch.configure(ws, "Pat", consent=True, now=other)
            river_watch.record(ws, 50, now=base)
            state = river_watch._state(ws)
            template = state["readings"][0]
            state["readings"] = [{**template, "id": f"reading-{i}"} for i in range(1, 505)]
            state["next_reading"] = 505
            river_watch.common.save_state(ws, river_watch.FILENAME, state)
            river_watch.record(ws, 50, now=base + timedelta(minutes=1))
            self.assertEqual(len(river_watch._state(ws)["readings"]), 505)

            dust_storm_guardian.record(ws, visibility_miles=5, now=base)
            state = dust_storm_guardian._state(ws)
            template = state["readings"][0]
            state["readings"] = [{**template, "id": f"reading-{i}"} for i in range(1, 505)]
            state["next_reading"] = 505
            dust_storm_guardian.common.save_state(ws, dust_storm_guardian.FILENAME, state)
            dust_storm_guardian.record(ws, visibility_miles=5, now=base + timedelta(minutes=1))
            self.assertEqual(len(dust_storm_guardian._state(ws)["readings"]), 505)

            elder_fall_watch.check_in(ws, now=base)
            state = elder_fall_watch._state(ws)
            template = state["checkins"][0]
            state["checkins"] = [{**template, "id": f"checkin-{i}"} for i in range(1, 505)]
            state["next_checkin"] = 505
            elder_fall_watch.common.save_state(ws, elder_fall_watch.FILENAME, state)
            elder_fall_watch.check_in(ws, now=base + timedelta(minutes=1))
            self.assertEqual(len(elder_fall_watch._state(ws)["checkins"]), 505)

    def test_common_state_loaders_raise_and_preserve_corrupt_json(self):
        cases = [
            (round6_common, round6_common.Round6Error),
            (round10_common, round10_common.Round10Error),
            (round12_common, round12_common.Round12Error),
            (round14_common, round14_common.Round14Error),
            (round15_common, round15_common.Round15Error),
            (round16_common, round16_common.Round16Error),
        ]
        for module, error in cases:
            with self.subTest(module=module.__name__), tempfile.TemporaryDirectory() as temp:
                path = module.state_path(temp, "audit.json")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("{broken", encoding="utf-8")
                with self.assertRaises(error) as caught:
                    module.load_state(temp, "audit.json", lambda: {})
                self.assertIn("left unchanged", str(caught.exception))
                self.assertEqual(path.read_text(encoding="utf-8"), "{broken")


class MediumFixTests(unittest.TestCase):
    def test_demo_environment_removes_auth_and_proxy_vars(self):
        with tempfile.TemporaryDirectory() as temp:
            env = demo_mode.demo_environment(
                temp,
                base_env={
                    "RV_HUB_TOKEN": "tok",
                    "RV_HUB_PIN": "1234",
                    "RV_HUB_PUBLIC_ORIGIN": "https://example.test",
                    "RV_HUB_TRUST_PROXY": "1",
                    "KEEP": "yes",
                },
            )
            for key in ("RV_HUB_TOKEN", "RV_HUB_PIN", "RV_HUB_PUBLIC_ORIGIN", "RV_HUB_TRUST_PROXY"):
                self.assertNotIn(key, env)
            self.assertEqual(env["KEEP"], "yes")

    def test_demo_mode_checks_node_version(self):
        with tempfile.TemporaryDirectory() as temp:
            lines = []
            with patch("offgrid.demo_mode._node_version", return_value=(20, 9)):
                code = demo_mode.run_demo_mode(
                    temp, open_browser=False, node_binary="node", out=lines.append
                )
            self.assertEqual(code, 1)
            self.assertIn("20.10", "\n".join(lines))

    def test_meshtastic_cli_public_channel_does_not_need_key(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = str(Path(temp).resolve())
            code, out = run_cli(
                "meshtastic", "setup-channel", "--channel-name", "LongFast",
                "--public-longfast", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            self.assertIn("PUBLIC", out)
            self.assertIn("Public LongFast allowed: yes", out)
            self.assertIn("public channel", out.lower())
            self.assertNotIn("private, local", out)
            code, out = run_cli(
                "meshtastic", "setup-channel", "--channel-name", "LongFast", "--json",
                "--workspace", ws,
            )
            self.assertEqual(code, 1, out)
            self.assertIn("public", out.lower())
            code, out = run_cli(
                "meshtastic", "setup-channel", "--channel-name", "alerts", "--workspace", ws,
            )
            self.assertEqual(code, 2, out)
            self.assertIn("key file", out.lower())

    def test_manifest_path_traversal_and_doctor_bag_state_dir(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ws = root / "ws"
            ws.mkdir()
            bag = root / "bag"
            doctor_bag.build_bag(ws, bag)
            manifest_path = bag / "manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertNotIn("state_dir", manifest)
            outside = root / "outside.txt"
            outside.write_text("outside secret", encoding="utf-8")
            digest = hashlib.sha256(outside.read_bytes()).hexdigest()
            manifest["files"]["../outside.txt"] = {"size": outside.stat().st_size, "sha256": digest}
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            report = doctor_bag.verify_bag(bag)
            self.assertFalse(report["ok"])
            self.assertIn("../outside.txt", report["unsafe"])

            export = root / "export"
            export.mkdir()
            (export / "manifest.json").write_text(
                json.dumps(
                    {
                        "schema": "offgrid.export/1",
                        "files": [{"path": "../outside.txt", "size": outside.stat().st_size, "sha256": digest}],
                    }
                ),
                encoding="utf-8",
            )
            result = data_export.verify_export(export)
            self.assertFalse(result["ok"])
            self.assertIn("../outside.txt", result["unsafe"])

    def test_setup_page_guards_live_status_text_updates(self):
        web = Path("offgrid/web")
        setup_js = (web / "setup.js").read_text(encoding="utf-8")
        setup_html = (web / "setup.html").read_text(encoding="utf-8")
        setup_css = (web / "setup.css").read_text(encoding="utf-8")
        self.assertIn("function setTextIfChanged", setup_js)
        self.assertIn("if (node.textContent !== text) node.textContent = text;", setup_js)
        for node in ("statusTitle", "statusText", "protectionStatus", "install", "progressLabel"):
            self.assertRegex(setup_js, rf"setTextIfChanged\(\s*{node}\b")
        for node in ("statusTitle", "statusText", "protectionStatus", "install", "progressLabel"):
            self.assertNotRegex(setup_js, rf"\b{node}\.textContent\s*=")
        protection_tag = setup_html.split('id="protection-status"', 1)[1].split(">", 1)[0]
        self.assertNotIn("aria-live", protection_tag)
        self.assertIn(".protection-status", setup_css)
        self.assertIn(".is-protected", setup_css)

    def test_update_metadata_fetch_uses_https_opener(self):
        calls = []

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self, size):
                return b"{}"

        class FakeOpener:
            def open(self, request, timeout=None):
                calls.append((request.full_url, timeout))
                return FakeResponse()

        with patch.object(update_manager, "_https_opener", return_value=FakeOpener()):
            data = update_manager._default_fetch("https://example.test/release.json", 10, 2.0)
        self.assertEqual(data, b"{}")
        self.assertEqual(calls, [("https://example.test/release.json", 2.0)])

    def test_update_rejects_plain_http(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(update_manager.UpdateError) as caught:
                update_manager.download_update(Path(temp), source="http://example.test/release")
            self.assertIn("https", str(caught.exception))
            with self.assertRaises(update_manager.UpdateError):
                update_manager._default_fetch("http://127.0.0.1:1/meta", 100, 1.0)

    def test_update_artifact_download_refuses_non_https_redirect(self):
        class RedirectHandler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                self.send_response(302)
                self.send_header("Location", "http://127.0.0.1:1/artifact.zip")
                self.end_headers()

            def log_message(self, *args):
                return

        server = OffGridHTTPServer(("127.0.0.1", 0), RedirectHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_address[1]}/artifact.zip"
            with self.assertRaises(urllib.error.URLError) as caught:
                update_manager._https_opener().open(url, timeout=5)
            self.assertIn("non-https", str(caught.exception))
            with tempfile.TemporaryDirectory() as temp:
                destination = Path(temp) / "artifact.zip"
                with self.assertRaises(downloads.DownloadError):
                    downloads.download(
                        url, destination, attempts=1,
                        opener=update_manager._https_opener(),
                    )
                self.assertFalse(destination.exists())
        finally:
            server.shutdown()
            server.server_close()

    def test_legacy_export_folder_is_private_on_posix(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ws = root / "ws"
            ws.mkdir()
            legacy_mode.configure(
                ws, owner_name="Sam", helper_contact="Pat", data_recipient="Pat",
                backup_location="safe", phrase_location="sealed", owner_confirmed=True,
            )
            target = root / "handover"
            legacy_mode.export_handover(ws, target, trusted=True, owner_confirmed=True)
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(target.stat().st_mode) & 0o077, 0)
                for name in ("HANDOVER.md", "handover.json", "stories.md", "README.txt"):
                    self.assertEqual(stat.S_IMODE((target / name).stat().st_mode) & 0o077, 0)

    def test_first_run_protected_wording_does_not_claim_all_cloud_off(self):
        status = first_run.plain_status(
            Config(), servers=[("http://127.0.0.1:8080/v1", ["qwen2.5-coder-0.5b"])]
        )
        self.assertNotIn("sends nothing to the cloud", status["detail"])
        self.assertIn("Optional online features", status["detail"])

    def test_cli_polish_and_json_outputs(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = str(Path(temp).resolve())
            code, out = run_cli("alerts", "add-recipient", "Alex", "--channels", "in_app,meshtastic", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("config", json.loads(out))
            code, out = run_cli("alerts", "quiet-hours", "--start", "22:00", "--end", "07:00", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("summary", json.loads(out))
            code, out = run_cli("data-safety", "backup", "--workspace", ws)
            self.assertEqual(code, 2, out)
            self.assertIn("Give a backup file", out)
            code, out = run_cli("data-safety", "backup", str(Path(ws) / "b.bin"), "--keep", "--workspace", ws)
            self.assertEqual(code, 2, out)
            self.assertIn("--keep", out)
            code, out = run_cli("sensor-wiring", "check", "temperature", "--workspace", ws)
            self.assertEqual(code, 2, out)
            self.assertIn("No reading was checked", out)

            code, out = run_cli(
                "seed-stories", "add", "Cherokee Purple", "Tomato", "--source", "Friend", "--workspace", ws
            )
            self.assertEqual(code, 0, out)
            code, out = run_cli(
                "seed-stories", "story", "cherokee-purple", "--title", "Drought year",
                "--body", "One plant lived and she saved its seed.", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            self.assertIn("Drought year", out)

    def test_docs_counts_and_links_have_no_stale_claims(self):
        self.assertEqual(len(safety_cards.SAFETY_CARDS), 39)
        readme = Path("README.md").read_text(encoding="utf-8")
        self.assertIn("39 cards", readme)
        self.assertNotIn("20 cards total", readme)
        self.assertNotIn("no round 8 or 9", readme)
        self.assertEqual(readme.count("[docs/ROUND_THREE.md](docs/ROUND_THREE.md)"), 1)
        self.assertEqual(readme.count("[docs/DEMO_MODE.md](docs/DEMO_MODE.md)"), 1)
        related = readme.split("### Related tools with separate local state", 1)[1].split("\n### ", 1)[0]
        for command in ("offgrid blackout", "offgrid power", "offgrid angel", "offgrid overwatch"):
            self.assertIn(command, related)
        self.assertNotIn("field-angel", related)
        self.assertNotIn("field-overwatch", related)
        self.assertNotIn("Field blackout tools", related)
        changelog = Path("CHANGELOG.md").read_text(encoding="utf-8")
        for bad in ("34 total", "31 total", "24 total", "20 total", "19 total"):
            self.assertNotIn(bad, changelog)


if __name__ == "__main__":
    unittest.main()
