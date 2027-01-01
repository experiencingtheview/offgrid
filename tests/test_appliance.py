"""Tests for the software-only appliance first-boot checklist and health check."""

import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from offgrid import appliance, cli, install_manifest
from offgrid.config import Config

ROOT = Path(__file__).resolve().parent.parent


def _run_cli(*args):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(args))
    return code, out.getvalue(), err.getvalue()


def _healthy_disk():
    return SimpleNamespace(free=4 * 1024 ** 3)


def _make_manifest_bundle(root):
    def write(relative, data, mode=0o644):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        path.chmod(mode)
        return path

    write("offgrid/__init__.py", b"")
    write("offgrid/cli.py", b"print('x')\n")
    write("launch/offgrid.sh", b"#!/bin/sh\n", 0o755)
    write("OffGrid.sh", b"#!/bin/sh\n", 0o755)
    write("OffGrid.command", b"#!/bin/sh\n", 0o755)
    write("OffGrid.bat", b"@echo off\n")
    write("README-FIRST.txt", b"start here\n")
    write("config.json", b"{}\n")
    write("MODEL.txt", b"test.gguf\n")
    write(".offgrid/session", b"private\n")
    write("models/test.gguf", b"fake gguf")
    write("runtime/python/bin/python3", b"python binary", 0o755)
    write("runtime/llama/llama-server", b"llama binary", 0o755)
    fingerprint = {
        "schema": 1,
        "platform": "linux-x64",
        "version": "test-llama",
        "archive_sha256": "b" * 64,
        "binary_sha256": hashlib.sha256(b"llama binary").hexdigest(),
    }
    write(
        "runtime/llama/.offgrid-runtime.json",
        (json.dumps(fingerprint) + "\n").encode("utf-8"),
    )
    manifest = install_manifest.build_manifest(
        root,
        artifact_kind="full",
        platform="linux-x64",
        created="2026-01-02T03:04:05Z",
        model_hashes={"test.gguf": hashlib.sha256(b"fake gguf").hexdigest()},
    )
    install_manifest.write_manifest(root, manifest)


class ApplianceCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def _config(self):
        return Config(workspace=str(self.root))

    def _add_model(self):
        models = self.root / "models"
        models.mkdir(exist_ok=True)
        (models / "tiny.gguf").write_bytes(b"GGUF")

    def _write(self, relative, content):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def _checks(self, report):
        return {item["id"]: item for item in report["checks"]}

    def test_module_is_software_only_and_has_no_network_or_write_calls(self):
        source = (ROOT / "offgrid" / "appliance.py").read_text(encoding="utf-8")
        for banned in (
            "urllib",
            "http.client",
            "socket",
            "subprocess",
            "requests",
            "write_text",
            "mkdir",
            "unlink",
            "open(",
        ):
            self.assertNotIn(banned, source)
        self.assertIn("software_only", source)
        self.assertIn("hardware_checked", source)
        self.assertIn("does not test power, batteries, relays, sensors", appliance.HARDWARE_NOTE)
        self.assertIn("no network request", appliance.PRIVACY_NOTE)

    def test_healthy_software_slice_reports_no_hardware_claim(self):
        self._add_model()
        self._write(".offgrid.json", "{}\n")
        self._write(".offgrid/devices.json", '{"devices": []}\n')
        report = appliance.inspect(self.root, self._config(), disk_free_mb=4096)
        checks = self._checks(report)
        self.assertTrue(report["ok"])
        self.assertEqual(report["status"], "healthy")
        self.assertEqual(report["workspace"], str(self.root))
        self.assertEqual(report["writes"], [])
        self.assertTrue(report["software_only"])
        self.assertFalse(report["hardware_checked"])
        self.assertIn("does not test power, batteries, relays, sensors", report["note"])
        self.assertEqual(
            set(checks),
            {"python", "workspace", "config", "install", "local-model", "disk", "home"},
        )
        self.assertEqual(checks["python"]["status"], "pass")
        self.assertEqual(checks["workspace"]["status"], "pass")
        self.assertEqual(checks["config"]["status"], "pass")
        self.assertEqual(checks["install"]["status"], "optional")
        self.assertEqual(checks["local-model"]["status"], "pass")
        self.assertIn("models/tiny.gguf", checks["local-model"]["detail"])
        self.assertEqual(checks["disk"]["status"], "pass")
        self.assertEqual(checks["home"]["status"], "pass")
        steps = {step["id"]: step for step in report["first_boot"]}
        self.assertEqual(steps["software"]["state"], "done")
        self.assertEqual(steps["model"]["state"], "done")
        self.assertEqual(steps["home"]["state"], "done")
        self.assertEqual(steps["phone"]["state"], "optional")
        self.assertIsNone(report["next_step"])
        self.assertFalse(any(item["status"] == "fail" for item in report["checks"]))

    def test_missing_model_warns_but_does_not_block(self):
        report = appliance.inspect(self.root, self._config(), disk_free_mb=4096)
        checks = self._checks(report)
        self.assertTrue(report["ok"])
        self.assertEqual(report["status"], "attention")
        self.assertEqual(report["summary"]["warnings"], 1)
        self.assertEqual(checks["local-model"]["status"], "warn")
        self.assertEqual(checks["config"]["status"], "optional")
        self.assertEqual(checks["install"]["status"], "optional")
        self.assertEqual(report["next_step"]["id"], "model")
        self.assertEqual(report["next_step"]["command"], "offgrid setup")

        with patch.object(appliance.shutil, "disk_usage", return_value=_healthy_disk()):
            code, out, err = _run_cli(
                "appliance", "check", "--workspace", str(self.root), "--json"
            )
            self.assertEqual(code, 0, err)
            payload = json.loads(out)
            self.assertEqual(payload["action"], "check")
            self.assertEqual(payload["exit_code"], 0)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["status"], "attention")
            code, out, err = _run_cli(
                "appliance",
                "check",
                "--workspace",
                str(self.root),
                "--strict",
                "--json",
            )
            self.assertEqual(code, 1, err)
            payload = json.loads(out)
            self.assertTrue(payload["strict"])
            self.assertEqual(payload["exit_code"], 1)
            self.assertEqual(payload["status"], "attention")

    def test_invalid_config_and_broken_manifest_block_plainly(self):
        self._write(".offgrid.json", "{not json")
        self._write("install-manifest.json", "{broken")
        report = appliance.inspect(self.root, self._config(), disk_free_mb=4096)
        checks = self._checks(report)
        self.assertFalse(report["ok"])
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(checks["config"]["status"], "fail")
        self.assertIn(".offgrid.json", checks["config"]["detail"])
        self.assertTrue(checks["config"]["fix"])
        self.assertEqual(checks["install"]["status"], "fail")
        self.assertIn("install-manifest.json", checks["install"]["detail"])
        self.assertTrue(checks["install"]["fix"])
        self.assertEqual(report["next_step"]["id"], "software")

        with patch.object(appliance.shutil, "disk_usage", return_value=_healthy_disk()):
            code, out, err = _run_cli(
                "appliance", "check", "--workspace", str(self.root), "--json"
            )
            self.assertEqual(code, 1, err)
            payload = json.loads(out)
            self.assertEqual(payload["exit_code"], 1)
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["status"], "blocked")
            code, out, err = _run_cli(
                "appliance", "setup", "--workspace", str(self.root)
            )
            self.assertEqual(code, 0, err)
            self.assertIn("Status: blocked", out)
            self.assertIn("Next: Prepare the OffGrid software", out)
            self.assertNotIn("All required first-boot steps are done", out)

    def test_install_manifest_is_verified_when_present(self):
        self._write("install-manifest.json", "{}")
        verified = SimpleNamespace(ok=True, checked_files=2, errors=())
        with patch.object(appliance, "load_manifest", return_value={}), patch.object(
            appliance, "verify_manifest", return_value=verified
        ) as verify:
            report = appliance.inspect(self.root, self._config(), disk_free_mb=4096)
        checks = self._checks(report)
        self.assertEqual(checks["install"]["status"], "pass")
        self.assertIn("2 install file(s)", checks["install"]["detail"])
        verify.assert_called_once()
        kwargs = verify.call_args.kwargs
        self.assertTrue(kwargs["check_hashes"])
        self.assertFalse(kwargs["check_assets"])
        self.assertFalse(kwargs["check_required_assets"])

        broken = SimpleNamespace(
            ok=False, checked_files=2, errors=("SHA-256 mismatch: offgrid/cli.py",)
        )
        with patch.object(appliance, "load_manifest", return_value={}), patch.object(
            appliance, "verify_manifest", return_value=broken
        ):
            report = appliance.inspect(self.root, self._config(), disk_free_mb=4096)
        checks = self._checks(report)
        self.assertEqual(checks["install"]["status"], "fail")
        self.assertIn("SHA-256 mismatch", checks["install"]["detail"])
        self.assertEqual(report["status"], "blocked")

    def test_corrupt_or_invalid_device_registry_is_not_healthy(self):
        self._add_model()
        self._write(".offgrid/devices.json", "{broken")
        report = appliance.inspect(self.root, self._config(), disk_free_mb=4096)
        checks = self._checks(report)
        self.assertEqual(checks["home"]["status"], "fail")
        self.assertIn("could not read", checks["home"]["detail"].lower())
        self.assertFalse(report["ok"])
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["summary"]["failed"], 1)
        with patch.object(appliance.shutil, "disk_usage", return_value=_healthy_disk()):
            code, out, err = _run_cli(
                "appliance", "setup", "--workspace", str(self.root)
            )
        self.assertEqual(code, 0, err)
        self.assertIn("Status: blocked", out)
        self.assertIn("Next: fix the failed checks above", out)

        self._write(
            ".offgrid/devices.json",
            json.dumps(
                {
                    "devices": [
                        {"name": "bad", "adapter": "no-such-adapter", "points": []}
                    ]
                }
            ),
        )
        report = appliance.inspect(self.root, self._config(), disk_free_mb=4096)
        checks = self._checks(report)
        self.assertEqual(checks["home"]["status"], "fail")
        self.assertIn("has problems", checks["home"]["detail"])
        self.assertEqual(report["status"], "blocked")

    def test_device_registry_validation_does_not_resolve_hosts(self):
        self._add_model()
        self._write(
            ".offgrid/devices.json",
            json.dumps(
                {
                    "devices": [
                        {
                            "name": "tank",
                            "adapter": "modbus",
                            "host": "tank.invalid",
                            "port": 502,
                            "points": [
                                {"name": "level", "kind": "sensor", "register": 0}
                            ],
                        }
                    ]
                }
            ),
        )
        with patch(
            "offgrid.devices._check_local_host",
            side_effect=AssertionError("host lookup must not run"),
        ) as check_host, patch(
            "socket.getaddrinfo", side_effect=AssertionError("DNS must not run")
        ):
            report = appliance.inspect(self.root, self._config(), disk_free_mb=4096)
        checks = self._checks(report)
        self.assertEqual(checks["home"]["status"], "pass")
        self.assertIn("1 device(s)", checks["home"]["detail"])
        check_host.assert_not_called()

    def test_real_install_manifest_passes_then_tampering_fails(self):
        _make_manifest_bundle(self.root)
        report = appliance.inspect(self.root, self._config(), disk_free_mb=4096)
        checks = self._checks(report)
        self.assertEqual(checks["install"]["status"], "pass")
        self.assertIn("Install manifest verified", checks["install"]["detail"])
        self.assertEqual(report["status"], "healthy")

        (self.root / "offgrid" / "cli.py").write_bytes(b"tampered file contents\n")
        report = appliance.inspect(self.root, self._config(), disk_free_mb=4096)
        checks = self._checks(report)
        self.assertEqual(checks["install"]["status"], "fail")
        self.assertIn("offgrid/cli.py", checks["install"]["detail"])
        self.assertEqual(report["status"], "blocked")
        self.assertFalse(report["ok"])

    def test_broken_manifest_symlink_is_not_treated_as_missing(self):
        manifest = self.root / "install-manifest.json"
        try:
            manifest.symlink_to(self.root / "missing-manifest.json")
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available here")
        report = appliance.inspect(self.root, self._config(), disk_free_mb=4096)
        checks = self._checks(report)
        self.assertEqual(checks["install"]["status"], "fail")
        self.assertIn("symlink", checks["install"]["detail"])
        self.assertEqual(report["status"], "blocked")

    def test_disk_thresholds_and_old_python_are_handled(self):
        self._add_model()
        config = self._config()
        warning = appliance.inspect(self.root, config, disk_free_mb=512)
        self.assertEqual(self._checks(warning)["disk"]["status"], "warn")
        self.assertEqual(warning["status"], "attention")
        self.assertTrue(warning["ok"])
        failed = appliance.inspect(self.root, config, disk_free_mb=64)
        self.assertEqual(self._checks(failed)["disk"]["status"], "fail")
        self.assertEqual(failed["status"], "blocked")
        self.assertFalse(failed["ok"])
        old = appliance.inspect(
            self.root, config, disk_free_mb=4096, python_version=(3, 8)
        )
        self.assertEqual(self._checks(old)["python"]["status"], "fail")
        self.assertIn("Python 3.8 is too old", self._checks(old)["python"]["detail"])
        self.assertEqual(old["status"], "blocked")

    def test_missing_workspace_is_reported_without_crashing(self):
        missing = self.root / "missing"
        config = Config(workspace=str(missing))
        report = appliance.inspect(missing, config)
        checks = self._checks(report)
        self.assertEqual(checks["workspace"]["status"], "fail")
        self.assertIn("does not exist", checks["workspace"]["detail"])
        self.assertEqual(checks["disk"]["status"], "optional")
        self.assertEqual(checks["config"]["status"], "optional")
        self.assertFalse(report["ok"])
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["first_boot"][0]["state"], "todo")
        code, out, err = _run_cli(
            "appliance", "check", "--workspace", str(missing), "--json"
        )
        self.assertEqual(code, 1, err)
        payload = json.loads(out)
        self.assertEqual(payload["exit_code"], 1)
        self.assertEqual(payload["status"], "blocked")

    def test_setup_and_first_boot_print_a_read_only_checklist(self):
        self._add_model()
        self._write(".offgrid.json", "{}\n")
        with patch.object(appliance.shutil, "disk_usage", return_value=_healthy_disk()):
            code, out, err = _run_cli(
                "appliance", "setup", "--workspace", str(self.root), "--json"
            )
            self.assertEqual(code, 0, err)
            payload = json.loads(out)
            self.assertEqual(payload["action"], "setup")
            self.assertEqual(payload["exit_code"], 0)
            self.assertEqual(payload["writes"], [])
            self.assertEqual(len(payload["first_boot"]), 4)
            self.assertFalse(payload["hardware_checked"])

            code, out, err = _run_cli(
                "appliance", "first-boot", "--workspace", str(self.root)
            )
            self.assertEqual(code, 0, err)
            for marker in (
                "First-boot checklist (read-only; nothing was changed)",
                "Prepare the OffGrid software",
                "Prepare a local model",
                "Software-only check",
                "does not test power, batteries, relays, sensors",
                "Software checks:",
                "Status: healthy",
            ):
                self.assertIn(marker, out)
            self.assertIn(
                "Nothing was written",
                _run_cli("appliance", "check", "--workspace", str(self.root))[1],
            )

    def test_help_lists_the_appliance_command(self):
        code, out, err = _run_cli()
        self.assertEqual(code, 0, err)
        self.assertIn("offgrid appliance", out)


if __name__ == "__main__":
    unittest.main()
