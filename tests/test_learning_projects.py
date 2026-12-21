"""Tests for project-based learning, field tasks, teach-back, review and sources."""

import json
import re
import tempfile
import unittest
from pathlib import Path

from offgrid import learning_content as content
from offgrid.learning_game import (
    GOAL_CHOICES,
    LearningError,
    LearningGame,
    LessonGenerator,
    PROJECT_TEMPLATES,
    TEACH_BACK_RUBRIC,
    _validate_lesson,
    _unsafe_text,
    project_mapping,
    project_templates,
    review_interval_days,
)
from offgrid.models import Completion


class FakeClock:
    def __init__(self, now=1_800_000_000.0):
        self.now = float(now)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += float(seconds)


class Provider:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def chat(self, messages, max_tokens=None):
        self.calls.append([(m.role, m.content) for m in messages])
        reply = self.replies.pop(0) if self.replies else "not json"
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, dict):
            return Completion(text=json.dumps(reply))
        return Completion(text=str(reply))


def answer_for(step):
    kind = step["type"]
    if kind in (
        "multiple_choice",
        "scenario_choice",
        "branching_scenario",
        "spot_mistake",
        "manual_lookup",
    ):
        return step["answer"]
    if kind == "true_false":
        return "true" if str(step["answer"]).lower() == "true" else "false"
    if kind == "order":
        return list(step["answer"])
    if kind in ("fill_blank", "code", "plan"):
        return "I will " + " and ".join(step.get("accept") or ["check"]) + " with a stop rule and notes."
    if kind in ("reflection", "teach_back"):
        return "I can explain the main idea in my own words and say what I will check first."
    return (step.get("accept") or [step.get("answer") or "answer"])[0]


def ai_lesson(topic_id="coding-first-steps", **overrides):
    lesson = {
        "title": "Mission: Fix a small sensor",
        "story": "A garden sensor gives odd readings and you have a quiet hour to check it.",
        "hook": "Find one safe evidence-based step.",
        "objectives": ["Read the input", "Check the output"],
        "safety": ["Work on a safe copy of the code."],
        "steps": [
            {
                "id": "step-1",
                "type": "multiple_choice",
                "prompt": "What is the best first step?",
                "options": ["Reproduce the bug with a small test", "Rewrite every file at once"],
                "answer": "Reproduce the bug with a small test",
                "explanation": "A small reproduction makes the cause visible.",
                "hint": "Start with evidence.",
                "xp": 15,
            },
            {
                "id": "step-2",
                "type": "teach_back",
                "prompt": "Explain the debugging rule in your own words.",
                "rubric": ["Name the rule", "Give one safe check"],
                "explanation": "Explaining the rule helps you use it later.",
                "hint": "Use your own words.",
                "xp": 15,
            },
            {
                "id": "step-3",
                "type": "true_false",
                "prompt": "A passing test gives evidence that the change works.",
                "answer": True,
                "explanation": "Tests provide evidence.",
                "hint": "Think about evidence.",
                "xp": 15,
            },
        ],
        "final_challenge": {
            "prompt": "Choose the safest release step.",
            "type": "scenario_choice",
            "options": ["Run the test suite and review the diff", "Deploy without checking"],
            "answer": "Run the test suite and review the diff",
            "explanation": "Verify before release.",
        },
        "field_task": {
            "title": "Reproduce one tiny bug",
            "steps": ["Pick one failing input and copy the error.", "Save a copy before editing."],
            "tools": ["Editor", "Notebook"],
            "safety": ["Work on a safe copy of the code."],
        },
        "reward": {"xp": 85, "badge": "Debugger"},
        "principles": ["Small tests reveal truth."],
    }
    lesson.update(overrides)
    return lesson


class ProjectLearningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.clock = FakeClock()
        self.game = LearningGame(self.root, clock=self.clock)

    # -- projects --------------------------------------------------------
    def test_project_templates_map_to_valid_goals_and_topics(self):
        templates = project_templates()
        self.assertGreaterEqual(len(templates), 6)
        ids = [item["id"] for item in templates]
        self.assertEqual(len(ids), len(set(ids)))
        starter_ids = {topic["id"] for topic in content.STARTER_TOPICS}
        for item in templates:
            with self.subTest(template=item["id"]):
                self.assertTrue(item["title"])
                self.assertTrue(item["summary"])
                self.assertTrue(item["goals"])
                for goal in item["goals"]:
                    self.assertIn(goal, GOAL_CHOICES)
                self.assertTrue(item["domains"])
                for domain in item["domains"]:
                    self.assertIn(domain, content.DOMAINS)
                self.assertTrue(item["topics"])
                for topic_id in item["topics"]:
                    self.assertIn(topic_id, starter_ids)
                self.assertTrue(item["keywords"])
        self.assertIn("project", {q["id"] for q in self.game.onboarding_questions()})
        question = next(q for q in self.game.onboarding_questions() if q["id"] == "project")
        self.assertTrue(question["templates"])

    def test_set_change_and_clear_project_with_validation(self):
        self.assertEqual(self.game.profile()["project"], "")
        self.assertEqual(self.game.project_mapping()["topics"], [])

        profile = self.game.set_project("Fix the generator")
        self.assertEqual(profile["project"], "Fix the generator")
        self.assertEqual(profile["project_template"], "fix-generator")
        mapping = self.game.project_mapping()
        self.assertEqual(mapping["template"], "fix-generator")
        self.assertIn("mechanical", mapping["goals"])
        self.assertIn("electrical", mapping["goals"])
        self.assertIn("mechanical-tool-safety", mapping["topics"])
        self.assertTrue(mapping["matched"])

        reloaded = LearningGame(self.root, clock=self.clock)
        self.assertEqual(reloaded.profile()["project"], "Fix the generator")
        overview = reloaded.project_overview()
        self.assertEqual(overview["stored_template"], "fix-generator")
        self.assertEqual(overview["total"], len(overview["topic_rows"]))
        self.assertTrue(overview["topic_rows"])
        self.assertEqual(overview["next_topic"]["topic_id"], overview["topics"][0])

        # Template-only selection uses the template title.
        profile = self.game.set_project(template="setup-rainwater")
        self.assertEqual(profile["project"], "Set up rainwater")
        self.assertEqual(profile["project_template"], "setup-rainwater")

        # A custom project title can still use a matched template.
        profile = self.game.set_project("Build a rain barrel for the shed")
        self.assertEqual(profile["project"], "Build a rain barrel for the shed")
        self.assertEqual(profile["project_template"], "setup-rainwater")

        # save_profile accepts project text, a dict, or a template id.
        saved = self.game.save_profile({"project": "Fix my bicycle", "goals": ["mechanical"]})
        self.assertEqual(saved["project_template"], "fix-bicycle")
        saved = self.game.save_profile({"project": {"title": "My generator", "template": "fix-generator"}})
        self.assertEqual(saved["project"], "My generator")
        self.assertEqual(saved["project_template"], "fix-generator")
        saved = self.game.save_profile({"project_template": "learn-coding"})
        self.assertEqual(saved["project"], "Learn to code offline")

        # Clearing works through both methods and through save_profile.
        self.assertEqual(self.game.clear_project()["project"], "")
        self.assertEqual(self.game.profile()["project_template"], "")
        self.assertEqual(self.game.project_mapping()["topics"], [])
        saved = self.game.save_profile({"project": "Start a food garden"})
        self.assertEqual(saved["project_template"], "start-garden")
        saved = self.game.save_profile({"project": ""})
        self.assertEqual(saved["project"], "")
        self.assertEqual(saved["project_template"], "")

        with self.assertRaises(LearningError):
            self.game.set_project("bad\x00project")
        with self.assertRaises(LearningError):
            self.game.set_project("x" * 300)
        with self.assertRaises(LearningError):
            self.game.set_project("", template="no-such-template")
        with self.assertRaises(LearningError):
            self.game.save_profile({"project_template": "no-such-template"})

    def test_project_mapping_text_matches_topics_and_plan_boost(self):
        self.game.save_profile({"goals": ["coding"], "style": "mixed"})
        baseline = {row["topic_id"]: row for row in self.game.plan(limit=50)}
        self.assertFalse(baseline["water-purification"]["project_match"])

        self.game.set_project("set up rainwater")
        mapping = self.game.project_mapping()
        self.assertEqual(mapping["template"], "setup-rainwater")
        self.assertIn("water-purification", mapping["topics"])
        plan = {row["topic_id"]: row for row in self.game.plan(limit=50)}
        water = plan["water-purification"]
        self.assertTrue(water["project_match"])
        self.assertIn("Matches your project: Set up rainwater", " ".join(water["reasons"]))
        self.assertGreater(water["score"], baseline["water-purification"]["score"])

        # Project domains outside the explicit list also get a small boost.
        self.game.set_project("build a rain barrel")
        plan = {row["topic_id"]: row for row in self.game.plan(limit=50)}
        project_ids = set(self.game.project_mapping()["topics"])
        self.assertTrue(all(plan[ident]["project_match"] for ident in project_ids if ident in plan))

        custom = self.game.add_custom_topic("Rain gutter repair", "Fix a leaking gutter for rainwater", "repair")
        mapping = self.game.project_mapping("Rain gutter repair")
        self.assertIn(custom["id"], mapping["topics"])

        # With no topic chosen, the top plan pick follows the project.
        picked = self.game.start_session()
        self.assertIn(picked["topic_id"], set(self.game.project_mapping()["topics"]))

    def test_state_compatibility_with_old_saved_learning_data(self):
        state_dir = self.root / ".offgrid" / "command-center"
        state_dir.mkdir(parents=True, exist_ok=True)
        legacy = {
            "version": 1,
            "created_at": "2025-01-01T00:00:00Z",
            "updated_at": "2025-01-01T00:00:00Z",
            "profile": {
                "goals": ["coding"],
                "topics": ["coding-first-steps"],
                "custom_topics": [],
                "order_mode": "recommended",
                "ordered_topic_ids": [],
                "experience": "beginner",
                "session_minutes": 15,
                "style": "mixed",
                "local_context": "",
            },
            "progress": {
                "xp": 40,
                "completed_lessons": 1,
                "streak_days": 1,
                "topics": {
                    "coding-first-steps": {
                        "mastery": 0.3,
                        "attempts": 1,
                        "completed": 1,
                        "next_review": "2025-01-02T00:00:00Z",
                    }
                },
                "badges": ["Coding starter"],
            },
            "history": [],
            "active_lesson": None,
        }
        (state_dir / "learning.json").write_text(json.dumps(legacy), encoding="utf-8")
        game = LearningGame(self.root, clock=self.clock)
        profile = game.profile()
        self.assertEqual(profile["project"], "")
        self.assertEqual(profile["project_template"], "")
        self.assertEqual(profile["goals"], ["coding"])
        # Old progress records still schedule and review cleanly.
        schedule = game.review_schedule()
        self.assertEqual(schedule[0]["topic_id"], "coding-first-steps")
        self.assertEqual(schedule[0]["weak_points"], [])
        self.assertTrue(game.due_reviews())
        exported = game.export_data()
        self.assertEqual(exported["profile"]["project"], "")
        # Save without project fields keeps working and older fields stay valid.
        saved = game.save_profile({"session_minutes": 20})
        self.assertEqual(saved["project"], "")
        self.assertEqual(saved["session_minutes"], 20)
        session = game.start_session("coding-first-steps")
        self.assertIn("teach_back", [step["type"] for step in session["steps"]])
        self.assertTrue(session["field_task"]["steps"])

    def test_project_survives_reset_and_clears_on_delete_all(self):
        self.game.set_project("Fix the generator")
        self.game.reset_progress()
        self.assertEqual(self.game.profile()["project"], "Fix the generator")
        exported = self.game.export_data()
        self.assertEqual(exported["profile"]["project"], "Fix the generator")
        self.game.delete_all(confirm=True)
        self.assertEqual(self.game.profile()["project"], "")
        self.assertEqual(self.game.profile()["project_template"], "")

    # -- field tasks -----------------------------------------------------
    def test_curated_field_tasks_cover_all_starter_topics_safely(self):
        starter_ids = {topic["id"] for topic in content.STARTER_TOPICS}
        self.assertEqual(set(content._FIELD_TASKS), starter_ids)
        titles = set()
        for topic in content.STARTER_TOPICS:
            with self.subTest(topic=topic["id"]):
                task = content.field_task_for_topic(topic)
                self.assertTrue(task["title"])
                self.assertGreaterEqual(len(task["steps"]), 2)
                self.assertLessEqual(len(task["steps"]), 8)
                self.assertTrue(task["tools"])
                self.assertTrue(task["safety"])
                self.assertTrue(task["sources"])
                self.assertIn("educational practice", " ".join(task["safety"]).lower())
                self.assertFalse(_unsafe_text(" ".join(task["steps"])))
                titles.add(task["title"])
                lesson = content.fallback_lesson(topic)
                self.assertIn("field_task", lesson)
                self.assertEqual(lesson["field_task"]["title"], task["title"])
                self.assertIn("teach_back", [step["type"] for step in lesson["steps"]])
                self.assertTrue(lesson["sources"])
                self.assertLessEqual(len(lesson["steps"]), 7)
        self.assertGreaterEqual(len(titles), 30)
        for topic_id in (
            "electrical-safety",
            "fire-safety",
            "water-purification",
            "first-aid-basics",
            "energy-battery-basics",
        ):
            lesson = content.fallback_lesson(content.topic_by_id(topic_id))
            blob = (json.dumps(lesson["field_task"]) + " " + json.dumps(lesson["safety"])).lower()
            for phrase in ("open the breaker panel", "touch live wire", "make a bomb", "eat the mushroom"):
                self.assertNotIn(phrase, blob)

    def test_custom_topic_gets_safe_generic_field_task(self):
        topic = content.make_custom_topic("Coop building", "Build a small chicken coop", "agriculture")
        task = content.field_task_for_topic(topic)
        self.assertIn("Coop building", task["title"])
        self.assertGreaterEqual(len(task["steps"]), 2)
        self.assertTrue(task["safety"])
        self.assertEqual(task["sources"][0]["title"], "OffGrid practice scaffold")
        lesson = content.fallback_lesson(topic)
        self.assertIn("field_task", lesson)
        self.assertIn("teach_back", [step["type"] for step in lesson["steps"]])
        validated = _validate_lesson(lesson, topic, source_kind="offline-bank")
        self.assertEqual(validated["field_task"]["title"], task["title"])

    def test_ai_field_task_defaults_validates_and_unsafe_falls_back(self):
        topic = content.topic_by_id("coding-first-steps")
        # Missing field_task gets the curated default.
        raw = ai_lesson()
        raw.pop("field_task")
        lesson = LessonGenerator(Provider([raw])).generate(topic)
        self.assertEqual(lesson["source_kind"], "ai-local")
        self.assertEqual(lesson["field_task"]["title"], content.field_task_for_topic(topic)["title"])
        self.assertTrue(lesson["field_task"]["safety"])
        self.assertTrue(lesson["sources"])
        self.assertIn("teach_back", [step["type"] for step in lesson["steps"]])

        # A valid custom field task is kept and safety notes are added.
        raw = ai_lesson(
            field_task={
                "title": "Write one tiny test",
                "steps": ["Create a local file with one function.", "Run one check and write the result."],
                "tools": ["Editor"],
            }
        )
        lesson = LessonGenerator(Provider([raw])).generate(topic)
        self.assertEqual(lesson["source_kind"], "ai-local")
        self.assertEqual(lesson["field_task"]["title"], "Write one tiny test")
        self.assertEqual(lesson["field_task"]["steps"][0], "Create a local file with one function.")
        self.assertTrue(lesson["field_task"]["safety"])
        self.assertEqual(lesson["field_task"]["sources"], lesson["sources"])

        # Unsafe field task instructions are rejected; two bad replies fall back.
        bad = ai_lesson(
            field_task={
                "title": "Dangerous wiring",
                "steps": ["Open the breaker panel and touch live wire."],
                "tools": [],
                "safety": [],
            }
        )
        provider = Provider([bad, json.dumps(bad)])
        lesson = LessonGenerator(provider).generate(topic)
        self.assertEqual(lesson["source_kind"], "offline-fallback")
        self.assertEqual(len(provider.calls), 2)
        self.assertIn("could not be used", provider.calls[1][-1][1].lower())
        self.assertIn("field_task", provider.calls[1][-1][1])
        self.assertEqual(lesson["field_task"]["title"], content.field_task_for_topic(topic)["title"])

        # Malformed field_task triggers a repair attempt.
        first = ai_lesson(field_task="not an object")
        provider = Provider([first, ai_lesson()])
        lesson = LessonGenerator(provider).generate(topic)
        self.assertEqual(lesson["source_kind"], "ai-local")
        self.assertEqual(len(provider.calls), 2)
        self.assertTrue(lesson["field_task"]["steps"])

    # -- sources ---------------------------------------------------------
    def test_sources_include_context_but_never_invented_citations(self):
        topic = content.topic_by_id("mechanical-tool-safety")
        manual = {"title": "My generator manual", "detail": "p. 12 fuel system", "path": "manuals/generator.pdf"}
        prompt_provider = Provider([ai_lesson(topic_id=topic["id"], sources=[{"title": "Invented Web Page", "detail": "example.com/fake"}])])
        lesson = LessonGenerator(prompt_provider).generate(
            topic, context={"sources": [manual, "notes/repair.md"]}
        )
        self.assertEqual(lesson["source_kind"], "ai-local")
        titles = [item["title"] for item in lesson["sources"]]
        self.assertNotIn("Invented Web Page", titles)
        self.assertEqual(lesson["sources"], [content.curated_sources(topic)[0]])
        prompt = "\n".join(text for _role, text in prompt_provider.calls[0])
        self.assertIn("My generator manual", prompt)
        self.assertIn("Allowed sources", prompt)
        self.assertIn("never invent", prompt.lower())

        # Allowed sources are kept; invented ones next to them are dropped.
        raw = ai_lesson(
            topic_id=topic["id"],
            sources=[
                {"title": "My generator manual", "detail": "made-up page 999"},
                {"title": "Invented Web Page", "detail": "example.com/fake"},
            ],
        )
        provider = Provider([raw])
        lesson = LessonGenerator(provider).generate(topic, context={"sources": [manual, "notes/repair.md"]})
        self.assertEqual(lesson["source_kind"], "ai-local")
        self.assertEqual(
            lesson["sources"],
            [{"title": "My generator manual", "detail": "p. 12 fuel system · manuals/generator.pdf"}],
        )
        self.assertEqual(lesson["field_task"]["sources"], lesson["sources"])
        self.assertNotIn("made-up page", json.dumps(lesson))
        self.assertNotIn("Invented Web Page", json.dumps(lesson))

        # Offline lessons show curated plus provided context sources.
        game = LearningGame(self.root, clock=self.clock)
        session = game.start_session(
            "mechanical-tool-safety",
            sources=[manual, "notes/repair.md", {"title": "x" * 500}],
        )
        self.assertEqual(session["source_kind"], "offline-fallback")
        titles = [item["title"] for item in session["sources"]]
        self.assertIn(content.curated_sources(topic)[0]["title"], titles)
        self.assertIn("My generator manual", titles)
        self.assertIn("notes/repair.md", titles)
        self.assertEqual(session["field_task"]["sources"], session["sources"])
        self.assertLessEqual(len(session["sources"]), 5)

        # Context sources are capped and unsafe control text does not leak.
        many = [f"Source {i}" for i in range(10)] + ["bad\x00source"]
        provider = Provider([ai_lesson(topic_id=topic["id"])])
        lesson = LessonGenerator(provider).generate(topic, context={"sources": many})
        self.assertLessEqual(len(lesson["sources"]), 5)
        self.assertNotIn("\x00", json.dumps(lesson))
        # The prompt contains only the allowed sources, not the invented ones.
        prompt = "\n".join(text for _role, text in provider.calls[0])
        self.assertNotIn("Invented Web Page", prompt)

    # -- teach-back ------------------------------------------------------
    def test_teach_back_is_non_punitive_and_awards_completion(self):
        game = self.game
        game.save_profile({"goals": ["coding"], "style": "mixed"})
        session = game.start_session("coding-first-steps")
        teach_index = next(
            index for index, step in enumerate(session["steps"]) if step["type"] == "teach_back"
        )
        teach_step = session["steps"][teach_index]
        self.assertTrue(teach_step["prompt"])
        self.assertTrue(teach_step["rubric"])
        self.assertEqual(teach_step["accept"], [])
        self.assertEqual(teach_step["answer"], "")

        # Too short is not "reasonable"; it does not complete the step.
        short = game.answer(session["lesson_id"], teach_index, "ok")
        self.assertFalse(short["correct"])
        self.assertTrue(short["feedback"])
        self.assertFalse(short["completed"])

        # Any clear explanation works, with no keyword checks.
        answer = "I keep each piece small and ask a qualified person when unsure."
        accepted = game.answer(session["lesson_id"], teach_index, answer)
        self.assertTrue(accepted["correct"])
        self.assertFalse(accepted["completed"])
        self.assertGreater(accepted["xp_awarded"], 0)
        self.assertEqual(accepted["rubric"], teach_step["rubric"])
        self.assertIn("thank you", accepted["feedback"].lower())
        self.assertNotIn("wrong", accepted["feedback"].lower())

        # Finish the first lesson and verify teach-back helped complete it.
        for index, step in enumerate(session["steps"]):
            if index == teach_index:
                continue
            game.answer(session["lesson_id"], index, answer_for(step))
        final = game.answer(session["lesson_id"], len(session["steps"]), answer_for(session["final_challenge"]))
        self.assertTrue(final["completed"])
        dup = game.answer(session["lesson_id"], teach_index, answer)
        self.assertTrue(dup["duplicate"])
        self.assertEqual(dup["xp_awarded"], 0)
        self.assertTrue(dup["rubric"])

        # Different wording is accepted too; use a fresh lesson to check.
        session2 = game.start_session("coding-first-steps")
        idx2 = next(i for i, step in enumerate(session2["steps"]) if step["type"] == "teach_back")
        other = game.answer(
            session2["lesson_id"], idx2, "Keep the job safe, make one change and check it again."
        )
        self.assertTrue(other["correct"])

    def test_teach_back_validation_and_ai_lesson_support(self):
        topic = content.topic_by_id("coding-first-steps")
        raw = ai_lesson()
        validated = _validate_lesson(raw, topic, source_kind="ai-local")
        teach = next(step for step in validated["steps"] if step["type"] == "teach_back")
        self.assertEqual(teach["rubric"], ["Name the rule", "Give one safe check"])
        raw["steps"][1]["rubric"] = []
        validated = _validate_lesson(raw, topic, source_kind="ai-local")
        teach = next(step for step in validated["steps"] if step["type"] == "teach_back")
        self.assertEqual(teach["rubric"], list(TEACH_BACK_RUBRIC))

        provider = Provider([ai_lesson()])
        session = self.game.start_session("coding-first-steps", provider=provider)
        self.assertEqual(session["source_kind"], "ai-local")
        t_index = next(i for i, step in enumerate(session["steps"]) if step["type"] == "teach_back")
        result = self.game.answer(session["lesson_id"], t_index, "Reproduce first, change one line, test again.")
        self.assertTrue(result["correct"])
        self.assertTrue(result["rubric"])
        self.assertNotIn("Correct.", result["feedback"])
        prompt = "\n".join(text for _role, text in provider.calls[0])
        self.assertIn("teach_back", prompt)
        self.assertIn("field_task", prompt)

    # -- retrieval and spaced review ------------------------------------
    def test_review_interval_weak_returns_sooner_strong_later(self):
        self.assertGreater(review_interval_days(0.96, 0), review_interval_days(0.85, 0))
        self.assertGreater(review_interval_days(0.85, 0), review_interval_days(0.65, 0))
        self.assertGreater(review_interval_days(0.65, 0), review_interval_days(0.3, 0))
        self.assertGreater(review_interval_days(0.3, 0), review_interval_days(0.3, 1))
        self.assertGreater(review_interval_days(0.7, 1), review_interval_days(0.7, 2))
        self.assertGreater(review_interval_days(0.7, 2), review_interval_days(0.7, 3))
        self.assertEqual(review_interval_days(0.1, 3), 1)
        self.assertGreaterEqual(review_interval_days(0.96, 0), 30)

    def test_weak_answers_schedule_sooner_and_expose_weak_points(self):
        game = self.game
        game.save_profile({"goals": ["coding"]})
        clock = self.clock

        # Strong lesson: no wrong answers.
        strong = game.start_session("coding-first-steps")
        for index, step in enumerate(strong["steps"] + [strong["final_challenge"]]):
            result = game.answer(strong["lesson_id"], index, answer_for(step))
        self.assertTrue(result["completed"])
        strong_record = game.progress()["topics"]["coding-first-steps"]
        strong_due = strong_record["next_review"]
        self.assertEqual(strong_record["weak_points"], [])
        self.assertIn("Strong recall", strong_record["review_reason"])
        self.assertGreaterEqual(strong_record["review_interval_days"], 2)

        # Weak lesson: miss one step twice, then complete the rest correctly.
        weak = game.start_session("coding-debugging")
        wrong_step = weak["steps"][0]
        wrong_answer = (
            "A wrong option" if wrong_step["type"] in ("multiple_choice", "scenario_choice") else "wrong answer"
        )
        self.assertFalse(game.answer(weak["lesson_id"], 0, wrong_answer)["correct"])
        self.assertFalse(game.answer(weak["lesson_id"], 0, wrong_answer)["correct"])
        for index, step in enumerate(weak["steps"] + [weak["final_challenge"]]):
            if index == 0:
                game.answer(weak["lesson_id"], 0, answer_for(step))
            else:
                game.answer(weak["lesson_id"], index, answer_for(step))
        weak_record = game.progress()["topics"]["coding-debugging"]
        self.assertTrue(weak_record["weak_points"])
        self.assertIn("error", weak_record["weak_points"][0].lower())
        self.assertEqual(weak_record["review_interval_days"], 1)
        self.assertIn("Missed", weak_record["review_reason"])
        self.assertNotEqual(weak_record["next_review"], strong_due)

        schedule = game.review_schedule()
        by_topic = {row["topic_id"]: row for row in schedule}
        self.assertEqual(by_topic["coding-debugging"]["interval_days"], 1)
        self.assertEqual(by_topic["coding-debugging"]["weak_points"], weak_record["weak_points"])
        self.assertTrue(by_topic["coding-first-steps"]["due"] is False)

        # Advance 1 day + a little: the weak topic is due; the strong lesson is not.
        clock.advance(86400 + 3600)
        due = game.due_reviews()
        due_by_topic = {row["topic_id"]: row for row in due}
        self.assertIn("coding-debugging", due_by_topic)
        self.assertEqual(due_by_topic["coding-debugging"]["days_overdue"], 0)
        self.assertTrue(due_by_topic["coding-debugging"]["weak_points"])
        self.assertIn("missed", due_by_topic["coding-debugging"]["reason"].lower())
        if strong_record["review_interval_days"] > 2:
            self.assertNotIn("coding-first-steps", due_by_topic)

        # Plan shows due review and weak points.
        plan = {row["topic_id"]: row for row in game.plan(limit=50)}
        row = plan["coding-debugging"]
        self.assertIn("Spaced review is due", " ".join(row["reasons"]))
        self.assertIn("Review weak points from last time", " ".join(row["reasons"]))
        self.assertTrue(row["weak_points"])
        self.assertEqual(row["status"], "review_due")

        # The next lesson prompt passes the weak points back to the model.
        provider = Provider([ai_lesson(topic_id="coding-debugging")])
        game.start_session("coding-debugging", provider=provider)
        prompt = "\n".join(text for _role, text in provider.calls[0])
        self.assertIn("Weak points to revisit", prompt)
        self.assertIn("error", prompt.lower())

        # The strong lesson's later review date arrives and is exposed clearly.
        clock.advance(40 * 86400)
        due_later = {row["topic_id"]: row for row in game.due_reviews()}
        self.assertIn("coding-first-steps", due_later)
        self.assertGreaterEqual(due_later["coding-first-steps"]["days_overdue"], 1)

    def test_project_context_in_fallback_story_and_ai_prompt(self):
        self.game.save_profile({"goals": ["mechanical"], "project": "fix the generator"})
        session = self.game.start_session("mechanical-tool-safety")
        self.assertIn("Fix the generator", session["story"])
        provider = Provider([ai_lesson(topic_id="mechanical-tool-safety")])
        self.game.start_session("mechanical-tool-safety", provider=provider)
        prompt = "\n".join(text for _role, text in provider.calls[0])
        self.assertIn("Fix the generator", prompt)
        self.assertIn("Matches your project", " ".join(
            reason for row in self.game.plan(limit=50) for reason in row["reasons"]
        ))


if __name__ == "__main__":
    unittest.main()
