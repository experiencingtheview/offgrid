"""Unit tests for the ten round four local-first tools."""

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from offgrid import (
    barter_board,
    caregiver_checkin,
    fire_ready_checklist,
    pantry_brain,
    quiet_guardian,
    rig_clearance_scout,
    round4_common,
    salvage_passport,
    second_life_battery,
    solar_load_shed,
    water_quality_log,
)

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)


def _ws(temp):
    return Path(temp)


class CommonStateTests(unittest.TestCase):
    def test_corrupt_state_raises_plain_error_and_stays_unchanged(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            path = ws / ".offgrid" / "round4" / "salvage_passports.json"
            path.parent.mkdir(parents=True)
            broken = "{not json"
            path.write_text(broken, encoding="utf-8")
            with self.assertRaises(salvage_passport.SalvageError) as caught:
                salvage_passport.status(ws)
            self.assertIn("left unchanged", str(caught.exception))
            self.assertEqual(path.read_text(encoding="utf-8"), broken)
            path.write_text("[]\n", encoding="utf-8")
            with self.assertRaises(round4_common.Round4Error):
                round4_common.load_state(ws, "salvage_passports.json", lambda: {})

    def test_new_card_refuses_overwrite_and_keeps_original(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            salvage_passport.add_item(ws, "Ladder", source="Curbside", intended_use="Shop", hazards="none", now=NOW)
            out = ws / "passport.md"
            first = salvage_passport.write_card(ws, "item-1", out)
            original = out.read_text(encoding="utf-8")
            self.assertIn("STOP AND GET HELP", original)
            self.assertTrue(Path(first["output"]).is_file())
            with self.assertRaises(salvage_passport.SalvageError) as caught:
                salvage_passport.write_card(ws, "item-1", out)
            self.assertIn("refusing to overwrite", str(caught.exception))
            self.assertEqual(out.read_text(encoding="utf-8"), original)

    def test_private_state_lives_under_round4_only(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            pantry_brain.set_household(ws, 2, now=NOW)
            state_files = [p.relative_to(ws).as_posix() for p in ws.rglob("*.json")]
            self.assertIn(".offgrid/round4/pantry_brain.json", state_files)
            self.assertFalse((ws / ".offgrid" / "round16").exists())


class SalvagePassportTests(unittest.TestCase):
    def test_default_hazard_is_unknown_and_not_ready(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            result = salvage_passport.add_item(ws, "Pump", source="Barn", intended_use="Water", now=NOW)
            self.assertEqual(result["item"]["hazards"], ["unknown"])
            detail = salvage_passport.show(ws, "item-1")
            self.assertEqual(detail["verdict"], "DO_NOT_USE")
            self.assertTrue(any("unknown" in reason.lower() for reason in detail["stop_reasons"]))

    def test_checks_and_qualified_gate(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            salvage_passport.add_item(ws, "Bench grinder", source="Barn", intended_use="Shop", hazards="electrical,rotating", now=NOW)
            salvage_passport.record_check(ws, "item-1", "visual", "pass", performed_by="Sam", on="2026-12-20", now=NOW)
            salvage_passport.record_check(ws, "item-1", "function", "pass", performed_by="Sam", on="2026-12-20", now=NOW)
            salvage_passport.record_check(ws, "item-1", "safety", "pass", performed_by="Sam", on="2026-12-20", now=NOW)
            self.assertEqual(salvage_passport.show(ws, "item-1")["verdict"], "DO_NOT_USE")
            salvage_passport.record_check(ws, "item-1", "safety", "pass", performed_by="A. Electric", qualified=True, on="2026-12-21", now=NOW)
            detail = salvage_passport.show(ws, "item-1")
            self.assertEqual(detail["verdict"], "READY")
            self.assertIn("not a safety certification", detail["headline"].lower())
            salvage_passport.record_check(ws, "item-1", "leak", "fail", performed_by="Sam", on="2026-12-22", now=NOW)
            self.assertEqual(salvage_passport.show(ws, "item-1")["verdict"], "DO_NOT_USE")

    def test_low_risk_needs_three_passes_not_qualified(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            salvage_passport.add_item(ws, "Shelf", source="Barn", intended_use="Storage", hazards="sharp", now=NOW)
            self.assertEqual(salvage_passport.show(ws, "item-1")["verdict"], "INSPECT")
            for check in ("visual", "function", "safety"):
                salvage_passport.record_check(ws, "item-1", check, "pass", performed_by="Sam", on="2026-12-20", now=NOW)
            self.assertEqual(salvage_passport.show(ws, "item-1")["verdict"], "READY")
            card = salvage_passport.build_card(ws, "item-1")
            self.assertIn("STOP AND GET HELP", card["markdown"])
            self.assertIn("Sources", card["markdown"])

    def test_validation_errors(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            with self.assertRaises(salvage_passport.SalvageError):
                salvage_passport.add_item(ws, "Item", source="", intended_use="Use")
            with self.assertRaises(salvage_passport.SalvageError):
                salvage_passport.add_item(ws, "Item", source="Barn", intended_use="Use", hazards="none,sharp")
            with self.assertRaises(salvage_passport.SalvageError):
                salvage_passport.add_item(ws, "Item", source="Barn", intended_use="Use", hazards="bogus")
            salvage_passport.add_item(ws, "Item", source="Barn", intended_use="Use", hazards="none", now=NOW)
            with self.assertRaises(salvage_passport.SalvageError):
                salvage_passport.record_check(ws, "item-1", "visual", "meh", performed_by="Sam")
            with self.assertRaises(salvage_passport.SalvageError):
                salvage_passport.record_check(ws, "item-1", "visual", "pass", performed_by="")
            with self.assertRaises(salvage_passport.SalvageError):
                salvage_passport.record_check(ws, "item-1", "visual", "pass", performed_by="Sam", on="2027-01-01", now=NOW)
            with self.assertRaises(salvage_passport.SalvageError):
                salvage_passport.show(ws, "item-9")


class ConsentLifecycleTests(unittest.TestCase):
    def test_reconsent_refreshes_time_and_keeps_events_for_three_consent_tools(self):
        first = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
        second = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
        third = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            caregiver_checkin.start(ws, "Ruth", consent=True, now=first)
            caregiver_checkin.revoke(ws, now=second)
            caregiver_checkin.start(ws, "Ruth", consent=True, now=third)
            report = caregiver_checkin.status_report(ws, now=third)
            self.assertEqual(report["consent_at"], "2026-12-22T12:00:00Z")
            self.assertEqual(report["revoked_at"], "")
            self.assertEqual([row["event"] for row in report["consent_events"]], ["enabled", "revoked", "enabled"])
            self.assertEqual(report["consent_events"][1]["at"], "2026-12-21T12:00:00Z")

            quiet_guardian.start(ws, consent=True, now=first)
            quiet_guardian.revoke(ws, now=second)
            quiet_guardian.start(ws, consent=True, now=third)
            report = quiet_guardian.status_report(ws, now=third)
            self.assertEqual(report["consent_at"], "2026-12-22T12:00:00Z")
            self.assertEqual(report["revoked_at"], "")
            self.assertEqual([row["event"] for row in report["consent_events"]], ["enabled", "revoked", "enabled"])

            barter_board.start(ws, "Board", consent=True, now=first)
            barter_board.revoke(ws, now=second)
            barter_board.start(ws, "Board", consent=True, now=third)
            report = barter_board.status_report(ws, now=third)
            self.assertEqual(report["consent_at"], "2026-12-22T12:00:00Z")
            self.assertEqual(report["revoked_at"], "")
            self.assertEqual([row["event"] for row in report["consent_events"]], ["enabled", "revoked", "enabled"])
            self.assertEqual(report["consent_events"][1]["at"], "2026-12-21T12:00:00Z")

            # Revoking again must not erase the earlier events.
            barter_board.revoke(ws, now=datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc))
            report = barter_board.status_report(ws, now=third)
            self.assertEqual(len(report["consent_events"]), 4)
            self.assertEqual(report["revoked_at"], "2026-12-23T12:00:00Z")


class BatteryGraderTests(unittest.TestCase):
    def test_capacity_grades_and_worn_cap(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            base = dict(label="House", chemistry="agm", nominal_v=12, rated_ah=100, rested_v=12.7, measured_on="2026-12-20", now=NOW)
            self.assertEqual(second_life_battery.grade_battery(ws, measured_ah=82, **base)["verdict"], "GRADE_A")
            worn = second_life_battery.grade_battery(ws, measured_ah=85, condition="worn", **base)
            self.assertEqual(worn["verdict"], "GRADE_B")
            self.assertEqual(worn["record"]["capacity_pct"], 85.0)
            self.assertTrue(any("capped at B" in item for item in worn["cautions"]))
            self.assertEqual(second_life_battery.grade_battery(ws, measured_ah=75, **base)["verdict"], "GRADE_B")
            edge = second_life_battery.grade_battery(ws, measured_ah=79.96, **base)
            self.assertEqual(edge["verdict"], "GRADE_B")
            self.assertEqual(edge["capacity_pct"], 79.96)
            self.assertEqual(second_life_battery.grade_battery(ws, measured_ah=65, **base)["verdict"], "GRADE_C")
            retire = second_life_battery.grade_battery(ws, measured_ah=50, **base)
            self.assertEqual(retire["verdict"], "RETIRE")
            self.assertTrue(retire["stop_reasons"])
            self.assertEqual(second_life_battery.grade_battery(ws, **base)["verdict"], "INSPECT")

    def test_damage_and_voltage_stop_lines(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            base = dict(label="Pack", chemistry="lifepo4", nominal_v=12.8, rated_ah=100, measured_ah=90, measured_on="2026-12-20", now=NOW)
            for condition in ("swollen", "leaking", "damaged"):
                result = second_life_battery.grade_battery(ws, condition=condition, rested_v=13.1, **base)
                self.assertEqual(result["verdict"], "DO_NOT_USE")
                self.assertTrue(any("Do not use or charge" in item for item in result["stop_reasons"]))
            low = second_life_battery.grade_battery(ws, condition="good", rested_v=5.0, **base)
            self.assertEqual(low["verdict"], "DO_NOT_USE")
            self.assertIn("STOP AND GET HELP", "\n".join(second_life_battery.format_grade(low)))
            history = second_life_battery.history(ws)
            self.assertEqual(history["count"], 4)
            shown = second_life_battery.show(ws, "battery-1")
            self.assertEqual(shown["record"]["condition"], "swollen")
            self.assertTrue(shown["stop_reasons"])
            shown_text = "\n".join(second_life_battery.format_grade(shown))
            self.assertIn("Do not use or charge", shown_text)
            self.assertIn("STOP AND GET HELP", shown_text)
            self.assertIn("STOP AND GET HELP", "\n".join(second_life_battery.format_history(history)))

    def test_validation_errors(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            base = dict(label="Pack", chemistry="agm", nominal_v=12, rated_ah=100, measured_ah=80)
            with self.assertRaises(second_life_battery.BatteryError):
                second_life_battery.grade_battery(ws, **{**base, "chemistry": "mystery"})
            with self.assertRaises(second_life_battery.BatteryError):
                second_life_battery.grade_battery(ws, **{**base, "condition": "ok"})
            with self.assertRaises(second_life_battery.BatteryError):
                second_life_battery.grade_battery(ws, **{**base, "measured_on": "2027-01-01"}, now=NOW)
            with self.assertRaises(second_life_battery.BatteryError):
                second_life_battery.grade_battery(ws, **{**base, "rated_ah": 0})
            with self.assertRaises(second_life_battery.BatteryError):
                second_life_battery.show(ws, "battery-99")


class RigClearanceTests(unittest.TestCase):
    def test_clear_caution_and_stop(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            rig_clearance_scout.set_rig(ws, height_ft=11.5, width_ft=8.5, weight_lb=14000, margin_in=6, now=NOW)
            rig_clearance_scout.add_obstacle(ws, "Route 9 bridge", "Mile 12", height_ft=12.5, width_ft=9, weight_lb=20000, source="sign", checked_on="2026-12-20", now=NOW)
            report = rig_clearance_scout.check(ws)
            self.assertEqual(report["verdict"], "CLEAR")
            self.assertIn("get out and look", "\n".join(rig_clearance_scout.format_check(report)).lower())
            rig_clearance_scout.add_obstacle(ws, "Low bridge", "Mile 20", height_ft=11.8, source="sign", checked_on="2026-12-20", now=NOW)
            report = rig_clearance_scout.check(ws, route="low")
            self.assertEqual(report["verdict"], "STOP")
            self.assertTrue(any("exceeds the 11.8 ft" in item for item in report["stop_reasons"]))
            self.assertIn("STOP AND GET HELP", "\n".join(rig_clearance_scout.format_check(report)))
            rig_clearance_scout.add_obstacle(ws, "Narrow lane", "Mile 30", width_ft=10, source="measured", checked_on="2026-12-20", now=NOW)
            report = rig_clearance_scout.check(ws, route="narrow")
            self.assertEqual(report["verdict"], "CAUTION")
            self.assertTrue(any("Weight limit was not recorded" in item for item in report["cautions"]))
            rig_clearance_scout.add_obstacle(ws, "Old bridge", "Mile 40", weight_lb=10000, source="sign", checked_on="2026-12-20", now=NOW)
            self.assertEqual(rig_clearance_scout.check(ws, route="old")["verdict"], "STOP")

    def test_validation_errors_and_status(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            with self.assertRaises(rig_clearance_scout.RigError):
                rig_clearance_scout.check(ws)
            rig_clearance_scout.set_rig(ws, height_ft=10, width_ft=8, weight_lb=9000, now=NOW)
            with self.assertRaises(rig_clearance_scout.RigError):
                rig_clearance_scout.check(ws)
            with self.assertRaises(rig_clearance_scout.RigError):
                rig_clearance_scout.add_obstacle(ws, "Bridge", "Mile 1", source="sign", checked_on="2026-12-20", now=NOW)
            with self.assertRaises(rig_clearance_scout.RigError):
                rig_clearance_scout.add_obstacle(ws, "Bridge", "Mile 1", height_ft=12, source="", checked_on="2026-12-20", now=NOW)
            with self.assertRaises(rig_clearance_scout.RigError):
                rig_clearance_scout.add_obstacle(ws, "Bridge", "Mile 1", height_ft=12, source="sign", checked_on="2027-01-01", now=NOW)
            rig_clearance_scout.add_obstacle(ws, "Bridge", "Mile 1", height_ft=12, source="sign", checked_on="2026-12-20", now=NOW)
            with self.assertRaises(rig_clearance_scout.RigError):
                rig_clearance_scout.check(ws, route="does-not-exist")
            status = rig_clearance_scout.status(ws)
            self.assertTrue(status["rig_set"])
            self.assertEqual(status["obstacle_count"], 1)


class CaregiverCheckinTests(unittest.TestCase):
    def test_consent_due_ok_help_and_overdue(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            with self.assertRaises(caregiver_checkin.CaregiverError):
                caregiver_checkin.start(ws, "Ruth", consent=False, now=NOW)
            caregiver_checkin.start(ws, "Ruth", consent=True, interval_hours=24, window_hours=2, now=NOW)
            report = caregiver_checkin.status_report(ws, now=NOW)
            self.assertEqual(report["state"], "DUE")
            self.assertFalse(report["redacted"])
            self.assertTrue(report["stop_reasons"])
            caregiver_checkin.set_contact(ws, "Pat", "555-0100", now=NOW)
            caregiver_checkin.log_checkin(ws, "ok", note="Phone call", at="2026-12-28T10:00:00", now=NOW)
            report = caregiver_checkin.status_report(ws, now=NOW)
            self.assertEqual(report["state"], "OK")
            self.assertEqual(report["next_due_at"], "2026-12-29T10:00:00Z")
            self.assertEqual(report["contact"]["name"], "Pat")
            overdue_now = datetime(2026, 12, 29, 15, 0, tzinfo=timezone.utc)
            report = caregiver_checkin.status_report(ws, now=overdue_now)
            self.assertEqual(report["state"], "OVERDUE")
            self.assertTrue(any("overdue" in item.lower() for item in report["stop_reasons"]))
            caregiver_checkin.log_checkin(ws, "needs_help", note="Fell", at="2026-12-28T11:00:00", now=NOW)
            report = caregiver_checkin.status_report(ws, now=NOW)
            self.assertEqual(report["state"], "NEEDS_HELP")
            self.assertTrue(any("emergency number" in item for item in report["stop_reasons"]))
            caregiver_checkin.log_checkin(ws, "no_answer", at="2026-12-28T11:30:00", now=NOW)
            self.assertEqual(caregiver_checkin.status_report(ws, now=NOW)["state"], "NO_ANSWER")
            self.assertIn("STOP AND GET HELP", "\n".join(caregiver_checkin.format_status(caregiver_checkin.status_report(ws, now=NOW))))

    def test_revoke_hides_details_blocks_actions_and_keeps_records(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            caregiver_checkin.start(ws, "Ruth", consent=True, now=NOW)
            caregiver_checkin.set_contact(ws, "Pat", "555-0100", now=NOW)
            caregiver_checkin.log_checkin(ws, "ok", note="Private health detail", at="2026-12-28T10:00:00", now=NOW)
            card_path = ws / "card.md"
            caregiver_checkin.write_card(ws, card_path, now=NOW)
            with self.assertRaises(caregiver_checkin.CaregiverError):
                caregiver_checkin.write_card(ws, card_path, now=NOW)
            caregiver_checkin.revoke(ws, now=NOW)
            report = caregiver_checkin.status_report(ws, now=NOW)
            self.assertEqual(report["state"], "REVOKED")
            self.assertTrue(report["redacted"])
            dumped = json.dumps(report)
            for secret in ("Ruth", "Pat", "555-0100", "Private health detail"):
                self.assertNotIn(secret, dumped)
            with self.assertRaises(caregiver_checkin.CaregiverError):
                caregiver_checkin.log_checkin(ws, "ok", now=NOW)
            with self.assertRaises(caregiver_checkin.CaregiverError):
                caregiver_checkin.current(ws)
            with self.assertRaises(caregiver_checkin.CaregiverError):
                caregiver_checkin.write_card(ws, ws / "second.md", now=NOW)
            state = json.loads((ws / ".offgrid" / "round4" / "caregiver_checkin.json").read_text(encoding="utf-8"))
            self.assertEqual(len(state["checkins"]), 1)
            caregiver_checkin.start(ws, "Ruth", consent=True, now=NOW)
            self.assertEqual(caregiver_checkin.status_report(ws, now=NOW)["checkin_count"], 1)

    def test_validation_errors(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            with self.assertRaises(caregiver_checkin.CaregiverError):
                caregiver_checkin.log_checkin(ws, "ok", now=NOW)
            with self.assertRaises(caregiver_checkin.CaregiverError):
                caregiver_checkin.start(ws, "Ruth", consent=True, interval_hours=2, window_hours=5, now=NOW)
            with self.assertRaises(caregiver_checkin.CaregiverError):
                caregiver_checkin.log_checkin(ws, "fine", now=NOW)
            with self.assertRaises(caregiver_checkin.CaregiverError):
                caregiver_checkin.log_checkin(ws, "ok", at="2026-12-29T10:00:00", now=NOW)
            with self.assertRaises(caregiver_checkin.CaregiverError):
                caregiver_checkin.set_contact(ws, "", "555", now=NOW)

    def test_non_utc_now_is_stored_as_utc(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            plus_two = timezone(timedelta(hours=2))
            local_noon = datetime(2026, 12, 28, 12, 0, tzinfo=plus_two)
            caregiver_checkin.start(ws, "Ruth", consent=True, now=local_noon)
            row = caregiver_checkin.log_checkin(ws, "ok", now=local_noon)["checkin"]
            self.assertEqual(row["at"], "2026-12-28T10:00:00Z")
            self.assertEqual(caregiver_checkin.status_report(ws, now=local_noon)["state"], "OK")


class SolarLoadShedTests(unittest.TestCase):
    def test_surplus_battery_covered_shed_and_critical(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            solar_load_shed.add_load(ws, "Fridge", watts=60, hours_per_day=8, priority="critical", now=NOW)
            surplus = solar_load_shed.plan(ws, battery_wh=4000, soc_pct=80, reserve_soc_pct=30, solar_w=600, sun_hours=4)
            self.assertEqual(surplus["verdict"], "SURPLUS")
            self.assertEqual(surplus["solar_estimate_wh"], 2400.0)
            solar_load_shed.add_load(ws, "Freezer", watts=80, hours_per_day=6, priority="normal", now=NOW)
            solar_load_shed.add_load(ws, "Water heater", watts=1200, hours_per_day=1, priority="optional", now=NOW)
            covered = solar_load_shed.plan(ws, battery_wh=4000, soc_pct=80, reserve_soc_pct=30, solar_w=300, sun_hours=4)
            # daily 2160, solar 1200, usable 2000: shortfall 960 is covered by battery for one day.
            self.assertEqual(covered["verdict"], "BATTERY_COVERED")
            shed = solar_load_shed.plan(ws, battery_wh=4000, soc_pct=80, reserve_soc_pct=30, solar_w=0, sun_hours=0)
            self.assertEqual(shed["verdict"], "SHED")
            self.assertEqual([row["name"] for row in shed["shed_order"]], ["Water heater"])
            self.assertTrue(any(row["priority"] == "critical" for row in shed["keep"]))
            self.assertIn("STOP AND GET HELP", "\n".join(solar_load_shed.format_plan(shed)))
            # Add a big normal load so shedding all optional and normal still leaves a gap.
            solar_load_shed.add_load(ws, "Pump", watts=1000, hours_per_day=4, priority="normal", now=NOW)
            critical = solar_load_shed.plan(ws, battery_wh=400, soc_pct=100, reserve_soc_pct=0, solar_w=0, sun_hours=0)
            self.assertEqual(critical["verdict"], "CRITICAL")
            self.assertNotIn("critical", [row["priority"] for row in critical["shed_order"]])
            self.assertTrue(any("gap" in item.lower() for item in critical["stop_reasons"]))

    def test_below_reserve_stop_and_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            with self.assertRaises(solar_load_shed.SolarError):
                solar_load_shed.plan(ws, battery_wh=1000, soc_pct=80, reserve_soc_pct=30, solar_w=100, sun_hours=4)
            with self.assertRaises(solar_load_shed.SolarError):
                solar_load_shed.add_load(ws, "Load", watts=10, hours_per_day=2, priority="bogus")
            with self.assertRaises(solar_load_shed.SolarError):
                solar_load_shed.add_load(ws, "Load", watts=0, hours_per_day=2)
            solar_load_shed.add_load(ws, "Fridge", watts=60, hours_per_day=8, priority="critical", now=NOW)
            stop = solar_load_shed.plan(ws, battery_wh=4000, soc_pct=20, reserve_soc_pct=30, solar_w=600, sun_hours=4)
            self.assertEqual(stop["verdict"], "STOP")
            self.assertTrue(stop["stop_reasons"])


class WaterQualityTests(unittest.TestCase):
    def test_in_range_stop_and_review(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            good = water_quality_log.record(ws, "Rain barrel", ph=7.2, turbidity=0.8, chlorine=0.4, bacteria="absent", on="2026-12-20", now=NOW)
            self.assertEqual(good["verdict"], "IN_RANGE")
            self.assertIn("does not prove water is safe", good["headline"].lower())
            bad = water_quality_log.record(ws, "Well", ph=7.0, bacteria="present", on="2026-12-20", now=NOW)
            self.assertEqual(bad["verdict"], "STOP")
            self.assertIn("DO NOT DRINK", bad["headline"])
            self.assertTrue(any("health department" in item for item in bad["stop_reasons"]))
            review = water_quality_log.record(ws, "Cistern", ph=6.0, turbidity=2.0, chlorine=5.0, on="2026-12-20", now=NOW)
            self.assertEqual(review["verdict"], "REVIEW")
            self.assertEqual(len(review["cautions"]), 4)
            report = water_quality_log.status(ws)
            self.assertEqual(report["reading_count"], 3)
            self.assertEqual(report["stop_sources"], ["Well"])
            self.assertTrue(any("Well" in line for line in water_quality_log.format_status(report)))
            self.assertEqual(water_quality_log.history(ws, source="rain")["count"], 1)

    def test_validation_errors(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            with self.assertRaises(water_quality_log.WaterError):
                water_quality_log.record(ws, "Rain", now=NOW)
            with self.assertRaises(water_quality_log.WaterError):
                water_quality_log.record(ws, "Rain", bacteria="maybe")
            with self.assertRaises(water_quality_log.WaterError):
                water_quality_log.record(ws, "Rain", ph=7, on="2027-01-01", now=NOW)
            with self.assertRaises(water_quality_log.WaterError):
                water_quality_log.record(ws, "Rain", ph=15)


class PantryBrainTests(unittest.TestCase):
    def test_rotation_plan_use_keeps_zero_and_water_math(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            with self.assertRaises(pantry_brain.PantryBrainError):
                pantry_brain.set_household(ws, 0, now=NOW)
            pantry_brain.set_household(ws, 2, pets=1, now=NOW)
            pantry_brain.add_item(ws, "Stored water", 12, "gallons", category="water", now=NOW)
            pantry_brain.add_item(ws, "Rice", 5, "lb", best_by="2026-12-01", target=4, now=NOW)
            report = pantry_brain.status(ws, now=NOW)
            self.assertEqual(report["verdict"], "CAUTION")
            self.assertEqual(report["water"]["days"], 4.0)
            self.assertEqual(report["use_first"], "pantry-2")
            self.assertTrue(any("past best-by" in item for item in report["expired"]))
            self.assertEqual(pantry_brain.use_item(ws, "pantry-2", 1, now=NOW)["item"]["quantity"], 4.0)
            pantry_brain.use_item(ws, "pantry-2", 4, now=NOW)
            state = json.loads((ws / ".offgrid" / "round4" / "pantry_brain.json").read_text(encoding="utf-8"))
            self.assertEqual(len(state["items"]), 2)
            self.assertEqual(state["items"][1]["quantity"], 0.0)
            with self.assertRaises(pantry_brain.PantryBrainError):
                pantry_brain.use_item(ws, "pantry-2", 1, now=NOW)
            # Drop stored water below 3 days for 3 people and pets.
            pantry_brain.use_item(ws, "pantry-1", 3, now=NOW)
            pantry_brain.set_household(ws, 4, now=NOW)
            report = pantry_brain.status(ws, now=NOW)
            self.assertEqual(report["verdict"], "NOT_READY")
            self.assertTrue(any("below the 3-day" in item for item in report["stop_reasons"]))
            self.assertIn("STOP AND GET HELP", "\n".join(pantry_brain.format_status(report)))

    def test_malformed_stored_quantity_is_flagged_not_fatal(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            pantry_brain.set_household(ws, 1, now=NOW)
            pantry_brain.add_item(ws, "Beans", 3, "cans", best_by="2027-01-01", now=NOW)
            path = ws / ".offgrid" / "round4" / "pantry_brain.json"
            state = json.loads(path.read_text(encoding="utf-8"))
            state["items"][0]["quantity"] = "many"
            path.write_text(json.dumps(state), encoding="utf-8")
            report = pantry_brain.status(ws, now=NOW)
            self.assertEqual(report["verdict"], "NOT_READY")
            self.assertEqual(report["counts"]["invalid_records"], 1)
            self.assertTrue(any("not a valid number" in item for item in report["stop_reasons"]))

    def test_validation_errors(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            with self.assertRaises(pantry_brain.PantryBrainError):
                pantry_brain.add_item(ws, "", 2, "cans")
            with self.assertRaises(pantry_brain.PantryBrainError):
                pantry_brain.add_item(ws, "Beans", 2, "cans", category="bogus")
            with self.assertRaises(pantry_brain.PantryBrainError):
                pantry_brain.add_item(ws, "Beans", 2, "cans", opened_on="2027-01-01", now=NOW)
            with self.assertRaises(pantry_brain.PantryBrainError):
                pantry_brain.add_item(ws, "Beans", 2, "cans", target=-1)
            with self.assertRaises(pantry_brain.PantryBrainError):
                pantry_brain.use_item(ws, "pantry-99", 1, now=NOW)


class FireReadyChecklistTests(unittest.TestCase):
    def _ready_setup(self, ws, **overrides):
        values = dict(
            smoke_alarms=True,
            smoke_tested_on="2026-12-20",
            co_alarm=True,
            co_tested_on="2026-12-20",
            extinguisher=True,
            extinguisher_checked_on="2026-12-01",
            two_ways_out=True,
            meeting_place="Mailbox by the road",
            drill_on="2026-11-15",
            now=NOW,
        )
        values.update(overrides)
        return fire_ready_checklist.setup(ws, **values)

    def test_ready_caution_and_not_ready(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            initial = fire_ready_checklist.status(ws, now=NOW)
            self.assertEqual(initial["verdict"], "NOT_READY")
            self.assertTrue(initial["stop_reasons"])
            self._ready_setup(ws)
            ready = fire_ready_checklist.status(ws, now=NOW)
            self.assertEqual(ready["verdict"], "READY")
            self.assertEqual(ready["stop_reasons"], [])
            self.assertIn("STOP AND GET HELP", "\n".join(fire_ready_checklist.format_status(ready)))
            self._ready_setup(ws, smoke_tested_on="2026-07-20")
            due_soon = fire_ready_checklist.status(ws, now=NOW)
            self.assertEqual(due_soon["verdict"], "CAUTION")
            self.assertTrue(any("due soon" in item.lower() for item in due_soon["cautions"]))
            self._ready_setup(ws, smoke_tested_on="2026-01-01")
            overdue = fire_ready_checklist.status(ws, now=NOW)
            self.assertEqual(overdue["verdict"], "NOT_READY")
            self.assertTrue(any("overdue" in item.lower() for item in overdue["stop_reasons"]))
            self.assertEqual(overdue["history_count"], 3)

    def test_validation_and_checklist(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            with self.assertRaises(fire_ready_checklist.FireReadyError):
                fire_ready_checklist.setup(ws, smoke_tested_on="2026-12-20", now=NOW)
            with self.assertRaises(fire_ready_checklist.FireReadyError):
                fire_ready_checklist.setup(ws, smoke_alarms=True, smoke_tested_on="2027-01-01", now=NOW)
            checklist = fire_ready_checklist.checklist()
            pretty = "\n".join(fire_ready_checklist.format_checklist(checklist))
            self.assertIn("STOP AND GET HELP", pretty)
            self.assertIn("get out, stay out", pretty.lower())


class QuietGuardianTests(unittest.TestCase):
    def test_consent_quiet_window_logs_and_escalation(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            with self.assertRaises(quiet_guardian.QuietError):
                quiet_guardian.start(ws, quiet_start="22:00", quiet_end="07:00", consent=False, now=NOW)
            quiet_guardian.start(ws, quiet_start="22:00", quiet_end="07:00", label="Site 12", consent=True, now=NOW)
            late = datetime(2026, 12, 28, 23, 30, tzinfo=timezone.utc)
            noon = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
            self.assertTrue(quiet_guardian.status_report(ws, now=late)["in_quiet_hours"])
            self.assertFalse(quiet_guardian.status_report(ws, now=noon)["in_quiet_hours"])
            quiet_guardian.log_noise(ws, level="low", what="TV", at="2026-12-28T23:00:00", now=late)
            report = quiet_guardian.status_report(ws, now=late)
            self.assertEqual(report["recent_count"], 1)
            self.assertEqual(report["recommendation"], "CALM_SCRIPT")
            quiet_guardian.log_noise(ws, level="medium", what="Music", at="2026-12-28T23:05:00", now=late)
            quiet_guardian.log_noise(ws, level="low", what="Door", at="2026-12-28T23:10:00", now=late)
            report = quiet_guardian.status_report(ws, now=late)
            self.assertEqual(report["recent_count"], 3)
            self.assertEqual(report["recommendation"], "ESCALATE")
            quiet_guardian.log_noise(ws, level="high", what="Shouting", at="2026-12-28T23:15:00", now=late)
            report = quiet_guardian.status_report(ws, now=late)
            self.assertEqual(report["high_count"], 1)
            self.assertTrue(any("do not confront" in line.lower() for line in quiet_guardian.format_status(report)))
            script = quiet_guardian.script(ws)
            self.assertIn("Site 12", script["calm_reminder"])
            self.assertTrue(any("local emergency number" in step for step in script["escalation_ladder"]))
            self.assertIn("STOP AND GET HELP", "\n".join(quiet_guardian.format_script(script)))
            self.assertIn("No audio", quiet_guardian.start(ws, consent=True, now=NOW)["message"])
            self.assertIn("safety", quiet_guardian.revoke(ws, now=NOW))

    def test_revoke_hides_blocks_and_keeps_logs(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            quiet_guardian.start(ws, label="Site 12", consent=True, now=NOW)
            quiet_guardian.log_noise(ws, level="medium", what="Loud music", at="2026-12-28T23:00:00", now=datetime(2026, 12, 28, 23, 30, tzinfo=timezone.utc))
            quiet_guardian.revoke(ws, now=NOW)
            report = quiet_guardian.status_report(ws, now=NOW)
            self.assertEqual(report["state"], "REVOKED")
            self.assertTrue(report["redacted"])
            dumped = json.dumps(report)
            for secret in ("Site 12", "Loud music", "22:00"):
                self.assertNotIn(secret, dumped)
            with self.assertRaises(quiet_guardian.QuietError):
                quiet_guardian.log_noise(ws, what="Music", now=NOW)
            with self.assertRaises(quiet_guardian.QuietError):
                quiet_guardian.script(ws)
            state = json.loads((ws / ".offgrid" / "round4" / "quiet_guardian.json").read_text(encoding="utf-8"))
            self.assertEqual(len(state["logs"]), 1)

    def test_validation_errors(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            with self.assertRaises(quiet_guardian.QuietError):
                quiet_guardian.parse_clock("25:00")
            with self.assertRaises(quiet_guardian.QuietError):
                quiet_guardian.start(ws, quiet_start="22:00", quiet_end="22:00", consent=True)
            quiet_guardian.start(ws, consent=True, now=NOW)
            with self.assertRaises(quiet_guardian.QuietError):
                quiet_guardian.log_noise(ws, level="huge", what="Noise", now=NOW)
            with self.assertRaises(quiet_guardian.QuietError):
                quiet_guardian.log_noise(ws, what="", now=NOW)
            with self.assertRaises(quiet_guardian.QuietError):
                quiet_guardian.log_noise(ws, what="Noise", at="2026-12-29T10:00:00", now=NOW)


class BarterBoardTests(unittest.TestCase):
    def test_consent_listings_local_match_close_and_expiry(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            with self.assertRaises(barter_board.BarterError):
                barter_board.start(ws, "Ridge board", consent=False, now=NOW)
            barter_board.start(ws, "Ridge board", consent=True, now=NOW)
            offer = barter_board.add_listing(ws, "offer", "Hand tools", details="Spanners and level", contact="Site 12 porch", expires_on="2026-12-30", now=NOW)
            want = barter_board.add_listing(ws, "want", "Tools for repairs", details="Need spanners", contact="Site 9", now=NOW)
            self.assertEqual(offer["listing"]["id"], "listing-1")
            matches = barter_board.match(ws, now=NOW)
            self.assertEqual(matches["match_count"], 1)
            self.assertIn("tools", matches["matches"][0]["shared_words"])
            self.assertNotIn("Site 12 porch", json.dumps(matches))
            self.assertIn("STOP AND GET HELP", "\n".join(barter_board.format_matches(matches)))
            board = barter_board.list_listings(ws, kind="offer", now=NOW)
            self.assertEqual(board["count"], 1)
            expired = barter_board.list_listings(ws, now=datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc))
            self.assertEqual(expired["listings"][0]["state"], "expired")
            later = barter_board.match(ws, now=datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc))
            self.assertEqual(later["match_count"], 0)
            closed = barter_board.close_listing(ws, "listing-2", note="Traded locally", now=NOW)
            self.assertEqual(closed["listing"]["status"], "closed")
            with self.assertRaises(barter_board.BarterError):
                barter_board.close_listing(ws, "listing-2", now=NOW)
            state = json.loads((ws / ".offgrid" / "round4" / "barter_board.json").read_text(encoding="utf-8"))
            self.assertEqual(len(state["listings"]), 2)

    def test_revoke_hides_blocks_and_keeps_listings(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            barter_board.start(ws, "Ridge board", consent=True, now=NOW)
            barter_board.add_listing(ws, "offer", "Hand tools", contact="Site 12 porch", now=NOW)
            barter_board.revoke(ws, now=NOW)
            report = barter_board.status_report(ws, now=NOW)
            self.assertEqual(report["state"], "REVOKED")
            self.assertTrue(report["redacted"])
            dumped = json.dumps(report)
            for secret in ("Ridge board", "Hand tools", "Site 12 porch"):
                self.assertNotIn(secret, dumped)
            with self.assertRaises(barter_board.BarterError):
                barter_board.list_listings(ws, now=NOW)
            with self.assertRaises(barter_board.BarterError):
                barter_board.add_listing(ws, "want", "Wood", contact="Site 9", now=NOW)
            with self.assertRaises(barter_board.BarterError):
                barter_board.match(ws, now=NOW)
            state = json.loads((ws / ".offgrid" / "round4" / "barter_board.json").read_text(encoding="utf-8"))
            self.assertEqual(len(state["listings"]), 1)
            again = barter_board.start(ws, "Ridge board", consent=True, now=datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc))
            self.assertIn("safety", again)
            self.assertEqual(again["consent_at"], "2026-12-29T12:00:00Z")

    def test_validation_errors(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = _ws(temp)
            with self.assertRaises(barter_board.BarterError):
                barter_board.add_listing(ws, "offer", "Tools", contact="Site 1")
            barter_board.start(ws, "Board", consent=True, now=NOW)
            with self.assertRaises(barter_board.BarterError):
                barter_board.add_listing(ws, "sell", "Tools", contact="Site 1", now=NOW)
            with self.assertRaises(barter_board.BarterError):
                barter_board.add_listing(ws, "offer", "Tools", contact="", now=NOW)
            with self.assertRaises(barter_board.BarterError):
                barter_board.add_listing(ws, "offer", "Tools", contact="Site 1", expires_on="2026-12-01", now=NOW)
            with self.assertRaises(barter_board.BarterError):
                barter_board.close_listing(ws, "listing-99", now=NOW)


if __name__ == "__main__":
    unittest.main()
