"""Tests for the local What changed view and changelog parser."""

import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from offgrid import __version__, whats_new

REPO_ROOT = Path(__file__).resolve().parent.parent
REPO_CHANGELOG = REPO_ROOT / "CHANGELOG.md"
CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")

SAMPLE = """\
# Changelog

All notable changes to this test project are recorded here.

## [Unreleased]

### Added

- The **newest** thing with [a link](https://example.invalid/a) and `code`.
- A wrapped entry that continues
  on the next line.

### Changed

- Faster start.

## [1.2.0] - 2026-01-02

- A release entry with no heading.

### Fixed

- Fixed a crash.

### Security

- Closed a hole.
- Another security note.

## [1.1.0] - 2026-01-01

### Added

- The older thing.

## [1.0.0] - 2025-12-01

### Added

- First release.
"""

FENCE_SAMPLE = """\
# Changelog

## [Unreleased]

### Added

- Real entry.

```text
## [9.9.9] - 2030-01-01
- Not a version heading.
```

- After fence.

### fixed ###

- Lowercase fixed heading.

- Standalone paragraph line.
"""


class WhatsNewTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def write_changelog(self, text):
        path = self.root / "CHANGELOG.md"
        path.write_text(text, encoding="utf-8")
        return path

    def test_default_reads_unreleased_and_recent_versions(self):
        path = self.write_changelog(SAMPLE)
        report = whats_new.recent_changes(root=self.root)
        self.assertTrue(report["ok"], report["error"])
        self.assertEqual(report["schema"], whats_new.SCHEMA)
        self.assertEqual(report["version"], "Unreleased")
        self.assertEqual(report["versions"], ["Unreleased", "1.2.0", "1.1.0"])
        self.assertEqual(report["available_version_count"], 4)
        self.assertEqual(report["included_versions"], 3)
        self.assertEqual(report["omitted_versions"], 1)
        self.assertTrue(report["truncated"])
        self.assertEqual(report["truncated_reasons"], ["versions"])
        self.assertEqual(report["source"], str(path))
        self.assertEqual(report["title"], "What changed in OffGrid")
        self.assertEqual(report["app_version"], __version__)
        self.assertEqual(report["error"], "")
        self.assertEqual(
            report["counts"],
            {
                "Added": 3,
                "Changed": 1,
                "General": 1,
                "Fixed": 1,
                "Security": 2,
            },
        )
        self.assertEqual(report["entry_count"], 8)

        first = report["sections"][0]
        self.assertEqual(first["title"], "Unreleased")
        self.assertEqual(first["heading"], "## [Unreleased]")
        self.assertEqual([group["name"] for group in first["groups"]], ["Added", "Changed"])
        first_entry = first["entries"][0]
        self.assertEqual(
            first_entry["text"], "The newest thing with a link and code."
        )
        self.assertIn("**newest**", first_entry["markdown"])
        self.assertIn("[a link](https://example.invalid/a)", first_entry["markdown"])
        self.assertEqual(
            first["groups"][0]["entries"][1],
            "A wrapped entry that continues on the next line.",
        )

        second = report["sections"][1]
        self.assertEqual(second["version"], "1.2.0")
        self.assertEqual(second["title"], "1.2.0 - 2026-01-02")
        self.assertEqual(
            [group["name"] for group in second["groups"]],
            ["General", "Fixed", "Security"],
        )
        self.assertEqual(
            second["groups"][0]["entries"],
            ["A release entry with no heading."],
        )

        self.assertTrue(report["markdown"].startswith("## [Unreleased]"))
        self.assertIn("## [1.2.0] - 2026-01-02", report["markdown"])
        self.assertNotIn("## [1.0.0]", report["markdown"])
        self.assertIn("What changed in OffGrid", report["text"])
        self.assertIn("- The newest thing with a link and code.", report["text"])
        self.assertIn("1 more version section(s) are not shown.", report["text"])
        self.assertNotIn("[a link]", report["text"])
        self.assertNotIn("https://example.invalid/a", report["text"])
        json.dumps(report)

        direct = whats_new.recent_changes(root=path)
        self.assertTrue(direct["ok"], direct["error"])
        self.assertEqual(direct["versions"], report["versions"])
        self.assertEqual(direct["source"], str(path))

    def test_requested_version_accepts_v_prefix_and_returns_only_that_section(self):
        self.write_changelog(SAMPLE)
        report = whats_new.recent_changes(root=self.root, version="v1.2.0")
        self.assertTrue(report["ok"], report["error"])
        self.assertEqual(report["version"], "1.2.0")
        self.assertEqual(report["requested_version"], "1.2.0")
        self.assertEqual(
            report["title"], "What changed in OffGrid: 1.2.0 - 2026-01-02"
        )
        self.assertEqual(report["versions"], ["1.2.0"])
        self.assertEqual(report["available_version_count"], 4)
        self.assertEqual(report["included_versions"], 1)
        self.assertEqual(report["omitted_versions"], 0)
        self.assertFalse(report["truncated"])
        self.assertEqual(report["truncated_reasons"], [])
        self.assertEqual(
            report["counts"], {"General": 1, "Fixed": 1, "Security": 2}
        )
        self.assertTrue(report["markdown"].startswith("## [1.2.0] - 2026-01-02"))
        self.assertNotIn("Unreleased", report["markdown"])
        self.assertNotIn("Unreleased", report["text"])

        plain = whats_new.recent_changes(root=self.root, version="1.2.0")
        self.assertTrue(plain["ok"], plain["error"])
        self.assertEqual(plain["version"], "1.2.0")
        self.assertEqual(plain["entry_count"], 4)

        unreleased = whats_new.recent_changes(root=self.root, version="unreleased")
        self.assertTrue(unreleased["ok"], unreleased["error"])
        self.assertEqual(unreleased["version"], "Unreleased")
        self.assertEqual(unreleased["requested_version"], "Unreleased")
        self.assertEqual(unreleased["title"], "What changed in OffGrid: Unreleased")

    def test_limit_and_size_bounds_are_reported(self):
        self.write_changelog(SAMPLE)
        report = whats_new.recent_changes(root=self.root, limit=1)
        self.assertTrue(report["ok"], report["error"])
        self.assertEqual(report["versions"], ["Unreleased"])
        self.assertEqual(report["omitted_versions"], 3)
        self.assertTrue(report["truncated"])
        self.assertEqual(report["truncated_reasons"], ["versions"])
        self.assertIn("3 more version section(s) are not shown.", report["text"])

        with mock.patch.object(whats_new, "MAX_ENTRIES_PER_VERSION", 1):
            limited = whats_new.recent_changes(root=self.root, version="Unreleased")
        section = limited["sections"][0]
        self.assertEqual(section["entry_count"], 1)
        self.assertEqual(section["available_entry_count"], 3)
        self.assertTrue(section["truncated"])
        self.assertIn("entries", limited["truncated_reasons"])

        with mock.patch.object(whats_new, "MAX_ENTRY_CHARS", 20), mock.patch.object(
            whats_new, "MAX_ENTRY_MARKDOWN_CHARS", 25
        ), mock.patch.object(whats_new, "MAX_MARKDOWN_CHARS", 40), mock.patch.object(
            whats_new, "MAX_TEXT_CHARS", 50
        ):
            bounded = whats_new.recent_changes(root=self.root, version="Unreleased")
        self.assertTrue(bounded["ok"], bounded["error"])
        self.assertEqual(bounded["limits"]["entry_chars"], 20)
        self.assertEqual(bounded["limits"]["markdown_chars"], 40)
        for entry in bounded["entries"]:
            self.assertLessEqual(len(entry["text"]), 20)
            self.assertLessEqual(len(entry["markdown"]), 25)
        self.assertTrue(bounded["entries"][0]["text"].endswith("..."))
        self.assertTrue(bounded["entries"][0]["markdown"].endswith("..."))
        self.assertLessEqual(len(bounded["markdown"]), 40)
        self.assertLessEqual(len(bounded["text"]), 50)
        self.assertLessEqual(len(bounded["sections"][0]["markdown"]), 40)
        self.assertTrue(
            {"entry_chars", "markdown", "text"}.issubset(
                set(bounded["truncated_reasons"])
            )
        )

        for bad in (0, -1, whats_new.MAX_VERSIONS + 1, True, "3", 1.5):
            with self.subTest(limit=bad):
                failed = whats_new.recent_changes(root=self.root, limit=bad)
                self.assertFalse(failed["ok"])
                self.assertIn("limit", failed["error"])
                self.assertEqual(failed["sections"], [])
                self.assertEqual(failed["text"], "")
                json.dumps(failed)

        for bad in ("", "   ", "x" * 200):
            with self.subTest(version=bad):
                failed = whats_new.recent_changes(root=self.root, version=bad)
                self.assertFalse(failed["ok"])
                self.assertIn("version", failed["error"])

    def test_untrusted_text_is_sanitized_and_bounded(self):
        self.write_changelog(
            "# Changelog\n\n"
            "## [2.0.0] - 2026-02-02\n\n"
            "### \x1b[31mAdded\x1b[0m\n\n"
            "- \x1b[31mRed\x1b[0m text with \x00NUL and \x1b]0;title\x07OSC "
            "and <script>alert(1)</script>.\n"
            "- Long " + "x" * 5000 + "\n"
        )
        report = whats_new.recent_changes(root=self.root)
        self.assertTrue(report["ok"], report["error"])
        section = report["sections"][0]
        self.assertEqual([group["name"] for group in section["groups"]], ["Added"])
        first = section["entries"][0]
        self.assertEqual(
            first["text"], "Red text with NUL and OSC and alert(1)."
        )
        self.assertNotIn("<script", first["markdown"].lower())
        self.assertNotIn("<script", report["markdown"].lower())
        self.assertNotIn("<script", report["text"].lower())
        for text in (
            first["text"],
            first["markdown"],
            report["markdown"],
            report["text"],
        ):
            self.assertIsNone(CONTROL_RE.search(text))
            self.assertNotIn("\x1b", text)
            self.assertNotIn("\x07", text)
        self.assertEqual(len(section["entries"]), 2)
        long_entry = section["entries"][1]
        self.assertLessEqual(len(long_entry["text"]), whats_new.MAX_ENTRY_CHARS)
        self.assertLessEqual(
            len(long_entry["markdown"]), whats_new.MAX_ENTRY_MARKDOWN_CHARS
        )
        self.assertTrue(long_entry["text"].endswith("..."))
        self.assertTrue(report["truncated"])
        self.assertIn("entry_chars", report["truncated_reasons"])

    def test_missing_and_malformed_changelogs_fail_cleanly(self):
        missing = whats_new.recent_changes(root=self.root)
        self.assertFalse(missing["ok"])
        self.assertIn("CHANGELOG.md was not found", missing["error"])
        self.assertTrue(missing["source"].endswith("CHANGELOG.md"))
        self.assertEqual(missing["sections"], [])
        self.assertEqual(missing["entries"], [])
        self.assertEqual(missing["markdown"], "")
        self.assertEqual(missing["text"], "")
        json.dumps(missing)

        explicit = whats_new.recent_changes(root=self.root / "missing.md")
        self.assertFalse(explicit["ok"])
        self.assertIn("missing.md", explicit["error"])

        path = self.write_changelog(SAMPLE)
        absent = whats_new.recent_changes(root=self.root, version="9.9.9")
        self.assertFalse(absent["ok"])
        self.assertIn("no section for 9.9.9", absent["error"])
        self.assertEqual(absent["source"], str(path))
        self.assertEqual(absent["requested_version"], "9.9.9")
        self.assertEqual(absent["available_version_count"], 4)
        self.assertEqual(absent["sections"], [])

        path.write_bytes(b"\xff\xfe\x00bad")
        invalid = whats_new.recent_changes(root=self.root)
        self.assertFalse(invalid["ok"])
        self.assertIn("UTF-8", invalid["error"])
        self.assertEqual(invalid["source"], str(path))

        path.write_text(SAMPLE, encoding="utf-8")
        with mock.patch.object(whats_new, "MAX_CHANGELOG_BYTES", 20):
            too_large = whats_new.recent_changes(root=self.root)
        self.assertFalse(too_large["ok"])
        self.assertIn("too large", too_large["error"])

        self.write_changelog("# Changelog\n\nNothing yet.\n")
        empty = whats_new.recent_changes(root=self.root)
        self.assertFalse(empty["ok"])
        self.assertIn("no version sections", empty["error"])

    def test_fenced_headings_are_ignored_and_groups_are_normalized(self):
        self.write_changelog(FENCE_SAMPLE)
        report = whats_new.recent_changes(root=self.root, limit=10)
        self.assertTrue(report["ok"], report["error"])
        self.assertEqual(report["versions"], ["Unreleased"])
        self.assertEqual(report["available_version_count"], 1)
        section = report["sections"][0]
        self.assertEqual([group["name"] for group in section["groups"]], ["Added", "Fixed"])
        added = section["groups"][0]["entries"]
        self.assertEqual(len(added), 3)
        self.assertEqual(added[0], "Real entry.")
        self.assertEqual(added[2], "After fence.")
        fixed = section["groups"][1]["entries"]
        self.assertEqual(fixed, ["Lowercase fixed heading.", "Standalone paragraph line."])
        self.assertIn("## [9.9.9]", report["markdown"])

    def test_installed_and_portable_roots_are_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            assets = base / "share" / "offgrid"
            assets.mkdir(parents=True)
            asset_path = assets / "CHANGELOG.md"
            asset_path.write_text(SAMPLE, encoding="utf-8")
            with mock.patch.object(
                whats_new._bundle, "source_root", return_value=None
            ), mock.patch.object(
                whats_new._bundle, "package_root", return_value=None
            ), mock.patch.object(
                whats_new._bundle, "installed_assets_root", return_value=assets
            ):
                installed = whats_new.recent_changes()
            self.assertTrue(installed["ok"], installed["error"])
            self.assertEqual(installed["source"], str(asset_path))

            bundle = base / "offgrid-portable"
            bundle.mkdir()
            bundle_path = bundle / "CHANGELOG.md"
            bundle_path.write_text(SAMPLE, encoding="utf-8")
            with mock.patch.object(
                whats_new._bundle, "source_root", return_value=None
            ), mock.patch.object(
                whats_new._bundle, "package_root", return_value=bundle
            ), mock.patch.object(
                whats_new._bundle, "installed_assets_root", return_value=None
            ):
                portable = whats_new.recent_changes()
            self.assertTrue(portable["ok"], portable["error"])
            self.assertEqual(portable["source"], str(bundle_path))

    def test_symlinked_changelog_is_refused(self):
        real = self.root / "real.md"
        real.write_text(SAMPLE, encoding="utf-8")
        link = self.root / "CHANGELOG.md"
        try:
            os.symlink(real, link)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available on this machine")
        if not whats_new.is_link_like(link):
            self.skipTest("the link is not reported as link-like here")
        report = whats_new.recent_changes(root=self.root)
        self.assertFalse(report["ok"])
        self.assertIn("not a link", report["error"])
        self.assertEqual(report["sections"], [])

    def test_repository_changelog(self):
        self.assertTrue(REPO_CHANGELOG.is_file())
        report = whats_new.recent_changes()
        self.assertTrue(report["ok"], report["error"])
        self.assertEqual(Path(report["source"]).resolve(), REPO_CHANGELOG.resolve())
        self.assertEqual(report["version"], "Unreleased")
        self.assertEqual(report["versions"][:2], ["Unreleased", "0.1.0"])
        self.assertEqual(report["omitted_versions"], 0)
        for group in ("Added", "Changed", "Fixed", "Security"):
            self.assertGreater(report["counts"].get(group, 0), 0)
        self.assertTrue(
            any(
                "Security center now protects" in entry["text"]
                for entry in report["entries"]
            )
        )
        self.assertTrue(report["markdown"].startswith("## [Unreleased]"))
        self.assertIn("## [0.1.0] - 2026-11-08", report["markdown"])
        self.assertIn("What changed in OffGrid", report["text"])
        self.assertTrue(report["text"].strip())
        self.assertIsNone(CONTROL_RE.search(report["text"]))
        json.dumps(report)

        release = whats_new.recent_changes(version="0.1.0")
        self.assertTrue(release["ok"], release["error"])
        self.assertEqual(release["version"], "0.1.0")
        self.assertEqual(release["versions"], ["0.1.0"])
        self.assertTrue(release["markdown"].startswith("## [0.1.0] - 2026-11-08"))
        self.assertNotIn("Unreleased", release["markdown"])
        self.assertGreater(release["counts"].get("Security", 0), 0)

        explicit = whats_new.recent_changes(root=REPO_ROOT)
        self.assertTrue(explicit["ok"], explicit["error"])
        self.assertEqual(explicit["versions"], report["versions"])


if __name__ == "__main__":
    unittest.main()
