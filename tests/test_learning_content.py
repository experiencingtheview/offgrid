import copy
import unittest

from offgrid import learning_content as content
from offgrid.learning_content import (
    DOMAINS,
    STARTER_TOPICS,
    STEP_TYPES,
    LearningContentError,
    all_topics,
    domains_summary,
    curated_sources,
    fallback_lesson,
    local_context_note,
    make_custom_topic,
    quick_start_lesson,
    safety_guidance,
    topic_by_id,
)


class CatalogTests(unittest.TestCase):
    def test_domains_cover_required_subjects(self):
        summary = domains_summary()
        ids = {item["id"] for item in summary}
        for required in (
            "coding",
            "survival",
            "scavenging",
            "mechanical",
            "electrical",
            "agriculture",
            "custom",
        ):
            self.assertIn(required, ids)
        self.assertGreaterEqual(len(ids), 20)
        self.assertNotIn("custom", {item["id"] for item in STARTER_TOPICS})
        for item in summary:
            for key in ("id", "name", "description", "icon", "risk", "color"):
                self.assertIn(key, item)
            self.assertIn(item["risk"], ("low", "medium", "high"))

    def test_starter_topics_are_complete_unique_and_linked(self):
        ids = [topic["id"] for topic in STARTER_TOPICS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(STARTER_TOPICS), 24)
        domains = {topic["domain"] for topic in STARTER_TOPICS}
        for required in ("coding", "survival", "scavenging", "mechanical", "electrical", "agriculture"):
            self.assertIn(required, domains)
        for topic in STARTER_TOPICS:
            with self.subTest(topic=topic["id"]):
                self.assertIn(topic["domain"], DOMAINS)
                self.assertNotEqual(topic["domain"], "custom")
                self.assertTrue(topic["title"])
                self.assertTrue(topic["summary"])
                self.assertTrue(topic["why"])
                self.assertIn(topic["risk"], ("low", "medium", "high"))
                self.assertGreaterEqual(topic["essential"], 1)
                self.assertLessEqual(topic["essential"], 5)
                self.assertGreaterEqual(len(topic["keywords"]), 3)
                self.assertFalse(topic["custom"])
                self.assertGreaterEqual(topic["estimated_minutes"], 5)
                self.assertLessEqual(topic["estimated_minutes"], 45)
                for prerequisite in topic["prerequisites"]:
                    self.assertIn(prerequisite, ids)

    def test_lookup_and_custom_topics_are_not_limited(self):
        self.assertEqual(topic_by_id("coding-first-steps")["domain"], "coding")
        self.assertIsNone(topic_by_id("no-such-topic"))
        first = make_custom_topic("Solar oven cooking", "Cook food with sunlight and a safe box.", "energy")
        second = make_custom_topic("Blacksmithing", "Shape heated metal with hand tools.", "custom")
        third = make_custom_topic("Rocket science", "Learn orbits and thrust basics.")
        self.assertTrue(first["custom"])
        self.assertEqual(first["title"], "Solar oven cooking")
        self.assertEqual(first["domain"], "energy")
        self.assertEqual(second["domain"], "custom")
        self.assertEqual(third["domain"], "custom")
        self.assertTrue(second["id"].startswith("custom-blacksmithing-"))
        self.assertNotEqual(first["id"], second["id"])
        self.assertTrue(first["safety"])
        self.assertTrue(second["safety"])
        custom = [first, second, third]
        self.assertEqual(len(all_topics(custom)), len(STARTER_TOPICS) + 3)
        self.assertEqual(topic_by_id(first["id"], custom)["title"], "Solar oven cooking")
        self.assertNotIn(first["id"], [topic["id"] for topic in all_topics()])

    def test_custom_topic_validation(self):
        with self.assertRaises(LearningContentError):
            make_custom_topic("", "empty")
        with self.assertRaises(LearningContentError):
            make_custom_topic("   ")
        with self.assertRaises(LearningContentError):
            make_custom_topic("bad\x00title")
        with self.assertRaises(LearningContentError):
            make_custom_topic("Line\nbreak")
        with self.assertRaises(LearningContentError):
            make_custom_topic("x" * 500)
        long_description = make_custom_topic("ok", "a" * 900, "unknown-domain")
        self.assertEqual(long_description["domain"], "custom")
        self.assertLessEqual(len(long_description["summary"]), 1000)
        with self.assertRaises(LearningContentError):
            make_custom_topic("ok", "a" * 1200)

    def test_unknown_domain_falls_back_to_custom(self):
        topic = make_custom_topic("Basket weaving", "Weave reeds into a basket.", "handicrafts")
        self.assertEqual(topic["domain"], "custom")

    def test_risk_inference_and_high_risk_safety(self):
        risky = make_custom_topic("Mains panel wiring", "Replace a breaker")
        self.assertEqual(risky["risk"], "high")
        notes = " ".join(safety_guidance(risky)).lower()
        self.assertIn("qualified electrician", notes)
        self.assertIn("live mains", notes)
        mushroom = make_custom_topic("Wild mushroom foraging", "Find edible mushrooms")
        self.assertIn("eat only identified plants and mushrooms", " ".join(safety_guidance(mushroom)).lower())
        fire = topic_by_id("fire-safety")
        fire_notes = " ".join(safety_guidance(fire)).lower()
        self.assertIn("never leave a flame", fire_notes)
        first_aid = " ".join(safety_guidance(topic_by_id("first-aid-basics"))).lower()
        self.assertIn("not medical diagnosis", first_aid)
        water = " ".join(safety_guidance(topic_by_id("water-purification"))).lower()
        self.assertIn("public-health", water)
        drone = make_custom_topic("Drone survey", "Map a neighbor's field")
        self.assertIn("authorized", " ".join(safety_guidance(drone)).lower())
        self.assertIn("educational practice", " ".join(safety_guidance(topic_by_id("coding-first-steps"))).lower())

    def test_catalog_copies_are_not_live_references(self):
        topic = STARTER_TOPICS[0]
        original = copy.deepcopy(topic)
        listed = all_topics()
        listed[0]["title"] = "changed"
        self.assertEqual(topic["title"], original["title"])
        summary = domains_summary()
        summary[0]["name"] = "changed"
        self.assertNotEqual(DOMAINS["coding"]["name"], "changed")


class FallbackLessonTests(unittest.TestCase):
    def assertValidLesson(self, lesson, topic):
        self.assertEqual(lesson["schema"], 1)
        self.assertEqual(lesson["topic_id"], topic["id"])
        self.assertEqual(lesson["domain"], topic["domain"])
        self.assertIn(lesson["level"], (1, 2, 3, 4, 5))
        self.assertGreaterEqual(lesson["estimated_minutes"], 5)
        self.assertLessEqual(lesson["estimated_minutes"], 45)
        for key in ("story", "hook", "title"):
            self.assertTrue(lesson[key])
        self.assertGreaterEqual(len(lesson["objectives"]), 3)
        self.assertGreaterEqual(len(lesson["safety"]), 1)
        self.assertGreaterEqual(len(lesson["principles"]), 2)
        self.assertEqual(lesson["source_kind"], "offline-bank")
        self.assertIn("field_task", lesson)
        self.assertGreaterEqual(len(lesson["field_task"]["steps"]), 2)
        self.assertTrue(lesson["field_task"]["safety"])
        self.assertTrue(lesson["sources"])
        self.assertEqual(lesson["field_task"]["sources"], lesson["sources"])
        self.assertIn("teach_back", [step["type"] for step in lesson["steps"]])
        self.assertGreaterEqual(len(lesson["steps"]), 4)
        self.assertLessEqual(len(lesson["steps"]), 7)
        self.assertEqual(lesson["field_task"]["sources"], lesson["sources"])
        self.assertTrue(lesson["sources"])
        self.assertTrue(lesson["worked_example"]["thinking"])
        self.assertTrue(lesson["worked_example"]["answer"])
        self.assertGreaterEqual(len(lesson["glossary"]), 2)
        self.assertTrue(lesson["local_note"])
        step_ids = [step["id"] for step in lesson["steps"]]
        self.assertEqual(len(step_ids), len(set(step_ids)))
        for step in lesson["steps"]:
            self.assertIn(step["type"], STEP_TYPES)
            self.assertTrue(step["prompt"])
            self.assertTrue(step["explanation"])
            self.assertTrue(step["hint"])
            self.assertGreater(step["xp"], 0)
            answer = step.get("answer")
            if step["type"] in (
                "multiple_choice",
                "scenario_choice",
                "branching_scenario",
                "spot_mistake",
                "manual_lookup",
            ):
                self.assertIsInstance(step["options"], list)
                self.assertIn(answer, step["options"])
            elif step["type"] == "true_false":
                self.assertIn(answer, ("true", "false"))
                self.assertIn(answer, step.get("options", []))
            elif step["type"] == "order":
                self.assertIsInstance(answer, list)
                self.assertEqual(sorted(answer), sorted(step["options"]))
            elif step["type"] in ("fill_blank", "plan", "code"):
                self.assertTrue(step.get("accept"))
                self.assertIsInstance(step["accept"], list)
            elif step["type"] == "reflection":
                self.assertEqual(answer, "")
                self.assertEqual(step.get("accept"), [])
            elif step["type"] == "teach_back":
                self.assertEqual(answer, "")
                self.assertEqual(step.get("accept"), [])
                self.assertTrue(step.get("rubric"))
                self.assertTrue(step.get("model_answer"))
        challenge = lesson["final_challenge"]
        for key in ("prompt", "type", "answer", "explanation"):
            self.assertIn(key, challenge)
        self.assertIn(challenge["type"], STEP_TYPES)
        if challenge["type"] in (
            "multiple_choice",
            "scenario_choice",
            "branching_scenario",
            "spot_mistake",
            "manual_lookup",
        ):
            self.assertIn(challenge["answer"], challenge["options"])
        reward = lesson["reward"]
        self.assertGreater(reward["xp"], 0)
        self.assertTrue(reward["badge"])

    def test_every_starter_topic_has_valid_offline_lesson(self):
        for topic in STARTER_TOPICS:
            with self.subTest(topic=topic["id"]):
                lesson = fallback_lesson(topic)
                self.assertValidLesson(lesson, topic)

    def test_all_styles_produce_valid_interactive_steps(self):
        topic = topic_by_id("coding-debugging")
        seen_types = set()
        for style in ("mixed", "story", "puzzle", "hands-on", "code"):
            lesson = fallback_lesson(topic, style=style)
            self.assertValidLesson(lesson, topic)
            seen_types.update(step["type"] for step in lesson["steps"])
        self.assertIn("code", seen_types)
        self.assertIn("order", seen_types)
        self.assertIn("plan", seen_types)
        self.assertIn("reflection", seen_types)

    def test_style_and_profile_adaptation(self):
        topic = topic_by_id("agriculture-soil-basics")
        lesson = fallback_lesson(
            topic,
            profile={"style": "hands-on", "time_per_session": 8, "goals": "grow food"},
            mastery=0.1,
        )
        self.assertEqual(lesson["level"], 1)
        self.assertLessEqual(lesson["estimated_minutes"], 8)
        self.assertIn("grow food", lesson["story"])
        self.assertIn("hands-on", lesson["story"].lower())
        self.assertIn("plan", [step["type"] for step in lesson["steps"]])
        higher = fallback_lesson(topic, mastery=0.9)
        self.assertEqual(higher["level"], 5)
        self.assertIn("level 5", higher["title"].lower())
        self.assertEqual(len(higher["objectives"]), 4)
        choice = fallback_lesson(topic, style="not-a-style")
        self.assertEqual(choice["id"], fallback_lesson(topic, style="mixed")["id"])

    def test_fallback_is_deterministic(self):
        topic = topic_by_id("water-purification")
        first = fallback_lesson(topic, profile={"goals": "water"}, mastery=0.45, style="puzzle")
        second = fallback_lesson(topic, profile={"goals": "water"}, mastery=0.45, style="puzzle")
        self.assertEqual(first, second)
        self.assertNotEqual(first["id"], fallback_lesson(topic, mastery=0.9)["id"])

    def test_high_risk_topics_do_not_teach_dangerous_procedures(self):
        banned = ("strip the live wire", "open the breaker panel", "eat the mushroom", "make a bomb", "gunpowder")
        for topic in STARTER_TOPICS:
            if topic["risk"] != "high":
                continue
            with self.subTest(topic=topic["id"]):
                lesson = fallback_lesson(topic)
                blob = repr(lesson).lower()
                for phrase in banned:
                    self.assertNotIn(phrase, blob)
                self.assertIn("educational practice", " ".join(lesson["safety"]).lower())

    def test_curated_lessons_are_topic_specific_and_varied(self):
        all_prompts = set()
        for topic in STARTER_TOPICS:
            with self.subTest(topic=topic["id"]):
                lesson = fallback_lesson(topic)
                self.assertGreaterEqual(len(lesson["steps"]), 5)
                self.assertLessEqual(len(lesson["steps"]), 7)
                types = {step["type"] for step in lesson["steps"]}
                self.assertGreaterEqual(len(types), 4)
                self.assertIn("reflection", types)
                prompts = {step["prompt"] for step in lesson["steps"]}
                self.assertEqual(len(prompts), len(lesson["steps"]))
                self.assertFalse(prompts & all_prompts, f"shared prompts in {topic['id']}")
                all_prompts.update(prompts)
                lower = repr(lesson).lower()
                self.assertNotIn("opening move: what do you do first in this", lower)
                self.assertNotIn("check it with a small ____", lower)

    def test_required_subjects_contain_real_safe_content(self):
        expected = {
            "coding-debugging": ["error", "reproduce", "input"],
            "coding-functions-tests": ["function", "test", "edge"],
            "survival-priorities": ["shelter", "danger", "signal"],
            "water-purification": ["boil", "filter", "public-health"],
            "survival-shelter": ["ventilation", "insulate", "fuel"],
            "fire-safety": ["extinguisher", "unattended", "clearance"],
            "scavenging-safe-salvage": ["gloves", "unknown", "permission"],
            "mechanical-tool-safety": ["eye protection", "wrench", "inspect"],
            "electrical-safety": ["mains", "qualified electrician", "low-voltage"],
            "electrical-multimeter": ["range", "known source", "mains"],
            "energy-battery-basics": ["charger", "fuse", "swollen"],
            "agriculture-soil-basics": ["compost", "mulch", "drainage"],
            "agriculture-seed-starting": ["moisture", "thin", "light"],
            "agriculture-composting": ["greens", "browns", "turn"],
            "agriculture-crop-rotation": ["family", "rotate", "pollinator"],
        }
        for topic_id, keywords in expected.items():
            topic = topic_by_id(topic_id)
            lesson = fallback_lesson(topic)
            blob = repr(lesson).lower()
            for word in keywords:
                self.assertIn(word, blob, f"{topic_id} should mention {word}")

    def test_story_formats_profile_goals_without_python_list_repr(self):
        topic = topic_by_id("coding-debugging")
        lesson = fallback_lesson(topic, profile={"goals": ["offgrid_living", "grow food"]})
        self.assertIn("offgrid_living, grow food", lesson["story"])
        self.assertNotIn("['", lesson["story"])
        self.assertNotIn("Your larger goal is: [", lesson["story"])
        self.assertEqual(len(lesson["safety"]), len({item.lower() for item in lesson["safety"]}))

    def test_interactive_grading_matches_curated_answer_shapes(self):
        for topic in STARTER_TOPICS:
            lesson = fallback_lesson(topic)
            for step in lesson["steps"]:
                if step["type"] == "order":
                    self.assertEqual(sorted(step["answer"]), sorted(step["options"]))
                if step["type"] in ("fill_blank", "code", "plan"):
                    self.assertTrue(all(item == item.lower() for item in step["accept"]))
                    self.assertTrue(all(len(item) <= 160 for item in step["accept"]))
            challenge = lesson["final_challenge"]
            self.assertEqual(challenge["type"], "scenario_choice")
            self.assertIn(challenge["answer"], challenge["options"])

    def test_offline_lessons_include_worked_example_glossary_and_local_note(self):
        topic = topic_by_id("coding-debugging")
        lesson = fallback_lesson(
            topic,
            profile={"region": "Canada", "units": "imperial", "emergency_number": "911"},
        )
        self.assertTrue(lesson["worked_example"]["title"])
        self.assertTrue(lesson["worked_example"]["prompt"])
        self.assertGreaterEqual(len(lesson["worked_example"]["thinking"]), 2)
        self.assertTrue(lesson["worked_example"]["answer"])
        self.assertTrue(lesson["worked_example"]["takeaway"])
        glossary = lesson["glossary"]
        self.assertGreaterEqual(len(glossary), 2)
        for entry in glossary:
            self.assertTrue(entry["term"])
            self.assertTrue(entry["definition"])
        self.assertIn("911", lesson["local_note"])
        self.assertIn("Canada", lesson["local_note"])
        self.assertIn("imperial", lesson["local_note"].lower())
        teach = next(step for step in lesson["steps"] if step["type"] == "teach_back")
        self.assertTrue(teach["model_answer"])

    def test_custom_topics_get_domain_aware_not_identical_lessons(self):
        solar = make_custom_topic("Solar oven cooking", "Cook food with sunlight and a safe box.", "energy")
        rocket = make_custom_topic("Rocket science", "Learn orbits and thrust basics.", "custom")
        wiring = make_custom_topic("Mains panel wiring", "Replace a breaker", "electrical")
        coding = make_custom_topic("Python task tracker", "Build a small offline tracker.", "coding")
        lessons = [fallback_lesson(topic) for topic in (solar, rocket, wiring, coding)]
        for topic, lesson in zip((solar, rocket, wiring, coding), lessons):
            self.assertValidLesson(lesson, topic)
            self.assertIn(topic["title"].lower(), repr(lesson).lower())
        self.assertNotEqual({s["prompt"] for s in lessons[0]["steps"]}, {s["prompt"] for s in lessons[1]["steps"]})
        wiring_blob = repr(lessons[2]).lower()
        self.assertIn("qualified electrician", wiring_blob)
        self.assertIn("low-voltage", wiring_blob)
        coding_blob = repr(lessons[3]).lower()
        self.assertIn("input", coding_blob)
        self.assertIn("output", coding_blob)
        self.assertNotIn("make a bomb", wiring_blob)

    def test_fallback_requires_topic_title(self):
        with self.assertRaises(LearningContentError):
            fallback_lesson({})
        with self.assertRaises(LearningContentError):
            fallback_lesson({"title": ""})

    def test_game_templates_cover_varied_styles_and_games(self):
        templates = content.game_templates()
        self.assertEqual(len(templates), 8)
        ids = {item["id"] for item in templates}
        self.assertEqual(len(ids), len(templates))
        for template in templates:
            self.assertTrue(template["title"])
            self.assertTrue(template["summary"])
            self.assertGreaterEqual(len(set(template["games"]) & set(content.INTERACTIVE_GAME_TYPES)), 2)
            self.assertTrue(set(template["games"]) <= set(content.INTERACTIVE_GAME_TYPES))
        by_id = {item["id"]: item for item in templates}
        self.assertEqual(by_id["review-remix"]["title"], "Review remix")
        self.assertEqual(by_id["review-remix"]["games"], ["sort", "match"])
        self.assertEqual(by_id["review-remix"]["styles"], ["mixed"])
        self.assertEqual(by_id["review-remix"]["experience"], ["beginner", "some", "confident"])
        self.assertEqual(by_id["mastery-forge"]["title"], "Mastery forge")
        self.assertEqual(by_id["mastery-forge"]["games"], ["build", "sort"])
        self.assertEqual(by_id["mastery-forge"]["styles"], ["mixed", "puzzle", "hands-on", "code"])
        self.assertEqual(by_id["mastery-forge"]["experience"], ["some", "confident"])

    def test_game_template_selection_keeps_defaults_and_reaches_new_templates(self):
        topic = topic_by_id("coding-first-steps")
        defaults = {
            ("mixed", "beginner"): "quick-match",
            ("code", "confident"): "code-lab",
            ("story", "beginner"): "quick-match",
            ("story", "confident"): "story-quest",
            ("puzzle", "confident"): "puzzle-path",
            ("hands-on", "some"): "field-mission",
        }
        for (style, experience), expected in defaults.items():
            with self.subTest(style=style, experience=experience):
                picked = content.choose_game_template(
                    topic, {"style": style, "experience": experience}, style, 0.0
                )["id"]
                self.assertEqual(picked, expected)
        others = {
            item["id"]: 3
            for item in content.game_templates()
            if item["id"] not in ("review-remix", "mastery-forge")
        }
        review_profile = {
            "style": "mixed",
            "experience": "beginner",
            "game_template_history": dict(others),
        }
        self.assertEqual(
            content.choose_game_template(topic, review_profile, "mixed", 0.0)["id"],
            "review-remix",
        )
        forge_profile = {
            "style": "mixed",
            "experience": "some",
            "game_template_history": dict(others),
        }
        self.assertEqual(
            content.choose_game_template(topic, forge_profile, "mixed", 0.0)["id"],
            "review-remix",
        )
        self.assertEqual(
            content.choose_game_template(topic, forge_profile, "mixed", 0.85)["id"],
            "mastery-forge",
        )
        # New templates can also win through real least-played game history.
        seen = []
        history = {}
        for _ in range(6):
            profile = {
                "style": "puzzle",
                "experience": "confident",
                "game_template_history": dict(history),
            }
            picked = content.choose_game_template(topic, profile, "puzzle", 0.85)["id"]
            seen.append(picked)
            history[picked] = history.get(picked, 0) + 1
        self.assertIn("mastery-forge", seen)

    def test_fallback_lessons_replace_quiz_steps_with_template_games(self):
        for topic in STARTER_TOPICS:
            for template in content.game_templates():
                profile = {"style": "mixed", "experience": "beginner", "game_template": template["id"]}
                lesson = fallback_lesson(topic, profile=profile, style="mixed")
                self.assertValidLesson(lesson, topic)
                self.assertEqual(lesson["game_template"], template["id"])
                self.assertEqual(lesson["game_title"], template["title"])
                types = [step["type"] for step in lesson["steps"]]
                interactive = [kind for kind in types if kind in content.INTERACTIVE_GAME_TYPES]
                self.assertGreaterEqual(len(set(interactive)), 2, (topic["id"], template["id"], types))
                for game in template["games"]:
                    self.assertIn(game, types, (topic["id"], template["id"]))
                    self.assertIn(game, lesson["game_types"], (topic["id"], template["id"]))
                self.assertIn("teach_back", types)
                self.assertIn("reflection", types)


class SourceCardAndQuickStartTests(unittest.TestCase):
    def test_every_starter_topic_has_verified_source_cards(self):
        publishers = set()
        for topic in STARTER_TOPICS:
            with self.subTest(topic=topic["id"]):
                cards = curated_sources(topic)
                self.assertTrue(cards)
                self.assertLessEqual(len(cards), 6)
                for card in cards:
                    for key in (
                        "title",
                        "detail",
                        "publisher",
                        "section",
                        "edition",
                        "license",
                        "attribution",
                        "checked_at",
                        "review_at",
                        "local_note",
                    ):
                        self.assertTrue(card.get(key), f"{topic['id']} missing {key}")
                    self.assertTrue(card["url"].startswith("https://"))
                    self.assertNotIn("OffGrid offline lesson bank", card["title"])
                    self.assertIn("local", card["local_note"].lower())
                    publishers.add(card["publisher"])
                self.assertTrue(cards[0]["title"])
                self.assertEqual(cards, curated_sources(topic))
                # Copies must not change the shared registry.
                cards[0]["title"] = "changed"
                self.assertNotEqual(curated_sources(topic)[0]["title"], "changed")
        self.assertGreaterEqual(len(publishers), 12)

    def test_source_registry_covers_all_starter_topics_with_safe_urls(self):
        from offgrid import learning_sources

        registry_topics = set()
        for card in learning_sources.all_source_cards():
            self.assertTrue(card["url"].startswith("https://"))
            self.assertNotIn("javascript:", card["url"].lower())
            for key in ("publisher", "license", "checked_at", "review_at", "local_note"):
                self.assertTrue(card.get(key))
        for topic in STARTER_TOPICS:
            registry_topics.add(topic["id"])
            self.assertTrue(learning_sources.sources_for_topic(topic["id"]))
        self.assertEqual(registry_topics, {topic["id"] for topic in STARTER_TOPICS})
        custom = make_custom_topic("Solar oven cooking", "Cook with sunlight")
        scaffold = curated_sources(custom)
        self.assertEqual(scaffold[0]["title"], "OffGrid practice scaffold")
        self.assertEqual(scaffold[0]["url"], "")
        self.assertIn("No verified manual", scaffold[0]["local_note"])

    def test_quick_start_lessons_use_new_step_types_and_supports(self):
        for topic in STARTER_TOPICS:
            with self.subTest(topic=topic["id"]):
                lesson = quick_start_lesson(topic)
                self.assertEqual(lesson["estimated_minutes"], 5)
                self.assertTrue(lesson["quick_start"])
                self.assertEqual(lesson["source_kind"], "offline-bank")
                types = [step["type"] for step in lesson["steps"]]
                for expected in ("spot_mistake", "manual_lookup", "branching_scenario", "teach_back"):
                    self.assertIn(expected, types)
                self.assertEqual(len(types), 4)
                self.assertLessEqual(len(lesson["steps"]), 7)
                prompts = {step["prompt"] for step in lesson["steps"]}
                self.assertEqual(len(prompts), len(lesson["steps"]))
                for step in lesson["steps"]:
                    if step["type"] in ("spot_mistake", "manual_lookup", "branching_scenario"):
                        self.assertIn(step["answer"], step["options"])
                        self.assertGreaterEqual(len(step["options"]), 2)
                    if step["type"] == "teach_back":
                        self.assertEqual(step["answer"], "")
                        self.assertEqual(step["accept"], [])
                        self.assertTrue(step["model_answer"])
                        self.assertTrue(step["rubric"])
                self.assertTrue(lesson["sources"])
                self.assertEqual(lesson["field_task"]["sources"], lesson["sources"])
                self.assertTrue(lesson["worked_example"]["thinking"])
                self.assertTrue(lesson["worked_example"]["answer"])
                self.assertGreaterEqual(len(lesson["glossary"]), 2)
                self.assertEqual(lesson["game_template"], "quick-start")
                self.assertEqual(lesson["game_title"], "5-minute start")
                self.assertIn("scenario_choice", lesson["game_types"])
                self.assertNotIn("match", lesson["game_types"])
                self.assertEqual(lesson["final_challenge"]["type"], "scenario_choice")
                self.assertIn(lesson["final_challenge"]["answer"], lesson["final_challenge"]["options"])
                if topic["risk"] == "high":
                    blob = repr(lesson).lower()
                    for phrase in ("strip the live wire", "open the breaker panel", "eat the mushroom"):
                        self.assertNotIn(phrase, blob)

    def test_glossary_is_topic_specific_without_false_matches(self):
        from offgrid import learning_sources

        food_terms = [entry["term"] for entry in learning_sources.glossary_for(topic_by_id("food-preservation"))]
        self.assertIn("botulism", food_terms)
        self.assertNotIn("current", food_terms)
        textile = learning_sources.glossary_for(topic_by_id("textiles-mending"))
        self.assertEqual([entry["term"] for entry in textile], ["thread", "patch", "seam"])
        self.assertIn("sewing", textile[0]["definition"])
        self.assertNotIn("halt and catch fire", [entry["term"] for entry in learning_sources.GLOSSARY])
        for topic in STARTER_TOPICS:
            with self.subTest(topic=topic["id"]):
                entries = learning_sources.glossary_for(topic)
                labels = [entry["term"] for entry in entries]
                self.assertGreaterEqual(len(entries), 2)
                self.assertNotIn("Stop rule", labels)
                self.assertNotIn(topic["title"], labels)
                expected = learning_sources.TOPIC_GLOSSARY.get(topic["id"])
                self.assertTrue(expected)
                self.assertTrue(set(labels).issubset(set(expected)))

    def test_source_cards_attach_nhs_and_fix_cdc_url(self):
        from urllib.parse import urlsplit

        from offgrid import learning_sources

        first_aid = [card["id"] for card in curated_sources(topic_by_id("first-aid-basics"))]
        self.assertIn("nhs-first-aid", first_aid)
        planning = [card for card in curated_sources(topic_by_id("planning-emergency")) if card["id"] == "cdc-preparedness"]
        self.assertEqual(len(planning), 1)
        self.assertEqual(planning[0]["url"], "https://emergency.cdc.gov/")
        self.assertNotIn("cdc-preparedness", first_aid)
        # Every curated card points below the site root, not only to a homepage.
        for card in learning_sources.all_source_cards():
            with self.subTest(card=card["id"]):
                parts = urlsplit(card["url"])
                self.assertTrue(parts.path.strip("/") or parts.netloc == "emergency.cdc.gov")
        by_id = {card["id"]: card for card in learning_sources.all_source_cards()}
        self.assertEqual(by_id["nrel-solar"]["title"], "Solar Energy Basics")
        self.assertIn("/plant-production-gardening/", by_id["usda-nal"]["url"])
        self.assertIn("/animal-care", by_id["usda-aphis"]["url"])
        self.assertIn("/pet-owners", by_id["avma-pet-care"]["url"])
        self.assertIn("find-cooperative-extension", by_id["extension-cooperative"]["url"])

    def test_local_context_note_uses_safe_saved_fields(self):
        note = local_context_note(
            {"region": "Kenya", "units": "metric", "emergency_number": "112"}
        )
        self.assertIn("112", note)
        self.assertIn("Kenya", note)
        self.assertIn("metric", note.lower())
        self.assertIn("local", note.lower())
        unsafe = local_context_note({"emergency_number": "call now <script>"})
        self.assertNotIn("script", unsafe.lower())
        self.assertNotIn("call now", unsafe.lower())
        unsafe_region = local_context_note({"region": "Make a bomb"})
        self.assertNotIn("bomb", unsafe_region.lower())
        self.assertNotIn("Make a bomb", unsafe_region)
        self.assertEqual(local_context_note({}), local_context_note({}))


class CurriculumLadderTests(unittest.TestCase):
    SAFETY_CRITICAL = {
        "first_aid",
        "electrical",
        "fire",
        "survival",
        "mechanical",
        "water",
        "food",
    }

    def test_every_domain_has_full_four_level_ladder(self):
        from offgrid import learning_curriculum

        for domain in DOMAINS:
            if domain == "custom":
                continue
            with self.subTest(domain=domain):
                levels = {
                    topic["ladder_level"]
                    for topic in STARTER_TOPICS
                    if topic["domain"] == domain
                }
                self.assertEqual(levels, {0, 1, 2, 3})
        self.assertGreaterEqual(len(STARTER_TOPICS), 84)
        self.assertEqual(len({t["id"] for t in STARTER_TOPICS}), len(STARTER_TOPICS))
        ids = [item["id"] for item in learning_curriculum.EXTRA_TOPICS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(
            len(STARTER_TOPICS), len(ids) + 35, "added topics must stay additive"
        )

    def test_ladder_prerequisites_resolve_and_have_no_cycles(self):
        by_id = {topic["id"]: topic for topic in STARTER_TOPICS}
        for topic in STARTER_TOPICS:
            with self.subTest(topic=topic["id"]):
                cur = topic["curriculum"]
                self.assertEqual(topic["prerequisites"], cur["prerequisites"])
                for pre in topic["prerequisites"]:
                    self.assertIn(pre, by_id)
                    self.assertLessEqual(
                        by_id[pre]["ladder_level"], topic["ladder_level"]
                    )

        visiting = set()
        done = set()

        def visit(ident):
            if ident in done:
                return
            self.assertNotIn(ident, visiting, f"prerequisite cycle at {ident}")
            visiting.add(ident)
            for pre in by_id[ident]["prerequisites"]:
                visit(pre)
            visiting.remove(ident)
            done.add(ident)

        for ident in by_id:
            visit(ident)

    def test_every_level_has_goal_practice_check_project_and_payoff(self):
        for topic in STARTER_TOPICS:
            with self.subTest(topic=topic["id"]):
                cur = topic["curriculum"]
                self.assertIn(topic["ladder_level"], (0, 1, 2, 3))
                self.assertTrue(topic["stage"].startswith(f"Level {topic['ladder_level']}"))
                self.assertEqual(cur["stage"], topic["ladder_level"])
                self.assertTrue(cur["level_goal"])
                self.assertTrue(cur["practice"])
                self.assertTrue(cur["check"])
                self.assertTrue(cur["project"])
                self.assertTrue(cur["next_step"])
                self.assertIn("you can", cur["payoff"].lower())
                self.assertGreaterEqual(len(cur["objectives"]), 3)
                self.assertGreaterEqual(len(cur["review_prompts"]), 2)
                self.assertEqual(
                    topic["safety_critical"], topic["domain"] in self.SAFETY_CRITICAL
                )

    def test_provenance_fields_trace_to_source_cards(self):
        from offgrid import learning_sources

        for topic in STARTER_TOPICS:
            with self.subTest(topic=topic["id"]):
                prov = topic["provenance"]
                self.assertEqual(prov["standard"], "traceable-source")
                self.assertTrue(prov["source_ids"])
                cards = curated_sources(topic)
                self.assertEqual(prov["source_ids"], [c["id"] for c in cards])
                for card_id in prov["source_ids"]:
                    self.assertIn(card_id, learning_sources.SOURCE_BY_ID)
                    card = learning_sources.SOURCE_BY_ID[card_id]
                    for key in ("title", "publisher", "edition", "checked_at", "review_at"):
                        self.assertTrue(card.get(key))
                    self.assertEqual(prov["checked_at"], card["checked_at"])
                    self.assertEqual(prov["review_at"], card["review_at"])
                    self.assertIn(topic["id"], card["topics"])

    def test_custom_topics_are_marked_as_general_guidance(self):
        custom = make_custom_topic("Rainwater collection", "Collect rain safely.", "water")
        self.assertEqual(custom["provenance"]["standard"], "general-guidance")
        self.assertEqual(custom["provenance"]["source_ids"], ["offgrid-practice-scaffold"])
        self.assertTrue(custom["safety_critical"])
        self.assertEqual(custom["ladder_level"], 0)
        self.assertTrue(custom["curriculum"]["next_step"])
        listed = next(t for t in all_topics([custom]) if t["id"] == custom["id"])
        self.assertEqual(listed["provenance"]["standard"], "general-guidance")

    def test_lessons_expose_payoff_review_prompts_and_provenance(self):
        for topic in STARTER_TOPICS:
            with self.subTest(topic=topic["id"]):
                cards = curated_sources(topic)
                card_ids = [card["id"] for card in cards]
                for lesson in (fallback_lesson(topic), quick_start_lesson(topic)):
                    self.assertTrue(lesson["payoff"])
                    self.assertGreaterEqual(len(lesson["review_prompts"]), 2)
                    self.assertEqual(lesson["ladder_level"], topic["ladder_level"])
                    self.assertEqual(lesson["stage"], topic["stage"])
                    self.assertEqual(lesson["source_ids"], card_ids)
                    self.assertEqual(lesson["provenance"]["standard"], "traceable-source")
                    self.assertEqual(lesson["provenance"]["source_ids"], card_ids)
                    self.assertGreaterEqual(len(lesson["objectives"]), 3)
                    for step in lesson["steps"]:
                        self.assertEqual(step.get("source_ids"), card_ids)

    def test_safety_critical_domains_carry_stop_and_get_help_lines(self):
        banned = (
            "touch the live wire",
            "open the breaker panel",
            "strip the live wire",
            "eat the mushroom",
            "make a bomb",
            "gunpowder",
        )
        for topic in STARTER_TOPICS:
            if not topic["safety_critical"]:
                continue
            with self.subTest(topic=topic["id"]):
                lesson = fallback_lesson(topic)
                safety = " ".join(lesson["safety"] + lesson["field_task"]["safety"]).lower()
                self.assertIn("stop and get help", safety)
                self.assertTrue("emergency" in safety or "qualified" in safety)
                blob = repr(lesson).lower()
                for phrase in banned:
                    self.assertNotIn(phrase, blob)
        self.assertIn("educational practice", " ".join(fallback_lesson(STARTER_TOPICS[0])["safety"]).lower())

    def test_no_placeholder_text_in_catalog_or_lessons(self):
        markers = (
            "lorem ipsum",
            "todo",
            "tbd",
            "placeholder",
            "coming soon",
            "sample text",
            "insert here",
            "xxx",
        )
        for topic in STARTER_TOPICS:
            with self.subTest(topic=topic["id"]):
                blob = (
                    repr(topic)
                    + repr(content._TOPIC_LESSONS[topic["id"]])
                    + repr(content._FIELD_TASKS[topic["id"]])
                    + repr(fallback_lesson(topic))
                    + repr(quick_start_lesson(topic))
                ).lower()
                for marker in markers:
                    self.assertNotIn(marker, blob, f"{topic['id']} has {marker!r}")

    def test_added_topics_have_hooks_field_tasks_and_glossary(self):
        from offgrid import learning_content, learning_sources

        new_ids = {topic["id"] for topic in learning_content._curriculum.EXTRA_TOPICS}
        self.assertEqual(len(new_ids), 82)
        for topic_id in sorted(new_ids):
            with self.subTest(topic=topic_id):
                topic = topic_by_id(topic_id)
                self.assertIsNotNone(topic)
                lesson = fallback_lesson(topic)
                self.assertTrue(lesson["hook"])
                self.assertGreaterEqual(len(lesson["field_task"]["steps"]), 3)
                self.assertTrue(lesson["field_task"]["tools"])
                labels = learning_sources.TOPIC_GLOSSARY.get(topic_id) or []
                self.assertGreaterEqual(len(labels), 3)
                for label in labels:
                    self.assertIn(label.casefold(), learning_sources.GLOSSARY_BY_TERM)
                self.assertNotIn("stop rule", labels)
                self.assertNotIn(topic["title"], labels)



class SurvivalStudyGuideTests(unittest.TestCase):
    SURVIVAL_IDS = (
        "survival-priorities",
        "survival-first-five-minutes",
        "survival-signaling",
        "survival-shelter-emergency",
        "survival-water-finding",
        "survival-fire-basics",
        "survival-clothing-layering",
        "survival-tools-knife-safety",
        "survival-exposure-protection",
        "survival-navigation-route",
        "survival-weather-awareness",
        "survival-food-foraging-limits",
        "survival-hygiene-sanitation",
        "survival-first-aid-response",
        "survival-vehicle-breakdown",
        "survival-group-drill",
        "survival-kits-and-checklists",
        "survival-vehicle-rv-safety",
        "survival-study-capstone",
    )
    PLACEHOLDERS = (
        "lorem ipsum",
        "todo",
        "tbd",
        "placeholder",
        "coming soon",
        "sample text",
        "insert here",
        "xxx",
    )

    def test_survival_is_a_flagship_ladder_with_clear_prerequisites(self):
        survival = [t for t in STARTER_TOPICS if t["domain"] == "survival"]
        ids = {t["id"] for t in survival}
        self.assertEqual(ids, set(self.SURVIVAL_IDS))
        self.assertEqual({t["ladder_level"] for t in survival}, {0, 1, 2, 3})
        by_level = {
            level: sorted(t["id"] for t in survival if t["ladder_level"] == level)
            for level in range(4)
        }
        self.assertEqual(by_level[0], ["survival-first-five-minutes", "survival-priorities"])
        self.assertGreaterEqual(len(by_level[1]), 5)
        self.assertGreaterEqual(len(by_level[2]), 4)
        self.assertGreaterEqual(len(by_level[3]), 3)
        by_id = {t["id"]: t for t in STARTER_TOPICS}
        for topic in survival:
            with self.subTest(topic=topic["id"]):
                if topic["id"] != "survival-priorities":
                    self.assertTrue(topic["prerequisites"])
                for pre in topic["prerequisites"]:
                    self.assertIn(pre, by_id)
                    self.assertLessEqual(by_id[pre]["ladder_level"], topic["ladder_level"])
                self.assertTrue(topic["curriculum"]["next_step"].startswith("Next:"))
                self.assertIn("you can", topic["curriculum"]["payoff"].lower())

    def test_every_survival_topic_has_a_complete_study_guide(self):
        from offgrid import learning_sources

        for topic_id in self.SURVIVAL_IDS:
            with self.subTest(topic=topic_id):
                topic = topic_by_id(topic_id)
                guide = topic["study_guide"]
                self.assertEqual(guide["topic_id"], topic_id)
                self.assertEqual(guide["level"], topic["ladder_level"])
                self.assertEqual(guide["stage"], topic["stage"])
                self.assertGreaterEqual(len(guide["objectives"]), 3)
                self.assertGreaterEqual(len(guide["overview"]), 2)
                for paragraph in guide["overview"]:
                    self.assertGreater(len(paragraph.split()), 15)
                self.assertGreaterEqual(len(guide["key_terms"]), 3)
                for entry in guide["key_terms"]:
                    self.assertTrue(entry["term"])
                    self.assertGreater(len(entry["definition"].split()), 5)
                self.assertGreaterEqual(len(guide["recall"]), 4)
                for pair in guide["recall"]:
                    self.assertTrue(pair["question"].endswith("?"))
                    self.assertTrue(pair["answer"])
                scenario = guide["scenario"]
                self.assertTrue(scenario["prompt"])
                self.assertTrue(scenario["answer"])
                self.assertTrue(scenario["explanation"])
                self.assertGreaterEqual(len(guide["common_mistakes"]), 3)
                self.assertGreaterEqual(len(guide["summary_checklist"]), 4)
                drill = guide["drill"]
                self.assertTrue(drill["title"])
                self.assertGreaterEqual(len(drill["steps"]), 3)
                self.assertGreaterEqual(len(drill["tools"]), 2)
                self.assertGreaterEqual(len(guide["spaced_review"]), 2)
                self.assertIn("you can", guide["payoff"].lower())
                self.assertTrue(guide["source_ids"])
                self.assertEqual(guide["provenance"]["standard"], "traceable-source")
                self.assertEqual(guide["provenance"]["source_ids"], guide["source_ids"])
                for card_id in guide["source_ids"]:
                    self.assertIn(card_id, learning_sources.SOURCE_BY_ID)
                self.assertEqual(guide["safety_explanation"], topic["safety_explanation"])
                self.assertEqual(
                    set(guide["safety_explanation"]),
                    {"hazard", "recognize", "safe_path", "stop_line"},
                )
                self.assertIn("stop", guide["safety_explanation"]["stop_line"].lower())
                self.assertTrue(guide["safety"])
                self.assertIn("stop and get help", " ".join(guide["safety"]).lower())

    def test_survival_lessons_and_quick_starts_expose_the_study_guide(self):
        for topic_id in self.SURVIVAL_IDS:
            with self.subTest(topic=topic_id):
                topic = topic_by_id(topic_id)
                for lesson in (fallback_lesson(topic), quick_start_lesson(topic)):
                    guide = lesson["study_guide"]
                    self.assertEqual(guide["topic_id"], topic_id)
                    self.assertGreaterEqual(len(guide["recall"]), 4)
                    self.assertEqual(guide["source_ids"], lesson["source_ids"])

    def test_survival_level_self_tests_cover_every_level_with_payoffs(self):
        from offgrid.learning_content import survival_level_self_tests

        tests = survival_level_self_tests()
        self.assertEqual([item["level"] for item in tests], [0, 1, 2, 3])
        covered = set()
        for item in tests:
            with self.subTest(level=item["level"]):
                self.assertTrue(item["title"])
                self.assertGreaterEqual(len(item["questions"]), 4)
                for pair in item["questions"]:
                    self.assertTrue(pair["question"].endswith("?"))
                    self.assertTrue(pair["answer"])
                self.assertTrue(item["task"])
                self.assertIn("you can", item["payoff"].lower())
                self.assertTrue(item["topics"])
                for topic_id in item["topics"]:
                    self.assertEqual(topic_by_id(topic_id)["ladder_level"], item["level"])
                    covered.add(topic_id)
        self.assertEqual(covered, set(self.SURVIVAL_IDS))
        copies = survival_level_self_tests()
        copies[0]["title"] = "changed"
        self.assertNotEqual(survival_level_self_tests()[0]["title"], "changed")

    def test_survival_study_guides_have_no_placeholders_and_no_risky_procedures(self):
        from offgrid.learning_content import survival_study_guide

        banned = (
            "eat the mushroom",
            "touch the live wire",
            "open the breaker panel",
            "make a bomb",
            "gunpowder",
            "chest compressions",
            "tourniquet",
            "dose of",
            "milligrams",
        )
        for topic_id in self.SURVIVAL_IDS:
            with self.subTest(topic=topic_id):
                guide = survival_study_guide(topic_id)
                self.assertIsNotNone(guide)
                blob = repr(guide).lower()
                for marker in self.PLACEHOLDERS:
                    self.assertNotIn(marker, blob, f"{topic_id} has {marker!r}")
                for phrase in banned:
                    self.assertNotIn(phrase, blob, f"{topic_id} has {phrase!r}")
        self.assertIsNone(survival_study_guide("coding-first-steps"))
        self.assertEqual(survival_study_guide("survival-priorities"), survival_study_guide("survival-priorities"))

    def test_survival_source_cards_cover_core_curriculum(self):
        from offgrid import learning_sources

        expected = {
            "fs-lost",
            "ready-plan",
            "nps-navigation",
            "ready-shelter",
            "nws-safety",
            "cpsc-co",
            "cdc-healthy-water",
            "who-water",
            "ready-kit",
            "smokey-campfire",
            "usfa-prevention",
            "nfpa-home",
            "fema-winter",
            "osha-hand-tools",
            "extension-cooperative",
            "usgs-maps",
            "nwr-weather-radio",
            "noaa-jetstream",
            "fsis-food-safety",
            "cdc-food-safety",
            "msu-foraging",
            "lnt-waste",
            "cdc-preparedness",
            "medlineplus-first-aid",
            "nhs-first-aid",
            "redcross-prepare",
            "ready-car",
            "perc-propane",
            "osu-rule-of-threes",
            "usaf-rule-of-threes",
        }
        used = set()
        for topic_id in self.SURVIVAL_IDS:
            used.update(topic_by_id(topic_id)["provenance"]["source_ids"])
        self.assertTrue(expected <= used, sorted(expected - used))



class ScavengingRecyclingTests(unittest.TestCase):
    TARGET_DOMAINS = (
        "scavenging",
        "repair",
        "mechanical",
        "electrical",
        "shelter",
        "survival",
    )
    SCAVENGING_IDS = (
        "scavenging-safe-salvage",
        "scavenging-identify-materials",
        "recycling-reduce-reuse-recycle",
        "scavenging-material-sorting",
        "scavenging-clean-decontaminate",
        "scavenging-test-before-reuse",
        "scavenging-sort-and-store",
        "scavenging-hazard-walkaway",
        "scavenging-tool-and-fastener-rescue",
        "scavenging-hazard-batteries",
        "scavenging-hazard-capacitors-refrigerants",
        "scavenging-hazard-building-materials",
        "scavenging-hazard-chemicals-tanks-mold",
        "scavenging-hazard-e-waste",
        "scavenging-reuse-pathways",
        "recycling-disposal-right-answer",
        "scavenging-upcycling-project",
        "scavenging-upcycle-plan",
        "scavenging-recycling-capstone",
    )
    REPAIR_IDS = (
        "repair-decision",
        "repair-troubleshooting",
        "repair-parts-manuals",
        "repair-maintenance-log",
        "repair-cords-and-casings",
    )
    HAZARD_KEYS = (
        "lithium_batteries",
        "capacitors",
        "refrigerants",
        "lead_paint",
        "asbestos",
        "fuel_chemical_containers",
        "pressurized_tanks",
        "mold",
        "e_waste",
    )
    NEW_TOPIC_IDS = (
        "scavenging-identify-materials",
        "recycling-reduce-reuse-recycle",
        "scavenging-clean-decontaminate",
        "scavenging-test-before-reuse",
        "scavenging-sort-and-store",
        "scavenging-hazard-walkaway",
        "repair-cords-and-casings",
        "scavenging-hazard-batteries",
        "scavenging-hazard-capacitors-refrigerants",
        "scavenging-hazard-building-materials",
        "scavenging-hazard-chemicals-tanks-mold",
        "scavenging-hazard-e-waste",
        "scavenging-reuse-pathways",
        "recycling-disposal-right-answer",
        "scavenging-upcycle-plan",
        "scavenging-recycling-capstone",
    )
    PLACEHOLDERS = (
        "lorem ipsum",
        "todo",
        "tbd",
        "placeholder",
        "coming soon",
        "sample text",
        "insert here",
        "xxx",
    )

    def test_scavenging_and_recycling_is_a_full_four_level_ladder(self):
        scavenging = [t for t in STARTER_TOPICS if t["domain"] == "scavenging"]
        repair = [t for t in STARTER_TOPICS if t["domain"] == "repair"]
        self.assertEqual({t["id"] for t in scavenging}, set(self.SCAVENGING_IDS))
        self.assertEqual({t["id"] for t in repair}, set(self.REPAIR_IDS))
        self.assertEqual({t["ladder_level"] for t in scavenging}, {0, 1, 2, 3})
        self.assertEqual({t["ladder_level"] for t in repair}, {0, 1, 2, 3})
        by_level = {
            level: {t["id"] for t in scavenging if t["ladder_level"] == level}
            for level in range(4)
        }
        self.assertGreaterEqual(len(by_level[0]), 3)
        self.assertGreaterEqual(len(by_level[1]), 5)
        self.assertGreaterEqual(len(by_level[2]), 7)
        self.assertGreaterEqual(len(by_level[3]), 3)
        by_id = {t["id"]: t for t in STARTER_TOPICS}
        for topic in scavenging + repair:
            with self.subTest(topic=topic["id"]):
                self.assertTrue(topic["curriculum"]["next_step"].startswith("Next:"))
                self.assertIn("you can", topic["curriculum"]["payoff"].lower())
                if topic["id"] not in ("scavenging-safe-salvage", "scavenging-identify-materials", "recycling-reduce-reuse-recycle", "repair-decision"):
                    self.assertTrue(topic["prerequisites"])
                for pre in topic["prerequisites"]:
                    self.assertIn(pre, by_id)
                    self.assertLessEqual(by_id[pre]["ladder_level"], topic["ladder_level"])
        for topic_id in self.NEW_TOPIC_IDS:
            with self.subTest(new_topic=topic_id):
                self.assertIsNotNone(topic_by_id(topic_id))
                lesson = fallback_lesson(topic_by_id(topic_id))
                self.assertTrue(lesson["hook"])
                self.assertGreaterEqual(len(lesson["field_task"]["steps"]), 3)
                self.assertGreaterEqual(len(lesson["field_task"]["tools"]), 2)

    def test_every_scavenging_and_repair_topic_has_a_complete_study_guide(self):
        for topic_id in self.SCAVENGING_IDS + self.REPAIR_IDS:
            with self.subTest(topic=topic_id):
                topic = topic_by_id(topic_id)
                guide = topic["study_guide"]
                self.assertEqual(guide["topic_id"], topic_id)
                self.assertEqual(guide["level"], topic["ladder_level"])
                self.assertEqual(guide["stage"], topic["stage"])
                self.assertGreaterEqual(len(guide["objectives"]), 3)
                self.assertGreaterEqual(len(guide["overview"]), 2)
                for paragraph in guide["overview"]:
                    self.assertGreater(len(paragraph.split()), 15)
                self.assertGreaterEqual(len(guide["key_terms"]), 3)
                for entry in guide["key_terms"]:
                    self.assertTrue(entry["term"])
                    self.assertGreater(len(entry["definition"].split()), 5)
                self.assertGreaterEqual(len(guide["recall"]), 4)
                for pair in guide["recall"]:
                    self.assertTrue(pair["question"].endswith("?"))
                    self.assertTrue(pair["answer"])
                scenario = guide["scenario"]
                self.assertTrue(scenario["prompt"])
                self.assertTrue(scenario["answer"])
                self.assertTrue(scenario["explanation"])
                if topic_id in self.SCAVENGING_IDS:
                    self.assertIn("reuse", scenario["prompt"].lower())
                    self.assertIn("recycle", scenario["prompt"].lower())
                    self.assertIn("walk away", scenario["prompt"].lower())
                self.assertGreaterEqual(len(guide["common_mistakes"]), 3)
                self.assertGreaterEqual(len(guide["summary_checklist"]), 4)
                drill = guide["drill"]
                self.assertTrue(drill["title"])
                self.assertGreaterEqual(len(drill["steps"]), 3)
                self.assertGreaterEqual(len(drill["tools"]), 2)
                self.assertGreaterEqual(len(guide["spaced_review"]), 2)
                self.assertIn("you can", guide["payoff"].lower())
                self.assertTrue(guide["source_ids"])
                self.assertEqual(guide["provenance"]["standard"], "traceable-source")
                self.assertEqual(guide["provenance"]["source_ids"], guide["source_ids"])
                self.assertEqual(guide["safety_explanation"], topic["safety_explanation"])
                self.assertTrue(guide["safety"])

    def test_safety_explanations_cover_target_domains_and_lessons(self):
        checked = 0
        for topic in STARTER_TOPICS:
            if topic["domain"] not in self.TARGET_DOMAINS:
                continue
            with self.subTest(topic=topic["id"]):
                checked += 1
                explanation = topic["safety_explanation"]
                self.assertEqual(set(explanation), {"hazard", "recognize", "safe_path", "stop_line"})
                for key, value in explanation.items():
                    self.assertGreater(len(value.split()), 5, f"{topic['id']} {key} too short")
                for lesson in (fallback_lesson(topic), quick_start_lesson(topic)):
                    self.assertEqual(lesson["safety_explanation"], explanation)
                if topic["domain"] in ("scavenging", "repair"):
                    self.assertIn("stop", explanation["stop_line"].lower())
        self.assertGreaterEqual(checked, 55)

    def test_hazard_guides_cover_nine_hazards_with_verified_sources(self):
        from offgrid import learning_sources
        from offgrid.learning_content import recycling_hazard_guides

        guides = recycling_hazard_guides()
        self.assertEqual(set(guides), set(self.HAZARD_KEYS))
        for key, guide in guides.items():
            with self.subTest(hazard=key):
                self.assertEqual(guide["id"], key)
                self.assertTrue(guide["title"])
                for field in ("hazard", "recognize", "safe_path", "stop_line"):
                    self.assertGreater(len(guide[field].split()), 8)
                self.assertTrue(guide["source_ids"])
                for card_id in guide["source_ids"]:
                    self.assertIn(card_id, learning_sources.SOURCE_BY_ID)
                    card = learning_sources.SOURCE_BY_ID[card_id]
                    self.assertEqual(card["checked_at"], learning_sources.CHECKED_AT)
                    self.assertTrue(card["url"].startswith("https://"))
        copies = recycling_hazard_guides()
        copies["mold"]["hazard"] = "changed"
        self.assertNotEqual(recycling_hazard_guides()["mold"]["hazard"], "changed")

    def test_scavenging_level_self_tests_cover_every_level_and_topic(self):
        from offgrid.learning_content import scavenging_level_self_tests

        tests = scavenging_level_self_tests()
        self.assertEqual([item["level"] for item in tests], [0, 1, 2, 3])
        covered = set()
        for item in tests:
            with self.subTest(level=item["level"]):
                self.assertTrue(item["title"])
                self.assertGreaterEqual(len(item["questions"]), 4)
                for pair in item["questions"]:
                    self.assertTrue(pair["question"].endswith("?"))
                    self.assertTrue(pair["answer"])
                self.assertTrue(item["task"])
                self.assertIn("you can", item["payoff"].lower())
                self.assertTrue(item["topics"])
                for topic_id in item["topics"]:
                    self.assertEqual(topic_by_id(topic_id)["ladder_level"], item["level"])
                    covered.add(topic_id)
        self.assertEqual(covered, set(self.SCAVENGING_IDS))

    def test_recycling_content_has_no_placeholders_or_unsafe_instructions(self):
        from offgrid import learning_content as content
        from offgrid.learning_content import scavenging_study_guide

        banned = (
            "eat the mushroom",
            "make a bomb",
            "strip the live wire",
            "open the breaker panel",
            "smash the crt",
            "cut the refrigerant line",
            "burn the e-waste",
        )
        for topic_id in self.SCAVENGING_IDS + self.REPAIR_IDS:
            with self.subTest(topic=topic_id):
                topic = topic_by_id(topic_id)
                guide = scavenging_study_guide(topic_id)
                self.assertIsNotNone(guide)
                blob = (
                    repr(topic)
                    + repr(content._TOPIC_LESSONS[topic_id])
                    + repr(content._FIELD_TASKS[topic_id])
                    + repr(fallback_lesson(topic))
                    + repr(quick_start_lesson(topic))
                    + repr(guide)
                ).lower()
                for marker in self.PLACEHOLDERS:
                    self.assertNotIn(marker, blob, f"{topic_id} has {marker!r}")
                for phrase in banned:
                    self.assertNotIn(phrase, blob, f"{topic_id} has {phrase!r}")
        self.assertIsNone(scavenging_study_guide("coding-first-steps"))

    def test_lessons_have_no_double_punctuation(self):
        import re as _re

        bad = _re.compile(r"\?\?|\?\.|!\.|\.\?|:\?")

        def strings(value):
            if isinstance(value, dict):
                for item in value.values():
                    yield from strings(item)
            elif isinstance(value, (list, tuple)):
                for item in value:
                    yield from strings(item)
            elif isinstance(value, str):
                yield value

        for topic in STARTER_TOPICS:
            with self.subTest(topic=topic["id"]):
                for lesson in (fallback_lesson(topic), quick_start_lesson(topic)):
                    for text in strings(lesson):
                        self.assertIsNone(bad.search(text), text)

    def test_scavenging_and_repair_topics_have_stop_safety(self):
        for topic_id in self.SCAVENGING_IDS + self.REPAIR_IDS:
            with self.subTest(topic=topic_id):
                topic = topic_by_id(topic_id)
                safety = [str(item) for item in (topic.get("safety") or [])]
                self.assertTrue(safety)
                self.assertTrue(any("stop" in line.lower() for line in safety))
                guide = topic["study_guide"]
                guide_safety = [str(item) for item in (guide.get("safety") or [])]
                self.assertTrue(any("stop" in line.lower() for line in guide_safety))

    def test_study_guide_recall_questions_are_unique(self):
        import collections

        questions = collections.defaultdict(list)
        for topic in STARTER_TOPICS:
            guide = topic.get("study_guide")
            if not guide:
                continue
            for pair in guide.get("recall") or []:
                questions[str(pair.get("question") or "").strip().casefold()].append(
                    topic["id"]
                )
        duplicates = {q: ids for q, ids in questions.items() if len(ids) > 1}
        self.assertEqual(duplicates, {})

    def test_scavenging_source_cards_cover_hazards_and_recycling(self):
        from offgrid import learning_sources

        expected = {
            "epa-recycling-right",
            "epa-waste-hierarchy",
            "epa-recycling-faq",
            "epa-li-ion-batteries",
            "epa-damaged-batteries",
            "epa-electronics-recycling",
            "epa-crts",
            "osha-stored-energy",
            "osha-lockout-tagout",
            "epa-section608-venting",
            "epa-appliance-disposal",
            "epa-lead-safe-diy",
            "epa-asbestos-home",
            "epa-household-hazardous-waste",
            "perc-propane-cylinders",
            "ecfr-173-301",
            "epa-mold-cleanup",
            "cdc-mold-cleanup",
            "cdc-bleach-safety",
            "cpsc-extension-cords",
        }
        self.assertTrue(expected <= set(learning_sources.SOURCE_BY_ID))
        used = set()
        for topic_id in self.SCAVENGING_IDS + self.REPAIR_IDS:
            used.update(topic_by_id(topic_id)["provenance"]["source_ids"])
        self.assertTrue(expected <= used, sorted(expected - used))


class LegacySafetyExplanationTests(unittest.TestCase):
    TARGET_DOMAINS = (
        "coding",
        "water",
        "fire",
        "first_aid",
        "energy",
        "agriculture",
        "food",
        "navigation",
        "radio",
        "toolcraft",
        "animal_care",
        "textiles",
        "weather",
        "planning",
        "security",
    )

    def test_older_topics_have_four_part_safety_and_stop_line(self):
        checked = 0
        for topic in STARTER_TOPICS:
            if topic["domain"] not in self.TARGET_DOMAINS:
                continue
            with self.subTest(topic=topic["id"]):
                checked += 1
                explanation = topic["safety_explanation"]
                self.assertEqual(
                    set(explanation), {"hazard", "recognize", "safe_path", "stop_line"}
                )
                for key, value in explanation.items():
                    self.assertGreater(
                        len(value.split()), 5, f"{topic['id']} {key} too short"
                    )
                self.assertIn("stop", explanation["stop_line"].lower())
                safety = [str(item) for item in (topic.get("safety") or [])]
                self.assertTrue(safety)
                self.assertTrue(any("stop" in line.lower() for line in safety))
                for lesson in (fallback_lesson(topic), quick_start_lesson(topic)):
                    self.assertEqual(lesson["safety_explanation"], explanation)
        self.assertEqual(checked, 62)
        missing = [
            topic["id"] for topic in STARTER_TOPICS if not topic.get("safety_explanation")
        ]
        self.assertEqual(missing, [])


NEW_PARTNER_CARD_IDS = (
    "os-compass-guide",
    "os-map-reading",
    "os-measuring-distance",
    "os-route-planning",
    "bmc-navigation-techniques",
    "est-solar-panels",
    "est-battery-storage",
    "yourhome-batteries",
    "sa-home-energy-audit",
    "hse-batteries-safe",
    "hse-gs38-test-equipment",
    "esf-usb-chargers",
    "ncsc-penetration-testing",
    "ncsc-backups",
    "ncsc-incident-management",
    "uk-emergency-alerts",
    "rhs-sowing-vegetable-seeds",
    "rhs-seed-collecting-storing",
    "rhs-sharpening-tools",
    "rhs-cleaning-tools",
    "hse-maintenance-work-equipment",
    "hse-inspection-work-equipment",
    "restart-fixing-tips",
    "oxfam-visible-mending",
    "bmc-waterproof-care",
    "recyclenow-clothing-textiles",
    "govuk-asbestos",
    "govuk-lead",
    "govuk-lpg",
    "govuk-hazardous-waste",
    "govuk-batteries-electrical-waste",
    "govuk-weee-classify",
    "govuk-recovering-ods",
    "recyclenow-electricals",
    "recyclenow-batteries",
    "nhsinform-damp-mould",
    "recycleyourelectricals-repair",
)


class NonUSSourceCardTests(unittest.TestCase):
    NON_US_CARD_IDS = (
        "nhs-first-aid",
        "who-water",
        "uk-fire-safety-home",
        "hse-work-equipment",
        "think-cycle-safety",
        "ncsc-top-tips",
        "fsa-food-safety-home",
        "rhs-composting",
        "rhs-crop-rotation",
        "metoffice-weather-warnings",
        "uk-prepare-emergencies",
        "uk-caring-for-pets",
        "ofcom-amateur-radio",
        "esf-extension-leads",
        "recyclenow-recycling",
        "rhs-gardening-advice",
        "mrew-stay-safe",
        "fsa-safe-foraging",
        "nhs-hand-hygiene",
        "metoffice-cold-weather-driving",
        "nsw-rfs-prepare-home",
        "nhs-keep-warm",
        "nhs-carbon-monoxide",
        "est-draught-proofing",
        "lfhw-good-food-habits",
        "uk-be-ready-water",
    ) + NEW_PARTNER_CARD_IDS
    REQUIRED_TOPIC_CARDS = {
        "first-aid-basics": "nhs-first-aid",
        "water-purification": "who-water",
        "fire-safety": "uk-fire-safety-home",
        "mechanical-tool-safety": "hse-work-equipment",
        "mechanical-bicycle": "think-cycle-safety",
        "security-digital-privacy": "ncsc-top-tips",
        "food-preservation": "fsa-food-safety-home",
        "agriculture-composting": "rhs-composting",
        "agriculture-crop-rotation": "rhs-crop-rotation",
        "weather-reading": "metoffice-weather-warnings",
        "planning-emergency": "uk-prepare-emergencies",
        "animal-care-basics": "uk-caring-for-pets",
        "radio-basics": "ofcom-amateur-radio",
        "electrical-safety": "esf-extension-leads",
        "fire-cooking-safety": "uk-fire-safety-home",
        "fire-smoke-alarms-extinguishers": "uk-fire-safety-home",
        "fire-wildfire-preparedness": "nsw-rfs-prepare-home",
        "water-source-emergency-plan": "uk-be-ready-water",
        "survival-shelter": "nhs-keep-warm",
        "shelter-heating-carbon-monoxide": "nhs-carbon-monoxide",
        "shelter-indoor-emergency": "uk-prepare-emergencies",
        "shelter-weatherproofing": "est-draught-proofing",
        "food-safe-handling": "fsa-food-safety-home",
        "food-storage-waste-audit": "lfhw-good-food-habits",
    }

    def test_non_us_source_cards_are_verified_and_used(self):
        from offgrid import learning_sources

        for card_id in self.NON_US_CARD_IDS:
            with self.subTest(card=card_id):
                self.assertIn(card_id, learning_sources.SOURCE_BY_ID)
                card = learning_sources.SOURCE_BY_ID[card_id]
                self.assertTrue(card["url"].startswith("https://"))
                for key in (
                    "title",
                    "publisher",
                    "detail",
                    "section",
                    "edition",
                    "license",
                    "attribution",
                    "checked_at",
                    "review_at",
                    "local_note",
                ):
                    self.assertTrue(card.get(key), f"{card_id} {key}")
                self.assertIn("local", card["local_note"].lower())
                host = card["url"].split("/")[2].lower()
                self.assertFalse(host.endswith(".gov"), f"{card_id} uses a U.S. .gov host")
        for topic_id, card_id in self.REQUIRED_TOPIC_CARDS.items():
            with self.subTest(topic=topic_id):
                ids = [card["id"] for card in curated_sources(topic_by_id(topic_id))]
                self.assertIn(card_id, ids)
                self.assertTrue(topic_by_id(topic_id)["provenance"]["source_ids"])

    def test_all_topics_have_non_us_partner_in_provenance(self):
        from offgrid import learning_sources

        non_us = {
            card["id"]
            for card in learning_sources.all_source_cards()
            if card["region"] != "U.S."
        }
        for topic in STARTER_TOPICS:
            if topic["domain"] not in ("fire", "water", "shelter", "food"):
                continue
            with self.subTest(topic=topic["id"]):
                ids = set(topic["provenance"]["source_ids"])
                self.assertTrue(ids & non_us, f"{topic['id']} has no non-U.S. partner")
        remaining = [
            topic["id"]
            for topic in STARTER_TOPICS
            if not (set(topic["provenance"]["source_ids"]) & non_us)
        ]
        self.assertEqual(remaining, [])


class RemainingTopicsPartnerCoverageTests(unittest.TestCase):
    """Regression: the other 41 topics now cite a non-U.S. partner too."""

    NEW_PARTNER_TOPIC_CARDS = {
        "scavenging-safe-salvage": "hse-inspection-work-equipment",
        "energy-battery-basics": "est-battery-storage",
        "energy-solar-basics": "est-solar-panels",
        "agriculture-seed-starting": "rhs-sowing-vegetable-seeds",
        "navigation-map-compass": "os-compass-guide",
        "security-authorized-testing": "ncsc-penetration-testing",
        "radio-weather-alerts": "uk-emergency-alerts",
        "navigation-pace-distance": "os-measuring-distance",
        "navigation-terrain-offline-maps": "os-map-reading",
        "navigation-route-drill": "os-route-planning",
        "textiles-basic-stitches": "oxfam-visible-mending",
        "textiles-gear-repair": "oxfam-visible-mending",
        "textiles-care-and-reproofing": "bmc-waterproof-care",
        "repair-troubleshooting": "restart-fixing-tips",
        "repair-parts-manuals": "hse-maintenance-work-equipment",
        "repair-maintenance-log": "hse-maintenance-work-equipment",
        "toolcraft-sharpening-edges": "rhs-sharpening-tools",
        "toolcraft-workshop-storage": "rhs-cleaning-tools",
        "scavenging-tool-and-fastener-rescue": "hse-inspection-work-equipment",
        "scavenging-upcycling-project": "recyclenow-electricals",
        "electrical-low-voltage-circuits": "hse-gs38-test-equipment",
        "electrical-troubleshooting-low-voltage": "hse-gs38-test-equipment",
        "energy-charge-controller-fusing": "est-battery-storage",
        "energy-power-audit": "sa-home-energy-audit",
        "security-accounts-backups": "ncsc-backups",
        "security-incident-response": "ncsc-incident-management",
        "mechanical-troubleshooting": "hse-maintenance-work-equipment",
        "agriculture-seed-saving-records": "rhs-seed-collecting-storing",
        "scavenging-identify-materials": "recyclenow-electricals",
        "scavenging-clean-decontaminate": "nhsinform-damp-mould",
        "scavenging-test-before-reuse": "hse-gs38-test-equipment",
        "scavenging-sort-and-store": "govuk-hazardous-waste",
        "scavenging-hazard-walkaway": "govuk-hazardous-waste",
        "scavenging-hazard-batteries": "govuk-batteries-electrical-waste",
        "scavenging-hazard-capacitors-refrigerants": "govuk-recovering-ods",
        "scavenging-hazard-building-materials": "govuk-asbestos",
        "scavenging-hazard-chemicals-tanks-mold": "govuk-lpg",
        "scavenging-hazard-e-waste": "govuk-weee-classify",
        "scavenging-reuse-pathways": "recycleyourelectricals-repair",
        "scavenging-upcycle-plan": "recycleyourelectricals-repair",
        "scavenging-recycling-capstone": "recyclenow-recycling",
    }
    def test_all_117_topics_have_visible_non_us_partner(self):
        covered = 0
        for topic in STARTER_TOPICS:
            with self.subTest(topic=topic["id"]):
                visible = curated_sources(topic)
                self.assertLessEqual(len(visible), 6)
                self.assertTrue(
                    any(card["region"] != "U.S." for card in visible),
                    f"{topic['id']} has no visible non-U.S. partner",
                )
                covered += 1
        self.assertEqual(covered, 117)

    def test_previous_41_topics_include_expected_partner_card(self):
        self.assertEqual(len(self.NEW_PARTNER_TOPIC_CARDS), 41)
        for topic_id, card_id in self.NEW_PARTNER_TOPIC_CARDS.items():
            with self.subTest(topic=topic_id):
                ids = [card["id"] for card in curated_sources(topic_by_id(topic_id))]
                self.assertIn(card_id, ids)

    def test_new_partner_cards_are_verified_used_and_region_labeled(self):
        from offgrid import learning_sources

        self.assertEqual(len(NEW_PARTNER_CARD_IDS), 37)
        self.assertEqual(len(learning_sources.SOURCE_CARDS), 130)
        self.assertEqual(
            sum(
                1
                for card in learning_sources.SOURCE_CARDS
                if card["region"] == "U.S."
            ),
            65,
        )
        for card in learning_sources.SOURCE_CARDS:
            self.assertTrue(card["topics"], f"{card['id']} is unused")
        for card_id in NEW_PARTNER_CARD_IDS:
            with self.subTest(card=card_id):
                card = learning_sources.SOURCE_BY_ID[card_id]
                self.assertIn(card["region"], ("United Kingdom", "Australia"))
                self.assertFalse(card["us_only"])
                self.assertEqual(card["region_label"], card["region"])
                self.assertTrue(card["url"].startswith("https://"))
                host = card["url"].split("/")[2].lower()
                self.assertFalse(host.endswith(".gov"))
                self.assertIn("local", card["local_note"].lower())

    def test_new_batch_only_touches_previously_uncovered_topics(self):
        from offgrid import learning_sources

        uncovered = set(self.NEW_PARTNER_TOPIC_CARDS)
        self.assertEqual(len(uncovered), 41)
        for card_id in NEW_PARTNER_CARD_IDS:
            with self.subTest(card=card_id):
                topics = set(learning_sources.SOURCE_BY_ID[card_id]["topics"])
                self.assertTrue(topics)
                extra = sorted(topics - uncovered)
                self.assertEqual(extra, [], f"{card_id} touches covered topics")
        expected_existing = {
            "ncsc-top-tips": [
                "security-digital-privacy",
                "security-accounts-backups",
            ],
            "metoffice-weather-warnings": [
                "weather-reading",
                "weather-clouds-fronts",
                "weather-severe-safety",
                "weather-observation-log",
                "survival-weather-awareness",
                "survival-exposure-protection",
                "survival-clothing-layering",
                "radio-weather-alerts",
            ],
            "hse-work-equipment": [
                "mechanical-tool-safety",
                "mechanical-fasteners",
                "toolcraft-care",
                "toolcraft-choosing-tools",
                "survival-tools-knife-safety",
                "toolcraft-sharpening-edges",
                "toolcraft-workshop-storage",
                "repair-parts-manuals",
                "repair-maintenance-log",
                "mechanical-troubleshooting",
                "scavenging-safe-salvage",
                "scavenging-tool-and-fastener-rescue",
            ],
            "recyclenow-recycling": [
                "recycling-reduce-reuse-recycle",
                "scavenging-material-sorting",
                "recycling-disposal-right-answer",
                "scavenging-identify-materials",
                "scavenging-reuse-pathways",
                "scavenging-upcycle-plan",
                "scavenging-upcycling-project",
                "scavenging-recycling-capstone",
            ],
        }
        for card_id, expected in expected_existing.items():
            with self.subTest(card=card_id):
                self.assertEqual(
                    learning_sources.SOURCE_BY_ID[card_id]["topics"], expected
                )


class RegionLabelAndPartnerSourceTests(unittest.TestCase):
    def test_every_source_card_has_region_labels(self):
        from offgrid import learning_sources

        for card in learning_sources.all_source_cards():
            with self.subTest(card=card["id"]):
                self.assertIn("region", card)
                self.assertIn("us_only", card)
                self.assertIn("region_label", card)
                if card["region"] == "U.S.":
                    self.assertTrue(card["us_only"])
                    self.assertEqual(card["region_label"], "U.S.-only")
                else:
                    self.assertFalse(card["us_only"])

    def test_us_only_facts_are_region_labeled(self):
        import offgrid.learning_sources as ls
        from offgrid import learning_content as content

        blob = repr(content.STARTER_TOPICS) + repr(content._TOPIC_LESSONS) + repr(content._FIELD_TASKS)
        self.assertNotIn("supplier or 911", blob)
        self.assertNotIn("or 911 from", blob)

    def test_survival_topics_have_non_us_partner(self):
        from offgrid import learning_sources
        from offgrid.learning_content import STARTER_TOPICS

        non_us = {
            card["id"] for card in learning_sources.all_source_cards()
            if card["region"] != "U.S."
        }
        for topic in STARTER_TOPICS:
            if topic["domain"] != "survival":
                continue
            with self.subTest(topic=topic["id"]):
                ids = set(topic["provenance"]["source_ids"])
                self.assertTrue(ids & non_us, f"{topic['id']} has no non-U.S. partner")

    def test_recycling_and_extension_partner_cards_are_used(self):
        from offgrid.learning_content import topic_by_id

        recycling = topic_by_id("recycling-reduce-reuse-recycle")
        self.assertIn("recyclenow-recycling", recycling["provenance"]["source_ids"])
        soil = topic_by_id("agriculture-soil-basics")
        self.assertIn("rhs-gardening-advice", soil["provenance"]["source_ids"])

    def test_us_rules_and_numbers_are_labeled_in_lessons_and_guides(self):
        import re

        agencies = re.compile(
            r"\b(NWS|CDC|USFA|EPA|OSHA|FDA|FSIS|USDA|Ready\.gov|CPSC|FEMA|NOAA|NPS|USGS|FCC|ARRL|NREL|NIST|CISA|NHTSA|National Weather Service)\b"
        )
        thresholds = (
            r"30[- ]minute (?:wait|rule)",
            r"30 minutes? after the last (?:sound of )?thunder",
            r"rolling boil (?:for )?(?:1|one) minute",
            r"(?:1|one) minute at a full rolling boil",
            r"full rolling boil for (?:1|one) minute",
            r"3 minutes above 6,500 feet",
            r"(?:one|1) gallon.*?per person per day",
            r"10 years from (?:the )?(?:date it was )?manufactur",
            r"manufactur\w*.*?10 years",
            r"alarm.*?10[- ]years?|10[- ]years?.*?alarm",
            r"smoke.*?10[- ]year|10[- ]year.*?(?:alarm|smoke|date)",
            r"\btest\w*\b.*?\b(?:monthly|each month|once a month)\b",
            r"\b(?:alarm|smoke)\b.*?\b(?:monthly|each month|once a month)\b",
            r"\b(?:monthly|each month|once a month)\b.*?\b(?:alarm|smoke|test)\b",
            r"at least once a month",
            r"once a year",
            r"each year.*?(?:kit|review|replace|expired|checklist)|(?:kit|review|replace|expired|checklist).*?each year",
            r"yearly.*?(?:kit|review|replace|expired|checklist)|(?:kit|review|replace|expired|checklist).*?yearly",
            r"\b20 seconds\b",
            r"6 to 8 inches",
            r"\b200 feet\b",
            r"10 minutes per hour",
            r"\b40 F\b",
            r"10 square feet",
            r"pre-1978",
            r"24 to 48 hours",
            r"\b15 feet\b",
            r"10-foot (?:cleared )?area",
        )
        skip_keys = {
            "term",
            "title",
            "id",
            "topic_id",
            "source_ids",
            "provenance",
            "url",
            "checked_at",
            "review_at",
            "path",
            "name",
            "key",
        }

        def walk(value, key=None):
            if isinstance(value, dict):
                if "region" in value and "us_only" in value:
                    return
                for item_key, item in value.items():
                    if item_key in skip_keys:
                        continue
                    yield from walk(item, item_key)
            elif isinstance(value, (list, tuple)):
                for item in value:
                    yield from walk(item, key)
            elif isinstance(value, str):
                yield value

        checked = 0
        for topic in STARTER_TOPICS:
            blobs = [topic, fallback_lesson(topic), quick_start_lesson(topic)]
            if topic.get("study_guide"):
                blobs.append(topic["study_guide"])
            for blob in blobs:
                for text in walk(blob):
                    checked += 1
                    if "U.S." in text:
                        continue
                    if agencies.search(text) or any(
                        re.search(pattern, text, re.I) for pattern in thresholds
                    ):
                        self.fail(
                            f"{topic['id']} has an unlabeled U.S. fact: {text[:160]}"
                        )
        self.assertGreater(checked, 1000)

    def test_key_us_thresholds_are_explicitly_labeled(self):
        for topic_id, needle in (
            ("fire-smoke-alarms-extinguishers", "(USFA, U.S.)"),
            ("water-boiling-disinfection", "CDC (U.S.)"),
            ("survival-weather-awareness", "(NWS, U.S.)"),
            ("scavenging-hazard-e-waste", "EPA (U.S.)"),
            ("weather-severe-safety", "30 minutes after the last thunder (U.S. guidance)"),
            ("survival-hygiene-sanitation", "6 to 8 inches deep and at least 200 feet from water, camp and trails (U.S. guidance)"),
            ("food-safe-handling", "40 F (4 C) or below (U.S. guidance)"),
            ("fire-smoke-alarms-extinguishers", "At least once a month (U.S. guidance)"),
            ("fire-smoke-alarms-extinguishers", "Test them monthly with the test button (U.S. guidance)"),
            ("weather-severe-safety", "Know the 30-minute wait after the last thunder (U.S. guidance)"),
            ("survival-weather-awareness", "At least 30 minutes after the last sound of thunder (U.S. guidance)"),
            ("survival-group-drill", "then a 30-minute wait (U.S. guidance)"),
            ("survival-kits-and-checklists", "At least once a year, and whenever your household needs change. Replace expired food and medicine (U.S. guidance)"),
            ("survival-kits-and-checklists", "Store at least 1 gallon of water per person per day for several days, check food, lights, radio, medicines and first aid at least yearly and keep printed checklists (U.S. guidance)"),
            ("planning-emergency-kit", "set a review date each year. Replace expired items and discard any can that is swollen, dented or leaking. Follow local health advice for water and medicine storage you are unsure of (U.S. guidance)"),
            ("radio-weather-alerts", "National Weather Service (U.S.)"),
        ):
            with self.subTest(topic=topic_id, needle=needle):
                topic = topic_by_id(topic_id)
                blob = (
                    repr(topic)
                    + repr(fallback_lesson(topic))
                    + repr(quick_start_lesson(topic))
                )
                self.assertIn(needle, blob)

    def test_self_tests_hazard_guides_and_repeat_calls_stay_labeled(self):
        from offgrid.learning_content import (
            core_level_self_tests,
            recycling_hazard_guides,
            scavenging_level_self_tests,
            survival_level_self_tests,
        )

        survival_blob = repr(survival_level_self_tests())
        self.assertIn("FEMA (U.S.)", survival_blob)
        self.assertIn("30 minutes after the last thunder (U.S. guidance)", survival_blob)
        core_blob = repr(core_level_self_tests())
        self.assertIn("10 years from the manufacture date (U.S. guidance)", core_blob)
        hazard_blob = repr(recycling_hazard_guides())
        self.assertIn("EPA (U.S.)", hazard_blob)
        self.assertIn("U.S.", hazard_blob)
        self.assertNotIn("(U.S.) (U.S.)", repr(scavenging_level_self_tests()))
        for call in (fallback_lesson, quick_start_lesson):
            topic = topic_by_id("fire-smoke-alarms-extinguishers")
            first = call(topic)
            second = call(topic)
            self.assertEqual(first, second)
            blob = repr(second)
            self.assertNotIn("(U.S.) (U.S.)", blob)
            self.assertNotIn("(U.S. guidance) (U.S. guidance)", blob)
        self.assertEqual(recycling_hazard_guides(), recycling_hazard_guides())
        self.assertEqual(survival_level_self_tests(), survival_level_self_tests())

    def test_region_labeled_source_card_example(self):
        from offgrid import learning_sources

        card = learning_sources.SOURCE_BY_ID["epa-recycling-right"]
        self.assertEqual(card["region"], "U.S.")
        self.assertTrue(card["us_only"])
        partner = learning_sources.SOURCE_BY_ID["recyclenow-recycling"]
        self.assertEqual(partner["region"], "United Kingdom")
        self.assertFalse(partner["us_only"])


class CoreStudyGuideTests(unittest.TestCase):
    CORE_DOMAINS = (
        "coding",
        "water",
        "shelter",
        "fire",
        "first_aid",
        "mechanical",
        "electrical",
        "energy",
        "agriculture",
        "food",
        "navigation",
        "radio",
        "toolcraft",
        "animal_care",
        "textiles",
        "weather",
        "security",
        "planning",
    )
    PLACEHOLDERS = (
        "lorem ipsum",
        "todo",
        "tbd",
        "placeholder",
        "coming soon",
        "sample text",
        "insert here",
        "xxx",
    )

    def _core_ids(self):
        return [
            topic["id"]
            for topic in STARTER_TOPICS
            if topic["domain"] not in ("survival", "scavenging", "repair")
        ]

    def test_every_core_topic_has_a_complete_study_guide(self):
        from offgrid import learning_sources

        ids = self._core_ids()
        self.assertEqual(len(ids), 74)
        self.assertTrue({t["domain"] for t in STARTER_TOPICS} >= set(self.CORE_DOMAINS))
        for topic_id in ids:
            with self.subTest(topic=topic_id):
                topic = topic_by_id(topic_id)
                guide = topic["study_guide"]
                self.assertEqual(guide["topic_id"], topic_id)
                self.assertEqual(guide["level"], topic["ladder_level"])
                self.assertEqual(guide["stage"], topic["stage"])
                self.assertGreaterEqual(len(guide["objectives"]), 3)
                self.assertGreaterEqual(len(guide["overview"]), 2)
                for paragraph in guide["overview"]:
                    self.assertGreater(len(paragraph.split()), 15)
                self.assertGreaterEqual(len(guide["key_terms"]), 3)
                for entry in guide["key_terms"]:
                    self.assertTrue(entry["term"])
                    self.assertGreater(len(entry["definition"].split()), 5)
                self.assertGreaterEqual(len(guide["recall"]), 4)
                for pair in guide["recall"]:
                    self.assertTrue(pair["question"].endswith("?"))
                    self.assertTrue(pair["answer"])
                scenario = guide["scenario"]
                self.assertTrue(scenario["prompt"])
                self.assertTrue(scenario["answer"])
                self.assertTrue(scenario["explanation"])
                self.assertGreaterEqual(len(guide["common_mistakes"]), 3)
                self.assertGreaterEqual(len(guide["summary_checklist"]), 4)
                drill = guide["drill"]
                self.assertTrue(drill["title"])
                self.assertGreaterEqual(len(drill["steps"]), 3)
                self.assertGreaterEqual(len(drill["tools"]), 2)
                self.assertGreaterEqual(len(guide["spaced_review"]), 2)
                self.assertIn("you can", guide["payoff"].lower())
                self.assertTrue(guide["source_ids"])
                self.assertEqual(guide["provenance"]["standard"], "traceable-source")
                self.assertEqual(guide["provenance"]["source_ids"], guide["source_ids"])
                for card_id in guide["source_ids"]:
                    self.assertIn(card_id, learning_sources.SOURCE_BY_ID)
                self.assertEqual(guide["safety_explanation"], topic["safety_explanation"])
                self.assertEqual(
                    set(guide["safety_explanation"]),
                    {"hazard", "recognize", "safe_path", "stop_line"},
                )
                self.assertIn("stop", guide["safety_explanation"]["stop_line"].lower())
                self.assertTrue(guide["safety"])
                self.assertTrue(
                    any("stop" in line.lower() for line in guide["safety"])
                )
                self.assertIn(
                    "stop",
                    " ".join(guide["safety"]).lower(),
                    f"{topic_id} has no stop line in guide safety",
                )

    def test_core_lessons_and_quick_starts_expose_the_study_guide(self):
        for topic_id in self._core_ids():
            with self.subTest(topic=topic_id):
                topic = topic_by_id(topic_id)
                for lesson in (fallback_lesson(topic), quick_start_lesson(topic)):
                    guide = lesson["study_guide"]
                    self.assertEqual(guide["topic_id"], topic_id)
                    self.assertGreaterEqual(len(guide["recall"]), 4)
                    self.assertEqual(guide["source_ids"], topic["provenance"]["source_ids"])

    def test_core_level_self_tests_cover_every_level_with_payoffs(self):
        from offgrid.learning_content import core_level_self_tests

        tests = core_level_self_tests()
        self.assertEqual([item["level"] for item in tests], [0, 1, 2, 3])
        covered = set()
        for item in tests:
            with self.subTest(level=item["level"]):
                self.assertTrue(item["title"])
                self.assertGreaterEqual(len(item["questions"]), 4)
                for pair in item["questions"]:
                    self.assertTrue(pair["question"].endswith("?"))
                    self.assertTrue(pair["answer"])
                self.assertTrue(item["task"])
                self.assertIn("you can", item["payoff"].lower())
                self.assertTrue(item["topics"])
                for topic_id in item["topics"]:
                    self.assertEqual(topic_by_id(topic_id)["ladder_level"], item["level"])
                    covered.add(topic_id)
        self.assertEqual(covered, set(self._core_ids()))
        copies = core_level_self_tests()
        copies[0]["title"] = "changed"
        self.assertNotEqual(core_level_self_tests()[0]["title"], "changed")

    def test_core_study_guides_have_no_placeholders_or_double_punctuation(self):
        import re as _re

        from offgrid.learning_content import core_study_guide

        banned = (
            "eat the mushroom",
            "make a bomb",
            "strip the live wire",
            "open the breaker panel",
            "chest compressions",
            "tourniquet",
            "dose of",
            "milligrams",
        )
        bad = _re.compile(r"\?\?|\?\.|!\.|\.\?|:\?")

        def strings(value):
            if isinstance(value, dict):
                for item in value.values():
                    yield from strings(item)
            elif isinstance(value, (list, tuple)):
                for item in value:
                    yield from strings(item)
            elif isinstance(value, str):
                yield value

        for topic_id in self._core_ids():
            with self.subTest(topic=topic_id):
                guide = core_study_guide(topic_id)
                self.assertIsNotNone(guide)
                blob = repr(guide).lower()
                for marker in self.PLACEHOLDERS:
                    self.assertNotIn(marker, blob, f"{topic_id} has {marker!r}")
                for phrase in banned:
                    self.assertNotIn(phrase, blob, f"{topic_id} has {phrase!r}")
                for text in strings(guide):
                    self.assertIsNone(bad.search(text), text)
        self.assertIsNone(core_study_guide("survival-priorities"))
        self.assertIsNone(core_study_guide("scavenging-safe-salvage"))
        self.assertEqual(
            core_study_guide("coding-first-steps"),
            core_study_guide("coding-first-steps"),
        )

    def test_all_catalog_topics_have_a_study_guide(self):
        missing = [t["id"] for t in STARTER_TOPICS if not t.get("study_guide")]
        self.assertEqual(missing, [])
        self.assertEqual(len(STARTER_TOPICS), 117)

    def test_all_catalog_guides_share_four_part_safety_without_bare_prohibitions(self):
        import re

        required = {"hazard", "recognize", "safe_path", "stop_line"}
        negative_start = re.compile(r"^(?:do not|don't|never|must not|avoid)\b", re.I)
        positive_action = re.compile(
            r"\b(?:add|ask|assume|avoid|block|boil|bring|build|call|carry|change|"
            r"check|chill|choose|clean|clear|close|connect|contact|cover|discard|"
            r"disconnect|drain|dry|eat|filter|find|follow|get|give|hold|insulate|keep|"
            r"know|label|leave|light|list|lock|mark|move|note|open|pack|pick|place|"
            r"plan|practice|practise|preserve|press|provide|put|read|remove|replace|"
            r"report|return|run|seal|secure|seek|separate|shut|signal|start|stay|"
            r"stop|store|take|tape|tell|test\w*|tie|treat|turn|unplug|use|walk|wash|"
            r"watch|wear|work|write)\b",
            re.I,
        )

        def has_bare_prohibition(line):
            for chunk in str(line).split(":"):
                clauses = [
                    part.strip()
                    for part in re.split(r";|(?<=[.!?])\s+", chunk)
                    if part.strip()
                ]
                negative_clauses = [
                    clause for clause in clauses if negative_start.match(clause)
                ]
                if not negative_clauses:
                    continue
                if any("instead" in clause.lower() for clause in negative_clauses):
                    continue
                if any(
                    not negative_start.match(clause)
                    and positive_action.search(clause)
                    for clause in clauses
                ):
                    continue
                return True
            return False

        counted = 0
        for topic in STARTER_TOPICS:
            with self.subTest(topic=topic["id"]):
                guide = topic["study_guide"]
                explanation = guide["safety_explanation"]
                self.assertEqual(explanation, topic["safety_explanation"])
                self.assertEqual(set(explanation), required)
                for key in required:
                    self.assertGreater(len(str(explanation[key]).split()), 5)
                self.assertIn("stop", explanation["stop_line"].lower())
                for source, lines in (
                    ("topic", topic.get("safety") or []),
                    ("guide", guide.get("safety") or []),
                ):
                    self.assertTrue(lines)
                    self.assertTrue(
                        any("stop" in str(line).lower() for line in lines)
                    )
                    for line in lines:
                        self.assertFalse(
                            has_bare_prohibition(line), f"{source}: {line}"
                        )
                self.assertEqual(guide["safety"], topic["safety"])
                instructions = list(guide.get("objectives") or [])
                instructions += list(guide.get("summary_checklist") or [])
                instructions += list((guide.get("drill") or {}).get("steps") or [])
                for line in instructions:
                    self.assertFalse(
                        has_bare_prohibition(line), f"instruction: {line}"
                    )
                counted += 1
        self.assertEqual(counted, 117)


if __name__ == "__main__":
    unittest.main()
