import hashlib
import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from offgrid import launch, runtime_identity

REPO_ROOT = Path(__file__).resolve().parent.parent
POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")


class LaunchCommandTests(unittest.TestCase):
    def test_no_args_starts_easy_setup(self):
        with patch("offgrid.launch.cli_main", return_value=0) as cli:
            self.assertEqual(launch.main([]), 0)
        cli.assert_called_once_with(["easy"])

    def test_explicit_command_passes_through(self):
        with patch("offgrid.launch.cli_main", return_value=7) as cli:
            self.assertEqual(launch.main(["doctor", "--json"]), 7)
        cli.assert_called_once_with(["doctor", "--json"])


class ShellLauncherTests(unittest.TestCase):
    def test_root_launchers_exist(self):
        for name in ("OffGrid.sh", "OffGrid.command", "OffGrid.bat"):
            self.assertTrue((REPO_ROOT / name).is_file(), name)

    def test_windows_launcher_uses_private_runtime_and_bootstraps(self):
        launcher = (REPO_ROOT / "launch" / "offgrid.bat").read_text(encoding="utf-8")
        # Probe every command with `call` so a test shim can return.
        for expected in (
            "call py -3",
            "call python",
            "call python3",
            "bootstrap.ps1",
            "runtime\\python\\python.exe",
            "goto old_python",
            "goto no_python",
            'set "PYARGS="',
            "easy",
            "pause",
        ):
            self.assertIn(expected, launcher)
        top = (REPO_ROOT / "OffGrid.bat").read_text(encoding="utf-8")
        self.assertIn("launch\\offgrid.bat", top)
        self.assertIn("Extract the whole zip", top)

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    def test_termux_launcher_installs_native_engine_and_starts_setup(self):
        path = REPO_ROOT / "scripts" / "termux_setup.sh"
        self.assertTrue(path.is_file())
        self.assertTrue(os.access(path, os.X_OK))
        text = path.read_text(encoding="utf-8")
        for expected in (
            "TERMUX_VERSION",
            "pkg install -y python",
            "pkg install -y llama-cpp",
            "command -v llama-server",
            "exec sh \"$ROOT/OffGrid.sh\"",
        ):
            self.assertIn(expected, text)
        proc = subprocess.run(
            ["sh", "-n", str(path)], capture_output=True, text=True, timeout=20
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    @unittest.skipIf(os.environ.get("TERMUX_VERSION"), "already inside Termux")
    def test_termux_launcher_refuses_a_desktop_terminal(self):
        env = dict(os.environ)
        env.pop("TERMUX_VERSION", None)
        env.pop("PREFIX", None)
        proc = subprocess.run(
            ["sh", str(REPO_ROOT / "scripts" / "termux_setup.sh")],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("inside Termux", proc.stderr)

    def test_termux_shell_launcher_uses_the_system_engine(self):
        launcher = (REPO_ROOT / "launch" / "offgrid.sh").read_text(encoding="utf-8")
        self.assertIn("IS_TERMUX=0", launcher)
        self.assertIn("*com.termux*", launcher)
        self.assertIn('command -v llama-server', launcher)

    def test_bootstrap_files_validate_the_runtime(self):
        self.assertTrue((REPO_ROOT / "launch" / "bootstrap.sh").is_file())
        self.assertTrue((REPO_ROOT / "launch" / "bootstrap.ps1").is_file())
        shell = (REPO_ROOT / "launch" / "bootstrap.sh").read_text(encoding="utf-8")
        self.assertIn("runtime/python", shell)
        # The verifier runs before the first version probe of the private tree.
        self.assertLess(
            shell.index('verify_tree "$RUNTIME"'),
            shell.index('"$RUNTIME/bin/python3" -c'),
        )
        self.assertIn("$LASTEXITCODE", (REPO_ROOT / "launch" / "bootstrap.ps1").read_text(encoding="utf-8"))
        self.assertIn("sys.version_info", (REPO_ROOT / "launch" / "bootstrap.ps1").read_text(encoding="utf-8"))

    def test_shipped_python_tree_digests_cover_every_pinned_platform(self):
        table = (REPO_ROOT / "launch" / "python-tree-digests.txt").read_text(
            encoding="utf-8"
        )
        entries = {}
        for line in table.splitlines():
            if not line or line.startswith("#"):
                continue
            key, digest = line.split()
            self.assertRegex(digest, r"^[0-9a-f]{64}$")
            self.assertNotIn(key, entries, f"duplicate digest entry for {key}")
            entries[key] = digest
        self.assertEqual(
            set(entries),
            {
                "darwin-arm64",
                "darwin-x64",
                "linux-arm64",
                "linux-x64",
                "windows-arm64",
                "windows-x64",
            },
        )

    def test_shell_verifier_reads_runtime_without_executing_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            launch = root / "launch"
            launch.mkdir()
            shutil.copy2(REPO_ROOT / "launch" / "bootstrap.sh", launch / "bootstrap.sh")
            runtime = root / "runtime" / "python"
            (runtime / "bin").mkdir(parents=True)
            marker = root / "executed.txt"
            python = runtime / "bin" / "python3"
            python.write_text(
                "#!/bin/sh\nprintf ran > \"$OFFGRID_TEST_MARKER\"\nexit 0\n",
                encoding="utf-8",
            )
            python.chmod(0o755)
            expected = runtime_identity.tree_digest(runtime).digest
            env = {
                **os.environ,
                "OFFGRID_TEST_MARKER": str(marker),
                "OFFGRID_RUNTIME_TREE_DIGEST": expected,
            }

            proc = subprocess.run(
                ["sh", str(launch / "bootstrap.sh"), "--verify-only", str(runtime)],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertFalse(marker.exists(), "verification executed the private runtime")

            python.write_text("tampered\n", encoding="utf-8")
            proc = subprocess.run(
                ["sh", str(launch / "bootstrap.sh"), "--verify-only", str(runtime)],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("integrity check", proc.stderr)
            self.assertFalse(marker.exists(), "tampered runtime was executed")

    @unittest.skipUnless(os.name == "posix", "shell launchers are POSIX-only")
    def test_shell_bootstrap_does_not_execute_a_damaged_existing_runtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            launch = root / "launch"
            launch.mkdir()
            shutil.copy2(REPO_ROOT / "launch" / "bootstrap.sh", launch / "bootstrap.sh")
            old_marker = root / "old-executed.txt"
            new_marker = root / "new-executed.txt"
            runtime = root / "runtime" / "python"
            (runtime / "bin").mkdir(parents=True)
            old_python = runtime / "bin" / "python3"
            old_python.write_text(
                "#!/bin/sh\nprintf old > \"$OFFGRID_OLD_MARKER\"\nexit 0\n",
                encoding="utf-8",
            )
            old_python.chmod(0o755)

            valid = root / "valid" / "python"
            (valid / "bin").mkdir(parents=True)
            new_python = valid / "bin" / "python3"
            new_python.write_text(
                "#!/bin/sh\nprintf new > \"$OFFGRID_NEW_MARKER\"\nexit 0\n",
                encoding="utf-8",
            )
            new_python.chmod(0o755)
            expected = runtime_identity.tree_digest(valid).digest

            archive = root / ".downloads" / "python-runtime.tar.gz"
            archive.parent.mkdir(parents=True)
            with tarfile.open(archive, "w:gz") as tar:
                tar.add(valid, arcname="python")
            body = archive.read_bytes()
            env = {
                **os.environ,
                "OFFGRID_OLD_MARKER": str(old_marker),
                "OFFGRID_NEW_MARKER": str(new_marker),
                "OFFGRID_RUNTIME_SHA256": hashlib.sha256(body).hexdigest(),
                "OFFGRID_RUNTIME_TREE_DIGEST": expected,
            }
            proc = subprocess.run(
                ["sh", str(launch / "bootstrap.sh")],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertFalse(old_marker.exists(), "damaged runtime was executed")
            self.assertTrue(new_marker.exists(), "the verified runtime was not installed")

    def test_posix_launcher_rejects_a_tampered_private_runtime_before_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            launch = root / "launch"
            launch.mkdir()
            for name in ("offgrid.sh", "bootstrap.sh"):
                shutil.copy2(REPO_ROOT / "launch" / name, launch / name)
            (launch / "offgrid.sh").chmod(0o755)
            runtime = root / "runtime" / "python"
            (runtime / "bin").mkdir(parents=True)
            marker = root / "executed.txt"
            python = runtime / "bin" / "python3"
            python.write_text(
                "#!/bin/sh\nprintf ran > \"$OFFGRID_TEST_MARKER\"\nexit 0\n",
                encoding="utf-8",
            )
            python.chmod(0o755)
            env = {
                **os.environ,
                "PATH": f"{root / 'empty-bin'}{os.pathsep}/usr/bin{os.pathsep}/bin",
                "OFFGRID_TEST_MARKER": str(marker),
                # Deliberately mismatch the fake runtime tree.
                "OFFGRID_RUNTIME_TREE_DIGEST": "0" * 64,
                "OFFGRID_NO_SERVER": "1",
            }
            (root / "empty-bin").mkdir()
            proc = subprocess.run(
                ["sh", str(launch / "offgrid.sh"), "doctor"],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("integrity check", proc.stderr)
            self.assertFalse(marker.exists(), "launcher executed a tampered runtime")

    @unittest.skipUnless(POWERSHELL, "PowerShell is not installed")
    def test_powershell_verifier_reads_runtime_without_executing_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            launch = root / "launch"
            launch.mkdir()
            shutil.copy2(REPO_ROOT / "launch" / "bootstrap.ps1", launch / "bootstrap.ps1")
            runtime = root / "runtime" / "python"
            runtime.mkdir(parents=True)
            (runtime / "python.exe").write_text("not an executable here\n", encoding="utf-8")
            marker = root / "executed.txt"
            expected = runtime_identity.tree_digest(runtime).digest
            env = {
                **os.environ,
                "OFFGRID_TEST_MARKER": str(marker),
                "OFFGRID_RUNTIME_TREE_DIGEST": expected,
            }
            proc = subprocess.run(
                [
                    POWERSHELL,
                    "-NoLogo",
                    "-NoProfile",
                    "-NonInteractive",
                    "-File",
                    str(launch / "bootstrap.ps1"),
                    "-VerifyOnly",
                    "-RuntimePath",
                    str(runtime),
                ],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            self.assertFalse(marker.exists(), "PowerShell verification executed the runtime")

            (runtime / "python.exe").write_text("tampered\n", encoding="utf-8")
            proc = subprocess.run(
                [
                    POWERSHELL,
                    "-NoLogo",
                    "-NoProfile",
                    "-NonInteractive",
                    "-File",
                    str(launch / "bootstrap.ps1"),
                    "-VerifyOnly",
                    "-RuntimePath",
                    str(runtime),
                ],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertFalse(marker.exists(), "tampered runtime was executed")

    def test_windows_launcher_verifies_before_running_python(self):
        launcher = (REPO_ROOT / "launch" / "offgrid.bat").read_text(encoding="utf-8")
        self.assertIn("-VerifyOnly", launcher)
        self.assertLess(launcher.index("call :verify_private"), launcher.index(":check_python"))
        self.assertIn(":private_bad", launcher)

    def test_bootstraps_verify_resume_and_recover_from_interruptions(self):
        shell = (REPO_ROOT / "launch" / "bootstrap.sh").read_text(encoding="utf-8")
        for expected in (
            "-C -",
            "--retry",
            ".part",
            "EXPECTED_SHA256",
            "sha256sum",
            "shasum",
            "A partial download is kept",
            "Free at least 512 MB",
        ):
            self.assertIn(expected, shell)

        powershell = (REPO_ROOT / "launch" / "bootstrap.ps1").read_text(encoding="utf-8")
        for expected in (
            "HttpWebRequest",
            "AddRange",
            "Get-FileHash",
            "Start-Sleep",
            ".part",
            "ExpectedSha256",
            "A partial download is kept",
            "Free at least 512 MB",
        ):
            self.assertIn(expected, powershell)
        self.assertNotIn("$input", powershell)

    @unittest.skipUnless(os.name == "posix", "shell launchers are POSIX-only")
    def test_bootstrap_shell_parses_with_sh(self):
        proc = subprocess.run(
            ["sh", "-n", str(REPO_ROOT / "launch" / "bootstrap.sh")],
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_windows_ci_runs_the_first_run_smoke_test(self):
        workflow = (REPO_ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
        self.assertIn("windows_easy_bootstrap:", workflow)
        self.assertIn("tests/windows_easy_smoke.ps1", workflow)

    def test_macos_ci_runs_tree_digest_parity_with_bsd_tools(self):
        workflow = (REPO_ROOT / ".github" / "workflows" / "tests.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("macos_tree_digest:", workflow)
        self.assertIn("macOS BSD tree digest parity", workflow)
        start = workflow.index("macos_tree_digest:")
        end = workflow.find("\n  windows_tree_digest:", start)
        self.assertGreater(end, start)
        job = workflow[start:end]
        self.assertIn("macos-latest", job)
        self.assertIn("stat -f", job)
        self.assertIn("readlink", job)
        self.assertIn("shasum", job)
        self.assertIn("PATH=/usr/bin:/bin", job)
        self.assertIn(
            "tests.test_tree_digest_launchers.ShellBootstrapTreeDigestTests", job
        )

    def test_windows_ci_runs_tree_digest_parity_under_bootstrap_powershell(self):
        workflow = (REPO_ROOT / ".github" / "workflows" / "tests.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("windows_tree_digest:", workflow)
        self.assertIn("Windows PowerShell tree digest parity", workflow)
        start = workflow.index("windows_tree_digest:")
        end = workflow.find("\n  windows_desktop:", start)
        self.assertGreater(end, start)
        job = workflow[start:end]
        self.assertIn("Get-Command powershell.exe", job)
        self.assertIn("5.1.", job)
        self.assertIn("OFFGRID_TEST_POWERSHELL", job)
        self.assertIn("tests.test_tree_digest_launchers", job)

    def test_windows_ci_executes_the_launcher_without_python(self):
        workflow = (REPO_ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
        self.assertIn("windows_launcher_no_python:", workflow)
        self.assertIn("Windows launcher without Python", workflow)
        self.assertIn("tests/windows_launcher_no_python.ps1", workflow)
        start = workflow.index("windows_launcher_no_python:")
        end = workflow.find("\n  windows_easy_bootstrap:", start)
        self.assertGreater(end, start)
        job = workflow[start:end]
        self.assertNotIn("setup-python", job)
        script = (REPO_ROOT / "tests" / "windows_launcher_no_python.ps1").read_text(encoding="utf-8")
        for expected in (
            "call `\"$Launcher`\" < nul",
            "launch\\offgrid.bat is missing",
            "first run needs a private Python runtime",
            "bootstrap-ran.txt",
            "runtime\\python\\python.exe",
            "models",
            "OFFGRID_ENDPOINT",
            "OFFGRID_NO_SERVER",
        ):
            self.assertIn(expected, script)

    def test_windows_ci_proves_a_tampered_private_runtime_is_never_executed(self):
        workflow = (
            REPO_ROOT / ".github" / "workflows" / "tests.yml"
        ).read_text(encoding="utf-8")
        self.assertIn("tests/windows_launcher_runtime_tamper.ps1", workflow)
        start = workflow.index("windows_launcher:")
        end = workflow.index("\n  windows_launcher_no_python:", start)
        self.assertGreater(end, start)
        job = workflow[start:end]
        self.assertIn("tests/windows_launcher_runtime_tamper.ps1", job)

        script = (
            REPO_ROOT / "tests" / "windows_launcher_runtime_tamper.ps1"
        ).read_text(encoding="utf-8")
        for expected in (
            "OFFGRID_TEST_MARKER",
            "runtime_identity",
            "python-tree-digests.txt",
            "OffGrid.bat",
            "Add-Content",
            "private Python runtime failed its integrity check",
            "python.exe",
        ):
            self.assertIn(expected, script)

    def test_linux_smoke_isolates_the_runner_python(self):
        script = (REPO_ROOT / "tests" / "linux_easy_smoke.sh").read_text(encoding="utf-8")
        # The Ubuntu runner has Python in /usr/bin, and /bin is normally a
        # symlink to it, so neither directory may remain on PATH.
        self.assertIn('PATH="$BIN"', script)
        self.assertNotIn('PATH="$BIN:/bin"', script)
        self.assertIn("for name in python python3 py", script)

    def test_portable_ci_builds_extracts_and_runs_the_release_zip(self):
        workflow = (REPO_ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
        self.assertIn("portable_easy_bootstrap:", workflow)
        self.assertIn("Portable release setup on ${{ matrix.os }}", workflow)

        package_start = workflow.index("  package:")
        package_end = workflow.index("\n  portable_easy_bootstrap:", package_start)
        package = workflow[package_start:package_end]
        self.assertIn("actions/upload-artifact@v4", package)
        self.assertIn("name: offgrid-portable-zip", package)
        self.assertIn("path: /tmp/offgrid-portable.zip", package)
        self.assertIn("Verify the install manifest", package)
        self.assertIn("/tmp/offgrid-venv/bin/python", package)
        self.assertIn("from offgrid.install_manifest import verify_zip", package)
        self.assertIn("installed-wheel bundle manifest verified", package)
        self.assertLess(
            package.index("offgrid distribute"),
            package.index("from offgrid.install_manifest import verify_zip"),
        )
        self.assertLess(
            package.index("from offgrid.install_manifest import verify_zip"),
            package.index("actions/upload-artifact@v4"),
        )

        start = workflow.index("portable_easy_bootstrap:")
        end = workflow.index("\n  platform-smoke:", start)
        job = workflow[start:end]
        self.assertIn("needs: package", job)
        self.assertIn("matrix.os", job)
        self.assertIn("launcher: linux", job)
        self.assertIn("launcher: macos", job)
        self.assertIn("launcher: windows", job)
        self.assertIn("actions/download-artifact@v4", job)
        self.assertIn("name: offgrid-portable-zip", job)
        self.assertIn("tests/portable_zip_smoke.sh", job)
        self.assertIn("tests/portable_zip_smoke.ps1", job)
        self.assertNotIn("setup-python", job)
        self.assertIn("OFFGRID_ENDPOINT", job)
        self.assertIn("OFFGRID_NO_SERVER", job)
        self.assertIn("PORTABLE_EASY_RESULT", workflow)

        posix = (REPO_ROOT / "tests" / "portable_zip_smoke.sh").read_text(encoding="utf-8")
        for expected in (
            "unzip",
            "OffGrid.sh",
            "OffGrid.command",
            "launch/offgrid.sh",
            "offgrid.pyz",
            "-x \"$ROOT/$relative\"",
            ".gguf",
            "linux_easy_smoke.sh",
            "macos_easy_smoke.sh",
            'sh "$HERE/$SMOKE" "$ROOT"',
        ):
            self.assertIn(expected, posix)

        windows = (REPO_ROOT / "tests" / "portable_zip_smoke.ps1").read_text(encoding="utf-8")
        for expected in (
            "Expand-Archive",
            "ExternalAttributes",
            "OffGrid.bat",
            "launch\\offgrid.bat",
            "windows_easy_smoke.ps1",
            ".gguf",
            "runtime\\python",
        ):
            self.assertIn(expected, windows)

    def test_easy_smokes_accept_an_extracted_root(self):
        for name in ("macos_easy_smoke.sh", "linux_easy_smoke.sh"):
            script = (REPO_ROOT / "tests" / name).read_text(encoding="utf-8")
            self.assertIn('ROOT=$(cd "${1:-$HERE/..}" && pwd)', script)

    @unittest.skipUnless(os.name == "posix", "shell launchers are POSIX-only")
    def test_smoke_scripts_parse_with_sh(self):
        for name in (
            "macos_easy_smoke.sh",
            "linux_easy_smoke.sh",
            "portable_zip_smoke.sh",
        ):
            proc = subprocess.run(
                ["sh", "-n", str(REPO_ROOT / "tests" / name)],
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(proc.returncode, 0, f"{name}: {proc.stderr}")

    @unittest.skipUnless(os.name == "posix", "shell launchers are POSIX-only")
    def test_launcher_defaults_to_easy_and_passes_arguments(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(REPO_ROOT / "launch", root / "launch")
            shutil.copy2(REPO_ROOT / "OffGrid.sh", root / "OffGrid.sh")
            (root / "OffGrid.sh").chmod(0o755)
            (root / "launch" / "offgrid.sh").chmod(0o755)

            bin_dir = root / "bin"
            bin_dir.mkdir()
            record = root / "args.txt"
            fake = bin_dir / "python3"
            fake.write_text(
                "#!/bin/sh\nprintf '%s\\n' \"$@\" > \"$OFFGRID_TEST_ARGS\"\n",
                encoding="utf-8",
            )
            fake.chmod(0o755)
            env = {
                **os.environ,
                "PATH": f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin",
                "OFFGRID_NO_SERVER": "1",
                "OFFGRID_TEST_ARGS": str(record),
            }

            proc = subprocess.run(
                [str(root / "OffGrid.sh")],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(
                record.read_text(encoding="utf-8").splitlines(),
                ["-m", "offgrid", "easy"],
            )

            proc = subprocess.run(
                [str(root / "OffGrid.sh"), "doctor"],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(
                record.read_text(encoding="utf-8").splitlines(),
                ["-m", "offgrid", "doctor"],
            )
