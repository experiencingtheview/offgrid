"""Tests for the read-only Command Center Git view."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from offgrid.control_git import GitViewError, build_git_view

# Shared Windows runners can take more than 10 seconds to start a local git
# command while four test shards run at once. Keep a bounded but tolerant limit.
GIT_TIMEOUT_SECONDS = 60


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        timeout=GIT_TIMEOUT_SECONDS,
        check=True,
    )


class GitViewTests(unittest.TestCase):
    def test_non_repo_and_missing_folder_are_honest(self) -> None:
        with tempfile.TemporaryDirectory(prefix="offgrid-git-nonrepo-") as tmp:
            result = build_git_view(Path(tmp))
            self.assertTrue(result["ok"])
            self.assertFalse(result["is_repo"])
            self.assertEqual(result["message"], "This folder is not a Git repository.")
            missing = build_git_view(Path(tmp) / "missing")
            self.assertFalse(missing["is_repo"])

    def test_rejects_unsafe_diff_paths_even_without_repo(self) -> None:
        with tempfile.TemporaryDirectory(prefix="offgrid-git-badpath-") as tmp:
            result = build_git_view(Path(tmp), diff_path="../secret.txt")
            self.assertFalse(result["is_repo"])
        # Invalid paths are rejected once the folder is a repository.
        git_path = shutil.which("git")
        if not git_path:
            self.skipTest("git is not installed")
        with tempfile.TemporaryDirectory(prefix="offgrid-git-paths-") as tmp:
            root = Path(tmp)
            _init_repo(root)
            for bad in (
                "../outside.txt",
                "/etc/passwd",
                "C:\\Windows\\win.ini",
                "sub/../../outside.txt",
                "bad\x00name",
                "",
            ):
                with self.subTest(path=bad):
                    with self.assertRaises(GitViewError):
                        build_git_view(root, diff_path=bad)
            with self.assertRaises(GitViewError):
                build_git_view(root, diff_path="not-a-real-file.txt")

    def test_repo_status_commits_diff_and_untracked_preview(self) -> None:
        if not shutil.which("git"):
            self.skipTest("git is not installed")
        with tempfile.TemporaryDirectory(prefix="offgrid-git-repo-") as tmp:
            root = Path(tmp)
            _init_repo(root)
            (root / "notes.txt").write_text("one\ntwo\n", encoding="utf-8")
            (root / "old-name.txt").write_text("rename me\n", encoding="utf-8")
            _git(root, "add", "notes.txt", "old-name.txt")
            _git(root, "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "First commit")

            (root / "notes.txt").write_text(
                "one\nAPI_KEY=super-secret-value-123456\ntwo\n", encoding="utf-8"
            )
            (root / "new file.txt").write_text("fresh line\n", encoding="utf-8")
            _git(root, "mv", "old-name.txt", "renamed file.txt")

            result = build_git_view(root, limit=4)
            self.assertTrue(result["ok"])
            self.assertTrue(result["is_repo"])
            self.assertTrue(result["clean"] is False)
            self.assertFalse(result["detached"])
            self.assertEqual(result["branch"], "main")
            paths = {item["path"] for item in result["status"]}
            self.assertIn("notes.txt", paths)
            self.assertIn("new file.txt", paths)
            self.assertIn("renamed file.txt", paths)
            untracked = next(item for item in result["status"] if item["path"] == "new file.txt")
            self.assertTrue(untracked["untracked"])
            self.assertFalse(untracked["staged"])
            renamed = next(item for item in result["status"] if item["path"] == "renamed file.txt")
            self.assertEqual(renamed.get("old_path"), "old-name.txt")
            self.assertEqual(result["commits"][0]["subject"], "First commit")
            self.assertLessEqual(len(result["status_lines"]), 200)
            self.assertTrue(result["diff_stat"])

            diff = build_git_view(root, diff_path="notes.txt", limit=2)
            self.assertEqual(diff["diff_path"], "notes.txt")
            self.assertNotIn("super-secret-value-123456", diff["diff"])
            self.assertNotIn("API_KEY", diff["diff"])
            self.assertIn("[redacted]", diff["diff"])

            untracked_diff = build_git_view(root, diff_path="new file.txt")
            self.assertTrue(untracked_diff["diff_untracked"])
            self.assertIn("+fresh line", untracked_diff["diff"])

            with self.assertRaises(GitViewError):
                build_git_view(root, diff_path="../../outside.txt")

    def test_diff_is_capped_and_detached_head_is_reported(self) -> None:
        if not shutil.which("git"):
            self.skipTest("git is not installed")
        with tempfile.TemporaryDirectory(prefix="offgrid-git-cap-") as tmp:
            root = Path(tmp)
            _init_repo(root)
            (root / "big.txt").write_text("start\n", encoding="utf-8")
            _git(root, "add", "big.txt")
            _git(root, "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "Start")
            (root / "big.txt").write_text("line\n" * 6000, encoding="utf-8")
            result = build_git_view(root, diff_path="big.txt")
            self.assertTrue(result["diff_truncated"])
            self.assertLessEqual(len(result["diff"]), 20_000)
            self.assertIn("[diff truncated]", result["diff"])

            head = _git(root, "rev-parse", "HEAD").stdout.strip()
            _git(root, "checkout", "--detach", head)
            detached = build_git_view(root)
            self.assertTrue(detached["detached"])


def _init_repo(root: Path) -> None:
    _git(root, "init", "-b", "main")


if __name__ == "__main__":
    unittest.main()
