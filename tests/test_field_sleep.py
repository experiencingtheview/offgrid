"""Tests for the local dream journal and sleep coach (offgrid.field_sleep)."""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from offgrid import field_sleep, field_sources
from offgrid.field_sleep import SleepError, SleepJournal


class SleepJournalTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.journal = SleepJournal(self.root, clock=lambda: 1_800_000_000.0)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_add_list_and_show_dream(self) -> None:
        entry = self.journal.add_dream(
            "Flying over the river",
            "I flew low over a wide river at sunset.",
            date="2026-12-20",
            tags=["flying", "River"],
            mood="calm",
            notes="Woke up happy.",
        )
        self.assertTrue(entry["id"])
        self.assertEqual(entry["date"], "2026-12-20")
        self.assertEqual(entry["tags"], ["flying", "River"])
        self.assertEqual(entry["added_at"], "2027-01-15T08:00:00Z")
        listed = self.journal.list_dreams()
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["title"], "Flying over the river")
        shown = self.journal.show_dream(entry["id"])
        self.assertEqual(shown["text"], "I flew low over a wide river at sunset.")
        with self.assertRaises(SleepError):
            self.journal.show_dream("missing")

    def test_dream_validation(self) -> None:
        with self.assertRaises(SleepError):
            self.journal.add_dream("", "text")
        with self.assertRaises(SleepError):
            self.journal.add_dream("title", "")
        with self.assertRaises(SleepError):
            self.journal.add_dream("title", "text", date="2026-02-30")
        with self.assertRaises(SleepError):
            self.journal.add_dream("title", "text", tags=[f"tag{i}" for i in range(20)])
        with self.assertRaises(SleepError):
            self.journal.show_dream("")

    def test_search_dreams_case_insensitive_across_fields(self) -> None:
        first = self.journal.add_dream(
            "Quiet house",
            "A door opened by itself.",
            tags=["House", "Night"],
            mood="uneasy",
            notes="Heard a Bell.",
        )
        self.journal.add_dream("Beach day", "Warm sand and waves.", tags=["sun"])
        self.assertEqual([row["id"] for row in self.journal.search_dreams("HOUSE")], [first["id"]])
        self.assertEqual([row["id"] for row in self.journal.search_dreams("bell")], [first["id"]])
        self.assertEqual([row["id"] for row in self.journal.search_dreams("uneasy")], [first["id"]])
        self.assertEqual([row["id"] for row in self.journal.search_dreams("sand")][0], self.journal.list_dreams()[1]["id"])
        self.assertEqual(self.journal.search_dreams("nothing-matches"), [])
        with self.assertRaises(SleepError):
            self.journal.search_dreams("  ")

    def test_sleep_add_and_summary(self) -> None:
        self.journal.add_sleep("2026-12-18", 6.5, quality=3, notes="late night")
        self.journal.add_sleep("2026-12-19", 8.0, quality=4)
        self.journal.add_sleep("2026-12-20", 5.5)
        logs = self.journal.list_sleep()
        self.assertEqual(len(logs), 3)
        summary = self.journal.sleep_summary()
        self.assertEqual(summary["count"], 3)
        self.assertAlmostEqual(summary["average_hours"], 6.67, places=2)
        self.assertEqual(summary["min_hours"], 5.5)
        self.assertEqual(summary["max_hours"], 8.0)
        self.assertEqual(summary["recommended_adult_hours"], "7 to 9")
        self.assertIn("not a diagnosis", summary["note"].lower())
        self.assertIn("unencrypted", summary["privacy_note"].lower())

    def test_empty_summary_and_coach_have_no_warning(self) -> None:
        summary = self.journal.sleep_summary()
        self.assertEqual(summary["count"], 0)
        self.assertIsNone(summary["average_hours"])
        result = self.journal.coach()
        self.assertEqual(result["level"], "none")
        self.assertEqual(result["alerts"], [])
        self.assertTrue(result["habits"])
        self.assertIn("No sleep logs yet", result["note"])

    def test_sleep_validation(self) -> None:
        with self.assertRaises(SleepError):
            self.journal.add_sleep("", 7.0)
        with self.assertRaises(SleepError):
            self.journal.add_sleep("2026-13-01", 7.0)
        for bad in (0, -1, 24.5, "seven", True):
            with self.subTest(bad=bad):
                with self.assertRaises(SleepError):
                    self.journal.add_sleep("2026-12-20", bad)
        for bad in (0, 6, 2.5, True):
            with self.subTest(quality=bad):
                with self.assertRaises(SleepError):
                    self.journal.add_sleep("2026-12-20", 7.0, quality=bad)

    def test_coach_low_average_warns_with_complete_safety_fields(self) -> None:
        self.journal.add_sleep("2026-12-18", 5.5)
        self.journal.add_sleep("2026-12-19", 5.5)
        result = self.journal.coach()
        self.assertEqual(result["level"], "warning")
        self.assertEqual(len(result["alerts"]), 1)
        alert = result["alerts"][0]
        self.assertEqual(alert["id"], "short-sleep")
        self.assertEqual(alert["level"], "warning")
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            with self.subTest(key=key):
                self.assertTrue(alert[key], key)
        self.assertIn("7 to 9", alert["why"])
        self.assertIn("at least 7", alert["why"])
        self.assertIn("5.5", alert["why"])
        self.assertIn("talk to a doctor", alert["stop_and_get_help"].lower())
        self.assertIn("1 to 2 weeks", alert["stop_and_get_help"])
        self.assertIn("3 nights a week", alert["stop_and_get_help"])
        self.assertTrue(alert["sources"])
        self.assertTrue(result["privacy_note"])
        self.assertIn("not a diagnosis", result["note"].lower())

    def test_coach_good_sleep_does_not_diagnose(self) -> None:
        self.journal.add_sleep("2026-12-18", 8.0)
        self.journal.add_sleep("2026-12-19", 7.0)
        result = self.journal.coach()
        self.assertEqual(result["level"], "none")
        self.assertEqual(result["alerts"], [])
        self.assertIn("not a diagnosis", result["note"].lower())
        self.assertIn("7 to 9", result["note"])

    def test_habits_and_sources_are_sourced_and_official(self) -> None:
        habits = self.journal.habits()
        self.assertGreaterEqual(len(habits), 6)
        joined = " ".join(row["habit"] for row in habits).lower()
        for phrase in ("same time", "weekends", "quiet time", "bright artificial light", "nicotine", "caffeine"):
            self.assertIn(phrase, joined)
        for row in habits:
            self.assertTrue(row["sources"])
            for source in row["sources"]:
                host = source["url"].split("/")[2].lower()
                self.assertTrue(
                    any(host == allowed or host.endswith("." + allowed) for allowed in field_sources.OFFICIAL_HOSTS),
                    source["url"],
                )
        ids = {row["id"] for row in self.journal.sources()}
        self.assertEqual(
            ids,
            {
                "nhlbi-sleep-duration",
                "nhlbi-healthy-sleep-habits",
                "nhlbi-insomnia-diagnosis",
                "cdc-sleep-adults",
            },
        )
        for source in self.journal.sources():
            self.assertTrue(source["publisher"])
            self.assertTrue(source["title"])
            self.assertTrue(source["supports"])

    def test_persistence_across_instances_and_privacy_note(self) -> None:
        dream = self.journal.add_dream("Mountain", "Snow on the ridge.")
        self.journal.add_sleep("2026-12-20", 7.5)
        other = SleepJournal(self.root)
        self.assertEqual(other.list_dreams()[0]["id"], dream["id"])
        self.assertEqual(other.list_sleep()[0]["hours"], 7.5)
        state = self.root / ".offgrid" / "field" / "sleep.json"
        self.assertTrue(state.is_file())
        text = state.read_text(encoding="utf-8")
        self.assertIn("Mountain", text)
        self.assertIn("unencrypted", field_sleep.PRIVACY_NOTE.lower())
        self.assertIn("does not sync or upload", field_sleep.PRIVACY_NOTE)
        self.assertNotIn("http://", field_sleep.PRIVACY_NOTE)

    def test_module_has_no_network_imports(self) -> None:
        source = Path(field_sleep.__file__).read_text(encoding="utf-8")
        for needle in ("import urllib", "import requests", "import socket", "import http.client", "from urllib", "from http"):
            with self.subTest(needle=needle):
                self.assertNotIn(needle, source)


class SleepCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.parser = argparse.ArgumentParser(prog="offgrid sleep")
        field_sleep.add_arguments(self.parser)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def run_cli(self, *argv):
        args = self.parser.parse_args(list(argv) + ["--workspace", str(self.root)])
        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = field_sleep.handle_cli(args)
        return code, out.getvalue(), err.getvalue()

    def test_cli_json_flow(self) -> None:
        code, out, _ = self.run_cli(
            "dream-add",
            "--title",
            "First snow",
            "--text",
            "Snow fell on the garden.",
            "--date",
            "2026-12-21",
            "--tag",
            "winter",
            "--mood",
            "peaceful",
            "--json",
        )
        self.assertEqual(code, 0, out)
        dream = json.loads(out)
        self.assertEqual(dream["title"], "First snow")
        code, out, _ = self.run_cli("dream-list", "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["count"], 1)
        code, out, _ = self.run_cli("dream-search", "GARDEN", "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["count"], 1)
        code, out, _ = self.run_cli("dream-show", dream["id"], "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["id"], dream["id"])
        code, out, _ = self.run_cli("sleep-add", "--date", "2026-12-20", "--hours", "5.5", "--quality", "3", "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["hours"], 5.5)
        code, out, _ = self.run_cli("sleep-list", "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["count"], 1)
        code, out, _ = self.run_cli("summary", "--json")
        self.assertEqual(code, 0, out)
        summary = json.loads(out)
        self.assertEqual(summary["dreams"], 1)
        self.assertEqual(summary["sleep_logs"], 1)
        self.assertEqual(summary["sleep"]["average_hours"], 5.5)
        code, out, _ = self.run_cli("coach", "--json")
        self.assertEqual(code, 1, out)
        coach = json.loads(out)
        self.assertEqual(coach["level"], "warning")
        self.assertTrue(coach["alerts"])
        code, out, _ = self.run_cli("habits", "--json")
        self.assertEqual(code, 0, out)
        self.assertGreaterEqual(len(json.loads(out)["habits"]), 6)
        code, out, _ = self.run_cli("sources", "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(json.loads(out)["sources"]), 4)

    def test_cli_plain_coach_and_bad_input(self) -> None:
        code, out, _ = self.run_cli("sleep-add", "--date", "2026-12-20", "--hours", "8")
        self.assertEqual(code, 0, out)
        code, out, _ = self.run_cli("coach")
        self.assertEqual(code, 0, out)
        self.assertIn("Sleep coach level: none", out)
        self.assertIn("Get help:", out)
        code, out, _ = self.run_cli("sleep-add", "--date", "2026-12-21", "--hours", "30")
        self.assertEqual(code, 2, out)
        self.assertIn("Sleep journal could not finish", out)
        code, out, _ = self.run_cli("dream-show", "missing", "--json")
        self.assertEqual(code, 2, out)


if __name__ == "__main__":
    unittest.main()
