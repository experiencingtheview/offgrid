"""Legacy Mode is owner-configured, revocable, private, and never a legal will."""

import tempfile
import unittest
from pathlib import Path

from offgrid import legacy_mode as lm


class LegacyModeTests(unittest.TestCase):
    def _configure(self, workspace):
        return lm.configure(
            workspace,
            owner_name="Sam",
            trusted_contact="Pat, sister, 555-0100",
            incapacity_instructions="Call Pat first. My advance directive is with Dr. Lee.",
            data_recipient="Pat",
            backup_location="Small safe, labeled OffGrid backup",
            passphrase_location="Sealed envelope with Pat",
            include="notes,progress,stories",
            system_transfer_notes="Hand the laptop and USB backup to Pat.",
            owner_confirmed=True,
        )

    def test_owner_confirmation_is_required_and_status_stays_plain(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(lm.LegacyError):
                lm.configure(temp, owner_name="Sam", owner_confirmed=False)
            status = lm.status(temp)
            self.assertFalse(status["active"])
            self.assertIn("not configured", status["headline"].lower())
            self._configure(temp)
            status = lm.status(temp)
            self.assertTrue(status["active"])
            self.assertEqual(status["counts"]["stories"], 0)
            self.assertIn("at least one story", " ".join(status["missing"]))
            self.assertNotIn("555-0100", str(status))  # status does not leak private details
            text = "\n".join(lm.format_status(status))
            self.assertIn("STOP AND GET HELP", text)
            self.assertIn("not a will", text.lower())

    def test_story_and_transfer_need_owner_and_active(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(lm.LegacyError):
                lm.add_story(temp, "Title", "Body", owner_confirmed=True)  # not configured/active
            self._configure(temp)
            with self.assertRaises(lm.LegacyError):
                lm.add_story(temp, "Title", "Body", owner_confirmed=False)
            story = lm.add_story(temp, "The lake", "We camped by the lake in 1998.", told_on="2026-02-01", owner_confirmed=True)
            self.assertEqual(story["story"]["told_on"], "2026-02-01")
            item = lm.add_transfer_item(temp, system="Laptop", handover_to="Pat", notes="Includes backup drive", owner_confirmed=True)
            self.assertEqual(item["transfer_item"]["system"], "Laptop")
            with self.assertRaises(lm.LegacyError):
                lm.add_transfer_item(temp, system="Laptop", handover_to="Pat", owner_confirmed=False)
            status = lm.status(temp)
            self.assertEqual(status["counts"], {"transfer_items": 1, "stories": 1})
            self.assertEqual(status["missing"], [])

    def test_handover_needs_gate_and_active_but_owner_can_reopen(self):
        with tempfile.TemporaryDirectory() as temp:
            self._configure(temp)
            lm.add_story(temp, "The lake", "We camped by the lake.", owner_confirmed=True)
            with self.assertRaises(lm.LegacyError):
                lm.build_handover(temp)
            with self.assertRaises(lm.LegacyError):
                lm.export_handover(temp, Path(temp) / "out")
            handover = lm.build_handover(temp, trusted=True)
            self.assertEqual(handover["owner_name"], "Sam")
            self.assertEqual(handover["data_inheritance"]["include"], ["notes", "progress", "stories"])
            self.assertIn("No data is transferred or deleted automatically", handover["data_inheritance"]["note"])
            self.assertIn("Passwords and passphrases are not included", handover["privacy"])
            with self.assertRaises(lm.LegacyError):
                lm.build_handover(temp, owner_confirmed=False)
            self.assertEqual(lm.build_handover(temp, owner_confirmed=True)["trusted_contact"], "Pat, sister, 555-0100")
            lm.revoke(temp)
            self.assertFalse(lm.status(temp)["active"])
            with self.assertRaises(lm.LegacyError):
                lm.build_handover(temp, trusted=True)
            with self.assertRaises(lm.LegacyError):
                lm.build_handover(temp, owner_confirmed=True)
            with self.assertRaises(lm.LegacyError):
                lm.activate(temp, owner_confirmed=False)
            self.assertTrue(lm.activate(temp, owner_confirmed=True)["active"])
            self.assertEqual(lm.status(temp)["counts"]["stories"], 1)  # no story was deleted

    def test_export_is_private_new_folder_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as temp:
            self._configure(temp)
            lm.add_story(temp, "The lake", "We camped by the lake.", owner_confirmed=True)
            target = Path(temp) / "handover"
            result = lm.export_handover(temp, target, owner_confirmed=True)
            self.assertEqual(result["files"], ["HANDOVER.md", "handover.json", "stories.md", "README.txt"])
            md = (target / "HANDOVER.md").read_text(encoding="utf-8")
            self.assertIn("Legacy handover for Sam", md)
            self.assertIn("We camped by the lake.", md)
            self.assertIn("not a legal will", md)
            self.assertIn("STOP AND GET HELP", md)
            self.assertIn("No passwords are included", (target / "README.txt").read_text(encoding="utf-8"))
            with self.assertRaises(lm.LegacyError):
                lm.export_handover(temp, target, owner_confirmed=True)
            with self.assertRaises(lm.LegacyError):
                lm.export_handover(temp, Path(temp) / "handover2", trusted=False)

    def test_secrets_are_not_stored_as_fields(self):
        with tempfile.TemporaryDirectory() as temp:
            self._configure(temp)
            state_text = (Path(temp) / ".offgrid/round6/legacy_mode.json").read_text(encoding="utf-8")
            self.assertNotIn("api_key", state_text.lower())
            self.assertNotIn("password\":", state_text.lower())
            self.assertIn("passphrase_location", state_text)


if __name__ == "__main__":
    unittest.main()
