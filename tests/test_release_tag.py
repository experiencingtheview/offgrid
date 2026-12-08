"""The release tag gate refuses anything that is not signed and on main."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "verify_release_tag.py"
BASE_REF = "refs/remotes/origin/main"


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=check,
        capture_output=True,
        text=True,
    )


@unittest.skipUnless(shutil.which("ssh-keygen"), "needs ssh-keygen for signed tags")
class ReleaseTagGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.repo = Path(self.temp.name)
        _git(self.repo, "init", "-q")
        _git(self.repo, "config", "user.email", "release@example.invalid")
        _git(self.repo, "config", "user.name", "Release Test")
        self.key = self.repo / "tag_key"
        subprocess.run(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(self.key)],
            check=True,
            capture_output=True,
        )
        _git(self.repo, "config", "gpg.format", "ssh")
        _git(self.repo, "config", "user.signingkey", str(self.key))
        (self.repo / "file.txt").write_text("one\n", encoding="utf-8")
        _git(self.repo, "add", "file.txt")
        _git(self.repo, "commit", "-qm", "initial")
        _git(self.repo, "update-ref", BASE_REF, "HEAD")
        self.initial = _git(self.repo, "rev-parse", "HEAD").stdout.strip()
        self.verification = self.repo / "verification.json"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _verification(self, verified: bool, reason: str = "valid") -> Path:
        self.verification.write_text(
            json.dumps({"verification": {"verified": verified, "reason": reason}}),
            encoding="utf-8",
        )
        return self.verification

    def _run(self, tag: str, verification: Optional[Path] = None):
        return subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                tag,
                "--repo",
                str(self.repo),
                "--base-ref",
                BASE_REF,
                "--verification-json",
                str(verification or self._verification(True)),
                "--json",
            ],
            capture_output=True,
            text=True,
        )

    def _signed_tag(self, tag: str) -> None:
        _git(self.repo, "tag", "-s", tag, "-m", f"release {tag}")

    def test_signed_tag_on_main_passes(self) -> None:
        self._signed_tag("v0.1.0")
        completed = self._run("v0.1.0")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        report = json.loads(completed.stdout)
        self.assertTrue(report["verified"])
        self.assertEqual(report["commit"], self.initial)
        self.assertTrue(report["tag_object"])

    def test_annotated_but_unsigned_tag_is_refused(self) -> None:
        _git(self.repo, "tag", "-a", "v0.1.1", "-m", "unsigned")
        completed = self._run("v0.1.1")
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("no signature", completed.stderr)

    def test_lightweight_tag_is_refused(self) -> None:
        _git(self.repo, "tag", "v0.1.2")
        completed = self._run("v0.1.2")
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("lightweight", completed.stderr)

    def test_github_unverified_signature_is_refused(self) -> None:
        self._signed_tag("v0.1.3")
        completed = self._run("v0.1.3", self._verification(False, "unknown key"))
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("unknown key", completed.stderr)

    def test_tag_on_a_side_branch_is_refused(self) -> None:
        _git(self.repo, "checkout", "-q", "-b", "side")
        (self.repo / "side.txt").write_text("side\n", encoding="utf-8")
        _git(self.repo, "add", "side.txt")
        _git(self.repo, "commit", "-qm", "side")
        self._signed_tag("v0.1.4")
        completed = self._run("v0.1.4")
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("not an ancestor", completed.stderr)

    def test_tag_not_at_head_is_refused(self) -> None:
        self._signed_tag("v0.1.5")
        (self.repo / "after.txt").write_text("after\n", encoding="utf-8")
        _git(self.repo, "add", "after.txt")
        _git(self.repo, "commit", "-qm", "after")
        completed = self._run("v0.1.5")
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("HEAD", completed.stderr)
        self.assertIn("tagged commit", completed.stderr)

    def test_missing_base_ref_is_refused(self) -> None:
        self._signed_tag("v0.1.6")
        _git(self.repo, "update-ref", "-d", BASE_REF)
        completed = self._run("v0.1.6")
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("base ref", completed.stderr)

    def test_missing_tag_is_refused(self) -> None:
        completed = self._run("v9.9.9")
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("does not exist", completed.stderr)

    def test_unsafe_tag_name_is_refused(self) -> None:
        completed = self._run("refs/heads/main")
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("invalid release tag", completed.stderr)


if __name__ == "__main__":
    unittest.main()
