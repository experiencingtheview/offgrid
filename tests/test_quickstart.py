"""Printable quickstart and accessibility review stay plain, offline and honest."""

from __future__ import annotations

import html
import re
import unittest
from pathlib import Path

from offgrid.quickstart import (
    FOOTER,
    INTRO,
    SECTIONS,
    TAGLINE,
    TITLE,
    accessibility_report,
    contrast_ratio,
    quickstart_html,
    quickstart_text,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


class QuickstartTextTests(unittest.TestCase):
    def setUp(self):
        self.text = quickstart_text()

    def test_text_has_title_and_every_section(self):
        self.assertIn(TITLE, self.text)
        self.assertIn(TAGLINE, self.text)
        self.assertIn(INTRO, self.text)
        self.assertIn(FOOTER, self.text)
        keys = [section.key for section in SECTIONS]
        self.assertEqual(len(keys), len(set(keys)))
        for section in SECTIONS:
            self.assertIn(section.heading, self.text)
            for step in section.steps:
                self.assertIn(step.title, self.text)
            for bullet in section.bullets:
                self.assertIn(bullet, self.text)

    def test_text_covers_the_mission_basics_in_plain_words(self):
        self.assertIn("What OffGrid is", self.text)
        self.assertIn("Start in seven steps", self.text)
        self.assertIn("Ready now in this build", self.text)
        self.assertIn("Planned, not active yet", self.text)
        self.assertIn("Local and private rules", self.text)
        self.assertIn("The honesty promise", self.text)
        self.assertIn("Where to get help", self.text)
        self.assertIn("OffGrid.command", self.text)
        self.assertIn("OffGrid.bat", self.text)
        self.assertIn("./OffGrid.sh", self.text)
        self.assertIn("offgrid home menu", self.text)
        self.assertIn("offgrid home guide", self.text)
        self.assertIn("offgrid home welcome", self.text)
        self.assertIn("NO_COLOR=1", self.text)
        self.assertIn("offgrid home setup --profile room", self.text)
        self.assertIn("fetch_library.py --get survival coding", self.text)
        self.assertIn("offgrid library guides --install", self.text)
        self.assertIn("offgrid security review", self.text)
        self.assertIn("offgrid home record", self.text)
        self.assertIn("offgrid demo --no-color", self.text)
        self.assertIn("docs/TROUBLESHOOTING.md", self.text)
        self.assertIn("Do the task you ask for, then give the honest take.", self.text)
        self.assertIn("Bad news comes first", self.text)
        self.assertIn("No telemetry", self.text)
        self.assertIn("camera, drone, microphone or controller", self.text)

    def test_text_has_no_web_links_or_scripts(self):
        lowered = self.text.lower()
        self.assertNotIn("http://", lowered)
        self.assertNotIn("https://", lowered)
        self.assertNotIn("<script", lowered)


class QuickstartHtmlTests(unittest.TestCase):
    def setUp(self):
        self.html = quickstart_html()
        self.lowered = self.html.lower()

    def test_html_is_semantic_and_accessible(self):
        self.assertTrue(self.html.startswith("<!DOCTYPE html>"))
        self.assertIn('<html lang="en">', self.html)
        self.assertIn('<meta charset="utf-8">', self.html)
        self.assertIn('<meta name="viewport"', self.html)
        self.assertIn(f"<title>{TITLE}</title>", self.html)
        self.assertIn("<main>", self.html)
        self.assertIn("<header>", self.html)
        self.assertIn("<footer>", self.html)
        self.assertEqual(self.html.count("<h1>"), 1)
        expected_sections = len(SECTIONS)
        self.assertEqual(self.html.count("<h2 "), expected_sections)
        for section in SECTIONS:
            self.assertIn(f'id="sec-{section.key}"', self.html)
            self.assertIn(f'aria-labelledby="sec-{section.key}"', self.html)
            self.assertIn(section.heading, self.html)
        self.assertGreaterEqual(self.html.count("<ol"), sum(1 for s in SECTIONS if s.steps))
        self.assertGreaterEqual(
            self.html.count("<ul"), sum(1 for s in SECTIONS if s.bullets)
        )
        for section in SECTIONS:
            for step in section.steps:
                self.assertIn(html.escape(step.title, quote=True), self.html)
            for bullet in section.bullets:
                self.assertIn(html.escape(bullet, quote=True), self.html)

    def test_html_is_self_contained_offline_and_printable(self):
        self.assertNotIn("<script", self.lowered)
        self.assertNotIn("javascript:", self.lowered)
        self.assertNotIn("http://", self.lowered)
        self.assertNotIn("https://", self.lowered)
        self.assertNotIn("@import", self.lowered)
        self.assertNotIn("@font-face", self.lowered)
        self.assertIsNone(re.search(r"\b(?:href|src)\s*=", self.lowered))
        self.assertIsNone(re.search(r"\burl\s*\(", self.lowered))
        self.assertNotIn("<link", self.lowered)
        self.assertNotIn("<iframe", self.lowered)
        self.assertIn("@media print", self.html)
        self.assertIn("@page", self.html)
        self.assertIn("page-break-inside: avoid", self.html)
        self.assertIn("page-break-after: avoid", self.html)

    def test_html_uses_high_contrast_large_text(self):
        self.assertIn("--ink: #111111", self.html)
        self.assertIn("--paper: #ffffff", self.html)
        self.assertIn("font-size: 18px", self.html)
        self.assertIn("color: var(--ink)", self.html)
        self.assertIn("background: var(--paper)", self.html)
        self.assertIn("Arial, Helvetica, sans-serif", self.html)

    def test_extra_html_is_escaped_safely(self):
        hostile = '<script>alert("x")</script> & <img src=x onerror=1>'
        rendered = quickstart_html(extra=hostile)
        self.assertNotIn("<script>alert", rendered)
        self.assertNotIn("<img src=x", rendered)
        self.assertIn("&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;", rendered)
        self.assertIn("&amp;", rendered)
        self.assertNotIn("http://", rendered.lower())
        self.assertNotIn("https://", rendered.lower())
        self.assertIn("Local note:", rendered)
        self.assertNotIn("Local note:", quickstart_html())
        self.assertNotIn("Local note:", quickstart_html(extra="   "))


class QuickstartDocsTests(unittest.TestCase):
    def test_quickstart_markdown_exists_and_matches_the_module(self):
        path = REPO_ROOT / "docs" / "QUICKSTART.md"
        self.assertTrue(path.is_file())
        text = path.read_text(encoding="utf-8")
        self.assertIn("OffGrid Quickstart", text)
        self.assertIn("Start in seven steps", text)
        self.assertIn("Ready now in this build", text)
        self.assertIn("Planned, not active yet", text)
        self.assertIn("Local and private rules", text)
        self.assertIn("The honesty promise", text)
        self.assertIn("Where to get help", text)
        for section in SECTIONS:
            for step in section.steps:
                self.assertIn(step.title, text)
        for needle in (
            "OffGrid.command",
            "OffGrid.bat",
            "./OffGrid.sh",
            "offgrid home menu",
            "offgrid home guide",
            "offgrid home welcome",
            "NO_COLOR=1",
            "offgrid home setup --profile room",
            "offgrid library guides --install",
            "offgrid security review",
            "offgrid home record",
            "offgrid demo --no-color",
            "docs/TROUBLESHOOTING.md",
        ):
            self.assertIn(needle, text)
        self.assertNotIn("http://", text.lower())
        self.assertNotIn("https://", text.lower())
        self.assertLessEqual(len(text.splitlines()), 220)

    def test_accessibility_review_exists_and_is_honest(self):
        path = REPO_ROOT / "docs" / "ACCESSIBILITY.md"
        self.assertTrue(path.is_file())
        text = path.read_text(encoding="utf-8")
        lowered = " ".join(text.lower().split())
        self.assertIn("not a certification", lowered)
        self.assertIn("did not use a screen reader", lowered)
        self.assertIn("No screen-reader testing", text)
        self.assertIn("Known gaps", text)
        self.assertIn("Recommendations", text)
        self.assertIn("--no-color", text)
        self.assertIn("NO_COLOR", text)
        self.assertIn("offgrid home menu", text)
        self.assertIn("offgrid home welcome", text)
        self.assertIn("accessibility_report", text)
        self.assertIn("No real microphone validation", text)
        self.assertIn("simulated audio", lowered)
        self.assertIn("phone or laptop", lowered)
        self.assertIn("printable", lowered)
        self.assertIn("high contrast", lowered)
        self.assertIn("do not call an interface accessible", lowered)


class AccessibilityReportTests(unittest.TestCase):
    def failed_names(self, report):
        return [check["name"] for check in report["checks"] if not check["ok"]]

    def test_real_page_passes_all_checks(self):
        report = accessibility_report()
        self.assertTrue(report["ok"], self.failed_names(report))
        self.assertIsInstance(report["checks"], list)
        names = {check["name"] for check in report["checks"]}
        for expected in (
            "doctype",
            "language",
            "charset",
            "viewport",
            "title",
            "single_h1",
            "h2_sections",
            "landmarks",
            "semantic_lists",
            "no_active_content",
            "no_external_urls",
            "no_remote_css",
            "print_css",
            "base_font_size",
            "css_variables",
            "contrast",
        ):
            self.assertIn(expected, names)
        for check in report["checks"]:
            self.assertIsInstance(check["ok"], bool)
            self.assertTrue(check["name"])
            self.assertIsInstance(check["detail"], str)
        entries = {entry["pair"]: entry for entry in report["contrast"]}
        self.assertIn("ink on paper", entries)
        self.assertIn("ink on soft", entries)
        self.assertGreaterEqual(entries["ink on paper"]["ratio"], 4.5)
        self.assertTrue(all(entry["ok"] for entry in report["contrast"]))
        for entry in report["contrast"]:
            self.assertIn("pair", entry)
            self.assertIn("ratio", entry)
            self.assertIn("ok", entry)
        self.assertIn("not a screen-reader test", report["note"])
        self.assertTrue(accessibility_report(quickstart_html())["ok"])

    def test_report_fails_on_injected_script(self):
        tampered = quickstart_html().replace(
            "</body>", "<script>alert(1)</script></body>"
        )
        report = accessibility_report(tampered)
        self.assertFalse(report["ok"])
        self.assertIn("no_active_content", self.failed_names(report))

    def test_report_fails_on_external_link(self):
        tampered = quickstart_html().replace(
            "</main>", '<a href="https://example.com/x">x</a></main>'
        )
        report = accessibility_report(tampered)
        self.assertFalse(report["ok"])
        self.assertIn("no_external_urls", self.failed_names(report))

    def test_report_fails_on_linked_stylesheet(self):
        tampered = quickstart_html().replace(
            "</head>",
            '<link rel="stylesheet" href="https://example.com/a.css"></head>',
        )
        report = accessibility_report(tampered)
        self.assertFalse(report["ok"])
        failed = self.failed_names(report)
        self.assertIn("no_active_content", failed)
        self.assertIn("no_external_urls", failed)

    def test_report_fails_on_low_contrast_colour(self):
        tampered = quickstart_html().replace("--ink: #111111;", "--ink: #999999;")
        report = accessibility_report(tampered)
        self.assertFalse(report["ok"])
        self.assertIn("contrast", self.failed_names(report))
        failing = [entry for entry in report["contrast"] if not entry["ok"]]
        self.assertIn("ink on paper", [entry["pair"] for entry in failing])
        ratios = {entry["pair"]: entry["ratio"] for entry in report["contrast"]}
        self.assertLess(ratios["ink on paper"], 4.5)

    def test_report_fails_on_small_text_missing_print_css_and_bad_variables(self):
        small = quickstart_html().replace("font-size: 18px;", "font-size: 12px;", 1)
        report = accessibility_report(small)
        self.assertFalse(report["ok"])
        self.assertIn("base_font_size", self.failed_names(report))

        no_print = quickstart_html().replace("@media print", "@media screen")
        report = accessibility_report(no_print)
        self.assertFalse(report["ok"])
        self.assertIn("print_css", self.failed_names(report))

        no_vars = quickstart_html().replace("--ink: #111111;", "--ink: not-a-colour;")
        report = accessibility_report(no_vars)
        self.assertFalse(report["ok"])
        failed = self.failed_names(report)
        self.assertIn("css_variables", failed)
        self.assertIn("contrast", failed)

    def test_report_fails_on_missing_section_heading(self):
        tampered = quickstart_html().replace('id="sec-ready"', 'id="sec-other"')
        report = accessibility_report(tampered)
        self.assertFalse(report["ok"])
        self.assertIn("h2_sections", self.failed_names(report))

    def test_contrast_ratio_helper(self):
        self.assertAlmostEqual(contrast_ratio("#000000", "#ffffff"), 21.0, places=2)
        self.assertGreater(contrast_ratio("#111111", "#ffffff"), 18.0)
        self.assertIsNone(contrast_ratio("not-a-colour", "#ffffff"))
        self.assertIsNone(contrast_ratio("#111111", "#12345"))


class QuickstartCliTests(unittest.TestCase):
    def test_home_guide_prints_text_html_and_json(self):
        import contextlib
        import io
        import json
        import tempfile

        from offgrid.cli import main

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["home", "guide", "--workspace", str(root), "--no-color"])
            self.assertEqual(code, 0)
            self.assertIn("OffGrid Quickstart", out.getvalue())
            self.assertNotIn("<html", out.getvalue().lower())

            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(
                    ["home", "guide", "--html", "--workspace", str(root), "--no-color"]
                )
            self.assertEqual(code, 0)
            html_text = out.getvalue()
            self.assertIn("<!DOCTYPE html>", html_text)
            self.assertNotIn("<script", html_text.lower())
            self.assertIn("@media print", html_text)

            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(
                    ["home", "guide", "--json", "--workspace", str(root), "--no-color"]
                )
            self.assertEqual(code, 0)
            payload = json.loads(out.getvalue())
            self.assertTrue(payload["text"].startswith("OffGrid Quickstart"))
            self.assertIn("offgrid home guide --html", payload["printable_html"])

    def test_home_menu_has_quickstart_entry_and_dispatches(self):
        import contextlib
        import io
        import tempfile

        from offgrid.config import Config
        from offgrid.home_cli import _home_menu
        from offgrid.ui import UI
        from offgrid.workspace import Workspace

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = Config(workspace=str(root), color=False, verbose=0)
            ui = UI(config)
            workspace = Workspace(root)
            answers = iter(["15", "0"])
            calls = []

            def runner(argv):
                calls.append(list(argv))
                return 0

            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = _home_menu(
                    config,
                    ui,
                    workspace,
                    ask=lambda _prompt: next(answers),
                    runner=runner,
                )
            self.assertEqual(code, 0)
            self.assertIn("15. Show the plain quickstart guide", output.getvalue())
            self.assertEqual(calls[0][:2], ["home", "guide"])
            self.assertIn("--workspace", calls[0])

if __name__ == "__main__":
    unittest.main()
