"""The guided first-run tour is plain, local, reversible and never turns hardware on."""

from __future__ import annotations

import io
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from offgrid.config import Config
from offgrid.homestead import PROFILES, build_plan, load_plan, save_plan
from offgrid.keyrotation import SecurityGuard
from offgrid.welcome import STOP_LINE, run_welcome
from offgrid.workspace import Workspace


class ScriptedAsk:
    """Feed scripted answers and remember every prompt shown."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.prompts = []

    def __call__(self, prompt):
        self.prompts.append(prompt)
        if not self.answers:
            raise EOFError
        return self.answers.pop(0)


class WelcomeTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = Config(workspace=str(self.root), color=False, verbose=0)
        self.workspace = Workspace(self.root)
        self.plan_path = self.root / ".offgrid" / "home.json"

    def run_tour(self, answers, config=None):
        ask = ScriptedAsk(answers)
        output = io.StringIO()
        code = run_welcome(
            config or self.config,
            self.workspace,
            ask=ask,
            out=lambda line="": print(line, file=output),
        )
        return code, output.getvalue(), ask.prompts

    def write_existing(self, **kwargs):
        plan = build_plan(**kwargs)
        save_plan(self.plan_path, plan)
        return plan

    def files(self):
        return sorted(
            path.relative_to(self.root).as_posix()
            for path in self.root.rglob("*")
            if path.is_file()
        )


class WelcomeSaveTests(WelcomeTestCase):
    def test_full_tour_saves_expected_plan_and_prints_undo(self):
        code, output, prompts = self.run_tour(["", "2", "  Road   Rig  ", ""])
        self.assertEqual(code, 0)
        plan = load_plan(self.plan_path)
        self.assertIsNotNone(plan)
        self.assertEqual(plan.profile, "motorhome")
        self.assertEqual(plan.name, "Road Rig")
        self.assertEqual(plan.footage_cycle_gb, PROFILES["motorhome"].footage_gb)
        self.assertEqual(plan.footage_keep_days, PROFILES["motorhome"].keep_days)
        self.assertGreater(plan.created, 0)
        self.assertTrue(any("Enter = room" in prompt for prompt in prompts))
        self.assertTrue(any("Enter = no name" in prompt for prompt in prompts))
        self.assertIn(f"Saved {self.plan_path}.", output)
        self.assertIn("To undo", output)
        self.assertIn("delete", output)
        self.assertIn("offgrid home setup again", output)
        self.assertIn("What just happened", output)
        self.assertIn("No camera, drone, microphone, controller or network was turned on.", output)
        self.assertIn("offgrid library guides --install", output)
        self.assertIn("offgrid doctor", output)
        self.assertIn("offgrid home menu", output)
        self.assertIn("offgrid home guide", output)
        self.assertIn("Nothing else was changed.", output)
        self.assertEqual(self.files(), [".offgrid/home.json"])
        if os.name == "posix":
            mode = stat.S_IMODE(self.plan_path.stat().st_mode)
            self.assertEqual(mode, 0o600)

    def test_enter_defaults_choose_room_with_blank_name(self):
        code, output, prompts = self.run_tour(["", "", "", ""])
        self.assertEqual(code, 0)
        plan = load_plan(self.plan_path)
        self.assertEqual(plan.profile, "room")
        self.assertEqual(plan.name, "")
        self.assertTrue(any("Enter = room" in prompt for prompt in prompts))
        self.assertTrue(any("Enter = no name" in prompt for prompt in prompts))
        self.assertIn(f"Saved {self.plan_path}.", output)

    def test_profile_can_be_typed_by_name(self):
        code, output, _prompts = self.run_tour(["", "farm", "Little Farm", ""])
        self.assertEqual(code, 0)
        plan = load_plan(self.plan_path)
        self.assertEqual(plan.profile, "farm")
        self.assertEqual(plan.name, "Little Farm")

    def test_existing_plan_is_shown_and_enter_keeps_it_unchanged(self):
        existing = self.write_existing(
            profile_key="property",
            name="Home",
            storage_gb=40,
            keep_days=5,
            created=1000.0,
        )
        before = self.plan_path.read_bytes()
        code, output, _prompts = self.run_tour(["", "", "", ""])
        self.assertEqual(code, 0)
        self.assertEqual(self.plan_path.read_bytes(), before)
        self.assertIn("A saved place plan already exists:", output)
        self.assertIn(existing.name, output)
        self.assertIn(f"Kept the saved place plan at {self.plan_path}. Nothing was changed.", output)
        self.assertIn("nothing to undo", output)
        kept = load_plan(self.plan_path)
        self.assertEqual(kept.profile, "property")
        self.assertEqual(kept.name, "Home")
        self.assertEqual(kept.footage_cycle_gb, 40)
        self.assertEqual(kept.footage_keep_days, 5)
        self.assertEqual(kept.created, 1000.0)

    def test_replacing_existing_plan_preserves_created_timestamp(self):
        self.write_existing(
            profile_key="property",
            name="Home",
            storage_gb=40,
            keep_days=5,
            created=1000.0,
        )
        code, output, _prompts = self.run_tour(["", "1", "New Room", ""])
        self.assertEqual(code, 0)
        plan = load_plan(self.plan_path)
        self.assertEqual(plan.profile, "room")
        self.assertEqual(plan.name, "New Room")
        self.assertEqual(plan.created, 1000.0)
        self.assertEqual(plan.footage_cycle_gb, PROFILES["room"].footage_gb)
        self.assertEqual(plan.footage_keep_days, PROFILES["room"].keep_days)
        self.assertIn("This replaced the earlier place plan.", output)
        self.assertIn(f"Saved {self.plan_path}.", output)

    def test_same_profile_new_name_keeps_custom_limits(self):
        self.write_existing(
            profile_key="property",
            name="Home",
            storage_gb=40,
            keep_days=5,
            created=1000.0,
        )
        code, _output, _prompts = self.run_tour(["", "", "Renamed", ""])
        self.assertEqual(code, 0)
        plan = load_plan(self.plan_path)
        self.assertEqual(plan.profile, "property")
        self.assertEqual(plan.name, "Renamed")
        self.assertEqual(plan.footage_cycle_gb, 40)
        self.assertEqual(plan.footage_keep_days, 5)
        self.assertEqual(plan.created, 1000.0)

    def test_invalid_profile_choice_reprompts(self):
        code, output, prompts = self.run_tour(
            ["", "castle", "99", "farm", "Farm", ""]
        )
        self.assertEqual(code, 0)
        plan = load_plan(self.plan_path)
        self.assertEqual(plan.profile, "farm")
        profile_prompts = [p for p in prompts if "Type a number or name" in p]
        self.assertEqual(len(profile_prompts), 3)
        self.assertIn("Please type a number from 1 to 7", output)

    def test_invalid_confirmation_reprompts(self):
        code, output, prompts = self.run_tour(["", "2", "Place", "maybe", ""])
        self.assertEqual(code, 0)
        confirm_prompts = [p for p in prompts if "Save this plan?" in p]
        self.assertEqual(len(confirm_prompts), 2)
        self.assertIn("Type Enter to save, n to go back, or 0 to stop.", output)
        self.assertIsNotNone(load_plan(self.plan_path))

    def test_n_at_confirmation_goes_back_to_profile_step(self):
        code, output, prompts = self.run_tour(
            ["", "2", "First", "n", "", "Second", ""]
        )
        self.assertEqual(code, 0)
        self.assertIn("Going back. No file was changed.", output)
        profile_prompts = [p for p in prompts if "Type a number or name" in p]
        self.assertEqual(len(profile_prompts), 2)
        self.assertIn("Enter = motorhome", profile_prompts[1])
        name_prompts = [p for p in prompts if "What do you call this place?" in p]
        self.assertEqual(len(name_prompts), 2)
        self.assertIn("Enter = First", name_prompts[1])
        plan = load_plan(self.plan_path)
        self.assertEqual(plan.profile, "motorhome")
        self.assertEqual(plan.name, "Second")


class WelcomeStopTests(WelcomeTestCase):
    def test_stop_words_at_every_prompt_save_nothing(self):
        cases = [
            (["0"], 1),
            (["q"], 1),
            (["", "0"], 2),
            (["", "2", "0"], 3),
            (["", "2", "Place", "0"], 4),
            (["", "2", "Place", "exit"], 4),
        ]
        for index, (answers, expected_prompts) in enumerate(cases):
            with self.subTest(answers=answers):
                case_root = self.root / f"case-{index}"
                case_root.mkdir()
                config = Config(workspace=str(case_root), color=False, verbose=0)
                ask = ScriptedAsk(answers)
                output = io.StringIO()
                code = run_welcome(
                    config,
                    Workspace(case_root),
                    ask=ask,
                    out=lambda line="": print(line, file=output),
                )
                self.assertEqual(code, 0)
                self.assertEqual(len(ask.prompts), expected_prompts)
                self.assertIn(STOP_LINE, output.getvalue())
                self.assertFalse((case_root / ".offgrid" / "home.json").exists())
                self.assertFalse((case_root / ".offgrid").exists())
                self.assertEqual(
                    [p for p in case_root.rglob("*") if p.is_file()],
                    [],
                )

    def test_stop_at_confirmation_keeps_existing_plan_byte_identical(self):
        self.write_existing(
            profile_key="property", name="Home", storage_gb=40, keep_days=5, created=1000.0
        )
        before = self.plan_path.read_bytes()
        for stop in ("0", "q", "quit", "exit"):
            with self.subTest(stop=stop):
                code, output, _prompts = self.run_tour(["", "", "", stop])
                self.assertEqual(code, 0)
                self.assertIn(STOP_LINE, output)
                self.assertEqual(self.plan_path.read_bytes(), before)

    def test_eof_stops_cleanly(self):
        ask = ScriptedAsk([])
        output = io.StringIO()
        code = run_welcome(
            self.config,
            self.workspace,
            ask=ask,
            out=lambda line="": print(line, file=output),
        )
        self.assertEqual(code, 0)
        self.assertIn(STOP_LINE, output.getvalue())
        self.assertFalse(self.plan_path.exists())

    def test_keyboard_interrupt_at_a_middle_prompt_stops_cleanly(self):
        calls = []

        def ask(prompt):
            calls.append(prompt)
            if len(calls) == 2:
                raise KeyboardInterrupt
            return ""

        output = io.StringIO()
        code = run_welcome(
            self.config,
            self.workspace,
            ask=ask,
            out=lambda line="": print(line, file=output),
        )
        self.assertEqual(code, 0)
        self.assertEqual(len(calls), 2)
        self.assertIn(STOP_LINE, output.getvalue())
        self.assertFalse(self.plan_path.exists())


class WelcomeSafetyTests(WelcomeTestCase):
    def test_tour_creates_no_hardware_security_or_ledger_state(self):
        code, output, _prompts = self.run_tour(["", "3", "My Place", ""])
        self.assertEqual(code, 0)
        self.assertIn("does not turn on a camera, drone, microphone or controller", output)
        self.assertEqual(self.files(), [".offgrid/home.json"])
        self.assertFalse((self.root / ".offgrid" / "security").exists())
        self.assertFalse((self.root / ".offgrid" / "evidence").exists())
        self.assertFalse((self.root / ".offgrid" / "notices.json").exists())
        plan = load_plan(self.plan_path)
        self.assertTrue(plan.phone_pairing_local_only)
        self.assertTrue(plan.wake_word_local_only)
        self.assertEqual(plan.wanted_modules, list(PROFILES["property"].wanted_modules))

    def test_save_error_returns_2_and_says_nothing_changed(self):
        ask = ScriptedAsk(["", "2", "Place", ""])
        output = io.StringIO()
        with mock.patch("offgrid.welcome.save_plan", side_effect=OSError("disk full")):
            code = run_welcome(
                self.config,
                self.workspace,
                ask=ask,
                out=lambda line="": print(line, file=output),
            )
        text = output.getvalue()
        self.assertEqual(code, 2)
        self.assertIn("Could not save the place plan: disk full", text)
        self.assertIn("Nothing was changed.", text)
        self.assertNotIn("Saved ", text)
        self.assertFalse(self.plan_path.exists())

    def test_lockdown_summary_is_shown_and_not_cleared(self):
        guard = SecurityGuard(self.config)
        guard.lockdown("test lockdown")
        self.assertTrue(guard.locked_down())
        code, output, _prompts = self.run_tour(["", "", "", ""])
        self.assertEqual(code, 0)
        self.assertIn("LOCKDOWN is ON (test lockdown)", output)
        self.assertIn("offgrid security status", output)
        self.assertIn("offgrid security unlock", output)
        self.assertTrue(SecurityGuard(self.config).locked_down())
        self.assertIsNotNone(load_plan(self.plan_path))

    def test_normal_security_summary_is_plain_and_does_not_create_state(self):
        code, output, _prompts = self.run_tour(["", "", "", ""])
        self.assertEqual(code, 0)
        self.assertIn("Security: normal.", output)
        self.assertIn("Keys are generation 0", output)
        self.assertIn("decoy key(s) armed", output)
        self.assertIn("Lockdown is off.", output)
        self.assertEqual(self.files(), [".offgrid/home.json"])
        self.assertFalse((self.root / ".offgrid" / "security").exists())


if __name__ == "__main__":
    unittest.main()
