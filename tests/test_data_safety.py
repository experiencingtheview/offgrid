"""Guided backup, restore drill, and signed-pack verdicts are plain and honest."""

import tempfile
import unittest
from pathlib import Path

from offgrid import data_safety, field_pack

PASSPHRASE = "correct horse battery staple"


def _workspace(root: Path) -> Path:
    (root / "notes").mkdir(parents=True, exist_ok=True)
    (root / "notes" / "plan.txt").write_text("water first\n", encoding="utf-8")
    (root / "offgrid-library" / "manuals").mkdir(parents=True, exist_ok=True)
    (root / "offgrid-library" / "manuals" / "rv.md").write_text("# RV manual\n", encoding="utf-8")
    return root


class BackupFlowTests(unittest.TestCase):
    def test_backup_then_drill_reports_safe(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = _workspace(Path(temp) / "work")
            backup = Path(temp) / "backup.ogcb"
            verdict = data_safety.create_safe_backup(workspace, backup, PASSPHRASE)
            self.assertEqual(verdict["verdict"], "safe")
            self.assertIn("safe", verdict["headline"].lower())
            self.assertTrue(backup.is_file())
            self.assertTrue(verdict.get("drill", {}).get("ok"))
            text = "\n".join(data_safety.format_verdict(verdict))
            self.assertIn("Next step:", text)

    def test_wrong_passphrase_is_not_safe_with_next_step(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = _workspace(Path(temp) / "work")
            backup = Path(temp) / "backup.ogcb"
            data_safety.create_safe_backup(workspace, backup, PASSPHRASE)
            verdict = data_safety.run_drill(backup, "wrong passphrase here")
            self.assertEqual(verdict["verdict"], "not_safe")
            self.assertNotIn("your data is safe", verdict["headline"].lower())
            self.assertTrue(verdict["next_step"])
            self.assertIn("not", verdict["headline"].lower())

    def test_missing_backup_is_not_safe(self):
        with tempfile.TemporaryDirectory() as temp:
            verdict = data_safety.run_drill(Path(temp) / "missing.ogcb", PASSPHRASE)
            self.assertEqual(verdict["verdict"], "not_safe")
            self.assertTrue(verdict["next_step"])

    def test_unsigned_pack_is_not_safe_and_signed_trusted_pack_is_safe(self):
        with tempfile.TemporaryDirectory() as temp:
            temp_path = Path(temp)
            workspace = _workspace(temp_path / "work")
            key_path = temp_path / "pack-signing.key"
            key = field_pack.generate_signing_key(key_path)
            pack = temp_path / "pack.zip"
            from offgrid import content_packs

            content_packs.build_content_pack(
                "survival",
                pack,
                workspace=workspace,
                signing_key=str(key_path),
                include_manuals=True,
            )
            unsafe = data_safety.check_pack(pack)
            self.assertEqual(unsafe["verdict"], "not_safe")
            self.assertIn("not trusted", unsafe["detail"])
            trusted = {key.key_id: key.public_key}
            safe = data_safety.check_pack(pack, trusted_keys=trusted, require_signature=True)
            self.assertEqual(safe["verdict"], "safe")
            self.assertTrue(safe["provenance"]["signature_status"])
            self.assertEqual(safe["provenance"]["signature_key_id"], key.key_id)


if __name__ == "__main__":
    unittest.main()
