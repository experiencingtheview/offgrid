"""Integration tests for follow-up round three.

Covers the CLI wiring, Command Center routes, readiness runtime health,
browser-check markers, CI coverage, packaging assets, and docs for the
runtime download/combined update, schedule drill and cleanup, field-pack trust
and generations, Studio key rotation, benchmark history, and What changed view.
"""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from offgrid import _bundle, cli, fullbundle, portable, runtime_update
from offgrid.control_readiness import build_readiness_report
from tests.test_control_followups import FollowupCase, _get, _post
from tests.test_control_followups import build_pack
from tests.test_control_readiness import FakeApp, _by_id

REPO_ROOT = Path(__file__).resolve().parent.parent


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class FollowupRound3CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_field_pack_keygen_and_new_flags(self):
        key_path = self.root / "field-signing.key"
        code, out, err = _run(["field-pack", "keygen", str(key_path), "--json"])
        self.assertEqual(code, 0, err + out)
        payload = json.loads(out)
        self.assertTrue(payload["created"])
        self.assertEqual(payload["path"], str(key_path))
        self.assertTrue(payload["key_id"])
        self.assertTrue(payload["public_key"])
        seed = key_path.read_text(encoding="utf-8").strip()
        self.assertEqual(len(seed), 64)
        self.assertNotIn(seed, out)
        self.assertNotIn("seed", payload)

        code, out, err = _run(["field-pack", "keygen", str(key_path)])
        self.assertEqual(code, 1)
        self.assertIn("already exists", err)
        code, out, err = _run(["field-pack", "keygen", str(key_path), "--force"])
        self.assertEqual(code, 0, err)
        new_seed = key_path.read_text(encoding="utf-8").strip()
        self.assertNotEqual(new_seed, seed)
        self.assertIn("signing key created", out)
        self.assertNotIn(new_seed, out)

        parser = cli.build_parser()
        args = parser.parse_args(
            [
                "field-pack",
                "update",
                "pack.zip",
                "--source",
                "app",
                "--keep-previous",
                "3",
            ]
        )
        self.assertEqual(args.keep_previous, 3)
        args = parser.parse_args(
            ["field-pack", "rollback", "pack.zip", "--generation", "2"]
        )
        self.assertEqual(args.generation, 2)
        code, out, err = _run(
            [
                "field-pack",
                "update",
                "pack.zip",
                "--source",
                "app",
                "--no-previous",
                "--keep-previous",
                "2",
            ]
        )
        self.assertEqual(code, 2)
        self.assertIn("cannot be combined", err)

    def test_command_backup_cleanup_drills_needs_no_passphrase(self):
        temp_root = self.root / "temp"
        temp_root.mkdir()
        old = temp_root / "offgrid-restore-drill-old"
        new = temp_root / "offgrid-restore-drill-new"
        old.mkdir()
        new.mkdir()
        (old / "file.txt").write_text("old", encoding="utf-8")
        (new / "file.txt").write_text("new", encoding="utf-8")
        now = 2_000_000_000
        os.utime(old, (now - 30 * 86400, now - 30 * 86400))
        os.utime(new, (now, now))
        workspace = self.root / "workspace"
        workspace.mkdir()
        code, out, err = _run(
            [
                "command-backup",
                "cleanup-drills",
                "--temp-root",
                str(temp_root),
                "--max-age-days",
                "7",
                "--keep-drills",
                "1",
                "--workspace",
                str(workspace),
                "--json",
            ]
        )
        self.assertEqual(code, 0, err + out)
        report = json.loads(out)
        self.assertTrue(report["ok"])
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())
        self.assertEqual(len(report["removed"]), 1)
        self.assertEqual(len(report["kept"]), 1)

        code, out, err = _run(
            [
                "command-backup",
                "cleanup-drills",
                "--temp-root",
                str(workspace),
                "--workspace",
                str(workspace),
                "--json",
            ]
        )
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(out)["ok"])

    def test_runtime_download_cli_passes_required_checksum(self):
        workspace = self.root / "ws"
        workspace.mkdir()
        destination = self.root / "candidate"
        sha = "ab" * 32
        report = {
            "ok": True,
            "schema": "offgrid.runtime-download/1",
            "kind": "llama",
            "candidate": str(destination),
            "version": "b9100",
            "sha256": sha,
            "verified": True,
            "installed": False,
            "applied": False,
            "install": None,
        }
        with mock.patch.object(
            runtime_update, "download_runtime_candidate", return_value=report
        ) as download:
            code, out, err = _run(
                [
                    "runtime",
                    "download",
                    "llama",
                    "https://example.invalid/llama.zip",
                    "--sha256",
                    sha,
                    "--destination",
                    str(destination),
                    "--version",
                    "b9100",
                    "--archive-name",
                    "llama.zip",
                    "--apply",
                    "--workspace",
                    str(workspace),
                    "--json",
                ]
            )
        self.assertEqual(code, 0, err + out)
        self.assertEqual(json.loads(out)["version"], "b9100")
        args, kwargs = download.call_args
        self.assertEqual(args[0], "llama")
        self.assertEqual(args[1], "https://example.invalid/llama.zip")
        self.assertEqual(args[2], destination)
        self.assertEqual(args[3], sha)
        self.assertEqual(kwargs["version"], "b9100")
        self.assertEqual(kwargs["archive_name"], "llama.zip")
        self.assertTrue(kwargs["apply"])
        self.assertEqual(kwargs["workspace"], workspace)

        code, out, err = _run(
            [
                "runtime",
                "download",
                "llama",
                "https://example.invalid/llama.zip",
                "--destination",
                str(destination),
                "--version",
                "b9100",
            ]
        )
        self.assertEqual(code, 2)
        self.assertIn("--sha256", err)

    def test_doctor_fails_for_unverified_runtime_in_resolved_app_root(self):
        workspace = self.root / "ws"
        workspace.mkdir()
        app_root = self.root / "app"
        (app_root / "runtime" / "llama").mkdir(parents=True)
        old_cwd = os.getcwd()
        os.chdir(workspace)
        self.addCleanup(os.chdir, old_cwd)
        env = mock.patch.dict(
            os.environ, {"OFFGRID_APP_ROOT": str(app_root)}
        )
        env.start()
        self.addCleanup(env.stop)
        with mock.patch.object(
            cli,
            "discover",
            return_value=[("http://127.0.0.1:1", ["model"])],
        ):
            code, out, err = _run(
                ["doctor", "--json", "--endpoint", "http://127.0.0.1:1"]
            )
        self.assertEqual(code, 1, err + out)
        payload = json.loads(out)
        self.assertEqual(
            payload["runtime_identity"]["root"], str(app_root)
        )
        health = payload["runtime_update_health"]
        self.assertEqual(health["status"], "fail")
        self.assertIn("not verified", " ".join(health["problems"]))

    def test_runtime_combined_cli_preserves_app_path_and_reports_plan(self):
        workspace = self.root / "ws"
        workspace.mkdir()
        app_candidate = self.root / "OffGrid-New"
        runtime_candidate = self.root / "runtime-new"
        plan = {
            "ok": True,
            "allowed": True,
            "noop": False,
            "reasons_summary": "combined app/runtime update is allowed",
        }
        with mock.patch.object(
            runtime_update, "install_combined_update", return_value=plan
        ) as combined:
            code, out, err = _run(
                [
                    "runtime",
                    "combined",
                    str(app_candidate),
                    "--runtime",
                    f"llama={runtime_candidate}",
                    "--dry-run",
                    "--workspace",
                    str(workspace),
                    "--json",
                ]
            )
        self.assertEqual(code, 0, err + out)
        self.assertEqual(json.loads(out)["allowed"], True)
        args, kwargs = combined.call_args
        self.assertEqual(args[0], None)
        self.assertEqual(args[1], app_candidate)
        self.assertEqual(kwargs["runtimes"], {"llama": runtime_candidate})
        self.assertTrue(kwargs["dry_run"])
        self.assertEqual(kwargs["workspace"], workspace)

        plan = dict(plan, allowed=False, reasons_summary="blocked for a test")
        with mock.patch.object(
            runtime_update, "install_combined_update", return_value=plan
        ):
            code, out, err = _run(
                [
                    "runtime",
                    "combined",
                    str(app_candidate),
                                    "--dry-run",
                "--workspace",
                str(workspace),
            ]
        )
        self.assertEqual(code, 1)
        self.assertIn("blocked", out)

        allowed = dict(plan, allowed=True, reasons_summary="allowed")
        with mock.patch.object(
            runtime_update, "install_combined_update", return_value=allowed
        ) as combined:
            code, out, err = _run(
                [
                    "runtime",
                    "combined",
                    str(app_candidate),
                    "--apply",
                    "--workspace",
                    str(workspace),
                    "--json",
                ]
            )
        self.assertEqual(code, 0, err + out)
        self.assertFalse(combined.call_args.kwargs["dry_run"])

        with mock.patch.object(
            runtime_update, "install_combined_update", return_value=allowed
        ) as combined:
            code, out, err = _run(
                [
                    "runtime",
                    "combined",
                    str(app_candidate),
                    "--workspace",
                    str(workspace),
                ]
            )
        self.assertEqual(code, 0, err + out)
        self.assertTrue(combined.call_args.kwargs["dry_run"])
        self.assertIn("--apply", out)

        code, out, err = _run(
            [
                "runtime",
                "combined",
                str(app_candidate),
                "--apply",
                "--dry-run",
                "--workspace",
                str(workspace),
            ]
        )
        self.assertEqual(code, 2)
        self.assertIn("cannot be combined", err)

        code, out, err = _run(["runtime", "combined", "--workspace", str(workspace)])
        self.assertEqual(code, 2)
        self.assertIn("usage:", err)

    def test_field_pack_rollback_zero_generation_is_not_coerced(self):
        from offgrid.field_pack import FieldPackError

        pack = self.root / "pack.zip"
        pack.write_bytes(b"not-a-real-pack")
        with mock.patch(
            "offgrid.field_pack.rollback_pack",
            side_effect=FieldPackError("generation must be a whole number from 1"),
        ) as rollback:
            code, out, err = _run(
                ["field-pack", "rollback", str(pack), "--generation", "0"]
            )
        self.assertEqual(code, 1)
        self.assertIn("generation", err)
        self.assertEqual(rollback.call_args.kwargs["generation"], 0)

    def test_whats_new_cli_reads_a_local_changelog_only(self):
        changelog = self.root / "CHANGELOG.md"
        changelog.write_text(
            "# Changelog\n\n## [Unreleased]\n\n### Added\n\n"
            "- Sample new item for the local view.\n",
            encoding="utf-8",
        )
        code, out, err = _run(["whats-new", "--root", str(self.root), "--json"])
        self.assertEqual(code, 0, err + out)
        payload = json.loads(out)
        self.assertTrue(payload["ok"])
        self.assertIn("Sample new item", payload["text"])
        self.assertEqual(payload["source"], str(changelog))

        code, out, err = _run(
            ["whats-new", "--root", str(self.root), "--version", "9.9.9", "--json"]
        )
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(out)["ok"])
        code, out, err = _run(["whats-new", "--limit", "99", "--json"])
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(out)["ok"])


class FollowupRound3RouteTests(FollowupCase):
    def test_whats_new_route_serves_plain_changelog_text(self):
        status, data = _get(self.app, "/api/whats-new?limit=1")
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertEqual(data["schema"], "offgrid.whats-new/1")
        self.assertEqual(data["source"], "CHANGELOG.md")
        self.assertEqual(len(data["sections"]), 1)
        self.assertTrue(data["text"].strip())
        self.assertNotIn("<script", data["text"].lower())
        status, data = _get(self.app, "/api/whats-new?limit=99")
        self.assertEqual(status, 200, data)
        self.assertFalse(data["ok"])
        self.assertIn("limit", data["error"])
        status, data = _get(self.app, "/api/whats-new?version=9.9.9")
        self.assertEqual(status, 200, data)
        self.assertFalse(data["ok"])

    def test_backup_schedule_route_accepts_restore_drill(self):
        folder = self.root / "scheduled"
        status, data = _post(
            self.app,
            "/api/backup/schedule",
            {
                "enabled": True,
                "folder": str(folder),
                "interval_days": 7,
                "keep_last": 2,
                "drill": True,
            },
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["drill"])
        status, data = _get(self.app, "/api/backup/schedule")
        self.assertEqual(status, 200, data)
        self.assertTrue(data["drill"])
        self.assertIn("last_drill", data)
        status, data = _post(
            self.app, "/api/backup/schedule", {"drill": "yes"}
        )
        self.assertEqual(status, 400, data)

    def test_field_pack_preview_shows_signature_trust_fields(self):
        source_app = self.root / "source-app"
        source_ws = self.root / "source-ws"
        source_app.mkdir(parents=True, exist_ok=True)
        library = source_ws / "offgrid-library" / "notes"
        library.mkdir(parents=True, exist_ok=True)
        (library / "water.md").write_text(
            "# Water\nBoil water first.\n", encoding="utf-8"
        )
        output = self.root / "unsigned-pack.zip"
        build_pack(
            source_app,
            output,
            workspace=source_ws,
            version="round3-test",
            platform="any",
            include_runtime=False,
            models=[],
            library_files=["notes/water.md"],
            include_readme=True,
        )
        status, data = _post(
            self.app, "/api/system/field-pack/preview", {"path": str(output)}
        )
        self.assertEqual(status, 200, data)
        pack = data["pack"]
        self.assertEqual(pack["signature_status"], "unsigned")
        self.assertFalse(pack["signature_trusted"])
        self.assertFalse(pack["signature_required"])
        self.assertEqual(pack["signature_error"], "")
        self.assertIsInstance(pack["previous_generations"], list)


class FollowupRound3ReadinessTests(unittest.TestCase):
    def test_runtime_health_summary_is_shared_classification(self):
        clean = {
            "ok": True,
            "pending_swaps": [],
            "transaction": {"journal_present": False},
            "runtimes": {
                "llama": {
                    "current": {"present": True, "verified": True},
                    "failed_present": False,
                    "previous_present": False,
                    "rollback_available": False,
                }
            },
        }
        summary = runtime_update.runtime_health(clean)
        self.assertEqual(summary["status"], "pass")
        self.assertTrue(summary["ok"])

        pending = dict(
            clean,
            pending_swaps=["llama"],
            transaction={"journal_present": True},
            runtimes={
                "llama": {
                    "current": {"present": True, "verified": False},
                    "failed_present": True,
                    "previous_present": True,
                    "rollback_available": False,
                }
            },
        )
        summary = runtime_update.runtime_health(pending)
        self.assertEqual(summary["status"], "fail")
        self.assertFalse(summary["ok"])
        self.assertTrue(any("unresolved" in item for item in summary["problems"]))
        self.assertTrue(any("pending" in item for item in summary["problems"]))
        self.assertTrue(any("not verified" in item for item in summary["problems"]))

        warning = dict(
            clean,
            runtimes={
                "llama": {
                    "current": {"present": True, "verified": True},
                    "failed_present": True,
                    "previous_present": True,
                    "rollback_available": False,
                }
            },
        )
        summary = runtime_update.runtime_health(warning)
        self.assertEqual(summary["status"], "warn")
        self.assertTrue(summary["ok"])

        error = runtime_update.runtime_health({"ok": False, "error": "boom"})
        self.assertEqual(error["status"], "fail")
        self.assertEqual(error["problems"], ["boom"])
        self.assertEqual(runtime_update.runtime_health("bad")["status"], "fail")

    def test_readiness_prefers_runtime_app_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            workspace = Path(tmp) / "workspace"
            (app_dir / "runtime").mkdir(parents=True)
            workspace.mkdir()
            app = FakeApp(root=workspace)
            app.runtime.app_root = app_dir
            clean = {
                "ok": True,
                "pending_swaps": [],
                "transaction": {"journal_present": False},
                "runtimes": {},
            }
            with mock.patch(
                "offgrid.runtime_update.runtime_status", return_value=clean
            ) as status:
                report = build_readiness_report(app, clock=lambda: app.clock_value)
            status.assert_called_once_with(root=app_dir)
            self.assertEqual(_by_id(report)["runtime_update"]["status"], "pass")

    def test_runtime_update_health_check_only_runs_with_an_app_root(self):
        base = FakeApp()
        report = build_readiness_report(base, clock=lambda: base.clock_value)
        self.assertNotIn("runtime_update", _by_id(report))
        self.assertEqual(sum(report["counts"].values()), 10)

        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "runtime").mkdir()
            app = FakeApp(root=Path(tmp))
            clean = {
                "ok": True,
                "pending_swaps": [],
                "transaction": {"journal_present": False},
                "runtimes": {
                    "llama": {
                        "current": {"present": True, "verified": True},
                        "failed_present": False,
                        "previous_present": True,
                        "rollback_available": True,
                    }
                },
            }
            with mock.patch(
                "offgrid.runtime_update.runtime_status", return_value=clean
            ):
                report = build_readiness_report(app, clock=lambda: app.clock_value)
            self.assertEqual(_by_id(report)["runtime_update"]["status"], "pass")

            blocked = {
                "ok": True,
                "pending_swaps": ["llama"],
                "transaction": {"journal_present": True},
                "runtimes": {
                    "llama": {
                        "current": {"present": True, "verified": False},
                        "failed_present": True,
                        "previous_present": True,
                        "rollback_available": False,
                    }
                },
            }
            with mock.patch(
                "offgrid.runtime_update.runtime_status", return_value=blocked
            ):
                report = build_readiness_report(app, clock=lambda: app.clock_value)
            check = _by_id(report)["runtime_update"]
            self.assertEqual(check["status"], "fail")
            self.assertIn("unresolved", check["detail"])
            self.assertIn("not verified", check["detail"])

            warned = dict(
                clean,
                runtimes={
                    "llama": {
                        "current": {"present": True, "verified": True},
                        "failed_present": True,
                        "previous_present": True,
                        "rollback_available": False,
                    }
                },
            )
            with mock.patch(
                "offgrid.runtime_update.runtime_status", return_value=warned
            ):
                report = build_readiness_report(app, clock=lambda: app.clock_value)
            self.assertEqual(_by_id(report)["runtime_update"]["status"], "warn")

            with mock.patch(
                "offgrid.runtime_update.runtime_status",
                side_effect=RuntimeError("status exploded"),
            ):
                report = build_readiness_report(app, clock=lambda: app.clock_value)
            self.assertEqual(_by_id(report)["runtime_update"]["status"], "warn")
            self.assertIn("could not be read", _by_id(report)["runtime_update"]["detail"])


class FollowupRound3PackagingTests(unittest.TestCase):
    def test_new_docs_changelog_and_sources_are_packaged(self):
        self.assertEqual(_bundle.missing_assets(REPO_ROOT), [])
        for name in (
            "CHANGELOG.md",
            "docs/WHATS_NEW.md",
            "docs/RUNTIME_UPDATE.md",
            "docs/CODING_BENCHMARK.md",
        ):
            self.assertIn(name, _bundle.MIN_ASSETS, name)
        for name in (
            "WHATS_NEW.md",
            "RUNTIME_UPDATE.md",
            "CODING_BENCHMARK.md",
        ):
            self.assertIn(name, fullbundle.DOC_ASSETS, name)
        portable_source = (REPO_ROOT / "offgrid" / "portable.py").read_text(
            encoding="utf-8"
        )
        pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        tests_workflow = (
            REPO_ROOT / ".github" / "workflows" / "tests.yml"
        ).read_text(encoding="utf-8")
        release_workflow = (
            REPO_ROOT / ".github" / "workflows" / "release.yml"
        ).read_text(encoding="utf-8")
        for name in ("WHATS_NEW.md", "RUNTIME_UPDATE.md", "CODING_BENCHMARK.md"):
            self.assertIn(f'"docs/{name}"', portable_source, name)
            self.assertIn(f'"docs/{name}"', pyproject, name)
            self.assertIn(f"docs/{name}", tests_workflow, name)
            self.assertIn(name, release_workflow, name)
        self.assertIn('"CHANGELOG.md"', pyproject)
        self.assertIn('"CHANGELOG.md"', portable_source)
        self.assertIn("CHANGELOG.md", tests_workflow)
        self.assertIn("CHANGELOG.md", release_workflow)

    def test_macos_job_and_browser_check_cover_new_controls(self):
        workflow = (REPO_ROOT / ".github" / "workflows" / "tests.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("macos_followups:", workflow)
        self.assertIn("macOS runtime, backup, field pack and security tests", workflow)
        self.assertIn("MACOS_FOLLOWUPS_RESULT", workflow)
        self.assertIn("tests.test_runtime_update", workflow)
        self.assertIn("tests.test_field_pack_signing", workflow)
        browser = (REPO_ROOT / "scripts" / "control_browser_check.mjs").read_text(
            encoding="utf-8"
        )
        for marker in (
            "backup-schedule-drill",
            "Restore drill passed",
            "whats-new-run",
            "Rotate Studio key",
            "rotate_studio_access_key",
            "field-pack-preview-result",
            "Signature: unsigned",
        ):
            self.assertIn(marker, browser)

    def test_docs_and_changelog_describe_round_three(self):
        doc = (REPO_ROOT / "docs" / "CONTROL_CENTER.md").read_text(encoding="utf-8")
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        backup_doc = (REPO_ROOT / "docs" / "COMMAND_BACKUP.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("[WHATS_NEW.md](WHATS_NEW.md)", doc)
        self.assertIn("[docs/WHATS_NEW.md](docs/WHATS_NEW.md)", readme)
        self.assertIn("Test restore after each scheduled backup", doc)
        self.assertIn("Test restore after each scheduled backup", backup_doc)
        self.assertIn("offgrid command-backup cleanup-drills", doc)
        self.assertIn("offgrid command-backup cleanup-drills", backup_doc)
        for phrase in (
            "offgrid runtime download",
            "offgrid runtime combined",
            "field-pack keygen",
            "--keep-previous",
            "--generation",
            "Rotate the local Studio access key",
            "offgrid whats-new",
            "Follow-up round eight",
        ):
            self.assertIn(phrase, changelog + doc, phrase)


if __name__ == "__main__":
    unittest.main()
