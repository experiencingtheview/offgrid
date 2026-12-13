"""Memory insights: find repeated lessons without a model or network."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from offgrid.memory import MemoryStore

REPO_ROOT = Path(__file__).resolve().parent.parent


class MemoryInsightsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = MemoryStore(Path(self.temp.name) / "memory.db")
        self.addCleanup(self.store.close)

    def test_finds_repeated_words_phrases_and_flags(self):
        self.store.remember(
            "Run the test suite before you commit",
            kind="lesson",
            source="run",
        )
        self.store.remember(
            "The test suite times out on Windows",
            kind="warning",
            source="run",
        )
        self.store.remember(
            "Fix the failed test before the next run",
            kind="correction",
            source="run",
        )
        self.store.remember(
            "The roof solar panel needs a bracket",
            kind="fact",
            source="user",
        )

        report = self.store.insights()
        terms = {row["term"]: row["lessons"] for row in report["top_terms"]}
        phrases = {row["phrase"]: row["lessons"] for row in report["top_phrases"]}
        flagged = " ".join(row["text"] for row in report["flagged"])

        self.assertEqual(report["accepted"], 4)
        self.assertEqual(report["pending"], 0)
        self.assertGreaterEqual(terms.get("test", 0), 3)
        self.assertIn("test suite", phrases)
        self.assertIn("times out", flagged)
        self.assertIn("failed test", flagged)
        self.assertIn("test suite times out", flagged)

    def test_totals_are_not_limited_to_the_scan_window(self):
        for index in range(501):
            self.store.remember(
                f"Lesson {index} reports a test timeout",
                kind="lesson",
                source="run",
            )

        report = self.store.insights()
        self.assertEqual(report["accepted"], 501)
        self.assertEqual(report["scanned"], 500)
        self.assertTrue(report["truncated"])
        self.assertEqual(report["scan_limit"], 500)

    def test_pending_lessons_are_counted_and_can_be_excluded(self):
        self.store.remember("The generator needs a transfer switch", kind="warning")
        self.store.remember(
            "A transfer switch stops backfeeding",
            kind="lesson",
            status="pending",
        )

        with_pending = self.store.insights()
        without_pending = self.store.insights(include_pending=False)
        self.assertEqual(with_pending["pending"], 1)
        self.assertEqual(without_pending["pending"], 0)
        self.assertEqual(without_pending["accepted"], 1)

    def test_insights_are_json_through_the_cli(self):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(REPO_ROOT)
        env["NO_COLOR"] = "1"
        workspace = Path(self.temp.name) / "workspace"
        workspace.mkdir()
        env["OFFGRID_HOME"] = str(Path(self.temp.name) / "home")
        proc = subprocess.run(
            [sys.executable, "-m", "offgrid", "memory", "insights", "--json"],
            cwd=str(workspace),
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=90,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["accepted"], 0)
        self.assertEqual(payload["top_terms"], [])
        self.assertEqual(payload["flagged"], [])


if __name__ == "__main__":
    unittest.main()
