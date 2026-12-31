"""Round 14: Scavenger's First Aid for Machines."""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from offgrid import machine_first_aid as mf


NOW = datetime(2026, 12, 5)
REVIEW_LATER = datetime(2026, 12, 21)


class MachineFirstAidTests(unittest.TestCase):
    def test_triage_is_conservative_and_has_stop_lines(self):
        self.assertIn("fuel_smell", sorted(mf.TRIAGE))
        fuel = mf.triage("fuel_smell")
        self.assertEqual(fuel["decision"], "DO_NOT_USE")
        self.assertEqual(fuel["safety"]["id"], "fuel_storage")
        self.assertTrue(fuel["stop_line"].startswith("STOP AND GET HELP"))
        self.assertIn("fresh air", fuel["first_action"].lower())
        noise = mf.triage("strange_noise")
        self.assertEqual(noise["decision"], "INSPECT_FIRST")
        self.assertIn("power or fuel off", noise["next_step"].lower())
        spark = mf.triage("sparking")
        self.assertEqual(spark["decision"], "DO_NOT_USE")
        self.assertEqual(spark["safety"]["id"], "electrical")
        guard = mf.triage("guard_missing")
        self.assertIn("never bypass", guard["first_action"].lower())
        with self.assertRaises(ValueError):
            mf.triage("unknown")
        text = "\n".join(mf.format_triage(fuel))
        self.assertIn("Decision: DO_NOT_USE", text)
        self.assertIn("STOP AND GET HELP", text)

    def test_temporary_label_risk_levels_and_required_fields(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            result = mf.add_label(
                ws, "Generator", "Taped fuel hose", hazards=["fuel", "electrical"],
                review_on="2026-12-20", performed_by="Sam", date="2026-12-01", now=NOW,
            )
            row = result["label"]
            self.assertEqual(row["risk"], "high")
            self.assertIn("TEMPORARY REPAIR - HIGH RISK", row["label_text"])
            self.assertIn("HAVE A QUALIFIED PERSON CHECK BEFORE USE", row["label_text"])
            self.assertIn("Use limit:", row["label_text"])
            self.assertIn("Stop if: STOP AND GET HELP", row["label_text"])
            self.assertIn("Do not bypass guards", row["label_text"])
            self.assertEqual({card["id"] for card in result["safety"]}, {"fuel_storage", "electrical"})
            medium = mf.add_label(ws, "Stove", "Replaced knob with wooden block", hazards=["hot"], review_on="2026-12-20", date="2026-12-01", now=NOW)["label"]
            self.assertEqual(medium["risk"], "medium")
            low = mf.add_label(ws, "Cart", "Tied loose cover", hazards=["none"], review_on="2026-12-20", date="2026-12-01", now=NOW)["label"]
            self.assertEqual(low["risk"], "low")
            self.assertIn("LOW RISK", low["label_text"])

    def test_label_validation_blocks_unsafe_or_unbounded_dates(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            base = dict(machine="Saw", repair="Taped guard back on", hazards=["rotating"], review_on="2026-12-20", date="2026-12-01", now=NOW)
            for change in (
                {"hazards": []},
                {"hazards": ["magic"]},
                {"hazards": ["none", "fuel"]},
                {"review_on": "2026-12-01"},
                {"review_on": "2027-06-01"},
                {"date": "2026-12-06"},
                {"machine": ""},
                {"repair": ""},
            ):
                kwargs = dict(base, **change)
                with self.assertRaises(ValueError):
                    mf.add_label(ws, **kwargs)

    def test_check_statuses_expiry_and_retire_keeps_history(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            mf.add_label(ws, "Pump", "Clamped a split hose", hazards=["pressure"], review_on="2026-12-20", date="2026-12-01", now=NOW)
            active = mf.check_labels(ws, now=NOW)
            self.assertEqual(active["labels"][0]["status"], "ACTIVE_TEMPORARY")
            self.assertEqual(active["counts"], {"active_temporary": 1, "review_soon": 0, "expired": 0})
            soon = mf.check_labels(ws, now=datetime(2026, 12, 15))
            self.assertEqual(soon["labels"][0]["status"], "REVIEW_SOON")
            self.assertEqual(soon["counts"]["review_soon"], 1)
            expired = mf.check_labels(ws, now=REVIEW_LATER)
            self.assertEqual(expired["labels"][0]["status"], "EXPIRED_DO_NOT_USE")
            self.assertEqual(expired["counts"]["expired"], 1)
            self.assertIn("Stop using the machine", expired["labels"][0]["next_step"])
            text = "\n".join(mf.format_check(expired))
            self.assertIn("[EXPIRED_DO_NOT_USE]", text)
            self.assertIn("Stop line: STOP AND GET HELP", text)
            with self.assertRaises(ValueError):
                mf.retire_label(ws, "missing")
            retired = mf.retire_label(ws, "repair-1", note="Permanent hose fitted")
            self.assertEqual(retired["label"]["status"], "retired")
            self.assertEqual(mf.check_labels(ws, now=NOW)["labels"], [])
            self.assertEqual(len(mf.list_labels(ws)), 1)
            with self.assertRaises(ValueError):
                mf.retire_label(ws, "repair-1")
            labels_text = "\n".join(mf.format_labels(mf.list_labels(ws)))
            self.assertIn("retired", labels_text)
            self.assertIn("TEMPORARY REPAIR", labels_text)


if __name__ == "__main__":
    unittest.main()
