"""Parity tests for the offgrid-tree-v1 code embedded in the launchers.

Set ``OFFGRID_TEST_POWERSHELL`` to force the host used by the PowerShell
parity tests.  Windows CI points this at the Windows PowerShell 5.1 executable
that ``launch/offgrid.bat`` actually invokes.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from offgrid import runtime_identity


REPO_ROOT = Path(__file__).resolve().parents[1]
SHELL_BOOTSTRAP = REPO_ROOT / "launch" / "bootstrap.sh"
POWERSHELL_BOOTSTRAP = REPO_ROOT / "launch" / "bootstrap.ps1"
POWERSHELL_ENV = "OFFGRID_TEST_POWERSHELL"
POWERSHELL = os.environ.get(POWERSHELL_ENV) or shutil.which("pwsh") or shutil.which(
    "powershell"
)


def make_fixture(root: Path) -> None:
    """Create one deterministic tree used by every launcher."""
    root.mkdir(parents=True, exist_ok=True)

    files = {
        "README.md": b"fixture readme\n",
        "run.sh": b"#!/bin/sh\necho run\n",
        "runtime-tool.exe": b"windows executable\n",
        "runtime-tool.bat": b"@echo off\n",
        "group-exec.sh": b"group executable\n",
        "caf\u00e9.txt": b"unicode name\n",
        "\ue000.txt": b"high BMP name\n",
        "\U0001f600.txt": b"non-BMP name\n",
        "plain.txt": b"plain\n",
        "empty": b"",
        "notes with space.txt": b"spaces are allowed\n",
        ".hidden": b"hidden\n",
        ".offgrid-runtime.json": b'{"local": "metadata"}\n',
        "old.pyc": b"bytecode\n",
        "old.pyo": b"bytecode\n",
        "lib/helper.py": b"def helper():\n    return 2\n",
        "lib/.offgrid-runtime.json": b'{"nested": "metadata"}\n',
        "lib/__pycache__/helper.cpython-312.pyc": b"cached\n",
        "zeta/asset.bin": b"\x00\x01\x02\xff",
        "zeta/nested/deep.txt": b"deep\n",
    }
    for relative, data in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        if relative == "run.sh":
            path.chmod(0o755)
        elif relative == "group-exec.sh":
            # Only the group execute bit is set; checking test -x as the owner
            # would incorrectly say this is non-executable.
            path.chmod(0o654)
        else:
            path.chmod(0o644)

    # PowerShell reports hard links with LinkType=HardLink, but they are
    # regular files and must not be treated as symlinks.
    try:
        os.link(root / "README.md", root / "README-hardlink.md")
    except OSError:
        pass

    # A relative file symlink is part of the tree, not followed as a file.
    try:
        (root / "latest").symlink_to("run.sh")
        (root / "lib" / "readme-link").symlink_to("../README.md")
    except (OSError, NotImplementedError):
        # Windows without developer mode cannot create symlinks.  The caller
        # still exercises all non-symlink behavior.
        pass

    # Mtimes and ownership are local metadata and must not affect the digest.
    os.utime(root / "README.md", (1, 1))
    os.utime(root / "plain.txt", (2, 2))


def digest_with_python(root: Path) -> str:
    return runtime_identity.tree_digest(root).digest


def run_powershell(*arguments: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            POWERSHELL,
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            *arguments,
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=120,
    )


def verify_with_shell(
    root: Path, digest: str, env=None
) -> subprocess.CompletedProcess:
    process_env = {**os.environ}
    if env:
        process_env.update(env)
    process_env["OFFGRID_RUNTIME_TREE_DIGEST"] = digest
    return subprocess.run(
        ["sh", str(SHELL_BOOTSTRAP), "--verify-only", str(root)],
        cwd=str(REPO_ROOT),
        env=process_env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def verify_with_powershell(root: Path, digest: str) -> subprocess.CompletedProcess:
    return run_powershell(
        "-File",
        str(POWERSHELL_BOOTSTRAP),
        "-VerifyOnly",
        "-RuntimePath",
        str(root),
        "-TreeDigest",
        digest,
    )


@unittest.skipIf(
    os.name == "nt",
    "the POSIX shell launcher uses POSIX execute-bit semantics",
)
@unittest.skipUnless(shutil.which("sh"), "POSIX sh is not installed")
class ShellBootstrapTreeDigestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "tree"
        make_fixture(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def test_embedded_digest_matches_python(self):
        expected = digest_with_python(self.root)
        result = verify_with_shell(self.root, expected)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(
        sys.platform == "darwin",
        "BSD stat/readlink/shasum behavior is macOS-specific",
    )
    def test_macos_bsd_tools_match_python(self):
        """Force the BSD stat/readlink/shasum branches on macOS."""
        expected = digest_with_python(self.root)
        result = verify_with_shell(
            self.root, expected, env={"PATH": "/usr/bin:/bin"}
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_local_metadata_is_excluded(self):
        before = digest_with_python(self.root)
        (self.root / ".offgrid-runtime.json").write_text(
            '{"different": true}\n', encoding="utf-8"
        )
        (self.root / "__pycache__").mkdir()
        (self.root / "__pycache__" / "generated.pyc").write_bytes(b"generated")
        self.assertEqual(digest_with_python(self.root), before)
        result = verify_with_shell(self.root, before)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(os.name == "posix", "POSIX execute bits are required")
    def test_executable_mode_changes_digest(self):
        before = digest_with_python(self.root)
        (self.root / "run.sh").chmod(0o644)
        after = digest_with_python(self.root)
        self.assertNotEqual(after, before)
        result = verify_with_shell(self.root, after)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_symlink_target_changes_digest(self):
        if not (self.root / "latest").is_symlink():
            self.skipTest("symlinks are unavailable")
        before = digest_with_python(self.root)
        (self.root / "latest").unlink()
        (self.root / "latest").symlink_to("plain.txt")
        after = digest_with_python(self.root)
        self.assertNotEqual(after, before)
        result = verify_with_shell(self.root, after)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_symlinked_directory_is_rejected(self):
        expected = digest_with_python(self.root)
        try:
            (self.root / "linked-dir").symlink_to("lib", target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlinks unavailable: {exc}")
        with self.assertRaises(runtime_identity.IdentityError):
            runtime_identity.tree_digest(self.root)
        self.assertNotEqual(verify_with_shell(self.root, expected).returncode, 0)


@unittest.skipUnless(POWERSHELL, "PowerShell is not installed")
class PowerShellBootstrapTreeDigestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "tree"
        make_fixture(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def test_embedded_digest_matches_python(self):
        if os.name == "nt":
            for name in ("runtime-tool.exe", "runtime-tool.bat"):
                self.assertTrue(
                    (self.root / name).stat().st_mode & 0o111,
                    f"CPython did not mark the {name} fixture executable",
                )
        expected = digest_with_python(self.root)
        result = verify_with_powershell(self.root, expected)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_local_metadata_is_excluded(self):
        before = digest_with_python(self.root)
        (self.root / ".offgrid-runtime.json").write_text(
            '{"different": true}\n', encoding="utf-8"
        )
        (self.root / "old.pyc").write_bytes(b"changed")
        self.assertEqual(digest_with_python(self.root), before)
        result = verify_with_powershell(self.root, before)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(os.name == "posix", "POSIX execute bits are required")
    def test_executable_mode_changes_digest(self):
        before = digest_with_python(self.root)
        (self.root / "run.sh").chmod(0o644)
        after = digest_with_python(self.root)
        self.assertNotEqual(after, before)
        result = verify_with_powershell(self.root, after)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_symlinked_directory_is_rejected(self):
        expected = digest_with_python(self.root)
        try:
            (self.root / "linked-dir").symlink_to("lib", target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlinks unavailable: {exc}")
        with self.assertRaises(runtime_identity.IdentityError):
            runtime_identity.tree_digest(self.root)
        self.assertNotEqual(
            verify_with_powershell(self.root, expected).returncode, 0
        )

    def test_symlink_target_changes_digest(self):
        if not (self.root / "latest").is_symlink():
            self.skipTest("symlinks are unavailable")
        before = digest_with_python(self.root)
        (self.root / "latest").unlink()
        (self.root / "latest").symlink_to("plain.txt")
        after = digest_with_python(self.root)
        self.assertNotEqual(after, before)
        result = verify_with_powershell(self.root, after)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
