"""Tests for the encrypted on-device medical vault (offgrid.field_medical)."""

from __future__ import annotations

import argparse
import io
import json
import os
import stat
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from offgrid import field_medical, field_log
from offgrid.field_medical import MedicalError, MedicalRefusal

PASSPHRASE = "correct horse battery staple"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="offgrid medical")
    field_medical.add_arguments(parser)
    return parser


class MedicalVaultTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _vault(self) -> None:
        field_medical.create_vault(self.root, PASSPHRASE, consent=True, owner_name="Alex Owner")

    def test_init_needs_explicit_consent_and_refuses_overwrite(self) -> None:
        with self.assertRaises(MedicalRefusal):
            field_medical.create_vault(self.root, PASSPHRASE, consent=False)
        self.assertFalse(field_medical.status(self.root)["exists"])
        result = field_medical.create_vault(self.root, PASSPHRASE, consent=True)
        self.assertTrue(result["created"])
        self.assertIn("encrypted at rest only", result["limits"])
        with self.assertRaises(MedicalRefusal):
            field_medical.create_vault(self.root, PASSPHRASE, consent=True)
        with self.assertRaises(MedicalError):
            field_medical.create_vault(Path(self.temp.name) / "other", "short", consent=True)

    def test_roundtrip_all_sections_and_directive(self) -> None:
        self._vault()
        med = field_medical.add_medication(
            self.root, PASSPHRASE, "Metformin", dose="500 mg", schedule="morning", notes="with food"
        )
        allergy = field_medical.add_allergy(
            self.root, PASSPHRASE, "Penicillin", reaction="rash"
        )
        condition = field_medical.add_condition(
            self.root, PASSPHRASE, "Asthma", notes="inhaler in bag"
        )
        contact = field_medical.add_contact(
            self.root, PASSPHRASE, "Maria", relationship="sister", phone="555-0100"
        )
        field_medical.set_directive(self.root, PASSPHRASE, "No tube feeding.")
        vault = field_medical.unlock(self.root, PASSPHRASE)
        self.assertEqual(vault["owner_name"], "Alex Owner")
        self.assertEqual([row["id"] for row in vault["medications"]], [med["id"]])
        self.assertEqual(vault["allergies"][0]["substance"], "Penicillin")
        self.assertEqual(vault["conditions"][0]["name"], "Asthma")
        self.assertEqual(vault["contacts"][0]["phone"], "555-0100")
        self.assertEqual(vault["directive"], "No tube feeding.")
        self.assertTrue(allergy["id"] and condition["id"] and contact["id"])
        text = field_medical.summary_text(vault)
        self.assertIn("Metformin", text)
        self.assertIn("No tube feeding.", text)
        self.assertIn(field_medical.DISCLAIMER, text)
        # A second write re-encrypts with a fresh salt and keeps earlier entries.
        second = field_medical.add_medication(self.root, PASSPHRASE, "Water pill")
        vault = field_medical.unlock(self.root, PASSPHRASE)
        self.assertEqual([row["name"] for row in vault["medications"]], ["Metformin", "Water pill"])
        self.assertNotEqual(med["id"], second["id"])

    def test_wrong_passphrase_and_tamper_are_refused(self) -> None:
        self._vault()
        field_medical.add_medication(self.root, PASSPHRASE, "Metformin")
        with self.assertRaises(MedicalRefusal) as ctx:
            field_medical.unlock(self.root, "wrong passphrase here")
        self.assertNotIn("wrong passphrase here", str(ctx.exception))
        path = field_medical.vault_path(self.root)
        raw = bytearray(path.read_bytes())
        raw[-1] ^= 0x01
        path.write_bytes(bytes(raw))
        with self.assertRaises(MedicalRefusal):
            field_medical.unlock(self.root, PASSPHRASE)

    def test_vault_file_has_no_plaintext_medical_values(self) -> None:
        self._vault()
        field_medical.add_medication(self.root, PASSPHRASE, "UniqueMedName123", dose="7 mg")
        field_medical.add_allergy(self.root, PASSPHRASE, "UniqueAllergy456", reaction="hives")
        field_medical.add_contact(self.root, PASSPHRASE, "UniqueContact789", phone="555-9999")
        field_medical.set_directive(self.root, PASSPHRASE, "UniqueDirectiveText")
        raw = field_medical.vault_path(self.root).read_bytes()
        self.assertTrue(raw.startswith(field_medical.MAGIC))
        for secret in (
            b"UniqueMedName123",
            b"UniqueAllergy456",
            b"UniqueContact789",
            b"555-9999",
            b"UniqueDirectiveText",
            b"Alex Owner",
            PASSPHRASE.encode("utf-8"),
        ):
            self.assertNotIn(secret, raw)
        if os.name == "posix":
            mode = stat.S_IMODE(field_medical.vault_path(self.root).stat().st_mode)
            self.assertEqual(mode, 0o600)
        # No stray plaintext temp files are left behind.
        leftovers = [p.name for p in (self.root / ".offgrid" / "field").iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])

    def test_status_needs_no_passphrase(self) -> None:
        self.assertFalse(field_medical.status(self.root)["exists"])
        self._vault()
        data = field_medical.status(self.root)
        self.assertTrue(data["exists"])
        self.assertTrue(data["locked"])
        self.assertTrue(data["safe_path"])

    def test_share_requires_confirm_and_only_selected_sections(self) -> None:
        self._vault()
        field_medical.add_medication(self.root, PASSPHRASE, "Metformin", dose="500 mg")
        field_medical.add_allergy(self.root, PASSPHRASE, "Penicillin", reaction="rash")
        field_medical.add_condition(self.root, PASSPHRASE, "Asthma")
        field_medical.add_contact(self.root, PASSPHRASE, "Maria", phone="555-0100")
        field_medical.set_directive(self.root, PASSPHRASE, "No tube feeding.")
        with self.assertRaises(MedicalRefusal):
            field_medical.share_qr(self.root, PASSPHRASE, "medications", confirm=False)
        result = field_medical.share_qr(
            self.root,
            PASSPHRASE,
            "medications,allergies",
            owner_name="Alex",
            note="Please call my sister.",
            confirm=True,
        )
        payload = result["payload"]
        self.assertIn("MEDICAL SUMMARY SHARED BY OWNER", payload)
        self.assertIn("Owner: Alex", payload)
        self.assertIn("Metformin", payload)
        self.assertIn("Penicillin", payload)
        self.assertIn("Please call my sister.", payload)
        self.assertIn(field_medical.DISCLAIMER, payload)
        self.assertNotIn("Asthma", payload)
        self.assertNotIn("Maria", payload)
        self.assertNotIn("555-0100", payload)
        self.assertNotIn("No tube feeding.", payload)
        self.assertEqual(result["sections"], ["medications", "allergies"])
        self.assertTrue(result["svg"].startswith("<svg"))
        self.assertIn("aria-label=\"Medical summary QR code\"", result["svg"])
        # No plaintext summary file is written automatically.
        files = [p for p in self.root.rglob("*") if p.is_file()]
        names = {p.name for p in files}
        self.assertIn("medical.vault", names)
        for path in files:
            if path.name == "medical.vault":
                continue
            self.assertNotIn("Metformin", path.read_text(encoding="utf-8", errors="ignore"))

    def test_share_rejects_unknown_section_and_long_payload(self) -> None:
        self._vault()
        field_medical.add_medication(self.root, PASSPHRASE, "Metformin")
        with self.assertRaises(MedicalError):
            field_medical.share_qr(self.root, PASSPHRASE, "medications,secrets", confirm=True)
        big_vault = field_medical.unlock(self.root, PASSPHRASE)
        big_vault["medications"] = [
            {"id": f"m{index:04d}", "name": "Medicine " + ("x" * 100), "dose": "", "schedule": "", "notes": ""}
            for index in range(30)
        ]
        with mock.patch.object(field_medical, "unlock", return_value=big_vault):
            with self.assertRaises(MedicalError) as ctx:
                field_medical.share_qr(self.root, PASSPHRASE, "medications", confirm=True)
        self.assertIn("too long", str(ctx.exception))
        with self.assertRaises(MedicalError):
            field_medical._qr_svg("x" * 5000)

    def test_share_can_save_svg_to_exact_path_only(self) -> None:
        self._vault()
        field_medical.add_allergy(self.root, PASSPHRASE, "Latex")
        target = self.root / "share" / "summary.svg"
        result = field_medical.share_qr(
            self.root, PASSPHRASE, "allergies", confirm=True, svg_out=target
        )
        self.assertTrue(target.is_file())
        self.assertEqual(target.read_text(encoding="utf-8"), result["svg"])
        self.assertFalse(any(p.suffix in (".txt", ".json") for p in (self.root / "share").iterdir()))
        link = self.root / "link.svg"
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError):
            return
        with self.assertRaises(MedicalError):
            field_medical.share_qr(self.root, PASSPHRASE, "allergies", confirm=True, svg_out=link)

    def test_passphrase_is_never_a_normal_argument(self) -> None:
        parser = _parser()
        options = set()
        for action in parser._actions:
            options.update(action.option_strings)
        self.assertNotIn("--passphrase", options)
        self.assertIn("--passphrase-env", options)
        self.assertIn("--passphrase-file", options)
        with self.assertRaises(SystemExit) as ctx:
            with mock.patch("sys.stderr", io.StringIO()):
                parser.parse_args(["show", "--passphrase", PASSPHRASE])
        self.assertEqual(ctx.exception.code, 2)

    def test_read_passphrase_from_env_file_and_missing(self) -> None:
        args = _parser().parse_args(["show", "--passphrase-env", "OG_MED_TEST_PW"])
        with mock.patch.dict(os.environ, {"OG_MED_TEST_PW": "env-secret"}, clear=False):
            self.assertEqual(field_medical._read_passphrase(args), "env-secret")
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(MedicalError):
                field_medical._read_passphrase(args)
        secret_file = self.root / "pw.txt"
        secret_file.write_text("file-secret\nsecond line\n", encoding="utf-8")
        file_args = _parser().parse_args(["show", "--passphrase-file", str(secret_file)])
        self.assertEqual(field_medical._read_passphrase(file_args), "file-secret")
        missing = _parser().parse_args(["show", "--passphrase-file", str(self.root / "nope.txt")])
        with self.assertRaises(MedicalError):
            field_medical._read_passphrase(missing)
        none_args = _parser().parse_args(["show"])
        with mock.patch("sys.stdin", io.StringIO("not a tty")):
            with self.assertRaises(MedicalError):
                field_medical._read_passphrase(none_args)

    def test_logs_have_generic_events_only(self) -> None:
        self._vault()
        field_medical.add_medication(self.root, PASSPHRASE, "LogSecretMed", notes="LogSecretNote")
        field_medical.add_condition(self.root, PASSPHRASE, "LogSecretCondition")
        field_medical.share_qr(self.root, PASSPHRASE, "medications", confirm=True)
        titles = [entry["title"] for entry in field_log.recent(self.root, 20)]
        self.assertIn("Medical vault created", titles)
        self.assertIn("Medical summary shared as QR by owner", titles)
        log_text = (self.root / ".offgrid" / "field" / "actions.json").read_text(encoding="utf-8")
        for secret in ("LogSecretMed", "LogSecretNote", "LogSecretCondition", PASSPHRASE):
            self.assertNotIn(secret, log_text)

    def test_sources_are_official(self) -> None:
        rows = field_medical.sources()
        self.assertTrue(rows)
        self.assertTrue(any("ready.gov" in row["url"] for row in rows))
        for row in rows:
            self.assertTrue(row["url"].startswith("https://"))
            self.assertTrue(row["publisher"] and row["title"] and row["supports"])
        self.assertIn("not a medical record", field_medical.DISCLAIMER.lower())
        self.assertIn("encrypted at rest", field_medical.LIMITS_NOTE.lower())

    def test_module_has_no_network_imports(self) -> None:
        source = (Path(__file__).resolve().parents[1] / "offgrid" / "field_medical.py").read_text(
            encoding="utf-8"
        )
        for needle in ("import urllib", "import socket", "import requests", "http.client", "import ssl"):
            self.assertNotIn(needle, source)

    def test_cli_flow_uses_env_passphrase(self) -> None:
        parser = _parser()
        env = {"OG_MED_TEST_PW": PASSPHRASE}

        def run(argv):
            out = io.StringIO()
            args = parser.parse_args([*argv, "--workspace", str(self.root)])
            with redirect_stdout(out):
                code = field_medical.handle_cli(args)
            return code, out.getvalue()

        with mock.patch.dict(os.environ, env, clear=False):
            code, out = run(["status"])
            self.assertEqual(code, 0)
            self.assertIn("No medical vault", out)
            code, out = run(["init"])
            self.assertEqual(code, 1)
            self.assertIn("consent", out.lower())
            code, out = run(["init", "--consent", "--passphrase-env", "OG_MED_TEST_PW", "--owner-name", "Alex"])
            self.assertEqual(code, 0, out)
            code, out = run(
                [
                    "add",
                    "--section",
                    "medications",
                    "--name",
                    "Metformin",
                    "--dose",
                    "500 mg",
                    "--passphrase-env",
                    "OG_MED_TEST_PW",
                    "--json",
                ]
            )
            self.assertEqual(code, 0, out)
            added = json.loads(out)
            self.assertEqual(added["entry"]["name"], "Metformin")
            code, out = run(["show", "--passphrase-env", "OG_MED_TEST_PW", "--json"])
            self.assertEqual(code, 0, out)
            shown = json.loads(out)
            self.assertEqual(shown["vault"]["medications"][0]["name"], "Metformin")
            code, out = run(["share", "--sections", "medications", "--passphrase-env", "OG_MED_TEST_PW"])
            self.assertEqual(code, 1)
            self.assertIn("confirm", out.lower())
            code, out = run(
                ["share", "--sections", "medications", "--confirm", "--passphrase-env", "OG_MED_TEST_PW"]
            )
            self.assertEqual(code, 0, out)
            self.assertIn("MEDICAL SUMMARY SHARED BY OWNER", out)
            self.assertNotIn("<svg", out)
            code, out = run(["share", "--confirm", "--passphrase-env", "OG_MED_TEST_PW", "--json"])
            self.assertEqual(code, 0, out)
            data = json.loads(out)
            self.assertTrue(data["svg"].startswith("<svg"))
            code, out = run(["share", "--confirm", "--passphrase-env", "OG_MED_TEST_PW"])
            self.assertEqual(code, 0, out)
            code, out = run(["status"])
            self.assertEqual(code, 0)
            self.assertIn("exists", out.lower())
            code, out = run(["sources"])
            self.assertEqual(code, 0)
            self.assertIn("ready.gov", out)


if __name__ == "__main__":
    unittest.main()
