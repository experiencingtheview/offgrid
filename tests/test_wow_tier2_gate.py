"""Code-review gate checks for Wow Tier 2 part 1: docs, help, safety, and safety limits."""

import unittest
from pathlib import Path

from offgrid import cli, safety_cards, wow_cli

REPO_ROOT = Path(__file__).resolve().parent.parent
MODULES = (
    "wow_common.py",
    "user_clone.py",
    "breakdown_predictor.py",
    "drone_delivery.py",
    "camp_pack.py",
    "rig_spotter.py",
    "wow_cli.py",
)
COMMANDS = ("user-clone", "predict-breakdown", "drone-delivery", "camp-pack", "rig-spotter")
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


class WowTier2GateTests(unittest.TestCase):
    def test_modules_have_no_network_payment_or_delete_code(self):
        for name in MODULES:
            source = (REPO_ROOT / "offgrid" / name).read_text(encoding="utf-8")
            for token in FORBIDDEN_IN_MODULES:
                with self.subTest(module=name, token=token):
                    self.assertNotIn(token, source)
        self.assertIn(".offgrid", (REPO_ROOT / "offgrid" / "wow_common.py").read_text(encoding="utf-8"))
        self.assertIn('WOW_DIR = Path(".offgrid") / "wow"', (REPO_ROOT / "offgrid" / "wow_common.py").read_text(encoding="utf-8"))

    def test_commands_registered_and_in_help(self):
        help_text = cli.HELP
        self.assertEqual(set(wow_cli.HANDLERS), set(COMMANDS))
        for command in COMMANDS:
            self.assertIn(command, wow_cli.HANDLERS)
            self.assertIn("COMMANDS.update(_wow_cli.HANDLERS)", (REPO_ROOT / "offgrid" / "cli.py").read_text(encoding="utf-8"))
            with self.subTest(command=command):
                self.assertIn(f"offgrid {command}", help_text)
        parser = cli.build_parser()
        for argv in (
            ["user-clone", "status"],
            ["predict-breakdown", "status"],
            ["drone-delivery", "status"],
            ["camp-pack", "status"],
            ["rig-spotter", "status"],
        ):
            with self.subTest(argv=argv):
                args = parser.parse_args(argv)
                self.assertEqual(args.command, argv[0])

    def test_new_safety_cards_and_aliases(self):
        expected = {
            "user_clone": "nist.gov",
            "drone_delivery": "faa.gov",
            "rig_spotter": "nhtsa.gov",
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
        aliases = {
            "clone": "user_clone",
            "ai_clone": "user_clone",
            "drone": "drone_delivery",
            "spotter": "rig_spotter",
            "backing": "rig_spotter",
        }
        for alias, card_id in aliases.items():
            self.assertEqual(safety_cards.get_card(alias)["id"], card_id)
        self.assertGreaterEqual(len(safety_cards.card_ids()), 34)

    def test_docs_readme_changelog_and_packaging_list_are_updated(self):
        doc = (REPO_ROOT / "docs" / "WOW_TIER_TWO.md").read_text(encoding="utf-8")
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn("docs/WOW_TIER_TWO.md", pyproject)
        self.assertIn("(docs/WOW_TIER_TWO.md)", readme)
        self.assertIn("docs/WOW_TIER_TWO.md", changelog)
        flat_doc = " ".join(doc.split()).lower()
        for phrase in (
            "Clone of the User",
            "offgrid user-clone",
            "AI clone",
            "explicit consent",
            "citation",
            "offgrid predict-breakdown",
            "offgrid drone-delivery",
            "pad-to-pad",
            "stage one",
            "Part 107",
            "offgrid camp-pack",
            "interlocks",
            "READY TO LEAVE",
            "offgrid rig-spotter",
            "autonomous driving",
            "STOP AND GET HELP",
            "part of the 39-card set",
            "no accounts, API keys, telemetry, cloud, uploads, prices, checkout",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(" ".join(phrase.split()).lower(), flat_doc)
        flat_readme = " ".join(readme.split())
        self.assertIn("`user-clone`", readme)
        self.assertIn("`predict-breakdown`", readme)
        self.assertIn("`drone-delivery`", readme)
        self.assertIn("`camp-pack`", readme)
        self.assertIn("`rig-spotter`", readme)
        self.assertIn("no autonomous driving claim", flat_readme)
        unreleased = changelog.split("## [Unreleased]", 1)[1].split("### Changed", 1)[0]
        self.assertIn("Wow Tier 2 part 1", unreleased)
        for phrase in ("user-clone", "predict-breakdown", "drone-delivery", "camp-pack", "rig-spotter", "part of the 39-card set"):
            self.assertIn(phrase, unreleased)


if __name__ == "__main__":
    unittest.main()
