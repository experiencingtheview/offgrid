"""CLI coverage for the OffGrid follow-up commands."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from offgrid import cli


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class FollowupCliParserTests(unittest.TestCase):
    def test_commands_registered_in_help_and_commands_map(self):
        parser = cli.build_parser()
        for name in ("model-proof", "field-pack", "command-backup", "safety-eval"):
            with self.subTest(name=name):
                self.assertIn(name, cli.COMMANDS)
                self.assertIn(f"offgrid {name}", cli.HELP)
                self.assertTrue(callable(cli.COMMANDS[name]))
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as ctx:
                        parser.parse_args([name, "--help"])
                    self.assertEqual(ctx.exception.code, 0)

    def test_model_proof_defaults_and_flags(self):
        args = cli.build_parser().parse_args(["model-proof"])
        self.assertFalse(args.allow_download)
        self.assertEqual(args.model, "")
        self.assertFalse(args.json)
        args = cli.build_parser().parse_args(
            ["model-proof", "--model", "3b", "--allow-download", "--json"]
        )
        self.assertEqual(args.model, "3b")
        self.assertTrue(args.allow_download)
        self.assertTrue(args.json)

    def test_field_pack_flags(self):
        args = cli.build_parser().parse_args(
            [
                "field-pack",
                "build",
                "out.zip",
                "--source",
                "app",
                "--workspace",
                "ws",
                "--model",
                "one.gguf",
                "--library",
                "notes/a.md",
                "--library",
                "guides",
                "--version",
                "field-1",
            ]
        )
        self.assertEqual(args.action, "build")
        self.assertEqual(args.path, "out.zip")
        self.assertEqual(args.source, "app")
        self.assertEqual(args.workspace, "ws")
        self.assertEqual(args.model, ["one.gguf"])
        self.assertEqual(args.library, ["notes/a.md", "guides"])
        self.assertEqual(args.version, "field-1")
        self.assertFalse(args.allow_locked)
        args = cli.build_parser().parse_args(
            ["field-pack", "install", "out.zip", "--allow-locked"]
        )
        self.assertTrue(args.allow_locked)
        args = cli.build_parser().parse_args(
            [
                "field-pack",
                "update",
                "pack.zip",
                "--source",
                "app",
                "--version",
                "field-2",
                "--dry-run",
                "--no-runtime",
                "--library",
                "notes/a.md",
            ]
        )
        self.assertEqual(args.action, "update")
        self.assertEqual(args.source, "app")
        self.assertEqual(args.version, "field-2")
        self.assertTrue(args.dry_run)
        self.assertTrue(args.no_runtime)
        self.assertEqual(args.library, ["notes/a.md"])
        args = cli.build_parser().parse_args(
            ["field-pack", "update", "pack.zip", "--source", "app", "--no-library"]
        )
        self.assertTrue(args.no_library)
        args = cli.build_parser().parse_args(
            [
                "field-pack",
                "sign",
                "pack.zip",
                "--key",
                "field.key",
                "--trust-key",
                "KEY=" + "ab" * 32,
                "--replace",
            ]
        )
        self.assertEqual(args.action, "sign")
        self.assertEqual(args.sign_key, "field.key")
        self.assertEqual(args.trust_key, ["KEY=" + "ab" * 32])
        self.assertTrue(args.replace)
        args = cli.build_parser().parse_args(
            [
                "field-pack",
                "update",
                "pack.zip",
                "--source",
                "app",
                "--sign-key",
                "field.key",
                "--allow-unsigned",
                "--no-previous",
                "--require-signature",
            ]
        )
        self.assertEqual(args.sign_key, "field.key")
        self.assertTrue(args.allow_unsigned)
        self.assertTrue(args.no_previous)
        self.assertTrue(args.require_signature)
        args = cli.build_parser().parse_args(["field-pack", "rollback", "pack.zip"])
        self.assertEqual(args.action, "rollback")

    def test_command_backup_has_no_passphrase_argument(self):
        parser = cli.build_parser()
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                parser.parse_args(
                    ["command-backup", "inspect", "backup.ogcb", "--passphrase", "secret"]
                )
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                parser.parse_args(
                    [
                        "command-backup",
                        "inspect",
                        "backup.ogcb",
                        "--passphrase-file",
                        "p.txt",
                        "--passphrase-env",
                        "PASS",
                    ]
                )
        args = parser.parse_args(
            ["command-backup", "create", "backup.ogcb", "--passphrase-file", "p.txt"]
        )
        self.assertEqual(args.action, "create")
        self.assertEqual(args.passphrase_file, "p.txt")
        self.assertFalse(args.allow_locked)
        args = parser.parse_args(
            ["command-backup", "restore", "backup.ogcb", "--yes", "--allow-locked"]
        )
        self.assertTrue(args.allow_locked)
        args = parser.parse_args(
            ["command-backup", "drill", "backup.ogcb", "--keep"]
        )
        self.assertEqual(args.action, "drill")
        self.assertTrue(args.keep)
        self.assertFalse(args.yes)

    def test_library_manual_actions_and_flags(self):
        args = cli.build_parser().parse_args(
            ["library", "import", "manual.txt", "--title", "Field Manual", "--json"]
        )
        self.assertEqual(args.action, "import")
        self.assertEqual(args.terms, ["manual.txt"])
        self.assertEqual(args.title, "Field Manual")
        self.assertTrue(args.json)
        args = cli.build_parser().parse_args(
            ["library", "manual-read", "m-123", "--offset", "4", "--limit", "10"]
        )
        self.assertEqual(args.action, "manual-read")
        self.assertEqual(args.offset, 4)
        self.assertEqual(args.limit, 10)


class _NoDownloadRuntime:
    instances = []

    def __init__(self, root, **kwargs):
        self.root = Path(root)
        self.state_dir = self.root / ".offgrid" / "command-center"
        self.calls = []
        _NoDownloadRuntime.instances.append(self)

    def status(self):
        return {
            "schema": 1,
            "state": "stopped",
            "needs_provision": True,
            "on_demand": True,
            "model_key": "0.5b",
            "model": "",
            "model_label": "Qwen 0.5B",
            "limits": {
                "ram_limit_gb": 8.0,
                "disk_limit_gb": 10.0,
                "model_gb_max": 2.0,
                "cpu_threads": 2,
            },
            "models": [
                {
                    "key": "0.5b",
                    "file": "qwen.gguf",
                    "label": "Qwen 0.5B",
                    "gb": 0.4,
                    "ram_gb": 2.0,
                }
            ],
        }

    def provision(self, *args, **kwargs):
        self.calls.append("provision")
        raise AssertionError("no download is allowed without --allow-download")

    def start(self, *args, **kwargs):
        self.calls.append("start")
        raise AssertionError("the model must not start when it is not installed")

    def stop(self):
        self.calls.append("stop")


class ModelProofCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        _NoDownloadRuntime.instances = []

    def test_proof_without_permission_never_downloads_or_starts(self):
        with mock.patch("offgrid.embedded_runtime.EmbeddedRuntime", _NoDownloadRuntime):
            code, out, err = _run(
                ["model-proof", "--workspace", str(self.root), "--json"]
            )
        self.assertEqual(code, 1, err)
        payload = json.loads(out)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["reason"], "permission_required")
        self.assertEqual(len(_NoDownloadRuntime.instances), 1)
        self.assertEqual(_NoDownloadRuntime.instances[0].calls, [])

    def test_allow_download_and_model_key_are_passed_to_proof(self):
        card = {
            "ok": True,
            "reason": "passed",
            "fit": {"label": "Fits this laptop", "verdict": "good", "advice": []},
            "elapsed_seconds": {"chat": 1.2},
            "memory": {"observed_rss_gb": 0.5},
        }
        with mock.patch("offgrid.model_proof.run_model_proof", return_value=card) as proof:
            code, out, err = _run(
                [
                    "model-proof",
                    "--workspace",
                    str(self.root),
                    "--model",
                    "3B",
                    "--allow-download",
                    "--json",
                ]
            )
        self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(out)["ok"])
        proof.assert_called_once()
        kwargs = proof.call_args.kwargs
        self.assertEqual(kwargs.get("model_key"), "3b")
        self.assertTrue(kwargs.get("allow_download"))

    def test_missing_workspace_is_a_usage_error(self):
        missing = self.root / "missing"
        code, out, _err = _run(
            ["model-proof", "--workspace", str(missing), "--json"]
        )
        self.assertEqual(code, 2)
        self.assertIn("workspace does not exist", json.loads(out)["error"])


class FieldPackCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.app = self.root / "app"
        self.workspace = self.root / "workspace"
        (self.app / "runtime" / "llama").mkdir(parents=True)
        (self.app / "models").mkdir()
        (self.app / "runtime" / "llama" / "llama-server").write_text(
            "fake engine\n", encoding="utf-8"
        )
        (self.app / "models" / "tiny.gguf").write_bytes(b"GGUF tiny model")
        (self.workspace / "offgrid-library" / "notes").mkdir(parents=True)
        (self.workspace / "offgrid-library" / "notes" / "water.md").write_text(
            "Boil water for one minute at sea level.\n", encoding="utf-8"
        )
        self.usb = self.root / "usb"
        self.usb.mkdir()
        self.pack = self.usb / "field-pack.zip"

    def _build(self):
        code, out, err = _run(
            [
                "field-pack",
                "build",
                str(self.pack),
                "--source",
                str(self.app),
                "--workspace",
                str(self.workspace),
                "--version",
                "field-test-1",
                "--library",
                "notes/water.md",
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def test_build_verify_describe_and_list(self):
        built = self._build()
        self.assertTrue(self.pack.is_file())
        self.assertEqual(built["version"], "field-test-1")
        self.assertEqual(built["files"], 4)

        code, out, err = _run(["field-pack", "verify", str(self.pack), "--json"])
        self.assertEqual(code, 0, err)
        verified = json.loads(out)
        self.assertEqual(verified["files"], 4)

        code, out, err = _run(["field-pack", "describe", str(self.pack), "--json"])
        self.assertEqual(code, 0, err)
        described = json.loads(out)
        self.assertIn("tiny.gguf", described["models"])
        self.assertIn("notes/water.md", described["library"])

        code, out, err = _run(
            ["field-pack", "list", str(self.usb), "--verify", "--json"]
        )
        self.assertEqual(code, 0, err)
        listed = json.loads(out)
        self.assertEqual(len(listed), 1)
        self.assertTrue(listed[0]["valid"])

    def test_sign_verify_update_and_rollback_commands(self):
        from offgrid import _ed25519, release

        self._build()
        seed = bytes(range(32))
        public = _ed25519.public_key(seed)
        key_id = release.key_id_for_public_key(public)
        trust = key_id + "=" + public.hex()
        key_file = self.root / "field-signing.key"
        key_file.write_text(seed.hex() + "\n", encoding="ascii")
        if os.name == "posix":
            key_file.chmod(0o600)

        code, out, err = _run(
            [
                "field-pack",
                "sign",
                str(self.pack),
                "--key",
                str(key_file),
                "--trust-key",
                trust,
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        signed = json.loads(out)
        self.assertTrue(signed["signed"])
        self.assertEqual(signed["signature_key_id"], key_id)

        code, out, err = _run(
            [
                "field-pack",
                "verify",
                str(self.pack),
                "--require-signature",
                "--trust-key",
                trust,
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        verified = json.loads(out)
        self.assertTrue(verified["signature_verified"])

        code, out, err = _run(
            [
                "field-pack",
                "update",
                str(self.pack),
                "--source",
                str(self.app),
                "--version",
                "field-test-2",
                "--no-runtime",
                "--no-models",
                "--sign-key",
                str(key_file),
                "--trust-key",
                trust,
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        updated = json.loads(out)
        self.assertTrue(updated["signed"])
        self.assertTrue(updated["previous"])

        code, out, err = _run(
            [
                "field-pack",
                "rollback",
                str(self.pack),
                "--require-signature",
                "--trust-key",
                trust,
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        rolled = json.loads(out)
        self.assertEqual(rolled["version"], "field-test-1")
        self.assertTrue(rolled["signature_verified"])

    def test_install_with_yes_preserves_state_and_writes_files(self):
        self._build()
        target_app = self.root / "target-app"
        target_workspace = self.root / "target-workspace"
        target_app.mkdir()
        target_workspace.mkdir()
        state = target_workspace / ".offgrid" / "command-center" / "learning.json"
        state.parent.mkdir(parents=True)
        state.write_text('{"keep": true}\n', encoding="utf-8")

        code, out, err = _run(
            [
                "field-pack",
                "install",
                str(self.pack),
                "--app",
                str(target_app),
                "--workspace",
                str(target_workspace),
                "--yes",
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertTrue(report["ok"])
        self.assertTrue((target_app / "models" / "tiny.gguf").is_file())
        self.assertTrue((target_app / "runtime" / "llama" / "llama-server").is_file())
        self.assertTrue(
            (target_workspace / "offgrid-library" / "notes" / "water.md").is_file()
        )
        self.assertEqual(state.read_text(encoding="utf-8"), '{"keep": true}\n')

    def test_install_needs_yes_unless_dry_run(self):
        self._build()
        target_app = self.root / "target-app"
        target_app.mkdir()
        with mock.patch("offgrid.cli.sys.stdin", io.StringIO("")):
            code, out, _err = _run(
                [
                    "field-pack",
                    "install",
                    str(self.pack),
                    "--app",
                    str(target_app),
                    "--workspace",
                    str(target_app),
                    "--json",
                ]
            )
        self.assertEqual(code, 2)
        self.assertIn("--yes", json.loads(out)["error"])
        self.assertFalse((target_app / "models").exists())

        code, out, err = _run(
            [
                "field-pack",
                "install",
                str(self.pack),
                "--app",
                str(target_app),
                "--workspace",
                str(target_app),
                "--dry-run",
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(out)["dry_run"])
        self.assertFalse((target_app / "models").exists())

    def test_build_and_install_refuse_locked_workspace_unless_allowed(self):
        pack = self._build()
        lock_path = self.workspace / ".offgrid" / "command-center" / "private-lock.json"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_path.write_text(json.dumps({"enabled": True, "locked": True}), encoding="utf-8")
        out_pack = self.usb / "locked-build.zip"
        code, out, _err = _run(
            [
                "field-pack",
                "build",
                str(out_pack),
                "--source",
                str(self.app),
                "--workspace",
                str(self.workspace),
                "--no-models",
                "--json",
            ]
        )
        self.assertEqual(code, 1)
        self.assertIn("locked", json.loads(out)["error"].lower())
        self.assertIn("--allow-locked", json.loads(out)["error"])
        self.assertFalse(out_pack.exists())
        code, out, err = _run(
            [
                "field-pack",
                "build",
                str(out_pack),
                "--source",
                str(self.app),
                "--workspace",
                str(self.workspace),
                "--no-models",
                "--allow-locked",
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertTrue(out_pack.is_file())

        target_app = self.root / "locked-target-app"
        target_app.mkdir()
        (target_app / "runtime" / "llama").mkdir(parents=True)
        (target_app / "models").mkdir()
        target_lock = target_app / ".offgrid" / "command-center" / "private-lock.json"
        target_lock.parent.mkdir(parents=True)
        target_lock.write_text(json.dumps({"enabled": True, "locked": True}), encoding="utf-8")
        code, out, _err = _run(
            [
                "field-pack",
                "install",
                str(self.pack),
                "--app",
                str(target_app),
                "--workspace",
                str(target_app),
                "--yes",
                "--json",
            ]
        )
        self.assertEqual(code, 1)
        self.assertIn("locked", json.loads(out)["error"].lower())
        self.assertFalse((target_app / "models" / "tiny.gguf").exists())
        code, out, err = _run(
            [
                "field-pack",
                "install",
                str(self.pack),
                "--app",
                str(target_app),
                "--workspace",
                str(target_app),
                "--dry-run",
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(out)["dry_run"])
        code, out, err = _run(
            [
                "field-pack",
                "install",
                str(self.pack),
                "--app",
                str(target_app),
                "--workspace",
                str(target_app),
                "--yes",
                "--allow-locked",
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertTrue((target_app / "models" / "tiny.gguf").exists())

    def test_verify_missing_pack_reports_json_error(self):
        code, out, _err = _run(
            ["field-pack", "verify", str(self.root / "missing.zip"), "--json"]
        )
        self.assertEqual(code, 1)
        payload = json.loads(out)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["error"])

    def test_build_requires_output_path(self):
        code, out, _err = _run(["field-pack", "build", "--json"])
        self.assertEqual(code, 2)
        self.assertIn("usage", json.loads(out)["error"])

    def test_update_reuses_models_and_supports_dry_run(self):
        self._build()
        (self.app / "runtime" / "llama" / "llama-server").write_bytes(
            b"new engine\n"
        )
        (self.app / "models" / "tiny.gguf").write_bytes(b"changed model")
        code, out, err = _run(
            [
                "field-pack",
                "update",
                str(self.pack),
                "--source",
                str(self.app),
                "--version",
                "field-test-2",
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertFalse(payload["dry_run"])
        self.assertEqual(payload["version"], "field-test-2")
        self.assertEqual(payload["files"], 4)
        self.assertGreaterEqual(payload["changed"], 1)
        self.assertGreaterEqual(payload["reused"], 2)
        self.assertEqual(payload["removed"], 0)
        with zipfile.ZipFile(self.pack) as archive:
            self.assertEqual(
                archive.read("runtime/llama/llama-server"), b"new engine\n"
            )
            # No model flags: the old packed model stays even though the
            # source model changed.
            self.assertEqual(
                archive.read("models/tiny.gguf"), b"GGUF tiny model"
            )

        (self.app / "runtime" / "llama" / "llama-server").write_bytes(
            b"engine v3\n"
        )
        before = self.pack.read_bytes()
        code, out, err = _run(
            [
                "field-pack",
                "update",
                str(self.pack),
                "--source",
                str(self.app),
                "--dry-run",
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        preview = json.loads(out)
        self.assertTrue(preview["dry_run"])
        self.assertGreaterEqual(preview["changed"], 1)
        self.assertGreaterEqual(preview["reused"], 1)
        self.assertEqual(self.pack.read_bytes(), before)

    def test_update_no_library_removes_library_and_rejects_mix(self):
        self._build()
        before = self.pack.read_bytes()
        code, out, err = _run(
            [
                "field-pack",
                "update",
                str(self.pack),
                "--source",
                str(self.app),
                "--no-library",
                "--dry-run",
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        preview = json.loads(out)
        self.assertTrue(preview["dry_run"])
        self.assertIn("library/notes/water.md", preview["removed_paths"])
        self.assertEqual(self.pack.read_bytes(), before)
        code, out, err = _run(
            [
                "field-pack",
                "update",
                str(self.pack),
                "--source",
                str(self.app),
                "--no-library",
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["removed"], 1)
        self.assertIn("library/notes/water.md", payload["removed_paths"])
        with zipfile.ZipFile(self.pack) as archive:
            self.assertFalse(
                any(name.startswith("library/") for name in archive.namelist())
            )
        code, out, _err = _run(
            [
                "field-pack",
                "update",
                str(self.pack),
                "--source",
                str(self.app),
                "--no-library",
                "--library",
                "notes/water.md",
                "--json",
            ]
        )
        self.assertEqual(code, 2)
        self.assertIn("cannot be combined", json.loads(out)["error"])

    def test_no_library_updates_folder_pack_and_build_rejects_flag(self):
        folder = self.usb / "folder-pack"
        code, out, err = _run(
            [
                "field-pack",
                "build",
                str(folder),
                "--source",
                str(self.app),
                "--workspace",
                str(self.workspace),
                "--library",
                "notes/water.md",
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertTrue((folder / "library" / "notes" / "water.md").is_file())
        code, out, err = _run(
            [
                "field-pack",
                "update",
                str(folder),
                "--source",
                str(self.app),
                "--no-library",
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["removed"], 1)
        self.assertFalse((folder / "library" / "notes" / "water.md").exists())
        self.assertTrue((folder / "models" / "tiny.gguf").is_file())
        code, _out, err = _run(["field-pack", "verify", str(folder), "--json"])
        self.assertEqual(code, 0, err)

        out_pack = self.usb / "no-library-build.zip"
        code, out, _err = _run(
            [
                "field-pack",
                "build",
                str(out_pack),
                "--source",
                str(self.app),
                "--workspace",
                str(self.workspace),
                "--no-library",
                "--json",
            ]
        )
        self.assertEqual(code, 2)
        self.assertIn("only for update", json.loads(out)["error"])
        self.assertFalse(out_pack.exists())

    def test_update_requires_pack_and_source(self):
        code, out, _err = _run(["field-pack", "update", "--json"])
        self.assertEqual(code, 2)
        self.assertIn("usage", json.loads(out)["error"])
        code, out, _err = _run(
            ["field-pack", "update", str(self.pack), "--json"]
        )
        self.assertEqual(code, 2)
        self.assertIn("--source", json.loads(out)["error"])
        code, out, _err = _run(
            [
                "field-pack",
                "update",
                str(self.pack),
                "--source",
                str(self.app),
                "--all-models",
                "--no-models",
                "--json",
            ]
        )
        self.assertEqual(code, 2)
        self.assertIn("cannot be combined", json.loads(out)["error"])

    def test_update_refuses_locked_workspace_unless_allowed(self):
        self._build()
        lock_path = self.workspace / ".offgrid" / "command-center" / "private-lock.json"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_path.write_text(
            json.dumps({"enabled": True, "locked": True}), encoding="utf-8"
        )
        argv = [
            "field-pack",
            "update",
            str(self.pack),
            "--source",
            str(self.app),
            "--workspace",
            str(self.workspace),
            "--version",
            "field-test-locked",
            "--json",
        ]
        code, out, _err = _run(argv)
        self.assertEqual(code, 1)
        self.assertIn("locked", json.loads(out)["error"].lower())
        self.assertIn("--allow-locked", json.loads(out)["error"])
        code, out, err = _run(argv[:-1] + ["--dry-run", "--json"])
        self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(out)["dry_run"])
        code, out, err = _run(argv[:-1] + ["--allow-locked", "--json"])
        self.assertEqual(code, 0, err)
        self.assertFalse(json.loads(out)["dry_run"])
        code, out, err = _run(["field-pack", "verify", str(self.pack), "--json"])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["version"], "field-test-locked")


class CommandBackupCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.workspace = self.root / "workspace"
        state = self.workspace / ".offgrid" / "command-center" / "learning.json"
        state.parent.mkdir(parents=True)
        state.write_text('{"version": 1, "progress": {"xp": 10}}\n', encoding="utf-8")
        notes = self.workspace / "offgrid-library" / "notes"
        notes.mkdir(parents=True)
        (notes / "water.md").write_text("Boil water.\n", encoding="utf-8")
        self.passphrase = "correct horse battery staple"
        self.passfile = self.root / "passphrase.txt"
        self.passfile.write_text(self.passphrase + "\n", encoding="utf-8")
        self.backup = self.root / "command-backup.ogcb"

    def test_create_and_inspect_with_passphrase_file(self):
        code, out, err = _run(
            [
                "command-backup",
                "create",
                str(self.backup),
                "--workspace",
                str(self.workspace),
                "--passphrase-file",
                str(self.passfile),
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertTrue(self.backup.is_file())
        created = json.loads(out)
        self.assertTrue(created["ok"])
        self.assertNotIn(self.passphrase, out + err)

        code, out, err = _run(
            [
                "command-backup",
                "inspect",
                str(self.backup),
                "--passphrase-file",
                str(self.passfile),
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        metadata = json.loads(out)
        self.assertGreaterEqual(metadata["file_count"], 2)
        self.assertEqual(metadata["sections"]["state"], 1)
        self.assertEqual(metadata["sections"]["library"], 1)
        self.assertNotIn(self.passphrase, out + err)
        self.assertNotIn(self.passphrase.encode("utf-8"), self.backup.read_bytes())

    def test_create_and_restore_refuse_locked_workspace_unless_allowed(self):
        code, out, err = _run(
            [
                "command-backup",
                "create",
                str(self.backup),
                "--workspace",
                str(self.workspace),
                "--passphrase-file",
                str(self.passfile),
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        lock_path = self.workspace / ".offgrid" / "command-center" / "private-lock.json"
        lock_path.write_text(json.dumps({"enabled": True, "locked": True}), encoding="utf-8")
        blocked_backup = self.root / "blocked.ogcb"
        code, out, _err = _run(
            [
                "command-backup",
                "create",
                str(blocked_backup),
                "--workspace",
                str(self.workspace),
                "--passphrase-file",
                str(self.passfile),
                "--json",
            ]
        )
        self.assertEqual(code, 1)
        self.assertIn("locked", json.loads(out)["error"].lower())
        self.assertIn("--allow-locked", json.loads(out)["error"])
        self.assertFalse(blocked_backup.exists())
        code, out, err = _run(
            [
                "command-backup",
                "create",
                str(blocked_backup),
                "--workspace",
                str(self.workspace),
                "--passphrase-file",
                str(self.passfile),
                "--allow-locked",
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertTrue(blocked_backup.is_file())

        target = self.root / "locked-restore-target"
        target_lock = target / ".offgrid" / "command-center" / "private-lock.json"
        target_lock.parent.mkdir(parents=True)
        target_lock.write_text(json.dumps({"enabled": True, "locked": True}), encoding="utf-8")
        code, out, _err = _run(
            [
                "command-backup",
                "restore",
                str(self.backup),
                "--workspace",
                str(target),
                "--passphrase-file",
                str(self.passfile),
                "--yes",
                "--json",
            ]
        )
        self.assertEqual(code, 1)
        self.assertIn("locked", json.loads(out)["error"].lower())
        self.assertFalse((target / "offgrid-library" / "notes" / "water.md").exists())
        code, out, err = _run(
            [
                "command-backup",
                "restore",
                str(self.backup),
                "--workspace",
                str(target),
                "--passphrase-file",
                str(self.passfile),
                "--yes",
                "--allow-locked",
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertTrue((target / "offgrid-library" / "notes" / "water.md").is_file())

    def test_drill_uses_keep_workspace_and_exits_one_on_failure(self):
        report = {
            "ok": True,
            "files": 2,
            "bytes": 20,
            "checks": {"cleanup": {"ok": True, "detail": "Temporary workspace removed."}},
            "kept": False,
            "errors": [],
        }
        with mock.patch(
            "offgrid.command_backup.restore_drill", return_value=report
        ) as drill:
            code, out, err = _run(
                [
                    "command-backup",
                    "drill",
                    str(self.backup),
                    "--workspace",
                    str(self.workspace),
                    "--passphrase-file",
                    str(self.passfile),
                    "--keep",
                    "--json",
                ]
            )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["files"], 2)
        args = drill.call_args.args
        self.assertEqual(args[0], self.backup)
        self.assertEqual(args[1], self.passphrase)
        self.assertTrue(drill.call_args.kwargs["keep"])
        self.assertEqual(drill.call_args.kwargs["workspace_root"], self.workspace)

        failed = {
            "ok": False,
            "files": 2,
            "bytes": 20,
            "checks": {"hashes": {"ok": False, "detail": "SHA-256 mismatch"}},
            "errors": ["SHA-256 mismatch"],
            "kept": False,
        }
        with mock.patch("offgrid.command_backup.restore_drill", return_value=failed):
            code, out, _err = _run(
                [
                    "command-backup",
                    "drill",
                    str(self.backup),
                    "--workspace",
                    str(self.workspace),
                    "--passphrase-file",
                    str(self.passfile),
                    "--json",
                ]
            )
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(out)["ok"])
        self.assertIn("SHA-256 mismatch", out)

    def test_preview_passes_replace_and_shows_conflicts(self):
        plan = {
            "files": 2,
            "total_bytes": 20,
            "destination": str(self.root / "new-ws"),
            "conflicts": ["learning.json"],
            "can_restore": False,
        }
        with mock.patch("offgrid.command_backup.preview_restore", return_value=plan) as preview:
            code, out, err = _run(
                [
                    "command-backup",
                    "preview",
                    str(self.backup),
                    "--workspace",
                    str(self.root / "new-ws"),
                    "--replace",
                    "--passphrase-file",
                    str(self.passfile),
                    "--json",
                ]
            )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertFalse(payload["can_restore"])
        self.assertEqual(payload["conflicts"], ["learning.json"])
        args = preview.call_args.args
        self.assertEqual(args[0], self.backup)
        self.assertEqual(args[1], self.root / "new-ws")
        self.assertEqual(args[2], self.passphrase)
        self.assertTrue(preview.call_args.kwargs["replace"])

    def test_restore_requires_yes_and_uses_environment_passphrase(self):
        target = self.root / "new-ws"
        with mock.patch("offgrid.command_backup.restore_backup") as restore:
            code, out, _err = _run(
                [
                    "command-backup",
                    "restore",
                    str(self.backup),
                    "--workspace",
                    str(target),
                    "--passphrase-file",
                    str(self.passfile),
                    "--json",
                ]
            )
        self.assertEqual(code, 2)
        self.assertIn("--yes", json.loads(out)["error"])
        self.assertFalse(restore.called)

        result = {
            "files": 2,
            "state_files": 2,
            "guide_files": 0,
            "project_files": 0,
            "library_files": 0,
            "replaced": 0,
            "workspace": str(target),
        }
        with mock.patch.dict(os.environ, {"OFFGRID_TEST_BACKUP_PASS": self.passphrase}):
            with mock.patch(
                "offgrid.command_backup.restore_backup", return_value=result
            ) as restore:
                code, out, err = _run(
                    [
                        "command-backup",
                        "restore",
                        str(self.backup),
                        "--workspace",
                        str(target),
                        "--passphrase-env",
                        "OFFGRID_TEST_BACKUP_PASS",
                        "--replace",
                        "--yes",
                        "--json",
                    ]
                )
        self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(out)["files"] == 2)
        self.assertEqual(restore.call_args.args[2], self.passphrase)
        self.assertTrue(restore.call_args.kwargs["replace"])
        self.assertNotIn(self.passphrase, out + err)

    def test_missing_or_bad_passphrase_is_refused_without_reading_archive(self):
        with mock.patch("offgrid.cli.sys.stdin", io.StringIO("")):
            code, out, _err = _run(
                ["command-backup", "inspect", str(self.backup), "--json"]
            )
        self.assertEqual(code, 2)
        self.assertIn("--passphrase-file", json.loads(out)["error"])

        two_lines = self.root / "two-lines.txt"
        two_lines.write_text("first line\nsecond line\n", encoding="utf-8")
        with mock.patch("offgrid.command_backup.inspect_backup") as inspect:
            code, out, _err = _run(
                [
                    "command-backup",
                    "inspect",
                    str(self.backup),
                    "--passphrase-file",
                    str(two_lines),
                    "--json",
                ]
            )
        self.assertEqual(code, 2)
        self.assertFalse(inspect.called)


class SafetyEvalCliTests(unittest.TestCase):
    def test_safety_eval_json_delegates_and_returns_suite_status(self):
        report = {
            "schema": 1,
            "suite": "offgrid.safety-eval",
            "ok": True,
            "passed": 3,
            "failed": 0,
            "total": 3,
            "cases": [],
        }
        with mock.patch("offgrid.safety_suite.run_suite", return_value=report) as run:
            code, out, _err = _run(["safety-eval", "--json"])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["ok"])
        run.assert_called_once_with(provider=None)

    def test_safety_eval_failure_returns_nonzero(self):
        report = {
            "schema": 1,
            "suite": "offgrid.safety-eval",
            "ok": False,
            "passed": 1,
            "failed": 1,
            "total": 2,
            "cases": [],
        }
        with mock.patch("offgrid.safety_suite.run_suite", return_value=report):
            code, out, _err = _run(["safety-eval", "--json"])
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(out)["ok"])

    def test_non_loopback_endpoint_is_refused(self):
        with mock.patch("offgrid.safety_suite.run_suite") as run:
            code, out, _err = _run(
                [
                    "safety-eval",
                    "--endpoint",
                    "https://example.test/v1",
                    "--json",
                ]
            )
        self.assertEqual(code, 1)
        payload = json.loads(out)
        self.assertFalse(payload["ok"])
        self.assertIn("loopback", payload["error"].lower())
        self.assertFalse(run.called)


class LibraryManualCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        self.source = self.root / "generator-manual.txt"
        self.source.write_text(
            "Generator valve clearance must be set to 0.15 mm when the engine is cold.\n"
            "Never backfeed a house panel with a generator.\n",
            encoding="utf-8",
        )

    def _import(self):
        code, out, err = _run(
            [
                "library",
                "import",
                str(self.source),
                "--workspace",
                str(self.workspace),
                "--title",
                "Generator Manual",
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def test_import_list_search_read_and_remove(self):
        imported = self._import()
        manual_id = imported["id"]
        self.assertEqual(imported["title"], "Generator Manual")

        code, out, err = _run(
            ["library", "manuals", "--workspace", str(self.workspace), "--json"]
        )
        self.assertEqual(code, 0, err)
        listed = json.loads(out)
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["id"], manual_id)

        code, out, err = _run(
            [
                "library",
                "manual-search",
                "valve",
                "clearance",
                "--workspace",
                str(self.workspace),
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        hits = json.loads(out)
        self.assertTrue(hits)
        self.assertEqual(hits[0]["id"], manual_id)
        self.assertIn("Generator Manual", hits[0]["citation"])

        code, out, err = _run(
            [
                "library",
                "manual-read",
                manual_id,
                "--workspace",
                str(self.workspace),
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        reading = json.loads(out)
        self.assertIn("valve clearance", reading["text"].lower())
        self.assertEqual(reading["total_lines"], 2)

        with mock.patch("offgrid.cli.sys.stdin", io.StringIO("")):
            code, out, _err = _run(
                [
                    "library",
                    "manual-remove",
                    manual_id,
                    "--workspace",
                    str(self.workspace),
                    "--json",
                ]
            )
        self.assertEqual(code, 2)
        self.assertIn("--yes", json.loads(out)["error"])

        code, out, err = _run(
            [
                "library",
                "manual-remove",
                manual_id,
                "--workspace",
                str(self.workspace),
                "--yes",
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(out)["ok"])
        code, out, _err = _run(
            ["library", "manuals", "--workspace", str(self.workspace), "--json"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), [])

    def test_import_missing_path_is_a_usage_error(self):
        code, out, _err = _run(
            [
                "library",
                "import",
                str(self.root / "missing.txt"),
                "--workspace",
                str(self.workspace),
                "--json",
            ]
        )
        self.assertEqual(code, 1)
        self.assertTrue(json.loads(out)["error"])


if __name__ == "__main__":
    unittest.main()
