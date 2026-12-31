"""Teach mode reads Learning Center content only and stores progress locally."""

import json
import tempfile
import unittest
from pathlib import Path

from offgrid import teach


class TopicsAndPlanTests(unittest.TestCase):
    def test_topics_are_read_from_learning_center(self):
        topics = teach.list_topics()
        self.assertGreaterEqual(len(topics), 10)
        ids = {item["id"] for item in topics}
        self.assertIn("survival-priorities", ids)
        survival = teach.list_topics(domain="survival")
        self.assertTrue(survival)
        self.assertTrue(all(item["domain"] == "survival" for item in survival))

    def test_plan_has_objectives_safety_and_time(self):
        plan = teach.build_lesson_plan(
            ["survival-priorities", "water-purification", "survival-priorities"],
            class_name="Sunday class",
        )
        self.assertEqual(len(plan["topics"]), 2)
        self.assertGreater(plan["total_minutes"], 0)
        self.assertEqual(plan["safety_stop_line"], teach.SAFETY_STOP_LINE)
        self.assertIn("STOP AND GET HELP", plan["safety_stop_line"])
        for item in plan["topics"]:
            self.assertTrue(item["objectives"])
            self.assertTrue(item["domain"])
        text = "\n".join(teach.format_lesson_plan(plan))
        self.assertIn("Sunday class", text)
        self.assertIn("STOP AND GET HELP", text)

    def test_unknown_or_missing_topics_are_rejected(self):
        with self.assertRaises(teach.TeachError):
            teach.build_lesson_plan([])
        with self.assertRaises(teach.TeachError):
            teach.build_lesson_plan(["not-a-topic"])


class HandoutTests(unittest.TestCase):
    def test_markdown_and_html_handouts_are_printable_and_attributed(self):
        handout = teach.build_handout("survival-priorities")
        markdown = handout["markdown"]
        html = handout["html"]
        self.assertIn("# " + handout["title"], markdown)
        self.assertIn("STOP AND GET HELP", markdown)
        self.assertIn("Sources", markdown)
        self.assertIn("Practice questions", markdown)
        self.assertIn("<!doctype html>", html)
        self.assertIn("<title>", html)
        self.assertIn(teach.SAFETY_STOP_LINE.split(":")[0], html)
        self.assertEqual(handout["source"], "OffGrid Learning Center (read-only)")


class ProgressTests(unittest.TestCase):
    def test_class_progress_is_local_and_persisted(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            created = teach.create_class(workspace, "Sunday class")
            self.assertEqual(created["class_name"], "Sunday class")
            path = workspace / ".offgrid" / "teach" / "classes" / "sunday-class.json"
            self.assertTrue(path.is_file())
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["students"], {})

            teach.record_progress(
                workspace, "Sunday class", "Alex", "survival-priorities", "practicing", note="did task"
            )
            teach.record_progress(
                workspace, "Sunday class", "Alex", "water-purification", "confident"
            )
            summary = teach.class_summary(workspace, "Sunday class")
            self.assertEqual(len(summary["students"]), 1)
            self.assertEqual(summary["status_counts"]["practicing"], 1)
            self.assertEqual(summary["status_counts"]["confident"], 1)
            self.assertEqual(summary["students"][0]["student"], "Alex")
            text = "\n".join(teach.format_class_summary(summary))
            self.assertIn("Alex", text)
            self.assertIn("Safe drinking water decisions", text)

    def test_bad_class_status_student_or_topic_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            with self.assertRaises(teach.TeachError):
                teach.create_class(workspace, "../escape")
            teach.create_class(workspace, "Class")
            with self.assertRaises(teach.TeachError):
                teach.create_class(workspace, "Class")
            with self.assertRaises(teach.TeachError):
                teach.record_progress(workspace, "Class", "Alex", "survival-priorities", "done")
            with self.assertRaises(teach.TeachError):
                teach.record_progress(workspace, "Class", "Alex", "no-such-topic", "confident")
            with self.assertRaises(teach.TeachError):
                teach.record_progress(workspace, "Missing", "Alex", "survival-priorities", "confident")


if __name__ == "__main__":
    unittest.main()
