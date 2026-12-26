"""Regression guards for the repair that restored main work after C's import.

C's first commit on main (b2d3f6b) imported a stale cloud baseline. It deleted
or reverted main work from 58083d8 while it added the Learning Center. These
tests fail if a later merge drops a restored file, loses the integration log,
drops the peer-settings wiring or launcher line endings, or drops the Learning
Center content.
"""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

from offgrid import (
    control_center,
    control_local_model,
    control_peer_settings,
    learning_content,
    learning_curriculum,
    local_endpoint,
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

    def test_pr29_fixes_are_kept(self) -> None:
        self.assertEqual(local_endpoint.MAX_LISTED_MODELS, 200)
        self.assertTrue(callable(local_endpoint._model_suggestions))
        self.assertEqual(control_local_model._CONFIG_ERROR_CACHE_LIMIT, 32)


class LearningContentRetainedTests(unittest.TestCase):
    def test_learning_center_content_is_retained(self) -> None:
        topics = learning_content.STARTER_TOPICS
        self.assertGreaterEqual(len(topics), 100)
        self.assertGreaterEqual(len(learning_content.domains_summary()), 20)
        self.assertTrue(any(topic.get("study_guide") for topic in topics))
        ladders = learning_curriculum.ladder_for_topics(topics)
        self.assertGreaterEqual(len(ladders), 10)
        survival = learning_content.topic_by_id("survival-priorities")
        self.assertIsNotNone(survival)
        self.assertTrue(survival.get("study_guide"))


if __name__ == "__main__":
    unittest.main()
