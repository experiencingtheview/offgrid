"""Content packs are signed field packs with read-only lessons and recorded provenance."""

import tempfile
import unittest
import zipfile
from pathlib import Path

from offgrid import content_packs, field_pack


class ContentPackTests(unittest.TestCase):
    def test_three_topic_packs_are_available(self):
        rows = content_packs.list_content_packs()
        topics = {row["topic"] for row in rows}
        self.assertEqual(topics, {"survival", "rv", "radio"})
        with self.assertRaises(content_packs.ContentPackError):
            content_packs.build_content_pack("cooking", "/tmp/nope.zip")

    def test_unsigned_pack_builds_with_lessons_and_provenance(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "radio.zip"
            result = content_packs.build_content_pack(
                "radio", out, workspace=Path(temp), include_manuals=False
            )
            self.assertTrue(result["ok"])
            self.assertFalse(result["signed"])
            self.assertEqual(result["topic"], "radio")
            self.assertEqual(result["provenance"]["topic"], "radio")
            self.assertEqual(
                result["provenance"]["content_source"], "OffGrid Learning Center (read-only)"
            )
            self.assertIn("radio-basics", result["lessons"])
            with zipfile.ZipFile(out) as archive:
                names = archive.namelist()
                self.assertTrue(any(name.endswith("content/radio/PROVENANCE.md") for name in names))
                self.assertTrue(any(name.endswith("content/radio/radio-basics.md") for name in names))
                self.assertTrue(any(name.endswith("README.txt") for name in names))
                self.assertTrue(any(name.endswith("field-pack.json") for name in names))

            report = content_packs.verify_content_pack(out)
            self.assertEqual(report["signature_status"], "unsigned")

    def test_signed_pack_verifies_with_trusted_key(self):
        with tempfile.TemporaryDirectory() as temp:
            temp_path = Path(temp)
            key_path = temp_path / "key.pem"
            key = field_pack.generate_signing_key(key_path)
            out = temp_path / "survival.zip"
            result = content_packs.build_content_pack(
                "survival",
                out,
                workspace=temp_path,
                signing_key=str(key_path),
                include_manuals=False,
            )
            self.assertTrue(result["signed"])
            self.assertEqual(result["signature_key_id"], key.key_id)
            self.assertEqual(result["provenance"]["signature_key_id"], key.key_id)
            report = content_packs.verify_content_pack(
                out, trusted_keys={key.key_id: key.public_key}, require_signature=True
            )
            self.assertEqual(report["signature_status"], "trusted")
            self.assertTrue(report["signature_trusted"])

    def test_existing_output_needs_force(self):
        with tempfile.TemporaryDirectory() as temp:
            temp_path = Path(temp)
            out = temp_path / "rv.zip"
            content_packs.build_content_pack("rv", out, workspace=temp_path, include_manuals=False)
            with self.assertRaises((field_pack.FieldPackError, OSError, ValueError)):
                content_packs.build_content_pack("rv", out, workspace=temp_path, include_manuals=False)
            again = content_packs.build_content_pack(
                "rv", out, workspace=temp_path, include_manuals=False, force=True
            )
            self.assertTrue(again["ok"])


if __name__ == "__main__":
    unittest.main()
