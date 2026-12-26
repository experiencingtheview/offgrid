"""Audit every Control Center form for Enter-key handling."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTROL_DIR = REPO_ROOT / "offgrid" / "web" / "control"


class ControlCenterEnterFormTests(unittest.TestCase):
    def setUp(self) -> None:
        self.html = (CONTROL_DIR / "index.html").read_text(encoding="utf-8")
        self.scripts = {
            path.name: path.read_text(encoding="utf-8")
            for path in sorted(CONTROL_DIR.glob("control*.js"))
        }
        self.all_js = "\n".join(self.scripts.values())
        self.form_blocks = dict(
            re.findall(r'<form id="([^"]+)"[^>]*>(.*?)</form>', self.html, re.S)
        )

    def _submit_bindings(self) -> dict:
        """Map form id to the submit listener text that covers it."""
        bindings = {}
        for name, source in self.scripts.items():
            lines = source.splitlines()
            for index, line in enumerate(lines):
                match = re.search(r'byId\("([a-z0-9-]+-form)"\)', line)
                if not match:
                    continue
                form_id = match.group(1)
                window = "\n".join(lines[index : index + 12])
                if 'addEventListener("submit"' in window:
                    bindings.setdefault(form_id, f"{name}:{index + 1}")
        return bindings

    def test_click_only_forms_are_named_and_prevent_submit_reload(self) -> None:
        match = re.search(r"const CLICK_ONLY_FORMS = \[(.*?)\];", self.scripts["control.js"], re.S)
        self.assertIsNotNone(match, "click-only form guard must use the named list")
        click_only = re.findall(r'"([^"]+)"', match.group(1))
        self.assertEqual(sorted(click_only), ["backup-form", "backup-schedule-form"])
        guard = self.scripts["control.js"].split("const bindSystem = () => {", 1)[1]
        guard = guard.split("const form = byId(\"system-form\")", 1)[0]
        self.assertIn("CLICK_ONLY_FORMS.forEach", guard)
        self.assertIn('addEventListener("submit"', guard)
        self.assertIn("event.preventDefault()", guard)

    def test_every_form_has_a_submit_handler_or_click_only_guard(self) -> None:
        click_only = {"backup-form", "backup-schedule-form"}
        bindings = self._submit_bindings()
        missing = []
        for form_id, body in self.form_blocks.items():
            has_submit_button = 'type="submit"' in body
            self.assertEqual(
                has_submit_button,
                form_id not in click_only,
                f"{form_id} should {'have' if form_id not in click_only else 'not have'} a submit button",
            )
            if form_id in click_only:
                continue
            if form_id not in bindings:
                missing.append(form_id)
        self.assertEqual(missing, [], "forms without a submit listener: " + ", ".join(missing))

    def test_all_named_submit_handlers_prevent_default_or_are_wrapped(self) -> None:
        lines = self.all_js.splitlines()
        for index, line in enumerate(lines):
            if 'addEventListener("submit"' not in line:
                continue
            window = "\n".join(lines[index : index + 25])
            if "preventDefault" in window:
                continue
            named = re.search(r'addEventListener\("submit",\s*([A-Za-z0-9_]+)\s*\)', line)
            self.assertIsNotNone(
                named,
                "submit handler without preventDefault near " + line.strip(),
            )
            function = re.search(
                r"const\s+" + re.escape(named.group(1)) + r"\s*=\s*(?:async\s*)?\([^)]*\)\s*=>\s*\{(.{0,500})",
                self.all_js,
                re.S,
            )
            self.assertIsNotNone(function, "missing submit handler function: " + named.group(1))
            self.assertIn(
                "preventDefault",
                function.group(1),
                named.group(1) + " must call preventDefault",
            )

    def test_only_backup_forms_lack_submit_buttons(self) -> None:
        without_submit = sorted(
            form_id
            for form_id, body in self.form_blocks.items()
            if 'type="submit"' not in body
        )
        self.assertEqual(without_submit, ["backup-form", "backup-schedule-form"])
        self.assertEqual(len(self.form_blocks), 32)


if __name__ == "__main__":
    unittest.main()
