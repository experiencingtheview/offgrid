"""Regression guards for the repair that restored main work after C's import.

C's first commit on main (b2d3f6b) imported a stale cloud baseline. It deleted
or reverted main work from 58083d8 while it added the Learning Center. These
tests fail if a later merge drops a restored file, loses the integration log,
or drops the Learning Center content.
"""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

from offgrid import (
    control_center,
    control_peer_settings,
    learning_content,
    learning_curriculum,
)

ROOT = Path(__file__).resolve().parents[1]
MACOS_RUNTIME_CHECK = "macOS runtime, backup, field pack and security tests"


def _load_ruleset_module():
    spec = importlib.util.spec_from_file_location(
        "offgrid_repair_apply_tests_ruleset",
        ROOT / "scripts" / "apply_tests_ruleset.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RestoredMainWorkTests(unittest.TestCase):
    def test_restored_paths_exist(self) -> None:
        for relative in (
            "docs/INTEGRATION.md",
            "offgrid/control_peer_settings.py",
            "offgrid/web/control/control-local.js",
        ):
            with self.subTest(path=relative):
                path = ROOT / relative
                self.assertTrue(path.is_file(), relative)
                self.assertGreater(path.stat().st_size, 0)

    def test_integration_queue_doc_is_restored(self) -> None:
        text = (ROOT / "docs" / "INTEGRATION.md").read_text(encoding="utf-8")
        for phrase in (
            "Incoming export queue — B, C, D, E (Dec 22 checkpoint)",
            "Repair prepared locally (Dec 23)",
            "base 8054589",
            "PR #29 merged at `8054589`",
            "Step 0 — repair main",
            "integrate/repair-main",
            "**B — CI fix",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_control_center_uses_peer_settings_module(self) -> None:
        self.assertIs(
            control_center.clean_peer_settings,
            control_peer_settings.clean_peer_settings,
        )
        self.assertIs(
            control_center.load_peer_settings,
            control_peer_settings.load_peer_settings,
        )
        self.assertIs(
            control_center.save_peer_settings,
            control_peer_settings.save_peer_settings,
        )
        self.assertIs(
            control_center.PeerSettingsError,
            control_peer_settings.PeerSettingsError,
        )

    def test_control_page_loads_control_local_script(self) -> None:
        html = (ROOT / "offgrid" / "web" / "control" / "index.html").read_text(
            encoding="utf-8"
        )
        self.assertIn('<script src="./control-local.js" defer></script>', html)
        script = (
            ROOT / "offgrid" / "web" / "control" / "control-local.js"
        ).read_text(encoding="utf-8")
        for symbol in (
            "checkLocalEndpoint",
            "toggleLocalEndpointModels",
            "useLocalEndpoint",
        ):
            with self.subTest(symbol=symbol):
                self.assertIn(symbol, script)

    def test_windows_launchers_keep_crlf_line_endings(self) -> None:
        for relative in (
            "OffGrid.bat",
            "launch/offgrid.bat",
            "scripts/windows_diagnostics.bat",
        ):
            with self.subTest(path=relative):
                data = (ROOT / relative).read_bytes()
                self.assertIn(b"\r\n", data)
                self.assertNotIn(b"\n", data.replace(b"\r\n", b""))

    def test_ruleset_lists_macos_runtime_job_again(self) -> None:
        module = _load_ruleset_module()
        self.assertIn(MACOS_RUNTIME_CHECK, module.REQUIRED_CHECKS)
        workflow = (ROOT / ".github" / "workflows" / "tests.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("name: " + MACOS_RUNTIME_CHECK, workflow)

    def test_pr29_fixes_are_kept(self) -> None:
        from offgrid import control_local_model, local_endpoint

        self.assertEqual(getattr(local_endpoint, "MAX_LISTED_MODELS", None), 200)
        self.assertTrue(callable(getattr(local_endpoint, "_model_suggestions", None)))
        self.assertEqual(
            getattr(control_local_model, "_CONFIG_ERROR_CACHE_LIMIT", None), 32
        )
        studio_source = (ROOT / "offgrid" / "studio.py").read_text(encoding="utf-8")
        self.assertIn("_drain_unread_body", studio_source)
        self.assertIn("_offgrid_body_read", studio_source)
        studio_tests = (ROOT / "tests" / "test_studio.py").read_text(encoding="utf-8")
        self.assertIn(
            "test_rejected_request_on_reused_connection_drains_body", studio_tests
        )
        endpoint_tests = (ROOT / "tests" / "test_control_local_endpoint.py").read_text(
            encoding="utf-8"
        )
        for name in (
            "test_check_endpoint_bounds_listed_model_count",
            "test_config_error_cache_is_bounded_and_drops_expired_entries",
            "test_check_endpoint_filters_unsafe_and_oversized_model_names",
        ):
            self.assertIn(name, endpoint_tests)
        followup_tests = (ROOT / "tests" / "test_control_followups_round2.py").read_text(
            encoding="utf-8"
        )
        for marker in ("PRIVATE-INCIDENT-TITLE", "PRIVATE-INCIDENT-DETAIL", "alice"):
            self.assertIn(marker, followup_tests)
        fullbundle_tests = (
            ROOT / "tests" / "test_reproducible_fullbundle.py"
        ).read_text(encoding="utf-8")
        self.assertIn(
            "test_url_pinned_python_still_runs_the_health_check", fullbundle_tests
        )


class LearningContentRetainedTests(unittest.TestCase):
    def test_learning_center_content_and_docs_are_retained(self) -> None:
        topics = learning_content.STARTER_TOPICS
        self.assertGreaterEqual(len(topics), 100)
        self.assertGreaterEqual(len(learning_content.domains_summary()), 20)
        self.assertTrue(any(topic.get("study_guide") for topic in topics))
        ladders = learning_curriculum.ladder_for_topics(topics)
        self.assertGreaterEqual(len(ladders), 10)
        doc = (ROOT / "docs" / "LEARNING_CENTER.md").read_text(encoding="utf-8")
        self.assertIn("OffGrid Learning Center", doc)
        survival = learning_content.topic_by_id("survival-priorities")
        self.assertIsNotNone(survival)
        self.assertTrue(survival.get("study_guide"))


if __name__ == "__main__":
    unittest.main()
