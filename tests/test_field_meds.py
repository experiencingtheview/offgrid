"""Tests for the local medication reminder and refill forecast."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from offgrid import field_sources
from offgrid.field_meds import (
    EXPIRES_SOON_DAYS,
    LIMITS,
    MAX_MEDS,
    MedsError,
    MedTracker,
    PRIVACY_NOTE,
    add_arguments,
    handle_cli,
    safety_block,
)

FIXED = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc).timestamp()


def _run(argv, root):
    parser = argparse.ArgumentParser(prog="offgrid meds")
    add_arguments(parser)
    args = parser.parse_args(list(argv) + ["--workspace", str(root)])
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
        code = handle_cli(args)
    return code, out.getvalue(), err.getvalue()


class MedsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.tracker = MedTracker(self.root, clock=lambda: FIXED)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _med(self, **kwargs):
        base = {
            "dose": "1 tablet",
            "times_per_day": 2,
            "quantity": 20,
            "unit": "tablets",
            "lead_days": 7,
        }
        base.update(kwargs)
        return self.tracker.add_med(base.pop("name", "Medicine A"), **base)

    def test_add_list_show_and_validation(self) -> None:
        med = self._med(storage="refrigerate", refill_date="2026-12-24", expiry_date="2027-06-01")
        self.assertTrue(med["id"])
        self.assertEqual(med["storage"], "refrigerate")
        rows = self.tracker.list_meds()
        self.assertEqual(len(rows), 1)
        shown = self.tracker.show_med(med["id"])
        self.assertEqual(shown["name"], "Medicine A")
        self.assertIn("days_left", shown)
        with self.assertRaises(MedsError):
            self.tracker.add_med("  ")
        with self.assertRaises(MedsError):
            self._med(times_per_day=0)
        with self.assertRaises(MedsError):
            self._med(storage="sun")
        with self.assertRaises(MedsError):
            self._med(expiry_date="2026-13-40")
        with self.assertRaises(MedsError):
            self._med(refill_date="tomorrow")
        with self.assertRaises(MedsError):
            self._med(quantity=-1)

    def test_take_decrements_and_refuses_too_much(self) -> None:
        med = self._med(quantity=10)
        result = self.tracker.take(med["id"], amount=2, at="2026-12-20T08:00:00Z")
        self.assertEqual(result["quantity"], 8.0)
        self.assertEqual(result["taken_count"], 1)
        self.assertEqual(result["last_taken_at"], "2026-12-20T08:00:00Z")
        self.assertIn("does not tell you", result["note"].lower())
        with self.assertRaises(MedsError):
            self.tracker.take(med["id"], amount=99)
        with self.assertRaises(MedsError):
            self.tracker.take("missing")
        self.assertEqual(self.tracker.show_med(med["id"])["quantity"], 8.0)

    def test_forecast_math_and_low_supply_alert(self) -> None:
        med = self._med(quantity=10, times_per_day=3, lead_days=5)
        data = self.tracker.forecast(today="2026-12-20")
        item = data["items"][0]
        self.assertEqual(item["days_left"], 3)
        self.assertEqual(item["run_out_date"], "2026-12-23")
        self.assertIn("low_supply", item["flags"])
        self.assertTrue(data["has_warning"])
        self.assertEqual(data["messages_sent"], 0)
        alert = item["alerts"][0]
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(alert.get(key), key)
        self.assertIn("no refill request", alert["safe_procedure"].lower())
        self.assertTrue(alert["sources"])
        self.assertEqual(med["id"], item["id"])

    def test_forecast_plenty_of_supply_has_no_warning(self) -> None:
        self._med(quantity=90, times_per_day=1, lead_days=7)
        data = self.tracker.forecast(today="2026-12-20")
        item = data["items"][0]
        self.assertEqual(item["days_left"], 90)
        self.assertEqual(item["run_out_date"], "2027-03-20")
        self.assertNotIn("low_supply", item["flags"])
        self.assertFalse(data["has_warning"])

    def test_refill_and_expiry_alerts(self) -> None:
        med = self._med(
            quantity=90,
            times_per_day=1,
            refill_date="2026-12-22",
            expiry_date="2026-12-15",
            lead_days=7,
        )
        data = self.tracker.forecast(today="2026-12-20")
        item = data["items"][0]
        self.assertIn("refill_soon", item["flags"])
        self.assertIn("expired", item["flags"])
        self.assertTrue(any(a["type"] == "refill_soon" for a in item["alerts"]))
        expired = next(a for a in item["alerts"] if a["type"] == "expired")
        self.assertEqual(expired["level"], "warning")
        self.assertIn("do not use expired", expired["safe_procedure"].lower())
        self.assertIn("children", expired["safe_procedure"].lower())
        soon = self._med(name="Medicine B", quantity=90, expiry_date="2027-01-05")
        data = self.tracker.forecast(today="2026-12-20")
        second = next(i for i in data["items"] if i["id"] == soon["id"])
        self.assertIn("expires_soon", second["flags"])
        self.assertLessEqual(
            (datetime.fromisoformat("2027-01-05").date() - datetime.fromisoformat("2026-12-20").date()).days,
            EXPIRES_SOON_DAYS,
        )

    def test_storage_warnings_for_each_kind_and_child_access(self) -> None:
        ids = []
        for storage in ("room", "cool_dry", "refrigerate", "freezer", "protect_light", "other"):
            ids.append(self._med(name=f"Med {storage}", storage=storage)["id"])
        rows = self.tracker.storage_warnings()
        self.assertGreaterEqual(len(rows), 6)
        for row in rows:
            for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
                self.assertTrue(row.get(key), key)
            self.assertIn("children", row["safe_procedure"].lower())
            self.assertIn("car", row["safe_procedure"].lower() + row["why"].lower())
        one = self.tracker.storage_warnings(ids[0])
        self.assertEqual(len(one), 1)
        self.assertEqual(one[0]["med_id"], ids[0])
        expired = self.tracker.storage_warnings(
            self._med(name="Old", expiry_date="2026-12-01")["id"]
        )
        self.assertEqual(len(expired), 2)
        self.assertTrue(any(row["type"] == "expired_storage" for row in expired))

    def test_safety_block_and_sources(self) -> None:
        block = safety_block()
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(block.get(key), key)
        text = (block["safe_procedure"] + " " + block["stop_and_get_help"]).lower()
        self.assertIn("poison help", text)
        self.assertIn("clinician", text)
        self.assertIn("do not start, stop or change a dose", block["safe_procedure"].lower())
        ids = {row["id"] for row in block["sources"]}
        self.assertEqual(ids, {"fda-medication-storage", "fda-expiration-dates", "poisonhelp", "medlineplus-first-aid"})
        for row in block["sources"]:
            host = row["url"].split("/")[2].lower()
            self.assertTrue(any(host == h or host.endswith("." + h) for h in field_sources.OFFICIAL_HOSTS))
        self.assertIn("unencrypted", PRIVACY_NOTE.lower())
        self.assertIn("not medical advice", LIMITS.lower())

    def test_no_automatic_contact_or_refill_ordering(self) -> None:
        self._med(quantity=2)
        data = self.tracker.forecast(today="2026-12-20")
        self.assertEqual(data["messages_sent"], 0)
        self.assertIn("sent no refill request", data["note"].lower())
        status = self.tracker.status()
        self.assertEqual(status["messages_sent"], 0)
        self.assertIn("does not order refills", status["note"].lower())
        for text in (LIMITS, PRIVACY_NOTE):
            self.assertNotIn("http", text.lower())

    def test_persistence_across_instances(self) -> None:
        med = self._med(name="Stored Med", quantity=12, storage="protect_light")
        fresh = MedTracker(self.root, clock=lambda: FIXED)
        rows = fresh.list_meds()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], med["id"])
        self.assertEqual(rows[0]["storage"], "protect_light")
        fresh.take(med["id"], amount=1)
        again = MedTracker(self.root, clock=lambda: FIXED)
        self.assertEqual(again.show_med(med["id"])["quantity"], 11.0)

    def test_duplicate_name_needs_id(self) -> None:
        first = self._med(name="Same")
        second = self._med(name="Same")
        with self.assertRaises(MedsError):
            self.tracker.show_med("Same")
        self.assertEqual(self.tracker.show_med(first["id"])["id"], first["id"])
        self.assertEqual(self.tracker.show_med(second["id"])["id"], second["id"])

    def test_cli_json_flow(self) -> None:
        code, out, _ = _run(["add", "Aspirin", "--dose", "81 mg", "--quantity", "10", "--times-per-day", "1", "--json"], self.root)
        self.assertEqual(code, 0, out)
        med = json.loads(out)["med"]
        ident = med["id"]
        code, out, _ = _run(["list", "--json"], self.root)
        self.assertEqual(code, 0, out)
        self.assertIn("Aspirin", out)
        code, out, _ = _run(["take", ident, "--amount", "4", "--json"], self.root)
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["quantity"], 6.0)
        code, out, _ = _run(["forecast", "--today", "2026-12-20", "--json"], self.root)
        self.assertEqual(code, 1, out)
        data = json.loads(out)
        self.assertTrue(data["has_warning"])
        self.assertEqual(data["messages_sent"], 0)
        code, out, _ = _run(["storage", "--json"], self.root)
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["warnings"])
        code, out, _ = _run(["status", "--json"], self.root)
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["count"], 1)
        code, out, _ = _run(["safety", "--json"], self.root)
        self.assertEqual(code, 0, out)
        code, out, _ = _run(["sources", "--json"], self.root)
        self.assertEqual(code, 0, out)

    def test_cli_bad_input_exit_two(self) -> None:
        code, out, _ = _run(["add"], self.root)
        self.assertEqual(code, 2, out)
        code, out, _ = _run(["add", "Bad", "--expiry-date", "nope"], self.root)
        self.assertEqual(code, 2, out)
        code, out, _ = _run(["show", "missing"], self.root)
        self.assertEqual(code, 2, out)
        code, out, _ = _run(["take", "missing"], self.root)
        self.assertEqual(code, 2, out)

    def test_forecast_with_no_meds_is_ok(self) -> None:
        code, out, _ = _run(["forecast", "--json"], self.root)
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertEqual(data["items"], [])
        self.assertFalse(data["has_warning"])


class MedsPolicyTests(unittest.TestCase):
    def test_no_network_imports(self) -> None:
        root = Path(__file__).resolve().parent.parent
        text = (root / "offgrid" / "field_meds.py").read_text(encoding="utf-8")
        for needle in (
            "import urllib",
            "import requests",
            "import socket",
            "import http.client",
            "from urllib",
            "from http",
        ):
            self.assertNotIn(needle, text)

    def test_limits_and_privacy_are_honest(self) -> None:
        lower = LIMITS.lower()
        for phrase in ("not medical advice", "does not order refills", "estimate", "clinician"):
            self.assertIn(phrase, lower)
        self.assertIn("unencrypted", PRIVACY_NOTE.lower())
        self.assertIn("never uploaded", PRIVACY_NOTE.lower())


if __name__ == "__main__":
    unittest.main()
