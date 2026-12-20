"""Documentation checks for the Command Center follow-up features."""

import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


class FollowupDocsTests(unittest.TestCase):
    def setUp(self):
        self.doc = (REPO_ROOT / "docs" / "CONTROL_CENTER.md").read_text(encoding="utf-8")
        self.readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.doc_flat = " ".join(self.doc.split())
        self.readme_flat = " ".join(self.readme.split())
        self.changelog_flat = " ".join(self.changelog.split())

    def test_field_pack_update_is_documented(self):
        doc = " ".join(
            (REPO_ROOT / "docs" / "FIELD_PACK.md")
            .read_text(encoding="utf-8")
            .split()
        )
        for phrase in (
            "offgrid field-pack update",
            "update_pack",
            "--dry-run",
            "--no-library",
            "previous pack",
            "hardlink",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, doc)

    def test_new_guides_exist_and_are_linked(self):
        for name in (
            "MODEL_PROOF.md",
            "FIELD_PACK.md",
            "COMMAND_BACKUP.md",
            "SAFETY_EVAL.md",
            "REAL_DEVICE_PROOF.md",
            "RUNTIME_UPDATE.md",
        ):
            with self.subTest(doc=name):
                self.assertTrue((REPO_ROOT / "docs" / name).is_file())
                self.assertIn(f"({name})", self.doc)
                self.assertIn(f"docs/{name}", self.readme)
        self.assertIn("REAL_DEVICE_PROOF.md", self.changelog)

    def test_followup_commands_are_documented(self):
        for command in (
            "offgrid model-proof",
            "offgrid field-pack build",
            "offgrid field-pack verify",
            "offgrid field-pack sign",
            "offgrid field-pack rollback",
            "offgrid field-pack install",
            "offgrid command-backup create",
            "offgrid command-backup inspect",
            "offgrid command-backup drill",
            "offgrid command-backup restore",
            "offgrid runtime status",
            "offgrid runtime rollback",
            "offgrid safety-eval",
            "offgrid library import",
            "offgrid library manual-search",
            "offgrid library manual-read",
            "offgrid library manual-remove",
        ):
            with self.subTest(command=command):
                self.assertIn(command, self.doc)
        for flag in ("--allow-download", "--passphrase-file", "--passphrase-env", "--yes"):
            self.assertIn(flag, self.doc)
        for command in (
            "offgrid model-proof",
            "offgrid field-pack",
            "offgrid command-backup",
            "offgrid safety-eval",
            "offgrid library import",
        ):
            with self.subTest(readme_command=command):
                self.assertIn(command, self.readme)
        self.assertIn("never accepts a passphrase as a normal argument", self.doc)
        self.assertIn("never a normal argument", self.readme_flat)

    def test_followup_features_are_covered_with_honest_limits(self):
        for phrase in (
            "My manuals",
            "pdftotext",
            "page, section, or line",
            "project",
            "field task",
            "teach-back",
            "weak answers",
            "Coding workbench",
            "before/after change",
            "hint-only",
            "not a multi-agent team or a fleet peer",
            "Security actions",
            "tighten permissions",
            "supported on POSIX and on Windows",
            "firewall guidance is text-only",
            "Safety evaluation",
            "fixed offline safety suite",
            "Read-only drone telemetry",
            "never an arm, takeoff",
            "no MAVLink frame parser",
            "Field mode",
            "call local emergency services first",
            "local speech",
            "no cloud speech fallback",
            "pauses heavy model work",
            "Model proof and fit card",
            "explicit permission",
            "unverified",
            "Live resource guard",
            "guard-events.jsonl",
            "Trusted LAN peer (off by default)",
            "allow_peer",
            "embedded model remains the default",
            "USB field packs",
            "not signed by the OffGrid release key",
            "Encrypted backup, restore, and move",
            "excludes secrets and large files",
            "not a full disk image",
            "passphrase cannot be recovered",
            "REAL_DEVICE_PROOF.md",
            "termux_real_check.sh",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase.lower(), self.doc_flat.lower())

    def test_changelog_records_the_twelve_followups(self):
        unreleased = self.changelog.split("## [Unreleased]", 1)[1].split("### Changed", 1)[0]
        flat = " ".join(unreleased.split()).lower()
        for phrase in (
            "model proof",
            "live resource guard",
            "field packs",
            "my manuals",
            "project-based learning",
            "teach-back",
            "coding workbench",
            "safety evaluation suite",
            "encrypted command center backup",
            "security actions",
            "read-only telemetry snapshot",
            "field mode",
            "trusted offgrid peer",
            "off by default",
            "real-device phone hub proof",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, flat)

    def test_new_guides_are_linked_and_not_claiming_fake_proof(self):
        self.assertIn("tests use fakes", self.doc.lower())
        self.assertIn("automated tests use fakes", self.readme_flat.lower())
        self.assertIn(
            "automated test suite uses fakes",
            self.doc_flat.lower(),
        )
        self.assertIn("do not make an imported document correct", self.doc_flat.lower())
        self.assertIn("has not had an independent security audit", self.doc_flat.lower())


if __name__ == "__main__":
    unittest.main()
