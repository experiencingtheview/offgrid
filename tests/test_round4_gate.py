"""Code-review gate checks for round four: docs, help, consent, safety, and limits."""

import unittest
from pathlib import Path

from offgrid import cli, round4_cli, safety_cards

REPO_ROOT = Path(__file__).resolve().parent.parent
MODULES = (
    "round4_common.py",
    "salvage_passport.py",
    "second_life_battery.py",
    "rig_clearance_scout.py",
    "caregiver_checkin.py",
    "solar_load_shed.py",
    "water_quality_log.py",
    "pantry_brain.py",
    "fire_ready_checklist.py",
    "quiet_guardian.py",
    "barter_board.py",
    "round4_cli.py",
)
COMMANDS = (
    "salvage-passport",
    "second-life-battery",
    "rig-clearance",
    "caregiver-checkin",
    "solar-shed",
    "water-quality-log",
    "pantry-brain",
    "fire-ready",
    "quiet-guardian",
    "barter-board",
)
FORBIDDEN_IN_MODULES = (
    "urllib.request",
    "http.client",
    "import socket",
    "import requests",
    "stripe",
    "os.remove",
    "os.unlink",
    "shutil.rmtree",
    ".unlink(",
)


class Round4GateTests(unittest.TestCase):
    def test_modules_have_no_network_payment_or_delete_code_and_use_local_state(self):
        for name in MODULES:
            source = (REPO_ROOT / "offgrid" / name).read_text(encoding="utf-8")
            for token in FORBIDDEN_IN_MODULES:
                with self.subTest(module=name, token=token):
                    self.assertNotIn(token, source)
        common_source = (REPO_ROOT / "offgrid" / "round4_common.py").read_text(encoding="utf-8")
        self.assertIn(".offgrid", common_source)
        self.assertIn('ROUND4_DIR = Path(".offgrid") / "round4"', common_source)

    def test_commands_registered_and_in_help(self):
        self.assertEqual(set(round4_cli.HANDLERS), set(COMMANDS))
        self.assertEqual(set(cli.COMMANDS) & set(COMMANDS), set(COMMANDS))
        source = (REPO_ROOT / "offgrid" / "cli.py").read_text(encoding="utf-8")
        self.assertIn("COMMANDS.update(_round4_cli.HANDLERS)", source)
        self.assertIn("round4_cli.add_parsers(subparsers, add_common)", source)
        for command in COMMANDS:
            with self.subTest(command=command):
                self.assertIn(f"offgrid {command}", cli.HELP)
        parser = cli.build_parser()
        parse_cases = (
            ["salvage-passport", "list"],
            ["second-life-battery", "history"],
            ["rig-clearance", "list"],
            ["caregiver-checkin", "status"],
            ["solar-shed", "list"],
            ["water-quality-log", "status"],
            ["pantry-brain", "status"],
            ["fire-ready", "status"],
            ["quiet-guardian", "status"],
            ["barter-board", "status"],
        )
        for argv in parse_cases:
            with self.subTest(argv=argv):
                args = parser.parse_args(argv)
                self.assertEqual(args.command, argv[0])

    def test_consent_commands_have_explicit_revoke_and_redaction_guards(self):
        consent_sources = {
            "caregiver_checkin.py": ("--consent", "revoke", "redacted"),
            "quiet_guardian.py": ("--consent", "revoke", "redacted"),
            "barter_board.py": ("--consent", "revoke", "redacted"),
        }
        for name, phrases in consent_sources.items():
            source = (REPO_ROOT / "offgrid" / name).read_text(encoding="utf-8")
            for phrase in phrases:
                with self.subTest(module=name, phrase=phrase):
                    self.assertIn(phrase, source)
        cli_source = (REPO_ROOT / "offgrid" / "round4_cli.py").read_text(encoding="utf-8")
        for phrase in ("--consent", "revoke", "card"):
            self.assertIn(phrase, cli_source)
        common_source = (REPO_ROOT / "offgrid" / "round4_common.py").read_text(encoding="utf-8")
        self.assertIn("def record_consent_event", common_source)
        for name in ("caregiver_checkin.py", "quiet_guardian.py", "barter_board.py"):
            source = (REPO_ROOT / "offgrid" / name).read_text(encoding="utf-8")
            with self.subTest(module=name):
                self.assertIn("record_consent_event", source)
                self.assertIn("consent_events", source)

    def test_reused_safety_cards_have_stop_lines_and_sources(self):
        used = (
            "salvage",
            "electrical",
            "rig_spotter",
            "family_plan",
            "rainwater",
            "pantry",
            "fire_evacuation",
            "community_watch",
        )
        for card_id in used:
            with self.subTest(card=card_id):
                card = safety_cards.get_card(card_id)
                self.assertEqual(card["id"], card_id)
                self.assertTrue(card["stop_line"].startswith("STOP AND GET HELP"))
                self.assertTrue(all(source["url"].startswith("https://") for source in card["sources"]))
        self.assertEqual(len(safety_cards.card_ids()), 39)
        tool_modules = (
            "salvage_passport.py",
            "second_life_battery.py",
            "rig_clearance_scout.py",
            "caregiver_checkin.py",
            "solar_load_shed.py",
            "water_quality_log.py",
            "pantry_brain.py",
            "fire_ready_checklist.py",
            "quiet_guardian.py",
            "barter_board.py",
        )
        for name in tool_modules:
            source = (REPO_ROOT / "offgrid" / name).read_text(encoding="utf-8")
            with self.subTest(module=name):
                self.assertIn("safety_cards.get_card", source)
                self.assertIn("safety_cards.format_card", source)
        cli_source = (REPO_ROOT / "offgrid" / "round4_cli.py").read_text(encoding="utf-8")
        self.assertIn("_message_lines", cli_source)
        self.assertIn("safety_cards.format_card", cli_source)
        self.assertIn("safety_cards.get_card", cli_source)
        rendered = "\n".join(safety_cards.format_card(safety_cards.get_card("community_watch")))
        self.assertIn("STOP AND GET HELP", rendered)

    def test_docs_readme_changelog_and_packaging_list_are_updated(self):
        doc = (REPO_ROOT / "docs" / "ROUND_FOUR.md").read_text(encoding="utf-8")
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn("docs/ROUND_FOUR.md", pyproject)
        self.assertIn("(docs/ROUND_FOUR.md)", readme)
        self.assertIn("docs/ROUND_FOUR.md", changelog)
        flat_doc = " ".join(doc.split()).lower()
        for phrase in (
            "local-first",
            "no telemetry",
            "explicit revocable consent",
            "revoke",
            "safety stop-lines",
            "no silent deletion",
            "corrupt state",
            "39-card set",
            "39 cards total",
            "STOP AND GET HELP",
            "no accounts, API keys, telemetry, cloud calls, uploads, prices, payments, checkout, hardware control, or deletions",
            "separate store",
            "does not",
            "never",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(" ".join(phrase.split()).lower(), flat_doc)
        for command in COMMANDS:
            with self.subTest(doc_command=command):
                self.assertIn(f"offgrid {command}", flat_doc)
        section = readme.split("### Round four follow-ups", 1)[1].split("### Round sixteen follow-ups", 1)[0]
        self.assertNotIn("wow", section.lower())
        self.assertIn("local, free, and offline", section)
        self.assertIn("39-card", section)
        self.assertIn("explicit consent", section.lower())
        self.assertIn("revoke", section.lower())
        for command in COMMANDS:
            with self.subTest(readme_command=command):
                self.assertIn(f"`{command}`", section)
        entry = next(line for line in changelog.splitlines() if line.startswith("- Round four local-first tools"))
        self.assertNotIn("wow", entry.lower())
        for phrase in ("Round four local-first tools", "39-card", "STOP AND GET HELP", "docs/ROUND_FOUR.md", "no accounts, API keys, telemetry"):
            with self.subTest(changelog_phrase=phrase):
                self.assertIn(phrase, entry)
        for command in COMMANDS:
            with self.subTest(changelog_command=command):
                self.assertIn(f"offgrid {command}", entry)
        for name in MODULES:
            source = (REPO_ROOT / "offgrid" / name).read_text(encoding="utf-8").lower()
            with self.subTest(module=name):
                self.assertNotIn("wow", source)


if __name__ == "__main__":
    unittest.main()
