"""Documentation and packaging checks for the laptop Command Center."""

import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


class ControlCenterDocsTests(unittest.TestCase):
    def setUp(self):
        self.doc = (REPO_ROOT / "docs" / "CONTROL_CENTER.md").read_text(encoding="utf-8")
        self.backup_doc = (REPO_ROOT / "docs" / "COMMAND_BACKUP.md").read_text(
            encoding="utf-8"
        )
        self.readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")

    def test_control_center_guide_exists_and_covers_sections(self):
        self.assertGreater(len(self.doc), 3000)
        for phrase in (
            "OffGrid Command Center",
            "No Ollama",
            "on demand",
            "First start and system limits",
            "RAM",
            "disk",
            "CPU threads",
            "VRAM",
            "system limits",
            "Learn: the interactive academy",
            "Topics are not\nlimited",
            "local AI",
            "offline lesson",
            "multiple choice",
            "true or\nfalse",
            "fill in the blank",
            "put the steps in order",
            "scenario choice",
            "reflection",
            "teach-back",
            "field task",
            "project",
            "XP",
            "streaks",
            "spaced review",
            "explicit confirmation",
            "Security &amp; Drone Center",
            "weapons",
            "explosives",
            "poisons",
            "dry-run",
            "geofence",
            "Library",
            "My manuals",
            "Coding",
            "Coding workbench",
            "Field mode",
            "Security actions",
            "Safety evaluation",
            "Read-only drone telemetry",
            "Field packs",
            "Encrypted backup, restore, and move",
            "CLI commands",
            "System &amp; Model",
            "Model proof and fit card",
            "Live resource guard",
            "Trusted LAN peer (off by default)",
            "loopback",
            "same-origin",
            "not a guarantee",
            ".offgrid/command-center/profile.json",
            ".offgrid/command-center/learning.json",
            ".offgrid/command-center/security-events.json",
            ".offgrid/command-center/drones.json",
            ".offgrid/command-center/model-proof.json",
            ".offgrid/command-center/guard-events.jsonl",
            ".offgrid/command-center/peer-settings.json",
            ".offgrid/command-center/coding-workbench.json",
            ".offgrid/command-center/security-actions.jsonl",
            "REAL_DEVICE_PROOF.md",
            "Troubleshooting",
            "Limits, honestly",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase.lower(), self.doc.lower())
        for command in ("offgrid command", "--port", "--host", "python3 -m offgrid command"):
            self.assertIn(command, self.doc)

    def test_guide_is_linked_from_readme_and_changelog(self):
        self.assertIn("docs/CONTROL_CENTER.md", self.readme)
        self.assertIn("Command Center", self.readme)
        self.assertIn("offgrid command", self.readme)
        self.assertIn("Command Center", self.changelog)
        self.assertIn("docs/CONTROL_CENTER.md", self.changelog)
        unreleased = self.changelog.split("## [Unreleased]", 1)[1]
        self.assertIn("Command Center", unreleased.split("### Changed", 1)[0])

    def test_packaging_includes_control_assets_and_docs(self):
        self.assertIn('"web/control/*"', self.pyproject)
        self.assertIn('"docs/CONTROL_CENTER.md"', self.pyproject)
        for name in ("index.html", "control.css", "control.js"):
            self.assertTrue((REPO_ROOT / "offgrid" / "web" / "control" / name).is_file())
        portable = (REPO_ROOT / "offgrid" / "portable.py").read_text(encoding="utf-8")
        self.assertIn('"docs/CONTROL_CENTER.md"', portable)
        self.assertIn("offgrid command", portable)
        bundle = (REPO_ROOT / "offgrid" / "_bundle.py").read_text(encoding="utf-8")
        self.assertIn('"docs/CONTROL_CENTER.md"', bundle)
        fullbundle = (REPO_ROOT / "offgrid" / "fullbundle.py").read_text(encoding="utf-8")
        self.assertIn('"CONTROL_CENTER.md"', fullbundle)
        tests_yml = (REPO_ROOT / ".github" / "workflows" / "tests.yml").read_text(
            encoding="utf-8"
        )
        release_yml = (REPO_ROOT / ".github" / "workflows" / "release.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("docs/CONTROL_CENTER.md", tests_yml)
        self.assertIn("CONTROL_CENTER.md", release_yml)

    def test_guide_is_honest_about_coding_hub_and_state_recovery(self):
        flat = " ".join(self.doc.split())
        flat_lower = flat.lower()
        coding = flat.split("### Coding", 1)[1].split("### Field mode", 1)[0]
        coding_lower = coding.lower()
        self.assertIn("before/after", coding_lower)
        self.assertIn("apply", coding_lower)
        self.assertIn("reject", coding_lower)
        self.assertIn("undo", coding_lower)
        self.assertIn("hint-only", coding_lower)
        self.assertIn("explicit confirmation", coding_lower)
        self.assertIn("legacy one-shot coding helper", coding_lower)
        self.assertIn("not a multi-agent team or a fleet peer", coding_lower)
        self.assertNotIn("local team", coding_lower)
        hub = flat.split("### Hub", 1)[1].split("### Security &amp; Drone Center", 1)[0]
        self.assertNotIn("Studio address", hub)
        self.assertIn("does not embed Studio", hub)
        self.assertNotIn("clear the log after confirmation", flat_lower)
        self.assertIn("does not edit files on its own", flat_lower)
        self.assertIn(".corrupt", flat)
        self.assertIn("reports an error instead of being replaced", flat)
        self.assertIn("checks same-origin requests", flat)

    def test_follow_up_features_and_smoke_script_are_documented(self):
        for phrase in (
            "saved threads",
            "shareable local links",
            "global local search",
            "resume card",
            "skip link",
            "topic progress",
            "weak spot fixed",
            "review planner",
            "practice drills",
            "cancel stops waiting",
            "custom topics can be edited",
            "print field",
            "read-only local voice label",
            "large text",
            "notes manager",
            "batch manual import",
            "last activity",
            "guard-event filter",
            "file tree",
            "unified diff",
            "mission report",
            "remove model",
            "last successful",
            "security report",
            "control_followups_smoke.py",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase.lower(), self.doc.lower())
        for endpoint in (
            "/api/chat/threads",
            "/api/search",
            "/api/learning/practice",
            "/api/learning/topic/update",
            "/api/library/notes/delete",
            "/api/library/manuals/import-batch",
            "/api/coding/rename",
            "/api/coding/delete",
            "/api/model/remove",
            "/api/system",
        ):
            with self.subTest(endpoint=endpoint):
                self.assertIn(endpoint, self.doc)
        self.assertTrue((REPO_ROOT / "scripts" / "control_followups_smoke.py").is_file())
        self.assertIn("control_followups_smoke.py", self.changelog)
        self.assertIn("scripts/control_followups_smoke.py", self.readme)

    def test_loopback_local_endpoint_mode_is_documented(self):
        self.assertIn("Loopback local-model endpoint (off by default, external)", self.doc)
        for phrase in (
            "`local_endpoint_enabled`, `local_endpoint_url` and `local_endpoint_model`",
            "127.0.0.1",
            "localhost",
            "::1",
            "ending in `/v1`",
            "resolved once to loopback addresses only and the connection is pinned",
            "proxies and redirects are disabled",
            "takes priority over the embedded model and the trusted LAN peer",
            "does not fall back to the embedded model, a LAN peer or a",
            "cloud service if the endpoint is down",
            "never adds an `Authorization` header",
            "does not start, stop, download or guard the external server",
            "embedded model proof and the live resource guard do not cover this endpoint",
            "local_endpoint",
            "muse-glimmer-1.5",
            "POST /api/model/local-endpoint/check",
            "GET /v1/models",
            "never loads a model",
            "OLLAMA_HOST=127.0.0.1:11434 ollama serve",
            "$env:OLLAMA_HOST=\"127.0.0.1:11434\"; ollama serve",
            "chat card header and the model pill show the active route",
            "included in encrypted backups and restore",
            "offgrid command --check-loopback",
            "Use this endpoint",
            "Show models",
            "Chat route",
            "local activity log",
            "including LAN peer route changes",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, " ".join(self.doc.split()))

    def test_backup_guide_documents_loopback_endpoint_settings(self):
        flat = " ".join(self.backup_doc.split())
        for phrase in (
            "peer-settings.json",
            "local_endpoint_enabled",
            "local_endpoint_url",
            "local_endpoint_model",
            "included in every backup and restored with the rest of Command Center state",
            "hold no API key or password",
            "The external model server and its models are not in the backup",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, flat)

    def test_tighten_permissions_docs_match_windows_support(self):
        flat = " ".join(self.doc.split())
        self.assertIn("On Windows it uses Windows security APIs to keep only your account", flat)
        self.assertIn("saves the previous owner and access control list for undo", flat)
        self.assertNotIn("uses `icacls`", flat)
        self.assertIn(
            "tighten private file permissions (POSIX modes or Windows ACLs)", flat
        )
        self.assertNotIn("On Windows the action reports that it is not supported", flat)
        self.assertNotIn("tighten private file permissions (POSIX only)", flat)

    def test_fleet_doctor_command_syntax_is_correct_everywhere(self):
        owned = {
            "docs/CONTROL_CENTER.md": self.doc,
            "docs/TERMUX_FEATURES.md": (
                REPO_ROOT / "docs" / "TERMUX_FEATURES.md"
            ).read_text(encoding="utf-8"),
            "docs/TERMUX_HUB.md": (REPO_ROOT / "docs" / "TERMUX_HUB.md").read_text(
                encoding="utf-8"
            ),
            "CHANGELOG.md": self.changelog,
            "README.md": self.readme,
        }
        for name, text in owned.items():
            with self.subTest(file=name):
                self.assertNotIn("--fleet fleet doctor", text)
                self.assertNotIn("fleet doctor --fleet", text)
        self.assertIn("offgrid fleet --fleet doctor", owned["docs/TERMUX_FEATURES.md"])
        self.assertIn("offgrid fleet --fleet doctor", owned["docs/TERMUX_HUB.md"])
        self.assertIn("offgrid fleet --fleet doctor", owned["CHANGELOG.md"])


if __name__ == "__main__":
    unittest.main()
