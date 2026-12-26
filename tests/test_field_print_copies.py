"""Tests for printable local copies of laundry, skill map and heritage records."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from offgrid import cli
from offgrid import field_heritage, field_laundry, field_skillmap


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class LaundryPrintCopyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.commons = field_laundry.LaundryCommons(self.root)
        machine = self.commons.add_machine("Washer One", location="Basement & Hall", note="Front load")["machine"]
        self.machine_id = machine["id"]
        self.active = self.commons.reserve(
            self.machine_id,
            "Alice <script>alert('x')</script>",
            date="2027-01-02",
            start="09:00",
            end="10:00",
            consent=True,
            note="A & B",
        )["reservation"]
        self.withdrawn = self.commons.reserve(
            self.machine_id,
            "Withdrawn Person Secret",
            date="2027-01-02",
            start="11:00",
            end="12:00",
            consent=True,
        )["reservation"]
        self.commons.withdraw_name(self.withdrawn["id"])
        self.cancelled = self.commons.reserve(
            self.machine_id,
            "Cancelled Person Secret",
            date="2027-01-02",
            start="13:00",
            end="14:00",
            consent=True,
        )["reservation"]
        self.commons.cancel(self.cancelled["id"])
        self.state_path = self.root / ".offgrid" / "field" / "laundry.json"

    def test_text_export_uses_only_active_slots_and_keeps_state(self) -> None:
        before = self.state_path.read_bytes()
        out = self.root / "laundry.txt"
        result = self.commons.export(out, fmt="text")
        after = self.state_path.read_bytes()
        self.assertEqual(before, after)
        self.assertTrue(result["ok"])
        self.assertEqual(result["format"], "text")
        self.assertEqual(result["bytes"], out.stat().st_size)
        self.assertFalse(result["uploaded"])
        text = out.read_text(encoding="utf-8")
        self.assertIn("COMMUNITY LAUNDRY COMMONS", text)
        self.assertIn("Washer One (Basement & Hall)", text)
        self.assertIn("2027-01-02 09:00-10:00", text)
        self.assertIn("Alice <script>", text)
        self.assertIn("name withdrawn", text)
        self.assertNotIn("Withdrawn Person Secret", text)
        self.assertNotIn("Cancelled Person Secret", text)
        self.assertIn("Generated locally", text)
        self.assertIn("Nothing was uploaded", text)

    def test_html_export_escapes_text_and_has_no_active_content(self) -> None:
        out = self.root / "laundry.html"
        result = self.commons.export(out, fmt="html")
        self.assertEqual(result["format"], "html")
        body = out.read_text(encoding="utf-8")
        lowered = body.lower()
        self.assertNotIn("<script", lowered)
        self.assertNotIn("<form", lowered)
        self.assertNotIn("<a ", lowered)
        self.assertNotIn("http://", lowered)
        self.assertNotIn("https://", lowered)
        self.assertIn("&lt;script&gt;alert(&#x27;x&#x27;)&lt;/script&gt;", body)
        self.assertIn("A &amp; B", body)
        self.assertIn("Basement &amp; Hall", body)
        self.assertIn("@media print", body)
        self.assertNotIn("Withdrawn Person Secret", body)
        self.assertNotIn("Cancelled Person Secret", body)

    def test_export_refuses_overwrite_bad_format_empty_path_and_links(self) -> None:
        existing = self.root / "keep.txt"
        existing.write_text("KEEP", encoding="utf-8")
        with self.assertRaises(field_laundry.LaundryRefused):
            self.commons.export(existing, fmt="text")
        self.assertEqual(existing.read_text(encoding="utf-8"), "KEEP")
        with self.assertRaises(field_laundry.LaundryError):
            self.commons.export(self.root / "bad.txt", fmt="pdf")
        with self.assertRaises(field_laundry.LaundryError):
            self.commons.export("   ", fmt="text")
        with self.assertRaises(field_laundry.LaundryError):
            self.commons.export(self.root / "missing" / "file.txt", fmt="text")
        with self.assertRaises(field_laundry.LaundryError):
            self.commons.export(str(self.root / "bad\x00name.txt"), fmt="text")
        with mock.patch("offgrid.field_print.is_link_like", return_value=True):
            with self.assertRaises(field_laundry.LaundryError):
                self.commons.export(self.root / "link.txt", fmt="text")

    def test_cli_export_json(self) -> None:
        out = self.root / "cli-laundry.html"
        code, stdout, _ = _run(
            [
                "laundry",
                "export",
                "--format",
                "html",
                "--out",
                str(out),
                "--workspace",
                str(self.root),
                "--json",
            ]
        )
        self.assertEqual(code, 0, stdout)
        data = json.loads(stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["path"], str(out))
        self.assertEqual(data["format"], "html")
        self.assertFalse(data["uploaded"])
        self.assertTrue(out.is_file())


class SkillMapPrintCopyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.skill_map = field_skillmap.NeighborSkillMap(self.root)
        self.active = self.skill_map.add_neighbor(
            "Bob <Helper>",
            consent=True,
            consent_by="Bob",
            area="North & East",
            grid="B3",
            skills="meals, pet care",
            contact_preference="Knock after 09:00 & before dark",
            note="Has <script>tag</script>",
        )["neighbor"]
        self.revoked = self.skill_map.add_neighbor(
            "Revoked Neighbor Secret",
            consent=True,
            consent_by="Revoked Neighbor Secret",
            area="HiddenArea",
            skills="secret skill",
            contact_preference="555-SECRET",
            note="REVOKED-NOTE",
        )["neighbor"]
        self.skill_map.revoke(self.revoked["id"])
        self.state_path = self.root / ".offgrid" / "field" / "skillmap.json"

    def test_text_and_html_exports_hide_revoked_records_and_escape_html(self) -> None:
        before = self.state_path.read_bytes()
        text_out = self.root / "skills.txt"
        html_out = self.root / "skills.html"
        text_result = self.skill_map.export(text_out, fmt="text")
        html_result = self.skill_map.export(html_out, fmt="html")
        self.assertEqual(before, self.state_path.read_bytes())
        self.assertEqual(text_result["format"], "text")
        self.assertEqual(html_result["format"], "html")
        text = text_out.read_text(encoding="utf-8")
        self.assertIn("NEIGHBOR SKILL MAP (OPT-IN ONLY)", text)
        self.assertIn("Bob <Helper> (B3)", text)
        self.assertIn("North & East", text)
        self.assertIn("meals, pet care", text)
        self.assertIn("Knock after 09:00 & before dark", text)
        for secret in ("Revoked Neighbor Secret", "HiddenArea", "secret skill", "555-SECRET", "REVOKED-NOTE"):
            self.assertNotIn(secret, text)
        html = html_out.read_text(encoding="utf-8")
        lowered = html.lower()
        self.assertNotIn("<script", lowered)
        self.assertNotIn("<form", lowered)
        self.assertNotIn("<a ", lowered)
        self.assertNotIn("http://", lowered)
        self.assertNotIn("https://", lowered)
        self.assertIn("Bob &lt;Helper&gt;", html)
        self.assertIn("North &amp; East", html)
        self.assertIn("Has &lt;script&gt;tag&lt;/script&gt;", html)
        self.assertIn("Knock after 09:00 &amp; before dark", html)
        for secret in ("Revoked Neighbor Secret", "HiddenArea", "secret skill", "555-SECRET", "REVOKED-NOTE"):
            self.assertNotIn(secret, html)

    def test_export_refuses_overwrite_bad_format_and_empty_path(self) -> None:
        existing = self.root / "keep.txt"
        existing.write_text("KEEP", encoding="utf-8")
        with self.assertRaises(field_skillmap.SkillMapRefused):
            self.skill_map.export(existing, fmt="text")
        self.assertEqual(existing.read_text(encoding="utf-8"), "KEEP")
        with self.assertRaises(field_skillmap.SkillMapError):
            self.skill_map.export(self.root / "bad.txt", fmt="pdf")
        with self.assertRaises(field_skillmap.SkillMapError):
            self.skill_map.export("", fmt="text")

    def test_cli_export_json(self) -> None:
        out = self.root / "cli-skills.txt"
        code, stdout, _ = _run(
            [
                "neighbor-skills",
                "export",
                "--out",
                str(out),
                "--workspace",
                str(self.root),
                "--json",
            ]
        )
        self.assertEqual(code, 0, stdout)
        data = json.loads(stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["format"], "text")
        self.assertFalse(data["uploaded"])
        self.assertIn("Bob <Helper>", out.read_text(encoding="utf-8"))


class HeritagePrintCopyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.archive = field_heritage.HeritageArchive(self.root)
        self.elder = self.archive.add_elder(
            "Elder <One>",
            consent=True,
            consent_by="Elder One",
            note="Keeper of <b>weave</b>",
        )["elder"]
        self.demo = self.archive.add_demo(
            self.elder["id"],
            "Basket <weave>",
            steps="Step 1: soak & split.\nStep 2: <script>twist</script>.",
            materials="reeds, knife",
            safety_note="Keep <hands> clear.",
            consent=True,
        )["demo"]
        revoked_elder = self.archive.add_elder(
            "Revoked Elder Secret",
            consent=True,
            consent_by="Revoked Elder Secret",
        )["elder"]
        self.archive.add_demo(
            revoked_elder["id"],
            "SECRET-SKILL",
            steps="REVOKED-STEPS-SECRET",
            consent=True,
        )
        self.archive.revoke_elder(revoked_elder["id"])
        active_two = self.archive.add_elder(
            "Elder Two",
            consent=True,
            consent_by="Elder Two",
        )["elder"]
        withdrawn = self.archive.add_demo(
            active_two["id"],
            "Withdrawn Skill Secret",
            steps="WITHDRAWN-STEPS-SECRET",
            consent=True,
        )["demo"]
        self.archive.withdraw_demo(withdrawn["id"])
        self.state_path = self.root / ".offgrid" / "field" / "heritage.json"

    def test_text_and_html_exports_hide_withdrawn_and_revoked_content(self) -> None:
        before = self.state_path.read_bytes()
        text_out = self.root / "heritage.txt"
        html_out = self.root / "heritage.html"
        text_result = self.archive.export(text_out, fmt="text")
        html_result = self.archive.export(html_out, fmt="html")
        self.assertEqual(before, self.state_path.read_bytes())
        self.assertEqual(text_result["format"], "text")
        self.assertEqual(html_result["format"], "html")
        text = text_out.read_text(encoding="utf-8")
        self.assertIn("HERITAGE SKILLS ARCHIVE", text)
        self.assertIn("Elder <One>", text)
        self.assertIn("Basket <weave>", text)
        self.assertIn("Step 1: soak & split.", text)
        self.assertIn("Materials: reeds, knife", text)
        self.assertIn("Elder safety note: Keep <hands> clear.", text)
        self.assertIn("Elder Two", text)
        self.assertNotIn("No active demonstrations are saved for this elder.", text)
        for secret in (
            "Revoked Elder Secret",
            "SECRET-SKILL",
            "REVOKED-STEPS-SECRET",
            "Withdrawn Skill Secret",
            "WITHDRAWN-STEPS-SECRET",
        ):
            self.assertNotIn(secret, text)
        html = html_out.read_text(encoding="utf-8")
        lowered = html.lower()
        self.assertNotIn("<script", lowered)
        self.assertNotIn("<form", lowered)
        self.assertNotIn("<a ", lowered)
        self.assertNotIn("http://", lowered)
        self.assertNotIn("https://", lowered)
        self.assertIn("Elder &lt;One&gt;", html)
        self.assertIn("Basket &lt;weave&gt;", html)
        self.assertIn("Step 1: soak &amp; split.", html)
        self.assertIn("&lt;script&gt;twist&lt;/script&gt;", html)
        self.assertIn("Keep &lt;hands&gt; clear.", html)
        self.assertIn("Keeper of &lt;b&gt;weave&lt;/b&gt;", html)
        for secret in (
            "Revoked Elder Secret",
            "SECRET-SKILL",
            "REVOKED-STEPS-SECRET",
            "Withdrawn Skill Secret",
            "WITHDRAWN-STEPS-SECRET",
        ):
            self.assertNotIn(secret, html)

    def test_export_refuses_overwrite_bad_format_and_empty_path(self) -> None:
        existing = self.root / "keep.html"
        existing.write_text("KEEP", encoding="utf-8")
        with self.assertRaises(field_heritage.HeritageRefused):
            self.archive.export(existing, fmt="html")
        self.assertEqual(existing.read_text(encoding="utf-8"), "KEEP")
        with self.assertRaises(field_heritage.HeritageError):
            self.archive.export(self.root / "bad.txt", fmt="pdf")
        with self.assertRaises(field_heritage.HeritageError):
            self.archive.export("", fmt="text")

    def test_cli_export_json(self) -> None:
        out = self.root / "cli-heritage.html"
        code, stdout, _ = _run(
            [
                "heritage",
                "export",
                "--format",
                "html",
                "--out",
                str(out),
                "--workspace",
                str(self.root),
                "--json",
            ]
        )
        self.assertEqual(code, 0, stdout)
        data = json.loads(stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["format"], "html")
        self.assertFalse(data["uploaded"])
        self.assertIn("Elder &lt;One&gt;", out.read_text(encoding="utf-8"))


class PrintCopySourceTests(unittest.TestCase):
    def test_modules_use_only_stdlib_and_no_network_imports(self) -> None:
        root = Path(__file__).resolve().parent.parent / "offgrid"
        banned = (
            "import urllib",
            "import requests",
            "import socket",
            "import http.client",
            "from urllib",
            "from http",
            "urlopen",
        )
        for filename in (
            "field_print.py",
            "field_laundry.py",
            "field_skillmap.py",
            "field_heritage.py",
        ):
            text = (root / filename).read_text(encoding="utf-8")
            for token in banned:
                with self.subTest(filename=filename, token=token):
                    self.assertNotIn(token, text)


if __name__ == "__main__":
    unittest.main()
