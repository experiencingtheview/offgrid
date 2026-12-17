"""The local home plan, plain dashboard/menu, companion style and repair habit."""

import contextlib
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from offgrid.agents import get_agent
from offgrid.cli import _home_menu, _home_setup_plan, overrides_from
from offgrid.config import Config
from offgrid.homestead import (
    DEFAULT_HOME_FILE,
    MODULES,
    PLANNED,
    PROFILES,
    PROFILE_KEYS,
    READY,
    build_plan,
    describe_plan,
    load_plan,
    save_plan,
)
from offgrid.notices import NoticeBoard
from offgrid.orchestrator import Team
from offgrid.ui import UI
from offgrid.workspace import Workspace

REPO_ROOT = Path(__file__).resolve().parent.parent


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_profiles_cover_the_mission_places(self):
        self.assertEqual(
            PROFILE_KEYS,
            ("room", "motorhome", "property", "business", "farm", "village", "convoy"),
        )
        for key in PROFILE_KEYS:
            profile = PROFILES[key]
            self.assertTrue(profile.label and profile.summary)
            for module in profile.wanted_modules:
                self.assertIn(module, MODULES)
                self.assertEqual(MODULES[module].status, PLANNED)
        self.assertIn("road_survey", PROFILES["motorhome"].wanted_modules)
        self.assertIn("road_survey", PROFILES["convoy"].wanted_modules)
        self.assertNotIn("road_survey", PROFILES["room"].wanted_modules)

    def test_build_plan_sets_safe_defaults_and_hard_local_rules(self):
        plan = build_plan("motorhome", name="  Road   rig  ", storage_gb=48, keep_days=9)
        self.assertEqual(plan.profile, "motorhome")
        self.assertEqual(plan.name, "Road rig")
        self.assertEqual(plan.footage_cycle_gb, 48)
        self.assertEqual(plan.footage_keep_days, 9)
        self.assertTrue(plan.footage_save_events)
        self.assertFalse(plan.footage_share_default)
        self.assertTrue(plan.road_survey_local_only)
        self.assertFalse(plan.road_survey_share_security)
        self.assertTrue(plan.wake_word_local_only)
        self.assertTrue(plan.phone_pairing_local_only)
        self.assertTrue(plan.learning_idle_only)
        self.assertTrue(plan.learning_notify_changes)
        self.assertIn("road_survey", plan.wanted_modules)

    def test_invalid_choices_are_explained(self):
        with self.assertRaises(ValueError) as caught:
            build_plan("castle")
        self.assertIn("unknown place profile", str(caught.exception))
        with self.assertRaises(ValueError):
            build_plan("room", storage_gb=0)
        with self.assertRaises(ValueError):
            build_plan("room", keep_days=999)
        with self.assertRaises(ValueError):
            build_plan("room", wanted=["teleporter"])
        with self.assertRaises(ValueError):
            build_plan("room", wanted=["code"])

    def test_plan_round_trips_privately_and_keeps_hard_rules(self):
        path = self.root / DEFAULT_HOME_FILE
        plan = build_plan("village", name="Oak ridge")
        save_plan(path, plan)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        loaded = load_plan(path)
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.profile, "village")
        self.assertEqual(loaded.name, "Oak ridge")
        self.assertEqual(loaded.wanted_modules, plan.wanted_modules)
        self.assertTrue(loaded.road_survey_local_only)
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], plan.version)
        self.assertIn("limits", data)

    def test_editing_a_plan_file_cannot_make_road_survey_remote(self):
        plan = build_plan("motorhome", name="Rig")
        data = plan.as_dict()
        data["limits"]["road_survey_local_only"] = False
        data["limits"]["wake_word_local_only"] = False
        data["limits"]["phone_pairing_local_only"] = False
        data["wanted_modules"] = ["road_survey", "teleporter", "code"]
        path = self.root / "home.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        loaded = load_plan(path)
        self.assertIsNotNone(loaded)
        self.assertTrue(loaded.road_survey_local_only)
        self.assertTrue(loaded.wake_word_local_only)
        self.assertTrue(loaded.phone_pairing_local_only)
        self.assertEqual(loaded.wanted_modules, ["road_survey"])

    def test_missing_or_broken_plan_is_none(self):
        self.assertIsNone(load_plan(self.root / "missing.json"))
        broken = self.root / "broken.json"
        broken.write_text("{not json", encoding="utf-8")
        self.assertIsNone(load_plan(broken))

    def test_describe_plan_is_honest_about_planned_modules(self):
        lines = "\n".join(describe_plan(build_plan("motorhome", name="Rig")))
        self.assertIn("Rig (Motorhome, van, or vehicle)", lines)
        self.assertIn("Ready in this build", lines)
        self.assertIn("Wanted later (not active yet)", lines)
        self.assertIn("cannot switch them on", lines)
        self.assertIn("Road survey: this system only", lines)
        self.assertIn("Footage: cycle within 32 GB", lines)
        self.assertIn("sharing off by default", lines)
        self.assertIn("no cloud audio or account", lines)


class CompanionPromptTests(unittest.TestCase):
    def test_companion_style_applies_only_to_chat_voice_roles(self):
        class FakeTeam:
            companion = True
            primary = None

        lead = Team._system(FakeTeam(), get_agent("lead"))
        analyst = Team._system(FakeTeam(), get_agent("analyst"))
        planner = Team._system(FakeTeam(), get_agent("planner"))
        self.assertIn("COMPANION STYLE", lead)
        self.assertIn("COMPANION STYLE", analyst)
        self.assertNotIn("COMPANION STYLE", planner)
        self.assertLess(lead.index("COMPANION STYLE"), lead.index("EPISTEMIC RULES"))
        self.assertTrue(lead.rstrip().endswith("was not verified."))
        self.assertNotIn("COMPANION STYLE", get_agent("lead").system())

    def test_companion_style_keeps_honesty_first(self):
        text = get_agent("lead").system(companion=True)
        self.assertIn("Honest first", text)
        self.assertIn("Never soften a fact into a lie", text)
        self.assertIn("Comfort never replaces evidence", text)

    def test_repair_prompts_include_safe_salvage_guidance(self):
        for key in ("coder", "analyst"):
            text = get_agent(key).system()
            self.assertIn("safe reuse of on-hand materials", text)
            self.assertIn("test a salvaged part", text)
            self.assertIn("Never reuse unknown lithium", text)

    def test_companion_is_on_by_default_and_can_be_disabled(self):
        import argparse

        self.assertTrue(Config().companion)
        config = Config()
        self.assertTrue(hasattr(config, "home_file"))
        overrides = overrides_from(argparse.Namespace(no_companion=True))
        self.assertFalse(overrides["companion"])
        self.assertNotIn(
            "companion", overrides_from(argparse.Namespace(no_companion=False))
        )


class HomeCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def run_cli(self, *args, timeout=90):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(REPO_ROOT)
        env["NO_COLOR"] = "1"
        return subprocess.run(
            [sys.executable, "-m", "offgrid", *args],
            cwd=str(self.root),
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
        )

    def test_status_without_a_plan_is_plain_and_creates_nothing(self):
        proc = self.run_cli(
            "home", "status", "--json", "--workspace", str(self.root), "--no-color"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["configured"])
        self.assertIsNone(payload["plan"])
        self.assertIn("code", payload["ready_modules"])
        self.assertIn("library", payload["ready_modules"])
        self.assertIn("security", payload["ready_modules"])
        self.assertIn("companion", payload["ready_modules"])
        self.assertTrue(payload["companion"])
        self.assertFalse((self.root / ".offgrid" / "home.json").exists())

    def test_setup_saves_plan_and_status_shows_it(self):
        proc = self.run_cli(
            "home",
            "setup",
            "--profile",
            "motorhome",
            "--name",
            "Road rig",
            "--storage-gb",
            "48",
            "--keep-days",
            "5",
            "--workspace",
            str(self.root),
            "--no-color",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("saved place plan", proc.stdout)
        self.assertIn("Road rig (Motorhome, van, or vehicle)", proc.stdout)
        self.assertIn("Wanted later (not active yet)", proc.stdout)
        self.assertIn("Footage: cycle within 48 GB, keep saved event clips 5 day(s)", proc.stdout)
        plan = load_plan(self.root / ".offgrid" / "home.json")
        self.assertIsNotNone(plan)
        self.assertEqual(plan.name, "Road rig")
        self.assertTrue(plan.road_survey_local_only)
        # The plan is saved before the dashboard prints; no hardware is turned on.
        proc = self.run_cli(
            "home", "status", "--json", "--workspace", str(self.root), "--no-color"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["configured"])
        self.assertEqual(payload["plan"]["profile"], "motorhome")
        self.assertIn("cameras", payload["wanted_planned_modules"])
        self.assertIn("drones", payload["wanted_planned_modules"])
        self.assertIn("road_survey", payload["wanted_planned_modules"])

    def test_setup_without_profile_in_a_pipe_explains_the_choice(self):
        proc = self.run_cli(
            "home", "setup", "--workspace", str(self.root), "--no-color"
        )
        self.assertEqual(proc.returncode, 2, proc.stderr + proc.stdout)
        self.assertIn("choose a place profile", proc.stdout + proc.stderr)

    def test_setup_rejects_bad_limits_without_writing_a_plan(self):
        proc = self.run_cli(
            "home",
            "setup",
            "--profile",
            "room",
            "--storage-gb",
            "0",
            "--workspace",
            str(self.root),
            "--no-color",
        )
        self.assertEqual(proc.returncode, 2, proc.stderr + proc.stdout)
        self.assertIn("storage limit must be between", proc.stdout + proc.stderr)
        self.assertFalse((self.root / ".offgrid" / "home.json").exists())

    def test_menu_runs_simple_actions_and_closes(self):
        root = self.root
        config = Config(workspace=str(root), color=False, verbose=0)
        ui = UI(config)
        workspace = Workspace(root)
        answers = iter(["2", "water", "4", "1", "99", "0"])
        calls = []

        def ask(_prompt):
            return next(answers)

        def runner(argv):
            calls.append(list(argv))
            return 0

        output = io.StringIO()
        errors = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = _home_menu(
                config,
                ui,
                workspace,
                ask=ask,
                runner=runner,
                search=lambda query: [f"survival/water.txt:1: boil water ({query})"],
            )
        self.assertEqual(code, 0)
        text = output.getvalue() + errors.getvalue()
        self.assertIn("What do you want to do?", text)
        self.assertIn("1. Talk with OffGrid", text)
        self.assertIn("survival/water.txt", text)
        self.assertIn("please type a number from the list", text)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][0], "memory")
        self.assertEqual(calls[0][1], "review")
        self.assertIn("--workspace", calls[0])
        self.assertEqual(calls[1][0], "chat")
        self.assertIn("--workspace", calls[1])

    def test_interactive_setup_uses_numbers_and_name(self):
        root = self.root
        config = Config(workspace=str(root), color=False, verbose=0)
        ui = UI(config)
        workspace = Workspace(root)
        answers = iter(["2", "My rig"])
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            plan = _home_setup_plan(
                config,
                ui,
                workspace,
                interactive=True,
                ask=lambda _prompt: next(answers),
            )
        self.assertEqual(plan.profile, "motorhome")
        self.assertEqual(plan.name, "My rig")
        loaded = load_plan(root / ".offgrid" / "home.json")
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.profile, "motorhome")
        self.assertIn("What kind of place is this?", output.getvalue())

    def test_names_strip_control_characters(self):
        plan = build_plan("room", name="Bad\x00name\nwith\tspaces")
        self.assertEqual(plan.name, "Bad name with spaces")

    def test_status_shows_unread_notices_without_creating_or_changing_them(self):
        proc = self.run_cli(
            "home", "status", "--json", "--workspace", str(self.root), "--no-color"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["notices"]["unread"], 0)
        self.assertEqual(payload["notices"]["recent"], [])
        self.assertFalse((self.root / ".offgrid" / "notices.json").exists())

        board = NoticeBoard(self.root / ".offgrid" / "notices.json")
        first, _ = board.add(
            "health",
            "health:model",
            "Maintenance needs attention",
            "model check failed",
            source="maintenance",
        )
        board.add(
            "housekeeping",
            "housekeeping:1",
            "Maintenance changed local state",
            "pruned old request",
            source="maintenance",
        )
        notices_file = self.root / ".offgrid" / "notices.json"
        before = notices_file.read_text(encoding="utf-8")

        proc = self.run_cli(
            "home", "status", "--json", "--workspace", str(self.root), "--no-color"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["notices"]["unread"], 2)
        self.assertEqual(len(payload["notices"]["recent"]), 2)
        self.assertEqual(notices_file.read_text(encoding="utf-8"), before)

        proc = self.run_cli(
            "home", "status", "--workspace", str(self.root), "--no-color"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("notices: 2 unread", proc.stdout)
        self.assertIn("Recent unread notices:", proc.stdout)
        self.assertIn("Maintenance needs attention", proc.stdout)
        self.assertIn("offgrid home notices", proc.stdout)
        self.assertEqual(notices_file.read_text(encoding="utf-8"), before)

    def test_home_notices_lists_and_acknowledges(self):
        board = NoticeBoard(self.root / ".offgrid" / "notices.json")
        first, _ = board.add(
            "health",
            "health:model",
            "Maintenance needs attention",
            "model check failed",
            source="maintenance",
        )
        second, _ = board.add(
            "improvement",
            "improvement:abc",
            "New improvement waits for approval",
            "make it better",
            source="maintenance",
        )

        proc = self.run_cli(
            "home", "notices", "--json", "--workspace", str(self.root), "--no-color"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["count"], 2)
        self.assertEqual(payload["unread"], 2)
        self.assertEqual(
            {item["id"] for item in payload["notices"]},
            {first["id"], second["id"]},
        )

        proc = self.run_cli(
            "home", "notices", "--workspace", str(self.root), "--no-color"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("Unread local notices (2):", proc.stdout)
        self.assertIn("Maintenance needs attention", proc.stdout)
        self.assertIn("New improvement waits for approval", proc.stdout)
        self.assertIn("Local only", proc.stdout)

        proc = self.run_cli(
            "home",
            "notices",
            "ack",
            first["id"],
            "--json",
            "--workspace",
            str(self.root),
            "--no-color",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["acked"]["read"])
        self.assertTrue(payload["acked"]["acked"])
        self.assertEqual(payload["unread"], 1)

        proc = self.run_cli(
            "home",
            "notices",
            "all",
            "--json",
            "--workspace",
            str(self.root),
            "--no-color",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["count"], 2)
        self.assertEqual(payload["unread"], 1)
        read_ids = [item["id"] for item in payload["notices"] if item["read"]]
        self.assertEqual(read_ids, [first["id"]])

        proc = self.run_cli(
            "home",
            "notices",
            "ack-all",
            "--json",
            "--workspace",
            str(self.root),
            "--no-color",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["acked"], 1)
        self.assertEqual(payload["unread"], 0)

        proc = self.run_cli(
            "home", "notices", "--json", "--workspace", str(self.root), "--no-color"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["count"], 0)
        self.assertEqual(payload["unread"], 0)

        proc = self.run_cli(
            "home", "notices", "--workspace", str(self.root), "--no-color"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("No unread notices", proc.stdout)

        proc = self.run_cli(
            "home",
            "notices",
            "ack",
            "missing-id",
            "--workspace",
            str(self.root),
            "--no-color",
        )
        self.assertEqual(proc.returncode, 2, proc.stderr + proc.stdout)
        self.assertIn("no notice with id missing-id", proc.stdout + proc.stderr)

        proc = self.run_cli(
            "home", "notices", "bogus", "--workspace", str(self.root), "--no-color"
        )
        self.assertEqual(proc.returncode, 2, proc.stderr + proc.stdout)
        self.assertIn("usage: offgrid home notices", proc.stdout + proc.stderr)

    def test_home_notices_without_a_file_creates_nothing(self):
        proc = self.run_cli(
            "home", "notices", "--json", "--workspace", str(self.root), "--no-color"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["count"], 0)
        self.assertEqual(payload["unread"], 0)
        self.assertFalse((self.root / ".offgrid" / "notices.json").exists())

        proc = self.run_cli(
            "home", "notices", "ack-all", "--workspace", str(self.root), "--no-color"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("acknowledged 0 notice(s)", proc.stdout)
        self.assertFalse((self.root / ".offgrid" / "notices.json").exists())

    def test_menu_has_local_notices_entry_and_dispatches(self):
        config = Config(workspace=str(self.root), color=False, verbose=0)
        ui = UI(config)
        workspace = Workspace(self.root)
        answers = iter(["14", "0"])
        calls = []

        def runner(argv):
            calls.append(list(argv))
            return 0

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = _home_menu(
                config,
                ui,
                workspace,
                ask=lambda _prompt: next(answers),
                runner=runner,
            )
        self.assertEqual(code, 0)
        self.assertIn("14. Check local notices and alerts", output.getvalue())
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][:2], ["home", "notices"])
        self.assertIn("--workspace", calls[0])
        self.assertFalse((self.root / ".offgrid" / "notices.json").exists())


if __name__ == "__main__":
    unittest.main()
