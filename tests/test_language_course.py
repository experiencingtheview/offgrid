"""Tests for the offline Spanish language lab in the Learning Center."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from offgrid import language_course, phrasebook, translate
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
        self.course = LanguageCourse(self.store, clock=self.clock)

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
        self.assertTrue(saved["language"]["records"])
        self.assertGreater(saved["progress"]["xp"], 0)
        self.assertEqual(saved["progress"]["streak_days"], 1)
        self.assertEqual(saved["progress"]["completed_lessons"], 1)
        self.assertEqual(saved["language"]["daily"]["lessons_completed"], 1)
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
        saved["language"]["records"]["help"]["mastery"] = 9
        state_file.write_text(json.dumps(saved), encoding="utf-8")
        exported = game.export_data()
        self.assertIn("language", exported)
        self.assertTrue(exported["language"]["records"])
        self.assertNotIn("junk", exported["language"])
        self.assertEqual(exported["language"]["records"]["help"]["mastery"], 1.0)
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
        self.assertEqual(normalized["records"]["help"]["mastery"], 1.0)
        self.assertEqual(normalized["records"]["help"]["attempts"], 0)
        self.assertIsNone(normalized["active_lesson"])


class LanguageControlRouteTests(FollowupCase):
    def test_language_routes_validate_and_share_learning_reset(self):
        self.assertIn("/api/language", ALLOWED_GET_PATHS)
        self.assertIn("/api/language/start", ALLOWED_POST_PATHS)
        self.assertIn("/api/language/answer", ALLOWED_POST_PATHS)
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
        ):
            self.assertIn('id="%s"' % ident, index)
        for marker in (
            "/api/language",
            "/api/language/start",
            "/api/language/answer",
            "requestFieldSpeech",
            "loadLanguage",
            "bindLanguage",
            "offgridTr",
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
        ):
            self.assertNotIn(forbidden, script)
        self.assertIn(".language-panel", css)
        self.assertIn(".language-lesson", css)
        self.assertIn(".language-options", css)
        for key, value in {
            "Language lab": "Laboratorio de idiomas",
            "Start daily lesson": "Iniciar lección diaria",
            "Reading": "Lectura",
            "Listening": "Escuchar",
            "Speaking": "Hablar",
            "Writing": "Escritura",
        }.items():
            self.assertIn('"%s": "%s"' % (key, value), catalog)
        self.assertIn("bindLanguage();", (CONTROL / "control-init.js").read_text(encoding="utf-8"))
        control_script = (CONTROL / "control.js").read_text(encoding="utf-8")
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
        ):
            self.assertIn(marker, lowered)


if __name__ == "__main__":
    unittest.main()
