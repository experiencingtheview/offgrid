"""Accessibility pass: static markers pass and browser/keyboard limits are stated."""

import unittest

from offgrid import accessibility_check


class AccessibilityTests(unittest.TestCase):
    def test_shipped_ui_has_all_audited_accessibility_markers(self):
        report = accessibility_check.audit_accessibility(".")
        self.assertTrue(report["ok"], [item for item in report["checks"] if not item["ok"]])
        self.assertEqual(report["passed"], report["total"])
        checks = {item["id"]: item for item in report["checks"]}
        for ident in (
            "skip_link",
            "live_regions",
            "accessible_names",
            "large_text",
            "high_contrast",
            "focus_visible",
            "alert_explainer_keys",
            "plain_summary",
        ):
            self.assertIn(ident, checks)
            self.assertTrue(checks[ident]["ok"], ident)

    def test_report_is_honest_about_what_was_not_tested(self):
        report = accessibility_check.audit_accessibility(".")
        joined = " ".join(report["not_verified"]).lower()
        self.assertIn("not run", joined)
        self.assertIn("keyboard", joined)
        self.assertIn("screen reader", joined)
        self.assertIn("browser", joined)
        text = "\n".join(accessibility_check.format_audit(report))
        self.assertIn("Manual keyboard-only check", text)
        self.assertIn("NOT verified here", text)
        self.assertIn("Skip to controls", text)

    def test_manual_checklist_covers_key_flows(self):
        steps = " ".join(accessibility_check.MANUAL_KEYBOARD_STEPS).lower()
        for word in ("skip", "tab", "alert", "settings", "large text", "high contrast", "lock"):
            self.assertIn(word, steps)


if __name__ == "__main__":
    unittest.main()
