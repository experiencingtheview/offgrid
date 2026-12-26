"""Regression checks for Windows permission docs and dead ACL helpers."""

from __future__ import annotations

import unittest
from pathlib import Path

from offgrid import private

REPO_ROOT = Path(__file__).resolve().parents[1]


class WindowsPermissionDocsTests(unittest.TestCase):
    def test_private_code_uses_windows_security_apis_without_dead_icacls_helpers(self) -> None:
        source = (REPO_ROOT / "offgrid" / "private.py").read_text(encoding="utf-8")
        doc = private.__doc__ or ""
        self.assertIn("Windows security APIs", doc)
        self.assertIn("GetNamedSecurityInfoW", doc)
        self.assertIn("SetNamedSecurityInfoW", doc)
        self.assertNotIn("icacls", source.lower())
        self.assertNotIn("_read_windows_sddl", source)
        self.assertNotIn("_sddl_from_save_text", source)
        self.assertFalse(hasattr(private, "_read_windows_sddl"))
        self.assertFalse(hasattr(private, "_sddl_from_save_text"))

    def test_security_guide_names_windows_security_apis_not_icacls(self) -> None:
        doc = (REPO_ROOT / "SECURITY.md").read_text(encoding="utf-8")
        flat = " ".join(doc.split())
        self.assertIn("On Windows, `.offgrid` state folders get an owner-only DACL through Windows security APIs", flat)
        self.assertNotIn("icacls", flat.lower())
        self.assertNotIn("DACL through `icacls`", flat)

    def test_troubleshooting_labels_icacls_as_manual_recovery_only(self) -> None:
        doc = (REPO_ROOT / "docs" / "TROUBLESHOOTING.md").read_text(encoding="utf-8")
        section = doc.split("## The local state directory has unexpected permissions", 1)[1]
        section = section.split("\n## ", 1)[0]
        flat = " ".join(section.split())
        self.assertIn(
            "OffGrid hardens `.offgrid` with an owner-only DACL through Windows security APIs",
            flat,
        )
        self.assertIn("These are manual recovery steps only. OffGrid does not run `icacls`.", flat)
        self.assertNotIn("OffGrid hardens `.offgrid` with an owner-only DACL through `icacls`", flat)
        before_manual = section.split("manual recovery steps", 1)[0]
        self.assertNotIn("icacls", before_manual.lower())
        after_manual = section.split("manual recovery steps", 1)[1]
        self.assertIn("icacls .offgrid /reset", after_manual)

    def test_control_center_guide_agrees_with_windows_api_support(self) -> None:
        doc = (REPO_ROOT / "docs" / "CONTROL_CENTER.md").read_text(encoding="utf-8")
        flat = " ".join(doc.split())
        self.assertIn("On Windows it uses Windows security APIs to keep only your account", flat)
        self.assertIn("uses Windows security APIs to keep only your account", flat)
        self.assertNotIn("uses `icacls`", flat)


if __name__ == "__main__":
    unittest.main()
