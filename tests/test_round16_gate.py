"""Code-review gate checks for round sixteen: docs, help, safety, and limits."""

import unittest
from pathlib import Path

from offgrid import cli, round16_cli, safety_cards

REPO_ROOT = Path(__file__).resolve().parent.parent
MODULES = (
    "round16_common.py",
    "shutoff_map.py",
    "family_plan.py",
    "tow_plan.py",
    "wood_heat.py",
    "pantry_rotation.py",
    "round16_cli.py",
)
COMMANDS = ("shutoff-map", "family-plan", "tow-plan", "wood-heat", "pantry-rotation")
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


class Round16GateTests(unittest.TestCase):
    def test_modules_have_no_network_payment_or_delete_code_and_use_local_state(self):
        for name in MODULES:
            source = (REPO_ROOT / "offgrid" / name).read_text(encoding="utf-8")
            for token in FORBIDDEN_IN_MODULES:
                with self.subTest(module=name, token=token):
                    self.assertNotIn(token, source)
        common_source = (REPO_ROOT / "offgrid" / "round16_common.py").read_text(encoding="utf-8")
        self.assertIn(".offgrid", common_source)
        self.assertIn('ROUND16_DIR = Path(".offgrid") / "round16"', common_source)

    def test_commands_registered_and_in_help(self):
        self.assertEqual(set(round16_cli.HANDLERS), set(COMMANDS))
        source = (REPO_ROOT / "offgrid" / "cli.py").read_text(encoding="utf-8")
        self.assertIn("COMMANDS.update(_round16_cli.HANDLERS)", source)
        for command in COMMANDS:
            self.assertIn(command, round16_cli.HANDLERS)
            with self.subTest(command=command):
                self.assertIn(f"offgrid {command}", cli.HELP)
        parser = cli.build_parser()
        parse_cases = (
            ["shutoff-map", "status"],
            ["family-plan", "status"],
            ["tow-plan", "check", "--vehicle-gvwr", "7000", "--vehicle-curb-weight", "5000", "--max-tow-rating", "7000", "--max-tongue-rating", "700", "--trailer-weight", "5500", "--tongue-weight", "600"],
            ["wood-heat", "status"],
            ["pantry-rotation", "status"],
        )
        for argv in parse_cases:
            with self.subTest(argv=argv):
                args = parser.parse_args(argv)
                self.assertEqual(args.command, argv[0])

    def test_new_safety_cards_and_aliases(self):
        expected = {
            "shutoffs": "ready.gov",
            "family_plan": "ready.gov",
            "towing": "gov.uk",
            "wood_heat": "epa.gov",
            "pantry": "foodsafety.gov",
        }
        for card_id, url_part in expected.items():
            with self.subTest(card=card_id):
                card = safety_cards.get_card(card_id)
                self.assertEqual(card["id"], card_id)
                self.assertTrue(card["stop_line"].startswith("STOP AND GET HELP"))
                self.assertGreaterEqual(len(card["recognize"]), 2)
                self.assertGreaterEqual(len(card["safe_procedure"]), 3)
                self.assertTrue(any(url_part in source["url"] for source in card["sources"]))
                self.assertTrue(all(source["url"].startswith("https://") for source in card["sources"]))
                self.assertTrue(all(source.get("checked_on") == "2026-12-23" for source in card["sources"]))
        aliases = {
            "tow": "towing",
            "trailer": "towing",
            "shutoff": "shutoffs",
            "utilities": "shutoffs",
            "family": "family_plan",
            "reunification": "family_plan",
            "wood": "wood_heat",
            "chimney": "wood_heat",
            "wood_stove": "wood_heat",
            "food_store": "pantry",
            "deep_pantry": "pantry",
        }
        for alias, card_id in aliases.items():
            self.assertEqual(safety_cards.get_card(alias)["id"], card_id)
        self.assertGreaterEqual(len(safety_cards.card_ids()), 39)
        rendered = "\n".join(safety_cards.format_card(safety_cards.get_card("pantry")))
        self.assertIn("checked 2026-12-23", rendered)
        self.assertIn("STOP AND GET HELP", rendered)

    def test_docs_readme_changelog_and_packaging_list_are_updated(self):
        doc = (REPO_ROOT / "docs" / "ROUND_SIXTEEN.md").read_text(encoding="utf-8")
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn("docs/ROUND_SIXTEEN.md", pyproject)
        self.assertIn("(docs/ROUND_SIXTEEN.md)", readme)
        self.assertIn("docs/ROUND_SIXTEEN.md", changelog)
        flat_doc = " ".join(doc.split()).lower()
        for phrase in (
            "household shutoff map",
            "offgrid shutoff-map",
            "offgrid family-plan",
            "explicit consent",
            "revoke",
            "offgrid wood-heat",
            "offgrid tow-plan",
            "10-15%",
            "offgrid pantry-rotation",
            "1 gallon",
            "39 cards total",
            "STOP AND GET HELP",
            "no accounts, API keys, telemetry, cloud calls, uploads, prices, checkout, hardware control, and deletions",
            "checked on 2026-12-23",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(" ".join(phrase.split()).lower(), flat_doc)
        section = readme.split("### Round sixteen follow-ups", 1)[1].split("### Put it on your desktop", 1)[0]
        self.assertNotIn("wow", section.lower())
        self.assertIn("local, free, and offline", section)
        self.assertIn("39 total", section)
        for command in ("shutoff-map", "family-plan", "tow-plan", "wood-heat", "pantry-rotation"):
            self.assertIn(f"`{command}`", section)
        entry = next(line for line in changelog.splitlines() if line.startswith("- Round sixteen follow-ups"))
        self.assertNotIn("wow", entry.lower())
        for phrase in ("Round sixteen follow-ups", "shutoffs", "family_plan", "towing", "wood_heat", "pantry", "39 total", "2026-12-23"):
            self.assertIn(phrase, entry)
        for name in MODULES:
            source = (REPO_ROOT / "offgrid" / name).read_text(encoding="utf-8").lower()
            with self.subTest(module=name):
                self.assertNotIn("wow", source)


if __name__ == "__main__":
    unittest.main()
