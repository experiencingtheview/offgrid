"""The researched mechanic knowledge pack stays cited and review-gated."""

from __future__ import annotations

import tempfile
import unittest
import urllib.parse
from pathlib import Path

from offgrid.mechanic_knowledge import (
    KNOWLEDGE,
    SOURCES,
    lessons,
    source_rows,
    train,
)

ALLOWED_DOMAINS = (
    "cdc.gov",
    "cpsc.gov",
    "ecfr.gov",
    "foodsafety.gov",
    "nhtsa.gov",
    "vpic.nhtsa.dot.gov",
    "osha.gov",
    "usfa.fema.gov",
    "epa.gov",
    "ford.com",
    "toyota.com",
    "chevrolet.com",
    "gmc.com",
    "buick.com",
    "cadillac.com",
    "honda.com",
    "nissanusa.com",
    "cummins.com",
    "generac.com",
    "whirlpool.com",
    "geappliances.com",
    "samsung.com",
    "lg.com",
)


class MechanicKnowledgeTests(unittest.TestCase):
    def test_every_lesson_has_a_secure_official_source_and_short_text(self):
        self.assertGreaterEqual(len(KNOWLEDGE), 30)
        slugs = {row["slug"] for row in lessons()}
        self.assertEqual(len(slugs), len(KNOWLEDGE))
        for item in KNOWLEDGE:
            self.assertLessEqual(len(item.text), 320, item.slug)
            self.assertTrue(item.source in SOURCES, item.slug)
            parsed = urllib.parse.urlsplit(SOURCES[item.source].url)
            self.assertEqual(parsed.scheme, "https", item.source)
            host = (parsed.hostname or "").lower()
            self.assertTrue(
                any(host == domain or host.endswith("." + domain) for domain in ALLOWED_DOMAINS),
                f"unverified source host for {item.slug}: {host}",
            )

    def test_source_rows_are_stable_and_named(self):
        rows = source_rows()
        self.assertGreaterEqual(len(rows), 20)
        self.assertEqual(len({row["id"] for row in rows}), len(rows))
        for row in rows:
            self.assertTrue(row["publisher"])
            self.assertTrue(row["title"])
            self.assertTrue(row["url"].startswith("https://"))

    def test_training_stores_pending_lessons_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / "memory.db"
            result = train(db)
            self.assertEqual(result["available"], len(KNOWLEDGE))
            self.assertEqual(result["stored"], len(KNOWLEDGE))
            self.assertEqual(result["pending"], len(KNOWLEDGE))
            self.assertFalse(result["accepted"])
            self.assertTrue(db.is_file())

            again = train(db)
            self.assertEqual(again["pending"], len(KNOWLEDGE))
            self.assertEqual(again["stored"], 0)

    def test_explicit_accept_moves_lessons_out_of_the_review_queue(self):
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / "memory.db"
            train(db)
            result = train(db, accept=True)
            self.assertEqual(result["pending"], 0)
            self.assertTrue(result["accepted"])

    def test_missing_memory_parent_is_created(self):
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / "nested" / "memory.db"
            result = train(db)
            self.assertTrue(db.is_file())
            self.assertGreater(result["pending"], 0)


if __name__ == "__main__":
    unittest.main()
