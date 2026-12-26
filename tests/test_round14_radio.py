"""Round 14: Community Radio Station Kit legal guidance."""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from offgrid import radio_station_kit as rk


NOW = datetime(2026, 12, 21)


class RadioStationKitTests(unittest.TestCase):
    def test_plan_and_licence_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            with self.assertRaises(rk.RadioKitError):
                rk.plan(ws, "Ridge Radio", country="")
            with self.assertRaises(rk.RadioKitError):
                rk.plan(ws, "Ridge Radio", country="US", license_status="pirate")
            with self.assertRaises(rk.RadioKitError):
                rk.plan(ws, "Ridge Radio", country="US", license_status="licensed")
            result = rk.plan(ws, "Ridge Radio", country="US", region="Example", regulator="FCC")
            self.assertEqual(result["station"]["license_status"], "unknown")
            self.assertIn("not a licence or legal advice", result["message"].lower())
            with self.assertRaises(rk.RadioKitError):
                rk.set_license(ws, "licensed")
            with self.assertRaises(rk.RadioKitError):
                rk.set_license(ws, "nonsense")
            pending = rk.set_license(ws, "pending")
            self.assertEqual(pending["station"]["license_status"], "pending")
            licensed = rk.set_license(ws, "licensed", reference="LPFM-123", call_sign="KRID")
            self.assertEqual(licensed["station"]["reference"], "LPFM-123")
            self.assertEqual(licensed["station"]["call_sign"], "KRID")
            self.assertIn("does not verify", licensed["message"].lower())

    def test_law_check_needs_confirmation_https_past_date_and_notes(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            args = dict(source="FCC LPFM", url="https://www.fcc.gov/media/radio/lpfm", checked_on="2026-12-01", notes="Read current LPFM page", now=NOW)
            with self.assertRaises(rk.RadioKitError):
                rk.add_law_check(ws, **args)
            rk.plan(ws, "Ridge Radio", country="US", regulator="FCC")
            with self.assertRaises(rk.RadioKitError):
                rk.add_law_check(ws, **args)
            for change in (
                {"url": "http://www.fcc.gov/media/radio/lpfm"},
                {"url": "https://www.fcc.gov/a b"},
                {"checked_on": "2026-12-22"},
                {"notes": "   "},
                {"source": ""},
            ):
                kwargs = dict(args, confirmed_current=True)
                kwargs.update(change)
                with self.assertRaises(rk.RadioKitError):
                    rk.add_law_check(ws, **kwargs)
            with self.assertRaises(rk.RadioKitError):
                rk.add_law_check(ws, confirmed_current=False, **args)
            saved = rk.add_law_check(ws, confirmed_current=True, **args)
            self.assertTrue(saved["check"]["confirmed_current"])
            self.assertEqual(saved["check"]["checked_on"], "2026-12-01")

    def test_readiness_requires_current_law_and_recorded_licence(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            rk.plan(ws, "Ridge Radio", country="US", regulator="FCC")
            before = rk.readiness(ws, now=NOW)
            self.assertFalse(before["recorded_ready"])
            self.assertFalse(before["law_check_current"])
            self.assertIn("STOP", before["verdict"])
            self.assertTrue(any("No current-law check" in issue for issue in before["issues"]))
            rk.add_law_check(ws, "FCC LPFM", "https://www.fcc.gov/media/radio/lpfm", "2026-12-01", notes="Read current LPFM page", confirmed_current=True, now=NOW)
            mid = rk.readiness(ws, now=NOW)
            self.assertTrue(mid["law_check_current"])
            self.assertEqual(mid["age_days"], 20)
            self.assertFalse(mid["recorded_ready"])
            rk.set_license(ws, "licensed", reference="LPFM-123")
            ready = rk.readiness(ws, now=NOW)
            self.assertTrue(ready["recorded_ready"])
            self.assertIn("not legal advice", ready["verdict"].lower())
            self.assertTrue(ready["not_legal_advice"])
            text = "\n".join(rk.format_readiness(ready))
            self.assertIn("Community Radio Station Kit", text)
            self.assertIn("does not verify licences", text)
            self.assertIn("STOP AND GET HELP", text)
            self.assertIn("fcc.gov", text)

    def test_stale_check_blocks_readiness(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            rk.plan(ws, "Ridge Radio", country="US", regulator="FCC", license_status="unlicensed_allowed", reference="Rule 15 note")
            rk.add_law_check(ws, "FCC", "https://www.fcc.gov/media/radio/lpfm", "2025-06-01", notes="Old check", confirmed_current=True, now=datetime(2026, 6, 2))
            stale = rk.readiness(ws, now=NOW)
            self.assertFalse(stale["law_check_current"])
            self.assertFalse(stale["recorded_ready"])
            self.assertTrue(any("days old" in issue for issue in stale["issues"]))
            self.assertIn("STOP", stale["verdict"])

    def test_unlicensed_status_still_needs_reference_and_regulator_issue(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            rk.plan(ws, "Ridge Radio", country="US")
            with self.assertRaises(rk.RadioKitError):
                rk.set_license(ws, "unlicensed_allowed")
            rk.set_license(ws, "unlicensed_allowed", reference="Low-power rule note")
            report = rk.readiness(ws, now=NOW)
            self.assertFalse(report["recorded_ready"])
            self.assertTrue(any("Regulator name" in issue for issue in report["issues"]))


if __name__ == "__main__":
    unittest.main()
