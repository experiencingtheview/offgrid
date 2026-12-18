"""Text-mode subprocess calls in shipped code must decode as UTF-8."""

from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHELL_TEXT_MODE = re.compile(r"text=True")
SHELL_ENCODING = re.compile(r"encoding\s*=\s*['\"]utf-8['\"]", re.IGNORECASE)


class SubprocessEncodingTests(unittest.TestCase):
    def test_python_text_mode_subprocess_calls_set_utf8_encoding(self):
        missing = []
        for folder in ("offgrid", "scripts"):
            for path in sorted((ROOT / folder).rglob("*.py")):
                source = path.read_text(encoding="utf-8", errors="replace")
                tree = ast.parse(source, filename=str(path))
                for node in ast.walk(tree):
                    if not isinstance(node, ast.Call):
                        continue
                    keywords = {
                        keyword.arg: keyword
                        for keyword in node.keywords
                        if keyword.arg
                    }
                    text = keywords.get("text")
                    if text is None:
                        continue
                    if not (
                        isinstance(text.value, ast.Constant)
                        and text.value.value is True
                    ):
                        continue
                    encoding = keywords.get("encoding")
                    value = (
                        encoding.value.value
                        if encoding is not None
                        and isinstance(encoding.value, ast.Constant)
                        else None
                    )
                    if not isinstance(value, str) or value.lower().replace(
                        "_", "-"
                    ).replace("-", "") != "utf8":
                        missing.append(
                            f"{path.relative_to(ROOT)}:{node.lineno}"
                        )
        self.assertEqual(
            missing,
            [],
            "text-mode subprocess calls need encoding='utf-8': "
            + ", ".join(missing),
        )

    def test_shell_embedded_python_text_mode_calls_set_utf8_encoding(self):
        missing = []
        for path in sorted((ROOT / "scripts").glob("*.sh")):
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            for index, line in enumerate(lines):
                if not SHELL_TEXT_MODE.search(line):
                    continue
                window = "\n".join(lines[max(0, index - 4) : index + 5])
                if not SHELL_ENCODING.search(window):
                    missing.append(f"{path.relative_to(ROOT)}:{index + 1}")
        self.assertEqual(
            missing,
            [],
            "shell-embedded Python text-mode calls need encoding='utf-8': "
            + ", ".join(missing),
        )


if __name__ == "__main__":
    unittest.main()
