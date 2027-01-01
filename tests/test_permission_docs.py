"""Regression checks for Windows permission docs and ACL code alignment."""

from __future__ import annotations

import unittest
from pathlib import Path

from offgrid import private

REPO_ROOT = Path(__file__).resolve().parents[1]


class WindowsPermissionDocsTests(unittest.TestCase):
    def test_private_code_uses_windows_security_apis_for_owner_only_acls(self) -> None:
        source = (REPO_ROOT / "offgrid" / "private.py").read_text(encoding="utf-8")
        doc = private.__doc__ or ""
        self.assertIn("Windows security APIs", doc)
        self.assertIn("GetNamedSecurityInfoW", doc)
        self.assertIn("SetNamedSecurityInfoW", doc)
        self.assertIn("def _set_windows_owner_only_acl", source)
        self.assertIn("def _windows_owner_only_sddl", source)
        self.assertIn("def _align_windows_token_owner", source)
        self.assertIn("def _windows_acl_read", source)
        self.assertIn("_windows_acl_read(path)", source)
        self.assertIn("SetNamedSecurityInfoW", source)
        self.assertIn("GetNamedSecurityInfoW", source)
        self.assertNotIn("icacls.exe", source.lower())
        self.assertNotIn("_read_windows_sddl", source)
        self.assertNotIn("_sddl_from_save_text", source)
        self.assertFalse(hasattr(private, "_read_windows_sddl"))
        self.assertFalse(hasattr(private, "_sddl_from_save_text"))

    def test_security_guide_names_windows_security_apis(self) -> None:
        doc = (REPO_ROOT / "SECURITY.md").read_text(encoding="utf-8")
        flat = " ".join(doc.split())
        self.assertIn(
            "On Windows, `.offgrid` state folders get an owner-only DACL rebuilt "
            "with the Windows security APIs (`GetNamedSecurityInfoW` and "
            "`SetNamedSecurityInfoW`)",
            flat,
        )
        self.assertNotIn("icacls", flat.lower())
        self.assertNotIn("DACL through `icacls`", flat)

    def test_troubleshooting_keeps_manual_steps_after_windows_api_note(self) -> None:
        doc = (REPO_ROOT / "docs" / "TROUBLESHOOTING.md").read_text(encoding="utf-8")
        section = doc.split("## The local state directory has unexpected permissions", 1)[1]
        section = section.split("\n## ", 1)[0]
        flat = " ".join(section.split())
        self.assertIn(
            "OffGrid rebuilds `.offgrid` with a protected owner-only DACL through "
            "the Windows security APIs (`GetNamedSecurityInfoW` and "
            "`SetNamedSecurityInfoW`)",
            flat,
        )
        self.assertIn("These are manual recovery steps only", flat)
        self.assertNotIn("DACL through `icacls`", flat)
        manual = section.split("manual recovery steps", 1)[1]
        self.assertIn("Properties", manual)
        self.assertIn("disable inheritance", manual)

    def test_control_center_guide_agrees_with_windows_api_support(self) -> None:
        doc = (REPO_ROOT / "docs" / "CONTROL_CENTER.md").read_text(encoding="utf-8")
        flat = " ".join(doc.split())
        self.assertIn("On Windows it uses Windows security APIs to keep only your account", flat)
        self.assertIn("uses Windows security APIs to keep only your account", flat)
        self.assertNotIn("uses `icacls`", flat)


if __name__ == "__main__":
    unittest.main()
