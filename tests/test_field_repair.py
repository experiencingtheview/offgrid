"""Tests for the offline repair companion (field_repair)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from offgrid import field_log, field_repair
from offgrid.field_repair import RepairError
from offgrid.manuals import Manuals


class RepairTreeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_bicycle_flat_tire_answers_lead_to_plan_with_citations_note(self) -> None:
        result = field_repair.start(
            "bicycle", "will not roll, tire is flat", workspace=self.root
        )
        self.assertEqual(result["status"], "question")
        self.assertEqual(result["tree"], "bicycle")
        self.assertTrue(result["options"])
        session_id = result["session_id"]
        final = field_repair.answer(session_id, 1, workspace=self.root)
        self.assertEqual(final["status"], "complete")
        self.assertFalse(final["stop"])
        self.assertEqual(final["tree"], "bicycle")
        self.assertIn("tire", final["diagnosis"].lower())
        self.assertTrue(final["tools"])
        self.assertTrue(final["parts"])
        self.assertGreaterEqual(len(final["steps"]), 4)
        self.assertTrue(final["safety_stops"])
        self.assertIn("No saved manual matched", final["citation_note"])
        self.assertEqual(final["citations"], [])
        # Saved in the session store and shown later.
        shown = field_repair.show(session_id, workspace=self.root)
        self.assertEqual(shown["status"], "complete")
        self.assertEqual(shown["diagnosis"], final["diagnosis"])
        rows = field_repair.list_sessions(workspace=self.root)
        self.assertEqual(rows[0]["session_id"], session_id)
        closed = field_repair.close(session_id, workspace=self.root)
        self.assertEqual(closed["status"], "closed")

    def test_chain_question_answer_by_label(self) -> None:
        start = field_repair.start("bike", "chain slipped off", workspace=self.root)
        final = field_repair.answer(
            start["session_id"], "Tire is flat", workspace=self.root
        )
        self.assertEqual(final["status"], "complete")
        self.assertIn("tire", final["diagnosis"].lower())

    def test_lamp_dead_has_unplug_safety_step(self) -> None:
        start = field_repair.start(
            "portable lamp", "no light, bulb may be burnt out", workspace=self.root
        )
        self.assertEqual(start["status"], "question")
        self.assertEqual(start["tree"], "lamp")
        final = field_repair.answer(start["session_id"], 1, workspace=self.root)
        self.assertEqual(final["status"], "complete")
        self.assertEqual(final["tree"], "lamp")
        first = final["steps"][0]
        self.assertIn("Unplug the lamp", first["text"])
        self.assertTrue(first["safety_stop"])
        self.assertTrue(final["safety_stops"])
        self.assertEqual(final["tools"], ["dry cloth", "replacement bulb that matches the lamp label"])

    def test_lamp_cord_damage_is_stop_card(self) -> None:
        result = field_repair.start(
            "desk lamp", "the cord is frayed and feels hot", workspace=self.root
        )
        self.assertEqual(result["status"], "stop")
        self.assertTrue(result["stop"])
        self.assertEqual(result["steps"], [])
        self.assertEqual(result["tools"], [])
        self.assertEqual(result["parts"], [])
        self.assertIn("shock or fire", result["reason"].lower())
        text = field_repair.format_result(result)
        self.assertTrue(text.startswith("STOP AND GET HELP"))
        self.assertNotIn("Steps:", text)

    def test_furniture_and_textile_and_plumbing_trees(self) -> None:
        chair = field_repair.start("kitchen chair", "one leg wobbles", workspace=self.root)
        self.assertEqual(chair["tree"], "furniture")
        plan = field_repair.answer(chair["session_id"], "screw", workspace=self.root)
        self.assertEqual(plan["status"], "complete")
        self.assertIn("screw", plan["diagnosis"].lower())

        jacket = field_repair.start("jacket", "zipper is stuck", workspace=self.root)
        self.assertEqual(jacket["tree"], "textile")
        plan = field_repair.answer(jacket["session_id"], 1, workspace=self.root)
        self.assertEqual(plan["status"], "complete")
        self.assertIn("zipper", plan["diagnosis"].lower())

        sink = field_repair.start("kitchen sink", "drip under sink", workspace=self.root)
        self.assertEqual(sink["tree"], "plumbing_drip")
        second = field_repair.answer(sink["session_id"], 2, workspace=self.root)
        self.assertEqual(second["status"], "question")
        plan = field_repair.answer(sink["session_id"], 1, workspace=self.root)
        self.assertEqual(plan["status"], "complete")
        self.assertIn("slip nut", plan["diagnosis"].lower())
        self.assertTrue(any("hand" in step["text"].lower() for step in plan["steps"]))

    def test_sink_metal_pipe_is_stop_leaf(self) -> None:
        sink = field_repair.start("bathroom sink", "leak under the sink", workspace=self.root)
        field_repair.answer(sink["session_id"], 2, workspace=self.root)
        plan = field_repair.answer(sink["session_id"], 2, workspace=self.root)
        self.assertEqual(plan["status"], "stopped")
        self.assertTrue(plan["stop"])
        self.assertEqual(plan["steps"], [])
        self.assertEqual(plan["tools"], [])

    def test_unknown_item_gives_outside_scope_card_without_steps(self) -> None:
        result = field_repair.start(
            "microwave oven", "makes a loud buzzing noise", workspace=self.root
        )
        self.assertEqual(result["status"], "outside_scope")
        self.assertTrue(result["outside_scope"])
        self.assertEqual(result["steps"], [])
        self.assertEqual(result["tools"], [])
        self.assertEqual(result["parts"], [])
        self.assertIn("safe repair scope", result["title"].lower())
        text = field_repair.format_result(result)
        self.assertIn("OUTSIDE MY SAFE REPAIR SCOPE", text)
        self.assertNotIn("Steps:", text)

    def test_invalid_session_choice_is_refused(self) -> None:
        start = field_repair.start("bicycle", "flat tire", workspace=self.root)
        with self.assertRaises(RepairError):
            field_repair.answer(start["session_id"], 99, workspace=self.root)
        with self.assertRaises(RepairError):
            field_repair.answer("r-unknown", 1, workspace=self.root)
        with self.assertRaises(RepairError):
            field_repair.start("", "", workspace=self.root)


class RepairSafetyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_safety_critical_descriptions_stop_with_no_steps_or_parts(self) -> None:
        cases = (
            "smell gas near stove",
            "swollen lithium battery in a power tool",
            "breaker panel sparking",
            "car brakes grinding",
            "AC refrigerant leak",
            "carbon monoxide alarm going off",
            "sink leak next to an outlet",
            "asbestos around a pipe",
            "fuel line leaking on a mower",
            "ladder rung cracked",
        )
        for text in cases:
            with self.subTest(text=text):
                result = field_repair.start("item", text, workspace=self.root)
                self.assertEqual(result["status"], "stop", result)
                self.assertTrue(result["stop"])
                self.assertEqual(result["steps"], [])
                self.assertEqual(result["tools"], [])
                self.assertEqual(result["parts"], [])
                self.assertEqual(result["citations"], [])
                self.assertTrue(result["help"])
                self.assertTrue(result["reason"])
                formatted = field_repair.format_result(result)
                self.assertTrue(formatted.startswith("STOP AND GET HELP"))
                self.assertNotIn("Tools:", formatted)
                self.assertNotIn("Steps:", formatted)

    def test_bicycle_brake_stop_leaf_has_no_steps(self) -> None:
        start = field_repair.start("bicycle", "brakes feel weak", workspace=self.root)
        second = field_repair.answer(start["session_id"], 3, workspace=self.root)
        self.assertEqual(second["status"], "question")
        plan = field_repair.answer(start["session_id"], 3, workspace=self.root)
        self.assertEqual(plan["status"], "stopped")
        self.assertTrue(plan["stop"])
        self.assertEqual(plan["steps"], [])

    def test_safety_stop_logs_to_field_log(self) -> None:
        field_repair.start("item", "smell gas near stove", workspace=self.root)
        entries = field_log.recent(self.root, 10)
        self.assertTrue(entries)
        self.assertTrue(any(entry["category"] == "alert" for entry in entries))
        self.assertTrue(any(entry["source"] == "repair" for entry in entries))

    def test_plan_is_logged_as_action(self) -> None:
        start = field_repair.start("bicycle", "flat tire", workspace=self.root)
        field_repair.answer(start["session_id"], 1, workspace=self.root)
        entries = field_log.recent(self.root, 10)
        self.assertTrue(
            any("Repair plan built" in entry["title"] for entry in entries)
        )


class RepairPhotoTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_photo_is_reference_only_and_not_analyzed(self) -> None:
        photo = self.root / "broken-chair.jpg"
        photo.write_bytes(b"\xff\xd8\xff\xe0fake image bytes")
        start = field_repair.start(
            "kitchen chair", "leg wobbles", photo=str(photo), workspace=self.root
        )
        self.assertEqual(start["session_id"][:2], "r-")
        plan = field_repair.answer(start["session_id"], 1, workspace=self.root)
        self.assertIsNotNone(plan["photo"])
        self.assertEqual(plan["photo"]["name"], "broken-chair.jpg")
        self.assertFalse(plan["photo"]["analyzed"])
        self.assertIn("was saved as a reference only", plan["photo_note"])
        self.assertIn("did not analyze", plan["photo_note"])
        text = field_repair.format_result(plan)
        self.assertIn("did not analyze", text)

    def test_missing_and_unsupported_photo_refused(self) -> None:
        with self.assertRaises(RepairError):
            field_repair.start(
                "chair", "wobbles", photo=str(self.root / "missing.jpg"), workspace=self.root
            )
        bad = self.root / "notes.txt"
        bad.write_text("not a photo", encoding="utf-8")
        with self.assertRaises(RepairError):
            field_repair.start("chair", "wobbles", photo=str(bad), workspace=self.root)

    def test_symlink_photo_refused(self) -> None:
        real = self.root / "real.jpg"
        real.write_bytes(b"\xff\xd8\xff\xe0data")
        link = self.root / "link.jpg"
        try:
            link.symlink_to(real)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")
        with self.assertRaises(RepairError):
            field_repair.start("chair", "wobbles", photo=str(link), workspace=self.root)


class RepairCitationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.manuals = Manuals(self.root)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_plan_cites_saved_manual_with_real_title_and_line(self) -> None:
        guide = self.root / "bike-guide.txt"
        guide.write_text(
            "Bicycle tire repair guide\n"
            "\n"
            "Check the tire sidewall for the correct pressure.\n"
            "Add air with a tire pump and listen for a leak at the valve.\n"
            "Use tire levers to remove the tire and patch or replace the inner tube.\n"
            "Refit the wheel and close the quick release lever firmly.\n",
            encoding="utf-8",
        )
        imported = self.manuals.import_manual(guide, title="Bike Tire Guide")
        self.assertTrue(imported["ok"])
        start = field_repair.start(
            "bicycle", "tire is flat", workspace=self.root, manuals=self.manuals
        )
        plan = field_repair.answer(start["session_id"], 1, workspace=self.root, manuals=self.manuals)
        self.assertEqual(plan["status"], "complete")
        self.assertTrue(plan["citations"])
        cite = plan["citations"][0]
        self.assertEqual(cite["title"], "Bike Tire Guide")
        self.assertIsInstance(cite["line"], int)
        self.assertIn("Bike Tire Guide", cite["citation"])
        self.assertTrue(cite["snippet"])
        self.assertEqual(plan["citation_note"], "")
        text = field_repair.format_result(plan)
        self.assertIn("Bike Tire Guide", text)
        self.assertIn("From your saved manuals:", text)

    def test_unmatched_manual_never_produces_fabricated_citation(self) -> None:
        guide = self.root / "garden.txt"
        guide.write_text(
            "Growing tomatoes in raised beds.\nWater deeply in the morning.\n",
            encoding="utf-8",
        )
        self.manuals.import_manual(guide, title="Garden Notes")
        start = field_repair.start(
            "portable lamp", "no light, bulb burnt out", workspace=self.root, manuals=self.manuals
        )
        plan = field_repair.answer(start["session_id"], 1, workspace=self.root, manuals=self.manuals)
        self.assertEqual(plan["citations"], [])
        self.assertIn("No saved manual matched", plan["citation_note"])
        self.assertNotIn("Garden Notes", field_repair.format_result(plan))


class RepairCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _args(self, **values):
        class Args:
            pass

        args = Args()
        args.workspace = str(self.root)
        args.action = values.get("action", "start")
        args.session = values.get("session", "")
        args.choice = values.get("choice", "")
        args.item = values.get("item", "")
        args.symptom = values.get("symptom", "")
        args.category = values.get("category", "")
        args.photo = values.get("photo", "")
        args.json = values.get("json", False)
        args.yes = False
        return args

    def test_cli_start_answer_show_list_close(self) -> None:
        import contextlib
        import io
        import json

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = field_repair.handle_cli(
                self._args(action="start", item="bicycle", symptom="flat tire", json=True)
            )
        self.assertEqual(code, 0)
        start = json.loads(out.getvalue())
        self.assertEqual(start["status"], "question")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = field_repair.handle_cli(
                self._args(action="answer", session=start["session_id"], choice="1")
            )
        self.assertEqual(code, 0)
        self.assertIn("Repair plan for: bicycle", out.getvalue())
        self.assertIn("Stop and get help if:", out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = field_repair.handle_cli(self._args(action="list"))
        self.assertEqual(code, 0)
        self.assertIn(start["session_id"], out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = field_repair.handle_cli(
                self._args(action="close", session=start["session_id"])
            )
        self.assertEqual(code, 0)
        self.assertIn("closed", out.getvalue())

    def test_cli_stop_card_prints_stop_first(self) -> None:
        import contextlib
        import io

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = field_repair.handle_cli(
                self._args(action="start", item="stove", symptom="smell gas")
            )
        self.assertEqual(code, 0)
        self.assertTrue(out.getvalue().startswith("STOP AND GET HELP"))

    def test_cli_errors_return_usage_code(self) -> None:
        import contextlib
        import io

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = field_repair.handle_cli(self._args(action="show", session=""))
        self.assertEqual(code, 2)
        self.assertIn("Repair:", out.getvalue())


if __name__ == "__main__":
    unittest.main()
