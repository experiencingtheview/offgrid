"""Tests for the offline Spanish language lab in the Learning Center."""

from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from offgrid import language_catalog, language_course, language_packs, phrasebook, translate
from offgrid.control_route_policy import ALLOWED_GET_PATHS, ALLOWED_POST_PATHS
from offgrid.language_course import LanguageCourse, MESH_MAX_BYTES
from offgrid.learning_game import LearningError, LearningGame, LearningStore
from tests.test_control_followups import FollowupCase, _get, _post

ROOT = Path(__file__).resolve().parents[1]
CONTROL = ROOT / "offgrid" / "web" / "control"


class LanguageCourseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-language-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.now = [1_700_000_000.0]
        self.clock = lambda: self.now[0]
        self.store = LearningStore(self.root, clock=self.clock)
        language_packs.apply_selection(self.root, language_packs.available_codes())
        self.course = LanguageCourse(self.store, clock=self.clock)
        self.catalog = self.course.catalog()

    def answer_all(self, lesson):
        results = []
        for index, step in enumerate(lesson["steps"]):
            results.append(self.course.answer(lesson["lesson_id"], index, step["answer"]))
        return results

    def test_course_uses_every_verified_phrasebook_phrase_and_mesh_limit(self):
        self.assertEqual(len(language_course.ALL_PHRASES), len(phrasebook.PHRASES))
        self.assertEqual(len(language_course.ALL_PHRASES), 33)
        self.assertEqual(
            {row["id"] for row in language_course.ALL_PHRASES},
            {row["id"] for row in phrasebook.PHRASES},
        )
        self.assertEqual(MESH_MAX_BYTES, translate.MESH_MAX_BYTES)
        self.assertEqual(MESH_MAX_BYTES, 200)
        for row in language_course.ALL_PHRASES:
            stored = phrasebook.get_phrase(row["id"])
            self.assertEqual(row["en"], stored["en"])
            self.assertEqual(row["es"], stored["es"])
            self.assertEqual(row["say"], stored["say"])
            self.assertTrue(row["say"], row["id"])
            self.assertEqual(row["mesh_bytes"], len(row["es"].encode("utf-8")))
            self.assertTrue(row["mesh_fits"], row["id"])
            self.assertLessEqual(row["mesh_bytes"], 200)
        covered = {category for group in language_course.GROUPS for category in group["categories"]}
        self.assertEqual(covered, {item["id"] for item in phrasebook.CATEGORIES})
        overview = self.course.overview()
        self.assertTrue(overview["ok"])
        self.assertEqual(overview["mastery"]["total"], 33)
        self.assertEqual(sum(group["total"] for group in overview["groups"]), 33)
        self.assertTrue(overview["mesh_text"]["all_phrases_fit"])
        self.assertEqual(overview["phrasebook"]["reviewed_at"], phrasebook.REVIEWED_AT)
        self.assertEqual(len(overview["units"]), 4)
        lesson_ids = [
            lesson["id"]
            for unit in overview["units"]
            for lesson in unit["lessons"]
        ]
        self.assertEqual(len(lesson_ids), len(set(lesson_ids)))
        unit_phrase_ids = [
            phrase_id
            for unit in overview["units"]
            for lesson in unit["lessons"]
            for phrase_id in lesson["phrase_ids"]
        ]
        self.assertEqual(len(unit_phrase_ids), 33)
        self.assertEqual(set(unit_phrase_ids), {row["id"] for row in language_course.ALL_PHRASES})

    def test_daily_lesson_is_short_and_includes_all_four_skill_styles(self):
        lesson = self.course.start_lesson("daily")
        self.assertEqual(lesson["mode"], "daily")
        self.assertLessEqual(len(lesson["steps"]), language_course.DAILY_TARGET)
        self.assertGreaterEqual(len(lesson["steps"]), 4)
        skills = {step["skill"] for step in lesson["steps"]}
        self.assertEqual(skills, {"reading", "writing", "listening", "speaking"})
        self.assertEqual(
            len({step["phrase_id"] for step in lesson["steps"]}),
            len(lesson["steps"]),
        )
        for step in lesson["steps"]:
            self.assertEqual(step["type"], "language")
            self.assertTrue(step["prompt"])
            self.assertTrue(step["answer"])
            self.assertGreater(step["xp"], 0)
            self.assertIn(step["phrase_id"], language_course.PHRASE_BY_ID)
        honesty = lesson["honesty"]["drills"]
        self.assertEqual(honesty["reading"]["status"], "offline")
        self.assertEqual(honesty["writing"]["status"], "offline")
        self.assertIs(honesty["reading"]["verified_on_phone"], True)
        self.assertIs(honesty["writing"]["verified_on_phone"], True)
        self.assertIs(honesty["listening"]["verified_on_phone"], False)
        self.assertIs(honesty["speaking"]["verified_on_phone"], False)
        overview_honesty = self.course.overview()["honesty"]["drills"]
        for skill in ("reading", "writing", "listening", "speaking"):
            self.assertIs(honesty[skill]["verified_on_phone"], overview_honesty[skill]["verified_on_phone"])
        self.assertEqual(honesty["speaking"]["speech_recognition"], "not available; unverified")
        self.assertIn("not verified", lesson["honesty"]["phone_note"])
        self.assertIn("checked in a real Android phone browser", lesson["honesty"]["phone_note"])
        writing = [step for step in lesson["steps"] if step["skill"] == "writing"][0]
        self.assertEqual(writing["mesh_limit_bytes"], 200)
        self.assertLessEqual(writing["mesh_bytes"], 200)
        self.assertIn("mesh text", writing["hint"])

    def test_language_drills_work_with_sockets_blocked(self):
        blocked = AssertionError("language path tried to open a network socket")
        with mock.patch("socket.socket", side_effect=blocked), mock.patch(
            "socket.create_connection", side_effect=blocked
        ):
            overview = self.course.overview()
            lesson = self.course.start_lesson("daily")
            results = self.answer_all(lesson)
            after = self.course.overview()
        self.assertTrue(overview["honesty"]["offline"])
        self.assertTrue(results[-1]["completed"])
        self.assertEqual(after["mastery"]["touched"], len(lesson["steps"]))
        self.assertGreater(after["progress"]["xp"], 0)
        source = (ROOT / "offgrid" / "language_course.py").read_text(encoding="utf-8")
        for forbidden in ("requests", "httpx", "aiohttp", "urllib.request", "socket.socket"):
            self.assertNotIn(forbidden, source)

    def test_grading_covers_reading_listening_writing_speaking(self):
        lesson = self.course.start_lesson("group", "emergency", limit=4)
        steps = lesson["steps"]
        self.assertEqual(
            [step["skill"] for step in steps],
            ["reading", "listening", "writing", "speaking"],
        )
        reading = steps[0]
        wrong = next(option for option in reading["options"] if option != reading["answer"])
        result = self.course.answer(lesson["lesson_id"], 0, wrong)
        self.assertFalse(result["correct"])
        self.assertEqual(result["phrase"]["status"], "learning")
        result = self.course.answer(lesson["lesson_id"], 0, reading["answer"])
        self.assertTrue(result["correct"])
        self.assertGreater(result["xp_awarded"], 0)
        duplicate = self.course.answer(lesson["lesson_id"], 0, reading["answer"])
        self.assertTrue(duplicate["duplicate"])
        self.assertEqual(duplicate["xp_awarded"], 0)

        listening = steps[1]
        self.assertIn(listening["answer"], listening["options"])
        self.assertTrue(listening["audio_text"])
        self.assertTrue(listening["say"])
        result = self.course.answer(lesson["lesson_id"], 1, listening["answer"])
        self.assertTrue(result["correct"])

        writing = steps[2]
        target = writing["answer"]
        plain = phrasebook._fold(target)
        plain = re.sub(r"[^a-z0-9\s]", " ", plain)
        plain = re.sub(r"\s+", " ", plain).strip()
        self.assertNotEqual(plain, target)
        result = self.course.answer(lesson["lesson_id"], 2, plain)
        self.assertTrue(result["correct"])
        self.assertIn("Exact spelling", result["accent_note"])
        self.assertTrue(result["accent_note"].startswith("Exact spelling:"))
        self.assertNotIn("Correct. Correct.", result["feedback"] + " " + result["accent_note"])
        self.assertNotIn("..", result["explanation"])

        speaking = steps[3]
        result = self.course.answer(lesson["lesson_id"], 3, "no")
        self.assertFalse(result["correct"])
        self.assertEqual(result["phrase"]["interval_days"], 1)
        result = self.course.answer(lesson["lesson_id"], 3, "yes")
        self.assertTrue(result["correct"])
        self.assertTrue(result["self_reported"])
        self.assertTrue(result["completed"])
        self.assertTrue(result["lesson"]["steps"])

        other = self.course.start_lesson("group", "safety", limit=3)
        writing_step = other["steps"][2]
        self.assertEqual(writing_step["skill"], "writing")
        wrong_write = self.course.answer(other["lesson_id"], 2, "totally wrong words")
        self.assertFalse(wrong_write["correct"])
        self.assertEqual(wrong_write["phrase"]["interval_days"], 1)
        self.assertIn("Not quite", wrong_write["feedback"])

    def test_spaced_repetition_schedules_reviews_and_reaches_mastery(self):
        lesson = self.course.start_lesson("group", "emergency", limit=1)
        self.assertEqual(len(lesson["steps"]), 1)
        step = lesson["steps"][0]
        first = self.course.answer(lesson["lesson_id"], 0, step["answer"])
        self.assertTrue(first["correct"])
        phrase_id = step["phrase_id"]
        self.assertGreater(first["phrase"]["mastery"], 0.0)
        self.assertEqual(first["phrase"]["interval_days"], 2)
        self.assertTrue(first["phrase"]["next_review"])

        self.now[0] += 86400
        row = next(
            item for item in self.course.overview()["records"] if item["id"] == phrase_id
        )
        self.assertFalse(row["due"])
        self.assertEqual(row["status"], "learning")
        with self.assertRaises(LearningError):
            self.course.start_lesson("review")

        self.now[0] += 2 * 86400
        row = next(
            item for item in self.course.overview()["records"] if item["id"] == phrase_id
        )
        self.assertTrue(row["due"])
        self.assertEqual(row["status"], "due")
        review = self.course.start_lesson("review", limit=1)
        self.assertEqual(review["steps"][0]["phrase_id"], phrase_id)
        wrong = next(
            option
            for option in review["steps"][0]["options"]
            if option != review["steps"][0]["answer"]
        )
        result = self.course.answer(review["lesson_id"], 0, wrong)
        self.assertFalse(result["correct"])
        self.assertEqual(result["phrase"]["interval_days"], 1)
        self.assertLess(result["phrase"]["mastery"], first["phrase"]["mastery"])
        result = self.course.answer(review["lesson_id"], 0, review["steps"][0]["answer"])
        self.assertTrue(result["correct"])

        for _round in range(12):
            if self.course.overview()["mastery"]["mastered"] >= 1:
                break
            self.now[0] += 40 * 86400
            drill = self.course.start_lesson("review", limit=1)
            answered = self.course.answer(drill["lesson_id"], 0, drill["steps"][0]["answer"])
            self.assertTrue(answered["correct"])
        overview = self.course.overview()
        self.assertEqual(overview["mastery"]["mastered"], 1)
        row = next(item for item in overview["records"] if item["id"] == phrase_id)
        self.assertEqual(row["status"], "mastered")
        self.assertGreaterEqual(row["mastery"], 0.85)

    def test_streak_and_progress_are_stored_locally_and_shared(self):
        game = LearningGame(self.root, clock=self.clock)
        self.answer_all(self.course.start_lesson("daily"))
        state_file = self.root / ".offgrid" / "command-center" / "learning.json"
        self.assertTrue(state_file.is_file())
        saved = json.loads(state_file.read_text(encoding="utf-8"))
        self.assertIn("language", saved)
        self.assertEqual(saved["language"]["version"], language_course.STATE_VERSION)
        self.assertEqual(saved["language"]["selected"], "es")
        es_course = saved["language"]["courses"]["es"]
        self.assertTrue(es_course["records"])
        self.assertGreater(saved["progress"]["xp"], 0)
        self.assertEqual(saved["progress"]["streak_days"], 1)
        self.assertEqual(saved["progress"]["completed_lessons"], 1)
        self.assertEqual(es_course["daily"]["lessons_completed"], 1)
        overview = self.course.overview()
        self.assertTrue(overview["daily"]["done_today"])
        self.assertEqual(overview["progress"]["streak_days"], 1)
        self.assertEqual(overview["progress"]["language_lessons"], 1)

        self.now[0] += 86400
        self.answer_all(self.course.start_lesson("daily"))
        self.assertEqual(self.course.overview()["progress"]["streak_days"], 2)

        self.now[0] += 4 * 86400
        self.answer_all(self.course.start_lesson("daily"))
        self.assertEqual(self.course.overview()["progress"]["streak_days"], 1)

        saved["language"]["junk"] = {"bad": True}
        saved["language"]["courses"]["zz!"] = {"records": {"help": {"mastery": 1.0}}}
        saved["language"]["courses"]["es"]["records"]["help"]["mastery"] = 9
        state_file.write_text(json.dumps(saved), encoding="utf-8")
        exported = game.export_data()
        self.assertIn("language", exported)
        exported_es = exported["language"]["courses"]["es"]
        self.assertTrue(exported_es["records"])
        self.assertNotIn("junk", exported["language"])
        self.assertNotIn("zz!", exported["language"]["courses"])
        self.assertEqual(exported_es["records"]["help"]["mastery"], 1.0)
        game.reset_progress()
        overview = self.course.overview()
        self.assertEqual(overview["mastery"]["touched"], 0)
        self.assertEqual(overview["progress"]["xp"], 0)
        self.assertEqual(overview["progress"]["streak_days"], 0)
        self.assertEqual(overview["progress"]["language_lessons"], 0)
        game.delete_all(confirm=True)
        self.assertEqual(self.course.overview()["mastery"]["total"], 33)

    def test_limits_and_state_are_bounded(self):
        with self.assertRaises(LearningError):
            self.course.start_lesson("bogus")
        with self.assertRaises(LearningError):
            self.course.start_lesson("group", "unknown")
        with self.assertRaises(LearningError):
            self.course.start_lesson("daily", limit=99)
        with self.assertRaises(LearningError):
            self.course.start_lesson("daily", limit=True)
        lesson = self.course.start_lesson("daily")
        with self.assertRaises(LearningError):
            self.course.answer(lesson["lesson_id"], 99, "x")
        with self.assertRaises(LearningError):
            self.course.answer("wrong-id", 0, "x")
        with self.assertRaises(LearningError):
            self.course.answer(lesson["lesson_id"], 0, "x" * 201)
        normalized = language_course.normalize_language_state(
            {"records": {"help": {"mastery": 9, "attempts": "bad"}}, "active_lesson": {"lesson_id": "x"}}
        )
        migrated = normalized["courses"]["es"]
        self.assertEqual(migrated["records"]["help"]["mastery"], 1.0)
        self.assertEqual(migrated["records"]["help"]["attempts"], 0)
        self.assertIsNone(migrated["active_lesson"])
        self.assertEqual(normalized["selected"], "es")

    def test_every_registered_language_has_groups_coverage_and_honest_flags(self):
        all_codes = {item["id"] for item in phrasebook.PHRASES}
        script_ranges = {
            "zh": ((0x4E00, 0x9FFF),),
            "hi": ((0x0900, 0x097F),),
            "ar": ((0x0600, 0x06FF),),
            "bn": ((0x0980, 0x09FF),),
            "ru": ((0x0400, 0x04FF),),
            "ja": ((0x3040, 0x30FF), (0x4E00, 0x9FFF)),
            "ko": ((0xAC00, 0xD7AF),),
            "ur": ((0x0600, 0x06FF),),
        }
        expected_rtl = {"ar", "ur"}
        self.assertEqual(self.catalog.codes()[0], "es")
        for info in self.catalog.entries.values():
            code = info["code"]
            with self.subTest(language=code):
                overview = self.course.overview(code)
                self.assertIn(overview["selected_language"], self.catalog.codes())
                self.assertEqual(overview["course"]["target_language"], code)
                self.assertEqual(overview["course"]["direction"], "rtl" if code in expected_rtl else "ltr")
                self.assertEqual(overview["course"]["tiers_available"], [1])
                self.assertEqual([item["id"] for item in overview["course"]["tiers"]], [1, 2, 3, 4])
                self.assertEqual([item["available"] for item in overview["course"]["tiers"]], [True, False, False, False])
                self.assertEqual(overview["honesty"]["tiers_available"], [1])
                self.assertEqual(len(overview["groups"]), 4)
                self.assertTrue(all(group["total"] > 0 for group in overview["groups"]))
                rows = overview["records"]
                self.assertEqual(overview["mastery"]["total"], len(rows))
                self.assertEqual(sum(group["total"] for group in overview["groups"]), len(rows))
                self.assertEqual(len(overview["units"]), 4)
                ids = [row["id"] for row in rows]
                self.assertEqual(len(ids), len(set(ids)))
                self.assertTrue(set(ids) <= all_codes)
                targets = [row["target"] for row in rows]
                self.assertEqual(len(targets), len(set(targets)))
                listed = {item["code"]: item for item in overview["languages"]}
                self.assertEqual(listed[code]["phrase_count"], len(rows))
                if code in ("es", "en"):
                    self.assertEqual(set(ids), all_codes)
                    self.assertEqual(len(rows), 33)
                else:
                    self.assertEqual(set(ids), set(language_catalog.STARTER_PHRASE_IDS))
                    self.assertEqual(len(rows), len(language_catalog.STARTER_PHRASE_IDS))
                    self.assertEqual(overview["phrasebook"]["missing"], 33 - len(rows))
                    self.assertIn("unverified", overview["honesty"]["phone_note"])
                    self.assertIn("or tested on a phone", overview["honesty"]["phone_note"])
                    self.assertIn("not reviewed by a native speaker", overview["honesty"]["phone_note"])
                    self.assertNotIn("Listening uses the local voice", overview["honesty"]["phone_note"])
                    self.assertIn("pronunciation guide", overview["honesty"]["drills"]["listening"]["note"])
                    self.assertEqual(overview["honesty"]["drills"]["listening"]["status"], "pronunciation-guide-only")
                for row in rows:
                    self.assertEqual(row["language"], code)
                    self.assertTrue(row["target"].strip())
                    self.assertTrue(row["en"].strip())
                    if code != "en":
                        self.assertNotEqual(phrasebook._fold(row["target"]), phrasebook._fold(row["en"]))
                    self.assertTrue(row["say"].strip())
                    self.assertFalse(any(ch.isdigit() for ch in row["say"]))
                    self.assertNotIn("<", row["target"])
                    self.assertNotIn(">", row["target"])
                    self.assertTrue(row["mesh_fits"], row["id"])
                    self.assertLessEqual(row["mesh_bytes"], 200)
                    self.assertEqual(row["mesh_bytes"], len(row["target"].encode("utf-8")))
                if code in script_ranges:
                    ranges = script_ranges[code]
                    self.assertTrue(any(
                        any(lo <= ord(ch) <= hi for ch in row["target"] for lo, hi in ranges)
                        for row in rows
                    ), code)
                honesty = overview["honesty"]
                drills = honesty["drills"]
                if code == "es":
                    self.assertIs(drills["reading"]["verified_on_phone"], True)
                    self.assertIs(drills["writing"]["verified_on_phone"], True)
                else:
                    for skill in ("reading", "writing", "listening", "speaking"):
                        self.assertIs(drills[skill]["verified_on_phone"], False)
                self.assertIs(drills["listening"]["verified_on_phone"], False)
                self.assertIs(drills["speaking"]["verified_on_phone"], False)
                for marker in ("voice_playback", "speech_recognition", "model_translation"):
                    self.assertEqual(honesty[marker]["status"], "unverified")
                    self.assertIs(honesty[marker]["verified_on_phone"], False)
                    self.assertIs(honesty[marker]["verified_for_language"], False)
                    self.assertEqual(honesty[marker]["language"], code)
                lesson = self.course.start_lesson("group", "safety", limit=3, language=code)
                self.assertEqual(lesson["target_language"], code)
                self.assertEqual(lesson["direction"], "rtl" if code in expected_rtl else "ltr")
                self.assertEqual(len(lesson["steps"]), 3)
                self.assertEqual([step["skill"] for step in lesson["steps"]], ["reading", "listening", "writing"])
                for step in lesson["steps"]:
                    self.assertIn(step["phrase_id"], ids)
                    if code != "es" and overview["base_language"] != "es":
                        self.assertNotIn("Spanish", step["prompt"])
                        self.assertNotIn("Spanish", step["hint"])
                        self.assertNotIn("Spanish", step["explanation"])
                writing = lesson["steps"][2]
                answer = self.course.answer(lesson["lesson_id"], 2, writing["answer"])
                self.assertTrue(answer["correct"], code)
                self.assertEqual(answer["progress"]["language"], code)
                self.assertGreater(answer["xp_awarded"], 0)
                self.assertEqual(lesson["honesty"]["language"], code)

    def test_progress_is_separate_per_language_and_shares_xp_streak(self):
        codes = [code for code in self.catalog.codes() if code != "es"]
        if not codes:
            self.skipTest("only Spanish is registered yet")
        other = "zh"
        es_lesson = self.course.start_lesson("daily", language="es")
        for index, step in enumerate(es_lesson["steps"]):
            result = self.course.answer(es_lesson["lesson_id"], index, step["answer"])
        self.assertTrue(result["completed"])
        self.assertEqual(result["progress"]["xp"], 80)
        self.assertEqual(result["progress"]["streak_days"], 1)
        other_overview = self.course.overview(other)
        self.assertEqual(other_overview["mastery"]["touched"], 0)
        self.assertEqual(other_overview["daily"]["lessons_completed"], 0)
        self.assertEqual(other_overview["progress"]["xp"], 80)
        self.assertEqual(other_overview["progress"]["language_lessons"], 0)

        other_lesson = self.course.start_lesson("daily", language=other)
        self.assertEqual(other_lesson["target_language"], other)
        for index, step in enumerate(other_lesson["steps"]):
            result = self.course.answer(other_lesson["lesson_id"], index, step["answer"])
        self.assertTrue(result["completed"])
        self.assertEqual(result["progress"]["xp"], 160)
        self.assertEqual(result["progress"]["streak_days"], 1)
        self.assertEqual(result["progress"]["total"], len(self.catalog.phrases(other)))
        self.assertEqual(result["progress"]["daily"]["lessons_completed"], 1)
        self.assertEqual(result["progress"]["language_lessons"], 1)

        es_overview = self.course.overview("es")
        other_overview = self.course.overview(other)
        self.assertEqual(es_overview["mastery"]["touched"], len(es_lesson["steps"]))
        self.assertEqual(es_overview["daily"]["lessons_completed"], 1)
        self.assertEqual(other_overview["mastery"]["touched"], len(other_lesson["steps"]))
        self.assertEqual(other_overview["daily"]["lessons_completed"], 1)
        self.assertEqual(es_overview["progress"]["xp"], 160)
        self.assertEqual(other_overview["progress"]["xp"], 160)
        state_file = self.root / ".offgrid" / "command-center" / "learning.json"
        saved = json.loads(state_file.read_text(encoding="utf-8"))
        courses = saved["language"]["courses"]
        self.assertIn("es", courses)
        self.assertIn(other, courses)
        self.assertEqual(len(courses["es"]["records"]), len(es_lesson["steps"]))
        self.assertEqual(len(courses[other]["records"]), len(other_lesson["steps"]))
        self.assertEqual(
            set(courses["es"]["records"]),
            {step["phrase_id"] for step in es_lesson["steps"]},
        )
        self.assertEqual(
            set(courses[other]["records"]),
            {step["phrase_id"] for step in other_lesson["steps"]},
        )
        self.assertEqual(saved["language"]["selected"], other)
        viewed = self.course.overview("es")
        self.assertEqual(viewed["course"]["target_language"], "es")
        self.assertEqual(viewed["selected_language"], other)
        resumed = self.course.start_lesson("daily")
        self.assertEqual(resumed["target_language"], other)
        with self.assertRaises(LearningError):
            self.course.answer("language-missing", 0, "x")

    def test_legacy_single_course_state_migrates_to_spanish(self):
        today = language_course._today(self.clock)
        state = self.store.load()
        state["progress"].update({"xp": 160, "completed_lessons": 2, "streak_days": 1, "last_completed_date": today})
        state["language"] = {
            "version": 1,
            "target": "es",
            "records": {
                "help": {
                    "mastery": 0.6,
                    "attempts": 2,
                    "correct": 2,
                    "wrong": 0,
                    "interval_days": 4,
                    "next_review": "2027-01-05T00:00:00Z",
                    "last_seen": "2026-12-31T00:00:00Z",
                    "last_result": "correct",
                }
            },
            "skills": {"reading": {"attempts": 2, "correct": 2, "wrong": 0}},
            "history": [
                {
                    "lesson_id": "language-old",
                    "mode": "daily",
                    "group": "",
                    "title": "Daily Spanish lesson",
                    "phrase_ids": ["help"],
                    "steps": 1,
                    "xp": 30,
                    "wrong": 0,
                    "completed_at": "2026-12-31T00:00:00Z",
                }
            ],
            "active_lesson": None,
            "daily": {"date": today, "lessons_completed": 1, "target": 1},
        }
        state["junk"] = {"drop": True}
        self.store.save(state)
        overview = self.course.overview()
        self.assertEqual(overview["selected_language"], "es")
        self.assertEqual(overview["progress"]["xp"], 160)
        self.assertEqual(overview["mastery"]["touched"], 1)
        self.assertEqual(overview["daily"]["lessons_completed"], 1)
        row = next(item for item in overview["records"] if item["id"] == "help")
        self.assertEqual(row["mastery"], 0.6)
        exported = LearningGame(self.root, clock=self.clock).export_data()
        self.assertEqual(exported["language"]["version"], language_course.STATE_VERSION)
        self.assertEqual(exported["language"]["selected"], "es")
        self.assertEqual(exported["language"]["courses"]["es"]["records"]["help"]["mastery"], 0.6)
        self.assertNotIn("junk", exported["language"])

    def test_registry_order_and_language_metadata(self):
        expected = (
            "es", "en", "zh", "hi", "fr", "ar", "bn", "pt", "ru",
            "de", "ja", "it", "ko", "tr", "vi", "id", "ur", "pl",
        )
        self.assertEqual(self.catalog.codes(), expected)
        native_names = {
            "es": "Español", "en": "English", "zh": "中文", "hi": "हिन्दी", "fr": "Français",
            "ar": "العربية", "bn": "বাংলা", "pt": "Português", "ru": "Русский",
            "de": "Deutsch", "ja": "日本語", "it": "Italiano", "ko": "한국어",
            "tr": "Türkçe", "vi": "Tiếng Việt", "id": "Bahasa Indonesia",
            "ur": "اردو", "pl": "Polski",
        }
        best = tuple(item["id"] for item in phrasebook.PHRASES)
        for code in expected:
            info = self.catalog.info(code)
            self.assertEqual(info["native_name"], native_names[code])
            self.assertEqual(info["direction"], "rtl" if code in {"ar", "ur"} else "ltr")
            self.assertEqual(info["tiers_available"], [1])
            self.assertFalse(info["is_core"])
            if code == "es":
                self.assertEqual(info["content_status"], "phrasebook-reviewed")
                self.assertEqual(len(self.catalog.phrases(code)), 33)
            elif code == "en":
                self.assertEqual(info["content_status"], "phrasebook-source-language")
                self.assertEqual(len(self.catalog.phrases(code)), 33)
            else:
                self.assertEqual(info["content_status"], "starter-set-dictionary-checked")
                self.assertEqual(info["pack_format"], language_packs.PACK_FORMAT)
                self.assertEqual(len(self.catalog.phrases(code)), 12)
                self.assertEqual(self.catalog.missing_ids(code, best), [item["id"] for item in phrasebook.PHRASES if item["id"] not in language_catalog.STARTER_PHRASE_IDS])
        self.assertIsNone(self.catalog.info("zz"))
        self.assertEqual(sum(len(self.catalog.phrases(code)) for code in expected), 258)

    def test_text_normalization_handles_scripts_and_rtl(self):
        norm = language_course._norm_text
        self.assertEqual(norm("Llame a la policía.", "es"), norm("llame a la policia", "es"))
        self.assertTrue(norm("救命！", "zh"))
        self.assertEqual(norm("救 命", "zh"), norm("救命", "zh"))
        self.assertNotEqual(norm("が", "ja"), norm("か", "ja"))
        self.assertNotEqual(norm("मैं", "hi"), norm("म", "hi"))
        self.assertTrue(norm("সাহায্য", "bn"))
        self.assertEqual(norm("أَنا", "ar"), norm("انا", "ar"))
        self.assertEqual(norm("أنا", "ar"), norm("انا", "ar"))
        self.assertEqual(norm("مُدَد", "ur"), norm("مدد", "ur"))
        for code in self.catalog.codes():
            for row in self.catalog.phrases(code):
                self.assertTrue(norm(row["target"], code), (code, row["id"]))


class LanguagePackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-packs-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "workspace"
        self.root.mkdir()
        self.clock = lambda: 1_700_000_000.0
        self.store = LearningStore(self.root, clock=self.clock)
        self.course = LanguageCourse(self.store, clock=self.clock)

    def test_base_install_keeps_languages_optional_until_chosen(self):
        overview = self.course.overview()
        self.assertTrue(overview["empty"])
        self.assertIsNone(overview["course"])
        self.assertEqual(overview["languages"], [])
        self.assertEqual(overview["base_language"], "en")
        payload = overview["language_packs"]
        self.assertIsNone(payload["core"])
        self.assertEqual(payload["installed"], [])
        self.assertEqual(payload["install_language"], "en")
        self.assertEqual(len(payload["packs"]), 18)
        for pack in payload["packs"]:
            self.assertFalse(pack["installed"])
            self.assertFalse(pack["core"])
            self.assertEqual(pack["tiers_available"], [1])
            self.assertRegex(pack["size_text"], r"^(about \d+ KB|about \d+\.\d MB|\d+ bytes)$")
            self.assertEqual([item["id"] for item in pack["tiers"]], [1, 2, 3, 4])
            self.assertEqual([item["available"] for item in pack["tiers"]], [True, False, False, False])
            for tier in pack["tiers"][1:]:
                self.assertIn("no verified tier", tier["note"].lower())
            expected_status = (
                "phrasebook-reviewed" if pack["code"] == "es"
                else "phrasebook-source-language" if pack["code"] == "en"
                else "starter-set-dictionary-checked"
            )
            self.assertEqual(pack["content_status"], expected_status)
        self.assertFalse(language_packs.installed_dir(self.root).exists())
        with self.assertRaises(LearningError) as caught:
            self.course.overview("zh")
        self.assertIn("not installed", str(caught.exception).lower())
        with self.assertRaises(LearningError):
            self.course.start_lesson("daily", language="zh")
        self.assertNotIn("zh", language_packs.installed_codes(self.root))

    def test_shipped_pack_files_are_data_only_with_empty_deeper_tiers(self):
        pack_dir = ROOT / "language-packs"
        files = sorted(pack_dir.glob("*"))
        self.assertEqual(len(files), 18)
        self.assertTrue(all(path.suffix == ".json" for path in files))
        order = []
        for path in files:
            raw = json.loads(path.read_text(encoding="utf-8"))
            pack = language_packs.parse_pack(raw)
            self.assertEqual(path.stem, pack["code"])
            self.assertEqual(pack["format"], language_packs.PACK_FORMAT)
            self.assertEqual(pack["tiers"]["1"]["title"], "Survival phrases")
            if path.stem in ("es", "en"):
                self.assertEqual(len(pack["tiers"]["1"]["phrases"]), 33)
            else:
                self.assertEqual(
                    set(pack["tiers"]["1"]["phrases"]),
                    set(language_catalog.STARTER_PHRASE_IDS),
                )
            self.assertEqual(pack["tiers"]["2"]["vocabulary"], [])
            self.assertEqual(pack["tiers"]["2"]["sentence_building"], [])
            self.assertEqual(pack["tiers"]["3"]["grammar"], [])
            self.assertEqual(pack["tiers"]["3"]["conversation"], [])
            self.assertEqual(pack["tiers"]["4"]["dialogues"], [])
            self.assertEqual(pack["tiers"]["4"]["listening"], [])
            self.assertEqual(pack["tiers"]["4"]["free_form"], [])
            self.assertIn("no verified tier 2 content", pack["tiers"]["2"]["note"].lower())
            self.assertIn("no verified tier 3 content", pack["tiers"]["3"]["note"].lower())
            self.assertIn("no verified tier 4 content", pack["tiers"]["4"]["note"].lower())
            self.assertEqual(language_packs.tiers_available(pack), [1])
            order.append((pack["order"], pack["code"]))
        self.assertEqual(
            [code for _order, code in sorted(order)],
            [
                "es", "en", "zh", "hi", "fr", "ar", "bn", "pt", "ru",
                "de", "ja", "it", "ko", "tr", "vi", "id", "ur", "pl",
            ],
        )
        catalog_source = (ROOT / "offgrid" / "language_catalog.py").read_text(encoding="utf-8")
        for marker in ("Mandarin", "Bonjour", "救命", "مرحبا"):
            self.assertNotIn(marker, catalog_source)

    def test_pack_format_accepts_tier_two_and_three_content_without_restructuring(self):
        raw = json.loads((ROOT / "language-packs" / "fr.json").read_text(encoding="utf-8"))
        raw = copy.deepcopy(raw)
        raw["code"] = "eo"
        raw["order"] = 50
        raw["name"] = "Esperanto"
        raw["native_name"] = "Esperanto"
        raw["tiers"]["2"] = {
            "vocabulary": [{"term": "akvo", "translation": "water", "say": "AHK-voh"}],
            "sentence_building": [
                {
                    "prompt": "I need water.",
                    "target": "Mi bezonas akvon.",
                    "pieces": ["Mi", "bezonas", "akvon."],
                    "answer": "Mi bezonas akvon.",
                }
            ],
        }
        raw["tiers"]["3"] = {
            "grammar": [
                {
                    "title": "Present tense",
                    "explanation": "Verbs end in -as.",
                    "examples": [{"target": "Mi parolas.", "en": "I speak."}],
                }
            ],
            "conversation": [
                {
                    "title": "At the market",
                    "turns": [
                        {"role": "learner", "target": "Kiom kostas?", "en": "How much does it cost?"}
                    ],
                }
            ],
        }
        pack = language_packs.parse_pack(raw)
        self.assertEqual(language_packs.tiers_available(pack), [1])
        self.assertEqual(language_packs.tier_content_ids(pack), [1, 2, 3])
        statuses = language_packs.tier_status(pack)
        self.assertEqual([item["available"] for item in statuses], [True, False, False, False])
        self.assertEqual([item["content_present"] for item in statuses], [True, True, True, False])
        self.assertEqual([item["drills"] for item in statuses], [True, False, False, False])
        self.assertIn("not implemented", statuses[1]["note"].lower())
        bad = copy.deepcopy(raw)
        bad["tiers"]["2"]["vocabulary"] = [{"term": "akvo"}]
        with self.assertRaises(language_packs.PackError):
            language_packs.parse_pack(bad)
        bad = copy.deepcopy(raw)
        bad["tiers"]["3"]["grammar"] = [{"title": "Only title"}]
        with self.assertRaises(language_packs.PackError):
            language_packs.parse_pack(bad)
        bad = copy.deepcopy(raw)
        bad["format"] = "offgrid.language-pack/9"
        with self.assertRaises(language_packs.PackError):
            language_packs.parse_pack(bad)
        bad = copy.deepcopy(raw)
        bad["code"] = "e"
        with self.assertRaises(language_packs.PackError):
            language_packs.parse_pack(bad)
        bad = copy.deepcopy(raw)
        bad["tiers"]["1"]["phrases"]["help"]["text"] = "x" * 250
        with self.assertRaises(language_packs.PackError):
            language_packs.parse_pack(bad)

    def test_install_remove_reinstall_keeps_progress_and_active_lesson(self):
        language_packs.apply_selection(self.root, ["fr"])
        state_file = self.root / ".offgrid" / "command-center" / "learning.json"
        lesson = self.course.start_lesson("daily", language="fr")
        first = lesson["steps"][0]
        answered = self.course.answer(lesson["lesson_id"], 0, first["answer"])
        self.assertTrue(answered["correct"])
        saved_before = json.loads(state_file.read_text(encoding="utf-8"))
        fr_before = saved_before["language"]["courses"]["fr"]
        self.assertTrue(fr_before["records"][first["phrase_id"]]["attempts"])
        xp_before = saved_before["progress"]["xp"]
        bytes_before = state_file.read_bytes()
        removed = language_packs.apply_selection(self.root, [])
        self.assertEqual(removed["installed"], [])
        self.assertEqual(removed["core"], None)
        self.assertEqual(state_file.read_bytes(), bytes_before)
        self.assertFalse((language_packs.installed_dir(self.root) / "fr.json").exists())
        fallback = self.course.overview()
        self.assertTrue(fallback["empty"])
        self.assertIsNone(fallback["course"])
        self.assertEqual(fallback["languages"], [])
        with self.assertRaises(LearningError):
            self.course.overview("fr")
        language_packs.apply_selection(self.root, ["es"])
        es_lesson = self.course.start_lesson("daily", language="es")
        self.course.answer(es_lesson["lesson_id"], 0, es_lesson["steps"][0]["answer"])
        saved_mid = json.loads(state_file.read_text(encoding="utf-8"))
        self.assertIn("fr", saved_mid["language"]["courses"])
        fr_mid = saved_mid["language"]["courses"]["fr"]
        self.assertEqual(
            fr_mid["records"][first["phrase_id"]]["mastery"],
            fr_before["records"][first["phrase_id"]]["mastery"],
        )
        self.assertEqual(fr_mid["active_lesson"]["lesson_id"], lesson["lesson_id"])
        self.assertEqual(fr_mid["active_lesson"]["answers"]["0"]["correct"], True)
        self.assertGreater(saved_mid["progress"]["xp"], xp_before)
        reinstalled = language_packs.apply_selection(self.root, ["fr"])
        self.assertEqual(reinstalled["installed"], ["fr"])
        overview = self.course.overview("fr")
        self.assertEqual(overview["mastery"]["total"], 12)
        self.assertEqual(overview["mastery"]["touched"], 1)
        row = next(item for item in overview["records"] if item["id"] == first["phrase_id"])
        self.assertEqual(row["mastery"], fr_before["records"][first["phrase_id"]]["mastery"])
        self.assertEqual(overview["progress"]["xp"], saved_mid["progress"]["xp"])
        self.assertIsNotNone(overview["active_lesson"])
        self.assertEqual(overview["active_lesson"]["lesson_id"], lesson["lesson_id"])
        active = self.course.active_lesson("fr")
        self.assertEqual(active["lesson_id"], lesson["lesson_id"])

    def test_tier_two_content_is_not_advertised_as_runnable_drills(self):
        raw = json.loads((ROOT / "language-packs" / "fr.json").read_text(encoding="utf-8"))
        raw["code"] = "eo"
        raw["order"] = 50
        raw["name"] = "Esperanto"
        raw["native_name"] = "Esperanto"
        raw["direction"] = "ltr"
        raw["review_note"] = "Test-only pack data; not reviewed."
        raw["tiers"]["2"] = {
            "vocabulary": [{"term": "akvo", "translation": "water", "say": "AHK-voh"}],
            "sentence_building": [
                {
                    "prompt": "I need water.",
                    "target": "Mi bezonas akvon.",
                    "pieces": ["Mi", "bezonas", "akvon."],
                    "answer": "Mi bezonas akvon.",
                }
            ],
        }
        pack_dir = Path(self.tmp.name) / "tier-packs"
        pack_dir.mkdir()
        (pack_dir / "eo.json").write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        with mock.patch.dict("os.environ", {"OFFGRID_LANGUAGE_PACKS_DIR": str(pack_dir)}):
            language_packs.apply_selection(self.root, ["eo"])
            overview = self.course.overview("eo")
            self.assertEqual(overview["course"]["tiers_available"], [1])
            self.assertEqual(
                [item["available"] for item in overview["course"]["tiers"]],
                [True, False, False, False],
            )
            self.assertEqual(
                [item["content_present"] for item in overview["course"]["tiers"]],
                [True, True, False, False],
            )
            self.assertEqual(overview["honesty"]["tiers_available"], [1])
            self.assertEqual(overview["mastery"]["total"], 12)
            self.assertEqual(
                {row["id"] for row in overview["records"]},
                set(language_catalog.STARTER_PHRASE_IDS),
            )
            listed = next(
                item
                for item in overview["language_packs"]["packs"]
                if item["code"] == "eo"
            )
            self.assertEqual(listed["tiers_available"], [1])
            self.assertEqual(
                [item["available"] for item in listed["tiers"]],
                [True, False, False, False],
            )
            lesson = self.course.start_lesson("daily", language="eo")
            self.assertTrue(lesson["steps"])
            self.assertTrue(
                all(
                    step["phrase_id"] in language_catalog.STARTER_PHRASE_IDS
                    for step in lesson["steps"]
                )
            )

    def test_saved_progress_survives_a_vanished_pack_file(self):
        raw = json.loads((ROOT / "language-packs" / "fr.json").read_text(encoding="utf-8"))
        raw["code"] = "eo"
        raw["order"] = 50
        raw["name"] = "Esperanto"
        raw["native_name"] = "Esperanto"
        raw["direction"] = "ltr"
        raw["review_note"] = "Test-only pack data; not reviewed."
        pack_dir = Path(self.tmp.name) / "vanish-packs"
        pack_dir.mkdir()
        pack_file = pack_dir / "eo.json"
        pack_file.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        state_file = self.root / ".offgrid" / "command-center" / "learning.json"
        with mock.patch.dict("os.environ", {"OFFGRID_LANGUAGE_PACKS_DIR": str(pack_dir)}):
            language_packs.apply_selection(self.root, ["eo"])
            lesson = self.course.start_lesson("daily", language="eo")
            step = lesson["steps"][0]
            self.course.answer(lesson["lesson_id"], 0, step["answer"])
            language_packs.apply_selection(self.root, [])
            pack_file.unlink()
            language_packs.apply_selection(self.root, ["es"])
            es_lesson = self.course.start_lesson("daily", language="es")
            self.course.answer(es_lesson["lesson_id"], 0, es_lesson["steps"][0]["answer"])
            saved = json.loads(state_file.read_text(encoding="utf-8"))
            self.assertIn("eo", saved["language"]["courses"])
            eo_saved = saved["language"]["courses"]["eo"]
            mastery = eo_saved["records"][step["phrase_id"]]["mastery"]
            self.assertGreater(mastery, 0.0)
            pack_file.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
            language_packs.apply_selection(self.root, ["es", "eo"])
            restored = self.course.overview("eo")
            self.assertEqual(restored["mastery"]["touched"], 1)
            row = next(
                item for item in restored["records"] if item["id"] == step["phrase_id"]
            )
            self.assertEqual(row["mastery"], mastery)

    def test_failed_pack_write_does_not_remove_existing_packs(self):
        language_packs.apply_selection(self.root, ["fr"])
        with mock.patch.object(
            language_packs,
            "_write_installed",
            side_effect=language_packs.PackError("disk full"),
        ):
            with self.assertRaises(language_packs.PackError):
                language_packs.apply_selection(self.root, ["de"])
        self.assertIn("fr", language_packs.installed_codes(self.root))
        self.assertNotIn("de", language_packs.installed_codes(self.root))

    def test_export_keeps_progress_for_an_uninstalled_known_pack(self):
        language_packs.apply_selection(self.root, ["fr"])
        lesson = self.course.start_lesson("daily", language="fr")
        self.course.answer(lesson["lesson_id"], 0, lesson["steps"][0]["answer"])
        language_packs.apply_selection(self.root, [])
        exported = LearningGame(self.root, clock=self.clock).export_data()
        self.assertIn("fr", exported["language"]["courses"])
        self.assertTrue(exported["language"]["courses"]["fr"]["records"])

    def test_bundle_and_package_manifests_carry_optional_packs(self):
        manifest = (ROOT / "MANIFEST.in").read_text(encoding="utf-8")
        self.assertIn("recursive-include language-packs *.json", manifest)
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        line = next(
            item
            for item in pyproject.splitlines()
            if item.startswith('"share/offgrid/language-packs"')
        )
        for path in sorted((ROOT / "language-packs").glob("*.json")):
            self.assertIn('"language-packs/%s"' % path.name, line)
        self.assertIn('"language-packs/es.json"', line)
        self.assertIn('"language-packs/en.json"', line)
        portable_source = (ROOT / "offgrid" / "portable.py").read_text(encoding="utf-8")
        self.assertIn('"language-packs"', portable_source)
        fullbundle_source = (ROOT / "offgrid" / "fullbundle.py").read_text(encoding="utf-8")
        self.assertIn('"language-packs"', fullbundle_source)

    def test_a_new_pack_file_registers_a_language_without_code_changes(self):
        raw = json.loads((ROOT / "language-packs" / "fr.json").read_text(encoding="utf-8"))
        raw["code"] = "eo"
        raw["order"] = 50
        raw["name"] = "Esperanto"
        raw["native_name"] = "Esperanto"
        raw["direction"] = "ltr"
        raw["review_note"] = "Test-only pack data; not reviewed."
        pack_dir = Path(self.tmp.name) / "extra-packs"
        pack_dir.mkdir()
        (pack_dir / "eo.json").write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        with mock.patch.dict("os.environ", {"OFFGRID_LANGUAGE_PACKS_DIR": str(pack_dir)}):
            overview = self.course.overview()
            codes = [item["code"] for item in overview["language_packs"]["packs"]]
            self.assertIn("eo", codes)
            status = language_packs.apply_selection(self.root, ["eo"])
            self.assertEqual(status["installed"], ["eo"])
            self.assertIn("eo", self.course.catalog().codes())
            eo = self.course.overview("eo")
            self.assertEqual(eo["course"]["target_language"], "eo")
            self.assertEqual(eo["course"]["target_language_name"], "Esperanto")
            self.assertEqual(eo["mastery"]["total"], 12)
            lesson = self.course.start_lesson("daily", language="eo")
            self.assertTrue(lesson["steps"])


class LanguageControlRouteTests(FollowupCase):
    def test_language_routes_validate_and_share_learning_reset(self):
        self.assertIn("/api/language", ALLOWED_GET_PATHS)
        self.assertIn("/api/language/start", ALLOWED_POST_PATHS)
        self.assertIn("/api/language/answer", ALLOWED_POST_PATHS)
        self.assertIn("/api/language-packs", ALLOWED_GET_PATHS)
        self.assertIn("/api/language-packs", ALLOWED_POST_PATHS)
        self.assertIn("/api/language-choice", ALLOWED_GET_PATHS)
        self.assertIn("/api/language-choice", ALLOWED_POST_PATHS)
        status, packs = _get(self.app, "/api/language-packs")
        self.assertEqual(status, 200, packs)
        self.assertEqual(packs["installed"], [])
        self.assertEqual(len(packs["packs"]), 18)
        for pack in packs["packs"]:
            self.assertFalse(pack["installed"])
            self.assertFalse(pack["core"])
            self.assertRegex(pack["size_text"], r"^(about \d+ KB|about \d+\.\d MB|\d+ bytes)$")
            self.assertEqual(pack["tiers_available"], [1])
            self.assertEqual([item["available"] for item in pack["tiers"]], [True, False, False, False])
        status, err = _get(self.app, "/api/language?lang=zh")
        self.assertEqual(status, 400, err)
        status, choice = _get(self.app, "/api/language-choice")
        self.assertEqual(status, 200, choice)
        self.assertEqual(choice["install_language"], "en")
        status, chosen = _post(self.app, "/api/language-choice", {"language": "es"})
        self.assertEqual(status, 200, chosen)
        self.assertEqual(chosen["install_language"], "es")
        self.assertIn("es", chosen["installed"])
        for pack in chosen["packs"]:
            self.assertEqual(pack["offered"], pack["code"] != "es")
            self.assertEqual(pack["is_base"], pack["code"] == "es")
        status, err = _post(self.app, "/api/language-choice", {"language": "zz"})
        self.assertEqual(status, 400, err)
        status, err = _post(self.app, "/api/language-choice", {})
        self.assertEqual(status, 400, err)
        for body in (
            {},
            {"selected": "zh"},
            {"selected": ["zz"]},
            {"selected": [1]},
            {"selected": ["zh"], "extra": True},
        ):
            status, err = _post(self.app, "/api/language-packs", body)
            self.assertEqual(status, 400, (body, err))
        status, installed = _post(
            self.app, "/api/language-packs", {"selected": list(language_packs.available_codes())}
        )
        self.assertEqual(status, 200, installed)
        self.assertEqual(len(installed["installed"]), 18)
        status, data = _get(self.app, "/api/language")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["mastery"]["total"], 33)
        status, lesson = _post(self.app, "/api/language/start", {"mode": "daily"})
        self.assertEqual(status, 200, lesson)
        self.assertTrue(lesson["steps"])
        step = lesson["steps"][0]
        status, result = _post(
            self.app,
            "/api/language/answer",
            {
                "lesson_id": lesson["lesson_id"],
                "step_index": 0,
                "response": step["answer"],
            },
        )
        self.assertEqual(status, 200, result)
        self.assertTrue(result["correct"])
        status, err = _post(self.app, "/api/language/start", {"mode": "bogus"})
        self.assertEqual(status, 400, err)
        status, err = _post(self.app, "/api/language/start", {"mode": "daily", "extra": 1})
        self.assertEqual(status, 400, err)
        status, err = _get(self.app, "/api/language?lang=zz")
        self.assertEqual(status, 400, err)
        status, err = _post(self.app, "/api/language/start", {"mode": "daily", "language": "zz"})
        self.assertEqual(status, 400, err)
        status, err = _post(self.app, "/api/language/start", {"mode": "daily", "language": 5})
        self.assertEqual(status, 400, err)
        other_codes = [code for code in language_packs.available_codes() if code != "es"]
        if other_codes:
            other = other_codes[0]
            status, other_overview = _get(self.app, "/api/language?lang=" + other)
            self.assertEqual(status, 200, other_overview)
            self.assertEqual(other_overview["course"]["target_language"], other)
            self.assertEqual(other_overview["mastery"]["total"], len(self.app.language.catalog().phrases(other)))
            status, other_lesson = _post(
                self.app, "/api/language/start", {"mode": "daily", "language": other}
            )
            self.assertEqual(status, 200, other_lesson)
            self.assertEqual(other_lesson["target_language"], other)
            other_step = other_lesson["steps"][0]
            status, other_result = _post(
                self.app,
                "/api/language/answer",
                {
                    "lesson_id": other_lesson["lesson_id"],
                    "step_index": 0,
                    "response": other_step["answer"],
                },
            )
            self.assertEqual(status, 200, other_result)
            self.assertTrue(other_result["correct"])
            self.assertEqual(other_result["language"], other)
            status, other_after = _get(self.app, "/api/language?lang=" + other)
            self.assertEqual(other_after["mastery"]["touched"], 1)
            status, es_after = _get(self.app, "/api/language?lang=es")
            self.assertEqual(es_after["mastery"]["touched"], 1)
            self.assertEqual(es_after["progress"]["xp"], other_after["progress"]["xp"])
        status, err = _post(
            self.app,
            "/api/language/answer",
            {"lesson_id": "missing", "step_index": 0, "response": "x"},
        )
        self.assertEqual(status, 409, err)
        status, err = _post(
            self.app,
            "/api/language/answer",
            {
                "lesson_id": lesson["lesson_id"],
                "step_index": 0,
                "response": "x" * 201,
            },
        )
        self.assertEqual(status, 400, err)
        status, reset = _post(self.app, "/api/learning/reset", {"confirm": True})
        self.assertEqual(status, 200, reset)
        status, data = _get(self.app, "/api/language")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["mastery"]["touched"], 0)

    def test_pack_removal_keeps_progress_and_reinstall_restores_it(self):
        status, installed = _post(self.app, "/api/language-packs", {"selected": ["ar"]})
        self.assertEqual(status, 200, installed)
        self.assertEqual(installed["installed"], ["ar"])
        self.assertIsNone(installed["core"])
        status, lesson = _post(
            self.app, "/api/language/start", {"mode": "daily", "language": "ar"}
        )
        self.assertEqual(status, 200, lesson)
        step = lesson["steps"][0]
        phrase_id = step["phrase_id"]
        status, answer = _post(
            self.app,
            "/api/language/answer",
            {"lesson_id": lesson["lesson_id"], "step_index": 0, "response": step["answer"]},
        )
        self.assertEqual(status, 200, answer)
        self.assertTrue(answer["correct"])
        state_file = self.root / ".offgrid" / "command-center" / "learning.json"
        before = json.loads(state_file.read_text(encoding="utf-8"))
        ar_before = before["language"]["courses"]["ar"]
        status, removed = _post(self.app, "/api/language-packs", {"selected": []})
        self.assertEqual(status, 200, removed)
        self.assertEqual(removed["installed"], [])
        after = json.loads(state_file.read_text(encoding="utf-8"))
        self.assertEqual(after["language"]["courses"]["ar"], ar_before)
        status, fallback = _get(self.app, "/api/language")
        self.assertEqual(status, 200, fallback)
        self.assertTrue(fallback["empty"])
        self.assertIsNone(fallback["course"])
        status, err = _get(self.app, "/api/language?lang=ar")
        self.assertEqual(status, 400, err)
        status, restored = _post(self.app, "/api/language-packs", {"selected": ["ar"]})
        self.assertEqual(status, 200, restored)
        status, ar = _get(self.app, "/api/language?lang=ar")
        self.assertEqual(status, 200, ar)
        self.assertEqual(ar["mastery"]["touched"], 1)
        row = next(item for item in ar["records"] if item["id"] == phrase_id)
        self.assertEqual(row["mastery"], ar_before["records"][phrase_id]["mastery"])
        self.assertIsNotNone(ar["active_lesson"])
        self.assertEqual(ar["active_lesson"]["lesson_id"], lesson["lesson_id"])
        self.assertEqual(ar["active_lesson"]["answers"]["0"]["correct"], True)


class LanguageLabFeatureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-lab-features-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.clock = lambda: 1_700_000_000.0
        self.store = LearningStore(self.root, clock=self.clock)
        language_packs.apply_selection(self.root, language_packs.available_codes())
        self.course = LanguageCourse(self.store, clock=self.clock)

    def test_optional_packs_and_setup_language_choice(self):
        fresh = Path(self.tmp.name) / "fresh"
        fresh.mkdir()
        payload = language_packs.describe(fresh)
        self.assertIsNone(payload["core"])
        self.assertEqual(payload["installed"], [])
        self.assertEqual(payload["install_language"], "en")
        self.assertEqual(len(payload["packs"]), 18)
        self.assertEqual(len(payload["language_choices"]), 18)
        for pack in payload["packs"]:
            self.assertFalse(pack["installed"])
            self.assertFalse(pack["core"])
            self.assertEqual(pack["offered"], pack["code"] != "en")
            self.assertEqual(pack["is_base"], pack["code"] == "en")
            self.assertRegex(pack["size_text"], r"^(about \d+ KB|about \d+\.\d MB|\d+ bytes)$")
            self.assertEqual(pack["tiers_reached"], [1])
            self.assertEqual([item["id"] for item in pack["tiers"]], [1, 2, 3, 4])
        chosen = language_packs.set_install_language(fresh, "es")
        self.assertEqual(chosen["install_language"], "es")
        self.assertEqual(chosen["installed"], ["es"])
        choice_file = fresh / ".offgrid" / "language-choice.json"
        self.assertEqual(json.loads(choice_file.read_text(encoding="utf-8"))["language"], "es")
        for pack in chosen["packs"]:
            self.assertEqual(pack["offered"], pack["code"] != "es")
            self.assertEqual(pack["is_base"], pack["code"] == "es")
        chosen_fr = language_packs.set_install_language(fresh, "fr")
        self.assertEqual(chosen_fr["install_language"], "fr")
        self.assertEqual(chosen_fr["installed"], ["es", "fr"])
        self.assertFalse(next(p for p in chosen_fr["packs"] if p["code"] == "fr")["offered"])
        self.assertTrue(next(p for p in chosen_fr["packs"] if p["code"] == "es")["offered"])
        with self.assertRaises(language_packs.PackError):
            language_packs.set_install_language(fresh, "zz")

        self.assertEqual(language_packs.set_install_language(fresh, "es")["install_language"], "es")
        language_packs.apply_selection(fresh, ["es", "en"])
        course = LanguageCourse(LearningStore(fresh, clock=self.clock), clock=self.clock)
        overview = course.overview("en")
        self.assertEqual(overview["base_language"], "es")
        self.assertEqual(overview["pair"]["status"], "real")
        self.assertEqual(overview["pair"]["usable"], 33)
        self.assertEqual(overview["base_language_name"], "Spanish")

    def test_tiers_and_coverage_report_are_honest_for_every_language(self):
        report = {item["code"]: item for item in language_packs.coverage_report(self.root)}
        self.assertEqual(len(report), 18)
        self.assertEqual(
            set(report),
            {"es", "en", "zh", "hi", "fr", "ar", "bn", "pt", "ru", "de", "ja", "it", "ko", "tr", "vi", "id", "ur", "pl"},
        )
        for code, item in report.items():
            self.assertEqual(item["tiers_reached"], [1])
            self.assertEqual(item["next_tier"], 2)
            self.assertTrue(item["missing_for_next_tier"])
            self.assertIn("1,500-2,500", item["missing_for_next_tier"])
            self.assertEqual(item["tiers"]["1"]["phrases"], 33 if code in ("es", "en") else 12)
            self.assertEqual(item["tiers"]["2"]["vocabulary"], 0)
            self.assertEqual(item["tiers"]["2"]["sentence_building"], 0)
            self.assertIn("1,500-2,500", str(item["tiers"]["2"]["vocabulary_goal"]))
            self.assertEqual(item["tiers"]["3"]["grammar"], 0)
            self.assertEqual(item["tiers"]["3"]["conversation"], 0)
            self.assertEqual(item["tiers"]["4"]["dialogues"], 0)
            self.assertEqual(item["tiers"]["4"]["listening"], 0)
            self.assertEqual(item["tiers"]["4"]["free_form"], 0)
            self.assertEqual(
                item["unverified"],
                ["voice_playback", "speech_recognition", "model_translation"],
            )
            self.assertEqual(set(item["scenario_counts"]), {"emergency", "travel", "daily", "casual"})
            expected_scenarios = (5, 6, 0, 0) if code in ("es", "en") else (3, 3, 0, 0)
            self.assertEqual(
                (
                    item["scenario_counts"]["emergency"],
                    item["scenario_counts"]["travel"],
                    item["scenario_counts"]["daily"],
                    item["scenario_counts"]["casual"],
                ),
                expected_scenarios,
            )
            self.assertEqual(item["ui_coverage"]["code"], code)
            overview = self.course.overview(code)
            self.assertEqual(overview["tiers_report"]["next_tier"], 2)
            self.assertEqual(overview["course"]["tiers_available"], [1])
            self.assertEqual([tier["available"] for tier in overview["course"]["tiers"]], [True, False, False, False])
            self.assertEqual(overview["life_first"]["phrases"], len(overview["records"]))

    def test_tier4_schema_accepts_data_without_claiming_runnable_drills(self):
        raw = json.loads((ROOT / "language-packs" / "fr.json").read_text(encoding="utf-8"))
        raw["code"] = "eo"
        raw["order"] = 50
        raw["name"] = "Esperanto"
        raw["native_name"] = "Esperanto"
        raw["tiers"]["4"] = {
            "dialogues": [
                {
                    "title": "At the market",
                    "turns": [{"role": "learner", "target": "Kiom kostas?", "base": "How much?", "say": "KEE-om KOS-tas"}],
                }
            ],
            "listening": [
                {"title": "Market line", "target": "Kiom kostas?", "en": "How much?", "say": "KEE-om KOS-tas", "audio_available": False}
            ],
            "free_form": [{"title": "Ask a price", "prompt": "Ask what an item costs.", "target": "Kiom kostas?"}],
        }
        pack = language_packs.parse_pack(raw)
        self.assertEqual(language_packs.tiers_available(pack), [1])
        self.assertEqual(language_packs.tier_content_ids(pack), [1, 4])
        statuses = language_packs.tier_status(pack)
        self.assertEqual([item["available"] for item in statuses], [True, False, False, False])
        self.assertEqual([item["content_present"] for item in statuses], [True, False, False, True])
        self.assertIn("not implemented", statuses[3]["note"].lower())
        bad = copy.deepcopy(raw)
        bad["tiers"]["4"]["listening"][0]["audio_available"] = "yes"
        with self.assertRaises(language_packs.PackError):
            language_packs.parse_pack(bad)
        bad = copy.deepcopy(raw)
        bad["tiers"]["4"]["dialogues"][0]["turns"] = []
        with self.assertRaises(language_packs.PackError):
            language_packs.parse_pack(bad)

    def test_life_first_opens_every_pack_and_uses_profile(self):
        for code in language_packs.available_codes():
            overview = self.course.overview(code)
            life = overview["life_first"]
            ids = [row["id"] for row in overview["records"]]
            self.assertEqual(life["title"], "Life First")
            self.assertEqual(life["phrase_ids"], life["phrase_ids"][: len(ids)])
            self.assertEqual(sorted(life["phrase_ids"]), sorted(ids))
            self.assertEqual(len(life["phrase_ids"]), len(set(life["phrase_ids"])))
            self.assertEqual(life["source"], "off-grid-default")
            self.assertIn("off-grid", life["source_note"].lower())
            self.assertEqual(len(life["priorities"]), 6)
            self.assertTrue((ROOT / "offgrid" / "web" / "assets" / "characters" / "scout" / life["scout_pose"]).is_file())
            lesson = self.course.start_lesson("life_first", language=code, limit=4)
            self.assertEqual(lesson["mode"], "life_first")
            self.assertEqual(lesson["base_language"], overview["base_language"])
            self.assertNotEqual(lesson["base_language"], code)
            self.assertEqual(lesson["steps"][0]["phrase_id"], life["phrase_ids"][0])
        profile = {"local_context": "I live off-grid with solar power, a water tank and a rig"}
        with mock.patch.object(self.course, "_profile_for_life_first", return_value=profile):
            overview = self.course.overview("fr")
        life = overview["life_first"]
        self.assertEqual(life["source"], "owner-profile")
        self.assertEqual(life["ordering"], "profile")
        self.assertIn("water", life["profile_keywords"])
        self.assertIn("solar", life["profile_keywords"])
        self.assertEqual(life["scout_pose"], "scout-water.webp")
        priorities = {item["id"]: item for item in life["priorities"]}
        self.assertIn("water", priorities["power_water"]["reason"].lower())
        self.assertTrue(priorities["power_water"]["matched"])
        self.assertIn("water", life["profile_phrase_ids"])
        self.assertNotIn("off-grid with solar", json.dumps(life))
        food_profile = {"local_context": "I cook food for my family every day"}
        with mock.patch.object(self.course, "_profile_for_life_first", return_value=food_profile):
            food_overview = self.course.overview("fr")
        food_life = food_overview["life_first"]
        self.assertEqual(food_life["ordering"], "profile")
        self.assertEqual(
            [item["id"] for item in food_life["priorities"][:3]],
            ["medical_emergency", "food", "people"],
        )
        self.assertTrue(food_life["priorities"][1]["matched"])
        self.assertIn("food", food_life["profile_phrase_ids"])
        self.assertLess(
            food_life["phrase_ids"].index("food"),
            food_life["phrase_ids"].index("water"),
        )

    def test_scenario_library_orders_locks_and_roleplays(self):
        overview = self.course.overview("es")
        registers = overview["scenarios"]["registers"]
        self.assertEqual([item["id"] for item in registers], ["emergency", "travel", "daily", "casual"])
        by_id = {item["id"]: item for item in registers}
        self.assertTrue(by_id["emergency"]["available"])
        self.assertTrue(by_id["travel"]["available"])
        self.assertEqual(by_id["emergency"]["count"], 5)
        self.assertEqual(by_id["travel"]["count"], 6)
        self.assertFalse(by_id["daily"]["available"])
        self.assertIn("tier 2", by_id["daily"]["locked_reason"].lower())
        self.assertFalse(by_id["casual"]["available"])
        self.assertIn("tier 3", by_id["casual"]["locked_reason"].lower())
        scenario = by_id["emergency"]["scenarios"][0]
        self.assertTrue((ROOT / "offgrid" / "web" / "assets" / "characters" / "scout" / scenario["scout_costume"]).is_file())
        self.assertTrue(scenario["learner_role"])
        self.assertTrue(scenario["npc_role"])
        lesson = self.course.start_lesson("scenario", scenario=scenario["id"], language="es")
        self.assertEqual(lesson["mode"], "scenario")
        self.assertEqual(lesson["scenario"]["id"], scenario["id"])
        self.assertEqual(lesson["scenario"]["scout_costume"], scenario["scout_costume"])
        self.assertEqual(lesson["base_language"], "en")
        first = lesson["steps"][0]
        self.assertEqual(first["skill"], "reading")
        self.assertIn("Role-play", first["prompt"])
        self.assertIn("You are", first["prompt"])
        self.assertIn(first["answer"], first["options"])
        self.assertTrue(first["source_text"])
        for index, step in enumerate(lesson["steps"]):
            result = self.course.answer(lesson["lesson_id"], index, step["answer"])
        self.assertTrue(result["completed"])
        self.assertGreater(result["xp_awarded"], 0)
        saved = json.loads((self.root / ".offgrid" / "command-center" / "learning.json").read_text(encoding="utf-8"))
        history = saved["language"]["courses"]["es"]["history"][-1]
        self.assertEqual(history["mode"], "scenario")
        with self.assertRaises(LearningError):
            self.course.start_lesson("scenario", scenario=by_id["daily"]["locked"][0]["id"], language="es")
        with self.assertRaises(LearningError):
            self.course.start_lesson("scenario", scenario="missing-scenario", language="es")
        starter = self.course.overview("fr")
        self.assertEqual(starter["scenarios"]["total"], 6)
        self.assertEqual(starter["scenarios"]["counts"]["emergency"], 3)
        self.assertEqual(starter["scenarios"]["counts"]["travel"], 3)
        partial_overview = self.course.overview("es", base="fr")
        shift = partial_overview["scenarios"]["registers"][0]["scenarios"][0]
        self.assertEqual(shift["script_language"], "en")
        self.assertTrue(shift["script_fallback"])
        shift_lesson = self.course.start_lesson(
            "scenario", scenario=shift["id"], language="es", base="fr"
        )
        shift_step = shift_lesson["steps"][0]
        self.assertEqual(shift_step["base_language"], "fr")
        self.assertEqual(shift_step["npc_language"], "en")
        self.assertTrue(shift_step["npc_fallback"])
        self.assertTrue(shift_step["npc_text"])
        es_base = self.course.overview("fr", base="es")
        es_base_scenarios = es_base["scenarios"]["registers"][0]["scenarios"][0]
        self.assertEqual(es_base_scenarios["script_language"], "es")
        self.assertFalse(es_base_scenarios["script_fallback"])

    def test_english_pack_and_language_pairs_are_real_partial_or_architecture_only(self):
        catalog = self.course.catalog()
        self.assertEqual(catalog.base_codes()[0], "en")
        self.assertIn("es", catalog.base_codes())
        english_rows = catalog.phrases("en")
        self.assertEqual(len(english_rows), 33)
        self.assertTrue(all(row["target"] == row["en"] for row in english_rows))
        en_to_es = catalog.pair_status("en", "es")
        es_to_en = catalog.pair_status("es", "en")
        self.assertEqual((en_to_es["status"], en_to_es["usable"], en_to_es["total"]), ("real", 33, 33))
        self.assertEqual((es_to_en["status"], es_to_en["usable"], es_to_en["total"]), ("real", 33, 33))
        es_overview = self.course.overview("es", base="en")
        help_row = next(row for row in es_overview["records"] if row["id"] == "help")
        self.assertEqual(help_row["base_text"], phrasebook.get_phrase("help")["en"])
        en_overview = self.course.overview("en", base="es")
        help_en = next(row for row in en_overview["records"] if row["id"] == "help")
        self.assertEqual(help_en["base_text"], phrasebook.get_phrase("help")["es"])
        self.assertEqual(help_en["target"], phrasebook.get_phrase("help")["en"])
        self.assertEqual(en_overview["pair"]["status"], "real")
        fr_de = catalog.pair_status("fr", "de")
        self.assertEqual((fr_de["status"], fr_de["usable"], fr_de["total"]), ("real", 12, 12))
        fr_es = catalog.pair_status("fr", "es")
        self.assertEqual((fr_es["status"], fr_es["usable"], fr_es["total"]), ("partial", 12, 33))
        self.assertEqual(len(fr_es["missing_ids"]), 21)
        partial = self.course.overview("es", base="fr")
        self.assertEqual(partial["pair"]["status"], "partial")
        self.assertEqual(len(partial["records"]), 12)
        self.assertEqual(partial["records"][0]["base_text"], catalog.phrases("fr")[0]["target"])
        missing_base = catalog.pair_status("zz", "es")
        self.assertEqual((missing_base["status"], missing_base["usable"], missing_base["total"]), ("architecture-only", 0, 33))
        self.assertEqual(missing_base["base_name"], "zz")
        self_pair = catalog.pair_status("en", "en")
        self.assertEqual(self_pair["status"], "self-pair")
        self.assertEqual((self_pair["usable"], self_pair["total"]), (0, 33))
        self.assertEqual(catalog.pair_rows("en", "en"), [])
        self.assertTrue(all(pair["status"] != "self-pair" for pair in catalog.pair_summary()))
        fallback_en = self.course.overview("en")
        self.assertEqual(fallback_en["base_language"], "es")
        self.assertEqual(fallback_en["pair"]["status"], "real")
        only_en = Path(self.tmp.name) / "only-en"
        only_en.mkdir()
        language_packs.apply_selection(only_en, ["en"])
        only_course = LanguageCourse(LearningStore(only_en, clock=self.clock), clock=self.clock)
        only_overview = only_course.overview("en")
        self.assertEqual(only_overview["base_language"], "en")
        self.assertEqual(only_overview["pair"]["status"], "self-pair")
        self.assertEqual(only_overview["records"], [])
        with self.assertRaises(LearningError):
            only_course.start_lesson("daily", language="en")
        self.assertTrue(any(pair["status"] == "real" for pair in partial["pairs"]))
        self.assertTrue(any(pair["status"] == "partial" for pair in partial["pairs"]))

    def test_honesty_flags_and_ui_translation_coverage(self):
        report = {item["code"]: item for item in language_packs.coverage_report(self.root)}
        self.assertEqual(report["en"]["ui_coverage"]["coverage_percent"], 100.0)
        self.assertEqual(report["en"]["ui_coverage"]["fallback"], "none")
        catalog_i18n = (CONTROL / "control-i18n.js").read_text(encoding="utf-8")
        control_count = len(re.findall(r'^    "([^"]+)":', catalog_i18n, re.M))
        self.assertGreaterEqual(control_count, 648)
        setup_i18n = (ROOT / "offgrid" / "web" / "setup-i18n.js").read_text(encoding="utf-8")
        setup_count = len(re.findall(r'^    "([^"]+)":', setup_i18n, re.M))
        self.assertEqual(setup_count, 92)
        self.assertEqual(report["es"]["ui_coverage"]["translated_strings"], control_count + setup_count)
        self.assertIsNone(report["es"]["ui_coverage"]["coverage_percent"])
        self.assertEqual(report["es"]["ui_coverage"]["language_lab_static_coverage_percent"], 100.0)
        self.assertEqual(report["es"]["ui_coverage"]["fallback"].split()[0], "English")
        for code in ("fr", "ar", "zh", "ur", "pl"):
            ui = report[code]["ui_coverage"]
            self.assertEqual(ui["translated_strings"], 0)
            self.assertEqual(ui["coverage_percent"], 0.0)
            self.assertEqual(ui["fallback"], "en")
        setup_html = (ROOT / "offgrid" / "web" / "setup.html").read_text(encoding="utf-8")
        self.assertIn('id="setup-language-step"', setup_html)
        self.assertIn('id="setup-language-select"', setup_html)
        self.assertIn("setup-i18n.js", setup_html)
        for code in ("es", "en", "fr", "ar", "ur"):
            overview = self.course.overview(code)
            honesty = overview["honesty"]
            self.assertEqual([flag["id"] for flag in honesty["flags"]], ["voice_playback", "speech_recognition", "model_translation"])
            for flag in honesty["flags"]:
                self.assertEqual(flag["language"], code)
                self.assertEqual(flag["status"], "unverified")
                self.assertIs(flag["verified_on_phone"], False)
                self.assertIs(flag["verified_for_language"], False)
            self.assertIn(overview["course"]["target_language_name"], honesty["phone_note"])
        english_overview = self.course.overview("en")
        english_honesty = english_overview["honesty"]
        self.assertIn("source language", english_honesty["phone_note"])
        self.assertIn("source side", english_honesty["source_note"])
        self.assertNotIn("starter", english_honesty["source_note"])
        self.assertNotIn("dictionaries", english_honesty["source_note"])
        self.assertEqual(english_overview["phrasebook"]["reviewed_at"], phrasebook.REVIEWED_AT)

    def test_scout_wiring_covers_language_lab_and_learning_plan(self):
        index = (CONTROL / "index.html").read_text(encoding="utf-8")
        language_script = (CONTROL / "control-language.js").read_text(encoding="utf-8")
        learn_script = (CONTROL / "control-learn.js").read_text(encoding="utf-8")
        self.assertIn('id="language-scout"', index)
        self.assertIn('id="language-scout-card"', index)
        self.assertIn('id="language-scout-echo"', index)
        self.assertIn('id="learn-scout"', index)
        self.assertIn('id="learn-scout-card"', index)
        for mood in ("idle", "greet", "teaching", "correct", "wrong", "complete", "proud", "curious", "sleepy"):
            self.assertIn(mood + ":", language_script)
        for state in ("teaching", "correct", "wrong", "complete", "proud", "curious", "sleepy", "idle"):
            self.assertIn('"%s"' % state, language_script)
        for call in ('setLearnScout("greet"', 'setLearnScout("teaching"', 'setLearnScout("correct"', 'setLearnScout("wrong"', 'setLearnScout("complete"', 'setLearnScout("proud"'):
            self.assertIn(call, learn_script)
        self.assertIn("OffGridI18n.strings", language_script)
        self.assertIn('base === "es"', language_script)
        self.assertIn('info.life_first', language_script)
        self.assertIn('info.scenarios', language_script)
        self.assertIn('lesson.mode === "scenario"', language_script)
        self.assertIn("step.npc_fallback", language_script)
        self.assertIn('code === "es" || code === "en"', language_script)
        for asset in (
            "scout-master-fixed-eyes.webp",
            "scout-waving.webp",
            "scout-teacher.webp",
            "scout-thumbs-up.webp",
            "scout-expr-confused.webp",
            "scout-expr-celebrating.webp",
            "scout-expr-proud.webp",
            "scout-expr-surprised.webp",
            "scout-expr-sleepy.webp",
            "scout-costume-mechanic.webp",
            "scout-costume-raincoat.webp",
            "scout-costume-teacher.webp",
            "scout-costume-cowboy.webp",
        ):
            self.assertTrue((ROOT / "offgrid" / "web" / "assets" / "characters" / "scout" / asset).is_file(), asset)
            self.assertIn(asset, language_script)
        for forbidden in ("localStorage", "sessionStorage", "indexedDB", "speechSynthesis", "SpeechRecognition", "innerHTML", "outerHTML", "insertAdjacentHTML", "console.log"):
            self.assertNotIn(forbidden, language_script)
            self.assertNotIn(forbidden, learn_script)
        overview = self.course.overview("es")
        self.assertEqual(overview["scout"]["guide"], "Scout")
        self.assertEqual(overview["scout"]["instruction_language"], overview["base_language"])
        self.assertEqual(overview["scout"]["target_language"], "es")
        self.assertEqual(overview["scout"]["pose"], overview["life_first"]["scout_pose"])


class LanguageUiTests(unittest.TestCase):
    def test_language_panel_html_css_catalog_and_script_are_wired(self):
        index = (CONTROL / "index.html").read_text(encoding="utf-8")
        script = (CONTROL / "control-language.js").read_text(encoding="utf-8")
        css = (CONTROL / "control.css").read_text(encoding="utf-8")
        catalog = (CONTROL / "control-i18n.js").read_text(encoding="utf-8")
        self.assertLess(index.index("control-language.js"), index.index("control-init.js"))
        self.assertLess(index.index('id="language-panel"'), index.index('id="learn-plan-panel"'))
        for ident in (
            "language-panel",
            "language-start-daily",
            "language-start-review",
            "language-lesson",
            "language-options",
            "language-write-form",
            "language-speak-box",
            "language-audio",
            "language-feedback",
            "language-next",
            "language-mastery",
            "language-groups",
            "language-source-note",
            "language-select",
            "language-packs-panel",
            "language-pack-list",
            "language-pack-status",
            "language-scout",
        ):
            self.assertIn('id="%s"' % ident, index)
        self.assertIn('src="./assets/characters/scout/scout-master-fixed-eyes.webp"', index)
        self.assertNotIn("onerror", index)
        for marker in (
            "/api/language",
            "/api/language/start",
            "/api/language/answer",
            "/api/language-packs",
            "renderLanguagePacks",
            "setLanguagePacks",
            "languageTierLabel",
            "setLanguageScout",
            "languageScoutArt",
            "scout-master-fixed-eyes.webp",
            "scout-teacher.webp",
            "scout-thumbs-up.webp",
            "scout-expr-confused.webp",
            "scout-expr-celebrating.webp",
            "size_text",
            "dataset: { packCode",
            "Remove pack",
            "Add pack",
            "requestFieldSpeech",
            "loadLanguage",
            "bindLanguage",
            "offgridTr",
            "renderLanguageSelector",
            "languageDirectionFor",
            "lesson.target_language",
            'state.languageCode || ""',
            'setAttribute("dir"',
            'setAttribute("lang"',
            "/api/language?lang=",
        ):
            self.assertIn(marker, script)
        for forbidden in (
            "localStorage",
            "sessionStorage",
            "indexedDB",
            "speechSynthesis",
            "SpeechRecognition",
            "innerHTML",
            "outerHTML",
            "insertAdjacentHTML",
            "document.write",
            "eval(",
            "new Function",
            "http://",
            "https://",
            "console.log",
            "onerror",
        ):
            self.assertNotIn(forbidden, script)
        self.assertIn(".language-panel", css)
        self.assertIn(".language-scout-card", css)
        self.assertIn(".language-scout-art", css)
        self.assertIn(".language-lesson", css)
        self.assertIn(".language-options", css)
        self.assertIn('.language-panel [dir="rtl"] { text-align: right; unicode-bidi: isolate; }', css)
        self.assertIn('.language-options .language-option[dir="rtl"] { text-align: right; justify-content: flex-end; }', css)
        for key, value in {
            "Language lab": "Laboratorio de idiomas",
            "Scout": "Scout",
            "Language packs": "Paquetes de idiomas",
            "Add pack": "Agregar paquete",
            "Remove pack": "Quitar paquete",
            "Tier 1 only": "Solo Nivel 1",
            "Installed": "Instalado",
            "Not installed": "No instalado",
            "Start daily lesson": "Iniciar lección diaria",
            "Reading": "Lectura",
            "Listening": "Escuchar",
            "Speaking": "Hablar",
            "Writing": "Escritura",
            "Course": "Curso",
            "Your answer": "Su respuesta",
        }.items():
            self.assertIn('"%s": "%s"' % (key, value), catalog)
        self.assertIn('"A voice for this language is not available or verified. Use the pronunciation guide.":', catalog)
        self.assertIn('"La voz para este idioma no está disponible o no está verificada. Use la guía de pronunciación."', catalog)
        self.assertIn("bindLanguage();", (CONTROL / "control-init.js").read_text(encoding="utf-8"))
        control_script = (CONTROL / "control.js").read_text(encoding="utf-8")
        self.assertIn('languageCode: ""', control_script)
        load_view_block = control_script.split("const loadView = async", 1)[1].split("const showView = ", 1)[0]
        self.assertIn('if (typeof loadLanguage === "function") await loadLanguage();', load_view_block)
        onboarding_block = control_script.split("const submitOnboarding = async", 1)[1].split(
            "const bindOnboarding = ", 1
        )[0]
        self.assertIn('if (state.activeView === "learn") await loadView("learn");', onboarding_block)
        self.assertIn("updateLearnStats(result.progress);", script)
        self.assertIn("await loadLearning();", script.split("const finishLanguageStep = async", 1)[1].split("const playLanguageAudio", 1)[0])
        learn_script = (CONTROL / "control-learn.js").read_text(encoding="utf-8")
        self.assertEqual(learn_script.count("if (typeof resetLanguageLesson === \"function\") resetLanguageLesson();"), 2)
        self.assertEqual(learn_script.count("if (typeof loadLanguage === \"function\") await loadLanguage();"), 2)
        self.assertIn("if (p.due_reviews !== undefined) {", learn_script)
        self.assertIn("languageTr(String(honesty.phone_note))", script)
        for key in ("Emergency help", "Medical", "Travel essentials", "Safety", "practice", "mastered"):
            self.assertIn('"%s":' % key, catalog)
        panel = index[index.index('id="language-panel"'):index.index('id="learn-plan-panel"')]
        panel_texts = set()
        for match in re.finditer(r">([^<>]+)<", panel):
            text = " ".join(match.group(1).split())
            if (text and not re.fullmatch(r"[\d\s/·.:-]+", text)
                    and not re.fullmatch(r"\d+ of \d+", text)):
                panel_texts.add(text)
        for match in re.finditer(r'(?:aria-label|title|placeholder)="([^"]+)"', panel):
            text = " ".join(match.group(1).split())
            if text:
                panel_texts.add(text)
        self.assertTrue(panel_texts)
        catalog_keys = set(re.findall(r'^    "([^"]+)":', catalog, re.M))
        self.assertEqual(sorted(text for text in panel_texts if text not in catalog_keys), [])
        keys = re.findall(r'^    "([^"]+)":', catalog, re.M)
        duplicates = sorted({key for key in keys if keys.count(key) > 1})
        self.assertEqual(duplicates, [])
        node = shutil.which("node")
        if node:
            result = subprocess.run(
                [node, "--check", str(CONTROL / "control-language.js")],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_docs_describe_language_lab_and_unverified_voice(self):
        doc = (ROOT / "docs" / "LEARNING_CENTER.md").read_text(encoding="utf-8")
        lowered = doc.lower()
        for marker in (
            "language lab",
            "33",
            "200 utf-8 bytes",
            "not verified",
            "spaced",
            "self-check",
            "phrasebook",
            "18 languages",
            "starter set",
            "language pack",
            "tier 1",
            "tier 2",
            "tier 3",
            "tier 4",
            "life first",
            "scenario",
            "language pairs",
            "setup step one",
            "learning.json",
            "verified_on_phone: false",
            'dir="rtl"',
            "courses",
        ):
            self.assertIn(marker, lowered)


if __name__ == "__main__":
    unittest.main()
